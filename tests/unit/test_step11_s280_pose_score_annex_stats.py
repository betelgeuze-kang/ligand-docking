"""Regression tests for pose_score annex stats and budget primitives.

Stage 2.8.1 remediation coverage for S280-ASTRA-04/05/06 plus Stage 2.8.0
baseline invariants. Pure stdlib test logic (pytest runner only).
"""
from __future__ import annotations

from fractions import Fraction
from itertools import product
from pathlib import Path

import pytest

try:
    from betelgeuze_app import pose_score_annex_stats as stats
except ImportError:
    import pose_score_annex_stats as stats


def brute_force_sign_flip(diffs):
    n = len(diffs)
    total = one_num = two_num = 0
    observed = sum(diffs)
    for signs in product((-1, 1), repeat=n):
        s = sum(sign * d for sign, d in zip(signs, diffs))
        total += 1
        if s >= observed:
            one_num += 1
        if abs(s) >= abs(observed):
            two_num += 1
    assert total == 2 ** n
    return Fraction(one_num, total), Fraction(two_num, total)


def test_constants_and_direction():
    assert stats.SCORE_DIRECTION == "lower_is_better"
    assert stats.ANNEX_POSE_SCORE_SEED_SET_V1 == (20260101, 20260102, 20260103, 20260104, 20260105)
    assert stats.PATH_A_LOCK1_150 == {"path": "PATH_A_LOCK1_150", "clusters": 150,
                                      "max_r4_candidate_evaluations": 24000,
                                      "max_shared_batch_calls": 750}
    assert stats.PATH_B_UNSEALED_101 == {"path": "PATH_B_UNSEALED_101", "clusters": 101,
                                         "max_r4_candidate_evaluations": 16160,
                                         "max_shared_batch_calls": 505}
    assert stats.RESIDUAL_ONLY_ADDITIONAL_R4_CALLS == 0
    assert stats.ALL_STRUCTURE_SENSITIVITY_BUDGET_STATUS == "SEPARATE_BUDGET_REQUIRED"


@pytest.mark.parametrize("func,args", [
    (stats.exact_paired_sign_flip_dp, ([1, 0, -1],)),
    (stats.evaluate_annex_hypothesis_family, ([1, 0, -1],)),
    (stats.aggregate_cluster_outcomes, ({"baseline_top5": {"c1": "SUCCESS"},
                                         "pose_score_top5": {"c1": "SUCCESS"}},)),
])
def test_higher_is_better_rejected_immediately(func, args):
    with pytest.raises(stats.AnnexStatsError) as ei:
        func(*args, score_direction="higher_is_better")
    assert ei.value.code == stats.INVALID_SCORE_DIRECTION
    assert "higher_is_better" in str(ei.value)
    with pytest.raises(stats.AnnexStatsError) as ei2:
        stats.require_score_direction("higher_is_better")
    assert ei2.value.code == stats.INVALID_SCORE_DIRECTION


@pytest.mark.parametrize("diffs", [
    [1, 1, -1, 0], [2, 0, 0, -1, 1], [1, 2, 3, -4], [1, 0, -1, 0, 1, 1, -1, 0],
    [0, 0, 0, 0], [3, -2, 0, 1, -1],
])
def test_exact_dp_matches_bruteforce_n4_to_8(diffs):
    dp = stats.exact_paired_sign_flip_dp(diffs)
    b1, b2 = brute_force_sign_flip(diffs)
    assert dp["method"] == "exact_integer_dp_sign_flip"
    assert dp["monte_carlo_used"] is False
    assert dp["total_sign_patterns"] == 2 ** len(diffs)
    assert dp["p_value_one_sided"] == float(b1)
    assert dp["p_value_two_sided"] == float(b2)
    assert abs(dp["p_value_one_sided"] - float(b1)) == 0.0
    assert abs(dp["p_value_two_sided"] - float(b2)) == 0.0
    assert dp["one_sided_numerator"] * b1.denominator == b1.numerator * dp["one_sided_denominator"]
    assert dp["two_sided_numerator"] * b2.denominator == b2.numerator * dp["two_sided_denominator"]
    assert dp["zero_difference_count"] == sum(1 for d in diffs if d == 0)
    assert "zero_contributes_0" in dp["zero_difference_handling"]


def test_fraction_and_scale_exact_integer_dp():
    raw = [Fraction(1, 2), Fraction(-1, 2), Fraction(0), Fraction(1, 1), Fraction(1, 2)]
    dp = stats.exact_paired_sign_flip_dp(raw, scale=2)
    ints = [1, -1, 0, 2, 1]
    b1, b2 = brute_force_sign_flip(ints)
    assert dp["differences_integer"] == ints and dp["scale"] == 2
    assert dp["p_value_one_sided"] == float(b1)
    assert dp["p_value_two_sided"] == float(b2)
    float_dp = stats.exact_paired_sign_flip_dp([0.1, -0.1, 0.2, 0.0], scale=10)
    assert float_dp["differences_integer"] == [1, -1, 2, 0]
    assert float_dp["p_value_two_sided"] == 0.75


@pytest.mark.parametrize("bad", [
    [1, float("nan")], [1, float("inf")], [True, 1], [None, 1], ["1", 2],
])
def test_bad_differences_rejected(bad):
    with pytest.raises(stats.AnnexStatsError) as ei:
        stats.exact_paired_sign_flip_dp(bad)
    assert ei.value.code == stats.INVALID_PAIRED_DIFFERENCE


def test_scale_validation_and_empty_rejected():
    with pytest.raises(stats.AnnexStatsError):
        stats.exact_paired_sign_flip_dp([1, 2], scale=0)
    with pytest.raises(stats.AnnexStatsError):
        stats.exact_paired_sign_flip_dp([1.5], scale=1)
    with pytest.raises(stats.AnnexStatsError):
        stats.exact_paired_sign_flip_dp([])


# --- S280-ASTRA-04: frozen confirmatory contract ---

