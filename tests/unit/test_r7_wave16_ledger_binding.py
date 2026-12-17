"""Wave 16 P0-1: binding-store identity for runner approval bindings.

No scorer, native scorer, CASF, docking, or molecular computation is executed.
All temporary ledger and binding-store state lives under ``tmp_path`` via the
registry environment override.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from betelgeuze_engine_v2.docking.external_scoring_runner import (
    APPROVAL_BINDING_STORE_MISMATCH,
    APPROVAL_BINDING_STORE_MISSING,
    APPROVAL_LEDGER_MISMATCH,
    APPROVAL_LEDGER_ROOT_REQUIRED,
    APPROVAL_REUSED,
    SF1C_APPROVAL_BINDING_STORE_CONTRACT,
    SF1C_APPROVAL_LEDGER_BINDING_ENV,
    PersistentScoringCallLedger,
    ScoringRunApproval,
    ScoringRunnerError,
    approval_binding_store_directory,
    approval_binding_store_kind,
    approval_ledger_root_sha256,
    check_approval_ledger_binding,
    initialize_approval_binding_store,
    read_approval_binding_store_identity,
    verify_approval_binding_store_identity,
)

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
EXECUTION_DIGEST = "f" * 64


@pytest.fixture(autouse=True)
def _binding_store_base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = tmp_path / "binding-registry"
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(base))
    return base


def _approval(
    *, binding_store_sha256: str | None = None, approval_id: str = "wave16-approval"
) -> ScoringRunApproval:
    return ScoringRunApproval.create(
        approval_id=approval_id,
        scope="SF-1",
        target_id="1abc",
        candidate_set_sha256="a" * 64,
        context_fingerprint_sha256="b" * 64,
        binding_sha256="c" * 64,
        backend_id="synthetic-backend",
        implementation_source_sha256="d" * 64,
        scorer_config_fingerprint_sha256="e" * 64,
        max_calls=1,
        issued_at_utc="2026-01-01T00:00:00Z",
        expires_at_utc="2026-01-02T00:00:00Z",
        approval_binding_store_sha256=binding_store_sha256,
    )


def _claim(
    ledger: PersistentScoringCallLedger,
    approval: ScoringRunApproval,
    *,
    run_id: str = "wave16-run",
    ledger_root: Path | None = None,
    declared_root_sha256: str | None = "auto",
    approval_binding_store_sha256: str | None = None,
    execution_digest: str | None = EXECUTION_DIGEST,
):
    if declared_root_sha256 == "auto":
        declared_root_sha256 = approval_ledger_root_sha256(ledger.storage_path)
    return ledger.claim_approval(
        approval,
        run_id=run_id,
        now=NOW,
        request_package_sha256="1" * 64,
        command_sha256="2" * 64,
        ledger_root_sha256=declared_root_sha256,
        approval_binding_store_sha256=approval_binding_store_sha256,
        execution_approval_digest_sha256=execution_digest,
    )


def _synthetic_root(tmp_path: Path, name: str) -> Path:
    root = tmp_path / name
    assert approval_binding_store_kind(root) == "synthetic"
    return root


# ---------------------------------------------------------------------------
# Store identity and synthetic/production separation
# ---------------------------------------------------------------------------


def test_store_identity_is_durable_and_separates_synthetic_from_production(
    tmp_path: Path, _binding_store_base: Path
):
    root = _synthetic_root(tmp_path, "ledger-a")
    identity = initialize_approval_binding_store(root, now=NOW)
    assert identity is not None
    assert identity["contract"] == SF1C_APPROVAL_BINDING_STORE_CONTRACT
    assert identity["store_kind"] == "synthetic"
    assert identity["store_sha256"] == initialize_approval_binding_store(
        root, now=NOW
    )["store_sha256"]
    metadata_path = approval_binding_store_directory(root) / "store.json"
    assert metadata_path.exists()
    assert metadata_path.parent == _binding_store_base / "synthetic"

    production_root = Path("/opt/betelgeuze-production-ledger")
    assert approval_binding_store_kind(production_root) == "production"
    production_dir = approval_binding_store_directory(production_root)
    assert production_dir == _binding_store_base / "production"
    assert production_dir != approval_binding_store_directory(root)
    # No production directory was created merely by classifying the path.
    assert not production_dir.exists()

    assert read_approval_binding_store_identity(root)["store_sha256"] == (
        identity["store_sha256"]
    )
    assert verify_approval_binding_store_identity(
        root, identity["store_sha256"]
    )["store_dir"] == identity["store_dir"]


def test_env_override_names_only_the_base_directory(tmp_path: Path):
    synthetic = tmp_path / "ledger-synthetic"
    production = Path("/opt/betelgeuze-production-ledger")
    assert approval_binding_store_directory(synthetic).parent == (
        tmp_path / "binding-registry"
    )
    assert approval_binding_store_directory(production).parent == (
        tmp_path / "binding-registry"
    )
    assert approval_binding_store_directory(synthetic).name == "synthetic"
    assert approval_binding_store_directory(production).name == "production"


def test_store_read_is_read_only_and_missing_store_fails_closed(tmp_path: Path):
    root = _synthetic_root(tmp_path, "ledger-missing")
    with pytest.raises(ScoringRunnerError) as info:
        read_approval_binding_store_identity(root)
    assert info.value.code == APPROVAL_BINDING_STORE_MISSING
    assert not approval_binding_store_directory(root).exists()
    assert initialize_approval_binding_store(root, create=False) is None


# ---------------------------------------------------------------------------
# Approval-bound store identity
# ---------------------------------------------------------------------------


def test_approval_with_store_identity_requires_ledger_root(tmp_path: Path):
    root = _synthetic_root(tmp_path, "ledger-required")
    identity = initialize_approval_binding_store(root, now=NOW)
    approval = _approval(binding_store_sha256=identity["store_sha256"])
    ledger = PersistentScoringCallLedger(root)
    with pytest.raises(ScoringRunnerError) as info:
        _claim(ledger, approval, declared_root_sha256=None)
    assert info.value.code == APPROVAL_LEDGER_ROOT_REQUIRED
    assert not (root / "claims").exists()


def test_claim_persists_approved_store_identity(tmp_path: Path):
    root = _synthetic_root(tmp_path, "ledger-persist")
    identity = initialize_approval_binding_store(root, now=NOW)
    approval = _approval(binding_store_sha256=identity["store_sha256"])
    ledger = PersistentScoringCallLedger(root)
    consumption = _claim(ledger, approval)
    assert consumption.approval_binding_store_sha256 == identity["store_sha256"]
    stored_claim = json.loads(
        (root / "claims" / f"{approval.approval_digest_sha256}.json").read_text(
            encoding="utf-8"
        )
    )
    assert stored_claim["approval_binding_store_sha256"] == identity["store_sha256"]
    binding = json.loads(
        (
            approval_binding_store_directory(root)
            / f"{EXECUTION_DIGEST}.json"
        ).read_text(encoding="utf-8")
    )
    assert binding["approval_binding_store_sha256"] == identity["store_sha256"]
    assert binding["ledger_root_sha256"] == approval_ledger_root_sha256(root)


def test_claim_rejects_wrong_or_corrupt_binding_store_before_claim(
    tmp_path: Path, _binding_store_base: Path
):
    root = _synthetic_root(tmp_path, "ledger-wrong")
    identity = initialize_approval_binding_store(root, now=NOW)
    approval = _approval(binding_store_sha256=identity["store_sha256"])
    ledger = PersistentScoringCallLedger(root)

    with pytest.raises(ScoringRunnerError) as info:
        _claim(
            ledger,
            approval,
            approval_binding_store_sha256="9" * 64,
        )
    assert info.value.code == APPROVAL_BINDING_STORE_MISMATCH
    assert not (root / "claims").exists()

    metadata = approval_binding_store_directory(root) / "store.json"
    metadata.write_text("{broken", encoding="utf-8")
    with pytest.raises(ScoringRunnerError) as info:
        _claim(ledger, approval)
    assert info.value.code == APPROVAL_BINDING_STORE_MISMATCH
    assert not (root / "claims").exists()


def test_changed_store_identity_fails_closed(tmp_path: Path):
    root = _synthetic_root(tmp_path, "ledger-changed")
    identity = initialize_approval_binding_store(root, now=NOW)
    approval = _approval(binding_store_sha256=identity["store_sha256"])
    ledger = PersistentScoringCallLedger(root)
    _claim(ledger, approval)

    metadata = approval_binding_store_directory(root) / "store.json"
    payload = json.loads(metadata.read_text(encoding="utf-8"))
    payload["store_id"] = "replacement-store"
    metadata.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ScoringRunnerError) as info:
        verify_approval_binding_store_identity(root, identity["store_sha256"])
    assert info.value.code == APPROVAL_BINDING_STORE_MISMATCH
    with pytest.raises(ScoringRunnerError) as info:
        check_approval_ledger_binding(EXECUTION_DIGEST, root)
    assert info.value.code == APPROVAL_BINDING_STORE_MISMATCH
    with pytest.raises(ScoringRunnerError) as info:
        _claim(
            ledger,
            _approval(
                binding_store_sha256=identity["store_sha256"],
                approval_id="wave16-approval-2",
            ),
        )
    assert info.value.code == APPROVAL_BINDING_STORE_MISMATCH


def test_missing_store_metadata_fails_closed(tmp_path: Path):
    root = _synthetic_root(tmp_path, "ledger-store-gone")
    identity = initialize_approval_binding_store(root, now=NOW)
    approval = _approval(binding_store_sha256=identity["store_sha256"])
    ledger = PersistentScoringCallLedger(root)
    _claim(ledger, approval)
    metadata = approval_binding_store_directory(root) / "store.json"
    metadata.unlink()

    with pytest.raises(ScoringRunnerError) as info:
        check_approval_ledger_binding(EXECUTION_DIGEST, root)
    assert info.value.code == APPROVAL_BINDING_STORE_MISSING
    with pytest.raises(ScoringRunnerError) as info:
        verify_approval_binding_store_identity(root, identity["store_sha256"])
    assert info.value.code == APPROVAL_BINDING_STORE_MISSING
    with pytest.raises(ScoringRunnerError) as info:
        _claim(
            ledger,
            _approval(
                binding_store_sha256=identity["store_sha256"],
                approval_id="wave16-approval-2",
            ),
        )
    assert info.value.code == APPROVAL_BINDING_STORE_MISSING


def test_env_override_change_after_approval_fails_not_silently_uses_new_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _binding_store_base: Path
):
    root = _synthetic_root(tmp_path, "ledger-env")
    identity = initialize_approval_binding_store(root, now=NOW)
    approval = _approval(binding_store_sha256=identity["store_sha256"])
    other_base = tmp_path / "binding-registry-other"
    monkeypatch.setenv(SF1C_APPROVAL_LEDGER_BINDING_ENV, str(other_base))
    other_identity = initialize_approval_binding_store(root, now=NOW)
    assert other_identity["store_sha256"] != identity["store_sha256"]
    assert _binding_store_base != other_base

    with pytest.raises(ScoringRunnerError) as info:
        verify_approval_binding_store_identity(root, identity["store_sha256"])
    assert info.value.code == APPROVAL_BINDING_STORE_MISMATCH

    ledger = PersistentScoringCallLedger(root)
    with pytest.raises(ScoringRunnerError) as info:
        _claim(ledger, approval)
    assert info.value.code == APPROVAL_BINDING_STORE_MISMATCH
    assert not (root / "claims").exists()

    # A legacy approval without an approved store identity still verifies the
    # current store exists; here it does, but the new store gets a fresh binding.
    legacy_ledger = PersistentScoringCallLedger(tmp_path / "ledger-legacy")
    legacy = _approval(approval_id="wave16-approval-legacy")
    legacy_claim = _claim(
        legacy_ledger,
        legacy,
        declared_root_sha256=approval_ledger_root_sha256(legacy_ledger.storage_path),
    )
    assert legacy_claim.approval_binding_store_sha256 == (
        other_identity["store_sha256"]
    )


# ---------------------------------------------------------------------------
# Reuse across ledger roots and stores (C2 preservation)
# ---------------------------------------------------------------------------


def test_same_approval_rejected_for_other_root_and_replay(tmp_path: Path):
    root_a = _synthetic_root(tmp_path, "ledger-a")
    root_b = _synthetic_root(tmp_path, "ledger-b")
    identity = initialize_approval_binding_store(root_a, now=NOW)
    approval = _approval(binding_store_sha256=identity["store_sha256"])
    ledger_a = PersistentScoringCallLedger(root_a)
    ledger_b = PersistentScoringCallLedger(root_b)

    _claim(ledger_a, approval)

    with pytest.raises(ScoringRunnerError) as info:
        _claim(ledger_b, approval, run_id="wave16-run-b")
    assert info.value.code == APPROVAL_LEDGER_MISMATCH
    assert not (root_b / "claims").exists()
    assert not (root_b / "calls").exists()

    with pytest.raises(ScoringRunnerError) as info:
        _claim(ledger_a, approval, run_id="wave16-run-replay")
    assert info.value.code == APPROVAL_REUSED


def test_legacy_claim_without_store_field_is_bound_to_current_store(tmp_path: Path):
    root = _synthetic_root(tmp_path, "ledger-legacy")
    approval = _approval()
    ledger = PersistentScoringCallLedger(root)
    consumption = _claim(ledger, approval)
    identity = read_approval_binding_store_identity(root)
    assert consumption.approval_binding_store_sha256 == identity["store_sha256"]
    binding = json.loads(
        (
            approval_binding_store_directory(root)
            / f"{EXECUTION_DIGEST}.json"
        ).read_text(encoding="utf-8")
    )
    assert binding["approval_binding_store_sha256"] == identity["store_sha256"]
