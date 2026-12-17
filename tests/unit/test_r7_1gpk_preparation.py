"""Synthetic unit tests for the R7-SF-1A 1gpk input-preparation contract.

No real CASF/PDB/SDF input is loaded, no molecule preparation is run outside the
in-memory synthetic fixtures, no native extension is imported, and no scorer is
called.  All 1gpk candidate molecules are small synthetic chains built from
SMILES with 18 heavy atoms so the REV7 heavy-atom count pin is exercised.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem
from rdkit.Geometry import Point3D

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking.hydrogen_geometry import (
    validate_hydrogen_geometry,
)

# Synthetic 37-atom 1gpk-like ligand: 18 heavy + 19 explicit H, C15H19N2O+.
# This matches the real frozen CASF candidate composition without loading it.
SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
EXPECTED_COUNTS = (("C", 15), ("H", 19), ("N", 2), ("O", 1))


def _embed_ligand(seed: int) -> Any:
    """Embed a 37-atom explicit-H 1gpk-like synthetic ligand."""
    mol = Chem.AddHs(Chem.MolFromSmiles(SYNTHETIC_LIGAND_SMILES))
    assert AllChem.EmbedMolecule(mol, randomSeed=seed) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _embed_heavy(smiles: str, seed: int) -> Any:
    """Embed a small heavy-only synthetic receptor molecule."""
    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=seed) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _element_counts(molecule: Any) -> tuple[tuple[str, int], ...]:
    counts: dict[str, int] = {}
    for atom in molecule.GetAtoms():
        symbol = atom.GetSymbol()
        counts[symbol] = counts.get(symbol, 0) + 1
    return tuple(sorted(counts.items()))


def _element_order(molecule: Any) -> tuple[str, ...]:
    return tuple(atom.GetSymbol() for atom in molecule.GetAtoms())


def _heavy_order(molecule: Any) -> tuple[str, ...]:
    return tuple(
        atom.GetSymbol() for atom in molecule.GetAtoms() if atom.GetAtomicNum() > 1
    )


def _synthetic_sha(tag: str) -> str:
    return hashlib.sha256(f"synthetic:{tag}".encode()).hexdigest()


def _record(
    candidate_id: str,
    molecule: Any,
    *,
    mapping_sha: str | None = None,
    proposal_sha: str | None = None,
    casf_sha: str | None = None,
    heavy_count: int | None = None,
    hydrogen_count: int | None = None,
    total_count: int | None = None,
    order: tuple[str, ...] | None = None,
    counts: tuple[tuple[str, int], ...] | None = None,
    net_charge: int | None = None,
) -> prep.CASFCandidateRecord:
    hydrogens = sum(1 for atom in molecule.GetAtoms() if atom.GetAtomicNum() == 1)
    heavies = molecule.GetNumAtoms() - hydrogens
    charge = (
        net_charge
        if net_charge is not None
        else sum(atom.GetFormalCharge() for atom in molecule.GetAtoms())
    )
    return prep.CASFCandidateRecord(
        candidate_id=candidate_id,
        target_id="1gpk",
        molecule=molecule,
        rev7_mapping_sha256=(
            mapping_sha
            if mapping_sha is not None
            else prep.APPROVED_REV7_MAPPING_SHAS.get(
                candidate_id, _synthetic_sha(f"mapping:{candidate_id}")
            )
        ),
        casf_file_sha256=(
            casf_sha
            if casf_sha is not None
            else prep.FROZEN_CASF_FILE_SHA256.get(
                candidate_id, _synthetic_sha(f"casf:{candidate_id}")
            )
        ),
        rev7_proposal_sha256=proposal_sha,
        expected_heavy_atom_count=heavy_count if heavy_count is not None else heavies,
        expected_hydrogen_atom_count=(
            hydrogen_count if hydrogen_count is not None else hydrogens
        ),
        expected_total_atom_count=(
            total_count if total_count is not None else molecule.GetNumAtoms()
        ),
        expected_heavy_atom_order=(
            order if order is not None else _heavy_order(molecule)
        ),
        expected_element_counts=(
            counts if counts is not None else _element_counts(molecule)
        ),
        expected_net_charge=charge,
    )


@pytest.fixture(scope="module")
def records() -> tuple[prep.CASFCandidateRecord, ...]:
    return tuple(
        _record(candidate_id, _embed_ligand(100 + index))
        for index, candidate_id in enumerate(prep.APPROVED_CANDIDATE_IDS)
    )


@pytest.fixture(scope="module")
def prepared(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> tuple[prep.PreparedLigandRecord, ...]:
    return tuple(prep.prepare_ligand(record) for record in records)


@pytest.fixture(scope="module")
def receptor_input() -> prep.ReceptorInput:
    molecule = _embed_heavy("CCO", 11)
    return prep.ReceptorInput(
        target_id="1gpk", molecule=molecule, pocket_atom_indices=(0, 1)
    )


@pytest.fixture(scope="module")
def receptor(receptor_input: prep.ReceptorInput) -> prep.ReceptorRecord:
    return prep.prepare_common_receptor(receptor_input)


@pytest.fixture(scope="module")
def common_target(receptor: prep.ReceptorRecord) -> prep.CommonTargetRecord:
    return prep.build_common_target(receptor, prep.default_1gpk_reference())


@pytest.fixture(scope="module")
def pinned_set() -> prep.ApprovedCandidateSet:
    return prep.default_approved_candidate_set()


@pytest.fixture(scope="module")
def bound(
    prepared: tuple[prep.PreparedLigandRecord, ...],
    common_target: prep.CommonTargetRecord,
    pinned_set: prep.ApprovedCandidateSet,
) -> prep.BoundPreparationSet:
    return prep.bind_candidates(
        prepared, common_target=common_target, candidate_set=pinned_set
    )


def _methyl_hydrogens(molecule: Any, carbon_index: int) -> list[int]:
    atom = molecule.GetAtomWithIdx(carbon_index)
    return [
        neighbour.GetIdx()
        for neighbour in atom.GetNeighbors()
        if neighbour.GetAtomicNum() == 1
    ]


def _methyl_carbon(molecule: Any) -> int:
    for atom in molecule.GetAtoms():
        if (
            atom.GetAtomicNum() == 6
            and len(_methyl_hydrogens(molecule, atom.GetIdx())) == 3
        ):
            return atom.GetIdx()
    raise AssertionError("no methyl carbon found")


def test_prepare_four_synthetic_candidates_happy_path(
    records: tuple[prep.CASFCandidateRecord, ...],
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    assert tuple(item.candidate_id for item in prepared) == prep.APPROVED_CANDIDATE_IDS
    for record, item in zip(records, prepared):
        assert item.contract == prep.PREPARATION_CONTRACT
        assert item.target_id == "1gpk"
        assert item.heavy_atom_count == 18
        assert item.heavy_atom_count == record.expected_heavy_atom_count
        assert item.hydrogen_count > 0
        assert item.atom_count == item.heavy_atom_count + item.hydrogen_count
        assert item.molecule.GetNumAtoms() == item.atom_count
        assert item.atom_order[: item.heavy_atom_count] == item.heavy_atom_order
        assert item.heavy_atom_order == record.expected_heavy_atom_order
        assert item.atom_count == 37
        assert item.heavy_atom_count == 18
        assert item.hydrogen_count == 19
        assert item.preparation_policy == prep.PRESERVE_EXPLICIT_H
        assert item.explicit_hydrogens_preserved is True
        assert item.coordinate_order_preserved is True
        assert item.source_atom_count == 37
        assert item.source_hydrogen_count == 19
        assert item.atom_order == _element_order(record.molecule)
        assert item.source_coordinate_sha256 == item.prepared_coordinate_sha256
        assert item.total_formal_charge == 1
        assert item.expected_net_charge == 1
        assert sum(item.formal_charges) == item.total_formal_charge
        assert item.coordinate_tolerance_angstrom == 0.0
        assert (
            item.heavy_coordinates_sha256_before == item.heavy_coordinates_sha256_after
        )
        assert item.charge_model == prep.CHARGE_MODEL
        assert item.atom_typing_contract == prep.ATOM_TYPING_CONTRACT
        assert item.hydrogen_policy == prep.PRESERVE_EXPLICIT_H
        assert item.protonation_policy == prep.PROTONATION_POLICY
        assert item.rev7_mapping_sha256 == record.rev7_mapping_sha256
        assert item.rev7_proposal_sha256 == record.rev7_proposal_sha256
        prep.verify_prepared_ligand(item)


def test_preparation_is_deterministic(
    records: tuple[prep.CASFCandidateRecord, ...],
    prepared: tuple[prep.PreparedLigandRecord, ...],
    bound: prep.BoundPreparationSet,
    pinned_set: prep.ApprovedCandidateSet,
    common_target: prep.CommonTargetRecord,
) -> None:
    repeated = tuple(prep.prepare_ligand(record) for record in records)
    assert [item.to_json() for item in repeated] == [
        item.to_json() for item in prepared
    ]
    assert [item.topology_sha256 for item in repeated] == [
        item.topology_sha256 for item in prepared
    ]
    second = prep.bind_candidates(
        repeated, common_target=common_target, candidate_set=pinned_set
    )
    assert second.digest_sha256 == bound.digest_sha256
    assert second.to_json() == bound.to_json()


def test_heavy_atom_coordinates_are_bit_identical(
    records: tuple[prep.CASFCandidateRecord, ...],
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    for record, item in zip(records, prepared):
        assert prep.verify_heavy_atom_invariance(record.molecule, item) is True
        source_conf = record.molecule.GetConformer(0)
        prepared_conf = item.molecule.GetConformer(0)
        for index in range(item.heavy_atom_count):
            source = source_conf.GetAtomPosition(index)
            target = prepared_conf.GetAtomPosition(index)
            assert (source.x, source.y, source.z) == (target.x, target.y, target.z)

    moved = Chem.Mol(records[0].molecule)
    point = moved.GetConformer(0).GetAtomPosition(0)
    moved.GetConformer(0).SetAtomPosition(0, Point3D(point.x + 1e-9, point.y, point.z))
    with pytest.raises(prep.PreparationError) as info:
        prep.verify_heavy_atom_invariance(moved, prepared[0])
    assert info.value.code == prep.HEAVY_ATOM_COORDINATE_CHANGED


def test_preserve_explicit_h_accepts_37_atom_input_without_regeneration(
    records: tuple[prep.CASFCandidateRecord, ...],
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    """Default SF-1A policy keeps all 37 atom coordinates and atom order."""

    record = records[0]
    item = prepared[0]
    assert prep.DEFAULT_PREPARATION_POLICY == prep.PRESERVE_EXPLICIT_H
    assert Chem.MolToSmiles(record.molecule) == Chem.MolToSmiles(item.molecule)
    # No hydrogen was regenerated: every source atom (index and symbol) is
    # identical at the same index with the exact same coordinate bytes.
    assert item.atom_order == _element_order(record.molecule)
    assert item.atom_order == _element_order(item.molecule)
    source_conf = record.molecule.GetConformer(0)
    prepared_conf = item.molecule.GetConformer(0)
    for index in range(37):
        source = source_conf.GetAtomPosition(index)
        target = prepared_conf.GetAtomPosition(index)
        assert (source.x, source.y, source.z) == (target.x, target.y, target.z)
    assert item.hydrogen_parent_map == prep._hydrogen_parent_map(
        record.molecule, candidate_id=record.candidate_id
    )
    assert len(item.hydrogen_parent_map) == 19
    for atom_index, parent_index in item.hydrogen_parent_map:
        assert atom_index >= item.heavy_atom_count
        assert parent_index in item.heavy_atom_indices
        neighbor = item.molecule.GetAtomWithIdx(atom_index).GetNeighbors()[0]
        assert neighbor.GetIdx() == parent_index
    prep.verify_source_preservation(record.molecule, item)
    prep.verify_prepared_ligand(item)


def test_heavy_only_input_under_preserve_policy_is_rejected(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> None:
    heavy_only = Chem.RemoveHs(records[0].molecule)
    record = dataclasses.replace(records[0], molecule=heavy_only)
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record)
    assert info.value.code == prep.EXPLICIT_HYDROGEN_MISSING


def test_rebuild_h_from_heavy_is_explicit_opt_in_only(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> None:
    heavy_only = Chem.RemoveHs(records[0].molecule)
    heavy_order = _heavy_order(heavy_only)
    assert heavy_only.GetNumAtoms() == 18
    heavy_record = dataclasses.replace(
        records[0],
        molecule=heavy_only,
        expected_heavy_atom_order=heavy_order,
    )
    # The default policy rejects a heavy-only input; only explicit opt-in runs.
    with pytest.raises(prep.PreparationError) as default_info:
        prep.prepare_ligand(heavy_record)
    assert default_info.value.code == prep.EXPLICIT_HYDROGEN_MISSING

    rebuilt = prep.prepare_ligand(heavy_record, policy=prep.REBUILD_H_FROM_HEAVY)
    assert rebuilt.preparation_policy == prep.REBUILD_H_FROM_HEAVY
    assert rebuilt.atom_count == 37
    assert rebuilt.heavy_atom_count == 18
    assert rebuilt.hydrogen_count == 19
    assert rebuilt.explicit_hydrogens_preserved is False
    assert rebuilt.coordinate_order_preserved is False
    assert rebuilt.source_atom_count == 18
    assert rebuilt.source_hydrogen_count == 0
    assert _element_counts(rebuilt.molecule) == EXPECTED_COUNTS
    assert rebuilt.atom_order[:18] == tuple(_element_order(heavy_only))
    assert len(rebuilt.hydrogen_parent_map) == 19
    for atom in rebuilt.molecule.GetAtoms():
        assert atom.GetNumImplicitHs() == 0
    # Heavy atoms keep their exact coordinates; hydrogens are rebuilt once.
    source_conf = heavy_only.GetConformer(0)
    prepared_conf = rebuilt.molecule.GetConformer(0)
    for index in range(18):
        source = source_conf.GetAtomPosition(index)
        target = prepared_conf.GetAtomPosition(index)
        assert (source.x, source.y, source.z) == (target.x, target.y, target.z)
    assert sum(atom.GetAtomicNum() == 1 for atom in rebuilt.molecule.GetAtoms()) == 19
    prep.validate_prepared_hydrogen_geometry(rebuilt.molecule)
    prep.verify_prepared_ligand(rebuilt)


def test_rebuild_h_from_explicit_h_strips_and_never_double_adds(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> None:
    original = records[0]
    rebuilt = prep.prepare_ligand(original, policy=prep.REBUILD_H_FROM_HEAVY)
    assert rebuilt.atom_count == 37
    assert rebuilt.hydrogen_count == 19
    assert rebuilt.source_hydrogen_count == 19
    assert rebuilt.explicit_hydrogens_preserved is False
    assert rebuilt.coordinate_order_preserved is False
    assert rebuilt.total_formal_charge == 1
    assert _element_counts(rebuilt.molecule) == EXPECTED_COUNTS
    assert sum(atom.GetAtomicNum() == 1 for atom in rebuilt.molecule.GetAtoms()) == 19
    assert all(atom.GetNumImplicitHs() == 0 for atom in rebuilt.molecule.GetAtoms())
    # Heavy-atom coordinates stay bit-identical to the source.
    source_conf = original.molecule.GetConformer(0)
    prepared_conf = rebuilt.molecule.GetConformer(0)
    for index in range(18):
        source = source_conf.GetAtomPosition(index)
        target = prepared_conf.GetAtomPosition(index)
        assert (source.x, source.y, source.z) == (target.x, target.y, target.z)
    prep.verify_prepared_ligand(rebuilt)


def test_missing_conformer_is_rejected(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> None:
    without_conformer = Chem.Mol(records[0].molecule)
    without_conformer.RemoveAllConformers()
    record = dataclasses.replace(records[0], molecule=without_conformer)
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record)
    assert info.value.code == prep.MISSING_CONFORMER


def test_sanitization_failure_is_rejected() -> None:
    invalid = Chem.MolFromSmiles("C(C)(C)(C)(C)C", sanitize=False)
    assert invalid is not None
    conformer = Chem.Conformer(invalid.GetNumAtoms())
    for index in range(invalid.GetNumAtoms()):
        conformer.SetAtomPosition(index, Point3D(float(index), 0.0, 0.0))
    invalid.AddConformer(conformer)
    record = _record("1gpk_999", invalid)
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record, policy=prep.REBUILD_H_FROM_HEAVY)
    assert info.value.code == prep.SANITIZATION_FAILED


def test_non_finite_coordinate_is_rejected(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> None:
    broken = Chem.Mol(records[0].molecule)
    position = broken.GetConformer(0).GetAtomPosition(0)
    broken.GetConformer(0).SetAtomPosition(
        0, Point3D(float("nan"), position.y, position.z)
    )
    record = dataclasses.replace(records[0], molecule=broken)
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record)
    assert info.value.code == prep.NONFINITE_COORDINATE

    infinite = Chem.Mol(records[0].molecule)
    position = infinite.GetConformer(0).GetAtomPosition(0)
    infinite.GetConformer(0).SetAtomPosition(
        0, Point3D(position.x, float("inf"), position.z)
    )
    record = dataclasses.replace(records[0], molecule=infinite)
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record)
    assert info.value.code == prep.NONFINITE_COORDINATE


def test_atom_count_mismatch_is_rejected(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> None:
    # A heavy count that disagrees with the molecule is rejected during
    # preparation (unapproved id bypasses the frozen 37/18/19 pin so the
    # preparation-layer check itself is exercised).
    record = _record(
        "1gpk_999",
        records[0].molecule,
        heavy_count=17,
        hydrogen_count=20,
        total_count=37,
    )
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record)
    assert info.value.code == prep.ATOM_COUNT_MISMATCH
    # Approved pins cannot even declare a non-frozen atom count.
    with pytest.raises(prep.PreparationError) as pin_info:
        dataclasses.replace(records[0], expected_heavy_atom_count=17)
    assert pin_info.value.code == prep.ATOM_COUNT_MISMATCH


def test_atom_order_mismatch_is_rejected(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> None:
    record = records[2]
    order = record.expected_heavy_atom_order
    swapped = None
    for index in range(len(order) - 1):
        if order[index] != order[index + 1]:
            swapped = (
                order[:index] + (order[index + 1], order[index]) + order[index + 2 :]
            )
            break
    assert swapped is not None
    assert swapped != order
    tampered = dataclasses.replace(record, expected_heavy_atom_order=swapped)
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(tampered)
    assert info.value.code == prep.ATOM_ORDER_MISMATCH


def test_element_composition_mismatch_is_rejected(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> None:
    record = _record(
        "1gpk_999",
        records[0].molecule,
        counts=(("C", 14), ("H", 20), ("N", 2), ("O", 1)),
    )
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record)
    assert info.value.code == prep.ELEMENT_COMPOSITION_MISMATCH
    # Approved records cannot declare the wrong composition either.
    with pytest.raises(prep.PreparationError) as pin_info:
        dataclasses.replace(
            records[0],
            expected_element_counts=(("C", 14), ("H", 20), ("N", 2), ("O", 1)),
        )
    assert pin_info.value.code == prep.ELEMENT_COMPOSITION_MISMATCH


def test_net_charge_mismatch_is_rejected(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> None:
    tampered = _record("1gpk_999", records[0].molecule, net_charge=0)
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(tampered)
    assert info.value.code == prep.CHARGE_MISMATCH
    with pytest.raises(prep.PreparationError) as pin_info:
        dataclasses.replace(records[0], expected_net_charge=0)
    assert pin_info.value.code == prep.CHARGE_MISMATCH


def test_6yqw_methyl_h_bond_geometry_regression(
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    ethane = Chem.AddHs(Chem.MolFromSmiles("CC"))
    assert AllChem.EmbedMolecule(ethane, randomSeed=17) >= 0
    prep.validate_prepared_hydrogen_geometry(ethane)  # clean methyl H accepted

    methyl_h = _methyl_hydrogens(ethane, 0)
    assert len(methyl_h) == 3
    conformer = ethane.GetConformer(0)
    carbon = conformer.GetAtomPosition(0)
    hydrogen = conformer.GetAtomPosition(methyl_h[0])
    vector = (hydrogen.x - carbon.x, hydrogen.y - carbon.y, hydrogen.z - carbon.z)
    length = (vector[0] ** 2 + vector[1] ** 2 + vector[2] ** 2) ** 0.5
    scale = 0.55 / length
    conformer.SetAtomPosition(
        methyl_h[0],
        Point3D(
            carbon.x + vector[0] * scale,
            carbon.y + vector[1] * scale,
            carbon.z + vector[2] * scale,
        ),
    )
    with pytest.raises(prep.PreparationError) as info:
        prep.validate_prepared_hydrogen_geometry(ethane)
    assert info.value.code == prep.HYDROGEN_GEOMETRY_INVALID
    assert "hydrogen" in info.value.message.lower()

    # The same defect must be caught by the prepared-ligand verification path.
    broken = Chem.Mol(prepared[0].molecule)
    methyl_carbon = _methyl_carbon(broken)
    broken_h = _methyl_hydrogens(broken, methyl_carbon)[0]
    broken_carbon = broken.GetConformer(0).GetAtomPosition(methyl_carbon)
    broken_hydrogen = broken.GetConformer(0).GetAtomPosition(broken_h)
    vector = (
        broken_hydrogen.x - broken_carbon.x,
        broken_hydrogen.y - broken_carbon.y,
        broken_hydrogen.z - broken_carbon.z,
    )
    length = (vector[0] ** 2 + vector[1] ** 2 + vector[2] ** 2) ** 0.5
    scale = 0.55 / length
    broken.GetConformer(0).SetAtomPosition(
        broken_h,
        Point3D(
            broken_carbon.x + vector[0] * scale,
            broken_carbon.y + vector[1] * scale,
            broken_carbon.z + vector[2] * scale,
        ),
    )
    # Recompute the coordinate digests as if the tampered geometry were the
    # submitted preparation, so verification must reach the geometry gate.
    digest = prep._coordinates_digest(prep._positions(broken))
    tampered = dataclasses.replace(
        prepared[0],
        molecule=broken,
        source_coordinate_sha256=digest,
        prepared_coordinate_sha256=digest,
    )
    with pytest.raises(prep.PreparationError) as info:
        prep.verify_prepared_ligand(tampered)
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

    raw_report = validate_hydrogen_geometry(ethane)
    assert raw_report.accepted is False
    assert raw_report.to_dict()["contact_violations"]

    with pytest.raises(prep.PreparationError) as info:
        prep.validate_prepared_hydrogen_geometry(ethane)
    assert info.value.code == prep.HYDROGEN_GEOMETRY_INVALID


def test_prepared_topology_charge_and_order_tamper_rejected(
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    original = prepared[0]
    cases = [
        (
            dataclasses.replace(original, topology_sha256="f" * 64),
            prep.TOPOLOGY_MISMATCH,
        ),
        (dataclasses.replace(original, charge_sha256="e" * 64), prep.CHARGE_MISMATCH),
        (
            dataclasses.replace(
                original,
                heavy_atom_order=("C",) + original.heavy_atom_order[1:],
            ),
            prep.ATOM_ORDER_MISMATCH,
        ),
        (
            dataclasses.replace(
                original,
                formal_charges=(original.formal_charges[0] + 1,)
                + original.formal_charges[1:],
            ),
            prep.CHARGE_MISMATCH,
        ),
        (
            dataclasses.replace(original, atom_typing_sha256="d" * 64),
            prep.ATOM_TYPING_MISMATCH,
        ),
    ]
    for tampered, expected_code in cases:
        with pytest.raises(prep.PreparationError) as info:
            prep.verify_prepared_ligand(tampered)
        assert info.value.code == expected_code


def test_rev7_mapping_sha_mismatch_is_rejected(
    prepared: tuple[prep.PreparedLigandRecord, ...],
    common_target: prep.CommonTargetRecord,
    pinned_set: prep.ApprovedCandidateSet,
) -> None:
    tampered = (
        dataclasses.replace(prepared[0], rev7_mapping_sha256="1" * 64),
        *prepared[1:],
    )
    with pytest.raises(prep.PreparationError) as info:
        prep.bind_candidates(
            tampered, common_target=common_target, candidate_set=pinned_set
        )
    assert info.value.code == prep.REV7_MAPPING_SHA_MISMATCH

    with pytest.raises(prep.PreparationError) as zero_info:
        prep.ApprovedCandidatePin(
            candidate_id="1gpk_159",
            rev7_mapping_sha256="0" * 64,
            heavy_atom_count=18,
        )
    assert zero_info.value.code == prep.INVALID_SHA256


def test_rev7_proposal_sha_is_not_required_and_never_backfilled(
    prepared: tuple[prep.PreparedLigandRecord, ...],
    common_target: prep.CommonTargetRecord,
    pinned_set: prep.ApprovedCandidateSet,
) -> None:
    """Real REV7 rows have no proposal SHA column; binding must not need one."""

    assert all(pin.rev7_proposal_sha256 is None for pin in pinned_set.pins)
    assert all(record.rev7_proposal_sha256 is None for record in prepared)
    bound = prep.bind_candidates(
        prepared, common_target=common_target, candidate_set=pinned_set
    )
    assert all(binding.rev7_proposal_sha256 is None for binding in bound.bindings)
    assert all(item.rev7_proposal_sha256 is None for item in prepared)

    # A caller-supplied proposal is never backfilled; if supplied it must
    # still match the prepared record exactly.
    with pytest.raises(prep.PreparationError) as override_info:
        prep.bind_candidates(
            prepared,
            common_target=common_target,
            candidate_set=pinned_set,
            proposal_sha256_by_candidate={"1gpk_159": "3" * 64},
        )
    assert override_info.value.code == prep.REV7_PROPOSAL_SHA_MISMATCH

    # An explicitly pinned proposal is optional and checked symmetrically.
    pinned_prepared = (
        dataclasses.replace(prepared[0], rev7_proposal_sha256="2" * 64),
        *prepared[1:],
    )
    pinned_bound = prep.bind_candidates(
        pinned_prepared,
        common_target=common_target,
        candidate_set=pinned_set,
        proposal_sha256_by_candidate={"1gpk_159": "2" * 64},
    )
    assert pinned_bound.bindings[0].rev7_proposal_sha256 == "2" * 64
    assert all(
        binding.rev7_proposal_sha256 is None for binding in pinned_bound.bindings[1:]
    )

    tampered = (
        dataclasses.replace(prepared[0], rev7_proposal_sha256="2" * 64),
        *prepared[1:],
    )
    with pytest.raises(prep.PreparationError) as mismatch_info:
        prep.bind_candidates(
            tampered,
            common_target=common_target,
            candidate_set=pinned_set,
            proposal_sha256_by_candidate={"1gpk_159": "3" * 64},
        )
    assert mismatch_info.value.code == prep.REV7_PROPOSAL_SHA_MISMATCH


def test_frozen_binding_pins_reject_missing_and_wrong_shas() -> None:
    casf_map = {
        candidate_id: prep.FROZEN_CASF_FILE_SHA256[candidate_id]
        for candidate_id in prep.APPROVED_CANDIDATE_IDS
    }
    mapping_map = {
        candidate_id: prep.APPROVED_REV7_MAPPING_SHAS[candidate_id]
        for candidate_id in prep.APPROVED_CANDIDATE_IDS
    }
    prep.verify_frozen_binding_pins(
        rev7_rows_sha256=prep.REV7_ROWS_SHA256,
        casf_file_sha256_by_candidate=casf_map,
        mapping_sha256_by_candidate=mapping_map,
    )

    # Missing or wrong frozen CASF file SHA.
    for bad_casf in (None, "a" * 64):
        bad_casf_map = dict(casf_map)
        if bad_casf is None:
            bad_casf_map.pop("1gpk_194")
        else:
            bad_casf_map["1gpk_194"] = bad_casf
        with pytest.raises(prep.PreparationError) as info:
            prep.verify_frozen_binding_pins(
                rev7_rows_sha256=prep.REV7_ROWS_SHA256,
                casf_file_sha256_by_candidate=bad_casf_map,
                mapping_sha256_by_candidate=mapping_map,
            )
        assert info.value.code == prep.CASF_FILE_SHA_MISMATCH

    # Missing or wrong REV7 mapping SHA.
    for bad_mapping in (None, "b" * 64):
        bad_mapping_map = dict(mapping_map)
        if bad_mapping is None:
            bad_mapping_map.pop("1gpk_231")
        else:
            bad_mapping_map["1gpk_231"] = bad_mapping
        with pytest.raises(prep.PreparationError) as info:
            prep.verify_frozen_binding_pins(
                rev7_rows_sha256=prep.REV7_ROWS_SHA256,
                casf_file_sha256_by_candidate=casf_map,
                mapping_sha256_by_candidate=bad_mapping_map,
            )
        assert info.value.code == prep.REV7_MAPPING_SHA_MISMATCH

    # Missing or wrong REV7 results TSV SHA.
    for bad_rows in (None, "c" * 64):
        with pytest.raises(prep.PreparationError) as info:
            prep.verify_frozen_binding_pins(
                rev7_rows_sha256=bad_rows,
                casf_file_sha256_by_candidate=casf_map,
                mapping_sha256_by_candidate=mapping_map,
            )
        assert info.value.code == prep.REV7_ROWS_SHA_MISMATCH


def test_frozen_anchor_values_match_the_r7_manifest() -> None:
    expected_casf = {
        "1gpk_ligand": "48613c7f493e0a8d575d7545009b7fdae577ee568aece4aee9f1a277b111f72d",
        "1gpk_159": "4039eeb7e307f57394ba1226428b7acde64701a98b60aee484b44081b1d2d3ad",
        "1gpk_182": "c86cda7533a2acd9b489937d6b39bd2c325e067f856ddcb41680b50a5c8ab038",
        "1gpk_194": "7a0e9741262a1cdf433ee3567a91be7ec5fa937d2e758d3486d881479bf16e72",
        "1gpk_231": "747aa4cafab501e6f4de8d5654a0baec9858478bf78f6653bff7732b326cb2fe",
    }
    expected_mapping = {
        "1gpk_159": "2f009ea8af34219c9432a2ee965617600e84b811f276c7b6b1ff93d2570dd0b4",
        "1gpk_182": "82edaf39883b51890b53bbd56277a23d1dc50b5b8309e72130ce2663bde0424f",
        "1gpk_194": "3163bc79687c292fbe78c81b216a458c9b220fe51b77131d827f6ba8c72a4967",
        "1gpk_231": "e626e7a6dd364b67f36471b072cf16600658fd3f074e2f1d86a275bf4edb402e",
    }
    assert prep.FROZEN_CASF_FILE_SHA256 == expected_casf
    assert prep.REFERENCE_CASF_FILE_SHA256 == expected_casf["1gpk_ligand"]
    assert prep.APPROVED_REV7_MAPPING_SHAS == expected_mapping
    assert (
        prep.REV7_ROWS_SHA256
        == "0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a"
    )
    assert prep.FRAME_COMPLEX_SHA256 == (
        "e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08"
    )
    assert prep.FRAME_FREEZE_SHA256 == (
        "a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30"
    )
    assert prep.REFERENCE_MAPPING_SHA256 == (
        "5ccb01423bec2ea9dbe28571c74d019d4af529b8c42abb2f6ac9de499efd6645"
    )
    assert prep.CANDIDATE_SET_SHA256 == (
        "948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489"
    )
    assert prep.SELECTION_SHA256 == (
        "cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd"
    )
    assert prep.SELECTION_FILE_SHA256 == (
        "5b282ffcd1163cdfd0c93076b8ba1b6b13374f3ab3a1415fecfa99bf3553d996"
    )
    assert prep.POPULATION_ROWS_SHA256 == (
        "21cde3350d29b6dff4b69cf6a27a2b45fb7fd6560d0d0242dda7e1b5947e9a18"
    )


def test_duplicate_candidate_id_is_rejected(
    prepared: tuple[prep.PreparedLigandRecord, ...],
    common_target: prep.CommonTargetRecord,
    pinned_set: prep.ApprovedCandidateSet,
) -> None:
    duplicated = (prepared[0], prepared[0], prepared[2], prepared[3])
    with pytest.raises(prep.PreparationError) as info:
        prep.bind_candidates(
            duplicated, common_target=common_target, candidate_set=pinned_set
        )
    assert info.value.code == prep.DUPLICATE_CANDIDATE


def test_missing_empty_and_ordered_candidates_rejected(
    prepared: tuple[prep.PreparedLigandRecord, ...],
    common_target: prep.CommonTargetRecord,
    pinned_set: prep.ApprovedCandidateSet,
) -> None:
    for candidates in (None, (), prepared[:3]):
        with pytest.raises(prep.PreparationError) as info:
            prep.bind_candidates(
                candidates, common_target=common_target, candidate_set=pinned_set
            )
        assert info.value.code == prep.CANDIDATE_MISSING

    reordered = (prepared[1], prepared[0], prepared[2], prepared[3])
    with pytest.raises(prep.PreparationError) as order_info:
        prep.bind_candidates(
            reordered, common_target=common_target, candidate_set=pinned_set
        )
    assert order_info.value.code == prep.CANDIDATE_ORDER_MISMATCH


def test_unapproved_candidate_is_rejected(
    prepared: tuple[prep.PreparedLigandRecord, ...],
    common_target: prep.CommonTargetRecord,
    pinned_set: prep.ApprovedCandidateSet,
) -> None:
    extra = dataclasses.replace(prepared[3], candidate_id="1gpk_999")
    with pytest.raises(prep.PreparationError) as info:
        prep.bind_candidates(
            (prepared[0], prepared[1], prepared[2], extra),
            common_target=common_target,
            candidate_set=pinned_set,
        )
    assert info.value.code == prep.CANDIDATE_NOT_APPROVED


def test_missing_or_tampered_reference_is_rejected(
    receptor: prep.ReceptorRecord,
    prepared: tuple[prep.PreparedLigandRecord, ...],
    common_target: prep.CommonTargetRecord,
    pinned_set: prep.ApprovedCandidateSet,
) -> None:
    with pytest.raises(prep.PreparationError) as missing_info:
        prep.build_common_target(receptor, None)
    assert missing_info.value.code == prep.REFERENCE_MISSING

    tampered_ref = dataclasses.replace(
        prep.default_1gpk_reference(), mapping_sha256="4" * 64
    )
    with pytest.raises(prep.PreparationError) as ref_info:
        prep.build_common_target(receptor, tampered_ref)
    assert ref_info.value.code == prep.REFERENCE_MISMATCH

    with pytest.raises(prep.PreparationError) as bind_info:
        prep.bind_candidates(prepared, common_target=None, candidate_set=pinned_set)
    assert bind_info.value.code == prep.REFERENCE_MISSING


def test_receptor_pocket_fingerprints_and_fail_closed_pocket(
    receptor_input: prep.ReceptorInput,
    receptor: prep.ReceptorRecord,
) -> None:
    assert receptor.pocket_universe == "ATOM"
    assert receptor.pocket_atom_indices == (0, 1)
    assert receptor.pocket_atom_count == 2
    assert receptor.receptor_atom_count == 3
    assert receptor.receptor_heavy_atom_count == 3
    assert receptor.pocket_definition_sha256 == (
        prep.prepare_common_receptor(receptor_input).pocket_definition_sha256
    )
    assert receptor.receptor_system_sha256 == (
        prep.prepare_common_receptor(receptor_input).receptor_system_sha256
    )
    prep.verify_receptor_record(receptor)

    for bad_pocket in ((), (1, 1), (1, 0), (0, 99), (-1, 0)):
        with pytest.raises(prep.PreparationError) as info:
            prep.prepare_common_receptor(
                prep.ReceptorInput(
                    target_id="1gpk",
                    molecule=receptor_input.molecule,
                    pocket_atom_indices=bad_pocket,
                )
            )
        assert info.value.code == prep.POCKET_INVALID

    with pytest.raises(prep.PreparationError) as sha_info:
        prep.prepare_common_receptor(
            receptor_input, expected_receptor_system_sha256="5" * 64
        )
    assert sha_info.value.code == prep.RECEPTOR_SHA_MISMATCH

    with pytest.raises(prep.PreparationError) as pocket_info:
        prep.prepare_common_receptor(
            receptor_input, expected_pocket_definition_sha256="6" * 64
        )
    assert pocket_info.value.code == prep.POCKET_SHA_MISMATCH


def test_common_target_binding_immutability_and_verification(
    receptor: prep.ReceptorRecord,
    prepared: tuple[prep.PreparedLigandRecord, ...],
    common_target: prep.CommonTargetRecord,
    pinned_set: prep.ApprovedCandidateSet,
    bound: prep.BoundPreparationSet,
) -> None:
    prep.verify_common_target(common_target)
    assert (
        common_target.receptor.receptor_system_sha256 == receptor.receptor_system_sha256
    )
    assert common_target.reference.mapping_sha256 == prep.REFERENCE_MAPPING_SHA256
    assert (
        bound.common_target.target_contract_sha256
        == common_target.target_contract_sha256
    )
    assert [binding.candidate_id for binding in bound.bindings] == list(
        prep.APPROVED_CANDIDATE_IDS
    )
    assert all(
        binding.candidate_set_sha256 == prep.CANDIDATE_SET_SHA256
        for binding in bound.bindings
    )
    assert all(
        binding.target_contract_sha256 == common_target.target_contract_sha256
        for binding in bound.bindings
    )

    with pytest.raises(dataclasses.FrozenInstanceError):
        prepared[0].heavy_atom_count = 1
    with pytest.raises(dataclasses.FrozenInstanceError):
        common_target.target_contract_sha256 = "0" * 64
    with pytest.raises(dataclasses.FrozenInstanceError):
        bound.digest_sha256 = "0" * 64

    tampered_target = dataclasses.replace(
        common_target, target_contract_sha256="7" * 64
    )
    with pytest.raises(prep.PreparationError) as info:
        prep.verify_common_target(tampered_target)
    assert info.value.code == prep.TOPOLOGY_MISMATCH

    tampered_ref_target = dataclasses.replace(
        common_target,
        reference=dataclasses.replace(
            common_target.reference, ligand_key="HUP:A:9999 "
        ),
    )
    with pytest.raises(prep.PreparationError) as ref_info:
        prep.verify_common_target(tampered_ref_target)
    assert ref_info.value.code == prep.REFERENCE_MISMATCH


def test_json_roundtrip(
    records: tuple[prep.CASFCandidateRecord, ...],
    prepared: tuple[prep.PreparedLigandRecord, ...],
    common_target: prep.CommonTargetRecord,
    bound: prep.BoundPreparationSet,
    pinned_set: prep.ApprovedCandidateSet,
) -> None:
    payload = prepared[0].to_dict()
    assert json.loads(prepared[0].to_json()) == payload
    assert (
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        == prepared[0].to_json()
    )
    restored = prep.PreparedLigandRecord.from_dict(
        payload, molecule=prepared[0].molecule
    )
    assert restored == prepared[0]

    assert json.loads(common_target.to_json()) == common_target.to_dict()
    assert json.loads(bound.to_json()) == bound.to_dict()
    assert json.loads(bound.to_json()) == json.loads(
        prep.bind_candidates(
            prepared,
            common_target=common_target,
            candidate_set=pinned_set,
        ).to_json()
    )

    request = prep.preflight_preparation_request(candidate_set=pinned_set)
    request_payload = request.to_dict()
    assert json.loads(request.to_json()) == request_payload
    assert prep.PreparationRequestDescriptor.from_json(request.to_json()) == request
    assert record_roundtrip(records[0]) is True


def record_roundtrip(record: prep.CASFCandidateRecord) -> bool:
    rebuilt = _record(
        record.candidate_id,
        record.molecule,
        mapping_sha=record.rev7_mapping_sha256,
        proposal_sha=record.rev7_proposal_sha256,
        casf_sha=record.casf_file_sha256,
        heavy_count=record.expected_heavy_atom_count,
        hydrogen_count=record.expected_hydrogen_atom_count,
        total_count=record.expected_total_atom_count,
        order=record.expected_heavy_atom_order,
        counts=record.expected_element_counts,
        net_charge=record.expected_net_charge,
    )
    return rebuilt == record


def test_preflight_request_descriptor_is_hold_with_zero_evaluator(
    pinned_set: prep.ApprovedCandidateSet,
) -> None:
    default_request = prep.preflight_preparation_request()
    assert default_request.contract == prep.REQUEST_CONTRACT
    assert default_request.status == "PENDING_APPROVAL"
    assert default_request.execution_status == "HOLD"
    assert default_request.target_id == "1gpk"
    assert default_request.evaluator_budget_used == 0
    assert default_request.evaluator_calls_allowed == 0
    assert default_request.evaluator_global_calls_at_authoring == 104
    assert default_request.evaluator_global_calls_after_contract == 104
    assert default_request.file_loading is False
    assert default_request.molecule_preparation_executed is False
    assert default_request.scorer_called is False
    assert default_request.approval_required is True
    assert (
        tuple(candidate.candidate_id for candidate in default_request.candidates)
        == prep.APPROVED_CANDIDATE_IDS
    )
    assert all(
        candidate.preparation_policy == prep.PRESERVE_EXPLICIT_H
        for candidate in default_request.candidates
    )
    assert all(
        candidate.heavy_atom_count == 18
        and candidate.expected_hydrogen_atom_count == 19
        and candidate.expected_total_atom_count == 37
        for candidate in default_request.candidates
    )
    assert all(
        candidate.casf_file_sha256
        == prep.FROZEN_CASF_FILE_SHA256[candidate.candidate_id]
        and candidate.rev7_mapping_sha256
        == prep.APPROVED_REV7_MAPPING_SHAS[candidate.candidate_id]
        for candidate in default_request.candidates
    )
    assert (
        default_request.sha_fields["candidate_set_sha256"] == prep.CANDIDATE_SET_SHA256
    )
    assert default_request.sha_fields["selection_sha256"] == prep.SELECTION_SHA256
    assert (
        default_request.sha_fields["selection_file_sha256"]
        == prep.SELECTION_FILE_SHA256
    )
    assert default_request.sha_fields["rev7_rows_sha256"] == prep.REV7_ROWS_SHA256
    assert (
        default_request.sha_fields["reference_mapping_sha256"]
        == prep.REFERENCE_MAPPING_SHA256
    )
    assert (
        default_request.sha_fields["frame_complex_sha256"] == prep.FRAME_COMPLEX_SHA256
    )
    assert default_request.sha_fields["frame_freeze_sha256"] == prep.FRAME_FREEZE_SHA256
    assert default_request.sha_fields["preparation_policy"] == prep.PRESERVE_EXPLICIT_H
    assert default_request.sha_fields["rev7_proposal_sha256_required"] is False
    assert all(
        not reason.startswith("REV7_PROPOSAL_SHA")
        for reason in default_request.refusal_reasons
    )
    reasons = default_request.refusal_reasons
    assert "REAL_1GPK_INPUT_LOADING_HOLD" in reasons
    assert "REAL_MOLECULE_PREPARATION_HOLD" in reasons
    assert "EVALUATOR_CALLS_NOT_AUTHORIZED_THIS_CONTRACT" in reasons
    assert "PREPARATION_APPROVAL_MISSING" in reasons

    kinds = [item.kind for item in default_request.required_inputs]
    assert kinds.count("casf_candidate_input") == 4
    assert "rev7_rows" in kinds
    assert "common_receptor_atom_universe" in kinds
    assert "reference_ligand" in kinds
    assert "preparation_approval" in kinds
    for item in default_request.required_inputs:
        if item.kind == "casf_candidate_input":
            assert item.role == "explicit_hydrogen_ligand_input"
            assert item.status == "REQUIRED_FOR_APPROVAL"
            assert item.sha256 == prep.FROZEN_CASF_FILE_SHA256[item.candidate_id]
        if item.kind in {
            "common_receptor_atom_universe",
            "reference_ligand",
        }:
            assert item.status == "HOLD_REAL_INPUT_LOADING"
        if item.kind == "rev7_rows":
            assert item.sha256 == prep.REV7_ROWS_SHA256
            assert item.status == "REQUIRED_FOR_APPROVAL"
        if item.kind == "preparation_approval":
            assert item.status == "REQUIRED"

    pinned = prep.preflight_preparation_request(candidate_set=pinned_set)
    assert pinned.status == "PENDING_APPROVAL"
    assert pinned.execution_status == "HOLD"
    assert pinned.evaluator_budget_used == 0
    assert pinned.evaluator_global_calls_after_contract == 104
    assert "REAL_1GPK_INPUT_LOADING_HOLD" in pinned.refusal_reasons

    with pytest.raises(prep.PreparationError) as info:
        prep.preflight_preparation_request(candidate_set="not-a-set")  # type: ignore[arg-type]
    assert info.value.code == prep.INVALID_FIELD


def test_bond_graph_tamper_rejected(
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    original = prepared[0]
    editable = Chem.RWMol(original.molecule)
    bond = editable.GetBondWithIdx(0)
    replacement = (
        Chem.BondType.SINGLE
        if bond.GetBondType() != Chem.BondType.SINGLE
        else Chem.BondType.DOUBLE
    )
    bond.SetBondType(replacement)
    tampered = dataclasses.replace(original, molecule=editable.GetMol())
    with pytest.raises(prep.PreparationError) as info:
        prep.verify_prepared_ligand(tampered)
    assert info.value.code == prep.TOPOLOGY_MISMATCH
    assert prep.DEFAULT_PREPARATION_POLICY == prep.PRESERVE_EXPLICIT_H


def test_hydrogen_parent_mapping_tamper_rejected(
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    original = prepared[0]
    hydrogen_index, parent_index = original.hydrogen_parent_map[0]
    other_heavy = original.heavy_atom_indices[1]
    wrong_parent = other_heavy if other_heavy != parent_index else other_heavy + 1
    tampered_map = ((hydrogen_index, wrong_parent),) + original.hydrogen_parent_map[1:]
    tampered = dataclasses.replace(original, hydrogen_parent_map=tampered_map)
    with pytest.raises(prep.PreparationError) as info:
        prep.verify_prepared_ligand(tampered)
    assert info.value.code == prep.HYDROGEN_PARENT_MAP_INVALID

    # A hydrogen with no heavy parent is rejected by the mapping builder.
    editable = Chem.RWMol(original.molecule)
    editable.RemoveBond(hydrogen_index, parent_index)
    broken = editable.GetMol()
    with pytest.raises(prep.PreparationError) as map_info:
        prep._hydrogen_parent_map(broken, candidate_id=original.candidate_id)
    assert map_info.value.code == prep.HYDROGEN_PARENT_MAP_INVALID


def test_invalid_h_geometry_aborts_without_regeneration(
    records: tuple[prep.CASFCandidateRecord, ...],
) -> None:
    distorted = Chem.Mol(records[0].molecule)
    methyl_carbon = _methyl_carbon(distorted)
    methyl_h = _methyl_hydrogens(distorted, methyl_carbon)[0]
    conformer = distorted.GetConformer(0)
    carbon = conformer.GetAtomPosition(methyl_carbon)
    hydrogen = conformer.GetAtomPosition(methyl_h)
    vector = (hydrogen.x - carbon.x, hydrogen.y - carbon.y, hydrogen.z - carbon.z)
    length = (vector[0] ** 2 + vector[1] ** 2 + vector[2] ** 2) ** 0.5
    scale = 0.55 / length
    conformer.SetAtomPosition(
        methyl_h,
        Point3D(
            carbon.x + vector[0] * scale,
            carbon.y + vector[1] * scale,
            carbon.z + vector[2] * scale,
        ),
    )
    before = prep._coordinates_digest(prep._positions(distorted))
    record = dataclasses.replace(records[0], molecule=distorted)
    with pytest.raises(prep.PreparationError) as info:
        prep.prepare_ligand(record, policy=prep.PRESERVE_EXPLICIT_H)
    assert info.value.code == prep.HYDROGEN_GEOMETRY_INVALID
    # No automatic regeneration/fallback: the input is untouched and still
    # carries the original 37 atoms and the exact corrupted coordinates.
    assert distorted.GetNumAtoms() == 37
    assert _element_counts(distorted) == EXPECTED_COUNTS
    assert prep._coordinates_digest(prep._positions(distorted)) == before


def test_source_and_prepared_coordinate_evidence_tamper_rejected(
    records: tuple[prep.CASFCandidateRecord, ...],
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    original = prepared[0]
    for field_name, code in (
        ("source_coordinate_sha256", prep.SOURCE_COORDINATE_CHANGED),
        ("prepared_coordinate_sha256", prep.SOURCE_COORDINATE_CHANGED),
        ("heavy_coordinates_sha256_after", prep.HEAVY_ATOM_COORDINATE_CHANGED),
        ("hydrogen_parent_map_sha256", prep.HYDROGEN_PARENT_MAP_INVALID),
    ):
        tampered = dataclasses.replace(original, **{field_name: "a" * 64})
        with pytest.raises(prep.PreparationError) as info:
            prep.verify_prepared_ligand(tampered)
        assert info.value.code == code

    # Full atom-order tamper (swap two adjacent distinct elements).
    order = original.atom_order
    swapped = None
    for index in range(len(order) - 1):
        if order[index] != order[index + 1]:
            swapped = (
                order[:index] + (order[index + 1], order[index]) + order[index + 2 :]
            )
            break
    assert swapped is not None
    tampered = dataclasses.replace(original, atom_order=swapped)
    with pytest.raises(prep.PreparationError) as order_info:
        prep.verify_prepared_ligand(tampered)
    assert order_info.value.code == prep.ATOM_ORDER_MISMATCH

    # Moving one prepared heavy atom is detected against the frozen digest.
    moved = Chem.Mol(original.molecule)
    position = moved.GetConformer(0).GetAtomPosition(0)
    moved.GetConformer(0).SetAtomPosition(
        0, Point3D(position.x + 1e-9, position.y, position.z)
    )
    tampered = dataclasses.replace(original, molecule=moved)
    with pytest.raises(prep.PreparationError) as coord_info:
        prep.verify_prepared_ligand(tampered)
    assert coord_info.value.code == prep.HEAVY_ATOM_COORDINATE_CHANGED

    # The preserved coordinate evidence is immutable at the record level.
    with pytest.raises(dataclasses.FrozenInstanceError):
        original.source_coordinate_sha256 = "0" * 64
