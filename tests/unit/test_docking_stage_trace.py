"""Stage 2.5.8 optional CPU docking stage-trace regression tests."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from betelgeuze_app.docking_pipeline import run_docking_pipeline

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "prepared_peptide_v1"
RECEPTOR = FIXTURES / "asg_heavy.pdb"
LIGAND = FIXTURES / "ethanol_explicit.sdf"


def _run(out: Path, **overrides):
    kwargs = dict(top_k=2, max_conformers=1, ils_exhaustiveness=2, ils_n_polish=2)
    kwargs.update(overrides)
    return run_docking_pipeline(RECEPTOR, LIGAND, out, **kwargs)


def _top_semantics(out: Path):
    data = json.loads((out / "top_poses.json").read_text())
    data.pop("run_id", None)
    return data


def _native_has_trace() -> bool:
    try:
        import betelgeuze_engine_v2_native as native
    except Exception:
        return False
    try:
        return "trace" in inspect.signature(native.run_rust_ils_docking).parameters
    except Exception:
        return False


def test_trace_disabled_default_outputs_and_legacy_unknown_stages(tmp_path: Path):
    off = tmp_path / "off"
    on = tmp_path / "on"
    r_off = _run(off, trace=False)
    r_on = _run(on, trace=True)

    assert r_off["status"] == "ok", r_off.get("error")
    assert r_on["status"] == "ok", r_on.get("error")
    assert "docking_trace_path" not in r_off
    assert not (off / "docking_trace.json").exists()
    assert "docking_trace" not in json.loads((off / "summary.json").read_text())["outputs"]
    assert "docking_trace" in json.loads((on / "summary.json").read_text())["outputs"]
    assert (on / "docking_trace.json").is_file()
    assert r_on["docking_trace_path"] == str(on / "docking_trace.json")
    assert _top_semantics(off) == _top_semantics(on)

    trace = json.loads((on / "docking_trace.json").read_text())
    assert trace["schema_id"] == "betelgeuze.docking_stage_trace/1.0.0"
    assert trace["search_path"] == "legacy_cpu"
    coverage = trace["coverage"]
    for stage in ("search_archive", "search_clustering", "search_polish"):
        assert coverage[stage] == "UNKNOWN"
    for stage in ("input", "candidate_evaluation", "top_k_cut", "final_output"):
        assert coverage[stage] == "captured"
    assert trace["events"][0]["stage"] == "input"
    assert trace["events"][-1]["stage"] == "final_output"
    stages = {event["stage"] for event in trace["events"]}
    assert stages == {"input", "candidate_evaluation", "top_k_cut", "final_output"}

    top_k_events = [e for e in trace["events"] if e["stage"] == "top_k_cut"]
    assert any(e["rejection_reason"] == "outside_top_k" for e in top_k_events)
    selected = [e["candidate_id"] for e in top_k_events if e["accepted"] is True]
    assert selected == [
        p["candidate_id"]
        for p in json.loads((on / "top_poses.json").read_text())["poses"]
    ]


def test_trace_truncation_bounds_and_keeps_endpoints_on_legacy_path(tmp_path: Path):
    out = tmp_path / "truncated"
    r = _run(out, trace=True, trace_max_events=5)
    assert r["status"] == "ok", r.get("error")
    trace = json.loads((out / "docking_trace.json").read_text())
    assert trace["truncated"] is True
    assert trace["event_count"] == 5
    assert len(trace["events"]) == 5
    assert trace["events"][0]["stage"] == "input"
    assert trace["events"][-1]["stage"] == "final_output"


def test_trace_fail_closed_for_unsupported_modes(tmp_path: Path):
    hip = _run(
        tmp_path / "hip",
        scorer_version="v2",
        search_backend="hip_ils",
        trace=True,
    )
    assert hip["status"] == "failed"
    assert hip.get("error_code") == "trace_unavailable"
    assert "CPU Rust ILS" in hip.get("error", "")

    stereo = run_docking_pipeline(
        tmp_path / "missing.pdb",
        tmp_path / "missing.sdf",
        tmp_path / "stereo",
        enumerate_stereoisomers=True,
        trace=True,
    )
    assert stereo["status"] == "failed"
    assert "trace is not supported with enumerate_stereoisomers=True" in stereo.get("error", "")


@pytest.mark.skipif(not _native_has_trace(), reason="native trace extension is not installed")
def test_fast_trace_lineage_and_default_output_invariance(tmp_path: Path):
    off = tmp_path / "off"
    on = tmp_path / "on"
    r_off = _run(off, trace=False, scorer_version="v2", top_k=1)
    r_on = _run(on, trace=True, scorer_version="v2", top_k=1)
    assert r_off["status"] == "ok", r_off.get("error")
    assert r_on["status"] == "ok", r_on.get("error")
    assert not (off / "docking_trace.json").exists()
    assert (on / "docking_trace.json").is_file()
    assert _top_semantics(off) == _top_semantics(on)

    trace = json.loads((on / "docking_trace.json").read_text())
    assert trace["search_path"] == "fast_rust_ils"
    assert set(trace["coverage"].values()) == {"captured", "not_requested"}
    assert all(
        trace["coverage"][stage] == "captured"
        for stage in (
            "input",
            "search_archive",
            "search_clustering",
            "search_polish",
            "candidate_evaluation",
            "top_k_cut",
            "final_output",
        )
    )
    assert trace["events"][0]["stage"] == "input"
    assert trace["events"][-1]["stage"] == "final_output"
    stages = {event["stage"] for event in trace["events"]}
    assert {
        "search_initial",
        "search_mc",
        "search_cluster",
        "search_polish",
        "search_input",
        "candidate_evaluation",
        "top_k_cut",
        "final_output",
    } <= stages
    assert any(e["stage"] == "search_mc" and e["accepted"] is False for e in trace["events"])
    assert any(
        e["stage"] in {"search_initial", "search_mc"} and e["archive_action"] is not None
        for e in trace["events"]
    )
    top_k_rejected = [
        e for e in trace["events"]
        if e["stage"] == "top_k_cut" and e["rejection_reason"] == "outside_top_k"
    ]
    assert top_k_rejected

    final_events = [e for e in trace["events"] if e["stage"] == "final_output"]
    assert [e["rank"] for e in final_events] == list(range(1, len(final_events) + 1))
    assert [e["candidate_id"] for e in final_events] == [
        p["candidate_id"]
        for p in json.loads((on / "top_poses.json").read_text())["poses"]
    ]
    final = final_events[0]
    polish = next(
        e for e in trace["events"]
        if e["stage"] == "search_polish" and e["candidate_id"] == final["parent_id"]
    )
    cluster = next(
        e for e in trace["events"]
        if e["stage"] == "search_cluster" and e["candidate_id"] == polish["parent_id"]
    )
    candidate_event = next(
        e for e in trace["events"]
        if e["stage"] == "candidate_evaluation"
        and e["candidate_id"] == final["candidate_id"]
    )
    assert candidate_event["parent_id"] == final["parent_id"]
    assert final["parent_id"] == polish["candidate_id"]
    assert polish["parent_id"] == cluster["candidate_id"]
    assert cluster["parent_id"] is not None
    assert final["coordinates"] and final["validity"] is not None


@pytest.mark.skipif(not _native_has_trace(), reason="native trace extension is not installed")
def test_fast_trace_truncates_and_keeps_first_and_final(tmp_path: Path):
    out = tmp_path / "truncated"
    r = _run(out, trace=True, trace_max_events=5, scorer_version="v2")
    assert r["status"] == "ok", r.get("error")
    trace = json.loads((out / "docking_trace.json").read_text())
    assert trace["truncated"] is True
    assert len(trace["events"]) == 5
    assert trace["events"][0]["stage"] == "input"
    assert trace["events"][-1]["stage"] == "final_output"


@pytest.mark.skipif(not _native_has_trace(), reason="native trace extension is not installed")
def test_fast_trace_records_r4_application(tmp_path: Path):
    out = tmp_path / "r4"
    r = _run(out, trace=True, scorer_version="v2", rescorer_model="r4")
    assert r["status"] == "ok", r.get("error")
    trace = json.loads((out / "docking_trace.json").read_text())
    assert trace["coverage"]["r4_application"] == "captured"
    r4_events = [e for e in trace["events"] if e["stage"] == "r4_application"]
    assert r4_events
    assert all(
        {"pose_score", "predicted_pKd", "vs_rank_score", "confidence_tier",
         "applicability_warning"} <= set((e.get("metadata") or {}).get("r4", {}))
        for e in r4_events
    )


def test_trace_disabled_by_default_even_when_other_options_are_used(tmp_path: Path):
    out = tmp_path / "v2"
    r = _run(out, scorer_version="v2")
    assert r["status"] == "ok", r.get("error")
    assert "docking_trace_path" not in r
    assert not (out / "docking_trace.json").exists()
