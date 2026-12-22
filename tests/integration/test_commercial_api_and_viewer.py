"""W3: slim commercial API + viewer bridge lifecycle tests."""

from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from api import commercial_app
from api.commercial_app import create_app


RECEPTOR_PDB = (
    "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\n"
    "END\n"
)
LIGAND_SDF = "ligand\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n"
EXPECTED_PATHS = {
    "/", "/api/v1/health", "/api/v1/docking/jobs", "/api/v1/docking/jobs/{job_id}",
    "/api/v1/docking/jobs/{job_id}/artifacts/{filename}", "/api/v1/docking/jobs/{job_id}/cancel",
}


def make_executor(seen_pockets=None):
    def executor(receptor_path, ligand_path, out_dir, pocket):
        assert receptor_path.is_file()
        assert ligand_path.is_file()
        if seen_pockets is not None:
            seen_pockets.append(pocket)
        summary = {
            "status": "succeeded",
            "claim_safe": False,
            "backend": "test-backend",
            "pocket": pocket,
            "ranking": [
                {"rank": 1, "score": -7.5, "validity": {"valid": True}, "refined": False},
                {"rank": 2, "score": -6.2, "validity": {"valid": True}, "refined": True},
            ],
        }
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        (out_dir / "top_poses.pdb").write_text(
            "MODEL        1\n" + RECEPTOR_PDB + "HETATM    2  C1  LIG L   1       1.000   1.000   1.000  1.00  0.00           C\nENDMDL\n",
            encoding="utf-8",
        )
        return summary

    return executor


def job_payload(
    receptor="receptor.pdb",
    ligand="ligand.sdf",
    pocket=None,
    receptor_content=RECEPTOR_PDB,
    ligand_content=LIGAND_SDF,
):
    body = {
        "receptor": {"filename": receptor, "content": receptor_content},
        "ligand": {"filename": ligand, "content": ligand_content},
    }
    if pocket is not None:
        body["pocket"] = pocket
    return body


def submit_job(client, *, pocket=None):
    return client.post("/api/v1/docking/jobs", json=job_payload(pocket=pocket))


