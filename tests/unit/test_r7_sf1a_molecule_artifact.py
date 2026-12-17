"""Synthetic unit tests for the R7-SF-1A molecule artifact contract.

No real CASF/PDB/SDF input is opened.  No native scorer, docking, minimization,
or production activation path is touched; every molecule is a small synthetic
RDKit molecule built in memory.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_sf1a_molecule_artifact as art

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
CANDIDATE_ID = "synthetic-1gpk-candidate"
TARGET_ID = "1gpk"
RECEPTOR_SEQUENCE = "GAG"

ARTIFACT_MAPPING_KEYS = {
    "contract",
    "topology_sha256",
    "coordinates_sha256",
    "charge_sha256",
    "identity_sha256",
    "atom_count",
    "bond_count",
    "heavy_atom_count",
    "explicit_hydrogen_count",
    "residue_identity_sha256",
    "file_sha256",
}


def _canonical_json(payload: object) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _canonical_sha(payload: object) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _write_json(path: Path, payload: object) -> None:
    path.write_text(_canonical_json(payload), encoding="utf-8")


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _residue_tuple(info: Any) -> tuple[str, str, int, str, str]:
    return (
        info.GetResidueName(),
        info.GetChainId(),
        info.GetResidueNumber(),
        info.GetInsertionCode(),
        info.GetName(),
    )


def _ensure_complete_pdb_identity(molecule: Any) -> None:
    """Give every receptor atom a residue label, including added Hs."""

    for atom in list(molecule.GetAtoms()):
        if atom.GetPDBResidueInfo() is not None:
            continue
        neighbors = list(atom.GetNeighbors())
        assert len(neighbors) == 1
        parent_info = neighbors[0].GetPDBResidueInfo()
        assert parent_info is not None
        info = Chem.AtomPDBResidueInfo()
        info.SetResidueName(parent_info.GetResidueName())
        info.SetChainId(parent_info.GetChainId())
        info.SetResidueNumber(parent_info.GetResidueNumber())
        info.SetInsertionCode(parent_info.GetInsertionCode())
        info.SetName(f" H{atom.GetIdx():<2d}"[:4])
        atom.SetPDBResidueInfo(info)

    # Move the C-terminal residue to chain B and exercise an insertion code.
    for atom in molecule.GetAtoms():
        info = atom.GetPDBResidueInfo()
        assert info is not None
        if info.GetResidueNumber() != 3:
            continue
        moved = Chem.AtomPDBResidueInfo()
        moved.SetResidueName(info.GetResidueName())
        moved.SetChainId("B")
        moved.SetResidueNumber(3)
        moved.SetInsertionCode("A")
        moved.SetName(info.GetName())
        atom.SetPDBResidueInfo(moved)


@pytest.fixture(scope="module")
def ligand_molecule() -> Any:
    molecule = Chem.AddHs(Chem.MolFromSmiles(SYNTHETIC_LIGAND_SMILES))
    assert AllChem.EmbedMolecule(molecule, randomSeed=20241207) >= 0
    Chem.SanitizeMol(molecule)
    return molecule


@pytest.fixture(scope="module")
def receptor_molecule() -> Any:
    molecule = Chem.AddHs(Chem.MolFromSequence(RECEPTOR_SEQUENCE))
    assert AllChem.EmbedMolecule(
        molecule, randomSeed=42, useRandomCoords=True
    ) >= 0
    Chem.SanitizeMol(molecule)
    _ensure_complete_pdb_identity(molecule)
    return molecule


def _assert_ligand_composition(molecule: Any) -> None:
    counts: dict[str, int] = {}
    for atom in molecule.GetAtoms():
        counts[atom.GetSymbol()] = counts.get(atom.GetSymbol(), 0) + 1
    assert molecule.GetNumAtoms() == 37
    assert counts == {"C": 15, "H": 19, "N": 2, "O": 1}
    assert sum(atom.GetAtomicNum() > 1 for atom in molecule.GetAtoms()) == 18
    assert sum(atom.GetAtomicNum() == 1 for atom in molecule.GetAtoms()) == 19


def _assert_roundtrip_chemistry(before: Any, after: Any) -> None:
    assert after.GetNumAtoms() == before.GetNumAtoms()
    assert after.GetNumBonds() == before.GetNumBonds()
    assert after.GetNumConformers() == before.GetNumConformers()
    for expected, observed in zip(before.GetAtoms(), after.GetAtoms()):
        assert observed.GetIdx() == expected.GetIdx()
        assert observed.GetAtomicNum() == expected.GetAtomicNum()
        assert observed.GetFormalCharge() == expected.GetFormalCharge()
        assert observed.GetIsAromatic() == expected.GetIsAromatic()
        assert str(observed.GetHybridization()) == str(expected.GetHybridization())
        assert str(observed.GetChiralTag()) == str(expected.GetChiralTag())
        assert observed.GetIsotope() == expected.GetIsotope()
        assert observed.GetNoImplicit() == expected.GetNoImplicit()
        assert observed.GetNumExplicitHs() == expected.GetNumExplicitHs()
        assert observed.GetNumRadicalElectrons() == expected.GetNumRadicalElectrons()

    before_bonds = sorted(
        (
            min(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()),
            max(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()),
            str(bond.GetBondType()),
            bool(bond.GetIsAromatic()),
            str(bond.GetStereo()),
            tuple(int(value) for value in bond.GetStereoAtoms()),
        )
        for bond in before.GetBonds()
    )
    after_bonds = sorted(
        (
            min(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()),
            max(bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()),
            str(bond.GetBondType()),
            bool(bond.GetIsAromatic()),
            str(bond.GetStereo()),
            tuple(int(value) for value in bond.GetStereoAtoms()),
        )
        for bond in after.GetBonds()
    )
    assert after_bonds == before_bonds

    before_coords = np.asarray(
        [
            [
                before.GetConformer(0).GetAtomPosition(index).x,
                before.GetConformer(0).GetAtomPosition(index).y,
                before.GetConformer(0).GetAtomPosition(index).z,
            ]
            for index in range(before.GetNumAtoms())
        ],
        dtype=np.float64,
    )
    after_coords = np.asarray(
        [
            [
                after.GetConformer(0).GetAtomPosition(index).x,
                after.GetConformer(0).GetAtomPosition(index).y,
                after.GetConformer(0).GetAtomPosition(index).z,
            ]
            for index in range(after.GetNumAtoms())
        ],
        dtype=np.float64,
    )
    assert before_coords.dtype == after_coords.dtype == np.dtype(np.float64)
    assert before_coords.shape == after_coords.shape
    assert before_coords.tobytes() == after_coords.tobytes()


def _assert_prep_digests_reproduced(before: Any, after: Any) -> None:
    assert prep._topology_sha256(after) == prep._topology_sha256(before)
    assert prep._charge_sha256(
        [atom.GetFormalCharge() for atom in after.GetAtoms()]
    ) == prep._charge_sha256([atom.GetFormalCharge() for atom in before.GetAtoms()])
    assert prep._atom_typing_sha256(after) == prep._atom_typing_sha256(before)
    after_parents = prep._hydrogen_parent_map(after, candidate_id="synthetic")
    before_parents = prep._hydrogen_parent_map(before, candidate_id="synthetic")
    assert after_parents == before_parents
    assert prep._hydrogen_parent_map_sha256(
        after_parents
    ) == prep._hydrogen_parent_map_sha256(before_parents)
    after_positions = prep._positions(after, candidate_id="synthetic")
    before_positions = prep._positions(before, candidate_id="synthetic")
    assert prep._pack_coordinates(after_positions) == prep._pack_coordinates(
        before_positions
    )
    assert prep._coordinates_digest(
        after_positions
    ) == prep._coordinates_digest(before_positions)


def test_ligand_artifact_write_read_roundtrip(
    tmp_path: Path, ligand_molecule: Any
) -> None:
    _assert_ligand_composition(ligand_molecule)
    directory = tmp_path / "ligand"
    written = art.write_ligand_artifact(
        directory, ligand_molecule, candidate_id=CANDIDATE_ID
    )
    assert set(written) == ARTIFACT_MAPPING_KEYS
    assert written["contract"] == art.MOLECULE_ARTIFACT_CONTRACT
    assert written["atom_count"] == 37
    assert written["heavy_atom_count"] == 18
    assert written["explicit_hydrogen_count"] == 19
    assert written["bond_count"] == ligand_molecule.GetNumBonds()
    assert set(written["file_sha256"]) == set(art.ARTIFACT_FILES)
    for key in (
        "topology_sha256",
        "coordinates_sha256",
        "charge_sha256",
        "identity_sha256",
        "residue_identity_sha256",
    ):
        value = written[key]
        assert isinstance(value, str) and len(value) == 64
        assert value == value.lower()
        int(value, 16)
    for value in written["file_sha256"].values():
        assert isinstance(value, str) and len(value) == 64
        assert value == value.lower()
        int(value, 16)

    assert {path.name for path in directory.iterdir()} == set(art.ARTIFACT_FILES)
    coordinates_path = directory / art.COORDINATES_FILE
    coordinates = np.load(coordinates_path, allow_pickle=False)
    assert isinstance(coordinates, np.ndarray)
    assert coordinates.dtype == np.dtype(np.float64)
    assert coordinates.shape == (37, 3)
    assert coordinates.flags.c_contiguous
    assert bool(np.isfinite(coordinates).all())

    record = _load_json(directory / art.RECORD_FILE)
    assert record["contract"] == art.MOLECULE_ARTIFACT_CONTRACT
    assert record["molecule_kind"] == "ligand"
    assert record["id"] == CANDIDATE_ID
    assert record["atom_count"] == 37
    assert record["bond_count"] == written["bond_count"]
    assert record["heavy_atom_count"] == 18
    assert record["explicit_hydrogen_count"] == 19
    assert record["units"] == {
        "length": "angstrom",
        "coordinates_dtype": "float64",
        "coordinates_order": "C",
        "coordinates_shape": [37, 3],
    }
    assert record["digests"] == {
        "topology_sha256": written["topology_sha256"],
        "coordinates_sha256": written["coordinates_sha256"],
        "charge_sha256": written["charge_sha256"],
        "identity_sha256": written["identity_sha256"],
        "residue_identity_sha256": written["residue_identity_sha256"],
    }

    read_molecule, read_mapping = art.read_ligand_artifact(
        directory, candidate_id=CANDIDATE_ID
    )
    assert read_mapping == written
    _assert_roundtrip_chemistry(ligand_molecule, read_molecule)
    _assert_prep_digests_reproduced(ligand_molecule, read_molecule)

    # Ligand residue digest is the documented fixed empty payload.
    empty_residue_sha = _canonical_sha(
        {
            "contract": art.MOLECULE_ARTIFACT_CONTRACT,
            "molecule_kind": "ligand",
            "atoms": [],
        }
    )
    assert written["residue_identity_sha256"] == empty_residue_sha
    assert written["file_sha256"]["topology.json"] == written["topology_sha256"]

    verified = art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert verified == written
    assert (
        art.verify_ligand_artifact(
            directory,
            candidate_id=CANDIDATE_ID,
            expected_topology_sha256=written["topology_sha256"],
            expected_coordinates_sha256=written["coordinates_sha256"],
            expected_charge_sha256=written["charge_sha256"],
        )
        == written
    )


def test_ligand_h_parent_mapping_preserved(tmp_path: Path, ligand_molecule: Any) -> None:
    directory = tmp_path / "ligand"
    art.write_ligand_artifact(directory, ligand_molecule, candidate_id=CANDIDATE_ID)
    topology = _load_json(directory / art.TOPOLOGY_FILE)
    heavy_parent_by_h = {
        atom["index"]: atom["hydrogen_parent_index"]
        for atom in topology["atoms"]
        if atom["atomic_number"] == 1
    }
    assert len(heavy_parent_by_h) == 19
    assert all(parent is not None for parent in heavy_parent_by_h.values())
    expected_pairs = dict(
        prep._hydrogen_parent_map(ligand_molecule, candidate_id=CANDIDATE_ID)
    )
    assert heavy_parent_by_h == expected_pairs

    read_molecule, _ = art.read_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    observed_pairs = {
        atom.GetIdx(): atom.GetNeighbors()[0].GetIdx()
        for atom in read_molecule.GetAtoms()
        if atom.GetAtomicNum() == 1
    }
    assert observed_pairs == expected_pairs
    assert all(
        atom.GetNeighbors()[0].GetAtomicNum() > 1
        for atom in read_molecule.GetAtoms()
        if atom.GetAtomicNum() == 1
    )


def test_receptor_artifact_roundtrip_multiple_residues_chains(
    tmp_path: Path, receptor_molecule: Any
) -> None:
    chain_ids = {
        atom.GetPDBResidueInfo().GetChainId() for atom in receptor_molecule.GetAtoms()
    }
    residue_numbers = {
        atom.GetPDBResidueInfo().GetResidueNumber()
        for atom in receptor_molecule.GetAtoms()
    }
    assert chain_ids == {"A", "B"}
    assert residue_numbers == {1, 2, 3}

    directory = tmp_path / "receptor"
    written = art.write_receptor_artifact(
        directory, receptor_molecule, target_id=TARGET_ID
    )
    assert set(written) == ARTIFACT_MAPPING_KEYS
    assert written["contract"] == art.MOLECULE_ARTIFACT_CONTRACT
    assert written["atom_count"] == receptor_molecule.GetNumAtoms()
    assert written["bond_count"] == receptor_molecule.GetNumBonds()
    expected_h = sum(
        atom.GetAtomicNum() == 1 for atom in receptor_molecule.GetAtoms()
    )
    assert written["explicit_hydrogen_count"] == expected_h
    assert written["heavy_atom_count"] == written["atom_count"] - expected_h

    expected_residue_rows = [
        {
            "index": atom.GetIdx(),
            "residue_name": atom.GetPDBResidueInfo().GetResidueName(),
            "chain_id": atom.GetPDBResidueInfo().GetChainId(),
            "residue_number": atom.GetPDBResidueInfo().GetResidueNumber(),
            "insertion_code": atom.GetPDBResidueInfo().GetInsertionCode(),
            "atom_name": atom.GetPDBResidueInfo().GetName(),
        }
        for atom in receptor_molecule.GetAtoms()
    ]
    expected_residue_sha = _canonical_sha(
        {
            "contract": art.MOLECULE_ARTIFACT_CONTRACT,
            "molecule_kind": "receptor",
            "atoms": expected_residue_rows,
        }
    )
    assert written["residue_identity_sha256"] == expected_residue_sha

    read_molecule, read_mapping = art.read_receptor_artifact(
        directory, target_id=TARGET_ID
    )
    assert read_mapping == written
    _assert_roundtrip_chemistry(receptor_molecule, read_molecule)
    _assert_prep_digests_reproduced(receptor_molecule, read_molecule)

    for before, after in zip(receptor_molecule.GetAtoms(), read_molecule.GetAtoms()):
        assert _residue_tuple(after.GetPDBResidueInfo()) == _residue_tuple(
            before.GetPDBResidueInfo()
        )
        assert after.GetPDBResidueInfo().GetResidueName() in {"GLY", "ALA"}
    assert {
        atom.GetPDBResidueInfo().GetChainId() for atom in read_molecule.GetAtoms()
    } == {"A", "B"}
    assert {
        atom.GetPDBResidueInfo().GetInsertionCode()
        for atom in read_molecule.GetAtoms()
    } == {" ", "A"}
    assert (
        art.verify_receptor_artifact(directory, target_id=TARGET_ID) == written
    )


def test_receptor_requires_residue_identity_for_every_atom(tmp_path: Path) -> None:
    molecule = Chem.AddHs(Chem.MolFromSmiles("CC"))
    assert AllChem.EmbedMolecule(molecule, randomSeed=7) >= 0
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.write_receptor_artifact(tmp_path / "receptor", molecule, target_id=TARGET_ID)
    assert excinfo.value.code == art.ARTIFACT_TOPOLOGY_INVALID


def test_atom_order_permutation_changes_topology_digest(ligand_molecule: Any) -> None:
    original = art.artifact_digest_from_molecule(
        ligand_molecule, molecule_kind="ligand", molecule_id=CANDIDATE_ID
    )
    order = list(range(1, ligand_molecule.GetNumAtoms())) + [0]
    permuted = Chem.RenumberAtoms(ligand_molecule, order)
    assert permuted.GetNumAtoms() == ligand_molecule.GetNumAtoms()
    changed = art.artifact_digest_from_molecule(
        permuted, molecule_kind="ligand", molecule_id=CANDIDATE_ID
    )
    assert changed["topology_sha256"] != original["topology_sha256"]
    assert changed["identity_sha256"] != original["identity_sha256"]
    assert changed["coordinates_sha256"] != original["coordinates_sha256"]
    assert changed["atom_count"] == original["atom_count"]
    assert changed["bond_count"] == original["bond_count"]
    assert changed["heavy_atom_count"] == original["heavy_atom_count"]
    assert changed["explicit_hydrogen_count"] == original["explicit_hydrogen_count"]


def test_coordinate_one_bit_tamper_rejected(
    tmp_path: Path, ligand_molecule: Any
) -> None:
    directory = tmp_path / "ligand"
    art.write_ligand_artifact(directory, ligand_molecule, candidate_id=CANDIDATE_ID)
    path = directory / art.COORDINATES_FILE
    coordinates = np.load(path, allow_pickle=False)
    bits = coordinates.view(np.uint64).copy()
    bits[0, 0] ^= np.uint64(1)
    tampered = bits.view(np.float64)
    assert tampered.tobytes() != coordinates.tobytes()
    assert bool(np.isfinite(tampered).all())
    np.save(path, tampered, allow_pickle=False)

    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_DIGEST_MISMATCH
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.read_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_DIGEST_MISMATCH


def test_bond_order_tamper_rejected(tmp_path: Path, ligand_molecule: Any) -> None:
    directory = tmp_path / "ligand"
    art.write_ligand_artifact(directory, ligand_molecule, candidate_id=CANDIDATE_ID)
    topology_path = directory / art.TOPOLOGY_FILE
    topology = _load_json(topology_path)
    bond = topology["bonds"][0]
    replacement = "DOUBLE" if bond["order"] != "DOUBLE" else "SINGLE"
    bond["order"] = replacement
    _write_json(topology_path, topology)

    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_DIGEST_MISMATCH


def test_formal_charge_tamper_rejected(tmp_path: Path, ligand_molecule: Any) -> None:
    directory = tmp_path / "ligand"
    written = art.write_ligand_artifact(
        directory, ligand_molecule, candidate_id=CANDIDATE_ID
    )
    topology_path = directory / art.TOPOLOGY_FILE
    record_path = directory / art.RECORD_FILE
    topology = _load_json(topology_path)
    charged = next(atom for atom in topology["atoms"] if atom["formal_charge"] != 0)
    charged["formal_charge"] += 1
    _write_json(topology_path, topology)

    # Recompute only the topology digest so the charge-specific digest is the
    # next fail-closed gate rather than the generic topology digest.
    record = _load_json(record_path)
    record["digests"]["topology_sha256"] = _canonical_sha(topology)
    assert record["digests"]["topology_sha256"] != written["topology_sha256"]
    _write_json(record_path, record)

    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_DIGEST_MISMATCH
    assert "formal charge" in str(excinfo.value)


def test_h_parent_tamper_rejected(tmp_path: Path, ligand_molecule: Any) -> None:
    directory = tmp_path / "ligand"
    art.write_ligand_artifact(directory, ligand_molecule, candidate_id=CANDIDATE_ID)
    topology_path = directory / art.TOPOLOGY_FILE
    topology = _load_json(topology_path)
    hydrogen = next(
        atom for atom in topology["atoms"] if atom["atomic_number"] == 1
    )
    heavy_indices = [
        atom["index"]
        for atom in topology["atoms"]
        if atom["atomic_number"] > 1
        and atom["index"] != hydrogen["hydrogen_parent_index"]
    ]
    hydrogen["hydrogen_parent_index"] = heavy_indices[0]
    _write_json(topology_path, topology)

    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_H_PARENT_INVALID


@pytest.mark.parametrize("name", list(art.ARTIFACT_FILES))
def test_missing_artifact_file_rejected(
    tmp_path: Path, ligand_molecule: Any, name: str
) -> None:
    directory = tmp_path / "ligand"
    art.write_ligand_artifact(directory, ligand_molecule, candidate_id=CANDIDATE_ID)
    (directory / name).unlink()
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_FILE_MISSING


def test_malformed_json_and_record_contract_rejected(
    tmp_path: Path, ligand_molecule: Any
) -> None:
    directory = tmp_path / "ligand"
    art.write_ligand_artifact(directory, ligand_molecule, candidate_id=CANDIDATE_ID)
    topology_path = directory / art.TOPOLOGY_FILE
    original_topology = topology_path.read_bytes()
    topology_path.write_bytes(b"{not json")
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_TOPOLOGY_INVALID
    topology_path.write_bytes(original_topology)

    record_path = directory / art.RECORD_FILE
    original_record = record_path.read_bytes()
    record_path.write_bytes(b"{not json")
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_RECORD_INVALID
    record_path.write_bytes(original_record)

    record = _load_json(record_path)
    record["contract"] = "r7-sf1a-molecule-artifact/0.0.0"
    _write_json(record_path, record)
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_CONTRACT_MISMATCH


def test_wrong_id_kind_and_expected_digest_rejected(
    tmp_path: Path, ligand_molecule: Any
) -> None:
    directory = tmp_path / "ligand"
    written = art.write_ligand_artifact(
        directory, ligand_molecule, candidate_id=CANDIDATE_ID
    )
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.read_ligand_artifact(directory, candidate_id="other-candidate")
    assert excinfo.value.code == art.ARTIFACT_ID_MISMATCH
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_receptor_artifact(directory, target_id=TARGET_ID)
    assert excinfo.value.code == art.ARTIFACT_KIND_MISMATCH
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(
            directory,
            candidate_id=CANDIDATE_ID,
            expected_topology_sha256="0" * 64,
        )
    assert excinfo.value.code == art.ARTIFACT_EXPECTED_DIGEST_MISMATCH
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(
            directory,
            candidate_id=CANDIDATE_ID,
            expected_charge_sha256=written["charge_sha256"].upper(),
        )
    assert excinfo.value.code == art.ARTIFACT_EXPECTED_DIGEST_MISMATCH


def test_coordinate_dtype_shape_and_nonfinite_rejected(
    tmp_path: Path, ligand_molecule: Any
) -> None:
    directory = tmp_path / "ligand"
    art.write_ligand_artifact(directory, ligand_molecule, candidate_id=CANDIDATE_ID)
    path = directory / art.COORDINATES_FILE
    coordinates = np.load(path, allow_pickle=False)

    np.save(path, coordinates.astype(np.float32), allow_pickle=False)
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_COORDINATES_INVALID

    np.save(path, coordinates[:, :2], allow_pickle=False)
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_COORDINATES_INVALID

    np.save(
        path, np.asfortranarray(coordinates), allow_pickle=False
    )
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_COORDINATES_INVALID

    nonfinite = coordinates.copy()
    nonfinite[0, 0] = np.nan
    np.save(path, nonfinite, allow_pickle=False)
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_NONFINITE_COORDINATE

    nonfinite[0, 0] = np.inf
    np.save(path, nonfinite, allow_pickle=False)
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_NONFINITE_COORDINATE


def test_topology_atom_order_mismatch_rejected(
    tmp_path: Path, ligand_molecule: Any
) -> None:
    directory = tmp_path / "ligand"
    art.write_ligand_artifact(directory, ligand_molecule, candidate_id=CANDIDATE_ID)
    topology_path = directory / art.TOPOLOGY_FILE
    topology = _load_json(topology_path)
    topology["atoms"][0], topology["atoms"][1] = (
        topology["atoms"][1],
        topology["atoms"][0],
    )
    _write_json(topology_path, topology)
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_TOPOLOGY_INVALID


def test_writer_rejects_missing_conformer_and_nonfinite(
    tmp_path: Path, ligand_molecule: Any
) -> None:
    no_conformer = Chem.Mol(ligand_molecule)
    no_conformer.RemoveAllConformers()
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.write_ligand_artifact(
            tmp_path / "no-conformer", no_conformer, candidate_id=CANDIDATE_ID
        )
    assert excinfo.value.code == art.ARTIFACT_COORDINATES_INVALID

    nonfinite = Chem.Mol(ligand_molecule)
    point = nonfinite.GetConformer(0).GetAtomPosition(0)
    point.x = float("nan")
    nonfinite.GetConformer(0).SetAtomPosition(0, point)
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.write_ligand_artifact(
            tmp_path / "nonfinite", nonfinite, candidate_id=CANDIDATE_ID
        )
    assert excinfo.value.code == art.ARTIFACT_NONFINITE_COORDINATE


def test_source_record_preserved_but_outside_identity_digest(
    tmp_path: Path, ligand_molecule: Any
) -> None:
    source = {
        "candidate_id": CANDIDATE_ID,
        "stage": "sf1a",
        "nested": {"b": 2, "a": 1},
    }
    with_source = tmp_path / "with-source"
    plain = tmp_path / "plain"
    written_with = art.write_ligand_artifact(
        with_source,
        ligand_molecule,
        candidate_id=CANDIDATE_ID,
        source_record=source,
    )
    written_plain = art.write_ligand_artifact(
        plain, ligand_molecule, candidate_id=CANDIDATE_ID
    )
    record = _load_json(with_source / art.RECORD_FILE)
    assert record["source_record"] == source
    assert record["source_record_sha256"] == _canonical_sha(source)
    for key in (
        "topology_sha256",
        "coordinates_sha256",
        "charge_sha256",
        "identity_sha256",
        "residue_identity_sha256",
    ):
        assert written_with[key] == written_plain[key]
    assert (
        written_with["file_sha256"]["record.json"]
        != written_plain["file_sha256"]["record.json"]
    )

    # Editing the caller-owned blob without updating its recorded digest fails.
    record["source_record"]["nested"]["a"] = 99
    _write_json(with_source / art.RECORD_FILE, record)
    with pytest.raises(art.MoleculeArtifactError) as excinfo:
        art.verify_ligand_artifact(with_source, candidate_id=CANDIDATE_ID)
    assert excinfo.value.code == art.ARTIFACT_SOURCE_RECORD_INVALID


def test_write_returns_verified_mapping_after_record_rewrite(
    tmp_path: Path, ligand_molecule: Any
) -> None:
    directory = tmp_path / "ligand"
    written = art.write_ligand_artifact(
        directory, ligand_molecule, candidate_id=CANDIDATE_ID
    )
    record_path = directory / art.RECORD_FILE
    record = _load_json(record_path)
    record["caller_note"] = "extra top-level keys are tolerated"
    _write_json(record_path, record)
    verified = art.verify_ligand_artifact(directory, candidate_id=CANDIDATE_ID)
    assert verified["identity_sha256"] == written["identity_sha256"]
    assert verified["file_sha256"]["record.json"] != written["file_sha256"][
        "record.json"
    ]
    assert verified["file_sha256"]["record.json"] == hashlib.sha256(
        record_path.read_bytes()
    ).hexdigest()
