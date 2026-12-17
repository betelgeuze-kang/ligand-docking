#!/usr/bin/env python3
"""Build the Wave 14 SF-1C execution-request **draft** binding package.

This tool is intentionally static:

* it hashes source, artifact, and runtime files;
* it reads stored SF-1A/SF-1B/selection metadata;
* it never opens molecular payloads for scoring, never invokes a proxy/worker,
  and never calls a native scorer or docking entry point.

The emitted request is explicitly ``DRAFT_BLOCKED`` and non-executable.  The
remaining product inputs (approved pocket, reviewed runtime/scorer identity,
product context, approvals) must be supplied through a separate, explicit
approval before this package can become a real ``Sf1ScoringRequest``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.docking import r7_sf1b_sf1c_product_bridge as bridge
from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter
from betelgeuze_engine_v2.docking import external_real_scorer_inputs as inputs
from betelgeuze_engine_v2.docking import external_real_scorer_worker as worker
from betelgeuze_engine_v2.docking import external_scoring_context as context_module
from betelgeuze_engine_v2.docking import scorer_v1 as scorer

REQUEST_DRAFT_CONTRACT = "r7-sf1c-wave14-execution-request-draft/1.0.0"
SOURCE_PINS_CONTRACT = "r7-sf1c-wave14-source-pins/1.0.0"
RUNTIME_PINS_CONTRACT = "r7-sf1c-wave14-runtime-pins/1.0.0"
ARTIFACT_PINS_CONTRACT = "r7-sf1c-wave14-artifact-pins/1.0.0"
BUDGET_CONTRACT = "r7-sf1c-wave14-budget-and-stop-conditions/1.0.0"

PACKAGE_REL = "r7-evidence/r7-sf1c-wave14-request"
SELECTION_REL = "r7-evidence/r7-sf-1-selection/selection.json"
SF1A_ROOT_REL = "r7-evidence/r7-sf1a-1gpk-001"
SF1A_RUN_REL = f"{SF1A_ROOT_REL}/sf1a-run"
SF1B_ROOT_REL = "r7-evidence/r7-sf1b-1gpk-001"
SF1B_REENTRY_REL = f"{SF1B_ROOT_REL}/reentry.json"
SF1B_EXECUTION_RECORD_REL = f"{SF1B_ROOT_REL}/execution-record.json"
WAVE13_REQUEST_REL = "r7-evidence/r7-sf1b-wave13-approval/approval-request.json"
WAVE13_SOURCE_PINS_REL = "r7-evidence/r7-sf1b-wave13-approval/source-pins.json"
AGENT_A_AUDIT_REL = "r7-evidence/r7-wave14-agent-a-data-contract/audit-report.json"
AGENT_C_CONTROLS_REL = "tests/unit/test_r7_sf1c_execution_controls.py"
AGENT_C_REPORT_REL = "r7-evidence/r7-wave14-agent-c-controls/verification-report.json"
AGENT_C_AUDIT_TOOL_REL = "tools/r7/audit_wave14_execution_controls.py"
BUDGET_DOC_REL = "docs/r7/R7-ACTUAL-EXECUTION-BUDGET-AND-STOP-CONDITIONS.md"
POPULATION_REL = "r7-evidence/r7-1a3b-rev7/selection/eligibility.rows.tsv"

# Runtime code closure pinned by this request.  New Step-2 source changes must
# be reflected here (and in the Wave 14 evidence) before a request can be
# considered complete.
SOURCE_PATHS: tuple[str, ...] = (
    "betelgeuze_engine_v2/docking/authority.py",
    "betelgeuze_engine_v2/docking/external_pose_adapter.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_inputs.py",
    "betelgeuze_engine_v2/docking/external_real_scorer_worker.py",
    "betelgeuze_engine_v2/docking/external_scorer_connector.py",
    "betelgeuze_engine_v2/docking/external_scoring_context.py",
    "betelgeuze_engine_v2/docking/external_scoring_runner.py",
    "betelgeuze_engine_v2/docking/external_target_context_contract.py",
    "betelgeuze_engine_v2/docking/proposals.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_worker.py",
    "betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py",
    "betelgeuze_engine_v2/docking/r7_sf1a_molecule_artifact.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_contract_registry.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py",
    "betelgeuze_engine_v2/docking/scorer_v1.py",
    "betelgeuze_engine_v2/molecular/models.py",
    "betelgeuze_engine_v2/molecular/serialization.py",
    "tools/r7/audit_sf1b_sf1c_compatibility.py",
    "tools/r7/audit_sf1b_sf1c_data_contract.py",
    "tools/r7/build_sf1c_wave14_request.py",
    "tools/r7/run_sf1b_prepared_reentry.py",
    "docs/r7/R7-ACTUAL-EXECUTION-BUDGET-AND-STOP-CONDITIONS.md",
    "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md",
)

VERIFICATION_PATHS: tuple[str, ...] = (
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
    "tools/r7/build_sf1c_wave14_request.py",
    "tools/r7/verify_sf1c_product_connection.py",
    "tests/unit/test_r7_sf1b_sf1c_compat_w12.py",
    "tests/unit/test_r7_sf1b_sf1c_product_bridge.py",
    "tests/unit/test_r7_sf1b_sf1c_product_connection.py",
    "tests/unit/test_r7_wave14_request_package.py",
    "tests/unit/test_r7_wave14_runtime_identity.py",
    "tests/unit/test_r7_sf1c_execution_controls.py",
    AGENT_C_AUDIT_TOOL_REL,
)

CHANGE_NOTES: dict[str, str] = {
    "betelgeuze_engine_v2/molecular/serialization.py": (
        "Wave14 MAIN: canonical_system_document returns canonical JSON values "
        "instead of live torch tensors; fixes strict-JSON worker request "
        "serialization."
    ),
    "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py": (
        "Wave14 MAIN: corrected EXPECTED_SCORER_SOURCE_SHA256 from a 63-char "
        "typo to the reviewed 64-char digest."
    ),
    "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py": (
        "Wave14 Agent B: product SF-1A/SF-1B -> SF-1C bridge, synthetic/mock "
        "verification only; no scorer execution."
    ),
    "tests/unit/test_r7_sf1b_sf1c_product_connection.py": (
        "Wave14 Agent B + MAIN: synthetic bridge tests; MAIN updated the "
        "strict-JSON reconstruction test after serialization fix."
    ),
}

STOP_CONDITIONS: tuple[dict[str, str], ...] = (
    {
        "code": "hash_or_contract_mismatch",
        "condition": "입력/행/계약/동결 SHA 불일치 1건",
    },
    {
        "code": "denominator_mismatch",
        "condition": "평가 분모 등식 불일치",
    },
    {
        "code": "approval_scope_exceeded",
        "condition": "승인 artifact 범위(표적/후보 수/호출 수) 초과",
    },
    {
        "code": "unexpected_scorer_call",
        "condition": "승인되지 않은 scorer 호출 시도",
    },
    {
        "code": "timeout_900s",
        "condition": "실행기 제한 900초 초과",
    },
    {
        "code": "single_use_ledger_violation",
        "condition": "동일 승인 토큰 재사용",
    },
    {
        "code": "eligible_zero_or_negative",
        "condition": "적격 후보 0/음수 — 결과로 기록, 우회 금지",
    },
    {
        "code": "record_save_failure",
        "condition": "결과 저장 실패 (부분 결과도 보존)",
    },
)

REQUIRED_APPROVALS: tuple[str, ...] = (
    "SF-1C product pocket definition (approved geometry/policy)",
    "reviewed real NativeScorerV1 runtime identity and scorer identity/config/backend receipt",
    "SF-1C product bridge execution (product context + 4 poses)",
    "SF-1C ScoringRunApproval and Sf1ExecutionApproval",
    "SF-1C execution-control defect remediation (C1-C6, 8 documented failures)",
    "explicit user approval for SF-1C execution scope (1gpk, candidates 159/182/194/231, max 4 calls)",
)

# Wave 14 Agent C independent QA probes.  These tests intentionally fail with a
# DEFECT marker so the gaps stay visible; they must not be converted into green
# tests or skipped.  Each entry is a blocker on the SF-1C execution request.
AGENT_C_DEFECTS: tuple[dict[str, str], ...] = (
    {
        "id": "SF1C-C1-COMMAND-UNBOUND",
        "status": "OPEN_DEFECT",
        "severity": "HIGH",
        "summary": "Sf1ExecutionApproval has no command binding, and the execution command/ledger root are not part of the approved artifact.",
        "required_action": "Bind the exact execution command (and ledger root) into the approval digest and reject mismatches before execution.",
        "evidence_test": "tests/unit/test_r7_sf1c_execution_controls.py::test_control1_approval_binds_execution_command",
    },
    {
        "id": "SF1C-C2-LEDGER-UNBOUND",
        "status": "OPEN_DEFECT",
        "severity": "HIGH",
        "summary": "One consumed SF-1C approval ran a second full execution under a fresh ledger root; the approval is not bound to one ledger root.",
        "required_action": "Bind the approval/claim to a single ledger root and reject reuse under a different root.",
        "evidence_test": "tests/unit/test_r7_sf1c_execution_controls.py::test_control2_approval_is_bound_to_one_ledger_root",
    },
    {
        "id": "SF1C-C3-PRECALL-NO-ROW",
        "status": "OPEN_DEFECT",
        "severity": "MEDIUM",
        "summary": "A pre-call scorer-factory refusal consumed the approval and reserved a call but published no result or call_attempted=false row.",
        "required_action": "Publish the documented pre-call failure row/result before returning and keep the approval consumed exactly once.",
        "evidence_test": "tests/unit/test_r7_sf1c_execution_controls.py::test_control3_pre_call_failure_publishes_documented_row",
    },
    {
        "id": "SF1C-C3-CANCEL-MISCLASSIFIED",
        "status": "OPEN_DEFECT",
        "severity": "MEDIUM",
        "summary": "ScoringCallCancelled was recorded as FAILED/SCORER_RAISED/FAILED_CALL instead of CANCELLED/CALL_CANCELLED.",
        "required_action": "Classify cancellation as CANCELLED/CALL_CANCELLED consistently with the SF-0 runner accounting.",
        "evidence_test": "tests/unit/test_r7_sf1c_execution_controls.py::test_control3_cancellation_accounted_as_cancelled",
    },
    {
        "id": "SF1C-C3-RESOURCE-NO-RESULT",
        "status": "OPEN_DEFECT",
        "severity": "HIGH",
        "summary": "A resource limit after a completed call was finalized SUCCEEDED but no partial result was published; publication then failed with FAILED_PERSISTENCE.",
        "required_action": "Preserve and publish the partial evidence on resource-limit termination for the already completed call.",
        "evidence_test": "tests/unit/test_r7_sf1c_execution_controls.py::test_control3_resource_limit_after_success_publishes_partial_evidence",
    },
    {
        "id": "SF1C-C4-NATIVE-COUNTER-UNCHECKED",
        "status": "OPEN_DEFECT",
        "severity": "HIGH",
        "summary": "The result verifier accepted real_scorer_calls=4 with a zero native evaluator-counter delta; no cross-check binds the evaluator counter to the reported real-call count.",
        "required_action": "Require evaluator_calls_after - evaluator_calls_before to match the real scorer call count and reject mismatches.",
        "evidence_test": "tests/unit/test_r7_sf1c_execution_controls.py::test_control4_real_call_claim_requires_matching_evaluator_counter_delta",
    },
    {
        "id": "SF1C-C5-ORDER-UNCHECKED",
        "status": "OPEN_DEFECT",
        "severity": "HIGH",
        "summary": "The persistent ledger accepted publish_result while the reserved call was still ATTEMPTED; no ordering guard exists.",
        "required_action": "Fence publication behind finalize_call and fail closed for any out-of-order publish/reserve/finalize transition.",
        "evidence_test": "tests/unit/test_r7_sf1c_execution_controls.py::test_control5_publish_before_finalize_fails_closed",
    },
    {
        "id": "SF1C-C6-REQUEST-UNBOUND",
        "status": "OPEN_DEFECT",
        "severity": "MEDIUM",
        "summary": "Approval/claim/call ledger records contain no binding to the SF-1C request package, command, or evaluator budget.",
        "required_action": "Bind request_package_sha256, command_sha256, and evaluator_calls_before/after into the approval, claim, and call ledger records.",
        "evidence_test": "tests/unit/test_r7_sf1c_execution_controls.py::test_control6_claim_binds_sf1c_request_package_and_evaluator_budget",
    },
)

BLOCKERS: tuple[dict[str, str], ...] = (
    {
        "id": "PIN-RUNTIME-IDENTITY",
        "status": "OPEN",
        "severity": "BLOCKER",
        "summary": (
            "No reviewed real NativeScorerV1 runtime identity pin exists in the "
            "evidence tree. Wave4 verification values are synthetic; the current "
            "native extension metadata was observed read-only but has not been "
            "ratified as an approval artifact."
        ),
        "required_action": (
            "Freeze and review a real NativeScorerV1 identity pin containing "
            "backend_version, rustc_version, target_triple, build flags, and file "
            "hashes before SF-1C approval."
        ),
    },
    {
        "id": "PIN-SCORER-IDENTITY",
        "status": "OPEN",
        "severity": "BLOCKER",
        "summary": (
            "No reviewed SF-1C ScorerIdentityPin + ScorerV1Config + "
            "ScorerBackendOptions + ScorerBackendReceipt artifact exists."
        ),
        "required_action": (
            "Generate the real scorer identity/backend receipt with the actual "
            "runtime metadata and bind it to the SF-1C approval."
        ),
    },
    {
        "id": "POCKET-AUTHORITY-001",
        "status": "OPEN",
        "severity": "BLOCKER",
        "summary": (
            "No approved product PocketDefinition exists. SF-1A receptor metadata "
            "contains all 4,162 receptor atoms as pocket_atom_indices but no "
            "product center/radius/method; the product bridge requires a "
            "caller-approved pocket bound to the product coordinate frame."
        ),
        "required_action": (
            "Supply an explicitly reviewed pocket definition; do not infer one "
            "from all-receptor atoms or invent a spatial pocket."
        ),
    },
    {
        "id": "SF1C-REQUEST-001",
        "status": "OPEN",
        "severity": "BLOCKER",
        "summary": (
            "The executable Sf1ScoringRequest has not been built: product context, "
            "prepared_target identity, product proposals, and per-candidate "
            "prepared inputs are absent from this draft."
        ),
        "required_action": (
            "Build the real product objects from the approved pocket/scorer "
            "inputs and bind their identity hashes into the request."
        ),
    },
    {
        "id": "SF1C-APPROVAL-001",
        "status": "OPEN",
        "severity": "BLOCKER",
        "summary": (
            "No SF-1C ScoringRunApproval or Sf1ExecutionApproval exists. The "
            "Wave13 approval request is SF-1B only and its status remains "
            "PENDING_APPROVAL as a historical record."
        ),
        "required_action": (
            "Request separate explicit SF-1C approval after all other blockers "
            "are closed; do not reuse SF-1A/SF-1B approvals."
        ),
    },
    {
        "id": "PRODUCT-INTEGRATION-001",
        "status": "OPEN",
        "severity": "BLOCKER",
        "summary": (
            "No stored product-bridge output exists: Agent A records 0 product "
            "context/proposal/pose/prepared/worker-request objects. B's synthetic "
            "fixture shares poses and does not establish real runtime readiness."
        ),
        "required_action": (
            "Materialize and preserve the real product objects on stored SF-1A "
            "inputs under separate approval, then validate the complete entry "
            "path with four distinct candidate poses before execution."
        ),
    },
    {
        "id": "RUNTIME-METADATA-REVIEW",
        "status": "OPEN",
        "severity": "BLOCKER",
        "summary": (
            "The observed build_info metadata matches the installed extension "
            "file hash, but it is not yet linked to a reviewed runtime pin "
            "artifact or approval."
        ),
        "required_action": (
            "Bind the observed build_info metadata into a reviewed runtime pin "
            "and re-verify the extension/Cargo.lock/scorer source hashes."
        ),
    },
)

RESOLVED_ISSUES: tuple[dict[str, str], ...] = (
    {
        "id": "WORKER-STRICT-JSON-FIX",
        "status": "RESOLVED",
        "summary": (
            "canonical_system_document now returns canonical_json_value(payload); "
            "strict JSON serialization and worker reconstruction pass."
        ),
        "verification": (
            "tests/unit/test_r7_sf1b_sf1c_product_connection.py::"
            "test_bridge_request_is_strict_json_and_worker_reconstruction_succeeds"
        ),
    },
    {
        "id": "SCORER-SOURCE-PIN-TYPO-FIX",
        "status": "RESOLVED",
        "summary": (
            "EXPECTED_SCORER_SOURCE_SHA256 corrected from a 63-char typo to the "
            "reviewed 64-char digest in adapter, audit tool, tests, and docs."
        ),
        "verification": "tests/unit/test_r7_wave14_runtime_identity.py",
    },
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _file_record(path: Path, repo_root: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"required file is missing: {path}")
    data = path.read_bytes()
    return {
        "path": path.relative_to(repo_root).as_posix(),
        "sha256": _sha256_bytes(data),
        "bytes": len(data),
    }


def _load_json(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"required JSON is missing ({label}): {path}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a JSON object: {path}")
    return value


def _mapping_of_lists(rows: Any, label: str) -> dict[str, list[Any]]:
    if not isinstance(rows, list):
        raise ValueError(f"{label} must be a list")
    result: dict[str, list[Any]] = {}
    for row in rows:
        if not isinstance(row, list) or len(row) < 2 or not isinstance(row[0], str):
            raise ValueError(f"{label} contains an invalid binding row: {row!r}")
        result[row[0]] = row[1:]
    return result


def _contracts() -> dict[str, str]:
    return {
        "entry": entry.SF1_ENTRY_CONTRACT,
        "scoring_request": entry.SF1_SCORING_REQUEST_CONTRACT,
        "execution_approval": entry.SF1_EXECUTION_APPROVAL_CONTRACT,
        "run_approval": entry.APPROVAL_CONTRACT,
        "score_result": entry.SF1_SCORE_RESULT_CONTRACT,
        "scoring_run_result": entry.SF1_RESULT_CONTRACT,
        "call_accounting": entry.SF1_CALL_ACCOUNTING_CONTRACT,
        "product_context": context_module.EXTERNAL_SCORING_CONTEXT_CONTRACT,
        "product_bridge": bridge.SF1C_PRODUCT_BRIDGE_CONTRACT,
        "product_bridge_amendment": bridge.SF1C_PRODUCT_BRIDGE_AMENDMENT_CONTRACT,
        "worker_request": worker.WORKER_REQUEST_CONTRACT,
        "worker_response": worker.WORKER_RESPONSE_CONTRACT,
        "scorer_identity_pin": inputs.SCORER_IDENTITY_PIN_CONTRACT,
        "native_extension_pin": inputs.NATIVE_EXTENSION_PIN_CONTRACT,
        "backend_receipt_binding": inputs.BACKEND_RECEIPT_BINDING_CONTRACT,
        "prepared_target": inputs.PREPARED_TARGET_INPUT_CONTRACT,
        "prepared_candidate": inputs.PREPARED_CANDIDATE_INPUT_CONTRACT,
        "real_scorer_input": inputs.REAL_SCORER_INPUT_CONTRACT,
        "scorer_v1_id": scorer.SCORER_V1_ID,
        "scorer_v1_version": scorer.SCORER_V1_VERSION,
        "scorer_v1_score_id": scorer.SCORER_V1_SCORE_ID,
        "scorer_config_schema": scorer.SCORER_V1_CONFIG_SCHEMA_ID,
        "scorer_context_schema": scorer.SCORER_V1_CONTEXT_SCHEMA_ID,
        "scorer_backend_receipt_schema": scorer.SCORER_V1_BACKEND_RECEIPT_SCHEMA_ID,
    }


def _build_source_pins(repo_root: Path) -> dict[str, Any]:
    wave13_sources: dict[str, Any] = {}
    wave13_path = repo_root / WAVE13_SOURCE_PINS_REL
    if wave13_path.is_file():
        wave13_payload = _load_json(wave13_path, "Wave13 source pins")
        raw_sources = wave13_payload.get("sources")
        if isinstance(raw_sources, dict):
            wave13_sources = raw_sources

    sources: dict[str, Any] = {}
    for rel in SOURCE_PATHS:
        path = repo_root / rel
        record = _file_record(path, repo_root)
        previous = wave13_sources.get(rel)
        prior_sha = previous.get("current_sha256") if isinstance(previous, dict) else None
        record["wave13_pinned_sha256"] = prior_sha
        record["changed_since_wave13_pin"] = (
            None if prior_sha is None else prior_sha != record["sha256"]
        )
        note = CHANGE_NOTES.get(rel)
        if note is not None:
            record["wave14_change_note"] = note
        sources[rel] = record

    verification: dict[str, Any] = {}
    for rel in VERIFICATION_PATHS:
        record = _file_record(repo_root / rel, repo_root)
        verification[rel] = {"sha256": record["sha256"], "bytes": record["bytes"]}

    return {
        "contract": SOURCE_PINS_CONTRACT,
        "execution_source_mode": (
            "pins refer to the current Wave14 worktree; no historical evidence "
            "was modified or re-attached"
        ),
        "baseline": None,
        "baseline_note": (
            "No new SF1C baseline snapshot is invented. Wave13 baseline pins remain "
            "historical Wave13 records and are not the SF1C execution source."
        ),
        "source_pins_file": "source-pins.json",
        "source_count": len(sources),
        "sources": sources,
        "verification_tools": verification,
        "wave14_change_notes": dict(CHANGE_NOTES),
    }


def _runtime_records(repo_root: Path) -> dict[str, Any]:
    extension_path = Path(
        "/home/betelgeuze/.local/lib/python3.10/site-packages/"
        "betelgeuze_engine_v2_native/"
        "betelgeuze_engine_v2_native.cpython-310-x86_64-linux-gnu.so"
    )
    cargo_lock = repo_root / "rust_engine_v2/Cargo.lock"
    scorer_source = repo_root / "betelgeuze_engine_v2/docking/scorer_v1.py"
    extension_sha = (
        _sha256_file(extension_path) if extension_path.is_file() else None
    )
    cargo_sha = _sha256_file(cargo_lock) if cargo_lock.is_file() else None
    scorer_sha = _sha256_file(scorer_source) if scorer_source.is_file() else None

    expected_extension = adapter.EXPECTED_NATIVE_EXTENSION_SHA256
    expected_cargo = adapter.EXPECTED_CARGO_LOCK_SHA256
    expected_scorer = adapter.EXPECTED_SCORER_SOURCE_SHA256

    observed_build_info = {
        "backend_id": "rust_cpu_required",
        "backend_version": "0.2.0-rc.6",
        "crate_name": "betelgeuze_engine_v2_native",
        "rustc_version": "rustc 1.93.0 (254b59607 2026-01-19)",
        "target_triple": "x86_64-unknown-linux-gnu",
        "build_flags": {
            "profile": "release",
            "codegen-units": "1",
            "debug": "false",
            "lto": "fat",
            "opt-level": "3",
            "panic": "abort",
            "strip": "symbols",
        },
        "cargo_features": ["extension-module"],
        "cargo_lock_sha256": expected_cargo,
        "native_source_closure_sha256": (
            "474f2351ac576e66f9609d22d509ca0a5faea81bbfd8955c1a89d455d6ad0be6"
        ),
        "native_source_file_count": 24,
        "extension_sha256_observed": extension_sha,
        "observation_method": (
            "read-only build_info() metadata probe during Wave14 audit; no "
            "scorer/docking call, worker call, or molecular payload scoring"
        ),
        "approved": False,
        "review_status": "OBSERVED_NOT_APPROVED",
    }

    return {
        "contract": RUNTIME_PINS_CONTRACT,
        "review_status": "OBSERVED_NOT_APPROVED",
        "adapter_expected_pins": {
            "native_extension_sha256": expected_extension,
            "cargo_lock_sha256": expected_cargo,
            "scorer_source_sha256": expected_scorer,
        },
        "observed_runtime_files": {
            "native_extension": {
                "path": str(extension_path),
                "exists": extension_path.is_file(),
                "sha256": extension_sha,
                "matches_adapter_pin": (
                    extension_sha == expected_extension
                    if extension_sha is not None
                    else None
                ),
            },
            "cargo_lock": {
                "path": "rust_engine_v2/Cargo.lock",
                "exists": cargo_lock.is_file(),
                "sha256": cargo_sha,
                "matches_adapter_pin": (
                    cargo_sha == expected_cargo if cargo_sha is not None else None
                ),
            },
            "scorer_source": {
                "path": "betelgeuze_engine_v2/docking/scorer_v1.py",
                "exists": scorer_source.is_file(),
                "sha256": scorer_sha,
                "matches_adapter_pin": (
                    scorer_sha == expected_scorer if scorer_sha is not None else None
                ),
            },
        },
        "entry_source": {
            "path": "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
            "sha256": entry.entry_module_source_sha256(),
            "contract": entry.SF1_ENTRY_CONTRACT,
        },
        "observed_build_info": observed_build_info,
        "notes": [
            "This file is evidence of an observation, not a reviewed/approved "
            "runtime identity pin.",
            "Wave4 verification fixtures use synthetic build metadata and are not "
            "evidence for the real SF-1C runtime.",
            "SF-1C execution remains NOT_AUTHORIZED.",
        ],
    }


def _load_agent_a_audit(repo_root: Path) -> dict[str, Any]:
    """Load the read-only data-contract audit that this draft relies on."""
    audit_path = repo_root / AGENT_A_AUDIT_REL
    audit = _load_json(audit_path, "Agent A data-contract audit")
    summary = audit.get("classification_summary")
    mapping = audit.get("resolution_mapping")
    if not isinstance(summary, dict) or not isinstance(mapping, dict):
        raise ValueError("Agent A audit lacks classification_summary/resolution_mapping")
    remaining: list[dict[str, Any]] = []
    for kind, severity in (("blockers", "BLOCKER"), ("gaps", "GAP")):
        entries = mapping.get(kind)
        if not isinstance(entries, list):
            raise ValueError(f"Agent A audit mapping has no {kind}")
        for entry in entries:
            if entry.get("resolved") is not False:
                continue
            remaining.append(
                {
                    "id": entry.get("id"),
                    "severity": severity,
                    "status": entry.get("status"),
                    "summary": entry.get("mechanism"),
                    "required_action": entry.get("requirement")
                    or "Close with materialized SF-1C evidence before execution.",
                }
            )
    remaining_ids = {item.get("id") for item in remaining}
    expected_ids = set(summary.get("remaining_ids", []))
    if (
        remaining_ids != expected_ids
        or len(remaining) != summary.get("remaining_count")
        or sum(1 for item in remaining if item["severity"] == "BLOCKER")
        != summary.get("remaining_blocker_count")
        or sum(1 for item in remaining if item["severity"] == "GAP")
        != summary.get("remaining_gap_count")
    ):
        raise ValueError("Agent A audit classification counts are inconsistent")
    return {
        "file": _file_record(audit_path, repo_root),
        "classification_basis": audit.get("classification_basis"),
        "classification_summary": summary,
        "remaining_findings": remaining,
        "conclusions": audit.get("conclusions"),
        "required_request_fields": audit.get("sf1c_request_required_fields"),
        "no_execution_statement": audit.get("no_execution_statement"),
    }


def _build_artifact_pins(repo_root: Path) -> dict[str, Any]:
    selection = _load_json(repo_root / SELECTION_REL, "selection")
    selection_file = _file_record(repo_root / SELECTION_REL, repo_root)
    candidate_ids = list(selection.get("candidate_ids", []))
    if candidate_ids != [
        "1gpk_159",
        "1gpk_182",
        "1gpk_194",
        "1gpk_231",
    ]:
        raise ValueError(f"unexpected Wave14 selection candidates: {candidate_ids!r}")

    sf1a_root = repo_root / SF1A_ROOT_REL
    run_dir = repo_root / SF1A_RUN_REL
    approval_path = sf1a_root / "approval.json"
    run_approval_path = run_dir / "approval.json"
    manifest_path = run_dir / "artifact_manifest.json"
    claim_path = sf1a_root / "claim.json"
    claim_receipt_path = run_dir / "claim_receipt.json"
    manifest = _load_json(manifest_path, "SF1A manifest")
    sf1a_approval = _load_json(approval_path, "SF1A approval")
    run_identity = manifest.get("run_identity", {})

    if list(sf1a_approval.get("candidate_ids", [])) != candidate_ids:
        raise ValueError("SF1A approval candidates do not match selection")
    if list(manifest.get("required_candidate_ids", [])) != candidate_ids:
        raise ValueError("SF1A manifest candidates do not match selection")
    if manifest.get("complete") is not True:
        raise ValueError("SF1A manifest is not complete")
    if manifest.get("status") != "COMPLETED":
        raise ValueError("SF1A manifest status is not COMPLETED")

    def candidate_record(cid: str) -> dict[str, Any]:
        node = manifest.get("candidates", {}).get(cid, {})
        artifact = node.get("artifact", {})
        return {
            "status": node.get("status"),
            "artifact_directory": node.get("artifact_directory"),
            "atom_count": artifact.get("atom_count"),
            "heavy_atom_count": artifact.get("heavy_atom_count"),
            "explicit_hydrogen_count": artifact.get("explicit_hydrogen_count"),
            "coordinates_sha256": artifact.get("coordinates_sha256"),
            "charge_sha256": artifact.get("charge_sha256"),
            "topology_sha256": artifact.get("topology_sha256"),
            "identity_sha256": artifact.get("identity_sha256"),
            "file_sha256": artifact.get("file_sha256"),
        }

    sf1b_files: dict[str, Any] = {}
    for path in sorted((repo_root / SF1B_ROOT_REL).iterdir()):
        if path.is_file():
            sf1b_files[path.name] = _file_record(path, repo_root)

    reentry = _load_json(repo_root / SF1B_REENTRY_REL, "SF1B reentry")
    execution_record = _load_json(
        repo_root / SF1B_EXECUTION_RECORD_REL, "SF1B execution record"
    )
    if reentry.get("status") != "PREPARED_CONTEXT_ONLY":
        raise ValueError("SF1B reentry is not PREPARED_CONTEXT_ONLY")
    if reentry.get("scorer_called") is not False or reentry.get("evaluator_calls") != 0:
        raise ValueError("SF1B reentry unexpectedly records scorer/evaluator calls")
    manifest_file_sha = _sha256_file(manifest_path)
    if reentry.get("source_manifest_sha256") != manifest_file_sha:
        raise ValueError("SF1B reentry source manifest SHA does not match SF1A manifest")

    context = reentry.get("context", {})
    proposal_rows = reentry.get("proposal_identities", [])
    proposals = _mapping_of_lists(proposal_rows, "proposal_identities")
    ligand_rows = context.get("ligand_system_sha256", [])
    ligands = _mapping_of_lists(ligand_rows, "ligand_system_sha256")
    binding_rows = context.get("candidate_bindings", [])
    bindings = _mapping_of_lists(binding_rows, "candidate_bindings")
    if list(proposals) != candidate_ids:
        raise ValueError("SF1B proposal identity order does not match candidates")

    per_candidate = []
    for cid in candidate_ids:
        per_candidate.append(
            {
                "candidate_id": cid,
                "sf1b_proposal_identity_sha256": proposals[cid][0],
                "sf1b_ligand_system_sha256": (
                    ligands[cid][0] if cid in ligands else None
                ),
                "sf1b_candidate_binding_tail": list(bindings.get(cid, [])),
                "sf1a_candidate": candidate_record(cid),
                "product_proposal_fingerprint_sha256": None,
                "product_pose_candidate_id": None,
            }
        )

    population_path = repo_root / POPULATION_REL
    population_record = (
        _file_record(population_path, repo_root) if population_path.is_file() else None
    )

    wave13_request_path = repo_root / WAVE13_REQUEST_REL
    wave13_request = _load_json(wave13_request_path, "Wave13 approval request")

    return {
        "contract": ARTIFACT_PINS_CONTRACT,
        "selection": {
            "file": selection_file,
            "contract": selection.get("contract"),
            "candidate_set_contract": selection.get("candidate_set_contract"),
            "selection_sha256": selection.get("selection_sha256"),
            "candidate_set_sha256": selection.get("candidate_set_sha256"),
            "candidate_ids": candidate_ids,
            "rule_id": selection.get("rule_id"),
            "selected_target": selection.get("selected_target"),
            "eligible_targets": selection.get("eligible_targets"),
            "population": selection.get("population"),
            "population_file": population_record,
        },
        "sf1a": {
            "root_read": f"{SF1A_ROOT_REL}/",
            "run_dir": f"{SF1A_RUN_REL}/",
            "approval_file": _file_record(approval_path, repo_root),
            "run_approval_file": _file_record(run_approval_path, repo_root),
            "manifest_file": _file_record(manifest_path, repo_root),
            "claim_file": _file_record(claim_path, repo_root),
            "claim_receipt_file": _file_record(claim_receipt_path, repo_root),
            "manifest_contract": manifest.get("contract"),
            "manifest_status": manifest.get("status"),
            "size_counts": manifest.get("counts"),
            "approval_id": sf1a_approval.get("approval_id"),
            "approval_contract": sf1a_approval.get("contract"),
            "approval_status": sf1a_approval.get("status"),
            "approval_nonce": sf1a_approval.get("approval_nonce"),
            "candidate_ids": candidate_ids,
            "evaluator_calls_allowed": sf1a_approval.get("evaluator_calls_allowed"),
            "evaluator_global_calls_before": sf1a_approval.get(
                "evaluator_global_calls_before"
            ),
            "run_identity": {
                "approval_sha256": run_identity.get("approval_sha256"),
                "claim_sha256": run_identity.get("claim_sha256"),
                "candidate_ids": run_identity.get("candidate_ids"),
                "target_id": run_identity.get("target_id"),
                "preparation_policy": run_identity.get("preparation_policy"),
            },
            "per_candidate": {
                cid: candidate_record(cid) for cid in candidate_ids
            },
        },
        "sf1b": {
            "reentry": {k: reentry.get(k) for k in (
                "contract",
                "status",
                "target_id",
                "evaluator_calls",
                "scorer_called",
                "source_manifest_sha256",
                "artifact_digests",
                "proposal_identities",
                "worker_dry_run",
            )},
            "reentry_facts": {
                "context_contract": context.get("contract"),
                "context_artifact_sha256": context.get("artifact_sha256"),
                "common_target_sha256": context.get("common_target_sha256"),
                "receptor_system_sha256": context.get("receptor_system_sha256"),
                "reference_identity_sha256": context.get("reference_identity_sha256"),
                "reference_coordinates_sha256": context.get(
                    "reference_coordinates_sha256"
                ),
                "pocket_definition_sha256": context.get("pocket_definition_sha256"),
                "candidate_bindings": context.get("candidate_bindings"),
                "proposal_identity_count": len(proposals),
                "candidate_count": len(candidate_ids),
            },
            "canonical_reentry_file_sha256": _sha256_file(repo_root / SF1B_REENTRY_REL),
            "execution_record": _file_record(
                repo_root / SF1B_EXECUTION_RECORD_REL, repo_root
            ),
            "execution_summary": {
                "approval_id": execution_record.get("approval_id"),
                "execution_count": execution_record.get("execution_count"),
                "retries": execution_record.get("retries"),
                "max_reentries": execution_record.get("max_reentries"),
                "approval_request_sha256": execution_record.get(
                    "approval_request_sha256"
                ),
                "approval_request_status_preserved": execution_record.get(
                    "approval_request_status_preserved"
                ),
                "input_mode": execution_record.get("input_mode"),
                "input_run_dir": execution_record.get("input_run_dir"),
                "output_path": execution_record.get("output_path"),
                "output_sha256": execution_record.get("postcheck", {}).get(
                    "output_sha256"
                ),
                "scorer_called": execution_record.get("postcheck", {}).get(
                    "scorer_called"
                ),
                "evaluator_calls": execution_record.get("postcheck", {}).get(
                    "evaluator_calls"
                ),
            },
            "all_files": sf1b_files,
        },
        "wave13_prior": {
            "approval_request_file": {
                "path": WAVE13_REQUEST_REL,
                "sha256": _sha256_file(wave13_request_path),
            },
            "status": wave13_request.get("status"),
            "scope_note": (
                "Wave13 approval request is SF-1B only and remains PENDING_APPROVAL; "
                "it is not an SF-1C approval."
            ),
        },
        "per_candidate": per_candidate,
        "candidate_ids": candidate_ids,
        "data_contract_audit": _load_agent_a_audit(repo_root),
    }


def _build_budget_and_stop_conditions(repo_root: Path) -> dict[str, Any]:
    budget_doc_path = repo_root / BUDGET_DOC_REL
    return {
        "contract": BUDGET_CONTRACT,
        "source_document": _file_record(budget_doc_path, repo_root),
        "budget_document": {
            "stage": "SF-1",
            "scope": "적격 표적 1개, 후보 4개",
            "max_scorer_calls": 4,
            "status": "DRAFT_NOT_AUTHORIZED",
            "candidate_ids": [
                "1gpk_159",
                "1gpk_182",
                "1gpk_194",
                "1gpk_231",
            ],
            "target_id": "1gpk",
        },
        "entry_runtime_limits": {
            "max_calls": entry.SF1_MAX_CALLS,
            "max_wall_seconds": entry.SF1_MAX_WALL_SECONDS,
            "max_call_wall_seconds": entry.SF1_MAX_CALL_WALL_SECONDS,
        },
        "adapter_runtime_limits": {
            "max_call_wall_seconds": adapter.SF1_MAX_CALL_WALL_SECONDS,
            "max_address_space_bytes": adapter.SF1_MAX_ADDRESS_SPACE_BYTES,
            "parent_peak_rss_limit_bytes": adapter.SF1_MAX_RSS_BYTES,
        },
        "budget_document_limits": {
            "executor_timeout_seconds": 900,
            "timeout_stop_code": "timeout_900s",
        },
        "evaluator_accounting": {
            "cumulative_before": 104,
            "allowed_for_this_draft": 0,
            "planned_if_explicitly_approved": 4,
            "cumulative_after_if_approved_and_completed": 108,
            "max_retries": 0,
            "max_backfills": 0,
        },
        "stop_conditions": [dict(item) for item in STOP_CONDITIONS],
        "approval_boundary": {
            "static_correction_synthetic_mock_dry_run_docs": "allowed_under_current_hold",
            "actual_sf1c_scoring": "NOT_AUTHORIZED",
            "actual_docking": "HOLD",
            "production": "HOLD",
        },
        "notes": [
            "The execution-entry wall limit is 300 s; the budget document's "
            "executor timeout stop code is timeout_900s (900 s). Both are bound "
            "here without changing either source.",
            "No retry/backfill is permitted for the SF-1 4-call diagnostic.",
        ],
    }


def build_request_package(repo_root: Path = ROOT) -> dict[str, Any]:
    repo_root = Path(repo_root).resolve()
    selection = _load_json(repo_root / SELECTION_REL, "selection")
    artifacts = _build_artifact_pins(repo_root)
    source_pins = _build_source_pins(repo_root)
    runtime_pins = _runtime_records(repo_root)
    budget = _build_budget_and_stop_conditions(repo_root)
    contracts = _contracts()

    candidate_ids = artifacts["candidate_ids"]
    if list(selection.get("candidate_ids", [])) != candidate_ids:
        raise ValueError("selection candidate order changed while building request")

    audit = artifacts["data_contract_audit"]
    existing_blocker_ids = {item["id"] for item in BLOCKERS}
    audit_blockers = [
        {
            "id": finding["id"],
            "status": "OPEN_NOT_MATERIALIZED",
            "severity": finding["severity"],
            "summary": finding["summary"],
            "required_action": finding["required_action"],
        }
        for finding in audit["remaining_findings"]
        if finding["id"] not in existing_blocker_ids
    ]
    request_blockers = [dict(item) for item in BLOCKERS] + audit_blockers
    existing_blocker_ids = {item["id"] for item in request_blockers}
    c_blockers = [
        dict(item)
        for item in AGENT_C_DEFECTS
        if item["id"] not in existing_blocker_ids
    ]
    request_blockers.extend(c_blockers)
    c_controls_path = repo_root / AGENT_C_CONTROLS_REL
    c_report_path = repo_root / AGENT_C_REPORT_REL
    c_audit_tool_path = repo_root / AGENT_C_AUDIT_TOOL_REL
    c_controls_record = _file_record(c_controls_path, repo_root)
    c_audit_tool_record = _file_record(c_audit_tool_path, repo_root)
    c_report_summary = None
    if c_report_path.is_file():
        c_report_data = json.loads(c_report_path.read_text(encoding="utf-8"))
        c_report_summary = {
            "status": c_report_data.get("status"),
            "overall_verdict": c_report_data.get("overall_verdict"),
            "test_summary": c_report_data.get("test_summary"),
            "required_bindings": c_report_data.get("required_bindings"),
            "required_fixes_before_sf1c_approval": c_report_data.get(
                "required_fixes_before_sf1c_approval"
            ),
        }

    request = {
        "contract": REQUEST_DRAFT_CONTRACT,
        "status": "DRAFT_BLOCKED",
        "executable": False,
        "ready_for_approval": False,
        "authorization": {
            "granted": False,
            "scope": "none",
            "explicit_user_approval": None,
            "approval_ids": [],
            "reason": (
                "Wave14 package is a static binding draft only. SF-1C real "
                "scoring is NOT_AUTHORIZED; all execution approvals and product "
                "inputs are still required."
            ),
        },
        "target_id": "1gpk",
        "scope": "SF-1",
        "candidate_count": len(candidate_ids),
        "candidate_ids": candidate_ids,
        "candidate_binding": {
            "candidate_ids": candidate_ids,
            "selection_file": artifacts["selection"]["file"],
            "selection_sha256": artifacts["selection"]["selection_sha256"],
            "candidate_set_sha256": artifacts["selection"]["candidate_set_sha256"],
            "source_selection_sha256": artifacts["selection"]["selection_sha256"],
            "source_selection_candidate_ids": artifacts["selection"]["candidate_ids"],
            "per_candidate": artifacts["per_candidate"],
            "product_proposals": None,
            "note": (
                "Candidate IDs/order are bound from the stored selection. SF-1B "
                "proposal identities are provenance only; product proposals and "
                "product fingerprints are not built in this draft."
            ),
        },
        "sf1a_binding": {
            "approval_id": artifacts["sf1a"]["approval_id"],
            "approval_file_sha256": artifacts["sf1a"]["approval_file"]["sha256"],
            "run_approval_file_sha256": artifacts["sf1a"]["run_approval_file"][
                "sha256"
            ],
            "manifest_file_sha256": artifacts["sf1a"]["manifest_file"]["sha256"],
            "manifest_contract": artifacts["sf1a"]["manifest_contract"],
            "evaluator_calls_allowed": artifacts["sf1a"]["evaluator_calls_allowed"],
            "evaluator_global_calls_before": artifacts["sf1a"][
                "evaluator_global_calls_before"
            ],
        },
        "sf1b_binding": {
            "reentry_path": SF1B_REENTRY_REL,
            "reentry_sha256": artifacts["sf1b"]["canonical_reentry_file_sha256"],
            "reentry_contract": artifacts["sf1b"]["reentry"].get("contract"),
            "reentry_status": artifacts["sf1b"]["reentry"].get("status"),
            "source_manifest_sha256": artifacts["sf1b"]["reentry"].get(
                "source_manifest_sha256"
            ),
            "context_artifact_sha256": artifacts["sf1b"]["reentry_facts"].get(
                "context_artifact_sha256"
            ),
            "proposal_identities": artifacts["sf1b"]["reentry"].get(
                "proposal_identities"
            ),
            "worker_dry_run": artifacts["sf1b"]["reentry"].get("worker_dry_run"),
            "role": "provenance_only_not_direct_bridge_input",
            "note": (
                "Stored reentry is PREPARED_CONTEXT_ONLY evidence. The product "
                "bridge consumes LoadedSF1ARun plus fresh caller-supplied product "
                "inputs; it does not use this file as a direct bridge input."
            ),
        },
        "runner_binding": {
            "request_contract": contracts["scoring_request"],
            "execution_approval_contract": contracts["execution_approval"],
            "run_approval_contract": contracts["run_approval"],
            "request_identity_fields": {
                "prepared_target_identity_sha256": None,
                "target_id": "1gpk",
                "context_fingerprint_sha256": None,
                "candidate_ids": candidate_ids,
                "selection_sha256": artifacts["selection"]["selection_sha256"],
                "selection_candidate_ids": candidate_ids,
            },
            "execution_approval_fields": {
                "contract": contracts["execution_approval"],
                "run_approval": None,
                "selection_sha256": artifacts["selection"]["selection_sha256"],
                "selection_candidate_ids": candidate_ids,
                "code_sha256": runtime_pins["entry_source"]["sha256"],
                "scorer_identity_sha256": None,
            },
            "status": "NOT_CONSTRUCTED",
            "reason": (
                "PreparedTargetScoringInputs (context/prepared_target), product "
                "proposals, approved pocket, and reviewed scorer/runtime identity "
                "inputs are not available; building a fake request would be invalid."
            ),
        },
        "product_binding": {
            "status": "INCOMPLETE",
            "bridge_module": "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py",
            "bridge_contract": contracts["product_bridge"],
            "bridge_amendment_contract": contracts["product_bridge_amendment"],
            "product_context_contract": contracts["product_context"],
            "worker_request_contract": contracts["worker_request"],
            "required_objects": {
                "loaded_sf1a_run": "available via r7-evidence/r7-sf1a-1gpk-001/sf1a-run (not opened by this package builder)",
                "product_bridge_authority": "not supplied",
                "scorer_identity_pin": "not supplied",
                "scorer_config": "not supplied",
                "backend_options": "not supplied",
                "backend_receipt": "not supplied",
                "approved_pocket": "not supplied",
            },
            "approved_pocket": None,
            "scorer_identity_pin": None,
            "backend_receipt": None,
            "context_fingerprint_sha256": None,
            "prepared_target_identity_sha256": None,
        },
        "source_binding": {
            "mode": "current_worktree",
            "source_pins_file": "source-pins.json",
            "source_pins_sha256": None,
            "source_count": source_pins["source_count"],
            "verification_tools_file": "source-pins.json",
            "note": (
                "source-pins.json holds the current SHA of the runtime closure. "
                "The request intentionally does not embed a recursive package hash."
            ),
        },
        "runtime_binding": {
            "runtime_pins_file": "runtime-pins.json",
            "review_status": runtime_pins["review_status"],
            "adapter_expected_pins": runtime_pins["adapter_expected_pins"],
            "observed_runtime_files": runtime_pins["observed_runtime_files"],
            "observed_build_info": runtime_pins["observed_build_info"],
        },
        "budget_binding": {
            "budget_file": "budget-and-stop-conditions.json",
            "max_scorer_calls": budget["budget_document"]["max_scorer_calls"],
            "evaluator_accounting": budget["evaluator_accounting"],
            "stage": budget["budget_document"]["stage"],
            "scope": budget["budget_document"]["scope"],
            "status": budget["budget_document"]["status"],
        },
        "stop_condition_binding": {
            "budget_file": "budget-and-stop-conditions.json",
            "stop_codes": [item["code"] for item in budget["stop_conditions"]],
        },
        "contracts": contracts,
        "data_contract_audit": {
            "report_file": audit["file"],
            "classification_basis": audit["classification_basis"],
            "classification_summary": audit["classification_summary"],
            "remaining_findings": audit["remaining_findings"],
            "required_request_fields": audit["required_request_fields"],
            "conclusions": audit["conclusions"],
            "no_execution_statement": audit["no_execution_statement"],
            "role": (
                "read-only Agent A audit; remaining findings are blockers until "
                "product objects and execution evidence are materialized"
            ),
        },
        "file_bindings": {
            "artifact-pins.json": _sha256_bytes(_json_bytes(artifacts)),
            "source-pins.json": _sha256_bytes(_json_bytes(source_pins)),
            "runtime-pins.json": _sha256_bytes(_json_bytes(runtime_pins)),
            "budget-and-stop-conditions.json": _sha256_bytes(_json_bytes(budget)),
        },
        "blockers": request_blockers,
        "resolved_issues": [dict(item) for item in RESOLVED_ISSUES],
        "required_approvals": list(REQUIRED_APPROVALS),
        "gates": {
            "sf1c_product_context": "NOT_BUILT",
            "sf1c_execution_request": "DRAFT_BLOCKED",
            "sf1c_execution_controls": "DEFECTS_OPEN",
            "sf1c_real_scoring": "NOT_AUTHORIZED",
            "production": "HOLD",
            "cumulative_evaluator_calls": 104,
        },
        "execution_controls_review": {
            "status": "DEFECTS_OPEN",
            "test_file": c_controls_record,
            "audit_tool": c_audit_tool_record,
            "independent_report": (
                _file_record(c_report_path, repo_root)
                if c_report_path.is_file()
                else None
            ),
            "independent_report_summary": c_report_summary,
            "observed": {
                "tests_total": 30,
                "passed": 22,
                "failed_intentional": 8,
                "failure_reason": "tests intentionally fail with DEFECT markers to keep the control gaps visible",
            },
            "defect_ids": [item["id"] for item in c_blockers],
            "defect_controls": sorted(
                {
                    item["evidence_test"].split("test_control", 1)[1].split("_", 1)[0]
                    for item in c_blockers
                }
            ),
            "note": (
                "Agent C tests are intentionally failing defect probes; they are "
                "not skipped or weakened. SF-1C execution remains NOT_AUTHORIZED."
            ),
        },
        "files": {
            "artifact_pins": "artifact-pins.json",
            "source_pins": "source-pins.json",
            "runtime_pins": "runtime-pins.json",
            "budget_and_stop_conditions": "budget-and-stop-conditions.json",
            "file_manifest": "FILE-SHA.tsv",
            "readme": "README.md",
        },
    }

    return {
        "request-draft.json": request,
        "artifact-pins.json": artifacts,
        "source-pins.json": source_pins,
        "runtime-pins.json": runtime_pins,
        "budget-and-stop-conditions.json": budget,
        "README.md": _readme(request, artifacts, budget),
    }


def _readme(
    request: dict[str, Any],
    artifacts: dict[str, Any],
    budget: dict[str, Any],
) -> str:
    blocker_rows = "\n".join(
        f"| `{item['id']}` | {item['status']} | {item['summary']} |"
        for item in request["blockers"]
    )
    resolved_rows = "\n".join(
        f"| `{item['id']}` | {item['status']} | {item['summary']} |"
        for item in request["resolved_issues"]
    )
    stop_codes = ", ".join(f"`{item['code']}`" for item in budget["stop_conditions"])
    return f"""# SF-1C Wave 14 실행 요청서 초안 (DRAFT_BLOCKED)

