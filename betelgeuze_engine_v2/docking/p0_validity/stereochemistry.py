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

import numpy as np

from betelgeuze_engine_v2._numpy_molecular import AllAtomSystem, canonical_system_sha256
from betelgeuze_engine_v2._array_backend import to_numpy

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


def _normalize_coordinates(system: AllAtomSystem, coordinates: object) -> np.ndarray:
    tensor = to_numpy(coordinates, dtype=np.float64).copy(order="C")
    if tuple(tensor.shape) != (int(system.atom_count), 3):
        raise StereochemistryCheckError(
            "ligand coordinates must have shape "
            f"({system.atom_count},3), got {tuple(tensor.shape)}"
        )
    if not bool(np.isfinite(tensor).all()):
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
        coords = to_numpy(coordinates, dtype=np.float64)
        atom_count = int(probe.GetNumAtoms())
        if tuple(coords.shape) != (atom_count, 3):
            raise StereochemistryCheckError(
                f"template coordinates must have shape ({atom_count},3)"
            )
        if not bool(np.isfinite(coords).all()):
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
    coords = to_numpy(coordinates, dtype=np.float64)
    atom_count = int(probe.GetNumAtoms())
    if tuple(coords.shape) != (atom_count, 3):
        raise StereochemistryCheckError(
            f"template coordinates must have shape ({atom_count},3)"
        )
    if not bool(np.isfinite(coords).all()):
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


def _parse_inchi_stereo_layers(inchi_text: str) -> dict[str, str | None]:
    layers: dict[str, str | None] = {"b": None, "t": None, "m": None, "s": None}
    for part in str(inchi_text).split("/")[1:]:
        if not part:
            continue
        key = part[0]
        if key in layers:
            value = part[1:].strip()
            if not value:
                continue
            existing = layers[key]
            layers[key] = value if existing is None else f"{existing}/{value}"
    return layers


def _split_layer_blocks(value: str | None) -> list[str]:
    if value is None:
        return []
    return [block for block in str(value).split("/") if block]


def _parse_stereo_tokens(block: str, *, invert_signs: bool = False) -> dict[str, str]:
    tokens: dict[str, str] = {}
    for raw in block.split(","):
        item = raw.strip()
        if not item:
            continue
        sign = item[-1]
        if sign not in {"+", "-", "?", "u"}:
            tokens[item] = ""
            continue
        center = item[:-1]
        if invert_signs and sign == "+":
            sign = "-"
        elif invert_signs and sign == "-":
            sign = "+"
        tokens[center] = sign
    return tokens


def _component_inversion_flags(
    m_block: str | None, component_count: int
) -> list[bool] | None:
    """Parse per-component InChI '/m' inversion flags ('1' => inverted).

    Returns ``None`` if the '/m' block cannot be unambiguously mapped to each
    component (e.g. unexpected multiplicity syntax), allowing callers to fail
    closed to exact block comparison.
    """
    if component_count <= 0:
        return []
    if m_block is None or m_block == "":
        return [False] * component_count
    text = str(m_block).strip()
    if ";" in text:
        parts = text.split(";")
        if len(parts) != component_count:
            return None
        if any(part not in {"0", "1", "."} for part in parts):
            return None
        return [part == "1" for part in parts]
    if len(text) == component_count and all(ch in {"0", "1", "."} for ch in text):
        return [ch == "1" for ch in text]
    if component_count == 1 and text in {"0", "1", "."}:
        return [text == "1"]
    return None


def _inchi_stereo_layers_compatible(
    reference_layers: dict[str, str | None],
    pose_layers: dict[str, str | None],
) -> bool:
    """Compare 3D InChI stereo layers while respecting unspecified ('?') centers.

    When all reference centers are defined (no '?' / 'u'), exact layer equality
    is enforced. When the reference itself contains unspecified centers (e.g.
    heavy-atom-only inputs without explicit hydrogens), every center defined in
    the reference must preserve its exact effective absolute sign (accounting
    for per-component InChI '/m' enantiomer inversion flags).
    """

    if pose_layers == reference_layers:
        return True

    ref_b_blocks = _split_layer_blocks(reference_layers.get("b"))
    pose_b_blocks = _split_layer_blocks(pose_layers.get("b"))
    if ref_b_blocks:
        if len(pose_b_blocks) != len(ref_b_blocks):
            return False
        for ref_blk, pose_blk in zip(ref_b_blocks, pose_b_blocks):
            ref_comps = ref_blk.split(";")
            pose_comps = pose_blk.split(";")
            if len(pose_comps) != len(ref_comps):
                return False
            for ref_c, pose_c in zip(ref_comps, pose_comps):
                ref_tok = _parse_stereo_tokens(ref_c)
                pose_tok = _parse_stereo_tokens(pose_c)
                has_unspec = any(s in {"?", "u"} for s in ref_tok.values())
                if not has_unspec:
                    if pose_tok != ref_tok:
                        return False
                else:
                    for center, sign in ref_tok.items():
                        if sign in {"+", "-"} and pose_tok.get(center) != sign:
                            return False

    ref_t_blocks = _split_layer_blocks(reference_layers.get("t"))
    pose_t_blocks = _split_layer_blocks(pose_layers.get("t"))
    if ref_t_blocks:
        if len(pose_t_blocks) != len(ref_t_blocks):
            return False
        ref_m_blocks = _split_layer_blocks(reference_layers.get("m"))
        pose_m_blocks = _split_layer_blocks(pose_layers.get("m"))
        for idx, (ref_blk, pose_blk) in enumerate(zip(ref_t_blocks, pose_t_blocks)):
            ref_m = ref_m_blocks[idx] if idx < len(ref_m_blocks) else None
            pose_m = pose_m_blocks[idx] if idx < len(pose_m_blocks) else None
            ref_comps = ref_blk.split(";")
            pose_comps = pose_blk.split(";")
            if len(pose_comps) != len(ref_comps):
                return False
            ref_invs = _component_inversion_flags(ref_m, len(ref_comps))
            pose_invs = _component_inversion_flags(pose_m, len(pose_comps))
            if ref_invs is None or pose_invs is None:
                if ref_blk != pose_blk or ref_m != pose_m:
                    return False
                continue
            for ref_c, pose_c, ref_inv, pose_inv in zip(
                ref_comps, pose_comps, ref_invs, pose_invs
            ):
                ref_tok = _parse_stereo_tokens(ref_c, invert_signs=ref_inv)
                pose_tok = _parse_stereo_tokens(pose_c, invert_signs=pose_inv)
                has_unspec = any(s in {"?", "u"} for s in ref_tok.values())
                if not has_unspec:
                    if pose_tok != ref_tok:
                        return False
                else:
                    for center, sign in ref_tok.items():
                        if sign in {"+", "-"} and pose_tok.get(center) != sign:
                            return False
    return True


