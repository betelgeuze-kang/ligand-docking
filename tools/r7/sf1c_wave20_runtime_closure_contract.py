"""Static contract validators for SF-1C Wave 20 runtime closure evidence.

This module is intentionally read-only and side-effect free. It never imports
the application, native extension, scorer, worker, bridge, or molecular
modules and never executes a scorer or native call.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

HISTORICAL_READINESS_REL = (
    "r7-evidence/r7-wave19-agent-b-runtime-readiness/runtime-readiness.json"
)
RUNTIME_VERIFICATION_REL = (
    "r7-evidence/r7-sf1c-wave20-runtime-closure/runtime-verification.json"
)
RUNTIME_CLOSURE_MAPPING_REL = (
    "r7-evidence/r7-sf1c-wave20-runtime-closure/closure-mapping.json"
)

VERIFICATION_SCHEMA = "r7-sf1c-wave20-runtime-verification/1.0.0"
VERIFICATION_RECORD_CONTRACT = (
    "r7-sf1c-wave20-runtime-verification-record/1.0.0"
)
RECEIPT_SCHEMA = "r7-sf1c-wave20-runtime-verification-receipt/1.0.0"
CLOSURE_MAPPING_SCHEMA = "r7-sf1c-wave20-runtime-closure-mapping/1.0.0"
CONTRACT_VERSION = "1.0.0"
REAL_EVIDENCE_SCOPE = "REAL_EXTERNAL_EVIDENCE_ONLY"
SYNTHETIC_EVIDENCE_SCOPE = "SYNTHETIC_TEST_FIXTURE"

HISTORICAL_READINESS_SCHEMA = "r7-wave19-runtime-identity-readiness/1.0.0"
HISTORICAL_READINESS_SHA256 = (
    "c64465bf47d6f5d641153ab4fdd065adbb7f8b961e99ba48575ea5d8c1ef9de4"
)
HISTORICAL_READINESS_ROW_COUNT = 21
HISTORICAL_EVALUATOR_CUMULATIVE_CALLS = 104
HISTORICAL_BASELINE_ENTRIES = 511
HISTORICAL_BASELINE_MANIFEST_SHA256 = (
    "14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd"
)
HISTORICAL_RUNTIME_VERIFICATION_COUNTS = {
    "RUNTIME_REQUIRED": 11,
    "SYNTHETIC_VERIFIED": 3,
    "UNVERIFIED": 7,
}
HISTORICAL_APPROVAL_SCOPE_COUNTS = {
    "APPROVED_AND_CONSUMED_PREPARATION_ONLY": 1,
    "EXPLICIT_USER_APPROVAL_CONTEXT_REENTRY_ONLY_CONSUMED": 3,
    "NONE": 15,
    "NOT_EVALUATED_NO_SF1C_REQUEST": 1,
    "SYNTHETIC_SCOPE_ONLY_NO_SF1C_EXECUTION_AUTHORIZATION": 1,
}
HISTORICAL_UNCONFIRMED_ITEMS = (
    ("UNCONFIRMED-RUNTIME-IDENTITY", "UNCONFIRMED_ITEM"),
    ("UNCONFIRMED-SCORER-IDENTITY", "UNCONFIRMED_ITEM"),
    ("UNCONFIRMED-WORKER", "UNCONFIRMED_ITEM"),
    ("UNCONFIRMED-PRODUCT-CONTEXT", "UNCONFIRMED_ITEM"),
)
HISTORICAL_BLOCKING_ITEMS = (
    ("BLOCKER-01", "BLOCKING_ITEM"),
    ("BLOCKER-02", "BLOCKING_ITEM"),
    ("BLOCKER-03", "BLOCKING_ITEM"),
    ("BLOCKER-04", "BLOCKING_ITEM"),
    ("BLOCKER-05", "BLOCKING_ITEM"),
)
HISTORICAL_ITEM_SPECS = HISTORICAL_UNCONFIRMED_ITEMS + HISTORICAL_BLOCKING_ITEMS
HISTORICAL_ITEM_KINDS = dict(HISTORICAL_ITEM_SPECS)

EVIDENCE_ORIGIN_BY_SCOPE = {
    REAL_EVIDENCE_SCOPE: "REAL_EXTERNAL",
    SYNTHETIC_EVIDENCE_SCOPE: "SYNTHETIC_TEST_FIXTURE",
}
APPROVAL_STATUS_VALUES = (
    "APPROVED",
    "PENDING",
    "REJECTED",
    "NOT_EVALUATED",
    "UNVERIFIED",
)
VERIFICATION_RESULT_VALUES = ("PASS", "FAIL", "UNVERIFIED")
CLOSURE_STATUS_VALUES = ("CLOSED", "OPEN", "FAIL", "FAILED", "UNVERIFIED", "PENDING")
CLOSURE_MAPPING_CONTRACT_VALUES = (
    CONTRACT_VERSION,
    CLOSURE_MAPPING_SCHEMA,
    "r7-sf1c-wave20-runtime-closure-mapping-contract/1.0.0",
)
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

STATUS_HISTORICAL_PRESERVED = "HISTORICAL_RUNTIME_BLOCKED_STATE_PRESERVED"
STATUS_HISTORICAL_INVALID = "HISTORICAL_RUNTIME_READINESS_INVALID"
STATUS_MISSING_CLOSURE = "MISSING_RUNTIME_CLOSURE_EVIDENCE"
STATUS_CLOSURE_VERIFIED = "RUNTIME_CLOSURE_VERIFIED"
STATUS_CLOSURE_INVALID = "RUNTIME_CLOSURE_INVALID"


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.fullmatch(value))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _version_matches(obj: dict[str, Any]) -> bool:
    """Accept a documented ``schema_version`` (preferred) or ``version``."""
    if "schema_version" in obj:
        return obj.get("schema_version") == CONTRACT_VERSION
    return obj.get("version") == CONTRACT_VERSION


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _canonical_json(value: Any) -> str | None:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
    except (TypeError, ValueError):
        return None


def _json_equal(left: Any, right: Any) -> bool:
    left_json = _canonical_json(left)
    right_json = _canonical_json(right)
    return left_json is not None and right_json is not None and left_json == right_json


def _resolve_path(
    evidence_root: Path, explicit: Path | None, default_rel: str
) -> Path:
    if explicit is None:
        return evidence_root / default_rel
    candidate = Path(explicit)
    if candidate.is_absolute():
        return candidate
    return evidence_root / candidate


def _read_bytes(path: Path, label: str) -> tuple[bytes | None, str | None]:
    try:
        if not path.is_file():
            return None, f"{label}: file missing or not a regular file ({path})"
        return path.read_bytes(), None
    except OSError as exc:
        return None, f"{label}: unreadable ({exc.__class__.__name__})"


def _parse_json_object(
    data: bytes, label: str
) -> tuple[dict[str, Any] | None, str | None]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, f"{label}: not valid UTF-8"
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None, f"{label}: invalid JSON"
    if not isinstance(value, dict):
        return None, f"{label}: JSON root must be an object"
    return value, None


def _parse_timestamp(value: Any, label: str) -> tuple[datetime | None, str | None]:
    if not _is_nonempty_str(value):
        return None, f"{label}: must be a nonempty ISO-8601 string"
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None, f"{label}: invalid ISO-8601 timestamp"
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None, f"{label}: timestamp must be timezone-aware"
    return parsed.astimezone(timezone.utc), None


def _validity_errors(validity: Any, now: datetime) -> list[str]:
    errors: list[str] = []
    if not isinstance(validity, dict):
        return ["validity: must be an object"]
    for key in ("not_before", "expires_at", "revoked"):
        if key not in validity:
            errors.append(f"validity: missing {key}")
    revoked = validity.get("revoked")
    if not isinstance(revoked, bool):
        errors.append("validity.revoked: must be a strict boolean")
    elif revoked is True:
        errors.append("validity: revoked")
    not_before, not_before_error = _parse_timestamp(
        validity.get("not_before"), "validity.not_before"
    )
    if not_before_error:
        errors.append(not_before_error)
    expires_at, expires_at_error = _parse_timestamp(
        validity.get("expires_at"), "validity.expires_at"
    )
    if expires_at_error:
        errors.append(expires_at_error)
    if not_before is not None and expires_at is not None:
        if expires_at < not_before:
            errors.append("validity: expires_at is before not_before")
        if now < not_before:
            errors.append("validity: not yet valid at now_utc")
        if now > expires_at:
            errors.append("validity: expired at now_utc")
    return errors


def _safe_relative_file(
    evidence_root: Path, relative_path: Any
) -> tuple[Path | None, str | None]:
    if not _is_nonempty_str(relative_path):
        return None, "evidence_path: must be a nonempty relative path string"
    if "\\" in relative_path or "\x00" in relative_path:
        return None, "evidence_path: unsafe characters"
    segments = relative_path.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        return None, "evidence_path: must be a normalized relative path without . or .."
    if Path(relative_path).is_absolute():
        return None, "evidence_path: must be relative"
    try:
        root_resolved = evidence_root.resolve()
        candidate = (evidence_root / relative_path).resolve()
    except OSError:
        return None, "evidence_path: cannot resolve path"
    if candidate != root_resolved and root_resolved not in candidate.parents:
        return None, "evidence_path: escapes evidence_root"
    return candidate, None


def _validate_expected_binding(
    expected_binding: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, str | None, list[str]]:
    errors: list[str] = []
    if not isinstance(expected_binding, Mapping):
        return None, None, ["expected_binding: must be a mapping"]
    try:
        binding = dict(expected_binding)
    except (TypeError, ValueError):
        return None, None, ["expected_binding: cannot be converted to a dict"]
    for key in ("target_id", "candidate_ids", "input_identity"):
        if key not in binding:
            errors.append(f"expected_binding: missing {key}")
    if not _is_nonempty_str(binding.get("target_id")):
        errors.append("expected_binding.target_id: must be a nonempty string")
    candidate_ids = binding.get("candidate_ids")
    if not isinstance(candidate_ids, list) or not all(
        _is_nonempty_str(item) for item in candidate_ids
    ):
        errors.append("expected_binding.candidate_ids: must be a list of strings")
    if not isinstance(binding.get("input_identity"), dict):
        errors.append("expected_binding.input_identity: must be an object")
    canonical = _canonical_json(binding)
    if canonical is None:
        errors.append("expected_binding: not JSON-serializable")
    return binding, canonical, errors


def _normalized_historical_items(
    obj: dict[str, Any] | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    raw_unconfirmed: dict[str, dict[str, Any]] = {}
    raw_blocking: dict[str, dict[str, Any]] = {}
    if isinstance(obj, dict):
        for raw in obj.get("unconfirmed_items", []) if isinstance(
            obj.get("unconfirmed_items"), list
        ) else []:
            if isinstance(raw, dict) and _is_nonempty_str(raw.get("id")):
                raw_unconfirmed.setdefault(raw["id"], raw)
        for raw in obj.get("blocking_items", []) if isinstance(
            obj.get("blocking_items"), list
        ) else []:
            if isinstance(raw, dict) and _is_nonempty_str(raw.get("id")):
                raw_blocking.setdefault(raw["id"], raw)
    unconfirmed: list[dict[str, Any]] = []
    blocking: list[dict[str, Any]] = []
    for item_id, _kind in HISTORICAL_UNCONFIRMED_ITEMS:
        raw = raw_unconfirmed.get(item_id, {})
        unconfirmed.append(
            {
                "id": item_id,
                "item_id": item_id,
                "item_kind": "UNCONFIRMED_ITEM",
                "item": raw.get("item"),
                "status": raw.get("status"),
            }
        )
    for item_id, _kind in HISTORICAL_BLOCKING_ITEMS:
        raw = raw_blocking.get(item_id, {})
        blocking.append(
            {
                "id": item_id,
                "item_id": item_id,
                "item_kind": "BLOCKING_ITEM",
                "blocker": raw.get("blocker"),
                "meaning": raw.get("meaning"),
                "owner_role": raw.get("owner_role"),
            }
        )
    return unconfirmed, blocking


def verify_historical_runtime_readiness(
    evidence_root: Path, path: Path | None = None
) -> dict[str, Any]:
    """Validate the frozen Wave 19 historical runtime-blocked snapshot.

    This validator intentionally owns the historical nonempty
    ``unconfirmed_items``/``blocking_items`` requirement. Follow-up Wave 20
    verification files are not required to carry nonempty historical blockers.
    Validation failures are returned as structured errors, never raised.
    """

    root = Path(evidence_root)
    actual_path = _resolve_path(root, path, HISTORICAL_READINESS_REL)
    errors: list[str] = []
    data, read_error = _read_bytes(actual_path, "historical_readiness")
    actual_sha: str | None = None
    obj: dict[str, Any] | None = None
    if read_error:
        errors.append(read_error)
    elif data is not None:
        actual_sha = _sha256_bytes(data)
        if actual_sha != HISTORICAL_READINESS_SHA256:
            errors.append(
                "historical_readiness_sha256_mismatch: "
                f"expected {HISTORICAL_READINESS_SHA256}, got {actual_sha}"
            )
        obj, parse_error = _parse_json_object(data, "historical_readiness")
        if parse_error:
            errors.append(parse_error)

    unconfirmed, blocking = _normalized_historical_items(obj)
    if obj is not None:
        if obj.get("schema") != HISTORICAL_READINESS_SCHEMA:
            errors.append("historical_readiness.schema mismatch")
        if not _is_int(obj.get("wave")) or obj.get("wave") != 19:
            errors.append("historical_readiness.wave must be integer 19")
        if (
            not _is_int(obj.get("evaluator_cumulative_calls"))
            or obj.get("evaluator_cumulative_calls")
            != HISTORICAL_EVALUATOR_CUMULATIVE_CALLS
        ):
            errors.append("historical_readiness.evaluator_cumulative_calls must be 104")
        summary = obj.get("summary")
        if not isinstance(summary, dict):
            errors.append("historical_readiness.summary must be an object")
        else:
            if (
                not _is_int(summary.get("row_count"))
                or summary.get("row_count") != HISTORICAL_READINESS_ROW_COUNT
            ):
                errors.append("historical_readiness.summary.row_count must be 21")
            if not _json_equal(
                summary.get("runtime_verification_counts"),
                HISTORICAL_RUNTIME_VERIFICATION_COUNTS,
            ):
                errors.append(
                    "historical_readiness.summary.runtime_verification_counts mismatch"
                )
            if not _json_equal(
                summary.get("approval_scope_counts"),
                HISTORICAL_APPROVAL_SCOPE_COUNTS,
            ):
                errors.append(
                    "historical_readiness.summary.approval_scope_counts mismatch"
                )
            if summary.get("sf1c_execution_approval_present") is not False:
                errors.append(
                    "historical_readiness.summary.sf1c_execution_approval_present "
                    "must be false"
                )
        baseline = obj.get("baseline")
        if not isinstance(baseline, dict):
            errors.append("historical_readiness.baseline must be an object")
        else:
            if baseline.get("all_match") is not True:
                errors.append("historical_readiness.baseline.all_match must be true")
            if (
                not _is_int(baseline.get("entries"))
                or baseline.get("entries") != HISTORICAL_BASELINE_ENTRIES
            ):
                errors.append("historical_readiness.baseline.entries must be 511")
            if baseline.get("manifest_sha256") != HISTORICAL_BASELINE_MANIFEST_SHA256:
                errors.append(
                    "historical_readiness.baseline.manifest_sha256 mismatch"
                )
        approval = obj.get("sf1c_execution_approval")
        if not isinstance(approval, dict):
            errors.append("historical_readiness.sf1c_execution_approval must be an object")
        else:
            if approval.get("present") is not False:
                errors.append(
                    "historical_readiness.sf1c_execution_approval.present must be false"
                )
            if approval.get("approval_ids") != []:
                errors.append(
                    "historical_readiness.sf1c_execution_approval.approval_ids "
                    "must be empty"
                )

        raw_unconfirmed = obj.get("unconfirmed_items")
        raw_blocking = obj.get("blocking_items")
        if not isinstance(raw_unconfirmed, list):
            errors.append("historical_readiness.unconfirmed_items must be a list")
            unconfirmed_ids: list[str] = []
        else:
            unconfirmed_ids = [
                entry.get("id") if isinstance(entry, dict) else None
                for entry in raw_unconfirmed
            ]
        if not isinstance(raw_blocking, list):
            errors.append("historical_readiness.blocking_items must be a list")
            blocking_ids: list[str] = []
        else:
            blocking_ids = [
                entry.get("id") if isinstance(entry, dict) else None
                for entry in raw_blocking
            ]
        if unconfirmed_ids != [
            item_id for item_id, _kind in HISTORICAL_UNCONFIRMED_ITEMS
        ]:
            errors.append(
                "historical_readiness.unconfirmed_items ids/order must equal the "
                "pinned 4-item historical inventory"
            )
        if blocking_ids != [
            item_id for item_id, _kind in HISTORICAL_BLOCKING_ITEMS
        ]:
            errors.append(
                "historical_readiness.blocking_items ids/order must equal the "
                "pinned 5-item historical inventory"
            )
        if not unconfirmed_ids or not blocking_ids:
            errors.append(
                "historical_readiness historical unconfirmed/blocking inventory "
                "must be nonempty"
            )

    counts = {
        "runtime_verification_counts": dict(HISTORICAL_RUNTIME_VERIFICATION_COUNTS),
        "approval_scope_counts": dict(HISTORICAL_APPROVAL_SCOPE_COUNTS),
    }
    valid = not errors
    return {
        "ok": valid,
        "valid": valid,
        "status": STATUS_HISTORICAL_PRESERVED if valid else STATUS_HISTORICAL_INVALID,
        "sha256": actual_sha,
        "path": str(actual_path),
        "schema": HISTORICAL_READINESS_SCHEMA,
        "wave": 19,
        "row_count": HISTORICAL_READINESS_ROW_COUNT,
        "evaluator_cumulative_calls": HISTORICAL_EVALUATOR_CUMULATIVE_CALLS,
        "counts": counts,
        "unconfirmed_items": unconfirmed,
        "blocking_items": blocking,
        "unconfirmed_item_ids": [
            item_id for item_id, _kind in HISTORICAL_UNCONFIRMED_ITEMS
        ],
        "blocking_item_ids": [
            item_id for item_id, _kind in HISTORICAL_BLOCKING_ITEMS
        ],
        "all_item_ids": [item_id for item_id, _kind in HISTORICAL_ITEM_SPECS],
        "errors": _dedupe(errors),
    }


def _inventory_missing(
    inventory: list[dict[str, Any]], reason: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], list[str]]:
    items: list[dict[str, Any]] = []
    missing_items: list[dict[str, Any]] = []
    for entry in inventory:
        item_id = entry["item_id"]
        item_kind = entry["item_kind"]
        items.append(
            {
                "item_id": item_id,
                "item_kind": item_kind,
                "closed": False,
                "closure_status": None,
                "verification_result": None,
                "approval_status": None,
                "approval_id": None,
                "evidence_path": None,
                "evidence_sha256": None,
                "receipt_hash_verified": False,
                "receipt_semantic_verified": False,
                "errors": [reason],
            }
        )
        missing_items.append(
            {"item_id": item_id, "item_kind": item_kind, "reason": reason}
        )
    all_ids = [entry["item_id"] for entry in inventory]
    return items, missing_items, [], all_ids


def _validate_verification_header(
    obj: dict[str, Any],
    expected_scope: str,
    historical_sha256: str,
) -> list[str]:
    errors: list[str] = []
    if obj.get("schema") != VERIFICATION_SCHEMA:
        errors.append("verification.schema mismatch")
    if not _version_matches(obj):
        errors.append(
            f"verification.schema_version must be {CONTRACT_VERSION}"
        )
    if not _is_int(obj.get("wave")) or obj.get("wave") != 20:
        errors.append("verification.wave must be integer 20")
    if obj.get("evidence_scope") != expected_scope:
        errors.append("verification.evidence_scope mismatch")
    if not _is_nonempty_str(obj.get("generated_by")):
        errors.append("verification.generated_by must be a nonempty string")
    if not _is_nonempty_str(obj.get("no_execution_statement")):
        errors.append("verification.no_execution_statement must be a nonempty string")
    if (
        not _is_int(obj.get("evaluator_cumulative_calls"))
        or obj.get("evaluator_cumulative_calls")
        != HISTORICAL_EVALUATOR_CUMULATIVE_CALLS
    ):
        errors.append("verification.evaluator_cumulative_calls must be 104")
    if obj.get("historical_readiness_sha256") != historical_sha256:
        errors.append("verification.historical_readiness_sha256 mismatch")
    if obj.get("contract") != VERIFICATION_RECORD_CONTRACT:
        errors.append("verification.contract mismatch")
    if not isinstance(obj.get("items"), list):
        errors.append("verification.items must be a list")
    return errors


def _validate_mapping_header(
    obj: dict[str, Any],
    expected_scope: str,
    historical_sha256: str,
    verification_sha256: str | None,
) -> list[str]:
    errors: list[str] = []
    if obj.get("schema") != CLOSURE_MAPPING_SCHEMA:
        errors.append("closure_mapping.schema mismatch")
    if not _version_matches(obj):
        errors.append(
            f"closure_mapping.schema_version must be {CONTRACT_VERSION}"
        )
    if not _is_int(obj.get("wave")) or obj.get("wave") != 20:
        errors.append("closure_mapping.wave must be integer 20")
    if obj.get("evidence_scope") != expected_scope:
        errors.append("closure_mapping.evidence_scope mismatch")
    if obj.get("historical_readiness_sha256") != historical_sha256:
        errors.append("closure_mapping.historical_readiness_sha256 mismatch")
    if verification_sha256 is None:
        errors.append("closure_mapping.verification_sha256 cannot be verified")
    elif obj.get("verification_sha256") != verification_sha256:
        errors.append("closure_mapping.verification_sha256 mismatch")
    contract = obj.get("contract")
    if contract not in CLOSURE_MAPPING_CONTRACT_VALUES:
        errors.append(
            "closure_mapping.contract must be one of the documented "
            f"supported IDs/versions: {CLOSURE_MAPPING_CONTRACT_VALUES}"
        )
    if not isinstance(obj.get("items"), list):
        errors.append("closure_mapping.items must be a list")
    return errors


def _validate_verification_item(
    item: dict[str, Any],
    expected_kind: str,
    expected_scope: str,
    expected_origin: str,
    expected_binding_canonical: str | None,
    now: datetime,
) -> list[str]:
    errors: list[str] = []
    if item.get("item_kind") != expected_kind:
        errors.append("verification item_kind mismatch")
    if item.get("verification_contract") != VERIFICATION_RECORD_CONTRACT:
        errors.append("verification item verification_contract mismatch")
    result = item.get("verification_result")
    if result not in VERIFICATION_RESULT_VALUES:
        errors.append("verification item verification_result invalid")
    elif result != "PASS":
        errors.append(f"verification item verification_result not PASS: {result}")
    approval_status = item.get("approval_status")
    if approval_status not in APPROVAL_STATUS_VALUES:
        errors.append("verification item approval_status not in explicit enum")
    elif approval_status != "APPROVED":
        errors.append(f"verification item approval_status not APPROVED: {approval_status}")
    if not _is_nonempty_str(item.get("approval_id")):
        errors.append("verification item approval_id must be nonempty")
    if item.get("evidence_scope") != expected_scope:
        errors.append("verification item evidence_scope mismatch")
    if item.get("evidence_origin") != expected_origin:
        errors.append("verification item evidence_origin mismatch")
    if (
        expected_binding_canonical is None
        or _canonical_json(item.get("target_binding")) != expected_binding_canonical
    ):
        errors.append("verification item target_binding does not equal expected_binding")
    errors.extend(_validity_errors(item.get("validity"), now))
    if not _is_nonempty_str(item.get("verification_method")):
        errors.append("verification item verification_method must be nonempty")
    if not _is_nonempty_str(item.get("evidence_path")):
        errors.append("verification item evidence_path must be nonempty string")
    if not _is_hex64(item.get("evidence_sha256")):
        errors.append("verification item evidence_sha256 must be 64 lowercase hex")
    return errors


def _validate_receipt_semantics(
    receipt: Any,
    expected_item_id: str,
    expected_scope: str,
    expected_origin: str,
    expected_binding_canonical: str | None,
    now: datetime,
) -> list[str]:
    if not isinstance(receipt, dict):
        return ["receipt: must be a JSON object"]
    errors: list[str] = []
    if receipt.get("schema") != RECEIPT_SCHEMA:
        errors.append("receipt.schema mismatch")
    if receipt.get("schema_version") != CONTRACT_VERSION:
        errors.append(f"receipt.schema_version must be {CONTRACT_VERSION}")
    if receipt.get("item_id") != expected_item_id:
        errors.append("receipt.item_id mismatch")
    result = receipt.get("verification_result")
    if result not in VERIFICATION_RESULT_VALUES:
        errors.append("receipt.verification_result invalid")
    elif result != "PASS":
        errors.append(f"receipt.verification_result not PASS: {result}")
    approval_status = receipt.get("approval_status")
    if approval_status not in APPROVAL_STATUS_VALUES:
        errors.append("receipt.approval_status not in explicit enum")
    elif approval_status != "APPROVED":
        errors.append(f"receipt.approval_status not APPROVED: {approval_status}")
    if not _is_nonempty_str(receipt.get("approval_id")):
        errors.append("receipt.approval_id must be nonempty")
    if receipt.get("evidence_scope") != expected_scope:
        errors.append("receipt.evidence_scope mismatch")
    if receipt.get("evidence_origin") != expected_origin:
        errors.append("receipt.evidence_origin mismatch")
    if (
        expected_binding_canonical is None
        or _canonical_json(receipt.get("target_binding")) != expected_binding_canonical
    ):
        errors.append("receipt.target_binding does not equal expected_binding")
    errors.extend(_validity_errors(receipt.get("validity"), now))
    if not _is_nonempty_str(receipt.get("verification_method")):
        errors.append("receipt.verification_method must be nonempty")
    return errors


def _receipt_match_errors(item: dict[str, Any], receipt: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for key in (
        "item_id",
        "verification_result",
        "approval_status",
        "approval_id",
        "evidence_scope",
        "evidence_origin",
        "verification_method",
    ):
        if item.get(key) != receipt.get(key):
            errors.append(f"receipt field mismatch: {key}")
    for key in ("target_binding", "validity"):
        if not _json_equal(item.get(key), receipt.get(key)):
            errors.append(f"receipt field mismatch: {key}")
    return errors


def _validate_mapping_item(
    entry: dict[str, Any], expected_kind: str
) -> list[str]:
    errors: list[str] = []
    if entry.get("item_kind") != expected_kind:
        errors.append("closure_mapping item_kind mismatch")
    status = entry.get("closure_status")
    if status not in CLOSURE_STATUS_VALUES:
        errors.append("closure_mapping closure_status not in explicit enum")
    elif status != "CLOSED":
        errors.append(f"closure_mapping closure_status not CLOSED: {status}")
    if entry.get("verification_result") != "PASS":
        errors.append("closure_mapping verification_result must be PASS")
    if not _is_nonempty_str(entry.get("closure_basis")):
        errors.append("closure_mapping closure_basis must be nonempty")
    if not _is_hex64(entry.get("verification_evidence_sha256")):
        errors.append(
            "closure_mapping verification_evidence_sha256 must be 64 lowercase hex"
        )
    return errors


def verify_runtime_closure(
    evidence_root: Path,
    *,
    readiness_path: Path | None = None,
    verification_path: Path | None = None,
    mapping_path: Path | None = None,
    expected_scope: str,
    expected_binding: Mapping[str, Any],
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Verify a Wave 20 follow-up runtime verification and closure mapping.

    The historical Wave 19 report remains a separate frozen snapshot. The
    follow-up reports must carry their own verification items and closure
    mapping; they are not required to keep historical nonempty
    ``unconfirmed_items``/``blocking_items`` lists. Every historical inventory
    item must be linked and closed individually.

    All failures are structured ``met=False`` results and never raise.
    """

    root = Path(evidence_root)
    errors: list[str] = []

    if now_utc is None:
        now = datetime.now(timezone.utc)
        now_errors: list[str] = []
    elif (
        not isinstance(now_utc, datetime)
        or now_utc.tzinfo is None
        or now_utc.utcoffset() is None
    ):
        now = datetime.now(timezone.utc)
        now_errors = ["now_utc: must be a timezone-aware datetime"]
    else:
        now = now_utc.astimezone(timezone.utc)
        now_errors = []

    scope_errors: list[str] = []
    if expected_scope not in EVIDENCE_ORIGIN_BY_SCOPE:
        scope_errors.append(
            "expected_scope must be "
            f"{REAL_EVIDENCE_SCOPE} or {SYNTHETIC_EVIDENCE_SCOPE}"
        )
    expected_origin = EVIDENCE_ORIGIN_BY_SCOPE.get(expected_scope, "")
    _binding, expected_binding_canonical, binding_errors = (
        _validate_expected_binding(expected_binding)
    )

    historical = verify_historical_runtime_readiness(root, readiness_path)
    inventory = historical["unconfirmed_items"] + historical["blocking_items"]
    all_ids = [entry["item_id"] for entry in inventory]
    historical_sha = historical.get("sha256")
    pre_errors = now_errors + scope_errors + binding_errors + historical["errors"]
    if pre_errors or not historical.get("ok") or not isinstance(historical_sha, str):
        items, missing_items, closed_ids, unclosed_ids = _inventory_missing(
            inventory, "PRECONDITION_INVALID"
        )
        checks = {
            "historical_report_unchanged": bool(historical.get("ok")),
            "expected_scope_valid": not scope_errors,
            "expected_binding_valid": not binding_errors,
            "now_utc_valid": not now_errors,
        }
        return {
            "met": False,
            "status": STATUS_CLOSURE_INVALID,
            "historical_readiness_sha256": historical_sha,
            "hash_verified": False,
            "semantic_verified": False,
            "items": items,
            "missing_items": missing_items,
            "errors": _dedupe(pre_errors),
            "checks": checks,
            "closed_item_ids": closed_ids,
            "unclosed_item_ids": unclosed_ids,
        }

    verification_file = _resolve_path(
        root, verification_path, RUNTIME_VERIFICATION_REL
    )
    mapping_file = _resolve_path(root, mapping_path, RUNTIME_CLOSURE_MAPPING_REL)
    verification_present = verification_file.is_file()
    mapping_present = mapping_file.is_file()

    if not (verification_present and mapping_present):
        items, missing_items, closed_ids, unclosed_ids = _inventory_missing(
            inventory, "MISSING_RUNTIME_CLOSURE_EVIDENCE"
        )
        checks = {
            "historical_report_unchanged": True,
            "verification_file_present": verification_present,
            "mapping_file_present": mapping_present,
        }
        return {
            "met": False,
            "status": STATUS_MISSING_CLOSURE,
            "historical_readiness_sha256": historical_sha,
            "hash_verified": False,
            "semantic_verified": False,
            "items": items,
            "missing_items": missing_items,
            "errors": [],
            "checks": checks,
            "closed_item_ids": closed_ids,
            "unclosed_item_ids": unclosed_ids,
        }

    # Read both follow-up files independently. Hash and semantic validation are
    # tracked separately so callers can distinguish tampered evidence from
    # evidence whose declared hash matches but whose semantics are invalid.
    semantic_errors: list[str] = []
    hash_errors: list[str] = []
    verification_data, verification_read_error = _read_bytes(
        verification_file, "verification"
    )
    mapping_data, mapping_read_error = _read_bytes(mapping_file, "closure_mapping")
    verification_sha: str | None = None
    mapping_sha: str | None = None
    verification_obj: dict[str, Any] | None = None
    mapping_obj: dict[str, Any] | None = None
    if verification_read_error:
        semantic_errors.append(verification_read_error)
        hash_errors.append(verification_read_error)
    elif verification_data is not None:
        verification_sha = _sha256_bytes(verification_data)
        verification_obj, parse_error = _parse_json_object(
            verification_data, "verification"
        )
        if parse_error:
            semantic_errors.append(parse_error)
    if mapping_read_error:
        semantic_errors.append(mapping_read_error)
        hash_errors.append(mapping_read_error)
    elif mapping_data is not None:
        mapping_sha = _sha256_bytes(mapping_data)
        mapping_obj, parse_error = _parse_json_object(mapping_data, "closure_mapping")
        if parse_error:
            semantic_errors.append(parse_error)

    verification_header_errors: list[str] = []
    mapping_header_errors: list[str] = []
    if verification_obj is not None:
        verification_header_errors = _validate_verification_header(
            verification_obj, expected_scope, historical_sha
        )
    if mapping_obj is not None:
        mapping_header_errors = _validate_mapping_header(
            mapping_obj, expected_scope, historical_sha, verification_sha
        )

    verification_historical_link_ok = (
        verification_obj is not None
        and verification_obj.get("historical_readiness_sha256") == historical_sha
    )
    mapping_historical_link_ok = (
        mapping_obj is not None
        and mapping_obj.get("historical_readiness_sha256") == historical_sha
    )
    mapping_verification_link_ok = (
        mapping_obj is not None
        and verification_sha is not None
        and mapping_obj.get("verification_sha256") == verification_sha
    )
    if verification_obj is not None and not verification_historical_link_ok:
        hash_errors.append("verification historical_readiness_sha256 hash link mismatch")
    if mapping_obj is not None and not mapping_historical_link_ok:
        hash_errors.append("closure_mapping historical_readiness_sha256 hash link mismatch")
    if mapping_obj is not None and not mapping_verification_link_ok:
        hash_errors.append("closure_mapping verification_sha256 hash link mismatch")

    verification_raw_items = (
        verification_obj.get("items")
        if verification_obj is not None
        and isinstance(verification_obj.get("items"), list)
        else []
    )
    mapping_raw_items = (
        mapping_obj.get("items")
        if mapping_obj is not None and isinstance(mapping_obj.get("items"), list)
        else []
    )

    verification_item_set_errors: list[str] = []
    mapping_item_set_errors: list[str] = []
    verification_by_id: dict[str, dict[str, Any]] = {}
    mapping_by_id: dict[str, dict[str, Any]] = {}
    verification_counts: dict[str, int] = {}
    mapping_counts: dict[str, int] = {}
    if verification_obj is not None:
        if not isinstance(verification_obj.get("items"), list):
            verification_item_set_errors.append("verification.items missing/not list")
        for index, raw in enumerate(verification_raw_items):
            if not isinstance(raw, dict):
                verification_item_set_errors.append(
                    f"verification_item_not_object:{index}"
                )
                continue
            item_id = raw.get("item_id")
            if not _is_nonempty_str(item_id):
                verification_item_set_errors.append(
                    f"verification_item_id_invalid:{index}"
                )
                continue
            if item_id not in HISTORICAL_ITEM_KINDS:
                verification_item_set_errors.append(
                    f"verification_item_unknown:{item_id}"
                )
                continue
            verification_counts[item_id] = verification_counts.get(item_id, 0) + 1
            verification_by_id.setdefault(item_id, raw)
        for item_id in all_ids:
            if item_id not in verification_by_id:
                verification_item_set_errors.append(
                    f"verification_item_missing:{item_id}"
                )
        for item_id, count in sorted(verification_counts.items()):
            if count > 1:
                verification_item_set_errors.append(
                    f"verification_item_duplicate:{item_id}"
                )
    if mapping_obj is not None:
        if not isinstance(mapping_obj.get("items"), list):
            mapping_item_set_errors.append("closure_mapping.items missing/not list")
        for index, raw in enumerate(mapping_raw_items):
            if not isinstance(raw, dict):
                mapping_item_set_errors.append(f"mapping_item_not_object:{index}")
                continue
            item_id = raw.get("item_id")
            if not _is_nonempty_str(item_id):
                mapping_item_set_errors.append(f"mapping_item_id_invalid:{index}")
                continue
            if item_id not in HISTORICAL_ITEM_KINDS:
                mapping_item_set_errors.append(f"mapping_item_unknown:{item_id}")
                continue
            mapping_counts[item_id] = mapping_counts.get(item_id, 0) + 1
            mapping_by_id.setdefault(item_id, raw)
        for item_id in all_ids:
            if item_id not in mapping_by_id:
                mapping_item_set_errors.append(f"mapping_item_missing:{item_id}")
        for item_id, count in sorted(mapping_counts.items()):
            if count > 1:
                mapping_item_set_errors.append(f"mapping_item_duplicate:{item_id}")

    semantic_errors.extend(verification_header_errors)
    semantic_errors.extend(mapping_header_errors)
    semantic_errors.extend(verification_item_set_errors)
    semantic_errors.extend(mapping_item_set_errors)
    if verification_obj is None:
        semantic_errors.append("verification_report_unavailable")
    if mapping_obj is None:
        semantic_errors.append("closure_mapping_unavailable")

    item_results: list[dict[str, Any]] = []
    closed_item_ids: list[str] = []
    receipt_hash_errors_total: list[str] = []
    mapping_receipt_link_errors_total: list[str] = []
    mapping_links_all_ok = True
    verification_semantic_errors_total: list[str] = []
    mapping_semantic_errors_total: list[str] = []
    receipt_semantic_errors_total: list[str] = []

    verification_semantics_ok = verification_obj is not None and not verification_header_errors and not verification_item_set_errors
    mapping_semantics_ok = mapping_obj is not None and not mapping_header_errors and not mapping_item_set_errors
    if not verification_semantics_ok:
        verification_semantic_errors_total.append("verification semantics invalid")
    if not mapping_semantics_ok:
        mapping_semantic_errors_total.append("closure_mapping semantics invalid")

    global_closure_gate = (
        verification_semantics_ok
        and mapping_semantics_ok
        and verification_historical_link_ok
        and mapping_historical_link_ok
        and mapping_verification_link_ok
        and verification_sha is not None
        and mapping_sha is not None
    )

    for item_id, item_kind in HISTORICAL_ITEM_SPECS:
        item_errors: list[str] = []
        item_hash_errors: list[str] = []
        item_semantic_errors: list[str] = []
        ver_item = verification_by_id.get(item_id)
        map_entry = mapping_by_id.get(item_id)
        ver_count = verification_counts.get(item_id, 0)
        map_count = mapping_counts.get(item_id, 0)

        if ver_item is None:
            item_errors.append(f"verification_item_missing:{item_id}")
        elif ver_count > 1:
            item_errors.append(f"verification_item_duplicate:{item_id}")
        if map_entry is None:
            item_errors.append(f"mapping_item_missing:{item_id}")
        elif map_count > 1:
            item_errors.append(f"mapping_item_duplicate:{item_id}")

        verification_item_semantic_errors: list[str] = []
        receipt_hash_ok = False
        receipt_semantic_ok = False
        mapping_hash_ok = False
        declared_sha: Any = None
        receipt_path_text: Any = None
        receipt_obj: dict[str, Any] | None = None
        if isinstance(ver_item, dict):
            verification_item_semantic_errors = _validate_verification_item(
                ver_item,
                item_kind,
                expected_scope,
                expected_origin,
                expected_binding_canonical,
                now,
            )
            declared_sha = ver_item.get("evidence_sha256")
            receipt_path_text = ver_item.get("evidence_path")
            resolved_receipt, path_error = _safe_relative_file(
                root, receipt_path_text
            )
            if path_error:
                item_errors.append(path_error)
            if not _is_hex64(declared_sha):
                item_hash_errors.append("evidence_sha256 invalid")
            if resolved_receipt is not None:
                receipt_data, receipt_read_error = _read_bytes(
                    resolved_receipt, f"receipt:{item_id}"
                )
                if receipt_read_error:
                    item_hash_errors.append(receipt_read_error)
                    item_errors.append(receipt_read_error)
                elif receipt_data is not None:
                    actual_receipt_sha = _sha256_bytes(receipt_data)
                    if _is_hex64(declared_sha) and actual_receipt_sha == declared_sha:
                        receipt_hash_ok = True
                    else:
                        item_hash_errors.append(
                            "receipt evidence_sha256 mismatch"
                        )
                    receipt_obj, receipt_parse_error = _parse_json_object(
                        receipt_data, f"receipt:{item_id}"
                    )
                    if receipt_parse_error:
                        item_errors.append(receipt_parse_error)
                    elif receipt_obj is not None:
                        receipt_errors = _validate_receipt_semantics(
                            receipt_obj,
                            item_id,
                            expected_scope,
                            expected_origin,
                            expected_binding_canonical,
                            now,
                        )
                        receipt_semantic_ok = not receipt_errors
                        for err in receipt_errors:
                            item_errors.append(f"receipt: {err}")
                        match_errors = _receipt_match_errors(ver_item, receipt_obj)
                        for err in match_errors:
                            item_errors.append(err)
        receipt_semantic_verified = bool(receipt_obj is not None and receipt_semantic_ok)

        mapping_item_errors: list[str] = []
        if isinstance(map_entry, dict):
            mapping_item_errors = _validate_mapping_item(map_entry, item_kind)
            if ver_item is not None and isinstance(ver_item, dict):
                if map_entry.get("verification_result") != ver_item.get(
                    "verification_result"
                ):
                    mapping_item_errors.append(
                        "closure_mapping verification_result does not match "
                        "verification item"
                    )
                map_sha = map_entry.get("verification_evidence_sha256")
                if _is_hex64(map_sha) and _is_hex64(declared_sha) and map_sha == declared_sha:
                    mapping_hash_ok = True
                else:
                    mapping_hash_ok = False
                    if _is_hex64(map_sha) or _is_hex64(declared_sha):
                        mapping_item_errors.append(
                            "closure_mapping verification_evidence_sha256 does "
                            "not match receipt evidence_sha256"
                        )
                        item_hash_errors.append(
                            "closure_mapping verification_evidence_sha256 mismatch"
                        )

        semantic_item_errors = (
            verification_item_semantic_errors + item_errors + mapping_item_errors
        )
        item_semantic_errors.extend(semantic_item_errors)
        item_errors = _dedupe(item_errors + mapping_item_errors)
        if not receipt_semantic_verified:
            item_errors.append("receipt semantics not verified")
        # Keep the receipt and verification-record semantic streams separate.
        receipt_semantic_errors_total.extend(
            [
                err
                for err in item_errors
                if err.startswith("receipt:")
                or err.startswith("receipt field mismatch")
                or err.startswith("receipt semantics")
            ]
        )
        verification_semantic_errors_total.extend(verification_item_semantic_errors)
        mapping_semantic_errors_total.extend(mapping_item_errors)
        receipt_hash_errors_total.extend(item_hash_errors)
        if not mapping_hash_ok:
            mapping_links_all_ok = False
        if ver_item is not None and isinstance(ver_item, dict) and map_entry is not None and isinstance(map_entry, dict):
            if not mapping_hash_ok:
                mapping_receipt_link_errors_total.append(
                    f"mapping_receipt_link_invalid:{item_id}"
                )

        item_closed = bool(
            global_closure_gate
            and not item_errors
            and not verification_item_semantic_errors
            and not mapping_item_errors
            and receipt_hash_ok
            and receipt_semantic_verified
            and mapping_hash_ok
        )
        if item_closed:
            closed_item_ids.append(item_id)

        item_results.append(
            {
                "item_id": item_id,
                "item_kind": item_kind,
                "closed": item_closed,
                "closure_status": map_entry.get("closure_status")
                if isinstance(map_entry, dict)
                else None,
                "verification_result": ver_item.get("verification_result")
                if isinstance(ver_item, dict)
                else None,
                "approval_status": ver_item.get("approval_status")
                if isinstance(ver_item, dict)
                else None,
                "approval_id": ver_item.get("approval_id")
                if isinstance(ver_item, dict)
                else None,
                "evidence_path": receipt_path_text,
                "evidence_sha256": declared_sha,
                "receipt_hash_verified": receipt_hash_ok,
                "receipt_semantic_verified": receipt_semantic_verified,
                "errors": _dedupe(item_errors + verification_item_semantic_errors + mapping_item_errors),
            }
        )

    semantic_errors.extend(verification_semantic_errors_total)
    semantic_errors.extend(mapping_semantic_errors_total)
    semantic_errors.extend(receipt_semantic_errors_total)
    for entry in item_results:
        semantic_errors.extend(entry["errors"])
    if not verification_semantics_ok:
        semantic_errors.append("verification_semantically_invalid")
    if not mapping_semantics_ok:
        semantic_errors.append("closure_mapping_semantically_invalid")

    receipt_hashes_valid = (
        verification_obj is not None
        and not verification_item_set_errors
        and all(
            entry["receipt_hash_verified"] for entry in item_results
        )
    )
    mapping_receipt_links_valid = bool(
        mapping_obj is not None
        and not mapping_item_set_errors
        and mapping_links_all_ok
    )

    hash_verified = bool(
        historical.get("ok")
        and verification_obj is not None
        and mapping_obj is not None
        and verification_sha is not None
        and mapping_sha is not None
        and verification_historical_link_ok
        and mapping_historical_link_ok
        and mapping_verification_link_ok
        and receipt_hashes_valid
        and mapping_receipt_links_valid
        and not verification_item_set_errors
        and not mapping_item_set_errors
        and not [
            error
            for error in semantic_errors
            if "invalid JSON" in error or "unreadable" in error or "not valid UTF-8" in error
        ]
    )
    semantic_verified = bool(
        historical.get("ok")
        and verification_obj is not None
        and mapping_obj is not None
        and not semantic_errors
        and not verification_header_errors
        and not mapping_header_errors
    )
    all_closed = len(closed_item_ids) == len(all_ids) and len(all_ids) == len(
        HISTORICAL_ITEM_SPECS
    )
    checks = {
        "historical_report_unchanged": bool(historical.get("ok")),
        "verification_file_present": verification_present,
        "mapping_file_present": mapping_present,
        "verification_json_valid": verification_obj is not None,
        "mapping_json_valid": mapping_obj is not None,
        "verification_historical_sha_matches": verification_historical_link_ok,
        "mapping_historical_sha_matches": mapping_historical_link_ok,
        "mapping_verification_sha_matches": mapping_verification_link_ok,
        "verification_item_set_valid": not verification_item_set_errors,
        "mapping_item_set_valid": not mapping_item_set_errors,
        "receipt_hashes_valid": receipt_hashes_valid,
        "mapping_receipt_hash_links_valid": mapping_receipt_links_valid,
        "verification_semantics_valid": verification_semantics_ok
        and not verification_semantic_errors_total,
        "mapping_semantics_valid": mapping_semantics_ok
        and not mapping_semantic_errors_total,
        "receipt_semantics_valid": not receipt_semantic_errors_total,
        "all_historical_items_closed": all_closed,
        "hash_verified": hash_verified,
        "semantic_verified": semantic_verified,
    }
    errors = _dedupe(semantic_errors + hash_errors + [
        error for entry in item_results for error in entry["errors"]
    ])
    missing_items = [
        {
            "item_id": entry["item_id"],
            "item_kind": entry["item_kind"],
            "reason": " | ".join(entry["errors"]) or "UNCLOSED",
        }
        for entry in item_results
        if not entry["closed"]
    ]
    unclosed_item_ids = [entry["item_id"] for entry in item_results if not entry["closed"]]
    met = bool(
        historical.get("ok")
        and hash_verified
        and semantic_verified
        and all_closed
        and not errors
    )
    return {
        "met": met,
        "status": STATUS_CLOSURE_VERIFIED if met else STATUS_CLOSURE_INVALID,
        "historical_readiness_sha256": historical_sha,
        "hash_verified": hash_verified,
        "semantic_verified": semantic_verified,
        "items": item_results,
        "missing_items": missing_items,
        "errors": errors,
        "checks": checks,
        "closed_item_ids": closed_item_ids,
        "unclosed_item_ids": unclosed_item_ids,
    }
