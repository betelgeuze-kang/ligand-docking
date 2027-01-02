"""Zero-torch deterministic SMILES preparation for Step 7 Track A.

``prepare_ligand_from_smiles`` standardizes a single ligand from SMILES
(salt stripping / largest organic fragment, optional neutralization,
deterministic tautomer canonicalization), optionally applies a deterministic
pH-aware approximate-pKa SMARTS/rule heuristic at the requested ``ph`` in
[0, 14] (the legacy policy id ``ph74_heuristic`` is retained for backward
compatibility), checks stereochemistry, embeds a 3D conformer with RDKit
ETKDGv3 and optimizes it with MMFF94s, and returns a JSON-serializable record
including deterministic pure-V2000 SDF text.

The pH heuristic rules are an explicitly UNVALIDATED approximate-pKa model,
not calibrated pKa/free-energy predictions.  All claim flags remain False.
RDKit is imported lazily; this module never imports torch or product runtime
reference modules.
"""

from __future__ import annotations

import hashlib
import importlib
import math
import os
import re

import numpy as np
from typing import Any


SMILES_PREP_SCHEMA_ID = "betelgeuze.engine_v2.smiles_prep/1.0.0"
PREPARATION_POLICIES = ("off", "ph74_heuristic")
PH_MIN = 0.0
PH_MAX = 14.0
DEFAULT_MAX_STEREOISOMERS = 8
MAX_ALLOWED_STEREOISOMERS = 64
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


# Uncalibrated approximate pKa midpoint estimates used only for deterministic
# majority-state branching in the legacy-named "ph74_heuristic" policy.  These
# are NOT validated pKa/free-energy predictions; the heuristic is uncalibrated.
PKA_ESTIMATES = {
    "carboxylic_acid": 4.0,
    "tetrazole": 4.9,
    "aliphatic_amine": 10.0,
    "aliphatic_amine_proximal_second": 5.6,
    "aniline": 4.6,
    "amidine_guanidine": 12.5,
    "phosphate_phosphonate_step1": 2.1,
    "phosphate_phosphonate_step2": 7.2,
    "sulfonylurea": 5.5,
    "imidazole": 6.95,
    "pyrazole": 2.5,
    "pyridine": 5.2,
    "purine": 4.1,
    "sulfonamide_optional": 10.0,
    "phenol_optional": 10.0,
    "thiol_optional": 10.0,
}


def _rule_entry(
    *,
    rule_id: str,
    description: str,
    smarts: str,
    atom_indices: list[int],
    charge_delta: int,
    pka_estimate: float | None = None,
    ph: float | None = None,
    decision: str | None = None,
) -> dict[str, Any]:
    entry = {
        "rule_id": str(rule_id),
        "description": str(description),
        "smarts": str(smarts),
        "atom_indices": [int(index) for index in atom_indices],
        "charge_delta": int(charge_delta),
    }
    if pka_estimate is not None:
        entry["pka_estimate"] = float(pka_estimate)
    if ph is not None:
        entry["ph"] = float(ph)
    if decision is not None:
        entry["decision"] = str(decision)
    return entry


def _apply_carboxylic_acid_rules(
    mol: Any, rules: list[dict[str, Any]], ph: float
) -> Any:
    from rdkit import Chem

    pka = PKA_ESTIMATES["carboxylic_acid"]
    neutral_smarts = "[CX3](=[OX1])[OX2H1]"
    neutral_pattern = Chem.MolFromSmarts(neutral_smarts)
    if ph > pka:
        while True:
            modified = {
                int(idx)
                for rule in rules
                for idx in rule.get("atom_indices", [])
            }
            matches = [
                match
                for match in mol.GetSubstructMatches(
                    neutral_pattern, uniquify=True
                )
                if int(match[2]) not in modified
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
                        f"carboxylic acid O-H deprotonated to carboxylate at "
                        f"requested pH={ph:.2f} (approx pKa {pka:.1f}; pH > pKa)"
                    ),
                    smarts=neutral_smarts,
                    atom_indices=[int(v) for v in match],
                    charge_delta=-1,
                    pka_estimate=pka,
                    ph=ph,
                    decision="deprotonated_carboxylate",
                )
            )
    elif ph < pka:
        anion_smarts = "[CX3](=[OX1])[O-]"
        anion_pattern = Chem.MolFromSmarts(anion_smarts)
        while True:
            matches = [
                match
                for match in mol.GetSubstructMatches(anion_pattern, uniquify=True)
                if int(mol.GetAtomWithIdx(int(match[2])).GetFormalCharge()) < 0
            ]
            if not matches:
                break
            match = matches[0]
            oxygen_index = int(match[2])
            mol = _set_atom_charge_and_hydrogens(
                mol, oxygen_index, delta_charge=1, delta_h=1
            )
            rules.append(
                _rule_entry(
                    rule_id="carboxylic_acid_protonation",
                    description=(
                        f"carboxylate protonated to neutral carboxylic acid at "
                        f"requested pH={ph:.2f} (approx pKa {pka:.1f}; pH < pKa)"
                    ),
                    smarts=anion_smarts,
                    atom_indices=[int(v) for v in match],
                    charge_delta=1,
                    pka_estimate=pka,
                    ph=ph,
                    decision="protonated_carboxylic_acid",
                )
            )
    return mol


def _apply_sulfonylurea_rules(
    mol: Any, rules: list[dict[str, Any]], ph: float
) -> Any:
    from rdkit import Chem

    pka = PKA_ESTIMATES["sulfonylurea"]
    neutral_smarts = "[NX3H1]([SX4](=O)(=O))[CX3](=O)"
    neutral_pattern = Chem.MolFromSmarts(neutral_smarts)
    if ph > pka:
        changed = True
        while changed:
            changed = False
            for match in mol.GetSubstructMatches(neutral_pattern, uniquify=True):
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
                            f"sulfonylurea acidic N-H deprotonated at "
                            f"requested pH={ph:.2f} (approx pKa {pka:.1f}; "
                            "pH > pKa)"
                        ),
                        smarts=neutral_smarts,
                        atom_indices=[int(v) for v in match],
                        charge_delta=-1,
                        pka_estimate=pka,
                        ph=ph,
                        decision="deprotonated_sulfonylurea",
                    )
                )
                changed = True
                break
    elif ph < pka:
        anion_smarts = "[N;-1]([SX4](=O)(=O))[CX3](=O)"
        anion_pattern = Chem.MolFromSmarts(anion_smarts)
        if anion_pattern is not None:
            while True:
                matches = list(
                    mol.GetSubstructMatches(anion_pattern, uniquify=True)
                )
                if not matches:
                    break
                match = matches[0]
                nitrogen_index = int(match[0])
                if int(mol.GetAtomWithIdx(nitrogen_index).GetFormalCharge()) >= 0:
                    break
                mol = _set_atom_charge_and_hydrogens(
                    mol, nitrogen_index, delta_charge=1, delta_h=1
                )
                rules.append(
                    _rule_entry(
                        rule_id="sulfonylurea_protonation",
                        description=(
                            f"sulfonylurea anion protonated to neutral N-H at "
                            f"requested pH={ph:.2f} (approx pKa {pka:.1f}; "
                            "pH < pKa)"
                        ),
                        smarts=anion_smarts,
                        atom_indices=[int(v) for v in match],
                        charge_delta=1,
                        pka_estimate=pka,
                        ph=ph,
                        decision="protonated_sulfonylurea",
                    )
                )
    return mol