def _inchi_stereo_layers(chem: Any, probe: Any) -> dict[str, Any]:
    """Extract 3D InChI stereo layers from a copy of ``probe``.

    Cached chiral/bond-direction tags are cleared on the copy while the 3D
    conformer is retained, so InChI perceives stereochemistry strictly from
    3D geometry.  Unavailable or failing InChI perception is reported
    fail-closed through ``checked=False, layers=None`` without crashing.
    """

    mol_to_inchi = getattr(chem, "MolToInchi", None)
    if not callable(mol_to_inchi):
        return {"checked": False, "layers": None, "inchi": None}
    try:
        inchi_probe = chem.Mol(probe)
        chem.RemoveStereochemistry(inchi_probe)
        for bond in inchi_probe.GetBonds():
            bond.SetBondDir(chem.BondDir.NONE)
        block_logs = None
        try:
            from rdkit import rdBase  # type: ignore[import-not-found]

            block_logs = getattr(rdBase, "BlockLogs", None)
        except Exception:
            block_logs = None
        try:
            if block_logs is not None:
                with block_logs():
                    inchi_text = mol_to_inchi(inchi_probe)
            else:
                inchi_text = mol_to_inchi(inchi_probe)
        except Exception:
            return {"checked": False, "layers": None, "inchi": None}
        if not isinstance(inchi_text, str) or not inchi_text.strip():
            return {"checked": False, "layers": None, "inchi": None}
        normalized_inchi = inchi_text.strip()
        return {
            "checked": True,
            "layers": _parse_inchi_stereo_layers(normalized_inchi),
            "inchi": normalized_inchi,
        }
    except Exception:
        return {"checked": False, "layers": None, "inchi": None}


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
            np.ascontiguousarray(ref_coords, dtype=np.float64).tobytes()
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
    inchi_info = _inchi_stereo_layers(Chem, probe)
    inchi_available = bool(inchi_info.get("checked", False))
    reference_inchi_stereo = (
        inchi_info.get("layers") if inchi_available else None
    )
    profile = {
        "template": template,
        "reference_isomeric_smiles": reference_smiles,
        "defined_chiral_atoms": defined_chiral,
        "defined_bond_stereo": defined_bond_stereo,
        "method": "rdkit_3d_reperceived_canonical_isomeric_smiles",
        "inchi_available": inchi_available,
        "reference_inchi_stereo": reference_inchi_stereo,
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
    pose_inchi_info = _inchi_stereo_layers(Chem, probe)
    pose_inchi_stereo = (
        pose_inchi_info.get("layers")
        if bool(pose_inchi_info.get("checked", False))
        else None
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
    smiles_match = bool(reference_smiles == pose_smiles)
    reference_inchi_stereo = reference_profile.get("reference_inchi_stereo")
    if reference_inchi_stereo is not None:
        inchi_match = bool(
            pose_inchi_stereo is not None
            and _inchi_stereo_layers_compatible(
                reference_inchi_stereo, pose_inchi_stereo
            )
        )
    else:
        inchi_match = True
    inchi_stereo_checked = reference_inchi_stereo is not None
    return {
        "checked": True,
        "matches": bool(smiles_match and inchi_match),
        "reference_isomeric_smiles": reference_smiles,
        "pose_isomeric_smiles": pose_smiles,
        "smiles_matches": smiles_match,
        "inchi_stereo_checked": inchi_stereo_checked,
        "inchi_stereo_matches": inchi_match,
        "reference_inchi_stereo": reference_inchi_stereo,
        "pose_inchi_stereo": pose_inchi_stereo,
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
