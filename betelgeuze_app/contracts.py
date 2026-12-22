"""Small, dependency-free contracts for the Phase 2 application facade.

The facade never turns a capability descriptor into an execution grant.  The
descriptor is deliberately read-only: ``execution_enabled`` and
``customer_execution_enabled`` are always false at this boundary.  Existing
product and Engine v2 commands remain responsible for their own validation and
fail-closed checks.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import hashlib
import json
import re
from typing import Any

CAPABILITY_SNAPSHOT_SCHEMA_VERSION = "betelgeuze.unified_capability_snapshot/1.0.0"
FACADE_STATUS_SCHEMA_VERSION = "betelgeuze.facade_status/1.0.0"
DOCTOR_SCHEMA_VERSION = "betelgeuze.facade_doctor/1.0.0"
RUN_REQUEST_SCHEMA_VERSION = "betelgeuze.run_request/1.0.0"
RUN_RECEIPT_SCHEMA_VERSION = "betelgeuze.run_receipt/1.0.0"

PRODUCERS = frozenset({"product", "engine_v2"})
_SHA256_HEX_RE = re.compile(r"[0-9a-f]{64}")
_ARTIFACT_REQUIRED_FIELDS = frozenset({"path", "sha256"})
_REQUEST_REQUIRED_FIELDS = frozenset(
    {
        "schema_version",
        "request_id",
        "lane",
        "capability_key",
        "inputs",
        "config",
    }
)
_RECEIPT_REQUIRED_FIELDS = frozenset(
    {
        "schema_version",
        "run_id",
        "request_id",
        "capability_key",
        "status",
        "started_at",
        "finished_at",
        "code_revision",
        "artifacts",
        "error",
    }
)


def _require_string(value: Any, field_name: str) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")


def _require_nonempty_string(value: Any, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")


def _require_mapping(value: Any, field_name: str) -> None:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field_name} must be a mapping")


def _require_exact_keys(
    payload: Any,
    required: frozenset[str],
    contract_name: str,
) -> None:
    _require_mapping(payload, f"{contract_name} payload")
    keys = set(payload)
    missing = required - keys
    if missing:
        raise ValueError(
            f"{contract_name} missing required fields: {sorted(map(str, missing))}"
        )
    unexpected = keys - required
    if unexpected:
        raise ValueError(
            f"{contract_name} has unexpected fields: {sorted(map(str, unexpected))}"
        )


def _validate_artifact(value: Any, index: int) -> None:
    field_prefix = f"artifacts[{index}]"
    _require_mapping(value, field_prefix)
    missing = _ARTIFACT_REQUIRED_FIELDS - set(value)
    if missing:
        raise ValueError(
            f"{field_prefix} missing required fields: {sorted(map(str, missing))}"
        )
    _require_nonempty_string(value["path"], f"{field_prefix}.path")
    sha256 = value["sha256"]
    if not isinstance(sha256, str) or _SHA256_HEX_RE.fullmatch(sha256) is None:
        raise ValueError(
            f"{field_prefix}.sha256 must be 64 lowercase hexadecimal characters"
        )
    if "size" in value:
        size = value["size"]
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise ValueError(f"{field_prefix}.size must be a non-negative integer")


class FacadeError(Exception):
    """A structured, user-facing facade error."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        category: str = "facade_error",
        retryable: bool = False,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        self.code = str(code)
        self.message = str(message)
        self.category = str(category)
        self.retryable = bool(retryable)
        self.details = dict(details or {})
        super().__init__(f"{self.code}: {self.message}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "category": self.category,
            "message": self.message,
            "retryable": self.retryable,
            "details": dict(self.details),
        }


