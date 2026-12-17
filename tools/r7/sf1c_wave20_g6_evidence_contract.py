#!/usr/bin/env python3
"""Wave 20 G6 external-evidence schema and finding-specific verifier.

This module is read-only with respect to the repository's frozen evidence and
source artifacts. It validates externally collected pre-approval evidence for
the nine open Wave 18/19 SF1B/SF1C data-contract findings.

It does not execute native, scorer, worker, docking, molecular, or evaluator
code. It never creates, modifies, or deletes the real external evidence path:
``r7-evidence/r7-sf1c-wave20-external-evidence/manifest.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import tempfile
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

# ---------------------------------------------------------------------------
# Stable public contract constants (MAIN imports these)
# ---------------------------------------------------------------------------

MANIFEST_SCHEMA = "r7-sf1c-wave20-external-evidence/1.0.0"
RECORD_SCHEMA = "r7-sf1c-wave20-external-evidence-record/1.0.0"
RECORD_CONTRACT = "r7-sf1c-wave20-external-evidence-verification/1.0.0"
CONTRACT_VERSION = "1.0.0"
REAL_EVIDENCE_SCOPE = "REAL_EXTERNAL_EVIDENCE_ONLY"
SYNTHETIC_EVIDENCE_SCOPE = "SYNTHETIC_TEST_FIXTURE"
REQUIRED_PHASE = "PRE_APPROVAL"

VALID_EVIDENCE_SCOPES = (REAL_EVIDENCE_SCOPE, SYNTHETIC_EVIDENCE_SCOPE)
EVIDENCE_CLASSES = (
    "RUNTIME_REQUIRED",
    "AUTHORITY_REQUIRED",
    "SCIENTIFIC_REQUIRED",
)
VALID_EVIDENCE_CLASSES = frozenset(EVIDENCE_CLASSES)
EVIDENCE_ORIGIN_BY_SCOPE = {
    REAL_EVIDENCE_SCOPE: "REAL_EXTERNAL",
    SYNTHETIC_EVIDENCE_SCOPE: "SYNTHETIC_TEST_FIXTURE",
}
VALID_EVIDENCE_ORIGINS = frozenset(EVIDENCE_ORIGIN_BY_SCOPE.values())
VALID_APPROVAL_STATUSES = (
    "APPROVED",
    "NOT_APPROVED",
    "REVOKED",
    "EXPIRED",
    "UNVERIFIED",
)
VALID_VERIFICATION_RESULTS = ("PASS", "FAIL", "UNVERIFIED")
VALID_VERIFICATION_PHASES = ("PRE_APPROVAL", "POST_EXECUTION")

REQUIRED_MANIFEST_KEYS = (
    "schema",
    "schema_version",
    "evidence_scope",
    "generated_by",
    "items",
)
REQUIRED_ITEM_KEYS = ("finding_id", "approval_scopes", "evidence")
REQUIRED_EVIDENCE_KEYS = ("evidence_class", "path", "sha256")
REQUIRED_RECORD_KEYS = (
    "schema",
    "schema_version",
    "contract",
    "finding_id",
    "evidence_class",
    "evidence_scope",
    "verification_phase",
    "approval_status",
    "approval_id",
    "approval_scopes",
    "issued_at",
    "target_binding",
    "verification_result",
    "verification_method",
    "evidence_origin",
    "validity",
)
REQUIRED_VALIDITY_KEYS = ("not_before", "expires_at", "revoked")
REQUIRED_BINDING_KEYS = ("target_id", "candidate_ids", "input_identity")

CHECK_NAMES = (
    "contract_inputs",
    "expected_scope",
    "expected_binding",
    "now_utc",
    "manifest_readable",
    "manifest_json",
    "manifest_mapping",
    "manifest_schema",
    "manifest_schema_version",
    "manifest_scope",
    "manifest_generated_by",
    "manifest_items",
    "finding_set_exact",
    "finding_unique",
    "approval_scopes_format",
    "approval_scopes_match",
    "evidence_list",
    "evidence_entry_fields",
    "evidence_class_valid",
    "evidence_class_exact",
    "evidence_path_safe",
    "evidence_path_unique",
    "evidence_sha256_format",
    "evidence_sha256_match",
    "record_json",
    "record_required_fields",
    "record_schema",
    "record_schema_version",
    "record_contract",
    "record_finding_id",
    "record_evidence_class",
    "record_evidence_scope",
    "record_verification_phase",
    "record_approval_status",
    "record_approval_id",
    "record_approval_scopes",
    "record_issued_at",
    "record_target_binding",
    "record_verification_result",
    "record_verification_method",
    "record_evidence_origin",
    "record_validity_fields",
    "record_validity_times",
    "record_validity_window",
    "record_revoked",
    "coverage_manifest",
    "coverage_records",
    "all_open_findings_covered",
)

# ---------------------------------------------------------------------------
# Repository paths used only by the validation-report builder and tests
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = REPO_ROOT / "r7-evidence/r7-wave20-agent-a-evidence-contract"
REAL_MANIFEST_PATH = (
    REPO_ROOT / "r7-evidence/r7-sf1c-wave20-external-evidence/manifest.json"
)
WAVE18_REPORT_PATH = (
    REPO_ROOT / "r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json"
)
WAVE19_CLOSURE_CRITERIA_PATH = (
    REPO_ROOT
    / "r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json"
)
WAVE20_BASELINE_PATH = REPO_ROOT / "r7-evidence/r7-wave20-baseline/FILE-SHA.tsv"
WAVE20_BASELINE_SHA256 = (
    "14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd"
)
WAVE20_BASELINE_ENTRY_COUNT = 511

# A deliberately synthetic binding for the self-contained validation report.
# It must never be used as a product identity or approval.
SYNTHETIC_TEST_EXPECTED_BINDING = {
    "target_id": "SYNTHETIC_W20_TARGET_ONLY",
    "candidate_ids": [
        "SYNTHETIC_W20_CANDIDATE_1",
        "SYNTHETIC_W20_CANDIDATE_2",
        "SYNTHETIC_W20_CANDIDATE_3",
        "SYNTHETIC_W20_CANDIDATE_4",
    ],
    "input_identity": {
        "synthetic_fixture_only": True,
        "wave": 20,
        "note": "not a real product input identity or approval",
    },
}

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str | None:
    try:
        return _sha256_bytes(path.read_bytes())
    except OSError:
        return None


def _json_load_text(text: str) -> Any:
    return json.loads(text)


def _safe_jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("non-string mapping key")
            out[key] = _safe_jsonable(item)
        return out
    if isinstance(value, (list, tuple)):
        return [_safe_jsonable(item) for item in value]
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite float")
        return value
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def _canonical_json(value: Any) -> str | None:
    try:
        return json.dumps(
            _safe_jsonable(value),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError):
        return None


def _canonical_equal(left: Any, right: Any) -> bool:
    left_text = _canonical_json(left)
    right_text = _canonical_json(right)
    return left_text is not None and right_text is not None and left_text == right_text


def _parse_aware_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _is_string_list(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, str) and bool(item) for item in value
    )


def _is_duplicate_free_list(value: Any) -> bool:
    return isinstance(value, list) and len(value) == len(set(map(repr, value)))


def _safe_evidence_path(root: Path, raw_path: Any) -> tuple[Path | None, str | None]:
    """Resolve a safe relative evidence path beneath *root*.

    Returns ``(resolved_path, None)`` or ``(None, error_code)``.
    """
    if not isinstance(raw_path, str) or not raw_path:
        return None, "evidence_path_not_nonempty_string"
    if "\x00" in raw_path or "\\" in raw_path:
        return None, "evidence_path_unsafe_character"
    if raw_path.startswith("/"):
        return None, "evidence_path_absolute"
    parts = raw_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None, "evidence_path_not_safe_relative"
    try:
        root_resolved = root.resolve()
        candidate = (root / raw_path).resolve()
    except (OSError, RuntimeError):
        return None, "evidence_path_unresolvable"
    try:
        if not candidate.is_relative_to(root_resolved):
            return None, "evidence_path_escapes_root"
    except AttributeError:  # pragma: no cover - Python >= 3.9 in this repo
        if root_resolved not in candidate.parents:
            return None, "evidence_path_escapes_root"
    if candidate == root_resolved:
        return None, "evidence_path_is_root"
    return candidate, None


# ---------------------------------------------------------------------------
# Input-contract extraction
# ---------------------------------------------------------------------------


def _extract_open_specs(
    data_contract: Mapping[str, Any] | Any,
    closure_criteria: Mapping[str, Any] | Any,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], list[str]]:
    """Extract open finding specifications from Wave 18/19 shapes.

    Supports the raw Wave 18 audit report shape and the normalized Wave 19
    ``open_items``/closure-criteria shapes. It never invents a required class or
    approval scope.
    """
    errors: list[str] = []
    data = data_contract if isinstance(data_contract, Mapping) else {}
    criteria = closure_criteria if isinstance(closure_criteria, Mapping) else {}
    if not isinstance(data_contract, Mapping):
        errors.append("data_contract_not_mapping")
    if not isinstance(closure_criteria, Mapping):
        errors.append("closure_criteria_not_mapping")

    closure_by_id: dict[str, Mapping[str, Any]] = {}
    raw_closure_items = criteria.get("items")
    if isinstance(raw_closure_items, list):
        for index, item in enumerate(raw_closure_items):
            if not isinstance(item, Mapping):
                errors.append(f"closure_item_not_mapping:{index}")
                continue
            finding_id = item.get("finding_id")
            if not isinstance(finding_id, str) or not finding_id:
                errors.append(f"closure_item_missing_finding_id:{index}")
                continue
            if finding_id in closure_by_id:
                errors.append(f"closure_item_duplicate:{finding_id}")
                continue
            closure_by_id[finding_id] = item
    else:
        errors.append("closure_items_not_list")

    findings_raw = data.get("findings")
    findings: dict[str, Mapping[str, Any]] = {}
    if isinstance(findings_raw, Mapping):
        for key, value in findings_raw.items():
            if isinstance(key, str) and isinstance(value, Mapping):
                findings[key] = value
    elif findings_raw is not None:
        errors.append("data_contract_findings_not_mapping")

    open_items_raw = data.get("open_items")
    open_items_by_id: dict[str, Mapping[str, Any]] = {}
    open_items_order: list[str] = []
    if isinstance(open_items_raw, list):
        for index, item in enumerate(open_items_raw):
            if not isinstance(item, Mapping):
                errors.append(f"open_item_not_mapping:{index}")
                continue
            finding_id = item.get("finding_id")
            if not isinstance(finding_id, str) or not finding_id:
                errors.append(f"open_item_missing_finding_id:{index}")
                continue
            if finding_id in open_items_by_id:
                errors.append(f"open_item_duplicate:{finding_id}")
                continue
            open_items_by_id[finding_id] = item
            open_items_order.append(finding_id)
    elif open_items_raw is not None:
        errors.append("data_contract_open_items_not_list")

    classification = data.get("classification")
    declared_open_ids: list[str] | None = None
    if isinstance(classification, Mapping):
        raw_open_ids = classification.get("open_finding_ids")
        if raw_open_ids is not None:
            if not _is_string_list(raw_open_ids):
                errors.append("classification_open_finding_ids_invalid")
            else:
                declared_open_ids = list(raw_open_ids)
                if len(declared_open_ids) != len(set(declared_open_ids)):
                    errors.append("classification_open_finding_ids_duplicate")
                    declared_open_ids = list(dict.fromkeys(declared_open_ids))

    derived_open_ids: list[str] | None = None
    if findings:
        has_flag = any("wave18_closed" in finding for finding in findings.values())
        if has_flag:
            derived_open_ids = [
                key
                for key, finding in findings.items()
                if finding.get("wave18_closed") is False
            ]

    if declared_open_ids is not None:
        open_ids = declared_open_ids
    elif open_items_order:
        open_ids = open_items_order
    elif derived_open_ids is not None:
        open_ids = derived_open_ids
    else:
        open_ids = []
        errors.append("open_finding_ids_missing")

    if declared_open_ids is not None:
        if open_items_by_id and set(open_ids) != set(open_items_by_id):
            errors.append("open_finding_ids_inconsistent_with_open_items")
        if derived_open_ids is not None and set(open_ids) != set(derived_open_ids):
            errors.append("open_finding_ids_inconsistent_with_findings")

    specs: list[dict[str, Any]] = []
    spec_by_id: dict[str, dict[str, Any]] = {}
    seen_specs: set[str] = set()
    for finding_id in open_ids:
        if finding_id in seen_specs:
            errors.append(f"open_finding_duplicate_spec:{finding_id}")
            continue
        seen_specs.add(finding_id)
        closure = closure_by_id.get(finding_id)
        open_item = open_items_by_id.get(finding_id)
        finding = findings.get(finding_id)
        if closure is None:
            errors.append(f"closure_item_missing:{finding_id}")
        if findings_raw is not None and isinstance(findings_raw, Mapping) and finding is None:
            errors.append(f"data_contract_open_finding_missing:{finding_id}")
        if open_items_raw is not None and isinstance(open_items_raw, list) and open_item is None:
            errors.append(f"data_contract_open_item_missing:{finding_id}")

        kind = None
        primary_class = None
        required_classes: list[str] | None = None
        required_scope: Any = None

        if closure is not None:
            kind = closure.get("kind")
            primary_class = closure.get("primary_class")
            if "required_classes" in closure:
                candidate_classes = closure.get("required_classes")
                if _is_string_list(candidate_classes):
                    required_classes = list(candidate_classes)
                else:
                    errors.append(f"closure_required_classes_invalid:{finding_id}")
            else:
                errors.append(f"closure_required_classes_missing:{finding_id}")
            required_scope = closure.get("required_approval_scope")

        data_item = open_item if open_item is not None else finding
        if data_item is not None:
            if not isinstance(kind, str) or not kind:
                kind = data_item.get("kind") or data_item.get("severity")
            if not isinstance(primary_class, str) or not primary_class:
                primary_class = data_item.get("primary_class") or data_item.get(
                    "wave18_primary_class"
                )
            if required_classes is None:
                candidate_classes = data_item.get(
                    "required_classes", data_item.get("wave18_required_classes")
                )
                if _is_string_list(candidate_classes):
                    required_classes = list(candidate_classes)
                elif candidate_classes is not None:
                    errors.append(f"data_contract_required_classes_invalid:{finding_id}")
            else:
                other = data_item.get(
                    "required_classes", data_item.get("wave18_required_classes")
                )
                if _is_string_list(other) and set(other) != set(required_classes):
                    errors.append(f"required_classes_mismatch:{finding_id}")
                elif other is not None and not _is_string_list(other):
                    errors.append(f"data_contract_required_classes_invalid:{finding_id}")

        if required_classes is None:
            required_classes = []
            errors.append(f"required_classes_missing:{finding_id}")
        else:
            for cls in required_classes:
                if cls not in VALID_EVIDENCE_CLASSES:
                    errors.append(f"required_classes_unsupported:{finding_id}:{cls}")

        if not _is_string_list(required_scope):
            errors.append(f"closure_required_approval_scope_missing_or_invalid:{finding_id}")
            scope_list: list[str] = []
            scope_set: frozenset[str] = frozenset()
        else:
            scope_list = list(required_scope)
            if len(scope_list) != len(set(scope_list)):
                errors.append(f"closure_required_approval_scope_duplicate:{finding_id}")
            scope_set = frozenset(scope_list)

        spec = {
            "finding_id": finding_id,
            "kind": kind if isinstance(kind, str) and kind else None,
            "primary_class": (
                primary_class
                if isinstance(primary_class, str) and primary_class
                else None
            ),
            "required_classes": list(required_classes),
            "required_class_set": frozenset(required_classes),
            "required_approval_scope": scope_list,
            "required_approval_scope_set": scope_set,
        }
        specs.append(spec)
        spec_by_id[finding_id] = spec

    return specs, spec_by_id, errors


def _missing_summary(spec: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "finding_id": spec["finding_id"],
        "kind": spec.get("kind"),
        "primary_class": spec.get("primary_class"),
        "required_classes": list(spec.get("required_classes", [])),
    }


def _normalize_deferred_finding_ids(raw_deferred: Any) -> tuple[list[str], list[str]]:
    """Return (unique string IDs in caller order, validation errors).

    A bare string is not accepted as a sequence of IDs; unknown/duplicate or
    non-string entries are collected as errors so the caller can fail closed.
    """
    if isinstance(raw_deferred, (str, bytes)) or not isinstance(raw_deferred, Sequence):
        return [], ["deferred_finding_ids_not_sequence"]
    normalized: list[str] = []
    seen: set[str] = set()
    errors: list[str] = []
    for index, item in enumerate(raw_deferred):
        if not isinstance(item, str) or not item:
            errors.append(f"deferred_finding_id_not_string:{index}")
            continue
        if item in seen:
            errors.append(f"deferred_finding_id_duplicate:{item}")
            continue
        seen.add(item)
        normalized.append(item)
    return normalized, errors


def _closure_items_by_id(closure_criteria: Mapping[str, Any] | Any) -> dict[str, Mapping[str, Any]]:
    result: dict[str, Mapping[str, Any]] = {}
    if not isinstance(closure_criteria, Mapping):
        return result
    items = closure_criteria.get("items")
    if not isinstance(items, list):
        return result
    for item in items:
        if not isinstance(item, Mapping):
            continue
        finding_id = item.get("finding_id")
        if isinstance(finding_id, str) and finding_id and finding_id not in result:
            result[finding_id] = item
    return result


def _deferred_item(
    spec: Mapping[str, Any], closure_item: Mapping[str, Any] | None
) -> dict[str, Any]:
    closure = closure_item if isinstance(closure_item, Mapping) else {}
    reason = closure.get("reason")
    if not (isinstance(reason, str) and reason):
        remaining_gap = closure.get("remaining_gap")
        reason = remaining_gap if isinstance(remaining_gap, str) and remaining_gap else None
    basis: Any = closure.get("basis")
    if isinstance(basis, list):
        basis = list(basis)
    elif not (isinstance(basis, str) and basis):
        criteria = closure.get("closure_criteria")
        if isinstance(criteria, list):
            basis = list(criteria)
        elif isinstance(criteria, str) and criteria:
            basis = criteria
        else:
            required = closure.get("required_evidence")
            if isinstance(required, list):
                basis = list(required)
            elif isinstance(required, str) and required:
                basis = required
            else:
                basis = None
    return {
        "finding_id": spec["finding_id"],
        "kind": spec.get("kind"),
        "primary_class": spec.get("primary_class"),
        "required_classes": list(spec.get("required_classes", [])),
        "required_approval_scope": list(spec.get("required_approval_scope", [])),
        "reason": reason,
        "basis": basis,
    }


def _select_required_specs(
    specs: list[dict[str, Any]],
    spec_by_id: Mapping[str, Mapping[str, Any]],
    closure_criteria: Mapping[str, Any] | Any,
    raw_deferred: Any,
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]], list[str]]:
    """Apply optional pre/post-approval separation.

    Only known open finding IDs can be deferred. Any malformed, duplicate, or
    unknown deferred ID fails closed by leaving all open findings required and
    returning errors; it never silently accepts a partial filter.
    """
    deferred_ids, errors = _normalize_deferred_finding_ids(raw_deferred)
    unknown = [fid for fid in deferred_ids if fid not in spec_by_id]
    for fid in unknown:
        errors.append(f"deferred_finding_id_unknown:{fid}")
    if errors:
        return list(specs), deferred_ids, [], errors
    deferred_set = set(deferred_ids)
    required_specs = [spec for spec in specs if spec["finding_id"] not in deferred_set]
    closure_by_id = _closure_items_by_id(closure_criteria)
    deferred_items = [
        _deferred_item(spec_by_id[fid], closure_by_id.get(fid)) for fid in deferred_ids
    ]
    return required_specs, deferred_ids, deferred_items, []


def _missing_result(
    specs: list[dict[str, Any]],
    *,
    deferred_finding_ids: Sequence[str] = (),
    deferred_items: Sequence[Mapping[str, Any]] = (),
    errors: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "met": False,
        "status": "MISSING_REAL_EXTERNAL_EVIDENCE",
        "hash_verified": False,
        "semantic_verified": False,
        "sha256": None,
        "evidence_scope": None,
        "items": [],
        "missing_items": [_missing_summary(spec) for spec in specs],
        "errors": list(errors),
        "checks": [],
        "required_finding_ids": [spec["finding_id"] for spec in specs],
        "deferred_finding_ids": list(deferred_finding_ids),
        "deferred_items": [dict(item) for item in deferred_items],
    }


# ---------------------------------------------------------------------------
# Main verifier
# ---------------------------------------------------------------------------


def verify_external_evidence(
    evidence_root: Path,
    manifest_path: Path,
    *,
    data_contract: Mapping[str, Any],
    closure_criteria: Mapping[str, Any],
    expected_scope: str,
    expected_binding: Mapping[str, Any],
    now_utc: datetime | None = None,
    deferred_finding_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Validate external evidence for the open data-contract findings.

    With the default ``deferred_finding_ids=()`` all nine open findings are
    required. Callers may defer named open findings from PRE_APPROVAL G6
    evidence (for example PRODUCT-INTEGRATION-001, whose closure criteria
    require an authorized execution run and ProductBridgeResult); deferred
    findings are excluded from required pre-approval manifest evidence and are
    returned as structured ``deferred_items``. Unknown, duplicate, non-string,
    or non-sequence deferred IDs fail closed.

    Missing manifest returns a structured missing result and never raises.
    For a present manifest, validation errors are returned in the result; they
    are never raised. Hash verification and semantic verification are evaluated
    independently, so a hash mismatch never short-circuits record validation.
    """
    try:
        return _verify_external_evidence_impl(
            evidence_root,
            manifest_path,
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_scope=expected_scope,
            expected_binding=expected_binding,
            now_utc=now_utc,
            deferred_finding_ids=deferred_finding_ids,
        )
    except Exception as exc:  # final safety net; validation failures must not escape
        specs: list[dict[str, Any]] = []
        safe_deferred: list[str] = []
        deferred_items: list[dict[str, Any]] = []
        try:
            raw_specs, raw_spec_by_id, _ = _extract_open_specs(
                data_contract, closure_criteria
            )
            specs, safe_deferred, deferred_items, _ = _select_required_specs(
                raw_specs,
                raw_spec_by_id,
                closure_criteria,
                deferred_finding_ids,
            )
        except Exception:
            specs = []
            safe_deferred = []
            deferred_items = []
        return {
            "met": False,
            "status": "EXTERNAL_EVIDENCE_INVALID",
            "hash_verified": False,
            "semantic_verified": False,
            "sha256": None,
            "evidence_scope": None,
            "items": [],
            "missing_items": [_missing_summary(spec) for spec in specs],
            "errors": [f"unexpected_verifier_error:{type(exc).__name__}:{exc}"],
            "checks": [],
            "required_finding_ids": [spec["finding_id"] for spec in specs],
            "deferred_finding_ids": list(safe_deferred),
            "deferred_items": deferred_items,
        }


