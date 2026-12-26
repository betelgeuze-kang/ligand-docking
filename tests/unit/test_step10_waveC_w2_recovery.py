"""Step 10 Wave 10C Phase A W2: API 5000 contract, checkpoint v2, recovery R1/R2/R3/R5/R6."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
import types
import urllib.error
import urllib.request

from fastapi.testclient import TestClient
import numpy as np
import pytest

import api.commercial_app as commercial_app
from api.commercial_app import create_app
from betelgeuze_app import docking_pipeline as dp

ROOT = Path(__file__).resolve().parents[2]
RECEPTOR_PDB = (
    "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\n"
    "END\n"
)
LIGAND_SDF = (
    "lig\n"
    "  test\n"
    "\n"
    "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
    "M  END\n"
)
ASG_RECEPTOR = ROOT / "tests/fixtures/prepared_peptide_v1/asg_heavy.pdb"
ETHANOL_SDF = ROOT / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf"
HIP_ILS_MODULE = "betelgeuze_engine_v2.docking.hip_ils_provider"


def _set_api_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")


def _fast_executor(calls: list[str] | None = None, *, coords: bool = False):
    def executor(receptor_path, ligand_path, out_dir, pocket=None, **kwargs):
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        if calls is not None:
            calls.append(out.name)
        score = -1.0 - len(calls or [])
        entry = {
            "rank": 1,
            "candidate_id": "c1",
            "score": score,
            "score_terms": {"total_score": score},
        }
        if coords:
            entry["coordinates"] = [
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [0.0, 1.0, 0.0],
            ]
        summary = {
            "status": "ok",
            "claim_safe": False,
            "ranking": [entry],
        }
        (out / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    return executor


def _wait_batch(
    client: TestClient,
    batch_id: str,
    *,
    timeout: float = 60.0,
    want_status: str | None = None,
) -> dict:
    deadline = time.monotonic() + timeout
    payload: dict = {}
    while time.monotonic() < deadline:
        response = client.get("/api/v1/docking/batches")
        assert response.status_code == 200, response.text
        matches = [
            item
            for item in response.json()["batches"]
            if item["batch_id"] == batch_id
        ]
        if not matches:
            time.sleep(0.02)
            continue
        payload = matches[0]
        if want_status is not None and payload.get("status") == want_status:
            return payload
        if payload.get("jobs") and all(
            job["progress"]["terminal"] for job in payload["jobs"]
        ):
            return payload
        time.sleep(0.02)
    raise AssertionError(f"batch {batch_id} did not finish: {payload!r}")


def _batch_payload(
    ligand_count: int = 1,
    *,
    vs_streaming: bool = True,
    vs_batch_size: int = 1,
    extra: dict | None = None,
) -> dict:
    payload = {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
        "ligands": [
            {"filename": f"ligand_{index}.sdf", "content": LIGAND_SDF}
            for index in range(ligand_count)
        ],
        "pocket": {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]},
        "vs_streaming": vs_streaming,
        "top_percent": 50.0,
        "vs_batch_size": vs_batch_size,
    }
    if extra:
        payload.update(extra)
    return payload


def _sqlite_checks(work_dir: Path) -> dict:
    db_path = work_dir / "jobs.sqlite3"
    with sqlite3.connect(db_path) as connection:
        integrity = connection.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]
        journal_mode = connection.execute(
            "PRAGMA journal_mode"
        ).fetchone()[0]
        running = connection.execute(
            "SELECT COUNT(*) FROM simulation_jobs WHERE status='running'"
        ).fetchone()[0]
        checkpoint_row = connection.execute(
            "PRAGMA wal_checkpoint(TRUNCATE)"
        ).fetchone()
    return {
        "integrity_check": str(integrity),
        "journal_mode": str(journal_mode).lower(),
        "running_rows": int(running),
        "wal_checkpoint": [int(value) for value in checkpoint_row],
    }


def _assert_sqlite_clean(work_dir: Path) -> dict:
    checks = _sqlite_checks(work_dir)
    assert checks["integrity_check"] == "ok", checks
    assert checks["journal_mode"] == "wal", checks
    assert checks["running_rows"] == 0, checks
    assert checks["wal_checkpoint"] == [0, 0, 0], checks
    return checks


def _checkpoint_lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _install_fake_provider(monkeypatch: pytest.MonkeyPatch) -> types.ModuleType:
    provider = types.ModuleType(HIP_ILS_MODULE)
    provider.probe = lambda: {
        "available": True,
        "fail_closed": False,
        "backend_status": "available",
        "error_code": None,
        "max_batch_ligands": 256,
        "max_batch_workgroups": 4096,
        "fallback_to_cpu": False,
    }
    provider.is_available = lambda: True
    provider.run_hip_ils_docking_batch = lambda cases, **kwargs: []
    provider.run_hip_ils_docking = lambda *args, **kwargs: {}
    monkeypatch.setitem(sys.modules, HIP_ILS_MODULE, provider)
    import betelgeuze_engine_v2.docking as docking_package

    monkeypatch.setattr(
        docking_package,
        "hip_ils_provider",
        provider,
        raising=False,
    )
    return provider


def test_vs_stream_max_ligands_5000_contract_and_5001_rejected_no_jobs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert commercial_app.VS_STREAM_MAX_LIGANDS == 5000
    assert len(commercial_app._normalize_batch_smiles(["C"] * 5000, max_ligands=5000)) == 5000
    with pytest.raises(ValueError, match="at most 5000"):
        commercial_app._normalize_batch_smiles(["C"] * 5001, max_ligands=5000)
    # Model-level boundary 5,000 accepted and 5,001 rejected without jobs.
    validated = commercial_app.DockingBatchSubmission.model_validate(
        _batch_payload(5000)
    )
    assert len(validated.ligands or []) == 5000
    with pytest.raises(Exception):
        commercial_app.DockingBatchSubmission.model_validate(
            _batch_payload(5001)
        )
    _set_api_env(monkeypatch)
    work_dir = tmp_path / "limit_api"
    calls: list[str] = []
    with TestClient(
        create_app(work_dir=work_dir, executor=_fast_executor(calls))
    ) as client:
        response = client.post(
            "/api/v1/docking/batches", json=_batch_payload(5001)
        )
        assert response.status_code == 422, response.text
        smiles_response = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {
                    "filename": "receptor.pdb",
                    "content": RECEPTOR_PDB,
                },
                "ligand_smiles": ["C"] * 5001,
                "vs_streaming": True,
                "pocket": {
                    "center": [0.0, 0.0, 0.0],
                    "size": [12.0, 12.0, 12.0],
                },
            },
        )
        assert smiles_response.status_code == 422, smiles_response.text
        assert client.get("/api/v1/docking/batches").json()["batches"] == []
    assert calls == []
    with sqlite3.connect(work_dir / "jobs.sqlite3") as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM simulation_jobs"
        ).fetchone()[0] == 0
    batches_dir = work_dir / "batches"
    assert not batches_dir.exists() or list(batches_dir.iterdir()) == []


def test_checkpoint_v2_preflight_error_codes_map_to_http_400_no_jobs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    work_dir = tmp_path / "preflight"
    checkpoint_dir = work_dir / "batch_checkpoints"
    checkpoint_dir.mkdir(parents=True)
    key = "ck_key"
    checkpoint_path = checkpoint_dir / f"{key}.vs_checkpoint.jsonl"
    legacy = (
        json.dumps(
            {
                "type": "header",
                "schema_id": "betelgeuze.step9_waveB_hip_ils_streamer/1.0.0",
                "signature_sha256": "legacy",
            }
        )
        + "\n"
    )
    corrupted = "not-json-line\n"
    header = dp.vs_build_checkpoint_header(
        case_ids=["old_job"],
        settings={"top_percent": 10.0},
        receptor_sha256="a" * 64,
        ligand_manifest_sha256=dp.vs_ligand_manifest_sha256(
            [("old_job", "b" * 64)]
        ),
        pocket_sha256="c" * 64,
        engine_build_sha256="d" * 64,
    )
    results = [
        {
            "case_id": "old_job",
            "status": "ok",
            "n_poses": 0,
            "top_k": [],
            "summary": {
                "total_mc_evals": 0,
                "total_workgroups": 0,
                "pack_factor": 1,
            },
        }
    ]
    batch_entry = {
        "type": "batch",
        "batch_index": 0,
        "case_ids": ["old_job"],
        "job_ids": ["old_job"],
        "results": results,
        "result_sha256": dp.vs_sha256_text(
            dp.vs_canonical_json_text(results)
        ),
    }
    valid_v2 = (
        dp.vs_canonical_json_text(header)
        + "\n"
        + dp.vs_canonical_json_text(batch_entry)
        + "\n"
    )
    duplicate = (
        dp.vs_canonical_json_text(header)
        + "\n"
        + dp.vs_canonical_json_text(batch_entry)
        + "\n"
        + dp.vs_canonical_json_text(batch_entry)
        + "\n"
    )
    cases = (
        (legacy, "checkpoint_version_mismatch"),
        (corrupted, "checkpoint_corrupted"),
        (duplicate, "checkpoint_duplicate_batch"),
        (valid_v2, "checkpoint_signature_mismatch"),
    )
    calls: list[str] = []
    with TestClient(
        create_app(work_dir=work_dir, executor=_fast_executor(calls))
    ) as client:
        for content, expected_code in cases:
            checkpoint_path.write_text(content, encoding="utf-8")
            response = client.post(
                "/api/v1/docking/batches",
                json=_batch_payload(
                    1,
                    vs_batch_size=1,
                    extra={"vs_checkpoint_key": key},
                ),
            )
            assert response.status_code == 400, (expected_code, response.text)
            body = response.json()
            assert body["error_code"] == expected_code, body
        assert client.get("/api/v1/docking/batches").json()["batches"] == []
    assert calls == []
    with sqlite3.connect(work_dir / "jobs.sqlite3") as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM simulation_jobs"
        ).fetchone()[0] == 0


def test_pipeline_passes_explicit_checkpoint_hashes_and_maps_checkpoint_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_provider(monkeypatch)
    from betelgeuze_engine_v2.docking import vs_batch_streamer as streamer

    recorded: dict = {}

    def fake_stream(cases, **kwargs):
        recorded.update(kwargs)
        return {
            "schema_id": streamer.STREAMER_SCHEMA_ID,
            "completed": True,
            "n_cases": len(cases),
            "n_completed": len(cases),
            "total_batches": 1,
            "batches_completed": 1,
            "batches_executed_this_call": 1,
            "effective_batch_size": 1,
            "max_wave_workgroups": 1,
            "results": [
                {
                    "case_id": case["case_id"],
                    "status": "ok",
                    "n_poses": 1,
                    "top_k": [
                        {
                            "total_score": -1.0,
                            "grid_energy": -0.5,
                            "translation": [0.0, 0.0, 0.0],
                            "quaternion": [1.0, 0.0, 0.0, 0.0],
                            "torsions": [],
                            "coordinates_sha256": "abc",
                            "score_terms": {"total_score": -1.0},
                        }
                    ],
                    "result_sha256": "hash",
                }
                for case in cases
            ],
            "results_sha256": "res",
            "checkpoint_sha256": "ck",
            "signature_sha256": "sig",
        }

    monkeypatch.setattr(streamer, "stream_vs_batch", fake_stream)
    out_dir = tmp_path / "job_out"
    pocket = {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]}
    result = dp.run_hip_ils_docking_batch_pipeline(
        ASG_RECEPTOR,
        [
            {
                "job_id": "job_a",
                "out_dir": str(out_dir),
                "ligand_path": str(ETHANOL_SDF),
            }
        ],
        pocket=pocket,
        top_k=1,
        refine=False,
        max_conformers=1,
        scorer_version="v2",
        search_engine="ils",
        ils_exhaustiveness=1,
        ils_mc_steps=0,
        ils_n_polish=1,
        ils_thread_count=1,
        search_backend="hip_ils",
        grid_precision="f32",
        vs_streaming=True,
        checkpoint_path=tmp_path / "ck.jsonl",
        vs_batch_size=1,
        vs_hits_csv_path=tmp_path / "vs_hits.csv",
        enrichment_ready_path=tmp_path / "enrichment_ready.json",
        vs_engine_build_sha256="e" * 64,
        vs_store_top_pose_coords=False,
    )
    assert result["provider_summary"]["entrypoint"] == "stream_vs_batch"
    assert recorded["receptor_sha256"] == dp.vs_sha256_file(ASG_RECEPTOR)
    assert recorded["ligand_manifest_sha256"] == dp.vs_ligand_manifest_sha256(
        [("job_a", dp.vs_sha256_file(ETHANOL_SDF))]
    )
    assert recorded["pocket_sha256"] == dp.vs_canonical_pocket_sha256(pocket)
    assert recorded["engine_build_sha256"] == "e" * 64
    assert recorded["store_top_pose_coords"] is False
    assert recorded["receptor_path"] == str(ASG_RECEPTOR)
    assert recorded["pocket"] == pocket
    assert "rescorer_r4_weights_path" not in recorded
    # CheckpointError code mapping is fail-closed on the pipeline boundary.
    class CheckpointError(ValueError):
        pass

    def raising_stream(cases, **kwargs):
        raise CheckpointError(
            "checkpoint_signature_mismatch: synthetic mismatch"
        )

    monkeypatch.setattr(streamer, "stream_vs_batch", raising_stream)
    with pytest.raises(dp.DockingPipelineError) as exc_info:
        dp.run_hip_ils_docking_batch_pipeline(
            ASG_RECEPTOR,
            [
                {
                    "job_id": "job_b",
                    "out_dir": str(tmp_path / "job_out_b"),
                    "ligand_path": str(ETHANOL_SDF),
                }
            ],
            pocket=pocket,
            top_k=1,
            refine=False,
            max_conformers=1,
            scorer_version="v2",
            search_engine="ils",
            ils_exhaustiveness=1,
            ils_mc_steps=0,
            ils_n_polish=1,
            ils_thread_count=1,
            search_backend="hip_ils",
            grid_precision="f32",
            vs_streaming=True,
            checkpoint_path=tmp_path / "ck_err.jsonl",
            vs_batch_size=1,
        )
    assert exc_info.value.error_code == "checkpoint_signature_mismatch"


def test_cpu_r4_checkpoint_v2_binds_weights_and_feature_schema(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    calls: list[str] = []
    work_dir = tmp_path / "r4_v2"
    with TestClient(
        create_app(work_dir=work_dir, executor=_fast_executor(calls))
    ) as client:
        response = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(
                1,
                vs_batch_size=1,
                extra={"rescorer_model": "r4"},
            ),
        )
        assert response.status_code == 202, response.text
        batch = _wait_batch(client, response.json()["batch_id"])
        assert batch["status"] == "succeeded", batch
        job_id = batch["job_ids"][0]
    checkpoint_path = work_dir / "batch_checkpoints" / (
        batch["batch_id"] + ".vs_checkpoint.jsonl"
    )
    lines = _checkpoint_lines(checkpoint_path)
    header = json.loads(lines[0])
    for field in dp.VS_CHECKPOINT_REQUIRED_HEADER_FIELDS:
        assert field in header
    assert header["schema_id"] == dp.VS_CHECKPOINT_SCHEMA_ID
    assert header["checkpoint_format_version"] == dp.VS_CHECKPOINT_FORMAT_VERSION
    assert header["receptor_sha256"] == hashlib.sha256(
        RECEPTOR_PDB.encode("utf-8")
    ).hexdigest()
    assert header["ligand_manifest_sha256"] == dp.vs_ligand_manifest_sha256(
        [(job_id, hashlib.sha256(LIGAND_SDF.encode("utf-8")).hexdigest())]
    )
    assert header["pocket_sha256"] == dp.vs_canonical_pocket_sha256(
        {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]}
    )
    assert header["engine_build_sha256"] == dp.vs_compute_engine_build_sha256()
    weights_path = Path(dp.r4_rescorer_availability()["weights_path"])
    assert header["rescorer_weights_sha256"] == dp.vs_sha256_file(weights_path)
    module = __import__(
        "betelgeuze_engine_v2.docking.rescorer_r4_pose_vs",
        fromlist=["SCHEMA_ID"],
    )
    assert header["feature_schema_version"] == module.SCHEMA_ID
    assert header["store_top_pose_coords"] is False
    assert header["signature_sha256"] == dp.vs_sha256_text(
        dp.vs_canonical_json_text(header["signature"])
    )
    loaded = dp.vs_load_checkpoint_v2(checkpoint_path)
    assert loaded["header"] == header
    _assert_sqlite_clean(work_dir)


def test_checkpoint_v2_store_top_pose_coords_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    work_dir = tmp_path / "coords"
    calls: list[str] = []
    with TestClient(
        create_app(
            work_dir=work_dir,
            executor=_fast_executor(calls, coords=True),
        )
    ) as client:
        response = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(
                1,
                vs_batch_size=1,
                extra={"store_top_pose_coords": True},
            ),
        )
        assert response.status_code == 202, response.text
        batch = _wait_batch(client, response.json()["batch_id"])
        assert batch["status"] == "succeeded", batch
    checkpoint_path = work_dir / "batch_checkpoints" / (
        batch["batch_id"] + ".vs_checkpoint.jsonl"
    )
    loaded = dp.vs_load_checkpoint_v2(checkpoint_path)
    assert loaded["header"]["store_top_pose_coords"] is True
    batch_entry = loaded["batches"][0]
    coords = batch_entry["results"][0]["top_k"][0]["coordinates"]
    assert np.asarray(coords).shape == (3, 3)
    coords_array = np.asarray(coords, dtype=np.float64)
    assert np.array_equal(
        coords_array,
        np.asarray(np.float32(coords_array), dtype=np.float64),
    )
    # Remove coordinates, recompute result hash: loader must fail closed.
    tampered = dict(batch_entry)
    results = [dict(item) for item in batch_entry["results"]]
    results[0] = dict(results[0])
    results[0]["top_k"] = [dict(results[0]["top_k"][0])]
    results[0]["top_k"][0].pop("coordinates")
    tampered["results"] = results
    tampered["result_sha256"] = dp.vs_sha256_text(
        dp.vs_canonical_json_text(results)
    )
    lines = _checkpoint_lines(checkpoint_path)
    lines[1] = dp.vs_canonical_json_text(tampered)
    checkpoint_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(dp.VsCheckpointContractError) as exc_info:
        dp.vs_load_checkpoint_v2(checkpoint_path)
    assert exc_info.value.error_code == "checkpoint_corrupted"
    _assert_sqlite_clean(work_dir)


def test_r1_same_process_clean_interrupt_and_resume_cpu_streaming(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    work_dir = tmp_path / "r1"
    first_calls: list[str] = []
    chunk0_done = threading.Event()
    release = threading.Event()

    def interrupting_executor(receptor_path, ligand_path, out_dir, pocket=None, **kwargs):
        first_calls.append(Path(out_dir).name)
        if len(first_calls) == 2:
            chunk0_done.set()
            release.wait(timeout=10.0)
            raise RuntimeError("simulated clean interrupt")
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        summary = {
            "status": "ok",
            "claim_safe": False,
            "ranking": [
                {
                    "rank": 1,
                    "candidate_id": "c1",
                    "score": -2.0,
                    "score_terms": {"total_score": -2.0},
                }
            ],
        }
        (out / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    app1 = create_app(work_dir=work_dir, executor=interrupting_executor)
    with TestClient(app1) as client1:
        response = client1.post(
            "/api/v1/docking/batches",
            json=_batch_payload(3, vs_batch_size=1),
        )
        assert response.status_code == 202, response.text
        batch_id = response.json()["batch_id"]
        job_ids = response.json()["job_ids"]
        assert chunk0_done.wait(timeout=10.0)
        runtime1 = commercial_app._get_runtime(app1)
        runtime1.stop_event.set()
        release.set()
        time.sleep(0.2)
    recovery_calls: list[str] = []
    app2 = create_app(
        work_dir=work_dir, executor=_fast_executor(recovery_calls)
    )
    with TestClient(app2) as client2:
        batch = _wait_batch(client2, batch_id)
        assert batch["status"] == "succeeded", batch
        assert batch["vs_streaming"]["batches_resumed"] == 1
        assert batch["vs_streaming"]["batches_executed"] == 2
        assert job_ids[0] not in recovery_calls
        assert len(recovery_calls) == 2
        assert len(set(recovery_calls)) == 2
    assert len(first_calls) == 2
    assert first_calls[0] == job_ids[0]
    for job_id in job_ids:
        assert (work_dir / "jobs" / job_id / "summary.json").is_file()
    checkpoint_path = work_dir / "batch_checkpoints" / (
        batch_id + ".vs_checkpoint.jsonl"
    )
    loaded = dp.vs_load_checkpoint_v2(checkpoint_path)
    result_ids = [
        result["case_id"]
        for entry in loaded["batches"].values()
        for result in entry["results"]
    ]
    assert sorted(result_ids) == sorted(job_ids)
    assert len(result_ids) == len(set(result_ids)) == 3
    assert _assert_sqlite_clean(work_dir)["running_rows"] == 0


def test_r2_worker_subprocess_sigkill_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    work_dir = tmp_path / "r2"
    work_dir.mkdir()
    script = tmp_path / "r2_worker.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import json, os, time
            from pathlib import Path
            from fastapi.testclient import TestClient
            import sys
            sys.path.insert(0, {str(ROOT)!r})
            from api.commercial_app import create_app

            work = Path(os.environ["W10C_WORK"])
            marker = work / "second_started"
            payload = json.loads(Path(os.environ["W10C_PAYLOAD"]).read_text())
            calls = []
            def slow_executor(receptor_path, ligand_path, out_dir, pocket=None, **kwargs):
                calls.append(Path(out_dir).name)
                if len(calls) == 2:
                    marker.write_text("started")
                    time.sleep(60)
                out = Path(out_dir)
                out.mkdir(parents=True, exist_ok=True)
                summary = {{"status": "ok", "claim_safe": False,
                    "ranking": [{{"rank": 1, "candidate_id": "c1",
                                 "score": -2.0,
                                 "score_terms": {{"total_score": -2.0}}}}]}}
                (out / "summary.json").write_text(json.dumps(summary))
                return summary
            with TestClient(create_app(work_dir=work, executor=slow_executor)) as client:
                response = client.post("/api/v1/docking/batches", json=payload)
                assert response.status_code == 202, response.text
                (work / "submitted.json").write_text(
                    json.dumps(response.json())
                )
                while True:
                    time.sleep(1)
            """
        ),
        encoding="utf-8",
    )
    payload_path = tmp_path / "payload.json"
    payload_path.write_text(json.dumps(_batch_payload(3, vs_batch_size=1)))
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PRODUCT_API_AUTH_REQUIRED": "0",
        "PRODUCT_API_RATE_LIMIT_PER_MINUTE": "0",
        "PRODUCT_API_TENANT_DAILY_QUOTA": "0",
        "W10C_WORK": str(work_dir),
        "W10C_PAYLOAD": str(payload_path),
    }
    proc = subprocess.Popen(
        [sys.executable, str(script)],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30.0
        checkpoint_path = None
        while time.monotonic() < deadline:
            if (work_dir / "second_started").is_file():
                checkpoint_dir = work_dir / "batch_checkpoints"
                if checkpoint_dir.is_dir():
                    files = list(checkpoint_dir.glob("*.vs_checkpoint.jsonl"))
                    if files and len(_checkpoint_lines(files[0])) >= 2:
                        checkpoint_path = files[0]
                        break
            if proc.poll() is not None:
                raise AssertionError(
                    f"worker exited early rc={proc.returncode}"
                )
            time.sleep(0.05)
        assert checkpoint_path is not None
        assert len(_checkpoint_lines(checkpoint_path)) >= 2
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(timeout=10.0)
        assert proc.returncode != 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10.0)
    recovery_calls: list[str] = []
    with TestClient(
        create_app(
            work_dir=work_dir, executor=_fast_executor(recovery_calls)
        )
    ) as client:
        batches = client.get("/api/v1/docking/batches").json()["batches"]
        deadline = time.monotonic() + 30.0
        batch = batches[0]
        while time.monotonic() < deadline:
            batch = client.get("/api/v1/docking/batches").json()[
                "batches"
            ][0]
            if batch.get("status") == "succeeded":
                break
            time.sleep(0.05)
        assert batch["status"] == "succeeded", batch
        assert batch["vs_streaming"]["completed"] is True
        job_ids = batch["job_ids"]
        assert len(job_ids) == 3
        assert len(recovery_calls) == 2
        assert len(set(recovery_calls)) == 2
        assert job_ids[0] not in recovery_calls
        assert (work_dir / "batch_artifacts" / batch["batch_id"] / "vs_hits.csv").is_file()
        assert (
            work_dir
            / "batch_artifacts"
            / batch["batch_id"]
            / "enrichment_ready.json"
        ).is_file()
    loaded = dp.vs_load_checkpoint_v2(checkpoint_path)
    result_ids = [
        result["case_id"]
        for entry in loaded["batches"].values()
        for result in entry["results"]
    ]
    assert sorted(result_ids) == sorted(job_ids)
    _assert_sqlite_clean(work_dir)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_request(
    method: str,
    url: str,
    payload: dict | None = None,
    timeout: float = 5.0,
) -> tuple[int, bytes]:
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        url, data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read()


