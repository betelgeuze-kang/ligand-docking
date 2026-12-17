#!/usr/bin/env python3
"""Wave 22 evidence-to-runtime stage mapping check.

Read-only crosswalk between the frozen Wave 21 Agent A evidence-requirement
stages (nine findings / sixteen evidence requirements) and the Wave 22
Agent B runtime component contract (nine historical items / twenty-two
components).  The tool never creates approvals, evidence, runtime values, or
scientific decisions and never executes any product, scoring, or evaluation
path.  It only compares source-visible static stage metadata and records
direct matches, non-direct related observations, and explicit no-match rows.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MAPPING_SCHEMA = "r7-sf1c-wave22-evidence-runtime-mapping/1.0.0"
VALIDATION_SCHEMA = "r7-sf1c-wave22-evidence-runtime-mapping-validation/1.0.0"
CONTRACT_VERSION = "1.0.0"

A_TOOL_REL = "tools/r7/sf1c_wave21_evidence_stage_contract.py"
B_TOOL_REL = "tools/r7/sf1c_wave22_runtime_stage_contract.py"
A_REPORT_REL = "r7-evidence/r7-wave21-agent-a-evidence-stages/evidence-stage-report.json"
CLOSURE_REL = "r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json"
BASELINE_REL = "r7-evidence/r7-wave22-baseline/FILE-SHA.tsv"
DEFAULT_EVIDENCE_DIR_REL = "r7-evidence/r7-wave22-agent-a-stage-mapping"
DEFAULT_A_EVIDENCE_DIR_REL = "r7-evidence/r7-sf1c-wave21-external-evidence"
DEFAULT_B_EVIDENCE_DIR_REL = "r7-evidence/r7-sf1c-wave22-runtime-stages"

PINNED_SOURCE_SHAS = {
    A_TOOL_REL: "92706653c263de7d0a49d2e63e832b2eb54f95298fc39b29855d886f8ff8a499",
    B_TOOL_REL: "032935d2c21e2c090ecd084f57243edc399d9f37c0b831a45ca474b7b4484f8f",
    A_REPORT_REL: "67a16ae5f59809c37de0850ed507e3fb11ccad7bd9ddc802f08f2e23c793c397",
    CLOSURE_REL: "ee7868e25408c5bf39eb3288dac8ff58b3cc27930910b290b4591a989a5793db",
    BASELINE_REL: "14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd",
}

A_STAGE_COUNTS = {
    "PRE_APPROVAL": 12,
    "REQUEST_GENERATION": 1,
    "POST_REQUEST_APPROVAL": 2,
    "POST_EXECUTION": 1,
}
B_STAGE_COUNTS = {
    "PRE_APPROVAL": 12,
    "REQUEST_GENERATION": 2,
    "POST_REQUEST_APPROVAL": 2,
    "POST_EXECUTION": 6,
}
EXPECTED_MAPPING_COUNTS = {
    "evidence_total": 16,
    "component_total": 22,
    "direct_mapping_pair_count": 6,
    "direct_mapped_evidence_count": 3,
    "direct_mapped_component_count": 6,
    "unmatched_evidence_count": 13,
    "unmatched_component_count": 16,
    "related_mapping_pair_count": 30,
    "related_stage_difference_count": 10,
    "direct_stage_conflict_count": 0,
    "mapping_conflict_count": 0,
    "direct_pre_approval_claim_count": 0,
    "pre_approval_evidence_count": 12,
    "pre_approval_component_count": 12,
}
EXPECTED_HISTORICAL_FINDING_IDS = 9
EXPECTED_HISTORICAL_BASELINE_ENTRIES = 511
EXPECTED_EVALUATOR_CUMULATIVE_CALLS = 104
EXPECTED_B_HISTORICAL_ITEM_COUNT = 9
EXPECTED_B_COMPONENT_COUNT = 22
EXPECTED_B_REQUIRED_PRE_APPROVAL_COUNT = 12
EXPECTED_B_DEFERRED_COUNT = 10

# A direct match requires the same evidence object/role (or an explicitly
# required child/conditional child) AND equal lifecycle stage.  B review/scope
# components are deliberately NOT direct matches for A's authority or runtime
# evidence objects even where the subject matter overlaps.
DIRECT_MAPPING_SPECS = (
    {
        "evidence_id": "WORKER-REQUEST-001::RUNTIME_REQUIRED",
        "component_id": "WORKER_REQUEST_MATERIALIZATION",
        "relation_type": "same_worker_request_body_materialization",
        "rationale": (
            "Same product worker-request body materialization. B generates the "
            "worker request at REQUEST_GENERATION with "
            "required_for_pre_approval=false, matching A's stage. It is not "
            "pre-approval evidence and does not authorize execution."
        ),
    },
    {
        "evidence_id": "PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED",
        "component_id": "PRODUCT_CONTEXT_OUTPUTS",
        "relation_type": "post_execution_child_artifact",
        "rationale": (
            "B stores SF-1C product context outputs after authorized execution; "
            "A's Product integration evidence explicitly requires the "
            "authorized ProductBridgeResult and its required child on-product "
            "artifacts, including context. This is a post-execution child, not "
            "an upstream pre-request context input."
        ),
    },
    {
        "evidence_id": "PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED",
        "component_id": "PRODUCT_CONTEXT_MATERIALIZATION_RESULT",
        "relation_type": "post_execution_child_artifact",
        "rationale": (
            "B's materialization result is a post-execution child of the stored "
            "product context output required by A's Product integration runtime "
            "evidence after authorized execution."
        ),
    },
    {
        "evidence_id": "PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED",
        "component_id": "SCORER_EXECUTION_RECEIPT",
        "relation_type": "conditional_post_execution_child_artifact",
        "rationale": (
            "A requires authentic execution results and per-call receipts only "
            "if the approved integration scope permits scorer execution. B's "
            "scorer execution receipt is that post-execution artifact. No "
            "execution or receipt is claimed in Wave 22."
        ),
    },
    {
        "evidence_id": "PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED",
        "component_id": "WORKER_EXECUTION_RECEIPT",
        "relation_type": "conditional_post_execution_child_artifact",
        "rationale": (
            "A requires worker execution results/receipts only if the approved "
            "scope permits worker execution. B's worker execution receipt is "
            "that post-execution artifact. No worker execution is claimed."
        ),
    },
    {
        "evidence_id": "PRODUCT-INTEGRATION-001::AUTHORITY_REQUIRED",
        "component_id": "POST_REQUEST_APPROVAL",
        "relation_type": "same_execution_approval_role",
        "rationale": (
            "A's explicit SF1C product-integration/execution authorization is "
            "the approval role represented by B's POST_REQUEST_APPROVAL "
            "component. B covers the SF1C execution-approval portion only; "
            "integration-specific scope and inputs remain A-only. This "
            "component is deferred (not required for pre-approval G6) and is "
            "never a pre-approval PASS."
        ),
    },
)

# Related observations are intentionally NOT counted as direct mappings and
# NOT counted as mapping conflicts.  They disclose same-subject overlaps where
# the artifact role or lifecycle stage differs.
RELATED_MAPPING_SPECS = (
    # CTX runtime vs identity reviews and post-execution outputs/receipts.
    ("CTX-SCHEMA-001::RUNTIME_REQUIRED", "RUNTIME_IDENTITY_PIN_REVIEW", "Same runtime-identity subject; B is a pre-approval review, not the persisted upstream product context artifact."),
    ("CTX-SCHEMA-001::RUNTIME_REQUIRED", "RUNTIME_IDENTITY_PRE_APPROVAL", "Same runtime-identity subject; B is a pre-approval identity review, not the persisted upstream product context artifact."),
    ("CTX-SCHEMA-001::RUNTIME_REQUIRED", "PRODUCT_CONTEXT_INPUTS_REVIEW", "Same context-input subject; B is an authority review/scope, not the runtime-persisted upstream context."),
    ("CTX-SCHEMA-001::RUNTIME_REQUIRED", "PRODUCT_CONTEXT_OUTPUTS", "Different pipeline role: B is a post-execution product context output; A requires the pre-request upstream context input."),
    ("CTX-SCHEMA-001::RUNTIME_REQUIRED", "PRODUCT_CONTEXT_MATERIALIZATION_RESULT", "Different pipeline role: B is a post-execution materialization result; A requires the pre-request upstream context input."),
    ("CTX-SCHEMA-001::RUNTIME_REQUIRED", "RUNTIME_SESSION_RECEIPT", "Receipt subject overlap only: B is a post-execution session receipt; A requires pre-request persisted context and associated product receipts."),
    # CTX authority and scientific decision vs pre-approval reviews.
    ("CTX-SCHEMA-001::AUTHORITY_REQUIRED", "PRODUCT_BRIDGE_AUTHORITY_REVIEW", "Same authority subject; B is a review artifact, not the explicit product-context authority record and acceptance evidence."),
    ("CTX-SCHEMA-001::AUTHORITY_REQUIRED", "PRODUCT_CONTEXT_INPUTS_REVIEW", "Same context-input scope subject; B is a review, not the explicit authority record."),
    ("CTX-SCHEMA-001::AUTHORITY_REQUIRED", "PRODUCT_BRIDGE_AUTHORITY_PRE_APPROVAL", "Same authority subject; B is a pre-approval review/scope, not the explicit authority record."),
    ("CTX-SCHEMA-001::AUTHORITY_REQUIRED", "POCKET_AUTHORITY_REVIEW", "Same authority-review area; B reviews pocket authority, not the full product-context authority record."),
    ("CTX-SCHEMA-001::SCIENTIFIC_REQUIRED", "POCKET_AUTHORITY_REVIEW", "Pocket authority is within the scientific decision area, but B is a pre-approval review, not a documented charge-model/pocket-suitability scientific decision."),
    # Scorer identity/authority vs pre-approval reviews and execution receipt.
    ("SCORER-IDENTITY-001::RUNTIME_REQUIRED", "SCORER_IDENTITY_CONFIG_CONTEXT_REVIEW", "Same scorer identity/config/context subject; B is a pre-approval review of caller-supplied data, not authentic issuer/backend/native evidence."),
    ("SCORER-IDENTITY-001::RUNTIME_REQUIRED", "SCORER_BACKEND_RECEIPT_REVIEW", "Same scorer backend-receipt subject; B reviews an input, not the authentic issuer-issued evidence."),
    ("SCORER-IDENTITY-001::RUNTIME_REQUIRED", "SCORER_CONFIG_BACKEND_PRE_APPROVAL", "Same scorer config/backend subject; B is a pre-approval risk review, not authentic evidence."),
    ("SCORER-IDENTITY-001::RUNTIME_REQUIRED", "SCORER_EXECUTION_RECEIPT", "Execution-receipt overlap only; B is a post-execution receipt, not the pre-request authentic scorer identity/backend evidence."),
    ("SCORER-IDENTITY-001::AUTHORITY_REQUIRED", "SCORER_IDENTITY_CONFIG_CONTEXT_REVIEW", "Same scorer identity/authority subject; B is a pre-approval review, not ProductBridgeAuthority/caller acceptance of the exact scorer identity."),
    ("SCORER-IDENTITY-001::AUTHORITY_REQUIRED", "SCORER_BACKEND_RECEIPT_REVIEW", "Same scorer backend subject; B is a review, not the authority acceptance record."),
    ("SCORER-IDENTITY-001::AUTHORITY_REQUIRED", "SCORER_CONFIG_BACKEND_PRE_APPROVAL", "Same scorer config/backend subject; B is a pre-approval review, not the authority acceptance record."),
    # Worker request generation/approval vs scope/identity reviews and receipts.
    ("WORKER-REQUEST-001::RUNTIME_REQUIRED", "WORKER_RUNTIME_IDENTITY_REVIEW", "Same worker runtime subject; B reviews identity/scope pre-approval, not the worker-request body materialized at request generation."),
    ("WORKER-REQUEST-001::RUNTIME_REQUIRED", "WORKER_REQUEST_SCOPE_PRE_APPROVAL", "Lead-specified adjacent contract: B reviews schema/input scope pre-approval, but the full request body is generated later; not direct."),
    ("WORKER-REQUEST-001::RUNTIME_REQUIRED", "REQUEST_GENERATION", "Same SF1C request-generation lifecycle area, but B's generic request package is not the product worker-request body; not direct."),
    ("WORKER-REQUEST-001::RUNTIME_REQUIRED", "WORKER_EXECUTION_RECEIPT", "Execution-receipt overlap only; B is a post-execution receipt, not the worker-request body."),
    ("WORKER-REQUEST-001::AUTHORITY_REQUIRED", "POST_REQUEST_APPROVAL", "Same post-request approval stage, but B's SF1C execution approval is not authority to construct/store the worker-request body; not direct and never pre-approval PASS."),
    ("WORKER-REQUEST-001::AUTHORITY_REQUIRED", "APPROVAL_STORE_BINDING", "Same post-request approval-binding area; B binds approval storage, not authority for worker-request-body construction."),
    # Product integration runtime/authority related post-execution or pre-approval items.
    ("PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED", "RUNTIME_SESSION_RECEIPT", "Post-execution receipt overlap only; B's session receipt is not by itself the ProductBridgeResult or required child artifacts."),
    ("PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED", "REAL_RUNTIME_SESSION_BINDING", "Post-execution runtime-binding overlap only; not a ProductBridgeResult or required child artifact."),
    ("PRODUCT-INTEGRATION-001::AUTHORITY_REQUIRED", "APPROVAL_STORE_BINDING", "Same post-request approval-store area; B binds store state, not the product-integration/execution authorization record."),
    ("PRODUCT-INTEGRATION-001::AUTHORITY_REQUIRED", "PRODUCTION_BINDING_STORE_IDENTITY", "Pre-approval production binding-store identity review; not the post-request product-integration authorization."),
    ("PRODUCT-INTEGRATION-001::AUTHORITY_REQUIRED", "PRODUCT_BRIDGE_AUTHORITY_REVIEW", "Authority-review overlap; B reviews bridge authority pre-approval, not the explicit product-integration/execution authorization."),
    ("PRODUCT-INTEGRATION-001::AUTHORITY_REQUIRED", "PRODUCT_BRIDGE_AUTHORITY_PRE_APPROVAL", "Authority pre-approval review overlap; not the explicit post-request integration/execution authorization."),
)

EVIDENCE_RATIONALES = {
    "CTX-SCHEMA-001::RUNTIME_REQUIRED": (
        "No direct runtime component: B has no component for the persisted pre-request upstream "
        "ExternalScoringContext input artifact. B pre-approval components are reviews/scopes, while "
        "PRODUCT_CONTEXT_OUTPUTS and PRODUCT_CONTEXT_MATERIALIZATION_RESULT are post-execution "
        "pipeline outputs; equating the upstream input with those outputs would create a stage conflict."
    ),
    "CTX-SCHEMA-001::AUTHORITY_REQUIRED": (
        "No direct component: B's PRODUCT_BRIDGE_AUTHORITY_REVIEW, PRODUCT_CONTEXT_INPUTS_REVIEW, "
        "and PRODUCT_BRIDGE_AUTHORITY_PRE_APPROVAL are pre-approval review/scope artifacts, not the "
        "explicit product-context authority record and acceptance evidence required here."
    ),
    "CTX-SCHEMA-001::SCIENTIFIC_REQUIRED": (
        "No direct component: POCKET_AUTHORITY_REVIEW is a pre-approval pocket-authority review, not "
        "a documented scientific charge-model/pocket-suitability decision."
    ),
    "PROPOSAL-IDENTITY-001::RUNTIME_REQUIRED": (
        "No direct component: no Wave 22 runtime component represents persisted product "
        "DockingProposal/ExternalProposal objects or their identity/provenance."
    ),
    "LIGAND-TOPOLOGY-001::RUNTIME_REQUIRED": (
        "No direct component: no Wave 22 runtime component represents the authorized topology "
        "construction or its charged topology artifact; product context outputs are not ligand topology."
    ),
    "LIGAND-CHARGE-001::RUNTIME_REQUIRED": (
        "No direct component: no Wave 22 runtime component represents authorized runtime partial-charge "
        "construction or the persisted charge artifact."
    ),
    "LIGAND-CHARGE-001::SCIENTIFIC_REQUIRED": (
        "No direct component: no Wave 22 scientific decision component addresses the charge model or "
        "its documented acceptance; pocket-authority review is also not a charge-model decision."
    ),
    "CANDIDATE-POSE-001::RUNTIME_REQUIRED": (
        "No direct component: no Wave 22 runtime component represents the authorized pose/proposal "
        "bridge step or a persisted product pose/proposal object."
    ),
    "CANDIDATE-INGESTION-001::RUNTIME_REQUIRED": (
        "No direct component: no Wave 22 runtime component represents the authorized ingestion of "
        "prepared in-scope inputs or the persisted prepared-input artifact."
    ),
    "CANDIDATE-INGESTION-001::AUTHORITY_REQUIRED": (
        "No direct component: no Wave 22 runtime component represents product-authority approval for "
        "prepared-input ingestion or the exact ingestion scope."
    ),
    "SCORER-IDENTITY-001::RUNTIME_REQUIRED": (
        "No direct component: B scorer components are pre-approval reviews of caller-supplied "
        "identity/config/context/backend data, not the authentic issuer-issued identity/backend/native "
        "evidence required here. The execution receipt is post-execution, not identity evidence."
    ),
    "SCORER-IDENTITY-001::AUTHORITY_REQUIRED": (
        "No direct component: B scorer review components are not ProductBridgeAuthority/caller "
        "acceptance of the exact scorer identity; no acceptance-record component exists."
    ),
    "WORKER-REQUEST-001::RUNTIME_REQUIRED": (
        "Direct match: WORKER_REQUEST_MATERIALIZATION is the product worker-request body generated at "
        "REQUEST_GENERATION and is non-pre-approval (required_for_pre_approval=false). "
        "WORKER_REQUEST_SCOPE_PRE_APPROVAL is only a PRE_APPROVAL schema/input-scope review, not the body."
    ),
    "WORKER-REQUEST-001::AUTHORITY_REQUIRED": (
        "No direct component: no B component represents authority approval for constructing/storing the "
        "product worker-request body. POST_REQUEST_APPROVAL is the separate SF1C execution approval for "
        "an existing request; it is related only, deferred, and never a pre-approval PASS."
    ),
    "PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED": (
        "Direct child/conditional child components: PRODUCT_CONTEXT_OUTPUTS and "
        "PRODUCT_CONTEXT_MATERIALIZATION_RESULT are post-execution child artifacts; "
        "SCORER_EXECUTION_RECEIPT and WORKER_EXECUTION_RECEIPT are conditional post-execution children "
        "only if the authorized integration scope permits execution. These are partial child matches; "
        "the broad Product integration requirement remains open."
    ),
    "PRODUCT-INTEGRATION-001::AUTHORITY_REQUIRED": (
        "Direct approval-role match: POST_REQUEST_APPROVAL is the SF1C execution approval for an existing "
        "request and matches the execution-approval portion of this requirement at POST_REQUEST_APPROVAL. "
        "Integration-specific scope and inputs remain A-only; the component is deferred, not a pre-approval PASS."
    ),
}

COMPONENT_NOTES = {
    "RUNTIME_IDENTITY_PIN_REVIEW": "Pre-approval runtime-identity pin review; not the persisted upstream context artifact (related only).",
    "RUNTIME_SESSION_RECEIPT": "Post-execution real-session receipt; not an upstream pre-request context artifact (related only).",
    "SCORER_IDENTITY_CONFIG_CONTEXT_REVIEW": "Pre-approval review of caller-supplied scorer identity/config/context; not authentic issuer evidence or authority acceptance (related only).",
    "SCORER_BACKEND_RECEIPT_REVIEW": "Pre-approval review of a scorer backend receipt; not the authentic backend/native evidence required by A (related only).",
    "WORKER_RUNTIME_IDENTITY_REVIEW": "Pre-approval worker runtime identity/scope review; not the worker-request body generated at REQUEST_GENERATION (related only).",
    "POCKET_AUTHORITY_REVIEW": "Pre-approval pocket-authority review; not a documented scientific charge/pocket decision (related only).",
    "PRODUCT_BRIDGE_AUTHORITY_REVIEW": "Pre-approval bridge-authority review; not the explicit product-context/product-integration authority record (related only).",
    "PRODUCT_CONTEXT_INPUTS_REVIEW": "Pre-approval review of product-context inputs/scope; not the runtime-persisted upstream context or an authority record (related only).",
    "REQUEST_GENERATION": "Generic SF1C request-package generation; a different artifact from the product worker-request body, which maps to WORKER_REQUEST_MATERIALIZATION (related only).",
    "RUNTIME_IDENTITY_PRE_APPROVAL": "Pre-approval runtime identity review/scope; not the persisted upstream product-context artifact (related only).",
    "REAL_RUNTIME_SESSION_BINDING": "Post-execution real-runtime session binding; not a ProductBridgeResult or required child artifact (related only).",
    "SCORER_CONFIG_BACKEND_PRE_APPROVAL": "Pre-approval scorer config/backend risk review; not authentic issuer evidence or authority acceptance (related only).",
    "WORKER_REQUEST_SCOPE_PRE_APPROVAL": (
        "PRE_APPROVAL schema/input-scope review only: its description and rationale explicitly say no "
        "request body is generated or required at this stage. It is not direct to WORKER-REQUEST-001's "
        "request-body requirement; this boundary keeps request-body generation out of pre-approval."
    ),
    "PRODUCT_BRIDGE_AUTHORITY_PRE_APPROVAL": "Pre-approval bridge-authority review/scope; not an explicit authority record (related only).",
    "PRODUCTION_BINDING_STORE_IDENTITY": "Pre-approval production binding-store identity review; not the post-request product-integration authorization (related only).",
    "APPROVAL_STORE_BINDING": "Post-request approval-store binding; not an authority record for worker-request construction or product integration (related only).",
    "PRODUCT_CONTEXT_OUTPUTS": "Post-execution child artifact of authorized ProductBridgeResult; direct only to Product integration runtime evidence, not to the upstream CTX context requirement.",
    "PRODUCT_CONTEXT_MATERIALIZATION_RESULT": "Post-execution child materialization result; direct only to Product integration runtime evidence.",
    "POST_REQUEST_APPROVAL": (
        "POST_REQUEST_APPROVAL SF1C execution approval for an existing request; direct only to the "
        "Product integration authority requirement. It is not authority to construct/store the worker "
        "request body and is not a pre-approval PASS."
    ),
    "WORKER_REQUEST_MATERIALIZATION": (
        "REQUEST_GENERATION worker-request body materialization with required_for_pre_approval=false; "
        "direct to WORKER-REQUEST-001::RUNTIME_REQUIRED."
    ),
    "SCORER_EXECUTION_RECEIPT": "Conditional post-execution scorer receipt; direct child only to Product integration runtime evidence; related to scorer identity evidence but not an identity substitute.",
    "WORKER_EXECUTION_RECEIPT": "Conditional post-execution worker receipt; direct child only to Product integration runtime evidence; related to worker-request evidence but not a request-body substitute.",
}

CHECK_NAMES_ORDER = (
    "source_hashes_match_pinned",
    "wave22_baseline_511_unchanged",
    "a_contract_counts_and_open_status",
    "b_contract_counts_and_historical_preserved",
    "evidence_requirements_covered_once",
    "runtime_components_covered_once",
    "mapping_references_valid",
    "direct_pairs_stage_match",
    "mapping_counts_match_expected",
    "stage_counts_match_expected",
    "worker_special_contract",
    "post_request_approval_not_pre_approval",
    "direct_pre_approval_claim_count_zero",
    "no_default_real_evidence_dirs",
    "no_closure_or_pass_claims",
    "related_observations_documented",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load module: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _citation_record(closure_item: dict[str, Any]) -> dict[str, Any]:
    return {
        "source": CLOSURE_REL,
        "sha256": PINNED_SOURCE_SHAS[CLOSURE_REL],
        "finding_id": closure_item.get("finding_id"),
        "required_evidence": _as_list(closure_item.get("required_evidence")),
        "required_approval_scope": _as_list(closure_item.get("required_approval_scope")),
        "closure_criteria": _as_list(closure_item.get("closure_criteria")),
        "approval_boundaries": _as_list(closure_item.get("approval_boundaries")),
        "remaining_gap": closure_item.get("remaining_gap"),
    }


def _stage_counts(items: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {stage: 0 for stage in A_STAGE_COUNTS}
    for item in items:
        stage = item.get(key)
        counts[stage] = counts.get(stage, 0) + 1
    return counts


def _baseline_verification(root: Path) -> dict[str, Any]:
    manifest_path = root / BASELINE_REL
    observed_sha = _sha256_file(manifest_path) if manifest_path.is_file() else None
    expected_sha = PINNED_SOURCE_SHAS[BASELINE_REL]
    lines = manifest_path.read_text(encoding="utf-8").splitlines() if manifest_path.is_file() else []
    header_ok = bool(lines) and lines[0] == "sha256\tbytes\tpath"
    rows = [line.split("\t") for line in lines[1:] if line]
    mismatches: list[dict[str, Any]] = []
    verified = 0
    for index, parts in enumerate(rows, start=2):
        if len(parts) != 3:
            mismatches.append({"line": index, "reason": "expected 3 tab-separated fields", "observed": line_placeholder(parts)})
            continue
        expected_hash, raw_size, rel_path = parts
        target = root / rel_path
        if not target.is_file():
            mismatches.append({"line": index, "path": rel_path, "reason": "missing baseline file"})
            continue
        try:
            expected_size = int(raw_size)
        except ValueError:
            mismatches.append({"line": index, "path": rel_path, "reason": "invalid byte count", "observed": raw_size})
            continue
        actual_size = target.stat().st_size
        actual_hash = _sha256_file(target)
        if actual_size != expected_size or actual_hash != expected_hash:
            mismatches.append(
                {
                    "line": index,
                    "path": rel_path,
                    "reason": "content hash or byte-size mismatch",
                    "expected_sha256": expected_hash,
                    "actual_sha256": actual_hash,
                    "expected_bytes": expected_size,
                    "actual_bytes": actual_size,
                }
            )
        else:
            verified += 1
    return {
        "path": BASELINE_REL,
        "observed_sha256": observed_sha,
        "expected_sha256": expected_sha,
        "sha256_matches": observed_sha == expected_sha,
        "header_ok": header_ok,
        "header": lines[0] if lines else None,
        "entry_count": len(rows),
        "expected_entry_count": EXPECTED_HISTORICAL_BASELINE_ENTRIES,
        "verified_entries": verified,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:20],
        "all_verified": (
            observed_sha == expected_sha
            and header_ok
            and len(rows) == EXPECTED_HISTORICAL_BASELINE_ENTRIES
            and not mismatches
        ),
    }


def line_placeholder(parts: list[str]) -> str:
    return repr(parts)[:200]


def build_stage_mapping(*, generated_at_utc: str | None = None) -> dict[str, Any]:
    """Build the static evidence/runtime crosswalk without changing any source."""
    a_module = _load_module(ROOT / A_TOOL_REL, "wave21_a_stage_contract_for_wave22_mapping")
    b_module = _load_module(ROOT / B_TOOL_REL, "wave22_b_runtime_stage_contract_for_mapping")
    a_report = _load_json(ROOT / A_REPORT_REL)
    closure = _load_json(ROOT / CLOSURE_REL)

    findings = {row["finding_id"]: row for row in a_report["findings"]}
    closure_items = {row["finding_id"]: row for row in closure["items"]}
    evidence_items = list(a_report["evidence_items"])
    components = [dict(row) for row in b_module.STAGE_COMPONENT_SPECS]

    direct_by_evidence: dict[str, list[dict[str, Any]]] = {}
    direct_by_component: dict[str, list[dict[str, Any]]] = {}
    direct_rows: list[dict[str, Any]] = []
    evidence_by_id = {row["evidence_id"]: row for row in evidence_items}
    component_by_id = {row["component_id"]: row for row in components}
    for spec in DIRECT_MAPPING_SPECS:
        evidence = evidence_by_id.get(spec["evidence_id"])
        component = component_by_id.get(spec["component_id"])
        if evidence is None or component is None:
            raise ValueError(f"direct mapping references unknown source row: {spec}")
        stage_match = evidence["stage"] == component["phase"]
        row = {
            "evidence_id": spec["evidence_id"],
            "component_id": spec["component_id"],
            "evidence_stage": evidence["stage"],
            "component_phase": component["phase"],
            "stage_match": stage_match,
            "stage_conflict": not stage_match,
            "relation_type": spec["relation_type"],
            "evidence_pre_approval_g6_required": bool(evidence["pre_approval_g6_required"]),
            "component_required_for_pre_approval": bool(component["required_for_pre_approval"]),
            "rationale": spec["rationale"],
        }
        direct_rows.append(row)
        direct_by_evidence.setdefault(spec["evidence_id"], []).append(row)
        direct_by_component.setdefault(spec["component_id"], []).append(row)

    related_by_evidence: dict[str, list[dict[str, Any]]] = {}
    related_by_component: dict[str, list[dict[str, Any]]] = {}
    related_rows: list[dict[str, Any]] = []
    for evidence_id, component_id, reason in RELATED_MAPPING_SPECS:
        evidence = evidence_by_id.get(evidence_id)
        component = component_by_id.get(component_id)
        if evidence is None or component is None:
            raise ValueError(f"related mapping references unknown source row: {evidence_id} {component_id}")
        row = {
            "evidence_id": evidence_id,
            "component_id": component_id,
            "evidence_stage": evidence["stage"],
            "component_phase": component["phase"],
            "stage_match": evidence["stage"] == component["phase"],
            "relation_status": "related_non_direct",
            "rationale": reason,
        }
        related_rows.append(row)
        related_by_evidence.setdefault(evidence_id, []).append(row)
        related_by_component.setdefault(component_id, []).append(row)

    evidence_rows: list[dict[str, Any]] = []
    for item in evidence_items:
        evidence_id = item["evidence_id"]
        finding_id = item["finding_id"]
        finding = findings[finding_id]
        closure_item = closure_items[finding_id]
        direct = direct_by_evidence.get(evidence_id, [])
        related = related_by_evidence.get(evidence_id, [])
        evidence_rows.append(
            {
                "evidence_id": evidence_id,
                "finding_id": finding_id,
                "finding_kind": item.get("kind", finding.get("kind")),
                "finding_closure_status": finding.get("closure_status"),
                "evidence_class": item.get("evidence_class"),
                "stage": item.get("stage"),
                "finding_stage": finding.get("finding_stage"),
                "pre_approval_g6_required": bool(item.get("pre_approval_g6_required")),
                "pre_approval_g6_status": item.get("pre_approval_g6_status"),
                "mapping_status": "direct_match" if direct else "no_direct_component",
                "direct_component_ids": sorted(row["component_id"] for row in direct),
                "direct_relations": [
                    {
                        "component_id": row["component_id"],
                        "relation_type": row["relation_type"],
                        "evidence_stage": row["evidence_stage"],
                        "component_phase": row["component_phase"],
                        "stage_match": row["stage_match"],
                    }
                    for row in direct
                ],
                "related_component_ids": sorted(row["component_id"] for row in related),
                "related_relations": [
                    {
                        "component_id": row["component_id"],
                        "relation_status": row["relation_status"],
                        "component_phase": row["component_phase"],
                        "stage_match": row["stage_match"],
                        "rationale": row["rationale"],
                    }
                    for row in related
                ],
                "rationale": EVIDENCE_RATIONALES.get(evidence_id, "No direct mapping rationale supplied."),
                "stage_rationale": item.get("rationale"),
                "reported_as_pass": bool(item.get("reported_as_pass")),
                "reported_as_closed": bool(item.get("reported_as_closed")),
                "deferred_for_pre_approval_g6": bool(item.get("deferred_for_pre_approval_g6")),
                "source_reference": f"{CLOSURE_REL}#{finding_id}",
                "source_citations": _citation_record(closure_item),
            }
        )

    component_rows: list[dict[str, Any]] = []
    for component in components:
        component_id = component["component_id"]
        direct = direct_by_component.get(component_id, [])
        related = related_by_component.get(component_id, [])
        rationale_parts: list[str] = []
        if direct:
            relations = "; ".join(f"{row['evidence_id']} ({row['relation_type']})" for row in direct)
            rationale_parts.append(f"Directly mapped: {relations}.")
        else:
            rationale_parts.append("No direct evidence requirement.")
        rationale_parts.append(COMPONENT_NOTES.get(component_id, "No direct or related A requirement; recorded as no_direct_component."))
        if related:
            rationale_parts.append(
                "Related non-direct evidence: " + ", ".join(row["evidence_id"] for row in related) + "."
            )
        component_rows.append(
            {
                "item_id": component.get("item_id"),
                "component_id": component_id,
                "phase": component.get("phase"),
                "required_for_pre_approval": bool(component.get("required_for_pre_approval")),
                "deferred": component_id in set(b_module.DEFERRED_COMPONENT_IDS),
                "mapping_status": "direct_match" if direct else "no_direct_component",
                "direct_evidence_ids": sorted(row["evidence_id"] for row in direct),
                "related_evidence_ids": sorted(row["evidence_id"] for row in related),
                "description": component.get("description"),
                "stage_rationale": component.get("rationale"),
                "rationale": " ".join(rationale_parts),
                "source_reference": f"{B_TOOL_REL}#STAGE_COMPONENT_SPECS/{component_id}",
            }
        )

    direct_pre_approval_claim_count = sum(
        1
        for row in direct_rows
        if row["evidence_pre_approval_g6_required"] or row["component_required_for_pre_approval"]
    )
    direct_stage_conflict_count = sum(1 for row in direct_rows if row["stage_conflict"])
    related_stage_difference_count = sum(1 for row in related_rows if not row["stage_match"])
    counts = {
        "evidence_total": len(evidence_rows),
        "component_total": len(component_rows),
        "direct_mapping_pair_count": len(direct_rows),
        "direct_mapped_evidence_count": sum(1 for row in evidence_rows if row["mapping_status"] == "direct_match"),
        "direct_mapped_component_count": sum(1 for row in component_rows if row["mapping_status"] == "direct_match"),
        "unmatched_evidence_count": sum(1 for row in evidence_rows if row["mapping_status"] == "no_direct_component"),
        "unmatched_component_count": sum(1 for row in component_rows if row["mapping_status"] == "no_direct_component"),
        "related_mapping_pair_count": len(related_rows),
        "related_stage_difference_count": related_stage_difference_count,
        "direct_stage_conflict_count": direct_stage_conflict_count,
        "mapping_conflict_count": direct_stage_conflict_count,
        "direct_pre_approval_claim_count": direct_pre_approval_claim_count,
        "pre_approval_evidence_count": sum(1 for row in evidence_rows if row["stage"] == "PRE_APPROVAL"),
        "pre_approval_component_count": sum(1 for row in component_rows if row["phase"] == "PRE_APPROVAL"),
        "findings_total": len(findings),
        "components_by_phase": _stage_counts(component_rows, "phase"),
        "evidence_by_stage": _stage_counts(evidence_rows, "stage"),
    }
    return {
        "schema": MAPPING_SCHEMA,
        "contract_version": CONTRACT_VERSION,
        "generated_at_utc": generated_at_utc or _utc_now(),
        "scope": {
            "a_source": A_TOOL_REL,
            "a_report": A_REPORT_REL,
            "closure_criteria": CLOSURE_REL,
            "b_source": B_TOOL_REL,
            "contract_only": True,
            "direct_match_definition": (
                "Same evidence object/role or an explicitly required child/conditional child, with equal "
                "lifecycle stage. Subject-matter overlap, review/scope artifacts, and different pipeline "
                "roles are recorded only as related_non_direct or no_direct_component."
            ),
            "no_execution": True,
        },
        "counts": counts,
        "stage_counts": {
            "evidence": _stage_counts(evidence_rows, "stage"),
            "components": _stage_counts(component_rows, "phase"),
        },
        "evidence_requirements": evidence_rows,
        "runtime_components": component_rows,
        "direct_mapping_pairs": direct_rows,
        "related_mapping_pairs": related_rows,
        "special_checks": _special_checks(evidence_rows, component_rows, direct_rows, b_module),
    }


def _special_checks(
    evidence_rows: list[dict[str, Any]],
    component_rows: list[dict[str, Any]],
    direct_rows: list[dict[str, Any]],
    b_module: Any,
) -> dict[str, bool]:
    e_by_id = {row["evidence_id"]: row for row in evidence_rows}
    c_by_id = {row["component_id"]: row for row in component_rows}
    pair_keys = {(row["evidence_id"], row["component_id"]) for row in direct_rows}
    worker_runtime = e_by_id["WORKER-REQUEST-001::RUNTIME_REQUIRED"]
    worker_auth = e_by_id["WORKER-REQUEST-001::AUTHORITY_REQUIRED"]
    worker_materialization = c_by_id["WORKER_REQUEST_MATERIALIZATION"]
    worker_scope = c_by_id["WORKER_REQUEST_SCOPE_PRE_APPROVAL"]
    post_request_approval = c_by_id["POST_REQUEST_APPROVAL"]
    worker_scope_text = f"{worker_scope.get('description', '')} {worker_scope.get('stage_rationale', '')}".lower()
    post_text = f"{post_request_approval.get('description', '')} {post_request_approval.get('stage_rationale', '')}".lower()
    return {
        "worker_runtime_materialization_direct_request_generation": (
            ("WORKER-REQUEST-001::RUNTIME_REQUIRED", "WORKER_REQUEST_MATERIALIZATION") in pair_keys
            and worker_runtime["stage"] == "REQUEST_GENERATION"
            and worker_materialization["phase"] == "REQUEST_GENERATION"
            and worker_materialization["required_for_pre_approval"] is False
            and worker_runtime["mapping_status"] == "direct_match"
            and worker_runtime["pre_approval_g6_required"] is False
        ),
        "worker_scope_pre_approval_schema_scope_review_only": (
            worker_scope["phase"] == "PRE_APPROVAL"
            and worker_scope["required_for_pre_approval"] is True
            and worker_scope["mapping_status"] == "no_direct_component"
            and "schema" in worker_scope_text
            and "scope" in worker_scope_text
            and (
                "without requiring the request body" in worker_scope_text
                or "no request body" in worker_scope_text
            )
        ),
        "worker_authority_no_direct_component": (
            worker_auth["mapping_status"] == "no_direct_component"
            and not worker_auth["direct_component_ids"]
            and worker_auth["stage"] == "POST_REQUEST_APPROVAL"
            and worker_auth["pre_approval_g6_required"] is False
        ),
        "worker_materialization_not_direct_to_worker_authority": (
            worker_materialization["direct_evidence_ids"] == ["WORKER-REQUEST-001::RUNTIME_REQUIRED"]
        ),
        "post_request_approval_not_pre_approval": (
            post_request_approval["phase"] == "POST_REQUEST_APPROVAL"
            and post_request_approval["required_for_pre_approval"] is False
            and post_request_approval["deferred"] is True
            and "after request generation" in post_text
            and "circular" in post_text
        ),
        "post_request_approval_direct_only_product_authority": (
            post_request_approval["direct_evidence_ids"] == ["PRODUCT-INTEGRATION-001::AUTHORITY_REQUIRED"]
        ),
        "post_request_approval_is_b_deferred_component": (
            "POST_REQUEST_APPROVAL" in set(b_module.DEFERRED_COMPONENT_IDS)
            and "POST_REQUEST_APPROVAL" not in set(b_module.REQUIRED_PRE_APPROVAL_COMPONENT_IDS)
            and getattr(b_module, "STAGE_POST_EXECUTION", "POST_EXECUTION") != "POST_REQUEST_APPROVAL"
            and getattr(b_module, "STAGE_POST_REQUEST_APPROVAL", "POST_REQUEST_APPROVAL") == "POST_REQUEST_APPROVAL"
        ),
        "product_context_outputs_post_execution_only": (
            c_by_id["PRODUCT_CONTEXT_OUTPUTS"]["phase"] == "POST_EXECUTION"
            and c_by_id["PRODUCT_CONTEXT_MATERIALIZATION_RESULT"]["phase"] == "POST_EXECUTION"
            and c_by_id["PRODUCT_CONTEXT_OUTPUTS"]["required_for_pre_approval"] is False
        ),
        "all_direct_pairs_non_pre_approval": all(
            not row["evidence_pre_approval_g6_required"] and not row["component_required_for_pre_approval"]
            for row in direct_rows
        ),
    }


def _source_inputs() -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for rel, expected_sha in PINNED_SOURCE_SHAS.items():
        path = ROOT / rel
        observed = _sha256_file(path) if path.is_file() else None
        result[rel] = {
            "path": rel,
            "observed_sha256": observed,
            "pinned_sha256": expected_sha,
            "matches_pinned": observed == expected_sha,
            "bytes": path.stat().st_size if path.is_file() else None,
        }
    a_tool = _load_module(ROOT / A_TOOL_REL, "wave21_a_stage_contract_for_wave22_validation")
    b_tool = _load_module(ROOT / B_TOOL_REL, "wave22_b_runtime_stage_contract_for_validation")
    result["wave21_evidence_stage_contract_constants"] = {
        "schema": getattr(a_tool, "SCHEMA", None),
        "contract_version": getattr(a_tool, "CONTRACT_VERSION", None),
        "pre_approval_finding_ids": list(getattr(a_tool, "PRE_APPROVAL_FINDING_IDS", [])),
        "deferred_finding_ids": list(getattr(a_tool, "DEFERRED_FINDING_IDS", [])),
        "pre_approval_evidence_ids": list(getattr(a_tool, "PRE_APPROVAL_EVIDENCE_IDS", [])),
    }
    result["wave22_runtime_stage_contract_constants"] = {
        "contract_version": getattr(b_tool, "CONTRACT_VERSION", None),
        "component_count": len(b_tool.STAGE_COMPONENT_SPECS),
        "historical_item_ids": list(b_tool.HISTORICAL_ITEM_IDS),
        "required_pre_approval_component_ids": list(b_tool.REQUIRED_PRE_APPROVAL_COMPONENT_IDS),
        "deferred_component_ids": list(b_tool.DEFERRED_COMPONENT_IDS),
        "historical_baseline_entries": getattr(b_tool, "HISTORICAL_BASELINE_ENTRIES", None),
        "evaluator_cumulative_calls": getattr(b_tool, "HISTORICAL_EVALUATOR_CUMULATIVE_CALLS", None),
    }
    return result


def _check(name: str, passed: bool, detail: Any = None) -> dict[str, Any]:
    return {"name": name, "passed": bool(passed), "detail": detail}


def validate_stage_mapping(mapping: dict[str, Any]) -> dict[str, Any]:
    """Validate the crosswalk and baseline without executing any product path."""
    evidence_rows = mapping.get("evidence_requirements", [])
    component_rows = mapping.get("runtime_components", [])
    direct_rows = mapping.get("direct_mapping_pairs", [])
    related_rows = mapping.get("related_mapping_pairs", [])
    counts = mapping.get("counts", {})
    special = mapping.get("special_checks", {})
    source_inputs = _source_inputs()
    baseline = _baseline_verification(ROOT)

    a_tool = _load_module(ROOT / A_TOOL_REL, "wave21_a_stage_contract_for_checks")
    b_tool = _load_module(ROOT / B_TOOL_REL, "wave22_b_runtime_stage_contract_for_checks")
    a_report = _load_json(ROOT / A_REPORT_REL)
    evidence_by_id = {row["evidence_id"]: row for row in evidence_rows}
    component_by_id = {row["component_id"]: row for row in component_rows}
    direct_pair_set = {(row["evidence_id"], row["component_id"]) for row in direct_rows}
    related_pair_set = {(row["evidence_id"], row["component_id"]) for row in related_rows}
    source_ids = {row["evidence_id"] for row in a_report["evidence_items"]}
    component_ids = {row["component_id"] for row in b_tool.STAGE_COMPONENT_SPECS}
    source_ids_list = [row["evidence_id"] for row in a_report["evidence_items"]]
    component_ids_list = [row["component_id"] for row in b_tool.STAGE_COMPONENT_SPECS]
    coverage_ok = (
        len(evidence_rows) == len(evidence_by_id) == len(source_ids)
        and set(evidence_by_id) == source_ids
        and len(component_rows) == len(component_by_id) == len(component_ids)
        and set(component_by_id) == component_ids
    )
    direct_stage_ok = all(row.get("stage_match") is True for row in direct_rows)
    direct_conflicts = sum(1 for row in direct_rows if not row.get("stage_match"))
    mapping_counts_expected = {key: counts.get(key) for key in EXPECTED_MAPPING_COUNTS}
    mapping_counts_match = mapping_counts_expected == EXPECTED_MAPPING_COUNTS
    source_and_closure = source_inputs
    checks: list[dict[str, Any]] = [
        _check(
            "source_hashes_match_pinned",
            all(row["matches_pinned"] for key, row in source_and_closure.items() if key in PINNED_SOURCE_SHAS),
            {key: row["matches_pinned"] for key, row in source_and_closure.items() if key in PINNED_SOURCE_SHAS},
        ),
        _check(
            "wave22_baseline_511_unchanged",
            bool(baseline["all_verified"]),
            {
                "observed_sha256": baseline["observed_sha256"],
                "entry_count": baseline["entry_count"],
                "verified_entries": baseline["verified_entries"],
                "mismatch_count": baseline["mismatch_count"],
                "mismatches": baseline["mismatches"],
            },
        ),
        _check(
            "a_contract_counts_and_open_status",
            (
                len(a_report["evidence_items"]) == 16
                and len(a_report["findings"]) == 9
                and all(row.get("closure_status") == "OPEN" for row in a_report["findings"])
                and all(not row.get("reported_as_pass") and not row.get("reported_as_closed") for row in a_report["evidence_items"])
                and getattr(a_tool, "PRE_APPROVAL_FINDING_IDS", ()) is not None
                and len(getattr(a_tool, "PRE_APPROVAL_FINDING_IDS", ())) == 7
                and len(getattr(a_tool, "DEFERRED_FINDING_IDS", ())) == 2
                and len(getattr(a_tool, "PRE_APPROVAL_EVIDENCE_IDS", ())) == 12
                and a_report.get("pre_approval_g6", {}).get("required_evidence_count") == 12
                and a_report.get("pre_approval_g6", {}).get("required_finding_count") == 7
            ),
            {
                "evidence_count": len(a_report["evidence_items"]),
                "finding_count": len(a_report["findings"]),
                "pre_approval_evidence_ids": len(getattr(a_tool, "PRE_APPROVAL_EVIDENCE_IDS", ())),
                "pre_approval_finding_ids": list(getattr(a_tool, "PRE_APPROVAL_FINDING_IDS", ())),
                "deferred_finding_ids": list(getattr(a_tool, "DEFERRED_FINDING_IDS", ())),
                "all_findings_open": all(row.get("closure_status") == "OPEN" for row in a_report["findings"]),
                "no_pass_or_closed_claims": all(
                    not row.get("reported_as_pass") and not row.get("reported_as_closed")
                    for row in a_report["evidence_items"]
                ),
            },
        ),
        _check(
            "b_contract_counts_and_historical_preserved",
            (
                len(b_tool.STAGE_COMPONENT_SPECS) == EXPECTED_B_COMPONENT_COUNT
                and len(b_tool.HISTORICAL_ITEM_IDS) == EXPECTED_B_HISTORICAL_ITEM_COUNT
                and len(b_tool.REQUIRED_PRE_APPROVAL_COMPONENT_IDS) == EXPECTED_B_REQUIRED_PRE_APPROVAL_COUNT
                and len(b_tool.DEFERRED_COMPONENT_IDS) == EXPECTED_B_DEFERRED_COUNT
                and set(b_tool.REQUIRED_PRE_APPROVAL_COMPONENT_IDS)
                == {component["component_id"] for component in b_tool.STAGE_COMPONENT_SPECS if component["phase"] == "PRE_APPROVAL"}
                and set(b_tool.DEFERRED_COMPONENT_IDS)
                == {component["component_id"] for component in b_tool.STAGE_COMPONENT_SPECS if component["phase"] != "PRE_APPROVAL"}
                and getattr(b_tool, "HISTORICAL_BASELINE_ENTRIES", None) == EXPECTED_HISTORICAL_BASELINE_ENTRIES
                and getattr(b_tool, "HISTORICAL_EVALUATOR_CUMULATIVE_CALLS", None) == EXPECTED_EVALUATOR_CUMULATIVE_CALLS
                and getattr(b_tool, "CONTRACT_VERSION", None) == "1.0.0"
            ),
            {
                "components": len(b_tool.STAGE_COMPONENT_SPECS),
                "historical_items": len(b_tool.HISTORICAL_ITEM_IDS),
                "required_pre_approval": len(b_tool.REQUIRED_PRE_APPROVAL_COMPONENT_IDS),
                "deferred": len(b_tool.DEFERRED_COMPONENT_IDS),
                "historical_baseline_entries": getattr(b_tool, "HISTORICAL_BASELINE_ENTRIES", None),
                "evaluator_cumulative_calls": getattr(b_tool, "HISTORICAL_EVALUATOR_CUMULATIVE_CALLS", None),
                "contract_version": getattr(b_tool, "CONTRACT_VERSION", None),
            },
        ),
        _check(
            "evidence_requirements_covered_once",
            len(source_ids_list) == len(set(source_ids_list)) == 16 and coverage_ok,
            {"evidence_rows": len(evidence_rows), "source_evidence": len(source_ids), "unique_ids": len(evidence_by_id)},
        ),
        _check(
            "runtime_components_covered_once",
            len(component_ids_list) == len(set(component_ids_list)) == 22 and coverage_ok,
            {"component_rows": len(component_rows), "source_components": len(component_ids), "unique_ids": len(component_by_id)},
        ),
        _check(
            "mapping_references_valid",
            (
                all(
                    row["evidence_id"] in evidence_by_id and row["component_id"] in component_by_id
                    for row in list(direct_rows) + list(related_rows)
                )
                and len(direct_pair_set) == len(direct_rows)
                and len(related_pair_set) == len(related_rows)
                and not (direct_pair_set & related_pair_set)
                and all(
                    evidence_by_id[row["evidence_id"]]["mapping_status"] == ("direct_match" if row["evidence_id"] in {p[0] for p in direct_pair_set} else "no_direct_component")
                    for row in evidence_rows
                )
                and all(
                    component_by_id[row["component_id"]]["mapping_status"] == ("direct_match" if row["component_id"] in {p[1] for p in direct_pair_set} else "no_direct_component")
                    for row in component_rows
                )
            ),
            {
                "duplicate_direct_pairs": len(direct_rows) - len(direct_pair_set),
                "duplicate_related_pairs": len(related_rows) - len(related_pair_set),
                "overlap_direct_related": len(direct_pair_set & related_pair_set),
            },
        ),
        _check(
            "direct_pairs_stage_match",
            direct_stage_ok and direct_conflicts == 0,
            {"direct_stage_conflict_count": direct_conflicts, "direct_mapping_pair_count": len(direct_rows)},
        ),
        _check(
            "mapping_counts_match_expected",
            mapping_counts_match,
            {"observed": mapping_counts_expected, "expected": EXPECTED_MAPPING_COUNTS},
        ),
        _check(
            "stage_counts_match_expected",
            mapping.get("stage_counts", {}).get("evidence") == A_STAGE_COUNTS
            and mapping.get("stage_counts", {}).get("components") == B_STAGE_COUNTS,
            {"observed": mapping.get("stage_counts", {}), "expected": {"evidence": A_STAGE_COUNTS, "components": B_STAGE_COUNTS}},
        ),
        _check(
            "worker_special_contract",
            bool(special) and all(
                special.get(name) is True
                for name in (
                    "worker_runtime_materialization_direct_request_generation",
                    "worker_scope_pre_approval_schema_scope_review_only",
                    "worker_authority_no_direct_component",
                    "worker_materialization_not_direct_to_worker_authority",
                    "post_request_approval_direct_only_product_authority",
                    "post_request_approval_is_b_deferred_component",
                    "product_context_outputs_post_execution_only",
                )
            ),
            special,
        ),
        _check(
            "post_request_approval_not_pre_approval",
            bool(special.get("post_request_approval_not_pre_approval"))
            and bool(special.get("post_request_approval_is_b_deferred_component")),
            {
                "post_request_approval_phase": component_by_id.get("POST_REQUEST_APPROVAL", {}).get("phase"),
                "post_request_approval_deferred": component_by_id.get("POST_REQUEST_APPROVAL", {}).get("deferred"),
                "post_request_approval_required_for_pre_approval": component_by_id.get("POST_REQUEST_APPROVAL", {}).get("required_for_pre_approval"),
            },
        ),
        _check(
            "direct_pre_approval_claim_count_zero",
            counts.get("direct_pre_approval_claim_count") == 0
            and all(
                not row["evidence_pre_approval_g6_required"] and not row["component_required_for_pre_approval"]
                for row in direct_rows
            ),
            {"direct_pre_approval_claim_count": counts.get("direct_pre_approval_claim_count")},
        ),
        _check(
            "no_default_real_evidence_dirs",
            not (ROOT / DEFAULT_A_EVIDENCE_DIR_REL).exists() and not (ROOT / DEFAULT_B_EVIDENCE_DIR_REL).exists(),
            {
                "wave21_real_evidence_dir_present": (ROOT / DEFAULT_A_EVIDENCE_DIR_REL).exists(),
                "wave22_real_runtime_evidence_dir_present": (ROOT / DEFAULT_B_EVIDENCE_DIR_REL).exists(),
                "dirs_must_remain_absent_for_this_contract_only_task": [DEFAULT_A_EVIDENCE_DIR_REL, DEFAULT_B_EVIDENCE_DIR_REL],
            },
        ),
        _check(
            "no_closure_or_pass_claims",
            all(not row.get("reported_as_pass") and not row.get("reported_as_closed") for row in a_report["evidence_items"])
            and all(row.get("closure_status") == "OPEN" for row in a_report["findings"])
            and all(row["mapping_status"] in {"direct_match", "no_direct_component"} for row in evidence_rows)
            and all(row["mapping_status"] in {"direct_match", "no_direct_component"} for row in component_rows),
            {
                "all_evidence_reported_not_pass_or_closed": all(
                    not row.get("reported_as_pass") and not row.get("reported_as_closed")
                    for row in a_report["evidence_items"]
                ),
                "all_findings_open": all(row.get("closure_status") == "OPEN" for row in a_report["findings"]),
                "gap_finding": "PRODUCT-INTEGRATION-001",
                "gap_remains_open": a_report["findings"][-1].get("closure_status") == "OPEN",
            },
        ),
        _check(
            "related_observations_documented",
            counts.get("related_mapping_pair_count") == EXPECTED_MAPPING_COUNTS["related_mapping_pair_count"]
            and counts.get("related_stage_difference_count") == EXPECTED_MAPPING_COUNTS["related_stage_difference_count"]
            and all(row["relation_status"] == "related_non_direct" for row in related_rows),
            {
                "related_mapping_pair_count": counts.get("related_mapping_pair_count"),
                "related_stage_difference_count": counts.get("related_stage_difference_count"),
                "direct_conflict_count": counts.get("direct_stage_conflict_count"),
            },
        ),
    ]
    all_checks_passed = all(check["passed"] for check in checks)
    return {
        "schema": VALIDATION_SCHEMA,
        "contract_version": CONTRACT_VERSION,
        "generated_at_utc": _utc_now(),
        "mapping_schema": mapping.get("schema"),
        "mapping_generated_at_utc": mapping.get("generated_at_utc"),
        "scope": {
            "a_source": A_TOOL_REL,
            "a_report": A_REPORT_REL,
            "closure_criteria": CLOSURE_REL,
            "b_source": B_TOOL_REL,
            "contract_only": True,
            "no_execution": True,
            "production_state": "HOLD; all 8 blockers + 1 gap remain open",
            "historical_evaluator_cumulative_calls": EXPECTED_EVALUATOR_CUMULATIVE_CALLS,
        },
        "source_inputs": source_inputs,
        "baseline": baseline,
        "counts": counts,
        "stage_counts": mapping.get("stage_counts"),
        "mapping_conflict_count": counts.get("mapping_conflict_count"),
        "stage_conflict_count": counts.get("direct_stage_conflict_count"),
        "related_stage_difference_count": counts.get("related_stage_difference_count"),
        "direct_pre_approval_claim_count": counts.get("direct_pre_approval_claim_count"),
        "special_checks": special,
        "direct_mapping_summary": [
            {
                "evidence_id": row["evidence_id"],
                "component_id": row["component_id"],
                "evidence_stage": row["evidence_stage"],
                "component_phase": row["component_phase"],
                "stage_match": row["stage_match"],
                "relation_type": row["relation_type"],
            }
            for row in direct_rows
        ],
        "unmatched_evidence_ids": sorted(row["evidence_id"] for row in evidence_rows if row["mapping_status"] == "no_direct_component"),
        "unmatched_component_ids": sorted(row["component_id"] for row in component_rows if row["mapping_status"] == "no_direct_component"),
        "checks": checks,
        "all_checks_passed": all_checks_passed,
        "check_count": len(checks),
        "passed_check_count": sum(1 for check in checks if check["passed"]),
        "failed_check_names": [check["name"] for check in checks if not check["passed"]],
        "artifact_schema_convention": {
            "file_sha_header": "sha256\\tbytes\\tpath",
            "file_sha_self_excluded": True,
            "path_scope": "repository-relative",
        },
    }


def build_mapping_report() -> dict[str, Any]:
    """Return the full mapping plus validation report without writing files."""
    mapping = build_stage_mapping()
    validation = validate_stage_mapping(mapping)
    return {"mapping": mapping, "validation": validation}


def _tsv_clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = ",".join(str(item) for item in value)
    return str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def _mapping_tsv_rows(mapping: dict[str, Any]) -> list[list[str]]:
    header = [
        "row_type",
        "row_id",
        "parent_id",
        "class_or_component_phase",
        "stage",
        "pre_approval_g6_required",
        "mapping_status",
        "direct_counterpart_ids",
        "related_counterpart_ids",
        "relation_types",
        "rationale",
        "source_reference",
    ]
    rows = [header]
    direct_by_evidence: dict[str, list[dict[str, Any]]] = {}
    related_by_evidence: dict[str, list[dict[str, Any]]] = {}
    direct_by_component: dict[str, list[dict[str, Any]]] = {}
    related_by_component: dict[str, list[dict[str, Any]]] = {}
    for pair in mapping["direct_mapping_pairs"]:
        direct_by_evidence.setdefault(pair["evidence_id"], []).append(pair)
        direct_by_component.setdefault(pair["component_id"], []).append(pair)
    for pair in mapping["related_mapping_pairs"]:
        related_by_evidence.setdefault(pair["evidence_id"], []).append(pair)
        related_by_component.setdefault(pair["component_id"], []).append(pair)
    for row in mapping["evidence_requirements"]:
        evidence_id = row["evidence_id"]
        relation_types = [pair["relation_type"] for pair in direct_by_evidence.get(evidence_id, [])]
        if related_by_evidence.get(evidence_id):
            relation_types.append("related_non_direct")
        rows.append(
            [
                "evidence_requirement",
                evidence_id,
                row["finding_id"],
                row["evidence_class"],
                row["stage"],
                str(row["pre_approval_g6_required"]).lower(),
                row["mapping_status"],
                ",".join(row["direct_component_ids"]),
                ",".join(row["related_component_ids"]),
                ";".join(relation_types),
                row["rationale"],
                row["source_reference"],
            ]
        )
    for row in mapping["runtime_components"]:
        component_id = row["component_id"]
        relation_types = [pair["relation_type"] for pair in direct_by_component.get(component_id, [])]
        if related_by_component.get(component_id):
            relation_types.append("related_non_direct")
        rows.append(
            [
                "runtime_component",
                component_id,
                row["item_id"],
                "COMPONENT",
                row["phase"],
                str(row["required_for_pre_approval"]).lower(),
                row["mapping_status"],
                ",".join(row["direct_evidence_ids"]),
                ",".join(row["related_evidence_ids"]),
                ";".join(relation_types),
                row["rationale"],
                row["source_reference"],
            ]
        )
    return [[_tsv_clean(cell) for cell in row] for row in rows]


def write_evidence_files(evidence_dir: Path, mapping: dict[str, Any], validation: dict[str, Any]) -> None:
    """Write the machine-readable mapping and validation artifacts only."""
    evidence_dir.mkdir(parents=True, exist_ok=True)
    (evidence_dir / "stage-mapping.json").write_text(
        json.dumps(mapping, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    lines = ["\t".join(row) for row in _mapping_tsv_rows(mapping)]
    (evidence_dir / "stage-mapping.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (evidence_dir / "validation-report.json").write_text(
        json.dumps(validation, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _summary(mapping: dict[str, Any], validation: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": mapping.get("schema"),
        "counts": mapping.get("counts"),
        "stage_counts": mapping.get("stage_counts"),
        "mapping_conflict_count": validation.get("mapping_conflict_count"),
        "related_stage_difference_count": validation.get("related_stage_difference_count"),
        "all_checks_passed": validation.get("all_checks_passed"),
        "check_count": validation.get("check_count"),
        "passed_check_count": validation.get("passed_check_count"),
        "failed_check_names": validation.get("failed_check_names"),
        "baseline": {
            "sha256": validation.get("baseline", {}).get("observed_sha256"),
            "entry_count": validation.get("baseline", {}).get("entry_count"),
            "verified_entries": validation.get("baseline", {}).get("verified_entries"),
            "all_verified": validation.get("baseline", {}).get("all_verified"),
        },
        "source_inputs": validation.get("source_inputs"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-evidence", action="store_true", help="write stage-mapping.json/tsv and validation-report.json")
    parser.add_argument("--evidence-dir", default=DEFAULT_EVIDENCE_DIR_REL, help="repository-relative output directory")
    parser.add_argument("--generated-at-utc", default=None, help="optional fixed UTC timestamp")
    args = parser.parse_args(argv)
    mapping = build_stage_mapping(generated_at_utc=args.generated_at_utc)
    validation = validate_stage_mapping(mapping)
    if args.write_evidence:
        evidence_dir = Path(args.evidence_dir)
        if not evidence_dir.is_absolute():
            evidence_dir = ROOT / evidence_dir
        write_evidence_files(evidence_dir, mapping, validation)
    print(json.dumps(_summary(mapping, validation), indent=2, sort_keys=True))
    return 0 if validation.get("all_checks_passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
