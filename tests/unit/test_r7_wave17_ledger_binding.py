"""Wave 17 Agent B ledger/binding-store production enforcement tests.

Synthetic Python-only tests: approvals, ledgers, binding-store metadata,
monitors, and scorer seams are local fakes.  No native scorer, CASF input,
docking, molecular computation, or real scoring is executed.  The default
entry factory is only exercised to the fail-closed ``RealScorerCallBlockedError``
boundary after a synthetic ledger claim; no native extension is loaded.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking import external_scoring_runner as runner
from betelgeuze_engine_v2.docking.external_real_scorer_entry import (
    ApprovalMismatchError,
    RealScorerCallBlockedError,
    Sf1ExecutionApproval,
    run_approved_sf1_scoring,
    verify_execution_approval,
)
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_BINDING_STORE_KIND_MISMATCH,
    APPROVAL_BINDING_STORE_MISMATCH,
    APPROVAL_BINDING_STORE_MISSING,
    APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
    PersistentScoringCallLedger,
    ScoringRunnerError,
    approval_binding_store_directory,
    approval_binding_store_kind,
    approval_ledger_binding_directory,
    approval_ledger_root_sha256,
    initialize_approval_binding_store,
    verify_approval_binding_store_identity,
)
from tests.unit.r7_sf_wave5_fixtures import (
    FakeResourceMonitor,
    fixed_clock,
    make_execution_approval,
    make_request,
    make_run_approval,
)

BINDING_REGISTRY_ENV = "BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY"
STORE_FILENAME = "store.json"


@pytest.fixture(autouse=True)
def _isolate_binding_registry(monkeypatch, tmp_path):
    """Keep every binding store and state path inside this test's tmp_path."""

    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(tmp_path / "binding-registry"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def _approval_for_ledger(
    request,
    prepared,
    ledger_root: Path,
    *,
    require_production_binding: bool = False,
) -> Sf1ExecutionApproval:
    """Recreate a fixture execution approval bound to ``ledger_root``."""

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


def _make_production_context(monkeypatch, tmp_path) -> Path:
    """Move the synthetic temp boundary away from ``tmp_path`` and isolate it."""

    monkeypatch.setattr(
        tempfile, "gettempdir", lambda: str(tmp_path / "not-a-temp-root")
    )
    registry = tmp_path / "binding-registry"
    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(registry))
    return registry


def _binding_path(ledger_root: Path, approval: Sf1ExecutionApproval) -> Path:
    digest = approval.approval_digest_sha256
    assert digest is not None
    return approval_ledger_binding_directory(ledger_root) / f"{digest}.json"


def test_default_entry_rejects_synthetic_store_before_claim(monkeypatch, tmp_path):
    # Default temp classification: tmp_path is under the system temp dir.
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "synthetic-ledger"
    approval = _approval_for_ledger(request, prepared, ledger_root)

    assert approval.approval_binding_store_kind == "synthetic"
    assert approval.ledger_root_sha256 == approval_ledger_root_sha256(ledger_root)
    assert approval_binding_store_kind(ledger_root) == "synthetic"
    assert not ledger_root.exists()

    monitor = FakeResourceMonitor()
    with pytest.raises(ApprovalMismatchError) as excinfo:
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    assert excinfo.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert monitor.started == 0
    assert not ledger_root.exists()
    assert not _binding_path(ledger_root, approval).exists()


def test_production_ledger_passes_to_claim_then_default_factory_blocks(
    monkeypatch, tmp_path
):
    _make_production_context(monkeypatch, tmp_path)
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "verified-ledger"
    approval = _approval_for_ledger(
        request, prepared, ledger_root, require_production_binding=True
    )
    assert approval.approval_binding_store_kind == "production"
    store_dir = approval_binding_store_directory(ledger_root)
    assert store_dir.name == "production"
    metadata = json.loads((store_dir / STORE_FILENAME).read_text(encoding="utf-8"))
    assert metadata["store_kind"] == "production"
    assert not (store_dir.parent / "synthetic").exists()

    artifact, _batch, _prepared, verification = verify_execution_approval(
        approval,
        request,
        clock=fixed_clock,
        ledger_root=ledger_root,
        require_verified_identity=True,
        require_production_binding=True,
    )
    assert artifact.approval_binding_store_kind == "production"
    assert verification.status == "VERIFIED"

    monitor = FakeResourceMonitor()
    with pytest.raises(RealScorerCallBlockedError):
        run_approved_sf1_scoring(
            request,
            approval,
            ledger_root=ledger_root,
            clock=fixed_clock,
            resource_monitor=monitor,
        )
    # The verified production run reached ledger claim + monitor before the
    # fail-closed default production factory refused the native call.
    assert monitor.started == 1
    assert ledger_root.exists()
    binding = json.loads(_binding_path(ledger_root, approval).read_text(encoding="utf-8"))
    assert binding["approval_binding_store_kind"] == "production"
    assert binding["approval_binding_store_sha256"] == (
        approval.approval_binding_store_sha256
    )
    assert binding["ledger_root_sha256"] == approval_ledger_root_sha256(ledger_root)


