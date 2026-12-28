"""Compatibility wrapper: run the guarded P0-1 suite only in a child process."""

from __future__ import annotations

import sys
from pathlib import Path

_UNIT_DIR = Path(__file__).resolve().parent
if str(_UNIT_DIR) not in sys.path:
    sys.path.insert(0, str(_UNIT_DIR))
from step11_s2512_guard_client import run_guarded_suite  # noqa: E402


def test_guarded_candidate_reevaluation_suite_runs_in_child() -> None:
    run_guarded_suite(
        str(_UNIT_DIR / "step11_s2512_candidate_reevaluation_guarded.py")
    )
