"""Step 10 Wave 10B W2: large-scale VS batch streaming API + stress tests."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import resource
import sqlite3
import sys
import time
import types

from fastapi.testclient import TestClient
import pytest

import api.commercial_app as commercial_app
from api.commercial_app import create_app
from api.job_store import SQLiteJobStore
from betelgeuze_app import docking_pipeline as dp

ROOT = Path(__file__).resolve().parents[2]
RECEPTOR_PDB = (
    "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\n"
    "END\n"
)
LIGAND_SDF = (
    "ligand\n"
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


def _wait_batch(
    client: TestClient, batch_id: str, timeout: float = 30.0
) -> dict:
    deadline = time.monotonic() + timeout
    payload: dict = {}
    while time.monotonic() < deadline:
        response = client.get("/api/v1/docking/batches")
        assert response.status_code == 200, response.text
        payload = next(
            (
                item
                for item in response.json()["batches"]
                if item["batch_id"] == batch_id
            ),
            {},
        )
        assert payload, f"batch {batch_id} missing"
        if payload["jobs"] and all(
            job["progress"]["terminal"] for job in payload["jobs"]
        ):
            return payload
        time.sleep(0.02)
    raise AssertionError(f"batch {batch_id} did not terminate: {payload!r}")


def test_vs_streaming_artifact_writer_top_percent_schema_and_validation(
    tmp_path: Path,
) -> None:
    records = [
        {
            "case_id": "a",
            "top_k": [
                {
                    "total_score": -2.0,
                    "score_terms": {"total_score": -2.0},
                    "vs_rank_score": 0.1,
                    "confidence_tier": "low",
                }
            ],
            "result_sha256": "ha",
        },
        {
            "case_id": "b",
            "top_k": [
                {
                    "total_score": -5.0,
                    "score_terms": {"total_score": -5.0},
                    "vs_rank_score": 0.9,
                    "confidence_tier": "high",
                }
            ],
            "result_sha256": "hb",
        },
        {
            "case_id": "c",
            "top_k": [
                {
                    "total_score": -1.0,
                    "score_terms": {"total_score": -1.0},
                    "vs_rank_score": 0.2,
                    "confidence_tier": "medium",
                }
            ],
            "result_sha256": "hc",
        },
        {
            "case_id": "d",
            "top_k": [
                {
                    "total_score": -3.0,
                    "score_terms": {"total_score": -3.0},
                    "vs_rank_score": 0.5,
                    "confidence_tier": "medium",
                }
            ],
            "result_sha256": "hd",
        },
    ]
    csv_path = tmp_path / "vs_hits.csv"
    json_path = tmp_path / "enrichment_ready.json"
    metadata = dp.write_vs_streaming_artifacts(
        records,
        vs_hits_csv_path=csv_path,
        enrichment_ready_path=json_path,
        top_percent=50.0,
        checkpoint_path=tmp_path / "ck.jsonl",
        checkpoint_sha256="ck-sha",
        batches_total=1,
        batches_executed=1,
        batches_resumed=0,
        n_cases=4,
        n_completed=4,
        completed=True,
        results_sha256="res-sha",
    )
    assert metadata["hits_count"] == 2
    assert [hit["case_id"] for hit in metadata["hits"]] == ["b", "d"]
    assert metadata["claim_safe"] is False
    assert metadata["enrichment_claim"] is False
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    assert [row["case_id"] for row in rows] == ["b", "d"]
    assert rows[0]["rank"] == "1"
    csv_header = csv_path.read_text(encoding="utf-8").splitlines()[0]
    for column in (
        "rank",
        "case_id",
        "score",
        "top_percent",
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
        "claim_safe",
    ):
        assert column in csv_header
    ready = json.loads(json_path.read_text(encoding="utf-8"))
    assert ready["schema"] == dp.VS_STREAMING_ARTIFACT_SCHEMA
    assert ready["enrichment_ready"] is True
    assert ready["hits_count"] == 2
    assert ready["counts"]["n_cases"] == 4
    assert ready["claim_safe"] is False
    assert ready["enrichment_claim"] is False
    for bad_percent in (0.0, -1.0, 100.1, float("nan")):
        with pytest.raises(ValueError):
            dp.write_vs_streaming_artifacts(
                records,
                vs_hits_csv_path=csv_path,
                enrichment_ready_path=json_path,
                top_percent=bad_percent,
            )
    empty = dp.write_vs_streaming_artifacts(
        [],
        vs_hits_csv_path=tmp_path / "empty.csv",
        enrichment_ready_path=tmp_path / "empty.json",
        top_percent=10.0,
        n_cases=0,
        n_completed=0,
        completed=True,
    )
    assert empty["hits_count"] == 0


def test_api_cpu_batch_vs_streaming_chunked_artifacts_and_wal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    calls: list[dict] = []

    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        calls.append(dict(kwargs))
        score = -1.0 - len(calls)
        summary = {
            "status": "ok",
            "claim_safe": False,
            "ranking": [
                {
                    "rank": 1,
                    "score": score,
                    "score_terms": {"total_score": score},
                }
            ],
        }
        (out_dir / "summary.json").write_text(json.dumps(summary))
        return summary

    work_dir = tmp_path / "api"
    with TestClient(create_app(work_dir=work_dir, executor=executor)) as client:
        # Invalid top_percent fails request validation without creating jobs.
        for bad in (0.0, 101.0):
            response = client.post(
                "/api/v1/docking/batches",
                json={
                    "receptor": {
                        "filename": "receptor.pdb",
                        "content": RECEPTOR_PDB,
                    },
                    "ligands": [
                        {"filename": "ligand.sdf", "content": LIGAND_SDF}
                    ],
                    "vs_streaming": True,
                    "top_percent": bad,
                },
            )
            assert response.status_code == 422, response.text
        submitted = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
                "ligands": [
                    {"filename": f"ligand_{index}.sdf", "content": LIGAND_SDF}
                    for index in range(5)
                ],
                "vs_streaming": True,
                "top_percent": 40.0,
                "vs_batch_size": 2,
            },
        )
        assert submitted.status_code == 202, submitted.text
        initial = submitted.json()
        assert initial["options"]["vs_streaming"] is True
        assert initial["options"]["top_percent"] == 40.0
        assert initial["options"]["vs_batch_size"] == 2
        batch = _wait_batch(client, initial["batch_id"])
        assert batch["status"] == "succeeded"
        assert batch["vs_streaming_enabled"] is True
        assert batch["hits_count"] == 2
        assert batch["batches_executed"] == 3
        assert batch["batches_resumed"] == 0
        assert batch["top_percent"] == 40.0
        assert len(batch["hits"]) == 2
        assert batch["counts"]["n_cases"] == 5
        assert batch["counts"]["n_completed"] == 5
        assert batch["checkpoint_path"]
        assert Path(batch["checkpoint_path"]).is_file()
        assert batch["checkpoint_sha256"]
        for job in batch["jobs"]:
            assert job["status"] == "succeeded"
            assert "vs_hits.csv" in job["artifacts"]
            assert "enrichment_ready.json" in job["artifacts"]
        batch_csv = client.get(
            f"/api/v1/docking/batches/{initial['batch_id']}/artifacts/vs_hits.csv"
        )
        assert batch_csv.status_code == 200
        rows = list(csv.DictReader(batch_csv.text.splitlines()))
        assert len(rows) == 2
        assert all(row["claim_safe"] == "false" for row in rows)
        job_csv = client.get(
            f"/api/v1/docking/jobs/{batch['jobs'][0]['job_id']}/artifacts/vs_hits.csv"
        )
        assert job_csv.status_code == 200
        ready_response = client.get(
            f"/api/v1/docking/batches/{initial['batch_id']}/artifacts/enrichment_ready.json"
        )
        assert ready_response.status_code == 200
        ready = ready_response.json()
        assert ready["claim_safe"] is False
        assert ready["enrichment_claim"] is False
        assert ready["hits_count"] == 2
        assert ready["counts"]["n_completed"] == 5
    db_path = work_dir / "jobs.sqlite3"
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM simulation_jobs WHERE status='running'"
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute("PRAGMA journal_mode").fetchone()[0].lower()
            == "wal"
        )


def test_api_hip_ils_streaming_batch_single_provider_launch_and_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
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
    from betelgeuze_engine_v2.docking import vs_batch_streamer as streamer

    stream_calls: list[dict] = []

    def fake_stream(cases, **kwargs):
        stream_calls.append({"cases": len(cases), **kwargs})
        checkpoint = Path(kwargs["checkpoint_path"])
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        checkpoint.write_text(
            json.dumps({"type": "header", "signature_sha256": "sig"})
            + "\n"
            + json.dumps({"type": "batch", "batch_index": 0})
            + "\n",
            encoding="utf-8",
        )
        results = [
            {
                "case_id": case["case_id"],
                "status": "ok",
                "n_poses": 1,
                "top_k": [
                    {
                        "total_score": -1.0 - index / 10.0,
                        "grid_energy": -0.5,
                        "translation": [0.0, 0.0, 0.0],
                        "quaternion": [1.0, 0.0, 0.0, 0.0],
                        "torsions": [],
                        "coordinates_sha256": "abc",
                        "score_terms": {
                            "total_score": -1.0 - index / 10.0
                        },
                        "vs_rank_score": 0.9 - index / 10.0,
                        "confidence_tier": "high",
                    }
                ],
                "result_sha256": f"hash-{index}",
            }
            for index, case in enumerate(cases)
        ]
        return {
            "schema_id": streamer.STREAMER_SCHEMA_ID,
            "completed": True,
            "n_cases": len(cases),
            "n_completed": len(cases),
            "total_batches": 1,
            "batches_completed": 1,
            "batches_executed_this_call": 1,
            "effective_batch_size": 4,
            "max_wave_workgroups": 16,
            "results": results,
            "results_sha256": "stream-results-sha",
            "checkpoint_sha256": "checkpoint-sha",
        }

    monkeypatch.setattr(streamer, "stream_vs_batch", fake_stream)
    receptor = ASG_RECEPTOR.read_text(encoding="utf-8")
    ligand = ETHANOL_SDF.read_text(encoding="utf-8")
    with TestClient(create_app(work_dir=tmp_path / "api")) as client:
        response = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {"filename": "asg.pdb", "content": receptor},
                "ligands": [
                    {"filename": f"ligand_{index}.sdf", "content": ligand}
                    for index in range(3)
                ],
                "pocket": {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]},
                "search_backend": "hip_ils",
                "grid_precision": "f32",
                "rescorer": "off",
                "vs_streaming": True,
                "top_percent": 50.0,
                "vs_batch_size": 4,
            },
        )
        assert response.status_code == 202, response.text
        batch_id = response.json()["batch_id"]
        batch = _wait_batch(client, batch_id)
        assert batch["status"] == "succeeded"
        assert batch["vs_streaming_enabled"] is True
        assert batch["hits_count"] == 2
        assert batch["batches_executed"] == 1
        assert batch["batches_resumed"] == 0
        assert batch["hip_ils_provider_batch"]["entrypoint"] == "stream_vs_batch"
        assert batch["hip_ils_batch_launch_count"] == 1
        assert stream_calls and stream_calls[0]["cases"] == 3
        assert stream_calls[0]["batch_size"] == 4
        for job in batch["jobs"]:
            assert job["status"] == "succeeded"
            assert job["summary"]["streaming_compact_only"] is True
            assert job["summary"]["geometry_available"] is False
            assert job["summary"]["claim_safe"] is False
            assert "vs_hits.csv" in job["artifacts"]
            assert "enrichment_ready.json" in job["artifacts"]
        ready = client.get(
            f"/api/v1/docking/batches/{batch_id}/artifacts/enrichment_ready.json"
        ).json()
        assert ready["hits_count"] == 2
        assert ready["claim_safe"] is False
        # Existing HIP ILS unsupported-physics fail-closed contract is intact
        # with streaming enabled.
        unsupported = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {"filename": "asg.pdb", "content": receptor},
                "ligands": [
                    {"filename": "ligand_0.sdf", "content": ligand}
                ],
                "pocket": {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]},
                "search_backend": "hip_ils",
                "grid_precision": "f32",
                "rescorer": "off",
                "vs_streaming": True,
                "metal_coordination": True,
            },
        )
        assert unsupported.status_code == 400
        assert unsupported.json()["error_code"] == "hip_ils_unsupported_physics"


def test_vs_streamer_stress_1000_ligands_checkpoint_resume_and_wal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """1,000-ligand mock-provider streamer stress + SQLite WAL hygiene.

    RSS threshold: delta in ru_maxrss must remain <= 512 MiB for the
    1,000-case in-memory case/result stream (documented bound; mock provider
    avoids GPU allocations). Real streamer code path is exercised; provider
    execution is mocked for deterministic runtime.
    """

    from betelgeuze_engine_v2.docking import hip_ils_provider as provider
    from betelgeuze_engine_v2.docking import vs_batch_streamer as streamer

    class _FakePrepared(list):
        pass

    def fake_prepare(cases, **kwargs):
        return _FakePrepared(cases)

    def fake_execute(prepared, grid=None, use_grid_cache=False, polish=True):
        results = []
        for index, case in enumerate(prepared):
            score = -1.0 - (index % 100) / 100.0
            results.append(
                {
                    "poses": [
                        {
                            "total_score": score,
                            "grid_energy": score,
                            "translation": [0.0, 0.0, 0.0],
                            "quaternion": [1.0, 0.0, 0.0, 0.0],
                            "torsions": [],
                            "coordinates": [[0.0, 0.0, 0.0]],
                            "score_terms": {"total_score": score},
                        }
                    ]
                }
            )
        return {
            "results": results,
            "summary": {
                "total_mc_evals": len(prepared) * 3,
                "total_workgroups": len(prepared) * 4,
                "pack_factor": 1,
                "grid_build_ms": 0.1,
                "search_kernel_ms": 0.2,
                "total_cpu_polish_ms": 0.05,
                "grid_bytes": 1024,
            },
        }

    monkeypatch.setattr(provider, "prepare_hip_ils_batch", fake_prepare)
    monkeypatch.setattr(provider, "execute_prepared_hip_ils", fake_execute)
    cases = [{"case_id": f"lig_{index:05d}"} for index in range(1000)]
    common = dict(
        batch_size=125,
        exhaustiveness=4,
        mc_steps=0,
        n_polish=1,
        resume=True,
        vram_probe_hook=lambda: 1.0,
        thread_count=1,
    )
    rss_before_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    full = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "full.jsonl",
        output_jsonl=tmp_path / "full.jsonl.results",
        **common,
    )
    assert full["completed"] is True
    assert full["n_completed"] == 1000
    assert full["total_batches"] == 8
    partial = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "resume.jsonl",
        output_jsonl=tmp_path / "resume.jsonl.results",
        max_new_batches=3,
        **common,
    )
    assert partial["completed"] is False
    assert partial["n_completed"] == 375
    # Simulate a torn trailing checkpoint line before resuming.
    with (tmp_path / "resume.jsonl").open("a", encoding="utf-8") as handle:
        handle.write('{"type":"batch","batch_index":3,"case_ids":["torn"')
    resumed = streamer.stream_vs_batch(
        cases,
        checkpoint_path=tmp_path / "resume.jsonl",
        output_jsonl=tmp_path / "resume.jsonl.results",
        **common,
    )
    assert resumed["completed"] is True
    assert resumed["results_sha256"] == full["results_sha256"]
    assert resumed["results"] == full["results"]
    assert (
        (tmp_path / "resume.jsonl.results").read_bytes()
        == (tmp_path / "full.jsonl.results").read_bytes()
    )
    checkpoint_lines = (tmp_path / "resume.jsonl").read_text(
        encoding="utf-8"
    ).splitlines()
    assert len(checkpoint_lines) == 1 + 8
    rss_after_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_delta_mib = max(0, rss_after_kib - rss_before_kib) / 1024.0
    assert rss_delta_mib <= 512.0, f"RSS delta {rss_delta_mib:.1f} MiB"
    csv_path = tmp_path / "vs_hits.csv"
    json_path = tmp_path / "enrichment_ready.json"
    metadata = dp.write_vs_streaming_artifacts(
        resumed["results"],
        vs_hits_csv_path=csv_path,
        enrichment_ready_path=json_path,
        top_percent=2.0,
        checkpoint_path=tmp_path / "resume.jsonl",
        checkpoint_sha256=resumed["checkpoint_sha256"],
        batches_total=resumed["total_batches"],
        batches_executed=resumed["batches_executed_this_call"],
        batches_resumed=(
            resumed["batches_completed"]
            - resumed["batches_executed_this_call"]
        ),
        n_cases=resumed["n_cases"],
        n_completed=resumed["n_completed"],
        completed=resumed["completed"],
        results_sha256=resumed["results_sha256"],
    )
    assert metadata["hits_count"] == 20
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    assert len(rows) == 20
    ready = json.loads(json_path.read_text(encoding="utf-8"))
    assert ready["n_cases"] == 1000
    assert ready["n_completed"] == 1000
    assert ready["batches_total"] == 8
    assert ready["batches_executed"] == 5
    assert ready["batches_resumed"] == 3
    assert ready["claim_safe"] is False
    # SQLite WAL hygiene across 1,000 persisted rows.
    work_dir = tmp_path / "wal"
    work_dir.mkdir()
    store = SQLiteJobStore(work_dir / "jobs.sqlite3")
    for index in range(1000):
        store.create_job(
            f"lig_{index:05d}",
            {"batch_id": "b", "options": {}},
            status="completed",
        )
    commercial_app._checkpoint_job_store_wal(store)
    with sqlite3.connect(store.path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert (
            connection.execute("PRAGMA journal_mode").fetchone()[0].lower()
            == "wal"
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM simulation_jobs WHERE status='running'"
            ).fetchone()[0]
            == 0
        )
    wal_path = Path(str(store.path) + "-wal")
    assert not wal_path.exists() or wal_path.stat().st_size == 0
