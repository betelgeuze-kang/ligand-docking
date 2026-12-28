"""CPU trace contract tests using only fabricated events, never docking."""

import inspect
import json
import os
import sys
from pathlib import Path

import pytest

_UNIT_DIR = Path(__file__).resolve().parent
if str(_UNIT_DIR) not in sys.path:
    sys.path.insert(0, str(_UNIT_DIR))
_CHILD_ENV = "STEP11_S2512_GUARDED_CHILD"
if os.environ.get(_CHILD_ENV) != "1":
    pytest.skip(
        "guard-only suite must run via run_step11_s2512_guarded_pytest.py",
        allow_module_level=True,
    )
from step11_s2512_guard import install_guard as _install_guard  # noqa: E402

_install_guard()

from betelgeuze_app.docking_pipeline import (  # noqa: E402
    DockingPipelineError,
    _DockingTrace,
    run_docking_pipeline,
)


def trace(limit):
    t = _DockingTrace("test", search_backend="rust_ils", max_events=limit, seed_base=7)
    t.add_stage(stage="input", event_type="input")
    return t


def test_default_off_and_legacy_unknown():
    assert inspect.signature(run_docking_pipeline).parameters["trace"].default is False
    result = trace(10).finalize(r4_requested=True)
    for key in ("search_archive", "search_clustering", "search_polish", "r4_application"):
        assert result["coverage"][key] == "UNKNOWN"
        assert result["stage_counts"][key]["generated"] is None


@pytest.mark.parametrize("limit", [1, 2, 3, 4, 7, 10])
def test_python_limit(limit):
    t = trace(limit)
    t.fast_path = True
    t.add_stage(stage="search_input", event_type="search", parent_id="input")
    for stage in ("search_mc", "search_cluster", "search_polish", "candidate_evaluation",
                  "top_k_cut", "final_output", "final_output"):
        t.add_stage(stage=stage, event_type="test", candidate_id=stage)
    result = t.finalize(r4_requested=False)
    assert result == t.finalize(r4_requested=False)
    assert result["generated_event_count"] == 9
    assert result["event_count"] == min(limit, 9)
    assert result["truncated"] == (limit < 9)
    assert result["events"][0]["candidate_id"] == "input"
    if limit <= 2:
        for key in ("search_archive", "search_clustering", "search_polish",
                    "candidate_evaluation", "top_k_cut"):
            assert result["coverage"][key] == "missing"
            assert result["stage_counts"][key]["dropped_python"] == 1
    final = result["stage_counts"]["final_output"]
    assert final["retained"] == min(limit - 1, 2)
    assert final["status"] == {1: "missing", 2: "partial"}.get(limit, "captured")
    assert result["coverage"]["r4_application"] == "not_requested"


def native_result():
    return {
        "trace": [
            dict(stage="search_initial", candidate_id="w0_s0"),
            dict(stage="search_mc", candidate_id="w0_s1", parent_id="w0_s0"),
            dict(stage="search_mc", candidate_id="w0_s2", parent_id="w0_s1",
                 archive_action="replace_cluster", evicted_candidate_id="w0_s0",
                 eviction_reason="lower_energy_in_same_cluster"),
            dict(stage="search_mc", candidate_id="w0_s3", parent_id="w0_s2",
                 archive_action="replace_worst", evicted_candidate_id="w0_s1",
                 eviction_reason="worst_energy_at_capacity"),
        ],
        "trace_stage_counts": {
            "search_initial": (2, 2), "search_mc": (10, 6),
            "search_cluster": (3, 3), "search_polish": (2, 2),
        },
        "trace_truncated": True,
    }


@pytest.mark.parametrize("limit", [1, 3, 20])
def test_native_counts_and_lineage(limit):
    t = trace(limit)
    for i in range(2):
        t.add_stage(stage="search_input", event_type="search", conformer_index=i)
        t.record_native_trace(native_result(), conformer_index=i, seed=7 + i * 7919)
    result = t.finalize(r4_requested=False)
    json.dumps(result, allow_nan=False)
    assert result["engine_truncated"] and result["truncated"]
    assert result["generated_event_count"] == 37
    counts = result["stage_counts"]
    assert counts["search_archive"]["generated"] == 24
    assert counts["search_archive"]["dropped_worker"] == 8
    assert counts["search_archive"]["dropped_native"] == 8
    assert counts["search_clustering"]["status"] == "missing"
    assert counts["search_polish"]["dropped_native"] == 4
    for values in counts.values():
        assert values["generated"] == values["retained"] + values["dropped"]
        assert values["dropped"] == sum(values["dropped_" + k]
                                        for k in ("worker", "native", "python"))
    assert counts["search_archive"]["status"] == ("missing" if limit == 1 else "partial")
    events = result["events"]
    if limit == 20:
        for e in events[1:]:
            assert e["parent_id_retained"]
        assert events[1]["parent_id"] == "input"
        assert events[2]["parent_id"] == "c0_input"
        assert events[7]["parent_id"] == "c1_input"
    if limit >= 3:
        cluster, worst = events[-2:]
        assert cluster["parent_id"] == "c1_w0_s1"
        assert cluster["evicted_candidate_id"] == "c1_w0_s0"
        assert cluster["eviction_reason"] == "lower_energy_in_same_cluster"
        assert worst["evicted_candidate_id"] == "c1_w0_s1"
        assert worst["eviction_reason"] == "worst_energy_at_capacity"
        assert worst["evicted_candidate_id_retained"] == (limit == 20)
        assert cluster["parent_id_retained"] == (limit == 20)


