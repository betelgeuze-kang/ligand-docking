"""Wave 5 SF-1 real-scorer entry point tests (mock scorer only)."""

from __future__ import annotations

import copy
import json

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking.external_pose_adapter import ORIGINAL_POSE
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ApprovalMismatchError,
    ApprovalMissingError,
    RealScorerCallBlockedError,
    Sf1ContextError,
    Sf1ExecutionApproval,
    Sf1LedgerError,
    Sf1ResourceLimitError,
    Sf1ScorerError,
    Sf1ScoringRequest,
    ScoreResult,
    load_execution_approval,
    run_approved_sf1_scoring,
    verify_scorer_identity,
    verify_sf1_result_payload,
)
from betelgeuze_engine_v2.docking.external_scoring_batch import (
    make_external_pose_input,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    FAILED_CALL,
    LEDGER_STATE_COMPLETED,
    PersistentScoringCallLedger,
    ScoringRunnerError,
)
from betelgeuze_engine_v2.docking.external_synthetic_target_context import (
    Sf1SyntheticFixture,
    SyntheticLigandAtom,
    build_synthetic_shared_context,
    default_1gpk_fixture,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    SELECTION_CANDIDATE_IDS,
    fixed_clock,
    make_execution_approval,
    make_request,
    mock_scorer,
    prepared_target,
    synthetic_context,
)


def _run(
    request,
    approval,
    tmp_path,
    *,
    scorer_factory=None,
    monitor=None,
    clock=fixed_clock,
    ledger_name="ledger",
):
    if scorer_factory is None:
        scorer, calls = mock_scorer()
        factory = lambda req: scorer  # noqa: E731
    else:
        calls = []
        factory = scorer_factory
    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=tmp_path / ledger_name,
        scorer_factory=factory,
        clock=clock,
        resource_monitor=monitor if monitor is not None else FakeResourceMonitor(0.01, 1024),
    )
    return result, calls


def _blocking_factory(seen):
    def factory(request):
        seen.append(request)
        raise AssertionError("scorer factory must not be called")

    return factory


