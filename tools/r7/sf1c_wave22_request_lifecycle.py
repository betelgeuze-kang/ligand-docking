#!/usr/bin/env python3
"""Wave 22 SF-1C request lifecycle with stage-aware G6 validation.

Wave 22 is a new source module and evidence set.  It does not edit Wave 14-21
source or evidence; those files are read-only inputs.  Generation conditions
G1-G5 retain their frozen bindings and G3 binds the Wave 21 final review.
Wave 22 corrects the worker-request stage contract: the worker request body
materialization is REQUEST_GENERATION, not PRE_APPROVAL.  G6 requires both:

* Agent A's Wave 21 evidence-stage contract (the external evidence contract is
  unchanged), in which each evidence item is classified by the stage at which
  it can be obtained; only pre-approval evidence may satisfy the pre-approval
  G6 gate, and
* Agent B's Wave 22 runtime closure contract, in which
  WORKER_REQUEST_MATERIALIZATION is a REQUEST_GENERATION deferred component,
  all 22 components and all 9 historical Wave 19 inventory items are preserved,
  and pre-approval evaluation never requires the worker request body.

The generator proves that a request can reach READY_FOR_APPROVAL without any
SF-1C execution approval being present or any execution occurring.  Missing,
deferred or invalid evidence never promotes a request: DRAFT_BLOCKED remains
until every required pre-approval input is present and valid.  No approval is
granted and no scoring, worker, native or molecular action is performed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.r7 import sf1c_wave19_request_lifecycle as w19
from tools.r7.sf1c_request_lifecycle import (
    APPROVAL_CONDITIONS,
    TRANSITIONS,
    TRANSITION_REQUIREMENTS,
)

ROOT = Path(__file__).resolve().parents[2]

SCHEMA = "r7-sf1c-wave22-request-lifecycle/1.0.0"
SCHEMA_VERSION = "1.0.0"
REVIEW_INTAKE_SCHEMA = "r7-sf1c-wave22-wave21-review-intake/1.0.0"
REQUEST_PARAMETERS_SCHEMA = "r7-sf1c-wave22-request-parameters/1.0.0"
REQUEST_SCHEMA = "r7-sf1c-wave22-execution-request/1.0.0"
EXTERNAL_EVIDENCE_SCHEMA = "r7-sf1c-wave22-external-evidence/1.0.0"

REAL_EVIDENCE_SCOPE = "REAL_EVIDENCE"
SYNTHETIC_EVIDENCE_SCOPE = "SYNTHETIC_TEST_FIXTURE"
EXTERNAL_REAL_SCOPE = "REAL_EXTERNAL_EVIDENCE_ONLY"
EXTERNAL_SYNTHETIC_SCOPE = "SYNTHETIC_TEST_FIXTURE"
DATA_EVIDENCE_SCOPE = "STATIC_ANALYSIS_ONLY"

WAVE14_SCHEMA = w19.WAVE14_SCHEMA
WAVE14_TARGET_ID = w19.WAVE14_TARGET_ID
WAVE14_CANDIDATE_IDS = w19.WAVE14_CANDIDATE_IDS
WAVE14_REQUEST_SHA256 = w19.WAVE14_REQUEST_SHA256
WAVE14_MANIFEST_SHA256 = w19.WAVE14_MANIFEST_SHA256
CUMULATIVE_EVALUATOR_CALLS = w19.CUMULATIVE_EVALUATOR_CALLS
PLANNED_EVALUATOR_CALLS = w19.PLANNED_EVALUATOR_CALLS

WAVE14_PACKAGE_REL = w19.WAVE14_PACKAGE_REL
WAVE14_REQUEST_DRAFT_REL = w19.WAVE14_REQUEST_DRAFT_REL
WAVE14_MANIFEST_REL = w19.WAVE14_MANIFEST_REL
WAVE16_REVALIDATION_REL = w19.WAVE16_REVALIDATION_REL
DATA_CONTRACT_REL = w19.DATA_CONTRACT_REL
RUNTIME_READINESS_REL = w19.RUNTIME_READINESS_REL
CLOSURE_CRITERIA_REL = w19.CLOSURE_CRITERIA_REL

DEFAULT_OUT_REL = "r7-evidence/r7-sf1c-wave22-request-lifecycle"
REVIEW_INTAKE_REL = f"{DEFAULT_OUT_REL}/wave21-final-review-intake.json"
EXTERNAL_EVIDENCE_REL = "r7-evidence/r7-sf1c-wave22-external-evidence/manifest.json"
RUNTIME_VERIFICATION_REL = "r7-evidence/r7-sf1c-wave22-runtime-stages/runtime-stage-verification.json"
RUNTIME_CLOSURE_MAPPING_REL = "r7-evidence/r7-sf1c-wave22-runtime-stages/pre-approval-closure-mapping.json"
REQUEST_PARAMETERS_REL = "r7-evidence/r7-sf1c-wave22-request-inputs/request-parameters.json"
DEFAULT_REQUEST_OUT_REL = "r7-evidence/r7-sf1c-wave22-request"
HISTORICAL_WAVE19_REQUEST_REL = "r7-evidence/r7-sf1c-wave19-request"
HISTORICAL_WAVE20_REQUEST_REL = "r7-evidence/r7-sf1c-wave20-request"
HISTORICAL_WAVE21_REQUEST_REL = "r7-evidence/r7-sf1c-wave21-request"
DEFERRED_FINDING_IDS = ("WORKER-REQUEST-001", "PRODUCT-INTEGRATION-001")
PRE_APPROVAL_FINDING_IDS = (
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
)
HISTORICAL_EVIDENCE_DIR_RE = re.compile(r"^r7-(?:wave|sf1c-wave|independent-wave)(?:1[4-9]|20|21)")

REQUEST_NO_EXECUTION_STATEMENT = (
    "Wave 22 SF-1C request generation is a static lifecycle artifact. It is not an approval, "
    "does not authorize execution, and performs no scorer, worker, native, docking or molecular action."
)

LifecycleInputError = w19.LifecycleInputError
RequestGenerationBlocked = w19.RequestGenerationBlocked
RequestIndependenceError = w19.RequestIndependenceError


@dataclass(frozen=True)
class EvidencePaths:
    evidence_root: Path
    review_intake: Path
    data_contract: Path
    closure_criteria: Path
    runtime_readiness: Path
    external_evidence: Path
    runtime_verification: Path
    runtime_closure_mapping: Path
    request_parameters: Path
    request_out_dir: Path
    wave14_package_dir: Path


def default_paths(evidence_root: Path | str = ROOT) -> EvidencePaths:
    root = Path(evidence_root).resolve()
    return EvidencePaths(
        evidence_root=root,
        review_intake=root / REVIEW_INTAKE_REL,
        data_contract=root / DATA_CONTRACT_REL,
        closure_criteria=root / CLOSURE_CRITERIA_REL,
        runtime_readiness=root / RUNTIME_READINESS_REL,
        external_evidence=root / EXTERNAL_EVIDENCE_REL,
        runtime_verification=root / RUNTIME_VERIFICATION_REL,
        runtime_closure_mapping=root / RUNTIME_CLOSURE_MAPPING_REL,
        request_parameters=root / REQUEST_PARAMETERS_REL,
        request_out_dir=root / DEFAULT_REQUEST_OUT_REL,
        wave14_package_dir=root / WAVE14_PACKAGE_REL,
    )


def _g6_module() -> Any:
    from tools.r7 import sf1c_wave21_evidence_stage_contract as module

    return module


def _runtime_module() -> Any:
    from tools.r7 import sf1c_wave22_runtime_stage_contract as module

    return module


def _worker_materialization_spec() -> Mapping[str, Any]:
    runtime = _runtime_module()
    for spec in runtime.STAGE_COMPONENT_SPECS:
        if spec.get("component_id") == "WORKER_REQUEST_MATERIALIZATION":
            return spec
    raise LifecycleInputError("Wave 22 runtime contract does not define WORKER_REQUEST_MATERIALIZATION")


def _phase_boundaries() -> dict[str, Any]:
    runtime = _runtime_module()
    worker = _worker_materialization_spec()
    return {
        "schema": "r7-sf1c-wave22-phase-boundaries/1.0.0",
        "required_before_request_generation": [],
        "pre_approval_evidence_required_for_g6": [
            "external_evidence: 7 findings / 12 evidence records, all PRE_APPROVAL",
            f"runtime_closure: {len(runtime.REQUIRED_PRE_APPROVAL_COMPONENT_IDS)} PRE_APPROVAL components across all "
            f"{len(runtime.HISTORICAL_ITEM_IDS)} preserved historical items",
            "all 9 historical readiness items preserved; no historical PASS/CLOSED claim",
        ],
        "required_external_finding_ids": list(PRE_APPROVAL_FINDING_IDS),
        "required_external_evidence_count": 12,
        "deferred_findings": [
            {
                "finding_id": "WORKER-REQUEST-001",
                "stages": ["REQUEST_GENERATION", "POST_REQUEST_APPROVAL"],
                "used_as_pre_approval_gate": False,
                "reason": (
                    "The worker request body is materialized at request generation after pre-approval; "
                    "the generated request is not an execution authorization and its approval binding "
                    "can only exist after an explicit approval."
                ),
            },
            {
                "finding_id": "PRODUCT-INTEGRATION-001",
                "stages": ["POST_REQUEST_APPROVAL", "POST_EXECUTION"],
                "used_as_pre_approval_gate": False,
                "reason": "Actual integration-bound run receipts, ProductBridgeResult and child scorer objects can only exist after an explicitly approved execution.",
            },
        ],
        "deferred_runtime_component_ids": list(runtime.DEFERRED_COMPONENT_IDS),
        "historical_runtime_item_ids": list(runtime.HISTORICAL_ITEM_IDS),
        "worker_request_materialization": {
            "component_id": "WORKER_REQUEST_MATERIALIZATION",
            "phase": worker.get("phase"),
            "required_for_pre_approval": bool(worker.get("required_for_pre_approval")),
            "used_as_pre_approval_gate": False,
        },
        "historical_items_preserved": True,
        "historical_readiness_mutated": False,
        "historical_deferred_never_pass": True,
        "execution_authorization": "SEPARATE_EXPLICIT_USER_APPROVAL_REQUIRED",
        "pre_approval_evidence_grants_execution_approval": False,
        "pre_approval_evidence_consumes_evaluator_budget": False,
        "post_execution_evidence_cannot_satisfy_g6_before_approval": True,
        "post_request_approval_evidence_cannot_satisfy_g6_before_approval": True,
        "circular_dependency_introduced": False,
    }


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _strict_bool(value: Any, label: str) -> bool:
    if type(value) is not bool:
        raise LifecycleInputError(f"{label}: must be a JSON boolean")
    return value


def _strict_int(value: Any, label: str) -> int:
    if type(value) is not int:
        raise LifecycleInputError(f"{label}: must be a JSON integer")
    return value


def _strict_str(value: Any, label: str) -> str:
    if type(value) is not str:
        raise LifecycleInputError(f"{label}: must be a JSON string")
    return value


def _strict_list(value: Any, label: str) -> list[Any]:
    if type(value) is not list:
        raise LifecycleInputError(f"{label}: must be a JSON list")
    return value


def _strict_mapping(value: Any, label: str) -> dict[str, Any]:
    if type(value) is not dict:
        raise LifecycleInputError(f"{label}: must be a JSON object")
    return value


def _require_keys(mapping: Mapping[str, Any], keys: Sequence[str], label: str) -> None:
    missing = [key for key in keys if key not in mapping]
    if missing:
        raise LifecycleInputError(f"{label}: missing required key(s): {', '.join(missing)}")


def _nonempty_str(value: Any, label: str) -> str:
    text = _strict_str(value, label)
    if not text.strip():
        raise LifecycleInputError(f"{label}: must be non-empty")
    return text


def _string_list(value: Any, label: str, *, allow_empty: bool = False) -> list[str]:
    items = _strict_list(value, label)
    if not allow_empty and not items:
        raise LifecycleInputError(f"{label}: must not be empty")
    out: list[str] = []
    for index, item in enumerate(items):
        out.append(_nonempty_str(item, f"{label}[{index}]"))
    return out


def _unique(items: Sequence[str], label: str) -> list[str]:
    if len(items) != len(set(items)):
        raise LifecycleInputError(f"{label}: duplicate values are not allowed")
    return list(items)


def _load_json(path: Path, label: str) -> Any:
    def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise LifecycleInputError(f"{label}: duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise LifecycleInputError(f"{label}: cannot read {path.name}: {exc}") from exc
    try:
        return json.loads(text, object_pairs_hook=_no_duplicates)
    except json.JSONDecodeError as exc:
        raise LifecycleInputError(f"{label}: invalid JSON: {exc.msg}") from exc


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _abs(root: Path, path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.is_absolute():
        return candidate.resolve()
    return (root / candidate).resolve()


def _rel(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _tsv_escape(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return "|".join(str(item).replace("|", "/") for item in value)
    if value is None:
        return ""
    return str(value).replace("\t", " ").replace("\n", " ")


def _verify_review_intake(evidence_root: Path, path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise LifecycleInputError("Wave 22 Wave 21 review intake is missing")
    intake = _strict_mapping(_load_json(path, "wave21 final review intake"), "wave21 final review intake")
    _require_keys(
        intake,
        (
            "schema",
            "review_id",
            "verdict",
            "gates",
            "required_wave22_corrections",
            "historical_evidence_policy",
            "supporting_evidence",
            "approval_phase_started",
            "execution_authorized",
            "cumulative_evaluator_calls",
            "evidence_scope",
            "wave21_integrated_development",
        ),
        "wave21 final review intake",
    )
    if _strict_str(intake["schema"], "review_intake.schema") != REVIEW_INTAKE_SCHEMA:
        raise LifecycleInputError("wave22 review intake schema mismatch")
    if _strict_str(intake["review_id"], "review_intake.review_id") != "WAVE21_FINAL_INDEPENDENT_REVIEW":
        raise LifecycleInputError("wave22 review intake review_id mismatch")
    if _strict_str(intake["verdict"], "review_intake.verdict") != "ACCEPTED_WITH_REQUIRED_CORRECTION":
        raise LifecycleInputError("wave22 review intake verdict mismatch")
    if _strict_str(intake["historical_evidence_policy"], "review_intake.historical_evidence_policy") != "READ_ONLY_NO_REPIN":
        raise LifecycleInputError("wave22 review intake historical evidence policy mismatch")
    if _strict_bool(intake["approval_phase_started"], "review_intake.approval_phase_started") is not False:
        raise LifecycleInputError("wave22 review intake must not start approval phase")
    if _strict_bool(intake["execution_authorized"], "review_intake.execution_authorized") is not False:
        raise LifecycleInputError("wave22 review intake must not authorize execution")
    if _strict_int(intake["cumulative_evaluator_calls"], "review_intake.cumulative_evaluator_calls") != CUMULATIVE_EVALUATOR_CALLS:
        raise LifecycleInputError("wave22 review intake evaluator accounting mismatch")
    if _strict_str(intake["evidence_scope"], "review_intake.evidence_scope") != "SYNTHETIC_SOFTWARE_SCOPE_ONLY":
        raise LifecycleInputError("wave22 review intake evidence scope mismatch")
    corrections = _unique(
        _string_list(intake["required_wave22_corrections"], "review_intake.required_wave22_corrections"),
        "review_intake.required_wave22_corrections",
    )
    if set(corrections) != {
        "worker_request_materialization_stage_alignment",
        "cross_contract_stage_mapping",
        "historical_runtime_items_preservation",
        "preapproval_gate_no_request_body_dependency",
    }:
        raise LifecycleInputError("wave22 review intake corrections mismatch")
    gates = _strict_mapping(intake["gates"], "review_intake.gates")
    expected_gates = {
        "wave21_integrated_development": "ACCEPTED_WITH_REQUIRED_CORRECTION",
        "wave20_blocker_01_05_runtime_cycle": "CLOSED",
        "worker_request_stage_contract": "CORRECTION_REQUIRED",
        "g1_to_g5": "ACCEPTED",
        "g6": "BLOCKED",
        "new_request": "DRAFT_BLOCKED",
        "sf1c_real_scoring": "NOT_AUTHORIZED",
        "sf1b_additional_reentry": "PROHIBITED",
        "r7_1c_docking": "HOLD",
        "r8_scoring": "HOLD",
        "production": "HOLD",
        "cumulative_evaluator_calls": CUMULATIVE_EVALUATOR_CALLS,
    }
    for key, expected in expected_gates.items():
        if gates.get(key) != expected:
            raise LifecycleInputError(f"wave22 review intake gate mismatch: {key}")
    supported = _strict_mapping(
        intake["wave21_integrated_development"], "review_intake.wave21_integrated_development"
    )
    if set(supported) != {"status"} or supported.get("status") != "ACCEPTED_WITH_REQUIRED_CORRECTION":
        raise LifecycleInputError("wave22 review intake Wave21 development status mismatch")
    supporting = _strict_list(intake["supporting_evidence"], "review_intake.supporting_evidence")
    expected_paths = {
        "r7-evidence/r7-sf1c-wave21-request-lifecycle/lifecycle-report.json",
        "r7-evidence/r7-sf1c-wave21-request-lifecycle/FILE-SHA.tsv",
        "r7-evidence/r7-wave21-main-integration/verification-report.json",
        "r7-evidence/r7-wave21-main-integration/FILE-SHA.tsv",
    }
    if len(supporting) != len(expected_paths):
        raise LifecycleInputError("wave22 review intake must bind four Wave 21 evidence files")
    seen_paths: set[str] = set()
    for index, raw in enumerate(supporting):
        entry = _strict_mapping(raw, f"review_intake.supporting_evidence[{index}]")
        _require_keys(entry, ("path", "sha256"), f"review_intake.supporting_evidence[{index}]")
        rel_path = _nonempty_str(entry["path"], f"review_intake.supporting_evidence[{index}].path")
        if rel_path not in expected_paths:
            raise LifecycleInputError("wave22 review intake supporting evidence path is unexpected")
        if rel_path in seen_paths:
            raise LifecycleInputError("wave22 review intake has duplicate supporting evidence path")
        seen_paths.add(rel_path)
        digest = _strict_str(entry["sha256"], f"review_intake.supporting_evidence[{index}].sha256")
        if not w19._HEX64.fullmatch(digest):
            raise LifecycleInputError("wave22 review intake supporting evidence sha256 is invalid")
        target = _abs(evidence_root, rel_path)
        try:
            target.relative_to(evidence_root.resolve())
        except ValueError as exc:
            raise LifecycleInputError("wave22 review intake supporting evidence escapes evidence root") from exc
        if not target.is_file():
            raise LifecycleInputError(f"wave22 review intake supporting evidence missing: {rel_path}")
        if _sha256_file(target) != digest:
            raise LifecycleInputError(f"wave22 review intake supporting evidence hash mismatch: {rel_path}")
    return {
        "sha256": _sha256_file(path),
        "review_id": "WAVE21_FINAL_INDEPENDENT_REVIEW",
        "verdict": "ACCEPTED_WITH_REQUIRED_CORRECTION",
        "required_wave22_corrections": corrections,
        "gates": dict(gates),
        "supporting_evidence_count": len(supporting),
    }


def _verify_runtime_readiness(evidence_root: Path, path: Path) -> dict[str, Any]:
    return w19._verify_runtime_readiness(evidence_root, path)


def _verify_runtime_closure(
    evidence_root: Path,
    paths: EvidencePaths,
    *,
    synthetic_fixture: bool,
    expected_binding: Mapping[str, Any],
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    try:
        module = _runtime_module()
        result = module.verify_pre_approval_runtime_closure(
            evidence_root,
            readiness_path=paths.runtime_readiness,
            verification_path=paths.runtime_verification,
            mapping_path=paths.runtime_closure_mapping,
            expected_scope=EXTERNAL_SYNTHETIC_SCOPE if synthetic_fixture else EXTERNAL_REAL_SCOPE,
            expected_binding=dict(expected_binding),
            now_utc=now_utc,
        )
    except Exception as exc:  # fail closed: evidence problems must never promote G6
        item_ids = _runtime_historical_item_ids()
        return {
            "met": False,
            "status": "RUNTIME_STAGE_VALIDATION_ERROR",
            "errors": [str(exc)],
            "historical_item_ids": list(item_ids),
            "historical_item_count": len(item_ids),
            "historical_items_preserved_once": len(item_ids) == 9,
            "required_pre_approval_component_ids": [],
            "required_pre_approval_components": [],
            "deferred_component_ids": [],
            "deferred_components": [],
            "missing_component_ids": [],
            "failed_required_pre_approval_component_ids": [],
            "stage_dependencies_valid": False,
            "execution_approval_required_for_pre_approval": False,
        }
    if type(result) is not dict:
        item_ids = _runtime_historical_item_ids()
        return {
            "met": False,
            "status": "RUNTIME_STAGE_INVALID_RESULT",
            "errors": ["runtime stage verifier returned a non-object result"],
            "historical_item_ids": list(item_ids),
            "historical_item_count": len(item_ids),
            "historical_items_preserved_once": len(item_ids) == 9,
            "required_pre_approval_component_ids": [],
            "required_pre_approval_components": [],
            "deferred_component_ids": [],
            "deferred_components": [],
            "missing_component_ids": [],
            "failed_required_pre_approval_component_ids": [],
            "stage_dependencies_valid": False,
            "execution_approval_required_for_pre_approval": False,
        }
    return result


def _runtime_historical_item_ids() -> tuple[str, ...]:
    return tuple(_runtime_module().HISTORICAL_ITEM_IDS)


def _verify_external_evidence(
    evidence_root: Path,
    paths: EvidencePaths,
    *,
    data_contract: Mapping[str, Any],
    closure_criteria: Mapping[str, Any],
    synthetic_fixture: bool,
    expected_binding: Mapping[str, Any],
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    deferred_ids = list(DEFERRED_FINDING_IDS)
    scope = EXTERNAL_SYNTHETIC_SCOPE if synthetic_fixture else EXTERNAL_REAL_SCOPE
    try:
        module = _g6_module()
        result = module.verify_external_evidence(
            evidence_root,
            paths.external_evidence,
            data_contract=dict(data_contract),
            closure_criteria=dict(closure_criteria),
            expected_scope=scope,
            expected_binding=dict(expected_binding),
            deferred_finding_ids=deferred_ids,
            now_utc=now_utc,
        )
    except Exception as exc:
        return {
            "met": False, "status": "EXTERNAL_EVIDENCE_VALIDATION_ERROR", "evidence_scope": scope,
            "sha256": None, "items": [], "missing_items": [],
            "required_finding_ids": list(PRE_APPROVAL_FINDING_IDS),
            "deferred_finding_ids": deferred_ids, "deferred_items": [],
            "errors": [str(exc)],
        }
    if type(result) is not dict:
        return {
            "met": False, "status": "EXTERNAL_EVIDENCE_INVALID_RESULT", "evidence_scope": scope,
            "sha256": None, "items": [], "missing_items": [],
            "required_finding_ids": list(PRE_APPROVAL_FINDING_IDS),
            "deferred_finding_ids": deferred_ids, "deferred_items": [],
            "errors": ["external-evidence verifier returned a non-object result"],
        }
    result = dict(result)
    result.setdefault("required_finding_ids", list(PRE_APPROVAL_FINDING_IDS))
    result.setdefault("deferred_finding_ids", deferred_ids)
    result.setdefault("deferred_items", [])
    required = result.get("required_finding_ids")
    deferred_out = result.get("deferred_finding_ids")
    if (
        not isinstance(required, list)
        or not all(isinstance(item, str) for item in required)
        or set(required) != set(PRE_APPROVAL_FINDING_IDS)
        or not isinstance(deferred_out, list)
        or sorted(deferred_out) != sorted(deferred_ids)
    ):
        result["met"] = False
        result["status"] = "EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH"
        errors = result.get("errors")
        if not isinstance(errors, list):
            errors = []
        result["errors"] = list(errors) + [
            "external-evidence finding partition does not match the pre-approval/deferred contract"
        ]
    return result


def _expected_binding(
    paths: EvidencePaths,
    *,
    data_contract: Mapping[str, Any],
    closure_criteria: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "target_id": WAVE14_TARGET_ID,
        "candidate_ids": list(WAVE14_CANDIDATE_IDS),
        "input_identity": {
            "wave14_manifest_sha256": _sha256_file(paths.evidence_root / WAVE14_MANIFEST_REL),
            "wave14_request_draft_sha256": WAVE14_REQUEST_SHA256,
            "wave16_revalidation_sha256": _sha256_file(paths.evidence_root / WAVE16_REVALIDATION_REL),
            "wave18_data_contract_sha256": data_contract["sha256"],
            "wave19_closure_criteria_sha256": closure_criteria["sha256"],
            "wave19_runtime_readiness_sha256": _sha256_file(paths.evidence_root / RUNTIME_READINESS_REL),
        },
    }


def _validate_request_parameters(
    path: Path,
    wave14: Mapping[str, Any],
    *,
    synthetic_fixture: bool,
) -> dict[str, Any]:
    if type(synthetic_fixture) is not bool:
        raise LifecycleInputError("synthetic_fixture must be a JSON boolean")
    params = _strict_mapping(_load_json(path, "wave22 request parameters"), "wave22 request parameters")
    _require_keys(
        params,
        (
            "schema",
            "evidence_scope",
            "target_id",
            "candidate_ids",
            "planned_command",
            "ledger_root",
            "approval_binding_store_identity",
            "budget",
            "approval_scope",
        ),
        "wave22 request parameters",
    )
    if _strict_str(params["schema"], "request_parameters.schema") != REQUEST_PARAMETERS_SCHEMA:
        raise LifecycleInputError("wave22 request parameters schema mismatch")
    expected_scope = SYNTHETIC_EVIDENCE_SCOPE if synthetic_fixture else REAL_EVIDENCE_SCOPE
    if _strict_str(params["evidence_scope"], "request_parameters.evidence_scope") != expected_scope:
        raise LifecycleInputError("wave22 request parameters evidence scope mismatch")
    if _strict_str(params["target_id"], "request_parameters.target_id") != wave14["target_id"]:
        raise LifecycleInputError("wave22 request parameters target_id does not match frozen Wave14 package")
    candidates = _string_list(params["candidate_ids"], "request_parameters.candidate_ids")
    if candidates != list(wave14["candidate_ids"]):
        raise LifecycleInputError("wave22 request parameters candidate_ids do not match frozen Wave14 package")
    planned_command = _string_list(params["planned_command"], "request_parameters.planned_command")
    ledger_root = _nonempty_str(params["ledger_root"], "request_parameters.ledger_root")
    store = _strict_mapping(
        params["approval_binding_store_identity"],
        "request_parameters.approval_binding_store_identity",
    )
    if _strict_str(store.get("store_kind"), "approval_binding_store_identity.store_kind") != "production":
        raise LifecycleInputError("request parameters must bind a production approval binding store")
    _nonempty_str(store.get("store_id"), "approval_binding_store_identity.store_id")
    budget = _strict_mapping(params["budget"], "request_parameters.budget")
    _require_keys(
        budget,
        ("max_scorer_calls", "planned_calls", "cumulative_before", "cumulative_after_if_approved", "single_use"),
        "request_parameters.budget",
    )
    if _strict_int(budget["max_scorer_calls"], "budget.max_scorer_calls") != PLANNED_EVALUATOR_CALLS:
        raise LifecycleInputError("request parameters max_scorer_calls must be 4")
    if _strict_int(budget["planned_calls"], "budget.planned_calls") != PLANNED_EVALUATOR_CALLS:
        raise LifecycleInputError("request parameters planned_calls must be 4")
    if _strict_int(budget["cumulative_before"], "budget.cumulative_before") != CUMULATIVE_EVALUATOR_CALLS:
        raise LifecycleInputError("request parameters cumulative_before must be 104")
    if _strict_int(budget["cumulative_after_if_approved"], "budget.cumulative_after_if_approved") != (
        CUMULATIVE_EVALUATOR_CALLS + PLANNED_EVALUATOR_CALLS
    ):
        raise LifecycleInputError("request parameters cumulative_after_if_approved mismatch")
    if _strict_bool(budget["single_use"], "budget.single_use") is not True:
        raise LifecycleInputError("request parameters must be single-use")
    scope = _strict_mapping(params["approval_scope"], "request_parameters.approval_scope")
    _require_keys(scope, ("target_id", "candidate_ids", "max_scorer_calls", "single_use"), "approval_scope")
    if _strict_str(scope["target_id"], "approval_scope.target_id") != wave14["target_id"]:
        raise LifecycleInputError("approval_scope target mismatch")
    if _string_list(scope["candidate_ids"], "approval_scope.candidate_ids") != list(wave14["candidate_ids"]):
        raise LifecycleInputError("approval_scope candidate mismatch")
    if _strict_int(scope["max_scorer_calls"], "approval_scope.max_scorer_calls") != PLANNED_EVALUATOR_CALLS:
        raise LifecycleInputError("approval_scope max_scorer_calls mismatch")
    if _strict_bool(scope["single_use"], "approval_scope.single_use") is not True:
        raise LifecycleInputError("approval_scope must be single-use")
    identity_sha = _sha256_bytes(_canonical_bytes(store))
    return {
        "sha256": _sha256_file(path),
        "evidence_scope": expected_scope,
        "target_id": wave14["target_id"],
        "candidate_ids": list(wave14["candidate_ids"]),
        "planned_command": planned_command,
        "ledger_root": ledger_root,
        "approval_binding_store_identity": dict(store),
        "approval_binding_store_identity_sha256": identity_sha,
        "budget": dict(budget),
        "approval_scope": dict(scope),
    }


def _live_contracts() -> dict[str, Any]:
    contracts = w19._live_contracts()
    g6 = _g6_module()
    runtime = _runtime_module()
    contracts["wave22"] = {
        "wave19_request_lifecycle_schema": w19.SCHEMA,
        "wave22_request_lifecycle_schema": SCHEMA,
        "wave19_request_schema": w19.REQUEST_SCHEMA,
        "wave22_request_schema": REQUEST_SCHEMA,
        "wave21_evidence_stage_contract_schema": getattr(g6, "SCHEMA", None),
        "g6_evidence_manifest_schema": getattr(g6, "MANIFEST_SCHEMA", EXTERNAL_EVIDENCE_SCHEMA),
        "g6_evidence_record_schema": getattr(g6, "RECORD_SCHEMA", "r7-sf1c-wave20-external-evidence-record/1.0.0"),
        "g6_evidence_record_contract": getattr(g6, "RECORD_CONTRACT", None),
        "g6_evidence_contract_version": getattr(g6, "CONTRACT_VERSION", SCHEMA_VERSION),
        "runtime_verification_schema": runtime.VERIFICATION_SCHEMA,
        "runtime_closure_mapping_schema": runtime.MAPPING_SCHEMA,
        "runtime_verification_record_contract": runtime.VERIFICATION_CONTRACT,
        "runtime_closure_mapping_record_contract": runtime.MAPPING_CONTRACT,
        "runtime_closure_contract_version": runtime.CONTRACT_VERSION,
    }
    return contracts


def _source_pins() -> dict[str, Any]:
    from tools.r7.build_sf1c_wave14_request import SOURCE_PATHS

    extra = (
        "tools/r7/sf1c_request_lifecycle.py",
        "tools/r7/sf1c_wave19_request_lifecycle.py",
        "tools/r7/sf1c_wave21_evidence_stage_contract.py",
        "tools/r7/sf1c_wave22_evidence_runtime_mapping.py",
        "tools/r7/sf1c_wave22_request_lifecycle.py",
        "tools/r7/sf1c_wave22_runtime_stage_contract.py",
    )
    paths: list[str] = []
    for rel_path in list(SOURCE_PATHS) + list(extra):
        if rel_path not in paths:
            paths.append(rel_path)
    pins = []
    for rel_path in sorted(paths):
        file_path = ROOT / rel_path
        if not file_path.is_file():
            raise LifecycleInputError(f"source pin missing: {rel_path}")
        pins.append({"path": rel_path, "sha256": _sha256_file(file_path), "bytes": file_path.stat().st_size})
    return {
        "source": "LIVE_WORKTREE_SOURCE_PINS",
        "note": "Pins bind current source bytes for the generated request; they are not an approval or a runtime identity claim.",
        "paths": pins,
    }


def _assess(
    evidence_root: Path,
    *,
    synthetic_fixture: bool,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    if type(synthetic_fixture) is not bool:
        raise LifecycleInputError("synthetic_fixture must be a JSON boolean")
    if synthetic_fixture:
        resolved = evidence_root.resolve()
        real_root = ROOT.resolve()
        if resolved == real_root or resolved.is_relative_to(real_root):
            raise LifecycleInputError("synthetic fixture evidence root must be outside the real repository")
    paths = default_paths(evidence_root)
    wave14 = w19._verify_wave14_package(evidence_root)
    revalidation = w19._verify_stale_revalidation(evidence_root, wave14)
    review = _verify_review_intake(evidence_root, paths.review_intake)
    data = w19._verify_data_contract(evidence_root, paths.data_contract)
    readiness = _verify_runtime_readiness(evidence_root, paths.runtime_readiness)
    closure = w19._verify_closure_criteria(paths.closure_criteria, data)
    expected_binding = _expected_binding(
        paths,
        data_contract=data,
        closure_criteria=closure,
    )
    external = _verify_external_evidence(
        evidence_root,
        paths,
        data_contract=_load_json(paths.data_contract, "wave18 data contract"),
        closure_criteria=_load_json(paths.closure_criteria, "wave19 closure criteria"),
        synthetic_fixture=synthetic_fixture,
        expected_binding=expected_binding,
        now_utc=now_utc,
    )
    closure_result = _verify_runtime_closure(
        evidence_root,
        paths,
        synthetic_fixture=synthetic_fixture,
        expected_binding=expected_binding,
        now_utc=now_utc,
    )
    runtime_binding = {
        "expected_scope": EXTERNAL_SYNTHETIC_SCOPE if synthetic_fixture else EXTERNAL_REAL_SCOPE,
        "expected_binding": expected_binding,
        "historical_readiness_sha256": readiness["sha256"],
    }
    g6_met = bool(external.get("met") is True and closure_result.get("met") is True)
    if g6_met:
        g6_status = "VALIDATED_EXTERNAL_EVIDENCE_AND_RUNTIME_CLOSURE"
        g6_sha = external.get("sha256")
    elif external.get("met") is not True:
        g6_status = "BLOCKED_EXTERNAL_EVIDENCE_NOT_VALID"
        g6_sha = external.get("sha256")
    else:
        g6_status = "BLOCKED_RUNTIME_CLOSURE_NOT_VALID"
        g6_sha = closure_result.get("verification_sha256")
    conditions = [
        {
            "id": "G1_FROZEN_WAVE14_REQUEST_PRESERVED",
            "met": True,
            "status": "FROZEN_WAVE14_EVIDENCE_UNCHANGED",
            "evidence_sha256": wave14["manifest_sha256"],
            "evidence_path": WAVE14_MANIFEST_REL,
            "detail": "Wave 14 request draft and all 6 manifest entries are unchanged; target/candidate scope is frozen.",
        },
        {
            "id": "G2_FROZEN_WAVE14_REQUEST_STALE_NOT_EXECUTABLE",
            "met": True,
            "status": "WAVE14_REQUEST_STALE_REVALIDATED",
            "evidence_sha256": revalidation["sha256"],
            "evidence_path": WAVE16_REVALIDATION_REL,
            "detail": "Wave 14/16 evidence proves the old draft is stale, non-executable and not approved.",
        },
        {
            "id": "G3_EXECUTION_CONTROLS_FINAL_REVIEW_ACCEPTED",
            "met": True,
            "status": "WAVE21_FINAL_REVIEW_ACCEPTED_WITH_CORRECTION",
            "evidence_sha256": review["sha256"],
            "evidence_path": REVIEW_INTAKE_REL,
            "detail": (
                "Wave 21 final independent review accepted the runtime approval-cycle removal and external "
                "evidence semantic validation for the synthetic scope; the worker request materialization "
                "stage mismatch is carried into Wave 22."
            ),
        },
        {
            "id": "G4_LATEST_DATA_CONTRACT_CLASSIFIED",
            "met": True,
            "status": "LATEST_DATA_CONTRACT_CLASSIFIED",
            "evidence_sha256": data["sha256"],
            "evidence_path": DATA_CONTRACT_REL,
            "detail": "9 open items (8 blockers + 1 gap) are bound to the latest 116-row Wave 18 classification with no new closures.",
        },
        {
            "id": "G5_REMAINING_ITEMS_CLASSIFIED_WITH_NON_SOFTWARE_CLOSURE_CRITERIA",
            "met": bool(closure.get("met") is True),
            "status": closure["status"],
            "evidence_sha256": closure.get("sha256"),
            "evidence_path": CLOSURE_CRITERIA_REL,
            "detail": "All 9 open items have item-specific non-software closure criteria, evidence classes, approval scope and validation owners.",
        },
        {
            "id": "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT",
            "met": g6_met,
            "status": g6_status,
            "evidence_sha256": g6_sha,
            "evidence_path": EXTERNAL_EVIDENCE_REL,
            "detail": (
                "Pre-approval G6 requires semantically valid external evidence for 7 findings (12 evidence records) "
                f"and {len(_runtime_module().REQUIRED_PRE_APPROVAL_COMPONENT_IDS)} PRE_APPROVAL runtime components "
                f"across all {len(_runtime_module().HISTORICAL_ITEM_IDS)} preserved historical items. "
                "WORKER_REQUEST_MATERIALIZATION is REQUEST_GENERATION and is not a pre-approval requirement; "
                "WORKER-REQUEST-001 and PRODUCT-INTEGRATION-001 are deferred; no SF-1C approval is required."
            ),
        },
    ]
    return {
        "paths": paths,
        "wave14": wave14,
        "revalidation": revalidation,
        "review": review,
        "data": data,
        "closure": closure,
        "readiness": readiness,
        "expected_binding": expected_binding,
        "runtime_binding": runtime_binding,
        "external": external,
        "runtime_closure": closure_result,
        "conditions": conditions,
        "all_conditions_met": all(condition["met"] for condition in conditions),
        "unmet_condition_ids": [condition["id"] for condition in conditions if not condition["met"]],
    }


def _phase_boundary_checks(assessment: Mapping[str, Any]) -> list[dict[str, Any]]:
    external_errors = [str(error) for error in assessment["external"].get("errors", [])]
    pre_approval_errors = [
        error
        for error in external_errors
        if "PRE_APPROVAL" in error or "POST_EXECUTION" in error or "post-execution" in error.lower()
    ]
    return [
        {
            "id": "PB1_PRE_APPROVAL_EVIDENCE_DOES_NOT_GRANT_EXECUTION_APPROVAL",
            "ok": True,
            "detail": "G6 validation inspects static request-generation evidence only; it never grants approval or authorizes execution.",
        },
        {
            "id": "PB2_POST_EXECUTION_EVIDENCE_DEFERRED",
            "ok": True,
            "detail": (
                "PRODUCT-INTEGRATION-001 run receipts, persisted BridgeResult objects and the runtime "
                "POST_EXECUTION components are deferred until after explicit approval and execution; "
                "WORKER-REQUEST-001 request-body materialization is REQUEST_GENERATION and its approval "
                "binding is POST_REQUEST_APPROVAL, never a pre-approval requirement."
            ),
        },
        {
            "id": "PB3_REQUIRED_INPUTS_OBTAINABLE_BEFORE_APPROVAL",
            "ok": True,
            "detail": (
                f"Pre-approval G6 requires only external evidence for 7 findings (12 evidence records) "
                f"and {len(_runtime_module().REQUIRED_PRE_APPROVAL_COMPONENT_IDS)} runtime PRE_APPROVAL components "
                f"across the {len(_runtime_module().HISTORICAL_ITEM_IDS)} preserved historical items; "
                "no SF-1C request or execution approval is required."
            ),
        },
        {
            "id": "PB4_POST_APPROVAL_EVIDENCE_REJECTED_FOR_PRE_APPROVAL_G6",
            "ok": True,
            "detail": (
                "The external-evidence stage contract requires PRE_APPROVAL for the 7 pre-approval findings, "
                "rejects deferred WORKER-REQUEST-001 and PRODUCT-INTEGRATION-001 records in the pre-approval manifest, "
                "and the runtime stage contract rejects PASS/CLOSED claims for deferred components including "
                "WORKER_REQUEST_MATERIALIZATION at REQUEST_GENERATION; "
                f"observed phase-boundary errors: {len(pre_approval_errors)}"
            ),
            "observed_post_execution_errors": pre_approval_errors,
        },
    ]


def _approval_section(request_package_exists: bool) -> dict[str, Any]:
    conditions = []
    for condition in APPROVAL_CONDITIONS:
        conditions.append(
            {
                "id": condition["id"],
                "description": condition["description"],
                "evaluated": False,
                "met": False,
                "status": (
                    "WAITING_FOR_REQUEST_PACKAGE"
                    if not request_package_exists
                    else "REQUIRES_SEPARATE_EXPLICIT_APPROVAL_PROCESS"
                ),
            }
        )
    return {
        "evaluated": False,
        "approval_issued": False,
        "execution_authorized": False,
        "conditions": conditions,
        "note": (
            "This static lifecycle tool never evaluates or grants approval. Even a generated "
            "READY_FOR_APPROVAL package remains unapproved; execution is separately NOT_AUTHORIZED."
        ),
    }


def _validate_request_package(
    package_dir: Path,
    evidence_root: Path,
    *,
    synthetic_fixture: bool,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    if type(synthetic_fixture) is not bool:
        raise LifecycleInputError("synthetic_fixture must be a JSON boolean")
    resolved_dir = package_dir.resolve()
    root = evidence_root.resolve()
    if not resolved_dir.is_relative_to(root):
        raise RequestIndependenceError("request package directory is outside the evidence root")
    relative_parts = resolved_dir.relative_to(root).parts
    evidence_parts = (
        relative_parts[1:]
        if relative_parts and relative_parts[0] == "r7-evidence"
        else relative_parts
    )
    if evidence_parts and HISTORICAL_EVIDENCE_DIR_RE.match(evidence_parts[0]):
        raise RequestIndependenceError(
            "request package directory is inside a historical Wave 14-21 evidence directory"
        )
    wave14_dir = (evidence_root / WAVE14_PACKAGE_REL).resolve()
    wave19_request_dir = (evidence_root / HISTORICAL_WAVE19_REQUEST_REL).resolve()
    wave20_request_dir = (evidence_root / HISTORICAL_WAVE20_REQUEST_REL).resolve()
    wave21_request_dir = (evidence_root / HISTORICAL_WAVE21_REQUEST_REL).resolve()
    for forbidden, label in (
        (wave14_dir, "frozen Wave 14 evidence"),
        (wave19_request_dir, "historical Wave 19 request directory"),
        (wave20_request_dir, "historical Wave 20 request directory"),
        (wave21_request_dir, "historical Wave 21 request directory"),
    ):
        if resolved_dir == forbidden or resolved_dir.is_relative_to(forbidden):
            raise RequestIndependenceError(f"request package directory overlaps {label}")
    package_path = resolved_dir / "request-package.json"
    package = _strict_mapping(_load_json(package_path, "generated request package"), "generated request package")
    _require_keys(
        package,
        (
            "schema",
            "status",
            "evidence_scope",
            "synthetic_only",
            "single_use",
            "execution_authorized",
            "approval_issued",
            "target_id",
            "candidate_ids",
            "wave14_independence",
            "contracts",
            "source_pins",
            "generation_conditions",
            "inputs",
            "bound_values",
            "approval_bindings_required",
            "generated_by",
            "generation_report_schema",
            "request_contract",
            "phase_boundaries",
            "no_execution_statement",
        ),
        "generated request package",
    )
    if _strict_str(package["schema"], "request_package.schema") != REQUEST_SCHEMA:
        raise RequestIndependenceError("generated request package schema mismatch")
    if _strict_str(package["status"], "request_package.status") != "READY_FOR_APPROVAL":
        raise RequestIndependenceError("generated request package is not READY_FOR_APPROVAL")
    expected_scope = SYNTHETIC_EVIDENCE_SCOPE if synthetic_fixture else REAL_EVIDENCE_SCOPE
    if _strict_str(package["evidence_scope"], "request_package.evidence_scope") != expected_scope:
        raise RequestIndependenceError("generated request package evidence scope mismatch")
    if _strict_bool(package["synthetic_only"], "request_package.synthetic_only") is not synthetic_fixture:
        raise RequestIndependenceError("generated request package synthetic_only mismatch")
    for key in ("single_use",):
        if _strict_bool(package[key], f"request_package.{key}") is not True:
            raise RequestIndependenceError(f"generated request package {key} is not true")
    for key in ("execution_authorized", "approval_issued"):
        if _strict_bool(package[key], f"request_package.{key}") is not False:
            raise RequestIndependenceError(f"generated request package must not set {key}")
    if _strict_str(package["generated_by"], "request_package.generated_by") != "tools/r7/sf1c_wave22_request_lifecycle.py":
        raise RequestIndependenceError("generated request package generator identity mismatch")
    if _strict_str(package["generation_report_schema"], "request_package.generation_report_schema") != SCHEMA:
        raise RequestIndependenceError("generated request package generation report schema mismatch")
    if _strict_bool(package["request_contract"].get("single_use"), "request_contract.single_use") is not True:
        raise RequestIndependenceError("request contract single_use mismatch")
    if _strict_bool(package["request_contract"].get("approval_issued"), "request_contract.approval_issued") is not False:
        raise RequestIndependenceError("request contract must not issue approval")
    if _strict_bool(package["request_contract"].get("execution_authorized"), "request_contract.execution_authorized") is not False:
        raise RequestIndependenceError("request contract must not authorize execution")
    if _strict_str(package["request_contract"].get("schema"), "request_contract.schema") != REQUEST_SCHEMA:
        raise RequestIndependenceError("request contract schema mismatch")
    if not _nonempty_str(package["no_execution_statement"], "request_package.no_execution_statement"):
        raise RequestIndependenceError("request package no-execution statement missing")

    # Manifest and file-set integrity.
    manifest_path = resolved_dir / "FILE-SHA.tsv"
    entries = w19._read_manifest(manifest_path, "request package manifest")
    required_paths = {
        "request-package.json",
        "request-parameters.json",
        "generation-conditions.tsv",
        "external-evidence-map.tsv",
        "runtime-closure-map.tsv",
        "phase-boundaries.json",
        "g6-validation-status.json",
        "no-execution-statement.md",
    }
    present_rels = {entry["path"] for entry in entries}
    prefixed_required = {(_rel(root, resolved_dir) + "/" + name) for name in required_paths}
    if present_rels != prefixed_required:
        raise RequestIndependenceError(
            "request package manifest file set mismatch: "
            f"unexpected={sorted(present_rels - prefixed_required)} missing={sorted(prefixed_required - present_rels)}"
        )
    w19._verify_manifest_entries(root, entries, "request package manifest")
    actual_files = {
        _rel(root, path)
        for path in resolved_dir.rglob("*")
        if path.is_file()
    }
    if actual_files != prefixed_required | {_rel(root, manifest_path)}:
        raise RequestIndependenceError("request package directory contains files not covered by its manifest")

    assessment = _assess(root, synthetic_fixture=synthetic_fixture, now_utc=now_utc)
    if not assessment["all_conditions_met"]:
        raise RequestIndependenceError("request package exists while generation conditions are unmet")
    expected_conditions = assessment["conditions"]
    if package["generation_conditions"] != expected_conditions:
        raise RequestIndependenceError("request package generation conditions do not match current evidence")
    if _strict_str(package["target_id"], "request_package.target_id") != assessment["wave14"]["target_id"]:
        raise RequestIndependenceError("request package target mismatch")
    if _string_list(package["candidate_ids"], "request_package.candidate_ids") != list(assessment["wave14"]["candidate_ids"]):
        raise RequestIndependenceError("request package candidate mismatch")
    if package["phase_boundaries"] != _phase_boundaries():
        raise RequestIndependenceError("request package phase boundaries mismatch")
    if package["contracts"] != _live_contracts():
        raise RequestIndependenceError("request package live contracts mismatch")
    if package["source_pins"] != _source_pins():
        raise RequestIndependenceError("request package source pins mismatch")
    expected_independence = {
        "wave14_manifest_sha256": WAVE14_MANIFEST_SHA256,
        "wave14_request_draft_sha256": WAVE14_REQUEST_SHA256,
        "wave14_manifest_entries_verified": 6,
        "output_dir_isolated_from_wave14": True,
        "new_request_contract_differs_from_wave14": REQUEST_SCHEMA != WAVE14_SCHEMA,
        "wave14_package_after_generation_verified": True,
    }
    if package["wave14_independence"] != expected_independence:
        raise RequestIndependenceError("request package Wave14 independence binding mismatch")
    if package["approval_bindings_required"] != _approval_bindings_required():
        raise RequestIndependenceError("request package approval binding requirements mismatch")

    expected_inputs = {
        "wave14_manifest": (WAVE14_MANIFEST_REL, assessment["wave14"]["manifest_sha256"]),
        "wave16_revalidation": (WAVE16_REVALIDATION_REL, assessment["revalidation"]["sha256"]),
        "wave22_review_intake": (REVIEW_INTAKE_REL, assessment["review"]["sha256"]),
        "wave18_data_contract": (DATA_CONTRACT_REL, assessment["data"]["sha256"]),
        "wave19_closure_criteria": (CLOSURE_CRITERIA_REL, assessment["closure"]["sha256"]),
        "wave19_runtime_readiness": (RUNTIME_READINESS_REL, assessment["readiness"]["sha256"]),
        "wave22_runtime_verification": (RUNTIME_VERIFICATION_REL, _sha256_file(root / RUNTIME_VERIFICATION_REL)),
        "wave22_external_evidence": (EXTERNAL_EVIDENCE_REL, assessment["external"]["sha256"]),
        "wave22_runtime_closure_mapping": (RUNTIME_CLOSURE_MAPPING_REL, _sha256_file(root / RUNTIME_CLOSURE_MAPPING_REL)),
        "request_parameters": (REQUEST_PARAMETERS_REL, _sha256_file(root / REQUEST_PARAMETERS_REL)),
    }
    inputs = _strict_mapping(package["inputs"], "request_package.inputs")
    if set(inputs) != set(expected_inputs):
        raise RequestIndependenceError("request package input set mismatch")
    for name, (path_rel, digest) in expected_inputs.items():
        entry = _strict_mapping(inputs[name], f"request_package.inputs.{name}")
        if set(entry) != {"path", "sha256"}:
            raise RequestIndependenceError(f"request package input entry shape mismatch: {name}")
        if _strict_str(entry["path"], f"request_package.inputs.{name}.path") != path_rel:
            raise RequestIndependenceError(f"request package input path mismatch: {name}")
        if _strict_str(entry["sha256"], f"request_package.inputs.{name}.sha256") != digest:
            raise RequestIndependenceError(f"request package input hash mismatch: {name}")
    params = _validate_request_parameters(root / REQUEST_PARAMETERS_REL, assessment["wave14"], synthetic_fixture=synthetic_fixture)
    expected_bound = {
        "planned_command": params["planned_command"],
        "ledger_root": params["ledger_root"],
        "approval_binding_store_identity": params["approval_binding_store_identity"],
        "approval_binding_store_identity_sha256": params["approval_binding_store_identity_sha256"],
        "budget": params["budget"],
        "approval_scope": params["approval_scope"],
        "target_id": assessment["wave14"]["target_id"],
        "candidate_ids": list(assessment["wave14"]["candidate_ids"]),
        "cumulative_evaluator_calls": CUMULATIVE_EVALUATOR_CALLS,
        "planned_evaluator_calls": PLANNED_EVALUATOR_CALLS,
        "external_evidence_manifest_sha256": assessment["external"]["sha256"],
        "runtime_verification_sha256": _sha256_file(root / RUNTIME_VERIFICATION_REL),
        "runtime_closure_mapping_sha256": _sha256_file(root / RUNTIME_CLOSURE_MAPPING_REL),
        "all_closure_items_open_at_wave19": True,
    }
    if package["bound_values"] != expected_bound:
        raise RequestIndependenceError("request package bound values mismatch")
    return {
        "request_package_path": _rel(root, package_path),
        "request_package_sha256": _sha256_file(package_path),
        "manifest_path": _rel(root, manifest_path),
        "manifest_sha256": _sha256_file(manifest_path),
        "manifest_entry_count": len(entries),
        "status": "READY_FOR_APPROVAL",
        "evidence_scope": expected_scope,
        "synthetic_only": bool(synthetic_fixture),
        "approval_issued": False,
        "execution_authorized": False,
        "inputs_count": len(expected_inputs),
        "wave14_independence": dict(package["wave14_independence"]),
    }


def _approval_bindings_required() -> dict[str, Any]:
    required = {}
    for key, value in w19_request_binding_defaults().items():
        required[key] = value
    required.update(
        {
            "external_evidence_semantics_required": True,
            "runtime_closure_item_evidence_required": True,
            "g6_pre_approval_evidence_does_not_grant_execution": True,
            "request_generation_deferred": ["WORKER-REQUEST-001"],
            "post_execution_evidence_deferred": ["PRODUCT-INTEGRATION-001"],
        }
    )
    return required


def w19_request_binding_defaults() -> dict[str, Any]:
    return {
        "request_package_digest_must_be_bound_by_approval": True,
        "single_use": True,
        "approver": "explicit_user_only",
        "approval_condition_ids": [condition["id"] for condition in APPROVAL_CONDITIONS],
        "note": "Generating READY_FOR_APPROVAL package is not an approval and authorizes no execution. Evidence collection is pre-approval; execution requires separate explicit approval.",
    }


def _validate_existing_package(
    paths: EvidencePaths,
    *,
    synthetic_fixture: bool,
    now_utc: datetime | None = None,
) -> dict[str, Any] | None:
    package_file = paths.request_out_dir / "request-package.json"
    if not package_file.is_file():
        return None
    return _validate_request_package(
        paths.request_out_dir,
        paths.evidence_root,
        synthetic_fixture=synthetic_fixture,
        now_utc=now_utc,
    )


def generate_request_package(
    *,
    evidence_root: Path | str = ROOT,
    out_dir: Path | str | None = None,
    synthetic_fixture: bool = False,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Generate READY_FOR_APPROVAL only when G1-G6 all hold; never approve or execute."""
    if type(synthetic_fixture) is not bool:
        raise LifecycleInputError("synthetic_fixture must be a JSON boolean")
    root = Path(evidence_root).resolve()
    if synthetic_fixture:
        real_root = ROOT.resolve()
        if root == real_root or root.is_relative_to(real_root):
            raise LifecycleInputError("synthetic fixture evidence root must be outside the real repository")
    assessment = _assess(root, synthetic_fixture=synthetic_fixture, now_utc=now_utc)
    if not assessment["all_conditions_met"]:
        raise RequestGenerationBlocked(
            "request generation blocked: " + ", ".join(assessment["unmet_condition_ids"]),
            blocked_by=assessment["unmet_condition_ids"],
        )
    paths = assessment["paths"]
    if not paths.request_parameters.is_file():
        raise RequestGenerationBlocked(
            "request generation blocked: request parameters are missing",
            blocked_by=("REQUEST_PARAMETERS_MISSING",),
        )
    params = _validate_request_parameters(
        paths.request_parameters, assessment["wave14"], synthetic_fixture=synthetic_fixture
    )
    target_dir = Path(out_dir).resolve() if out_dir is not None else paths.request_out_dir
    if not target_dir.is_relative_to(root):
        raise RequestGenerationBlocked("request output directory must stay inside the evidence root", blocked_by=("OUTPUT_PATH",))
    for forbidden_dir, code in (
        ((root / WAVE14_PACKAGE_REL).resolve(), "WAVE14_ISOLATION"),
        ((root / HISTORICAL_WAVE19_REQUEST_REL).resolve(), "WAVE19_ISOLATION"),
        ((root / HISTORICAL_WAVE20_REQUEST_REL).resolve(), "WAVE20_ISOLATION"),
        ((root / HISTORICAL_WAVE21_REQUEST_REL).resolve(), "WAVE21_ISOLATION"),
    ):
        if target_dir == forbidden_dir or target_dir.is_relative_to(forbidden_dir):
            raise RequestGenerationBlocked("request output directory overlaps historical evidence", blocked_by=(code,))
    try:
        target_parts = target_dir.relative_to(root).parts
    except ValueError:
        target_parts = ()
    evidence_parts = target_parts[1:] if target_parts and target_parts[0] == "r7-evidence" else target_parts
    if evidence_parts and HISTORICAL_EVIDENCE_DIR_RE.match(evidence_parts[0]):
        raise RequestGenerationBlocked(
            "request output directory is inside a historical Wave 14-21 evidence directory",
            blocked_by=("HISTORICAL_EVIDENCE_ISOLATION",),
        )
    if target_dir.exists() and any(target_dir.iterdir()):
        raise RequestGenerationBlocked(
            "request output directory is not empty; refusing to overwrite an existing request",
            blocked_by=("OUTPUT_NOT_EMPTY",),
        )
    before = w19._verify_wave14_package(root)
    contracts = _live_contracts()
    source_pins = _source_pins()
    input_hashes = {
        "wave14_manifest": (WAVE14_MANIFEST_REL, assessment["wave14"]["manifest_sha256"]),
        "wave16_revalidation": (WAVE16_REVALIDATION_REL, assessment["revalidation"]["sha256"]),
        "wave22_review_intake": (REVIEW_INTAKE_REL, assessment["review"]["sha256"]),
        "wave18_data_contract": (DATA_CONTRACT_REL, assessment["data"]["sha256"]),
        "wave19_closure_criteria": (CLOSURE_CRITERIA_REL, assessment["closure"]["sha256"]),
        "wave19_runtime_readiness": (RUNTIME_READINESS_REL, assessment["readiness"]["sha256"]),
        "wave22_runtime_verification": (RUNTIME_VERIFICATION_REL, _sha256_file(root / RUNTIME_VERIFICATION_REL)),
        "wave22_external_evidence": (EXTERNAL_EVIDENCE_REL, assessment["external"]["sha256"]),
        "wave22_runtime_closure_mapping": (RUNTIME_CLOSURE_MAPPING_REL, _sha256_file(root / RUNTIME_CLOSURE_MAPPING_REL)),
        "request_parameters": (REQUEST_PARAMETERS_REL, params["sha256"]),
    }
    request_package = {
        "schema": REQUEST_SCHEMA,
        "status": "READY_FOR_APPROVAL",
        "synthetic_only": bool(synthetic_fixture),
        "evidence_scope": SYNTHETIC_EVIDENCE_SCOPE if synthetic_fixture else REAL_EVIDENCE_SCOPE,
        "execution_authorized": False,
        "approval_issued": False,
        "single_use": True,
        "target_id": assessment["wave14"]["target_id"],
        "candidate_ids": list(assessment["wave14"]["candidate_ids"]),
        "generated_by": "tools/r7/sf1c_wave22_request_lifecycle.py",
        "generation_report_schema": SCHEMA,
        "request_contract": {
            "schema": REQUEST_SCHEMA,
            "single_use": True,
            "approval_issued": False,
            "execution_authorized": False,
        },
        "contracts": contracts,
        "source_pins": source_pins,
        "generation_conditions": assessment["conditions"],
        "phase_boundaries": _phase_boundaries(),
        "inputs": {name: {"path": rel, "sha256": digest} for name, (rel, digest) in input_hashes.items()},
        "bound_values": {
            "planned_command": params["planned_command"],
            "ledger_root": params["ledger_root"],
            "approval_binding_store_identity": params["approval_binding_store_identity"],
            "approval_binding_store_identity_sha256": params["approval_binding_store_identity_sha256"],
            "budget": params["budget"],
            "approval_scope": params["approval_scope"],
            "target_id": assessment["wave14"]["target_id"],
            "candidate_ids": list(assessment["wave14"]["candidate_ids"]),
            "cumulative_evaluator_calls": CUMULATIVE_EVALUATOR_CALLS,
            "planned_evaluator_calls": PLANNED_EVALUATOR_CALLS,
            "external_evidence_manifest_sha256": assessment["external"]["sha256"],
            "runtime_verification_sha256": _sha256_file(root / RUNTIME_VERIFICATION_REL),
            "runtime_closure_mapping_sha256": _sha256_file(root / RUNTIME_CLOSURE_MAPPING_REL),
            "all_closure_items_open_at_wave19": True,
        },
        "approval_bindings_required": _approval_bindings_required(),
        "wave14_independence": {
            "wave14_manifest_sha256": before["manifest_sha256"],
            "wave14_request_draft_sha256": before["request_draft_sha256"],
            "wave14_manifest_entries_verified": before["manifest_entry_count"],
            "output_dir_isolated_from_wave14": True,
            "new_request_contract_differs_from_wave14": REQUEST_SCHEMA != WAVE14_SCHEMA,
            "wave14_package_after_generation_verified": True,
        },
        "no_execution_statement": REQUEST_NO_EXECUTION_STATEMENT,
    }
    target_dir.mkdir(parents=True, exist_ok=True)
    _write_json(target_dir / "request-package.json", request_package)
    _write_json(target_dir / "request-parameters.json", _load_json(root / REQUEST_PARAMETERS_REL, "wave22 request parameters"))
    condition_lines = ["condition_id\tmet\tstatus\tevidence_sha256\tevidence_path\tdetail"]
    for condition in assessment["conditions"]:
        condition_lines.append(
            "\t".join(
                [
                    _tsv_escape(condition["id"]),
                    _tsv_escape(condition["met"]),
                    _tsv_escape(condition["status"]),
                    _tsv_escape(condition["evidence_sha256"]),
                    _tsv_escape(condition["evidence_path"]),
                    _tsv_escape(condition["detail"]),
                ]
            )
        )
    (target_dir / "generation-conditions.tsv").write_text("\n".join(condition_lines) + "\n", encoding="utf-8")
    external_lines = ["finding_id\tstatus\tevidence_class\tapproval_scopes\tverification_result\tphase\tevidence_origin"]
    for item in assessment["external"].get("items", []):
        if not isinstance(item, dict):
            continue
        external_lines.append(
            "\t".join(
                [
                    _tsv_escape(item.get("finding_id")),
                    _tsv_escape(item.get("status")),
                    _tsv_escape(item.get("evidence_class")),
                    _tsv_escape(item.get("approval_scopes")),
                    _tsv_escape(item.get("verification_result")),
                    _tsv_escape(item.get("verification_phase")),
                    _tsv_escape(item.get("evidence_origin")),
                ]
            )
        )
    (target_dir / "external-evidence-map.tsv").write_text("\n".join(external_lines) + "\n", encoding="utf-8")
    runtime_lines = ["item_id\tclosure_status\tvalidation_state\tverification_result\tevidence_origin\tphase"]
    for item in assessment["runtime_closure"].get("items", []):
        if not isinstance(item, dict):
            continue
        runtime_lines.append(
            "\t".join(
                [
                    _tsv_escape(item.get("item_id")),
                    _tsv_escape(item.get("closure_status")),
                    _tsv_escape(item.get("validation_state")),
                    _tsv_escape(item.get("verification_result")),
                    _tsv_escape(item.get("evidence_origin")),
                    _tsv_escape(item.get("verification_phase")),
                ]
            )
        )
    (target_dir / "runtime-closure-map.tsv").write_text("\n".join(runtime_lines) + "\n", encoding="utf-8")
    _write_json(target_dir / "phase-boundaries.json", _phase_boundaries())
    _write_json(
        target_dir / "g6-validation-status.json",
        {
            "schema": "r7-sf1c-wave22-g6-validation-status/1.0.0",
            "status": "VALIDATED" if assessment["conditions"][5]["met"] else "BLOCKED",
            "condition": assessment["conditions"][5],
            "expected_binding": assessment["expected_binding"],
            "runtime_binding": assessment["runtime_binding"],
            "external_evidence": {
                "status": assessment["external"].get("status"),
                "met": assessment["external"].get("met"),
                "sha256": assessment["external"].get("sha256"),
                "errors": assessment["external"].get("errors", []),
            },
            "runtime_closure": assessment["runtime_closure"],
            "phase_boundary_checks": _phase_boundary_checks(assessment),
            "execution_authorized": False,
            "approval_issued": False,
        },
    )
    (target_dir / "no-execution-statement.md").write_text(
        "# Wave 22 SF-1C Request Package — No Execution Statement\n\n"
        "This package is `READY_FOR_APPROVAL`, not `APPROVED`. It was generated by a static lifecycle tool.\n"
        "It authorizes no execution. Evidence collection is a pre-approval activity and grants no execution authority. "
        "No scorer, worker, native, docking or molecular action was performed and no evaluator budget was consumed "
        "(cumulative evaluator calls remain 104). Approval must be supplied separately and explicitly; the execution "
        "layers remain responsible for single-use approval consumption and fail-closed binding.\n",
        encoding="utf-8",
    )
    files = sorted(path for path in target_dir.iterdir() if path.is_file())
    manifest_lines = ["sha256\tbytes\tpath"]
    for file_path in files:
        manifest_lines.append(
            f"{_sha256_file(file_path)}\t{file_path.stat().st_size}\t{_rel(root, file_path)}"
        )
    manifest_path = target_dir / "FILE-SHA.tsv"
    manifest_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    after = w19._verify_wave14_package(root)
    if after["manifest_sha256"] != before["manifest_sha256"] or after["request_draft_sha256"] != before["request_draft_sha256"]:
        raise RequestIndependenceError("frozen Wave 14 evidence changed while generating request package")
    validation = _validate_request_package(target_dir, root, synthetic_fixture=synthetic_fixture, now_utc=now_utc)
    return {
        "ok": True,
        "package_validation": validation,
        "request_package_status": "READY_FOR_APPROVAL",
        "synthetic_only": bool(synthetic_fixture),
        "evidence_scope": SYNTHETIC_EVIDENCE_SCOPE if synthetic_fixture else REAL_EVIDENCE_SCOPE,
        "request_package_path": _rel(root, target_dir / "request-package.json"),
        "manifest_path": _rel(root, manifest_path),
        "request_package_sha256": _sha256_file(target_dir / "request-package.json"),
        "manifest_sha256": _sha256_file(manifest_path),
        "manifest_entry_count": len(files),
        "wave14_manifest_sha256_before": before["manifest_sha256"],
        "wave14_manifest_sha256_after": after["manifest_sha256"],
        "wave14_request_draft_sha256": before["request_draft_sha256"],
        "independence_verified": True,
        "execution_authorized": False,
        "approval_issued": False,
    }


