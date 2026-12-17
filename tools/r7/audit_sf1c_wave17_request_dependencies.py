#!/usr/bin/env python3
"""Wave 17 read-only audit of SF-1C request-row dependencies.

This tool maps the 16 request-blocker rows recorded by the Agent A data-contract
audit to their software, external-authority, explicit-approval, authorized-
materialization, scientific-decision and review dependencies.

It never edits the frozen Wave 14 request package, never invokes a scorer,
worker, native engine, CASF loader or molecular calculation, and never creates a
new execution request.  Its output records why a new request cannot yet be
generated.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_REL = Path("r7-evidence/r7-sf1c-wave14-request")
WAVE14_REVALIDATION_REL = Path("r7-evidence/r7-sf1c-wave16-request-revalidation/revalidation-report.json")
WAVE16_A_REPORT_REL = Path("r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json")
WAVE17_A_REPORT_REL = Path("r7-evidence/r7-wave17-agent-a-data-contract/audit-report.json")
WAVE17_B_REPORT_REL = Path("r7-evidence/r7-wave17-agent-b-ledger-binding/verification-report.json")
BASELINE_REL = Path("r7-evidence/r7-wave17-baseline/FILE-SHA.tsv")
DEFAULT_OUT_REL = Path("r7-evidence/r7-sf1c-wave17-request-dependencies")

SCHEMA = "r7-sf1c-wave17-request-dependency-audit/1.0.0"

# The dependency table is the contract between the data-contract audit and the
# execution request.  Only row ids already present in the audit may be used.
DEPENDS_ON_ROWS: dict[str, tuple[str, ...]] = {
    "PIN-RUNTIME-IDENTITY": (),
    "PIN-SCORER-IDENTITY": (),
    "POCKET-AUTHORITY-001": (),
    "SF1C-REQUEST-001": (
        "PIN-RUNTIME-IDENTITY",
        "PIN-SCORER-IDENTITY",
        "POCKET-AUTHORITY-001",
        "RUNTIME-METADATA-REVIEW",
        "CTX-SCHEMA-001",
        "PROPOSAL-IDENTITY-001",
        "LIGAND-TOPOLOGY-001",
        "LIGAND-CHARGE-001",
        "LIGAND-REFERENCE-001",
        "CANDIDATE-POSE-001",
        "CANDIDATE-INGESTION-001",
        "SCORER-IDENTITY-001",
        "WORKER-REQUEST-001",
    ),
    "SF1C-APPROVAL-001": (
        "SF1C-REQUEST-001",
        "PIN-RUNTIME-IDENTITY",
        "PIN-SCORER-IDENTITY",
        "POCKET-AUTHORITY-001",
        "RUNTIME-METADATA-REVIEW",
    ),
    "PRODUCT-INTEGRATION-001": (
        "SF1C-REQUEST-001",
        "SF1C-APPROVAL-001",
    ),
    "RUNTIME-METADATA-REVIEW": ("PIN-RUNTIME-IDENTITY",),
    "CTX-SCHEMA-001": (
        "PIN-SCORER-IDENTITY",
        "POCKET-AUTHORITY-001",
        "LIGAND-TOPOLOGY-001",
        "LIGAND-CHARGE-001",
    ),
    "PROPOSAL-IDENTITY-001": (
        "LIGAND-TOPOLOGY-001",
        "CANDIDATE-POSE-001",
    ),
    "LIGAND-TOPOLOGY-001": (),
    "LIGAND-CHARGE-001": (),
    "LIGAND-REFERENCE-001": (),
    "CANDIDATE-POSE-001": ("LIGAND-TOPOLOGY-001",),
    "CANDIDATE-INGESTION-001": (
        "CTX-SCHEMA-001",
        "SCORER-IDENTITY-001",
        "CANDIDATE-POSE-001",
    ),
    "SCORER-IDENTITY-001": ("PIN-SCORER-IDENTITY",),
    "WORKER-REQUEST-001": (
        "CTX-SCHEMA-001",
        "CANDIDATE-INGESTION-001",
        "SCORER-IDENTITY-001",
    ),
}

EXTERNAL_ARTIFACTS: dict[str, tuple[str, ...]] = {
    "PIN-RUNTIME-IDENTITY": ("reviewed_runtime_identity_pin",),
    "PIN-SCORER-IDENTITY": ("reviewed_scorer_identity_config_backend_receipt",),
    "POCKET-AUTHORITY-001": ("caller_approved_product_pocket_definition",),
    "SF1C-REQUEST-001": ("request_generator_bound_to_live_contracts",),
    "SF1C-APPROVAL-001": ("explicit_user_sf1c_execution_approval",),
    "PRODUCT-INTEGRATION-001": ("authorized_sf1c_execution_and_stored_product_outputs",),
    "RUNTIME-METADATA-REVIEW": ("reviewed_runtime_metadata_approval",),
    "CTX-SCHEMA-001": ("caller_scorer_authority_document",),
    "PROPOSAL-IDENTITY-001": (),
    "LIGAND-TOPOLOGY-001": (),
    "LIGAND-CHARGE-001": ("scientific_acceptance_of_gasteiger_charge_model",),
    "LIGAND-REFERENCE-001": (),
    "CANDIDATE-POSE-001": (),
    "CANDIDATE-INGESTION-001": ("caller_scorer_authority_document",),
    "SCORER-IDENTITY-001": ("reviewed_scorer_identity_config_backend_receipt",),
    "WORKER-REQUEST-001": ("caller_supplied_product_worker_authority",),
}

# Boolean action classes for each row.  These are deliberately conservative:
# a software conversion/test can exist while closure still requires an
# authorized bridge run that stores the product object.
ACTION_FLAGS: dict[str, dict[str, bool]] = {
    "PIN-RUNTIME-IDENTITY": {"software": False, "external": True, "approval": True, "materialization": True, "scientific": False},
    "PIN-SCORER-IDENTITY": {"software": False, "external": True, "approval": True, "materialization": False, "scientific": False},
    "POCKET-AUTHORITY-001": {"software": False, "external": True, "approval": True, "materialization": False, "scientific": True},
    "SF1C-REQUEST-001": {"software": True, "external": True, "approval": True, "materialization": True, "scientific": False},
    "SF1C-APPROVAL-001": {"software": False, "external": False, "approval": True, "materialization": False, "scientific": False},
    "PRODUCT-INTEGRATION-001": {"software": False, "external": True, "approval": True, "materialization": True, "scientific": False},
    "RUNTIME-METADATA-REVIEW": {"software": False, "external": True, "approval": True, "materialization": False, "scientific": False},
    "CTX-SCHEMA-001": {"software": True, "external": True, "approval": True, "materialization": True, "scientific": False},
    "PROPOSAL-IDENTITY-001": {"software": True, "external": False, "approval": True, "materialization": True, "scientific": False},
    "LIGAND-TOPOLOGY-001": {"software": True, "external": False, "approval": True, "materialization": True, "scientific": False},
    "LIGAND-CHARGE-001": {"software": True, "external": True, "approval": True, "materialization": True, "scientific": True},
    "LIGAND-REFERENCE-001": {"software": True, "external": False, "approval": True, "materialization": True, "scientific": False},
    "CANDIDATE-POSE-001": {"software": True, "external": False, "approval": True, "materialization": True, "scientific": False},
    "CANDIDATE-INGESTION-001": {"software": True, "external": True, "approval": True, "materialization": True, "scientific": False},
    "SCORER-IDENTITY-001": {"software": True, "external": True, "approval": True, "materialization": True, "scientific": False},
    "WORKER-REQUEST-001": {"software": True, "external": True, "approval": True, "materialization": True, "scientific": False},
}

REQUIRED_ACTIONS: dict[str, tuple[str, ...]] = {
    "PIN-RUNTIME-IDENTITY": ("obtain reviewed real native runtime identity pin artifact", "bind it into the execution request before approval"),
    "PIN-SCORER-IDENTITY": ("obtain caller-supplied scorer identity/config/backend receipt", "verify source pins and context fingerprint against the approved scorer"),
    "POCKET-AUTHORITY-001": ("obtain caller-approved PocketDefinition geometry/policy", "verify source artifact digest and coordinate frame match SF-1A"),
    "SF1C-REQUEST-001": ("run the request generator only after prerequisites are met", "bind live contract IDs, source pins, selection, SF-1A/SF-1B pins, budget and approval digest"),
    "SF1C-APPROVAL-001": ("obtain explicit user SF-1C execution approval", "bind request-package digest, command, ledger root, production store identity and evaluator budget"),
    "PRODUCT-INTEGRATION-001": ("perform an authorized SF-1C run that stores product outputs", "keep the Wave14 request frozen and the product gap open until such a run exists"),
    "RUNTIME-METADATA-REVIEW": ("review observed runtime build metadata against the approved pin", "record approval separately from Wave4 synthetic values"),
    "CTX-SCHEMA-001": ("materialize and store product ExternalScoringContext via the authorized bridge", "verify identity fields against SF1A/SF1B provenance without treating SF1B context as product context"),
    "PROPOSAL-IDENTITY-001": ("materialize product proposals from pinned SF1A candidates in the authorized run", "show product proposal identities differ from SF1B identities"),
    "LIGAND-TOPOLOGY-001": ("materialize product ExternalLigandTopology from pinned SF1A", "verify shared topology scope and stored digest"),
    "LIGAND-CHARGE-001": ("materialize RDKit/Gasteiger charge evidence and product partial-charge digest", "obtain scientific/caller acceptance of the charge model; do not invent values"),
    "LIGAND-REFERENCE-001": ("materialize product ExternalReferenceBinding in the authorized bridge run", "bind its fingerprint into the product context"),
    "CANDIDATE-POSE-001": ("materialize product ExternalPoseInput/ExternalProposal objects for all pinned candidates", "verify stored product identities and coordinate digests"),
    "CANDIDATE-INGESTION-001": ("materialize prepared product inputs for all four candidates in the authorized run", "verify scorer binding and prepared-target identity"),
    "SCORER-IDENTITY-001": ("obtain and store real caller/scorer authority documents", "materialize scorer identity pin, native extension pin, config and backend receipt without fabrication"),
    "WORKER-REQUEST-001": ("materialize and store complete product worker request under caller authority", "do not execute a real scorer unless separately authorized"),
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _parse_manifest(path: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 2 or parts[0] in {"sha256", "digest"}:
            continue
        rows.append({"sha256": parts[0], "path": parts[1]})
    return rows


def _manifest_check(path: Path) -> dict[str, Any]:
    rows = _parse_manifest(path)
    errors: list[str] = []
    for row in rows:
        target = ROOT / row["path"]
        if not target.is_file():
            errors.append(f"missing: {row['path']}")
        elif _sha256(target) != row["sha256"]:
            errors.append(f"sha mismatch: {row['path']}")
    return {
        "path": str(path),
        "sha256": _sha256(path),
        "entries": len(rows),
        "matches": len(rows) - len(errors),
        "errors": errors,
        "ok": not errors and bool(rows),
    }


def _topological_order(edges: dict[str, tuple[str, ...]]) -> list[str]:
    state: dict[str, int] = {}
    order: list[str] = []

    def visit(node: str) -> None:
        if state.get(node) == 1:
            raise ValueError(f"dependency cycle at {node}")
        if state.get(node) == 2:
            return
        state[node] = 1
        for prerequisite in edges[node]:
            if prerequisite not in edges:
                raise ValueError(f"unknown dependency: {prerequisite} (needed by {node})")
            visit(prerequisite)
        state[node] = 2
        order.append(node)

    for node in sorted(edges):
        visit(node)
    return order


def _select_a_report(requested: Path | None) -> Path:
    if requested is not None:
        if not requested.is_file():
            raise FileNotFoundError(f"Agent A report not found: {requested}")
        return requested
    if WAVE17_A_REPORT_REL.is_file():
        return WAVE17_A_REPORT_REL
    if WAVE16_A_REPORT_REL.is_file():
        return WAVE16_A_REPORT_REL
    raise FileNotFoundError("no Agent A audit report found")


def _finding_resolved(finding: dict[str, Any]) -> bool:
    """Return whether a finding is closed in the latest audit scope."""
    status = finding.get("status")
    if not isinstance(status, str):
        status = ""
    status_text = status.upper()
    if status_text.startswith("RESOLVED") or status_text == "CLOSED":
        return True
    if finding.get("resolved_in_wave17") is True:
        return True
    return bool(finding.get("resolved", False))


def _remaining_lists(audit: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return (blockers, gaps) across the Wave15/16/17 audit schemas.

    Wave16 stored list-valued request rows and list-valued remaining ids.
    Wave17 stores concise counts in ``classification`` and per-finding status
    strings, so unresolved ids are derived from the current finding map only.
    """
    classification = audit.get("classification", {})
    findings = audit.get("findings", {})
    if (
        audit.get("schema", "").startswith("r7-wave17-")
        or "remaining_after_wave17" in audit
        or "remaining_after_wave17" in classification
    ):
        blockers: list[str] = []
        gaps: list[str] = []
        for fid, finding in findings.items():
            if _finding_resolved(finding):
                continue
            severity = str(finding.get("severity", "")).upper()
            if severity == "GAP":
                gaps.append(fid)
            elif severity == "BLOCKER":
                blockers.append(fid)
        return blockers, gaps

    remaining = classification.get("remaining_after_wave16")
    if not isinstance(remaining, dict):
        remaining = classification.get("remaining")
    if not isinstance(remaining, dict):
        remaining = {}
    raw_blockers = remaining.get("blockers")
    if not isinstance(raw_blockers, list):
        raw_blockers = classification.get("remaining_blockers", [])
    raw_gaps = remaining.get("gaps")
    if not isinstance(raw_gaps, list):
        raw_gaps = classification.get("remaining_gaps", [])
    return list(raw_blockers), list(raw_gaps)


