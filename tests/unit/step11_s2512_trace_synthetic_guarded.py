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


def test_candidate_reselection_metadata_adds_pose_fields_only_on_opt_in():
    items = [
        {
            "candidate_id": f"rs_{index}",
            "score": float(index),
            "validity": {"valid": True},
            "coordinates": [[float(index), 0.0, 0.0]],
        }
        for index in range(1, 4)
    ]
    default = trace(20)
    default.record_candidate_reselection(
        items,
        items[:1],
        baseline_ids=["rs_1"],
        selection_applied=True,
        pool_mode=3,
        pool_size=3,
    )
    default_payload = default.finalize(r4_requested=False)
    default_events = [
        event
        for event in default_payload["events"]
        if event["stage"] == "candidate_reselection"
    ]
    assert default_events
    assert set(default_events[0]["metadata"]) == {
        "baseline_rank",
        "baseline_selected",
        "final_selected",
        "final_rank",
        "selection_applied",
        "failure_reason",
        "pool_mode",
        "pool_size",
    }

    pose = trace(20)
    pose.record_candidate_reselection(
        items,
        items[:1],
        baseline_ids=["rs_1"],
        selection_applied=False,
        failure_reason="pose_score_coverage_partial",
        pool_mode=3,
        pool_size=3,
        selection_policy="r4_pose_score_only_v1",
        shortfall=2,
        reason_counts={"invalid_candidate": 1},
    )
    pose_payload = pose.finalize(r4_requested=False)
    pose_events = [
        event
        for event in pose_payload["events"]
        if event["stage"] == "candidate_reselection"
    ]
    assert pose_events
    assert all(
        event["metadata"]["selection_policy"] == "r4_pose_score_only_v1"
        and event["metadata"]["shortfall"] == 2
        and event["metadata"]["reason_counts"]
        == {"invalid_candidate": 1}
        for event in pose_events
    )
    json.dumps(pose_payload, allow_nan=False)


def test_two_layer_logging_default_off_keeps_trace_payload_unchanged():
    from betelgeuze_app import candidate_reevaluation as r4log

    baseline = trace(10).finalize(r4_requested=False)
    recorder = r4log.TwoLayerLoggingRecorder()
    assert recorder.enabled is False
    assert recorder.record_layer_b(
        {
            "run_id": "run_trace",
            "target_id": "target_trace",
            "cluster_id": "cluster_trace",
            "seed": 20261,
            "variant_id": "baseline_top5",
            "selection_wall_seconds": 0.01,
            "runtime_complete": True,
            "r4_scoring_wall_seconds": 0.0,
            "r4_call_count": 0,
        }
    ) is None
    assert trace(10).finalize(r4_requested=False) == baseline
    assert recorder.snapshot()["counts"] == {
        "layer_a": 0,
        "layer_b": 0,
        "rejected": 0,
    }