def _apply_sulfonamide_rules(
    mol: Any, rules: list[dict[str, Any]], ph: float
) -> Any:
    from rdkit import Chem

    pka = PKA_ESTIMATES["sulfonamide_optional"]
    neutral_smarts = "[NX3;H2,H1]([SX4](=O)(=O))"
    neutral_pattern = Chem.MolFromSmarts(neutral_smarts)
    if ph > pka and neutral_pattern is not None:
        while True:
            applied = False
            for match in mol.GetSubstructMatches(neutral_pattern, uniquify=True):
                nitrogen_index = int(match[0])
                atom = mol.GetAtomWithIdx(nitrogen_index)
                if atom.GetFormalCharge() != 0:
                    continue
                if any(
                    bond.GetOtherAtom(atom).GetAtomicNum() == 6
                    and any(
                        other_bond.GetBondType() == Chem.BondType.DOUBLE
                        and other_bond.GetOtherAtom(bond.GetOtherAtom(atom)).GetAtomicNum() == 8
                        for other_bond in bond.GetOtherAtom(atom).GetBonds()
                    )
                    for bond in atom.GetBonds()
                    if bond.GetOtherAtom(atom).GetAtomicNum() == 6
                ):
                    continue
                mol = _set_atom_charge_and_hydrogens(
                    mol, nitrogen_index, delta_charge=-1, delta_h=-1
                )
                rules.append(
                    _rule_entry(
                        rule_id="sulfonamide_deprotonation",
                        description=(
                            f"sulfonamide N-H deprotonated at requested "
                            f"pH={ph:.2f} (approx pKa {pka:.1f}; pH > pKa)"
                        ),
                        smarts=neutral_smarts,
                        atom_indices=[int(v) for v in match],
                        charge_delta=-1,
                        pka_estimate=pka,
                        ph=ph,
                        decision="deprotonated_sulfonamide",
                    )
                )
                applied = True
                break
            if not applied:
                break
    elif ph < pka:
        anion_smarts = "[N;-1]([SX4](=O)(=O))"
        anion_pattern = Chem.MolFromSmarts(anion_smarts)
        if anion_pattern is not None:
            for match in list(
                mol.GetSubstructMatches(anion_pattern, uniquify=True)
            ):
                nitrogen_index = int(match[0])
                atom = mol.GetAtomWithIdx(nitrogen_index)
                if atom.GetFormalCharge() >= 0:
                    continue
                if any(
                    bond.GetOtherAtom(atom).GetAtomicNum() == 6
                    and any(
                        other_bond.GetBondType() == Chem.BondType.DOUBLE
                        and other_bond.GetOtherAtom(
                            bond.GetOtherAtom(atom)
                        ).GetAtomicNum() == 8
                        for other_bond in bond.GetOtherAtom(atom).GetBonds()
                    )
                    for bond in atom.GetBonds()
                    if bond.GetOtherAtom(atom).GetAtomicNum() == 6
                ):
                    continue
                mol = _set_atom_charge_and_hydrogens(
                    mol, nitrogen_index, delta_charge=1, delta_h=1
                )
                rules.append(
                    _rule_entry(
                        rule_id="sulfonamide_protonation",
                        description=(
                            f"sulfonamide anion protonated to neutral N-H at "
                            f"requested pH={ph:.2f} (approx pKa {pka:.1f}; "
                            "pH < pKa)"
                        ),
                        smarts=anion_smarts,
                        atom_indices=[int(v) for v in match],
                        charge_delta=1,
                        pka_estimate=pka,
                        ph=ph,
                        decision="protonated_sulfonamide",
                    )
                )
    return mol


def _apply_phosphate_rules(
    mol: Any, rules: list[dict[str, Any]], ph: float
) -> Any:
    from rdkit import Chem

    pka1 = PKA_ESTIMATES["phosphate_phosphonate_step1"]
    pka2 = PKA_ESTIMATES["phosphate_phosphonate_step2"]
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
        negative_oxygens = []
        oxygen_count = 0
        for bond in phosphorus.GetBonds():
            neighbor = bond.GetOtherAtom(phosphorus)
            if neighbor.GetAtomicNum() != 8:
                continue
            oxygen_count += 1
            if int(neighbor.GetFormalCharge()) < 0:
                negative_oxygens.append(int(neighbor.GetIdx()))
            if (
                int(neighbor.GetFormalCharge()) == 0
                and neighbor.GetDegree() == 1
                and int(neighbor.GetTotalNumHs()) >= 1
                and bond.GetBondType() == Chem.BondType.SINGLE
            ):
                oxygen_neighbors.append(int(neighbor.GetIdx()))
        if oxygen_count < 2:
            continue
        max_negative = 2 if oxygen_count >= 3 else 1
        target_negative = min(
            max_negative,
            (1 if ph > pka1 else 0) + (1 if ph > pka2 else 0),
        )
        current_negative = len(negative_oxygens)
        if target_negative > current_negative and oxygen_neighbors:
            to_deprotonate = sorted(oxygen_neighbors)[
                : target_negative - current_negative
            ]
            for oxygen_index in to_deprotonate:
                mol = _set_atom_charge_and_hydrogens(
                    mol, oxygen_index, delta_charge=-1, delta_h=-1
                )
            rules.append(
                _rule_entry(
                    rule_id="phosphate_phosphonate_deprotonation",
                    description=(
                        f"phosphate/phosphonate O-H deprotonated at requested "
                        f"pH={ph:.2f} (stepwise approx pKa {pka1:.1f}/{pka2:.1f}; "
                        f"bounded to at most -{max_negative})"
                    ),
                    smarts=smarts,
                    atom_indices=[phosphorus_index, *to_deprotonate],
                    charge_delta=-len(to_deprotonate),
                    pka_estimate=pka2,
                    ph=ph,
                    decision="deprotonated_phosphate_phosphonate",
                )
            )
        elif target_negative < current_negative and negative_oxygens:
            to_protonate = sorted(negative_oxygens)[
                : current_negative - target_negative
            ]
            for oxygen_index in to_protonate:
                mol = _set_atom_charge_and_hydrogens(
                    mol, oxygen_index, delta_charge=1, delta_h=1
                )
            rules.append(
                _rule_entry(
                    rule_id="phosphate_phosphonate_protonation",
                    description=(
                        f"phosphate/phosphonate anion protonated at requested "
                        f"pH={ph:.2f} (stepwise approx pKa {pka1:.1f}/{pka2:.1f})"
                    ),
                    smarts=smarts,
                    atom_indices=[phosphorus_index, *to_protonate],
                    charge_delta=len(to_protonate),
                    pka_estimate=pka2,
                    ph=ph,
                    decision="protonated_phosphate_phosphonate",
                )
            )
    return mol


