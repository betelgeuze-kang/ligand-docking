"""Stage 6 tests for coarse-to-fine search, soft-core refinement, and guard."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
import torch

import betelgeuze_app.docking_pipeline as pipeline_module
from betelgeuze_app.docking_pipeline import _parse_pocket, run_docking_pipeline
from betelgeuze_app.docking_scoring import (
    build_chemistry_objective,
    build_pocket_definition,
    build_scoring_session,
    prepare_scoring_systems,
)
from betelgeuze_app.docking_search import (
    COARSE_CANDIDATE_COUNT,
    DIVERSITY_RMSD_ANGSTROM,
    build_soft_core_chemistry_objective,
    generate_coarse_to_fine_candidates,
)
from betelgeuze_app.docking_torsions import detect_ligand_rotors
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR = FIXTURES / "asg_heavy.pdb"
LIGAND = FIXTURES / "ethanol_explicit.sdf"


def _butane_sdf() -> str:
    return "\n".join(
        [
            "butane",
            "  test",
            "",
            "  4  3  0  0  0  0  0  0  0  0999 V2000",
            "   -1.5000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "   -0.5000    1.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "    0.5000   -0.5000    0.2000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "    1.6000    0.4000   -0.1000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "  1  2  1  0",
            "  2  3  1  0",
            "  3  4  1  0",
            "M  END",
            "$$$$",
            "",
        ]
    )


def _fixture_systems():
    receptor = parse_pdb(RECEPTOR.read_text(encoding="utf-8"), source_id=str(RECEPTOR))
    ligand = parse_sdf_v2000(LIGAND.read_text(encoding="utf-8"), source_id=str(LIGAND))
    receptor, ligand, metadata = prepare_scoring_systems(receptor, ligand)
    return receptor, ligand, metadata


def _heavy_rmsd(first: torch.Tensor, second: torch.Tensor, heavy: list[int]) -> float:
    delta = first[heavy] - second[heavy]
    return float(torch.sqrt((delta * delta).sum(dim=-1).mean()).item())


def test_coarse_to_fine_candidates_deterministic_diverse_and_varied() -> None:
    receptor = parse_pdb(RECEPTOR.read_text(encoding="utf-8"), source_id="r")
    ligand = parse_sdf_v2000(_butane_sdf(), source_id="butane")
    receptor, ligand, _ = prepare_scoring_systems(receptor, ligand)
    rotors = detect_ligand_rotors(ligand)
    assert len(rotors) >= 1
    receptor_coords = receptor.coordinates[0].to(torch.float64)
    ligand_coords = ligand.coordinates[0].to(torch.float64)
    receptor_elements = [atom.element for atom in receptor.atoms]
    ligand_elements = [atom.element for atom in ligand.atoms]
    pocket = _parse_pocket(None, ligand_coords, ligand_elements)
    kwargs = dict(rotors=rotors, seed=7)
    result = generate_coarse_to_fine_candidates(
        receptor_coords,
        receptor_elements,
        ligand_coords,
        ligand_elements,
        pocket,
        **kwargs,
    )
    repeat = generate_coarse_to_fine_candidates(
        receptor_coords,
        receptor_elements,
        ligand_coords,
        ligand_elements,
        pocket,
        **kwargs,
    )

    assert result.coarse_candidate_count == COARSE_CANDIDATE_COUNT
    assert result.coarse_candidate_count >= 1024
    assert result.coarse_scored_count == result.coarse_candidate_count
    assert result.coarse_failure_count == 0
    assert result.fine_candidate_count == 64
    assert len(result.candidates) == 64
    assert result["fine_candidate_count"] == 64
    assert result.scene_fingerprint_sha256
    assert result.scene_fingerprint_sha256 == repeat.scene_fingerprint_sha256
    assert result.coarse_elapsed_sec >= 0.0
    assert result.coarse_elapsed_sec < 10.0
    assert result.timings_sec["coarse_scoring"] < 5.0
    assert result.to_dict()["scene_fingerprint_sha256"] == result.scene_fingerprint_sha256

    rotations = set()
    translations = set()
    torsion_values = set()
    for candidate, repeated in zip(result.candidates, repeat.candidates, strict=True):
        assert torch.equal(candidate.coordinates, repeated.coordinates)
        assert candidate.candidate_id == repeated.candidate_id
        assert candidate.coarse_score == pytest.approx(repeated.coarse_score)
        assert torch.isfinite(candidate.coordinates).all()
        assert bool(torch.isfinite(torch.tensor(candidate.coarse_score)).item())
        assert bool(torch.isfinite(torch.tensor(candidate.coarse_energy)).item())
        assert math.isfinite(candidate.coarse_score)
        assert math.isfinite(candidate.coarse_energy)
        assert candidate.coordinates.shape == ligand_coords.shape
        assert candidate.torsion_angles.shape[0] == len(rotors)
        rotations.add(tuple(round(float(v), 8) for v in candidate.rotation.flatten()))
        translations.add(
            tuple(round(float(v), 8) for v in candidate.translation.flatten())
        )
        torsion_values.add(round(float(candidate.torsion_angles[0]), 6))
        centroid = candidate.coordinates.mean(dim=0)
        box_low = torch.tensor(pocket["box_low"], dtype=torch.float64)
        box_high = torch.tensor(pocket["box_high"], dtype=torch.float64)
        assert bool((centroid >= box_low - 1.0e-6).all().item())
        assert bool((centroid <= box_high + 1.0e-6).all().item())
    assert len(rotations) > 8
    assert len(translations) > 8
    assert len(torsion_values) > 1

    heavy = [
        index
        for index, element in enumerate(ligand_elements)
        if element.upper() != "H"
    ]
    assert result.diversity_fallback_used is False
    assert result.diversity_threshold_applied == DIVERSITY_RMSD_ANGSTROM
    for first in range(len(result.candidates)):
        for second in range(first + 1, len(result.candidates)):
            rmsd = _heavy_rmsd(
                result.candidates[first].coordinates,
                result.candidates[second].coordinates,
                heavy,
            )
            assert rmsd >= DIVERSITY_RMSD_ANGSTROM - 1.0e-9


def test_soft_core_objective_finite_on_clashing_pose() -> None:
    receptor, ligand, metadata = _fixture_systems()
    receptor_coords = receptor.coordinates[0].to(torch.float64)
    ligand_coords = ligand.coordinates[0].to(torch.float64)
    pocket = build_pocket_definition(
        {"center": [-4.0, 2.0, 0.0], "size": [10.0, 8.0, 8.0]}
    )
    session = build_scoring_session(
        receptor, ligand, pocket, charge_metadata=metadata
    )
    soft_objective = build_soft_core_chemistry_objective(session)
    hard_objective = build_chemistry_objective(session)
    clashing = ligand_coords.clone()
    clashing[0] = receptor_coords[0] + torch.tensor(
        [0.2, 0.0, 0.0], dtype=torch.float64
    )
    soft_sample = soft_objective(clashing.clone())
    hard_sample = hard_objective(clashing.clone())
    assert math.isfinite(soft_sample.value)
    assert math.isfinite(hard_sample.value)
    assert tuple(soft_sample.gradient.shape) == (ligand.atom_count, 3)
    assert bool(torch.isfinite(soft_sample.gradient).all().item())
    assert bool(torch.isfinite(hard_sample.gradient).all().item())
    soft_unclashed = soft_objective(ligand_coords.clone())
    assert math.isfinite(soft_unclashed.value)
    assert bool(torch.isfinite(soft_unclashed.gradient).all().item())


def test_pipeline_fixture_reports_coarse_search_and_two_stage_refinement(
    tmp_path: Path,
) -> None:
    out_dir = tmp_path / "run"
    result = run_docking_pipeline(RECEPTOR, LIGAND, out_dir, top_k=3, refine=True)
    assert result["status"] == "ok", result.get("error")
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))

    assert summary["backend"]["search"].startswith("p0_search.")
    assert summary["backend"]["scoring"] == "betelgeuze_engine_v2.docking.scorer_v1"
    assert summary["backend"]["refinement"] == "p0_refinement.rigid_lbfgs"
    assert summary["claim_safe"] is False
    search = summary["search"]
    assert search["budget"] == 64
    assert search["successful_count"] == 64
    assert search["failure_count"] == 0
    assert search["strategy"] == "low_discrepancy"
    assert search["scene_fingerprint_sha256"]
    assert search["coarse_candidate_count"] >= 1024
    assert search["coarse_budget"] == search["coarse_candidate_count"]
    assert search["coarse_elapsed_sec"] >= 0.0
    assert math.isfinite(search["coarse_elapsed_sec"])
    assert search["fine_candidate_count"] == 64
    assert search["diverse_candidate_count"] == 64
    assert search["diversity_rmsd_angstrom"] == 1.0
    assert search["coarse_backend"]
    assert summary["counts"]["scored_candidates"] == 64
    assert summary["counts"]["ranked_candidates"] == 3
    assert summary["counts"]["refined_candidates"] == 3
    ranking = summary["ranking"]
    assert [pose["rank"] for pose in ranking] == [1, 2, 3]
    scores = [pose["score"] for pose in ranking]
    assert scores == sorted(scores)
    improved = False
    for pose in ranking:
        assert pose["refined"] is True
        assert pose["score_terms"]["total_score"] == pytest.approx(pose["score"])
        assert pose["score"] <= pose["search_score"] + 1.0e-12
        assert isinstance(pose["interactions"], dict)
        refinement = pose["refinement"]
        for key in (
            "status",
            "termination_reason",
            "converged",
            "initial_objective",
            "final_objective",
            "accepted_iterations",
            "objective_evaluation_count",
            "rollback_applied",
            "scientific_blockers",
            "rotor_count",
            "stages",
            "soft_core_status",
            "hard_core_status",
            "rejected_by_greedy_guard",
        ):
            assert key in refinement
        assert refinement["status"] != "failed"
        assert refinement["accepted_iterations"] >= 1
        assert refinement["objective_evaluation_count"] >= 1
        assert "soft_core" in refinement["stages"]
        assert "hard_core" in refinement["stages"]
        if refinement["final_objective"] < refinement["initial_objective"]:
            improved = True
    assert improved
    poses = json.loads((out_dir / "top_poses.json").read_text(encoding="utf-8"))
    assert poses["pose_count"] == 3
    assert poses["poses"][0]["candidate_id"] == ranking[0]["candidate_id"]
    pdb_text = (out_dir / "top_poses.pdb").read_text(encoding="utf-8")
    assert pdb_text.count("MODEL") == 3


def test_pipeline_greedy_guard_rejects_worse_refinement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_score = pipeline_module.score_pose_coordinates
    call_count = {"count": 0}

    def scoring_with_worse_refinement(*args, **kwargs):
        term_payload = original_score(*args, **kwargs)
        call_count["count"] += 1
        if call_count["count"] <= 64:
            return term_payload
        worsened = dict(term_payload)
        worsened["total_score"] = float(term_payload["total_score"]) + 50.0
        return worsened

    monkeypatch.setattr(
        pipeline_module, "score_pose_coordinates", scoring_with_worse_refinement
    )
    out_dir = tmp_path / "guarded"
    result = run_docking_pipeline(RECEPTOR, LIGAND, out_dir, top_k=1, refine=True)
    assert result["status"] == "ok", result.get("error")
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    pose = summary["ranking"][0]
    refinement = pose["refinement"]
    assert refinement["rejected_by_greedy_guard"] is True
    assert pose["score"] == pytest.approx(pose["search_score"])
    assert pose["score_terms"]["total_score"] == pytest.approx(pose["search_score"])
    assert refinement["attempted_final_score"] > pose["score"]
    assert refinement["coordinates_source"] == "pre_refinement_greedy_guard"
    assert refinement["status"] != "failed"
    assert call_count["count"] == 64 + summary["counts"][
        "refinement_selection_count"
    ]
