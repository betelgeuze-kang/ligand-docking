"""Independent adversarial tests for the Agent B Wave 3 scoring runner.

Everything here is synthetic: mock scorers, placeholder digests, no CASF input,
no real scorer instantiation, no real scoring.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from betelgeuze_engine_v2.docking.external_scorer_connector import (
    RealScorerCallBlockedError,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    ExternalScoringRunner,
    ScoringRunnerError,
    attempt_real_scorer_call,
)
from tests.unit.r7_sf_wave3_fixtures import (
    NOW,
    RecordingCancellingScorer,
    batch_for,
    four_candidates,
    make_approval,
    make_binding,
    make_mock_scorer,
    make_runner,
    shift_coordinates,
    synthetic_facts,
    wave3_context,
)


def _error_code(callable_):
    with pytest.raises(ScoringRunnerError) as captured:
        callable_()
    return captured.value.code


def _rows_by_candidate(result):
    return {row.candidate_id: row for row in result.rows}


def test_sf0_requires_explicit_approval_before_any_call():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    runner = make_runner(context, binding)
    scorer = make_mock_scorer(context, binding)

    assert _error_code(lambda: runner.run_sf0(None, batch, scorer=scorer, now=NOW)) == (
        "APPROVAL_REQUIRED"
    )
    assert runner.ledger.entries == ()
    assert runner.ledger.used_approvals == ()


def test_sf0_rejects_approval_from_the_wrong_scope():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-1")
    runner = make_runner(context, binding)
    scorer = make_mock_scorer(context, binding)

    assert _error_code(
        lambda: runner.run_sf0(approval, batch, scorer=scorer, now=NOW)
    ) == "APPROVAL_SCOPE_MISMATCH"
    assert runner.ledger.entries == ()


def test_sf0_rejects_expired_and_not_yet_valid_approvals():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    runner = make_runner(context, binding)
    scorer = make_mock_scorer(context, binding)

    expired = datetime(2026, 1, 2, 0, 0, 0, tzinfo=timezone.utc)
    too_early = datetime(2025, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    assert _error_code(
        lambda: runner.run_sf0(approval, batch, scorer=scorer, now=expired)
    ) == "APPROVAL_EXPIRED"
    assert _error_code(
        lambda: runner.run_sf0(approval, batch, scorer=scorer, now=too_early)
    ) == "APPROVAL_NOT_YET_VALID"
    assert runner.ledger.entries == ()


def test_sf0_rejects_tampered_approval_digest_at_construction():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)

    with pytest.raises(ScoringRunnerError) as captured:
        replace(approval, approval_digest_sha256="0" * 64)
    assert captured.value.code == "APPROVAL_DIGEST_MISMATCH"


def test_sf0_rejects_approval_after_candidate_set_changes():
    context = wave3_context()
    binding = make_binding(context)
    original_batch = batch_for(context)
    approval = make_approval(original_batch, binding)
    changed_candidates = tuple(
        replace(candidate, coordinates=shift_coordinates(dx=-5.0))
        for candidate in four_candidates(context)
    )
    changed_batch = batch_for(context, changed_candidates)
    runner = make_runner(context, binding)
    scorer = make_mock_scorer(context, binding)

    assert _error_code(
        lambda: runner.run_sf0(approval, changed_batch, scorer=scorer, now=NOW)
    ) == "APPROVAL_CANDIDATE_SET_MISMATCH"
    assert runner.ledger.entries == ()


def test_sf0_rejects_approval_bound_to_another_binding():
    context = wave3_context()
    binding = make_binding(context)
    other_binding = make_binding(context, backend_id="other-backend")
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    runner = make_runner(context, other_binding)
    scorer = make_mock_scorer(context, other_binding)

    assert _error_code(
        lambda: runner.run_sf0(approval, batch, scorer=scorer, now=NOW)
    ) == "APPROVAL_BINDING_MISMATCH"
    assert runner.ledger.entries == ()


def test_sf0_requires_an_injected_mock_scorer():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    runner = make_runner(context, binding)

    assert _error_code(
        lambda: runner.run_sf0(approval, batch, now=NOW)
    ) == "RUNNER_SCORER_REQUIRED"
    assert runner.ledger.entries == ()


def test_sf0_success_records_every_candidate_and_synthetic_only_receipts():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, max_calls=4)
    runner = make_runner(context, binding)
    scorer = make_mock_scorer(context, binding)

    result = runner.run_sf0(approval, batch, scorer=scorer, now=NOW)

    assert result.scope == "SF-0"
    assert result.authorization_status == "APPROVED_FOR_SYNTHETIC_MOCK_ONLY"
    assert result.real_scorer_call_approved is False
    assert result.real_scorer_call_count == 0
    assert result.requested_count == len(result.rows) == 4
    assert result.pass_count == 4
    assert result.score_failed_count == 0
    assert result.planned_count == 0
    assert result.call_attempted_count == 4
    assert result.real_scorer_call_count == 0
    rows = _rows_by_candidate(result)
    assert set(rows) == {candidate.candidate_id for candidate in four_candidates(context)}
    for row in rows.values():
        assert row.row_status == "PASS"
        assert row.score_status == "SCORED"
        assert row.stage == "SCORE"
        assert row.call_attempted is True
        assert row.real_scorer_called is False
        assert row.scorer_receipt_sha256 is not None
        assert row.call_ledger_id is not None
        assert row.score is not None and isinstance(row.score, float)
    assert len(runner.ledger.entries) == 4
    assert {entry.status for entry in runner.ledger.entries} == {"SUCCEEDED"}
    assert {entry.real_scorer_called for entry in runner.ledger.entries} == {False}
    consumed = runner.ledger.used_approvals
    assert len(consumed) == 1
    assert consumed[0].approval_id == approval.approval_id
    assert runner.ledger.is_consumed(approval.approval_digest_sha256) is True
    snapshot = runner.ledger.snapshot()
    assert len(snapshot["entries"]) == 4
    assert len(snapshot["snapshot_sha256"]) == 64
    payload = result.to_dict()
    assert payload["summary"]["real_scorer_called"] == 0
    assert payload["authorization_status"] == "APPROVED_FOR_SYNTHETIC_MOCK_ONLY"
    assert len(payload["result_sha256"]) == 64


def test_sf0_single_use_approval_cannot_be_replayed():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    runner = make_runner(context, binding)
    scorer = make_mock_scorer(context, binding)

    runner.run_sf0(approval, batch, scorer=scorer, now=NOW)
    entries_before = len(runner.ledger.entries)
    assert _error_code(
        lambda: runner.run_sf0(approval, batch, scorer=scorer, now=NOW)
    ) == "APPROVAL_REUSED"
    assert len(runner.ledger.entries) == entries_before
    assert len(runner.ledger.used_approvals) == 1


def test_sf0_cap_keeps_denominator_and_does_not_call_excess_candidates():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, max_calls=2)
    runner = make_runner(context, binding)
    scorer = make_mock_scorer(context, binding)

    result = runner.run_sf0(approval, batch, scorer=scorer, now=NOW)

    assert len(result.rows) == 4
    assert result.call_attempted_count == 2
    assert result.score_failed_count == 0
    assert result.not_run_count == 2
    assert result.cap_not_run_count == 2
    rows = _rows_by_candidate(result)
    capped = [row for row in rows.values() if row.stage == "CAP"]
    assert len(capped) == 2
    for row in capped:
        assert row.row_status == "NOT_RUN"
        assert row.score_status == "NOT_SCORED"
        assert row.error_code == "CALL_CAP_EXCEEDED"
        assert row.call_attempted is False
        assert row.call_ledger_id is None
        assert row.score is None
    assert len(runner.ledger.entries) == 2


def test_sf0_duplicate_pose_is_not_scored_twice():
    context = wave3_context()
    binding = make_binding(context)
    base = four_candidates(context)
    duplicate = replace(
        base[1],
        candidate_id="duplicate-of-original-1",
        coordinates=base[0].coordinates,
    )
    candidates = (base[0], duplicate, base[2], base[3])
    batch = batch_for(context, candidates)
    approval = make_approval(batch, binding, max_calls=4)
    runner = make_runner(context, binding)
    scorer = make_mock_scorer(context, binding)

    result = runner.run_sf0(approval, batch, scorer=scorer, now=NOW)

    assert len(result.rows) == 4
    rows = _rows_by_candidate(result)
    duplicate_row = rows["duplicate-of-original-1"]
    assert duplicate_row.row_status == "NOT_RUN"
    assert duplicate_row.score_status == "NOT_SCORED"
    assert duplicate_row.stage == "DUPLICATE"
    assert duplicate_row.error_code == "DUPLICATE_POSE"
    assert duplicate_row.call_attempted is False
    assert duplicate_row.call_ledger_id is None
    assert result.call_attempted_count == 3
    assert result.duplicate_count == 1
    assert len(runner.ledger.entries) == 3


def test_sf0_cancelled_scorer_call_is_accounted_without_a_score():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, max_calls=4)
    runner = make_runner(context, binding)
    scorer = RecordingCancellingScorer(context, binding, cancel_indices=(1,))

    result = runner.run_sf0(approval, batch, scorer=scorer, now=NOW)

    rows = _rows_by_candidate(result)
    cancelled = [row for row in rows.values() if row.error_code == "CALL_CANCELLED"]
    assert len(cancelled) == 1
    row = cancelled[0]
    assert row.row_status == "FAILED"
    assert row.score_status == "SCORE_FAILED"
    assert row.stage == "SCORE"
    assert row.call_attempted is True
    assert row.score is None
    assert result.pass_count == 3
    assert result.score_failed_count == 1
    assert result.call_attempted_count == 4
    assert result.real_scorer_call_count == 0
    entries = {entry.ledger_id: entry for entry in runner.ledger.entries}
    entry = entries[row.call_ledger_id]
    assert entry.status == "CANCELLED"
    assert entry.error_code == "CALL_CANCELLED"
    assert len(runner.ledger.entries) == 4


def test_sf1_prepares_calls_without_calling_any_scorer():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-1", max_calls=4)
    runner = make_runner(context, binding, facts=synthetic_facts(context))

    result = runner.prepare_sf1(approval, batch, now=NOW)

    assert result.scope == "SF-1"
    assert result.authorization_status == "PREPARATION_ONLY"
    assert result.real_scorer_call_approved is False
    assert result.real_scorer_call_count == 0
    assert result.call_entries == ()
    assert result.call_attempted_count == 0
    assert result.real_scorer_call_count == 0
    assert len(result.rows) == 4
    assert all(row.stage == "PLAN" for row in result.rows)
    assert all(row.row_status == "NOT_RUN" for row in result.rows)
    assert all(row.score_status == "NOT_SCORED" for row in result.rows)
    assert all(row.call_attempted is False for row in result.rows)
    assert all(row.real_scorer_called is False for row in result.rows)
    assert len(result.planned_requests) == 4
    for request in result.planned_requests:
        assert request.authorization_status == "NOT_APPROVED_FOR_REAL_CALL"
        assert request.real_scorer_call_approved is False
        assert request.call_attempted is False
        assert request.real_scorer_called is False
        assert len(request.request_sha256) == 64
        assert len(request.call_plan.call_plan_sha256) == 64
    assert runner.ledger.entries == ()
    assert runner.ledger.is_consumed(approval.approval_digest_sha256) is True
    with pytest.raises(RealScorerCallBlockedError):
        attempt_real_scorer_call(result.planned_requests[0])


def test_sf1_approval_cap_is_at_most_four_and_single_use():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval_five = make_approval(
        batch, binding, scope="SF-1", max_calls=5
    )
    runner = make_runner(context, binding, facts=synthetic_facts(context))
    assert _error_code(
        lambda: runner.prepare_sf1(approval_five, batch, now=NOW)
    ) == "APPROVAL_MAX_CALLS_INVALID"
    assert runner.ledger.entries == ()

    approval = make_approval(batch, binding, scope="SF-1", max_calls=4)
    runner.prepare_sf1(approval, batch, now=NOW)
    assert _error_code(
        lambda: runner.prepare_sf1(approval, batch, now=NOW)
    ) == "APPROVAL_REUSED"
    assert runner.ledger.entries == ()


def test_sf1_rejects_a_sf0_approval():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-0")
    runner = make_runner(context, binding, facts=synthetic_facts(context))

    assert _error_code(
        lambda: runner.prepare_sf1(approval, batch, now=NOW)
    ) == "APPROVAL_SCOPE_MISMATCH"
    assert runner.ledger.entries == ()


def test_runner_rejects_binding_from_another_target_context():
    context = wave3_context()
    other = wave3_context(target_id="2def")
    binding = make_binding(other)

    with pytest.raises(ScoringRunnerError) as captured:
        ExternalScoringRunner(context=context, binding=binding)
    assert captured.value.code == "SCORER_CONTEXT_MISMATCH"


def test_runner_rejects_batch_from_another_target_context():
    context = wave3_context()
    binding = make_binding(context)
    other = wave3_context(
        target_id="2def",
        receptor_system_sha256="7" * 64,
    )
    batch_other = batch_for(other)
    runner = make_runner(context, binding)
    approval = make_approval(batch_other, make_binding(other))

    assert _error_code(
        lambda: runner.run_sf0(
            approval,
            batch_other,
            scorer=make_mock_scorer(context, binding),
            now=NOW,
        )
    ) == "APPROVAL_TARGET_MISMATCH"
    assert runner.ledger.entries == ()


def test_candidate_coordinates_are_required_to_match_context_identity():
    context = wave3_context()
    binding = make_binding(context)
    candidates = list(four_candidates(context))
    candidates[0] = replace(
        candidates[0],
        topology_sha256="1" * 64,
    )
    batch = batch_for(context, tuple(candidates))
    approval = make_approval(batch, binding)
    runner = make_runner(context, binding)
    scorer = make_mock_scorer(context, binding)

    result = runner.run_sf0(approval, batch, scorer=scorer, now=NOW)

    rows = _rows_by_candidate(result)
    bad = rows["original-1"]
    assert bad.row_status == "FAILED"
    assert bad.score_status == "NOT_SCORED"
    assert bad.stage == "PREP"
    assert bad.error_code == "IDENTITY_MISMATCH"
    assert bad.call_attempted is False
    assert result.pass_count == 3
    assert result.call_attempted_count == 3
    assert len(result.rows) == 4
    assert len(runner.ledger.entries) == 3
