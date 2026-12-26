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
    ">  <version>\nv0.13.0-beta\n\n"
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

NODE_VM_HARNESS = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

const pdb = [
  "MODEL        1",
  "REMARK    RANK 1 SCORE -7.5000",
  "ATOM      1  N   ALA A  10       0.000   0.000   0.000  1.00 20.00           N",
  "ATOM      2  CA  GLY A  11       1.500   0.000   0.000  1.00 20.00           C",
  "HETATM    3  N1  LIG L   1       2.800   0.000   0.000  1.00  0.00           N",
  "ENDMDL",
  "MODEL        2",
  "REMARK    RANK 2 SCORE -6.2000",
  "ATOM      1  N   ALA A  10       0.000   0.000   0.000  1.00 20.00           N",
  "ATOM      2  CA  GLY A  11       1.500   0.000   0.000  1.00 20.00           C",
  "HETATM    3  N1  LIG L   1       7.000   0.000   0.000  1.00  0.00           N",
  "ENDMDL",
  "END",
].join("\n");
const interactions = {
  hbonds: [{
    receptor_residue: "A:ALA10", chain_id: "A", residue_name: "ALA",
    residue_number: 10, receptor_atom_name: "N", ligand_atom_name: "N1",
    ligand_atom_index: 0, distance_angstrom: 2.8,
  }],
  key_residues: ["A:ALA10", "A:GLY11"],
};

const appCtx = {
  console,
  window: { location: { search: "", protocol: "http:" }, setTimeout, clearTimeout },
  document: { addEventListener() {}, getElementById() { return null; } },
  requestAnimationFrame: () => 0,
  cancelAnimationFrame() {},
};
appCtx.window.window = appCtx.window;
vm.createContext(appCtx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), appCtx);
const viewer = appCtx.window.BetelgeuzeViewer;
assert(viewer && typeof viewer.buildDockingOverlaySegments === "function");
assert(viewer && typeof viewer.loadCompareSplit === "function");
const models = viewer.parseDockingPoseModels(pdb);
assert.strictEqual(models.length, 2);
assert.strictEqual(models[0].rank, 1);
assert.strictEqual(models[1].rank, 2);
const seg1 = viewer.buildDockingOverlaySegments(pdb, interactions, { poseRank: 1 });
assert(seg1.length >= 2, "expected hbond + key residue fallback");
const hbond = seg1.find((segment) => segment.kind === "hbond");
assert(hbond, "hbond segment missing");
assert.deepStrictEqual(Array.from(hbond.start), [0, 0, 0]);
assert(Math.abs(hbond.end[0] - 2.8) < 1e-6 && Math.abs(hbond.end[1]) < 1e-6);
const gly = seg1.find((segment) => String(segment.residueLabel).includes("GLY11"));
assert(gly, "key_residue fallback missing");
assert.deepStrictEqual(Array.from(gly.start), [1.5, 0, 0]);
const seg2 = viewer.buildDockingOverlaySegments(pdb, interactions, { poseRank: 2 });
const hbond2 = seg2.find((segment) => segment.kind === "hbond");
assert(hbond2 && Math.abs(hbond2.end[0] - 7.0) < 1e-6, "pose 2 model coords not selected");
const split = viewer.splitPdbModelBlocks(pdb);
assert.strictEqual(split.length, 2);
const setResult = viewer.setDockingInteractions({ pdbText: pdb, interactions, poseRank: 2, jobId: "job-a" });
assert.strictEqual(setResult.ok, true);
assert.strictEqual(setResult.segmentCount, seg2.length);
assert.strictEqual(viewer.getDockingOverlayState().dockingInteractions.poseRank, 2);
viewer.clearDockingInteractions();
assert.strictEqual(viewer.getDockingOverlayState().segmentCount, 0);

