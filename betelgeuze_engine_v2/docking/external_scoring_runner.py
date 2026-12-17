"""Approval-gated external scoring runner (R7-SF Wave 3, synthetic/mock/dry-run).

This is the separate runner entry point.  It is distinct from the Wave 2 blocked
connector and requires an explicit :class:`ScoringRunApproval` object bound to the
runner contract, scope, target, candidate set, identities, call cap, and validity
window.  Without a valid approval it raises a typed :class:`ScoringRunnerError`.

Two scopes are supported:

* ``SF-0`` runs the deterministic mock scorer against synthetic candidates.  It
  performs zero real-scorer calls.
* ``SF-1`` prepares validated real-scorer invocation requests and call plans for one
  target/four candidates/max four calls, recording every row and the approval
  consumption.  It never invokes the real scorer: prepared requests carry
  ``authorization_status="NOT_APPROVED_FOR_REAL_CALL"`` and the explicit
  :func:`attempt_real_scorer_call` guard always raises
  :class:`RealScorerCallBlockedError`.

The ledger is single-use per approval and survives failures, so a consumed approval
can never be replayed.  Every requested candidate keeps exactly one receipt and the
denominator is always preserved.  Deterministic duplicate pose handling uses the
canonical coordinate-evidence digest: the first occurrence is the representative,
later duplicates are ``NOT_RUN`` / ``NOT_SCORED`` with code ``DUPLICATE_POSE``.

No real receptor/ligand load, authority construction, scorer instantiation, or
scoring run occurs in this module.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import numbers
import os
import re
import struct
import tempfile
import threading
import uuid
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .external_pose_adapter import (
    ORIGINAL_POSE,
    SUCCESSOR,
    ExternalPoseAdapterError,
    ExternalPoseInput,
    adapt_external_pose,
)
from .external_scorer_connector import (
    CONTEXT_MISMATCH,
    SCORER_CONFIG_MISMATCH,
    SCORER_IDENTITY_MISMATCH,
    CandidateScorerBinding,
    ChemistryPoseScorerV1InterfaceFacts,
    ExternalScorerCallPlan,
    ExternalScorerConnectorError,
    RealScorerCallBlockedError,
    build_real_scorer_call_plan,
    verify_connector_backend_identity,
    verify_proposal_for_real_scorer,
    verify_real_scorer_binding,
)
from .external_scoring_batch import (
    CALL_CAP_EXCEEDED,
    FAILED,
    NON_FINITE_SCORE,
    NOT_RUN,
    NOT_SCORED,
    PASS,
    SCORE_CONTRACT_VIOLATION,
    SCORED,
    SCORE_FAILED,
    SCORER_CONTRACT_VIOLATION,
    SCORER_RAISED,
    ExternalScoringBatchInput,
    validate_external_scorer,
)
from .external_scoring_context import (
    ExternalScoringContext,
    ExternalScoringContextMismatch,
)
from .proposals import DockingProposal

__all__ = [
    "APPROVAL_CONTRACT",
    "APPROVAL_DIGEST_MISMATCH",
    "FAILED_CALL",
    "FAILED_PERSISTENCE",
    "FAILED_PRE_CALL",
    "LEDGER_STATE_COMPLETED",
    "LEDGER_STATE_FAILED",
    "LEDGER_STATE_NOT_RUN",
    "LEDGER_STATE_STARTED",
    "PERSISTENT_CALL_RECORD_CONTRACT",
    "PERSISTENT_FAILURE_CLASSES",
    "PERSISTENT_LEDGER_CONTRACT",
    "PERSISTENT_LEDGER_STATES",
    "PersistentCallLedgerEntry",
    "PersistentScoringCallLedger",
    "APPROVAL_EXPIRED",
    "APPROVAL_INVALID",
    "APPROVAL_MAX_CALLS_INVALID",
    "APPROVAL_NOT_YET_VALID",
    "APPROVAL_REQUIRED",
    "APPROVAL_REUSED",
    "APPROVAL_LEDGER_MISMATCH",
    "APPROVAL_LEDGER_ROOT_REQUIRED",
    "APPROVAL_BINDING_STORE_MISMATCH",
    "APPROVAL_BINDING_STORE_MISSING",
    "APPROVAL_BINDING_STORE_KIND_MISMATCH",
    "APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED",
    "SF1C_APPROVAL_BINDING_STORE_KINDS",
    "approval_ledger_binding_directory",
    "approval_binding_store_base_directory",
    "approval_binding_store_directory",
    "approval_binding_store_kind",
    "require_production_approval_binding_store",
    "approval_ledger_root_sha256",
    "initialize_approval_binding_store",
    "read_approval_binding_store_identity",
    "verify_approval_binding_store_identity",
    "check_approval_ledger_binding",
    "ensure_approval_ledger_binding",
    "SF1C_APPROVAL_LEDGER_BINDING_CONTRACT",
    "SF1C_APPROVAL_BINDING_STORE_CONTRACT",
    "SF1C_APPROVAL_BINDING_STORE_FILENAME",
    "SF1C_APPROVAL_BINDING_STORE_SYNTHETIC_SUBDIR",
    "SF1C_APPROVAL_BINDING_STORE_PRODUCTION_SUBDIR",
    "SF1C_APPROVAL_LEDGER_BINDING_DIRNAME",
    "SF1C_APPROVAL_LEDGER_BINDING_ENV",
    "APPROVAL_SCOPE_MISMATCH",
    "APPROVAL_TIME_INVALID",
    "APPROVAL_TARGET_MISMATCH",
    "APPROVAL_CANDIDATE_SET_MISMATCH",
    "APPROVAL_CONTEXT_MISMATCH",
    "APPROVAL_BINDING_MISMATCH",
    "APPROVAL_BACKEND_MISMATCH",
    "APPROVAL_SOURCE_MISMATCH",
    "APPROVAL_CONFIG_MISMATCH",
    "CALL_CANCELLED",
    "CALL_LEDGER_CONTRACT",
    "CALL_LEDGER_DUPLICATE_CALL",
    "CALL_LEDGER_ENTRY_UNKNOWN",
    "CALL_LEDGER_STATUSES",
    "DUPLICATE_POSE",
    "MAX_APPROVAL_CALLS",
    "RECEIPT_CONTRACT",
    "REQUEST_CONTRACT",
    "RUNNER_CONTRACT",
    "RUNNER_SCORER_REQUIRED",
    "RUN_REPORT_CONTRACT",
    "SF0_SCOPE",
    "SF1_MAX_CALLS",
    "SF1_SCOPE",
    "STAGE_CAP",
    "STAGE_DUPLICATE",
    "STAGE_PLAN",
    "STAGE_PREP",
    "STAGE_SCORE",
    "APPROVAL_REUSED",
    "ApprovalConsumption",
    "CallLedgerEntry",
    "ExternalScoringRunner",
    "LedgerStorageError",
    "RealScorerInvocationRequest",
    "RunnerScoreReceipt",
    "ScoringCallCancelled",
    "ScoringCallLedger",
    "ScoringRunApproval",
    "ScoringRunResult",
    "ScoringRunnerError",
    "attempt_real_scorer_call",
    "binding_identity_sha256",
    "build_real_scorer_invocation_request",
    "candidate_set_sha256",
    "verify_scoring_run_approval",
]

RUNNER_CONTRACT = "r7-sf-external-scoring-runner/1.0.0"
APPROVAL_CONTRACT = "r7-sf-external-scoring-run-approval/1.0.0"
CALL_LEDGER_CONTRACT = "r7-sf-external-scoring-call-ledger/1.0.0"
PERSISTENT_LEDGER_CONTRACT = "r7-sf-external-scoring-persistent-ledger/1.0.0"
PERSISTENT_CALL_RECORD_CONTRACT = (
    "r7-sf-external-scoring-persistent-call/1.0.0"
)
RECEIPT_CONTRACT = "r7-sf-external-scoring-run-receipt/1.0.0"
REQUEST_CONTRACT = "r7-sf-external-scoring-real-request/1.0.0"
RUN_REPORT_CONTRACT = "r7-sf-external-scoring-run-report/1.0.0"

SF0_SCOPE = "SF-0"
SF1_SCOPE = "SF-1"
RUN_SCOPES = frozenset({SF0_SCOPE, SF1_SCOPE})
SF1_MAX_CALLS = 4
MAX_APPROVAL_CALLS = 64

STAGE_PREP = "PREP"
STAGE_SCORE = "SCORE"
STAGE_PLAN = "PLAN"
STAGE_DUPLICATE = "DUPLICATE"
STAGE_CAP = "CAP"
RUN_STAGES = frozenset(
    {STAGE_PREP, STAGE_SCORE, STAGE_PLAN, STAGE_DUPLICATE, STAGE_CAP}
)

APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
APPROVAL_INVALID = "APPROVAL_INVALID"
APPROVAL_SCOPE_MISMATCH = "APPROVAL_SCOPE_MISMATCH"
APPROVAL_TARGET_MISMATCH = "APPROVAL_TARGET_MISMATCH"
APPROVAL_CANDIDATE_SET_MISMATCH = "APPROVAL_CANDIDATE_SET_MISMATCH"
APPROVAL_CONTEXT_MISMATCH = "APPROVAL_CONTEXT_MISMATCH"
APPROVAL_BINDING_MISMATCH = "APPROVAL_BINDING_MISMATCH"
APPROVAL_BACKEND_MISMATCH = "APPROVAL_BACKEND_MISMATCH"
APPROVAL_SOURCE_MISMATCH = "APPROVAL_SOURCE_MISMATCH"
APPROVAL_CONFIG_MISMATCH = "APPROVAL_CONFIG_MISMATCH"
APPROVAL_DIGEST_MISMATCH = "APPROVAL_DIGEST_MISMATCH"
APPROVAL_REUSED = "APPROVAL_REUSED"
APPROVAL_LEDGER_MISMATCH = "APPROVAL_LEDGER_MISMATCH"
APPROVAL_LEDGER_ROOT_REQUIRED = "APPROVAL_LEDGER_ROOT_REQUIRED"
APPROVAL_BINDING_STORE_MISMATCH = "APPROVAL_BINDING_STORE_MISMATCH"
APPROVAL_BINDING_STORE_MISSING = "APPROVAL_BINDING_STORE_MISSING"
APPROVAL_BINDING_STORE_KIND_MISMATCH = "APPROVAL_BINDING_STORE_KIND_MISMATCH"
APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED = (
    "APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED"
)
SF1C_APPROVAL_LEDGER_BINDING_CONTRACT = (
    "r7-sf1c-approval-ledger-binding/1.0.0"
)
SF1C_APPROVAL_BINDING_STORE_CONTRACT = (
    "r7-sf1c-approval-binding-store/1.0.0"
)
SF1C_APPROVAL_BINDING_STORE_FILENAME = "store.json"
SF1C_APPROVAL_BINDING_STORE_SYNTHETIC_SUBDIR = "synthetic"
SF1C_APPROVAL_BINDING_STORE_PRODUCTION_SUBDIR = "production"
SF1C_APPROVAL_BINDING_STORE_KINDS = frozenset(
    {
        SF1C_APPROVAL_BINDING_STORE_SYNTHETIC_SUBDIR,
        SF1C_APPROVAL_BINDING_STORE_PRODUCTION_SUBDIR,
    }
)
SF1C_APPROVAL_LEDGER_BINDING_DIRNAME = ".sf1c-approval-ledger-bindings"
SF1C_APPROVAL_LEDGER_BINDING_ENV = "BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY"
APPROVAL_MAX_CALLS_INVALID = "APPROVAL_MAX_CALLS_INVALID"
APPROVAL_TIME_INVALID = "APPROVAL_TIME_INVALID"
APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
APPROVAL_NOT_YET_VALID = "APPROVAL_NOT_YET_VALID"
RUNNER_SCORER_REQUIRED = "RUNNER_SCORER_REQUIRED"

APPROVAL_CODES = frozenset(
    {
        APPROVAL_REQUIRED,
        APPROVAL_INVALID,
        APPROVAL_SCOPE_MISMATCH,
        APPROVAL_TARGET_MISMATCH,
        APPROVAL_CANDIDATE_SET_MISMATCH,
        APPROVAL_CONTEXT_MISMATCH,
        APPROVAL_BINDING_MISMATCH,
        APPROVAL_BACKEND_MISMATCH,
        APPROVAL_SOURCE_MISMATCH,
        APPROVAL_CONFIG_MISMATCH,
        APPROVAL_DIGEST_MISMATCH,
        APPROVAL_REUSED,
        APPROVAL_LEDGER_MISMATCH,
        APPROVAL_LEDGER_ROOT_REQUIRED,
        APPROVAL_BINDING_STORE_MISMATCH,
        APPROVAL_BINDING_STORE_MISSING,
        APPROVAL_BINDING_STORE_KIND_MISMATCH,
        APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
        APPROVAL_MAX_CALLS_INVALID,
        APPROVAL_TIME_INVALID,
        APPROVAL_EXPIRED,
        APPROVAL_NOT_YET_VALID,
    }
)

CALL_LEDGER_STATUSES = frozenset({"ATTEMPTED", "SUCCEEDED", "FAILED", "CANCELLED"})
CALL_LEDGER_FINAL_STATUSES = frozenset({"SUCCEEDED", "FAILED", "CANCELLED"})
LEDGER_STATE_STARTED = "started"
LEDGER_STATE_COMPLETED = "completed"
LEDGER_STATE_FAILED = "failed"
LEDGER_STATE_NOT_RUN = "not_run"
PERSISTENT_LEDGER_STATES = frozenset(
    {
        LEDGER_STATE_STARTED,
        LEDGER_STATE_COMPLETED,
        LEDGER_STATE_FAILED,
        LEDGER_STATE_NOT_RUN,
    }
)
FAILED_PRE_CALL = "FAILED_PRE_CALL"
FAILED_CALL = "FAILED_CALL"
FAILED_PERSISTENCE = "FAILED_PERSISTENCE"
PERSISTENT_FAILURE_CLASSES = frozenset(
    {FAILED_PRE_CALL, FAILED_CALL, FAILED_PERSISTENCE}
)
CALL_CANCELLED = "CALL_CANCELLED"
CALL_LEDGER_ENTRY_UNKNOWN = "CALL_LEDGER_ENTRY_UNKNOWN"
CALL_LEDGER_DUPLICATE_CALL = "CALL_LEDGER_DUPLICATE_CALL"
DUPLICATE_POSE = "DUPLICATE_POSE"

_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_TARGET_RE = re.compile(r"[0-9][0-9a-z]{3}\Z")


class ScoringRunnerError(ValueError):
    """Typed approval, call-boundary, ledger, or runner-contract failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class LedgerStorageError(ScoringRunnerError):
    """The ledger's on-disk layout is unusable (not a duplicate approval).

    Raised when a ledger directory (for example ``<ledger-root>/claims``) exists
    as a regular file or cannot be created.  This is a persistence failure, never
    an :data:`APPROVAL_REUSED` signal: no approval was consumed and no call may be
    attempted until the storage layout is repaired.
    """

    def __init__(self, message: str, *, code: str = FAILED_PERSISTENCE) -> None:
        super().__init__(code, message)


class ScoringCallCancelled(Exception):
    """A mock/test scorer seam may raise this to record a cancelled call."""


def _digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _score_hex(score: float) -> str:
    return struct.pack(">d", float(score)).hex()


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and _SHA256_RE.fullmatch(value) is not None


def _is_token(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and not any(character.isspace() for character in value)
    )


def _require_sha256(value: object, *, name: str, code: str = APPROVAL_INVALID) -> str:
    if not _is_sha256(value):
        raise ScoringRunnerError(code, f"{name} must be lowercase 64-hex sha256")
    return value  # type: ignore[return-value]


def _require_token(value: object, *, name: str, code: str = APPROVAL_INVALID) -> str:
    if not _is_token(value):
        raise ScoringRunnerError(code, f"{name} must be a non-empty token")
    return value  # type: ignore[return-value]


def _require_target_id(value: object, *, name: str = "target_id") -> str:
    if not isinstance(value, str) or _TARGET_RE.fullmatch(value) is None:
        raise ScoringRunnerError(APPROVAL_INVALID, f"{name} must be a pdb id")
    return value


def _parse_utc(value: object, *, name: str) -> datetime:
    if not isinstance(value, str):
        raise ScoringRunnerError(APPROVAL_INVALID, f"{name} must be ISO UTC text")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ScoringRunnerError(APPROVAL_INVALID, f"{name} is not ISO datetime") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ScoringRunnerError(APPROVAL_INVALID, f"{name} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _canonical_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _resolve_now(now: object) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ScoringRunnerError(
            APPROVAL_TIME_INVALID, "now must be a timezone-aware datetime"
        )
    return now.astimezone(timezone.utc)


def binding_identity_sha256(binding: CandidateScorerBinding) -> str:
    if not isinstance(binding, CandidateScorerBinding):
        raise TypeError("binding must be CandidateScorerBinding")
    return _digest(binding.to_dict())


def candidate_set_sha256(batch: ExternalScoringBatchInput) -> str:
    """Deterministic digest of the ordered candidate geometry and identity set."""

    if not isinstance(batch, ExternalScoringBatchInput):
        raise TypeError("batch must be ExternalScoringBatchInput")
    return _digest(
        {
            "schema_id": "betelgeuze.r7_sf_external_candidate_set/1.0.0",
            "target_id": batch.target_id,
            "context_fingerprint_sha256": batch.context.fingerprint_sha256,
            "candidates": [
                {
                    "candidate_id": candidate.candidate_id,
                    "source_kind": candidate.source_kind,
                    "source_receipt_sha256": candidate.source_receipt_sha256,
                    "candidate_identity_sha256": candidate.candidate_identity_sha256,
                    "context_fingerprint_sha256": (
                        candidate.context_fingerprint_sha256
                    ),
                    "topology_sha256": candidate.topology_sha256,
                    "partial_charges_sha256": candidate.partial_charges_sha256,
                    "reference_sha256": candidate.reference_sha256,
                    "coordinate_frame_id": candidate.coordinate_frame_id,
                    "units": candidate.units,
                    "proposal_index": candidate.proposal_index,
                    "atom_mapping": (
                        list(candidate.atom_mapping)
                        if candidate.atom_mapping is not None
                        else None
                    ),
                    "coordinates": [
                        [float(coordinate) for coordinate in row]
                        for row in candidate.coordinates
                    ],
                    "elements": list(candidate.elements),
                }
                for candidate in batch.candidates
            ],
        }
    )


