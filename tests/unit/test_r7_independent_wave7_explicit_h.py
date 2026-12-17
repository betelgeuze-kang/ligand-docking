"""Independent Wave-7 QA: explicit-hydrogen input compatibility for 1gpk.

Synthetic fixture only (no real CASF files are read and no scorer is called).
The 37-atom ligand has composition C15H19N2O (18 heavy atoms + 19 H, net
formal charge +1), matching the frozen 1gpk candidate composition, and is
built from a synthetic SMILES rather than from a real CASF entry.
"""

from __future__ import annotations

import math

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem
from rdkit.Chem import rdMolDescriptors
from rdkit.Geometry import Point3D

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep

# Synthetic C15H19N2O+ cation: 18 heavy atoms, 19 hydrogens (37 total).
EXPLICIT_H_SMILES = "CC1=CC=CCC1C(=O)NCC2=CC=C(C)[NH+]=C2"
EXPECTED_ELEMENT_COUNTS = (("C", 15), ("H", 19), ("N", 2), ("O", 1))
HEAVY_ATOM_COUNT = 18
HYDROGEN_COUNT = 19
TOTAL_ATOM_COUNT = 37
NET_CHARGE = 1


def _explicit_h_mol(seed: int = 0xC0FFEE) -> Chem.Mol:
    """Return an embedded, sanitized 37-atom ligand with explicit H."""

    mol = Chem.AddHs(Chem.MolFromSmiles(EXPLICIT_H_SMILES))
    assert AllChem.EmbedMolecule(mol, randomSeed=seed) == 0
    Chem.SanitizeMol(mol)
    assert mol.GetNumAtoms() == TOTAL_ATOM_COUNT
    assert (
        sum(1 for atom in mol.GetAtoms() if atom.GetAtomicNum() == 1) == HYDROGEN_COUNT
    )
    assert rdMolDescriptors.CalcMolFormula(mol) == "C15H19N2O+"
    return mol


def _heavy_order(mol: Chem.Mol) -> tuple[str, ...]:
    return tuple(atom.GetSymbol() for atom in mol.GetAtoms() if atom.GetAtomicNum() > 1)


def _candidate_record(
    mol: Chem.Mol | None = None,
    *,
    candidate_id: str = "1gpk_159",
) -> prep.CASFCandidateRecord:
    """Build a synthetic 37-atom candidate record; no proposal SHA is passed."""

    if mol is None:
        mol = _explicit_h_mol()
    return prep.CASFCandidateRecord(
        candidate_id=candidate_id,
        target_id="1gpk",
        molecule=mol,
        rev7_mapping_sha256=prep.APPROVED_REV7_MAPPING_SHAS[candidate_id],
        casf_file_sha256=prep.FROZEN_CASF_FILE_SHA256[candidate_id],
        expected_heavy_atom_count=HEAVY_ATOM_COUNT,
        expected_hydrogen_atom_count=HYDROGEN_COUNT,
        expected_total_atom_count=TOTAL_ATOM_COUNT,
        expected_heavy_atom_order=_heavy_order(mol),
        expected_element_counts=EXPECTED_ELEMENT_COUNTS,
        expected_net_charge=NET_CHARGE,
    )


def _heavy_only_mol() -> Chem.Mol:
    """Remove explicit H while keeping RDKit's implicit protonation state (18 atoms)."""

    mol = Chem.RemoveHs(_explicit_h_mol())
    Chem.SanitizeMol(mol)
    assert mol.GetNumAtoms() == HEAVY_ATOM_COUNT
    assert sum(1 for atom in mol.GetAtoms() if atom.GetAtomicNum() == 1) == 0
    assert Chem.GetFormalCharge(mol) == NET_CHARGE
    return mol


def _methyl_hydrogens(mol: Chem.Mol, carbon_idx: int) -> list[int]:
    carbon = mol.GetAtomWithIdx(carbon_idx)
    return sorted(
        neighbor.GetIdx()
        for neighbor in carbon.GetNeighbors()
        if neighbor.GetAtomicNum() == 1
    )


def _stretch_bond_to(
    mol: Chem.Mol, *, parent_idx: int, hydrogen_idx: int, length: float
) -> None:
    conformer = mol.GetConformer(0)
    parent = conformer.GetAtomPosition(parent_idx)
    hydrogen = conformer.GetAtomPosition(hydrogen_idx)
    vector = (hydrogen.x - parent.x, hydrogen.y - parent.y, hydrogen.z - parent.z)
    norm = math.sqrt(sum(component * component for component in vector))
    assert norm > 1e-6
    scale = length / norm
    conformer.SetAtomPosition(
        hydrogen_idx,
        Point3D(
            parent.x + vector[0] * scale,
            parent.y + vector[1] * scale,
            parent.z + vector[2] * scale,
        ),
    )


