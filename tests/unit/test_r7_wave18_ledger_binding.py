"""Wave 18 Agent B production binding-store policy tests.

Synthetic Python-only tests: no native scorer, CASF input, docking, molecular
computation, or real scoring is executed.  Production-marked factories are the
reviewed adapter factories; the blocked production factory is only exercised
up to its fail-closed ``RealScorerCallBlockedError`` boundary.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter
from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ApprovalMismatchError,
    RealScorerCallBlockedError,
    Sf1ContextError,
    Sf1ExecutionApproval,
    ScoreResult,
    run_approved_sf1_scoring,
    verify_execution_approval,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_BINDING_STORE_KIND_MISMATCH,
    APPROVAL_BINDING_STORE_MISMATCH,
    APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
    PersistentScoringCallLedger,
    ScoringRunnerError,
    approval_binding_store_directory,
    approval_ledger_binding_directory,
    approval_ledger_root_sha256,
)
from tests.unit.r7_sf_fixtures import SHA_A, SHA_F
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_execution_approval,
    make_request,
)

BINDING_REGISTRY_ENV = "BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY"
STORE_FILENAME = "store.json"


@pytest.fixture(autouse=True)
def _isolate_binding_registry(monkeypatch, tmp_path):
    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(tmp_path / "binding-registry"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def _set_temp_boundary(monkeypatch, path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(path))


def _approval_for_ledger(
    request,
    prepared,
    ledger_root: Path,
    *,
    require_production_binding: bool = False,
) -> Sf1ExecutionApproval:
    """Recreate the Wave 5 fixture approval bound to ``ledger_root``."""

    base = make_execution_approval(request, prepared)
    return Sf1ExecutionApproval.create(
        base.run_approval,
        selection_sha256=base.selection_sha256,
        selection_candidate_ids=base.selection_candidate_ids,
        code_sha256=base.code_sha256,
        scorer_identity_sha256=base.scorer_identity_sha256,
        command=base.command,
        command_sha256=base.command_sha256,
        execution_command=base.execution_command,
        execution_command_sha256=base.execution_command_sha256,
        request_package_sha256=base.request_package_sha256,
        ledger_root=ledger_root,
        require_production_binding=require_production_binding,
    )


def _binding_path(ledger_root: Path, approval: Sf1ExecutionApproval) -> Path:
    digest = approval.approval_digest_sha256
    assert digest is not None
    return approval_ledger_binding_directory(ledger_root) / f"{digest}.json"


class _FakeSupervisor:
    def __init__(self) -> None:
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return {"status": "ok", "payload": {}}


def _test_double_factory(request, supervisor):
    def fake_scorer(_pose, _context):
        return ScoreResult(42.0)

    return adapter.build_test_double_scorer_factory(
        request,
        fake_scorer,
        supervisor,
        authority_input_receipt_sha256=SHA_A,
        expected_scorer_context_fingerprint_sha256=SHA_F,
    )


def test_default_production_rejects_synthetic_store_before_side_effects(
    monkeypatch, tmp_path
):
    _set_temp_boundary(monkeypatch, tmp_path)
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "synthetic-ledger"
    approval = _approval_for_ledger(request, prepared, ledger_root)
    assert approval.approval_binding_store_kind == "synthetic"
    assert approval.ledger_root_sha256 == approval_ledger_root_sha256(ledger_root)

    monitor = FakeResourceMonitor()
    counter_calls = []

    def counter():
        counter_calls.append(1)
        return 7

    with pytest.raises(ApprovalMismatchError) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            native_evaluator_counter=counter,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert excinfo.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert monitor.started == 0
    assert counter_calls == []
    assert not ledger_root.exists()
    assert not _binding_path(ledger_root, approval).exists()


def test_injected_product_factory_rejects_synthetic_store_before_claim(
    monkeypatch, tmp_path
):
    _set_temp_boundary(monkeypatch, tmp_path)
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "synthetic-ledger"
    approval = _approval_for_ledger(request, prepared, ledger_root)
    factory = adapter.build_production_scorer_factory(None, None)
    assert factory.is_production_seam is True

    monitor = FakeResourceMonitor()
    counter_calls = []

    def counter():
        counter_calls.append(1)
        return 9

    with pytest.raises(ApprovalMismatchError) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=factory,
            native_evaluator_counter=counter,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    # If the production-marked factory had reached the runner's factory path it
    # would raise RealScorerCallBlockedError.  The approval-policy refusal is
    # therefore strictly before factory invocation, claim, or ledger write.
    assert excinfo.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert monitor.started == 0
    assert counter_calls == []
    assert not ledger_root.exists()
    assert not _binding_path(ledger_root, approval).exists()


def test_marker_only_production_seam_has_no_synthetic_exception(
    monkeypatch, tmp_path
):
    _set_temp_boundary(monkeypatch, tmp_path)
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "synthetic-ledger"
    approval = _approval_for_ledger(request, prepared, ledger_root)
    factory_requests = []

    def factory(req):
        factory_requests.append(req)
        raise AssertionError("production factory must not be reached")

    factory.is_production_seam = True

    monitor = FakeResourceMonitor()
    with pytest.raises(ApprovalMismatchError) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=factory,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert excinfo.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert factory_requests == []
    assert monitor.started == 0
    assert not ledger_root.exists()
    assert not _binding_path(ledger_root, approval).exists()


def test_injected_product_factory_with_production_store_reaches_claim(
    monkeypatch, tmp_path
):
    _set_temp_boundary(monkeypatch, tmp_path / "unrelated-temp-root")
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "production-ledger"
    approval = _approval_for_ledger(
        request, prepared, ledger_root, require_production_binding=True
    )
    assert approval.approval_binding_store_kind == "production"
    assert approval_binding_store_directory(ledger_root).name == "production"
    metadata = json.loads(
        (approval_binding_store_directory(ledger_root) / STORE_FILENAME).read_text(
            encoding="utf-8"
        )
    )
    assert metadata["store_kind"] == "production"

    factory = adapter.build_production_scorer_factory(None, None)
    monitor = FakeResourceMonitor()
    with pytest.raises(RealScorerCallBlockedError):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=factory,
            clock=fixed_clock,
            resource_monitor=monitor,
        )

    # The injected production factory satisfied the same production binding
    # policy as the default factory and reached monitor start + ledger claim
    # before the blocked production factory refused the native call.
    assert monitor.started == 1
    assert ledger_root.exists()
    ledger = PersistentScoringCallLedger(ledger_root)
    assert len(ledger.used_approvals) == 1
    assert ledger.used_approvals[0].approval_binding_store_kind == "production"
    binding = json.loads(
        _binding_path(ledger_root, approval).read_text(encoding="utf-8")
    )
    assert binding["approval_binding_store_kind"] == "production"
    assert binding["approval_binding_store_sha256"] == (
        approval.approval_binding_store_sha256
    )


def test_explicit_test_double_harness_with_synthetic_store_is_allowed(
    monkeypatch, tmp_path
):
    _set_temp_boundary(monkeypatch, tmp_path)
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "synthetic-ledger"
    approval = _approval_for_ledger(request, prepared, ledger_root)
    supervisor = _FakeSupervisor()
    factory = _test_double_factory(request, supervisor)
    assert factory.is_test_double_seam is True
    assert factory.is_test_double_factory is True
    assert not getattr(factory, "is_production_seam", False)

    monitor = FakeResourceMonitor()
    result = run_approved_sf1_scoring(
        request,
        approval,
        ledger_root=ledger_root,
        scorer_factory=factory,
        supervisor=supervisor,
        clock=fixed_clock,
        resource_monitor=monitor,
    )
    assert result.real_scorer_calls == 0
    assert len(result.rows) == 4
    assert all(row.row_status == "SCORED" for row in result.rows)
    assert all(row.scorer_kind == "test_double" for row in result.rows)
    assert monitor.started == 1
    assert len(supervisor.calls) == 4
    ledger = PersistentScoringCallLedger(ledger_root)
    assert len(ledger.used_approvals) == 1
    assert ledger.used_approvals[0].approval_binding_store_kind == "synthetic"
    binding = json.loads(
        _binding_path(ledger_root, approval).read_text(encoding="utf-8")
    )
    assert binding["approval_binding_store_kind"] == "synthetic"


def test_conflicting_production_and_test_double_markers_rejected(
    monkeypatch, tmp_path
):
    _set_temp_boundary(monkeypatch, tmp_path)
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "synthetic-ledger"
    approval = _approval_for_ledger(request, prepared, ledger_root)
    factory = _test_double_factory(request, _FakeSupervisor())
    factory.is_production_seam = True
    monitor = FakeResourceMonitor()

    with pytest.raises(Sf1ContextError) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=factory,
            supervisor=_FakeSupervisor(),
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert excinfo.value.code == "MOCK_REAL_MIXING"
    assert monitor.started == 0
    assert not ledger_root.exists()


def test_production_policy_applies_to_create_verify_and_claim(
    monkeypatch, tmp_path
):
    _set_temp_boundary(monkeypatch, tmp_path)
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "synthetic-ledger"

    # Approval creation: production requirement refuses a synthetic store
    # before creating any binding-store metadata.
    with pytest.raises(ApprovalMismatchError) as create_error:
        _approval_for_ledger(
            request,
            prepared,
            ledger_root,
            require_production_binding=True,
        )
    assert create_error.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert not (tmp_path / "binding-registry" / "synthetic").exists()
    assert not (tmp_path / "binding-registry" / "production").exists()

    # Approval verification: the same requirement refuses the synthetic store.
    approval = _approval_for_ledger(request, prepared, ledger_root)
    assert approval.approval_binding_store_kind == "synthetic"
    with pytest.raises(ApprovalMismatchError) as verify_error:
        verify_execution_approval(
            approval,
            request,
            clock=fixed_clock,
            ledger_root=ledger_root,
            require_verified_identity=True,
            require_production_binding=True,
            require_production_binding_store_kind=True,
        )
    assert verify_error.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert not _binding_path(ledger_root, approval).exists()

    # Ledger claim: the production requirement refuses before any claim write.
    ledger = PersistentScoringCallLedger(ledger_root)
    with pytest.raises(ScoringRunnerError) as claim_error:
        ledger.claim_approval(
            approval.run_approval,
            run_id="wave18-policy-claim",
            now=fixed_clock(),
            approval_binding_store_sha256=approval.approval_binding_store_sha256,
            approval_binding_store_kind=approval.approval_binding_store_kind,
            require_production_binding_store=True,
        )
    assert claim_error.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert not (ledger_root / "claims").exists()


def test_store_identity_tamper_rejected_before_claim_and_factory(
    monkeypatch, tmp_path
):
    _set_temp_boundary(monkeypatch, tmp_path / "unrelated-temp-root")
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "production-ledger"
    approval = _approval_for_ledger(
        request, prepared, ledger_root, require_production_binding=True
    )
    store_file = approval_binding_store_directory(ledger_root) / STORE_FILENAME
    metadata = json.loads(store_file.read_text(encoding="utf-8"))
    metadata["store_id"] = "rotated-store-identity"
    store_file.write_text(json.dumps(metadata), encoding="utf-8")

    # Entry path rejects the tampered store before monitor, counter, factory,
    # claim, or ledger-directory side effects.
    factory = adapter.build_production_scorer_factory(None, None)
    monitor = FakeResourceMonitor()
    counter_calls = []

    def counter():
        counter_calls.append(1)
        return 11

    with pytest.raises(ApprovalMismatchError) as entry_error:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            scorer_factory=factory,
            native_evaluator_counter=counter,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert entry_error.value.code in {
        APPROVAL_BINDING_STORE_MISMATCH,
        APPROVAL_BINDING_STORE_KIND_MISMATCH,
    }
    assert monitor.started == 0
    assert counter_calls == []
    assert not ledger_root.exists()
    assert not _binding_path(ledger_root, approval).exists()

    # Direct claim fails closed before creating the ledger/claim directory.
    ledger = PersistentScoringCallLedger(ledger_root)
    with pytest.raises(ScoringRunnerError) as claim_error:
        ledger.claim_approval(
            approval.run_approval,
            run_id="wave18-tampered-claim",
            now=fixed_clock(),
            approval_binding_store_sha256=approval.approval_binding_store_sha256,
            approval_binding_store_kind="production",
            require_production_binding_store=True,
        )
    assert claim_error.value.code in {
        APPROVAL_BINDING_STORE_MISMATCH,
        APPROVAL_BINDING_STORE_KIND_MISMATCH,
    }
    assert not (ledger_root / "claims").exists()
