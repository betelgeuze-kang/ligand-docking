"""Wave 13 independent QA tests for the audit tool and evidence guard.

The audit tool is loaded without importing any product module.  Tests read
the real Wave 13 evidence only; every mutation, scope comparison and write
check happens in memory or under ``tmp_path``.  No scorer, worker, docking,
minimization or molecular input loader is called.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = REPO_ROOT / "tools" / "r7" / "audit_wave13_independent_qa.py"
WAVE13_APPROVAL = REPO_ROOT / "r7-evidence" / "r7-sf1b-wave13-approval"
WAVE13_BASELINE = REPO_ROOT / "r7-evidence" / "r7-sf1b-wave13-baseline"
APPROVAL_REQUEST = WAVE13_APPROVAL / "approval-request.json"
READINESS = WAVE13_APPROVAL / "readiness.json"
SOURCE_PINS = WAVE13_APPROVAL / "source-pins.json"
BASELINE_JSON = WAVE13_BASELINE / "baseline.json"
BASELINE_FILE_SHA = WAVE13_BASELINE / "FILE-SHA.tsv"
BASELINE_SOURCE = WAVE13_BASELINE / "source"

WAVE13_AVAILABLE = all(
    path.is_file()
    for path in (APPROVAL_REQUEST, READINESS, BASELINE_JSON, BASELINE_FILE_SHA)
)

ORIGINAL_MISMATCH_LABELS = (
    "context_conversion",
    "proposal_binding",
    "worker_serialization_dry_run",
)
ALL_CONTRACT_LABELS = (
    "sf1b_context",
    "context_conversion",
    "proposal_binding",
    "worker_serialization_dry_run",
    "prepared_run_context",
    "reentry_cli",
)

# Existing repo files that MAIN is allowed to change as part of the Wave 13
# approval-correction, contract-registry, worker-fix and compatibility-audit
# work.  audit_sf1b_sf1c_compatibility.py is an existing repo file but is not
# one of the 24 files in the Wave 13 baseline manifest; it is included here so
# the ownership allowlist covers it without weakening the baseline comparison.
MAIN_BASELINE_CHANGES = (
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "tests/unit/test_r7_sf1b_sf1c_compat_w12.py",
    "tools/r7/audit_sf1b_sf1c_compatibility.py",
    "tools/r7/build_sf1b_wave12_package.py",
    "tools/r7/check_sf1b_readiness.py",
    "tools/r7/run_sf1b_prepared_reentry.py",
)

# Wave 14 MAIN corrected a scorer source-pin typo that the Wave 14 product
# connection audit found in the adapter.  This is a later-wave declaration;
# it is kept separate from the historical Wave 13 allowlist so the delta is
# explicit and the historical evidence remains untouched.
WAVE14_MAIN_CHANGES = (
    "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
)

pytestmark = pytest.mark.skipif(
    not TOOL_PATH.is_file(), reason="Wave 13 independent QA tool is not present"
)


def _load_tool() -> Any:
    spec = importlib.util.spec_from_file_location(
        "audit_wave13_independent_qa", TOOL_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = _load_tool()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _snapshot(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    snapshot: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            snapshot[path.relative_to(root).as_posix()] = _sha256_bytes(
                path.read_bytes()
            )
    return snapshot


def _approval() -> dict[str, Any]:
    return json.loads(APPROVAL_REQUEST.read_text(encoding="utf-8"))


def _wave13_source_closure(tmp_path: Path) -> Path:
    """Materialize the Wave 13 source closure beside historical evidence.

    Wave 13's readiness manifest records the source hashes at approval time.
    A later wave may legitimately edit a source file (Wave 14 corrected the
    scorer source-pin typo in the adapter), so the historical audit test must
    run against a reconstructed Wave 13 source tree instead of the moving
    working tree.  The reconstruction starts from the frozen Wave 13 baseline
    snapshot and overlays the current version only when it matches the hash
    recorded by Wave 13 readiness.  No evidence is rewritten.
    """
    readiness = json.loads(READINESS.read_text(encoding="utf-8"))
    hashes = readiness["source"]["source_sha256"]
    closure = tmp_path / "wave13-source-closure"
    shutil.copytree(BASELINE_SOURCE, closure)
    for rel, expected in hashes.items():
        current = REPO_ROOT / rel
        if current.is_file() and _sha256_bytes(current.read_bytes()) == expected:
            destination = closure / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(current, destination)
        assert _sha256_bytes((closure / rel).read_bytes()) == expected, rel
    return closure


def _audit_args(
    out_path: Path,
    *,
    mutation: dict[str, Any] | None = None,
    approval_json: str | None = None,
    source_root: Path | None = None,
) -> list[str]:
    args = [
        "audit",
        "--readiness",
        str(READINESS),
        "--source-root",
        str(source_root if source_root is not None else REPO_ROOT),
        "--baseline-json",
        str(BASELINE_JSON),
        "--file-sha-manifest",
        str(BASELINE_FILE_SHA),
        "--source-pins",
        str(SOURCE_PINS),
        "--manifest-root",
        str(REPO_ROOT),
        "--verify-manifest-entries",
        "--json-out",
        str(out_path),
    ]
    if approval_json is not None:
        args += ["--approval-json", approval_json]
    else:
        args += ["--approval-request", str(APPROVAL_REQUEST)]
    if mutation is not None:
        args += ["--mutation-json", json.dumps(mutation)]
    return args


def _failure_by_code(report: dict[str, Any], code: str) -> list[dict[str, Any]]:
    return [failure for failure in report["failures"] if failure.get("code") == code]


# ---------------------------------------------------------------------------
# Real Wave 13 package: contracts, readiness/source and baseline SHA split
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not WAVE13_AVAILABLE, reason="Wave 13 package evidence not built")
def test_wave13_real_audit_passes_all_checks_and_reports_six_contracts(tmp_path, capsys):
    out = tmp_path / "independent-qa-report.json"
    closure = _wave13_source_closure(tmp_path)
    rc = tool.main(_audit_args(out, source_root=closure))
    assert rc == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "PASS"
    assert report["ok"] is True
    assert report["failures"] == []
    assert report["summary"]["failure_count"] == 0

    contracts = report["checks"]["contracts"]
    assert set(contracts["labels"]) == set(ALL_CONTRACT_LABELS)
    approval = _approval()
    for label in ALL_CONTRACT_LABELS:
        item = contracts["labels"][label]
        assert item["approval_matches_readiness"] is True, item
        assert item["approval_matches_source"] is True, item
        assert item["readiness_matches_source"] is True, item
        assert item["approval_value"] == approval["contracts"][label]
        assert item["readiness_value"] == approval["contracts"][label]
        assert item["source_value"] == approval["contracts"][label]

    split = report["checks"]["baseline_sha_split"]
    assert split["ok"] is True
    assert split["actual_sha256"]["baseline_json_sha256"] == _sha256_bytes(
        BASELINE_JSON.read_bytes()
    )
    assert split["actual_sha256"]["baseline_file_manifest_sha256"] == _sha256_bytes(
        BASELINE_FILE_SHA.read_bytes()
    )
    assert split["manifest_integrity"]["ok"] is True

    readiness_hashes = report["checks"]["readiness_source_hashes"]
    assert readiness_hashes["checked"] is True
    assert readiness_hashes["ok"] is True
    assert readiness_hashes["failures"] == []

    execution = report["execution"]
    assert execution["product_modules_imported"] == []
    assert execution["molecular_input_opened"] is False
    assert execution["scoring_called"] is False
    assert execution["docking_called"] is False
    assert execution["minimization_called"] is False
    assert execution["worker_executed"] is False
    assert execution["network_called"] is False
    assert execution["subprocess_called"] is False
    assert execution["read_only"] is True
    assert report["summary"]["read_only_ok"] is True
    assert report["summary"]["tool_policy_ok"] is True


@pytest.mark.skipif(not WAVE13_AVAILABLE, reason="Wave 13 package evidence not built")
def test_wave13_baseline_snapshot_source_tree_and_file_sha_manifest_agree():
    result = tool.audit_change_scope(
        baseline_json=BASELINE_JSON,
        current_root=BASELINE_SOURCE,
        baseline_source_root=BASELINE_SOURCE,
        file_sha_manifest=BASELINE_FILE_SHA,
        manifest_root=REPO_ROOT,
    )
    assert result["ok"] is True, result["failures"]
    assert result["baseline_integrity"]["ok"] is True
    assert result["manifest_integrity"]["ok"] is True
    assert result["counts"]["baseline"] == 24
    assert result["counts"]["unchanged"] == 24
    assert result["counts"]["changed"] == 0
    assert result["counts"]["deleted"] == 0
    assert result["changes"] == {"changed": [], "added": [], "deleted": []}
    assert result["added_detection"]["checked"] is False


@pytest.mark.skipif(not WAVE13_AVAILABLE, reason="Wave 13 package evidence not built")
def test_wave13_current_source_matches_baseline_except_declared_main_changes():
    allowed_changes = tuple(MAIN_BASELINE_CHANGES) + tuple(WAVE14_MAIN_CHANGES)
    result = tool.audit_change_scope(
        baseline_json=BASELINE_JSON,
        current_root=REPO_ROOT,
        baseline_source_root=BASELINE_SOURCE,
        file_sha_manifest=BASELINE_FILE_SHA,
        manifest_root=REPO_ROOT,
        ownership={"MAIN": list(allowed_changes)},
    )
    assert result["baseline_integrity"]["ok"] is True
    assert result["manifest_integrity"]["ok"] is True
    assert result["ok"] is True, result["failures"]
    changed = set(result["changes"]["changed"])
    assert changed <= set(allowed_changes)
    assert set(result["changes"]["added"]) == set()
    assert set(result["changes"]["deleted"]) == set()
    assert result["unexpected_changes"] == []
    assert result["by_role"]["MAIN"] == [
        {"path": path, "kind": "changed"}
        for path in sorted(changed)
    ]


# ---------------------------------------------------------------------------
# Approval-contract tamper detection
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not WAVE13_AVAILABLE, reason="Wave 13 package evidence not built")
@pytest.mark.parametrize("label", ALL_CONTRACT_LABELS)
def test_each_approval_contract_tampered_separately_is_rejected(tmp_path, label):
    approval = _approval()
    original = approval["contracts"][label]
    tampered = f"r7-tampered-{label}-contract/9.9.9"
    assert tampered != original

    out = tmp_path / f"tamper-{label}.json"
    before = _snapshot(WAVE13_APPROVAL)
    rc = tool.main(
        _audit_args(
            out,
            mutation={"approval": {"contracts": {label: tampered}}},
        )
    )
    assert rc == 1
    assert _snapshot(WAVE13_APPROVAL) == before

    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "FAIL"
    assert report["ok"] is False
    assert report["summary"]["failure_count"] >= 1
    failures = _failure_by_code(report, "CONTRACT_MISMATCH")
    matching = [failure for failure in failures if failure.get("field") == label]
    assert len(matching) == 1, failures
    failure = matching[0]
    assert failure["before"] == original
    assert failure["after"] == tampered
    assert failure["approval_field"] == label
    assert label in report["summary"]["contract_mismatch_fields"]
    assert report["checks"]["contracts"]["labels"][label]["approval_value"] == tampered
    # The untouched contracts remain matched.
    for other in ALL_CONTRACT_LABELS:
        if other == label:
            continue
        item = report["checks"]["contracts"]["labels"][other]
        assert item["approval_matches_readiness"] is True, (other, item)
        assert item["approval_matches_source"] is True, (other, item)
        assert item["readiness_matches_source"] is True, (other, item)


@pytest.mark.skipif(not WAVE13_AVAILABLE, reason="Wave 13 package evidence not built")
@pytest.mark.parametrize("label", ORIGINAL_MISMATCH_LABELS)
def test_three_original_mismatch_ids_are_rejected_before_execution(tmp_path, label):
    approval = _approval()
    tampered = "MISMATCH-" + label
    approval["contracts"][label] = tampered
    out = tmp_path / f"inline-tamper-{label}.json"

    report = tool.run_audit(
        approval_json=json.dumps(approval),
        readiness=READINESS,
        source_root=REPO_ROOT,
        baseline_json=BASELINE_JSON,
        file_sha_manifest=BASELINE_FILE_SHA,
    )
    assert report["ok"] is False
    failures = [
        failure
        for failure in _failure_by_code(report, "CONTRACT_MISMATCH")
        if failure.get("field") == label
    ]
    assert len(failures) == 1
    assert failures[0]["before"] == _approval()["contracts"][label]
    assert failures[0]["after"] == tampered
    assert report["execution"]["scoring_called"] is False
    assert report["execution"]["worker_executed"] is False
    assert report["execution"]["product_modules_imported"] == []
    assert not out.exists()


@pytest.mark.skipif(not WAVE13_AVAILABLE, reason="Wave 13 package evidence not built")
@pytest.mark.parametrize(
    ("mutation", "expected_field", "value"),
    (
        (
            {"readiness": {"source": {"reentry_cli_contract": "r7-sf1b-reentry/tampered"}}},
            "source.reentry_cli_contract",
            "r7-sf1b-reentry/tampered",
        ),
        (
            {
                "readiness": {
                    "source": {
                        "contracts": {
                            "sf1b_prepared_context_contract": (
                                "r7-sf1b-prepared-context/tampered"
                            )
                        }
                    }
                }
            },
            "source.contracts.sf1b_prepared_context_contract",
            "r7-sf1b-prepared-context/tampered",
        ),
    ),
)
def test_readiness_expected_contract_mismatch_with_source_is_rejected(
    tmp_path, mutation, expected_field, value
):
    out = tmp_path / "readiness-mismatch.json"
    rc = tool.main(_audit_args(out, mutation=mutation))
    assert rc == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "FAIL"
    failures = [
        failure
        for failure in _failure_by_code(report, "READINESS_SOURCE_CONTRACT_MISMATCH")
        if failure.get("field") == expected_field
    ]
    assert len(failures) == 1, report["failures"]
    assert failures[0]["after"] == value
    assert failures[0]["before"] != value
    assert failures[0]["source_value"] != value
    assert report["checks"]["contracts"]["labels"]
    assert report["execution"]["scoring_called"] is False
    assert report["execution"]["worker_executed"] is False


# ---------------------------------------------------------------------------
# Baseline SHA split validation
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not WAVE13_AVAILABLE, reason="Wave 13 package evidence not built")
def test_split_baseline_fields_verified_against_real_files():
    approval = _approval()
    result = tool.verify_baseline_sha_split(
        baseline_json_path=BASELINE_JSON,
        file_sha_manifest_path=BASELINE_FILE_SHA,
        approval_request=approval,
    )
    assert result["ok"] is True, result["failures"]
    assert result["actual_sha256"] == {
        "baseline_json_sha256": _sha256_bytes(BASELINE_JSON.read_bytes()),
        "baseline_file_manifest_sha256": _sha256_bytes(
            BASELINE_FILE_SHA.read_bytes()
        ),
    }
    assert "baseline_manifest_sha256" not in result["declared_sha256"].get(
        "approval", {}
    )
    assert result["ambiguous_keys"] == []


@pytest.mark.skipif(not WAVE13_AVAILABLE, reason="Wave 13 package evidence not built")
def test_old_ambiguous_baseline_manifest_key_is_rejected(tmp_path):
    approval = _approval()
    approval["baseline_manifest_sha256"] = _sha256_bytes(BASELINE_JSON.read_bytes())
    out = tmp_path / "ambiguous-key.json"

    rc = tool.main(
        [
            "audit",
            "--approval-json",
            json.dumps(approval),
            "--readiness",
            str(READINESS),
            "--source-root",
            str(REPO_ROOT),
            "--baseline-json",
            str(BASELINE_JSON),
            "--file-sha-manifest",
            str(BASELINE_FILE_SHA),
            "--json-out",
            str(out),
        ]
    )
    assert rc == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "FAIL"
    failures = _failure_by_code(report, "AMBIGUOUS_BASELINE_SHA_KEY")
    assert len(failures) == 1
    assert failures[0]["field"] == "approval_request.baseline_manifest_sha256"
    assert failures[0]["after"] == approval["baseline_manifest_sha256"]
    assert report["checks"]["baseline_sha_split"]["ambiguous_keys"]
    assert report["execution"]["scoring_called"] is False
    assert report["execution"]["worker_executed"] is False


@pytest.mark.skipif(not WAVE13_AVAILABLE, reason="Wave 13 package evidence not built")
@pytest.mark.parametrize(
    ("key", "value", "code"),
    (
        ("baseline_json_sha256", None, "BASELINE_SPLIT_KEY_MISSING"),
        ("baseline_file_manifest_sha256", None, "BASELINE_SPLIT_KEY_MISSING"),
        (
            "baseline_json_sha256",
            "0" * 64,
            "BASELINE_SHA_MISMATCH",
        ),
        (
            "baseline_file_manifest_sha256",
            "f" * 64,
            "BASELINE_SHA_MISMATCH",
        ),
        (
            "baseline_json_sha256",
            "abc123",
            "BASELINE_SHA_FORMAT_INVALID",
        ),
    ),
)
def test_both_split_baseline_shas_are_required_and_must_match(
    key, value, code
):
    approval = _approval()
    if value is None:
        approval.pop(key)
    else:
        approval[key] = value
    result = tool.verify_baseline_sha_split(
        baseline_json_path=BASELINE_JSON,
        file_sha_manifest_path=BASELINE_FILE_SHA,
        approval_request=approval,
    )
    assert result["ok"] is False
    failures = _failure_by_code(result, code)
    assert len(failures) == 1, result["failures"]
    assert failures[0]["field"] == f"approval_request.{key}"
    if value is not None:
        assert failures[0]["after"] == value
    assert failures[0]["before"] == result["actual_sha256"][key]


# ---------------------------------------------------------------------------
# Evidence overwrite guard
# ---------------------------------------------------------------------------


def test_guard_refuses_overwriting_existing_evidence_with_different_bytes(tmp_path):
    target = tmp_path / "reentry.json"
    original = b'{"status": "stored-evidence"}\n'
    target.write_bytes(original)
    before_snapshot = _snapshot(tmp_path)

    refused = tool.guard_evidence_write(
        target=target, content=b'{"status": "different"}\n'
    )
    assert refused["ok"] is False
    assert refused["action"] == "refuse"
    assert refused["code"] == "OVERWRITE_DIFFERENT_BYTES"
    assert refused["existing_sha256"] == _sha256_bytes(original)
    assert refused["proposed_sha256"] == _sha256_bytes(b'{"status": "different"}\n')
    assert refused["write_attempted"] is False
    assert refused["wrote"] is False
    assert target.read_bytes() == original
    assert _snapshot(tmp_path) == before_snapshot

    identical = tool.guard_evidence_write(target=target, content=original)
    assert identical["ok"] is True
    assert identical["action"] == "allow_identical"
    assert identical["status"] == "ALLOW"
    assert identical["proposed_sha256"] == identical["existing_sha256"]
    assert identical["write_attempted"] is False
    assert identical["wrote"] is False
    assert target.read_bytes() == original
    assert _snapshot(tmp_path) == before_snapshot

    differing_hash = tool.guard_evidence_write(
        target=target, expected_sha256=_sha256_bytes(b"other")
    )
    assert differing_hash["ok"] is False
    assert differing_hash["code"] == "EXISTING_TARGET_HASH_MISMATCH"
    assert target.read_bytes() == original


def test_guard_uses_file_sha_manifest_and_cli_exit_status(tmp_path, capsys):
    root = tmp_path / "root"
    root.mkdir()
    target = root / "r7-evidence" / "stored.json"
    target.parent.mkdir(parents=True)
    original = b'{"kept": true}\n'
    target.write_bytes(original)
    manifest = tmp_path / "FILE-SHA.tsv"
    manifest.write_text(
        "sha256\tfiles\n"
        f"{_sha256_bytes(original)}\tr7-evidence/stored.json\n",
        encoding="utf-8",
    )

    identical = tool.guard_evidence_write(
        target=target, content=original, manifest=manifest, manifest_root=root
    )
    assert identical["ok"] is True
    assert identical["action"] == "allow_identical"
    assert identical["manifest_entry_found"] is True
    assert identical["manifest_sha256"] == _sha256_bytes(original)

    different = tool.guard_evidence_write(
        target=target,
        content=b'{"kept": false}\n',
        manifest=manifest,
        manifest_root=root,
    )
    assert different["ok"] is False
    assert different["code"] == "OVERWRITE_DIFFERENT_BYTES"
    assert target.read_bytes() == original

    rc = tool.main(
        [
            "check-write",
            "--target",
            str(target),
            "--content",
            '{"kept": false}\n',
            "--manifest",
            str(manifest),
            "--manifest-root",
            str(root),
        ]
    )
    captured = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert captured["ok"] is False
    assert captured["code"] == "OVERWRITE_DIFFERENT_BYTES"
    assert target.read_bytes() == original

    rc = tool.main(
        [
            "check-write",
            "--target",
            str(target),
            "--content",
            '{"kept": true}\n',
            "--manifest",
            str(manifest),
            "--manifest-root",
            str(root),
        ]
    )
    captured = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert captured["ok"] is True
    assert captured["action"] == "allow_identical"
    assert target.read_bytes() == original


def test_guard_allows_new_evidence_only_when_enabled(tmp_path):
    target = tmp_path / "new.json"
    refused = tool.guard_evidence_write(target=target, content=b"new", allow_new=False)
    assert refused["ok"] is False
    assert refused["code"] == "NEW_TARGET_DISALLOWED"
    assert not target.exists()

    allowed = tool.guard_evidence_write(target=target, content=b"new")
    assert allowed["ok"] is True
    assert allowed["action"] == "allow_new"
    assert allowed["write_attempted"] is False
    assert allowed["wrote"] is False
    assert not target.exists()


def test_guard_rejects_proposed_content_that_disagrees_with_manifest(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    target = root / "new-evidence.json"
    manifest = tmp_path / "FILE-SHA.tsv"
    expected = b'{"manifest": "expected"}\n'
    manifest.write_text(
        "sha256\tfiles\n"
        f"{_sha256_bytes(expected)}\tnew-evidence.json\n",
        encoding="utf-8",
    )
    refused = tool.guard_evidence_write(
        target=target,
        content=b'{"manifest": "tampered"}\n',
        manifest=manifest,
        manifest_root=root,
    )
    assert refused["ok"] is False
    assert refused["code"] == "PROPOSED_HASH_MISMATCH"
    assert not target.exists()

    allowed = tool.guard_evidence_write(
        target=target,
        content=expected,
        manifest=manifest,
        manifest_root=root,
    )
    assert allowed["ok"] is True
    assert allowed["action"] == "allow_new"
    assert not target.exists()


# ---------------------------------------------------------------------------
# Scope audit (synthetic complete baseline snapshot)
# ---------------------------------------------------------------------------


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_scope_audit_reports_allowed_and_unexpected_changes_without_mutation(tmp_path):
    baseline_source = tmp_path / "baseline_source"
    current = tmp_path / "current"
    original_files = {
        "src/a.py": b"ALPHA = 1\n",
        "src/b.py": b"BETA = 1\n",
        "src/c.py": b"GAMMA = 1\n",
    }
    for rel, data in original_files.items():
        _write(baseline_source / rel, data)
        _write(current / rel, data)

    baseline_files = {
        rel: {"sha256": _sha256_bytes(data), "bytes": len(data)}
        for rel, data in original_files.items()
    }
    baseline_json = tmp_path / "baseline.json"
    baseline_json.write_text(
        json.dumps({"contract": "test-baseline/1.0.0", "files": baseline_files}),
        encoding="utf-8",
    )
    manifest = tmp_path / "FILE-SHA.tsv"
    manifest.write_text(
        "sha256\tfiles\n"
        + "".join(
            f"{_sha256_bytes(data)}\t{rel}\n"
            for rel, data in sorted(original_files.items())
        ),
        encoding="utf-8",
    )

    # Allowed change (src/a.py, role A), allowed addition (src/new_a.py, role A),
    # unexpected deletion (src/c.py) and unexpected addition (extra.txt).
    _write(current / "src/a.py", b"ALPHA = 2\n")
    _write(current / "src/new_a.py", b"NEW = 1\n")
    (current / "src/c.py").unlink()
    _write(current / "extra.txt", b"unexpected\n")

    before_baseline = _snapshot(baseline_source)
    before_current = _snapshot(current)

    result = tool.audit_change_scope(
        baseline_json=baseline_json,
        current_root=current,
        baseline_source_root=baseline_source,
        scopes=["."],
        ownership={"A": ["src/a.py", "src/new_a.py"], "B": ["src/b.py"]},
        file_sha_manifest=manifest,
        manifest_root=baseline_source,
    )

    assert _snapshot(baseline_source) == before_baseline
    assert _snapshot(current) == before_current
    assert result["baseline_integrity"]["ok"] is True
    assert result["manifest_integrity"]["ok"] is True
    assert result["added_detection"]["checked"] is True
    assert result["changes"]["changed"] == ["src/a.py"]
    assert result["changes"]["deleted"] == ["src/c.py"]
    assert result["changes"]["added"] == ["extra.txt", "src/new_a.py"]
    assert result["counts"] == {
        "baseline": 3,
        "unchanged": 1,
        "changed": 1,
        "added": 2,
        "deleted": 1,
        "allowed": 2,
        "unexpected": 2,
    }
    assert result["ok"] is False
    assert result["allowed_changes"] == [
        {"path": "src/new_a.py", "kind": "added", "roles": ["A"]},
        {"path": "src/a.py", "kind": "changed", "roles": ["A"]},
    ]
    assert result["unexpected_changes"] == [
        {"path": "extra.txt", "kind": "added"},
        {"path": "src/c.py", "kind": "deleted"},
    ]
    failures = _failure_by_code(result, "SCOPE_UNEXPECTED_CHANGE")
    assert sorted(failure["field"] for failure in failures) == [
        "extra.txt",
        "src/c.py",
    ]
    assert result["by_role"]["A"] == [
        {"path": "src/new_a.py", "kind": "added"},
        {"path": "src/a.py", "kind": "changed"},
    ]
    assert result["by_role"]["B"] == []


def test_scope_audit_passes_when_all_changes_are_allowlisted(tmp_path):
    baseline_source = tmp_path / "snapshot"
    current = tmp_path / "current"
    original = b"ORIGINAL\n"
    _write(baseline_source / "mod.py", original)
    _write(current / "mod.py", b"CHANGED_BY_MAIN\n")
    _write(current / "new.py", b"ADDED_BY_MAIN\n")

    baseline = {
        "files": {
            "mod.py": {"sha256": _sha256_bytes(original), "bytes": len(original)}
        }
    }
    manifest = tmp_path / "FILE-SHA.tsv"
    manifest.write_text(
        "sha256\tfiles\n" f"{_sha256_bytes(original)}\tmod.py\n",
        encoding="utf-8",
    )

    result = tool.audit_change_scope(
        baseline_json=baseline,
        current_root=current,
        baseline_source_root=baseline_source,
        scopes=["mod.py", "new.py"],
        ownership={"MAIN": ["mod.py", "new.py"]},
        file_sha_manifest=manifest,
        manifest_root=baseline_source,
    )
    assert result["ok"] is True, result["failures"]
    assert result["counts"]["changed"] == 1
    assert result["counts"]["added"] == 1
    assert result["unexpected_changes"] == []
    assert result["manifest_integrity"]["ok"] is True


def test_scope_audit_flags_baseline_snapshot_tampering(tmp_path):
    baseline_source = tmp_path / "snapshot"
    current = tmp_path / "current"
    original = b"ORIGINAL\n"
    _write(baseline_source / "mod.py", original)
    _write(current / "mod.py", original)
    # Tamper with the supposedly frozen snapshot copy.
    _write(baseline_source / "mod.py", b"TAMPERED SNAPSHOT\n")
    baseline = {
        "files": {
            "mod.py": {"sha256": _sha256_bytes(original), "bytes": len(original)}
        }
    }
    manifest = tmp_path / "FILE-SHA.tsv"
    manifest.write_text(
        "sha256\tfiles\n" f"{_sha256_bytes(original)}\tmod.py\n",
        encoding="utf-8",
    )
    result = tool.audit_change_scope(
        baseline_json=baseline,
        current_root=current,
        baseline_source_root=baseline_source,
        file_sha_manifest=manifest,
        manifest_root=baseline_source,
    )
    assert result["baseline_integrity"]["ok"] is False
    assert result["manifest_integrity"]["ok"] is False
    assert result["ok"] is False
    codes = {failure["code"] for failure in result["failures"]}
    assert "BASELINE_SNAPSHOT_FILE_MISMATCH" in codes
    assert "MANIFEST_ENTRY_SHA_MISMATCH" in codes


def test_scope_audit_requires_explicit_scopes_for_added_file_detection(tmp_path):
    current = tmp_path / "current"
    original = b"ORIGINAL\n"
    _write(current / "mod.py", original)
    _write(current / "unexpected_new.py", b"NEW\n")
    baseline = {
        "files": {
            "mod.py": {"sha256": _sha256_bytes(original), "bytes": len(original)}
        }
    }
    with_scopes = tool.audit_change_scope(
        baseline_json=baseline,
        current_root=current,
        scopes=["."],
        ownership={"MAIN": ["mod.py"]},
    )
    assert with_scopes["added_detection"]["checked"] is True
    assert with_scopes["changes"]["added"] == ["unexpected_new.py"]
    assert with_scopes["ok"] is False

    without_scopes = tool.audit_change_scope(
        baseline_json=baseline,
        current_root=current,
        ownership={"MAIN": ["mod.py"]},
    )
    assert without_scopes["added_detection"]["checked"] is False
    assert without_scopes["changes"]["added"] == []
    assert without_scopes["ok"] is True


# ---------------------------------------------------------------------------
# Tool policy self-check
# ---------------------------------------------------------------------------


def test_tool_is_stdlib_only_and_declares_no_execution_paths():
    policy = tool.check_tool_execution_policy(TOOL_PATH)
    assert policy["ok"] is True
    assert policy["stdlib_only"] is True
    assert policy["unexpected_imports"] == []
    assert policy["product_imports"] == []
    assert "subprocess" not in policy["imports"]
    assert "socket" not in policy["imports"]
    assert "importlib" not in policy["imports"]

    source = TOOL_PATH.read_text(encoding="utf-8")
    assert "betelgeuze_engine_v2.docking" in source  # audit data, never imported
    for forbidden in ("import subprocess", "import socket", "import importlib"):
        assert forbidden not in source
    assert "os.system(" not in source
