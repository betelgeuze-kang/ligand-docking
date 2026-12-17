"""Independent Wave 14 Agent C QA for SF-1C execution controls.

Every approval, scorer, monitor, and identity in this file is a clearly marked
synthetic test fixture.  No native scorer is imported, loaded, or called; no
CASF input is read; no docking or molecular computation occurs.  The only
product actions are pure JSON ledger operations and Python callables replaced
by local fakes.

Tests that document a real defect intentionally fail with a ``DEFECT`` message
so that the defect remains visible instead of being weakened into a pass.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ApprovalMismatchError,
    ApprovalMissingError,
    ResourceSnapshot,
    ScoreResult,
    Sf1ContextError,
    Sf1ExecutionApproval,
    Sf1ResourceLimitError,
    Sf1ScoringRunResult,
    entry_module_source_sha256,
    run_approved_sf1_scoring,
    verify_scorer_identity,
    verify_sf1_result_payload,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    CALL_CANCELLED,
    FAILED_CALL,
    FAILED_PRE_CALL,
    PersistentScoringCallLedger,
    ScoringCallCancelled,
    ScoringRunnerError,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    SELECTION_CANDIDATE_IDS,
    fixed_clock,
    make_execution_approval,
    make_request,
    make_run_approval,
    mock_scorer,
)

AGENT_C_FIXTURE = "wave14-agent-c-synthetic-fixture"
SCORER_SOURCE = (
    Path(__file__).resolve().parents[2]
    / "betelgeuze_engine_v2"
    / "docking"
    / "scorer_v1.py"
)


class _EscalatingMonitor:
    """Synthetic ResourceMonitor protocol fixture; no OS/process probing."""

    def __init__(self, *, limit_after_snapshots: int) -> None:
        self._limit_after = limit_after_snapshots
        self.snapshot_calls = 0
        self.started = 0
        self.stopped = 0

    def start(self) -> None:
        self.started += 1

    def snapshot(self) -> ResourceSnapshot:
        self.snapshot_calls += 1
        wall = (
            300.001
            if self.snapshot_calls >= self._limit_after
            else 0.0
        )
        return ResourceSnapshot(wall_seconds=wall, rss_bytes=1024)

    def stop(self) -> None:
        self.stopped += 1


def _run_plain(
    request,
    approval,
    root: Path,
    *,
    ledger_name: str = "ledger",
    clock=fixed_clock,
):
    """Run one synthetic plain-mock entry against an isolated ledger root."""

    scorer, calls = mock_scorer()
    factory_requests = []

    def factory(req):
        factory_requests.append(req)
        return scorer

    monitor = FakeResourceMonitor()
    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=root / ledger_name,
        scorer_factory=factory,
        clock=clock,
        resource_monitor=monitor,
    )
    return result, calls, factory_requests, monitor


def _digest(approval: Sf1ExecutionApproval) -> str:
    return approval.run_approval.approval_digest_sha256


def _run_id(approval: Sf1ExecutionApproval) -> str:
    return f"sf1-run-{approval.approval_digest_sha256[:16]}"


def _sentinel_factory(seen: list):
    def factory(req):
        seen.append(req)
        raise AssertionError("scorer factory must not be reached")

    return factory


# ---------------------------------------------------------------------------
# Control 1: approval validation fails closed before scorer use
# ---------------------------------------------------------------------------


def test_control1_missing_approval_refused_before_scorer_ledger_and_monitor(tmp_path):
    request, _prepared, _shared = make_request(tmp_path)
    seen = []
    monitor = FakeResourceMonitor()
    with pytest.raises(ApprovalMissingError) as info:
        run_approved_sf1_scoring(
            request,
            None,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_sentinel_factory(seen),
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "APPROVAL_MISSING"
    assert seen == []
    assert monitor.started == 0
    assert not (tmp_path / "ledger").exists()


def test_control1_expired_approval_refused_before_scorer(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    seen = []
    monitor = FakeResourceMonitor()
    expired_clock = lambda: datetime(2026, 1, 3, 0, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_sentinel_factory(seen),
            clock=expired_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "APPROVAL_EXPIRED"
    assert seen == []
    assert monitor.started == 0
    assert not (tmp_path / "ledger").exists()


@pytest.mark.parametrize(
    ("case", "expected_code"),
    [
        ("target", "APPROVAL_TARGET_MISMATCH"),
        ("context", "APPROVAL_CONTEXT_MISMATCH"),
        ("scope", "APPROVAL_SCOPE_MISMATCH"),
        ("max_calls", "APPROVAL_MAX_CALLS_INVALID"),
        ("candidate_set", "APPROVAL_CANDIDATE_SET_MISMATCH"),
        ("selection", "SELECTION_MISMATCH"),
        ("code", "CODE_MISMATCH"),
        ("scorer_identity", "SCORER_IDENTITY_MISMATCH"),
        ("artifact_digest", None),
    ],
)
def test_control1_binding_mismatches_refused_before_scorer(
    tmp_path, case, expected_code
):
    request, prepared, _shared = make_request(tmp_path)
    base_run = make_run_approval(request, prepared)
    base_artifact = make_execution_approval(request, prepared)
    artifact = base_artifact
    if case == "target":
        mutated = replace(
            base_run, target_id="1abc", approval_digest_sha256=None
        )
        artifact = Sf1ExecutionApproval.create(
            mutated,
            selection_sha256=request.selection_sha256,
            selection_candidate_ids=request.selection_candidate_ids,
            code_sha256=entry_module_source_sha256(),
            scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
        )
    elif case == "context":
        mutated = replace(
            base_run,
            context_fingerprint_sha256="0" * 64,
            approval_digest_sha256=None,
        )
        artifact = Sf1ExecutionApproval.create(
            mutated,
            selection_sha256=request.selection_sha256,
            selection_candidate_ids=request.selection_candidate_ids,
            code_sha256=entry_module_source_sha256(),
            scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
        )
    elif case == "scope":
        mutated = replace(base_run, scope="SF-0", approval_digest_sha256=None)
        artifact = Sf1ExecutionApproval.create(
            mutated,
            selection_sha256=request.selection_sha256,
            selection_candidate_ids=request.selection_candidate_ids,
            code_sha256=entry_module_source_sha256(),
            scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
        )
    elif case == "max_calls":
        mutated = replace(base_run, max_calls=3, approval_digest_sha256=None)
        artifact = Sf1ExecutionApproval.create(
            mutated,
            selection_sha256=request.selection_sha256,
            selection_candidate_ids=request.selection_candidate_ids,
            code_sha256=entry_module_source_sha256(),
            scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
        )
    elif case == "candidate_set":
        mutated = replace(
            base_run,
            candidate_set_sha256="0" * 64,
            approval_digest_sha256=None,
        )
        artifact = Sf1ExecutionApproval.create(
            mutated,
            selection_sha256=request.selection_sha256,
            selection_candidate_ids=request.selection_candidate_ids,
            code_sha256=entry_module_source_sha256(),
            scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
        )
    elif case == "selection":
        artifact = make_execution_approval(
            request, prepared, selection_sha256="0" * 64
        )
    elif case == "code":
        artifact = make_execution_approval(request, prepared, code_sha256="0" * 64)
    elif case == "scorer_identity":
        artifact = make_execution_approval(
            request, prepared, scorer_identity_sha256="0" * 64
        )
    elif case == "artifact_digest":
        artifact = dict(base_artifact.to_dict())
        artifact["approval_digest_sha256"] = "0" * 64
    else:  # pragma: no cover - guard against parametrization drift
        raise AssertionError(case)

    seen = []
    monitor = FakeResourceMonitor()
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            artifact,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_sentinel_factory(seen),
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    if expected_code is not None:
        assert info.value.code == expected_code
    assert seen == []
    assert monitor.started == 0
    assert not (tmp_path / "ledger").exists()


def test_control1_approval_binds_execution_command(tmp_path):
    """Expected failure: approval schema has no command/request binding field."""

    request, prepared, _shared = make_request(tmp_path)
    artifact = make_execution_approval(request, prepared)
    payload = artifact.to_dict()
    with pytest.raises(ApprovalMismatchError):
        Sf1ExecutionApproval.from_dict({**payload, "command": "synthetic-command"})
    binding_keys = {"command", "command_sha256", "execution_command_sha256"}
    if not (binding_keys & set(payload)):
        pytest.fail(
            "DEFECT SF1C-C1-COMMAND-UNBOUND: Sf1ExecutionApproval has no command "
            "binding field; execution command and ledger root are not part of the "
            f"approved artifact. approval keys={sorted(payload)}"
        )


def test_control1_identity_unavailable_is_visible_not_silently_verified(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    for path in tmp_path.iterdir():
        if path.is_file():
            path.unlink()
    verification = verify_scorer_identity(prepared.scorer_pin)
    assert verification.status == "UNAVAILABLE"
    approval = make_execution_approval(request, prepared)
    result, calls, _factory_requests, _monitor = _run_plain(
        request, approval, tmp_path
    )
    assert len(calls) == 4
    assert result.scorer_identity_status == "UNAVAILABLE"
    assert result.real_scorer_calls == 0
    assert result.summary["scored"] == 4
    verify_sf1_result_payload(result.to_dict())


# ---------------------------------------------------------------------------
# Control 2: approval single-use and persistent duplicate-run prevention
# ---------------------------------------------------------------------------


def test_control2_same_root_replay_blocked_after_fresh_ledger_reload(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    result, calls, _factory_requests, _monitor = _run_plain(
        request, approval, tmp_path
    )
    assert len(calls) == 4
    digest = _digest(approval)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    assert ledger.is_consumed(digest)
    entries = ledger.entries_for_approval(digest)
    assert len(entries) == 4
    assert [entry.status for entry in entries] == ["SUCCEEDED"] * 4
    assert ledger.load_result(digest, result.run_id)["result_sha256"] == (
        result.result_sha256
    )

    reloaded = PersistentScoringCallLedger(tmp_path / "ledger")
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_sentinel_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "APPROVAL_REUSED"
    assert seen == []
    assert len(reloaded.entries_for_approval(digest)) == 4


def test_control2_fresh_ledger_instance_sees_exclusive_claim(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    run_approval = make_run_approval(request, prepared)
    root = tmp_path / "ledger"
    first = PersistentScoringCallLedger(root)
    second = PersistentScoringCallLedger(root)
    claim = first.claim_approval(
        run_approval, run_id="qa-claim-run", now=fixed_clock()
    )
    assert claim.approval_digest_sha256 == run_approval.approval_digest_sha256
    with pytest.raises(ScoringRunnerError) as info:
        second.claim_approval(
            run_approval, run_id="qa-second-process", now=fixed_clock()
        )
    assert info.value.code == "APPROVAL_REUSED"


def test_control2_approval_is_bound_to_one_ledger_root(tmp_path):
    """Expected failure: the same approval replays under a fresh ledger root."""

    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    _run_plain(request, approval, tmp_path, ledger_name="ledger-a")
    try:
        result, calls, _factory_requests, _monitor = _run_plain(
            request, approval, tmp_path, ledger_name="ledger-b"
        )
    except ApprovalMismatchError:
        return
    pytest.fail(
        "DEFECT SF1C-C2-LEDGER-UNBOUND: one consumed approval ran a second full "
        "SF-1C execution under a fresh ledger root; "
        f"digest={_digest(approval)} calls={len(calls)} "
        f"run_id={result.run_id}"
    )


# ---------------------------------------------------------------------------
# Control 3: failure accounting and reuse after failures
# ---------------------------------------------------------------------------


def test_control3_scorer_failure_accounted_and_same_approval_blocked(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    failed_calls = []

    def failing_scorer(pose, context):
        failed_calls.append(pose.candidate_id)
        raise RuntimeError("synthetic scorer failure - Agent C fixture")

    def factory(_request):
        return failing_scorer

    with pytest.raises(RuntimeError, match="synthetic scorer failure"):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=factory,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert failed_calls == [SELECTION_CANDIDATE_IDS[0]]
    digest = _digest(approval)
    run_id = _run_id(approval)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    entries = ledger.entries_for_approval(digest)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.status == "FAILED"
    assert entry.state == "failed"
    assert entry.error_code == "SCORER_RAISED"
    assert entry.failure_class == FAILED_CALL
    payload = ledger.load_result(digest, run_id)
    verified = verify_sf1_result_payload(payload)
    assert verified["summary"]["attempted"] == 1
    assert verified["summary"]["failed"] == 1
    assert verified["summary"]["not_run"] == 3
    assert verified["summary"]["scored"] == 0
    assert verified["call_accounting"]["calls_started"] == 1
    assert verified["call_accounting"]["calls_completed"] == 0
    assert verified["call_accounting"]["calls_failed"] == 1
    assert verified["call_accounting"]["calls_not_run"] == 3
    assert verified["call_accounting"]["calls_budget_consumed"] == 1
    assert verified["call_accounting"]["real_scorer_calls"] == 0

    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_sentinel_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "APPROVAL_REUSED"
    assert seen == []
    assert len(PersistentScoringCallLedger(tmp_path / "ledger").entries) == 1


def test_control3_pre_call_factory_failure_consumes_approval(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    seen_factory = []

    def failing_factory(req):
        seen_factory.append(req)
        raise RuntimeError("synthetic factory failure - Agent C fixture")

    with pytest.raises(RuntimeError, match="synthetic factory failure"):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=failing_factory,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert len(seen_factory) == 1
    digest = _digest(approval)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    entries = ledger.entries_for_approval(digest)
    assert len(entries) == 1
    assert entries[0].status == "FAILED"
    assert entries[0].error_code == "SCORER_FACTORY_RAISED"
    assert entries[0].failure_class == FAILED_PRE_CALL
    assert ledger.is_consumed(digest)

    retry_seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_sentinel_factory(retry_seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "APPROVAL_REUSED"
    assert retry_seen == []


def test_control3_pre_call_failure_publishes_documented_row(tmp_path):
    """Expected failure: pre-call factory failure leaves no published row/result."""

    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)

    def failing_factory(_req):
        raise RuntimeError("synthetic factory failure - Agent C fixture")

    with pytest.raises(RuntimeError, match="synthetic factory failure"):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=failing_factory,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    try:
        payload = ledger.load_result(_digest(approval), _run_id(approval))
    except ScoringRunnerError as exc:
        pytest.fail(
            "DEFECT SF1C-C3-PRECALL-NO-ROW: factory refusal consumed the approval "
            "and reserved a call but published no result or call_attempted=false "
            f"row (R7-SF-1-CALL-ACCOUNTING section 3); {exc.code}: {exc.message}"
        )
    rows = payload.get("rows", [])
    if not rows or rows[0].get("call_attempted") is not False:
        pytest.fail(
            "DEFECT SF1C-C3-PRECALL-NO-ROW: expected one documented pre-call "
            f"row with call_attempted=false; rows={rows}"
        )


def test_control3_cancellation_accounted_as_cancelled(tmp_path):
    """Expected failure: ScoringCallCancelled is mislabeled SCORER_RAISED/FAILED."""

    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)

    def cancelling_scorer(_pose, _context):
        raise ScoringCallCancelled("synthetic cancellation - Agent C fixture")

    with pytest.raises(ScoringCallCancelled):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=lambda _request: cancelling_scorer,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    entries = ledger.entries_for_approval(_digest(approval))
    assert len(entries) == 1
    entry = entries[0]
    if entry.status != "CANCELLED" and entry.error_code != CALL_CANCELLED:
        pytest.fail(
            "DEFECT SF1C-C3-CANCEL-MISCLASSIFIED: ScoringCallCancelled was "
            f"recorded as status={entry.status} error_code={entry.error_code} "
            f"failure_class={entry.failure_class}; expected CANCELLED/"
            f"{CALL_CANCELLED} as in SF-0 run_sf0"
        )


def test_control3_resource_limit_after_success_publishes_partial_evidence(tmp_path):
    """Expected failure: one SUCCEEDED call is in ledger but no result is published."""

    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    monitor = _EscalatingMonitor(limit_after_snapshots=4)
    scorer, calls = mock_scorer()
    with pytest.raises(Sf1ResourceLimitError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=lambda _request: scorer,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "WALL_CLOCK_LIMIT"
    assert len(calls) == 1
    assert len(info.value.completed_rows) == 1
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    entries = ledger.entries_for_approval(_digest(approval))
    assert len(entries) == 1
    assert entries[0].status == "SUCCEEDED"
    assert ledger.is_consumed(_digest(approval))
    try:
        payload = ledger.load_result(_digest(approval), _run_id(approval))
    except ScoringRunnerError as exc:
        pytest.fail(
            "DEFECT SF1C-C3-RESOURCE-NO-RESULT: resource limit fired after one "
            "completed real/budget call was finalized SUCCEEDED, but no partial "
            f"result was published; {exc.code}: {exc.message}"
        )
    assert payload["summary"]["attempted"] == 1
    assert payload["call_accounting"]["calls_completed"] == 1


# ---------------------------------------------------------------------------
# Control 4: exactly four calls, cap enforcement, evaluator accounting
# ---------------------------------------------------------------------------


def test_control4_four_calls_exact_cap_cannot_be_exceeded(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    result, calls, _factory_requests, _monitor = _run_plain(
        request, approval, tmp_path
    )
    assert len(calls) == 4
    assert [candidate_id for candidate_id, _context in calls] == list(
        SELECTION_CANDIDATE_IDS
    )
    assert result.summary["requested_candidates"] == 4
    assert result.summary["attempted"] == 4
    assert result.summary["scored"] == 4
    assert result.summary["failed"] == 0
    assert result.summary["not_run"] == 0
    assert result.summary["denominator_preserved"] is True
    accounting = result.call_accounting
    assert accounting["calls_reserved"] == 4
    assert accounting["calls_started"] == 4
    assert accounting["calls_completed"] == 4
    assert accounting["calls_failed"] == 0
    assert accounting["calls_not_run"] == 0
    assert accounting["calls_budget_consumed"] == 4
    assert accounting["real_scorer_calls"] == 0

    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    entries = ledger.entries_for_approval(_digest(approval))
    assert len(entries) == 4
    assert [entry.candidate_id for entry in entries] == list(
        SELECTION_CANDIDATE_IDS
    )
    with pytest.raises(ScoringRunnerError) as info:
        ledger.reserve_call(
            approval.run_approval,
            run_id=result.run_id,
            candidate_id="1gpk_extra_fixture",
            proposal_index=4,
            proposal_fingerprint_sha256="e" * 64,
            context_fingerprint_sha256=prepared.context.fingerprint_sha256,
            backend_id=approval.run_approval.backend_id,
        )
    assert info.value.code == "CALL_CAP_EXCEEDED"
    assert len(ledger.entries_for_approval(_digest(approval))) == 4

    over_run = make_run_approval(request, prepared, max_calls=5)
    over_artifact = Sf1ExecutionApproval.create(
        over_run,
        selection_sha256=request.selection_sha256,
        selection_candidate_ids=request.selection_candidate_ids,
        code_sha256=entry_module_source_sha256(),
        scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
    )
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            over_artifact,
            ledger_root=tmp_path / "ledger-over",
            scorer_factory=_sentinel_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "APPROVAL_MAX_CALLS_INVALID"
    assert seen == []
    assert not (tmp_path / "ledger-over").exists()


def test_control4_mock_factory_cannot_mix_with_evaluator_counter(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    seen = []

    def factory(req):
        seen.append(req)
        return lambda pose, context: ScoreResult(score=1.0)

    calls = 0

    def fake_counter():
        nonlocal calls
        calls += 1
        return 104

    monitor = FakeResourceMonitor()
    with pytest.raises(Sf1ContextError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger-mix",
            scorer_factory=factory,
            native_evaluator_counter=fake_counter,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "MOCK_REAL_MIXING"
    assert seen == []
    assert calls == 0
    assert monitor.started == 0
    assert not (tmp_path / "ledger-mix").exists()

    result, _calls, _factory_requests, _monitor = _run_plain(
        request, approval, tmp_path
    )
    accounting = result.call_accounting
    assert accounting["native_evaluator_calls_before"] is None
    assert accounting["native_evaluator_calls_after"] is None
    assert result.real_scorer_calls == 0
    assert result.summary["real_scorer_called"] == 0
    assert all(row.real_scorer_called is False for row in result.rows)
    assert all(row.native_called is False for row in result.rows)


def test_control4_real_call_claim_requires_matching_evaluator_counter_delta(tmp_path):
    """Expected failure: verifier accepts 4 real calls with native counter 104->104."""

    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    result, _calls, _factory_requests, _monitor = _run_plain(
        request, approval, tmp_path
    )
    forged_rows = tuple(
        replace(row, real_scorer_called=True, native_called=True)
        for row in result.rows
    )
    forged_accounting = dict(result.call_accounting)
    forged_accounting["real_scorer_calls"] = 4
    forged_accounting["native_evaluator_calls_before"] = 104
    forged_accounting["native_evaluator_calls_after"] = 104
    forged_summary = dict(result.summary)
    forged_summary["real_scorer_called"] = 4
    forged = Sf1ScoringRunResult(
        contract=result.contract,
        run_id=result.run_id,
        target_id=result.target_id,
        context_fingerprint_sha256=result.context_fingerprint_sha256,
        candidate_set_sha256=result.candidate_set_sha256,
        selection_sha256=result.selection_sha256,
        scorer_identity_sha256=result.scorer_identity_sha256,
        code_sha256=result.code_sha256,
        approval=dict(result.approval),
        approval_digest_sha256=result.approval_digest_sha256,
        scorer_identity_status=result.scorer_identity_status,
        rows=forged_rows,
        summary=forged_summary,
        resource=dict(result.resource),
        real_scorer_calls=4,
        call_accounting=forged_accounting,
    )
    payload = forged.to_dict()
    try:
        verify_sf1_result_payload(payload)
    except (Sf1ContextError, ValueError) as exc:
        return
    pytest.fail(
        "DEFECT SF1C-C4-NATIVE-COUNTER-UNCHECKED: result verifier accepted "
        "real_scorer_calls=4 with native_evaluator_calls_before=104 and "
        "after=104 (zero evaluator delta); no cross-check binds the evaluator "
        "counter to the reported real-call count"
    )


# ---------------------------------------------------------------------------
# Control 5: claim/reserve/finalize/publish order and storage fail-closed
# ---------------------------------------------------------------------------


def test_control5_publish_before_finalize_fails_closed(tmp_path):
    """Expected failure: result publication is accepted before finalize_call."""

    request, prepared, _shared = make_request(tmp_path)
    run_approval = make_run_approval(request, prepared)
    root = tmp_path / "ledger-order"
    ledger = PersistentScoringCallLedger(root)
    run_id = "qa-order-run"
    ledger.claim_approval(run_approval, run_id=run_id, now=fixed_clock())
    ledger.reserve_call(
        run_approval,
        run_id=run_id,
        candidate_id=SELECTION_CANDIDATE_IDS[0],
        proposal_index=0,
        proposal_fingerprint_sha256="e" * 64,
        context_fingerprint_sha256=prepared.context.fingerprint_sha256,
        backend_id=run_approval.backend_id,
    )
    try:
        ledger.publish_result(
            run_approval.approval_digest_sha256,
            run_id,
            {"synthetic_probe": AGENT_C_FIXTURE},
        )
    except ScoringRunnerError:
        return
    pytest.fail(
        "DEFECT SF1C-C5-PUBLISH-BEFORE-FINALIZE: persistent ledger accepted "
        "publish_result while the reserved call was still ATTEMPTED "
        "(finalize_call had not run); no ordering guard exists"
    )


def test_control5_corrupt_json_and_lock_paths_fail_closed(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    run_approval = make_run_approval(request, prepared)
    digest = run_approval.approval_digest_sha256

    # Corrupt claim JSON must not be treated as an absent/free approval.
    root1 = tmp_path / "ledger-corrupt-claim"
    ledger1 = PersistentScoringCallLedger(root1)
    ledger1.claim_approval(
        run_approval, run_id="qa-corrupt-claim", now=fixed_clock()
    )
    (root1 / "claims" / f"{digest}.json").write_text(
        '{"broken":', encoding="utf-8"
    )
    with pytest.raises(ScoringRunnerError) as info:
        ledger1.reserve_call(
            run_approval,
            run_id="qa-corrupt-claim",
            candidate_id=SELECTION_CANDIDATE_IDS[0],
            proposal_index=0,
            proposal_fingerprint_sha256="e" * 64,
            context_fingerprint_sha256=prepared.context.fingerprint_sha256,
            backend_id=run_approval.backend_id,
        )
    assert info.value.code == "FAILED_PERSISTENCE"

    # Partial/corrupt call entry JSON must fail, not silently reduce counts.
    root2 = tmp_path / "ledger-corrupt-call"
    ledger2 = PersistentScoringCallLedger(root2)
    ledger2.claim_approval(
        run_approval, run_id="qa-corrupt-call", now=fixed_clock()
    )
    ledger2.reserve_call(
        run_approval,
        run_id="qa-corrupt-call",
        candidate_id=SELECTION_CANDIDATE_IDS[0],
        proposal_index=0,
        proposal_fingerprint_sha256="e" * 64,
        context_fingerprint_sha256=prepared.context.fingerprint_sha256,
        backend_id=run_approval.backend_id,
    )
    call_path = root2 / "calls" / digest / "000001.json"
    assert call_path.exists()
    call_path.write_text('{"broken":', encoding="utf-8")
    with pytest.raises(ScoringRunnerError) as info:
        ledger2.state_counts(digest)
    assert info.value.code == "FAILED_PERSISTENCE"

    # An unusable lock path must fail closed before claiming an approval.
    root3 = tmp_path / "ledger-lock-dir"
    root3.mkdir()
    (root3 / ".ledger.lock").mkdir()
    ledger3 = PersistentScoringCallLedger(root3)
    with pytest.raises(ScoringRunnerError) as info:
        ledger3.claim_approval(
            run_approval, run_id="qa-lock-dir", now=fixed_clock()
        )
    assert info.value.code == "FAILED_PERSISTENCE"
    assert not (root3 / "claims" / f"{digest}.json").exists()


def test_control5_finalize_before_reserve_and_publish_immutability(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    result, _calls, _factory_requests, _monitor = _run_plain(
        request, approval, tmp_path
    )
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    digest = _digest(approval)
    payload = ledger.load_result(digest, result.run_id)
    assert payload["result_sha256"] == result.result_sha256
    with pytest.raises(ScoringRunnerError) as info:
        ledger.publish_result(digest, result.run_id, payload)
    assert info.value.code == "FAILED_PERSISTENCE"
    assert ledger.load_result(digest, result.run_id) == payload
    results_dir = tmp_path / "ledger" / "results" / digest
    assert all(
        not path.name.startswith(".") and path.suffix == ".json"
        for path in results_dir.iterdir()
    )

    root2 = tmp_path / "ledger-finalize-first"
    ledger2 = PersistentScoringCallLedger(root2)
    run_approval = make_run_approval(request, prepared)
    ledger2.claim_approval(
        run_approval, run_id="qa-finalize-first", now=fixed_clock()
    )
    with pytest.raises(ScoringRunnerError):
        ledger2.finalize_call("call-000001", status="SUCCEEDED")


# ---------------------------------------------------------------------------
# Control 6: ledger binding fields and runtime identity pin
# ---------------------------------------------------------------------------


def test_control6_claim_and_call_records_minimum_identity_fields(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    result, _calls, _factory_requests, _monitor = _run_plain(
        request, approval, tmp_path
    )
    digest = _digest(approval)
    assert result.run_id == _run_id(approval)
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    claim = json.loads(
        (tmp_path / "ledger" / "claims" / f"{digest}.json").read_text(
            encoding="utf-8"
        )
    )
    assert claim["approval_id"] == approval.run_approval.approval_id
    assert claim["approval_digest_sha256"] == digest
    assert claim["run_id"] == result.run_id
    assert claim["scope"] == "SF-1"
    assert claim["target_id"] == prepared.target_id
    assert claim["max_calls"] == 4
    assert claim["consumed_at_utc"]
    entries = ledger.entries_for_approval(digest)
    entry = entries[0].to_dict()
    for key in (
        "ledger_id",
        "run_id",
        "approval_id",
        "approval_digest_sha256",
        "target_id",
        "candidate_id",
        "proposal_index",
        "proposal_fingerprint_sha256",
        "context_fingerprint_sha256",
        "backend_id",
        "status",
        "state",
        "sequence",
    ):
        assert key in entry, f"call ledger entry missing {key}"


def test_control6_claim_binds_sf1c_request_package_and_evaluator_budget(tmp_path):
    """Expected failure: SF-1C request/command/evaluator budget are not bound."""

    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    result, _calls, _factory_requests, _monitor = _run_plain(
        request, approval, tmp_path
    )
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    digest = _digest(approval)
    claim = json.loads(
        (tmp_path / "ledger" / "claims" / f"{digest}.json").read_text(
            encoding="utf-8"
        )
    )
    entry = ledger.entries_for_approval(digest)[0].to_dict()
    combined = set(claim) | set(entry) | set(approval.to_dict())
    required_sf1c_request_bindings = {
        "request_package_sha256",
        "command_sha256",
        "evaluator_calls_before",
        "evaluator_calls_after",
    }
    missing = sorted(required_sf1c_request_bindings - combined)
    if missing:
        pytest.fail(
            "DEFECT SF1C-C6-REQUEST-UNBOUND: approval/claim/call ledger contain "
            f"no binding to the SF-1C request package, command, or evaluator "
            f"budget; missing={missing}; run_id={result.run_id}"
        )


def test_wave14_runtime_identity_pin_is_full_sha256_and_matches_source():
    actual = hashlib.sha256(SCORER_SOURCE.read_bytes()).hexdigest()
    pin = adapter.EXPECTED_SCORER_SOURCE_SHA256
    assert len(pin) == 64, (
        "DEFECT SF1C-RUNTIME-PIN-LENGTH: EXPECTED_SCORER_SOURCE_SHA256 must "
        f"be a 64-hex sha256; got len={len(pin)} pin={pin}"
    )
    assert pin == actual, (
        "DEFECT SF1C-RUNTIME-PIN-MISMATCH: adapter source pin does not match "
        f"scorer_v1.py; pin={pin} actual={actual}"
    )