def _verify_external_evidence_impl(
    evidence_root: Path,
    manifest_path: Path,
    *,
    data_contract: Mapping[str, Any],
    closure_criteria: Mapping[str, Any],
    expected_scope: str,
    expected_binding: Mapping[str, Any],
    now_utc: datetime | None,
    deferred_finding_ids: Sequence[str] = (),
) -> dict[str, Any]:
    root = Path(evidence_root)
    manifest_file = Path(manifest_path)

    try:
        raw_specs, raw_spec_by_id, extraction_errors = _extract_open_specs(
            data_contract, closure_criteria
        )
    except Exception:
        raw_specs, raw_spec_by_id, extraction_errors = (
            [],
            {},
            ["contract_inputs_extraction_failed"],
        )
    specs, deferred_ids, deferred_items, deferred_errors = _select_required_specs(
        raw_specs, raw_spec_by_id, closure_criteria, deferred_finding_ids
    )
    spec_by_id = {spec["finding_id"]: spec for spec in specs}
    spec_ids = set(spec_by_id)
    deferred_id_set = set(deferred_ids)

    # Missing manifest is a defined result, not an exception.
    try:
        manifest_exists = manifest_file.is_file()
    except (OSError, TypeError):
        manifest_exists = False
    if not manifest_exists:
        return _missing_result(
            specs,
            deferred_finding_ids=deferred_ids,
            deferred_items=deferred_items,
            errors=deferred_errors,
        )

    check_state: dict[str, dict[str, Any]] = {
        name: {"name": name, "passed": True, "errors": []} for name in CHECK_NAMES
    }
    semantic_errors: list[str] = []
    hash_errors: list[str] = []

    def sem_fail(check_name: str, code: str) -> None:
        check_state[check_name]["passed"] = False
        check_state[check_name]["errors"].append(code)
        semantic_errors.append(code)

    def hash_fail(check_name: str, code: str) -> None:
        check_state[check_name]["passed"] = False
        check_state[check_name]["errors"].append(code)
        hash_errors.append(code)

    for error in extraction_errors:
        sem_fail("contract_inputs", error)
    for error in deferred_errors:
        sem_fail("contract_inputs", error)

    if expected_scope not in VALID_EVIDENCE_SCOPES:
        sem_fail("expected_scope", f"expected_scope_unsupported:{expected_scope!r}")

    if not isinstance(expected_binding, Mapping) or any(
        key not in expected_binding for key in REQUIRED_BINDING_KEYS
    ):
        sem_fail("expected_binding", "expected_binding_malformed")
    else:
        if not isinstance(expected_binding.get("target_id"), str):
            sem_fail("expected_binding", "expected_binding_target_id_not_string")
        if not isinstance(expected_binding.get("candidate_ids"), (list, tuple)):
            sem_fail("expected_binding", "expected_binding_candidate_ids_not_list")
        if not isinstance(expected_binding.get("input_identity"), Mapping):
            sem_fail("expected_binding", "expected_binding_input_identity_not_mapping")

    if now_utc is None:
        now = datetime.now(timezone.utc)
    elif not isinstance(now_utc, datetime):
        sem_fail("now_utc", "now_utc_not_datetime")
        now = datetime.now(timezone.utc)
    elif now_utc.tzinfo is None or now_utc.utcoffset() is None:
        sem_fail("now_utc", "now_utc_not_timezone_aware")
        now = now_utc.replace(tzinfo=timezone.utc)
    else:
        now = now_utc

    manifest_bytes: bytes | None = None
    manifest_sha: str | None = None
    manifest: Any = None
    manifest_parsed = False
    manifest_is_mapping = False
    try:
        manifest_bytes = manifest_file.read_bytes()
        manifest_sha = _sha256_bytes(manifest_bytes)
    except OSError as exc:
        sem_fail("manifest_readable", f"manifest_unreadable:{type(exc).__name__}")
    if manifest_bytes is not None:
        try:
            manifest = _json_load_text(manifest_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            sem_fail("manifest_json", f"manifest_json_invalid:{type(exc).__name__}")
        else:
            manifest_parsed = True
            if isinstance(manifest, Mapping):
                manifest_is_mapping = True
            else:
                sem_fail("manifest_mapping", "manifest_not_mapping")

    manifest_scope: str | None = None
    manifest_items: list[Any] = []
    if manifest_is_mapping:
        if manifest.get("schema") != MANIFEST_SCHEMA:
            sem_fail("manifest_schema", "manifest_schema_mismatch")
        if manifest.get("schema_version") != CONTRACT_VERSION:
            sem_fail("manifest_schema_version", "manifest_schema_version_mismatch")
        scope_value = manifest.get("evidence_scope")
        if isinstance(scope_value, str):
            manifest_scope = scope_value
        if scope_value != expected_scope:
            sem_fail("manifest_scope", "manifest_evidence_scope_mismatch")
        generated_by = manifest.get("generated_by")
        if not isinstance(generated_by, str) or not generated_by:
            sem_fail("manifest_generated_by", "manifest_generated_by_invalid")
        items_value = manifest.get("items")
        if isinstance(items_value, list):
            manifest_items = items_value
        else:
            sem_fail("manifest_items", "manifest_items_not_list")
        for key in REQUIRED_MANIFEST_KEYS:
            if key not in manifest:
                sem_fail("manifest_items", f"manifest_missing_field:{key}")

    # Hash verification is independent from all semantic checks below.
    hash_ok = True
    hash_structure_complete = manifest_is_mapping and isinstance(
        manifest.get("items") if manifest_is_mapping else None, list
    )
    hash_entry_count = 0
    if not manifest_is_mapping:
        hash_ok = False
    if manifest_is_mapping and not isinstance(manifest.get("items"), list):
        hash_ok = False

    items_out: list[dict[str, Any]] = []
    seen_item_ids: set[str] = set()
    seen_paths_global: set[str] = set()
    item_valid_by_spec: dict[str, list[bool]] = {spec_id: [] for spec_id in spec_ids}
    seen_ids_for_manifest: list[str] = []

    def validate_scope_list(
        value: Any,
        expected_scope_set: frozenset[str] | None,
        context: str,
    ) -> bool:
        if not isinstance(value, list):
            sem_fail("approval_scopes_format", f"{context}:scopes_not_list")
            return False
        if any(not isinstance(item, str) or not item for item in value):
            sem_fail("approval_scopes_format", f"{context}:scope_not_nonempty_string")
            return False
        if len(value) != len(set(value)):
            sem_fail("approval_scopes_format", f"{context}:duplicate_scope")
            return False
        if expected_scope_set is not None and set(value) != set(expected_scope_set):
            sem_fail("approval_scopes_match", f"{context}:scope_set_mismatch")
            return False
        if expected_scope_set is None:
            sem_fail("approval_scopes_match", f"{context}:required_scope_unavailable")
            return False
        return True

    def validate_record(
        record: Any,
        *,
        item_finding_id: str,
        item_class: Any,
        evidence_index: int,
        spec: Mapping[str, Any] | None,
    ) -> bool:
        record_valid = True
        prefix = f"{item_finding_id}:{item_class}:{evidence_index}"

        if not isinstance(record, Mapping):
            sem_fail("record_json", f"{prefix}:record_not_mapping")
            return False

        for key in REQUIRED_RECORD_KEYS:
            if key not in record:
                sem_fail("record_required_fields", f"{prefix}:missing_{key}")
                record_valid = False

        if record.get("schema") != RECORD_SCHEMA:
            sem_fail("record_schema", f"{prefix}:schema_mismatch")
            record_valid = False
        if record.get("schema_version") != CONTRACT_VERSION:
            sem_fail("record_schema_version", f"{prefix}:schema_version_mismatch")
            record_valid = False
        if record.get("contract") != RECORD_CONTRACT:
            sem_fail("record_contract", f"{prefix}:contract_mismatch")
            record_valid = False
        if record.get("finding_id") != item_finding_id:
            sem_fail("record_finding_id", f"{prefix}:finding_id_mismatch")
            record_valid = False
        if record.get("evidence_class") != item_class:
            sem_fail("record_evidence_class", f"{prefix}:evidence_class_mismatch")
            record_valid = False
        if record.get("evidence_scope") != expected_scope:
            sem_fail("record_evidence_scope", f"{prefix}:evidence_scope_mismatch")
            record_valid = False

        phase = record.get("verification_phase")
        if phase not in VALID_VERIFICATION_PHASES:
            sem_fail(
                "record_verification_phase",
                f"{prefix}:verification_phase_unsupported:{phase!r}",
            )
            record_valid = False
        elif phase != REQUIRED_PHASE:
            sem_fail("record_verification_phase", f"{prefix}:post_execution_rejected")
            record_valid = False

        approval_status = record.get("approval_status")
        if approval_status not in VALID_APPROVAL_STATUSES:
            sem_fail(
                "record_approval_status",
                f"{prefix}:approval_status_unsupported:{approval_status!r}",
            )
            record_valid = False
        elif approval_status != "APPROVED":
            sem_fail(
                "record_approval_status",
                f"{prefix}:not_approved:{approval_status}",
            )
            record_valid = False

        approval_id = record.get("approval_id")
        if not isinstance(approval_id, str) or not approval_id:
            sem_fail("record_approval_id", f"{prefix}:approval_id_invalid")
            record_valid = False

        required_scope_set = (
            spec.get("required_approval_scope_set") if spec is not None else None
        )
        if not validate_scope_list(
            record.get("approval_scopes"), required_scope_set, f"{prefix}:record"
        ):
            record_valid = False

        if _parse_aware_iso(record.get("issued_at")) is None:
            sem_fail("record_issued_at", f"{prefix}:issued_at_not_timezone_aware_iso8601")
            record_valid = False

        target_binding = record.get("target_binding")
        if not isinstance(target_binding, Mapping):
            sem_fail("record_target_binding", f"{prefix}:target_binding_not_mapping")
            record_valid = False
        elif not _canonical_equal(target_binding, expected_binding):
            sem_fail("record_target_binding", f"{prefix}:target_binding_mismatch")
            record_valid = False

        verification_result = record.get("verification_result")
        if verification_result not in VALID_VERIFICATION_RESULTS:
            sem_fail(
                "record_verification_result",
                f"{prefix}:verification_result_unsupported:{verification_result!r}",
            )
            record_valid = False
        elif verification_result != "PASS":
            sem_fail(
                "record_verification_result",
                f"{prefix}:verification_not_pass:{verification_result}",
            )
            record_valid = False

        method = record.get("verification_method")
        if not isinstance(method, str) or not method:
            sem_fail("record_verification_method", f"{prefix}:verification_method_invalid")
            record_valid = False

        origin = record.get("evidence_origin")
        expected_origin = EVIDENCE_ORIGIN_BY_SCOPE.get(expected_scope)
        if origin not in VALID_EVIDENCE_ORIGINS:
            sem_fail(
                "record_evidence_origin",
                f"{prefix}:evidence_origin_unsupported:{origin!r}",
            )
            record_valid = False
        elif origin != expected_origin:
            sem_fail("record_evidence_origin", f"{prefix}:evidence_origin_scope_mismatch")
            record_valid = False

        validity = record.get("validity")
        if not isinstance(validity, Mapping):
            sem_fail("record_validity_fields", f"{prefix}:validity_not_mapping")
            record_valid = False
        else:
            for key in REQUIRED_VALIDITY_KEYS:
                if key not in validity:
                    sem_fail(
                        "record_validity_fields",
                        f"{prefix}:validity_missing_{key}",
                    )
                    record_valid = False
            not_before = _parse_aware_iso(validity.get("not_before"))
            expires_at = _parse_aware_iso(validity.get("expires_at"))
            if not_before is None:
                sem_fail(
                    "record_validity_times",
                    f"{prefix}:not_before_not_timezone_aware_iso8601",
                )
                record_valid = False
            if expires_at is None:
                sem_fail(
                    "record_validity_times",
                    f"{prefix}:expires_at_not_timezone_aware_iso8601",
                )
                record_valid = False
            if not_before is not None and expires_at is not None:
                if not_before > expires_at:
                    sem_fail(
                        "record_validity_window",
                        f"{prefix}:validity_window_inverted",
                    )
                    record_valid = False
                elif now < not_before:
                    sem_fail("record_validity_window", f"{prefix}:not_yet_valid")
                    record_valid = False
                elif now > expires_at:
                    sem_fail("record_validity_window", f"{prefix}:expired")
                    record_valid = False
            revoked = validity.get("revoked")
            if type(revoked) is not bool:
                sem_fail("record_revoked", f"{prefix}:revoked_not_strict_bool")
                record_valid = False
            elif revoked is True:
                sem_fail("record_revoked", f"{prefix}:revoked")
                record_valid = False

        return record_valid

    # ------------------------------------------------------------------
    # Manifest item processing
    # ------------------------------------------------------------------
    if isinstance(manifest_items, list):
        for item_index, item in enumerate(manifest_items):
            if not isinstance(item, Mapping):
                sem_fail("manifest_items", f"manifest_item_not_mapping:{item_index}")
                hash_structure_complete = False
                hash_ok = False
                continue
            finding_id = item.get("finding_id")
            if not isinstance(finding_id, str) or not finding_id:
                sem_fail("finding_set_exact", f"item_missing_finding_id:{item_index}")
                finding_id_for_output = finding_id if isinstance(finding_id, str) else None
            else:
                finding_id_for_output = finding_id
                seen_ids_for_manifest.append(finding_id)
                if finding_id in seen_item_ids:
                    sem_fail("finding_unique", f"duplicate_finding_id:{finding_id}")
                seen_item_ids.add(finding_id)

            known_spec = spec_by_id.get(finding_id) if isinstance(finding_id, str) else None
            if isinstance(finding_id, str) and known_spec is None:
                sem_fail("finding_set_exact", f"unknown_finding_id:{finding_id}")
                if finding_id in deferred_id_set:
                    sem_fail(
                        "finding_set_exact",
                        f"deferred_finding_not_preapproval_evidence:{finding_id}",
                    )

            scopes_ok = False
            if "approval_scopes" in item:
                expected_scope_set = (
                    known_spec.get("required_approval_scope_set")
                    if known_spec is not None
                    else None
                )
                scopes_ok = validate_scope_list(
                    item.get("approval_scopes"),
                    expected_scope_set,
                    f"{finding_id_for_output}:manifest_item",
                )
            else:
                sem_fail(
                    "approval_scopes_format",
                    f"{finding_id_for_output}:manifest_item_missing_approval_scopes",
                )

            evidence_value = item.get("evidence")
            if not isinstance(evidence_value, list):
                sem_fail(
                    "evidence_list",
                    f"{finding_id_for_output}:evidence_not_list",
                )
                hash_structure_complete = False
                hash_ok = False
                evidence_entries: list[Any] = []
            else:
                evidence_entries = evidence_value
                if not evidence_entries:
                    sem_fail("evidence_list", f"{finding_id_for_output}:evidence_empty")

            seen_classes_this_item: set[str] = set()
            valid_classes_this_item: list[str] = []
            seen_paths_this_item: set[str] = set()
            all_records_valid = bool(evidence_entries)
            entry_outputs: list[dict[str, Any]] = []
            entries_structure_ok = bool(evidence_entries)

            for evidence_index, entry in enumerate(evidence_entries):
                if not isinstance(entry, Mapping):
                    sem_fail(
                        "evidence_entry_fields",
                        f"{finding_id_for_output}:{evidence_index}:evidence_entry_not_mapping",
                    )
                    hash_structure_complete = False
                    hash_ok = False
                    all_records_valid = False
                    entries_structure_ok = False
                    entry_outputs.append(
                        {
                            "evidence_class": None,
                            "path": None,
                            "sha256": None,
                            "hash_valid": False,
                            "record_valid": False,
                        }
                    )
                    continue

                missing_entry_keys = [
                    key for key in REQUIRED_EVIDENCE_KEYS if key not in entry
                ]
                if missing_entry_keys:
                    sem_fail(
                        "evidence_entry_fields",
                        f"{finding_id_for_output}:{evidence_index}:missing_{','.join(missing_entry_keys)}",
                    )
                    all_records_valid = False
                    entries_structure_ok = False

                evidence_class = entry.get("evidence_class")
                class_valid = (
                    isinstance(evidence_class, str)
                    and evidence_class in VALID_EVIDENCE_CLASSES
                )
                if not class_valid:
                    sem_fail(
                        "evidence_class_valid",
                        f"{finding_id_for_output}:{evidence_index}:invalid_evidence_class:{evidence_class!r}",
                    )
                    all_records_valid = False
                else:
                    if evidence_class in seen_classes_this_item:
                        sem_fail(
                            "evidence_class_exact",
                            f"{finding_id_for_output}:duplicate_evidence_class:{evidence_class}",
                        )
                        all_records_valid = False
                    else:
                        seen_classes_this_item.add(evidence_class)
                    valid_classes_this_item.append(evidence_class)

                raw_path = entry.get("path")
                declared_sha = entry.get("sha256")
                resolved_path: Path | None = None
                path_error: str | None = None
                if "path" in entry:
                    resolved_path, path_error = _safe_evidence_path(root, raw_path)
                else:
                    path_error = "evidence_path_missing"
                if path_error is not None:
                    sem_fail(
                        "evidence_path_safe",
                        f"{finding_id_for_output}:{evidence_index}:{path_error}",
                    )
                    hash_fail(
                        "evidence_sha256_match",
                        f"{finding_id_for_output}:{evidence_index}:hash_path_unusable:{path_error}",
                    )
                    hash_ok = False
                    all_records_valid = False
                    entries_structure_ok = False
                else:
                    resolved_key = str(resolved_path)
                    if resolved_key in seen_paths_this_item:
                        sem_fail(
                            "evidence_path_unique",
                            f"{finding_id_for_output}:{evidence_index}:duplicate_path_within_finding",
                        )
                        all_records_valid = False
                    if resolved_key in seen_paths_global:
                        sem_fail(
                            "evidence_path_unique",
                            f"{finding_id_for_output}:{evidence_index}:duplicate_path_across_manifest",
                        )
                        all_records_valid = False
                    seen_paths_this_item.add(resolved_key)
                    seen_paths_global.add(resolved_key)

                sha_format_valid = (
                    isinstance(declared_sha, str)
                    and _SHA256_RE.fullmatch(declared_sha) is not None
                )
                if "sha256" in entry and not sha_format_valid:
                    sem_fail(
                        "evidence_sha256_format",
                        f"{finding_id_for_output}:{evidence_index}:sha256_not_64_hex",
                    )
                    hash_fail(
                        "evidence_sha256_match",
                        f"{finding_id_for_output}:{evidence_index}:sha256_format_invalid",
                    )
                    hash_ok = False
                elif "sha256" not in entry:
                    sem_fail(
                        "evidence_sha256_format",
                        f"{finding_id_for_output}:{evidence_index}:sha256_missing",
                    )
                    hash_fail(
                        "evidence_sha256_match",
                        f"{finding_id_for_output}:{evidence_index}:sha256_missing",
                    )
                    hash_ok = False

                file_bytes: bytes | None = None
                file_error: str | None = None
                if resolved_path is not None:
                    try:
                        file_bytes = resolved_path.read_bytes()
                    except (OSError, IsADirectoryError) as exc:
                        file_error = type(exc).__name__
                if resolved_path is not None and file_bytes is None:
                    sem_fail(
                        "record_json",
                        f"{finding_id_for_output}:{evidence_index}:evidence_file_unreadable:{file_error}",
                    )
                    hash_fail(
                        "evidence_sha256_match",
                        f"{finding_id_for_output}:{evidence_index}:evidence_file_unreadable:{file_error}",
                    )
                    hash_ok = False
                    all_records_valid = False
                    entries_structure_ok = False
                elif resolved_path is None:
                    hash_ok = False
                    all_records_valid = False

                hash_entry_count += 1
                hash_valid = False
                if file_bytes is not None and sha_format_valid and isinstance(declared_sha, str):
                    actual_sha = _sha256_bytes(file_bytes)
                    if actual_sha.lower() == declared_sha.lower():
                        hash_valid = True
                    else:
                        hash_fail(
                            "evidence_sha256_match",
                            f"{finding_id_for_output}:{evidence_index}:sha256_mismatch",
                        )
                        hash_ok = False
                elif file_bytes is not None:
                    hash_ok = False

                record_valid = False
                if file_bytes is not None:
                    try:
                        record = json.loads(file_bytes.decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                        sem_fail(
                            "record_json",
                            f"{finding_id_for_output}:{evidence_index}:record_json_invalid:{type(exc).__name__}",
                        )
                        all_records_valid = False
                        record = None
                    else:
                        record_valid = validate_record(
                            record,
                            item_finding_id=finding_id if isinstance(finding_id, str) else "",
                            item_class=evidence_class,
                            evidence_index=evidence_index,
                            spec=known_spec,
                        )
                        if not record_valid:
                            all_records_valid = False
                else:
                    all_records_valid = False

                entry_outputs.append(
                    {
                        "evidence_class": evidence_class
                        if isinstance(evidence_class, str)
                        else None,
                        "path": raw_path if isinstance(raw_path, str) else None,
                        "sha256": declared_sha if isinstance(declared_sha, str) else None,
                        "hash_valid": bool(hash_valid),
                        "record_valid": bool(record_valid),
                    }
                )

            if known_spec is not None:
                required_class_set = known_spec["required_class_set"]
                present_class_set = set(valid_classes_this_item)
                missing_classes = sorted(required_class_set - present_class_set)
                extra_classes = sorted(present_class_set - required_class_set)
                if missing_classes:
                    sem_fail(
                        "evidence_class_exact",
                        f"{finding_id_for_output}:missing_required_evidence_classes:{','.join(missing_classes)}",
                    )
                    entries_structure_ok = False
                if extra_classes:
                    sem_fail(
                        "evidence_class_exact",
                        f"{finding_id_for_output}:extra_evidence_classes:{','.join(extra_classes)}",
                    )
                    entries_structure_ok = False
                classes_exact = not missing_classes and not extra_classes
                if len(seen_classes_this_item) != len(required_class_set):
                    classes_exact = False
                classes_ok = classes_exact and all_records_valid
            else:
                missing_classes = []
                extra_classes = []
                classes_ok = False
                required_class_set = frozenset()

            item_local_valid = bool(
                isinstance(finding_id, str)
                and finding_id in spec_by_id
                and finding_id not in seen_ids_for_manifest[:-1]
                and scopes_ok
                and entries_structure_ok
                and classes_ok
            )
            # The duplicate check above uses manifest order; explicitly reject a
            # duplicate finding ID for coverage as well.
            if isinstance(finding_id, str) and seen_ids_for_manifest.count(finding_id) != 1:
                item_local_valid = False
            if isinstance(finding_id, str) and finding_id in item_valid_by_spec:
                item_valid_by_spec[finding_id].append(item_local_valid)

            items_out.append(
                {
                    "finding_id": finding_id_for_output,
                    "approval_scopes": item.get("approval_scopes")
                    if isinstance(item.get("approval_scopes"), list)
                    else [],
                    "approval_scopes_valid": bool(scopes_ok),
                    "required_classes": list(
                        known_spec["required_classes"] if known_spec is not None else []
                    ),
                    "missing_classes": missing_classes,
                    "extra_classes": extra_classes,
                    "evidence": entry_outputs,
                    "valid": bool(item_local_valid),
                }
            )

    # ------------------------------------------------------------------
    # Finding-set and coverage checks
    # ------------------------------------------------------------------
    if manifest_is_mapping and isinstance(manifest.get("items"), list):
        manifest_id_list = [
            item.get("finding_id")
            for item in manifest_items
            if isinstance(item, Mapping) and isinstance(item.get("finding_id"), str)
        ]
        if set(manifest_id_list) != spec_ids:
            sem_fail(
                "finding_set_exact",
                "manifest_finding_set_mismatch_with_open_findings",
            )
        if len(manifest_id_list) != len(set(manifest_id_list)):
            sem_fail("finding_unique", "manifest_contains_duplicate_finding_ids")

    coverage_by_spec: dict[str, bool] = {}
    for spec in specs:
        finding_id = spec["finding_id"]
        valid_flags = item_valid_by_spec.get(finding_id, [])
        coverage_by_spec[finding_id] = len(valid_flags) == 1 and bool(valid_flags[0])
        if not coverage_by_spec[finding_id]:
            sem_fail(
                "coverage_manifest",
                f"finding_not_covered_with_manifest_and_record:{finding_id}",
            )
            sem_fail(
                "coverage_records",
                f"finding_not_covered_with_valid_record:{finding_id}",
            )

    all_open_covered = bool(specs) and all(
        coverage_by_spec.get(spec["finding_id"], False) for spec in specs
    )
    if not all_open_covered:
        sem_fail("all_open_findings_covered", "all_open_findings_not_covered")

    semantic_verified = not semantic_errors
    hash_verified = bool(
        manifest_parsed
        and manifest_is_mapping
        and hash_structure_complete
        and hash_entry_count > 0
        and hash_ok
    )
    met = bool(hash_verified and semantic_verified and all_open_covered)

    missing_items = [
        _missing_summary(spec)
        for spec in specs
        if not coverage_by_spec.get(spec["finding_id"], False)
    ]

    errors = list(semantic_errors) + list(hash_errors)
    checks_out = [
        {
            "name": state["name"],
            "passed": bool(state["passed"]),
            "errors": list(state["errors"]),
        }
        for state in check_state.values()
    ]

    return {
        "met": met,
        "status": "EXTERNAL_EVIDENCE_VALID" if met else "EXTERNAL_EVIDENCE_INVALID",
        "hash_verified": hash_verified,
        "semantic_verified": semantic_verified,
        "sha256": manifest_sha,
        "evidence_scope": manifest_scope,
        "items": items_out,
        "missing_items": missing_items,
        "errors": errors,
        "checks": checks_out,
        "required_finding_ids": [spec["finding_id"] for spec in specs],
        "deferred_finding_ids": list(deferred_ids),
        "deferred_items": deferred_items,
    }


# ---------------------------------------------------------------------------
# Synthetic fixture helper and self-contained validation report
# ---------------------------------------------------------------------------


def _build_synthetic_fixture(
    root: Path,
    *,
    data_contract: Mapping[str, Any],
    closure_criteria: Mapping[str, Any],
    expected_binding: Mapping[str, Any],
    now: datetime,
    deferred_finding_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Create a clearly synthetic fixture in *root* (caller supplies temp dir)."""
    root.mkdir(parents=True, exist_ok=True)
    all_specs, all_spec_by_id, errors = _extract_open_specs(
        data_contract, closure_criteria
    )
    if errors:
        raise ValueError(f"synthetic fixture inputs invalid: {errors[:5]}")
    specs, _, _, deferred_errors = _select_required_specs(
        all_specs,
        all_spec_by_id,
        closure_criteria,
        deferred_finding_ids,
    )
    if deferred_errors:
        raise ValueError(f"synthetic fixture deferred IDs invalid: {deferred_errors[:5]}")
    if not specs:
        raise ValueError("synthetic fixture inputs have no open findings")

    manifest_items: list[dict[str, Any]] = []
    evidence_files: list[Path] = []
    for spec in specs:
        finding_id = spec["finding_id"]
        scopes = list(spec["required_approval_scope"])
        item_evidence: list[dict[str, Any]] = []
        for evidence_class in spec["required_classes"]:
            rel_path = f"evidence/{finding_id}/{evidence_class}.json"
            record = {
                "schema": RECORD_SCHEMA,
                "schema_version": CONTRACT_VERSION,
                "contract": RECORD_CONTRACT,
                "finding_id": finding_id,
                "evidence_class": evidence_class,
                "evidence_scope": SYNTHETIC_EVIDENCE_SCOPE,
                "verification_phase": REQUIRED_PHASE,
                "approval_status": "APPROVED",
                "approval_id": f"SYNTHETIC-TEST-APPROVAL-{finding_id}-{evidence_class}",
                "approval_scopes": scopes,
                "issued_at": now.isoformat(),
                "target_binding": expected_binding,
                "verification_result": "PASS",
                "verification_method": "SYNTHETIC_CONTRACT_FIXTURE_ONLY",
                "evidence_origin": "SYNTHETIC_TEST_FIXTURE",
                "validity": {
                    "not_before": (now - timedelta(days=1)).isoformat(),
                    "expires_at": (now + timedelta(days=1)).isoformat(),
                    "revoked": False,
                },
            }
            path = root / rel_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            evidence_files.append(path)
            item_evidence.append(
                {
                    "evidence_class": evidence_class,
                    "path": rel_path,
                    "sha256": _sha256_file(path),
                }
            )
        manifest_items.append(
            {
                "finding_id": finding_id,
                "approval_scopes": scopes,
                "evidence": item_evidence,
            }
        )

    manifest = {
        "schema": MANIFEST_SCHEMA,
        "schema_version": CONTRACT_VERSION,
        "evidence_scope": SYNTHETIC_EVIDENCE_SCOPE,
        "generated_by": "synthetic-contract-test-fixture",
        "items": manifest_items,
    }
    manifest_path = root / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return {
        "manifest_path": manifest_path,
        "manifest": manifest,
        "evidence_files": evidence_files,
        "specs": specs,
    }


def _read_tsv_count(path: Path) -> int:
    lines = path.read_text(encoding="utf-8").splitlines()
    return max(0, len([line for line in lines if line.strip()]) - 1)


def build_validation_report() -> dict[str, Any]:
    """Build the synthetic-only validation report for this Wave 20 contract."""
    data_contract = json.loads(WAVE18_REPORT_PATH.read_text(encoding="utf-8"))
    closure_criteria = json.loads(
        WAVE19_CLOSURE_CRITERIA_PATH.read_text(encoding="utf-8")
    )
    baseline_sha = _sha256_file(WAVE20_BASELINE_PATH)
    baseline_entries = _read_tsv_count(WAVE20_BASELINE_PATH) if baseline_sha else None
    now = datetime(2026, 12, 16, 0, 0, 0, tzinfo=timezone.utc)

    absent_result = verify_external_evidence(
        REAL_MANIFEST_PATH.parent,
        REAL_MANIFEST_PATH,
        data_contract=data_contract,
        closure_criteria=closure_criteria,
        expected_scope=REAL_EVIDENCE_SCOPE,
        expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
        now_utc=now,
    )

    with tempfile.TemporaryDirectory(prefix="wave20-g6-synthetic-") as tmp:
        fixture_root = Path(tmp)
        fixture = _build_synthetic_fixture(
            fixture_root,
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now=now,
        )
        synthetic_result = verify_external_evidence(
            fixture_root,
            fixture["manifest_path"],
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_scope=SYNTHETIC_EVIDENCE_SCOPE,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now_utc=now,
        )
        deferred_root = fixture_root / "deferred-product-integration"
        deferred_ids = ("PRODUCT-INTEGRATION-001",)
        deferred_fixture = _build_synthetic_fixture(
            deferred_root,
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now=now,
            deferred_finding_ids=deferred_ids,
        )
        deferred_result = verify_external_evidence(
            deferred_root,
            deferred_fixture["manifest_path"],
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_scope=SYNTHETIC_EVIDENCE_SCOPE,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now_utc=now,
            deferred_finding_ids=deferred_ids,
        )

    return {
        "schema": "r7-sf1c-wave20-g6-evidence-contract-validation/1.0.0",
        "schema_version": "1.0.0",
        "generated_by": "tools/r7/sf1c_wave20_g6_evidence_contract.py",
        "evidence_scope": SYNTHETIC_EVIDENCE_SCOPE,
        "purpose": "Synthetic-only validation of the G6 external-evidence verifier; no real external evidence exists.",
        "contract": {
            "manifest_schema": MANIFEST_SCHEMA,
            "record_schema": RECORD_SCHEMA,
            "record_contract": RECORD_CONTRACT,
            "contract_version": CONTRACT_VERSION,
            "real_evidence_scope": REAL_EVIDENCE_SCOPE,
            "synthetic_evidence_scope": SYNTHETIC_EVIDENCE_SCOPE,
            "required_phase": REQUIRED_PHASE,
            "evidence_classes": list(EVIDENCE_CLASSES),
        },
        "frozen_inputs": {
            "wave18_report": {
                "path": str(WAVE18_REPORT_PATH.relative_to(REPO_ROOT)),
                "sha256": _sha256_file(WAVE18_REPORT_PATH),
            },
            "wave19_closure_criteria": {
                "path": str(WAVE19_CLOSURE_CRITERIA_PATH.relative_to(REPO_ROOT)),
                "sha256": _sha256_file(WAVE19_CLOSURE_CRITERIA_PATH),
            },
            "wave20_baseline": {
                "path": str(WAVE20_BASELINE_PATH.relative_to(REPO_ROOT)),
                "sha256": baseline_sha,
                "expected_sha256": WAVE20_BASELINE_SHA256,
                "matches_expected": baseline_sha == WAVE20_BASELINE_SHA256,
                "entry_count": baseline_entries,
                "expected_entry_count": WAVE20_BASELINE_ENTRY_COUNT,
            },
        },
        "external_evidence_state": {
            "real_manifest_path": str(REAL_MANIFEST_PATH.relative_to(REPO_ROOT)),
            "real_manifest_exists": REAL_MANIFEST_PATH.exists(),
            "missing_check": {
                "met": absent_result["met"],
                "status": absent_result["status"],
                "hash_verified": absent_result["hash_verified"],
                "semantic_verified": absent_result["semantic_verified"],
                "sha256": absent_result["sha256"],
                "evidence_scope": absent_result["evidence_scope"],
                "missing_item_count": len(absent_result["missing_items"]),
                "missing_finding_ids": [
                    item["finding_id"] for item in absent_result["missing_items"]
                ],
                "errors": absent_result["errors"],
            },
        },
        "synthetic_fixture_validation": {
            "fixture_scope": SYNTHETIC_EVIDENCE_SCOPE,
            "fixture_persisted_in_repository": False,
            "met": synthetic_result["met"],
            "status": synthetic_result["status"],
            "hash_verified": synthetic_result["hash_verified"],
            "semantic_verified": synthetic_result["semantic_verified"],
            "generated_manifest_sha256": synthetic_result["sha256"],
            "evidence_scope": synthetic_result["evidence_scope"],
            "item_count": len(synthetic_result["items"]),
            "evidence_entry_count": sum(
                len(item["evidence"]) for item in synthetic_result["items"]
            ),
            "missing_item_count": len(synthetic_result["missing_items"]),
            "error_count": len(synthetic_result["errors"]),
        },
        "no_execution": {
            "native_execution": False,
            "scorer_execution": False,
            "worker_execution": False,
            "docking_or_molecular_execution": False,
            "evaluator_calls_this_wave": 0,
            "cumulative_evaluator_calls_reported_by_wave19": 104,
            "note": "Synthetic contract fixture only; no product/authority object was materialized or executed.",
        },
        "pre_post_approval_separation": {
            "deferred_fixture_scope": SYNTHETIC_EVIDENCE_SCOPE,
            "deferred_finding_ids": list(deferred_result["deferred_finding_ids"]),
            "required_finding_ids": list(deferred_result["required_finding_ids"]),
            "required_finding_count": len(deferred_result["required_finding_ids"]),
            "evidence_entry_count": sum(
                len(item["evidence"]) for item in deferred_result["items"]
            ),
            "full_open_fixture_evidence_entry_count": sum(
                len(item["evidence"]) for item in synthetic_result["items"]
            ),
            "deferred_evidence_entry_count_excluded": sum(
                len(item["evidence"]) for item in synthetic_result["items"]
            )
            - sum(len(item["evidence"]) for item in deferred_result["items"]),
            "met": deferred_result["met"],
            "status": deferred_result["status"],
            "missing_item_count": len(deferred_result["missing_items"]),
            "error_count": len(deferred_result["errors"]),
            "deferred_items": [
                {
                    "finding_id": item["finding_id"],
                    "kind": item.get("kind"),
                    "primary_class": item.get("primary_class"),
                    "required_classes": list(item.get("required_classes", [])),
                    "reason_present": isinstance(item.get("reason"), str)
                    and bool(item.get("reason")),
                    "basis_present": item.get("basis") not in (None, "", []),
                }
                for item in deferred_result["deferred_items"]
            ],
            "note": "PRODUCT-INTEGRATION-001 is deferred from PRE_APPROVAL G6 evidence because its closure criteria require an authorized execution run and ProductBridgeResult; deferral is neither a finding closure nor an execution/approval grant. The full nine-finding synthetic fixture has 16 required evidence entries; the deferred eight-finding fixture has 14 (PRODUCT-INTEGRATION-001 contributes its RUNTIME_REQUIRED and AUTHORITY_REQUIRED entries).",
        },
        "execution_approval": {
            "granted": False,
            "requires_separate_authorization": True,
            "note": "Pre-approval evidence verification neither requires scoring results nor grants SF1C execution approval.",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write-report",
        action="store_true",
        help="Write validation-report.json into the Wave 20 Agent A evidence directory.",
    )
    parser.add_argument(
        "--report-path",
        type=Path,
        default=EVIDENCE_DIR / "validation-report.json",
    )
    args = parser.parse_args(argv)
    report = build_validation_report()
    if args.write_report:
        args.report_path.parent.mkdir(parents=True, exist_ok=True)
        args.report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    print(
        json.dumps(
            {
                "status": report["synthetic_fixture_validation"]["status"],
                "met": report["synthetic_fixture_validation"]["met"],
                "real_manifest_exists": report["external_evidence_state"][
                    "real_manifest_exists"
                ],
                "real_missing_status": report["external_evidence_state"][
                    "missing_check"
                ]["status"],
                "baseline_matches": report["frozen_inputs"]["wave20_baseline"][
                    "matches_expected"
                ],
            },
            sort_keys=True,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
