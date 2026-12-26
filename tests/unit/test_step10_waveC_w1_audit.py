"""Step 10 Wave 10C Phase A w1 audit policy unit tests (pure, zero-Torch)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks" / "docking_search_v2"))
import step10_waveC_w1_audit as audit  # noqa: E402


def _record(**overrides):
    base = {
        "record_id": "r0",
        "value": "5.0",
        "assay_type": "Kd",
        "pH": 7.4,
        "temp_c": 25.0,
        "buffer": "HEPES",
        "cohort_role": "calibration_candidate",
        "duplicate_key": "k0",
    }
    base.update(overrides)
    return base


def _synthetic_affinity_records():
    return [
        _record(record_id="r1", value="5.0", duplicate_key="l1"),
        _record(record_id="r2", value="5.4", duplicate_key="l1"),
        _record(record_id="r3", value="4.0", duplicate_key="l2"),
        _record(record_id="r4", value="7.0", duplicate_key="l2"),
        _record(record_id="r5", assay_type="Ki", value="6.0", duplicate_key="l3"),
        _record(record_id="r6", assay_type="IC50", value="6.0", duplicate_key="l4"),
        _record(record_id="r7", value=">7.0", duplicate_key="l5"),
        _record(record_id="r8", value="nan", duplicate_key="l6"),
        _record(record_id="r9", value="", duplicate_key="l7"),
        _record(record_id="r10", pH=None, duplicate_key="l8"),
        _record(
            record_id="r11",
            pH=5.0,
            temp_c=40.0,
            buffer="",
            duplicate_key="l9",
        ),
        _record(record_id="r12", assay_type="unknown", value="5.0", duplicate_key="l10"),
    ]


def test_cohort_status_schema_and_reclassification_rules():
    expected = {
        "Cluster-Val": "development_model_selection",
        "CASF-85": "regression_evaluation",
        "Sealed-R3": "regression_evaluation",
        "Sealed-R4-Drug": "historical_holdout_reassessment",
        "CASF-2016": "public_benchmark",
        "Sealed-R5": "independent_validation_blocked",
    }
    assert dict(audit.REQUIRED_COHORT_STATUSES) == expected
    audit.validate_cohort_status_schema(expected)
    cluster = audit.classify_cohort("Cluster-Val")
    assert cluster["status"] == "development_model_selection"
    assert cluster["allowed_uses"]["model_selection"] is True
    assert cluster["allowed_uses"]["training"] is False
    assert cluster["allowed_uses"]["independent_validation"] is False
    assert audit.classify_cohort("CASF-85")["status"] == "regression_evaluation"
    assert audit.classify_cohort("Sealed-R3")["status"] == "regression_evaluation"
    casf = audit.classify_cohort("CASF-2016")
    assert casf["status"] == "public_benchmark" and casf["n"] == 285
    assert casf["allowed_uses"]["reporting"] is True
    assert casf["allowed_uses"]["independent_validation"] is False
    sealed_r4 = audit.classify_cohort("Sealed-R4-Drug")
    assert sealed_r4["status"] == "historical_holdout_reassessment"
    assert sealed_r4["allowed_uses"]["independent_validation"] is False
    assert sealed_r4["allowed_uses"]["historical_reassessment"] is True
    assert "62/120" in sealed_r4["rationale"]
    assert "0.00813" in sealed_r4["rationale"]
    sealed_r5 = audit.classify_cohort("Sealed-R5")
    assert sealed_r5["status"] == "independent_validation_blocked"
    assert all(v is False for v in sealed_r5["allowed_uses"].values())
    with pytest.raises(KeyError):
        audit.classify_cohort("Unknown-Cohort")
    bad = dict(expected, **{"Sealed-R4-Drug": "independent_validation"})
    with pytest.raises(ValueError, match="invalid status"):
        audit.validate_cohort_status_schema(bad)
    missing = dict(expected)
    del missing["Sealed-R5"]
    with pytest.raises(ValueError, match="missing required cohort"):
        audit.validate_cohort_status_schema(missing)


def test_g6_independent_generalization_blocked_without_untouched_cohort():
    statuses = dict(audit.REQUIRED_COHORT_STATUSES)
    g6 = audit.evaluate_g6(statuses, untouched_locked_cohorts=())
    assert g6["G6_verdict"] == "BLOCKED / NOT_RUN"
    assert g6["sealed_r4_drug_is_independent_validation"] is False
    assert g6["sealed_r5_manifest_locally_accessible"] is False
    assert g6["independent_generalization_status"] == "BLOCKED / NOT_RUN"
    ready = audit.evaluate_g6(statuses, untouched_locked_cohorts=["Synthetic-R5"])
    assert ready["G6_verdict"] == "READY"


def test_overlap_checker_set_intersection_checksums_and_fail_closed_manifests():
    report = audit.compute_overlap_report(
        {
            "A": ["1abc", "2abc", "3abc"],
            "B": ["2abc", "4abc"],
            "C": ["5abc"],
        }
    )
    assert report["cohort_counts"] == {"A": 3, "B": 2, "C": 1}
    assert report["pairwise_counts"]["A"]["B"] == 1
    assert report["pairwise_counts"]["B"]["A"] == 1
    assert report["pairwise_counts"]["B"]["C"] == 0
    assert report["pairwise_counts"]["A"]["A"] == 3
    assert report["total_unordered_pairs"] == 3
    assert report["all_disjoint"] is False
    assert len(report["nonzero_pairs"]) == 1
    pair = report["nonzero_pairs"][0]
    assert {pair["cohort_a"], pair["cohort_b"]} == {"A", "B"}
    assert pair["ids"] == ["2abc"] and pair["count"] == 1
    assert report["cohort_id_checksums_sha256_newline"]["C"] == audit.sha256_text(
        "5abc\n"
    )
    with pytest.raises(ValueError, match="unexpected cohort overlaps"):
        audit.assert_no_unexpected_overlaps(report)
    audit.assert_no_unexpected_overlaps(
        report, allowed_pairs=[("A", "B")], expected_none=False
    )
    with pytest.raises(ValueError, match="duplicate IDs"):
        audit.validate_id_sets({"A": ["1abc", "1abc"]})
    with pytest.raises(ValueError, match="empty"):
        audit.validate_id_sets({"A": []})
    with pytest.raises(ValueError, match="invalid PDB ID"):
        audit.validate_id_sets({"A": ["bad!"]})

    valid = {
        "total": 2,
        "cases": [{"pdb_id": "1abc"}, {"pdb_id": "2ABC"}],
    }
    assert audit.validate_manifest_pdb_ids(valid, source_label="valid") == [
        "1abc",
        "2abc",
    ]
    bad_cases = [
        None,
        [],
        {"cases": []},
        {"cases": [{"pdb_id": "1abc"}, {"pdb_id": "1abc"}], "total": 2},
        {"cases": [{"pdb_id": "1abc"}, {"pdb_id": "2abc"}], "total": 3},
        {"cases": [{"pdb_id": "1abc"}, {"pdb_id": "bad"}]},
        {"cases": [{"pdb_id": "1abc"}, "2abc"]},
        {"cases": [{"pdb_id": "1abc"}, {"foo": "2abc"}]},
    ]
    for manifest in bad_cases:
        with pytest.raises(ValueError):
            audit.validate_manifest_pdb_ids(manifest, source_label="bad")


def test_kd_ki_separation_rules_prohibit_pooling():
    assert audit.normalize_assay_type("Kd") == "Kd"
    assert audit.normalize_assay_type("K_d") == "Kd"
    assert audit.normalize_assay_type("ki") == "Ki"
    assert audit.normalize_assay_type("IC50") == "IC50"
    assert audit.normalize_assay_type("") == "unknown"
    assert audit.normalize_assay_type("EC50") == "unknown"
    assert audit.validate_affinity_assay_pool(
        [{"assay_type": "Kd"}, {"assay_type": "K_d"}], assay_type="Kd"
    ) == 2
    assert audit.validate_affinity_assay_pool(
        [{"assay_type": "Ki"}], assay_type="Ki"
    ) == 1
    for rows, assay in (
        ([{"assay_type": "Kd"}, {"assay_type": "Ki"}], "Kd"),
        ([{"assay_type": "Kd"}, {"assay_type": "IC50"}], "Kd"),
        ([{"assay_type": "Kd"}, {"assay_type": "unknown"}], "Kd"),
        ([{"assay_type": "Kd"}], "IC50"),
        ([], "Kd"),
    ):
        with pytest.raises(ValueError):
            audit.validate_affinity_assay_pool(rows, assay_type=assay)
    assert audit.AFFINITY_CALIBRATION_POLICY["kd_ki_pooling_prohibited"] is True
    assert audit.AFFINITY_CALIBRATION_POLICY["separate_assay_pools"] is True


def test_censored_nonfinite_missing_and_duplicate_filter_counts():
    for raw, status, op in (
        (">7.0", "censored", ">"),
        ("<3.0", "censored", "<"),
        (">=6.0", "censored", ">="),
        ("<=4.0", "censored", "<="),
        ("~5.0", "censored", "~"),
        ("≈5.0", "censored", "≈"),
        ("nan", "nonfinite", None),
        ("inf", "nonfinite", None),
        ("", "missing", None),
        (None, "missing", None),
        ("abc", "unparseable", None),
        ("5.25", "numeric", None),
    ):
        parsed = audit.parse_affinity_value(raw)
        assert parsed["status"] == status
        assert parsed["operator"] == op
        if status == "numeric":
            assert parsed["value"] == pytest.approx(5.25)
    result = audit.evaluate_affinity_pool(_synthetic_affinity_records())
    assert result["total_records"] == 12
    assert result["assay_type_counts"] == {"Kd": 9, "Ki": 1, "IC50": 1, "unknown": 1}
    assert result["value_status_counts"] == {
        "numeric": 9,
        "censored": 1,
        "nonfinite": 1,
        "missing": 1,
        "unparseable": 0,
    }
    assert result["censored_operator_counts"] == {">": 1}
    assert result["metadata_field_availability"] == {
        "pH": {"present": 11, "missing": 1},
        "temp_c": {"present": 12, "missing": 0},
        "buffer": {"present": 11, "missing": 1},
    }
    assert result["condition_status_counts"] == {
        "complete": 10,
        "missing": 2,
        "out_of_range": 1,
    }
    assert result["duplicate_groups_detected"] == 2
    assert result["duplicate_groups_conflict"] == 1
    assert result["duplicate_conflict_records"] == 2
    assert result["duplicate_extra_records_collapsed"] == 1
    rc = result["reason_counts"]
    assert rc["value_censored"] == 1
    assert rc["value_nonfinite"] == 1
    assert rc["value_missing"] == 1
    assert rc["value_not_numeric_total"] == 3
    assert rc["assay_type_ic50"] == 1
    assert rc["assay_type_unknown_or_missing"] == 1
    assert rc["assay_type_not_kd_ki"] == 2
    assert rc["missing_condition_metadata"] == 2
    assert rc["condition_out_of_range"] == 1
    assert rc["duplicate_conflict_records"] == 2
    assert rc["cohort_role_excluded"] == 0
    assert result["sequential_funnel"] == {
        "total_records": 12,
        "after_value_numeric": 9,
        "after_assay_type_kd_ki": 7,
        "after_conditions_complete": 5,
        "after_duplicate_conflict_removed": 3,
        "after_cohort_role_eligible_input_records": 3,
        "eligible_input_records": 3,
        "eligible_aggregated_records": 2,
    }
    aggs = {tuple(a["input_record_ids"]): a for a in result["eligible_aggregates"]}
    assert aggs[("r1", "r2")]["value"] == pytest.approx(5.2)  # median 5.0/5.4
    assert aggs[("r5",)]["value"] == pytest.approx(6.0)
    assert ("r3", "r4") not in aggs  # conflict group fully excluded


def test_fail_closed_surrogate_ban_and_g4_verdicts():
    assert (
        audit.assert_experimental_qualification(
            {
                "source_kind": "experimental_affinity",
                "assay_type": "Kd",
                "label_name": "pKd",
            }
        )
        is None
    )
    assert (
        audit.assert_experimental_qualification(
            {
                "source_kind": "experimental_affinity",
                "assay_type": "Ki",
                "label_name": "pKi",
            }
        )
        is None
    )
    surrogate_inputs = [
        {"source_kind": "docking_surrogate", "assay_type": "Kd", "label_name": "pKd"},
        {
            "source_kind": "experimental_affinity",
            "assay_type": "Kd",
            "label_name": "-e_v040",
        },
        {
            "source_kind": "experimental_affinity",
            "assay_type": "Kd",
            "label_name": "pKd",
            "target_kind": "docking_energy",
        },
        {
            "source_kind": "experimental_affinity",
            "assay_type": "Kd",
            "label_name": "pKd",
            "surrogate_flag": True,
        },
        {"source_kind": "experimental_affinity", "assay_type": "IC50", "label_name": "pIC50"},
        {"source_kind": "experimental_affinity", "assay_type": "unknown", "label_name": "pKd"},
        {"assay_type": "Kd", "label_name": "pKd"},
        "not-a-mapping",
    ]
    for bad in surrogate_inputs:
        with pytest.raises(audit.SurrogateQualificationError):
            audit.assert_experimental_qualification(bad)  # type: ignore[arg-type]

    g4 = audit.evaluate_g4_verdict(
        commercial_clean_non_casf_dataset_present=False,
        license_cleared=False,
        assay_kd_ki_separated=False,
        conditions_metadata_complete=False,
        leakage_clear=True,
        qualified_records_count=0,
        missing_prerequisites=["no commercial-clean non-CASF experimental affinity dataset locally"],
        failed_criteria=["qualified_kd_ki_records=0"],
    )
    assert g4["G4_verdict"] == "BLOCKED" and g4["pass"] is False
    assert g4["surrogate_fallback_allowed"] is False
    assert g4["fallback_to_e_v040_surrogate_prohibited"] is True
    failed = audit.evaluate_g4_verdict(
        commercial_clean_non_casf_dataset_present=True,
        license_cleared=False,
        assay_kd_ki_separated=True,
        conditions_metadata_complete=True,
        leakage_clear=True,
        qualified_records_count=100,
    )
    assert failed["G4_verdict"] == "FAIL"
    passed = audit.evaluate_g4_verdict(
        commercial_clean_non_casf_dataset_present=True,
        license_cleared=True,
        assay_kd_ki_separated=True,
        conditions_metadata_complete=True,
        leakage_clear=True,
        qualified_records_count=100,
    )
    assert passed["G4_verdict"] == "PASS" and passed["pass"] is True


def test_phase_b_four_axis_criteria_and_lit_table_separation_contract():
    crit = audit.PHASE_B_CRITERIA
    assert set(crit) >= {
        "pose",
        "affinity_calibration",
        "lit_pcba_vs",
        "independent_generalization",
    }
    pose = crit["pose"]
    assert pose["noninferiority_vs_R3_5"]["margin_pp"] == 3.0
    assert "discordant" in pose["noninferiority_vs_R3_5"]["per_case_discordant_regression_audit"]
    assert pose["superiority_vs_smina"]["alpha"] == 0.05
    assert pose["posebusters_chemical_validity"]["threshold"] == "PB Chem-Valid top-1 rate >= 0.99 on every reported cohort (ITT)"
    assert pose["independent_generalization"]["minimum_N"] == 100
    aff = crit["affinity_calibration"]
    assert "RMSE_const" in aff["rmse_baseline"]["formula"]
    assert "RMSE_const" in aff["rmse_baseline"]["improvement_criterion"]
    assert aff["expected_calibration_error"]["bins"] == 10
    assert "ECE = sum" in aff["expected_calibration_error"]["formula"]
    assert aff["expected_calibration_error"]["threshold"] == "ECE <= 0.50 pKd units on the independent evaluation split, separately for Kd and Ki; N >= 200 per assay type"
    assert aff["prediction_interval_90"]["tolerance"] == "coverage in [0.85, 0.95] (nominal 0.90 +/- 0.05), minimum N >= 200; calibration/conformal scaling fit only on calibration split and frozen before evaluation"
    assert aff["failure_case_handling"]["itt_failure_error"] == 5.0
    vs = crit["lit_pcba_vs"]
    assert len(vs["table_separation"]) == 3
    assert "Full 10/10 Uncapped" in vs["table_separation"][0]
    assert "Bounded Subset" in vs["table_separation"][1]
    assert "Paired smina Subset" in vs["table_separation"][2]
    for col in ("n_total", "n_scored", "n_failed", "failure_rate", "active_prevalence"):
        assert col in vs["required_columns"]
    assert "10/10" in vs["full_completion_criterion"]
    assert crit["all_claim_flags"] == audit.ALL_CLAIM_FLAGS
    assert all(v is False for v in audit.ALL_CLAIM_FLAGS.values())


def test_zero_torch_runtime_import():
    probe = (
        "import sys; sys.modules['torch'] = None; "
        "sys.path.insert(0, r'"
        + str(ROOT / "benchmarks" / "docking_search_v2")
        + "'); "
        "import step10_waveC_w1_audit as a; "
        "assert a.classify_cohort('Sealed-R4-Drug')['status'] == "
        "'historical_holdout_reassessment'; "
        "print('zero_torch_ok')"
    )
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "zero_torch_ok"


def test_committed_evidence_schema_and_bindings_when_present():
    data_path = ROOT / "benchmarks/docking_search_v2/evidence/step10_waveC_w1_data_qualification.json"
    eval_path = ROOT / "benchmarks/docking_search_v2/evidence/step10_waveC_w1_eval_audit.json"
    if not (data_path.is_file() and eval_path.is_file()):
        return
    data = json.loads(data_path.read_text(encoding="utf-8"))
    ev = json.loads(eval_path.read_text(encoding="utf-8"))
    assert data["schema_id"] == audit.DATA_QUAL_SCHEMA
    assert ev["schema_id"] == audit.EVAL_AUDIT_SCHEMA
    for doc in (data, ev):
        assert doc["claim_flags"] == audit.ALL_CLAIM_FLAGS
        assert doc["base_sha"] == audit.BASE_SHA
        assert len(doc["worker_sha"]) == 40
        assert doc["no_training_no_weight_edits_no_sealed_evaluation"][
            "model_training_performed"
        ] is False
        assert doc["no_training_no_weight_edits_no_sealed_evaluation"][
            "weights_or_model_files_modified"
        ] is False
        assert doc["no_training_no_weight_edits_no_sealed_evaluation"][
            "sealed_cohort_model_scoring_or_evaluation_performed"
        ] is False
    assert data["g4_verdict"]["G4_verdict"] == "BLOCKED"
    assert data["g4_verdict"]["surrogate_fallback_allowed"] is False
    leakage = data["zero_leakage_overlap_audit"]
    assert leakage["all_required_eval_sealed_lit_vs_training_disjoint"] is True
    assert leakage["unexpected_overlap_count"] == 0
    assert leakage["cohorts"]["R3.5-training-4229"]["count"] == 4229
    assert leakage["cohorts"]["Sealed-R4-Drug"]["count"] == 120
    cond = data["experimental_conditions_duplicates_censored_counts"]["CASF-2016"]
    assert cond["counts"]["total_records"] == 285
    assert cond["counts"]["condition_status_counts"]["complete"] == 0
    assert cond["exactness_note"]
    assert ev["g6_verdict"]["G6_verdict"] == "BLOCKED / NOT_RUN"
    assert ev["g6_verdict"]["sealed_r4_drug_is_independent_validation"] is False
    statuses = {
        row["cohort"]: row["status"] for row in ev["cohort_reclassification"]
    }
    for name, status in audit.REQUIRED_COHORT_STATUSES.items():
        assert statuses[name] == status
    assert ev["no_training_no_weight_edits_no_sealed_evaluation"][
        "new_model_evaluation_performed"
    ] is False
    tables = ev["lit_pcba_table_separation_and_completion"]["current_tables"]
    assert tables["Table_A_Full_10_of_10_Uncapped"]["targets_completed_full_uncapped"] == 1
    assert tables["Table_A_Full_10_of_10_Uncapped"]["pooled_median"] is None
    assert tables["Table_B_Bounded_Subset"]["pooled_median"] is None