def _apply_amidine_guanidine_rules(
    mol: Any, rules: list[dict[str, Any]], ph: float
) -> Any:
    from rdkit import Chem

    pka = PKA_ESTIMATES["amidine_guanidine"]
    neutral_smarts = "[CX3](=[NX2;+0])([NX3])"
    neutral_pattern = Chem.MolFromSmarts(neutral_smarts)
    protonated_smarts = "[CX3](=[N;+1])([NX3])"
    protonated_pattern = Chem.MolFromSmarts(protonated_smarts)
    if ph < pka:
        changed = True
        while changed:
            changed = False
            for match in mol.GetSubstructMatches(neutral_pattern, uniquify=True):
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
                            f"amidine/guanidine imine N protonated at requested "
                            f"pH={ph:.2f} (approx pKa {pka:.1f}; pH < pKa)"
                        ),
                        smarts=neutral_smarts,
                        atom_indices=[int(v) for v in match],
                        charge_delta=1,
                        pka_estimate=pka,
                        ph=ph,
                        decision="protonated_amidine_guanidine",
                    )
                )
                changed = True
                break
    elif ph > pka and protonated_pattern is not None:
        changed = True
        while changed:
            changed = False
            for match in mol.GetSubstructMatches(
                protonated_pattern, uniquify=True
            ):
                imine_nitrogen = int(match[1])
                atom = mol.GetAtomWithIdx(imine_nitrogen)
                if atom.GetFormalCharge() != 1:
                    continue
                try:
                    mol = _set_atom_charge_and_hydrogens(
                        mol, imine_nitrogen, delta_charge=-1, delta_h=-1
                    )
                except Exception:
                    continue
                rules.append(
                    _rule_entry(
                        rule_id="amidine_guanidine_deprotonation",
                        description=(
                            f"amidine/guanidine iminium N deprotonated at "
                            f"requested pH={ph:.2f} (approx pKa {pka:.1f}; "
                            "pH > pKa)"
                        ),
                        smarts=protonated_smarts,
                        atom_indices=[int(v) for v in match],
                        charge_delta=-1,
                        pka_estimate=pka,
                        ph=ph,
                        decision="neutral_amidine_guanidine",
                    )
                )
                changed = True
                break
    return mol


def _is_basic_aliphatic_amine(
    atom: Any, *, expected_charge: int = 0
) -> bool:
    if atom.GetAtomicNum() != 7:
        return False
    if atom.GetFormalCharge() != expected_charge or atom.GetIsAromatic():
        return False
    if atom.GetDegree() < 1:
        return False
    if expected_charge == 0 and atom.GetTotalValence() > 3:
        return False
    if expected_charge == 1 and atom.GetTotalNumHs() < 1:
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
                if (
                    other.GetAtomicNum() == 8
                    and neighbor_bond.GetBondType()
                    == neighbor_bond.GetBondType().DOUBLE
                ):
                    return False
        elif atomic_number in (7, 8, 9, 17, 35, 53):
            return False
    return True


def _aromatic_ring_systems(mol: Any) -> list[list[tuple[int, ...]]]:
    """Return connected components of aromatic rings (fused aromatic systems)."""

    ring_info = mol.GetRingInfo()
    aromatic_rings = [
        tuple(int(idx) for idx in ring)
        for ring in ring_info.AtomRings()
        if all(mol.GetAtomWithIdx(int(idx)).GetIsAromatic() for idx in ring)
    ]
    if not aromatic_rings:
        return []
    ring_sets = [set(ring) for ring in aromatic_rings]
    visited = [False] * len(aromatic_rings)
    systems: list[list[tuple[int, ...]]] = []
    for start in range(len(aromatic_rings)):
        if visited[start]:
            continue
        stack = [start]
        visited[start] = True
        component: list[tuple[int, ...]] = []
        while stack:
            current = stack.pop()
            component.append(aromatic_rings[current])
            for nxt in range(len(aromatic_rings)):
                if not visited[nxt] and (ring_sets[current] & ring_sets[nxt]):
                    visited[nxt] = True
                    stack.append(nxt)
        systems.append(component)
    return systems


def _is_tetrazole_ring(mol: Any, ring: tuple[int, ...]) -> bool:
    if len(ring) != 5:
        return False
    nums = [mol.GetAtomWithIdx(idx).GetAtomicNum() for idx in ring]
    return nums.count(7) == 4 and nums.count(6) == 1


def _ring_has_exocyclic_carbonyl(mol: Any, ring: tuple[int, ...]) -> bool:
    from rdkit import Chem

    ring_set = set(ring)
    for idx in ring:
        atom = mol.GetAtomWithIdx(idx)
        if atom.GetAtomicNum() != 6:
            continue
        for bond in atom.GetBonds():
            other = bond.GetOtherAtom(atom)
            if (
                other.GetIdx() not in ring_set
                and other.GetAtomicNum() in (8, 16)
                and bond.GetBondType() == Chem.BondType.DOUBLE
            ):
                return True
    return False


def _apply_tetrazole_rules(
    mol: Any, rules: list[dict[str, Any]], ph: float
) -> Any:
    """Apply acidic N-H deprotonation/protonation for 5-ring 1H/2H-tetrazoles."""

    pka = PKA_ESTIMATES["tetrazole"]
    tetrazole_smarts = "[nX3H1;r5;+0]:1:[n;r5]:[n;r5]:[n;r5]:[c;r5]:1"
    tetrazolate_smarts = "[n-;r5]:1:[n;r5]:[n;r5]:[n;r5]:[c;r5]:1"
    rings = [
        tuple(int(idx) for idx in ring)
        for ring in mol.GetRingInfo().AtomRings()
        if all(mol.GetAtomWithIdx(int(idx)).GetIsAromatic() for idx in ring)
        and _is_tetrazole_ring(mol, tuple(int(idx) for idx in ring))
    ]
    for ring in rings:
        ring_atoms = [mol.GetAtomWithIdx(idx) for idx in ring]
        if ph > pka:
            if any(
                atom.GetAtomicNum() == 7 and int(atom.GetFormalCharge()) < 0
                for atom in ring_atoms
            ):
                continue
            acidic_nh = sorted(
                idx
                for idx in ring
                if mol.GetAtomWithIdx(idx).GetAtomicNum() == 7
                and int(mol.GetAtomWithIdx(idx).GetFormalCharge()) == 0
                and int(mol.GetAtomWithIdx(idx).GetTotalNumHs()) >= 1
            )
            if not acidic_nh:
                continue
            target = acidic_nh[0]
            mol = _set_atom_charge_and_hydrogens(
                mol, target, delta_charge=-1, delta_h=-1
            )
            rules.append(
                _rule_entry(
                    rule_id="tetrazole_deprotonation",
                    description=(
                        f"tetrazole acidic N-H deprotonated to tetrazolate at "
                        f"requested pH={ph:.2f} (approx pKa {pka:.1f}; pH > pKa)"
                    ),
                    smarts=tetrazole_smarts,
                    atom_indices=[target, *sorted(idx for idx in ring if idx != target)],
                    charge_delta=-1,
                    pka_estimate=pka,
                    ph=ph,
                    decision="deprotonated_tetrazolate",
                )
            )
        elif ph < pka:
            anionic_n = sorted(
                idx
                for idx in ring
                if mol.GetAtomWithIdx(idx).GetAtomicNum() == 7
                and int(mol.GetAtomWithIdx(idx).GetFormalCharge()) < 0
            )
            if not anionic_n:
                continue
            target = anionic_n[0]
            mol = _set_atom_charge_and_hydrogens(
                mol, target, delta_charge=1, delta_h=1
            )
            rules.append(
                _rule_entry(
                    rule_id="tetrazole_protonation",
                    description=(
                        f"tetrazolate anion protonated to neutral tetrazole at "
                        f"requested pH={ph:.2f} (approx pKa {pka:.1f}; pH < pKa)"
                    ),
                    smarts=tetrazolate_smarts,
                    atom_indices=[target, *sorted(idx for idx in ring if idx != target)],
                    charge_delta=1,
                    pka_estimate=pka,
                    ph=ph,
                    decision="protonated_tetrazole",
                )
            )
    return mol