@pytest.mark.parametrize("fault", ["missing", "undercount", "flag", "eviction"])
def test_incomplete_native_contract_fails_closed(fault):
    result = native_result()
    if fault == "missing":
        del result["trace_stage_counts"]
    elif fault == "undercount":
        result["trace_stage_counts"]["search_mc"] = (2, 2)
    elif fault == "flag":
        result["trace_truncated"] = False
    else:
        del result["trace"][-1]["evicted_candidate_id"]
    with pytest.raises(DockingPipelineError, match="trace_unavailable"):
        trace(20).record_native_trace(result, conformer_index=0, seed=7)


def test_complete_chain_from_root_through_output():
    t = trace(20)
    t.add_stage(stage="search_input", event_type="search", conformer_index=3)
    stages = ("search_initial", "search_mc", "search_cluster", "search_polish")
    chain = ("w1_s0", "w1_s1", "w1_s1_cluster", "w1_s1_polish")
    t.record_native_trace(
        {
            "trace": [
                dict(stage=stage, candidate_id=chain[i], parent_id=chain[i - 1] if i else None)
                for i, stage in enumerate(stages)
            ],
            "trace_stage_counts": {stage: (1, 1) for stage in stages},
            "trace_truncated": False,
        },
        conformer_index=3, seed=7 + 3 * 7919,
    )
    t.register_candidate("pose", dict(conformer_index=3, worker_id=1, step_id=1))
    pose = {
        "candidate_id": "pose",
        "score": -1.0,
        "pose_score": 1.0,
        "predicted_pKd": 5.0,
        "vs_rank_score": 1.0,
        "confidence_tier": "low",
        "applicability_warning": "synthetic test only",
    }
    t.record_evaluated([pose], [pose])
    t.record_r4([pose])
    t.record_final_outputs([pose], [pose])
    result = t.finalize(r4_requested=True)
    assert not result["truncated"]
    assert set(result["coverage"].values()) == {"captured"}
    assert [e["parent_id"] for e in result["events"]] == [
        None, "input", "c3_input", "c3_w1_s0", "c3_w1_s1", "c3_w1_s1_cluster",
        *["c3_w1_s1_polish"] * 4,
    ]


def test_r4_without_valid_results_is_unknown_and_never_accepted():
    t = trace(10)
    t.register_candidate("bad", dict(conformer_index=0, worker_id=1, step_id=1))
    t.record_r4([{"candidate_id": "bad", "score": -1.0}])
    result = t.finalize(r4_requested=True)
    assert result["coverage"]["r4_application"] == "UNKNOWN"
    r4_events = [
        event for event in result["events"] if event["stage"] == "r4_application"
    ]
    assert r4_events
    assert all(event["accepted"] is False for event in r4_events)


def test_selection_snapshot_precedes_in_place_post_relaxation():
    # Guard the real call order without executing a docking run.
    source = inspect.getsource(run_docking_pipeline)
    selected = source.index("evaluated_top = evaluated[")
    snapshot = source.index("trace_state.record_evaluated(", selected)
    relax = source.index("run_post_relax_top_k(", selected)
    output = source.index("trace_state.record_final_outputs(", selected)
    assert selected < snapshot < relax < output

    t = trace(10)
    evaluated = [
        {
            "candidate_id": "selected",
            "coordinates": [[1.0, 2.0, 3.0]],
            "validity": {"valid": False, "blockers": ["clash"]},
            "score": 2.0,
        },
        {"candidate_id": "excluded", "score": 3.0},
    ]
    evaluated_top = evaluated[:1]
    t.record_evaluated(evaluated, evaluated_top)
    pose = evaluated_top[0]
    pose["coordinates"][0][0] = 4.0
    pose["validity"]["valid"] = True
    pose["validity"]["blockers"].clear()
    pose["score"] = 1.0
    ranking = [{k: v for k, v in pose.items() if k != "coordinates"}]
    t.record_final_outputs(evaluated_top, ranking)

    events = t.finalize(r4_requested=False)["events"]
    _, candidate, cut, _, rejected, final = events
    assert cut["accepted"] and not rejected["accepted"]
    for event in (candidate, cut):
        assert event["coordinates"] == [[1.0, 2.0, 3.0]]
        assert not event["validity"]["valid"]
        assert event["validity"]["blockers"] == ["clash"]
        assert event["score"] == 2.0
    assert final["coordinates"] == [[4.0, 2.0, 3.0]]
    assert final["validity"]["valid"]
    assert final["validity"]["blockers"] == []
    assert final["score"] == 1.0
