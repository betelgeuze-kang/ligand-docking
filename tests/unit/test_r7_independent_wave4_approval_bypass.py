"""Independent Wave 4 tests: approval bypass attempts must be rejected.

All scorer seams are synthetic mocks; no real CASF input or real scorer is
loaded.  Each rejected attempt must leave the mock scorer call count at zero
and must not consume the approval or create a ledger claim.
"""

from __future__ import annotations

import pytest

from betelgeuze_engine_v2.docking.external_scorer_connector import (
    ExternalScorerConnectorError,
    RealScorerCallBlockedError,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_DIGEST_MISMATCH,
    APPROVAL_EXPIRED,
    APPROVAL_INVALID,
    APPROVAL_NOT_YET_VALID,
    APPROVAL_REQUIRED,
    APPROVAL_REUSED,
    APPROVAL_SCOPE_MISMATCH,
    MAX_APPROVAL_CALLS,
    SF0_SCOPE,
    SF1_SCOPE,
    PersistentScoringCallLedger,
    ScoringRunnerError,
    attempt_real_scorer_call,
    verify_scoring_run_approval,
)
from tests.unit.r7_sf_wave3_fixtures import (
    NOW,
    batch_for,
    four_candidates,
    make_approval,
    make_binding,
    make_mock_scorer,
    make_runner,
    synthetic_facts,
    wave3_context,
)

SHA_B = "b" * 64
SHA_C = "c" * 64


def _assert_code(function, code: str) -> ScoringRunnerError:
    with pytest.raises(ScoringRunnerError) as excinfo:
        function()
    assert excinfo.value.code == code, excinfo.value.message
    return excinfo.value


def _sf1_setup(tmp_path=None):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    facts = synthetic_facts(context)
    approval = make_approval(
        batch,
        binding,
        scope=SF1_SCOPE,
        max_calls=4,
        approval_id="wave4-sf1-approval",
    )
    return context, binding, batch, facts, approval


# ---------------------------------------------------------------------------
# Missing / malformed approval artifacts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("approval", [None, {}, "forged-approval", 12345])
@pytest.mark.parametrize("scope", ["sf0", "sf1"])
def test_missing_or_malformed_approval_is_rejected_before_scorer_call(
    approval, scope, tmp_path
):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    facts = synthetic_facts(context)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(
        context, binding, facts=facts, scorer=scorer, ledger=ledger
    )
    entry = runner.run_sf0 if scope == "sf0" else runner.prepare_sf1
    expected = (
        APPROVAL_REQUIRED if approval is None else APPROVAL_INVALID
    )
    _assert_code(lambda: entry(approval, batch, now=NOW), expected)
    assert scorer.call_count == 0
    assert ledger.entries == ()
    assert ledger.used_approvals == ()
    assert not (tmp_path / "ledger" / "claims").exists()


def test_verify_entry_point_without_approval_raises():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    _assert_code(
        lambda: verify_scoring_run_approval(
            None,
            batch=batch,
            context=context,
            binding=binding,
            expected_scope=SF0_SCOPE,
            now=NOW,
        ),
        APPROVAL_REQUIRED,
    )
    _assert_code(
        lambda: verify_scoring_run_approval(
            {"approval_id": "forged"},
            batch=batch,
            context=context,
            binding=binding,
            expected_scope=SF0_SCOPE,
            now=NOW,
        ),
        APPROVAL_INVALID,
    )


def test_invalid_approval_does_not_consume_valid_persistent_claim_capacity(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)
    approval = make_approval(batch, binding)

    # Rejected bypass attempts first; the legitimate approval must still work.
    for bogus in (None, {}, "forged"):
        with pytest.raises(ScoringRunnerError):
            runner.run_sf0(bogus, batch, now=NOW)
    assert scorer.call_count == 0
    assert not (tmp_path / "ledger" / "claims").exists()
    result = runner.run_sf0(approval, batch, now=NOW)
    assert scorer.call_count == 4
    assert len(result.rows) == 4
    assert [row.row_status for row in result.rows] == ["PASS"] * 4
    assert len(ledger.used_approvals) == 1


def test_approval_artifact_is_required_for_sf1_without_reviewer_facts(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope=SF1_SCOPE)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, facts=None, scorer=scorer, ledger=ledger)

    # Even a valid-looking approval does not allow SF-1 past missing reviewer
    # facts, and the rejection happens before the approval is claimed.
    with pytest.raises(ExternalScorerConnectorError):
        runner.prepare_sf1(approval, batch, now=NOW)
    assert scorer.call_count == 0
    assert ledger.used_approvals == ()
    assert ledger.entries == ()


