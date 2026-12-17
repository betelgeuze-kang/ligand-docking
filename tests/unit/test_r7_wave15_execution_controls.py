"""Wave 15 Agent B P0-7 runtime identity policy tests.

Synthetic only: no native extension, real scorer, CASF input, docking, or
molecular computation is loaded or executed.  Production seams are represented
by local sentinel factories and counters that fail the test if reached before
the identity gate accepts the run.
"""

from __future__ import annotations

from pathlib import Path
import tempfile
from types import SimpleNamespace

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ApprovalMismatchError,
    RealScorerCallBlockedError,
    Sf1ExecutionApproval,
    verify_scorer_identity,
    verify_sf1_result_payload,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    SF1C_APPROVAL_LEDGER_BINDING_DIRNAME,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_execution_approval,
    make_request,
    mock_scorer,
)


def _production_seam_sentinel(seen):
    def factory(request):
        seen.append(request)
        raise AssertionError("production scorer factory must not be reached")

    factory.is_production_seam = True
    return factory


def _native_counter_sentinel():
    calls = []

    def counter():
        calls.append(1)
        return 0

    return counter, calls


def _run_real_mode_refusal(
    request,
    approval,
    tmp_path,
    *,
    execution_command=None,
):
    ledger_root = tmp_path / "refused-ledger"
    monitor = FakeResourceMonitor()
    factory_requests = []
    counter, counter_calls = _native_counter_sentinel()
    with pytest.raises(ApprovalMismatchError) as info:
        entry.run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=_production_seam_sentinel(factory_requests),
            native_evaluator_counter=counter,
            clock=fixed_clock,
            resource_monitor=monitor,
            execution_command=execution_command,
        )
    assert monitor.started == 0
    assert monitor.stopped == 0
    assert monitor.snapshot_calls == 0
    assert factory_requests == []
    assert counter_calls == []
    assert not ledger_root.exists()
    assert not (
        ledger_root.parent / SF1C_APPROVAL_LEDGER_BINDING_DIRNAME
    ).exists()
    return info.value


def test_p0_7_real_mode_mismatch_refused_before_any_side_effect(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    Path(prepared.scorer_pin.scorer_source_path).write_bytes(
        b"# synthetic scorer source tampered after approval\n"
    )
    assert verify_scorer_identity(prepared.scorer_pin).status == "MISMATCH"

    error = _run_real_mode_refusal(request, approval, tmp_path)

    assert error.code == "SCORER_IDENTITY_MISMATCH"


def test_p0_7_real_mode_unavailable_refused_before_any_side_effect(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    for path in tmp_path.iterdir():
        if path.is_file():
            path.unlink()
    assert verify_scorer_identity(prepared.scorer_pin).status == "UNAVAILABLE"

    error = _run_real_mode_refusal(request, approval, tmp_path)

    assert error.code == "SCORER_IDENTITY_UNAVAILABLE"


@pytest.mark.parametrize("status", ["UNKNOWN", "undefined"])
def test_p0_7_real_mode_unknown_identity_status_refused_before_side_effect(
    tmp_path, monkeypatch, status
):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)

    def synthetic_verify(pin):
        return SimpleNamespace(
            status=status,
            detail="synthetic UNKNOWN identity status",
            pin_identity_sha256=pin.identity_sha256,
        )

    monkeypatch.setattr(entry, "verify_scorer_identity", synthetic_verify)

    error = _run_real_mode_refusal(request, approval, tmp_path)

    assert error.code == "SCORER_IDENTITY_UNKNOWN"


def test_p0_7_real_mode_verified_identity_may_proceed(tmp_path, monkeypatch):
    # Wave 17: the default production entry requires a production-classified
    # approval binding store.  Isolate the store and make tmp_path's ledger a
    # production root by moving the synthetic temp boundary elsewhere.
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "not-a-temp-root"))
    monkeypatch.setenv(
        "BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY",
        str(tmp_path / "binding-registry"),
    )
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    ledger_root = tmp_path / "verified-ledger"
    approval = Sf1ExecutionApproval.create(
        approval.run_approval,
        selection_sha256=approval.selection_sha256,
        selection_candidate_ids=approval.selection_candidate_ids,
        code_sha256=approval.code_sha256,
        scorer_identity_sha256=approval.scorer_identity_sha256,
        command=approval.command,
        command_sha256=approval.command_sha256,
        execution_command=approval.execution_command,
        execution_command_sha256=approval.execution_command_sha256,
        request_package_sha256=approval.request_package_sha256,
        ledger_root=ledger_root,
    )
    artifact, _batch, _prepared, verification = entry.verify_execution_approval(
        approval,
        request,
        clock=fixed_clock,
        ledger_root=ledger_root,
        require_verified_identity=True,
    )
    assert artifact.approval_digest_sha256 == approval.approval_digest_sha256
    assert verification.status == "VERIFIED"

    monitor = FakeResourceMonitor()
    with pytest.raises(RealScorerCallBlockedError):
        entry.run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    # The verified run reached the execution path (ledger claim + monitor)
    # before the fail-closed default production factory blocked the native call.
    assert monitor.started == 1
    assert ledger_root.exists()


def test_p0_7_synthetic_mode_unavailable_remains_allowed_and_visible(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    for path in tmp_path.iterdir():
        if path.is_file():
            path.unlink()
    verification = verify_scorer_identity(prepared.scorer_pin)
    assert verification.status == "UNAVAILABLE"
    approval = make_execution_approval(request, prepared)
    scorer, calls = mock_scorer()
    monitor = FakeResourceMonitor()
    result = entry.run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=tmp_path / "mock-ledger",
        scorer_factory=lambda req: scorer,
        clock=fixed_clock,
        resource_monitor=monitor,
    )
    assert len(calls) == 4
    assert result.scorer_identity_status == "UNAVAILABLE"
    assert result.real_scorer_calls == 0
    assert result.summary["scored"] == 4
    verify_sf1_result_payload(result.to_dict())


def test_p0_7_tampered_command_artifact_refused_before_side_effect(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    tampered = Sf1ExecutionApproval.create(
        approval.run_approval,
        selection_sha256=approval.selection_sha256,
        selection_candidate_ids=approval.selection_candidate_ids,
        code_sha256=approval.code_sha256,
        scorer_identity_sha256=approval.scorer_identity_sha256,
        command=approval.command + ":tampered",
    )

    error = _run_real_mode_refusal(request, tampered, tmp_path)

    assert error.code == "APPROVAL_COMMAND_MISMATCH"


def test_p0_7_mismatched_execution_command_argument_refused_before_side_effect(
    tmp_path,
):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)

    error = _run_real_mode_refusal(
        request,
        approval,
        tmp_path,
        execution_command="sf1c.run_approved_sf1_scoring:not-the-approved-command",
    )

    assert error.code == "APPROVAL_COMMAND_MISMATCH"


def test_p0_7_tampered_request_package_refused_before_side_effect(tmp_path):
    request, prepared, _shared = make_request(tmp_path)
    approval = make_execution_approval(request, prepared)
    tampered = Sf1ExecutionApproval.create(
        approval.run_approval,
        selection_sha256=approval.selection_sha256,
        selection_candidate_ids=approval.selection_candidate_ids,
        code_sha256=approval.code_sha256,
        scorer_identity_sha256=approval.scorer_identity_sha256,
        request_package_sha256="1" * 64,
    )

    error = _run_real_mode_refusal(request, tampered, tmp_path)

    assert error.code == "APPROVAL_REQUEST_PACKAGE_MISMATCH"
