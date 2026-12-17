"""Independent Wave 15 Agent C counterexamples for SF-1C execution controls.

This module is intentionally independent of Agent B's and MAIN's fixes.  All
approval, scorer, monitor, identity, and ledger data are synthetic fixtures;
no native scorer/extension, CASF input, docking, scoring, or molecular
computation is executed.  The only product interactions are pure JSON ledger
operations and Python callables replaced by local fakes.

The tests express the required Wave 15 behavior, not a particular fix shape.
Any failure here is an assertion against the current implementation and is
kept as real evidence (there are no xfail/skip markers).
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry_module
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ApprovalMismatchError,
    ResourceSnapshot,
    ScoreResult,
    Sf1ContextError,
    Sf1ExecutionApproval,
    Sf1ResourceLimitError,
    Sf1ScoringRunResult,
    entry_module_source_sha256,
    run_approved_sf1_scoring,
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
    make_request,
    make_run_approval,
    mock_scorer,
)

AGENT_C_WAVE15_FIXTURE = "wave15-agent-c-independent-qa-synthetic-fixture"
BINDING_REGISTRY_ENV = "BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY"


@pytest.fixture(autouse=True)
def _isolate_binding_registry(monkeypatch):
    """Keep every temp ledger's durable binding namespace inside tmp_path."""

    monkeypatch.delenv(BINDING_REGISTRY_ENV, raising=False)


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
        wall = 300.001 if self.snapshot_calls >= self._limit_after else 0.0
        return ResourceSnapshot(wall_seconds=wall, rss_bytes=1024)

    def stop(self) -> None:
        self.stopped += 1


def _approval(request, prepared, **kwargs) -> Sf1ExecutionApproval:
    """Create a real approval artifact over synthetic request/pins."""

    return Sf1ExecutionApproval.create(
        make_run_approval(request, prepared),
        selection_sha256=request.selection_sha256,
        selection_candidate_ids=request.selection_candidate_ids,
        code_sha256=entry_module_source_sha256(),
        scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
        **kwargs,
    )


def _setup(tmp_path: Path):
    request, prepared, _shared = make_request(tmp_path)
    return request, prepared, _approval(request, prepared)


def _run_mock(request, approval, tmp_path: Path, *, ledger_name: str = "ledger"):
    scorer, calls = mock_scorer()
    factory_requests = []

    def factory(req):
        factory_requests.append(req)
        return scorer

    monitor = FakeResourceMonitor()
    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=tmp_path / ledger_name,
        scorer_factory=factory,
        clock=fixed_clock,
        resource_monitor=monitor,
    )
    return result, calls, factory_requests, monitor


def _digest(approval: Sf1ExecutionApproval) -> str:
    return approval.run_approval.approval_digest_sha256


def _run_id(approval: Sf1ExecutionApproval) -> str:
    return f"sf1-run-{approval.approval_digest_sha256[:16]}"


def _forbid_factory(seen):
    def factory(req):
        seen.append(req)
        raise AssertionError(
            "scorer factory must not be reached before approval rejection"
        )

    return factory


def _production_seam_factory(seen):
    def factory(req):
        seen.append(req)
        scorer, _calls = mock_scorer()
        return scorer

    factory.is_production_seam = True
    return factory


def _single_claim_ledger(root: Path, run_approval, *, run_id: str, prepared):
    ledger = PersistentScoringCallLedger(root)
    ledger.claim_approval(run_approval, run_id=run_id, now=fixed_clock())
    entry = ledger.reserve_call(
        run_approval,
        run_id=run_id,
        candidate_id=SELECTION_CANDIDATE_IDS[0],
        proposal_index=0,
        proposal_fingerprint_sha256="e" * 64,
        context_fingerprint_sha256=prepared.context.fingerprint_sha256,
        backend_id=run_approval.backend_id,
    )
    return ledger, entry


