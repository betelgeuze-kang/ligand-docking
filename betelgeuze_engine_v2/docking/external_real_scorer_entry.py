"""R7-SF Wave 5: real scorer execution entry point (SF-1, HOLD).

This module is the single reviewed seam between a signed SF-1 execution
approval and one bounded real-scorer run.  It is deliberately fail-closed:

* the approval artifact is verified before any scorer seam is resolved, so a
  missing, malformed, expired, or mismatched approval can never reach a scorer;
* the default scorer factory never imports or calls the native extension: it
  returns a callable that raises :class:`RealScorerCallBlockedError`;
* every call is reserved in the persistent ledger *before* the scorer seam is
  invoked, so a crash or restart can never repeat a call;
* the run is bounded by ``max_calls == 4`` and a 300 second wall-clock budget,
  measured through injectable hooks, and by two distinct 4 GiB limits that
  are not the same metric: the default :class:`ProcessResourceMonitor` observes
  the parent process's peak RSS, while each supervised worker call receives a
  child virtual address-space cap (``RLIMIT_AS``) from the scorer adapter.

No production path imports this module, and the module has no import-time side
effects.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import resource
import struct
import sys
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence, runtime_checkable

from .external_pose_adapter import ExternalPoseInput
from .external_real_scorer_inputs import (
    PreparedCandidateScoringInput,
    PreparedTargetScoringInputs,
    RealScorerInputError,
    ScorerIdentityPin,
    prepare_candidate_scoring_inputs,
)
from .external_scoring_batch import (
    ExternalScoringBatchInput,
    build_external_scoring_batch,
)
from .external_scoring_context import ExternalScoringContext
from .external_scoring_runner import (
    APPROVAL_BINDING_STORE_KIND_MISMATCH,
    APPROVAL_BINDING_STORE_MISMATCH,
    APPROVAL_BINDING_STORE_MISSING,
    APPROVAL_CONTRACT,
    APPROVAL_LEDGER_MISMATCH,
    APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
    APPROVAL_REQUIRED,
    CALL_CANCELLED,
    FAILED_CALL,
    FAILED_PRE_CALL,
    SF1C_APPROVAL_BINDING_STORE_KINDS,
    PersistentScoringCallLedger,
    ScoringCallCancelled,
    ScoringRunApproval,
    ScoringRunnerError,
    approval_binding_store_kind as ledger_binding_store_kind,
    approval_ledger_root_sha256,
    candidate_set_sha256,
    check_approval_ledger_binding,
    initialize_approval_binding_store,
    verify_approval_binding_store_identity,
    verify_scoring_run_approval,
)
from .external_real_scorer_adapter import (
    SCORER_KIND_REAL,
    SF1_MAX_ADDRESS_SPACE_BYTES,
    RealScorerCallBlockedError,
    RealScorerSupervisorError,
    build_production_scorer_factory,
    verify_score_terms_binding,
)

__all__ = [
    "SF1_ENTRY_CONTRACT",
    "SF1_EXECUTION_APPROVAL_CONTRACT",
    "SF1_REQUEST_PACKAGE_CONTRACT",
    "SF1_EXECUTION_COMMAND_CONTRACT",
    "SF1_SCORING_REQUEST_CONTRACT",
    "SF1_SCORE_RESULT_CONTRACT",
    "SF1_RESULT_CONTRACT",
    "SF1_CALL_ACCOUNTING_CONTRACT",
    "SF1_MAX_CALL_WALL_SECONDS",
    "SF1_CALL_ACCOUNTING_KEYS",
    "SF1_SCOPE",
    "SF1_MAX_CALLS",
    "SF1_MAX_WALL_SECONDS",
    "SF1_MAX_RSS_BYTES",
    "SF1_MAX_OBSERVED_RSS_BYTES",
    "SF1_MAX_ADDRESS_SPACE_BYTES",
    "SF1_ERROR_MESSAGE_MAX_LENGTH",
    "ENTRY_CODE_PATH",
    "Sf1ApprovalError",
    "ApprovalMissingError",
    "ApprovalMismatchError",
    "Sf1ResourceLimitError",
    "Sf1ContextError",
    "Sf1LedgerError",
    "Sf1ScorerError",
    "ScoreResult",
    "Sf1ScoringRequest",
    "Sf1ExecutionApproval",
    "Sf1ScoredRow",
    "Sf1ScoringRunResult",
    "ScorerIdentityVerification",
    "ResourceSnapshot",
    "ResourceMonitor",
    "ProcessResourceMonitor",
    "entry_module_source_sha256",
    "verify_scorer_identity",
    "sf1c_execution_command",
    "sf1c_command_sha256",
    "sf1c_request_package_sha256",
    "sf1c_execution_command_sha256",
    "verify_execution_approval",
    "verify_sf1_result_payload",
    "run_approved_sf1_scoring",
]

SF1_ENTRY_CONTRACT = "r7-sf1-real-scorer-entry/1.0.0"
SF1_EXECUTION_APPROVAL_CONTRACT = "r7-sf1-execution-approval/1.0.0"
SF1_REQUEST_PACKAGE_CONTRACT = "r7-sf1c-request-package/1.0.0"
SF1_EXECUTION_COMMAND_CONTRACT = "r7-sf1c-execution-command/1.0.0"
SF1_REQUEST_PACKAGE_DIGEST_DOMAIN = "betelgeuze.r7_sf1c_request_package/1.0.0"
SF1_EXECUTION_COMMAND_DIGEST_DOMAIN = "betelgeuze.r7_sf1c_execution_command/1.0.0"
SF1_SCORING_REQUEST_CONTRACT = "r7-sf1-scoring-request/1.0.0"
SF1_SCORE_RESULT_CONTRACT = "r7-sf1-score-result/1.1.0"
SF1_RESULT_CONTRACT = "r7-sf1-scoring-run-result/1.1.0"
SF1_CALL_ACCOUNTING_CONTRACT = "r7-sf1-call-accounting/1.0.0"
SF1_SCOPE = "SF-1"
SF1_MAX_CALLS = 4
SF1_MAX_WALL_SECONDS = 300.0
SF1_MAX_CALL_WALL_SECONDS = 60.0
#: Legacy name used by the Wave 5 entry contract.  It is the limit compared
#: against the entry monitor's observed peak RSS, not the RLIMIT_AS cap.
SF1_MAX_OBSERVED_RSS_BYTES = 4 * 1024 ** 3
SF1_MAX_RSS_BYTES = SF1_MAX_OBSERVED_RSS_BYTES
#: Virtual address-space cap (RLIMIT_AS) passed to the supervised child.  The
#: same numeric value is intentionally retained for both independent limits.
# SF1_MAX_ADDRESS_SPACE_BYTES is imported from external_real_scorer_adapter.
SF1_ERROR_MESSAGE_MAX_LENGTH = 500
SF1_APPROVAL_DIGEST_DOMAIN = "betelgeuze.r7_sf1_execution_approval/1.0.0"
SF1_RESULT_DIGEST_DOMAIN = "betelgeuze.r7_sf1_scoring_run_result/1.0.0"

SF1_CALL_ACCOUNTING_KEYS = (
    "calls_reserved",
    "calls_started",
    "calls_completed",
    "calls_failed",
    "calls_cancelled",
    "calls_not_run",
    "calls_budget_consumed",
    "real_scorer_calls",
    "native_evaluator_calls_before",
    "native_evaluator_calls_after",
    "calls_pre_call_blocked",
    "calls_contract_violations",
)

REAL_SCORER_CALL_BLOCKED = "REAL_SCORER_CALL_BLOCKED"

ENTRY_CODE_PATH = Path(__file__).resolve()

_SHA256_RE_CHARS = frozenset("0123456789abcdef")

_APPROVAL_MISMATCH_CODES = frozenset(
    {
        "APPROVAL_INVALID",
        "APPROVAL_MISMATCH",
        "APPROVAL_REUSED",
        "APPROVAL_MAX_CALLS_INVALID",
        "APPROVAL_CANDIDATE_SET_MISMATCH",
        "APPROVAL_BINDING_MISMATCH",
        "APPROVAL_TARGET_MISMATCH",
        "APPROVAL_CONTEXT_MISMATCH",
        "APPROVAL_EXPIRED",
        "APPROVAL_NOT_YET_VALID",
        "APPROVAL_SCOPE_MISMATCH",
        "APPROVAL_BACKEND_MISMATCH",
        "APPROVAL_SOURCE_MISMATCH",
        "APPROVAL_CONFIG_MISMATCH",
        "APPROVAL_DIGEST_MISMATCH",
        "APPROVAL_LEDGER_MISMATCH",
        "APPROVAL_LEDGER_ROOT_REQUIRED",
        "APPROVAL_BINDING_STORE_MISMATCH",
        "APPROVAL_BINDING_STORE_MISSING",
        "APPROVAL_BINDING_STORE_KIND_MISMATCH",
        "APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED",
        "APPROVAL_COMMAND_MISMATCH",
        "APPROVAL_REQUEST_PACKAGE_MISMATCH",
        "SELECTION_MISMATCH",
        "CANDIDATE_SET_MISMATCH",
        "CODE_MISMATCH",
        "SCORER_IDENTITY_MISMATCH",
        "SCORER_IDENTITY_UNAVAILABLE",
        "SCORER_IDENTITY_UNKNOWN",
    }
)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class Sf1EntryError(ValueError):
    """Base class for fail-closed SF-1 entry errors."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class Sf1ApprovalError(Sf1EntryError):
    """The execution approval is absent, malformed, or not for this run."""


class ApprovalMissingError(Sf1ApprovalError):
    """No execution approval artifact was supplied."""

    def __init__(self, message: str = "an SF-1 execution approval artifact is required") -> None:
        super().__init__("APPROVAL_MISSING", message)


class ApprovalMismatchError(Sf1ApprovalError):
    """The approval artifact is malformed or does not bind this run."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        if code is None:
            code = (
                message if message in _APPROVAL_MISMATCH_CODES else "APPROVAL_INVALID"
            )
        super().__init__(code, message)


class Sf1ResourceLimitError(Sf1EntryError):
    """A hard resource budget (wall clock or RSS) was exceeded."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        wall_seconds: float,
        rss_bytes: int,
        completed_rows: tuple["Sf1ScoredRow", ...] = (),
        attempted: int = 0,
    ) -> None:
        super().__init__(code, message)
        self.wall_seconds = wall_seconds
        self.rss_bytes = rss_bytes
        self.completed_rows = completed_rows
        self.attempted = attempted
        self.real_scorer_called = 0


class Sf1ContextError(Sf1EntryError):
    """A deterministic target/context/candidate preparation invariant failed."""


class Sf1LedgerError(Sf1EntryError):
    """The persistent call ledger rejected a state transition."""


class Sf1ScorerError(Sf1EntryError):
    """The scorer seam violated the ScoreResult contract."""


# ---------------------------------------------------------------------------
# Hashing / validation helpers
# ---------------------------------------------------------------------------


def _canonical_json(payload: object) -> bytes:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def _digest(payload: object, *, domain: str | None = None) -> str:
    hasher = hashlib.sha256()
    if domain is not None:
        hasher.update(domain.encode("utf-8"))
        hasher.update(b"\x00")
    hasher.update(_canonical_json(payload))
    return hasher.hexdigest()


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in _SHA256_RE_CHARS for ch in value)
    )


def _require_sha256(value: object, *, name: str, error: type[Exception]) -> str:
    if not _is_sha256(value):
        raise error(f"{name} must be a lowercase sha256 hex digest")
    return value


def _require_token(value: object, *, name: str, error: type[Exception]) -> str:
    if (
        not isinstance(value, str)
        or not value
        or any(ch.isspace() for ch in value)
    ):
        raise error(f"{name} must be a non-empty token without whitespace")
    return value


def _require_text(value: object, *, name: str, error: type[Exception]) -> str:
    if not isinstance(value, str) or not value.strip():
        raise error(f"{name} must be a non-empty string")
    return value


# ---------------------------------------------------------------------------
# Entry source identity
# ---------------------------------------------------------------------------


def entry_module_source_sha256(path: str | os.PathLike[str] | None = None) -> str:
    """Return the sha256 of the entry module source that is executing.

    The approval's ``code_sha256`` must equal this value, so an approval binds
    exactly the reviewed entry source.  Hashing never imports anything.
    """

    target = ENTRY_CODE_PATH if path is None else Path(path)
    try:
        data = target.read_bytes()
    except OSError as exc:
        raise Sf1ContextError(
            "CODE_MISMATCH",
            f"entry source is unreadable: {exc}",
        ) from exc
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Resource measurement hooks
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ResourceSnapshot:
    wall_seconds: float
    rss_bytes: int

    def __post_init__(self) -> None:
        if (
            not isinstance(self.wall_seconds, (int, float))
            or isinstance(self.wall_seconds, bool)
            or not math.isfinite(float(self.wall_seconds))
            or self.wall_seconds < 0
        ):
            raise ValueError("wall_seconds must be a finite non-negative number")
        if (
            not isinstance(self.rss_bytes, int)
            or isinstance(self.rss_bytes, bool)
            or self.rss_bytes < 0
        ):
            raise ValueError("rss_bytes must be a non-negative integer")

    def to_dict(self) -> dict[str, Any]:
        return {
            "wall_seconds": float(self.wall_seconds),
            "rss_bytes": int(self.rss_bytes),
        }


@runtime_checkable
class ResourceMonitor(Protocol):
    """Injectable resource measurement hook used by the entry point."""

    def start(self) -> None: ...

    def snapshot(self) -> ResourceSnapshot: ...

    def stop(self) -> None: ...


def _current_rss_bytes() -> int:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    peak = int(usage.ru_maxrss)
    # Linux reports kilobytes, macOS reports bytes.
    if sys.platform == "darwin":
        return max(peak, 0)
    return max(peak * 1024, 0)


class ProcessResourceMonitor:
    """Default monitor: wall clock plus observed parent peak RSS.

    ``ru_maxrss`` is sampled for ``RUSAGE_SELF`` (the entry process), so this is
    an observed host-process RSS measurement.  It is not the child worker's
    memory and it is not the virtual address-space cap (``RLIMIT_AS``) applied
    by the supervisor.  This monitor never calls a scorer.
    """

    def __init__(self) -> None:
        self._started_at: float | None = None
        self._started_rss = 0

    def start(self) -> None:
        self._started_at = time.monotonic()
        self._started_rss = _current_rss_bytes()

    def snapshot(self) -> ResourceSnapshot:
        if self._started_at is None:
            raise RuntimeError("resource monitor is not started")
        elapsed = max(time.monotonic() - self._started_at, 0.0)
        current = _current_rss_bytes()
        return ResourceSnapshot(
            wall_seconds=float(elapsed),
            rss_bytes=int(max(current, self._started_rss)),
        )

    def stop(self) -> None:
        self._started_at = None


