"""R7-1C docking search stage contracts (synthetic only, no engine execution)."""

from __future__ import annotations

import hashlib

import pytest

from betelgeuze_engine_v2.docking import r7_docking_search_stage as stage

_SHA = "a" * 64


def _record(
    candidate_id: str,
    *,
    generation: str = "baseline",
    seed: int = 7,
    rank: int = 0,
    search_status: str = "success",
    refinement_status: str = "applied",
    score: float = -8.0,
    score_status: str = "scored",
    pre: str | None = None,
    post: str | None = None,
) -> stage.SearchPoseRecord:
    if refinement_status in {"not_applied", "refinement_failed"}:
        score_status = "not_scored"
    pre_sha = hashlib.sha256(f"{candidate_id}:pre:{generation}".encode()).hexdigest()
    post_sha = hashlib.sha256(f"{candidate_id}:post:{generation}".encode()).hexdigest()
    return stage.SearchPoseRecord(
        candidate_id=candidate_id,
        seed=seed,
        rank=rank,
        generation=generation,
        search_status=search_status,
        refinement_status=refinement_status,
        score=score,
        score_status=score_status,
        pre_coordinates_sha256=pre or pre_sha,
        post_coordinates_sha256=(post or post_sha) if refinement_status == "applied" else post,
    )


def _generation(generation: str, records) -> stage.SearchGeneration:
    return stage.SearchGeneration(
        generation=generation,
        request_sha256=_SHA,
        engine_identity_sha256=_SHA,
        rows=tuple(records),
    )


def _approval(**overrides) -> stage.SearchApproval:
    params = dict(
        approval_sha256=_SHA,
        request_sha256=_SHA,
        max_attempts=8,
        wall_clock_limit_s=300.0,
    )
    params.update(overrides)
    return stage.SearchApproval(**params)


def test_search_requires_approval_and_never_calls_engine() -> None:
    calls: list[str] = []

    def search(generation, approval):  # pragma: no cover - must not run
        calls.append(generation)
        return []

    with pytest.raises(stage.R7SearchNotApprovedError):
        stage.run_search_stage(
            search,
            generation="baseline",
            request_sha256=_SHA,
            engine_identity_sha256=_SHA,
            approval=None,
        )
    assert calls == []


def test_search_rejects_attempts_beyond_approval() -> None:
    def search(generation, approval):
        return [_record("a"), _record("b"), _record("c")]

    with pytest.raises(stage.R7DockingSearchError):
        stage.run_search_stage(
            search,
            generation="baseline",
            request_sha256=_SHA,
            engine_identity_sha256=_SHA,
            approval=_approval(max_attempts=2),
        )


def test_search_generation_payload_is_deterministic() -> None:
    def search(generation, approval):
        return [_record("a"), _record("b")]

    first = stage.run_search_stage(
        search,
        generation="baseline",
        request_sha256=_SHA,
        engine_identity_sha256=_SHA,
        approval=_approval(),
    )
    second = stage.run_search_stage(
        search,
        generation="baseline",
        request_sha256=_SHA,
        engine_identity_sha256=_SHA,
        approval=_approval(),
    )
    assert first.payload_sha256 == second.payload_sha256
    assert first.rows[0].pre_coordinates_sha256 != first.rows[0].post_coordinates_sha256


def test_comparison_pairs_by_candidate_seed_rank_and_keeps_denominator() -> None:
    baseline = _generation(
        "baseline",
        [
            _record("a"),
            _record("b"),
            _record("c", search_status="search_failed", refinement_status="not_applied", score_status="not_scored", score=0.0),
            _record("d"),
        ],
    )
    relaxed = _generation(
        "relaxed",
        [
            _record("a", generation="relaxed"),
            _record("b", generation="relaxed", refinement_status="refinement_failed"),
            _record("c", generation="relaxed", search_status="search_failed", refinement_status="not_applied", score_status="not_scored", score=0.0),
            _record("e", generation="relaxed"),
        ],
    )
    comparison = stage.build_baseline_successor_comparison(baseline, relaxed)
    counts = comparison.counts
    assert counts["total"] == 5
    assert counts["paired"] == 2
    assert counts["search_failed"] == 1
    assert counts["baseline_only"] == 1
    assert counts["relaxed_only"] == 1
    assert counts["refinement_failed"] == 1  # failure survives in the denominator
    assert counts["paired_scored"] == 1  # refinement_failed pair is not counted as scored


def test_comparison_rejects_wrong_generation_order() -> None:
    baseline = _generation("relaxed", [_record("a", generation="relaxed")])
    relaxed = _generation("baseline", [_record("a")])
    with pytest.raises(stage.R7DockingSearchError):
        stage.build_baseline_successor_comparison(baseline, relaxed)


def test_generation_rejects_duplicate_rows_and_scored_failures() -> None:
    with pytest.raises(stage.R7DockingSearchError):
        _generation("baseline", [_record("a"), _record("a")])
    with pytest.raises(stage.R7DockingSearchError):
        stage.SearchPoseRecord(
            candidate_id="x",
            seed=1,
            rank=0,
            generation="baseline",
            search_status="search_failed",
            refinement_status="not_applied",
            score=0.0,
            score_status="scored",
            pre_coordinates_sha256=_SHA,
        )


def test_successor_score_is_never_inherited() -> None:
    baseline = _generation("baseline", [_record("a", score=-9.0)])
    relaxed = _generation(
        "relaxed",
        [_record("a", generation="relaxed", score=0.0, score_status="not_scored", refinement_status="refinement_deferred")],
    )
    comparison = stage.build_baseline_successor_comparison(baseline, relaxed)
    counts = comparison.counts
    assert counts["paired"] == 1
    assert counts["paired_scored"] == 0
    payload = comparison.payload()
    assert payload["contract"] == stage.COMPARISON_CONTRACT
    assert payload["pairs"][0]["status"] == "paired"


def test_cost_estimate_uses_p50_and_overhead() -> None:
    estimate = stage.SearchCostEstimate(
        measured_attempt_seconds=(1.0, 3.0, 2.0),
        planned_attempts=10,
        overhead_seconds=4.0,
    )
    assert estimate.p50_attempt_seconds == 2.0
    assert estimate.estimated_seconds == 24.0
    with pytest.raises(stage.R7DockingSearchError):
        stage.SearchCostEstimate(measured_attempt_seconds=(), planned_attempts=1)