def _forged_real_call_result(result: Sf1ScoringRunResult, *, after: int):
    forged_rows = tuple(
        replace(
            row,
            real_scorer_called=True,
            native_called=True,
            scorer_kind="ChemistryPoseScorerV1",
        )
        for row in result.rows
    )
    forged_accounting = dict(result.call_accounting)
    forged_accounting["real_scorer_calls"] = 4
    forged_accounting["native_evaluator_calls_before"] = 104
    forged_accounting["native_evaluator_calls_after"] = after
    forged_summary = dict(result.summary)
    forged_summary["real_scorer_called"] = 4
    return Sf1ScoringRunResult(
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


# ---------------------------------------------------------------------------
# C1: approval command binding and tamper rejection before side effects
# ---------------------------------------------------------------------------


def test_c1_approval_binds_command_and_rejects_tampered_command_before_side_effects(
    tmp_path: Path,
):
    """C1: command is part of the approved artifact and tamper aborts first."""

    request, prepared, approval = _setup(tmp_path)
    payload = approval.to_dict()
    assert isinstance(payload.get("command"), str) and payload["command"]
    assert payload.get("command_sha256") == approval.command_sha256
    assert payload.get("request_package_sha256") == approval.request_package_sha256
    assert len(payload["command_sha256"]) == 64

    roundtrip = Sf1ExecutionApproval.from_dict(payload).to_dict()
    assert roundtrip["command"] == payload["command"]
    assert roundtrip["command_sha256"] == payload["command_sha256"]

    tampered = dict(payload)
    tampered["command"] = payload["command"] + " --tampered"
    seen = []
    monitor = FakeResourceMonitor()
    root = tmp_path / "ledger-c1-tamper"
    with pytest.raises(ApprovalMismatchError):
        run_approved_sf1_scoring(
            request,
            tampered,
            ledger_root=root,
            scorer_factory=_forbid_factory(seen),
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert seen == []
    assert monitor.started == 0
    assert monitor.snapshot_calls == 0
    assert not root.exists()


def test_c1_execution_command_mismatch_rejected_before_side_effects(tmp_path: Path):
    """C1: executing a different command than the approved one is refused."""

    request, prepared, _base = _setup(tmp_path)
    approval = _approval(
        request,
        prepared,
        command="python3 -m synthetic.wave15.command_a",
    )
    assert approval.command == "python3 -m synthetic.wave15.command_a"

    seen = []
    monitor = FakeResourceMonitor()
    root = tmp_path / "ledger-c1-mismatch"
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=_forbid_factory(seen),
            clock=fixed_clock,
            resource_monitor=monitor,
            execution_command="python3 -m synthetic.wave15.command_b",
        )
    assert info.value.code == "APPROVAL_COMMAND_MISMATCH"
    assert seen == []
    assert monitor.started == 0
    assert monitor.snapshot_calls == 0
    assert not root.exists()


# ---------------------------------------------------------------------------
# C2: one durable execution per approval; same/different root and restart
# ---------------------------------------------------------------------------


def test_c2_same_root_succeeds_once_and_fresh_ledger_instance_is_reused(
    tmp_path: Path,
):
    """C2: fixed root succeeds once; replay from a fresh ledger object rejects."""

    request, prepared, approval = _setup(tmp_path)
    root = tmp_path / "ledger-c2-same"
    result, calls, _factory_requests, _monitor = _run_mock(
        request, approval, tmp_path, ledger_name=root.name
    )
    assert result.run_id == _run_id(approval)
    assert len(calls) == 4

    ledger_before = PersistentScoringCallLedger(root)
    entries_before = ledger_before.entries_for_approval(_digest(approval))
    assert len(entries_before) == 4
    assert all(entry.status == "SUCCEEDED" for entry in entries_before)
    assert ledger_before.is_consumed(_digest(approval))
    payload_before = ledger_before.load_result(_digest(approval), result.run_id)

    replay_seen = []
    replay_monitor = FakeResourceMonitor()
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=_forbid_factory(replay_seen),
            clock=fixed_clock,
            resource_monitor=replay_monitor,
        )
    assert info.value.code == "APPROVAL_REUSED"
    assert replay_seen == []

    ledger_after = PersistentScoringCallLedger(root)
    entries_after = ledger_after.entries_for_approval(_digest(approval))
    assert [entry.to_dict() for entry in entries_after] == [
        entry.to_dict() for entry in entries_before
    ]
    assert ledger_after.load_result(_digest(approval), result.run_id) == payload_before


