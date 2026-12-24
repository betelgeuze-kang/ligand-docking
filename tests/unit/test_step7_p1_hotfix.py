"""Step 7 Priority 1 hotfix tests: claim-safe wording and all-flag zero-torch."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import numpy as np
import pytest
from rdkit import Chem

import betelgeuze_app.docking_pipeline as docking_pipeline

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
RECEPTOR_PDB = FIXTURES / "prepared_peptide_v1" / "asg_heavy.pdb"
ETHANOL_SDF = FIXTURES / "prepared_peptide_v1" / "ethanol_explicit.sdf"

ACTIVE_SCORER_REASON = docking_pipeline.CLAIM_SAFE_REASON
PROBE_ENV = {
    **os.environ,
    "OMP_NUM_THREADS": "4",
    "OPENBLAS_NUM_THREADS": "4",
    "MKL_NUM_THREADS": "4",
    "RAYON_NUM_THREADS": "4",
    "PYTHONDONTWRITEBYTECODE": "1",
}
FAST_FLAGSHIP_KWARGS = {
    "top_k": 2,
    "refine": True,
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_exhaustiveness": 4,
    "ils_mc_steps": 0,
    "ils_n_polish": 8,
    "ils_thread_count": 4,
    "ils_grid_spacing": 0.40,
}


def _rcsb_style_pdb_text() -> str:
    lines = RECEPTOR_PDB.read_text(encoding="utf-8").splitlines()
    output: list[str] = []
    inserted = False
    for line in lines:
        if line.startswith("ATOM  ") and not inserted:
            line = line.ljust(80)
            alt_a = (
                line[:16]
                + "A"
                + line[17:54]
                + f"{0.40:6.2f}"
                + line[60:]
            )
            alt_b = (
                alt_a[:6]
                + f"{17:5d}"
                + alt_a[11:16]
                + "B"
                + alt_a[17:54]
                + f"{0.60:6.2f}"
                + alt_a[60:]
            )
            output.extend([alt_a, alt_b])
            inserted = True
            continue
        output.append(line)
    assert inserted
    end_index = next(
        (index for index, line in enumerate(output) if line.startswith("END")),
        len(output),
    )
    output.insert(
        end_index,
        "LINK         CA  ALA A   1                 CB  ALA A   2     1555   1555  1.25",
    )
    return "\n".join(output) + "\n"


def _assert_active_reason(reason: str) -> None:
    lower = reason.lower()
    assert "scorer_v2" in reason
    assert "v2+ils+r35" in reason
    assert "scorer_v1 ordering score" not in reason
    assert "scorer_v1 ordering score" not in lower
    assert "uncalibrated" in lower
    assert "proxy" in lower
    assert "affinity" in lower
    assert "posebusters" in lower
    assert "diagnostic" in lower
    assert "not a calibrated or validated binding affinity" in lower
    assert reason == ACTIVE_SCORER_REASON


def _validate_sdf_output(out_dir: Path, summary: dict) -> None:
    sdf_path = out_dir / "top_poses.sdf"
    assert sdf_path.is_file()
    poses = json.loads(
        (out_dir / "top_poses.json").read_text(encoding="utf-8")
    )
    molecules = list(Chem.SDMolSupplier(str(sdf_path), removeHs=False))
    assert len(molecules) == len(poses["poses"]) == len(summary["ranking"])
    assert len(molecules) >= 1
    for molecule, pose in zip(molecules, poses["poses"]):
        assert molecule is not None
        conformer = molecule.GetConformer()
        observed = np.asarray(
            [
                list(conformer.GetAtomPosition(index))
                for index in range(molecule.GetNumAtoms())
            ],
            dtype=np.float64,
        )
        expected = np.asarray(pose["coordinates"], dtype=np.float64)
        assert observed.shape == expected.shape
        assert float(np.max(np.abs(observed - expected))) < 1.0e-3
        props = {name: molecule.GetProp(name) for name in molecule.GetPropNames()}
        assert props["BETELGEUZE_CLAIM_SAFE"] == "false"
        assert props["BETELGEUZE_SCORE_V2"] == repr(float(pose["score"]))


def test_claim_safe_reason_wording_and_all_summary_paths(tmp_path: Path) -> None:
    reason = docking_pipeline.CLAIM_SAFE_REASON
    assert isinstance(reason, str) and reason
    _assert_active_reason(reason)
    # Failure path summary uses exactly the same deterministic reason.
    failed = docking_pipeline.run_docking_pipeline(
        tmp_path / "missing_receptor.pdb",
        ETHANOL_SDF,
        tmp_path / "failed_out",
        top_k=1,
        refine=False,
        scorer_version="v2",
        search_engine="ils",
    )
    assert failed["status"] == "failed"
    assert failed["claim_safe"] is False
    assert failed["claim_safe_reason"] == reason
    failed_summary = json.loads(
        (tmp_path / "failed_out" / "summary.json").read_text(encoding="utf-8")
    )
    assert failed_summary["claim_safe"] is False
    assert failed_summary["claim_safe_reason"] == reason
    _assert_active_reason(failed_summary["claim_safe_reason"])
    failed_receipt = json.loads(
        (tmp_path / "failed_out" / "receipt.json").read_text(encoding="utf-8")
    )
    assert failed_receipt["status"] == "failed"
    # Success path summary uses the same reason (fast flagship).
    out_dir = tmp_path / "success_out"
    success = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        out_dir,
        top_k=1,
        refine=False,
        scorer_version="v2",
        search_engine="ils",
        ils_exhaustiveness=2,
        ils_mc_steps=0,
        ils_n_polish=4,
        ils_thread_count=2,
        ils_grid_spacing=0.40,
    )
    assert success["status"] == "ok", success.get("error")
    assert success["claim_safe"] is False
    assert success["claim_safe_reason"] == reason
    summary = json.loads(
        (out_dir / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["claim_safe"] is False
    assert summary["claim_safe_reason"] == reason
    _assert_active_reason(summary["claim_safe_reason"])


def test_all_opt_in_flags_under_blocked_torch_cli_and_pipeline(
    tmp_path: Path,
) -> None:
    rcsb_path = tmp_path / "rcsb_style.pdb"
    rcsb_path.write_text(_rcsb_style_pdb_text(), encoding="utf-8")
    probe = textwrap.dedent(
        """
        import contextlib, io, json, sys
        from pathlib import Path

        sys.modules["torch"] = None
        receptor, ligand, out_cli, out_pipeline = map(Path, sys.argv[1:5])
        import betelgeuze_app.docking_pipeline as pipeline
        from betelgeuze_app.cli import main

        cli_buffer = io.StringIO()
        with contextlib.redirect_stdout(cli_buffer):
            cli_rc = main([
                "dock",
                "--receptor", str(receptor),
                "--ligand", str(ligand),
                "--out-dir", str(out_cli),
                "--preset", "beta-r35",
                "--top-k", "2",
                "--refine",
                "--ils-exhaustiveness", "4",
                "--ils-n-polish", "8",
                "--ils-thread-count", "4",
                "--ils-grid-spacing", "0.40",
                "--clean-rcsb-receptor",
                "--guided-seeds",
                "--post-relax",
            ])
        assert cli_rc == 0, cli_rc
        assert sys.modules.get("torch") is None, "torch imported by CLI run"
        cli_result = json.loads(cli_buffer.getvalue())
        assert cli_result["status"] == "ok", cli_result.get("error")
        assert cli_result["claim_safe"] is False
        assert cli_result["receptor_cleaning"] == "rcsb_opt_in"
        assert cli_result["guided_seeds"]["enabled"] is True
        assert cli_result["post_relax"]["enabled"] is True
        assert cli_result["post_relax"]["accepted_count"] >= 1
        assert (out_cli / "top_poses.sdf").is_file()

        pipeline_result = pipeline.run_docking_pipeline(
            receptor, ligand, out_pipeline,
            top_k=2, refine=True, scorer_version="v2", search_engine="ils",
            ils_exhaustiveness=4, ils_mc_steps=0, ils_n_polish=8,
            ils_thread_count=4, ils_grid_spacing=0.40,
            receptor_cleaning="rcsb_opt_in",
            guided_seeds=True,
            post_relax=True,
        )
        assert sys.modules.get("torch") is None, "torch imported by pipeline run"
        assert pipeline_result["status"] == "ok", pipeline_result.get("error")
        assert pipeline_result["claim_safe"] is False
        assert pipeline_result["receptor_cleaning"] == "rcsb_opt_in"
        assert pipeline_result["guided_seeds"]["enabled"] is True
        assert pipeline_result["post_relax"]["enabled"] is True
        assert pipeline_result["post_relax"]["accepted_count"] >= 1
        assert (out_pipeline / "top_poses.sdf").is_file()
        assert cli_result["claim_safe_reason"] == pipeline_result["claim_safe_reason"]
        print(json.dumps({
            "cli_status": cli_result["status"],
            "pipeline_status": pipeline_result["status"],
            "claim_safe_reason": pipeline_result["claim_safe_reason"],
            "torch_entry": sys.modules.get("torch"),
            "cli_backend": cli_result["post_relax"]["backend"],
            "pipeline_backend": pipeline_result["post_relax"]["backend"],
        }))
        """
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            probe,
            str(rcsb_path),
            str(ETHANOL_SDF),
            str(tmp_path / "cli_out"),
            str(tmp_path / "pipeline_out"),
        ],
        cwd=str(ROOT),
        env=PROBE_ENV,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["cli_status"] == "ok"
    assert info["pipeline_status"] == "ok"
    assert info["torch_entry"] is None
    _assert_active_reason(info["claim_safe_reason"])
    for out_dir in (tmp_path / "cli_out", tmp_path / "pipeline_out"):
        summary = json.loads(
            (out_dir / "summary.json").read_text(encoding="utf-8")
        )
        assert summary["status"] == "ok"
        assert summary["claim_safe"] is False
        assert summary["claim_safe_reason"] == ACTIVE_SCORER_REASON
        _assert_active_reason(summary["claim_safe_reason"])
        assert summary["receptor_cleaning"] == "rcsb_opt_in"
        assert summary["guided_seeds"]["enabled"] is True
        assert summary["post_relax"]["enabled"] is True
        assert summary["post_relax"]["accepted_count"] >= 1
        assert "scorer_v1 ordering score" not in summary["claim_safe_reason"]
        _validate_sdf_output(out_dir, summary)


def test_default_off_baseline_zero_torch_and_unchanged(tmp_path: Path) -> None:
    probe = textwrap.dedent(
        """
        import json, sys
        from pathlib import Path

        sys.modules["torch"] = None
        receptor, ligand, out_default, out_explicit = map(Path, sys.argv[1:5])
        import betelgeuze_app.docking_pipeline as pipeline
        kwargs = dict(
            top_k=2, refine=True, scorer_version="v2", search_engine="ils",
            ils_exhaustiveness=4, ils_mc_steps=0, ils_n_polish=8,
            ils_thread_count=4, ils_grid_spacing=0.40,
        )
        default_result = pipeline.run_docking_pipeline(
            receptor, ligand, out_default, **kwargs
        )
        assert sys.modules.get("torch") is None, "torch imported on default run"
        assert default_result["status"] == "ok", default_result.get("error")
        assert default_result["claim_safe"] is False
        for absent in ("guided_seeds", "post_relax", "receptor_cleaning"):
            assert absent not in default_result
        explicit_result = pipeline.run_docking_pipeline(
            receptor, ligand, out_explicit, **kwargs,
            receptor_cleaning="strict",
            guided_seeds=False,
            post_relax=False,
        )
        assert sys.modules.get("torch") is None
        assert explicit_result["status"] == "ok", explicit_result.get("error")
        for absent in ("guided_seeds", "post_relax", "receptor_cleaning"):
            assert absent not in explicit_result
        assert default_result["ranking"] == explicit_result["ranking"]
        default_poses = json.loads((out_default / "top_poses.json").read_text())
        explicit_poses = json.loads((out_explicit / "top_poses.json").read_text())
        default_poses.pop("run_id")
        explicit_poses.pop("run_id")
        assert default_poses == explicit_poses
        for name in ("top_poses.pdb", "top_poses.sdf"):
            assert (out_default / name).read_bytes() == (out_explicit / name).read_bytes()
        assert (out_default / "top_poses.sdf").is_file()
        assert default_result["claim_safe_reason"] == explicit_result["claim_safe_reason"]
        print(json.dumps({
            "status": default_result["status"],
            "claim_safe_reason": default_result["claim_safe_reason"],
            "torch_entry": sys.modules.get("torch"),
            "baseline_equal": True,
        }))
        """
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            probe,
            str(RECEPTOR_PDB),
            str(ETHANOL_SDF),
            str(tmp_path / "default_out"),
            str(tmp_path / "explicit_off_out"),
        ],
        cwd=str(ROOT),
        env=PROBE_ENV,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["status"] == "ok"
    assert info["baseline_equal"] is True
    assert info["torch_entry"] is None
    _assert_active_reason(info["claim_safe_reason"])
    summary = json.loads(
        (tmp_path / "default_out" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["status"] == "ok"
    assert summary["claim_safe"] is False
    assert summary["claim_safe_reason"] == ACTIVE_SCORER_REASON
    _assert_active_reason(summary["claim_safe_reason"])
    for absent in ("guided_seeds", "post_relax", "receptor_cleaning"):
        assert absent not in summary
    _validate_sdf_output(tmp_path / "default_out", summary)