# ---------------------------------------------------------------------------
# Scorer seam types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ScoreResult:
    """One scorer result with score, terms and provenance bindings.

    Wave 5 carried only ``score``.  Wave 6 keeps that attribute (so existing
    callers still work) and adds the immutable terms/provenance envelope.
    """

    score: float
    scoring_terms: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)
    proposal_fingerprint_sha256: str | None = None
    context_fingerprint_sha256: str | None = None
    config_fingerprint_sha256: str | None = None
    config_fingerprint_source: str | None = None
    backend_receipt: Mapping[str, Any] | None = None
    backend_receipt_sha256: str | None = None
    scorer_kind: str = "mock"
    native_called: bool = False
    return_value_digest: str | None = None
    native_effective_config_status: str = "NOT_VERIFIED"
    scorer_context_fingerprint_sha256: str | None = None
    authority_input_receipt_sha256: str | None = None
    native_effective_config_readback: str = "NOT_VERIFIED"
    contract: str = SF1_SCORE_RESULT_CONTRACT

    def __post_init__(self) -> None:
        value = self.score
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(float(value))
        ):
            raise Sf1ScorerError(
                "SCORER_CONTRACT_VIOLATION",
                "ScoreResult.score must be a finite number",
            )
        object.__setattr__(self, "score", float(value))
        if self.contract != SF1_SCORE_RESULT_CONTRACT:
            raise Sf1ScorerError(
                "SCORER_CONTRACT_VIOLATION", "ScoreResult contract is unknown"
            )
        if not isinstance(self.scoring_terms, Mapping):
            raise Sf1ScorerError(
                "SCORER_CONTRACT_VIOLATION", "scoring_terms must be a mapping"
            )
        if not isinstance(self.backend_receipt, Mapping) and self.backend_receipt is not None:
            raise Sf1ScorerError(
                "SCORER_CONTRACT_VIOLATION", "backend_receipt must be a mapping"
            )
        if not isinstance(self.native_called, bool):
            raise Sf1ScorerError(
                "SCORER_CONTRACT_VIOLATION", "native_called must be a boolean"
            )
        if self.native_effective_config_status != "NOT_VERIFIED":
            raise Sf1ScorerError(
                "SCORER_CONTRACT_VIOLATION",
                "native effective config readback must remain NOT_VERIFIED",
            )
        if self.native_effective_config_readback != "NOT_VERIFIED":
            raise Sf1ScorerError(
                "SCORER_CONTRACT_VIOLATION",
                "native effective config readback must remain NOT_VERIFIED",
            )
        for name in (
            "scorer_context_fingerprint_sha256",
            "authority_input_receipt_sha256",
        ):
            value_sha = getattr(self, name)
            if value_sha is not None and not _is_sha256(value_sha):
                raise Sf1ScorerError(
                    "SCORER_CONTRACT_VIOLATION",
                    f"{name} must be a sha256 digest",
                )
        if self.return_value_digest is not None and not _is_sha256(
            self.return_value_digest
        ):
            raise Sf1ScorerError(
                "SCORER_CONTRACT_VIOLATION",
                "return_value_digest must be a sha256 digest",
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "score": self.score,
            "scoring_terms": dict(self.scoring_terms),
            "proposal_fingerprint_sha256": self.proposal_fingerprint_sha256,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "config_fingerprint_sha256": self.config_fingerprint_sha256,
            "scorer_context_fingerprint_sha256": self.scorer_context_fingerprint_sha256,
            "authority_input_receipt_sha256": self.authority_input_receipt_sha256,
            "native_effective_config_readback": self.native_effective_config_readback,
            "config_fingerprint_source": self.config_fingerprint_source,
            "backend_receipt": (
                dict(self.backend_receipt)
                if self.backend_receipt is not None
                else None
            ),
            "backend_receipt_sha256": self.backend_receipt_sha256,
            "scorer_kind": self.scorer_kind,
            "native_called": self.native_called,
            "return_value_digest": self.return_value_digest,
            "native_effective_config_status": self.native_effective_config_status,
        }


ScorerCallable = Callable[[object, ExternalScoringContext], ScoreResult]


# ---------------------------------------------------------------------------
# Scorer identity verification (static hashing only, no import/execution)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ScorerIdentityVerification:
    status: str
    pin_identity_sha256: str
    detail: str
    checks: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in {"VERIFIED", "MISMATCH", "UNAVAILABLE"}:
            raise ValueError("unknown scorer identity status")
        if not _is_sha256(self.pin_identity_sha256):
            raise ValueError("pin_identity_sha256 must be a sha256 digest")

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "pin_identity_sha256": self.pin_identity_sha256,
            "detail": self.detail,
            "checks": list(self.checks),
        }


def verify_scorer_identity(pin: object) -> ScorerIdentityVerification:
    """Hash pinned files and compare to the expected pins; never import.

    ``pin.verify()`` only reads file bytes and receipt mappings; it never
    imports the native extension or the scorer module.  A missing pinned file
    is ``UNAVAILABLE``; any content mismatch is ``MISMATCH``.
    """

    if not isinstance(pin, ScorerIdentityPin):
        raise TypeError("pin must be ScorerIdentityPin")
    try:
        pin.verify()
    except RealScorerInputError as exc:
        status = (
            "UNAVAILABLE"
            if exc.code == "REAL_SCORER_NATIVE_IDENTITY_UNAVAILABLE"
            else "MISMATCH"
        )
        return ScorerIdentityVerification(
            status=status,
            pin_identity_sha256=pin.identity_sha256,
            detail=f"{exc.code}: {exc.message}",
            checks=(
                "native_extension_file_sha256",
                "cargo_lock_file_sha256",
                "scorer_source_file_sha256",
                "backend_receipt_consistency",
            ),
        )
    except OSError as exc:  # pragma: no cover - defensive, verify wraps errors
        return ScorerIdentityVerification(
            status="UNAVAILABLE",
            pin_identity_sha256=pin.identity_sha256,
            detail=f"pinned file unreadable: {type(exc).__name__}: {exc}",
            checks=("pinned_files_readable",),
        )
    return ScorerIdentityVerification(
        status="VERIFIED",
        pin_identity_sha256=pin.identity_sha256,
        detail="all pinned files and the backend receipt match the expected pins",
        checks=(
            "native_extension_file_sha256",
            "cargo_lock_file_sha256",
            "scorer_source_file_sha256",
            "backend_receipt_consistency",
        ),
    )


# ---------------------------------------------------------------------------
# SF-1 scoring request
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Sf1ScoringRequest:
    """One SF-1 request: a prepared target, its 4 candidates, and selection facts."""

    prepared_target: PreparedTargetScoringInputs
    candidates: tuple[ExternalPoseInput, ...]
    selection_sha256: str
    selection_candidate_ids: tuple[str, ...]
    contract: str = SF1_SCORING_REQUEST_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != SF1_SCORING_REQUEST_CONTRACT:
            raise Sf1ContextError("INPUT_INVALID", "SF-1 request contract is unknown")
        if not isinstance(self.prepared_target, PreparedTargetScoringInputs):
            raise Sf1ContextError(
                "INPUT_INVALID", "prepared_target must be PreparedTargetScoringInputs"
            )
        candidates = tuple(self.candidates)
        if not candidates:
            raise Sf1ContextError("INPUT_INVALID", "request needs at least one candidate")
        for candidate in candidates:
            if not isinstance(candidate, ExternalPoseInput):
                raise Sf1ContextError(
                    "INPUT_INVALID", "candidates must be ExternalPoseInput objects"
                )
            if candidate.target_id != self.prepared_target.target_id:
                raise Sf1ContextError(
                    "TARGET_MISMATCH",
                    "candidate target does not match the prepared target",
                )
            if (
                candidate.context_fingerprint_sha256
                != self.prepared_target.context.fingerprint_sha256
            ):
                raise Sf1ContextError(
                    "CONTEXT_MISMATCH",
                    "candidate context fingerprint does not match the prepared context",
                )
        candidate_ids = [candidate.candidate_id for candidate in candidates]
        if len(set(candidate_ids)) != len(candidate_ids):
            raise Sf1ContextError("INPUT_INVALID", "candidate ids must be unique")
        selection_ids = tuple(self.selection_candidate_ids)
        if not selection_ids:
            raise Sf1ContextError(
                "INPUT_INVALID", "selection_candidate_ids must be non-empty"
            )
        if len(set(selection_ids)) != len(selection_ids):
            raise Sf1ContextError(
                "INPUT_INVALID", "selection_candidate_ids must be unique"
            )
        for candidate_id in selection_ids:
            _require_token(
                candidate_id, name="selection_candidate_id", error=Sf1ContextError
            )
        if len(selection_ids) != len(candidates):
            raise Sf1ContextError(
                "SELECTION_MISMATCH",
                "selection candidate count does not match the requested candidate set",
            )
        _require_sha256(
            self.selection_sha256, name="selection_sha256", error=Sf1ContextError
        )
        object.__setattr__(self, "candidates", candidates)
        object.__setattr__(self, "selection_candidate_ids", selection_ids)

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "prepared_target_identity_sha256": self.prepared_target.identity_sha256,
            "target_id": self.prepared_target.target_id,
            "context_fingerprint_sha256": (
                self.prepared_target.context.fingerprint_sha256
            ),
            "candidate_ids": [c.candidate_id for c in self.candidates],
            "selection_sha256": self.selection_sha256,
            "selection_candidate_ids": list(self.selection_candidate_ids),
        }


# ---------------------------------------------------------------------------
# SF-1 execution approval artifact
# ---------------------------------------------------------------------------


def _parse_utc(value: object, *, name: str) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise Sf1ApprovalError("APPROVAL_INVALID", f"{name} must be timezone-aware")
        parsed = value.astimezone(timezone.utc)
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise Sf1ApprovalError(
                "APPROVAL_INVALID", f"{name} is not an ISO-8601 timestamp"
            ) from exc
        if parsed.tzinfo is None:
            raise Sf1ApprovalError("APPROVAL_INVALID", f"{name} must be timezone-aware")
        parsed = parsed.astimezone(timezone.utc)
    else:
        raise Sf1ApprovalError("APPROVAL_INVALID", f"{name} must be a timestamp")
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def _scoring_approval_from_dict(mapping: Mapping[str, Any]) -> ScoringRunApproval:
    required = (
        "contract",
        "approval_id",
        "scope",
        "target_id",
        "candidate_set_sha256",
        "context_fingerprint_sha256",
        "binding_sha256",
        "backend_id",
        "implementation_source_sha256",
        "scorer_config_fingerprint_sha256",
        "max_calls",
        "issued_at_utc",
        "expires_at_utc",
        "approval_digest_sha256",
    )
    if not isinstance(mapping, Mapping):
        raise ApprovalMismatchError("run_approval must be a mapping")
    allowed = set(required) | {"approval_binding_store_sha256"}
    unknown = set(mapping) - allowed
    if unknown:
        raise ApprovalMismatchError(
            "run_approval carries unknown fields: " + ", ".join(sorted(unknown))
        )
    missing = [key for key in required if key not in mapping]
    if missing:
        raise ApprovalMismatchError(
            "run_approval is missing fields: " + ", ".join(missing)
        )
    if mapping["contract"] != APPROVAL_CONTRACT:
        raise ApprovalMismatchError("run_approval contract is unknown")
    try:
        approval = ScoringRunApproval.create(
            approval_id=mapping["approval_id"],
            scope=mapping["scope"],
            target_id=mapping["target_id"],
            candidate_set_sha256=mapping["candidate_set_sha256"],
            context_fingerprint_sha256=mapping["context_fingerprint_sha256"],
            binding_sha256=mapping["binding_sha256"],
            backend_id=mapping["backend_id"],
            implementation_source_sha256=mapping["implementation_source_sha256"],
            scorer_config_fingerprint_sha256=mapping[
                "scorer_config_fingerprint_sha256"
            ],
            max_calls=mapping["max_calls"],
            issued_at_utc=mapping["issued_at_utc"],
            expires_at_utc=mapping["expires_at_utc"],
            approval_binding_store_sha256=mapping.get(
                "approval_binding_store_sha256"
            ),
        )
    except (TypeError, ValueError, ScoringRunnerError) as exc:
        raise ApprovalMismatchError(f"run_approval is invalid: {exc}") from exc
    if mapping["approval_digest_sha256"] != approval.approval_digest_sha256:
        raise ApprovalMismatchError(
            "run_approval digest does not match its payload",
            code="APPROVAL_DIGEST_MISMATCH",
        )
    return approval


def sf1c_execution_command(
    run_approval: ScoringRunApproval, selection_sha256: str
) -> str:
    """Return the canonical execution command bound to one selection."""

    if not isinstance(run_approval, ScoringRunApproval):
        raise ApprovalMismatchError("run_approval must be a ScoringRunApproval object")
    _require_sha256(
        selection_sha256,
        name="selection_sha256",
        error=ApprovalMismatchError,
    )
    digest = run_approval.approval_digest_sha256
    if not isinstance(digest, str):
        raise ApprovalMismatchError("run_approval has no digest")
    return (
        "sf1c.run_approved_sf1_scoring:"
        f"{run_approval.target_id}:{digest[:16]}:{selection_sha256}"
    )


def sf1c_command_sha256(command: str) -> str:
    """Hash one exact execution command string (UTF-8, SHA-256)."""

    if not isinstance(command, str) or not command:
        raise ApprovalMismatchError(
            "execution command must be a non-empty string",
            code="APPROVAL_COMMAND_MISMATCH",
        )
    try:
        return hashlib.sha256(command.encode("utf-8")).hexdigest()
    except UnicodeEncodeError as exc:
        raise ApprovalMismatchError(
            "execution command is not valid UTF-8",
            code="APPROVAL_COMMAND_MISMATCH",
        ) from exc


def sf1c_request_package_sha256(
    run_approval: ScoringRunApproval,
    selection_sha256: str,
    selection_candidate_ids: Sequence[str],
    code_sha256: str,
    scorer_identity_sha256: str,
) -> str:
    """Return the digest binding the whole SF-1C request package."""

    if not isinstance(run_approval, ScoringRunApproval):
        raise ApprovalMismatchError("run_approval must be a ScoringRunApproval object")
    _require_sha256(selection_sha256, name="selection_sha256", error=ApprovalMismatchError)
    _require_sha256(code_sha256, name="code_sha256", error=ApprovalMismatchError)
    _require_sha256(
        scorer_identity_sha256,
        name="scorer_identity_sha256",
        error=ApprovalMismatchError,
    )
    ids = tuple(selection_candidate_ids)
    if not ids:
        raise ApprovalMismatchError("selection_candidate_ids must be non-empty")
    for candidate_id in ids:
        _require_token(
            candidate_id,
            name="selection_candidate_id",
            error=ApprovalMismatchError,
        )
    payload = {
        "contract": SF1_REQUEST_PACKAGE_CONTRACT,
        "run_approval": run_approval.to_dict(),
        "selection_sha256": selection_sha256,
        "selection_candidate_ids": list(ids),
        "code_sha256": code_sha256,
        "scorer_identity_sha256": scorer_identity_sha256,
        "max_calls": SF1_MAX_CALLS,
    }
    return _digest(payload, domain=SF1_REQUEST_PACKAGE_DIGEST_DOMAIN)


