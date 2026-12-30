"""Deterministic ligand conformer generation from ligand topology/geometry only.

This module is an engineering helper for the research prototype docking
pipeline.  It generates alternative internal ligand conformers using only the
input ``AllAtomSystem`` ligand's atoms, bonds, formal charges, aromatic flags
and its own input coordinates.  It never reads receptor or crystal-structure
coordinates, never reorders atoms, and always returns a conformer #0 that is an
exact copy of the input ligand coordinates.

RDKit ETKDGv3 + MMFF/UFF is used when the optional RDKit dependency and
parameters are available; otherwise a deterministic pure-Python torsion-sweep
fallback generates and filters diverse conformers.  No scientific validity or
production claim is made: ``claim_safe`` and ``scientifically_validated`` stay
``False`` in all metadata.
"""

from __future__ import annotations

import hashlib
import math
from typing import Any, Sequence

import numpy as np

from betelgeuze_app.docking_torsions import ring_bond_pairs
from betelgeuze_engine_v2.docking.p0_validity.diagnostics import (
    evaluate_flat_systems_planarity,
)
from betelgeuze_engine_v2.docking.p0_validity.stereochemistry import (
    derive_stereochemistry_reference,
    validate_pose_against_reference,
)
from betelgeuze_engine_v2._numpy_molecular import AllAtomSystem
from betelgeuze_engine_v2._array_backend import array_like, to_numpy

_HYDROGEN_ELEMENTS = frozenset({"H", "D"})
_UNDECLARED_BOND_STEREO = frozenset({"", "none", "unspecified", "unknown"})
_TWO_PI = 2.0 * math.pi
_DIVERSITY_EPSILON = 1.0e-12
_METHOD_RDKIT = "rdkit_etkdgv3_mmff_or_uff"
_METHOD_FALLBACK = "torsion_sweep_python_fallback"
_SOURCE_ID = "input_ligand_connectivity_only"
_RING_MAX_RELATIVE_STRAIN_KCAL_MOL = 15.0


def _load_rdkit() -> tuple[Any, Any, str]:
    from rdkit import Chem, rdBase  # type: ignore[import-not-found]
    from rdkit.Chem import AllChem  # type: ignore[import-not-found]

    return Chem, AllChem, str(getattr(rdBase, "rdkitVersion", "") or "")


def _input_coordinates(ligand: AllAtomSystem) -> np.ndarray:
    if ligand.coordinates.ndim != 3 or ligand.coordinates.shape[-1] != 3:
        raise ValueError("ligand coordinates must have shape (M,N,3)")
    if ligand.coordinates.shape[0] < 1:
        raise ValueError("ligand must contain at least one coordinate model")
    if int(ligand.coordinates.shape[1]) != ligand.atom_count:
        raise ValueError("ligand coordinate atom count does not match topology")
    tensor = to_numpy(ligand.coordinates[0], dtype=np.float64).copy(order="C")
    if tensor.shape != (ligand.atom_count, 3):
        raise ValueError("ligand coordinates must have shape (N,3)")
    if not bool(np.isfinite(tensor).all()):
        raise ValueError("ligand coordinates must be finite")
    return tensor


def _heavy_atom_indices(ligand: AllAtomSystem) -> list[int]:
    heavy = [
        index
        for index, atom in enumerate(ligand.atoms)
        if str(atom.element).strip().upper() not in _HYDROGEN_ELEMENTS
    ]
    # Degenerate hydrogen-only ligands still need a diversity metric; use all
    # atoms in exact original index order.
    return heavy or list(range(ligand.atom_count))


def _kabsch_aligned_rmsd(
    first: Any,
    second: Any,
    heavy_indices: Sequence[int],
) -> float:
    """Return minimal proper-rotation RMSD between heavy-atom subsets."""

    indices = list(heavy_indices)
    if not indices:
        return 0.0
    a = to_numpy(first, dtype=np.float64)[indices]
    b = to_numpy(second, dtype=np.float64)[indices]
    a_centered = a - a.mean(axis=0, keepdims=True)
    b_centered = b - b.mean(axis=0, keepdims=True)
    try:
        covariance = a_centered.T @ b_centered
        u, _, vh = np.linalg.svd(covariance)
        determinant = float(np.linalg.det(u @ vh))
        sign = -1.0 if determinant < 0.0 else 1.0
        correction = np.diag(np.asarray((1.0, 1.0, sign), dtype=np.float64))
        rotation = u @ correction @ vh
        aligned = a_centered @ rotation
        delta = aligned - b_centered
        value = float(np.sqrt((delta * delta).sum(axis=-1).mean()))
    except Exception:
        delta = a - b
        value = float(np.sqrt((delta * delta).sum(axis=-1).mean()))
    if not math.isfinite(value):
        return float("inf")
    return max(0.0, value)