_PREP_ENV_VARS = (
    "BETELGEUZE_DISABLE_RUST_PREP_PROTONATION",
    "BETELGEUZE_DISABLE_RUST_PREP",
    "BETELGEUZE_DISABLE_RUST",
)


def _prep_native_module(*function_names: str) -> Any | None:
    for env_name in _PREP_ENV_VARS:
        value = str(os.environ.get(env_name, "")).strip().lower()
        if value in {"1", "true", "yes", "on"}:
            return None
    try:
        package = importlib.import_module("betelgeuze_engine_v2_native")
    except Exception:
        return None
    module = getattr(package, "betelgeuze_engine_v2_native", package)
    for candidate in (module, package):
        if all(callable(getattr(candidate, name, None)) for name in function_names):
            return candidate
    return None


def _mol_adjacency_matrix(mol: Any) -> np.ndarray:
    count = int(mol.GetNumAtoms())
    adjacency = np.zeros((count, count), dtype=np.uint8)
    for bond in mol.GetBonds():
        first = int(bond.GetBeginAtomIdx())
        second = int(bond.GetEndAtomIdx())
        adjacency[first, second] = 1
        adjacency[second, first] = 1
    return adjacency


def _are_atoms_within_bonds(
    mol: Any, idx_a: int, idx_b: int, max_bonds: int = 3
) -> bool:
    if idx_a == idx_b:
        return True
    visited = {idx_a}
    frontier = {idx_a}
    for _ in range(max_bonds):
        next_frontier: set[int] = set()
        for current in frontier:
            for neighbor in mol.GetAtomWithIdx(current).GetNeighbors():
                nxt = int(neighbor.GetIdx())
                if nxt == idx_b:
                    return True
                if nxt not in visited:
                    visited.add(nxt)
                    next_frontier.add(nxt)
        if not next_frontier:
            break
        frontier = next_frontier
    return False


def _has_proximal_protonated_aliphatic_amine(
    mol: Any, atom_index: int, all_amine_indices: list[int]
) -> bool:
    ring_info = mol.GetRingInfo()
    same_ring_atoms: set[int] = set()
    for ring in ring_info.AtomRings():
        if atom_index in ring and not all(
            mol.GetAtomWithIdx(int(idx)).GetIsAromatic() for idx in ring
        ):
            same_ring_atoms.update(int(idx) for idx in ring)
    candidates: list[int] = []
    for other_index in all_amine_indices:
        if other_index == atom_index:
            continue
        other_atom = mol.GetAtomWithIdx(other_index)
        if int(other_atom.GetFormalCharge()) <= 0:
            continue
        if other_index in same_ring_atoms:
            return True
        candidates.append(int(other_index))
    if not candidates:
        return False
    native = _prep_native_module("prep_graph_within_bonds_batch")
    if native is not None:
        try:
            adjacency = _mol_adjacency_matrix(mol)
            sources = np.full(len(candidates), int(atom_index), dtype=np.int64)
            targets = np.asarray(candidates, dtype=np.int64)
            flags = native.prep_graph_within_bonds_batch(
                adjacency, sources, targets, 3
            )
            return bool(np.any(np.asarray(flags) != 0))
        except Exception:
            pass
    return any(
        _are_atoms_within_bonds(mol, atom_index, other_index, max_bonds=3)
        for other_index in candidates
    )


def _apply_aliphatic_amine_rules(
    mol: Any, rules: list[dict[str, Any]], ph: float
) -> Any:
    from rdkit import Chem

    pka1 = PKA_ESTIMATES["aliphatic_amine"]
    pka2 = PKA_ESTIMATES["aliphatic_amine_proximal_second"]
    neutral_smarts = "[NX3;+0]"
    protonated_smarts = "[NX4;+1]"
    all_basic_amines = sorted(
        atom.GetIdx()
        for atom in mol.GetAtoms()
        if _is_basic_aliphatic_amine(atom, expected_charge=0)
        or _is_basic_aliphatic_amine(atom, expected_charge=1)
    )
    if ph < pka1:
        neutral_pattern = Chem.MolFromSmarts(neutral_smarts)
        matches = [
            int(match[0])
            for match in mol.GetSubstructMatches(neutral_pattern, uniquify=True)
            if _is_basic_aliphatic_amine(mol.GetAtomWithIdx(int(match[0])))
        ]
        for nitrogen_index in sorted(set(matches)):
            atom = mol.GetAtomWithIdx(nitrogen_index)
            if not _is_basic_aliphatic_amine(atom):
                continue
            proximal_charged = _has_proximal_protonated_aliphatic_amine(
                mol, nitrogen_index, all_basic_amines
            )
            effective_pka = pka2 if proximal_charged else pka1
            if ph >= effective_pka:
                continue
            mol = _set_atom_charge_and_hydrogens(
                mol, nitrogen_index, delta_charge=1, delta_h=1
            )
            rules.append(
                _rule_entry(
                    rule_id="aliphatic_amine_protonation",
                    description=(
                        f"aliphatic amine N protonated to ammonium at requested "
                        f"pH={ph:.2f} (approx pKa {effective_pka:.1f}; pH < pKa; "
                        "excludes amide/aniline/sulfonamide/phosphoramide/aromatic N)"
                    ),
                    smarts=neutral_smarts,
                    atom_indices=[nitrogen_index],
                    charge_delta=1,
                    pka_estimate=effective_pka,
                    ph=ph,
                    decision="protonated_ammonium",
                )
            )
    # Deprotonate pre-protonated aliphatic ammoniums when pH > effective pKa
    # (including diprotonated proximal diamines such as piperazine at pH 7.4).
    protonated_pattern = Chem.MolFromSmarts(protonated_smarts)
    if protonated_pattern is not None:
        candidates = [
            int(match[0])
            for match in mol.GetSubstructMatches(
                protonated_pattern, uniquify=True
            )
            if _is_basic_aliphatic_amine(
                mol.GetAtomWithIdx(int(match[0])), expected_charge=1
            )
        ]
        for nitrogen_index in sorted(set(candidates), reverse=True):
            atom = mol.GetAtomWithIdx(nitrogen_index)
            if not _is_basic_aliphatic_amine(atom, expected_charge=1):
                continue
            proximal_charged = _has_proximal_protonated_aliphatic_amine(
                mol, nitrogen_index, all_basic_amines
            )
            effective_pka = pka2 if proximal_charged else pka1
            if ph <= effective_pka:
                continue
            try:
                mol = _set_atom_charge_and_hydrogens(
                    mol, nitrogen_index, delta_charge=-1, delta_h=-1
                )
            except Exception:
                continue
            rules.append(
                _rule_entry(
                    rule_id="aliphatic_amine_deprotonation",
                    description=(
                        f"aliphatic ammonium N-H deprotonated to neutral "
                        f"amine at requested pH={ph:.2f} (approx pKa "
                        f"{effective_pka:.1f}; pH > pKa)"
                    ),
                    smarts=protonated_smarts,
                    atom_indices=[nitrogen_index],
                    charge_delta=-1,
                    pka_estimate=effective_pka,
                    ph=ph,
                    decision="neutral_aliphatic_amine",
                )
            )
    return mol