def _wait_server_ready(port: int, proc: subprocess.Popen, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/api/v1/health"
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError(f"server exited early rc={proc.returncode}")
        try:
            status, _body = _http_request("GET", url, timeout=1.0)
            if status == 200:
                return
        except Exception:
            pass
        time.sleep(0.05)
    raise AssertionError("server did not become ready")


def _write_server_script(path: Path) -> None:
    path.write_text(
        textwrap.dedent(
            f"""
            import json, os, time
            from pathlib import Path
            import sys
            sys.path.insert(0, {str(ROOT)!r})
            import uvicorn
            from api.commercial_app import create_app

            work = Path(os.environ["W10C_WORK"])
            port = int(os.environ["W10C_PORT"])
            mode = os.environ["W10C_MODE"]
            executed = work / "executed_markers"
            executed.mkdir(parents=True, exist_ok=True)
            def executor(receptor_path, ligand_path, out_dir, pocket=None, **kwargs):
                out = Path(out_dir)
                marker = executed / out.name
                marker.write_text("1")
                count = len(list(executed.iterdir()))
                if mode == "slow" and count == 2:
                    (work / "second_started").write_text("started")
                    time.sleep(60)
                out.mkdir(parents=True, exist_ok=True)
                summary = {{"status": "ok", "claim_safe": False,
                    "ranking": [{{"rank": 1, "candidate_id": "c1",
                                 "score": -2.0,
                                 "score_terms": {{"total_score": -2.0}}}}]}}
                (out / "summary.json").write_text(json.dumps(summary))
                return summary
            app = create_app(work_dir=work, executor=executor)
            uvicorn.run(app, host="127.0.0.1", port=port, log_level="error")
            """
        ),
        encoding="utf-8",
    )


def _start_server(
    script: Path,
    work_dir: Path,
    port: int,
    mode: str,
    log_path: Path,
) -> subprocess.Popen:
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PRODUCT_API_AUTH_REQUIRED": "0",
        "PRODUCT_API_RATE_LIMIT_PER_MINUTE": "0",
        "PRODUCT_API_TENANT_DAILY_QUOTA": "0",
        "W10C_WORK": str(work_dir),
        "W10C_PORT": str(port),
        "W10C_MODE": mode,
    }
    log = log_path.open("ab")
    proc = subprocess.Popen(
        [sys.executable, str(script)],
        cwd=str(ROOT),
        env=env,
        stdout=log,
        stderr=log,
    )
    log.close()
    _wait_server_ready(port, proc)
    return proc


