"""Step 5 v0.11.0-beta tests: Zero-PyTorch runtime, engine profiles, CLI/API, and parity."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import types

import pytest

ROOT = Path(__file__).resolve().parents[2]
RECEPTOR = ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb"
LIGAND = ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "ethanol_explicit.sdf"
PROBE_ENV = {
    **os.environ,
    "OMP_NUM_THREADS": "4",
    "OPENBLAS_NUM_THREADS": "4",
    "MKL_NUM_THREADS": "4",
    "RAYON_NUM_THREADS": "4",
    "PYTHONDONTWRITEBYTECODE": "1",
}


def _run_probe(code: str, *args: str, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", "-c", textwrap.dedent(code), *args],
        cwd=str(ROOT),
        env=PROBE_ENV,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def test_zero_torch_import_and_doctor() -> None:
    dock_cli = [sys.executable, "-m", "betelgeuze_product.docking_cli", "doctor", "--json"]
    proc = subprocess.run(
        dock_cli, cwd=str(ROOT), env=PROBE_ENV, capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["healthy"] is True
    assert payload.get("release_label") == "v0.11.0-beta"
    assert payload.get("claim_safe") is False

    probe = _run_probe(
        """
        import contextlib, io, json, sys
        import betelgeuze_app.cli as cli
        assert "torch" not in sys.modules, "torch imported on cli import"
        from betelgeuze_product import docking_cli
        assert "torch" not in sys.modules, "torch imported on docking_cli import"
        help_buf = io.StringIO()
        with contextlib.redirect_stdout(help_buf):
            help_rc = docking_cli.main(["--help"])
        assert help_rc == 0, help_rc
        assert "usage: betelgeuze-dock" in help_buf.getvalue()
        assert "v0.11.0-beta" in help_buf.getvalue()
        assert "torch" not in sys.modules, "torch imported by betelgeuze-dock --help"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.main(["doctor", "--json"])
        assert rc == 0, rc
        assert "torch" not in sys.modules, "torch imported by doctor"
        payload = json.loads(buf.getvalue())
        assert payload["healthy"] is True
        assert payload.get("release_label") == "v0.11.0-beta"
        assert payload.get("product_status") == "public_beta"
        assert payload.get("claim_safe") is False
        print(json.dumps({"torch_in_sys_modules": "torch" in sys.modules, "healthy": True}))
        """
    )
    assert probe.returncode == 0, probe.stderr
    assert json.loads(probe.stdout.strip().splitlines()[-1])["torch_in_sys_modules"] is False


def test_zero_torch_full_docking_e2e(tmp_path: Path) -> None:
    out_dir = tmp_path / "zero_torch_e2e"
    probe = _run_probe(
        """
        import json, sys, time
        from pathlib import Path
        import betelgeuze_app.docking_pipeline as pipeline
        assert "torch" not in sys.modules, "torch imported on pipeline import"
        out = Path(sys.argv[1])
        t0 = time.perf_counter()
        res = pipeline.run_docking_pipeline(
            sys.argv[2], sys.argv[3], out,
            top_k=2, refine=True,
            scorer_version="v2",
            search_engine="ils",
            ils_exhaustiveness=4, ils_mc_steps=0, ils_n_polish=8,
            ils_thread_count=4, ils_grid_spacing=0.40,
            rescorer_r2_enabled=True, rescorer_r2_model="default",
            rescorer_r3_model="r35",
        )
        assert "torch" not in sys.modules, "torch imported during docking"
        assert res["status"] == "ok", res.get("error")
        assert res["claim_safe"] is False
        assert res["rescorer_r3"]["enabled"] is True
        assert res["rescorer_r3"]["model_applied"] is True
        assert res["ranking"], "no ranked poses"
        validity = res["ranking"][0]["validity"]
        assert validity["schema_id"].startswith("betelgeuze.docking.p0_pose_validity/")
        assert isinstance(validity["valid"], bool)
        assert validity.get("complete") is True
        assert validity.get("claim_safe") is False
        print(json.dumps({
            "status": res["status"], "claim_safe": res["claim_safe"],
            "n_ranking": len(res["ranking"]),
            "valid": bool(validity["valid"]),
            "torch_in_sys_modules": "torch" in sys.modules,
            "wall": time.perf_counter() - t0,
        }))
        """,
        str(out_dir),
        str(RECEPTOR),
        str(LIGAND),
    )
    assert probe.returncode == 0, probe.stderr
    info = json.loads(probe.stdout.strip().splitlines()[-1])
    assert info["status"] == "ok"
    assert info["claim_safe"] is False
    assert info["n_ranking"] >= 1
    assert info["torch_in_sys_modules"] is False
    assert (out_dir / "summary.json").is_file()


def test_engine_profile_resolution_and_cli_default(monkeypatch, capsys) -> None:
    from betelgeuze_app import cli as app_cli
    from betelgeuze_app import engine_profiles as ep

    assert ep.CLAIM_SAFE is False
    assert ep.RELEASE_LABEL == "v0.11.0-beta"
    flagship = ep.resolve_engine_profile(None)
    assert flagship["profile_id"] == "v2+ils+r35"
    assert flagship["claim_safe"] is False
    assert flagship["pipeline_kwargs"] == ep.FLAGSHIP_PIPELINE_KWARGS
    for alias in ("beta-v0.5", "v2+ils+r35", "beta-r35"):
        assert ep.resolve_engine_profile(alias)["profile_id"] == "v2+ils+r35"
    legacy = ep.resolve_engine_profile("legacy-v1")
    assert legacy["profile_id"] == "v1+halton"
    assert legacy["pipeline_kwargs"] == {}
    assert legacy["claim_safe"] is False
    with pytest.raises(ValueError):
        ep.resolve_engine_profile("not-a-profile")

    seen: list[dict] = []
    module = types.ModuleType("betelgeuze_app.docking_pipeline")

    def fake_pipeline(receptor_path, ligand_path, out_dir, pocket=None, top_k=5,
                      refine=True, max_conformers=8, **kwargs):
        seen.append({"kwargs": dict(kwargs), "top_k": top_k, "refine": refine,
                     "max_conformers": max_conformers})
        return {"status": "ok"}

    module.run_docking_pipeline = fake_pipeline
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", module)
    base = ["dock", "--receptor", "r.pdb", "--ligand", "l.sdf", "--out-dir", "out"]
    assert app_cli.main(base) == 0
    capsys.readouterr()
    default_kwargs = seen[-1]["kwargs"]
    for key, value in ep.FLAGSHIP_PIPELINE_KWARGS.items():
        assert default_kwargs[key] == value
    assert app_cli.main([*base, "--preset", "beta-v0.5"]) == 0
    capsys.readouterr()
    assert seen[-1]["kwargs"]["scorer_version"] == "v2"
    assert app_cli.main([*base, "--preset", "legacy-v1"]) == 0
    capsys.readouterr()
    assert "scorer_version" not in seen[-1]["kwargs"]
    assert "search_engine" not in seen[-1]["kwargs"]
    assert app_cli.main([*base, "--preset", "v2+ils+r35", "--rescorer", "off"]) == 0
    capsys.readouterr()
    assert seen[-1]["kwargs"]["rescorer_r2_enabled"] is False
    assert seen[-1]["kwargs"]["rescorer_r3_model"] is None


def test_cli_and_api_beta_metadata(monkeypatch, capsys, tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from api import commercial_app
    from betelgeuze_app import cli as app_cli

    assert app_cli.main(["doctor", "--json"]) == 0
    doctor = json.loads(capsys.readouterr().out)
    assert doctor["healthy"] is True
    assert doctor["release_label"] == "v0.11.0-beta"
    assert doctor["product_status"] == "public_beta"
    assert doctor["claim_safe"] is False
    assert doctor["engine_profile"] == "v2+ils+r35"

    seen: list[dict] = []
    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        seen.append(dict(kwargs))
        summary = {"status": "succeeded", "claim_safe": False, "ranking": []}
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    receptor = "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\nEND\n"
    ligand = "ligand\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n"
    with TestClient(commercial_app.create_app(work_dir=tmp_path / "api", executor=executor)) as client:
        health = client.get("/api/v1/health").json()
        assert health["status"] == "ok"
        assert health["release_label"] == "v0.11.0-beta"
        assert health["product_status"] == "public_beta"
        assert health["claim_safe"] is False
        assert health["engine_profile"] == "v2+ils+r35"
        assert health["scorer_version"] == "v2"
        assert health["search_engine"] == "ils"
        assert health["rescorer"] == "r35"
        assert health["viewer_ready"] is True
        body = {
            "receptor": {"filename": "r.pdb", "content": receptor},
            "ligand": {"filename": "l.sdf", "content": ligand},
            "engine_profile": "legacy-v1",
        }
        submitted = client.post("/api/v1/docking/jobs", json=body)
        assert submitted.status_code == 202, submitted.text
        payload = submitted.json()
        assert payload["claim_safe"] is False
        assert payload["release_label"] == "v0.11.0-beta"
        assert payload["options"]["engine_profile"] == "legacy-v1"
        assert payload["engine_profile"] == "v1+halton"
        assert payload["rescorer"] == "off"
        bad = client.post("/api/v1/docking/jobs", json={
            "receptor": body["receptor"], "ligand": body["ligand"],
            "engine_profile": "unknown-profile",
        })
        assert bad.status_code == 422

    # Default executor forwards the flagship profile only to callables that accept it.
    calls: list[dict] = []
    module = types.ModuleType("betelgeuze_app.docking_pipeline")
    def flagship_pipeline(receptor_path, ligand_path, out_dir, pocket=None,
                          top_k=5, refine=True, max_conformers=8, **kwargs):
        calls.append(dict(kwargs))
        return {"status": "ok"}
    module.run_docking_pipeline = flagship_pipeline
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", module)
    commercial_app.default_docking_executor(Path("r.pdb"), Path("l.sdf"), tmp_path, None)
    assert calls[-1]["scorer_version"] == "v2"
    assert calls[-1]["search_engine"] == "ils"
    assert calls[-1]["rescorer_r3_model"] == "r35"
    commercial_app.default_docking_executor(
        Path("r.pdb"), Path("l.sdf"), tmp_path, None, engine_profile="legacy-v1"
    )
    assert "scorer_version" not in calls[-1]


def test_torch_blocked_inference_parity(tmp_path: Path) -> None:
    probe = _run_probe(
        """
        import importlib.abc, json, sys
        from pathlib import Path
        from betelgeuze_app.docking_pipeline import run_docking_pipeline

        class TorchBlocker(importlib.abc.MetaPathFinder):
            attempts = []
            def find_spec(self, fullname, path=None, target=None):
                if fullname == "torch" or fullname.startswith("torch."):
                    self.attempts.append(fullname)
                    raise ImportError(f"torch import blocked by test: {fullname}")
                return None

        def run(out):
            res = run_docking_pipeline(
                sys.argv[1], sys.argv[2], Path(out),
                top_k=2, refine=True, scorer_version="v2", search_engine="ils",
                ils_exhaustiveness=4, ils_mc_steps=0, ils_n_polish=8,
                ils_thread_count=4, ils_grid_spacing=0.40,
                rescorer_r2_enabled=True, rescorer_r2_model="default",
                rescorer_r3_model="r35",
            )
            assert res["status"] == "ok", res.get("error")
            assert res["rescorer_r3"]["enabled"] is True
            assert res["rescorer_r3"]["model_applied"] is True
            top = res["ranking"][0]
            poses = json.loads(Path(res["top_poses_json_path"]).read_text())["poses"]
            return {
                "score": float(top["score"]),
                "rescore_score": float(top["rescore_score"]),
                "r3_score": float(top["rescorer_r3_score"]),
                "r3_delta": float(top["rescorer_r3_delta"]),
                "coordinates": poses[0]["coordinates"],
                "valid": bool(top["validity"]["valid"]),
            }

        base = Path(sys.argv[3])
        ref = run(base / "ref")
        assert "torch" not in sys.modules
        blocker = TorchBlocker()
        sys.meta_path.insert(0, blocker)
        for name in [m for m in sys.modules if m == "torch" or m.startswith("torch.")]:
            del sys.modules[name]
        blocked = run(base / "blocked")
        assert blocker.attempts == [], blocker.attempts
        assert "torch" not in sys.modules
        import numpy as np
        coord_diff = float(np.max(np.abs(np.asarray(ref["coordinates"]) - np.asarray(blocked["coordinates"]))))
        print(json.dumps({
            "status": "ok",
            "torch_in_sys_modules": "torch" in sys.modules,
            "blocker_attempts": blocker.attempts,
            "max_score_diff": abs(ref["score"] - blocked["score"]),
            "max_r3_diff": abs(ref["r3_score"] - blocked["r3_score"]),
            "max_delta_diff": abs(ref["r3_delta"] - blocked["r3_delta"]),
            "max_coord_diff": coord_diff,
        }))
        """,
        str(RECEPTOR),
        str(LIGAND),
        str(tmp_path / "parity"),
    )
    assert probe.returncode == 0, probe.stderr
    info = json.loads(probe.stdout.strip().splitlines()[-1])
    assert info["status"] == "ok"
    assert info["torch_in_sys_modules"] is False
    assert info["blocker_attempts"] == []
    assert info["max_score_diff"] < 1e-12
    assert info["max_r3_diff"] < 1e-12
    assert info["max_delta_diff"] < 1e-12
    assert info["max_coord_diff"] < 1e-12