def _is_carbocyclic_aniline(
    mol: Any, atom: Any, *, expected_charge: int = 0
) -> bool:
    """Match an exocyclic amine directly attached to an all-carbon aromatic ring."""

    if atom.GetAtomicNum() != 7 or atom.GetIsAromatic():
        return False
    if int(atom.GetFormalCharge()) != expected_charge:
        return False
    if expected_charge == 0 and atom.GetTotalValence() > 3:
        return False
    if expected_charge == 1 and int(atom.GetTotalNumHs()) < 1:
        return False
    ring_info = mol.GetRingInfo()
    carbocyclic_aromatic_atoms: set[int] = set()
    for ring in ring_info.AtomRings():
        if len(ring) == 6 and all(
            mol.GetAtomWithIdx(int(idx)).GetIsAromatic()
            and mol.GetAtomWithIdx(int(idx)).GetAtomicNum() == 6
            for idx in ring
        ):
            carbocyclic_aromatic_atoms.update(int(idx) for idx in ring)
    aryl_carbon_count = 0
    for bond in atom.GetBonds():
        if bond.GetBondType() != bond.GetBondType().SINGLE:
            return False
        neighbor = bond.GetOtherAtom(atom)
        anum = neighbor.GetAtomicNum()
        if neighbor.GetIsAromatic():
            if anum != 6 or neighbor.GetIdx() not in carbocyclic_aromatic_atoms:
                return False
            aryl_carbon_count += 1
        elif anum == 6:
            for nb in neighbor.GetBonds():
                other = nb.GetOtherAtom(neighbor)
                if other.GetIdx() == atom.GetIdx():
                    continue
                if nb.GetBondType() == nb.GetBondType().DOUBLE:
                    return False
        elif anum in (7, 8, 9, 15, 16, 17, 35, 53):
            return False
    return aryl_carbon_count == 1


def _apply_aniline_rules(
    mol: Any, rules: list[dict[str, Any]], ph: float
) -> Any:
    pka = PKA_ESTIMATES["aniline"]
    neutral_smarts = "[NX3;+0]c1ccccc1"
    protonated_smarts = "[NX4;+1]c1ccccc1"
    if ph < pka:
        candidates = sorted(
            atom.GetIdx()
            for atom in mol.GetAtoms()
            if _is_carbocyclic_aniline(mol, atom, expected_charge=0)
        )
        for nitrogen_index in candidates:
            atom = mol.GetAtomWithIdx(nitrogen_index)
            if not _is_carbocyclic_aniline(mol, atom, expected_charge=0):
                continue
            mol = _set_atom_charge_and_hydrogens(
                mol, nitrogen_index, delta_charge=1, delta_h=1
            )
            rules.append(
                _rule_entry(
                    rule_id="aniline_protonation",
                    description=(
                        f"aniline aromatic amine N protonated to anilinium at "
                        f"requested pH={ph:.2f} (approx pKa {pka:.1f}; pH < pKa)"
                    ),
                    smarts=neutral_smarts,
                    atom_indices=[nitrogen_index],
                    charge_delta=1,
                    pka_estimate=pka,
                    ph=ph,
                    decision="protonated_anilinium",
                )
            )
    elif ph > pka:
        candidates = sorted(
            atom.GetIdx()
            for atom in mol.GetAtoms()
            if _is_carbocyclic_aniline(mol, atom, expected_charge=1)
        )
        for nitrogen_index in candidates:
            atom = mol.GetAtomWithIdx(nitrogen_index)
            if not _is_carbocyclic_aniline(mol, atom, expected_charge=1):
                continue
            try:
                mol = _set_atom_charge_and_hydrogens(
                    mol, nitrogen_index, delta_charge=-1, delta_h=-1
                )
            except Exception:
                continue
            rules.append(
                _rule_entry(
                    rule_id="aniline_deprotonation",
                    description=(
                        f"anilinium N-H deprotonated to neutral aniline at "
                        f"requested pH={ph:.2f} (approx pKa {pka:.1f}; pH > pKa)"
                    ),
                    smarts=protonated_smarts,
                    atom_indices=[nitrogen_index],
                    charge_delta=-1,
                    pka_estimate=pka,
                    ph=ph,
                    decision="neutral_aniline",
                )
            )
    return mol


def _classify_aromatic_base_site(
    mol: Any,
    atom_index: int,
    system_rings: list[tuple[int, ...]],
) -> tuple[str, str, str, float, str] | None:
    """Classify a candidate aromatic ring nitrogen into a safe base family.

    Excludes non-basic/weakly basic poly-nitrogen heterocycles (tetrazole,
    triazole, oxazole/thiazole, xanthine/caffeine, standalone diazines/triazines)
    so they are never over-protonated into impossible poly-cations.
    """

    if any(_ring_has_exocyclic_carbonyl(mol, ring) for ring in system_rings):
        return None

    member_rings = [ring for ring in system_rings if atom_index in ring]
    if not member_rings:
        return None

    # Check fused aminopurine (e.g., adenine: 6-ring with 2 N + 4 C fused to
    # 5-ring with 2 N + 3 C, carrying an exocyclic -NH2 on the 6-ring).
    six_rings = [r for r in system_rings if len(r) == 6]
    five_rings = [r for r in system_rings if len(r) == 5]
    is_fused_purine = False
    is_aminopurine = False
    if six_rings and five_rings:
        for r6 in six_rings:
            r6_nums = [mol.GetAtomWithIdx(i).GetAtomicNum() for i in r6]
            if r6_nums.count(7) == 2 and r6_nums.count(6) == 4:
                for r5 in five_rings:
                    if len(set(r6) & set(r5)) >= 2:
                        r5_nums = [
                            mol.GetAtomWithIdx(i).GetAtomicNum() for i in r5
                        ]
                        if r5_nums.count(7) == 2 and r5_nums.count(6) == 3:
                            is_fused_purine = True
                            r6_set = set(r6)
                            for idx in r6:
                                atom = mol.GetAtomWithIdx(idx)
                                if atom.GetAtomicNum() != 6:
                                    continue
                                for nb in atom.GetNeighbors():
                                    if (
                                        nb.GetIdx() not in r6_set
                                        and not nb.GetIsAromatic()
                                        and nb.GetAtomicNum() == 7
                                    ):
                                        is_aminopurine = True
    if is_fused_purine:
        if is_aminopurine and any(len(r) == 6 for r in member_rings):
            return (
                "purine",
                "aminopurine aromatic N in fused 6-ring",
                "[nX2r6;+0]",
                PKA_ESTIMATES["purine"],
                "purine_neutral_policy",
            )
        return None

    # Inspect individual rings containing this nitrogen.
    for ring in sorted(member_rings, key=len):
        nums = [mol.GetAtomWithIdx(i).GetAtomicNum() for i in ring]
        n_count = nums.count(7)
        c_count = nums.count(6)
        if len(ring) == 6:
            # True pyridine / quinoline / isoquinoline: exactly 1 N, 5 C.
            if n_count == 1 and c_count == 5:
                return (
                    "pyridine",
                    "pyridine-like aromatic N in 6-ring",
                    "[nX2r6;+0]",
                    PKA_ESTIMATES["pyridine"],
                    "pyridine_ph74_neutral_policy",
                )
        elif len(ring) == 5:
            # Only 5-ring diazoles (2 N, 3 C); excludes triazole/tetrazole/oxazole/thiazole.
            if n_count == 2 and c_count == 3:
                n_indices = [
                    i for i in ring if mol.GetAtomWithIdx(i).GetAtomicNum() == 7
                ]
                adjacent = mol.GetBondBetweenAtoms(n_indices[0], n_indices[1]) is not None
                if adjacent:
                    return (
                        "imidazole",
                        "pyrazole-like aromatic N in 5-ring",
                        "[nX2r5;+0]",
                        PKA_ESTIMATES["pyrazole"],
                        "imidazole_ph74_neutral_policy",
                    )
                return (
                    "imidazole",
                    "imidazole-like pyridine N in 5-ring",
                    "[nX2r5;+0]",
                    PKA_ESTIMATES["imidazole"],
                    "imidazole_ph74_neutral_policy",
                )
    return None


