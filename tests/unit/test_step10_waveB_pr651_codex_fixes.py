"""Regression tests for all 6 Codex PR #651 review findings."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import threading
import time
from typing import Any

import numpy as np
import pytest

from api import commercial_app
from betelgeuze_app import docking_pipeline
from betelgeuze_engine_v2.docking import scorer_v2 as py_scorer_v2

ROOT = Path(__file__).resolve().parents[2]


def test_viewer_commercial_bridge_loads_without_reference_error() -> None:
    """P1: Loading commercial_bridge.js with r4AffinityDisplay & flex nodes must not throw."""
    script = """
    const fs = require('fs');
    const vm = require('vm');
    const code = fs.readFileSync(process.argv[1], 'utf8');
    function makeEl(id) {
      return {
        id,
        dataset: {},
        textContent: '',
        checked: false,
        style: {},
        children: [],
        classList: { add(){}, remove(){}, toggle(){}, contains(){ return false; } },
        setAttribute(){},
        getAttribute(){ return null; },
        addEventListener(ev, fn){ this._listeners = this._listeners || {}; this._listeners[ev] = fn; },
        appendChild(c){ this.children.push(c); return c; },
        replaceChildren(...args){ this.children = args; },
        querySelector(){ return null; },
        querySelectorAll(){ return []; },
      };
    }
    const els = {
      r4AffinityDisplay: makeEl('r4AffinityDisplay'),
      flexBeforeAfterPanel: makeEl('flexBeforeAfterPanel'),
      flexBeforeAfterToggle: makeEl('flexBeforeAfterToggle'),
    };
    const sandbox = {
      window: { location: { origin: 'http://127.0.0.1:8000', pathname: '/', search: '' }, addEventListener(){} },
      document: {
        readyState: 'loading',
        getElementById(id){ return els[id] || null; },
        createElement(tag){ return makeEl(tag); },
        querySelector(){ return null; },
        querySelectorAll(){ return []; },
        addEventListener(){},
      },
      console,
      URL,
      URLSearchParams,
      setTimeout,
      clearTimeout,
      fetch: async () => ({ ok: true, json: async () => ({}) }),
    };
    sandbox.globalThis = sandbox;
    vm.runInNewContext(code, sandbox);
    if (!sandbox.window.CommercialBridge) {
      throw new Error('window.CommercialBridge was not registered');
    }
    console.log('OK');
    """
    proc = subprocess.run(
        ["node", "-e", script, str(ROOT / "viewer" / "commercial_bridge.js")],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert "OK" in proc.stdout


def test_metal_v2_wall_derivative_matches_finite_difference_python_and_rust() -> None:
    """P2: Inner wall derivative must not divide by span twice (Python + Rust)."""
    r = 1.50
    h = 1e-6
    _, _, w0, dw = py_scorer_v2.metal_v2_window_and_wall(r)
    _, _, wp, _ = py_scorer_v2.metal_v2_window_and_wall(r + h)
    _, _, wm, _ = py_scorer_v2.metal_v2_window_and_wall(r - h)
    fd = (wp - wm) / (2.0 * h)
    assert w0 > 0.0
    assert abs(dw - fd) < 1e-7, f"analytic={dw} fd={fd}"

    native = pytest.importorskip("betelgeuze_engine_v2_native")
    from tests.unit.test_step10_waveB_w3_metal_v2 import _ctx

    lig_coords = np.array([[r, 0.0, 0.0]], dtype=np.float64)
    metal_coords = np.array([[0.0, 0.0, 0.0]], dtype=np.float64)
    ctx = _ctx(lig_coords, metal_coords, metal_coord=True, donor_flags=[True])
    assert native is not None
    e0, g0 = ctx.score_and_grad(lig_coords, False)
    lig_p = np.array([[r + h, 0.0, 0.0]], dtype=np.float64)
    lig_m = np.array([[r - h, 0.0, 0.0]], dtype=np.float64)
    ep, _ = ctx.score_and_grad(lig_p, False)
    em, _ = ctx.score_and_grad(lig_m, False)
    fd_rust = (float(ep) - float(em)) / (2.0 * h)
    analytic_rust = float(g0[0, 0])
    assert abs(analytic_rust - fd_rust) < 1e-6, (
        f"Rust analytic={analytic_rust} vs fd={fd_rust} (total={e0})"
    )


def test_r4_scores_accepted_post_relax_coordinates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P2: _apply_r4_to_selected_poses must score updated post-relax coordinates."""
    pre_coords = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], dtype=np.float64)
    post_coords = np.array([[2.5, 0.0, 0.0], [3.5, 0.0, 0.0]], dtype=np.float64)
    seen: list[np.ndarray] = []

    monkeypatch.setattr(
        docking_pipeline,
        "_load_r4_rescorer_runtime",
        lambda: (object(), object(), Path("/fake/r4.json")),
    )

    def _fake_call(module: Any, model: Any, r2_ctx: Any, coords: Any, terms: Any, *, base_score: float) -> dict[str, Any]:
        seen.append(np.asarray(coords, dtype=np.float64).copy())
        return {
            "pose_score": base_score,
            "predicted_pKd": 6.5,
            "vs_rank_score": -6.5,
            "confidence_tier": "high",
            "applicability_warning": None,
        }

    monkeypatch.setattr(docking_pipeline, "_call_r4_score_pose", _fake_call)
    evaluated_top = [
        {
            "proposal_index": 0,
            "candidate_id": "pose_001",
            "score": -7.2,
            "score_terms": {},
            "coordinates": post_coords.tolist(),
        }
    ]
    docking_pipeline._apply_r4_to_selected_poses(
        evaluated_top,
        full_pose_coords=[pre_coords],
        r2_ctx=object(),
    )
    assert len(seen) == 1
    assert np.allclose(seen[0], post_coords)


