"""Independent Wave 6 QA: approval / ledger / accounting invariants.

Synthetic only.  No real scorer, native extension, CASF loading, molecule
operation, docking, or minimization.  These tests pin the contracts that must
hold regardless of how Agent B wires the resource supervisor into the SF-1
entry: approval-first refusal, single-use approvals, never overwriting an
existing published result, accounting for a started-but-not-completed call,
no duplicate reservation (retry) for the same candidate, and mock evidence
that must never be presented as real-scorer evidence.
"""

from __future__ import annotations

import json

import pytest

from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ApprovalMismatchError,
    ApprovalMissingError,
    verify_sf1_result_payload,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_REUSED,
    CALL_LEDGER_DUPLICATE_CALL,
    LEDGER_STATE_COMPLETED,
    LEDGER_STATE_FAILED,
    LEDGER_STATE_NOT_RUN,
    LEDGER_STATE_STARTED,
    PersistentScoringCallLedger,
    ScoringRunnerError,
)

from tests.unit.r7_sf_fixtures import SHA_A, SHA_B
from tests.unit.r7_sf_wave3_fixtures import NOW
from tests.unit.test_r7_independent_wave5_approval import _Harness


def _ledger(root):
    return PersistentScoringCallLedger(root)


# --- approval first, single use, no overwrite ---------------------------------


