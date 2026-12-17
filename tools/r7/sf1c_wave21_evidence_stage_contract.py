#!/usr/bin/env python3
"""Wave 21 SF-1C evidence-stage classification and pre-approval G6 verifier.

This module is static, read-only evidence infrastructure.  It classifies the
Wave 18 open findings / Wave 19 closure-criteria evidence entries by the stage
at which they can be obtained, and it exposes a MAIN-callable verifier for the
pre-approval subset of the Wave 20 G6 external-evidence contract.

The Wave 20 manifest, record, and semantic rules are reused unchanged.  The
only difference is the finding partition: WORKER-REQUEST-001 and
PRODUCT-INTEGRATION-001 are deferred from the pre-approval G6 gate because
their evidence requires request-generation or request-approval/post-execution
artifacts.  A present manifest that offers either deferred finding is rejected.

No scorer, native extension, worker, docking engine, CASF evaluation, or
molecular calculation is executed.  Synthetic fixtures exist only under
temporary directories and never establish authority or scientific validity.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.r7 import sf1c_wave20_g6_evidence_contract as g6

ROOT = Path(__file__).resolve().parents[2]

SCHEMA = "r7-sf1c-wave21-evidence-stage-contract/1.0.0"
SCHEMA_VERSION = "1.0.0"
VALIDATION_SCHEMA = "r7-sf1c-wave21-evidence-stage-contract-validation/1.0.0"
CONTRACT_VERSION = g6.CONTRACT_VERSION
MANIFEST_SCHEMA = g6.MANIFEST_SCHEMA
RECORD_SCHEMA = g6.RECORD_SCHEMA
RECORD_CONTRACT = g6.RECORD_CONTRACT
REAL_EVIDENCE_SCOPE = g6.REAL_EVIDENCE_SCOPE
SYNTHETIC_EVIDENCE_SCOPE = g6.SYNTHETIC_EVIDENCE_SCOPE
REQUIRED_PHASE = "PRE_APPROVAL"
VALID_VERIFICATION_PHASES = ("PRE_APPROVAL", "POST_EXECUTION")

WAVE18_REPORT_REL = "r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json"
WAVE19_CLOSURE_CRITERIA_REL = (
    "r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json"
)
WAVE20_G6_CONTRACT_REL = "tools/r7/sf1c_wave20_g6_evidence_contract.py"
WAVE21_BASELINE_REL = "r7-evidence/r7-wave21-baseline/FILE-SHA.tsv"
DEFAULT_EVIDENCE_DIR_REL = "r7-evidence/r7-wave21-agent-a-evidence-stages"
REAL_MANIFEST_REL = "r7-evidence/r7-sf1c-wave21-external-evidence/manifest.json"

WAVE18_REPORT_PATH = ROOT / WAVE18_REPORT_REL
WAVE19_CLOSURE_CRITERIA_PATH = ROOT / WAVE19_CLOSURE_CRITERIA_REL
WAVE20_G6_CONTRACT_PATH = ROOT / WAVE20_G6_CONTRACT_REL
WAVE21_BASELINE_PATH = ROOT / WAVE21_BASELINE_REL
DEFAULT_EVIDENCE_DIR = ROOT / DEFAULT_EVIDENCE_DIR_REL
REAL_MANIFEST_PATH = ROOT / REAL_MANIFEST_REL

WAVE18_REPORT_SHA256 = (
    "28a0a1b12c49128d724a6b6c466749ca6fddb8dc68919576d0bd108eba92a1c6"
)
WAVE19_CLOSURE_CRITERIA_SHA256 = (
    "ee7868e25408c5bf39eb3288dac8ff58b3cc27930910b290b4591a989a5793db"
)
WAVE20_G6_CONTRACT_SHA256 = (
    "654aff32957fe088999f917e7d5fb2dd8476652e3378c2b8ad0ad1df6b06c29c"
)
WAVE21_BASELINE_SHA256 = (
    "14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd"
)
WAVE21_BASELINE_ENTRY_COUNT = 511

EXPECTED_OPEN_FINDING_IDS = (
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
    "WORKER-REQUEST-001",
    "PRODUCT-INTEGRATION-001",
)
EXPECTED_KINDS = {
    "CTX-SCHEMA-001": "BLOCKER",
    "PROPOSAL-IDENTITY-001": "BLOCKER",
    "LIGAND-TOPOLOGY-001": "BLOCKER",
    "LIGAND-CHARGE-001": "BLOCKER",
    "CANDIDATE-POSE-001": "BLOCKER",
    "CANDIDATE-INGESTION-001": "BLOCKER",
    "SCORER-IDENTITY-001": "BLOCKER",
    "WORKER-REQUEST-001": "BLOCKER",
    "PRODUCT-INTEGRATION-001": "GAP",
}
EXPECTED_REQUIRED_CLASSES: dict[str, tuple[str, ...]] = {
    "CTX-SCHEMA-001": (
        "RUNTIME_REQUIRED",
        "AUTHORITY_REQUIRED",
        "SCIENTIFIC_REQUIRED",
    ),
    "PROPOSAL-IDENTITY-001": ("RUNTIME_REQUIRED",),
    "LIGAND-TOPOLOGY-001": ("RUNTIME_REQUIRED",),
    "LIGAND-CHARGE-001": ("RUNTIME_REQUIRED", "SCIENTIFIC_REQUIRED"),
    "CANDIDATE-POSE-001": ("RUNTIME_REQUIRED",),
    "CANDIDATE-INGESTION-001": ("RUNTIME_REQUIRED", "AUTHORITY_REQUIRED"),
    "SCORER-IDENTITY-001": ("RUNTIME_REQUIRED", "AUTHORITY_REQUIRED"),
    "WORKER-REQUEST-001": ("RUNTIME_REQUIRED", "AUTHORITY_REQUIRED"),
    "PRODUCT-INTEGRATION-001": ("RUNTIME_REQUIRED", "AUTHORITY_REQUIRED"),
}

STAGES = (
    "PRE_APPROVAL",
    "REQUEST_GENERATION",
    "POST_REQUEST_APPROVAL",
    "POST_EXECUTION",
)
STAGE_ORDER = {stage: index for index, stage in enumerate(STAGES)}

STAGE_DEFINITIONS = {
    "PRE_APPROVAL": (
        "Evidence or approval that can be obtained independently before any SF1C "
        "request approval; acquiring it does not require an issued execution "
        "request or the request approval itself."
    ),
    "REQUEST_GENERATION": (
        "Evidence produced as part of request generation; the artifact does not "
        "exist before the request is generated."
    ),
    "POST_REQUEST_APPROVAL": (
        "Evidence obtainable only after explicit request approval binds the "
        "scope/operation; the request approval (or an approval bound to it) is "
        "a prerequisite."
    ),
    "POST_EXECUTION": (
        "Evidence obtainable only after an authorized execution: run receipts, "
        "actual outputs, and post-run audits."
    ),
}

# The only findings deferred from pre-approval G6.  WORKER-REQUEST-001 needs a
# generated worker-request body and the approval that binds constructing it;
# PRODUCT-INTEGRATION-001 needs the integration/execution authorization and an
# authorized run.  Deferral is not closure.
DEFERRED_FINDING_IDS = (
    "WORKER-REQUEST-001",
    "PRODUCT-INTEGRATION-001",
)
PRE_APPROVAL_FINDING_IDS = tuple(
    fid for fid in EXPECTED_OPEN_FINDING_IDS if fid not in DEFERRED_FINDING_IDS
)

# Evidence entry stages.  Every finding has one entry per required evidence
# class from Wave 19 closure criteria.  The 8 blockers / 14 requirements scope
# contains 12 PRE_APPROVAL entries, 1 REQUEST_GENERATION entry and
# 1 POST_REQUEST_APPROVAL entry.  The product gap is outside that 8/14 scope:
# its RUNTIME entry is POST_EXECUTION and its AUTHORITY entry is
# POST_REQUEST_APPROVAL (the 9-finding / 16-entry scope).
_STAGE_OVERRIDES: dict[tuple[str, str], str] = {
    ("WORKER-REQUEST-001", "RUNTIME_REQUIRED"): "REQUEST_GENERATION",
    ("WORKER-REQUEST-001", "AUTHORITY_REQUIRED"): "POST_REQUEST_APPROVAL",
    ("PRODUCT-INTEGRATION-001", "RUNTIME_REQUIRED"): "POST_EXECUTION",
    ("PRODUCT-INTEGRATION-001", "AUTHORITY_REQUIRED"): "POST_REQUEST_APPROVAL",
}


def _stage_for(finding_id: str, evidence_class: str) -> str:
    return _STAGE_OVERRIDES.get((finding_id, evidence_class), "PRE_APPROVAL")


STAGE_BY_EVIDENCE_ID = {
    f"{finding_id}::{evidence_class}": _stage_for(finding_id, evidence_class)
    for finding_id in EXPECTED_OPEN_FINDING_IDS
    for evidence_class in EXPECTED_REQUIRED_CLASSES[finding_id]
}
PRE_APPROVAL_EVIDENCE_IDS = tuple(
    evidence_id
    for evidence_id, stage in STAGE_BY_EVIDENCE_ID.items()
    if stage == "PRE_APPROVAL"
)
DEFERRED_EVIDENCE_IDS = tuple(
    evidence_id
    for evidence_id, stage in STAGE_BY_EVIDENCE_ID.items()
    if stage != "PRE_APPROVAL"
)

_RATIONALES = {
    (
        "WORKER-REQUEST-001",
        "RUNTIME_REQUIRED",
    ): (
        "REQUEST_GENERATION: Wave 19 required_evidence[1] defines the persisted "
        "complete product worker-request body materialized from real upstream "
        "objects under contract r7-sf1-native-scorer-worker-request/1.0.0.  The "
        "worker-request body is the request-generation artifact; it cannot be "
        "obtained before the request is generated.  This stage does not authorize "
        "worker/scorer invocation and does not close WORKER-REQUEST-001."
    ),
    (
        "WORKER-REQUEST-001",
        "AUTHORITY_REQUIRED",
    ): (
        "POST_REQUEST_APPROVAL: Wave 19 required_evidence[0] and "
        "required_approval_scope[0] require explicit authority approval for "
        "constructing/storing the product worker-request body.  Treating that "
        "approval as pre-approval evidence would require the request-generation "
        "approval before it exists (circular dependency).  It is separated here, "
        "not closed, and not treated as PASS."
    ),
    (
        "PRODUCT-INTEGRATION-001",
        "RUNTIME_REQUIRED",
    ): (
        "POST_EXECUTION: Wave 19 required_evidence[1]-[2] require an authorized-"
        "integration run receipt/ledger and a persisted ProductBridgeResult with "
        "required child artifacts.  Those artifacts can exist only after an "
        "authorized execution; this gap remains open."
    ),
    (
        "PRODUCT-INTEGRATION-001",
        "AUTHORITY_REQUIRED",
    ): (
        "POST_REQUEST_APPROVAL: Wave 19 required_evidence[0] and "
        "required_approval_scope[0] require explicit, recorded SF1C product-"
        "integration and execution authorization.  That authorization is itself a "
        "request-approval artifact and cannot be a prerequisite for its own "
        "pre-approval approval; the gap remains open."
    ),
}

_PRE_APPROVAL_RATIONALE = (
    "PRE_APPROVAL: The cited Wave 19 required_approval_scope entries authorize "
    "product-context/use, scorer identity or scientific acceptance, preparation, "
    "storage or bridge materialization for a declared scope; none is the SF1C "
    "request approval.  The closure criteria therefore do not make issuance of "
    "the request approval a prerequisite for this evidence.  This classification "
    "remains a requirement-stage statement only: the evidence is absent and the "
    "finding stays OPEN."
)

VERIFICATION_LEVELS = {
    "HASH_VERIFIED": (
        "The referenced file bytes match a caller-supplied SHA-256 in the "
        "manifest.  Hash agreement alone is not issuer authentication."
    ),
    "SEMANTIC_VERIFIED": (
        "The manifest/record contract, required finding/class coverage, approval "
        "scope text, phase, validity, and binding structures satisfy the reused "
        "Wave 20 semantic rules.  Semantic validity is not proof that a record "
        "was issued by an authorized party."
    ),
    "AUTHORITY_VERIFIED": (
        "Not established by this module.  Authenticated issuer/authority evidence "
        "and acceptance of the exact scope are external inputs; schema and hash "
        "checks never promote a synthetic or unsigned record to authority."
    ),
    "SCIENTIFICALLY_VALIDATED": (
        "Not established by this module.  A responsible scientific decision for "
        "charge model/pocket and claim scope is an external input; no scoring, "
        "molecular computation, or scientific acceptance is performed here."
    ),
}

REQUIRED_BINDING_KEYS = tuple(g6.REQUIRED_BINDING_KEYS)

# Deliberately synthetic Wave 21 binding.  Never use as a product identity,
# target, or approval.
SYNTHETIC_TEST_EXPECTED_BINDING = {
    "target_id": "SYNTHETIC_W21_TARGET_ONLY",
    "candidate_ids": [
        "SYNTHETIC_W21_CANDIDATE_1",
        "SYNTHETIC_W21_CANDIDATE_2",
        "SYNTHETIC_W21_CANDIDATE_3",
        "SYNTHETIC_W21_CANDIDATE_4",
    ],
    "input_identity": {
        "synthetic_fixture_only": True,
        "wave": 21,
        "note": "not a real product input identity or approval",
    },
}

NO_EXECUTION_STATEMENT = (
    "Wave 21 Agent A evidence-stage work is a read-only/static contract and "
    "synthetic-only validation.  It performs no scorer, native-extension, "
    "worker, docking, CASF, molecular, or evaluator execution; no SF1C request "
    "approval is issued and no execution authorization is created."
)


class StageContractInputError(ValueError):
    """Raised when pinned Wave 18/Wave 19 inputs do not match this contract."""


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _canonical_sha256(value: Any) -> str:
    return _sha256_bytes(_canonical_bytes(value))


def _read_tsv_count(path: Path) -> int:
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return max(0, len(lines) - 1)


def verify_baseline_entries(
    path: Path = WAVE21_BASELINE_PATH,
) -> dict[str, Any]:
    """Verify every Wave 21 baseline entry against the current tree."""
    lines = [
        line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    header = lines[0].split("\t") if lines else []
    mismatches: list[dict[str, Any]] = []
    checked = 0
    for line in lines[1:]:
        fields = line.split("\t")
        if len(fields) != 3:
            mismatches.append(
                {"path": None, "kind": "malformed_line", "line": line[:300]}
            )
            continue
        expected_sha, expected_size, rel = fields
        checked += 1
        target = ROOT / rel
        if not target.is_file():
            mismatches.append(
                {
                    "path": rel,
                    "kind": "missing",
                    "expected_sha256": expected_sha,
                    "expected_bytes": expected_size,
                }
            )
            continue
        data = target.read_bytes()
        observed_sha = _sha256_bytes(data)
        if observed_sha != expected_sha or len(data) != int(expected_size):
            mismatches.append(
                {
                    "path": rel,
                    "kind": "changed",
                    "expected_sha256": expected_sha,
                    "observed_sha256": observed_sha,
                    "expected_bytes": expected_size,
                    "observed_bytes": len(data),
                }
            )
    return {
        "path": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
        "header": header,
        "entry_count": checked,
        "all_match": not mismatches and checked == WAVE21_BASELINE_ENTRY_COUNT,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:20],
    }


def _string_list(value: Any, label: str, errors: list[str]) -> list[str]:
    if not isinstance(value, list):
        errors.append(f"{label}_not_list")
        return []
    result: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item:
            errors.append(f"{label}_entry_not_nonempty_string:{index}")
            continue
        result.append(item)
    return result


def _validate_inputs(
    data_contract: Mapping[str, Any],
    closure_criteria: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    errors: list[str] = []
    if not isinstance(data_contract, Mapping):
        errors.append("data_contract_not_mapping")
        data_contract = {}
    if not isinstance(closure_criteria, Mapping):
        errors.append("closure_criteria_not_mapping")
        closure_criteria = {}
    raw_items = closure_criteria.get("items")
    if not isinstance(raw_items, list):
        errors.append("closure_criteria_items_not_list")
        raw_items = []
    if len(raw_items) != len(EXPECTED_OPEN_FINDING_IDS):
        errors.append(
            "closure_criteria_item_count_mismatch:"
            f"{len(raw_items)}!={len(EXPECTED_OPEN_FINDING_IDS)}"
        )
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_items):
        if not isinstance(raw, Mapping):
            errors.append(f"closure_item_not_mapping:{index}")
            continue
        finding_id = raw.get("finding_id")
        if not isinstance(finding_id, str) or not finding_id:
            errors.append(f"closure_item_finding_id_invalid:{index}")
            continue
        if finding_id in seen:
            errors.append(f"duplicate_closure_finding_id:{finding_id}")
            continue
        seen.add(finding_id)
        if finding_id not in EXPECTED_OPEN_FINDING_IDS:
            errors.append(f"unexpected_closure_finding_id:{finding_id}")
            continue
        if raw.get("kind") != EXPECTED_KINDS[finding_id]:
            errors.append(f"closure_kind_mismatch:{finding_id}")
        if raw.get("status") != "OPEN":
            errors.append(f"closure_status_not_open:{finding_id}")
        raw_classes = raw.get("required_classes")
        classes = _string_list(raw_classes, f"required_classes[{finding_id}]", errors)
        if raw_classes is not None and tuple(classes) != EXPECTED_REQUIRED_CLASSES[finding_id]:
            errors.append(f"required_classes_mismatch:{finding_id}")
        if raw_classes is None:
            errors.append(f"required_classes_missing:{finding_id}")
        for field in (
            "required_evidence",
            "required_approval_scope",
            "closure_criteria",
            "approval_boundaries",
        ):
            _string_list(raw.get(field), f"{field}[{finding_id}]", errors)
        if not isinstance(raw.get("remaining_gap"), str) or not raw.get("remaining_gap"):
            errors.append(f"remaining_gap_missing:{finding_id}")
        items.append(dict(raw))

    missing = sorted(set(EXPECTED_OPEN_FINDING_IDS) - seen)
    if missing:
        errors.append("closure_criteria_missing_findings:" + ",".join(missing))

    classification = data_contract.get("classification")
    if isinstance(classification, Mapping):
        open_ids = classification.get("open_finding_ids")
        if isinstance(open_ids, list) and set(open_ids) != set(EXPECTED_OPEN_FINDING_IDS):
            errors.append("wave18_open_finding_ids_mismatch")
        finding_classes = classification.get("finding_classes")
        if isinstance(finding_classes, Mapping):
            for finding_id in EXPECTED_OPEN_FINDING_IDS:
                entry = finding_classes.get(finding_id)
                if isinstance(entry, Mapping):
                    classes = entry.get("required_classes")
                    if isinstance(classes, list) and tuple(classes) != (
                        EXPECTED_REQUIRED_CLASSES[finding_id]
                    ):
                        errors.append(f"wave18_required_classes_mismatch:{finding_id}")
    elif classification is not None:
        errors.append("wave18_classification_not_mapping")

    findings = data_contract.get("findings")
    if isinstance(findings, Mapping):
        missing_findings = sorted(set(EXPECTED_OPEN_FINDING_IDS) - set(findings))
        if missing_findings:
            errors.append(
                "wave18_findings_missing:" + ",".join(missing_findings)
            )
    elif isinstance(findings, list):
        found_ids = {
            item.get("id")
            for item in findings
            if isinstance(item, Mapping) and isinstance(item.get("id"), str)
        }
        missing_findings = sorted(set(EXPECTED_OPEN_FINDING_IDS) - found_ids)
        if missing_findings:
            errors.append(
                "wave18_findings_missing:" + ",".join(missing_findings)
            )
    elif findings is not None:
        errors.append("wave18_findings_not_mapping_or_list")

    if errors:
        raise StageContractInputError("; ".join(errors))
    items.sort(key=lambda item: EXPECTED_OPEN_FINDING_IDS.index(item["finding_id"]))
    return items, errors


def _source_binding(
    data_contract: Mapping[str, Any], closure_criteria: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "wave18_data_contract": {
            "path": WAVE18_REPORT_REL,
            "pinned_sha256": WAVE18_REPORT_SHA256,
            "observed_repo_sha256": _sha256_file(WAVE18_REPORT_PATH),
            "matches_pinned": _sha256_file(WAVE18_REPORT_PATH)
            == WAVE18_REPORT_SHA256,
            "caller_mapping_sha256": _canonical_sha256(data_contract),
        },
        "wave19_closure_criteria": {
            "path": WAVE19_CLOSURE_CRITERIA_REL,
            "pinned_sha256": WAVE19_CLOSURE_CRITERIA_SHA256,
            "observed_repo_sha256": _sha256_file(WAVE19_CLOSURE_CRITERIA_PATH),
            "matches_pinned": _sha256_file(WAVE19_CLOSURE_CRITERIA_PATH)
            == WAVE19_CLOSURE_CRITERIA_SHA256,
            "caller_mapping_sha256": _canonical_sha256(closure_criteria),
        },
        "wave20_g6_contract": {
            "path": WAVE20_G6_CONTRACT_REL,
            "pinned_sha256": WAVE20_G6_CONTRACT_SHA256,
            "observed_repo_sha256": _sha256_file(WAVE20_G6_CONTRACT_PATH),
            "matches_pinned": _sha256_file(WAVE20_G6_CONTRACT_PATH)
            == WAVE20_G6_CONTRACT_SHA256,
            "manifest_schema": MANIFEST_SCHEMA,
            "record_schema": RECORD_SCHEMA,
            "record_contract": RECORD_CONTRACT,
            "contract_version": CONTRACT_VERSION,
        },
        "wave21_baseline": {
            "path": WAVE21_BASELINE_REL,
            "sha256": _sha256_file(WAVE21_BASELINE_PATH),
            "pinned_sha256": WAVE21_BASELINE_SHA256,
            "matches_pinned": _sha256_file(WAVE21_BASELINE_PATH)
            == WAVE21_BASELINE_SHA256,
            "entry_count": _read_tsv_count(WAVE21_BASELINE_PATH),
            "pinned_entry_count": WAVE21_BASELINE_ENTRY_COUNT,
        },
    }


def _stage_counts(stages: Sequence[str]) -> dict[str, int]:
    counts = {stage: 0 for stage in STAGES}
    for stage in stages:
        counts[stage] = counts.get(stage, 0) + 1
    return counts


def _finding_stage(classes: Sequence[str], finding_id: str) -> str:
    return max(
        (_stage_for(finding_id, evidence_class) for evidence_class in classes),
        key=lambda stage: STAGE_ORDER[stage],
    )


def _rationale(finding_id: str, evidence_class: str) -> str:
    return _RATIONALES.get(
        (finding_id, evidence_class), _PRE_APPROVAL_RATIONALE
    )


def build_stage_classification(
    data_contract: Mapping[str, Any],
    closure_criteria: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the deterministic stage classification report.

    The report classifies each Wave 19 evidence-class requirement for every
    open finding.  It never closes a finding and never claims that deferred or
    post-stage evidence is PASS/CLOSED.
    """
    items, _ = _validate_inputs(data_contract, closure_criteria)
    findings_payload: list[dict[str, Any]] = []
    evidence_payload: list[dict[str, Any]] = []

    for item in items:
        finding_id = item["finding_id"]
        classes = tuple(item["required_classes"])
        finding_evidence: list[dict[str, Any]] = []
        for evidence_class in classes:
            evidence_id = f"{finding_id}::{evidence_class}"
            stage = _stage_for(finding_id, evidence_class)
            entry = {
                "evidence_id": evidence_id,
                "finding_id": finding_id,
                "kind": item["kind"],
                "evidence_class": evidence_class,
                "stage": stage,
                "pre_approval_g6_required": stage == "PRE_APPROVAL",
                "pre_approval_g6_status": (
                    "REQUIRED_PRE_APPROVAL_G6"
                    if stage == "PRE_APPROVAL"
                    else "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6"
                ),
                "deferred_for_pre_approval_g6": stage != "PRE_APPROVAL",
                "reported_as_pass": False,
                "reported_as_closed": False,
                "rationale": _rationale(finding_id, evidence_class),
            }
            evidence_payload.append(entry)
            finding_evidence.append(entry)

        pre_required_all = all(
            entry["pre_approval_g6_required"] for entry in finding_evidence
        )
        finding_report = {
            "finding_id": finding_id,
            "kind": item["kind"],
            "closure_status": item["status"],
            "status": "OPEN_UNCHANGED",
            "primary_class": item.get("primary_class"),
            "required_classes": list(classes),
            "evidence_count": len(classes),
            "stage_counts": _stage_counts(
                [entry["stage"] for entry in finding_evidence]
            ),
            "stages_by_class": {
                entry["evidence_class"]: entry["stage"]
                for entry in finding_evidence
            },
            "finding_stage": _finding_stage(classes, finding_id),
            "pre_approval_g6_required": pre_required_all,
            "pre_approval_g6_evidence_ids": [
                entry["evidence_id"]
                for entry in finding_evidence
                if entry["pre_approval_g6_required"]
            ],
            "deferred_evidence_ids": [
                entry["evidence_id"]
                for entry in finding_evidence
                if not entry["pre_approval_g6_required"]
            ],
            "pre_approval_g6_status": (
                "REQUIRED_PRE_APPROVAL_G6"
                if pre_required_all
                else "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6"
            ),
            "closure_claimed": False,
            "source_citations": {
                "source": WAVE19_CLOSURE_CRITERIA_REL,
                "sha256": WAVE19_CLOSURE_CRITERIA_SHA256,
                "finding_id": finding_id,
                "required_evidence": list(item["required_evidence"]),
                "required_approval_scope": list(item["required_approval_scope"]),
                "closure_criteria": list(item["closure_criteria"]),
                "approval_boundaries": list(item["approval_boundaries"]),
                "remaining_gap": item["remaining_gap"],
            },
        }
        findings_payload.append(finding_report)

    blocker_findings = [
        item for item in findings_payload if item["kind"] == "BLOCKER"
    ]
    blocker_evidence = [
        entry for entry in evidence_payload if entry["kind"] == "BLOCKER"
    ]
    gap_findings = [item for item in findings_payload if item["kind"] == "GAP"]

    report: dict[str, Any] = {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "generated_by": "tools/r7/sf1c_wave21_evidence_stage_contract.py",
        "mode": "READ_ONLY_SYNTHETIC_STATIC",
        "evidence_scope": "STATIC_ANALYSIS_ONLY",
        "purpose": (
            "Classify the Wave 19 closure-evidence requirements for the 8 open "
            "Wave 18 blockers / 14 requirements (plus the product gap) by the "
            "lifecycle stage at which the evidence can be obtained, and define "
            "the pre-approval-only G6 subset.  No finding is closed."
        ),
        "task_reference": "Wave 21 Agent A data contract — evidence stages",
        "no_execution_statement": NO_EXECUTION_STATEMENT,
        "source_inputs": _source_binding(data_contract, closure_criteria),
        "stage_definitions": dict(STAGE_DEFINITIONS),
        "scope_summary": {
            "eight_blockers_fourteen_requirements": {
                "finding_count": len(blocker_findings),
                "finding_ids": [
                    finding["finding_id"] for finding in blocker_findings
                ],
                "evidence_count": len(blocker_evidence),
                "stage_counts": _stage_counts(
                    [entry["stage"] for entry in blocker_evidence]
                ),
                "finding_stage_counts": _stage_counts(
                    [finding["finding_stage"] for finding in blocker_findings]
                ),
                "pre_approval_g6_required_evidence_ids": [
                    entry["evidence_id"]
                    for entry in blocker_evidence
                    if entry["pre_approval_g6_required"]
                ],
                "deferred_evidence_ids": [
                    entry["evidence_id"]
                    for entry in blocker_evidence
                    if not entry["pre_approval_g6_required"]
                ],
            },
            "full_nine_finding_scope": {
                "finding_count": len(findings_payload),
                "evidence_count": len(evidence_payload),
                "stage_counts": _stage_counts(
                    [entry["stage"] for entry in evidence_payload]
                ),
                "finding_stage_counts": _stage_counts(
                    [finding["finding_stage"] for finding in findings_payload]
                ),
                "gap_finding_ids": [
                    finding["finding_id"] for finding in gap_findings
                ],
            },
        },
        "findings": findings_payload,
        "evidence_items": evidence_payload,
        "pre_approval_g6": {
            "pre_approval_only": True,
            "required_finding_ids": list(PRE_APPROVAL_FINDING_IDS),
            "required_evidence_ids": list(PRE_APPROVAL_EVIDENCE_IDS),
            "required_evidence_count": len(PRE_APPROVAL_EVIDENCE_IDS),
            "required_finding_count": len(PRE_APPROVAL_FINDING_IDS),
            "deferred_finding_ids": list(DEFERRED_FINDING_IDS),
            "deferred_evidence_ids": list(DEFERRED_EVIDENCE_IDS),
            "deferred_evidence_count": len(DEFERRED_EVIDENCE_IDS),
            "deferred_evidence_status": "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6",
            "never_report_deferred_as_pass_or_closed": True,
            "manifest_schema": MANIFEST_SCHEMA,
            "record_schema": RECORD_SCHEMA,
            "record_contract": RECORD_CONTRACT,
            "contract_version": CONTRACT_VERSION,
            "real_manifest_rel": REAL_MANIFEST_REL,
            "required_binding_keys": list(REQUIRED_BINDING_KEYS),
            "verification_levels": dict(VERIFICATION_LEVELS),
        },
        "closure_decision": {
            "closures_performed": False,
            "closed_finding_ids": [],
            "remaining_open_finding_ids": list(EXPECTED_OPEN_FINDING_IDS),
            "remaining_blocker_count": len(blocker_findings),
            "remaining_gap_count": len(gap_findings),
            "note": (
                "Stage classification is not closure.  The 8 open blockers and "
                "1 open gap remain open; evidence not obtainable in a stage is "
                "not reported PASS or CLOSED."
            ),
        },
        "all_items_open": True,
        "item_count": len(findings_payload),
        "blocker_count": len(blocker_findings),
        "gap_count": len(gap_findings),
        "summary": {
            "eight_blockers_stage_counts": _stage_counts(
                [entry["stage"] for entry in blocker_evidence]
            ),
            "pre_approval_g6_finding_count": len(PRE_APPROVAL_FINDING_IDS),
            "pre_approval_g6_evidence_count": len(PRE_APPROVAL_EVIDENCE_IDS),
            "deferred_finding_count": len(DEFERRED_FINDING_IDS),
            "deferred_evidence_count": len(DEFERRED_EVIDENCE_IDS),
            "closures_claimed": False,
        },
    }
    return report


