"""Build the unified capability snapshot from existing registries."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml

from .contracts import (
    CAPABILITY_SNAPSHOT_SCHEMA_VERSION,
    PRODUCERS,
    CapabilityDescriptor,
    canonical_json_sha256,
    ensure_string_sequence,
)

DEFAULT_ROOT = Path(__file__).resolve().parents[1]
PRODUCT_MATRIX_RELATIVE_PATH = "config/product_capability_matrix.yaml"
FACADE_VERSION = "0.1.0"

_PRODUCT_CLAIM_SAFE_STATES = frozenset({"restricted_local_allowed"})


def _text(value: Any) -> str:
    return str(value or "").strip()


def _bool(value: Any) -> bool:
    return value is True


def _ascii_sequence(value: Any) -> tuple[str, ...]:
    if isinstance(value, list):
        return ensure_string_sequence(value)
    return ()


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _product_descriptors(
    matrix: dict[str, Any],
    verification: dict[str, Any],
) -> list[CapabilityDescriptor]:
    summary = verification.get("summary") if isinstance(verification.get("summary"), dict) else {}
    verification_blockers = _ascii_sequence(summary.get("blocked_checks"))
    capabilities = matrix.get("capabilities") if isinstance(matrix.get("capabilities"), list) else []
    descriptors: list[CapabilityDescriptor] = []
    for index, row in enumerate(capabilities):
        if not isinstance(row, dict):
            continue
        capability_id = _text(row.get("id")) or f"row_{index}"
        claim_state = _text(row.get("claim_state")) or "blocked"
        descriptors.append(
            CapabilityDescriptor(
                registry_key=f"product:{capability_id}",
                capability_id=capability_id,
                producer="product",
                domain=_text(row.get("domain")) or "product",
                status=_text(row.get("current_state")) or "unknown",
                claim_state=claim_state,
                accounting_green=_bool(row.get("accounting_green")),
                scientific_validity_green=_bool(row.get("scientific_validity_green")),
                execution_enabled=False,
                internal_execution_enabled=False,
                customer_execution_enabled=False,
                claim_safe=claim_state in _PRODUCT_CLAIM_SAFE_STATES,
                owner=_text(row.get("owner")) or "unassigned",
                risk=_text(row.get("risk")) or "unclassified",
                blockers=verification_blockers,
                dependencies=_ascii_sequence(row.get("dependencies")),
                definition_of_done=_ascii_sequence(row.get("definition_of_done")),
                evidence_refs=(PRODUCT_MATRIX_RELATIVE_PATH,),
            )
        )
    return descriptors


def _engine_descriptors(snapshot: dict[str, Any]) -> list[CapabilityDescriptor]:
    capabilities = snapshot.get("capabilities") if isinstance(snapshot.get("capabilities"), dict) else {}
    descriptors: list[CapabilityDescriptor] = []
    for capability_id in sorted(capabilities):
        row = capabilities.get(capability_id)
        if not isinstance(row, dict):
            continue
        claim_state = "scientific_validated" if _bool(row.get("scientifically_validated")) else "blocked"
        descriptors.append(
            CapabilityDescriptor(
                registry_key=f"engine_v2:{capability_id}",
                capability_id=str(capability_id),
                producer="engine_v2",
                domain=_text(row.get("domain")) or "engine_v2",
                status=_text(row.get("current_state")) or "unknown",
                claim_state=claim_state,
                accounting_green=_bool(row.get("reference_contract_ready")),
                scientific_validity_green=_bool(row.get("scientifically_validated")),
                execution_enabled=False,
                internal_execution_enabled=_bool(row.get("internal_reference_execution_enabled")),
                customer_execution_enabled=False,
                claim_safe=_bool(row.get("claim_safe")),
                owner=_text(row.get("owner")) or "engine_v2",
                risk=_text(row.get("risk")) or "unclassified",
                blockers=_ascii_sequence(row.get("blockers")),
                dependencies=_ascii_sequence(row.get("dependencies")),
                definition_of_done=_ascii_sequence(row.get("definition_of_done")),
                evidence_refs=("betelgeuze_engine_v2.capabilities:capability_snapshot",),
            )
        )
    return descriptors


def _load_product(root: Path) -> tuple[list[CapabilityDescriptor], dict[str, Any]]:
    matrix_path = root / PRODUCT_MATRIX_RELATIVE_PATH
    info: dict[str, Any] = {
        "loaded": False,
        "matrix_path": PRODUCT_MATRIX_RELATIVE_PATH,
        "matrix_sha256": None,
        "schema_version": None,
        "verification_status": "not_loaded",
        "verification_blockers": [],
        "capability_count": 0,
        "error": None,
    }
    try:
        matrix = yaml.safe_load(matrix_path.read_text(encoding="utf-8"))
        if not isinstance(matrix, dict):
            raise ValueError("product capability matrix must be a mapping")
        from betelgeuze_product.capability_matrix import build_product_capability_matrix_verification

        verification = build_product_capability_matrix_verification(matrix)
        summary = verification.get("summary") if isinstance(verification.get("summary"), dict) else {}
        descriptors = _product_descriptors(matrix, verification)
        info.update(
            {
                "loaded": True,
                "matrix_sha256": _file_sha256(matrix_path),
                "schema_version": matrix.get("schema_version"),
                "verification_status": _text(summary.get("status")) or "unknown",
                "verification_blockers": list(_ascii_sequence(summary.get("blocked_checks"))),
                "capability_count": len(descriptors),
            }
        )
        return descriptors, info
    except Exception as exc:  # noqa: BLE001 - the facade must report a degraded producer, not crash
        info["error"] = f"{type(exc).__name__}: {exc}"
        return [], info


def _load_engine() -> tuple[list[CapabilityDescriptor], dict[str, Any]]:
    info: dict[str, Any] = {
        "loaded": False,
        "engine_id": None,
        "implementation_stage": None,
        "schema_version": None,
        "capability_count": 0,
        "error": None,
    }
    try:
        from betelgeuze_engine_v2.capabilities import capability_snapshot

        snapshot = capability_snapshot()
        if not isinstance(snapshot, dict):
            raise ValueError("engine capability snapshot must be a mapping")
        descriptors = _engine_descriptors(snapshot)
        info.update(
            {
                "loaded": True,
                "engine_id": snapshot.get("engine_id"),
                "implementation_stage": snapshot.get("implementation_stage"),
                "schema_version": snapshot.get("schema_version"),
                "capability_count": len(descriptors),
            }
        )
        return descriptors, info
    except Exception as exc:  # noqa: BLE001 - optional engine producer must not take down the facade
        info["error"] = f"{type(exc).__name__}: {exc}"
        return [], info


def build_capability_snapshot(
    root: str | Path | None = None,
    *,
    include_engine: bool = True,
) -> dict[str, Any]:
    """Return the canonical unified snapshot without executing any capability."""

    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    product_descriptors, product_info = _load_product(base)
    if include_engine:
        engine_descriptors, engine_info = _load_engine()
    else:
        engine_descriptors = []
        engine_info = {
            "loaded": False,
            "engine_id": None,
            "implementation_stage": None,
            "schema_version": None,
            "capability_count": 0,
            "error": "engine producer excluded by request",
        }
    descriptors = sorted(
        [*product_descriptors, *engine_descriptors],
        key=lambda item: item.registry_key,
    )
    by_producer = {
        producer: sum(1 for item in descriptors if item.producer == producer)
        for producer in sorted(PRODUCERS)
    }
    summary = {
        "capability_count": len(descriptors),
        "by_producer": by_producer,
        "accounting_green_count": sum(1 for item in descriptors if item.accounting_green),
        "scientific_validity_green_count": sum(
            1 for item in descriptors if item.scientific_validity_green
        ),
        "internal_execution_enabled_count": sum(
            1 for item in descriptors if item.internal_execution_enabled
        ),
        "claim_safe_count": sum(1 for item in descriptors if item.claim_safe),
        "execution_enabled_count": sum(1 for item in descriptors if item.execution_enabled),
        "customer_execution_enabled_count": sum(
            1 for item in descriptors if item.customer_execution_enabled
        ),
        "blocker_count": sum(len(item.blockers) for item in descriptors),
    }
    snapshot: dict[str, Any] = {
        "schema_version": CAPABILITY_SNAPSHOT_SCHEMA_VERSION,
        "facade_version": FACADE_VERSION,
        "producers": {
            "product": product_info,
            "engine_v2": engine_info,
        },
        "capabilities": [item.to_dict() for item in descriptors],
        "summary": summary,
        "policy": {
            "read_only": True,
            "execution_enabled": False,
            "customer_execution_enabled": False,
            "description": (
                "Read-only descriptor snapshot by default; engine write/execution delegation "
                "requires an explicit allow_execution opt-in while public and customer "
                "execution flags remain disabled."
            ),
        },
    }
    snapshot["snapshot_sha256"] = canonical_json_sha256(snapshot)
    return snapshot
