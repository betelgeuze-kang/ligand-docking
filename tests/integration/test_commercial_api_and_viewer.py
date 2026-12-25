"""W3: slim commercial API + viewer bridge lifecycle tests."""
from __future__ import annotations

import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from api import commercial_app
from api.commercial_app import create_app

RECEPTOR_PDB = "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\nEND\n"
LIGAND_SDF = "ligand\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n"
EXPECTED_PATHS = {
    "/", "/api/v1/health", "/api/v1/docking/jobs", "/api/v1/docking/jobs/{job_id}",
    "/api/v1/docking/jobs/{job_id}/artifacts/{filename}", "/api/v1/docking/jobs/{job_id}/cancel",
    "/api/v1/docking/batches",
    "/api/v1/docking/batches/{batch_id}/artifacts/{filename}",
}

def make_executor(seen_pockets=None):
    def executor(receptor_path, ligand_path, out_dir, pocket):
        assert receptor_path.is_file() and ligand_path.is_file()
        if seen_pockets is not None:
            seen_pockets.append(pocket)
        summary = {"status": "succeeded", "claim_safe": False, "backend": "test-backend", "pocket": pocket,
                   "ranking": [
                       {"rank": 1, "score": -7.5, "validity": {"valid": True}, "refined": False},
                       {"rank": 2, "score": -6.2, "validity": {"valid": True}, "refined": True},
                   ]}
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        pose = "MODEL        1\n" + RECEPTOR_PDB + (
            "HETATM    2  C1  LIG L   1       1.000   1.000   1.000  1.00  0.00           C\nENDMDL\n")
        (out_dir / "top_poses.pdb").write_text(pose, encoding="utf-8")
        return summary
    return executor

def job_payload(receptor="receptor.pdb", ligand="ligand.sdf", pocket=None,
                receptor_content=RECEPTOR_PDB, ligand_content=LIGAND_SDF):
    body = {"receptor": {"filename": receptor, "content": receptor_content},
            "ligand": {"filename": ligand, "content": ligand_content}}
    if pocket is not None:
        body["pocket"] = pocket
    return body

def submit_job(client, *, pocket=None):
    return client.post("/api/v1/docking/jobs", json=job_payload(pocket=pocket))

