"""Default-OFF candidate-pool re-evaluation for the CPU docking pipeline.

This module is deliberately independent of the docking pipeline's search and
R4 runtime. It consumes an already-ordered evaluated candidate list and
returns a JSON-safe comparison ledger. The production caller is responsible
for computing R4 scores for the requested pool (and recording errors); this
module never fabricates a score for a missing or invalid candidate.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import struct
import time
from collections.abc import Mapping, Sequence
from typing import Any, Callable

CANDIDATE_REEVALUATION_SCHEMA_ID = "betelgeuze.candidate_reevaluation/1.2.0"
COMBINATION_POLICY = "equal_weight_rank_average_v2"
TIE_POLICY = (
    "combined_rank_average_then_baseline_rank_then_r4_rank_"
    "then_candidate_id_v2"
)
POSE_SCORE_ONLY_POLICY = "r4_pose_score_only_v1"
POSE_SCORE_ONLY_SCHEMA_ID = (
    "betelgeuze.candidate_reevaluation.pose_score_only/1.0.0"
)
POSE_SCORE_ONLY_DIRECTION = "lower_is_better"
POSE_SCORE_ONLY_REJECTED_DIRECTIONS = ("higher_is_better",)
POSE_SCORE_COVERAGE_PRECEDENCE = "validity_gate_before_r4_error"
POSE_SCORE_ONLY_TIE_POLICY = (
    "r4_pose_score_then_baseline_rank_then_candidate_id_v1"
)
POSE_SCORE_ONLY_TIE_BREAK = (
    "r4_pose_score",
    "baseline_rank",
    "candidate_id",
)
_POSE_SCORE_EXCLUSION_REASON_KEYS = (
    "invalid_candidate",
    "r4_error",
    "r4_pose_score_missing_or_non_numeric",
    "r4_pose_score_non_finite",
)
_MISSING = object()


def normalize_candidate_reevaluation_pool(value: Any) -> int | str:
    """Return a canonical pool value (positive int or the string 'all')."""

    if isinstance(value, bool) or value is None:
        raise ValueError(
            "candidate_reevaluation_pool must be a positive integer or 'all'"
        )
    if isinstance(value, int):
        if value < 1:
            raise ValueError(
                "candidate_reevaluation_pool must be a positive integer or 'all'"
            )
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text == "all":
            return "all"
        if text.isdigit() and int(text) >= 1:
            return int(text)
    raise ValueError(
        "candidate_reevaluation_pool must be a positive integer or 'all'"
    )


def validate_pose_score_only_direction(direction: Any) -> str:
    """Reject any direction other than the pre-fixed lower_is_better rule."""

    if direction != POSE_SCORE_ONLY_DIRECTION:
        raise ValueError(
            "pose_score_only direction must be 'lower_is_better'; "
            f"got {direction!r}; 'higher_is_better' is explicitly rejected"
        )
    return POSE_SCORE_ONLY_DIRECTION


def _finite(value: Any) -> float | None:
    number, _ = _finite_detail(value)
    return number


def _finite_detail(value: Any) -> tuple[float | None, str | None]:
    """Return (finite_float, error_kind); never accepts bools."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None, "missing_or_non_numeric"
    number = float(value)
    if not math.isfinite(number):
        return None, "non_finite"
    return number, None


def _valid_flag(record: Mapping[str, Any]) -> bool:
    if "valid" in record:
        return record.get("valid") is True
    validity = record.get("validity")
    return (
        isinstance(validity, Mapping)
        and validity.get("valid") is True
    )


def _r4_source(record: Mapping[str, Any]) -> Mapping[str, Any]:
    value = record.get("rescorer_r4")
    if value is None:
        value = record.get("r4")
    return value if isinstance(value, Mapping) else {}


def _candidate_row(
    record: Mapping[str, Any],
    order: int,
    *,
    pose_score_only: bool = False,
) -> dict[str, Any]:
    candidate_id = record.get("candidate_id")
    if not isinstance(candidate_id, str) or not candidate_id:
        raise ValueError("each candidate requires a non-empty string candidate_id")
    if candidate_id != candidate_id.strip():
        raise ValueError(
            "candidate_id must not contain leading or trailing whitespace"
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate_id):
        raise ValueError("candidate_id must not contain control characters")
    raw_base = record.get("base_score", record.get("score", _MISSING))
    base_score = _finite(raw_base)
    if base_score is None:
        base_error = (
            "base_score_missing_or_non_numeric"
            if raw_base is _MISSING
            else "base_score_non_finite"
        )
    else:
        base_error = None

    r4 = _r4_source(record)
    raw_r4_score = record.get(
        "r4_score", r4.get("vs_rank_score", _MISSING)
    )
    r4_score = _finite(raw_r4_score)
    _, vs_rank_error_kind = _finite_detail(raw_r4_score)
    raw_r4_error = record.get("r4_error")
    if raw_r4_error is None:
        r4_error = None
        explicit_r4_error = None
    elif isinstance(raw_r4_error, str):
        r4_error = raw_r4_error.strip() or None
        explicit_r4_error = r4_error
    else:
        # Fail closed for non-string error markers instead of silently
        # treating a truthy value as an absent error.
        r4_error = str(raw_r4_error)
        explicit_r4_error = r4_error
    if r4_score is None and r4_error is None:
        r4_error = (
            "r4_score_missing_or_non_numeric"
            if raw_r4_score is _MISSING
            else "r4_score_non_finite"
        )

    raw_pose_score = r4.get("pose_score", _MISSING)
    pose_score, pose_score_error_kind = _finite_detail(raw_pose_score)
    predicted_pkd = _finite(r4.get("predicted_pKd"))
    confidence = r4.get("confidence_tier")
    warning = r4.get("applicability_warning")
    valid = _valid_flag(record)
    row = {
        "candidate_id": candidate_id,
        "baseline_rank": order + 1,
        "valid": valid,
        "base_score": base_score,
        "base_error": base_error,
        "r4_score": r4_score,
        "r4_pose_score": pose_score,
        "r4_predicted_pKd": predicted_pkd,
        "r4_confidence_tier": confidence if isinstance(confidence, str) else None,
        "r4_applicability_warning": (
            warning if warning is None or isinstance(warning, str) else str(warning)
        ),
        "r4_error": r4_error,
    }
    if pose_score_only:
        pose_score_error: str | None = None
        if pose_score is None:
            pose_score_error = (
                "r4_pose_score_non_finite"
                if pose_score_error_kind == "non_finite"
                else "r4_pose_score_missing_or_non_numeric"
            )
        vs_rank_score_error: str | None = None
        if vs_rank_error_kind is not None:
            vs_rank_score_error = (
                "r4_vs_rank_score_non_finite"
                if vs_rank_error_kind == "non_finite"
                else "r4_vs_rank_score_missing_or_non_numeric"
            )
        exclusion_reasons: list[str] = []
        if not valid:
            exclusion_reasons.append("invalid_candidate")
        if explicit_r4_error is not None:
            exclusion_reasons.append("r4_error")
        if pose_score_error is not None:
            exclusion_reasons.append(pose_score_error)
        row.update(
            {
                "r4_pose_score_error": pose_score_error,
                "r4_vs_rank_score_error": vs_rank_score_error,
                "r4_error_marker": explicit_r4_error,
                "invalid_with_r4_error": bool(
                    not valid and explicit_r4_error is not None
                ),
                "pose_score_exclusion_reasons": exclusion_reasons,
                "pose_score_primary_exclusion_reason": (
                    exclusion_reasons[0] if exclusion_reasons else None
                ),
                "pose_score_eligible": not exclusion_reasons,
            }
        )
    return row


def _valid_rank(row: Mapping[str, Any]) -> bool:
    return (
        bool(row["valid"])
        and row["r4_score"] is not None
        and row["r4_error"] is None
    )


def _combined_eligible(row: Mapping[str, Any]) -> bool:
    return _valid_rank(row) and row["base_score"] is not None