# ---------------------------------------------------------------------------
# Default-preserve policy on the real-shaped 37-atom input
# ---------------------------------------------------------------------------


def test_default_policy_is_preserve_explicit_h() -> None:
    assert prep.PRESERVE_EXPLICIT_H == "r7-sf1a-preserve-explicit-h/1.0.0"
    assert prep.REBUILD_H_FROM_HEAVY == "r7-sf1a-rebuild-h-from-heavy/1.0.0"
    assert prep.DEFAULT_PREPARATION_POLICY == prep.PRESERVE_EXPLICIT_H
    assert prep.SUPPORTED_PREPARATION_POLICIES == (
        prep.PRESERVE_EXPLICIT_H,
        prep.REBUILD_H_FROM_HEAVY,
    )


def test_default_policy_accepts_hydrogenated_37_atom_input_without_double_addition() -> (
    None
):
    source = _explicit_h_mol()
    record = _candidate_record(source)

    prepared = prep.prepare_ligand(record)

    assert prepared.preparation_policy == prep.PRESERVE_EXPLICIT_H
    assert prepared.explicit_hydrogens_preserved is True
    assert prepared.atom_count == TOTAL_ATOM_COUNT
    assert prepared.heavy_atom_count == HEAVY_ATOM_COUNT
    assert prepared.hydrogen_count == HYDROGEN_COUNT
    assert prepared.source_atom_count == TOTAL_ATOM_COUNT
    assert prepared.source_hydrogen_count == HYDROGEN_COUNT
    assert prepared.expected_element_counts == EXPECTED_ELEMENT_COUNTS
    assert prepared.coordinate_order_preserved is True
    assert prepared.molecule.GetNumAtoms() == TOTAL_ATOM_COUNT
    assert (
        sum(1 for atom in prepared.molecule.GetAtoms() if atom.GetAtomicNum() == 1)
        == HYDROGEN_COUNT
    )
    # No double H addition: the element order is identical to the 37-atom input.
    assert tuple(atom.GetSymbol() for atom in prepared.molecule.GetAtoms()) == tuple(
        atom.GetSymbol() for atom in source.GetAtoms()
    )
    assert prepared.atom_order == tuple(atom.GetSymbol() for atom in source.GetAtoms())
    assert prepared.heavy_atom_order == _heavy_order(source)
    assert tuple(
        atom.GetFormalCharge() for atom in prepared.molecule.GetAtoms()
    ) == tuple(atom.GetFormalCharge() for atom in source.GetAtoms())
    # Every coordinate (heavy and hydrogen) is preserved exactly.
    source_conf = source.GetConformer(0)
    prepared_conf = prepared.molecule.GetConformer(0)
    for index in range(TOTAL_ATOM_COUNT):
        expected = source_conf.GetAtomPosition(index)
        observed = prepared_conf.GetAtomPosition(index)
        assert observed.x == pytest.approx(expected.x, abs=1e-9)
        assert observed.y == pytest.approx(expected.y, abs=1e-9)
        assert observed.z == pytest.approx(expected.z, abs=1e-9)
    assert prepared.source_coordinate_sha256 == prepared.prepared_coordinate_sha256
    assert (
        prepared.heavy_coordinates_sha256_before
        == prepared.heavy_coordinates_sha256_after
    )
    prep.verify_prepared_ligand(prepared)


def test_rev7_proposal_sha_is_optional_and_not_backfilled() -> None:
    record = _candidate_record()
    assert record.rev7_proposal_sha256 is None
    assert "rev7_proposal_sha256" not in record.__dataclass_fields__ or (
        record.__dataclass_fields__["rev7_proposal_sha256"].default is None
    )
    assert record.to_dict()["rev7_proposal_sha256"] is None

    prepared = prep.prepare_ligand(record)

    assert prepared.rev7_proposal_sha256 is None
    assert prepared.to_dict()["rev7_proposal_sha256"] is None
    # No field anywhere in the prepared record carries a fabricated proposal digest.
    for field_name, field in prepared.__dataclass_fields__.items():
        value = getattr(prepared, field_name)
        if isinstance(value, str):
            assert value != "0" * 64
        if field_name == "rev7_proposal_sha256":
            assert value is None


def test_legacy_explicit_proposal_sha_is_preserved_when_supplied() -> None:
    # A synthetic proposal digest may still be supplied for comparison, but the
    # default contract neither requires nor creates one.
    import dataclasses

    record = dataclasses.replace(_candidate_record(), rev7_proposal_sha256="a" * 64)
    assert record.rev7_proposal_sha256 == "a" * 64
    prepared = prep.prepare_ligand(record)
    assert prepared.rev7_proposal_sha256 == "a" * 64
    assert prepared.atom_count == TOTAL_ATOM_COUNT


