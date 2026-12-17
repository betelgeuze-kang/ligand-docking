"""Synthetic tests for SF-1B prepared-artifact conversion and context.

No real CASF input is loaded, no scorer is called, no native extension is
imported, and no DockingProposal fingerprint is created in SF-1A.  Fixtures
use the same small synthetic 37-atom 1gpk-like ligands as the preparation
tests so the 4-candidate pinned set exercises the real binding contract.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b
from betelgeuze_engine_v2.molecular.models import AllAtomSystem, StructureProvenance

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _embed_ligand(seed: int) -> Any:
    mol = Chem.AddHs(Chem.MolFromSmiles(SYNTHETIC_LIGAND_SMILES))
    assert AllChem.EmbedMolecule(mol, randomSeed=seed) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _embed_heavy(smiles: str, seed: int) -> Any:
    mol = Chem.MolFromSmiles(smiles)
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=seed) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _record(candidate_id: str, molecule: Any) -> prep.CASFCandidateRecord:
    hydrogens = sum(1 for atom in molecule.GetAtoms() if atom.GetAtomicNum() == 1)
    heavies = molecule.GetNumAtoms() - hydrogens
    return prep.CASFCandidateRecord(
        candidate_id=candidate_id,
        target_id="1gpk",
        molecule=molecule,
        rev7_mapping_sha256=prep.APPROVED_REV7_MAPPING_SHAS[candidate_id],
        casf_file_sha256=prep.FROZEN_CASF_FILE_SHA256[candidate_id],
        rev7_proposal_sha256=None,
        expected_heavy_atom_count=heavies,
        expected_hydrogen_atom_count=hydrogens,
        expected_total_atom_count=molecule.GetNumAtoms(),
        expected_heavy_atom_order=tuple(
            atom.GetSymbol() for atom in molecule.GetAtoms() if atom.GetAtomicNum() > 1
        ),
        expected_element_counts=tuple(
            sorted(
                {
                    symbol: sum(
                        1 for atom in molecule.GetAtoms() if atom.GetSymbol() == symbol
                    )
                    for symbol in {atom.GetSymbol() for atom in molecule.GetAtoms()}
                }.items()
            )
        ),
        expected_net_charge=sum(
            atom.GetFormalCharge() for atom in molecule.GetAtoms()
        ),
    )


@pytest.fixture(scope="module")
def prepared() -> tuple[prep.PreparedLigandRecord, ...]:
    return tuple(
        prep.prepare_ligand(_record(cid, _embed_ligand(200 + i)))
        for i, cid in enumerate(prep.APPROVED_CANDIDATE_IDS)
    )


@pytest.fixture(scope="module")
def receptor() -> prep.ReceptorRecord:
    molecule = _embed_heavy("CCO", 11)
    return prep.prepare_common_receptor(
        prep.ReceptorInput(
            target_id="1gpk", molecule=molecule, pocket_atom_indices=(0, 1)
        )
    )


@pytest.fixture(scope="module")
def bound(
    prepared: tuple[prep.PreparedLigandRecord, ...], receptor: prep.ReceptorRecord
) -> prep.BoundPreparationSet:
    common = prep.build_common_target(receptor, prep.default_1gpk_reference())
    return prep.bind_candidates(
        prepared,
        common_target=common,
        candidate_set=prep.default_approved_candidate_set(),
    )


@pytest.fixture(scope="module")
def ligand_systems(
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> dict[str, AllAtomSystem]:
    return {
        record.candidate_id: sf1b.prepared_ligand_to_all_atom_system(record)
        for record in prepared
    }


def _make_reference_system(
    *,
    smiles: str = "CCCCCCCCCCCCCCCCCC",
    seed: int = 31,
    source_id: str | None = None,
) -> tuple[AllAtomSystem, str]:
    reference = prep.default_1gpk_reference()
    molecule = _embed_heavy(smiles, seed)
    assert molecule.GetNumAtoms() == reference.atom_count
    conformer = molecule.GetConformer(0)
    positions = tuple(
        (
            float(conformer.GetAtomPosition(index).x),
            float(conformer.GetAtomPosition(index).y),
            float(conformer.GetAtomPosition(index).z),
        )
        for index in range(molecule.GetNumAtoms())
    )
    digest = prep._coordinates_digest(positions)
    provenance = StructureProvenance(
        source_format="synthetic_reference",
        source_id=reference.ligand_key if source_id is None else source_id,
        source_sha256=digest,
        source_digest_verified=True,
    )
    system = sf1b.rdkit_molecule_to_all_atom_system(
        molecule,
        system_id="synthetic-reference",
        provenance=provenance,
        residue_name="REF",
        chain_id="A",
        hetero=True,
    )
    return system, digest


@pytest.fixture(scope="module")
def reference_system() -> tuple[AllAtomSystem, str]:
    return _make_reference_system()


def test_prepared_ligand_conversion_preserves_order_and_coordinates(
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    record = prepared[0]
    system = sf1b.prepared_ligand_to_all_atom_system(record)
    assert system.atom_count == record.atom_count
    assert tuple(atom.element.upper() for atom in system.atoms) == tuple(
        item.upper() for item in record.atom_order
    )
    assert tuple(atom.atomic_number for atom in system.atoms) == tuple(
        1 if element == "H" else Chem.GetPeriodicTable().GetAtomicNumber(element)
        for element in record.atom_order
    )
    positions = record.molecule.GetConformer(0)
    for index, atom in enumerate(system.atoms):
        point = positions.GetAtomPosition(index)
        row = system.coordinates[0, index]
        assert abs(float(row[0]) - point.x) < 1e-9
        assert abs(float(row[1]) - point.y) < 1e-9
        assert abs(float(row[2]) - point.z) < 1e-9
    assert system.coordinate_unit == "angstrom"
    assert system.provenance.source_digest_verified is True
    assert system.provenance.source_sha256 == record.prepared_coordinate_sha256


def test_receptor_conversion_and_digest_tamper(
    receptor: prep.ReceptorRecord,
) -> None:
    system = sf1b.receptor_to_all_atom_system(receptor)
    assert system.atom_count == receptor.receptor_atom_count
    assert tuple(atom.element.upper() for atom in system.atoms) == tuple(
        item.upper() for item in receptor.receptor_atom_order
    )
    tampered = dataclasses.replace(
        receptor, receptor_coordinates_sha256="0" * 64
    )
    with pytest.raises(prep.PreparationError):
        sf1b.receptor_to_all_atom_system(tampered)


def test_prepared_ligand_record_tamper_is_rejected(
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    record = prepared[0]
    tampered = dataclasses.replace(
        record, prepared_coordinate_sha256="0" * 64
    )
    with pytest.raises(prep.PreparationError):
        sf1b.prepared_ligand_to_all_atom_system(tampered)
    with pytest.raises(sf1b.SF1BContextError):
        sf1b.prepared_ligand_to_all_atom_system(object())  # type: ignore[arg-type]


def test_authenticated_context_is_deterministic_and_bound(
    bound: prep.BoundPreparationSet,
    receptor: prep.ReceptorRecord,
    ligand_systems: dict[str, AllAtomSystem],
    reference_system: tuple[AllAtomSystem, str],
) -> None:
    receptor_system = sf1b.receptor_to_all_atom_system(receptor)
    ref_system, ref_sha = reference_system
    first = sf1b.build_authenticated_context(
        bound=bound,
        receptor_system=receptor_system,
        ligand_systems=ligand_systems,
        reference_system=ref_system,
        reference_coordinates_sha256=ref_sha,
    )
    second = sf1b.build_authenticated_context(
        bound=bound,
        receptor_system=receptor_system,
        ligand_systems=ligand_systems,
        reference_system=ref_system,
        reference_coordinates_sha256=ref_sha,
    )
    assert first == second
    assert first.contract == sf1b.CONTEXT_CONTRACT
    assert first.target_id == "1gpk"
    assert first.bound_set_digest_sha256 == bound.digest_sha256
    assert first.receptor_coordinates_sha256 == receptor.receptor_coordinates_sha256
    assert first.reference_sha256 == bound.common_target.reference_sha256
    assert first.reference_coordinates_sha256 == ref_sha
    assert len(first.reference_identity_sha256) == 64
    assert first.common_target_sha256 == bound.common_target.target_contract_sha256
    assert len(first.candidate_bindings) == len(bound.candidates)
    # Missing ligand systems are rejected.
    partial = dict(ligand_systems)
    missing = next(iter(partial))
    del partial[missing]
    with pytest.raises(sf1b.SF1BContextError) as excinfo:
        sf1b.build_authenticated_context(
            bound=bound,
            receptor_system=receptor_system,
            ligand_systems=partial,
            reference_system=ref_system,
            reference_coordinates_sha256=ref_sha,
        )
    assert excinfo.value.code == sf1b.BINDING_MISMATCH
    # A receptor system from another target is rejected even with equal atom count.
    other = sf1b.receptor_to_all_atom_system(
        prep.prepare_common_receptor(
            prep.ReceptorInput(
                target_id="1gpk",
                molecule=_embed_heavy("CCN", 12),
                pocket_atom_indices=(0, 1),
            )
        )
    )
    with pytest.raises(sf1b.SF1BContextError) as excinfo:
        sf1b.build_authenticated_context(
            bound=bound,
            receptor_system=other,
            ligand_systems=ligand_systems,
            reference_system=ref_system,
            reference_coordinates_sha256=ref_sha,
        )
    assert excinfo.value.code == sf1b.CONVERSION_MISMATCH
    # Reference coordinate digest and provenance are bound.
    with pytest.raises(sf1b.SF1BContextError) as excinfo:
        sf1b.build_authenticated_context(
            bound=bound,
            receptor_system=receptor_system,
            ligand_systems=ligand_systems,
            reference_system=ref_system,
            reference_coordinates_sha256="0" * 64,
        )
    assert excinfo.value.code == sf1b.CONVERSION_MISMATCH
    wrong_key, _ = _make_reference_system(source_id="OTHER:LIG:1 ")
    with pytest.raises(sf1b.SF1BContextError) as excinfo:
        sf1b.build_authenticated_context(
            bound=bound,
            receptor_system=receptor_system,
            ligand_systems=ligand_systems,
            reference_system=wrong_key,
            reference_coordinates_sha256=ref_sha,
        )
    assert excinfo.value.code == sf1b.BINDING_MISMATCH


def test_candidate_proposal_identities_are_distinct_and_context_bound(
    bound: prep.BoundPreparationSet,
    receptor: prep.ReceptorRecord,
    ligand_systems: dict[str, AllAtomSystem],
    reference_system: tuple[AllAtomSystem, str],
) -> None:
    receptor_system = sf1b.receptor_to_all_atom_system(receptor)
    ref_system, ref_sha = reference_system
    context = sf1b.build_authenticated_context(
        bound=bound,
        receptor_system=receptor_system,
        ligand_systems=ligand_systems,
        reference_system=ref_system,
        reference_coordinates_sha256=ref_sha,
    )
    identities = sf1b.candidate_proposal_identities(bound=bound, context=context)
    assert tuple(identities) == tuple(item[0] for item in context.candidate_bindings)
    assert all(len(value) == 64 for value in identities.values())
    assert len(set(identities.values())) == len(identities)
    # Same context reproduces the same identities (no randomness).
    assert identities == sf1b.candidate_proposal_identities(bound=bound, context=context)
    # Changing the context digest changes every candidate identity.
    changed_context = dataclasses.replace(context, artifact_sha256="0" * 64)
    changed = sf1b.candidate_proposal_identities(
        bound=bound, context=changed_context
    )
    assert changed != identities
    # The bound-set fingerprint creates the proposal identity only here (SF-1B).
    fingerprint = prep.docking_proposal_fingerprint(bound)
    assert len(fingerprint) == 64
    assert fingerprint not in identities.values()
    # Mismatched context/bound set is rejected.
    wrong_bound = dataclasses.replace(bound, target_id="2xb8")
    with pytest.raises(prep.PreparationError):
        sf1b.candidate_proposal_identities(bound=wrong_bound, context=context)
    with pytest.raises(sf1b.SF1BContextError):
        sf1b.candidate_proposal_identities(bound=bound, context=dataclasses.replace(context, bound_set_digest_sha256="0" * 64))


def test_dry_run_worker_serialization_validation() -> None:
    payload = {
        "contract": sf1b.DRY_RUN_CONTRACT,
        "candidates": [
            {"candidate_id": "a", "proposal_identity_sha256": "a" * 64},
            {"candidate_id": "b", "proposal_identity_sha256": "b" * 64},
        ],
    }
    result = sf1b.dry_run_worker_serialization(
        lambda: payload, expected_candidates=("a", "b")
    )
    assert result["contract"] == sf1b.DRY_RUN_CONTRACT
    assert result["candidate_ids"] == ["a", "b"]
    assert result["scorer_called"] is False
    assert result["evaluator_calls"] == 0
    assert len(result["request_sha256"]) == 64

    with pytest.raises(sf1b.SF1BContextError) as excinfo:
        sf1b.dry_run_worker_serialization(
            lambda: {**payload, "total_score": 1.0}
        )
    assert excinfo.value.code == sf1b.SERIALIZATION_INVALID

    nested = {
        "candidates": [
            {
                "candidate_id": "a",
                "proposal_identity_sha256": "a" * 64,
                "terms": {"vdw": 1.0},
            }
        ]
    }
    with pytest.raises(sf1b.SF1BContextError):
        sf1b.dry_run_worker_serialization(lambda: nested)

    duplicate = {
        "candidates": [
            {"candidate_id": "a", "proposal_identity_sha256": "a" * 64},
            {"candidate_id": "a", "proposal_identity_sha256": "a" * 64},
        ]
    }
    with pytest.raises(sf1b.SF1BContextError):
        sf1b.dry_run_worker_serialization(lambda: duplicate)

    with pytest.raises(sf1b.SF1BContextError):
        sf1b.dry_run_worker_serialization(
            lambda: payload, expected_candidates=("b", "a")
        )

    empty = {"candidates": []}
    with pytest.raises(sf1b.SF1BContextError):
        sf1b.dry_run_worker_serialization(lambda: empty)

    bad_proposal = {
        "candidates": [{"candidate_id": "a", "proposal_identity_sha256": "short"}]
    }
    with pytest.raises(sf1b.SF1BContextError):
        sf1b.dry_run_worker_serialization(lambda: bad_proposal)

    infinite = {
        "candidates": [
            {"candidate_id": "a", "proposal_identity_sha256": "a" * 64}
        ],
        "x": float("inf"),
    }
    with pytest.raises(sf1b.SF1BContextError):
        sf1b.dry_run_worker_serialization(lambda: infinite)


def test_rdkit_conversion_rejects_missing_conformer_and_empty_record() -> None:
    molecule = Chem.MolFromSmiles("CCO")
    assert molecule is not None
    with pytest.raises(sf1b.SF1BContextError) as excinfo:
        sf1b.rdkit_molecule_to_all_atom_system(
            molecule,
            system_id="x",
            provenance=StructureProvenance(source_format="synthetic"),
        )
    assert excinfo.value.code == sf1b.CONVERSION_MISMATCH
    with pytest.raises(sf1b.SF1BContextError):
        sf1b.rdkit_molecule_to_all_atom_system(
            molecule,
            system_id="",
            provenance=StructureProvenance(source_format="synthetic"),
        )


def test_context_rejects_ligand_system_count_mismatch(
    bound: prep.BoundPreparationSet,
    receptor: prep.ReceptorRecord,
    ligand_systems: dict[str, AllAtomSystem],
    reference_system: tuple[AllAtomSystem, str],
) -> None:
    receptor_system = sf1b.receptor_to_all_atom_system(receptor)
    ref_system, ref_sha = reference_system
    swapped = dict(ligand_systems)
    swapped[bound.candidates[0].candidate_id] = receptor_system
    with pytest.raises(sf1b.SF1BContextError) as excinfo:
        sf1b.build_authenticated_context(
            bound=bound,
            receptor_system=receptor_system,
            ligand_systems=swapped,
            reference_system=ref_system,
            reference_coordinates_sha256=ref_sha,
        )
    assert excinfo.value.code == sf1b.CONVERSION_MISMATCH


def test_context_ligand_system_swap_same_atom_count_is_rejected(
    bound: prep.BoundPreparationSet,
    receptor: prep.ReceptorRecord,
    ligand_systems: dict[str, AllAtomSystem],
    reference_system: tuple[AllAtomSystem, str],
) -> None:
    receptor_system = sf1b.receptor_to_all_atom_system(receptor)
    ref_system, ref_sha = reference_system
    first_id = bound.candidates[0].candidate_id
    second_id = bound.candidates[1].candidate_id
    swapped = dict(ligand_systems)
    swapped[first_id] = ligand_systems[second_id]
    with pytest.raises(sf1b.SF1BContextError) as excinfo:
        sf1b.build_authenticated_context(
            bound=bound,
            receptor_system=receptor_system,
            ligand_systems=swapped,
            reference_system=ref_system,
            reference_coordinates_sha256=ref_sha,
        )
    assert excinfo.value.code == sf1b.CONVERSION_MISMATCH


def test_prepared_ligand_coordinate_tamper_is_rejected(
    prepared: tuple[prep.PreparedLigandRecord, ...],
) -> None:
    record = prepared[0]
    molecule = Chem.Mol(record.molecule)
    conf = molecule.GetConformer(0)
    point = conf.GetAtomPosition(0)
    conf.SetAtomPosition(0, (point.x + 0.5, point.y, point.z))
    tampered = dataclasses.replace(record, molecule=molecule)
    with pytest.raises(prep.PreparationError):
        sf1b.prepared_ligand_to_all_atom_system(tampered)