def approval_ledger_root_sha256(ledger_root: object) -> str:
    """Return the sha256 of the canonical absolute ledger root path.

    Symlinked or relative paths that resolve to the same directory share one
    identity, so a restart or a differently-spelled path cannot evade the
    single-root approval binding.
    """

    if ledger_root is None or str(ledger_root) == "":
        raise ScoringRunnerError(
            APPROVAL_INVALID, "ledger_root is required for approval binding"
        )
    try:
        canonical = os.path.realpath(
            os.path.abspath(os.path.join(os.fspath(ledger_root), "."))
        )
    except (TypeError, ValueError, OSError) as exc:
        raise ScoringRunnerError(
            APPROVAL_INVALID, f"ledger_root is not a usable path: {exc}"
        ) from exc
    return _digest({"ledger_root_realpath": canonical})


def approval_binding_store_kind(ledger_root: object) -> str:
    """Classify a ledger root as using the synthetic or production store.

    Ledger roots under the resolved system temporary directory are synthetic;
    every other root is production.  The classification is derived only from
    the canonical ledger-root path, never from mutable environment state, so
    the same ledger root always selects the same store kind.
    """

    try:
        root = Path(os.fspath(ledger_root))
    except TypeError as exc:
        raise ScoringRunnerError(
            APPROVAL_INVALID, "ledger_root must be path-like"
        ) from exc
    try:
        canonical = Path(os.path.realpath(os.path.abspath(os.fspath(root))))
        temp_root = Path(tempfile.gettempdir()).resolve()
    except (OSError, ValueError) as exc:
        raise ScoringRunnerError(
            APPROVAL_INVALID, f"ledger_root is not a usable path: {exc}"
        ) from exc
    if canonical.is_relative_to(temp_root):
        return SF1C_APPROVAL_BINDING_STORE_SYNTHETIC_SUBDIR
    return SF1C_APPROVAL_BINDING_STORE_PRODUCTION_SUBDIR


def _binding_store_kind_for_ledger_root(ledger_root: object) -> str:
    """Alias used where a public keyword parameter shadows the public name."""

    return approval_binding_store_kind(ledger_root)


def _require_binding_store_kind(
    kind: object,
    *,
    name: str = "approval_binding_store_kind",
    code: str = APPROVAL_BINDING_STORE_KIND_MISMATCH,
) -> str:
    if not isinstance(kind, str) or kind not in SF1C_APPROVAL_BINDING_STORE_KINDS:
        raise ScoringRunnerError(
            code,
            f"{name} must be one of: "
            + ", ".join(sorted(SF1C_APPROVAL_BINDING_STORE_KINDS)),
        )
    return kind


def _require_production_store_kind(kind: str) -> str:
    if kind != SF1C_APPROVAL_BINDING_STORE_PRODUCTION_SUBDIR:
        raise ScoringRunnerError(
            APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED,
            "production execution requires the production approval binding store",
        )
    return kind


def _check_binding_store_kind(
    actual_kind: str,
    *,
    expected_kind: object | None = None,
    require_production: bool = False,
) -> str:
    if expected_kind is not None:
        expected = _require_binding_store_kind(expected_kind)
        if actual_kind != expected:
            raise ScoringRunnerError(
                APPROVAL_BINDING_STORE_KIND_MISMATCH,
                "approval binding store kind does not match the expected kind",
            )
    if require_production:
        _require_production_store_kind(actual_kind)
    return actual_kind


def require_production_approval_binding_store(ledger_root: object) -> str:
    """Fail closed unless this ledger root selects the production store.

    ``approval_binding_store_kind`` is path-derived and never uses mutable
    environment state, so a temporary ledger root can never be promoted to the
    production store merely through an environment override.
    """

    return _require_production_store_kind(approval_binding_store_kind(ledger_root))


def approval_binding_store_base_directory(ledger_root: object) -> Path:
    """Base namespace that holds both the synthetic and production stores.

    ``BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY`` names this base directory only.
    The synthetic/production subdirectory is always appended afterwards, so an
    environment override cannot collapse the two stores into one namespace.
    """

    override = os.environ.get(SF1C_APPROVAL_LEDGER_BINDING_ENV)
    if override:
        return Path(override)
    kind = approval_binding_store_kind(ledger_root)
    if kind == SF1C_APPROVAL_BINDING_STORE_SYNTHETIC_SUBDIR:
        return (
            Path(tempfile.gettempdir()).resolve()
            / "betelgeuze-sf1c-approval-ledger-bindings"
        )
    state_root = os.environ.get("XDG_STATE_HOME")
    if state_root:
        base = Path(state_root)
    else:
        base = Path.home() / ".local" / "state"
    return base / "betelgeuze" / "sf1c-approval-ledger-bindings"


def approval_binding_store_directory(ledger_root: object) -> Path:
    """Directory holding one ledger root's binding store (kind-specific)."""

    kind = approval_binding_store_kind(ledger_root)
    return approval_binding_store_base_directory(ledger_root) / kind


def approval_ledger_binding_directory(ledger_root: object) -> Path:
    """Directory holding durable approval -> ledger-root bindings.

    Bindings must be shared across *all* ledger roots of the same kind, not
    only siblings under one parent, otherwise the same approval can be replayed
    through an unrelated directory.  The namespace is anchored to a durable
    per-user state directory (or the explicit environment override) and split
    into deterministic ``synthetic`` and ``production`` subdirectories; the
    latter store is never consulted for temporary/synthetic ledger roots.
    """

    return approval_binding_store_directory(ledger_root)


def _approval_binding_store_identity(
    *,
    ledger_root: object,
    directory: Path,
    payload: object,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ScoringRunnerError(
            APPROVAL_BINDING_STORE_MISMATCH,
            "approval binding store metadata must be an object",
        )
    if payload.get("contract") != SF1C_APPROVAL_BINDING_STORE_CONTRACT:
        raise ScoringRunnerError(
            APPROVAL_BINDING_STORE_MISMATCH,
            "approval binding store contract is unknown",
        )
    store_id = payload.get("store_id")
    if not _is_token(store_id):
        raise ScoringRunnerError(
            APPROVAL_BINDING_STORE_MISMATCH,
            "approval binding store_id must be a non-empty token",
        )
    expected_kind = approval_binding_store_kind(ledger_root)
    if payload.get("store_kind") != expected_kind:
        raise ScoringRunnerError(
            APPROVAL_BINDING_STORE_MISMATCH,
            "approval binding store kind does not match the ledger root",
        )
    try:
        created = _parse_utc(payload.get("created_at_utc"), name="created_at_utc")
    except ScoringRunnerError as exc:
        raise ScoringRunnerError(
            APPROVAL_BINDING_STORE_MISMATCH,
            f"approval binding store created_at_utc is invalid: {exc.message}",
        ) from exc
    canonical = os.path.realpath(os.fspath(directory))
    identity: dict[str, Any] = {
        "contract": SF1C_APPROVAL_BINDING_STORE_CONTRACT,
        "store_id": store_id,
        "store_kind": expected_kind,
        "store_dir": canonical,
        "created_at_utc": _canonical_utc(created),
    }
    identity["store_sha256"] = _digest(identity)
    return identity


def initialize_approval_binding_store(
    ledger_root: object,
    *,
    now: datetime | None = None,
    create: bool = True,
    expected_kind: object | None = None,
    require_production: bool = False,
) -> dict[str, Any] | None:
    """Create or read the durable binding store identity for one ledger root.

    The metadata record is ``store.json`` inside the kind-specific binding
    store directory and contains a random ``store_id``.  Its identity digest
    (``store_sha256``) covers the contract, store id, store kind, and canonical
    store directory, so moving or replacing the store changes the identity.
    With ``create=False`` this is read-only and returns ``None`` when the store
    metadata is absent.  ``expected_kind``/``require_production`` are checked
    from the ledger-root path *before* any directory or metadata is created.
    """

    actual_kind = _check_binding_store_kind(
        approval_binding_store_kind(ledger_root),
        expected_kind=expected_kind,
        require_production=require_production,
    )
    current = _resolve_now(now)
    directory = approval_binding_store_directory(ledger_root)
    path = directory / SF1C_APPROVAL_BINDING_STORE_FILENAME
    if not create:
        if not path.exists():
            return None
        return read_approval_binding_store_identity(
            ledger_root,
            expected_kind=actual_kind,
            require_production=require_production,
        )
    kind = actual_kind
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if not directory.is_dir():
            raise NotADirectoryError(str(directory))
    except OSError as exc:
        raise ScoringRunnerError(
            FAILED_PERSISTENCE,
            f"cannot create approval binding store directory: {type(exc).__name__}: {exc}",
        ) from exc
    lock_path = directory / ".store.lock"
    try:
        handle = open(lock_path, "a+b")
    except OSError as exc:
        raise ScoringRunnerError(
            FAILED_PERSISTENCE,
            f"cannot open approval binding store lock: {type(exc).__name__}: {exc}",
        ) from exc
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot lock approval binding store: {type(exc).__name__}: {exc}",
            ) from exc
        if path.exists():
            return read_approval_binding_store_identity(
                ledger_root,
                expected_kind=actual_kind,
                require_production=require_production,
            )
        payload = {
            "contract": SF1C_APPROVAL_BINDING_STORE_CONTRACT,
            "store_id": uuid.uuid4().hex,
            "store_kind": kind,
            "created_at_utc": _canonical_utc(current),
        }
        try:
            with open(path, "x", encoding="utf-8") as out:
                json.dump(payload, out, sort_keys=True, indent=2, ensure_ascii=True)
                out.write("\n")
                out.flush()
                os.fsync(out.fileno())
        except FileExistsError:
            return read_approval_binding_store_identity(
                ledger_root,
                expected_kind=actual_kind,
                require_production=require_production,
            )
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot persist approval binding store metadata: {type(exc).__name__}: {exc}",
            ) from exc
        try:
            _fsync_directory(directory)
        except OSError:
            pass
        return _approval_binding_store_identity(
            ledger_root=ledger_root, directory=directory, payload=payload
        )
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        handle.close()


def read_approval_binding_store_identity(
    ledger_root: object,
    *,
    expected_kind: object | None = None,
    require_production: bool = False,
) -> dict[str, Any]:
    """Read-only verification of the approved binding store identity.

    Never creates directories or metadata.  A missing, unreadable, corrupt, or
    wrong-kind store record fails closed.  An explicit expected kind or a
    production requirement is checked against the path-derived store kind
    before the read, so a synthetic approval cannot be replayed through a
    production-classified store.
    """

    _check_binding_store_kind(
        approval_binding_store_kind(ledger_root),
        expected_kind=expected_kind,
        require_production=require_production,
    )
    directory = approval_binding_store_directory(ledger_root)
    path = directory / SF1C_APPROVAL_BINDING_STORE_FILENAME
    if not path.exists():
        raise ScoringRunnerError(
            APPROVAL_BINDING_STORE_MISSING,
            "approval binding store metadata is missing",
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ScoringRunnerError(
            APPROVAL_BINDING_STORE_MISMATCH,
            f"approval binding store metadata is unreadable: {type(exc).__name__}: {exc}",
        ) from exc
    return _approval_binding_store_identity(
        ledger_root=ledger_root, directory=directory, payload=payload
    )


def verify_approval_binding_store_identity(
    ledger_root: object,
    expected_approval_binding_store_sha256: object,
    *,
    expected_kind: object | None = None,
    require_production: bool = False,
) -> dict[str, Any]:
    """Fail closed unless the current store matches the approved identity.

    The approved digest is the ``store_sha256`` recorded when the approval was
    created (or bound).  A different store directory, a replaced store id,
    missing/corrupt store metadata, or a store kind that is not the expected
    kind all fail closed with an ``APPROVAL_*STORE*`` code.
    """

    _require_sha256(
        expected_approval_binding_store_sha256,
        name="approval_binding_store_sha256",
        code=APPROVAL_BINDING_STORE_MISMATCH,
    )
    identity = read_approval_binding_store_identity(
        ledger_root,
        expected_kind=expected_kind,
        require_production=require_production,
    )
    if identity["store_sha256"] != expected_approval_binding_store_sha256:
        raise ScoringRunnerError(
            APPROVAL_BINDING_STORE_MISMATCH,
            "approval binding store identity does not match the approved store",
        )
    return identity


def _read_approval_ledger_binding(
    approval_digest_sha256: str, ledger_root: object
) -> dict[str, Any] | None:
    _require_sha256(approval_digest_sha256, name="approval_digest_sha256")
    directory = approval_ledger_binding_directory(ledger_root)
    path = directory / f"{approval_digest_sha256}.json"
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ScoringRunnerError(
            FAILED_PERSISTENCE,
            f"approval ledger binding record is unreadable: {type(exc).__name__}: {exc}",
        ) from exc
    if not isinstance(payload, dict):
        raise ScoringRunnerError(
            FAILED_PERSISTENCE, "approval ledger binding record must be an object"
        )
    if payload.get("contract") != SF1C_APPROVAL_LEDGER_BINDING_CONTRACT:
        raise ScoringRunnerError(
            FAILED_PERSISTENCE, "approval ledger binding contract is unknown"
        )
    if payload.get("approval_digest_sha256") != approval_digest_sha256:
        raise ScoringRunnerError(
            FAILED_PERSISTENCE,
            "approval ledger binding record digest does not match its filename",
        )
    recorded = payload.get("ledger_root_sha256")
    _require_sha256(recorded, name="ledger_root_sha256", code=FAILED_PERSISTENCE)
    recorded_store = payload.get("approval_binding_store_sha256")
    _require_sha256(
        recorded_store,
        name="approval_binding_store_sha256",
        code=FAILED_PERSISTENCE,
    )
    _require_binding_store_kind(
        payload.get("approval_binding_store_kind"),
        code=FAILED_PERSISTENCE,
    )
    return payload


def check_approval_ledger_binding(
    approval_digest_sha256: str,
    ledger_root: object,
    *,
    expected_approval_binding_store_sha256: object | None = None,
    expected_approval_binding_store_kind: object | None = None,
    require_production_binding_store: bool = False,
) -> dict[str, Any] | None:
    """Fail closed when an approval was durably bound elsewhere.

    Read-only: it never creates the binding directory, so a refused approval
    leaves no ledger-side or binding-side artifact behind.  When the caller
    supplies the approved binding-store identity or kind it must match both the
    current store and the durable binding record.  A synthetic store is refused
    when ``require_production_binding_store`` is true.  A different ledger root
    still raises ``APPROVAL_LEDGER_MISMATCH`` so C2 diagnostics stay stable.
    """

    _check_binding_store_kind(
        approval_binding_store_kind(ledger_root),
        expected_kind=expected_approval_binding_store_kind,
        require_production=require_production_binding_store,
    )
    payload = _read_approval_ledger_binding(approval_digest_sha256, ledger_root)
    identity = None
    if expected_approval_binding_store_sha256 is not None:
        identity = verify_approval_binding_store_identity(
            ledger_root,
            expected_approval_binding_store_sha256,
            expected_kind=expected_approval_binding_store_kind,
            require_production=require_production_binding_store,
        )
    if payload is None:
        return None
    current = approval_ledger_root_sha256(ledger_root)
    if payload["ledger_root_sha256"] != current:
        raise ScoringRunnerError(
            APPROVAL_LEDGER_MISMATCH,
            "approval is durably bound to a different ledger root",
        )
    if identity is None:
        identity = read_approval_binding_store_identity(
            ledger_root,
            expected_kind=expected_approval_binding_store_kind,
            require_production=require_production_binding_store,
        )
    if payload["approval_binding_store_sha256"] != identity["store_sha256"]:
        raise ScoringRunnerError(
            APPROVAL_BINDING_STORE_MISMATCH,
            "approval is durably bound to a different binding store",
        )
    if payload["approval_binding_store_kind"] != identity["store_kind"]:
        raise ScoringRunnerError(
            APPROVAL_BINDING_STORE_KIND_MISMATCH,
            "approval is durably bound to a different binding store kind",
        )
    return payload


def ensure_approval_ledger_binding(
    approval_digest_sha256: str,
    ledger_root: object,
    *,
    run_id: str,
    now: datetime,
    expected_approval_binding_store_sha256: object | None = None,
    expected_approval_binding_store_kind: object | None = None,
    require_production_binding_store: bool = False,
) -> dict[str, Any]:
    """Durably bind one approval digest to one canonical ledger root.

    Called under a file lock with exclusive-create semantics, so two processes
    or two roots racing for the same approval produce exactly one binding and
    the loser fails closed with ``APPROVAL_LEDGER_MISMATCH``.  The binding file
    is never removed after a claim, mirroring the ledger claim's durability.
    Both the store identity digest and the store kind are recorded, and a
    synthetic store is refused when ``require_production_binding_store`` is
    true.
    """

    _require_sha256(approval_digest_sha256, name="approval_digest_sha256")
    _require_token(run_id, name="run_id")
    _check_binding_store_kind(
        approval_binding_store_kind(ledger_root),
        expected_kind=expected_approval_binding_store_kind,
        require_production=require_production_binding_store,
    )
    current = _resolve_now(now)
    current_root = approval_ledger_root_sha256(ledger_root)
    if expected_approval_binding_store_sha256 is not None:
        identity = verify_approval_binding_store_identity(
            ledger_root,
            expected_approval_binding_store_sha256,
            expected_kind=expected_approval_binding_store_kind,
            require_production=require_production_binding_store,
        )
    else:
        # Legacy direct claims did not carry a store identity; create/read the
        # durable store record now so the binding still names a concrete store.
        identity = initialize_approval_binding_store(
            ledger_root,
            now=current,
            expected_kind=expected_approval_binding_store_kind,
            require_production=require_production_binding_store,
        )
        if identity is None:  # pragma: no cover - create=True cannot return None
            raise ScoringRunnerError(
                FAILED_PERSISTENCE, "approval binding store was not initialized"
            )
    store_sha256 = identity["store_sha256"]
    store_kind = identity["store_kind"]
    directory = approval_ledger_binding_directory(ledger_root)
    path = directory / f"{approval_digest_sha256}.json"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if not directory.is_dir():
            raise NotADirectoryError(str(directory))
    except OSError as exc:
        raise ScoringRunnerError(
            FAILED_PERSISTENCE,
            f"cannot create approval binding directory: {type(exc).__name__}: {exc}",
        ) from exc
    lock_path = directory / ".binding.lock"
    try:
        handle = open(lock_path, "a+b")
    except OSError as exc:
        raise ScoringRunnerError(
            FAILED_PERSISTENCE,
            f"cannot open approval binding lock: {type(exc).__name__}: {exc}",
        ) from exc
    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot lock approval binding registry: {type(exc).__name__}: {exc}",
            ) from exc
        payload = _read_approval_ledger_binding(approval_digest_sha256, ledger_root)
        if payload is not None:
            if payload["ledger_root_sha256"] != current_root:
                raise ScoringRunnerError(
                    APPROVAL_LEDGER_MISMATCH,
                    "approval is durably bound to a different ledger root",
                )
            if payload["approval_binding_store_sha256"] != store_sha256:
                raise ScoringRunnerError(
                    APPROVAL_BINDING_STORE_MISMATCH,
                    "approval is durably bound to a different binding store",
                )
            if payload["approval_binding_store_kind"] != store_kind:
                raise ScoringRunnerError(
                    APPROVAL_BINDING_STORE_KIND_MISMATCH,
                    "approval is durably bound to a different binding store kind",
                )
            return payload
        payload = {
            "contract": SF1C_APPROVAL_LEDGER_BINDING_CONTRACT,
            "approval_digest_sha256": approval_digest_sha256,
            "ledger_root_sha256": current_root,
            "approval_binding_store_sha256": store_sha256,
            "approval_binding_store_kind": store_kind,
            "run_id": run_id,
            "bound_at_utc": _canonical_utc(current),
        }
        try:
            with open(path, "x", encoding="utf-8") as out:
                json.dump(payload, out, sort_keys=True, indent=2, ensure_ascii=True)
                out.write("\n")
                out.flush()
                os.fsync(out.fileno())
        except FileExistsError:
            existing = _read_approval_ledger_binding(
                approval_digest_sha256, ledger_root
            )
            if existing is None or existing["ledger_root_sha256"] != current_root:
                raise ScoringRunnerError(
                    APPROVAL_LEDGER_MISMATCH,
                    "approval is durably bound to a different ledger root",
                ) from None
            if existing["approval_binding_store_sha256"] != store_sha256:
                raise ScoringRunnerError(
                    APPROVAL_BINDING_STORE_MISMATCH,
                    "approval is durably bound to a different binding store",
                ) from None
            if existing["approval_binding_store_kind"] != store_kind:
                raise ScoringRunnerError(
                    APPROVAL_BINDING_STORE_KIND_MISMATCH,
                    "approval is durably bound to a different binding store kind",
                ) from None
            return existing
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot persist approval ledger binding: {type(exc).__name__}: {exc}",
            ) from exc
        try:
            _fsync_directory(directory)
        except OSError:
            pass
        return payload
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        handle.close()