def _sf1c_execution_command_payload(
    run_approval: ScoringRunApproval,
    *,
    selection_sha256: str,
    selection_candidate_ids: Sequence[str],
    code_sha256: str,
    scorer_identity_sha256: str,
    request_package_sha256: str,
    command: str,
) -> dict[str, Any]:
    run_id = f"sf1-run-{run_approval.approval_digest_sha256[:16]}"
    return {
        "contract": SF1_EXECUTION_COMMAND_CONTRACT,
        "entry": "run_approved_sf1_scoring",
        "command": command,
        "run_id": run_id,
        "approval_id": run_approval.approval_id,
        "scope": run_approval.scope,
        "target_id": run_approval.target_id,
        "run_approval_digest_sha256": run_approval.approval_digest_sha256,
        "candidate_set_sha256": run_approval.candidate_set_sha256,
        "context_fingerprint_sha256": run_approval.context_fingerprint_sha256,
        "backend_id": run_approval.backend_id,
        "selection_sha256": selection_sha256,
        "selection_candidate_ids": list(selection_candidate_ids),
        "code_sha256": code_sha256,
        "scorer_identity_sha256": scorer_identity_sha256,
        "request_package_sha256": request_package_sha256,
        "max_calls": run_approval.max_calls,
        "ledger_required": True,
    }


def sf1c_execution_command_sha256(execution_command: Mapping[str, Any]) -> str:
    """Hash the canonical mapping describing the exact execution command."""

    if not isinstance(execution_command, Mapping):
        raise ApprovalMismatchError(
            "execution_command must be a mapping",
            code="APPROVAL_COMMAND_MISMATCH",
        )
    try:
        payload = dict(execution_command)
        return _digest(payload, domain=SF1_EXECUTION_COMMAND_DIGEST_DOMAIN)
    except (TypeError, ValueError) as exc:
        raise ApprovalMismatchError(
            f"execution_command is not serializable: {exc}",
            code="APPROVAL_COMMAND_MISMATCH",
        ) from exc


@dataclass(frozen=True)
class Sf1ExecutionApproval:
    """Reviewed SF-1 execution approval artifact binding one exact run."""

    run_approval: ScoringRunApproval
    selection_sha256: str
    selection_candidate_ids: tuple[str, ...]
    code_sha256: str
    scorer_identity_sha256: str
    contract: str = SF1_EXECUTION_APPROVAL_CONTRACT
    approval_digest_sha256: str | None = None
    command: str | None = None
    command_sha256: str | None = None
    execution_command: Mapping[str, Any] | None = None
    execution_command_sha256: str | None = None
    request_package_sha256: str | None = None
    ledger_root_sha256: str | None = None
    approval_binding_store_sha256: str | None = None
    approval_binding_store_kind: str | None = None

    def __post_init__(self) -> None:
        if self.contract != SF1_EXECUTION_APPROVAL_CONTRACT:
            raise ApprovalMismatchError("SF-1 execution approval contract is unknown")
        if not isinstance(self.run_approval, ScoringRunApproval):
            raise ApprovalMismatchError(
                "run_approval must be a ScoringRunApproval object"
            )
        _require_sha256(
            self.selection_sha256,
            name="selection_sha256",
            error=ApprovalMismatchError,
        )
        _require_sha256(self.code_sha256, name="code_sha256", error=ApprovalMismatchError)
        _require_sha256(
            self.scorer_identity_sha256,
            name="scorer_identity_sha256",
            error=ApprovalMismatchError,
        )
        ids = tuple(self.selection_candidate_ids)
        if not ids:
            raise ApprovalMismatchError("selection_candidate_ids must be non-empty")
        if len(set(ids)) != len(ids):
            raise ApprovalMismatchError("selection_candidate_ids must be unique")
        for candidate_id in ids:
            _require_token(
                candidate_id,
                name="selection_candidate_id",
                error=ApprovalMismatchError,
            )
        object.__setattr__(self, "selection_candidate_ids", ids)

        request_package = self.request_package_sha256
        if request_package is None:
            request_package = sf1c_request_package_sha256(
                self.run_approval,
                self.selection_sha256,
                ids,
                self.code_sha256,
                self.scorer_identity_sha256,
            )
        else:
            _require_sha256(
                request_package,
                name="request_package_sha256",
                error=ApprovalMismatchError,
            )
        object.__setattr__(self, "request_package_sha256", request_package)

        command = self.command
        if command is None:
            command = sf1c_execution_command(self.run_approval, self.selection_sha256)
        elif not isinstance(command, str) or not command:
            raise ApprovalMismatchError(
                "execution command must be a non-empty string",
                code="APPROVAL_COMMAND_MISMATCH",
            )
        object.__setattr__(self, "command", command)

        command_sha256 = self.command_sha256
        if command_sha256 is None:
            command_sha256 = sf1c_command_sha256(command)
        else:
            _require_sha256(
                command_sha256,
                name="command_sha256",
                error=ApprovalMismatchError,
            )
        object.__setattr__(self, "command_sha256", command_sha256)

        if self.execution_command is None:
            execution_command = _sf1c_execution_command_payload(
                self.run_approval,
                selection_sha256=self.selection_sha256,
                selection_candidate_ids=ids,
                code_sha256=self.code_sha256,
                scorer_identity_sha256=self.scorer_identity_sha256,
                request_package_sha256=request_package,
                command=command,
            )
        else:
            if not isinstance(self.execution_command, Mapping):
                raise ApprovalMismatchError(
                    "execution_command must be a mapping",
                    code="APPROVAL_COMMAND_MISMATCH",
                )
            try:
                execution_command = json.loads(
                    json.dumps(
                        dict(self.execution_command),
                        sort_keys=True,
                        ensure_ascii=True,
                        allow_nan=False,
                    )
                )
            except (TypeError, ValueError) as exc:
                raise ApprovalMismatchError(
                    f"execution_command is not serializable: {exc}",
                    code="APPROVAL_COMMAND_MISMATCH",
                ) from exc
            if not isinstance(execution_command, dict):
                raise ApprovalMismatchError(
                    "execution_command must serialize to an object",
                    code="APPROVAL_COMMAND_MISMATCH",
                )
        object.__setattr__(self, "execution_command", execution_command)

        execution_command_sha256 = self.execution_command_sha256
        if execution_command_sha256 is None:
            execution_command_sha256 = sf1c_execution_command_sha256(
                execution_command
            )
        else:
            _require_sha256(
                execution_command_sha256,
                name="execution_command_sha256",
                error=ApprovalMismatchError,
            )
        object.__setattr__(
            self, "execution_command_sha256", execution_command_sha256
        )

        if self.ledger_root_sha256 is not None:
            _require_sha256(
                self.ledger_root_sha256,
                name="ledger_root_sha256",
                error=ApprovalMismatchError,
            )
        if self.approval_binding_store_sha256 is not None:
            _require_sha256(
                self.approval_binding_store_sha256,
                name="approval_binding_store_sha256",
                error=ApprovalMismatchError,
            )
        if self.approval_binding_store_kind is not None:
            if self.approval_binding_store_kind not in SF1C_APPROVAL_BINDING_STORE_KINDS:
                raise ApprovalMismatchError(
                    "approval binding store kind is unknown",
                    code=APPROVAL_BINDING_STORE_KIND_MISMATCH,
                )
            if self.approval_binding_store_sha256 is None:
                raise ApprovalMismatchError(
                    "approval binding store kind requires a binding store identity digest",
                    code=APPROVAL_BINDING_STORE_MISMATCH,
                )

        computed = self._compute_digest()
        if self.approval_digest_sha256 is not None:
            if self.approval_digest_sha256 != computed:
                raise ApprovalMismatchError(
                    "SF-1 approval digest does not match its payload"
                )
        object.__setattr__(self, "approval_digest_sha256", computed)

    def _payload(self) -> dict[str, Any]:
        payload = {
            "contract": self.contract,
            "run_approval": self.run_approval.to_dict(),
            "selection_sha256": self.selection_sha256,
            "selection_candidate_ids": list(self.selection_candidate_ids),
            "code_sha256": self.code_sha256,
            "scorer_identity_sha256": self.scorer_identity_sha256,
            "command": self.command,
            "command_sha256": self.command_sha256,
            "execution_command": dict(self.execution_command or {}),
            "execution_command_sha256": self.execution_command_sha256,
            "request_package_sha256": self.request_package_sha256,
            "ledger_root_sha256": self.ledger_root_sha256,
        }
        if self.approval_binding_store_sha256 is not None:
            payload["approval_binding_store_sha256"] = (
                self.approval_binding_store_sha256
            )
        if self.approval_binding_store_kind is not None:
            payload["approval_binding_store_kind"] = (
                self.approval_binding_store_kind
            )
        return payload

    def _compute_digest(self) -> str:
        return _digest(self._payload(), domain=SF1_APPROVAL_DIGEST_DOMAIN)

    @classmethod
    def create(
        cls,
        run_approval: ScoringRunApproval,
        *,
        selection_sha256: str,
        selection_candidate_ids: Sequence[str],
        code_sha256: str,
        scorer_identity_sha256: str,
        request_package_sha256: str | None = None,
        command: str | None = None,
        command_sha256: str | None = None,
        execution_command: Mapping[str, Any] | None = None,
        execution_command_sha256: str | None = None,
        ledger_root: str | os.PathLike[str] | None = None,
        ledger_root_sha256: str | None = None,
        approval_binding_store_sha256: str | None = None,
        approval_binding_store_kind: str | None = None,
        require_production_binding: bool = False,
    ) -> "Sf1ExecutionApproval":
        ids = tuple(selection_candidate_ids)
        request_package = request_package_sha256
        if request_package is None:
            request_package = sf1c_request_package_sha256(
                run_approval,
                selection_sha256,
                ids,
                code_sha256,
                scorer_identity_sha256,
            )
        effective_command = command
        if effective_command is None:
            effective_command = sf1c_execution_command(
                run_approval, selection_sha256
            )
        effective_command_sha = command_sha256
        if effective_command_sha is None:
            effective_command_sha = sf1c_command_sha256(effective_command)
        effective_mapping = execution_command
        if effective_mapping is None:
            effective_mapping = _sf1c_execution_command_payload(
                run_approval,
                selection_sha256=selection_sha256,
                selection_candidate_ids=ids,
                code_sha256=code_sha256,
                scorer_identity_sha256=scorer_identity_sha256,
                request_package_sha256=request_package,
                command=effective_command,
            )
        effective_mapping_sha = execution_command_sha256
        if effective_mapping_sha is None:
            effective_mapping_sha = sf1c_execution_command_sha256(effective_mapping)
        if not isinstance(require_production_binding, bool):
            raise ApprovalMismatchError(
                "require_production_binding must be a bool"
            )
        if (
            approval_binding_store_kind is not None
            and approval_binding_store_kind not in SF1C_APPROVAL_BINDING_STORE_KINDS
        ):
            raise ApprovalMismatchError(
                "approval binding store kind is unknown",
                code=APPROVAL_BINDING_STORE_KIND_MISMATCH,
            )
        binding_sha = ledger_root_sha256
        if ledger_root is not None:
            derived_root_sha = approval_ledger_root_sha256(ledger_root)
            if binding_sha is not None and binding_sha != derived_root_sha:
                raise ApprovalMismatchError(
                    "approval ledger_root and ledger_root_sha256 disagree",
                    code="APPROVAL_LEDGER_MISMATCH",
                )
            binding_sha = derived_root_sha
        if require_production_binding and ledger_root is None:
            raise ApprovalMismatchError(
                "production approval creation requires a ledger root",
                code="APPROVAL_LEDGER_ROOT_REQUIRED",
            )
        effective_kind = approval_binding_store_kind
        if ledger_root is not None:
            actual_kind = ledger_binding_store_kind(ledger_root)
            if require_production_binding and actual_kind != "production":
                raise ApprovalMismatchError(
                    "production approval creation requires a production binding store",
                    code=APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
                )
            if effective_kind is None:
                effective_kind = actual_kind
            elif effective_kind != actual_kind:
                raise ApprovalMismatchError(
                    "approval binding store kind does not match its ledger root",
                    code=APPROVAL_BINDING_STORE_KIND_MISMATCH,
                )
        if (
            effective_kind is not None
            and ledger_root is None
            and approval_binding_store_sha256 is None
        ):
            raise ApprovalMismatchError(
                "approval binding store kind requires a binding store identity digest",
                code=APPROVAL_BINDING_STORE_MISMATCH,
            )
        if ledger_root is not None and approval_binding_store_sha256 is None:
            try:
                store_identity = initialize_approval_binding_store(
                    ledger_root,
                    expected_kind=effective_kind,
                    require_production=require_production_binding,
                )
            except ScoringRunnerError as exc:
                if exc.code in {
                    APPROVAL_BINDING_STORE_MISMATCH,
                    APPROVAL_BINDING_STORE_MISSING,
                    APPROVAL_BINDING_STORE_KIND_MISMATCH,
                    APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
                }:
                    raise ApprovalMismatchError(
                        exc.message, code=exc.code
                    ) from exc
                raise Sf1LedgerError(
                    "FAILED_PERSISTENCE", f"{exc.code}: {exc.message}"
                ) from exc
            if store_identity is None:
                raise ApprovalMismatchError(
                    "approval binding store identity could not be initialized",
                    code="APPROVAL_BINDING_STORE_MISMATCH",
                )
            if effective_kind is None:
                effective_kind = store_identity["store_kind"]
            elif store_identity["store_kind"] != effective_kind:
                raise ApprovalMismatchError(
                    "approval binding store kind does not match its ledger root",
                    code=APPROVAL_BINDING_STORE_KIND_MISMATCH,
                )
            approval_binding_store_sha256 = store_identity["store_sha256"]
        elif (
            approval_binding_store_sha256 is not None
            and ledger_root is not None
        ):
            try:
                verify_approval_binding_store_identity(
                    ledger_root,
                    approval_binding_store_sha256,
                    expected_kind=effective_kind,
                    require_production=require_production_binding,
                )
            except ScoringRunnerError as exc:
                if exc.code in {
                    APPROVAL_BINDING_STORE_MISMATCH,
                    APPROVAL_BINDING_STORE_MISSING,
                    APPROVAL_BINDING_STORE_KIND_MISMATCH,
                    APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
                }:
                    raise ApprovalMismatchError(
                        exc.message, code=exc.code
                    ) from exc
                raise Sf1LedgerError(
                    "FAILED_PERSISTENCE", f"{exc.code}: {exc.message}"
                ) from exc
            if effective_kind is None:
                effective_kind = ledger_binding_store_kind(ledger_root)
        payload = {
            "contract": SF1_EXECUTION_APPROVAL_CONTRACT,
            "run_approval": run_approval.to_dict(),
            "selection_sha256": selection_sha256,
            "selection_candidate_ids": list(ids),
            "code_sha256": code_sha256,
            "scorer_identity_sha256": scorer_identity_sha256,
            "command": effective_command,
            "command_sha256": effective_command_sha,
            "execution_command": dict(effective_mapping),
            "execution_command_sha256": effective_mapping_sha,
            "request_package_sha256": request_package,
            "ledger_root_sha256": binding_sha,
        }
        if approval_binding_store_sha256 is not None:
            payload["approval_binding_store_sha256"] = (
                approval_binding_store_sha256
            )
        if effective_kind is not None:
            payload["approval_binding_store_kind"] = effective_kind
        digest = _digest(payload, domain=SF1_APPROVAL_DIGEST_DOMAIN)
        return cls(
            run_approval=run_approval,
            selection_sha256=selection_sha256,
            selection_candidate_ids=ids,
            code_sha256=code_sha256,
            scorer_identity_sha256=scorer_identity_sha256,
            command=effective_command,
            command_sha256=effective_command_sha,
            execution_command=effective_mapping,
            execution_command_sha256=effective_mapping_sha,
            request_package_sha256=request_package,
            ledger_root_sha256=binding_sha,
            approval_binding_store_sha256=approval_binding_store_sha256,
            approval_binding_store_kind=effective_kind,
            approval_digest_sha256=digest,
        )

    def to_dict(self) -> dict[str, Any]:
        payload = self._payload()
        payload["approval_digest_sha256"] = self.approval_digest_sha256
        return payload

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, indent=2, ensure_ascii=True) + "\n"

    @classmethod
    def from_json(cls, text: str) -> "Sf1ExecutionApproval":
        try:
            payload = json.loads(text)
        except ValueError as exc:
            raise ApprovalMismatchError(f"approval JSON is unreadable: {exc}") from exc
        if not isinstance(payload, Mapping):
            raise ApprovalMismatchError("approval JSON must be an object")
        return cls.from_dict(payload)

    @classmethod
    def from_dict(cls, mapping: Mapping[str, Any]) -> "Sf1ExecutionApproval":
        if not isinstance(mapping, Mapping):
            raise ApprovalMismatchError("approval artifact must be a mapping")
        required = {
            "contract",
            "run_approval",
            "selection_sha256",
            "selection_candidate_ids",
            "code_sha256",
            "scorer_identity_sha256",
            "command",
            "command_sha256",
            "execution_command",
            "execution_command_sha256",
            "request_package_sha256",
            "approval_digest_sha256",
        }
        allowed = required | {
            "ledger_root_sha256",
            "approval_binding_store_sha256",
            "approval_binding_store_kind",
        }
        unknown = set(mapping) - allowed
        if unknown:
            raise ApprovalMismatchError(
                "approval artifact carries unknown fields: "
                + ", ".join(sorted(unknown))
            )
        missing = required - set(mapping)
        if missing:
            raise ApprovalMismatchError(
                "approval artifact is missing fields: " + ", ".join(sorted(missing))
            )
        if mapping["contract"] != SF1_EXECUTION_APPROVAL_CONTRACT:
            raise ApprovalMismatchError("SF-1 execution approval contract is unknown")
        run_approval = _scoring_approval_from_dict(mapping["run_approval"])
        ids = mapping["selection_candidate_ids"]
        if not isinstance(ids, (list, tuple)):
            raise ApprovalMismatchError("selection_candidate_ids must be a sequence")
        try:
            artifact = cls(
                run_approval=run_approval,
                selection_sha256=mapping["selection_sha256"],
                selection_candidate_ids=tuple(ids),
                code_sha256=mapping["code_sha256"],
                scorer_identity_sha256=mapping["scorer_identity_sha256"],
                command=mapping["command"],
                command_sha256=mapping["command_sha256"],
                execution_command=mapping["execution_command"],
                execution_command_sha256=mapping["execution_command_sha256"],
                request_package_sha256=mapping["request_package_sha256"],
                ledger_root_sha256=mapping.get("ledger_root_sha256"),
                approval_binding_store_sha256=mapping.get(
                    "approval_binding_store_sha256"
                ),
                approval_binding_store_kind=mapping.get(
                    "approval_binding_store_kind"
                ),
                contract=mapping["contract"],
                approval_digest_sha256=mapping["approval_digest_sha256"],
            )
        except (TypeError, ValueError, ScoringRunnerError) as exc:
            if isinstance(exc, ApprovalMismatchError):
                raise
            raise ApprovalMismatchError(f"approval artifact is invalid: {exc}") from exc
        cls._validate_loaded_bindings(artifact)
        return artifact

    @staticmethod
    def _validate_loaded_bindings(artifact: "Sf1ExecutionApproval") -> None:
        """Reject an internally inconsistent artifact even with a recomputed digest."""

        if artifact.command is None or artifact.command_sha256 != sf1c_command_sha256(
            artifact.command
        ):
            raise ApprovalMismatchError(
                "approval command digest does not match its command",
                code="APPROVAL_COMMAND_MISMATCH",
            )
        expected_request = sf1c_request_package_sha256(
            artifact.run_approval,
            artifact.selection_sha256,
            artifact.selection_candidate_ids,
            artifact.code_sha256,
            artifact.scorer_identity_sha256,
        )
        if artifact.request_package_sha256 != expected_request:
            raise ApprovalMismatchError(
                "approval request_package_sha256 does not match its request package",
                code="APPROVAL_REQUEST_PACKAGE_MISMATCH",
            )
        expected_mapping = _sf1c_execution_command_payload(
            artifact.run_approval,
            selection_sha256=artifact.selection_sha256,
            selection_candidate_ids=artifact.selection_candidate_ids,
            code_sha256=artifact.code_sha256,
            scorer_identity_sha256=artifact.scorer_identity_sha256,
            request_package_sha256=expected_request,
            command=artifact.command,
        )
        if dict(artifact.execution_command or {}) != expected_mapping:
            raise ApprovalMismatchError(
                "approval execution_command does not match its bound command",
                code="APPROVAL_COMMAND_MISMATCH",
            )
        if artifact.execution_command_sha256 != sf1c_execution_command_sha256(
            expected_mapping
        ):
            raise ApprovalMismatchError(
                "approval execution_command digest does not match its payload",
                code="APPROVAL_COMMAND_MISMATCH",
            )

