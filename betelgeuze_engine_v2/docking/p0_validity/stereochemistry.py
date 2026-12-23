"""3D-reperceived canonical isomeric SMILES stereochemistry validation.

The check never trusts cached stereochemistry tags on a template molecule:
both the reference (input ligand coordinates) and every candidate pose are
rebuilt into a fresh RDKit mol with a clean stereochemistry state and only the
3D coordinates are used to reassign tetrahedral chirality and double-bond E/Z
stereochemistry before canonical isomeric SMILES extraction.
"""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import math
from typing import Any

import torch

from betelgeuze_engine_v2.molecular import AllAtomSystem, canonical_system_sha256

_REFERENCE_PROFILE_CACHE: OrderedDict[tuple[str, str], dict[str, Any]] = OrderedDict()
_REFERENCE_PROFILE_CACHE_MAX = 16


class StereochemistryCheckError(ValueError):
    """Fail-closed stereochemistry validation failure."""


def _load_rdkit() -> Any:
    from rdkit import Chem  # type: ignore[import-not-found]

    return Chem


def _rdkit_bond_type(Chem: Any, bond: Any) -> Any:
    if bool(getattr(bond, "aromatic", False)):
        return Chem.BondType.AROMATIC
    order = float(getattr(bond, "order", 1.0))
    if not math.isfinite(order) or order <= 0.0:
        raise StereochemistryCheckError(f"invalid bond order {order!r}")
    if math.isclose(order, 1.0, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.SINGLE
    if math.isclose(order, 1.5, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.AROMATIC
    if math.isclose(order, 2.0, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.DOUBLE
    if math.isclose(order, 3.0, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.TRIPLE
    raise StereochemistryCheckError(f"unsupported bond order {order!r}")


def _set_bond_stereo_dir(Chem: Any, rd_bond: Any, bond: Any) -> None:
    stereo = str(getattr(bond, "stereo", "none") or "none").strip().lower()
    if stereo in {"up", "wedge"}:
        rd_bond.SetBondDir(Chem.BondDir.BEGINWEDGE)
    elif stereo in {"down", "dash"}:
        rd_bond.SetBondDir(Chem.BondDir.BEGINDASH)
    elif stereo in {"either", "cis_trans_either"}:
        if float(getattr(bond, "order", 1.0)) == 2.0:
            rd_bond.SetBondDir(Chem.BondDir.EITHERDOUBLE)


def _normalize_coordinates(system: AllAtomSystem, coordinates: object) -> torch.Tensor:
    tensor = (
        torch.as_tensor(coordinates, dtype=torch.float64, device="cpu")
        .detach()
        .clone()
        .contiguous()
    )
    if tuple(tensor.shape) != (int(system.atom_count), 3):
        raise StereochemistryCheckError(
            "ligand coordinates must have shape "
            f"({system.atom_count},3), got {tuple(tensor.shape)}"
        )
    if not bool(torch.isfinite(tensor).all().item()):
        raise StereochemistryCheckError("ligand coordinates must be finite")
    return tensor


def build_rdkit_molecule_from_system(
    system: AllAtomSystem,
    coordinates: object,
    *,
    chem: Any | None = None,
    include_stereo_dirs: bool = True,
) -> Any:
    """Build an RDKit mol preserving topology/order/formal charges/aromaticity."""

    if not isinstance(system, AllAtomSystem):
        raise TypeError("system must be an AllAtomSystem")
    Chem = _load_rdkit() if chem is None else chem
    coords = _normalize_coordinates(system, coordinates)
    molecule = Chem.RWMol()
    conformer = Chem.Conformer(system.atom_count)
    rows = coords.tolist()
    for index, atom in enumerate(system.atoms):
        rd_atom = Chem.Atom(int(atom.atomic_number))
        rd_atom.SetFormalCharge(int(atom.formal_charge))
        if bool(getattr(atom, "aromatic", False)):
            rd_atom.SetIsAromatic(True)
        molecule.AddAtom(rd_atom)
        x, y, z = (float(rows[index][0]), float(rows[index][1]), float(rows[index][2]))
        conformer.SetAtomPosition(index, (x, y, z))
    molecule.AddConformer(conformer, assignId=True)
    seen_pairs: set[tuple[int, int]] = set()
    for bond in system.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if not (
            0 <= first < system.atom_count
            and 0 <= second < system.atom_count
            and first != second
        ):
            raise StereochemistryCheckError("ligand bond references an invalid atom index")
        pair = tuple(sorted((first, second)))
        if pair in seen_pairs:
            raise StereochemistryCheckError("ligand contains duplicate bonds")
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
            if include_stereo_dirs:
                _set_bond_stereo_dir(Chem, rd_bond, bond)
    mol = molecule.GetMol()
    flags = Chem.SanitizeFlags
    operations = (
        None,
        flags.SANITIZE_ALL ^ flags.SANITIZE_PROPERTIES,
        flags.SANITIZE_ALL ^ flags.SANITIZE_KEKULIZE,
    )
    errors: list[str] = []
    for sanitize_ops in operations:
        try:
            candidate = Chem.Mol(mol)
            if sanitize_ops is None:
                Chem.SanitizeMol(candidate)
            else:
                Chem.SanitizeMol(candidate, sanitizeOps=sanitize_ops)
            if int(candidate.GetNumAtoms()) != int(system.atom_count):
                raise StereochemistryCheckError("RDKit sanitization changed atom count")
            return candidate
        except Exception as exc:  # bounded sanitize retry
            errors.append(f"{type(exc).__name__}: {exc}")
    raise StereochemistryCheckError(
        "RDKit sanitization failed: " + "; ".join(errors)
    )


def canonical_isomeric_smiles_from_mol_3d(
    template_molecule: Any,
    coordinates: object | None = None,
    *,
    chem: Any | None = None,
) -> str:
    """Re-perceive stereochemistry strictly from 3D coordinates of a template.

    Cached stereochemistry tags and bond directions are cleared on a copy;
    only the supplied 3D coordinates determine tetrahedral chirality and E/Z
    bond stereochemistry before canonical isomeric SMILES is extracted.
    """

    Chem = _load_rdkit() if chem is None else chem
    probe = Chem.Mol(template_molecule)
    if coordinates is not None:
        coords = torch.as_tensor(coordinates, dtype=torch.float64, device="cpu")
        atom_count = int(probe.GetNumAtoms())
        if tuple(coords.shape) != (atom_count, 3):
            raise StereochemistryCheckError(
                f"template coordinates must have shape ({atom_count},3)"
            )
        if not bool(torch.isfinite(coords).all().item()):
            raise StereochemistryCheckError("template coordinates must be finite")
        if probe.GetNumConformers() == 0:
            probe.AddConformer(Chem.Conformer(atom_count), assignId=True)
        conformer = probe.GetConformer(0)
        rows = coords.tolist()
        for index in range(atom_count):
            x, y, z = rows[index]
            conformer.SetAtomPosition(index, (float(x), float(y), float(z)))
    if probe.GetNumConformers() == 0:
        raise StereochemistryCheckError("stereochemistry check requires 3D coordinates")
    conformer = probe.GetConformer(0)
    Chem.RemoveStereochemistry(probe)
    for bond in probe.GetBonds():
        bond.SetBondDir(Chem.BondDir.NONE)
    Chem.AssignStereochemistryFrom3D(probe, replaceExistingTags=True)
    if hasattr(Chem, "DetectBondStereoChemistry"):
        Chem.DetectBondStereoChemistry(probe, conformer)
    Chem.AssignStereochemistry(probe, cleanIt=True, force=True)
    return str(Chem.MolToSmiles(probe, isomericSmiles=True, canonical=True))


def canonical_isomeric_smiles_from_system(
    system: AllAtomSystem,
    coordinates: object,
    *,
    chem: Any | None = None,
) -> str:
    """Build a fresh RDKit molecule and extract 3D-reperceived canonical SMILES."""

    Chem = _load_rdkit() if chem is None else chem
    template = build_rdkit_molecule_from_system(
        system,
        coordinates,
        chem=Chem,
        include_stereo_dirs=False,
    )
    return canonical_isomeric_smiles_from_mol_3d(
        template, coordinates, chem=Chem
    )



def _reperceived_probe(
    template_molecule: Any,
    coordinates: object,
    *,
    chem: Any,
) -> Any:
    probe = chem.Mol(template_molecule)
    coords = torch.as_tensor(coordinates, dtype=torch.float64, device="cpu")
    atom_count = int(probe.GetNumAtoms())
    if tuple(coords.shape) != (atom_count, 3):
        raise StereochemistryCheckError(
            f"template coordinates must have shape ({atom_count},3)"
        )
    if not bool(torch.isfinite(coords).all().item()):
        raise StereochemistryCheckError("template coordinates must be finite")
    if probe.GetNumConformers() == 0:
        probe.AddConformer(chem.Conformer(atom_count), assignId=True)
    conformer = probe.GetConformer(0)
    rows = coords.tolist()
    for index in range(atom_count):
        x, y, z = rows[index]
        conformer.SetAtomPosition(index, (float(x), float(y), float(z)))
    chem.RemoveStereochemistry(probe)
    for bond in probe.GetBonds():
        bond.SetBondDir(chem.BondDir.NONE)
    chem.AssignStereochemistryFrom3D(probe, replaceExistingTags=True)
    if hasattr(chem, "DetectBondStereoChemistry"):
        chem.DetectBondStereoChemistry(probe, conformer)
    chem.AssignStereochemistry(probe, cleanIt=True, force=True)
    return probe


def derive_stereochemistry_reference(
    reference_system: AllAtomSystem,
    reference_coordinates: object,
    *,
    chem: Any | None = None,
) -> dict[str, Any]:
    """Derive the 3D-reperceived reference stereochemistry profile."""

    Chem = _load_rdkit() if chem is None else chem
    ref_coords = _normalize_coordinates(reference_system, reference_coordinates)
    cache_key: tuple[str, str] | None = None
    if chem is None:
        coord_digest = hashlib.sha256(
            ref_coords.contiguous().numpy().tobytes()
        ).hexdigest()
        cache_key = (canonical_system_sha256(reference_system), coord_digest)
        cached = _REFERENCE_PROFILE_CACHE.get(cache_key)
        if cached is not None:
            _REFERENCE_PROFILE_CACHE.move_to_end(cache_key)
            return cached
    template = build_rdkit_molecule_from_system(
        reference_system,
        ref_coords,
        chem=Chem,
        include_stereo_dirs=False,
    )
    probe = _reperceived_probe(template, ref_coords, chem=Chem)
    defined_chiral = tuple(
        int(atom.GetIdx())
        for atom in probe.GetAtoms()
        if atom.GetChiralTag() != Chem.ChiralType.CHI_UNSPECIFIED
    )
    defined_bond_stereo = tuple(
        int(bond.GetIdx())
        for bond in probe.GetBonds()
        if bond.GetStereo() != Chem.BondStereo.STEREONONE
    )
    reference_smiles = str(
        Chem.MolToSmiles(probe, isomericSmiles=True, canonical=True)
    )
    profile = {
        "template": template,
        "reference_isomeric_smiles": reference_smiles,
        "defined_chiral_atoms": defined_chiral,
        "defined_bond_stereo": defined_bond_stereo,
        "method": "rdkit_3d_reperceived_canonical_isomeric_smiles",
        "Chem": Chem,
    }
    if cache_key is not None:
        _REFERENCE_PROFILE_CACHE[cache_key] = profile
        while len(_REFERENCE_PROFILE_CACHE) > _REFERENCE_PROFILE_CACHE_MAX:
            _REFERENCE_PROFILE_CACHE.popitem(last=False)
    return profile


def validate_pose_against_reference(
    reference_profile: dict[str, Any],
    pose_coordinates: object,
    *,
    chem: Any | None = None,
) -> dict[str, Any]:
    """Validate a pose's 3D stereochemistry against a reference profile."""

    Chem = reference_profile.get("Chem")
    if Chem is None:
        Chem = _load_rdkit() if chem is None else chem
    probe = _reperceived_probe(
        reference_profile["template"], pose_coordinates, chem=Chem
    )
    allowed_chiral = set(reference_profile["defined_chiral_atoms"])
    allowed_bonds = set(reference_profile["defined_bond_stereo"])
    for atom in probe.GetAtoms():
        if int(atom.GetIdx()) not in allowed_chiral:
            atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    for bond in probe.GetBonds():
        if int(bond.GetIdx()) not in allowed_bonds:
            bond.SetStereo(Chem.BondStereo.STEREONONE)
    pose_smiles = str(
        Chem.MolToSmiles(probe, isomericSmiles=True, canonical=True)
    )
    reference_smiles = str(reference_profile["reference_isomeric_smiles"])
    return {
        "checked": True,
        "matches": bool(reference_smiles == pose_smiles),
        "reference_isomeric_smiles": reference_smiles,
        "pose_isomeric_smiles": pose_smiles,
        "method": str(
            reference_profile.get(
                "method", "rdkit_3d_reperceived_canonical_isomeric_smiles"
            )
        ),
    }


def check_stereochemistry_3d(
    reference_system: AllAtomSystem,
    reference_coordinates: object,
    pose_coordinates: object,
    *,
    chem: Any | None = None,
) -> dict[str, Any]:
    """Compare reference and pose 3D-reperceived canonical isomeric SMILES."""

    Chem = _load_rdkit() if chem is None else chem
    profile = derive_stereochemistry_reference(
        reference_system, reference_coordinates, chem=Chem
    )
    return validate_pose_against_reference(profile, pose_coordinates, chem=Chem)


__all__ = [
    "StereochemistryCheckError",
    "build_rdkit_molecule_from_system",
    "canonical_isomeric_smiles_from_mol_3d",
    "canonical_isomeric_smiles_from_system",
    "check_stereochemistry_3d",
    "derive_stereochemistry_reference",
    "validate_pose_against_reference",
]
