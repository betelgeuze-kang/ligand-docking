#!/usr/bin/env python3
"""Verify SF-1B approval contracts before any execution can be requested.

This module is intentionally static and read only. It compares three sources:
the approval request, the readiness report, and the actual implementation
constants imported from the execution modules. It never loads molecular
payloads, constructs a scorer, or invokes a worker.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

CONTRACT_SOURCES: dict[str, tuple[str, str]] = {
    "sf1b_context": (
        "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context",
        "CONTEXT_CONTRACT",
    ),
    "context_conversion": (
        "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context",
        "CONVERSION_CONTRACT",
    ),
    "proposal_binding": (
        "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context",
        "PROPOSAL_BINDING_CONTRACT",
    ),
    "worker_serialization_dry_run": (
        "betelgeuze_engine_v2.docking.r7_sf1b_prepared_context",
        "DRY_RUN_CONTRACT",
    ),
    "prepared_run_context": (
        "betelgeuze_engine_v2.docking.r7_sf1b_prepared_run",
        "PREPARED_RUN_CONTEXT_CONTRACT",
    ),
    "reentry_cli": (
        "betelgeuze_engine_v2.docking.r7_sf1b_contract_registry",
        "REENTRY_CLI_CONTRACT",
    ),
}

READINESS_SOURCE_KEYS: dict[str, str] = {
    "sf1b_context": "sf1b_prepared_context_contract",
    "context_conversion": "sf1b_prepared_all_atom_conversion_contract",
    "proposal_binding": "sf1b_candidate_proposal_binding_contract",
    "worker_serialization_dry_run": "sf1b_worker_serialization_dry_run_contract",
    "prepared_run_context": "sf1b_prepared_run_context_contract",
    "reentry_cli": "sf1b_reentry_cli_contract",
}


class ApprovalContractError(ValueError):
    """The approval package disagrees with readiness or implementation."""


def observed_source_contracts() -> dict[str, str]:
    observed: dict[str, str] = {}
    for label, (module_name, attr) in CONTRACT_SOURCES.items():
        module = importlib.import_module(module_name)
        value = getattr(module, attr, None)
        if not isinstance(value, str) or not value:
            raise ApprovalContractError(
                f"source contract missing: {module_name}.{attr}"
            )
        observed[label] = value
    return observed


def readiness_contracts(report: Mapping[str, Any]) -> dict[str, str]:
    source = report.get("source")
    if not isinstance(source, Mapping):
        raise ApprovalContractError("readiness report has no source block")
    raw = source.get("contracts")
    if not isinstance(raw, Mapping):
        raise ApprovalContractError("readiness report has no source.contracts")
    observed: dict[str, str] = {}
    for label, source_key in READINESS_SOURCE_KEYS.items():
        value = raw.get(source_key)
        if not isinstance(value, str) or not value:
            raise ApprovalContractError(
                f"readiness contract missing: source.contracts.{source_key}"
            )
        observed[label] = value
    reentry = source.get("reentry_cli_contract")
    if not isinstance(reentry, str) or not reentry:
        raise ApprovalContractError("readiness reentry_cli_contract missing")
    observed["reentry_cli"] = reentry
    return observed


def verify_approval_contracts(
    approval_request: Mapping[str, Any],
    readiness_report: Mapping[str, Any],
    *,
    source_contracts: Mapping[str, str] | None = None,
) -> list[str]:
    """Return every contract mismatch; an empty list is the only pass."""

    errors: list[str] = []
    approval = approval_request.get("contracts")
    if not isinstance(approval, Mapping):
        return ["approval request has no contracts object"]

    try:
        ready = readiness_contracts(readiness_report)
    except ApprovalContractError as exc:
        ready = {}
        errors.append(str(exc))

    actual = dict(source_contracts) if source_contracts is not None else None
    if actual is None:
        try:
            actual = observed_source_contracts()
        except ApprovalContractError as exc:
            actual = {}
            errors.append(str(exc))

    readiness_mapping = readiness_report.get("source", {}).get(
        "contracts", {}
    ).get("sf1b_approval_contracts")
    for label in CONTRACT_SOURCES:
        requested = approval.get(label)
        if not isinstance(requested, str) or not requested:
            errors.append(f"approval contract missing or invalid: {label}")
            continue
        if actual is not None and requested != actual.get(label):
            errors.append(
                f"approval != source for {label}: "
                f"approval={requested!r}, source={actual.get(label)!r}"
            )
        if ready and requested != ready.get(label):
            errors.append(
                f"approval != readiness for {label}: "
                f"approval={requested!r}, readiness={ready.get(label)!r}"
            )
        if isinstance(readiness_mapping, Mapping):
            mapped = readiness_mapping.get(label)
            if mapped is not None and requested != mapped:
                errors.append(
                    f"approval != readiness.contracts mapping for {label}: "
                    f"approval={requested!r}, readiness={mapped!r}"
                )
    return errors


def require_approval_contracts(
    approval_path: Path,
    readiness_path: Path,
) -> dict[str, str]:
    """Raise before execution if any contract source disagrees."""

    approval = json.loads(approval_path.read_text(encoding="utf-8"))
    readiness = json.loads(readiness_path.read_text(encoding="utf-8"))
    errors = verify_approval_contracts(approval, readiness)
    if errors:
        raise ApprovalContractError("; ".join(errors))
    return observed_source_contracts()


def verify_baseline_pins(
    approval_request: Mapping[str, Any],
    baseline_dir: Path,
) -> list[str]:
    """Verify the split baseline hashes and reject the old ambiguous key."""

    errors: list[str] = []
    if "baseline_manifest_sha256" in approval_request:
        errors.append(
            "ambiguous old key baseline_manifest_sha256 is still present"
        )
    baseline_json = baseline_dir / "baseline.json"
    baseline_manifest = baseline_dir / "FILE-SHA.tsv"
    expected = {
        "baseline_json_sha256": baseline_json,
        "baseline_file_manifest_sha256": baseline_manifest,
    }
    for field, path in expected.items():
        value = approval_request.get(field)
        if not isinstance(value, str) or SHA256_RE.fullmatch(value) is None:
            errors.append(f"{field} must be a full lowercase 64-hex SHA-256")
            continue
        if not path.is_file():
            errors.append(f"missing baseline file for {field}: {path}")
            continue
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if value != actual:
            errors.append(
                f"{field} mismatch: approval={value}, actual={actual}"
            )
    return errors


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("approval_request", type=Path)
    parser.add_argument("readiness", type=Path)
    parser.add_argument(
        "--baseline-dir",
        type=Path,
        default=None,
    )
    args = parser.parse_args(argv)
    approval = json.loads(args.approval_request.read_text(encoding="utf-8"))
    readiness = json.loads(args.readiness.read_text(encoding="utf-8"))
    errors = verify_approval_contracts(approval, readiness)
    if args.baseline_dir is not None:
        errors.extend(verify_baseline_pins(approval, args.baseline_dir))
    if errors:
        for error in errors:
            print(f"REJECT: {error}")
        return 1
    print("PASS: approval, readiness, source contracts and baseline pins agree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
