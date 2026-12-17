"""Independent Wave 5 QA: call cap, resource caps, accounting, persistence, replay.

Synthetic only.  No native extension, no real scorer, no CASF data.
The shared synthetic harness lives in
``tests/unit/test_r7_independent_wave5_approval.py`` (allowed deliverable) and
is imported read-only; nothing here weakens that module's assertions.

Wave 6 contract revision (lead-approved 2026-12-15): scorer exceptions and
contract violations stop the run on the first failed call, publish a partial
result that preserves the requested denominator, and re-raise.  The Wave 6
accounting matrix is documented in ``docs/r7/R7-INDEPENDENT-QA-WAVE6.md``.
"""

from __future__ import annotations

import dataclasses

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    SF1_MAX_CALLS,
    SF1_MAX_RSS_BYTES,
    SF1_MAX_WALL_SECONDS,
    ApprovalMismatchError,
    ResourceSnapshot,
    Sf1ContextError,
    Sf1LedgerError,
    Sf1ResourceLimitError,
    Sf1ScoringRunResult,
    verify_sf1_result_payload,
)
from betelgeuze_engine_v2.docking.external_real_scorer_adapter import (
    RealScorerCallBlockedError,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    CALL_CAP_EXCEEDED,
    FAILED_CALL,
    FAILED_PRE_CALL,
    LEDGER_STATE_COMPLETED,
    LEDGER_STATE_STARTED,
    PersistentScoringCallLedger,
    ScoringRunnerError,
)
from tests.unit.r7_sf_fixtures import (
    METHANOL_COORDINATES,
    SHA_D,
    pose_input,
)
from tests.unit.r7_sf_wave3_fixtures import NOW
from tests.unit.test_r7_independent_wave5_approval import _Harness

# ---------------------------------------------------------------------------
# Local synthetic seams (clock / resource measurement / scorer behaviour)
# ---------------------------------------------------------------------------


class FakeMonitor:
    """Injectable resource monitor with scripted snapshots."""

    def __init__(self, *, wall=0.0, rss=0, on_snapshot=None):
        self.wall = wall
        self.rss = rss
        self.on_snapshot = on_snapshot
        self.started = 0
        self.stopped = 0
        self.snapshot_calls = 0

    def start(self):
        self.started += 1

    def snapshot(self):
        self.snapshot_calls += 1
        if self.on_snapshot is not None:
            self.on_snapshot(self.snapshot_calls, self)
        return ResourceSnapshot(wall_seconds=self.wall, rss_bytes=self.rss)

    def stop(self):
        self.stopped += 1


def _factory(harness, behaviour):
    """Build a scoring factory; behaviour(pose) -> ScoreResult or raises."""

    def factory(request):
        del request
        harness.factory_calls += 1

        def scorer(pose, context):
            del context
            harness.scorer_calls += 1
            return behaviour(pose)

        return scorer

    return factory


def _score(_pose):
    return entry.ScoreResult(42.0)


def _shifted_candidates(harness, *, count):
    out = list(harness.candidates)
    for index in range(len(out), count):
        out.append(
            pose_input(
                harness.context,
                candidate_id=f"original-{index + 1}",
                coordinates=tuple(
                    (x + 3.0 * index, y, z) for x, y, z in METHANOL_COORDINATES
                ),
                proposal_index=index,
            )
        )
    return tuple(out)


def _ledger(root):
    return PersistentScoringCallLedger(root)


def _partial_payload(root):
    """Load and verify the partial result published on a stopped run.

    Wave 6 stops on the first failed call and preserves the attempted rows, so
    the denominator stays requested=4 while not_run reflects the unattempted
    candidates.
    """
    ledger = _ledger(root)
    claim = ledger.used_approvals[0]
    loaded = ledger.load_result(claim.approval_digest_sha256, claim.run_id)
    verify_sf1_result_payload(loaded)
    return ledger, loaded


