#!/usr/bin/env python3
"""Synthetic verification for the Wave 10 R7-SF-1A molecule artifact contract.

Scope: synthetic RDKit molecules built in memory only.  This script never opens
CASF/PDB/SDF inputs, never calls a native scorer or evaluator, and never runs
docking or minimization.  It writes a temporary artifact directory, verifies
round-trip identity, runs tamper-rejection probes, and writes its deterministic
JSON report next to this file.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from rdkit import Chem
from rdkit.Chem import AllChem

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from betelgeuze_engine_v2.docking import r7_sf1a_molecule_artifact as art  # noqa: E402

VERIFICATION_CONTRACT = "r7-sf1a-molecule-serialization-w10-verification/1.0.0"
REPORT_NAME = "molecule-serialization-verification.json"
LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
CANDIDATE_ID = "synthetic-1gpk-candidate"
TARGET_ID = "1gpk"
RECEPTOR_SEQUENCE = "GAG"
MAPPING_KEYS = {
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


def _sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ligand() -> Any:
    molecule = Chem.AddHs(Chem.MolFromSmiles(LIGAND_SMILES))
    assert AllChem.EmbedMolecule(molecule, randomSeed=20241207) >= 0
    Chem.SanitizeMol(molecule)
    return molecule


def _ensure_complete_pdb_identity(molecule: Any) -> None:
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


def _receptor() -> Any:
    molecule = Chem.AddHs(Chem.MolFromSequence(RECEPTOR_SEQUENCE))
    assert AllChem.EmbedMolecule(
        molecule, randomSeed=42, useRandomCoords=True
    ) >= 0
    Chem.SanitizeMol(molecule)
    _ensure_complete_pdb_identity(molecule)
    return molecule


def _coordinates(molecule: Any) -> np.ndarray:
    conformer = molecule.GetConformer()
    return np.array(
        [
            [
                float(conformer.GetAtomPosition(index).x),
                float(conformer.GetAtomPosition(index).y),
                float(conformer.GetAtomPosition(index).z),
            ]
            for index in range(molecule.GetNumAtoms())
        ],
        dtype=np.float64,
        order="C",
    )


def _h_parents(molecule: Any) -> dict[int, int]:
    mapping: dict[int, int] = {}
    for atom in molecule.GetAtoms():
        if atom.GetAtomicNum() != 1:
            continue
        neighbors = list(atom.GetNeighbors())
        assert len(neighbors) == 1
        mapping[atom.GetIdx()] = neighbors[0].GetIdx()
    return mapping


class Checks:
    def __init__(self) -> None:
        self.entries: dict[str, dict[str, Any]] = {}

    def record(self, name: str, **details: Any) -> None:
        if name in self.entries:
            raise AssertionError(f"duplicate check name {name}")
        self.entries[name] = {"status": "PASS", **details}

    def reject(self, name: str, code: str, action: Any) -> None:
        try:
            action()
        except art.MoleculeArtifactError as exc:
            if exc.code != code:
                raise AssertionError(
                    f"{name}: expected {code}, got {exc.code}: {exc.message}"
                ) from exc
            self.record(name, error_code=code, message=exc.message)
            return
        raise AssertionError(f"{name}: expected {code}, but action succeeded")


def _copy(directory: Path, target: Path) -> Path:
    shutil.copytree(directory, target)
    return target


def _verify_ligand(directory: Path, checks: Checks) -> dict[str, Any]:
    molecule = _ligand()
    mapping = art.write_ligand_artifact(
        directory, molecule, candidate_id=CANDIDATE_ID
    )
    assert set(mapping) == MAPPING_KEYS
    assert sorted(path.name for path in directory.iterdir()) == sorted(art.ARTIFACT_FILES)
    counts = {
        "atoms": molecule.GetNumAtoms(),
        "bonds": molecule.GetNumBonds(),
        "heavy_atoms": sum(atom.GetAtomicNum() > 1 for atom in molecule.GetAtoms()),
        "explicit_hydrogens": sum(
            atom.GetAtomicNum() == 1 for atom in molecule.GetAtoms()
        ),
        "elements": {
            symbol: sum(atom.GetSymbol() == symbol for atom in molecule.GetAtoms())
            for symbol in ("C", "H", "N", "O")
        },
    }
    assert counts == {
        "atoms": 37,
        "bonds": 38,
        "heavy_atoms": 18,
        "explicit_hydrogens": 19,
        "elements": {"C": 15, "H": 19, "N": 2, "O": 1},
    }
    checks.record("ligand_composition", counts=counts)

    topology = _load_json(directory / art.TOPOLOGY_FILE)
    record = _load_json(directory / art.RECORD_FILE)
    coordinates = np.load(directory / art.COORDINATES_FILE, allow_pickle=False)
    original_coordinates = _coordinates(molecule)
    assert coordinates.dtype == np.dtype(np.float64)
    assert coordinates.shape == (37, 3)
    assert coordinates.flags.c_contiguous
    assert coordinates.tobytes() == original_coordinates.tobytes()
    assert np.array_equal(coordinates, original_coordinates, equal_nan=False)
    checks.record(
        "ligand_coordinates_float64_c_order_bitwise",
        dtype=str(coordinates.dtype),
        shape=list(coordinates.shape),
        c_contiguous=True,
        byte_identical=True,
    )

    assert mapping["contract"] == art.MOLECULE_ARTIFACT_CONTRACT
    assert record["contract"] == art.MOLECULE_ARTIFACT_CONTRACT
    assert record["molecule_kind"] == "ligand"
    assert record["id"] == CANDIDATE_ID
    assert mapping["topology_sha256"] == _canonical_sha(topology)
    assert mapping["charge_sha256"] == _canonical_sha(
        {
            "contract": art.MOLECULE_ARTIFACT_CONTRACT,
            "formal_charges": [atom["formal_charge"] for atom in topology["atoms"]],
            "total_formal_charge": sum(
                atom["formal_charge"] for atom in topology["atoms"]
            ),
        }
    )
    assert mapping["coordinates_sha256"] == hashlib.sha256(
        np.ascontiguousarray(coordinates, dtype="<f8").tobytes()
    ).hexdigest()
    assert mapping["residue_identity_sha256"] == _canonical_sha(
        {
            "contract": art.MOLECULE_ARTIFACT_CONTRACT,
            "molecule_kind": "ligand",
            "atoms": [],
        }
    )
    assert mapping["file_sha256"] == {
        name: _sha_file(directory / name) for name in art.ARTIFACT_FILES
    }
    assert record["digests"] == {
        key: mapping[key]
        for key in (
            "topology_sha256",
            "coordinates_sha256",
            "charge_sha256",
            "identity_sha256",
            "residue_identity_sha256",
        )
    }
    checks.record(
        "ligand_mapping_and_digest_formulas",
        contract=mapping["contract"],
        digests={
            key: mapping[key]
            for key in (
                "topology_sha256",
                "coordinates_sha256",
                "charge_sha256",
                "identity_sha256",
                "residue_identity_sha256",
            )
        },
        file_sha256=mapping["file_sha256"],
    )

    restored, read_mapping = art.read_ligand_artifact(
        directory, candidate_id=CANDIDATE_ID
    )
    assert read_mapping == mapping
    assert _h_parents(restored) == _h_parents(molecule)
    assert _coordinates(restored).tobytes() == original_coordinates.tobytes()
    assert restored.GetNumAtoms() == molecule.GetNumAtoms()
    assert restored.GetNumBonds() == molecule.GetNumBonds()
    for expected, observed in zip(molecule.GetAtoms(), restored.GetAtoms()):
        assert observed.GetIdx() == expected.GetIdx()
        assert observed.GetAtomicNum() == expected.GetAtomicNum()
        assert observed.GetFormalCharge() == expected.GetFormalCharge()
        assert observed.GetIsAromatic() == expected.GetIsAromatic()
        assert str(observed.GetHybridization()) == str(expected.GetHybridization())
        assert str(observed.GetChiralTag()) == str(expected.GetChiralTag())
        assert observed.GetIsotope() == expected.GetIsotope()
        assert observed.GetNumExplicitHs() == expected.GetNumExplicitHs()
        assert observed.GetNoImplicit() == expected.GetNoImplicit()
        assert observed.GetNumRadicalElectrons() == expected.GetNumRadicalElectrons()
    for expected_bond, observed_bond in zip(
        sorted(molecule.GetBonds(), key=lambda b: tuple(sorted((b.GetBeginAtomIdx(), b.GetEndAtomIdx())))),
        sorted(restored.GetBonds(), key=lambda b: tuple(sorted((b.GetBeginAtomIdx(), b.GetEndAtomIdx())))),
    ):
        assert str(observed_bond.GetBondType()) == str(expected_bond.GetBondType())
        assert observed_bond.GetIsAromatic() == expected_bond.GetIsAromatic()
        assert str(observed_bond.GetStereo()) == str(expected_bond.GetStereo())
        assert list(observed_bond.GetStereoAtoms()) == list(
            expected_bond.GetStereoAtoms()
        )
    checks.record(
        "ligand_roundtrip_atom_bond_h_parent_and_coordinates",
        h_parent_count=len(_h_parents(restored)),
        h_parent_map_preserved=True,
        bitwise_coordinates=True,
        mapping_equal=True,
    )

    verified = art.verify_ligand_artifact(
        directory,
        candidate_id=CANDIDATE_ID,
        expected_topology_sha256=mapping["topology_sha256"],
        expected_coordinates_sha256=mapping["coordinates_sha256"],
        expected_charge_sha256=mapping["charge_sha256"],
    )
    assert verified == mapping
    checks.record("ligand_verify_expected_digests")

    permuted = Chem.RenumberAtoms(
        molecule, list(range(1, molecule.GetNumAtoms())) + [0]
    )
    permuted_digests = art.artifact_digest_from_molecule(
        permuted, molecule_kind="ligand", molecule_id=CANDIDATE_ID
    )
    assert permuted_digests["topology_sha256"] != mapping["topology_sha256"]
    assert permuted_digests["identity_sha256"] != mapping["identity_sha256"]
    assert permuted_digests["coordinates_sha256"] != mapping["coordinates_sha256"]
    checks.record(
        "atom_order_permutation_changes_digests",
        original_topology_sha256=mapping["topology_sha256"],
        permuted_topology_sha256=permuted_digests["topology_sha256"],
        original_identity_sha256=mapping["identity_sha256"],
        permuted_identity_sha256=permuted_digests["identity_sha256"],
    )

    scratch = directory.parent / "tamper"
    base = _copy(directory, scratch / "coord_bit")
    coordinates_path = base / art.COORDINATES_FILE
    tampered = np.load(coordinates_path, allow_pickle=False)
    bits = tampered.view(np.uint64).copy()
    bits[0, 0] ^= np.uint64(1)
    tampered = bits.view(np.float64)
    assert bool(np.isfinite(tampered).all())
    assert tampered.tobytes() != coordinates.tobytes()
    np.save(coordinates_path, tampered, allow_pickle=False)
    checks.reject(
        "coordinate_one_bit_tamper_rejected",
        art.ARTIFACT_DIGEST_MISMATCH,
        lambda: art.verify_ligand_artifact(
            base, candidate_id=CANDIDATE_ID
        ),
    )

    base = _copy(directory, scratch / "bond_order")
    topology_path = base / art.TOPOLOGY_FILE
    tampered_topology = _load_json(topology_path)
    bond = tampered_topology["bonds"][0]
    bond["order"] = "DOUBLE" if bond["order"] != "DOUBLE" else "SINGLE"
    _write_json(topology_path, tampered_topology)
    checks.reject(
        "bond_order_tamper_rejected",
        art.ARTIFACT_DIGEST_MISMATCH,
        lambda: art.verify_ligand_artifact(
            base, candidate_id=CANDIDATE_ID
        ),
    )

    base = _copy(directory, scratch / "formal_charge")
    topology_path = base / art.TOPOLOGY_FILE
    record_path = base / art.RECORD_FILE
    tampered_topology = _load_json(topology_path)
    charged = next(
        atom for atom in tampered_topology["atoms"] if atom["formal_charge"] != 0
    )
    charged["formal_charge"] += 1
    _write_json(topology_path, tampered_topology)
    tampered_record = _load_json(record_path)
    tampered_record["digests"]["topology_sha256"] = _canonical_sha(
        tampered_topology
    )
    _write_json(record_path, tampered_record)
    try:
        art.verify_ligand_artifact(base, candidate_id=CANDIDATE_ID)
    except art.MoleculeArtifactError as exc:
        assert exc.code == art.ARTIFACT_DIGEST_MISMATCH
        assert "formal charge" in exc.message
        checks.record(
            "formal_charge_tamper_rejected",
            error_code=exc.code,
            message=exc.message,
        )
    else:  # pragma: no cover - explicit failure path
        raise AssertionError("formal charge tamper was not rejected")

    base = _copy(directory, scratch / "h_parent")
    topology_path = base / art.TOPOLOGY_FILE
    tampered_topology = _load_json(topology_path)
    hydrogen = next(
        atom for atom in tampered_topology["atoms"] if atom["atomic_number"] == 1
    )
    heavy_indices = [
        atom["index"]
        for atom in tampered_topology["atoms"]
        if atom["atomic_number"] > 1
        and atom["index"] != hydrogen["hydrogen_parent_index"]
    ]
    hydrogen["hydrogen_parent_index"] = heavy_indices[0]
    _write_json(topology_path, tampered_topology)
    checks.reject(
        "h_parent_change_rejected",
        art.ARTIFACT_H_PARENT_INVALID,
        lambda: art.verify_ligand_artifact(
            base, candidate_id=CANDIDATE_ID
        ),
    )

    base = _copy(directory, scratch / "wrong_id")
    checks.reject(
        "wrong_id_rejected",
        art.ARTIFACT_ID_MISMATCH,
        lambda: art.verify_ligand_artifact(
            base, candidate_id="other-candidate"
        ),
    )

    base = _copy(directory, scratch / "wrong_contract")
    record_path = base / art.RECORD_FILE
    tampered_record = _load_json(record_path)
    tampered_record["contract"] = "r7-sf1a-molecule-artifact/0.0.0"
    _write_json(record_path, tampered_record)
    checks.reject(
        "wrong_contract_rejected",
        art.ARTIFACT_CONTRACT_MISMATCH,
        lambda: art.verify_ligand_artifact(
            base, candidate_id=CANDIDATE_ID
        ),
    )

    base = _copy(directory, scratch / "dtype")
    np.save(base / art.COORDINATES_FILE, coordinates.astype(np.float32), allow_pickle=False)
    checks.reject(
        "wrong_coordinate_dtype_rejected",
        art.ARTIFACT_COORDINATES_INVALID,
        lambda: art.verify_ligand_artifact(
            base, candidate_id=CANDIDATE_ID
        ),
    )

    base = _copy(directory, scratch / "nonfinite")
    bad = coordinates.copy()
    bad[0, 0] = np.nan
    np.save(base / art.COORDINATES_FILE, bad, allow_pickle=False)
    checks.reject(
        "nonfinite_coordinate_rejected",
        art.ARTIFACT_NONFINITE_COORDINATE,
        lambda: art.verify_ligand_artifact(
            base, candidate_id=CANDIDATE_ID
        ),
    )

    base = _copy(directory, scratch / "missing")
    (base / art.RECORD_FILE).unlink()
    checks.reject(
        "missing_record_file_rejected",
        art.ARTIFACT_FILE_MISSING,
        lambda: art.verify_ligand_artifact(
            base, candidate_id=CANDIDATE_ID
        ),
    )

    return mapping


def _verify_receptor(directory: Path, checks: Checks) -> dict[str, Any]:
    molecule = _receptor()
    mapping = art.write_receptor_artifact(directory, molecule, target_id=TARGET_ID)
    assert set(mapping) == MAPPING_KEYS
    assert mapping["contract"] == art.MOLECULE_ARTIFACT_CONTRACT
    assert mapping["atom_count"] == molecule.GetNumAtoms()
    assert mapping["bond_count"] == molecule.GetNumBonds()
    heavy = sum(atom.GetAtomicNum() > 1 for atom in molecule.GetAtoms())
    hydrogens = sum(atom.GetAtomicNum() == 1 for atom in molecule.GetAtoms())
    assert mapping["heavy_atom_count"] == heavy
    assert mapping["explicit_hydrogen_count"] == hydrogens
    counts = {
        "atoms": molecule.GetNumAtoms(),
        "bonds": molecule.GetNumBonds(),
        "heavy_atoms": heavy,
        "explicit_hydrogens": hydrogens,
    }
    topology = _load_json(directory / art.TOPOLOGY_FILE)
    residue_rows = [
        {"index": atom["index"], **atom["residue_identity"]}
        for atom in topology["atoms"]
    ]
    assert all(atom["residue_identity"] is not None for atom in topology["atoms"])
    residue_sha = _canonical_sha(
        {
            "contract": art.MOLECULE_ARTIFACT_CONTRACT,
            "molecule_kind": "receptor",
            "atoms": residue_rows,
        }
    )
    assert mapping["residue_identity_sha256"] == residue_sha
    residues = {
        (
            row["residue_name"],
            row["chain_id"],
            row["residue_number"],
            row["insertion_code"],
        )
        for row in residue_rows
    }
    assert residues == {
        ("GLY", "A", 1, " "),
        ("ALA", "A", 2, " "),
        ("GLY", "B", 3, "A"),
    }
    checks.record(
        "receptor_multi_residue_chain_identity",
        counts=counts,
        residues=sorted(
            (
                {
                    "residue_name": row[0],
                    "chain_id": row[1],
                    "residue_number": row[2],
                    "insertion_code": row[3],
                }
                for row in residues
            ),
            key=lambda row: (
                row["chain_id"],
                row["residue_number"],
                row["residue_name"],
                row["insertion_code"],
            ),
        ),
        residue_identity_sha256=residue_sha,
    )

    original_coordinates = _coordinates(molecule)
    restored, read_mapping = art.read_receptor_artifact(
        directory, target_id=TARGET_ID
    )
    assert read_mapping == mapping
    assert _coordinates(restored).tobytes() == original_coordinates.tobytes()
    assert _h_parents(restored) == _h_parents(molecule)
    for expected, observed in zip(molecule.GetAtoms(), restored.GetAtoms()):
        assert observed.GetIdx() == expected.GetIdx()
        assert observed.GetAtomicNum() == expected.GetAtomicNum()
        assert observed.GetFormalCharge() == expected.GetFormalCharge()
        assert observed.GetIsAromatic() == expected.GetIsAromatic()
        assert str(observed.GetHybridization()) == str(expected.GetHybridization())
        assert observed.GetPDBResidueInfo() is not None
        expected_info = expected.GetPDBResidueInfo()
        observed_info = observed.GetPDBResidueInfo()
        assert observed_info.GetResidueName() == expected_info.GetResidueName()
        assert observed_info.GetChainId() == expected_info.GetChainId()
        assert observed_info.GetResidueNumber() == expected_info.GetResidueNumber()
        assert observed_info.GetInsertionCode() == expected_info.GetInsertionCode()
        assert observed_info.GetName() == expected_info.GetName()
    checks.record(
        "receptor_roundtrip_residue_identity_and_coordinates",
        atom_count=restored.GetNumAtoms(),
        bitwise_coordinates=True,
        residue_identity_preserved=True,
        mapping_equal=True,
    )

    topology_digest = art.artifact_digest_from_molecule(
        molecule, molecule_kind="receptor", molecule_id=TARGET_ID
    )
    for key in (
        "topology_sha256",
        "coordinates_sha256",
        "charge_sha256",
        "identity_sha256",
        "residue_identity_sha256",
    ):
        assert topology_digest[key] == mapping[key]
    checks.record(
        "receptor_pre_write_digest_matches_written_artifact",
        digests={
            key: mapping[key]
            for key in (
                "topology_sha256",
                "coordinates_sha256",
                "charge_sha256",
                "identity_sha256",
                "residue_identity_sha256",
            )
        },
    )
    return mapping


def main() -> int:
    checks = Checks()
    with tempfile.TemporaryDirectory(prefix="r7-molecule-serialization-") as raw:
        root = Path(raw)
        ligand_mapping = _verify_ligand(root / "ligand", checks)
        receptor_mapping = _verify_receptor(root / "receptor", checks)

    module_path = (
        REPO_ROOT / "betelgeuze_engine_v2" / "docking" / "r7_sf1a_molecule_artifact.py"
    )
    test_path = (
        REPO_ROOT / "tests" / "unit" / "test_r7_sf1a_molecule_artifact.py"
    )
    report = {
        "verification_contract": VERIFICATION_CONTRACT,
        "module_contract": art.MOLECULE_ARTIFACT_CONTRACT,
        "status": "PASS",
        "scope": {
            "synthetic_only": True,
            "real_casf_molecular_files_opened": False,
            "native_scorer_calls": 0,
            "evaluator_calls": 0,
            "docking_or_minimization_calls": 0,
            "production_activation": False,
        },
        "inputs": {
            "ligand_smiles": LIGAND_SMILES,
            "candidate_id": CANDIDATE_ID,
            "receptor_sequence": RECEPTOR_SEQUENCE,
            "target_id": TARGET_ID,
            "rdkit_ligand_seed": 20241207,
            "rdkit_receptor_seed": 42,
            "product_module_sha256": _sha_file(module_path),
            "test_module_sha256": _sha_file(test_path),
        },
        "ligand": ligand_mapping,
        "receptor": receptor_mapping,
        "check_count": len(checks.entries),
        "checks": checks.entries,
    }
    (HERE / REPORT_NAME).write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"status": report["status"], "checks": len(checks.entries)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