@dataclass(frozen=True)
class ScoringRunApproval:
    """Explicit single-use approval artifact for one runner scope and batch.

    The digest is an integrity digest of the payload, not a cryptographic signature:
    this in-process object is the artifact supplied by the caller.  Verification is
    deterministic and rechecks the digest, all identity bindings, cap, and window.
    """

    approval_id: str
    scope: str
    target_id: str
    candidate_set_sha256: str
    context_fingerprint_sha256: str
    binding_sha256: str
    backend_id: str
    implementation_source_sha256: str
    scorer_config_fingerprint_sha256: str
    max_calls: int
    issued_at_utc: str
    expires_at_utc: str
    contract: str = APPROVAL_CONTRACT
    approval_digest_sha256: str | None = None
    approval_binding_store_sha256: str | None = None
    approval_binding_store_kind: str | None = None

    def __post_init__(self) -> None:
        if self.contract != APPROVAL_CONTRACT:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "scoring run approval contract is unknown"
            )
        _require_token(self.approval_id, name="approval_id")
        if self.scope not in RUN_SCOPES:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "approval scope must be SF-0 or SF-1"
            )
        _require_target_id(self.target_id)
        for name in (
            "candidate_set_sha256",
            "context_fingerprint_sha256",
            "binding_sha256",
            "implementation_source_sha256",
            "scorer_config_fingerprint_sha256",
        ):
            _require_sha256(getattr(self, name), name=name)
        _require_token(self.backend_id, name="backend_id")
        if self.approval_binding_store_sha256 is not None:
            _require_sha256(
                self.approval_binding_store_sha256,
                name="approval_binding_store_sha256",
                code=APPROVAL_BINDING_STORE_MISMATCH,
            )
        if self.approval_binding_store_kind is not None:
            _require_binding_store_kind(
                self.approval_binding_store_kind,
                code=APPROVAL_BINDING_STORE_KIND_MISMATCH,
            )
            if self.approval_binding_store_sha256 is None:
                raise ScoringRunnerError(
                    APPROVAL_BINDING_STORE_MISMATCH,
                    "approval_binding_store_kind requires an approval binding store identity",
                )
        if type(self.max_calls) is not int or self.max_calls <= 0:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "max_calls must be a positive integer"
            )
        if self.max_calls > MAX_APPROVAL_CALLS:
            raise ScoringRunnerError(
                APPROVAL_MAX_CALLS_INVALID,
                f"max_calls must not exceed {MAX_APPROVAL_CALLS}",
            )
        issued = _parse_utc(self.issued_at_utc, name="issued_at_utc")
        expires = _parse_utc(self.expires_at_utc, name="expires_at_utc")
        if expires <= issued:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "expires_at_utc must be after issued_at_utc"
            )
        object.__setattr__(self, "issued_at_utc", _canonical_utc(issued))
        object.__setattr__(self, "expires_at_utc", _canonical_utc(expires))
        computed = self.computed_digest()
        supplied = self.approval_digest_sha256
        if supplied is None:
            object.__setattr__(self, "approval_digest_sha256", computed)
        elif supplied != computed:
            raise ScoringRunnerError(
                APPROVAL_DIGEST_MISMATCH,
                "supplied approval digest does not match the approval payload",
            )

    @classmethod
    def create(
        cls,
        *,
        approval_id: str,
        scope: str,
        target_id: str,
        candidate_set_sha256: str,
        context_fingerprint_sha256: str,
        binding_sha256: str,
        backend_id: str,
        implementation_source_sha256: str,
        scorer_config_fingerprint_sha256: str,
        max_calls: int,
        issued_at_utc: str,
        expires_at_utc: str,
        approval_binding_store_sha256: str | None = None,
        approval_binding_store_kind: str | None = None,
    ) -> "ScoringRunApproval":
        return cls(
            approval_id=approval_id,
            scope=scope,
            target_id=target_id,
            candidate_set_sha256=candidate_set_sha256,
            context_fingerprint_sha256=context_fingerprint_sha256,
            binding_sha256=binding_sha256,
            backend_id=backend_id,
            implementation_source_sha256=implementation_source_sha256,
            scorer_config_fingerprint_sha256=scorer_config_fingerprint_sha256,
            max_calls=max_calls,
            issued_at_utc=issued_at_utc,
            expires_at_utc=expires_at_utc,
            approval_binding_store_sha256=approval_binding_store_sha256,
            approval_binding_store_kind=approval_binding_store_kind,
        )

    def _payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "contract": self.contract,
            "approval_id": self.approval_id,
            "scope": self.scope,
            "target_id": self.target_id,
            "candidate_set_sha256": self.candidate_set_sha256,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "binding_sha256": self.binding_sha256,
            "backend_id": self.backend_id,
            "implementation_source_sha256": self.implementation_source_sha256,
            "scorer_config_fingerprint_sha256": self.scorer_config_fingerprint_sha256,
            "max_calls": self.max_calls,
            "issued_at_utc": self.issued_at_utc,
            "expires_at_utc": self.expires_at_utc,
        }
        if self.approval_binding_store_sha256 is not None:
            payload["approval_binding_store_sha256"] = (
                self.approval_binding_store_sha256
            )
        if self.approval_binding_store_kind is not None:
            payload["approval_binding_store_kind"] = self.approval_binding_store_kind
        return payload

    def computed_digest(self) -> str:
        return _digest(self._payload())

    @property
    def issued_at(self) -> datetime:
        return _parse_utc(self.issued_at_utc, name="issued_at_utc")

    @property
    def expires_at(self) -> datetime:
        return _parse_utc(self.expires_at_utc, name="expires_at_utc")

    def to_dict(self) -> dict[str, Any]:
        payload = self._payload()
        payload["approval_digest_sha256"] = self.approval_digest_sha256
        return payload


def verify_scoring_run_approval(
    approval: object | None,
    *,
    batch: ExternalScoringBatchInput,
    context: ExternalScoringContext,
    binding: CandidateScorerBinding,
    expected_scope: str,
    now: datetime | None = None,
) -> ScoringRunApproval:
    """Deterministically verify an approval against the exact run boundary."""

    if not isinstance(batch, ExternalScoringBatchInput):
        raise TypeError("batch must be ExternalScoringBatchInput")
    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if not isinstance(binding, CandidateScorerBinding):
        raise TypeError("binding must be CandidateScorerBinding")
    if expected_scope not in RUN_SCOPES:
        raise ScoringRunnerError(APPROVAL_SCOPE_MISMATCH, "runner scope is unknown")
    if approval is None:
        raise ScoringRunnerError(
            APPROVAL_REQUIRED, "an explicit ScoringRunApproval artifact is required"
        )
    if not isinstance(approval, ScoringRunApproval):
        raise ScoringRunnerError(
            APPROVAL_INVALID,
            "approval must be a ScoringRunApproval artifact object",
        )
    if approval.contract != APPROVAL_CONTRACT:
        raise ScoringRunnerError(APPROVAL_INVALID, "approval contract is unknown")
    if approval.approval_digest_sha256 != approval.computed_digest():
        raise ScoringRunnerError(
            APPROVAL_DIGEST_MISMATCH, "approval digest does not match its payload"
        )
    if approval.scope != expected_scope:
        raise ScoringRunnerError(
            APPROVAL_SCOPE_MISMATCH,
            f"approval scope {approval.scope!r} is not usable for {expected_scope!r}",
        )
    if batch.target_id != context.target_id:
        raise ScoringRunnerError(
            APPROVAL_TARGET_MISMATCH,
            "batch target does not match the shared scoring context target",
        )
    if approval.target_id != context.target_id:
        raise ScoringRunnerError(
            APPROVAL_TARGET_MISMATCH,
            "approval target does not match the shared scoring context target",
        )
    if approval.candidate_set_sha256 != candidate_set_sha256(batch):
        raise ScoringRunnerError(
            APPROVAL_CANDIDATE_SET_MISMATCH,
            "approval candidate-set digest does not match the requested batch",
        )
    if approval.context_fingerprint_sha256 != context.fingerprint_sha256:
        raise ScoringRunnerError(
            APPROVAL_CONTEXT_MISMATCH,
            "approval context fingerprint does not match the shared context",
        )
    if approval.binding_sha256 != binding_identity_sha256(binding):
        raise ScoringRunnerError(
            APPROVAL_BINDING_MISMATCH,
            "approval binding digest does not match the candidate scorer binding",
        )
    if approval.backend_id != binding.backend_id:
        raise ScoringRunnerError(
            APPROVAL_BACKEND_MISMATCH,
            "approval backend id does not match the candidate scorer binding",
        )
    if approval.implementation_source_sha256 != binding.implementation_source_sha256:
        raise ScoringRunnerError(
            APPROVAL_SOURCE_MISMATCH,
            "approval implementation-source digest does not match the binding",
        )
    if approval.scorer_config_fingerprint_sha256 != binding.scorer_config_fingerprint_sha256:
        raise ScoringRunnerError(
            APPROVAL_CONFIG_MISMATCH,
            "approval scorer config fingerprint does not match the binding",
        )
    if approval.max_calls > MAX_APPROVAL_CALLS:
        raise ScoringRunnerError(
            APPROVAL_MAX_CALLS_INVALID,
            f"approval max_calls exceeds {MAX_APPROVAL_CALLS}",
        )
    if expected_scope == SF1_SCOPE and approval.max_calls > SF1_MAX_CALLS:
        raise ScoringRunnerError(
            APPROVAL_MAX_CALLS_INVALID,
            f"SF-1 approval max_calls must not exceed {SF1_MAX_CALLS}",
        )
    current = _resolve_now(now)
    if current < approval.issued_at:
        raise ScoringRunnerError(
            APPROVAL_NOT_YET_VALID, "approval is not valid yet at the supplied time"
        )
    if current >= approval.expires_at:
        raise ScoringRunnerError(APPROVAL_EXPIRED, "approval has expired")
    return approval


@dataclass(frozen=True)
class ApprovalConsumption:
    """One single-use approval consumption recorded in the call ledger."""

    approval_id: str
    approval_digest_sha256: str
    run_id: str
    scope: str
    target_id: str
    max_calls: int
    consumed_at_utc: str
    contract: str = CALL_LEDGER_CONTRACT
    request_package_sha256: str | None = None
    command_sha256: str | None = None
    ledger_root_sha256: str | None = None
    approval_binding_store_sha256: str | None = None
    approval_binding_store_kind: str | None = None
    evaluator_calls_before: int | None = None
    evaluator_calls_after: int | None = None
    evaluator_counter_mode: str | None = None

    def __post_init__(self) -> None:
        if self.contract != CALL_LEDGER_CONTRACT:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "approval consumption contract is unknown"
            )
        _require_token(self.approval_id, name="approval_id")
        _require_sha256(
            self.approval_digest_sha256, name="approval_digest_sha256"
        )
        _require_token(self.run_id, name="run_id")
        if self.scope not in RUN_SCOPES:
            raise ScoringRunnerError(APPROVAL_INVALID, "consumed scope is unknown")
        _require_target_id(self.target_id)
        if type(self.max_calls) is not int or self.max_calls <= 0:
            raise ScoringRunnerError(APPROVAL_INVALID, "consumed max_calls is invalid")
        _parse_utc(self.consumed_at_utc, name="consumed_at_utc")
        for name in (
            "request_package_sha256",
            "command_sha256",
            "ledger_root_sha256",
            "approval_binding_store_sha256",
        ):
            value = getattr(self, name)
            if value is not None:
                _require_sha256(value, name=name)
        if self.approval_binding_store_kind is not None:
            _require_binding_store_kind(
                self.approval_binding_store_kind,
                code=APPROVAL_BINDING_STORE_KIND_MISMATCH,
            )
            if self.approval_binding_store_sha256 is None:
                raise ScoringRunnerError(
                    APPROVAL_BINDING_STORE_MISMATCH,
                    "consumed binding store kind requires a store identity digest",
                )
        for name in ("evaluator_calls_before", "evaluator_calls_after"):
            value = getattr(self, name)
            if value is not None and (
                type(value) is not int or value < 0
            ):
                raise ScoringRunnerError(
                    APPROVAL_INVALID,
                    f"consumed {name} must be null or a non-negative int",
                )
        if self.evaluator_counter_mode is not None and (
            not isinstance(self.evaluator_counter_mode, str)
            or not self.evaluator_counter_mode
        ):
            raise ScoringRunnerError(
                APPROVAL_INVALID, "consumed evaluator_counter_mode must be a token"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "approval_id": self.approval_id,
            "approval_digest_sha256": self.approval_digest_sha256,
            "run_id": self.run_id,
            "scope": self.scope,
            "target_id": self.target_id,
            "max_calls": self.max_calls,
            "consumed_at_utc": self.consumed_at_utc,
            "request_package_sha256": self.request_package_sha256,
            "command_sha256": self.command_sha256,
            "ledger_root_sha256": self.ledger_root_sha256,
            "approval_binding_store_sha256": self.approval_binding_store_sha256,
            "approval_binding_store_kind": self.approval_binding_store_kind,
            "evaluator_calls_before": self.evaluator_calls_before,
            "evaluator_calls_after": self.evaluator_calls_after,
            "evaluator_counter_mode": self.evaluator_counter_mode,
        }


@dataclass(frozen=True)
class CallLedgerEntry:
    """One per-call ledger entry; final status is succeeded/failed/cancelled."""

    ledger_id: str
    run_id: str
    approval_id: str
    approval_digest_sha256: str
    target_id: str
    candidate_id: str
    proposal_index: int
    proposal_fingerprint_sha256: str
    context_fingerprint_sha256: str
    backend_id: str
    status: str
    error_code: str | None = None
    error_message: str | None = None
    contract: str = CALL_LEDGER_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != CALL_LEDGER_CONTRACT:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "call ledger entry contract is unknown"
            )
        for name in (
            "ledger_id",
            "run_id",
            "approval_id",
            "target_id",
            "candidate_id",
            "backend_id",
        ):
            _require_token(getattr(self, name), name=name)
        if not _TARGET_RE.fullmatch(self.target_id):
            raise ScoringRunnerError(APPROVAL_INVALID, "ledger target_id must be pdb")
        _require_sha256(
            self.approval_digest_sha256, name="approval_digest_sha256"
        )
        _require_sha256(
            self.proposal_fingerprint_sha256,
            name="proposal_fingerprint_sha256",
        )
        _require_sha256(
            self.context_fingerprint_sha256,
            name="context_fingerprint_sha256",
        )
        if type(self.proposal_index) is not int or self.proposal_index < 0:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "ledger proposal_index must be non-negative int"
            )
        if self.status not in CALL_LEDGER_STATUSES:
            raise ScoringRunnerError(APPROVAL_INVALID, "ledger status is unknown")
        if self.status in ("FAILED", "CANCELLED"):
            if not self.error_code or not self.error_message:
                raise ScoringRunnerError(
                    APPROVAL_INVALID,
                    "failed/cancelled ledger entries need an error code and message",
                )
        elif self.error_code is not None or self.error_message is not None:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "attempted/succeeded entries cannot carry an error"
            )

    @property
    def call_attempted(self) -> bool:
        return True

    @property
    def real_scorer_called(self) -> bool:
        return False

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "ledger_id": self.ledger_id,
            "run_id": self.run_id,
            "approval_id": self.approval_id,
            "approval_digest_sha256": self.approval_digest_sha256,
            "target_id": self.target_id,
            "candidate_id": self.candidate_id,
            "proposal_index": self.proposal_index,
            "proposal_fingerprint_sha256": self.proposal_fingerprint_sha256,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "backend_id": self.backend_id,
            "status": self.status,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "call_attempted": self.call_attempted,
            "real_scorer_called": self.real_scorer_called,
        }


