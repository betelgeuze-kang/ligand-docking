import importlib.util
from pathlib import Path
import json
import pytest

_SPEC = importlib.util.spec_from_file_location(
    "estimate_r7_cost", Path(__file__).resolve().parents[2] / "tools" / "r7" / "estimate_r7_cost.py"
)
cost = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cost)


def test_prefreeze_360_plus_360():
    out = cost.estimate(original_candidates=360, successor_candidates=360, target_count=5)
    assert out["total_candidates"] == 720
    assert out["scorer_calls"] == 720
    assert out["per_target_ceiling"]["calls_per_target_ceiling"] == 144
    assert out["approved_for_execution"] is False
    assert out["contract"] == "r7-cost-estimate/1.0.0"


def test_after_population_freeze_zero_eligible():
    out = cost.estimate(original_candidates=0, successor_candidates=0, target_count=5)
    assert out["total_candidates"] == 0 and out["scorer_calls"] == 0
    assert out["per_target_ceiling"]["candidates_per_target_ceiling"] == 0


def test_dedup_population_358():
    out = cost.estimate(original_candidates=358, successor_candidates=358)
    assert out["scorer_calls"] == 716


def test_wall_and_calls_per_candidate():
    out = cost.estimate(
        original_candidates=10, successor_candidates=10, calls_per_candidate=2, wall_seconds_per_call=0.5
    )
    assert out["scorer_calls"] == 40
    assert out["wall_seconds_estimate"] == 20.0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"original_candidates": -1, "successor_candidates": 0},
        {"original_candidates": 0, "successor_candidates": 1.5},
        {"original_candidates": 0, "successor_candidates": 0, "calls_per_candidate": True},
        {"original_candidates": 0, "successor_candidates": 0, "wall_seconds_per_call": -0.1},
    ],
)
def test_invalid_inputs_rejected(kwargs):
    with pytest.raises(ValueError):
        cost.estimate(**kwargs)


def test_cli_outputs_json(capsys):
    import sys
    old = sys.argv
    sys.argv = ["estimate_r7_cost.py", "--original", "3", "--successor", "3", "--targets", "2"]
    try:
        assert cost.main() == 0
    finally:
        sys.argv = old
    payload = json.loads(capsys.readouterr().out)
    assert payload["scorer_calls"] == 6
    assert payload["per_target_ceiling"]["calls_per_target_ceiling"] == 3
