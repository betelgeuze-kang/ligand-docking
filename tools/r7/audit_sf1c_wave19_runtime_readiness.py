#!/usr/bin/env python3
"""Wave 19 static runtime-identity readiness audit.

This audit is deliberately local and read-only.  It reads source, evidence,
and manifests as data; it never imports the native extension, constructs a
real scorer, opens CASF or molecular inputs, or executes scorer/docking code.
All source inspection uses ``ast`` or plain text so running this script has no
application import side effects.
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import io
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "r7-wave19-runtime-identity-readiness/1.0.0"
AUDIT_GENERATED_AT_UTC = "2026-12-16T03:21:02Z"
EVIDENCE_DIR = "r7-evidence/r7-wave19-agent-b-runtime-readiness"
TOOL_PATH = "tools/r7/audit_sf1c_wave19_runtime_readiness.py"
TEST_PATH = "tests/unit/test_r7_wave19_runtime_readiness.py"

P_BASELINE = "r7-evidence/r7-wave19-baseline/FILE-SHA.tsv"
P_RUNTIME_PINS = "r7-evidence/r7-sf1c-wave14-request/runtime-pins.json"
P_REQUEST = "r7-evidence/r7-sf1c-wave14-request/request-draft.json"
P_SOURCE_PINS = "r7-evidence/r7-sf1c-wave14-request/source-pins.json"
P_REVALIDATION = "r7-evidence/r7-sf1c-wave16-request-revalidation/revalidation-report.json"
P_DEPS = "r7-evidence/r7-sf1c-wave17-request-dependencies/request-dependencies.tsv"
P_LIFECYCLE = "r7-evidence/r7-sf1c-wave18-request-lifecycle/lifecycle-report.json"
P_APPROVAL_CONDITIONS = (
    "r7-evidence/r7-sf1c-wave18-request-lifecycle/approval-conditions.tsv"
)
P_SF1A_APPROVAL = "r7-evidence/r7-sf1a-1gpk-001/approval.json"
P_SF1A_CLAIM = "r7-evidence/r7-sf1a-1gpk-001/claim.json"
P_SF1B_APPROVAL_REQUEST = (
    "r7-evidence/r7-sf1b-wave13-approval/approval-request.json"
)
P_SF1B_EXEC = "r7-evidence/r7-sf1b-1gpk-001/execution-record.json"
P_SF1B_PREFLIGHT = "r7-evidence/r7-sf1b-1gpk-001/preflight.json"
P_SF1B_POSTCHECK = "r7-evidence/r7-sf1b-1gpk-001/postcheck.json"
P_SF1B_REENTRY = "r7-evidence/r7-sf1b-1gpk-001/reentry.json"
P_W14_B_README = "r7-evidence/r7-wave14-agent-b-product-connection/README.md"
P_W14_B_VERIFICATION = (
    "r7-evidence/r7-wave14-agent-b-product-connection/verification-report.json"
)
P_W18_AUDIT = "r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json"
P_W18_B_REPORT = (
    "r7-evidence/r7-wave18-agent-b-ledger-binding/verification-report.json"
)
P_W18_C_README = "r7-evidence/r7-wave18-agent-c-independent-qa/README.md"
P_W18_INTEGRATION = (
    "r7-evidence/r7-wave18-main-integration/integration-summary.json"
)
P_W18_INTAKE = (
    "r7-evidence/r7-sf1c-wave19-request-lifecycle/wave18-final-review-intake.json"
)

P_ENTRY = "betelgeuze_engine_v2/docking/external_real_scorer_entry.py"
P_RUNNER = "betelgeuze_engine_v2/docking/external_scoring_runner.py"
P_ADAPTER = "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py"
P_INPUTS = "betelgeuze_engine_v2/docking/external_real_scorer_inputs.py"
P_WORKER = "betelgeuze_engine_v2/docking/external_real_scorer_worker.py"
P_BRIDGE = "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py"
P_SCORER_SOURCE = "betelgeuze_engine_v2/docking/scorer_v1.py"
P_CARGO_LOCK = "rust_engine_v2/Cargo.lock"

IDENTITY_MATRIX_COLUMNS = [
    "row_id",
    "domain",
    "subject",
    "observed_value",
    "observed_path",
    "observed_sha256",
    "additional_sources",
    "approval_scope",
    "runtime_verification",
    "discrepancy",
    "next_required_evidence",
    "owner_role",
    "blocking",
]

RUNTIME_VERIFICATION_LEGEND = {
    "SYNTHETIC_VERIFIED": (
        "Only synthetic/mock fixtures or static contract checks were observed; "
        "no real scorer, native, CASF, docking, molecular payload, or worker "
        "execution is verified."
    ),
    "RUNTIME_REQUIRED": (
        "No approved real runtime identity, authority artifact, or execution "
        "receipt is present; real runtime verification remains required."
    ),
    "UNVERIFIED": (
        "Static historical evidence or an approval scope was observed, but it "
        "does not verify any real SF-1C runtime execution."
    ),
}


class AuditError(RuntimeError):
    """Raised when a required static audit input is missing or malformed."""


class AuditContext:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._snapshot_cache: dict[str, dict[str, Any]] = {}
        self._text_cache: dict[str, str] = {}
        self._json_cache: dict[str, Any] = {}
        self.used_source_paths: set[str] = set()

    def text(self, relpath: str) -> str:
        if relpath not in self._text_cache:
            path = self.root / relpath
            if not path.is_file():
                raise AuditError(f"required source/evidence file is missing: {relpath}")
            self._text_cache[relpath] = path.read_text(encoding="utf-8")
        return self._text_cache[relpath]

    def json(self, relpath: str) -> Any:
        if relpath not in self._json_cache:
            self._json_cache[relpath] = json.loads(self.text(relpath))
        return self._json_cache[relpath]

    def snapshot(self, relpath: str) -> dict[str, Any]:
        if relpath not in self._snapshot_cache:
            path = self.root / relpath
            if not path.is_file():
                raise AuditError(f"required source/evidence file is missing: {relpath}")
            data = path.read_bytes()
            self._snapshot_cache[relpath] = {
                "path": relpath,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
        return dict(self._snapshot_cache[relpath])

    def obs(
        self,
        primary: str,
        value: Any,
        status: str,
        *,
        additional: Iterable[str] = (),
    ) -> dict[str, Any]:
        extra = list(additional)
        self.used_source_paths.add(primary)
        self.used_source_paths.update(extra)
        primary_snapshot = self.snapshot(primary)
        return {
            "status": status,
            "value": value,
            "path": primary_snapshot["path"],
            "sha256": primary_snapshot["sha256"],
            "bytes": primary_snapshot["bytes"],
            "additional_sources": [self.snapshot(path) for path in extra],
        }


def _parse_tsv(text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    if reader.fieldnames is None:
        raise AuditError("TSV input has no header")
    return [dict(row) for row in reader]


def _python_metadata(root: Path, relpath: str) -> dict[str, Any]:
    text = (root / relpath).read_text(encoding="utf-8")
    tree = ast.parse(text)
    constants: dict[str, Any] = {}
    classes: dict[str, list[str]] = {}
    functions: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    try:
                        constants[target.id] = ast.literal_eval(node.value)
                    except Exception:
                        pass
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if isinstance(node.value, ast.Constant):
                constants[node.target.id] = node.value.value
        elif isinstance(node, ast.ClassDef):
            fields: list[str] = []
            for statement in node.body:
                if isinstance(statement, ast.AnnAssign) and isinstance(
                    statement.target, ast.Name
                ):
                    fields.append(statement.target.id)
            classes[node.name] = fields
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.add(node.name)
    return {
        "constants": constants,
        "classes": classes,
        "functions": functions,
        "text": text,
    }


def _section(text: str, start: str, end: str | None) -> str:
    start_index = text.find(start)
    if start_index < 0:
        raise AuditError(f"expected source marker is missing: {start}")
    end_index = len(text) if end is None else text.find(end, start_index + len(start))
    if end_index < 0:
        raise AuditError(f"expected source end marker is missing: {end}")
    return text[start_index:end_index]


def _baseline_check(ctx: AuditContext) -> dict[str, Any]:
    text = ctx.text(P_BASELINE)
    lines = text.splitlines()
    if not lines or lines[0].split("\t") != ["sha256", "bytes", "path"]:
        raise AuditError("Wave19 baseline manifest header is not the expected tab format")
    entries = 0
    matched = 0
    missing: list[str] = []
    mismatched: list[dict[str, str]] = []
    malformed: list[str] = []
    for line in lines[1:]:
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            malformed.append(line)
            continue
        expected_sha, expected_bytes, relpath = parts
        entries += 1
        path = ctx.root / relpath
        if not path.is_file():
            missing.append(relpath)
            continue
        data = path.read_bytes()
        actual_sha = hashlib.sha256(data).hexdigest()
        if actual_sha == expected_sha and len(data) == int(expected_bytes):
            matched += 1
        else:
            mismatched.append(
                {
                    "path": relpath,
                    "expected_sha256": expected_sha,
                    "actual_sha256": actual_sha,
                    "expected_bytes": expected_bytes,
                    "actual_bytes": str(len(data)),
                }
            )
    manifest = ctx.snapshot(P_BASELINE)
    return {
        "manifest_path": P_BASELINE,
        "manifest_sha256": manifest["sha256"],
        "manifest_bytes": manifest["bytes"],
        "entries": entries,
        "matched": matched,
        "missing": missing,
        "mismatched": mismatched,
        "malformed": malformed,
        "all_match": not missing and not mismatched and not malformed and matched == entries,
    }


def _persisted_wave18_conclusion_paths(root: Path) -> list[str]:
    needle = "ACCEPTED_FOR_SYNTHETIC_SCOPE"
    hits: list[str] = []
    for base_rel in ("r7-evidence", "docs"):
        base = root / base_rel
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if "wave18" not in rel.lower():
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if needle in text:
                hits.append(rel)
    return hits


def _sf1c_approval_artifacts(root: Path) -> list[str]:
    hits: list[str] = []
    evidence = root / "r7-evidence"
    if not evidence.exists():
        return hits
    for path in sorted(evidence.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        lower = rel.lower()
        if "sf1c" not in lower:
            continue
        if path.name in {"approval.json", "claim.json", "execution-record.json"}:
            hits.append(rel)
    return hits


def _dep(deps: dict[str, dict[str, str]], blocker_id: str) -> dict[str, Any]:
    row = deps[blocker_id]
    return {
        "row_id": row["row_id"],
        "blocker_id": blocker_id,
        "current_status": row["current_status"],
        "resolved": row["resolved"] == "True",
        "software_required": row["software_required"] == "True",
        "external_authority_required": row["external_authority_required"] == "True",
        "explicit_approval_required": row["explicit_approval_required"] == "True",
        "authorized_materialization_required": row[
            "authorized_materialization_required"
        ]
        == "True",
        "scientific_decision_required": row["scientific_decision_required"] == "True",
        "depends_on": [
            item for item in row["depends_on"].split(",") if item
        ],
        "required_actions": [
            item.strip()
            for item in row["required_actions"].split("|")
            if item.strip()
        ],
    }


def _make_row(
    *,
    row_id: str,
    domain: str,
    subject: str,
    observed: dict[str, Any],
    approval_status: str,
    approval_id: str | None,
    approval_consumed: bool,
    approval_detail: str,
    runtime_verification: str,
    discrepancy: Iterable[str] = (),
    next_required_evidence: Iterable[str] = (),
    owner_role: str,
    blocking: bool,
) -> dict[str, Any]:
    if runtime_verification not in RUNTIME_VERIFICATION_LEGEND:
        raise AuditError(f"unknown runtime_verification value: {runtime_verification}")
    return {
        "row_id": row_id,
        "domain": domain,
        "subject": subject,
        "observed": observed,
        "approval_scope": {
            "status": approval_status,
            "approval_id": approval_id,
            "consumed": approval_consumed,
            "detail": approval_detail,
        },
        "runtime_verification": runtime_verification,
        "discrepancy": list(discrepancy),
        "next_required_evidence": list(next_required_evidence),
        "owner_role": owner_role,
        "blocking": blocking,
    }


def build_report(root: Path = REPO_ROOT) -> dict[str, Any]:
    """Build the Wave 19 report from read-only static inputs."""

    root = Path(root)
    ctx = AuditContext(root)

    baseline = _baseline_check(ctx)
    runtime_pins = ctx.json(P_RUNTIME_PINS)
    request = ctx.json(P_REQUEST)
    source_pins = ctx.json(P_SOURCE_PINS)
    revalidation = ctx.json(P_REVALIDATION)
    lifecycle = ctx.json(P_LIFECYCLE)
    sf1a_approval = ctx.json(P_SF1A_APPROVAL)
    sf1a_claim = ctx.json(P_SF1A_CLAIM)
    sf1b_approval_request = ctx.json(P_SF1B_APPROVAL_REQUEST)
    sf1b_exec = ctx.json(P_SF1B_EXEC)
    sf1b_preflight = ctx.json(P_SF1B_PREFLIGHT)
    sf1b_postcheck = ctx.json(P_SF1B_POSTCHECK)
    sf1b_reentry = ctx.json(P_SF1B_REENTRY)
    w14_b_verification = ctx.json(P_W14_B_VERIFICATION)
    w18_b_report = ctx.json(P_W18_B_REPORT)
    w18_integration = ctx.json(P_W18_INTEGRATION)
    w18_intake_present = (root / P_W18_INTAKE).is_file()
    w18_intake = ctx.json(P_W18_INTAKE) if w18_intake_present else {}

    runtime_meta = _python_metadata(root, P_INPUTS)
    worker_meta = _python_metadata(root, P_WORKER)
    bridge_meta = _python_metadata(root, P_BRIDGE)
    entry_text = ctx.text(P_ENTRY)
    adapter_text = ctx.text(P_ADAPTER)

    entry_snapshot = ctx.snapshot(P_ENTRY)
    runner_snapshot = ctx.snapshot(P_RUNNER)
    adapter_snapshot = ctx.snapshot(P_ADAPTER)

    dependencies = {
        row["blocker_id"]: row for row in _parse_tsv(ctx.text(P_DEPS))
    }
    approval_conditions = _parse_tsv(ctx.text(P_APPROVAL_CONDITIONS))

    build_info = runtime_pins["observed_build_info"]
    observed_files = runtime_pins["observed_runtime_files"]
    adapter_expected = runtime_pins["adapter_expected_pins"]
    sf1a_evaluator_calls = sf1a_approval["evaluator_calls_allowed"]
    lifecycle_block = lifecycle["lifecycle"]
    generation = lifecycle["generation"]
    gates = lifecycle["gates"]

    wave14_source_entry = source_pins["sources"][P_ENTRY]["sha256"]
    wave14_source_runner = source_pins["sources"][P_RUNNER]["sha256"]
    current_scorer_source = ctx.snapshot(P_SCORER_SOURCE)
    current_cargo_lock = ctx.snapshot(P_CARGO_LOCK)

    # --- 1. SF-1A approval: preparation only, consumed ---------------------
    row_1 = _make_row(
        row_id="SF1A_APPROVAL_SCOPE",
        domain="approval_scope",
        subject="SF-1A preparation approval r7-sf1a-1gpk-001",
        observed=ctx.obs(
            P_SF1A_APPROVAL,
            {
                "approval": {
                    "approval_id": sf1a_approval["approval_id"],
                    "contract": sf1a_approval["contract"],
                    "status": sf1a_approval["status"],
                    "target_id": sf1a_approval["target_id"],
                    "evaluator_calls_allowed": sf1a_evaluator_calls,
                    "evaluator_global_calls_before": sf1a_approval[
                        "evaluator_global_calls_before"
                    ],
                    "candidate_ids": sf1a_approval["candidate_ids"],
                    "expires_at": sf1a_approval["expires_at"],
                    "preparation_policy": sf1a_approval["preparation_policy"],
                },
                "claim": {
                    "contract": sf1a_claim["contract"],
                    "kind": sf1a_claim["kind"],
                    "consumed": sf1a_claim["consumed"],
                    "approval_id": sf1a_claim["approval_id"],
                    "approval_sha256": sf1a_claim["approval_sha256"],
                },
            },
            "APPROVED_AND_CONSUMED_PREPARATION_ONLY",
            additional=[P_SF1A_CLAIM],
        ),
        approval_status="APPROVED_AND_CONSUMED_PREPARATION_ONLY",
        approval_id=sf1a_approval["approval_id"],
        approval_consumed=True,
        approval_detail=(
            "SF-1A preparation approval only; evaluator_calls_allowed=0 and "
            "single-use claim consumed. It is not an SF-1C execution approval."
        ),
        runtime_verification="UNVERIFIED",
        discrepancy=(),
        next_required_evidence=(
            "No further use: preserve as historical SF-1A preparation evidence.",
        ),
        owner_role="APPROVAL_AUTHORITY",
        blocking=False,
    )

    # --- 2. SF-1B explicit user approval: context reentry only, consumed ---
    row_2 = _make_row(
        row_id="SF1B_APPROVAL_SCOPE",
        domain="approval_scope",
        subject="SF-1B context reentry approval r7-sf1b-1gpk-001",
        observed=ctx.obs(
            P_SF1B_EXEC,
            {
                "approval_request": {
                    "path": P_SF1B_APPROVAL_REQUEST,
                    "sha256": ctx.snapshot(P_SF1B_APPROVAL_REQUEST)["sha256"],
                    "approval_id": sf1b_approval_request["approval_id"],
                    "contract": sf1b_approval_request["contract"],
                    "status": sf1b_approval_request["status"],
                    "scope": sf1b_approval_request["scope"],
                },
                "execution_record": {
                    "explicit_user_approval": sf1b_exec["explicit_user_approval"],
                    "explicit_user_approval_received_at": sf1b_exec[
                        "explicit_user_approval_received_at"
                    ],
                    "approval_scope": sf1b_exec["approval_scope"],
                    "approval_request_status_preserved": sf1b_exec[
                        "approval_request_status_preserved"
                    ],
                    "frozen_approval_request_modified": sf1b_exec[
                        "frozen_approval_request_modified"
                    ],
                    "execution_count": sf1b_exec["execution_count"],
                    "retries": sf1b_exec["retries"],
                    "execution_started_at": sf1b_exec["execution_started_at"],
                    "execution_ended_at": sf1b_exec["execution_ended_at"],
                    "exit_code": sf1b_exec["exit_code"],
                },
                "preflight": {
                    "execution_authorized": sf1b_preflight[
                        "execution_authorized"
                    ],
                    "approval_request_status": sf1b_preflight[
                        "approval_request_status"
                    ],
                    "cumulative_evaluator_calls_before": sf1b_preflight[
                        "cumulative_evaluator_calls_before"
                    ],
                },
                "postcheck": {
                    "status": sf1b_postcheck["status"],
                    "output_path": sf1b_postcheck["output_path"],
                    "output_sha256": sf1b_postcheck["output_sha256"],
                    "scorer_called": sf1b_postcheck["scorer_called"],
                    "evaluator_calls": sf1b_postcheck["evaluator_calls"],
                },
                "reentry": {
                    "status": sf1b_reentry["status"],
                    "scorer_called": sf1b_reentry["scorer_called"],
                    "evaluator_calls": sf1b_reentry["evaluator_calls"],
                    "worker_dry_run": sf1b_reentry["worker_dry_run"],
                    "source_manifest_sha256": sf1b_reentry[
                        "source_manifest_sha256"
                    ],
                },
            },
            "EXPLICIT_USER_APPROVAL_CONTEXT_REENTRY_ONLY_CONSUMED",
            additional=[
                P_SF1B_APPROVAL_REQUEST,
                P_SF1B_PREFLIGHT,
                P_SF1B_POSTCHECK,
                P_SF1B_REENTRY,
            ],
        ),
        approval_status="EXPLICIT_USER_APPROVAL_CONTEXT_REENTRY_ONLY_CONSUMED",
        approval_id=sf1b_exec["approval_id"],
        approval_consumed=True,
        approval_detail=(
            "One SF-1B prepared-artifact reentry under an explicit user message "
            "at 2026-12-15T22:53:38+09:00; scope is context/proposal identities "
            "and native worker dry-run payload only. scorer_called=false, "
            "evaluator_calls=0; no SF-1C authorization is granted."
        ),
        runtime_verification="UNVERIFIED",
        discrepancy=(
            "approval-request.json remains status=PENDING_APPROVAL while the "
            "preflight/execution record records execution_authorized=true and "
            "one consumed run under the explicit user message; the frozen "
            "request was intentionally preserved and the historical scope is "
            "SF-1B context only.",
        ),
        next_required_evidence=(
            "No SF-1C reuse: SF-1B reentry is provenance only and must not be "
            "re-consumed or treated as a LoadedSF1ARun.",
        ),
        owner_role="APPROVAL_AUTHORITY",
        blocking=False,
    )

    # --- 3. No SF-1C request package or execution approval -----------------
    sf1c_artifacts = _sf1c_approval_artifacts(root)
    approval_condition_rows = [
        {
            "id": row["id"],
            "met": row["met"] == "True",
            "status": row["status"],
            "description": row["description"],
            "evidence": row["evidence"],
        }
        for row in approval_conditions
    ]
    row_3 = _make_row(
        row_id="SF1C_APPROVAL_ABSENCE",
        domain="approval_scope",
        subject="SF-1C execution approval and request package",
        observed=ctx.obs(
            P_LIFECYCLE,
            {
                "lifecycle_current_state": lifecycle_block["current_state"],
                "request_package_created": lifecycle_block[
                    "request_package_created"
                ],
                "execution_authorized": lifecycle_block["execution_authorized"],
                "approval_issued": lifecycle_block["approval_issued"],
                "generation_ready_to_generate": generation["ready_to_generate"],
                "generation_unmet_condition_ids": generation[
                    "unmet_condition_ids"
                ],
                "approval_conditions": approval_condition_rows,
                "gates": {
                    "sf1c_execution_approval": gates["sf1c_execution_approval"],
                    "sf1c_real_scoring": gates["sf1c_real_scoring"],
                    "cumulative_evaluator_calls": gates[
                        "cumulative_evaluator_calls"
                    ],
                },
                "sf1c_approval_artifact_paths": sf1c_artifacts,
                "wave14_request_draft_status": request["status"],
                "wave14_request_draft_executable": request["executable"],
            },
            "NO_SF1C_REQUEST_OR_EXECUTION_APPROVAL",
            additional=[P_APPROVAL_CONDITIONS, P_REQUEST, P_REVALIDATION],
        ),
        approval_status="NOT_EVALUATED_NO_SF1C_REQUEST",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No SF-1C request package, ScoringRunApproval, Sf1ExecutionApproval, "
            "or claim artifact exists. A1-A5 are NOT_EVALUATED_NO_REQUEST and "
            "the Wave14 draft is frozen, stale, and non-executable."
        ),
        runtime_verification="UNVERIFIED",
        discrepancy=(),
        next_required_evidence=(
            "Generate a new versioned SF-1C request only after runtime/scorer/"
            "pocket/authority inputs and software blockers are satisfied.",
            "Obtain explicit user SF-1C execution approval bound to request "
            "digest, command, ledger root, production binding-store identity, "
            "and evaluator budget.",
        ),
        owner_role="APPROVAL_AUTHORITY",
        blocking=True,
    )

    # --- 4. Wave 18 review conclusion: persisted synthetic-scope intake ---
    conclusion_paths = _persisted_wave18_conclusion_paths(root)
    intake_additional = [P_W18_B_REPORT, P_W18_C_README]
    if w18_intake_present:
        intake_additional.append(P_W18_INTAKE)
    intake_value = {
        "path": P_W18_INTAKE,
        "present": w18_intake_present,
        "schema": w18_intake.get("schema"),
        "review_id": w18_intake.get("review_id"),
        "verdict": w18_intake.get("verdict"),
        "evidence_scope": w18_intake.get("evidence_scope"),
        "production_factory_p0": w18_intake.get("production_factory_p0"),
        "execution_controls_final_review": w18_intake.get(
            "execution_controls_final_review"
        ),
        "request_lifecycle_review": w18_intake.get("request_lifecycle_review"),
        "execution_authorized": w18_intake.get("execution_authorized"),
        "sf1c_real_scoring": w18_intake.get("sf1c_real_scoring"),
        "approval_phase_started": w18_intake.get("approval_phase_started"),
        "cumulative_evaluator_calls": w18_intake.get(
            "cumulative_evaluator_calls"
        ),
    }
    row_4 = _make_row(
        row_id="WAVE18_SYNTHETIC_SCOPE_CONCLUSION",
        domain="approval_scope",
        subject="Wave 18 final review and production-factory P0 closure",
        observed=ctx.obs(
            P_W18_INTEGRATION,
            {
                "wave18_integration_status": w18_integration["status"],
                "production_factory_p0": w18_integration[
                    "production_factory_p0"
                ],
                "gates": w18_integration["gates"],
                "wave18_agent_b_status": w18_b_report["status"],
                "lead_supplied_review_conclusion": (
                    "ACCEPTED_FOR_SYNTHETIC_SCOPE; production factory P0 CLOSED"
                ),
                "persisted_review_conclusion_needle": (
                    "ACCEPTED_FOR_SYNTHETIC_SCOPE"
                ),
                "persisted_review_conclusion_paths": conclusion_paths,
                "persisted_review_conclusion_found": bool(conclusion_paths),
                "persisted_review_intake": intake_value,
            },
            (
                "PERSISTED_REVIEW_ACCEPTED_SYNTHETIC_SCOPE_ONLY"
                if w18_intake_present
                else "LEAD_SUPPLIED_SYNTHETIC_SCOPE_ONLY"
            ),
            additional=intake_additional,
        ),
        approval_status="SYNTHETIC_SCOPE_ONLY_NO_SF1C_EXECUTION_AUTHORIZATION",
        approval_id=(
            w18_intake.get("review_id")
            if w18_intake_present
            else "lead-message-wave18-review"
        ),
        approval_consumed=False,
        approval_detail=(
            "Wave 19 review intake records Wave 18 final independent review as "
            "ACCEPTED_FOR_SYNTHETIC_SCOPE and production factory P0 CLOSED, "
            "with execution_authorized=false and sf1c_real_scoring="
            "NOT_AUTHORIZED. This covers synthetic/mock controls only and is "
            "not an SF-1C execution approval."
        ),
        runtime_verification="SYNTHETIC_VERIFIED",
        discrepancy=(
            (
                "Wave18 integration-summary remains READY_FOR_INDEPENDENT_REVIEW "
                "with FINAL_REVIEW_PENDING, but the later Wave19 review intake "
                "records ACCEPTED_FOR_SYNTHETIC_SCOPE and production factory "
                "P0 CLOSED; the intake is the later final-review record.",
            )
            if w18_intake_present
            else (
                "Lead message supplies ACCEPTED_FOR_SYNTHETIC_SCOPE and P0 "
                "CLOSED, but no persisted Wave 18 review artifact under "
                "r7-evidence/*wave18* or docs contains that conclusion; "
                "integration-summary remains READY_FOR_INDEPENDENT_REVIEW with "
                "FINAL_REVIEW_PENDING.",
            )
        ),
        next_required_evidence=(
            (
                "No further review artifact required for this input; preserve "
                "the frozen intake and do not treat synthetic-scope acceptance "
                "as SF-1C execution authorization.",
            )
            if w18_intake_present
            else (
                "Persist the Wave 18 final review verdict and P0 closure artifact "
                "under immutable review evidence if it must be cited as an "
                "approved authority rather than a lead-provided input.",
            )
        ),
        owner_role="INDEPENDENT_QA",
        blocking=False,
    )

    # --- 5. Wave 18 production factory control policy ----------------------
    production_factory_section = _section(
        adapter_text,
        "def build_production_scorer_factory(",
        "def build_test_double_scorer_factory(",
    )
    test_double_factory_section = _section(
        adapter_text,
        "def build_test_double_scorer_factory(",
        "def _test_double_worker(",
    )
    legacy_exception = "strict_production_binding = scorer_factory is None"
    row_5 = _make_row(
        row_id="WAVE18_PRODUCTION_FACTORY_CONTROL",
        domain="runtime_verification",
        subject="production factory and synthetic harness policy separation",
        observed=ctx.obs(
            P_ENTRY,
            {
                "entry_policy": {
                    "is_production_factory_marker": "is_production_seam",
                    "is_explicit_test_double_expression": (
                        "is_explicit_test_double = is_test_double_prefix and "
                        "not is_production_factory"
                    ),
                    "production_mode_expression": (
                        "production_mode = scorer_factory is None or "
                        "is_production_factory"
                    ),
                    "strict_production_binding_expression": (
                        "strict_production_binding = production_mode"
                    ),
                    "legacy_strict_exception_present": legacy_exception
                    in entry_text,
                    "production_mode_used_for_verify": (
                        "require_production_binding_store_kind="
                        "strict_production_binding" in entry_text
                    ),
                    "production_mode_used_for_claim": (
                        "require_production_binding_store=strict_production_binding"
                        in entry_text
                    ),
                    "mixed_markers_fail_closed": (
                        "a production-seam scorer_factory cannot also carry "
                        "test-double markers" in entry_text
                    ),
                },
                "adapter_factory_separation": {
                    "production_factory_has_is_production_seam": (
                        "is_production_seam = True" in production_factory_section
                    ),
                    "production_factory_has_test_double_marker": (
                        "is_test_double" in production_factory_section
                    ),
                    "test_double_factory_has_is_test_double_seam": (
                        "is_test_double_seam = True" in test_double_factory_section
                    ),
                    "test_double_factory_has_is_test_double_factory": (
                        "is_test_double_factory = True"
                        in test_double_factory_section
                    ),
                    "test_double_factory_has_production_marker": (
                        "is_production_seam" in test_double_factory_section
                    ),
                },
                "wave18_runtime_contract": w18_b_report["runtime_contract"],
                "wave18_production_factory_tests": w18_b_report["tests"][
                    "targeted_wave18"
                ],
            },
            "SYNTHETIC_CONTROL_POLICY_VERIFIED",
            additional=[
                P_ADAPTER,
                P_W18_B_REPORT,
                P_W18_C_README,
            ],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No execution approval; Wave 18 synthetic tests verify that default "
            "and injected production-seam factories require a production "
            "binding store, while only an explicit test-double harness may use "
            "a synthetic store."
        ),
        runtime_verification="SYNTHETIC_VERIFIED",
        discrepancy=(),
        next_required_evidence=(
            "Real product runtime wiring still requires approved runtime/scorer "
            "identity, a worker request, and an explicit SF-1C execution "
            "approval; synthetic policy tests do not verify real runtime.",
        ),
        owner_role="EXECUTION_CONTROL_OWNER",
        blocking=False,
    )

    # --- 6. Product bridge code is present, synthetic only -----------------
    w14_b_verdict = w14_b_verification["verdict"]
    w14_b_gaps = w14_b_verification["gaps"]
    w14_b_tests = w14_b_verification["mock_test_results"]
    w14_b_reentry_boundary = w14_b_verification["stored_sf1b_reentry_boundary"][
        "stored_sf1b_reentry"
    ]
    row_6 = _make_row(
        row_id="PRODUCT_BRIDGE_AUTHORITY",
        domain="product_integration",
        subject="SF-1B -> SF-1C product bridge and caller-supplied authority",
        observed=ctx.obs(
            P_BRIDGE,
            {
                "module": "betelgeuze_engine_v2.docking.r7_sf1b_sf1c_product_bridge",
                "authority_class_fields": bridge_meta["classes"].get(
                    "ProductBridgeAuthority", []
                ),
                "required_caller_objects": [
                    "caller-supplied ProductBridgeAuthority",
                    "caller-supplied ScorerIdentityPin",
                    "caller-supplied ScorerV1Config",
                    "caller-supplied ScorerBackendOptions",
                    "caller-supplied ScorerBackendReceipt",
                    "caller-approved PocketDefinition",
                    "LoadedSF1ARun",
                ],
                "stored_product_authority_present": False,
                "stored_product_outputs_present": False,
                "stored_sf1b_reentry_is_loaded_sf1a_run": w14_b_reentry_boundary[
                    "is_loaded_sf1a_run"
                ],
                "stored_sf1b_reentry_direct_bridge_input_accepted": w14_b_reentry_boundary[
                    "direct_bridge_input_accepted"
                ],
                "wave14_b_verdict": w14_b_verdict,
                "wave14_b_synthetic_bridge_tests": {
                    "passed": w14_b_tests["passed"],
                    "failed": w14_b_tests["failed"],
                    "errors": w14_b_tests["errors"],
                    "exit_code": w14_b_tests["exit_code"],
                },
                "wave14_b_gap_ids": [gap["id"] for gap in w14_b_gaps],
            },
            "SOURCE_PRESENT_SYNTHETIC_ONLY_NO_PRODUCT_OUTPUTS",
            additional=[P_W14_B_VERIFICATION, P_W14_B_README],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No approval applies: Wave 14 bridge evidence is synthetic-only; "
            "no authorized SF-1C execution has stored product outputs."
        ),
        runtime_verification="SYNTHETIC_VERIFIED",
        discrepancy=(),
        next_required_evidence=(
            "Authorized SF-1C run must supply and bind the caller-authority "
            "objects and store product outputs; keep Wave14 frozen.",
            "Resolve open dependency PRODUCT-INTEGRATION-001 only through an "
            "authorized run, not synthetic fixtures.",
        ),
        owner_role="PRODUCT_BRIDGE_OWNER",
        blocking=True,
    )

    # --- 7. Product context / prepared inputs ------------------------------
    product_binding = request["product_binding"]
    row_7 = _make_row(
        row_id="PRODUCT_CONTEXT_INPUTS",
        domain="product_integration",
        subject="Product context, scorer config, backend, and pocket inputs",
        observed=ctx.obs(
            P_REQUEST,
            {
                "product_binding_status": product_binding["status"],
                "approved_pocket": product_binding["approved_pocket"],
                "backend_receipt": product_binding["backend_receipt"],
                "scorer_identity_pin": product_binding["scorer_identity_pin"],
                "context_fingerprint_sha256": product_binding[
                    "context_fingerprint_sha256"
                ],
                "prepared_target_identity_sha256": product_binding[
                    "prepared_target_identity_sha256"
                ],
                "required_objects": product_binding["required_objects"],
                "runner_binding_status": request["runner_binding"]["status"],
                "runner_binding_reason": request["runner_binding"]["reason"],
                "product_context_outputs_stored": False,
            },
            "NOT_SUPPLIED_NO_PRODUCT_CONTEXT",
            additional=[P_REVALIDATION, P_W14_B_VERIFICATION],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No SF-1C approval; product context/prepared target objects and "
            "product outputs are not supplied in the frozen draft."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(
            "Wave14 request reserves product context contracts but all required "
            "product objects are not supplied; no authorized run has stored "
            "product context or prepared target output.",
        ),
        next_required_evidence=(
            "Obtain caller-approved PocketDefinition, ScorerIdentityPin, "
            "ScorerV1Config, ScorerBackendOptions, ScorerBackendReceipt, "
            "ProductBridgeAuthority, and LoadedSF1ARun.",
            "Materialize and store product context/prepared-target under "
            "authorized SF-1C run and close CTX-SCHEMA-001/CANDIDATE-INGESTION-001.",
        ),
        owner_role="PRODUCT_BRIDGE_OWNER",
        blocking=True,
    )

    # --- 8. Runtime build metadata is observed, not an approved pin --------
    row_8 = _make_row(
        row_id="RUNTIME_IDENTITY_CURRENT",
        domain="runtime_identity",
        subject="Observed native runtime build metadata and approval status",
        observed=ctx.obs(
            P_RUNTIME_PINS,
            {
                "contract": runtime_pins["contract"],
                "review_status": runtime_pins["review_status"],
                "observed_build_info": build_info,
                "adapter_expected_pins": adapter_expected,
                "notes": runtime_pins["notes"],
                "approved_runtime_identity_pin_present": False,
                "wave4_synthetic_values_are_not_real_runtime_evidence": True,
            },
            "OBSERVED_NOT_APPROVED",
            additional=[P_REVALIDATION],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No runtime identity approval exists; runtime-pins review_status is "
            "OBSERVED_NOT_APPROVED and Wave4 fixture metadata is synthetic."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(
            "Build metadata was observed during Wave14, but it is not an "
            "approved runtime identity pin and no runtime/scorer execution "
            "receipt verifies it.",
        ),
        next_required_evidence=(
            "Obtain a reviewed real runtime identity pin artifact and bind it "
            "into a new SF-1C request before approval (PIN-RUNTIME-IDENTITY, "
            "RUNTIME-METADATA-REVIEW).",
        ),
        owner_role="RUNTIME_AUTHORITY",
        blocking=True,
    )

    # --- 9. Native extension observed file hash ---------------------------
    native_obs = observed_files["native_extension"]
    row_9 = _make_row(
        row_id="NATIVE_EXTENSION_CURRENT",
        domain="runtime_identity",
        subject="Native extension file identity",
        observed=ctx.obs(
            P_RUNTIME_PINS,
            {
                "observed_runtime_file": native_obs,
                "adapter_expected_native_extension_sha256": adapter_expected[
                    "native_extension_sha256"
                ],
                "observed_matches_adapter_expected_pin": (
                    native_obs["sha256"]
                    == adapter_expected["native_extension_sha256"]
                ),
                "current_host_file_probe_performed": False,
                "approved_native_extension_pin_present": False,
            },
            "OBSERVED_FILE_HASH_MATCH_NOT_APPROVED",
            additional=[P_ADAPTER],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "Wave14 observation reports the host extension file exists and its "
            "SHA-256 matches the adapter expected pin; this is not an approved "
            "runtime pin or execution receipt."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(
            "Extension hash matches the adapter expected pin in Wave14 "
            "evidence, but no approved runtime identity pin binds it to a "
            "scoring run.",
        ),
        next_required_evidence=(
            "Bind the reviewed extension hash in an approved runtime identity "
            "pin and verify it in a runtime receipt before any real scorer call.",
        ),
        owner_role="RUNTIME_AUTHORITY",
        blocking=True,
    )

    # --- 10. Cargo.lock observed file hash ---------------------------------
    cargo_obs = observed_files["cargo_lock"]
    row_10 = _make_row(
        row_id="CARGO_LOCK_CURRENT",
        domain="runtime_identity",
        subject="Cargo.lock build-input identity",
        observed=ctx.obs(
            P_RUNTIME_PINS,
            {
                "observed_runtime_file": cargo_obs,
                "adapter_expected_cargo_lock_sha256": adapter_expected[
                    "cargo_lock_sha256"
                ],
                "current_repo_path": P_CARGO_LOCK,
                "current_repo_sha256": current_cargo_lock["sha256"],
                "current_repo_bytes": current_cargo_lock["bytes"],
                "current_repo_matches_observation": (
                    current_cargo_lock["sha256"] == cargo_obs["sha256"]
                ),
                "current_repo_matches_adapter_expected_pin": (
                    current_cargo_lock["sha256"]
                    == adapter_expected["cargo_lock_sha256"]
                ),
            },
            "OBSERVED_FILE_HASH_MATCH_NOT_APPROVED",
            additional=[P_ADAPTER],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No approval; Cargo.lock matches the observed and expected pin, "
            "which is a static build-input hash only."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(
            "Cargo.lock hash matches the Wave14 observation and adapter pin, "
            "but no approved runtime identity pin or runtime receipt exists.",
        ),
        next_required_evidence=(
            "Bind Cargo.lock hash in the reviewed runtime identity pin and "
            "verify it against the loaded native session receipt.",
        ),
        owner_role="RUNTIME_AUTHORITY",
        blocking=True,
    )

    # --- 11. Scorer source observed file hash ------------------------------
    scorer_obs = observed_files["scorer_source"]
    row_11 = _make_row(
        row_id="SCORER_SOURCE_CURRENT",
        domain="scorer_identity",
        subject="Scorer v1 source identity",
        observed=ctx.obs(
            P_RUNTIME_PINS,
            {
                "observed_runtime_file": scorer_obs,
                "adapter_expected_scorer_source_sha256": adapter_expected[
                    "scorer_source_sha256"
                ],
                "current_repo_path": P_SCORER_SOURCE,
                "current_repo_sha256": current_scorer_source["sha256"],
                "current_repo_bytes": current_scorer_source["bytes"],
                "current_repo_matches_observation": (
                    current_scorer_source["sha256"] == scorer_obs["sha256"]
                ),
                "current_repo_matches_adapter_expected_pin": (
                    current_scorer_source["sha256"]
                    == adapter_expected["scorer_source_sha256"]
                ),
                "approved_scorer_identity_artifact_present": False,
            },
            "OBSERVED_FILE_HASH_MATCH_NOT_APPROVED",
            additional=[P_ADAPTER, P_SOURCE_PINS],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No approval; scorer_v1.py matches the observed runtime pin and "
            "adapter expected hash, but no caller-supplied scorer identity "
            "artifact is stored."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(
            "Source hash matches the static pin, but no approved "
            "ScorerIdentityPin (including config, context fingerprint, native "
            "extension, and backend receipt) exists.",
        ),
        next_required_evidence=(
            "Obtain caller-supplied ScorerIdentityPin/config/backend receipt and "
            "bind source pins and context fingerprint in the SF-1C request.",
        ),
        owner_role="SCORER_IDENTITY_AUTHORITY",
        blocking=True,
    )

    # --- 12. ScorerIdentityPin contract, no stored real instance -----------
    scorer_pin_fields = runtime_meta["classes"].get("ScorerIdentityPin", [])
    row_12 = _make_row(
        row_id="SCORER_IDENTITY_PIN",
        domain="scorer_identity",
        subject="ScorerIdentityPin contract and stored artifact",
        observed=ctx.obs(
            P_INPUTS,
            {
                "class_fields": scorer_pin_fields,
                "contract": runtime_meta["constants"].get(
                    "SCORER_IDENTITY_PIN_CONTRACT"
                ),
                "verification_function_present": "verify_scorer_identity_pin"
                in runtime_meta["functions"],
                "native_extension_field_contract": runtime_meta["constants"].get(
                    "NATIVE_EXTENSION_PIN_CONTRACT"
                ),
                "backend_receipt_field_contract": runtime_meta["constants"].get(
                    "BACKEND_RECEIPT_BINDING_CONTRACT"
                ),
                "stored_real_pin_present": False,
                "request_product_binding_scorer_identity_pin": product_binding[
                    "scorer_identity_pin"
                ],
            },
            "CONTRACT_PRESENT_NO_STORED_REAL_PIN",
            additional=[P_REQUEST, P_DEPS],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No approval; the request draft records scorer_identity_pin=null "
            "and no real ScorerIdentityPin artifact was found."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(),
        next_required_evidence=(
            "Obtain and store a caller-supplied real ScorerIdentityPin with "
            "config, context fingerprint, native extension pin, and backend "
            "receipt; verify source pins and context (PIN-SCORER-IDENTITY, "
            "SCORER-IDENTITY-001).",
        ),
        owner_role="SCORER_IDENTITY_AUTHORITY",
        blocking=True,
    )

    # --- 13. ScorerBackendReceiptBinding contract --------------------------
    row_13 = _make_row(
        row_id="SCORER_BACKEND_RECEIPT",
        domain="scorer_identity",
        subject="ScorerBackendReceiptBinding contract and stored receipt",
        observed=ctx.obs(
            P_INPUTS,
            {
                "class_fields": runtime_meta["classes"].get(
                    "ScorerBackendReceiptBinding", []
                ),
                "contract": runtime_meta["constants"].get(
                    "BACKEND_RECEIPT_BINDING_CONTRACT"
                ),
                "expected_schema_id": runtime_meta["constants"].get(
                    "SCORER_V1_BACKEND_RECEIPT_SCHEMA_ID"
                ),
                "review_status": build_info["review_status"],
                "stored_backend_receipt_present": False,
                "observed_build_info_is_not_a_receipt": True,
                "request_product_binding_backend_receipt": product_binding[
                    "backend_receipt"
                ],
            },
            "CONTRACT_PRESENT_NO_STORED_RECEIPT",
            additional=[P_RUNTIME_PINS, P_REQUEST, P_DEPS],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No approval; request product_binding.backend_receipt is null and "
            "no verified native backend receipt is stored."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(),
        next_required_evidence=(
            "Obtain a real backend receipt from a real native session and bind "
            "it in ScorerIdentityPin; do not fabricate from observed build_info "
            "(PIN-SCORER-IDENTITY, SCORER-IDENTITY-001).",
        ),
        owner_role="SCORER_IDENTITY_AUTHORITY",
        blocking=True,
    )

    # --- 14. Worker request contract and SF1B dry-run only -----------------
    row_14 = _make_row(
        row_id="WORKER_REQUEST",
        domain="worker_identity",
        subject="Native scorer worker request contract and product request",
        observed=ctx.obs(
            P_WORKER,
            {
                "worker_module": worker_meta["constants"].get("WORKER_MODULE"),
                "worker_attr": worker_meta["constants"].get("WORKER_ATTR"),
                "request_contract": worker_meta["constants"].get(
                    "WORKER_REQUEST_CONTRACT"
                ),
                "response_contract": worker_meta["constants"].get(
                    "WORKER_RESPONSE_CONTRACT"
                ),
                "forbidden_worker_name_fragments": list(
                    worker_meta["constants"].get("FORBIDDEN_WORKER_NAME_FRAGMENTS", ())
                ),
                "serialization_function_present": "build_worker_payload"
                in worker_meta["functions"],
                "complete_product_worker_request_present": False,
                "sf1b_worker_dry_run": {
                    "path": P_SF1B_REENTRY,
                    "contract": sf1b_reentry["worker_dry_run"]["contract"],
                    "serialized_bytes": sf1b_reentry["worker_dry_run"][
                        "serialized_bytes"
                    ],
                    "request_sha256": sf1b_reentry["worker_dry_run"][
                        "request_sha256"
                    ],
                    "scorer_called": sf1b_reentry["worker_dry_run"][
                        "scorer_called"
                    ],
                    "evaluator_calls": sf1b_reentry["worker_dry_run"][
                        "evaluator_calls"
                    ],
                    "candidate_ids": sf1b_reentry["worker_dry_run"][
                        "candidate_ids"
                    ],
                },
            },
            "CONTRACT_PRESENT_ONLY_SF1B_DRY_RUN",
            additional=[P_SF1B_REENTRY, P_DEPS],
        ),
        approval_status="EXPLICIT_USER_APPROVAL_CONTEXT_REENTRY_ONLY_CONSUMED",
        approval_id="r7-sf1b-1gpk-001",
        approval_consumed=True,
        approval_detail=(
            "SF-1B reentry approval covered only context/proposal identities and "
            "the worker dry-run serialization (scorer_called=false, "
            "evaluator_calls=0). It is not authorization for a complete product "
            "worker request or real scorer execution."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(
            "Only the SF-1B worker dry-run serialization exists (2662 bytes, "
            "request_sha256 f68367c5481dc175c84017e1553eef28656f9263140ae36d246d59111c24e2b9); "
            "no complete product worker request is stored.",
        ),
        next_required_evidence=(
            "Materialize and store the complete product worker request under "
            "caller authority and close WORKER-REQUEST-001; do not execute a "
            "real scorer unless separately authorized.",
        ),
        owner_role="WORKER_RUNTIME_OWNER",
        blocking=True,
    )

    # --- 15. Worker runtime identity ---------------------------------------
    row_15 = _make_row(
        row_id="WORKER_RUNTIME_IDENTITY",
        domain="worker_identity",
        subject="Worker runtime identity and isolated execution evidence",
        observed=ctx.obs(
            P_DEPS,
            {
                "worker_module": worker_meta["constants"].get("WORKER_MODULE"),
                "worker_attr": worker_meta["constants"].get("WORKER_ATTR"),
                "worker_runtime_identity_artifact_present": False,
                "worker_runtime_verified": False,
                "worker_request_dependency": _dep(
                    dependencies, "WORKER-REQUEST-001"
                ),
                "sf1b_reentry_scorer_called": sf1b_reentry["scorer_called"],
                "sf1b_reentry_evaluator_calls": sf1b_reentry["evaluator_calls"],
            },
            "ABSENT_NO_WORKER_RUNTIME_IDENTITY",
            additional=[P_WORKER, P_SF1B_REENTRY],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No approval for a real worker runtime; SF-1B dry-run did not call "
            "the scorer or a real worker."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(
            "Worker identity is code-level module/attribute only; no isolated "
            "worker runtime identity, environment receipt, or real worker "
            "response exists.",
        ),
        next_required_evidence=(
            "Define and verify worker runtime identity/isolation receipt and "
            "bind it to a complete worker request (WORKER-REQUEST-001).",
        ),
        owner_role="WORKER_RUNTIME_OWNER",
        blocking=True,
    )

    # --- 16. SF-1C execution request package -------------------------------
    row_16 = _make_row(
        row_id="SF1C_EXECUTION_REQUEST",
        domain="execution_request",
        subject="SF-1C execution request package state",
        observed=ctx.obs(
            P_REQUEST,
            {
                "wave14_request_contract": request["contract"],
                "wave14_request_status": request["status"],
                "wave14_request_executable": request["executable"],
                "wave14_ready_for_approval": request["ready_for_approval"],
                "candidate_count": request["candidate_count"],
                "candidate_ids": request["candidate_ids"],
                "target_id": request["target_id"],
                "source_binding_source_count": request["source_binding"][
                    "source_count"
                ],
                "runner_binding_status": request["runner_binding"]["status"],
                "product_binding_status": product_binding["status"],
                "lifecycle_current_state": lifecycle_block["current_state"],
                "lifecycle_request_package_created": lifecycle_block[
                    "request_package_created"
                ],
                "generation_ready_to_generate": generation["ready_to_generate"],
                "generation_unmet_condition_ids": generation[
                    "unmet_condition_ids"
                ],
                "wave16_revalidation_status": revalidation["status"],
                "wave16_executable": revalidation["executable"],
                "wave16_ready_for_approval": revalidation["ready_for_approval"],
                "wave16_request_blocker_rows": revalidation["remaining"][
                    "request_blocker_rows"
                ],
            },
            "DRAFT_BLOCKED_STALE_NOT_EXECUTABLE",
            additional=[P_REVALIDATION, P_LIFECYCLE, P_DEPS],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No SF-1C request approval exists; Wave14 draft is frozen, stale, "
            "and DRAFT_BLOCKED; Wave16 revalidation keeps it non-executable."
        ),
        runtime_verification="UNVERIFIED",
        discrepancy=(
            "Wave14 request draft predates current source pins and cannot be "
            "executed; Wave18 lifecycle is DRAFT_BLOCKED with 3 unmet "
            "generation conditions and no generator implemented.",
        ),
        next_required_evidence=(
            "Close unmet generation conditions and implement/run the versioned "
            "request generator only after prerequisites; then static preflight "
            "and independent review before user approval.",
            "Do not use the frozen Wave14 draft as the SF-1C execution request.",
        ),
        owner_role="REQUEST_PACKAGE_OWNER",
        blocking=True,
    )

    # --- 17. Request source pins are stale --------------------------------
    row_17 = _make_row(
        row_id="REQUEST_SOURCE_PIN_STALENESS",
        domain="source_integrity",
        subject="Wave14 request source pins versus current source",
        observed=ctx.obs(
            P_SOURCE_PINS,
            {
                "contract": source_pins["contract"],
                "source_count": source_pins["source_count"],
                "entry_wave14_pin_sha256": wave14_source_entry,
                "entry_current_sha256": entry_snapshot["sha256"],
                "entry_pin_stale": wave14_source_entry != entry_snapshot["sha256"],
                "runner_wave14_pin_sha256": wave14_source_runner,
                "runner_current_sha256": runner_snapshot["sha256"],
                "runner_pin_stale": (
                    wave14_source_runner != runner_snapshot["sha256"]
                ),
                "adapter_current_sha256": adapter_snapshot["sha256"],
                "adapter_pin_matches": (
                    source_pins["sources"][P_ADAPTER]["sha256"]
                    == adapter_snapshot["sha256"]
                ),
                "wave16_revalidation_status": revalidation["status"],
                "wave16_executable": revalidation["executable"],
                "wave16_ready_for_approval": revalidation["ready_for_approval"],
                "wave16_remaining_request_blocker_ids": revalidation[
                    "remaining"
                ]["request_blocker_ids"],
            },
            "STALE_PINS_FROZEN_REQUEST",
            additional=[P_RUNTIME_PINS, P_REVALIDATION],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No approval; Wave16 revalidation marked the frozen Wave14 request "
            "stale and non-executable after entry/runner source changed."
        ),
        runtime_verification="UNVERIFIED",
        discrepancy=(
            "Wave14 request pins entry/runner to pre-Wave14 hashes while current "
            "entry/runner differ; Wave16 revalidation preserves the frozen "
            "request as stale and does not authorize execution.",
        ),
        next_required_evidence=(
            "Regenerate request source pins in a new versioned request package "
            "only after all request blockers and generation conditions are "
            "resolved.",
        ),
        owner_role="REQUEST_PACKAGE_OWNER",
        blocking=True,
    )

    # --- 18. Pocket authority ----------------------------------------------
    pocket_gap = next(
        (gap for gap in w14_b_gaps if gap["id"] == "GAP-POCKET-AUTHORITY"),
        None,
    )
    row_18 = _make_row(
        row_id="POCKET_AUTHORITY",
        domain="product_integration",
        subject="Caller-approved PocketDefinition authority",
        observed=ctx.obs(
            P_DEPS,
            {
                "dependency": _dep(dependencies, "POCKET-AUTHORITY-001"),
                "wave14_request_product_binding_approved_pocket": product_binding[
                    "approved_pocket"
                ],
                "wave14_b_gap": pocket_gap,
                "caller_approved_pocket_stored": False,
            },
            "ABSENT_NO_APPROVED_POCKET",
            additional=[P_REQUEST, P_W14_B_VERIFICATION],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No approval; the frozen draft has approved_pocket=null and Wave14 B "
            "reports GAP-POCKET-AUTHORITY."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(
            "The bridge requires a caller-approved PocketDefinition in the "
            "derived coordinate frame, but no such artifact is stored or "
            "supplied.",
        ),
        next_required_evidence=(
            "Obtain caller-approved PocketDefinition geometry/policy and verify "
            "source artifact digest and coordinate frame match SF-1A "
            "(POCKET-AUTHORITY-001).",
        ),
        owner_role="POCKET_AUTHORITY",
        blocking=True,
    )

    # --- 19. Evaluator budget ----------------------------------------------
    budget_binding = request["budget_binding"]
    row_19 = _make_row(
        row_id="EVALUATOR_BUDGET",
        domain="approval_scope",
        subject="Cumulative evaluator budget and stop conditions",
        observed=ctx.obs(
            P_LIFECYCLE,
            {
                "wave14_budget_binding": budget_binding,
                "wave14_gates_cumulative_evaluator_calls": request["gates"][
                    "cumulative_evaluator_calls"
                ],
                "wave16_gates_cumulative_evaluator_calls": revalidation["gates"][
                    "cumulative_evaluator_calls"
                ],
                "wave18_gates_cumulative_evaluator_calls": gates[
                    "cumulative_evaluator_calls"
                ],
                "sf1b_preflight_cumulative_before": sf1b_preflight[
                    "cumulative_evaluator_calls_before"
                ],
                "sf1b_postcheck_cumulative_after": sf1b_postcheck[
                    "cumulative_evaluator_calls_after"
                ],
                "sf1a_approval_evaluator_calls_allowed": sf1a_evaluator_calls,
                "sf1b_reentry_evaluator_calls": sf1b_reentry[
                    "evaluator_calls"
                ],
            },
            "CUMULATIVE_104_PRESERVED_NO_SF1C_BUDGET_AUTHORIZED",
            additional=[P_REQUEST, P_REVALIDATION, P_SF1B_PREFLIGHT, P_SF1B_POSTCHECK],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No SF-1C evaluator budget is authorized; the frozen draft records "
            "allowed_for_this_draft=0 and cumulative_before=104."
        ),
        runtime_verification="UNVERIFIED",
        discrepancy=(
            "Wave14 draft describes a potential 4-call / cumulative-108 plan if "
            "approved, but no SF-1C request or approval exists; cumulative "
            "evaluator calls remain 104.",
        ),
        next_required_evidence=(
            "Any new SF-1C approval must bind evaluator budget and candidate "
            "scope explicitly; preserve cumulative evaluator count 104 until "
            "an authorized run.",
        ),
        owner_role="APPROVAL_AUTHORITY",
        blocking=True,
    )

    # --- 20. SF-1B output is provenance only -------------------------------
    row_20 = _make_row(
        row_id="SF1B_CONTEXT_PROVENANCE",
        domain="product_integration",
        subject="SF-1B reentry output reuse boundary",
        observed=ctx.obs(
            P_W14_B_VERIFICATION,
            {
                "stored_sf1b_reentry_boundary": w14_b_reentry_boundary,
                "reentry_contract": sf1b_reentry["contract"],
                "reentry_status": sf1b_reentry["status"],
                "reentry_scorer_called": sf1b_reentry["scorer_called"],
                "reentry_evaluator_calls": sf1b_reentry["evaluator_calls"],
                "source_manifest_sha256": sf1b_reentry[
                    "source_manifest_sha256"
                ],
                "output_sha256_from_postcheck": sf1b_postcheck["output_sha256"],
            },
            "PROVENANCE_ONLY_NOT_DIRECT_BRIDGE_INPUT",
            additional=[P_SF1B_REENTRY, P_SF1B_POSTCHECK],
        ),
        approval_status="EXPLICIT_USER_APPROVAL_CONTEXT_REENTRY_ONLY_CONSUMED",
        approval_id="r7-sf1b-1gpk-001",
        approval_consumed=True,
        approval_detail=(
            "SF-1B reentry output is consumed historical context evidence from a "
            "single explicit-user-approved reentry; it is not a LoadedSF1ARun "
            "or product context and must not be re-consumed."
        ),
        runtime_verification="UNVERIFIED",
        discrepancy=(
            "Wave14 B verification records direct_bridge_input_accepted=false "
            "and is_loaded_sf1a_run=false for the SF-1B reentry JSON; it cannot "
            "be passed directly to the bridge.",
        ),
        next_required_evidence=(
            "Use SF-1B only as provenance; build new product context from a "
            "LoadedSF1ARun and caller authority under an authorized SF-1C run.",
        ),
        owner_role="PRODUCT_BRIDGE_OWNER",
        blocking=False,
    )

    # --- 21. Production binding-store identity -----------------------------
    row_21 = _make_row(
        row_id="PRODUCTION_BINDING_STORE_IDENTITY",
        domain="runtime_verification",
        subject="Production approval-binding store identity binding",
        observed=ctx.obs(
            P_W18_B_REPORT,
            {
                "wave18_runtime_contract": w18_b_report["runtime_contract"],
                "production_seam_rejection": w18_b_report["runtime_contract"][
                    "production_seam_rejection"
                ],
                "explicit_synthetic_harness": w18_b_report["runtime_contract"][
                    "explicit_synthetic_harness"
                ],
                "approved_production_binding_store_identity_present": False,
                "bound_sf1c_approval_present": False,
                "sf1c_approval_artifact_paths": sf1c_artifacts,
                "wave18_synthetic_tests_only": True,
            },
            "PRODUCTION_STORE_POLICY_IMPLEMENTED_NO_STORE_BOUND",
            additional=[P_W18_INTEGRATION, P_LIFECYCLE, P_DEPS],
        ),
        approval_status="NONE",
        approval_id=None,
        approval_consumed=False,
        approval_detail=(
            "No SF-1C approval exists to bind a production binding-store "
            "identity; Wave18 verified only synthetic/mock control behavior."
        ),
        runtime_verification="RUNTIME_REQUIRED",
        discrepancy=(
            "Code enforces production binding-store kind and identity, but no "
            "production binding store is initialized/bound for an SF-1C "
            "approval and no approved binding identity exists in evidence.",
        ),
        next_required_evidence=(
            "At approval creation, initialize the production binding store, "
            "record its store identity digest in the approval, and reject "
            "changed/missing/kind-mismatched stores before claim/side effects.",
        ),
        owner_role="EXECUTION_CONTROL_OWNER",
        blocking=True,
    )

    rows = [
        row_1,
        row_2,
        row_3,
        row_4,
        row_5,
        row_6,
        row_7,
        row_8,
        row_9,
        row_10,
        row_11,
        row_12,
        row_13,
        row_14,
        row_15,
        row_16,
        row_17,
        row_18,
        row_19,
        row_20,
        row_21,
    ]

    # Capture all observed source paths for reproducibility.
    for row in rows:
        ctx.used_source_paths.add(row["observed"]["path"])
        for additional in row["observed"]["additional_sources"]:
            ctx.used_source_paths.add(additional["path"])
    ctx.used_source_paths.add(P_BASELINE)
    source_snapshots = [ctx.snapshot(path) for path in sorted(ctx.used_source_paths)]

    runtime_counts = Counter(row["runtime_verification"] for row in rows)
    approval_counts = Counter(row["approval_scope"]["status"] for row in rows)
    blocking_rows = [row["row_id"] for row in rows if row["blocking"]]
    discrepancy_rows = [row["row_id"] for row in rows if row["discrepancy"]]

    unconfirmed_items: list[dict[str, Any]] = []
    if not w18_intake_present:
        unconfirmed_items.append(
            {
                "id": "UNCONFIRMED-W18-REVIEW",
                "item": "Wave 18 final review verdict persisted artifact",
                "status": "UNCONFIRMED_LEAD_SUPPLIED_ONLY",
                "detail": (
                    "Lead message states ACCEPTED_FOR_SYNTHETIC_SCOPE and "
                    "production factory P0 CLOSED; no persisted Wave 18 review "
                    "intake artifact was found."
                ),
                "paths": conclusion_paths,
                "owner_role": "INDEPENDENT_QA",
                "next_required_evidence": (
                    "Persist an immutable final review verdict/closure artifact."
                ),
            }
        )
    unconfirmed_items.extend(
        [
            {
                "id": "UNCONFIRMED-RUNTIME-IDENTITY",
                "item": "Real runtime identity pin and receipt",
                "status": "UNCONFIRMED",
                "detail": (
                    "runtime-pins.json is OBSERVED_NOT_APPROVED, observed build "
                    "metadata is static Wave14 evidence, and no approved runtime "
                    "identity pin or runtime execution receipt exists."
                ),
                "paths": [P_RUNTIME_PINS],
                "owner_role": "RUNTIME_AUTHORITY",
                "next_required_evidence": (
                    "Reviewed real runtime identity pin plus real-session "
                    "receipt, separately bound before approval."
                ),
            },
            {
                "id": "UNCONFIRMED-SCORER-IDENTITY",
                "item": "Scorer identity/config/context/backend receipt",
                "status": "UNCONFIRMED",
                "detail": (
                    "ScorerIdentityPin and ScorerBackendReceiptBinding contracts "
                    "exist, but no stored real caller pin, config, context "
                    "fingerprint, backend options, or backend receipt exists."
                ),
                "paths": [P_INPUTS, P_REQUEST],
                "owner_role": "SCORER_IDENTITY_AUTHORITY",
                "next_required_evidence": (
                    "Caller-supplied real ScorerIdentityPin, scorer config, "
                    "context fingerprint, and backend receipt."
                ),
            },
            {
                "id": "UNCONFIRMED-WORKER",
                "item": "Worker runtime identity and complete product worker request",
                "status": "UNCONFIRMED",
                "detail": (
                    "Worker request/response contracts and forbidden-name checks "
                    "exist, but only an SF-1B dry-run payload is stored; no "
                    "product worker runtime identity exists."
                ),
                "paths": [P_WORKER, P_SF1B_REENTRY],
                "owner_role": "WORKER_RUNTIME_OWNER",
                "next_required_evidence": (
                    "Materialized product worker request and isolated worker "
                    "runtime identity receipt under separate authorization."
                ),
            },
            {
                "id": "UNCONFIRMED-PRODUCT-CONTEXT",
                "item": "Product context and approved pocket authority",
                "status": "UNCONFIRMED",
                "detail": (
                    "No LoadedSF1ARun, caller-approved PocketDefinition, "
                    "ProductBridgeAuthority, or stored product context/output "
                    "exists."
                ),
                "paths": [P_REQUEST, P_DEPS],
                "owner_role": "PRODUCT_BRIDGE_OWNER",
                "next_required_evidence": (
                    "Caller authority objects and authorized SF-1C product "
                    "materialization run; keep Wave14 frozen."
                ),
            },
        ]
    )

    blockers = [
        {
            "id": "BLOCKER-01",
            "blocker": "No SF-1C request package or execution approval exists",
            "rows": ["SF1C_APPROVAL_ABSENCE", "SF1C_EXECUTION_REQUEST"],
            "owner_role": "APPROVAL_AUTHORITY",
            "meaning": (
                "A1-A5 approval conditions are NOT_EVALUATED_NO_REQUEST; "
                "Wave14 draft is stale, frozen, and non-executable; lifecycle "
                "current_state is DRAFT_BLOCKED."
            ),
        },
        {
            "id": "BLOCKER-02",
            "blocker": "Approved runtime identity and real file-session binding are missing",
            "rows": [
                "RUNTIME_IDENTITY_CURRENT",
                "NATIVE_EXTENSION_CURRENT",
                "CARGO_LOCK_CURRENT",
                "SCORER_IDENTITY_PIN",
                "SCORER_BACKEND_RECEIPT",
            ],
            "owner_role": "RUNTIME_AUTHORITY",
            "meaning": (
                "Observed build metadata and matching file hashes are not an "
                "approved runtime identity pin or receipt; no real session "
                "receipt exists."
            ),
        },
        {
            "id": "BLOCKER-03",
            "blocker": "Scorer/config/backend authority and worker request are missing",
            "rows": [
                "SCORER_SOURCE_CURRENT",
                "SCORER_IDENTITY_PIN",
                "SCORER_BACKEND_RECEIPT",
                "WORKER_REQUEST",
                "WORKER_RUNTIME_IDENTITY",
            ],
            "owner_role": "SCORER_IDENTITY_AUTHORITY",
            "meaning": (
                "Caller-supplied scorer pin/config/context, backend receipt, "
                "and complete product worker request must be stored before "
                "request generation; only an SF-1B dry-run exists."
            ),
        },
        {
            "id": "BLOCKER-04",
            "blocker": "Product bridge authority, pocket, and context outputs are missing",
            "rows": [
                "PRODUCT_BRIDGE_AUTHORITY",
                "PRODUCT_CONTEXT_INPUTS",
                "POCKET_AUTHORITY",
            ],
            "owner_role": "PRODUCT_BRIDGE_OWNER",
            "meaning": (
                "Bridge code and synthetic tests exist, but no caller-approved "
                "pocket, LoadedSF1ARun, ProductBridgeAuthority, product context, "
                "or stored product outputs exist; PRODUCT-INTEGRATION-001 stays "
                "open."
            ),
        },
        {
            "id": "BLOCKER-05",
            "blocker": "Production binding-store identity is not bound to an SF-1C approval",
            "rows": ["PRODUCTION_BINDING_STORE_IDENTITY"],
            "owner_role": "EXECUTION_CONTROL_OWNER",
            "meaning": (
                "Wave18 synthetic policy is verified, but no production store "
                "identity or SF-1C approval binding exists."
            ),
        },
    ]

    return {
        "schema": SCHEMA,
        "wave": 19,
        "agent": "B",
        "generated_at_utc": AUDIT_GENERATED_AT_UTC,
        "scope": {
            "subject": (
                "SF-1B -> SF-1C product connection runtime identity, scorer "
                "identity, worker identity, observed pins, approval scope, and "
                "unconfirmed/blocking items."
            ),
            "existing_files_modified": [],
            "new_files_allowed": [
                TOOL_PATH,
                TEST_PATH,
                f"{EVIDENCE_DIR}/runtime-readiness.json",
                f"{EVIDENCE_DIR}/identity-matrix.tsv",
                f"{EVIDENCE_DIR}/README.md",
                f"{EVIDENCE_DIR}/no-execution-statement.md",
                f"{EVIDENCE_DIR}/FILE-SHA.tsv",
            ],
        },
        "no_execution_statement": (
            "Static read-only audit. No real scorer, native extension, CASF "
            "input, docking, molecular payload, worker, or real evaluator call "
            "was executed. No stored molecular output was consumed as a new "
            "run. Cumulative evaluator calls remain 104."
        ),
        "evaluator_cumulative_calls": 104,
        "baseline": baseline,
        "source_snapshots": source_snapshots,
        "runtime_verification_legend": RUNTIME_VERIFICATION_LEGEND,
        "sf1c_execution_approval": {
            "present": False,
            "approval_ids": [],
            "matching_artifacts": sf1c_artifacts,
            "wave14_draft_status": request["status"],
            "lifecycle_state": lifecycle_block["current_state"],
            "approval_conditions_all_evaluated": all(
                row["met"] is False and row["status"] == "NOT_EVALUATED_NO_REQUEST"
                for row in approval_condition_rows
            ),
        },
        "summary": {
            "row_count": len(rows),
            "runtime_verification_counts": dict(sorted(runtime_counts.items())),
            "approval_scope_counts": dict(sorted(approval_counts.items())),
            "blocking_rows": blocking_rows,
            "discrepancy_rows": discrepancy_rows,
            "sf1c_execution_approval_present": False,
            "cumulative_evaluator_calls": 104,
        },
        "unconfirmed_items": unconfirmed_items,
        "blocking_items": blockers,
        "rows": rows,
    }


def identity_matrix_rows(report: dict[str, Any]) -> list[dict[str, str]]:
    matrix: list[dict[str, str]] = []
    for row in report["rows"]:
        observed = row["observed"]
        matrix.append(
            {
                "row_id": row["row_id"],
                "domain": row["domain"],
                "subject": row["subject"],
                "observed_value": json.dumps(
                    observed["value"],
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "observed_path": observed["path"],
                "observed_sha256": observed["sha256"],
                "additional_sources": json.dumps(
                    observed["additional_sources"],
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "approval_scope": json.dumps(
                    row["approval_scope"],
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                "runtime_verification": row["runtime_verification"],
                "discrepancy": " | ".join(row["discrepancy"]),
                "next_required_evidence": " | ".join(
                    row["next_required_evidence"]
                ),
                "owner_role": row["owner_role"],
                "blocking": "true" if row["blocking"] else "false",
            }
        )
    return matrix


def render_identity_matrix(report: dict[str, Any]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=IDENTITY_MATRIX_COLUMNS,
        delimiter="\t",
        lineterminator="\n",
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writeheader()
    for row in identity_matrix_rows(report):
        writer.writerow(row)
    return buffer.getvalue()


def render_readme(report: dict[str, Any]) -> str:
    summary = report["summary"]
    blocking_ids = ", ".join(summary["blocking_rows"])
    intake_found = report["rows"][3]["observed"]["value"][
        "persisted_review_conclusion_found"
    ]
    if intake_found:
        wave18_review_line = (
            "- Wave 18 final review intake persists `ACCEPTED_FOR_SYNTHETIC_SCOPE` "
            "and production factory P0 `CLOSED` under "
            "`r7-evidence/r7-sf1c-wave19-request-lifecycle/wave18-final-review-intake.json` "
            "(synthetic software scope only; not SF-1C execution authorization)."
        )
        wave18_finding = (
            "6. **Wave18 production-factory policy is implemented and the final "
            "independent review intake records acceptance for the synthetic "
            "software scope only (P0 CLOSED); no production binding-store "
            "identity is bound to an SF-1C approval.** Wave18 synthetic tests "
            "verify default/injected production-seam factories require a "
            "production store and only explicit test-double harnesses may use "
            "synthetic stores."
        )
    else:
        wave18_review_line = (
            "- Wave 18 synthetic scope is recorded as a lead-provided input "
            "(`ACCEPTED_FOR_SYNTHETIC_SCOPE`; production factory P0 CLOSED); no "
            "persisted final-review artifact containing that conclusion was found."
        )
        wave18_finding = (
            "6. **Wave18 production-factory policy is implemented, but no "
            "production binding-store identity is bound to an SF-1C approval.** "
            "Wave18 synthetic tests verify default/injected production-seam "
            "factories require a production store and only explicit test-double "
            "harnesses may use synthetic stores."
        )
    return f"""# R7 Wave 19 Agent B — runtime identity readiness static audit