def test_c2_process_restart_reuses_durable_ledger_and_never_calls_factory(
    tmp_path: Path,
):
    """C2: a separate Python process sees the durable claim, not a free approval."""

    request, prepared, approval = _setup(tmp_path)
    root = tmp_path / "ledger-c2-restart"
    result, _calls, _factory_requests, _monitor = _run_mock(
        request, approval, tmp_path, ledger_name=root.name
    )
    approval_path = tmp_path / "approval.json"
    approval_path.write_text(
        json.dumps(approval.to_dict(), sort_keys=True), encoding="utf-8"
    )

    child_script = r'''
import json
import sys
from pathlib import Path
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ApprovalMismatchError,
    Sf1ExecutionApproval,
    run_approved_sf1_scoring,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_request,
)

approval = Sf1ExecutionApproval.from_dict(
    json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
)
request, prepared, _shared = make_request(Path(sys.argv[2]))
factory_seen = []

def factory(_req):
    factory_seen.append(1)
    raise AssertionError("factory reached after process restart")

outcome = {"factory_seen": 0, "exception": None, "code": None}
try:
    run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=Path(sys.argv[3]),
        scorer_factory=factory,
        clock=fixed_clock,
        resource_monitor=FakeResourceMonitor(),
    )
except ApprovalMismatchError as exc:
    outcome["exception"] = "ApprovalMismatchError"
    outcome["code"] = getattr(exc, "code", None)
except Exception as exc:  # evidence: report the unexpected exception type
    outcome["exception"] = type(exc).__name__
    outcome["message"] = str(exc)
outcome["factory_seen"] = len(factory_seen)
print(json.dumps(outcome, sort_keys=True))
'''
    repo_root = Path(__file__).resolve().parents[2]
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            child_script,
            str(approval_path),
            str(tmp_path),
            str(root),
        ],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert child.returncode == 0, (
        f"restart child failed rc={child.returncode} "
        f"stdout={child.stdout!r} stderr={child.stderr!r}"
    )
    outcome = json.loads(child.stdout.strip().splitlines()[-1])
    assert outcome["exception"] == "ApprovalMismatchError", outcome
    assert outcome["code"] == "APPROVAL_REUSED", outcome
    assert outcome["factory_seen"] == 0

    ledger = PersistentScoringCallLedger(root)
    assert ledger.load_result(_digest(approval), result.run_id)["result_sha256"] == (
        result.result_sha256
    )
    assert len(ledger.entries_for_approval(_digest(approval))) == 4


def test_c2_different_ledger_root_rejected_before_factory_scorer_monitor(
    tmp_path: Path,
):
    """C2: a durable binding under root A refuses root B before any side effect."""

    request, _prepared, approval = _setup(tmp_path)
    first_root = tmp_path / "ledger-c2-root-a"
    second_root = tmp_path / "ledger-c2-root-b"
    first_result, _calls, _factory_requests, _monitor = _run_mock(
        request, approval, tmp_path, ledger_name=first_root.name
    )

    seen = []
    monitor = FakeResourceMonitor()
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=second_root,
            scorer_factory=_forbid_factory(seen),
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "APPROVAL_LEDGER_MISMATCH"
    assert seen == []
    assert monitor.started == 0
    assert monitor.snapshot_calls == 0
    assert not second_root.exists()

    first_ledger = PersistentScoringCallLedger(first_root)
    assert len(first_ledger.entries_for_approval(_digest(approval))) == 4
    assert first_ledger.load_result(_digest(approval), first_result.run_id)[
        "result_sha256"
    ] == first_result.result_sha256


# ---------------------------------------------------------------------------
# C6: request package, command, and evaluator evidence binding
# ---------------------------------------------------------------------------


