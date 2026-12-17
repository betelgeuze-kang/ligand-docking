"""Independent Wave-10 QA: artifact round-trip, identity binding, tamper rejection.

No real CASF file or scorer is involved.  All molecules/coordinates are
synthetic; tampering happens only in ``tmp_path`` copies.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import torch

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_sf1a_molecule_artifact as artifacts
from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b
from betelgeuze_engine_v2.molecular.models import AllAtomSystem, Atom

from .r7_wave10_independent_fixtures import (
    CANDIDATE_IDS,
    make_prepared_inputs,
    recompute_artifact_internal_digests,
    sha256_file,
    system_payload,
)


@pytest.fixture(scope="module")
def inputs() -> dict[str, Any]:
    return make_prepared_inputs()


def _assert_schema_roundtrip(record: Any) -> None:
    """Prepared-ligand dataclass fields survive artifact/topology round-trip."""

    paths = ("heavy_atom_order", "atom_order", "source_atom_order")
    for field in paths:
        assert isinstance(getattr(record, field), tuple)
    assert isinstance(record.hydrogen_parent_map, tuple)


def _atom_signature(molecule: Any) -> list[tuple[Any, ...]]:
    rows = []
    for atom in molecule.GetAtoms():
        rows.append(
            (
                atom.GetIdx(),
                atom.GetAtomicNum(),
                atom.GetFormalCharge(),
                atom.GetIsAromatic(),
                str(atom.GetHybridization()),
                int(atom.GetChiralTag()),
                atom.GetIsotope(),
                bool(atom.GetNoImplicit()),
                atom.GetNumExplicitHs(),
                atom.GetNumRadicalElectrons(),
                atom.GetPDBResidueInfo() is not None,
            )
        )
    return rows


def _bond_signature(molecule: Any) -> dict[tuple[int, int], tuple[Any, ...]]:
    rows = {}
    for bond in molecule.GetBonds():
        begin, end = sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()))
        rows[(begin, end)] = (
            bond.GetBondTypeAsDouble(),
            bool(bond.GetIsAromatic()),
            str(bond.GetStereo()),
            tuple(int(index) for index in bond.GetStereoAtoms()),
        )
    return rows


def _residue_signature(molecule: Any) -> list[tuple[str, str, int, str, str]]:
    rows = []
    for atom in molecule.GetAtoms():
        info = atom.GetPDBResidueInfo()
        assert info is not None
        rows.append(
            (
                str(info.GetResidueName()),
                str(info.GetChainId()),
                int(info.GetResidueNumber()),
                str(info.GetInsertionCode()),
                str(info.GetName()),
            )
        )
    return rows


def _positions(molecule: Any) -> np.ndarray:
    conformer = molecule.GetConformer(0)
    return np.array(
        [
            [
                conformer.GetAtomPosition(index).x,
                conformer.GetAtomPosition(index).y,
                conformer.GetAtomPosition(index).z,
            ]
            for index in range(molecule.GetNumAtoms())
        ],
        dtype=np.float64,
    )


def test_ligand_artifact_roundtrip_preserves_prepared_chemistry_and_system(
    inputs: dict[str, Any], tmp_path: Path
) -> None:
    for candidate_id, record in inputs["prepared_records"].items():
        directory = tmp_path / "ligands" / candidate_id
        written = artifacts.write_ligand_artifact(
            directory,
            record.molecule,
            candidate_id=candidate_id,
            source_record=record.to_dict(),
        )
        assert written["contract"] == artifacts.MOLECULE_ARTIFACT_CONTRACT
        assert set(written["file_sha256"]) == {
            "topology.json",
            "coordinates.npy",
            "record.json",
        }
        assert written["file_sha256"] == {
            name: sha256_file(directory / name) for name in written["file_sha256"]
        }
        assert written["atom_count"] == record.atom_count
        assert written["explicit_hydrogen_count"] == record.hydrogen_count
        read_molecule, read_mapping = artifacts.read_ligand_artifact(
            directory, candidate_id=candidate_id
        )
        assert read_mapping == written

        original = record.molecule
        assert read_molecule.GetNumAtoms() == original.GetNumAtoms()
        assert _atom_signature(read_molecule) == _atom_signature(original)
        assert _bond_signature(read_molecule) == _bond_signature(original)
        assert np.array_equal(_positions(read_molecule), _positions(original))

        # Explicit H parent mapping is preserved exactly, including graph edges.
        expected_parents = dict(record.hydrogen_parent_map)
        for atom in read_molecule.GetAtoms():
            if atom.GetAtomicNum() != 1:
                continue
            neighbours = [neighbor.GetIdx() for neighbor in atom.GetNeighbors()]
            assert neighbours == [expected_parents[atom.GetIdx()]]

        # Reconstruct the prepared record from the artifact's source record.
        payload = json.loads((directory / "record.json").read_text(encoding="utf-8"))
        reconstructed = prep.PreparedLigandRecord.from_dict(
            payload["source_record"], molecule=read_molecule
        )
        assert reconstructed.to_dict() == record.to_dict()
        _assert_schema_roundtrip(reconstructed)
        prep.verify_prepared_ligand(reconstructed)

        original_system = sf1b.prepared_ligand_to_all_atom_system(record)
        reconstructed_system = sf1b.prepared_ligand_to_all_atom_system(reconstructed)
        assert system_payload(reconstructed_system) == system_payload(original_system)
        assert reconstructed_system.system_id == original_system.system_id
        assert reconstructed_system.atom_count == reconstructed.atom_count
        assert len(reconstructed_system.atoms) == record.atom_count
        assert len(reconstructed_system.bonds) == len(original_system.bonds)
        assert tuple(
            tuple(
                (atom.index, atom.element, atom.formal_charge) for atom in system.atoms
            )
            for system in (original_system, reconstructed_system)
        )[0] == tuple(
            (index, symbol, record.formal_charges[index])
            for index, symbol in enumerate(record.atom_order)
        )
        assert (
            tuple(atom.formal_charge for atom in reconstructed_system.atoms)
            == record.formal_charges
        )
        assert (
            sf1b._system_topology_sha256(reconstructed_system) == record.topology_sha256
        )
        assert sf1b._system_charge_sha256(reconstructed_system) == record.charge_sha256
        assert (
            prep._coordinates_digest(sf1b._system_positions(reconstructed_system))
            == record.prepared_coordinate_sha256
        )
        assert reconstructed_system.provenance.source_id == candidate_id
        assert (
            reconstructed_system.provenance.source_sha256
            == record.prepared_coordinate_sha256
        )


def test_receptor_artifact_roundtrip_preserves_residue_identity_and_system(
    inputs: dict[str, Any], tmp_path: Path
) -> None:
    record = inputs["receptor_record"]
    directory = tmp_path / "receptor"
    written = artifacts.write_receptor_artifact(
        directory,
        record.molecule,
        target_id=record.target_id,
        source_record=record.to_dict(),
    )
    assert written["file_sha256"] == {
        name: sha256_file(directory / name) for name in written["file_sha256"]
    }
    read_molecule, read_mapping = artifacts.read_receptor_artifact(
        directory, target_id=record.target_id
    )
    assert read_mapping == written
    original = record.molecule
    assert read_molecule.GetNumAtoms() == record.receptor_atom_count
    assert (
        tuple(atom.GetSymbol() for atom in read_molecule.GetAtoms())
        == record.receptor_atom_order
    )
    assert _atom_signature(read_molecule) == _atom_signature(original)
    assert _bond_signature(read_molecule) == _bond_signature(original)
    assert _residue_signature(read_molecule) == _residue_signature(original)
    assert np.array_equal(_positions(read_molecule), _positions(original))

    # Re-preparing the reconstructed molecule must reproduce the same receptor
    # record digest and the same SF-1B AllAtomSystem identity.
    rebuilt_record = prep.prepare_common_receptor(
        prep.ReceptorInput(
            target_id=record.target_id,
            molecule=read_molecule,
            pocket_atom_indices=record.pocket_atom_indices,
        )
    )
    assert rebuilt_record.receptor_topology_sha256 == record.receptor_topology_sha256
    assert (
        rebuilt_record.receptor_coordinates_sha256 == record.receptor_coordinates_sha256
    )
    assert rebuilt_record.receptor_atom_order == record.receptor_atom_order
    original_system = sf1b.receptor_to_all_atom_system(record)
    rebuilt_system = sf1b.receptor_to_all_atom_system(rebuilt_record)
    assert system_payload(rebuilt_system) == system_payload(original_system)
    assert (
        original_system.provenance.source_sha256 == record.receptor_coordinates_sha256
    )


def test_context_binds_prepared_records_and_common_reference_coordinates(
    inputs: dict[str, Any],
) -> None:
    context = sf1b.build_authenticated_context(
        bound=inputs["bound"],
        receptor_system=inputs["receptor_system"],
        ligand_systems=inputs["ligand_systems"],
        reference_system=inputs["reference_system"],
        reference_coordinates_sha256=inputs["reference_sha"],
    )
    assert context.contract == sf1b.CONTEXT_CONTRACT
    assert context.bound_set_digest_sha256 == inputs["bound"].digest_sha256
    assert context.reference_sha256 == inputs["bound"].common_target.reference_sha256
    assert context.reference_coordinates_sha256 == inputs["reference_sha"]
    assert context.reference_coordinates_sha256 == prep._coordinates_digest(
        sf1b._system_positions(inputs["reference_system"])
    )
    assert context.reference_identity_sha256 == sf1b.canonical_system_sha256(
        inputs["reference_system"]
    )
    assert context.receptor_identity_sha256 == sf1b.canonical_system_sha256(
        inputs["receptor_system"]
    )
    assert context.receptor_system_sha256 == (
        inputs["receptor_record"].receptor_system_sha256
    )
    assert context.receptor_coordinates_sha256 == (
        inputs["receptor_record"].receptor_coordinates_sha256
    )
    assert context.pocket_definition_sha256 == (
        inputs["receptor_record"].pocket_definition_sha256
    )
    # Candidate bindings are exactly the prepared topology/charge digests in
    # approved candidate order; ligand AllAtomSystem identities are all bound.
    expected_bindings = tuple(
        (
            candidate_id,
            inputs["prepared_records"][candidate_id].topology_sha256,
            inputs["prepared_records"][candidate_id].charge_sha256,
        )
        for candidate_id in CANDIDATE_IDS
    )
    assert context.candidate_bindings == expected_bindings
    assert (
        tuple(candidate_id for candidate_id, _ in context.ligand_system_sha256)
        == CANDIDATE_IDS
    )
    for candidate_id, identity_sha in context.ligand_system_sha256:
        assert identity_sha == sf1b.canonical_system_sha256(
            inputs["ligand_systems"][candidate_id]
        )
    # The artifact digest commits to every field, so a changed reference
    # coordinate digest changes the authenticated context artifact.
    other_reference, other_sha = _other_reference(inputs)
    assert other_sha != inputs["reference_sha"]
    other_context = sf1b.build_authenticated_context(
        bound=inputs["bound"],
        receptor_system=inputs["receptor_system"],
        ligand_systems=inputs["ligand_systems"],
        reference_system=other_reference,
        reference_coordinates_sha256=other_sha,
    )
    assert other_context.reference_coordinates_sha256 == other_sha
    assert other_context.artifact_sha256 != context.artifact_sha256
    assert other_context.reference_identity_sha256 != context.reference_identity_sha256


def _other_reference(inputs: dict[str, Any]) -> tuple[AllAtomSystem, str]:
    from .r7_wave10_independent_fixtures import make_reference_system

    return make_reference_system(inputs["reference_record"], seed=32)


def _assert_context_rejected(inputs: dict[str, Any], **overrides: Any) -> None:
    arguments = {
        "bound": inputs["bound"],
        "receptor_system": inputs["receptor_system"],
        "ligand_systems": dict(inputs["ligand_systems"]),
        "reference_system": inputs["reference_system"],
        "reference_coordinates_sha256": inputs["reference_sha"],
    }
    arguments.update(overrides)
    with pytest.raises(sf1b.SF1BContextError) as excinfo:
        sf1b.build_authenticated_context(**arguments)
    assert excinfo.value.code in {
        sf1b.CONVERSION_MISMATCH,
        sf1b.BINDING_MISMATCH,
    }


def test_same_atom_count_ligand_replacement_is_rejected(inputs: dict[str, Any]) -> None:
    """A same-count, same-shape ligand from another candidate must fail."""

    candidate_id = CANDIDATE_IDS[0]
    other_id = CANDIDATE_IDS[1]
    swapped = dict(inputs["ligand_systems"])
    assert (
        swapped[candidate_id].atom_count
        == inputs["ligand_systems"][other_id].atom_count
    )
    swapped[candidate_id] = inputs["ligand_systems"][other_id]
    _assert_context_rejected(inputs, ligand_systems=swapped)

    # A conformer swap of the correct candidate (same topology/charge/order,
    # same atom count, different coordinates) is also rejected.
    changed = dict(inputs["ligand_systems"])
    system = changed[candidate_id]
    moved = torch.tensor(system.coordinates, dtype=torch.float64)
    moved[0, 0, 0] += 0.001
    changed[candidate_id] = dataclasses.replace(system, coordinates=moved)
    assert changed[candidate_id].atom_count == system.atom_count
    _assert_context_rejected(inputs, ligand_systems=changed)

    # Changing only provenance source_id while keeping everything else equal
    # (the same atom-count system relabeled) is rejected.
    relabelled = dict(inputs["ligand_systems"])
    provenance = dataclasses.replace(system.provenance, source_id=other_id)
    relabelled[candidate_id] = dataclasses.replace(system, provenance=provenance)
    _assert_context_rejected(inputs, ligand_systems=relabelled)

    # Atom-order permutation with identical atom count and charge multiset.
    permuted = dict(inputs["ligand_systems"])
    permuted[candidate_id] = _permute_first_two_atoms(system)
    assert permuted[candidate_id].atom_count == system.atom_count
    assert sorted(
        atom.formal_charge for atom in permuted[candidate_id].atoms
    ) == sorted(atom.formal_charge for atom in system.atoms)
    _assert_context_rejected(inputs, ligand_systems=permuted)


def _permute_first_two_atoms(system: AllAtomSystem) -> AllAtomSystem:
    """Swap atoms 0/1 in an AllAtomSystem, preserving the old identities."""

    first, second = system.atoms[0], system.atoms[1]
    atoms = (
        dataclasses.replace(second, index=0),
        dataclasses.replace(first, index=1),
        *system.atoms[2:],
    )
    coordinates = torch.tensor(system.coordinates, dtype=torch.float64)
    coordinates[0, 0, :] = system.coordinates[0, 1, :]
    coordinates[0, 1, :] = system.coordinates[0, 0, :]
    return dataclasses.replace(system, atoms=atoms, coordinates=coordinates)


def test_same_atom_count_receptor_replacement_is_rejected(
    inputs: dict[str, Any],
) -> None:
    from .r7_wave10_independent_fixtures import make_receptor_record

    shifted_record = make_receptor_record(seed_shift=0.5)
    shifted_system = sf1b.receptor_to_all_atom_system(shifted_record)
    assert shifted_system.atom_count == inputs["receptor_system"].atom_count
    assert tuple(atom.element for atom in shifted_system.atoms) == tuple(
        atom.element for atom in inputs["receptor_system"].atoms
    )
    _assert_context_rejected(inputs, receptor_system=shifted_system)

    # An atom-order permutation with the same atom count is rejected.
    receptor = inputs["receptor_system"]
    first, second = receptor.atoms[0], receptor.atoms[1]
    atoms = list(receptor.atoms)
    atoms[0] = dataclasses.replace(
        first, element=second.element, atomic_number=second.atomic_number
    )
    atoms[1] = dataclasses.replace(
        second, element=first.element, atomic_number=first.atomic_number
    )
    permuted = dataclasses.replace(receptor, atoms=tuple(atoms))
    _assert_context_rejected(inputs, receptor_system=permuted)

    # A different provenance source identity is rejected.
    wrong_provenance = dataclasses.replace(
        receptor.provenance, source_id="other-target"
    )
    _assert_context_rejected(
        inputs,
        receptor_system=dataclasses.replace(receptor, provenance=wrong_provenance),
    )


def test_reference_coordinate_change_is_rejected(inputs: dict[str, Any]) -> None:
    # Supplier claims the original reference sha but supplies different
    # coordinates => rejected.
    other_reference, other_sha = _other_reference(inputs)
    assert other_sha != inputs["reference_sha"]
    _assert_context_rejected(inputs, reference_system=other_reference)

    # Supplier changes the claimed sha to match different reference coords but
    # leaves the reference system's provenance at the old sha => rejected.
    changed_provenance = dataclasses.replace(
        inputs["reference_system"].provenance, source_sha256=other_sha
    )
    _assert_context_rejected(
        inputs,
        reference_system=dataclasses.replace(
            inputs["reference_system"], provenance=changed_provenance
        ),
        reference_coordinates_sha256=inputs["reference_sha"],
    )

    # Wrong reference ligand key is rejected even with matching coordinates.
    wrong_key = dataclasses.replace(
        inputs["reference_system"].provenance, source_id="OTHER:LIG:1 "
    )
    _assert_context_rejected(
        inputs,
        reference_system=dataclasses.replace(
            inputs["reference_system"], provenance=wrong_key
        ),
    )

    # A reference with a different (bit-flipped) coordinate digest passed
    # alongside its correct digest: the claim no longer matches the common
    # target's provenance and must fail when bound to the record sha.
    _assert_context_rejected(
        inputs,
        reference_system=other_reference,
        reference_coordinates_sha256=inputs["reference_sha"],
    )
    _assert_context_rejected(
        inputs,
        reference_system=inputs["reference_system"],
        reference_coordinates_sha256=other_sha,
    )


def test_atom_count_difference_and_missing_ligand_are_rejected(
    inputs: dict[str, Any],
) -> None:
    candidate_id = CANDIDATE_IDS[0]
    system = inputs["ligand_systems"][candidate_id]
    extra_atom = Atom(
        index=system.atom_count,
        name=" H99",
        element="H",
        atomic_number=1,
        residue_index=0,
        formal_charge=0,
        aromatic=False,
    )
    bigger = dataclasses.replace(
        system,
        atoms=system.atoms + (extra_atom,),
        coordinates=torch.cat(
            [system.coordinates, system.coordinates[:, :1, :]], dim=1
        ),
    )
    changed = dict(inputs["ligand_systems"])
    changed[candidate_id] = bigger
    _assert_context_rejected(inputs, ligand_systems=changed)

    missing = dict(inputs["ligand_systems"])
    del missing[candidate_id]
    _assert_context_rejected(inputs, ligand_systems=missing)

    extra = dict(inputs["ligand_systems"])
    extra["1gpk_999"] = system
    _assert_context_rejected(inputs, ligand_systems=extra)


# ---------------------------------------------------------------------------
# Artifact-level tamper matrix (raw and digest-consistent where relevant)
# ---------------------------------------------------------------------------


def _clone_artifact(source: Path, destination: Path) -> Path:
    shutil.copytree(source, destination)
    return destination


def _ligand_artifact(inputs: dict[str, Any], tmp_path: Path) -> tuple[Path, Any]:
    candidate_id = CANDIDATE_IDS[0]
    record = inputs["prepared_records"][candidate_id]
    directory = tmp_path / "base-ligand"
    artifacts.write_ligand_artifact(
        directory,
        record.molecule,
        candidate_id=candidate_id,
        source_record=record.to_dict(),
    )
    return directory, record


def _verify_ligand_rejected(directory: Path, candidate_id: str) -> None:
    with pytest.raises(artifacts.MoleculeArtifactError):
        artifacts.read_ligand_artifact(directory, candidate_id=candidate_id)
    with pytest.raises(artifacts.MoleculeArtifactError):
        artifacts.verify_ligand_artifact(directory, candidate_id=candidate_id)


def test_one_bit_coordinate_tamper_is_rejected(
    inputs: dict[str, Any], tmp_path: Path
) -> None:
    base, record = _ligand_artifact(inputs, tmp_path)
    directory = _clone_artifact(base, tmp_path / "tampered-coordinate")
    coordinates = np.load(directory / "coordinates.npy", allow_pickle=False)
    coordinates.view(np.uint64)[0, 0] ^= np.uint64(1)
    np.save(directory / "coordinates.npy", coordinates, allow_pickle=False)
    _verify_ligand_rejected(directory, record.candidate_id)

    # Even if the attacker rebuilds only the artifact's internal coordinate /
    # identity digests, the unchanged source_record prepared-coordinate digest
    # no longer matches the reconstructed molecule.
    stealth = _clone_artifact(base, tmp_path / "stealth-coordinate")
    coordinates = np.load(stealth / "coordinates.npy", allow_pickle=False)
    coordinates[0, 0] += 0.000001
    np.save(stealth / "coordinates.npy", coordinates, allow_pickle=False)
    recomputed = recompute_artifact_internal_digests(
        stealth,
        molecule_kind="ligand",
        molecule_id=record.candidate_id,
    )
    read_molecule, read_mapping = artifacts.read_ligand_artifact(
        stealth, candidate_id=record.candidate_id
    )
    assert read_mapping["coordinates_sha256"] == recomputed["coordinates_sha256"]
    payload = json.loads((stealth / "record.json").read_text(encoding="utf-8"))
    reconstructed = prep.PreparedLigandRecord.from_dict(
        payload["source_record"], molecule=read_molecule
    )
    # The SF-1B conversion recomputes the prepared record digest from the
    # molecule and must reject the stale source-record claim.
    with pytest.raises(prep.PreparationError):
        prep.verify_prepared_ligand(reconstructed)
    with pytest.raises((prep.PreparationError, sf1b.SF1BContextError)):
        sf1b.prepared_ligand_to_all_atom_system(reconstructed)


def test_bond_order_tamper_is_rejected(inputs: dict[str, Any], tmp_path: Path) -> None:
    base, record = _ligand_artifact(inputs, tmp_path)
    directory = _clone_artifact(base, tmp_path / "bond")
    topology_path = directory / "topology.json"
    topology = json.loads(topology_path.read_text(encoding="utf-8"))
    changed = False
    for bond in topology["bonds"]:
        if bond["order"] == "SINGLE" and not bond["aromatic"]:
            bond["order"] = "DOUBLE"
            changed = True
            break
    assert changed
    topology_path.write_text(
        json.dumps(topology, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )
    _verify_ligand_rejected(directory, record.candidate_id)

    # Digest-consistent bond-order tamper still disagrees with source_record
    # topology digest during SF-1B reconstruction.
    stealth = _clone_artifact(base, tmp_path / "bond-stealth")
    topology_path = stealth / "topology.json"
    topology = json.loads(topology_path.read_text(encoding="utf-8"))
    for bond in topology["bonds"]:
        if bond["order"] == "SINGLE" and not bond["aromatic"]:
            bond["order"] = "DOUBLE"
            break
    topology_path.write_text(
        json.dumps(topology, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )
    recompute_artifact_internal_digests(
        stealth, molecule_kind="ligand", molecule_id=record.candidate_id
    )
    read_molecule, _ = artifacts.read_ligand_artifact(
        stealth, candidate_id=record.candidate_id
    )
    payload = json.loads((stealth / "record.json").read_text(encoding="utf-8"))
    reconstructed = prep.PreparedLigandRecord.from_dict(
        payload["source_record"], molecule=read_molecule
    )
    with pytest.raises(prep.PreparationError):
        prep.verify_prepared_ligand(reconstructed)


def test_formal_charge_tamper_is_rejected(
    inputs: dict[str, Any], tmp_path: Path
) -> None:
    base, record = _ligand_artifact(inputs, tmp_path)
    directory = _clone_artifact(base, tmp_path / "charge")
    topology_path = directory / "topology.json"
    topology = json.loads(topology_path.read_text(encoding="utf-8"))
    target_index = None
    for atom in topology["atoms"]:
        if atom["atomic_number"] == 7:
            atom["formal_charge"] += 1
            target_index = atom["index"]
            break
    assert target_index is not None
    topology_path.write_text(
        json.dumps(topology, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )
    _verify_ligand_rejected(directory, record.candidate_id)
    with pytest.raises(artifacts.MoleculeArtifactError) as excinfo:
        artifacts.verify_ligand_artifact(directory, candidate_id=record.candidate_id)
    assert excinfo.value.code in {
        "ARTIFACT_DIGEST_MISMATCH",
        "ARTIFACT_EXPECTED_DIGEST_MISMATCH",
    }

    # Digest-consistent charge tamper: the reconstructed molecule's computed
    # formal-charge digest disagrees with source_record charge_sha256.
    stealth = _clone_artifact(base, tmp_path / "charge-stealth")
    topology_path = stealth / "topology.json"
    topology = json.loads(topology_path.read_text(encoding="utf-8"))
    for atom in topology["atoms"]:
        if atom["atomic_number"] == 7:
            atom["formal_charge"] += 1
            break
    topology_path.write_text(
        json.dumps(topology, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )
    recompute_artifact_internal_digests(
        stealth, molecule_kind="ligand", molecule_id=record.candidate_id
    )
    read_molecule, _ = artifacts.read_ligand_artifact(
        stealth, candidate_id=record.candidate_id
    )
    payload = json.loads((stealth / "record.json").read_text(encoding="utf-8"))
    reconstructed = prep.PreparedLigandRecord.from_dict(
        payload["source_record"], molecule=read_molecule
    )
    with pytest.raises(prep.PreparationError):
        prep.verify_prepared_ligand(reconstructed)


def test_h_parent_mapping_tamper_is_rejected(
    inputs: dict[str, Any], tmp_path: Path
) -> None:
    base, record = _ligand_artifact(inputs, tmp_path)
    directory = _clone_artifact(base, tmp_path / "h-parent")
    topology_path = directory / "topology.json"
    topology = json.loads(topology_path.read_text(encoding="utf-8"))
    parent_map = dict(record.hydrogen_parent_map)
    hydrogen = None
    for atom in topology["atoms"]:
        if atom["atomic_number"] == 1:
            old_parent = atom["hydrogen_parent_index"]
            # Pick a different heavy atom (if this H has only one heavy
            # neighbour, the parent graph check must catch the mismatch).
            heavy_indices = [
                candidate["index"]
                for candidate in topology["atoms"]
                if candidate["atomic_number"] > 1
            ]
            atom["hydrogen_parent_index"] = next(
                index for index in heavy_indices if index != old_parent
            )
            hydrogen = atom["index"]
            break
    assert (
        hydrogen is not None
        and parent_map[hydrogen] != topology["atoms"][hydrogen]["hydrogen_parent_index"]
    )
    topology_path.write_text(
        json.dumps(topology, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )
    _verify_ligand_rejected(directory, record.candidate_id)
    # The raw topology mutation must also be rejected by source-record
    # reconstruction even if internal digests are recomputed.
    stealth = _clone_artifact(base, tmp_path / "h-parent-stealth")
    topology_path = stealth / "topology.json"
    topology = json.loads(topology_path.read_text(encoding="utf-8"))
    for atom in topology["atoms"]:
        if atom["atomic_number"] == 1:
            old_parent = atom["hydrogen_parent_index"]
            heavy_indices = [
                candidate["index"]
                for candidate in topology["atoms"]
                if candidate["atomic_number"] > 1
            ]
            atom["hydrogen_parent_index"] = next(
                index for index in heavy_indices if index != old_parent
            )
            break
    topology_path.write_text(
        json.dumps(topology, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )
    recompute_artifact_internal_digests(
        stealth, molecule_kind="ligand", molecule_id=record.candidate_id
    )
    with pytest.raises(artifacts.MoleculeArtifactError):
        artifacts.read_ligand_artifact(stealth, candidate_id=record.candidate_id)


def test_receptor_artifact_tamper_is_rejected(
    inputs: dict[str, Any], tmp_path: Path
) -> None:
    record = inputs["receptor_record"]
    base = tmp_path / "base-receptor"
    artifacts.write_receptor_artifact(
        base,
        record.molecule,
        target_id=record.target_id,
        source_record=record.to_dict(),
    )
    coordinate_dir = _clone_artifact(base, tmp_path / "receptor-coord")
    coordinates = np.load(coordinate_dir / "coordinates.npy", allow_pickle=False)
    coordinates[0, 0] += 1e-6
    np.save(coordinate_dir / "coordinates.npy", coordinates, allow_pickle=False)
    with pytest.raises(artifacts.MoleculeArtifactError):
        artifacts.read_receptor_artifact(coordinate_dir, target_id=record.target_id)

    residue_dir = _clone_artifact(base, tmp_path / "receptor-residue")
    topology_path = residue_dir / "topology.json"
    topology = json.loads(topology_path.read_text(encoding="utf-8"))
    topology["atoms"][0]["residue_identity"]["residue_name"] = "ALA"
    topology_path.write_text(
        json.dumps(topology, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )
    with pytest.raises(artifacts.MoleculeArtifactError):
        artifacts.read_receptor_artifact(residue_dir, target_id=record.target_id)