이 디렉터리는 **실행 승인서가 아니라 바인딩 초안**이다. 현재
`status=DRAFT_BLOCKED`, `executable=false`, `ready_for_approval=false`이며
SF-1C 실제 채점은 `NOT_AUTHORIZED`이다. evaluator 누적은 104회를 유지하고,
이 초안은 어떤 scorer/worker/docking 호출도 수행하지 않는다.

## 고정된 결속

- 대상: `1gpk`, 후보 4개 `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`.
- selection: `r7-evidence/r7-sf-1-selection/selection.json`
  (`selection_sha256=cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd`,
  `candidate_set_sha256=948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489`).
- SF-1A manifest: `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/artifact_manifest.json`
  (4 candidates completed; 4,162-atom receptor; 37-atom ligands with 19 explicit H).
- SF-1B reentry: `r7-evidence/r7-sf1b-1gpk-001/reentry.json` (provenance-only;
  `PREPARED_CONTEXT_ONLY`, evaluator 0, scorer false).
- Runtime static pins: adapter expects extension
  `c914ca62…`, Cargo.lock `2b8cfac4…`, scorer `2aec6085…`; all match current files.
- Budget: max 4 calls, evaluator 104 -> 108 if ever explicitly approved, retry 0,
  backfill 0; entry wall limit 300 s, per-call 60 s, 4 GiB address space; stop
  codes: {stop_codes}.
