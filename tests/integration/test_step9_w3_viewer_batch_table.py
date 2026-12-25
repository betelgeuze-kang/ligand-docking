"""Step 9 Wave A W3: viewer batch-results table UX integration tests.

Exercises the real ``/api/v1/docking/batches`` response produced by the
commercial API, then feeds it to the browser bridge in a Node VM harness with a
minimal DOM/fetch shim:
  * ligand name / SMILES / charge / stereoisomer count / Top-1 score / status
  * status filter + sort
  * row click immediately loads the selected pose into the 3D viewer
  * bulk CSV download and unified SDF download
All claim flags remain False; no torch is imported in this test module.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import textwrap
import time
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.commercial_app as commercial_app
from api.commercial_app import create_app

ROOT = Path(__file__).resolve().parents[2]
VIEWER = ROOT / "viewer"
RECEPTOR_PDB = "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\nEND\n"
TOP_POSES_PDB = "MODEL        1\n" + RECEPTOR_PDB + "ENDMDL\n"


def _fake_sdf(smiles: str) -> str:
    return (
        f"{smiles}\n"
        "  betelgeuze-w3-batch-test\n"
        "\n"
        "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
        "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "M  END\n"
        "$$$$\n"
    )


def _install_fake_smiles_prep(monkeypatch: pytest.MonkeyPatch) -> None:
    module = types.ModuleType("betelgeuze_engine_v2.io.smiles_prep")
    table = {
        "CC(=O)O": {
            "formal_charge": -1,
            "stereochemistry_status": "no_stereo_centers",
            "stereo_warnings": [],
            "stereoisomer_count": 1,
        },
        "C[C@H](N)C(=O)O": {
            "formal_charge": 0,
            "stereochemistry_status": "specified",
            "stereo_warnings": ["unspecified_tetrahedral_stereocenter_atom:1", "unspecified_tetrahedral_stereocenter_atom:3"],
            "stereoisomer_count": 4,
        },
        "c1ccccc1": {
            "formal_charge": 1,
            "stereochemistry_status": "no_stereo_centers",
            "stereo_warnings": [],
        },
    }

    def prepare_ligand_from_smiles(smiles: str, *, ph: float = 7.4, protonation_policy: str = "off", seed: int = 2026):
        meta = table.get(smiles, {"formal_charge": 0, "stereochemistry_status": "no_stereo_centers", "stereo_warnings": []})
        record = {
            "status": "ok",
            "error_code": None,
            "error": None,
            "input_smiles": smiles,
            "canonical_smiles": smiles,
            "prepared_smiles": smiles,
            "protonation_policy": protonation_policy,
            "ph": float(ph),
            "formal_charge": meta["formal_charge"],
            "stereochemistry_status": meta["stereochemistry_status"],
            "stereo_warnings": meta["stereo_warnings"],
            "heavy_atoms": max(1, len(smiles)),
            "rotatable_bonds": 1,
            "seed": seed,
            "sdf_text": _fake_sdf(smiles),
            "sdf_filename": "prepared_ligand.sdf",
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
        }
        if "stereoisomer_count" in meta:
            record["stereoisomer_count"] = meta["stereoisomer_count"]
        return record

    module.prepare_ligand_from_smiles = prepare_ligand_from_smiles  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "betelgeuze_engine_v2.io.smiles_prep", module)


def _make_executor():
    """Executor returns deterministic per-ligand scores/statuses; CCN fails."""
    def executor(receptor_path: Path, ligand_path: Path, out_dir: Path, pocket):
        ligand_text = ligand_path.read_text(encoding="utf-8")
        if "CCN\n" in ligand_text:
            raise RuntimeError("injected batch failure for CCN")
        if "CC(=O)O\n" in ligand_text:
            score, rank_id = -7.5, "job-aspirin"
        elif "C[C@H](N)C(=O)O\n" in ligand_text:
            score, rank_id = -9.2, "job-alanine"
        else:
            score, rank_id = -6.1, "job-benzene"
        summary = {
            "status": "succeeded",
            "claim_safe": False,
            "ranking": [{"rank": 1, "score": score, "validity": {"valid": True}, "refined": True}],
        }
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        (out_dir / "top_poses.pdb").write_text(TOP_POSES_PDB, encoding="utf-8")
        (out_dir / "top_poses.sdf").write_text(
            f"{rank_id} pose\n  w3\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\n"
            "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\nM  END\n$$$$\n",
            encoding="utf-8",
        )
        return summary

    return executor


def _wait_batch_terminal(client: TestClient, batch_id: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get("/api/v1/docking/batches")
        assert response.status_code == 200
        batch = next((b for b in response.json()["batches"] if b["batch_id"] == batch_id), None)
        assert batch is not None
        if batch["jobs"] and all(job["progress"]["terminal"] for job in batch["jobs"]):
            return batch
        time.sleep(0.02)
    raise AssertionError("batch did not reach terminal state")


def test_batch_api_payload_feeds_viewer_table_node_vm(tmp_path, monkeypatch):
    _install_fake_smiles_prep(monkeypatch)
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not available")
    work_dir = tmp_path / "api_work"
    app = create_app(work_dir=work_dir, executor=_make_executor())
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
                "ligand_smiles": ["CC(=O)O", "CCN", "C[C@H](N)C(=O)O", "c1ccccc1"],
                "prepare_ph": 7.4,
                "protonation_policy": "ph74_heuristic",
            },
        )
        assert response.status_code == 202, response.text
        batch_id = response.json()["batch_id"]
        batch = _wait_batch_terminal(client, batch_id)
        assert batch["count"] == 4
        assert batch["status"] == "partial_failed"
        batches_payload = client.get("/api/v1/docking/batches").json()
        assert len(batches_payload["batches"]) == 1
        assert len(batches_payload["batches"][0]["jobs"]) == 4
        statuses = sorted(job["status"] for job in batch["jobs"])
        assert statuses == ["failed", "succeeded", "succeeded", "succeeded"]
        for job in batch["jobs"]:
            assert job["claim_safe"] is False
            assert job["preparation"]["formal_charge"] in (-1, 0, 1)
            assert job["preparation"]["input_smiles"] in {"CC(=O)O", "CCN", "C[C@H](N)C(=O)O", "c1ccccc1"}

    batches_file = tmp_path / "batches.json"
    batches_file.write_text(json.dumps(batches_payload), encoding="utf-8")

    harness = tmp_path / "w3_batch_harness.js"
    harness.write_text(
        textwrap.dedent(
            r"""
            const fs = require("fs");
            const vm = require("vm");

            function makeElement(tag) {
              const listeners = {};
              const classes = new Set();
              const el = {
                tagName: String(tag || "div").toUpperCase(),
                id: "",
                value: "",
                checked: false,
                disabled: false,
                files: [],
                textContent: "",
                className: "",
                colSpan: 1,
                href: "",
                download: "",
                target: "",
                rel: "",
                title: "",
                tabIndex: 0,
                dataset: {},
                style: {},
                children: [],
                attributes: {},
                classList: {
                  add(...names) { names.forEach((n) => classes.add(n)); },
                  remove(...names) { names.forEach((n) => classes.delete(n)); },
                  toggle(name, force) {
                    if (force === true) classes.add(name);
                    else if (force === false) classes.delete(name);
                    else if (classes.has(name)) classes.delete(name);
                    else classes.add(name);
                  },
                  contains(name) { return classes.has(name); },
                },
                setAttribute(key, value) { this.attributes[key] = String(value); if (key === "id") this.id = String(value); },
                appendChild(child) { this.children.push(child); child.parentNode = this; return child; },
                replaceChildren() { this.children = []; },
                addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
                dispatchEvent(event) {
                  const list = listeners[event.type] || [];
                  for (const fn of list) fn(event);
                  return true;
                },
                click() {
                  if (this.download && this.href && blobStore.has(this.href)) {
                    const blob = blobStore.get(this.href);
                    downloads.push({ filename: this.download, text: blob.parts.join(""), type: blob.type });
                  }
                  const list = listeners.click || [];
                  for (const fn of list) fn({ target: this, preventDefault() {} });
                },
                remove() {},
                querySelectorAll() { return []; },
                closest() { return null; },
              };
              return el;
            }

            const blobStore = new Map();
            let blobSeq = 0;
            class FakeBlob {
              constructor(parts, options = {}) {
                this.parts = parts.map((p) => String(p));
                this.type = options.type || "";
              }
            }
            const downloads = [];

            const batchesPayload = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
            const jobs = batchesPayload.batches[0].jobs;
            const sdfByJob = {};
            for (const job of jobs) {
              sdfByJob[job.job_id] = `${job.preparation.input_smiles} top pose\n  w3\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\n    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\nM  END\n$$$$\n`;
            }

            const nodes = {};
            for (const id of [
              "dockingBatchTableBody", "dockingBatchStatus", "batchStatusFilter",
              "batchSortKey", "dockingJobStatus", "dockingJobId", "dockingSummary",
              "dockingPoseDetail", "dockingScorePlot", "dockingArtifactList",
              "dockingArtifacts", "dockingRankBody",
            ]) {
              nodes[id] = makeElement("div");
              nodes[id].id = id;
            }
            nodes.batchStatusFilter.value = "all";
            nodes.batchSortKey.value = "top1_score";

            const documentStub = {
              readyState: "loading",
              getElementById: (id) => nodes[id] || null,
              createElement: (tag) => makeElement(tag),
              createElementNS: (ns, tag) => makeElement(tag),
              addEventListener() {},
              body: { appendChild() {} },
            };

            const fetchCalls = [];
            const sandbox = {
              console,
              setTimeout,
              clearTimeout,
              Headers,
              Event: class {},
              Blob: FakeBlob,
              URL: {
                createObjectURL(blob) { const id = `blob:${++blobSeq}`; blobStore.set(id, blob); return id; },
                revokeObjectURL() {},
              },
              document: documentStub,
              fetch: async (url, options = {}) => {
                const textUrl = String(url);
                fetchCalls.push({ url: textUrl, method: options.method || "GET" });
                if (textUrl.endsWith("/api/v1/docking/batches")) {
                  return { ok: true, status: 200, json: async () => batchesPayload, text: async () => JSON.stringify(batchesPayload) };
                }
                const artifactMatch = textUrl.match(/\/api\/v1\/docking\/jobs\/([^/]+)\/artifacts\/([^/?]+)/);
                if (artifactMatch) {
                  const jobId = decodeURIComponent(artifactMatch[1]);
                  const name = decodeURIComponent(artifactMatch[2]).toLowerCase();
                  if (name === "top_poses.sdf" && sdfByJob[jobId]) {
                    return { ok: true, status: 200, text: async () => sdfByJob[jobId] };
                  }
                  if (name === "top_poses.pdb") {
                    return { ok: true, status: 200, text: async () => "MODEL        1\nATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\nENDMDL\n" };
                  }
                }
                return { ok: false, status: 404, statusText: "Not Found", json: async () => ({ detail: "not found" }), text: async () => "" };
              },
              window: {
                location: { protocol: "http:" },
                sessionStorage: {
                  _store: {},
                  getItem(k) { return this._store[k] ?? null; },
                  setItem(k, v) { this._store[k] = v; },
                  removeItem(k) { delete this._store[k]; },
                },
                toast: null,
              },
            };
            sandbox.window.window = sandbox.window;
            sandbox.window.document = documentStub;
            const loaderCalls = [];
            sandbox.window.loadStructureTextIntoViewer = async (text, format) => {
              loaderCalls.push({ text, format });
              return { ok: true };
            };
            sandbox.window.BetelgeuzeViewer = {
              clearDockingInteractions() {},
              clearCompareSplit() { return Promise.resolve(); },
              setDockingInteractions() { return { ok: true }; },
            };
            vm.createContext(sandbox);
            vm.runInContext(fs.readFileSync(process.argv[3], "utf8"), sandbox);
            const bridge = sandbox.window.CommercialBridge;

            function textOf(node) {
              return [String(node.textContent || "")]
                .concat((node.children || []).map(textOf))
                .join(" ")
                .replace(/\s+/g, " ")
                .trim();
            }
            function rowTexts() {
              return nodes.dockingBatchTableBody.children.map((tr) => {
                if (tr.children.length === 1 && tr.children[0].colSpan === 7) return ["EMPTY:" + textOf(tr.children[0])];
                return tr.children.map((td) => textOf(td));
              });
            }
            function findRow(jobId) {
              return nodes.dockingBatchTableBody.children.find((tr) => tr.dataset.jobId === jobId);
            }
            const wait = (ms = 25) => new Promise((resolve) => setTimeout(resolve, ms));

            (async () => {
              const loaded = await bridge.loadBatches();
              const defaultOrder = rowTexts();
              const stateAfterLoad = bridge.getBatchState();

              bridge.setBatchStatusFilter("failed");
              const filteredFailed = rowTexts();
              const filterStatusText = nodes.dockingBatchStatus.textContent;
              bridge.setBatchStatusFilter("succeeded");
              const filteredSucceeded = rowTexts();
              bridge.setBatchStatusFilter("all");

              bridge.setBatchSortKey("top1_score_desc");
              const scoreDescOrder = rowTexts().map((row) => row[4]);
              bridge.setBatchSortKey("ligand_name");
              const nameOrder = rowTexts().map((row) => row[0]);
              bridge.setBatchSortKey("top1_score");

              const succeededJob = jobs.find((job) => job.status === "succeeded" && job.preparation.input_smiles === "C[C@H](N)C(=O)O");
              const row = findRow(succeededJob.job_id);
              row.click();
              await wait(60);
              const loaderAfterClick = loaderCalls.slice();
              const lastJobAfterClick = bridge.getLastJob();
              const selectedRowClass = findRow(succeededJob.job_id).className;

              const csvResult = await bridge.downloadBatchCsv();
              const csvDownload = downloads[downloads.length - 1];
              const sdfResult = await bridge.downloadBatchSdf();
              const sdfDownload = downloads[downloads.length - 1];

              console.log(JSON.stringify({
                loadedCount: loaded.rows.length,
                defaultOrder,
                stateAfterLoad: {
                  batchCount: stateAfterLoad.batches.length,
                  rowCount: stateAfterLoad.rows.length,
                  statusFilter: stateAfterLoad.statusFilter,
                  sortKey: stateAfterLoad.sortKey,
                },
                filteredFailed,
                filterStatusText,
                filteredSucceeded,
                scoreDescOrder,
                nameOrder,
                loaderAfterClick,
                lastJobIdAfterClick: lastJobAfterClick && lastJobAfterClick.job_id,
                succeededJobId: succeededJob.job_id,
                selectedRowClass,
                csvResult,
                csvDownload,
                sdfResult: {
                  ok: sdfResult.ok,
                  includedJobIds: sdfResult.includedJobIds,
                  skippedJobIds: sdfResult.skippedJobIds,
                  recordCount: sdfResult.recordCount,
                },
                sdfDownload,
                fetchUrls: fetchCalls.map((call) => call.url),
              }));
            })().catch((error) => {
              console.error(error && error.stack ? error.stack : error);
              process.exit(1);
            });
            """
        ),
        encoding="utf-8",
    )
    completed = subprocess.run(
        [node, str(harness), str(batches_file), str(VIEWER / "commercial_bridge.js")],
        capture_output=True,
        text=True,
        check=False,
        timeout=40,
    )
    assert completed.returncode == 0, f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    result = json.loads(completed.stdout.strip().splitlines()[-1])

    assert result["loadedCount"] == 4
    assert result["stateAfterLoad"] == {
        "batchCount": 1,
        "rowCount": 4,
        "statusFilter": "all",
        "sortKey": "top1_score",
    }
    # Default Top-1 score ascending (best first); failed job with no summary score is last.
    default_rows = result["defaultOrder"]
    assert len(default_rows) == 4
    assert default_rows[0][4] == "-9.200"
    assert default_rows[1][4] == "-7.500"
    assert default_rows[2][4] == "-6.100"
    # Wave 10B viewer inserts five R4-PoseVS columns between Top-1 score and status.
    assert default_rows[3][10] == "failed"
    # Column values: ligand name, SMILES, charge, stereoisomers, Top-1 score,
    # R4 pose/pKd/vs_rank/confidence/warning, status, job.
    assert default_rows[0][1] == "C[C@H](N)C(=O)O"
    assert default_rows[0][2] == "0"
    assert default_rows[0][3] == "4"
    assert default_rows[0][10] == "succeeded"
    assert default_rows[1][2] == "-1"
    assert default_rows[1][3] == "1"
    assert default_rows[2][2] == "1"
    assert default_rows[2][3] == "1"
    assert "배치 1개" in result["filterStatusText"]
    # Status filter.
    assert len(result["filteredFailed"]) == 1
    assert result["filteredFailed"][0][10] == "failed"
    assert result["filteredFailed"][0][0] == "prepared_ligand.sdf" or result["filteredFailed"][0][1] == "CCN"
    assert len(result["filteredSucceeded"]) == 3
    # Sort descending and by name.
    assert result["scoreDescOrder"] == ["-6.100", "-7.500", "-9.200", "-"]
    assert result["nameOrder"] == sorted(result["nameOrder"])
    # Row click switched the 3D viewer to the selected pose immediately.
    assert len(result["loaderAfterClick"]) == 1
    assert result["loaderAfterClick"][0]["format"] == "pdb"
    assert "MODEL        1" in result["loaderAfterClick"][0]["text"]
    assert result["lastJobIdAfterClick"] == result["succeededJobId"]
    assert "selected" in result["selectedRowClass"].split()
    # Bulk CSV download.
    csv_result = result["csvResult"]
    assert csv_result["ok"] is True and csv_result["rowCount"] == 4
    csv_download = result["csvDownload"]
    assert csv_download["filename"] == "betelgeuze_batch_results.csv"
    assert csv_download["type"].startswith("text/csv")
    lines = csv_download["text"].strip().splitlines()
    assert lines[0] == "ligand_name,smiles,charge,stereoisomers,top1_score,status,batch_id,job_id"
    assert len(lines) == 5
    assert any("C[C@H](N)C(=O)O" in line and ",-9.2," in line for line in lines[1:])
    # Unified SDF download includes succeeded top_poses.sdf blocks only, separated by $$$$.
    sdf_result = result["sdfResult"]
    assert sdf_result["ok"] is True
    assert sdf_result["recordCount"] == 3
    assert len(sdf_result["includedJobIds"]) == 3
    assert len(sdf_result["skippedJobIds"]) == 1
    sdf_download = result["sdfDownload"]
    assert sdf_download["filename"] == "betelgeuze_batch_unified.sdf"
    assert "chemical/x-mdl-sdfile" in sdf_download["type"]
    assert sdf_download["text"].count("$$$$") == 3
    assert sdf_download["text"].endswith("$$$$\n")


def test_batch_table_static_contracts():
    index = (VIEWER / "index.html").read_text(encoding="utf-8")
    bridge = (VIEWER / "commercial_bridge.js").read_text(encoding="utf-8")
    style = (VIEWER / "style.css").read_text(encoding="utf-8")
    assert 'id="dockingBatchTable"' in index
    assert 'id="dockingBatchTableBody"' in index
    assert 'id="batchStatusFilter"' in index
    assert 'id="batchSortKey"' in index
    assert 'id="btnBatchDownloadCsv"' in index
    assert 'id="btnBatchDownloadSdf"' in index
    for header in ("Ligand", "SMILES", "Charge", "Stereoisomers", "Top-1 score", "Status"):
        assert f"<th scope=\"col\">{header}</th>" in index, header
    for token in (
        "/api/v1/docking/batches",
        "loadBatches",
        "renderBatchTable",
        "selectBatchJob",
        "downloadBatchCsv",
        "downloadBatchSdf",
        "buildUnifiedBatchSdf",
        "stereoisomerCountForJob",
        "top1ScoreForJob",
        "loadStructureTextIntoViewer",
        "betelgeuze_batch_results.csv",
        "betelgeuze_batch_unified.sdf",
    ):
        assert token in bridge, token
    assert "innerHTML" not in bridge
    assert "localStorage" not in bridge.lower()
    for token in (
        ".batch-results-table",
        ".batch-row-status",
        ".batch-table-wrap",
        ".batch-toolbar",
        ".batch-download-tools",
    ):
        assert token in style, token