Scope: static read-only audit of SF-1B -> SF-1C product-connection readiness:
runtime identity, scorer identity, worker identity, observed pins, user
approval scope, actual runtime verification, and unconfirmed/conflicting items.
No existing source, test, or evidence file was modified. Only this evidence
directory, the new audit tool, and the new Wave 19 test were added.

## Result

- Schema: `{report['schema']}`.
- Wave 19 baseline verified: {report['baseline']['entries']} entries,
  {report['baseline']['matched']} matched, all_match
  `{str(report['baseline']['all_match']).lower()}`.
- Identity rows: {summary['row_count']} in `identity-matrix.tsv`; blocking rows:
  {blocking_ids}.
- Runtime verification counts: {json.dumps(summary['runtime_verification_counts'], ensure_ascii=False)}.
- Cumulative evaluator calls preserved: **104**.
- SF-1C execution approval present: **false**. No SF-1C request package,
  `ScoringRunApproval`, `Sf1ExecutionApproval`, or claim artifact exists.
{wave18_review_line}

## Identity matrix columns

`identity-matrix.tsv` has one row per item with:
`row_id`, `domain`, `subject`, `observed_value` (JSON), `observed_path`,
`observed_sha256`, `additional_sources` (JSON list of path/SHA-256/bytes),
`approval_scope` (JSON: status, approval_id, consumed, detail),
`runtime_verification`, `discrepancy`, `next_required_evidence`, `owner_role`,
and `blocking`. `runtime-readiness.json` contains the same rows with structured
objects plus source snapshots, unconfirmed items, and blockers.

