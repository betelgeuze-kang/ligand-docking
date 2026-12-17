"""Independent Wave 4 adversarial tests for the persistent call ledger.

Everything here is synthetic: the methanol fixture, mock scorers, and temporary
directories.  No real CASF data, receptor, ligand structure, or real scorer is
loaded or invoked.  These tests exercise only public runner/ledger entry points.
"""

from __future__ import annotations

import errno
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import external_scoring_runner as runner_module
from betelgeuze_engine_v2.docking.external_scoring_batch import SEAM_CONTRACT
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_REUSED,
    CALL_CAP_EXCEEDED,
    CALL_LEDGER_DUPLICATE_CALL,
    FAILED_CALL,
    FAILED_PERSISTENCE,
    FAILED_PRE_CALL,
    PERSISTENT_LEDGER_STATES,
    PersistentCallLedgerEntry,
    PersistentScoringCallLedger,
    ScoringRunnerError,
)
from tests.unit.r7_sf_wave3_fixtures import (
    NOW,
    batch_for,
    make_approval,
    make_binding,
    make_mock_scorer,
    make_runner,
    wave3_context,
)

SHA_A = "a" * 64
SHA_B = "b" * 64


def _assert_code(function, code: str) -> ScoringRunnerError:
    with pytest.raises(ScoringRunnerError) as excinfo:
        function()
    assert excinfo.value.code == code
    return excinfo.value


def _ledger(tmp_path: Path, name: str = "ledger") -> PersistentScoringCallLedger:
    return PersistentScoringCallLedger(tmp_path / name)


def _claim_kwargs(context, binding, approval) -> dict:
    return {
        "run_id": "run-budget-probe",
        "candidate_id": "original-1",
        "proposal_index": 0,
        "proposal_fingerprint_sha256": SHA_A,
        "context_fingerprint_sha256": context.fingerprint_sha256,
        "backend_id": binding.backend_id,
    }


def _json_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(path for path in directory.rglob("*.json") if path.is_file())


class _LedgerProbeScorer:
    """Seam-compatible mock that inspects the on-disk ledger at score time."""

    external_scorer_seam = SEAM_CONTRACT

    def __init__(self, context, binding, root: Path) -> None:
        self.scorer_id = context.scorer_id
        self.scorer_version = context.scorer_version
        self.config_fingerprint_sha256 = context.scorer_config_sha256
        self.backend_id = binding.backend_id
        self.receipt_sha256 = SHA_B
        self.root = root
        self.observations: list[dict] = []

    def score(self, proposal, *, context):
        entries = PersistentScoringCallLedger(self.root).entries
        self.observations.append(
            {
                "proposal_index": proposal.proposal_index,
                "states": [entry.state for entry in entries],
                "started_proposal_indices": [
                    entry.proposal_index
                    for entry in entries
                    if entry.state == "started"
                ],
            }
        )
        return -1.0


# ---------------------------------------------------------------------------
# Replay after simulated process restart
# ---------------------------------------------------------------------------


def test_persistent_run_replays_after_restart_and_rejects_approval_reuse(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    digest = approval.approval_digest_sha256
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)

    result = runner.run_sf0(approval, batch, now=NOW)
    assert scorer.call_count == 4
    assert ledger.snapshot()["entry_count"] == 4
    first_snapshot = ledger.snapshot()
    assert [entry.state for entry in ledger.entries] == ["completed"] * 4
    assert result.run_id == f"run-{digest[:24]}"

    # Simulate a fresh process: only the storage path survives.
    restarted = PersistentScoringCallLedger(root)
    assert restarted.entries == ledger.entries
    assert restarted.used_approvals == ledger.used_approvals
    assert restarted.snapshot() == first_snapshot
    assert restarted.state_counts() == {
        "completed": 4,
        "failed": 0,
        "not_run": 0,
        "started": 0,
    }
    assert restarted.failure_class_counts() == {
        FAILED_CALL: 0,
        FAILED_PERSISTENCE: 0,
        FAILED_PRE_CALL: 0,
    }
    loaded = restarted.load_result(digest, result.run_id)
    assert loaded == result.to_dict()
    assert len(loaded["rows"]) == 4

    replay_scorer = make_mock_scorer(context, binding)
    replay_runner = make_runner(
        context, binding, scorer=replay_scorer, ledger=restarted
    )
    _assert_code(lambda: replay_runner.run_sf0(approval, batch, now=NOW), APPROVAL_REUSED)
    assert replay_scorer.call_count == 0
    assert restarted.snapshot() == first_snapshot