# ---------------------------------------------------------------------------
# Tampered approval artifact
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("scope", "SF-1", APPROVAL_DIGEST_MISMATCH),
        ("approval_id", "tampered-approval", APPROVAL_DIGEST_MISMATCH),
        ("target_id", "2xyz", APPROVAL_DIGEST_MISMATCH),
        ("candidate_set_sha256", SHA_B, APPROVAL_DIGEST_MISMATCH),
        ("context_fingerprint_sha256", SHA_B, APPROVAL_DIGEST_MISMATCH),
        ("binding_sha256", SHA_B, APPROVAL_DIGEST_MISMATCH),
        ("backend_id", "other-backend", APPROVAL_DIGEST_MISMATCH),
        ("implementation_source_sha256", SHA_B, APPROVAL_DIGEST_MISMATCH),
        ("scorer_config_fingerprint_sha256", SHA_C, APPROVAL_DIGEST_MISMATCH),
        ("max_calls", MAX_APPROVAL_CALLS, APPROVAL_DIGEST_MISMATCH),
        ("expires_at_utc", "2030-01-01T00:00:00Z", APPROVAL_DIGEST_MISMATCH),
        ("contract", "r7-sf-external-scoring-run-approval/9.9.9", APPROVAL_INVALID),
    ],
)
def test_tampered_approval_fields_are_rejected(field, value, code, tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    object.__setattr__(approval, field, value)
    scorer = make_mock_scorer(context, binding)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)

    _assert_code(
        lambda: verify_scoring_run_approval(
            approval,
            batch=batch,
            context=context,
            binding=binding,
            expected_scope=SF0_SCOPE,
            now=NOW,
        ),
        code,
    )
    _assert_code(lambda: runner.run_sf0(approval, batch, now=NOW), code)
    _assert_code(lambda: runner.prepare_sf1(approval, batch, now=NOW), code)
    assert scorer.call_count == 0
    assert ledger.used_approvals == ()
    assert ledger.entries == ()
    assert not (tmp_path / "ledger" / "claims").exists()


def test_approval_cannot_be_rebound_to_another_batch_or_backend(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    scorer = make_mock_scorer(context, binding)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)

    subset = batch_for(context, four_candidates(context)[:2])
    _assert_code(
        lambda: runner.run_sf0(approval, subset, now=NOW),
        "APPROVAL_CANDIDATE_SET_MISMATCH",
    )
    other_binding = make_binding(context, backend_id="another-backend")
    other_scorer = make_mock_scorer(context, other_binding)
    other_runner = make_runner(
        context, other_binding, scorer=other_scorer, ledger=ledger
    )
    _assert_code(
        lambda: other_runner.run_sf0(approval, batch, now=NOW),
        "APPROVAL_BINDING_MISMATCH",
    )
    assert scorer.call_count == 0
    assert other_scorer.call_count == 0
    assert ledger.used_approvals == ()
    assert ledger.entries == ()


# ---------------------------------------------------------------------------
# Expiry, not-yet-valid, and scope
# ---------------------------------------------------------------------------


