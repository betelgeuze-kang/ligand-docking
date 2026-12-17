#!/usr/bin/env python3
"""Wave 19 SF-1C request-lifecycle assessment and non-approving request generator.

This module is intentionally static and fail-closed:

* it reads frozen Wave 14/16 evidence, Wave 18 final-review evidence, the latest
  Wave 18 data-contract classification, Agent A closure criteria, and an
  itemized external-evidence manifest;
* it uses strict JSON types (no truthiness coercion, no duplicate keys);
* it never evaluates or grants a user approval, never creates an execution
  authorization, and never executes a scorer, worker, CASF input or molecule.

The request generator emits only ``READY_FOR_APPROVAL``.  ``APPROVED``,
``CONSUMED`` and execution remain in the separate explicit approval and
single-use execution layers.  By default generation is blocked because the
real external evidence manifest and real request parameters do not exist.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.r7.sf1c_request_lifecycle import (  # noqa: E402
    APPROVAL_CONDITIONS,
    TRANSITION_REQUIREMENTS,
    TRANSITIONS,
)

SCHEMA = "r7-sf1c-wave19-request-lifecycle/1.0.0"
SCHEMA_VERSION = "1.0.0"
REVIEW_INTAKE_SCHEMA = "r7-sf1c-wave19-wave18-review-intake/1.0.0"
DATA_CONTRACT_SCHEMA = "r7-wave18-sf1b-sf1c-data-contract-audit/1.0.0"
RUNTIME_READINESS_SCHEMA = "r7-wave19-runtime-identity-readiness/1.0.0"
CLOSURE_CRITERIA_SCHEMA = "r7-wave19-sf1c-closure-criteria/1.0.0"
EXTERNAL_EVIDENCE_SCHEMA = "r7-sf1c-wave19-external-evidence/1.0.0"
REQUEST_PARAMETERS_SCHEMA = "r7-sf1c-wave19-request-parameters/1.0.0"
REQUEST_SCHEMA = "r7-sf1c-wave19-execution-request/1.0.0"
REQUEST_NO_EXECUTION_STATEMENT = (
    "READY_FOR_APPROVAL is not APPROVED. No user approval, execution authorization, worker call, "
    "scorer call, docking run, native call or molecular calculation is performed by this generator."
)

REAL_EVIDENCE_SCOPE = "REAL_EVIDENCE"
SYNTHETIC_EVIDENCE_SCOPE = "SYNTHETIC_TEST_FIXTURE"
EXTERNAL_REAL_SCOPE = "REAL_EXTERNAL_EVIDENCE_ONLY"
EXTERNAL_SYNTHETIC_SCOPE = "SYNTHETIC_TEST_FIXTURE"
DATA_EVIDENCE_SCOPE = "STATIC_ANALYSIS_ONLY"

WAVE14_SCHEMA = "r7-sf1c-wave14-execution-request-draft/1.0.0"
WAVE14_TARGET_ID = "1gpk"
WAVE14_CANDIDATE_IDS = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231")
WAVE14_REQUEST_SHA256 = "c2abe5e0f6a3bbe0447b84d79f07e0fc8241e2a21c60244cd0a368ab40b87dbc"
WAVE14_MANIFEST_SHA256 = "1fa27311ac16c4e68dba5579cb0e3b5473cdeca7d686a3383e81ad54abc5f682"
CUMULATIVE_EVALUATOR_CALLS = 104
PLANNED_EVALUATOR_CALLS = 4
WAVE18_B_VERIFICATION_REL = "r7-evidence/r7-wave18-agent-b-ledger-binding/verification-report.json"
WAVE18_MAIN_MANIFEST_REL = "r7-evidence/r7-wave18-main-integration/FILE-SHA.tsv"
WAVE18_A_AUDIT_REPORT_REL = "r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json"

WAVE14_PACKAGE_REL = "r7-evidence/r7-sf1c-wave14-request"
WAVE14_REQUEST_DRAFT_REL = f"{WAVE14_PACKAGE_REL}/request-draft.json"
WAVE14_MANIFEST_REL = f"{WAVE14_PACKAGE_REL}/FILE-SHA.tsv"
WAVE16_REVALIDATION_REL = "r7-evidence/r7-sf1c-wave16-request-revalidation/revalidation-report.json"
DATA_CONTRACT_REL = "r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json"
RUNTIME_READINESS_REL = "r7-evidence/r7-wave19-agent-b-runtime-readiness/runtime-readiness.json"
CLOSURE_CRITERIA_REL = "r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json"
EXTERNAL_EVIDENCE_REL = "r7-evidence/r7-wave19-external-evidence/manifest.json"
REQUEST_PARAMETERS_REL = "r7-evidence/r7-sf1c-wave19-request-inputs/request-parameters.json"
DEFAULT_REQUEST_OUT_REL = "r7-evidence/r7-sf1c-wave19-request"
DEFAULT_OUT_REL = "r7-evidence/r7-sf1c-wave19-request-lifecycle"
REVIEW_INTAKE_REL = f"{DEFAULT_OUT_REL}/wave18-final-review-intake.json"

EVIDENCE_CLASSES = (
    "RUNTIME_REQUIRED",
    "AUTHORITY_REQUIRED",
    "SCIENTIFIC_REQUIRED",
)
OPEN_CLASSES = EVIDENCE_CLASSES
OPEN_STATUS = "OPEN_RECLASSIFIED_NO_CLOSURE"
CLOSED_STATUSES = {
    "RESOLVED_WAVE14_PRESERVED",
    "RESOLVED_WAVE17_SOURCE_CONVERTER_PRESERVED",
}
_OPEN_FINDING_IDS = (
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
    "WORKER-REQUEST-001",
    "PRODUCT-INTEGRATION-001",
)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class LifecycleInputError(ValueError):
    """Malformed or contradictory lifecycle evidence."""


class RequestGenerationBlocked(RuntimeError):
    """Generation is blocked by unmet conditions or missing parameters."""

    def __init__(self, message: str, *, blocked_by: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.blocked_by = tuple(blocked_by)


class RequestIndependenceError(LifecycleInputError):
    """A generated request is not independent from frozen Wave 14 evidence."""


@dataclass(frozen=True)
class EvidencePaths:
    evidence_root: Path
    review_intake: Path
    data_contract: Path
    closure_criteria: Path
    external_evidence: Path
    request_parameters: Path
    runtime_readiness: Path
    request_out_dir: Path
    lifecycle_out_dir: Path
    wave14_package_dir: Path
    wave16_revalidation: Path


def default_paths(evidence_root: Path | str = ROOT) -> EvidencePaths:
    root = Path(evidence_root).resolve()
    return EvidencePaths(
        evidence_root=root,
        review_intake=root / REVIEW_INTAKE_REL,
        data_contract=root / DATA_CONTRACT_REL,
        closure_criteria=root / CLOSURE_CRITERIA_REL,
        external_evidence=root / EXTERNAL_EVIDENCE_REL,
        request_parameters=root / REQUEST_PARAMETERS_REL,
        runtime_readiness=root / RUNTIME_READINESS_REL,
        request_out_dir=root / DEFAULT_REQUEST_OUT_REL,
        lifecycle_out_dir=root / DEFAULT_OUT_REL,
        wave14_package_dir=root / WAVE14_PACKAGE_REL,
        wave16_revalidation=root / WAVE16_REVALIDATION_REL,
    )


def _abs(root: Path, path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate.resolve()
    return (root / candidate).resolve()


def _rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise LifecycleInputError(f"path escapes evidence root: {path}") from exc


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        raise LifecycleInputError(f"file missing: {path}")
    return _sha256_bytes(path.read_bytes())


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _strict_bool(value: Any, label: str) -> bool:
    if type(value) is not bool:
        raise LifecycleInputError(f"{label}: expected JSON boolean, got {type(value).__name__}")
    return value


def _strict_int(value: Any, label: str) -> int:
    if type(value) is not int:
        raise LifecycleInputError(f"{label}: expected JSON integer, got {type(value).__name__}")
    return value


def _strict_str(value: Any, label: str) -> str:
    if type(value) is not str:
        raise LifecycleInputError(f"{label}: expected JSON string, got {type(value).__name__}")
    return value


def _strict_list(value: Any, label: str) -> list[Any]:
    if type(value) is not list:
        raise LifecycleInputError(f"{label}: expected JSON array, got {type(value).__name__}")
    return value


def _strict_mapping(value: Any, label: str) -> dict[str, Any]:
    if type(value) is not dict:
        raise LifecycleInputError(f"{label}: expected JSON object, got {type(value).__name__}")
    return value


def _require_keys(mapping: Mapping[str, Any], keys: Sequence[str], label: str) -> None:
    missing = [key for key in keys if key not in mapping]
    if missing:
        raise LifecycleInputError(f"{label}: missing required key(s): {', '.join(missing)}")


def _nonempty_str(value: Any, label: str) -> str:
    text = _strict_str(value, label)
    if not text.strip():
        raise LifecycleInputError(f"{label}: must be a non-empty string")
    return text


def _string_list(value: Any, label: str, *, allow_empty: bool = False) -> list[str]:
    items = _strict_list(value, label)
    if not items and not allow_empty:
        raise LifecycleInputError(f"{label}: must not be empty")
    result: list[str] = []
    for index, item in enumerate(items):
        result.append(_nonempty_str(item, f"{label}[{index}]"))
    return result


def _text_or_string_list(value: Any, label: str) -> list[str]:
    if type(value) is str:
        return [_nonempty_str(value, label)]
    return _string_list(value, label)


def _unique(items: Sequence[str], label: str) -> list[str]:
    if len(items) != len(set(items)):
        raise LifecycleInputError(f"{label}: duplicate entries are not allowed")
    return list(items)


def _load_json(path: Path, label: str) -> Any:
    if not path.is_file():
        raise LifecycleInputError(f"{label}: file missing: {path}")
    text = path.read_text(encoding="utf-8")

    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise LifecycleInputError(f"{label}: duplicate JSON key {key!r}")
            result[key] = value
        return result

    try:
        return json.loads(text, object_pairs_hook=reject_duplicates)
    except json.JSONDecodeError as exc:
        raise LifecycleInputError(f"{label}: invalid JSON: {exc}") from exc


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _assert_manifest_path_safe(path_text: str, label: str) -> str:
    relative = Path(path_text)
    if relative.is_absolute() or ".." in relative.parts:
        raise LifecycleInputError(f"{label}: unsafe manifest path {path_text!r}")
    return relative.as_posix()


def _read_manifest(path: Path, label: str) -> list[dict[str, Any]]:
    if not path.is_file():
        raise LifecycleInputError(f"{label}: manifest missing: {path}")
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        raise LifecycleInputError(f"{label}: empty manifest")
    header = lines[0].split("\t")
    entries: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    if header == ["sha256", "files"]:
        for line_no, line in enumerate(lines[1:], start=2):
            parts = line.rsplit("\t", 1)
            if len(parts) != 2:
                raise LifecycleInputError(f"{label}:{line_no}: expected 2 tab-separated columns")
            digest, raw_path = parts
            if not _HEX64.fullmatch(digest):
                raise LifecycleInputError(f"{label}:{line_no}: invalid sha256")
            rel_path = _assert_manifest_path_safe(raw_path, f"{label}:{line_no}")
            if rel_path in seen_paths:
                raise LifecycleInputError(f"{label}:{line_no}: duplicate path {rel_path}")
            seen_paths.add(rel_path)
            entries.append({"path": rel_path, "sha256": digest, "bytes": None})
    elif header == ["sha256", "bytes", "path"]:
        for line_no, line in enumerate(lines[1:], start=2):
            parts = line.split("\t")
            if len(parts) != 3:
                raise LifecycleInputError(f"{label}:{line_no}: expected 3 tab-separated columns")
            digest, raw_bytes, raw_path = parts
            if not _HEX64.fullmatch(digest):
                raise LifecycleInputError(f"{label}:{line_no}: invalid sha256")
            try:
                size = int(raw_bytes)
            except ValueError as exc:
                raise LifecycleInputError(f"{label}:{line_no}: invalid byte count") from exc
            if size < 0:
                raise LifecycleInputError(f"{label}:{line_no}: negative byte count")
            rel_path = _assert_manifest_path_safe(raw_path, f"{label}:{line_no}")
            if rel_path in seen_paths:
                raise LifecycleInputError(f"{label}:{line_no}: duplicate path {rel_path}")
            seen_paths.add(rel_path)
            entries.append({"path": rel_path, "sha256": digest, "bytes": size})
    else:
        raise LifecycleInputError(f"{label}: unsupported manifest header: {header!r}")
    return entries


def _verify_manifest_entries(
    root: Path,
    entries: Sequence[Mapping[str, Any]],
    label: str,
    *,
    required_paths: Sequence[str] = (),
) -> None:
    present: set[str] = set()
    for entry in entries:
        rel_path = _strict_str(entry.get("path"), f"{label}.path")
        digest = _strict_str(entry.get("sha256"), f"{label}.sha256")
        if not _HEX64.fullmatch(digest):
            raise LifecycleInputError(f"{label}: invalid sha256 for {rel_path}")
        path = _abs(root, rel_path)
        try:
            path.relative_to(root.resolve())
        except ValueError as exc:
            raise LifecycleInputError(f"{label}: path escapes root: {rel_path}") from exc
        actual = _sha256_file(path)
        if actual != digest:
            raise LifecycleInputError(f"{label}: sha256 mismatch for {rel_path}")
        if entry.get("bytes") is not None:
            expected_size = _strict_int(entry.get("bytes"), f"{label}.bytes")
            if path.stat().st_size != expected_size:
                raise LifecycleInputError(f"{label}: byte size mismatch for {rel_path}")
        present.add(rel_path)
    missing = [path for path in required_paths if path not in present]
    if missing:
        raise LifecycleInputError(f"{label}: manifest missing required path(s): {', '.join(missing)}")


def _verify_wave14_package(evidence_root: Path) -> dict[str, Any]:
    package_dir = (evidence_root / WAVE14_PACKAGE_REL).resolve()
    manifest_path = evidence_root / WAVE14_MANIFEST_REL
    entries = _read_manifest(manifest_path, "wave14 manifest")
    if len(entries) != 6:
        raise LifecycleInputError(f"wave14 manifest: expected 6 entries, got {len(entries)}")
    manifest_sha = _sha256_file(manifest_path)
    if manifest_sha != WAVE14_MANIFEST_SHA256:
        raise LifecycleInputError("wave14 manifest sha256 changed from frozen value")
    package_prefix = WAVE14_PACKAGE_REL + "/"
    for entry in entries:
        if not entry["path"].startswith(package_prefix):
            raise LifecycleInputError(f"wave14 manifest contains out-of-package path: {entry['path']}")
    _verify_manifest_entries(evidence_root, entries, "wave14 manifest")
    expected_files = {entry["path"] for entry in entries}
    expected_files.add(WAVE14_MANIFEST_REL)
    actual_files = {
        _rel(evidence_root, path)
        for path in package_dir.rglob("*")
        if path.is_file()
    }
    if actual_files != expected_files:
        raise LifecycleInputError(
            "wave14 package file set differs from manifest: "
            f"unexpected={sorted(actual_files - expected_files)} missing={sorted(expected_files - actual_files)}"
        )
    draft_path = evidence_root / WAVE14_REQUEST_DRAFT_REL
    draft = _load_json(draft_path, "wave14 request draft")
    draft_map = _strict_mapping(draft, "wave14 request draft")
    _require_keys(
        draft_map,
        ("contract", "status", "executable", "ready_for_approval", "target_id", "candidate_ids"),
        "wave14 request draft",
    )
    if _strict_str(draft_map["contract"], "wave14.contract") != WAVE14_SCHEMA:
        raise LifecycleInputError("wave14 request draft contract mismatch")
    if _strict_str(draft_map["status"], "wave14.status") != "DRAFT_BLOCKED":
        raise LifecycleInputError("wave14 request draft is not DRAFT_BLOCKED")
    if _strict_bool(draft_map["executable"], "wave14.executable") is not False:
        raise LifecycleInputError("wave14 request draft is unexpectedly executable")
    if _strict_bool(draft_map["ready_for_approval"], "wave14.ready_for_approval") is not False:
        raise LifecycleInputError("wave14 request draft is unexpectedly ready_for_approval")
    if _strict_str(draft_map["target_id"], "wave14.target_id") != WAVE14_TARGET_ID:
        raise LifecycleInputError("wave14 request target_id mismatch")
    candidate_ids = _string_list(draft_map["candidate_ids"], "wave14.candidate_ids")
    if tuple(candidate_ids) != WAVE14_CANDIDATE_IDS:
        raise LifecycleInputError("wave14 request candidate_ids mismatch")
    draft_sha = _sha256_file(draft_path)
    if draft_sha != WAVE14_REQUEST_SHA256:
        raise LifecycleInputError("wave14 request-draft sha256 changed from frozen value")
    return {
        "manifest_sha256": manifest_sha,
        "manifest_entry_count": 6,
        "request_draft_sha256": draft_sha,
        "target_id": WAVE14_TARGET_ID,
        "candidate_ids": list(WAVE14_CANDIDATE_IDS),
        "package_dir": WAVE14_PACKAGE_REL,
        "status": "FROZEN_WAVE14_EVIDENCE_UNCHANGED",
    }


def _verify_stale_revalidation(evidence_root: Path, wave14: Mapping[str, Any]) -> dict[str, Any]:
    path = evidence_root / WAVE16_REVALIDATION_REL
    report = _strict_mapping(_load_json(path, "wave16 revalidation"), "wave16 revalidation")
    _require_keys(
        report,
        ("schema", "status", "executable", "ready_for_approval", "authorization", "gates", "wave14_request_package"),
        "wave16 revalidation",
    )
    if _strict_str(report["schema"], "revalidation.schema") != "r7-sf1c-wave15-request-revalidation/1.0.0":
        raise LifecycleInputError("wave16 revalidation schema mismatch")
    if _strict_str(report["status"], "revalidation.status") != "WAVE14_REQUEST_STALE_REVALIDATED":
        raise LifecycleInputError("wave16 revalidation status mismatch")
    if _strict_bool(report["executable"], "revalidation.executable") is not False:
        raise LifecycleInputError("wave16 revalidation unexpectedly executable")
    if _strict_bool(report["ready_for_approval"], "revalidation.ready_for_approval") is not False:
        raise LifecycleInputError("wave16 revalidation unexpectedly ready")
    authorization = _strict_mapping(report["authorization"], "revalidation.authorization")
    _require_keys(authorization, ("explicit_user_approval", "granted"), "revalidation.authorization")
    if authorization["explicit_user_approval"] is not None:
        raise LifecycleInputError("wave16 revalidation must not contain an explicit user approval")
    if _strict_bool(authorization["granted"], "revalidation.authorization.granted") is not False:
        raise LifecycleInputError("wave16 revalidation must not be granted")
    gates = _strict_mapping(report["gates"], "revalidation.gates")
    if _strict_str(gates.get("sf1c_real_scoring"), "revalidation.gates.sf1c_real_scoring") != "NOT_AUTHORIZED":
        raise LifecycleInputError("wave16 revalidation real scoring gate mismatch")
    if _strict_str(gates.get("production"), "revalidation.gates.production") != "HOLD":
        raise LifecycleInputError("wave16 revalidation production gate mismatch")
    if _strict_int(gates.get("cumulative_evaluator_calls"), "revalidation.gates.cumulative_evaluator_calls") != CUMULATIVE_EVALUATOR_CALLS:
        raise LifecycleInputError("wave16 revalidation evaluator accounting mismatch")
    package = _strict_mapping(report["wave14_request_package"], "revalidation.wave14_request_package")
    _require_keys(
        package,
        (
            "declared_executable",
            "declared_ready_for_approval",
            "declared_status",
            "file_manifest_entries",
            "file_manifest_errors",
            "file_manifest_matches",
            "request_draft_sha256",
            "status",
        ),
        "revalidation.wave14_request_package",
    )
    if _strict_bool(package["declared_executable"], "revalidation.package.declared_executable") is not False:
        raise LifecycleInputError("wave14 package declared executable mismatch")
    if _strict_bool(package["declared_ready_for_approval"], "revalidation.package.declared_ready_for_approval") is not False:
        raise LifecycleInputError("wave14 package declared ready mismatch")
    if _strict_str(package["declared_status"], "revalidation.package.declared_status") != "DRAFT_BLOCKED":
        raise LifecycleInputError("wave14 package declared status mismatch")
    if _strict_int(package["file_manifest_entries"], "revalidation.package.file_manifest_entries") != 6:
        raise LifecycleInputError("wave14 package file count mismatch")
    if _strict_int(package["file_manifest_matches"], "revalidation.package.file_manifest_matches") != 6:
        raise LifecycleInputError("wave14 package file match count mismatch")
    errors = _strict_list(package["file_manifest_errors"], "revalidation.package.file_manifest_errors")
    if errors:
        raise LifecycleInputError("wave14 package has manifest errors")
    if _strict_str(package["status"], "revalidation.package.status") != "FROZEN_WAVE14_EVIDENCE_UNCHANGED":
        raise LifecycleInputError("wave14 package status mismatch")
    if _strict_str(package["request_draft_sha256"], "revalidation.package.request_draft_sha256") != wave14["request_draft_sha256"]:
        raise LifecycleInputError("revalidation request-draft sha256 does not match frozen Wave14 draft")
    return {
        "sha256": _sha256_file(path),
        "status": "WAVE14_REQUEST_STALE_REVALIDATED",
        "executable": False,
        "ready_for_approval": False,
        "cumulative_evaluator_calls": CUMULATIVE_EVALUATOR_CALLS,
        "wave14_request_draft_sha256": wave14["request_draft_sha256"],
    }


def _verify_review_intake(evidence_root: Path, path: Path) -> dict[str, Any]:
    intake = _strict_mapping(_load_json(path, "wave18 review intake"), "wave18 review intake")
    _require_keys(
        intake,
        (
            "schema",
            "review_id",
            "verdict",
            "evidence_scope",
            "execution_controls_final_review",
            "production_factory_p0",
            "historical_evidence_policy",
            "approval_phase_started",
            "execution_authorized",
            "supporting_evidence",
        ),
        "wave18 review intake",
    )
    if _strict_str(intake["schema"], "intake.schema") != REVIEW_INTAKE_SCHEMA:
        raise LifecycleInputError("wave18 review intake schema mismatch")
    if _strict_str(intake["verdict"], "intake.verdict") != "ACCEPTED_FOR_SYNTHETIC_SCOPE":
        raise LifecycleInputError("wave18 review verdict mismatch")
    if _strict_str(intake["evidence_scope"], "intake.evidence_scope") != "SYNTHETIC_SOFTWARE_SCOPE_ONLY":
        raise LifecycleInputError("wave18 review evidence scope mismatch")
    controls = _strict_mapping(intake["execution_controls_final_review"], "intake.execution_controls_final_review")
    if _strict_str(controls.get("status"), "intake.controls.status") != "ACCEPTED":
        raise LifecycleInputError("wave18 execution-controls final review is not accepted")
    p0 = _strict_mapping(intake["production_factory_p0"], "intake.production_factory_p0")
    if _strict_str(p0.get("status"), "intake.p0.status") != "CLOSED":
        raise LifecycleInputError("wave18 production-factory P0 is not closed")
    if _strict_str(intake["historical_evidence_policy"], "intake.historical_evidence_policy") != "READ_ONLY_NO_REPIN":
        raise LifecycleInputError("wave18 review historical evidence policy mismatch")
    if _strict_bool(intake["approval_phase_started"], "intake.approval_phase_started") is not False:
        raise LifecycleInputError("wave18 review intake must not start approval phase")
    if _strict_bool(intake["execution_authorized"], "intake.execution_authorized") is not False:
        raise LifecycleInputError("wave18 review intake must not authorize execution")
    entries = _strict_list(intake["supporting_evidence"], "intake.supporting_evidence")
    if not entries:
        raise LifecycleInputError("wave18 review intake has no supporting evidence")
    seen: set[str] = set()
    normalized: list[dict[str, str]] = []
    for index, raw in enumerate(entries):
        entry = _strict_mapping(raw, f"intake.supporting_evidence[{index}]")
        rel_path = _assert_manifest_path_safe(
            _nonempty_str(entry.get("path"), f"intake.supporting_evidence[{index}].path"),
            f"intake.supporting_evidence[{index}]",
        )
        digest = _strict_str(entry.get("sha256"), f"intake.supporting_evidence[{index}].sha256")
        if not _HEX64.fullmatch(digest):
            raise LifecycleInputError(f"intake.supporting_evidence[{index}]: invalid sha256")
        if rel_path in seen:
            raise LifecycleInputError(f"intake.supporting_evidence: duplicate path {rel_path}")
        seen.add(rel_path)
        actual = _sha256_file(_abs(evidence_root, rel_path))
        if actual != digest:
            raise LifecycleInputError(f"intake supporting evidence sha256 mismatch: {rel_path}")
        normalized.append({"path": rel_path, "sha256": digest})
    missing = [required for required in (WAVE18_B_VERIFICATION_REL, WAVE18_MAIN_MANIFEST_REL) if required not in seen]
    if missing:
        raise LifecycleInputError(f"wave18 review intake missing required supporting evidence: {', '.join(missing)}")
    return {
        "sha256": _sha256_file(path),
        "verdict": "ACCEPTED_FOR_SYNTHETIC_SCOPE",
        "evidence_scope": "SYNTHETIC_SOFTWARE_SCOPE_ONLY",
        "production_factory_p0": "CLOSED",
        "supporting_evidence": normalized,
        "approval_phase_started": False,
        "execution_authorized": False,
    }


def _verify_data_contract(evidence_root: Path, path: Path) -> dict[str, Any]:
    report = _strict_mapping(_load_json(path, "wave18 data-contract report"), "wave18 data-contract report")
    _require_keys(
        report,
        ("schema", "classification", "findings", "provenance_matrix", "report_self_scan"),
        "wave18 data-contract report",
    )
    if _strict_str(report["schema"], "data_contract.schema") != DATA_CONTRACT_SCHEMA:
        raise LifecycleInputError("wave18 data-contract report schema mismatch")
    classification = _strict_mapping(report["classification"], "data_contract.classification")
    _require_keys(
        classification,
        (
            "open_finding_ids",
            "remaining_after_wave18",
            "closed_in_wave18",
            "source_converter_closable_open_finding_ids",
            "finding_status",
            "finding_classes",
            "primary_class_counts",
            "required_class_counts",
            "row_status_counts",
            "total_rows",
        ),
        "data_contract.classification",
    )
    remaining = _strict_mapping(classification["remaining_after_wave18"], "classification.remaining_after_wave18")
    if _strict_int(remaining.get("blockers"), "remaining.blockers") != 8:
        raise LifecycleInputError("data-contract blocker count is not 8")
    if _strict_int(remaining.get("gaps"), "remaining.gaps") != 1:
        raise LifecycleInputError("data-contract gap count is not 1")
    if _strict_int(remaining.get("total"), "remaining.total") != 9:
        raise LifecycleInputError("data-contract open total is not 9")
    if _strict_int(classification["total_rows"], "classification.total_rows") != 116:
        raise LifecycleInputError("data-contract provenance row total is not 116")
    if _string_list(classification["closed_in_wave18"], "classification.closed_in_wave18", allow_empty=True):
        raise LifecycleInputError("data-contract must not report Wave18 closures")
    if _string_list(
        classification["source_converter_closable_open_finding_ids"],
        "classification.source_converter_closable_open_finding_ids",
        allow_empty=True,
    ):
        raise LifecycleInputError("remaining open findings must not be source-converter closable")
    findings_raw = _strict_mapping(report["findings"], "data_contract.findings")
    if len(findings_raw) != 15:
        raise LifecycleInputError(f"data-contract findings count mismatch: {len(findings_raw)}")
    statuses = _strict_mapping(classification["finding_status"], "classification.finding_status")
    classes = _strict_mapping(classification["finding_classes"], "classification.finding_classes")
    if set(statuses) != set(findings_raw) or len(statuses) != 15:
        raise LifecycleInputError("finding_status keys do not match findings")
    open_items: list[dict[str, Any]] = []
    closed_count = 0
    for finding_id, raw in findings_raw.items():
        finding = _strict_mapping(raw, f"findings[{finding_id}]")
        _require_keys(
            finding,
            (
                "id",
                "severity",
                "wave18_closed",
                "wave18_status",
                "wave18_primary_class",
                "wave18_required_classes",
                "wave18_source_converter_closable",
            ),
            f"findings[{finding_id}]",
        )
        if _strict_str(finding["id"], f"findings[{finding_id}].id") != finding_id:
            raise LifecycleInputError(f"finding id mismatch for {finding_id}")
        severity = _strict_str(finding["severity"], f"findings[{finding_id}].severity")
        if severity not in {"BLOCKER", "GAP"}:
            raise LifecycleInputError(f"invalid severity for {finding_id}")
        closed = _strict_bool(finding["wave18_closed"], f"findings[{finding_id}].wave18_closed")
        status = _strict_str(finding["wave18_status"], f"findings[{finding_id}].wave18_status")
        classification_status = _strict_str(statuses[finding_id], f"finding_status[{finding_id}]")
        if closed:
            closed_count += 1
            closed_specs = {
                "RESOLVED_PRIOR_WAVE_PRESERVED": ("RESOLVED_WAVE14_PRESERVED", "PRIOR_WAVE_RESOLVED"),
                "RESOLVED_WAVE17_SOURCE_CONVERTER_PRESERVED": (
                    "RESOLVED_WAVE17_SOURCE_CONVERTER_PRESERVED",
                    "SOURCE_CONVERTER_VERIFIED",
                ),
            }
            if status not in closed_specs:
                raise LifecycleInputError(f"invalid closed status for {finding_id}")
            expected_classification_status, expected_primary = closed_specs[status]
            if classification_status != expected_classification_status:
                raise LifecycleInputError(f"finding_status mismatch for {finding_id}")
            if _strict_str(finding["wave18_primary_class"], f"findings[{finding_id}].wave18_primary_class") != expected_primary:
                raise LifecycleInputError(f"closed finding class mismatch for {finding_id}")
            closed_required = _string_list(
                finding["wave18_required_classes"],
                f"findings[{finding_id}].wave18_required_classes",
                allow_empty=True,
            )
            if closed_required:
                raise LifecycleInputError(f"closed finding {finding_id} must not have required classes")
            if _strict_bool(
                finding["wave18_source_converter_closable"],
                f"findings[{finding_id}].wave18_source_converter_closable",
            ) is not True:
                raise LifecycleInputError(f"closed finding {finding_id} source-converter flag mismatch")
            continue
        if classification_status != status or status != OPEN_STATUS:
            raise LifecycleInputError(f"invalid open status for {finding_id}")
        if _strict_bool(
            finding["wave18_source_converter_closable"],
            f"findings[{finding_id}].wave18_source_converter_closable",
        ):
            raise LifecycleInputError(f"open finding {finding_id} cannot be source-converter closable")
        primary = _strict_str(finding["wave18_primary_class"], f"findings[{finding_id}].wave18_primary_class")
        if primary not in OPEN_CLASSES:
            raise LifecycleInputError(f"invalid primary class for {finding_id}")
        required = _string_list(
            finding["wave18_required_classes"],
            f"findings[{finding_id}].wave18_required_classes",
        )
        _unique(required, f"findings[{finding_id}].wave18_required_classes")
        if any(cls not in OPEN_CLASSES for cls in required):
            raise LifecycleInputError(f"invalid required classes for {finding_id}")
        if primary not in required:
            raise LifecycleInputError(f"primary class for {finding_id} is not in required_classes")
        class_entry = _strict_mapping(classes.get(finding_id), f"finding_classes[{finding_id}]")
        if _strict_str(class_entry.get("primary_class"), f"finding_classes[{finding_id}].primary_class") != primary:
            raise LifecycleInputError(f"classification primary class mismatch for {finding_id}")
        class_required = _string_list(
            class_entry.get("required_classes"),
            f"finding_classes[{finding_id}].required_classes",
        )
        if set(class_required) != set(required):
            raise LifecycleInputError(f"classification required classes mismatch for {finding_id}")
        if _strict_bool(
            class_entry.get("source_converter_closable"),
            f"finding_classes[{finding_id}].source_converter_closable",
        ):
            raise LifecycleInputError(f"classification source-converter flag mismatch for {finding_id}")
        open_items.append(
            {
                "finding_id": finding_id,
                "kind": severity,
                "primary_class": primary,
                "required_classes": required,
            }
        )
    open_ids = sorted(item["finding_id"] for item in open_items)
    if open_ids != sorted(_OPEN_FINDING_IDS):
        raise LifecycleInputError("open finding IDs do not match expected 9 findings")
    declared_open = _string_list(classification["open_finding_ids"], "classification.open_finding_ids")
    if sorted(declared_open) != open_ids:
        raise LifecycleInputError("classification open_finding_ids mismatch")
    if closed_count != 6:
        raise LifecycleInputError("closed finding count is not 6")
    if sum(1 for item in open_items if item["kind"] == "BLOCKER") != 8:
        raise LifecycleInputError("open blocker count is not 8")
    if sum(1 for item in open_items if item["kind"] == "GAP") != 1:
        raise LifecycleInputError("open gap count is not 1")
    row_counts = _strict_mapping(classification["row_status_counts"], "classification.row_status_counts")
    expected_row_counts = {
        "SOURCE_CONVERTER_VERIFIED": 58,
        "RUNTIME_REQUIRED": 33,
        "AUTHORITY_REQUIRED": 21,
        "SCIENTIFIC_REQUIRED": 4,
    }
    if set(row_counts) != set(expected_row_counts):
        raise LifecycleInputError("classification row_status_counts keys mismatch")
    for key, expected in expected_row_counts.items():
        if _strict_int(row_counts[key], f"row_status_counts.{key}") != expected:
            raise LifecycleInputError(f"classification row count mismatch for {key}")
    matrix = _strict_list(report["provenance_matrix"], "data_contract.provenance_matrix")
    if len(matrix) != 116:
        raise LifecycleInputError("provenance_matrix must contain 116 rows")
    observed_counts = {key: 0 for key in expected_row_counts}
    for index, raw in enumerate(matrix):
        row = _strict_mapping(raw, f"provenance_matrix[{index}]")
        row_class = _strict_str(row.get("wave18_row_class"), f"provenance_matrix[{index}].wave18_row_class")
        if row_class not in observed_counts:
            raise LifecycleInputError(f"invalid row class at provenance_matrix[{index}]")
        if _strict_bool(row.get("wave18_row_finding_closure"), f"provenance_matrix[{index}].wave18_row_finding_closure"):
            raise LifecycleInputError(f"provenance row {index} unexpectedly claims finding closure")
        observed_counts[row_class] += 1
    if observed_counts != expected_row_counts:
        raise LifecycleInputError("provenance row class counts do not match summary")
    self_scan = _strict_mapping(report["report_self_scan"], "data_contract.report_self_scan")
    hits = _strict_list(self_scan.get("product_authority_object_hits"), "report_self_scan.product_authority_object_hits")
    if hits:
        raise LifecycleInputError("data-contract report claims product/authority object hits")
    if _strict_bool(
        self_scan.get("no_full_product_or_authority_object_shape"),
        "report_self_scan.no_full_product_or_authority_object_shape",
    ) is not True:
        raise LifecycleInputError("data-contract report self-scan flag is not true")
    return {
        "sha256": _sha256_file(path),
        "scope": "LATEST_DATA_CONTRACT_CLASSIFICATION_ONLY",
        "open_finding_ids": open_ids,
        "open_items": open_items,
        "open_blockers": 8,
        "open_gaps": 1,
        "closed_findings": closed_count,
        "row_status_counts": expected_row_counts,
        "total_rows": 116,
        "source_converter_closed_scope": "SUPERSEDED_BY_WAVE18_NO_NEW_CLOSURES",
        "no_product_or_authority_object": True,
    }


def _verify_closure_criteria(path: Path, data: Mapping[str, Any]) -> dict[str, Any]:
    if not path.is_file():
        return {
            "met": False,
            "status": "EVIDENCE_MISSING",
            "sha256": None,
            "item_count": 0,
            "items": [],
            "errors": [f"missing Agent A Wave19 closure criteria: {path.name}"],
        }
    raw = _strict_mapping(_load_json(path, "wave19 closure criteria"), "wave19 closure criteria")
    _require_keys(
        raw,
        ("schema", "evidence_scope", "all_items_open", "item_count", "blocker_count", "gap_count", "items"),
        "wave19 closure criteria",
    )
    if _strict_str(raw["schema"], "closure.schema") != CLOSURE_CRITERIA_SCHEMA:
        raise LifecycleInputError("wave19 closure criteria schema mismatch")
    if _strict_str(raw["evidence_scope"], "closure.evidence_scope") != DATA_EVIDENCE_SCOPE:
        raise LifecycleInputError("wave19 closure criteria evidence scope mismatch")
    if _strict_bool(raw["all_items_open"], "closure.all_items_open") is not True:
        raise LifecycleInputError("wave19 closure criteria must keep all items open")
    if _strict_int(raw["item_count"], "closure.item_count") != 9:
        raise LifecycleInputError("wave19 closure criteria item count is not 9")
    if _strict_int(raw["blocker_count"], "closure.blocker_count") != 8:
        raise LifecycleInputError("wave19 closure criteria blocker count is not 8")
    if _strict_int(raw["gap_count"], "closure.gap_count") != 1:
        raise LifecycleInputError("wave19 closure criteria gap count is not 1")
    items_raw = _strict_list(raw["items"], "closure.items")
    if len(items_raw) != 9:
        raise LifecycleInputError("wave19 closure criteria must list 9 items")
    by_id: dict[str, dict[str, Any]] = {}
    data_items = {item["finding_id"]: item for item in data["open_items"]}
    for index, item_raw in enumerate(items_raw):
        item = _strict_mapping(item_raw, f"closure.items[{index}]")
        _require_keys(
            item,
            (
                "finding_id",
                "kind",
                "status",
                "primary_class",
                "required_classes",
                "software_converter_closable",
                "required_evidence",
                "required_approval_scope",
                "validation_owner_roles",
                "closure_criteria",
                "can_close_without_external_evidence",
                "can_close_synthetic_only",
            ),
            f"closure.items[{index}]",
        )
        finding_id = _strict_str(item["finding_id"], f"closure.items[{index}].finding_id")
        if finding_id in by_id:
            raise LifecycleInputError(f"duplicate closure item: {finding_id}")
        if finding_id not in data_items:
            raise LifecycleInputError(f"closure item not in latest data contract: {finding_id}")
        expected = data_items[finding_id]
        if _strict_str(item["kind"], f"closure.items[{finding_id}].kind") != expected["kind"]:
            raise LifecycleInputError(f"closure kind mismatch for {finding_id}")
        if _strict_str(item["status"], f"closure.items[{finding_id}].status") != "OPEN":
            raise LifecycleInputError(f"closure item {finding_id} is not OPEN")
        if _strict_str(item["primary_class"], f"closure.items[{finding_id}].primary_class") != expected["primary_class"]:
            raise LifecycleInputError(f"closure primary class mismatch for {finding_id}")
        required = _string_list(item["required_classes"], f"closure.items[{finding_id}].required_classes")
        _unique(required, f"closure.items[{finding_id}].required_classes")
        if set(required) != set(expected["required_classes"]):
            raise LifecycleInputError(f"closure required classes do not match latest data contract for {finding_id}")
        if _strict_bool(
            item["software_converter_closable"],
            f"closure.items[{finding_id}].software_converter_closable",
        ):
            raise LifecycleInputError(f"closure item {finding_id} cannot be software-converter closable")
        required_evidence = _string_list(item["required_evidence"], f"closure.items[{finding_id}].required_evidence")
        approval_scope = _string_list(
            item["required_approval_scope"],
            f"closure.items[{finding_id}].required_approval_scope",
        )
        owners = _string_list(item["validation_owner_roles"], f"closure.items[{finding_id}].validation_owner_roles")
        criteria = _text_or_string_list(item["closure_criteria"], f"closure.items[{finding_id}].closure_criteria")
        if _strict_bool(
            item["can_close_without_external_evidence"],
            f"closure.items[{finding_id}].can_close_without_external_evidence",
        ):
            raise LifecycleInputError(f"closure item {finding_id} cannot close without external evidence")
        if _strict_bool(
            item["can_close_synthetic_only"],
            f"closure.items[{finding_id}].can_close_synthetic_only",
        ):
            raise LifecycleInputError(f"closure item {finding_id} cannot close with synthetic-only evidence")
        by_id[finding_id] = {
            "finding_id": finding_id,
            "kind": expected["kind"],
            "status": "OPEN",
            "primary_class": expected["primary_class"],
            "required_classes": required,
            "software_converter_closable": False,
            "required_evidence": required_evidence,
            "required_approval_scope": approval_scope,
            "validation_owner_roles": owners,
            "closure_criteria": criteria,
            "can_close_without_external_evidence": False,
            "can_close_synthetic_only": False,
        }
    if set(by_id) != set(data_items):
        raise LifecycleInputError("closure criteria item set does not match latest data contract")
    return {
        "met": True,
        "status": "CLOSURE_CRITERIA_COMPLETE",
        "sha256": _sha256_file(path),
        "item_count": 9,
        "items": [by_id[finding_id] for finding_id in sorted(by_id)],
        "errors": [],
    }


def _verify_runtime_readiness(evidence_root: Path, path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise LifecycleInputError("Wave 19 Agent B runtime-readiness report is missing")
    report = _strict_mapping(_load_json(path, "wave19 runtime readiness"), "wave19 runtime readiness")
    _require_keys(
        report,
        (
            "schema",
            "wave",
            "evaluator_cumulative_calls",
            "rows",
            "summary",
            "sf1c_execution_approval",
            "baseline",
            "blocking_items",
            "unconfirmed_items",
            "no_execution_statement",
        ),
        "wave19 runtime readiness",
    )
    if _strict_str(report["schema"], "runtime_readiness.schema") != RUNTIME_READINESS_SCHEMA:
        raise LifecycleInputError("wave19 runtime readiness schema mismatch")
    if _strict_int(report["wave"], "runtime_readiness.wave") != 19:
        raise LifecycleInputError("wave19 runtime readiness wave mismatch")
    if _strict_int(
        report["evaluator_cumulative_calls"], "runtime_readiness.evaluator_cumulative_calls"
    ) != CUMULATIVE_EVALUATOR_CALLS:
        raise LifecycleInputError("wave19 runtime readiness evaluator accounting mismatch")
    rows = _strict_list(report["rows"], "runtime_readiness.rows")
    if len(rows) != 21:
        raise LifecycleInputError("wave19 runtime readiness row count mismatch")
    summary = _strict_mapping(report["summary"], "runtime_readiness.summary")
    if _strict_int(summary.get("row_count"), "runtime_readiness.summary.row_count") != len(rows):
        raise LifecycleInputError("wave19 runtime readiness summary row_count mismatch")
    if _strict_int(
        summary.get("cumulative_evaluator_calls"),
        "runtime_readiness.summary.cumulative_evaluator_calls",
    ) != CUMULATIVE_EVALUATOR_CALLS:
        raise LifecycleInputError("wave19 runtime readiness summary evaluator mismatch")
    verification_counts = _strict_mapping(
        summary.get("runtime_verification_counts"),
        "runtime_readiness.summary.runtime_verification_counts",
    )
    expected_classes = {"RUNTIME_REQUIRED", "UNVERIFIED", "SYNTHETIC_VERIFIED"}
    if set(verification_counts) != expected_classes:
        raise LifecycleInputError("wave19 runtime readiness verification classes mismatch")
    if sum(
        _strict_int(verification_counts[key], f"runtime_verification_counts.{key}")
        for key in expected_classes
    ) != len(rows):
        raise LifecycleInputError("wave19 runtime readiness verification count sum mismatch")
    approval = _strict_mapping(
        report["sf1c_execution_approval"], "runtime_readiness.sf1c_execution_approval"
    )
    if _strict_bool(approval.get("present"), "runtime_readiness.sf1c_execution_approval.present") is not False:
        raise LifecycleInputError("wave19 runtime readiness must not report an SF-1C execution approval")
    if _strict_str(
        approval.get("lifecycle_state"), "runtime_readiness.sf1c_execution_approval.lifecycle_state"
    ) != "DRAFT_BLOCKED":
        raise LifecycleInputError("wave19 runtime readiness lifecycle state mismatch")
    if _string_list(
        approval.get("approval_ids"),
        "runtime_readiness.sf1c_execution_approval.approval_ids",
        allow_empty=True,
    ):
        raise LifecycleInputError("wave19 runtime readiness must not list an SF-1C approval id")
    baseline = _strict_mapping(report["baseline"], "runtime_readiness.baseline")
    if _strict_bool(baseline.get("all_match"), "runtime_readiness.baseline.all_match") is not True:
        raise LifecycleInputError("wave19 runtime readiness baseline does not match")
    unconfirmed = _strict_list(report["unconfirmed_items"], "runtime_readiness.unconfirmed_items")
    blocking = _strict_list(report["blocking_items"], "runtime_readiness.blocking_items")
    if not unconfirmed or not blocking:
        raise LifecycleInputError("wave19 runtime readiness must record blocking and unconfirmed items")
    if not _nonempty_str(report["no_execution_statement"], "runtime_readiness.no_execution_statement"):
        raise LifecycleInputError("wave19 runtime readiness no-execution statement missing")
    return {
        "sha256": _sha256_file(path),
        "schema": RUNTIME_READINESS_SCHEMA,
        "row_count": len(rows),
        "unconfirmed_item_count": len(unconfirmed),
        "blocking_item_count": len(blocking),
        "sf1c_execution_approval_present": False,
    }


def _verify_external_evidence(
    evidence_root: Path,
    path: Path,
    data: Mapping[str, Any],
    *,
    synthetic_fixture: bool,
) -> dict[str, Any]:
    data_items = {item["finding_id"]: item for item in data["open_items"]}
    missing_summary = [
        {
            "finding_id": item["finding_id"],
            "kind": item["kind"],
            "primary_class": item["primary_class"],
            "required_classes": list(item["required_classes"]),
        }
        for item in data["open_items"]
    ]
    if not path.is_file():
        return {
            "met": False,
            "status": "MISSING_REAL_EXTERNAL_EVIDENCE",
            "sha256": None,
            "evidence_scope": None,
            "items": [],
            "missing_items": missing_summary,
            "errors": ["real Wave 19 external evidence manifest is not present"],
        }
    raw = _strict_mapping(_load_json(path, "wave19 external evidence"), "wave19 external evidence")
    _require_keys(raw, ("schema", "evidence_scope", "items"), "wave19 external evidence")
    if _strict_str(raw["schema"], "external.schema") != EXTERNAL_EVIDENCE_SCHEMA:
        raise LifecycleInputError("wave19 external evidence schema mismatch")
    scope = _strict_str(raw["evidence_scope"], "external.evidence_scope")
    expected_scope = EXTERNAL_SYNTHETIC_SCOPE if synthetic_fixture else EXTERNAL_REAL_SCOPE
    if scope != expected_scope:
        raise LifecycleInputError(
            f"wave19 external evidence scope mismatch: expected {expected_scope}, got {scope}"
        )
    items_raw = _strict_list(raw["items"], "external.items")
    by_id: dict[str, dict[str, Any]] = {}
    for index, item_raw in enumerate(items_raw):
        item = _strict_mapping(item_raw, f"external.items[{index}]")
        _require_keys(item, ("finding_id", "approval_scopes", "evidence"), f"external.items[{index}]")
        finding_id = _strict_str(item["finding_id"], f"external.items[{index}].finding_id")
        if finding_id in by_id:
            raise LifecycleInputError(f"duplicate external evidence item: {finding_id}")
        if finding_id not in data_items:
            raise LifecycleInputError(f"external evidence item not in latest data contract: {finding_id}")
        approval_scopes = _string_list(item["approval_scopes"], f"external.items[{finding_id}].approval_scopes")
        evidence_entries = _strict_list(item["evidence"], f"external.items[{finding_id}].evidence")
        covered: set[str] = set()
        normalized_entries: list[dict[str, str]] = []
        for entry_index, entry_raw in enumerate(evidence_entries):
            entry = _strict_mapping(entry_raw, f"external.items[{finding_id}].evidence[{entry_index}]")
            _require_keys(
                entry,
                ("evidence_class", "path", "sha256"),
                f"external.items[{finding_id}].evidence[{entry_index}]",
            )
            evidence_class = _strict_str(
                entry["evidence_class"],
                f"external.items[{finding_id}].evidence[{entry_index}].evidence_class",
            )
            if evidence_class not in EVIDENCE_CLASSES:
                raise LifecycleInputError(f"invalid evidence class for {finding_id}: {evidence_class}")
            rel_path = _assert_manifest_path_safe(
                _nonempty_str(entry["path"], f"external.items[{finding_id}].evidence[{entry_index}].path"),
                f"external.items[{finding_id}].evidence[{entry_index}]",
            )
            digest = _strict_str(
                entry["sha256"],
                f"external.items[{finding_id}].evidence[{entry_index}].sha256",
            )
            if not _HEX64.fullmatch(digest):
                raise LifecycleInputError(f"invalid evidence sha256 for {finding_id}")
            actual = _sha256_file(_abs(evidence_root, rel_path))
            if actual != digest:
                raise LifecycleInputError(f"external evidence sha256 mismatch: {rel_path}")
            covered.add(evidence_class)
            normalized_entries.append({"evidence_class": evidence_class, "path": rel_path, "sha256": digest})
        required = set(data_items[finding_id]["required_classes"])
        if not required.issubset(covered):
            raise LifecycleInputError(
                f"external evidence for {finding_id} does not cover required classes: {sorted(required - covered)}"
            )
        by_id[finding_id] = {
            "finding_id": finding_id,
            "approval_scopes": approval_scopes,
            "evidence": normalized_entries,
            "covered_classes": sorted(covered),
        }
    if set(by_id) != set(data_items):
        raise LifecycleInputError("external evidence must cover exactly the 9 open findings")
    return {
        "met": True,
        "status": "EXTERNAL_EVIDENCE_PRESENT",
        "sha256": _sha256_file(path),
        "evidence_scope": scope,
        "items": [by_id[finding_id] for finding_id in sorted(by_id)],
        "missing_items": [],
        "errors": [],
    }


def _validate_request_parameters(
    path: Path,
    wave14: Mapping[str, Any],
    *,
    synthetic_fixture: bool,
) -> dict[str, Any]:
    if type(synthetic_fixture) is not bool:
        raise LifecycleInputError("synthetic_fixture must be a JSON boolean")
    params = _strict_mapping(_load_json(path, "wave19 request parameters"), "wave19 request parameters")
    _require_keys(
        params,
        (
            "schema",
            "evidence_scope",
            "target_id",
            "candidate_ids",
            "planned_command",
            "ledger_root",
            "approval_binding_store_identity",
            "budget",
            "approval_scope",
        ),
        "wave19 request parameters",
    )
    if _strict_str(params["schema"], "request_parameters.schema") != REQUEST_PARAMETERS_SCHEMA:
        raise LifecycleInputError("wave19 request parameters schema mismatch")
    expected_scope = SYNTHETIC_EVIDENCE_SCOPE if synthetic_fixture else REAL_EVIDENCE_SCOPE
    if _strict_str(params["evidence_scope"], "request_parameters.evidence_scope") != expected_scope:
        raise LifecycleInputError("wave19 request parameters evidence scope mismatch")
    if _strict_str(params["target_id"], "request_parameters.target_id") != wave14["target_id"]:
        raise LifecycleInputError("wave19 request parameters target_id does not match frozen Wave14 package")
    candidates = _string_list(params["candidate_ids"], "request_parameters.candidate_ids")
    if candidates != list(wave14["candidate_ids"]):
        raise LifecycleInputError("wave19 request parameters candidate_ids do not match frozen Wave14 package")
    planned_command = _string_list(params["planned_command"], "request_parameters.planned_command")
    ledger_root = _nonempty_str(params["ledger_root"], "request_parameters.ledger_root")
    store = _strict_mapping(
        params["approval_binding_store_identity"],
        "request_parameters.approval_binding_store_identity",
    )
    if _strict_str(store.get("store_kind"), "approval_binding_store_identity.store_kind") != "production":
        raise LifecycleInputError("request parameters must bind a production approval binding store")
    _nonempty_str(store.get("store_id"), "approval_binding_store_identity.store_id")
    budget = _strict_mapping(params["budget"], "request_parameters.budget")
    _require_keys(
        budget,
        ("max_scorer_calls", "planned_calls", "cumulative_before", "cumulative_after_if_approved", "single_use"),
        "request_parameters.budget",
    )
    if _strict_int(budget["max_scorer_calls"], "budget.max_scorer_calls") != PLANNED_EVALUATOR_CALLS:
        raise LifecycleInputError("request parameters max_scorer_calls must be 4")
    if _strict_int(budget["planned_calls"], "budget.planned_calls") != PLANNED_EVALUATOR_CALLS:
        raise LifecycleInputError("request parameters planned_calls must be 4")
    if _strict_int(budget["cumulative_before"], "budget.cumulative_before") != CUMULATIVE_EVALUATOR_CALLS:
        raise LifecycleInputError("request parameters cumulative_before must be 104")
    if _strict_int(budget["cumulative_after_if_approved"], "budget.cumulative_after_if_approved") != (
        CUMULATIVE_EVALUATOR_CALLS + PLANNED_EVALUATOR_CALLS
    ):
        raise LifecycleInputError("request parameters cumulative_after_if_approved mismatch")
    if _strict_bool(budget["single_use"], "budget.single_use") is not True:
        raise LifecycleInputError("request parameters must be single-use")
    scope = _strict_mapping(params["approval_scope"], "request_parameters.approval_scope")
    _require_keys(scope, ("target_id", "candidate_ids", "max_scorer_calls", "single_use"), "approval_scope")
    if _strict_str(scope["target_id"], "approval_scope.target_id") != wave14["target_id"]:
        raise LifecycleInputError("approval_scope target mismatch")
    if _string_list(scope["candidate_ids"], "approval_scope.candidate_ids") != list(wave14["candidate_ids"]):
        raise LifecycleInputError("approval_scope candidate mismatch")
    if _strict_int(scope["max_scorer_calls"], "approval_scope.max_scorer_calls") != PLANNED_EVALUATOR_CALLS:
        raise LifecycleInputError("approval_scope max_scorer_calls mismatch")
    if _strict_bool(scope["single_use"], "approval_scope.single_use") is not True:
        raise LifecycleInputError("approval_scope must be single-use")
    identity_sha = _sha256_bytes(_canonical_bytes(store))
    return {
        "sha256": _sha256_file(path),
        "evidence_scope": expected_scope,
        "target_id": wave14["target_id"],
        "candidate_ids": list(wave14["candidate_ids"]),
        "planned_command": planned_command,
        "ledger_root": ledger_root,
        "approval_binding_store_identity": dict(store),
        "approval_binding_store_identity_sha256": identity_sha,
        "budget": dict(budget),
        "approval_scope": dict(scope),
    }


def _live_contracts() -> dict[str, Any]:
    from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
    from betelgeuze_engine_v2.docking import external_real_scorer_inputs as inputs
    from betelgeuze_engine_v2.docking import external_real_scorer_worker as worker
    from betelgeuze_engine_v2.docking import external_scoring_context as context_module
    from betelgeuze_engine_v2.docking import r7_sf1b_contract_registry as registry
    from betelgeuze_engine_v2.docking import r7_sf1b_sf1c_product_bridge as bridge
    from betelgeuze_engine_v2.docking import scorer_v1 as scorer

    return {
        "source": "LIVE_IMPLEMENTATION_CONSTANTS",
        "sf1b_contract_registry": dict(registry.SF1B_APPROVAL_CONTRACTS),
        "entry": {
            "sf1_entry_contract": entry.SF1_ENTRY_CONTRACT,
            "sf1_scoring_request_contract": entry.SF1_SCORING_REQUEST_CONTRACT,
            "sf1_execution_approval_contract": entry.SF1_EXECUTION_APPROVAL_CONTRACT,
            "approval_contract": entry.APPROVAL_CONTRACT,
            "sf1_score_result_contract": entry.SF1_SCORE_RESULT_CONTRACT,
            "sf1_result_contract": entry.SF1_RESULT_CONTRACT,
            "sf1_call_accounting_contract": entry.SF1_CALL_ACCOUNTING_CONTRACT,
            "sf1_execution_command_contract": entry.SF1_EXECUTION_COMMAND_CONTRACT,
            "sf1_request_package_contract": entry.SF1_REQUEST_PACKAGE_CONTRACT,
        },
        "context": {
            "external_scoring_context_contract": context_module.EXTERNAL_SCORING_CONTEXT_CONTRACT,
            "context_contract": registry.CONTEXT_CONTRACT,
            "conversion_contract": registry.CONVERSION_CONTRACT,
            "proposal_binding_contract": registry.PROPOSAL_BINDING_CONTRACT,
            "dry_run_contract": registry.DRY_RUN_CONTRACT,
        },
        "worker": {
            "worker_request_contract": worker.WORKER_REQUEST_CONTRACT,
            "worker_response_contract": worker.WORKER_RESPONSE_CONTRACT,
        },
        "bridge": {
            "sf1c_product_bridge_contract": bridge.SF1C_PRODUCT_BRIDGE_CONTRACT,
            "sf1c_product_bridge_amendment_contract": bridge.SF1C_PRODUCT_BRIDGE_AMENDMENT_CONTRACT,
            "worker_request_contract": bridge.WORKER_REQUEST_CONTRACT,
        },
        "scorer": {
            "scorer_v1_id": scorer.SCORER_V1_ID,
            "scorer_v1_version": scorer.SCORER_V1_VERSION,
            "scorer_v1_score_id": scorer.SCORER_V1_SCORE_ID,
            "scorer_v1_config_schema_id": scorer.SCORER_V1_CONFIG_SCHEMA_ID,
            "scorer_v1_context_schema_id": scorer.SCORER_V1_CONTEXT_SCHEMA_ID,
            "scorer_v1_backend_receipt_schema_id": scorer.SCORER_V1_BACKEND_RECEIPT_SCHEMA_ID,
        },
        "inputs": {
            "scorer_identity_pin_contract": inputs.SCORER_IDENTITY_PIN_CONTRACT,
            "native_extension_pin_contract": inputs.NATIVE_EXTENSION_PIN_CONTRACT,
            "backend_receipt_binding_contract": inputs.BACKEND_RECEIPT_BINDING_CONTRACT,
            "prepared_target_input_contract": inputs.PREPARED_TARGET_INPUT_CONTRACT,
            "prepared_candidate_input_contract": inputs.PREPARED_CANDIDATE_INPUT_CONTRACT,
            "real_scorer_input_contract": inputs.REAL_SCORER_INPUT_CONTRACT,
        },
    }


def _source_pins() -> dict[str, Any]:
    from tools.r7.build_sf1c_wave14_request import SOURCE_PATHS

    extra = (
        "tools/r7/sf1c_request_lifecycle.py",
        "tools/r7/sf1c_wave19_request_lifecycle.py",
    )
    paths: list[str] = []
    for rel_path in list(SOURCE_PATHS) + list(extra):
        if rel_path not in paths:
            paths.append(rel_path)
    pins = []
    for rel_path in sorted(paths):
        file_path = ROOT / rel_path
        if not file_path.is_file():
            raise LifecycleInputError(f"source pin missing: {rel_path}")
        pins.append({"path": rel_path, "sha256": _sha256_file(file_path), "bytes": file_path.stat().st_size})
    return {
        "source": "LIVE_WORKTREE_SOURCE_PINS",
        "note": "Pins bind current source bytes for the generated request; they are not an approval or a runtime identity claim.",
        "paths": pins,
    }


def _assess(
    evidence_root: Path,
    *,
    synthetic_fixture: bool,
) -> dict[str, Any]:
    if type(synthetic_fixture) is not bool:
        raise LifecycleInputError("synthetic_fixture must be a JSON boolean")
    if synthetic_fixture:
        resolved = evidence_root.resolve()
        real_root = ROOT.resolve()
        if resolved == real_root or resolved.is_relative_to(real_root):
            raise LifecycleInputError("synthetic fixture evidence root must be outside the real repository")
    paths = default_paths(evidence_root)
    wave14 = _verify_wave14_package(evidence_root)
    revalidation = _verify_stale_revalidation(evidence_root, wave14)
    review = _verify_review_intake(evidence_root, paths.review_intake)
    data = _verify_data_contract(evidence_root, paths.data_contract)
    readiness = _verify_runtime_readiness(evidence_root, paths.runtime_readiness)
    closure = _verify_closure_criteria(paths.closure_criteria, data)
    external = _verify_external_evidence(
        evidence_root, paths.external_evidence, data, synthetic_fixture=synthetic_fixture
    )
    conditions = [
        {
            "id": "G1_FROZEN_WAVE14_REQUEST_PRESERVED",
            "met": True,
            "status": "FROZEN_WAVE14_EVIDENCE_UNCHANGED",
            "evidence_sha256": wave14["manifest_sha256"],
            "evidence_path": WAVE14_MANIFEST_REL,
            "detail": "Wave 14 request draft and all 6 manifest entries are unchanged; target/candidate scope is frozen.",
        },
        {
            "id": "G2_FROZEN_WAVE14_REQUEST_STALE_NOT_EXECUTABLE",
            "met": True,
            "status": "WAVE14_REQUEST_STALE_REVALIDATED",
            "evidence_sha256": revalidation["sha256"],
            "evidence_path": WAVE16_REVALIDATION_REL,
            "detail": "Wave 14/16 evidence proves the old draft is stale, non-executable and not approved.",
        },
        {
            "id": "G3_EXECUTION_CONTROLS_FINAL_REVIEW_ACCEPTED",
            "met": True,
            "status": "EXECUTION_CONTROLS_FINAL_REVIEW_ACCEPTED",
            "evidence_sha256": review["sha256"],
            "evidence_path": REVIEW_INTAKE_REL,
            "detail": "Wave 18 final review accepted the synthetic execution-control scope and closed production-factory P0.",
        },
        {
            "id": "G4_LATEST_DATA_CONTRACT_CLASSIFIED",
            "met": True,
            "status": "LATEST_DATA_CONTRACT_CLASSIFIED",
            "evidence_sha256": data["sha256"],
            "evidence_path": DATA_CONTRACT_REL,
            "detail": "9 open items (8 blockers + 1 gap) are bound to the latest 116-row Wave 18 classification with no new closures.",
        },
        {
            "id": "G5_REMAINING_ITEMS_CLASSIFIED_WITH_NON_SOFTWARE_CLOSURE_CRITERIA",
            "met": closure["met"],
            "status": closure["status"],
            "evidence_sha256": closure["sha256"],
            "evidence_path": CLOSURE_CRITERIA_REL,
            "detail": "All 9 open items have item-specific non-software closure criteria, evidence classes, approval scope and validation owners.",
        },
        {
            "id": "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT",
            "met": external["met"],
            "status": external["status"],
            "evidence_sha256": external["sha256"],
            "evidence_path": EXTERNAL_EVIDENCE_REL,
            "detail": "Required actual runtime/authority/scientific evidence and approval scope are present and hash-verified per open item.",
        },
    ]
    return {
        "paths": paths,
        "wave14": wave14,
        "revalidation": revalidation,
        "review": review,
        "data": data,
        "closure": closure,
        "external": external,
        "readiness": readiness,
        "conditions": conditions,
        "all_conditions_met": all(condition["met"] for condition in conditions),
        "unmet_condition_ids": [condition["id"] for condition in conditions if not condition["met"]],
    }


def _validate_request_package(
    package_dir: Path,
    evidence_root: Path,
    *,
    synthetic_fixture: bool,
) -> dict[str, Any]:
    if type(synthetic_fixture) is not bool:
        raise LifecycleInputError("synthetic_fixture must be a JSON boolean")
    resolved_dir = package_dir.resolve()
    root = evidence_root.resolve()
    if not resolved_dir.is_relative_to(root):
        raise RequestIndependenceError("request package directory is outside the evidence root")
    wave14_dir = (evidence_root / WAVE14_PACKAGE_REL).resolve()
    if resolved_dir == wave14_dir or resolved_dir.is_relative_to(wave14_dir):
        raise RequestIndependenceError("request package directory overlaps frozen Wave 14 evidence")
    package_path = resolved_dir / "request-package.json"
    package = _strict_mapping(_load_json(package_path, "generated request package"), "generated request package")
    _require_keys(
        package,
        (
            "schema",
            "status",
            "evidence_scope",
            "synthetic_only",
            "single_use",
            "execution_authorized",
            "approval_issued",
            "target_id",
            "candidate_ids",
            "wave14_independence",
            "contracts",
            "source_pins",
            "generation_conditions",
            "inputs",
            "bound_values",
            "approval_bindings_required",
            "generated_by",
            "generation_report_schema",
            "request_contract",
            "no_execution_statement",
        ),
        "generated request package",
    )
    if _strict_str(package["schema"], "request_package.schema") != REQUEST_SCHEMA:
        raise RequestIndependenceError("generated request package schema mismatch")
    if _strict_str(package["status"], "request_package.status") != "READY_FOR_APPROVAL":
        raise RequestIndependenceError("generated request package is not READY_FOR_APPROVAL")
    if _strict_str(package["generated_by"], "request_package.generated_by") != "tools/r7/sf1c_wave19_request_lifecycle.py":
        raise RequestIndependenceError("generated request package producer mismatch")
    if _strict_str(package["generation_report_schema"], "request_package.generation_report_schema") != SCHEMA:
        raise RequestIndependenceError("generated request package generation report schema mismatch")
    expected_contract = {
        "schema": REQUEST_SCHEMA,
        "single_use": True,
        "approval_issued": False,
        "execution_authorized": False,
    }
    if package["request_contract"] != expected_contract:
        raise RequestIndependenceError("generated request package request contract mismatch")
    if _strict_str(package["no_execution_statement"], "request_package.no_execution_statement") != REQUEST_NO_EXECUTION_STATEMENT:
        raise RequestIndependenceError("generated request package no-execution statement mismatch")
    expected_scope = SYNTHETIC_EVIDENCE_SCOPE if synthetic_fixture else REAL_EVIDENCE_SCOPE
    if _strict_str(package["evidence_scope"], "request_package.evidence_scope") != expected_scope:
        raise RequestIndependenceError("generated request package evidence scope mismatch")
    if _strict_bool(package["synthetic_only"], "request_package.synthetic_only") is not synthetic_fixture:
        raise RequestIndependenceError("generated request package synthetic_only flag mismatch")
    if _strict_bool(package["single_use"], "request_package.single_use") is not True:
        raise RequestIndependenceError("generated request package must be single-use")
    if _strict_bool(package["execution_authorized"], "request_package.execution_authorized") is not False:
        raise RequestIndependenceError("generated request package must not authorize execution")
    if _strict_bool(package["approval_issued"], "request_package.approval_issued") is not False:
        raise RequestIndependenceError("generated request package must not issue approval")
    if _strict_str(package["target_id"], "request_package.target_id") != WAVE14_TARGET_ID:
        raise RequestIndependenceError("generated request package target mismatch")
    if _string_list(package["candidate_ids"], "request_package.candidate_ids") != list(WAVE14_CANDIDATE_IDS):
        raise RequestIndependenceError("generated request package candidate mismatch")
    wave14_independence = _strict_mapping(package["wave14_independence"], "request_package.wave14_independence")
    _require_keys(
        wave14_independence,
        (
            "wave14_manifest_sha256",
            "wave14_request_draft_sha256",
            "wave14_manifest_entries_verified",
            "output_dir_isolated_from_wave14",
            "new_request_contract_differs_from_wave14",
            "wave14_package_after_generation_verified",
        ),
        "request_package.wave14_independence",
    )
    if _strict_str(
        wave14_independence["wave14_request_draft_sha256"],
        "wave14_independence.wave14_request_draft_sha256",
    ) != WAVE14_REQUEST_SHA256:
        raise RequestIndependenceError("request package does not bind frozen Wave 14 draft digest")
    if _strict_int(
        wave14_independence["wave14_manifest_entries_verified"],
        "wave14_independence.wave14_manifest_entries_verified",
    ) != 6:
        raise RequestIndependenceError("request package Wave 14 manifest count mismatch")
    if _strict_bool(
        wave14_independence["output_dir_isolated_from_wave14"],
        "wave14_independence.output_dir_isolated_from_wave14",
    ) is not True:
        raise RequestIndependenceError("request package reports unsafe output isolation")
    if _strict_bool(
        wave14_independence["new_request_contract_differs_from_wave14"],
        "wave14_independence.new_request_contract_differs_from_wave14",
    ) is not True:
        raise RequestIndependenceError("request package reports non-independent request contract")
    if _strict_bool(
        wave14_independence["wave14_package_after_generation_verified"],
        "wave14_independence.wave14_package_after_generation_verified",
    ) is not True:
        raise RequestIndependenceError("request package does not bind post-generation Wave 14 verification")
    wave14 = _verify_wave14_package(evidence_root)
    if _strict_str(
        wave14_independence["wave14_manifest_sha256"],
        "wave14_independence.wave14_manifest_sha256",
    ) != wave14["manifest_sha256"]:
        raise RequestIndependenceError("request package Wave 14 manifest digest does not match live frozen manifest")
    if package["schema"] == WAVE14_SCHEMA:
        raise RequestIndependenceError("request package reuses the frozen Wave 14 contract")
    package_sha = _sha256_file(package_path)
    if package_sha == wave14["request_draft_sha256"]:
        raise RequestIndependenceError("request package digest equals frozen Wave 14 draft digest")
    manifest_path = resolved_dir / "FILE-SHA.tsv"
    entries = _read_manifest(manifest_path, "request package manifest")
    _verify_manifest_entries(
        evidence_root,
        entries,
        "request package manifest",
        required_paths=(_rel(evidence_root, package_path),),
    )
    expected_files = {entry["path"] for entry in entries}
    expected_files.add(_rel(evidence_root, manifest_path))
    actual_files = {_rel(evidence_root, path) for path in resolved_dir.rglob("*") if path.is_file()}
    if actual_files != expected_files:
        raise RequestIndependenceError(
            "request package file set differs from manifest: "
            f"unexpected={sorted(actual_files - expected_files)} missing={sorted(expected_files - actual_files)}"
        )
    if package["contracts"] != _live_contracts():
        raise RequestIndependenceError("request package contract IDs do not match live implementation constants")
    expected_inputs = {
        "wave14_manifest": WAVE14_MANIFEST_REL,
        "wave16_revalidation": WAVE16_REVALIDATION_REL,
        "wave18_review_intake": REVIEW_INTAKE_REL,
        "wave18_data_contract": DATA_CONTRACT_REL,
        "wave19_closure_criteria": CLOSURE_CRITERIA_REL,
        "wave19_runtime_readiness": RUNTIME_READINESS_REL,
        "wave19_external_evidence": EXTERNAL_EVIDENCE_REL,
        "request_parameters": REQUEST_PARAMETERS_REL,
    }
    inputs = _strict_mapping(package["inputs"], "request_package.inputs")
    if set(inputs) != set(expected_inputs):
        raise RequestIndependenceError(
            "request package input binding keys do not match the Wave 19 input contract"
        )
    for name, expected_rel in expected_inputs.items():
        binding = _strict_mapping(inputs[name], f"request_package.inputs.{name}")
        _require_keys(binding, ("path", "sha256"), f"request_package.inputs.{name}")
        if _strict_str(binding["path"], f"request_package.inputs.{name}.path") != expected_rel:
            raise RequestIndependenceError(
                f"request package input path mismatch for {name}: expected {expected_rel}"
            )
        input_path = (evidence_root / expected_rel).resolve()
        if not input_path.is_relative_to(root) or not input_path.is_file():
            raise RequestIndependenceError(f"request package input is unavailable: {name}")
        if _strict_str(binding["sha256"], f"request_package.inputs.{name}.sha256") != _sha256_file(input_path):
            raise RequestIndependenceError(f"request package input digest mismatch: {name}")
    params = _validate_request_parameters(
        evidence_root / REQUEST_PARAMETERS_REL, wave14, synthetic_fixture=synthetic_fixture
    )
    expected_bound = {
        "planned_command": params["planned_command"],
        "ledger_root": params["ledger_root"],
        "approval_binding_store_identity": params["approval_binding_store_identity"],
        "approval_binding_store_identity_sha256": params["approval_binding_store_identity_sha256"],
        "budget": params["budget"],
        "approval_scope": params["approval_scope"],
    }
    bound = _strict_mapping(package["bound_values"], "request_package.bound_values")
    if set(bound) != set(expected_bound):
        raise RequestIndependenceError("request package bound value keys mismatch")
    if _canonical_bytes(bound) != _canonical_bytes(expected_bound):
        raise RequestIndependenceError("request package bound values do not match request parameters")
    conditions = _strict_list(package["generation_conditions"], "request_package.generation_conditions")
    if len(conditions) != 6:
        raise RequestIndependenceError("request package must bind six generation conditions")
    for index, condition_raw in enumerate(conditions):
        condition = _strict_mapping(condition_raw, f"request_package.generation_conditions[{index}]")
        if _strict_bool(condition.get("met"), f"generation_conditions[{index}].met") is not True:
            raise RequestIndependenceError("request package includes an unmet generation condition")
    expected_conditions = _assess(root, synthetic_fixture=synthetic_fixture)["conditions"]
    if conditions != expected_conditions:
        raise RequestIndependenceError(
            "request package generation conditions do not match current assessed conditions"
        )
    bindings = _strict_mapping(
        package["approval_bindings_required"], "request_package.approval_bindings_required"
    )
    if _strict_bool(
        bindings.get("request_package_digest_must_be_bound_by_approval"),
        "approval_bindings_required.request_package_digest_must_be_bound_by_approval",
    ) is not True:
        raise RequestIndependenceError("request package does not require approval digest binding")
    if _strict_bool(bindings.get("single_use"), "approval_bindings_required.single_use") is not True:
        raise RequestIndependenceError("request package approval binding must be single-use")
    if _strict_str(bindings.get("approver"), "approval_bindings_required.approver") != "explicit_user_only":
        raise RequestIndependenceError("request package approver must be explicit_user_only")
    if _string_list(
        bindings.get("approval_condition_ids"),
        "approval_bindings_required.approval_condition_ids",
    ) != [condition["id"] for condition in APPROVAL_CONDITIONS]:
        raise RequestIndependenceError("request package approval condition ids mismatch")
    if package["source_pins"] != _source_pins():
        raise RequestIndependenceError("request package source pins do not match live source files")
    return {
        "request_package_path": _rel(evidence_root, package_path),
        "request_package_sha256": package_sha,
        "manifest_sha256": _sha256_file(manifest_path),
        "request_package_status": "READY_FOR_APPROVAL",
        "evidence_scope": expected_scope,
        "synthetic_only": synthetic_fixture,
        "execution_authorized": False,
        "approval_issued": False,
        "wave14_manifest_sha256": wave14["manifest_sha256"],
        "manifest_file_count": len(entries),
    }


def generate_request_package(
    *,
    evidence_root: Path | str = ROOT,
    out_dir: Path | str | None = None,
    synthetic_fixture: bool = False,
) -> dict[str, Any]:
    """Generate a READY_FOR_APPROVAL request only after every generation condition holds."""
    if type(synthetic_fixture) is not bool:
        raise LifecycleInputError("synthetic_fixture must be a JSON boolean")
    root = Path(evidence_root).resolve()
    if synthetic_fixture:
        real_root = ROOT.resolve()
        if root == real_root or root.is_relative_to(real_root):
            raise LifecycleInputError("synthetic fixture evidence root must be outside the real repository")
    assessment = _assess(root, synthetic_fixture=synthetic_fixture)
    if not assessment["all_conditions_met"]:
        raise RequestGenerationBlocked(
            "request generation blocked: " + ", ".join(assessment["unmet_condition_ids"]),
            blocked_by=assessment["unmet_condition_ids"],
        )
    paths = assessment["paths"]
    if not paths.request_parameters.is_file():
        raise RequestGenerationBlocked(
            "request generation blocked: request parameters are missing",
            blocked_by=("REQUEST_PARAMETERS_MISSING",),
        )
    params = _validate_request_parameters(
        paths.request_parameters, assessment["wave14"], synthetic_fixture=synthetic_fixture
    )
    target_dir = Path(out_dir).resolve() if out_dir is not None else paths.request_out_dir
    if not target_dir.is_relative_to(root):
        raise RequestGenerationBlocked("request output directory must stay inside the evidence root", blocked_by=("OUTPUT_PATH",))
    wave14_dir = paths.wave14_package_dir.resolve()
    if target_dir == wave14_dir or target_dir.is_relative_to(wave14_dir):
        raise RequestGenerationBlocked("request output directory overlaps frozen Wave 14 evidence", blocked_by=("WAVE14_ISOLATION",))
    if target_dir.exists() and any(target_dir.iterdir()):
        raise RequestGenerationBlocked(
            "request output directory is not empty; refusing to overwrite an existing request", blocked_by=("OUTPUT_NOT_EMPTY",)
        )
    before = _verify_wave14_package(root)
    contracts = _live_contracts()
    source_pins = _source_pins()
    request_package = {
        "schema": REQUEST_SCHEMA,
        "status": "READY_FOR_APPROVAL",
        "synthetic_only": bool(synthetic_fixture),
        "evidence_scope": SYNTHETIC_EVIDENCE_SCOPE if synthetic_fixture else REAL_EVIDENCE_SCOPE,
        "execution_authorized": False,
        "approval_issued": False,
        "single_use": True,
        "target_id": assessment["wave14"]["target_id"],
        "candidate_ids": list(assessment["wave14"]["candidate_ids"]),
        "generated_by": "tools/r7/sf1c_wave19_request_lifecycle.py",
        "generation_report_schema": SCHEMA,
        "request_contract": {
            "schema": REQUEST_SCHEMA,
            "single_use": True,
            "approval_issued": False,
            "execution_authorized": False,
        },
        "contracts": contracts,
        "source_pins": source_pins,
        "generation_conditions": assessment["conditions"],
        "inputs": {
            "wave14_manifest": {"path": WAVE14_MANIFEST_REL, "sha256": assessment["wave14"]["manifest_sha256"]},
            "wave16_revalidation": {"path": WAVE16_REVALIDATION_REL, "sha256": assessment["revalidation"]["sha256"]},
            "wave18_review_intake": {"path": REVIEW_INTAKE_REL, "sha256": assessment["review"]["sha256"]},
            "wave18_data_contract": {"path": DATA_CONTRACT_REL, "sha256": assessment["data"]["sha256"]},
            "wave19_closure_criteria": {"path": CLOSURE_CRITERIA_REL, "sha256": assessment["closure"]["sha256"]},
            "wave19_runtime_readiness": {"path": RUNTIME_READINESS_REL, "sha256": assessment["readiness"]["sha256"]},
            "wave19_external_evidence": {"path": EXTERNAL_EVIDENCE_REL, "sha256": assessment["external"]["sha256"]},
            "request_parameters": {"path": REQUEST_PARAMETERS_REL, "sha256": params["sha256"]},
        },
        "bound_values": {
            "planned_command": params["planned_command"],
            "ledger_root": params["ledger_root"],
            "approval_binding_store_identity": params["approval_binding_store_identity"],
            "approval_binding_store_identity_sha256": params["approval_binding_store_identity_sha256"],
            "budget": params["budget"],
            "approval_scope": params["approval_scope"],
        },
        "approval_bindings_required": {
            "request_package_digest_must_be_bound_by_approval": True,
            "single_use": True,
            "approver": "explicit_user_only",
            "approval_condition_ids": [condition["id"] for condition in APPROVAL_CONDITIONS],
            "note": "Generating READY_FOR_APPROVAL package is not an approval and authorizes no execution.",
        },
        "wave14_independence": {
            "wave14_manifest_sha256": before["manifest_sha256"],
            "wave14_request_draft_sha256": before["request_draft_sha256"],
            "wave14_manifest_entries_verified": before["manifest_entry_count"],
            "output_dir_isolated_from_wave14": True,
            "new_request_contract_differs_from_wave14": REQUEST_SCHEMA != WAVE14_SCHEMA,
            "wave14_package_after_generation_verified": True,
        },
        "no_execution_statement": REQUEST_NO_EXECUTION_STATEMENT,
    }
    target_dir.mkdir(parents=True, exist_ok=True)
    _write_json(target_dir / "request-package.json", request_package)
    (target_dir / "no-execution-statement.md").write_text(
        "# Wave 19 SF-1C Request Package — No Execution Statement\n\n"
        "This package is `READY_FOR_APPROVAL`, not `APPROVED`. It was generated by a static lifecycle tool.\n"
        "It authorizes no execution. Approval must be supplied separately and explicitly; the execution layers "
        "remain responsible for single-use approval consumption and fail-closed binding.\n",
        encoding="utf-8",
    )
    files = sorted(path for path in target_dir.iterdir() if path.is_file())
    manifest_lines = ["sha256\tbytes\tpath"]
    for file_path in files:
        manifest_lines.append(
            f"{_sha256_file(file_path)}\t{file_path.stat().st_size}\t{_rel(root, file_path)}"
        )
    manifest_path = target_dir / "FILE-SHA.tsv"
    manifest_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    after = _verify_wave14_package(root)
    if after["manifest_sha256"] != before["manifest_sha256"] or after["request_draft_sha256"] != before["request_draft_sha256"]:
        raise RequestIndependenceError("frozen Wave 14 evidence changed while generating request package")
    validation = _validate_request_package(target_dir, root, synthetic_fixture=synthetic_fixture)
    return {
        "ok": True,
        "package_validation": validation,
        "request_package_status": "READY_FOR_APPROVAL",
        "synthetic_only": bool(synthetic_fixture),
        "evidence_scope": SYNTHETIC_EVIDENCE_SCOPE if synthetic_fixture else REAL_EVIDENCE_SCOPE,
        "request_package_path": _rel(root, target_dir / "request-package.json"),
        "manifest_path": _rel(root, manifest_path),
        "request_package_sha256": _sha256_file(target_dir / "request-package.json"),
        "manifest_sha256": _sha256_file(manifest_path),
        "manifest_entry_count": len(files),
        "wave14_manifest_sha256_before": before["manifest_sha256"],
        "wave14_manifest_sha256_after": after["manifest_sha256"],
        "wave14_request_draft_sha256": before["request_draft_sha256"],
        "independence_verified": True,
        "execution_authorized": False,
        "approval_issued": False,
    }


def _validate_existing_package(
    paths: EvidencePaths,
    *,
    synthetic_fixture: bool,
) -> dict[str, Any] | None:
    package_file = paths.request_out_dir / "request-package.json"
    if not package_file.is_file():
        return None
    return _validate_request_package(
        paths.request_out_dir, paths.evidence_root, synthetic_fixture=synthetic_fixture
    )


def _approval_section(request_package_exists: bool) -> dict[str, Any]:
    conditions = []
    for condition in APPROVAL_CONDITIONS:
        conditions.append(
            {
                "id": condition["id"],
                "description": condition["description"],
                "evaluated": False,
                "met": False,
                "status": (
                    "WAITING_FOR_REQUEST_PACKAGE"
                    if not request_package_exists
                    else "REQUIRES_SEPARATE_EXPLICIT_APPROVAL_PROCESS"
                ),
            }
        )
    return {
        "evaluated": False,
        "approval_issued": False,
        "execution_authorized": False,
        "conditions": conditions,
        "note": (
            "This static lifecycle tool never evaluates or grants approval. Even a generated "
            "READY_FOR_APPROVAL package remains unapproved; execution is separately NOT_AUTHORIZED."
        ),
    }


def build_lifecycle_report(
    *,
    evidence_root: Path | str = ROOT,
    synthetic_fixture: bool = False,
    request_package_dir: Path | str | None = None,
) -> dict[str, Any]:
    root = Path(evidence_root).resolve()
    paths = default_paths(root)
    if request_package_dir is not None:
        paths = replace(paths, request_out_dir=Path(request_package_dir).resolve())
    assessment = _assess(root, synthetic_fixture=synthetic_fixture)
    existing = _validate_existing_package(paths, synthetic_fixture=synthetic_fixture)
    if existing is not None and not assessment["all_conditions_met"]:
        raise LifecycleInputError("existing generated request package exists while generation conditions are unmet")
    current_state = "READY_FOR_APPROVAL" if existing is not None else "DRAFT_BLOCKED"
    params_present = paths.request_parameters.is_file()
    params_summary: dict[str, Any] = {
        "path": REQUEST_PARAMETERS_REL,
        "present": params_present,
        "sha256": None,
        "valid": False,
    }
    params_error: str | None = None
    if params_present:
        try:
            params = _validate_request_parameters(
                paths.request_parameters, assessment["wave14"], synthetic_fixture=synthetic_fixture
            )
            params_summary["sha256"] = params["sha256"]
            params_summary["valid"] = True
        except LifecycleInputError as exc:
            params_error = str(exc)
            params_summary["error"] = params_error
    if existing is not None:
        generator_status = "REQUEST_PACKAGE_GENERATED_READY_FOR_APPROVAL"
        blocked_by: list[str] = []
    elif not assessment["all_conditions_met"]:
        generator_status = "IMPLEMENTED_BLOCKED_BY_GENERATION_CONDITIONS"
        blocked_by = list(assessment["unmet_condition_ids"])
        if params_error:
            blocked_by.append("REQUEST_PARAMETERS_INVALID")
        elif not params_present:
            blocked_by.append("REQUEST_PARAMETERS_MISSING")
    elif params_error:
        generator_status = "IMPLEMENTED_BLOCKED_BY_REQUEST_PARAMETERS"
        blocked_by = ["REQUEST_PARAMETERS_INVALID"]
    elif not params_present:
        generator_status = "IMPLEMENTED_BLOCKED_BY_REQUEST_PARAMETERS"
        blocked_by = ["REQUEST_PARAMETERS_MISSING"]
    else:
        generator_status = "IMPLEMENTED_READY_TO_GENERATE"
        blocked_by = []

    closure_items = assessment["closure"]["items"]
    external_items = {item["finding_id"]: item for item in assessment["external"]["items"]}
    external_dependencies: list[dict[str, Any]] = []
    if closure_items:
        for item in closure_items:
            external_dependencies.append(
                {
                    **item,
                    "required_external_evidence_present": item["finding_id"] in external_items,
                }
            )
    else:
        for item in assessment["data"]["open_items"]:
            external_dependencies.append(
                {
                    "finding_id": item["finding_id"],
                    "kind": item["kind"],
                    "primary_class": item["primary_class"],
                    "required_classes": list(item["required_classes"]),
                    "software_converter_closable": False,
                    "required_evidence": [],
                    "required_approval_scope": [],
                    "validation_owner_roles": [],
                    "closure_criteria": [],
                    "status": "PENDING_CLOSURE_CRITERIA",
                    "required_external_evidence_present": item["finding_id"] in external_items,
                }
            )

    transitions = []
    for from_state, targets in TRANSITIONS.items():
        for to_state in targets:
            requirements = TRANSITION_REQUIREMENTS.get((from_state, to_state), ())
            required_evidence = list(requirements.keys()) if isinstance(requirements, Mapping) else list(requirements)
            transitions.append(
                {
                    "from": from_state,
                    "to": to_state,
                    "required_evidence": required_evidence,
                }
            )

    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "mode": "SYNTHETIC_TEST_FIXTURE" if synthetic_fixture else "REAL_EVIDENCE",
        "evidence_scope": SYNTHETIC_EVIDENCE_SCOPE if synthetic_fixture else REAL_EVIDENCE_SCOPE,
        "synthetic_fixture": bool(synthetic_fixture),
        "no_execution_statement": (
            "Static lifecycle assessment only. No approval, execution authorization, scorer call, "
            "worker call, docking run, native call or molecular calculation is performed."
        ),
        "current_state": current_state,
        "request_package_exists": existing is not None,
        "request_package": existing,
        "generation_conditions": assessment["conditions"],
        "all_generation_conditions_met": assessment["all_conditions_met"],
        "unmet_generation_condition_ids": assessment["unmet_condition_ids"],
        "data_contract": {
            "schema": DATA_CONTRACT_SCHEMA,
            "sha256": assessment["data"]["sha256"],
            "scope": assessment["data"]["scope"],
            "open_finding_count": 9,
            "open_blocker_count": 8,
            "open_gap_count": 1,
            "closed_finding_count": 6,
            "provenance_row_count": 116,
            "row_status_counts": assessment["data"]["row_status_counts"],
            "no_product_or_authority_object": assessment["data"]["no_product_or_authority_object"],
        },
        "external_dependencies": external_dependencies,
        "external_evidence_manifest": {
            "path": EXTERNAL_EVIDENCE_REL,
            "present": assessment["external"]["met"],
            "status": assessment["external"]["status"],
            "sha256": assessment["external"]["sha256"],
            "evidence_scope": assessment["external"]["evidence_scope"],
            "missing_item_count": len(assessment["external"]["missing_items"]),
        },
        "request_generator": {
            "implemented": True,
            "schema": REQUEST_SCHEMA,
            "emits_status_only": "READY_FOR_APPROVAL",
            "approval_granting": False,
            "status": generator_status,
            "blocked_by": sorted(set(blocked_by)),
            "request_parameters": params_summary,
            "output_dir": _rel(root, paths.request_out_dir),
            "execution_authorized": False,
            "approval_issued": False,
        },
        "approval_phase": _approval_section(existing is not None or current_state == "READY_FOR_APPROVAL"),
        "transitions": transitions,
        "gates": {
            "wave18_final_review": "ACCEPTED_FOR_SYNTHETIC_SCOPE",
            "production_factory_p0": "CLOSED",
            "execution_controls_final_review": "ACCEPTED_SYNTHETIC_SCOPE_ONLY",
            "wave19_source_synthetic_development": "TEST_FIXTURE_ONLY" if synthetic_fixture else "IN_PROGRESS",
            "wave19_request_lifecycle": "READY_FOR_APPROVAL" if existing is not None else "DRAFT_BLOCKED",
            "wave19_request_generation": generator_status,
            "sf1c_execution_approval": "NOT_AUTHORIZED",
            "sf1c_real_scoring": "NOT_AUTHORIZED",
            "sf1b_additional_reentry": "PROHIBITED",
            "r7_1c_docking": "HOLD",
            "r8_scoring": "HOLD",
            "production": "HOLD",
            "cumulative_evaluator_calls": CUMULATIVE_EVALUATOR_CALLS,
        },
        "inputs": {
            "wave14_package": {
                "path": WAVE14_PACKAGE_REL,
                "manifest_sha256": assessment["wave14"]["manifest_sha256"],
                "request_draft_sha256": assessment["wave14"]["request_draft_sha256"],
            },
            "wave16_revalidation": {
                "path": WAVE16_REVALIDATION_REL,
                "sha256": assessment["revalidation"]["sha256"],
            },
            "wave18_review_intake": {
                "path": REVIEW_INTAKE_REL,
                "sha256": assessment["review"]["sha256"],
            },
            "wave18_data_contract": {
                "path": DATA_CONTRACT_REL,
                "sha256": assessment["data"]["sha256"],
            },
            "wave19_closure_criteria": {
                "path": CLOSURE_CRITERIA_REL,
                "sha256": assessment["closure"]["sha256"],
                "present": assessment["closure"]["met"],
            },
            "wave19_runtime_readiness": {
                "path": RUNTIME_READINESS_REL,
                "sha256": assessment["readiness"]["sha256"],
                "row_count": assessment["readiness"]["row_count"],
                "unconfirmed_item_count": assessment["readiness"]["unconfirmed_item_count"],
                "blocking_item_count": assessment["readiness"]["blocking_item_count"],
                "sf1c_execution_approval_present": False,
            },
            "wave19_external_evidence": {
                "path": EXTERNAL_EVIDENCE_REL,
                "sha256": assessment["external"]["sha256"],
                "present": assessment["external"]["met"],
            },
            "wave17_dependency_report_used": False,
        },
    }


def _tsv_escape(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return "|".join(str(item).replace("|", "/") for item in value)
    if value is None:
        return ""
    return str(value).replace("\t", " ").replace("\n", " ")


def write_evidence(
    report: Mapping[str, Any],
    *,
    out_dir: Path | str | None = None,
    evidence_root: Path | str = ROOT,
) -> dict[str, Any]:
    root = Path(evidence_root).resolve()
    target = Path(out_dir).resolve() if out_dir is not None else root / DEFAULT_OUT_REL
    if not target.is_relative_to(root):
        raise LifecycleInputError("evidence output directory must stay inside the evidence root")
    target.mkdir(parents=True, exist_ok=True)
    _write_json(target / "lifecycle-report.json", report)

    condition_lines = ["condition_id\tmet\tstatus\tevidence_sha256\tevidence_path\tdetail"]
    for condition in report.get("generation_conditions", []):
        condition_lines.append(
            "\t".join(
                [
                    _tsv_escape(condition.get("id")),
                    _tsv_escape(condition.get("met")),
                    _tsv_escape(condition.get("status")),
                    _tsv_escape(condition.get("evidence_sha256")),
                    _tsv_escape(condition.get("evidence_path")),
                    _tsv_escape(condition.get("detail")),
                ]
            )
        )
    (target / "generation-conditions.tsv").write_text("\n".join(condition_lines) + "\n", encoding="utf-8")

    approval_lines = ["condition_id\tmet\tevaluated\tstatus\tdescription"]
    for condition in report.get("approval_phase", {}).get("conditions", []):
        approval_lines.append(
            "\t".join(
                [
                    _tsv_escape(condition.get("id")),
                    _tsv_escape(condition.get("met")),
                    _tsv_escape(condition.get("evaluated")),
                    _tsv_escape(condition.get("status")),
                    _tsv_escape(condition.get("description")),
                ]
            )
        )
    (target / "approval-conditions.tsv").write_text("\n".join(approval_lines) + "\n", encoding="utf-8")

    dependency_lines = [
        "finding_id\tkind\tprimary_class\trequired_classes\trequired_evidence\trequired_approval_scope\tvalidation_owner_roles\tstatus\texternal_evidence_present"
    ]
    for item in report.get("external_dependencies", []):
        dependency_lines.append(
            "\t".join(
                [
                    _tsv_escape(item.get("finding_id")),
                    _tsv_escape(item.get("kind")),
                    _tsv_escape(item.get("primary_class")),
                    _tsv_escape(item.get("required_classes")),
                    _tsv_escape(item.get("required_evidence")),
                    _tsv_escape(item.get("required_approval_scope")),
                    _tsv_escape(item.get("validation_owner_roles")),
                    _tsv_escape(item.get("status", "OPEN")),
                    _tsv_escape(item.get("required_external_evidence_present")),
                ]
            )
        )
    (target / "external-dependencies.tsv").write_text("\n".join(dependency_lines) + "\n", encoding="utf-8")

    transition_lines = ["from_state\tto_state\trequired_evidence"]
    for transition in report.get("transitions", []):
        transition_lines.append(
            "\t".join(
                [
                    _tsv_escape(transition.get("from")),
                    _tsv_escape(transition.get("to")),
                    _tsv_escape(transition.get("required_evidence")),
                ]
            )
        )
    (target / "transition-matrix.tsv").write_text("\n".join(transition_lines) + "\n", encoding="utf-8")

    _write_json(
        target / "generator-status.json",
        {
            "schema": SCHEMA,
            "current_state": report.get("current_state"),
            "request_package_exists": report.get("request_package_exists"),
            "request_generator": report.get("request_generator"),
            "approval_phase": {
                key: value for key, value in report.get("approval_phase", {}).items() if key != "conditions"
            },
            "gates": report.get("gates"),
            "no_execution_statement": report.get("no_execution_statement"),
        },
    )
    (target / "no-execution-statement.md").write_text(
        "# Wave 19 SF-1C Request Lifecycle — No Execution Statement\n\n"
        "This evidence records a static lifecycle assessment. It does not approve or authorize execution, "
        "consume a stored molecule artifact, call a scorer or worker, run docking, or perform a native/molecular calculation.\n\n"
        "A generated request is only `READY_FOR_APPROVAL`; explicit user approval and single-use execution "
        "binding remain separate and are not evaluated here.\n",
        encoding="utf-8",
    )

    files = sorted(path for path in target.rglob("*") if path.is_file() and path.name != "FILE-SHA.tsv")
    manifest_lines = ["sha256\tbytes\tpath"]
    for file_path in files:
        manifest_lines.append(
            f"{_sha256_file(file_path)}\t{file_path.stat().st_size}\t{_rel(root, file_path)}"
        )
    manifest_path = target / "FILE-SHA.tsv"
    manifest_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    entries = _read_manifest(manifest_path, "wave19 lifecycle manifest")
    _verify_manifest_entries(root, entries, "wave19 lifecycle manifest")
    return {
        "ok": True,
        "manifest_sha256": _sha256_file(manifest_path),
        "manifest_entry_count": len(entries),
        "lifecycle_report_sha256": _sha256_file(target / "lifecycle-report.json"),
        "out_dir": _rel(root, target),
    }


def _summary(report: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schema": report["schema"],
        "current_state": report["current_state"],
        "all_generation_conditions_met": report["all_generation_conditions_met"],
        "unmet_generation_condition_ids": report["unmet_generation_condition_ids"],
        "request_package_exists": report["request_package_exists"],
        "request_generator_status": report["request_generator"]["status"],
        "request_generator_implemented": report["request_generator"]["implemented"],
        "approval_evaluated": report["approval_phase"]["evaluated"],
        "approval_issued": report["approval_phase"]["approval_issued"],
        "execution_authorized": report["approval_phase"]["execution_authorized"],
        "open_findings": report["data_contract"]["open_finding_count"],
        "external_evidence_status": report["external_evidence_manifest"]["status"],
        "sf1c_real_scoring": report["gates"]["sf1c_real_scoring"],
        "production": report["gates"]["production"],
        "cumulative_evaluator_calls": report["gates"]["cumulative_evaluator_calls"],
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", action="store_true", help="print a compact JSON summary")
    parser.add_argument("--write-evidence", action="store_true", help="write lifecycle evidence into the default directory")
    parser.add_argument("--generate-request", action="store_true", help="attempt real request generation (expected blocked)")
    args = parser.parse_args(argv)
    try:
        if args.generate_request:
            result = generate_request_package(evidence_root=ROOT)
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
            return 0
        report = build_lifecycle_report(evidence_root=ROOT)
        if args.write_evidence:
            written = write_evidence(report)
            print(json.dumps({"summary": _summary(report), "written": written}, ensure_ascii=False, indent=2, sort_keys=True))
        elif args.summary:
            print(json.dumps(_summary(report), ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except (LifecycleInputError, RequestGenerationBlocked) as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