class ScoringCallLedger:
    """Thread-safe single-use approval and per-call attempt ledger.

    The ledger never invokes a scorer.  A call is reserved as ``ATTEMPTED`` before
    the runner invokes the injected seam, then finalized as ``SUCCEEDED``,
    ``FAILED``, or ``CANCELLED``.  If a process dies mid-call the ``ATTEMPTED``
    entry remains, so the attempt cannot silently disappear.
    """

    def __init__(self, *, ledger_id: str = "r7-sf-call-ledger-0001") -> None:
        if not _is_token(ledger_id):
            raise ScoringRunnerError(APPROVAL_INVALID, "ledger_id must be a token")
        self._ledger_id = ledger_id
        self._lock = threading.Lock()
        self._entries: list[CallLedgerEntry] = []
        self._used: dict[str, ApprovalConsumption] = {}
        self._next_sequence = 1

    @property
    def ledger_id(self) -> str:
        return self._ledger_id

    @property
    def entries(self) -> tuple[CallLedgerEntry, ...]:
        with self._lock:
            return tuple(self._entries)

    @property
    def used_approvals(self) -> tuple[ApprovalConsumption, ...]:
        with self._lock:
            return tuple(self._used.values())

    def is_consumed(self, approval_digest_sha256: str) -> bool:
        with self._lock:
            return approval_digest_sha256 in self._used

    def entries_for_approval(self, approval_digest_sha256: str) -> tuple[CallLedgerEntry, ...]:
        with self._lock:
            return tuple(
                entry
                for entry in self._entries
                if entry.approval_digest_sha256 == approval_digest_sha256
            )

    def claim_approval(
        self,
        approval: ScoringRunApproval,
        *,
        run_id: str,
        now: datetime,
    ) -> ApprovalConsumption:
        if not isinstance(approval, ScoringRunApproval):
            raise TypeError("approval must be ScoringRunApproval")
        _require_token(run_id, name="run_id")
        current = _resolve_now(now)
        with self._lock:
            digest = approval.approval_digest_sha256
            if digest is None or digest != approval.computed_digest():
                raise ScoringRunnerError(
                    APPROVAL_DIGEST_MISMATCH, "approval digest is not valid for this run"
                )
            if digest in self._used:
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "approval token has already been consumed by an earlier run",
                )
            consumption = ApprovalConsumption(
                approval_id=approval.approval_id,
                approval_digest_sha256=digest,
                run_id=run_id,
                scope=approval.scope,
                target_id=approval.target_id,
                max_calls=approval.max_calls,
                consumed_at_utc=_canonical_utc(current),
            )
            self._used[digest] = consumption
            return consumption

    def reserve_call(
        self,
        approval: ScoringRunApproval,
        *,
        run_id: str,
        candidate_id: str,
        proposal_index: int,
        proposal_fingerprint_sha256: str,
        context_fingerprint_sha256: str,
        backend_id: str,
    ) -> CallLedgerEntry:
        """Atomically reserve one call; enforcement happens before any seam call."""

        if not isinstance(approval, ScoringRunApproval):
            raise TypeError("approval must be ScoringRunApproval")
        digest = approval.approval_digest_sha256
        if digest is None:
            raise ScoringRunnerError(APPROVAL_INVALID, "approval has no digest")
        with self._lock:
            consumption = self._used.get(digest)
            if consumption is None:
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "approval must be claimed before a call can be reserved",
                )
            if consumption.run_id != run_id:
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "approval was claimed by a different run id",
                )
            for entry in self._entries:
                if (
                    entry.approval_digest_sha256 == digest
                    and entry.candidate_id == candidate_id
                ):
                    raise ScoringRunnerError(
                        CALL_LEDGER_DUPLICATE_CALL,
                        "a call for this candidate is already in the ledger",
                    )
            attempts = sum(
                1 for entry in self._entries if entry.approval_digest_sha256 == digest
            )
            if attempts >= consumption.max_calls:
                raise ScoringRunnerError(
                    CALL_CAP_EXCEEDED,
                    "approval max_calls cap reached before this call",
                )
            ledger_id = f"call-{self._next_sequence:06d}"
            entry = CallLedgerEntry(
                ledger_id=ledger_id,
                run_id=run_id,
                approval_id=approval.approval_id,
                approval_digest_sha256=digest,
                target_id=approval.target_id,
                candidate_id=candidate_id,
                proposal_index=proposal_index,
                proposal_fingerprint_sha256=proposal_fingerprint_sha256,
                context_fingerprint_sha256=context_fingerprint_sha256,
                backend_id=backend_id,
                status="ATTEMPTED",
            )
            self._entries.append(entry)
            self._next_sequence += 1
            return entry

    def finalize_call(
        self,
        ledger_id: str,
        *,
        status: str,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> CallLedgerEntry:
        if status not in CALL_LEDGER_FINAL_STATUSES:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "final ledger status is unknown"
            )
        with self._lock:
            for index, entry in enumerate(self._entries):
                if entry.ledger_id != ledger_id:
                    continue
                if entry.status != "ATTEMPTED":
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "ledger entry is already finalized"
                    )
                finalized = replace(
                    entry,
                    status=status,
                    error_code=error_code,
                    error_message=error_message,
                )
                self._entries[index] = finalized
                return finalized
            raise ScoringRunnerError(
                CALL_LEDGER_ENTRY_UNKNOWN, "call ledger id was not found"
            )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            payload: dict[str, Any] = {
                "contract": CALL_LEDGER_CONTRACT,
                "ledger_id": self._ledger_id,
                "entries": [entry.to_dict() for entry in self._entries],
                "used_approvals": [
                    consumption.to_dict() for consumption in self._used.values()
                ],
                "entry_count": len(self._entries),
                "used_approval_count": len(self._used),
                "attempted_count": sum(
                    1 for entry in self._entries if entry.call_attempted
                ),
                "succeeded_count": sum(
                    1 for entry in self._entries if entry.status == "SUCCEEDED"
                ),
                "failed_count": sum(
                    1 for entry in self._entries if entry.status == "FAILED"
                ),
                "cancelled_count": sum(
                    1 for entry in self._entries if entry.status == "CANCELLED"
                ),
            }
            payload["snapshot_sha256"] = _digest(payload)
            return payload



def _canonical_json_text(payload: object) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _fsync_directory(path: Path) -> None:
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


@dataclass(frozen=True)
class PersistentCallLedgerEntry(CallLedgerEntry):
    """One durable call record with an explicit lifecycle state.

    ``status`` keeps the Wave 3 ledger vocabulary (ATTEMPTED/SUCCEEDED/FAILED/
    CANCELLED) while ``state`` exposes the Wave 4 lifecycle
    (started/completed/failed).  ``not_run`` is an accounting state derived from
    published result rows, not a reserved call entry.
    """

    state: str = LEDGER_STATE_STARTED
    failure_class: str | None = None
    sequence: int = 0
    persistent_contract: str = PERSISTENT_CALL_RECORD_CONTRACT
    request_package_sha256: str | None = None
    command_sha256: str | None = None
    ledger_root_sha256: str | None = None
    approval_binding_store_sha256: str | None = None
    approval_binding_store_kind: str | None = None
    evaluator_calls_before: int | None = None
    evaluator_calls_after: int | None = None
    evaluator_counter_mode: str | None = None

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.persistent_contract != PERSISTENT_CALL_RECORD_CONTRACT:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "persistent call record contract is unknown"
            )
        if self.state not in PERSISTENT_LEDGER_STATES:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "persistent call state is unknown"
            )
        if self.state == LEDGER_STATE_NOT_RUN:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "not_run is not a reserved call entry state"
            )
        if type(self.sequence) is not int or self.sequence <= 0:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "persistent call sequence must be a positive int"
            )
        expected_state = {
            "ATTEMPTED": LEDGER_STATE_STARTED,
            "SUCCEEDED": LEDGER_STATE_COMPLETED,
            "FAILED": LEDGER_STATE_FAILED,
            "CANCELLED": LEDGER_STATE_FAILED,
        }[self.status]
        if self.state != expected_state:
            raise ScoringRunnerError(
                APPROVAL_INVALID,
                "persistent call state does not match its legacy status",
            )
        if self.failure_class is not None:
            if self.failure_class not in PERSISTENT_FAILURE_CLASSES:
                raise ScoringRunnerError(
                    APPROVAL_INVALID, "persistent call failure_class is unknown"
                )
        if self.state == LEDGER_STATE_FAILED:
            if self.failure_class is None:
                raise ScoringRunnerError(
                    APPROVAL_INVALID,
                    "failed persistent call entries need a failure_class",
                )
        elif self.failure_class is not None:
            raise ScoringRunnerError(
                APPROVAL_INVALID,
                "non-failed persistent call entries cannot carry a failure_class",
            )
        for name in (
            "request_package_sha256",
            "command_sha256",
            "ledger_root_sha256",
            "approval_binding_store_sha256",
        ):
            value = getattr(self, name)
            if value is not None:
                _require_sha256(value, name=name)
        if self.approval_binding_store_kind is not None:
            _require_binding_store_kind(
                self.approval_binding_store_kind,
                code=APPROVAL_BINDING_STORE_KIND_MISMATCH,
            )
            if self.approval_binding_store_sha256 is None:
                raise ScoringRunnerError(
                    APPROVAL_BINDING_STORE_MISMATCH,
                    "call ledger binding store kind requires a store identity digest",
                )
        for name in ("evaluator_calls_before", "evaluator_calls_after"):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value < 0):
                raise ScoringRunnerError(
                    APPROVAL_INVALID,
                    f"call ledger {name} must be null or a non-negative int",
                )
        if self.evaluator_counter_mode is not None and (
            not isinstance(self.evaluator_counter_mode, str)
            or not self.evaluator_counter_mode
        ):
            raise ScoringRunnerError(
                APPROVAL_INVALID, "call ledger evaluator_counter_mode must be a token"
            )

    def to_dict(self) -> dict[str, Any]:
        payload = super().to_dict()
        payload.update(
            {
                "persistent_contract": self.persistent_contract,
                "state": self.state,
                "failure_class": self.failure_class,
                "sequence": self.sequence,
                "request_package_sha256": self.request_package_sha256,
                "command_sha256": self.command_sha256,
                "ledger_root_sha256": self.ledger_root_sha256,
                "approval_binding_store_sha256": self.approval_binding_store_sha256,
                "approval_binding_store_kind": self.approval_binding_store_kind,
                "evaluator_calls_before": self.evaluator_calls_before,
                "evaluator_calls_after": self.evaluator_calls_after,
                "evaluator_counter_mode": self.evaluator_counter_mode,
            }
        )
        return payload


