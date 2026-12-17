"""Synthetic unit tests for the R7-SF-1A artifact store (Wave 10).

Everything is synthetic: no real CASF file is opened, no native scorer is
imported or called, and docking/minimization is never executed.  The tests
exercise the complete reconstruction layout, the deterministic manifest, the
SF-1A loader used by SF-1B, and failure accounting for partial artifacts.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
from betelgeuze_engine_v2.docking import r7_sf1a_artifact_store as store

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"


def _embed_ligand(seed: int = 17) -> Any:
    mol = Chem.AddHs(Chem.MolFromSmiles(SYNTHETIC_LIGAND_SMILES))
    assert AllChem.EmbedMolecule(mol, randomSeed=seed) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _embed_receptor() -> Any:
    mol = Chem.MolFromSmiles("CCO")
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=23) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _pocket() -> Any:
    mol = Chem.MolFromSmiles("CCO")
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=29) >= 0
    return mol


class SyntheticCASFLoader:
    def __init__(self, ligand: Any, *, fail_ids: tuple[str, ...] = ()) -> None:
        self.ligand = ligand
        self.fail_ids = fail_ids
        self.calls: list[str] = []

    def load(self, *, candidate_id: str, expected_sha256: str) -> Any:
        self.calls.append(candidate_id)
        if expected_sha256 != prep.FROZEN_CASF_FILE_SHA256[candidate_id]:
            raise AssertionError("runner must pass the frozen CASF file SHA")
        if candidate_id in self.fail_ids:
            raise prep.PreparationError(
                runner.LIGAND_ROLE_INVALID,
                f"synthetic loader failure for {candidate_id}",
                candidate_id=candidate_id,
            )
        return runner.CASFTwoMolTuple(
            candidate_id=candidate_id,
            file_sha256=expected_sha256,
            ligand_molecule=Chem.Mol(self.ligand),
            pocket_molecule=_pocket(),
        )


class SyntheticComplexProvider:
    def __init__(self, receptor: Any, reference: Any) -> None:
        self.receptor = receptor
        self.reference = reference
        self.calls = 0

    def load(self) -> Any:
        self.calls += 1
        return runner.FrozenComplexInput(
            complex_file_sha256=prep.FRAME_COMPLEX_SHA256,
            frame_freeze_sha256=prep.FRAME_FREEZE_SHA256,
            reference_mapping_sha256=prep.REFERENCE_MAPPING_SHA256,
            receptor_molecule=Chem.Mol(self.receptor),
            pocket_atom_indices=(0, 1),
            reference_molecule=Chem.Mol(self.reference),
        )


@pytest.fixture(scope="module")
def ligand() -> Any:
    return _embed_ligand()


@pytest.fixture(scope="module")
def receptor() -> Any:
    return _embed_receptor()


@pytest.fixture(scope="module")
def reference(ligand: Any) -> Any:
    reference = Chem.RemoveHs(ligand)
    assert reference.GetNumAtoms() == 18
    return reference


@pytest.fixture()
def source_paths(tmp_path: Path) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for field in runner.SOURCE_BINDING_FIELDS:
        path = tmp_path / f"synthetic-{field}.txt"
        path.write_text(f"synthetic source for {field}\n", encoding="utf-8")
        paths[field] = path
    return paths


@pytest.fixture(autouse=True)
def _inject_source_paths(
    monkeypatch: pytest.MonkeyPatch, source_paths: dict[str, Path]
) -> None:
    real_verify = runner.verify_source_bindings

    def fake_verify(
        approval: runner.SF1AApprovalArtifact | None,
        *,
        source_paths: dict[str, Path] | None = None,
    ) -> None:
        real_verify(
            approval,
            source_paths=source_paths if source_paths is not None else fixture_paths,
        )

    fixture_paths = dict(source_paths)
    monkeypatch.setattr(runner, "verify_source_bindings", fake_verify)


def _make_approval(
    tmp_path: Path,
    source_paths: dict[str, Path],
    *,
    claim_name: str = "claim.json",
    **overrides: Any,
) -> runner.SF1AApprovalArtifact:
    kwargs: dict[str, Any] = {
        "approval_id": "sf1a-approval-synthetic",
        "status": "APPROVED",
        "approval_message_id": "msg-synthetic-approval-1",
        "approval_nonce": "nonce-synthetic-single-use-1",
        "claim_path": str(tmp_path / claim_name),
        "issued_at": "2020-01-01T00:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
    }
    for field in runner.SOURCE_BINDING_FIELDS:
        kwargs[field] = hashlib.sha256(source_paths[field].read_bytes()).hexdigest()
    kwargs.update(overrides)
    return runner.SF1AApprovalArtifact(**kwargs)


@pytest.fixture()
def approval(
    tmp_path: Path, source_paths: dict[str, Path]
) -> runner.SF1AApprovalArtifact:
    return _make_approval(tmp_path, source_paths)


@pytest.fixture()
def binding_inputs(
    ligand: Any,
    receptor: Any,
    reference: Any,
) -> runner.SF1ABindingInputs:
    return runner.SF1ABindingInputs(
        candidate_set=prep.default_approved_candidate_set(),
        casf_loader=SyntheticCASFLoader(ligand),
        complex_provider=SyntheticComplexProvider(receptor, reference),
    )


def _run(
    approval: runner.SF1AApprovalArtifact,
    inputs: runner.SF1ABindingInputs,
    output_dir: Path,
) -> runner.PreparationRunResult:
    return runner.SF1APreparationRunner(
        approval,
        binding_inputs=inputs,
        claim_path=Path(approval.claim_path),
        output_dir=output_dir,
    ).run()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_artifact_layout_manifest_and_loader_reconstruction(
    approval: runner.SF1AApprovalArtifact,
    binding_inputs: runner.SF1ABindingInputs,
    ligand: Any,
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    result = _run(approval, binding_inputs, out)
    assert result.status == "COMPLETED"
    assert result.completed_count == 4
    assert result.failed_count == 0

    # Required SF-1A artifact layout: manifest, run documents, receptor,
    # reference, and one complete ligand directory per candidate.
    required_files = [
        "approval.json",
        "claim_receipt.json",
        "result.json",
        "failure_ledger.json",
        "artifact_manifest.json",
        "receptor/topology.json",
        "receptor/coordinates.npy",
        "receptor/record.json",
        "reference/topology.json",
        "reference/coordinates.npy",
        "reference/record.json",
    ]
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        for name in ("topology.json", "coordinates.npy", "record.json"):
            required_files.append(f"ligands/{candidate_id}/{name}")
    for relative in required_files:
        assert (out / relative).is_file(), relative

    manifest = json.loads((out / "artifact_manifest.json").read_text())
    assert manifest["contract"] == store.SF1A_ARTIFACT_MANIFEST_CONTRACT
    assert manifest["store_contract"] == store.SF1A_ARTIFACT_STORE_CONTRACT
    assert manifest["status"] == "COMPLETED"
    assert manifest["complete"] is True
    assert manifest["required_candidate_ids"] == list(prep.APPROVED_CANDIDATE_IDS)
    assert manifest["run_identity"]["approval_id"] == approval.approval_id
    assert manifest["run_identity"]["approval_nonce"] == approval.approval_nonce
    assert manifest["run_identity"]["target_id"] == prep.TARGET_ID
    assert manifest["run_identity"]["preparation_policy"] == prep.PRESERVE_EXPLICIT_H
    assert manifest["run_identity"]["candidate_ids"] == list(approval.candidate_ids)
    assert manifest["run_identity"]["approval_sha256"] == runner._canonical_sha256(
        approval.to_dict()
    )
    assert manifest["candidate_statuses"] == {
        candidate_id: "COMPLETED" for candidate_id in prep.APPROVED_CANDIDATE_IDS
    }
    assert manifest["counts"]["required_candidates"] == 4
    assert manifest["counts"]["completed_candidates"] == 4
    assert manifest["counts"]["failed_candidates"] == 0
    assert manifest["counts"]["not_run_candidates"] == 0

    # Run document digests are recorded, and the manifest is not self-listed.
    assert manifest["approval_file_sha256"] == _sha256_file(out / "approval.json")
    assert manifest["claim_receipt_file_sha256"] == _sha256_file(
        out / "claim_receipt.json"
    )
    assert manifest["result_file_sha256"] == _sha256_file(out / "result.json")
    assert manifest["failure_ledger_file_sha256"] == _sha256_file(
        out / "failure_ledger.json"
    )
    assert manifest["result_sha256"] == runner._canonical_sha256(result.to_dict())
    assert "artifact_manifest.json" not in manifest["file_digests"]
    listed_paths = [item["path"] for item in manifest["artifact_files"]]
    assert listed_paths == sorted(listed_paths)
    assert len(listed_paths) == len(set(listed_paths))
    assert set(listed_paths) == set(manifest["file_digests"])
    for item in manifest["artifact_files"]:
        file_path = out / item["path"]
        assert file_path.is_file()
        assert item["sha256"] == _sha256_file(file_path)
        assert item["size"] == file_path.stat().st_size

    # result.json keeps the existing schema and adds an opt-in artifacts block.
    result_wrapper = json.loads((out / "result.json").read_text())
    assert result_wrapper["contract"] == runner.RUNNER_CONTRACT
    assert result_wrapper["result"] == result.to_dict()
    artifacts_block = result_wrapper["artifacts"]
    assert artifacts_block["store_contract"] == store.SF1A_ARTIFACT_STORE_CONTRACT
    assert artifacts_block["artifact_manifest"] == "artifact_manifest.json"
    assert (
        artifacts_block["artifact_manifest_contract"]
        == store.SF1A_ARTIFACT_MANIFEST_CONTRACT
    )
    assert artifacts_block["complete"] is True
    assert artifacts_block["status"] == "COMPLETED"
    assert artifacts_block["molecule_digests"] == manifest["molecule_digests"]
    assert artifacts_block["candidate_statuses"] == manifest["candidate_statuses"]
    assert artifacts_block["counts"] == {
        "required_candidates": 4,
        "completed_candidates": 4,
        "failed_candidates": 0,
        "not_run_candidates": 0,
    }
    assert artifacts_block["receptor_target_id"] == prep.TARGET_ID
    assert (
        artifacts_block["reference_ligand_key"]
        == prep.default_1gpk_reference().ligand_key
    )

    # Molecule digests in the manifest are the Agent A artifact mappings.
    assert manifest["receptor"]["target_id"] == prep.TARGET_ID
    assert manifest["molecule_digests"]["receptor"] == manifest["receptor"]["artifact"]
    assert (
        manifest["molecule_digests"]["reference"] == manifest["reference"]["artifact"]
    )
    assert set(manifest["molecule_digests"]["ligands"]) == set(
        prep.APPROVED_CANDIDATE_IDS
    )
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        entry = manifest["candidates"][candidate_id]
        assert entry["candidate_id"] == candidate_id
        assert entry["status"] == "COMPLETED"
        assert entry["failure"] is None
        assert entry["failure_recorded_in_failure_ledger"] is False
        assert entry["artifact_directory"] == f"ligands/{candidate_id}"
        assert (
            entry["artifact"] == manifest["molecule_digests"]["ligands"][candidate_id]
        )
        # Every raw record.json preserves all dataclass fields, excludes RDKit
        # molecules, and keeps the explicit-H parent map and charges.
        record_payload = json.loads(
            (out / "ligands" / candidate_id / "record.json").read_text()
        )
        assert record_payload["molecule_kind"] == "ligand"
        assert record_payload["id"] == candidate_id
        source = record_payload["source_record"]
        assert source["candidate_id"] == candidate_id
        assert source["preparation_policy"] == prep.PRESERVE_EXPLICIT_H
        assert source["explicit_hydrogens_preserved"] is True
        assert source["atom_count"] == 37
        assert source["hydrogen_count"] == 19
        assert len(source["hydrogen_parent_map"]) == 19
        assert len(source["formal_charges"]) == 37
        assert "molecule" not in source
        assert record_payload["source_record_sha256"] == runner._canonical_sha256(
            source
        )
        assert manifest["file_digests"][f"ligands/{candidate_id}/record.json"][
            "sha256"
        ] == _sha256_file(out / "ligands" / candidate_id / "record.json")

    # Receptor and reference record files preserve every field.
    receptor_payload = json.loads((out / "receptor" / "record.json").read_text())
    receptor_source = receptor_payload["source_record"]
    assert receptor_payload["molecule_kind"] == "receptor"
    assert receptor_payload["id"] == prep.TARGET_ID
    assert receptor_source["target_id"] == prep.TARGET_ID
    assert receptor_source["pocket_atom_indices"] == [0, 1]
    assert receptor_source["pocket_atom_count"] == 2
    assert receptor_source["pocket_universe"] == prep.POCKET_UNIVERSE
    assert receptor_source["sanitization_policy"] == prep.SANITIZATION_POLICY
    assert receptor_source["contract"] == prep.PREPARATION_CONTRACT
    assert "molecule" not in receptor_source

    reference_payload = json.loads((out / "reference" / "record.json").read_text())
    reference_envelope = reference_payload["source_record"]
    assert reference_payload["molecule_kind"] == "ligand"
    assert reference_payload["id"] == reference_envelope["record"]["ligand_key"]
    assert reference_envelope["contract"] == store.SF1A_REFERENCE_RECORD_CONTRACT
    assert reference_envelope["record"] == prep.default_1gpk_reference().to_dict()
    assert "molecule" not in reference_envelope["record"]

    # Manifest verification and the SF-1B loader reconstruct without CASF files.
    verification = store.verify_artifact_manifest(out)
    assert verification["valid"] is True
    assert verification["complete"] is True
    assert verification["status"] == "COMPLETED"
    assert verification["artifact_manifest_sha256"] == _sha256_file(
        out / "artifact_manifest.json"
    )
    loaded = store.load_sf1a_run(out)
    assert loaded.complete is True
    assert loaded.status == "COMPLETED"
    assert loaded.manifest == manifest
    assert loaded.approval.to_dict() == approval.to_dict()
    assert loaded.claim_receipt.to_dict() == json.loads(
        (out / "claim_receipt.json").read_text()
    )
    assert loaded.result.to_dict() == result.to_dict()
    assert loaded.failure_ledger == json.loads(
        (out / "failure_ledger.json").read_text()
    )

    # Receptor reconstruction: all dataclass fields and molecule geometry.
    receptor_record = loaded.receptor_record
    prep.verify_receptor_record(receptor_record)
    assert receptor_record.to_dict() == receptor_source
    assert (
        receptor_record.molecule.GetNumAtoms() == receptor_source["receptor_atom_count"]
    )
    assert (
        prep._coordinates_digest(prep._positions(receptor_record.molecule))
        == loaded.result.receptor_coordinates_sha256
        == receptor_source["receptor_coordinates_sha256"]
    )
    assert (
        prep._topology_sha256(receptor_record.molecule)
        == receptor_source["receptor_topology_sha256"]
    )

    # Reference reconstruction.
    assert loaded.reference_record.to_dict() == prep.default_1gpk_reference().to_dict()
    assert loaded.reference_molecule.GetNumAtoms() == 18
    assert (
        prep._coordinates_digest(prep._positions(loaded.reference_molecule))
        == loaded.reference_coordinate_sha256
        == loaded.result.reference_coordinates_sha256
    )

    # Ligand reconstruction: every field, topology, charge, H-parent map,
    # atom order, and bit-identical coordinates survive round-trip.
    row_by_id = {row.candidate_id: row for row in result.candidates}
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        record = loaded.ligand_records[candidate_id]
        prep.verify_prepared_ligand(record)
        row = row_by_id[candidate_id]
        assert record.candidate_id == candidate_id
        assert (
            record.to_dict()
            == json.loads((out / "ligands" / candidate_id / "record.json").read_text())[
                "source_record"
            ]
        )
        assert prep.prepared_ligand_sha256(record) == row.prepared_ligand_sha256
        assert record.molecule.GetNumAtoms() == 37
        assert len(record.hydrogen_parent_map) == 19
        assert record.explicit_hydrogens_preserved is True
        assert record.preparation_policy == prep.PRESERVE_EXPLICIT_H
        assert record.formal_charges == tuple(
            atom.GetFormalCharge() for atom in record.molecule.GetAtoms()
        )
        assert record.molecule.GetNumAtoms() == ligand.GetNumAtoms()
        assert [list(point) for point in prep._positions(record.molecule)] == [
            list(point) for point in row.prepared_coordinates
        ]
        assert prep._topology_sha256(record.molecule) == record.topology_sha256
        assert prep._charge_sha256(record.formal_charges) == record.charge_sha256
        assert prep._atom_typing_sha256(record.molecule) == record.atom_typing_sha256
        assert (
            prep._hydrogen_parent_map_sha256(record.hydrogen_parent_map)
            == record.hydrogen_parent_map_sha256
        )
        # Reconstructed topology graph matches the original synthetic ligand.
        assert Chem.MolToSmiles(Chem.RemoveHs(record.molecule)) == Chem.MolToSmiles(
            Chem.RemoveHs(ligand)
        )
        assert loaded.result.reference_mapping_sha256 == prep.REFERENCE_MAPPING_SHA256


def test_manifest_rejects_tampered_artifact_and_missing_manifest(
    approval: runner.SF1AApprovalArtifact,
    binding_inputs: runner.SF1ABindingInputs,
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    result = _run(approval, binding_inputs, out)
    assert result.status == "COMPLETED"

    tampered = tmp_path / "tampered"
    shutil.copytree(out, tampered)
    coordinates = tampered / "ligands" / "1gpk_159" / "coordinates.npy"
    original = coordinates.read_bytes()
    tampered_bytes = bytearray(original)
    tampered_bytes[-1] ^= 0x01
    coordinates.write_bytes(bytes(tampered_bytes))

    with pytest.raises(prep.PreparationError) as tamper_info:
        store.verify_artifact_manifest(tampered)
    assert tamper_info.value.code in (
        store.ARTIFACT_MANIFEST_INVALID,
        store.ARTIFACT_VERIFY_FAILED,
    )
    with pytest.raises(prep.PreparationError) as load_tamper_info:
        store.load_sf1a_run(tampered)
    assert load_tamper_info.value.code in (
        store.ARTIFACT_MANIFEST_INVALID,
        store.ARTIFACT_VERIFY_FAILED,
    )

    missing = tmp_path / "missing-manifest"
    shutil.copytree(out, missing)
    (missing / "artifact_manifest.json").unlink()
    with pytest.raises(prep.PreparationError) as missing_info:
        store.load_sf1a_run(missing)
    assert missing_info.value.code == store.ARTIFACT_MANIFEST_MISSING

    # Tampering the approval document is also rejected by manifest binding.
    tampered_approval = tmp_path / "tampered-approval"
    shutil.copytree(out, tampered_approval)
    approval_path = tampered_approval / "approval.json"
    approval_payload = json.loads(approval_path.read_text())
    approval_payload["approval_nonce"] = "nonce-tampered"
    approval_path.write_text(
        json.dumps(approval_payload, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(prep.PreparationError) as approval_info:
        store.verify_artifact_manifest(tampered_approval)
    assert approval_info.value.code == store.ARTIFACT_MANIFEST_INVALID


def test_candidate_array_save_failure_is_recorded_and_run_incomplete(
    approval: runner.SF1AApprovalArtifact,
    binding_inputs: runner.SF1ABindingInputs,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = tmp_path / "out"
    real_write = runner._write_json

    def failing_write(path: Path, payload: Any) -> None:
        if path.parent.name == "candidate_arrays" and path.stem == "1gpk_182":
            raise prep.PreparationError(
                runner.PERSISTENCE_FAILED,
                "synthetic candidate array save failure",
                candidate_id="1gpk_182",
            )
        real_write(path, payload)

    monkeypatch.setattr(runner, "_write_json", failing_write)
    result = _run(approval, binding_inputs, out)

    assert result.status == "PARTIAL"
    assert result.completed_count == 3
    assert result.failed_count == 1
    assert [failure.candidate_id for failure in result.failures] == ["1gpk_182"]
    assert result.failures[0].error_code == runner.CANDIDATE_ARTIFACT_PERSISTENCE_FAILED
    statuses = {row.candidate_id: row.status for row in result.candidates}
    assert statuses["1gpk_182"] == "FAILED"
    assert statuses["1gpk_159"] == "COMPLETED"

    ledger = json.loads((out / "failure_ledger.json").read_text())
    assert ledger["failed_count"] == 1
    assert ledger["failures"][0]["candidate_id"] == "1gpk_182"
    assert (
        ledger["failures"][0]["error_code"]
        == runner.CANDIDATE_ARTIFACT_PERSISTENCE_FAILED
    )
    manifest = json.loads((out / "artifact_manifest.json").read_text())
    assert manifest["complete"] is False
    assert manifest["status"] == "PARTIAL"
    entry = manifest["candidates"]["1gpk_182"]
    assert entry["status"] == "FAILED"
    assert entry["artifact"] is None
    assert entry["failure_recorded_in_failure_ledger"] is True
    assert entry["failure"]["candidate_id"] == "1gpk_182"
    assert entry["failure"]["error_code"] == (
        runner.CANDIDATE_ARTIFACT_PERSISTENCE_FAILED
    )
    assert "1gpk_182" not in manifest["molecule_digests"]["ligands"]
    assert manifest["counts"]["completed_candidates"] == 3
    assert manifest["counts"]["failed_candidates"] == 1
    assert manifest["candidate_statuses"]["1gpk_182"] == "FAILED"
    assert not (out / "ligands" / "1gpk_182").exists()

    verification = store.verify_artifact_manifest(out)
    assert verification["valid"] is True
    assert verification["complete"] is False
    assert verification["status"] == "PARTIAL"
    with pytest.raises(prep.PreparationError) as incomplete_info:
        store.load_sf1a_run(out)
    assert incomplete_info.value.code == store.ARTIFACT_MANIFEST_INCOMPLETE
    assert not (out / "ligands" / "1gpk_182" / "topology.json").exists()


def test_candidate_topology_save_failure_leaves_partial_artifacts_unusable(
    approval: runner.SF1AApprovalArtifact,
    binding_inputs: runner.SF1ABindingInputs,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = tmp_path / "out"
    real_write = store.molecule_artifact.write_ligand_artifact

    def flaky_write(
        directory: Any,
        molecule: Any,
        *,
        candidate_id: str,
        source_record: Any = None,
    ) -> dict[str, Any]:
        if Path(directory).name == "1gpk_194":
            partial = Path(directory)
            partial.mkdir(parents=True, exist_ok=True)
            (partial / "topology.json").write_text(
                '{"partial_candidate_artifact": true}\n', encoding="utf-8"
            )
            raise RuntimeError("synthetic topology save failure")
        return real_write(
            directory,
            molecule,
            candidate_id=candidate_id,
            source_record=source_record,
        )

    monkeypatch.setattr(store.molecule_artifact, "write_ligand_artifact", flaky_write)
    result = _run(approval, binding_inputs, out)

    assert result.status == "PARTIAL"
    assert result.completed_count == 3
    assert result.failed_count == 1
    assert [failure.candidate_id for failure in result.failures] == ["1gpk_194"]
    assert result.failures[0].error_code == runner.CANDIDATE_ARTIFACT_PERSISTENCE_FAILED
    statuses = {row.candidate_id: row.status for row in result.candidates}
    assert statuses["1gpk_194"] == "FAILED"

    partial_file = out / "ligands" / "1gpk_194" / "topology.json"
    assert partial_file.exists()

    ledger = json.loads((out / "failure_ledger.json").read_text())
    assert ledger["failed_count"] == 1
    assert ledger["failures"][0]["candidate_id"] == "1gpk_194"
    assert (
        ledger["failures"][0]["error_code"]
        == runner.CANDIDATE_ARTIFACT_PERSISTENCE_FAILED
    )
    manifest = json.loads((out / "artifact_manifest.json").read_text())
    assert manifest["complete"] is False
    assert manifest["status"] == "PARTIAL"
    entry = manifest["candidates"]["1gpk_194"]
    assert entry["status"] == "FAILED"
    assert entry["artifact"] is None
    assert entry["failure_recorded_in_failure_ledger"] is True
    assert "1gpk_194" not in manifest["molecule_digests"]["ligands"]
    # Partial artifact remains in the file inventory but cannot make the run
    # complete or loadable.
    partial_relative = "ligands/1gpk_194/topology.json"
    listed = {item["path"]: item for item in manifest["artifact_files"]}
    assert partial_relative in listed
    assert listed[partial_relative]["sha256"] == _sha256_file(partial_file)
    assert (
        manifest["file_digests"][partial_relative]["sha256"]
        == listed[partial_relative]["sha256"]
    )
    assert (
        manifest["file_digests"][partial_relative]["size"]
        == listed[partial_relative]["size"]
    )

    verification = store.verify_artifact_manifest(out)
    assert verification["valid"] is True
    assert verification["complete"] is False
    assert verification["status"] == "PARTIAL"
    with pytest.raises(prep.PreparationError) as incomplete_info:
        store.load_sf1a_run(out)
    assert incomplete_info.value.code == store.ARTIFACT_MANIFEST_INCOMPLETE


def test_artifact_manifest_is_deterministic_and_never_overwritten(
    approval: runner.SF1AApprovalArtifact,
    binding_inputs: runner.SF1ABindingInputs,
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    _run(approval, binding_inputs, out)
    raw = (out / "artifact_manifest.json").read_bytes()
    loaded = store.load_sf1a_run(out)
    assert loaded.complete is True
    assert loaded.manifest == json.loads(raw)

    rebuild = tmp_path / "rebuild"
    shutil.copytree(out, rebuild)
    (rebuild / "artifact_manifest.json").unlink()
    kwargs: dict[str, Any] = {
        "approval": loaded.approval,
        "claim_receipt": loaded.claim_receipt,
        "status": loaded.status,
        "candidate_entries": [row.to_dict() for row in loaded.result.candidates],
        "failures": [failure.to_dict() for failure in loaded.result.failures],
        "ligand_artifacts": {
            candidate_id: loaded.manifest["candidates"][candidate_id]["artifact"]
            for candidate_id in prep.APPROVED_CANDIDATE_IDS
        },
        "receptor_artifact": loaded.manifest["receptor"]["artifact"],
        "receptor_target_id": loaded.receptor_record.target_id,
        "reference_artifact": loaded.manifest["reference"]["artifact"],
        "reference_record": loaded.reference_record,
    }
    rebuilt = store.write_artifact_manifest(rebuild, **kwargs)
    assert rebuilt == loaded.manifest
    assert (rebuild / "artifact_manifest.json").read_bytes() == raw

    with pytest.raises(prep.PreparationError) as overwrite_info:
        store.write_artifact_manifest(rebuild, **kwargs)
    assert overwrite_info.value.code == store.ARTIFACT_STORE_FAILED
    assert (rebuild / "artifact_manifest.json").read_bytes() == raw