# ---------------------------------------------------------------------------
# Result rows and result object
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Sf1ScoredRow:
    """One per-candidate row; an unscored candidate never carries a score."""

    candidate_id: str
    proposal_index: int
    source_kind: str
    source_receipt_sha256: str | None
    proposal_fingerprint_sha256: str
    coordinate_evidence_sha256: str
    context_fingerprint_sha256: str
    score_status: str
    row_status: str
    score: float | None
    score_binary64_hex: str | None
    error_code: str | None
    error_message: str | None
    call_sequence: int
    call_attempted: bool
    real_scorer_called: bool
    contract: str = SF1_SCORE_RESULT_CONTRACT
    call_ledger_id: str | None = None
    scoring_terms: Mapping[str, Any] = field(
        default_factory=dict, repr=False, compare=False
    )
    config_fingerprint_sha256: str | None = None
    config_fingerprint_source: str | None = None
    backend_receipt: Mapping[str, Any] | None = None
    backend_receipt_sha256: str | None = None
    scorer_kind: str = "mock"
    native_called: bool = False
    return_value_digest: str | None = None
    native_effective_config_status: str = "NOT_VERIFIED"
    scorer_context_fingerprint_sha256: str | None = None
    authority_input_receipt_sha256: str | None = None
    native_effective_config_readback: str = "NOT_VERIFIED"

    def __post_init__(self) -> None:
        if self.contract != SF1_SCORE_RESULT_CONTRACT:
            raise ValueError("row contract is unknown")
        if self.native_effective_config_status != "NOT_VERIFIED":
            raise ValueError(
                "native effective config readback must remain NOT_VERIFIED"
            )
        if self.native_effective_config_readback != "NOT_VERIFIED":
            raise ValueError(
                "native effective config readback must remain NOT_VERIFIED"
            )
        if self.call_ledger_id is not None and (
            not isinstance(self.call_ledger_id, str)
            or not self.call_ledger_id
            or any(ch.isspace() for ch in self.call_ledger_id)
        ):
            raise ValueError("call_ledger_id must be a non-empty token")
        if self.score_status not in {"SCORED", "NOT_SCORED"}:
            raise ValueError("score_status is unknown")
        if self.row_status not in {"SCORED", "FAILED"}:
            raise ValueError("row_status is unknown")
        if self.score_status == "SCORED":
            if self.row_status != "SCORED":
                raise ValueError("scored rows must have row_status SCORED")
            if (
                self.score is None
                or not math.isfinite(self.score)
                or self.score_binary64_hex is None
                or self.error_code is not None
                or self.error_message is not None
            ):
                raise ValueError("scored rows carry exactly one finite score")
        else:
            if self.score is not None or self.score_binary64_hex is not None:
                raise ValueError("unscored rows must not carry a score")
            if self.error_code is None:
                raise ValueError("failed rows carry an error_code")

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "candidate_id": self.candidate_id,
            "proposal_index": self.proposal_index,
            "source_kind": self.source_kind,
            "source_receipt_sha256": self.source_receipt_sha256,
            "proposal_fingerprint_sha256": self.proposal_fingerprint_sha256,
            "coordinate_evidence_sha256": self.coordinate_evidence_sha256,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "score_status": self.score_status,
            "row_status": self.row_status,
            "score": self.score,
            "score_binary64_hex": self.score_binary64_hex,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "call_sequence": self.call_sequence,
            "call_attempted": self.call_attempted,
            "real_scorer_called": self.real_scorer_called,
            "call_ledger_id": self.call_ledger_id,
            "scoring_terms": dict(self.scoring_terms),
            "config_fingerprint_sha256": self.config_fingerprint_sha256,
            "config_fingerprint_source": self.config_fingerprint_source,
            "backend_receipt": (
                dict(self.backend_receipt)
                if self.backend_receipt is not None
                else None
            ),
            "backend_receipt_sha256": self.backend_receipt_sha256,
            "scorer_kind": self.scorer_kind,
            "native_called": self.native_called,
            "return_value_digest": self.return_value_digest,
            "native_effective_config_status": self.native_effective_config_status,
            "scorer_context_fingerprint_sha256": self.scorer_context_fingerprint_sha256,
            "authority_input_receipt_sha256": self.authority_input_receipt_sha256,
            "native_effective_config_readback": self.native_effective_config_readback,
        }


def _bounded_error_message(message: str) -> str:
    """One truncation rule for both result rows and the persistent ledger."""

    return message[:SF1_ERROR_MESSAGE_MAX_LENGTH]


def _score_binary64_hex(score: float) -> str:
    return struct.pack(">d", float(score)).hex()


def _production_result_contract_violation(
    prepared_target: PreparedTargetScoringInputs,
    prepared: PreparedCandidateScoringInput,
    result: ScoreResult,
) -> str | None:
    """Refuse a mock/non-production result on the production scoring path.

    The adapter already verifies the worker response.  This entry-level check
    is defense in depth against a factory seam that returns a hand-built or
    test-double ``ScoreResult`` while claiming production mode.
    """

    scorer_pin = getattr(prepared_target, "scorer_pin", None)
    if scorer_pin is None:
        return "production scoring target has no scorer identity pin"
    expected = (
        ("scorer_kind", result.scorer_kind, SCORER_KIND_REAL),
        ("native_called", result.native_called, True),
        (
            "proposal_fingerprint_sha256",
            result.proposal_fingerprint_sha256,
            prepared.proposal_fingerprint_sha256,
        ),
        (
            "context_fingerprint_sha256",
            result.context_fingerprint_sha256,
            prepared.context_fingerprint_sha256,
        ),
        (
            "config_fingerprint_sha256",
            result.config_fingerprint_sha256,
            getattr(scorer_pin, "scorer_config_sha256", None),
        ),
        (
            "scorer_context_fingerprint_sha256",
            result.scorer_context_fingerprint_sha256,
            getattr(scorer_pin, "scorer_context_fingerprint_sha256", None),
        ),
        (
            "backend_receipt_sha256",
            result.backend_receipt_sha256,
            getattr(getattr(scorer_pin, "backend_receipt", None), "receipt_sha256", None),
        ),
    )
    for name, observed, wanted in expected:
        if wanted is None or observed != wanted:
            return (
                f"production scorer result {name} does not match the approved "
                "scoring request"
            )
    receipt = result.backend_receipt
    if not isinstance(receipt, Mapping) or receipt.get("receipt_sha256") != result.backend_receipt_sha256:
        return "production scorer result backend_receipt does not match its receipt digest"
    try:
        verify_score_terms_binding(
            result.scoring_terms,
            proposal_fingerprint_sha256=result.proposal_fingerprint_sha256,
            context_fingerprint_sha256=result.context_fingerprint_sha256,
            config_fingerprint_sha256=result.config_fingerprint_sha256,
            backend_receipt_sha256=result.backend_receipt_sha256,
            authority_input_receipt_sha256=result.authority_input_receipt_sha256,
        )
    except RealScorerCallBlockedError as exc:
        return f"production scorer result terms are not bound: {exc.message}"
    return None


def _make_scored_row(
    prepared: PreparedCandidateScoringInput,
    *,
    proposal_index: int,
    result: ScoreResult,
    sequence: int,
    call_ledger_id: str,
) -> Sf1ScoredRow:
    return Sf1ScoredRow(
        candidate_id=prepared.candidate_id,
        proposal_index=proposal_index,
        source_kind=prepared.source_kind,
        source_receipt_sha256=prepared.source_receipt_sha256,
        proposal_fingerprint_sha256=prepared.proposal_fingerprint_sha256,
        coordinate_evidence_sha256=prepared.coordinate_evidence_sha256,
        context_fingerprint_sha256=prepared.context_fingerprint_sha256,
        score_status="SCORED",
        row_status="SCORED",
        score=float(result.score),
        score_binary64_hex=_score_binary64_hex(result.score),
        error_code=None,
        error_message=None,
        call_sequence=sequence,
        call_attempted=True,
        real_scorer_called=bool(result.native_called),
        call_ledger_id=call_ledger_id,
        scoring_terms=dict(result.scoring_terms),
        config_fingerprint_sha256=result.config_fingerprint_sha256,
        config_fingerprint_source=result.config_fingerprint_source,
        backend_receipt=result.backend_receipt,
        backend_receipt_sha256=result.backend_receipt_sha256,
        scorer_kind=result.scorer_kind,
        native_called=result.native_called,
        return_value_digest=result.return_value_digest,
        native_effective_config_status=result.native_effective_config_status,
        scorer_context_fingerprint_sha256=result.scorer_context_fingerprint_sha256,
        authority_input_receipt_sha256=result.authority_input_receipt_sha256,
        native_effective_config_readback=result.native_effective_config_readback,
    )


def _make_failed_row(
    prepared: PreparedCandidateScoringInput,
    *,
    proposal_index: int,
    sequence: int,
    error_code: str,
    error_message: str,
    real_scorer_called: bool,
    call_ledger_id: str,
    scoring_terms: Mapping[str, Any] | None = None,
    config_fingerprint_sha256: str | None = None,
    config_fingerprint_source: str | None = None,
    backend_receipt: Mapping[str, Any] | None = None,
    backend_receipt_sha256: str | None = None,
    scorer_kind: str = "mock",
    native_called: bool = False,
    return_value_digest: str | None = None,
    scorer_context_fingerprint_sha256: str | None = None,
    authority_input_receipt_sha256: str | None = None,
    call_attempted: bool = True,
) -> Sf1ScoredRow:
    return Sf1ScoredRow(
        candidate_id=prepared.candidate_id,
        proposal_index=proposal_index,
        source_kind=prepared.source_kind,
        source_receipt_sha256=prepared.source_receipt_sha256,
        proposal_fingerprint_sha256=prepared.proposal_fingerprint_sha256,
        coordinate_evidence_sha256=prepared.coordinate_evidence_sha256,
        context_fingerprint_sha256=prepared.context_fingerprint_sha256,
        score_status="NOT_SCORED",
        row_status="FAILED",
        score=None,
        score_binary64_hex=None,
        error_code=error_code,
        error_message=_bounded_error_message(error_message),
        call_sequence=sequence,
        call_attempted=call_attempted,
        real_scorer_called=real_scorer_called,
        call_ledger_id=call_ledger_id,
        scoring_terms=dict(scoring_terms or {}),
        config_fingerprint_sha256=config_fingerprint_sha256,
        config_fingerprint_source=config_fingerprint_source,
        backend_receipt=backend_receipt,
        backend_receipt_sha256=backend_receipt_sha256,
        scorer_kind=scorer_kind,
        native_called=native_called,
        return_value_digest=return_value_digest,
        scorer_context_fingerprint_sha256=scorer_context_fingerprint_sha256,
        authority_input_receipt_sha256=authority_input_receipt_sha256,
    )


def _summarize_rows(rows: Sequence[Sf1ScoredRow], *, requested: int) -> dict[str, Any]:
    scored = [row for row in rows if row.score_status == "SCORED"]
    failed = [row for row in rows if row.row_status == "FAILED"]
    attempted = list(rows)
    failure_reasons: dict[str, int] = {}
    for row in failed:
        if row.error_code is not None:
            failure_reasons[row.error_code] = failure_reasons.get(row.error_code, 0) + 1
    return {
        "requested_candidates": requested,
        "attempted": len(attempted),
        "scored": len(scored),
        "failed": len(failed),
        "not_run": requested - len(attempted),
        "real_scorer_called": sum(1 for row in rows if row.real_scorer_called),
        "denominator_preserved": len(attempted) + (requested - len(attempted))
        == requested,
        "failure_reasons": failure_reasons,
    }


def _new_call_accounting() -> dict[str, Any]:
    accounting: dict[str, Any] = {
        "contract": SF1_CALL_ACCOUNTING_CONTRACT,
        "calls_reserved": 0,
        "calls_started": 0,
        "calls_completed": 0,
        "calls_failed": 0,
        "calls_cancelled": 0,
        "calls_not_run": 0,
        "calls_budget_consumed": 0,
        "real_scorer_calls": 0,
        "native_evaluator_calls_before": None,
        "native_evaluator_calls_after": None,
        "calls_pre_call_blocked": 0,
        "calls_contract_violations": 0,
    }
    return accounting


def _finish_call_accounting(
    accounting: Mapping[str, Any], *, requested: int
) -> dict[str, Any]:
    finished = dict(accounting)
    finished["contract"] = SF1_CALL_ACCOUNTING_CONTRACT
    finished["calls_not_run"] = max(
        0,
        requested
        - int(finished["calls_started"])
        - int(finished["calls_pre_call_blocked"]),
    )
    finished["calls_budget_consumed"] = int(finished["calls_started"])
    return finished


def _validate_call_accounting(
    accounting: object, *, requested: int
) -> None:
    if not isinstance(accounting, Mapping):
        raise Sf1ContextError("INPUT_INVALID", "call_accounting must be a mapping")
    if accounting.get("contract") != SF1_CALL_ACCOUNTING_CONTRACT:
        raise Sf1ContextError(
            "INPUT_INVALID", "call_accounting contract is unknown"
        )
    for key in SF1_CALL_ACCOUNTING_KEYS:
        if key not in accounting:
            raise Sf1ContextError(
                "INPUT_INVALID", f"call_accounting is missing {key}"
            )
    for key in (
        "calls_reserved",
        "calls_started",
        "calls_completed",
        "calls_failed",
        "calls_cancelled",
        "calls_not_run",
        "calls_budget_consumed",
        "real_scorer_calls",
        "calls_pre_call_blocked",
        "calls_contract_violations",
    ):
        value = accounting[key]
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or value < 0
        ):
            raise Sf1ContextError(
                "INPUT_INVALID",
                f"call_accounting {key} must be a non-negative int",
            )
    for key in ("native_evaluator_calls_before", "native_evaluator_calls_after"):
        value = accounting[key]
        if value is not None and (
            not isinstance(value, int) or isinstance(value, bool) or value < 0
        ):
            raise Sf1ContextError(
                "INPUT_INVALID",
                f"call_accounting {key} must be null or a non-negative int",
            )
    reserved = accounting["calls_reserved"]
    started = accounting["calls_started"]
    completed = accounting["calls_completed"]
    failed = accounting["calls_failed"]
    cancelled = accounting["calls_cancelled"]
    pre_call = accounting["calls_pre_call_blocked"]
    contract_violations = accounting["calls_contract_violations"]
    if reserved < started:
        raise Sf1ContextError(
            "INPUT_INVALID", "call_accounting reserved must be >= started"
        )
    if started != completed + failed + cancelled:
        raise Sf1ContextError(
            "INPUT_INVALID",
            "call_accounting started must equal completed + failed + cancelled",
        )
    if started + pre_call > reserved:
        raise Sf1ContextError(
            "INPUT_INVALID",
            "call_accounting started + pre_call_blocked exceeds reserved",
        )
    if completed > started or failed > started or cancelled > started:
        raise Sf1ContextError(
            "INPUT_INVALID", "call_accounting state exceeds started"
        )
    if contract_violations > failed:
        raise Sf1ContextError(
            "INPUT_INVALID",
            "call_accounting contract violations exceed failed",
        )
    if accounting["calls_budget_consumed"] != started:
        raise Sf1ContextError(
            "INPUT_INVALID",
            "call_accounting budget consumed must equal started",
        )
    if accounting["calls_not_run"] != requested - started - pre_call:
        raise Sf1ContextError(
            "INPUT_INVALID",
            "call_accounting not_run must equal requested - started - pre_call_blocked",
        )
    if reserved > requested or started > requested:
        raise Sf1ContextError(
            "INPUT_INVALID", "call_accounting exceeds requested calls"
        )
    if accounting["real_scorer_calls"] > started:
        raise Sf1ContextError(
            "INPUT_INVALID", "call_accounting real calls exceed started"
        )
    before = accounting["native_evaluator_calls_before"]
    after = accounting["native_evaluator_calls_after"]
    if before is not None and after is not None and after < before:
        raise Sf1ContextError(
            "INPUT_INVALID", "native evaluator counter went backwards"
        )
    if accounting["real_scorer_calls"] > 0 and started == 0:
        raise Sf1ContextError(
            "INPUT_INVALID", "real calls without started calls"
        )


@dataclass(frozen=True)
class Sf1ScoringRunResult:
    """Immutable run result with per-candidate rows and preserved denominators."""

    contract: str
    run_id: str
    target_id: str
    context_fingerprint_sha256: str
    candidate_set_sha256: str
    selection_sha256: str
    scorer_identity_sha256: str
    code_sha256: str
    approval: Mapping[str, Any] = field(repr=False, compare=False, default_factory=dict)
    approval_digest_sha256: str = ""
    scorer_identity_status: str = "VERIFIED"
    rows: tuple[Sf1ScoredRow, ...] = ()
    summary: Mapping[str, Any] = field(default_factory=dict)
    resource: Mapping[str, Any] = field(default_factory=dict)
    real_scorer_calls: int = 0
    call_accounting: Mapping[str, Any] = field(default_factory=dict)
    contract_hash: str = SF1_RESULT_DIGEST_DOMAIN
    result_sha256: str | None = None

    def payload(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "run_id": self.run_id,
            "target_id": self.target_id,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "candidate_set_sha256": self.candidate_set_sha256,
            "selection_sha256": self.selection_sha256,
            "scorer_identity_sha256": self.scorer_identity_sha256,
            "scorer_identity_status": self.scorer_identity_status,
            "code_sha256": self.code_sha256,
            "approval": dict(self.approval),
            "approval_digest_sha256": self.approval_digest_sha256,
            "rows": [row.to_dict() for row in self.rows],
            "summary": dict(self.summary),
            "resource": dict(self.resource),
            "real_scorer_calls": self.real_scorer_calls,
            "call_accounting": dict(self.call_accounting),
        }

    def _compute_digest(self) -> str:
        return _digest(self.payload(), domain=SF1_RESULT_DIGEST_DOMAIN)

    def __post_init__(self) -> None:
        computed = self._compute_digest()
        if self.result_sha256 is not None and self.result_sha256 != computed:
            raise ValueError("result_sha256 does not match the result payload")
        object.__setattr__(self, "result_sha256", computed)

    def to_dict(self) -> dict[str, Any]:
        payload = self.payload()
        payload["result_sha256"] = self.result_sha256
        return payload


def verify_sf1_result_payload(payload: object) -> dict[str, Any]:
    """Verify a published SF-1 result payload and its denominators."""

    if not isinstance(payload, Mapping):
        raise Sf1ContextError("INPUT_INVALID", "result payload must be a mapping")
    required = (
        "contract",
        "run_id",
        "target_id",
        "context_fingerprint_sha256",
        "candidate_set_sha256",
        "selection_sha256",
        "scorer_identity_sha256",
        "code_sha256",
        "approval",
        "approval_digest_sha256",
        "rows",
        "summary",
        "call_accounting",
        "result_sha256",
    )
    missing = [key for key in required if key not in payload]
    if missing:
        raise Sf1ContextError(
            "INPUT_INVALID", "result payload is missing: " + ", ".join(missing)
        )
    if payload["contract"] != SF1_RESULT_CONTRACT:
        raise Sf1ContextError("INPUT_INVALID", "result payload contract is unknown")
    body = {key: payload[key] for key in payload if key != "result_sha256"}
    expected = _digest(body, domain=SF1_RESULT_DIGEST_DOMAIN)
    if payload["result_sha256"] != expected:
        raise Sf1ContextError(
            "INPUT_INVALID", "result payload digest does not match its contents"
        )
    rows = payload["rows"]
    if not isinstance(rows, list):
        raise Sf1ContextError("INPUT_INVALID", "result rows must be a list")
    summary = payload["summary"]
    if not isinstance(summary, Mapping):
        raise Sf1ContextError("INPUT_INVALID", "result summary must be a mapping")
    requested = summary.get("requested_candidates")
    attempted = summary.get("attempted")
    scored = summary.get("scored")
    failed = summary.get("failed")
    not_run = summary.get("not_run")
    if not all(
        isinstance(value, int) and not isinstance(value, bool) and value >= 0
        for value in (requested, attempted, scored, failed, not_run)
    ):
        raise Sf1ContextError("INPUT_INVALID", "summary counts must be non-negative ints")
    if attempted != len(rows):
        raise Sf1ContextError("INPUT_INVALID", "summary attempted != row count")
    if scored + failed != attempted:
        raise Sf1ContextError(
            "INPUT_INVALID", "summary scored + failed must equal attempted"
        )
    if attempted + not_run != requested:
        raise Sf1ContextError(
            "INPUT_INVALID", "summary must preserve the requested denominator"
        )
    if scored != sum(1 for row in rows if row.get("score_status") == "SCORED"):
        raise Sf1ContextError("INPUT_INVALID", "summary scored does not match rows")
    if failed != sum(1 for row in rows if row.get("row_status") == "FAILED"):
        raise Sf1ContextError("INPUT_INVALID", "summary failed does not match rows")
    _validate_call_accounting(payload["call_accounting"], requested=requested)
    accounting = payload["call_accounting"]
    before = accounting["native_evaluator_calls_before"]
    after = accounting["native_evaluator_calls_after"]
    resource = payload.get("resource")
    counter_mode = (
        resource.get("evaluator_counter_mode")
        if isinstance(resource, Mapping)
        else None
    )
    test_double_counter = counter_mode == "TEST_DOUBLE_COUNTER_OBSERVED"
    if (before is None) != (after is None):
        raise Sf1ContextError(
            "INPUT_INVALID",
            "native evaluator counter pair must be both null or both integers",
        )
    if test_double_counter and (before is None or after is None):
        raise Sf1ContextError(
            "INPUT_INVALID",
            "test-double observed counter mode requires integer snapshots",
        )
    real_calls = accounting["real_scorer_calls"]
    if test_double_counter:
        # An explicit synthetic harness may expose a synthetic counter that is
        # not tied to native scorer calls.  It still cannot claim real calls.
        if real_calls != 0:
            raise Sf1ContextError(
                "INPUT_INVALID",
                "test-double counter mode cannot report real_scorer_calls",
            )
    elif before is not None and after is not None:
        counter_delta = after - before
        if real_calls > 0 and counter_delta != real_calls:
            raise Sf1ContextError(
                "INPUT_INVALID",
                "native evaluator counter delta does not match real_scorer_calls",
            )
        if real_calls == 0 and counter_delta != 0:
            raise Sf1ContextError(
                "INPUT_INVALID",
                "native evaluator counter advanced without real_scorer_calls",
            )
    elif real_calls > 0:
        raise Sf1ContextError(
            "INPUT_INVALID",
            "real_scorer_calls require native evaluator counter snapshots",
        )
    if counter_mode == "REAL_COUNTER_UNAVAILABLE":
        raise Sf1ContextError(
            "INPUT_INVALID",
            "real entry evaluator counter is unavailable; normal completion is forbidden",
        )
    if accounting["calls_reserved"] < len(rows):
        raise Sf1ContextError(
            "INPUT_INVALID", "call_accounting reserved is smaller than row count"
        )
    if summary.get("real_scorer_called") != accounting["real_scorer_calls"]:
        raise Sf1ContextError(
            "INPUT_INVALID",
            "summary real_scorer_called does not match call_accounting",
        )
    parsed_rows: list[Sf1ScoredRow] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise Sf1ContextError(
                "INPUT_INVALID", f"result row {index} must be a JSON object"
            )
        try:
            parsed = Sf1ScoredRow(**dict(row))
        except (TypeError, ValueError) as exc:
            raise Sf1ContextError(
                "INPUT_INVALID",
                f"result row {index} violates the row contract: {exc}",
            ) from exc
        if not isinstance(parsed.real_scorer_called, bool):
            raise Sf1ContextError(
                "INPUT_INVALID",
                "row real_scorer_called must be a boolean",
            )
        if parsed.call_ledger_id is None:
            raise Sf1ContextError(
                "INPUT_INVALID",
                f"result row {index} must reference its call ledger entry",
            )
        parsed_rows.append(parsed)
    row_real_calls = sum(1 for row in parsed_rows if row.real_scorer_called)
    if row_real_calls != accounting["real_scorer_calls"]:
        raise Sf1ContextError(
            "INPUT_INVALID",
            "row real_scorer_called evidence does not match call_accounting",
        )
    attempted_rows = sum(1 for row in parsed_rows if row.call_attempted)
    if attempted_rows > accounting["calls_started"]:
        raise Sf1ContextError(
            "INPUT_INVALID",
            "attempted result rows exceed calls_started",
        )
    candidate_ids = [row.candidate_id for row in parsed_rows]
    if len(set(candidate_ids)) != len(candidate_ids):
        raise Sf1ContextError(
            "INPUT_INVALID", "result rows must not repeat a candidate_id"
        )
    return dict(payload)


