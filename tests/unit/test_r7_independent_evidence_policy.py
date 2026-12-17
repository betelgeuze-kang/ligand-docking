"""Unit tests for the independent R7 evidence archive-policy audit."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tools.r7 import audit_r7_evidence_policy as policy


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_file(path: Path, text: str = "evidence\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_manifest(bundle: Path, entries: list[str]) -> Path:
    root = bundle.parent.parent
    lines = ["sha256\tfiles"]
    for relative in entries:
        target = bundle / relative
        digest = _sha(target) if target.is_file() else "0" * 64
        lines.append(f"{digest}\t{target.relative_to(root).as_posix()}")
    path = bundle / "FILE-SHA.tsv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _status(tmp_path: Path, bundles: dict) -> Path:
    path = tmp_path / "r7-evidence" / "archive-status.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = {
        (key if key.startswith("r7-evidence/") else f"r7-evidence/{key}"): value
        for key, value in bundles.items()
    }
    path.write_text(
        json.dumps({"policy": "past-evidence-not-re-pinned", "bundles": normalized}),
        encoding="utf-8",
    )
    return path


def _bundle(tmp_path: Path, name: str) -> Path:
    bundle = tmp_path / "r7-evidence" / name
    _write_file(bundle / "rows.tsv", "target\tcandidate\n")
    _write_manifest(bundle, ["rows.tsv"])
    return bundle


def test_current_verified_and_historical_drift_pass(tmp_path):
    current = _bundle(tmp_path, "r7-current")
    historical = _bundle(tmp_path, "r7-old")
    status = _status(
        tmp_path,
        {
            current.name: {"status": "CURRENT_VERIFIED"},
            historical.name: {"status": "HISTORICAL_SOURCE_DRIFT"},
        },
    )
    report = policy.audit_policy(status, root=tmp_path, current_wave_dirs=())
    assert report["audit_ok"] is True
    assert report["violations"] == []
    assert report["bundles"][current.relative_to(tmp_path).as_posix()]["manifest"]["ok"] is True
    assert report["bundles"][historical.relative_to(tmp_path).as_posix()]["status"] == "HISTORICAL_SOURCE_DRIFT"


def test_historical_drift_is_not_repaired_or_flagged_on_mismatch(tmp_path):
    bundle = _bundle(tmp_path, "r7-old")
    _write_file(bundle / "rows.tsv", "changed after run\n")
    status = _status(tmp_path, {bundle.name: {"status": "HISTORICAL_SOURCE_DRIFT"}})
    report = policy.audit_policy(status, root=tmp_path, current_wave_dirs=())
    assert report["audit_ok"] is True
    assert report["bundles"][bundle.relative_to(tmp_path).as_posix()]["manifest"]["ok"] is False
    assert report["bundles"][bundle.relative_to(tmp_path).as_posix()]["manifest"]["status_counts"] == {
        "HASH_MISMATCH": 1
    }


def test_current_verified_drift_is_a_violation(tmp_path):
    bundle = _bundle(tmp_path, "r7-current")
    _write_file(bundle / "rows.tsv", "tampered\n")
    status = _status(tmp_path, {bundle.name: {"status": "CURRENT_VERIFIED"}})
    report = policy.audit_policy(status, root=tmp_path, current_wave_dirs=())
    assert report["audit_ok"] is False
    assert [item["code"] for item in report["violations"]] == [
        "CURRENT_MANIFEST_DRIFT"
    ]


def test_unknown_status_and_wrong_policy_are_violations(tmp_path):
    bundle = _bundle(tmp_path, "r7-old")
    status = _status(tmp_path, {bundle.name: {"status": "SOMETHING_ELSE"}})
    report = policy.audit_policy(status, root=tmp_path, current_wave_dirs=())
    codes = [item["code"] for item in report["violations"]]
    assert "UNKNOWN_STATUS" in codes

    payload = json.loads(status.read_text(encoding="utf-8"))
    payload["policy"] = "re-pin-everything"
    status.write_text(json.dumps(payload), encoding="utf-8")
    report = policy.audit_policy(status, root=tmp_path, current_wave_dirs=())
    assert "POLICY_ID_MISMATCH" in [item["code"] for item in report["violations"]]


def test_missing_manifest_and_missing_bundle_are_violations(tmp_path):
    bundle = _bundle(tmp_path, "r7-old")
    (bundle / "FILE-SHA.tsv").unlink()
    status = _status(
        tmp_path,
        {
            bundle.name: {"status": "HISTORICAL_SOURCE_DRIFT"},
            "r7-missing": {"status": "HISTORICAL_SOURCE_DRIFT"},
        },
    )
    report = policy.audit_policy(status, root=tmp_path, current_wave_dirs=())
    codes = [item["code"] for item in report["violations"]]
    assert codes.count("MISSING_MANIFEST") == 2
    assert "MISSING_BUNDLE_DIRECTORY" in codes


def test_legacy_pre_wave2_status_is_known_but_not_current(tmp_path):
    bundle = _bundle(tmp_path, "r7-1b6")
    _write_file(bundle / "rows.tsv", "mutated later\n")
    status = _status(
        tmp_path, {bundle.name: {"status": "CURRENT_VERIFIED_PRE_WAVE2"}}
    )
    report = policy.audit_policy(status, root=tmp_path, current_wave_dirs=())
    record = report["bundles"][bundle.relative_to(tmp_path).as_posix()]
    assert record["known_status"] is True
    assert record["policy_table_status"] is False
    assert record["note"] is not None
    # The legacy marker is explicitly immutable historical evidence, not drift
    # to be "fixed" by rewriting the manifest.
    assert report["audit_ok"] is True


def test_current_wave_pending_then_required(tmp_path):
    status = _status(tmp_path, {})
    report = policy.audit_policy(
        status, root=tmp_path, current_wave_dirs=("r7-evidence/r7-sf-wave2",)
    )
    assert report["audit_ok"] is True
    assert report["pending_current_wave"] == ["r7-evidence/r7-sf-wave2"]

    report = policy.audit_policy(
        status,
        root=tmp_path,
        current_wave_dirs=("r7-evidence/r7-sf-wave2",),
        require_current=True,
    )
    assert report["audit_ok"] is False
    assert [item["code"] for item in report["violations"]] == [
        "MISSING_CURRENT_WAVE_BUNDLE"
    ]


def test_current_wave_bad_or_missing_manifest_is_violation(tmp_path):
    bundle = _bundle(tmp_path, "r7-sf-wave2")
    status = _status(tmp_path, {})
    report = policy.audit_policy(
        status, root=tmp_path, current_wave_dirs=("r7-evidence/r7-sf-wave2",)
    )
    assert report["audit_ok"] is True

    _write_file(bundle / "rows.tsv", "mutated\n")
    report = policy.audit_policy(
        status, root=tmp_path, current_wave_dirs=("r7-evidence/r7-sf-wave2",)
    )
    assert report["audit_ok"] is False
    assert [item["code"] for item in report["violations"]] == [
        "CURRENT_WAVE_MANIFEST_FAILED"
    ]


def test_missing_status_file_raises(tmp_path):
    with pytest.raises(policy.EvidencePolicyError, match="missing"):
        policy.audit_policy(tmp_path / "nope.json", root=tmp_path)


def test_cli_writes_report_and_returns_zero(tmp_path, capsys):
    bundle = _bundle(tmp_path, "r7-old")
    status = _status(tmp_path, {bundle.name: {"status": "HISTORICAL_SOURCE_DRIFT"}})
    output = tmp_path / "report.json"
    code = policy.main(
        [
            "--status-json",
            str(status),
            "--root",
            str(tmp_path),
            "--json-out",
            str(output),
        ]
    )
    assert code == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["contract"] == policy.POLICY_CONTRACT
    assert report["audit_ok"] is True
    assert '"audit_ok": true' in capsys.readouterr().out


def test_cli_failure_returns_two(tmp_path, capsys):
    bundle = _bundle(tmp_path, "r7-current")
    _write_file(bundle / "rows.tsv", "tampered\n")
    status = _status(tmp_path, {bundle.name: {"status": "CURRENT_VERIFIED"}})
    code = policy.main(["--status-json", str(status), "--root", str(tmp_path)])
    assert code == 2
    assert "CURRENT_MANIFEST_DRIFT" in capsys.readouterr().out


def test_cli_accepts_repeated_current_wave_dir_overrides(tmp_path, monkeypatch):
    import json

    from tools.r7.audit_r7_evidence_policy import main

    _bundle(tmp_path, "wave3-custom")
    status = {
        "policy": "past-evidence-not-re-pinned",
        "bundles": {"r7-evidence/wave3-custom": {"status": "CURRENT_VERIFIED"}},
    }
    status_path = tmp_path / "status.json"
    status_path.write_text(json.dumps(status), encoding="utf-8")
    output = tmp_path / "policy.json"

    code = main(
        [
            "--status-json",
            str(status_path),
            "--root",
            str(tmp_path),
            "--current-wave-dir",
            "r7-evidence/wave3-custom",
            "--json-out",
            str(output),
        ]
    )
    assert code == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["audit_ok"] is True
    assert payload["pending_current_wave"] == []
    assert payload["current_wave"]["r7-evidence/wave3-custom"]["present"] is True
    assert payload["current_wave"]["r7-evidence/wave3-custom"]["ok"] is True
