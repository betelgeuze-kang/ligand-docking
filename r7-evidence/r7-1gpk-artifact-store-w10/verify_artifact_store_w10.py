#!/usr/bin/env python3
"""Synthetic-only Wave 10 verification for the SF-1A artifact store.

No real CASF/1gpk files are read, no scorer is imported or called, and no
docking/minimization is performed.  The script runs the preparation runner
with synthetic in-memory seams, then verifies complete reconstruction,
tamper rejection, and failure accounting through the artifact store.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rdkit import Chem  # noqa: E402
from rdkit.Chem import AllChem  # noqa: E402

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep  # noqa: E402
from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner  # noqa: E402
from betelgeuze_engine_v2.docking import r7_sf1a_artifact_store as store  # noqa: E402
from betelgeuze_engine_v2.docking import (  # noqa: E402
    r7_sf1a_molecule_artifact as molecule_artifact,
)

SYNTHETIC_LIGAND_SMILES = "[n+]1(CC(=O)N(C)CCC)cccc2ccccc12"
FAILED_CANDIDATE = "1gpk_182"


def _embed_ligand() -> Any:
    mol = Chem.AddHs(Chem.MolFromSmiles(SYNTHETIC_LIGAND_SMILES))
    assert AllChem.EmbedMolecule(mol, randomSeed=17) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _embed_receptor() -> Any:
    mol = Chem.MolFromSmiles("CCO")
    assert mol is not None
    assert AllChem.EmbedMolecule(mol, randomSeed=23) >= 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


class SyntheticCASFLoader:
    """In-memory 2-Mol tuple seam; never opens a CASF file."""

    def __init__(self, ligand: Any) -> None:
        self.ligand = ligand
        self.calls: list[str] = []

    def load(self, *, candidate_id: str, expected_sha256: str) -> Any:
        self.calls.append(candidate_id)
        if expected_sha256 != prep.FROZEN_CASF_FILE_SHA256[candidate_id]:
            raise AssertionError("runner must pass the frozen CASF file SHA")
        pocket = Chem.MolFromSmiles("CCO")
        assert pocket is not None
        assert AllChem.EmbedMolecule(pocket, randomSeed=29) >= 0
        return runner.CASFTwoMolTuple(
            candidate_id=candidate_id,
            file_sha256=expected_sha256,
            ligand_molecule=Chem.Mol(self.ligand),
            pocket_molecule=pocket,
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


def _make_approval(
    base: Path,
    source_paths: dict[str, Path],
    *,
    claim_name: str,
    nonce: str,
) -> runner.SF1AApprovalArtifact:
    kwargs: dict[str, Any] = {
        "approval_id": "sf1a-approval-synthetic-w10-store",
        "status": "APPROVED",
        "approval_message_id": "msg-synthetic-approval-w10-store",
        "approval_nonce": nonce,
        "claim_path": str(base / claim_name),
        "issued_at": "2020-01-01T00:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
    }
    for field in runner.SOURCE_BINDING_FIELDS:
        kwargs[field] = hashlib.sha256(source_paths[field].read_bytes()).hexdigest()
    return runner.SF1AApprovalArtifact(**kwargs)


def _run(
    base: Path,
    source_paths: dict[str, Path],
    ligand: Any,
    receptor: Any,
    reference: Any,
    *,
    claim_name: str,
    nonce: str,
    fail_candidate: str | None = None,
) -> tuple[Any, Path]:
    base.mkdir(parents=True, exist_ok=True)
    approval = _make_approval(base, source_paths, claim_name=claim_name, nonce=nonce)
    binding_inputs = runner.SF1ABindingInputs(
        candidate_set=prep.default_approved_candidate_set(),
        casf_loader=SyntheticCASFLoader(ligand),
        complex_provider=SyntheticComplexProvider(receptor, reference),
    )
    output = base / "out"
    original_write = runner._write_json

    def failing_write(path: Any, payload: Any) -> None:
        target = Path(path)
        if (
            fail_candidate is not None
            and target.parent.name == "candidate_arrays"
            and target.name == f"{fail_candidate}.json"
        ):
            raise prep.PreparationError(
                runner.PERSISTENCE_FAILED,
                "synthetic candidate coordinate evidence save failure",
            )
        original_write(path, payload)

    if fail_candidate is not None:
        runner._write_json = failing_write
    try:
        result = runner.SF1APreparationRunner(
            approval,
            binding_inputs=binding_inputs,
            claim_path=approval_claim_path(approval),
            output_dir=output,
        ).run()
    finally:
        runner._write_json = original_write
    return result, output


def approval_claim_path(approval: runner.SF1AApprovalArtifact) -> Path:
    return Path(approval.claim_path)


def _verify_complete_run(out: Path, result: Any) -> dict[str, Any]:
    expected_files = [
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
            expected_files.append(f"ligands/{candidate_id}/{name}")
    missing = [
        relative for relative in expected_files if not (out / relative).is_file()
    ]
    assert not missing, f"missing artifact files: {missing}"

    verification = store.verify_artifact_manifest(out)
    assert verification["valid"] is True
    assert verification["complete"] is True
    assert verification["status"] == "COMPLETED"
    assert verification["failure_count"] == 0
    assert verification["counts"]["completed_candidates"] == 4
    assert verification["counts"]["failed_candidates"] == 0

    loaded = store.load_sf1a_run(out)
    assert loaded.complete is True
    assert loaded.status == "COMPLETED"
    assert loaded.manifest["contract"] == store.SF1A_ARTIFACT_MANIFEST_CONTRACT
    assert loaded.manifest["store_contract"] == store.SF1A_ARTIFACT_STORE_CONTRACT
    assert loaded.manifest == json.loads(
        (out / "artifact_manifest.json").read_text(encoding="utf-8")
    )
    assert (out / "artifact_manifest.json").read_bytes().endswith(b"\n")

    prep.verify_receptor_record(loaded.receptor_record)
    assert loaded.receptor_record.target_id == prep.TARGET_ID
    assert (
        prep._coordinates_digest(prep._positions(loaded.receptor_record.molecule))
        == loaded.result.receptor_coordinates_sha256
    )

    expected_reference = prep.default_1gpk_reference()
    assert loaded.reference_record.to_dict() == expected_reference.to_dict()
    assert loaded.reference_molecule.GetNumAtoms() == expected_reference.atom_count
    assert (
        prep._coordinates_digest(prep._positions(loaded.reference_molecule))
        == loaded.result.reference_coordinates_sha256
    )

    rows = {row.candidate_id: row for row in result.candidates}
    record_round_trips = 0
    coordinate_round_trips = 0
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        record = loaded.ligand_records[candidate_id]
        prep.verify_prepared_ligand(record)
        row = rows[candidate_id]
        assert record.candidate_id == candidate_id
        assert (
            record.to_dict()
            == json.loads(
                (out / "ligands" / candidate_id / "record.json").read_text(
                    encoding="utf-8"
                )
            )["source_record"]
        )
        assert prep.prepared_ligand_sha256(record) == row.prepared_ligand_sha256
        assert prep._topology_sha256(record.molecule) == record.topology_sha256
        assert prep._charge_sha256(record.formal_charges) == record.charge_sha256
        assert (
            prep._hydrogen_parent_map_sha256(record.hydrogen_parent_map)
            == record.hydrogen_parent_map_sha256
        )
        assert (
            prep._coordinates_digest(prep._positions(record.molecule))
            == row.prepared_coordinate_sha256
        )
        assert record.molecule.GetNumAtoms() == 37
        assert len(record.hydrogen_parent_map) == 19
        assert record.explicit_hydrogens_preserved is True
        record_round_trips += 1
        coordinate_round_trips += 1
    assert record_round_trips == 4
    assert coordinate_round_trips == 4

    reference_envelope = json.loads(
        (out / "reference" / "record.json").read_text(encoding="utf-8")
    )["source_record"]
    assert reference_envelope["contract"] == store.SF1A_REFERENCE_RECORD_CONTRACT
    assert reference_envelope["record"] == expected_reference.to_dict()
    receptor_envelope = json.loads(
        (out / "receptor" / "record.json").read_text(encoding="utf-8")
    )["source_record"]
    assert receptor_envelope["contract"] == prep.PREPARATION_CONTRACT
    assert receptor_envelope["target_id"] == prep.TARGET_ID

    return {
        "file_count_checked": len(expected_files),
        "manifest_complete": verification["complete"],
        "manifest_status": verification["status"],
        "artifact_file_count": verification["artifact_file_count"],
        "candidate_count": len(loaded.ligand_records),
        "record_round_trips": record_round_trips,
        "coordinate_round_trips": coordinate_round_trips,
        "receptor_record_verified": True,
        "reference_record_verified": True,
    }


def _verify_tamper_rejection(out: Path, base: Path) -> dict[str, Any]:
    tampered = base / "tampered"
    shutil.copytree(out, tampered)
    coordinates = tampered / "receptor" / "coordinates.npy"
    data = bytearray(coordinates.read_bytes())
    data[-1] ^= 0x01
    coordinates.write_bytes(bytes(data))

    tamper_code = None
    try:
        store.load_sf1a_run(tampered)
    except prep.PreparationError as exc:
        tamper_code = exc.code
    assert tamper_code == store.ARTIFACT_MANIFEST_INVALID

    missing = base / "missing"
    shutil.copytree(out, missing)
    (missing / "artifact_manifest.json").unlink()
    missing_code = None
    try:
        store.load_sf1a_run(missing)
    except prep.PreparationError as exc:
        missing_code = exc.code
    assert missing_code == store.ARTIFACT_MANIFEST_MISSING

    return {
        "tampered_coordinate_code": tamper_code,
        "missing_manifest_code": missing_code,
    }


def _verify_failure_accounting(out: Path, result: Any) -> dict[str, Any]:
    assert result.status == "PARTIAL"
    assert result.completed_count == 3
    assert result.failed_count == 1
    assert [failure.candidate_id for failure in result.failures] == [FAILED_CANDIDATE]
    assert result.failures[0].error_code == runner.CANDIDATE_ARTIFACT_PERSISTENCE_FAILED
    assert not (out / "ligands" / FAILED_CANDIDATE).exists()

    ledger = json.loads((out / "failure_ledger.json").read_text(encoding="utf-8"))
    assert ledger["failed_count"] == 1
    assert ledger["failures"][0]["candidate_id"] == FAILED_CANDIDATE
    assert (
        ledger["failures"][0]["error_code"]
        == runner.CANDIDATE_ARTIFACT_PERSISTENCE_FAILED
    )

    manifest = json.loads((out / "artifact_manifest.json").read_text(encoding="utf-8"))
    assert manifest["complete"] is False
    assert manifest["status"] == "PARTIAL"
    entry = manifest["candidates"][FAILED_CANDIDATE]
    assert entry["status"] == "FAILED"
    assert entry["artifact"] is None
    assert entry["failure_recorded_in_failure_ledger"] is True
    assert FAILED_CANDIDATE not in manifest["molecule_digests"]["ligands"]
    assert manifest["counts"]["completed_candidates"] == 3
    assert manifest["counts"]["failed_candidates"] == 1

    verification = store.verify_artifact_manifest(out)
    assert verification["valid"] is True
    assert verification["complete"] is False
    assert verification["failure_count"] == 1

    loader_code = None
    try:
        store.load_sf1a_run(out)
    except prep.PreparationError as exc:
        loader_code = exc.code
    assert loader_code == store.ARTIFACT_MANIFEST_INCOMPLETE

    artifact_reference = json.loads((out / "result.json").read_text(encoding="utf-8"))[
        "artifacts"
    ]
    assert artifact_reference["complete"] is False
    assert artifact_reference["status"] == "PARTIAL"
    assert artifact_reference["candidate_statuses"][FAILED_CANDIDATE] == "FAILED"

    return {
        "run_status": result.status,
        "completed_candidates": result.completed_count,
        "failed_candidates": result.failed_count,
        "failed_candidate": FAILED_CANDIDATE,
        "failure_code": ledger["failures"][0]["error_code"],
        "failure_recorded_in_ledger": True,
        "manifest_complete": manifest["complete"],
        "manifest_status": manifest["status"],
        "loader_rejection_code": loader_code,
        "result_artifact_reference_complete": artifact_reference["complete"],
    }


def main() -> int:
    assert (
        molecule_artifact.MOLECULE_ARTIFACT_CONTRACT
        == "r7-sf1a-molecule-artifact/1.0.0"
    )
    ligand = _embed_ligand()
    receptor = _embed_receptor()
    reference = Chem.RemoveHs(ligand)
    assert reference.GetNumAtoms() == 18

    with tempfile.TemporaryDirectory(prefix="r7-sf1a-store-w10-") as raw:
        base = Path(raw)
        source_paths = {
            field: (base / f"synthetic-{field}.txt")
            for field in runner.SOURCE_BINDING_FIELDS
        }
        for path in source_paths.values():
            path.write_text("synthetic source binding for Wave 10 evidence\n")

        real_verify = runner.verify_source_bindings

        def fake_verify(
            approval: runner.SF1AApprovalArtifact | None,
            *,
            source_paths: dict[str, Path] | None = None,
        ) -> None:
            real_verify(
                approval,
                source_paths=(
                    source_paths if source_paths is not None else dict(globals_paths)
                ),
            )

        globals_paths = dict(source_paths)
        runner.verify_source_bindings = fake_verify
        try:
            complete_binding = ligand, receptor, reference
            result, out = _run(
                base / "complete",
                source_paths,
                *complete_binding,
                claim_name="claim.json",
                nonce="nonce-synthetic-w10-store-complete",
            )
            complete_summary = _verify_complete_run(out, result)
            tamper_summary = _verify_tamper_rejection(out, base / "complete")

            failed_base = base / "failure"
            failed_base.mkdir()
            failed_result, failed_out = _run(
                failed_base,
                source_paths,
                *complete_binding,
                claim_name="claim.json",
                nonce="nonce-synthetic-w10-store-failure",
                fail_candidate=FAILED_CANDIDATE,
            )
            failure_summary = _verify_failure_accounting(failed_out, failed_result)
        finally:
            runner.verify_source_bindings = real_verify

        document = {
            "contract": "r7-sf1a-artifact-store-evidence/1.0.0",
            "status": "PASSED",
            "synthetic_only": True,
            "real_casf_files_loaded": 0,
            "evaluator_calls_delta": 0,
            "store_contract": store.SF1A_ARTIFACT_STORE_CONTRACT,
            "manifest_contract": store.SF1A_ARTIFACT_MANIFEST_CONTRACT,
            "molecule_artifact_contract": (
                molecule_artifact.MOLECULE_ARTIFACT_CONTRACT
            ),
            "complete_run": complete_summary,
            "tamper_rejection": tamper_summary,
            "failure_accounting": failure_summary,
        }
    output = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else (Path(__file__).resolve().parent / "artifact-store-verification.json")
    )
    output.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