def test_c6_claim_call_and_approval_bind_request_command_and_evaluator_modes(
    tmp_path: Path,
):
    """C6: all three artifacts carry the binding fields; mock counts stay null."""

    request, _prepared, approval = _setup(tmp_path)
    result, calls, _factory_requests, _monitor = _run_mock(request, approval, tmp_path)
    assert len(calls) == 4
    digest = _digest(approval)
    root = tmp_path / "ledger"
    approval_payload = approval.to_dict()
    claim = json.loads((root / "claims" / f"{digest}.json").read_text(encoding="utf-8"))
    entry = json.loads(
        (root / "calls" / digest / "000001.json").read_text(encoding="utf-8")
    )
    union = set(approval_payload) | set(claim) | set(entry)
    assert {
        "request_package_sha256",
        "command_sha256",
        "evaluator_calls_before",
        "evaluator_calls_after",
    } <= union

    assert claim["request_package_sha256"] == approval.request_package_sha256
    assert entry["request_package_sha256"] == approval.request_package_sha256
    assert approval_payload["request_package_sha256"] == approval.request_package_sha256
    assert claim["command_sha256"] == approval.command_sha256
    assert entry["command_sha256"] == approval.command_sha256
    assert approval_payload["command_sha256"] == approval.command_sha256

    for artifact in (claim, entry):
        assert artifact["evaluator_calls_before"] is None
        assert artifact["evaluator_calls_after"] is None
        assert artifact["evaluator_counter_mode"] == "MOCK_NOT_APPLICABLE"
    payload = result.to_dict()
    accounting = payload["call_accounting"]
    assert accounting["native_evaluator_calls_before"] is None
    assert accounting["native_evaluator_calls_after"] is None
    assert accounting["real_scorer_calls"] == 0
    assert result.summary["real_scorer_called"] == 0
    assert all(row.real_scorer_called is False for row in result.rows)
    assert all(row.native_called is False for row in result.rows)
    verify_sf1_result_payload(payload)


# ---------------------------------------------------------------------------
# C3: pre-call failure row, cancellation, and partial result on resource limit
# ---------------------------------------------------------------------------


def test_c3_factory_failure_publishes_documented_call_attempted_false_row(
    tmp_path: Path,
):
    """C3: factory refusal is a pre-call row, not an absent/unpublished result."""

    request, _prepared, approval = _setup(tmp_path)
    failing_seen = []

    def failing_factory(req):
        failing_seen.append(req)
        raise RuntimeError("synthetic factory failure - agent C wave15")

    root = tmp_path / "ledger-c3-factory"
    with pytest.raises(RuntimeError, match="synthetic factory failure"):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=failing_factory,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert len(failing_seen) == 1

    digest = _digest(approval)
    ledger = PersistentScoringCallLedger(root)
    entries = ledger.entries_for_approval(digest)
    assert len(entries) == 1
    assert entries[0].status == "FAILED"
    assert entries[0].failure_class == FAILED_PRE_CALL
    assert entries[0].error_code == "SCORER_FACTORY_RAISED"
    assert ledger.is_consumed(digest)

    payload = ledger.load_result(digest, _run_id(approval))
    rows = payload["rows"]
    assert len(rows) == 1
    row = rows[0]
    assert row["call_attempted"] is False
    assert row["row_status"] == "FAILED"
    assert row["score_status"] == "NOT_SCORED"
    assert row["real_scorer_called"] is False
    assert row["native_called"] is False
    assert row["error_code"] == "SCORER_FACTORY_RAISED"
    assert row["call_ledger_id"] == entries[0].ledger_id
    assert payload["summary"]["attempted"] == 1
    assert payload["summary"]["scored"] == 0
    assert payload["summary"]["failed"] == 1
    assert payload["summary"]["not_run"] == 3
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 1
    assert accounting["calls_started"] == 0
    assert accounting["calls_completed"] == 0
    assert accounting["calls_failed"] == 0
    assert accounting["calls_pre_call_blocked"] == 1
    assert accounting["calls_not_run"] == 3
    assert accounting["calls_budget_consumed"] == 0
    assert accounting["real_scorer_calls"] == 0
    verify_sf1_result_payload(payload)