def _stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10.0)


def test_r3_full_api_server_process_restart_recovery_durable_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    work_dir = tmp_path / "r3"
    work_dir.mkdir()
    script = tmp_path / "api_server.py"
    _write_server_script(script)
    log_path = tmp_path / "server.log"
    port1 = _free_port()
    proc1 = _start_server(script, work_dir, port1, "slow", log_path)
    try:
        status, body = _http_request(
            "POST",
            f"http://127.0.0.1:{port1}/api/v1/docking/batches",
            _batch_payload(3, vs_batch_size=1),
        )
        assert status == 202, body
        submitted = json.loads(body)
        batch_id = submitted["batch_id"]
        job_ids = submitted["job_ids"]
        deadline = time.monotonic() + 20.0
        checkpoint_path = None
        while time.monotonic() < deadline:
            if (work_dir / "second_started").is_file():
                files = list(
                    (work_dir / "batch_checkpoints").glob(
                        "*.vs_checkpoint.jsonl"
                    )
                )
                if files and len(_checkpoint_lines(files[0])) >= 2:
                    checkpoint_path = files[0]
                    break
            if proc1.poll() is not None:
                raise AssertionError("server1 exited early")
            time.sleep(0.05)
        assert checkpoint_path is not None
        assert len(_checkpoint_lines(checkpoint_path)) >= 2
        os.kill(proc1.pid, signal.SIGKILL)
        proc1.wait(timeout=10.0)
    finally:
        _stop_server(proc1)
    # Restart full server process: startup must recover SQLite + checkpoint v2.
    port2 = _free_port()
    proc2 = _start_server(script, work_dir, port2, "fast", log_path)
    try:
        deadline = time.monotonic() + 30.0
        batch: dict = {}
        while time.monotonic() < deadline:
            status, body = _http_request(
                "GET", f"http://127.0.0.1:{port2}/api/v1/docking/batches"
            )
            assert status == 200, body
            batches = json.loads(body)["batches"]
            batch = next(
                item for item in batches if item["batch_id"] == batch_id
            )
            if batch.get("status") == "succeeded":
                break
            time.sleep(0.05)
        assert batch["status"] == "succeeded", batch
        assert batch["vs_streaming"]["completed"] is True
        assert batch["vs_streaming"]["batches_resumed"] == 1
        status, csv_bytes = _http_request(
            "GET",
            f"http://127.0.0.1:{port2}/api/v1/docking/batches/{batch_id}/artifacts/vs_hits.csv",
        )
        assert status == 200, csv_bytes
        status, ready_bytes = _http_request(
            "GET",
            f"http://127.0.0.1:{port2}/api/v1/docking/batches/{batch_id}/artifacts/enrichment_ready.json",
        )
        assert status == 200, ready_bytes
        ready = json.loads(ready_bytes)
        assert ready["completed"] is True
        assert ready["counts"]["n_completed"] == 3
        assert ready["claim_safe"] is False
        rows = list(csv.DictReader(csv_bytes.decode("utf-8").splitlines()))
        assert len(rows) == 2
        assert all(row["claim_safe"] == "false" for row in rows)
        disk_csv = (
            work_dir
            / "batch_artifacts"
            / batch_id
            / "vs_hits.csv"
        ).read_bytes()
        disk_ready = (
            work_dir
            / "batch_artifacts"
            / batch_id
            / "enrichment_ready.json"
        ).read_bytes()
        assert disk_csv == csv_bytes
        assert disk_ready == ready_bytes
    finally:
        _stop_server(proc2)
    markers = sorted((work_dir / "executed_markers").iterdir())
    assert len(markers) == 3
    assert {marker.name for marker in markers} == set(job_ids)
    # Restart again and verify durable artifacts and clean state.
    port3 = _free_port()
    proc3 = _start_server(script, work_dir, port3, "fast", log_path)
    try:
        status, body = _http_request(
            "GET", f"http://127.0.0.1:{port3}/api/v1/docking/batches"
        )
        assert status == 200
        batch3 = next(
            item
            for item in json.loads(body)["batches"]
            if item["batch_id"] == batch_id
        )
        assert batch3["status"] == "succeeded"
        status, csv_again = _http_request(
            "GET",
            f"http://127.0.0.1:{port3}/api/v1/docking/batches/{batch_id}/artifacts/vs_hits.csv",
        )
        assert status == 200
        assert csv_again == disk_csv
    finally:
        _stop_server(proc3)
    _assert_sqlite_clean(work_dir)


