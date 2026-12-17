"""Independent Wave 6 integration tests: entry + adapter test seam + fake supervisor.

No native extension, CASF data, real scorer, or molecule operation is used.
The fake supervisor records the exact protocol and returns scripted outcomes;
the real-path test stubs only the reviewed-file identity hashing and uses a
synthetic in-process worker payload, never a native scorer.


NOTE (Wave 7): HISTORICAL_SOURCE_DRIFT. Wave 7 hardening restricts the
production worker allowlist to the approved native worker seam; the tests below
keep their assertions and only the seam literal was updated to the approved
module. The Wave 6 evidence bundle is unchanged (historical).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter
from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    SF1_CALL_ACCOUNTING_CONTRACT,
    ApprovalMismatchError,
    Sf1ContextError,
    verify_sf1_result_payload,
)
from betelgeuze_engine_v2.docking.external_scorer_connector import (
    RealScorerCallBlockedError,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    FAILED_CALL,
    FAILED_PRE_CALL,
    LEDGER_STATE_COMPLETED,
    PersistentScoringCallLedger,
)
from tests.unit.r7_sf_fixtures import SHA_A, SHA_D, SHA_F
from tests.unit.r7_sf_wave3_fixtures import NOW
from tests.unit.test_r7_independent_wave5_approval import _Harness


class FakeSupervisor:
    def __init__(self, outcomes=None):
        self.outcomes = list(outcomes or [])
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if not self.outcomes:
            return {"status": "ok", "payload": {}}
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _fake_scorer(_pose, _context):
    return entry.ScoreResult(42.0)


def _factory(harness, supervisor, scorer=_fake_scorer):
    request = harness.request()
    return request, adapter.build_test_double_scorer_factory(
        request,
        scorer,
        supervisor,
        authority_input_receipt_sha256=SHA_A,
        expected_scorer_context_fingerprint_sha256=SHA_F,
    )


def _ledger(root):
    return PersistentScoringCallLedger(root)


def _partial(root):
    ledger = _ledger(root)
    claim = ledger.used_approvals[0]
    payload = ledger.load_result(claim.approval_digest_sha256, claim.run_id)
    return ledger, payload


def _run_test_double(harness, supervisor, *, ledger_name="ledger", **extra):
    request, factory = _factory(harness, supervisor)
    root = harness.tmp / ledger_name
    result = entry.run_approved_sf1_scoring(
        request,
        harness.approval(),
        ledger_root=root,
        scorer_factory=factory,
        supervisor=supervisor,
        clock=lambda: NOW,
        **extra,
    )
    return result, root


def _callback_payload(supervisor, payload, receipt_sha256=None):
    payload = dict(payload)
    payload.update(
        proposal_fingerprint_sha256=payload["proposal_fingerprint_sha256"],
        context_fingerprint_sha256=payload["context_fingerprint_sha256"],
        config_fingerprint_sha256=payload["config_fingerprint_sha256"],
        backend_receipt_sha256=(
            receipt_sha256
            if receipt_sha256 is not None
            else payload.get("backend_receipt_sha256", SHA_D)
        ),
        total_score=12.5,
        typed_vdw=1.0,
    )
    return payload


class TermSupervisor:
    """Returns score_terms bound to each worker payload's identity fields."""

    def __init__(self, receipt_sha256=None):
        self.calls = []
        self.receipt_sha256 = receipt_sha256

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        payload = kwargs["payload"]
        terms = _callback_payload(self, payload, self.receipt_sha256)
        return {"status": "ok", "payload": {"score_terms": terms}}


def test_test_double_success_accounting_and_rows(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = FakeSupervisor()
    result, root = _run_test_double(harness, supervisor)
    payload = result.to_dict()
    verified = verify_sf1_result_payload(payload)
    assert verified["summary"] == dict(result.summary)
    accounting = payload["call_accounting"]
    assert accounting["contract"] == SF1_CALL_ACCOUNTING_CONTRACT
    assert accounting["calls_reserved"] == 4
    assert accounting["calls_started"] == 4
    assert accounting["calls_completed"] == 4
    assert accounting["calls_failed"] == 0
    assert accounting["calls_pre_call_blocked"] == 0
    assert accounting["calls_contract_violations"] == 0
    assert accounting["calls_not_run"] == 0
    assert accounting["calls_budget_consumed"] == 4
    assert accounting["real_scorer_calls"] == 0
    assert accounting["native_evaluator_calls_before"] is None
    assert accounting["native_evaluator_calls_after"] is None
    assert payload["summary"]["requested_candidates"] == 4
    assert payload["summary"]["attempted"] == 4
    assert payload["summary"]["scored"] == 4
    assert payload["summary"]["not_run"] == 0
    assert payload["summary"]["real_scorer_called"] == 0
    assert len(result.rows) == 4
    for row in result.rows:
        assert row.row_status == "SCORED"
        assert row.call_attempted is True
        assert row.real_scorer_called is False
        assert row.native_called is False
        assert row.scorer_kind == "test_double"
        assert row.native_effective_config_readback == "NOT_VERIFIED"
    assert result.real_scorer_calls == 0
    assert len(supervisor.calls) == 4
    for call in supervisor.calls:
        assert (
            call["worker_module"]
            == "betelgeuze_engine_v2.docking.external_real_scorer_adapter"
        )
        assert call["worker_attr"] == "_test_double_worker"
        assert call["payload"]["test_double"] is True
        assert call["wall_seconds"] == 60.0
        assert call["memory_bytes"] == 4 * 1024**3
    ledger = _ledger(root)
    assert ledger.state_counts()[LEDGER_STATE_COMPLETED] == 4
    assert len(ledger.entries) == 4
    assert (
        ledger.load_result(
            ledger.used_approvals[0].approval_digest_sha256,
            ledger.used_approvals[0].run_id,
        )
        == payload
    )


def test_test_double_success_with_all_hooks_does_not_call_loader(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = FakeSupervisor()
    request, factory = _factory(harness, supervisor)
    counter_calls = []

    def loader(request):
        raise AssertionError("scorer_loader must not be called in test-double mode")

    def counter():
        counter_calls.append(1)
        return 3

    result = entry.run_approved_sf1_scoring(
        request,
        harness.approval(),
        ledger_root=harness.tmp / "hooks-ledger",
        scorer_factory=factory,
        supervisor=supervisor,
        scorer_loader=loader,
        native_evaluator_counter=counter,
        clock=lambda: NOW,
    )
    assert result.call_accounting["native_evaluator_calls_before"] == 3
    assert result.call_accounting["native_evaluator_calls_after"] == 3
    assert result.call_accounting["real_scorer_calls"] == 0
    assert result.call_accounting["calls_completed"] == 4
    assert len(counter_calls) >= 2


@pytest.mark.parametrize(
    "status",
    ["timeout", "memory_exceeded", "crashed", "protocol_error", "limits_unavailable"],
)
def test_test_double_supervisor_failure_stops_no_retry(tmp_path, status):
    harness = _Harness(tmp_path)
    supervisor = FakeSupervisor([{"status": status, "error": "injected"}])
    request, factory = _factory(harness, supervisor)
    root = harness.tmp / "failure-ledger"
    with pytest.raises(adapter.RealScorerSupervisorError) as exc:
        entry.run_approved_sf1_scoring(
            request,
            harness.approval(),
            ledger_root=root,
            scorer_factory=factory,
            supervisor=supervisor,
            clock=lambda: NOW,
        )
    assert exc.value.status == status
    assert exc.value.code == f"SUPERVISOR_{status.upper()}"
    assert len(supervisor.calls) == 1, "terminated call must not be retried"
    ledger, payload = _partial(root)
    verified = verify_sf1_result_payload(payload)
    assert verified["call_accounting"] == payload["call_accounting"]
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 1
    assert accounting["calls_started"] == 1
    assert accounting["calls_completed"] == 0
    assert accounting["calls_failed"] == 1
    assert accounting["calls_pre_call_blocked"] == 0
    assert accounting["calls_not_run"] == 3
    assert accounting["calls_budget_consumed"] == 1
    assert accounting["real_scorer_calls"] == 0
    assert len(payload["rows"]) == 1
    row = payload["rows"][0]
    assert row["row_status"] == "FAILED"
    assert row["call_attempted"] is True
    assert row["real_scorer_called"] is False
    assert row["error_code"] == "SCORER_RAISED"
    assert "injected" in row["error_message"]
    assert payload["summary"]["not_run"] == 3
    assert len(ledger.entries) == 1
    assert ledger.entries[0].status == "FAILED"
    assert ledger.entries[0].failure_class == FAILED_CALL
    assert ledger.state_counts().get("completed", 0) == 0
    assert ledger.failure_class_counts().get(FAILED_CALL) == 1


def test_test_double_stops_after_mid_run_failure(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = FakeSupervisor(
        [
            {"status": "ok", "payload": {}},
            {"status": "ok", "payload": {}},
            {"status": "timeout", "error": "late"},
        ]
    )
    request, factory = _factory(harness, supervisor)
    root = harness.tmp / "midrun-ledger"
    with pytest.raises(adapter.RealScorerSupervisorError):
        entry.run_approved_sf1_scoring(
            request,
            harness.approval(),
            ledger_root=root,
            scorer_factory=factory,
            supervisor=supervisor,
            clock=lambda: NOW,
        )
    assert len(supervisor.calls) == 3
    ledger, payload = _partial(root)
    verify_sf1_result_payload(payload)
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 3
    assert accounting["calls_started"] == 3
    assert accounting["calls_completed"] == 2
    assert accounting["calls_failed"] == 1
    assert accounting["calls_not_run"] == 1
    assert accounting["calls_budget_consumed"] == 3
    assert payload["summary"]["attempted"] == 3
    assert payload["summary"]["scored"] == 2
    assert payload["summary"]["failed"] == 1
    assert payload["summary"]["not_run"] == 1
    assert len(payload["rows"]) == 3
    assert [row["row_status"] for row in payload["rows"]] == [
        "SCORED",
        "SCORED",
        "FAILED",
    ]
    assert len(ledger.entries) == 3
    assert ledger.state_counts()[LEDGER_STATE_COMPLETED] == 2
    assert ledger.state_counts().get("failed", 0) == 1


@pytest.mark.parametrize(
    "hooks",
    [
        {"supervisor": FakeSupervisor()},
        {"scorer_loader": lambda request: None},
        {"native_evaluator_counter": lambda: 0},
        {
            "supervisor": FakeSupervisor(),
            "scorer_loader": lambda request: None,
            "native_evaluator_counter": lambda: 0,
        },
    ],
)
def test_plain_mock_factory_with_real_hooks_is_rejected_before_ledger(tmp_path, hooks):
    harness = _Harness(tmp_path)
    root = harness.tmp / "mixing-ledger"
    with pytest.raises(Sf1ContextError) as exc:
        entry.run_approved_sf1_scoring(
            harness.request(),
            harness.approval(),
            ledger_root=root,
            scorer_factory=lambda request: _fake_scorer,
            clock=lambda: NOW,
            **hooks,
        )
    assert exc.value.code == "MOCK_REAL_MIXING"
    assert not root.exists()
    for hook in hooks.values():
        if hasattr(hook, "calls"):
            assert hook.calls == []


@pytest.mark.parametrize(
    "hooks",
    [
        {},
        {"supervisor": FakeSupervisor()},
        {"scorer_loader": lambda request: None},
        {"native_evaluator_counter": lambda: 0},
        {"supervisor": FakeSupervisor(), "scorer_loader": lambda request: None},
        {"supervisor": FakeSupervisor(), "native_evaluator_counter": lambda: 0},
        {"scorer_loader": lambda request: None, "native_evaluator_counter": lambda: 0},
    ],
)
def test_real_path_without_all_three_gates_is_blocked(tmp_path, hooks):
    harness = _Harness(tmp_path)
    root = harness.tmp / "blocked-ledger"
    with pytest.raises(RealScorerCallBlockedError):
        entry.run_approved_sf1_scoring(
            harness.request(),
            harness.approval(ledger_root=root),
            ledger_root=root,
            clock=lambda: NOW,
            **hooks,
        )
    for hook in hooks.values():
        if hasattr(hook, "calls"):
            assert hook.calls == []
    ledger = _ledger(root)
    assert len(ledger.entries) == 1
    assert ledger.entries[0].status == "FAILED"
    assert ledger.entries[0].failure_class == FAILED_PRE_CALL
    assert ledger.failure_class_counts().get(FAILED_PRE_CALL) == 1
    assert ledger.used_approvals, "approval claim must be consumed by the refused run"
    with pytest.raises(Exception):
        _partial(root)


def _session(tmp_path, harness):
    receipt_sha256 = harness.prepared.scorer_pin.backend_receipt.receipt_sha256
    return SimpleNamespace(
        worker_module="betelgeuze_engine_v2.docking.external_real_scorer_worker",
        worker_attr="score_pose",
        native_extension_path=str(tmp_path / "extension.so"),
        cargo_lock_path=str(tmp_path / "Cargo.lock"),
        scorer_source_path=str(tmp_path / "scorer_v1.py"),
        authority_input_receipt_sha256=SHA_A,
        scorer_context_fingerprint_sha256=SHA_F,
        config_fingerprint_sha256=harness.context.scorer_config_sha256,
        backend_receipt={"receipt_sha256": receipt_sha256},
        backend_receipt_sha256=None,
        scorer_kind=adapter.SCORER_KIND_REAL,
        native_called=True,
        payload_for_call=None,
    )


def test_production_session_identity_failure_blocks_before_worker(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = FakeSupervisor()
    session = _session(tmp_path, harness)
    root = harness.tmp / "identity-ledger"
    with pytest.raises(RealScorerCallBlockedError) as exc:
        entry.run_approved_sf1_scoring(
            harness.request(),
            harness.approval(ledger_root=root),
            ledger_root=root,
            supervisor=supervisor,
            scorer_loader=lambda request: session,
            native_evaluator_counter=lambda: 0,
            clock=lambda: NOW,
        )
    assert exc.value.code == "SCORER_IDENTITY_UNAVAILABLE"
    assert supervisor.calls == []
    ledger = _ledger(root)
    assert len(ledger.entries) == 1
    assert ledger.entries[0].status == "FAILED"
    assert ledger.entries[0].failure_class == FAILED_PRE_CALL
    assert ledger.failure_class_counts().get(FAILED_PRE_CALL) == 1


def test_production_path_success_with_synthetic_identity(tmp_path, monkeypatch):
    harness = _Harness(tmp_path)
    monkeypatch.setattr(
        adapter,
        "verify_native_extension_identity",
        lambda **kwargs: {"identity": "synthetic"},
    )
    session = _session(tmp_path, harness)
    supervisor = TermSupervisor(harness.prepared.scorer_pin.backend_receipt.receipt_sha256)
    realpath_ledger = harness.tmp / "realpath-ledger"
    result = entry.run_approved_sf1_scoring(
        harness.request(),
        harness.approval(ledger_root=realpath_ledger),
        ledger_root=realpath_ledger,
        supervisor=supervisor,
        scorer_loader=lambda request: session,
        native_evaluator_counter=lambda: len(supervisor.calls),
        clock=lambda: NOW,
    )
    payload = result.to_dict()
    verify_sf1_result_payload(payload)
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 4
    assert accounting["calls_started"] == 4
    assert accounting["calls_completed"] == 4
    assert accounting["calls_failed"] == 0
    assert accounting["real_scorer_calls"] == 4
    assert accounting["calls_not_run"] == 0
    assert accounting["native_evaluator_calls_before"] == 0
    assert accounting["native_evaluator_calls_after"] == 4
    assert result.real_scorer_calls == 4
    assert payload["summary"]["real_scorer_called"] == 4
    assert len(result.rows) == 4
    for row in result.rows:
        assert row.row_status == "SCORED"
        assert row.scorer_kind == adapter.SCORER_KIND_REAL
        assert row.native_called is True
        assert row.real_scorer_called is True
        assert row.scoring_terms["total_score"] == 12.5
        assert row.backend_receipt_sha256 == harness.prepared.scorer_pin.backend_receipt.receipt_sha256
        assert (
            row.config_fingerprint_source == "ScorerV1Terms.config_fingerprint_sha256"
        )
        assert row.native_effective_config_readback == "NOT_VERIFIED"
    assert len(supervisor.calls) == 4
    for call in supervisor.calls:
        assert call["worker_module"] == "betelgeuze_engine_v2.docking.external_real_scorer_worker"
        assert call["worker_attr"] == "score_pose"
        assert call["wall_seconds"] == 60.0
        assert call["memory_bytes"] == 4 * 1024**3
        assert call["payload"]["authority_input_receipt_sha256"] == SHA_A
        assert call["payload"]["scorer_context_fingerprint_sha256"] == SHA_F


def test_approval_reuse_rejected_and_first_result_unchanged(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = FakeSupervisor()
    result, root = _run_test_double(harness, supervisor)
    first = result.to_dict()
    second_supervisor = FakeSupervisor()
    request, factory = _factory(harness, second_supervisor)
    with pytest.raises(ApprovalMismatchError) as exc:
        entry.run_approved_sf1_scoring(
            request,
            harness.approval(),
            ledger_root=root,
            scorer_factory=factory,
            supervisor=second_supervisor,
            clock=lambda: NOW,
        )
    assert exc.value.code == "APPROVAL_REUSED"
    assert second_supervisor.calls == []
    ledger, payload = _partial(root)
    assert payload == first
    assert len(ledger.entries) == 4
    assert ledger.state_counts()[LEDGER_STATE_COMPLETED] == 4


def test_supervisor_raising_exception_recorded_once_as_failed_call(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = FakeSupervisor([RuntimeError("supervisor exploded")])
    request, factory = _factory(harness, supervisor)
    root = harness.tmp / "raised-ledger"
    with pytest.raises(RuntimeError, match="supervisor exploded"):
        entry.run_approved_sf1_scoring(
            request,
            harness.approval(),
            ledger_root=root,
            scorer_factory=factory,
            supervisor=supervisor,
            clock=lambda: NOW,
        )
    assert len(supervisor.calls) == 1
    ledger, payload = _partial(root)
    verify_sf1_result_payload(payload)
    assert payload["call_accounting"]["calls_failed"] == 1
    assert payload["call_accounting"]["calls_not_run"] == 3
    assert payload["rows"][0]["error_code"] == "SCORER_RAISED"
    assert len(ledger.entries) == 1


def test_existing_published_result_cannot_be_overwritten(tmp_path):
    from betelgeuze_engine_v2.docking.external_scoring_runner import ScoringRunnerError

    harness = _Harness(tmp_path)
    result, root = _run_test_double(harness, FakeSupervisor())
    ledger = _ledger(root)
    claim = ledger.used_approvals[0]
    before = ledger.load_result(claim.approval_digest_sha256, claim.run_id)
    assert before == result.to_dict()
    tampered = dict(before)
    tampered["summary"] = dict(before["summary"], scored=0)
    with pytest.raises(ScoringRunnerError) as exc:
        ledger.publish_result(claim.approval_digest_sha256, claim.run_id, tampered)
    assert exc.value.code == "FAILED_PERSISTENCE"
    assert "already exists" in exc.value.message
    after = ledger.load_result(claim.approval_digest_sha256, claim.run_id)
    assert after == before


class WallMonitor:
    """Scripted wall clock: zero until the run is nearly at the 300 s budget."""

    def __init__(self, *, wall_after=280.0, switch_at=3):
        self.wall_after = wall_after
        self.switch_at = switch_at
        self.snapshots = 0
        self.started = 0
        self.stopped = 0

    def start(self):
        self.started += 1

    def snapshot(self):
        from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
            ResourceSnapshot,
        )

        self.snapshots += 1
        wall = 0.0 if self.snapshots <= self.switch_at else self.wall_after
        return ResourceSnapshot(wall_seconds=wall, rss_bytes=0)

    def stop(self):
        self.stopped += 1


def test_remaining_total_budget_clamps_per_call_timeout(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = FakeSupervisor()
    request, factory = _factory(harness, supervisor)
    monitor = WallMonitor(wall_after=280.0, switch_at=3)
    result = entry.run_approved_sf1_scoring(
        request,
        harness.approval(),
        ledger_root=harness.tmp / "clamp-ledger",
        scorer_factory=factory,
        supervisor=supervisor,
        clock=lambda: NOW,
        resource_monitor=monitor,
    )
    assert result.call_accounting["calls_completed"] == 4
    assert len(supervisor.calls) == 4
    for call in supervisor.calls:
        assert call["wall_seconds"] == pytest.approx(20.0)
        assert call["memory_bytes"] == 4 * 1024**3
    assert monitor.started == 1 and monitor.stopped == 1


class RealSubprocessSupervisor:
    """Adapter-protocol bridge that runs the real stdlib supervisor module."""

    def __init__(self, tmp_path):
        from betelgeuze_engine_v2.docking import (
            scorer_resource_supervisor as supervisor,
        )

        self._supervisor = supervisor
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.pythonpath = [str(tmp_path)]
        self.calls = []
        worker = tmp_path / "qa_wave6_worker.py"
        worker.write_text(
            "def run(payload):\n"
            "    return {'accepted': True, 'keys': sorted(payload)}\n",
            encoding="utf-8",
        )

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return self._supervisor.run_supervised_call(
            "qa_wave6_worker",
            "run",
            {"adapter_payload": dict(kwargs["payload"])},
            wall_seconds=kwargs["wall_seconds"],
            memory_bytes=kwargs["memory_bytes"],
            python_executable=__import__("sys").executable,
            pythonpath=self.pythonpath,
        )


def test_real_supervisor_module_runs_as_entry_supervisor_hook(tmp_path):
    harness = _Harness(tmp_path)
    supervisor = RealSubprocessSupervisor(tmp_path / "worker")
    request, factory = _factory(harness, supervisor)
    result = entry.run_approved_sf1_scoring(
        request,
        harness.approval(),
        ledger_root=harness.tmp / "subprocess-ledger",
        scorer_factory=factory,
        supervisor=supervisor,
        clock=lambda: NOW,
    )
    assert result.call_accounting["calls_completed"] == 4
    assert result.call_accounting["calls_failed"] == 0
    assert len(supervisor.calls) == 4
    assert all(call["wall_seconds"] == 60.0 for call in supervisor.calls)
    assert all(call["memory_bytes"] == 4 * 1024**3 for call in supervisor.calls)


def test_production_limits_unavailable_should_be_pre_call_blocked(
    tmp_path, monkeypatch
):
    harness = _Harness(tmp_path)
    monkeypatch.setattr(
        adapter,
        "verify_native_extension_identity",
        lambda **kwargs: {"identity": "synthetic"},
    )
    session = _session(tmp_path, harness)
    supervisor = FakeSupervisor(
        [{"status": "limits_unavailable", "error": "RLIMIT_AS unavailable"}]
    )
    root = harness.tmp / "limits-ledger"
    with pytest.raises(adapter.RealScorerSupervisorError) as exc:
        entry.run_approved_sf1_scoring(
            harness.request(),
            harness.approval(ledger_root=root),
            ledger_root=root,
            supervisor=supervisor,
            scorer_loader=lambda request: session,
            native_evaluator_counter=lambda: 0,
            clock=lambda: NOW,
        )
    assert exc.value.status == "limits_unavailable"
    assert len(supervisor.calls) == 1, "pre-run refusal must not be retried"
    ledger, payload = _partial(root)
    verify_sf1_result_payload(payload)
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 1
    assert accounting["calls_started"] == 0
    assert accounting["calls_completed"] == 0
    assert accounting["calls_failed"] == 0
    assert accounting["calls_pre_call_blocked"] == 1
    assert accounting["calls_not_run"] == 3
    assert accounting["calls_budget_consumed"] == 0
    assert accounting["calls_contract_violations"] == 0
    assert accounting["real_scorer_calls"] == 0
    assert len(payload["rows"]) == 1
    row = payload["rows"][0]
    assert row["candidate_id"] == "original-1"
    assert row["row_status"] == "FAILED"
    assert row["score_status"] == "NOT_SCORED"
    assert row["call_attempted"] is False
    assert row["real_scorer_called"] is False
    assert row["native_called"] is False
    assert row["scorer_kind"] == "ChemistryPoseScorerV1"
    assert row["error_code"] == "REAL_SCORER_CALL_BLOCKED"
    assert "SUPERVISOR_LIMITS_UNAVAILABLE" in row["error_message"]
    assert payload["summary"]["requested_candidates"] == 4
    assert payload["summary"]["attempted"] == 1
    assert payload["summary"]["failed"] == 1
    assert payload["summary"]["not_run"] == 3
    assert payload["summary"]["denominator_preserved"] is True
    assert len(ledger.entries) == 1
    entry_row = ledger.entries[0]
    assert entry_row.status == "FAILED"
    assert entry_row.failure_class == FAILED_PRE_CALL
    assert entry_row.error_code == "REAL_SCORER_CALL_BLOCKED"
    assert ledger.failure_class_counts().get(FAILED_PRE_CALL) == 1