def test_two_layer_logging_trace_shared_response_and_exception_fail_closed():
    from betelgeuze_app import candidate_reevaluation as r4log

    shared_key = "c" * 64
    coordinator = r4log.SharedR4ResponseCoordinator(
        target_id="trace_target",
        cluster_id="trace_cluster",
        seed=20261,
        shared_response_key=shared_key,
        candidate_count=12,
    )
    recorder = r4log.TwoLayerLoggingRecorder(enabled=True)
    baseline = coordinator.make_variant_record(
        run_id="trace_run_base",
        variant_id="baseline_top5",
        selection_wall_seconds=0.01,
        r4_scoring_wall_seconds=0.0,
    )
    first = coordinator.make_variant_record(
        run_id="trace_run_pose",
        variant_id="pose_score_top5",
        selection_wall_seconds=0.02,
        r4_scoring_wall_seconds=0.03,
    )
    reused = coordinator.make_variant_record(
        run_id="trace_run_residual",
        variant_id="residual_only_input_reused",
        selection_wall_seconds=0.015,
        r4_scoring_wall_seconds=0.0,
    )
    for record in (baseline, first, reused):
        result = recorder.record_layer_b(record)
        assert result is not None and result["accepted"] is True
    assert baseline["r4_call_count"] == 0
    assert first["r4_call_count"] == 12
    assert first["r4_shared_batch_calls"] == 1
    assert reused["r4_response_reused"] is True
    assert reused["r4_call_count"] == 0
    assert reused["r4_shared_response_key"] == shared_key

    incomplete = r4log.build_fail_closed_incomplete_layer_b_record(
        run_id="trace_run_exception",
        target_id="trace_target",
        cluster_id="trace_cluster",
        seed=20261,
        variant_id="pose_score_top5",
        error="synthetic trace exception",
    )
    assert incomplete["selection_wall_seconds"] is None
    assert incomplete["runtime_complete"] is False
    result = recorder.record_layer_b(incomplete)
    assert result is not None and result["accepted"] is False
    assert "runtime_incomplete" in result["failure_codes"]
    assert "selection_wall_seconds_missing" in result["failure_codes"]
    assert recorder.snapshot()["counts"]["layer_b"] == 3
    assert recorder.snapshot()["counts"]["rejected"] == 1
    assert r4log.finalize_variant_run_timing(
        started_perf_counter=5.0,
        clock=lambda: 5.0,
        completed=False,
    ) == (None, False)


def test_stage266_trace_two_layer_backend_guard_and_shared_response_group():
    from betelgeuze_app import candidate_reevaluation as cr

    baseline_payload = trace(10).finalize(r4_requested=False)
    rec_off = cr.TwoLayerLoggingRecorder(
        enabled=False, logging_backend="rust_engine_v2"
    )
    assert rec_off.record_layer_b({"any": "legacy-off"}) is None
    assert trace(10).finalize(r4_requested=False) == baseline_payload
    rec_ruby = cr.TwoLayerLoggingRecorder(
        enabled=True, logging_backend="rust_engine_v2"
    )
    rejected = rec_ruby.record_layer_b({"any": "synthetic"})
    assert rejected is not None and rejected["accepted"] is False
    assert rejected["failure_codes"] == [
        "logging_backend_unsupported_rust_fail_closed"
    ]
    assert rec_ruby.snapshot()["counts"] == {
        "layer_a": 0,
        "layer_b": 0,
        "rejected": 1,
    }
    assert rec_ruby.snapshot()["backend_validation"]["accepted"] is False
    assert cr.validate_two_layer_logging_backend(
        "rust", logging_enabled=False
    )["accepted"] is True
    assert trace(10).finalize(r4_requested=False) == baseline_payload

    coord = cr.SharedR4ResponseCoordinator(
        target_id="trace_target_266",
        cluster_id="trace_cluster_266",
        seed=20261,
        shared_response_key="d" * 64,
        pool_total_candidates=8,
        pool_valid_candidates=4,
    )
    rec_ok = cr.TwoLayerLoggingRecorder(
        enabled=True, logging_backend="python_opt_in"
    )
    records = [
        coord.make_variant_record(
            run_id="trace_266_baseline",
            variant_id="baseline_top5",
            selection_wall_seconds=0.01,
            r4_scoring_wall_seconds=0.0,
        ),
        coord.make_variant_record(
            run_id="trace_266_pose",
            variant_id="pose_score_top5",
            selection_wall_seconds=0.012,
            r4_scoring_wall_seconds=0.02,
        ),
        coord.make_variant_record(
            run_id="trace_266_reused",
            variant_id="residual_only_input_reused",
            selection_wall_seconds=0.011,
            r4_scoring_wall_seconds=0.0,
        ),
    ]
    for record in records:
        result = rec_ok.record_layer_b(record)
        assert result is not None and result["accepted"] is True
    assert records[1]["r4_call_count"] == 4
    assert records[1]["r4_candidate_evaluations"] == 4
    assert records[1]["r4_shared_batch_calls"] == 1
    assert records[2]["r4_response_reused"] is True
    assert records[2]["r4_call_count"] == 0
    group = cr.validate_layer_b_shared_response_group(records)
    assert group["accepted"] is True
    assert len(group["invariants_checked"]) == 8
    assert trace(10).finalize(r4_requested=False) == baseline_payload