def test_approval_reuse_rejected_by_in_memory_ledger_too():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    ledger = runner_module.ScoringCallLedger()
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)

    runner.run_sf0(approval, batch, now=NOW)
    assert scorer.call_count == 4
    replay_scorer = make_mock_scorer(context, binding)
    replay_runner = make_runner(
        context, binding, scorer=replay_scorer, ledger=ledger
    )
    _assert_code(
        lambda: replay_runner.run_sf0(approval, batch, now=NOW), APPROVAL_REUSED
    )
    assert replay_scorer.call_count == 0
    assert len(ledger.entries) == 4


# ---------------------------------------------------------------------------
# Concurrent claim/reservation races
# ---------------------------------------------------------------------------


def test_concurrent_claim_race_allows_exactly_one_winner(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    root = tmp_path / "ledger"
    worker_count = 6
    barrier = threading.Barrier(worker_count)

    def worker(index: int) -> tuple[str, str]:
        ledger = PersistentScoringCallLedger(root)
        barrier.wait(timeout=10)
        try:
            ledger.claim_approval(approval, run_id=f"run-race-{index}", now=NOW)
        except ScoringRunnerError as exc:
            return ("error", exc.code)
        except Exception as exc:  # noqa: BLE001 - surfaced in the assertion below
            return ("unexpected", f"{type(exc).__name__}: {exc}")
        return ("claimed", f"run-race-{index}")

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        outcomes = list(pool.map(worker, range(worker_count)))

    winners = [outcome for outcome in outcomes if outcome[0] == "claimed"]
    errors = [outcome for outcome in outcomes if outcome[0] == "error"]
    assert len(winners) == 1, outcomes
    assert len(errors) == worker_count - 1, outcomes
    assert {code for _, code in errors} == {APPROVAL_REUSED}
    fresh = PersistentScoringCallLedger(root)
    assert len(fresh.used_approvals) == 1
    assert fresh.used_approvals[0].run_id == winners[0][1]
    assert len(_json_files(root / "claims")) == 1
    assert fresh.entries == ()


def test_concurrent_reservation_race_respects_max_calls_cap(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(
        batch, binding, max_calls=3, approval_id="race-budget-approval"
    )
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    ledger.claim_approval(approval, run_id="run-budget", now=NOW)
    worker_count = 8
    barrier = threading.Barrier(worker_count)

    def worker(index: int) -> tuple[str, str]:
        local = PersistentScoringCallLedger(root)
        barrier.wait(timeout=10)
        try:
            entry = local.reserve_call(
                approval,
                run_id="run-budget",
                candidate_id=f"cand-{index}",
                proposal_index=index,
                proposal_fingerprint_sha256=SHA_A,
                context_fingerprint_sha256=context.fingerprint_sha256,
                backend_id=binding.backend_id,
            )
        except ScoringRunnerError as exc:
            return ("error", exc.code)
        except Exception as exc:  # noqa: BLE001
            return ("unexpected", f"{type(exc).__name__}: {exc}")
        return ("reserved", entry.ledger_id)

    with ThreadPoolExecutor(max_workers=worker_count) as pool:
        outcomes = list(pool.map(worker, range(worker_count)))

    reserved = [outcome for outcome in outcomes if outcome[0] == "reserved"]
    errors = [outcome for outcome in outcomes if outcome[0] == "error"]
    assert len(reserved) == 3, outcomes
    assert len(errors) == worker_count - 3, outcomes
    assert {code for _, code in errors} == {CALL_CAP_EXCEEDED}
    fresh = PersistentScoringCallLedger(root)
    entries = fresh.entries
    assert [entry.sequence for entry in entries] == [1, 2, 3]
    assert len({entry.ledger_id for entry in entries}) == 3
    assert len({entry.candidate_id for entry in entries}) == 3
    assert all(entry.state == "started" for entry in entries)
    assert fresh.state_counts()["started"] == 3
    assert len(_json_files(root / "calls")) == 3


# ---------------------------------------------------------------------------
# Persistence failures
# ---------------------------------------------------------------------------


def test_ledger_root_that_is_a_file_fails_closed(tmp_path):
    not_a_directory = tmp_path / "not-a-directory"
    not_a_directory.write_text("blocked", encoding="utf-8")
    _assert_code(
        lambda: PersistentScoringCallLedger(not_a_directory), FAILED_PERSISTENCE
    )


def test_unusable_claims_directory_rejects_before_any_scorer_call(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    root = tmp_path / "ledger"
    root.mkdir()
    (root / "claims").write_text("this is a file, not a directory", encoding="utf-8")
    ledger = PersistentScoringCallLedger(root)
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)

    # Wave 5 F1 fix: a claims path that is a regular file is a storage failure
    # (FAILED_PERSISTENCE), never a duplicate-approval signal.  It still rejects
    # before any scorer call.
    _assert_code(lambda: runner.run_sf0(approval, batch, now=NOW), FAILED_PERSISTENCE)
    assert scorer.call_count == 0
    assert not (root / "calls").exists()
    assert not (root / "results").exists()
    assert not _json_files(root)


@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root bypasses directory permission bits",
)
def test_unwritable_ledger_root_rejects_before_any_scorer_call(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    root = tmp_path / "ledger"
    root.mkdir()
    ledger = PersistentScoringCallLedger(root)
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)
    root.chmod(0o500)
    try:
        _assert_code(
            lambda: runner.run_sf0(approval, batch, now=NOW), FAILED_PERSISTENCE
        )
        assert scorer.call_count == 0
        assert not _json_files(root)
    finally:
        root.chmod(0o700)


def test_partial_claim_write_does_not_free_approval_for_replay(
    tmp_path, monkeypatch
):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)

    def fail_fsync(_descriptor):
        raise OSError(errno.EIO, "simulated fsync failure")

    with monkeypatch.context() as patch:
        patch.setattr(runner_module.os, "fsync", fail_fsync)
        _assert_code(
            lambda: runner.run_sf0(approval, batch, now=NOW), FAILED_PERSISTENCE
        )
    assert scorer.call_count == 0
    assert ledger.entries == ()

    # The exclusive-created claim record is deliberately never removed, so a
    # partially synced claim cannot allow the approval to be spent twice.
    fresh = PersistentScoringCallLedger(root)
    _assert_code(
        lambda: fresh.claim_approval(
            approval, run_id="run-after-failed-write", now=NOW
        ),
        APPROVAL_REUSED,
    )
    replay_scorer = make_mock_scorer(context, binding)
    replay_runner = make_runner(
        context, binding, scorer=replay_scorer, ledger=fresh
    )
    _assert_code(
        lambda: replay_runner.run_sf0(approval, batch, now=NOW), APPROVAL_REUSED
    )
    assert replay_scorer.call_count == 0


