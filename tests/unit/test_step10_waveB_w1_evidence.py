"""Evidence invariants for Wave 10B w1 reports (CASF/LIT/archive/training/metal)."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "benchmarks" / "docking_search_v2" / "evidence"


def test_r4_report_schema_archive_and_training() -> None:
    report = json.loads((EVIDENCE / "step10_waveB_r4_pose_vs_report.json").read_text(encoding="utf-8"))
    for flag in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    ):
        assert report[flag] is False
    arch = report["data_archive"]
    assert arch["casf2016"]["fetched_pdb_count"] == 260
    assert arch["casf2016"]["total_covered_count"] == 285
    assert arch["casf2016"]["missing_count"] == 0
    assert arch["lit_pcba"]["n_core5_ok"] == 5
    assert arch["lit_pcba"]["n_targets_ok"] == 10
    assert arch["persistent_total_gib"] < 3.0
    tr = report["training_manifest"]
    assert tr["weights_json"]["sha256"]
    assert tr["module"]["sha256"]
    assert tr["schema_summary"]["n_features"] == 35
    assert tr["schema_summary"]["pose_head"]["members"] == 3
    assert tr["schema_summary"]["vs_affinity_head"]["members"] == 3
    assert tr["schema_summary"]["vs_affinity_head"]["top_level_pkd_fields_present"] == []
    assert tr["schema_summary"]["vs_affinity_head"]["member_pkd_scale_bias"] == [
        [1.0, 0.0], [1.0, 0.0], [1.0, 0.0]
    ]
    assert report["schema_alignment_fix"]["status"] == "FIXED"
    assert report["schema_alignment_fix"]["top_level_pkd_fields_present"] == []
    assert report["schema_alignment_fix"]["metric_numbers_changed"] is False
    # Live file hashes recorded in report must match actual committed files.
    import hashlib

    weights_path = ROOT / "betelgeuze_engine_v2" / "docking" / "rescorer_r4_pose_vs.json"
    module_path = ROOT / "betelgeuze_engine_v2" / "docking" / "rescorer_r4_pose_vs.py"
    assert tr["weights_json"]["sha256"] == hashlib.sha256(weights_path.read_bytes()).hexdigest()
    assert tr["module"]["sha256"] == hashlib.sha256(module_path.read_bytes()).hexdigest()
    assert (
        report["schema_alignment_fix"]["new_weights_json_sha256"]
        == tr["weights_json"]["sha256"]
    )
    assert (
        report["schema_alignment_fix"]["new_runtime_module_sha256"]
        == tr["module"]["sha256"]
    )
    assert tr["anti_leakage"]["train_overlap_with_excluded_union"] == []
    assert tr["anti_leakage"]["sealed_r4_or_r5_read_or_used"] is False
    assert tr["anti_leakage"]["train_cases_used"] >= 3700
    assert tr["pose_metrics"]["ensemble_val"]["n"] == 511
    assert tr["val_baselines"]["B0_top1_acc"]["top1_acc"] < 0.36
    assert tr["val_baselines"]["R3.5_top1_acc"]["top1_acc"] > 0.37


def test_n25_diagnosis_invariants() -> None:
    report = json.loads((EVIDENCE / "step10_waveB_r4_pose_vs_report.json").read_text(encoding="utf-8"))
    d = report["n25_gap_diagnosis"]
    assert d["budgets"]["e4_p8"]["n_ok"] == 25
    assert d["budgets"]["e16_p32"]["n_ok"] == 25
    assert d["budgets"]["e4_p8"]["arms"]["R3.5-MC-B0"]["top1_success"] == 11
    assert d["budgets"]["e16_p32"]["arms"]["R3.5-MC-B0"]["top1_success"] == 14
    assert d["smina"]["top1_success"] == 20
    assert d["diagnosis"]["e16_p32"]["r35_fail_search_pool_no_top5_success"] == 7
    assert d["diagnosis"]["e16_p32"]["r35_fail_ranking_top5_has_success"] == 4
    assert "dominant cause" in d["conclusion"]


def test_casf2016_and_r4_pose_gate_invariants() -> None:
    report = json.loads((EVIDENCE / "step10_waveB_r4_pose_vs_report.json").read_text(encoding="utf-8"))
    c = report["casf2016_scoring_ranking"]
    assert c["n_ok"] == 283
    assert sorted(c["failed_ids"]) == ["3kwa", "4ea2"]
    assert c["scoring_power"]["B0"]["n"] == 283
    assert c["scoring_power"]["R4-PoseVS"]["n"] == 283
    assert c["scoring_power"]["R4-PoseVS"]["pearson_r_binding_strength_vs_affinity"] > 0.5
    assert c["ranking_power"]["n_groups_ge5"] >= 50
    pg = report["r4_pose_gate"]
    assert pg["cases_expected"] == {"CASF-85": 85, "Source C-87": 87, "Sealed-R3-nonC-93": 93}
    assert pg["cohorts"]["CASF-85"]["n_ok"] == 82
    assert pg["cohorts"]["Source C-87"]["n_ok"] == 87
    assert pg["cohorts"]["Sealed-R3-nonC-93"]["n_ok"] == 93
    assert pg["cohorts"]["Drug-like-partial-178"]["n_ok"] == 175
    assert pg["cohorts"]["Drug-like-partial-178"]["arms"]["R4-PoseVS"]["success"] >= pg["cohorts"]["Drug-like-partial-178"]["arms"]["R3.5-MC-B0"]["success"]
    assert pg["cohorts"]["All-local-265"]["arms"]["R4-PoseVS"]["pb_chem_valid_top1"] == 262
    assert len(pg["failures"]) == 3


def test_lit_r4_metrics_and_metal_v2_parity() -> None:
    report = json.loads((EVIDENCE / "step10_waveB_r4_pose_vs_report.json").read_text(encoding="utf-8"))
    lit = report["r4_lit_pcba"]
    assert lit["esr1_full"]["n_total"] == 4980
    assert lit["esr1_full"]["n_scored"] == 4979
    assert lit["esr1_full"]["n_failed"] == 1
    assert lit["esr1_full"]["methods"]["R4_VS_rank_score"]["n_total"] == 4980
    assert lit["esr1_full"]["methods"]["R4_VS_rank_score"]["active_prevalence"] == 100 / 4980
    assert lit["core5_paired"]["per_target"]["TP53"]["n_total"] == 99
    assert lit["core5_paired"]["per_target"]["ESR1_ant"]["n_total"] == 120
    assert lit["core5_paired"]["per_target"]["ESR1_ant"]["active_prevalence"] == 100 / 120
    assert lit["esr1_paired_smina"]["smina_metrics"]["n_total"] == 200
    metal = json.loads((EVIDENCE / "step10_waveB_metal_v2_ab.json").read_text(encoding="utf-8"))
    assert metal["coverage"]["selected_cases"] == 32
    assert metal["coverage"]["paired_cases"] == 31
    assert metal["paired"]["pb_chem_valid_top1_zero_regressions_gate"] is False
    assert metal["paired"]["pb_chem_valid_top1_regressions"] == 3
    assert metal["default_off_parity"]["max_abs_delta_total_score"] == 0.0
    assert metal["default_off_parity"]["bit_exact_gate_pass"] is True
    assert metal["native_module_used"]["is_early_metal_v2_site"] is True