def test_production_approval_creation_rejects_synthetic_ledger(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    request, prepared, _shared = make_request(tmp_path)
    registry = tmp_path / "binding-registry"
    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(registry))
    ledger_root = tmp_path / "synthetic-ledger"
    assert approval_binding_store_kind(ledger_root) == "synthetic"

    with pytest.raises(ApprovalMismatchError) as excinfo:
        _approval_for_ledger(
            request,
            prepared,
            ledger_root,
            require_production_binding=True,
        )
    assert excinfo.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert not (registry / "synthetic").exists()
    assert not (registry / "production").exists()


def test_store_identity_dirs_and_kind_are_separated(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "system-tmp"))
    registry = tmp_path / "binding-registry"
    monkeypatch.setenv(BINDING_REGISTRY_ENV, str(registry))
    synthetic_root = tmp_path / "system-tmp" / "synthetic-ledger"
    production_root = tmp_path / "var" / "production-ledger"
    assert approval_binding_store_kind(synthetic_root) == "synthetic"
    assert approval_binding_store_kind(production_root) == "production"

    synthetic = initialize_approval_binding_store(synthetic_root)
    production = initialize_approval_binding_store(
        production_root, require_production=True
    )
    assert synthetic is not None and production is not None
    assert synthetic["store_kind"] == "synthetic"
    assert production["store_kind"] == "production"
    assert synthetic["store_sha256"] != production["store_sha256"]
    assert (registry / "synthetic" / STORE_FILENAME).is_file()
    assert (registry / "production" / STORE_FILENAME).is_file()

    with pytest.raises(ScoringRunnerError) as excinfo:
        verify_approval_binding_store_identity(
            synthetic_root, synthetic["store_sha256"], require_production=True
        )
    assert excinfo.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED

    with pytest.raises(ScoringRunnerError) as excinfo:
        verify_approval_binding_store_identity(
            production_root,
            synthetic["store_sha256"],
            expected_kind="production",
        )
    assert excinfo.value.code == APPROVAL_BINDING_STORE_MISMATCH


def test_production_approval_fails_closed_when_store_metadata_missing_or_changed(
    monkeypatch, tmp_path
):
    _make_production_context(monkeypatch, tmp_path)
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "verified-ledger"
    approval = _approval_for_ledger(
        request, prepared, ledger_root, require_production_binding=True
    )
    store_path = (
        approval_binding_store_directory(ledger_root) / STORE_FILENAME
    )
    original = store_path.read_text(encoding="utf-8")
    store_path.unlink()

    with pytest.raises(ApprovalMismatchError) as excinfo:
        verify_execution_approval(
            approval,
            request,
            clock=fixed_clock,
            ledger_root=ledger_root,
            require_verified_identity=True,
            require_production_binding=True,
        )
    assert excinfo.value.code == APPROVAL_BINDING_STORE_MISSING
    assert not _binding_path(ledger_root, approval).exists()

    store_path.write_text(original, encoding="utf-8")
    replacement = json.loads(original)
    replacement["store_id"] = "replaced-store-id"
    store_path.write_text(json.dumps(replacement), encoding="utf-8")
    with pytest.raises(ApprovalMismatchError) as excinfo:
        verify_execution_approval(
            approval,
            request,
            clock=fixed_clock,
            ledger_root=ledger_root,
            require_verified_identity=True,
            require_production_binding=True,
        )
    assert excinfo.value.code == APPROVAL_BINDING_STORE_MISMATCH
    assert not _binding_path(ledger_root, approval).exists()


def test_env_override_change_after_approval_fails_closed(monkeypatch, tmp_path):
    _make_production_context(monkeypatch, tmp_path)
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "verified-ledger"
    approval = _approval_for_ledger(
        request, prepared, ledger_root, require_production_binding=True
    )
    monkeypatch.setenv(
        BINDING_REGISTRY_ENV, str(tmp_path / "different-binding-registry")
    )

    with pytest.raises(ApprovalMismatchError) as excinfo:
        verify_execution_approval(
            approval,
            request,
            clock=fixed_clock,
            ledger_root=ledger_root,
            require_verified_identity=True,
            require_production_binding=True,
        )
    assert excinfo.value.code == APPROVAL_BINDING_STORE_MISSING
    assert not _binding_path(ledger_root, approval).exists()


def test_claim_production_guard_rejects_synthetic_store_without_shadowing(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    request, prepared, _shared = make_request(tmp_path)
    ledger_root = tmp_path / "synthetic-ledger"
    approval = make_run_approval(request, prepared)
    ledger = PersistentScoringCallLedger(ledger_root)
    assert approval_binding_store_kind(ledger_root) == "synthetic"

    with pytest.raises(ScoringRunnerError) as excinfo:
        ledger.claim_approval(
            approval,
            run_id="wave17-claim-guard",
            now=fixed_clock(),
            approval_binding_store_kind="synthetic",
            require_production_binding_store=True,
        )
    assert excinfo.value.code == APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED
    assert not (ledger_root / "claims").exists()