def test_astra04_empty_primary_not_testable_no_fabricated_values():
    res = stats.evaluate_annex_hypothesis_family(
        [], secondary_differences={"sec_a": [1, 1, 1, 1],
                                   "ANNEX_SEC_TOP1": [1, 1, 1, 1]},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert res["status"] == "NOT_TESTABLE"
    assert res["primary_outcome"] == "UNKNOWN"
    assert res["primary_p_value"] is None
    assert res["primary_mean_delta"] is None
    assert res["primary_rejected"] is False
    assert res["primary_gate_passed"] is False
    assert res["confirmatory_claim_allowed"] is False
    assert res["confirmatory_gate_checks"]["alpha_frozen_0_05"] is True
    assert all(v is False for k, v in res["confirmatory_gate_checks"].items()
               if k != "alpha_frozen_0_05")
    assert res["primary_contrast"]["test"] is None
    assert res["hierarchical_fixed_sequence"]["secondary_gate_run"] is False
    for metric in ("sec_a", "ANNEX_SEC_TOP1"):
        entry = res["secondary_tests"][metric]
        assert entry["status"] == "NOT_TESTED_NO_PRIMARY_DATA"
        assert entry["p_value_two_sided"] is None
        assert entry["p_value_one_sided"] is None
        assert entry["holm_adjusted_p"] is None
        assert entry["test"] is None
        assert entry["rejected_at_alpha"] is False
    assert all(v is False for v in res["claim_flags"].values())
    assert res["authorized_independent_evaluation_units"] == 0


def test_astra04_min_cluster_floor_validation():
    with pytest.raises(stats.AnnexStatsError) as ei:
        stats.evaluate_annex_hypothesis_family([1] * 100, min_confirmatory_clusters=99,
                                               path="PATH_A_LOCK1_150",
                                               path_a_activation_approved=True)
    assert ei.value.code == stats.MIN_CONFIRMATORY_CLUSTERS_BELOW_FROZEN_FLOOR
    with pytest.raises(stats.AnnexStatsError):
        stats.evaluate_annex_hypothesis_family([1] * 100, min_confirmatory_clusters=True)
    res = stats.evaluate_annex_hypothesis_family(
        [1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=True,
        min_confirmatory_clusters=101)
    assert res["primary_gate_passed"] is False
    assert res["confirmatory_gate_checks"]["min_clusters_ge_100"] is False
    assert res["confirmatory_claim_allowed"] is False


def test_astra04_all_confirmatory_gates_and_strict_p():
    ok = stats.evaluate_annex_hypothesis_family(
        [1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert ok["primary_gate_passed"] is True
    assert ok["primary_rejected"] is True
    assert ok["primary_outcome"] == "REJECTED"
    assert ok["confirmatory_claim_allowed"] is True
    assert ok["primary_mean_delta"] == 1.0
    assert ok["primary_p_value"] < 0.05
    checks = ok["confirmatory_gate_checks"]
    assert set(checks) == {"path_a_approved", "two_sided", "delta_gt_zero", "p_lt_alpha",
                           "partial_with_failures_false", "min_clusters_ge_100",
                           "alpha_frozen_0_05"}
    assert all(checks.values())
    # strict p < alpha: n=100 with [1,1]+zeros gives two-sided p = 0.5 -> p_lt_alpha false
    tie = stats.evaluate_annex_hypothesis_family(
        [1, 1] + [0] * 98, path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert tie["primary_p_value_two_sided"] == 0.5
    assert tie["confirmatory_gate_checks"]["p_lt_alpha"] is False
    assert tie["confirmatory_claim_allowed"] is False
    # delta <= 0 with tiny two-sided p never passes
    neg = stats.evaluate_annex_hypothesis_family(
        [-1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert neg["primary_mean_delta"] == -1.0
    assert neg["confirmatory_gate_checks"]["delta_gt_zero"] is False
    assert neg["primary_gate_passed"] is False
    assert neg["confirmatory_claim_allowed"] is False
    # one-sided alternative cannot yield confirmatory claim
    one = stats.evaluate_annex_hypothesis_family(
        [1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=True,
        primary_alternative="one-sided")
    assert one["confirmatory_gate_checks"]["two_sided"] is False
    assert one["primary_gate_passed"] is False
    assert one["confirmatory_claim_allowed"] is False
    # path approval required
    unapproved = stats.evaluate_annex_hypothesis_family(
        [1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=False)
    assert unapproved["confirmatory_gate_checks"]["path_a_approved"] is False
    assert unapproved["confirmatory_claim_allowed"] is False
    # path B never confirmatory even with tiny p and apparent approval
    path_b = stats.evaluate_annex_hypothesis_family(
        [1] * 100, path="PATH_B_UNSEALED_101", path_a_activation_approved=True)
    assert path_b["diagnostic_only"] is True
    assert path_b["primary_gate_passed"] is False
    assert path_b["confirmatory_claim_allowed"] is False
    assert path_b["primary_p_value"] < 0.05
    # partial_with_failures blocks
    partial = stats.evaluate_annex_hypothesis_family(
        [1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=True,
        partial_with_failures=True)
    assert partial["confirmatory_gate_checks"]["partial_with_failures_false"] is False
    assert partial["primary_outcome"] == "UNKNOWN"
    assert partial["primary_gate_passed"] is False
    assert partial["confirmatory_claim_allowed"] is False
    # fewer than 100 clusters blocks
    few = stats.evaluate_annex_hypothesis_family(
        [1] * 99, path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert few["confirmatory_gate_checks"]["min_clusters_ge_100"] is False
    assert few["primary_gate_passed"] is False
    assert few["confirmatory_claim_allowed"] is False


def test_astra04_secondary_holm_only_after_confirmatory_primary_and_strict():
    primary = [1] * 100
    passed = stats.evaluate_annex_hypothesis_family(
        primary, secondary_differences={"ANNEX_SEC_TOP1": [1] * 100,
                                        "sec_a": [1] * 8,
                                        "sec_neg": [-1] * 8},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert passed["hierarchical_fixed_sequence"]["secondary_gate_run"] is True
    sec_top1 = passed["secondary_tests"]["ANNEX_SEC_TOP1"]
    assert sec_top1["status"] == "EXPLORATORY_ONLY_UNLESS_SEPARATELY_APPROVED"
    assert sec_top1["included_in_holm_confirmatory_family"] is False
    sec_a = passed["secondary_tests"]["sec_a"]
    assert sec_a["status"] == "REJECTED" and sec_a["rejected_at_alpha"] is True
    assert sec_a["holm_adjusted_p"] < 0.05 and sec_a["delta_gt_zero"] is True
    sec_neg = passed["secondary_tests"]["sec_neg"]
    assert sec_neg["holm_adjusted_p"] < 0.05
    assert sec_neg["delta_gt_zero"] is False
    assert sec_neg["rejected_at_alpha"] is False
    assert sec_neg["status"] == "NOT_REJECTED"
    # primary fails -> no secondary Holm gate even if secondary tiny p
    failed = stats.evaluate_annex_hypothesis_family(
        [1] * 99, secondary_differences={"sec_a": [1] * 100},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert failed["primary_gate_passed"] is False
    assert failed["hierarchical_fixed_sequence"]["secondary_gate_run"] is False
    assert failed["secondary_tests"]["sec_a"]["status"] == "NOT_TESTED_PRIMARY_GATE_NOT_REJECTED"
    assert failed["secondary_tests"]["sec_a"]["holm_adjusted_p"] is None
    assert failed["confirmatory_claim_allowed"] is False
    # sec_top1 separately approved is included and can be rejected
    approved_sec1 = stats.evaluate_annex_hypothesis_family(
        primary, secondary_differences={"ANNEX_SEC_TOP1": [1] * 100},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True,
        sec_top1_separately_approved=True)
    assert approved_sec1["secondary_tests"]["ANNEX_SEC_TOP1"]["included_in_holm_confirmatory_family"] is True
    assert approved_sec1["secondary_tests"]["ANNEX_SEC_TOP1"]["status"] == "REJECTED"
    assert approved_sec1["sec_top1_status"] == "SEPARATELY_APPROVED_SECONDARY_ONLY"
    # strict adjusted_p < alpha: with 2 candidates p=0.05 adjusted=0.10 > 0.05
    strict_sec = stats.evaluate_annex_hypothesis_family(
        primary, secondary_differences={"s1": [1] * 4, "s2": [1, 0, 0, 0]},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    s1 = strict_sec["secondary_tests"]["s1"]
    assert s1["raw_p"] == 0.125 and s1["holm_adjusted_p"] == 0.25
    assert s1["adjusted_p_lt_alpha"] is False and s1["status"] == "NOT_REJECTED"


# --- S280-ASTRA-05: R-02 3-tier and R-03 numerical separation ---

def test_astra05_failure_tier1_precedence_and_tiers():
    raw = {
        "pose_score_top5": {
            "c_invalid_gate": {"validity_gate_passed": False, "v": 5, "r4_error": True,
                               "coverage_complete": True, "success": True},
            "c_v_zero": {"validity_gate_passed": True, "valid_count": 0, "r4_error": True,
                         "coverage_complete": False, "success": False},
            "c_r4_error": {"validity_gate_passed": True, "v": 5, "r4_error": True,
                           "coverage_complete": True, "success": True},
            "c_incomplete": {"validity_gate_passed": True, "v": 5, "r4_error": False,
                             "coverage_complete": False, "success": True},
            "c_unknown_status": {"validity_gate_passed": True, "v": 5, "r4_error": False,
                                 "coverage_complete": True, "status": "UNKNOWN"},
            "c_success": {"validity_gate_passed": True, "v": 5, "r4_error": False,
                          "coverage_complete": True, "success": True},
            "c_failure": {"validity_gate_passed": True, "v": 5, "r4_error": False,
                          "coverage_complete": True, "success": False},
            "c_pre_success": "SUCCESS",
            "c_pre_failure": "FAILURE",
            "c_pre_unknown": "UNKNOWN",
        }
    }
    res = stats.aggregate_cluster_outcomes(raw, path="PATH_B_UNSEALED_101")
    units = res["raw_state_table"]["pose_score_top5"]["unit_classifications"]
    assert (units["c_invalid_gate"]["outcome"], units["c_invalid_gate"]["r02_tier"]) == ("FAILURE", stats.TIER1)
    assert (units["c_v_zero"]["outcome"], units["c_v_zero"]["r02_tier"]) == ("FAILURE", stats.TIER1)
    assert (units["c_r4_error"]["outcome"], units["c_r4_error"]["r02_tier"]) == ("UNKNOWN", stats.TIER2)
    assert (units["c_incomplete"]["outcome"], units["c_incomplete"]["r02_tier"]) == ("UNKNOWN", stats.TIER2)
    assert (units["c_unknown_status"]["outcome"], units["c_unknown_status"]["r02_tier"]) == ("UNKNOWN", stats.TIER2)
    assert (units["c_success"]["outcome"], units["c_success"]["r02_tier"]) == ("SUCCESS", stats.TIER3)
    assert (units["c_failure"]["outcome"], units["c_failure"]["r02_tier"]) == ("FAILURE", stats.TIER3)
    assert units["c_pre_success"]["outcome"] == "SUCCESS"
    assert units["c_pre_failure"]["outcome"] == "FAILURE"
    assert units["c_pre_unknown"]["outcome"] == "UNKNOWN"
    raw_tab = res["raw_state_table"]["pose_score_top5"]
    assert raw_tab["success_count"] == 2 and raw_tab["failure_count"] == 4
    assert raw_tab["unknown_count"] == 4 and raw_tab["total_count"] == 10
    assert raw_tab["r02_tier_counts"] == {stats.TIER1: 2, stats.TIER2: 4, stats.TIER3: 4}
    # original raw records preserved verbatim
    assert res["raw_outcome_state"]["pose_score_top5"]["c_invalid_gate"]["v"] == 5
    assert res["unknown_imputed_as_zero_in_primary"] is False


def test_astra05_three_tables_numerically_separated():
    rows = {
        "baseline_top5": {
            "c1": {"validity_gate_passed": True, "v": 4, "r4_error": False,
                   "coverage_complete": True, "success": False},
            "c2": {"validity_gate_passed": True, "v": 4, "r4_error": False,
                   "coverage_complete": True, "success": False},
            "c3": {"validity_gate_passed": True, "v": 4, "r4_error": False,
                   "coverage_complete": True, "success": True},
            "c4": {"validity_gate_passed": True, "v": 4, "r4_error": False,
                   "coverage_complete": True, "success": False},
        },
        "pose_score_top5": {
            "c1": {"validity_gate_passed": True, "v": 4, "r4_error": False,
                   "coverage_complete": True, "success": True},
            "c2": {"validity_gate_passed": True, "v": 4, "r4_error": False,
                   "coverage_complete": True, "success": True},
            "c3": {"validity_gate_passed": True, "v": 4, "r4_error": True,
                   "coverage_complete": True, "success": True},
            "c4": {"validity_gate_passed": True, "valid_count": 0, "r4_error": True,
                   "coverage_complete": False, "success": True},
        },
    }
    res = stats.aggregate_cluster_outcomes(rows, path="PATH_B_UNSEALED_101")
    raw_tab = res["raw_state_table"]["pose_score_top5"]
    prim = res["primary_table"]["pose_score_top5"]
    cons = res["conservative_diagnostic_table"]
    assert raw_tab["counts"] == {"SUCCESS": 2, "FAILURE": 1, "UNKNOWN": 1}
    assert raw_tab["r02_tier_counts"] == {stats.TIER1: 1, stats.TIER2: 1, stats.TIER3: 2}
    assert prim["evaluable_count"] == 3
    assert prim["primary_success_rate"] == 2 / 3
    assert prim["unknown_count"] == 1 and prim["total_count"] == 4
    assert prim["partial_with_failures"] is True
    assert prim["confirmatory_blocked"] is True
    assert prim["unknown_imputed_as_zero_in_primary"] is False
    assert cons["diagnostic_only"] is True and cons["never_used_for_primary_claim"] is True
    cv = cons["per_variant"]["pose_score_top5"]
    assert cv["total_count"] == 4 and cv["conservative_success_rate"] == 2 / 4
    assert cv["mapping"] == "UNKNOWN -> non_success (0)"
    assert prim["primary_success_rate"] > cv["conservative_success_rate"]
    # all-equivalent UNKNOWN-only evaluable denominator empty => primary rate None
    only_unknown = stats.aggregate_cluster_outcomes(
        {"pose_score_top5": {"c1": "UNKNOWN", "c2": "UNKNOWN"}})
    assert only_unknown["primary_table"]["pose_score_top5"]["evaluable_count"] == 0
    assert only_unknown["primary_table"]["pose_score_top5"]["primary_success_rate"] is None
    assert only_unknown["conservative_diagnostic_table"]["per_variant"]["pose_score_top5"]["conservative_success_rate"] == 0.0
    # 100 complete evaluable units passes evaluable floor, unless any unknown
    full = {f"c{i:03d}": {"validity_gate_passed": True, "v": 5, "top_k": 5,
                          "r4_error": False, "coverage_complete": True,
                          "success": (i % 2 == 0)} for i in range(100)}
    p100 = stats.aggregate_cluster_outcomes({"pose_score_top5": full})["primary_table"]["pose_score_top5"]
    assert p100["evaluable_count"] == 100 and p100["confirmatory_blocked"] is False
    p99 = stats.aggregate_cluster_outcomes(
        {"pose_score_top5": {f"c{i}": "SUCCESS" for i in range(99)}})
    assert p99["primary_table"]["pose_score_top5"]["evaluable_count"] == 99
    assert p99["primary_table"]["pose_score_top5"]["confirmatory_blocked"] is True


# --- S280-ASTRA-06: shared-response budget accounting ---

def test_astra06_budget_ceiling_cannot_exceed_frozen_limits():
    for path, caps in [("PATH_A_LOCK1_150", (24000, 750, 150)),
                       ("PATH_B_UNSEALED_101", (16160, 505, 101))]:
        kw_names = ("max_r4_candidate_evaluations", "max_shared_batch_calls", "max_clusters")
        for name, ceiling in zip(kw_names, caps):
            ok = stats.AnnexBudgetTracker(path, **{name: ceiling})
            assert getattr(ok, name) == ceiling
            with pytest.raises(stats.AnnexStatsError) as ei:
                stats.AnnexBudgetTracker(path, **{name: ceiling + 1})
            assert ei.value.code == stats.BUDGET_CEILING_EXCEEDS_FROZEN_LIMIT
            assert isinstance(ei.value, stats.BudgetExceededError)
        lower = stats.AnnexBudgetTracker(path, max_r4_candidate_evaluations=1,
                                         max_shared_batch_calls=1, max_clusters=1)
        assert lower.max_r4_candidate_evaluations == 1


def test_astra06_same_cluster_seed_multiple_arms_shared_response():
    bt = stats.AnnexBudgetTracker("PATH_B_UNSEALED_101")
    key_args = ("c1", 20260101, 32, 32)
    rb = bt.record_baseline(*key_args)
    assert rb["baseline_top5"] is True and rb["r4_call_count"] == 0 and rb["shared_batch_calls"] == 0
    assert ("c1", 20260101) not in bt.issued_shared_responses
    ri = bt.record_execution(*key_args, arm="pose_score_top5")
    assert ri["r4_call_count"] == 32 and ri["shared_batch_calls"] == 1
    assert bt.issued_shared_responses[("c1", 20260101)] == {
        "m": 32, "v": 32, "issuer_arm": "pose_score_top5"}
    rr = bt.record_execution(*key_args, arm="pose_score_top5_reused", reused_arm=True)
    assert rr["r4_call_count"] == 0 and rr["shared_batch_calls"] == 0
    assert bt.r4_candidate_evaluations_used == 32
    assert bt.shared_batch_calls_used == 1
    assert len(bt.clusters) == 1 and bt.initial_execution_count == 1
    assert bt.baseline_execution_count == 1 and bt.reused_execution_count == 1
    assert len(bt.recorded_keys) == 3
    assert bt.summary()["issued_shared_responses_count"] == 1
    # baseline via arm string only
    bt2 = stats.AnnexBudgetTracker("PATH_A_LOCK1_150")
    assert bt2.record_execution("c2", 20260102, 10, 7, arm="baseline_top5")["baseline_top5"] is True
    # duplicate arm triple rejected
    bt3 = stats.AnnexBudgetTracker("PATH_B_UNSEALED_101")
    bt3.record_execution("c1", 20260101, 32, 32, arm="pose_score_top5")
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt3.record_execution("c1", 20260101, 32, 32, arm="pose_score_top5")
    assert ei.value.code == stats.DUPLICATE_CLUSTER_SEED_ARM
    # duplicate shared issuance via a different initial arm without reused_arm
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt3.record_execution("c1", 20260101, 32, 32, arm="other_initial_arm")
    assert ei.value.code == stats.DUPLICATE_SHARED_RESPONSE_ISSUANCE


def test_astra06_reuse_and_residual_only_rules():
    # reuse without initial response fails
    bt = stats.AnnexBudgetTracker("PATH_A_LOCK1_150")
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt.record_execution("c1", 20260101, 32, 10, arm="reused", reused_arm=True)
    assert ei.value.code == stats.REUSE_WITHOUT_INITIAL_RESPONSE
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt.record_residual_only("c2", 20260101, 32, 5)
    assert ei.value.code == stats.REUSE_WITHOUT_INITIAL_RESPONSE
    # residual_only with v==0 may exist without initial response
    rz = bt.record_residual_only("c3", 20260101, 32, 0)
    assert rz["r4_call_count"] == 0 and rz["shared_batch_calls"] == 0
    # initial response then residual/reserved reuse must match (m,v)
    bt.record_execution("c4", 20260101, 32, 10, arm="pose_score_top5")
    rr = bt.record_residual_only("c4", 20260101, 32, 10)
    assert rr["r4_call_count"] == 0 and rr["shared_batch_calls"] == 0
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt.record_execution("c4", 20260101, 32, 9, arm="bad_reuse", reused_arm=True)
    assert ei.value.code == stats.SHARED_RESPONSE_DENOMINATOR_MISMATCH
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt.record_execution("c4", 20260101, 31, 10, arm="bad_reuse2", reused_arm=True)
    assert ei.value.code == stats.SHARED_RESPONSE_DENOMINATOR_MISMATCH
    bt.record_execution("c5", 20260101, 32, 10, arm="pose_score_top5")
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt.record_residual_only("c5", 20260101, 32, 9)
    assert ei.value.code == stats.SHARED_RESPONSE_DENOMINATOR_MISMATCH
    # denominator consistency across all arms including baseline
    bt2 = stats.AnnexBudgetTracker("PATH_A_LOCK1_150")
    bt2.record_baseline("c1", 20260101, 32, 32)
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt2.record_execution("c1", 20260101, 32, 31, arm="pose_score_top5")
    assert ei.value.code == stats.CLUSTER_SEED_DENOMINATOR_MISMATCH
    bt2.record_execution("c1", 20260101, 32, 32, arm="pose_score_top5")
    bt3 = stats.AnnexBudgetTracker("PATH_A_LOCK1_150")
    bt3.record_execution("c9", 20260101, 32, 32, arm="pose_score_top5")
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt3.record_baseline("c9", 20260101, 32, 31)
    assert ei.value.code == stats.CLUSTER_SEED_DENOMINATOR_MISMATCH
    # nonzero calls for zero-call arms rejected
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt2.record_residual_only("c2", 20260101, 32, 1, r4_call_count=1)
    assert ei.value.code == stats.STOP_RESIDUAL_ONLY_NONZERO_CALLS
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt2.record_execution("c2", 20260101, 32, 1, arm="reused", reused_arm=True,
                             shared_batch_calls=1)
    assert ei.value.code == stats.STOP_INVALID_ARM_ACCOUNTING
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt2.record_execution("c2", 20260101, 32, 1, arm="baseline_top5",
                             baseline_top5=True, r4_call_count=1)
    assert ei.value.code == stats.STOP_INVALID_ARM_ACCOUNTING


def test_astra06_existing_caps_counts_and_dev_cases():
    bt = stats.AnnexBudgetTracker("PATH_B_UNSEALED_101")
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt.record_execution("c1", 20260101, 33, 33)
    assert ei.value.code == stats.STOP_M_CAP_EXCEEDED
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt.record_execution("c1", 20260199, 32, 32)
    assert ei.value.code == stats.STOP_INVALID_SEED
    for bad in ["4PCI", "2NJ", "4pci", "cluster_2NJ_x"]:
        with pytest.raises(stats.AnnexStatsError) as ei:
            stats.AnnexBudgetTracker("PATH_B_UNSEALED_101").record_baseline(bad, 20260101, 32, 0)
        assert ei.value.code == stats.STOP_DEV_CASE_FORBIDDEN
    with pytest.raises(stats.AnnexStatsError) as ei:
        bt.record_execution("c1", 20260101, 32, 10, r4_call_count=9)
    assert ei.value.code == stats.STOP_INVALID_ARM_ACCOUNTING
    bt.record_execution("c1", 20260101, 32, 10)
    bt.record_residual_only("c1", 20260101, 32, 10)
    assert bt.r4_candidate_evaluations_used == 10 and bt.shared_batch_calls_used == 1
    # small custom caps trigger STOP_BUDGET_EXCEEDED
    small = stats.AnnexBudgetTracker("PATH_A_LOCK1_150", max_r4_candidate_evaluations=10,
                                     max_shared_batch_calls=0)
    small.record_baseline("c1", 20260101, 32, 32)
    small.record_execution("c1", 20260102, 32, 0)
    with pytest.raises(stats.AnnexStatsError) as ei:
        small.record_execution("c1", 20260103, 32, 1)
    assert ei.value.code == stats.STOP_BUDGET_EXCEEDED
    assert isinstance(ei.value, stats.BudgetExceededError)
    # unique cluster cap counts cluster ids, not arm records
    cb = stats.AnnexBudgetTracker("PATH_B_UNSEALED_101")
    for i in range(101):
        cid = f"cl{i:03d}"
        cb.record_baseline(cid, 20260101, 1, 1)
        cb.record_execution(cid, 20260101, 1, 1)
        cb.record_execution(cid, 20260101, 1, 1, arm="reused_arm", reused_arm=True)
    assert len(cb.clusters) == 101 and len(cb.executions) == 303
    with pytest.raises(stats.AnnexStatsError) as ei:
        cb.record_baseline("cl101", 20260101, 1, 1)
    assert ei.value.code == stats.STOP_CLUSTER_CAP_EXCEEDED
    with pytest.raises(stats.AnnexStatsError) as ei:
        stats.AnnexBudgetTracker("UNKNOWN_PATH")
    assert ei.value.code == stats.STOP_INVALID_PATH


def test_budget_tracker_summary_and_higher_is_better():
    bt = stats.AnnexBudgetTracker("PATH_A_LOCK1_150")
    s = bt.summary()
    assert s["path"] == "PATH_A_LOCK1_150"
    assert s["score_direction"] == "lower_is_better"
    assert s["max_r4_candidate_evaluations"] == 24000
    assert s["max_shared_batch_calls"] == 750
    assert s["all_structure_sensitivity_budget_status"] == "SEPARATE_BUDGET_REQUIRED"
    assert s["residual_only_additional_r4_calls"] == 0
    with pytest.raises(stats.AnnexStatsError) as ei:
        stats.AnnexBudgetTracker("PATH_A_LOCK1_150", score_direction="higher_is_better")
    assert ei.value.code == stats.INVALID_SCORE_DIRECTION


# --- Stage 2.8.0 baseline tests updated for new contracts ---

def test_aggregate_unknown_preserved_and_sensitivity_separate():
    outcomes = {
        "baseline_top5": {"c1": "SUCCESS", "c2": "NON_SUCCESS", "c3": "UNKNOWN", "c4": "SUCCESS"},
        "pose_score_top5": {"c1": "SUCCESS", "c2": "SUCCESS", "c3": "SUCCESS", "c4": "UNKNOWN"},
    }
    res = stats.aggregate_cluster_outcomes(outcomes, path="PATH_B_UNSEALED_101")
    assert res["raw_outcome_state_preserved"] is True
    assert res["raw_outcome_state"]["baseline_top5"]["c3"] == "UNKNOWN"
    assert res["raw_outcome_state"]["pose_score_top5"]["c4"] == "UNKNOWN"
    assert res["unknown_imputed_as_zero_in_primary"] is False
    pv = res["per_variant"]["pose_score_top5"]
    assert pv["raw_counts"] == {"SUCCESS": 3, "NON_SUCCESS": 0, "UNKNOWN": 1}
    assert pv["unknown_imputed_as_zero_in_primary"] is False
    assert pv["success_count"] == 3 and pv["unknown_count"] == 1
    assert pv["primary_success_rate"] == 1.0
    assert pv["conservative_success_rate"] == 3 / 4
    assert pv["p2_primary_claim_blocked_by_unknown"] is True
    assert res["total_unknown_count"] == 2
    assert res["p2_primary_confirmatory_claim_blocked"] is True
    assert res["confirmatory_claim_allowed"] is False
    assert res["primary_paired_differences"] == {"c1": 0, "c2": 1}
    assert res["primary_paired_complete_cluster_count"] == 2
    assert res["conservative_paired_differences"]["c3"] == 1
    assert res["conservative_paired_differences"]["c4"] == -1
    tab = res["conservative_diagnostic_table"]
    assert tab["table_name"] == "task4_conservative_sensitivity_unknown_as_nonsuccess_diagnostic_table"
    assert tab["mapping"] == "UNKNOWN -> non_success (0)"
    assert tab["diagnostic_only"] is True and tab["never_used_for_primary_claim"] is True
    assert tab["does_not_replace_primary_confirmatory_claim"] is True
    assert tab["per_variant"]["pose_score_top5"]["conservative_success_count" if False else "success_count"] == 3
    assert tab["per_variant"]["pose_score_top5"]["unknown_as_nonsuccess_count"] == 1
    assert tab["per_variant"]["baseline_top5"]["success_count"] == 2
    assert res["statistical_scope"] == "DIAGNOSTIC_ONLY_NO_CONFIRMATORY_CLAIM"
    assert res["path_b_diagnostic_only"] is True
    assert res["p_value_used_for_claim_prohibited_in_path_b"] is True
    assert res["sec_top1_status"] == "EXPLORATORY_ONLY_UNLESS_SEPARATELY_APPROVED"


def test_aggregate_path_a_confirmatory_requires_approval_complete_and_100():
    rows = {"baseline_top5": {f"c{i}": "NON_SUCCESS" for i in range(100)},
            "pose_score_top5": {f"c{i}": "SUCCESS" for i in range(100)}}
    res = stats.aggregate_cluster_outcomes(rows, path="PATH_A_LOCK1_150")
    assert res["fwer_conditional"] is True
    assert res["confirmatory_claim_allowed"] is False
    approved = stats.aggregate_cluster_outcomes(rows, path="PATH_A_LOCK1_150",
                                                path_a_activation_approved=True)
    assert approved["confirmatory_claim_allowed"] is False
    assert approved["confirmatory_claim_authority"] == "evaluate_annex_hypothesis_family_only"
    assert approved["confirmatory_test_eligible"] is True
    small = stats.aggregate_cluster_outcomes(
        {"baseline_top5": {"c1": "NON_SUCCESS", "c2": "NON_SUCCESS"},
         "pose_score_top5": {"c1": "SUCCESS", "c2": "SUCCESS"}},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert small["confirmatory_claim_allowed"] is False
    assert small["confirmatory_test_eligible"] is False
    with_unknown = stats.aggregate_cluster_outcomes(
        {"baseline_top5": {**{f"c{i}": "NON_SUCCESS" for i in range(100)}, "u": "UNKNOWN"},
         "pose_score_top5": {**{f"c{i}": "SUCCESS" for i in range(100)}, "u": "SUCCESS"}},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert with_unknown["confirmatory_claim_allowed"] is False
    assert with_unknown["confirmatory_test_eligible"] is False
    identical = stats.aggregate_cluster_outcomes(
        {"baseline_top5": {f"c{i}": "SUCCESS" for i in range(100)},
         "pose_score_top5": {f"c{i}": "SUCCESS" for i in range(100)}},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert identical["confirmatory_claim_allowed"] is False
    assert identical["confirmatory_test_eligible"] is True


def test_all_variants_normalization_orders():
    vmap = {"baseline_top5": {"c1": "SUCCESS", "c2": "NON_SUCCESS"},
            "pose_score_top5": {"c1": "SUCCESS", "c2": "SUCCESS"}}
    cmap = {"c1": {"baseline_top5": "SUCCESS", "pose_score_top5": "SUCCESS"},
            "c2": {"baseline_top5": "NON_SUCCESS", "pose_score_top5": "SUCCESS"}}
    recs = [{"variant_id": "baseline_top5", "cluster_id": "c1", "outcome": "SUCCESS"},
            {"variant_id": "baseline_top5", "cluster_id": "c2", "outcome": "NON_SUCCESS"},
            {"variant_id": "pose_score_top5", "cluster_id": "c1", "outcome": "SUCCESS"},
            {"variant_id": "pose_score_top5", "cluster_id": "c2", "outcome": "SUCCESS"}]
    a = stats.aggregate_cluster_outcomes(vmap)
    b = stats.aggregate_cluster_outcomes(cmap)
    c = stats.aggregate_cluster_outcomes(recs)
    expected = {"c1": 0, "c2": 1}
    assert a["primary_paired_differences"] == b["primary_paired_differences"] == c["primary_paired_differences"] == expected
    with pytest.raises(stats.AnnexStatsError) as ei:
        stats.aggregate_cluster_outcomes({"pose_score_top5": {"c1": "BOGUS"}})
    assert ei.value.code == stats.INVALID_OUTCOME


def test_gates_and_claim_flags_preserved():
    res = stats.evaluate_annex_hypothesis_family([1] * 100)
    assert res["gates"] == {"G4": "BLOCKED", "G6": "BLOCKED", "R4.1": "BLOCKED",
                            "G_POSE_DIAG": False, "lock1_sealing_allowed": False,
                            "locked_v1_exists": False, "vault_sealed": False,
                            "real_execution_authorized": False}
    assert all(v is False for v in res["claim_flags"].values())
    assert res["authorized_independent_evaluation_units"] == 0
    agg = stats.aggregate_cluster_outcomes({"pose_score_top5": {"c1": "SUCCESS"}})
    assert all(v is False for v in agg["claim_flags"].values())
    assert agg["authorized_independent_evaluation_units"] == 0


def test_no_local_absolute_paths_or_trailing_whitespace_in_module_and_test():
    for path in (Path(stats.__file__).resolve(), Path(__file__).resolve()):
        text = path.read_text(encoding="utf-8")
        bad_home = "/ho" + "me/"
        bad_owner = "betel" + "geuze"
        assert bad_home not in text
        assert (bad_home + bad_owner) not in text.lower()
        assert all(line == line.rstrip() for line in text.splitlines()), path.name


# --- S281-ASTRA-01: frozen alpha and aggregate authority ---

def test_s281_astra01_alpha_frozen_and_validation():
    # official confirmatory path rejects any non-0.05 alpha immediately
    for bad_alpha in (0.1, 0.06, 0.04, 0.5):
        with pytest.raises(stats.AnnexStatsError) as ei:
            stats.evaluate_annex_hypothesis_family(
                [1] * 100, path="PATH_A_LOCK1_150",
                path_a_activation_approved=True, alpha=bad_alpha)
        assert ei.value.code == stats.NON_FROZEN_CONFIRMATORY_ALPHA
    # non-approved Path A and Path B block alpha_frozen rather than raise
    for path in ("PATH_A_LOCK1_150", "PATH_B_UNSEALED_101"):
        for approved in ((False,) if path == "PATH_A_LOCK1_150" else (False, True)):
            res = stats.evaluate_annex_hypothesis_family(
                [1] * 100, path=path, path_a_activation_approved=approved, alpha=0.1)
            assert res["confirmatory_gate_checks"]["alpha_frozen_0_05"] is False
            assert res["primary_gate_passed"] is False
            assert res["confirmatory_claim_allowed"] is False
            assert res["alpha_frozen_0_05"] is False
    ok = stats.evaluate_annex_hypothesis_family(
        [1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=True,
        alpha=0.05)
    assert ok["confirmatory_gate_checks"]["alpha_frozen_0_05"] is True
    # invalid alpha values are rejected
    for bad in (True, False, 0, 1, -0.1, 1.1, float("nan"), float("inf"), "0.05", None):
        with pytest.raises(stats.AnnexStatsError):
            stats.evaluate_annex_hypothesis_family([1] * 100, alpha=bad)


def test_s281_astra01_aggregate_never_authorizes_claim():
    rows = {"baseline_top5": {f"c{i}": "SUCCESS" for i in range(100)},
            "pose_score_top5": {f"c{i}": "SUCCESS" for i in range(100)}}
    for approved in (False, True):
        res = stats.aggregate_cluster_outcomes(
            rows, path="PATH_A_LOCK1_150", path_a_activation_approved=approved)
        assert res["confirmatory_claim_allowed"] is False
        assert res["confirmatory_claim_authority"] == "evaluate_annex_hypothesis_family_only"
    approved = stats.aggregate_cluster_outcomes(
        rows, path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert approved["confirmatory_test_eligible"] is True
    assert approved["partial_with_failures"] is False
    assert approved["fail_closed_stop"] is False
    assert approved["evaluable_count"] == 100
    assert approved["r02_failure_reasons"] == []


# --- S281-ASTRA-02: R-02 four-condition propagation ---

def test_s281_astra02_trigger_a_no_valid_candidates():
    res = stats.aggregate_cluster_outcomes({
        "baseline_top5": {"c1": {"validity_gate_passed": True, "v": 5, "success": True}},
        "pose_score_top5": {"c1": {"validity_gate_passed": True, "v": 0,
                                   "r4_error": True, "success": False}},
    }, path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    unit = res["raw_state_table"]["pose_score_top5"]["unit_classifications"]["c1"]
    assert unit["outcome"] == "FAILURE" and unit["r02_tier"] == stats.TIER1
    assert unit["r02_failure_reasons"] == ["no_valid_candidates"]
    assert res["r02_failure_reasons"] == ["no_valid_candidates"]
    assert res["partial_with_failures"] is True
    assert res["confirmatory_test_eligible"] is False
    assert res["confirmatory_claim_allowed"] is False
    # validity_gate_passed=False with no v also forces no_valid_candidates
    res2 = stats.aggregate_cluster_outcomes({
        "pose_score_top5": {"c1": {"validity_gate_passed": False, "r4_error": True}}})
    assert res2["r02_failure_reasons"] == ["no_valid_candidates", "coverage_partial"]
    assert res2["partial_with_failures"] is True
    assert res2["raw_state_table"]["pose_score_top5"]["counts"]["FAILURE"] == 1


def test_s281_astra02_trigger_b_candidate_pool_shortfall():
    res = stats.aggregate_cluster_outcomes({
        "baseline_top5": {"c1": {"validity_gate_passed": True, "v": 5, "success": True}},
        "pose_score_top5": {"c1": {"validity_gate_passed": True, "v": 3, "top_k": 5,
                                   "eligible_count": 3, "coverage_complete": True,
                                   "r4_error": False, "success": True}},
    }, path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    unit = res["raw_state_table"]["pose_score_top5"]["unit_classifications"]["c1"]
    assert unit["r02_failure_reasons"] == ["candidate_pool_shortfall"]
    assert res["r02_failure_reasons"] == ["candidate_pool_shortfall"]
    assert res["partial_with_failures"] is True
    assert res["confirmatory_test_eligible"] is False
    assert res["primary_table"]["pose_score_top5"]["partial_with_failures"] is True
    # eligible_count defaults to v; v < top_k triggers shortfall; v == top_k is normal
    res2 = stats.aggregate_cluster_outcomes(
        {"pose_score_top5": {"c1": {"v": 4, "success": True}}})
    assert res2["r02_failure_reasons"] == ["candidate_pool_shortfall", "coverage_partial"]
    res3 = stats.aggregate_cluster_outcomes(
        {"pose_score_top5": {"c1": {"v": 5, "success": True}}})
    assert res3["r02_failure_reasons"] == ["coverage_partial"]
    assert res3["partial_with_failures"] is True
    res4 = stats.aggregate_cluster_outcomes(
        {"baseline_top5": {"c1": {"v": 5, "success": False}},
         "pose_score_top5": {"c1": {"v": 5, "success": True}}})
    assert res4["r02_failure_reasons"] == []
    assert res4["partial_with_failures"] is False


def test_s281_astra02_trigger_c_coverage_partial_unavailable():
    cases = [
        ({"validity_gate_passed": True, "v": 5, "r4_error": True,
          "coverage_complete": True, "success": True}, "coverage_partial"),
        ({"validity_gate_passed": True, "v": 5, "valid_r4_error": True,
          "coverage_complete": True, "success": True}, "coverage_partial"),
        ({"validity_gate_passed": True, "v": 5, "r4_error": False,
          "coverage_complete": False, "success": True}, "coverage_partial"),
        ({"validity_gate_passed": True, "v": 5, "coverage_status": "partial",
          "success": True}, "coverage_partial"),
        ({"validity_gate_passed": True, "v": 5, "coverage_status": "unavailable",
          "success": True}, "coverage_unavailable"),
        ({"validity_gate_passed": True, "v": 5, "r4_pose_score": float("nan"),
          "coverage_complete": True, "success": True}, "coverage_partial"),
        ("UNKNOWN", "coverage_partial"),
    ]
    for record, expected_reason in cases:
        res = stats.aggregate_cluster_outcomes({"pose_score_top5": {"c1": record}})
        unit = res["raw_state_table"]["pose_score_top5"]["unit_classifications"]["c1"]
        assert unit["outcome"] == "UNKNOWN" and unit["r02_tier"] == stats.TIER2
        assert unit["r02_failure_reasons"] == [expected_reason]
        expected_agg = (["coverage_partial", expected_reason]
                        if expected_reason == "coverage_unavailable" else [expected_reason])
        assert res["r02_failure_reasons"] == expected_agg
        assert res["partial_with_failures"] is True
        assert res["confirmatory_test_eligible"] is False


def test_s281_astra02_trigger_d_invalid_pose_score_fail_closed():
    for flag in ("invalid_in_selection", "validity_gate_breach"):
        res = stats.aggregate_cluster_outcomes({
            "baseline_top5": {"c1": {"v": 5, "success": False}},
            "pose_score_top5": {"c1": {"v": 5, "success": True, flag: True}},
        }, path="PATH_A_LOCK1_150", path_a_activation_approved=True)
        assert res["r02_failure_reasons"] == ["invalid_pose_score"]
        assert res["partial_with_failures"] is True
        assert res["fail_closed_stop"] is True
        assert res["immediate_fail_closed_stop"] is True
        assert res["confirmatory_test_eligible"] is False
        assert res["confirmatory_claim_allowed"] is False
        assert res["primary_table"]["pose_score_top5"]["fail_closed_stop"] is True
    # propagate to evaluate: immediate FAIL_CLOSED_STOP skips Holm secondary
    ev = stats.evaluate_annex_hypothesis_family(
        [1] * 100, secondary_differences={"sec_a": [1] * 100,
                                          "ANNEX_SEC_TOP1": [1] * 100},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True,
        r02_failure_reasons=["invalid_pose_score"])
    assert ev["status"] == "FAIL_CLOSED_STOP"
    assert ev["primary_rejected"] is False
    assert ev["primary_gate_passed"] is False
    assert ev["confirmatory_claim_allowed"] is False
    assert ev["fail_closed_stop"] is True and ev["immediate_fail_closed_stop"] is True
    assert ev["r02_failure_reasons"] == ["invalid_pose_score"]
    assert ev["partial_with_failures"] is True
    assert ev["denominators"]["primary_n"] == 100
    assert ev["denominators"]["secondary"] == {"sec_a": 100, "ANNEX_SEC_TOP1": 100}
    for metric in ("sec_a", "ANNEX_SEC_TOP1"):
        entry = ev["secondary_tests"][metric]
        assert entry["status"] == "NOT_TESTED_FAIL_CLOSED_STOP"
        assert entry["test"] is None and entry["p_value_two_sided"] is None
        assert entry["rejected_at_alpha"] is False
    # fail_closed_stop=True alone triggers immediate stop
    ev2 = stats.evaluate_annex_hypothesis_family(
        [1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=True,
        fail_closed_stop=True)
    assert ev2["status"] == "FAIL_CLOSED_STOP"
    assert ev2["fail_closed_stop"] is True
    assert ev2["confirmatory_claim_allowed"] is False


def test_s281_astra02_partial_reasons_propagate_and_block_confirmatory():
    ev = stats.evaluate_annex_hypothesis_family(
        [1] * 100, secondary_differences={"sec_a": [1] * 100},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True,
        r02_failure_reasons=["candidate_pool_shortfall"])
    assert ev["partial_with_failures"] is True
    assert ev["confirmatory_gate_checks"]["partial_with_failures_false"] is False
    assert ev["primary_gate_passed"] is False
    assert ev["confirmatory_claim_allowed"] is False
    assert ev["r02_failure_reasons"] == ["candidate_pool_shortfall"]
    assert ev["hierarchical_fixed_sequence"]["secondary_gate_run"] is False
    assert ev["secondary_tests"]["sec_a"]["status"] == "NOT_TESTED_PRIMARY_GATE_NOT_REJECTED"
    # all four trigger reasons propagate via explicit partial_with_failures too
    for reason in ("no_valid_candidates", "candidate_pool_shortfall",
                   "coverage_partial", "coverage_unavailable"):
        r = stats.evaluate_annex_hypothesis_family(
            [1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=True,
            r02_failure_reasons=[reason])
        assert r["partial_with_failures"] is True
        assert r["confirmatory_claim_allowed"] is False
        assert r["confirmatory_gate_checks"]["partial_with_failures_false"] is False


def test_s281_astra02_layer3_normal_invalid_exclusion_preserves_counter():
    rows = {}
    for vid, success in (("baseline_top5", False), ("pose_score_top5", True)):
        rows[vid] = {
            f"c{i}": {"validity_gate_passed": True, "v": 5, "top_k": 5,
                      "eligible_count": 5, "r4_error": False,
                      "valid_r4_error": False, "coverage_complete": True,
                      "coverage_status": "complete", "invalid_in_selection": False,
                      "validity_gate_breach": False, "success": success,
                      "invalid_with_r4_error_count": 2}
            for i in range(100)
        }
    res = stats.aggregate_cluster_outcomes(rows, path="PATH_A_LOCK1_150",
                                            path_a_activation_approved=True)
    assert res["r02_failure_reasons"] == []
    assert res["partial_with_failures"] is False
    assert res["fail_closed_stop"] is False
    assert res["confirmatory_test_eligible"] is True
    assert res["confirmatory_claim_allowed"] is False
    assert res["diagnostic_counters"]["invalid_with_r4_error_count"] == 400
    assert res["diagnostic_counters"]["per_variant"] == {"baseline_top5": 200,
                                                         "pose_score_top5": 200}
    assert res["primary_table"]["pose_score_top5"]["invalid_with_r4_error_count"] == 200
    assert res["primary_table"]["pose_score_top5"]["partial_with_failures"] is False
    assert res["raw_state_table"]["pose_score_top5"]["invalid_with_r4_error_count"] == 200


def test_s281_astra02_layer3_edge_normal_invalid_r4_flag():
    normal = stats.aggregate_cluster_outcomes({
        "baseline_top5": {"c1": {"v": 5, "top_k": 5, "eligible_count": 5,
                                 "validity_gate_passed": True, "r4_error": False,
                                 "valid_r4_error": False, "coverage_complete": True,
                                 "coverage_status": "complete", "invalid_in_selection": False,
                                 "invalid_with_r4_error_count": 2, "success": False}},
        "pose_score_top5": {"c1": {"v": 5, "top_k": 5, "eligible_count": 5,
                                   "validity_gate_passed": True, "r4_error": True,
                                   "valid_r4_error": False, "coverage_complete": True,
                                   "coverage_status": "complete", "invalid_in_selection": False,
                                   "invalid_with_r4_error_count": 2, "success": True}},
    }, path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert normal["r02_failure_reasons"] == []
    assert normal["partial_with_failures"] is False
    assert normal["diagnostic_counters"]["invalid_with_r4_error_count"] == 4
    missing = stats.aggregate_cluster_outcomes({
        "pose_score_top5": {"c1": {"validity_gate_passed": True, "v": 5,
                                   "r4_error": False, "coverage_complete": True}}})
    assert missing["r02_failure_reasons"] == ["coverage_partial"]
    assert missing["raw_state_table"]["pose_score_top5"]["counts"]["UNKNOWN"] == 1


# --- S282-ASTRA-01: no early return bypasses shortfall/invalid-selection checks ---

def test_s282_astra01_no_early_return_combined_r02_counterexamples():
    cases = [
        ({
            "validity_gate_passed": True,
            "v": 3,
            "eligible_count": 3,
            "top_k": 5,
            "coverage_status": "complete",
            "invalid_in_selection": True,
        }, ["candidate_pool_shortfall", "coverage_partial", "invalid_pose_score"],
         ["candidate_pool_shortfall", "coverage_partial", "invalid_pose_score"]),
        ({"v": 0, "invalid_in_selection": True},
         ["no_valid_candidates", "invalid_pose_score"],
         ["no_valid_candidates", "coverage_partial", "invalid_pose_score"]),
        ({
            "coverage_status": "partial",
            "eligible_count": 3,
            "top_k": 5,
            "invalid_in_selection": True,
        }, ["candidate_pool_shortfall", "coverage_partial", "invalid_pose_score"],
         ["candidate_pool_shortfall", "coverage_partial", "invalid_pose_score"]),
    ]
    for record, expected_unit_reasons, expected_reasons in cases:
        res = stats.aggregate_cluster_outcomes(
            {"pose_score_top5": {"c1": record}},
            path="PATH_A_LOCK1_150", path_a_activation_approved=True)
        unit = res["raw_state_table"]["pose_score_top5"]["unit_classifications"]["c1"]
        assert unit["r02_failure_reasons"] == expected_unit_reasons
        assert res["r02_failure_reasons"] == expected_reasons
        assert res["partial_with_failures"] is True
        assert res["fail_closed_stop"] is True
        assert res["immediate_fail_closed_stop"] is True
        assert res["confirmatory_claim_allowed"] is False
        assert res["confirmatory_test_eligible"] is False
        assert res["primary_table"]["pose_score_top5"]["fail_closed_stop"] is True
        # Propagate the aggregation result into the unified hypothesis gate.
        ev = stats.evaluate_annex_hypothesis_family(
            [1] * 100,
            secondary_differences={"sec_a": [1] * 100,
                                   "ANNEX_SEC_TOP1": [1] * 100},
            path="PATH_A_LOCK1_150", path_a_activation_approved=True,
            partial_with_failures=res["partial_with_failures"],
            r02_failure_reasons=res["r02_failure_reasons"],
            fail_closed_stop=res["fail_closed_stop"])
        assert ev["status"] == "FAIL_CLOSED_STOP"
        assert ev["primary_rejected"] is False
        assert ev["primary_gate_passed"] is False
        assert ev["confirmatory_claim_allowed"] is False
        assert ev["fail_closed_stop"] is True
        assert ev["immediate_fail_closed_stop"] is True
        assert ev["partial_with_failures"] is True
        assert ev["r02_failure_reasons"] == expected_reasons
        assert ev["denominators"]["primary_n"] == 100
        for metric in ("sec_a", "ANNEX_SEC_TOP1"):
            entry = ev["secondary_tests"][metric]
            assert entry["status"] == "NOT_TESTED_FAIL_CLOSED_STOP"
            assert entry["holm_adjusted_p"] is None
            assert entry["rejected_at_alpha"] is False
            assert entry["test"] is None


# --- PR664-CODEX-02: missing paired counterparts are incomplete coverage ---

def test_pr664_codex02_missing_paired_counterpart_not_dropped():
    for base_ids, pose_ids, missing_cid, expected_cons_base, expected_cons_pose in [
        (range(101), range(100), "c100", 101, 100),
        (range(100), range(101), "c100", 100, 101),
    ]:
        base = {f"c{i}": "SUCCESS" for i in base_ids}
        pose = {f"c{i}": "SUCCESS" for i in pose_ids}
        res = stats.aggregate_cluster_outcomes(
            {"baseline_top5": base, "pose_score_top5": pose},
            path="PATH_A_LOCK1_150", path_a_activation_approved=True)
        assert res["missing_paired_counterpart_count"] == 1
        assert res["missing_paired_counterpart_clusters"] == [missing_cid]
        assert missing_cid in res["unknown_cluster_ids"]
        assert res["partial_with_failures"] is True
        assert "coverage_partial" in res["r02_failure_reasons"]
        assert res["p2_primary_confirmatory_claim_blocked"] is True
        assert res["confirmatory_test_eligible"] is False
        assert res["confirmatory_claim_allowed"] is False
        assert res["paired_unknown_count"] == 1
        assert res["total_unknown_including_missing_counterparts"] == 1
        assert res["total_unknown_count"] == 0  # per-variant raw counts preserved
        assert res["raw_state_table"]["baseline_top5"]["success_count"] == expected_cons_base
        assert res["raw_state_table"]["pose_score_top5"]["success_count"] == expected_cons_pose
        assert len(res["primary_paired_differences"]) == 100
        assert len(res["conservative_paired_differences"]) == 101
        # Missing counterpart is treated as 0 in conservative diagnostics.
        if missing_cid in base:
            assert res["conservative_paired_differences"][missing_cid] == -1
        else:
            assert res["conservative_paired_differences"][missing_cid] == 1
        # Passing flags to the unified hypothesis gate blocks confirmatory claim.
        ev = stats.evaluate_annex_hypothesis_family(
            [1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=True,
            partial_with_failures=res["partial_with_failures"],
            r02_failure_reasons=res["r02_failure_reasons"],
            fail_closed_stop=res["fail_closed_stop"])
        assert ev["confirmatory_claim_allowed"] is False
        assert ev["primary_gate_passed"] is False
        assert ev["primary_rejected"] is False
        assert ev["confirmatory_gate_checks"]["partial_with_failures_false"] is False


def test_pr664_codex02_no_missing_counterpart_when_both_arms_complete():
    rows = {"baseline_top5": {f"c{i}": "SUCCESS" for i in range(100)},
            "pose_score_top5": {f"c{i}": "SUCCESS" for i in range(100)}}
    res = stats.aggregate_cluster_outcomes(rows, path="PATH_A_LOCK1_150",
                                           path_a_activation_approved=True)
    assert res["missing_paired_counterpart_count"] == 0
    assert res["missing_paired_counterpart_clusters"] == []
    assert res["paired_unknown_count"] == 0
    assert res["total_unknown_including_missing_counterparts"] == 0
    assert res["partial_with_failures"] is False
    assert res["r02_failure_reasons"] == []
    assert res["confirmatory_test_eligible"] is True


# --- PR664-CODEX-03: untestable confirmatory secondary retained in Holm family ---

def test_pr664_codex03_untestable_secondary_retained_in_holm_family():
    res = stats.evaluate_annex_hypothesis_family(
        [1] * 100,
        secondary_differences={"sec_a": [1] * 6 + [0] * 94, "sec_b": []},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True, alpha=0.05)
    assert res["primary_gate_passed"] is True
    assert res["confirmatory_claim_allowed"] is True
    assert res["hierarchical_fixed_sequence"]["secondary_gate_run"] is True
    sec_a = res["secondary_tests"]["sec_a"]
    sec_b = res["secondary_tests"]["sec_b"]
    assert sec_a["raw_p"] == 0.03125
    assert sec_a["holm_adjusted_p"] == 0.0625
    assert sec_a["adjusted_p_lt_alpha"] is False
    assert sec_a["rejected_at_alpha"] is False
    assert sec_a["status"] == "NOT_REJECTED"
    assert sec_b["included_in_holm_confirmatory_family"] is True
    assert sec_b["raw_p"] == 1.0
    assert sec_b["conservative_holm_p"] == 1.0
    assert sec_b["holm_adjusted_p"] == 1.0
    assert sec_b["status"] == "NOT_TESTABLE"
    assert sec_b["rejected_at_alpha"] is False
    assert sec_b["delta_gt_zero"] is False
    assert sec_b["test"] is None
    # ANNEX_SEC_TOP1 empty without separate approval remains exploratory and
    # must not inflate the confirmatory Holm family.
    res2 = stats.evaluate_annex_hypothesis_family(
        [1] * 100,
        secondary_differences={"sec_a": [1] * 6 + [0] * 94,
                               "ANNEX_SEC_TOP1": []},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True, alpha=0.05)
    ann = res2["secondary_tests"]["ANNEX_SEC_TOP1"]
    sa = res2["secondary_tests"]["sec_a"]
    assert ann["status"] == "EXPLORATORY_ONLY_UNLESS_SEPARATELY_APPROVED"
    assert ann["included_in_holm_confirmatory_family"] is False
    assert ann["holm_adjusted_p"] is None
    assert sa["holm_adjusted_p"] == 0.03125
    assert sa["rejected_at_alpha"] is True
    assert sa["status"] == "REJECTED"
    # With separate approval the empty ANNEX_SEC_TOP1 enters the family as untestable.
    res3 = stats.evaluate_annex_hypothesis_family(
        [1] * 100,
        secondary_differences={"sec_a": [1] * 6 + [0] * 94,
                               "ANNEX_SEC_TOP1": []},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True, alpha=0.05,
        sec_top1_separately_approved=True)
    ann3 = res3["secondary_tests"]["ANNEX_SEC_TOP1"]
    assert ann3["included_in_holm_confirmatory_family"] is True
    assert ann3["status"] == "NOT_TESTABLE"
    assert ann3["holm_adjusted_p"] == 1.0
    assert ann3["raw_p"] == 1.0
    assert res3["secondary_tests"]["sec_a"]["holm_adjusted_p"] == 0.0625
    assert res3["secondary_tests"]["sec_a"]["rejected_at_alpha"] is False


# --- S284-ASTRA-02: one primary arm completely absent keeps paired union ---

def test_s284_astra02_single_primary_arm_absent_preserves_missing_denominator():
    base = {f"b{i:03d}": "SUCCESS" for i in range(101)}
    res_base_only = stats.aggregate_cluster_outcomes(
        {"baseline_top5": base}, path="PATH_A_LOCK1_150",
        path_a_activation_approved=True)
    assert res_base_only["paired_union_cluster_count"] == 101
    assert res_base_only["missing_paired_counterpart_count"] == 101
    assert res_base_only["missing_paired_counterpart_clusters"] == sorted(base)
    assert sorted(res_base_only["unknown_cluster_ids"]) == sorted(base)
    assert res_base_only["paired_unknown_count"] == 101
    assert res_base_only["total_unknown_including_missing_counterparts"] == 101
    assert res_base_only["r02_failure_reasons"] == ["coverage_partial"]
    assert res_base_only["partial_with_failures"] is True
    assert res_base_only["p2_primary_confirmatory_claim_blocked"] is True
    assert res_base_only["confirmatory_test_eligible"] is False
    assert res_base_only["confirmatory_claim_allowed"] is False
    assert res_base_only["primary_paired_differences"] == {}
    assert len(res_base_only["conservative_paired_differences"]) == 101
    assert all(v == -1 for v in res_base_only["conservative_paired_differences"].values())

    pose = {f"p{i:03d}": "SUCCESS" for i in range(100)}
    res_pose_only = stats.aggregate_cluster_outcomes(
        {"pose_score_top5": pose}, path="PATH_A_LOCK1_150",
        path_a_activation_approved=True)
    assert res_pose_only["paired_union_cluster_count"] == 100
    assert res_pose_only["missing_paired_counterpart_count"] == 100
    assert res_pose_only["missing_paired_counterpart_clusters"] == sorted(pose)
    assert sorted(res_pose_only["unknown_cluster_ids"]) == sorted(pose)
    assert res_pose_only["paired_unknown_count"] == 100
    assert res_pose_only["total_unknown_including_missing_counterparts"] == 100
    assert res_pose_only["r02_failure_reasons"] == ["coverage_partial"]
    assert res_pose_only["partial_with_failures"] is True
    assert res_pose_only["p2_primary_confirmatory_claim_blocked"] is True
    assert res_pose_only["confirmatory_test_eligible"] is False
    assert res_pose_only["confirmatory_claim_allowed"] is False
    assert res_pose_only["primary_paired_differences"] == {}
    assert len(res_pose_only["conservative_paired_differences"]) == 100
    assert all(v == 1 for v in res_pose_only["conservative_paired_differences"].values())

    # Explicitly empty pose mapping with 101 baseline records.
    res_empty_pose = stats.aggregate_cluster_outcomes(
        {"baseline_top5": base, "pose_score_top5": {}},
        path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert res_empty_pose["paired_union_cluster_count"] == 101
    assert res_empty_pose["missing_paired_counterpart_count"] == 101
    assert res_empty_pose["r02_failure_reasons"] == ["coverage_partial"]
    assert res_empty_pose["partial_with_failures"] is True
    assert res_empty_pose["confirmatory_test_eligible"] is False
    assert len(res_empty_pose["conservative_paired_differences"]) == 101

    # Flags propagate to the unified hypothesis gate and block confirmatory claim.
    ev = stats.evaluate_annex_hypothesis_family(
        [1] * 100, path="PATH_A_LOCK1_150", path_a_activation_approved=True,
        partial_with_failures=res_pose_only["partial_with_failures"],
        r02_failure_reasons=res_pose_only["r02_failure_reasons"],
        fail_closed_stop=res_pose_only["fail_closed_stop"])
    assert ev["confirmatory_claim_allowed"] is False
    assert ev["primary_gate_passed"] is False
    assert ev["confirmatory_gate_checks"]["partial_with_failures_false"] is False


# --- PR664-CODEX-09: zero eligible candidates count as candidate-pool shortfall ---

def test_pr664_codex09_zero_eligible_with_positive_v_is_shortfall():
    # Exact Codex counterexample: 100 paired Path-A outcomes, one pose record
    # reports positive v with eligible_count=0 and success=False.
    pose = {f"c{i}": "SUCCESS" for i in range(99)}
    pose["c99"] = {"v": 5, "eligible_count": 0, "success": False}
    rows = {"baseline_top5": {f"c{i}": "NON_SUCCESS" for i in range(100)},
            "pose_score_top5": pose}
    res = stats.aggregate_cluster_outcomes(rows, path="PATH_A_LOCK1_150",
                                           path_a_activation_approved=True)
    unit = res["raw_state_table"]["pose_score_top5"]["unit_classifications"]["c99"]
    assert unit["r02_failure_reasons"] == ["candidate_pool_shortfall"]
    assert "candidate_pool_shortfall" in res["r02_failure_reasons"]
    assert res["partial_with_failures"] is True
    assert res["confirmatory_test_eligible"] is False
    assert res["confirmatory_claim_allowed"] is False
    assert res["missing_paired_counterpart_count"] == 0
    diffs = list(res["primary_paired_differences"].values())
    ev = stats.evaluate_annex_hypothesis_family(
        diffs, path="PATH_A_LOCK1_150", path_a_activation_approved=True,
        partial_with_failures=res["partial_with_failures"],
        r02_failure_reasons=res["r02_failure_reasons"],
        fail_closed_stop=res["fail_closed_stop"])
    assert ev["confirmatory_gate_checks"]["partial_with_failures_false"] is False
    assert ev["primary_gate_passed"] is False
    assert ev["confirmatory_claim_allowed"] is False
    # Control: without the propagated failure flags the same data would pass.
    control = stats.evaluate_annex_hypothesis_family(
        diffs, path="PATH_A_LOCK1_150", path_a_activation_approved=True)
    assert control["primary_gate_passed"] is True
    assert control["confirmatory_claim_allowed"] is True


def test_pr664_codex09_zero_eligible_without_v_and_contradictory_metadata():
    res = stats.aggregate_cluster_outcomes({
        "pose_score_top5": {"c1": {"eligible_count": 0, "top_k": 5,
                                   "success": False}}})
    unit = res["raw_state_table"]["pose_score_top5"]["unit_classifications"]["c1"]
    assert unit["r02_failure_reasons"] == ["candidate_pool_shortfall"]
    assert "candidate_pool_shortfall" in res["r02_failure_reasons"]
    assert res["partial_with_failures"] is True
    assert res["confirmatory_test_eligible"] is False
    # v=0/eligible_count=0 is already no_valid_candidates; do not duplicate shortfall.
    res_v0 = stats.aggregate_cluster_outcomes({
        "baseline_top5": {"c1": "SUCCESS"},
        "pose_score_top5": {"c1": {"v": 0, "eligible_count": 0, "success": False}}})
    unit_v0 = res_v0["raw_state_table"]["pose_score_top5"]["unit_classifications"]["c1"]
    assert unit_v0["r02_failure_reasons"] == ["no_valid_candidates"]
    assert "candidate_pool_shortfall" not in res_v0["r02_failure_reasons"]
    assert res_v0["partial_with_failures"] is True
    # Contradictory eligible_count > v fails closed with INVALID_OUTCOME.
    with pytest.raises(stats.AnnexStatsError) as ei:
        stats.aggregate_cluster_outcomes({
            "pose_score_top5": {"c1": {"v": 3, "eligible_count": 4,
                                       "success": True}}})
    assert ei.value.code == stats.INVALID_OUTCOME