def canonical_json_bytes(payload: Any) -> bytes:
    """Return deterministic UTF-8 JSON suitable for hashing."""

    return json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def canonical_json_sha256(payload: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


@dataclass(frozen=True)
class CapabilityDescriptor:
    """A normalized, read-only capability row from either producer."""

    registry_key: str
    capability_id: str
    producer: str
    domain: str
    status: str
    claim_state: str
    accounting_green: bool
    scientific_validity_green: bool
    execution_enabled: bool
    internal_execution_enabled: bool
    customer_execution_enabled: bool
    claim_safe: bool
    owner: str
    risk: str
    blockers: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    definition_of_done: tuple[str, ...] = ()
    evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.producer not in PRODUCERS:
            raise ValueError(f"unsupported producer: {self.producer!r}")
        if self.execution_enabled or self.customer_execution_enabled:
            raise ValueError("facade capability descriptors must be read-only")

    def to_dict(self) -> dict[str, Any]:
        return {
            "registry_key": self.registry_key,
            "capability_id": self.capability_id,
            "producer": self.producer,
            "domain": self.domain,
            "status": self.status,
            "claim_state": self.claim_state,
            "accounting_green": self.accounting_green,
            "scientific_validity_green": self.scientific_validity_green,
            "execution_enabled": self.execution_enabled,
            "internal_execution_enabled": self.internal_execution_enabled,
            "customer_execution_enabled": self.customer_execution_enabled,
            "claim_safe": self.claim_safe,
            "owner": self.owner,
            "risk": self.risk,
            "blockers": list(self.blockers),
            "dependencies": list(self.dependencies),
            "definition_of_done": list(self.definition_of_done),
            "evidence_refs": list(self.evidence_refs),
        }


@dataclass(frozen=True)
class RunRequest:
    """Phase 1 run-request contract; the facade does not execute it."""

    request_id: str
    lane: str
    capability_key: str
    inputs: Mapping[str, Any] = field(default_factory=dict)
    config: Mapping[str, Any] = field(default_factory=dict)
    schema_version: str = RUN_REQUEST_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != RUN_REQUEST_SCHEMA_VERSION:
            raise ValueError(
                f"schema_version must be {RUN_REQUEST_SCHEMA_VERSION!r}"
            )
        _require_nonempty_string(self.request_id, "request_id")
        _require_nonempty_string(self.lane, "lane")
        _require_nonempty_string(self.capability_key, "capability_key")
        _require_mapping(self.inputs, "inputs")
        _require_mapping(self.config, "config")

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "RunRequest":
        """Build a request from the exact JSON-schema object shape."""

        _require_exact_keys(payload, _REQUEST_REQUIRED_FIELDS, "RunRequest")
        return cls(**payload)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "request_id": self.request_id,
            "lane": self.lane,
            "capability_key": self.capability_key,
            "inputs": dict(self.inputs),
            "config": dict(self.config),
        }


@dataclass(frozen=True)
class RunReceipt:
    """Phase 1 run-receipt contract; historical runs remain evidence only."""

    run_id: str
    request_id: str
    capability_key: str
    status: str
    started_at: str
    finished_at: str
    code_revision: str = ""
    artifacts: tuple[Mapping[str, Any], ...] = ()
    error: Mapping[str, Any] | None = None
    schema_version: str = RUN_RECEIPT_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != RUN_RECEIPT_SCHEMA_VERSION:
            raise ValueError(
                f"schema_version must be {RUN_RECEIPT_SCHEMA_VERSION!r}"
            )
        for field_name in (
            "run_id",
            "request_id",
            "capability_key",
            "status",
            "started_at",
            "finished_at",
        ):
            _require_nonempty_string(getattr(self, field_name), field_name)
        _require_string(self.code_revision, "code_revision")
        if isinstance(self.artifacts, (str, bytes)) or not isinstance(
            self.artifacts, Sequence
        ):
            raise ValueError("artifacts must be a sequence of mappings")
        for index, artifact in enumerate(self.artifacts):
            _validate_artifact(artifact, index)
        if self.error is not None:
            _require_mapping(self.error, "error")

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "RunReceipt":
        """Build a receipt from the exact JSON-schema top-level object shape."""

        _require_exact_keys(payload, _RECEIPT_REQUIRED_FIELDS, "RunReceipt")
        return cls(**payload)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "request_id": self.request_id,
            "capability_key": self.capability_key,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "code_revision": self.code_revision,
            "artifacts": [dict(item) for item in self.artifacts],
            "error": None if self.error is None else dict(self.error),
        }


def ensure_string_sequence(values: Sequence[Any] | None) -> tuple[str, ...]:
    """Normalize loose registry values without inventing missing evidence."""

    if values is None:
        return ()
    if isinstance(values, (str, bytes)):
        return (str(values),)
    result: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text:
            result.append(text)
    return tuple(result)
