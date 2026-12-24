"""Synthetic unit tests for the Step 7 P2 Wave 4 ablation runner."""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import subprocess
import textwrap

import pytest

from benchmarks.docking_search_v2 import wave4_ablation as wa


ROOT = Path(__file__).resolve().parents[2]


def _gbsa(
    *,
    success: bool = False,
    chem: bool = False,
    changed: bool = False,
    rmsd: float | None = 3.0,
) -> dict:
    return {
        "post_hoc_diagnostic": True,
        "does_not_change_product_scores": True,
        "available": True,
        "gb_weight": 0.05,
        "pose_count": 5,
        "gb_energies": [-1.0],
        "weighted_gb_energies": [-0.05],
        "selected_rank": 2 if changed else 1,
        "selected_candidate_id": "c2" if changed else "c1",
        "selected_gb_energy": -1.0,
        "selected_weighted_gb_energy": -0.05,
        "selection_changed_vs_product_top1": changed,
        "top1_pb_valid_and_le2": success,
        "top1_pb_chem_valid": chem,
        "top1_rmsd": rmsd,
        "top1_pb_fails": [] if chem else ["minimum_distance_to_protein"],
    }


def _post_relax_summary(
    *,
    accepted: bool = True,
    before_valid: bool = True,
    after_valid: bool = True,
    energy_before: float = -1.0,
    energy_after: float = -1.2,
) -> dict:
    return {
        "enabled": True,
        "top_k": 5,
        "relaxed_count": 1,
        "accepted_count": 1 if accepted else 0,
        "rejected_count": 0 if accepted else 1,
        "gb_weight": 0.05,
        "backend": "numpy_fallback",
        "gb_model": "fixed_born_polar_numpy",
        "iterations_budget": 8,
        "max_displacement_angstrom": 0.5,
        "timings_sec": 0.02,
        "poses": [
            {
                "rank": 1,
                "accepted": accepted,
                "energy_before": energy_before,
                "energy_after": energy_after,
                "energy_delta": energy_after - energy_before,
                "gb_energy_before": -2.0,
                "gb_energy_after": -2.2,
                "pb_valid_before": before_valid,
                "pb_valid_after": after_valid,
                "iterations": 1 if accepted else 0,
                "max_displacement": 0.05 if accepted else 0.0,
            }
        ],
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }


def _config(
    *,
    status: str = "ok",
    success: bool = False,
    top3: bool = False,
    top5: bool = False,
    chem: bool = False,
    wall: float = 1.0,
    guided_ms: float = 0.0,
    post_ms: float = 0.0,
    top_pose_scores: list[dict] | None = None,
    post_relax: dict | None = None,
    gbsa: dict | None = None,
) -> dict:
    return {
        "status": status,
        "error": None if status == "ok" else "failed_synthetic",
        "wall_sec": wall,
        "eval_sec": 0.1,
        "guided_seeds_enabled": guided_ms > 0,
        "post_relax_enabled": post_relax is not None,
        "guided_seeds_ms": guided_ms,
        "post_relax_ms": post_ms,
        "pipeline_timings_sec": {},
        "success_top1": success,
        "success_top3": top3 or success,
        "success_top5": top5 or top3 or success,
        "pb_chem_valid_top1": chem,
        "pb_chem_valid_top5_any": chem,
        "top1_rmsd": 1.0 if success else 4.0,
        "top1_candidate_id": "c1",
        "top1_score": -1.0,
        "top1_pb_fails": [] if chem else ["minimum_distance_to_protein"],
        "top1_pb_failure_categories": [] if chem else ["distance"],
        "pb_failure_categories_top5_poses": [] if chem else ["distance"],
        "pose_results": [],
        "top_pose_scores": top_pose_scores
        or [{"rank": 1, "candidate_id": "c1", "score": -1.0}],
        "post_relax": post_relax,
        "gbsa_rerank": gbsa or _gbsa(),
    }


