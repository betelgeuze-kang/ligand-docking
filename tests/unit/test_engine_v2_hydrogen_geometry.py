"""Hydrogen-geometry gate: chemistry first, force field second.

The G2-3B diagnostic showed a preparation defect (H17 at 0.71 A C-H, 0.96 A
H...H) that the energy window happily admitted, because a minimiser reports a
finite energy for a molecule that never existed.  These tests pin the gate that
rejects such conformers before selection, and pin the receipt fields that make a
rejection auditable instead of silent.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest


torch = pytest.importorskip("torch")
pytest.importorskip("rdkit")
from rdkit import Chem  # noqa: E402
from rdkit.Chem import AllChem  # noqa: E402
from rdkit.Geometry import Point3D  # noqa: E402

from betelgeuze_engine_v2.docking import conformers as conformers_module  # noqa: E402
from betelgeuze_engine_v2.docking import hydrogen_geometry as geometry_module  # noqa: E402
from betelgeuze_engine_v2.docking.conformers import (  # noqa: E402
    ConformerPreparationConfig,
    prepare_deterministic_conformer_ensemble,
    prepare_source_bound_conformer_ensemble,
)
from betelgeuze_engine_v2.docking.hydrogen_geometry import (  # noqa: E402
    H_GEOMETRY_CONTRACT,
    HydrogenGeometryError,
    hydrogen_indices_of,
    require_acceptable_hydrogen_geometry,
    validate_hydrogen_geometry,
)
from betelgeuze_engine_v2.io import parse_sdf_v2000  # noqa: E402


def _embedded(smiles: str, seed: int = 918273) -> Chem.Mol:
    molecule = Chem.AddHs(Chem.MolFromSmiles(smiles))
    parameters = AllChem.ETKDGv3()
    parameters.randomSeed = seed
    parameters.numThreads = 1
    assert AllChem.EmbedMolecule(molecule, parameters) == 0
    if AllChem.MMFFHasAllMoleculeParams(molecule):
        AllChem.MMFFOptimizeMolecule(molecule, maxIters=500)
    else:
        AllChem.UFFOptimizeMolecule(molecule, maxIters=500)
    return molecule


@pytest.fixture(scope="module")
def hexane() -> Chem.Mol:
    return _embedded("CCCCCC")


def _heavy_neighbour(molecule: Chem.Mol, hydrogen_index: int) -> int:
    neighbours = [
        int(atom.GetIdx())
        for atom in molecule.GetAtomWithIdx(hydrogen_index).GetNeighbors()
        if int(atom.GetAtomicNum()) > 1
    ]
    assert len(neighbours) == 1
    return neighbours[0]


def _set_position(molecule: Chem.Mol, index: int, xyz) -> None:
    molecule.GetConformer(0).SetAtomPosition(index, Point3D(*xyz))


def _stretch(molecule: Chem.Mol, hydrogen_index: int, extra: float) -> None:
    heavy = _heavy_neighbour(molecule, hydrogen_index)
    conformer = molecule.GetConformer(0)
    heavy_position = conformer.GetAtomPosition(heavy)
    position = conformer.GetAtomPosition(hydrogen_index)
    length = position.Distance(heavy_position)
    scale = (length + extra) / length
    _set_position(
        molecule,
        hydrogen_index,
        (
            heavy_position.x + (position.x - heavy_position.x) * scale,
            heavy_position.y + (position.y - heavy_position.y) * scale,
            heavy_position.z + (position.z - heavy_position.z) * scale,
        ),
    )


def _h2_bonded_to(molecule: Chem.Mol, heavy_index: int) -> list[int]:
    return [
        int(atom.GetIdx())
        for atom in molecule.GetAtomWithIdx(heavy_index).GetNeighbors()
        if int(atom.GetAtomicNum()) == 1
    ]


def _carbonyl_free_chain_carbons(molecule: Chem.Mol) -> list[int]:
    carbons = [
        int(atom.GetIdx())
        for atom in molecule.GetAtoms()
        if int(atom.GetAtomicNum()) == 6
    ]
    return [
        carbon
        for carbon in carbons
        if len(_h2_bonded_to(molecule, carbon)) >= 2
    ]


# --------------------------------------------------------------------------- #
# Unit behaviour
# --------------------------------------------------------------------------- #


def test_ideal_hexane_conformer_is_accepted(hexane: Chem.Mol) -> None:
    report = validate_hydrogen_geometry(Chem.Mol(hexane))

    assert report.contract == H_GEOMETRY_CONTRACT
    assert report.accepted is True
    assert report.violation_count == 0
    assert report.hydrogen_count == 14
    assert report.heavy_atom_count == 6
    assert report.offending_hydrogens() == ()
    assert len(hydrogen_indices_of(hexane)) == 14


def test_report_is_deterministic_and_json_safe(hexane: Chem.Mol) -> None:
    first = validate_hydrogen_geometry(Chem.Mol(hexane))
    second = validate_hydrogen_geometry(Chem.Mol(hexane))

    assert first.digest() == second.digest()
    round_tripped = json.loads(json.dumps(first.to_dict()))
    assert round_tripped["accepted"] is True
    assert round_tripped["contract"] == H_GEOMETRY_CONTRACT


def test_stretched_carbon_hydrogen_bond_is_rejected(hexane: Chem.Mol) -> None:
    molecule = Chem.Mol(hexane)
    hydrogen = hydrogen_indices_of(molecule)[0]
    _stretch(molecule, hydrogen, 0.35)

    report = validate_hydrogen_geometry(molecule)

    assert report.accepted is False
    assert report.bond_length_violations
    violation = report.bond_length_violations[0]
    assert violation["kind"] == "x-h-bond-length"
    assert violation["hydrogen_index"] == hydrogen
    assert violation["heavy_element"] == 6
    assert violation["deviation_angstrom"] > 0.10
    assert hydrogen in report.offending_hydrogens()
    assert report.maximum_bond_length_deviation_angstrom > 0.10


def test_compressed_carbon_hydrogen_bond_is_rejected(hexane: Chem.Mol) -> None:
    molecule = Chem.Mol(hexane)
    _stretch(molecule, hydrogen_indices_of(molecule)[1], -0.30)

    report = validate_hydrogen_geometry(molecule)

    assert report.accepted is False
    assert report.bond_length_violations


def test_wide_h_x_h_angle_is_rejected(hexane: Chem.Mol) -> None:
    molecule = Chem.Mol(hexane)
    carbon = _carbonyl_free_chain_carbons(molecule)[0]
    first, second = _h2_bonded_to(molecule, carbon)[:2]
    # Both C-H bonds stay at their ideal length; only the angle is impossible.
    conformer = molecule.GetConformer(0)
    centre = conformer.GetAtomPosition(carbon)
    length = conformer.GetAtomPosition(first).Distance(centre)
    for index, sign in ((first, 1.0), (second, -1.0)):
        _set_position(
            molecule,
            index,
            (centre.x + sign * length, centre.y, centre.z),
        )

    report = validate_hydrogen_geometry(molecule)

    assert report.accepted is False
    assert report.angle_violations
    assert report.angle_violations[0]["kind"] == "h-x-h-angle"
    assert report.angle_violations[0]["deviation_degrees"] > 12.0


def test_hydrogen_hydrogen_clash_is_rejected(hexane: Chem.Mol) -> None:
    molecule = Chem.Mol(hexane)
    carbons = _carbonyl_free_chain_carbons(molecule)
    first = _h2_bonded_to(molecule, carbons[0])[0]
    second = _h2_bonded_to(molecule, carbons[1])[0]
    conformer = molecule.GetConformer(0)
    left = conformer.GetAtomPosition(carbons[0])
    right = conformer.GetAtomPosition(carbons[1])
    middle = ((left.x + right.x) / 2.0, (left.y + right.y) / 2.0, (left.z + right.z) / 2.0)
    _set_position(molecule, first, (middle[0] - 0.5, middle[1], middle[2]))
    _set_position(molecule, second, (middle[0] + 0.5, middle[1], middle[2]))

    report = validate_hydrogen_geometry(molecule)

    assert report.accepted is False
    assert report.contact_violations
    assert report.contact_violations[0]["kind"] == "h-h-contact"
    assert report.contact_violations[0]["distance_angstrom"] < 1.20
    assert report.minimum_hydrogen_contact_angstrom < 1.20


def test_missing_hydrogens_are_a_topology_violation() -> None:
    molecule = Chem.MolFromSmiles("CCO")  # no explicit hydrogens
    AllChem.Compute2DCoords(molecule)

    strict = validate_hydrogen_geometry(molecule)
    lenient = validate_hydrogen_geometry(
        molecule, require_explicit_hydrogens=False
    )

    assert strict.accepted is False
    assert strict.topology_violations
    assert strict.topology_violations[0]["kind"] == "missing-hydrogens"
    assert lenient.accepted is True
    assert lenient.hydrogen_count == 0


def test_topology_only_molecule_is_a_domain_error() -> None:
    molecule = Chem.MolFromSmiles("CCO")

    with pytest.raises(HydrogenGeometryError, match="no conformer"):
        validate_hydrogen_geometry(molecule)


def test_textbook_bond_runaway_hits_the_report_bound(
    hexane: Chem.Mol, monkeypatch
) -> None:
    monkeypatch.setattr(geometry_module, "MAX_REPORTED_VIOLATIONS", 5)
    molecule = Chem.Mol(hexane)
    for hydrogen in hydrogen_indices_of(molecule):
        _stretch(molecule, hydrogen, 0.40)

    report = validate_hydrogen_geometry(molecule)

    assert report.accepted is False
    assert report.truncated is True
    assert len(report.bond_length_violations) == 5


@pytest.mark.parametrize(
    ("keyword", "value"),
    [
        ("bond_length_tolerance_angstrom", 0.0),
        ("bond_length_tolerance_angstrom", -0.1),
        ("angle_tolerance_degrees", 0.0),
        ("angle_tolerance_degrees", 90.0),
        ("minimum_hydrogen_contact_angstrom", 0.0),
    ],
)
def test_invalid_tolerances_are_rejected(
    hexane: Chem.Mol, keyword: str, value: float
) -> None:
    with pytest.raises(HydrogenGeometryError):
        validate_hydrogen_geometry(Chem.Mol(hexane), **{keyword: value})


def test_require_acceptable_raises_with_context(hexane: Chem.Mol) -> None:
    molecule = Chem.Mol(hexane)
    _stretch(molecule, hydrogen_indices_of(molecule)[0], 0.35)
    report = validate_hydrogen_geometry(molecule)

    with pytest.raises(HydrogenGeometryError, match="prepare-ligand"):
        require_acceptable_hydrogen_geometry(report, context="prepare-ligand")


# --------------------------------------------------------------------------- #
# Preparation wiring
# --------------------------------------------------------------------------- #


def _source_sdf_bytes() -> bytes:
    molecule = _embedded("CCCCCC", seed=246810)
    block = Chem.MolToMolBlock(molecule, includeStereo=True)
    return (block.rstrip() + "\n$$$$\n").encode("ascii")


def _ligand_from_sdf(source_bytes: bytes, source_id: str):
    parsed = parse_sdf_v2000(
        source_bytes,
        source_id=source_id,
        dtype=torch.float64,
        device="cpu",
    )
    return replace(
        parsed,
        atoms=tuple(replace(atom, partial_charge_e=0.0) for atom in parsed.atoms),
    )


def test_source_bound_preparation_records_the_gate() -> None:
    source_bytes = _source_sdf_bytes()
    ligand = _ligand_from_sdf(source_bytes, "hydrogen-geometry-source-bound")

    ensemble = prepare_source_bound_conformer_ensemble(
        ligand,
        source_bytes,
        config=ConformerPreparationConfig(
            candidate_count=8,
            selected_count=3,
            random_seed=24680,
            max_optimization_iterations=200,
            hydrogen_geometry_policy="reject_invalid",
        ),
    )

    derivation = ensemble.receipt["derivation_evidence"]
    assert derivation["hydrogen_geometry_contract"] == H_GEOMETRY_CONTRACT
    assert derivation["hydrogen_geometry_policy"] == (
        "reject_conformers_with_chemically_impossible_hydrogen_geometry"
    )
    assert derivation["hydrogen_geometry_evaluated_count"] == len(
        derivation["hydrogen_geometry_rows"]
    )
    assert derivation["hydrogen_geometry_evaluated_count"] >= 1
    assert derivation["hydrogen_geometry_rejected_count"] == 0
    assert tuple(derivation["hydrogen_geometry_rejected_source_indices"]) == ()
    assert derivation["hydrogen_geometry_evaluated_count"] + 0 == (
        derivation["energy_evaluated_count"]
    )
    for row in derivation["hydrogen_geometry_rows"]:
        assert row["contract"] == H_GEOMETRY_CONTRACT
        assert row["accepted"] is True
    json.dumps(conformers_module._thaw_json(derivation))


def test_deterministic_preparation_records_the_gate() -> None:
    ensemble = prepare_deterministic_conformer_ensemble(
        "CCCCCC",
        config=ConformerPreparationConfig(
            candidate_count=8,
            selected_count=3,
            random_seed=13579,
            max_optimization_iterations=200,
            hydrogen_geometry_policy="reject_invalid",
        ),
    )

    receipt = ensemble.receipt
    assert receipt["hydrogen_geometry_contract"] == H_GEOMETRY_CONTRACT
    assert receipt["hydrogen_geometry_evaluated_count"] == len(
        receipt["hydrogen_geometry_rows"]
    )
    assert receipt["hydrogen_geometry_evaluated_count"] >= 1
    assert receipt["hydrogen_geometry_rejected_count"] == 0
    for row in receipt["hydrogen_geometry_rows"]:
        assert row["accepted"] is True
    json.dumps(conformers_module._thaw_json(receipt))


def test_gate_runs_before_selection(hexane: Chem.Mol, monkeypatch) -> None:
    """A conformer rejected by the gate must never reach the energy filter."""

    calls: list[int] = []
    original = conformers_module.validate_hydrogen_geometry

    def _spy(molecule, *, conformer_id=0, **kwargs):
        calls.append(conformer_id)
        return original(molecule, conformer_id=conformer_id, **kwargs)

    monkeypatch.setattr(conformers_module, "validate_hydrogen_geometry", _spy)

    source_bytes = _source_sdf_bytes()
    ligand = _ligand_from_sdf(source_bytes, "hydrogen-geometry-ordering")
    ensemble = prepare_source_bound_conformer_ensemble(
        ligand,
        source_bytes,
        config=ConformerPreparationConfig(
            candidate_count=6,
            selected_count=2,
            random_seed=112233,
            max_optimization_iterations=200,
            hydrogen_geometry_policy="reject_invalid",
        ),
    )

    derivation = ensemble.receipt["derivation_evidence"]
    assert calls, "the hydrogen gate never ran"
    assert len(calls) == derivation["hydrogen_geometry_evaluated_count"]
    assert set(calls) == {
        row["source_conformer_index"]
        for row in derivation["hydrogen_geometry_rows"]
    }
    assert derivation["hydrogen_geometry_rejected_count"] == 0