`runtime_verification` taxonomy:
- `SYNTHETIC_VERIFIED`: synthetic/mock fixtures or static contract checks only.
- `RUNTIME_REQUIRED`: approved real runtime identity/authority/receipt missing.
- `UNVERIFIED`: historical/static observation or approval scope with no real
  SF-1C runtime verification.

## Main findings

1. **Approval scope is historical only.** SF-1A `r7-sf1a-1gpk-001` is an
   APPROVED, consumed preparation approval with `evaluator_calls_allowed=0`.
   SF-1B `r7-sf1b-1gpk-001` was a single explicit-user-approved prepared
   context reentry (one run, `scorer_called=false`, `evaluator_calls=0`).
   Neither is an SF-1C execution approval. Wave18 lifecycle is `DRAFT_BLOCKED`
   with A1-A5 all `NOT_EVALUATED_NO_REQUEST`.
2. **Runtime identity is observed, not approved.** `runtime-pins.json` is
   `OBSERVED_NOT_APPROVED`; observed build metadata and matching native
   extension/Cargo.lock/scorer source hashes are static Wave14 observations,
   not an approved runtime identity pin or real-session receipt.
3. **Scorer and worker authority artifacts are absent.** Contracts for
   `ScorerIdentityPin`, `ScorerBackendReceiptBinding`, worker request/response,
   and forbidden worker names exist, but no real caller-supplied scorer pin,
   config/context fingerprint, backend receipt, complete product worker
   request, or worker runtime identity is stored. Only an SF-1B worker dry-run
   serialization exists.