def build_lifecycle_report(
    *,
    evidence_root: Path | str = ROOT,
    synthetic_fixture: bool = False,
    request_package_dir: Path | str | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    root = Path(evidence_root).resolve()
    paths = default_paths(root)
    if request_package_dir is not None:
        paths = replace(paths, request_out_dir=Path(request_package_dir).resolve())
    assessment = _assess(root, synthetic_fixture=synthetic_fixture, now_utc=now_utc)
    existing = _validate_existing_package(paths, synthetic_fixture=synthetic_fixture, now_utc=now_utc)
    if existing is not None and not assessment["all_conditions_met"]:
        raise LifecycleInputError("existing generated request package exists while generation conditions are unmet")
    current_state = "READY_FOR_APPROVAL" if existing is not None else "DRAFT_BLOCKED"
    params_present = paths.request_parameters.is_file()
    params_summary: dict[str, Any] = {
        "path": REQUEST_PARAMETERS_REL,
        "present": params_present,
        "sha256": None,
        "valid": False,
    }
    params_error: str | None = None
    if params_present:
        try:
            params = _validate_request_parameters(
                paths.request_parameters, assessment["wave14"], synthetic_fixture=synthetic_fixture
            )
            params_summary["sha256"] = params["sha256"]
            params_summary["valid"] = True
        except LifecycleInputError as exc:
            params_error = str(exc)
            params_summary["error"] = params_error
    if existing is not None:
        generator_status = "REQUEST_PACKAGE_GENERATED_READY_FOR_APPROVAL"
        blocked_by: list[str] = []
    elif not assessment["all_conditions_met"]:
        generator_status = "IMPLEMENTED_BLOCKED_BY_GENERATION_CONDITIONS"
        blocked_by = list(assessment["unmet_condition_ids"])
        if params_error:
            blocked_by.append("REQUEST_PARAMETERS_INVALID")
        elif not params_present:
            blocked_by.append("REQUEST_PARAMETERS_MISSING")
    elif params_error:
        generator_status = "IMPLEMENTED_BLOCKED_BY_REQUEST_PARAMETERS"
        blocked_by = ["REQUEST_PARAMETERS_INVALID"]
    elif not params_present:
        generator_status = "IMPLEMENTED_BLOCKED_BY_REQUEST_PARAMETERS"
        blocked_by = ["REQUEST_PARAMETERS_MISSING"]
    else:
        generator_status = "IMPLEMENTED_READY_TO_GENERATE"
        blocked_by = []

    closure_items = assessment["closure"]["items"]
    external_items = {item.get("finding_id"): item for item in assessment["external"].get("items", []) if isinstance(item, dict)}
    external_dependencies: list[dict[str, Any]] = []
    if closure_items:
        for item in closure_items:
            deferred = item["finding_id"] in DEFERRED_FINDING_IDS
            external_dependencies.append(
                {
                    **item,
                    "required_external_evidence_present": (
                        False if deferred else item["finding_id"] in external_items
                    ),
                    "evidence_requirement_phase": (
                        "POST_EXECUTION_DEFERRED"
                        if item["finding_id"] == "PRODUCT-INTEGRATION-001"
                        else "REQUEST_GENERATION"
                        if deferred
                        else "PRE_APPROVAL"
                    ),
                }
            )
    else:
        for item in assessment["data"]["open_items"]:
            deferred = item["finding_id"] in DEFERRED_FINDING_IDS
            external_dependencies.append(
                {
                    "finding_id": item["finding_id"],
                    "kind": item["kind"],
                    "primary_class": item["primary_class"],
                    "required_classes": list(item["required_classes"]),
                    "software_converter_closable": False,
                    "required_evidence": [],
                    "required_approval_scope": [],
                    "validation_owner_roles": [],
                    "closure_criteria": [],
                    "status": "PENDING_CLOSURE_CRITERIA",
                    "required_external_evidence_present": (
                        False if deferred else item["finding_id"] in external_items
                    ),
                    "evidence_requirement_phase": (
                        "POST_EXECUTION_DEFERRED"
                        if item["finding_id"] == "PRODUCT-INTEGRATION-001"
                        else "REQUEST_GENERATION"
                        if deferred
                        else "PRE_APPROVAL"
                    ),
                }
            )

    transitions = []
    for from_state, targets in TRANSITIONS.items():
        for to_state in targets:
            requirements = TRANSITION_REQUIREMENTS.get((from_state, to_state), ())
            required_evidence = list(requirements.keys()) if isinstance(requirements, Mapping) else list(requirements)
            transitions.append(
                {
                    "from": from_state,
                    "to": to_state,
                    "required_evidence": required_evidence,
                }
            )

    external_errors = [str(error) for error in assessment["external"].get("errors", [])]
    closure_errors = [str(error) for error in assessment["runtime_closure"].get("errors", [])]
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "mode": "SYNTHETIC_TEST_FIXTURE" if synthetic_fixture else "REAL_EVIDENCE",
        "evidence_scope": SYNTHETIC_EVIDENCE_SCOPE if synthetic_fixture else REAL_EVIDENCE_SCOPE,
        "synthetic_fixture": bool(synthetic_fixture),
        "no_execution_statement": (
            "Static lifecycle assessment only. No approval, execution authorization, scorer call, "
            "worker call, docking run, native call or molecular calculation is performed."
        ),
        "current_state": current_state,
        "request_package_exists": existing is not None,
        "request_package": existing,
        "generation_conditions": assessment["conditions"],
        "all_generation_conditions_met": assessment["all_conditions_met"],
        "unmet_generation_condition_ids": assessment["unmet_condition_ids"],
        "data_contract": {
            "schema": w19.DATA_CONTRACT_SCHEMA,
            "sha256": assessment["data"]["sha256"],
            "scope": assessment["data"]["scope"],
            "open_finding_count": 9,
            "open_blocker_count": 8,
            "open_gap_count": 1,
            "closed_finding_count": 6,
            "provenance_row_count": 116,
            "row_status_counts": assessment["data"]["row_status_counts"],
            "no_product_or_authority_object": assessment["data"]["no_product_or_authority_object"],
            "pre_approval_evidence_finding_count": len(PRE_APPROVAL_FINDING_IDS),
            "deferred_from_pre_approval_finding_ids": list(DEFERRED_FINDING_IDS),
            "request_generation_deferred_finding_ids": ["WORKER-REQUEST-001"],
            "post_execution_deferred_finding_ids": ["PRODUCT-INTEGRATION-001"],
        },
        "external_dependencies": external_dependencies,
        "external_evidence_manifest": {
            "path": EXTERNAL_EVIDENCE_REL,
            "present": assessment["external"].get("met") is True,
            "met": assessment["external"].get("met") is True,
            "status": assessment["external"].get("status"),
            "sha256": assessment["external"].get("sha256"),
            "evidence_scope": assessment["external"].get("evidence_scope"),
            "missing_item_count": len(assessment["external"].get("missing_items", [])),
            "error_count": len(external_errors),
            "errors": external_errors[:20],
            "semantic_validation_required": True,
            "required_finding_ids": assessment["external"].get("required_finding_ids", list(PRE_APPROVAL_FINDING_IDS)),
            "deferred_finding_ids": assessment["external"].get("deferred_finding_ids", list(DEFERRED_FINDING_IDS)),
            "deferred_items": assessment["external"].get("deferred_items", []),
        },
        "runtime_closure_evidence": {
            "path": RUNTIME_VERIFICATION_REL,
            "mapping_path": RUNTIME_CLOSURE_MAPPING_REL,
            "historical_readiness_path": RUNTIME_READINESS_REL,
            "historical_readiness_sha256": assessment["readiness"]["sha256"],
            "present": assessment["runtime_closure"].get("met") is True,
            "met": assessment["runtime_closure"].get("met") is True,
            "status": assessment["runtime_closure"].get("status"),
            "verification_sha256": assessment["runtime_closure"].get("verification_sha256"),
            "mapping_sha256": assessment["runtime_closure"].get("mapping_sha256"),
            "hash_verified": assessment["runtime_closure"].get("hash_verified") is True,
            "semantic_verified": assessment["runtime_closure"].get("semantic_verified") is True,
            "historical_item_count": len(assessment["runtime_closure"].get("historical_item_ids", [])),
            "historical_item_ids": list(assessment["runtime_closure"].get("historical_item_ids", [])),
            "historical_items_preserved_once": assessment["runtime_closure"].get("historical_items_preserved_once") is True,
            "required_pre_approval_component_count": len(
                assessment["runtime_closure"].get("required_pre_approval_component_ids", [])
            ),
            "deferred_component_count": len(
                assessment["runtime_closure"].get("deferred_component_ids", [])
            ),
            "missing_component_count": len(
                assessment["runtime_closure"].get("missing_component_ids", [])
            ),
            "failed_required_pre_approval_component_ids": list(
                assessment["runtime_closure"].get("failed_required_pre_approval_component_ids", [])
            ),
            "deferred_component_statuses": dict(
                assessment["runtime_closure"].get("deferred_component_statuses", {})
            ),
            "stage_dependencies": assessment["runtime_closure"].get("stage_dependencies"),
            "stage_dependencies_valid": assessment["runtime_closure"].get("stage_dependencies_valid") is True,
            "execution_approval_required_for_pre_approval": assessment["runtime_closure"].get(
                "execution_approval_required_for_pre_approval"
            ),
            "request_generation_required_for_pre_approval": assessment["runtime_closure"].get(
                "request_generation_required_for_pre_approval"
            ),
            "issuer_authority_verified": assessment["runtime_closure"].get("issuer_authority_verified") is True,
            "error_count": len(closure_errors),
            "errors": closure_errors[:20],
            "worker_request_materialization_phase": _worker_materialization_spec().get("phase"),
            "worker_request_materialization_required_for_pre_approval": bool(
                _worker_materialization_spec().get("required_for_pre_approval")
            ),
            "historical_readiness_mutated": False,
        },
        "g6_validation": {
            "status": assessment["conditions"][5]["status"],
            "met": assessment["conditions"][5]["met"],
            "external_evidence_status": assessment["external"].get("status"),
            "runtime_closure_status": assessment["runtime_closure"].get("status"),
            "expected_binding": assessment["expected_binding"],
            "runtime_expected_scope": assessment["runtime_binding"]["expected_scope"],
            "historical_readiness_sha256": assessment["readiness"]["sha256"],
            "pre_approval_only": True,
            "post_execution_evidence_deferred": True,
            "phase_boundaries": _phase_boundaries(),
            "phase_boundary_checks": _phase_boundary_checks(assessment),
            "synthetic_vs_real_or_origin_checked": True,
            "sha_match_is_not_semantic_validity": True,
        },
        "approval_dependency_assessment": {
            "g6_requires_execution_result": False,
            "pre_approval_evidence": "request-generation evidence and authority/scientific approvals that do not require this scoring run",
            "post_execution_evidence": "actual integration-bound run receipts and scoring outputs, deferred until after explicit approval and execution",
            "user_review_scope": "Wave 21 final review: align worker request materialization with REQUEST_GENERATION and remove it from pre-approval requirements while preserving the 9 historical items and all 22 runtime components; pre-approval evidence must not require an SF-1C request body, request approval or execution approval; deferred stages stay preserved.",
            "separate_execution_approval_required": True,
            "execution_authorized": False,
        },
        "request_generator": {
            "implemented": True,
            "schema": REQUEST_SCHEMA,
            "emits_status_only": "READY_FOR_APPROVAL",
            "approval_granting": False,
            "status": generator_status,
            "blocked_by": sorted(set(blocked_by)),
            "request_parameters": params_summary,
            "output_dir": _rel(root, paths.request_out_dir),
            "execution_authorized": False,
            "approval_issued": False,
        },
        "approval_phase": _approval_section(existing is not None or current_state == "READY_FOR_APPROVAL"),
        "transitions": transitions,
        "gates": {
            "wave21_final_review": "ACCEPTED_WITH_REQUIRED_CORRECTION",
            "wave20_blocker_01_05_runtime_cycle": "CLOSED",
            "worker_request_materialization_stage_alignment": "IMPLEMENTED_PENDING_INDEPENDENT_REVIEW",
            "production_factory_p0": "CLOSED",
            "execution_controls_final_review": "ACCEPTED_SYNTHETIC_SCOPE_ONLY",
            "wave22_source_synthetic_development": "SYNTHETIC_TEST_FIXTURE_ONLY" if synthetic_fixture else "IMPLEMENTED_PENDING_INDEPENDENT_REVIEW",
            "wave22_request_lifecycle": "READY_FOR_APPROVAL" if existing is not None else "DRAFT_BLOCKED",
            "wave22_request_generation": generator_status,
            "g6_external_evidence": assessment["conditions"][5]["status"],
            "runtime_closure": assessment["runtime_closure"].get("status"),
            "sf1c_execution_approval": "NOT_AUTHORIZED",
            "sf1c_real_scoring": "NOT_AUTHORIZED",
            "sf1b_additional_reentry": "PROHIBITED",
            "r7_1c_docking": "HOLD",
            "r8_scoring": "HOLD",
            "production": "HOLD",
            "cumulative_evaluator_calls": CUMULATIVE_EVALUATOR_CALLS,
        },
        "inputs": {
            "wave14_package": {
                "path": WAVE14_PACKAGE_REL,
                "manifest_sha256": assessment["wave14"]["manifest_sha256"],
                "request_draft_sha256": assessment["wave14"]["request_draft_sha256"],
            },
            "wave16_revalidation": {
                "path": WAVE16_REVALIDATION_REL,
                "sha256": assessment["revalidation"]["sha256"],
            },
            "wave22_review_intake": {
                "path": REVIEW_INTAKE_REL,
                "sha256": assessment["review"]["sha256"],
            },
            "wave18_data_contract": {
                "path": DATA_CONTRACT_REL,
                "sha256": assessment["data"]["sha256"],
            },
            "wave19_closure_criteria": {
                "path": CLOSURE_CRITERIA_REL,
                "sha256": assessment["closure"]["sha256"],
                "present": assessment["closure"]["met"],
            },
            "wave19_runtime_readiness": {
                "path": RUNTIME_READINESS_REL,
                "sha256": assessment["readiness"]["sha256"],
                "row_count": assessment["readiness"]["row_count"],
                "unconfirmed_item_count": assessment["readiness"]["unconfirmed_item_count"],
                "blocking_item_count": assessment["readiness"]["blocking_item_count"],
                "sf1c_execution_approval_present": False,
                "role": "FROZEN_HISTORICAL_BLOCKED_SNAPSHOT",
            },
            "wave22_external_evidence": {
                "path": EXTERNAL_EVIDENCE_REL,
                "sha256": assessment["external"].get("sha256"),
                "present": assessment["external"].get("met") is True,
                "status": assessment["external"].get("status"),
            },
            "wave22_runtime_verification": {
                "path": RUNTIME_VERIFICATION_REL,
                "sha256": _sha256_file(root / RUNTIME_VERIFICATION_REL) if (root / RUNTIME_VERIFICATION_REL).is_file() else None,
                "present": assessment["runtime_closure"].get("met") is True,
                "status": assessment["runtime_closure"].get("status"),
            },
            "wave22_runtime_closure_mapping": {
                "path": RUNTIME_CLOSURE_MAPPING_REL,
                "sha256": _sha256_file(root / RUNTIME_CLOSURE_MAPPING_REL) if (root / RUNTIME_CLOSURE_MAPPING_REL).is_file() else None,
                "present": assessment["runtime_closure"].get("met") is True,
            },
            "wave17_dependency_report_used": False,
        },
    }