def _record_aromatic_base_rules(
    mol: Any, rules: list[dict[str, Any]], ph: float
) -> Any:
    """Apply pH-aware aromatic ring base rules with max-1 protonation per fused system."""

    systems = _aromatic_ring_systems(mol)
    for system_rings in systems:
        system_atoms = sorted({idx for ring in system_rings for idx in ring})
        # First deprotonate any pre-protonated [n+] if pH > its site pKa.
        for atom_index in system_atoms:
            atom = mol.GetAtomWithIdx(atom_index)
            if (
                atom.GetAtomicNum() != 7
                or not atom.GetIsAromatic()
                or int(atom.GetFormalCharge()) != 1
                or int(atom.GetTotalNumHs()) < 1
            ):
                continue
            spec = _classify_aromatic_base_site(mol, atom_index, system_rings)
            if spec is None:
                continue
            name, label, _neutral_smarts, pka, _neutral_rule_id = spec
            if ph <= pka:
                continue
            protonated_smarts = (
                "[n+;r5]"
                if any(len(r) == 5 and atom_index in r for r in system_rings)
                else "[n+;r6]"
            )
            try:
                mol = _set_atom_charge_and_hydrogens(
                    mol, atom_index, delta_charge=-1, delta_h=-1
                )
            except Exception:
                continue
            rules.append(
                _rule_entry(
                    rule_id=f"{name}_deprotonation",
                    description=(
                        f"{label} cation deprotonated to neutral at "
                        f"requested pH={ph:.2f} (approx pKa {pka:.2f}; "
                        "pH > pKa)"
                    ),
                    smarts=protonated_smarts,
                    atom_indices=[atom_index],
                    charge_delta=-1,
                    pka_estimate=pka,
                    ph=ph,
                    decision=f"neutral_{name}",
                )
            )

        # Enforce invariant: at most one protonated aromatic ring N per fused system.
        already_protonated = any(
            mol.GetAtomWithIdx(idx).GetAtomicNum() == 7
            and int(mol.GetAtomWithIdx(idx).GetFormalCharge()) > 0
            for idx in system_atoms
        )
        candidates: list[tuple[float, int, tuple[str, str, str, float, str]]] = []
        for atom_index in system_atoms:
            atom = mol.GetAtomWithIdx(atom_index)
            if (
                atom.GetAtomicNum() != 7
                or not atom.GetIsAromatic()
                or int(atom.GetFormalCharge()) != 0
                or int(atom.GetDegree()) != 2
                or int(atom.GetTotalNumHs()) != 0
            ):
                continue
            spec = _classify_aromatic_base_site(mol, atom_index, system_rings)
            if spec is None:
                continue
            candidates.append((-spec[3], atom_index, spec))

        if not candidates:
            continue
        # Pick highest-pKa site first (tie-break by smallest atom index).
        candidates.sort()
        protonated_in_system = already_protonated
        for _neg_pka, atom_index, spec in candidates:
            name, label, neutral_smarts, pka, neutral_rule_id = spec
            if ph < pka and not protonated_in_system:
                mol = _set_atom_charge_and_hydrogens(
                    mol, atom_index, delta_charge=1, delta_h=1
                )
                protonated_in_system = True
                rules.append(
                    _rule_entry(
                        rule_id=f"{name}_protonation",
                        description=(
                            f"{label} protonated at requested pH={ph:.2f} "
                            f"(approx pKa {pka:.2f}; pH < pKa)"
                        ),
                        smarts=neutral_smarts,
                        atom_indices=[atom_index],
                        charge_delta=1,
                        pka_estimate=pka,
                        ph=ph,
                        decision=f"protonated_{name}",
                    )
                )
            elif ph >= pka:
                rules.append(
                    _rule_entry(
                        rule_id=neutral_rule_id,
                        description=(
                            f"{label} retained neutral at requested "
                            f"pH={ph:.2f} (approx pKa {pka:.2f}; pH >= pKa)"
                        ),
                        smarts=neutral_smarts,
                        atom_indices=[atom_index],
                        charge_delta=0,
                        pka_estimate=pka,
                        ph=ph,
                        decision=f"neutral_{name}",
                    )
                )
    return mol