def test_r5_injected_raw_sidecar_mismatch_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _install_fake_provider(monkeypatch)

    class _Prepared(list):
        pass

    def fake_prepare(cases, **kwargs):
        prepared = _Prepared(cases)
        prepared.ligand_meta = [
            {"case_id": case["case_id"]} for case in cases
        ]
        return prepared

    def fake_execute(prepared, grid=None, use_grid_cache=False, polish=True):
        results = []
        for case in prepared:
            ref = np.asarray(case["ref_coords"], dtype=np.float64)
            results.append(
                {
                    "poses": [
                        {
                            "coordinates": ref,
                            "translation": [0.0, 0.0, 0.0],
                            "quaternion": [1.0, 0.0, 0.0, 0.0],
                            "torsions": [],
                            "grid_energy": -1.0,
                            "total_score": -2.0,
                            "score_terms": {"total_score": -2.0},
                            "worker_id": 0,
                            "polish_evals": 1,
                        }
                    ],
                    "grid_build_ms": 1.0,
                    "grid_cache_hit": False,
                    "grid_precision": "f32",
                    "exhaustiveness": 1,
                    "mc_steps_per_worker": 0,
                    "total_mc_evals": 1,
                    "thread_count": 1,
                    "backend": "hip_ils",
                    "gpu_timings_ms": {"launch_count": 1},
                    "claim_safe": False,
                    "calibrated": False,
                    "scientifically_validated": False,
                }
            )
        return {
            "results": results,
            "summary": {
                "total_mc_evals": len(results),
                "total_workgroups": len(results) * 2,
                "pack_factor": 1,
                "grid_build_ms": 1.0,
                "search_kernel_ms": 1.0,
                "total_cpu_polish_ms": 0.1,
                "grid_bytes": 128,
            },
        }

    provider.prepare_hip_ils_batch = fake_prepare
    provider.execute_prepared_hip_ils = fake_execute
    checkpoint_path = tmp_path / "r5.jsonl"
    jobs = [
        {
            "job_id": f"r5_job_{index}",
            "out_dir": str(tmp_path / f"r5_out_{index}"),
            "ligand_path": str(ETHANOL_SDF),
        }
        for index in range(2)
    ]
    pocket = {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]}
    common_kwargs = {
        "pocket": pocket,
        "top_k": 1,
        "refine": False,
        "max_conformers": 1,
        "scorer_version": "v2",
        "search_engine": "ils",
        "ils_exhaustiveness": 1,
        "ils_mc_steps": 0,
        "ils_n_polish": 1,
        "ils_thread_count": 1,
        "search_backend": "hip_ils",
        "grid_precision": "f32",
        "vs_streaming": True,
        "checkpoint_path": checkpoint_path,
        "vs_batch_size": 1,
        "vs_hits_csv_path": tmp_path / "r5_vs_hits.csv",
        "enrichment_ready_path": tmp_path / "r5_enrichment.json",
    }
    first = dp.run_hip_ils_docking_batch_pipeline(
        ASG_RECEPTOR,
        jobs,
        vs_max_new_batches=1,
        **common_kwargs,
    )
    assert first["vs_streaming"]["completed"] is False
    raw_dir = dp.vs_raw_sidecar_dir(checkpoint_path)
    manifest_path = raw_dir / dp.VS_RAW_MANIFEST_FILENAME
    assert manifest_path.is_file()
    sidecars = sorted(
        path
        for path in raw_dir.glob("*.json")
        if path.name != dp.VS_RAW_MANIFEST_FILENAME
    )
    assert len(sidecars) == 1
    payload = json.loads(sidecars[0].read_text(encoding="utf-8"))
    payload["result"]["poses"][0]["total_score"] = -99.0
    sidecars[0].write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(dp.DockingPipelineError) as exc_info:
        dp.run_hip_ils_docking_batch_pipeline(
            ASG_RECEPTOR,
            jobs,
            **common_kwargs,
        )
    assert exc_info.value.error_code == "checkpoint_corrupted"
    assert "raw sidecar" in str(exc_info.value).lower()
    # Deleting the manifest also fails closed.
    manifest_path.unlink()
    with pytest.raises(dp.DockingPipelineError) as exc_info2:
        dp.run_hip_ils_docking_batch_pipeline(
            ASG_RECEPTOR,
            jobs,
            **common_kwargs,
        )
    assert exc_info2.value.error_code == "checkpoint_corrupted"