def test_finalize_failure_keeps_started_reservation_durable(tmp_path, monkeypatch):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    ledger.claim_approval(approval, run_id="run-1", now=NOW)
    entry = ledger.reserve_call(
        approval,
        **{**_claim_kwargs(context, binding, approval), "run_id": "run-1"},
    )
    assert entry.state == "started"
    assert entry.status == "ATTEMPTED"

    def fail_replace(_source, _target):
        raise OSError(errno.EIO, "simulated replace failure")

    with monkeypatch.context() as patch:
        patch.setattr(runner_module.os, "replace", fail_replace)
        _assert_code(
            lambda: ledger.finalize_call(entry.ledger_id, status="SUCCEEDED"),
            FAILED_PERSISTENCE,
        )
    assert not list((root / "calls").rglob("*.tmp"))
    fresh = PersistentScoringCallLedger(root)
    assert len(fresh.entries) == 1
    assert fresh.entries[0].state == "started"
    assert fresh.entries[0].status == "ATTEMPTED"
    assert fresh.state_counts()["started"] == 1

    # A later successful finalize can record the persistence failure class.
    finalized = fresh.finalize_call(
        entry.ledger_id,
        status="FAILED",
        error_code=FAILED_PERSISTENCE,
        error_message="simulated persistence failure",
        failure_class=FAILED_PERSISTENCE,
    )
    assert finalized.state == "failed"
    assert fresh.state_counts() == {
        "completed": 0,
        "failed": 1,
        "not_run": 0,
        "started": 0,
    }
    assert fresh.failure_class_counts()[FAILED_PERSISTENCE] == 1


def test_atomic_result_publish_failure_keeps_previous_result_intact(
    tmp_path, monkeypatch
):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    digest = approval.approval_digest_sha256
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)
    result = runner.run_sf0(approval, batch, now=NOW)
    original = ledger.load_result(digest, result.run_id)

    def fail_replace(_source, _target):
        raise OSError(errno.EIO, "simulated replace failure")

    with monkeypatch.context() as patch:
        patch.setattr(runner_module.os, "replace", fail_replace)
        _assert_code(lambda: ledger.publish_result(result), FAILED_PERSISTENCE)
    assert ledger.load_result(digest, result.run_id) == original
    results_dir = root / "results" / digest
    assert list(results_dir.glob("*.tmp")) == []
    assert len(_json_files(results_dir)) == 1