def _rdkit_bond_type(Chem: Any, bond: Any) -> Any:
    if bool(getattr(bond, "aromatic", False)):
        return Chem.BondType.AROMATIC
    order = float(getattr(bond, "order", 1.0))
    if not math.isfinite(order) or order <= 0.0:
        raise ValueError(f"invalid ligand bond order {order!r}")
    if math.isclose(order, 1.0, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.SINGLE
    if math.isclose(order, 1.5, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.AROMATIC
    if math.isclose(order, 2.0, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.DOUBLE
    if math.isclose(order, 3.0, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.TRIPLE
    raise ValueError(f"unsupported ligand bond order {order!r} for RDKit")


def _build_rdkit_molecule(
    Chem: Any,
    ligand: AllAtomSystem,
    coordinates: Any,
) -> Any:
    molecule = Chem.RWMol()
    conformer = Chem.Conformer(ligand.atom_count)
    rows = coordinates.tolist()
    for index, atom in enumerate(ligand.atoms):
        rd_atom = Chem.Atom(int(atom.atomic_number))
        rd_atom.SetFormalCharge(int(atom.formal_charge))
        if bool(getattr(atom, "aromatic", False)):
            rd_atom.SetIsAromatic(True)
        molecule.AddAtom(rd_atom)
        x, y, z = (float(rows[index][0]), float(rows[index][1]), float(rows[index][2]))
        conformer.SetAtomPosition(index, (x, y, z))
    molecule.AddConformer(conformer, assignId=True)
    seen_pairs: set[tuple[int, int]] = set()
    for bond in ligand.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if not (
            0 <= first < ligand.atom_count
            and 0 <= second < ligand.atom_count
            and first != second
        ):
            raise ValueError("ligand bond references an invalid atom index")
        pair = tuple(sorted((first, second)))
        if pair in seen_pairs:
            raise ValueError("ligand contains duplicate bonds")
        seen_pairs.add(pair)
        bond_type = _rdkit_bond_type(Chem, bond)
        molecule.AddBond(first, second, bond_type)
        rd_bond = molecule.GetBondBetweenAtoms(first, second)
        if rd_bond is not None:
            if (
                bool(getattr(bond, "aromatic", False))
                or bond_type == Chem.BondType.AROMATIC
            ):
                rd_bond.SetIsAromatic(True)
            stereo = str(getattr(bond, "stereo", "none") or "none").strip().lower()
            if stereo in {"up", "wedge"}:
                rd_bond.SetBondDir(Chem.BondDir.BEGINWEDGE)
            elif stereo in {"down", "dash"}:
                rd_bond.SetBondDir(Chem.BondDir.BEGINDASH)
            elif stereo in {"either", "cis_trans_either"} and bond_type == Chem.BondType.DOUBLE:
                rd_bond.SetBondDir(Chem.BondDir.EITHERDOUBLE)
    return molecule.GetMol()


def _sanitize_rdkit_molecule(Chem: Any, raw_molecule: Any) -> Any:
    flags = Chem.SanitizeFlags
    operations: list[Any] = [
        None,
        flags.SANITIZE_ALL ^ flags.SANITIZE_PROPERTIES,
        flags.SANITIZE_ALL ^ flags.SANITIZE_KEKULIZE,
    ]
    errors: list[str] = []
    for index, sanitize_ops in enumerate(operations):
        try:
            candidate = Chem.Mol(raw_molecule)
            if sanitize_ops is None:
                Chem.SanitizeMol(candidate)
            else:
                Chem.SanitizeMol(candidate, sanitizeOps=sanitize_ops)
            if int(candidate.GetNumAtoms()) != int(raw_molecule.GetNumAtoms()):
                raise ValueError("RDKit sanitization changed atom count")
            return candidate
        except Exception as exc:  # try bounded sanitize fallbacks
            errors.append(f"attempt_{index}: {type(exc).__name__}: {exc}")
    raise ValueError("RDKit sanitization failed: " + "; ".join(errors))


def _rdkit_molecule_is_forcefield_safe(Chem: Any, molecule: Any) -> bool:
    """Return True only if a copy passes full sanitization and H degree <= 1.

    RDKit 2022.09.5 can segfault inside MMFF/UFF force-field constructors when
    handed molecules that only passed a reduced sanitization fallback (for
    example an explicit H with degree 2).  This guard performs a full
    ``Chem.SanitizeMol`` (including SANITIZE_PROPERTIES) on a copy and rejects
    any hypervalent hydrogen before any force-field API is called.
    """
    try:
        if molecule is None:
            return False
        candidate = Chem.Mol(molecule)
        Chem.SanitizeMol(candidate)
        for atom in candidate.GetAtoms():
            if int(atom.GetAtomicNum()) == 1 or str(atom.GetSymbol()).upper() in {"H", "D"}:
                if int(atom.GetDegree()) > 1:
                    return False
        return True
    except Exception:
        return False


def _rdkit_single_point_energy(
    Chem: Any,
    AllChem: Any,
    molecule: Any,
    *,
    preferred: str | None = None,
) -> tuple[float, str]:
    if not _rdkit_molecule_is_forcefield_safe(Chem, molecule):
        return float("nan"), "none"
    if preferred not in (None, "mmff", "uff"):
        preferred = None
    if preferred in (None, "mmff"):
        try:
            checker = getattr(AllChem, "MMFFHasAllMoleculeParams", None)
            has_mmff = bool(checker(molecule)) if callable(checker) else True
            if has_mmff:
                props = AllChem.MMFFGetMoleculeProperties(molecule)
                if props is not None:
                    ff = AllChem.MMFFGetMoleculeForceField(molecule, props)
                    if ff is not None:
                        energy = float(ff.CalcEnergy())
                        if math.isfinite(energy):
                            return energy, "mmff"
        except Exception:
            pass
    if preferred in (None, "uff"):
        try:
            ff = AllChem.UFFGetMoleculeForceField(molecule)
            if ff is not None:
                energy = float(ff.CalcEnergy())
                if math.isfinite(energy):
                    return energy, "uff"
        except Exception:
            pass
    return float("nan"), "none"


def _optimize_rdkit_conformers(
    Chem: Any,
    AllChem: Any,
    molecule: Any,
) -> tuple[list[float], str]:
    count = int(molecule.GetNumConformers())
    if count < 1:
        return [], "none"
    if not _rdkit_molecule_is_forcefield_safe(Chem, molecule):
        return [float("nan")] * count, "none"
    has_mmff = False
    try:
        checker = getattr(AllChem, "MMFFHasAllMoleculeParams", None)
        has_mmff = bool(checker(molecule)) if callable(checker) else True
    except Exception:
        has_mmff = False
    if has_mmff:
        try:
            results = AllChem.MMFFOptimizeMoleculeConfs(
                molecule, maxIters=200, numThreads=1
            )
            if results is not None and len(results) == count:
                return [float(row[1]) for row in results], "mmff"
        except Exception:
            pass
    try:
        results = AllChem.UFFOptimizeMoleculeConfs(
            molecule, maxIters=200, numThreads=1
        )
        if results is not None and len(results) == count:
            return [float(row[1]) for row in results], "uff"
    except Exception:
        pass
    return [float("nan")] * count, "none"


def _select_diverse_rdkit(
    input_coordinates: np.ndarray,
    generated: Sequence[np.ndarray],
    generated_energies: Sequence[float],
    heavy_indices: Sequence[int],
    max_conformers: int,
    rmsd_threshold: float,
) -> tuple[list[np.ndarray], list[float]]:
    selected = [np.array(input_coordinates, dtype=np.float64, copy=True)]
    selected_energies = [0.0]
    order = sorted(
        range(len(generated)),
        key=lambda index: (
            0 if math.isfinite(float(generated_energies[index])) else 1,
            float(generated_energies[index])
            if math.isfinite(float(generated_energies[index]))
            else 0.0,
            int(index),
        ),
    )
    for index in order:
        if len(selected) >= int(max_conformers):
            break
        candidate = generated[index]
        if all(
            _kabsch_aligned_rmsd(candidate, chosen, heavy_indices)
            >= float(rmsd_threshold) - _DIVERSITY_EPSILON
            for chosen in selected
        ):
            selected.append(np.array(candidate, dtype=np.float64, copy=True))
            energy = float(generated_energies[index])
            selected_energies.append(energy if math.isfinite(energy) else 0.0)
    return selected, selected_energies


def _rdkit_conformers(
    ligand: AllAtomSystem,
    input_coordinates: np.ndarray,
    heavy_indices: Sequence[int],
    *,
    max_conformers: int,
    seed: int,
    rmsd_threshold: float,
) -> tuple[list[np.ndarray], dict[str, Any]]:
    Chem, AllChem, rdkit_version = _load_rdkit()
    raw_molecule = _build_rdkit_molecule(Chem, ligand, input_coordinates)
    molecule = _sanitize_rdkit_molecule(Chem, raw_molecule)
    if int(molecule.GetNumAtoms()) != ligand.atom_count:
        raise ValueError("RDKit molecule atom count changed")
    for index, atom in enumerate(ligand.atoms):
        rd_atom = molecule.GetAtomWithIdx(index)
        if int(rd_atom.GetAtomicNum()) != int(atom.atomic_number):
            raise ValueError("RDKit molecule changed atom order")

    # Establish the input stereochemistry strictly from its 3D coordinates
    # BEFORE ETKDGv3 embedding for every ligand (no unconstrained bypass).
    # Both the embedding template and the post-embedding verification reference
    # preserve exact atom order, formal charges, and aromaticity.
    base_molecule = Chem.Mol(molecule)
    reference_profile = derive_stereochemistry_reference(
        ligand, input_coordinates, chem=Chem
    )
    reference_smiles = str(reference_profile["reference_isomeric_smiles"])

    constrained_template = Chem.Mol(base_molecule)
    Chem.RemoveStereochemistry(constrained_template)
    for bond in constrained_template.GetBonds():
        bond.SetBondDir(Chem.BondDir.NONE)
    Chem.AssignStereochemistryFrom3D(constrained_template, replaceExistingTags=True)
    if hasattr(Chem, "DetectBondStereoChemistry"):
        Chem.DetectBondStereoChemistry(
            constrained_template, constrained_template.GetConformer(0)
        )
    Chem.AssignStereochemistry(constrained_template, cleanIt=True, force=True)

    num_confs = max(int(max_conformers) * 3, 24)
    max_attempts = 4
    valid_generated: list[np.ndarray] = []
    valid_energies: list[float] = []
    total_generated = 0
    stereo_rejected = 0
    flatness_checked_count = 0
    flatness_rejected_count = 0
    flatness_error_count = 0
    inchi_checked_count = 0
    inchi_rejected_count = 0
    attempts_used = 0
    optimizer = "none"
    selected: list[np.ndarray] = [np.array(input_coordinates, dtype=np.float64, copy=True)]
    selected_energies: list[float] = [0.0]
    phases_used: list[str] = ["stereo_constrained"]

    for attempt in range(max_attempts):
        attempts_used += 1
        attempt_rejected = 0
        work = Chem.Mol(constrained_template)
        work.RemoveAllConformers()
        params = AllChem.ETKDGv3()
        params.randomSeed = int(seed) + int(attempt) * 104729
        params.pruneRmsThresh = float(rmsd_threshold)
        if hasattr(params, "numThreads"):
            params.numThreads = 1
        try:
            embedded_ids = AllChem.EmbedMultipleConfs(
                work, numConfs=int(num_confs), params=params
            )
        except Exception as exc:
            raise RuntimeError(
                "RDKit EmbedMultipleConfs failed: "
                f"{type(exc).__name__}: {exc}"
            ) from exc
        conformer_ids = [int(value) for value in (embedded_ids or ())]
        if not conformer_ids:
            continue
        energies, phase_optimizer = _optimize_rdkit_conformers(
            Chem, AllChem, work
        )
        if phase_optimizer != "none":
            optimizer = phase_optimizer
        conformers_by_id = {
            int(conformer.GetId()): conformer
            for conformer in work.GetConformers()
        }
        for position, conformer_id in enumerate(conformer_ids):
            conformer = conformers_by_id.get(conformer_id)
            if conformer is None:
                continue
            rows: list[tuple[float, float, float]] = []
            for atom_index in range(ligand.atom_count):
                point = conformer.GetAtomPosition(atom_index)
                rows.append((float(point.x), float(point.y), float(point.z)))
            tensor = np.asarray(rows, dtype=np.float64)
            if tensor.shape != (ligand.atom_count, 3):
                continue
            if not bool(np.isfinite(tensor).all()):
                continue
            total_generated += 1
            try:
                validation = validate_pose_against_reference(
                    reference_profile, tensor, chem=Chem
                )
            except Exception:
                stereo_rejected += 1
                attempt_rejected += 1
                continue
            validation_inchi_checked = bool(
                validation.get("inchi_stereo_checked", False)
            )
            if validation_inchi_checked:
                inchi_checked_count += 1
            if validation["matches"] is not True:
                stereo_rejected += 1
                if (
                    validation_inchi_checked
                    and validation.get("inchi_stereo_matches") is False
                ):
                    inchi_rejected_count += 1
                attempt_rejected += 1
                continue
            flatness_result = None
            try:
                flatness_result = evaluate_flat_systems_planarity(
                    reference_profile["template"], tensor, chem=Chem
                )
            except Exception:
                flatness_result = None
            if (
                flatness_result is None
                or not bool(flatness_result.get("checked"))
                or flatness_result.get("error") is not None
            ):
                flatness_error_count += 1
                flatness_rejected_count += 1
                attempt_rejected += 1
                continue
            flatness_checked_count += 1
            if flatness_result.get("passed") is not True:
                flatness_rejected_count += 1
                attempt_rejected += 1
                continue
            valid_generated.append(tensor)
            energy = (
                float(energies[position])
                if position < len(energies)
                else float("nan")
            )
            valid_energies.append(energy)
        if valid_generated:
            selected, selected_energies = _select_diverse_rdkit(
                input_coordinates,
                valid_generated,
                valid_energies,
                heavy_indices,
                max_conformers=max_conformers,
                rmsd_threshold=rmsd_threshold,
            )
            if len(selected) >= int(max_conformers) or attempt_rejected == 0:
                break

    fail_closed = not valid_generated
    if fail_closed:
        selected = [np.array(input_coordinates, dtype=np.float64, copy=True)]
        selected_energies = [0.0]
    metadata: dict[str, Any] = {
        "method": _METHOD_RDKIT,
        "requested": int(max_conformers),
        "generated": int(total_generated) + 1,
        "selected": int(len(selected)),
        "rdkit_used": True,
        "rdkit_version": rdkit_version,
        "optimizer": optimizer,
        "rmsd_threshold": float(rmsd_threshold),
        "seed": int(seed),
        "energies": [float(value) for value in selected_energies],
        "fallback_reason": (
            "all_generated_conformers_failed_3d_stereochemistry_validation; "
            "retained validated input conformer only"
            if fail_closed
            else ""
        ),
        "atom_count": int(ligand.atom_count),
        "heavy_atom_count": int(len(heavy_indices)),
        "scientifically_validated": False,
        "claim_safe": False,
        "source": _SOURCE_ID,
        "stereochemistry_validation": {
            "method": "rdkit_3d_reperceived_canonical_isomeric_smiles",
            "reference_isomeric_smiles": reference_smiles,
            "checked_count": int(total_generated),
            "accepted_count": int(len(valid_generated)),
            "rejected_count": int(stereo_rejected),
            "flatness_checked_count": int(flatness_checked_count),
            "flatness_rejected_count": int(flatness_rejected_count),
            "flatness_error_count": int(flatness_error_count),
            "inchi_stereo_checked": bool(
                reference_profile.get("inchi_available", False)
            ),
            "inchi_stereo_checked_count": int(inchi_checked_count),
            "inchi_stereo_rejected_count": int(inchi_rejected_count),
            "attempts": int(attempts_used),
            "max_attempts": int(max_attempts),
            "phases": list(phases_used),
            "fail_closed": bool(fail_closed),
            "all_selected_match_reference": True,
        },
        "stereochemistry_reference_smiles": reference_smiles,
        "stereochemistry_checked_count": int(total_generated),
        "stereochemistry_rejected_count": int(stereo_rejected),
        "flatness_checked_count": int(flatness_checked_count),
        "flatness_rejected_count": int(flatness_rejected_count),
        "flatness_error_count": int(flatness_error_count),
        "inchi_stereo_checked": bool(
            reference_profile.get("inchi_available", False)
        ),
        "inchi_stereo_checked_count": int(inchi_checked_count),
        "inchi_stereo_rejected_count": int(inchi_rejected_count),
        "stereochemistry_attempts": int(attempts_used),
        "stereochemistry_fail_closed": bool(fail_closed),
    }
    return selected, metadata


def generate_lightweight_ring_conformers(
    ligand: AllAtomSystem,
    input_coordinates: Any,
    *,
    max_conformers: int = 3,
    seed: int = 7,
    max_attempts: int = 2,
    time_budget_sec: float | None = None,
    ring_rmsd_threshold: float = 0.35,
) -> tuple[list[Any], dict[str, Any]]:
    """Lightweight bounded ring-puckering conformer generator for Rust ILS mode.

    Used ONLY when the ligand contains a flexible non-aromatic ring (>= 5 members).
    Generates at most ``max_conformers`` (including input #0), at most ``max_attempts``
    small batches (4 embeddings/attempt), deterministic by default (``time_budget_sec=None``;
    optional wall-clock cap only when explicitly requested), with full 3D-reperceived
    canonical isomeric SMILES fail-closed validation, safely falling back to
    ``[input_coordinates]`` on stereochemistry rejection.
    """
    import time

    backend_template = input_coordinates
    started = time.perf_counter()
    base = to_numpy(input_coordinates, dtype=np.float64).copy(order="C")
    cap = max(1, min(int(max_conformers), 3))
    heavy_indices = [
        index
        for index, atom in enumerate(ligand.atoms)
        if str(atom.element).upper() != "H"
    ]
    Chem, AllChem, rdkit_version = _load_rdkit()
    reference_profile = derive_stereochemistry_reference(
        ligand, base, chem=Chem
    )
    reference_smiles = str(reference_profile["reference_isomeric_smiles"])

    raw_molecule = _build_rdkit_molecule(Chem, ligand, base)
    molecule = _sanitize_rdkit_molecule(Chem, raw_molecule)
    base_energy, base_energy_method = _rdkit_single_point_energy(
        Chem, AllChem, molecule
    )
    ring_atoms = sorted(
        {
            int(a)
            for ring in molecule.GetRingInfo().AtomRings()
            if len(ring) >= 5
            and not all(molecule.GetAtomWithIdx(idx).GetIsAromatic() for idx in ring)
            for a in ring
        }
    )
    compare_indices = ring_atoms if len(ring_atoms) >= 5 else heavy_indices

    constrained_template = Chem.Mol(molecule)
    Chem.RemoveStereochemistry(constrained_template)
    for bond in constrained_template.GetBonds():
        bond.SetBondDir(Chem.BondDir.NONE)
    Chem.AssignStereochemistryFrom3D(constrained_template, replaceExistingTags=True)
    if hasattr(Chem, "DetectBondStereoChemistry"):
        Chem.DetectBondStereoChemistry(
            constrained_template, constrained_template.GetConformer(0)
        )
    Chem.AssignStereochemistry(constrained_template, cleanIt=True, force=True)

    selected: list[np.ndarray] = [base]
    selected_energies: list[float] = [0.0]
    total_generated = 0
    stereo_rejected = 0
    flatness_checked_count = 0
    flatness_rejected_count = 0
    flatness_error_count = 0
    inchi_checked_count = 0
    inchi_rejected_count = 0
    strain_rejected_count = 0
    attempts_used = 0
    timed_out = False

    for attempt in range(max(1, min(int(max_attempts), 2))):
        if (
            time_budget_sec is not None
            and time.perf_counter() - started >= float(time_budget_sec)
        ):
            timed_out = True
            break
        attempts_used += 1
        work = Chem.Mol(constrained_template)
        work.RemoveAllConformers()
        params = AllChem.ETKDGv3()
        params.randomSeed = int(seed) + int(attempt) * 104729
        params.maxIterations = 40
        params.pruneRmsThresh = float(ring_rmsd_threshold)
        if hasattr(params, "numThreads"):
            params.numThreads = 1
        try:
            embedded_ids = AllChem.EmbedMultipleConfs(work, numConfs=4, params=params)
        except Exception:
            break
        conformer_ids = [int(v) for v in (embedded_ids or ())]
        if not conformer_ids:
            continue
        _opt = "none"
        if (
            time_budget_sec is None
            or time.perf_counter() - started < float(time_budget_sec)
        ):
            energies, _opt = _optimize_rdkit_conformers(Chem, AllChem, work)
            if _opt != "none" and base_energy_method != _opt:
                candidate_base_energy, candidate_method = _rdkit_single_point_energy(
                    Chem, AllChem, molecule, preferred=_opt
                )
                if math.isfinite(candidate_base_energy) and candidate_method == _opt:
                    base_energy = candidate_base_energy
                    base_energy_method = candidate_method
        else:
            energies = [float("nan")] * len(conformer_ids)
        same_ff_finite_base = (
            _opt != "none"
            and base_energy_method == _opt
            and math.isfinite(base_energy)
        )
        confs_by_id = {int(c.GetId()): c for c in work.GetConformers()}
        for pos, cid in enumerate(conformer_ids):
            if len(selected) >= cap:
                break
            if (
                time_budget_sec is not None
                and time.perf_counter() - started >= float(time_budget_sec)
            ):
                timed_out = True
                break
            conf = confs_by_id.get(cid)
            if conf is None:
                continue
            rows = [
                (
                    float(conf.GetAtomPosition(i).x),
                    float(conf.GetAtomPosition(i).y),
                    float(conf.GetAtomPosition(i).z),
                )
                for i in range(ligand.atom_count)
            ]
            tensor = np.asarray(rows, dtype=np.float64)
            if not bool(np.isfinite(tensor).all()):
                continue
            total_generated += 1
            try:
                val = validate_pose_against_reference(
                    reference_profile, tensor, chem=Chem
                )
            except Exception:
                stereo_rejected += 1
                continue
            val_inchi_checked = bool(val.get("inchi_stereo_checked", False))
            if val_inchi_checked:
                inchi_checked_count += 1
            if val["matches"] is not True:
                stereo_rejected += 1
                if (
                    val_inchi_checked
                    and val.get("inchi_stereo_matches") is False
                ):
                    inchi_rejected_count += 1
                continue
            flatness_result = None
            try:
                flatness_result = evaluate_flat_systems_planarity(
                    reference_profile["template"], tensor, chem=Chem
                )
            except Exception:
                flatness_result = None
            if (
                flatness_result is None
                or not bool(flatness_result.get("checked"))
                or flatness_result.get("error") is not None
            ):
                flatness_error_count += 1
                flatness_rejected_count += 1
                continue
            flatness_checked_count += 1
            if flatness_result.get("passed") is not True:
                flatness_rejected_count += 1
                continue
            en = float(energies[pos]) if pos < len(energies) else float("nan")
            if (
                (not same_ff_finite_base)
                or (not math.isfinite(en))
                or en > (base_energy + _RING_MAX_RELATIVE_STRAIN_KCAL_MOL)
            ):
                strain_rejected_count += 1
                continue
            if all(
                _kabsch_aligned_rmsd(tensor, chosen, compare_indices)
                >= float(ring_rmsd_threshold) - _DIVERSITY_EPSILON
                for chosen in selected
            ):
                selected.append(tensor)
                selected_energies.append(en)
        if len(selected) >= cap or timed_out:
            break

    return [array_like(item, backend_template) for item in selected], {
        "method": "lightweight_ring_puckering_etkdg",
        "requested": int(cap),
        "generated": int(total_generated) + 1,
        "selected": int(len(selected)),
        "rdkit_used": True,
        "rdkit_version": rdkit_version,
        "seed": int(seed),
        "energies": selected_energies,
        "base_energy": float(base_energy) if math.isfinite(base_energy) else None,
        "base_energy_method": base_energy_method,
        "strain_filter_threshold_kcal_mol": float(_RING_MAX_RELATIVE_STRAIN_KCAL_MOL),
        "strain_rejected_count": int(strain_rejected_count),
        "timed_out": bool(timed_out),
        "elapsed_sec": time.perf_counter() - started,
        "stereochemistry_reference_smiles": reference_smiles,
        "stereochemistry_checked_count": int(total_generated),
        "stereochemistry_rejected_count": int(stereo_rejected),
        "flatness_checked_count": int(flatness_checked_count),
        "flatness_rejected_count": int(flatness_rejected_count),
        "flatness_error_count": int(flatness_error_count),
        "inchi_stereo_checked": bool(
            reference_profile.get("inchi_available", False)
        ),
        "inchi_stereo_checked_count": int(inchi_checked_count),
        "inchi_stereo_rejected_count": int(inchi_rejected_count),
        "stereochemistry_attempts": int(attempts_used),
        "scientifically_validated": False,
        "claim_safe": False,
    }


def _adjacency(ligand: AllAtomSystem) -> tuple[tuple[int, ...], ...]:
    rows: list[set[int]] = [set() for _ in range(ligand.atom_count)]
    for bond in ligand.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if not (
            0 <= first < ligand.atom_count
            and 0 <= second < ligand.atom_count
        ):
            raise ValueError("ligand bond references an unknown atom")
        rows[first].add(second)
        rows[second].add(first)
    return tuple(tuple(sorted(row)) for row in rows)


def _component_without_edge(
    adjacency: tuple[tuple[int, ...], ...],
    start: int,
    first: int,
    second: int,
) -> frozenset[int]:
    visited = {start}
    stack = [start]
    while stack:
        node = stack.pop()
        for neighbour in adjacency[node]:
            if (node == first and neighbour == second) or (
                node == second and neighbour == first
            ):
                continue
            if neighbour not in visited:
                visited.add(neighbour)
                stack.append(neighbour)
    return frozenset(visited)


def _rotatable_bonds(
    ligand: AllAtomSystem,
) -> list[tuple[int, int, tuple[int, ...]]]:
    """Return deterministic acyclic rotatable single-bond descriptors."""

    adjacency = _adjacency(ligand)
    ring_pairs = frozenset(ring_bond_pairs(ligand))
    heavy_degrees = tuple(
        sum(
            1
            for neighbour in adjacency[index]
            if str(ligand.atoms[neighbour].element).strip().upper()
            not in _HYDROGEN_ELEMENTS
        )
        for index in range(ligand.atom_count)
    )
    rotors: list[tuple[int, int, tuple[int, ...]]] = []
    for bond in sorted(
        ligand.bonds,
        key=lambda item: (int(item.index), int(item.atom_i), int(item.atom_j)),
    ):
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if first == second:
            continue
        if tuple(sorted((first, second))) in ring_pairs:
            continue
        if bool(getattr(bond, "aromatic", False)):
            continue
        stereo = str(getattr(bond, "stereo", "none") or "").strip().lower()
        if stereo not in _UNDECLARED_BOND_STEREO:
            continue
        if not math.isclose(
            float(getattr(bond, "order", 0.0)),
            1.0,
            rel_tol=0.0,
            abs_tol=1.0e-6,
        ):
            continue
        first_element = str(ligand.atoms[first].element).strip().upper()
        second_element = str(ligand.atoms[second].element).strip().upper()
        if (
            first_element in _HYDROGEN_ELEMENTS
            or second_element in _HYDROGEN_ELEMENTS
        ):
            continue
        if heavy_degrees[first] < 2 or heavy_degrees[second] < 2:
            continue
        first_side = _component_without_edge(
            adjacency, first, first, second
        )
        second_side = _component_without_edge(
            adjacency, second, first, second
        )
        if len(first_side) < len(second_side):
            moving_side, pivot, other = first_side, first, second
        elif len(second_side) < len(first_side):
            moving_side, pivot, other = second_side, second, first
        elif tuple(sorted(first_side)) <= tuple(sorted(second_side)):
            moving_side, pivot, other = first_side, first, second
        else:
            moving_side, pivot, other = second_side, second, first
        moving_atoms = tuple(
            sorted(index for index in moving_side if index != pivot)
        )
        if not moving_atoms:
            continue
        if other in moving_atoms or pivot in moving_atoms:
            continue
        rotors.append((int(other), int(pivot), moving_atoms))
    return rotors


def _radical_inverse(index: int, base: int) -> float:
    value = 0.0
    fraction = 1.0 / base
    current = int(index)
    while current:
        current, digit = divmod(current, base)
        value += digit * fraction
        fraction /= base
    return value


def _seed_uniform(seed: int, domain: str) -> float:
    material = (
        f"betelgeuze.docking_conformers/1.0.0|{int(seed)}|{domain}"
    ).encode("utf-8")
    digest = hashlib.sha256(material).digest()
    return (int.from_bytes(digest[:8], "big") + 0.5) / 18_446_744_073_709_551_616.0


def _small_primes(count: int) -> list[int]:
    primes: list[int] = []
    candidate = 2
    while len(primes) < max(1, int(count)):
        limit = int(math.isqrt(candidate))
        if all(candidate % divisor != 0 for divisor in range(2, limit + 1)):
            primes.append(candidate)
        candidate += 1
    return primes


def _rotate_moving_atoms(
    coordinates: np.ndarray,
    moving_atoms: Sequence[int],
    origin: np.ndarray,
    axis: np.ndarray,
    angle: float,
) -> np.ndarray:
    moved = np.array(coordinates, dtype=np.float64, copy=True)
    indices = np.asarray(list(moving_atoms), dtype=np.int64)
    relative = moved[indices] - origin[None, :]
    axis_broadcast = np.broadcast_to(axis[None, :], relative.shape)
    cosine = math.cos(angle)
    sine = math.sin(angle)
    cross = np.cross(axis_broadcast, relative)
    projection = (relative * axis_broadcast).sum(axis=-1, keepdims=True)
    rotated = (
        relative * cosine
        + cross * sine
        + axis_broadcast * projection * (1.0 - cosine)
    )
    moved[indices] = rotated + origin[None, :]
    return moved


def _fallback_conformers(
    ligand: AllAtomSystem,
    input_coordinates: np.ndarray,
    heavy_indices: Sequence[int],
    *,
    max_conformers: int,
    seed: int,
    rmsd_threshold: float,
    fallback_reason: str,
) -> tuple[list[np.ndarray], dict[str, Any]]:
    rotors = _rotatable_bonds(ligand)
    generated: list[np.ndarray] = []
    if rotors:
        num_candidates = max(int(max_conformers) * 4, 24)
        primes = _small_primes(len(rotors))
        shift_domain = "torsion_sweep_shift"
        for candidate_index in range(num_candidates):
            coordinates = np.array(input_coordinates, dtype=np.float64, copy=True)
            for rotor_index, (axis_a, axis_b, moving_atoms) in enumerate(rotors):
                base = primes[rotor_index]
                offset = _seed_uniform(
                    seed, f"{shift_domain}:{rotor_index}"
                )
                fraction = (
                    _radical_inverse(candidate_index + 1, base)
                    + offset
                    + 0.6180339887498949 * rotor_index
                ) % 1.0
                angle = _TWO_PI * fraction
                axis = coordinates[axis_b] - coordinates[axis_a]
                norm = float(np.linalg.norm(axis))
                if not math.isfinite(norm) or norm <= 1.0e-12:
                    continue
                coordinates = _rotate_moving_atoms(
                    coordinates,
                    moving_atoms,
                    coordinates[axis_b],
                    axis / norm,
                    angle,
                )
            if bool(np.isfinite(coordinates).all()):
                generated.append(coordinates)
    reference_profile: dict[str, Any] | None = None
    try:
        reference_profile = derive_stereochemistry_reference(
            ligand, input_coordinates
        )
    except Exception:
        reference_profile = None

    stereo_checked_count = 0
    stereo_rejected_count = 0
    flatness_checked_count = 0
    flatness_rejected_count = 0
    flatness_error_count = 0
    inchi_checked_count = 0
    inchi_rejected_count = 0
    validated_candidates: list[np.ndarray] = []
    if reference_profile is not None:
        for candidate in generated:
            stereo_checked_count += 1
            try:
                validation = validate_pose_against_reference(
                    reference_profile, candidate
                )
            except Exception:
                stereo_rejected_count += 1
                continue
            if validation.get("inchi_stereo_checked"):
                inchi_checked_count += 1
                if validation.get("inchi_stereo_matches") is False:
                    inchi_rejected_count += 1
            if validation.get("matches") is not True:
                stereo_rejected_count += 1
                continue
            flatness_result = None
            try:
                flatness_result = evaluate_flat_systems_planarity(
                    reference_profile["template"], candidate
                )
            except Exception:
                flatness_result = None
            if (
                flatness_result is None
                or not bool(flatness_result.get("checked"))
                or flatness_result.get("error") is not None
            ):
                flatness_error_count += 1
                flatness_rejected_count += 1
                continue
            flatness_checked_count += 1
            if flatness_result.get("passed") is not True:
                flatness_rejected_count += 1
                continue
            validated_candidates.append(candidate)
    else:
        validated_candidates = list(generated)

    selected = [np.array(input_coordinates, dtype=np.float64, copy=True)]
    for candidate in validated_candidates:
        if len(selected) >= int(max_conformers):
            break
        if all(
            _kabsch_aligned_rmsd(candidate, chosen, heavy_indices)
            >= float(rmsd_threshold) - _DIVERSITY_EPSILON
            for chosen in selected
        ):
            selected.append(np.array(candidate, dtype=np.float64, copy=True))
    metadata: dict[str, Any] = {
        "method": _METHOD_FALLBACK,
        "requested": int(max_conformers),
        "generated": int(len(generated)),
        "selected": int(len(selected)),
        "rdkit_used": False,
        "rdkit_version": "",
        "optimizer": "none",
        "rmsd_threshold": float(rmsd_threshold),
        "seed": int(seed),
        "energies": [0.0 for _ in selected],
        "fallback_reason": str(fallback_reason),
        "atom_count": int(ligand.atom_count),
        "heavy_atom_count": int(len(heavy_indices)),
        "scientifically_validated": False,
        "claim_safe": False,
        "source": _SOURCE_ID,
        "rotor_count": int(len(rotors)),
        "stereochemistry_checked": bool(reference_profile is not None),
        "stereochemistry_fallback_unverified": bool(reference_profile is None),
        "stereochemistry_checked_count": int(stereo_checked_count),
        "stereochemistry_rejected_count": int(stereo_rejected_count),
        "flatness_checked_count": int(flatness_checked_count),
        "flatness_rejected_count": int(flatness_rejected_count),
        "flatness_error_count": int(flatness_error_count),
        "inchi_stereo_checked": bool(
            reference_profile is not None
            and reference_profile.get("inchi_available", False)
        ),
        "inchi_stereo_checked_count": int(inchi_checked_count),
        "inchi_stereo_rejected_count": int(inchi_rejected_count),
    }
    return selected, metadata


def generate_ligand_conformers(
    ligand: AllAtomSystem,
    *,
    max_conformers: int = 8,
    seed: int = 7,
    rmsd_threshold: float = 0.5,
) -> tuple[list[Any], dict[str, Any]]:
    """Generate deterministic, diverse ligand conformers from ligand data only.

    Conformer #0 is always an exact copy of ``ligand.coordinates[0]`` and every
    conformer preserves the input atom count, atom order and element mapping
    (original indices ``0..N-1``).  Alternative conformers are selected with an
    internal Kabsch-aligned heavy-atom RMSD threshold; total returned
    conformers (including #0) never exceeds ``max_conformers``.
    """

    if not isinstance(ligand, AllAtomSystem):
        raise TypeError("ligand must be an AllAtomSystem")
    if ligand.atom_count < 1:
        raise ValueError("ligand must contain at least one atom")
    if (
        not isinstance(max_conformers, int)
        or isinstance(max_conformers, bool)
        or max_conformers < 1
    ):
        raise ValueError("max_conformers must be a positive integer")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer")
    if (
        isinstance(rmsd_threshold, bool)
        or not isinstance(rmsd_threshold, (int, float))
        or not math.isfinite(float(rmsd_threshold))
        or float(rmsd_threshold) <= 0.0
    ):
        raise ValueError("rmsd_threshold must be finite and positive")
    backend_template = ligand.coordinates[0]
    input_coordinates = _input_coordinates(ligand)
    heavy_indices = _heavy_atom_indices(ligand)
    try:
        selected, metadata = _rdkit_conformers(
            ligand,
            input_coordinates,
            heavy_indices,
            max_conformers=int(max_conformers),
            seed=int(seed),
            rmsd_threshold=float(rmsd_threshold),
        )
        return [array_like(item, backend_template) for item in selected], metadata
    except Exception as exc:
        fallback_reason = (
            f"rdkit_unavailable_or_failed: {type(exc).__name__}: {exc}"
        )
    selected, metadata = _fallback_conformers(
        ligand,
        input_coordinates,
        heavy_indices,
        max_conformers=int(max_conformers),
        seed=int(seed),
        rmsd_threshold=float(rmsd_threshold),
        fallback_reason=fallback_reason,
    )
    return [array_like(item, backend_template) for item in selected], metadata


__all__ = ["generate_ligand_conformers", "generate_lightweight_ring_conformers"]