def _apply_phenol_thiol_rules(
    mol: Any, rules: list[dict[str, Any]], ph: float
) -> Any:
    from rdkit import Chem

    phenol_pka = PKA_ESTIMATES["phenol_optional"]
    thiol_pka = PKA_ESTIMATES["thiol_optional"]
    phenol_smarts = "[OX2H1]c"
    phenol_anion_smarts = "[O-]c"
    thiol_smarts = "[SX2H1]"
    thiol_anion_smarts = "[S-]"
    if ph > phenol_pka:
        pattern = Chem.MolFromSmarts(phenol_smarts)
        for match in list(mol.GetSubstructMatches(pattern, uniquify=True)):
            oxygen_index = int(match[0])
            atom = mol.GetAtomWithIdx(oxygen_index)
            if atom.GetFormalCharge() != 0:
                continue
            mol = _set_atom_charge_and_hydrogens(
                mol, oxygen_index, delta_charge=-1, delta_h=-1
            )
            rules.append(
                _rule_entry(
                    rule_id="phenol_deprotonation",
                    description=(
                        f"phenol O-H deprotonated at requested pH={ph:.2f} "
                        f"(approx pKa {phenol_pka:.1f}; pH > pKa)"
                    ),
                    smarts=phenol_smarts,
                    atom_indices=[int(v) for v in match],
                    charge_delta=-1,
                    pka_estimate=phenol_pka,
                    ph=ph,
                    decision="deprotonated_phenolate",
                )
            )
    elif ph < phenol_pka:
        pattern = Chem.MolFromSmarts(phenol_anion_smarts)
        if pattern is not None:
            for match in list(mol.GetSubstructMatches(pattern, uniquify=True)):
                oxygen_index = int(match[0])
                atom = mol.GetAtomWithIdx(oxygen_index)
                if atom.GetFormalCharge() >= 0:
                    continue
                mol = _set_atom_charge_and_hydrogens(
                    mol, oxygen_index, delta_charge=1, delta_h=1
                )
                rules.append(
                    _rule_entry(
                        rule_id="phenol_protonation",
                        description=(
                            f"phenolate protonated at requested pH={ph:.2f} "
                            f"(approx pKa {phenol_pka:.1f}; pH < pKa)"
                        ),
                        smarts=phenol_anion_smarts,
                        atom_indices=[int(v) for v in match],
                        charge_delta=1,
                        pka_estimate=phenol_pka,
                        ph=ph,
                        decision="neutral_phenol",
                    )
                )
    if ph > thiol_pka:
        pattern = Chem.MolFromSmarts(thiol_smarts)
        if pattern is not None:
            for match in list(mol.GetSubstructMatches(pattern, uniquify=True)):
                sulfur_index = int(match[0])
                atom = mol.GetAtomWithIdx(sulfur_index)
                if atom.GetFormalCharge() != 0:
                    continue
                mol = _set_atom_charge_and_hydrogens(
                    mol, sulfur_index, delta_charge=-1, delta_h=-1
                )
                rules.append(
                    _rule_entry(
                        rule_id="thiol_deprotonation",
                        description=(
                            f"thiol S-H deprotonated at requested pH={ph:.2f} "
                            f"(approx pKa {thiol_pka:.1f}; pH > pKa)"
                        ),
                        smarts=thiol_smarts,
                        atom_indices=[int(v) for v in match],
                        charge_delta=-1,
                        pka_estimate=thiol_pka,
                        ph=ph,
                        decision="deprotonated_thiolate",
                    )
                )
    elif ph < thiol_pka:
        pattern = Chem.MolFromSmarts(thiol_anion_smarts)
        if pattern is not None:
            for match in list(mol.GetSubstructMatches(pattern, uniquify=True)):
                sulfur_index = int(match[0])
                atom = mol.GetAtomWithIdx(sulfur_index)
                if atom.GetFormalCharge() >= 0:
                    continue
                mol = _set_atom_charge_and_hydrogens(
                    mol, sulfur_index, delta_charge=1, delta_h=1
                )
                rules.append(
                    _rule_entry(
                        rule_id="thiol_protonation",
                        description=(
                            f"thiolate protonated at requested pH={ph:.2f} "
                            f"(approx pKa {thiol_pka:.1f}; pH < pKa)"
                        ),
                        smarts=thiol_anion_smarts,
                        atom_indices=[int(v) for v in match],
                        charge_delta=1,
                        pka_estimate=thiol_pka,
                        ph=ph,
                        decision="neutral_thiol",
                    )
                )
    return mol


def _apply_ph74_heuristic_rules(
    mol: Any, ph: float = 7.4
) -> tuple[Any, list[dict[str, Any]], bool]:
    """Deterministic approximate-pKa majority-state rules at requested pH.

    The legacy policy id ``ph74_heuristic`` is retained for compatibility; it
    applies pH-aware approximate-pKa majority-state branching at the requested
    ``ph`` in [0, 14], not a fixed |ph-7.4| rule.
    """

    ph_value = float(ph)
    rules: list[dict[str, Any]] = []
    try:
        mol = _apply_carboxylic_acid_rules(mol, rules, ph_value)
        mol = _apply_tetrazole_rules(mol, rules, ph_value)
        mol = _apply_sulfonylurea_rules(mol, rules, ph_value)
        mol = _apply_sulfonamide_rules(mol, rules, ph_value)
        mol = _apply_phosphate_rules(mol, rules, ph_value)
        mol = _apply_amidine_guanidine_rules(mol, rules, ph_value)
        mol = _apply_aliphatic_amine_rules(mol, rules, ph_value)
        mol = _apply_aniline_rules(mol, rules, ph_value)
        mol = _record_aromatic_base_rules(mol, rules, ph_value)
        mol = _apply_phenol_thiol_rules(mol, rules, ph_value)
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


def _validate_max_stereoisomers(max_stereoisomers: Any) -> int:
    if (
        not isinstance(max_stereoisomers, int)
        or isinstance(max_stereoisomers, bool)
        or max_stereoisomers < 1
        or max_stereoisomers > MAX_ALLOWED_STEREOISOMERS
    ):
        raise ValueError(
            f"max_stereoisomers must be an integer in [1, {MAX_ALLOWED_STEREOISOMERS}]"
        )
    return int(max_stereoisomers)


def _validate_prep_arguments(
    smiles: Any,
    ph: Any,
    protonation_policy: Any,
    seed: Any,
    *,
    enumerate_stereoisomers: Any = False,
    max_stereoisomers: Any = DEFAULT_MAX_STEREOISOMERS,
) -> tuple[float, int, bool, int]:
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
    if not isinstance(enumerate_stereoisomers, bool):
        raise ValueError("enumerate_stereoisomers must be a bool")
    max_iso = _validate_max_stereoisomers(max_stereoisomers)
    return float(ph), int(seed), bool(enumerate_stereoisomers), max_iso


def _enumerate_unassigned_stereoisomers(
    mol: Any,
    *,
    max_stereoisomers: int,
) -> tuple[list[str], int, bool, int]:
    """Enumerate unassigned tetrahedral and E/Z stereoisomers with fail-closed cap.

    Returns ``(sorted_unique_isomeric_smiles, observed_count, exceeded, theoretical_count)``.
    Assigned stereocenters and E/Z bonds are strictly preserved.
    """

    from rdkit import Chem
    from rdkit.Chem.EnumerateStereoisomers import (
        EnumerateStereoisomers,
        GetStereoisomerCount,
        StereoEnumerationOptions,
    )

    # Re-parse canonical isomeric SMILES so stale stereochemistry flags cached
    # by TautomerEnumerator.Canonicalize() never mask unassigned chiral centers.
    clean_mol = Chem.MolFromSmiles(_canonical_smiles(mol), sanitize=True)
    target_mol = clean_mol if clean_mol is not None else mol

    options = StereoEnumerationOptions(
        tryEmbedding=False,
        unique=True,
        onlyUnassigned=True,
        maxIsomers=int(max_stereoisomers) + 1,
    )
    theoretical_count = int(GetStereoisomerCount(target_mol, options=options))
    # Fail closed immediately on combinatorial explosions (e.g., 2^25 centers)
    # without enumerating. Even maximally symmetric chains with >1024
    # theoretical combinations exceed max_stereoisomers (<=64).
    fast_fail_threshold = max(1024, int(max_stereoisomers) * 64)
    if theoretical_count > fast_fail_threshold:
        return [], theoretical_count, True, theoretical_count

    raw_isomers = list(EnumerateStereoisomers(target_mol, options=options))
    unique_smiles = sorted(
        {
            Chem.MolToSmiles(isomer_mol, isomericSmiles=True, canonical=True)
            for isomer_mol in raw_isomers
            if isomer_mol is not None and isomer_mol.GetNumAtoms() > 0
        }
    )
    observed_count = max(len(unique_smiles), len(raw_isomers))
    if observed_count > int(max_stereoisomers):
        return [], observed_count, True, theoretical_count
    if not unique_smiles:
        unique_smiles = [_canonical_smiles(mol)]
    return unique_smiles, len(unique_smiles), False, theoretical_count