# ---------------------------------------------------------------------------
# Budget reservation ordering and states
# ---------------------------------------------------------------------------


def test_reservation_is_durable_before_scorer_call_and_cap_marks_not_run(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(
        batch, binding, max_calls=2, approval_id="budget-probe-approval"
    )
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    scorer = _LedgerProbeScorer(context, binding, root)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)

    result = runner.run_sf0(approval, batch, now=NOW)
    assert len(scorer.observations) == 2
    assert scorer.observations[0] == {
        "proposal_index": 0,
        "states": ["started"],
        "started_proposal_indices": [0],
    }
    assert scorer.observations[1] == {
        "proposal_index": 1,
        "states": ["completed", "started"],
        "started_proposal_indices": [1],
    }
    assert [row.row_status for row in result.rows] == [
        "PASS",
        "PASS",
        "NOT_RUN",
        "NOT_RUN",
    ]
    assert [row.error_code for row in result.rows[2:]] == [
        "CALL_CAP_EXCEEDED",
        "CALL_CAP_EXCEEDED",
    ]
    assert result.call_attempted_count == 2
    fresh = PersistentScoringCallLedger(root)
    entries = fresh.entries
    assert [entry.state for entry in entries] == ["completed", "completed"]
    assert fresh.state_counts() == {
        "completed": 2,
        "failed": 0,
        "not_run": 2,
        "started": 0,
    }
    assert fresh.failure_class_counts()[FAILED_CALL] == 0


