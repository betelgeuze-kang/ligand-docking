"""End-to-end commercial docking pipeline tests on real repository fixtures."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re

import pytest

from betelgeuze_app.docking_pipeline import run_docking_pipeline

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR = FIXTURES / "asg_heavy.pdb"
LIGAND = FIXTURES / "ethanol_explicit.sdf"


def _file_sha256(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_pipeline_runs_real_end_to_end_with_refinement(tmp_path: Path) -> None:
    out_dir = tmp_path / "run"
    result = run_docking_pipeline(RECEPTOR, LIGAND, out_dir, top_k=3, refine=True)

    assert result["status"] == "ok", result.get("error")
    summary_path = out_dir / "summary.json"
    poses_json_path = out_dir / "top_poses.json"
    poses_pdb_path = out_dir / "top_poses.pdb"
    receipt_path = out_dir / "receipt.json"
    for path in (summary_path, poses_json_path, poses_pdb_path, receipt_path):
        assert path.is_file() and path.stat().st_size > 0

    summary = _load(summary_path)
    for key in (
        "run_id",
        "status",
        "claim_safe",
        "pocket",
        "top_k",
        "refine",
        "backend",
        "elapsed_sec",
        "ranking",
        "counts",
        "outputs",
    ):
        assert key in summary
    assert summary["status"] == "ok"
    assert summary["claim_safe"] is False
    assert summary["claim_safe_reason"]
    assert summary["top_k"] == 3
    assert summary["refine"] is True
    assert summary["elapsed_sec"] >= 0.0

    # All three ported modules performed real computation.
    assert summary["backend"]["search"].startswith("p0_search.")
    assert summary["backend"]["scoring"] == "betelgeuze_engine_v2.docking.scorer_v1"
    assert summary["backend"]["refinement"] == "p0_refinement.rigid_lbfgs"
    assert summary["backend"]["validity"] == "p0_validity.sparse"
    assert summary["search"]["budget"] == 64
    assert summary["search"]["successful_count"] == 64
    assert summary["search"]["scene_fingerprint_sha256"]
    assert summary["counts"]["receptor_atoms"] == 16
    assert summary["counts"]["ligand_atoms"] == 9
    assert summary["counts"]["ligand_bonds"] == 8
    assert summary["counts"]["scored_candidates"] == 64
    assert summary["counts"]["ranked_candidates"] == 3
    assert summary["counts"]["refined_candidates"] == 3
    assert summary["counts"]["valid_poses"] >= 1

    ranking = summary["ranking"]
    assert len(ranking) == 3
    scores = [pose["score"] for pose in ranking]
    assert scores == sorted(scores)
    assert [pose["rank"] for pose in ranking] == [1, 2, 3]
    improved = False
    for pose in ranking:
        assert pose["refined"] is True
        assert (
            pose["score_units"]
            == "betelgeuze.engine_v2_chemistry_pose_scorer/1.0.0"
        )
        assert pose["rotor_count"] == 0
        assert pose["score_terms"]["total_score"] == pytest.approx(pose["score"])
        assert pose["score_terms"]["typed_vdw"] == pose["score_terms"]["vdw"]
        assert len(pose["position"]) == 3
        assert len(pose["quaternion"]) == 4
        refinement = pose["refinement"]
        assert refinement["status"] != "failed"
        assert refinement["objective_evaluation_count"] >= 1
        assert refinement["accepted_iterations"] >= 1
        if refinement["final_objective"] < refinement["initial_objective"]:
            improved = True
        validity = pose["validity"]
        assert validity["complete"] is True
        assert validity["claim_safe"] is False
        assert validity["schema_id"].startswith("betelgeuze.docking.p0_pose_validity/")
        assert validity["algorithm"] == "sparse"
        assert isinstance(validity["valid"], bool)
        assert "min_atom_distance_angstrom" in validity
        assert "clash_pair_count" in validity
    assert improved, "local refinement did not lower any candidate objective"

    poses = _load(poses_json_path)
    assert poses["run_id"] == summary["run_id"]
    assert poses["claim_safe"] is False
    assert poses["pose_count"] == 3
    assert len(poses["ligand_atoms"]) == 9
    assert len(poses["poses"]) == 3
    assert poses["poses"][0]["candidate_id"] == ranking[0]["candidate_id"]
    assert poses["poses"][0]["score"] == pytest.approx(ranking[0]["score"])
    for pose in poses["poses"]:
        assert len(pose["coordinates"]) == 9
        assert all(len(xyz) == 3 for xyz in pose["coordinates"])
        assert pose["validity"]["complete"] is True

    pdb_text = poses_pdb_path.read_text(encoding="utf-8")
    assert pdb_text.count("MODEL") == 3
    assert pdb_text.count("ENDMDL") == 3
    assert pdb_text.count("HETATM") == 3 * 9
    assert "ATOM" in pdb_text and "REMARK" in pdb_text

    receipt = _load(receipt_path)
    assert set(receipt) == {
        "run_id",
        "status",
        "inputs_sha256",
        "outputs",
        "elapsed_sec",
        "error",
    }
    assert receipt["run_id"] == summary["run_id"]
    assert receipt["status"] == "ok"
    assert receipt["error"] is None
    assert receipt["elapsed_sec"] >= 0.0
    assert receipt["inputs_sha256"] == {
        "receptor": _file_sha256(RECEPTOR),
        "ligand": _file_sha256(LIGAND),
    }
    for name, relative in receipt["outputs"].items():
        assert (out_dir / relative).is_file(), name

    assert result["summary_path"] == str(summary_path)
    assert result["receipt_path"] == str(receipt_path)
    assert result["receipt"] == receipt


def test_pipeline_without_refinement_and_explicit_pocket(tmp_path: Path) -> None:
    out_dir = tmp_path / "explicit"
    pocket = {"center": [-4.0, 2.0, 0.0], "size": [10.0, 8.0, 8.0]}
    result = run_docking_pipeline(
        RECEPTOR, LIGAND, out_dir, pocket=pocket, top_k=2, refine=False
    )

    assert result["status"] == "ok", result.get("error")
    summary = _load(out_dir / "summary.json")
    assert summary["refine"] is False
    assert summary["backend"]["refinement"] is None
    assert summary["pocket"]["source"] == "explicit"
    assert summary["pocket"]["center"] == [-4.0, 2.0, 0.0]
    assert summary["pocket"]["size"] == [10.0, 8.0, 8.0]
    assert summary["counts"]["ranked_candidates"] == 2
    assert summary["counts"]["refined_candidates"] == 0
    assert summary["counts"]["scored_candidates"] == 64
    for pose in summary["ranking"]:
        assert pose["refined"] is False
        assert pose["refinement"] is None
        assert pose["validity"]["complete"] is True
    poses = _load(out_dir / "top_poses.json")
    assert poses["pose_count"] == 2


def test_pipeline_reports_failure_without_crashing(tmp_path: Path) -> None:
    out_dir = tmp_path / "failed"
    missing = tmp_path / "missing_receptor.pdb"
    result = run_docking_pipeline(missing, LIGAND, out_dir, top_k=1)

    assert result["status"] == "failed"
    assert "FileNotFoundError" in result["error"]
    receipt = _load(out_dir / "receipt.json")
    assert receipt["status"] == "failed"
    assert "FileNotFoundError" in receipt["error"]
    assert receipt["inputs_sha256"]["receptor"] is None
    assert receipt["inputs_sha256"]["ligand"] == _file_sha256(LIGAND)
    assert receipt["outputs"] == {"summary": "summary.json"}
    summary = _load(out_dir / "summary.json")
    assert summary["status"] == "failed"
    assert summary["ranking"] == []
    assert not (out_dir / "top_poses.pdb").exists()


def test_pipeline_reports_invalid_pocket(tmp_path: Path) -> None:
    out_dir = tmp_path / "bad_pocket"
    result = run_docking_pipeline(
        RECEPTOR,
        LIGAND,
        out_dir,
        pocket={"center": [0.0, 0.0, 0.0], "size": [5.0, 0.0, 5.0]},
        top_k=1,
    )
    assert result["status"] == "failed"
    assert "pocket size must be strictly positive" in result["error"]
    receipt = _load(out_dir / "receipt.json")
    assert receipt["status"] == "failed"
    assert "pocket size must be strictly positive" in receipt["error"]


def test_pipeline_accepts_pocket_json_file_path(tmp_path: Path) -> None:
    out_dir = tmp_path / "pocket_path"
    pocket_path = tmp_path / "pocket.json"
    pocket_path.write_text(
        json.dumps({"center": [-4.0, 2.0, 0.0], "size": [10.0, 8.0, 8.0]}),
        encoding="utf-8",
    )
    result = run_docking_pipeline(
        RECEPTOR, LIGAND, out_dir, pocket=pocket_path, top_k=2, refine=False
    )

    assert result["status"] == "ok", result.get("error")
    summary = _load(out_dir / "summary.json")
    assert summary["pocket"]["source"] == "explicit"
    assert summary["pocket"]["center"] == [-4.0, 2.0, 0.0]
    assert summary["pocket"]["size"] == [10.0, 8.0, 8.0]
    assert summary["counts"]["ranked_candidates"] == 2
    assert _load(out_dir / "top_poses.json")["pose_count"] == 2

    pdb_lines = (out_dir / "top_poses.pdb").read_text(encoding="utf-8").splitlines()
    assert sum(1 for line in pdb_lines if line.startswith("MODEL")) == 2
    assert sum(1 for line in pdb_lines if line == "ENDMDL") == 2
    assert sum(1 for line in pdb_lines if line.startswith("HETATM")) == 2 * 9
    for position, line in enumerate(pdb_lines):
        if not line.startswith("MODEL"):
            continue
        assert re.fullmatch(r"MODEL     \s*\d+", line), line
        assert "RANK" not in line and "SCORE" not in line
        following = pdb_lines[position + 1]
        assert following.startswith("REMARK")
        assert "RANK" in following and "SCORE" in following


@pytest.mark.parametrize(
    ("content", "expected_error"),
    [
        (None, "pocket JSON file not found"),
        ("{not valid json", "invalid pocket JSON"),
        ("[1, 2, 3]", "must decode to an object"),
        (
            json.dumps({"center": [0.0, 0.0, 0.0], "size": [5.0, -1.0, 5.0]}),
            "strictly positive",
        ),
    ],
)
def test_pipeline_reports_invalid_pocket_file(
    tmp_path: Path, content: str | None, expected_error: str
) -> None:
    out_dir = tmp_path / "bad_pocket_file"
    if content is None:
        pocket_path = tmp_path / "missing_pocket.json"
    else:
        pocket_path = tmp_path / "pocket.json"
        pocket_path.write_text(content, encoding="utf-8")
    result = run_docking_pipeline(
        RECEPTOR, LIGAND, out_dir, pocket=pocket_path, top_k=1
    )

    assert result["status"] == "failed"
    assert "ValueError" in result["error"]
    assert expected_error in result["error"]
    receipt = _load(out_dir / "receipt.json")
    assert receipt["status"] == "failed"
    assert expected_error in receipt["error"]