(async () => {
  const compare = await viewer.loadCompareSplit({
    textA: split[0], textB: split[1], titleA: "Top-1", titleB: "Top-K",
  });
  assert.strictEqual(compare.ok, true);
  assert.strictEqual(compare.mode, "compare");
  assert.strictEqual(compare.viewerReady, false);
  assert.strictEqual(viewer.getDockingOverlayState().viewerMode, "compare");
  const cleared = await viewer.clearCompareSplit();
  assert.strictEqual(cleared.ok, true);
  assert.strictEqual(viewer.getDockingOverlayState().viewerMode, "single");

  const nodes = {};
  const makeNode = (id) => ({
    id, value: "", disabled: false, files: [], dataset: {}, style: {},
    classList: { toggle() {} }, addEventListener() {}, setAttribute() {},
    querySelectorAll() { return []; }, replaceChildren() {}, appendChild() {}, click() {},
  });
  ["dockingApiToken", "dockingJobStatus", "btnDockingCompare", "btnDockingSingleView"].forEach((id) => {
    nodes[id] = makeNode(id);
  });
  nodes.dockingApiToken.value = "secret-token";
  const documentStub = {
    readyState: "loading",
    getElementById: (id) => nodes[id] || null,
    createElement: (tag) => makeNode(tag),
    addEventListener() {},
    body: { appendChild() {} },
  };
  const fetchCalls = [];
  const comparePayloads = [];
  const pdb3 = pdb.replace(/\nEND$/, "") + "\n" + [
    "MODEL        3",
    "REMARK    RANK 3 SCORE -5.1000",
    "ATOM      1  N   ALA A  10       0.000   0.000   0.000  1.00 20.00           N",
    "ATOM      2  CA  GLY A  11       1.500   0.000   0.000  1.00 20.00           C",
    "HETATM    3  N1  LIG L   1       9.000   0.000   0.000  1.00  0.00           N",
    "ENDMDL",
    "END",
  ].join("\n");
  const bridgeCtx = {
    console, setTimeout, clearTimeout, Headers,
    Event: class {}, Blob: class {},
    URL: { createObjectURL: () => "blob:x", revokeObjectURL() {} },
    document: documentStub,
    fetch: async (url, options = {}) => {
      fetchCalls.push({
        url: String(url),
        auth: options.headers && options.headers.get ? options.headers.get("Authorization") : null,
      });
      if (String(url).includes("/artifacts/top_poses.pdb")) {
        return { ok: true, status: 200, text: async () => pdb3, json: async () => ({}) };
      }
      return { ok: true, status: 200, json: async () => ({ status: "ok" }), text: async () => "" };
    },
    window: {
      location: { protocol: "http:" },
      sessionStorage: {
        _store: {},
        getItem(k) { return this._store[k] ?? null; },
        setItem(k, v) { this._store[k] = v; },
        removeItem(k) { delete this._store[k]; },
      },
      BetelgeuzeViewer: {
        loadCompareSplit: async (payload) => {
          comparePayloads.push(payload);
          return { ok: true, mode: "compare", viewerReady: true };
        },
        clearCompareSplit: async () => ({ ok: true, mode: "single" }),
        setDockingInteractions: () => ({ ok: true, segmentCount: 1 }),
        clearDockingInteractions: () => ({ ok: true }),
      },
    },
  };
  bridgeCtx.window.window = bridgeCtx.window;
  bridgeCtx.window.document = documentStub;
  vm.createContext(bridgeCtx);
  vm.runInContext(fs.readFileSync(process.argv[3], "utf8"), bridgeCtx);
  const bridge = bridgeCtx.window.CommercialBridge;
  assert(bridge && typeof bridge.splitPdbModels === "function");
  assert.strictEqual(bridge.splitPdbModels(pdb3).length, 3);
  const selection = bridge.selectCompareModels(pdb3);
  assert.strictEqual(selection.modelCount, 3);
  assert.strictEqual(selection.singleModel, false);
  assert(selection.top1.includes("RANK 1"), "top1 model unexpected");
  assert(selection.topK.includes("RANK 3"), "topK should be last model");
  const singleSelection = bridge.selectCompareModels(split[0]);
  assert.strictEqual(singleSelection.singleModel, true);
  assert.strictEqual(singleSelection.top1, singleSelection.topK);
  assert.strictEqual(bridge.selectCompareModels(""), null);
  const auth = bridge.authHeaders();
  assert.strictEqual(auth.get("Authorization"), "Bearer secret-token");
  const explicit = bridge.authHeaders({ Authorization: "Bearer explicit" });
  assert.strictEqual(explicit.get("Authorization"), "Bearer explicit");
  const job = {
    job_id: "job-42",
    status: "succeeded",
    artifacts: ["summary.json", "top_poses.pdb", "top_poses.sdf"],
    summary: { ranking: [{ rank: 1, score: -7.5, interactions }] },
  };
  const compareResult = await bridge.loadCompareTop1VsTopK(job);
  assert.strictEqual(compareResult.ok, true);
  assert.strictEqual(fetchCalls.length, 1);
  assert(fetchCalls[0].url.endsWith("/artifacts/top_poses.pdb"));
  assert.strictEqual(fetchCalls[0].auth, "Bearer secret-token");
  assert.strictEqual(comparePayloads.length, 1);
  assert(comparePayloads[0].textA.includes("MODEL        1"));
  assert(comparePayloads[0].textB.includes("MODEL        3"));
  assert(comparePayloads[0].titleA.includes("Top-1"));
  assert(comparePayloads[0].titleB.includes("Top-K"));
  console.log("viewer node vm checks passed");
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
"""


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
    assert "fetchArtifactText" in load_body
    assert "triggerBindingFocus();" in load_body
    fetch_body = _slice_between(bridge, "async function fetchArtifactText", "async function ensureTopPosesPdbText")
    assert "authHeaders(" in fetch_body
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


def test_commercial_viewer_node_syntax_check():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not available")
    for script in ("viewer/app.js", "viewer/commercial_bridge.js"):
        result = subprocess.run(
            [node, "--check", str(ROOT / script)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, f"{script}: {result.stderr}"


def test_viewer_node_vm_pure_helpers_and_compare_flow(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not available")
    harness = tmp_path / "viewer_vm_harness.js"
    harness.write_text(NODE_VM_HARNESS, encoding="utf-8")
    result = subprocess.run(
        [node, str(harness), str(VIEWER / "app.js"), str(VIEWER / "commercial_bridge.js")],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "viewer node vm checks passed" in result.stdout


def test_wave2_compare_overlay_cif_and_legacy_cleanup_contract():
    index = (VIEWER / "index.html").read_text(encoding="utf-8")
    app_js = (VIEWER / "app.js").read_text(encoding="utf-8")
    bridge = (VIEWER / "commercial_bridge.js").read_text(encoding="utf-8")
    style = (VIEWER / "style.css").read_text(encoding="utf-8")

    for text in LEGACY_INDEX_STRINGS:
        assert text in index, text
    assert 'id="dockingReceptorCifInput" accept=".cif,.mmcif"' in index
    assert "Receptor (CIF/mmCIF, 선택)" in index
    assert 'id="btnDockingCompare"' in index and "Top-1 vs Top-K 분할 비교" in index
    assert 'id="btnDockingSingleView"' in index and "단일 뷰어 복원" in index
    assert "compareSplitLayout" in index and "compareViewerA" in index and "compareViewerB" in index

    # Legacy Wetlab / commercialization ops UI is removed from the commercial shell.
    for removed in ("opsSurfaceStrip", "wetlabExecutionBadge", "engineQueueBadge",
                    "viewerUsabilityBadge", "blockerSurfacePanel"):
        assert removed not in index, removed
    assert "Wave 2" in app_js and "blocker panel" in app_js
    assert "loadCurrentBlockerSurface" in app_js

    # app.js compare + docking interaction overlay API.
    for token in (
        "window.BetelgeuzeViewer", "loadCompareSplit", "clearCompareSplit",
        "setDockingInteractions", "clearDockingInteractions",
        "splitPdbModelBlocks", "parseDockingPoseModels", "buildDockingOverlaySegments",
        "compareSplitLayout", "compareViewerA", "compareViewerB",
        "compareViewerATitle", "compareViewerBTitle", "showCompareSplitLayout",
        "loadStructureIntoNamedViewer", "state.viewerMode = 'compare'",
        "state.viewerMode = 'single'", "interactionOverlay", "btnFocusBinding",
        "window.loadStructureTextIntoViewer = loadStructureTextIntoViewer",
        "dockingOverlaySegments",
    ):
        assert token in app_js, token
    assert "showSingleViewerLayout" in _slice_between(app_js, "async function clearCompareSplit", "async function loadSceneIntoViewer")

    # Bridge top-1 / top-K compare, overlay sync, and CIF receptor selection.
    for token in (
        "loadCompareTop1VsTopK", "restoreDockingSingleView", "btnDockingCompare",
        "btnDockingSingleView", "splitPdbModels", "selectCompareModels",
        "topPosesPdbCache", "syncDockingInteractionsForPose", "setDockingInteractions",
        "clearDockingInteractions", "loadCompareSplit", "clearCompareSplit",
        "dockingReceptorCifInput", "dockingReceptorInput", "top_poses.pdb", "top_poses.sdf",
    ):
        assert token in bridge, token
    compare_body = _slice_between(bridge, "async function loadCompareTop1VsTopK", "async function restoreDockingSingleView")
    assert "ensureTopPosesPdbText" in compare_body
    assert "selectCompareModels" in compare_body
    assert "loadCompareSplit" in compare_body
    assert "titleA" in compare_body and "titleB" in compare_body
    assert "Top-1" in compare_body and "Top-K" in compare_body
    submit_body = _slice_between(bridge, "async function submitJob", "async function cancelJob")
    assert "dockingReceptorCifInput" in submit_body
    assert "receptorCif || receptorInput" in submit_body
    assert "filename: receptor.name" in submit_body
    overlay_body = _slice_between(bridge, "async function syncDockingInteractionsForPose", "function updateDockingCompareControls")
    assert "authHeaders" in _slice_between(bridge, "async function fetchArtifactText", "async function ensureTopPosesPdbText")
    assert "ensureTopPosesPdbText" in overlay_body
    assert "setDockingInteractions" in overlay_body
    assert "interactions:" in overlay_body
    assert "innerHTML" not in bridge
    assert "localStorage" not in bridge.lower()
    assert ".docking-compare-tools" in style

    # Required Wave 1 bridge tokens survive.
    for token in ("score_terms", "interactions", "top pose interactions",
                  "H-bond residues", "appendTopPoseDetails", "textContent"):
        assert token in bridge, token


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
                     "dockingPoseDetail", "btnFocusBinding",
                     'id="dockingReceptorCifInput" accept=".cif,.mmcif"',
                     "Receptor (CIF/mmCIF, 선택)", 'id="btnDockingCompare"',
                     "Top-1 vs Top-K 분할 비교", 'id="btnDockingSingleView"', "단일 뷰어 복원"):
            assert text in index.text, text
        for removed in ("opsSurfaceStrip", "wetlabExecutionBadge", "blockerSurfacePanel"):
            assert removed not in index.text, removed
        app_js = client.get("/static/app.js")
        assert app_js.status_code == 200
        for text in ("BetelgeuzeViewer", "loadCompareSplit", "setDockingInteractions",
                     "buildDockingOverlaySegments", "interactionOverlay"):
            assert text in app_js.text, text
        bridge = client.get("/commercial_bridge.js")
        assert bridge.status_code == 200
        for text in ("/api/v1/health", "/api/v1/docking/jobs", "loadStructureTextIntoViewer",
                     "sessionStorage", "authHeaders", "URL.createObjectURL",
                     "triggerBindingFocus", "btnFocusBinding", "top_poses.sdf",
                     SDF_DOWNLOAD_LABEL, "loadCompareTop1VsTopK", "btnDockingCompare",
                     "btnDockingSingleView", "selectCompareModels", "dockingReceptorCifInput",
                     "setDockingInteractions", "loadCompareSplit"):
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


def test_wave10b_w3_r4_vs_ranking_and_flex_before_after_ui_contract():
    index = (VIEWER / "index.html").read_text(encoding="utf-8")
    bridge = (VIEWER / "commercial_bridge.js").read_text(encoding="utf-8")
    style = (VIEWER / "style.css").read_text(encoding="utf-8")
    for col in (
        "Pose score",
        "Predicted pKd",
        "VS rank score",
        "Confidence",
        "Applicability warning",
    ):
        assert col in index
    assert 'id="r4AffinityDisplay"' in index
    assert 'id="flexBeforeAfterToggle"' in index
    assert 'id="flexBeforeAfterPanel"' in index
    for key in ("pose_score", "predicted_pKd", "vs_rank_score", "confidence_tier", "applicability_warning"):
        assert key in bridge
    assert "r4EntryForJob" in bridge
    assert "flexBeforeAfterPanel" in bridge
    assert "affinityEl.textContent" in bridge
    assert "innerHTML" not in bridge
    assert "localStorage" not in bridge.lower()
    assert ".r4-affinity-display" in style and ".flex-before-after" in style