# ---------------------------------------------------------------------------
# Approval binding verifier (pure; never touches the scorer)
# ---------------------------------------------------------------------------


def _now_from_clock(clock: Callable[[], datetime] | None) -> datetime:
    value = (clock or (lambda: datetime.now(timezone.utc)))()
    if not isinstance(value, datetime):
        raise Sf1ApprovalError("APPROVAL_INVALID", "clock must return a datetime")
    if value.tzinfo is None:
        raise Sf1ApprovalError(
            "APPROVAL_INVALID", "clock must return a timezone-aware datetime"
        )
    return value.astimezone(timezone.utc)


def _approval_from_input(approval: object) -> Sf1ExecutionApproval:
    if approval is None:
        raise ApprovalMissingError()
    if isinstance(approval, Sf1ExecutionApproval):
        return approval
    if isinstance(approval, Mapping):
        return Sf1ExecutionApproval.from_dict(approval)
    if isinstance(approval, str):
        try:
            return Sf1ExecutionApproval.from_json(approval)
        except ApprovalMismatchError:
            raise
    raise ApprovalMismatchError(
        "approval must be an Sf1ExecutionApproval, mapping, or JSON artifact"
    )


def _wrap_base_error(exc: ScoringRunnerError) -> Sf1ApprovalError:
    if exc.code == APPROVAL_REQUIRED:
        return ApprovalMissingError(exc.message)
    return ApprovalMismatchError(exc.message, code=exc.code)


def verify_execution_approval(
    approval: object,
    request: Sf1ScoringRequest,
    *,
    clock: Callable[[], datetime] | None = None,
    ledger_root: str | os.PathLike[str] | None = None,
    execution_command: str | None = None,
    require_verified_identity: bool = True,
    require_production_binding: bool = False,
    require_production_binding_store_kind: bool | None = None,
) -> tuple[Sf1ExecutionApproval, ExternalScoringBatchInput, tuple[PreparedCandidateScoringInput, ...], ScorerIdentityVerification]:
    """Verify every approval binding against the exact request.

    Pure with respect to the scorer and the ledger: it only reads static files
    (entry source, scorer pins) and pure request data.
    """

    if not isinstance(request, Sf1ScoringRequest):
        raise TypeError("request must be Sf1ScoringRequest")
    if not isinstance(require_production_binding, bool):
        raise TypeError("require_production_binding must be a bool")
    if require_production_binding_store_kind is None:
        enforce_production_store_kind = require_production_binding
    else:
        if not isinstance(require_production_binding_store_kind, bool):
            raise TypeError("require_production_binding_store_kind must be a bool or None")
        enforce_production_store_kind = require_production_binding_store_kind
    artifact = _approval_from_input(approval)
    run_approval = artifact.run_approval
    if run_approval.scope != SF1_SCOPE:
        raise ApprovalMismatchError(
            f"approval scope {run_approval.scope!r} is not usable for {SF1_SCOPE!r}",
            code="APPROVAL_SCOPE_MISMATCH",
        )
    if run_approval.max_calls != SF1_MAX_CALLS:
        raise ApprovalMismatchError(
            f"SF-1 approval max_calls must equal {SF1_MAX_CALLS}",
            code="APPROVAL_MAX_CALLS_INVALID",
        )
    prepared_target = request.prepared_target
    context = prepared_target.context
    if run_approval.target_id != prepared_target.target_id:
        raise ApprovalMismatchError(
            "approval target does not match the prepared target",
            code="APPROVAL_TARGET_MISMATCH",
        )
    if run_approval.context_fingerprint_sha256 != context.fingerprint_sha256:
        raise ApprovalMismatchError(
            "approval context fingerprint does not match the prepared context",
            code="APPROVAL_CONTEXT_MISMATCH",
        )
    if artifact.selection_sha256 != request.selection_sha256:
        raise ApprovalMismatchError(
            "approval selection sha256 does not match the request selection",
            code="SELECTION_MISMATCH",
        )
    if artifact.selection_candidate_ids != request.selection_candidate_ids:
        raise ApprovalMismatchError(
            "approval selection candidate ids do not match the request selection",
            code="SELECTION_MISMATCH",
        )
    if len(request.candidates) != SF1_MAX_CALLS:
        raise ApprovalMismatchError(
            f"SF-1 requires exactly {SF1_MAX_CALLS} requested candidates",
            code="CANDIDATE_SET_MISMATCH",
        )
    if artifact.scorer_identity_sha256 != prepared_target.scorer_pin.identity_sha256:
        raise ApprovalMismatchError(
            "approval scorer identity pin does not match the prepared scorer pin",
            code="SCORER_IDENTITY_MISMATCH",
        )
    code_sha256 = entry_module_source_sha256()
    if artifact.code_sha256 != code_sha256:
        raise ApprovalMismatchError(
            "approval code sha256 does not match the executing entry module source",
            code="CODE_MISMATCH",
        )

    expected_request_package = sf1c_request_package_sha256(
        run_approval,
        artifact.selection_sha256,
        artifact.selection_candidate_ids,
        artifact.code_sha256,
        artifact.scorer_identity_sha256,
    )
    if artifact.request_package_sha256 != expected_request_package:
        raise ApprovalMismatchError(
            "approval request_package_sha256 does not match the bound request package",
            code="APPROVAL_REQUEST_PACKAGE_MISMATCH",
        )
    expected_command = sf1c_execution_command(
        run_approval, artifact.selection_sha256
    )
    if execution_command is not None:
        if not isinstance(execution_command, str) or not execution_command:
            raise ApprovalMismatchError(
                "execution_command must be a non-empty string",
                code="APPROVAL_COMMAND_MISMATCH",
            )
        effective_command = execution_command
    else:
        effective_command = expected_command
    if artifact.command != effective_command:
        raise ApprovalMismatchError(
            "approval is bound to a different execution command",
            code="APPROVAL_COMMAND_MISMATCH",
        )
    if artifact.command is None or artifact.command_sha256 != sf1c_command_sha256(
        artifact.command
    ):
        raise ApprovalMismatchError(
            "approval command digest does not match its command",
            code="APPROVAL_COMMAND_MISMATCH",
        )
    expected_command_payload = _sf1c_execution_command_payload(
        run_approval,
        selection_sha256=artifact.selection_sha256,
        selection_candidate_ids=artifact.selection_candidate_ids,
        code_sha256=artifact.code_sha256,
        scorer_identity_sha256=artifact.scorer_identity_sha256,
        request_package_sha256=expected_request_package,
        command=artifact.command,
    )
    if dict(artifact.execution_command or {}) != expected_command_payload:
        raise ApprovalMismatchError(
            "approval execution_command does not match the bound command package",
            code="APPROVAL_COMMAND_MISMATCH",
        )
    if artifact.execution_command_sha256 != sf1c_execution_command_sha256(
        expected_command_payload
    ):
        raise ApprovalMismatchError(
            "approval execution_command digest does not match its payload",
            code="APPROVAL_COMMAND_MISMATCH",
        )

    verification = verify_scorer_identity(prepared_target.scorer_pin)
    if require_verified_identity:
        if verification.status == "MISMATCH":
            raise ApprovalMismatchError(
                "scorer identity files do not match the approval pins: "
                + verification.detail,
                code="SCORER_IDENTITY_MISMATCH",
            )
        if verification.status == "UNAVAILABLE":
            raise ApprovalMismatchError(
                "scorer identity is unavailable in real execution mode: "
                + verification.detail,
                code="SCORER_IDENTITY_UNAVAILABLE",
            )
        if verification.status != "VERIFIED":
            raise ApprovalMismatchError(
                f"scorer identity status {verification.status!r} is not acceptable "
                "in real execution mode: " + verification.detail,
                code="SCORER_IDENTITY_UNKNOWN",
            )
    else:
        if verification.status == "MISMATCH":
            # Synthetic/mock mode keeps the historical APPROVAL_INVALID code
            # while still refusing before any scorer/ledger/monitor side effect.
            raise ApprovalMismatchError(
                "scorer identity files do not match the approval pins: "
                + verification.detail
            )
        if verification.status not in {"VERIFIED", "UNAVAILABLE"}:
            raise ApprovalMismatchError(
                f"scorer identity status {verification.status!r} is unknown: "
                + verification.detail,
                code="SCORER_IDENTITY_UNKNOWN",
            )
    if artifact.ledger_root_sha256 is not None:
        if ledger_root is None:
            raise ApprovalMismatchError(
                "approval is bound to a ledger root but none was supplied",
                code="APPROVAL_LEDGER_MISMATCH",
            )
        if artifact.ledger_root_sha256 != approval_ledger_root_sha256(ledger_root):
            raise ApprovalMismatchError(
                "approval ledger_root_sha256 does not match the supplied ledger root",
                code="APPROVAL_LEDGER_MISMATCH",
            )
    if artifact.approval_binding_store_sha256 is not None:
        if ledger_root is None:
            raise ApprovalMismatchError(
                "approval is bound to an approval binding store but no ledger root was supplied",
                code="APPROVAL_BINDING_STORE_MISMATCH",
            )
        try:
            verify_approval_binding_store_identity(
                ledger_root,
                artifact.approval_binding_store_sha256,
                expected_kind=artifact.approval_binding_store_kind,
            )
        except ScoringRunnerError as exc:
            raise ApprovalMismatchError(
                "approval binding store identity is invalid: " + exc.message,
                code=(
                    exc.code
                    if exc.code
                    in {
                        APPROVAL_BINDING_STORE_MISMATCH,
                        APPROVAL_BINDING_STORE_MISSING,
                        APPROVAL_BINDING_STORE_KIND_MISMATCH,
                        APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
                    }
                    else "APPROVAL_BINDING_STORE_MISMATCH"
                ),
            ) from exc
    if require_production_binding:
        # The real-execution artifact requirements are checked before the
        # durable approval binding lookup.  A legacy unbound approval that a
        # synthetic/mock run previously bound to another root must still
        # report the missing root binding required for real execution.
        if artifact.ledger_root_sha256 is None:
            raise ApprovalMismatchError(
                "real execution requires an approval bound to a ledger root",
                code="APPROVAL_LEDGER_ROOT_REQUIRED",
            )
        if artifact.approval_binding_store_sha256 is None:
            raise ApprovalMismatchError(
                "real execution requires an approval bound to an approval binding store",
                code=APPROVAL_BINDING_STORE_MISMATCH,
            )
        if (
            enforce_production_store_kind
            and artifact.approval_binding_store_kind != "production"
        ):
            raise ApprovalMismatchError(
                "real execution requires the approval to bind a production binding store kind",
                code=APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
            )
    elif enforce_production_store_kind:
        raise ApprovalMismatchError(
            "production binding store kind cannot be required without production binding checks",
            code=APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
        )
    if ledger_root is not None:
        try:
            check_approval_ledger_binding(
                artifact.approval_digest_sha256 or "",
                ledger_root,
                expected_approval_binding_store_sha256=(
                    artifact.approval_binding_store_sha256
                ),
                expected_approval_binding_store_kind=(
                    artifact.approval_binding_store_kind
                ),
            )
        except ScoringRunnerError as exc:
            if exc.code == APPROVAL_LEDGER_MISMATCH:
                raise ApprovalMismatchError(
                    "approval is already durably bound to a different ledger root",
                    code="APPROVAL_LEDGER_MISMATCH",
                ) from exc
            if exc.code in {
                APPROVAL_BINDING_STORE_MISMATCH,
                APPROVAL_BINDING_STORE_MISSING,
                APPROVAL_BINDING_STORE_KIND_MISMATCH,
                APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
            }:
                raise ApprovalMismatchError(
                    "approval is durably bound to a different binding store: "
                    + exc.message,
                    code=exc.code,
                ) from exc
            raise Sf1LedgerError(
                "FAILED_PERSISTENCE", f"{exc.code}: {exc.message}"
            ) from exc

    try:
        batch = build_external_scoring_batch(context, request.candidates)
    except Exception as exc:  # ExternalScoringBatchError or TypeError
        raise Sf1ContextError("INPUT_INVALID", f"candidate batch is invalid: {exc}") from exc
    try:
        prepared_candidates = prepare_candidate_scoring_inputs(
            request.candidates, prepared_target
        )
    except RealScorerInputError as exc:
        mapped = {
            "IDENTITY_MISMATCH": "CONTEXT_MISMATCH",
            "TARGET_MISMATCH": "TARGET_MISMATCH",
            "CONTEXT_MISMATCH": "CONTEXT_MISMATCH",
            "DUPLICATE_POSE": "DUPLICATE_POSE",
        }.get(exc.code, "INPUT_INVALID")
        raise Sf1ContextError(mapped, exc.message) from exc
    except (TypeError, ValueError) as exc:
        raise Sf1ContextError("INPUT_INVALID", f"candidate preparation failed: {exc}") from exc
    if tuple(row.candidate_id for row in prepared_candidates) != tuple(
        c.candidate_id for c in request.candidates
    ):
        raise Sf1ContextError(
            "INPUT_INVALID", "prepared candidates do not preserve request order"
        )
    seen_coordinates: dict[str, str] = {}
    for row in prepared_candidates:
        previous = seen_coordinates.get(row.coordinate_evidence_sha256)
        if previous is not None:
            raise Sf1ContextError(
                "DUPLICATE_POSE",
                f"candidates {previous!r} and {row.candidate_id!r} carry the same pose",
            )
        seen_coordinates[row.coordinate_evidence_sha256] = row.candidate_id
    if artifact.selection_candidate_ids != tuple(
        c.candidate_id for c in request.candidates
    ):
        raise ApprovalMismatchError(
            "approval selection candidate ids do not match candidate order",
            code="SELECTION_MISMATCH",
        )

    now = _now_from_clock(clock)
    try:
        verify_scoring_run_approval(
            run_approval,
            batch=batch,
            context=context,
            binding=prepared_target.scorer_binding,
            expected_scope=SF1_SCOPE,
            now=now,
        )
    except ScoringRunnerError as exc:
        raise _wrap_base_error(exc) from exc
    except TypeError as exc:
        raise Sf1ContextError("INPUT_INVALID", str(exc)) from exc

    return artifact, batch, prepared_candidates, verification


