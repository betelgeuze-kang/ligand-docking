"""R7-SF Wave 6: honest call accounting and stop-on-first-failure.

All tests use the synthetic Wave 5 fixtures and an in-process fake scorer.
No native extension, CASF input, molecule operation or real scorer is touched.
"""

from __future__ import annotations

import pytest

from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    SF1_CALL_ACCOUNTING_CONTRACT,
    SF1_CALL_ACCOUNTING_KEYS,
    ApprovalMismatchError,
    ScoreResult,
    Sf1ContextError,
    Sf1ScorerError,
    verify_sf1_result_payload,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    FAILED_CALL,
    LEDGER_STATE_COMPLETED,
    LEDGER_STATE_FAILED,
    PersistentScoringCallLedger,
)
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    run_approved_sf1_scoring,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_execution_approval,
    make_request,
)


SCENARIOS = {
    "normal": (None, (4, 4, 0, 0)),
    "first-exception": (1, (1, 0, 1, 3)),
    "second-contract": (2, (2, 1, 1, 2)),
    "third-exception": (3, (3, 2, 1, 1)),
}


def _scorer(mode: str | None):
    calls: list[str] = []

    def scorer(pose, context):
        del context
        calls.append(pose.candidate_id)
        index = len(calls)
        if mode == "first-exception" and index == 1:
            raise RuntimeError("synthetic first-call failure")
        if mode == "second-contract" and index == 2:
            return {"not": "a ScoreResult"}
        if mode == "third-exception" and index == 3:
            raise RuntimeError("synthetic third-call failure")
        return ScoreResult(score=-1.5 * index)

    return scorer, calls


def _run(tmp_path, mode=None, *, root_name):
    if mode == "normal":
        mode = None
    request_dir = tmp_path / root_name
    request_dir.mkdir(parents=True, exist_ok=True)
    request, _prepared, _shared = make_request(request_dir)
    approval = make_execution_approval(request, request.prepared_target)
    scorer, calls = _scorer(mode)
    root = tmp_path / root_name / "ledger"
    kwargs = dict(
        scorer_factory=lambda _request: scorer,
        ledger_root=root,
        clock=fixed_clock,
        resource_monitor=FakeResourceMonitor(),
    )
    if mode is None:
        result = run_approved_sf1_scoring(request, approval, **kwargs)
        return result, root, calls, None
    with pytest.raises((RuntimeError, Sf1ScorerError)) as excinfo:
        run_approved_sf1_scoring(request, approval, **kwargs)
    return None, root, calls, excinfo.value


def _load_partial(root):
    ledger = PersistentScoringCallLedger(root)
    claim = ledger.used_approvals[0]
    payload = ledger.load_result(claim.approval_digest_sha256, claim.run_id)
    return ledger, payload


@pytest.mark.parametrize("mode", list(SCENARIOS))
def test_call_accounting_matrix_and_partial_persistence(tmp_path, mode):
    _fail_at, (expected_started, completed, failed, not_run) = SCENARIOS[mode]
    result, root, calls, _error = _run(tmp_path, mode, root_name=f"matrix-{mode}")
    assert len(calls) == expected_started, "no call may be retried after failure"
    ledger, payload = _load_partial(root)
    verify_sf1_result_payload(payload)
    accounting = payload["call_accounting"]
    assert set(SF1_CALL_ACCOUNTING_KEYS).issubset(accounting)
    assert accounting["contract"] == SF1_CALL_ACCOUNTING_CONTRACT
    assert accounting["calls_reserved"] == expected_started
    assert accounting["calls_started"] == expected_started
    assert accounting["calls_completed"] == completed
    assert accounting["calls_failed"] == failed
    assert accounting["calls_not_run"] == not_run
    assert accounting["calls_budget_consumed"] == expected_started
    assert accounting["calls_pre_call_blocked"] == 0
    assert accounting["real_scorer_calls"] == 0
    assert len(payload["rows"]) == expected_started
    assert [row["call_sequence"] for row in payload["rows"]] == list(
        range(1, expected_started + 1)
    )
    assert len({row["candidate_id"] for row in payload["rows"]}) == expected_started
    assert len(ledger.entries) == expected_started
    states = ledger.state_counts()
    assert states.get(LEDGER_STATE_COMPLETED, 0) == completed
    assert states.get(LEDGER_STATE_FAILED, 0) == failed
    assert len(ledger.used_approvals) == 1
    if mode == "normal":
        assert result is not None
        assert result.call_accounting["calls_completed"] == 4
        assert result.result_sha256 == payload["result_sha256"]
        assert not any(ledger.failure_class_counts().values())
    else:
        assert ledger.failure_class_counts().get(FAILED_CALL) == 1