def stage_classification_lookup(
    report: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return the stage lookup from a report, or from pinned inputs if omitted."""
    if report is None:
        data_contract, closure_criteria = load_pinned_inputs()
        report = build_stage_classification(data_contract, closure_criteria)
    if not isinstance(report, Mapping):
        raise StageContractInputError("stage report is not a mapping")
    evidence_items = report.get("evidence_items")
    findings = report.get("findings")
    if not isinstance(evidence_items, list) or not isinstance(findings, list):
        raise StageContractInputError("stage report lacks evidence_items/findings")
    lookup = {
        "schema": report.get("schema"),
        "pre_approval_evidence_ids": [
            item["evidence_id"]
            for item in evidence_items
            if isinstance(item, Mapping)
            and item.get("pre_approval_g6_required") is True
        ],
        "pre_approval_finding_ids": [
            item["finding_id"]
            for item in findings
            if isinstance(item, Mapping)
            and item.get("pre_approval_g6_required") is True
        ],
        "deferred_evidence_ids": [
            item["evidence_id"]
            for item in evidence_items
            if isinstance(item, Mapping)
            and item.get("pre_approval_g6_required") is not True
        ],
        "deferred_finding_ids": [
            item["finding_id"]
            for item in findings
            if isinstance(item, Mapping)
            and item.get("pre_approval_g6_required") is not True
        ],
        "finding_stages": {
            item["finding_id"]: item.get("finding_stage")
            for item in findings
            if isinstance(item, Mapping)
        },
        "evidence_stages": {
            item["evidence_id"]: item.get("stage")
            for item in evidence_items
            if isinstance(item, Mapping)
        },
    }
    return lookup


def _deferred_items_from_report(report: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(report, Mapping):
        return []
    findings = report.get("findings")
    if not isinstance(findings, list):
        return []
    evidence_items = report.get("evidence_items")
    if not isinstance(evidence_items, list):
        evidence_items = []
    result: list[dict[str, Any]] = []
    for finding in findings:
        if not isinstance(finding, Mapping):
            continue
        if finding.get("pre_approval_g6_required") is True:
            continue
        finding_id = finding.get("finding_id")
        citations = finding.get("source_citations")
        if isinstance(citations, Mapping):
            reason = citations.get("remaining_gap")
            basis = citations.get("closure_criteria")
        else:
            reason = None
            basis = None
        result.append(
            {
                "finding_id": finding_id,
                "kind": finding.get("kind"),
                "primary_class": finding.get("primary_class"),
                "required_classes": list(finding.get("required_classes", [])),
                "required_approval_scope": (
                    list(citations.get("required_approval_scope", []))
                    if isinstance(citations, Mapping)
                    else []
                ),
                "reason": reason,
                "basis": basis,
                "stage_evidence": _stage_evidence_for_finding(
                    evidence_items, finding_id
                ),
                "pre_approval_g6_status": "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6",
                "deferred_for_pre_approval_g6": True,
                "reported_as_pass": False,
                "reported_as_closed": False,
            }
        )
    return result


def _stage_evidence_for_finding(
    evidence_items: Sequence[Mapping[str, Any]], finding_id: Any
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in evidence_items:
        if item.get("finding_id") != finding_id:
            continue
        result.append(
            {
                "evidence_id": item.get("evidence_id"),
                "evidence_class": item.get("evidence_class"),
                "stage": item.get("stage"),
                "pre_approval_g6_required": item.get("pre_approval_g6_required"),
                "pre_approval_g6_status": item.get("pre_approval_g6_status"),
                "deferred_for_pre_approval_g6": item.get(
                    "deferred_for_pre_approval_g6"
                ),
                "reported_as_pass": False,
                "reported_as_closed": False,
            }
        )
    return result


def _augment_stage_result(
    report: Mapping[str, Any] | None,
    result: Mapping[str, Any],
) -> dict[str, Any]:
    """Attach the stage contract's stable result fields without promoting claims."""
    augmented = dict(result)
    if isinstance(report, Mapping):
        lookup = stage_classification_lookup(report)
        augmented.setdefault("finding_stages", lookup["finding_stages"])
        augmented.setdefault("evidence_stages", lookup["evidence_stages"])
        augmented.setdefault("deferred_items", _deferred_items_from_report(report))
        augmented.setdefault("stage_classification", lookup)
    else:
        augmented.setdefault("finding_stages", {})
        augmented.setdefault("evidence_stages", {})
        augmented.setdefault("deferred_items", [])
        augmented.setdefault("stage_classification", None)
    augmented["finding_stage"] = "PRE_APPROVAL"
    augmented["pre_approval_g6_required"] = True
    augmented["required_finding_ids"] = list(PRE_APPROVAL_FINDING_IDS)
    augmented["required_evidence_ids"] = list(PRE_APPROVAL_EVIDENCE_IDS)
    augmented["deferred_finding_ids"] = list(DEFERRED_FINDING_IDS)
    augmented["deferred_evidence_ids"] = list(DEFERRED_EVIDENCE_IDS)
    augmented["hash_verified"] = bool(augmented.get("hash_verified"))
    augmented["semantic_verified"] = bool(augmented.get("semantic_verified"))
    augmented["authority_verified"] = None
    augmented["scientifically_validated"] = None
    augmented["verification_levels"] = {
        "HASH_VERIFIED": augmented["hash_verified"],
        "SEMANTIC_VERIFIED": augmented["semantic_verified"],
        "AUTHORITY_VERIFIED": False,
        "SCIENTIFICALLY_VALIDATED": False,
    }
    augmented["verification_level_descriptions"] = dict(VERIFICATION_LEVELS)
    return augmented


def _fail_closed_result(
    report: Mapping[str, Any] | None,
    errors: Sequence[str],
    *,
    status: str = "EXTERNAL_EVIDENCE_STAGE_CONTRACT_INVALID",
) -> dict[str, Any]:
    result = {
        "met": False,
        "status": status,
        "hash_verified": False,
        "semantic_verified": False,
        "sha256": None,
        "evidence_scope": None,
        "items": [],
        "missing_items": [],
        "errors": list(errors),
        "checks": [],
        "required_finding_ids": list(PRE_APPROVAL_FINDING_IDS),
        "deferred_finding_ids": list(DEFERRED_FINDING_IDS),
        "deferred_items": _deferred_items_from_report(report),
    }
    return _augment_stage_result(report, result)


def _validate_caller_deferrals(
    raw: Any,
) -> tuple[list[str], list[str]]:
    """Accept only a subset of the canonical pre-approval deferrals."""
    if raw is None or raw == ():
        return [], []
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
        return [], ["deferred_finding_ids_not_sequence"]
    errors: list[str] = []
    supplied: list[str] = []
    for index, item in enumerate(raw):
        if not isinstance(item, str) or not item:
            errors.append(f"deferred_finding_id_invalid:{index}")
            continue
        if item in supplied:
            errors.append(f"deferred_finding_id_duplicate:{item}")
            continue
        supplied.append(item)
        if item not in DEFERRED_FINDING_IDS:
            errors.append(
                "deferred_finding_id_not_canonical_stage_deferral:" + item
            )
    return supplied, errors


def _enrich_deferred_items(
    result: Mapping[str, Any], report: Mapping[str, Any] | None
) -> list[dict[str, Any]]:
    raw_items = result.get("deferred_items")
    if not isinstance(raw_items, list):
        raw_items = []
    by_finding = {
        item.get("finding_id"): item
        for item in _deferred_items_from_report(report)
        if isinstance(item, Mapping)
    }
    enriched: list[dict[str, Any]] = []
    seen: set[Any] = set()
    for raw in raw_items:
        if not isinstance(raw, Mapping):
            continue
        item = dict(raw)
        finding_id = item.get("finding_id")
        seen.add(finding_id)
        canonical = by_finding.get(finding_id)
        if canonical is not None:
            item.setdefault("kind", canonical.get("kind"))
            item.setdefault("primary_class", canonical.get("primary_class"))
            item.setdefault("required_classes", canonical.get("required_classes"))
            item.setdefault(
                "required_approval_scope",
                canonical.get("required_approval_scope"),
            )
            item.setdefault("reason", canonical.get("reason"))
            item.setdefault("basis", canonical.get("basis"))
            item["stage_evidence"] = copy.deepcopy(
                canonical.get("stage_evidence", [])
            )
        item["pre_approval_g6_status"] = "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6"
        item["deferred_for_pre_approval_g6"] = True
        item["reported_as_pass"] = False
        item["reported_as_closed"] = False
        item.pop("status", None)
        enriched.append(item)
    for finding_id, canonical in by_finding.items():
        if finding_id not in seen:
            enriched.append(copy.deepcopy(canonical))
    return enriched


def _contains_deferred_finding(
    collection: Any,
    deferred_ids: set[str],
) -> bool:
    if not isinstance(collection, list):
        return False
    for item in collection:
        if isinstance(item, Mapping):
            if item.get("finding_id") in deferred_ids:
                return True
            evidence = item.get("evidence")
            if isinstance(evidence, list):
                for entry in evidence:
                    if isinstance(entry, Mapping):
                        if entry.get("finding_id") in deferred_ids:
                            return True
        elif isinstance(item, str):
            if any(finding_id in item for finding_id in deferred_ids):
                return True
    return False


def verify_external_evidence(
    evidence_root: Path,
    manifest_path: Path,
    *,
    data_contract: Mapping[str, Any],
    closure_criteria: Mapping[str, Any],
    expected_scope: str,
    expected_binding: Mapping[str, Any],
    now_utc: datetime | None = None,
    deferred_finding_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Verify only the pre-approval G6 subset with the Wave 20 rules.

    Canonical required findings are the 7 PRE_APPROVAL findings (12 evidence
    entries).  WORKER-REQUEST-001 and PRODUCT-INTEGRATION-001 are deferred and
    their evidence is rejected if offered for pre-approval.  A caller-supplied
    ``deferred_finding_ids`` may only name a subset of those two canonical
    deferrals; any other deferral fails closed.

    Missing manifest returns a structured ``MISSING_REAL_EXTERNAL_EVIDENCE``
    result.  Deferred items remain ``NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6`` and are
    never reported PASS or CLOSED.
    """
    report: Mapping[str, Any] | None
    try:
        report = build_stage_classification(data_contract, closure_criteria)
    except Exception as exc:
        return _fail_closed_result(
            None,
            [f"stage_contract_input_invalid:{type(exc).__name__}:{exc}"],
            status="EXTERNAL_EVIDENCE_STAGE_CONTRACT_INVALID",
        )

    supplied_deferred, deferral_errors = _validate_caller_deferrals(
        deferred_finding_ids
    )
    if deferral_errors:
        return _fail_closed_result(
            report,
            deferral_errors,
            status="EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH",
        )

    result = g6.verify_external_evidence(
        evidence_root,
        manifest_path,
        data_contract=dict(data_contract),
        closure_criteria=dict(closure_criteria),
        expected_scope=expected_scope,
        expected_binding=dict(expected_binding),
        now_utc=now_utc,
        deferred_finding_ids=list(DEFERRED_FINDING_IDS),
    )
    if not isinstance(result, Mapping):
        return _fail_closed_result(
            report,
            ["wave20_verifier_returned_non_mapping"],
            status="EXTERNAL_EVIDENCE_STAGE_CONTRACT_INVALID",
        )
    result = dict(result)

    # The Wave 20 rules must have selected exactly our canonical partition.
    required_ids = result.get("required_finding_ids")
    deferred_ids = result.get("deferred_finding_ids")
    partition_errors: list[str] = []
    if not isinstance(required_ids, list) or set(required_ids) != set(
        PRE_APPROVAL_FINDING_IDS
    ):
        partition_errors.append("required_finding_ids_do_not_match_pre_approval_stage")
    if not isinstance(deferred_ids, list) or sorted(deferred_ids) != sorted(
        DEFERRED_FINDING_IDS
    ):
        partition_errors.append("deferred_finding_ids_do_not_match_stage_contract")
    if _contains_deferred_finding(result.get("items"), set(DEFERRED_FINDING_IDS)):
        partition_errors.append("deferred_finding_present_in_pre_approval_items")
    if _contains_deferred_finding(
        result.get("missing_items"), set(DEFERRED_FINDING_IDS)
    ):
        partition_errors.append("deferred_finding_present_in_pre_approval_missing_items")

    if partition_errors:
        existing_errors = result.get("errors")
        if not isinstance(existing_errors, list):
            existing_errors = []
        result = _fail_closed_result(
            report,
            list(existing_errors) + partition_errors,
            status="EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH",
        )
    else:
        enriched = _enrich_deferred_items(result, report)
        result["deferred_items"] = enriched
        result["required_finding_ids"] = list(PRE_APPROVAL_FINDING_IDS)
        result["deferred_finding_ids"] = list(DEFERRED_FINDING_IDS)
        # Defensive: deferred evidence must never appear as PASS/CLOSED.
        for item in enriched:
            if item.get("pre_approval_g6_status") != (
                "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6"
            ):
                result["met"] = False
                result["status"] = "EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH"
                errors = result.get("errors")
                if not isinstance(errors, list):
                    errors = []
                errors.append("deferred_evidence_status_promoted")
                result["errors"] = errors

    return _augment_stage_result(report, result)


verify_pre_approval_external_evidence = verify_external_evidence


def build_synthetic_fixture(
    root: Path,
    *,
    data_contract: Mapping[str, Any],
    closure_criteria: Mapping[str, Any],
    expected_binding: Mapping[str, Any],
    now_utc: datetime,
    deferred_finding_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Create a synthetic, pre-approval-only fixture under caller's temp root.

    The fixture uses the reused Wave 20 record/manifest rules.  It is always
    synthetic and excludes the canonical deferred findings from the manifest;
    no execution approval or real evidence is created.
    """
    report = build_stage_classification(data_contract, closure_criteria)
    _, deferral_errors = _validate_caller_deferrals(deferred_finding_ids)
    if deferral_errors:
        raise StageContractInputError("; ".join(deferral_errors))
    if type(now_utc) is not datetime:
        raise StageContractInputError("now_utc must be a datetime")
    fixture = g6._build_synthetic_fixture(
        root,
        data_contract=data_contract,
        closure_criteria=closure_criteria,
        expected_binding=expected_binding,
        now=now_utc,
        deferred_finding_ids=list(DEFERRED_FINDING_IDS),
    )
    manifest = fixture.get("manifest")
    if not isinstance(manifest, Mapping):
        raise StageContractInputError("synthetic fixture has no manifest")
    manifest_items = manifest.get("items")
    if not isinstance(manifest_items, list):
        raise StageContractInputError("synthetic fixture manifest lacks items")
    finding_ids = {
        item.get("finding_id")
        for item in manifest_items
        if isinstance(item, Mapping)
    }
    if finding_ids != set(PRE_APPROVAL_FINDING_IDS):
        raise StageContractInputError(
            "synthetic fixture does not contain exactly the pre-approval findings"
        )
    fixture["stage_classification_finding_count"] = len(
        report["scope_summary"]["full_nine_finding_scope"]["finding_ids"]
        if "finding_ids" in report["scope_summary"]["full_nine_finding_scope"]
        else report["findings"]
    )
    fixture["deferred_finding_ids"] = list(DEFERRED_FINDING_IDS)
    fixture["pre_approval_g6_only"] = True
    fixture["synthetic_only"] = True
    return fixture


def load_pinned_inputs() -> tuple[dict[str, Any], dict[str, Any]]:
    """Load and hash-pin the Wave 18 report and Wave 19 closure criteria."""
    if not WAVE18_REPORT_PATH.is_file():
        raise StageContractInputError(f"missing pinned input: {WAVE18_REPORT_REL}")
    if not WAVE19_CLOSURE_CRITERIA_PATH.is_file():
        raise StageContractInputError(
            f"missing pinned input: {WAVE19_CLOSURE_CRITERIA_REL}"
        )
    report_sha = _sha256_file(WAVE18_REPORT_PATH)
    if report_sha != WAVE18_REPORT_SHA256:
        raise StageContractInputError(
            f"Wave 18 report hash mismatch: {report_sha}"
        )
    criteria_sha = _sha256_file(WAVE19_CLOSURE_CRITERIA_PATH)
    if criteria_sha != WAVE19_CLOSURE_CRITERIA_SHA256:
        raise StageContractInputError(
            f"Wave 19 closure criteria hash mismatch: {criteria_sha}"
        )
    data_contract = json.loads(WAVE18_REPORT_PATH.read_text(encoding="utf-8"))
    closure_criteria = json.loads(
        WAVE19_CLOSURE_CRITERIA_PATH.read_text(encoding="utf-8")
    )
    return data_contract, closure_criteria


def _check(name: str, passed: bool, detail: Any) -> dict[str, Any]:
    return {"name": name, "passed": bool(passed), "detail": detail}


def build_validation_report() -> dict[str, Any]:
    """Build the static, synthetic-only validation report for this module."""
    data_contract, closure_criteria = load_pinned_inputs()
    stage_report = build_stage_classification(data_contract, closure_criteria)
    lookup = stage_classification_lookup(stage_report)
    now = datetime(2026, 12, 16, 0, 0, 0, tzinfo=timezone.utc)
    blocking = stage_report["scope_summary"][
        "eight_blockers_fourteen_requirements"
    ]
    full = stage_report["scope_summary"]["full_nine_finding_scope"]

    baseline_sha = _sha256_file(WAVE21_BASELINE_PATH)
    baseline_count = _read_tsv_count(WAVE21_BASELINE_PATH)
    baseline_entries = verify_baseline_entries()
    source = _source_binding(data_contract, closure_criteria)

    real_manifest_present = REAL_MANIFEST_PATH.is_file()
    real_manifest_status = "NOT_PRESENT_AT_BUILD"
    real_manifest_met = None
    if real_manifest_present:
        real_result = verify_external_evidence(
            REAL_MANIFEST_PATH.parent,
            REAL_MANIFEST_PATH,
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_scope=REAL_EVIDENCE_SCOPE,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now_utc=now,
        )
        real_manifest_status = real_result.get("status")
        real_manifest_met = real_result.get("met")

    checks: list[dict[str, Any]] = []
    checks.append(
        _check(
            "wave18_report_hash_matches_pinned",
            source["wave18_data_contract"]["matches_pinned"],
            source["wave18_data_contract"]["observed_repo_sha256"],
        )
    )
    checks.append(
        _check(
            "wave19_closure_criteria_hash_matches_pinned",
            source["wave19_closure_criteria"]["matches_pinned"],
            source["wave19_closure_criteria"]["observed_repo_sha256"],
        )
    )
    checks.append(
        _check(
            "wave20_g6_contract_hash_matches_pinned",
            source["wave20_g6_contract"]["matches_pinned"],
            source["wave20_g6_contract"]["observed_repo_sha256"],
        )
    )
    checks.append(
        _check(
            "wave21_baseline_hash_matches_pinned",
            baseline_sha == WAVE21_BASELINE_SHA256,
            baseline_sha,
        )
    )
    checks.append(
        _check(
            "wave21_baseline_entry_count",
            baseline_count == WAVE21_BASELINE_ENTRY_COUNT,
            baseline_count,
        )
    )
    checks.append(
        _check(
            "wave21_baseline_entries_match_current_tree",
            baseline_entries["all_match"] is True,
            {
                "entry_count": baseline_entries["entry_count"],
                "all_match": baseline_entries["all_match"],
                "mismatch_count": baseline_entries["mismatch_count"],
                "mismatches": baseline_entries["mismatches"],
            },
        )
    )
    checks.append(
        _check(
            "eight_blocker_fourteen_requirement_scope",
            blocking["finding_count"] == 8 and blocking["evidence_count"] == 14,
            {
                "finding_count": blocking["finding_count"],
                "evidence_count": blocking["evidence_count"],
            },
        )
    )
    checks.append(
        _check(
            "blocker_stage_counts_12_1_1_0",
            blocking["stage_counts"]
            == {
                "PRE_APPROVAL": 12,
                "REQUEST_GENERATION": 1,
                "POST_REQUEST_APPROVAL": 1,
                "POST_EXECUTION": 0,
            },
            blocking["stage_counts"],
        )
    )
    checks.append(
        _check(
            "full_stage_counts_12_1_2_1",
            full["stage_counts"]
            == {
                "PRE_APPROVAL": 12,
                "REQUEST_GENERATION": 1,
                "POST_REQUEST_APPROVAL": 2,
                "POST_EXECUTION": 1,
            },
            full["stage_counts"],
        )
    )
    checks.append(
        _check(
            "pre_approval_partition_7_findings_12_evidence",
            lookup["pre_approval_finding_ids"]
            == list(PRE_APPROVAL_FINDING_IDS)
            and lookup["pre_approval_evidence_ids"]
            == list(PRE_APPROVAL_EVIDENCE_IDS)
            and len(PRE_APPROVAL_EVIDENCE_IDS) == 12
            and len(DEFERRED_EVIDENCE_IDS) == 4,
            {
                "pre_approval_finding_ids": lookup["pre_approval_finding_ids"],
                "pre_approval_evidence_ids": lookup["pre_approval_evidence_ids"],
                "deferred_finding_ids": lookup["deferred_finding_ids"],
                "deferred_evidence_ids": lookup["deferred_evidence_ids"],
            },
        )
    )
    checks.append(
        _check(
            "all_nine_findings_remain_open",
            stage_report["item_count"] == 9
            and stage_report["blocker_count"] == 8
            and stage_report["gap_count"] == 1
            and stage_report["all_items_open"] is True
            and stage_report["closure_decision"]["closures_performed"] is False,
            {
                "item_count": stage_report["item_count"],
                "blocker_count": stage_report["blocker_count"],
                "gap_count": stage_report["gap_count"],
            },
        )
    )

    with tempfile.TemporaryDirectory(prefix="wave21-evidence-stage-") as tmp:
        tmp_root = Path(tmp)
        absent_path = tmp_root / "absent" / "manifest.json"
        absent_result = verify_external_evidence(
            absent_path.parent,
            absent_path,
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_scope=REAL_EVIDENCE_SCOPE,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now_utc=now,
        )
        checks.append(
            _check(
                "missing_manifest_fails_closed",
                absent_result.get("met") is False
                and absent_result.get("status") == "MISSING_REAL_EXTERNAL_EVIDENCE"
                and absent_result.get("required_finding_ids")
                == list(PRE_APPROVAL_FINDING_IDS)
                and absent_result.get("deferred_finding_ids")
                == list(DEFERRED_FINDING_IDS),
                {
                    "status": absent_result.get("status"),
                    "missing_item_count": len(
                        absent_result.get("missing_items", [])
                    ),
                },
            )
        )

        fixture_root = tmp_root / "pre-approval-synthetic"
        fixture = build_synthetic_fixture(
            fixture_root,
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now_utc=now,
        )
        manifest_items = fixture["manifest"]["items"]
        manifest_evidence_count = sum(
            len(item.get("evidence", []))
            for item in manifest_items
            if isinstance(item, Mapping)
        )
        synthetic_result = verify_external_evidence(
            fixture_root,
            fixture["manifest_path"],
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_scope=SYNTHETIC_EVIDENCE_SCOPE,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now_utc=now,
        )
        checks.append(
            _check(
                "synthetic_pre_approval_only_fixture_passes",
                synthetic_result.get("met") is True
                and synthetic_result.get("status") == "EXTERNAL_EVIDENCE_VALID"
                and synthetic_result.get("hash_verified") is True
                and synthetic_result.get("semantic_verified") is True
                and len(manifest_items) == 7
                and manifest_evidence_count == 12,
                {
                    "status": synthetic_result.get("status"),
                    "manifest_item_count": len(manifest_items),
                    "manifest_evidence_count": manifest_evidence_count,
                    "hash_verified": synthetic_result.get("hash_verified"),
                    "semantic_verified": synthetic_result.get("semantic_verified"),
                },
            )
        )
        deferred_items = synthetic_result.get("deferred_items", [])
        deferred_flags_ok = bool(deferred_items) and all(
            item.get("pre_approval_g6_status")
            == "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6"
            and item.get("reported_as_pass") is False
            and item.get("reported_as_closed") is False
            and all(
                entry.get("pre_approval_g6_status")
                == "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6"
                and entry.get("reported_as_pass") is False
                and entry.get("reported_as_closed") is False
                for entry in item.get("stage_evidence", [])
            )
            for item in deferred_items
        )
        checks.append(
            _check(
                "deferred_items_never_pass_or_closed",
                deferred_flags_ok,
                {
                    "deferred_finding_ids": [
                        item.get("finding_id") for item in deferred_items
                    ],
                    "deferred_pre_approval_statuses": [
                        item.get("pre_approval_g6_status")
                        for item in deferred_items
                    ],
                },
            )
        )

        # Wave 20's historical 8-finding / 14-requirement partition requested
        # Worker evidence before request approval.  It must fail this Wave 21
        # verifier even though its synthetic records otherwise satisfy Wave 20.
        legacy_root = tmp_root / "legacy-8-14"
        legacy_fixture = g6._build_synthetic_fixture(
            legacy_root,
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now=now,
            deferred_finding_ids=("PRODUCT-INTEGRATION-001",),
        )
        legacy_result = verify_external_evidence(
            legacy_root,
            legacy_fixture["manifest_path"],
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_scope=SYNTHETIC_EVIDENCE_SCOPE,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now_utc=now,
        )
        legacy_manifest_items = legacy_fixture["manifest"]["items"]
        legacy_evidence_count = sum(
            len(item.get("evidence", []))
            for item in legacy_manifest_items
            if isinstance(item, Mapping)
        )
        checks.append(
            _check(
                "historical_8_14_worker_pre_approval_partition_rejected",
                legacy_result.get("met") is False
                and legacy_result.get("status") != "EXTERNAL_EVIDENCE_VALID"
                and len(legacy_manifest_items) == 8
                and legacy_evidence_count == 14,
                {
                    "status": legacy_result.get("status"),
                    "manifest_item_count": len(legacy_manifest_items),
                    "manifest_evidence_count": legacy_evidence_count,
                    "error_count": len(legacy_result.get("errors", [])),
                    "first_errors": list(legacy_result.get("errors", []))[:3],
                },
            )
        )

        # Canonical 7/12 synthetic fixture plus an explicit deferred evidence
        # entry must be rejected.
        offered_root = tmp_root / "offered-worker"
        offered_fixture = build_synthetic_fixture(
            offered_root,
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now_utc=now,
        )
        offered_manifest_path = fixture["manifest_path"]
        offered_manifest = json.loads(
            offered_manifest_path.read_text(encoding="utf-8")
        )
        full_fixture_root = tmp_root / "full-offered"
        full_fixture = g6._build_synthetic_fixture(
            full_fixture_root,
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now=now,
        )
        worker_item = None
        for item in full_fixture["manifest"]["items"]:
            if isinstance(item, Mapping) and item.get("finding_id") == (
                "WORKER-REQUEST-001"
            ):
                worker_item = copy.deepcopy(dict(item))
                break
        if worker_item is not None:
            for evidence in worker_item.get("evidence", []):
                rel = evidence.get("path")
                if isinstance(rel, str):
                    src = full_fixture_root / rel
                    dst = offered_root / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if src.is_file():
                        dst.write_bytes(src.read_bytes())
            offered_manifest["items"].append(worker_item)
            offered_manifest_path.write_text(
                json.dumps(offered_manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        offered_result = verify_external_evidence(
            offered_root,
            offered_manifest_path,
            data_contract=data_contract,
            closure_criteria=closure_criteria,
            expected_scope=SYNTHETIC_EVIDENCE_SCOPE,
            expected_binding=SYNTHETIC_TEST_EXPECTED_BINDING,
            now_utc=now,
        )
        checks.append(
            _check(
                "deferred_worker_evidence_offered_for_pre_approval_rejected",
                worker_item is not None
                and offered_result.get("met") is False
                and offered_result.get("status") != "EXTERNAL_EVIDENCE_VALID",
                {
                    "offered_worker_item": worker_item is not None,
                    "status": offered_result.get("status"),
                    "error_count": len(offered_result.get("errors", [])),
                    "first_errors": list(offered_result.get("errors", []))[:3],
                },
            )
        )

    checks.append(
        _check(
            "no_authority_or_scientific_validation_claimed",
            synthetic_result.get("authority_verified") is None
            and synthetic_result.get("scientifically_validated") is None
            and stage_report["pre_approval_g6"]["verification_levels"][
                "AUTHORITY_VERIFIED"
            ].startswith("Not established")
            and stage_report["pre_approval_g6"]["verification_levels"][
                "SCIENTIFICALLY_VALIDATED"
            ].startswith("Not established"),
            {
                "authority_verified": "not claimed",
                "scientifically_validated": "not claimed",
                "synthetic_scope": SYNTHETIC_EVIDENCE_SCOPE,
            },
        )
    )

    all_passed = all(item["passed"] for item in checks)
    return {
        "schema": VALIDATION_SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "generated_by": "tools/r7/sf1c_wave21_evidence_stage_contract.py",
        "mode": "READ_ONLY_SYNTHETIC_STATIC",
        "evidence_scope": "STATIC_ANALYSIS_ONLY",
        "purpose": (
            "Synthetic-only validation of the Wave 21 evidence-stage classification "
            "and pre-approval G6 verifier; no real external evidence is created."
        ),
        "no_execution_statement": NO_EXECUTION_STATEMENT,
        "execution": {
            "no_scorer_or_worker_calls": True,
            "no_native_docking_casf_molecular_calls": True,
            "no_execution_approval_created": True,
            "no_finding_closures_claimed": True,
            "historical_cumulative_evaluator_calls": 104,
        },
        "contract": {
            "schema": SCHEMA,
            "manifest_schema": MANIFEST_SCHEMA,
            "record_schema": RECORD_SCHEMA,
            "record_contract": RECORD_CONTRACT,
            "contract_version": CONTRACT_VERSION,
            "required_phase": REQUIRED_PHASE,
            "real_evidence_scope": REAL_EVIDENCE_SCOPE,
            "synthetic_evidence_scope": SYNTHETIC_EVIDENCE_SCOPE,
            "real_manifest_rel": REAL_MANIFEST_REL,
            "required_binding_keys": list(REQUIRED_BINDING_KEYS),
            "synthetic_binding_keys": sorted(SYNTHETIC_TEST_EXPECTED_BINDING),
            "wave20_schema_rules_reused_unchanged": True,
            "pre_approval_only": True,
            "pre_approval_finding_ids": list(PRE_APPROVAL_FINDING_IDS),
            "deferred_finding_ids": list(DEFERRED_FINDING_IDS),
            "required_evidence_count": len(PRE_APPROVAL_EVIDENCE_IDS),
            "deferred_evidence_count": len(DEFERRED_EVIDENCE_IDS),
        },
        "source_hashes": source,
        "baseline": {
            "path": WAVE21_BASELINE_REL,
            "sha256": baseline_sha,
            "pinned_sha256": WAVE21_BASELINE_SHA256,
            "sha_matches_pinned": baseline_sha == WAVE21_BASELINE_SHA256,
            "entry_count": baseline_count,
            "pinned_entry_count": WAVE21_BASELINE_ENTRY_COUNT,
            "entries_all_match": baseline_entries["all_match"],
            "entry_mismatch_count": baseline_entries["mismatch_count"],
            "entry_mismatches": baseline_entries["mismatches"],
        },
        "stage_classification_summary": {
            "eight_blockers_fourteen_requirements": blocking,
            "full_nine_finding_scope": {
                "finding_count": full["finding_count"],
                "evidence_count": full["evidence_count"],
                "stage_counts": full["stage_counts"],
                "finding_stage_counts": full["finding_stage_counts"],
                "gap_finding_ids": full["gap_finding_ids"],
            },
            "pre_approval_stage_counts": _stage_counts(
                [item["stage"] for item in stage_report["evidence_items"]]
            ),
            "all_items_open": stage_report["all_items_open"],
            "remaining_blocker_count": stage_report["blocker_count"],
            "remaining_gap_count": stage_report["gap_count"],
            "closures_performed": False,
            "lookup": lookup,
            "stage_definitions": dict(STAGE_DEFINITIONS),
            "verification_levels": dict(VERIFICATION_LEVELS),
        },
        "real_manifest_state": {
            "path": REAL_MANIFEST_REL,
            "present_at_build": real_manifest_present,
            "status": real_manifest_status,
            "met": real_manifest_met,
            "note": (
                "A real manifest is external evidence.  Its presence would not "
                "establish issuer authority or scientific validity by itself."
            ),
        },
        "missing_manifest_validation": {
            "tested_path": "temporary directory (no real manifest created)",
            "status": absent_result.get("status"),
            "met": absent_result.get("met"),
            "required_finding_ids": absent_result.get("required_finding_ids"),
            "deferred_finding_ids": absent_result.get("deferred_finding_ids"),
            "missing_item_count": len(absent_result.get("missing_items", [])),
            "deferred_items": absent_result.get("deferred_items", []),
        },
        "synthetic_validation": {
            "fixture_persisted_in_repository": False,
            "manifest_schema": fixture["manifest"].get("schema"),
            "evidence_scope": fixture["manifest"].get("evidence_scope"),
            "manifest_item_count": len(manifest_items),
            "manifest_evidence_count": manifest_evidence_count,
            "met": synthetic_result.get("met"),
            "status": synthetic_result.get("status"),
            "hash_verified": synthetic_result.get("hash_verified"),
            "semantic_verified": synthetic_result.get("semantic_verified"),
            "sha256": synthetic_result.get("sha256"),
            "required_finding_ids": synthetic_result.get("required_finding_ids"),
            "deferred_finding_ids": synthetic_result.get("deferred_finding_ids"),
            "deferred_items": synthetic_result.get("deferred_items", []),
            "authority_verified_claimed": False,
            "scientifically_validated_claimed": False,
            "approval_status_check": (
                "Synthetic records satisfy the reused record contract only; they "
                "are not real issuer/authority evidence."
            ),
        },
        "historical_8_14_counterexample": {
            "fixture_scope": "SYNTHETIC_TEST_FIXTURE",
            "manifest_item_count": len(legacy_manifest_items),
            "manifest_evidence_count": legacy_evidence_count,
            "met": legacy_result.get("met"),
            "status": legacy_result.get("status"),
            "error_count": len(legacy_result.get("errors", [])),
            "first_errors": list(legacy_result.get("errors", []))[:5],
            "expected": "REJECTED_BECAUSE_WORKER_EVIDENCE_IS_NOT_PRE_APPROVAL",
        },
        "checks": checks,
        "all_checks_passed": all_passed,
        "conclusion": (
            "The pre-approval G6 subset is the 7 findings / 12 evidence entries "
            "obtainable before request approval; WORKER-REQUEST-001 and "
            "PRODUCT-INTEGRATION-001 are deferred from G6 and remain open.  No "
            "finding was closed, and no authority or scientific validation is "
            "claimed."
        ),
    }


PROVENANCE_COLUMNS = (
    "finding_id",
    "kind",
    "closure_status",
    "primary_class",
    "evidence_class",
    "evidence_id",
    "stage",
    "pre_approval_g6_required",
    "pre_approval_g6_status",
    "finding_required_evidence",
    "finding_required_approval_scope",
    "finding_approval_boundaries",
    "finding_closure_gate",
    "finding_remaining_gap",
    "source_path",
    "source_sha256",
    "rationale",
    "current_missing_or_unverified",
)


def _tsv_cell(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        if all(not isinstance(item, (dict, list, tuple)) for item in value):
            value = " | ".join(str(item) for item in value)
        else:
            value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    elif isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def _missing_statement(stage: str) -> str:
    if stage == "PRE_APPROVAL":
        return (
            "External evidence is absent; required before request approval; "
            "finding stays OPEN; no authority or scientific validation is claimed."
        )
    if stage == "REQUEST_GENERATION":
        return (
            "Produced only when the request is generated; not a pre-approval "
            "prerequisite; finding stays OPEN."
        )
    if stage == "POST_REQUEST_APPROVAL":
        return (
            "Not obtainable before request approval; requires the request-approval "
            "binding; finding stays OPEN."
        )
    return (
        "Requires authorized execution evidence; not obtainable before execution; "
        "finding stays OPEN."
    )


def provenance_matrix_rows(report: Mapping[str, Any]) -> list[list[str]]:
    findings = {
        str(entry.get("finding_id")): entry
        for entry in report.get("findings", [])
    }
    rows: list[list[str]] = []
    for item in report.get("evidence_items", []):
        finding_id = str(item.get("finding_id", ""))
        finding = findings.get(finding_id, {})
        source = finding.get("source_citations", {})
        rows.append(
            [
                finding_id,
                str(item.get("kind", "")),
                str(finding.get("closure_status", "")),
                str(finding.get("primary_class", "")),
                str(item.get("evidence_class", "")),
                str(item.get("evidence_id", "")),
                str(item.get("stage", "")),
                "true" if item.get("pre_approval_g6_required") else "false",
                str(item.get("pre_approval_g6_status", "")),
                source.get("required_evidence", []),
                source.get("required_approval_scope", ""),
                source.get("approval_boundaries", []),
                source.get("closure_criteria", []),
                source.get("remaining_gap", ""),
                source.get("source", ""),
                source.get("sha256", ""),
                str(item.get("rationale", "")),
                _missing_statement(str(item.get("stage", ""))),
            ]
        )
    return rows


def write_provenance_matrix(path: Path, report: Mapping[str, Any]) -> int:
    rows = provenance_matrix_rows(report)
    lines = ["\t".join(PROVENANCE_COLUMNS)]
    for row in rows:
        lines.append("\t".join(_tsv_cell(cell) for cell in row))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(rows)


def _json_dump(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build the Wave 21 evidence-stage report and validation report. "
            "Static/synthetic only."
        )
    )
    parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_EVIDENCE_DIR),
        help=(
            "Directory receiving evidence-stage-report.json, validation-report.json, "
            "and provenance-matrix.tsv."
        ),
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help=(
            "Write the two JSON reports and provenance-matrix.tsv into --output-dir."
        ),
    )
    args = parser.parse_args(argv)

    data_contract, closure_criteria = load_pinned_inputs()
    report = build_stage_classification(data_contract, closure_criteria)
    validation = build_validation_report()
    lookup = stage_classification_lookup(report)
    output_dir = Path(args.output_dir)
    if args.write:
        _json_dump(output_dir / "evidence-stage-report.json", report)
        _json_dump(output_dir / "validation-report.json", validation)
        write_provenance_matrix(output_dir / "provenance-matrix.tsv", report)
    print(
        json.dumps(
            {
                "schema": report["schema"],
                "pre_approval_finding_ids": lookup["pre_approval_finding_ids"],
                "pre_approval_evidence_count": len(
                    lookup["pre_approval_evidence_ids"]
                ),
                "deferred_finding_ids": lookup["deferred_finding_ids"],
                "deferred_evidence_count": len(
                    lookup["deferred_evidence_ids"]
                ),
                "all_items_open": report["all_items_open"],
                "all_checks_passed": validation["all_checks_passed"],
                "written": bool(args.write),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if validation["all_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