def test_missing_approval_raises_before_scorer_and_ledger(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    seen = []
    with pytest.raises(ApprovalMissingError) as info:
        run_approved_sf1_scoring(
            request,
            None,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "APPROVAL_MISSING"
    assert seen == []
    assert not (tmp_path / "ledger").exists()


def test_malformed_and_forged_approvals_refused_before_scorer(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    seen = []
    forged = make_execution_approval(request, prepared).to_dict()
    forged["selection_sha256"] = "0" * 64
    malformed = {"contract": "r7-sf1-execution-approval/1.0.0"}
    for approval in (malformed, forged, "not json", 17):
        with pytest.raises(ApprovalMismatchError):
            run_approved_sf1_scoring(
                request,
                approval,
                ledger_root=tmp_path / "ledger",
                scorer_factory=_blocking_factory(seen),
                clock=fixed_clock,
                resource_monitor=FakeResourceMonitor(),
            )
    assert seen == []
    assert not (tmp_path / "ledger").exists()


def test_selection_sha_mismatch_refused(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(
        request, prepared, selection_sha256="1" * 64
    )
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "SELECTION_MISMATCH"
    assert seen == []


def test_reordered_selection_ids_refused(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    reordered = tuple(reversed(SELECTION_CANDIDATE_IDS))
    approval = make_execution_approval(
        request, prepared, selection_candidate_ids=reordered
    )
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "SELECTION_MISMATCH"
    assert seen == []


def test_candidate_swap_reorder_refused(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    swapped = Sf1ScoringRequest(
        prepared_target=prepared,
        candidates=tuple(reversed(shared.candidates)),
        selection_sha256=request.selection_sha256,
        selection_candidate_ids=SELECTION_CANDIDATE_IDS,
    )
    approval = make_execution_approval(swapped, prepared)
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            swapped,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "SELECTION_MISMATCH"
    assert seen == []


def test_candidate_from_mixed_context_refused(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    base = default_1gpk_fixture()
    modified_fixture = Sf1SyntheticFixture(
        receptor_atoms=base.receptor_atoms,
        ligand_atoms=tuple(
            SyntheticLigandAtom(
                atom.atom_name,
                atom.element,
                atom.formal_charge,
                atom.partial_charge
                + (0.001 if atom.atom_name == "C1" else (-0.001 if atom.atom_name == "H1" else 0.0)),
            )
            for atom in base.ligand_atoms
        ),
        ligand_bonds=base.ligand_bonds,
        pocket_receptor_indices=base.pocket_receptor_indices,
        proposals=base.proposals,
        protonation_policy=base.protonation_policy,
        charge_model=base.charge_model,
        coordinate_frame_id=base.coordinate_frame_id,
        net_formal_charge=base.net_formal_charge,
        target_name=base.target_name,
    )
    other = build_synthetic_shared_context("1gpk", fixture=modified_fixture)
    assert other.digest_sha256 != shared.digest_sha256
    mixed = shared.candidates[:3] + (other.candidates[0],)
    with pytest.raises(Sf1ContextError) as info:
        Sf1ScoringRequest(
            prepared_target=prepared,
            candidates=mixed,
            selection_sha256=request.selection_sha256,
            selection_candidate_ids=SELECTION_CANDIDATE_IDS,
        )
    assert info.value.code == "CONTEXT_MISMATCH"


def test_code_sha_mismatch_refused(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared, code_sha256="0" * 64)
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "CODE_MISMATCH"
    assert seen == []


def test_scorer_identity_mismatch_refused(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(
        request, prepared, scorer_identity_sha256="0" * 64
    )
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "SCORER_IDENTITY_MISMATCH"
    assert seen == []


def test_max_calls_must_equal_four(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    run_approval = __import__(
        "tests.unit.r7_sf_wave5_fixtures", fromlist=["make_run_approval"]
    ).make_run_approval(request, prepared, max_calls=5)
    from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
        entry_module_source_sha256,
    )

    approval = Sf1ExecutionApproval.create(
        run_approval,
        selection_sha256=request.selection_sha256,
        selection_candidate_ids=request.selection_candidate_ids,
        code_sha256=entry_module_source_sha256(),
        scorer_identity_sha256=prepared.scorer_pin.identity_sha256,
    )
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "APPROVAL_MAX_CALLS_INVALID"
    assert seen == []


def test_three_candidate_request_refused(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    short_request = Sf1ScoringRequest(
        prepared_target=prepared,
        candidates=shared.candidates[:3],
        selection_sha256=request.selection_sha256,
        selection_candidate_ids=SELECTION_CANDIDATE_IDS[:3],
    )
    approval = make_execution_approval(short_request, prepared)
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            short_request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "CANDIDATE_SET_MISMATCH"
    assert seen == []


def test_five_candidate_request_refused(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    extra = make_external_pose_input(
        context=shared.context,
        candidate_id="1gpk_999",
        coordinates=tuple((x + 2.0, y + 2.0, z + 2.0) for x, y, z in shared.candidates[0].coordinates),
        elements=shared.fixture.elements(),
        source_kind=ORIGINAL_POSE,
        source_receipt_sha256=None,
        atom_mapping=tuple(range(len(shared.fixture.ligand_atoms))),
        coordinate_frame_id=shared.context.reference.coordinate_frame_id,
        proposal_index=4,
        units="angstrom",
    )
    five = Sf1ScoringRequest(
        prepared_target=prepared,
        candidates=shared.candidates + (extra,),
        selection_sha256=request.selection_sha256,
        selection_candidate_ids=SELECTION_CANDIDATE_IDS + ("1gpk_999",),
    )
    approval = make_execution_approval(five, prepared)
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            five,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "CANDIDATE_SET_MISMATCH"
    assert seen == []


def test_duplicate_pose_refused_before_scorer(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    duplicate = make_external_pose_input(
        context=shared.context,
        candidate_id="1gpk_999",
        coordinates=shared.candidates[1].coordinates,
        elements=shared.fixture.elements(),
        source_kind=ORIGINAL_POSE,
        source_receipt_sha256=None,
        atom_mapping=tuple(range(len(shared.fixture.ligand_atoms))),
        coordinate_frame_id=shared.context.reference.coordinate_frame_id,
        proposal_index=2,
        units="angstrom",
    )
    candidates = (
        shared.candidates[0],
        shared.candidates[1],
        duplicate,
        shared.candidates[3],
    )
    dup_request = Sf1ScoringRequest(
        prepared_target=prepared,
        candidates=candidates,
        selection_sha256=request.selection_sha256,
        selection_candidate_ids=(
            "1gpk_159",
            "1gpk_182",
            "1gpk_999",
            "1gpk_231",
        ),
    )
    approval = make_execution_approval(dup_request, prepared)
    seen = []
    with pytest.raises(Sf1ContextError) as info:
        run_approved_sf1_scoring(
            dup_request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "DUPLICATE_POSE"
    assert seen == []


def test_happy_path_four_calls_exact(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    result, calls = _run(request, approval, tmp_path)
    assert len(calls) == 4
    assert [c[0] for c in calls] == list(SELECTION_CANDIDATE_IDS)
    assert result.summary["requested_candidates"] == 4
    assert result.summary["attempted"] == 4
    assert result.summary["scored"] == 4
    assert result.summary["failed"] == 0
    assert result.summary["real_scorer_called"] == 0
    assert result.summary["denominator_preserved"] is True
    assert result.real_scorer_calls == 0
    assert all(row.score_status == "SCORED" for row in result.rows)
    assert [row.proposal_index for row in result.rows] == [0, 1, 2, 3]
    assert all(row.real_scorer_called is False for row in result.rows)

    # One approval is single-use: a fresh ledger instance replays from disk.
    with pytest.raises(ApprovalMismatchError):
        _run(request, approval, tmp_path, ledger_name="ledger")


def test_restart_replay_after_success_is_refused(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    result, calls = _run(request, approval, tmp_path)
    assert len(calls) == 4
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    assert ledger.is_consumed(
        approval.run_approval.approval_digest_sha256
    )
    seen = []
    with pytest.raises(ApprovalMismatchError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert "APPROVAL_REUSED" in str(info.value)
    assert seen == []


def test_attempt_before_approval_then_valid_approval(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    with pytest.raises(ApprovalMissingError):
        run_approved_sf1_scoring(
            request,
            None,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory([]),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert not (tmp_path / "ledger").exists()
    approval = make_execution_approval(request, prepared)
    result, calls = _run(request, approval, tmp_path)
    assert len(calls) == 4
    assert result.summary["scored"] == 4


def test_scorer_raises_preserves_denominators(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    calls = []

    def scorer(pose, context):
        calls.append(pose.candidate_id)
        if len(calls) >= 2:
            raise RuntimeError("mock scorer exploded")
        return ScoreResult(score=1.25)

    with pytest.raises(RuntimeError, match="mock scorer exploded"):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=lambda req: scorer,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    # Wave 6 stops on the first failure and persists the partial result.
    assert len(calls) == 2
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    run_id = f"sf1-run-{approval.approval_digest_sha256[:16]}"
    result = ledger.load_result(
        approval.run_approval.approval_digest_sha256, run_id
    )
    assert result["summary"]["requested_candidates"] == 4
    assert result["summary"]["attempted"] == 2
    assert result["summary"]["scored"] == 1
    assert result["summary"]["failed"] == 1
    assert result["summary"]["not_run"] == 2
    assert result["summary"]["failure_reasons"] == {"SCORER_RAISED": 1}
    failed = [row for row in result["rows"] if row["row_status"] == "FAILED"]
    assert len(failed) == 1
    assert failed[0]["score"] is None
    assert failed[0]["score_status"] == "NOT_SCORED"
    assert failed[0]["candidate_id"] == "1gpk_182"


def test_non_score_result_is_contract_violation(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    calls = []

    def scorer(pose, context):
        calls.append(pose.candidate_id)
        return 123.0

    with pytest.raises(Sf1ScorerError, match="SCORE_CONTRACT_VIOLATION"):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=lambda req: scorer,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    # Wave 6 stops on the first contract violation and persists partial rows.
    assert len(calls) == 1
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    run_id = f"sf1-run-{approval.approval_digest_sha256[:16]}"
    result = ledger.load_result(
        approval.run_approval.approval_digest_sha256, run_id
    )
    assert result["summary"]["scored"] == 0
    assert result["summary"]["failed"] == 1
    assert result["summary"]["not_run"] == 3
    assert result["summary"]["failure_reasons"] == {"SCORE_CONTRACT_VIOLATION": 1}
    assert result["call_accounting"]["calls_started"] == 1
    assert result["call_accounting"]["calls_completed"] == 0
    assert result["call_accounting"]["calls_failed"] == 1
    assert result["call_accounting"]["calls_not_run"] == 3


def test_blocked_default_scorer_raises_and_never_returns(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared, ledger_root=tmp_path / "ledger")
    with pytest.raises(RealScorerCallBlockedError):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    states = ledger.state_counts(approval.run_approval.approval_digest_sha256)
    assert states["failed"] >= 1
    assert ledger.failure_class_counts(
        approval.run_approval.approval_digest_sha256
    )["FAILED_PRE_CALL"] >= 1


def test_ledger_storage_failure_is_persistence_not_approval_reused(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    root = tmp_path / "ledger"
    root.mkdir()
    (root / "claims").write_text("not a directory", encoding="utf-8")
    seen = []
    with pytest.raises(Sf1LedgerError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=root,
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "FAILED_PERSISTENCE"
    assert "APPROVAL_REUSED" not in str(info.value)
    assert seen == []


def test_persist_raises_during_result_publication(tmp_path, monkeypatch):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    original = PersistentScoringCallLedger.publish_result

    def failing_publish(self, *args, **kwargs):
        raise ScoringRunnerError("FAILED_PERSISTENCE", "disk full (mock)")

    monkeypatch.setattr(PersistentScoringCallLedger, "publish_result", failing_publish)
    scorer, calls = mock_scorer()
    with pytest.raises(Sf1LedgerError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=lambda req: scorer,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert info.value.code == "FAILED_PERSISTENCE"
    assert len(calls) == 4
    monkeypatch.setattr(PersistentScoringCallLedger, "publish_result", original)


def test_wall_clock_limit_before_any_call(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    seen = []
    with pytest.raises(Sf1ResourceLimitError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(300.001, 1024),
        )
    assert info.value.code == "WALL_CLOCK_LIMIT"
    assert seen == []
    assert not (tmp_path / "ledger").exists()


def test_rss_limit_before_any_call(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    seen = []
    with pytest.raises(Sf1ResourceLimitError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(0.01, 4 * 1024 ** 3 + 1),
        )
    assert info.value.code == "RSS_LIMIT"
    assert seen == []
    assert not (tmp_path / "ledger").exists()


def test_wall_clock_limit_mid_run_preserves_attempted(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)

    class IncrementingMonitor:
        def __init__(self):
            self.calls = 0
            self.started = False

        def start(self):
            self.started = True

        def snapshot(self):
            from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
                ResourceSnapshot,
            )

            self.calls += 1
            # initial check (1), after claim (2), before call 1 (3), ...: trip
            # the budget after the first two calls completed.
            return ResourceSnapshot(
                wall_seconds=0.01 if self.calls < 8 else 301.0,
                rss_bytes=1024,
            )

        def stop(self):
            self.started = False

    monitor = IncrementingMonitor()
    calls = []

    def scorer(pose, context):
        calls.append(pose.candidate_id)
        return ScoreResult(score=2.0)

    with pytest.raises(Sf1ResourceLimitError) as info:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=lambda req: scorer,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert info.value.code == "WALL_CLOCK_LIMIT"
    assert 1 <= len(calls) <= 4


def test_approval_json_roundtrip_and_loader(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    path = tmp_path / "approval.json"
    path.write_text(approval.to_json(), encoding="utf-8")
    loaded = load_execution_approval(path)
    assert isinstance(loaded, Sf1ExecutionApproval)
    assert loaded.approval_digest_sha256 == approval.approval_digest_sha256
    assert loaded.to_json() == approval.to_json()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["selection_sha256"] == approval.selection_sha256
    assert payload["run_approval"]["scope"] == "SF-1"


def test_scorer_identity_verified_and_unavailable(tmp_path):
    shared = synthetic_context()
    prepared = prepared_target(tmp_path, context=shared)
    verification = verify_scorer_identity(prepared.scorer_pin)
    assert verification.status == "VERIFIED"
    assert verification.pin_identity_sha256 == prepared.scorer_pin.identity_sha256

    # Remove the pinned extension file: status becomes UNAVAILABLE (not imported).
    extension = tmp_path / "betelgeuze_engine_v2_native.synthetic.so"
    extension.unlink()
    unavailable = verify_scorer_identity(prepared.scorer_pin)
    assert unavailable.status == "UNAVAILABLE"


def test_scorer_identity_mismatch_after_file_change(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    extension = tmp_path / "betelgeuze_engine_v2_native.synthetic.so"
    extension.write_bytes(b"tampered extension bytes")
    seen = []
    with pytest.raises(ApprovalMismatchError):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "ledger",
            scorer_factory=_blocking_factory(seen),
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    assert seen == []


def test_scorer_factory_called_once_for_four_calls(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    scorer, calls = mock_scorer()
    factories = []

    def factory(req):
        factories.append(req)
        return scorer

    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=tmp_path / "ledger",
        scorer_factory=factory,
        clock=fixed_clock,
        resource_monitor=FakeResourceMonitor(),
    )
    assert len(factories) == 1
    assert factories[0] is request
    assert len(calls) == 4
    assert result.summary["scored"] == 4


# ---------------------------------------------------------------------------
# Wave 5 QA follow-ups F6/F7/F8: accounting links, bounded errors, revalidation
# ---------------------------------------------------------------------------


def test_result_rows_link_call_ledger_entries_and_account_once(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    calls = []

    def factory(req):
        def scorer(pose, context):
            calls.append((pose.candidate_id, context.fingerprint_sha256))
            if len(calls) == 2:
                raise RuntimeError("synthetic scorer failure")
            return ScoreResult(42.0)

        return scorer

    with pytest.raises(RuntimeError, match="synthetic scorer failure"):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "linked-ledger",
            scorer_factory=factory,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    # Wave 6 stops after the second call and persists the partial rows.
    assert len(calls) == 2
    ledger = PersistentScoringCallLedger(tmp_path / "linked-ledger")
    run_id = f"sf1-run-{approval.approval_digest_sha256[:16]}"
    payload = ledger.load_result(
        approval.run_approval.approval_digest_sha256, run_id
    )
    rows = payload["rows"]
    assert [row["row_status"] for row in rows] == ["SCORED", "FAILED"]
    assert all(isinstance(row["call_ledger_id"], str) for row in rows)
    assert {row["call_ledger_id"] for row in rows} == {
        ledger_entry.ledger_id for ledger_entry in ledger.entries
    }
    assert ledger.failure_class_counts().get(FAILED_CALL) == 1
    assert ledger.state_counts().get(LEDGER_STATE_COMPLETED) == 1
    assert ledger.state_counts().get("failed") == 1
    verified = verify_sf1_result_payload(payload)
    assert [
        row["call_ledger_id"] for row in verified["rows"]
    ] == [row["call_ledger_id"] for row in rows]


def test_scorer_error_message_is_bounded_in_rows_and_ledger(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    calls = []

    def factory(req):
        def scorer(pose, context):
            calls.append(pose.candidate_id)
            raise RuntimeError("x" * 2000)

        return scorer

    with pytest.raises(RuntimeError):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=tmp_path / "bounded-ledger",
            scorer_factory=factory,
            clock=fixed_clock,
            resource_monitor=FakeResourceMonitor(),
        )
    # Wave 6 stops on the first failure and persists the bounded partial row.
    assert len(calls) == 1
    ledger = PersistentScoringCallLedger(tmp_path / "bounded-ledger")
    run_id = f"sf1-run-{approval.approval_digest_sha256[:16]}"
    payload = ledger.load_result(
        approval.run_approval.approval_digest_sha256, run_id
    )
    assert len(payload["rows"]) == 1
    for row in payload["rows"]:
        assert row["error_message"] is not None
        assert len(row["error_message"]) == 500
        assert row["error_message"].startswith("RuntimeError: ")
    assert len(ledger.entries) == 1
    assert all(len(item.error_message or "") == 500 for item in ledger.entries)
    assert [
        item.error_message for item in ledger.entries
    ] == [row["error_message"] for row in payload["rows"]]


def test_verifier_revalidates_resigned_rows_and_ledger_links(tmp_path):
    request, prepared, shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    result, calls = _run(
        request,
        approval,
        tmp_path,
        ledger_name="verify-ledger",
    )
    assert len(calls) == 4
    payload = result.to_dict()

    def resign(value):
        signed = copy.deepcopy(value)
        body = {key: item for key, item in signed.items() if key != "result_sha256"}
        signed["result_sha256"] = entry._digest(
            body, domain=entry.SF1_RESULT_DIGEST_DOMAIN
        )
        return signed

    mixed = copy.deepcopy(payload)
    mixed["rows"][0]["score_status"] = "NOT_SCORED"
    mixed["rows"][0]["row_status"] = "FAILED"
    mixed["rows"][0]["score"] = 1.5
    mixed["rows"][0]["error_code"] = "SCORER_RAISED"
    mixed["summary"]["scored"] = 3
    mixed["summary"]["failed"] = 1
    with pytest.raises(Sf1ContextError):
        verify_sf1_result_payload(resign(mixed))

    flag = copy.deepcopy(payload)
    flag["rows"][0]["real_scorer_called"] = True
    with pytest.raises(Sf1ContextError):
        verify_sf1_result_payload(resign(flag))

    duplicate = copy.deepcopy(payload)
    duplicate["rows"][1] = copy.deepcopy(duplicate["rows"][0])
    with pytest.raises(Sf1ContextError):
        verify_sf1_result_payload(resign(duplicate))

    unlinked = copy.deepcopy(payload)
    del unlinked["rows"][0]["call_ledger_id"]
    with pytest.raises(Sf1ContextError):
        verify_sf1_result_payload(resign(unlinked))