def enumerate_smiles_stereoisomers(
    smiles: str,
    *,
    ph: float = 7.4,
    protonation_policy: str = "off",
    seed: int = 2026,
    max_stereoisomers: int = DEFAULT_MAX_STEREOISOMERS,
) -> dict[str, Any]:
    """Deterministically enumerate unassigned stereoisomers and prepare each one.

    Enumerates only unassigned tetrahedral chiral centers and unassigned E/Z
    double bonds (preserving all assigned stereochemistry), sorts isomers
    deterministically by canonical isomeric SMILES, fails closed with
    ``error_code="stereoisomer_limit_exceeded"`` if the enumerated count
    exceeds ``max_stereoisomers``, and runs every isomer through the exact same
    pH protonation + 3D ETKDGv3 embedding + MMFF94s minimization pipeline.
    """

    ph_float, seed_int, _, max_iso = _validate_prep_arguments(
        smiles,
        ph,
        protonation_policy,
        seed,
        enumerate_stereoisomers=True,
        max_stereoisomers=max_stereoisomers,
    )

    def _enum_failure(
        error_code: str,
        error: str,
        *,
        stereoisomer_count: int | None = None,
        theoretical_count: int | None = None,
        canonical_smiles: str | None = None,
    ) -> dict[str, Any]:
        record = _failure_record(
            input_smiles=smiles,
            error_code=error_code,
            error=error,
            protonation_policy=protonation_policy,
            ph=ph_float,
            seed=seed_int,
        )
        record["canonical_smiles"] = canonical_smiles
        record["enumerate_stereoisomers"] = True
        record["max_stereoisomers"] = max_iso
        record["stereoisomer_count"] = stereoisomer_count
        record["theoretical_stereoisomer_count"] = theoretical_count
        record["isomer_smiles"] = []
        record["isomers"] = []
        return record

    stripped = smiles.strip()
    if not stripped:
        return _enum_failure(
            "empty_smiles",
            "SMILES input is empty or whitespace-only",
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
        return _enum_failure("rdkit_parse_failed", parse_error)

    try:
        stripped_mol, salt_stripped, salt_removed, salt_error = (
            _strip_salt_fragment(mol)
        )
    except Exception as exc:
        return _enum_failure("salt_strip_failed", f"{type(exc).__name__}: {exc}")
    if stripped_mol is None:
        return _enum_failure(
            "salt_strip_failed",
            str(salt_error or "salt stripping failed"),
        )
    mol = stripped_mol
    try:
        mol, tautomer_normalized = _canonicalize_tautomer(mol)
    except Exception:
        tautomer_normalized = False
    parent_canonical_smiles = _canonical_smiles(mol)

    try:
        enum_smiles, observed_count, exceeded, theoretical_count = (
            _enumerate_unassigned_stereoisomers(
                mol,
                max_stereoisomers=max_iso,
            )
        )
    except Exception as exc:
        return _enum_failure(
            "stereoisomer_enumeration_failed",
            f"{type(exc).__name__}: {exc}",
            canonical_smiles=parent_canonical_smiles,
        )
    if exceeded:
        reported_count = (
            theoretical_count
            if theoretical_count > max_iso
            else observed_count
        )
        return _enum_failure(
            "stereoisomer_limit_exceeded",
            (
                f"enumerated stereoisomer count ({reported_count}) exceeds "
                f"max_stereoisomers ({max_iso}); specify stereochemistry or "
                "increase max_stereoisomers"
            ),
            stereoisomer_count=int(reported_count),
            theoretical_count=int(theoretical_count),
            canonical_smiles=parent_canonical_smiles,
        )

    prepared_by_smiles: dict[str, dict[str, Any]] = {}
    for iso_smiles in enum_smiles:
        prepared = prepare_ligand_from_smiles(
            iso_smiles,
            ph=ph_float,
            protonation_policy=protonation_policy,
            seed=seed_int,
            enumerate_stereoisomers=False,
        )
        if prepared.get("status") != "ok":
            return _enum_failure(
                str(prepared.get("error_code") or "smiles_prep_failed"),
                str(prepared.get("error") or "stereoisomer preparation failed"),
                stereoisomer_count=len(enum_smiles),
                theoretical_count=int(theoretical_count),
                canonical_smiles=parent_canonical_smiles,
            )
        if salt_stripped:
            prepared["salt_stripped"] = True
            prepared["salt_fragment_removed"] = salt_removed
        if tautomer_normalized:
            prepared["tautomer_normalized"] = True
        final_smiles = str(prepared.get("prepared_smiles") or iso_smiles)
        prepared_by_smiles.setdefault(final_smiles, prepared)

    sorted_smiles = sorted(prepared_by_smiles.keys())
    if len(sorted_smiles) > max_iso:
        return _enum_failure(
            "stereoisomer_limit_exceeded",
            (
                f"enumerated stereoisomer count ({len(sorted_smiles)}) exceeds "
                f"max_stereoisomers ({max_iso})"
            ),
            stereoisomer_count=len(sorted_smiles),
            theoretical_count=int(theoretical_count),
            canonical_smiles=parent_canonical_smiles,
        )

    isomers: list[dict[str, Any]] = []
    for isomer_index, final_smiles in enumerate(sorted_smiles):
        entry = dict(prepared_by_smiles[final_smiles])
        entry["isomer_index"] = int(isomer_index)
        entry["isomer_smiles"] = final_smiles
        entry["input_smiles"] = smiles
        isomers.append(entry)

    primary = dict(isomers[0])
    primary.update(
        {
            "input_smiles": smiles,
            "canonical_smiles": parent_canonical_smiles,
            "enumerate_stereoisomers": True,
            "max_stereoisomers": max_iso,
            "stereoisomer_count": len(isomers),
            "theoretical_stereoisomer_count": int(theoretical_count),
            "isomer_smiles": [iso["isomer_smiles"] for iso in isomers],
            "isomers": isomers,
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
            "pka_approximation_note": PKA_APPROXIMATION_NOTE,
        }
    )
    return primary


def prepare_ligand_from_smiles(
    smiles: str,
    *,
    ph: float = 7.4,
    protonation_policy: str = "off",
    seed: int = 2026,
    enumerate_stereoisomers: bool = False,
    max_stereoisomers: int = DEFAULT_MAX_STEREOISOMERS,
) -> dict[str, Any]:
    """Prepare a ligand from SMILES deterministically (zero-torch RDKit only)."""

    ph_float, seed_int, enum_enabled, max_iso = _validate_prep_arguments(
        smiles,
        ph,
        protonation_policy,
        seed,
        enumerate_stereoisomers=enumerate_stereoisomers,
        max_stereoisomers=max_stereoisomers,
    )
    if enum_enabled:
        return enumerate_smiles_stereoisomers(
            smiles,
            ph=ph_float,
            protonation_policy=protonation_policy,
            seed=seed_int,
            max_stereoisomers=max_iso,
        )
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
                _apply_ph74_heuristic_rules(mol, ph_float)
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
    "DEFAULT_MAX_STEREOISOMERS",
    "MAX_ALLOWED_STEREOISOMERS",
    "PH_MAX",
    "PH_MIN",
    "PKA_APPROXIMATION_NOTE",
    "PREPARATION_POLICIES",
    "SMILES_PREP_SCHEMA_ID",
    "SmilesPreparationError",
    "enumerate_smiles_stereoisomers",
    "prepare_ligand_from_smiles",
    "validate_smiles_prep_payload",
]