def _software_unresolved(audit: dict[str, Any]) -> list[str]:
    findings = audit.get("findings", {})
    blockers, gaps = _remaining_lists(audit)
    remaining = set(blockers) | set(gaps)
    out: list[str] = []
    for fid in sorted(remaining):
        if not ACTION_FLAGS.get(fid, {}).get("software", False):
            continue
        finding = findings.get(fid, {})
        if not _finding_resolved(finding):
            out.append(fid)
    return out


def _request_blocker_rows(audit: dict[str, Any], a_path: Path) -> tuple[list[dict[str, Any]], str]:
    """Return the 16 request-level rows and their source report.

    Wave16 stored these rows directly.  Wave17 audit reports keep findings and
    matrix rows but omit the redundant request-level table; in that case use
    the Wave16 table and overlay Wave17 finding resolution, recording the
    original report path so the bridge remains auditable.
    """
    rows = audit.get("request_blockers", [])
    if isinstance(rows, list) and rows:
        return rows, str(a_path)
    wave16 = ROOT / WAVE16_A_REPORT_REL
    if not wave16.is_file():
        raise FileNotFoundError(
            "Agent A report has no request_blockers and Wave16 reference is missing"
        )
    previous = _read_json(wave16)
    rows = previous.get("request_blockers", [])
    if not isinstance(rows, list) or not rows:
        raise ValueError("Agent A report has no request_blockers")
    classification = audit.get("classification", {})
    status_by_finding = classification.get("finding_status", {})
    return rows, f"{wave16} (request rows) + {a_path} (Wave17 finding statuses: {len(status_by_finding)})"