def expected_ids(harness):
    return [candidate.candidate_id for candidate in harness.candidates]


# ---------------------------------------------------------------------------
# Call cap (<= 4)
# ---------------------------------------------------------------------------


def test_default_cap_is_four_calls():
    assert SF1_MAX_CALLS == 4


def test_fifth_candidate_is_refused_before_any_scorer_call(tmp_path):
    harness = _Harness(tmp_path)
    five = _shifted_candidates(harness, count=5)
    exc = None
    with pytest.raises(ApprovalMismatchError) as caught:
        harness.run(
            request=harness.request(five),
            approval=harness.approval(five),
            ledger_root=tmp_path / "five-ledger",
        )
    exc = caught.value
    assert exc.code == "CANDIDATE_SET_MISMATCH"
    assert "exactly 4" in exc.message
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0
    assert not (tmp_path / "five-ledger").exists()


def test_approval_max_calls_above_four_is_refused(tmp_path):
    harness = _Harness(tmp_path)
    approval = harness.approval(max_calls=5)
    with pytest.raises(ApprovalMismatchError) as exc:
        harness.run(approval=approval, ledger_root=tmp_path / "cap5-ledger")
    assert exc.value.code in {"APPROVAL_MAX_CALLS_INVALID", "APPROVAL_INVALID"}
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0
    assert not (tmp_path / "cap5-ledger").exists()


def test_ledger_enforces_call_cap_on_fifth_reservation(tmp_path):
    harness = _Harness(tmp_path)
    approval = harness.approval()
    run_approval = approval.run_approval
    ledger = _ledger(tmp_path / "cap-ledger")
    run_id = "sf1-run-cap"
    ledger.claim_approval(run_approval, run_id=run_id, now=NOW)
    for index in range(4):
        ledger.reserve_call(
            run_approval,
            run_id=run_id,
            candidate_id=f"candidate-{index}",
            proposal_index=index,
            proposal_fingerprint_sha256=SHA_D,
            context_fingerprint_sha256=run_approval.context_fingerprint_sha256,
            backend_id=run_approval.backend_id,
        )
    with pytest.raises(ScoringRunnerError) as exc:
        ledger.reserve_call(
            run_approval,
            run_id=run_id,
            candidate_id="candidate-4",
            proposal_index=4,
            proposal_fingerprint_sha256=SHA_D,
            context_fingerprint_sha256=run_approval.context_fingerprint_sha256,
            backend_id=run_approval.backend_id,
        )
    assert exc.value.code == CALL_CAP_EXCEEDED
    assert len(ledger.entries) == 4
    assert harness.scorer_calls == 0


# ---------------------------------------------------------------------------
# Resource caps (wall clock and RSS) via injected monitor
# ---------------------------------------------------------------------------


def test_wall_clock_cap_rejects_before_ledger_or_scorer(tmp_path):
    harness = _Harness(tmp_path)
    monitor = FakeMonitor(wall=SF1_MAX_WALL_SECONDS + 0.001, rss=1024)
    root = tmp_path / "wall-ledger"
    with pytest.raises(Sf1ResourceLimitError) as exc:
        harness.run(ledger_root=root, monitor=monitor)
    assert exc.value.code == "WALL_CLOCK_LIMIT"
    assert exc.value.wall_seconds == SF1_MAX_WALL_SECONDS + 0.001
    assert exc.value.rss_bytes == 1024
    assert exc.value.completed_rows == ()
    assert exc.value.attempted == 0
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0
    assert not root.exists()
    assert monitor.started == 1
    assert monitor.stopped == 1


def test_rss_cap_rejects_before_ledger_or_scorer(tmp_path):
    harness = _Harness(tmp_path)
    monitor = FakeMonitor(wall=0.1, rss=SF1_MAX_RSS_BYTES + 1)
    root = tmp_path / "rss-ledger"
    with pytest.raises(Sf1ResourceLimitError) as exc:
        harness.run(ledger_root=root, monitor=monitor)
    assert exc.value.code == "RSS_LIMIT"
    assert exc.value.rss_bytes == SF1_MAX_RSS_BYTES + 1
    assert exc.value.completed_rows == ()
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0
    assert not root.exists()
    assert monitor.stopped == 1


