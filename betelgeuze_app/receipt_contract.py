"""Semantic validation for completed run receipts.

``betelgeuze_app.contracts.RunReceipt`` owns the structural wire contract and
must continue to accept every payload allowed by
``docs/refactoring/contracts/run-receipt.schema.json``.  This module is an
additive semantic profile: it checks the meaning of a receipt after that
structural validation without changing the schema version or the historical
receipt class.

The profile is intentionally dependency-free and does not read artifacts from
disk.  Artifact existence, size, and digest verification remain the
responsibility of the artifact owner.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from .contracts import RunReceipt


SEMANTIC_PROFILE_VERSION = "betelgeuze.run_receipt.semantics/1.0.0"

# Terminal states understood by the phase-2.2 semantic profile.  A finished
# receipt must not use an in-flight request state (for example "pending" or
# "running").
ALLOWED_STATUSES = frozenset({"succeeded", "failed", "cancelled", "blocked"})
NON_TERMINAL_STATUSES = frozenset({"pending", "queued", "running"})
STATUSES_REQUIRING_ERROR = frozenset({"failed", "cancelled"})
SUCCEEDED_STATUS = "succeeded"


class ReceiptContractError(ValueError):
    """A receipt passed structural validation but violated the semantic profile."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


def _parse_aware_timestamp(value: str, field_name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ReceiptContractError(
            "invalid_timestamp",
            f"{field_name} must be a non-empty ISO-8601 timestamp",
        )
    candidate = value.strip()
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ReceiptContractError(
            "invalid_timestamp",
            f"{field_name} must be a valid ISO-8601 timestamp: {value!r}",
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ReceiptContractError(
            "timezone_required",
            f"{field_name} must include an explicit UTC offset or Z suffix",
        )
    return parsed


def _validate_error(receipt: RunReceipt) -> None:
    error = receipt.error
    if receipt.status == SUCCEEDED_STATUS:
        if error is not None:
            raise ReceiptContractError(
                "success_with_error",
                "a succeeded receipt must not carry an error",
            )
        return

    if receipt.status in STATUSES_REQUIRING_ERROR and error is None:
        raise ReceiptContractError(
            "error_required",
            f"a {receipt.status!r} receipt must carry an error",
        )
    if error is None:
        return
    if not isinstance(error, Mapping) or not error:
        raise ReceiptContractError(
            "invalid_error",
            "error must be a non-empty mapping when present",
        )
    if "code" in error:
        code = error["code"]
        if not isinstance(code, str) or not code.strip():
            raise ReceiptContractError(
                "invalid_error_code",
                "error.code must be a non-empty string when present",
            )


def _validate_artifacts(receipt: RunReceipt) -> None:
    seen_paths: set[str] = set()
    for index, artifact in enumerate(receipt.artifacts):
        path = artifact["path"]
        if path in seen_paths:
            raise ReceiptContractError(
                "duplicate_artifact_path",
                f"artifacts[{index}].path duplicates an earlier artifact path: {path!r}",
            )
        seen_paths.add(path)


def validate_run_receipt(
    receipt: RunReceipt | Mapping[str, Any],
    *,
    allow_unknown_status: bool = False,
) -> RunReceipt:
    """Validate a receipt and return the validated :class:`RunReceipt`.

    ``RunReceipt`` remains the structural owner.  A mapping is first passed
    through ``RunReceipt.from_dict`` so schema shape, required keys, and basic
    artifact types keep exactly their existing behavior.  This function then
    applies the semantic profile:

    * status must be a known terminal status; known in-flight statuses are
      rejected even in compatibility mode;
    * timestamps must be timezone-aware ISO-8601 and ordered;
    * succeeded forbids an error; failed and cancelled require one; blocked may
      omit an error (preserving the historical structurally valid fixture);
    * duplicate artifact paths are rejected;
    * failed and cancelled receipts may contain partial artifacts.

    ``allow_unknown_status=True`` is a compatibility escape hatch for
    historical/future owner-defined status strings allowed by wire schema
    1.0.0.  It still checks timestamps, artifacts, and present error objects,
    but leaves status/error coupling unclassified.
    """

    if isinstance(receipt, RunReceipt):
        try:
            # Re-run the structural owner against the original field values.
            # Do not call receipt.to_dict() first: its dict(item) conversion
            # would turn a mutated artifact item such as a list of key/value
            # pairs back into a mapping and hide an invalid original type.
            RunReceipt.from_dict(
                {
                    "schema_version": receipt.schema_version,
                    "run_id": receipt.run_id,
                    "request_id": receipt.request_id,
                    "capability_key": receipt.capability_key,
                    "status": receipt.status,
                    "started_at": receipt.started_at,
                    "finished_at": receipt.finished_at,
                    "code_revision": receipt.code_revision,
                    "artifacts": list(receipt.artifacts),
                    "error": receipt.error,
                }
            )
        except (TypeError, ValueError) as exc:
            raise ReceiptContractError(
                "invalid_receipt_structure",
                str(exc),
            ) from exc
        validated = receipt
    elif isinstance(receipt, Mapping):
        try:
            validated = RunReceipt.from_dict(receipt)
        except ValueError as exc:
            raise ReceiptContractError(
                "invalid_receipt_structure",
                str(exc),
            ) from exc
    else:
        raise ReceiptContractError(
            "invalid_receipt",
            "receipt must be a RunReceipt or a mapping",
        )

    if validated.status in NON_TERMINAL_STATUSES:
        raise ReceiptContractError(
            "non_terminal_status",
            f"receipt status must be terminal: {validated.status!r}",
        )
    if validated.status not in ALLOWED_STATUSES:
        if not allow_unknown_status:
            raise ReceiptContractError(
                "unknown_status",
                f"unsupported receipt status: {validated.status!r}",
            )
    _validate_error(validated)

    started_at = _parse_aware_timestamp(validated.started_at, "started_at")
    finished_at = _parse_aware_timestamp(validated.finished_at, "finished_at")
    if finished_at < started_at:
        raise ReceiptContractError(
            "timestamp_order",
            "finished_at must be greater than or equal to started_at",
        )

    _validate_artifacts(validated)
    return validated


__all__ = [
    "ALLOWED_STATUSES",
    "NON_TERMINAL_STATUSES",
    "ReceiptContractError",
    "SEMANTIC_PROFILE_VERSION",
    "STATUSES_REQUIRING_ERROR",
    "SUCCEEDED_STATUS",
    "validate_run_receipt",
]