def test_cpu_vs_streaming_preserves_cancellation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P2: Cancelled child jobs must stay cancelled and not be overwritten by CPU streaming."""
    from fastapi.testclient import TestClient

    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    first_started = threading.Event()
    allow_first_finish = threading.Event()
    executed: list[str] = []

    def _slow_executor(
        receptor_path: Path,
        ligand_path: Path,
        out_dir: Path,
        pocket: Any = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        job_id = Path(out_dir).name
        executed.append(job_id)
        if len(executed) == 1:
            first_started.set()
            allow_first_finish.wait(timeout=5.0)
        summary = {
            "status": "ok",
            "claim_safe": False,
            "ranking": [{"rank": 1, "candidate_id": "c1", "score": -6.0, "score_terms": {}}],
        }
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    app = commercial_app.create_app(
        work_dir=tmp_path / "work",
        executor=_slow_executor,
    )
    pdb = "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n"
    sdf = (
        "lig\n  RDKit\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\n"
        "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "M  END\n$$$$\n"
    )
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {"filename": "rec.pdb", "content": pdb},
                "ligands": [
                    {"filename": "l1.sdf", "content": sdf},
                    {"filename": "l2.sdf", "content": sdf},
                ],
                "pocket": {"center": [0.0, 0.0, 0.0], "size": [15.0, 15.0, 15.0]},
                "vs_streaming": True,
                "vs_batch_size": 1,
            },
        )
        assert resp.status_code == 202, resp.text
        body = resp.json()
        job_ids = body["job_ids"]
        assert first_started.wait(timeout=5.0)
        # Cancel both the running first job and the not-yet-started second job.
        c1 = client.post(f"/api/v1/docking/jobs/{job_ids[0]}/cancel")
        c2 = client.post(f"/api/v1/docking/jobs/{job_ids[1]}/cancel")
        assert c1.status_code == 200 and c2.status_code == 200
        allow_first_finish.set()
        deadline = time.time() + 5.0
        while time.time() < deadline:
            batches = client.get("/api/v1/docking/batches").json()["batches"]
            b = next((x for x in batches if x["batch_id"] == body["batch_id"]), {})
            if b.get("jobs") and all(j["progress"]["terminal"] for j in b["jobs"]):
                break
            time.sleep(0.05)
        j1 = client.get(f"/api/v1/docking/jobs/{job_ids[0]}").json()
        j2 = client.get(f"/api/v1/docking/jobs/{job_ids[1]}").json()
        assert j1["status"] == "cancelled"
        assert j2["status"] == "cancelled"
        assert job_ids[1] not in executed


def test_cpu_vs_streaming_resumes_batch_task_after_restart(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P2: Server restart must resume incomplete CPU VS streaming batches from checkpoint."""
    from fastapi.testclient import TestClient

    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    work_dir = tmp_path / "work"
    executed_after_restart: list[str] = []

    def _fast_executor(
        receptor_path: Path,
        ligand_path: Path,
        out_dir: Path,
        pocket: Any = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        executed_after_restart.append(Path(out_dir).name)
        summary = {
            "status": "ok",
            "claim_safe": False,
            "ranking": [{"rank": 1, "candidate_id": "c1", "score": -7.5, "score_terms": {}}],
        }
        (Path(out_dir) / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    # First runtime creates the batch, writes chunk 0 checkpoint, and shuts down
    # before chunk 1 runs (simulating crash mid-stream).
    chunk0_done = threading.Event()
    block_chunk1 = threading.Event()
    calls_before = []

    def _interrupting_executor(
        receptor_path: Path,
        ligand_path: Path,
        out_dir: Path,
        pocket: Any = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        calls_before.append(Path(out_dir).name)
        if len(calls_before) == 2:
            chunk0_done.set()
            block_chunk1.wait(timeout=5.0)
            raise RuntimeError("simulated crash before chunk 1")
        summary = {
            "status": "ok",
            "claim_safe": False,
            "ranking": [{"rank": 1, "candidate_id": "c1", "score": -6.5, "score_terms": {}}],
        }
        (Path(out_dir) / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    pdb = "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n"
    sdf = (
        "lig\n  RDKit\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\n"
        "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "M  END\n$$$$\n"
    )
    app1 = commercial_app.create_app(
        work_dir=work_dir,
        executor=_interrupting_executor,
    )
    with TestClient(app1) as client1:
        resp = client1.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {"filename": "rec.pdb", "content": pdb},
                "ligands": [
                    {"filename": "l1.sdf", "content": sdf},
                    {"filename": "l2.sdf", "content": sdf},
                ],
                "pocket": {"center": [0.0, 0.0, 0.0], "size": [15.0, 15.0, 15.0]},
                "vs_streaming": True,
                "vs_batch_size": 1,
            },
        )
        assert resp.status_code == 202, resp.text
        batch_id = resp.json()["batch_id"]
        job_ids = resp.json()["job_ids"]
        assert chunk0_done.wait(timeout=5.0)
        # Graceful shutdown mid-stream leaves chunk 0 checkpointed and chunk 1 pending.
        runtime1 = commercial_app._get_runtime(app1)
        runtime1.stop_event.set()
        block_chunk1.set()

    # Restart with a fresh app on the same work_dir — must resume streaming batch directly.
    app2 = commercial_app.create_app(
        work_dir=work_dir,
        executor=_fast_executor,
    )
    with TestClient(app2) as client2:
        deadline = time.time() + 10.0
        batch_body: dict[str, Any] = {}
        while time.time() < deadline:
            batches = client2.get("/api/v1/docking/batches").json()["batches"]
            batch_body = next((x for x in batches if x["batch_id"] == batch_id), {})
            if (
                batch_body.get("status") == "succeeded"
                and batch_body.get("vs_streaming", {}).get("completed") is True
            ):
                break
            time.sleep(0.1)
        assert batch_body.get("status") == "succeeded", batch_body
        assert batch_body.get("vs_streaming", {}).get("batches_resumed") == 1
        assert job_ids[0] not in executed_after_restart
        assert job_ids[1] in executed_after_restart
        hits = client2.get(
            f"/api/v1/docking/batches/{batch_id}/artifacts/vs_hits.csv"
        )
        assert hits.status_code == 200


def test_stereoisomer_r4_summary_uses_unified_ranking_winner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P2: Unified stereoisomer summary must derive R4 fields from unified_ranking[0], not isomer 0."""
    rec_pdb = tmp_path / "rec.pdb"
    rec_pdb.write_text(
        "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nEND\n",
        encoding="utf-8",
    )
    iso0_sdf = tmp_path / "iso0.sdf"
    iso1_sdf = tmp_path / "iso1.sdf"
    sdf_body = (
        "lig\n  RDKit\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\n"
        "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "M  END\n$$$$\n"
    )
    iso0_sdf.write_text(sdf_body, encoding="utf-8")
    iso1_sdf.write_text(sdf_body, encoding="utf-8")

    # Fake per-isomer runner where isomer 1 clearly outscores isomer 0.
    def _fake_single_run(*args: Any, **kwargs: Any) -> dict[str, Any]:
        lig_p = Path(kwargs.get("ligand_path") or args[1])
        out_dir = Path(kwargs.get("out_dir") or args[2])
        out_dir.mkdir(parents=True, exist_ok=True)
        is_iso1 = lig_p.name == "iso1.sdf"
        score = -9.5 if is_iso1 else -5.0
        pkd = 8.4 if is_iso1 else 4.2
        tier = "high" if is_iso1 else "low"
        warn = None if is_iso1 else "out_of_domain:test"
        cand = "iso1_pose" if is_iso1 else "iso0_pose"
        pose = {
            "rank": 1,
            "candidate_id": cand,
            "score": score,
            "score_terms": {},
            "rotor_count": 0,
            "refined": False,
            "coordinates": [[0.0, 0.0, 0.0]],
            "validity": {"valid": True},
            "pose_score": score,
            "predicted_pKd": pkd,
            "vs_rank_score": -pkd,
            "confidence_tier": tier,
            "applicability_warning": warn,
        }
        (out_dir / "top_poses.json").write_text(
            json.dumps({"poses": [pose]}), encoding="utf-8"
        )
        return {
            "status": "ok",
            "pocket": {"center": [0.0, 0.0, 0.0], "size": [15.0, 15.0, 15.0]},
            "backend": {},
            "scoring": {},
            "ranking": [{k: v for k, v in pose.items() if k != "coordinates"}],
            "rescorer_model": "r4",
            "rescorer_r4": {
                "enabled": True,
                "model": "r4",
                "module": docking_pipeline.R4_RESCORER_MODULE,
                "weights_path": "/fake/r4.json",
                "selected_pose_count": 1,
                "pose_score": score,
                "predicted_pKd": pkd,
                "vs_rank_score": -pkd,
                "confidence_tier": tier,
                "applicability_warning": warn,
                "top_pose": {
                    "pose_score": score,
                    "predicted_pKd": pkd,
                    "vs_rank_score": -pkd,
                    "confidence_tier": tier,
                    "applicability_warning": warn,
                },
                "poses": [
                    {
                        "rank": 1,
                        "candidate_id": cand,
                        "pose_score": score,
                        "predicted_pKd": pkd,
                        "vs_rank_score": -pkd,
                        "confidence_tier": tier,
                        "applicability_warning": warn,
                    }
                ],
                "claim_safe": False,
            },
            "pose_score": score,
            "predicted_pKd": pkd,
            "vs_rank_score": -pkd,
            "confidence_tier": tier,
            "applicability_warning": warn,
            "top_poses_json_path": str(out_dir / "top_poses.json"),
        }

    real_run = docking_pipeline.run_docking_pipeline

    def _dispatch(*args: Any, **kwargs: Any) -> dict[str, Any]:
        if kwargs.get("enumerate_stereoisomers") is True:
            return real_run(*args, **kwargs)
        return _fake_single_run(*args, **kwargs)

    monkeypatch.setattr(docking_pipeline, "run_docking_pipeline", _dispatch)
    res = docking_pipeline.run_docking_pipeline(
        rec_pdb,
        None,
        tmp_path / "out",
        pocket={"center": [0.0, 0.0, 0.0], "size": [15.0, 15.0, 15.0]},
        top_k=2,
        refine=False,
        max_conformers=1,
        enumerate_stereoisomers=True,
        scorer_version="v2",
        rescorer_model="r4",
        prepared_isomers=[
            {"isomer_index": 0, "isomer_smiles": "C", "sdf_path": str(iso0_sdf)},
            {"isomer_index": 1, "isomer_smiles": "CC", "sdf_path": str(iso1_sdf)},
        ],
    )
    assert res["ranking"][0]["candidate_id"] == "iso01_iso1_pose"
    assert res["predicted_pKd"] == pytest.approx(8.4)
    assert res["pose_score"] == pytest.approx(-9.5)
    assert res["confidence_tier"] == "high"
    assert res["applicability_warning"] is None
    assert res["rescorer_r4"]["predicted_pKd"] == pytest.approx(8.4)
    assert [p["candidate_id"] for p in res["rescorer_r4"]["poses"]] == [
        "iso01_iso1_pose",
        "iso00_iso0_pose",
    ]