def build_dependency_report(a_report_path: Path | None = None) -> dict[str, Any]:
    package_dir = ROOT / PACKAGE_REL
    request = _read_json(package_dir / "request-draft.json")
    package_manifest = _manifest_check(package_dir / "FILE-SHA.tsv")
    reval_path = ROOT / WAVE14_REVALIDATION_REL
    reval = _read_json(reval_path)
    a_path = _select_a_report(a_report_path)
    audit = _read_json(a_path)
    blockers, request_rows_source = _request_blocker_rows(audit, a_path)
    if not isinstance(blockers, list) or not blockers:
        raise ValueError("Agent A report has no request_blockers")

    rows_by_id = {row["blocker_id"]: row for row in blockers if "blocker_id" in row}
    # Overlay Wave17 finding closure onto the request rows.  Request-level
    # rows without a finding keep their prior status and stay unresolved.
    finding_status = audit.get("classification", {}).get("finding_status", {})
    for blocker_id, row in rows_by_id.items():
        if blocker_id in finding_status:
            row = dict(row)
            status = str(finding_status[blocker_id]).upper()
            row["resolved"] = status.startswith("RESOLVED") or status == "CLOSED"
            row["status"] = status
            rows_by_id[blocker_id] = row
    expected = set(DEPENDS_ON_ROWS)
    if set(rows_by_id) != expected:
        raise ValueError(
            "request-blocker ids do not match the dependency contract: "
            f"missing={sorted(expected - set(rows_by_id))} extra={sorted(set(rows_by_id) - expected)}"
        )

    order = _topological_order(DEPENDS_ON_ROWS)
    for fid in ACTION_FLAGS:
        for flag in ("software", "external", "approval", "materialization", "scientific"):
            if flag not in ACTION_FLAGS[fid]:
                raise ValueError(f"missing action flag {flag} for {fid}")

    rows: list[dict[str, Any]] = []
    edges: list[dict[str, str]] = []
    for blocker_id in sorted(rows_by_id, key=lambda key: (rows_by_id[key].get("row_id", 0), key)):
        source = rows_by_id[blocker_id]
        flags = ACTION_FLAGS[blocker_id]
        depends = list(DEPENDS_ON_ROWS[blocker_id])
        for prerequisite in depends:
            edges.append({"prerequisite": prerequisite, "dependent": blocker_id})
        rows.append(
            {
                "row_id": source.get("row_id"),
                "blocker_id": blocker_id,
                "scope": source.get("scope"),
                "current_status": source.get("status"),
                "resolved": bool(source.get("resolved", False)),
                "authority_required_by_audit": bool(source.get("authority_required", False)),
                "software_implementation_required": flags["software"],
                "external_authority_required": flags["external"],
                "explicit_approval_required": flags["approval"],
                "authorized_materialization_required": flags["materialization"],
                "scientific_decision_required": flags["scientific"],
                "depends_on_request_rows": depends,
                "external_artifacts": list(EXTERNAL_ARTIFACTS[blocker_id]),
                "required_actions": list(REQUIRED_ACTIONS[blocker_id]),
                "closure_gate": source.get("closure_gate"),
                "source_evidence": source.get("evidence"),
            }
        )

    # Cross-check the execution contract's required bindings against the
    # frozen request/revalidation record without loading any scorer code.
    wave14_request = request.get("request", {}) if isinstance(request.get("request"), dict) else {}
    execution_contract_checks = {
        "wave14_status": request.get("status"),
        "wave14_executable": request.get("executable"),
        "wave14_ready_for_approval": request.get("ready_for_approval"),
        "wave14_frozen_manifest_ok": package_manifest["ok"],
        "wave14_frozen_manifest_entries": package_manifest["entries"],
        "wave14_revalidation_status": reval.get("status"),
        "wave14_revalidation_executable": reval.get("executable"),
        "wave14_revalidation_ready_for_approval": reval.get("ready_for_approval"),
        "revalidation_authorization_granted": bool(reval.get("authorization", {}).get("granted", False)),
        "request_package_sha256_binding_required": True,
        "command_sha256_binding_required": True,
        "ledger_root_sha256_binding_required": True,
        "approval_binding_store_sha256_required": True,
        "production_store_kind_required": True,
        "evaluator_budget_binding_required": True,
        "cross_check_result": "BLOCKED_FROZEN_WAVE14_REQUEST_IS_STALE",
        "note": (
            "Wave14 request predates Wave16/17 execution-control and source changes; "
            "it must remain untouched and cannot be rebound by editing its files."
        ),
    }

    software_unresolved = _software_unresolved(audit)
    authority_scan = audit.get("authority_scan", {})
    no_product_objects = bool(authority_scan.get("no_product_objects_stored", True))
    no_authority_objects = bool(authority_scan.get("no_authority_objects_stored", True))
    b_report_exists = (ROOT / WAVE17_B_REPORT_REL).is_file()
    classification = audit.get("classification", {})
    remaining_blockers, remaining_gaps = _remaining_lists(audit)
    matrix = audit.get("provenance_matrix", [])
    total_findings = classification.get("total_findings")
    if not isinstance(total_findings, int):
        total_findings = len(audit.get("findings", {}))
    matrix_row_count = classification.get("matrix_row_count")
    if not isinstance(matrix_row_count, int):
        matrix_row_count = len(matrix)
    data_complete = bool(
        total_findings == 15
        and matrix_row_count == 116
        and len(blockers) == 16
        and len(matrix) == 116
    )
    revalidation_stale = (
        reval.get("status") == "WAVE14_REQUEST_STALE_REVALIDATED"
        and reval.get("executable") is False
        and not bool(reval.get("authorization", {}).get("granted", False))
    )
    conditions = [
        {
            "id": "C1_FROZEN_WAVE14_REQUEST_PRESERVED",
            "met": package_manifest["ok"] and package_manifest["entries"] == 6,
            "status": "PASS" if package_manifest["ok"] and package_manifest["entries"] == 6 else "FAIL",
            "description": "Wave14 request package must remain byte-for-byte frozen and manifest-intact.",
            "evidence": f"{PACKAGE_REL}/FILE-SHA.tsv; {package_manifest['matches']}/{package_manifest['entries']} entries verified",
        },
        {
            "id": "C2_FROZEN_WAVE14_REQUEST_MARKED_STALE_NOT_EXECUTABLE",
            "met": revalidation_stale,
            "status": "PASS" if revalidation_stale else "FAIL",
            "description": "Frozen Wave14 request must remain marked stale, non-executable and unauthorized.",
            "evidence": str(WAVE14_REVALIDATION_REL),
        },
        {
            "id": "C3_WAVE17_PRODUCTION_STORE_KIND_CORRECTION_FINALIZED",
            "met": False,
            "status": "EVIDENCE_PRESENT_FINAL_REVIEW_PENDING" if b_report_exists else "UNMET",
            "description": "Wave17 P0 must enforce production store kind for real execution and pass independent final review.",
            "evidence": str(WAVE17_B_REPORT_REL),
        },
        {
            "id": "C4_DATA_CONTRACT_CLASSIFICATION_COMPLETE",
            "met": data_complete,
            "status": "PASS" if data_complete else "FAIL",
            "description": "All 15 findings, 116 matrix rows and 16 request rows must be classified with remaining blockers named.",
            "evidence": str(a_path),
        },
        {
            "id": "C5_ALL_SOFTWARE_IMPLEMENTABLE_BLOCKERS_CLOSED",
            "met": not software_unresolved,
            "status": "PASS" if not software_unresolved else "UNMET",
            "description": "Every row requiring software conversion/materialization support must have closure evidence, not just a synthetic test.",
            "evidence": ",".join(software_unresolved) if software_unresolved else "none unresolved",
        },
        {
            "id": "C6_EXTERNAL_AUTHORITY_ARTIFACTS_PRESENT",
            "met": not (no_product_objects or no_authority_objects),
            "status": "PASS" if not (no_product_objects or no_authority_objects) else "UNMET",
            "description": "Approved runtime/scorer/pocket/authority artifacts must exist; fabricated or synthetic authority is not acceptable.",
            "evidence": f"authority_scan.no_product_objects_stored={no_product_objects}; no_authority_objects_stored={no_authority_objects}",
        },
        {
            "id": "C7_EXPLICIT_SF1C_EXECUTION_APPROVAL_PRESENT",
            "met": bool(reval.get("authorization", {}).get("granted", False)),
            "status": "PASS" if bool(reval.get("authorization", {}).get("granted", False)) else "UNMET",
            "description": "A new SF-1C execution scope needs explicit user approval; Wave14 approval is absent and SF-1C remains NOT_AUTHORIZED.",
            "evidence": str(reval_path),
        },
        {
            "id": "C8_NEW_REQUEST_GENERATOR_BINDS_LIVE_CONTRACTS_AND_PINS",
            "met": False,
            "status": "UNMET_NOT_GENERATED",
            "description": "A new versioned request package may be generated only after C1-C7 pass; it must import live contract IDs and source/artifact/runtime/store pins. Wave14 is never overwritten.",
            "evidence": "no Wave17 request package is created by this audit; Wave14 remains frozen",
        },
    ]

    all_conditions_met = all(bool(item["met"]) for item in conditions)
    dependency_summary = {
        "request_rows": len(rows),
        "depends_on_edges": len(edges),
        "software_implementation_rows": [row["blocker_id"] for row in rows if row["software_implementation_required"]],
        "external_authority_rows": [row["blocker_id"] for row in rows if row["external_authority_required"]],
        "explicit_approval_rows": [row["blocker_id"] for row in rows if row["explicit_approval_required"]],
        "authorized_materialization_rows": [row["blocker_id"] for row in rows if row["authorized_materialization_required"]],
        "scientific_decision_rows": [row["blocker_id"] for row in rows if row["scientific_decision_required"]],
        "software_rows_unresolved": software_unresolved,
        "topological_order": order,
        "has_cycle": False,
    }
    return {
        "schema": SCHEMA,
        "schema_version": 1,
        "generated_by": "tools/r7/audit_sf1c_wave17_request_dependencies.py",
        "mode": "read-only static dependency audit; no molecular execution",
        "no_execution_statement": (
            "No scorer, worker, native engine, CASF evaluation, docking or molecular "
            "computation was invoked. No Wave14/15/16 evidence was modified and no "
            "Wave17 execution request was generated."
        ),
        "inputs": {
            "wave14_request_package": str(PACKAGE_REL),
            "wave14_request_draft_sha256": _sha256(package_dir / "request-draft.json"),
            "wave14_package_manifest": package_manifest,
            "wave14_revalidation_report": {
                "path": str(WAVE14_REVALIDATION_REL),
                "sha256": _sha256(reval_path),
                "status": reval.get("status"),
            },
            "wave16_request_revalidation_status": reval.get("status"),
            "agent_a_report": {
                "path": str(a_path),
                "sha256": _sha256(a_path),
                "is_wave17_report": a_path == WAVE17_A_REPORT_REL,
                "classification_total_findings": classification.get("total_findings"),
                "classification_remaining_blockers": remaining_blockers,
                "classification_remaining_gaps": remaining_gaps,
                "matrix_rows": matrix_row_count,
                "request_rows_source": request_rows_source,
            },
            "wave17_b_binding_report_present": b_report_exists,
            "wave17_baseline": _manifest_check(ROOT / BASELINE_REL),
        },
        "data_contract_bridge": {
            "total_findings": total_findings,
            "preserved_resolved_count": classification.get(
                "resolved_preserved_count"
            ),
            "remaining_blocker_count": len(remaining_blockers),
            "remaining_gap_count": len(remaining_gaps),
            "remaining_ids": remaining_blockers + remaining_gaps,
            "matrix_row_count": matrix_row_count,
            "request_blocker_row_count": len(blockers),
            "request_ids_match": set(rows_by_id) == expected,
            "classification_complete": data_complete,
            "source_evidence": str(a_path),
        },
        "dependency_graph": {
            "rows": rows,
            "edges": edges,
            "topological_order": order,
            "has_cycle": False,
            "summary": dependency_summary,
        },
        "execution_contract_cross_check": execution_contract_checks,
        "new_request_generation": {
            "ready": all_conditions_met,
            "new_request_package_created": False,
            "wave14_request_preserved": package_manifest["ok"],
            "conditions": conditions,
            "unmet_condition_ids": [item["id"] for item in conditions if not item["met"]],
            "next_action": (
                "Do not generate or execute a new SF-1C request now. Close Wave17 P0 and "
                "the data-contract blockers, obtain real external authority artifacts and "
                "explicit user approval, then generate a new versioned package while "
                "leaving the frozen Wave14 package untouched."
            ),
        },
        "gates": {
            "wave17_source_synthetic_development": "IN_PROGRESS",
            "sf1c_real_scoring": "NOT_AUTHORIZED",
            "sf1b_additional_reentry": "PROHIBITED",
            "r7_1c_docking": "HOLD",
            "r8_scoring": "HOLD",
            "production": "HOLD",
            "cumulative_evaluator_calls": 104,
        },
    }