def test_hydrogen_parent_map_maps_every_h_to_its_bonded_heavy_atom() -> None:
    prepared = prep.prepare_ligand(_candidate_record())
    mapping = dict(prepared.hydrogen_parent_map)

    assert len(prepared.hydrogen_parent_map) == HYDROGEN_COUNT
    assert len(mapping) == HYDROGEN_COUNT
    hydrogen_indices = {
        atom.GetIdx()
        for atom in prepared.molecule.GetAtoms()
        if atom.GetAtomicNum() == 1
    }
    heavy_indices = {
        atom.GetIdx()
        for atom in prepared.molecule.GetAtoms()
        if atom.GetAtomicNum() > 1
    }
    assert set(mapping) == hydrogen_indices
    for hydrogen_idx, parent_idx in mapping.items():
        assert parent_idx in heavy_indices
        assert prepared.molecule.GetAtomWithIdx(parent_idx).GetAtomicNum() > 1
        bond = prepared.molecule.GetBondBetweenAtoms(hydrogen_idx, parent_idx)
        assert bond is not None
        assert bond.GetBeginAtomIdx() in (hydrogen_idx, parent_idx)
        assert bond.GetEndAtomIdx() in (hydrogen_idx, parent_idx)
    # Every hydrogen is paired with exactly its single bonded heavy neighbor.
    for hydrogen_idx in hydrogen_indices:
        neighbors = [
            neighbor.GetIdx()
            for neighbor in prepared.molecule.GetAtomWithIdx(
                hydrogen_idx
            ).GetNeighbors()
            if neighbor.GetAtomicNum() > 1
        ]
        assert neighbors == [mapping[hydrogen_idx]]
    # The map covers all 19 H: the amide N-H and the cationic pyridinium N-H.
    n_h = [
        (hydrogen, parent)
        for hydrogen, parent in mapping.items()
        if prepared.molecule.GetAtomWithIdx(parent).GetAtomicNum() == 7
    ]
    assert len(n_h) == 2
    assert any(
        prepared.molecule.GetAtomWithIdx(parent).GetFormalCharge() == 1
        for _, parent in n_h
    )


def test_clean_37_atom_ligand_has_valid_hydrogen_geometry() -> None:
    report = prep.validate_prepared_hydrogen_geometry(_explicit_h_mol())
    assert report.accepted is True
    assert report.hydrogen_count == HYDROGEN_COUNT
    assert report.to_dict()["bond_length_violations"] == []
    assert report.to_dict()["contact_violations"] == []


# ---------------------------------------------------------------------------
# 6YQW methyl-H defect regressions on the explicit-H path
# ---------------------------------------------------------------------------


def test_6yqw_methyl_h_bond_geometry_regression_on_preserve_policy() -> None:
    clean = Chem.AddHs(Chem.MolFromSmiles("CC"))
    assert AllChem.EmbedMolecule(clean, randomSeed=17) >= 0
    prep.validate_prepared_hydrogen_geometry(clean)  # clean methyl H accepted

    methyl_h = _methyl_hydrogens(clean, 0)
    assert len(methyl_h) == 3
    _stretch_bond_to(clean, parent_idx=0, hydrogen_idx=methyl_h[0], length=0.55)
    with pytest.raises(prep.PreparationError) as info:
        prep.validate_prepared_hydrogen_geometry(clean)
    assert info.value.code == prep.HYDROGEN_GEOMETRY_INVALID
    assert info.value.code == "HYDROGEN_GEOMETRY_INVALID"

    # The same defect in a real-shaped 37-atom explicit-H candidate is rejected
    # by prepare_ligand under PRESERVE_EXPLICIT_H (no silent regeneration).
    stiff = _explicit_h_mol()
    methyl_carbon = None
    for atom in stiff.GetAtoms():
        if atom.GetAtomicNum() != 6:
            continue
        attached = _methyl_hydrogens(stiff, atom.GetIdx())
        if len(attached) == 3:
            methyl_carbon = atom.GetIdx()
            broken_hydrogen = attached[0]
            break
    assert methyl_carbon is not None
    _stretch_bond_to(
        stiff, parent_idx=methyl_carbon, hydrogen_idx=broken_hydrogen, length=1.80
    )
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(_candidate_record(stiff))
    assert info.value.code == prep.HYDROGEN_GEOMETRY_INVALID