def test_expired_and_not_yet_valid_approvals_are_rejected(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    facts = synthetic_facts(context)
    scorer = make_mock_scorer(context, binding)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    runner = make_runner(
        context, binding, facts=facts, scorer=scorer, ledger=ledger
    )

    expired = make_approval(
        batch,
        binding,
        issued_at_utc="2025-01-01T00:00:00Z",
        expires_at_utc="2025-12-31T00:00:00Z",
    )
    future = make_approval(
        batch,
        binding,
        issued_at_utc="2026-02-01T00:00:00Z",
        expires_at_utc="2026-02-02T00:00:00Z",
    )
    expired_sf1 = make_approval(
        batch,
        binding,
        scope=SF1_SCOPE,
        approval_id="expired-sf1",
        issued_at_utc="2025-01-01T00:00:00Z",
        expires_at_utc="2025-12-31T00:00:00Z",
    )
    _assert_code(
        lambda: runner.run_sf0(expired, batch, now=NOW), APPROVAL_EXPIRED
    )
    _assert_code(
        lambda: runner.run_sf0(future, batch, now=NOW), APPROVAL_NOT_YET_VALID
    )
    _assert_code(
        lambda: runner.prepare_sf1(expired_sf1, batch, now=NOW), APPROVAL_EXPIRED
    )
    assert scorer.call_count == 0
    assert ledger.used_approvals == ()
    assert ledger.entries == ()
    assert not (tmp_path / "ledger" / "claims").exists()

    # Sanity: the same artifact works only inside its approved window.
    result = runner.run_sf0(expired, batch, now=expired.issued_at)
    assert scorer.call_count == 4
    assert [row.row_status for row in result.rows] == ["PASS"] * 4
    assert len(ledger.used_approvals) == 1


def test_scope_mismatch_and_cross_entry_reuse_are_rejected(tmp_path):
    context, binding, batch, facts, sf1_approval = _sf1_setup()
    sf0_approval = make_approval(batch, binding, scope=SF0_SCOPE)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(
        context, binding, facts=facts, scorer=scorer, ledger=ledger
    )

    _assert_code(
        lambda: runner.run_sf0(sf1_approval, batch, now=NOW),
        APPROVAL_SCOPE_MISMATCH,
    )
    _assert_code(
        lambda: runner.prepare_sf1(sf0_approval, batch, now=NOW),
        APPROVAL_SCOPE_MISMATCH,
    )
    assert scorer.call_count == 0
    assert ledger.used_approvals == ()

    # SF-1 planning consumes the SF-1 approval; reusing it for SF-0 fails.
    planned = runner.prepare_sf1(sf1_approval, batch, now=NOW)
    assert planned.call_attempted_count == 0
    assert len(ledger.used_approvals) == 1
    _assert_code(
        lambda: runner.run_sf0(sf1_approval, batch, now=NOW), APPROVAL_SCOPE_MISMATCH
    )
    _assert_code(
        lambda: runner.prepare_sf1(sf1_approval, batch, now=NOW), APPROVAL_REUSED
    )
    assert scorer.call_count == 0


def test_approval_reuse_across_runs_is_rejected_even_with_fresh_ledger_instance(
    tmp_path,
):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    root = tmp_path / "ledger"
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(
        context,
        binding,
        scorer=scorer,
        ledger=PersistentScoringCallLedger(root),
    )
    runner.run_sf0(approval, batch, now=NOW)
    assert scorer.call_count == 4

    fresh_scorer = make_mock_scorer(context, binding)
    fresh_runner = make_runner(
        context,
        binding,
        scorer=fresh_scorer,
        ledger=PersistentScoringCallLedger(root),
    )
    _assert_code(
        lambda: fresh_runner.run_sf0(approval, batch, now=NOW), APPROVAL_REUSED
    )
    assert fresh_scorer.call_count == 0

    # SF-1 planning reuse is also blocked across a restart.
    sf1_approval = make_approval(
        batch, binding, scope=SF1_SCOPE, approval_id="sf1-reuse-approval"
    )
    sf1_scorer = make_mock_scorer(context, binding)
    sf1_first = make_runner(
        context,
        binding,
        facts=synthetic_facts(context),
        scorer=sf1_scorer,
        ledger=PersistentScoringCallLedger(root),
    )
    sf1_first.prepare_sf1(sf1_approval, batch, now=NOW)
    sf1_second = make_runner(
        context,
        binding,
        facts=synthetic_facts(context),
        scorer=make_mock_scorer(context, binding),
        ledger=PersistentScoringCallLedger(root),
    )
    _assert_code(
        lambda: sf1_second.prepare_sf1(sf1_approval, batch, now=NOW),
        APPROVAL_REUSED,
    )


# ---------------------------------------------------------------------------
# Real-scorer call boundary
# ---------------------------------------------------------------------------


def test_real_scorer_boundary_raises_without_a_scorer_call():
    context, binding, batch, facts, approval = _sf1_setup()
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(
        context, binding, facts=facts, scorer=scorer, ledger=None
    )
    planned = runner.prepare_sf1(approval, batch, now=NOW)
    assert planned.planned_requests
    with pytest.raises(RealScorerCallBlockedError) as excinfo:
        attempt_real_scorer_call(planned.planned_requests[0])
    error = excinfo.value
    assert error.code == "REAL_SCORER_CALL_BLOCKED"
    assert error.call_attempted is False
    assert error.real_scorer_called is False
    assert error.call_plan_sha256 == (
        planned.planned_requests[0].call_plan.call_plan_sha256
    )
    assert scorer.call_count == 0
    with pytest.raises(TypeError):
        attempt_real_scorer_call(None)
    with pytest.raises(TypeError):
        attempt_real_scorer_call({"approval_digest_sha256": "forged"})


def test_a_fresh_valid_approval_is_required_for_each_scope_use():
    context, binding, batch, facts, approval = _sf1_setup()
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, facts=facts, scorer=scorer, ledger=None)
    first = runner.prepare_sf1(approval, batch, now=NOW)
    second = runner.prepare_sf1(
        make_approval(batch, binding, scope=SF1_SCOPE, approval_id="second-approval"),
        batch,
        now=NOW,
    )
    assert len(first.planned_requests) == len(second.planned_requests) == 4
    assert scorer.call_count == 0
    # A scope-level use is refused even if a caller fabricates an approved scope.
    with pytest.raises(ScoringRunnerError):
        verify_scoring_run_approval(
            approval,
            batch=batch,
            context=context,
            binding=binding,
            expected_scope="UNKNOWN_SCOPE",
            now=NOW,
        )
    with pytest.raises(ScoringRunnerError):
        runner.prepare_sf1(
            approval, batch, now=approval.expires_at
        )
    with pytest.raises(ScoringRunnerError):
        runner.prepare_sf1(
            approval, batch, now=approval.issued_at.replace(year=approval.issued_at.year - 1)
        )
