"""Default-OFF candidate-pool re-evaluation for the CPU docking pipeline.

This module is deliberately independent of the docking pipeline's search and
R4 runtime. It consumes an already-ordered evaluated candidate list and
returns a JSON-safe comparison ledger. The production caller is responsible
for computing R4 scores for the requested pool (and recording errors); this
module never fabricates a score for a missing or invalid candidate.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping, Sequence
from typing import Any

CANDIDATE_REEVALUATION_SCHEMA_ID = "betelgeuze.candidate_reevaluation/1.2.0"
COMBINATION_POLICY = "equal_weight_rank_average_v2"
TIE_POLICY = (
    "combined_rank_average_then_baseline_rank_then_r4_rank_"
    "then_candidate_id_v2"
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


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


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


def _candidate_row(record: Mapping[str, Any], order: int) -> dict[str, Any]:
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
    raw_r4_error = record.get("r4_error")
    if raw_r4_error is None:
        r4_error = None
    elif isinstance(raw_r4_error, str):
        r4_error = raw_r4_error.strip() or None
    else:
        # Fail closed for non-string error markers instead of silently
        # treating a truthy value as an absent error.
        r4_error = str(raw_r4_error)
    if r4_score is None and r4_error is None:
        r4_error = (
            "r4_score_missing_or_non_numeric"
            if raw_r4_score is _MISSING
            else "r4_score_non_finite"
        )

    pose_score = _finite(r4.get("pose_score"))
    predicted_pkd = _finite(r4.get("predicted_pKd"))
    confidence = r4.get("confidence_tier")
    warning = r4.get("applicability_warning")
    return {
        "candidate_id": candidate_id,
        "baseline_rank": order + 1,
        "valid": _valid_flag(record),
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

    ledger = []
    for row in rows:
        candidate_id = row["candidate_id"]
        ledger.append(
            {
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
        )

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

    return {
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


def reevaluate_candidate_pools(
    candidates: Sequence[Mapping[str, Any]],
    *,
    pools: Sequence[Any],
    top_k: int,
    timing: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a deterministic comparison ledger for one or more pool sizes.

    ``candidates`` must already be in the pipeline's existing evaluated
    order. The function does not modify the input mappings or scores.
    """

    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
        raise ValueError("top_k must be a positive integer")
    if not isinstance(candidates, Sequence) or isinstance(candidates, (str, bytes)):
        raise ValueError("candidates must be a sequence of mappings")
    rows = [
        _candidate_row(record, order)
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
            "r4_pose_score": "lower_is_better",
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
    return result


def compact_candidate_reevaluation_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return a JSON-safe summary without the per-pool candidate ledgers."""

    compact = copy.deepcopy(dict(payload))
    for pool in compact.get("pools", []):
        if isinstance(pool, dict):
            pool.pop("ledger", None)
    return compact
