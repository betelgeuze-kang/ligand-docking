"""Wave 2: commercial batch API, lease lifecycle, recovery, retries, and safety."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.commercial_app as commercial_app
from api.commercial_app import create_app
from api.job_store import SQLiteJobStore

ROOT = Path(__file__).resolve().parents[2]
RECEPTOR_PDB = (
    "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\n"
    "END\n"
)
RECEPTOR_CIF = "data_test\n_cell.length_a 10.0\n_cell.length_b 10.0\n"
RECEPTOR_MMCIF = "data_test\n_cell.length_a 12.0\n_cell.length_b 12.0\n"
LIGAND_SDF = (
    "ligand\n"
    "  test\n"
    "\n"
    "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
    "M  END\n"
)
LIGAND_MOL = (
    "ligand\n"
    "  test\n"
    "\n"
    "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
    "M  END\n"
)
TOP_POSES_SDF = (
    "top pose\n"
    "  test\n"
    "\n"
    "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
    "M  END\n"
    "$$$$\n"
)
TOP_POSES_PDB = "MODEL        1\n" + RECEPTOR_PDB + "ENDMDL\n"
POCKET = {"center": [1.0, 2.0, 3.0], "size": [20.0, 20.0, 20.0]}


@pytest.fixture(autouse=True)
def _deterministic_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.delenv("PRODUCT_API_TOKEN", raising=False)
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    monkeypatch.setenv("PRODUCT_API_METRICS_ENABLED", "1")
    monkeypatch.delenv("PRODUCT_API_MAX_PAYLOAD_BYTES", raising=False)


def _make_executor(calls: list[dict] | None = None):
    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        if calls is not None:
            calls.append(
                {
                    "job_id": out_dir.name,
                    "receptor_name": receptor_path.name,
                    "receptor_suffix": receptor_path.suffix,
                    "ligand_name": ligand_path.name,
                    "ligand_suffix": ligand_path.suffix,
                    "pocket": pocket,
                    "kwargs": dict(kwargs),
                }
            )
        summary = {
            "status": "succeeded",
            "claim_safe": False,
            "ranking": [{"rank": 1, "score": -7.5}],
        }
        (out_dir / "summary.json").write_text(
            json.dumps(summary),
            encoding="utf-8",
        )
        (out_dir / "top_poses.sdf").write_text(TOP_POSES_SDF, encoding="utf-8")
        (out_dir / "top_poses.pdb").write_text(TOP_POSES_PDB, encoding="utf-8")
        return summary

    return executor


def _job_payload(
    *,
    receptor="receptor.pdb",
    receptor_content=RECEPTOR_PDB,
    ligand="ligand.sdf",
    ligand_content=LIGAND_SDF,
) -> dict[str, object]:
    return {
        "receptor": {"filename": receptor, "content": receptor_content},
        "ligand": {"filename": ligand, "content": ligand_content},
    }


def _batch_payload(
    *,
    receptor="receptor.pdb",
    receptor_content=RECEPTOR_PDB,
    ligands: list[tuple[str, str]] | None = None,
    **options,
) -> dict[str, object]:
    if ligands is None:
        ligands = [
            ("ligand_a.sdf", LIGAND_SDF),
            ("ligand_b.sdf", LIGAND_SDF),
            ("ligand_c.mol", LIGAND_MOL),
        ]
    payload: dict[str, object] = {
        "receptor": {"filename": receptor, "content": receptor_content},
        "ligands": [
            {"filename": filename, "content": content}
            for filename, content in ligands
        ],
    }
    payload.update(options)
    return payload


def _wait_terminal(client: TestClient, job_id: str, timeout: float = 10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/docking/jobs/{job_id}")
        assert response.status_code == 200, response.text
        payload = response.json()
        if payload["progress"]["terminal"]:
            return payload
        time.sleep(0.02)
    raise AssertionError("job did not reach a terminal state")


def _running_rows(work_dir: Path) -> int:
    with sqlite3.connect(work_dir / "jobs.sqlite3") as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM simulation_jobs WHERE status='running'"
        ).fetchone()
    return int(row[0])


def _metric_value(text: str, metric: str, *, labels: dict[str, str] | None = None) -> float:
    total = 0.0
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        if not (line.startswith(f"{metric}{{") or line.startswith(f"{metric} ")):
            continue
        if labels and not all(
            f'{key}="{value}"' in line for key, value in labels.items()
        ):
            continue
        total += float(line.rsplit(" ", 1)[1])
    return total


def _install_spy_store(monkeypatch: pytest.MonkeyPatch):
    class SpyStore(SQLiteJobStore):
        acquire_calls: list[dict[str, object]] = []
        heartbeat_calls: list[dict[str, object]] = []
        release_calls: list[dict[str, object]] = []
        update_calls: list[dict[str, object]] = []
        cancel_calls: list[str] = []
        recover_calls: list[str] = []

        def acquire_next_job(self, worker_id: str, *, lease_seconds: int = 300):
            type(self).acquire_calls.append(
                {"worker_id": worker_id, "lease_seconds": lease_seconds}
            )
            return super().acquire_next_job(worker_id, lease_seconds=lease_seconds)

        def heartbeat_job(
            self,
            job_id: str,
            worker_id: str,
            *,
            attempt_token: str,
            lease_seconds: int = 300,
        ):
            type(self).heartbeat_calls.append(
                {
                    "job_id": job_id,
                    "worker_id": worker_id,
                    "attempt_token": attempt_token,
                    "lease_seconds": lease_seconds,
                }
            )
            return super().heartbeat_job(
                job_id,
                worker_id,
                attempt_token=attempt_token,
                lease_seconds=lease_seconds,
            )

        def release_job_for_retry(
            self,
            job_id: str,
            worker_id: str,
            *,
            attempt_token: str,
            error: str = "",
        ):
            type(self).release_calls.append(
                {
                    "job_id": job_id,
                    "worker_id": worker_id,
                    "attempt_token": attempt_token,
                    "error": error,
                }
            )
            return super().release_job_for_retry(
                job_id,
                worker_id,
                attempt_token=attempt_token,
                error=error,
            )

        def update_job(self, *args, **kwargs):
            type(self).update_calls.append(
                {
                    "job_id": kwargs.get("job_id", args[0] if args else None),
                    "status": kwargs.get("status"),
                }
            )
            return super().update_job(*args, **kwargs)

        def cancel_job(self, job_id: str, *, error: str = ""):
            type(self).cancel_calls.append(job_id)
            return super().cancel_job(job_id, error=error)

        def recover_stale_running_jobs(
            self,
            *,
            error: str = "server restarted while job was running",
        ):
            type(self).recover_calls.append(error)
            return super().recover_stale_running_jobs(error=error)

    monkeypatch.setattr(commercial_app, "SQLiteJobStore", SpyStore)
    return SpyStore


def _seed_running_job(
    work_dir: Path,
    job_id: str,
    *,
    receptor_name: str = "receptor.cif",
    receptor_content: str = RECEPTOR_CIF,
    ligand_name: str = "ligand.sdf",
    ligand_content: str = LIGAND_SDF,
    max_attempts: int = 3,
    lease_seconds: int = 3600,
    options: dict[str, object] | None = None,
) -> SQLiteJobStore:
    store = SQLiteJobStore(work_dir / "jobs.sqlite3")
    inputs_dir = work_dir / "jobs" / job_id / "inputs"
    inputs_dir.mkdir(parents=True)
    (inputs_dir / f"receptor{Path(receptor_name).suffix}").write_text(
        receptor_content,
        encoding="utf-8",
    )
    (inputs_dir / f"ligand{Path(ligand_name).suffix}").write_text(
        ligand_content,
        encoding="utf-8",
    )
    store.create_job(
        job_id,
        {
            "receptor_filename": receptor_name,
            "ligand_filename": ligand_name,
            "pocket": POCKET,
            "options": options
            or {"top_k": 5, "refine": True, "max_conformers": 8},
        },
        status="submitted",
        max_attempts=max_attempts,
    )
    acquired = store.acquire_next_job("dead-worker", lease_seconds=lease_seconds)
    assert acquired is not None
    assert acquired["status"] == "running"
    assert acquired["attempt_count"] == 1
    assert acquired["lease_expires_at_utc"]
    return store


def test_batch_submission_jobs_artifacts_aggregation_and_persistence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    app = create_app(work_dir=tmp_path, executor=_make_executor(calls))
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(
                receptor="complex.cif",
                receptor_content=RECEPTOR_CIF,
                top_k=4,
                refine=False,
                max_conformers=6,
                pocket=POCKET,
                engine_profile="legacy-v1",
            ),
        )
        assert response.status_code == 202, response.text
        batch = response.json()
        batch_id = batch["batch_id"]
        assert batch_id
        assert batch["status"] in {"queued", "running", "succeeded"}
        assert batch["claim_safe"] is False
        assert batch["created_at_utc"]
        assert batch["count"] == 3
        assert len(batch["job_ids"]) == 3
        assert len(batch["jobs"]) == 3
        assert batch["receptor_filename"] == "complex.cif"
        assert batch["options"] == {
            "top_k": 4,
            "refine": False,
            "max_conformers": 6,
            "engine_profile": "legacy-v1",
            "guided_seeds": False,
            "post_relax": False,
            "hip_batch": False,
            "prepare_ph": 7.4,
            "protonation_policy": "off",
        }
        assert {job["job_id"] for job in batch["jobs"]} == set(batch["job_ids"])
        assert {job["ligand_filename"] for job in batch["jobs"]} == {
            "ligand_a.sdf",
            "ligand_b.sdf",
            "ligand_c.mol",
        }
        for job in batch["jobs"]:
            assert job["batch_id"] == batch_id
            assert job["claim_safe"] is False

        metadata_path = tmp_path / "batches" / f"{batch_id}.json"
        assert metadata_path.is_file()
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        assert metadata["batch_id"] == batch_id
        assert metadata["job_ids"] == batch["job_ids"]
        assert metadata["receptor_filename"] == "complex.cif"
        assert metadata["options"]["top_k"] == 4

        jobs = [
            _wait_terminal(client, job_id)
            for job_id in batch["job_ids"]
        ]
        assert [job["status"] for job in jobs] == ["succeeded"] * 3
        assert len(calls) == 3
        assert {call["receptor_name"] for call in calls} == {"receptor.cif"}
        assert {call["receptor_suffix"] for call in calls} == {".cif"}
        for call in calls:
            assert call["pocket"] == POCKET
            assert call["kwargs"]["top_k"] == 4
            assert call["kwargs"]["refine"] is False
            assert call["kwargs"]["max_conformers"] == 6
            assert call["kwargs"]["engine_profile"] == "legacy-v1"

        for job_id in batch["job_ids"]:
            job = client.get(f"/api/v1/docking/jobs/{job_id}")
            assert job.status_code == 200
            payload = job.json()
            assert payload["status"] == "succeeded"
            assert payload["batch_id"] == batch_id
            assert payload["ligand_filename"]
            assert {"summary.json", "top_poses.sdf", "top_poses.pdb"} <= set(
                payload["artifacts"]
            )
            for filename, media_type, marker in (
                ("summary.json", "application/json", '"claim_safe": false'),
                ("top_poses.sdf", "chemical/x-mdl-sdfile", "$$$$"),
                ("top_poses.pdb", "chemical/x-pdb", "MODEL        1"),
            ):
                artifact = client.get(
                    f"/api/v1/docking/jobs/{job_id}/artifacts/{filename}"
                )
                assert artifact.status_code == 200
                assert artifact.headers["content-type"].startswith(media_type)
                assert "attachment" in artifact.headers["content-disposition"]
                assert marker in artifact.text

        listing = client.get("/api/v1/docking/batches")
        assert listing.status_code == 200
        listed = listing.json()["batches"]
        assert len(listed) == 1
        assert listed[0]["batch_id"] == batch_id
        assert listed[0]["status"] == "succeeded"
        assert listed[0]["count"] == 3
        assert listed[0]["receptor_filename"] == "complex.cif"
        assert [j["status"] for j in listed[0]["jobs"]] == ["succeeded"] * 3

        job_listing = client.get("/api/v1/docking/jobs").json()["jobs"]
        assert {job["job_id"] for job in job_listing} >= set(batch["job_ids"])
        for job in job_listing:
            if job["job_id"] in batch["job_ids"]:
                assert job["batch_id"] == batch_id

    # A fresh app instance sharing work_dir can list batch metadata and jobs.
    with TestClient(create_app(work_dir=tmp_path, executor=_make_executor())) as restarted:
        batches = restarted.get("/api/v1/docking/batches").json()["batches"]
        assert len(batches) == 1
        assert batches[0]["batch_id"] == batch_id
        assert batches[0]["status"] == "succeeded"
        assert batches[0]["count"] == 3
        persisted = restarted.get(f"/api/v1/docking/jobs/{batch['job_ids'][0]}")
        assert persisted.status_code == 200
        assert persisted.json()["status"] == "succeeded"


def test_batch_validation_errors_are_consistent_without_partial_jobs(
    tmp_path: Path,
) -> None:
    app = create_app(work_dir=tmp_path, executor=_make_executor())
    with TestClient(app) as client:
        assert client.post("/api/v1/docking/batches", json=_batch_payload(ligands=[])).status_code == 422
        too_many = [("ligand.sdf", LIGAND_SDF)] * 101
        assert client.post("/api/v1/docking/batches", json=_batch_payload(ligands=too_many)).status_code == 422
        invalid_bodies = [
            _batch_payload(ligands=[("ok.sdf", LIGAND_SDF), ("bad.txt", LIGAND_SDF)]),
            _batch_payload(ligands=[("ok.sdf", LIGAND_SDF), ("empty.sdf", "")]),
            _batch_payload(receptor="receptor.txt"),
            _batch_payload(receptor_content=""),
            _batch_payload(pocket={"center": [1, 2], "size": [1, 1, 1]}),
            _batch_payload(pocket={"center": ["NaN", 0, 0], "size": [1, 1, 1]}),
            _batch_payload(top_k=0),
            _batch_payload(top_k=21),
            _batch_payload(max_conformers=17),
            _batch_payload(max_conformers=True),
            _batch_payload(refine="yes"),
            _batch_payload(engine_profile="unknown-profile"),
            _batch_payload(scorer_version="v9"),
            _batch_payload(search_engine="grid"),
            _batch_payload(rescorer="bad"),
            {"receptor": {"filename": "r.pdb", "content": RECEPTOR_PDB}},
        ]
        for body in invalid_bodies:
            status = client.post("/api/v1/docking/batches", json=body).status_code
            assert status in {400, 422}, (body, status)
        assert client.get("/api/v1/docking/batches").json() == {"batches": []}
        assert client.get("/api/v1/docking/jobs").json() == {"jobs": []}
        assert not (tmp_path / "batches").exists() or not list(
            (tmp_path / "batches").glob("*.json")
        )


def test_batch_auth_rate_quota_and_metrics_integration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Auth protection and metrics on the batch routes.
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "1")
    monkeypatch.setenv("PRODUCT_API_TOKEN", "batch-secret-token")
    app = create_app(work_dir=tmp_path / "auth", executor=_make_executor())
    bearer = {"Authorization": "Bearer batch-secret-token"}
    with TestClient(app) as client:
        assert client.post("/api/v1/docking/batches", json=_batch_payload()).status_code == 401
        assert client.get("/api/v1/docking/batches").status_code == 401
        assert client.get("/api/v1/health").status_code == 200
        accepted = client.post("/api/v1/docking/batches", json=_batch_payload(), headers=bearer)
        assert accepted.status_code == 202, accepted.text
        batch_id = accepted.json()["batch_id"]
        jobs = [
            _wait_terminal_with_headers(client, job_id, bearer)
            for job_id in accepted.json()["job_ids"]
        ]
        assert all(job["status"] == "succeeded" for job in jobs)
        assert client.get("/api/v1/docking/batches", headers={"X-API-Key": "batch-secret-token"}).status_code == 200
        metrics = client.get("/metrics", headers=bearer)
        assert metrics.status_code == 200
        assert "batch-secret-token" not in metrics.text
        assert (
            _metric_value(
                metrics.text,
                "betelgeuze_commercial_docking_jobs_total",
                labels={"status": "succeeded"},
            )
            >= 3.0
        )
        batch_file = tmp_path / "auth" / "batches" / f"{batch_id}.json"
        assert batch_file.is_file()
        assert "batch-secret-token" not in batch_file.read_text(encoding="utf-8")

    # Rate limit accounting applies to batch submissions.
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.delenv("PRODUCT_API_TOKEN", raising=False)
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "1")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    with TestClient(create_app(work_dir=tmp_path / "rate", executor=_make_executor())) as client:
        first = client.post("/api/v1/docking/batches", json=_batch_payload(ligands=[("l1.sdf", LIGAND_SDF)]))
        assert first.status_code == 202, first.text
        limited = client.post("/api/v1/docking/batches", json=_batch_payload(ligands=[("l2.sdf", LIGAND_SDF)]))
        assert limited.status_code == 429
        assert limited.json()["blocked_code"] == "rate_limited"
        assert len(list((tmp_path / "rate" / "batches").glob("*.json"))) == 1

    # Daily tenant quota accounting applies to batch submissions.
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "1")
    with TestClient(create_app(work_dir=tmp_path / "quota", executor=_make_executor())) as client:
        headers = {"Authorization": "Bearer tenant-batch-token"}
        first = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(ligands=[("l1.sdf", LIGAND_SDF)]),
            headers=headers,
        )
        assert first.status_code == 202, first.text
        limited = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(ligands=[("l2.sdf", LIGAND_SDF)]),
            headers=headers,
        )
        assert limited.status_code == 429
        assert limited.json()["blocked_code"] == "tenant_quota_exceeded"


def _wait_terminal_with_headers(client: TestClient, job_id: str, headers: dict[str, str]):
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/docking/jobs/{job_id}", headers=headers)
        assert response.status_code == 200
        payload = response.json()
        if payload["progress"]["terminal"]:
            return payload
        time.sleep(0.02)
    raise AssertionError("job did not reach a terminal state")


def test_cif_and_mmcif_receptor_uploads_normal_and_batch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    app = create_app(work_dir=tmp_path, executor=_make_executor(calls))
    with TestClient(app) as client:
        job_ids: list[str] = []
        for receptor_name, content in (
            ("receptor.cif", RECEPTOR_CIF),
            ("receptor.mmcif", RECEPTOR_MMCIF),
        ):
            response = client.post(
                "/api/v1/docking/jobs",
                json=_job_payload(
                    receptor=receptor_name,
                    receptor_content=content,
                ),
            )
            assert response.status_code == 202, response.text
            job_ids.append(response.json()["job_id"])

        batch_response = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(
                receptor="batch.mmcif",
                receptor_content=RECEPTOR_MMCIF,
                ligands=[
                    ("lig_a.sdf", LIGAND_SDF),
                    ("lig_b.sdf", LIGAND_SDF),
                ],
            ),
        )
        assert batch_response.status_code == 202, batch_response.text
        batch = batch_response.json()
        assert batch["receptor_filename"] == "batch.mmcif"
        job_ids.extend(batch["job_ids"])

        terminal = [_wait_terminal(client, job_id) for job_id in job_ids]
        assert all(job["status"] == "succeeded" for job in terminal)
        assert all(job["summary"]["claim_safe"] is False for job in terminal)
        receptor_names = [call["receptor_name"] for call in calls]
        assert receptor_names.count("receptor.cif") == 1
        assert receptor_names.count("receptor.mmcif") == 3  # normal mmcif + 2 batch children
        assert receptor_names.count("batch.mmcif") == 0  # normalized inputs file is receptor.<ext>
        for job_id in job_ids:
            artifact = client.get(
                f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.sdf"
            )
            assert artifact.status_code == 200
            assert artifact.headers["content-type"].startswith("chemical/x-mdl-sdfile")

        # Invalid receptor extensions remain rejected in both surfaces.
        assert client.post(
            "/api/v1/docking/jobs",
            json=_job_payload(receptor="receptor.txt"),
        ).status_code == 400
        assert client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(receptor="receptor.ent"),
        ).status_code == 400


def test_stale_running_recovery_restart_completes_with_heartbeat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BETELGEUZE_WORKER_LEASE_SECONDS", "3")
    monkeypatch.setenv("BETELGEUZE_WORKER_HEARTBEAT_INTERVAL_SECONDS", "0.02")
    job_id = "stale-running-job"
    _seed_running_job(
        tmp_path,
        job_id,
        receptor_name="receptor.cif",
        options={"top_k": 3, "refine": False, "max_conformers": 4},
        lease_seconds=3600,
    )
    exhausted_id = "stale-exhausted-job"
    _seed_running_job(
        tmp_path,
        exhausted_id,
        max_attempts=1,
        lease_seconds=3600,
    )
    SpyStore = _install_spy_store(monkeypatch)
    calls: list[dict] = []

    def slow_executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        calls.append(
            {
                "receptor_name": receptor_path.name,
                "pocket": pocket,
                "kwargs": dict(kwargs),
            }
        )
        time.sleep(0.16)
        summary = {
            "status": "succeeded",
            "claim_safe": False,
            "ranking": [{"rank": 1, "score": -5.0}],
        }
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        (out_dir / "top_poses.sdf").write_text(TOP_POSES_SDF, encoding="utf-8")
        return summary

    started_at = time.monotonic()
    with TestClient(create_app(work_dir=tmp_path, executor=slow_executor)) as client:
        recovered = _wait_terminal(client, job_id, timeout=10.0)
        assert recovered["status"] == "succeeded"
        assert recovered["claim_safe"] is False
        assert {"summary.json", "top_poses.sdf"} <= set(recovered["artifacts"])
        artifacts = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.sdf"
        )
        assert artifacts.status_code == 200
        assert artifacts.headers["content-type"].startswith("chemical/x-mdl-sdfile")
        assert time.monotonic() - started_at < 5.0

        exhausted = client.get(f"/api/v1/docking/jobs/{exhausted_id}")
        assert exhausted.status_code == 200
        assert exhausted.json()["status"] == "failed"
        assert exhausted.json()["error"]

    store = SpyStore(tmp_path / "jobs.sqlite3")
    record = store.get_job(job_id)
    assert record is not None
    assert record["status"] == "completed"
    assert record["attempt_count"] == 2
    assert record["worker_id"] == ""
    assert record["attempt_token"] == ""
    assert record["lease_expires_at_utc"] == ""
    exhausted_record = store.get_job(exhausted_id)
    assert exhausted_record is not None
    assert exhausted_record["status"] == "failed"
    assert _running_rows(tmp_path) == 0
    assert len(calls) == 1
    assert calls[0]["receptor_name"] == "receptor.cif"
    assert calls[0]["pocket"] == POCKET
    assert calls[0]["kwargs"]["top_k"] == 3
    assert calls[0]["kwargs"]["refine"] is False
    assert calls[0]["kwargs"]["max_conformers"] == 4
    assert SpyStore.recover_calls
    assert SpyStore.acquire_calls
    assert any(call["lease_seconds"] == 3 for call in SpyStore.acquire_calls)
    assert len(SpyStore.heartbeat_calls) >= 2
    assert all(call["job_id"] == job_id for call in SpyStore.heartbeat_calls)
    assert all(call["lease_seconds"] == 3 for call in SpyStore.heartbeat_calls)
    assert SpyStore.release_calls == []


def test_graceful_shutdown_releases_running_job_for_next_app(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BETELGEUZE_WORKER_HEARTBEAT_INTERVAL_SECONDS", "0.02")
    started, release = threading.Event(), threading.Event()

    def blocking_executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        started.set()
        release.wait(timeout=10)
        return {"status": "succeeded", "ranking": []}

    app = create_app(work_dir=tmp_path, executor=blocking_executor)
    with TestClient(app) as client:
        accepted = client.post("/api/v1/docking/jobs", json=_job_payload())
        assert accepted.status_code == 202
        job_id = accepted.json()["job_id"]
        assert started.wait(timeout=5)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if client.get(f"/api/v1/docking/jobs/{job_id}").json()["status"] == "running":
                break
            time.sleep(0.01)
        assert client.get(f"/api/v1/docking/jobs/{job_id}").json()["status"] == "running"

    store = SQLiteJobStore(tmp_path / "jobs.sqlite3")
    shutdown_row = store.get_job(job_id)
    assert shutdown_row is not None
    assert shutdown_row["status"] != "running"
    assert shutdown_row["worker_id"] == ""
    assert shutdown_row["attempt_token"] == ""
    assert shutdown_row["lease_expires_at_utc"] == ""
    assert _running_rows(tmp_path) == 0
    release.set()
    time.sleep(0.05)

    calls: list[dict] = []
    with TestClient(create_app(work_dir=tmp_path, executor=_make_executor(calls))) as restarted:
        completed = _wait_terminal(restarted, job_id)
        assert completed["status"] == "succeeded"
        assert {"summary.json", "top_poses.sdf"} <= set(completed["artifacts"])
    final_row = store.get_job(job_id)
    assert final_row is not None
    assert final_row["status"] == "completed"
    assert final_row["attempt_count"] == 2
    assert len(calls) == 1
    assert _running_rows(tmp_path) == 0


def test_two_app_instances_sharing_work_dir_recover_stale_running_row(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BETELGEUZE_WORKER_HEARTBEAT_INTERVAL_SECONDS", "0.02")
    monkeypatch.setenv("BETELGEUZE_WORKER_LEASE_SECONDS", "5")
    started, release = threading.Event(), threading.Event()

    def blocking_executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        started.set()
        release.wait(timeout=10)
        return {"status": "succeeded", "ranking": []}

    first_app = create_app(work_dir=tmp_path, executor=blocking_executor)
    with TestClient(first_app) as first:
        accepted = first.post("/api/v1/docking/jobs", json=_job_payload())
        assert accepted.status_code == 202
        job_id = accepted.json()["job_id"]
        assert started.wait(timeout=5)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if first.get(f"/api/v1/docking/jobs/{job_id}").json()["status"] == "running":
                break
            time.sleep(0.01)
    first_runtime = first_app.state.commercial_runtime
    assert first_runtime.stop_event.is_set()
    base_store = SQLiteJobStore(tmp_path / "jobs.sqlite3")
    shutdown_row = base_store.get_job(job_id)
    assert shutdown_row is not None
    assert shutdown_row["status"] == "retry_ready"
    assert shutdown_row["attempt_count"] == 1
    assert _running_rows(tmp_path) == 0
    release.set()
    deadline = time.monotonic() + 5
    while first_runtime.active_workers > 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert first_runtime.active_workers == 0

    # Simulate the first server leaving a stale running row with a long lease.
    stale = base_store.acquire_next_job("dead-worker", lease_seconds=3600)
    assert stale is not None
    assert stale["job_id"] == job_id
    assert stale["status"] == "running"
    assert stale["attempt_count"] == 2
    assert stale["lease_expires_at_utc"]

    SpyStore = _install_spy_store(monkeypatch)
    calls: list[dict] = []

    def slow_executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        calls.append({"receptor_name": receptor_path.name})
        time.sleep(0.12)
        summary = {
            "status": "succeeded",
            "claim_safe": False,
            "ranking": [{"rank": 1, "score": -4.0}],
        }
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        (out_dir / "top_poses.sdf").write_text(TOP_POSES_SDF, encoding="utf-8")
        return summary

    with TestClient(create_app(work_dir=tmp_path, executor=slow_executor)) as second:
        recovered = _wait_terminal(second, job_id)
        assert recovered["status"] == "succeeded"
        assert {"summary.json", "top_poses.sdf"} <= set(recovered["artifacts"])
        artifact = second.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.sdf"
        )
        assert artifact.status_code == 200
        assert artifact.headers["content-type"].startswith("chemical/x-mdl-sdfile")

    final_row = SpyStore(tmp_path / "jobs.sqlite3").get_job(job_id)
    assert final_row is not None
    assert final_row["status"] == "completed"
    assert final_row["attempt_count"] == 3
    assert final_row["worker_id"] == ""
    assert final_row["lease_expires_at_utc"] == ""
    assert _running_rows(tmp_path) == 0
    assert len(calls) == 1
    assert SpyStore.acquire_calls
    assert len(SpyStore.heartbeat_calls) >= 2
    assert all(
        call["lease_seconds"] == 5 for call in SpyStore.heartbeat_calls
    )


def test_retryable_failure_uses_release_for_retry_and_recovers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BETELGEUZE_WORKER_HEARTBEAT_INTERVAL_SECONDS", "0.02")
    monkeypatch.setenv("BETELGEUZE_WORKER_LEASE_SECONDS", "5")
    SpyStore = _install_spy_store(monkeypatch)
    attempts: list[int] = []
    lock = threading.Lock()

    def flaky_executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        with lock:
            attempts.append(1)
            call_number = len(attempts)
        time.sleep(0.05)
        if call_number == 1:
            raise RuntimeError("transient engine failure")
        summary = {"status": "succeeded", "claim_safe": False, "ranking": []}
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        (out_dir / "top_poses.sdf").write_text(TOP_POSES_SDF, encoding="utf-8")
        return summary

    with TestClient(create_app(work_dir=tmp_path, executor=flaky_executor)) as client:
        accepted = client.post("/api/v1/docking/jobs", json=_job_payload())
        assert accepted.status_code == 202
        job_id = accepted.json()["job_id"]
        job = _wait_terminal(client, job_id)
        assert job["status"] == "succeeded"
        assert job["summary"]["claim_safe"] is False
        assert {"summary.json", "top_poses.sdf"} <= set(job["artifacts"])

    assert len(attempts) == 2
    assert len(SpyStore.acquire_calls) >= 2
    assert len(SpyStore.release_calls) == 1
    assert "transient engine failure" in SpyStore.release_calls[0]["error"]
    assert len(SpyStore.heartbeat_calls) >= 1
    store = SpyStore(tmp_path / "jobs.sqlite3")
    record = store.get_job(job_id)
    assert record is not None
    assert record["status"] == "completed"
    assert record["attempt_count"] == 2
    assert record["worker_id"] == ""
    assert _running_rows(tmp_path) == 0

    # Exhausting the retry budget ends in a terminal failed job.
    fail_dir = tmp_path / "always-fails"
    failures: list[int] = []

    def always_failing(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        failures.append(1)
        raise RuntimeError("engine exploded every time")

    with TestClient(create_app(work_dir=fail_dir, executor=always_failing)) as client:
        accepted = client.post("/api/v1/docking/jobs", json=_job_payload())
        assert accepted.status_code == 202
        job_id = accepted.json()["job_id"]
        failed = _wait_terminal(client, job_id)
        assert failed["status"] == "failed"
        assert "RuntimeError: engine exploded every time" in failed["error"]
    assert len(failures) == 3
    failed_record = SQLiteJobStore(fail_dir / "jobs.sqlite3").get_job(job_id)
    assert failed_record is not None
    assert failed_record["status"] == "failed"
    assert failed_record["attempt_count"] == 3
    assert _running_rows(fail_dir) == 0


def test_cancel_running_job_with_lease_remains_sticky_and_clears_lease(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BETELGEUZE_WORKER_HEARTBEAT_INTERVAL_SECONDS", "0.02")
    monkeypatch.setenv("BETELGEUZE_WORKER_LEASE_SECONDS", "5")
    started, release = threading.Event(), threading.Event()

    def blocking_executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        started.set()
        release.wait(timeout=10)
        summary = {"status": "succeeded", "claim_safe": False, "ranking": []}
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    with TestClient(create_app(work_dir=tmp_path, executor=blocking_executor)) as client:
        accepted = client.post("/api/v1/docking/jobs", json=_job_payload())
        assert accepted.status_code == 202
        job_id = accepted.json()["job_id"]
        assert started.wait(timeout=5)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if client.get(f"/api/v1/docking/jobs/{job_id}").json()["status"] == "running":
                break
            time.sleep(0.01)
        cancel = client.post(f"/api/v1/docking/jobs/{job_id}/cancel")
        assert cancel.status_code == 200
        assert cancel.json()["status"] == "cancelled"
        release.set()
        time.sleep(0.12)
        still_cancelled = client.get(f"/api/v1/docking/jobs/{job_id}")
        assert still_cancelled.status_code == 200
        assert still_cancelled.json()["status"] == "cancelled"
        again = client.post(f"/api/v1/docking/jobs/{job_id}/cancel")
        assert again.status_code == 200
        assert again.json()["status"] == "cancelled"

    row = SQLiteJobStore(tmp_path / "jobs.sqlite3").get_job(job_id)
    assert row is not None
    assert row["status"] == "cancelled"
    assert row["worker_id"] == ""
    assert row["attempt_token"] == ""
    assert row["lease_expires_at_utc"] == ""
    assert _running_rows(tmp_path) == 0


def test_commercial_batch_and_recovery_process_does_not_import_torch(
    tmp_path: Path,
) -> None:
    script = """
    import json
    import sys
    import time
    from pathlib import Path

    from fastapi.testclient import TestClient

    from api.commercial_app import create_app

    RECEPTOR = "data_test\\n_cell.length_a 10.0\\n"
    LIGAND = "ligand\\n  test\\n\\n  1  0  0  0  0  0  0  0  0  0999 V2000\\nM  END\\n"

    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        summary = {"status": "succeeded", "claim_safe": False, "ranking": []}
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        (out_dir / "top_poses.sdf").write_text("sdf\\n$$$$\\n", encoding="utf-8")
        return summary

    work = Path(sys.argv[1])
    with TestClient(create_app(work_dir=work, executor=executor)) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/metrics").status_code == 200
        submitted = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {"filename": "receptor.cif", "content": RECEPTOR},
                "ligands": [
                    {"filename": "lig1.sdf", "content": LIGAND},
                    {"filename": "lig2.sdf", "content": LIGAND},
                ],
            },
        )
        assert submitted.status_code == 202, submitted.text
        batch = submitted.json()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            jobs = [client.get(f"/api/v1/docking/jobs/{job_id}").json() for job_id in batch["job_ids"]]
            if all(job["progress"]["terminal"] for job in jobs):
                assert all(job["status"] == "succeeded" for job in jobs)
                break
            time.sleep(0.02)
        else:
            raise AssertionError("batch did not finish")
        listed = client.get("/api/v1/docking/batches")
        assert listed.status_code == 200
        assert listed.json()["batches"][0]["status"] == "succeeded"
    assert "torch" not in sys.modules, "torch imported by commercial API process"
    print(json.dumps({"torch_imported": "torch" in sys.modules, "status": "ok"}))
    """
    env = dict(os.environ)
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        str(ROOT) + (os.pathsep + existing_pythonpath if existing_pythonpath else "")
    )
    env["PRODUCT_API_AUTH_REQUIRED"] = "0"
    env.pop("PRODUCT_API_TOKEN", None)
    env["PRODUCT_API_RATE_LIMIT_PER_MINUTE"] = "0"
    env["PRODUCT_API_TENANT_DAILY_QUOTA"] = "0"
    env["PRODUCT_API_METRICS_ENABLED"] = "1"
    env.pop("PRODUCT_API_MAX_PAYLOAD_BYTES", None)
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            textwrap.dedent(script),
            str(tmp_path / "process-work"),
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result == {"torch_imported": False, "status": "ok"}