def test_missing_approval_refused_before_ledger_or_scorer(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "missing-approval-ledger"
    with pytest.raises(ApprovalMissingError) as exc:
        harness.run(approval=None, ledger_root=root)
    assert exc.value.code == "APPROVAL_MISSING"
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0
    assert not root.exists()


def test_approval_reuse_refused_and_existing_result_not_overwritten(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "single-use-ledger"
    approval = harness.approval()
    first = harness.run(approval=approval, ledger_root=root)
    assert harness.factory_calls == 1
    assert harness.scorer_calls == 4

    digest = approval.run_approval.approval_digest_sha256
    assert digest is not None
    result_path = _ledger(root).result_path(digest, first.run_id)
    assert result_path.is_file()
    before_bytes = result_path.read_bytes()
    before_snapshot = _ledger(root).snapshot()
    factory_calls = harness.factory_calls
    scorer_calls = harness.scorer_calls

    with pytest.raises(ApprovalMismatchError) as exc:
        harness.run(approval=approval, ledger_root=root)

    assert exc.value.code == "APPROVAL_REUSED"
    assert harness.factory_calls == factory_calls
    assert harness.scorer_calls == scorer_calls
    assert result_path.read_bytes() == before_bytes

    after_snapshot = _ledger(root).snapshot()
    assert after_snapshot["used_approval_count"] == 1
    assert after_snapshot["entry_count"] == before_snapshot["entry_count"] == 4
    assert after_snapshot["result_count"] == before_snapshot["result_count"] == 1
    assert after_snapshot["state_counts"][LEDGER_STATE_COMPLETED] == 4


def test_publish_result_refuses_to_overwrite_existing_result(tmp_path):
    """Wave 6 requires existing published results to be immutable."""

    harness = _Harness(tmp_path)
    root = tmp_path / "overwrite-ledger"
    approval = harness.approval()
    result = harness.run(approval=approval, ledger_root=root)
    ledger = _ledger(root)
    digest = approval.run_approval.approval_digest_sha256
    path = ledger.result_path(digest, result.run_id)
    original = json.loads(path.read_text(encoding="utf-8"))
    before_bytes = path.read_bytes()

    forged = dict(original)
    forged["summary"] = dict(forged["summary"], scored=0, failed=0)

    with pytest.raises(ScoringRunnerError) as exc:
        ledger.publish_result(digest, result.run_id, forged)

    assert path.read_bytes() == before_bytes
    assert ledger.load_result(digest, result.run_id) == original
    assert exc.value.code not in {"", None}


# --- started but never completed: accounting + no retry -----------------------


def test_started_call_without_completion_is_accounted_and_not_retried(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "killed-call-ledger"
    artifact = harness.approval()
    run_approval = artifact.run_approval
    digest = run_approval.approval_digest_sha256
    assert digest is not None
    run_id = f"sf1-run-{digest[:16]}"
    candidate = harness.candidates[0]

    ledger = _ledger(root)
    ledger.claim_approval(run_approval, run_id=run_id, now=NOW)
    entry = ledger.reserve_call(
        run_approval,
        run_id=run_id,
        candidate_id=candidate.candidate_id,
        proposal_index=0,
        proposal_fingerprint_sha256=SHA_A,
        context_fingerprint_sha256=SHA_B,
        backend_id=run_approval.backend_id,
    )
    # No finalize_call: this is the durable state left by a killed worker.
    assert entry.state == LEDGER_STATE_STARTED

    snapshot = ledger.snapshot()
    assert snapshot["entry_count"] == 1
    assert snapshot["state_counts"][LEDGER_STATE_STARTED] == 1
    assert snapshot["state_counts"][LEDGER_STATE_COMPLETED] == 0
    assert snapshot["state_counts"][LEDGER_STATE_FAILED] == 0
    assert snapshot["state_counts"][LEDGER_STATE_NOT_RUN] == 0
    assert snapshot["attempted_count"] == 1
    assert snapshot["succeeded_count"] == 0
    assert snapshot["failed_count"] == 0
    assert snapshot["result_count"] == 0
    assert sum(snapshot["failure_class_counts"].values()) == 0

    # A retry of the same candidate is refused by the ledger.
    with pytest.raises(ScoringRunnerError) as duplicate:
        ledger.reserve_call(
            run_approval,
            run_id=run_id,
            candidate_id=candidate.candidate_id,
            proposal_index=0,
            proposal_fingerprint_sha256=SHA_A,
            context_fingerprint_sha256=SHA_B,
            backend_id=run_approval.backend_id,
        )
    assert duplicate.value.code == CALL_LEDGER_DUPLICATE_CALL

    # The approval cannot be reclaimed, and a fresh ledger object still sees
    # exactly one started, uncompleted call.
    fresh = _ledger(root)
    with pytest.raises(ScoringRunnerError) as reused:
        fresh.claim_approval(run_approval, run_id=run_id, now=NOW)
    assert reused.value.code == APPROVAL_REUSED
    reloaded = fresh.snapshot()
    assert reloaded["state_counts"][LEDGER_STATE_STARTED] == 1
    assert reloaded["state_counts"][LEDGER_STATE_COMPLETED] == 0
    assert reloaded["entry_count"] == 1


def test_failed_finalization_is_counted_once_and_stays_failed(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "failed-call-ledger"
    artifact = harness.approval()
    run_approval = artifact.run_approval
    digest = run_approval.approval_digest_sha256
    run_id = f"sf1-run-{digest[:16]}"
    candidate = harness.candidates[0]

    ledger = _ledger(root)
    ledger.claim_approval(run_approval, run_id=run_id, now=NOW)
    entry = ledger.reserve_call(
        run_approval,
        run_id=run_id,
        candidate_id=candidate.candidate_id,
        proposal_index=0,
        proposal_fingerprint_sha256=SHA_A,
        context_fingerprint_sha256=SHA_B,
        backend_id=run_approval.backend_id,
    )
    finalized = ledger.finalize_call(
        entry.ledger_id,
        status="FAILED",
        error_code="SUPERVISOR_TIMEOUT",
        error_message="synthetic killed-worker classification",
        failure_class="FAILED_CALL",
    )
    assert finalized.state == LEDGER_STATE_FAILED

    snapshot = ledger.snapshot()
    assert snapshot["state_counts"][LEDGER_STATE_STARTED] == 0
    assert snapshot["state_counts"][LEDGER_STATE_FAILED] == 1
    assert snapshot["state_counts"][LEDGER_STATE_COMPLETED] == 0
    assert snapshot["failure_class_counts"]["FAILED_CALL"] == 1
    assert sum(snapshot["failure_class_counts"].values()) == 1
    assert snapshot["attempted_count"] == 1
    assert snapshot["failed_count"] == 1
    assert snapshot["succeeded_count"] == 0

    # A finalized entry cannot be finalized again (no second chance/retry).
    with pytest.raises(ScoringRunnerError):
        ledger.finalize_call(entry.ledger_id, status="SUCCEEDED")
    assert ledger.snapshot()["state_counts"][LEDGER_STATE_FAILED] == 1


# --- mock / real provenance separation ----------------------------------------


def test_mock_scorer_evidence_is_never_labelled_as_real(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "mock-ledger"
    result = harness.run(ledger_root=root)
    payload = result.to_dict()
    assert payload["real_scorer_calls"] == 0
    assert payload["summary"]["real_scorer_called"] == 0
    assert payload["rows"]
    assert all(row["real_scorer_called"] is False for row in payload["rows"])
    verify_sf1_result_payload(payload)

    # The mock run's published evidence also carries no real-call label.
    reloaded = _ledger(root).load_result(
        harness.approval().run_approval.approval_digest_sha256, result.run_id
    )
    assert reloaded["real_scorer_calls"] == 0
    assert reloaded["summary"]["real_scorer_called"] == 0
    assert all(row["real_scorer_called"] is False for row in reloaded["rows"])