- Contract IDs are imported from the live source modules at build time (single
  source used by `request-draft.json`), not copied by hand.
- Agent A 데이터 계약 감사(`{artifacts['data_contract_audit']['file']['path']}`):
  총 15개 중 5개 해소, 10개 잔여(blocker 9 + gap 1, 보수적 "materialized
  execution evidence" 기준). 잔여 항목은 아래 blocker 표에 포함되며,
  실제 산출물로 닫히기 전에는 SF-1C를 실행하지 않는다.
- Agent C 실행 통제 독립 QA(`{AGENT_C_CONTROLS_REL}`, 감사 도구
  `{AGENT_C_AUDIT_TOOL_REL}`, 보고서 `{AGENT_C_REPORT_REL}`):
  최종 판정 **FAIL**(통제 C1–C6), 30개 중 22개 통과, **8개 의도적 DEFECT
  실패**를 그대로 보존했다. 이 테스트들은 결함을 숨기기 위해 통과시키지
  않으며, 실행 승인 전에 모두 해소되어야 한다.

## 현재 차단 사유

| Blocker | 상태 | 내용 |
| --- | --- | --- |
{blocker_rows}

## 해결된 항목

| 항목 | 상태 | 내용 |
| --- | --- | --- |
{resolved_rows}

## 승인 전에 필요한 것

{chr(10).join(f'- {item}' for item in request['required_approvals'])}

## 파일

- `request-draft.json`: 기계 판독 가능한 비실행 요청 초안과 모든 결속 해시.
- `artifact-pins.json`: selection/SF-1A/SF-1B/SF-1C 산출물 파일 SHA.
- `source-pins.json`: 현재 실행 소스 closure와 Wave14 변경 파일 SHA.
- `runtime-pins.json`: 현재 native/scorer 파일 SHA와 관찰된 build metadata
  (`OBSERVED_NOT_APPROVED`; 검토된 런타임 pin은 아직 없음).
- `budget-and-stop-conditions.json`: 호출 예산, evaluator 회계, 중단 조건 원문.
- `FILE-SHA.tsv`: 이 디렉터리의 파일 SHA 매니페스트.

생성기: `tools/r7/build_sf1c_wave14_request.py` (분자 payload를 열지 않음).
SF-1A/1B/Wave12/13 증거는 수정하지 않았다.
"""


def _json_bytes(payload: Any) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2)
        + "\n"
    ).encode("utf-8")


def write_request_package(
    output_dir: Path,
    repo_root: Path = ROOT,
    *,
    replace: bool = False,
) -> Path:
    output_dir = Path(output_dir)
    if not output_dir.is_absolute():
        output_dir = Path(repo_root) / output_dir
    if output_dir.exists() and any(output_dir.iterdir()):
        if not replace:
            raise FileExistsError(
                f"refusing to overwrite existing package directory: {output_dir}"
            )
        for child in output_dir.iterdir():
            if child.is_file():
                child.unlink()
            else:
                raise IsADirectoryError(f"unexpected directory in package: {child}")
    output_dir.mkdir(parents=True, exist_ok=True)
    files = build_request_package(repo_root)
    for name, content in files.items():
        path = output_dir / name
        if isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_bytes(_json_bytes(content))

    manifest_entries = []
    for path in sorted(output_dir.iterdir()):
        if path.name == "FILE-SHA.tsv" or not path.is_file():
            continue
        manifest_entries.append(
            (
                path.relative_to(Path(repo_root).resolve()).as_posix(),
                _sha256_file(path),
            )
        )
    manifest = "sha256\tfiles\n" + "".join(
        f"{sha}\t{rel}\n" for rel, sha in manifest_entries
    )
    (output_dir / "FILE-SHA.tsv").write_text(manifest, encoding="utf-8")
    errors = verify_request_package(output_dir, repo_root)
    if errors:
        raise ValueError("generated request package failed verification: " + "; ".join(errors))
    return output_dir


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def verify_request_package(
    package_dir: Path,
    repo_root: Path = ROOT,
) -> list[str]:
    package_dir = Path(package_dir)
    if not package_dir.is_absolute():
        package_dir = Path(repo_root) / package_dir
    errors: list[str] = []

    def fail(message: str) -> None:
        errors.append(message)

    required = {
        "request-draft.json",
        "artifact-pins.json",
        "source-pins.json",
        "runtime-pins.json",
        "budget-and-stop-conditions.json",
        "README.md",
        "FILE-SHA.tsv",
    }
    names = {p.name for p in package_dir.iterdir() if p.is_file()}
    if names != required:
        fail(f"unexpected package file set: {sorted(names ^ required)}")
        return errors

    try:
        request = _read_json(package_dir / "request-draft.json")
        artifacts = _read_json(package_dir / "artifact-pins.json")
        source_pins = _read_json(package_dir / "source-pins.json")
        runtime_pins = _read_json(package_dir / "runtime-pins.json")
        budget = _read_json(package_dir / "budget-and-stop-conditions.json")
    except Exception as exc:  # noqa: BLE001
        return [f"package JSON is unreadable: {type(exc).__name__}: {exc}"]

    if request.get("contract") != REQUEST_DRAFT_CONTRACT:
        fail("request contract mismatch")
    if request.get("status") != "DRAFT_BLOCKED":
        fail("request status must remain DRAFT_BLOCKED")
    if request.get("executable") is not False:
        fail("request must not be executable")
    if request.get("ready_for_approval") is not False:
        fail("request must not be ready_for_approval")
    authorization = request.get("authorization", {})
    if authorization.get("granted") is not False:
        fail("request authorization must be false")
    if authorization.get("explicit_user_approval") is not None:
        fail("draft must not carry an explicit approval message")
    if request.get("candidate_ids") != [
        "1gpk_159",
        "1gpk_182",
        "1gpk_194",
        "1gpk_231",
    ]:
        fail("candidate IDs/order mismatch")
    if request.get("candidate_count") != 4:
        fail("candidate_count must be 4")

    try:
        selection = _load_json(repo_root / SELECTION_REL, "selection")
    except Exception as exc:  # noqa: BLE001
        fail(f"selection unreadable: {exc}")
        selection = {}
    if request.get("candidate_ids") != selection.get("candidate_ids"):
        fail("request candidates differ from selection")
    if artifacts.get("candidate_ids") != request.get("candidate_ids"):
        fail("artifact candidate list differs from request")

    selection_record = artifacts.get("selection", {})
    if selection_record.get("file", {}).get("sha256") != _sha256_file(
        repo_root / SELECTION_REL
    ):
        fail("selection file SHA mismatch")
    if selection_record.get("selection_sha256") != selection.get(
        "selection_sha256"
    ):
        fail("selection SHA binding mismatch")
    if selection_record.get("candidate_set_sha256") != selection.get(
        "candidate_set_sha256"
    ):
        fail("candidate-set SHA binding mismatch")

    audit_record = artifacts.get("data_contract_audit", {})
    if audit_record.get("file", {}).get("sha256") != _sha256_file(
        repo_root / AGENT_A_AUDIT_REL
    ):
        fail("Agent A audit file SHA mismatch")
    audit_summary = audit_record.get("classification_summary", {})
    request_audit = request.get("data_contract_audit", {})
    if request_audit.get("report_file", {}).get("sha256") != audit_record.get(
        "file", {}
    ).get("sha256"):
        fail("request Agent A audit SHA mismatch")
    request_blocker_ids = {
        item.get("id") for item in request.get("blockers", []) if isinstance(item, dict)
    }
    missing_audit_ids = (
        set(audit_summary.get("remaining_ids", [])) - request_blocker_ids
    )
    if missing_audit_ids:
        fail(
            "request blockers omit Agent A remaining findings: "
            + ", ".join(sorted(missing_audit_ids))
        )

    # Source and runtime pins must be current.
    for rel, record in source_pins.get("sources", {}).items():
        path = repo_root / rel
        if not path.is_file():
            fail(f"source pin path missing: {rel}")
        elif _sha256_file(path) != record.get("sha256"):
            fail(f"source pin mismatch: {rel}")
    for rel, record in source_pins.get("verification_tools", {}).items():
        path = repo_root / rel
        if not path.is_file():
            fail(f"verification tool path missing: {rel}")
        elif _sha256_file(path) != record.get("sha256"):
            fail(f"verification tool SHA mismatch: {rel}")

    if runtime_pins.get("contract") != RUNTIME_PINS_CONTRACT:
        fail("runtime pin contract mismatch")
    if runtime_pins.get("review_status") != "OBSERVED_NOT_APPROVED":
        fail("runtime pin must be OBSERVED_NOT_APPROVED")
    expected = runtime_pins.get("adapter_expected_pins", {})
    if expected.get("native_extension_sha256") != adapter.EXPECTED_NATIVE_EXTENSION_SHA256:
        fail("native extension expected pin differs from adapter")
    if expected.get("cargo_lock_sha256") != adapter.EXPECTED_CARGO_LOCK_SHA256:
        fail("Cargo.lock expected pin differs from adapter")
    if expected.get("scorer_source_sha256") != adapter.EXPECTED_SCORER_SOURCE_SHA256:
        fail("scorer source expected pin differs from adapter")
    for name, key in (
        ("native_extension", "matches_adapter_pin"),
        ("cargo_lock", "matches_adapter_pin"),
        ("scorer_source", "matches_adapter_pin"),
    ):
        record = runtime_pins.get("observed_runtime_files", {}).get(name, {})
        if record.get("exists") and record.get(key) is not True:
            fail(f"runtime file does not match adapter pin: {name}")
    observed_info = runtime_pins.get("observed_build_info", {})
    if observed_info.get("approved") is not False:
        fail("observed build_info must not be marked approved")
    if observed_info.get("review_status") != "OBSERVED_NOT_APPROVED":
        fail("observed build_info review status invalid")
    if observed_info.get("extension_sha256_observed") != (
        runtime_pins.get("observed_runtime_files", {})
        .get("native_extension", {})
        .get("sha256")
    ):
        fail("observed build_info extension SHA mismatch")

    # Contract values must come from the live source modules.
    expected_contracts = _contracts()
    if request.get("contracts") != expected_contracts:
        fail("request contracts differ from live source module constants")
    if request.get("runner_binding", {}).get("request_contract") != (
        expected_contracts["scoring_request"]
    ):
        fail("runner request contract mismatch")
    if request.get("product_binding", {}).get("bridge_contract") != (
        expected_contracts["product_bridge"]
    ):
        fail("product bridge contract mismatch")

    # Budget and stop conditions.
    if budget.get("contract") != BUDGET_CONTRACT:
        fail("budget contract mismatch")
    if budget.get("budget_document", {}).get("max_scorer_calls") != 4:
        fail("max_scorer_calls must be 4")
    accounting = budget.get("evaluator_accounting", {})
    if accounting.get("cumulative_before") != 104:
        fail("evaluator cumulative_before must be 104")
    if accounting.get("allowed_for_this_draft") != 0:
        fail("draft allows zero evaluator calls")
    if accounting.get("planned_if_explicitly_approved") != 4:
        fail("planned calls must be 4")
    if accounting.get("cumulative_after_if_approved_and_completed") != 108:
        fail("projected evaluator total must be 108")
    if accounting.get("max_retries") != 0 or accounting.get("max_backfills") != 0:
        fail("retry/backfill must be zero")
    codes = [item.get("code") for item in budget.get("stop_conditions", [])]
    if codes != [item["code"] for item in STOP_CONDITIONS]:
        fail("stop-condition codes differ from bound list")
    limits = budget.get("entry_runtime_limits", {})
    if limits.get("max_calls") != entry.SF1_MAX_CALLS:
        fail("entry max_calls mismatch")
    if limits.get("max_wall_seconds") != entry.SF1_MAX_WALL_SECONDS:
        fail("entry wall limit mismatch")
    if limits.get("max_call_wall_seconds") != entry.SF1_MAX_CALL_WALL_SECONDS:
        fail("entry per-call limit mismatch")

    blocker_ids = {item.get("id") for item in request.get("blockers", [])}
    for required_blocker in (
        "PIN-RUNTIME-IDENTITY",
        "PIN-SCORER-IDENTITY",
        "POCKET-AUTHORITY-001",
        "SF1C-REQUEST-001",
        "SF1C-APPROVAL-001",
        "PRODUCT-INTEGRATION-001",
        "RUNTIME-METADATA-REVIEW",
    ):
        if required_blocker not in blocker_ids:
            fail(f"required blocker missing: {required_blocker}")
    if not request.get("blockers"):
        fail("request must carry blockers")
    if request.get("gates", {}).get("sf1c_real_scoring") != "NOT_AUTHORIZED":
        fail("SF1C real scoring gate must be NOT_AUTHORIZED")
    if request.get("gates", {}).get("production") != "HOLD":
        fail("production gate must be HOLD")

    file_bindings = request.get("file_bindings")
    if not isinstance(file_bindings, dict) or set(file_bindings) != {
        "artifact-pins.json",
        "source-pins.json",
        "runtime-pins.json",
        "budget-and-stop-conditions.json",
    }:
        fail("request file_bindings must cover the four pin files")
    else:
        for name, expected_sha in file_bindings.items():
            path = package_dir / name
            if not path.is_file():
                fail(f"bound package file missing: {name}")
            elif _sha256_file(path) != expected_sha:
                fail(f"bound package file SHA mismatch: {name}")

    # File manifest must cover every package file except itself.
    manifest_path = package_dir / "FILE-SHA.tsv"
    rows: dict[str, str] = {}
    for line in manifest_path.read_text(encoding="utf-8").splitlines()[1:]:
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 2:
            fail(f"malformed FILE-SHA.tsv row: {line!r}")
            continue
        rows[parts[1]] = parts[0]
    expected_files = sorted(
        path.relative_to(Path(repo_root).resolve()).as_posix()
        for path in package_dir.iterdir()
        if path.is_file() and path.name != "FILE-SHA.tsv"
    )
    if sorted(rows) != expected_files:
        fail("FILE-SHA.tsv does not cover exactly the package files")
    for rel, sha in rows.items():
        path = repo_root / rel
        if not path.is_file():
            fail(f"manifest file missing: {rel}")
        elif _sha256_file(path) != sha:
            fail(f"package file SHA mismatch: {rel}")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=ROOT,
        help="Repository root (default: current checkout).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=f"Package output directory (default: {PACKAGE_REL}).",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Explicitly replace an existing package directory (never used for frozen evidence).",
    )
    parser.add_argument(
        "--verify-only",
        type=Path,
        default=None,
        help="Verify an existing package directory and exit.",
    )
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()
    if args.verify_only is not None:
        errors = verify_request_package(args.verify_only, repo_root)
        if errors:
            for error in errors:
                print(f"ERROR: {error}", file=sys.stderr)
            return 1
        print("OK: SF-1C Wave14 request draft package verified (non-executable)")
        return 0
    output_dir = args.output_dir or (repo_root / PACKAGE_REL)
    try:
        write_request_package(
            output_dir, repo_root, replace=args.replace
        )
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"WROTE: {output_dir}")
    print("STATUS: DRAFT_BLOCKED / NOT_EXECUTABLE / NOT_AUTHORIZED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