def test_exact_boundaries_are_allowed_and_recorded(tmp_path):
    harness = _Harness(tmp_path)
    monitor = FakeMonitor(wall=SF1_MAX_WALL_SECONDS, rss=SF1_MAX_RSS_BYTES)
    result = harness.run(ledger_root=tmp_path / "boundary-ledger", monitor=monitor)
    assert result.summary["requested_candidates"] == 4
    assert result.summary["scored"] == 4
    assert result.summary["failed"] == 0
    assert result.summary["not_run"] == 0
    assert result.summary["denominator_preserved"] is True
    resource = dict(result.resource)
    assert resource["max_calls"] == 4
    assert resource["max_wall_seconds"] == 300.0
    assert resource["max_rss_bytes"] == 4 * 1024**3
    assert resource["monitor"] == "FakeMonitor"
    assert resource["initial"] == {
        "wall_seconds": SF1_MAX_WALL_SECONDS,
        "rss_bytes": SF1_MAX_RSS_BYTES,
    }
    assert monitor.stopped == 1
    assert harness.scorer_calls == 4


def test_mid_run_wall_breach_preserves_completed_rows(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "mid-ledger"

    def breach(step, monitor):
        # snapshots: 1 initial, 2 after claim, 3 loop top, 4 post-first-row
        if step >= 4:
            monitor.wall = SF1_MAX_WALL_SECONDS + 0.5

    monitor = FakeMonitor(on_snapshot=breach)
    with pytest.raises(Sf1ResourceLimitError) as exc:
        harness.run(ledger_root=root, monitor=monitor)
    error = exc.value
    assert error.code == "WALL_CLOCK_LIMIT"
    assert harness.factory_calls == 1
    assert harness.scorer_calls == 1
    assert error.attempted == 1
    assert len(error.completed_rows) == 1
    assert error.completed_rows[0].candidate_id == "original-1"
    assert error.completed_rows[0].row_status == "SCORED"
    # the completed call is durably finalized (succeeded, no result published)
    ledger = _ledger(root)
    entries = ledger.entries
    assert len(entries) == 1
    assert entries[0].candidate_id == "original-1"
    assert entries[0].status == "SUCCEEDED"
    assert entries[0].state == LEDGER_STATE_COMPLETED
    assert monitor.stopped == 1
    # only one of four candidates was attempted: no partial result was published
    base = harness.approval().run_approval
    assert base is not None
    assert not list((root / "results").glob("*.json"))


def test_mid_run_rss_breach_is_classified_rss(tmp_path):
    harness = _Harness(tmp_path)

    def breach(step, monitor):
        if step >= 4:
            monitor.rss = SF1_MAX_RSS_BYTES + 4096

    monitor = FakeMonitor(on_snapshot=breach)
    with pytest.raises(Sf1ResourceLimitError) as exc:
        harness.run(ledger_root=tmp_path / "mid-rss", monitor=monitor)
    assert exc.value.code == "RSS_LIMIT"
    assert exc.value.rss_bytes == SF1_MAX_RSS_BYTES + 4096
    assert exc.value.attempted == 1
    assert harness.scorer_calls == 1


# ---------------------------------------------------------------------------
# Scorer exception accounting and denominator preservation
# ---------------------------------------------------------------------------


def test_scorer_exception_is_accounted_without_losing_denominator(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "exc-ledger"

    def behaviour(pose):
        if pose.candidate_id == "original-2":
            raise RuntimeError("synthetic scorer failure")
        return entry.ScoreResult(42.0)

    with pytest.raises(RuntimeError, match="synthetic scorer failure"):
        harness.run(
            ledger_root=root,
            scorer_factory=_factory(harness, behaviour),
        )
    # Wave 6 stops on the first failed call and publishes a partial result with
    # the original denominator; no candidate after the failure is attempted.
    assert harness.factory_calls == 1
    assert harness.scorer_calls == 2
    ledger, partial = _partial_payload(root)
    assert partial["summary"]["requested_candidates"] == 4
    assert partial["summary"]["attempted"] == 2
    assert partial["summary"]["scored"] == 1
    assert partial["summary"]["failed"] == 1
    assert partial["summary"]["not_run"] == 2
    assert partial["summary"]["denominator_preserved"] is True
    assert partial["summary"]["failure_reasons"] == {"SCORER_RAISED": 1}
    assert partial["summary"]["real_scorer_called"] == 0
    assert partial["real_scorer_calls"] == 0
    accounting = partial["call_accounting"]
    assert accounting["calls_reserved"] == 2
    assert accounting["calls_started"] == 2
    assert accounting["calls_completed"] == 1
    assert accounting["calls_failed"] == 1
    assert accounting["calls_not_run"] == 2
    assert accounting["calls_budget_consumed"] == 2
    assert accounting["calls_pre_call_blocked"] == 0
    assert accounting["real_scorer_calls"] == 0
    rows = partial["rows"]
    assert [row["candidate_id"] for row in rows] == ["original-1", "original-2"]
    assert [row["source_kind"] for row in rows] == [
        "ORIGINAL_POSE",
        "ORIGINAL_POSE",
    ]
    assert [row["call_sequence"] for row in rows] == [1, 2]
    failed = rows[1]
    assert failed["score_status"] == "NOT_SCORED"
    assert failed["row_status"] == "FAILED"
    assert failed["score"] is None
    assert failed["score_binary64_hex"] is None
    assert failed["error_code"] == "SCORER_RAISED"
    assert "RuntimeError: synthetic scorer failure" in failed["error_message"]
    assert failed["call_attempted"] is True
    assert failed["real_scorer_called"] is False
    assert ledger.state_counts()[LEDGER_STATE_COMPLETED] == 1
    # F8 regression (fixed by Agent B): SF-1 rows carry call_ledger_id and each
    # attempted call is accounted exactly once.
    counts = ledger.failure_class_counts()
    assert counts.get(FAILED_CALL) == 1
    assert counts.get(FAILED_PRE_CALL, 0) == 0
    assert ledger.state_counts()["failed"] == 1
    entries = ledger.entries
    assert len(entries) == 2
    ledger_ids = {item.ledger_id for item in entries}
    assert all(row["call_ledger_id"] in ledger_ids for row in rows)
    assert [row["call_ledger_id"] for row in rows] == [
        item.ledger_id for item in entries
    ]


def test_scorer_exception_message_is_bounded(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "bounded-ledger"

    def behaviour(_pose):
        raise RuntimeError("x" * 2000)

    with pytest.raises(RuntimeError):
        harness.run(
            ledger_root=root,
            scorer_factory=_factory(harness, behaviour),
        )
    assert harness.scorer_calls == 1
    ledger, partial = _partial_payload(root)
    assert partial["summary"]["attempted"] == 1
    assert partial["summary"]["failed"] == 1
    assert partial["summary"]["not_run"] == 3
    assert len(partial["rows"]) == 1
    row = partial["rows"][0]
    assert len(row["error_message"]) == 500
    assert row["error_message"].startswith("RuntimeError: ")
    # F7 regression (fixed by Agent B): one 500-char truncation rule for both
    # result rows and the persistent ledger entry.
    assert len(ledger.entries) == 1
    assert all(len(item.error_message or "") == 500 for item in ledger.entries)
    assert [item.error_message for item in ledger.entries] == [row["error_message"]]


def test_non_score_result_is_a_contract_violation(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "contract-ledger"

    def behaviour(_pose):
        return object()  # not a ScoreResult

    with pytest.raises(entry.Sf1ScorerError) as exc:
        harness.run(
            ledger_root=root,
            scorer_factory=_factory(harness, behaviour),
        )
    assert exc.value.code == "SCORE_CONTRACT_VIOLATION"
    assert harness.scorer_calls == 1
    ledger, partial = _partial_payload(root)
    assert partial["summary"]["attempted"] == 1
    assert partial["summary"]["failed"] == 1
    assert partial["summary"]["scored"] == 0
    assert partial["summary"]["not_run"] == 3
    assert partial["summary"]["failure_reasons"] == {"SCORE_CONTRACT_VIOLATION": 1}
    assert len(partial["rows"]) == 1
    row = partial["rows"][0]
    assert row["error_code"] == "SCORE_CONTRACT_VIOLATION"
    assert row["score"] is None
    accounting = partial["call_accounting"]
    assert accounting["calls_started"] == 1
    assert accounting["calls_failed"] == 1
    assert accounting["calls_completed"] == 0
    assert accounting["calls_contract_violations"] == 1
    assert accounting["real_scorer_calls"] == 0
    assert ledger.state_counts()["failed"] == 1
    assert ledger.state_counts()[LEDGER_STATE_COMPLETED] == 0


def test_real_scorer_blocked_error_records_pre_call_failure(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "blocked-ledger"

    def factory(request):
        del request
        harness.factory_calls += 1

        def blocked(pose, context):
            del pose, context
            harness.scorer_calls += 1
            raise RealScorerCallBlockedError()

        return blocked

    with pytest.raises(RealScorerCallBlockedError):
        harness.run(ledger_root=root, scorer_factory=factory)
    ledger = _ledger(root)
    entries = ledger.entries
    assert len(entries) == 1
    assert entries[0].status == "FAILED"
    assert entries[0].error_code == "REAL_SCORER_CALL_BLOCKED"
    assert ledger.failure_class_counts().get(FAILED_PRE_CALL) == 1
    assert not list((root / "results").glob("*.json"))
    assert harness.scorer_calls == 1


def test_mock_scorer_result_never_claims_a_real_call(tmp_path):
    harness = _Harness(tmp_path)
    result = harness.run(ledger_root=tmp_path / "mock-ledger")
    assert harness.scorer_calls == 4
    assert result.real_scorer_calls == 0
    assert result.summary["real_scorer_called"] == 0
    assert all(row.real_scorer_called is False for row in result.rows)
    payload = result.to_dict()
    assert verify_sf1_result_payload(payload)["summary"]["real_scorer_called"] == 0


# ---------------------------------------------------------------------------
# Duplicate pose policy and result verification arithmetic
# ---------------------------------------------------------------------------


def test_duplicate_pose_is_refused_before_any_scorer_call(tmp_path):
    harness = _Harness(tmp_path)
    first = harness.candidates[0]
    duplicate = dataclasses.replace(first, candidate_id="duplicate-1")
    candidates = (first, duplicate, harness.candidates[1], harness.candidates[2])
    approval = harness.approval(candidates)
    root = tmp_path / "dup-ledger"
    with pytest.raises(Sf1ContextError) as exc:
        harness.run(
            request=harness.request(candidates),
            approval=approval,
            ledger_root=root,
        )
    assert exc.value.code == "DUPLICATE_POSE"
    assert "original-1" in exc.value.message
    assert "duplicate-1" in exc.value.message
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0
    assert not root.exists()


def test_published_result_matches_ledger_reload_and_verifier(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "reload-ledger"
    result = harness.run(ledger_root=root)
    ledger = _ledger(root)
    claim = ledger.used_approvals[0]
    loaded = ledger.load_result(claim.approval_digest_sha256, claim.run_id)
    assert loaded == result.to_dict()
    assert loaded["result_sha256"] == result.result_sha256
    assert verify_sf1_result_payload(loaded)["summary"] == dict(result.summary)
    assert ledger.state_counts()[LEDGER_STATE_COMPLETED] == 4
    assert all(
        entry.status == "SUCCEEDED" and entry.state == LEDGER_STATE_COMPLETED
        for entry in ledger.entries
    )
    # recomputing the result without its digest produces the same digest
    rebuilt = Sf1ScoringRunResult(
        contract=result.contract,
        run_id=result.run_id,
        target_id=result.target_id,
        context_fingerprint_sha256=result.context_fingerprint_sha256,
        candidate_set_sha256=result.candidate_set_sha256,
        selection_sha256=result.selection_sha256,
        scorer_identity_sha256=result.scorer_identity_sha256,
        code_sha256=result.code_sha256,
        approval=result.approval,
        approval_digest_sha256=result.approval_digest_sha256,
        scorer_identity_status=result.scorer_identity_status,
        rows=result.rows,
        summary=result.summary,
        resource=result.resource,
        real_scorer_calls=result.real_scorer_calls,
        call_accounting=result.call_accounting,
    )
    assert rebuilt.result_sha256 == result.result_sha256


def test_result_verifier_rejects_tampered_digest_and_denominators(tmp_path):
    harness = _Harness(tmp_path)
    result = harness.run(ledger_root=tmp_path / "verify-ledger")
    good = result.to_dict()

    tampered = dict(good)
    tampered["target_id"] = "other-target"
    with pytest.raises(Sf1ContextError) as exc:
        verify_sf1_result_payload(tampered)
    assert "digest does not match" in exc.value.message

    dropped = dataclasses.replace(result, rows=result.rows[:-1], result_sha256=None)
    with pytest.raises(Sf1ContextError) as exc:
        verify_sf1_result_payload(dropped.to_dict())
    assert "attempted" in exc.value.message

    undercounted = dataclasses.replace(
        result,
        summary={**dict(result.summary), "scored": 3},
        result_sha256=None,
    )
    with pytest.raises(Sf1ContextError) as exc:
        verify_sf1_result_payload(undercounted.to_dict())
    assert "scored + failed must equal attempted" in exc.value.message

    row_mismatch = dataclasses.replace(
        result,
        summary={**dict(result.summary), "scored": 2, "failed": 2},
        result_sha256=None,
    )
    with pytest.raises(Sf1ContextError) as exc:
        verify_sf1_result_payload(row_mismatch.to_dict())
    assert "scored does not match rows" in exc.value.message

    forged_denominator = dataclasses.replace(
        result,
        summary={**dict(result.summary), "requested_candidates": 5},
        result_sha256=None,
    )
    with pytest.raises(Sf1ContextError) as exc:
        verify_sf1_result_payload(forged_denominator.to_dict())
    assert "denominator" in exc.value.message

    real_claim = dataclasses.replace(
        result,
        summary={**dict(result.summary), "real_scorer_called": 1},
        result_sha256=None,
    )
    with pytest.raises(Sf1ContextError) as exc:
        verify_sf1_result_payload(real_claim.to_dict())
    assert "real_scorer_called" in exc.value.message


# ---------------------------------------------------------------------------
# Persistence failures as a distinct error class
# ---------------------------------------------------------------------------


def test_ledger_root_that_is_a_file_is_a_persistence_error(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "not-a-directory"
    root.write_text("blocked", encoding="utf-8")
    with pytest.raises(Sf1LedgerError) as exc:
        harness.run(ledger_root=root)
    assert exc.value.code == "FAILED_PERSISTENCE"
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0


def test_missing_ledger_root_is_a_persistence_error(tmp_path):
    harness = _Harness(tmp_path)
    with pytest.raises(Sf1LedgerError) as exc:
        entry.run_approved_sf1_scoring(
            harness.request(),
            harness.approval(),
            ledger_root=None,
            scorer_factory=lambda request: (_ for _ in ()).throw(
                AssertionError("factory must not be resolved")
            ),
            clock=lambda: NOW,
        )
    assert exc.value.code == "FAILED_PERSISTENCE"
    assert "ledger_root" in exc.value.message


def test_claims_path_collision_is_refused_before_any_scorer_call(tmp_path):
    # Wave 4 finding F1 (claims path being a regular file misreported
    # APPROVAL_REUSED) was fixed by Agent B in Wave 5: the ledger now reports
    # a persistence error, which the entry surfaces as Sf1LedgerError.
    harness = _Harness(tmp_path)
    root = tmp_path / "collision-ledger"
    root.mkdir()
    (root / "claims").write_text("not a directory", encoding="utf-8")
    with pytest.raises(Sf1LedgerError) as exc:
        harness.run(ledger_root=root)
    assert exc.value.code == "FAILED_PERSISTENCE"
    assert "claims path is not a directory" in exc.value.message
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0


# ---------------------------------------------------------------------------
# Replay after crash
# ---------------------------------------------------------------------------


def test_replay_after_crash_refuses_and_does_not_rescore(tmp_path):
    harness = _Harness(tmp_path)
    root = tmp_path / "crash-ledger"

    def crash(pose):
        raise KeyboardInterrupt("synthetic crash during scorer call")

    with pytest.raises(KeyboardInterrupt):
        harness.run(
            ledger_root=root,
            scorer_factory=_factory(harness, crash),
        )
    ledger = _ledger(root)
    entries = ledger.entries
    assert len(entries) == 1
    assert entries[0].candidate_id == "original-1"
    assert entries[0].state == LEDGER_STATE_STARTED
    assert not list((root / "results").glob("*.json"))
    assert harness.scorer_calls == 1

    # replay the same approval in a fresh harness (process restart surrogate)
    harness.factory_calls = 0
    harness.scorer_calls = 0
    with pytest.raises(ApprovalMismatchError) as exc:
        harness.run(ledger_root=root)
    assert "APPROVAL_REUSED" in exc.value.message
    assert harness.factory_calls == 0
    assert harness.scorer_calls == 0
    assert len(_ledger(root).entries) == 1


def test_ledger_accounting_links_published_sf1_rows(tmp_path):
    # F8 regression: a 3-scored / 1-failed run must report exactly one
    # FAILED_CALL, one failed state, and three completed states.
    harness = _Harness(tmp_path)

    def behaviour(pose):
        if pose.candidate_id == "original-2":
            raise RuntimeError("synthetic scorer failure")
        return entry.ScoreResult(42.0)

    with pytest.raises(RuntimeError):
        harness.run(
            ledger_root=tmp_path / "link-ledger",
            scorer_factory=_factory(harness, behaviour),
        )
    ledger, partial = _partial_payload(tmp_path / "link-ledger")
    assert ledger.failure_class_counts().get(FAILED_CALL) == 1
    # Wave 6 partial publication: one completed and one failed call before stop.
    assert ledger.state_counts()[LEDGER_STATE_COMPLETED] == 1
    assert ledger.state_counts()["failed"] == 1
    assert [row["row_status"] for row in partial["rows"]] == ["SCORED", "FAILED"]


def test_ledger_persists_bounded_scorer_error_message(tmp_path):
    # F7 regression: the persistent ledger entry applies the same 500-char
    # bound as the result row.
    harness = _Harness(tmp_path)

    def behaviour(_pose):
        raise RuntimeError("x" * 2000)

    with pytest.raises(RuntimeError):
        harness.run(
            ledger_root=tmp_path / "bounded-entry-ledger",
            scorer_factory=_factory(harness, behaviour),
        )
    assert harness.scorer_calls == 1
    ledger, partial = _partial_payload(tmp_path / "bounded-entry-ledger")
    assert len(ledger.entries) == 1
    assert all(len(item.error_message or "") <= 500 for item in ledger.entries)
    assert [item.error_message for item in ledger.entries] == [
        partial["rows"][0]["error_message"]
    ]
