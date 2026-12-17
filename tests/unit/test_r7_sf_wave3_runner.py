"""Wave 3 tests for SF-0 synthetic scoring and SF-1 preparation-only runner output."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from betelgeuze_engine_v2.docking.external_pose_adapter import ORIGINAL_POSE, SUCCESSOR
from betelgeuze_engine_v2.docking.external_scorer_connector import (
    BACKEND_IDENTITY_MISMATCH,
    CONTEXT_MISMATCH,
    REAL_SCORER_INTERFACE_MISMATCH,
    ExternalScorerConnectorError,
    RealScorerCallBlockedError,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    CALL_CAP_EXCEEDED,
    FAILED,
    NOT_RUN,
    NOT_SCORED,
    NON_FINITE_SCORE,
    PASS,
    SCORED,
    SCORE_FAILED,
    SCORER_CONTRACT_VIOLATION,
    SCORER_RAISED,
    ExternalScorerSeamError,
    build_external_scoring_batch,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_BACKEND_MISMATCH,
    APPROVAL_BINDING_MISMATCH,
    APPROVAL_CANDIDATE_SET_MISMATCH,
    APPROVAL_CONFIG_MISMATCH,
    APPROVAL_CONTEXT_MISMATCH,
    APPROVAL_DIGEST_MISMATCH,
    APPROVAL_EXPIRED,
    APPROVAL_INVALID,
    APPROVAL_MAX_CALLS_INVALID,
    APPROVAL_NOT_YET_VALID,
    APPROVAL_REQUIRED,
    APPROVAL_REUSED,
    APPROVAL_SCOPE_MISMATCH,
    APPROVAL_SOURCE_MISMATCH,
    APPROVAL_TARGET_MISMATCH,
    DUPLICATE_POSE,
    RUNNER_SCORER_REQUIRED,
    STAGE_CAP,
    STAGE_DUPLICATE,
    STAGE_PLAN,
    STAGE_PREP,
    STAGE_SCORE,
    ScoringRunnerError,
    attempt_real_scorer_call,
    verify_scoring_run_approval,
)

from tests.unit.r7_sf_fixtures import SHA_A, SHA_C, pose_input
from tests.unit.r7_sf_wave3_fixtures import (
    EXPIRES_AT_UTC,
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


def _replaced(approval, **changes):
    return replace(approval, approval_digest_sha256=None, **changes)


def _duplicate_cap_candidates(context):
    return (
        pose_input(
            context,
            candidate_id="first",
            proposal_index=0,
            coordinates=shift_coordinates(dx=0.0),
        ),
        pose_input(
            context,
            candidate_id="duplicate-of-first",
            proposal_index=1,
            coordinates=shift_coordinates(dx=0.0),
        ),
        pose_input(
            context,
            candidate_id="second",
            proposal_index=2,
            coordinates=shift_coordinates(dx=0.5),
        ),
        pose_input(
            context,
            candidate_id="capped-third",
            proposal_index=3,
            coordinates=shift_coordinates(dx=1.0),
        ),
    )


def test_sf0_missing_or_invalid_approval_is_refused_without_calls() -> None:
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    mock = make_mock_scorer(context, binding)
    runner = make_runner(context, binding)

    with pytest.raises(ScoringRunnerError) as exc:
        runner.run_sf0(None, batch, scorer=mock, now=NOW)
    assert exc.value.code == APPROVAL_REQUIRED

    with pytest.raises(ScoringRunnerError) as exc:
        runner.run_sf0(object(), batch, scorer=mock, now=NOW)
    assert exc.value.code == APPROVAL_INVALID

    assert mock.call_count == 0
    assert runner.ledger.used_approvals == ()
    assert runner.ledger.entries == ()


def test_scf1_approval_is_rejected_by_sf0_without_consumption() -> None:
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    mock = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, facts=synthetic_facts(context))
    approval = make_approval(batch, binding, scope="SF-1", max_calls=4)

    with pytest.raises(ScoringRunnerError) as exc:
        runner.run_sf0(approval, batch, scorer=mock, now=NOW)
    assert exc.value.code == APPROVAL_SCOPE_MISMATCH
    assert mock.call_count == 0
    assert runner.ledger.used_approvals == ()
    assert runner.ledger.entries == ()


def test_approval_verification_binds_every_boundary_field() -> None:
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-0", max_calls=4)

    checked = verify_scoring_run_approval(
        approval,
        batch=batch,
        context=context,
        binding=binding,
        expected_scope="SF-0",
        now=NOW,
    )
    assert checked is approval

    cases = (
        ({"target_id": "2xyz"}, APPROVAL_TARGET_MISMATCH),
        ({"candidate_set_sha256": SHA_C}, APPROVAL_CANDIDATE_SET_MISMATCH),
        ({"context_fingerprint_sha256": SHA_C}, APPROVAL_CONTEXT_MISMATCH),
        ({"binding_sha256": SHA_C}, APPROVAL_BINDING_MISMATCH),
        ({"backend_id": "another-backend"}, APPROVAL_BACKEND_MISMATCH),
        ({"implementation_source_sha256": SHA_C}, APPROVAL_SOURCE_MISMATCH),
        ({"scorer_config_fingerprint_sha256": SHA_C}, APPROVAL_CONFIG_MISMATCH),
    )
    for changes, expected_code in cases:
        with pytest.raises(ScoringRunnerError) as exc:
            verify_scoring_run_approval(
                _replaced(approval, **changes),
                batch=batch,
                context=context,
                binding=binding,
                expected_scope="SF-0",
                now=NOW,
            )
        assert exc.value.code == expected_code, changes

    with pytest.raises(ScoringRunnerError) as exc:
        verify_scoring_run_approval(
            approval,
            batch=batch,
            context=context,
            binding=binding,
            expected_scope="SF-1",
            now=NOW,
        )
    assert exc.value.code == APPROVAL_SCOPE_MISMATCH

    sf1_too_many = _replaced(approval, scope="SF-1", max_calls=5)
    with pytest.raises(ScoringRunnerError) as exc:
        verify_scoring_run_approval(
            sf1_too_many,
            batch=batch,
            context=context,
            binding=binding,
            expected_scope="SF-1",
            now=NOW,
        )
    assert exc.value.code == APPROVAL_MAX_CALLS_INVALID

    expired_now = datetime(2026, 1, 2, 0, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(ScoringRunnerError) as exc:
        verify_scoring_run_approval(
            approval,
            batch=batch,
            context=context,
            binding=binding,
            expected_scope="SF-0",
            now=expired_now,
        )
    assert exc.value.code == APPROVAL_EXPIRED

    early_now = datetime(2025, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    with pytest.raises(ScoringRunnerError) as exc:
        verify_scoring_run_approval(
            approval,
            batch=batch,
            context=context,
            binding=binding,
            expected_scope="SF-0",
            now=early_now,
        )
    assert exc.value.code == APPROVAL_NOT_YET_VALID

    tampered = copy.copy(approval)
    object.__setattr__(tampered, "approval_digest_sha256", "0" * 64)
    with pytest.raises(ScoringRunnerError) as exc:
        verify_scoring_run_approval(
            tampered,
            batch=batch,
            context=context,
            binding=binding,
            expected_scope="SF-0",
            now=NOW,
        )
    assert exc.value.code == APPROVAL_DIGEST_MISMATCH


def test_sf0_independent_scoring_of_original_and_successor_rows() -> None:
    context = wave3_context()
    binding = make_binding(context)
    candidates = four_candidates(context)
    batch = batch_for(context, candidates)
    approval = make_approval(batch, binding, scope="SF-0", max_calls=4)
    mock = make_mock_scorer(context, binding)
    runner = make_runner(context, binding)

    result = runner.run_sf0(approval, batch, scorer=mock, now=NOW)

    assert result.scope == "SF-0"
    assert result.authorization_status == "APPROVED_FOR_SYNTHETIC_MOCK_ONLY"
    assert result.real_scorer_call_approved is False
    assert result.real_scorer_call_count == 0
    assert result.summary()["requested"] == 4
    assert result.summary()["scored"] == 4
    assert result.summary()["call_attempted"] == 4
    assert result.summary()["denominator_preserved"] is True
    assert result.summary()["real_scorer_called"] == 0
    assert result.planned_requests == ()
    assert [row.candidate_id for row in result.rows] == [
        candidate.candidate_id for candidate in candidates
    ]
    assert [row.source_kind for row in result.rows] == [
        ORIGINAL_POSE,
        ORIGINAL_POSE,
        SUCCESSOR,
        SUCCESSOR,
    ]
    for row in result.rows:
        assert row.row_status == PASS
        assert row.score_status == SCORED
        assert row.stage == STAGE_SCORE
        assert row.call_attempted is True
        assert row.real_scorer_called is False
        assert row.score is not None
        assert row.score_binary64_hex is not None
        assert row.error_code is None
        payload = row.to_dict()
        assert "original_score" not in payload
        assert "parent_score" not in payload
        assert "inherited_score" not in payload

    assert len(result.call_entries) == 4
    assert all(entry.status == "SUCCEEDED" for entry in result.call_entries)
    assert all(entry.call_attempted is True for entry in result.call_entries)
    assert len({row.call_ledger_id for row in result.rows}) == 4
    assert len(runner.ledger.used_approvals) == 1
    assert runner.ledger.used_approvals[0].approval_digest_sha256 == (
        approval.approval_digest_sha256
    )
    assert mock.call_count == 4
    assert result.to_dict()["real_scorer_call_count"] == 0

    with pytest.raises(ScoringRunnerError) as exc:
        runner.run_sf0(approval, batch, scorer=mock, now=NOW)
    assert exc.value.code == APPROVAL_REUSED
    assert mock.call_count == 4
    assert len(runner.ledger.entries) == 4


def test_sf0_requires_a_valid_injected_seam_and_backend_identity() -> None:
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-0", max_calls=4)

    runner_without_scorer = make_runner(context, binding)
    with pytest.raises(ScoringRunnerError) as exc:
        runner_without_scorer.run_sf0(approval, batch, now=NOW)
    assert exc.value.code == RUNNER_SCORER_REQUIRED
    assert runner_without_scorer.ledger.used_approvals == ()

    runner = make_runner(context, binding)
    with pytest.raises(ExternalScorerSeamError) as exc:
        runner.run_sf0(approval, batch, scorer=object(), now=NOW)
    assert exc.value.code == SCORER_CONTRACT_VIOLATION
    assert runner.ledger.used_approvals == ()

    wrong_backend = make_mock_scorer(context, binding, backend_id="other-backend")
    with pytest.raises(ExternalScorerConnectorError) as exc:
        runner.run_sf0(approval, batch, scorer=wrong_backend, now=NOW)
    assert exc.value.code == BACKEND_IDENTITY_MISMATCH
    assert runner.ledger.used_approvals == ()
    assert wrong_backend.call_count == 0


def test_sf0_scores_failures_preserve_denominator_and_ledger_entries() -> None:
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-0", max_calls=4)
    mock = make_mock_scorer(
        context,
        binding,
        fail_proposal_indices=frozenset({0}),
        nonfinite_proposal_indices=frozenset({1}),
        violation_proposal_indices=frozenset({2}),
    )
    runner = make_runner(context, binding)

    result = runner.run_sf0(approval, batch, scorer=mock, now=NOW)

    summary = result.summary()
    assert summary["requested"] == 4
    assert summary["pass"] == 1
    assert summary["failed"] == 3
    assert summary["not_run"] == 0
    assert summary["scored"] == 1
    assert summary["score_failed"] == 3
    assert summary["call_attempted"] == 4
    assert summary["denominator_preserved"] is True
    assert summary["failure_reasons"] == {
        f"FAILED:{STAGE_SCORE}:{SCORER_RAISED}": 1,
        f"FAILED:{STAGE_SCORE}:{NON_FINITE_SCORE}": 1,
        f"FAILED:{STAGE_SCORE}:{SCORER_CONTRACT_VIOLATION}": 1,
    }

    assert [row.row_status for row in result.rows] == [FAILED, FAILED, FAILED, PASS]
    assert [row.score_status for row in result.rows] == [
        SCORE_FAILED,
        SCORE_FAILED,
        SCORE_FAILED,
        SCORED,
    ]
    assert result.rows[0].error_code == SCORER_RAISED
    assert result.rows[1].error_code == NON_FINITE_SCORE
    assert result.rows[2].error_code == SCORER_CONTRACT_VIOLATION
    assert [entry.status for entry in result.call_entries] == [
        "FAILED",
        "FAILED",
        "FAILED",
        "SUCCEEDED",
    ]
    assert mock.call_count == 4


def test_sf0_cancellation_is_recorded_as_cancelled_not_dropped() -> None:
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context, four_candidates(context)[:2])
    approval = make_approval(batch, binding, scope="SF-0", max_calls=2)
    scorer = RecordingCancellingScorer(context, binding, cancel_indices={1})
    runner = make_runner(context, binding)

    result = runner.run_sf0(approval, batch, scorer=scorer, now=NOW)
    summary = result.summary()

    assert summary["requested"] == 2
    assert summary["pass"] == 1
    assert summary["score_failed"] == 1
    assert summary["failed"] == 1
    assert summary["not_run"] == 0
    assert summary["call_attempted"] == 2
    assert [row.row_status for row in result.rows] == [PASS, FAILED]
    assert result.rows[0].score == -1.25
    assert result.rows[1].error_code == "CALL_CANCELLED"
    assert [entry.status for entry in result.call_entries] == [
        "SUCCEEDED",
        "CANCELLED",
    ]
    assert result.call_entries[1].error_code == "CALL_CANCELLED"
    assert result.call_entries[1].error_message
    assert scorer.calls == [0, 1]


def test_sf0_duplicate_and_call_cap_are_accounted_without_hiding_rows() -> None:
    context = wave3_context()
    binding = make_binding(context)
    candidates = _duplicate_cap_candidates(context)
    batch = batch_for(context, candidates)
    approval = make_approval(batch, binding, scope="SF-0", max_calls=2)
    mock = make_mock_scorer(context, binding)
    runner = make_runner(context, binding)

    result = runner.run_sf0(approval, batch, scorer=mock, now=NOW)
    summary = result.summary()

    assert summary["requested"] == 4
    assert summary["pass"] == 2
    assert summary["not_run"] == 2
    assert summary["scored"] == 2
    assert summary["not_scored"] == 2
    assert summary["call_attempted"] == 2
    assert summary["duplicate"] == 1
    assert summary["cap_not_run"] == 1
    assert summary["denominator_preserved"] is True
    assert [row.row_status for row in result.rows] == [
        PASS,
        NOT_RUN,
        PASS,
        NOT_RUN,
    ]
    assert result.rows[1].stage == STAGE_DUPLICATE
    assert result.rows[1].error_code == DUPLICATE_POSE
    assert result.rows[3].stage == STAGE_CAP
    assert result.rows[3].error_code == CALL_CAP_EXCEEDED
    assert result.rows[1].call_attempted is False
    assert result.rows[3].call_attempted is False
    assert mock.call_count == 2
    assert len(result.call_entries) == 2


def test_sf0_preparation_failure_still_consumes_single_use_approval() -> None:
    context = wave3_context()
    binding = make_binding(context)
    broken = pose_input(
        context,
        candidate_id="broken-bond-length",
        proposal_index=0,
        coordinates=(
            (0.0, 0.0, 0.0),
            (5.0, 0.0, 0.0),
            (2.0, 1.0, 0.0),
            (2.0, 0.0, 1.0),
            (0.0, 1.0, 0.0),
            (0.0, 0.0, 1.0),
        ),
    )
    batch = build_external_scoring_batch(context, (broken,))
    approval = make_approval(batch, binding, scope="SF-0", max_calls=1)
    mock = make_mock_scorer(context, binding)
    runner = make_runner(context, binding)

    result = runner.run_sf0(approval, batch, scorer=mock, now=NOW)

    assert result.summary()["requested"] == 1
    assert result.summary()["failed"] == 1
    assert result.summary()["not_scored"] == 1
    assert result.summary()["call_attempted"] == 0
    assert result.rows[0].row_status == FAILED
    assert result.rows[0].stage == STAGE_PREP
    assert result.rows[0].score_status == NOT_SCORED
    assert result.rows[0].call_attempted is False
    assert result.rows[0].error_code
    assert mock.call_count == 0
    assert result.call_entries == ()
    assert len(runner.ledger.used_approvals) == 1

    with pytest.raises(ScoringRunnerError) as exc:
        runner.run_sf0(approval, batch, scorer=mock, now=NOW)
    assert exc.value.code == APPROVAL_REUSED


def test_sf1_prepares_four_blocked_requests_without_any_call() -> None:
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    facts = synthetic_facts(context)
    approval = make_approval(batch, binding, scope="SF-1", max_calls=4)
    runner = make_runner(context, binding, facts=facts)

    result = runner.prepare_sf1(approval, batch, now=NOW)
    summary = result.summary()

    assert result.scope == "SF-1"
    assert result.authorization_status == "PREPARATION_ONLY"
    assert result.real_scorer_call_approved is False
    assert result.real_scorer_call_count == 0
    assert summary["requested"] == 4
    assert summary["pass"] == 0
    assert summary["failed"] == 0
    assert summary["not_run"] == 4
    assert summary["scored"] == 0
    assert summary["not_scored"] == 4
    assert summary["planned"] == 4
    assert summary["call_attempted"] == 0
    assert summary["real_scorer_called"] == 0
    assert summary["denominator_preserved"] is True
    assert summary["failure_reasons"] == {}
    assert result.call_entries == ()
    assert runner.ledger.entries == ()
    assert len(result.planned_requests) == 4
    assert [row.stage for row in result.rows] == [STAGE_PLAN] * 4
    assert [row.row_status for row in result.rows] == [NOT_RUN] * 4
    assert [row.score_status for row in result.rows] == [NOT_SCORED] * 4
    for row, request in zip(result.rows, result.planned_requests):
        assert row.candidate_id == request.candidate_id
        assert row.call_attempted is False
        assert row.real_scorer_called is False
        assert row.score is None
        assert row.call_plan_sha256 == request.call_plan.call_plan_sha256
        assert request.approval_digest_sha256 == approval.approval_digest_sha256
        assert request.authorization_status == "NOT_APPROVED_FOR_REAL_CALL"
        assert request.real_scorer_call_approved is False
        assert request.call_attempted is False
        assert request.real_scorer_called is False
        assert request.call_plan.real_scorer_call_approved is False
        assert request.call_plan.proposal_fingerprint_sha256 == (
            request.proposal.fingerprint_sha256
        )
        assert request.backend_id == binding.backend_id
        payload = request.to_dict()
        assert payload["call_attempted"] is False
        assert payload["real_scorer_called"] is False
        assert payload["authorization_status"] == "NOT_APPROVED_FOR_REAL_CALL"

    assert [request.source_kind for request in result.planned_requests] == [
        ORIGINAL_POSE,
        ORIGINAL_POSE,
        SUCCESSOR,
        SUCCESSOR,
    ]
    assert len(runner.ledger.used_approvals) == 1
    assert runner.ledger.used_approvals[0].approval_digest_sha256 == (
        approval.approval_digest_sha256
    )

    request = result.planned_requests[0]
    with pytest.raises(RealScorerCallBlockedError) as exc:
        attempt_real_scorer_call(request)
    assert exc.value.code == "REAL_SCORER_CALL_BLOCKED"
    assert exc.value.call_attempted is False
    assert exc.value.real_scorer_called is False
    assert exc.value.call_plan_sha256 == request.call_plan.call_plan_sha256
    assert runner.ledger.entries == ()
    assert result.call_entries == ()

    with pytest.raises(ScoringRunnerError) as exc:
        runner.prepare_sf1(approval, batch, now=NOW)
    assert exc.value.code == APPROVAL_REUSED
    assert runner.ledger.entries == ()


def test_sf1_duplicate_and_cap_policy_plan_only_eligible_requests() -> None:
    context = wave3_context()
    binding = make_binding(context)
    candidates = _duplicate_cap_candidates(context)
    batch = batch_for(context, candidates)
    approval = make_approval(batch, binding, scope="SF-1", max_calls=2)
    runner = make_runner(context, binding, facts=synthetic_facts(context))

    result = runner.prepare_sf1(approval, batch, now=NOW)
    summary = result.summary()

    assert summary["requested"] == 4
    assert summary["planned"] == 2
    assert summary["duplicate"] == 1
    assert summary["cap_not_run"] == 1
    assert summary["call_attempted"] == 0
    assert summary["denominator_preserved"] is True
    assert [row.stage for row in result.rows] == [
        STAGE_PLAN,
        STAGE_DUPLICATE,
        STAGE_PLAN,
        STAGE_CAP,
    ]
    assert [row.row_status for row in result.rows] == [
        NOT_RUN,
        NOT_RUN,
        NOT_RUN,
        NOT_RUN,
    ]
    assert result.rows[1].error_code == DUPLICATE_POSE
    assert result.rows[3].error_code == CALL_CAP_EXCEEDED
    assert [request.candidate_id for request in result.planned_requests] == [
        "first",
        "second",
    ]
    assert len(result.call_entries) == 0


def test_runner_rejects_incompatible_facts_or_foreign_context_binding() -> None:
    context = wave3_context()
    binding = make_binding(context)
    bad_facts = replace(
        synthetic_facts(context), score_parameters=("self", "proposal", "context")
    )
    with pytest.raises(ExternalScorerConnectorError) as exc:
        make_runner(context, binding, facts=bad_facts)
    assert exc.value.code == REAL_SCORER_INTERFACE_MISMATCH

    other_context = wave3_context(target_id="2xyz")
    other_binding = make_binding(other_context)
    with pytest.raises(ScoringRunnerError) as exc:
        make_runner(context, other_binding)
    assert exc.value.code == CONTEXT_MISMATCH

    # Sanity: a matching synthetic context/binding/facts still constructs.
    assert make_runner(context, binding, facts=synthetic_facts(context)) is not None


def test_approval_source_and_context_change_blocks_sf1_run() -> None:
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-1", max_calls=4)
    runner = make_runner(context, binding, facts=synthetic_facts(context))

    wrong_backend = _replaced(
        approval, backend_id="other-backend", approval_id="wrong-backend"
    )
    with pytest.raises(ScoringRunnerError) as exc:
        runner.prepare_sf1(wrong_backend, batch, now=NOW)
    assert exc.value.code == APPROVAL_BACKEND_MISMATCH
    assert runner.ledger.used_approvals == ()

    # Expiry and the context fingerprint are both checked for the dry-run path too.
    expired = _replaced(
        approval,
        expires_at_utc="2025-01-01T00:00:00Z",
        issued_at_utc="2024-12-31T00:00:00Z",
        approval_id="expired",
    )
    with pytest.raises(ScoringRunnerError) as exc:
        runner.prepare_sf1(expired, batch, now=NOW)
    assert exc.value.code == APPROVAL_EXPIRED
    assert runner.ledger.used_approvals == ()

    wrong_context = _replaced(
        approval, context_fingerprint_sha256=SHA_C, approval_id="wrong-context"
    )
    with pytest.raises(ScoringRunnerError) as exc:
        runner.prepare_sf1(wrong_context, batch, now=NOW)
    assert exc.value.code == APPROVAL_CONTEXT_MISMATCH
    assert runner.ledger.used_approvals == ()

    # The original approval remains valid because none of the rejected runs claimed it.
    result = runner.prepare_sf1(approval, batch, now=NOW)
    assert len(result.planned_requests) == 4
    assert len(runner.ledger.used_approvals) == 1


def test_sf1_dry_run_uses_real_scorer_interface_facts() -> None:
    """The real class is inspected (never constructed or called) by the dry-run."""

    from tests.unit.r7_sf_wave2_fixtures import (
        real_scorer_context,
        real_scorer_facts,
    )

    context = real_scorer_context()
    facts = real_scorer_facts()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-1")
    runner = make_runner(context, binding, facts=facts)

    result = runner.prepare_sf1(approval, batch, now=NOW)

    assert len(result.planned_requests) == 4
    for request in result.planned_requests:
        plan = request.call_plan
        assert plan.interface_module == facts.module
        assert plan.interface_qualname == facts.qualname
        assert plan.score_parameters == facts.score_parameters
        assert plan.score_accepts_context == facts.score_accepts_context
        assert request.authorization_status == "NOT_APPROVED_FOR_REAL_CALL"
        assert request.real_scorer_call_approved is False
        assert request.call_attempted is False
        assert request.real_scorer_called is False
    assert result.summary()["real_scorer_called"] == 0
    assert result.summary()["call_attempted"] == 0
    assert runner.ledger.entries_for_approval(
        approval.approval_digest_sha256
    ) == ()


def test_fixture_approval_times_are_boundary_consistent() -> None:
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    assert approval.issued_at_utc == "2026-01-01T00:00:00Z"
    assert approval.expires_at_utc == EXPIRES_AT_UTC
    assert approval.implementation_source_sha256 == SHA_A
    assert approval.contract == "r7-sf-external-scoring-run-approval/1.0.0"
    assert approval.max_calls == 4
