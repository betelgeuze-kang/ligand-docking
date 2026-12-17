"""Wave 5 ledger F1 fix tests: broken storage is not APPROVAL_REUSED."""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timezone

import pytest

from betelgeuze_engine_v2.docking.external_scoring_runner import (
    FAILED_PERSISTENCE,
    LedgerStorageError,
    PersistentScoringCallLedger,
    ScoringRunnerError,
    ScoringRunApproval,
)

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def _approval() -> ScoringRunApproval:
    return ScoringRunApproval.create(
        approval_id="wave5-ledger-f1",
        scope="SF-1",
        target_id="1gpk",
        candidate_set_sha256="a" * 64,
        context_fingerprint_sha256="b" * 64,
        binding_sha256="c" * 64,
        backend_id="wave5-mock",
        implementation_source_sha256="d" * 64,
        scorer_config_fingerprint_sha256="e" * 64,
        max_calls=4,
        issued_at_utc="2026-01-01T00:00:00Z",
        expires_at_utc="2026-01-02T00:00:00Z",
    )


def _broken_claims_ledger(tmp_path):
    root = tmp_path / "ledger"
    root.mkdir()
    (root / "claims").write_text("this is a file, not a directory", encoding="utf-8")
    return root, PersistentScoringCallLedger(root)


def _assert_storage_error(exc_info) -> None:
    error = exc_info.value
    assert isinstance(error, (LedgerStorageError, ScoringRunnerError))
    assert error.code == FAILED_PERSISTENCE
    assert "APPROVAL_REUSED" not in str(error)


def test_claims_file_is_storage_error_not_approval_reused(tmp_path):
    root = tmp_path / "ledger"
    root.mkdir()
    (root / "claims").write_text("this is a file, not a directory", encoding="utf-8")
    ledger = PersistentScoringCallLedger(root)
    with pytest.raises(LedgerStorageError) as info:
        ledger.is_consumed("f" * 64)
    _assert_storage_error(info)


def test_claim_approval_with_claims_file_is_storage_error(tmp_path):
    root, ledger = _broken_claims_ledger(tmp_path)
    approval = _approval()
    with pytest.raises(LedgerStorageError) as info:
        ledger.claim_approval(approval, run_id="run-1", now=NOW)
    _assert_storage_error(info)
    assert not (root / "calls").exists()
    assert not (root / "results").exists()


def test_reserve_call_with_claims_file_is_storage_error(tmp_path):
    root, ledger = _broken_claims_ledger(tmp_path)
    approval = _approval()
    with pytest.raises(LedgerStorageError) as info:
        ledger.reserve_call(
            approval,
            run_id="run-1",
            candidate_id="1gpk_159",
            proposal_index=0,
            proposal_fingerprint_sha256="1" * 64,
            context_fingerprint_sha256="2" * 64,
            backend_id="wave5-mock",
        )
    _assert_storage_error(info)
    assert not (root / "calls").exists()


def test_claims_file_does_not_consume_approval_and_repair_recovers(tmp_path):
    root, ledger = _broken_claims_ledger(tmp_path)
    approval = _approval()
    with pytest.raises(LedgerStorageError):
        ledger.claim_approval(approval, run_id="run-1", now=NOW)

    (root / "claims").unlink()
    (root / "claims").mkdir()
    consumption = ledger.claim_approval(approval, run_id="run-1", now=NOW)
    assert consumption.approval_digest_sha256 == approval.approval_digest_sha256
    assert ledger.is_consumed(approval.approval_digest_sha256) is True
    assert len(ledger.used_approvals) == 1


def test_calls_path_file_is_storage_error(tmp_path):
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    approval = _approval()
    ledger.claim_approval(approval, run_id="run-1", now=NOW)
    (root / "calls").write_text("not a directory", encoding="utf-8")
    with pytest.raises(LedgerStorageError) as info:
        ledger.entries
    _assert_storage_error(info)
    with pytest.raises(LedgerStorageError) as info:
        ledger.state_counts()
    _assert_storage_error(info)


def test_results_path_file_is_storage_error(tmp_path):
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    approval = _approval()
    ledger.claim_approval(approval, run_id="run-1", now=NOW)
    (root / "results").write_text("not a directory", encoding="utf-8")
    with pytest.raises(LedgerStorageError) as info:
        ledger.state_counts()
    _assert_storage_error(info)


def test_calls_digest_path_file_is_storage_error(tmp_path):
    root = tmp_path / "ledger"
    ledger = PersistentScoringCallLedger(root)
    approval = _approval()
    digest = approval.approval_digest_sha256
    assert digest is not None
    ledger.claim_approval(approval, run_id="run-1", now=NOW)
    (root / "calls").mkdir()
    (root / "calls" / digest).write_text("not a directory", encoding="utf-8")
    with pytest.raises(LedgerStorageError) as info:
        ledger.reserve_call(
            approval,
            run_id="run-1",
            candidate_id="1gpk_159",
            proposal_index=0,
            proposal_fingerprint_sha256="1" * 64,
            context_fingerprint_sha256="2" * 64,
            backend_id="wave5-mock",
        )
    _assert_storage_error(info)


def test_ledger_root_file_fails_closed_with_storage_error(tmp_path):
    root = tmp_path / "ledger"
    root.write_text("not a directory", encoding="utf-8")
    with pytest.raises(ScoringRunnerError) as info:
        PersistentScoringCallLedger(root)
    _assert_storage_error(info)


def test_genuine_duplicate_claim_still_reports_approval_reused(tmp_path):
    ledger = PersistentScoringCallLedger(tmp_path / "ledger")
    approval = _approval()
    ledger.claim_approval(approval, run_id="run-1", now=NOW)
    second = PersistentScoringCallLedger(tmp_path / "ledger")
    with pytest.raises(ScoringRunnerError) as info:
        second.claim_approval(approval, run_id="run-1", now=NOW)
    assert info.value.code == "APPROVAL_REUSED"
    assert not isinstance(info.value, LedgerStorageError)


def test_package_init_imports_scorer_v1_but_not_native_extension():
    script = (
        "import sys\n"
        "import betelgeuze_engine_v2.docking.external_scoring_runner\n"
        "import betelgeuze_engine_v2.docking.external_real_scorer_entry\n"
        "assert 'betelgeuze_engine_v2.docking.scorer_v1' in sys.modules\n"
        "assert not any(k.startswith('betelgeuze_engine_v2_native') "
        "for k in sys.modules)\n"
        "print('OK')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout
