import importlib.util
import json
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "estimate_r7_budget", Path(__file__).resolve().parents[2] / "tools" / "r7" / "estimate_r7_budget.py"
)
budget = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(budget)


def test_population_budget_370():
    out = budget.population_budget(original_candidates=370, successor_candidates=370, target_count=5)
    assert out["total_candidates"] == 740
    assert out["max_scorer_calls"] == 740
    assert out["per_target_ceiling"] == 148
    assert out["approved_for_execution"] is False
    assert out["contract"] == "r7-budget-estimate/1.0.0"


def test_sf_ladder_defaults():
    out = budget.sf_plan()
    calls = {s["stage"]: s["max_calls"] for s in out["stages"]}
    assert calls == {"SF-0": 0, "SF-1": 4, "SF-2": 8, "SF-3": None}
    assert all(s["requires_separate_approval"] for s in out["stages"])
    assert all(not s["approved_in_this_scope"] for s in out["stages"])
    assert "unexpected_scorer_call" in out["stop_conditions"]


def test_sf_plan_sf3_from_population_counts():
    out = budget.sf_plan(
        eligible_original_by_target={"T1": 3},
        eligible_successor_by_target={"T1": 5},
    )
    sf3 = [s for s in out["stages"] if s["stage"] == "SF-3"][0]
    assert sf3["max_calls"] == 8


def test_sf_plan_approved_stage_flag():
    out = budget.sf_plan(approved_stages=("SF-1",))
    sf1 = [s for s in out["stages"] if s["stage"] == "SF-1"][0]
    assert sf1["approved_in_this_scope"] is True
    assert out["approved_for_execution"] is False


def test_sf_plan_unknown_stage_rejected():
    with pytest.raises(ValueError):
        budget.sf_plan(approved_stages=("SF-9",))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"original_candidates": -1, "successor_candidates": 0, "target_count": 0},
        {"original_candidates": 0, "successor_candidates": 1.5, "target_count": 0},
        {"original_candidates": 0, "successor_candidates": 0, "target_count": -1},
        {"original_candidates": 0, "successor_candidates": 0, "target_count": 0, "wall_seconds_per_call": -1.0},
    ],
)
def test_invalid_inputs(kwargs):
    with pytest.raises(ValueError):
        budget.population_budget(**kwargs)


def test_cli_sf_plan(capsys):
    import sys

    old = sys.argv
    sys.argv = ["estimate_r7_budget.py", "--sf-plan"]
    try:
        assert budget.main() == 0
    finally:
        sys.argv = old
    out = json.loads(capsys.readouterr().out)
    assert out["contract"] == "r7-budget-estimate/1.0.0"