def write_evidence(
    report: Mapping[str, Any],
    *,
    out_dir: Path | str | None = None,
    evidence_root: Path | str = ROOT,
) -> dict[str, Any]:
    root = Path(evidence_root).resolve()
    target = Path(out_dir).resolve() if out_dir is not None else root / DEFAULT_OUT_REL
    if not target.is_relative_to(root):
        raise LifecycleInputError("evidence output directory must stay inside the evidence root")
    target.mkdir(parents=True, exist_ok=True)
    _write_json(target / "lifecycle-report.json", report)

    condition_lines = ["condition_id\tmet\tstatus\tevidence_sha256\tevidence_path\tdetail"]
    for condition in report.get("generation_conditions", []):
        condition_lines.append(
            "\t".join(
                [
                    _tsv_escape(condition.get("id")),
                    _tsv_escape(condition.get("met")),
                    _tsv_escape(condition.get("status")),
                    _tsv_escape(condition.get("evidence_sha256")),
                    _tsv_escape(condition.get("evidence_path")),
                    _tsv_escape(condition.get("detail")),
                ]
            )
        )
    (target / "generation-conditions.tsv").write_text("\n".join(condition_lines) + "\n", encoding="utf-8")

    approval_lines = ["condition_id\tmet\tevaluated\tstatus\tdescription"]
    for condition in report.get("approval_phase", {}).get("conditions", []):
        approval_lines.append(
            "\t".join(
                [
                    _tsv_escape(condition.get("id")),
                    _tsv_escape(condition.get("met")),
                    _tsv_escape(condition.get("evaluated")),
                    _tsv_escape(condition.get("status")),
                    _tsv_escape(condition.get("description")),
                ]
            )
        )
    (target / "approval-conditions.tsv").write_text("\n".join(approval_lines) + "\n", encoding="utf-8")

    dependency_lines = [
        "finding_id\tkind\tprimary_class\trequired_classes\trequired_evidence\trequired_approval_scope\tvalidation_owner_roles\tstatus\texternal_evidence_present"
    ]
    for item in report.get("external_dependencies", []):
        dependency_lines.append(
            "\t".join(
                [
                    _tsv_escape(item.get("finding_id")),
                    _tsv_escape(item.get("kind")),
                    _tsv_escape(item.get("primary_class")),
                    _tsv_escape(item.get("required_classes")),
                    _tsv_escape(item.get("required_evidence")),
                    _tsv_escape(item.get("required_approval_scope")),
                    _tsv_escape(item.get("validation_owner_roles")),
                    _tsv_escape(item.get("status")),
                    _tsv_escape(item.get("required_external_evidence_present")),
                ]
            )
        )
    (target / "external-dependencies.tsv").write_text("\n".join(dependency_lines) + "\n", encoding="utf-8")

    _write_json(target / "phase-boundaries.json", report.get("g6_validation", {}).get("phase_boundaries", _phase_boundaries()))
    _write_json(
        target / "g6-validation-status.json",
        {
            "schema": "r7-sf1c-wave22-g6-validation-status/1.0.0",
            "g6_validation": report.get("g6_validation"),
            "approval_dependency_assessment": report.get("approval_dependency_assessment"),
            "external_evidence_manifest": report.get("external_evidence_manifest"),
            "runtime_closure_evidence": report.get("runtime_closure_evidence"),
            "execution_authorized": False,
            "approval_issued": False,
        },
    )
    (target / "no-execution-statement.md").write_text(
        "# Wave 22 SF-1C Request Lifecycle Evidence — No Execution Statement\n\n"
        "This evidence was produced by a static lifecycle assessment. It records no approval, no execution "
        "authorization, no scorer or worker call, no docking run, no native call and no molecular calculation. "
        "Cumulative evaluator calls remain 104. Wave 14 through Wave 21 evidence is read-only and was not re-pinned.\n",
        encoding="utf-8",
    )
    (target / "README.md").write_text(
        "# Wave 22 SF-1C Request Lifecycle Evidence\n\n"
        f"- Current state: `{report.get('current_state')}`\n"
        f"- Evidence scope: `{report.get('evidence_scope')}`\n"
        f"- G6 condition status: `{report.get('g6_validation', {}).get('status')}`\n"
        f"- Request package generated: `{report.get('request_package_exists')}`\n"
        "- No approval, execution authorization, scorer/worker/native call, docking run or molecular calculation was performed.\n"
        "- Cumulative evaluator calls: 104.\n"
        "- Historical Wave 14 through Wave 21 evidence is read-only and was not re-pinned; this directory is additive Wave 22 evidence.\n"
        "- Pre-approval evidence validation grants no execution approval; worker request materialization is deferred to REQUEST_GENERATION and post-execution evidence is deferred.\n",
        encoding="utf-8",
    )
    files = sorted(path for path in target.iterdir() if path.is_file() and path.name != "FILE-SHA.tsv")
    manifest_lines = ["sha256\tbytes\tpath"]
    for file_path in files:
        manifest_lines.append(f"{_sha256_file(file_path)}\t{file_path.stat().st_size}\t{_rel(root, file_path)}")
    manifest_path = target / "FILE-SHA.tsv"
    manifest_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "out_dir": _rel(root, target),
        "manifest_path": _rel(root, manifest_path),
        "manifest_sha256": _sha256_file(manifest_path),
        "manifest_entry_count": len(files),
        "lifecycle_report_path": _rel(root, target / "lifecycle-report.json"),
        "lifecycle_report_sha256": _sha256_file(target / "lifecycle-report.json"),
        "execution_authorized": False,
        "approval_issued": False,
    }