def test_c3_third_call_cancellation_records_cancelled_and_partial_result(
    tmp_path: Path,
):
    """C3: call three cancellation is CANCELLED/CALL_CANCELLED with two successes."""

    request, _prepared, approval = _setup(tmp_path)
    calls = []

    def cancelling_scorer(_pose, _context):
        calls.append(len(calls) + 1)
        if len(calls) == 3:
            raise ScoringCallCancelled("synthetic third-call cancellation")
        return ScoreResult(score=-1.5 * len(calls))

    root = tmp_path / "ledger-c3-cancel"
    with pytest.raises(ScoringCallCancelled):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=lambda _req: cancelling_scorer,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert len(calls) == 3

    digest = _digest(approval)
    ledger = PersistentScoringCallLedger(root)
    entries = sorted(
        ledger.entries_for_approval(digest), key=lambda entry: entry.sequence
    )
    assert [entry.status for entry in entries] == ["SUCCEEDED", "SUCCEEDED", "CANCELLED"]
    cancelled = entries[2]
    assert cancelled.error_code == CALL_CANCELLED
    assert cancelled.failure_class == FAILED_CALL
    assert cancelled.call_attempted is True

    payload = ledger.load_result(digest, _run_id(approval))
    rows = payload["rows"]
    assert len(rows) == 3
    assert [row["call_attempted"] for row in rows] == [True, True, True]
    assert rows[2]["row_status"] == "FAILED"
    assert rows[2]["score_status"] == "NOT_SCORED"
    assert rows[2]["error_code"] == CALL_CANCELLED
    assert rows[2]["real_scorer_called"] is False
    assert rows[2]["native_called"] is False
    assert payload["summary"]["attempted"] == 3
    assert payload["summary"]["scored"] == 2
    assert payload["summary"]["failed"] == 1
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 3
    assert accounting["calls_started"] == 3
    assert accounting["calls_completed"] == 2
    assert accounting["calls_failed"] == 0
    assert accounting["calls_cancelled"] == 1
    assert accounting["calls_budget_consumed"] == 3
    assert accounting["calls_not_run"] == 1
    verify_sf1_result_payload(payload)


