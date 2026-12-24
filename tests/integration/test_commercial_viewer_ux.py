"""W3 Wave 1: commercial viewer UX contracts (auth token, pose ranking, SDF artifact)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.commercial_app import create_app

ROOT = Path(__file__).resolve().parents[2]
VIEWER = ROOT / "viewer"
RECEPTOR_PDB = "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\nEND\n"
LIGAND_SDF = "ligand\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n"
SDF_DOWNLOAD_LABEL = "SDF 다운로드 (결합차수·점수 포함)"
SD_TAGS = ("rank", "candidate", "score", "rescore", "validity", "version", "claim_safe")
POSE_PDB = "MODEL        1\n" + RECEPTOR_PDB + (
    "HETATM    2  C1  LIG L   1       1.000   1.000   1.000  1.00  0.00           C\nENDMDL\n"
)
POSE_SDF = (
    "ligand\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\n"
    "M  END\n"
    ">  <rank>\n1\n\n"
    ">  <candidate>\ncand-1\n\n"
    ">  <score>\n-7.500\n\n"
    ">  <rescore>\n-7.800\n\n"
    ">  <validity>\nvalid\n\n"
    ">  <version>\nv0.5.0-beta\n\n"
    ">  <claim_safe>\nfalse\n\n"
    "$$$$\n"
)
LEGACY_INDEX_STRINGS = (
    "MD Dynamics Viewer", "commercial_bridge.js", "dockingReceptorInput",
    "Receptor (PDB only)", "Ligand (SDF/MOL/PDB)",
    'id="dockingReceptorInput" accept=".pdb"',
    'id="dockingLigandInput" accept=".sdf,.mol,.pdb"',
    'id="fileInput" accept=".pdb,.cif,',
)


def make_executor():
    def executor(receptor_path, ligand_path, out_dir, pocket):
        assert receptor_path.is_file() and ligand_path.is_file()
        summary = {
            "status": "succeeded",
            "claim_safe": False,
            "backend": "test-backend",
            "pocket": pocket,
            "ranking": [
                {
                    "rank": 1,
                    "score": -7.5,
                    "score_terms": {"hbond": 2.1, "vdw": -8.4, "total": -6.3},
                    "rescorer_r3_score": -7.8,
                    "rescore_score": -7.6,
                    "validity": {"valid": True},
                    "refined": True,
                    "interactions": {
                        "evidence_tier": "evidence_only",
                        "hbond_count": 1,
                        "hbonds": [
                            {"receptor_residue": "A:10", "distance_angstrom": 2.8},
                        ],
                    },
                },
                {
                    "rank": 2,
                    "score": -6.2,
                    "score_terms": {"hbond": 1.0, "vdw": -7.2, "total": -6.2},
                    "validity": {"valid": True},
                    "refined": False,
                    "interactions": {"hbond_count": 0},
                },
            ],
        }
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        (out_dir / "top_poses.pdb").write_text(POSE_PDB, encoding="utf-8")
        (out_dir / "top_poses.sdf").write_text(POSE_SDF, encoding="utf-8")
        return summary
    return executor


def job_payload():
    return {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
        "ligand": {"filename": "ligand.sdf", "content": LIGAND_SDF},
    }


def wait_terminal(client, job_id, *, headers=None, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/docking/jobs/{job_id}", headers=headers)
        assert response.status_code == 200
        payload = response.json()
        if payload["progress"]["terminal"]:
            return payload
        time.sleep(0.02)
    raise AssertionError("job did not reach a terminal state")


def _slice_between(source, start_marker, end_marker):
    start = source.index(start_marker)
    end = source.index(end_marker, start)
    return source[start:end]


def test_viewer_ux_static_html_and_js_contract():
    index = (VIEWER / "index.html").read_text(encoding="utf-8")
    bridge = (VIEWER / "commercial_bridge.js").read_text(encoding="utf-8")
    style = (VIEWER / "style.css").read_text(encoding="utf-8")

    for text in LEGACY_INDEX_STRINGS:
        assert text in index, text
    assert re.search(
        r'<input\b[^>]*\btype="password"[^>]*\bid="dockingApiToken"'
        r'|<input\b[^>]*\bid="dockingApiToken"[^>]*\btype="password"',
        index,
    )
    assert 'for="dockingApiToken"' in index
    assert "API Token (선택, Bearer)" in index
    assert 'id="dockingPoseDetail"' in index
    assert 'id="btnFocusBinding"' in index
    assert "top_poses.sdf" in index and SDF_DOWNLOAD_LABEL in index
    assert "localStorage" not in index.lower()
    assert "sessionStorage" in index

    # Token handling:
    assert "sessionStorage" in bridge
    assert "localStorage" not in bridge.lower()
    assert "Bearer " in bridge and "Authorization" in bridge
    assert "authHeaders" in bridge
    assert bridge.count("authHeaders(") >= 4  # definition + api + download + load

    api_body = _slice_between(bridge, "async function api(", "function updateHealthBadge")
    assert "authHeaders(options.headers)" in api_body
    assert "detail" in api_body

    download_body = _slice_between(bridge, "async function downloadArtifact", "function renderArtifacts")
    assert "authHeaders(" in download_body
    assert ".blob()" in download_body
    assert "URL.createObjectURL" in download_body
    assert "URL.revokeObjectURL" in download_body
    assert "anchor.download" in download_body

    load_body = _slice_between(bridge, "async function loadArtifactIntoViewer", "function triggerBindingFocus")
    assert "authHeaders(" in load_body
    assert "triggerBindingFocus();" in load_body
    focus_body = _slice_between(bridge, "function triggerBindingFocus", "async function loadResult")
    assert "btnFocusBinding" in focus_body
    assert "try {" in focus_body and "catch (error)" in focus_body

    load_result_body = _slice_between(bridge, "async function loadResult", "async function waitForJob")
    assert load_result_body.index("top_poses\\.pdb") < load_result_body.index("top_poses\\.sdf")
    assert "top_poses\\.sdf" in load_result_body

    # Artifact UX:
    assert "top_poses.sdf" in bridge
    assert SDF_DOWNLOAD_LABEL in bridge
    assert "top_poses.pdb" in bridge
    assert "innerHTML" not in bridge
    artifacts_body = _slice_between(bridge, "function renderArtifacts", "function renderJob")
    assert "artifactUrl" in artifacts_body
    assert "downloadArtifact" in artifacts_body

    assert ".pose-rank-row.selected" in style
    assert ".docking-artifact-row.primary" in style
    assert ".artifact-sdf-download" in style


def test_commercial_bridge_node_syntax_check():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not available")
    result = subprocess.run(
        [node, "--check", str(VIEWER / "commercial_bridge.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_viewer_assets_served_and_auth_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "1")
    monkeypatch.setenv("PRODUCT_API_TOKEN", "secret")
    app = create_app(work_dir=tmp_path, executor=make_executor())
    bearer = {"Authorization": "Bearer secret"}
    with TestClient(app) as client:
        index = client.get("/")
        assert index.status_code == 200
        assert index.headers["content-type"].startswith("text/html")
        for text in (*LEGACY_INDEX_STRINGS, "dockingApiToken", "API Token (선택, Bearer)",
                     "dockingPoseDetail", "btnFocusBinding"):
            assert text in index.text, text
        bridge = client.get("/commercial_bridge.js")
        assert bridge.status_code == 200
        for text in ("/api/v1/health", "/api/v1/docking/jobs", "loadStructureTextIntoViewer",
                     "sessionStorage", "authHeaders", "URL.createObjectURL",
                     "triggerBindingFocus", "btnFocusBinding", "top_poses.sdf",
                     SDF_DOWNLOAD_LABEL):
            assert text in bridge.text, text
        style = client.get("/style.css")
        assert style.status_code == 200
        assert ".pose-rank-row.selected" in style.text and ".artifact-sdf-download" in style.text

        # Liveness stays unauthenticated; protected API routes fail closed with detail.
        assert client.get("/api/v1/health").status_code == 200
        denied_list = client.get("/api/v1/docking/jobs")
        assert denied_list.status_code == 401
        assert denied_list.json()["detail"]
        denied_submit = client.post("/api/v1/docking/jobs", json=job_payload())
        assert denied_submit.status_code == 401
        assert denied_submit.json()["detail"]

        submitted = client.post("/api/v1/docking/jobs", json=job_payload(), headers=bearer)
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()["job_id"]
        job = wait_terminal(client, job_id, headers=bearer)
        assert job["status"] == "succeeded"
        assert {"summary.json", "top_poses.pdb", "top_poses.sdf"} <= set(job["artifacts"])
        assert job["summary"]["ranking"][0]["rescorer_r3_score"] == -7.8
        assert job["summary"]["claim_safe"] is False

        for name, media_type, marker in (
            ("top_poses.pdb", "chemical/x-pdb", "MODEL        1"),
            ("top_poses.sdf", "chemical/x-mdl-sdfile", "$$$$"),
        ):
            url = f"/api/v1/docking/jobs/{job_id}/artifacts/{name}"
            unauthorized = client.get(url)
            assert unauthorized.status_code == 401
            assert unauthorized.json()["detail"]
            wrong = client.get(url, headers={"Authorization": "Bearer wrong"})
            assert wrong.status_code == 401
            allowed = client.get(url, headers=bearer)
            assert allowed.status_code == 200
            assert allowed.headers["content-type"].startswith(media_type)
            disposition = allowed.headers.get("content-disposition", "")
            assert "attachment" in disposition and name in disposition
            assert marker in allowed.text
            if name == "top_poses.sdf":
                for tag in SD_TAGS:
                    assert f">  <{tag}>" in allowed.text, tag
                assert ">  <claim_safe>\nfalse" in allowed.text

        # X-API-Key remains accepted alongside Bearer.
        assert client.get("/api/v1/docking/jobs", headers={"X-API-Key": "secret"}).status_code == 200


def test_unauthenticated_artifact_download_works_when_auth_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.delenv("PRODUCT_API_TOKEN", raising=False)
    app = create_app(work_dir=tmp_path, executor=make_executor())
    with TestClient(app) as client:
        submitted = client.post("/api/v1/docking/jobs", json=job_payload())
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()["job_id"]
        job = wait_terminal(client, job_id)
        assert job["status"] == "succeeded"
        for name, media_type in (("top_poses.pdb", "chemical/x-pdb"),
                                 ("top_poses.sdf", "chemical/x-mdl-sdfile")):
            response = client.get(f"/api/v1/docking/jobs/{job_id}/artifacts/{name}")
            assert response.status_code == 200
            assert response.headers["content-type"].startswith(media_type)
