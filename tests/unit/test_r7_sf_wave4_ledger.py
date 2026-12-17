"""Wave 4 tests for the durable single-use scoring ledger (mock scorer only)."""

from __future__ import annotations

import concurrent.futures
import json
import shutil
import threading

import pytest

from betelgeuze_engine_v2.docking import external_scoring_runner as runner_module
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    FAILED,
    NOT_RUN,
    PASS,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_REUSED,
    CALL_CAP_EXCEEDED,
    CALL_LEDGER_DUPLICATE_CALL,
    FAILED_CALL,
    FAILED_PERSISTENCE,
    FAILED_PRE_CALL,
    LEDGER_STATE_COMPLETED,
    LEDGER_STATE_FAILED,
    LEDGER_STATE_NOT_RUN,
    LEDGER_STATE_STARTED,
    LedgerStorageError,
    PERSISTENT_FAILURE_CLASSES,
    PERSISTENT_LEDGER_CONTRACT,
    PERSISTENT_LEDGER_STATES,
    PersistentScoringCallLedger,
    ScoringRunnerError,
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
    wave3_context,
)


def _approval_and_batch(*, max_calls=4, approval_id="wave4-approval-1"):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(
        batch,
        binding,
        max_calls=max_calls,
        approval_id=approval_id,
    )
    return context, binding, batch, approval


def _ledger(tmp_path, name="ledger"):
    return PersistentScoringCallLedger(tmp_path / name)


def _assert_error(callable_, code):
    with pytest.raises(ScoringRunnerError) as excinfo:
        callable_()
    assert excinfo.value.code == code
    return excinfo.value


def _reserve(ledger, approval, context, binding, candidate, run_id):
    return ledger.reserve_call(
        approval,
        run_id=run_id,
        candidate_id=candidate.candidate_id,
        proposal_index=candidate.proposal_index,
        proposal_fingerprint_sha256=candidate.candidate_identity_sha256,
        context_fingerprint_sha256=context.fingerprint_sha256,
        backend_id=binding.backend_id,
    )


def test_restart_replay_rejection_and_reload(tmp_path):
    context, binding, batch, approval = _approval_and_batch()
    ledger = _ledger(tmp_path)
    runner = make_runner(
        context, binding, scorer=make_mock_scorer(context, binding), ledger=ledger
    )
    result = runner.run_sf0(approval, batch, now=NOW)
    digest = approval.approval_digest_sha256
    assert digest is not None
    assert ledger.is_consumed(digest)
    assert len(ledger.entries) == 4
    assert all(entry.state == LEDGER_STATE_COMPLETED for entry in ledger.entries)

    # A fresh instance simulates restarting the process: all state comes from disk.
    restarted = _ledger(tmp_path, "ledger")
    assert restarted.is_consumed(digest)
    assert len(restarted.entries) == 4
    assert restarted.load_result(digest, result.run_id) == result.to_dict()
    restarted_runner = make_runner(
        context,
        binding,
        scorer=make_mock_scorer(context, binding),
        ledger=restarted,
    )
    _assert_error(
        lambda: restarted_runner.run_sf0(approval, batch, now=NOW),
        APPROVAL_REUSED,
    )


def test_exclusive_claim_race_single_winner(tmp_path):
    _context, _binding, _batch, approval = _approval_and_batch()
    root = tmp_path / "ledger"
    root.mkdir()
    workers = 8
    barrier = threading.Barrier(workers)

    def claim(index):
        ledger = PersistentScoringCallLedger(root)
        barrier.wait()
        try:
            ledger.claim_approval(
                approval, run_id=f"race-run-{index}", now=NOW
            )
        except ScoringRunnerError as exc:
            return exc.code
        return "claimed"

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(claim, range(workers)))
    assert outcomes.count("claimed") == 1
    assert outcomes.count(APPROVAL_REUSED) == workers - 1
    assert len(_ledger(tmp_path).used_approvals) == 1