def _write_tsv(path: Path, columns: list[str], rows: list[list[str]]) -> None:
    lines = ["\t".join(columns)]
    lines.extend("\t".join("" if cell is None else str(cell) for cell in row) for row in rows)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_evidence(report: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "dependency-report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    rows = report["dependency_graph"]["rows"]
    _write_tsv(
        out_dir / "request-dependencies.tsv",
        [
            "row_id",
            "blocker_id",
            "scope",
            "current_status",
            "resolved",
            "software_required",
            "external_authority_required",
            "explicit_approval_required",
            "authorized_materialization_required",
            "scientific_decision_required",
            "depends_on",
            "required_actions",
        ],
        [
            [
                row["row_id"],
                row["blocker_id"],
                row["scope"],
                row["current_status"],
                row["resolved"],
                row["software_implementation_required"],
                row["external_authority_required"],
                row["explicit_approval_required"],
                row["authorized_materialization_required"],
                row["scientific_decision_required"],
                ",".join(row["depends_on_request_rows"]),
                " | ".join(row["required_actions"]),
            ]
            for row in rows
        ],
    )
    _write_tsv(
        out_dir / "generation-conditions.tsv",
        ["id", "met", "status", "description", "evidence"],
        [
            [
                item["id"],
                item["met"],
                item["status"],
                item["description"],
                item["evidence"],
            ]
            for item in report["new_request_generation"]["conditions"]
        ],
    )
    (out_dir / "no-execution-statement.md").write_text(
        "# Wave 17 request dependency audit — no-execution statement\n\n"
        "No scorer, worker, native engine, CASF evaluation, docking or molecular computation was invoked.\n\n"
        "This audit read stored JSON/TSV evidence and source metadata only. It did not modify the frozen\n"
        "Wave 14 request package, did not create a new execution request, and did not call an evaluator.\n"
        "Cumulative evaluator calls remain 104. SF-1C real scoring remains NOT_AUTHORIZED.\n",
        encoding="utf-8",
    )
    # FILE-SHA covers all evidence files except itself. If README exists, it is
    # included so later hand-written summaries remain hash-pinned.
    files = sorted(
        path
        for path in out_dir.iterdir()
        if path.is_file() and path.name != "FILE-SHA.tsv"
    )
    lines = ["sha256\tbytes\tpath"]
    for path in files:
        lines.append(f"{_sha256(path)}\t{path.stat().st_size}\t{path.relative_to(ROOT)}")
    manifest_path = out_dir / "FILE-SHA.tsv"
    manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"out_dir": str(out_dir), "file_manifest_sha256": _sha256(manifest_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--a-report", type=Path, default=None)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--write-evidence", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_REL)
    args = parser.parse_args(argv)

    report = build_dependency_report(args.a_report)
    if args.summary:
        summary = {
            "schema": report["schema"],
            "rows": report["dependency_graph"]["summary"]["request_rows"],
            "edges": report["dependency_graph"]["summary"]["depends_on_edges"],
            "software_rows": len(report["dependency_graph"]["summary"]["software_implementation_rows"]),
            "external_authority_rows": len(report["dependency_graph"]["summary"]["external_authority_rows"]),
            "explicit_approval_rows": len(report["dependency_graph"]["summary"]["explicit_approval_rows"]),
            "materialization_rows": len(report["dependency_graph"]["summary"]["authorized_materialization_rows"]),
            "scientific_rows": len(report["dependency_graph"]["summary"]["scientific_decision_rows"]),
            "remaining_blockers": report["data_contract_bridge"]["remaining_blocker_count"],
            "remaining_gaps": report["data_contract_bridge"]["remaining_gap_count"],
            "new_request_generation_ready": report["new_request_generation"]["ready"],
            "unmet_conditions": report["new_request_generation"]["unmet_condition_ids"],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.write_evidence:
        out = write_evidence(report, args.out_dir)
        if not args.summary:
            print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
