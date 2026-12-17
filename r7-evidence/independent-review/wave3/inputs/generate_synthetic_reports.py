#!/usr/bin/env python3
"""Regenerate the synthetic Wave 3 scoring-runner reports in this directory.

All inputs are synthetic test fixtures: no CASF data, no real scorer instance,
and no real scoring call.  Run from the repository root:

    python3 r7-evidence/independent-review/wave3/inputs/generate_synthetic_reports.py
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.unit.r7_sf_wave3_fixtures import (
    NOW,
    RecordingCancellingScorer,
    batch_for,
    make_approval,
    make_binding,
    make_mock_scorer,
    make_runner,
    synthetic_facts,
    wave3_context,
)
from tools.r7.audit_r7_wave3_runner import _canonical_digest

OUT = Path(__file__).resolve().parent


def build(scope: str = "SF-0", max_calls: int = 4, cancel=None) -> dict:
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope=scope, max_calls=max_calls)
    if scope == "SF-0":
        runner = make_runner(context, binding)
        if cancel is None:
            scorer = make_mock_scorer(context, binding)
            return runner.run_sf0(approval, batch, scorer=scorer, now=NOW).to_dict()
        scorer = RecordingCancellingScorer(context, binding, cancel_indices=cancel)
        return runner.run_sf0(approval, batch, scorer=scorer, now=NOW).to_dict()
    runner = make_runner(context, binding, facts=synthetic_facts(context))
    return runner.prepare_sf1(approval, batch, now=NOW).to_dict()


def main() -> None:
    reports = {
        "runner-sf0-pass.json": build(),
        "runner-sf0-cap.json": build(max_calls=2),
        "runner-sf0-cancel.json": build(cancel=(1,)),
        "runner-sf1-plan.json": build(scope="SF-1"),
    }
    tampered = copy.deepcopy(reports["runner-sf0-cancel.json"])
    failed = [row for row in tampered["rows"] if row["row_status"] == "FAILED"][0]
    failed["score"] = 1.75
    failed["score_binary64_hex"] = "3ffc000000000000"
    unsigned = {key: value for key, value in tampered.items() if key != "result_sha256"}
    tampered["result_sha256"] = _canonical_digest(unsigned)
    reports["runner-sf0-tampered.json"] = tampered
    for name, payload in reports.items():
        (OUT / name).write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