def test_reservation_requires_prior_claim_and_rejects_duplicate_candidate(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    ledger = _ledger(tmp_path)
    kwargs = _claim_kwargs(context, binding, approval)

    _assert_code(
        lambda: ledger.reserve_call(approval, **kwargs), APPROVAL_REUSED
    )
    ledger.claim_approval(approval, run_id="run-budget-probe", now=NOW)
    entry = ledger.reserve_call(approval, **kwargs)
    assert entry.state == "started"
    _assert_code(
        lambda: ledger.reserve_call(approval, **kwargs), CALL_LEDGER_DUPLICATE_CALL
    )


def test_state_and_failure_class_accounting_from_persisted_result(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    digest = approval.approval_digest_sha256
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    scorer = make_mock_scorer(
        context, binding, fail_proposal_indices=frozenset({1})
    )
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)
    result = runner.run_sf0(approval, batch, now=NOW)

    assert [row.row_status for row in result.rows] == [
        "PASS",
        "FAILED",
        "PASS",
        "PASS",
    ]
    assert result.rows[1].error_code == "SCORER_RAISED"
    fresh = PersistentScoringCallLedger(root)
    entries = fresh.entries
    assert [entry.state for entry in entries] == [
        "completed",
        "failed",
        "completed",
        "completed",
    ]
    assert entries[1].failure_class == FAILED_CALL
    assert fresh.state_counts() == {
        "completed": 3,
        "failed": 1,
        "not_run": 0,
        "started": 0,
    }
    assert fresh.failure_class_counts() == {
        FAILED_CALL: 1,
        FAILED_PERSISTENCE: 0,
        FAILED_PRE_CALL: 0,
    }
    # A mid-run scorer failure does not drop the successful rows or the remaining
    # candidates; the whole result is published and survives reload.
    loaded = fresh.load_result(digest, result.run_id)
    assert [row["row_status"] for row in loaded["rows"]] == [
        "PASS",
        "FAILED",
        "PASS",
        "PASS",
    ]
    assert fresh.snapshot()["result_count"] == 1


def test_partial_result_publish_is_preserved_and_reload_verified(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    digest = approval.approval_digest_sha256
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    ledger.claim_approval(approval, run_id="run-partial", now=NOW)
    partial = {
        "contract": "r7-sf-external-scoring-run-result/1.0.0",
        "run_id": "run-partial",
        "approval": approval.to_dict(),
        "rows": [
            {"row_status": "PASS", "call_attempted": True},
            {"row_status": "FAILED", "call_attempted": False},
        ],
    }
    published = ledger.publish_result(digest, "run-partial", partial)
    assert published == partial
    fresh = PersistentScoringCallLedger(root)
    assert fresh.load_result(digest, "run-partial") == partial
    assert fresh.snapshot()["result_count"] == 1
    # The published partial rows are accounted without requiring ledger entries.
    assert fresh.state_counts() == {
        "completed": 0,
        "failed": 2,
        "not_run": 0,
        "started": 0,
    }
    assert fresh.failure_class_counts() == {
        FAILED_CALL: 1,
        FAILED_PERSISTENCE: 0,
        FAILED_PRE_CALL: 1,
    }


def test_pre_call_not_run_and_persistence_failure_classes(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    digest = approval.approval_digest_sha256
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    ledger.claim_approval(approval, run_id="run-states", now=NOW)
    # An explicit partial payload exercises all post-call accounting branches:
    # a failed pre-call row, a not-run row, and an attempted row whose ledger
    # record is missing from this approval's ledger.
    payload = {
        "rows": [
            {"row_status": "FAILED", "call_attempted": False},
            {"row_status": "NOT_RUN", "call_attempted": False},
            {"row_status": "FAILED", "call_attempted": True},
        ]
    }
    ledger.publish_result(digest, "run-states", payload)
    assert ledger.state_counts() == {
        "completed": 0,
        "failed": 2,
        "not_run": 1,
        "started": 0,
    }
    assert ledger.failure_class_counts() == {
        FAILED_CALL: 1,
        FAILED_PERSISTENCE: 0,
        FAILED_PRE_CALL: 1,
    }


def test_persistent_entry_rejects_not_run_state_and_missing_failure_class():
    context = wave3_context()
    binding = make_binding(context)
    approval = make_approval(batch_for(context), binding)
    entry = PersistentCallLedgerEntry(
        ledger_id="call-000001",
        run_id="run-1",
        approval_id=approval.approval_id,
        approval_digest_sha256=approval.approval_digest_sha256,
        target_id=approval.target_id,
        candidate_id="original-1",
        proposal_index=0,
        proposal_fingerprint_sha256=SHA_A,
        context_fingerprint_sha256=context.fingerprint_sha256,
        backend_id=binding.backend_id,
        status="ATTEMPTED",
        error_code=None,
        error_message=None,
        contract="r7-sf-external-scoring-call-ledger/1.0.0",
        state="started",
        failure_class=None,
        sequence=1,
        persistent_contract="r7-sf-external-scoring-persistent-call/1.0.0",
    )
    assert entry.state in PERSISTENT_LEDGER_STATES
    with pytest.raises(ScoringRunnerError) as excinfo:
        PersistentCallLedgerEntry(
            **{**entry.__dict__, "state": "not_run"}
        )
    assert excinfo.value.code == "APPROVAL_INVALID"
    with pytest.raises(ScoringRunnerError) as excinfo:
        PersistentCallLedgerEntry(
            **{**entry.__dict__, "state": "failed", "failure_class": None}
        )
    assert excinfo.value.code == "APPROVAL_INVALID"
    with pytest.raises(ScoringRunnerError) as excinfo:
        PersistentCallLedgerEntry(
            **{**entry.__dict__, "state": "started", "failure_class": FAILED_CALL}
        )
    assert excinfo.value.code == "APPROVAL_INVALID"


def test_corrupted_claim_and_result_records_fail_closed(tmp_path):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding)
    digest = approval.approval_digest_sha256
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    scorer = make_mock_scorer(context, binding)
    runner = make_runner(context, binding, scorer=scorer, ledger=ledger)
    result = runner.run_sf0(approval, batch, now=NOW)

    claim_file = root / "claims" / f"{digest}.json"
    claim_file.write_text("{not valid json", encoding="utf-8")
    fresh = PersistentScoringCallLedger(root)
    _assert_code(lambda: fresh.used_approvals, FAILED_PERSISTENCE)
    _assert_code(
        lambda: fresh.claim_approval(approval, run_id="run-2", now=NOW),
        APPROVAL_REUSED,
    )

    result_file = next((root / "results" / digest).glob("*.json"))
    result_file.write_text("{not valid json", encoding="utf-8")
    fresh2 = PersistentScoringCallLedger(root)
    _assert_code(
        lambda: fresh2.load_result(digest, result.run_id), FAILED_PERSISTENCE
    )
    _assert_code(lambda: fresh2.snapshot(), FAILED_PERSISTENCE)

    # Structurally invalid but parseable JSON is still rejected by the
    # accounting path that consumes published rows.
    result_file.write_text(json.dumps({"rows": "not-a-list"}), encoding="utf-8")
    fresh3 = PersistentScoringCallLedger(root)
    _assert_code(lambda: fresh3.snapshot(), FAILED_PERSISTENCE)
    assert len(_json_files(root / "results" / digest)) == 1