def test_first_call_exception_is_counted_once_and_not_retried(tmp_path):
    _run(tmp_path, "first-exception", root_name="first-once")
    root = tmp_path / "first-once" / "ledger"
    ledger, payload = _load_partial(root)
    assert len(ledger.entries) == 1
    assert ledger.entries[0].status == "FAILED"
    assert ledger.entries[0].error_code == "SCORER_RAISED"
    assert payload["rows"][0]["call_attempted"] is True
    assert payload["rows"][0]["error_code"] == "SCORER_RAISED"
    assert payload["summary"]["failed"] == 1
    assert payload["summary"]["not_run"] == 3


def test_budget_consumed_tracks_started_not_reserved_on_failure(tmp_path):
    _run(tmp_path, "second-contract", root_name="budget-started")
    root = tmp_path / "budget-started" / "ledger"
    ledger, payload = _load_partial(root)
    accounting = payload["call_accounting"]
    assert accounting["calls_reserved"] == 2
    assert accounting["calls_started"] == 2
    assert accounting["calls_budget_consumed"] == 2, (
        "reserved-but-never-started calls must not consume budget"
    )
    assert accounting["calls_not_run"] == 2
    assert len(ledger.entries) == 2


def test_approval_reuse_rejected_without_new_calls(tmp_path):
    result, root, calls, _ = _run(tmp_path, None, root_name="reuse")
    assert len(calls) == 4
    first_payload = result.to_dict()
    (tmp_path / "reuse").mkdir(parents=True, exist_ok=True)
    request, _prepared, _shared = make_request(tmp_path / "reuse")
    approval = make_execution_approval(request, request.prepared_target)
    second_scorer, second_calls = _scorer(None)
    with pytest.raises(ApprovalMismatchError) as exc:
        run_approved_sf1_scoring(
            request,
            approval,
            scorer_factory=lambda _request: second_scorer,
            ledger_root=root,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert exc.value.code == "APPROVAL_REUSED"
    assert second_calls == []
    ledger, payload = _load_partial(root)
    assert payload == first_payload
    assert len(ledger.entries) == 4
    assert ledger.state_counts().get(LEDGER_STATE_COMPLETED) == 4


def test_mock_factory_with_real_hooks_is_rejected_before_ledger(tmp_path):
    (tmp_path / "mixing").mkdir(parents=True, exist_ok=True)
    request, _prepared, _shared = make_request(tmp_path / "mixing")
    approval = make_execution_approval(request, request.prepared_target)
    scorer, calls = _scorer(None)
    root = tmp_path / "mixing" / "ledger"
    with pytest.raises(Sf1ContextError) as exc:
        run_approved_sf1_scoring(
            request,
            approval,
            scorer_factory=lambda _request: scorer,
            ledger_root=root,
            supervisor=lambda **kwargs: {"status": "ok", "payload": {}},
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert exc.value.code == "MOCK_REAL_MIXING"
    assert calls == []
    assert not root.exists() or not PersistentScoringCallLedger(root).entries


def test_ledger_snapshot_exposes_counters_after_partial(tmp_path):
    _run(tmp_path, "third-exception", root_name="snapshot")
    ledger, payload = _load_partial(tmp_path / "snapshot" / "ledger")
    snapshot = ledger.snapshot()
    assert snapshot["entry_count"] == 3
    assert snapshot["used_approval_count"] == 1
    states = snapshot["state_counts"]
    assert states[LEDGER_STATE_COMPLETED] == 2
    assert states[LEDGER_STATE_FAILED] == 1
    assert snapshot["result_count"] >= 1
    assert snapshot["failure_class_counts"].get(FAILED_CALL) == 1
    assert snapshot["entries"][-1]["status"] == "FAILED"
    assert payload["call_accounting"]["calls_not_run"] == 1