def test_stage267_astra01_astra02_six_new_counterexamples_trace():
    from betelgeuze_app import candidate_reevaluation as cr

    baseline_payload = trace(10).finalize(r4_requested=False)
    sample = cr.build_synthetic_logging_sample()
    assert sample["counterexample_count"] == 52
    by_id = {
        item["case_id"]: item
        for item in sample["fail_closed_counterexamples"]
    }
    expected = {
        "s266_astra01_nonbaseline_missing_reused_flag": [
            "r4_response_reused_missing_for_non_baseline"
        ],
        "s266_astra01_initial_v_positive_missing_shared_key": [
            "r4_shared_response_key_missing_for_initial_issuance"
        ],
        "s266_astra01_baseline_reused_true": [
            "baseline_cannot_reuse_shared_response"
        ],
        "s266_astra01_reused_scored_count_mismatch": [
            "shared_response_reused_scored_count_mismatch"
        ],
        "s266_astra02_same_context_multiple_keys": [
            "shared_response_multiple_keys_for_same_context",
            "shared_response_duplicate_context_issuance_distinct_key",
        ],
        "s266_astra02_reused_pool_denominator_mismatch": [
            "shared_response_reused_pool_denominator_mismatch"
        ],
    }
    for case_id, codes in expected.items():
        item = by_id[case_id]
        assert item["expected_rejected"] is True
        assert item["actual_accepted"] is False
        for code in codes:
            assert code in item["failure_codes"]
    assert sample["schema"]["layer_b_optional_fields"] == list(
        cr.LAYER_B_OPTIONAL_FIELDS_V1_1_COMPLETE
    )
    assert sample["schema"]["layer_b_v1_1_field_semantics"] == (
        cr.LAYER_B_V1_1_FIELD_SEMANTICS
    )
    assert sample["schema"]["group_invariants_count"] == 8
    assert trace(10).finalize(r4_requested=False) == baseline_payload


def test_stage268_s267_boundary_and_vzero_positive_trace():
    from betelgeuze_app import candidate_reevaluation as cr

    baseline_payload = trace(10).finalize(r4_requested=False)
    sample = cr.build_synthetic_logging_sample()
    assert sample["schema_id"] == "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
    assert sample["counterexample_count"] == 52
    positive = sample["v_zero_multi_variant_zero_call_group"]
    assert positive["accepted"] is True
    assert positive["m"] == 8 and positive["v"] == 0
    assert positive["no_valid_candidates_preserved"] is True
    assert positive["shared_response_group_validation"]["accepted"] is True
    assert positive["initial_issuance_count"] == 0
    assert positive["seen_valid_initial_count"] == 0
    by_id = {
        item["case_id"]: item
        for item in sample["fail_closed_counterexamples"]
    }
    expected = {
        "s267_astra01_baseline_missing_scored_count": [
            "baseline_candidate_scored_count_missing_or_nonzero"
        ],
        "s267_astra01_baseline_missing_reused_flag": [
            "baseline_response_reused_missing_or_not_false"
        ],
        "s267_astra01_baseline_null_scored_and_reused": [
            "baseline_candidate_scored_count_missing_or_nonzero",
            "baseline_response_reused_missing_or_not_false",
        ],
        "s267_astra02_v_zero_reused_true_and_context_m_mismatch": [
            "shared_response_zero_valid_contract_violation",
            "shared_response_reused_without_valid_initial",
            "shared_response_context_pool_denominator_mismatch",
        ],
    }
    for case_id, codes in expected.items():
        item = by_id[case_id]
        assert item["expected_rejected"] is True
        assert item["actual_accepted"] is False
        for code in codes:
            assert code in item["failure_codes"]
    assert sample["schema"]["layer_b_optional_fields"] == list(
        cr.LAYER_B_OPTIONAL_FIELDS_V1_1_COMPLETE
    )
    assert sample["schema"]["layer_b_v1_1_field_semantics"] == (
        cr.LAYER_B_V1_1_FIELD_SEMANTICS
    )
    assert trace(10).finalize(r4_requested=False) == baseline_payload


