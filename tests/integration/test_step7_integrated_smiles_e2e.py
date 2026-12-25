"""Step 7 integrated SMILES + pH 7.4 -> real docking E2E gates (CLI and API).

These tests exercise the real W1 ``smiles_prep`` module together with the
real flagship ``v2+ils+r35`` pipeline (no mocked prep and no fake executor)
and verify that ``prepared_ligand.sdf`` and ``top_poses.sdf`` are produced and
served under ``claim_safe=False`` and zero-torch runtime boundaries.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time

from fastapi.testclient import TestClient

from api.commercial_app import create_app

ROOT = Path(__file__).resolve().parents[2]
RECEPTOR_PDB = ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb"
ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"


def _assert_strict_v2000_sdf(text: str) -> None:
    assert "V2000" in text and "M  END" in text and "$$$$" in text
    # Strict Engine v2 parser rejects SD data fields after M  END; the
    # prepared ligand input must be a pure V2000 record.
    assert "\n>  <" not in text
    after_end = text.split("M  END", 1)[1].strip()
    assert after_end in {"$$$$", "$$$$\n$$$$", "$$$$"}


def test_cli_smiles_ph74_real_docking_zero_torch_e2e(tmp_path: Path) -> None:
    out_dir = tmp_path / "cli_out"
    script = r"""
import io, json, sys
sys.modules["torch"] = None
from betelgeuze_app.cli import _run_dock
buf = io.StringIO()
old = sys.stdout
sys.stdout = buf
rc = _run_dock(sys.argv[1:])
sys.stdout = old
print(json.dumps({
    "rc": rc,
    "payload": json.loads(buf.getvalue()),
    "torch_entry": repr(sys.modules.get("torch")),
}))
"""
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            "--receptor",
            str(RECEPTOR_PDB),
            "--smiles",
            ASPIRIN,
            "--ph",
            "7.4",
            "--protonation-policy",
            "ph74_heuristic",
            "--out-dir",
            str(out_dir),
            "--top-k",
            "1",
            "--no-refine",
            "--conformers",
            "1",
            "--ils-exhaustiveness",
            "2",
            "--ils-n-polish",
            "4",
            "--ils-thread-count",
            "1",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-3000:]
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result["rc"] == 0
    assert result["torch_entry"] == "None"
    payload = result["payload"]
    assert payload["status"] == "ok"
    assert payload["claim_safe"] is False
    prep = payload["preparation"]
    assert prep["protonation_policy"] == "ph74_heuristic"
    assert prep["protonation_applied"] is True
    assert prep["formal_charge"] == -1
    assert any(
        rule.get("rule_id") == "carboxylic_acid_deprotonation"
        for rule in prep["protonation_rules_applied"]
    )
    prepared = out_dir / "prepared_ligand.sdf"
    top_poses = out_dir / "top_poses.sdf"
    assert prepared.is_file() and top_poses.is_file()
    _assert_strict_v2000_sdf(prepared.read_text(encoding="utf-8"))
    top_text = top_poses.read_text(encoding="utf-8")
    assert "V2000" in top_text and "M  END" in top_text and "$$$$" in top_text


def test_api_smiles_ph74_real_job_artifacts_and_download(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.delenv("PRODUCT_API_TOKEN", raising=False)
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    monkeypatch.setenv("PRODUCT_API_METRICS_ENABLED", "1")
    payload = {
        "receptor": {
            "filename": "receptor.pdb",
            "content": RECEPTOR_PDB.read_text(encoding="utf-8"),
        },
        "ligand_smiles": ASPIRIN,
        "prepare_ph": 7.4,
        "protonation_policy": "ph74_heuristic",
        "top_k": 1,
        "refine": False,
        "max_conformers": 1,
    }
    app = create_app(work_dir=tmp_path)
    with TestClient(app) as client:
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["release_label"] == "v0.10.0-beta"
        assert health.json()["claim_safe"] is False
        submitted = client.post("/api/v1/docking/jobs", json=payload)
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()["job_id"]
        deadline = time.monotonic() + 120.0
        job = submitted.json()
        while time.monotonic() < deadline:
            job = client.get(f"/api/v1/docking/jobs/{job_id}").json()
            if job.get("progress", {}).get("terminal"):
                break
            time.sleep(0.02)
        assert job["status"] == "succeeded", job.get("error")
        assert job["claim_safe"] is False
        assert job["release_label"] == "v0.10.0-beta"
        prep = job["preparation"]
        assert prep["status"] == "ok"
        assert prep["protonation_policy"] == "ph74_heuristic"
        assert prep["formal_charge"] == -1
        assert any(
            rule.get("rule_id") == "carboxylic_acid_deprotonation"
            for rule in prep["protonation_rules_applied"]
        )
        assert prep["artifact_ready"] is True
        artifacts = set(job["artifacts"])
        assert {"prepared_ligand.sdf", "preparation.json", "top_poses.sdf"} <= artifacts
        for name, content_type in (
            ("prepared_ligand.sdf", "chemical/x-mdl-sdfile"),
            ("preparation.json", "application/json"),
            ("top_poses.sdf", "chemical/x-mdl-sdfile"),
        ):
            response = client.get(
                f"/api/v1/docking/jobs/{job_id}/artifacts/{name}"
            )
            assert response.status_code == 200, (name, response.text[:500])
            assert content_type in response.headers.get("content-type", "")
            assert response.content
        prepared = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/prepared_ligand.sdf"
        ).text
        _assert_strict_v2000_sdf(prepared)
        metadata = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/preparation.json"
        ).json()
        assert metadata["status"] == "ok"
        assert metadata["claim_safe"] is False
        top_poses = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.sdf"
        ).text
        assert "V2000" in top_poses and "M  END" in top_poses and "$$$$" in top_poses