4. **Product bridge is source-only and synthetic-verified.** Wave14 B has 6
   passed synthetic bridge tests and verdict
   `runtime_readiness_for_real_sf1c=BLOCKED_MISSING_RUNTIME_IDENTITY_AND_AUTHORITY`.
   Product context, approved pocket, ProductBridgeAuthority, LoadedSF1ARun,
   and stored product outputs are absent; `PRODUCT-INTEGRATION-001` remains
   open.
5. **Source pins are stale.** Wave14 request pins entry/runner older hashes;
   Wave16 revalidation marks the frozen request stale and non-executable, with
   16 request blockers. A new versioned request is required after prerequisites.
{wave18_finding}

## Reproduction

```bash
python3 tools/r7/audit_sf1c_wave19_runtime_readiness.py --check
python3 tools/r7/audit_sf1c_wave19_runtime_readiness.py --write
python3 -m pytest -q tests/unit/test_r7_wave19_runtime_readiness.py
```

`--write` regenerates `runtime-readiness.json`, `identity-matrix.tsv`,
`README.md`, and `no-execution-statement.md`. The tool never imports the
application, native extension, scorer, bridge, worker, or molecular modules.
"""


def render_no_execution_statement(report: dict[str, Any]) -> str:
    return f"""# Wave 19 Agent B — no-execution statement

