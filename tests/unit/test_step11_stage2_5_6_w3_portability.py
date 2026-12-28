#!/usr/bin/env python3
"""Stage 2.5.6 W3 portability tests for the frozen Stage 2.5.5 verifier."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path
from types import ModuleType

import pytest

SOURCE_MODULE_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "docking_search_v2"
SOURCE_REPO_ROOT = SOURCE_MODULE_DIR.parents[1]
if str(SOURCE_MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_MODULE_DIR))

import step11_stage2_5_5_w3_audit as source_audit  # noqa: E402


def _load_copy(root: Path) -> ModuleType:
    script = root / "benchmarks" / "docking_search_v2" / "step11_stage2_5_5_w3_audit.py"
    spec = importlib.util.spec_from_file_location("stage256_relocated_w3_audit", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def relocated(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, ModuleType]:
    base = tmp_path_factory.mktemp("w3_stage256_relocated")
    root = base / "repo"
    module_dir = root / "benchmarks" / "docking_search_v2"
    module_dir.mkdir(parents=True)
    for script in sorted(SOURCE_MODULE_DIR.glob("*.py")):
        shutil.copy2(script, module_dir / script.name)
    shutil.copytree(SOURCE_MODULE_DIR / "evidence", module_dir / "evidence")
    protocol_dir = root / "docs" / "protocols"
    protocol_dir.mkdir(parents=True)
    shutil.copy2(
        SOURCE_REPO_ROOT / "docs" / "protocols" / "SEALED_R5_PROTOCOL_V2_2.md",
        protocol_dir / "SEALED_R5_PROTOCOL_V2_2.md",
    )
    w2_link = base / "step6-wave1-w2"
    w2_link.symlink_to(source_audit.DEFAULT_W2_REPO, target_is_directory=True)
    return root, _load_copy(root)


def _canonical_evidence_path(module: ModuleType) -> Path:
    return Path(module.PROJECT_ROOT) / module.COMMITTED_EVIDENCE_RELPATH


def test_relocated_root_verifies_without_absolute_path_equality(relocated):
    root, audit = relocated
    assert Path(audit.PROJECT_ROOT) == root
    assert str(root) != audit.ORIGINAL_WORKTREE_PATH_S255
    report = audit.verify_committed_evidence()
    assert report["verified"] is True
    assert report["raw_recomputation_verified"] is True
    assert report["origin_worktree_provenance_verified"] is True
    assert report["evidence_relative_path"] == audit.COMMITTED_EVIDENCE_RELPATH
    assert report["evidence_file_sha256"] == audit.ORIGINAL_EVIDENCE_JSON_SHA256_S255
    assert report["verification_project_root"] == str(root)
    assert report["production_approval_status"] == (
        "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL"
    )


def test_original_path_tamper_and_path_escape_fail_closed(relocated, tmp_path):
    root, audit = relocated
    evidence_path = _canonical_evidence_path(audit)
    original_bytes = evidence_path.read_bytes()
    try:
        obj = json.loads(original_bytes)
        obj["worktree_metadata"]["worktree_path"] = str(root)
        evidence_path.write_text(json.dumps(obj, indent=2, sort_keys=True), encoding="utf-8")
        with pytest.raises(audit.AuditError, match="original worktree path provenance altered"):
            audit.verify_committed_evidence(evidence_path, check_raw=False)
    finally:
        evidence_path.write_bytes(original_bytes)

    escaped = tmp_path / "outside_evidence.json"
    escaped.write_bytes(original_bytes)
    with pytest.raises(audit.AuditError, match="escapes project root"):
        audit.verify_committed_evidence(escaped, check_raw=False)
    with pytest.raises(source_audit.AuditError, match="escapes project root"):
        source_audit.verify_committed_evidence(escaped, check_raw=False)


def test_replaced_evidence_file_and_traversal_paths_fail_closed(relocated):
    _root, audit = relocated
    evidence_path = _canonical_evidence_path(audit)
    original_bytes = evidence_path.read_bytes()
    try:
        # Semantically identical rewrite still changes the physical file hash.
        obj = json.loads(original_bytes)
        evidence_path.write_text(
            json.dumps(obj, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        with pytest.raises(audit.AuditError, match="physical file sha256 mismatch"):
            audit.verify_committed_evidence(evidence_path, check_raw=False)
    finally:
        evidence_path.write_bytes(original_bytes)

    try:
        obj = json.loads(original_bytes)
        obj["committed_evidence_paths"]["manifest_local"] = (
            audit.ORIGINAL_LARGE_ROOT_S255 + "/../../../etc/passwd"
        )
        evidence_path.write_text(json.dumps(obj, indent=2, sort_keys=True), encoding="utf-8")
        with pytest.raises(audit.AuditError, match="path traversal rejected"):
            audit.verify_committed_evidence(evidence_path, check_raw=False)
    finally:
        evidence_path.write_bytes(original_bytes)


def test_replaced_markdown_and_local_manifest_path_escape_fail_closed(relocated):
    root, audit = relocated
    md_path = root / audit.COMMITTED_EVIDENCE_MD_RELPATH
    original_md = md_path.read_bytes()
    try:
        md_path.write_text(original_md.decode("utf-8") + "\n", encoding="utf-8")
        with pytest.raises(audit.AuditError, match="markdown physical file sha256 mismatch"):
            audit.verify_committed_evidence(_canonical_evidence_path(audit), check_raw=False)
    finally:
        md_path.write_bytes(original_md)

    evidence_path = _canonical_evidence_path(audit)
    original_json = evidence_path.read_bytes()
    try:
        obj = json.loads(original_json)
        obj["manifest"]["local_files"][0]["path"] = "/tmp/escaped-detail.tsv"
        obj["local_detail_manifest"]["files"][0]["path"] = "/tmp/escaped-detail.tsv"
        obj["manifest_sha256"] = audit.canonical_sha256(obj["manifest"])
        evidence_path.write_text(json.dumps(obj, indent=2, sort_keys=True), encoding="utf-8")
        with pytest.raises(audit.AuditError, match="escapes original large root"):
            audit.verify_committed_evidence(evidence_path, check_raw=False)
    finally:
        evidence_path.write_bytes(original_json)


def test_frozen_worktree_metadata_matches_original_provenance():
    assert source_audit._worktree_metadata() == source_audit.FROZEN_WORKTREE_METADATA_S255
    assert source_audit.FROZEN_WORKTREE_METADATA_S255["worktree_path"] == (
        source_audit.ORIGINAL_WORKTREE_PATH_S255
    )