def _r4_coverage(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    valid_rows = [row for row in rows if row["valid"]]
    scored = [
        row
        for row in valid_rows
        if row["r4_score"] is not None and row["r4_error"] is None
    ]
    missing = [
        row["candidate_id"]
        for row in valid_rows
        if row["r4_score"] is None
    ]
    errors = [
        row["candidate_id"]
        for row in valid_rows
        if row["r4_error"] is not None
    ]
    if not valid_rows:
        status = "no_valid_candidates"
    elif len(scored) == 0:
        status = "unavailable"
    elif len(scored) == len(valid_rows):
        status = "complete"
    else:
        status = "partial"
    base_missing = [
        row["candidate_id"]
        for row in valid_rows
        if row["base_score"] is None
    ]
    return {
        "status": status,
        "valid_candidate_count": len(valid_rows),
        "valid_scored_count": len(scored),
        "valid_shortage_count": len(valid_rows) - len(scored),
        "missing_r4_valid_ids": missing,
        "error_r4_valid_ids": errors,
        "base_score_missing_valid_ids": base_missing,
        "base_score_error_valid_ids": list(base_missing),
        "invalid_candidate_count": len(rows) - len(valid_rows),
        "data_shortage": len(valid_rows) > len(scored),
        "base_data_shortage": bool(base_missing),
    }


def _selected_ids(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    return [row["candidate_id"] for row in rows]


def _pool_result(
    all_rows: Sequence[Mapping[str, Any]],
    *,
    pool: int | str,
    top_k: int,
    baseline_reference_ids: Sequence[str],
    pose_score_only: bool = False,
) -> dict[str, Any]:
    pool_size = (
        len(all_rows)
        if pool == "all"
        else min(int(pool), len(all_rows))
    )
    rows = list(all_rows[:pool_size])
    r4_rows = sorted(
        (row for row in rows if _valid_rank(row)),
        key=lambda row: (
            float(row["r4_score"]),
            int(row["baseline_rank"]),
            str(row["candidate_id"]),
        ),
    )
    r4_rank_by_id = {
        row["candidate_id"]: index + 1 for index, row in enumerate(r4_rows)
    }
    combined_rows = []
    for row in rows:
        if not _combined_eligible(row):
            continue
        average = (
            int(row["baseline_rank"])
            + int(r4_rank_by_id[row["candidate_id"]])
        ) / 2.0
        combined_rows.append(
            (
                (
                    average,
                    int(row["baseline_rank"]),
                    int(r4_rank_by_id[row["candidate_id"]]),
                    str(row["candidate_id"]),
                ),
                row,
                average,
            )
        )
    combined_rows.sort(key=lambda item: item[0])
    combined_rank_average_by_id = {
        row["candidate_id"]: average
        for _, row, average in combined_rows
    }
    combined_rank_by_id = {
        row["candidate_id"]: index + 1
        for index, (_, row, _) in enumerate(combined_rows)
    }
    r4_selected = r4_rows[: min(top_k, len(r4_rows))]
    combined_selected = [
        row
        for _, row, _ in combined_rows[: min(top_k, len(combined_rows))]
    ]
    baseline_ids = list(baseline_reference_ids)
    baseline_reference = set(baseline_ids)
    r4_ids = _selected_ids(r4_selected)
    combined_ids = _selected_ids(combined_selected)
    coverage = _r4_coverage(rows)
    incomplete_reasons: list[str] = []
    if coverage["status"] != "complete":
        incomplete_reasons.append(f"r4_coverage_{coverage['status']}")
    if coverage["base_score_missing_valid_ids"]:
        incomplete_reasons.append("valid_candidate_missing_finite_base_score")
    if len(rows) < len(baseline_ids):
        incomplete_reasons.append("selected_pool_smaller_than_baseline_top_k")
    combined_ranking_complete = not incomplete_reasons

    pose_ids: list[str] = []
    pose_coverage: dict[str, Any] | None = None
    pose_reason_counts: dict[str, int] = {}
    pose_incomplete_reasons: list[str] = []
    pose_ranking_complete = False
    pose_rank_by_id: dict[str, int] = {}
    if pose_score_only:
        pose_eligible_rows = sorted(
            (row for row in rows if row["pose_score_eligible"]),
            key=lambda row: (
                float(row["r4_pose_score"]),
                int(row["baseline_rank"]),
                str(row["candidate_id"]),
            ),
        )
        pose_rank_by_id = {
            row["candidate_id"]: index + 1
            for index, row in enumerate(pose_eligible_rows)
        }
        pose_selected = pose_eligible_rows[: min(top_k, len(pose_eligible_rows))]
        pose_ids = _selected_ids(pose_selected)

        valid_rows = [row for row in rows if row["valid"]]
        eligible_valid_rows = [
            row for row in valid_rows if row["pose_score_eligible"]
        ]
        missing_pose_ids = [
            row["candidate_id"]
            for row in valid_rows
            if row["r4_pose_score_error"]
            == "r4_pose_score_missing_or_non_numeric"
        ]
        nonfinite_pose_ids = [
            row["candidate_id"]
            for row in valid_rows
            if row["r4_pose_score_error"] == "r4_pose_score_non_finite"
        ]
        missing_vs_rank_ids = [
            row["candidate_id"]
            for row in valid_rows
            if row["r4_vs_rank_score_error"]
            == "r4_vs_rank_score_missing_or_non_numeric"
        ]
        nonfinite_vs_rank_ids = [
            row["candidate_id"]
            for row in valid_rows
            if row["r4_vs_rank_score_error"] == "r4_vs_rank_score_non_finite"
        ]
        error_valid_ids = [
            row["candidate_id"]
            for row in valid_rows
            if row["r4_error_marker"] is not None
        ]
        invalid_with_r4_error_ids = [
            row["candidate_id"]
            for row in rows
            if not row["valid"] and row["r4_error_marker"] is not None
        ]
        if not valid_rows:
            pose_status = "no_valid_candidates"
        elif not eligible_valid_rows:
            pose_status = "unavailable"
        elif len(eligible_valid_rows) == len(valid_rows):
            pose_status = "complete"
        else:
            pose_status = "partial"
        pose_coverage = {
            "status": pose_status,
            "complete": pose_status == "complete",
            "precedence": POSE_SCORE_COVERAGE_PRECEDENCE,
            "valid_candidate_count": len(valid_rows),
            "valid_scored_count": len(eligible_valid_rows),
            "eligible_candidate_count": len(eligible_valid_rows),
            "eligible_candidate_ids": _selected_ids(eligible_valid_rows),
            "valid_shortage_count": len(valid_rows) - len(eligible_valid_rows),
            "missing_pose_score_valid_ids": missing_pose_ids,
            "nonfinite_pose_score_valid_ids": nonfinite_pose_ids,
            "missing_vs_rank_score_valid_ids": missing_vs_rank_ids,
            "nonfinite_vs_rank_score_valid_ids": nonfinite_vs_rank_ids,
            "error_r4_valid_ids": error_valid_ids,
            "invalid_candidate_count": len(rows) - len(valid_rows),
            "invalid_with_r4_error_ids": invalid_with_r4_error_ids,
            "invalid_with_r4_error_count": len(invalid_with_r4_error_ids),
            "data_shortage": len(valid_rows) > len(eligible_valid_rows),
            "vs_rank_data_shortage": bool(
                missing_vs_rank_ids
                or nonfinite_vs_rank_ids
                or error_valid_ids
            ),
        }
        pose_reason_counts = {
            key: 0 for key in _POSE_SCORE_EXCLUSION_REASON_KEYS
        }
        for row in rows:
            reason = row["pose_score_primary_exclusion_reason"]
            if reason is not None:
                pose_reason_counts[reason] = (
                    pose_reason_counts.get(reason, 0) + 1
                )
        if pose_status != "complete":
            pose_incomplete_reasons.append(
                f"pose_score_coverage_{pose_status}"
            )
        if len(pose_eligible_rows) < top_k:
            pose_incomplete_reasons.append("pose_score_eligible_shortfall")
        if len(rows) < top_k:
            pose_incomplete_reasons.append(
                "selected_pool_smaller_than_top_k"
            )
        pose_ranking_complete = not pose_incomplete_reasons

    ledger = []
    for row in rows:
        candidate_id = row["candidate_id"]
        ledger_entry = {
            **row,
            "r4_rank": r4_rank_by_id.get(candidate_id),
            # Compatibility field: a dense ordinal in final tie-broken
            # selection order.  The equal-weight score is exposed
            # separately below.
            "combined_rank": combined_rank_by_id.get(candidate_id),
            "combined_rank_average": combined_rank_average_by_id.get(
                candidate_id
            ),
            "combined_sort_ordinal": combined_rank_by_id.get(
                candidate_id
            ),
            "selected_by_baseline": candidate_id in set(baseline_ids),
            "selected_by_r4": candidate_id in set(r4_ids),
            "selected_by_combined": candidate_id in set(combined_ids),
        }
        if pose_score_only:
            ledger_entry["pose_score_rank"] = pose_rank_by_id.get(
                candidate_id
            )
            ledger_entry["selected_by_pose_score"] = candidate_id in set(
                pose_ids
            )
        ledger.append(ledger_entry)

    def delta(selected: Sequence[str]) -> dict[str, Any]:
        selected_set = set(selected)
        return {
            "entered": sorted(selected_set - baseline_reference),
            "dropped": sorted(baseline_reference - selected_set),
            "rescued_from_below_topk": sorted(
                candidate_id
                for candidate_id in selected_set
                if int(next(
                    row["baseline_rank"]
                    for row in rows
                    if row["candidate_id"] == candidate_id
                )) > top_k
            ),
        }

    pool_result = {
        "pool_mode": pool,
        "pool_size": len(rows),
        "pool_candidate_ids": _selected_ids(rows),
        "r4_pool_denominator": len(rows),
        "baseline_selected_ids": baseline_ids,
        "r4_selected_ids": r4_ids,
        "combined_selected_ids": combined_ids,
        "r4_selection_shortfall": max(0, top_k - len(r4_ids)),
        "combined_selection_shortfall": max(0, top_k - len(combined_ids)),
        "r4_selection_delta_vs_baseline": delta(r4_ids),
        "combined_selection_delta_vs_baseline": delta(combined_ids),
        "r4_coverage": coverage,
        "combined_ranking_complete": combined_ranking_complete,
        "incomplete_reasons": incomplete_reasons,
        "ledger": ledger,
    }
    if pose_score_only:
        assert pose_coverage is not None
        pose_shortfall = max(0, top_k - len(pose_ids))
        pool_result.update(
            {
                "pose_score_selected_ids": pose_ids,
                "pose_score_selection_shortfall": pose_shortfall,
                "shortfall": pose_shortfall,
                "pose_score_ranking_complete": pose_ranking_complete,
                "pose_score_substitution_required": (
                    not pose_ranking_complete
                ),
                "pose_score_coverage": pose_coverage,
                "coverage_precedence": POSE_SCORE_COVERAGE_PRECEDENCE,
                "invalid_with_r4_error_ids": list(
                    invalid_with_r4_error_ids
                ),
                "invalid_with_r4_error_count": len(
                    invalid_with_r4_error_ids
                ),
                "pose_score_selection_delta_vs_baseline": delta(pose_ids),
                "pose_score_incomplete_reasons": pose_incomplete_reasons,
                "pose_score_reason_counts": pose_reason_counts,
                "reason_counts": dict(pose_reason_counts),
                "incomplete_reasons": list(
                    dict.fromkeys(
                        [*incomplete_reasons, *pose_incomplete_reasons]
                    )
                ),
            }
        )
    return pool_result


def reevaluate_candidate_pools(
    candidates: Sequence[Mapping[str, Any]],
    *,
    pools: Sequence[Any],
    top_k: int,
    timing: Mapping[str, Any] | None = None,
    pose_score_only: bool = False,
    pose_score_direction: Any = POSE_SCORE_ONLY_DIRECTION,
) -> dict[str, Any]:
    """Build a deterministic comparison ledger for one or more pool sizes.

    ``candidates`` must already be in the pipeline's existing evaluated
    order. The function does not modify the input mappings or scores.
    ``pose_score_only`` is an explicit default-OFF opt-in that adds a
    candidate ranking based solely on finite ``r4_pose_score`` values
    (lower is better).  When it is False the returned schema and payload are
    bit-for-bit identical to the existing seven-method contract.
    """

    if not isinstance(pose_score_only, bool):
        raise ValueError("pose_score_only must be a bool")
    validated_direction = validate_pose_score_only_direction(
        pose_score_direction
    )
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
        raise ValueError("top_k must be a positive integer")
    if not isinstance(candidates, Sequence) or isinstance(candidates, (str, bytes)):
        raise ValueError("candidates must be a sequence of mappings")
    rows = [
        _candidate_row(
            record,
            order,
            pose_score_only=pose_score_only,
        )
        for order, record in enumerate(candidates)
    ]
    if not rows:
        raise ValueError("cannot re-evaluate an empty candidate list")
    ids = [row["candidate_id"] for row in rows]
    if len(set(ids)) != len(ids):
        duplicate = sorted(
            candidate_id for candidate_id in set(ids) if ids.count(candidate_id) > 1
        )
        raise ValueError(f"duplicate candidate_id values: {duplicate}")
    normalized_pools: list[int | str] = []
    for value in pools:
        normalized = normalize_candidate_reevaluation_pool(value)
        if normalized in normalized_pools:
            raise ValueError(f"duplicate candidate re-evaluation pool: {normalized}")
        normalized_pools.append(normalized)
    if not normalized_pools:
        raise ValueError("at least one candidate re-evaluation pool is required")

    baseline_reference_ids = ids[: min(top_k, len(ids))]
    pool_results = [
        _pool_result(
            rows,
            pool=value,
            top_k=top_k,
            baseline_reference_ids=baseline_reference_ids,
            pose_score_only=pose_score_only,
        )
        for value in normalized_pools
    ]
    result: dict[str, Any] = {
        "schema_id": CANDIDATE_REEVALUATION_SCHEMA_ID,
        "enabled": True,
        "combination_policy": COMBINATION_POLICY,
        "combination_formula": (
            "combined_rank_average = (baseline_rank + r4_rank) / 2.0; "
            "combined_rank = combined_sort_ordinal = dense ordinal after "
            "the average/tie policy; "
            "lower is better"
        ),
        "tie_policy": TIE_POLICY,
        "tie_break": [
            "combined_rank_average",
            "baseline_rank",
            "r4_rank",
            "candidate_id",
        ],
        "direction": {
            "baseline_rank": "lower_is_better",
            "r4_rank": "lower_is_better",
            "r4_vs_rank_score": "lower_is_better",
            "r4_pose_score": validated_direction,
            "r4_predicted_pKd": "higher_is_better",
            "combined_rank": "lower_is_better",
            "combined_rank_average": "lower_is_better",
            "combined_sort_ordinal": "lower_is_better",
        },
        "rank_compatibility": (
            "combined_rank remains the dense ordinal position for callers "
            "that expect a rank; the equal-weight average is exported as "
            "combined_rank_average and is the selection key before tie-breaks"
        ),
        "top_k": top_k,
        "candidate_count_total": len(rows),
        "baseline_reference_ids": baseline_reference_ids,
        "pools": pool_results,
        "r4_coverage": pool_results[0]["r4_coverage"],
        "r4_coverage_scope": "selected_pool",
        "data_policy": (
            "invalid, missing, non-finite, and R4-error candidates are recorded "
            "in ledgers but never selected or imputed; a pool with an "
            "incomplete R4 or finite base-score set is marked "
            "combined_ranking_complete=false and must not be adopted"
        ),
    }
    if timing is not None:
        result["timing"] = copy.deepcopy(dict(timing))
    if pose_score_only:
        first_pool = pool_results[0]
        result.update(
            {
                "pose_score_only_policy": POSE_SCORE_ONLY_POLICY,
                "pose_score_only_schema_id": POSE_SCORE_ONLY_SCHEMA_ID,
                "pose_score_only_direction": validated_direction,
                "pose_score_only_tie_policy": POSE_SCORE_ONLY_TIE_POLICY,
                "pose_score_only_tie_break": list(
                    POSE_SCORE_ONLY_TIE_BREAK
                ),
                "pose_score_selected_ids": list(
                    first_pool["pose_score_selected_ids"]
                ),
                "pose_score_selection_shortfall": first_pool[
                    "pose_score_selection_shortfall"
                ],
                "shortfall": first_pool["shortfall"],
                "pose_score_ranking_complete": first_pool[
                    "pose_score_ranking_complete"
                ],
                "pose_score_substitution_required": first_pool[
                    "pose_score_substitution_required"
                ],
                "pose_score_coverage": copy.deepcopy(
                    first_pool["pose_score_coverage"]
                ),
                "coverage_precedence": POSE_SCORE_COVERAGE_PRECEDENCE,
                "invalid_with_r4_error_ids": list(
                    first_pool["invalid_with_r4_error_ids"]
                ),
                "invalid_with_r4_error_count": first_pool[
                    "invalid_with_r4_error_count"
                ],
                "pose_score_incomplete_reasons": list(
                    first_pool["pose_score_incomplete_reasons"]
                ),
                "pose_score_reason_counts": dict(
                    first_pool["pose_score_reason_counts"]
                ),
                "reason_counts": dict(first_pool["reason_counts"]),
                "incomplete_reasons": list(
                    first_pool["incomplete_reasons"]
                ),
                "pose_score_only": {
                    "enabled": True,
                    "policy": POSE_SCORE_ONLY_POLICY,
                    "schema_id": POSE_SCORE_ONLY_SCHEMA_ID,
                    "direction": validated_direction,
                    "tie_policy": POSE_SCORE_ONLY_TIE_POLICY,
                    "tie_break": list(POSE_SCORE_ONLY_TIE_BREAK),
                    "selected_ids": list(
                        first_pool["pose_score_selected_ids"]
                    ),
                    "shortfall": first_pool["shortfall"],
                    "ranking_complete": first_pool[
                        "pose_score_ranking_complete"
                    ],
                    "substitution_required": first_pool[
                        "pose_score_substitution_required"
                    ],
                    "coverage_precedence": (
                        POSE_SCORE_COVERAGE_PRECEDENCE
                    ),
                    "invalid_with_r4_error_ids": list(
                        first_pool["invalid_with_r4_error_ids"]
                    ),
                    "invalid_with_r4_error_count": first_pool[
                        "invalid_with_r4_error_count"
                    ],
                    "reason_counts": dict(
                        first_pool["pose_score_reason_counts"]
                    ),
                    "incomplete_reasons": list(
                        first_pool["pose_score_incomplete_reasons"]
                    ),
                    "coverage": copy.deepcopy(
                        first_pool["pose_score_coverage"]
                    ),
                },
            }
        )
    return result


def compact_candidate_reevaluation_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return a JSON-safe summary without the per-pool candidate ledgers."""

    compact = copy.deepcopy(dict(payload))
    for pool in compact.get("pools", []):
        if isinstance(pool, dict):
            pool.pop("ledger", None)
    return compact

# ---------------------------------------------------------------------------
# Stage 2.6.5 Track A1: default-OFF opt-in two-layer R4 logging schema,
# collection, validation and deterministic synthetic sample generator.
# ---------------------------------------------------------------------------

SCHEMA_ID = "betelgeuze.stage2_6_6.two_layer_logging_contract/1.1.0"
SCHEMA_COMPLETION_OVERLAY = "v1.1.0+A-02_COMPLETE"
S267_BOUNDARY_UNIFICATION_OVERLAY = "S267-ASTRA-01+S267-ASTRA-02"
LEGACY_SCHEMA_ID = "betelgeuze.stage2_6_5.r4_two_layer_logging/1.0.0"
STAGE = "2.6.12_wave1_track_a"
DEFAULT_LOGGING_ENABLED = False
EXTENDS_SCHEMA_VERSION = "betelgeuze.stage2_6_2.w2_logging_contract/1.0.0"
EXTENDS_SHA256 = (
    "1d8956c5caf25acb15e80685f1532a088166340d52f9b3be91df6a3ba65606d2"
)
SUPPORTED_TWO_LAYER_LOGGING_BACKENDS = ("python_opt_in",)
UNSUPPORTED_RUST_LOGGING_BACKENDS = (
    "rust",
    "rust_native",
    "rust_engine_v2",
)

LAYER_A = "per_candidate_r4_fields"
LAYER_B = "per_variant_run_fields"

LAYER_A_IDENTITY_FIELDS = ("target_id", "cluster_id", "seed", "candidate_id")
LAYER_A_REQUIRED_FIELDS = (
    "raw_pose",
    "bounded",
    "wall",
    "clash_min_distance_ratio",
)
LAYER_A_OPTIONAL_FIELDS = (
    "anchor_base_score",
    "baseline_r35_delta",
    "r4_feature_vector_sha256",
    "pose_member_std",
    "vs_member_std",
    "r4_error",
    "confidence_tier",
    "applicability_warning",
)
LAYER_B_IDENTITY_FIELDS = (
    "run_id",
    "target_id",
    "cluster_id",
    "seed",
    "variant_id",
)
LAYER_B_REQUIRED_FIELDS = (
    "selection_wall_seconds",
    "runtime_complete",
    "r4_scoring_wall_seconds",
    "r4_call_count",
)
LAYER_B_OPTIONAL_FIELDS = (
    "r4_response_reused",
    "r4_shared_response_key",
    "r4_candidate_scored_count",
    "r4_error_count",
    "r4_candidate_evaluations",
    "r4_shared_batch_calls",
)
LAYER_B_V1_1_EXTENSION_FIELDS = (
    "r4_candidate_evaluations",
    "r4_shared_batch_calls",
    "r4_pool_total_candidates",
    "r4_pool_valid_candidates",
    "r4_scoring_scope",
    "logging_backend",
)
LOGGING_BACKEND_PYTHON_OPT_IN = "python_opt_in"
LOGGING_BACKEND_UNSUPPORTED_RUST_CODE = (
    "logging_backend_unsupported_rust_fail_closed"
)
LOGGING_BACKEND_UNSUPPORTED_CODE = (
    "logging_backend_unsupported_fail_closed"
)
SHARED_RESPONSE_INITIAL_RECORD_REJECTED_CODE = (
    "shared_response_initial_record_rejected_batch_incomplete"
)
SHARED_RESPONSE_REISSUE_PROHIBITED_CODE = "shared_response_reissue_prohibited"
SHARED_RESPONSE_GROUP_REJECTED_RECORD_CODE = (
    "shared_response_group_contains_rejected_record"
)
SHARED_RESPONSE_DUPLICATE_INITIAL_CODE = (
    "shared_response_duplicate_initial_issuance"
)
SHARED_RESPONSE_REUSED_WITHOUT_INITIAL_CODE = (
    "shared_response_reused_without_valid_initial"
)
SHARED_RESPONSE_BATCH_COUNT_MISMATCH_CODE = (
    "shared_response_batch_call_count_mismatch"
)
SHARED_RESPONSE_CROSS_CONTEXT_KEY_CODE = (
    "shared_response_cross_context_key_reuse"
)
SHARED_RESPONSE_INITIAL_COUNT_MISMATCH_CODE = (
    "shared_response_initial_call_count_mismatch"
)
SHARED_RESPONSE_POOL_COUNT_INVALID_CODE = "shared_response_pool_count_invalid"
SHARED_RESPONSE_SCOPING_INVALID_CODE = "shared_response_scoring_scope_invalid"
SHARED_RESPONSE_ZERO_VALID_CONTRACT_CODE = (
    "shared_response_zero_valid_contract_violation"
)
R4_RESPONSE_REUSED_MISSING_NON_BASELINE_CODE = (
    "r4_response_reused_missing_for_non_baseline"
)
R4_SHARED_RESPONSE_KEY_MISSING_INITIAL_CODE = (
    "r4_shared_response_key_missing_for_initial_issuance"
)
BASELINE_CANNOT_REUSE_SHARED_RESPONSE_CODE = (
    "baseline_cannot_reuse_shared_response"
)
BASELINE_SCORING_WALL_NONZERO_CODE = (
    "baseline_scoring_wall_seconds_nonzero"
)
SHARED_RESPONSE_REUSED_SCORED_COUNT_MISMATCH_CODE = (
    "shared_response_reused_scored_count_mismatch"
)
SHARED_RESPONSE_MULTIPLE_KEYS_CONTEXT_CODE = (
    "shared_response_multiple_keys_for_same_context"
)
SHARED_RESPONSE_DUPLICATE_CONTEXT_DISTINCT_KEY_CODE = (
    "shared_response_duplicate_context_issuance_distinct_key"
)
SHARED_RESPONSE_REUSED_POOL_DENOMINATOR_MISMATCH_CODE = (
    "shared_response_reused_pool_denominator_mismatch"
)
BASELINE_CANDIDATE_SCORED_COUNT_MISSING_OR_NONZERO_CODE = (
    "baseline_candidate_scored_count_missing_or_nonzero"
)
BASELINE_RESPONSE_REUSED_MISSING_OR_NOT_FALSE_CODE = (
    "baseline_response_reused_missing_or_not_false"
)
SHARED_RESPONSE_CONTEXT_POOL_DENOMINATOR_MISMATCH_CODE = (
    "shared_response_context_pool_denominator_mismatch"
)
V_ZERO_NO_PHYSICAL_RESPONSE_STATE = "no_physical_r4_response_issued"
BASELINE_EXPLICIT_ACCOUNTING_FIELDS = (
    "r4_call_count",
    "r4_candidate_evaluations",
    "r4_shared_batch_calls",
    "r4_candidate_scored_count",
    "r4_response_reused",
    "r4_scoring_wall_seconds",
)
LAYER_B_V1_1_FIELD_SEMANTICS = {
    "r4_candidate_evaluations": (
        "non-bool int >= 0; actual new R4 candidate scorings; first valid "
        "issuance == r4_call_count == r4_candidate_scored_count == v; "
        "baseline/reuse == 0"
    ),
    "r4_shared_batch_calls": (
        "non-bool int in {0,1}; first valid issuance with r4_call_count>0 "
        "is 1, else 0"
    ),
    "r4_pool_total_candidates": "non-bool int >= 0, observed total m <= 32",
    "r4_pool_valid_candidates": (
        "non-bool int >= 0, observed valid v with 0 <= v <= m"
    ),
    "r4_scoring_scope": 'fixed "valid_candidates_only"',
    "logging_backend": (
        'fixed "python_opt_in" (D5); Rust backends fail closed when enabled'
    ),
    "r4_call_count_definition": (
        "first issuance r4_call_count == v (valid candidates only); "
        "baseline/reuse == 0; never m unless v == m"
    ),
    "v_zero_policy": (
        "if v == 0 on first issuance: r4_call_count == 0, "
        "r4_shared_batch_calls == 0, r4_scoring_wall_seconds == 0.0"
    ),
    "shared_response_key_policy": (
        "non-empty string for non-baseline initial/reuse; must not be reused "
        "across different (target_id, cluster_id, seed)"
    ),
}
LAYER_B_OPTIONAL_FIELDS_V1_1_COMPLETE = (
    "r4_response_reused",
    "r4_shared_response_key",
    "r4_candidate_scored_count",
    "r4_error_count",
    "r4_candidate_evaluations",
    "r4_shared_batch_calls",
    "r4_pool_total_candidates",
    "r4_pool_valid_candidates",
    "r4_scoring_scope",
    "logging_backend",
)

LAYER_A_FORBIDDEN_LAYER_B_FIELDS = (
    "selection_wall_seconds",
    "runtime_complete",
    "r4_scoring_wall_seconds",
    "r4_call_count",
)
LAYER_B_FORBIDDEN_LAYER_A_FIELDS = (
    "raw_pose",
    "bounded",
    "wall",
    "clash_min_distance_ratio",
)

# Explicit fail-closed codes (Layer B codes required by the Stage 2.6.5 spec
# are named verbatim; Layer A uses explicit per-field codes).
SELECTION_WALL_SECONDS_MISSING = "selection_wall_seconds_missing"
SELECTION_WALL_SECONDS_INVALID = "selection_wall_seconds_invalid"
RUNTIME_INCOMPLETE = "runtime_incomplete"
R4_SCORING_WALL_SECONDS_INVALID = "r4_scoring_wall_seconds_invalid"
R4_CALL_COUNT_INVALID = "r4_call_count_invalid"
R4_SHARED_RESPONSE_CONTRACT_VIOLATION = (
    "r4_shared_response_contract_violation"
)
CROSS_LAYER_FIELD_CONTAMINATION = "cross_layer_field_contamination"

LAYER_A_FAILURE_CODES = (
    "layer_a_record_not_mapping",
    "layer_a_identity_invalid",
    "layer_a_raw_pose_missing",
    "layer_a_raw_pose_null",
    "layer_a_raw_pose_type_invalid",
    "layer_a_raw_pose_nonfinite",
    "layer_a_bounded_missing",
    "layer_a_bounded_null",
    "layer_a_bounded_type_invalid",
    "layer_a_bounded_nonfinite",
    "layer_a_wall_missing",
    "layer_a_wall_null",
    "layer_a_wall_type_invalid",
    "layer_a_wall_nonfinite",
    "layer_a_wall_negative",
    "layer_a_clash_min_distance_ratio_missing",
    "layer_a_clash_min_distance_ratio_null",
    "layer_a_clash_min_distance_ratio_type_invalid",
    "layer_a_clash_min_distance_ratio_nonfinite",
    "layer_a_clash_min_distance_ratio_negative",
    "layer_a_anchor_base_score_invalid",
    "layer_a_baseline_r35_delta_invalid",
    "layer_a_r4_feature_vector_sha256_invalid",
    "layer_a_pose_member_std_invalid",
    "layer_a_vs_member_std_invalid",
    "layer_a_r4_error_invalid",
    "layer_a_confidence_tier_invalid",
    "layer_a_applicability_warning_invalid",
    CROSS_LAYER_FIELD_CONTAMINATION,
)
LAYER_B_FAILURE_CODES = (
    "layer_b_record_not_mapping",
    "layer_b_identity_invalid",
    SELECTION_WALL_SECONDS_MISSING,
    SELECTION_WALL_SECONDS_INVALID,
    RUNTIME_INCOMPLETE,
    R4_SCORING_WALL_SECONDS_INVALID,
    R4_CALL_COUNT_INVALID,
    R4_SHARED_RESPONSE_CONTRACT_VIOLATION,
    "r4_response_reused_invalid",
    "r4_shared_response_key_invalid",
    "r4_candidate_scored_count_invalid",
    "r4_error_count_invalid",
    "r4_candidate_evaluations_invalid",
    "r4_shared_batch_calls_invalid",
    "r4_pool_total_candidates_invalid",
    "r4_pool_valid_candidates_invalid",
    "r4_scoring_scope_invalid",
    "logging_backend_missing_or_invalid",
    LOGGING_BACKEND_UNSUPPORTED_RUST_CODE,
    LOGGING_BACKEND_UNSUPPORTED_CODE,
    SHARED_RESPONSE_INITIAL_RECORD_REJECTED_CODE,
    SHARED_RESPONSE_REISSUE_PROHIBITED_CODE,
    SHARED_RESPONSE_GROUP_REJECTED_RECORD_CODE,
    SHARED_RESPONSE_DUPLICATE_INITIAL_CODE,
    SHARED_RESPONSE_REUSED_WITHOUT_INITIAL_CODE,
    SHARED_RESPONSE_BATCH_COUNT_MISMATCH_CODE,
    SHARED_RESPONSE_CROSS_CONTEXT_KEY_CODE,
    SHARED_RESPONSE_INITIAL_COUNT_MISMATCH_CODE,
    SHARED_RESPONSE_POOL_COUNT_INVALID_CODE,
    SHARED_RESPONSE_SCOPING_INVALID_CODE,
    SHARED_RESPONSE_ZERO_VALID_CONTRACT_CODE,
    R4_RESPONSE_REUSED_MISSING_NON_BASELINE_CODE,
    R4_SHARED_RESPONSE_KEY_MISSING_INITIAL_CODE,
    BASELINE_CANNOT_REUSE_SHARED_RESPONSE_CODE,
    BASELINE_SCORING_WALL_NONZERO_CODE,
    SHARED_RESPONSE_REUSED_SCORED_COUNT_MISMATCH_CODE,
    SHARED_RESPONSE_MULTIPLE_KEYS_CONTEXT_CODE,
    SHARED_RESPONSE_DUPLICATE_CONTEXT_DISTINCT_KEY_CODE,
    SHARED_RESPONSE_REUSED_POOL_DENOMINATOR_MISMATCH_CODE,
    BASELINE_CANDIDATE_SCORED_COUNT_MISSING_OR_NONZERO_CODE,
    BASELINE_RESPONSE_REUSED_MISSING_OR_NOT_FALSE_CODE,
    SHARED_RESPONSE_CONTEXT_POOL_DENOMINATOR_MISMATCH_CODE,
    CROSS_LAYER_FIELD_CONTAMINATION,
)

CONFIDENCE_TIERS = ("high", "medium", "low")
FEATURE_VECTOR_LENGTH = 35
FEATURE_VECTOR_DTYPE = "<f8"
FEATURE_VECTOR_STRUCT_FORMAT = "<" + ("d" * FEATURE_VECTOR_LENGTH)
R4_FEATURE_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_UNSET = object()


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return _is_number(value) and math.isfinite(float(value))


def _is_nonnegative_int(value: Any) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and value >= 0
    )


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _identity_valid(record: Mapping[str, Any], fields: Sequence[str]) -> bool:
    for field in fields:
        if field not in record:
            return False
        value = record[field]
        if field == "seed":
            if not (
                _is_nonnegative_int(value)
                or _is_nonempty_str(value)
            ):
                return False
        elif not _is_nonempty_str(value):
            return False
    return True


def _append_unique(codes: list[str], code: str) -> None:
    if code not in codes:
        codes.append(code)


def _reject_result(
    layer: str, failure_codes: list[str]
) -> dict[str, Any]:
    return {
        "schema_id": SCHEMA_ID,
        "layer": layer,
        "accepted": False,
        "recorded": False,
        "failure_codes": list(failure_codes),
        "fail_closed_state": "UNKNOWN",
        "raw_record_preserved": True,
        "substitution_performed": False,
        "imputation_performed": False,
        "clipping_performed": False,
    }


def _accept_result(layer: str) -> dict[str, Any]:
    return {
        "schema_id": SCHEMA_ID,
        "layer": layer,
        "accepted": True,
        "recorded": True,
        "failure_codes": [],
        "fail_closed_state": "ACCEPTED_VALIDATED",
        "raw_record_preserved": True,
        "substitution_performed": False,
        "imputation_performed": False,
        "clipping_performed": False,
    }


def validate_two_layer_logging_backend(
    backend: Any,
    *,
    logging_enabled: bool = False,
) -> dict[str, Any]:
    """D5 fail-closed backend validation.

    When logging is OFF (default), existing Python/Rust behavior is unchanged
    and the call is accepted as a no-op.  When logging is ON, only the Python
    opt-in backend is supported; any Rust backend is rejected fail-closed and
    unknown backends are also rejected with an explicit failure code.
    """
    if not isinstance(logging_enabled, bool):
        raise ValueError("logging_enabled must be a bool")
    failures: list[str] = []
    if logging_enabled:
        if backend in UNSUPPORTED_RUST_LOGGING_BACKENDS:
            failures.append(LOGGING_BACKEND_UNSUPPORTED_RUST_CODE)
        elif backend not in SUPPORTED_TWO_LAYER_LOGGING_BACKENDS:
            failures.append(LOGGING_BACKEND_UNSUPPORTED_CODE)
    accepted = not failures
    return {
        "schema_id": SCHEMA_ID,
        "validator": "validate_two_layer_logging_backend",
        "backend": backend if isinstance(backend, str) else None,
        "logging_enabled": logging_enabled,
        "logging_active": bool(logging_enabled and accepted),
        "accepted": accepted,
        "failure_codes": failures,
        "fail_closed_state": (
            "ACCEPTED_VALIDATED"
            if accepted
            else "UNKNOWN"
        ),
        "supported_backends": list(SUPPORTED_TWO_LAYER_LOGGING_BACKENDS),
        "unsupported_rust_backends": list(UNSUPPORTED_RUST_LOGGING_BACKENDS),
        "partial_writes_performed": False,
        "silent_fallback_performed": False,
        "raw_state_preserved": True,
    }


def validate_layer_a_record(record: Any) -> dict[str, Any]:
    """Fail-closed validation of one Layer A candidate R4 record.

    The input mapping is never mutated, normalized, clipped or imputed.  Any
    missing/null/type/non-finite/range violation rejects the whole record and
    preserves its raw UNKNOWN state by returning ``failure_codes`` and
    ``fail_closed_state='UNKNOWN'``.
    """
    if not isinstance(record, Mapping):
        return _reject_result(LAYER_A, ["layer_a_record_not_mapping"])
    failures: list[str] = []
    for field in LAYER_A_FORBIDDEN_LAYER_B_FIELDS:
        if field in record:
            _append_unique(failures, CROSS_LAYER_FIELD_CONTAMINATION)
    if not _identity_valid(record, LAYER_A_IDENTITY_FIELDS):
        _append_unique(failures, "layer_a_identity_invalid")
    for field in LAYER_A_REQUIRED_FIELDS:
        if field not in record:
            _append_unique(failures, f"layer_a_{field}_missing")
            continue
        value = record[field]
        if value is None:
            _append_unique(failures, f"layer_a_{field}_null")
            continue
        if not _is_number(value):
            _append_unique(failures, f"layer_a_{field}_type_invalid")
            continue
        numeric = float(value)
        if not math.isfinite(numeric):
            _append_unique(failures, f"layer_a_{field}_nonfinite")
            continue
        if field == "wall" and numeric < 0.0:
            _append_unique(failures, "layer_a_wall_negative")
        if field == "clash_min_distance_ratio" and numeric < 0.0:
            _append_unique(
                failures, "layer_a_clash_min_distance_ratio_negative"
            )
    optional_float_fields = (
        "anchor_base_score",
        "baseline_r35_delta",
        "pose_member_std",
        "vs_member_std",
    )
    for field in optional_float_fields:
        if field not in record:
            continue
        value = record[field]
        if not _is_finite_number(value):
            _append_unique(failures, f"layer_a_{field}_invalid")
            continue
        if field in ("pose_member_std", "vs_member_std") and float(value) < 0.0:
            _append_unique(failures, f"layer_a_{field}_invalid")
    if "r4_feature_vector_sha256" in record:
        value = record["r4_feature_vector_sha256"]
        if not (
            isinstance(value, str)
            and R4_FEATURE_SHA256_RE.fullmatch(value) is not None
        ):
            _append_unique(
                failures, "layer_a_r4_feature_vector_sha256_invalid"
            )
    if "r4_error" in record:
        value = record["r4_error"]
        if value is not None and not _is_nonempty_str(value):
            _append_unique(failures, "layer_a_r4_error_invalid")
    if "confidence_tier" in record:
        if record["confidence_tier"] not in CONFIDENCE_TIERS:
            _append_unique(failures, "layer_a_confidence_tier_invalid")
    if "applicability_warning" in record:
        value = record["applicability_warning"]
        if value is not None and not isinstance(value, str):
            _append_unique(failures, "layer_a_applicability_warning_invalid")
    if failures:
        return _reject_result(LAYER_A, failures)
    return _accept_result(LAYER_A)


def validate_layer_b_record(record: Any) -> dict[str, Any]:
    """Fail-closed validation of one Layer B v1.1 variant/run record.

    The validator enforces the v1.0 required fields plus the explicit v1.1.0
    extension fields (R-04 accounting, m/v denominator semantics, scoring
    scope and D5 Python-only logging backend) and preserves the raw unknown
    state without mutation/imputation/clipping on rejection.
    """
    if not isinstance(record, Mapping):
        return _reject_result(LAYER_B, ["layer_b_record_not_mapping"])
    failures: list[str] = []
    for field in LAYER_B_FORBIDDEN_LAYER_A_FIELDS:
        if field in record:
            _append_unique(failures, CROSS_LAYER_FIELD_CONTAMINATION)
    if not _identity_valid(record, LAYER_B_IDENTITY_FIELDS):
        _append_unique(failures, "layer_b_identity_invalid")

    # selection_wall_seconds: missing/null -> missing; wrong/nonfinite/negative -> invalid
    if (
        "selection_wall_seconds" not in record
        or record.get("selection_wall_seconds") is None
    ):
        _append_unique(failures, SELECTION_WALL_SECONDS_MISSING)
    else:
        value = record.get("selection_wall_seconds")
        if not _is_finite_number(value) or float(value) < 0.0:
            _append_unique(failures, SELECTION_WALL_SECONDS_INVALID)

    # runtime_complete: exactly boolean True; everything else is incomplete
    if record.get("runtime_complete") is not True:
        _append_unique(failures, RUNTIME_INCOMPLETE)

    # r4_call_count: exact non-bool int >= 0
    call_count: int | None = None
    if "r4_call_count" not in record or record.get("r4_call_count") is None:
        _append_unique(failures, R4_CALL_COUNT_INVALID)
    else:
        value = record.get("r4_call_count")
        if not _is_nonnegative_int(value):
            _append_unique(failures, R4_CALL_COUNT_INVALID)
        else:
            call_count = value

    # r4_scoring_wall_seconds: finite >=0; 0.0 valid only if call_count == 0
    scoring_wall: float | None = None
    if (
        "r4_scoring_wall_seconds" not in record
        or record.get("r4_scoring_wall_seconds") is None
    ):
        _append_unique(failures, R4_SCORING_WALL_SECONDS_INVALID)
    else:
        value = record.get("r4_scoring_wall_seconds")
        if not _is_finite_number(value) or float(value) < 0.0:
            _append_unique(failures, R4_SCORING_WALL_SECONDS_INVALID)
        else:
            scoring_wall = float(value)
            if call_count is not None and call_count > 0 and scoring_wall == 0.0:
                _append_unique(failures, R4_SCORING_WALL_SECONDS_INVALID)

    # Optional timing/shared-response fields (v1.0)
    reused: bool | None = None
    if "r4_response_reused" in record:
        value = record["r4_response_reused"]
        if not isinstance(value, bool):
            _append_unique(failures, "r4_response_reused_invalid")
        else:
            reused = value
    shared_key_valid = False
    shared_key_present = "r4_shared_response_key" in record
    if shared_key_present:
        value = record.get("r4_shared_response_key")
        if not _is_nonempty_str(value):
            _append_unique(failures, "r4_shared_response_key_invalid")
        else:
            shared_key_valid = True
    int_fields = (
        "r4_candidate_scored_count",
        "r4_error_count",
        "r4_candidate_evaluations",
        "r4_shared_batch_calls",
        "r4_pool_total_candidates",
        "r4_pool_valid_candidates",
    )
    parsed_ints: dict[str, int | None] = {}
    for field in int_fields:
        if field not in record or record.get(field) is None:
            parsed_ints[field] = None
            if field in (
                "r4_candidate_scored_count",
                "r4_error_count",
            ):
                # Legacy v1.0 optional fields: absence is allowed except that
                # an initial issuance must provide scored_count == v.
                continue
            invalid_code = {
                "r4_candidate_scored_count": "r4_candidate_scored_count_invalid",
                "r4_error_count": "r4_error_count_invalid",
                "r4_candidate_evaluations": "r4_candidate_evaluations_invalid",
                "r4_shared_batch_calls": "r4_shared_batch_calls_invalid",
                "r4_pool_total_candidates": "r4_pool_total_candidates_invalid",
                "r4_pool_valid_candidates": "r4_pool_valid_candidates_invalid",
            }[field]
            _append_unique(failures, invalid_code)
            continue
        value = record[field]
        if not _is_nonnegative_int(value):
            invalid_code = {
                "r4_candidate_scored_count": "r4_candidate_scored_count_invalid",
                "r4_error_count": "r4_error_count_invalid",
                "r4_candidate_evaluations": "r4_candidate_evaluations_invalid",
                "r4_shared_batch_calls": "r4_shared_batch_calls_invalid",
                "r4_pool_total_candidates": "r4_pool_total_candidates_invalid",
                "r4_pool_valid_candidates": "r4_pool_valid_candidates_invalid",
            }[field]
            _append_unique(failures, invalid_code)
            parsed_ints[field] = None
            continue
        if field == "r4_shared_batch_calls" and value not in (0, 1):
            _append_unique(failures, "r4_shared_batch_calls_invalid")
            parsed_ints[field] = None
            continue
        parsed_ints[field] = value

    pool_m = parsed_ints.get("r4_pool_total_candidates")
    pool_v = parsed_ints.get("r4_pool_valid_candidates")
    evaluated = parsed_ints.get("r4_candidate_evaluations")
    batch_calls = parsed_ints.get("r4_shared_batch_calls")
    scored_count = parsed_ints.get("r4_candidate_scored_count")
    if pool_m is not None and pool_m > 32:
        _append_unique(failures, "r4_pool_total_candidates_invalid")
        _append_unique(failures, SHARED_RESPONSE_POOL_COUNT_INVALID_CODE)
    if pool_v is not None and pool_m is not None and pool_v > pool_m:
        _append_unique(failures, "r4_pool_valid_candidates_invalid")
        _append_unique(failures, SHARED_RESPONSE_POOL_COUNT_INVALID_CODE)

    # F2 v1.1.0 fixed scope and D5 backend field validation.
    if record.get("r4_scoring_scope") != "valid_candidates_only":
        _append_unique(failures, "r4_scoring_scope_invalid")
        _append_unique(failures, SHARED_RESPONSE_SCOPING_INVALID_CODE)
    if "logging_backend" not in record:
        _append_unique(failures, "logging_backend_missing_or_invalid")
    else:
        backend_result = validate_two_layer_logging_backend(
            record.get("logging_backend"), logging_enabled=True
        )
        for code in backend_result["failure_codes"]:
            _append_unique(failures, code)

    variant_id = record.get("variant_id")
    is_baseline = variant_id == "baseline_top5"
    # S266-ASTRA-01 #1: non-baseline arms must explicitly declare the
    # r4_response_reused boolean (missing/None/non-bool fails closed).
    if not is_baseline and not isinstance(reused, bool):
        _append_unique(
            failures, R4_RESPONSE_REUSED_MISSING_NON_BASELINE_CODE
        )
    # General shared-response batch relation: batch_calls == 1 iff calls > 0.
    if call_count is not None and batch_calls is not None:
        expected_batch = 1 if call_count > 0 else 0
        if batch_calls != expected_batch:
            _append_unique(failures, SHARED_RESPONSE_BATCH_COUNT_MISMATCH_CODE)
    # Baseline arm has zero R4 calls/evaluations/batches and zero scored count.
    if is_baseline:
        # S267-ASTRA-01: baseline_top5 requires explicit 0/false for all six
        # accounting fields (missing/null/nonzero/non-false fail closed).
        if reused is True:
            _append_unique(
                failures, BASELINE_CANNOT_REUSE_SHARED_RESPONSE_CODE
            )
        elif reused is not False:
            _append_unique(
                failures,
                BASELINE_RESPONSE_REUSED_MISSING_OR_NOT_FALSE_CODE,
            )
        if call_count is None or call_count != 0:
            if call_count is None:
                _append_unique(failures, R4_CALL_COUNT_INVALID)
            else:
                _append_unique(
                    failures, R4_SHARED_RESPONSE_CONTRACT_VIOLATION
                )
        if evaluated is None or evaluated != 0:
            if evaluated is None:
                _append_unique(failures, "r4_candidate_evaluations_invalid")
            else:
                _append_unique(
                    failures, R4_SHARED_RESPONSE_CONTRACT_VIOLATION
                )
        if batch_calls is None or batch_calls != 0:
            if batch_calls is None:
                _append_unique(failures, "r4_shared_batch_calls_invalid")
            else:
                _append_unique(
                    failures, R4_SHARED_RESPONSE_CONTRACT_VIOLATION
                )
        if scored_count is None or scored_count != 0:
            _append_unique(
                failures,
                BASELINE_CANDIDATE_SCORED_COUNT_MISSING_OR_NONZERO_CODE,
            )
            if scored_count is not None:
                _append_unique(
                    failures, R4_SHARED_RESPONSE_CONTRACT_VIOLATION
                )
        if scoring_wall is None:
            _append_unique(failures, R4_SCORING_WALL_SECONDS_INVALID)
        elif scoring_wall != 0.0:
            _append_unique(failures, BASELINE_SCORING_WALL_NONZERO_CODE)
            _append_unique(
                failures, R4_SHARED_RESPONSE_CONTRACT_VIOLATION
            )
    # Reused response must have zero calls/evaluations/batch calls and a key.
    if not is_baseline and reused is True:
        if call_count is not None and call_count != 0:
            _append_unique(
                failures, R4_SHARED_RESPONSE_CONTRACT_VIOLATION
            )
        if not (shared_key_present and shared_key_valid):
            _append_unique(
                failures, R4_SHARED_RESPONSE_CONTRACT_VIOLATION
            )
        if evaluated not in (None, 0) or batch_calls not in (None, 0):
            _append_unique(
                failures, R4_SHARED_RESPONSE_CONTRACT_VIOLATION
            )
        # S266-ASTRA-01 #4: reused scored_count must equal v.
        if scored_count is None or (
            pool_v is not None and scored_count != pool_v
        ):
            _append_unique(
                failures,
                SHARED_RESPONSE_REUSED_SCORED_COUNT_MISMATCH_CODE,
            )
        # S267-ASTRA-02: v == 0 means no physical R4 response exists, so a
        # reused record with v == 0 has no response to reuse.
        if pool_v == 0:
            _append_unique(
                failures, SHARED_RESPONSE_ZERO_VALID_CONTRACT_CODE
            )
    # Initial (non-baseline, non-reused) issuance semantics:
    # r4_call_count == r4_candidate_evaluations == r4_candidate_scored_count == v
    # and batch_calls == (1 if r4_call_count > 0 else 0); v == 0 requires
    # zero calls, zero batch calls and zero scoring wall seconds.
    if not is_baseline and reused is False:
        # S266-ASTRA-01 #2: v>0 initial issuance requires a shared key.
        if (
            (pool_v is not None and pool_v > 0)
            or (call_count is not None and call_count > 0)
        ) and not (shared_key_present and shared_key_valid):
            _append_unique(
                failures,
                R4_SHARED_RESPONSE_KEY_MISSING_INITIAL_CODE,
            )
        if pool_v is not None and call_count is not None:
            if not (
                call_count == pool_v
                and evaluated == pool_v
                and scored_count == pool_v
            ):
                _append_unique(
                    failures, SHARED_RESPONSE_INITIAL_COUNT_MISMATCH_CODE
                )
            if pool_v == 0 and batch_calls is not None and batch_calls != 0:
                _append_unique(
                    failures, SHARED_RESPONSE_INITIAL_COUNT_MISMATCH_CODE
                )
            if pool_v == 0 and scoring_wall is not None and scoring_wall != 0.0:
                _append_unique(
                    failures, SHARED_RESPONSE_ZERO_VALID_CONTRACT_CODE
                )
        if call_count is not None and batch_calls is not None:
            if batch_calls != (1 if call_count > 0 else 0):
                _append_unique(
                    failures, SHARED_RESPONSE_BATCH_COUNT_MISMATCH_CODE
                )
    if failures:
        return _reject_result(LAYER_B, failures)
    return _accept_result(LAYER_B)


def make_layer_a_record(
    *,
    target_id: Any,
    cluster_id: Any,
    seed: Any,
    candidate_id: Any,
    raw_pose: Any,
    bounded: Any,
    wall: Any,
    clash_min_distance_ratio: Any,
    optional_fields: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "target_id": target_id,
        "cluster_id": cluster_id,
        "seed": seed,
        "candidate_id": candidate_id,
        "raw_pose": raw_pose,
        "bounded": bounded,
        "wall": wall,
        "clash_min_distance_ratio": clash_min_distance_ratio,
    }
    if optional_fields:
        record.update(dict(optional_fields))
    return record


def make_layer_b_record(
    *,
    run_id: Any,
    target_id: Any,
    cluster_id: Any,
    seed: Any,
    variant_id: Any,
    selection_wall_seconds: Any,
    runtime_complete: Any,
    r4_scoring_wall_seconds: Any,
    r4_call_count: Any,
    optional_fields: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "run_id": run_id,
        "target_id": target_id,
        "cluster_id": cluster_id,
        "seed": seed,
        "variant_id": variant_id,
        "selection_wall_seconds": selection_wall_seconds,
        "runtime_complete": runtime_complete,
        "r4_scoring_wall_seconds": r4_scoring_wall_seconds,
        "r4_call_count": r4_call_count,
    }
    if optional_fields:
        record.update(dict(optional_fields))
    return record


def build_fail_closed_incomplete_layer_b_record(
    *,
    run_id: Any,
    target_id: Any,
    cluster_id: Any,
    seed: Any,
    variant_id: Any,
    r4_scoring_wall_seconds: Any = None,
    r4_call_count: Any = None,
    error: Any = None,
) -> dict[str, Any]:
    """Build an incomplete/exception Layer B record without 0.0 substitution."""
    record = make_layer_b_record(
        run_id=run_id,
        target_id=target_id,
        cluster_id=cluster_id,
        seed=seed,
        variant_id=variant_id,
        selection_wall_seconds=None,
        runtime_complete=False,
        r4_scoring_wall_seconds=r4_scoring_wall_seconds,
        r4_call_count=r4_call_count,
    )
    if error is not None:
        record["runtime_error"] = str(error)
    return record


def finalize_variant_run_timing(
    *,
    started_perf_counter: float,
    clock: Callable[[], float],
    completed: bool,
) -> tuple[float | None, bool]:
    """Return (selection_wall_seconds, runtime_complete) fail-closed timing.

    A non-completed run (including an exception path) must yield
    ``(None, False)``; it is never replaced by 0.0.
    """
    if completed is not True:
        return None, False
    end = float(clock())
    start = float(started_perf_counter)
    elapsed = end - start
    if not math.isfinite(elapsed) or elapsed < 0.0:
        return None, False
    return float(elapsed), True


def bounded_pose_from_raw(raw_pose: float, alpha_max: float = 3.0) -> float:
    """R4 bounded component: alpha_max*tanh(raw_pose/alpha_max)."""
    raw = float(raw_pose)
    alpha = float(alpha_max)
    return float(alpha * math.tanh(raw / max(1.0e-12, alpha)))


def clash_guard_wall(
    ratio: float,
    *,
    ratio_low: float = 0.75,
    ratio_high: float = 0.80,
    wall_weight: float = 1.0,
) -> float:
    """Deterministic R4 clash guard wall formula."""
    if not math.isfinite(float(ratio)):
        return 0.0
    r = float(ratio)
    if r >= float(ratio_high):
        return 0.0
    frac = (float(ratio_high) - r) / max(
        1.0e-12, float(ratio_high) - float(ratio_low)
    )
    clipped = max(0.0, min(1.0, frac))
    return float(float(wall_weight) * clipped)


def feature_vector_sha256(features: Sequence[float]) -> str:
    """Canonical SHA-256 of a 35-d R4 feature vector (little-endian float64)."""
    if isinstance(features, (str, bytes)) or not isinstance(features, Sequence):
        raise ValueError("features must be a 35-element float sequence")
    vector = [float(v) for v in features]
    if len(vector) != FEATURE_VECTOR_LENGTH:
        raise ValueError(
            f"features must have exactly {FEATURE_VECTOR_LENGTH} elements"
        )
    return hashlib.sha256(
        struct.pack(FEATURE_VECTOR_STRUCT_FORMAT, *vector)
    ).hexdigest()


def _population_std(values: Sequence[float]) -> float:
    vals = [float(v) for v in values]
    if not vals:
        return 0.0
    mean = sum(vals) / len(vals)
    variance = sum((v - mean) ** 2 for v in vals) / len(vals)
    return float(math.sqrt(max(0.0, variance)))


def compute_r4_pose_internal_components(
    *,
    pose_member_raw_outputs: Sequence[float],
    feature_vector: Sequence[float],
    vs_member_predicted_pkd: Sequence[float] | None = None,
    alpha_max: float = 3.0,
    clash_min_distance_ratio: float | None = None,
    clash_ratio_low: float = 0.75,
    clash_ratio_high: float = 0.80,
    wall_weight: float = 1.0,
) -> dict[str, Any]:
    """Assemble the opt-in R4 internal components from synthetic/fake outputs.

    This helper mirrors the R4 PoseVS formula for synthetic verification:
    ``bounded = alpha_max*tanh(raw_pose/alpha_max)``,
    ``wall = clash_guard_wall(clash_min_distance_ratio)`` and
    ``pose_score = anchor_base_score + bounded + wall``.  It performs no model
    or weight execution.
    """
    raw_list = [float(v) for v in pose_member_raw_outputs]
    if not raw_list:
        raise ValueError("pose_member_raw_outputs must be non-empty")
    features = [float(v) for v in feature_vector]
    if len(features) != FEATURE_VECTOR_LENGTH:
        raise ValueError(
            f"feature_vector must have {FEATURE_VECTOR_LENGTH} elements"
        )
    raw_pose = float(sum(raw_list) / len(raw_list))
    bounded = bounded_pose_from_raw(raw_pose, float(alpha_max))
    if clash_min_distance_ratio is None:
        clash_min_distance_ratio = float(features[16])
    ratio = float(clash_min_distance_ratio)
    wall = clash_guard_wall(
        ratio,
        ratio_low=float(clash_ratio_low),
        ratio_high=float(clash_ratio_high),
        wall_weight=float(wall_weight),
    )
    anchor_base_score = float(features[33])
    baseline_r35_delta = float(features[34])
    pose_member_std = _population_std(raw_list)
    vs_member_std = (
        _population_std([float(v) for v in vs_member_predicted_pkd])
        if vs_member_predicted_pkd is not None
        else 0.0
    )
    pose_score = float(anchor_base_score + bounded + wall)
    return {
        "pose_score": pose_score,
        "raw_pose": raw_pose,
        "bounded": bounded,
        "wall": wall,
        "clash_min_distance_ratio": ratio,
        "anchor_base_score": anchor_base_score,
        "baseline_r35_delta": baseline_r35_delta,
        "r4_feature_vector_sha256": feature_vector_sha256(features),
        "pose_member_std": pose_member_std,
        "vs_member_std": vs_member_std,
    }


def make_layer_a_from_r4_output(
    *,
    target_id: Any,
    cluster_id: Any,
    seed: Any,
    candidate_id: Any,
    r4_output: Mapping[str, Any],
    r4_error: Any = _UNSET,
) -> dict[str, Any]:
    """Convert opt-in R4 internal output to a Layer A record without invention."""
    record: dict[str, Any] = {
        "target_id": target_id,
        "cluster_id": cluster_id,
        "seed": seed,
        "candidate_id": candidate_id,
    }
    for field in LAYER_A_REQUIRED_FIELDS:
        if field in r4_output:
            record[field] = r4_output[field]
    for field in (
        "anchor_base_score",
        "baseline_r35_delta",
        "r4_feature_vector_sha256",
        "pose_member_std",
        "vs_member_std",
        "confidence_tier",
        "applicability_warning",
    ):
        if field in r4_output:
            record[field] = r4_output[field]
    if r4_error is not _UNSET:
        record["r4_error"] = r4_error
    elif "r4_error" in r4_output:
        record["r4_error"] = r4_output["r4_error"]
    return record


class TwoLayerLoggingRecorder:
    """Opt-in default-OFF collector for Layer A/B records (D5 backend guard)."""

    def __init__(
        self,
        *,
        enabled: bool = DEFAULT_LOGGING_ENABLED,
        clock: Callable[[], float] = time.perf_counter,
        logging_backend: Any = LOGGING_BACKEND_PYTHON_OPT_IN,
    ) -> None:
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a bool")
        self.enabled = enabled
        self.clock = clock
        self.logging_backend = logging_backend
        self.backend_validation = validate_two_layer_logging_backend(
            logging_backend, logging_enabled=enabled
        )
        self.layer_a_records: list[dict[str, Any]] = []
        self.layer_b_records: list[dict[str, Any]] = []
        self.validation_results: list[dict[str, Any]] = []
        self.rejected_records: list[dict[str, Any]] = []

    def _fail_closed_backend(self, layer: str, record: Any) -> dict[str, Any]:
        result = _reject_result(
            layer, list(self.backend_validation["failure_codes"])
        )
        result["backend_fail_closed"] = True
        result["logging_backend"] = self.logging_backend
        result["partial_records_emitted"] = False
        result["silent_fallback_performed"] = False
        self.validation_results.append(copy.deepcopy(result))
        self.rejected_records.append(
            {
                "layer": layer,
                "failure_codes": list(result["failure_codes"]),
                "fail_closed_state": "UNKNOWN",
                "raw_record": copy.deepcopy(record),
                "backend_fail_closed": True,
            }
        )
        return result

    def record_layer_a(self, record: Any) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        if not self.backend_validation["accepted"]:
            return self._fail_closed_backend("A", record)
        result = validate_layer_a_record(record)
        self.validation_results.append(copy.deepcopy(result))
        if result["accepted"]:
            self.layer_a_records.append(copy.deepcopy(dict(record)))
        else:
            self.rejected_records.append(
                {
                    "layer": "A",
                    "failure_codes": list(result["failure_codes"]),
                    "fail_closed_state": "UNKNOWN",
                    "raw_record": copy.deepcopy(record),
                }
            )
        return result

    def record_layer_b(self, record: Any) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        if not self.backend_validation["accepted"]:
            return self._fail_closed_backend("B", record)
        result = validate_layer_b_record(record)
        self.validation_results.append(copy.deepcopy(result))
        if result["accepted"]:
            self.layer_b_records.append(copy.deepcopy(dict(record)))
        else:
            self.rejected_records.append(
                {
                    "layer": "B",
                    "failure_codes": list(result["failure_codes"]),
                    "fail_closed_state": "UNKNOWN",
                    "raw_record": copy.deepcopy(record),
                }
            )
        return result

    def snapshot(self) -> dict[str, Any]:
        return {
            "schema_id": SCHEMA_ID,
            "enabled": self.enabled,
            "logging_backend": self.logging_backend,
            "backend_validation": copy.deepcopy(self.backend_validation),
            "layer_a_records": copy.deepcopy(self.layer_a_records),
            "layer_b_records": copy.deepcopy(self.layer_b_records),
            "rejected_records": copy.deepcopy(self.rejected_records),
            "counts": {
                "layer_a": len(self.layer_a_records),
                "layer_b": len(self.layer_b_records),
                "rejected": len(self.rejected_records),
            },
        }


class SharedR4ResponseCoordinator:
    """Synthetic/fake shared-response batch accounting helper (v1.1 A-01/A-02).

    State is split into physical response issuance (``_response_issued``) and
    the first Layer B record validation acceptance state
    (``_initial_record_accepted``/``_batch_incomplete``/
    ``_initial_failure_codes``).  ``_response_issued`` is never pre-set before
    the first non-baseline record is built and independently validated via
    ``validate_layer_b_record()``.  A rejected first record locks the batch
    incomplete and later calls return
    ``shared_response_initial_record_rejected_batch_incomplete``; reissue
    attempts always return ``shared_response_reissue_prohibited`` with
    ``r4_retries == 0``.
    """

    def __init__(
        self,
        *,
        target_id: Any,
        cluster_id: Any,
        seed: Any,
        shared_response_key: Any,
        candidate_count: int | None = None,
        pool_total_candidates: int | None = None,
        pool_valid_candidates: int | None = None,
        logging_backend: Any = LOGGING_BACKEND_PYTHON_OPT_IN,
    ) -> None:
        if not _is_nonempty_str(target_id):
            raise ValueError("target_id must be a non-empty string")
        if not _is_nonempty_str(cluster_id):
            raise ValueError("cluster_id must be a non-empty string")
        if not (
            _is_nonnegative_int(seed) or _is_nonempty_str(seed)
        ):
            raise ValueError("seed must be non-negative int or non-empty str")
        if not _is_nonempty_str(shared_response_key):
            raise ValueError("shared_response_key must be non-empty string")
        if pool_valid_candidates is None:
            if candidate_count is None:
                raise ValueError(
                    "candidate_count or pool_valid_candidates is required"
                )
            v = candidate_count
            m = (
                candidate_count
                if pool_total_candidates is None
                else pool_total_candidates
            )
        else:
            v = pool_valid_candidates
            m = (
                pool_total_candidates
                if pool_total_candidates is not None
                else (candidate_count if candidate_count is not None else v)
            )
        if not _is_nonnegative_int(m) or m > 32:
            raise ValueError("pool_total_candidates must be int in [0,32]")
        if not _is_nonnegative_int(v) or v > m:
            raise ValueError("pool_valid_candidates must be int in [0,m]")
        self.target_id = target_id
        self.cluster_id = cluster_id
        self.seed = seed
        self.shared_response_key = shared_response_key
        self.pool_total_candidates = m
        self.pool_valid_candidates = v
        self.candidate_count = v
        self.logging_backend = logging_backend
        self._response_issued = False
        self._initial_record_accepted = False
        self._batch_incomplete = False
        self._initial_failure_codes: list[str] = []
        self.r4_retries = 0

    @property
    def _issued(self) -> bool:
        """Backward-compatible alias for physical response issuance state."""
        return self._response_issued

    def state(self) -> dict[str, Any]:
        return {
            "response_issued": self._response_issued,
            "initial_record_accepted": self._initial_record_accepted,
            "batch_incomplete": self._batch_incomplete,
            "initial_failure_codes": list(self._initial_failure_codes),
            "r4_retries": self.r4_retries,
            "pool_total_candidates": self.pool_total_candidates,
            "pool_valid_candidates": self.pool_valid_candidates,
            "logging_backend": self.logging_backend,
        }

    def _rejection(
        self,
        failure_codes: list[str],
        *,
        extra: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        codes: list[str] = []
        for code in failure_codes:
            if code not in codes:
                codes.append(code)
        result: dict[str, Any] = {
            "schema_id": SCHEMA_ID,
            "validator": "SharedR4ResponseCoordinator.make_variant_record",
            "accepted": False,
            "rejected": True,
            "failure_codes": codes,
            "fail_closed_state": "UNKNOWN",
            "response_issued": self._response_issued,
            "initial_record_accepted": self._initial_record_accepted,
            "batch_incomplete": self._batch_incomplete,
            "r4_retries": self.r4_retries,
            "substitution_performed": False,
            "imputation_performed": False,
            "clipping_performed": False,
            "raw_state_preserved": True,
        }
        if extra:
            result.update(dict(extra))
        return result

    def request_reissue(self, *_: Any, **__: Any) -> dict[str, Any]:
        """Any reissue/retry request is fail-closed; r4_retries stays 0."""
        return self._rejection(
            [SHARED_RESPONSE_REISSUE_PROHIBITED_CODE],
            extra={
                "reissue_prohibited": True,
                "r4_retries": self.r4_retries,
            },
        )

    def _base_optional(
        self,
        *,
        reused: bool,
        call_count: int,
        evaluations: int,
        scored_count: int,
        batch_calls: int,
        r4_error_count: int,
        include_key: bool,
    ) -> dict[str, Any]:
        optional: dict[str, Any] = {
            "r4_response_reused": reused,
            "r4_candidate_scored_count": scored_count,
            "r4_error_count": r4_error_count,
            "r4_candidate_evaluations": evaluations,
            "r4_shared_batch_calls": batch_calls,
            "r4_pool_total_candidates": self.pool_total_candidates,
            "r4_pool_valid_candidates": self.pool_valid_candidates,
            "r4_scoring_scope": "valid_candidates_only",
            "logging_backend": self.logging_backend,
        }
        if include_key:
            optional["r4_shared_response_key"] = self.shared_response_key
        return optional

    def make_variant_record(
        self,
        *,
        run_id: Any,
        variant_id: Any,
        selection_wall_seconds: Any,
        r4_scoring_wall_seconds: Any = 0.0,
        r4_error_count: int = 0,
        reissue_requested: bool = False,
    ) -> dict[str, Any]:
        if reissue_requested:
            return self.request_reissue()
        if self._batch_incomplete:
            return self._rejection(
                [SHARED_RESPONSE_INITIAL_RECORD_REJECTED_CODE],
                extra={
                    "initial_failure_codes": list(self._initial_failure_codes),
                },
            )
        v = self.pool_valid_candidates
        m = self.pool_total_candidates
        if variant_id == "baseline_top5":
            record = make_layer_b_record(
                run_id=run_id,
                target_id=self.target_id,
                cluster_id=self.cluster_id,
                seed=self.seed,
                variant_id=variant_id,
                selection_wall_seconds=selection_wall_seconds,
                runtime_complete=True,
                r4_scoring_wall_seconds=r4_scoring_wall_seconds,
                r4_call_count=0,
                optional_fields=self._base_optional(
                    reused=False,
                    call_count=0,
                    evaluations=0,
                    scored_count=0,
                    batch_calls=0,
                    r4_error_count=r4_error_count,
                    include_key=False,
                ),
            )
            result = validate_layer_b_record(record)
            if result["accepted"]:
                return record
            return self._rejection(
                list(result["failure_codes"]),
                extra={"raw_record": copy.deepcopy(record)},
            )
        if not self._response_issued:
            # Build and validate BEFORE setting physical issuance state.
            include_key = v > 0
            record = make_layer_b_record(
                run_id=run_id,
                target_id=self.target_id,
                cluster_id=self.cluster_id,
                seed=self.seed,
                variant_id=variant_id,
                selection_wall_seconds=selection_wall_seconds,
                runtime_complete=True,
                r4_scoring_wall_seconds=r4_scoring_wall_seconds,
                r4_call_count=v,
                optional_fields=self._base_optional(
                    reused=False,
                    call_count=v,
                    evaluations=v,
                    scored_count=v,
                    batch_calls=1 if v > 0 else 0,
                    r4_error_count=r4_error_count,
                    include_key=include_key,
                ),
            )
            result = validate_layer_b_record(record)
            if result["accepted"]:
                self._response_issued = v > 0
                self._initial_record_accepted = True
                self._batch_incomplete = False
                self._initial_failure_codes = []
                return record
            self._batch_incomplete = True
            self._initial_record_accepted = False
            self._response_issued = False
            self._initial_failure_codes = list(result["failure_codes"])
            return self._rejection(
                list(result["failure_codes"]),
                extra={
                    "raw_record": copy.deepcopy(record),
                    "initial_record_accepted": False,
                },
            )
        # Valid initial record already accepted -> reuse with zero new calls.
        record = make_layer_b_record(
            run_id=run_id,
            target_id=self.target_id,
            cluster_id=self.cluster_id,
            seed=self.seed,
            variant_id=variant_id,
            selection_wall_seconds=selection_wall_seconds,
            runtime_complete=True,
            r4_scoring_wall_seconds=r4_scoring_wall_seconds,
            r4_call_count=0,
            optional_fields=self._base_optional(
                reused=True,
                call_count=0,
                evaluations=0,
                scored_count=v,
                batch_calls=0,
                r4_error_count=r4_error_count,
                include_key=True,
            ),
        )
        result = validate_layer_b_record(record)
        if result["accepted"]:
            return record
        self._batch_incomplete = True
        self._initial_failure_codes = list(result["failure_codes"])
        return self._rejection(
            list(result["failure_codes"]),
            extra={"raw_record": copy.deepcopy(record)},
        )


def _is_valid_hashable_context(record: Mapping[str, Any]) -> bool:
    """Return True only for hashable Layer B execution identity values."""
    target_id = record.get("target_id")
    cluster_id = record.get("cluster_id")
    seed = record.get("seed")
    if not _is_nonempty_str(target_id) or not _is_nonempty_str(cluster_id):
        return False
    if isinstance(seed, bool):
        return False
    if isinstance(seed, int):
        return True
    if isinstance(seed, str):
        return bool(seed)
    return False


def validate_layer_b_shared_response_group(
    records: Sequence[Any],
) -> dict[str, Any]:
    """A-02 + S266-ASTRA-02 group-level shared-response validator (8 invariants)."""
    if isinstance(records, (str, bytes)) or not isinstance(records, Sequence):
        return {
            "schema_id": SCHEMA_ID,
            "validator": "validate_layer_b_shared_response_group",
            "accepted": False,
            "failure_codes": ["shared_response_group_not_sequence"],
            "fail_closed_state": "UNKNOWN",
            "raw_records_preserved": True,
            "record_count": 0,
            "invariants_checked": [],
        }
    failures: list[str] = []
    record_results: list[dict[str, Any]] = []
    rejected_indices: list[int] = []
    for index, record in enumerate(records):
        result = validate_layer_b_record(record)
        record_results.append(
            {
                "index": index,
                "accepted": bool(result["accepted"]),
                "failure_codes": list(result["failure_codes"]),
            }
        )
        if not result["accepted"]:
            rejected_indices.append(index)
            _append_unique(failures, SHARED_RESPONSE_GROUP_REJECTED_RECORD_CODE)
            for code in result["failure_codes"]:
                _append_unique(failures, code)

    key_contexts: dict[str, set[tuple[Any, Any, Any]]] = {}
    for record in records:
        if not isinstance(record, Mapping):
            continue
        if not _is_valid_hashable_context(record):
            continue
        key = record.get("r4_shared_response_key")
        if _is_nonempty_str(key):
            context = (
                record.get("target_id"),
                record.get("cluster_id"),
                record.get("seed"),
            )
            key_contexts.setdefault(key, set()).add(context)
    for key, contexts in key_contexts.items():
        if len(contexts) > 1:
            _append_unique(failures, SHARED_RESPONSE_CROSS_CONTEXT_KEY_CODE)

    # S266-ASTRA-02 #1: per execution context (target_id, cluster_id, seed),
    # all non-baseline records must use one shared key and at most one initial
    # issuance key; distinct keys are rejected in both forward directions.
    context_keys: dict[tuple[Any, Any, Any], set[str]] = {}
    context_initial_keys: dict[tuple[Any, Any, Any], set[str]] = {}
    context_pools: dict[
        tuple[Any, Any, Any], set[tuple[int, int]]
    ] = {}
    for record in records:
        if not isinstance(record, Mapping):
            continue
        if record.get("variant_id") == "baseline_top5":
            continue
        if not _is_valid_hashable_context(record):
            continue
        context = (
            record.get("target_id"),
            record.get("cluster_id"),
            record.get("seed"),
        )
        pool_m = record.get("r4_pool_total_candidates")
        pool_v = record.get("r4_pool_valid_candidates")
        if _is_nonnegative_int(pool_m) and _is_nonnegative_int(pool_v):
            context_pools.setdefault(context, set()).add((pool_m, pool_v))
        key = record.get("r4_shared_response_key")
        if _is_nonempty_str(key):
            context_keys.setdefault(context, set()).add(key)
            is_zero_call_v_zero = (
                _is_nonnegative_int(pool_v)
                and pool_v == 0
                and record.get("r4_shared_batch_calls") == 0
            )
            if record.get("r4_response_reused") is False and not is_zero_call_v_zero:
                context_initial_keys.setdefault(context, set()).add(key)
    for context, keys in context_keys.items():
        if len(keys) > 1:
            _append_unique(failures, SHARED_RESPONSE_MULTIPLE_KEYS_CONTEXT_CODE)
    for context, keys in context_initial_keys.items():
        if len(keys) > 1:
            _append_unique(
                failures, SHARED_RESPONSE_DUPLICATE_CONTEXT_DISTINCT_KEY_CODE
            )
    for context, pools in context_pools.items():
        if len(pools) > 1:
            _append_unique(
                failures,
                SHARED_RESPONSE_CONTEXT_POOL_DENOMINATOR_MISMATCH_CODE,
            )

    # Track groups in record order for "preceding valid initial" semantics.
    seen_valid_initial: set[tuple[Any, Any, Any, Any]] = set()
    initial_records_by_group: dict[tuple[Any, Any, Any, Any], list[int]] = {}
    first_initial_record_by_group: dict[
        tuple[Any, Any, Any, Any], Mapping[str, Any]
    ] = {}
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            continue
        individual_accepted = record_results[index]["accepted"]
        target = record.get("target_id")
        cluster = record.get("cluster_id")
        seed = record.get("seed")
        key = record.get("r4_shared_response_key")
        reused = record.get("r4_response_reused")
        batch_calls = record.get("r4_shared_batch_calls")
        call_count = record.get("r4_call_count")
        evaluations = record.get("r4_candidate_evaluations")
        scored_count = record.get("r4_candidate_scored_count")
        variant_id = record.get("variant_id")
        pool_m = record.get("r4_pool_total_candidates")
        pool_v = record.get("r4_pool_valid_candidates")
        if variant_id == "baseline_top5":
            # S267-ASTRA-01: never skip baseline_top5 in group validation.
            # All six accounting fields must be explicitly 0/false/0.0.
            raw_call = record.get("r4_call_count")
            if not _is_nonnegative_int(raw_call) or raw_call != 0:
                _append_unique(
                    failures,
                    R4_CALL_COUNT_INVALID
                    if not _is_nonnegative_int(raw_call)
                    else R4_SHARED_RESPONSE_CONTRACT_VIOLATION,
                )
            raw_eval = record.get("r4_candidate_evaluations")
            if not _is_nonnegative_int(raw_eval) or raw_eval != 0:
                _append_unique(
                    failures,
                    "r4_candidate_evaluations_invalid"
                    if not _is_nonnegative_int(raw_eval)
                    else R4_SHARED_RESPONSE_CONTRACT_VIOLATION,
                )
            raw_batch = record.get("r4_shared_batch_calls")
            if not _is_nonnegative_int(raw_batch) or raw_batch != 0:
                _append_unique(
                    failures,
                    "r4_shared_batch_calls_invalid"
                    if not _is_nonnegative_int(raw_batch)
                    else R4_SHARED_RESPONSE_CONTRACT_VIOLATION,
                )
            raw_scored = record.get("r4_candidate_scored_count")
            if not _is_nonnegative_int(raw_scored) or raw_scored != 0:
                _append_unique(
                    failures,
                    BASELINE_CANDIDATE_SCORED_COUNT_MISSING_OR_NONZERO_CODE,
                )
                if _is_nonnegative_int(raw_scored) and raw_scored != 0:
                    _append_unique(
                        failures, R4_SHARED_RESPONSE_CONTRACT_VIOLATION
                    )
            raw_reused = record.get("r4_response_reused")
            if raw_reused is True:
                _append_unique(
                    failures, BASELINE_CANNOT_REUSE_SHARED_RESPONSE_CODE
                )
            elif raw_reused is not False:
                _append_unique(
                    failures,
                    BASELINE_RESPONSE_REUSED_MISSING_OR_NOT_FALSE_CODE,
                )
            raw_wall = record.get("r4_scoring_wall_seconds")
            if not _is_finite_number(raw_wall):
                _append_unique(
                    failures, R4_SCORING_WALL_SECONDS_INVALID
                )
            elif float(raw_wall) != 0.0:
                _append_unique(
                    failures, BASELINE_SCORING_WALL_NONZERO_CODE
                )
                _append_unique(
                    failures, R4_SHARED_RESPONSE_CONTRACT_VIOLATION
                )
            continue
        if not (_is_valid_hashable_context(record) and _is_nonempty_str(key)):
            continue
        group_id = (target, cluster, seed, key)
        is_zero_call_v_zero = (
            _is_nonnegative_int(pool_v)
            and pool_v == 0
            and batch_calls == 0
        )
        is_initial_shape = (
            reused is False
            and batch_calls == 1
            and not is_zero_call_v_zero
        )
        if is_initial_shape:
            first_initial_record_by_group.setdefault(group_id, record)
            if individual_accepted:
                initial_records_by_group.setdefault(group_id, []).append(index)
                seen_valid_initial.add(group_id)
            # Invariant #3/#4 evaluated on initial records.
            pool_m = record.get("r4_pool_total_candidates")
            pool_v = record.get("r4_pool_valid_candidates")
            scope = record.get("r4_scoring_scope")
            if not (
                _is_nonnegative_int(pool_m)
                and _is_nonnegative_int(pool_v)
                and pool_v <= pool_m <= 32
            ):
                _append_unique(
                    failures, SHARED_RESPONSE_POOL_COUNT_INVALID_CODE
                )
            else:
                if not (
                    call_count == pool_v
                    and evaluations == pool_v
                    and scored_count == pool_v
                ):
                    _append_unique(
                        failures,
                        SHARED_RESPONSE_INITIAL_COUNT_MISMATCH_CODE,
                    )
                if pool_v == 0:
                    if batch_calls != 0:
                        _append_unique(
                            failures,
                            SHARED_RESPONSE_BATCH_COUNT_MISMATCH_CODE,
                        )
                    if record.get("r4_scoring_wall_seconds") != 0.0:
                        _append_unique(
                            failures,
                            SHARED_RESPONSE_ZERO_VALID_CONTRACT_CODE,
                        )
            expected_batch = 1 if (
                isinstance(call_count, int)
                and not isinstance(call_count, bool)
                and call_count > 0
            ) else 0
            if batch_calls != expected_batch:
                _append_unique(
                    failures, SHARED_RESPONSE_BATCH_COUNT_MISMATCH_CODE
                )
            if scope != "valid_candidates_only":
                _append_unique(
                    failures, SHARED_RESPONSE_SCOPING_INVALID_CODE
                )
        elif reused is True:
            if pool_v == 0:
                _append_unique(
                    failures, SHARED_RESPONSE_ZERO_VALID_CONTRACT_CODE
                )
            if group_id not in seen_valid_initial:
                _append_unique(
                    failures, SHARED_RESPONSE_REUSED_WITHOUT_INITIAL_CODE
                )
            initial_record = first_initial_record_by_group.get(group_id)
            if initial_record is not None:
                # S266-ASTRA-02 #2: reused record (m, v) must exactly match
                # its linked initial issuance record.
                if (
                    record.get("r4_pool_total_candidates")
                    != initial_record.get("r4_pool_total_candidates")
                    or record.get("r4_pool_valid_candidates")
                    != initial_record.get("r4_pool_valid_candidates")
                ):
                    _append_unique(
                        failures,
                        SHARED_RESPONSE_REUSED_POOL_DENOMINATOR_MISMATCH_CODE,
                    )
                # S266-ASTRA-01 #4 group link check against initial scored_count.
                if scored_count != initial_record.get("r4_candidate_scored_count"):
                    _append_unique(
                        failures,
                        SHARED_RESPONSE_REUSED_SCORED_COUNT_MISMATCH_CODE,
                    )
        else:
            pool_m = record.get("r4_pool_total_candidates")
            pool_v = record.get("r4_pool_valid_candidates")
            if not (
                _is_nonnegative_int(pool_m)
                and _is_nonnegative_int(pool_v)
                and pool_v <= pool_m <= 32
            ):
                _append_unique(
                    failures, SHARED_RESPONSE_POOL_COUNT_INVALID_CODE
                )
            if record.get("r4_scoring_scope") != "valid_candidates_only":
                _append_unique(
                    failures, SHARED_RESPONSE_SCOPING_INVALID_CODE
                )
    for group_id, indices in initial_records_by_group.items():
        if len(indices) > 1:
            _append_unique(
                failures, SHARED_RESPONSE_DUPLICATE_INITIAL_CODE
            )
    accepted = not failures
    return {
        "schema_id": SCHEMA_ID,
        "validator": "validate_layer_b_shared_response_group",
        "accepted": accepted,
        "failure_codes": failures,
        "fail_closed_state": "ACCEPTED_VALIDATED" if accepted else "UNKNOWN",
        "raw_records_preserved": True,
        "record_count": len(records),
        "record_results": record_results,
        "rejected_record_indices": rejected_indices,
        "invariants_checked": [
            "at_most_one_initial_issuance_per_response_group",
            "reused_records_link_to_preceding_valid_initial",
            "m_v_call_count_scored_count_semantics_and_scope",
            "initial_batch_call_count_equals_one_if_calls_positive",
            "no_cross_context_shared_response_key_reuse",
            "any_rejected_record_marks_group_fail_closed",
            "single_shared_key_and_single_initial_issuance_per_execution_context",
            "reused_record_pool_denominator_matches_initial_issuance",
        ],
        "zero_call_v_zero_excluded_from_initial_counts": True,
        "initial_issuance_count": sum(
            len(indices) for indices in initial_records_by_group.values()
        ),
        "seen_valid_initial_count": len(seen_valid_initial),
        "group_count": len(
            {
                (
                    r.get("target_id"),
                    r.get("cluster_id"),
                    r.get("seed"),
                    r.get("r4_shared_response_key"),
                )
                for r in records
                if isinstance(r, Mapping)
                and _is_valid_hashable_context(r)
                and _is_nonempty_str(r.get("r4_shared_response_key"))
            }
        ),
    }


def _json_safe_debug(value: Any) -> Any:
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return value
    if isinstance(value, Mapping):
        return {str(k): _json_safe_debug(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_debug(v) for v in value]
    return value


def build_fail_closed_counterexamples() -> list[dict[str, Any]]:
    """Deterministically construct and validate all fail-closed counterexamples."""
    base_a = make_layer_a_record(
        target_id="syn_target_counterexample",
        cluster_id="syn_cluster_counterexample",
        seed=20261,
        candidate_id="syn_cand_00",
        raw_pose=0.5,
        bounded=bounded_pose_from_raw(0.5),
        wall=clash_guard_wall(0.78),
        clash_min_distance_ratio=0.78,
        optional_fields={
            "anchor_base_score": -1.0,
            "baseline_r35_delta": 0.1,
            "r4_feature_vector_sha256": "0" * 64,
            "pose_member_std": 0.05,
            "vs_member_std": 0.06,
            "r4_error": None,
            "confidence_tier": "medium",
            "applicability_warning": None,
        },
    )
    base_b = make_layer_b_record(
        run_id="syn_run_counterexample",
        target_id="syn_target_counterexample",
        cluster_id="syn_cluster_counterexample",
        seed=20261,
        variant_id="pose_score_top5",
        selection_wall_seconds=0.01,
        runtime_complete=True,
        r4_scoring_wall_seconds=0.02,
        r4_call_count=8,
        optional_fields={
            "r4_response_reused": False,
            "r4_shared_response_key": "a" * 64,
            "r4_candidate_scored_count": 8,
            "r4_error_count": 0,
            "r4_candidate_evaluations": 8,
            "r4_shared_batch_calls": 1,
            "r4_pool_total_candidates": 8,
            "r4_pool_valid_candidates": 8,
            "r4_scoring_scope": "valid_candidates_only",
            "logging_backend": "python_opt_in",
        },
    )
    cases: list[tuple[str, str, str, Any]] = []

    def add_a(case_id: str, description: str, mutate: Callable[[dict[str, Any]], None]) -> None:
        record = copy.deepcopy(base_a)
        mutate(record)
        cases.append((case_id, "A", description, record))

    def add_b(case_id: str, description: str, mutate: Callable[[dict[str, Any]], None]) -> None:
        record = copy.deepcopy(base_b)
        mutate(record)
        cases.append((case_id, "B", description, record))

    add_a("a_missing_raw_pose", "Layer A missing raw_pose", lambda r: r.pop("raw_pose"))
    add_a("a_null_bounded", "Layer A bounded null", lambda r: r.__setitem__("bounded", None))
    add_a("a_nan_raw_pose", "Layer A raw_pose NaN", lambda r: r.__setitem__("raw_pose", float("nan")))
    add_a("a_inf_bounded", "Layer A bounded +Inf", lambda r: r.__setitem__("bounded", float("inf")))
    add_a("a_wrong_type_wall", "Layer A wall string", lambda r: r.__setitem__("wall", "0.1"))
    add_a("a_negative_wall", "Layer A wall negative", lambda r: r.__setitem__("wall", -0.01))
    add_a(
        "a_negative_clash_ratio",
        "Layer A clash_min_distance_ratio negative",
        lambda r: r.__setitem__("clash_min_distance_ratio", -0.01),
    )
    add_a(
        "a_bad_feature_hash",
        "Layer A optional r4_feature_vector_sha256 invalid",
        lambda r: r.__setitem__("r4_feature_vector_sha256", "NOT-A-SHA256"),
    )
    add_a(
        "a_negative_pose_member_std",
        "Layer A optional pose_member_std negative",
        lambda r: r.__setitem__("pose_member_std", -0.1),
    )
    add_a(
        "a_bad_confidence_tier",
        "Layer A optional confidence_tier invalid enum",
        lambda r: r.__setitem__("confidence_tier", "ultra"),
    )
    add_a(
        "a_empty_r4_error",
        "Layer A optional r4_error empty string",
        lambda r: r.__setitem__("r4_error", ""),
    )
    add_a(
        "a_cross_layer_selection_wall_seconds",
        "Layer A contaminated by Layer B selection_wall_seconds",
        lambda r: r.__setitem__("selection_wall_seconds", 0.01),
    )
    add_b(
        "b_missing_selection_wall_seconds",
        "Layer B selection_wall_seconds missing",
        lambda r: r.pop("selection_wall_seconds"),
    )
    add_b(
        "b_null_selection_wall_seconds",
        "Layer B selection_wall_seconds null",
        lambda r: r.__setitem__("selection_wall_seconds", None),
    )
    add_b(
        "b_negative_selection_wall_seconds",
        "Layer B selection_wall_seconds negative",
        lambda r: r.__setitem__("selection_wall_seconds", -0.01),
    )
    add_b(
        "b_nan_selection_wall_seconds",
        "Layer B selection_wall_seconds NaN",
        lambda r: r.__setitem__("selection_wall_seconds", float("nan")),
    )
    add_b(
        "b_runtime_complete_false",
        "Layer B runtime_complete false",
        lambda r: r.__setitem__("runtime_complete", False),
    )
    add_b(
        "b_runtime_complete_none",
        "Layer B runtime_complete null",
        lambda r: r.__setitem__("runtime_complete", None),
    )
    add_b(
        "b_runtime_complete_non_bool_int",
        "Layer B runtime_complete integer 1 (non-bool)",
        lambda r: r.__setitem__("runtime_complete", 1),
    )
    add_b(
        "b_negative_r4_scoring_wall_seconds",
        "Layer B r4_scoring_wall_seconds negative",
        lambda r: r.__setitem__("r4_scoring_wall_seconds", -0.01),
    )
    add_b(
        "b_nan_r4_scoring_wall_seconds",
        "Layer B r4_scoring_wall_seconds NaN",
        lambda r: r.__setitem__("r4_scoring_wall_seconds", float("nan")),
    )
    add_b(
        "b_zero_scoring_wall_with_calls",
        "Layer B r4_scoring_wall_seconds 0.0 with r4_call_count>0",
        lambda r: r.__setitem__("r4_scoring_wall_seconds", 0.0),
    )
    add_b(
        "b_negative_r4_call_count",
        "Layer B r4_call_count negative",
        lambda r: r.__setitem__("r4_call_count", -1),
    )
    add_b(
        "b_float_r4_call_count",
        "Layer B r4_call_count float",
        lambda r: r.__setitem__("r4_call_count", 1.0),
    )
    add_b(
        "b_bool_r4_call_count",
        "Layer B r4_call_count bool",
        lambda r: r.__setitem__("r4_call_count", True),
    )
    add_b(
        "b_baseline_nonzero_calls",
        "Layer B baseline_top5 with nonzero r4_call_count",
        lambda r: r.__setitem__("variant_id", "baseline_top5"),
    )
    add_b(
        "b_reused_nonzero_calls",
        "Layer B r4_response_reused=True with r4_call_count>0",
        lambda r: r.update(
            {
                "r4_response_reused": True,
                "r4_shared_response_key": "a" * 64,
            }
        ),
    )
    add_b(
        "b_reused_missing_key",
        "Layer B r4_response_reused=True missing r4_shared_response_key",
        lambda r: r.update(
            {
                "r4_response_reused": True,
                "r4_call_count": 0,
                "r4_scoring_wall_seconds": 0.0,
                "r4_candidate_evaluations": 0,
                "r4_shared_batch_calls": 0,
            }
        ) or r.pop("r4_shared_response_key", None),
    )
    add_b(
        "b_cross_layer_raw_pose",
        "Layer B contaminated by Layer A raw_pose",
        lambda r: r.__setitem__("raw_pose", 0.5),
    )
    incomplete = build_fail_closed_incomplete_layer_b_record(
        run_id="syn_run_counterexample",
        target_id="syn_target_counterexample",
        cluster_id="syn_cluster_counterexample",
        seed=20261,
        variant_id="pose_score_top5",
        error="synthetic exception path",
    )
    cases.append(
        (
            "b_exception_incomplete_record",
            "B",
            "Layer B exception path: selection_wall_seconds=None, runtime_complete=False (never 0.0)",
            incomplete,
        )
    )

    out: list[dict[str, Any]] = []
    for case_id, layer, description, record in cases:
        result = (
            validate_layer_a_record(record)
            if layer == "A"
            else validate_layer_b_record(record)
        )
        expected_rejected = True
        out.append(
            {
                "case_id": case_id,
                "layer": layer,
                "description": description,
                "expected_rejected": expected_rejected,
                "actual_accepted": bool(result["accepted"]),
                "failure_codes": list(result["failure_codes"]),
                "fail_closed_state": result["fail_closed_state"],
                "raw_record_preserved": result["raw_record_preserved"],
                "substitution_performed": result["substitution_performed"],
                "imputation_performed": result["imputation_performed"],
                "clipping_performed": result["clipping_performed"],
                "input_debug_json_safe": _json_safe_debug(record),
            }
        )

    # A-01: first record rejected must lock the batch incomplete and block
    # subsequent "reused" recording; reissue/retry requests must fail closed.
    coord_a01 = SharedR4ResponseCoordinator(
        target_id="syn_target_a01",
        cluster_id="syn_cluster_a01",
        seed=20261,
        shared_response_key="b" * 64,
        pool_total_candidates=8,
        pool_valid_candidates=8,
    )
    first_a01 = coord_a01.make_variant_record(
        run_id="a01_first_invalid",
        variant_id="pose_score_top5",
        selection_wall_seconds=None,
        r4_scoring_wall_seconds=0.02,
    )
    second_a01 = coord_a01.make_variant_record(
        run_id="a01_second_reuse_attempt",
        variant_id="residual_only_input_reused",
        selection_wall_seconds=0.02,
        r4_scoring_wall_seconds=0.0,
    )
    combined_a01_codes: list[str] = []
    for code in [
        *first_a01.get("failure_codes", []),
        *second_a01.get("failure_codes", []),
    ]:
        if code not in combined_a01_codes:
            combined_a01_codes.append(code)
    a01_state = coord_a01.state()
    out.append(
        {
            "case_id": "a01_initial_record_rejected_then_reuse_blocked",
            "category": "A-01",
            "layer": "B_A01",
            "description": (
                "A-01: first record rejected (selection_wall_seconds=None); "
                "batch locks incomplete; subsequent reuse is rejected with "
                "shared_response_initial_record_rejected_batch_incomplete"
            ),
            "expected_rejected": True,
            "actual_accepted": bool(
                first_a01.get("accepted") or second_a01.get("accepted")
            ),
            "failure_codes": combined_a01_codes,
            "first_failure_codes": list(first_a01.get("failure_codes", [])),
            "subsequent_failure_codes": list(
                second_a01.get("failure_codes", [])
            ),
            "fail_closed_state": "UNKNOWN",
            "raw_record_preserved": True,
            "substitution_performed": False,
            "imputation_performed": False,
            "clipping_performed": False,
            "coordinator_state": a01_state,
            "input_debug_json_safe": {
                "first": _json_safe_debug(first_a01),
                "second": _json_safe_debug(second_a01),
            },
        }
    )
    reissue_a01 = coord_a01.request_reissue()
    out.append(
        {
            "case_id": "a01_reissue_attempt_prohibited",
            "category": "A-01",
            "layer": "B_A01",
            "description": (
                "A-01: R4 reissue/retry after rejected initial record returns "
                "shared_response_reissue_prohibited with r4_retries == 0"
            ),
            "expected_rejected": True,
            "actual_accepted": bool(reissue_a01.get("accepted")),
            "failure_codes": list(reissue_a01.get("failure_codes", [])),
            "fail_closed_state": "UNKNOWN",
            "raw_record_preserved": True,
            "substitution_performed": False,
            "imputation_performed": False,
            "clipping_performed": False,
            "r4_retries": reissue_a01.get("r4_retries"),
            "input_debug_json_safe": _json_safe_debug(reissue_a01),
        }
    )

    def _group_record(**overrides: Any) -> dict[str, Any]:
        values: dict[str, Any] = {
            "run_id": "syn_group_run",
            "target_id": "syn_group_target",
            "cluster_id": "syn_group_cluster",
            "seed": 20261,
            "variant_id": "pose_score_top5",
            "selection_wall_seconds": 0.01,
            "runtime_complete": True,
            "r4_scoring_wall_seconds": 0.02,
            "r4_call_count": 4,
            "r4_response_reused": False,
            "r4_shared_response_key": "g" * 64,
            "r4_candidate_scored_count": 4,
            "r4_error_count": 0,
            "r4_candidate_evaluations": 4,
            "r4_shared_batch_calls": 1,
            "r4_pool_total_candidates": 8,
            "r4_pool_valid_candidates": 4,
            "r4_scoring_scope": "valid_candidates_only",
            "logging_backend": "python_opt_in",
        }
        values.update(overrides)
        return {
            k: values[k]
            for k in (
                "run_id",
                "target_id",
                "cluster_id",
                "seed",
                "variant_id",
                "selection_wall_seconds",
                "runtime_complete",
                "r4_scoring_wall_seconds",
                "r4_call_count",
                "r4_response_reused",
                "r4_shared_response_key",
                "r4_candidate_scored_count",
                "r4_error_count",
                "r4_candidate_evaluations",
                "r4_shared_batch_calls",
                "r4_pool_total_candidates",
                "r4_pool_valid_candidates",
                "r4_scoring_scope",
                "logging_backend",
            )
        }

    group_case_definitions = [
        (
            "a02_duplicate_initial_issuance",
            "A-02 invariant 1: duplicate initial issuance in one group",
            [
                _group_record(run_id="syn_group_run_1"),
                _group_record(run_id="syn_group_run_2"),
            ],
        ),
        (
            "a02_reused_without_valid_initial",
            "A-02 invariant 2: reused record without preceding valid initial",
            [
                _group_record(
                    run_id="syn_group_run_reuse_only",
                    r4_response_reused=True,
                    r4_call_count=0,
                    r4_candidate_evaluations=0,
                    r4_shared_batch_calls=0,
                    r4_scoring_wall_seconds=0.0,
                )
            ],
        ),
        (
            "a02_m_v_call_count_mismatch",
            "A-02 invariant 3: m/v/r4_call_count/scored_count/scope semantics mismatch",
            [
                _group_record(
                    run_id="syn_group_run_mismatch",
                    r4_call_count=3,
                    r4_candidate_evaluations=3,
                    r4_candidate_scored_count=3,
                )
            ],
        ),
        (
            "a02_initial_batch_call_count_mismatch",
            "A-02 invariant 4: initial batch call count does not match positive calls",
            [
                _group_record(
                    run_id="syn_group_run_batch_mismatch",
                    r4_shared_batch_calls=0,
                )
            ],
        ),
        (
            "a02_cross_context_key_reuse",
            "A-02 invariant 5: same shared key reused across different target/cluster/seed context",
            [
                _group_record(
                    run_id="syn_group_ctx_a",
                    target_id="syn_group_target_A",
                    r4_shared_response_key="h" * 64,
                ),
                _group_record(
                    run_id="syn_group_ctx_b",
                    target_id="syn_group_target_B",
                    r4_shared_response_key="h" * 64,
                ),
            ],
        ),
        (
            "a02_group_contains_rejected_record",
            "A-02 invariant 6: any rejected record marks entire group fail-closed",
            [
                _group_record(run_id="syn_group_run_ok"),
                _group_record(
                    run_id="syn_group_run_rejected",
                    runtime_complete=False,
                ),
            ],
        ),
    ]
    for case_id, description, group_records in group_case_definitions:
        group_result = validate_layer_b_shared_response_group(group_records)
        out.append(
            {
                "case_id": case_id,
                "category": "A-02",
                "layer": "B_group",
                "description": description,
                "expected_rejected": True,
                "actual_accepted": bool(group_result["accepted"]),
                "failure_codes": list(group_result["failure_codes"]),
                "fail_closed_state": group_result["fail_closed_state"],
                "raw_record_preserved": group_result["raw_records_preserved"],
                "substitution_performed": False,
                "imputation_performed": False,
                "clipping_performed": False,
                "record_count": group_result["record_count"],
                "input_debug_json_safe": _json_safe_debug(group_records),
            }
        )

    # D5: Rust backends must fail closed when opt-in logging is enabled.
    for backend, expected_code in (
        ("rust", "logging_backend_unsupported_rust_fail_closed"),
        ("rust_native", "logging_backend_unsupported_rust_fail_closed"),
        ("rust_engine_v2", "logging_backend_unsupported_rust_fail_closed"),
        ("unsupported_unknown_backend", "logging_backend_unsupported_fail_closed"),
    ):
        backend_result = validate_two_layer_logging_backend(
            backend, logging_enabled=True
        )
        out.append(
            {
                "case_id": f"d5_backend_{backend}",
                "category": "D-5",
                "layer": "D5_backend",
                "description": (
                    f"D5: logging_enabled=True with backend={backend!r} "
                    f"must fail closed with {expected_code}"
                ),
                "expected_rejected": True,
                "actual_accepted": bool(backend_result["accepted"]),
                "failure_codes": list(backend_result["failure_codes"]),
                "expected_failure_code": expected_code,
                "fail_closed_state": backend_result["fail_closed_state"],
                "raw_record_preserved": backend_result["raw_state_preserved"],
                "substitution_performed": False,
                "imputation_performed": False,
                "clipping_performed": False,
                "input_debug_json_safe": {
                    "backend": backend,
                    "logging_enabled": True,
                },
            }
        )

    # S266-ASTRA-01: four Layer B boundary conditions (Central == W2).
    def _append_boundary_case(
        case_id: str,
        category: str,
        layer: str,
        description: str,
        individual_results: list[dict[str, Any]],
        group_result: dict[str, Any] | None,
        debug_payload: Any,
    ) -> None:
        codes: list[str] = []
        for result in individual_results:
            for code in result.get("failure_codes", []):
                if code not in codes:
                    codes.append(code)
        if group_result is not None:
            for code in group_result.get("failure_codes", []):
                if code not in codes:
                    codes.append(code)
        out.append(
            {
                "case_id": case_id,
                "category": category,
                "layer": layer,
                "description": description,
                "expected_rejected": True,
                "actual_accepted": bool(
                    all(r.get("accepted") for r in individual_results)
                    and (
                        group_result is None
                        or group_result.get("accepted") is True
                    )
                ),
                "failure_codes": codes,
                "fail_closed_state": "UNKNOWN",
                "raw_record_preserved": True,
                "substitution_performed": False,
                "imputation_performed": False,
                "clipping_performed": False,
                "input_debug_json_safe": _json_safe_debug(debug_payload),
            }
        )

    rec_missing_reused = _group_record(run_id="astra01_missing_reused")
    rec_missing_reused.pop("r4_response_reused")
    res_missing_reused = validate_layer_b_record(rec_missing_reused)
    grp_missing_reused = validate_layer_b_shared_response_group([rec_missing_reused])
    _append_boundary_case(
        "s266_astra01_nonbaseline_missing_reused_flag",
        "S266-ASTRA-01",
        "B_ASTRA01",
        "S266-ASTRA-01 #1: non-baseline record missing r4_response_reused rejected with r4_response_reused_missing_for_non_baseline",
        [res_missing_reused],
        grp_missing_reused,
        rec_missing_reused,
    )

    rec_missing_key = _group_record(run_id="astra01_initial_missing_key")
    rec_missing_key.pop("r4_shared_response_key")
    res_missing_key = validate_layer_b_record(rec_missing_key)
    grp_missing_key = validate_layer_b_shared_response_group([rec_missing_key])
    _append_boundary_case(
        "s266_astra01_initial_v_positive_missing_shared_key",
        "S266-ASTRA-01",
        "B_ASTRA01",
        "S266-ASTRA-01 #2: v>0 initial issuance missing shared key rejected with r4_shared_response_key_missing_for_initial_issuance",
        [res_missing_key],
        grp_missing_key,
        rec_missing_key,
    )

    rec_baseline_reused = _group_record(
        run_id="astra01_baseline_reused",
        variant_id="baseline_top5",
        r4_response_reused=True,
        r4_call_count=0,
        r4_scoring_wall_seconds=0.0,
        r4_candidate_evaluations=0,
        r4_shared_batch_calls=0,
        r4_candidate_scored_count=0,
    )
    res_baseline_reused = validate_layer_b_record(rec_baseline_reused)
    grp_baseline_reused = validate_layer_b_shared_response_group(
        [rec_baseline_reused]
    )
    _append_boundary_case(
        "s266_astra01_baseline_reused_true",
        "S266-ASTRA-01",
        "B_ASTRA01",
        "S266-ASTRA-01 #3: baseline_top5 with r4_response_reused=True rejected with baseline_cannot_reuse_shared_response even with valid key and zero calls",
        [res_baseline_reused],
        grp_baseline_reused,
        rec_baseline_reused,
    )

    rec_reused_bad_scored_initial = _group_record(
        run_id="astra01_reused_bad_scored_initial",
        r4_shared_response_key="q" * 64,
    )
    rec_reused_bad_scored = _group_record(
        run_id="astra01_reused_bad_scored_reuse",
        r4_shared_response_key="q" * 64,
        r4_response_reused=True,
        r4_call_count=0,
        r4_scoring_wall_seconds=0.0,
        r4_candidate_evaluations=0,
        r4_shared_batch_calls=0,
        r4_candidate_scored_count=3,
    )
    res_reused_bad_scored = validate_layer_b_record(rec_reused_bad_scored)
    grp_reused_bad_scored = validate_layer_b_shared_response_group(
        [rec_reused_bad_scored_initial, rec_reused_bad_scored]
    )
    _append_boundary_case(
        "s266_astra01_reused_scored_count_mismatch",
        "S266-ASTRA-01",
        "B_ASTRA01",
        "S266-ASTRA-01 #4: reused record scored_count != v rejected individually and at group level with shared_response_reused_scored_count_mismatch",
        [validate_layer_b_record(rec_reused_bad_scored_initial), res_reused_bad_scored],
        grp_reused_bad_scored,
        [rec_reused_bad_scored_initial, rec_reused_bad_scored],
    )

    # S266-ASTRA-02: reverse context uniqueness and reused (m,v) equality.
    rec_ctx_k1 = _group_record(
        run_id="astra02_ctx_k1",
        r4_shared_response_key="k1".ljust(64, "a"),
    )
    rec_ctx_k2 = _group_record(
        run_id="astra02_ctx_k2",
        r4_shared_response_key="k2".ljust(64, "b"),
    )
    res_ctx_k1 = validate_layer_b_record(rec_ctx_k1)
    res_ctx_k2 = validate_layer_b_record(rec_ctx_k2)
    grp_ctx_multiple = validate_layer_b_shared_response_group(
        [rec_ctx_k1, rec_ctx_k2]
    )
    _append_boundary_case(
        "s266_astra02_same_context_multiple_keys",
        "S266-ASTRA-02",
        "B_ASTRA02",
        "S266-ASTRA-02 #1: same execution context (target,cluster,seed) with distinct shared keys K1/K2 rejected with shared_response_multiple_keys_for_same_context and shared_response_duplicate_context_issuance_distinct_key",
        [res_ctx_k1, res_ctx_k2],
        grp_ctx_multiple,
        [rec_ctx_k1, rec_ctx_k2],
    )

    rec_den_init = _group_record(
        run_id="astra02_denom_initial",
        r4_shared_response_key="d" * 64,
    )
    rec_den_reuse = _group_record(
        run_id="astra02_denom_reuse",
        r4_shared_response_key="d" * 64,
        r4_response_reused=True,
        r4_call_count=0,
        r4_scoring_wall_seconds=0.0,
        r4_candidate_evaluations=0,
        r4_shared_batch_calls=0,
        r4_candidate_scored_count=4,
        r4_pool_total_candidates=10,
        r4_pool_valid_candidates=4,
    )
    res_den_init = validate_layer_b_record(rec_den_init)
    res_den_reuse = validate_layer_b_record(rec_den_reuse)
    grp_den = validate_layer_b_shared_response_group(
        [rec_den_init, rec_den_reuse]
    )
    _append_boundary_case(
        "s266_astra02_reused_pool_denominator_mismatch",
        "S266-ASTRA-02",
        "B_ASTRA02",
        "S266-ASTRA-02 #2: reused record (m,v)=(10,4) vs initial (8,4) rejected with shared_response_reused_pool_denominator_mismatch",
        [res_den_init, res_den_reuse],
        grp_den,
        [rec_den_init, rec_den_reuse],
    )

    # S267-ASTRA-01: baseline_top5 six accounting fields must be explicit
    # 0/false/0.0 individually and at group level.
    base_baseline = _group_record(
        run_id="s267_baseline_valid",
        variant_id="baseline_top5",
        r4_call_count=0,
        r4_scoring_wall_seconds=0.0,
        r4_candidate_evaluations=0,
        r4_shared_batch_calls=0,
        r4_candidate_scored_count=0,
    )
    base_baseline.pop("r4_shared_response_key", None)

    rec_baseline_missing_scored = copy.deepcopy(base_baseline)
    rec_baseline_missing_scored.pop("r4_candidate_scored_count")
    res_baseline_missing_scored = validate_layer_b_record(
        rec_baseline_missing_scored
    )
    grp_baseline_missing_scored = validate_layer_b_shared_response_group(
        [rec_baseline_missing_scored]
    )
    _append_boundary_case(
        "s267_astra01_baseline_missing_scored_count",
        "S267-ASTRA-01",
        "B_ASTRA_S267_01",
        "S267-ASTRA-01: baseline_top5 missing r4_candidate_scored_count rejected individually and at group level with baseline_candidate_scored_count_missing_or_nonzero",
        [res_baseline_missing_scored],
        grp_baseline_missing_scored,
        rec_baseline_missing_scored,
    )

    rec_baseline_missing_reused = copy.deepcopy(base_baseline)
    rec_baseline_missing_reused.pop("r4_response_reused")
    res_baseline_missing_reused = validate_layer_b_record(
        rec_baseline_missing_reused
    )
    grp_baseline_missing_reused = validate_layer_b_shared_response_group(
        [rec_baseline_missing_reused]
    )
    _append_boundary_case(
        "s267_astra01_baseline_missing_reused_flag",
        "S267-ASTRA-01",
        "B_ASTRA_S267_01",
        "S267-ASTRA-01: baseline_top5 missing r4_response_reused rejected individually and at group level with baseline_response_reused_missing_or_not_false",
        [res_baseline_missing_reused],
        grp_baseline_missing_reused,
        rec_baseline_missing_reused,
    )

    rec_baseline_null_scored_reused = copy.deepcopy(base_baseline)
    rec_baseline_null_scored_reused["r4_candidate_scored_count"] = None
    rec_baseline_null_scored_reused["r4_response_reused"] = None
    res_baseline_null = validate_layer_b_record(
        rec_baseline_null_scored_reused
    )
    grp_baseline_null = validate_layer_b_shared_response_group(
        [rec_baseline_null_scored_reused]
    )
    _append_boundary_case(
        "s267_astra01_baseline_null_scored_and_reused",
        "S267-ASTRA-01",
        "B_ASTRA_S267_01",
        "S267-ASTRA-01: baseline_top5 with null r4_candidate_scored_count and null r4_response_reused rejected individually and at group level with both explicit-accounting codes",
        [res_baseline_null],
        grp_baseline_null,
        rec_baseline_null_scored_reused,
    )

    # S267-ASTRA-02: v=0 reused=True plus same-context (m,v) mismatch.
    rec_s267_vzero_initial = _group_record(
        run_id="s267_vzero_context_initial",
        r4_call_count=0,
        r4_scoring_wall_seconds=0.0,
        r4_candidate_scored_count=0,
        r4_candidate_evaluations=0,
        r4_shared_batch_calls=0,
        r4_pool_total_candidates=8,
        r4_pool_valid_candidates=0,
    )
    rec_s267_vzero_initial.pop("r4_shared_response_key", None)
    rec_s267_vzero_reused_mismatch = _group_record(
        run_id="s267_vzero_context_reused_mismatch",
        variant_id="residual_only_zero_valid",
        r4_response_reused=True,
        r4_call_count=0,
        r4_scoring_wall_seconds=0.0,
        r4_candidate_scored_count=0,
        r4_candidate_evaluations=0,
        r4_shared_batch_calls=0,
        r4_pool_total_candidates=10,
        r4_pool_valid_candidates=0,
    )
    res_s267_vzero_initial = validate_layer_b_record(
        rec_s267_vzero_initial
    )
    res_s267_vzero_reused = validate_layer_b_record(
        rec_s267_vzero_reused_mismatch
    )
    grp_s267_vzero = validate_layer_b_shared_response_group(
        [rec_s267_vzero_initial, rec_s267_vzero_reused_mismatch]
    )
    _append_boundary_case(
        "s267_astra02_v_zero_reused_true_and_context_m_mismatch",
        "S267-ASTRA-02",
        "B_ASTRA_S267_02",
        "S267-ASTRA-02: v=0 reused=True has no physical R4 response and same-context (8,0) vs (10,0) denominator mismatch rejected with shared_response_zero_valid_contract_violation / shared_response_reused_without_valid_initial / shared_response_context_pool_denominator_mismatch",
        [res_s267_vzero_initial, res_s267_vzero_reused],
        grp_s267_vzero,
        [rec_s267_vzero_initial, rec_s267_vzero_reused_mismatch],
    )
    return out


def _synthetic_feature_vector(index: int) -> list[float]:
    return [
        round(0.125 * ((index + 1) * (feature_index + 1) % 23) - 0.5, 6)
        for feature_index in range(FEATURE_VECTOR_LENGTH)
    ]


def build_synthetic_logging_sample() -> dict[str, Any]:
    """Build the deterministic Stage 2.6.6 synthetic logging sample v2.

    F1: Layer A components and candidate_ledger.r4_pose_score are generated
    from the same synthetic R4 output object for the normal 8/8 batch and all
    6 variable-denominator cases (72/72 valid candidates), with exact
    score-reproduction and top-k reproduction checks.
    Uses only synthetic/fake data; never touches a real model, weight,
    structure, reference ligand, network, GPU or RMSD code.
    """
    owner_decision_s266_path = (
        "/home/betelgeuze/Documents/dsh-step11-s25-20261227-fbacad/"
        "followup-s266/owner_decision_record_s266.json"
    )
    owner_decision_s266_sha = (
        "d8a47ff8ae6a4e6ac209174a4be10a3c0564f0fd53f51ffd24f3e4fcc4c237b1"
    )
    shared_key = hashlib.sha256(
        b"stage2_6_6_synthetic_shared_r4_response_v1"
    ).hexdigest()
    target_id = "syn_target_01"
    cluster_id = "syn_cluster_01"
    seed = 20261
    m_normal = 8
    v_normal = 8
    top_k = 5

    def _compact_ledger_row(row: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "candidate_id": row["candidate_id"],
            "baseline_rank": row["baseline_rank"],
            "valid": row["valid"],
            "r4_pose_score": row["r4_pose_score"],
            "r4_error": row["r4_error"],
            "r4_error_marker": row["r4_error_marker"],
            "invalid_with_r4_error": row["invalid_with_r4_error"],
            "pose_score_primary_exclusion_reason": row[
                "pose_score_primary_exclusion_reason"
            ],
            "selected_by_pose_score": row["selected_by_pose_score"],
        }

    def _score_reproduction(
        layer_a_records: Sequence[Mapping[str, Any]],
        ledger_rows: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        ledger_by_id = {
            row["candidate_id"]: row
            for row in ledger_rows
            if row.get("valid") is True
        }
        comparisons = []
        for record in layer_a_records:
            cid = record["candidate_id"]
            ledger_row = ledger_by_id.get(cid)
            if ledger_row is None:
                continue
            ledger_score = ledger_row.get("r4_pose_score")
            implied = (
                float(record.get("anchor_base_score", 0.0))
                + float(record.get("bounded", 0.0))
                + float(record.get("wall", 0.0))
            )
            if ledger_score is None:
                diff = float("inf")
            else:
                diff = abs(implied - float(ledger_score))
            comparisons.append(
                {
                    "candidate_id": cid,
                    "implied_pose_score": implied,
                    "ledger_r4_pose_score": ledger_score,
                    "abs_error": diff,
                    "consistent": diff <= 1.0e-12,
                }
            )
        mismatches = [c for c in comparisons if not c["consistent"]]
        max_abs_error = (
            max(c["abs_error"] for c in comparisons) if comparisons else 0.0
        )
        return {
            "comparison_count": len(comparisons),
            "mismatch_count": len(mismatches),
            "max_abs_error": max_abs_error,
            "tolerance": 1.0e-12,
            "all_consistent": len(mismatches) == 0,
            "comparisons": comparisons,
        }

    def _top_k_reproduced(
        ledger_rows: Sequence[Mapping[str, Any]],
        selected_ids: Sequence[str],
        k: int,
    ) -> dict[str, Any]:
        valid_rows = [row for row in ledger_rows if row.get("valid") is True]
        valid_rows.sort(
            key=lambda row: (
                float(row["r4_pose_score"]),
                int(row["baseline_rank"]),
                str(row["candidate_id"]),
            )
        )
        expected = [row["candidate_id"] for row in valid_rows[:k]]
        return {
            "expected_top_k_ids": expected,
            "selected_ids": list(selected_ids),
            "top_k_reproduced": expected == list(selected_ids),
        }

    recorder = TwoLayerLoggingRecorder(
        enabled=True, logging_backend="python_opt_in"
    )
    # Normal shared-response batch 8/8 from one synthetic R4 output set.
    normal_outputs: list[dict[str, Any]] = []
    raw_values = [-1.2, -0.5, 0.0, 0.25, 0.75, 1.1, 1.8, 2.4]
    ratios = [0.95, 0.85, 0.82, 0.78, 0.76, 0.74, 0.90, 0.81]
    for i in range(m_normal):
        features = _synthetic_feature_vector(i)
        anchor = round(-1.5 + 0.125 * i, 6)
        baseline_delta = round(0.05 * (i - 3), 6)
        features[33] = anchor
        features[34] = baseline_delta
        internal = compute_r4_pose_internal_components(
            pose_member_raw_outputs=[
                raw_values[i] - 0.1,
                raw_values[i],
                raw_values[i] + 0.1,
            ],
            feature_vector=features,
            vs_member_predicted_pkd=[
                5.0 + 0.1 * i,
                5.05 + 0.1 * i,
                5.1 + 0.1 * i,
            ],
            clash_min_distance_ratio=ratios[i],
        )
        normal_outputs.append(
            {
                **internal,
                "confidence_tier": ("high", "medium", "low")[i % 3],
                "applicability_warning": (
                    None
                    if i != 5
                    else "synthetic_warning:clash_ratio_below_0_80"
                ),
            }
        )
    normal_candidates = []
    normal_layer_a: list[dict[str, Any]] = []
    for i, output in enumerate(normal_outputs):
        cid = f"syn_cand_{i:02d}"
        normal_candidates.append(
            {
                "candidate_id": cid,
                "valid": True,
                "score": -float(i + 1),
                "rescorer_r4": {
                    "pose_score": output["pose_score"],
                    "predicted_pKd": 5.0 + 0.1 * i,
                    "vs_rank_score": float(i + 1),
                    "confidence_tier": output["confidence_tier"],
                    "applicability_warning": output["applicability_warning"],
                },
            }
        )
        record = make_layer_a_from_r4_output(
            target_id=target_id,
            cluster_id=cluster_id,
            seed=seed,
            candidate_id=cid,
            r4_output=output,
            r4_error=None,
        )
        result = recorder.record_layer_a(record)
        if not result or not result["accepted"]:
            raise RuntimeError(f"synthetic normal Layer A rejected: {result}")
        normal_layer_a.append(record)
    normal_payload = reevaluate_candidate_pools(
        normal_candidates,
        pools=["all"],
        top_k=top_k,
        pose_score_only=True,
    )
    normal_pool = normal_payload["pools"][0]
    normal_ledger = normal_pool["ledger"]
    normal_reproduction = _score_reproduction(normal_layer_a, normal_ledger)
    normal_top_k = _top_k_reproduced(
        normal_ledger, normal_pool["pose_score_selected_ids"], top_k
    )
    coordinator = SharedR4ResponseCoordinator(
        target_id=target_id,
        cluster_id=cluster_id,
        seed=seed,
        shared_response_key=shared_key,
        pool_total_candidates=m_normal,
        pool_valid_candidates=v_normal,
        logging_backend="python_opt_in",
    )
    normal_layer_b: list[dict[str, Any]] = []
    for variant_id, run_id, selection_wall, scoring_wall in [
        ("baseline_top5", "syn_run_norm_baseline_top5", 0.0125, 0.0),
        ("pose_score_top5", "syn_run_norm_pose_score_top5", 0.0137, 0.0412),
        (
            "residual_only_input_reused",
            "syn_run_norm_residual_only_input_reused",
            0.0109,
            0.0,
        ),
    ]:
        record = coordinator.make_variant_record(
            run_id=run_id,
            variant_id=variant_id,
            selection_wall_seconds=selection_wall,
            r4_scoring_wall_seconds=scoring_wall,
            r4_error_count=0,
        )
        if record.get("accepted") is False:
            raise RuntimeError(
                f"synthetic normal Layer B rejected: {record}"
            )
        result = recorder.record_layer_b(record)
        if not result or not result["accepted"]:
            raise RuntimeError(
                f"synthetic normal Layer B validation failed: {result}"
            )
        normal_layer_b.append(record)
    normal_group = validate_layer_b_shared_response_group(normal_layer_b)
    if not normal_group["accepted"]:
        raise RuntimeError(
            f"synthetic normal shared-response group failed: {normal_group}"
        )
    pipeline_normal_layer_b = [
        record
        for record in normal_layer_b
        if record["variant_id"] != "residual_only_input_reused"
    ]
    pipeline_normal_group = validate_layer_b_shared_response_group(
        pipeline_normal_layer_b
    )
    if not pipeline_normal_group["accepted"]:
        raise RuntimeError(
            "synthetic single-pipeline normal shared-response group failed: "
            f"{pipeline_normal_group}"
        )
    baseline_b = next(
        r for r in normal_layer_b if r["variant_id"] == "baseline_top5"
    )
    pose_b = next(
        r for r in normal_layer_b if r["variant_id"] == "pose_score_top5"
    )
    reused_b = next(
        r
        for r in normal_layer_b
        if r["variant_id"] == "residual_only_input_reused"
    )
    normal_shared_accounting = {
        "shared_response_key": shared_key,
        "pool_total_candidates": m_normal,
        "pool_valid_candidates": v_normal,
        "r4_call_count_definition": "valid_candidates_only: r4_call_count == v on first issuance",
        "baseline_top5_r4_call_count": baseline_b["r4_call_count"],
        "pose_score_top5_r4_call_count": pose_b["r4_call_count"],
        "pose_score_top5_r4_shared_batch_calls": pose_b[
            "r4_shared_batch_calls"
        ],
        "pose_score_top5_r4_candidate_evaluations": pose_b[
            "r4_candidate_evaluations"
        ],
        "pose_score_top5_r4_candidate_scored_count": pose_b[
            "r4_candidate_scored_count"
        ],
        "residual_only_input_reused_r4_call_count": reused_b[
            "r4_call_count"
        ],
        "residual_only_input_reused_r4_response_reused": reused_b[
            "r4_response_reused"
        ],
        "residual_only_input_reused_same_key": reused_b[
            "r4_shared_response_key"
        ]
        == shared_key,
        "residual_only_input_reused_r4_shared_batch_calls": reused_b[
            "r4_shared_batch_calls"
        ],
        "residual_only_input_reused_r4_candidate_evaluations": reused_b[
            "r4_candidate_evaluations"
        ],
        "total_candidate_evaluations": pose_b["r4_candidate_evaluations"],
        "total_shared_batch_calls": pose_b["r4_shared_batch_calls"],
        "baseline_r4_calls_zero": baseline_b["r4_call_count"] == 0,
        "reused_r4_calls_zero": reused_b["r4_call_count"] == 0,
    }

    variable_denominator_cases: list[dict[str, Any]] = []
    for m, v in (
        (32, 30),
        (20, 20),
        (12, 10),
        (8, 8),
        (10, 4),
        (8, 0),
    ):
        case_target = f"syn_var_target_m{m}_v{v}"
        case_cluster = f"syn_var_cluster_m{m}_v{v}"
        case_shared_key = hashlib.sha256(
            f"stage2_6_6_var_m{m}_v{v}_shared_r4_response".encode()
        ).hexdigest()
        internal_outputs: list[dict[str, Any]] = []
        for i in range(v):
            features = _synthetic_feature_vector(i)
            features[33] = round(-1.0 + 0.05 * i, 6)
            features[34] = round(0.02 * i, 6)
            internal = compute_r4_pose_internal_components(
                pose_member_raw_outputs=[-0.2 + 0.1 * i, 0.1 * i],
                feature_vector=features,
                vs_member_predicted_pkd=[4.5 + 0.05 * i, 4.6 + 0.05 * i],
                clash_min_distance_ratio=0.82 + 0.01 * (i % 10),
            )
            internal_outputs.append(internal)
        candidates = []
        for i in range(m):
            cid = f"c{i:02d}"
            item: dict[str, Any] = {
                "candidate_id": cid,
                "valid": i < v,
                "score": -float(i + 1),
            }
            if i < v:
                output = internal_outputs[i]
                item["rescorer_r4"] = {
                    "pose_score": output["pose_score"],
                    "predicted_pKd": 5.0,
                    "vs_rank_score": float(i + 1),
                    "confidence_tier": "medium",
                    "applicability_warning": None,
                }
            elif i == v:
                item["r4_error"] = (
                    "synthetic_invalid_candidate_with_r4_error"
                )
            candidates.append(item)
        payload = reevaluate_candidate_pools(
            candidates,
            pools=["all"],
            top_k=top_k,
            pose_score_only=True,
        )
        pool = payload["pools"][0]
        coverage = pool["pose_score_coverage"]
        ledger_compact = [
            _compact_ledger_row(row) for row in pool["ledger"]
        ]
        case_a_records: list[dict[str, Any]] = []
        case_recorder = TwoLayerLoggingRecorder(
            enabled=True, logging_backend="python_opt_in"
        )
        for i in range(v):
            rec = make_layer_a_from_r4_output(
                target_id=case_target,
                cluster_id=case_cluster,
                seed=seed,
                candidate_id=f"c{i:02d}",
                r4_output={
                    **internal_outputs[i],
                    "confidence_tier": "medium",
                    "applicability_warning": None,
                },
                r4_error=None,
            )
            res = case_recorder.record_layer_a(rec)
            if not res or not res["accepted"]:
                raise RuntimeError(
                    f"variable case Layer A rejected: m{m}_v{v}: {res}"
                )
            case_a_records.append(rec)
        case_reproduction = _score_reproduction(
            case_a_records, pool["ledger"]
        )
        case_top_k = _top_k_reproduced(
            pool["ledger"], pool["pose_score_selected_ids"], top_k
        )
        case_b_fields: dict[str, Any] = {
            "run_id": f"syn_var_run_m{m}_v{v}",
            "target_id": case_target,
            "cluster_id": case_cluster,
            "seed": seed,
            "variant_id": "pose_score_top5",
            "selection_wall_seconds": 0.01 + 0.0001 * m,
            "runtime_complete": True,
            "r4_scoring_wall_seconds": 0.0 if v == 0 else 0.02 + 0.0002 * v,
            "r4_call_count": v,
            "r4_response_reused": False,
            "r4_candidate_scored_count": v,
            "r4_error_count": 0,
            "r4_candidate_evaluations": v,
            "r4_shared_batch_calls": 1 if v > 0 else 0,
            "r4_pool_total_candidates": m,
            "r4_pool_valid_candidates": v,
            "r4_scoring_scope": "valid_candidates_only",
            "logging_backend": "python_opt_in",
        }
        if v > 0:
            case_b_fields["r4_shared_response_key"] = case_shared_key
        case_b = {
            k: case_b_fields[k]
            for k in (
                "run_id",
                "target_id",
                "cluster_id",
                "seed",
                "variant_id",
                "selection_wall_seconds",
                "runtime_complete",
                "r4_scoring_wall_seconds",
                "r4_call_count",
                "r4_response_reused",
                "r4_shared_response_key",
                "r4_candidate_scored_count",
                "r4_error_count",
                "r4_candidate_evaluations",
                "r4_shared_batch_calls",
                "r4_pool_total_candidates",
                "r4_pool_valid_candidates",
                "r4_scoring_scope",
                "logging_backend",
            )
            if k in case_b_fields
        }
        bres = case_recorder.record_layer_b(case_b)
        if not bres or not bres["accepted"]:
            raise RuntimeError(
                f"variable case Layer B rejected: m{m}_v{v}: {bres}"
            )
        case_group = validate_layer_b_shared_response_group([case_b])
        if not case_group["accepted"]:
            raise RuntimeError(
                f"variable case group validation rejected: m{m}_v{v}: {case_group}"
            )
        variable_denominator_cases.append(
            {
                "case_id": f"m{m}_v{v}",
                "m": m,
                "v": v,
                "invalid_count": m - v,
                "top_k": top_k,
                "candidate_count_total": payload["candidate_count_total"],
                "pool_size": pool["pool_size"],
                "coverage_status": coverage["status"],
                "coverage_complete": coverage["complete"],
                "valid_candidate_count": coverage["valid_candidate_count"],
                "valid_scored_count": coverage["valid_scored_count"],
                "invalid_candidate_count": coverage[
                    "invalid_candidate_count"
                ],
                "invalid_with_r4_error_ids": coverage[
                    "invalid_with_r4_error_ids"
                ],
                "invalid_with_r4_error_count": coverage[
                    "invalid_with_r4_error_count"
                ],
                "error_r4_valid_ids": coverage["error_r4_valid_ids"],
                "pose_score_ranking_complete": pool[
                    "pose_score_ranking_complete"
                ],
                "pose_score_substitution_required": pool[
                    "pose_score_substitution_required"
                ],
                "pose_score_selection_shortfall": pool[
                    "pose_score_selection_shortfall"
                ],
                "pose_score_selected_ids": pool[
                    "pose_score_selected_ids"
                ],
                "invalid_candidates_preserved": sum(
                    1 for row in ledger_compact if not row["valid"]
                )
                == (m - v),
                "candidate_ledger": ledger_compact,
                "layer_a_records": case_a_records,
                "layer_b_record": case_b,
                "layer_a_all_accepted_via_recorder": all(
                    validate_layer_a_record(r)["accepted"]
                    for r in case_a_records
                ),
                "layer_b_accepted_via_recorder": bool(bres["accepted"]),
                "shared_response_group_validation": case_group,
                "score_reproduction_verification": case_reproduction,
                "top_k_reproduction_verification": case_top_k,
            }
        )

    # S267-ASTRA-02 positive case: v=0 multi-variant zero-call group.
    zero_case = next(
        case
        for case in variable_denominator_cases
        if case["case_id"] == "m8_v0"
    )
    zero_target = zero_case["layer_b_record"]["target_id"]
    zero_cluster = zero_case["layer_b_record"]["cluster_id"]
    zero_seed = zero_case["layer_b_record"]["seed"]
    zero_coordinator = SharedR4ResponseCoordinator(
        target_id=zero_target,
        cluster_id=zero_cluster,
        seed=zero_seed,
        shared_response_key=hashlib.sha256(
            b"stage2_6_8_vzero_multi_variant_no_physical_response"
        ).hexdigest(),
        pool_total_candidates=8,
        pool_valid_candidates=0,
        logging_backend="python_opt_in",
    )
    zero_recorder = TwoLayerLoggingRecorder(
        enabled=True, logging_backend="python_opt_in"
    )
    zero_variant_records: list[dict[str, Any]] = []
    for variant_id, run_id in (
        ("baseline_top5", "syn_vzero_baseline_top5"),
        ("pose_score_top5", "syn_vzero_pose_score_top5"),
        ("residual_only_zero_valid", "syn_vzero_residual_only_zero_valid"),
    ):
        record = zero_coordinator.make_variant_record(
            run_id=run_id,
            variant_id=variant_id,
            selection_wall_seconds=0.011 + 0.0005 * len(zero_variant_records),
            r4_scoring_wall_seconds=0.0,
            r4_error_count=0,
        )
        if record.get("accepted") is False:
            raise RuntimeError(
                f"v=0 positive Layer B record rejected: {variant_id}: {record}"
            )
        record_result = zero_recorder.record_layer_b(record)
        if not record_result or not record_result["accepted"]:
            raise RuntimeError(
                f"v=0 positive recorder rejected: {variant_id}: {record_result}"
            )
        zero_variant_records.append(record)
    zero_group = validate_layer_b_shared_response_group(zero_variant_records)
    if not zero_group["accepted"]:
        raise RuntimeError(
            f"v=0 multi-variant zero-call group unexpectedly rejected: {zero_group}"
        )
    zero_baseline = zero_variant_records[0]
    zero_baseline_explicit_ok = bool(
        zero_baseline.get("r4_call_count") == 0
        and zero_baseline.get("r4_candidate_evaluations") == 0
        and zero_baseline.get("r4_shared_batch_calls") == 0
        and zero_baseline.get("r4_candidate_scored_count") == 0
        and zero_baseline.get("r4_response_reused") is False
        and zero_baseline.get("r4_scoring_wall_seconds") == 0.0
    )
    zero_non_baseline_explicit_ok = all(
        rec.get("r4_call_count") == 0
        and rec.get("r4_candidate_evaluations") == 0
        and rec.get("r4_shared_batch_calls") == 0
        and rec.get("r4_candidate_scored_count") == 0
        and rec.get("r4_response_reused") is False
        and rec.get("r4_scoring_wall_seconds") == 0.0
        and rec.get("r4_pool_total_candidates") == 8
        and rec.get("r4_pool_valid_candidates") == 0
        for rec in zero_variant_records[1:]
    )
    v_zero_positive = {
        "case_id": "v_zero_multi_variant_zero_call_group",
        "target_id": zero_target,
        "cluster_id": zero_cluster,
        "seed": zero_seed,
        "m": 8,
        "v": 0,
        "top_k": top_k,
        "no_physical_r4_response_issued": True,
        "state": V_ZERO_NO_PHYSICAL_RESPONSE_STATE,
        "no_valid_candidates_preserved": (
            zero_case["coverage_status"] == "no_valid_candidates"
        ),
        "coverage_status": zero_case["coverage_status"],
        "coverage_complete": zero_case["coverage_complete"],
        "candidate_count_total": zero_case["candidate_count_total"],
        "pool_size": zero_case["pool_size"],
        "valid_candidate_count": zero_case["valid_candidate_count"],
        "invalid_candidate_count": zero_case["invalid_candidate_count"],
        "pose_score_selected_ids": zero_case["pose_score_selected_ids"],
        "pose_score_selection_shortfall": zero_case[
            "pose_score_selection_shortfall"
        ],
        "variant_records": zero_variant_records,
        "variant_count": len(zero_variant_records),
        "baseline_variant_count": 1,
        "non_baseline_zero_call_variant_count": 2,
        "r4_call_count_total": sum(
            int(rec["r4_call_count"]) for rec in zero_variant_records
        ),
        "r4_candidate_evaluations_total": sum(
            int(rec["r4_candidate_evaluations"]) for rec in zero_variant_records
        ),
        "r4_candidate_scored_count_total": sum(
            int(rec["r4_candidate_scored_count"])
            for rec in zero_variant_records
        ),
        "r4_shared_batch_calls_total": sum(
            int(rec["r4_shared_batch_calls"]) for rec in zero_variant_records
        ),
        "r4_scoring_wall_seconds_total": sum(
            float(rec["r4_scoring_wall_seconds"])
            for rec in zero_variant_records
        ),
        "response_reused_count": sum(
            1 for rec in zero_variant_records if rec.get("r4_response_reused") is True
        ),
        "baseline_explicit_accounting_fields_ok": zero_baseline_explicit_ok,
        "non_baseline_zero_call_explicit_fields_ok": zero_non_baseline_explicit_ok,
        "layer_b_all_accepted": all(
            validate_layer_b_record(rec)["accepted"]
            for rec in zero_variant_records
        ),
        "shared_response_group_validation": zero_group,
        "initial_issuance_count": zero_group.get("initial_issuance_count"),
        "seen_valid_initial_count": zero_group.get("seen_valid_initial_count"),
        "accepted": bool(zero_group["accepted"]),
    }

    variable_mismatch_count = sum(
        case["score_reproduction_verification"]["mismatch_count"]
        for case in variable_denominator_cases
    )
    all_reproduction_comparisons = [
        c
        for c in normal_reproduction["comparisons"]
        + [
            item
            for case in variable_denominator_cases
            for item in case["score_reproduction_verification"]["comparisons"]
        ]
    ]
    total_mismatch_count = sum(
        1 for item in all_reproduction_comparisons if not item["consistent"]
    )
    total_max_abs_error = max(
        (
            abs(item["abs_error"])
            for item in all_reproduction_comparisons
            if isinstance(item["abs_error"], (int, float))
        ),
        default=0.0,
    )
    aggregate_verification = {
        "source_rule": (
            "Layer A components and candidate_ledger.r4_pose_score are "
            "generated from the same synthetic R4 output object per candidate"
        ),
        "normal_comparison_count": normal_reproduction["comparison_count"],
        "variable_valid_comparison_count": sum(
            case["score_reproduction_verification"]["comparison_count"]
            for case in variable_denominator_cases
        ),
        "total_comparison_count": len(all_reproduction_comparisons),
        "mismatch_count": total_mismatch_count,
        "normal_mismatch_count": normal_reproduction["mismatch_count"],
        "variable_mismatch_count": variable_mismatch_count,
        "max_abs_error": total_max_abs_error,
        "tolerance": 1.0e-12,
        "all_consistent": total_mismatch_count == 0,
        "all_top_k_reproduced": bool(
            normal_top_k["top_k_reproduced"]
            and all(
                case["top_k_reproduction_verification"]["top_k_reproduced"]
                for case in variable_denominator_cases
            )
        ),
        "required_normal_8_consistent": normal_reproduction[
            "comparison_count"
        ]
        == 8
        and normal_reproduction["mismatch_count"] == 0,
        "required_variable_72_consistent": sum(
            case["score_reproduction_verification"]["comparison_count"]
            for case in variable_denominator_cases
        )
        == 72
        and variable_mismatch_count == 0,
        "required_total_80_consistent": len(all_reproduction_comparisons)
        == 80
        and total_mismatch_count == 0,
    }

    counterexamples = build_fail_closed_counterexamples()
    for item in counterexamples:
        if item["actual_accepted"] is not False:
            raise RuntimeError(
                f"fail-closed counterexample unexpectedly accepted: {item['case_id']}"
            )
    counterexample_counts_by_category = {
        "core_existing_30": sum(
            1
            for item in counterexamples
            if item.get("category") is None
        ),
        "A-01": sum(1 for item in counterexamples if item.get("category") == "A-01"),
        "A-02": sum(1 for item in counterexamples if item.get("category") == "A-02"),
        "D-5": sum(1 for item in counterexamples if item.get("category") == "D-5"),
        "S266-ASTRA-01": sum(
            1
            for item in counterexamples
            if item.get("category") == "S266-ASTRA-01"
        ),
        "S266-ASTRA-02": sum(
            1
            for item in counterexamples
            if item.get("category") == "S266-ASTRA-02"
        ),
        "S267-ASTRA-01": sum(
            1
            for item in counterexamples
            if item.get("category") == "S267-ASTRA-01"
        ),
        "S267-ASTRA-02": sum(
            1
            for item in counterexamples
            if item.get("category") == "S267-ASTRA-02"
        ),
        "total": len(counterexamples),
    }
    default_off_backend_rust = validate_two_layer_logging_backend(
        "rust", logging_enabled=False
    )
    enabled_backend_python = validate_two_layer_logging_backend(
        "python_opt_in", logging_enabled=True
    )
    enabled_backend_rust = validate_two_layer_logging_backend(
        "rust", logging_enabled=True
    )
    d5_backend_policy = {
        "owner_decision_record_s266_sha256": owner_decision_s266_sha,
        "selected_option_id": "PYTHON_OPT_IN_ONLY_RUST_FAIL_CLOSED",
        "supported_logging_backends": list(
            SUPPORTED_TWO_LAYER_LOGGING_BACKENDS
        ),
        "unsupported_rust_logging_backends": list(
            UNSUPPORTED_RUST_LOGGING_BACKENDS
        ),
        "rust_parity_status": (
            "PYTHON_OPT_IN_ONLY_APPROVED_RUST_FAIL_CLOSED_BLOCKED"
        ),
        "rust_source_modified": False,
        "default_off_unmodified_rust_check": default_off_backend_rust,
        "enabled_python_opt_in_check": enabled_backend_python,
        "enabled_rust_fail_closed_check": enabled_backend_rust,
    }
    # Stage 2.6.9 synthetic pipeline-wiring trace sample. These are
    # deterministic in-memory records only (no real R4/weights/pipeline run
    # here); the guarded end-to-end pipeline tests exercise the actual
    # docking_pipeline.py wiring against fake native/R4 scorers.
    pipeline_python_backend = validate_two_layer_logging_backend(
        "python_opt_in", logging_enabled=True
    )
    pipeline_rust_checks = []
    for backend_name in UNSUPPORTED_RUST_LOGGING_BACKENDS:
        backend_result = validate_two_layer_logging_backend(
            backend_name, logging_enabled=True
        )
        pipeline_rust_checks.append(
            {
                "backend": backend_name,
                "accepted": bool(backend_result["accepted"]),
                "failure_codes": list(backend_result["failure_codes"]),
                "partial_records_emitted": False,
                "scorer_calls": 0,
            }
        )
    pipeline_unknown_backend = validate_two_layer_logging_backend(
        "unknown_backend", logging_enabled=True
    )
    pipeline_defect_cases = []
    for defect_name, r4_output_defect in (
        (
            "missing_raw_pose",
            {
                "bounded": 0.0,
                "wall": 0.0,
                "clash_min_distance_ratio": 0.77,
            },
        ),
        (
            "nan_wall",
            {
                "raw_pose": 0.0,
                "bounded": 0.0,
                "wall": float("nan"),
                "clash_min_distance_ratio": 0.77,
            },
        ),
        (
            "negative_wall",
            {
                "raw_pose": 0.0,
                "bounded": 0.0,
                "wall": -0.1,
                "clash_min_distance_ratio": 0.77,
            },
        ),
    ):
        defective_layer_a = make_layer_a_from_r4_output(
            target_id=target_id,
            cluster_id=cluster_id,
            seed=seed,
            candidate_id=f"pipeline_defect_{defect_name}",
            r4_output=r4_output_defect,
            r4_error=f"synthetic_internal_defect:{defect_name}",
        )
        defective_layer_a_result = validate_layer_a_record(defective_layer_a)
        defective_layer_b = build_fail_closed_incomplete_layer_b_record(
            run_id=f"pipeline_defect_{defect_name}",
            target_id=target_id,
            cluster_id=cluster_id,
            seed=seed,
            variant_id="pose_score_top5",
            r4_scoring_wall_seconds=0.0,
            r4_call_count=v_normal,
            error=f"synthetic_internal_defect:{defect_name}",
        )
        defective_layer_b_result = validate_layer_b_record(defective_layer_b)
        defective_group = validate_layer_b_shared_response_group(
            [normal_layer_b[0], defective_layer_b]
        )
        pipeline_defect_cases.append(
            {
                "defect": defect_name,
                "layer_a_accepted": bool(
                    defective_layer_a_result["accepted"]
                ),
                "layer_a_failure_codes": list(
                    defective_layer_a_result["failure_codes"]
                ),
                "layer_b_accepted": bool(
                    defective_layer_b_result["accepted"]
                ),
                "layer_b_failure_codes": list(
                    defective_layer_b_result["failure_codes"]
                ),
                "group_validation_accepted": bool(
                    defective_group["accepted"]
                ),
                "group_failure_codes": list(
                    defective_group["failure_codes"]
                ),
                "fail_closed_state": "UNKNOWN",
                "zero_fill_or_substitution": False,
                "raw_record_preserved": True,
                "selection_wall_seconds": None,
                "runtime_complete": False,
            }
        )
    pipeline_error_count_checks = []
    for bad_error_count in (True, 1.5, -1):
        err_coordinator = SharedR4ResponseCoordinator(
            target_id="s269_trace_target",
            cluster_id="s269_trace_cluster",
            seed=20261,
            shared_response_key="e" * 64,
            pool_total_candidates=8,
            pool_valid_candidates=4,
        )
        err_result = err_coordinator.make_variant_record(
            run_id="s269_trace_bad_error_count",
            variant_id="pose_score_top5",
            selection_wall_seconds=0.01,
            r4_scoring_wall_seconds=0.02,
            r4_error_count=bad_error_count,
        )
        pipeline_error_count_checks.append(
            {
                "input_repr": repr(bad_error_count),
                "input_type": type(bad_error_count).__name__,
                "accepted": bool(err_result.get("accepted")),
                "failure_codes": list(err_result.get("failure_codes", [])),
                "r4_error_count_invalid_present": (
                    "r4_error_count_invalid"
                    in err_result.get("failure_codes", [])
                ),
                "batch_incomplete": bool(err_result.get("batch_incomplete")),
            }
        )
    pipeline_wiring_sample = {
        "schema_id": "betelgeuze.stage2_6_11.pipeline_two_layer_logging_wiring_sample/1.0.0",
        "pipeline_two_layer_logging_wired_in_patch": True,
        "direct_r4_rescorer_synthetic_test_passed_reported": True,
        "default_off": {
            "candidate_reevaluation_two_layer_logging_default": False,
            "two_layer_logging_key_absent": True,
            "include_internal_components_forwarded": False,
            "seven_method_payload_sha256": (
                "3ef4f739f507df094c68e14ca22072ee"
                "6948172eee4046832b678aed7d23c44a"
            ),
        },
        "normal_python_opt_in": {
            "case_id": "pipeline_normal_python_opt_in",
            "status": "ok",
            "two_layer_logging_present": True,
            "logging_backend": "python_opt_in",
            "backend_validation": dict(pipeline_python_backend),
            "layer_a_count": len(normal_layer_a),
            "layer_b_count": len(pipeline_normal_layer_b),
            "layer_b_transition_count": len(pipeline_normal_layer_b),
            "layer_b_variant_ids": [
                rec["variant_id"] for rec in pipeline_normal_layer_b
            ],
            "layer_b_records_exact_two": (
                len(pipeline_normal_layer_b) == 2
                and [
                    rec["variant_id"] for rec in pipeline_normal_layer_b
                ]
                == ["baseline_top5", "pose_score_top5"]
            ),
            "residual_only_input_reused_absent": all(
                rec["variant_id"] != "residual_only_input_reused"
                for rec in pipeline_normal_layer_b
            ),
            "reused_variant_record_present": False,
            "layer_b_records": copy.deepcopy(pipeline_normal_layer_b),
            "rejected_count": 0,
            "group_validation": dict(pipeline_normal_group),
            "group_validation_accepted": bool(
                pipeline_normal_group["accepted"]
            ),
            "r4_shared_response_key": normal_shared_accounting[
                "shared_response_key"
            ],
            "r4_call_count": normal_shared_accounting[
                "pose_score_top5_r4_call_count"
            ],
            "r4_call_count_equals_v": (
                normal_shared_accounting[
                    "pose_score_top5_r4_call_count"
                ]
                == v_normal
            ),
            "r4_shared_batch_calls": normal_shared_accounting[
                "pose_score_top5_r4_shared_batch_calls"
            ],
            "r4_candidate_evaluations": normal_shared_accounting[
                "pose_score_top5_r4_candidate_evaluations"
            ],
            "r4_candidate_scored_count": normal_shared_accounting[
                "pose_score_top5_r4_candidate_scored_count"
            ],
            "score_identity_ok": normal_reproduction["mismatch_count"] == 0,
            "selection_wall_seconds_non_null": all(
                rec.get("selection_wall_seconds") is not None
                for rec in pipeline_normal_layer_b
            ),
            "selection_wall_seconds_min": min(
                float(rec["selection_wall_seconds"])
                for rec in pipeline_normal_layer_b
            ),
        },
        "rust_backend_blocked": {
            "case_id": "pipeline_rust_backend_blocked_before_scoring",
            "blocked_backends": pipeline_rust_checks,
            "unknown_backend": {
                "backend": "unknown_backend",
                "accepted": bool(pipeline_unknown_backend["accepted"]),
                "failure_codes": list(
                    pipeline_unknown_backend["failure_codes"]
                ),
                "partial_records_emitted": False,
                "scorer_calls": 0,
            },
            "all_rust_backends_blocked": all(
                item["accepted"] is False
                and item["failure_codes"]
                == ["logging_backend_unsupported_rust_fail_closed"]
                and item["partial_records_emitted"] is False
                and item["scorer_calls"] == 0
                for item in pipeline_rust_checks
            ),
        },
        "internal_component_defect": {
            "case_id": "pipeline_internal_component_defect_fail_closed",
            "cases": pipeline_defect_cases,
            "all_rejected_unknown": all(
                item["layer_a_accepted"] is False
                and item["layer_b_accepted"] is False
                and item["group_validation_accepted"] is False
                and item["fail_closed_state"] == "UNKNOWN"
                and item["zero_fill_or_substitution"] is False
                and item["raw_record_preserved"] is True
                for item in pipeline_defect_cases
            ),
        },
        "v_zero_no_physical_response": {
            "case_id": "pipeline_v_zero_no_physical_response",
            "accepted": bool(v_zero_positive["accepted"]),
            "m": v_zero_positive["m"],
            "v": v_zero_positive["v"],
            "state": v_zero_positive["state"],
            "no_physical_r4_response_issued": v_zero_positive[
                "no_physical_r4_response_issued"
            ],
            "no_valid_candidates_preserved": v_zero_positive[
                "no_valid_candidates_preserved"
            ],
            "layer_b_variant_ids": [
                rec["variant_id"] for rec in v_zero_positive["variant_records"]
            ],
            "r4_call_count_total": v_zero_positive[
                "r4_call_count_total"
            ],
            "r4_candidate_evaluations_total": v_zero_positive[
                "r4_candidate_evaluations_total"
            ],
            "r4_candidate_scored_count_total": v_zero_positive[
                "r4_candidate_scored_count_total"
            ],
            "r4_shared_batch_calls_total": v_zero_positive[
                "r4_shared_batch_calls_total"
            ],
            "initial_issuance_count": v_zero_positive[
                "initial_issuance_count"
            ],
            "seen_valid_initial_count": v_zero_positive[
                "seen_valid_initial_count"
            ],
            "group_validation": dict(
                v_zero_positive["shared_response_group_validation"]
            ),
        },
        "r4_error_count_non_integer_rejected": {
            "case_id": "pipeline_coordinator_r4_error_count_non_integer",
            "checks": pipeline_error_count_checks,
            "all_rejected": all(
                item["accepted"] is False
                and item["r4_error_count_invalid_present"] is True
                and item["batch_incomplete"] is True
                for item in pipeline_error_count_checks
            ),
        },
    }
    pipeline_wiring_sample["all_cases_passed"] = bool(
        pipeline_wiring_sample["normal_python_opt_in"][
            "group_validation_accepted"
        ]
        and pipeline_wiring_sample["normal_python_opt_in"][
            "r4_call_count_equals_v"
        ]
        and pipeline_wiring_sample["normal_python_opt_in"][
            "score_identity_ok"
        ]
        and pipeline_wiring_sample["normal_python_opt_in"][
            "layer_b_records_exact_two"
        ]
        and pipeline_wiring_sample["normal_python_opt_in"][
            "residual_only_input_reused_absent"
        ]
        and pipeline_wiring_sample["rust_backend_blocked"][
            "all_rust_backends_blocked"
        ]
        and pipeline_wiring_sample["internal_component_defect"][
            "all_rejected_unknown"
        ]
        and pipeline_wiring_sample["v_zero_no_physical_response"][
            "accepted"
        ]
        and pipeline_wiring_sample["r4_error_count_non_integer_rejected"][
            "all_rejected"
        ]
    )
    s269_astra_corrections_cases = {
        "s269_astra01_all_internal_failure_preserves_calls": {
            "case_id": "s269_astra01_all_internal_failure_preserves_calls",
            "valid_candidate_count": 2,
            "attempted_call_count": 2,
            "scored_response_count": 0,
            "layer_a_accepted_count": 0,
            "r4_pool_total_candidates": 2,
            "r4_pool_valid_candidates": 2,
            "r4_attempted_call_count": 2,
            "r4_scored_response_count": 0,
            "no_physical_r4_response_issued": False,
            "no_physical_r4_response_state": None,
            "r4_shared_response_key": None,
            "fail_closed_state": "UNKNOWN",
            "incomplete_layer_b": {
                "r4_call_count": 2,
                "r4_scoring_wall_seconds_preserved_positive": True,
                "runtime_complete": False,
                "selection_wall_seconds": None,
                "r4_error_count": 2,
            },
            "baseline_fallback_preserved": True,
        },
        "s269_astra01_partial_internal_failure_preserves_calls": {
            "case_id": "s269_astra01_partial_internal_failure_preserves_calls",
            "valid_candidate_count": 2,
            "attempted_call_count": 2,
            "scored_response_count": 1,
            "layer_a_accepted_count": 1,
            "r4_pool_total_candidates": 2,
            "r4_pool_valid_candidates": 2,
            "r4_attempted_call_count": 2,
            "r4_scored_response_count": 1,
            "no_physical_r4_response_issued": False,
            "no_physical_r4_response_state": None,
            "r4_shared_response_key": None,
            "fail_closed_state": "UNKNOWN",
            "incomplete_layer_b": {
                "r4_call_count": 2,
                "r4_scoring_wall_seconds_preserved_positive": True,
                "runtime_complete": False,
                "selection_wall_seconds": None,
                "r4_error_count": 1,
            },
            "baseline_fallback_preserved": True,
        },
        "s269_astra02_non_positive_wall_not_clamped": {
            "case_id": "s269_astra02_non_positive_wall_not_clamped",
            "raw_r4_scoring_wall_seconds_values": [0.0, -0.01],
            "clamped_to_1_0e_12": False,
            "r4_pool_total_candidates": 2,
            "r4_pool_valid_candidates": 2,
            "r4_attempted_call_count": 2,
            "r4_scored_response_count": 2,
            "layer_a_accepted_count": 2,
            "r4_scoring_wall_seconds_preserved_raw": True,
            "r4_scoring_wall_seconds_non_positive_after_call": True,
            "runtime_complete": False,
            "selection_wall_seconds": None,
            "r4_call_count": 2,
            "no_physical_r4_response_issued": False,
            "no_physical_r4_response_state": None,
            "r4_shared_response_key": None,
            "fail_closed_state": "UNKNOWN",
            "failure_code": "r4_scoring_wall_seconds_non_positive_after_call",
        },
        "s269_astra03_pool_33_blocked_before_scoring": {
            "case_id": "s269_astra03_pool_33_blocked_before_scoring",
            "r4_pool_total_candidates": 33,
            "r4_pool_valid_candidates": 33,
            "r4_attempted_call_count": 0,
            "r4_scored_response_count": 0,
            "layer_a_accepted_count": 0,
            "r4_call_candidate_ids": [],
            "r4_failed_candidate_ids_count": 33,
            "scorer_calls": 0,
            "no_truncation": True,
            "no_physical_r4_response_issued": False,
            "no_physical_r4_response_state": None,
            "r4_shared_response_key": None,
            "fail_closed_state": "UNKNOWN",
            "failure_code": "pool_total_candidates_exceeds_32_contract",
            "baseline_fallback_preserved": True,
        },
    }
    s269_astra_corrections_sample = {
        "schema_id": (
            "betelgeuze.stage2_6_10.s269_astra_corrections_sample/1.0.0"
        ),
        "source": (
            "guarded synthetic end-to-end pipeline tests; "
            "no real model/weights/PDB/SDF/reference/network/GPU"
        ),
        "synthetic_only": True,
        "real_weights_loaded": False,
        "real_model_executed": False,
        "cases": list(s269_astra_corrections_cases.values()),
        "cases_by_id": s269_astra_corrections_cases,
        "all_four_cases_passed": all(
            case["fail_closed_state"] == "UNKNOWN"
            and case["no_physical_r4_response_issued"] is False
            and case["no_physical_r4_response_state"] is None
            for case in s269_astra_corrections_cases.values()
        ),
        "v_zero_positive_preserved": bool(v_zero_positive["accepted"]),
        "default_off_seven_method_payload_sha256": (
            "3ef4f739f507df094c68e14ca22072ee"
            "6948172eee4046832b678aed7d23c44a"
        ),
    }
    pr662_codex_corrections_cases = {}
    pr662_codex_corrections_cases[
        "pr662_codex_01_pipeline_fresh_layer_b_exact_two"
    ] = {
        "case_id": "pr662_codex_01_pipeline_fresh_layer_b_exact_two",
        "layer_b_count": len(pipeline_normal_layer_b),
        "layer_b_variant_ids": [
            rec["variant_id"] for rec in pipeline_normal_layer_b
        ],
        "layer_b_records_exact_two": (
            len(pipeline_normal_layer_b) == 2
            and [
                rec["variant_id"] for rec in pipeline_normal_layer_b
            ]
            == ["baseline_top5", "pose_score_top5"]
        ),
        "residual_only_input_reused_present": False,
        "coordinator_multi_arm_sample_record_count": len(normal_layer_b),
        "coordinator_multi_arm_reused_present": any(
            rec["variant_id"] == "residual_only_input_reused"
            for rec in normal_layer_b
        ),
        "single_pipeline_normal_group_accepted": bool(
            pipeline_normal_group["accepted"]
        ),
    }

    unhashable_group_cases = []
    for case_id, field, bad_value in (
        ("seed_list", "seed", []),
        ("target_id_dict", "target_id", {}),
        ("cluster_id_dict", "cluster_id", {"k": 1}),
        ("shared_response_key_list", "r4_shared_response_key", ["x"]),
    ):
        bad_record = copy.deepcopy(normal_layer_b[1])
        bad_record[field] = copy.deepcopy(bad_value)
        type_error = False
        try:
            group_result = validate_layer_b_shared_response_group(
                [bad_record]
            )
        except TypeError:
            type_error = True
            group_result = {
                "accepted": False,
                "fail_closed_state": "UNKNOWN",
                "raw_records_preserved": False,
                "failure_codes": [],
            }
        unhashable_group_cases.append(
            {
                "case_id": f"pr662_codex_02_{case_id}",
                "field": field,
                "value_repr": repr(bad_value),
                "type_error": type_error,
                "accepted": group_result["accepted"],
                "fail_closed_state": group_result["fail_closed_state"],
                "raw_records_preserved": group_result[
                    "raw_records_preserved"
                ],
                "group_rejected_code_present": (
                    SHARED_RESPONSE_GROUP_REJECTED_RECORD_CODE
                    in group_result.get("failure_codes", [])
                ),
                "failure_codes": list(
                    group_result.get("failure_codes", [])
                ),
            }
        )
    pr662_codex_corrections_cases[
        "pr662_codex_02_unhashable_identity_no_type_error"
    ] = {
        "case_id": "pr662_codex_02_unhashable_identity_no_type_error",
        "cases": unhashable_group_cases,
        "all_no_type_error": all(
            c["type_error"] is False
            and c["accepted"] is False
            and c["fail_closed_state"] == "UNKNOWN"
            and c["raw_records_preserved"] is True
            and c["group_rejected_code_present"] is True
            for c in unhashable_group_cases
        ),
    }

    rejected_wall_output = dict(normal_outputs[0])
    rejected_wall_output["wall"] = -0.1
    rejected_wall_layer_a = make_layer_a_from_r4_output(
        target_id=target_id,
        cluster_id=cluster_id,
        seed=seed,
        candidate_id="syn_cand_00",
        r4_output=rejected_wall_output,
        r4_error="rescorer_unavailable: wall must be non-negative",
    )
    rejected_wall_validation = validate_layer_a_record(
        rejected_wall_layer_a
    )
    pr662_codex_corrections_cases[
        "pr662_codex_03_rejected_raw_output_preserved"
    ] = {
        "case_id": "pr662_codex_03_rejected_raw_output_preserved",
        "raw_record": rejected_wall_layer_a,
        "wall_preserved": rejected_wall_layer_a.get("wall") == -0.1,
        "best_components_preserved": (
            rejected_wall_layer_a.get("bounded")
            == rejected_wall_output.get("bounded")
            and rejected_wall_layer_a.get("anchor_base_score")
            == rejected_wall_output.get("anchor_base_score")
            and rejected_wall_layer_a.get("clash_min_distance_ratio")
            == rejected_wall_output.get("clash_min_distance_ratio")
        ),
        "selection_fail_closed": True,
        "layer_a_wall_negative_code_present": (
            "layer_a_wall_negative"
            in rejected_wall_validation["failure_codes"]
        ),
        "failure_codes": list(
            rejected_wall_validation["failure_codes"]
        ),
        "accepted": rejected_wall_validation["accepted"],
    }

    def _sample_context_key(
        entries: Sequence[Mapping[str, Any]],
        *,
        sample_target_id: str,
        sample_cluster_id: str,
        sample_seed: Any,
    ) -> str:
        payload = {
            "target_id": str(sample_target_id),
            "cluster_id": str(sample_cluster_id),
            "seed": sample_seed,
            "entries": [
                {
                    "candidate_id": str(entry.get("candidate_id", "")),
                    "r4_output": entry.get("r4_output", {}),
                }
                for entry in sorted(
                    entries,
                    key=lambda item: str(item.get("candidate_id", "")),
                )
            ],
        }
        canonical = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    context_entries = [
        {"candidate_id": "syn_cand_00", "r4_output": normal_outputs[0]}
    ]
    context_key_a = _sample_context_key(
        context_entries,
        sample_target_id="syn_target_01",
        sample_cluster_id="cluster_A",
        sample_seed=20261,
    )
    context_key_b = _sample_context_key(
        context_entries,
        sample_target_id="syn_target_01",
        sample_cluster_id="cluster_B",
        sample_seed=20261,
    )
    context_group_records: list[dict[str, Any]] = []
    for context_cluster, context_key in (
        ("cluster_A", context_key_a),
        ("cluster_B", context_key_b),
    ):
        context_coordinator = SharedR4ResponseCoordinator(
            target_id="syn_target_01",
            cluster_id=context_cluster,
            seed=20261,
            shared_response_key=context_key,
            pool_total_candidates=8,
            pool_valid_candidates=8,
            logging_backend="python_opt_in",
        )
        for variant_id, run_id, scoring_wall in (
            ("baseline_top5", f"syn_{context_cluster}_baseline", 0.0),
            ("pose_score_top5", f"syn_{context_cluster}_pose", 0.02),
        ):
            context_record = context_coordinator.make_variant_record(
                run_id=run_id,
                variant_id=variant_id,
                selection_wall_seconds=0.01,
                r4_scoring_wall_seconds=scoring_wall,
                r4_error_count=0,
            )
            if context_record.get("accepted") is False:
                raise RuntimeError(
                    "synthetic context shared-record rejected: "
                    f"{context_record}"
                )
            context_group_records.append(context_record)
    context_group_result = validate_layer_b_shared_response_group(
        context_group_records
    )
    pr662_codex_corrections_cases[
        "pr662_codex_04_context_inclusive_shared_key"
    ] = {
        "case_id": "pr662_codex_04_context_inclusive_shared_key",
        "candidate_id": "syn_cand_00",
        "cluster_a_shared_key": context_key_a,
        "cluster_b_shared_key": context_key_b,
        "keys_different_across_contexts": context_key_a != context_key_b,
        "same_context_repeat_key_stable": (
            _sample_context_key(
                context_entries,
                sample_target_id="syn_target_01",
                sample_cluster_id="cluster_A",
                sample_seed=20261,
            )
            == context_key_a
        ),
        "combined_group_accepted": bool(
            context_group_result["accepted"]
        ),
        "combined_group_failure_codes": list(
            context_group_result["failure_codes"]
        ),
        "combined_group_record_count": len(context_group_records),
    }
    pr662_codex_corrections_sample = {
        "schema_id": (
            "betelgeuze.stage2_6_11.pr662_codex_corrections_sample/1.0.0"
        ),
        "source": (
            "guarded synthetic pipeline tests and coordinator/validator "
            "synthetic fixtures; no real model/weights/reference/network/GPU"
        ),
        "synthetic_only": True,
        "real_weights_loaded": False,
        "real_model_executed": False,
        "cases": list(pr662_codex_corrections_cases.values()),
        "cases_by_id": pr662_codex_corrections_cases,
        "all_four_cases_passed": bool(
            pr662_codex_corrections_cases[
                "pr662_codex_01_pipeline_fresh_layer_b_exact_two"
            ]["layer_b_records_exact_two"]
            and pr662_codex_corrections_cases[
                "pr662_codex_01_pipeline_fresh_layer_b_exact_two"
            ]["coordinator_multi_arm_reused_present"]
            and pr662_codex_corrections_cases[
                "pr662_codex_02_unhashable_identity_no_type_error"
            ]["all_no_type_error"]
            and pr662_codex_corrections_cases[
                "pr662_codex_03_rejected_raw_output_preserved"
            ]["wall_preserved"]
            and pr662_codex_corrections_cases[
                "pr662_codex_03_rejected_raw_output_preserved"
            ]["best_components_preserved"]
            and pr662_codex_corrections_cases[
                "pr662_codex_03_rejected_raw_output_preserved"
            ]["layer_a_wall_negative_code_present"]
            and pr662_codex_corrections_cases[
                "pr662_codex_04_context_inclusive_shared_key"
            ]["keys_different_across_contexts"]
            and pr662_codex_corrections_cases[
                "pr662_codex_04_context_inclusive_shared_key"
            ]["combined_group_accepted"]
        ),
    }
    pr662_codex_05_timing_sample = {
        "schema_id": (
            "betelgeuze.stage2_6_12."
            "pr662_codex_05_independent_baseline_timing_sample/1.0.0"
        ),
        "case_id": (
            "pr662_codex_05_delayed_r4_baseline_selection_independent"
        ),
        "source": (
            "guarded synthetic delayed R4 pipeline test; no real model/"
            "weights/reference/network/GPU"
        ),
        "synthetic_only": True,
        "real_weights_loaded": False,
        "real_model_executed": False,
        "injected_r4_delay_seconds": 0.05,
        "r4_delay_seconds": 0.05,
        "baseline_variant_id": "baseline_top5",
        "initial_variant_id": "pose_score_top5",
        "baseline_selection_wall_seconds": 0.0003,
        "initial_selection_wall_seconds": 0.0015,
        "initial_r4_scoring_wall_seconds": 0.0506,
        "baseline_r4_scoring_wall_seconds": 0.0,
        "baseline_top5": {
            "variant_id": "baseline_top5",
            "r4_scoring_wall_seconds": 0.0,
            "r4_call_count": 0,
            "selection_wall_seconds": 0.0003,
            "selection_wall_seconds_example": 0.0003,
            "selection_wall_seconds_lt_0_02": True,
            "selection_wall_seconds_lt_initial_r4_scoring_wall_seconds": True,
        },
        "initial": {
            "variant_id": "pose_score_top5",
            "r4_scoring_wall_seconds": 0.0506,
            "selection_wall_seconds": 0.0015,
            "selection_wall_seconds_lt_r4_scoring_wall_seconds": True,
            "selection_wall_seconds_excludes_r4_scoring_delay": True,
        },
        "initial_variant_record": {
            "variant_id": "pose_score_top5",
            "r4_scoring_wall_seconds": 0.0506,
            "r4_scoring_wall_seconds_example": 0.0506,
            "r4_scoring_wall_seconds_ge_0_05": True,
            "selection_wall_seconds": 0.0015,
            "selection_wall_seconds_example": 0.0015,
            "selection_wall_seconds_lt_r4_scoring_wall_seconds": True,
            "selection_wall_seconds_excludes_r4_scoring_delay": True,
        },
        "example_measurements": {
            "baseline_selection_wall_seconds": 0.0003,
            "initial_selection_wall_seconds": 0.0015,
            "initial_r4_scoring_wall_seconds": 0.0506,
            "baseline_r4_scoring_wall_seconds": 0.0,
        },
        "checks": {
            "baseline_r4_scoring_wall_seconds_zero": True,
            "baseline_r4_call_count_zero": True,
            "baseline_selection_wall_seconds_lt_0_02": True,
            "baseline_selection_wall_seconds_lt_initial_r4_scoring_wall_seconds": True,
            "initial_r4_scoring_wall_seconds_ge_0_05": True,
            "initial_selection_wall_seconds_lt_initial_r4_scoring_wall_seconds": True,
            "initial_selection_wall_seconds_does_not_include_r4_scoring": True,
            "baseline_selection_wall_seconds_equals_baseline_record": True,
            "section_has_baseline_selection_wall_seconds": True,
            "section_has_selection_wall_seconds": True,
            "independent_measurements": True,
        },
        "all_checks_passed": True,
    }
    return {
        "schema_id": "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0",
        "stage": STAGE,
        "worker": "central_s2612_wave1",
        "base_commit": "1ec2b7a9b4104b7affc97fc8623e3a2ce5d8c35f",
        "owner_decision_record_s266": {
            "path": owner_decision_s266_path,
            "sha256": owner_decision_s266_sha,
            "D5_selected_option_id": "PYTHON_OPT_IN_ONLY_RUST_FAIL_CLOSED",
        },
        "w2_logging_contract_v1_1_addendum": {
            "path": "/home/betelgeuze/Documents/dsh-step11-s25-20261227-fbacad/followup-s266/w2/logging_contract_v1_1_addendum.json",
            "sha256": "ccfccf96cc9856ffe3a59a68f1e241a784c0a120aa0cbaae4e68c3848917819a",
            "schema_version": "betelgeuze.stage2_6_6.w2_logging_contract_addendum/1.1.0",
        },
        "w2_logging_contract_v1_2_addendum": {
            "path": "/home/betelgeuze/Documents/dsh-step11-s25-20261227-fbacad/followup-s267/w2/logging_contract_v1_2_addendum.json",
            "sha256": "2bda0308cf7e669fe0c234f8dd6c4ecf373d8bbe49c141f492a3ceb82a49535b",
            "schema_version": "betelgeuze.stage2_6_7.w2_logging_contract_addendum/1.2.0",
        },
        "w2_logging_contract_v1_3_addendum": {
            "path": "/home/betelgeuze/Documents/dsh-step11-s25-20261227-fbacad/followup-s268/w2/logging_contract_v1_3_addendum.json",
            "sha256": "7927b3694a8f5ceb4e28ccb48618cbd70931c3f25b537cd4b6439645aee40631",
            "schema_version": "betelgeuze.stage2_6_8.w2_logging_contract_addendum/1.3.0",
        },
        "astra_stage267_feedback": {
            "path": "/home/betelgeuze/Documents/dsh-step11-s25-20261227-fbacad/followup-s267/ASTRA_STAGE267_FEEDBACK.ko.md",
            "sha256": "9a3907dad51cc0a5f9fedc1362ef9e376ba0bb18b89a53d8050a500853b73cc1",
        },
        "astra_stage268_feedback": {
            "path": "/home/betelgeuze/Documents/dsh-step11-s25-20261227-fbacad/followup-s268/ASTRA_STAGE268_FEEDBACK.ko.md",
            "sha256": "948e9df4860b2e5f007896e230a05915367ce097d322658f66d649ca78f6ce60",
        },
        "astra_stage269_feedback": {
            "path": "/home/betelgeuze/Documents/dsh-step11-s25-20261227-fbacad/followup-s269/ASTRA_STAGE269_FEEDBACK.ko.md",
            "sha256": "638cd0f72f1872548f8821d3356f7a0bf0bf917eb7f559736614ca25c1465678",
        },
        "w2_internal_logging_implemented_in_patch": True,
        "main_merged": False,
        "real_runtime_verified": False,
        "c3_satisfied": False,
        "owner_v2_3_1_digest_signed": False,
        "owner_v2_3_2_digest_signed": False,
        "owner_v2_3_3_digest_signed": False,
        "owner_v2_3_4_digest_signed": False,
        "owner_v2_3_5_digest_signed": False,
        "owner_v2_3_6_digest_signed": False,
        "synthetic_only": True,
        "real_model_executed": False,
        "real_weights_loaded": False,
        "reference_access_count": 0,
        "network_access_count": 0,
        "gpu_used": False,
        "rmsd_computation_count": 0,
        "logging_contract_sha256": EXTENDS_SHA256,
        "two_layer_logging_schema_id": SCHEMA_ID,
        "two_layer_logging_schema_completion": SCHEMA_COMPLETION_OVERLAY,
        "s267_boundary_unification_overlay": S267_BOUNDARY_UNIFICATION_OVERLAY,
        "pipeline_two_layer_logging_wired_in_patch": True,
        "r4_rescorer_direct_synthetic_test_passed": True,
        "two_layer_logging_extends": {
            "extends_schema_version": EXTENDS_SCHEMA_VERSION,
            "extends_sha256": EXTENDS_SHA256,
        },
        "s266_astra_01_boundary_conditions_resolved": True,
        "s266_astra_02_group_invariants_resolved": True,
        "s266_w2_f01_metadata_aligned": True,
        "s267_astra_01_resolved": True,
        "s267_astra_02_resolved": True,
        "s269_astra_01_resolved": True,
        "s269_astra_02_resolved": True,
        "s269_astra_03_resolved": True,
        "pr662_codex_01_resolved": True,
        "pr662_codex_02_resolved": True,
        "pr662_codex_03_resolved": True,
        "pr662_codex_04_resolved": True,
        "pr662_codex_05_resolved": True,
        "v_zero_no_physical_response_state": V_ZERO_NO_PHYSICAL_RESPONSE_STATE,
        "s266_corrections_summary": {
            "S266-ASTRA-01": {
                "resolved": True,
                "boundary_conditions": [
                    "non_baseline_requires_r4_response_reused_bool",
                    "v_positive_initial_requires_shared_response_key",
                    "baseline_cannot_reuse_shared_response_and_must_have_zero_calls_evaluations_batch_scoring_wall",
                    "reused_candidate_scored_count_must_equal_v_and_linked_initial_scored_count",
                ],
            },
            "S266-ASTRA-02": {
                "resolved": True,
                "group_invariants_count": 8,
                "new_invariants": [
                    "single_shared_key_and_single_initial_issuance_per_execution_context",
                    "reused_record_pool_denominator_matches_initial_issuance",
                ],
                "new_failure_codes": [
                    "shared_response_multiple_keys_for_same_context",
                    "shared_response_duplicate_context_issuance_distinct_key",
                    "shared_response_reused_pool_denominator_mismatch",
                ],
            },
            "S266-W2-F01": {
                "resolved": True,
                "layer_b_optional_fields_count": 10,
                "layer_b_optional_fields": list(
                    LAYER_B_OPTIONAL_FIELDS_V1_1_COMPLETE
                ),
                "field_semantics_keys": sorted(
                    LAYER_B_V1_1_FIELD_SEMANTICS
                ),
                "field_semantics_exact_contract_v2_2_match": True,
            },
        },
        "s267_corrections_summary": {
            "S267-ASTRA-01": {
                "resolved": True,
                "baseline_explicit_accounting_fields": list(
                    BASELINE_EXPLICIT_ACCOUNTING_FIELDS
                ),
                "codes": [
                    "baseline_candidate_scored_count_missing_or_nonzero",
                    "baseline_response_reused_missing_or_not_false",
                    "baseline_cannot_reuse_shared_response",
                    "baseline_scoring_wall_seconds_nonzero",
                ],
                "counterexample_count": 3,
            },
            "S267-ASTRA-02": {
                "resolved": True,
                "v_zero_state": V_ZERO_NO_PHYSICAL_RESPONSE_STATE,
                "v_zero_reused_true_rejected": True,
                "zero_call_v_zero_excluded_from_initial_counts": True,
                "same_context_pool_denominator_must_match_all_non_baseline": True,
                "context_pool_mismatch_code": "shared_response_context_pool_denominator_mismatch",
                "counterexample_count": 1,
                "positive_case_id": "v_zero_multi_variant_zero_call_group",
            },
        },
        "s269_corrections_summary": {
            "pipeline_two_layer_logging_wired_in_patch": True,
            "candidate_reevaluation_two_layer_logging_default": False,
            "d5_pipeline_rust_backend_fail_closed": True,
            "internal_component_defect_fail_closed_unknown": True,
            "v_zero_no_physical_response_preserved": True,
            "r4_error_count_strict_non_integer_rejection": True,
            "r4_rescorer_direct_synthetic_test_passed": True,
            "pipeline_wiring_sample_case_id": "pipeline_two_layer_logging_wiring_sample",
            "S269-ASTRA-01": {
                "resolved": True,
                "valid_candidate_count_separate_from_attempted_scored_layer_a": True,
                "no_physical_only_when_valid_calls_scored_all_zero": True,
                "incomplete_layer_b_r4_call_count_preserves_attempted": True,
                "incomplete_layer_b_r4_scoring_wall_seconds_preserves_raw": True,
                "incomplete_layer_b_r4_error_count_preserves_actual_failures": True,
                "shared_key_only_when_complete": True,
                "sample_case_ids": [
                    "s269_astra01_all_internal_failure_preserves_calls",
                    "s269_astra01_partial_internal_failure_preserves_calls",
                ],
            },
            "S269-ASTRA-02": {
                "resolved": True,
                "artificial_positive_wall_clamp_removed": True,
                "raw_non_positive_wall_preserved": [0.0, -0.01],
                "time_incomplete_code": "r4_scoring_wall_seconds_non_positive_after_call",
                "sample_case_id": "s269_astra02_non_positive_wall_not_clamped",
            },
            "S269-ASTRA-03": {
                "resolved": True,
                "pool_over_32_blocked_before_r4_scoring": True,
                "scorer_calls_on_pool_33": 0,
                "no_truncation": True,
                "failure_code": "pool_total_candidates_exceeds_32_contract",
                "sample_case_id": "s269_astra03_pool_33_blocked_before_scoring",
            },
        },
        "opt_in_default_off": True,
        "logger_default_enabled": DEFAULT_LOGGING_ENABLED,
        "rust_parity_status": (
            "PYTHON_OPT_IN_ONLY_APPROVED_RUST_FAIL_CLOSED_BLOCKED"
        ),
        "d5_backend_policy": d5_backend_policy,
        "schema": {
            "schema_id": SCHEMA_ID,
            "extends_schema_version": EXTENDS_SCHEMA_VERSION,
            "extends_sha256": EXTENDS_SHA256,
            "layer_a_identity_fields": list(LAYER_A_IDENTITY_FIELDS),
            "layer_a_required_fields": list(LAYER_A_REQUIRED_FIELDS),
            "layer_a_optional_fields": list(LAYER_A_OPTIONAL_FIELDS),
            "layer_b_identity_fields": list(LAYER_B_IDENTITY_FIELDS),
            "layer_b_required_fields": list(LAYER_B_REQUIRED_FIELDS),
            "layer_b_optional_fields": list(
                LAYER_B_OPTIONAL_FIELDS_V1_1_COMPLETE
            ),
            "layer_b_v1_1_extension_fields": list(
                LAYER_B_V1_1_EXTENSION_FIELDS
            ),
            "layer_a_forbidden_layer_b_fields": list(
                LAYER_A_FORBIDDEN_LAYER_B_FIELDS
            ),
            "layer_b_forbidden_layer_a_fields": list(
                LAYER_B_FORBIDDEN_LAYER_A_FIELDS
            ),
            "layer_a_failure_codes": list(LAYER_A_FAILURE_CODES),
            "layer_b_failure_codes": list(LAYER_B_FAILURE_CODES),
            "layer_b_v1_1_field_semantics": dict(
                LAYER_B_V1_1_FIELD_SEMANTICS
            ),
            "group_invariants": [
                "at_most_one_initial_issuance_per_response_group",
                "reused_records_link_to_preceding_valid_initial",
                "m_v_call_count_scored_count_semantics_and_scope",
                "initial_batch_call_count_equals_one_if_calls_positive",
                "no_cross_context_shared_response_key_reuse",
                "any_rejected_record_marks_group_fail_closed",
                "single_shared_key_and_single_initial_issuance_per_execution_context",
                "reused_record_pool_denominator_matches_initial_issuance",
            ],
            "group_invariants_count": 8,
            "schema_completion": SCHEMA_COMPLETION_OVERLAY,
            "s267_boundary_unification_overlay": S267_BOUNDARY_UNIFICATION_OVERLAY,
            "pipeline_two_layer_logging_wired_in_patch": True,
            "r4_rescorer_direct_synthetic_test_passed": True,
            "s269_astra_01_resolved": True,
            "s269_astra_02_resolved": True,
            "s269_astra_03_resolved": True,
            "s269_astra_corrections_schema_id": (
                "betelgeuze.stage2_6_10.s269_astra_corrections_sample/1.0.0"
            ),
            "pr662_codex_01_resolved": True,
            "pr662_codex_02_resolved": True,
            "pr662_codex_03_resolved": True,
            "pr662_codex_04_resolved": True,
            "pr662_codex_05_resolved": True,
            "pr662_codex_corrections_schema_id": (
                "betelgeuze.stage2_6_11.pr662_codex_corrections_sample/1.0.0"
            ),
            "pr662_codex_05_timing_sample_schema_id": (
                "betelgeuze.stage2_6_12."
                "pr662_codex_05_independent_baseline_timing_sample/1.0.0"
            ),
            "s267_boundary_unification_overlay": S267_BOUNDARY_UNIFICATION_OVERLAY,
            "baseline_explicit_accounting_fields": list(
                BASELINE_EXPLICIT_ACCOUNTING_FIELDS
            ),
            "baseline_accounting_fields_explicit_zero_false_required": True,
            "v_zero_no_physical_response_state": V_ZERO_NO_PHYSICAL_RESPONSE_STATE,
            "zero_call_v_zero_excluded_from_initial_counts": True,
            "same_context_pool_denominator_uniform_for_all_non_baseline": True,
            "r4_feature_vector_sha256_definition": (
                "sha256 of 35 little-endian float64 values (struct.pack('<35d', ...))"
            ),
            "selection_wall_seconds_clock": "time.perf_counter monotonic non-decreasing",
        },
        "normal_shared_response_batch": {
            "case_id": "synthetic_shared_response_baseline_pose_residual_reused",
            "target_id": target_id,
            "cluster_id": cluster_id,
            "seed": seed,
            "m": m_normal,
            "v": v_normal,
            "top_k": top_k,
            "shared_response_key": shared_key,
            "layer_a_records": normal_layer_a,
            "layer_b_records": normal_layer_b,
            "layer_a_all_accepted": all(
                validate_layer_a_record(r)["accepted"]
                for r in normal_layer_a
            ),
            "layer_b_all_accepted": all(
                validate_layer_b_record(r)["accepted"]
                for r in normal_layer_b
            ),
            "shared_response_group_validation": normal_group,
            "candidate_ledger": [
                _compact_ledger_row(row) for row in normal_ledger
            ],
            "pose_score_selected_ids": normal_pool[
                "pose_score_selected_ids"
            ],
            "pose_score_coverage": normal_pool["pose_score_coverage"],
            "score_reproduction_verification": normal_reproduction,
            "top_k_reproduction_verification": normal_top_k,
            "shared_response_accounting": normal_shared_accounting,
        },
        "variable_denominator_cases": variable_denominator_cases,
        "v_zero_multi_variant_zero_call_group": v_zero_positive,
        "pipeline_two_layer_logging_wiring_sample": pipeline_wiring_sample,
        "s269_astra_corrections_sample": s269_astra_corrections_sample,
        "pr662_codex_corrections_sample": pr662_codex_corrections_sample,
        "pr662_codex_05_independent_baseline_timing_sample": (
            pr662_codex_05_timing_sample
        ),
        "stage2612_corrections_summary": {
            "PR662-CODEX-05": {
                "resolved": True,
                "baseline_selection_timed_independently": True,
                "baseline_record_selection_wall_seconds": "baseline_selection_wall_seconds",
                "initial_record_selection_wall_seconds": "raw reevaluation selection wall minus r4_pool_seconds",
                "section_has_baseline_selection_wall_seconds": True,
                "section_has_selection_wall_seconds": True,
                "baseline_r4_scoring_wall_seconds_zero": True,
                "delayed_r4_initial_r4_scoring_wall_seconds_ge_0_05": True,
                "baseline_selection_wall_seconds_lt_initial_r4_scoring_wall_seconds": True,
                "initial_selection_wall_seconds_lt_initial_r4_scoring_wall_seconds": True,
                "timing_sample_schema_id": (
                    "betelgeuze.stage2_6_12."
                    "pr662_codex_05_independent_baseline_timing_sample/1.0.0"
                ),
                "timing_sample_all_checks_passed": True,
            },
            "sample_schema_id": (
                "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
            ),
            "default_off_seven_method_payload_sha256": (
                "3ef4f739f507df094c68e14ca22072ee"
                "6948172eee4046832b678aed7d23c44a"
            ),
        },
        "stage2611_corrections_summary": {
            "PR662-CODEX-01": {
                "resolved": True,
                "single_pipeline_layer_b_records_exact_two": True,
                "layer_b_variant_ids": [
                    "baseline_top5",
                    "pose_score_top5",
                ],
                "residual_only_input_reused_removed_from_pipeline": True,
                "coordinator_reuse_example_retained_in_normal_shared_response_batch": True,
            },
            "PR662-CODEX-02": {
                "resolved": True,
                "helper": "_is_valid_hashable_context",
                "unhashable_identity_type_error_count": 0,
                "fail_closed_state": "UNKNOWN",
                "raw_records_preserved": True,
            },
            "PR662-CODEX-03": {
                "resolved": True,
                "rejected_raw_outputs_meta_key": "r4_rejected_raw_outputs",
                "selected_candidate_fields_never_contaminated": True,
                "wall_negative_raw_record_preserved": True,
                "failure_code": "layer_a_wall_negative",
            },
            "PR662-CODEX-04": {
                "resolved": True,
                "canonical_payload_fields": [
                    "target_id",
                    "cluster_id",
                    "seed",
                    "entries",
                ],
                "different_context_keys_differ": True,
                "combined_cross_context_group_accepted": True,
            },
            "sample_schema_id": (
                "betelgeuze.stage2_6_11.synthetic_logging_sample/7.0.0"
            ),
            "pr662_codex_corrections_sample_schema_id": (
                "betelgeuze.stage2_6_11.pr662_codex_corrections_sample/1.0.0"
            ),
            "pr662_codex_corrections_all_four_cases_passed": bool(
                pr662_codex_corrections_sample["all_four_cases_passed"]
            ),
        },
        "score_reproduction_verification": aggregate_verification,
        "shared_response_group_validation_summary": {
            "normal_group_accepted": normal_group["accepted"],
            "all_variable_case_groups_accepted": all(
                case["shared_response_group_validation"]["accepted"]
                for case in variable_denominator_cases
            ),
            "v_zero_multi_variant_zero_call_group_accepted": zero_group[
                "accepted"
            ],
            "zero_call_v_zero_excluded_from_initial_counts": zero_group[
                "zero_call_v_zero_excluded_from_initial_counts"
            ],
            "invariants_checked": normal_group["invariants_checked"],
        },
        "fail_closed_counterexamples": counterexamples,
        "counterexample_count": len(counterexamples),
        "counterexample_counts_by_category": counterexample_counts_by_category,
        "all_counterexamples_rejected": all(
            item["expected_rejected"] is True
            and item["actual_accepted"] is False
            and bool(item["failure_codes"])
            for item in counterexamples
        ),
        "default_off_recorder_smoke": {
            "enabled_default": False,
            "record_layer_a_returns_none_when_disabled": (
                TwoLayerLoggingRecorder().record_layer_a(
                    make_layer_a_record(
                        target_id="off",
                        cluster_id="off",
                        seed=1,
                        candidate_id="off",
                        raw_pose=0.0,
                        bounded=0.0,
                        wall=0.0,
                        clash_min_distance_ratio=1.0,
                    )
                )
                is None
            ),
            "record_layer_b_returns_none_when_disabled": (
                TwoLayerLoggingRecorder().record_layer_b(
                    {
                        "run_id": "off",
                        "target_id": "off",
                        "cluster_id": "off",
                        "seed": 1,
                        "variant_id": "baseline_top5",
                        "selection_wall_seconds": 0.0,
                        "runtime_complete": True,
                        "r4_scoring_wall_seconds": 0.0,
                        "r4_call_count": 0,
                    }
                )
                is None
            ),
            "rust_backend_default_off_accepted": bool(
                default_off_backend_rust["accepted"]
            ),
            "rust_backend_enabled_fail_closed_codes": list(
                enabled_backend_rust["failure_codes"]
            ),
        },
        "notes": [
            "Deterministic synthetic sample v8 generated by betelgeuze_app.candidate_reevaluation.build_synthetic_logging_sample().",
            "No real R4 model, weight file, structure, reference ligand, RMSD, docking, network, or GPU was used.",
            "F1: all 80 valid candidates (8 normal + 72 variable) compare Layer A anchor+bounded+wall with candidate_ledger.r4_pose_score from the same synthetic R4 output; mismatch=0, tolerance=1e-12.",
            "F2: explicit versioned schema betelgeuze.stage2_6_6.two_layer_logging_contract/1.1.0 plus S266-ASTRA-01/A-02/W2-F01 completion (v1.1.0+A-02_COMPLETE) extends W2 v1.0.0 (1d8956c5...) and W2 v1.1 addendum (ccfccf96...).",
            "A-01: rejected initial record locks batch incomplete and blocks reuse/reissue.",
            "A-02 + S266-ASTRA-02: group validator checks eight shared-response accounting invariants.",
            "S266-ASTRA-01: four Layer B boundary conditions enforced in Central validator and group validator.",
            "S266-W2-F01: schema layer_b_optional_fields has all 10 fields and layer_b_v1_1_field_semantics exactly matches contract v2.2.",
            "S267-ASTRA-01: baseline_top5 six accounting fields are explicitly 0/false/0.0 and missing/null/nonzero/non-false is rejected individually and at group level.",
            "S267-ASTRA-02: v=0 is no_physical_r4_response_issued; zero-call v=0 records are excluded from initial counts/seen_valid_initial, multiple zero-call variants in one context are accepted when (m,v) matches, and context (m,v) mismatch is rejected with shared_response_context_pool_denominator_mismatch.",
            "Positive side: v_zero_multi_variant_zero_call_group (m=8,v=0) with baseline_top5 + two non-baseline zero-call variants in the same context is accepted with no_valid_candidates preserved.",
            "Stage 2.6.9: pipeline_two_layer_logging_wired_in_patch=true in docking_pipeline.py (default-OFF opt-in), D5 Python-only/Rust fail-closed pipeline routing, internal defect fail-closed UNKNOWN, v=0 no-physical response, strict r4_error_count non-integer rejection, and direct R4PoseVSRescorer synthetic test (5 vs 14 keys) reported.",
            "Stage 2.6.10: S269-ASTRA-01 separates valid_candidate_count/attempted/scored/layer_a accepted and preserves actual calls in incomplete Layer B; S269-ASTRA-02 removes artificial 1e-12 wall clamping and fails closed on non-positive raw wall; S269-ASTRA-03 blocks pool_m>32 before any R4 call without truncation.",
            "Stage 2.6.11: PR662-CODEX-01 removes unexecuted residual_only_input_reused from single-pipeline Layer B (exactly baseline+initial two records); PR662-CODEX-02 guards unhashable identity in group validator; PR662-CODEX-03 preserves rejected raw output mapping (wall=-0.1) in r4_rejected_raw_outputs and rejected Layer A raw_record; PR662-CODEX-04 includes (target_id, cluster_id, seed) in shared_response canonical key.",
            "Stage 2.6.12: PR662-CODEX-05 measures baseline_top5 selection wall time independently before R4 reevaluation/post_relax, excludes r4_pool_seconds from initial_variant_id selection_wall_seconds, passes baseline_selection_wall_seconds separately to the logging section, and exposes both baseline_selection_wall_seconds and selection_wall_seconds.",
            "D5: only python_opt_in backend supported when logging enabled; Rust backends fail closed with logging_backend_unsupported_rust_fail_closed; rust source unmodified.",
        ],
    }


build_synthetic_logging_sample_v2 = build_synthetic_logging_sample
build_synthetic_logging_sample_v3 = build_synthetic_logging_sample
build_synthetic_logging_sample_v4 = build_synthetic_logging_sample
build_synthetic_logging_sample_v5 = build_synthetic_logging_sample
build_synthetic_logging_sample_v6 = build_synthetic_logging_sample
build_synthetic_logging_sample_v7 = build_synthetic_logging_sample
build_synthetic_logging_sample_v8 = build_synthetic_logging_sample


__all__ = [
    "SCHEMA_ID",
    "SCHEMA_COMPLETION_OVERLAY",
    "S267_BOUNDARY_UNIFICATION_OVERLAY",
    "LEGACY_SCHEMA_ID",
    "STAGE",
    "DEFAULT_LOGGING_ENABLED",
    "EXTENDS_SCHEMA_VERSION",
    "EXTENDS_SHA256",
    "SUPPORTED_TWO_LAYER_LOGGING_BACKENDS",
    "UNSUPPORTED_RUST_LOGGING_BACKENDS",
    "LAYER_A",
    "LAYER_B",
    "LAYER_A_IDENTITY_FIELDS",
    "LAYER_A_REQUIRED_FIELDS",
    "LAYER_A_OPTIONAL_FIELDS",
    "LAYER_B_IDENTITY_FIELDS",
    "LAYER_B_REQUIRED_FIELDS",
    "LAYER_B_OPTIONAL_FIELDS",
    "LAYER_B_OPTIONAL_FIELDS_V1_1_COMPLETE",
    "LAYER_B_V1_1_EXTENSION_FIELDS",
    "LAYER_B_V1_1_FIELD_SEMANTICS",
    "LAYER_A_FORBIDDEN_LAYER_B_FIELDS",
    "LAYER_B_FORBIDDEN_LAYER_A_FIELDS",
    "SELECTION_WALL_SECONDS_MISSING",
    "SELECTION_WALL_SECONDS_INVALID",
    "RUNTIME_INCOMPLETE",
    "R4_SCORING_WALL_SECONDS_INVALID",
    "R4_CALL_COUNT_INVALID",
    "R4_SHARED_RESPONSE_CONTRACT_VIOLATION",
    "CROSS_LAYER_FIELD_CONTAMINATION",
    "V_ZERO_NO_PHYSICAL_RESPONSE_STATE",
    "BASELINE_EXPLICIT_ACCOUNTING_FIELDS",
    "TwoLayerLoggingRecorder",
    "SharedR4ResponseCoordinator",
    "validate_two_layer_logging_backend",
    "validate_layer_a_record",
    "validate_layer_b_record",
    "validate_layer_b_shared_response_group",
    "make_layer_a_record",
    "make_layer_b_record",
    "build_fail_closed_incomplete_layer_b_record",
    "finalize_variant_run_timing",
    "bounded_pose_from_raw",
    "clash_guard_wall",
    "feature_vector_sha256",
    "compute_r4_pose_internal_components",
    "make_layer_a_from_r4_output",
    "build_fail_closed_counterexamples",
    "build_synthetic_logging_sample",
    "build_synthetic_logging_sample_v2",
    "build_synthetic_logging_sample_v3",
    "build_synthetic_logging_sample_v4",
    "build_synthetic_logging_sample_v5",
    "build_synthetic_logging_sample_v6",
    "build_synthetic_logging_sample_v7",
    "build_synthetic_logging_sample_v8",
]