This Wave 19 deliverable is a **static, read-only audit**. No real SF-1C
scorer, native extension (`betelgeuze_engine_v2_native`), CASF input, docking
run, molecular payload, worker execution, or real evaluator call was executed
to produce it. No stored molecular output was re-consumed as a new run.

The audit only read repository source/evidence/manifest files and parsed Python
syntax with `ast` (no application imports). Source hashes were checked with
SHA-256. `runtime-readiness.json` records `evaluator_cumulative_calls=104`;
SF-1C execution authorization remains absent and no new request package was
generated.

Schema: `{report['schema']}`. Baseline manifest checked:
`{report['baseline']['manifest_path']}` ({report['baseline']['matched']}/
{report['baseline']['entries']} matched, all_match
`{str(report['baseline']['all_match']).lower()}`).
"""


def write_evidence(root: Path, report: dict[str, Any]) -> None:
    evidence = root / EVIDENCE_DIR
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "runtime-readiness.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (evidence / "identity-matrix.tsv").write_text(
        render_identity_matrix(report), encoding="utf-8"
    )
    (evidence / "README.md").write_text(
        render_readme(report), encoding="utf-8"
    )
    (evidence / "no-execution-statement.md").write_text(
        render_no_execution_statement(report), encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--write",
        action="store_true",
        help="write evidence files under the Wave19 Agent B evidence directory",
    )
    group.add_argument(
        "--check",
        action="store_true",
        help="check committed evidence matches a fresh static build (default)",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    report = build_report(root)
    if args.write:
        write_evidence(root, report)
        print(f"wrote {EVIDENCE_DIR} artifacts; rows={len(report['rows'])}")
        return 0

    expected_json = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    expected_matrix = render_identity_matrix(report)
    evidence = root / EVIDENCE_DIR
    checks = [
        ("runtime-readiness.json", expected_json),
        ("identity-matrix.tsv", expected_matrix),
    ]
    failures: list[str] = []
    for filename, expected in checks:
        path = evidence / filename
        if not path.is_file():
            failures.append(f"missing {path}")
        elif path.read_text(encoding="utf-8") != expected:
            failures.append(f"stale {path}; run --write")
    if failures:
        for failure in failures:
            print(failure, file=sys.stderr)
        return 1
    print(
        f"wave19 runtime-readiness evidence is reproducible: rows={len(report['rows'])}, "
        f"baseline_all_match={report['baseline']['all_match']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
