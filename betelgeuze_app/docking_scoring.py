"""Bridge between the docking pipeline and Engine v2 ``scorer_v1``.

This module keeps scientific claims honest:

* receptor partial charges are deterministic pure-Python *proxy* charges
  (element and standard-residue aware); ligand preparation first repairs
  missing PDB connectivity with covalent-radius inference, then optionally
  uses RDKit sanitization/Gasteiger charges when the optional dependency is
  available, otherwise falls back to the same pure-Python proxy.  These
  charges are unvalidated and not calibrated force-field charges;
* ``ChemistryPoseScorerV1`` is an uncalibrated pose-ordering score, not an
  affinity or free-energy estimate;
* the differentiable objective below is only used to drive ``p0_refinement``;
  final ranking always uses the real ``ChemistryPoseScorerV1.score_terms``;
* macrocycle-sized ring systems rejected by Engine v2's conservative rigid-ring
  lane use a product-side rigid-core fallback (all internal torsions disabled)
  that never weakens Engine v2 validation.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
from functools import lru_cache
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np

from betelgeuze_engine_v2._array_backend import (
    array_like,
    is_torch_tensor,
    to_numpy,
)
from betelgeuze_engine_v2.docking.p0_refinement.types import P0ObjectiveSample
from betelgeuze_engine_v2._numpy_molecular import (
    AllAtomSystem,
    canonical_coordinates_sha256,
    canonical_system_sha256,
    molecular_types_for,
)

from betelgeuze_app import docking_prep
from betelgeuze_app.docking_torsions import analyze_ligand_ring_topology

SCORER_V1_ID = "betelgeuze.engine_v2_chemistry_pose_scorer"
SCORER_V1_VERSION = "1.0.0"
PUBLIC_BENCHMARK_POSE_VALIDITY_POLICY_ID = (
    "betelgeuze.engine_v2_pose_validity_policy/public-redocking/1.0.0"
)
_LEGACY_STATE: dict[str, object] = {}
_APP_PIPELINE_ENV_VARS = (
    "BETELGEUZE_DISABLE_RUST_APP_PIPELINE",
    "BETELGEUZE_DISABLE_RUST_APP",
    "BETELGEUZE_DISABLE_RUST",
)
_SCORING_SIDECHAIN_ENV_VARS = (
    "BETELGEUZE_DISABLE_RUST_SCORING_SIDECHAIN",
    "BETELGEUZE_DISABLE_RUST_SCORING",
    "BETELGEUZE_DISABLE_RUST",
)


def _rust_app_pipeline_module(*function_names: str) -> Any | None:
    for env_name in _APP_PIPELINE_ENV_VARS:
        value = str(os.environ.get(env_name, "")).strip().lower()
        if value in {"1", "true", "yes", "on"}:
            return None
    try:
        package = importlib.import_module("betelgeuze_engine_v2_native")
    except Exception:
        return None
    module = getattr(package, "betelgeuze_engine_v2_native", package)
    for candidate in (module, package):
        if all(
            callable(getattr(candidate, name, None))
            for name in function_names
        ):
            return candidate
    return None


def _native_scoring_sidechain_function(name: str) -> Any | None:
    for env_name in _SCORING_SIDECHAIN_ENV_VARS:
        value = str(os.environ.get(env_name, "")).strip().lower()
        if value in {"1", "true", "yes", "on"}:
            return None
    try:
        package = importlib.import_module("betelgeuze_engine_v2_native")
    except Exception:
        return None
    module = getattr(package, "betelgeuze_engine_v2_native", package)
    for candidate in (module, package):
        function = getattr(candidate, name, None)
        if callable(function):
            return function
    return None


def _ensure_legacy_loaded() -> None:
    """Import torch-era scorer_v1/authority symbols only for legacy callers."""
    if _LEGACY_STATE.get("loaded"):
        return
    _LEGACY_STATE["loaded"] = True
    import torch as _torch
    from betelgeuze_engine_v2.ai import (
        torsion_tree_forward_kinematics as _ttfk,
    )
    from betelgeuze_engine_v2.docking import authority as _authority
    from betelgeuze_engine_v2.docking import contact_validity as _cv
    from betelgeuze_engine_v2.docking import identity as _identity
    from betelgeuze_engine_v2.docking import proposals as _proposals
    from betelgeuze_engine_v2.docking import scorer_v1 as _scorer_v1
    from betelgeuze_engine_v2.docking import validity as _validity
    from betelgeuze_engine_v2 import stack_round1_hardening as _srh

    globals().update(
        {
            "torch": _torch,
            "torsion_tree_forward_kinematics": _ttfk,
            "AUTHENTICATED_DOCKING_MAX_LIGAND_ATOMS": _authority.AUTHENTICATED_DOCKING_MAX_LIGAND_ATOMS,
            "AUTHENTICATED_DOCKING_MAX_LIGAND_BONDS": _authority.AUTHENTICATED_DOCKING_MAX_LIGAND_BONDS,
            "AUTHENTICATED_DOCKING_ZERO_TORSION_TOLERANCE_ANGSTROM": _authority.AUTHENTICATED_DOCKING_ZERO_TORSION_TOLERANCE_ANGSTROM,
            "AuthenticatedDockingProblem": _authority.AuthenticatedDockingProblem,
            "DockingAuthorityError": _authority.DockingAuthorityError,
            "DockingScope": _authority.DockingScope,
            "PocketDefinition": _authority.PocketDefinition,
            "TorsionSearchSpaceDerivationReceipt": _authority.TorsionSearchSpaceDerivationReceipt,
            "UnsupportedLargeRingSystemError": _authority.UnsupportedLargeRingSystemError,
            "_authority_bond_pairs": _authority._bond_pairs,
            "_authority_derive_chirality": _authority._derive_chirality,
            "_authority_derive_exclusions": _authority._derive_exclusions,
            "_authority_frame": _authority._frame,
            "_authority_molecular_identity_functions": _authority._molecular_identity_functions,
            "_authority_receptor_subset": _authority._receptor_subset,
            "authenticated_docking_derivation_policy_document": _authority.authenticated_docking_derivation_policy_document,
            "ElementAwarePoseValidityContext": _cv.ElementAwarePoseValidityContext,
            "UnsupportedVdwElementError": _cv.UnsupportedVdwElementError,
            "VdwContactPolicy": _cv.VdwContactPolicy,
            "build_element_aware_authenticated_known_pocket_docking_problem": _cv.build_element_aware_authenticated_known_pocket_docking_problem,
            "DockingProblemIdentity": _identity.DockingProblemIdentity,
            "coordinate_fingerprint": _identity.coordinate_fingerprint,
            "DockingProposal": _proposals.DockingProposal,
            "TorsionSearchSpace": _proposals.TorsionSearchSpace,
            "bind_docking_proposal_state": _proposals.bind_docking_proposal_state,
            "ChemistryPoseScorerV1": _scorer_v1.ChemistryPoseScorerV1,
            "ScorerBackend": _scorer_v1.ScorerBackend,
            "ScorerBackendOptions": _scorer_v1.ScorerBackendOptions,
            "ScorerV1Config": _scorer_v1.ScorerV1Config,
            "ScorerV1Context": _scorer_v1.ScorerV1Context,
            "ScorerV1Terms": _scorer_v1.ScorerV1Terms,
            "PoseValidityConfig": _validity.PoseValidityConfig,
            "PoseValidityContext": _validity.PoseValidityContext,
            "PUBLIC_BENCHMARK_POSE_VALIDITY_POLICY_ID": _srh.PUBLIC_BENCHMARK_POSE_VALIDITY_POLICY_ID,
        }
    )


SCORER_BACKEND_ID = "betelgeuze_engine_v2.docking.scorer_v1"
SCORER_SCORE_UNITS = f"{SCORER_V1_ID}/{SCORER_V1_VERSION}"
CHARGE_METHOD_ID = (
    "betelgeuze.app.docking_scoring.role_orchestrated_partial_charges/2.0.0"
)
PROXY_CHARGE_METHOD_ID = docking_prep.PROXY_CHARGE_METHOD_ID
LARGE_RING_RIGID_FALLBACK_POLICY_ID = (
    "betelgeuze.app.docking_scoring.large_ring_rigid_core_fallback/1.0.0"
)
POCKET_METHOD_ID = "pipeline_pocket_center_and_size"
POCKET_METHOD_VERSION = "1.0.0"
POCKET_COORDINATE_FRAME_ID = "receptor_cartesian_angstrom"
MIN_POCKET_RADIUS_ANGSTROM = 3.0
MAX_POCKET_RADIUS_ANGSTROM = 100.0
MAX_SCORER_PAIR_CUTOFF_ANGSTROM = 8.0
DEFAULT_HBOND_DISTANCE_MAX_ANGSTROM = 3.5
# Pose-ordering weight defaults for commercial scorer_v1 wiring.
# Keep electrostatics_weight at the conservative ScorerV1Config default (0.35)
# while partial charges remain unscreened proxy charges (raising it to 40.0
# amplified unscreened proxy-charge noise and hurt Top-1 ranking on crystal
# complexes).  Keep directional_hbond_weight at 3.0 so explicit polar H-bonds
# clearly separate true crystal orientations from flipped decoys.  These remain
# uncalibrated pose-ordering weights, not a force field:
# calibrated/scientifically_validated remain False.
DEFAULT_ELECTROSTATICS_WEIGHT = 0.35
DEFAULT_DIRECTIONAL_HBOND_WEIGHT = 3.0
MAX_SCORER_THREAD_COUNT = 8
MAX_SCORER_BATCH_SIZE = 64
POCKET_RECEPTOR_CROP_OPERATION_ID = (
    "betelgeuze.app.docking_scoring.crop_receptor_to_pocket/1.0.0"
)
SCORER_CHARGE_BALANCE_OPERATION_ID = (
    "betelgeuze.app.docking_scoring.scorer_receptor_charge_balance/1.0.0"
)

_CORE_TERM_NAMES = (
    "typed_vdw",
    "electrostatics",
    "directional_hbond",
    "hydrophobic_contact",
    "desolvation_proxy",
    "torsion_energy",
    "ligand_strain",
    "weak_pocket_prior",
)
_SCORE_TERM_ALIASES = {
    "vdw": "typed_vdw",
    "steric_vdw": "typed_vdw",
    "polar_electrostatic": "electrostatics",
    "hbond": "directional_hbond",
    "hydrophobic": "hydrophobic_contact",
    "internal_clash": "ligand_strain",
}
_ELEMENT_BASELINE_CHARGE = {
    "C": 0.0,
    "N": -0.10,
    "O": -0.20,
    "S": -0.04,
    "P": 0.10,
    "F": -0.05,
    "Cl": -0.05,
    "Br": -0.05,
    "I": -0.05,
}
_H_POLAR_ELEMENTS = frozenset({"N", "O", "S", "F"})
_RESIDUE_CHARGE_RULES = {
    "ASP": (("OD1", "OD2"), -1),
    "GLU": (("OE1", "OE2"), -1),
    "LYS": (("NZ",), 1),
    "ARG": (("NH1", "NH2"), 1),
    "HIP": (("ND1", "NE2"), 1),
    "HSP": (("ND1", "NE2"), 1),
}
_EPSILON_BY_ELEMENT = {
    "H": 0.02,
    "C": 0.12,
    "N": 0.17,
    "O": 0.20,
    "F": 0.06,
    "P": 0.20,
    "S": 0.25,
    "Cl": 0.15,
    "Br": 0.18,
    "I": 0.22,
    "Na": 0.03,
    "Mg": 0.06,
    "Ca": 0.08,
    "Co": 0.15,
    "Zn": 0.12,
    "Fe": 0.15,
}
_POLAR_ELEMENTS = frozenset({"N", "O", "S"})


@dataclass(frozen=True, slots=True)
class DockingScoringSession:
    """Prepared scorer, authenticated problem, and charged molecular systems."""

    authority: AuthenticatedDockingProblem
    receptor_system: AllAtomSystem
    ligand_system: AllAtomSystem
    scorer: ChemistryPoseScorerV1
    context: ScorerV1Context
    pocket: PocketDefinition
    charge_metadata: Mapping[str, Any] = field(default_factory=dict)
    large_ring_rigid_fallback: bool = False
    fallback_reason: str = ""
    receptor_crop: Mapping[str, Any] = field(default_factory=dict)


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_json(value: object) -> str:
    encoded = json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("ascii")
    return _sha256_bytes(encoded)


@lru_cache(maxsize=1)
def _module_source_sha256() -> str:
    return _sha256_bytes(Path(__file__).resolve().read_bytes())


@lru_cache(maxsize=1)
def _scorer_source_sha256() -> str:
    import betelgeuze_engine_v2.docking.scorer_v1 as scorer_module

    return _sha256_bytes(Path(scorer_module.__file__).resolve().read_bytes())


def _adjacency(system: AllAtomSystem) -> tuple[tuple[int, ...], ...]:
    rows: list[set[int]] = [set() for _ in range(system.atom_count)]
    for bond in system.bonds:
        first, second = int(bond.atom_i), int(bond.atom_j)
        if not (0 <= first < system.atom_count and 0 <= second < system.atom_count):
            raise ValueError("system bond references an unknown atom")
        rows[first].add(second)
        rows[second].add(first)
    return tuple(tuple(sorted(row)) for row in rows)


def _load_protonation_module() -> Any | None:
    """Import the optional H1 protonation module without a hard dependency."""

    try:
        return importlib.import_module("betelgeuze_app.docking_protonation")
    except ImportError:
        return None


def _protonation_pocket_geometry(
    pocket: Mapping[str, Any] | Any | None,
) -> tuple[list[float] | None, float]:
    """Return (pocket center, pocket radius) for H1 polar-H placement."""

    default_radius = 15.0
    if pocket is None:
        return None, default_radius
    center_raw: Any = None
    size_raw: Any = None
    radius_raw: Any = None
    if isinstance(pocket, Mapping):
        center_raw = pocket.get("center")
        size_raw = pocket.get("size")
    elif hasattr(pocket, "center"):
        center_raw = getattr(pocket, "center", None)
        radius_raw = getattr(pocket, "radius_angstrom", None)
    if center_raw is None:
        return None, default_radius
    if is_torch_tensor(center_raw) or isinstance(center_raw, np.ndarray):
        center_values = [float(value) for value in to_numpy(center_raw, dtype=np.float64).reshape(-1).tolist()]
    else:
        try:
            center_values = [float(value) for value in center_raw]
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "pocket center must contain three finite numbers"
            ) from exc
    if len(center_values) != 3 or not all(
        math.isfinite(value) for value in center_values
    ):
        raise ValueError("pocket center must contain three finite numbers")
    center = [
        center_values[0],
        center_values[1],
        center_values[2],
    ]
    radius = default_radius
    if radius_raw is not None:
        try:
            candidate = float(radius_raw)
        except (TypeError, ValueError):
            candidate = default_radius
        if math.isfinite(candidate) and candidate > 0.0:
            radius = min(
                MAX_POCKET_RADIUS_ANGSTROM,
                max(MIN_POCKET_RADIUS_ANGSTROM, candidate),
            )
    elif size_raw is not None:
        try:
            size_values = [float(value) for value in size_raw]
        except (TypeError, ValueError):
            size_values = []
        if (
            len(size_values) == 3
            and all(math.isfinite(value) and value > 0.0 for value in size_values)
        ):
            half_diagonal = 0.5 * math.sqrt(
                sum(value * value for value in size_values)
            )
            radius = min(
                MAX_POCKET_RADIUS_ANGSTROM,
                max(MIN_POCKET_RADIUS_ANGSTROM, half_diagonal),
            )
    return center, float(radius)


def _hydrogen_count(system: AllAtomSystem) -> int:
    return sum(1 for atom in system.atoms if atom.element.upper() == "H")


def _polar_donor_count(system: AllAtomSystem) -> int:
    adjacency = _adjacency(system)
    return sum(
        1
        for donor, hydrogen in (
            (index, neighbour)
            for index, atom in enumerate(system.atoms)
            if atom.element.upper() in _POLAR_ELEMENTS
            for neighbour in adjacency[index]
            if system.atoms[neighbour].element.upper() == "H"
        )
        if donor < system.atom_count and hydrogen < system.atom_count
    )


def assign_partial_charges(
    system: AllAtomSystem,
    *,
    role: str = "receptor",
) -> tuple[AllAtomSystem, dict[str, Any]]:
    """Return a cloned system with complete deterministic proxy charges.

    The input system is never mutated.  Proxy charges combine small element
    baselines, standard receptor residue formal-charge rules, and a uniform
    residual correction so that ``sum(partial_charge_e)`` equals the sum of
    formal charges to near machine precision.  These are explicitly
    unvalidated proxy charges, not a force field.
    """

    if not isinstance(system, AllAtomSystem):
        raise TypeError("system must be an AllAtomSystem")
    normalized_role = str(role).strip().lower()
    if normalized_role not in {"receptor", "ligand"}:
        raise ValueError("role must be 'receptor' or 'ligand'")
    if system.atom_count < 1:
        raise ValueError("system must contain at least one atom")
    adjacency = _adjacency(system)
    formal_charges = [int(atom.formal_charge) for atom in system.atoms]
    raw_charges: list[float] = []
    for index, atom in enumerate(system.atoms):
        element = atom.element
        if element == "H":
            base = 0.0
            if any(
                system.atoms[neighbour].element in _H_POLAR_ELEMENTS
                for neighbour in adjacency[index]
            ):
                base = 0.10
        else:
            base = float(_ELEMENT_BASELINE_CHARGE.get(element, 0.0))
        raw_charges.append(base + float(atom.formal_charge))

    residue_rule_count = 0
    if normalized_role == "receptor":
        for residue in system.residues:
            rule = _RESIDUE_CHARGE_RULES.get(str(residue.name).upper())
            if rule is None:
                continue
            atom_names, total_charge = rule
            indices = [
                index
                for index in residue.atom_indices
                if system.atoms[index].name.upper() in atom_names
            ]
            if not indices:
                continue
            residue_rule_count += 1
            for index in indices:
                raw_charges[index] = float(total_charge) / len(indices)
                formal_charges[index] = 0
            formal_charges[indices[0]] = int(total_charge)

    target = float(sum(formal_charges))
    residual = target - math.fsum(raw_charges)
    delta = residual / len(raw_charges)
    charges = [value + delta for value in raw_charges]
    rounding = target - math.fsum(charges)
    correction_index = max(
        range(len(charges)),
        key=lambda index: (abs(charges[index]), -index),
    )
    charges[correction_index] += rounding
    if any(not math.isfinite(value) for value in charges):
        raise ValueError("proxy partial charge assignment produced non-finite values")
    observed_sum = math.fsum(charges)
    if not math.isclose(observed_sum, target, rel_tol=0.0, abs_tol=1.0e-8):
        raise ValueError("proxy partial charges do not conserve formal charge")
    assignment_sha256 = _sha256_json(
        {
            "method_id": PROXY_CHARGE_METHOD_ID,
            "role": normalized_role,
            "formal_charges": formal_charges,
            "partial_charge_binary64_hex": [value.hex() for value in charges],
        }
    )
    atoms = tuple(
        replace(
            atom,
            formal_charge=int(formal_charge),
            partial_charge_e=float(charge),
            metadata={
                **dict(atom.metadata),
                "partial_charge_method_id": PROXY_CHARGE_METHOD_ID,
                "partial_charge_assignment_sha256": assignment_sha256,
                "partial_charge_scientifically_validated": False,
            },
        )
        for atom, charge, formal_charge in zip(
            system.atoms, charges, formal_charges, strict=True
        )
    )
    provenance_metadata = {
        **dict(system.provenance.metadata),
        "partial_charge_method_id": PROXY_CHARGE_METHOD_ID,
        "partial_charge_assignment_sha256": assignment_sha256,
        "partial_charge_scientifically_validated": False,
    }
    updated = replace(
        system,
        atoms=atoms,
        provenance=replace(
            system.provenance,
            operations=(*system.provenance.operations, PROXY_CHARGE_METHOD_ID),
            transformation_chain_verified=False,
            chemistry_validated=False,
            scientifically_validated=False,
            product_qualified=False,
            metadata=provenance_metadata,
        ),
        metadata={
            **dict(system.metadata),
            "partial_charge_method_id": PROXY_CHARGE_METHOD_ID,
            "partial_charge_assignment_sha256": assignment_sha256,
            "partial_charge_scientifically_validated": False,
        },
    )
    info = {
        "method_id": PROXY_CHARGE_METHOD_ID,
        "role": normalized_role,
        "atom_count": system.atom_count,
        "residue_rule_count": residue_rule_count,
        "formal_charge_total": int(sum(formal_charges)),
        "partial_charge_sum": float(observed_sum),
        "partial_charge_assignment_sha256": assignment_sha256,
        "used_rdkit": False,
        "bond_order_source": "input_preserved",
        "aromaticity_source": "input_preserved",
        "fallback_reason": "",
        "scientifically_validated": False,
        "claim_safe": False,
        "description": (
            "unvalidated deterministic element/residue-aware proxy partial "
            "charges; not calibrated force-field charges and not a scientific "
            "chemistry validation claim"
        ),
    }
    return updated, info


def prepare_scoring_systems(
    receptor: AllAtomSystem,
    ligand: AllAtomSystem,
    *,
    pocket: Mapping[str, Any] | Any | None = None,
) -> tuple[AllAtomSystem, AllAtomSystem, dict[str, Any]]:
    """Return cloned charged receptor/ligand systems plus method metadata.

    Ligand topology is repaired/prepared first so PDB-derived ligands with
    empty or incomplete ``CONECT`` records arrive at charge assignment and
    torsion perception with a connected bond graph.  Receptor charging keeps
    the existing fast pure-Python proxy path.  When the Stage 7 protonation
    module is available, receptor/ligand polar hydrogens are added first and
    protonation-aware polar charges are assigned; otherwise the Stage 6
    preparation path is preserved verbatim.
    """

    if not isinstance(receptor, AllAtomSystem):
        raise TypeError("receptor must be an AllAtomSystem")
    if not isinstance(ligand, AllAtomSystem):
        raise TypeError("ligand must be an AllAtomSystem")
    connected_ligand, bond_info = docking_prep.infer_ligand_bonds(ligand)
    protonation_module = _load_protonation_module()
    if protonation_module is not None:
        pocket_center, pocket_radius = _protonation_pocket_geometry(pocket)
        receptor_h, rec_h_info = (
            protonation_module.add_receptor_polar_hydrogens(
                receptor,
                pocket_center=pocket_center,
                pocket_radius_angstrom=pocket_radius,
            )
        )
        receptor_charged, rec_charge_info = (
            protonation_module.assign_protonated_polar_charges(
                receptor_h,
                role="receptor",
                protonation_info=rec_h_info,
            )
        )
        ligand_h, lig_h_info = protonation_module.add_ligand_hydrogens(
            connected_ligand
        )
        ligand_charged, lig_charge_info = (
            protonation_module.assign_protonated_polar_charges(
                ligand_h,
                role="ligand",
                protonation_info=lig_h_info,
            )
        )
        rec_h_info = dict(rec_h_info or {})
        rec_charge_info = dict(rec_charge_info or {})
        lig_h_info = dict(lig_h_info or {})
        lig_charge_info = dict(lig_charge_info or {})
        if not isinstance(receptor_charged, AllAtomSystem) or not isinstance(
            ligand_charged, AllAtomSystem
        ):
            raise TypeError(
                "protonation module must return AllAtomSystem instances"
            )
        h1_ligand_method_id = str(
            lig_charge_info.get("method_id", "")
            or lig_h_info.get("method_id", "")
            or ""
        )
        h1_receptor_method_id = str(
            rec_charge_info.get("method_id", "")
            or rec_h_info.get("method_id", "")
            or ""
        )
        rdkit_used = (
            bool(lig_h_info.get("used_rdkit", False))
            or bool(lig_charge_info.get("used_rdkit", False))
            or "rdkit" in h1_ligand_method_id.lower()
        )
        fallback_reason = str(
            lig_h_info.get("fallback_reason", "")
            or lig_charge_info.get("fallback_reason", "")
            or ""
        )
        rdkit_available_now = docking_prep.rdkit_available()
        fallback_used = (not rdkit_used) and (
            not rdkit_available_now
            or "rdkit" in fallback_reason.lower()
        )
        if fallback_used:
            if "rdkit" not in fallback_reason.lower():
                suffix = f": {fallback_reason}" if fallback_reason else ""
                fallback_reason = f"rdkit_unavailable_or_failed{suffix}"
            ligand_method_id = PROXY_CHARGE_METHOD_ID
            receptor_method_id = PROXY_CHARGE_METHOD_ID
        else:
            ligand_method_id = h1_ligand_method_id
            receptor_method_id = h1_receptor_method_id
        receptor_method_id = receptor_method_id or PROXY_CHARGE_METHOD_ID
        ligand_method_id = ligand_method_id or PROXY_CHARGE_METHOD_ID
        receptor_info = {
            **rec_h_info,
            **rec_charge_info,
            "method_id": receptor_method_id,
            "used_rdkit": bool(rec_h_info.get("used_rdkit", False))
            or bool(rec_charge_info.get("used_rdkit", False)),
            "protonation": dict(rec_h_info),
            "polar_charge": dict(rec_charge_info),
            "scientifically_validated": False,
            "claim_safe": False,
        }
        ligand_info = {
            **lig_h_info,
            **lig_charge_info,
            "method_id": ligand_method_id,
            "used_rdkit": rdkit_used,
            "fallback_reason": fallback_reason,
            "bond_inference": dict(bond_info),
            "protonation": dict(lig_h_info),
            "polar_charge": dict(lig_charge_info),
            "chemically_validated": False,
            "scientifically_validated": False,
            "claim_safe": False,
        }
        original_receptor_count = int(
            rec_h_info.get("receptor_orig_atom_count", receptor.atom_count)
        )
        original_ligand_count = int(
            lig_h_info.get("orig_atom_count", ligand.atom_count)
        )
        protonation_summary = {
            "receptor_added_h": int(
                rec_h_info.get(
                    "receptor_added_h",
                    max(0, receptor_charged.atom_count - original_receptor_count),
                )
            ),
            "receptor_total_h": int(
                rec_h_info.get(
                    "receptor_total_h", _hydrogen_count(receptor_charged)
                )
            ),
            "receptor_donors": int(
                rec_h_info.get(
                    "receptor_donors", _polar_donor_count(receptor_charged)
                )
            ),
            "receptor_orig_atom_count": original_receptor_count,
            "ligand_added_h": int(
                lig_h_info.get(
                    "ligand_added_h",
                    max(0, ligand_charged.atom_count - original_ligand_count),
                )
            ),
            "ligand_total_atoms": int(
                lig_h_info.get("ligand_total_atoms", ligand_charged.atom_count)
            ),
            "ligand_total_h": _hydrogen_count(ligand_charged),
            "ligand_orig_atom_count": original_ligand_count,
            "ligand_donors": int(
                lig_h_info.get(
                    "ligand_donors", _polar_donor_count(ligand_charged)
                )
            ),
            "bond_order_method": str(
                lig_h_info.get("bond_order_method", "")
                or lig_h_info.get("ligand_bond_order_method", "")
                or ""
            ),
            "used_rdkit": rdkit_used,
            "method_id": str(lig_h_info.get("method_id", "") or ""),
            "receptor_protonation_method_id": str(
                rec_h_info.get("method_id", "") or ""
            ),
            "ligand_protonation_method_id": str(
                lig_h_info.get("method_id", "") or ""
            ),
            "receptor_polar_charge_method_id": str(
                rec_charge_info.get("method_id", "") or ""
            ),
            "ligand_polar_charge_method_id": str(
                lig_charge_info.get("method_id", "") or ""
            ),
            "pocket_restricted": pocket_center is not None,
            "pocket_radius_angstrom": float(pocket_radius),
            "pocket_center": (
                None if pocket_center is None else list(pocket_center)
            ),
        }
        metadata = {
            "method_id": CHARGE_METHOD_ID,
            "receptor": receptor_info,
            "ligand": ligand_info,
            "ligand_method_id": ligand_method_id,
            "receptor_method_id": receptor_method_id,
            "rdkit_used": rdkit_used,
            "methods": {
                "receptor": receptor_method_id,
                "ligand": ligand_method_id,
            },
            "fallback_reason": fallback_reason,
            "charge_prep_fallback_reason": fallback_reason,
            "bond_inference": dict(bond_info),
            "large_ring_rigid_fallback": False,
            "large_ring_fallback_reason": "",
            "protonation": protonation_summary,
            "bond_order_method": protonation_summary["bond_order_method"],
            "protonation_method_id": protonation_summary["method_id"],
            "polar_charge_method_id": str(
                lig_charge_info.get("method_id", "") or ""
            ),
            "receptor_polar_charge_method_id": str(
                rec_charge_info.get("method_id", "") or ""
            ),
            "ligand_polar_charge_method_id": str(
                lig_charge_info.get("method_id", "") or ""
            ),
            "receptor_protonation_info": dict(rec_h_info),
            "ligand_protonation_info": dict(lig_h_info),
            "receptor_polar_charge_info": dict(rec_charge_info),
            "ligand_polar_charge_info": dict(lig_charge_info),
            "scientifically_validated": False,
            "claim_safe": False,
        }
        return receptor_charged, ligand_charged, metadata
    charged_receptor, receptor_info = assign_partial_charges(
        receptor, role="receptor"
    )
    prepared_ligand, ligand_info = docking_prep.prepare_ligand_chemistry(
        connected_ligand,
        bond_info=bond_info,
    )
    ligand_charges_complete = all(
        atom.partial_charge_e is not None
        and math.isfinite(float(atom.partial_charge_e))
        for atom in prepared_ligand.atoms
    )
    if ligand_charges_complete:
        charged_ligand = prepared_ligand
    else:
        charged_ligand, ligand_info = assign_partial_charges(
            connected_ligand, role="ligand"
        )
        ligand_info = {
            **ligand_info,
            "used_rdkit": False,
            "rdkit_version": "",
            "rdkit_sanitized": False,
            "bond_order_source": "input_or_inferred_single_preserved",
            "aromaticity_source": "input_preserved",
            "fallback_reason": "docking_prep_returned_incomplete_charges",
            "bond_inference": dict(bond_info),
            "chemically_validated": False,
            "scientifically_validated": False,
            "claim_safe": False,
        }
    ligand_method_id = str(ligand_info.get("method_id", ""))
    receptor_method_id = str(receptor_info.get("method_id", ""))
    rdkit_used = bool(ligand_info.get("used_rdkit", False))
    protonation_summary = {
        "receptor_added_h": 0,
        "receptor_total_h": _hydrogen_count(charged_receptor),
        "receptor_donors": _polar_donor_count(charged_receptor),
        "receptor_orig_atom_count": receptor.atom_count,
        "ligand_added_h": 0,
        "ligand_total_atoms": charged_ligand.atom_count,
        "ligand_total_h": _hydrogen_count(charged_ligand),
        "ligand_orig_atom_count": ligand.atom_count,
        "ligand_donors": _polar_donor_count(charged_ligand),
        "bond_order_method": str(
            ligand_info.get("bond_order_method", "")
            or ligand_info.get("bond_order_source", "")
            or "preserved_input"
        ),
        "used_rdkit": rdkit_used,
        "method_id": "",
        "receptor_protonation_method_id": "",
        "ligand_protonation_method_id": "",
        "receptor_polar_charge_method_id": receptor_method_id,
        "ligand_polar_charge_method_id": ligand_method_id,
        "pocket_restricted": False,
        "pocket_radius_angstrom": 0.0,
        "pocket_center": None,
    }
    metadata = {
        "method_id": CHARGE_METHOD_ID,
        "receptor": receptor_info,
        "ligand": ligand_info,
        "ligand_method_id": ligand_method_id,
        "receptor_method_id": receptor_method_id,
        "rdkit_used": rdkit_used,
        "methods": {
            "receptor": receptor_method_id,
            "ligand": ligand_method_id,
        },
        "fallback_reason": str(ligand_info.get("fallback_reason", "")),
        "charge_prep_fallback_reason": str(
            ligand_info.get("fallback_reason", "")
        ),
        "bond_inference": dict(bond_info),
        "large_ring_rigid_fallback": False,
        "large_ring_fallback_reason": "",
        "protonation": protonation_summary,
        "bond_order_method": protonation_summary["bond_order_method"],
        "protonation_method_id": "",
        "polar_charge_method_id": ligand_method_id,
        "receptor_polar_charge_method_id": receptor_method_id,
        "ligand_polar_charge_method_id": ligand_method_id,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    return charged_receptor, charged_ligand, metadata


def build_pocket_definition(
    pocket: Mapping[str, Any],
    *,
    source: str = "",
) -> PocketDefinition:
    """Build an authenticated ``PocketDefinition`` from a pipeline pocket."""
    _ensure_legacy_loaded()

    if not isinstance(pocket, Mapping):
        raise ValueError("pocket must be a mapping with center and size")
    if "center" not in pocket or "size" not in pocket:
        raise ValueError("explicit pocket requires 'center' and 'size'")
    center_values = [float(value) for value in pocket["center"]]
    size_values = [float(value) for value in pocket["size"]]
    if len(center_values) != 3 or len(size_values) != 3:
        raise ValueError("pocket center and size must each contain 3 numbers")
    if not all(math.isfinite(value) for value in center_values + size_values):
        raise ValueError("pocket center and size must be finite")
    if any(value <= 0.0 for value in size_values):
        raise ValueError("pocket size must be strictly positive on every axis")
    half_diagonal = 0.5 * math.sqrt(sum(value * value for value in size_values))
    radius = min(
        MAX_POCKET_RADIUS_ANGSTROM,
        max(MIN_POCKET_RADIUS_ANGSTROM, half_diagonal),
    )
    source_artifact_sha256 = _sha256_json(
        {
            "center": center_values,
            "size": size_values,
            "source": str(source or pocket.get("source", "")),
            "pipeline_pocket_method": f"{POCKET_METHOD_ID}/{POCKET_METHOD_VERSION}",
        }
    )
    return PocketDefinition(
        scope=DockingScope.KNOWN_POCKET,
        method_id=POCKET_METHOD_ID,
        method_version=POCKET_METHOD_VERSION,
        coordinate_frame_id=POCKET_COORDINATE_FRAME_ID,
        center=torch.tensor(center_values, dtype=torch.float64),
        radius_angstrom=float(radius),
        source_artifact_sha256=source_artifact_sha256,
        implementation_source_sha256=_module_source_sha256(),
        metadata={
            "source": str(source or pocket.get("source", "")),
            "pipeline_box_size": size_values,
            "unvalidated_proxy": True,
            "scientifically_validated": False,
            "claim_safe": False,
        },
    )


def _three_floats(value: Any, *, name: str) -> list[float]:
    if is_torch_tensor(value) or isinstance(value, np.ndarray):
        values = [float(item) for item in to_numpy(value, dtype=np.float64).reshape(-1).tolist()]
    else:
        try:
            values = [float(item) for item in value]
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must contain three finite numbers") from exc
    if len(values) != 3 or not all(math.isfinite(item) for item in values):
        raise ValueError(f"{name} must contain three finite numbers")
    return values


def _pocket_crop_geometry(
    pocket: Mapping[str, Any] | Any,
    *,
    pair_cutoff_angstrom: float,
    margin_angstrom: float,
) -> tuple[list[float], float, float]:
    """Return ``(center, base_geometry_radius, crop_radius)`` conservatively."""

    if not math.isfinite(float(pair_cutoff_angstrom)) or pair_cutoff_angstrom < 0.0:
        raise ValueError("pair_cutoff_angstrom must be finite and non-negative")
    if not math.isfinite(float(margin_angstrom)) or margin_angstrom < 0.0:
        raise ValueError("margin_angstrom must be finite and non-negative")
    center_raw: Any = None
    size_raw: Any = None
    box_low_raw: Any = None
    box_high_raw: Any = None
    radius_raw: Any = None
    if isinstance(pocket, Mapping):
        center_raw = pocket.get("center")
        size_raw = pocket.get("size")
        box_low_raw = pocket.get("box_low")
        box_high_raw = pocket.get("box_high")
        radius_raw = pocket.get("radius_angstrom")
    else:
        # Legacy PocketDefinition-compatible object support without importing
        # authority/torch for the zero-torch mapping pocket path.
        if hasattr(pocket, "center") and hasattr(pocket, "radius_angstrom") and not hasattr(pocket, "size"):
            center_raw = pocket.center
            radius_raw = pocket.radius_angstrom
        else:
            center_raw = getattr(pocket, "center", None)
            size_raw = getattr(pocket, "size", None)
            box_low_raw = getattr(pocket, "box_low", None)
            box_high_raw = getattr(pocket, "box_high", None)
            radius_raw = getattr(pocket, "radius_angstrom", None)
    if (
        box_low_raw is not None
        and box_high_raw is not None
        and size_raw is None
        and radius_raw is None
    ):
        low = _three_floats(box_low_raw, name="pocket box_low")
        high = _three_floats(box_high_raw, name="pocket box_high")
        size_values = [high[i] - low[i] for i in range(3)]
        if any(value < 0.0 for value in size_values):
            raise ValueError("pocket box_low must not exceed box_high")
        center = (
            _three_floats(center_raw, name="pocket center")
            if center_raw is not None
            else [0.5 * (low[i] + high[i]) for i in range(3)]
        )
        base_radius = 0.5 * math.sqrt(
            sum(value * value for value in size_values)
        )
    elif center_raw is not None and radius_raw is not None and size_raw is None:
        center = _three_floats(center_raw, name="pocket center")
        try:
            base_radius = float(radius_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "pocket radius_angstrom must be a finite positive number"
            ) from exc
        if not math.isfinite(base_radius) or base_radius <= 0.0:
            raise ValueError(
                "pocket radius_angstrom must be a finite positive number"
            )
    elif center_raw is not None and size_raw is not None:
        center = _three_floats(center_raw, name="pocket center")
        size_values = _three_floats(size_raw, name="pocket size")
        if any(value <= 0.0 for value in size_values):
            raise ValueError("pocket size must be strictly positive on every axis")
        base_radius = 0.5 * math.sqrt(
            sum(value * value for value in size_values)
        )
    else:
        raise ValueError(
            "pocket must provide center and size, box_low/box_high, or "
            "center and radius_angstrom"
        )
    crop_radius = float(base_radius) + float(pair_cutoff_angstrom) + float(
        margin_angstrom
    )
    if not math.isfinite(crop_radius) or crop_radius <= 0.0:
        raise ValueError("pocket crop radius must be finite and positive")
    return center, float(base_radius), crop_radius


def crop_receptor_to_pocket(
    receptor: AllAtomSystem,
    pocket: Mapping[str, Any] | PocketDefinition | Any,
    *,
    pair_cutoff_angstrom: float = 8.0,
    margin_angstrom: float = 4.0,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    """Crop a receptor to complete residues near a pocket.

    A residue is kept when any of its atoms lies within
    ``pocket_geometry_radius + pair_cutoff_angstrom + margin_angstrom`` of
    the pocket center.  For a box pocket the geometry radius is the box half
    diagonal; for a ``PocketDefinition`` it is ``radius_angstrom``.  Because
    the authority/scorer receptor subset selects atoms within
    ``authority_pocket_radius + 4``, the crop always includes every atom the
    full-receptor authority could select, while preserving complete residues,
    original atom ordering, bond topology, and all assigned atom fields
    (partial charges, formal charges, aromaticity, element, metadata).

    The input system is never mutated.  If every residue is already inside
    the crop radius, the input is returned unchanged so repeated cropping is
    an idempotent no-op.  Returned metadata is explicitly unvalidated:
    ``chemically_validated`` and ``claim_safe`` are always ``False``.
    """

    if not isinstance(receptor, AllAtomSystem):
        raise TypeError("receptor must be an AllAtomSystem")
    if receptor.atom_count < 1:
        raise ValueError("receptor must contain at least one atom")
    if receptor.model_count < 1:
        raise ValueError("receptor must contain at least one coordinate model")
    center, _base_radius, crop_radius = _pocket_crop_geometry(
        pocket,
        pair_cutoff_angstrom=float(pair_cutoff_angstrom),
        margin_angstrom=float(margin_angstrom),
    )
    for position, atom in enumerate(receptor.atoms):
        if int(atom.index) != position:
            raise ValueError("receptor atom indices must be canonical and sequential")
    residue_lookup = {int(residue.index): residue for residue in receptor.residues}
    if len(residue_lookup) != len(receptor.residues):
        raise ValueError("receptor contains duplicate residue indices")
    residue_atom_indices: dict[int, list[int]] = {
        int(residue.index): [] for residue in receptor.residues
    }
    for atom in receptor.atoms:
        residue_index = int(atom.residue_index)
        if residue_index not in residue_lookup:
            raise ValueError("receptor atom references an unknown residue")
        residue_atom_indices[residue_index].append(int(atom.index))
    if not receptor.residues:
        raise ValueError("receptor must contain at least one residue")

    coords_np = to_numpy(receptor.coordinates[0], dtype=np.float64)
    center_np = np.asarray(center, dtype=np.float64)
    relative = coords_np - center_np
    distances = np.linalg.norm(relative, axis=-1)
    selected_residue_indices: list[int] = []
    residue_distances: list[tuple[float, int]] = []
    native_used = False
    native = _rust_app_pipeline_module(
        "app_residue_distance_filter"
    )
    if native is not None:
        try:
            flat_indices: list[int] = []
            offsets: list[int] = [0]
            residue_ids: list[int] = []
            for residue in receptor.residues:
                members = residue_atom_indices[int(residue.index)]
                if not members:
                    continue
                flat_indices.extend(int(value) for value in members)
                offsets.append(len(flat_indices))
                residue_ids.append(int(residue.index))
            if not residue_ids:
                raise ValueError(
                    "receptor has no non-empty residues to crop"
                )
            selected_ids, minimum_distances = (
                native.app_residue_distance_filter(
                    np.asarray(coords_np, dtype=np.float64),
                    center_np,
                    np.asarray(flat_indices, dtype=np.int64),
                    np.asarray(offsets, dtype=np.int64),
                    np.asarray(residue_ids, dtype=np.int64),
                    float(crop_radius),
                )
            )
            selected_residue_indices = [
                int(value)
                for value in np.asarray(selected_ids).tolist()
            ]
            residue_distances = [
                (float(distance), int(residue_id))
                for distance, residue_id in zip(
                    np.asarray(minimum_distances).tolist(),
                    residue_ids,
                )
            ]
            native_used = True
        except Exception:
            selected_residue_indices = []
            residue_distances = []
            native_used = False
    if not native_used:
        for residue in receptor.residues:
            members = residue_atom_indices[int(residue.index)]
            if not members:
                continue
            minimum_distance = float(
                np.min(distances[np.asarray(members, dtype=np.int64)])
            )
            residue_distances.append(
                (minimum_distance, int(residue.index))
            )
            if minimum_distance <= crop_radius + 1.0e-12:
                selected_residue_indices.append(int(residue.index))
    if not selected_residue_indices:
        # Fallback: keep the residue closest to the pocket center so the
        # cropped system is always non-empty (authority may still reject a
        # receptor with no atoms inside its own bounded support radius).
        if not residue_distances:
            raise ValueError("receptor has no non-empty residues to crop")
        _minimum_distance, nearest_index = min(
            residue_distances, key=lambda item: (item[0], item[1])
        )
        selected_residue_indices = [nearest_index]
    selected_residue_indices.sort()
    selected_residues = [
        residue_lookup[index] for index in selected_residue_indices
    ]
    selected_atom_indices = sorted(
        atom_index
        for residue_index in selected_residue_indices
        for atom_index in residue_atom_indices[residue_index]
    )
    metadata: dict[str, Any] = {
        "original_atom_count": int(receptor.atom_count),
        "cropped_atom_count": int(len(selected_atom_indices)),
        "original_residue_count": int(len(receptor.residues)),
        "cropped_residue_count": int(len(selected_residues)),
        "crop_radius_angstrom": float(crop_radius),
        "pair_cutoff_angstrom": float(pair_cutoff_angstrom),
        "margin_angstrom": float(margin_angstrom),
        "residue_criterion": "complete_residues_any_atom_within_crop_radius",
        "chemically_validated": False,
        "claim_safe": False,
    }
    if len(selected_atom_indices) == receptor.atom_count:
        # Idempotent no-op: no atom or residue was removed.  Returning the
        # immutable input avoids nested provenance updates and keeps scores
        # bit-identical when an already-cropped receptor is cropped again.
        return receptor, metadata

    old_to_new_atom = {
        old_index: new_index
        for new_index, old_index in enumerate(selected_atom_indices)
    }
    old_to_new_residue = {
        int(residue.index): new_index
        for new_index, residue in enumerate(selected_residues)
    }
    _mt = molecular_types_for(receptor)
    Atom, Bond, Chain, Residue = _mt.Atom, _mt.Bond, _mt.Chain, _mt.Residue

    chain_by_index = {int(chain.index): chain for chain in receptor.chains}
    new_chains = []
    old_to_new_chain: dict[int, int] = {}
    for chain in receptor.chains:
        kept = [
            old_to_new_residue[int(residue.index)]
            for residue in selected_residues
            if int(residue.chain_index) == int(chain.index)
        ]
        if not kept:
            continue
        new_chain_index = len(new_chains)
        old_to_new_chain[int(chain.index)] = new_chain_index
        new_chains.append(
            Chain(
                index=new_chain_index,
                chain_id=chain.chain_id,
                residue_indices=tuple(kept),
                entity_id=chain.entity_id,
                metadata=chain.metadata,
            )
        )
    new_residues = []
    for new_index, residue in enumerate(selected_residues):
        old_chain_index = int(residue.chain_index)
        if old_chain_index not in old_to_new_chain:
            if old_chain_index not in chain_by_index:
                raise ValueError("receptor residue references an unknown chain")
            raise ValueError("receptor crop lost a residue chain unexpectedly")
        members = sorted(
            old_to_new_atom[int(atom_index)]
            for atom_index in residue.atom_indices
            if int(atom_index) in old_to_new_atom
        )
        if not members:
            members = sorted(
                old_to_new_atom[int(atom_index)]
                for atom_index in residue_atom_indices[int(residue.index)]
            )
        new_residues.append(
            Residue(
                index=new_index,
                name=residue.name,
                chain_index=old_to_new_chain[old_chain_index],
                sequence_number=residue.sequence_number,
                atom_indices=tuple(members),
                insertion_code=residue.insertion_code,
                entity_type=residue.entity_type,
                hetero=residue.hetero,
                metadata=residue.metadata,
            )
        )
    new_atoms = []
    for old_index in selected_atom_indices:
        atom = receptor.atoms[old_index]
        new_atoms.append(
            Atom(
                index=old_to_new_atom[old_index],
                name=atom.name,
                element=atom.element,
                atomic_number=atom.atomic_number,
                residue_index=old_to_new_residue[int(atom.residue_index)],
                formal_charge=atom.formal_charge,
                partial_charge_e=atom.partial_charge_e,
                mass_da=atom.mass_da,
                isotope_mass_number=atom.isotope_mass_number,
                serial=atom.serial,
                altloc=atom.altloc,
                occupancy=atom.occupancy,
                b_factor=atom.b_factor,
                aromatic=atom.aromatic,
                stereo=atom.stereo,
                metadata=atom.metadata,
            )
        )
    new_bonds = []
    for bond in receptor.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if first not in old_to_new_atom or second not in old_to_new_atom:
            continue
        new_first = old_to_new_atom[first]
        new_second = old_to_new_atom[second]
        if new_first > new_second:
            new_first, new_second = new_second, new_first
        new_bonds.append(
            Bond(
                index=len(new_bonds),
                atom_i=new_first,
                atom_j=new_second,
                order=bond.order,
                aromatic=bond.aromatic,
                stereo=bond.stereo,
                source=bond.source,
                metadata=bond.metadata,
            )
        )
    cropped_np = receptor.coordinates_np[:, selected_atom_indices, :]
    cropped_coordinates = array_like(cropped_np, receptor.coordinates)
    parent_sha256 = canonical_system_sha256(receptor)
    crop_metadata = {
        **dict(receptor.metadata),
        **metadata,
        "receptor_crop": dict(metadata),
    }
    provenance_metadata = {
        **dict(receptor.provenance.metadata),
        **metadata,
        "receptor_crop": dict(metadata),
    }
    cropped = replace(
        receptor,
        atoms=tuple(new_atoms),
        bonds=tuple(new_bonds),
        residues=tuple(new_residues),
        chains=tuple(new_chains),
        coordinates=cropped_coordinates,
        provenance=replace(
            receptor.provenance,
            operations=(
                *receptor.provenance.operations,
                POCKET_RECEPTOR_CROP_OPERATION_ID,
            ),
            parent_sha256=(*receptor.provenance.parent_sha256, parent_sha256),
            transformation_chain_verified=False,
            chemistry_validated=False,
            scientifically_validated=False,
            product_qualified=False,
            metadata=provenance_metadata,
        ),
        metadata=crop_metadata,
    )
    return cropped, metadata


def _is_large_ring_authority_error(exc: BaseException) -> bool:
    _ensure_legacy_loaded()
    if isinstance(exc, UnsupportedLargeRingSystemError):
        return True
    if not isinstance(exc, DockingAuthorityError):
        return False
    message = str(exc).lower()
    return (
        "large ring" in message
        or "macrocycle" in message
        or ("ring" in message and "conservatively rejects" in message)
        or "ring systems with" in message
    )


def _rigid_fallback_bond_dispositions(
    ligand_system: AllAtomSystem,
    *,
    ring_bond_pairs: frozenset[tuple[int, int]],
    adjacency: tuple[tuple[int, ...], ...],
) -> tuple[tuple[int, int, str], ...]:
    """Assign every ligand bond a non-rotatable receipt disposition.

    The Engine v2 receipt schema has no "rigid_core_fallback" disposition and
    hard-rejects ring-system counts >=12, so this rigid-core adapter records
    no ring fields in the receipt and marks every bond non-rotatable.  The
    actual large-ring topology is recorded in problem/session metadata.
    """

    pair_to_bond = {
        tuple(sorted((int(bond.atom_i), int(bond.atom_j)))): bond
        for bond in ligand_system.bonds
    }
    heavy_degrees = tuple(
        sum(
            ligand_system.atoms[neighbour].element.upper() != "H"
            for neighbour in adjacency[index]
        )
        for index in range(ligand_system.atom_count)
    )
    dispositions: list[tuple[int, int, str]] = []
    for pair in sorted(pair_to_bond):
        first, second = pair
        bond = pair_to_bond[pair]
        first_element = ligand_system.atoms[first].element.upper()
        second_element = ligand_system.atoms[second].element.upper()
        stereo = str(getattr(bond, "stereo", "none") or "none").strip().lower()
        if first_element == "H" or second_element == "H":
            disposition = "hydrogen_bond"
        elif bool(getattr(bond, "aromatic", False)):
            disposition = "aromatic_bond"
        elif not math.isclose(
            float(getattr(bond, "order", 1.0)),
            1.0,
            rel_tol=0.0,
            abs_tol=1.0e-6,
        ):
            disposition = "non_single_bond"
        elif pair in ring_bond_pairs:
            # Receipt ring fields cannot represent macrocycles (hard max 11).
            disposition = "non_single_bond"
        elif stereo not in {"", "none", "unspecified", "unknown"}:
            disposition = "stereo_constrained_bond"
        elif heavy_degrees[first] <= 1 or heavy_degrees[second] <= 1:
            disposition = "terminal_heavy_atom"
        else:
            # Force rigid-core treatment: no bond may be "rotatable" when
            # rotatable_mask is all false.
            disposition = "stereo_constrained_bond"
        dispositions.append((first, second, disposition))
    return tuple(dispositions)


def _build_large_ring_rigid_fallback_authority(
    receptor_system: AllAtomSystem,
    ligand_system: AllAtomSystem,
    pocket: PocketDefinition,
    *,
    receptor_model_index: int = 0,
    ligand_model_index: int = 0,
    receptor_margin_angstrom: float = 4.0,
    fallback_reason: str = "",
) -> AuthenticatedDockingProblem:
    """Build a conservative rigid-core authenticated problem when Engine v2
    rejects a macrocycle-sized ring system.

    Everything except the torsion search space mirrors
    ``build_authenticated_known_pocket_docking_problem`` and its element-aware
    wrapper: same systems, hashes, receptor subset, exclusions, chirality,
    validity policy and contact policy.  All ligand internal torsions are
    disabled (rotatable_mask all false), so the product can still score and
    rigidly place the known crystal pose without claiming ring sampling.
    """
    _ensure_legacy_loaded()

    if not isinstance(pocket, PocketDefinition):
        raise TypeError("pocket must be PocketDefinition")
    if receptor_system.atom_count > 200_000:
        raise DockingAuthorityError("receptor atom count exceeds the authority bound")
    if ligand_system.atom_count > AUTHENTICATED_DOCKING_MAX_LIGAND_ATOMS:
        raise DockingAuthorityError("ligand atom count exceeds the authority bound")
    if len(ligand_system.bonds) > AUTHENTICATED_DOCKING_MAX_LIGAND_BONDS:
        raise DockingAuthorityError("ligand bond count exceeds the authority bound")
    receptor_coordinates = _authority_frame(
        receptor_system,
        model_index=receptor_model_index,
        name="receptor_system",
    )
    ligand_coordinates = _authority_frame(
        ligand_system,
        model_index=ligand_model_index,
        name="ligand_system",
    )
    atom_count = ligand_system.atom_count
    adjacency = _adjacency(ligand_system)
    parent = [-2] * atom_count
    parent[0] = -1
    order: list[int] = []
    queue: deque[int] = deque([0])
    while queue:
        node = queue.popleft()
        order.append(node)
        for neighbour in adjacency[node]:
            if parent[neighbour] == -2:
                parent[neighbour] = node
                queue.append(neighbour)
    if len(order) != atom_count:
        raise DockingAuthorityError(
            "authoritative docking requires one connected ligand component"
        )
    local_offsets = torch.zeros((atom_count, 3), dtype=torch.float64)
    local_axes = torch.zeros((atom_count, 3), dtype=torch.float64)
    local_axes[:, 2] = 1.0
    for child, ancestor in enumerate(parent):
        if ancestor < 0:
            continue
        offset = ligand_coordinates[child] - ligand_coordinates[ancestor]
        norm = float(torch.linalg.vector_norm(offset).item())
        if not math.isfinite(norm) or norm <= 1.0e-12:
            raise DockingAuthorityError(
                "ligand tree contains a degenerate parent-child bond"
            )
        local_offsets[child] = offset
        local_axes[child] = offset / norm
    rotatable_mask = torch.zeros(atom_count, dtype=torch.bool)
    search_space = TorsionSearchSpace(
        local_offsets=local_offsets,
        parent=torch.tensor(parent, dtype=torch.long),
        local_axes=local_axes,
        rotatable_mask=rotatable_mask,
        root_positions=ligand_coordinates[[0]].clone().contiguous(),
    )
    reconstructed = torsion_tree_forward_kinematics(
        search_space.local_offsets,
        search_space.parent,
        torch.zeros(atom_count, dtype=torch.float64),
        local_axes=search_space.local_axes,
        root_positions=search_space.root_positions,
    ).coordinates
    maximum_error = float(
        (reconstructed - ligand_coordinates).abs().max().item()
    )
    if maximum_error > AUTHENTICATED_DOCKING_ZERO_TORSION_TOLERANCE_ANGSTROM:
        raise DockingAuthorityError(
            "derived torsion search space does not reproduce the selected ligand model"
        )
    ring_topology = analyze_ligand_ring_topology(ligand_system)
    ring_bond_pairs = frozenset(ring_topology.ring_bond_pairs)
    dispositions = _rigid_fallback_bond_dispositions(
        ligand_system,
        ring_bond_pairs=ring_bond_pairs,
        adjacency=adjacency,
    )
    if len(dispositions) != len(ligand_system.bonds):
        raise DockingAuthorityError(
            "ligand bonds are duplicated or non-canonical for fallback receipt"
        )
    policy = authenticated_docking_derivation_policy_document()
    (
        chemical_graph_sha256,
        indexed_topology_sha256,
        source_bound_topology_sha256,
    ) = _authority_molecular_identity_functions()
    receipt = TorsionSearchSpaceDerivationReceipt(
        ligand_chemical_graph_sha256=chemical_graph_sha256(ligand_system),
        ligand_indexed_topology_sha256=indexed_topology_sha256(ligand_system),
        ligand_source_bound_topology_sha256=source_bound_topology_sha256(
            ligand_system
        ),
        ligand_coordinates_sha256=canonical_coordinates_sha256(ligand_system),
        selected_model_coordinate_sha256=coordinate_fingerprint(
            ligand_coordinates
        ),
        model_index=ligand_model_index,
        atom_count=atom_count,
        bond_count=len(ligand_system.bonds),
        parent_atom_indices=tuple(parent),
        root_atom_indices=tuple(
            index for index, value in enumerate(parent) if value < 0
        ),
        rotatable_child_atom_indices=(),
        rotor_bond_dispositions=dispositions,
        ring_bond_pairs=(),
        rigid_ring_system_atom_indices=(),
        maximum_ring_system_atom_count=0,
        maximum_ring_cycle_size=0,
        search_space_fingerprint_sha256=search_space.fingerprint_sha256,
        zero_torsion_coordinate_sha256=coordinate_fingerprint(reconstructed),
        derivation_policy_sha256=str(policy["policy_sha256"]),
    )
    validity_config = PoseValidityConfig(
        pocket_radius_angstrom=pocket.radius_angstrom,
        policy_id=PUBLIC_BENCHMARK_POSE_VALIDITY_POLICY_ID,
    )
    receptor_subset, receptor_indices = _authority_receptor_subset(
        receptor_coordinates,
        pocket=pocket,
        margin_angstrom=receptor_margin_angstrom,
        ligand_atom_count=atom_count,
        max_cross_checks=validity_config.max_cross_checks,
    )
    receptor_sha = canonical_system_sha256(receptor_system)
    ligand_sha = canonical_system_sha256(ligand_system)
    problem = DockingProblemIdentity(
        receptor_system_sha256=receptor_sha,
        ligand_system_sha256=ligand_sha,
        pocket_definition_sha256=pocket.fingerprint_sha256,
        coordinate_frame_id=pocket.coordinate_frame_id,
        metadata={
            "scope": pocket.scope.value,
            "pocket_method_id": pocket.method_id,
            "pocket_method_version": pocket.method_version,
            "authority_policy_sha256": policy["policy_sha256"],
            "large_ring_rigid_fallback": True,
            "fallback_policy_id": LARGE_RING_RIGID_FALLBACK_POLICY_ID,
            "fallback_reason": str(fallback_reason),
            "actual_ring_bond_count": len(ring_topology.ring_bond_pairs),
            "actual_maximum_ring_system_atom_count": (
                ring_topology.maximum_ring_system_atom_count
            ),
            "actual_maximum_ring_cycle_size": (
                ring_topology.maximum_ring_cycle_size
            ),
            "rigid_core_all_internal_torsions_disabled": True,
            "ring_closure_sampling_performed": False,
            "scientifically_validated": False,
            "claim_safe": False,
        },
    )
    base_validity = PoseValidityContext(
        problem_fingerprint_sha256=problem.fingerprint_sha256,
        reference_coordinates=ligand_coordinates,
        bond_pairs=_authority_bond_pairs(ligand_system),
        excluded_nonbonded_pairs=_authority_derive_exclusions(ligand_system),
        receptor_coordinates=receptor_subset,
        pocket_center=pocket.center,
        chirality_centers=_authority_derive_chirality(
            ligand_system, ligand_coordinates
        ),
        config=validity_config,
    )
    ligand_metal_elements = sorted(
        {
            str(atom.element).strip().upper()
            for atom in ligand_system.atoms
            if str(atom.element).strip().upper()
            in {"NA", "MG", "CA", "CO", "ZN", "FE"}
        }
    )
    if ligand_metal_elements:
        raise UnsupportedVdwElementError(
            "ligand metal coordination requires a separate applicability lane"
        )
    contact_policy = VdwContactPolicy()
    validity_context = ElementAwarePoseValidityContext(
        problem_fingerprint_sha256=base_validity.problem_fingerprint_sha256,
        reference_coordinates=base_validity.reference_coordinates,
        bond_pairs=base_validity.bond_pairs,
        excluded_nonbonded_pairs=base_validity.excluded_nonbonded_pairs,
        receptor_coordinates=base_validity.receptor_coordinates,
        pocket_center=base_validity.pocket_center,
        chirality_centers=base_validity.chirality_centers,
        config=base_validity.config,
        ligand_elements=tuple(atom.element for atom in ligand_system.atoms),
        receptor_elements=tuple(
            receptor_system.atoms[index].element for index in receptor_indices
        ),
        contact_policy=contact_policy,
    )
    authority = AuthenticatedDockingProblem(
        problem=problem,
        pocket=pocket,
        search_space=search_space,
        search_space_receipt=receipt,
        validity_context=validity_context,
        receptor_atom_indices=receptor_indices,
        receptor_model_index=receptor_model_index,
        ligand_model_index=ligand_model_index,
        authority_policy_sha256=str(policy["policy_sha256"]),
        receptor_system_sha256=receptor_sha,
        ligand_system_sha256=ligand_sha,
    )
    authority.input_receipt_sha256
    return authority


def _legacy_rust_scorer_context_adapter(
    legacy_context_class: Any,
) -> Any:
    """Adapt the installed 24-argument native scorer ABI to scorer_v1's 27.

    Some environments ship a ``betelgeuze_engine_v2_native`` extension built
    against the earlier 24-argument ``NativeScorerContext`` signature while
    the repository's ``scorer_v1`` Python code passes 27 arguments (including
    source/receipt identities and the ligand reference coordinates).  The
    scoring kernel is identical; the only extra inputs needed by the legacy
    constructor are the ligand reference dihedrals and reference internal vdW,
    which are deterministic functions of arguments already supplied.  This
    adapter reconstructs those two values and delegates to the installed
    native kernel.  If the native extension has a different/incompatible
    layout, construction fails and ``build_scoring_session`` falls back to the
    Python reference scorer.
    """

    import numpy as np

    def dihedral(coordinates: Any, quad: Sequence[int]) -> float:
        first, second, third, fourth = (
            coordinates[int(index)] for index in quad
        )
        middle = third - second
        middle_norm = float(np.linalg.norm(middle))
        if middle_norm <= 1.0e-12:
            raise ValueError("rotor geometry contains a degenerate central bond")
        axis = middle / middle_norm
        left = first - second
        right = fourth - third
        left = left - float(np.dot(left, axis)) * axis
        right = right - float(np.dot(right, axis)) * axis
        left_norm = float(np.linalg.norm(left))
        right_norm = float(np.linalg.norm(right))
        if min(left_norm, right_norm) <= 1.0e-12:
            raise ValueError("rotor geometry lacks a stable dihedral anchor")
        left = left / left_norm
        right = right / right_norm
        sine = float(np.dot(np.cross(left, right), axis))
        cosine = float(np.dot(left, right))
        return math.atan2(sine, cosine)

    def reference_internal_vdw(
        coordinates: Any,
        radii: Any,
        epsilons: Any,
        exclusions: Any,
    ) -> float:
        excluded = {
            tuple(sorted((int(pair[0]), int(pair[1]))))
            for pair in exclusions
        }
        count = int(coordinates.shape[0])
        value = 0.0
        for first in range(count):
            for second in range(first + 1, count):
                if (first, second) in excluded:
                    continue
                distance = float(
                    np.linalg.norm(coordinates[first] - coordinates[second])
                )
                if distance <= 1.0e-8:
                    value += 1.0e6
                    continue
                sigma = float(radii[first] + radii[second])
                ratio = min(2.0, sigma / distance)
                sixth = ratio**6
                epsilon = math.sqrt(
                    float(epsilons[first]) * float(epsilons[second])
                )
                value += epsilon * (sixth * sixth - 2.0 * sixth)
        return float(value)

    class LegacyScorerContextAdapter:
        def __init__(self, *args: Any) -> None:
            if len(args) != 27:
                raise TypeError(
                    "legacy native scorer adapter expects 27 scorer_v1 arguments"
                )
            (
                _authority_receipt,
                _receptor_sha,
                _ligand_sha,
                _backend_receipt,
                receptor_coordinates,
                ligand_reference_coordinates,
                receptor_charges,
                ligand_charges,
                receptor_radii,
                ligand_radii,
                receptor_epsilons,
                ligand_epsilons,
                receptor_hydrophobic,
                ligand_hydrophobic,
                receptor_acceptors,
                ligand_acceptors,
                receptor_donors,
                ligand_donors,
                ligand_exclusions,
                rotor_quads,
                pocket_center,
                pocket_radius,
                config_values,
                weights,
                max_receptor_pairs,
                max_ligand_pairs,
                thread_count,
            ) = args
            ligand_reference = np.ascontiguousarray(
                np.asarray(ligand_reference_coordinates, dtype=np.float64)
            )
            quads = np.asarray(rotor_quads, dtype=np.int32)
            quad_rows = [
                tuple(int(value) for value in row)
                for row in quads.reshape(-1, 4).tolist()
            ]
            reference_dihedrals = np.asarray(
                [dihedral(ligand_reference, quad) for quad in quad_rows],
                dtype=np.float64,
            )
            internal_vdw = reference_internal_vdw(
                ligand_reference,
                np.asarray(ligand_radii, dtype=np.float64),
                np.asarray(ligand_epsilons, dtype=np.float64),
                (
                    ()
                    if np.asarray(ligand_exclusions).size == 0
                    else np.asarray(ligand_exclusions, dtype=np.int32).reshape(-1, 2)
                ),
            )
            self._context = legacy_context_class(
                receptor_coordinates,
                receptor_charges,
                ligand_charges,
                receptor_radii,
                ligand_radii,
                receptor_epsilons,
                ligand_epsilons,
                receptor_hydrophobic,
                ligand_hydrophobic,
                receptor_acceptors,
                ligand_acceptors,
                receptor_donors,
                ligand_donors,
                ligand_exclusions,
                rotor_quads,
                reference_dihedrals,
                internal_vdw,
                pocket_center,
                pocket_radius,
                config_values,
                weights,
                max_receptor_pairs,
                max_ligand_pairs,
                thread_count,
            )

        def score_batch(self, coordinates: Any) -> Any:
            return self._context.score_batch(coordinates)

    return LegacyScorerContextAdapter


def _default_scorer_backend_options() -> ScorerBackendOptions:
    """Bounded Rayon thread count while preserving per-candidate determinism."""
    _ensure_legacy_loaded()

    cpu_count = os.cpu_count() or 1
    thread_count = max(1, min(MAX_SCORER_THREAD_COUNT, int(cpu_count)))
    return ScorerBackendOptions(
        thread_count=thread_count,
        max_batch_size=MAX_SCORER_BATCH_SIZE,
    )


def _import_native_scorer_module() -> Any:
    """Import the optional native extension; isolated for testability."""

    import betelgeuze_engine_v2_native as native_package

    return native_package


def _scorer_exception_text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _failed_scorer_attempt(
    attempt: str,
    backend: str,
    exc: BaseException,
) -> dict[str, Any]:
    return {
        "attempt": attempt,
        "backend": backend,
        "status": "failed",
        "error": _scorer_exception_text(exc),
        "exception_type": type(exc).__name__,
        "exception_message": str(exc),
    }


def _succeeded_scorer_attempt(attempt: str, backend: str) -> dict[str, Any]:
    return {
        "attempt": attempt,
        "backend": backend,
        "status": "succeeded",
        "error": "",
        "exception_type": "",
        "exception_message": "",
    }


def _build_scoring_scorer(
    authority: AuthenticatedDockingProblem,
    receptor_system: AllAtomSystem,
    ligand_system: AllAtomSystem,
    *,
    config: ScorerV1Config,
) -> tuple[ChemistryPoseScorerV1, dict[str, Any]]:
    """Prefer the native Rust CPU scorer when its ABI is usable, else Python.

    Native construction failures are never silently swallowed: each attempt is
    recorded with its exact exception type/message and, if the Python reference
    scorer is used instead, the combined reason is surfaced as
    ``scorer_backend_fallback_reason``.
    """
    _ensure_legacy_loaded()

    implementation_sha = _scorer_source_sha256()
    options = _default_scorer_backend_options()
    attempts: list[dict[str, Any]] = []
    fallback_errors: list[str] = []

    def record_failure(
        attempt: str,
        exc: BaseException,
        *,
        backend: str = ScorerBackend.RUST_CPU_REQUIRED.value,
    ) -> None:
        _ensure_legacy_loaded()
        attempts.append(_failed_scorer_attempt(attempt, backend, exc))
        fallback_errors.append(_scorer_exception_text(exc))

    def backend_info(
        scorer: ChemistryPoseScorerV1,
        fallback_reason: str,
    ) -> dict[str, Any]:
        _ensure_legacy_loaded()
        return {
            "active": str(scorer.backend.value),
            "requested": ScorerBackend.RUST_CPU_REQUIRED.value,
            "fallback_reason": fallback_reason,
            "attempts": [dict(attempt) for attempt in attempts],
            "options": {
                "thread_count": int(options.thread_count),
                "max_batch_size": int(options.max_batch_size),
                "thread_count_cap": MAX_SCORER_THREAD_COUNT,
                "cpu_count": int(os.cpu_count() or 1),
            },
            "fallback_used": scorer.backend is ScorerBackend.PYTHON_REFERENCE,
        }

    native_package: Any | None = None
    inspect: Any | None = None
    try:
        import inspect as inspect_module

        native_package = _import_native_scorer_module()
        inspect = inspect_module
    except Exception as exc:  # optional native dependency
        record_failure("native_import", exc)
    legacy_adapter = None
    legacy_original = None
    if native_package is not None and inspect is not None:
        try:
            extension = getattr(
                native_package,
                "betelgeuze_engine_v2_native",
                native_package,
            )
            native_context_class = getattr(
                native_package, "NativeScorerContext", None
            )
            if native_context_class is None:
                native_context_class = getattr(
                    extension, "NativeScorerContext", None
                )
            if native_context_class is None:
                raise AttributeError(
                    "native scorer package lacks NativeScorerContext"
                )
            signature = inspect.signature(native_context_class)
            parameter_names = list(signature.parameters)
            if (
                len(parameter_names) == 24
                and parameter_names[0] == "receptor_coordinates"
            ):
                legacy_adapter = _legacy_rust_scorer_context_adapter(
                    native_context_class
                )
                legacy_original = getattr(
                    native_package, "NativeScorerContext", None
                )
                if legacy_original is None:
                    raise RuntimeError(
                        "native package lacks NativeScorerContext export"
                    )
        except Exception as exc:
            record_failure("native_signature_inspection", exc)
            legacy_adapter = None
            legacy_original = None
    if legacy_adapter is not None and legacy_original is not None:
        try:
            native_package.NativeScorerContext = legacy_adapter
            try:
                scorer = ChemistryPoseScorerV1(
                    authority,
                    receptor_system,
                    ligand_system,
                    implementation_source_sha256=implementation_sha,
                    config=config,
                    backend=ScorerBackend.RUST_CPU_REQUIRED,
                    backend_options=options,
                )
            finally:
                native_package.NativeScorerContext = legacy_original
            attempts.append(
                _succeeded_scorer_attempt(
                    "legacy_24_arg_adapter",
                    ScorerBackend.RUST_CPU_REQUIRED.value,
                )
            )
            return scorer, backend_info(scorer, "")
        except Exception as exc:
            record_failure("legacy_24_arg_adapter", exc)
    elif native_package is not None and inspect is not None:
        # No 24-argument legacy adapter was needed; try the repository's
        # direct native scorer ABI (expected 27-argument NativeScorerContext).
        try:
            scorer = ChemistryPoseScorerV1(
                authority,
                receptor_system,
                ligand_system,
                implementation_source_sha256=implementation_sha,
                config=config,
                backend=ScorerBackend.RUST_CPU_REQUIRED,
                backend_options=options,
            )
            attempts.append(
                _succeeded_scorer_attempt(
                    "direct_native",
                    ScorerBackend.RUST_CPU_REQUIRED.value,
                )
            )
            return scorer, backend_info(scorer, "")
        except Exception as exc:
            record_failure("direct_native", exc)
    # If native discovery/import failed, the extension is unavailable for this
    # process; fall through explicitly to the Python reference scorer.
    fallback_reason = "; ".join(dict.fromkeys(fallback_errors))
    scorer = ChemistryPoseScorerV1(
        authority,
        receptor_system,
        ligand_system,
        implementation_source_sha256=implementation_sha,
        config=config,
        backend=ScorerBackend.PYTHON_REFERENCE,
        backend_options=options,
    )
    attempts.append(
        _succeeded_scorer_attempt(
            "python_reference_fallback",
            ScorerBackend.PYTHON_REFERENCE.value,
        )
    )
    return scorer, backend_info(scorer, fallback_reason)


def _balance_receptor_charges_for_scorer(
    receptor_system: AllAtomSystem,
    pocket_definition: PocketDefinition,
    *,
    receptor_margin_angstrom: float = 4.0,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    """Keep the cropped scorer receptor globally charge-conserving.

    Stage 7 protonation conserves total receptor charge by distributing the
    residual across every heavy atom, so an arbitrary complete-residue crop
    can carry a non-zero charge sum even though the whole receptor is neutral.
    ``scorer_v1`` verifies ``sum(partial_charge_e) == sum(formal_charge)`` over
    the whole receptor system passed to it.  To preserve exact score
    equivalence while satisfying that integrity check, the correction is
    applied only to atoms outside the authority/scorer receptor subset
    (``distance > pocket.radius_angstrom + receptor_margin_angstrom``); those
    atoms are never inspected by the scorer context or terms.  All atoms the
    authority can select keep their assigned partial charges untouched.
    """
    _ensure_legacy_loaded()

    if not isinstance(receptor_system, AllAtomSystem):
        raise TypeError("receptor_system must be an AllAtomSystem")
    if not isinstance(pocket_definition, PocketDefinition):
        raise TypeError("pocket_definition must be PocketDefinition")
    partial_charges: list[float] = []
    for atom in receptor_system.atoms:
        if atom.partial_charge_e is None or not math.isfinite(
            float(atom.partial_charge_e)
        ):
            raise ValueError(
                "scorer receptor charges must be complete and finite before "
                "cropping/balancing"
            )
        partial_charges.append(float(atom.partial_charge_e))
    target = float(sum(int(atom.formal_charge) for atom in receptor_system.atoms))
    observed = math.fsum(partial_charges)
    residual = target - observed
    if math.isclose(observed, target, rel_tol=0.0, abs_tol=1.0e-5):
        return receptor_system, {
            "applied": False,
            "changed_atom_count": 0,
            "residual_before_balance": residual,
            "target_formal_charge": target,
        }
    coordinates = (
        receptor_system.coordinates[0]
        .detach()
        .to(dtype=torch.float64, device="cpu")
    )
    center = (
        pocket_definition.center.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    distances = torch.linalg.vector_norm(coordinates - center, dim=-1)
    protected = {
        int(index)
        for index in torch.nonzero(
            distances <= float(pocket_definition.radius_angstrom)
            + float(receptor_margin_angstrom),
            as_tuple=False,
        )
        .reshape(-1)
        .tolist()
    }
    unprotected = [
        index
        for index in range(receptor_system.atom_count)
        if index not in protected
    ]
    if not unprotected:
        # A tiny crop can have every atom inside the authority support radius;
        # if it is not charge-conserving there is no peripheral atom to absorb
        # the residual without changing scored charges.  Let scorer_v1 report
        # its explicit charge-conservation error instead of silently changing
        # a scored atom.
        return receptor_system, {
            "applied": False,
            "changed_atom_count": 0,
            "residual_before_balance": residual,
            "target_formal_charge": target,
            "blocked_reason": "no_unprotected_atoms",
        }
    delta_per_atom = residual / len(unprotected)
    new_charges = list(partial_charges)
    for index in unprotected:
        new_charges[index] += delta_per_atom
    rounding = target - math.fsum(new_charges)
    uncertain = max(unprotected, key=lambda index: (abs(new_charges[index]), -index))
    new_charges[uncertain] += rounding
    if any(not math.isfinite(value) for value in new_charges):
        raise ValueError("receptor charge balancing produced non-finite charges")
    if not math.isclose(math.fsum(new_charges), target, rel_tol=0.0, abs_tol=1.0e-8):
        raise ValueError("receptor charge balancing did not conserve total charge")
    Atom = molecular_types_for(receptor_system).Atom

    unprotected_set = set(unprotected)
    atoms = tuple(
        Atom(
            index=atom.index,
            name=atom.name,
            element=atom.element,
            atomic_number=atom.atomic_number,
            residue_index=atom.residue_index,
            formal_charge=atom.formal_charge,
            partial_charge_e=float(new_charge),
            mass_da=atom.mass_da,
            isotope_mass_number=atom.isotope_mass_number,
            serial=atom.serial,
            altloc=atom.altloc,
            occupancy=atom.occupancy,
            b_factor=atom.b_factor,
            aromatic=atom.aromatic,
            stereo=atom.stereo,
            metadata=atom.metadata,
        )
        if index in unprotected_set
        else atom
        for index, (atom, new_charge) in enumerate(
            zip(receptor_system.atoms, new_charges, strict=True)
        )
    )
    balance_info = {
        "applied": True,
        "changed_atom_count": len(unprotected),
        "protected_authority_atom_count": len(protected),
        "residual_before_balance": residual,
        "target_formal_charge": target,
        "operation_id": SCORER_CHARGE_BALANCE_OPERATION_ID,
        "chemically_validated": False,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    balanced = replace(
        receptor_system,
        atoms=atoms,
        provenance=replace(
            receptor_system.provenance,
            operations=(
                *receptor_system.provenance.operations,
                SCORER_CHARGE_BALANCE_OPERATION_ID,
            ),
            transformation_chain_verified=False,
            chemistry_validated=False,
            scientifically_validated=False,
            product_qualified=False,
            metadata={
                **dict(receptor_system.provenance.metadata),
                "scorer_charge_balance": dict(balance_info),
            },
        ),
        metadata={
            **dict(receptor_system.metadata),
            "scorer_charge_balance": dict(balance_info),
        },
    )
    return balanced, balance_info


def build_scoring_session(
    receptor_system: AllAtomSystem,
    ligand_system: AllAtomSystem,
    pocket_definition: PocketDefinition,
    *,
    config: ScorerV1Config | None = None,
    charge_metadata: Mapping[str, Any] | None = None,
    crop_receptor: bool = True,
    crop_pair_cutoff_angstrom: float = 8.0,
    crop_margin_angstrom: float = 4.0,
) -> DockingScoringSession:
    """Build the authenticated problem and chemistry scorer for charged systems.

    When ``crop_receptor`` is true (the default), the receptor is first cropped
    to complete residues inside the pocket support radius plus pair cutoff and
    margin.  The authority still performs its own conservative receptor subset
    selection on the cropped system, so every atom it could select from the
    full receptor is present with identical coordinates, ordering, charges,
    and chemistry fields.  Already-cropped systems are a no-op.
    """
    _ensure_legacy_loaded()

    if not isinstance(pocket_definition, PocketDefinition):
        raise TypeError("pocket_definition must be PocketDefinition")
    if not isinstance(crop_receptor, bool):
        raise TypeError("crop_receptor must be a bool")
    if crop_receptor:
        receptor_for_scoring, crop_metadata = crop_receptor_to_pocket(
            receptor_system,
            pocket_definition,
            pair_cutoff_angstrom=crop_pair_cutoff_angstrom,
            margin_angstrom=crop_margin_angstrom,
        )
    else:
        receptor_for_scoring = receptor_system
        crop_metadata = {
            "original_atom_count": int(receptor_system.atom_count),
            "cropped_atom_count": int(receptor_system.atom_count),
            "original_residue_count": int(len(receptor_system.residues)),
            "cropped_residue_count": int(len(receptor_system.residues)),
            "crop_radius_angstrom": 0.0,
            "pair_cutoff_angstrom": float(crop_pair_cutoff_angstrom),
            "margin_angstrom": float(crop_margin_angstrom),
            "residue_criterion": "complete_residues_any_atom_within_crop_radius",
            "chemically_validated": False,
            "claim_safe": False,
        }
    prior_crop = dict((charge_metadata or {}).get("receptor_crop", {}) or {})
    effective_crop_metadata = dict(crop_metadata)
    if prior_crop:
        effective_crop_metadata = prior_crop
    elif crop_metadata.get("original_atom_count") == crop_metadata.get(
        "cropped_atom_count"
    ):
        embedded_crop = receptor_system.metadata.get("receptor_crop")
        if isinstance(embedded_crop, Mapping):
            effective_crop_metadata = dict(embedded_crop)
    receptor_for_scoring, charge_balance = _balance_receptor_charges_for_scorer(
        receptor_for_scoring,
        pocket_definition,
    )
    selected_config = (
        ScorerV1Config(
            electrostatics_weight=DEFAULT_ELECTROSTATICS_WEIGHT,
            directional_hbond_weight=DEFAULT_DIRECTIONAL_HBOND_WEIGHT,
            hbond_distance_max_angstrom=DEFAULT_HBOND_DISTANCE_MAX_ANGSTROM,
        )
        if config is None
        else config
    )
    if not isinstance(selected_config, ScorerV1Config):
        raise TypeError("config must be ScorerV1Config")
    large_ring_rigid_fallback = False
    fallback_reason = ""
    try:
        authority = build_element_aware_authenticated_known_pocket_docking_problem(
            receptor_for_scoring,
            ligand_system,
            pocket_definition,
            receptor_margin_angstrom=4.0,
        )
    except (UnsupportedLargeRingSystemError, DockingAuthorityError) as exc:
        if not _is_large_ring_authority_error(exc):
            raise
        large_ring_rigid_fallback = True
        fallback_reason = f"{type(exc).__name__}: {exc}"
        authority = _build_large_ring_rigid_fallback_authority(
            receptor_for_scoring,
            ligand_system,
            pocket_definition,
            receptor_margin_angstrom=4.0,
            fallback_reason=fallback_reason,
        )
    scorer, scorer_backend_info = _build_scoring_scorer(
        authority,
        receptor_for_scoring,
        ligand_system,
        config=selected_config,
    )
    session_metadata = dict(charge_metadata or {})
    session_metadata["large_ring_rigid_fallback"] = bool(
        large_ring_rigid_fallback
    )
    session_metadata["fallback_reason"] = fallback_reason
    session_metadata["hbond_distance_max_angstrom"] = float(
        selected_config.hbond_distance_max_angstrom
    )
    session_metadata["receptor_crop"] = dict(effective_crop_metadata)
    session_metadata["scorer_charge_balance"] = dict(charge_balance)
    session_metadata["scorer_config"] = {
        "electrostatics_weight": float(selected_config.electrostatics_weight),
        "directional_hbond_weight": float(
            selected_config.directional_hbond_weight
        ),
        "typed_vdw_weight": float(selected_config.typed_vdw_weight),
        "hydrophobic_contact_weight": float(
            selected_config.hydrophobic_contact_weight
        ),
        "desolvation_weight": float(selected_config.desolvation_weight),
        "torsion_energy_weight": float(selected_config.torsion_energy_weight),
        "ligand_strain_weight": float(selected_config.ligand_strain_weight),
        "weak_pocket_prior_weight": float(
            selected_config.weak_pocket_prior_weight
        ),
        "electrostatic_dielectric": float(
            selected_config.electrostatic_dielectric
        ),
        "pair_cutoff_angstrom": float(selected_config.pair_cutoff_angstrom),
        "hbond_distance_max_angstrom": float(
            selected_config.hbond_distance_max_angstrom
        ),
        "config_fingerprint_sha256": selected_config.fingerprint_sha256,
        "calibrated": False,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    session_metadata["scorer_backend"] = str(scorer.backend.value)
    session_metadata["scorer_backend_active"] = str(
        scorer_backend_info["active"]
    )
    session_metadata["scorer_backend_fallback_reason"] = str(
        scorer_backend_info["fallback_reason"]
    )
    session_metadata["scorer_backend_attempts"] = [
        dict(attempt) for attempt in scorer_backend_info["attempts"]
    ]
    session_metadata["scorer_backend_options"] = dict(
        scorer_backend_info["options"]
    )
    session_metadata["scorer_backend_requested"] = str(
        scorer_backend_info["requested"]
    )
    session_metadata["scorer_backend_fallback_used"] = bool(
        scorer_backend_info["fallback_used"]
    )
    if large_ring_rigid_fallback:
        session_metadata["large_ring_fallback_reason"] = fallback_reason
    return DockingScoringSession(
        authority=authority,
        receptor_system=receptor_for_scoring,
        ligand_system=ligand_system,
        scorer=scorer,
        context=scorer.context,
        pocket=pocket_definition,
        charge_metadata=session_metadata,
        large_ring_rigid_fallback=large_ring_rigid_fallback,
        fallback_reason=fallback_reason,
        receptor_crop=dict(effective_crop_metadata),
    )


def build_docking_proposal(
    session: DockingScoringSession,
    coordinates: torch.Tensor,
    *,
    proposal_index: int = 0,
    seed: int = 0,
    rotation: torch.Tensor | None = None,
    translation: torch.Tensor | None = None,
) -> DockingProposal:
    """Bind pose coordinates into a complete authenticated proposal state."""
    _ensure_legacy_loaded()

    if not isinstance(session, DockingScoringSession):
        raise TypeError("session must be DockingScoringSession")
    if not isinstance(coordinates, torch.Tensor):
        raise TypeError("coordinates must be a torch.Tensor")
    atom_count = session.ligand_system.atom_count
    coords = (
        coordinates.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    if tuple(coords.shape) != (atom_count, 3):
        raise ValueError(
            f"coordinates must have shape ({atom_count},3), got {tuple(coords.shape)}"
        )
    if not bool(torch.isfinite(coords).all().item()):
        raise ValueError("coordinates must be finite")
    if rotation is None:
        rotation_tensor = torch.eye(3, dtype=torch.float64, device="cpu")
    else:
        rotation_tensor = (
            torch.as_tensor(rotation, dtype=torch.float64, device="cpu")
            .detach()
            .clone()
            .contiguous()
        )
    if tuple(rotation_tensor.shape) != (3, 3):
        raise ValueError("rotation must have shape (3,3)")
    if not bool(torch.isfinite(rotation_tensor).all().item()):
        raise ValueError("rotation must be finite")
    if translation is None:
        translation_tensor = torch.zeros(3, dtype=torch.float64, device="cpu")
    else:
        translation_tensor = (
            torch.as_tensor(translation, dtype=torch.float64, device="cpu")
            .detach()
            .clone()
            .contiguous()
        )
    if tuple(translation_tensor.shape) != (3,):
        raise ValueError("translation must have shape (3,)")
    if not bool(torch.isfinite(translation_tensor).all().item()):
        raise ValueError("translation must be finite")
    torsion_angles = torch.zeros(atom_count, dtype=torch.float64, device="cpu")
    return bind_docking_proposal_state(
        coordinates=coords,
        torsion_angles=torsion_angles,
        rotation=rotation_tensor,
        translation=translation_tensor,
        proposal_index=int(proposal_index),
        seed=int(seed),
        problem_fingerprint_sha256=session.authority.problem.fingerprint_sha256,
        search_space_fingerprint_sha256=(
            session.authority.search_space.fingerprint_sha256
        ),
    )


def scorer_terms_to_dict(terms: ScorerV1Terms) -> dict[str, Any]:
    """Convert ``ScorerV1Terms`` into a clean JSON-ready term decomposition."""
    _ensure_legacy_loaded()

    if not isinstance(terms, ScorerV1Terms):
        raise TypeError("terms must be ScorerV1Terms")
    core = {name: float(getattr(terms, name)) for name in _CORE_TERM_NAMES}
    total = float(terms.total_score)
    for name, value in (*core.items(), ("total_score", total)):
        if not math.isfinite(value):
            raise ValueError(f"score term {name!r} is not finite")
    if not math.isclose(
        total,
        math.fsum(core.values()),
        rel_tol=0.0,
        abs_tol=1.0e-8,
    ):
        raise ValueError("scorer total_score does not match its term decomposition")
    result: dict[str, Any] = dict(core)
    result["total_score"] = total
    for alias, target in _SCORE_TERM_ALIASES.items():
        result[alias] = core[target]
    for name in (
        "hbond_count",
        "hydrophobic_contact_count",
        "buried_polar_count",
        "receptor_candidate_pair_count",
        "ligand_pair_count",
    ):
        value = int(getattr(terms, name))
        if value < 0:
            raise ValueError(f"score count {name!r} must be non-negative")
        result[name] = value
    return result


_SCORE_COUNT_NAMES = (
    "hbond_count",
    "hydrophobic_contact_count",
    "buried_polar_count",
    "receptor_candidate_pair_count",
    "ligand_pair_count",
)


def _scorer_terms_batch_to_dicts(
    terms_rows: Sequence[ScorerV1Terms],
) -> list[dict[str, Any]]:
    _ensure_legacy_loaded()
    rows = tuple(terms_rows)
    if not rows:
        return []
    function = _native_scoring_sidechain_function(
        "scoring_batch_normalize_terms"
    )
    if function is not None:
        try:
            if any(not isinstance(terms, ScorerV1Terms) for terms in rows):
                raise TypeError("terms must be ScorerV1Terms")
            core_matrix = np.asarray(
                [
                    [float(getattr(terms, name)) for name in _CORE_TERM_NAMES]
                    for terms in rows
                ],
                dtype=np.float64,
            )
            totals = np.asarray(
                [float(terms.total_score) for terms in rows],
                dtype=np.float64,
            )
            counts = np.asarray(
                [
                    [int(getattr(terms, name)) for name in _SCORE_COUNT_NAMES]
                    for terms in rows
                ],
                dtype=np.int64,
            )
            core_out, totals_out, counts_out = function(
                core_matrix, totals, counts, 1.0e-8
            )
            core_out = np.asarray(core_out, dtype=np.float64).reshape(
                len(rows), len(_CORE_TERM_NAMES)
            )
            totals_out = np.asarray(totals_out, dtype=np.float64)
            counts_out = np.asarray(counts_out, dtype=np.int64).reshape(
                len(rows), len(_SCORE_COUNT_NAMES)
            )
            results: list[dict[str, Any]] = []
            for index in range(len(rows)):
                core = {
                    name: float(core_out[index, column])
                    for column, name in enumerate(_CORE_TERM_NAMES)
                }
                result: dict[str, Any] = dict(core)
                result["total_score"] = float(totals_out[index])
                for alias, target in _SCORE_TERM_ALIASES.items():
                    result[alias] = core[target]
                for column, name in enumerate(_SCORE_COUNT_NAMES):
                    result[name] = int(counts_out[index, column])
                results.append(result)
            return results
        except Exception:
            pass
    return [scorer_terms_to_dict(terms) for terms in rows]


def aggregate_weighted_score_batch(
    values: Any,
    weights: Any,
    *,
    bias: float = 0.0,
) -> np.ndarray:
    """Batch weighted score aggregation with native Rayon/NumPy fallback."""
    matrix = np.ascontiguousarray(values, dtype=np.float64)
    weight_array = np.ascontiguousarray(weights, dtype=np.float64)
    if matrix.ndim != 2 or weight_array.ndim != 1:
        raise ValueError("weighted score batch shapes are invalid")
    if matrix.shape[1] != weight_array.size:
        raise ValueError("weighted score batch dimension mismatch")
    if not bool(np.isfinite(matrix).all()) or not bool(
        np.isfinite(weight_array).all()
    ):
        raise ValueError("weighted score batch values must be finite")
    if not math.isfinite(float(bias)):
        raise ValueError("bias must be finite")
    function = _native_scoring_sidechain_function("scoring_batch_weighted_sum")
    if function is not None:
        try:
            return np.asarray(
                function(matrix, weight_array, float(bias)),
                dtype=np.float64,
            )
        except Exception:
            pass
    totals = np.full(matrix.shape[0], float(bias), dtype=np.float64)
    for column in range(weight_array.size):
        totals = totals + matrix[:, column] * weight_array[column]
    return totals


def score_pose_terms(
    session: DockingScoringSession,
    coordinates: torch.Tensor,
    *,
    proposal_index: int = 0,
    seed: int = 0,
    rotation: torch.Tensor | None = None,
    translation: torch.Tensor | None = None,
) -> ScorerV1Terms:
    """Score one pose with the real ``ChemistryPoseScorerV1.score_terms``."""
    _ensure_legacy_loaded()

    proposal = build_docking_proposal(
        session,
        coordinates,
        proposal_index=proposal_index,
        seed=seed,
        rotation=rotation,
        translation=translation,
    )
    return session.scorer.score_terms(proposal)


def score_pose_coordinates(
    session: DockingScoringSession,
    coordinates: torch.Tensor,
    *,
    proposal_index: int = 0,
    seed: int = 0,
    rotation: torch.Tensor | None = None,
    translation: torch.Tensor | None = None,
) -> dict[str, Any]:
    """Score one pose and return the clean score-term decomposition dict."""
    _ensure_legacy_loaded()

    terms = score_pose_terms(
        session,
        coordinates,
        proposal_index=proposal_index,
        seed=seed,
        rotation=rotation,
        translation=translation,
    )
    return scorer_terms_to_dict(terms)


def _candidate_value(candidate: Any, name: str, default: Any = None) -> Any:
    if isinstance(candidate, Mapping):
        return candidate.get(name, default)
    return getattr(candidate, name, default)


def _candidate_coordinates(
    candidate: Any,
) -> torch.Tensor:
    _ensure_legacy_loaded()
    raw = _candidate_value(candidate, "coordinates")
    if isinstance(raw, torch.Tensor):
        return (
            raw.detach()
            .to(dtype=torch.float64, device="cpu")
            .clone()
            .contiguous()
        )
    if raw is None:
        raise ValueError("candidate is missing coordinates")
    return (
        torch.as_tensor(raw, dtype=torch.float64, device="cpu")
        .detach()
        .clone()
        .contiguous()
    )


def _batch_failure(
    *,
    index: int,
    candidate_id: Any,
    proposal_index: Any,
    exc: BaseException,
    stage: str,
    batch_error: str = "",
) -> dict[str, Any]:
    return {
        "index": int(index),
        "candidate_id": candidate_id,
        "proposal_index": proposal_index,
        "stage": stage,
        "error": _scorer_exception_text(exc),
        "batch_error": batch_error,
    }


def score_pose_batch(
    session: DockingScoringSession,
    candidates: Sequence[Any],
    *,
    seed: int = 7,
    start_proposal_index: int = 0,
) -> tuple[list[dict[str, Any] | None], list[dict[str, Any]]]:
    """Batch-score docked pose candidates with the native Rayon scorer.

    ``candidates`` is a sequence of mappings or objects exposing
    ``coordinates`` and optionally ``rotation``, ``translation``,
    ``proposal_index`` and ``candidate_id``.  Each candidate becomes a bound
    ``DockingProposal`` (float64 CPU, finite) and chunks of at most
    ``session.scorer.backend_options.max_batch_size`` proposals (64 in
    scorer_v1) are passed directly to ``session.scorer.score_terms_batch``.
    Order is preserved: the returned result list has one entry per input
    candidate (a term dict or ``None`` on candidate-local failure), and the
    failure list carries aligned candidate index / error details.

    If a batch call raises (``score_terms_batch`` aborts on any candidate
    error), the chunk is retried one proposal at a time through
    ``score_batch`` so a single bad candidate cannot discard valid poses.
    """
    _ensure_legacy_loaded()

    if not isinstance(session, DockingScoringSession):
        raise TypeError("session must be DockingScoringSession")
    rows = tuple(candidates)
    results: list[dict[str, Any] | None] = [None] * len(rows)
    failures: list[dict[str, Any]] = []
    if not rows:
        return results, failures
    try:
        max_batch_size = int(session.scorer.backend_options.max_batch_size)
    except Exception:
        max_batch_size = MAX_SCORER_BATCH_SIZE
    max_batch_size = max(1, min(MAX_SCORER_BATCH_SIZE, max_batch_size))

    entries: list[tuple[int, Any, int, DockingProposal]] = []
    for position, candidate in enumerate(rows):
        candidate_id = _candidate_value(candidate, "candidate_id", None)
        raw_proposal_index = _candidate_value(candidate, "proposal_index", None)
        proposal_index: Any = (
            start_proposal_index + position
            if raw_proposal_index is None
            else raw_proposal_index
        )
        try:
            if isinstance(proposal_index, bool):
                raise ValueError("proposal_index must be an integer")
            proposal_index = int(proposal_index)
            coordinates = _candidate_coordinates(candidate)
            rotation = _candidate_value(candidate, "rotation", None)
            translation = _candidate_value(candidate, "translation", None)
            proposal = build_docking_proposal(
                session,
                coordinates,
                proposal_index=proposal_index,
                seed=int(seed),
                rotation=rotation,
                translation=translation,
            )
        except Exception as exc:
            failures.append(
                _batch_failure(
                    index=position,
                    candidate_id=candidate_id,
                    proposal_index=proposal_index,
                    exc=exc,
                    stage="proposal_build",
                )
            )
            continue
        entries.append((position, candidate_id, proposal_index, proposal))

    for chunk_start in range(0, len(entries), max_batch_size):
        chunk = entries[chunk_start : chunk_start + max_batch_size]
        proposals = [entry[3] for entry in chunk]
        batch_error_text = ""
        batch_terms: tuple[ScorerV1Terms, ...] | None = None
        try:
            terms_rows = session.scorer.score_terms_batch(proposals)
            if len(terms_rows) != len(proposals):
                raise ValueError(
                    "score_terms_batch returned a mismatched row count"
                )
            batch_terms = tuple(terms_rows)
        except Exception as exc:
            batch_error_text = _scorer_exception_text(exc)
        if batch_terms is not None:
            try:
                batch_dicts = _scorer_terms_batch_to_dicts(batch_terms)
                if len(batch_dicts) != len(chunk):
                    raise ValueError(
                        "batch term conversion returned a mismatched row count"
                    )
            except Exception as batch_conversion_exc:
                batch_dicts = [None] * len(chunk)
                batch_conversion_error = _scorer_exception_text(
                    batch_conversion_exc
                )
                for entry, terms in zip(chunk, batch_terms, strict=True):
                    position, candidate_id, proposal_index, _proposal = entry
                    try:
                        results[position] = scorer_terms_to_dict(terms)
                    except Exception as exc:
                        failures.append(
                            _batch_failure(
                                index=position,
                                candidate_id=candidate_id,
                                proposal_index=proposal_index,
                                exc=exc,
                                stage="batch_term_conversion",
                                batch_error=batch_conversion_error,
                            )
                        )
                continue
            for entry, term_dict in zip(chunk, batch_dicts, strict=True):
                position, candidate_id, proposal_index, _proposal = entry
                results[position] = term_dict
            continue
        # Isolate candidate-local failures in this chunk through score_batch.
        for entry in chunk:
            position, candidate_id, proposal_index, proposal = entry
            try:
                outcomes = session.scorer.score_batch((proposal,))
                if len(outcomes) != 1:
                    raise ValueError(
                        "score_batch returned a mismatched outcome count"
                    )
                outcome = outcomes[0]
                if outcome.error is not None:
                    raise outcome.error
                if not isinstance(outcome.evidence, ScorerV1Terms):
                    raise ValueError(
                        "score_batch outcome lacks ScorerV1Terms evidence"
                    )
                results[position] = scorer_terms_to_dict(outcome.evidence)
            except Exception as exc:
                failures.append(
                    _batch_failure(
                        index=position,
                        candidate_id=candidate_id,
                        proposal_index=proposal_index,
                        exc=exc,
                        stage="per_proposal_isolation",
                        batch_error=batch_error_text,
                    )
                )
    failures.sort(key=lambda item: int(item["index"]))
    return results, failures


def _epsilon_from_atom_type(atom_type: str) -> float:
    element, geometry, charge_class = str(atom_type).split(":")
    base = float(_EPSILON_BY_ELEMENT.get(element, 0.12))
    geometry_scale = 1.05 if geometry == "aromatic" else 1.0
    charge_scale = 0.9 if charge_class != "neutral" else 1.0
    return base * geometry_scale * charge_scale


def _feature_tensor(
    rows: Sequence[Sequence[int]],
    *,
    width: int,
) -> tuple[torch.Tensor, ...]:
    _ensure_legacy_loaded()
    if not rows:
        return tuple(
            torch.empty((0,), dtype=torch.long)
            for _ in range(width)
        )
    columns = tuple(
        torch.tensor([int(row[column]) for row in rows], dtype=torch.long)
        for column in range(width)
    )
    return columns


def build_chemistry_objective(
    session: DockingScoringSession,
) -> Callable[[torch.Tensor], P0ObjectiveSample]:
    """Return a vectorized differentiable refinement objective for a session.

    The returned callable accepts ligand coordinates ``(N,3)`` and returns a
    ``P0ObjectiveSample`` carrying the smooth chemistry-aware objective value
    and its Cartesian gradient.  It reflects the scorer-v1 feature context
    (typed LJ/steric, screened electrostatics, directional hydrogen bonds,
    hydrophobic and polar contacts, ligand internal nonbonded strain, and a
    weak pocket prior), but is only a refinement guide; final ranking uses
    ``ChemistryPoseScorerV1.score_terms``.
    """
    _ensure_legacy_loaded()

    if not isinstance(session, DockingScoringSession):
        raise TypeError("session must be DockingScoringSession")
    validity = session.authority.validity_context
    if not isinstance(validity, ElementAwarePoseValidityContext):
        raise TypeError("scoring session requires element-aware validity context")
    context = session.context
    config = session.scorer.config
    receptor_coordinates = (
        validity.receptor_coordinates.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    receptor_count = int(receptor_coordinates.shape[0])
    ligand_count = session.ligand_system.atom_count
    if len(context.receptor_atom_types) != receptor_count:
        raise ValueError("scorer receptor context dimensions do not match validity")
    if len(context.ligand_atom_types) != ligand_count:
        raise ValueError("scorer ligand context dimensions do not match ligand")
    ligand_elements = tuple(str(value).upper() for value in validity.ligand_elements)
    receptor_elements = tuple(
        str(value).upper() for value in validity.receptor_elements
    )
    policy = validity.contact_policy
    ligand_radii = torch.tensor(
        [float(policy.radius(element)) for element in validity.ligand_elements],
        dtype=torch.float64,
    )
    receptor_radii = torch.tensor(
        [float(policy.radius(element)) for element in validity.receptor_elements],
        dtype=torch.float64,
    )
    ligand_eps = torch.tensor(
        [_epsilon_from_atom_type(value) for value in context.ligand_atom_types],
        dtype=torch.float64,
    )
    receptor_eps = torch.tensor(
        [_epsilon_from_atom_type(value) for value in context.receptor_atom_types],
        dtype=torch.float64,
    )
    ligand_charges = torch.tensor(
        [float(value) for value in context.ligand_partial_charges_e],
        dtype=torch.float64,
    )
    receptor_charges = torch.tensor(
        [float(value) for value in context.receptor_partial_charges_e],
        dtype=torch.float64,
    )
    sigma = ligand_radii[:, None] + receptor_radii[None, :]
    eps_mix = torch.sqrt(ligand_eps[:, None] * receptor_eps[None, :])

    ligand_hydrophobic = torch.zeros(ligand_count, dtype=torch.float64)
    if context.ligand_hydrophobic:
        ligand_hydrophobic[list(context.ligand_hydrophobic)] = 1.0
    receptor_hydrophobic = torch.zeros(receptor_count, dtype=torch.float64)
    if context.receptor_hydrophobic:
        receptor_hydrophobic[list(context.receptor_hydrophobic)] = 1.0
    hydrophobic_mask = ligand_hydrophobic[:, None] * receptor_hydrophobic[None, :]

    ligand_polar = torch.tensor(
        [1.0 if element in _POLAR_ELEMENTS else 0.0 for element in ligand_elements],
        dtype=torch.float64,
    )
    receptor_polar = torch.tensor(
        [
            1.0 if element in _POLAR_ELEMENTS else 0.0
            for element in receptor_elements
        ],
        dtype=torch.float64,
    )
    polar_mask = ligand_polar[:, None] * receptor_polar[None, :]

    ligand_donor_heavy, ligand_donor_hydrogen = _feature_tensor(
        context.ligand_donors, width=2
    )
    receptor_donor_heavy, receptor_donor_hydrogen = _feature_tensor(
        context.receptor_donors, width=2
    )
    receptor_acceptors = torch.tensor(
        [int(value) for value in context.receptor_acceptors], dtype=torch.long
    )
    ligand_acceptors = torch.tensor(
        [int(value) for value in context.ligand_acceptors], dtype=torch.long
    )

    excluded_pairs = {
        tuple(sorted((int(first), int(second))))
        for first, second in validity.excluded_nonbonded_pairs
    }
    nonbonded_mask = None
    native_mask = _rust_app_pipeline_module("app_nonbonded_mask")
    if native_mask is not None:
        try:
            sorted_pairs = sorted(excluded_pairs)
            excluded_i = np.asarray(
                [pair[0] for pair in sorted_pairs], dtype=np.int64
            )
            excluded_j = np.asarray(
                [pair[1] for pair in sorted_pairs], dtype=np.int64
            )
            mask_array = native_mask.app_nonbonded_mask(
                int(ligand_count), excluded_i, excluded_j
            )
            nonbonded_mask = torch.from_numpy(
                np.asarray(mask_array, dtype=np.float64)
            )
        except Exception:
            nonbonded_mask = None
    if nonbonded_mask is None:
        nonbonded_mask = torch.zeros(
            (ligand_count, ligand_count), dtype=torch.float64
        )
        for first in range(ligand_count):
            for second in range(first + 1, ligand_count):
                if (first, second) not in excluded_pairs:
                    nonbonded_mask[first, second] = 1.0
    ligand_sigma = ligand_radii[:, None] + ligand_radii[None, :]
    ligand_eps_mix = torch.sqrt(ligand_eps[:, None] * ligand_eps[None, :])

    cutoff = float(config.pair_cutoff_angstrom)
    hbond_max = float(config.hbond_distance_max_angstrom)
    hbond_pull_cutoff = min(cutoff, hbond_max + 1.5)
    dielectric = float(config.electrostatic_dielectric)
    pocket_center = (
        session.authority.pocket.center.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    pocket_radius = float(session.authority.pocket.radius_angstrom)

    def smooth_window(distance: torch.Tensor) -> torch.Tensor:
        # Keep the scorer's short-range behaviour untouched and only taper
        # smoothly in the outer part of the scorer pair cutoff.
        _ensure_legacy_loaded()
        outer_start = 0.6 * cutoff
        scaled = torch.clamp(
            (distance - outer_start) / (cutoff - outer_start), 0.0, 1.0
        )
        return 0.5 * (1.0 + torch.cos(math.pi * scaled))

    def directional_hbond_rewards(
        coordinates: torch.Tensor,
        donor_heavy: torch.Tensor,
        donor_hydrogen: torch.Tensor,
        acceptors: torch.Tensor,
        receptor_side: bool,
    ) -> torch.Tensor:
        _ensure_legacy_loaded()
        if (
            donor_heavy.numel() == 0
            or donor_hydrogen.numel() == 0
            or acceptors.numel() == 0
        ):
            return torch.zeros((), dtype=torch.float64)
        if receptor_side:
            hydrogen = receptor_coordinates[donor_hydrogen]
            donor = receptor_coordinates[donor_heavy]
            acceptor = coordinates[acceptors]
        else:
            hydrogen = coordinates[donor_hydrogen]
            donor = coordinates[donor_heavy]
            acceptor = receptor_coordinates[acceptors]
        vector = acceptor[None, :, :] - hydrogen[:, None, :]
        distance = torch.sqrt((vector * vector).sum(dim=-1) + 1.0e-12)
        first = donor - hydrogen
        first_norm = torch.sqrt((first * first).sum(dim=-1) + 1.0e-12)
        denominator = first_norm[:, None] * distance + 1.0e-12
        cosine = (vector * first[:, None, :]).sum(dim=-1) / denominator
        angular = torch.clamp((-cosine - 0.5) / 0.5, min=0.0, max=1.0)
        radial = torch.clamp(1.0 - distance / hbond_max, min=0.0, max=1.0)
        return (angular * radial).sum()

    def directional_hbond_pull(
        coordinates: torch.Tensor,
        donor_heavy: torch.Tensor,
        donor_hydrogen: torch.Tensor,
        acceptors: torch.Tensor,
        receptor_side: bool,
    ) -> torch.Tensor:
        _ensure_legacy_loaded()
        if (
            donor_heavy.numel() == 0
            or donor_hydrogen.numel() == 0
            or acceptors.numel() == 0
        ):
            return torch.zeros((), dtype=torch.float64)
        if receptor_side:
            hydrogen = receptor_coordinates[donor_hydrogen]
            donor = receptor_coordinates[donor_heavy]
            acceptor = coordinates[acceptors]
        else:
            hydrogen = coordinates[donor_hydrogen]
            donor = coordinates[donor_heavy]
            acceptor = receptor_coordinates[acceptors]
        vector = acceptor[None, :, :] - hydrogen[:, None, :]
        distance = torch.sqrt((vector * vector).sum(dim=-1) + 1.0e-12)
        first = donor - hydrogen
        first_norm = torch.sqrt((first * first).sum(dim=-1) + 1.0e-12)
        denominator = first_norm[:, None] * distance + 1.0e-12
        cosine = (vector * first[:, None, :]).sum(dim=-1) / denominator
        alignment = torch.clamp((1.0 - cosine) * 0.5, min=0.0, max=1.0)
        scaled = torch.clamp(distance / hbond_pull_cutoff, min=0.0, max=1.0)
        radial = 0.5 * (1.0 + torch.cos(math.pi * scaled))
        return (alignment * radial).sum()

    def objective(coordinates: torch.Tensor) -> P0ObjectiveSample:
        _ensure_legacy_loaded()
        if not isinstance(coordinates, torch.Tensor):
            raise TypeError("objective coordinates must be a torch.Tensor")
        if tuple(coordinates.shape) != (ligand_count, 3):
            raise ValueError(
                f"objective coordinates must have shape ({ligand_count},3)"
            )
        working = (
            coordinates.detach()
            .to(dtype=torch.float64, device="cpu")
            .requires_grad_(True)
        )
        # Pair terms use the scorer cutoff; pairs beyond it contribute exact
        # zero value and zero gradient because smooth_window tapers to zero at
        # the cutoff (and all short-range contact/LJ/electrostatic terms vanish
        # well before it).  Select the finite pair list without autograd, then
        # build the differentiable graph only on those pairs for a large speedup
        # without changing objective values or gradients.
        with torch.no_grad():
            query_coordinates = working.detach()
            query_distance_squared = (
                (query_coordinates * query_coordinates).sum(dim=1)[:, None]
                + (receptor_coordinates * receptor_coordinates).sum(dim=1)[None, :]
                - 2.0 * query_coordinates.matmul(receptor_coordinates.transpose(0, 1))
            )
            pair_ligand, pair_receptor = torch.nonzero(
                query_distance_squared <= cutoff * cutoff,
                as_tuple=True,
            )
        delta = working[pair_ligand] - receptor_coordinates[pair_receptor]
        distance_squared = (delta * delta).sum(dim=-1)
        distance = torch.sqrt(distance_squared + 1.0e-12)
        window = smooth_window(distance)
        pair_sigma = ligand_radii[pair_ligand] + receptor_radii[pair_receptor]
        pair_eps = torch.sqrt(ligand_eps[pair_ligand] * receptor_eps[pair_receptor])
        ratio = torch.clamp(pair_sigma / distance, max=2.0)
        ratio6 = ratio**6
        lj = pair_eps * (ratio6 * ratio6 - 2.0 * ratio6)
        penetration = torch.clamp(0.80 * pair_sigma - distance, min=0.0)
        vdw_term = float(config.typed_vdw_weight) * (
            lj * window + 20.0 * penetration * penetration
        ).sum()

        electrostatic_distance = torch.sqrt(distance_squared + 0.25)
        electrostatic_raw = (
            ligand_charges[pair_ligand] * receptor_charges[pair_receptor]
        ) / (dielectric * electrostatic_distance)
        electrostatic_term = float(config.electrostatics_weight) * (
            electrostatic_raw * window
        ).sum()

        hydrophobic_contact = torch.clamp(
            1.0 - distance / (1.25 * pair_sigma), min=0.0, max=1.0
        )
        pair_hydrophobic = (
            ligand_hydrophobic[pair_ligand] * receptor_hydrophobic[pair_receptor]
        )
        hydrophobic_term = -float(config.hydrophobic_contact_weight) * (
            pair_hydrophobic * hydrophobic_contact * window
        ).sum()

        polar_contact = torch.clamp(
            1.0 - distance / (1.35 * pair_sigma), min=0.0, max=1.0
        )
        pair_polar = ligand_polar[pair_ligand] * receptor_polar[pair_receptor]
        polar_term = -0.25 * float(config.directional_hbond_weight) * (
            pair_polar * polar_contact * window
        ).sum()

        hbond_reward = directional_hbond_rewards(
            working,
            ligand_donor_heavy,
            ligand_donor_hydrogen,
            receptor_acceptors,
            receptor_side=False,
        ) + directional_hbond_rewards(
            working,
            receptor_donor_heavy,
            receptor_donor_hydrogen,
            ligand_acceptors,
            receptor_side=True,
        )
        hbond_term = -float(config.directional_hbond_weight) * hbond_reward
        hbond_pull_reward = directional_hbond_pull(
            working,
            ligand_donor_heavy,
            ligand_donor_hydrogen,
            receptor_acceptors,
            receptor_side=False,
        ) + directional_hbond_pull(
            working,
            receptor_donor_heavy,
            receptor_donor_hydrogen,
            ligand_acceptors,
            receptor_side=True,
        )
        hbond_pull_term = (
            -0.35 * float(config.directional_hbond_weight) * hbond_pull_reward
        )

        ligand_delta = working[:, None, :] - working[None, :, :]
        ligand_distance_squared = (ligand_delta * ligand_delta).sum(dim=-1)
        ligand_distance = torch.sqrt(ligand_distance_squared + 1.0e-12)
        ligand_ratio = torch.clamp(ligand_sigma / ligand_distance, max=2.0)
        ligand_ratio6 = ligand_ratio**6
        ligand_lj = ligand_eps_mix * (
            ligand_ratio6 * ligand_ratio6 - 2.0 * ligand_ratio6
        )
        ligand_penetration = torch.clamp(
            0.80 * ligand_sigma - ligand_distance, min=0.0
        )
        ligand_strain_term = float(config.ligand_strain_weight) * (
            ligand_lj * nonbonded_mask
            + 20.0 * ligand_penetration * ligand_penetration * nonbonded_mask
        ).sum()

        centroid = working.mean(dim=0)
        centroid_distance = torch.sqrt(
            ((centroid - pocket_center) ** 2).sum() + 1.0e-12
        )
        pocket_term = float(config.weak_pocket_prior_weight) * (
            centroid_distance / pocket_radius
        ) ** 2

        energy = (
            vdw_term
            + electrostatic_term
            + hydrophobic_term
            + polar_term
            + hbond_term
            + hbond_pull_term
            + ligand_strain_term
            + pocket_term
        )
        if not bool(torch.isfinite(energy).detach().all().item()):
            raise ValueError("chemistry refinement objective is not finite")
        (gradient,) = torch.autograd.grad(energy, working)
        if not bool(torch.isfinite(gradient).detach().all().item()):
            raise ValueError("chemistry refinement gradient is not finite")
        return P0ObjectiveSample(
            value=float(energy.detach().item()),
            gradient=gradient.detach().to(dtype=torch.float64, device="cpu"),
        )

    return objective


__all__ = [
    "aggregate_weighted_score_batch",
    "CHARGE_METHOD_ID",
    "DEFAULT_DIRECTIONAL_HBOND_WEIGHT",
    "DEFAULT_ELECTROSTATICS_WEIGHT",
    "DockingScoringSession",
    "LARGE_RING_RIGID_FALLBACK_POLICY_ID",
    "MAX_SCORER_BATCH_SIZE",
    "MAX_SCORER_THREAD_COUNT",
    "PROXY_CHARGE_METHOD_ID",
    "SCORER_BACKEND_ID",
    "SCORER_SCORE_UNITS",
    "assign_partial_charges",
    "build_chemistry_objective",
    "build_docking_proposal",
    "build_pocket_definition",
    "build_scoring_session",
    "crop_receptor_to_pocket",
    "prepare_scoring_systems",
    "score_pose_batch",
    "score_pose_coordinates",
    "score_pose_terms",
    "scorer_terms_to_dict",
]