def wait_terminal(client, job_id, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/docking/jobs/{job_id}")
        assert response.status_code == 200
        payload = response.json()
        if payload["progress"]["terminal"]:
            return payload
        time.sleep(0.02)
    raise AssertionError("job did not reach a terminal state")


@pytest.fixture()
def client(tmp_path):
    app = create_app(work_dir=tmp_path, executor=make_executor())
    with TestClient(app) as test_client:
        yield test_client


def test_viewer_and_bridge_assets_are_served(client):
    index = client.get("/")
    assert index.status_code == 200
    assert index.headers["content-type"].startswith("text/html")
    assert "MD Dynamics Viewer" in index.text
    assert "commercial_bridge.js" in index.text
    assert "dockingReceptorInput" in index.text
    assert index.headers["x-content-type-options"] == "nosniff"

    bridge = client.get("/commercial_bridge.js")
    assert bridge.status_code == 200
    assert "/api/v1/health" in bridge.text
    assert "/api/v1/docking/jobs" in bridge.text
    assert "loadStructureTextIntoViewer" in bridge.text

    static_app = client.get("/static/app.js")
    assert static_app.status_code == 200
    assert "loadStructureTextIntoViewer" in static_app.text


def test_health_reports_injected_executor(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["api_version"] == "v1"
    assert payload["executor"] == "injected"
    assert payload["executor_available"] is True
    for key in ("engine", "backend", "version"):
        assert key in payload and payload[key]


def test_docking_job_lifecycle_and_artifacts(tmp_path):
    pockets = []
    app = create_app(work_dir=tmp_path, executor=make_executor(pockets))
    pocket = {"center": [1.0, 2.0, 3.0], "size": [20.0, 20.0, 20.0]}
    with TestClient(app) as test_client:
        response = submit_job(test_client, pocket=pocket)
        assert response.status_code == 202, response.text
        submitted = response.json()
        assert submitted["job_id"]
        assert submitted["status"] in {"queued", "running", "succeeded"}

        job = wait_terminal(test_client, submitted["job_id"])
        assert job["status"] == "succeeded"
        assert pockets == [pocket]
        assert job["error"] is None
        assert job["summary"]["status"] == "succeeded"
        assert job["summary"]["claim_safe"] is False
        assert [row["rank"] for row in job["summary"]["ranking"]] == [1, 2]
        assert {"summary.json", "top_poses.pdb"} <= set(job["artifacts"])

        listing = test_client.get("/api/v1/docking/jobs")
        assert listing.status_code == 200
        assert any(item["job_id"] == submitted["job_id"] for item in listing.json()["jobs"])

        pose = test_client.get(
            f"/api/v1/docking/jobs/{submitted['job_id']}/artifacts/top_poses.pdb"
        )
        assert pose.status_code == 200
        assert pose.headers["content-type"].startswith("chemical/x-pdb")
        assert "attachment" in pose.headers["content-disposition"]
        assert "MODEL        1" in pose.text

        summary = test_client.get(
            f"/api/v1/docking/jobs/{submitted['job_id']}/artifacts/summary.json"
        )
        assert summary.status_code == 200
        assert summary.json() == job["summary"]

        missing = test_client.get(
            f"/api/v1/docking/jobs/{submitted['job_id']}/artifacts/missing.pdb"
        )
        assert missing.status_code == 404

        assert test_client.get("/api/v1/docking/jobs/does-not-exist").status_code == 404

    # A fresh app process can still read the persisted job and its artifacts.
    with TestClient(create_app(work_dir=tmp_path, executor=make_executor())) as restarted:
        persisted = restarted.get(f"/api/v1/docking/jobs/{submitted['job_id']}")
        assert persisted.status_code == 200
        assert persisted.json()["status"] == "succeeded"
        assert persisted.json()["summary"]["ranking"][0]["score"] == -7.5
        assert restarted.get(
            f"/api/v1/docking/jobs/{submitted['job_id']}/artifacts/top_poses.pdb"
        ).status_code == 200


def test_artifact_path_traversal_is_blocked(client):
    job_id = submit_job(client).json()["job_id"]
    wait_terminal(client, job_id)
    for filename in ("..%2F..%2Fsecret.txt", "..%2Fsummary.json", "%2e%2e%2fsecret.txt", "..%2F..%2Fetc%2Fpasswd"):
        response = client.get(f"/api/v1/docking/jobs/{job_id}/artifacts/{filename}")
        assert response.status_code in {400, 403}, filename
        assert "root" not in response.text.lower()
    # A traversal that reaches the router is rejected by the filename allowlist.
    literal = client.get(f"/api/v1/docking/jobs/{job_id}/artifacts/..%5C..%5Csecret.txt")
    assert literal.status_code in {400, 403}


def test_openapi_exposes_only_commercial_routes(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    spec = response.json()
    paths = set(spec["paths"])
    assert paths == EXPECTED_PATHS
    assert set(spec["paths"]["/api/v1/docking/jobs"]) == {"get", "post"}
    joined = " ".join(paths).lower()
    for forbidden in (
        "cameo", "casp", "cleanup", "goal", "license", "audit", "benchmark",
        "product", "validated", "security", "metrics", "simulate",
    ):
        assert forbidden not in joined
    assert "/" not in {path for path in paths if path.startswith(("/product", "/cameo", "/goal"))}


def test_cancel_running_job_is_sticky(tmp_path):
    started = threading.Event()
    release = threading.Event()

    def blocking_executor(receptor_path, ligand_path, out_dir, pocket):
        started.set()
        release.wait(timeout=10)
        return {"status": "succeeded", "ranking": []}

    app = create_app(work_dir=tmp_path, executor=blocking_executor)
    with TestClient(app) as test_client:
        job_id = submit_job(test_client).json()["job_id"]
        assert started.wait(timeout=5)
        # Wait until the worker has published its running state.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if test_client.get(f"/api/v1/docking/jobs/{job_id}").json()["status"] == "running":
                break
            time.sleep(0.01)
        cancel = test_client.post(f"/api/v1/docking/jobs/{job_id}/cancel")
        assert cancel.status_code == 200
        assert cancel.json()["status"] == "cancelled"
        release.set()
        time.sleep(0.1)
        after = test_client.get(f"/api/v1/docking/jobs/{job_id}").json()
        assert after["status"] == "cancelled"
        # Cancelling a finished/cancelled job is idempotent.
        assert test_client.post(f"/api/v1/docking/jobs/{job_id}/cancel").json()["status"] == "cancelled"


def test_executor_failure_and_pipeline_failure_are_reported(tmp_path):
    def raising_executor(receptor_path, ligand_path, out_dir, pocket):
        raise RuntimeError("engine exploded")

    def failed_executor(receptor_path, ligand_path, out_dir, pocket):
        summary = {"status": "failed", "error": "no pose survived validity checks", "ranking": []}
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    with TestClient(create_app(work_dir=tmp_path / "a", executor=raising_executor)) as client:
        job_id = submit_job(client).json()["job_id"]
        job = wait_terminal(client, job_id)
        assert job["status"] == "failed"
        assert "RuntimeError: engine exploded" in job["error"]
        assert job["summary"] is None

    with TestClient(create_app(work_dir=tmp_path / "b", executor=failed_executor)) as client:
        job_id = submit_job(client).json()["job_id"]
        job = wait_terminal(client, job_id)
        assert job["status"] == "failed"
        assert "no pose survived" in job["error"]
        assert job["summary"]["status"] == "failed"
        assert "summary.json" in job["artifacts"]


def test_submit_validation_errors(client):
    no_ligand = client.post("/api/v1/docking/jobs", json={"receptor": job_payload()["receptor"]})
    assert no_ligand.status_code == 422

    for body in (
        job_payload(receptor="receptor.txt"),
        job_payload(ligand_content=""),
        job_payload(receptor_content=""),
    ):
        assert client.post("/api/v1/docking/jobs", json=body).status_code == 400

    for bad_pocket in (
        "not-json",
        [],
        {"center": [1, 2], "size": [10, 10, 10]},
        {"center": ["NaN", 0, 0], "size": [10, 10, 10]},
        {"center": [0, 0, 0], "size": [10, 0, 10]},
    ):
        response = client.post("/api/v1/docking/jobs", json=job_payload(pocket=bad_pocket))
        assert response.status_code == 400, bad_pocket


def test_default_executor_is_lazy_binding():
    app = create_app(work_dir="/tmp/unused-commercial-work-dir")
    config = app.state.commercial_config
    assert config["executor"] is commercial_app.default_docking_executor
    assert config["executor_injected"] is False
    source = open(commercial_app.__file__, encoding="utf-8").read().lower()
    assert "fake result" not in source