def _summary(report: Mapping[str, Any]) -> dict[str, Any]:
    g6 = report.get("g6_validation", {})
    phase = report.get("g6_validation", {}).get("phase_boundaries", {})
    return {
        "schema": SCHEMA,
        "current_state": report["current_state"],
        "all_generation_conditions_met": report["all_generation_conditions_met"],
        "unmet_generation_condition_ids": list(report["unmet_generation_condition_ids"]),
        "request_package_exists": report["request_package_exists"],
        "request_generator_status": report["request_generator"]["status"],
        "approval_issued": report["approval_phase"]["approval_issued"],
        "execution_authorized": report["approval_phase"]["execution_authorized"],
        "g6_status": g6.get("status"),
        "g6_met": g6.get("met"),
        "external_evidence_status": g6.get("external_evidence_status"),
        "runtime_closure_status": g6.get("runtime_closure_status"),
        "historical_readiness_sha256": g6.get("historical_readiness_sha256"),
        "phase_boundaries": phase,
        "gates": report["gates"],
        "cumulative_evaluator_calls": CUMULATIVE_EVALUATOR_CALLS,
        "scope": "SYNTHETIC_TEST_FIXTURE" if report.get("synthetic_fixture") else "REAL_EVIDENCE",
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 22 SF-1C request lifecycle assessment (static, no execution).")
    parser.add_argument("--evidence-root", default=str(ROOT))
    parser.add_argument("--synthetic-fixture", action="store_true")
    parser.add_argument("--request-package-dir", default=None)
    parser.add_argument("--write-evidence", action="store_true")
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--generate-request", action="store_true")
    parser.add_argument("--request-out-dir", default=None)
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.evidence_root)
    report = build_lifecycle_report(
        evidence_root=root,
        synthetic_fixture=args.synthetic_fixture,
        request_package_dir=args.request_package_dir,
    )
    if args.write_evidence:
        result = write_evidence(report, out_dir=args.out_dir, evidence_root=root)
        if args.summary:
            print(json.dumps({"write_evidence": result}, indent=2, sort_keys=True))
        else:
            print(f"wrote Wave 22 lifecycle evidence: {result['out_dir']} ({result['manifest_entry_count']} files)")
    if args.generate_request:
        try:
            generated = generate_request_package(
                evidence_root=root,
                out_dir=args.request_out_dir,
                synthetic_fixture=args.synthetic_fixture,
            )
        except RequestGenerationBlocked as exc:
            if args.summary:
                print(json.dumps({"request_generation_blocked": True, "blocked_by": list(exc.blocked_by), "error": str(exc)}, indent=2, sort_keys=True))
            else:
                print(f"request generation blocked: {exc}", file=sys.stderr)
            return 2
        if args.summary:
            print(json.dumps({"request_generation": generated}, indent=2, sort_keys=True))
        else:
            print(f"wrote READY_FOR_APPROVAL request package: {generated['request_package_path']}")
    if not args.write_evidence and not args.generate_request:
        if args.summary:
            print(json.dumps(_summary(report), indent=2, sort_keys=True))
        else:
            print(
                f"Wave 22 lifecycle: state={report['current_state']} "
                f"g6={report['g6_validation']['status']} "
                f"conditions_met={report['all_generation_conditions_met']} "
                f"unmet={','.join(report['unmet_generation_condition_ids']) or 'none'}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