def _create_completed_cpu_batch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> tuple[Path, str, list[str]]:
    _set_api_env(monkeypatch)
    work_dir = tmp_path / name
    calls: list[str] = []
    with TestClient(
        create_app(work_dir=work_dir, executor=_fast_executor(calls))
    ) as client:
        response = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(2, vs_batch_size=1),
        )
        assert response.status_code == 202, response.text
        batch = _wait_batch(client, response.json()["batch_id"])
        assert batch["status"] == "succeeded", batch
        return work_dir, batch["batch_id"], batch["job_ids"]


@pytest.mark.parametrize("sabotage", ["missing_summary", "missing_vs_hits_csv"])
def test_r6_sqlite_vs_disk_artifact_mismatch_fail_closed_no_false_succeeded(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sabotage: str,
) -> None:
    work_dir, batch_id, job_ids = _create_completed_cpu_batch(
        tmp_path, monkeypatch, f"r6_{sabotage}"
    )
    if sabotage == "missing_summary":
        (work_dir / "jobs" / job_ids[0] / "summary.json").unlink()
    else:
        (
            work_dir / "batch_artifacts" / batch_id / "vs_hits.csv"
        ).unlink()
    with TestClient(create_app(work_dir=work_dir, executor=_fast_executor())) as client:
        response = client.get("/api/v1/docking/batches")
        assert response.status_code == 200, response.text
        batch = next(
            item
            for item in response.json()["batches"]
            if item["batch_id"] == batch_id
        )
        assert batch["status"] == "failed", batch
        assert batch["error_code"] == "vs_streaming_artifact_mismatch", batch
        assert batch["vs_streaming"]["status"] == "failed"
        assert batch["vs_streaming"]["error_code"] == "vs_streaming_artifact_mismatch"
        assert any(
            job["status"] == "failed" for job in batch["jobs"]
        )
        for job in batch["jobs"]:
            assert job["status"] != "succeeded"
            summary = job.get("summary")
            if isinstance(summary, dict):
                assert summary.get("error_code") == "vs_streaming_artifact_mismatch"
    with sqlite3.connect(work_dir / "jobs.sqlite3") as connection:
        completed_count = connection.execute(
            "SELECT COUNT(*) FROM simulation_jobs WHERE status='completed'"
        ).fetchone()[0]
        assert completed_count == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM simulation_jobs WHERE status='running'"
        ).fetchone()[0] == 0
    for job_id in job_ids:
        summary_path = work_dir / "jobs" / job_id / "summary.json"
        assert summary_path.is_file()
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        assert summary["status"] == "failed"
        assert summary["error_code"] == "vs_streaming_artifact_mismatch"
    _assert_sqlite_clean(work_dir)
