"""Stage 9 unified-product capability, CLI option, API, viewer and report tests."""

from __future__ import annotations

import json
import sys
import time
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.commercial_app import create_app
from betelgeuze_app.cli import main as cli_main
from betelgeuze_app.redocking_benchmark import run_redocking_benchmark

ROOT = Path(__file__).resolve().parents[2]
RECEPTOR_FIXTURE = ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb"
RECEPTOR_PDB = "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\nEND\n"
LIGAND_SDF = "ligand\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n"


def test_doctor_json_and_human_report_runtime_capabilities(capsys) -> None:
    assert cli_main(["doctor", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["healthy"] is True and payload["packaging"]["complete"] is True
    caps = payload["runtime_capabilities"]
    for key in ("rust_native_cpu", "native_rust_cpu", "rdkit_conformer_engine",
                "slim_api", "molstar_viewer"):
        assert isinstance(caps[key], dict), key
        assert isinstance(caps[key]["available"], bool), key
        assert isinstance(caps[key]["status"], str), key
    assert caps["rust_native_cpu"]["available"] is True
    assert caps["rdkit_conformer_engine"]["available"] is True
    assert caps["slim_api"]["available"] is True
    assert caps["molstar_viewer"]["available"] is True
    assert caps["molstar_viewer"]["viewer_ready"] is True
    assert all(caps["molstar_viewer"]["assets"].values())
    assert caps["rust_native_cpu"]["build_info"]["backend_id"] == "rust_cpu_required"
    assert caps["rust_native_cpu"]["backend"] == "rust_cpu_required"
    assert caps["rust_native_cpu"]["version"]
    assert cli_main(["doctor"]) == 0
    text = capsys.readouterr().out
    assert "healthy=True" in text and "runtime_capabilities:" in text
    assert "rust_native_cpu=on" in text and "rdkit_conformer_engine=on" in text


def test_cli_dock_and_benchmark_forward_conformers(monkeypatch, capsys) -> None:
    seen: list[dict] = []
    module = types.ModuleType("betelgeuze_app.docking_pipeline")

    def fake_pipeline(receptor_path, ligand_path, out_dir, pocket=None, top_k=5,
                      refine=True, max_conformers=8):
        seen.append({"top_k": top_k, "refine": refine, "max_conformers": max_conformers})
        return {"status": "ok"}

    module.run_docking_pipeline = fake_pipeline
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", module)
    base = ["dock", "--receptor", "r.pdb", "--ligand", "l.sdf", "--out-dir", "out"]
    assert cli_main([*base, "--conformers", "4"]) == 0
    capsys.readouterr()
    assert seen[-1] == {"top_k": 5, "refine": True, "max_conformers": 4}
    assert cli_main(base) == 0
    capsys.readouterr()
    assert seen[-1]["max_conformers"] == 8
    with pytest.raises(SystemExit) as exc:
        cli_main([*base, "--conformers", "0"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        cli_main(["dock", "--help"])
    assert exc.value.code == 0 and "--conformers" in capsys.readouterr().out

    import betelgeuze_app.redocking_benchmark as benchmark_mod

    bench_calls: list[dict] = []

    def fake_benchmark(dataset_dir, out_dir, *, max_cases=5, top_k=5, seed=7,
                       refine=True, max_conformers=8):
        bench_calls.append({"max_conformers": max_conformers, "top_k": top_k})
        return {"cases": [], "summary": {}}

    monkeypatch.setattr(benchmark_mod, "run_redocking_benchmark", fake_benchmark)
    bbase = ["benchmark", "--dataset-dir", "ds", "--out-dir", "out", "--no-refine"]
    assert cli_main([*bbase, "--conformers", "6"]) == 0
    assert json.loads(capsys.readouterr().out) == {"cases": [], "summary": {}}
    assert bench_calls[-1] == {"max_conformers": 6, "top_k": 5}
    assert cli_main(bbase) == 0
    capsys.readouterr()
    assert bench_calls[-1]["max_conformers"] == 8
    with pytest.raises(SystemExit) as exc:
        cli_main(["benchmark", "--help"])
    assert exc.value.code == 0 and "--conformers" in capsys.readouterr().out


def _wait_terminal(client, job_id):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/docking/jobs/{job_id}")
        assert response.status_code == 200
        if response.json()["progress"]["terminal"]:
            return response.json()
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_api_health_options_and_hbond_summary(tmp_path) -> None:
    seen: list[dict] = []

    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        seen.append(dict(kwargs))
        summary = {
            "status": "ok", "claim_safe": False, "backend": "test-backend",
            "ranking": [{
                "rank": 1, "score": -5.0,
                "interactions": {
                    "hbond_count": 2, "key_residues": ["A:10", "A:11"],
                    "donor_count": 1, "acceptor_count": 2,
                    "polar_site_elements": ["O", "N"],
                },
                "score_terms": {"hbond_count": 2},
            }],
        }
        (out_dir / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        return summary

    with TestClient(create_app(work_dir=tmp_path, executor=executor)) as client:
        health = client.get("/api/v1/health").json()
        assert health["status"] == "ok"
        for key in ("native_rust_cpu", "rdkit_available", "viewer_ready"):
            assert isinstance(health[key], bool), key
        assert health["viewer_ready"] is True
        body = {
            "receptor": {"filename": "r.pdb", "content": RECEPTOR_PDB},
            "ligand": {"filename": "l.sdf", "content": LIGAND_SDF},
            "top_k": 4, "refine": False, "max_conformers": 6,
        }
        submitted = client.post("/api/v1/docking/jobs", json=body)
        assert submitted.status_code == 202, submitted.text
        submitted_payload = submitted.json()
        assert submitted_payload["options"] == {"top_k": 4, "refine": False,
                                                "max_conformers": 6,
                                                "guided_seeds": False,
                                                "post_relax": False,
                                                "hip_batch": False,
                                                "prepare_ph": 7.4,
                                                "protonation_policy": "off"}
        job = _wait_terminal(client, submitted_payload["job_id"])
        assert job["status"] == "succeeded"
        assert job["max_conformers"] == 6
        assert seen[-1] == {
            "top_k": 4,
            "refine": False,
            "max_conformers": 6,
            "guided_seeds": False,
            "post_relax": False,
            "hip_batch": False,
        }
        assert job["summary"]["claim_safe"] is False
        hbond = job["hbond_summary"]
        assert hbond["report_version"] == "hbond_backmap_report_v1"
        assert hbond["claim_safe"] is False
        assert hbond["evidence_tier"] == "evidence_only"
        assert hbond["claim_boundary"]
        assert hbond["hbond_count"] == 2
        assert hbond["key_residues"] == ["A:10", "A:11"]
        assert hbond["source_pose_rank"] == 1
        assert hbond["entry_id"] == submitted_payload["job_id"]
        defaulted = client.post("/api/v1/docking/jobs", json={
            "receptor": body["receptor"], "ligand": body["ligand"],
        })
        assert defaulted.status_code == 202
        defaulted_job = _wait_terminal(client, defaulted.json()["job_id"])
        assert defaulted_job["options"] == {"top_k": 5, "refine": True,
                                            "max_conformers": 8,
                                            "guided_seeds": False,
                                            "post_relax": False,
                                            "hip_batch": False,
                                            "prepare_ph": 7.4,
                                            "protonation_policy": "off"}
        assert seen[-1] == {
            "top_k": 5,
            "refine": True,
            "max_conformers": 8,
            "guided_seeds": False,
            "post_relax": False,
            "hip_batch": False,
        }
        for bad in ({"top_k": 0}, {"top_k": 21}, {"max_conformers": 0},
                    {"max_conformers": 17}, {"max_conformers": True},
                    {"refine": "yes"}):
            response = client.post("/api/v1/docking/jobs", json={**body, **bad})
            assert response.status_code == 422, bad


def test_viewer_assets_expose_unified_controls() -> None:
    index = (ROOT / "viewer/index.html").read_text(encoding="utf-8")
    bridge = (ROOT / "viewer/commercial_bridge.js").read_text(encoding="utf-8")
    assert 'id="dockingConformersInput"' in index
    assert 'min="1" max="16" step="1" value="8"' in index
    for text in ("native_rust_cpu", "rdkit_available", "viewer_ready",
                 "Rust CPU: on", "RDKit: on", "max_conformers",
                 "conformer_count", "scorer_backend_active", "hbond_summary",
                 "hbond_count", "key_residues", "evidence_tier", "claim_safe"):
        assert text in bridge, text


def _write_complex_case(dataset: Path) -> None:
    receptor = [line.ljust(80) for line in RECEPTOR_FIXTURE.read_text(encoding="utf-8").splitlines()
                if line.startswith("ATOM")]
    coords = ((-0.9, 0.2, -0.1), (0.4, -0.4, -0.2), (1.3, 0.5, 0.2))

    def atom(serial: int, name: str, element: str, xyz: tuple[float, float, float]) -> str:
        x, y, z = xyz
        return (f"HETATM{serial:5d}  {name:<3} ETA A 901    {x:8.3f}{y:8.3f}{z:8.3f}"
                f"  1.00  0.00          {element:>2}  ")

    ligand = [atom(101, "C1", "C", coords[0]), atom(102, "C2", "C", coords[1]),
              atom(103, "O1", "O", coords[2]), "CONECT  101  102",
              "CONECT  102  101  103", "CONECT  103  102"]
    case_dir = dataset / "case_ok"
    case_dir.mkdir(parents=True, exist_ok=True)
    text = "\n".join(["CRYST1  100.000  100.000  100.000  90.00  90.00 120.00 P 1           1",
                      *receptor, *ligand, "END"]) + "\n"
    (case_dir / "case_ok_complex.pdb").write_text(text, encoding="utf-8")


def test_benchmark_reports_scorer_backend_conformer_count_and_max_conformers(
    tmp_path, monkeypatch
) -> None:
    import betelgeuze_app.docking_pipeline as docking_pipeline
    captured: list[int] = []
    crystal = ((0.0, 0.0, 0.0), (1.4, 0.0, 0.0), (2.8, 0.0, 0.0))

    def fake_pipeline(receptor_path, input_path, case_dir, *, pocket, top_k,
                      refine, max_conformers=8):
        captured.append(max_conformers)
        case_dir = Path(case_dir)
        payload = {
            "ligand_atoms": [{"element": e} for e in ("C", "C", "O")],
            "poses": [{"rank": 1, "score": -3.0,
                       "coordinates": [list(xyz) for xyz in crystal]}],
        }
        (case_dir / "top_poses.json").write_text(json.dumps(payload), encoding="utf-8")
        return {
            "status": "ok", "elapsed_sec": 0.01,
            "scoring": {"scorer_backend_active": "rust_cpu_required"},
            "conformers": {"selected": [{"id": i} for i in range(4)]},
            "ranking": [{"rank": 1, "score": -3.0, "score_terms": {},
                         "interactions": {"hbond_count": 1}}],
        }

    monkeypatch.setattr(docking_pipeline, "run_docking_pipeline", fake_pipeline)
    dataset = tmp_path / "dataset"
    _write_complex_case(dataset)
    result = run_redocking_benchmark(
        dataset, tmp_path / "out", max_cases=1, top_k=1, seed=7, refine=False,
        max_conformers=4,
    )
    row = result["cases"][0]
    assert row["status"] == "ok", row["error"]
    assert row["scorer_backend"] == "rust_cpu_required"
    assert row["conformer_count"] == 4
    assert captured == [4]
    assert result["max_conformers"] == 4
    assert result["anti_leakage"]["max_conformers"] == 4
    assert result["claim_safe"] is False and result["scientific_validity_green"] is False
    report = (tmp_path / "out" / "benchmark_report.md").read_text(encoding="utf-8")
    assert "scorer_backend" in report and "conformer_count" in report
    assert "max_conformers" in report
    line = next(line for line in report.splitlines() if line.startswith("| case_ok |"))
    assert "| rust_cpu_required | 4 |" in line
    for bad in (0, 17, True):
        with pytest.raises(ValueError, match="max_conformers"):
            run_redocking_benchmark(dataset, tmp_path / "bad", max_conformers=bad)