def test_c3_resource_limit_after_one_success_publishes_partial_result(tmp_path: Path):
    """C3: wall limit after call 1 publishes summary attempted=1/completed=1."""

    request, _prepared, approval = _setup(tmp_path)
    monitor = _EscalatingMonitor(limit_after_snapshots=4)
    scorer, calls = mock_scorer()
    root = tmp_path / "ledger-c3-resource"
    with pytest.raises(Sf1ResourceLimitError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=lambda _req: scorer,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "WALL_CLOCK_LIMIT"
    assert len(calls) == 1
    assert len(info.value.completed_rows) == 1

    digest = _digest(approval)
    ledger = PersistentScoringCallLedger(root)
    entries = ledger.entries_for_approval(digest)
    assert len(entries) == 1
    assert entries[0].status == "SUCCEEDED"
    assert ledger.is_consumed(digest)
    payload = ledger.load_result(digest, _run_id(approval))
    rows = payload["rows"]
    assert len(rows) == 1
    assert rows[0]["row_status"] == "SCORED"
    assert rows[0]["call_attempted"] is True
    assert rows[0]["call_ledger_id"] == entries[0].ledger_id
    assert payload["summary"]["attempted"] == 1
    assert payload["summary"]["scored"] == 1
    assert payload["summary"]["failed"] == 0
    assert payload["summary"]["not_run"] == 3
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 1
    assert accounting["calls_started"] == 1
    assert accounting["calls_completed"] == 1
    assert accounting["calls_failed"] == 0
    assert accounting["calls_budget_consumed"] == 1
    assert accounting["calls_not_run"] == 3
    verify_sf1_result_payload(payload)


# ---------------------------------------------------------------------------
# C4: native evaluator counter delta must match real_scorer_calls
# ---------------------------------------------------------------------------


def test_c4_real_calls_with_zero_native_counter_delta_are_rejected(tmp_path: Path):
    """C4: 4 real calls with 104->104 native counter is a fabricated claim."""

    request, _prepared, approval = _setup(tmp_path)
    result, _calls, _factory_requests, _monitor = _run_mock(request, approval, tmp_path)
    forged = _forged_real_call_result(result, after=104)
    with pytest.raises((Sf1ContextError, ScoringRunnerError, ValueError)):
        verify_sf1_result_payload(forged.to_dict())


def test_c4_real_calls_with_matching_native_counter_delta_are_accepted(tmp_path: Path):
    """C4 positive control: the same claim with 104->108 verifies."""

    request, _prepared, approval = _setup(tmp_path)
    result, _calls, _factory_requests, _monitor = _run_mock(request, approval, tmp_path)
    forged = _forged_real_call_result(result, after=108)
    verified = verify_sf1_result_payload(forged.to_dict())
    assert verified["call_accounting"]["real_scorer_calls"] == 4
    assert verified["call_accounting"]["native_evaluator_calls_before"] == 104
    assert verified["call_accounting"]["native_evaluator_calls_after"] == 108


# ---------------------------------------------------------------------------
# C5: publish/finalize order and corrupt storage fail closed
# ---------------------------------------------------------------------------


def test_c5_publish_before_finalize_is_rejected(tmp_path: Path):
    """C5: publish_result must refuse an ATTEMPTED call awaiting finalize."""

    request, prepared, _approval_artifact = _setup(tmp_path)
    run_approval = make_run_approval(request, prepared)
    root = tmp_path / "ledger-c5-publish"
    ledger, _entry = _single_claim_ledger(
        root, run_approval, run_id="qa-wave15-publish", prepared=prepared
    )
    digest = run_approval.approval_digest_sha256
    with pytest.raises(ScoringRunnerError):
        ledger.publish_result(
            digest,
            "qa-wave15-publish",
            {"synthetic_probe": AGENT_C_WAVE15_FIXTURE},
        )
    assert not (root / "results" / digest / "qa-wave15-publish.json").exists()


def test_c5_finalize_before_reserve_is_rejected(tmp_path: Path):
    """C5: finalizing an unknown call id before reserve fails closed."""

    request, prepared, _shared = make_request(tmp_path)
    run_approval = make_run_approval(request, prepared)
    root = tmp_path / "ledger-c5-finalize"
    ledger = PersistentScoringCallLedger(root)
    ledger.claim_approval(
        run_approval, run_id="qa-wave15-finalize", now=fixed_clock()
    )
    with pytest.raises(ScoringRunnerError):
        ledger.finalize_call("call-000001", status="SUCCEEDED")
    digest = run_approval.approval_digest_sha256
    assert len(ledger.entries_for_approval(digest)) == 0


def test_c5_corrupt_json_and_unusable_lock_fail_closed(tmp_path: Path):
    """C5: corrupt claim/call JSON and an unusable lock path never pass silently."""

    request, prepared, _approval_artifact = _setup(tmp_path)
    run_approval = make_run_approval(request, prepared)
    digest = run_approval.approval_digest_sha256

    root_claim = tmp_path / "ledger-c5-corrupt-claim"
    ledger_claim = PersistentScoringCallLedger(root_claim)
    ledger_claim.claim_approval(
        run_approval, run_id="qa-corrupt-claim", now=fixed_clock()
    )
    (root_claim / "claims" / f"{digest}.json").write_text(
        '{"broken":', encoding="utf-8"
    )
    with pytest.raises(ScoringRunnerError) as info:
        ledger_claim.reserve_call(
            run_approval,
            run_id="qa-corrupt-claim",
            candidate_id=SELECTION_CANDIDATE_IDS[0],
            proposal_index=0,
            proposal_fingerprint_sha256="e" * 64,
            context_fingerprint_sha256=prepared.context.fingerprint_sha256,
            backend_id=run_approval.backend_id,
        )
    assert info.value.code == "FAILED_PERSISTENCE"

    root_call = tmp_path / "ledger-c5-corrupt-call"
    ledger_call, entry = _single_claim_ledger(
        root_call, run_approval, run_id="qa-corrupt-call", prepared=prepared
    )
    call_path = root_call / "calls" / digest / f"{entry.sequence:06d}.json"
    assert call_path.exists()
    call_path.write_text('{"broken":', encoding="utf-8")
    with pytest.raises(ScoringRunnerError) as info:
        ledger_call.state_counts(digest)
    assert info.value.code == "FAILED_PERSISTENCE"

    root_lock = tmp_path / "ledger-c5-lock"
    root_lock.mkdir()
    (root_lock / ".ledger.lock").mkdir()
    ledger_lock = PersistentScoringCallLedger(root_lock)
    with pytest.raises(ScoringRunnerError) as info:
        ledger_lock.claim_approval(
            run_approval, run_id="qa-lock-dir", now=fixed_clock()
        )
    assert info.value.code == "FAILED_PERSISTENCE"
    assert not (root_lock / "claims" / f"{digest}.json").exists()


# ---------------------------------------------------------------------------
# C7: runtime identity behavior in real vs mock mode
# ---------------------------------------------------------------------------


def test_c7_real_mode_refuses_unavailable_identity_before_side_effects(tmp_path: Path):
    """C7: real execution cannot run with a missing synthetic pin file."""

    request, prepared, approval = _setup(tmp_path)
    source = Path(prepared.scorer_pin.scorer_source_path)
    source.unlink()
    seen = []
    monitor = FakeResourceMonitor()
    root = tmp_path / "ledger-c7-unavailable"
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=_production_seam_factory(seen),
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "SCORER_IDENTITY_UNAVAILABLE"
    assert seen == []
    assert monitor.started == 0
    assert monitor.snapshot_calls == 0
    assert not root.exists()


def test_c7_real_mode_refuses_unknown_identity_before_side_effects(
    tmp_path: Path, monkeypatch
):
    """C7: real execution refuses an unrecognized identity status."""

    request, prepared, approval = _setup(tmp_path)
    monkeypatch.setattr(
        entry_module,
        "verify_scorer_identity",
        lambda _pin: SimpleNamespace(
            status="UNKNOWN",
            pin_identity_sha256=prepared.scorer_pin.identity_sha256,
            detail="synthetic unknown identity",
            checks=(),
        ),
    )
    seen = []
    monitor = FakeResourceMonitor()
    root = tmp_path / "ledger-c7-unknown"
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=_production_seam_factory(seen),
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "SCORER_IDENTITY_UNKNOWN"
    assert seen == []
    assert monitor.started == 0
    assert monitor.snapshot_calls == 0
    assert not root.exists()


def test_c7_real_mode_refuses_mismatched_identity_before_side_effects(tmp_path: Path):
    """C7: real execution cannot run when a pinned file hash mismatches."""

    request, prepared, approval = _setup(tmp_path)
    source = Path(prepared.scorer_pin.scorer_source_path)
    source.write_bytes(source.read_bytes() + b"\n# synthetic mismatch\n")
    seen = []
    monitor = FakeResourceMonitor()
    root = tmp_path / "ledger-c7-mismatch"
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=_production_seam_factory(seen),
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "SCORER_IDENTITY_MISMATCH"
    assert seen == []
    assert monitor.started == 0
    assert monitor.snapshot_calls == 0
    assert not root.exists()


def test_c7_mock_mode_keeps_unavailable_identity_visible(tmp_path: Path):
    """C7: mock mode may continue on UNAVAILABLE but must report it honestly."""

    request, prepared, approval = _setup(tmp_path)
    Path(prepared.scorer_pin.scorer_source_path).unlink()
    result, calls, _factory_requests, _monitor = _run_mock(
        request, approval, tmp_path, ledger_name="ledger-c7-mock"
    )
    assert len(calls) == 4
    assert result.scorer_identity_status == "UNAVAILABLE"
    assert len(result.rows) == 4
    assert result.summary["attempted"] == 4
    assert result.summary["scored"] == 4
    accounting = result.call_accounting
    assert accounting["real_scorer_calls"] == 0
    assert accounting["native_evaluator_calls_before"] is None
    assert accounting["native_evaluator_calls_after"] is None
    verify_sf1_result_payload(result.to_dict())


# ---------------------------------------------------------------------------
# Concurrency: two independent objects or processes, exactly one winner
# ---------------------------------------------------------------------------


def test_concurrency_two_runner_objects_same_root_only_one_wins(tmp_path: Path):
    """Concurrency: simultaneous runners on one root produce one full execution."""

    request, _prepared, approval = _setup(tmp_path)
    root = tmp_path / "ledger-c15-race"
    barrier = threading.Barrier(2)
    outcomes = []
    errors = []

    def worker():
        scorer, calls = mock_scorer()

        def factory(_req):
            return scorer

        monitor = FakeResourceMonitor()
        try:
            barrier.wait(timeout=10)
            result = run_approved_sf1_scoring(
                request,
                approval,
                ledger_root=root,
                scorer_factory=factory,
                clock=fixed_clock,
                resource_monitor=monitor,
            )
            outcomes.append((result, len(calls)))
        except Exception as exc:  # noqa: BLE001 - collected for exact evidence
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads), "runner thread hung"

    assert len(outcomes) == 1, (outcomes, errors)
    assert len(errors) == 1, (outcomes, errors)
    assert isinstance(errors[0], ApprovalMismatchError), repr(errors[0])
    assert errors[0].code == "APPROVAL_REUSED"
    result, successful_calls = outcomes[0]
    assert successful_calls == 4

    digest = _digest(approval)
    ledger = PersistentScoringCallLedger(root)
    entries = ledger.entries_for_approval(digest)
    assert len(entries) == 4
    assert all(entry.status == "SUCCEEDED" for entry in entries)
    payload = ledger.load_result(digest, result.run_id)
    assert payload["summary"]["attempted"] == 4
    assert payload["summary"]["scored"] == 4
    verify_sf1_result_payload(payload)


