"""Zero-torch deterministic SMILES preparation for Step 7 Track A.

``prepare_ligand_from_smiles`` standardizes a single ligand from SMILES
(salt stripping / largest organic fragment, optional neutralization,
deterministic tautomer canonicalization), optionally applies a deterministic
pH 7.4 SMARTS/rule heuristic, checks stereochemistry, embeds a 3D conformer
with RDKit ETKDGv3 and optimizes it with MMFF94s, and returns a JSON-
serializable record including deterministic V2000 SDF text.

The pH 7.4 rules are an explicitly UNVALIDATED heuristic, not a calibrated
pKa/free-energy model.  All claim flags remain False.  RDKit is imported
lazily; this module never imports torch or product runtime reference modules.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any


SMILES_PREP_SCHEMA_ID = "betelgeuze.engine_v2.smiles_prep/1.0.0"
PREPARATION_POLICIES = ("off", "ph74_heuristic")
PH_MIN = 0.0
PH_MAX = 14.0
PKA_APPROXIMATION_NOTE = (
    "uncalibrated heuristic SMARTS approximation, not validated pKa/"
    "free-energy prediction"
)
_SDF_FILENAME = "prepared_ligand.sdf"


class SmilesPreparationError(ValueError):
    """Invalid argument or preparation contract failure."""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _failure_record(
    *,
    input_smiles: str,
    error_code: str,
    error: str,
    protonation_policy: str,
    ph: float,
    seed: int,
) -> dict[str, Any]:
    return {
        "status": "failed",
        "error_code": str(error_code),
        "error": str(error),
        "input_smiles": input_smiles,
        "canonical_smiles": None,
        "prepared_smiles": None,
        "protonation_policy": str(protonation_policy),
        "ph": float(ph),
        "protonation_applied": False,
        "protonation_rules_applied": [],
        "formal_charge": None,
        "stereochemistry_status": "not_evaluated",
        "stereo_warnings": [],
        "salt_stripped": False,
        "salt_fragment_removed": None,
        "tautomer_normalized": False,
        "conformer_method": "",
        "sdf_text": None,
        "sdf_filename": _SDF_FILENAME,
        "heavy_atoms": None,
        "rotatable_bonds": None,
        "seed": int(seed),
        "fingerprint_sha256": None,
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "pka_approximation_note": PKA_APPROXIMATION_NOTE,
    }


def _canonical_smiles(mol: Any) -> str:
    from rdkit import Chem
    return Chem.MolToSmiles(mol, isomericSmiles=True, canonical=True)


def _strip_salt_fragment(mol: Any) -> tuple[Any, bool, str | None, str | None]:
    """Choose the largest organic fragment and neutralize salt charges."""

    from rdkit import Chem
    from rdkit.Chem.MolStandardize import rdMolStandardize

    fragments = Chem.GetMolFrags(mol, asMols=True, sanitizeFrags=True)
    if len(fragments) <= 1:
        return mol, False, None, None
    has_organic = [
        any(atom.GetAtomicNum() == 6 for atom in fragment.GetAtoms())
        for fragment in fragments
    ]
    if not any(has_organic):
        return None, False, None, "no organic fragment in multi-fragment SMILES"
    ranked = sorted(
        range(len(fragments)),
        key=lambda idx: (
            not has_organic[idx],
            -fragments[idx].GetNumHeavyAtoms(),
            -fragments[idx].GetNumAtoms(),
            _canonical_smiles(fragments[idx]),
            idx,
        ),
    )
    chosen_idx = ranked[0]
    chosen = Chem.Mol(fragments[chosen_idx])
    removed = sorted(
        _canonical_smiles(fragments[idx])
        for idx in range(len(fragments))
        if idx != chosen_idx
    )
    removed_text = ".".join(removed) if removed else None
    try:
        uncharger = rdMolStandardize.Uncharger()
        neutralized = uncharger.uncharge(Chem.Mol(chosen))
        if neutralized is not None and neutralized.GetNumAtoms() > 0:
            chosen = Chem.Mol(neutralized)
        Chem.SanitizeMol(chosen)
    except Exception:
        # Neutralization is best-effort standardization; keep selected parent
        # if uncharging fails.  Sanitization failures fail closed below.
        try:
            Chem.SanitizeMol(chosen)
        except Exception as exc:
            return None, False, None, f"salt fragment sanitization failed: {exc}"
    if chosen.GetNumAtoms() == 0:
        return None, False, None, "empty fragment after salt stripping"
    return chosen, True, removed_text, None


def _canonicalize_tautomer(mol: Any) -> tuple[Any, bool]:
    from rdkit import Chem
    from rdkit.Chem.MolStandardize import rdMolStandardize

    before = _canonical_smiles(mol)
    try:
        enumerator = rdMolStandardize.TautomerEnumerator()
        enumerator.SetRemoveSp3Stereo(False)
        enumerator.SetRemoveBondStereo(False)
        enumerator.SetReassignStereo(True)
        candidate = enumerator.Canonicalize(Chem.Mol(mol))
        if candidate is None or candidate.GetNumAtoms() == 0:
            return mol, False
        Chem.SanitizeMol(candidate)
        after = _canonical_smiles(candidate)
        if after != before:
            return candidate, True
        return Chem.Mol(candidate), False
    except Exception:
        # Deterministic fallback: retain input tautomer unchanged.
        return mol, False


def _set_atom_charge_and_hydrogens(
    mol: Any,
    atom_index: int,
    *,
    delta_charge: int,
    delta_h: int,
) -> Any:
    """Return a sanitized copy with atom formal charge/H count adjusted."""

    from rdkit import Chem

    editable = Chem.RWMol(mol)
    atom = editable.GetAtomWithIdx(int(atom_index))
    total_h = int(atom.GetTotalNumHs())
    new_h = total_h + int(delta_h)
    if new_h < 0:
        raise SmilesPreparationError(
            f"rule would remove more hydrogens than present on atom {atom_index}"
        )
    atom.SetFormalCharge(int(atom.GetFormalCharge()) + int(delta_charge))
    atom.SetNumExplicitHs(int(new_h))
    atom.SetNoImplicit(True)
    result = editable.GetMol()
    Chem.SanitizeMol(result)
    return result


def _rule_entry(
    *,
    rule_id: str,
    description: str,
    smarts: str,
    atom_indices: list[int],
    charge_delta: int,
) -> dict[str, Any]:
    return {
        "rule_id": str(rule_id),
        "description": str(description),
        "smarts": str(smarts),
        "atom_indices": [int(index) for index in atom_indices],
        "charge_delta": int(charge_delta),
    }


def _apply_carboxylic_acid_rules(mol: Any, rules: list[dict[str, Any]]) -> Any:
    from rdkit import Chem

    smarts = "[CX3](=[OX1])[OX2H1]"
    pattern = Chem.MolFromSmarts(smarts)
    while True:
        matches = [
            match
            for match in mol.GetSubstructMatches(pattern, uniquify=True)
            if match[2] not in {
                idx for rule in rules for idx in rule["atom_indices"]
            }
        ]
        if not matches:
            break
        match = matches[0]
        oxygen_index = int(match[2])
        mol = _set_atom_charge_and_hydrogens(
            mol, oxygen_index, delta_charge=-1, delta_h=-1
        )
        rules.append(
            _rule_entry(
                rule_id="carboxylic_acid_deprotonation",
                description=(
                    "carboxylic acid O-H deprotonated to carboxylate at pH 7.4 "
                    "(pKa estimate ~4 < 7.4)"
                ),
                smarts=smarts,
                atom_indices=[int(v) for v in match],
                charge_delta=-1,
            )
        )
    return mol


def _apply_sulfonylurea_rules(mol: Any, rules: list[dict[str, Any]]) -> Any:
    from rdkit import Chem

    smarts = "[NX3H1]([SX4](=O)(=O))[CX3](=O)"
    pattern = Chem.MolFromSmarts(smarts)
    changed = True
    while changed:
        changed = False
        for match in mol.GetSubstructMatches(pattern, uniquify=True):
            nitrogen_index = int(match[0])
            atom = mol.GetAtomWithIdx(nitrogen_index)
            if atom.GetFormalCharge() != 0:
                continue
            mol = _set_atom_charge_and_hydrogens(
                mol, nitrogen_index, delta_charge=-1, delta_h=-1
            )
            rules.append(
                _rule_entry(
                    rule_id="sulfonylurea_deprotonation",
                    description=(
                        "sulfonylurea acidic N-H deprotonated at pH 7.4 "
                        "(pKa estimate ~5-6 < 7.4)"
                    ),
                    smarts=smarts,
                    atom_indices=[int(v) for v in match],
                    charge_delta=-1,
                )
            )
            changed = True
            break
    return mol


def _apply_phosphate_rules(mol: Any, rules: list[dict[str, Any]]) -> Any:
    from rdkit import Chem

    smarts = "[PX4](=[OX1])([OX2H1])"
    pattern = Chem.MolFromSmarts(smarts)
    matches = list(mol.GetSubstructMatches(pattern, uniquify=True))
    seen_phosphorus: set[int] = set()
    for match in matches:
        phosphorus_index = int(match[0])
        if phosphorus_index in seen_phosphorus:
            continue
        seen_phosphorus.add(phosphorus_index)
        phosphorus = mol.GetAtomWithIdx(phosphorus_index)
        oxygen_neighbors = []
        existing_negative = 0
        for bond in phosphorus.GetBonds():
            neighbor = bond.GetOtherAtom(phosphorus)
            if neighbor.GetAtomicNum() != 8:
                continue
            if int(neighbor.GetFormalCharge()) < 0:
                existing_negative += 1
            if (
                int(neighbor.GetFormalCharge()) == 0
                and neighbor.GetDegree() == 1
                and int(neighbor.GetTotalNumHs()) >= 1
                and bond.GetBondType() == Chem.BondType.SINGLE
            ):
                oxygen_neighbors.append(int(neighbor.GetIdx()))
        if not oxygen_neighbors:
            continue
        oxygen_neighbors = sorted(oxygen_neighbors)
        oxygen_count = sum(
            1 for neighbor in phosphorus.GetNeighbors()
            if neighbor.GetAtomicNum() == 8
        )
        max_negative = 2 if oxygen_count >= 3 else 1
        target_count = min(
            len(oxygen_neighbors), max(0, max_negative - existing_negative)
        )
        if target_count <= 0:
            continue
        targets = oxygen_neighbors[:target_count]
        for oxygen_index in targets:
            mol = _set_atom_charge_and_hydrogens(
                mol, oxygen_index, delta_charge=-1, delta_h=-1
            )
        rules.append(
            _rule_entry(
                rule_id="phosphate_phosphonate_deprotonation",
                description=(
                    "phosphate/phosphonate O-H deprotonation heuristic at pH 7.4 "
                    "(bounded to at most -2 formal charge on P group)"
                ),
                smarts=smarts,
                atom_indices=[phosphorus_index, *targets],
                charge_delta=-int(target_count),
            )
        )
    return mol


def _apply_amidine_guanidine_rules(mol: Any, rules: list[dict[str, Any]]) -> Any:
    from rdkit import Chem

    smarts = "[CX3](=[NX2;+0])([NX3])"
    pattern = Chem.MolFromSmarts(smarts)
    changed = True
    while changed:
        changed = False
        for match in mol.GetSubstructMatches(pattern, uniquify=True):
            imine_nitrogen = int(match[1])
            atom = mol.GetAtomWithIdx(imine_nitrogen)
            if atom.GetFormalCharge() != 0:
                continue
            mol = _set_atom_charge_and_hydrogens(
                mol, imine_nitrogen, delta_charge=1, delta_h=1
            )
            rules.append(
                _rule_entry(
                    rule_id="amidine_guanidine_protonation",
                    description=(
                        "amidine/guanidine imine N protonated at pH 7.4 "
                        "(pKa estimate ~12-14 > 7.4)"
                    ),
                    smarts=smarts,
                    atom_indices=[int(v) for v in match],
                    charge_delta=1,
                )
            )
            changed = True
            break
    return mol


def _is_basic_aliphatic_amine(atom: Any) -> bool:
    if atom.GetAtomicNum() != 7:
        return False
    if atom.GetFormalCharge() != 0 or atom.GetIsAromatic():
        return False
    if atom.GetDegree() < 1 or atom.GetTotalValence() > 3:
        return False
    for bond in atom.GetBonds():
        neighbor = bond.GetOtherAtom(atom)
        if neighbor.GetIsAromatic():
            return False
        if bond.GetBondType() != bond.GetBondType().SINGLE:
            return False
        atomic_number = neighbor.GetAtomicNum()
        if atomic_number == 6:
            for neighbor_bond in neighbor.GetBonds():
                other = neighbor_bond.GetOtherAtom(neighbor)
                if other.GetIdx() == atom.GetIdx():
                    continue
                if neighbor_bond.GetBondType() == neighbor_bond.GetBondType().DOUBLE:
                    return False
        elif atomic_number in (15, 16):
            for neighbor_bond in neighbor.GetBonds():
                other = neighbor_bond.GetOtherAtom(neighbor)
                if other.GetAtomicNum() == 8 and neighbor_bond.GetBondType() == neighbor_bond.GetBondType().DOUBLE:
                    return False
        elif atomic_number in (7, 8, 9, 17, 35, 53):
            return False
    return True


def _apply_aliphatic_amine_rules(mol: Any, rules: list[dict[str, Any]]) -> Any:
    from rdkit import Chem

    smarts = "[NX3;+0]"
    pattern = Chem.MolFromSmarts(smarts)
    matches = [
        int(match[0])
        for match in mol.GetSubstructMatches(pattern, uniquify=True)
        if _is_basic_aliphatic_amine(mol.GetAtomWithIdx(int(match[0])))
    ]
    for nitrogen_index in sorted(set(matches)):
        atom = mol.GetAtomWithIdx(nitrogen_index)
        if not _is_basic_aliphatic_amine(atom):
            continue
        mol = _set_atom_charge_and_hydrogens(
            mol, nitrogen_index, delta_charge=1, delta_h=1
        )
        rules.append(
            _rule_entry(
                rule_id="aliphatic_amine_protonation",
                description=(
                    "aliphatic amine N protonated to ammonium at pH 7.4 "
                    "(pKa estimate ~9-10 > 7.4; excludes amide/aniline/"
                    "sulfonamide/phosphoramide/aromatic N)"
                ),
                smarts=smarts,
                atom_indices=[nitrogen_index],
                charge_delta=1,
            )
        )
    return mol


def _record_aromatic_base_neutral_rules(
    mol: Any, rules: list[dict[str, Any]]
) -> Any:
    from rdkit import Chem

    rule_specs = (
        (
            "pyridine_ph74_neutral_policy",
            "pyridine-like aromatic N in 6-ring retained neutral at pH 7.4 "
            "(pKa estimate ~5.2 < 7.4)",
            "[nX2r6;+0]",
        ),
        (
            "imidazole_ph74_neutral_policy",
            "imidazole-like pyridine N in 5-ring retained neutral at pH 7.4 "
            "(pKa estimate ~6.95 < 7.4; explicit heuristic policy)",
            "[nX2r5;+0]",
        ),
    )
    for rule_id, description, smarts in rule_specs:
        pattern = Chem.MolFromSmarts(smarts)
        if pattern is None:
            continue
        for match in mol.GetSubstructMatches(pattern, uniquify=True):
            atom_index = int(match[0])
            atom = mol.GetAtomWithIdx(atom_index)
            if atom.GetFormalCharge() != 0 or not atom.GetIsAromatic():
                continue
            rules.append(
                _rule_entry(
                    rule_id=rule_id,
                    description=description,
                    smarts=smarts,
                    atom_indices=[atom_index],
                    charge_delta=0,
                )
            )
    return mol


def _apply_ph74_heuristic_rules(
    mol: Any,
) -> tuple[Any, list[dict[str, Any]], bool]:
    rules: list[dict[str, Any]] = []
    try:
        mol = _apply_carboxylic_acid_rules(mol, rules)
        mol = _apply_sulfonylurea_rules(mol, rules)
        mol = _apply_phosphate_rules(mol, rules)
        mol = _apply_amidine_guanidine_rules(mol, rules)
        mol = _apply_aliphatic_amine_rules(mol, rules)
        mol = _record_aromatic_base_neutral_rules(mol, rules)
    except Exception as exc:
        raise SmilesPreparationError(f"protonation heuristic failed: {exc}") from exc
    applied = any(int(entry["charge_delta"]) != 0 for entry in rules)
    return mol, rules, applied


def _stereochemistry_report(mol: Any) -> tuple[str, list[str]]:
    from rdkit import Chem

    warnings: list[str] = []
    try:
        stereo_info = list(Chem.FindPotentialStereo(mol))
    except Exception:
        stereo_info = []
    for entry in stereo_info:
        try:
            stereo_type = entry.type
            specified = entry.specified
        except Exception:
            continue
        if stereo_type not in (
            Chem.StereoType.Atom_Tetrahedral,
            Chem.StereoType.Bond_Double,
        ):
            continue
        if specified != Chem.StereoSpecified.Unspecified:
            continue
        centered_on = int(getattr(entry, "centeredOn", 0))
        if stereo_type == Chem.StereoType.Atom_Tetrahedral:
            warnings.append(
                f"unspecified_tetrahedral_stereocenter_atom:{centered_on}"
            )
        else:
            warnings.append(
                f"unspecified_double_bond_stereochemistry_bond:{centered_on}"
            )
    warnings = sorted(set(warnings))
    if warnings:
        return "unspecified_warning", warnings
    has_specified = any(
        entry.type
        in (
            Chem.StereoType.Atom_Tetrahedral,
            Chem.StereoType.Bond_Double,
        )
        and entry.specified == Chem.StereoSpecified.Specified
        for entry in stereo_info
    )
    return ("specified" if has_specified else "no_stereo_centers"), []


def _count_rotatable_bonds(mol: Any) -> int:
    from rdkit import Chem
    from rdkit.Chem import rdMolDescriptors
    try:
        return int(
            rdMolDescriptors.CalcNumRotatableBonds(
                Chem.RemoveHs(mol), strict=True
            )
        )
    except Exception:
        return int(rdMolDescriptors.CalcNumRotatableBonds(Chem.RemoveHs(mol)))


def _format_sdf(
    mol_with_h: Any,
    *,
    policy: str,
    ph: float,
    formal_charge: int,
    seed: int,
) -> str:
    from rdkit import Chem

    # Strict Engine v2 parse_sdf_v2000 rejects SD data fields after M  END.
    # Return a pure V2000 molfile record with the standard $$$$ delimiter;
    # all preparation metadata lives in the JSON-serializable return record.
    mol_block = Chem.MolToMolBlock(mol_with_h, forceV3000=False)
    return mol_block.rstrip("\n") + "\n$$$$\n"


def prepare_ligand_from_smiles(
    smiles: str,
    *,
    ph: float = 7.4,
    protonation_policy: str = "off",
    seed: int = 2026,
) -> dict[str, Any]:
    """Prepare a ligand from SMILES deterministically (zero-torch RDKit only)."""

    if not isinstance(smiles, str):
        raise ValueError("smiles must be a str")
    if (
        not isinstance(ph, (int, float))
        or isinstance(ph, bool)
        or not math.isfinite(float(ph))
        or float(ph) < PH_MIN
        or float(ph) > PH_MAX
    ):
        raise ValueError("ph must be a finite number in [0, 14]")
    if not isinstance(protonation_policy, str):
        raise ValueError("protonation_policy must be a string")
    if protonation_policy not in PREPARATION_POLICIES:
        raise ValueError(
            f"unsupported protonation_policy: {protonation_policy!r}; "
            f"expected one of {PREPARATION_POLICIES}"
        )
    if (
        not isinstance(seed, int)
        or isinstance(seed, bool)
        or seed < 0
        or seed > 2147483647
    ):
        raise ValueError("seed must be an integer in [0, 2147483647]")
    ph_float = float(ph)
    seed_int = int(seed)
    stripped = smiles.strip()
    if not stripped:
        return _failure_record(
            input_smiles=smiles,
            error_code="empty_smiles",
            error="SMILES input is empty or whitespace-only",
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
    from rdkit import Chem

    try:
        mol = Chem.MolFromSmiles(stripped, sanitize=True)
    except Exception as exc:
        mol = None
        parse_error = f"{type(exc).__name__}: {exc}"
    else:
        parse_error = "RDKit failed to parse SMILES"
    if mol is None or mol.GetNumAtoms() == 0:
        return _failure_record(
            input_smiles=smiles,
            error_code="rdkit_parse_failed",
            error=parse_error,
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
    try:
        stripped_mol, salt_stripped, salt_removed, salt_error = (
            _strip_salt_fragment(mol)
        )
    except Exception as exc:
        return _failure_record(
            input_smiles=smiles,
            error_code="salt_strip_failed",
            error=f"{type(exc).__name__}: {exc}",
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
    if stripped_mol is None:
        return _failure_record(
            input_smiles=smiles,
            error_code="salt_strip_failed",
            error=str(salt_error or "salt stripping failed"),
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
    mol = stripped_mol
    try:
        mol, tautomer_normalized = _canonicalize_tautomer(mol)
    except Exception:
        tautomer_normalized = False
    canonical_smiles = _canonical_smiles(mol)
    rules_applied: list[dict[str, Any]] = []
    protonation_applied = False
    if protonation_policy == "ph74_heuristic":
        try:
            mol, rules_applied, protonation_applied = (
                _apply_ph74_heuristic_rules(mol)
            )
        except Exception as exc:
            return _failure_record(
                input_smiles=smiles,
                error_code="protonation_failed",
                error=f"{type(exc).__name__}: {exc}",
                protonation_policy=protonation_policy,
                ph=ph_float,
                seed=seed_int,
            )
    prepared_smiles = _canonical_smiles(mol)
    formal_charge = int(Chem.GetFormalCharge(mol))
    try:
        stereochemistry_status, stereo_warnings = _stereochemistry_report(mol)
    except Exception as exc:
        return _failure_record(
            input_smiles=smiles,
            error_code="stereochemistry_failed",
            error=f"{type(exc).__name__}: {exc}",
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
    try:
        heavy_atoms = int(mol.GetNumHeavyAtoms())
        rotatable_bonds = _count_rotatable_bonds(mol)
    except Exception:
        heavy_atoms = int(sum(1 for atom in mol.GetAtoms() if atom.GetAtomicNum() > 1))
        rotatable_bonds = 0
    try:
        mol_with_h = Chem.AddHs(mol)
    except Exception as exc:
        return _failure_record(
            input_smiles=smiles,
            error_code="embed_failed",
            error=f"AddHs failed: {type(exc).__name__}: {exc}",
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
    conformer_method = f"RDKit_ETKDGv3_seed_{seed_int}_MMFF94s"
    try:
        from rdkit.Chem import AllChem
        embed_parameters = AllChem.ETKDGv3()
        embed_parameters.randomSeed = seed_int
        embed_parameters.enforceChirality = True
        embed_parameters.useRandomCoords = False
        embed_parameters.pruneRmsThresh = -1.0
        embed_parameters.maxIterations = 1000
        embed_result = int(AllChem.EmbedMolecule(mol_with_h, embed_parameters))
    except Exception as exc:
        return _failure_record(
            input_smiles=smiles,
            error_code="embed_failed",
            error=f"{type(exc).__name__}: {exc}",
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
    if embed_result != 0:
        return _failure_record(
            input_smiles=smiles,
            error_code="embed_failed",
            error=f"ETKDGv3 embedding failed with status {embed_result}",
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
    try:
        from rdkit.Chem import AllChem
        mmff_result = int(
            AllChem.MMFFOptimizeMolecule(
                mol_with_h,
                mmffVariant="MMFF94s",
                maxIters=2000,
            )
        )
        if mmff_result != 0:
            raise RuntimeError(
                f"MMFF94s optimization returned status {mmff_result}"
            )
    except Exception as exc:
        return _failure_record(
            input_smiles=smiles,
            error_code="mmff_failed",
            error=f"{type(exc).__name__}: {exc}",
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
    try:
        sdf_text = _format_sdf(
            mol_with_h,
            policy=protonation_policy,
            ph=ph_float,
            formal_charge=formal_charge,
            seed=seed_int,
        )
    except Exception as exc:
        return _failure_record(
            input_smiles=smiles,
            error_code="sdf_write_failed",
            error=f"{type(exc).__name__}: {exc}",
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
    return {
        "status": "ok",
        "error_code": None,
        "error": None,
        "input_smiles": smiles,
        "canonical_smiles": canonical_smiles,
        "prepared_smiles": prepared_smiles,
        "protonation_policy": protonation_policy,
        "ph": ph_float,
        "protonation_applied": bool(protonation_applied),
        "protonation_rules_applied": rules_applied,
        "formal_charge": formal_charge,
        "stereochemistry_status": stereochemistry_status,
        "stereo_warnings": stereo_warnings,
        "salt_stripped": bool(salt_stripped),
        "salt_fragment_removed": salt_removed,
        "tautomer_normalized": bool(tautomer_normalized),
        "conformer_method": conformer_method,
        "sdf_text": sdf_text,
        "sdf_filename": _SDF_FILENAME,
        "heavy_atoms": heavy_atoms,
        "rotatable_bonds": rotatable_bonds,
        "seed": seed_int,
        "fingerprint_sha256": _sha256_text(sdf_text),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "pka_approximation_note": PKA_APPROXIMATION_NOTE,
    }


def validate_smiles_prep_payload(payload: dict[str, Any]) -> None:
    """Small deterministic payload validator exported for integration tests."""

    if not isinstance(payload, dict):
        raise SmilesPreparationError("payload must be a dict")
    if payload.get("status") not in {"ok", "failed"}:
        raise SmilesPreparationError("payload status must be ok or failed")
    if payload.get("claim_safe") is not False:
        raise SmilesPreparationError("claim_safe must be false")
    if payload.get("calibrated") is not False:
        raise SmilesPreparationError("calibrated must be false")
    if payload.get("scientifically_validated") is not False:
        raise SmilesPreparationError("scientifically_validated must be false")
    if payload.get("pka_approximation_note") != PKA_APPROXIMATION_NOTE:
        raise SmilesPreparationError("pka_approximation_note mismatch")
    if not re.fullmatch(r"[0-9a-f]{64}", str(payload.get("fingerprint_sha256") or "")):
        if payload.get("status") == "ok":
            raise SmilesPreparationError("fingerprint_sha256 must be sha256")
    if payload.get("status") == "ok":
        if not isinstance(payload.get("sdf_text"), str) or "$$$$" not in payload["sdf_text"]:
            raise SmilesPreparationError("successful payload must contain SDF text")


__all__ = [
    "PH_MAX",
    "PH_MIN",
    "PKA_APPROXIMATION_NOTE",
    "PREPARATION_POLICIES",
    "SMILES_PREP_SCHEMA_ID",
    "SmilesPreparationError",
    "prepare_ligand_from_smiles",
    "validate_smiles_prep_payload",
]