def test_stage269_pipeline_two_layer_logging_trace_default_and_opt_in(
    tmp_path, monkeypatch
):
    import types

    import numpy as np

    import betelgeuze_app.docking_pipeline as dp
    from step11_s2512_guard import reset_call_log, set_synthetic_count

    repo_root = Path(__file__).resolve().parents[2]
    r4_module_name = dp.R4_RESCORER_MODULE
    module_file = tmp_path / "rescorer_r4_pose_vs.py"
    module_file.write_text("# synthetic trace test module\n", encoding="utf-8")
    weights = tmp_path / "rescorer_r4_pose_vs.json"
    weights.write_text('{"synthetic_test": true}\n', encoding="utf-8")
    module = types.ModuleType(r4_module_name)
    module.__file__ = str(module_file)
    calls = []

    class _Model:
        def score_pose(
            self, r2_ctx, coords, score_terms, *, base_score=None, **kwargs
        ):
            calls.append(
                {
                    "base_score": float(base_score),
                    "include_present": "include_internal_components" in kwargs,
                    "include": kwargs.get("include_internal_components"),
                }
            )
            value = float(base_score)
            raw = -0.05 * value
            bounded = 3.0 * np.tanh(raw / 3.0)
            wall = 0.6
            pose_score = value + bounded + wall
            features = [0.01 * (i + 1) for i in range(35)]
            features[16] = 0.77
            features[33] = value
            features[34] = 0.0
            core = {
                "pose_score": pose_score,
                "predicted_pKd": 10.0 - pose_score,
                "vs_rank_score": -(10.0 - pose_score),
                "confidence_tier": "low",
                "applicability_warning": "synthetic trace",
            }
            if kwargs.get("include_internal_components") is True:
                return {
                    **core,
                    "raw_pose": raw,
                    "bounded": bounded,
                    "wall": wall,
                    "clash_min_distance_ratio": 0.77,
                    "anchor_base_score": value,
                    "baseline_r35_delta": 0.0,
                    "r4_feature_vector_sha256": "a" * 64,
                    "pose_member_std": 0.1,
                    "vs_member_std": 0.2,
                }
            return core

    module.load_r4_rescorer = lambda path=None: _Model()
    module.score_pose = None
    monkeypatch.setitem(sys.modules, r4_module_name, module)
    set_synthetic_count(1)
    reset_call_log()

    def _run(out_dir, **overrides):
        return dp.run_docking_pipeline(
            repo_root / "tests/fixtures/prepared_peptide_v1/asg_heavy.pdb",
            repo_root / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf",
            out_dir,
            pocket={"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]},
            top_k=1,
            refine=False,
            max_conformers=1,
            scorer_version="v2",
            search_engine="ils",
            ils_exhaustiveness=1,
            ils_mc_steps=0,
            ils_n_polish=1,
            ils_thread_count=1,
            rescorer_r2_enabled=True,
            rescorer_r2_model=None,
            rescorer_r3_model=None,
            rescorer_model="r4",
            candidate_reevaluation_pool="all",
            candidate_reevaluation_pose_score_only=True,
            **overrides,
        )

    import inspect

    signature = inspect.signature(dp.run_docking_pipeline)
    assert signature.parameters[
        "candidate_reevaluation_two_layer_logging"
    ].default is False
    off = _run(tmp_path / "off")
    assert off["status"] == "ok", off.get("error")
    assert "two_layer_logging" not in off
    assert calls and all(call["include_present"] is False for call in calls)
    base_payload = trace(10).finalize(r4_requested=False)

    calls.clear()
    on = _run(
        tmp_path / "on",
        candidate_reevaluation_two_layer_logging=True,
        candidate_reevaluation_logging_backend="python_opt_in",
    )
    assert on["status"] == "ok", on.get("error")
    section = on["two_layer_logging"]
    assert section["group_validation"]["accepted"] is True
    assert section["fail_closed_state"] == "ACCEPTED_VALIDATED"
    assert section["counts"]["layer_a"] >= 1
    assert calls and all(call["include_present"] is True for call in calls)
    assert trace(10).finalize(r4_requested=False) == base_payload

    calls.clear()
    blocked = _run(
        tmp_path / "rust",
        candidate_reevaluation_two_layer_logging=True,
        candidate_reevaluation_logging_backend="rust",
    )
    assert blocked["status"] == "failed"
    assert blocked.get("error_code") == (
        "logging_backend_unsupported_rust_fail_closed"
    )
    assert calls == []


def test_stage269_sample_v5_pipeline_wiring_trace_flags():
    from betelgeuze_app import candidate_reevaluation as cr

    baseline_payload = trace(10).finalize(r4_requested=False)
    sample = cr.build_synthetic_logging_sample()
    assert sample["schema_id"] == "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
    assert sample["worker"] == "central_s2612_wave1"
    wiring = sample["pipeline_two_layer_logging_wiring_sample"]
    assert sample["pipeline_two_layer_logging_wired_in_patch"] is True
    assert sample["r4_rescorer_direct_synthetic_test_passed"] is True
    assert wiring["all_cases_passed"] is True
    assert wiring["normal_python_opt_in"]["group_validation"]["accepted"] is True
    assert wiring["rust_backend_blocked"]["all_rust_backends_blocked"] is True
    assert wiring["internal_component_defect"]["all_rejected_unknown"] is True
    assert wiring["v_zero_no_physical_response"]["accepted"] is True
    assert wiring["r4_error_count_non_integer_rejected"]["all_rejected"] is True
    assert trace(10).finalize(r4_requested=False) == baseline_payload


def test_stage2610_s269_astra_corrections_sample_trace():
    from betelgeuze_app import candidate_reevaluation as cr

    baseline_payload = trace(10).finalize(r4_requested=False)
    sample = cr.build_synthetic_logging_sample()
    assert sample["schema_id"] == "betelgeuze.stage2_6_12.synthetic_logging_sample/8.0.0"
    assert sample["worker"] == "central_s2612_wave1"
    assert sample["stage"] == "2.6.12_wave1_track_a"
    assert sample["s269_astra_01_resolved"] is True
    assert sample["s269_astra_02_resolved"] is True
    assert sample["s269_astra_03_resolved"] is True
    corrections = sample["s269_astra_corrections_sample"]
    assert corrections["all_four_cases_passed"] is True
    assert len(corrections["cases"]) == 4
    by_id = corrections["cases_by_id"]
    all_fail = by_id["s269_astra01_all_internal_failure_preserves_calls"]
    assert all_fail["valid_candidate_count"] == 2
    assert all_fail["attempted_call_count"] == 2
    assert all_fail["no_physical_r4_response_issued"] is False
    partial = by_id["s269_astra01_partial_internal_failure_preserves_calls"]
    assert partial["layer_a_accepted_count"] == 1
    assert partial["scored_response_count"] == 1
    assert partial["r4_shared_response_key"] is None
    wall = by_id["s269_astra02_non_positive_wall_not_clamped"]
    assert wall["clamped_to_1_0e_12"] is False
    assert wall["raw_r4_scoring_wall_seconds_values"] == [0.0, -0.01]
    pool33 = by_id["s269_astra03_pool_33_blocked_before_scoring"]
    assert pool33["r4_pool_total_candidates"] == 33
    assert pool33["r4_attempted_call_count"] == 0
    assert pool33["no_truncation"] is True
    assert sample["v_zero_multi_variant_zero_call_group"]["accepted"] is True
    assert trace(10).finalize(r4_requested=False) == baseline_payload