def _synthetic_cases() -> list[dict]:
    return [
        {"case_id": "c1", "pdb_id": "C1", "cohort": "casf85", "source_group": None},
        {"case_id": "c2", "pdb_id": "C2", "cohort": "posebusters120", "source_group": None},
        {"case_id": "c3", "pdb_id": "C3", "cohort": "pb_unseen", "source_group": None},
        {
            "case_id": "c4",
            "pdb_id": "C4",
            "cohort": "sealed_r3",
            "source_group": wa.SOURCE_C_GROUP,
        },
        {
            "case_id": "c5",
            "pdb_id": "C5",
            "cohort": "sealed_r3",
            "source_group": "sealed_r3_sourceA_unused_posebusters",
        },
    ]


def _synthetic_outcomes() -> dict[str, dict]:
    scores_a0 = [{"rank": 1, "candidate_id": "c1", "score": -1.0}]
    post_a2 = _compact_relax = wa._compact_post_relax(_post_relax_summary())
    return {
        "c1": {
            "case_id": "c1",
            "configs": {
                "A0": _config(success=True, chem=True, wall=1.0),
                "A1": _config(success=True, chem=True, wall=1.1, guided_ms=2.0),
                "A2": _config(
                    success=True,
                    chem=True,
                    wall=1.2,
                    post_ms=5.0,
                    top_pose_scores=scores_a0,
                    post_relax=post_a2,
                    gbsa=_gbsa(success=True, chem=True),
                ),
                "A3": _config(
                    success=True,
                    chem=True,
                    wall=1.3,
                    guided_ms=2.0,
                    post_ms=5.0,
                    top_pose_scores=scores_a0,
                    post_relax=post_a2,
                ),
            },
        },
        "c2": {
            "case_id": "c2",
            "configs": {
                "A0": _config(success=False, chem=False, wall=2.0),
                "A1": _config(success=True, chem=True, wall=2.1, guided_ms=4.0),
                "A2": _config(
                    success=False,
                    chem=False,
                    wall=2.2,
                    post_ms=7.0,
                    top_pose_scores=scores_a0,
                    post_relax=post_a2,
                ),
                "A3": _config(
                    success=True,
                    chem=True,
                    wall=2.3,
                    guided_ms=4.0,
                    post_ms=7.0,
                    top_pose_scores=scores_a0,
                    post_relax=post_a2,
                ),
            },
        },
        "c3": {
            "case_id": "c3",
            "configs": {
                "A0": _config(success=False, chem=True, wall=3.0),
                "A1": _config(success=False, chem=True, wall=3.1, guided_ms=1.0),
                "A2": _config(
                    status="failed",
                    success=False,
                    chem=False,
                    wall=0.5,
                    post_ms=0.0,
                    post_relax=None,
                ),
                "A3": _config(
                    success=False,
                    chem=True,
                    wall=3.3,
                    guided_ms=1.0,
                    post_ms=3.0,
                    post_relax=post_a2,
                ),
            },
        },
        "c4": {
            "case_id": "c4",
            "configs": {
                "A0": _config(success=False, chem=True, wall=1.5),
                "A1": _config(success=True, chem=True, wall=1.6, guided_ms=2.5),
                "A2": _config(
                    success=False,
                    chem=True,
                    wall=1.7,
                    post_ms=4.0,
                    top_pose_scores=scores_a0,
                    post_relax=post_a2,
                ),
                "A3": _config(
                    success=True,
                    chem=True,
                    wall=1.8,
                    guided_ms=2.5,
                    post_ms=4.0,
                    top_pose_scores=scores_a0,
                    post_relax=post_a2,
                ),
            },
        },
        "c5": {
            "case_id": "c5",
            "configs": {
                "A0": _config(success=True, chem=True, wall=1.8),
                "A1": _config(success=True, chem=True, wall=1.9, guided_ms=1.5),
                "A2": _config(
                    success=True,
                    chem=True,
                    wall=2.0,
                    post_ms=6.0,
                    top_pose_scores=scores_a0,
                    post_relax=post_a2,
                    gbsa=_gbsa(success=True, chem=True, changed=True, rmsd=0.5),
                ),
                "A3": _config(
                    success=True,
                    chem=True,
                    wall=2.1,
                    guided_ms=1.5,
                    post_ms=6.0,
                    top_pose_scores=scores_a0,
                    post_relax=post_a2,
                ),
            },
        },
    }


