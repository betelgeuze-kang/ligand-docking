"""Fail-closed statistics and budget primitives for the Task-4 pose_score annex.

Stage 2.8.1 static remediation for S280-ASTRA-04/05/06. Pure Python standard
library only; offline reference code with no network, model, docking,
reference-ligand, or sealed-truth access.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from fractions import Fraction
import math
from typing import Any, Iterable, Mapping, Sequence

SCORE_DIRECTION = "lower_is_better"
ANNEX_POSE_SCORE_SEED_SET_V1 = (20260101, 20260102, 20260103, 20260104, 20260105)
PATH_A_LOCK1_150 = {"path": "PATH_A_LOCK1_150", "clusters": 150,
                    "max_r4_candidate_evaluations": 24000,
                    "max_shared_batch_calls": 750}
PATH_B_UNSEALED_101 = {"path": "PATH_B_UNSEALED_101", "clusters": 101,
                       "max_r4_candidate_evaluations": 16160,
                       "max_shared_batch_calls": 505}
RESIDUAL_ONLY_ADDITIONAL_R4_CALLS = 0
ALL_STRUCTURE_SENSITIVITY_BUDGET_STATUS = "SEPARATE_BUDGET_REQUIRED"
MAX_CANDIDATES_PER_CLUSTER = 32
MIN_CONFIRMATORY_CLUSTERS = 100
DEV_EXPOSED_FORBIDDEN_TOKENS = ("4PCI", "2NJ")
ALPHA_DEFAULT = 0.05
PATH_NAMES = ("PATH_A_LOCK1_150", "PATH_B_UNSEALED_101")
SCOPE_PATH_B = "DIAGNOSTIC_ONLY_NO_CONFIRMATORY_CLAIM"
SCOPE_PATH_A = "CONDITIONAL_CONFIRMATORY_PATH_A"
SEC_TOP1_EXPLORATORY_STATUS = "EXPLORATORY_ONLY_UNLESS_SEPARATELY_APPROVED"

STOP_BUDGET_EXCEEDED = "STOP_BUDGET_EXCEEDED"
STOP_M_CAP_EXCEEDED = "STOP_M_CAP_EXCEEDED"
STOP_INVALID_SEED = "STOP_INVALID_SEED"
STOP_DUPLICATE_ISSUANCE = "STOP_DUPLICATE_ISSUANCE"
STOP_DEV_CASE_FORBIDDEN = "STOP_DEV_CASE_FORBIDDEN"
STOP_INVALID_ARM_ACCOUNTING = "STOP_INVALID_ARM_ACCOUNTING"
STOP_RESIDUAL_ONLY_NONZERO_CALLS = "STOP_RESIDUAL_ONLY_NONZERO_CALLS"
STOP_INVALID_PATH = "STOP_INVALID_PATH"
STOP_CLUSTER_CAP_EXCEEDED = "STOP_CLUSTER_CAP_EXCEEDED"
INVALID_SCORE_DIRECTION = "INVALID_SCORE_DIRECTION"
INVALID_CANDIDATE_COUNTS = "INVALID_CANDIDATE_COUNTS"
INVALID_OUTCOME = "INVALID_OUTCOME"
INVALID_PAIRED_DIFFERENCE = "INVALID_PAIRED_DIFFERENCE"
INVALID_STATISTICAL_INPUT = "INVALID_STATISTICAL_INPUT"
BUDGET_CEILING_EXCEEDS_FROZEN_LIMIT = "BUDGET_CEILING_EXCEEDS_FROZEN_LIMIT"
DUPLICATE_CLUSTER_SEED_ARM = "DUPLICATE_CLUSTER_SEED_ARM"
DUPLICATE_SHARED_RESPONSE_ISSUANCE = "DUPLICATE_SHARED_RESPONSE_ISSUANCE"
REUSE_WITHOUT_INITIAL_RESPONSE = "REUSE_WITHOUT_INITIAL_RESPONSE"
SHARED_RESPONSE_DENOMINATOR_MISMATCH = "SHARED_RESPONSE_DENOMINATOR_MISMATCH"
CLUSTER_SEED_DENOMINATOR_MISMATCH = "CLUSTER_SEED_DENOMINATOR_MISMATCH"
MIN_CONFIRMATORY_CLUSTERS_BELOW_FROZEN_FLOOR = "MIN_CONFIRMATORY_CLUSTERS_BELOW_FROZEN_FLOOR"
NON_FROZEN_CONFIRMATORY_ALPHA = "NON_FROZEN_CONFIRMATORY_ALPHA"
R02_FAILURE_REASON_ORDER = ("no_valid_candidates", "candidate_pool_shortfall",
                            "coverage_partial", "coverage_unavailable",
                            "invalid_pose_score")
DEFAULT_TOP_K = 5
TIER1 = "TIER1_VALIDITY_GATE_FAILURE"
TIER2 = "TIER2_R4_ERROR_OR_INCOMPLETE_COVERAGE"
TIER3 = "TIER3_COMPLETE_EVALUATION"
OUTCOME_SUCCESS = "SUCCESS"
OUTCOME_FAILURE = "FAILURE"
OUTCOME_UNKNOWN = "UNKNOWN"


class AnnexStatsError(ValueError):
    """Fail-closed contract error with a stable machine-readable code."""

    def __init__(self, code: str, message: str = ""):
        self.code = code
        self.status = code
        self.message = message
        super().__init__(f"{code}: {message}" if message else code)


class BudgetExceededError(AnnexStatsError):
    """Raised when an annex budget cap or stop rule is violated."""


def _fail(code: str, message: str = "", cls=AnnexStatsError):
    raise cls(code, message)


def require_score_direction(score_direction: str = SCORE_DIRECTION) -> str:
    if score_direction != SCORE_DIRECTION:
        _fail(INVALID_SCORE_DIRECTION,
              f"only {SCORE_DIRECTION!r} is accepted; got {score_direction!r}")
    return SCORE_DIRECTION


def _get_path_spec(path: str) -> dict[str, Any]:
    if path == PATH_A_LOCK1_150["path"]:
        return dict(PATH_A_LOCK1_150)
    if path == PATH_B_UNSEALED_101["path"]:
        return dict(PATH_B_UNSEALED_101)
    _fail(STOP_INVALID_PATH, f"unknown path {path!r}")


def _is_dev_cluster(cluster_id: str) -> bool:
    up = cluster_id.upper()
    return any(tok in up for tok in DEV_EXPOSED_FORBIDDEN_TOKENS)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _as_exact_int(value: Any, scale: int, label: str) -> int:
    if isinstance(value, bool) or value is None:
        _fail(INVALID_PAIRED_DIFFERENCE, f"{label} must be numeric, not bool/None")
    if isinstance(value, int):
        frac = Fraction(value)
    elif isinstance(value, Fraction):
        frac = value
    elif isinstance(value, Decimal):
        if not value.is_finite():
            _fail(INVALID_PAIRED_DIFFERENCE, f"{label} must be finite")
        frac = Fraction(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            _fail(INVALID_PAIRED_DIFFERENCE, f"{label} must be finite")
        frac = Fraction(str(value))
    else:
        _fail(INVALID_PAIRED_DIFFERENCE, f"{label} must be int/Fraction/float/Decimal")
    scaled = frac * scale
    if scaled.denominator != 1:
        _fail(INVALID_PAIRED_DIFFERENCE,
              f"{label} is not an exact integer after scale={scale}")
    return int(scaled)


class AnnexBudgetTracker:
    """Fail-closed tracker for variable (m, v) shared-response R4 budgets."""

    def __init__(self, path: str, *, score_direction: str = SCORE_DIRECTION,
                 max_r4_candidate_evaluations: int | None = None,
                 max_shared_batch_calls: int | None = None,
                 max_clusters: int | None = None,
                 allowed_seeds: Sequence[int] = ANNEX_POSE_SCORE_SEED_SET_V1):
        require_score_direction(score_direction)
        self.spec = _get_path_spec(path)
        self.path = self.spec["path"]
        ceilings = {
            "max_r4_candidate_evaluations": self.spec["max_r4_candidate_evaluations"],
            "max_shared_batch_calls": self.spec["max_shared_batch_calls"],
            "max_clusters": self.spec["clusters"],
        }
        chosen = {
            "max_r4_candidate_evaluations": max_r4_candidate_evaluations,
            "max_shared_batch_calls": max_shared_batch_calls,
            "max_clusters": max_clusters,
        }
        for name, ceiling in ceilings.items():
            val = ceilings[name] if chosen[name] is None else chosen[name]
            if not _is_int(val) or val < 0:
                _fail(STOP_BUDGET_EXCEEDED, f"invalid {name}: {val!r}", BudgetExceededError)
            if val > ceiling:
                _fail(BUDGET_CEILING_EXCEEDS_FROZEN_LIMIT,
                      f"{name}={val} exceeds frozen ceiling {ceiling}", BudgetExceededError)
            setattr(self, name, val)
        self.allowed_seeds = tuple(allowed_seeds)
        self.r4_candidate_evaluations_used = 0
        self.shared_batch_calls_used = 0
        self.executions: list[dict[str, Any]] = []
        self.recorded_keys: set[tuple[str, int, str]] = set()
        self.issued_shared_responses: dict[tuple[str, int], dict[str, Any]] = {}
        self.denominators: dict[tuple[str, int], tuple[int, int]] = {}
        self.clusters: set[str] = set()
        self.baseline_execution_count = 0
        self.residual_only_execution_count = 0
        self.reused_execution_count = 0
        self.initial_execution_count = 0

    def remaining(self) -> dict[str, int]:
        return {
            "r4_candidate_evaluations": self.max_r4_candidate_evaluations - self.r4_candidate_evaluations_used,
            "shared_batch_calls": self.max_shared_batch_calls - self.shared_batch_calls_used,
            "clusters": self.max_clusters - len(self.clusters),
        }

    def record_execution(self, cluster_id: str, seed: int, m: int, v: int, *,
                         arm: str = "pose_score_top5",
                         r4_call_count: int | None = None,
                         shared_batch_calls: int | None = None,
                         baseline_top5: bool = False,
                         residual_only: bool = False,
                         reused_arm: bool = False,
                         score_direction: str = SCORE_DIRECTION) -> dict[str, Any]:
        require_score_direction(score_direction)
        if not isinstance(cluster_id, str) or not cluster_id.strip():
            _fail(STOP_INVALID_ARM_ACCOUNTING, "cluster_id must be a non-empty string")
        if _is_dev_cluster(cluster_id):
            _fail(STOP_DEV_CASE_FORBIDDEN, f"development case forbidden: {cluster_id}")
        if not _is_int(seed) or seed not in self.allowed_seeds:
            _fail(STOP_INVALID_SEED, f"seed {seed!r} not in frozen seed set")
        if not _is_int(m) or not _is_int(v):
            _fail(INVALID_CANDIDATE_COUNTS, "m and v must be integers")
        if m < 0 or v < 0 or v > m:
            _fail(INVALID_CANDIDATE_COUNTS, f"require 0 <= v <= m; got m={m}, v={v}")
        if m > MAX_CANDIDATES_PER_CLUSTER:
            _fail(STOP_M_CAP_EXCEEDED, f"m={m} exceeds {MAX_CANDIDATES_PER_CLUSTER}")
        if not isinstance(arm, str) or not arm.strip():
            _fail(STOP_INVALID_ARM_ACCOUNTING, "arm must be a non-empty string")
        is_baseline = bool(baseline_top5 or arm == "baseline_top5")
        is_residual = bool(residual_only or arm == "residual_only")
        if is_baseline and (is_residual or reused_arm):
            _fail(STOP_INVALID_ARM_ACCOUNTING, "baseline cannot be residual/reused arm")
        effective_arm = "baseline_top5" if is_baseline else (
            "residual_only" if is_residual else arm)
        key = (cluster_id, seed)
        arm_key = (cluster_id, seed, effective_arm)
        if arm_key in self.recorded_keys:
            _fail(DUPLICATE_CLUSTER_SEED_ARM, f"duplicate arm record {arm_key}")
        if is_baseline:
            if r4_call_count not in (None, 0) or shared_batch_calls not in (None, 0):
                _fail(STOP_INVALID_ARM_ACCOUNTING, "baseline_top5 must make 0 R4 calls")
            expected_evals, expected_shared = 0, 0
        elif is_residual or reused_arm:
            if is_residual:
                if r4_call_count not in (None, 0) or shared_batch_calls not in (None, 0):
                    _fail(STOP_RESIDUAL_ONLY_NONZERO_CALLS,
                          "residual_only arm must make 0 additional R4 calls")
            elif r4_call_count not in (None, 0) or shared_batch_calls not in (None, 0):
                _fail(STOP_INVALID_ARM_ACCOUNTING, "reused arm must make 0 R4 calls")
            expected_evals, expected_shared = 0, 0
            issued = self.issued_shared_responses.get(key)
            require_initial = bool(reused_arm or (is_residual and v > 0))
            if require_initial and issued is None:
                _fail(REUSE_WITHOUT_INITIAL_RESPONSE,
                      f"no initial shared response for reused arm {key}")
            if issued is not None and (issued["m"], issued["v"]) != (m, v):
                _fail(SHARED_RESPONSE_DENOMINATOR_MISMATCH,
                      f"reused (m,v)=({m},{v}) != issued ({issued['m']},{issued['v']})")
        else:
            if key in self.issued_shared_responses:
                _fail(DUPLICATE_SHARED_RESPONSE_ISSUANCE,
                      f"shared response already issued for {key}; use reused_arm=True")
            expected_evals = v
            expected_shared = 1 if v > 0 else 0
            if r4_call_count is not None and r4_call_count != expected_evals:
                _fail(STOP_INVALID_ARM_ACCOUNTING,
                      f"first non-baseline r4_call_count must equal v={expected_evals}")
            if shared_batch_calls is not None and shared_batch_calls != expected_shared:
                _fail(STOP_INVALID_ARM_ACCOUNTING,
                      f"shared_batch_calls must equal {expected_shared} for v={v}")
        if key in self.denominators and self.denominators[key] != (m, v):
            _fail(CLUSTER_SEED_DENOMINATOR_MISMATCH,
                  f"(m,v)=({m},{v}) inconsistent with recorded {self.denominators[key]} for {key}")
        if cluster_id not in self.clusters and len(self.clusters) >= self.max_clusters:
            _fail(STOP_CLUSTER_CAP_EXCEEDED, f"cluster cap {self.max_clusters} exceeded",
                  BudgetExceededError)
        if self.r4_candidate_evaluations_used + expected_evals > self.max_r4_candidate_evaluations:
            _fail(STOP_BUDGET_EXCEEDED,
                  f"R4 candidate evaluations {self.r4_candidate_evaluations_used + expected_evals} > {self.max_r4_candidate_evaluations}",
                  BudgetExceededError)
        if self.shared_batch_calls_used + expected_shared > self.max_shared_batch_calls:
            _fail(STOP_BUDGET_EXCEEDED,
                  f"shared batch calls {self.shared_batch_calls_used + expected_shared} > {self.max_shared_batch_calls}",
                  BudgetExceededError)
        self.recorded_keys.add(arm_key)
        self.clusters.add(cluster_id)
        self.denominators.setdefault(key, (m, v))
        if not is_baseline and not is_residual and not reused_arm:
            self.issued_shared_responses[key] = {"m": m, "v": v, "issuer_arm": effective_arm}
            self.initial_execution_count += 1
        self.r4_candidate_evaluations_used += expected_evals
        self.shared_batch_calls_used += expected_shared
        if is_baseline:
            self.baseline_execution_count += 1
        elif is_residual:
            self.residual_only_execution_count += 1
        elif reused_arm:
            self.reused_execution_count += 1
        record = {
            "cluster_id": cluster_id, "seed": seed, "m": m, "v": v,
            "arm": effective_arm, "baseline_top5": is_baseline,
            "residual_only": is_residual, "reused_arm": bool(reused_arm),
            "r4_call_count": expected_evals, "shared_batch_calls": expected_shared,
            "r4_candidate_evaluations": expected_evals,
        }
        self.executions.append(record)
        return record

    def record_baseline(self, cluster_id: str, seed: int, m: int, v: int = 0, **kw: Any):
        kw.pop("baseline_top5", None)
        return self.record_execution(cluster_id, seed, m, v, arm="baseline_top5",
                                     baseline_top5=True, **kw)

    def record_residual_only(self, cluster_id: str, seed: int, m: int, v: int = 0, **kw: Any):
        kw.pop("residual_only", None)
        return self.record_execution(cluster_id, seed, m, v, arm="residual_only",
                                     residual_only=True, **kw)

    def summary(self) -> dict[str, Any]:
        return {
            "path": self.path, "score_direction": SCORE_DIRECTION,
            "clusters_recorded": len(self.clusters),
            "execution_count": len(self.executions),
            "baseline_execution_count": self.baseline_execution_count,
            "residual_only_execution_count": self.residual_only_execution_count,
            "reused_execution_count": self.reused_execution_count,
            "initial_execution_count": self.initial_execution_count,
            "issued_shared_responses_count": len(self.issued_shared_responses),
            "r4_candidate_evaluations_used": self.r4_candidate_evaluations_used,
            "shared_batch_calls_used": self.shared_batch_calls_used,
            "max_r4_candidate_evaluations": self.max_r4_candidate_evaluations,
            "max_shared_batch_calls": self.max_shared_batch_calls,
            "max_clusters": self.max_clusters,
            "remaining": self.remaining(),
            "residual_only_additional_r4_calls": RESIDUAL_ONLY_ADDITIONAL_R4_CALLS,
            "all_structure_sensitivity_budget_status": ALL_STRUCTURE_SENSITIVITY_BUDGET_STATUS,
            "status": "OK",
        }


def _classify_outcome(raw: Any) -> dict[str, Any]:
    """Classify one raw unit into R-02 Tier 1/2/3 and preserve R-02 reasons.

    Single common return: every classification path falls through to the
    candidate_pool_shortfall and invalid_pose_score/fail_closed_stop checks.
    """
    reasons: list[str] = []
    invalid_with_r4_error_count = 0
    fail_closed_stop = False
    eligible_count = None
    top_k = DEFAULT_TOP_K
    valid_count = None
    coverage_status = None
    invalid_in_selection = False
    validity_gate_breach = False
    if isinstance(raw, str):
        if raw == OUTCOME_SUCCESS:
            outcome, tier = OUTCOME_SUCCESS, TIER3
        elif raw in (OUTCOME_FAILURE, "NON_SUCCESS"):
            outcome, tier = OUTCOME_FAILURE, TIER3
        elif raw == OUTCOME_UNKNOWN:
            outcome, tier = OUTCOME_UNKNOWN, TIER2
            reasons.append("coverage_partial")
        else:
            _fail(INVALID_OUTCOME, f"invalid pre-classified status {raw!r}")
    else:
        if not isinstance(raw, Mapping):
            _fail(INVALID_OUTCOME, f"outcome record must be str or mapping, got {type(raw).__name__}")
        validity = raw.get("validity_gate_passed")
        if validity is not None and not isinstance(validity, bool):
            _fail(INVALID_OUTCOME, "validity_gate_passed must be bool when present")
        has_v = "v" in raw or "valid_count" in raw
        if has_v:
            a, b = raw.get("v"), raw.get("valid_count")
            if "v" in raw and "valid_count" in raw and a != b:
                _fail(INVALID_OUTCOME, "v and valid_count disagree")
            valid_count = raw.get("valid_count", raw.get("v"))
            if not _is_int(valid_count) or valid_count < 0:
                _fail(INVALID_OUTCOME, "v/valid_count must be a non-negative integer")
        if "eligible_count" in raw:
            eligible_count = raw["eligible_count"]
            if not _is_int(eligible_count) or eligible_count < 0:
                _fail(INVALID_OUTCOME, "eligible_count must be a non-negative integer")
        elif has_v:
            eligible_count = valid_count
        if has_v and eligible_count is not None and eligible_count > valid_count:
            _fail(INVALID_OUTCOME, "eligible_count cannot exceed valid_count/v")
        if "top_k" in raw:
            top_k = raw["top_k"]
            if not _is_int(top_k) or top_k < 1:
                _fail(INVALID_OUTCOME, "top_k must be a positive integer")
        if "invalid_with_r4_error_count" in raw:
            invalid_with_r4_error_count = raw["invalid_with_r4_error_count"]
            if not _is_int(invalid_with_r4_error_count) or invalid_with_r4_error_count < 0:
                _fail(INVALID_OUTCOME, "invalid_with_r4_error_count must be non-negative integer")
        if "invalid_in_selection" in raw and not isinstance(raw["invalid_in_selection"], bool):
            _fail(INVALID_OUTCOME, "invalid_in_selection must be bool when present")
        if "validity_gate_breach" in raw and not isinstance(raw["validity_gate_breach"], bool):
            _fail(INVALID_OUTCOME, "validity_gate_breach must be bool when present")
        if "coverage_complete" in raw and not isinstance(raw["coverage_complete"], bool):
            _fail(INVALID_OUTCOME, "coverage_complete must be bool when present")
        if "coverage_status" in raw:
            coverage_status = raw["coverage_status"]
            if coverage_status not in ("complete", "partial", "unavailable"):
                _fail(INVALID_OUTCOME, f"invalid coverage_status {coverage_status!r}")
        if "valid_r4_error" in raw and not isinstance(raw["valid_r4_error"], bool):
            _fail(INVALID_OUTCOME, "valid_r4_error must be bool when present")
        if "r4_error" in raw and not isinstance(raw["r4_error"], bool):
            _fail(INVALID_OUTCOME, "r4_error must be bool when present")
        if "valid_r4_error" in raw:
            r4_error_flag = bool(raw["valid_r4_error"])
        else:
            r4_error_flag = bool(raw.get("r4_error"))
        r4_score_invalid = False
        if "r4_pose_score" in raw:
            score = raw["r4_pose_score"]
            if isinstance(score, bool) or score is None or not isinstance(score, (int, float)):
                r4_score_invalid = True
            elif not math.isfinite(float(score)):
                r4_score_invalid = True
        coverage_issue = bool(r4_error_flag or r4_score_invalid
                              or raw.get("coverage_complete") is False
                              or coverage_status in ("partial", "unavailable")
                              or raw.get("status") == OUTCOME_UNKNOWN)
        tier1_no_valid = bool((has_v and valid_count == 0)
                              or (validity is False and (not has_v or valid_count == 0)))
        if tier1_no_valid:
            outcome, tier = OUTCOME_FAILURE, TIER1
            reasons.append("no_valid_candidates")
        elif validity is False:
            outcome, tier = OUTCOME_FAILURE, TIER1
            reasons.append("no_valid_candidates")
        elif coverage_issue:
            outcome, tier = OUTCOME_UNKNOWN, TIER2
            if coverage_status == "unavailable":
                reasons.append("coverage_unavailable")
            else:
                reasons.append("coverage_partial")
        else:
            if "success" in raw:
                if not isinstance(raw["success"], bool):
                    _fail(INVALID_OUTCOME, "success must be bool when present")
                outcome = OUTCOME_SUCCESS if raw["success"] else OUTCOME_FAILURE
                tier = TIER3
            elif raw.get("status") in (OUTCOME_SUCCESS, OUTCOME_FAILURE, "NON_SUCCESS"):
                outcome = OUTCOME_SUCCESS if raw.get("status") == OUTCOME_SUCCESS else OUTCOME_FAILURE
                tier = TIER3
            elif any(k in raw for k in
                     ("validity_gate_passed", "v", "valid_count", "r4_error",
                      "valid_r4_error", "coverage_complete", "coverage_status",
                      "r4_pose_score", "eligible_count", "top_k",
                      "invalid_in_selection", "validity_gate_breach")):
                outcome, tier = OUTCOME_UNKNOWN, TIER2
                reasons.append("coverage_partial")
            else:
                _fail(INVALID_OUTCOME, f"cannot classify R-02 record keys={sorted(raw.keys())}")
        invalid_in_selection = bool(raw.get("invalid_in_selection"))
        validity_gate_breach = bool(raw.get("validity_gate_breach"))
    if (eligible_count is not None and eligible_count < top_k
            and "no_valid_candidates" not in reasons):
        reasons.append("candidate_pool_shortfall")
    if invalid_in_selection or validity_gate_breach:
        reasons.append("invalid_pose_score")
        fail_closed_stop = True
    ordered = [r for r in R02_FAILURE_REASON_ORDER if r in reasons]
    return {"outcome": outcome, "r02_tier": tier,
            "r02_failure_reasons": ordered, "fail_closed_stop": fail_closed_stop,
            "immediate_fail_closed_stop": fail_closed_stop,
            "invalid_with_r4_error_count": invalid_with_r4_error_count,
            "eligible_count": eligible_count, "top_k": top_k,
            "coverage_status": coverage_status, "valid_count": valid_count}


def _normalize_outcomes(cluster_outcomes: Any) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, dict[str, Any]]]]:
    """Return (raw_records, classified) keyed by variant -> cluster."""
    raw_data: dict[str, dict[str, Any]] = defaultdict(dict)
    classified: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    def add(vid: str, cid: str, rec: Any):
        if not isinstance(cid, str) or not cid:
            _fail(INVALID_OUTCOME, "cluster_id must be non-empty str")
        if _is_dev_cluster(cid):
            _fail(STOP_DEV_CASE_FORBIDDEN, f"development case forbidden: {cid}")
        if cid in raw_data[vid]:
            _fail(INVALID_OUTCOME, f"duplicate outcome unit {vid}/{cid}")
        raw_data[vid][cid] = rec
        classified[vid][cid] = _classify_outcome(rec)
    if isinstance(cluster_outcomes, Mapping):
        if not cluster_outcomes:
            return {}, {}
        vals = list(cluster_outcomes.values())
        if all(isinstance(v, Mapping) for v in vals):
            known_variants = {"baseline_top5", "pose_score_top5"}
            first_inner = set(vals[0].keys())
            outer_cluster_map = (not (set(cluster_outcomes.keys()) & known_variants)
                                 and bool(first_inner & known_variants))
            if not outer_cluster_map and not (set(cluster_outcomes.keys()) & known_variants):
                outer_cluster_map = bool(first_inner and first_inner.issubset(
                    {OUTCOME_SUCCESS, OUTCOME_FAILURE, OUTCOME_UNKNOWN, "NON_SUCCESS"}))
            if outer_cluster_map:
                for cid, vm in cluster_outcomes.items():
                    if not isinstance(vm, Mapping):
                        _fail(INVALID_OUTCOME, "cluster->variant mapping required")
                    for vid, rec in vm.items():
                        add(str(vid), cid, rec)
            else:
                for vid, cm in cluster_outcomes.items():
                    if not isinstance(cm, Mapping):
                        _fail(INVALID_OUTCOME, "variant->cluster mapping required")
                    raw_data.setdefault(str(vid), {})
                    classified.setdefault(str(vid), {})
                    for cid, rec in cm.items():
                        add(str(vid), cid, rec)
            return dict(raw_data), dict(classified)
    if isinstance(cluster_outcomes, Iterable):
        for rec in cluster_outcomes:
            if not isinstance(rec, Mapping):
                _fail(INVALID_OUTCOME, "record must be mapping")
            vid = str(rec["variant_id"]); cid = str(rec["cluster_id"])
            payload = rec.get("record")
            if isinstance(payload, Mapping):
                add(vid, cid, payload)
                continue
            flat = {k: val for k, val in rec.items() if k not in ("variant_id", "cluster_id")}
            r02_fields = any(k in flat for k in
                             ("validity_gate_passed", "v", "valid_count", "r4_error",
                              "valid_r4_error", "coverage_complete", "success",
                              "eligible_count", "top_k", "invalid_in_selection",
                              "validity_gate_breach", "coverage_status",
                              "r4_pose_score", "invalid_with_r4_error_count"))
            if r02_fields:
                add(vid, cid, flat)
            elif "outcome" in flat:
                add(vid, cid, flat["outcome"])
            else:
                add(vid, cid, flat)
        return dict(raw_data), dict(classified)
    _fail(INVALID_OUTCOME, "unsupported cluster_outcomes structure")


def aggregate_cluster_outcomes(cluster_outcomes: Any, *,
                               path: str = "PATH_B_UNSEALED_101",
                               score_direction: str = SCORE_DIRECTION,
                               path_a_activation_approved: bool = False) -> dict[str, Any]:
    require_score_direction(score_direction)
    spec = _get_path_spec(path)
    raw_data, classified = _normalize_outcomes(cluster_outcomes)
    raw_state_table: dict[str, Any] = {}
    primary_table: dict[str, Any] = {}
    conservative_per_variant: dict[str, Any] = {}
    legacy_per_variant: dict[str, Any] = {}
    variant_reasons: dict[str, list[str]] = {}
    variant_fail_stop: dict[str, bool] = {}
    variant_partial: dict[str, bool] = {}
    variant_invalid_err_count: dict[str, int] = {}
    for vid in sorted(raw_data):
        units = classified[vid]
        counts = {OUTCOME_SUCCESS: 0, OUTCOME_FAILURE: 0, OUTCOME_UNKNOWN: 0}
        tiers = {TIER1: 0, TIER2: 0, TIER3: 0}
        reasons_acc: set[str] = set()
        fail_stop = False
        invalid_err_total = 0
        for u in units.values():
            counts[u["outcome"]] += 1
            tiers[u["r02_tier"]] += 1
            reasons_acc.update(u["r02_failure_reasons"])
            fail_stop = fail_stop or bool(u["fail_closed_stop"])
            invalid_err_total += u["invalid_with_r4_error_count"]
        reasons = [r for r in R02_FAILURE_REASON_ORDER if r in reasons_acc]
        total = len(units)
        evaluable = counts[OUTCOME_SUCCESS] + counts[OUTCOME_FAILURE]
        unknown_count = counts[OUTCOME_UNKNOWN]
        partial = bool(unknown_count > 0 or reasons)
        primary_rate = (counts[OUTCOME_SUCCESS] / evaluable) if evaluable > 0 else None
        conservative_rate = (counts[OUTCOME_SUCCESS] / total) if total > 0 else None
        raw_state_table[vid] = {
            "counts": dict(counts), "SUCCESS": counts[OUTCOME_SUCCESS],
            "FAILURE": counts[OUTCOME_FAILURE], "UNKNOWN": unknown_count,
            "success_count": counts[OUTCOME_SUCCESS],
            "failure_count": counts[OUTCOME_FAILURE], "unknown_count": unknown_count,
            "total_count": total, "r02_tier_counts": dict(tiers),
            "r02_failure_reasons": list(reasons),
            "fail_closed_stop": fail_stop,
            "invalid_with_r4_error_count": invalid_err_total,
            "unit_classifications": {cid: dict(u) for cid, u in sorted(units.items())},
        }
        primary_table[vid] = {
            "denominator": "evaluable_count = success_count + failure_count (UNKNOWN excluded)",
            "denominator_definition": "evaluable_count = success_count + failure_count (UNKNOWN excluded)",
            "success_count": counts[OUTCOME_SUCCESS], "failure_count": counts[OUTCOME_FAILURE],
            "evaluable_count": evaluable, "unknown_count": unknown_count, "total_count": total,
            "primary_success_rate": primary_rate,
            "unknown_imputed_as_zero_in_primary": False,
            "partial_with_failures": partial,
            "confirmatory_blocked": bool(partial or evaluable < MIN_CONFIRMATORY_CLUSTERS),
            "r02_failure_reasons": list(reasons),
            "fail_closed_stop": fail_stop,
            "invalid_with_r4_error_count": invalid_err_total,
            "min_confirmatory_clusters": MIN_CONFIRMATORY_CLUSTERS,
        }
        conservative_per_variant[vid] = {
            "success_count": counts[OUTCOME_SUCCESS], "failure_count": counts[OUTCOME_FAILURE],
            "unknown_count": unknown_count, "total_count": total,
            "unknown_as_nonsuccess_count": unknown_count,
            "unknown_to_non_success_mapped_count": unknown_count,
            "conservative_success_count": counts[OUTCOME_SUCCESS],
            "conservative_success_rate": conservative_rate,
            "denominator": "total_count = success_count + failure_count + unknown_count",
            "mapping": "UNKNOWN -> non_success (0)", "diagnostic_only": True,
            "never_used_for_primary_claim": True,
            "does_not_replace_primary_confirmatory_claim": True,
            "invalid_with_r4_error_count": invalid_err_total,
        }
        legacy_per_variant[vid] = {
            "raw_counts": {OUTCOME_SUCCESS: counts[OUTCOME_SUCCESS],
                           "NON_SUCCESS": counts[OUTCOME_FAILURE],
                           OUTCOME_UNKNOWN: unknown_count},
            "total": total, "success_count": counts[OUTCOME_SUCCESS],
            "non_success_count": counts[OUTCOME_FAILURE],
            "failure_count": counts[OUTCOME_FAILURE], "unknown_count": unknown_count,
            "unknown_imputed_as_zero_in_primary": False,
            "primary_success_rate": primary_rate,
            "conservative_success_rate": conservative_rate,
            "p2_primary_claim_blocked_by_unknown": unknown_count > 0,
            "partial_with_failures": partial,
            "confirmatory_blocked": primary_table[vid]["confirmatory_blocked"],
            "r02_tier_counts": dict(tiers),
            "r02_failure_reasons": list(reasons),
            "fail_closed_stop": fail_stop,
            "invalid_with_r4_error_count": invalid_err_total,
        }
        variant_reasons[vid] = reasons; variant_fail_stop[vid] = fail_stop
        variant_partial[vid] = partial; variant_invalid_err_count[vid] = invalid_err_total
    conservative_table = {
        "table_name": "task4_conservative_sensitivity_unknown_as_nonsuccess_diagnostic_table",
        "mapping": "UNKNOWN -> non_success (0)", "diagnostic_only": True,
        "never_used_for_primary_claim": True,
        "does_not_replace_primary_confirmatory_claim": True,
        "reported_only_when_partial_with_failures_true": True,
        "per_variant": conservative_per_variant,
    }
    conservative_table.update(conservative_per_variant)
    all_clusters = sorted({cid for cm in raw_data.values() for cid in cm})
    def outcome_of(vid: str, cid: str) -> str:
        return classified[vid][cid]["outcome"] if vid in classified and cid in classified[vid] else OUTCOME_UNKNOWN
    base = raw_data.get("baseline_top5", {}); pose = raw_data.get("pose_score_top5", {})
    if bool(base) or bool(pose):
        paired_union_clusters = sorted(set(base.keys()) | set(pose.keys()))
    else:
        paired_union_clusters = []
    missing_paired_counterpart_clusters = [
        cid for cid in paired_union_clusters if cid not in base or cid not in pose
    ]
    missing_paired_counterpart_count = len(missing_paired_counterpart_clusters)
    complete = [cid for cid in paired_union_clusters
                if cid in base and cid in pose
                and outcome_of("baseline_top5", cid) != OUTCOME_UNKNOWN
                and outcome_of("pose_score_top5", cid) != OUTCOME_UNKNOWN]
    unknown_clusters = sorted({
        cid for cid in paired_union_clusters
        if outcome_of("baseline_top5", cid) == OUTCOME_UNKNOWN
        or outcome_of("pose_score_top5", cid) == OUTCOME_UNKNOWN
    })
    primary_diffs = {cid: (1 if outcome_of("pose_score_top5", cid) == OUTCOME_SUCCESS else 0)
                     - (1 if outcome_of("baseline_top5", cid) == OUTCOME_SUCCESS else 0)
                     for cid in complete}
    conservative_diffs = {}
    for cid in paired_union_clusters:
        b = 1 if outcome_of("baseline_top5", cid) == OUTCOME_SUCCESS else 0
        p = 1 if outcome_of("pose_score_top5", cid) == OUTCOME_SUCCESS else 0
        conservative_diffs[cid] = p - b
    total_unknown = sum(v["unknown_count"] for v in raw_state_table.values())
    reason_acc: set[str] = set()
    for rs in variant_reasons.values():
        reason_acc.update(rs)
    if missing_paired_counterpart_count > 0:
        reason_acc.add("coverage_partial")
    r02_failure_reasons = [r for r in R02_FAILURE_REASON_ORDER if r in reason_acc]
    partial_with_failures = bool(total_unknown > 0 or missing_paired_counterpart_count > 0
                                 or r02_failure_reasons)
    fail_closed_stop = any(variant_fail_stop.values())
    evaluable_count = len(primary_diffs)
    is_path_b = spec["path"] == PATH_B_UNSEALED_101["path"]
    p2_blocked = bool(total_unknown > 0 or missing_paired_counterpart_count > 0)
    total_unknown_including_missing_counterparts = total_unknown + missing_paired_counterpart_count
    paired_unknown_count = len(unknown_clusters)
    confirmatory_test_eligible = bool(
        spec["path"] == PATH_A_LOCK1_150["path"]
        and path_a_activation_approved is True
        and partial_with_failures is False
        and fail_closed_stop is False
        and evaluable_count >= MIN_CONFIRMATORY_CLUSTERS
        and len(r02_failure_reasons) == 0
    )
    scope = SCOPE_PATH_B if is_path_b else SCOPE_PATH_A
    denominators = {
        "primary_paired_complete": evaluable_count,
        "paired_union_cluster_count": len(paired_union_clusters),
        "missing_paired_counterpart_count": missing_paired_counterpart_count,
        "paired_unknown_count": paired_unknown_count,
        "total_unknown_including_missing_counterparts": total_unknown_including_missing_counterparts,
        "per_variant": {vid: {"evaluable_count": primary_table[vid]["evaluable_count"],
                              "unknown_count": primary_table[vid]["unknown_count"],
                              "total_count": primary_table[vid]["total_count"]}
                        for vid in sorted(primary_table)},
    }
    return {
        "path": spec["path"], "score_direction": SCORE_DIRECTION,
        "raw_outcome_state": {vid: dict(sorted(cm.items())) for vid, cm in sorted(raw_data.items())},
        "raw_outcome_state_preserved": True,
        "raw_state_table": raw_state_table,
        "primary_table": primary_table,
        "conservative_diagnostic_table": conservative_table,
        "conservative_sensitivity_diagnostic_table": conservative_table,
        "per_variant": legacy_per_variant,
        "unknown_imputed_as_zero_in_primary": False,
        "total_unknown_count": total_unknown,
        "total_unknown_including_missing_counterparts": total_unknown_including_missing_counterparts,
        "paired_unknown_count": paired_unknown_count,
        "paired_union_cluster_count": len(paired_union_clusters),
        "missing_paired_counterpart_clusters": missing_paired_counterpart_clusters,
        "missing_paired_counterpart_count": missing_paired_counterpart_count,
        "unknown_cluster_ids": unknown_clusters,
        "p2_primary_confirmatory_claim_blocked": p2_blocked,
        "r02_failure_reasons": r02_failure_reasons,
        "partial_with_failures": partial_with_failures,
        "fail_closed_stop": fail_closed_stop,
        "immediate_fail_closed_stop": fail_closed_stop,
        "evaluable_count": evaluable_count,
        "denominators": denominators,
        "diagnostic_counters": {"invalid_with_r4_error_count": sum(variant_invalid_err_count.values()),
                               "per_variant": dict(variant_invalid_err_count)},
        "primary_paired_differences": primary_diffs,
        "primary_paired_complete_cluster_count": len(primary_diffs),
        "conservative_paired_differences": conservative_diffs,
        "primary_contrast": {"pose_variant": "pose_score_top5", "baseline_variant": "baseline_top5",
                             "metric": "top5_success_at_2a", "direction": SCORE_DIRECTION},
        "statistical_scope": scope,
        "confirmatory_claim_allowed": False,
        "confirmatory_claim_authority": "evaluate_annex_hypothesis_family_only",
        "confirmatory_test_eligible": confirmatory_test_eligible,
        "fwer_conditional": True, "fwer_upper_bound": ALPHA_DEFAULT,
        "path_b_diagnostic_only": is_path_b, "diagnostic_only": is_path_b,
        "p_value_used_for_claim_prohibited_in_path_b": is_path_b,
        "sec_top1_status": SEC_TOP1_EXPLORATORY_STATUS,
        "gates": {"G4": "BLOCKED", "G6": "BLOCKED", "R4.1": "BLOCKED",
                  "G_POSE_DIAG": False, "lock1_sealing_allowed": False,
                  "locked_v1_exists": False, "vault_sealed": False,
                  "real_execution_authorized": False},
        "claim_flags": {"affinity_claim": False, "retraining_claim": False,
                        "product_claim": False, "promotion_claim": False,
                        "scientific_validity_green": False},
        "authorized_independent_evaluation_units": 0,
    }


def _exact_integer_differences(differences: Sequence[Any], scale: int) -> list[int]:
    if not _is_int(scale) or scale <= 0:
        _fail(INVALID_PAIRED_DIFFERENCE, "scale must be a positive integer")
    if not isinstance(differences, Sequence) or isinstance(differences, (str, bytes)):
        _fail(INVALID_STATISTICAL_INPUT, "differences must be a sequence")
    return [_as_exact_int(d, scale, f"differences[{i}]")
            for i, d in enumerate(differences)]


def _sign_flip_counts(ints: Sequence[int]) -> dict[int, int]:
    dp: dict[int, int] = {0: 1}
    for d in ints:
        nxt: dict[int, int] = defaultdict(int)
        for s, c in dp.items():
            nxt[s + d] += c
            nxt[s - d] += c
        dp = dict(nxt)
    return dp


def exact_paired_sign_flip_dp(differences: Sequence[Any], *,
                              scale: int = 1,
                              alternative: str = "two-sided",
                              score_direction: str = SCORE_DIRECTION) -> dict[str, Any]:
    """Exact integer DP paired sign-flip test (one-sided and two-sided)."""
    require_score_direction(score_direction)
    if alternative not in ("two-sided", "one-sided", "greater"):
        _fail(INVALID_STATISTICAL_INPUT, f"invalid alternative {alternative!r}")
    ints = _exact_integer_differences(differences, scale)
    n = len(ints)
    if n == 0:
        _fail(INVALID_STATISTICAL_INPUT, "at least one paired difference required")
    observed = sum(ints)
    counts = _sign_flip_counts(ints)
    denom = 1 << n
    one_num = sum(c for s, c in counts.items() if s >= observed)
    two_num = sum(c for s, c in counts.items() if abs(s) >= abs(observed))
    p1 = Fraction(one_num, denom); p2 = Fraction(two_num, denom)
    return {
        "method": "exact_integer_dp_sign_flip", "monte_carlo_used": False,
        "score_direction": SCORE_DIRECTION, "n": n,
        "zero_difference_count": sum(1 for d in ints if d == 0),
        "zero_difference_handling": "included_in_2_pow_n_sign_patterns_zero_contributes_0",
        "scale": scale, "differences_integer": ints, "observed_sum": observed,
        "total_sign_patterns": denom,
        "one_sided_definition": "P(sum(+/-d_i) >= observed_sum) with + meaning pose_score success minus baseline success",
        "two_sided_definition": "P(abs(sum(+/-d_i)) >= abs(observed_sum))",
        "one_sided_numerator": one_num, "one_sided_denominator": denom,
        "two_sided_numerator": two_num, "two_sided_denominator": denom,
        "p_value_one_sided": float(p1), "p_value_two_sided": float(p2),
        "p_value_one_sided_exact": f"{p1.numerator}/{p1.denominator}",
        "p_value_two_sided_exact": f"{p2.numerator}/{p2.denominator}",
        "alternative": alternative,
        "p_value_selected": float(p1 if alternative in ("one-sided", "greater") else p2),
    }


def _holm_adjust(p_values: Sequence[float], alpha: Fraction) -> list[dict[str, Any]]:
    m = len(p_values)
    order = sorted(range(m), key=lambda i: p_values[i])
    adjusted = [0.0] * m
    running = Fraction(0)
    alpha_f = Fraction(str(alpha))
    for rank, idx in enumerate(order, start=1):
        p = Fraction(str(p_values[idx]))
        cand = min(Fraction(1), (m - rank + 1) * p)
        running = max(running, cand)
        adjusted[idx] = float(running)
    return [{"raw_p": p_values[i], "holm_adjusted_p": adjusted[i],
             "adjusted_p_lt_alpha": Fraction(str(adjusted[i])) < alpha_f}
            for i in range(m)]


def _base_result(path: str) -> dict[str, Any]:
    is_path_b = path == PATH_B_UNSEALED_101["path"]
    return {
        "path": path, "score_direction": SCORE_DIRECTION,
        "statistical_scope": SCOPE_PATH_B if is_path_b else SCOPE_PATH_A,
        "diagnostic_only": is_path_b, "path_b_diagnostic_only": is_path_b,
        "p_value_used_for_claim_prohibited_in_path_b": is_path_b,
        "fwer_conditional": True, "fwer_upper_bound": ALPHA_DEFAULT,
        "sec_top1_status": SEC_TOP1_EXPLORATORY_STATUS,
        "gates": {"G4": "BLOCKED", "G6": "BLOCKED", "R4.1": "BLOCKED",
                  "G_POSE_DIAG": False, "lock1_sealing_allowed": False,
                  "locked_v1_exists": False, "vault_sealed": False,
                  "real_execution_authorized": False},
        "claim_flags": {"affinity_claim": False, "retraining_claim": False,
                        "product_claim": False, "promotion_claim": False,
                        "scientific_validity_green": False},
        "authorized_independent_evaluation_units": 0,
    }


def _secondary_skip_entries(sec: Mapping[str, Any], status: str) -> dict[str, Any]:
    out = {}
    for metric_id in sec:
        out[str(metric_id)] = {
            "status": status, "p_value_two_sided": None, "p_value_one_sided": None,
            "raw_p": None, "holm_adjusted_p": None, "adjusted_p_lt_alpha": False,
            "rejected_at_alpha": False, "delta_gt_zero": False,
            "secondary_mean_delta": None,
            "included_in_holm_confirmatory_family": False, "test": None,
        }
    return out


def evaluate_annex_hypothesis_family(primary_differences: Sequence[Any], *,
                                     secondary_differences: Mapping[str, Sequence[Any]] | None = None,
                                     path: str = "PATH_B_UNSEALED_101",
                                     scale: int = 1,
                                     primary_alternative: str = "two-sided",
                                     alpha: float = ALPHA_DEFAULT,
                                     score_direction: str = SCORE_DIRECTION,
                                     path_a_activation_approved: bool = False,
                                     sec_top1_separately_approved: bool = False,
                                     partial_with_failures: bool = False,
                                     min_confirmatory_clusters: int = MIN_CONFIRMATORY_CLUSTERS,
                                     r02_failure_reasons: Sequence[str] | None = None,
                                     fail_closed_stop: bool = False) -> dict[str, Any]:
    require_score_direction(score_direction)
    spec = _get_path_spec(path)
    if isinstance(alpha, bool) or not isinstance(alpha, float) or not math.isfinite(alpha):
        _fail(INVALID_STATISTICAL_INPUT, "alpha must be a finite float")
    if not (0 < alpha < 1):
        _fail(INVALID_STATISTICAL_INPUT, "alpha must be in (0,1)")
    if primary_alternative not in ("two-sided", "one-sided", "greater"):
        _fail(INVALID_STATISTICAL_INPUT, f"invalid alternative {primary_alternative!r}")
    if not isinstance(partial_with_failures, bool):
        _fail(INVALID_STATISTICAL_INPUT, "partial_with_failures must be bool")
    if not isinstance(fail_closed_stop, bool):
        _fail(INVALID_STATISTICAL_INPUT, "fail_closed_stop must be bool")
    if r02_failure_reasons is None:
        reasons: list[str] = []
    elif isinstance(r02_failure_reasons, (str, bytes)) or not isinstance(r02_failure_reasons, Sequence):
        _fail(INVALID_STATISTICAL_INPUT, "r02_failure_reasons must be a sequence of strings")
    else:
        reasons = list(r02_failure_reasons)
        if any(not isinstance(x, str) for x in reasons):
            _fail(INVALID_STATISTICAL_INPUT, "r02_failure_reasons entries must be strings")
    if not _is_int(min_confirmatory_clusters) or min_confirmatory_clusters < MIN_CONFIRMATORY_CLUSTERS:
        _fail(MIN_CONFIRMATORY_CLUSTERS_BELOW_FROZEN_FLOOR,
              f"min_confirmatory_clusters must be an integer >= {MIN_CONFIRMATORY_CLUSTERS}")
    effective_partial = bool(partial_with_failures or reasons)
    official_path = bool(spec["path"] == PATH_A_LOCK1_150["path"]
                         and path_a_activation_approved is True)
    alpha_frozen = bool(alpha == ALPHA_DEFAULT)
    if official_path and not alpha_frozen:
        _fail(NON_FROZEN_CONFIRMATORY_ALPHA,
              f"confirmatory path A requires frozen alpha={ALPHA_DEFAULT}; got {alpha}")
    sec = dict(secondary_differences or {})
    is_path_b = spec["path"] == PATH_B_UNSEALED_101["path"]
    if not isinstance(primary_differences, Sequence) or isinstance(primary_differences, (str, bytes)):
        _fail(INVALID_STATISTICAL_INPUT, "primary_differences must be a sequence")
    n_primary = len(primary_differences)
    denominators = {
        "primary_n": n_primary,
        "secondary": {str(k): (len(v) if isinstance(v, Sequence) and not isinstance(v, (str, bytes)) else None)
                      for k, v in sec.items()},
    }
    base = _base_result(spec["path"])
    base.update({
        "alpha": float(alpha), "alpha_frozen_0_05": alpha_frozen,
        "min_confirmatory_clusters": min_confirmatory_clusters,
        "partial_with_failures": effective_partial,
        "r02_failure_reasons": list(reasons),
        "fail_closed_stop": bool(fail_closed_stop),
        "immediate_fail_closed_stop": bool(fail_closed_stop),
        "denominators": denominators,
        "confirmatory_claim_authority": "evaluate_annex_hypothesis_family",
        "path_a_activation_approved": bool(path_a_activation_approved),
    })
    if "invalid_pose_score" in reasons or fail_closed_stop is True:
        checks = {"path_a_approved": False, "two_sided": False, "delta_gt_zero": False,
                  "p_lt_alpha": False, "partial_with_failures_false": False,
                  "min_clusters_ge_100": False, "alpha_frozen_0_05": alpha_frozen}
        out = dict(base)
        out["partial_with_failures"] = True
        out.update({
            "status": "FAIL_CLOSED_STOP", "primary_outcome": "UNKNOWN",
            "primary_p_value": None, "primary_mean_delta": None,
            "primary_rejected": False, "primary_gate_passed": False,
            "confirmatory_gate_checks": checks, "confirmatory_claim_allowed": False,
            "fail_closed_stop": True, "immediate_fail_closed_stop": True,
            "primary_p_value_two_sided": None, "primary_p_value_one_sided": None,
            "primary_contrast": {"metric": "top5_success_at_2a",
                                 "pose_variant": "pose_score_top5",
                                 "baseline_variant": "baseline_top5",
                                 "alternative": primary_alternative,
                                 "primary_rejected": False, "primary_gate_passed": False,
                                 "p_value_used": None, "mean_delta": None, "test": None},
            "hierarchical_fixed_sequence": {
                "primary_gate_passed": False, "primary_gate_rejected": False,
                "secondary_gate_run": False,
                "secondary_gate_rule": "Holm-Bonferroni only after confirmatory primary gate passes",
                "alpha": float(alpha), "secondary_strict_rule": "adjusted_p < alpha and delta > 0"},
            "secondary_tests": _secondary_skip_entries(sec, "NOT_TESTED_FAIL_CLOSED_STOP"),
            "sec_top1_status": SEC_TOP1_EXPLORATORY_STATUS,
        })
        return out
    if n_primary == 0:
        checks = {"path_a_approved": False, "two_sided": False, "delta_gt_zero": False,
                  "p_lt_alpha": False, "partial_with_failures_false": False,
                  "min_clusters_ge_100": False, "alpha_frozen_0_05": alpha_frozen}
        out = dict(base)
        out.update({
            "status": "NOT_TESTABLE", "primary_outcome": "UNKNOWN",
            "primary_p_value": None, "primary_mean_delta": None,
            "primary_rejected": False, "primary_gate_passed": False,
            "confirmatory_gate_checks": checks, "confirmatory_claim_allowed": False,
            "primary_p_value_two_sided": None, "primary_p_value_one_sided": None,
            "primary_contrast": {"metric": "top5_success_at_2a",
                                 "pose_variant": "pose_score_top5",
                                 "baseline_variant": "baseline_top5",
                                 "alternative": primary_alternative,
                                 "primary_rejected": False, "primary_gate_passed": False,
                                 "p_value_used": None, "mean_delta": None, "test": None},
            "hierarchical_fixed_sequence": {
                "primary_gate_passed": False, "primary_gate_rejected": False,
                "secondary_gate_run": False,
                "secondary_gate_rule": "Holm-Bonferroni only after confirmatory primary gate passes",
                "alpha": float(alpha), "secondary_strict_rule": "adjusted_p < alpha and delta > 0"},
            "secondary_tests": _secondary_skip_entries(sec, "NOT_TESTED_NO_PRIMARY_DATA"),
            "sec_top1_status": SEC_TOP1_EXPLORATORY_STATUS,
        })
        return out
    primary = exact_paired_sign_flip_dp(primary_differences, scale=scale,
                                        alternative=primary_alternative,
                                        score_direction=score_direction)
    ints = primary["differences_integer"]
    mean_frac = Fraction(sum(ints), scale * len(ints))
    mean_delta = float(mean_frac)
    p_two_frac = Fraction(primary["two_sided_numerator"], primary["two_sided_denominator"])
    p_one_frac = Fraction(primary["one_sided_numerator"], primary["one_sided_denominator"])
    p_selected = float(p_one_frac if primary_alternative in ("one-sided", "greater") else p_two_frac)
    alpha_frac = Fraction(str(alpha))
    checks = {
        "path_a_approved": official_path,
        "two_sided": primary_alternative == "two-sided",
        "delta_gt_zero": mean_frac > 0,
        "p_lt_alpha": p_two_frac < alpha_frac,
        "partial_with_failures_false": effective_partial is False,
        "min_clusters_ge_100": n_primary >= min_confirmatory_clusters,
        "alpha_frozen_0_05": alpha_frozen,
    }
    gate_passed = all(checks.values())
    primary_rejected = gate_passed
    confirmatory_allowed = gate_passed
    if gate_passed:
        primary_outcome = "REJECTED"
    elif effective_partial:
        primary_outcome = "UNKNOWN"
    else:
        primary_outcome = "NOT_REJECTED"
    secondary_out: dict[str, Any] = {}
    holm_candidates: list[str] = []
    raw_ps: list[float] = []
    secondary_meta: dict[str, Any] = {}
    untestable_holm_metrics: set[str] = set()
    for metric_id, diffs in sec.items():
        metric = str(metric_id)
        if not gate_passed:
            status = (SEC_TOP1_EXPLORATORY_STATUS
                      if metric == "ANNEX_SEC_TOP1" and not sec_top1_separately_approved
                      else "NOT_TESTED_PRIMARY_GATE_NOT_REJECTED")
            secondary_out[metric] = {
                "status": status, "p_value_two_sided": None, "p_value_one_sided": None,
                "raw_p": None, "holm_adjusted_p": None, "adjusted_p_lt_alpha": False,
                "rejected_at_alpha": False, "delta_gt_zero": False,
                "secondary_mean_delta": None,
                "included_in_holm_confirmatory_family": False, "test": None,
            }
            continue
        if not isinstance(diffs, Sequence) or isinstance(diffs, (str, bytes)) or len(diffs) == 0:
            if metric == "ANNEX_SEC_TOP1" and not sec_top1_separately_approved:
                secondary_out[metric] = {
                    "status": SEC_TOP1_EXPLORATORY_STATUS,
                    "p_value_two_sided": None, "p_value_one_sided": None,
                    "raw_p": None, "holm_adjusted_p": None,
                    "conservative_holm_p": 1.0,
                    "adjusted_p_lt_alpha": False, "rejected_at_alpha": False,
                    "delta_gt_zero": False, "secondary_mean_delta": None,
                    "included_in_holm_confirmatory_family": False, "test": None,
                }
                continue
            secondary_out[metric] = {
                "status": "NOT_TESTABLE", "p_value_two_sided": None, "p_value_one_sided": None,
                "raw_p": 1.0, "holm_adjusted_p": None, "conservative_holm_p": 1.0,
                "adjusted_p_lt_alpha": False, "rejected_at_alpha": False,
                "delta_gt_zero": False, "secondary_mean_delta": None,
                "included_in_holm_confirmatory_family": True, "test": None,
            }
            holm_candidates.append(metric)
            raw_ps.append(1.0)
            secondary_meta[metric] = False
            untestable_holm_metrics.add(metric)
            continue
        res = exact_paired_sign_flip_dp(diffs, scale=scale, alternative="two-sided",
                                        score_direction=score_direction)
        s_ints = res["differences_integer"]
        s_mean = Fraction(sum(s_ints), scale * len(s_ints))
        s_delta_positive = s_mean > 0
        if metric == "ANNEX_SEC_TOP1" and not sec_top1_separately_approved:
            status = SEC_TOP1_EXPLORATORY_STATUS
            included = False
        else:
            status = "PENDING_HOLM"
            included = True
        secondary_out[metric] = {
            "status": status, "p_value_two_sided": res["p_value_two_sided"],
            "p_value_one_sided": res["p_value_one_sided"],
            "raw_p": res["p_value_two_sided"], "holm_adjusted_p": None,
            "adjusted_p_lt_alpha": False, "rejected_at_alpha": False,
            "delta_gt_zero": s_delta_positive, "secondary_mean_delta": float(s_mean),
            "included_in_holm_confirmatory_family": included, "test": res,
        }
        if included:
            holm_candidates.append(metric)
            raw_ps.append(res["p_value_two_sided"])
            secondary_meta[metric] = s_delta_positive
    secondary_gate_run = bool(gate_passed and holm_candidates)
    if gate_passed and holm_candidates:
        holm = _holm_adjust(raw_ps, float(alpha))
        alpha_frac = Fraction(str(alpha))
        for metric, h in zip(holm_candidates, holm):
            strict_adj = Fraction(str(h["holm_adjusted_p"])) < alpha_frac
            if metric in untestable_holm_metrics:
                rejected = False
            else:
                rejected = bool(strict_adj and secondary_meta[metric])
            updates = {
                "holm_adjusted_p": h["holm_adjusted_p"],
                "adjusted_p_lt_alpha": bool(strict_adj) if metric not in untestable_holm_metrics else False,
                "rejected_at_alpha": rejected,
                "status": "REJECTED" if rejected else "NOT_REJECTED",
            }
            if metric in untestable_holm_metrics:
                updates.update({
                    "status": "NOT_TESTABLE",
                    "holm_adjusted_p": 1.0,
                    "conservative_holm_p": 1.0,
                    "adjusted_p_lt_alpha": False,
                    "rejected_at_alpha": False,
                })
            secondary_out[metric].update(updates)
    out = dict(base)
    out.update({
        "status": "TESTED", "primary_outcome": primary_outcome,
        "primary_p_value": p_selected, "primary_mean_delta": mean_delta,
        "primary_p_value_two_sided": float(p_two_frac),
        "primary_p_value_one_sided": float(p_one_frac),
        "primary_rejected": primary_rejected,
        "primary_gate_passed": gate_passed,
        "confirmatory_gate_checks": checks,
        "confirmatory_claim_allowed": confirmatory_allowed,
        "primary_contrast": {
            "metric": "top5_success_at_2a", "pose_variant": "pose_score_top5",
            "baseline_variant": "baseline_top5", "alternative": primary_alternative,
            "primary_rejected": primary_rejected, "primary_gate_passed": gate_passed,
            "p_value_used": p_selected, "mean_delta": mean_delta, "test": primary,
        },
        "hierarchical_fixed_sequence": {
            "primary_gate_passed": gate_passed,
            "primary_gate_rejected": primary_rejected,
            "secondary_gate_run": secondary_gate_run,
            "secondary_gate_rule": "Holm-Bonferroni only after confirmatory primary gate passes",
            "alpha": float(alpha),
            "secondary_strict_rule": "adjusted_p < alpha and delta > 0",
        },
        "secondary_tests": secondary_out,
        "sec_top1_status": (SEC_TOP1_EXPLORATORY_STATUS if not sec_top1_separately_approved
                            else "SEPARATELY_APPROVED_SECONDARY_ONLY"),
    })
    return out