def test_concurrency_two_runner_objects_different_roots_only_one_wins(
    tmp_path: Path,
):
    """Concurrency: simultaneous runners on two roots produce one execution."""

    request, _prepared, approval = _setup(tmp_path)
    roots = [tmp_path / "ledger-c15-root-a", tmp_path / "ledger-c15-root-b"]
    barrier = threading.Barrier(2)
    outcomes = []
    errors = []

    def worker(root: Path):
        scorer, calls = mock_scorer()

        def factory(_req):
            return scorer

        monitor = FakeResourceMonitor()
        try:
            barrier.wait(timeout=10)
            result = run_approved_sf1_scoring(
                request,
                approval,
                ledger_root=root,
                scorer_factory=factory,
                clock=fixed_clock,
                resource_monitor=monitor,
            )
            outcomes.append((root, result, len(calls)))
        except Exception as exc:  # noqa: BLE001 - collected for exact evidence
            errors.append((root, exc))

    threads = [threading.Thread(target=worker, args=(root,)) for root in roots]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert all(not thread.is_alive() for thread in threads), "runner thread hung"

    assert len(outcomes) == 1, (outcomes, errors)
    assert len(errors) == 1, (outcomes, errors)
    winner_root, result, successful_calls = outcomes[0]
    loser_root, loser_error = errors[0]
    assert successful_calls == 4
    assert isinstance(loser_error, ApprovalMismatchError), repr(loser_error)
    assert loser_error.code in {
        "APPROVAL_LEDGER_MISMATCH",
        "APPROVAL_REUSED",
    }

    digest = _digest(approval)
    winner_ledger = PersistentScoringCallLedger(winner_root)
    winner_entries = winner_ledger.entries_for_approval(digest)
    assert len(winner_entries) == 4
    assert all(entry.status == "SUCCEEDED" for entry in winner_entries)
    payload = winner_ledger.load_result(digest, result.run_id)
    assert payload["summary"]["attempted"] == 4
    verify_sf1_result_payload(payload)
    if loser_root.exists():
        loser_ledger = PersistentScoringCallLedger(loser_root)
        assert len(loser_ledger.entries_for_approval(digest)) == 0