def test_6yqw_methyl_h_hydrogen_clash_regression() -> None:
    ethane = Chem.AddHs(Chem.MolFromSmiles("CC"))
    assert AllChem.EmbedMolecule(ethane, randomSeed=5) >= 0
    first_h = _methyl_hydrogens(ethane, 0)[0]
    second_h = _methyl_hydrogens(ethane, 1)[0]
    conformer = ethane.GetConformer(0)
    conformer.SetAtomPosition(0, Point3D(-1.5, 0.0, 0.0))
    conformer.SetAtomPosition(1, Point3D(1.5, 0.0, 0.0))
    conformer.SetAtomPosition(first_h, Point3D(-0.41, 0.0, 0.0))
    conformer.SetAtomPosition(second_h, Point3D(0.41, 0.0, 0.0))

    with pytest.raises(prep.PreparationError) as info:
        prep.validate_prepared_hydrogen_geometry(ethane)
    assert info.value.code == prep.HYDROGEN_GEOMETRY_INVALID
    assert info.value.code == "HYDROGEN_GEOMETRY_INVALID"


def test_preserve_policy_rejects_heavy_only_input_without_silent_addhs() -> None:
    record = _candidate_record(_heavy_only_mol())
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record)
    assert info.value.code == prep.EXPLICIT_HYDROGEN_MISSING
    assert info.value.code == "EXPLICIT_HYDROGEN_MISSING"


# ---------------------------------------------------------------------------
# REBUILD_H_FROM_HEAVY is explicit opt-in only
# ---------------------------------------------------------------------------


def test_rebuild_h_from_heavy_is_explicit_policy_and_preserves_heavy_geometry() -> None:
    heavy = _heavy_only_mol()
    record = _candidate_record(heavy)
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record)
    assert info.value.code == prep.EXPLICIT_HYDROGEN_MISSING

    prepared = prep.prepare_ligand(record, policy=prep.REBUILD_H_FROM_HEAVY)

    assert prepared.preparation_policy == prep.REBUILD_H_FROM_HEAVY
    assert prepared.explicit_hydrogens_preserved is False
    assert prepared.atom_count == TOTAL_ATOM_COUNT
    assert prepared.heavy_atom_count == HEAVY_ATOM_COUNT
    assert prepared.hydrogen_count == HYDROGEN_COUNT
    assert prepared.molecule.GetNumAtoms() == TOTAL_ATOM_COUNT
    assert (
        sum(1 for atom in prepared.molecule.GetAtoms() if atom.GetAtomicNum() == 1)
        == HYDROGEN_COUNT
    )
    assert rdMolDescriptors.CalcMolFormula(prepared.molecule) == "C15H19N2O+"
    assert prepared.heavy_atom_order == _heavy_order(heavy)
    assert (
        prepared.heavy_coordinates_sha256_before
        == prepared.heavy_coordinates_sha256_after
    )
    heavy_conf = heavy.GetConformer(0)
    prepared_conf = prepared.molecule.GetConformer(0)
    for index in range(HEAVY_ATOM_COUNT):
        expected = heavy_conf.GetAtomPosition(index)
        observed = prepared_conf.GetAtomPosition(index)
        assert observed.x == pytest.approx(expected.x, abs=1e-9)
        assert observed.y == pytest.approx(expected.y, abs=1e-9)
        assert observed.z == pytest.approx(expected.z, abs=1e-9)
    prep.verify_heavy_atom_invariance(heavy, prepared)
    prep.verify_prepared_ligand(prepared)
    mapping = dict(prepared.hydrogen_parent_map)
    assert set(mapping) == {
        atom.GetIdx()
        for atom in prepared.molecule.GetAtoms()
        if atom.GetAtomicNum() == 1
    }


def test_rebuild_policy_on_explicit_h_input_is_explicit_and_does_not_double_add() -> (
    None
):
    record = _candidate_record()
    prepared = prep.prepare_ligand(record, policy=prep.REBUILD_H_FROM_HEAVY)
    assert prepared.preparation_policy == prep.REBUILD_H_FROM_HEAVY
    assert prepared.explicit_hydrogens_preserved is False
    assert prepared.atom_count == TOTAL_ATOM_COUNT
    assert prepared.hydrogen_count == HYDROGEN_COUNT
    assert prepared.molecule.GetNumAtoms() == TOTAL_ATOM_COUNT
    prep.verify_prepared_ligand(prepared)


def test_invalid_policy_is_rejected() -> None:
    record = _candidate_record()
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record, policy="r7-sf1a-not-a-policy")
    assert info.value.code == prep.PREPARATION_POLICY_INVALID
    assert info.value.code == "PREPARATION_POLICY_INVALID"
