"""Wave 13 A: SF-1B approval contract corrections and baseline SHA split.

These tests are static/read-only. They never open molecular payloads, build a
scorer, or invoke the SF-1B reentry executor.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GUARD_PATH = ROOT / "tools/r7/verify_sf1b_approval_contracts.py"
PACKAGE = ROOT / "r7-evidence/r7-sf1b-wave13-approval"
BASELINE_DIR = ROOT / "r7-evidence/r7-sf1b-wave13-baseline"

_spec = importlib.util.spec_from_file_location(
    "verify_sf1b_approval_contracts", GUARD_PATH
)
assert _spec is not None and _spec.loader is not None
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

ORIGINAL_MISMATCHES = (
    ("context_conversion", "r7-sf1b-context-conversion/1.0.0"),
    ("proposal_binding", "r7-sf1b-prep-proposal-binding/1.0.0"),
    (
        "worker_serialization_dry_run",
        "r7-native-scorer-worker-request/1.0.0",
    ),
)


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _approval() -> dict:
    return _json(PACKAGE / "approval-request.json")


def _readiness() -> dict:
    return _json(PACKAGE / "readiness.json")


def test_registry_is_single_source_and_matches_implementation() -> None:
    from betelgeuze_engine_v2.docking import r7_sf1b_contract_registry as reg

    observed = guard.observed_source_contracts()
    assert observed == reg.SF1B_APPROVAL_CONTRACTS
    assert reg.SF1B_APPROVAL_CONTRACTS["context_conversion"] == (
        "r7-sf1b-prepared-all-atom-conversion/1.0.0"
    )
    assert reg.SF1B_APPROVAL_CONTRACTS["proposal_binding"] == (
        "r7-sf1b-candidate-proposal-binding/1.0.0"
    )
    assert reg.SF1B_APPROVAL_CONTRACTS["worker_serialization_dry_run"] == (
        "r7-sf1b-worker-serialization-dry-run/1.0.0"
    )


def test_approval_readiness_and_source_contracts_triple_match() -> None:
    approval = _approval()
    readiness = _readiness()
    errors = guard.verify_approval_contracts(approval, readiness)
    assert errors == []
    assert approval["contracts"] == guard.observed_source_contracts()
    assert approval["contracts"] == (
        readiness["source"]["contracts"]["sf1b_approval_contracts"]
    )
    checks = {check["id"]: check for check in readiness["checks"]}
    assert checks[
        "source:r7_sf1b_contract_registry:SF1B_APPROVAL_CONTRACTS"
    ]["ok"] is True


@pytest.mark.parametrize(
    ("field", "wrong_value"),
    ORIGINAL_MISMATCHES,
)
def test_each_original_contract_tamper_is_rejected_before_execution(
    field: str,
    wrong_value: str,
    tmp_path: Path,
) -> None:
    approval = _approval()
    approval["contracts"][field] = wrong_value
    errors = guard.verify_approval_contracts(approval, _readiness())
    assert any(field in error for error in errors)
    assert any("approval != source" in error for error in errors)

    approval_path = tmp_path / "approval-request.json"
    readiness_path = tmp_path / "readiness.json"
    approval_path.write_text(json.dumps(approval), encoding="utf-8")
    readiness_path.write_text(
        json.dumps(_readiness()), encoding="utf-8"
    )
    with pytest.raises(guard.ApprovalContractError):
        guard.require_approval_contracts(approval_path, readiness_path)


@pytest.mark.parametrize(
    ("field", "wrong_value"),
    ORIGINAL_MISMATCHES,
)
def test_readiness_contract_tamper_is_rejected(
    field: str,
    wrong_value: str,
) -> None:
    readiness = _readiness()
    source_key = guard.READINESS_SOURCE_KEYS[field]
    readiness["source"]["contracts"][source_key] = wrong_value
    readiness["source"]["contracts"]["sf1b_approval_contracts"][field] = (
        wrong_value
    )
    errors = guard.verify_approval_contracts(_approval(), readiness)
    assert any(field in error for error in errors)
    assert any("approval != readiness" in error for error in errors)


@pytest.mark.parametrize("field", [key for key, _ in ORIGINAL_MISMATCHES])
def test_source_constant_tamper_is_rejected(field: str) -> None:
    observed = guard.observed_source_contracts()
    observed[field] = "r7-tampered/1.0.0"
    errors = guard.verify_approval_contracts(
        _approval(), _readiness(), source_contracts=observed
    )
    assert any(field in error for error in errors)
    assert any("approval != source" in error for error in errors)


def test_baseline_sha_names_are_split_and_match_actual_files() -> None:
    approval = _approval()
    errors = guard.verify_baseline_pins(approval, BASELINE_DIR)
    assert errors == []
    assert approval["baseline_json_sha256"] == hashlib.sha256(
        (BASELINE_DIR / "baseline.json").read_bytes()
    ).hexdigest()
    assert approval["baseline_file_manifest_sha256"] == hashlib.sha256(
        (BASELINE_DIR / "FILE-SHA.tsv").read_bytes()
    ).hexdigest()
    assert (
        approval["baseline_json_sha256"]
        != approval["baseline_file_manifest_sha256"]
    )
    assert "baseline_manifest_sha256" not in approval
    pins = _json(PACKAGE / "baseline-pins.json")
    assert pins["baseline_json"]["sha256"] == approval["baseline_json_sha256"]
    assert (
        pins["baseline_file_manifest"]["sha256"]
        == approval["baseline_file_manifest_sha256"]
    )


def test_baseline_ambiguity_and_missing_hash_are_rejected() -> None:
    approval = _approval()
    approval["baseline_manifest_sha256"] = approval[
        "baseline_json_sha256"
    ]
    errors = guard.verify_baseline_pins(approval, BASELINE_DIR)
    assert any("ambiguous old key" in error for error in errors)

    approval = _approval()
    del approval["baseline_file_manifest_sha256"]
    errors = guard.verify_baseline_pins(approval, BASELINE_DIR)
    assert any("baseline_file_manifest_sha256" in error for error in errors)

    approval = _approval()
    approval["baseline_json_sha256"] = "0" * 64
    errors = guard.verify_baseline_pins(approval, BASELINE_DIR)
    assert any("baseline_json_sha256 mismatch" in error for error in errors)


def test_guard_cli_rejects_exit_nonzero_for_tamper(tmp_path: Path) -> None:
    approval = _approval()
    approval["contracts"]["proposal_binding"] = (
        "r7-sf1b-prep-proposal-binding/1.0.0"
    )
    approval_path = tmp_path / "approval.json"
    readiness_path = tmp_path / "readiness.json"
    approval_path.write_text(json.dumps(approval), encoding="utf-8")
    readiness_path.write_text(
        json.dumps(_readiness()), encoding="utf-8"
    )
    code = guard.main(
        [
            str(approval_path),
            str(readiness_path),
            "--baseline-dir",
            str(BASELINE_DIR),
        ]
    )
    assert code == 1


def test_package_source_pins_match_current_sources_and_manifest() -> None:
    approval = _approval()
    assert approval["status"] == "PENDING_APPROVAL"
    assert approval["approval_revision"] == 2
    assert approval["supersedes"]["approval_request_sha256"] == (
        "e35b0210e0317ae44deff87594e4b059550440a9de57b26449b13d76c5231b75"
    )
    source_pins = _json(PACKAGE / "source-pins.json")
    assert source_pins["baseline_json_sha256"] == approval[
        "baseline_json_sha256"
    ]
    assert source_pins["baseline_file_manifest_sha256"] == approval[
        "baseline_file_manifest_sha256"
    ]
    assert "baseline_manifest_sha256" not in source_pins
    for relative, info in source_pins["sources"].items():
        actual = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        assert info["current_sha256"] == actual
    for relative, info in source_pins["verification_tools"].items():
        actual = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        assert info["current_sha256"] == actual
    manifest = (PACKAGE / "FILE-SHA.tsv").read_text(encoding="utf-8")
    lines = manifest.splitlines()
    assert lines[0] == "sha256\tfiles"
    for line in lines[1:]:
        digest, relative = line.split("\t", 1)
        actual = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        assert digest == actual


def test_package_is_separate_from_wave12_and_wave12_is_untouched() -> None:
    wave12 = ROOT / "r7-evidence/r7-sf1b-wave12-approval"
    approval = _json(wave12 / "approval-request.json")
    assert approval["contracts"]["context_conversion"] == (
        "r7-sf1b-context-conversion/1.0.0"
    )
    wave12_manifest = (wave12 / "FILE-SHA.tsv").read_text(encoding="utf-8")
    for line in wave12_manifest.splitlines()[1:]:
        digest, relative = line.split("\t", 1)
        actual = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        assert digest == actual