def test_reservation_visible_before_finalize_and_budget(tmp_path):
    context, binding, _batch, approval = _approval_and_batch(max_calls=1)
    candidates = four_candidates(context)
    ledger = _ledger(tmp_path)
    ledger.claim_approval(approval, run_id="reserve-run", now=NOW)
    entry = _reserve(ledger, approval, context, binding, candidates[0], "reserve-run")
    assert entry.state == LEDGER_STATE_STARTED
    assert entry.failure_class is None
    assert entry.sequence == 1
    assert ledger.entries_for_approval(approval.approval_digest_sha256)[0].state == (
        LEDGER_STATE_STARTED
    )

    # Restart sees the reservation before any finalize; budget is already consumed.
    restarted = _ledger(tmp_path)
    assert [e.state for e in restarted.entries] == [LEDGER_STATE_STARTED]
    _assert_error(
        lambda: _reserve(
            restarted, approval, context, binding, candidates[1], "reserve-run"
        ),
        CALL_CAP_EXCEEDED,
    )
    _assert_error(
        lambda: _reserve(
            restarted, approval, context, binding, candidates[0], "reserve-run"
        ),
        CALL_LEDGER_DUPLICATE_CALL,
    )
    finalized = restarted.finalize_call(entry.ledger_id, status="SUCCEEDED")
    assert finalized.state == LEDGER_STATE_COMPLETED
    assert finalized.failure_class is None


def test_runner_accounting_completed_and_not_run(tmp_path):
    context, binding, batch, approval = _approval_and_batch(max_calls=2)
    ledger = _ledger(tmp_path)
    runner = make_runner(
        context, binding, scorer=make_mock_scorer(context, binding), ledger=ledger
    )
    result = runner.run_sf0(approval, batch, now=NOW)
    digest = approval.approval_digest_sha256
    assert digest is not None
    assert [row.row_status for row in result.rows].count(PASS) == 2
    assert [row.row_status for row in result.rows].count(NOT_RUN) == 2
    assert ledger.state_counts(digest) == {
        LEDGER_STATE_STARTED: 0,
        LEDGER_STATE_COMPLETED: 2,
        LEDGER_STATE_FAILED: 0,
        LEDGER_STATE_NOT_RUN: 2,
    }
    snapshot = _ledger(tmp_path).snapshot()
    assert snapshot["persistent_contract"] == PERSISTENT_LEDGER_CONTRACT
    assert snapshot["state_counts"] == {
        LEDGER_STATE_STARTED: 0,
        LEDGER_STATE_COMPLETED: 2,
        LEDGER_STATE_FAILED: 0,
        LEDGER_STATE_NOT_RUN: 2,
    }
    assert snapshot["failure_class_counts"] == {
        FAILED_CALL: 0,
        FAILED_PERSISTENCE: 0,
        FAILED_PRE_CALL: 0,
    }
    assert snapshot["succeeded_count"] == 2
    assert snapshot["attempted_count"] == 2
    assert snapshot["result_count"] == 1
    assert "storage_path" not in snapshot
    assert set(snapshot["state_counts"]) == {
        LEDGER_STATE_STARTED,
        LEDGER_STATE_COMPLETED,
        LEDGER_STATE_FAILED,
        LEDGER_STATE_NOT_RUN,
    }
    assert set(snapshot["failure_class_counts"]) == set(
        PERSISTENT_FAILURE_CLASSES
    )


def test_runner_cancelled_call_is_failed_failure_class(tmp_path):
    context, binding, batch, approval = _approval_and_batch(max_calls=2)
    ledger = _ledger(tmp_path)
    scorer = RecordingCancellingScorer(context, binding, cancel_indices=(0,))
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)
    result = runner.run_sf0(approval, batch, now=NOW)
    digest = approval.approval_digest_sha256
    assert [row.row_status for row in result.rows].count(FAILED) == 1
    assert ledger.state_counts(digest) == {
        LEDGER_STATE_STARTED: 0,
        LEDGER_STATE_COMPLETED: 1,
        LEDGER_STATE_FAILED: 1,
        LEDGER_STATE_NOT_RUN: 2,
    }
    assert ledger.failure_class_counts(digest) == {
        FAILED_CALL: 1,
        FAILED_PERSISTENCE: 0,
        FAILED_PRE_CALL: 0,
    }


def test_finalize_failure_classes_and_manual_accounting(tmp_path):
    context, binding, _batch, approval = _approval_and_batch()
    candidates = four_candidates(context)
    ledger = _ledger(tmp_path)
    digest = approval.approval_digest_sha256
    assert digest is not None
    run_id = "accounting-run"
    ledger.claim_approval(approval, run_id=run_id, now=NOW)
    entries = [
        _reserve(ledger, approval, context, binding, candidate, run_id)
        for candidate in candidates
    ]
    completed = ledger.finalize_call(entries[0].ledger_id, status="SUCCEEDED")
    persistence_failed = ledger.finalize_call(
        entries[1].ledger_id,
        status="FAILED",
        error_code="SIMULATED_PERSISTENCE",
        error_message="simulated persistence failure class",
        failure_class=FAILED_PERSISTENCE,
    )
    cancelled = ledger.finalize_call(
        entries[2].ledger_id,
        status="CANCELLED",
        error_code="CALL_CANCELLED",
        error_message="cancelled",
    )
    final_cancelled = ledger.finalize_call(
        entries[3].ledger_id,
        status="CANCELLED",
        error_code="CALL_CANCELLED",
        error_message="cancelled before publication",
    )
    assert persistence_failed.failure_class == FAILED_PERSISTENCE
    assert cancelled.failure_class == FAILED_CALL
    assert final_cancelled.failure_class == FAILED_CALL

    payload = {
        "run_id": run_id,
        "approval": {"approval_digest_sha256": digest},
        "rows": [
            {
                "row_status": PASS,
                "call_ledger_id": completed.ledger_id,
                "call_attempted": True,
            },
            {
                "row_status": FAILED,
                "call_ledger_id": persistence_failed.ledger_id,
                "call_attempted": True,
            },
            {
                "row_status": FAILED,
                "call_attempted": False,
            },
            {"row_status": NOT_RUN},
        ],
    }
    published = ledger.publish_result(digest, run_id, payload)
    assert published == payload
    assert _ledger(tmp_path).load_result(digest, run_id) == payload

    expected_states = {
        LEDGER_STATE_STARTED: 0,
        LEDGER_STATE_COMPLETED: 1,
        LEDGER_STATE_FAILED: 4,
        LEDGER_STATE_NOT_RUN: 1,
    }
    expected_failures = {
        FAILED_CALL: 2,
        FAILED_PERSISTENCE: 1,
        FAILED_PRE_CALL: 1,
    }
    restarted = _ledger(tmp_path)
    assert restarted.state_counts(digest) == expected_states
    assert restarted.failure_class_counts(digest) == expected_failures
    snapshot = restarted.snapshot()
    assert snapshot["state_counts"] == expected_states
    assert snapshot["failure_class_counts"] == expected_failures


def test_atomic_publish_failure_preserves_prior_result(tmp_path, monkeypatch):
    context, binding, batch, approval = _approval_and_batch(max_calls=2)
    ledger = _ledger(tmp_path)
    runner = make_runner(
        context, binding, scorer=make_mock_scorer(context, binding), ledger=ledger
    )
    result = runner.run_sf0(approval, batch, now=NOW)
    digest = approval.approval_digest_sha256
    assert digest is not None
    original = ledger.load_result(digest, result.run_id)
    assert original == result.to_dict()

    def fail_replace(_source, _target):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(runner_module.os, "replace", fail_replace)
    _assert_error(lambda: ledger.publish_result(result), FAILED_PERSISTENCE)
    monkeypatch.undo()
    assert ledger.load_result(digest, result.run_id) == original
    results_dir = ledger.result_path(digest, result.run_id).parent
    assert [p.name for p in results_dir.iterdir() if p.suffix == ".tmp"] == []


def test_partial_result_can_be_published_and_reloaded(tmp_path):
    context, binding, batch, approval = _approval_and_batch(
        max_calls=1, approval_id="wave4-partial-approval"
    )
    ledger = _ledger(tmp_path)
    digest = approval.approval_digest_sha256
    assert digest is not None
    run_id = "partial-run"
    ledger.claim_approval(approval, run_id=run_id, now=NOW)
    candidate = four_candidates(context)[0]
    entry = _reserve(ledger, approval, context, binding, candidate, run_id)
    ledger.finalize_call(entry.ledger_id, status="SUCCEEDED")
    partial = {
        "run_id": run_id,
        "approval": {"approval_digest_sha256": digest},
        "rows": [
            {
                "row_status": PASS,
                "call_ledger_id": entry.ledger_id,
                "call_attempted": True,
            },
            {
                "row_status": NOT_RUN,
                "error_code": "CALL_CAP_EXCEEDED",
            },
        ],
    }
    ledger.publish_result(digest, run_id, partial)
    restarted = _ledger(tmp_path)
    assert restarted.load_result(digest, run_id) == partial
    assert restarted.state_counts(digest) == {
        LEDGER_STATE_STARTED: 0,
        LEDGER_STATE_COMPLETED: 1,
        LEDGER_STATE_FAILED: 0,
        LEDGER_STATE_NOT_RUN: 1,
    }


