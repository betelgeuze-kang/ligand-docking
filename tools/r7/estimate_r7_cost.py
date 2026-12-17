#!/usr/bin/env python3
"""Deterministic R7 evaluation cost estimator (pre/post population freeze).

Static accounting only: reads counts, never loads molecules, never calls a scorer.
"""
from __future__ import annotations

import argparse
import json

CONTRACT = "r7-cost-estimate/1.0.0"


def estimate(
    *,
    original_candidates: int,
    successor_candidates: int,
    target_count: int = 0,
    calls_per_candidate: int = 1,
    wall_seconds_per_call: float = 0.0,
) -> dict[str, object]:
    for name, value in (
        ("original_candidates", original_candidates),
        ("successor_candidates", successor_candidates),
        ("target_count", target_count),
        ("calls_per_candidate", calls_per_candidate),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if wall_seconds_per_call < 0:
        raise ValueError("wall_seconds_per_call must be non-negative")
    total_candidates = original_candidates + successor_candidates
    total_calls = total_candidates * calls_per_candidate
    per_target = None
    if target_count > 0:
        per_target = {
            "candidates_per_target_ceiling": path_ceiling(total_candidates, target_count),
            "calls_per_target_ceiling": path_ceiling(total_calls, target_count),
        }
    return {
        "contract": CONTRACT,
        "inputs": {
            "original_candidates": original_candidates,
            "successor_candidates": successor_candidates,
            "target_count": target_count,
            "calls_per_candidate": calls_per_candidate,
            "wall_seconds_per_call": wall_seconds_per_call,
        },
        "total_candidates": total_candidates,
        "scorer_calls": total_calls,
        "wall_seconds_estimate": total_calls * wall_seconds_per_call,
        "per_target_ceiling": per_target,
        "approved_for_execution": False,
        "note": "deterministic accounting estimate; not an execution approval",
    }


def path_ceiling(total: int, divisors: int) -> int:
    if divisors <= 0:
        raise ValueError("divisors must be positive")
    return -(-total // divisors)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=int, required=True)
    parser.add_argument("--successor", type=int, required=True)
    parser.add_argument("--targets", type=int, default=0)
    parser.add_argument("--calls-per-candidate", type=int, default=1)
    parser.add_argument("--wall-seconds-per-call", type=float, default=0.0)
    args = parser.parse_args()
    result = estimate(
        original_candidates=args.original,
        successor_candidates=args.successor,
        target_count=args.targets,
        calls_per_candidate=args.calls_per_candidate,
        wall_seconds_per_call=args.wall_seconds_per_call,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