class PersistentScoringCallLedger(ScoringCallLedger):
    """Disk-backed single-use approval and call ledger (R7-SF Wave 4).

    Every state transition is durable before it is reported to the caller:

    * approval claims are exclusive-created with ``open(path, "x")``;
    * call reservations are exclusively created as ``started`` records before
      the runner invokes the scorer seam;
    * finalizations are written through a same-directory temporary file and
      ``os.replace`` and then reload-verified;
    * run results are published the same atomic way and reload-verified.

    Reads always reload from disk, so a fresh instance (a restarted process)
    observes every claim, reservation, finalization, and published result.  A
    claim file is never removed, even when its write fails, so a failed claim
    write cannot silently free the approval for replay.
    """

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        ledger_id: str = "r7-sf-call-ledger-0001",
    ) -> None:
        super().__init__(ledger_id=ledger_id)
        try:
            root = Path(path)
        except TypeError as exc:
            raise TypeError("ledger path must be path-like") from exc
        if not str(path):
            raise ValueError("ledger path must not be empty")
        self._root = root
        try:
            self._root.mkdir(parents=True, exist_ok=True)
            if not self._root.is_dir():
                raise NotADirectoryError(str(self._root))
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot create persistent ledger root: {type(exc).__name__}: {exc}",
            ) from exc
        self._thread_lock = threading.RLock()

    @property
    def path(self) -> Path:
        return self._root

    @property
    def storage_path(self) -> Path:
        return self._root

    @property
    def persistent_contract(self) -> str:
        return PERSISTENT_LEDGER_CONTRACT

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with self._thread_lock:
            lock_path = self._root / ".ledger.lock"
            try:
                handle = open(lock_path, "a+b")
            except OSError as exc:
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    f"cannot open ledger lock: {type(exc).__name__}: {exc}",
                ) from exc
            try:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                except OSError as exc:
                    raise ScoringRunnerError(
                        FAILED_PERSISTENCE,
                        f"cannot lock persistent ledger: {type(exc).__name__}: {exc}",
                    ) from exc
                yield
            finally:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
                handle.close()

    def _claim_path(self, digest: str) -> Path:
        return self._root / "claims" / f"{digest}.json"

    @staticmethod
    def _require_storage_directory(path: Path, label: str) -> None:
        """Fail as a storage error when a ledger directory path is unusable."""

        if path.exists() and not path.is_dir():
            raise LedgerStorageError(
                f"ledger record {label} path is not a directory: {path}"
            )

    def _require_claims_directory(self) -> None:
        self._require_storage_directory(self._root / "claims", "claims")

    def _calls_directory(self, digest: str) -> Path:
        return self._root / "calls" / digest

    def _call_path(self, digest: str, sequence: int) -> Path:
        return self._calls_directory(digest) / f"{sequence:06d}.json"

    def _results_directory(self, digest: str) -> Path:
        return self._root / "results" / digest

    def result_path(self, approval_digest_sha256: str, run_id: str) -> Path:
        _require_sha256(
            approval_digest_sha256, name="approval_digest_sha256"
        )
        _require_token(run_id, name="run_id")
        name = _digest({"run_id": run_id})
        return self._results_directory(approval_digest_sha256) / f"{name}.json"

    def _read_json(self, path: Path) -> dict[str, Any] | None:
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot read ledger record: {type(exc).__name__}: {exc}",
            ) from exc
        try:
            payload = json.loads(text)
        except (json.JSONDecodeError, ValueError) as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"ledger record is not valid JSON: {type(exc).__name__}: {exc}",
            ) from exc
        if not isinstance(payload, dict):
            raise ScoringRunnerError(
                FAILED_PERSISTENCE, "ledger record must be a JSON object"
            )
        return payload

    def _write_exclusive_json(self, path: Path, payload: object) -> None:
        text = _canonical_json_text(payload)
        parent = path.parent
        try:
            # ``mkdir(exist_ok=True)`` raises FileExistsError when an ancestor is
            # a regular file.  That is a broken ledger layout, not a duplicate
            # record; only the exclusive ``open(..., "x")`` below means "already
            # exists".
            if parent.exists() and not parent.is_dir():
                raise LedgerStorageError(
                    f"ledger record parent is not a directory: {parent}"
                )
            parent.mkdir(parents=True, exist_ok=True)
        except LedgerStorageError:
            raise
        except FileExistsError as exc:
            raise LedgerStorageError(
                f"ledger record parent is not a directory: {parent}"
            ) from exc
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot create ledger record directory: "
                f"{type(exc).__name__}: {exc}",
            ) from exc
        try:
            with open(path, "x", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            _fsync_directory(parent)
        except FileExistsError:
            raise
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot create ledger record: {type(exc).__name__}: {exc}",
            ) from exc
        self._verify_reloaded(path, payload)

    def _atomic_replace_json(self, path: Path, payload: object) -> None:
        text = _canonical_json_text(payload)
        temporary_path: str | None = None
        parent = path.parent
        try:
            if parent.exists() and not parent.is_dir():
                raise LedgerStorageError(
                    f"ledger result parent is not a directory: {parent}"
                )
            parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary_path = tempfile.mkstemp(
                prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
            )
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, path)
            temporary_path = None
            _fsync_directory(parent)
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot publish ledger record: {type(exc).__name__}: {exc}",
            ) from exc
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except OSError:
                    pass
        self._verify_reloaded(path, payload)

    def _verify_reloaded(self, path: Path, payload: object) -> None:
        reloaded = self._read_json(path)
        if reloaded is None:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE, "ledger record disappeared during reload verification"
            )
        if reloaded != payload:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                "ledger record reload verification does not match the written payload",
            )

    @staticmethod
    def _consumption_from_dict(payload: dict[str, Any]) -> ApprovalConsumption:
        try:
            return ApprovalConsumption(
                approval_id=payload["approval_id"],
                approval_digest_sha256=payload["approval_digest_sha256"],
                run_id=payload["run_id"],
                scope=payload["scope"],
                target_id=payload["target_id"],
                max_calls=payload["max_calls"],
                consumed_at_utc=payload["consumed_at_utc"],
                contract=payload.get("contract", CALL_LEDGER_CONTRACT),
                request_package_sha256=payload.get("request_package_sha256"),
                command_sha256=payload.get("command_sha256"),
                ledger_root_sha256=payload.get("ledger_root_sha256"),
                approval_binding_store_sha256=payload.get(
                    "approval_binding_store_sha256"
                ),
                approval_binding_store_kind=payload.get(
                    "approval_binding_store_kind"
                ),
                evaluator_calls_before=payload.get("evaluator_calls_before"),
                evaluator_calls_after=payload.get("evaluator_calls_after"),
                evaluator_counter_mode=payload.get("evaluator_counter_mode"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"approval claim record is invalid: {type(exc).__name__}: {exc}",
            ) from exc

    @staticmethod
    def _entry_from_dict(payload: dict[str, Any]) -> PersistentCallLedgerEntry:
        try:
            return PersistentCallLedgerEntry(
                ledger_id=payload["ledger_id"],
                run_id=payload["run_id"],
                approval_id=payload["approval_id"],
                approval_digest_sha256=payload["approval_digest_sha256"],
                target_id=payload["target_id"],
                candidate_id=payload["candidate_id"],
                proposal_index=payload["proposal_index"],
                proposal_fingerprint_sha256=payload["proposal_fingerprint_sha256"],
                context_fingerprint_sha256=payload["context_fingerprint_sha256"],
                backend_id=payload["backend_id"],
                status=payload["status"],
                error_code=payload.get("error_code"),
                error_message=payload.get("error_message"),
                contract=payload.get("contract", CALL_LEDGER_CONTRACT),
                state=payload["state"],
                failure_class=payload.get("failure_class"),
                sequence=payload["sequence"],
                persistent_contract=payload.get(
                    "persistent_contract", PERSISTENT_CALL_RECORD_CONTRACT
                ),
                request_package_sha256=payload.get("request_package_sha256"),
                command_sha256=payload.get("command_sha256"),
                ledger_root_sha256=payload.get("ledger_root_sha256"),
                approval_binding_store_sha256=payload.get(
                    "approval_binding_store_sha256"
                ),
                approval_binding_store_kind=payload.get(
                    "approval_binding_store_kind"
                ),
                evaluator_calls_before=payload.get("evaluator_calls_before"),
                evaluator_calls_after=payload.get("evaluator_calls_after"),
                evaluator_counter_mode=payload.get("evaluator_counter_mode"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"call ledger record is invalid: {type(exc).__name__}: {exc}",
            ) from exc

    def _load_claims(self) -> dict[str, ApprovalConsumption]:
        directory = self._root / "claims"
        if not directory.exists():
            return {}
        if not directory.is_dir():
            raise LedgerStorageError(
                f"ledger record claims path is not a directory: {directory}"
            )
        claims: dict[str, ApprovalConsumption] = {}
        try:
            paths = sorted(directory.glob("*.json"))
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot list approval claims: {type(exc).__name__}: {exc}",
            ) from exc
        for path in paths:
            payload = self._read_json(path)
            if payload is None:
                continue
            consumption = self._consumption_from_dict(payload)
            if path.stem != consumption.approval_digest_sha256:
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    "approval claim filename does not match its digest",
                )
            claims[consumption.approval_digest_sha256] = consumption
        return claims

    def _load_entries(self) -> list[PersistentCallLedgerEntry]:
        directory = self._root / "calls"
        if not directory.exists():
            return []
        if not directory.is_dir():
            raise LedgerStorageError(
                f"ledger record calls path is not a directory: {directory}"
            )
        entries: list[PersistentCallLedgerEntry] = []
        try:
            paths = sorted(directory.glob("*/*.json"))
        except OSError as exc:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE,
                f"cannot list call records: {type(exc).__name__}: {exc}",
            ) from exc
        for path in paths:
            payload = self._read_json(path)
            if payload is None:
                continue
            entry = self._entry_from_dict(payload)
            if path.stem != f"{entry.sequence:06d}":
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    "call ledger filename does not match its sequence",
                )
            if path.parent.name != entry.approval_digest_sha256:
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    "call ledger directory does not match its approval digest",
                )
            entries.append(entry)
        entries.sort(key=lambda entry: entry.sequence)
        if len({entry.sequence for entry in entries}) != len(entries):
            raise ScoringRunnerError(
                FAILED_PERSISTENCE, "call ledger contains duplicate sequences"
            )
        if len({entry.ledger_id for entry in entries}) != len(entries):
            raise ScoringRunnerError(
                FAILED_PERSISTENCE, "call ledger contains duplicate ledger ids"
            )
        return entries

    def _load_results(
        self, approval_digest_sha256: str | None = None
    ) -> list[dict[str, Any]]:
        base = self._root / "results"
        if not base.exists():
            return []
        if not base.is_dir():
            raise LedgerStorageError(
                f"ledger record results path is not a directory: {base}"
            )
        directories = (
            [self._results_directory(approval_digest_sha256)]
            if approval_digest_sha256 is not None
            else sorted(base.glob("*"))
        )
        results: list[dict[str, Any]] = []
        for directory in directories:
            if not directory.exists():
                continue
            if not directory.is_dir():
                raise LedgerStorageError(
                    f"ledger record result path is not a directory: {directory}"
                )
            try:
                paths = sorted(directory.glob("*.json"))
            except OSError as exc:
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    f"cannot list published results: {type(exc).__name__}: {exc}",
                ) from exc
            for path in paths:
                payload = self._read_json(path)
                if payload is None:
                    continue
                if not isinstance(payload.get("rows", []), list):
                    raise ScoringRunnerError(
                        FAILED_PERSISTENCE,
                        "published result rows must be a list",
                    )
                results.append(payload)
        return results

    @property
    def entries(self) -> tuple[PersistentCallLedgerEntry, ...]:
        with self._locked():
            return tuple(self._load_entries())

    @property
    def used_approvals(self) -> tuple[ApprovalConsumption, ...]:
        with self._locked():
            claims = self._load_claims()
        return tuple(
            claims[digest] for digest in sorted(claims)
        )

    def is_consumed(self, approval_digest_sha256: str) -> bool:
        with self._locked():
            self._require_claims_directory()
            return self._claim_path(approval_digest_sha256).exists()

    def entries_for_approval(
        self, approval_digest_sha256: str
    ) -> tuple[PersistentCallLedgerEntry, ...]:
        with self._locked():
            return tuple(
                entry
                for entry in self._load_entries()
                if entry.approval_digest_sha256 == approval_digest_sha256
            )

    def claim_approval(
        self,
        approval: ScoringRunApproval,
        *,
        run_id: str,
        now: datetime,
        request_package_sha256: str | None = None,
        command_sha256: str | None = None,
        ledger_root_sha256: str | None = None,
        evaluator_calls_before: int | None = None,
        evaluator_calls_after: int | None = None,
        evaluator_counter_mode: str | None = None,
        execution_approval_digest_sha256: str | None = None,
        approval_binding_store_sha256: str | None = None,
        approval_binding_store_kind: str | None = None,
        require_production_binding_store: bool = False,
    ) -> ApprovalConsumption:
        if not isinstance(approval, ScoringRunApproval):
            raise TypeError("approval must be ScoringRunApproval")
        _require_token(run_id, name="run_id")
        if not isinstance(require_production_binding_store, bool):
            raise ScoringRunnerError(
                APPROVAL_INVALID, "require_production_binding_store must be a bool"
            )
        if approval_binding_store_kind is not None:
            _require_binding_store_kind(approval_binding_store_kind)
        if require_production_binding_store:
            # Path-derived and checked before any claim/binding/ledger write.
            # Use the module-level helper: this method's public keyword
            # parameter ``approval_binding_store_kind`` shadows the function.
            _require_production_store_kind(
                _binding_store_kind_for_ledger_root(self._root)
            )
        current = _resolve_now(now)
        for name, value in (
            ("request_package_sha256", request_package_sha256),
            ("command_sha256", command_sha256),
            ("ledger_root_sha256", ledger_root_sha256),
            ("execution_approval_digest_sha256", execution_approval_digest_sha256),
            (
                "approval_binding_store_sha256",
                approval_binding_store_sha256,
            ),
        ):
            if value is not None:
                _require_sha256(value, name=name)
        for name, value in (
            ("evaluator_calls_before", evaluator_calls_before),
            ("evaluator_calls_after", evaluator_calls_after),
        ):
            if value is not None and (type(value) is not int or value < 0):
                raise ScoringRunnerError(
                    APPROVAL_INVALID,
                    f"{name} must be null or a non-negative int",
                )
        if evaluator_counter_mode is not None and (
            not isinstance(evaluator_counter_mode, str)
            or not evaluator_counter_mode
        ):
            raise ScoringRunnerError(
                APPROVAL_INVALID, "evaluator_counter_mode must be a token"
            )
        current_root_digest = approval_ledger_root_sha256(self._root)
        if ledger_root_sha256 is not None and ledger_root_sha256 != current_root_digest:
            raise ScoringRunnerError(
                APPROVAL_LEDGER_MISMATCH,
                "explicit ledger_root_sha256 does not match this ledger root",
            )
        approved_store = approval.approval_binding_store_sha256
        approved_kind = approval.approval_binding_store_kind
        if (
            approval_binding_store_sha256 is not None
            and approved_store is not None
            and approval_binding_store_sha256 != approved_store
        ):
            raise ScoringRunnerError(
                APPROVAL_BINDING_STORE_MISMATCH,
                "claim binding-store identity does not match the approval artifact",
            )
        if approval_binding_store_kind is not None and approved_kind is None:
            # The base ScoringRunApproval keeps its historical sha-only shape;
            # the execution approval layer supplies the store identity (sha and
            # kind) explicitly.  A kind is never accepted without a store sha.
            if (
                approval_binding_store_sha256 is None
                and approved_store is None
            ):
                raise ScoringRunnerError(
                    APPROVAL_BINDING_STORE_KIND_MISMATCH,
                    "claim binding-store kind requires a binding store identity digest",
                )
        if (
            approval_binding_store_kind is not None
            and approved_kind is not None
            and approval_binding_store_kind != approved_kind
        ):
            raise ScoringRunnerError(
                APPROVAL_BINDING_STORE_KIND_MISMATCH,
                "claim binding-store kind does not match the approval artifact",
            )
        effective_store = (
            approval_binding_store_sha256
            if approval_binding_store_sha256 is not None
            else approved_store
        )
        effective_kind = (
            approval_binding_store_kind
            if approval_binding_store_kind is not None
            else approved_kind
        )
        if (
            effective_store is not None
            and ledger_root_sha256 is None
            and execution_approval_digest_sha256 is not None
        ):
            raise ScoringRunnerError(
                APPROVAL_LEDGER_ROOT_REQUIRED,
                "an approval bound to a binding store requires ledger_root_sha256",
            )
        if require_production_binding_store:
            if effective_store is None:
                raise ScoringRunnerError(
                    APPROVAL_BINDING_STORE_MISSING,
                    "real execution requires an approval bound to a binding store",
                )
            if effective_kind is None:
                raise ScoringRunnerError(
                    APPROVAL_BINDING_STORE_KIND_MISMATCH,
                    "real execution requires the approval to bind a production binding-store kind",
                )
        if effective_store is not None:
            verify_approval_binding_store_identity(
                self._root,
                effective_store,
                expected_kind=effective_kind,
                require_production=require_production_binding_store,
            )
        with self._locked():
            digest = approval.approval_digest_sha256
            if digest is None or digest != approval.computed_digest():
                raise ScoringRunnerError(
                    APPROVAL_DIGEST_MISMATCH,
                    "approval digest is not valid for this run",
                )
            if execution_approval_digest_sha256 is not None:
                check_approval_ledger_binding(
                    execution_approval_digest_sha256,
                    self._root,
                    expected_approval_binding_store_sha256=effective_store,
                    expected_approval_binding_store_kind=effective_kind,
                    require_production_binding_store=require_production_binding_store,
                )
            self._require_claims_directory()
            path = self._claim_path(digest)
            if path.exists():
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "approval token has already been consumed by an earlier run",
                )
            persisted_store = effective_store
            persisted_kind = effective_kind
            if execution_approval_digest_sha256 is not None and (
                request_package_sha256 is not None
                or command_sha256 is not None
                or execution_approval_digest_sha256 is not None
            ):
                binding = ensure_approval_ledger_binding(
                    execution_approval_digest_sha256,
                    self._root,
                    run_id=run_id,
                    now=current,
                    expected_approval_binding_store_sha256=effective_store,
                    expected_approval_binding_store_kind=effective_kind,
                    require_production_binding_store=require_production_binding_store,
                )
                persisted_store = binding["approval_binding_store_sha256"]
                persisted_kind = binding["approval_binding_store_kind"]
            consumption = ApprovalConsumption(
                approval_id=approval.approval_id,
                approval_digest_sha256=digest,
                run_id=run_id,
                scope=approval.scope,
                target_id=approval.target_id,
                max_calls=approval.max_calls,
                consumed_at_utc=_canonical_utc(current),
                request_package_sha256=request_package_sha256,
                command_sha256=command_sha256,
                ledger_root_sha256=current_root_digest,
                approval_binding_store_sha256=persisted_store,
                approval_binding_store_kind=persisted_kind,
                evaluator_calls_before=evaluator_calls_before,
                evaluator_calls_after=evaluator_calls_after,
                evaluator_counter_mode=evaluator_counter_mode,
            )
            try:
                self._write_exclusive_json(path, consumption.to_dict())
            except FileExistsError as exc:
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "approval token has already been consumed by an earlier run",
                ) from exc
            return consumption

    def reserve_call(
        self,
        approval: ScoringRunApproval,
        *,
        run_id: str,
        candidate_id: str,
        proposal_index: int,
        proposal_fingerprint_sha256: str,
        context_fingerprint_sha256: str,
        backend_id: str,
    ) -> PersistentCallLedgerEntry:
        """Durably reserve one call before the runner invokes the scorer seam."""
        if not isinstance(approval, ScoringRunApproval):
            raise TypeError("approval must be ScoringRunApproval")
        digest = approval.approval_digest_sha256
        if digest is None:
            raise ScoringRunnerError(APPROVAL_INVALID, "approval has no digest")
        with self._locked():
            self._require_claims_directory()
            claim_path = self._claim_path(digest)
            if not claim_path.exists():
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "approval must be claimed before a call can be reserved",
                )
            claim_payload = self._read_json(claim_path)
            if claim_payload is None:
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "approval claim disappeared before call reservation",
                )
            consumption = self._consumption_from_dict(claim_payload)
            if consumption.approval_digest_sha256 != digest:
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    "approval claim digest does not match its filename",
                )
            if consumption.run_id != run_id:
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "approval was claimed by a different run id",
                )
            entries = self._load_entries()
            for entry in entries:
                if (
                    entry.approval_digest_sha256 == digest
                    and entry.candidate_id == candidate_id
                ):
                    raise ScoringRunnerError(
                        CALL_LEDGER_DUPLICATE_CALL,
                        "a call for this candidate is already in the ledger",
                    )
            attempts = sum(
                1 for entry in entries if entry.approval_digest_sha256 == digest
            )
            if attempts >= consumption.max_calls:
                raise ScoringRunnerError(
                    CALL_CAP_EXCEEDED,
                    "approval max_calls cap reached before this call",
                )
            sequence = max((entry.sequence for entry in entries), default=0) + 1
            entry = PersistentCallLedgerEntry(
                ledger_id=f"call-{sequence:06d}",
                run_id=run_id,
                approval_id=approval.approval_id,
                approval_digest_sha256=digest,
                target_id=approval.target_id,
                candidate_id=candidate_id,
                proposal_index=proposal_index,
                proposal_fingerprint_sha256=proposal_fingerprint_sha256,
                context_fingerprint_sha256=context_fingerprint_sha256,
                backend_id=backend_id,
                status="ATTEMPTED",
                state=LEDGER_STATE_STARTED,
                sequence=sequence,
                request_package_sha256=consumption.request_package_sha256,
                command_sha256=consumption.command_sha256,
                ledger_root_sha256=consumption.ledger_root_sha256,
                approval_binding_store_sha256=(
                    consumption.approval_binding_store_sha256
                ),
                approval_binding_store_kind=(
                    consumption.approval_binding_store_kind
                ),
                evaluator_calls_before=consumption.evaluator_calls_before,
                evaluator_calls_after=consumption.evaluator_calls_after,
                evaluator_counter_mode=consumption.evaluator_counter_mode,
            )
            path = self._call_path(digest, sequence)
            try:
                self._write_exclusive_json(path, entry.to_dict())
            except FileExistsError as exc:
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    "call reservation sequence already exists on disk",
                ) from exc
            return entry

    def finalize_call(
        self,
        ledger_id: str,
        *,
        status: str,
        error_code: str | None = None,
        error_message: str | None = None,
        failure_class: str | None = None,
    ) -> PersistentCallLedgerEntry:
        if status not in CALL_LEDGER_FINAL_STATUSES:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "final ledger status is unknown"
            )
        if status == "SUCCEEDED":
            if failure_class is not None:
                raise ScoringRunnerError(
                    APPROVAL_INVALID,
                    "succeeded calls cannot carry a failure_class",
                )
            state = LEDGER_STATE_COMPLETED
            resolved_failure_class = None
        else:
            state = LEDGER_STATE_FAILED
            resolved_failure_class = (
                FAILED_CALL if failure_class is None else failure_class
            )
            if resolved_failure_class not in PERSISTENT_FAILURE_CLASSES:
                raise ScoringRunnerError(
                    APPROVAL_INVALID, "persistent call failure_class is unknown"
                )
        with self._locked():
            entries = self._load_entries()
            target: PersistentCallLedgerEntry | None = None
            for entry in entries:
                if entry.ledger_id == ledger_id:
                    target = entry
                    break
            if target is None:
                raise ScoringRunnerError(
                    CALL_LEDGER_ENTRY_UNKNOWN, "call ledger id was not found"
                )
            if target.status != "ATTEMPTED":
                raise ScoringRunnerError(
                    APPROVAL_INVALID, "ledger entry is already finalized"
                )
            finalized = replace(
                target,
                status=status,
                error_code=error_code,
                error_message=error_message,
                state=state,
                failure_class=resolved_failure_class,
            )
            path = self._call_path(
                target.approval_digest_sha256, target.sequence
            )
            self._atomic_replace_json(path, finalized.to_dict())
            return finalized

    def record_evaluator_after(
        self,
        approval_digest_sha256: str,
        run_id: str,
        *,
        evaluator_calls_after: int | None,
    ) -> ApprovalConsumption:
        """Persist the post-run native evaluator counter on the claim and calls.

        The pre-call count is immutable.  The post-call count is written only
        after the call loop finishes (or fails), through the same atomic
        replace+reload path used for call finalization.
        """

        _require_sha256(approval_digest_sha256, name="approval_digest_sha256")
        _require_token(run_id, name="run_id")
        if evaluator_calls_after is not None and (
            type(evaluator_calls_after) is not int or evaluator_calls_after < 0
        ):
            raise ScoringRunnerError(
                APPROVAL_INVALID,
                "evaluator_calls_after must be null or a non-negative int",
            )
        with self._locked():
            self._require_claims_directory()
            claim_path = self._claim_path(approval_digest_sha256)
            if not claim_path.exists():
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "approval must be claimed before recording evaluator counts",
                )
            claim_payload = self._read_json(claim_path)
            if claim_payload is None:
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    "approval claim disappeared before evaluator accounting",
                )
            consumption = self._consumption_from_dict(claim_payload)
            if consumption.approval_digest_sha256 != approval_digest_sha256:
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    "approval claim digest does not match its filename",
                )
            if consumption.run_id != run_id:
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "approval was claimed by a different run id",
                )
            updated = replace(
                consumption, evaluator_calls_after=evaluator_calls_after
            )
            self._atomic_replace_json(claim_path, updated.to_dict())
            for entry in self._load_entries():
                if entry.approval_digest_sha256 != approval_digest_sha256:
                    continue
                updated_entry = replace(
                    entry, evaluator_calls_after=evaluator_calls_after
                )
                self._atomic_replace_json(
                    self._call_path(entry.approval_digest_sha256, entry.sequence),
                    updated_entry.to_dict(),
                )
            return updated

    def publish_result(
        self,
        result_or_approval_digest: object,
        run_id: str | None = None,
        payload: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Atomically publish one run result and return its reloaded payload.

        ``publish_result(result)`` accepts a :class:`ScoringRunResult`;
        ``publish_result(approval_digest, run_id, payload)`` accepts an explicit
        mapping (including a deliberately partial set of rows).
        """
        if isinstance(result_or_approval_digest, str):
            digest = result_or_approval_digest
            if run_id is None or payload is None:
                raise TypeError(
                    "explicit result publication needs approval digest, run_id, and payload"
                )
            result_payload = dict(payload)
        else:
            result = result_or_approval_digest
            approval = getattr(result, "approval", None)
            digest = getattr(approval, "approval_digest_sha256", None)
            run_id = getattr(result, "run_id", None)
            if digest is None or run_id is None:
                raise TypeError(
                    "result must expose approval digest and run_id"
                )
            to_dict = getattr(result, "to_dict", None)
            if not callable(to_dict):
                raise TypeError("result must provide to_dict()")
            result_payload = dict(to_dict())
        _require_sha256(digest, name="approval_digest_sha256")
        _require_token(run_id, name="run_id")
        with self._locked():
            claim_path = self._claim_path(digest)
            if not claim_path.exists():
                raise ScoringRunnerError(
                    APPROVAL_REUSED,
                    "result cannot be published before the approval is claimed",
                )
            pending = sorted(
                entry.ledger_id
                for entry in self._load_entries()
                if entry.approval_digest_sha256 == digest
                and entry.status not in CALL_LEDGER_FINAL_STATUSES
            )
            if pending:
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    "result cannot be published before all call entries are finalized: "
                    + ", ".join(pending),
                )
            embedded_approval = result_payload.get("approval")
            if isinstance(embedded_approval, Mapping):
                if (
                    embedded_approval.get("approval_digest_sha256") is not None
                    and embedded_approval.get("approval_digest_sha256") != digest
                ):
                    raise ScoringRunnerError(
                        APPROVAL_DIGEST_MISMATCH,
                        "published result approval digest does not match its target",
                    )
            if (
                result_payload.get("run_id") is not None
                and result_payload.get("run_id") != run_id
            ):
                raise ScoringRunnerError(
                    APPROVAL_INVALID,
                    "published result run_id does not match its target",
                )
            path = self.result_path(digest, run_id)
            if path.exists():
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    "result already exists; published results are immutable and cannot be overwritten",
                )
            self._atomic_replace_json(path, result_payload)
            reloaded = self._read_json(path)
            if reloaded is None:
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE,
                    "published result disappeared during reload verification",
                )
            return reloaded

    def load_result(
        self, approval_digest_sha256: str, run_id: str
    ) -> dict[str, Any]:
        path = self.result_path(approval_digest_sha256, run_id)
        with self._locked():
            payload = self._read_json(path)
        if payload is None:
            raise ScoringRunnerError(
                FAILED_PERSISTENCE, "published result was not found"
            )
        return payload

    def _compute_accounting(
        self,
        approval_digest_sha256: str | None = None,
    ) -> tuple[dict[str, int], dict[str, int]]:
        entries = self._load_entries()
        if approval_digest_sha256 is not None:
            entries = [
                entry
                for entry in entries
                if entry.approval_digest_sha256 == approval_digest_sha256
            ]
        results = self._load_results(approval_digest_sha256)
        states = {state: 0 for state in sorted(PERSISTENT_LEDGER_STATES)}
        failure_classes = {
            failure_class: 0
            for failure_class in sorted(PERSISTENT_FAILURE_CLASSES)
        }
        entry_by_id = {entry.ledger_id: entry for entry in entries}
        referenced: set[str] = set()
        for result in results:
            rows = result.get("rows", [])
            if not isinstance(rows, list):
                raise ScoringRunnerError(
                    FAILED_PERSISTENCE, "published result rows must be a list"
                )
            for row in rows:
                if not isinstance(row, Mapping):
                    raise ScoringRunnerError(
                        FAILED_PERSISTENCE,
                        "published result row must be a JSON object",
                    )
                ledger_id = row.get("call_ledger_id")
                row_status = row.get("row_status")
                if row_status == NOT_RUN:
                    states[LEDGER_STATE_NOT_RUN] += 1
                    if isinstance(ledger_id, str):
                        referenced.add(ledger_id)
                    continue
                if isinstance(ledger_id, str) and ledger_id in entry_by_id:
                    referenced.add(ledger_id)
                    entry = entry_by_id[ledger_id]
                    states[entry.state] += 1
                    if entry.state == LEDGER_STATE_FAILED:
                        failure_classes[
                            entry.failure_class or FAILED_CALL
                        ] += 1
                    continue
                if row.get("call_attempted") is not True:
                    states[LEDGER_STATE_FAILED] += 1
                    failure_classes[FAILED_PRE_CALL] += 1
                    continue
                states[LEDGER_STATE_FAILED] += 1
                failure_classes[FAILED_CALL] += 1
        for entry in entries:
            if entry.ledger_id in referenced:
                continue
            states[entry.state] += 1
            if entry.state == LEDGER_STATE_FAILED:
                failure_classes[entry.failure_class or FAILED_CALL] += 1
        return states, failure_classes

    def state_counts(
        self, approval_digest_sha256: str | None = None
    ) -> dict[str, int]:
        if approval_digest_sha256 is not None:
            _require_sha256(
                approval_digest_sha256, name="approval_digest_sha256"
            )
        with self._locked():
            states, _ = self._compute_accounting(approval_digest_sha256)
        return states

    def failure_class_counts(
        self, approval_digest_sha256: str | None = None
    ) -> dict[str, int]:
        if approval_digest_sha256 is not None:
            _require_sha256(
                approval_digest_sha256, name="approval_digest_sha256"
            )
        with self._locked():
            _, failure_classes = self._compute_accounting(
                approval_digest_sha256
            )
        return failure_classes

    def snapshot(self) -> dict[str, Any]:
        with self._locked():
            entries = self._load_entries()
            claims = self._load_claims()
            states, failure_classes = self._compute_accounting(None)
            results = self._load_results(None)
            payload: dict[str, Any] = {
                "contract": CALL_LEDGER_CONTRACT,
                "persistent_contract": PERSISTENT_LEDGER_CONTRACT,
                "ledger_id": self._ledger_id,
                "entries": [entry.to_dict() for entry in entries],
                "used_approvals": [
                    claims[digest].to_dict() for digest in sorted(claims)
                ],
                "entry_count": len(entries),
                "used_approval_count": len(claims),
                "attempted_count": sum(1 for entry in entries if entry.call_attempted),
                "succeeded_count": sum(
                    1 for entry in entries if entry.status == "SUCCEEDED"
                ),
                "failed_count": sum(
                    1 for entry in entries if entry.status == "FAILED"
                ),
                "cancelled_count": sum(
                    1 for entry in entries if entry.status == "CANCELLED"
                ),
                "state_counts": states,
                "failure_class_counts": failure_classes,
                "result_count": len(results),
            }
            payload["snapshot_sha256"] = _digest(payload)
            return payload


@dataclass(frozen=True)
class RealScorerInvocationRequest:
    """Validated request object prepared at the real-scorer call boundary.

    It contains the adapted ``DockingProposal`` and its reviewed call plan, but it is
    not callable.  ``attempt_real_scorer_call`` always refuses it; a future approved
    integration must explicitly replace that boundary after a separate review.
    """

    target_id: str
    candidate_id: str
    source_kind: str
    source_receipt_sha256: str | None
    candidate_identity_sha256: str
    proposal_index: int
    proposal: DockingProposal
    context_fingerprint_sha256: str
    binding_sha256: str
    backend_id: str
    implementation_source_sha256: str
    scorer_config_fingerprint_sha256: str
    scorer_context_fingerprint_sha256: str
    backend_receipt_sha256: str
    call_plan: ExternalScorerCallPlan
    approval_digest_sha256: str
    contract: str = REQUEST_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != REQUEST_CONTRACT:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "real scorer request contract is unknown"
            )
        _require_token(self.target_id, name="target_id")
        if not _TARGET_RE.fullmatch(self.target_id):
            raise ScoringRunnerError(APPROVAL_INVALID, "request target_id must be pdb")
        _require_token(self.candidate_id, name="candidate_id")
        if self.source_kind not in (ORIGINAL_POSE, SUCCESSOR):
            raise ScoringRunnerError(APPROVAL_INVALID, "request source_kind is unknown")
        if self.source_kind == ORIGINAL_POSE and self.source_receipt_sha256 is not None:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "original request cannot carry a receipt"
            )
        if self.source_kind == SUCCESSOR and self.source_receipt_sha256 is None:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "successor request must carry a receipt"
            )
        for name in (
            "candidate_identity_sha256",
            "context_fingerprint_sha256",
            "binding_sha256",
            "implementation_source_sha256",
            "scorer_config_fingerprint_sha256",
            "scorer_context_fingerprint_sha256",
            "backend_receipt_sha256",
            "approval_digest_sha256",
        ):
            _require_sha256(getattr(self, name), name=name)
        if self.source_receipt_sha256 is not None:
            _require_sha256(self.source_receipt_sha256, name="source_receipt_sha256")
        _require_token(self.backend_id, name="backend_id")
        if type(self.proposal_index) is not int or self.proposal_index < 0:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "request proposal_index must be non-negative int"
            )
        if not isinstance(self.proposal, DockingProposal):
            raise ScoringRunnerError(
                APPROVAL_INVALID, "request proposal must be DockingProposal"
            )
        if not isinstance(self.call_plan, ExternalScorerCallPlan):
            raise ScoringRunnerError(
                APPROVAL_INVALID, "request call_plan must be ExternalScorerCallPlan"
            )
        try:
            self.proposal.assert_integrity()
        except (ValueError, TypeError) as exc:
            raise ScoringRunnerError(
                APPROVAL_INVALID, f"request proposal integrity failed: {exc}"
            ) from exc
        plan = self.call_plan
        checks = (
            ("target_id", self.target_id, plan.target_id),
            ("candidate_id", self.candidate_id, plan.candidate_id),
            ("source_kind", self.source_kind, plan.source_kind),
            ("source_receipt_sha256", self.source_receipt_sha256, plan.source_receipt_sha256),
            (
                "candidate_identity_sha256",
                self.candidate_identity_sha256,
                plan.candidate_identity_sha256,
            ),
            (
                "context_fingerprint_sha256",
                self.context_fingerprint_sha256,
                plan.context_fingerprint_sha256,
            ),
            ("backend_id", self.backend_id, plan.backend_id),
            (
                "implementation_source_sha256",
                self.implementation_source_sha256,
                plan.implementation_source_sha256,
            ),
            (
                "scorer_config_fingerprint_sha256",
                self.scorer_config_fingerprint_sha256,
                plan.scorer_config_fingerprint_sha256,
            ),
            (
                "scorer_context_fingerprint_sha256",
                self.scorer_context_fingerprint_sha256,
                plan.scorer_context_fingerprint_sha256,
            ),
            ("backend_receipt_sha256", self.backend_receipt_sha256, plan.backend_receipt_sha256),
            ("proposal_index", self.proposal_index, plan.proposal_index),
        )
        for name, observed, expected in checks:
            if observed != expected:
                raise ScoringRunnerError(
                    APPROVAL_INVALID,
                    f"request {name} does not match its call plan",
                )
        if self.proposal.proposal_index != self.proposal_index:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "proposal index does not match the request"
            )
        if self.proposal.fingerprint_sha256 != plan.proposal_fingerprint_sha256:
            raise ScoringRunnerError(
                APPROVAL_INVALID,
                "proposal fingerprint does not match the validated call plan",
            )

    @property
    def authorization_status(self) -> str:
        return "NOT_APPROVED_FOR_REAL_CALL"

    @property
    def real_scorer_call_approved(self) -> bool:
        return False

    @property
    def call_attempted(self) -> bool:
        return False

    @property
    def real_scorer_called(self) -> bool:
        return False

    @property
    def invocation_target(self) -> str:
        return self.call_plan.invocation_target

    def _payload(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "candidate_id": self.candidate_id,
            "source_kind": self.source_kind,
            "source_receipt_sha256": self.source_receipt_sha256,
            "candidate_identity_sha256": self.candidate_identity_sha256,
            "proposal_index": self.proposal_index,
            "proposal_fingerprint_sha256": self.proposal.fingerprint_sha256,
            "coordinate_fingerprint_sha256": (
                self.proposal.coordinate_fingerprint_sha256
            ),
            "proposal_shape": list(self.proposal.coordinates.shape),
            "torsion_shape": list(self.proposal.torsion_angles.shape),
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "binding_sha256": self.binding_sha256,
            "backend_id": self.backend_id,
            "implementation_source_sha256": self.implementation_source_sha256,
            "scorer_config_fingerprint_sha256": self.scorer_config_fingerprint_sha256,
            "scorer_context_fingerprint_sha256": (
                self.scorer_context_fingerprint_sha256
            ),
            "backend_receipt_sha256": self.backend_receipt_sha256,
            "call_plan_sha256": self.call_plan.call_plan_sha256,
            "approval_digest_sha256": self.approval_digest_sha256,
            "invocation_target": self.invocation_target,
            "authorization_status": self.authorization_status,
            "real_scorer_call_approved": self.real_scorer_call_approved,
            "call_attempted": self.call_attempted,
            "real_scorer_called": self.real_scorer_called,
            "blocked_reason": "blocked: real scorer call not approved",
        }

    @property
    def request_sha256(self) -> str:
        return _digest(self._payload())

    def to_dict(self) -> dict[str, Any]:
        payload = self._payload()
        payload["request_sha256"] = self.request_sha256
        return payload


def build_real_scorer_invocation_request(
    candidate: ExternalPoseInput,
    *,
    context: ExternalScoringContext,
    binding: CandidateScorerBinding,
    facts: ChemistryPoseScorerV1InterfaceFacts | None,
    approval_digest_sha256: str,
) -> RealScorerInvocationRequest:
    """Build and validate a real-scorer request without constructing a scorer."""

    if not isinstance(candidate, ExternalPoseInput):
        raise TypeError("candidate must be ExternalPoseInput")
    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if not isinstance(binding, CandidateScorerBinding):
        raise TypeError("binding must be CandidateScorerBinding")
    _require_sha256(approval_digest_sha256, name="approval_digest_sha256")
    plan = build_real_scorer_call_plan(
        candidate, context=context, binding=binding, facts=facts
    )
    adapted = adapt_external_pose(candidate, context)
    verify_proposal_for_real_scorer(
        adapted.proposal,
        context=context,
        binding=binding,
        expected_proposal_fingerprint_sha256=plan.proposal_fingerprint_sha256,
    )
    return RealScorerInvocationRequest(
        target_id=context.target_id,
        candidate_id=candidate.candidate_id,
        source_kind=candidate.source_kind,
        source_receipt_sha256=candidate.source_receipt_sha256,
        candidate_identity_sha256=candidate.candidate_identity_sha256,
        proposal_index=candidate.proposal_index,
        proposal=adapted.proposal,
        context_fingerprint_sha256=context.fingerprint_sha256,
        binding_sha256=binding_identity_sha256(binding),
        backend_id=binding.backend_id,
        implementation_source_sha256=binding.implementation_source_sha256,
        scorer_config_fingerprint_sha256=binding.scorer_config_fingerprint_sha256,
        scorer_context_fingerprint_sha256=binding.scorer_context_fingerprint_sha256,
        backend_receipt_sha256=binding.backend_receipt_sha256,
        call_plan=plan,
        approval_digest_sha256=approval_digest_sha256,
    )


def attempt_real_scorer_call(
    request: RealScorerInvocationRequest,
) -> RealScorerInvocationRequest:
    """Unconditional real-call guard; always raises before any scorer invocation."""

    if not isinstance(request, RealScorerInvocationRequest):
        raise TypeError("request must be RealScorerInvocationRequest")
    raise RealScorerCallBlockedError(request.call_plan.call_plan_sha256)


@dataclass(frozen=True)
class RunnerScoreReceipt:
    """Per-candidate scored/planned/failed receipt for one runner execution.

    There is deliberately no field that can carry an original score into a
    successor: every receipt is produced by this execution or is explicitly
    ``NOT_SCORED``.  A successor's score can only be filled by an independent score
    attempt recorded under this approval and call ledger.
    """

    run_id: str
    approval_digest_sha256: str
    target_id: str
    candidate_id: str
    source_kind: str
    source_receipt_sha256: str | None
    proposal_index: int
    candidate_identity_sha256: str
    context_fingerprint_sha256: str
    scorer_id: str
    scorer_version: str
    scorer_config_fingerprint_sha256: str
    backend_id: str
    proposal_fingerprint_sha256: str | None
    coordinate_evidence_sha256: str | None
    row_status: str
    score_status: str
    stage: str
    error_code: str | None
    error_message: str | None
    score: float | None
    score_binary64_hex: str | None
    call_ledger_id: str | None
    call_attempted: bool
    call_plan_sha256: str | None
    scorer_receipt_sha256: str | None
    contract: str = RECEIPT_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != RECEIPT_CONTRACT:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "runner receipt contract is unknown"
            )
        _require_token(self.run_id, name="run_id")
        _require_sha256(self.approval_digest_sha256, name="approval_digest_sha256")
        _require_token(self.target_id, name="target_id")
        if not _TARGET_RE.fullmatch(self.target_id):
            raise ScoringRunnerError(APPROVAL_INVALID, "receipt target_id must be pdb")
        _require_token(self.candidate_id, name="candidate_id")
        if self.source_kind not in (ORIGINAL_POSE, SUCCESSOR):
            raise ScoringRunnerError(APPROVAL_INVALID, "receipt source_kind is unknown")
        if self.source_kind == ORIGINAL_POSE and self.source_receipt_sha256 is not None:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "original receipt cannot carry a search receipt"
            )
        if self.source_kind == SUCCESSOR and self.source_receipt_sha256 is None:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "successor receipt must carry a search receipt"
            )
        for name in (
            "candidate_identity_sha256",
            "context_fingerprint_sha256",
            "scorer_config_fingerprint_sha256",
            "approval_digest_sha256",
        ):
            _require_sha256(getattr(self, name), name=name)
        if self.source_receipt_sha256 is not None:
            _require_sha256(self.source_receipt_sha256, name="source_receipt_sha256")
        for name in ("scorer_id", "scorer_version", "backend_id"):
            _require_token(getattr(self, name), name=name)
        if type(self.proposal_index) is not int or self.proposal_index < 0:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "receipt proposal_index must be non-negative int"
            )
        if self.row_status not in (PASS, FAILED, NOT_RUN):
            raise ScoringRunnerError(APPROVAL_INVALID, "receipt row_status is unknown")
        if self.score_status not in (SCORED, SCORE_FAILED, NOT_SCORED):
            raise ScoringRunnerError(
                APPROVAL_INVALID, "receipt score_status is unknown"
            )
        if self.stage not in RUN_STAGES:
            raise ScoringRunnerError(APPROVAL_INVALID, "receipt stage is unknown")
        if type(self.call_attempted) is not bool:
            raise ScoringRunnerError(APPROVAL_INVALID, "call_attempted must be bool")
        for name in (
            "proposal_fingerprint_sha256",
            "coordinate_evidence_sha256",
            "call_plan_sha256",
            "scorer_receipt_sha256",
        ):
            value = getattr(self, name)
            if value is not None:
                _require_sha256(value, name=name)
        if self.call_ledger_id is not None:
            _require_token(self.call_ledger_id, name="call_ledger_id")
        if self.score is not None:
            if isinstance(self.score, bool) or not isinstance(self.score, numbers.Real):
                raise ScoringRunnerError(APPROVAL_INVALID, "receipt score must be real")
            if not math.isfinite(float(self.score)):
                raise ScoringRunnerError(APPROVAL_INVALID, "receipt score must be finite")
        if self.score_binary64_hex is not None:
            if not isinstance(self.score_binary64_hex, str) or len(
                self.score_binary64_hex
            ) != 16 or any(
                character not in "0123456789abcdef"
                for character in self.score_binary64_hex
            ):
                raise ScoringRunnerError(
                    APPROVAL_INVALID, "receipt score hex must be 16 lowercase hex"
                )
        if self.stage == STAGE_SCORE:
            if self.score_status == SCORED:
                if self.row_status != PASS:
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "SCORED receipt must be PASS"
                    )
                if (
                    self.error_code is not None
                    or self.error_message is not None
                    or self.score is None
                    or self.score_binary64_hex is None
                    or not self.call_attempted
                    or self.call_ledger_id is None
                    or self.scorer_receipt_sha256 is None
                    or self.proposal_fingerprint_sha256 is None
                    or self.coordinate_evidence_sha256 is None
                    or self.call_plan_sha256 is not None
                ):
                    raise ScoringRunnerError(
                        APPROVAL_INVALID,
                        "SCORED receipt needs score, ledger, proposal, and seam receipt",
                    )
                if self.score_binary64_hex != _score_hex(float(self.score)):
                    raise ScoringRunnerError(
                        APPROVAL_INVALID,
                        "SCORED receipt score hex does not match the score",
                    )
            elif self.score_status == SCORE_FAILED:
                if self.row_status != FAILED:
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "SCORE_FAILED receipt must be FAILED"
                    )
                if (
                    not self.error_code
                    or not self.error_message
                    or self.score is not None
                    or self.score_binary64_hex is not None
                    or not self.call_attempted
                    or self.call_ledger_id is None
                    or self.scorer_receipt_sha256 is None
                    or self.proposal_fingerprint_sha256 is None
                    or self.coordinate_evidence_sha256 is None
                    or self.call_plan_sha256 is not None
                ):
                    raise ScoringRunnerError(
                        APPROVAL_INVALID,
                        "SCORE_FAILED receipt needs its error and ledger attempt",
                    )
            else:
                raise ScoringRunnerError(
                    APPROVAL_INVALID, "SCORE stage cannot be NOT_SCORED"
                )
        elif self.stage in (STAGE_PLAN, STAGE_DUPLICATE, STAGE_CAP):
            if (
                self.row_status != NOT_RUN
                or self.score_status != NOT_SCORED
                or self.score is not None
                or self.score_binary64_hex is not None
                or self.call_attempted
                or self.call_ledger_id is not None
                or self.scorer_receipt_sha256 is not None
                or self.proposal_fingerprint_sha256 is None
                or self.coordinate_evidence_sha256 is None
            ):
                raise ScoringRunnerError(
                    APPROVAL_INVALID,
                    "non-call receipt must be NOT_RUN/NOT_SCORED with proposal identity",
                )
            if self.stage == STAGE_PLAN:
                if self.call_plan_sha256 is None or self.error_code is not None or self.error_message is not None:
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "PLAN receipt needs a call plan and no error"
                    )
            elif self.stage == STAGE_DUPLICATE:
                if self.call_plan_sha256 is not None or self.error_code != DUPLICATE_POSE or not self.error_message:
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "DUPLICATE receipt needs DUPLICATE_POSE"
                    )
            else:  # STAGE_CAP
                if self.call_plan_sha256 is not None or self.error_code != CALL_CAP_EXCEEDED or not self.error_message:
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "CAP receipt needs CALL_CAP_EXCEEDED"
                    )
        else:  # STAGE_PREP
            if (
                self.row_status != FAILED
                or self.score_status != NOT_SCORED
                or not self.error_code
                or not self.error_message
                or self.score is not None
                or self.score_binary64_hex is not None
                or self.call_attempted
                or self.call_ledger_id is not None
                or self.call_plan_sha256 is not None
                or self.scorer_receipt_sha256 is not None
            ):
                raise ScoringRunnerError(
                    APPROVAL_INVALID,
                    "PREP failure receipt needs its error and no attempted call",
                )

    @property
    def real_scorer_called(self) -> bool:
        return False

    def _payload(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "run_id": self.run_id,
            "approval_digest_sha256": self.approval_digest_sha256,
            "target_id": self.target_id,
            "candidate_id": self.candidate_id,
            "source_kind": self.source_kind,
            "source_receipt_sha256": self.source_receipt_sha256,
            "proposal_index": self.proposal_index,
            "candidate_identity_sha256": self.candidate_identity_sha256,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "scorer_id": self.scorer_id,
            "scorer_version": self.scorer_version,
            "scorer_config_fingerprint_sha256": self.scorer_config_fingerprint_sha256,
            "backend_id": self.backend_id,
            "proposal_fingerprint_sha256": self.proposal_fingerprint_sha256,
            "coordinate_evidence_sha256": self.coordinate_evidence_sha256,
            "row_status": self.row_status,
            "score_status": self.score_status,
            "stage": self.stage,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "score": None if self.score is None else float(self.score),
            "score_binary64_hex": self.score_binary64_hex,
            "call_ledger_id": self.call_ledger_id,
            "call_attempted": self.call_attempted,
            "call_plan_sha256": self.call_plan_sha256,
            "scorer_receipt_sha256": self.scorer_receipt_sha256,
            "real_scorer_called": self.real_scorer_called,
        }

    @property
    def receipt_sha256(self) -> str:
        return _digest(self._payload())

    def to_dict(self) -> dict[str, Any]:
        payload = self._payload()
        payload["receipt_sha256"] = self.receipt_sha256
        return payload


def _make_receipt(
    *,
    run_id: str,
    approval: ScoringRunApproval,
    context: ExternalScoringContext,
    binding: CandidateScorerBinding,
    candidate: ExternalPoseInput,
    row_status: str,
    score_status: str,
    stage: str,
    proposal_fingerprint_sha256: str | None = None,
    coordinate_evidence_sha256: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    score: float | None = None,
    call_ledger_id: str | None = None,
    call_attempted: bool = False,
    call_plan_sha256: str | None = None,
    scorer_receipt_sha256: str | None = None,
) -> RunnerScoreReceipt:
    digest = approval.approval_digest_sha256
    if digest is None:
        raise ScoringRunnerError(APPROVAL_INVALID, "approval has no digest")
    return RunnerScoreReceipt(
        run_id=run_id,
        approval_digest_sha256=digest,
        target_id=context.target_id,
        candidate_id=candidate.candidate_id,
        source_kind=candidate.source_kind,
        source_receipt_sha256=candidate.source_receipt_sha256,
        proposal_index=candidate.proposal_index,
        candidate_identity_sha256=candidate.candidate_identity_sha256,
        context_fingerprint_sha256=context.fingerprint_sha256,
        scorer_id=context.scorer_id,
        scorer_version=context.scorer_version,
        scorer_config_fingerprint_sha256=(
            binding.scorer_config_fingerprint_sha256
        ),
        backend_id=binding.backend_id,
        proposal_fingerprint_sha256=proposal_fingerprint_sha256,
        coordinate_evidence_sha256=coordinate_evidence_sha256,
        row_status=row_status,
        score_status=score_status,
        stage=stage,
        error_code=error_code,
        error_message=error_message,
        score=score,
        score_binary64_hex=None if score is None else _score_hex(score),
        call_ledger_id=call_ledger_id,
        call_attempted=call_attempted,
        call_plan_sha256=call_plan_sha256,
        scorer_receipt_sha256=scorer_receipt_sha256,
    )


@dataclass(frozen=True)
class ScoringRunResult:
    """Immutable full-denominator runner report for one consumed approval."""

    scope: str
    run_id: str
    approval: ScoringRunApproval
    target_id: str
    context_fingerprint_sha256: str
    binding_sha256: str
    backend_id: str
    implementation_source_sha256: str
    scorer_config_fingerprint_sha256: str
    rows: tuple[RunnerScoreReceipt, ...]
    call_entries: tuple[CallLedgerEntry, ...]
    planned_requests: tuple[RealScorerInvocationRequest, ...]
    contract: str = RUN_REPORT_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != RUN_REPORT_CONTRACT:
            raise ScoringRunnerError(APPROVAL_INVALID, "run report contract is unknown")
        if not isinstance(self.approval, ScoringRunApproval):
            raise ScoringRunnerError(APPROVAL_INVALID, "run report needs an approval")
        if self.scope not in RUN_SCOPES or self.approval.scope != self.scope:
            raise ScoringRunnerError(APPROVAL_INVALID, "run report scope is unknown")
        _require_token(self.run_id, name="run_id")
        _require_sha256(
            self.context_fingerprint_sha256, name="context_fingerprint_sha256"
        )
        _require_sha256(self.binding_sha256, name="binding_sha256")
        _require_token(self.backend_id, name="backend_id")
        _require_sha256(
            self.implementation_source_sha256, name="implementation_source_sha256"
        )
        _require_sha256(
            self.scorer_config_fingerprint_sha256,
            name="scorer_config_fingerprint_sha256",
        )
        if not self.rows:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "a run report must account for at least one row"
            )
        if self.approval.approval_digest_sha256 is None:
            raise ScoringRunnerError(APPROVAL_INVALID, "approval has no digest")
        digest = self.approval.approval_digest_sha256
        if digest != self.approval.computed_digest():
            raise ScoringRunnerError(APPROVAL_DIGEST_MISMATCH, "approval digest is invalid")
        if self.target_id != self.approval.target_id:
            raise ScoringRunnerError(APPROVAL_TARGET_MISMATCH, "report target mismatch")
        if self.context_fingerprint_sha256 != self.approval.context_fingerprint_sha256:
            raise ScoringRunnerError(
                APPROVAL_CONTEXT_MISMATCH, "report context mismatch"
            )
        if self.binding_sha256 != self.approval.binding_sha256:
            raise ScoringRunnerError(
                APPROVAL_BINDING_MISMATCH, "report binding mismatch"
            )
        if self.backend_id != self.approval.backend_id:
            raise ScoringRunnerError(APPROVAL_BACKEND_MISMATCH, "report backend mismatch")
        if (
            self.implementation_source_sha256
            != self.approval.implementation_source_sha256
        ):
            raise ScoringRunnerError(APPROVAL_SOURCE_MISMATCH, "report source mismatch")
        if (
            self.scorer_config_fingerprint_sha256
            != self.approval.scorer_config_fingerprint_sha256
        ):
            raise ScoringRunnerError(APPROVAL_CONFIG_MISMATCH, "report config mismatch")
        for row in self.rows:
            if not isinstance(row, RunnerScoreReceipt):
                raise ScoringRunnerError(APPROVAL_INVALID, "run row type is invalid")
            if (
                row.run_id != self.run_id
                or row.approval_digest_sha256 != digest
                or row.target_id != self.target_id
                or row.context_fingerprint_sha256 != self.context_fingerprint_sha256
                or row.backend_id != self.backend_id
                or row.scorer_config_fingerprint_sha256
                != self.scorer_config_fingerprint_sha256
            ):
                raise ScoringRunnerError(
                    APPROVAL_INVALID, "run row does not belong to this run"
                )
        call_rows = [
            row
            for row in self.rows
            if row.call_attempted
        ]
        if self.scope == SF0_SCOPE:
            if self.planned_requests:
                raise ScoringRunnerError(
                    APPROVAL_SCOPE_MISMATCH, "SF-0 cannot carry planned real requests"
                )
            if len(self.call_entries) != len(call_rows):
                raise ScoringRunnerError(
                    APPROVAL_INVALID, "SF-0 ledger attempts do not cover call rows"
                )
            by_id = {entry.ledger_id: entry for entry in self.call_entries}
            seen_ids: set[str] = set()
            for row in call_rows:
                if row.call_ledger_id is None or row.call_ledger_id not in by_id:
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "call row lacks its ledger entry"
                    )
                entry = by_id[row.call_ledger_id]
                if (
                    entry.candidate_id != row.candidate_id
                    or entry.proposal_fingerprint_sha256
                    != row.proposal_fingerprint_sha256
                    or entry.status not in CALL_LEDGER_FINAL_STATUSES
                ):
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "ledger entry does not match its row"
                    )
                seen_ids.add(entry.ledger_id)
            if len(seen_ids) != len(self.call_entries):
                raise ScoringRunnerError(
                    APPROVAL_INVALID, "unmatched ledger entries in SF-0 result"
                )
            for entry in self.call_entries:
                if entry.approval_digest_sha256 != digest:
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "ledger entry belongs to another approval"
                    )
        else:
            if self.call_entries or call_rows:
                raise ScoringRunnerError(
                    APPROVAL_SCOPE_MISMATCH, "SF-1 preparation cannot attempt calls"
                )
            plan_rows = [row for row in self.rows if row.stage == STAGE_PLAN]
            if len(plan_rows) != len(self.planned_requests):
                raise ScoringRunnerError(
                    APPROVAL_INVALID, "SF-1 planned rows and requests disagree"
                )
            for row, request in zip(plan_rows, self.planned_requests):
                if not isinstance(request, RealScorerInvocationRequest):
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "planned request type is invalid"
                    )
                if (
                    row.candidate_id != request.candidate_id
                    or row.call_plan_sha256 != request.call_plan.call_plan_sha256
                    or row.proposal_fingerprint_sha256
                    != request.proposal.fingerprint_sha256
                    or request.approval_digest_sha256 != digest
                    or request.target_id != self.target_id
                    or request.context_fingerprint_sha256
                    != self.context_fingerprint_sha256
                    or request.binding_sha256 != self.binding_sha256
                ):
                    raise ScoringRunnerError(
                        APPROVAL_INVALID, "planned request does not match its row"
                    )
            if len({request.candidate_id for request in self.planned_requests}) != len(
                self.planned_requests
            ):
                raise ScoringRunnerError(
                    APPROVAL_INVALID, "planned requests contain duplicate candidates"
                )
        if (
            self.pass_count + self.failed_count + self.not_run_count
            != self.requested_count
        ):
            raise ScoringRunnerError(
                APPROVAL_INVALID, "run rows do not preserve the denominator"
            )
        if self.real_scorer_call_count != 0:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "runner must record zero real scorer calls"
            )
        if self.scope == SF0_SCOPE and self.call_attempted_count > self.approval.max_calls:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "SF-0 attempts exceed approved max_calls"
            )
        if self.scope == SF1_SCOPE and len(self.planned_requests) > self.approval.max_calls:
            raise ScoringRunnerError(
                APPROVAL_INVALID, "SF-1 plans exceed approved max_calls"
            )

    @property
    def requested_count(self) -> int:
        return len(self.rows)

    @property
    def pass_count(self) -> int:
        return sum(row.row_status == PASS for row in self.rows)

    @property
    def failed_count(self) -> int:
        return sum(row.row_status == FAILED for row in self.rows)

    @property
    def not_run_count(self) -> int:
        return sum(row.row_status == NOT_RUN for row in self.rows)

    @property
    def scored_count(self) -> int:
        return sum(row.score_status == SCORED for row in self.rows)

    @property
    def score_failed_count(self) -> int:
        return sum(row.score_status == SCORE_FAILED for row in self.rows)

    @property
    def not_scored_count(self) -> int:
        return sum(row.score_status == NOT_SCORED for row in self.rows)

    @property
    def planned_count(self) -> int:
        return sum(row.stage == STAGE_PLAN for row in self.rows)

    @property
    def duplicate_count(self) -> int:
        return sum(row.stage == STAGE_DUPLICATE for row in self.rows)

    @property
    def cap_not_run_count(self) -> int:
        return sum(row.stage == STAGE_CAP for row in self.rows)

    @property
    def prep_failed_count(self) -> int:
        return sum(row.stage == STAGE_PREP for row in self.rows)

    @property
    def call_attempted_count(self) -> int:
        return sum(row.call_attempted for row in self.rows)

    @property
    def real_scorer_call_count(self) -> int:
        return sum(row.real_scorer_called for row in self.rows)

    @property
    def authorization_status(self) -> str:
        if self.scope == SF0_SCOPE:
            return "APPROVED_FOR_SYNTHETIC_MOCK_ONLY"
        return "PREPARATION_ONLY"

    @property
    def real_scorer_call_approved(self) -> bool:
        return False

    def summary(self) -> dict[str, Any]:
        failure_reasons: dict[str, int] = {}
        for row in self.rows:
            if row.row_status == PASS or row.stage == STAGE_PLAN:
                continue
            label = f"{row.row_status}:{row.stage}:{row.error_code}"
            failure_reasons[label] = failure_reasons.get(label, 0) + 1
        return {
            "requested": self.requested_count,
            "pass": self.pass_count,
            "failed": self.failed_count,
            "not_run": self.not_run_count,
            "scored": self.scored_count,
            "score_failed": self.score_failed_count,
            "not_scored": self.not_scored_count,
            "planned": self.planned_count,
            "duplicate": self.duplicate_count,
            "cap_not_run": self.cap_not_run_count,
            "prep_failed": self.prep_failed_count,
            "call_attempted": self.call_attempted_count,
            "real_scorer_called": self.real_scorer_call_count,
            "denominator_preserved": (
                self.pass_count + self.failed_count + self.not_run_count
                == self.requested_count
            ),
            "failure_reasons": dict(sorted(failure_reasons.items())),
        }

    def _payload(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "scope": self.scope,
            "run_id": self.run_id,
            "approval": self.approval.to_dict(),
            "target_id": self.target_id,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "binding_sha256": self.binding_sha256,
            "backend_id": self.backend_id,
            "implementation_source_sha256": self.implementation_source_sha256,
            "scorer_config_fingerprint_sha256": self.scorer_config_fingerprint_sha256,
            "rows": [row.to_dict() for row in self.rows],
            "planned_requests": [request.to_dict() for request in self.planned_requests],
            "call_entries": [entry.to_dict() for entry in self.call_entries],
            "summary": self.summary(),
            "authorization_status": self.authorization_status,
            "real_scorer_call_approved": self.real_scorer_call_approved,
            "call_attempted_count": self.call_attempted_count,
            "real_scorer_call_count": self.real_scorer_call_count,
            "blocked_reason": "blocked: real scorer call not approved",
        }

    @property
    def result_sha256(self) -> str:
        return _digest(self._payload())

    def to_dict(self) -> dict[str, Any]:
        payload = self._payload()
        payload["result_sha256"] = self.result_sha256
        return payload


class ExternalScoringRunner:
    """Approval-gated SF-0 mock runner and SF-1 preparation entry point."""

    def __init__(
        self,
        *,
        context: ExternalScoringContext,
        binding: CandidateScorerBinding,
        facts: ChemistryPoseScorerV1InterfaceFacts | None = None,
        ledger: ScoringCallLedger | None = None,
        scorer: object | None = None,
    ) -> None:
        if not isinstance(context, ExternalScoringContext):
            raise TypeError("context must be ExternalScoringContext")
        if not isinstance(binding, CandidateScorerBinding):
            raise TypeError("binding must be CandidateScorerBinding")
        if ledger is not None and not isinstance(ledger, ScoringCallLedger):
            raise TypeError("ledger must be ScoringCallLedger")
        self._assert_binding_context(context, binding)
        if facts is not None and not isinstance(
            facts, ChemistryPoseScorerV1InterfaceFacts
        ):
            raise TypeError("facts must be ChemistryPoseScorerV1InterfaceFacts")
        if facts is not None:
            verify_real_scorer_binding(context, binding, facts=facts)
        self._context = context
        self._binding = binding
        self._facts = facts
        self._ledger = ScoringCallLedger() if ledger is None else ledger
        self._scorer = scorer

    @staticmethod
    def _assert_binding_context(
        context: ExternalScoringContext, binding: CandidateScorerBinding
    ) -> None:
        if binding.shared_context_fingerprint_sha256 != context.fingerprint_sha256:
            raise ScoringRunnerError(
                CONTEXT_MISMATCH,
                "binding was created for a different shared target context",
            )
        try:
            context.assert_scorer_identity(
                scorer_id=binding.scorer_id,
                scorer_version=binding.scorer_version,
                config_fingerprint_sha256=(
                    binding.scorer_config_fingerprint_sha256
                ),
            )
        except ExternalScoringContextMismatch as exc:
            code = (
                SCORER_CONFIG_MISMATCH
                if exc.field_name == "scorer_config_sha256"
                else SCORER_IDENTITY_MISMATCH
            )
            raise ScoringRunnerError(code, str(exc)) from exc
        if (
            binding.problem_fingerprint_sha256
            != context.problem_fingerprint_sha256
            or binding.search_space_fingerprint_sha256
            != context.search_space_fingerprint_sha256
        ):
            raise ScoringRunnerError(
                CONTEXT_MISMATCH,
                "binding problem/search-space fingerprint does not match the context",
            )

    @property
    def context(self) -> ExternalScoringContext:
        return self._context

    @property
    def binding(self) -> CandidateScorerBinding:
        return self._binding

    @property
    def ledger(self) -> ScoringCallLedger:
        return self._ledger

    @property
    def scorer(self) -> object | None:
        return self._scorer

    def _assert_batch_matches(
        self,
        batch: ExternalScoringBatchInput,
        approval: ScoringRunApproval | None,
        *,
        expected_scope: str,
        now: datetime,
    ) -> ScoringRunApproval:
        if not isinstance(batch, ExternalScoringBatchInput):
            raise TypeError("batch must be ExternalScoringBatchInput")
        if batch.target_id != self._context.target_id:
            raise ScoringRunnerError(
                APPROVAL_TARGET_MISMATCH,
                "batch target does not match this runner target",
            )
        try:
            self._context.assert_same_context(batch.context)
        except ExternalScoringContextMismatch as exc:
            raise ScoringRunnerError(
                CONTEXT_MISMATCH,
                "batch context is not this runner's shared target context",
            ) from exc
        return verify_scoring_run_approval(
            approval,
            batch=batch,
            context=self._context,
            binding=self._binding,
            expected_scope=expected_scope,
            now=now,
        )

    @staticmethod
    def _run_id(approval: ScoringRunApproval) -> str:
        digest = approval.approval_digest_sha256
        if digest is None:
            raise ScoringRunnerError(APPROVAL_INVALID, "approval has no digest")
        return f"run-{digest[:24]}"

    def run_sf0(
        self,
        approval: ScoringRunApproval | None,
        batch: ExternalScoringBatchInput,
        *,
        scorer: object | None = None,
        now: datetime | None = None,
    ) -> ScoringRunResult:
        """Execute one synthetic/mock SF-0 run under an explicit single-use approval."""

        if not isinstance(batch, ExternalScoringBatchInput):
            raise TypeError("batch must be ExternalScoringBatchInput")
        chosen = self._scorer if scorer is None else scorer
        if chosen is None:
            raise ScoringRunnerError(
                RUNNER_SCORER_REQUIRED, "SF-0 requires an injected mock scorer seam"
            )
        seam_receipt = validate_external_scorer(chosen, self._context)
        verify_connector_backend_identity(
            self._binding, expected_backend_id=seam_receipt.resolved_backend_id
        )
        now_utc = _resolve_now(now)
        checked = self._assert_batch_matches(
            batch, approval, expected_scope=SF0_SCOPE, now=now_utc
        )
        run_id = self._run_id(checked)
        self._ledger.claim_approval(checked, run_id=run_id, now=now_utc)
        rows: list[RunnerScoreReceipt] = []
        seen: dict[str, str] = {}
        attempted = 0
        for candidate in batch.candidates:
            try:
                adapted = adapt_external_pose(candidate, self._context)
                proposal_fingerprint = verify_proposal_for_real_scorer(
                    adapted.proposal,
                    context=self._context,
                    binding=self._binding,
                )
            except ExternalPoseAdapterError as exc:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=NOT_SCORED,
                        stage=STAGE_PREP,
                        error_code=exc.code,
                        error_message=exc.message,
                    )
                )
                continue
            except ExternalScorerConnectorError as exc:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=NOT_SCORED,
                        stage=STAGE_PREP,
                        error_code=exc.code,
                        error_message=str(exc),
                    )
                )
                continue
            except Exception as exc:  # never drop a candidate from the denominator
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=NOT_SCORED,
                        stage=STAGE_PREP,
                        error_code=SCORE_CONTRACT_VIOLATION,
                        error_message=f"unexpected preparation failure: {type(exc).__name__}: {exc}",
                    )
                )
                continue
            evidence = adapted.coordinate_evidence_sha256
            if evidence in seen:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=NOT_RUN,
                        score_status=NOT_SCORED,
                        stage=STAGE_DUPLICATE,
                        proposal_fingerprint_sha256=proposal_fingerprint,
                        coordinate_evidence_sha256=evidence,
                        error_code=DUPLICATE_POSE,
                        error_message=(
                            "duplicate canonical pose of candidate "
                            f"{seen[evidence]!r}"
                        ),
                    )
                )
                continue
            seen[evidence] = candidate.candidate_id
            if attempted >= checked.max_calls:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=NOT_RUN,
                        score_status=NOT_SCORED,
                        stage=STAGE_CAP,
                        proposal_fingerprint_sha256=proposal_fingerprint,
                        coordinate_evidence_sha256=evidence,
                        error_code=CALL_CAP_EXCEEDED,
                        error_message="candidate exceeds the approval max_calls cap",
                    )
                )
                continue
            entry = self._ledger.reserve_call(
                checked,
                run_id=run_id,
                candidate_id=candidate.candidate_id,
                proposal_index=candidate.proposal_index,
                proposal_fingerprint_sha256=proposal_fingerprint,
                context_fingerprint_sha256=self._context.fingerprint_sha256,
                backend_id=self._binding.backend_id,
            )
            attempted += 1
            try:
                returned = chosen.score(adapted.proposal, context=self._context)
            except ScoringCallCancelled as exc:
                self._ledger.finalize_call(
                    entry.ledger_id,
                    status="CANCELLED",
                    error_code=CALL_CANCELLED,
                    error_message=f"{type(exc).__name__}: {exc}",
                )
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=SCORE_FAILED,
                        stage=STAGE_SCORE,
                        proposal_fingerprint_sha256=proposal_fingerprint,
                        coordinate_evidence_sha256=evidence,
                        error_code=CALL_CANCELLED,
                        error_message=f"{type(exc).__name__}: {exc}",
                        call_ledger_id=entry.ledger_id,
                        call_attempted=True,
                        scorer_receipt_sha256=seam_receipt.receipt_sha256,
                    )
                )
                continue
            except Exception as exc:
                self._ledger.finalize_call(
                    entry.ledger_id,
                    status="FAILED",
                    error_code=SCORER_RAISED,
                    error_message=f"{type(exc).__name__}: {exc}",
                )
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=SCORE_FAILED,
                        stage=STAGE_SCORE,
                        proposal_fingerprint_sha256=proposal_fingerprint,
                        coordinate_evidence_sha256=evidence,
                        error_code=SCORER_RAISED,
                        error_message=f"{type(exc).__name__}: {exc}",
                        call_ledger_id=entry.ledger_id,
                        call_attempted=True,
                        scorer_receipt_sha256=seam_receipt.receipt_sha256,
                    )
                )
                continue
            score_error: tuple[str, str] | None = None
            score_value: float | None = None
            if isinstance(returned, bool) or not isinstance(returned, numbers.Real):
                score_error = (
                    SCORER_CONTRACT_VIOLATION,
                    f"scorer returned a non-real value: {type(returned).__name__}",
                )
            else:
                try:
                    score_value = float(returned)
                except (OverflowError, ValueError) as exc:
                    score_error = (
                        SCORE_CONTRACT_VIOLATION,
                        f"scorer value cannot be represented as float: {type(exc).__name__}",
                    )
                else:
                    if not math.isfinite(score_value):
                        score_error = (
                            NON_FINITE_SCORE,
                            "scorer returned a non-finite score",
                        )
            if score_error is not None:
                code, message = score_error
                self._ledger.finalize_call(
                    entry.ledger_id,
                    status="FAILED",
                    error_code=code,
                    error_message=message,
                )
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=SCORE_FAILED,
                        stage=STAGE_SCORE,
                        proposal_fingerprint_sha256=proposal_fingerprint,
                        coordinate_evidence_sha256=evidence,
                        error_code=code,
                        error_message=message,
                        call_ledger_id=entry.ledger_id,
                        call_attempted=True,
                        scorer_receipt_sha256=seam_receipt.receipt_sha256,
                    )
                )
                continue
            assert score_value is not None
            self._ledger.finalize_call(entry.ledger_id, status="SUCCEEDED")
            rows.append(
                _make_receipt(
                    run_id=run_id,
                    approval=checked,
                    context=self._context,
                    binding=self._binding,
                    candidate=candidate,
                    row_status=PASS,
                    score_status=SCORED,
                    stage=STAGE_SCORE,
                    proposal_fingerprint_sha256=proposal_fingerprint,
                    coordinate_evidence_sha256=evidence,
                    score=score_value,
                    call_ledger_id=entry.ledger_id,
                    call_attempted=True,
                    scorer_receipt_sha256=seam_receipt.receipt_sha256,
                )
            )
        digest = checked.approval_digest_sha256
        assert digest is not None
        result = ScoringRunResult(
            scope=SF0_SCOPE,
            run_id=run_id,
            approval=checked,
            target_id=self._context.target_id,
            context_fingerprint_sha256=self._context.fingerprint_sha256,
            binding_sha256=binding_identity_sha256(self._binding),
            backend_id=self._binding.backend_id,
            implementation_source_sha256=self._binding.implementation_source_sha256,
            scorer_config_fingerprint_sha256=(
                self._binding.scorer_config_fingerprint_sha256
            ),
            rows=tuple(rows),
            call_entries=self._ledger.entries_for_approval(digest),
            planned_requests=(),
        )
        self._publish_result_if_persistent(result)
        return result

    def _publish_result_if_persistent(self, result: ScoringRunResult) -> None:
        ledger = self._ledger
        if isinstance(ledger, PersistentScoringCallLedger):
            ledger.publish_result(result)

    def prepare_sf1(
        self,
        approval: ScoringRunApproval | None,
        batch: ExternalScoringBatchInput,
        *,
        now: datetime | None = None,
    ) -> ScoringRunResult:
        """Validate up to the real-call boundary without making any scorer call."""

        if not isinstance(batch, ExternalScoringBatchInput):
            raise TypeError("batch must be ExternalScoringBatchInput")
        now_utc = _resolve_now(now)
        checked = self._assert_batch_matches(
            batch, approval, expected_scope=SF1_SCOPE, now=now_utc
        )
        checked_facts = verify_real_scorer_binding(
            self._context, self._binding, facts=self._facts
        )
        verify_connector_backend_identity(
            self._binding, expected_backend_id=checked.backend_id
        )
        run_id = self._run_id(checked)
        self._ledger.claim_approval(checked, run_id=run_id, now=now_utc)
        rows: list[RunnerScoreReceipt] = []
        planned_requests: list[RealScorerInvocationRequest] = []
        seen: dict[str, str] = {}
        for candidate in batch.candidates:
            try:
                adapted = adapt_external_pose(candidate, self._context)
            except ExternalPoseAdapterError as exc:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=NOT_SCORED,
                        stage=STAGE_PREP,
                        error_code=exc.code,
                        error_message=exc.message,
                    )
                )
                continue
            except Exception as exc:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=NOT_SCORED,
                        stage=STAGE_PREP,
                        error_code=SCORE_CONTRACT_VIOLATION,
                        error_message=f"unexpected preparation failure: {type(exc).__name__}: {exc}",
                    )
                )
                continue
            evidence = adapted.coordinate_evidence_sha256
            if evidence in seen:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=NOT_RUN,
                        score_status=NOT_SCORED,
                        stage=STAGE_DUPLICATE,
                        proposal_fingerprint_sha256=adapted.proposal.fingerprint_sha256,
                        coordinate_evidence_sha256=evidence,
                        error_code=DUPLICATE_POSE,
                        error_message=(
                            "duplicate canonical pose of candidate "
                            f"{seen[evidence]!r}"
                        ),
                    )
                )
                continue
            seen[evidence] = candidate.candidate_id
            if len(planned_requests) >= checked.max_calls:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=NOT_RUN,
                        score_status=NOT_SCORED,
                        stage=STAGE_CAP,
                        proposal_fingerprint_sha256=adapted.proposal.fingerprint_sha256,
                        coordinate_evidence_sha256=evidence,
                        error_code=CALL_CAP_EXCEEDED,
                        error_message="candidate exceeds the approval max_calls cap",
                    )
                )
                continue
            try:
                plan = build_real_scorer_call_plan(
                    candidate,
                    context=self._context,
                    binding=self._binding,
                    facts=checked_facts,
                )
                if plan.proposal_fingerprint_sha256 != adapted.proposal.fingerprint_sha256:
                    raise ScoringRunnerError(
                        APPROVAL_INVALID,
                        "call plan proposal fingerprint disagrees with adapted proposal",
                    )
                request = RealScorerInvocationRequest(
                    target_id=self._context.target_id,
                    candidate_id=candidate.candidate_id,
                    source_kind=candidate.source_kind,
                    source_receipt_sha256=candidate.source_receipt_sha256,
                    candidate_identity_sha256=candidate.candidate_identity_sha256,
                    proposal_index=candidate.proposal_index,
                    proposal=adapted.proposal,
                    context_fingerprint_sha256=self._context.fingerprint_sha256,
                    binding_sha256=binding_identity_sha256(self._binding),
                    backend_id=self._binding.backend_id,
                    implementation_source_sha256=(
                        self._binding.implementation_source_sha256
                    ),
                    scorer_config_fingerprint_sha256=(
                        self._binding.scorer_config_fingerprint_sha256
                    ),
                    scorer_context_fingerprint_sha256=(
                        self._binding.scorer_context_fingerprint_sha256
                    ),
                    backend_receipt_sha256=self._binding.backend_receipt_sha256,
                    call_plan=plan,
                    approval_digest_sha256=checked.approval_digest_sha256,
                )
            except ExternalPoseAdapterError as exc:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=NOT_SCORED,
                        stage=STAGE_PREP,
                        error_code=exc.code,
                        error_message=exc.message,
                    )
                )
                continue
            except ExternalScorerConnectorError as exc:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=NOT_SCORED,
                        stage=STAGE_PREP,
                        error_code=exc.code,
                        error_message=str(exc),
                    )
                )
                continue
            except ScoringRunnerError as exc:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=NOT_SCORED,
                        stage=STAGE_PREP,
                        error_code=exc.code,
                        error_message=exc.message,
                    )
                )
                continue
            except Exception as exc:
                rows.append(
                    _make_receipt(
                        run_id=run_id,
                        approval=checked,
                        context=self._context,
                        binding=self._binding,
                        candidate=candidate,
                        row_status=FAILED,
                        score_status=NOT_SCORED,
                        stage=STAGE_PREP,
                        error_code="CALL_PLAN_FAILED",
                        error_message=f"{type(exc).__name__}: {exc}",
                    )
                )
                continue
            planned_requests.append(request)
            rows.append(
                _make_receipt(
                    run_id=run_id,
                    approval=checked,
                    context=self._context,
                    binding=self._binding,
                    candidate=candidate,
                    row_status=NOT_RUN,
                    score_status=NOT_SCORED,
                    stage=STAGE_PLAN,
                    proposal_fingerprint_sha256=plan.proposal_fingerprint_sha256,
                    coordinate_evidence_sha256=plan.coordinate_evidence_sha256,
                    call_plan_sha256=plan.call_plan_sha256,
                )
            )
        result = ScoringRunResult(
            scope=SF1_SCOPE,
            run_id=run_id,
            approval=checked,
            target_id=self._context.target_id,
            context_fingerprint_sha256=self._context.fingerprint_sha256,
            binding_sha256=binding_identity_sha256(self._binding),
            backend_id=self._binding.backend_id,
            implementation_source_sha256=self._binding.implementation_source_sha256,
            scorer_config_fingerprint_sha256=(
                self._binding.scorer_config_fingerprint_sha256
            ),
            rows=tuple(rows),
            call_entries=(),
            planned_requests=tuple(planned_requests),
        )
        self._publish_result_if_persistent(result)
        return result