def test_runner_config_and_zero_torch_import() -> None:
    assert wa.CONFIG_NAMES == ("A0", "A1", "A2", "A3")
    assert wa.CONFIG_OVERRIDES["A0"] == {}
    assert wa.CONFIG_OVERRIDES["A1"] == {"guided_seeds": True}
    assert wa.CONFIG_OVERRIDES["A2"] == {"post_relax": True}
    assert wa.CONFIG_OVERRIDES["A3"] == {
        "guided_seeds": True,
        "post_relax": True,
    }
    assert wa.EVAL_CONFIG == {
        "top_k": 5,
        "refine": True,
        "scorer_version": "v2",
        "search_engine": "ils",
        "ils_exhaustiveness": 16,
        "ils_mc_steps": 0,
        "ils_n_polish": 32,
        "ils_thread_count": 4,
        "ils_grid_spacing": 0.30,
        "rescorer_r2_enabled": True,
        "rescorer_r2_model": "default",
        "rescorer_r3_model": "r35",
    }
    probe = textwrap.dedent(
        """
        import sys
        sys.modules["torch"] = None
        import benchmarks.docking_search_v2.wave4_ablation as w
        assert sys.modules.get("torch") is None
        assert "tools" not in sys.modules
        print(w.SCHEMA_ID)
        """
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == wa.SCHEMA_ID


def test_mcnemar_exact_and_errors() -> None:
    first = [True] * 10 + [False] * 12 + [True] * 5 + [False] * 3
    second = [False] * 10 + [True] * 12 + [True] * 5 + [False] * 3
    result = wa.mcnemar_exact_test(first, second)
    assert result["discordant_first_only"] == 10
    assert result["discordant_second_only"] == 12
    assert result["p_value"] == pytest.approx(0.8318119049072266, rel=1e-12)
    reverse = wa.mcnemar_exact_test(second, first)
    assert reverse["p_value"] == pytest.approx(result["p_value"])
    assert reverse["discordant_first_only"] == 12
    assert wa.mcnemar_exact_test([], [])["p_value"] == 1.0
    zero = wa.mcnemar_exact_test([False] * 5, [True] * 5)
    assert zero["discordant_first_only"] == 0
    assert zero["discordant_second_only"] == 5
    assert zero["p_value"] == pytest.approx(0.0625)
    assert wa.mcnemar_exact_test([True, True], [True, True])["p_value"] == 1.0
    with pytest.raises(ValueError):
        wa.mcnemar_exact_test([True], [True, False])


def test_pose_metrics_topk_pb_categories_and_gbsa_rerank() -> None:
    fails = [
        "tetrahedral_chirality",
        "bond_lengths",
        "internal_steric_clash",
        "volume_overlap_with_protein",
        "minimum_distance_to_protein",
        "aromatic_ring_flatness",
        "double_bond_flatness",
        "internal_energy",
        "sanitization",
    ]
    assert wa.categorize_pb_failure("tetrahedral_chirality") == "stereochemistry"
    assert wa.categorize_pb_failure("double_bond_stereochemistry") == "stereochemistry"
    assert wa.categorize_pb_failure("bond_lengths") == "bond_lengths"
    assert wa.categorize_pb_failure("internal_steric_clash") == "steric_clash"
    assert wa.categorize_pb_failure("minimum_distance_to_protein") == "distance"
    assert wa.categorize_pb_failure("volume_overlap_with_protein") == "volume_overlap"
    assert wa.failure_categories(fails) == sorted(
        {
            "stereochemistry",
            "bond_lengths",
            "steric_clash",
            "volume_overlap",
            "distance",
            "flatness",
            "internal_energy",
            "chemical_sanity",
        }
    )
    poses = [
        wa.pose_result(
            rank=1,
            candidate_id="p1",
            score=-1.0,
            rmsd=4.0,
            pb_chem_valid=True,
            pb_fails=[],
        ),
        wa.pose_result(
            rank=2,
            candidate_id="p2",
            score=-2.0,
            rmsd=1.5,
            pb_chem_valid=True,
            pb_fails=[],
        ),
        wa.pose_result(
            rank=3,
            candidate_id="p3",
            score=-3.0,
            rmsd=1.0,
            pb_chem_valid=False,
            pb_fails=["bond_lengths"],
        ),
        wa.pose_result(
            rank=4,
            candidate_id="p4",
            score=-4.0,
            rmsd=8.0,
            pb_chem_valid=True,
            pb_fails=[],
        ),
        wa.pose_result(
            rank=5,
            candidate_id="p5",
            score=-5.0,
            rmsd=7.0,
            pb_chem_valid=True,
            pb_fails=[],
        ),
    ]
    summary = wa.summarize_pose_results(poses)
    assert summary["success_top1"] is False
    assert summary["success_top3"] is True
    assert summary["success_top5"] is True
    assert summary["pb_chem_valid_top1"] is True
    assert summary["pb_chem_valid_top5_any"] is True
    assert summary["top1_rmsd"] == 4.0
    only_rank3 = [
        wa.pose_result(
            rank=1, candidate_id="x1", score=-1, rmsd=4, pb_chem_valid=True, pb_fails=[]
        ),
        wa.pose_result(
            rank=2, candidate_id="x2", score=-2, rmsd=5, pb_chem_valid=True, pb_fails=[]
        ),
        wa.pose_result(
            rank=3, candidate_id="x3", score=-3, rmsd=1.0, pb_chem_valid=True, pb_fails=[]
        ),
    ]
    s3 = wa.summarize_pose_results(only_rank3)
    assert s3["success_top1"] is False
    assert s3["success_top3"] is True
    assert wa.select_gbsa_rerank([], []) == wa.select_gbsa_rerank(
        [], []
    )
    rerank = wa.select_gbsa_rerank(poses, [-5.0, -8.0, -7.0, -1.0, -2.0])
    assert rerank["post_hoc_diagnostic"] is True
    assert rerank["does_not_change_product_scores"] is True
    assert rerank["available"] is True
    assert rerank["selected_rank"] == 2
    assert rerank["selected_candidate_id"] == "p2"
    assert rerank["selection_changed_vs_product_top1"] is True
    assert rerank["top1_pb_valid_and_le2"] is True
    assert rerank["selected_weighted_gb_energy"] == pytest.approx(0.05 * -8.0)
    assert wa.select_gbsa_rerank(poses, [-5.0, -8.0])["available"] is False


def test_aggregate_rates_mcnemar_deltas_timing_post_relax_and_rerank() -> None:
    cases = _synthetic_cases()
    outcomes = _synthetic_outcomes()
    smina = {
        "c1": {"success": True, "pb_chem_valid": True, "top1_rmsd": 0.9, "elapsed_sec": 2.0},
        "c2": {"success": False, "pb_chem_valid": False, "top1_rmsd": 4.0, "elapsed_sec": 2.2},
        "c3": {"success": False, "pb_chem_valid": True, "top1_rmsd": 3.9, "elapsed_sec": 2.4},
        "c4": {"success": False, "pb_chem_valid": True, "top1_rmsd": 3.0, "elapsed_sec": 2.1},
        "c5": {"success": False, "pb_chem_valid": True, "top1_rmsd": 2.5, "elapsed_sec": 2.3},
    }
    report = wa.aggregate_outcomes(
        cases,
        outcomes,
        smina_by_case=smina,
        smina_provenance={"source": "synthetic"},
        generated_at_utc="2026-01-01T00:00:00Z",
    )
    assert report["claim_safe"] is False
    assert report["calibrated"] is False
    assert report["scientifically_validated"] is False
    assert report["completed_case_count"] == 5
    assert report["missing_case_count"] == 0
    assert report["cohorts"]["All-485"]["n_cases"] == 5
    assert report["cohorts"]["Source C-87"]["n_cases"] == 1
    assert report["cohorts"]["Drug-like-398"]["n_cases"] == 4
    assert report["cohorts"]["CASF-85"]["n_cases"] == 1
    # A0 vs A1 on all 5: c2 and c4 are A1-only, no A0-only => p=0.5.
    comp = report["cohorts"]["All-485"]["mcnemar"]["A1_vs_A0"]
    assert comp["discordant_first_only"] == 2
    assert comp["discordant_second_only"] == 0
    assert comp["p_value"] == pytest.approx(0.5)
    # A0 vs smina: c5 A0-only => p=1.0.
    sm = report["cohorts"]["All-485"]["mcnemar"]["A0_vs_smina"]
    assert sm["discordant_first_only"] == 1
    assert sm["discordant_second_only"] == 0
    assert sm["p_value"] == pytest.approx(1.0)
    a0_block = report["cohorts"]["All-485"]["configs"]["A0"]["success_top1"]
    assert a0_block["success"] == 2
    assert a0_block["n"] == 5
    assert a0_block["rate"] == pytest.approx(0.4)
    assert a0_block["pct"] == pytest.approx(40.0)
    a1 = report["cohorts"]["All-485"]["configs"]["A1"]
    assert a1["success_top1"]["success"] == 4
    assert a1["deltas_vs_A0"]["success_top1"]["delta_count"] == 2
    assert a1["deltas_vs_A0"]["success_top1"]["delta_pp"] == pytest.approx(40.0)
    assert a1["delta_vs_smina"]["success_top1"]["delta_pp"] == pytest.approx(60.0)
    # A2 has one failed case; ITT denominator still 5.
    a2 = report["cohorts"]["All-485"]["configs"]["A2"]
    assert a2["n_ok"] == 4
    assert a2["n_failed"] == 1
    assert a2["success_top1"]["n"] == 5
    assert a2["success_top1"]["success"] == 2
    assert a2["coordinate_only_conservation"]["product_scores_and_ranking_unchanged"] is True
    assert a2["post_relax"]["enabled"] is True
    assert a2["post_relax"]["cases_with_metadata"] == 4
    assert a2["post_relax"]["accepted_poses_total"] == 4
    assert a2["post_relax"]["pb_validity_preserved_cases"] == 4
    assert a2["post_relax"]["pose_energy_delta"]["mean"] == pytest.approx(-0.2)
    assert a2["gbsa_rerank"]["available_cases"] == 4
    assert a2["gbsa_rerank"]["top1_success"]["success"] == 2
    assert a2["gbsa_rerank"]["selection_changed_vs_product_top1_cases"] == 1
    assert a2["timing"]["wall_sec"]["n"] == 4
    assert a2["timing"]["wall_sec"]["mean"] == pytest.approx(
        (1.2 + 2.2 + 1.7 + 2.0) / 4
    )
    assert a2["timing"]["wall_sec"]["median"] == pytest.approx((1.7 + 2.0) / 2)
    # A3 compares to A1 conservation.
    a3 = report["cohorts"]["All-485"]["configs"]["A3"]
    assert a3["coordinate_only_conservation"]["baseline_config"] == "A1"
    # Markdown contains tables and honest boundary.
    markdown = wa._markdown_for_report(report)
    assert "All-485" in markdown
    assert "claim_safe" in markdown
    assert "post-hoc" in markdown.lower()
    # Report must be JSON serializable.
    encoded = json.dumps(report, allow_nan=False, sort_keys=True)
    assert json.loads(encoded)["schema_id"] == wa.SCHEMA_ID


def test_aggregate_missing_cases_are_itt_failures_and_compact_payload() -> None:
    cases = _synthetic_cases()
    outcomes = _synthetic_outcomes()
    del outcomes["c3"]
    report = wa.aggregate_outcomes(cases, outcomes)
    assert report["missing_case_count"] == 1
    assert report["completed_case_count"] == 4
    assert report["cohorts"]["All-485"]["configs"]["A0"]["success_top1"]["n"] == 5
    compact = wa._compact_outcomes_payload(cases, outcomes)
    assert compact["case_count"] == 4
    assert compact["claim_safe"] is False
    assert compact["rows"][0]["configs"]["A0"]["status"] == "ok"
    assert compact["rows"][0]["configs"]["A2"]["gbsa_rerank"][
        "post_hoc_diagnostic"
    ] is True
    # Malformed trailing line is tolerated for resume safety.
    path = Path("/tmp") / "wave4_test_outcomes_tmp.jsonl"
    try:
        path.write_text('{"case_id":"x","configs":{}}\nnot-json\n')
        loaded = wa._load_outcomes_jsonl(path)
        assert "x" in loaded
    finally:
        path.unlink(missing_ok=True)