def test_persistence_failure_before_call_blocks_scorer(tmp_path):
    context, binding, batch, approval = _approval_and_batch()
    ledger = _ledger(tmp_path)
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)
    (ledger.path / "calls").write_text("not a directory", encoding="utf-8")
    error = _assert_error(
        lambda: runner.run_sf0(approval, batch, now=NOW), FAILED_PERSISTENCE
    )
    assert "ledger record" in error.message
    assert scorer.call_count == 0
    digest = approval.approval_digest_sha256
    assert digest is not None
    assert ledger.is_consumed(digest)
    with pytest.raises(LedgerStorageError):
        ledger.entries
    # The consumed approval cannot be replayed after the persistence failure.
    (ledger.path / "calls").unlink()
    scorer_after = make_mock_scorer(context, binding)
    runner_after = make_runner(
        context, binding, scorer=scorer_after, ledger=_ledger(tmp_path)
    )
    _assert_error(
        lambda: runner_after.run_sf0(approval, batch, now=NOW), APPROVAL_REUSED
    )
    assert scorer_after.call_count == 0


def test_finalize_persistence_failure_leaves_started_record(tmp_path, monkeypatch):
    context, binding, batch, approval = _approval_and_batch()
    ledger = _ledger(tmp_path)
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)

    def fail_replace(_path, _payload):
        raise ScoringRunnerError(
            FAILED_PERSISTENCE, "simulated finalize persistence failure"
        )

    monkeypatch.setattr(ledger, "_atomic_replace_json", fail_replace)
    _assert_error(lambda: runner.run_sf0(approval, batch, now=NOW), FAILED_PERSISTENCE)
    assert scorer.call_count == 1
    restart = _ledger(tmp_path)
    assert len(restart.entries) == 1
    assert restart.entries[0].status == "ATTEMPTED"
    assert restart.entries[0].state == LEDGER_STATE_STARTED
    assert restart.state_counts() == {
        LEDGER_STATE_STARTED: 1,
        LEDGER_STATE_COMPLETED: 0,
        LEDGER_STATE_FAILED: 0,
        LEDGER_STATE_NOT_RUN: 0,
    }
    assert restart.is_consumed(approval.approval_digest_sha256)
    # A restarted run cannot replay the consumed approval or duplicate the call.
    _assert_error(
        lambda: make_runner(
            context,
            binding,
            scorer=make_mock_scorer(context, binding),
            ledger=restart,
        ).run_sf0(approval, batch, now=NOW),
        APPROVAL_REUSED,
    )


def test_deterministic_snapshot_and_claim_json(tmp_path):
    _context, _binding, _batch, approval = _approval_and_batch()
    digest = approval.approval_digest_sha256
    assert digest is not None
    snapshots = []
    claim_texts = []
    for _iteration in range(2):
        ledger_root = tmp_path / "ledger-deterministic"
        if ledger_root.exists():
            shutil.rmtree(ledger_root)
        ledger = PersistentScoringCallLedger(ledger_root)
        consumption = ledger.claim_approval(
            approval, run_id="deterministic-run", now=NOW
        )
        assert consumption.consumed_at_utc == "2026-01-01T12:00:00Z"
        ledger.reserve_call(
            approval,
            run_id="deterministic-run",
            candidate_id="original-1",
            proposal_index=0,
            proposal_fingerprint_sha256=digest,
            context_fingerprint_sha256=approval.context_fingerprint_sha256,
            backend_id=approval.backend_id,
        )
        snapshots.append(ledger.snapshot())
        claim_texts.append(
            (ledger.path / "claims" / f"{digest}.json").read_text(encoding="utf-8")
        )
    assert snapshots[0] == snapshots[1]
    assert snapshots[0]["snapshot_sha256"] == snapshots[1]["snapshot_sha256"]
    assert claim_texts[0] == claim_texts[1]
    # Canonical JSON uses sorted keys and compact separators.
    parsed = json.loads(claim_texts[0])
    assert claim_texts[0] == json.dumps(
        parsed, sort_keys=True, separators=(",", ":")
    )
    assert set(PERSISTENT_LEDGER_STATES) == {
        LEDGER_STATE_STARTED,
        LEDGER_STATE_COMPLETED,
        LEDGER_STATE_FAILED,
        LEDGER_STATE_NOT_RUN,
    }
