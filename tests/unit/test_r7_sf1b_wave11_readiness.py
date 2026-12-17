"""Static/synthetic tests for the SF-1B Wave 11 readiness checker.

The SF-1A artifact fixture is written exclusively under ``tmp_path``.  Its
``.npy`` payloads are deliberately not valid NumPy arrays, proving the
readiness checker inspects only ``artifact_manifest.json`` and file metadata.
No real CASF/PDB/SDF/pickle input is opened and no native scorer is called.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = REPO_ROOT / "tools" / "r7" / "check_sf1b_readiness.py"
EXPECTED_CANDIDATES = (
    "1gpk_159",
    "1gpk_182",
    "1gpk_194",
    "1gpk_231",
)

_spec = importlib.util.spec_from_file_location(
    "check_sf1b_readiness_w11", TOOL_PATH
)
assert _spec is not None and _spec.loader is not None
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _write(root: Path, relative: str, payload: bytes) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def _artifact_metadata(
    *,
    prefix: str,
    file_digests: dict[str, dict[str, Any]],
    atom_count: int,
    heavy_atom_count: int,
    explicit_hydrogen_count: int,
    bond_count: int,
) -> dict[str, Any]:
    return {
        "atom_count": atom_count,
        "bond_count": bond_count,
        "charge_sha256": _sha256(f"synthetic-charge:{prefix}".encode()),
        "contract": "r7-sf1a-molecule-artifact/1.0.0",
        "coordinates_sha256": _sha256(
            f"synthetic-coordinates:{prefix}".encode()
        ),
        "explicit_hydrogen_count": explicit_hydrogen_count,
        "file_sha256": {
            "coordinates.npy": file_digests[
                f"{prefix}/coordinates.npy"
            ]["sha256"],
            "record.json": file_digests[f"{prefix}/record.json"]["sha256"],
            "topology.json": file_digests[f"{prefix}/topology.json"][
                "sha256"
            ],
        },
        "heavy_atom_count": heavy_atom_count,
        "identity_sha256": _sha256(f"synthetic-identity:{prefix}".encode()),
        "residue_identity_sha256": _sha256(
            f"synthetic-residue:{prefix}".encode()
        ),
        "topology_sha256": file_digests[f"{prefix}/topology.json"]["sha256"],
    }


def _make_sf1a_run(tmp_path: Path) -> Path:
    run = tmp_path / "sf1a-run"
    run.mkdir()

    paths = [
        "approval.json",
        "claim_receipt.json",
        "failure_ledger.json",
        "progress.json",
        "receptor_reference.json",
        "result.json",
        "receptor/topology.json",
        "receptor/coordinates.npy",
        "receptor/record.json",
        "reference/topology.json",
        "reference/coordinates.npy",
        "reference/record.json",
    ]
    for candidate_id in EXPECTED_CANDIDATES:
        paths.append(f"candidate_arrays/{candidate_id}.json")
        for filename in ("topology.json", "coordinates.npy", "record.json"):
            paths.append(f"ligands/{candidate_id}/{filename}")

    payloads: dict[str, bytes] = {}
    for relative in paths:
        if relative.endswith("coordinates.npy"):
            payload = (
                b"SYNTHETIC-NOT-A-REAL-NPY-PAYLOAD:" + relative.encode()
            )
        elif relative.endswith(".json"):
            payload = json.dumps(
                {"synthetic": True, "path": relative},
                sort_keys=True,
            ).encode()
        else:  # pragma: no cover - all generated paths are json/npy
            payload = b"synthetic"
        payloads[relative] = payload
        _write(run, relative, payload)

    file_digests = {
        relative: {
            "sha256": _sha256(payload),
            "size": len(payload),
        }
        for relative, payload in payloads.items()
    }

    candidate_artifacts = {
        candidate_id: _artifact_metadata(
            prefix=f"ligands/{candidate_id}",
            file_digests=file_digests,
            atom_count=prep.EXPECTED_CANDIDATE_ATOM_COUNT,
            heavy_atom_count=prep.APPROVED_HEAVY_ATOM_COUNT,
            explicit_hydrogen_count=prep.EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT,
            bond_count=39,
        )
        for candidate_id in EXPECTED_CANDIDATES
    }
    receptor_artifact = _artifact_metadata(
        prefix="receptor",
        file_digests=file_digests,
        atom_count=42,
        heavy_atom_count=42,
        explicit_hydrogen_count=0,
        bond_count=44,
    )
    reference_artifact = _artifact_metadata(
        prefix="reference",
        file_digests=file_digests,
        atom_count=prep.REFERENCE_LIGAND_ATOM_COUNT,
        heavy_atom_count=prep.REFERENCE_LIGAND_ATOM_COUNT,
        explicit_hydrogen_count=0,
        bond_count=0,
    )

    candidates = {
        candidate_id: {
            "artifact": candidate_artifacts[candidate_id],
            "artifact_directory": f"ligands/{candidate_id}",
            "candidate_id": candidate_id,
            "failure": None,
            "failure_recorded_in_failure_ledger": False,
            "status": "COMPLETED",
        }
        for candidate_id in EXPECTED_CANDIDATES
    }
    manifest = {
        "contract": "r7-sf1a-artifact-manifest/1.0.0",
        "store_contract": "r7-sf1a-artifact-store/1.0.0",
        "run_identity": {
            "approval_id": "r7-sf1a-synthetic-001",
            "approval_nonce": "synthetic-nonce",
            "approval_sha256": _sha256(b"synthetic-approval-identity"),
            "candidate_ids": list(EXPECTED_CANDIDATES),
            "claim_sha256": _sha256(b"synthetic-claim-identity"),
            "preparation_policy": prep.DEFAULT_PREPARATION_POLICY,
            "target_id": "1gpk",
        },
        "status": "COMPLETED",
        "complete": True,
        "required_candidate_ids": list(EXPECTED_CANDIDATES),
        "candidates": candidates,
        "candidate_statuses": {
            candidate_id: "COMPLETED"
            for candidate_id in EXPECTED_CANDIDATES
        },
        "receptor": {
            "artifact": receptor_artifact,
            "artifact_directory": "receptor",
            "target_id": "1gpk",
        },
        "reference": {
            "artifact": reference_artifact,
            "artifact_directory": "reference",
            "ligand_key": prep.REFERENCE_LIGAND_KEY,
            "record": {
                "atom_count": prep.REFERENCE_LIGAND_ATOM_COUNT,
                "coordinate_frame": "CARTESIAN_FROZEN_COMPLEX",
                "frame_complex_sha256": prep.FRAME_COMPLEX_SHA256,
                "frame_evidence_contract": "r7-1b6-frame-evidence/1.0.0",
                "frame_freeze_sha256": prep.FRAME_FREEZE_SHA256,
                "ligand_key": prep.REFERENCE_LIGAND_KEY,
                "mapping_sha256": prep.REFERENCE_MAPPING_SHA256,
                "target_id": "1gpk",
            },
        },
        "molecule_digests": {
            "ligands": candidate_artifacts,
            "receptor": receptor_artifact,
            "reference": reference_artifact,
        },
        "approval_file_sha256": file_digests["approval.json"]["sha256"],
        "claim_receipt_file_sha256": file_digests["claim_receipt.json"][
            "sha256"
        ],
        "result_file_sha256": file_digests["result.json"]["sha256"],
        "failure_ledger_file_sha256": file_digests["failure_ledger.json"][
            "sha256"
        ],
        "result_sha256": _sha256(b"synthetic-result-digest"),
        "failure_ledger_digest_sha256": _sha256(
            b"synthetic-failure-ledger-digest"
        ),
        "file_digests": file_digests,
        "artifact_files": [
            {
                "path": relative,
                "sha256": file_digests[relative]["sha256"],
                "size": file_digests[relative]["size"],
            }
            for relative in sorted(file_digests)
        ],
        "counts": {
            "artifact_files": len(file_digests),
            "completed_candidates": 4,
            "failed_candidates": 0,
            "not_run_candidates": 0,
            "required_candidates": 4,
        },
    }
    (run / "artifact_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    return run


def _rewrite_manifest(run: Path, mutate: Any) -> None:
    manifest_path = run / "artifact_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    mutate(manifest)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def test_synthetic_complete_artifact_is_ready(tmp_path: Path) -> None:
    run = _make_sf1a_run(tmp_path)

    report = tool.check_sf1b_readiness(run)

    assert report["status"] == "READY"
    assert report["ready"] is True
    assert report["artifact_state"] == "READY"
    assert report["reasons"] == []
    assert report["evaluator_calls"] == 0
    assert report["cumulative_evaluator_calls"] == 104
    assert report["scorer_called"] is False
    assert report["real_molecular_input_opened"] is False
    assert report["read_payload_files"] is False
    assert report["native_worker"]["blocked"] is True
    assert report["native_worker"]["blocked_code"] == (
        "REAL_SCORER_GATE_MISSING"
    )
    assert report["sf1a_artifacts"]["artifact_count"] == 28
    assert all(check["ok"] for check in report["checks"])


def test_checker_never_reads_artifact_payload_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _make_sf1a_run(tmp_path)
    manifest_path = run / "artifact_manifest.json"
    original_read_bytes = Path.read_bytes

    def guarded_read_bytes(path: Path) -> bytes:
        if path == manifest_path:
            return original_read_bytes(path)
        if run in path.parents:
            raise AssertionError(
                f"readiness checker read artifact payload: {path}"
            )
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)

    report = tool.check_sf1b_readiness(run)

    assert report["status"] == "READY"
    assert report["read_payload_files"] is False


def test_missing_run_dir_is_not_ready_exit_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "does-not-exist"
    json_out = tmp_path / "readiness.json"

    exit_code = tool.main(
        ["--run-dir", str(missing), "--json-out", str(json_out)]
    )

    assert exit_code == 0
    assert "SF1B_READINESS status=NOT_READY" in capsys.readouterr().out
    report = json.loads(json_out.read_text(encoding="utf-8"))
    assert report["status"] == "NOT_READY"
    assert report["ready"] is False
    assert report["artifact_state"] == "NOT_READY"
    assert any("not present" in reason for reason in report["reasons"])
    assert report["evaluator_calls"] == 0
    assert report["cumulative_evaluator_calls"] == 104


def test_incomplete_manifest_is_not_ready(tmp_path: Path) -> None:
    run = _make_sf1a_run(tmp_path)

    def mark_running(manifest: dict[str, Any]) -> None:
        manifest["complete"] = False
        manifest["status"] = "RUNNING"

    _rewrite_manifest(run, mark_running)

    report = tool.check_sf1b_readiness(run)

    assert report["status"] == "NOT_READY"
    assert report["ready"] is False
    assert report["artifact_state"] == "NOT_READY"
    assert any(
        "SF-1A manifest is not complete" in reason
        for reason in report["reasons"]
    )


def test_reference_mapping_pin_mismatch_is_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = _make_sf1a_run(tmp_path)

    def tamper_mapping(manifest: dict[str, Any]) -> None:
        manifest["reference"]["record"]["mapping_sha256"] = "0" * 64

    _rewrite_manifest(run, tamper_mapping)
    json_out = tmp_path / "readiness.json"

    exit_code = tool.main(
        ["--run-dir", str(run), "--json-out", str(json_out)]
    )

    assert exit_code == 1
    assert "SF1B_READINESS status=FAILED" in capsys.readouterr().out
    report = json.loads(json_out.read_text(encoding="utf-8"))
    assert report["status"] == "FAILED"
    assert report["ready"] is False
    assert report["artifact_state"] == "FAILED"
    assert any(
        "mapping_sha256" in reason for reason in report["reasons"]
    )


@pytest.mark.parametrize("mutation", ["target", "candidate_order"])
def test_target_or_candidate_mismatch_is_failed(
    tmp_path: Path, mutation: str
) -> None:
    run = _make_sf1a_run(tmp_path)

    if mutation == "target":
        _rewrite_manifest(
            run,
            lambda manifest: manifest["run_identity"].__setitem__(
                "target_id", "2abc"
            ),
        )
    else:
        _rewrite_manifest(
            run,
            lambda manifest: manifest["run_identity"].__setitem__(
                "candidate_ids", list(reversed(EXPECTED_CANDIDATES))
            ),
        )

    report = tool.check_sf1b_readiness(run)

    assert report["status"] == "FAILED"
    assert report["artifact_state"] == "FAILED"
    assert report["ready"] is False


def test_source_pins_entrypoints_and_native_block() -> None:
    source = tool.check_source_pins()

    assert source["ok"] is True
    assert source["reasons"] == []
    assert (
        source["contracts"]["sf1b_prepared_context_contract"]
        == "r7-sf1b-prepared-context/1.1.0"
    )
    assert (
        source["contracts"]["sf1b_prepared_run_context_contract"]
        == "r7-sf1b-prepared-run-context/1.0.0"
    )
    assert source["contracts"]["sf1b_approval_status"] == "HOLD"
    assert source["contracts"]["evaluator_global_calls_at_authoring"] == 104
    assert source["contracts"]["evaluator_calls_this_contract"] == 0
    assert source["contracts"]["evaluator_calls_allowed"] == 0
    assert source["reentry_cli_contract"] == "r7-sf1b-reentry/1.0.0"
    assert set(source["reentry_cli_options"]) >= {
        "--run-dir",
        "--out",
        "--expected-target",
        "--expected-candidates",
    }
    assert "betelgeuze_engine_v2" not in (
        source["worker_module_level_import_roots"]
    )
    assert "rdkit" not in source["worker_module_level_import_roots"]

    block = tool.check_real_scorer_blocked()

    assert block["ok"] is True
    assert block["blocked"] is True
    assert block["blocked_code"] == "REAL_SCORER_GATE_MISSING"
    assert block["is_production_seam"] is True
    assert block["scorer_called"] is False
