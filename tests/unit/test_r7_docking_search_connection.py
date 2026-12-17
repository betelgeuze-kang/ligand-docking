"""Wave 6 MAIN: R7-1C product search connection (dry-run + mapping)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import pytest

from betelgeuze_engine_v2.docking.r7_docking_search_connection import (
    DRY_RUN_BLOCKED,
    DRY_RUN_READY,
    ProductSearchConnection,
    ProductSearchPlan,
    R7DockingSearchConnectionError,
    dry_run_product_search,
    execute_product_search,
    generation_from_pipeline_result,
    internal_evaluator_upper_bound,
    selected_successors,
)
from betelgeuze_engine_v2.docking.r7_docking_search_stage import (
    R7SearchNotApprovedError,
    SearchApproval,
    SearchPoseRecord,
    build_baseline_successor_comparison,
)

REQ = "a" * 64
REQ2 = "b" * 64
ENG = "c" * 64


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _plan(**overrides):
    defaults = dict(
        target_id="1gpk",
        generation="baseline",
        request_sha256=REQ,
        engine_identity_sha256=ENG,
        candidate_ids=("cand_a", "cand_b"),
        seeds=(0,),
        max_attempts=2,
    )
    defaults.update(overrides)
    return ProductSearchPlan(**defaults)


def _approval(**overrides):
    defaults = dict(
        approval_sha256="d" * 64,
        request_sha256=REQ,
        max_attempts=2,
        wall_clock_limit_s=300.0,
    )
    defaults.update(overrides)
    return SearchApproval(**defaults)


def _record(candidate_id="cand_a", seed=0, rank=0, **overrides):
    defaults = dict(
        candidate_id=candidate_id,
        seed=seed,
        rank=rank,
        generation="baseline",
        search_status="success",
        refinement_status="not_applied",
        score=-10.0,
        score_status="scored",
        pre_coordinates_sha256=_sha(f"{candidate_id}:{seed}:{rank}"),
        post_coordinates_sha256=None,
    )
    defaults.update(overrides)
    return SearchPoseRecord(**defaults)


# --- plan -----------------------------------------------------------------


def test_plan_validates_and_hashes():
    plan = _plan()
    assert plan.planned_attempts == 2
    assert plan.planned_keys == frozenset({("cand_a", 0), ("cand_b", 0)})
    payload = plan.payload()
    assert payload["contract"] == "r7-1c-product-search-connection/1.0.0"
    assert len(plan.payload_sha256) == 64
    assert json.loads(json.dumps(payload))["candidate_ids"] == ["cand_a", "cand_b"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"candidate_ids": ()},
        {"candidate_ids": ("cand_a", "cand_a")},
        {"seeds": ()},
        {"seeds": (-1, 1)},
        {"seeds": (0, 0)},
        {"max_attempts": 1},
        {"generation": "other"},
        {"target_id": ""},
        {"request_sha256": "short"},
        {"engine_identity_sha256": "sha256:zz"},
    ],
)
def test_plan_rejects_invalid(overrides):
    with pytest.raises(R7DockingSearchConnectionError):
        _plan(**overrides)


# --- dry-run --------------------------------------------------------------


def test_dry_run_ready_and_never_calls_runner():
    called = []

    def runner(plan):
        called.append(plan)
        raise AssertionError("dry-run must not call runner")

    plan = _plan()
    report = dry_run_product_search(
        plan,
        runner=runner,
        expected_engine_identity_sha256=ENG,
        approval=_approval(),
    )
    assert report.status == DRY_RUN_READY
    assert report.ready and report.evaluator_calls == 0
    assert report.planned_attempts == 2
    assert report.approval_supplied
    assert called == []
    assert json.loads(json.dumps(report.payload()))["status"] == DRY_RUN_READY


def test_dry_run_blocked_reasons():
    plan = _plan()
    report = dry_run_product_search(plan, runner=None)
    assert report.status == DRY_RUN_BLOCKED
    assert "runner_not_callable" in report.reasons
    report = dry_run_product_search(
        plan,
        runner=lambda p: (),
        expected_engine_identity_sha256="e" * 64,
    )
    assert "engine_identity_mismatch" in report.reasons
    report = dry_run_product_search(
        plan,
        runner=lambda p: (),
        approval=_approval(request_sha256=REQ2),
    )
    assert "approval_request_mismatch" in report.reasons
    report = dry_run_product_search(
        plan,
        runner=lambda p: (),
        approval=_approval(max_attempts=1),
    )
    assert "approval_attempt_budget_insufficient" in report.reasons


def test_connection_wrapper():
    plan = _plan()
    conn = ProductSearchConnection(
        plan=plan,
        runner=lambda p: (_record("cand_a"), _record("cand_b")),
        expected_engine_identity_sha256=ENG,
    )
    assert conn.dry_run().ready
    generation = conn.execute(_approval())
    assert len(generation.rows) == 2
    bad = ProductSearchConnection(
        plan=plan,
        runner=lambda p: (),
        expected_engine_identity_sha256="e" * 64,
    )
    assert bad.dry_run().status == DRY_RUN_BLOCKED
    with pytest.raises(R7DockingSearchConnectionError):
        bad.execute(_approval())


# --- execute --------------------------------------------------------------


def test_execute_requires_approval_and_does_not_call_runner():
    called = []

    def runner(plan):
        called.append(plan)
        return ()

    with pytest.raises(R7SearchNotApprovedError):
        execute_product_search(_plan(), runner=runner, approval=None)
    assert called == []


def test_execute_rejects_mismatched_approval():
    with pytest.raises(R7DockingSearchConnectionError):
        execute_product_search(
            _plan(), runner=lambda p: (), approval=_approval(request_sha256=REQ2)
        )
    with pytest.raises(R7DockingSearchConnectionError):
        execute_product_search(
            _plan(), runner=lambda p: (), approval=_approval(max_attempts=1)
        )


def test_execute_accepts_complete_denominator():
    plan = _plan(seeds=(0, 1), max_attempts=4)
    rows = tuple(
        _record(candidate, seed, rank=0)
        for candidate in ("cand_a", "cand_b")
        for seed in (0, 1)
    )
    generation = execute_product_search(
        plan, runner=lambda p: rows, approval=_approval(max_attempts=4)
    )
    assert generation.generation == "baseline"
    assert len(generation.rows) == 4
    assert generation.rows[0].seed in (0, 1)


def test_execute_rejects_dropped_or_extra_rows():
    plan = _plan()
    with pytest.raises(R7DockingSearchConnectionError, match="dropped"):
        execute_product_search(
            plan, runner=lambda p: (_record("cand_a"),), approval=_approval()
        )
    extra = tuple(
        _record(candidate)
        for candidate in ("cand_a", "cand_b", "cand_c")
    )
    with pytest.raises(R7DockingSearchConnectionError, match="outside"):
        execute_product_search(plan, runner=lambda p: extra, approval=_approval())
    wrong_gen = (
        _record("cand_a", generation="relaxed"),
        _record("cand_b"),
    )
    with pytest.raises(R7DockingSearchConnectionError):
        execute_product_search(plan, runner=lambda p: wrong_gen, approval=_approval())


# --- pipeline result mapping ---------------------------------------------


@dataclass
class _Proposal:
    seed: int
    coordinate_fingerprint_sha256: str


@dataclass
class _Row:
    candidate_id: str
    proposal_index: int
    status: str = "success"
    score: float | None = -9.5
    refined: bool = False
    proposal: _Proposal | None = None
    selection_eligible: bool = False
    result_proposal_fingerprint_sha256: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.status == "success" and self.score is not None and self.proposal is not None


@dataclass
class _SearchResult:
    rows: tuple
    top_rows: tuple = ()


@dataclass
class _Result:
    search: _SearchResult = field(default_factory=lambda: _SearchResult(()))

    @property
    def guided_search_result(self):
        return _Result._Guided(self.search)

    class _Guided:
        def __init__(self, search):
            self.authenticated_search_result = _Result._Auth(search)

    class _Auth:
        def __init__(self, search):
            self.search_result = search


def _row(candidate="cand_a", index=0, **overrides):
    defaults = dict(
        proposal=_Proposal(seed=0, coordinate_fingerprint_sha256=_sha(candidate + str(index))),
        result_proposal_fingerprint_sha256=_sha("fp" + candidate + str(index)),
        selection_eligible=True,
    )
    defaults.update(overrides)
    return _Row(candidate_id=candidate, proposal_index=index, **defaults)


def _result(rows, top_rows=()):
    return _Result(search=_SearchResult(tuple(rows), tuple(top_rows)))


def test_mapping_unrefined_scored_row():
    row = _row("cand_a", 0)
    generation = generation_from_pipeline_result(
        _result([row]),
        generation="baseline",
        request_sha256=REQ,
        engine_identity_sha256=ENG,
    )
    record = generation.rows[0]
    assert record.candidate_id == "cand_a"
    assert record.search_status == "success"
    assert record.refinement_status == "not_applied"
    assert record.score_status == "scored"
    assert record.score == -9.5
    assert record.pre_coordinates_sha256 == row.proposal.coordinate_fingerprint_sha256
    assert record.post_coordinates_sha256 is None


def test_mapping_failed_row_preserves_denominator():
    failed = _Row(
        candidate_id="cand_b",
        proposal_index=1,
        status="failure",
        score=None,
        proposal=None,
    )
    generation = generation_from_pipeline_result(
        _result([_row("cand_a", 0), failed]),
        generation="baseline",
        request_sha256=REQ,
        engine_identity_sha256=ENG,
    )
    record = generation.rows[1]
    assert record.search_status == "search_failed"
    assert record.score_status == "not_scored"
    assert record.pre_coordinates_sha256 is None
    assert record.post_coordinates_sha256 is None
    assert len(generation.rows) == 2


def test_mapping_refined_row_needs_pre_digest():
    refined = _row("cand_a", 0, refined=True)
    with pytest.raises(R7DockingSearchConnectionError, match="pre-refinement"):
        generation_from_pipeline_result(
            _result([refined]),
            generation="baseline",
            request_sha256=REQ,
            engine_identity_sha256=ENG,
        )
    pre = _sha("before")
    generation = generation_from_pipeline_result(
        _result([refined]),
        generation="baseline",
        request_sha256=REQ,
        engine_identity_sha256=ENG,
        pre_coordinate_resolver=lambda row: pre,
    )
    record = generation.rows[0]
    assert record.refinement_status == "applied"
    assert record.pre_coordinates_sha256 == pre
    assert record.post_coordinates_sha256 == refined.proposal.coordinate_fingerprint_sha256


def test_mapping_multi_seed_failure_row_requires_attribution():
    failed = _Row(
        candidate_id="cand_b",
        proposal_index=1,
        status="failure",
        score=None,
        proposal=None,
    )
    with pytest.raises(R7DockingSearchConnectionError, match="seed attribution"):
        generation_from_pipeline_result(
            _result([failed]),
            generation="baseline",
            request_sha256=REQ,
            engine_identity_sha256=ENG,
            seeds=(0, 1),
        )


def test_mapping_selected_successors_are_carriers():
    row = _row("cand_a", 0)
    result = _result([row], top_rows=(row,))
    carriers = selected_successors(result)
    assert len(carriers) == 1
    carrier = carriers[0]
    assert carrier.candidate_id == "cand_a"
    assert carrier.proposal_index == 0
    assert carrier.coordinate_sha256 == row.proposal.coordinate_fingerprint_sha256
    assert carrier.score_status == "scored"
    assert "score" not in carrier.payload()


def test_comparison_preserves_failed_rows():
    base = generation_from_pipeline_result(
        _result([_row("cand_a", 0)]),
        generation="baseline",
        request_sha256=REQ,
        engine_identity_sha256=ENG,
    )
    failed = _Row(
        candidate_id="cand_b",
        proposal_index=1,
        status="failure",
        score=None,
        proposal=None,
    )
    relaxed = generation_from_pipeline_result(
        _result([_row("cand_a", 0), failed]),
        generation="relaxed",
        request_sha256=REQ,
        engine_identity_sha256=ENG,
    )
    comparison = build_baseline_successor_comparison(base, relaxed)
    counts = comparison.counts
    assert counts["total"] == 2
    assert counts["paired"] == 1
    assert counts["search_failed"] == 1
    assert counts["baseline_rows"] == 1
    assert counts["relaxed_rows"] == 2


def test_evaluator_upper_bound():
    bound = internal_evaluator_upper_bound(_plan(), scorer_calls_per_attempt=3)
    assert bound.evaluator_calls_upper_bound == 6
    assert bound.payload()["evaluator_calls_upper_bound"] == 6
    with pytest.raises(R7DockingSearchConnectionError):
        internal_evaluator_upper_bound(_plan(), scorer_calls_per_attempt=0)
