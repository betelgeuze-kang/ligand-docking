"""Small, dependency-free contracts for the Phase 2 application facade.

The facade never turns a capability descriptor into an execution grant.  The
descriptor is deliberately read-only: ``execution_enabled`` and
``customer_execution_enabled`` are always false at this boundary.  Existing
product and Engine v2 commands remain responsible for their own validation and
fail-closed checks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from typing import Any, Mapping, Sequence

CAPABILITY_SNAPSHOT_SCHEMA_VERSION = "betelgeuze.unified_capability_snapshot/1.0.0"
FACADE_STATUS_SCHEMA_VERSION = "betelgeuze.facade_status/1.0.0"
DOCTOR_SCHEMA_VERSION = "betelgeuze.facade_doctor/1.0.0"
RUN_REQUEST_SCHEMA_VERSION = "betelgeuze.run_request/1.0.0"
RUN_RECEIPT_SCHEMA_VERSION = "betelgeuze.run_receipt/1.0.0"

PRODUCERS = frozenset({"product", "engine_v2"})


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