# ---------------------------------------------------------------------------
# Ledger adapter
# ---------------------------------------------------------------------------


def _ledger_call(
    func: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> Any:
    try:
        return func(*args, **kwargs)
    except ScoringRunnerError as exc:
        raise Sf1LedgerError(
            "FAILED_PERSISTENCE",
            f"{exc.code}: {exc.message}",
        ) from exc


def _ledger_approval_error(func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return func(*args, **kwargs)
    except ScoringRunnerError as exc:
        if exc.code in {
            "APPROVAL_REUSED",
            "APPROVAL_DIGEST_MISMATCH",
            "APPROVAL_LEDGER_MISMATCH",
            "APPROVAL_LEDGER_ROOT_REQUIRED",
            "APPROVAL_BINDING_STORE_MISMATCH",
            "APPROVAL_BINDING_STORE_MISSING",
            "APPROVAL_BINDING_STORE_KIND_MISMATCH",
            "APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED",
            "APPROVAL_COMMAND_MISMATCH",
            "APPROVAL_REQUEST_PACKAGE_MISMATCH",
        }:
            raise ApprovalMismatchError(
                f"{exc.code}: {exc.message}", code=exc.code
            ) from exc
        raise Sf1LedgerError(
            "FAILED_PERSISTENCE", f"{exc.code}: {exc.message}"
        ) from exc


# ---------------------------------------------------------------------------
# Scorer factory
# ---------------------------------------------------------------------------


def _default_scorer_factory(request: Sf1ScoringRequest) -> ScorerCallable:
    """Fail-closed default seam; it never imports the native extension."""

    del request

    def blocked_scorer(
        pose: object, context: ExternalScoringContext
    ) -> ScoreResult:
        del pose, context
        raise RealScorerCallBlockedError()

    return blocked_scorer


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def run_approved_sf1_scoring(
    request: Sf1ScoringRequest,
    approval: object,
    *,
    ledger_root: str | os.PathLike[str],
    scorer_factory: Callable[[Sf1ScoringRequest], ScorerCallable] | None = None,
    supervisor: Callable[..., Any] | None = None,
    scorer_loader: Callable[[Sf1ScoringRequest], Any] | None = None,
    native_evaluator_counter: Callable[[], int] | None = None,
    clock: Callable[[], datetime] | None = None,
    resource_monitor: ResourceMonitor | None = None,
    execution_command: str | None = None,
) -> Sf1ScoringRunResult:
    """Run one bounded SF-1 scoring entry under a reviewed approval.

    Wave 6 preserves the approval-first fail-closed order, but separates the
    four call states (reserved/started/completed/failed + not_run), stops on
    the first scorer or return-contract failure, and requires an explicit
    supervisor loader path for real scoring.  A plain mock factory combined
    with real hooks is refused before the ledger is touched.
    """

    if not isinstance(request, Sf1ScoringRequest):
        raise TypeError("request must be Sf1ScoringRequest")
    is_test_double_prefix = bool(
        scorer_factory is not None
        and (
            getattr(scorer_factory, "is_test_double_seam", False)
            or getattr(scorer_factory, "is_test_double_factory", False)
        )
    )
    is_production_factory = bool(
        scorer_factory is not None
        and getattr(scorer_factory, "is_production_seam", False)
    )
    if is_production_factory and is_test_double_prefix:
        raise Sf1ContextError(
            "MOCK_REAL_MIXING",
            "a production-seam scorer_factory cannot also carry test-double markers",
        )
    # Only the reviewed test-double harness is a synthetic execution mode.
    # ``is_production_seam`` factories (including the Wave 15/16 test controls
    # that inject a production-marked factory) are production executions and
    # must satisfy the same production binding-store policy as the default
    # factory.  A production marker alone must never grant a synthetic-store
    # exception.
    is_explicit_test_double = is_test_double_prefix and not is_production_factory
    has_real_hooks = any(
        hook is not None
        for hook in (supervisor, scorer_loader, native_evaluator_counter)
    )
    if (
        scorer_factory is not None
        and not is_test_double_prefix
        and not is_production_factory
        and has_real_hooks
    ):
        raise Sf1ContextError(
            "MOCK_REAL_MIXING",
            "a plain mock scorer_factory cannot be combined with real-scorer hooks",
        )
    production_mode = scorer_factory is None or is_production_factory
    strict_production_binding = production_mode
    test_double_mode = is_explicit_test_double
    real_entry_mode = production_mode or test_double_mode
    artifact, batch, prepared_candidates, identity_verification = (
        verify_execution_approval(
            approval,
            request,
            clock=clock,
            ledger_root=ledger_root,
            execution_command=execution_command,
            require_verified_identity=production_mode,
            require_production_binding=production_mode,
            require_production_binding_store_kind=strict_production_binding,
        )
    )
    run_approval = artifact.run_approval
    prepared_target = request.prepared_target
    context = prepared_target.context

    if ledger_root is None or str(ledger_root) == "":
        raise Sf1LedgerError("FAILED_PERSISTENCE", "ledger_root is required")
    monitor = resource_monitor if resource_monitor is not None else ProcessResourceMonitor()
    if not isinstance(monitor, ResourceMonitor):
        raise TypeError("resource_monitor must implement the ResourceMonitor protocol")

    if scorer_factory is not None:
        factory = scorer_factory
    elif production_mode:
        if (
            callable(supervisor)
            and callable(scorer_loader)
            and callable(native_evaluator_counter)
        ):
            factory = build_production_scorer_factory(supervisor, scorer_loader)
        else:
            factory = _default_scorer_factory
    else:
        factory = _default_scorer_factory
    if not callable(factory):
        raise TypeError("scorer_factory must be callable")
    if (
        production_mode
        and scorer_factory is None
        and (
            not callable(supervisor)
            or not callable(scorer_loader)
            or not callable(native_evaluator_counter)
        )
    ):
        factory = _default_scorer_factory
    if test_double_mode and not callable(supervisor):
        factory = _default_scorer_factory
    scorer: ScorerCallable | None = None

    rows: list[Sf1ScoredRow] = []
    started = False
    accounting = _new_call_accounting()

    def read_native_counter() -> int | None:
        if not callable(native_evaluator_counter):
            return None
        value = native_evaluator_counter()
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or value < 0
        ):
            raise Sf1ContextError(
                "INPUT_INVALID",
                "native_evaluator_counter must return a non-negative integer",
            )
        return value

    native_before: int | None = None
    counter_lookup_error: str | None = None
    if real_entry_mode:
        if callable(native_evaluator_counter):
            try:
                native_before = read_native_counter()
            except Exception as exc:  # noqa: BLE001 - record an unknown counter
                native_before = None
                counter_lookup_error = _bounded_error_message(
                    f"{type(exc).__name__}: {exc}"
                )
        else:
            counter_lookup_error = "native evaluator counter is unavailable"
    accounting["native_evaluator_calls_before"] = native_before
    if not real_entry_mode:
        evaluator_counter_mode = "MOCK_NOT_APPLICABLE"
    elif counter_lookup_error is not None:
        evaluator_counter_mode = (
            "TEST_DOUBLE_COUNTER_UNAVAILABLE"
            if test_double_mode
            else "REAL_COUNTER_UNAVAILABLE"
        )
    else:
        evaluator_counter_mode = (
            "TEST_DOUBLE_COUNTER_OBSERVED"
            if test_double_mode
            else "REAL_NATIVE_COUNTER"
        )
    effective_command = (
        execution_command
        if execution_command is not None
        else sf1c_execution_command(run_approval, artifact.selection_sha256)
    )
    ledger: PersistentScoringCallLedger | None = None
    run_id = f"sf1-run-{artifact.approval_digest_sha256[:16]}"

    def outstanding_native_counter() -> None:
        nonlocal counter_lookup_error, evaluator_counter_mode
        if not real_entry_mode:
            return
        unavailable_mode = (
            "TEST_DOUBLE_COUNTER_UNAVAILABLE"
            if test_double_mode
            else "REAL_COUNTER_UNAVAILABLE"
        )
        if not callable(native_evaluator_counter):
            counter_lookup_error = "native evaluator counter is unavailable"
            evaluator_counter_mode = unavailable_mode
            accounting["native_evaluator_calls_after"] = None
            return
        try:
            after_value = read_native_counter()
        except Exception as exc:  # noqa: BLE001 - keep primary failure visible
            counter_lookup_error = _bounded_error_message(
                f"{type(exc).__name__}: {exc}"
            )
            evaluator_counter_mode = unavailable_mode
            accounting["native_evaluator_calls_after"] = None
            return
        accounting["native_evaluator_calls_after"] = after_value
        if isinstance(after_value, int):
            # Test-double executions may use a synthetic counter that models
            # harness activity; only production observations bind the native
            # counter delta to ``real_scorer_calls``.
            evaluator_counter_mode = (
                "TEST_DOUBLE_COUNTER_OBSERVED"
                if test_double_mode
                else "REAL_NATIVE_COUNTER"
            )
        else:
            evaluator_counter_mode = unavailable_mode
        if after_value is None:
            counter_lookup_error = "native evaluator counter is unavailable"
            return
        counter_lookup_error = None
        if ledger is not None:
            _ledger_call(
                ledger.record_evaluator_after,
                run_approval.approval_digest_sha256,
                run_id,
                evaluator_calls_after=after_value,
            )

    def check_resources() -> ResourceSnapshot:
        snapshot = monitor.snapshot()
        if snapshot.wall_seconds > SF1_MAX_WALL_SECONDS:
            raise Sf1ResourceLimitError(
                "WALL_CLOCK_LIMIT",
                (
                    f"SF-1 wall-clock budget exceeded: {snapshot.wall_seconds:.3f}s "
                    f"> {SF1_MAX_WALL_SECONDS:.1f}s"
                ),
                wall_seconds=snapshot.wall_seconds,
                rss_bytes=snapshot.rss_bytes,
                completed_rows=tuple(rows),
                attempted=len(rows),
            )
        if snapshot.rss_bytes > SF1_MAX_OBSERVED_RSS_BYTES:
            raise Sf1ResourceLimitError(
                "RSS_LIMIT",
                (
                    "SF-1 observed parent peak RSS limit exceeded: "
                    f"{snapshot.rss_bytes} bytes "
                    f"> {SF1_MAX_OBSERVED_RSS_BYTES} bytes "
                    "(distinct from the child RLIMIT_AS address-space cap)"
                ),
                wall_seconds=snapshot.wall_seconds,
                rss_bytes=snapshot.rss_bytes,
                completed_rows=tuple(rows),
                attempted=len(rows),
            )
        return snapshot

    def remaining_wall_budget() -> float:
        snapshot = monitor.snapshot()
        remaining = SF1_MAX_WALL_SECONDS - float(snapshot.wall_seconds)
        return max(0.0, min(SF1_MAX_CALL_WALL_SECONDS, remaining))

    now = _now_from_clock(clock)
    monitor.start()
    started = True
    try:
        initial_snapshot = check_resources()
        ledger = _ledger_approval_error(
            PersistentScoringCallLedger, ledger_root
        )
        _ledger_approval_error(
            ledger.claim_approval,
            run_approval,
            run_id=run_id,
            now=now,
            request_package_sha256=artifact.request_package_sha256,
            command_sha256=sf1c_command_sha256(effective_command),
            ledger_root_sha256=artifact.ledger_root_sha256,
            approval_binding_store_sha256=artifact.approval_binding_store_sha256,
            approval_binding_store_kind=artifact.approval_binding_store_kind,
            require_production_binding_store=strict_production_binding,
            evaluator_calls_before=native_before,
            evaluator_calls_after=None,
            evaluator_counter_mode=evaluator_counter_mode,
            execution_approval_digest_sha256=artifact.approval_digest_sha256,
        )
        check_resources()

        def build_result(final_snapshot: Any) -> Sf1ScoringRunResult:
            summary = _summarize_rows(rows, requested=len(prepared_candidates))
            finished_accounting = _finish_call_accounting(
                accounting, requested=len(prepared_candidates)
            )
            candidate_set = candidate_set_sha256(batch)
            return Sf1ScoringRunResult(
                contract=SF1_RESULT_CONTRACT,
                run_id=run_id,
                target_id=prepared_target.target_id,
                context_fingerprint_sha256=context.fingerprint_sha256,
                candidate_set_sha256=candidate_set,
                selection_sha256=artifact.selection_sha256,
                scorer_identity_sha256=prepared_target.scorer_pin.identity_sha256,
                code_sha256=artifact.code_sha256,
                approval=run_approval.to_dict(),
                approval_digest_sha256=artifact.approval_digest_sha256 or "",
                scorer_identity_status=identity_verification.status,
                rows=tuple(rows),
                summary=summary,
                resource={
                    "max_calls": SF1_MAX_CALLS,
                    "max_wall_seconds": SF1_MAX_WALL_SECONDS,
                    "max_call_wall_seconds": SF1_MAX_CALL_WALL_SECONDS,
                    # Legacy key: the observed-RSS monitor limit.
                    "max_rss_bytes": SF1_MAX_OBSERVED_RSS_BYTES,
                    "max_observed_rss_bytes": SF1_MAX_OBSERVED_RSS_BYTES,
                    # Distinct metric: per-call child RLIMIT_AS virtual
                    # address-space cap passed through the supervisor seam.
                    "max_address_space_bytes": SF1_MAX_ADDRESS_SPACE_BYTES,
                    "initial": initial_snapshot.to_dict(),
                    "final": final_snapshot.to_dict(),
                    "monitor": type(monitor).__name__,
                    "evaluator_counter_mode": evaluator_counter_mode,
                    "evaluator_counter_lookup_error": counter_lookup_error,
                },
                real_scorer_calls=int(finished_accounting["real_scorer_calls"]),
                call_accounting=finished_accounting,
            )

        def review_status_for(exc: Exception) -> str:
            message = str(exc).lower()
            if counter_lookup_error is not None and (
                "counter" in message or "native" in message
            ):
                return "REVIEW_REQUIRED"
            if "counter" in message and (
                "required" in message
                or "snapshot" in message
                or "unavailable" in message
            ):
                return "REVIEW_REQUIRED"
            return "CONTRACT_VIOLATION"

        def persist_review_evidence(
            *,
            payload: Mapping[str, Any],
            review_status: str,
            failure_class: str,
            exc: Exception | None,
        ) -> Path:
            root = ledger.path if ledger is not None else Path(ledger_root)
            directory = root / "review" / artifact.approval_digest_sha256
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError as write_exc:
                raise Sf1LedgerError(
                    "FAILED_PERSISTENCE",
                    f"cannot persist review evidence: {write_exc}",
                ) from write_exc
            document = {
                "contract": "r7-sf1-result-review-evidence/1.0.0",
                "status": review_status,
                "review_status": review_status,
                "failure_class": failure_class,
                "error_code": (
                    getattr(exc, "code", None) if exc is not None else None
                )
                or (type(exc).__name__ if exc is not None else None),
                "error_message": (
                    _bounded_error_message(str(exc)) if exc is not None else None
                ),
                "approval_digest_sha256": artifact.approval_digest_sha256,
                "run_id": run_id,
                "created_at_utc": now.isoformat(),
                "unverified_result_sha256": payload.get("result_sha256"),
                "unverified_payload_sha256": hashlib.sha256(
                    _canonical_json(payload)
                ).hexdigest(),
                "unverified_result_payload": dict(payload),
            }
            index = 0
            while True:
                suffix = "" if index == 0 else f"-{index}"
                path = directory / f"{run_id}-review{suffix}.json"
                try:
                    descriptor = os.open(
                        path,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                        0o600,
                    )
                except FileExistsError:
                    index += 1
                    continue
                except OSError as write_exc:
                    raise Sf1LedgerError(
                        "FAILED_PERSISTENCE",
                        f"cannot persist review evidence: {write_exc}",
                    ) from write_exc
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    json.dump(
                        document,
                        handle,
                        sort_keys=True,
                        indent=2,
                        ensure_ascii=True,
                        allow_nan=False,
                    )
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                return path

        def verify_and_publish_result(
            result: Sf1ScoringRunResult, *, strict: bool
        ) -> dict[str, Any] | None:
            payload = result.to_dict()
            try:
                verify_sf1_result_payload(payload)
            except Exception as exc:  # noqa: BLE001 - preserve review evidence
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    raise
                review_status = review_status_for(exc)
                persist_review_evidence(
                    payload=payload,
                    review_status=review_status,
                    failure_class="RESULT_VERIFICATION_FAILED",
                    exc=exc,
                )
                if strict:
                    raise Sf1ContextError(
                        review_status,
                        f"result verification failed before publication: {exc}",
                    ) from exc
                return None
            published = _ledger_call(
                ledger.publish_result,
                run_approval.approval_digest_sha256,
                run_id,
                payload,
            )
            persisted_payload = (
                dict(published) if isinstance(published, Mapping) else payload
            )
            try:
                verify_sf1_result_payload(published)
                if (
                    not isinstance(published, Mapping)
                    or published.get("result_sha256") != payload["result_sha256"]
                ):
                    raise Sf1ContextError(
                        "INPUT_INVALID",
                        "reloaded result digest does not match published payload",
                    )
            except Exception as exc:  # noqa: BLE001 - preserve review evidence
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    raise
                persist_review_evidence(
                    payload=persisted_payload,
                    review_status="REVIEW_REQUIRED",
                    failure_class="POST_PUBLISH_RELOAD_VERIFICATION_FAILED",
                    exc=exc,
                )
                if strict:
                    raise Sf1ContextError(
                        "REVIEW_REQUIRED",
                        f"published result failed reload verification: {exc}",
                    ) from exc
                return None
            return persisted_payload

        def publish_partial_if_any() -> bool:
            if not rows:
                return True
            outstanding_native_counter()
            try:
                partial_snapshot = monitor.snapshot()
            except Exception:  # noqa: BLE001 - preserve original failure
                partial_snapshot = initial_snapshot
            partial = build_result(partial_snapshot)
            return (
                verify_and_publish_result(partial, strict=False) is not None
            )

        def check_resources_and_publish_on_limit() -> None:
            try:
                check_resources()
            except Sf1ResourceLimitError:
                publish_partial_if_any()
                raise

        for proposal_index, prepared in enumerate(prepared_candidates):
            check_resources_and_publish_on_limit()
            entry = _ledger_call(
                ledger.reserve_call,
                run_approval,
                run_id=run_id,
                candidate_id=prepared.candidate_id,
                proposal_index=proposal_index,
                proposal_fingerprint_sha256=prepared.proposal_fingerprint_sha256,
                context_fingerprint_sha256=prepared.context_fingerprint_sha256,
                backend_id=run_approval.backend_id,
            )
            accounting["calls_reserved"] += 1
            sequence = int(getattr(entry, "sequence", len(rows) + 1))

            if scorer is None:
                try:
                    scorer = factory(request)
                    if not callable(scorer):
                        raise TypeError("scorer_factory must return a callable scorer")
                    if getattr(scorer, "supports_remaining_wall_budget", False):
                        try:
                            setattr(
                                scorer,
                                "_remaining_wall_seconds",
                                remaining_wall_budget,
                            )
                        except (AttributeError, TypeError) as exc:
                            raise Sf1ContextError(
                                "SCORER_WALL_BUDGET_UNAVAILABLE",
                                "scorer cannot accept the remaining wall-budget hook",
                            ) from exc
                except RealScorerCallBlockedError:
                    accounting["calls_pre_call_blocked"] += 1
                    _ledger_call(
                        ledger.finalize_call,
                        entry.ledger_id,
                        status="FAILED",
                        error_code=REAL_SCORER_CALL_BLOCKED,
                        error_message="real scorer call blocked by the review guard",
                        failure_class=FAILED_PRE_CALL,
                    )
                    outstanding_native_counter()
                    publish_partial_if_any()
                    raise
                except Exception as exc:
                    message = _bounded_error_message(
                        f"{type(exc).__name__}: {exc}"
                    )
                    accounting["calls_pre_call_blocked"] += 1
                    _ledger_call(
                        ledger.finalize_call,
                        entry.ledger_id,
                        status="FAILED",
                        error_code="SCORER_FACTORY_RAISED",
                        error_message=message,
                        failure_class=FAILED_PRE_CALL,
                    )
                    rows.append(
                        _make_failed_row(
                            prepared,
                            proposal_index=proposal_index,
                            sequence=sequence,
                            error_code="SCORER_FACTORY_RAISED",
                            error_message=message,
                            real_scorer_called=False,
                            call_ledger_id=entry.ledger_id,
                            scorer_kind=(
                                "ChemistryPoseScorerV1"
                                if production_mode
                                else "mock"
                            ),
                            native_called=False,
                            call_attempted=False,
                        )
                    )
                    outstanding_native_counter()
                    publish_partial_if_any()
                    raise

            accounting["calls_started"] += 1
            if production_mode:
                accounting["real_scorer_calls"] += 1
            try:
                score_result = scorer(prepared.proposal, context)
            except RealScorerCallBlockedError as exc:
                code = getattr(exc, "code", None)
                if code is None:
                    code = getattr(exc, "error_code", None)
                if not isinstance(code, str) or not code:
                    code = REAL_SCORER_CALL_BLOCKED
                message = _bounded_error_message(
                    f"{type(exc).__name__}: {getattr(exc, 'message', str(exc))}"
                )
                if getattr(exc, "worker_started", False) is True:
                    # The isolated worker started and then returned a payload
                    # that violated the scorer contract.  The budget was
                    # consumed; the call did not complete successfully.
                    accounting["calls_failed"] += 1
                    if "RETURN_CONTRACT" in code:
                        accounting["calls_contract_violations"] += 1
                    if production_mode:
                        accounting["real_scorer_calls"] -= 1
                    _ledger_call(
                        ledger.finalize_call,
                        entry.ledger_id,
                        status="FAILED",
                        error_code=code,
                        error_message=message,
                        failure_class=FAILED_CALL,
                    )
                    rows.append(
                        _make_failed_row(
                            prepared,
                            proposal_index=proposal_index,
                            sequence=sequence,
                            error_code=code,
                            error_message=message,
                            real_scorer_called=False,
                            call_ledger_id=entry.ledger_id,
                            scorer_kind=(
                                "ChemistryPoseScorerV1"
                                if production_mode
                                else "mock"
                            ),
                            native_called=False,
                        )
                    )
                    outstanding_native_counter()
                    publish_partial_if_any()
                    raise
                # The call was refused before a worker was launched even though
                # the scorer closure had been entered.  Reclassify the reserved
                # call as pre-call blocked rather than started-but-failed.
                accounting["calls_started"] -= 1
                if production_mode:
                    accounting["real_scorer_calls"] -= 1
                accounting["calls_pre_call_blocked"] += 1
                _ledger_call(
                    ledger.finalize_call,
                    entry.ledger_id,
                    status="FAILED",
                    error_code=code,
                    error_message=message,
                    failure_class=FAILED_PRE_CALL,
                )
                outstanding_native_counter()
                publish_partial_if_any()
                raise
            except RealScorerSupervisorError as exc:
                if production_mode and exc.worker_started is False:
                    accounting["calls_started"] -= 1
                    accounting["real_scorer_calls"] -= 1
                    accounting["calls_pre_call_blocked"] += 1
                    message = _bounded_error_message(
                        f"{type(exc).__name__}: {exc}"
                    )
                    _ledger_call(
                        ledger.finalize_call,
                        entry.ledger_id,
                        status="FAILED",
                        error_code=REAL_SCORER_CALL_BLOCKED,
                        error_message=message,
                        failure_class=FAILED_PRE_CALL,
                    )
                    rows.append(
                        _make_failed_row(
                            prepared,
                            proposal_index=proposal_index,
                            sequence=sequence,
                            error_code=REAL_SCORER_CALL_BLOCKED,
                            error_message=message,
                            real_scorer_called=False,
                            call_ledger_id=entry.ledger_id,
                            scorer_kind="ChemistryPoseScorerV1",
                            native_called=False,
                            call_attempted=False,
                        )
                    )
                    outstanding_native_counter()
                    publish_partial_if_any()
                    raise
                message = _bounded_error_message(f"{type(exc).__name__}: {exc}")
                accounting["calls_failed"] += 1
                if production_mode:
                    accounting["real_scorer_calls"] -= 1
                _ledger_call(
                    ledger.finalize_call,
                    entry.ledger_id,
                    status="FAILED",
                    error_code="SCORER_RAISED",
                    error_message=message,
                    failure_class=FAILED_CALL,
                )
                rows.append(
                    _make_failed_row(
                        prepared,
                        proposal_index=proposal_index,
                        sequence=sequence,
                        error_code="SCORER_RAISED",
                        error_message=message,
                        real_scorer_called=False,
                        call_ledger_id=entry.ledger_id,
                        scorer_kind=(
                            "ChemistryPoseScorerV1" if production_mode else "mock"
                        ),
                        native_called=False,
                    )
                )
                outstanding_native_counter()
                publish_partial_if_any()
                raise
            except ScoringCallCancelled as exc:
                message = _bounded_error_message(f"{type(exc).__name__}: {exc}")
                accounting["calls_cancelled"] += 1
                if production_mode:
                    accounting["real_scorer_calls"] -= 1
                _ledger_call(
                    ledger.finalize_call,
                    entry.ledger_id,
                    status="CANCELLED",
                    error_code=CALL_CANCELLED,
                    error_message=message,
                    failure_class=FAILED_CALL,
                )
                rows.append(
                    _make_failed_row(
                        prepared,
                        proposal_index=proposal_index,
                        sequence=sequence,
                        error_code=CALL_CANCELLED,
                        error_message=message,
                        real_scorer_called=False,
                        call_ledger_id=entry.ledger_id,
                        scorer_kind=(
                            "ChemistryPoseScorerV1" if production_mode else "mock"
                        ),
                        native_called=False,
                    )
                )
                outstanding_native_counter()
                publish_partial_if_any()
                raise
            except Exception as exc:  # noqa: BLE001 - scorer failure is recorded
                message = _bounded_error_message(f"{type(exc).__name__}: {exc}")
                accounting["calls_failed"] += 1
                if production_mode:
                    accounting["real_scorer_calls"] -= 1
                _ledger_call(
                    ledger.finalize_call,
                    entry.ledger_id,
                    status="FAILED",
                    error_code="SCORER_RAISED",
                    error_message=message,
                    failure_class=FAILED_CALL,
                )
                rows.append(
                    _make_failed_row(
                        prepared,
                        proposal_index=proposal_index,
                        sequence=sequence,
                        error_code="SCORER_RAISED",
                        error_message=message,
                        real_scorer_called=False,
                        call_ledger_id=entry.ledger_id,
                        scorer_kind=(
                            "ChemistryPoseScorerV1" if production_mode else "mock"
                        ),
                        native_called=False,
                    )
                )
                outstanding_native_counter()
                publish_partial_if_any()
                raise

            contract_message: str | None = None
            if not isinstance(score_result, ScoreResult):
                contract_message = "scorer did not return a ScoreResult"
            elif production_mode:
                contract_message = _production_result_contract_violation(
                    prepared_target, prepared, score_result
                )
            if contract_message is not None:
                message = contract_message
                accounting["calls_failed"] += 1
                accounting["calls_contract_violations"] += 1
                if production_mode:
                    accounting["real_scorer_calls"] -= 1
                _ledger_call(
                    ledger.finalize_call,
                    entry.ledger_id,
                    status="FAILED",
                    error_code="SCORE_CONTRACT_VIOLATION",
                    error_message=message,
                    failure_class=FAILED_CALL,
                )
                rows.append(
                    _make_failed_row(
                        prepared,
                        proposal_index=proposal_index,
                        sequence=sequence,
                        error_code="SCORE_CONTRACT_VIOLATION",
                        error_message=message,
                        real_scorer_called=False,
                        call_ledger_id=entry.ledger_id,
                        scorer_kind=(
                            "ChemistryPoseScorerV1" if production_mode else "mock"
                        ),
                        native_called=False,
                    )
                )
                outstanding_native_counter()
                publish_partial_if_any()
                raise Sf1ScorerError("SCORE_CONTRACT_VIOLATION", message)

            _ledger_call(
                ledger.finalize_call,
                entry.ledger_id,
                status="SUCCEEDED",
            )
            accounting["calls_completed"] += 1
            rows.append(
                _make_scored_row(
                    prepared,
                    proposal_index=proposal_index,
                    result=score_result,
                    sequence=sequence,
                    call_ledger_id=entry.ledger_id,
                )
            )
            check_resources_and_publish_on_limit()

        final_snapshot = monitor.snapshot()
        outstanding_native_counter()
        result = build_result(final_snapshot)
        published = verify_and_publish_result(result, strict=True)
        return replace(result, result_sha256=published["result_sha256"])
    finally:
        if started:
            monitor.stop()


def load_execution_approval(path: str | os.PathLike[str]) -> Sf1ExecutionApproval:
    """Load a JSON approval artifact; malformed artifacts fail as APPROVAL_INVALID."""

    target = Path(path)
    try:
        text = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise ApprovalMismatchError(f"approval artifact is unreadable: {exc}") from exc
    return Sf1ExecutionApproval.from_json(text)
