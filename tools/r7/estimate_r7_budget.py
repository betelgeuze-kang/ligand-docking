#!/usr/bin/env python3
"""Deterministic R7 Wave 3 execution budget and SF stage ladder (static).

Reads only integer counts; never loads molecules and never calls a scorer.
"""
from __future__ import annotations

import argparse
import json

CONTRACT = "r7-budget-estimate/1.0.0"

SF_LADDER = (
    {"stage": "SF-0", "scope": "synthetic/mock", "max_calls": 0},
    {"stage": "SF-1", "scope": "1 eligible target, 4 candidates", "max_calls": 4},
    {"stage": "SF-2", "scope": "same target original/successor comparison", "max_calls": 8},
    {"stage": "SF-3", "scope": "multi-target full comparison after population freeze", "max_calls": None},
)

STOP_CONDITIONS = (
    "hash_or_contract_mismatch",
    "denominator_mismatch",
    "approval_scope_exceeded",
    "unexpected_scorer_call",
    "timeout_900s",
    "single_use_ledger_violation",
    "eligible_zero_or_negative",
    "record_save_failure",
)


def _nonneg(name: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def population_budget(
    *,
    original_candidates: int,
    successor_candidates: int,
    target_count: int,
    calls_per_candidate: int = 1,
    wall_seconds_per_call: float = 0.0,
) -> dict[str, object]:
    original = _nonneg("original_candidates", original_candidates)
    successor = _nonneg("successor_candidates", successor_candidates)
    targets = _nonneg("target_count", target_count)
    calls = _nonneg("calls_per_candidate", calls_per_candidate)
    if wall_seconds_per_call < 0:
        raise ValueError("wall_seconds_per_call must be non-negative")
    total_candidates = original + successor
    total_calls = total_candidates * calls
    ceiling = None if targets == 0 else -(-total_calls // targets)
    return {
        "contract": CONTRACT,
        "original_candidates": original,
        "successor_candidates": successor,
        "total_candidates": total_candidates,
        "target_count": targets,
        "calls_per_candidate": calls,
        "max_scorer_calls": total_calls,
        "per_target_ceiling": ceiling,
        "wall_seconds_estimate": total_calls * wall_seconds_per_call,
        "approved_for_execution": False,
    }


def sf_plan(
    *,
    eligible_original_by_target: object = None,
    eligible_successor_by_target: object = None,
    approved_stages: tuple[str, ...] = (),
) -> dict[str, object]:
    """Return the SF stage ladder with approval flags and static max calls."""
    allowed = {"SF-0", "SF-1", "SF-2", "SF-3"}
    for stage in approved_stages:
        if stage not in allowed:
            raise ValueError(f"unknown SF stage: {stage}")
    stages = []
    for row in SF_LADDER:
        stage = row["stage"]
        max_calls = row["max_calls"]
        if stage == "SF-3" and max_calls is None and isinstance(eligible_original_by_target, dict) and isinstance(eligible_successor_by_target, dict):
            total = 0
            for target, count in eligible_original_by_target.items():
                total += _nonneg(f"eligible_original[{target}]", count)
            for target, count in eligible_successor_by_target.items():
                total += _nonneg(f"eligible_successor[{target}]", count)
            if total > 0:
                max_calls = total
        stages.append(
            {
                "stage": stage,
                "scope": row["scope"],
                "max_calls": max_calls,
                "approved_in_this_scope": stage in approved_stages,
                "requires_separate_approval": True,
            }
        )
    return {
        "contract": CONTRACT,
        "stages": stages,
        "stop_conditions": list(STOP_CONDITIONS),
        "approved_for_execution": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=int, default=0)
    parser.add_argument("--successor", type=int, default=0)
    parser.add_argument("--targets", type=int, default=0)
    parser.add_argument("--calls-per-candidate", type=int, default=1)
    parser.add_argument("--wall-seconds-per-call", type=float, default=0.0)
    parser.add_argument("--sf-plan", action="store_true")
    args = parser.parse_args()
    if args.sf_plan:
        out = sf_plan()
    else:
        out = population_budget(
            original_candidates=args.original,
            successor_candidates=args.successor,
            target_count=args.targets,
            calls_per_candidate=args.calls_per_candidate,
            wall_seconds_per_call=args.wall_seconds_per_call,
        )
    print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