def test_concurrency_two_independent_ledgers_claim_same_root_only_once(tmp_path: Path):
    """Concurrency: two ledger objects on one root share the exclusive claim."""

    request, prepared, _approval_artifact = _setup(tmp_path)
    run_approval = make_run_approval(request, prepared)
    digest = run_approval.approval_digest_sha256
    root = tmp_path / "ledger-c15-objects"
    ledger_a = PersistentScoringCallLedger(root)
    ledger_b = PersistentScoringCallLedger(root)

    ledger_a.claim_approval(run_approval, run_id="qa-race-a", now=fixed_clock())
    with pytest.raises(ScoringRunnerError) as info:
        ledger_b.claim_approval(
            run_approval, run_id="qa-race-b", now=fixed_clock()
        )
    assert info.value.code == "APPROVAL_REUSED"

    entry = ledger_a.reserve_call(
        run_approval,
        run_id="qa-race-a",
        candidate_id=SELECTION_CANDIDATE_IDS[0],
        proposal_index=0,
        proposal_fingerprint_sha256="e" * 64,
        context_fingerprint_sha256=prepared.context.fingerprint_sha256,
        backend_id=run_approval.backend_id,
    )
    assert entry.status == "ATTEMPTED"
    entries_a = ledger_a.entries_for_approval(digest)
    entries_b = ledger_b.entries_for_approval(digest)
    assert len(entries_a) == len(entries_b) == 1
    assert entries_a[0].ledger_id == entries_b[0].ledger_id