def wait_terminal(client, job_id, timeout=10.0, headers=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/docking/jobs/{job_id}", headers=headers)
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
    assert index.status_code == 200 and index.headers["content-type"].startswith("text/html")
    for text in ("MD Dynamics Viewer", "commercial_bridge.js", "dockingReceptorInput",
                 "Receptor (PDB only)", "Ligand (SDF/MOL/PDB)",
                 'id="dockingReceptorInput" accept=".pdb"',
                 'id="dockingLigandInput" accept=".sdf,.mol,.pdb"',
                 'id="fileInput" accept=".pdb,.cif,'):
        assert text in index.text, text
    assert index.headers["x-content-type-options"] == "nosniff"
    bridge = client.get("/commercial_bridge.js")
    assert bridge.status_code == 200
    for text in ("/api/v1/health", "/api/v1/docking/jobs", "loadStructureTextIntoViewer"):
        assert text in bridge.text, text
    static_app = client.get("/static/app.js")
    assert static_app.status_code == 200
    assert "loadStructureTextIntoViewer" in static_app.text

def test_health_reports_injected_executor(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok" and payload["api_version"] == "v1"
    assert payload["executor"] == "injected" and payload["executor_available"] is True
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
        assert submitted["job_id"] and submitted["status"] in {"queued", "running", "succeeded"}
        job = wait_terminal(test_client, submitted["job_id"])
        assert job["status"] == "succeeded" and pockets == [pocket]
        assert job["error"] is None and job["summary"]["claim_safe"] is False
        assert job["summary"]["status"] == "succeeded"
        assert [row["rank"] for row in job["summary"]["ranking"]] == [1, 2]
        assert {"summary.json", "top_poses.pdb"} <= set(job["artifacts"])
        listing = test_client.get("/api/v1/docking/jobs")
        assert listing.status_code == 200
        assert any(item["job_id"] == submitted["job_id"] for item in listing.json()["jobs"])
        pose = test_client.get(f"/api/v1/docking/jobs/{submitted['job_id']}/artifacts/top_poses.pdb")
        assert pose.status_code == 200
        assert pose.headers["content-type"].startswith("chemical/x-pdb")
        assert "attachment" in pose.headers["content-disposition"] and "MODEL        1" in pose.text
        summary = test_client.get(f"/api/v1/docking/jobs/{submitted['job_id']}/artifacts/summary.json")
        assert summary.status_code == 200 and summary.json() == job["summary"]
        missing = test_client.get(f"/api/v1/docking/jobs/{submitted['job_id']}/artifacts/missing.pdb")
        assert missing.status_code == 404
        assert test_client.get("/api/v1/docking/jobs/does-not-exist").status_code == 404
    # A fresh app process can still read the persisted job and its artifacts.
    with TestClient(create_app(work_dir=tmp_path, executor=make_executor())) as restarted:
        persisted = restarted.get(f"/api/v1/docking/jobs/{submitted['job_id']}")
        assert persisted.status_code == 200
        assert persisted.json()["status"] == "succeeded"
        assert persisted.json()["summary"]["ranking"][0]["score"] == -7.5
        assert restarted.get(
            f"/api/v1/docking/jobs/{submitted['job_id']}/artifacts/top_poses.pdb").status_code == 200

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
    paths = set(response.json()["paths"])
    assert paths == EXPECTED_PATHS
    assert set(response.json()["paths"]["/api/v1/docking/jobs"]) == {"get", "post"}
    assert set(response.json()["paths"]["/api/v1/docking/batches"]) == {"get", "post"}
    joined = " ".join(paths).lower()
    for forbidden in ("cameo", "casp", "cleanup", "goal", "license", "audit", "benchmark",
                      "product", "validated", "security", "metrics", "simulate"):
        assert forbidden not in joined
    assert "/" not in {path for path in paths if path.startswith(("/product", "/cameo", "/goal"))}

def test_cancel_running_job_is_sticky(tmp_path):
    started, release = threading.Event(), threading.Event()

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
        assert cancel.status_code == 200 and cancel.json()["status"] == "cancelled"
        release.set()
        time.sleep(0.1)
        assert test_client.get(f"/api/v1/docking/jobs/{job_id}").json()["status"] == "cancelled"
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
        job = wait_terminal(client, submit_job(client).json()["job_id"])
        assert job["status"] == "failed" and "RuntimeError: engine exploded" in job["error"]
        assert job["summary"] is None
    with TestClient(create_app(work_dir=tmp_path / "b", executor=failed_executor)) as client:
        job = wait_terminal(client, submit_job(client).json()["job_id"])
        assert job["status"] == "failed" and "no pose survived" in job["error"]
        assert job["summary"]["status"] == "failed" and "summary.json" in job["artifacts"]

def test_submit_validation_errors(client):
    no_ligand = client.post("/api/v1/docking/jobs", json={"receptor": job_payload()["receptor"]})
    assert no_ligand.status_code == 422
    for body in (job_payload(receptor="receptor.txt"), job_payload(receptor="receptor.ent"),
                 job_payload(ligand="ligand.smi"), job_payload(ligand="ligand.sd"),
                 job_payload(ligand="ligand.mol2"), job_payload(ligand="ligand.txt"),
                 job_payload(ligand_content=""), job_payload(receptor_content="")):
        assert client.post("/api/v1/docking/jobs", json=body).status_code == 400
    for bad_pocket in ("not-json", [], {"center": [1, 2], "size": [10, 10, 10]},
                       {"center": ["NaN", 0, 0], "size": [10, 10, 10]},
                       {"center": [0, 0, 0], "size": [10, 0, 10]}):
        response = client.post("/api/v1/docking/jobs", json=job_payload(pocket=bad_pocket))
        assert response.status_code == 400, bad_pocket

def test_cif_and_mmcif_receptor_uploads_are_accepted(client):
    for receptor_name, content in (
        ("receptor.cif", "data_test\n_cell.length_a 10.0\n"),
        ("receptor.mmcif", "data_test\n_cell.length_a 12.0\n"),
    ):
        response = client.post(
            "/api/v1/docking/jobs",
            json=job_payload(receptor=receptor_name, receptor_content=content),
        )
        assert response.status_code == 202, response.text
        job = wait_terminal(client, response.json()["job_id"])
        assert job["status"] == "succeeded"
        assert {"summary.json", "top_poses.pdb"} <= set(job["artifacts"])

def test_auth_required_enforcement(tmp_path, monkeypatch):
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "1")
    monkeypatch.setenv("PRODUCT_API_TOKEN", "secret")
    app = create_app(work_dir=tmp_path, executor=make_executor())
    with TestClient(app) as client:
        assert client.get("/api/v1/docking/jobs").status_code == 401
        bad = client.post("/api/v1/docking/jobs", json=job_payload())
        assert bad.status_code == 401 and bad.headers.get("www-authenticate") == "Bearer"
        assert bad.headers.get("x-content-type-options") == "nosniff"
        assert client.get("/api/v1/docking/jobs", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get("/api/v1/health").status_code == 200
        bearer = {"Authorization": "Bearer secret"}
        assert client.get("/api/v1/docking/jobs", headers=bearer).status_code == 200
        accepted = client.post("/api/v1/docking/jobs", json=job_payload(), headers=bearer)
        assert accepted.status_code == 202
        wait_terminal(client, accepted.json()["job_id"], headers=bearer)
        assert client.get("/api/v1/docking/jobs", headers={"X-API-Key": "secret"}).status_code == 200
        assert client.get("/").status_code == 200 and client.get("/openapi.json").status_code == 200
    monkeypatch.delenv("PRODUCT_API_TOKEN", raising=False)
    with TestClient(create_app(work_dir=tmp_path / "no-token", executor=make_executor())) as client:
        assert client.get("/api/v1/health").status_code == 200
        fail_closed = client.get("/api/v1/docking/jobs", headers={"Authorization": "Bearer secret"})
        assert fail_closed.status_code == 503
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.setenv("PRODUCT_API_TOKEN", "secret")
    with TestClient(create_app(work_dir=tmp_path / "auth-off", executor=make_executor())) as client:
        assert client.get("/api/v1/docking/jobs").status_code == 200

def test_job_pool_env_parsing_and_shutdown(tmp_path, monkeypatch):
    monkeypatch.setenv("BETELGEUZE_MAX_CONCURRENT_JOBS", "3")
    app = create_app(work_dir=tmp_path, executor=make_executor())
    config = app.state.commercial_config
    assert config["max_workers"] == 3 and config["job_pool"]._max_workers == 3
    with TestClient(app) as client:
        assert submit_job(client).status_code == 202
    assert config["job_pool"]._shutdown is True
    monkeypatch.setenv("BETELGEUZE_MAX_CONCURRENT_JOBS", "not-a-number")
    fallback = create_app(work_dir=tmp_path / "fallback", executor=make_executor())
    assert fallback.state.commercial_config["max_workers"] == 2

def test_default_executor_is_lazy_binding():
    app = create_app(work_dir="/tmp/unused-commercial-work-dir")
    config = app.state.commercial_config
    assert config["executor"] is commercial_app.default_docking_executor
    assert config["executor_injected"] is False
    source = open(commercial_app.__file__, encoding="utf-8").read().lower()
    assert "fake result" not in source
