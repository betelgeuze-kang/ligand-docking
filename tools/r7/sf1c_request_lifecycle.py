#!/usr/bin/env python3
"""Wave 18 SF-1C request lifecycle and approval-separation contract.

The Wave 17 dependency audit made request generation depend on an explicit
SF-1C execution approval (C7), while a new request is what the user must
review before deciding whether to approve.  This module removes that logical
cycle and defines the ordered lifecycle explicitly:

    DRAFT_BLOCKED -> READY_FOR_APPROVAL -> APPROVED -> CONSUMED
                                                        -> COMPLETED
                                                        -> REVIEW_REQUIRED

The tool is read-only.  It reads the frozen Wave 17 dependency report, maps
its non-approval generation conditions to a new non-circular gate, and records
the approval requirements and transition evidence separately.  It never
creates a request package, invokes a scorer/worker, or edits any prior wave's
evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[2]
DEPENDENCY_REPORT_REL = Path("r7-evidence/r7-sf1c-wave17-request-dependencies/dependency-report.json")
DEFAULT_OUT_REL = Path("r7-evidence/r7-sf1c-wave18-request-lifecycle")

SCHEMA = "r7-sf1c-request-lifecycle/1.0.0"

STATUSES: tuple[str, ...] = (
    "DRAFT_BLOCKED",
    "READY_FOR_APPROVAL",
    "APPROVED",
    "CONSUMED",
    "COMPLETED",
    "REVIEW_REQUIRED",
)

# Generation conditions may depend on software/evidence readiness, never on the
# user's later execution approval.  C7 and C8 from the Wave 17 audit are
# deliberately excluded below and reclassified in CIRCULAR_CONDITION_FIX.
GENERATION_CONDITION_MAP: dict[str, str] = {
    "G1_FROZEN_WAVE14_REQUEST_PRESERVED": "C1_FROZEN_WAVE14_REQUEST_PRESERVED",
    "G2_FROZEN_WAVE14_REQUEST_STALE_NOT_EXECUTABLE": "C2_FROZEN_WAVE14_REQUEST_MARKED_STALE_NOT_EXECUTABLE",
    "G3_EXECUTION_CONTROL_CONTRACT_FINALIZED": "C3_WAVE17_PRODUCTION_STORE_KIND_CORRECTION_FINALIZED",
    "G4_DATA_CONTRACT_CLASSIFICATION_COMPLETE": "C4_DATA_CONTRACT_CLASSIFICATION_COMPLETE",
    "G5_SOFTWARE_IMPLEMENTABLE_DATA_BLOCKERS_CLOSED": "C5_ALL_SOFTWARE_IMPLEMENTABLE_BLOCKERS_CLOSED",
    "G6_REQUIRED_AUTHORITY_AND_RUNTIME_INPUTS_PRESENT": "C6_EXTERNAL_AUTHORITY_ARTIFACTS_PRESENT",
}

REMOVED_CIRCULAR_CONDITION_IDS: tuple[str, ...] = (
    "C7_EXPLICIT_SF1C_EXECUTION_APPROVAL_PRESENT",
    "C8_NEW_REQUEST_GENERATOR_BINDS_LIVE_CONTRACTS_AND_PINS",
)

CIRCULAR_CONDITION_FIX: dict[str, Any] = {
    "problem": (
        "Wave 17 required C7 (explicit SF-1C execution approval) before C8 "
        "allowed generation of the new request that the user is supposed to "
        "review before approving."
    ),
    "removed_generation_condition_ids": list(REMOVED_CIRCULAR_CONDITION_IDS),
    "reclassified_conditions": {
        "C7_EXPLICIT_SF1C_EXECUTION_APPROVAL_PRESENT": (
            "A1_EXPLICIT_USER_APPROVAL_PRESENT: now an approval-phase condition, "
            "evaluated only after a request exists and has passed review."
        ),
        "C8_NEW_REQUEST_GENERATOR_BINDS_LIVE_CONTRACTS_AND_PINS": (
            "Generation outcome property: a generated request must bind live "
            "contract IDs and pins and enter READY_FOR_APPROVAL; it is not a "
            "precondition that must hold before generating the request."
        ),
    },
    "execution_approval_required_to_generate": False,
    "execution_approval_required_to_approve": True,
    "generation_before_user_approval_allowed": True,
    "ordering": [
        "software contract and required input/runtime evidence",
        "generate new versioned request package",
        "static preflight and independent review",
        "explicit user approval",
        "single-use execution authorization",
        "execution",
    ],
}

APPROVAL_CONDITIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "A1_EXPLICIT_USER_APPROVAL_PRESENT",
        "description": "Explicit user SF-1C execution approval must exist and must not be inferred by the generator.",
    },
    {
        "id": "A2_APPROVAL_BINDS_REQUEST_PACKAGE_DIGEST_AND_COMMAND",
        "description": "Approval must bind the exact request-package digest and exact execution command digest.",
    },
    {
        "id": "A3_APPROVAL_BINDS_LEDGER_ROOT_AND_PRODUCTION_STORE_IDENTITY",
        "description": "Approval must bind one ledger root and the production approval-binding-store identity.",
    },
    {
        "id": "A4_APPROVAL_BINDS_EVALUATOR_BUDGET_AND_CANDIDATE_SCOPE",
        "description": "Approval must bind evaluator budget and the approved candidate scope (1gpk: 159, 182, 194, 231; max 4 calls).",
    },
    {
        "id": "A5_STATIC_PREFLIGHT_AND_INDEPENDENT_REVIEW_PASSED",
        "description": "A request may be approved only after static preflight and independent review are recorded as passed.",
    },
)

GENERATOR_CONTRACT = "r7-sf1c-new-request-generator-contract/1.0.0"

GENERATOR_DESIGN: dict[str, Any] = {
    "contract": GENERATOR_CONTRACT,
    "implemented": False,
    "implementation_status": "DESIGN_ONLY_UNTIL_GENERATION_CONDITIONS_MET",
    "output_status": "READY_FOR_APPROVAL",
    "cannot_output_statuses": ["APPROVED", "CONSUMED", "COMPLETED", "REVIEW_REQUIRED"],
    "required_inputs": [
        "live contract IDs imported from their single source of truth",
        "current source-file pins for the request execution closure",
        "reviewed runtime, scorer, pocket, selection and SF-1A/SF-1B artifact pins",
        "planned execution command, ledger root, production binding-store identity and evaluator budget",
        "request-package digest computed before approval",
    ],
    "must_bind": [
        "request_package_sha256",
        "command_sha256",
        "ledger_root_sha256",
        "approval_binding_store_sha256",
        "production store kind",
        "evaluator budget and candidate scope",
    ],
    "forbidden_behaviors": [
        "issuing APPROVED status or an approval token",
        "executing a scorer, worker, native engine, CASF loader or docking run",
        "overwriting or rebinding the frozen Wave 14 request package",
        "inventing authority values or treating synthetic values as real observations",
        "requiring explicit user execution approval before writing READY_FOR_APPROVAL",
    ],
    "preconditions": [
        "all generation conditions are met",
        "Wave 14 request remains byte-for-byte frozen",
        "source/runtime/artifact pins are live and verified",
    ],
    "review_flow": [
        "generate versioned request package with status READY_FOR_APPROVAL",
        "run static preflight and independent review",
        "obtain explicit user execution approval",
        "issue single-use execution authorization",
        "execute and transition APPROVED -> CONSUMED -> COMPLETED or REVIEW_REQUIRED",
    ],
}

TRANSITIONS: dict[str, tuple[str, ...]] = {
    "DRAFT_BLOCKED": ("READY_FOR_APPROVAL",),
    "READY_FOR_APPROVAL": ("APPROVED",),
    "APPROVED": ("CONSUMED",),
    "CONSUMED": ("COMPLETED", "REVIEW_REQUIRED"),
    "COMPLETED": (),
    "REVIEW_REQUIRED": (),
}

TRANSITION_REQUIREMENTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("DRAFT_BLOCKED", "READY_FOR_APPROVAL"): (
        "generation_conditions_met",
        "request_package_created",
    ),
    ("READY_FOR_APPROVAL", "APPROVED"): (
        "explicit_user_approval_present",
        "approval_binds_request_package_digest",
        "approval_binds_command",
        "approval_binds_ledger_root",
        "approval_binds_production_store_identity",
        "approval_binds_evaluator_budget",
        "static_preflight_passed",
        "independent_review_passed",
    ),
    ("APPROVED", "CONSUMED"): (
        "single_use_claim_issued",
    ),
    ("CONSUMED", "COMPLETED"): (
        "scorer_result_verified",
        "result_digest_preserved",
    ),
    ("CONSUMED", "REVIEW_REQUIRED"): (
        "review_evidence_preserved",
    ),
}

TRANSITION_NOTES: dict[tuple[str, str], str] = {
    ("DRAFT_BLOCKED", "READY_FOR_APPROVAL"): (
        "Requires the generation prerequisites and an actual request package. "
        "Static preflight and independent review are approval-phase conditions "
        "(A5), evaluated before APPROVED; it must not require user execution "
        "approval."
    ),
    ("READY_FOR_APPROVAL", "APPROVED"): (
        "Only an explicit user approval bound to the request, command, ledger "
        "root, production store identity, and budget can enter this state."
    ),
    ("APPROVED", "CONSUMED"): (
        "A single-use claim consumes the approval exactly once; no later "
        "transition may return to APPROVED."
    ),
    ("CONSUMED", "COMPLETED"): (
        "A verified result with preserved digest may complete the run."
    ),
    ("CONSUMED", "REVIEW_REQUIRED"): (
        "Verification failure or counter uncertainty preserves separate review "
        "evidence instead of publishing a normal result."
    ),
}


class LifecycleTransitionError(ValueError):
    """Raised when a lifecycle transition is forbidden or lacks evidence."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _condition_map(report: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    conditions = report.get("new_request_generation", {}).get("conditions", [])
    out: dict[str, dict[str, Any]] = {}
    for item in conditions:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            out[item["id"]] = item
    return out


def _mapped_generation_conditions(
    dependency_conditions: Mapping[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    missing = [
        source_id
        for source_id in GENERATION_CONDITION_MAP.values()
        if source_id not in dependency_conditions
    ]
    if missing:
        raise ValueError(f"Wave 17 dependency report is missing generation conditions: {missing}")

    for removed_id in REMOVED_CIRCULAR_CONDITION_IDS:
        if removed_id not in dependency_conditions:
            raise ValueError(f"Wave 17 dependency report is missing reclassified condition: {removed_id}")

    rows: list[dict[str, Any]] = []
    for gate_id, source_id in GENERATION_CONDITION_MAP.items():
        source = dependency_conditions[source_id]
        rows.append(
            {
                "id": gate_id,
                "source_condition_id": source_id,
                "met": bool(source.get("met", False)),
                "status": str(source.get("status", "UNKNOWN")),
                "description": str(source.get("description", "")),
                "evidence": str(source.get("evidence", "")),
            }
        )
    return rows


def _approval_conditions(request_package_exists: bool) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in APPROVAL_CONDITIONS:
        rows.append(
            {
                **item,
                "met": False,
                "status": "NOT_EVALUATED_NO_REQUEST" if not request_package_exists else "UNMET",
                "evidence": (
                    "no new request package exists; approval phase has not started"
                    if not request_package_exists
                    else "approval evidence has not been supplied"
                ),
            }
        )
    return rows


def validate_transition(
    current: str,
    target: str,
    evidence: Mapping[str, bool] | None = None,
) -> dict[str, Any]:
    """Validate one fail-closed lifecycle transition.

    Evidence values must be exactly True; missing or truthy non-boolean values
    do not unlock a transition.
    """
    if current not in STATUSES:
        raise LifecycleTransitionError(f"unknown current lifecycle status: {current!r}")
    if target not in STATUSES:
        raise LifecycleTransitionError(f"unknown target lifecycle status: {target!r}")
    allowed = TRANSITIONS[current]
    if target not in allowed:
        raise LifecycleTransitionError(
            f"forbidden transition: {current} -> {target}; allowed={list(allowed)}"
        )

    required = TRANSITION_REQUIREMENTS[(current, target)]
    supplied = evidence or {}
    missing = [key for key in required if supplied.get(key) is not True]
    if missing:
        raise LifecycleTransitionError(
            f"transition {current} -> {target} missing required evidence: {missing}"
        )
    return {
        "from": current,
        "to": target,
        "required_evidence": list(required),
        "note": TRANSITION_NOTES[(current, target)],
    }


def validate_generator_output_status(status: str) -> None:
    """A generated request may only enter READY_FOR_APPROVAL, never APPROVED."""
    if status != "READY_FOR_APPROVAL":
        raise LifecycleTransitionError(
            "request generator output status must be READY_FOR_APPROVAL; "
            f"got {status!r}"
        )


def build_lifecycle_report(
    dependency_report_path: Path | None = None,
) -> dict[str, Any]:
    path = dependency_report_path or (ROOT / DEPENDENCY_REPORT_REL)
    dependency = _read_json(path)
    if not str(dependency.get("schema", "")).startswith(
        "r7-sf1c-wave17-request-dependency-audit/"
    ):
        raise ValueError(f"unexpected dependency report schema: {dependency.get('schema')!r}")

    dependency_conditions = _condition_map(dependency)
    generation_conditions = _mapped_generation_conditions(dependency_conditions)
    generation_ids = {item["id"] for item in generation_conditions}

    # Fail closed if the source report ever reintroduces an approval condition
    # into the generation gate through the mapping.
    for gate_id, source_id in GENERATION_CONDITION_MAP.items():
        if gate_id not in generation_ids:
            raise ValueError(f"missing mapped generation condition: {gate_id}")
        if source_id in REMOVED_CIRCULAR_CONDITION_IDS:
            raise ValueError(
                f"circular condition leaked into generation gate: {gate_id} <- {source_id}"
            )
        if source_id in GENERATION_CONDITION_MAP.values():
            continue

    generation_ready = all(item["met"] for item in generation_conditions)
    request_package_exists = False  # Wave 18 design only: no request is emitted.
    approval_conditions = _approval_conditions(request_package_exists)

    if generation_ready and request_package_exists:
        current_state = "READY_FOR_APPROVAL"
    else:
        current_state = "DRAFT_BLOCKED"

    bridge = dependency.get("data_contract_bridge", {})
    gates = {
        "wave18_request_lifecycle_design": "IN_PROGRESS",
        "sf1c_execution_approval": "NOT_AUTHORIZED",
        "sf1c_real_scoring": "NOT_AUTHORIZED",
        "sf1b_additional_reentry": "PROHIBITED",
        "r7_1c_docking": "HOLD",
        "r8_scoring": "HOLD",
        "production": "HOLD",
        "cumulative_evaluator_calls": 104,
    }

    transitions = [
        {
            "from": source,
            "to": target,
            "required_evidence": list(TRANSITION_REQUIREMENTS[(source, target)]),
            "note": TRANSITION_NOTES[(source, target)],
        }
        for source in STATUSES
        for target in TRANSITIONS[source]
    ]

    return {
        "schema": SCHEMA,
        "generated_by": "tools/r7/sf1c_request_lifecycle.py",
        "mode": "read-only static lifecycle contract; no molecular execution",
        "no_execution_statement": (
            "No scorer, worker, native engine, CASF evaluation, docking, or "
            "molecular computation was invoked. No new SF-1C request package "
            "was created and no Wave 14/15/16/17 evidence was modified."
        ),
        "inputs": {
            "wave17_dependency_report": {
                "path": str(DEPENDENCY_REPORT_REL),
                "sha256": _sha256(path),
                "schema": dependency.get("schema"),
            },
            "data_contract_bridge": {
                "remaining_blocker_count": bridge.get("remaining_blocker_count"),
                "remaining_gap_count": bridge.get("remaining_gap_count"),
                "remaining_ids": list(bridge.get("remaining_ids", [])),
            },
        },
        "lifecycle": {
            "states": list(STATUSES),
            "current_state": current_state,
            "request_package_created": request_package_exists,
            "execution_authorized": False,
            "approval_issued": False,
            "transitions": transitions,
            "single_use": {
                "approved_transitions_to": list(TRANSITIONS["APPROVED"]),
                "consumed_once": True,
                "terminal_states": ["COMPLETED", "REVIEW_REQUIRED"],
            },
        },
        "circularity_fix": CIRCULAR_CONDITION_FIX,
        "generator_design": GENERATOR_DESIGN,
        "generation": {
            "ready_to_generate": generation_ready,
            "request_package_created": request_package_exists,
            "generation_requires_user_execution_approval": False,
            "conditions": generation_conditions,
            "unmet_condition_ids": [
                item["id"] for item in generation_conditions if not item["met"]
            ],
            "next_action": (
                "Close the remaining generation conditions and implement a "
                "versioned generator that emits READY_FOR_APPROVAL; do not "
                "create or execute a new request while DRAFT_BLOCKED."
            ),
        },
        "approval": {
            "evaluated": False,
            "conditions": approval_conditions,
            "approval_required_before_generation": False,
            "approval_required_before_execution": True,
        },
        "gates": gates,
    }


def _write_tsv(path: Path, columns: list[str], rows: list[list[Any]]) -> None:
    lines = ["\t".join(columns)]
    lines.extend(
        "\t".join("" if cell is None else str(cell) for cell in row) for row in rows
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_evidence(report: dict[str, Any], out_dir: Path | None = None) -> dict[str, Any]:
    out = out_dir or (ROOT / DEFAULT_OUT_REL)
    if not out.is_absolute():
        out = ROOT / out
    out.mkdir(parents=True, exist_ok=True)

    report_path = out / "lifecycle-report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_tsv(
        out / "generation-conditions.tsv",
        ["id", "source_condition_id", "met", "status", "description", "evidence"],
        [
            [
                item["id"],
                item["source_condition_id"],
                item["met"],
                item["status"],
                item["description"],
                item["evidence"],
            ]
            for item in report["generation"]["conditions"]
        ],
    )
    _write_tsv(
        out / "approval-conditions.tsv",
        ["id", "met", "status", "description", "evidence"],
        [
            [
                item["id"],
                item["met"],
                item["status"],
                item["description"],
                item["evidence"],
            ]
            for item in report["approval"]["conditions"]
        ],
    )
    _write_tsv(
        out / "transition-matrix.tsv",
        ["from", "to", "required_evidence", "note"],
        [
            [
                item["from"],
                item["to"],
                ",".join(item["required_evidence"]),
                item["note"],
            ]
            for item in report["lifecycle"]["transitions"]
        ],
    )
    (out / "no-execution-statement.md").write_text(
        "# Wave 18 SF-1C request lifecycle — no-execution statement\n\n"
        "No scorer, worker, native engine, CASF evaluation, docking, or molecular "
        "computation was invoked.\n\n"
        "This tool only read the frozen Wave 17 dependency report and emitted a "
        "read-only lifecycle contract. It did not create a new SF-1C request "
        "package, did not modify any Wave 14–17 evidence, and did not consume any "
        "approval. Cumulative evaluator calls remain 104. SF-1C real scoring "
        "remains NOT_AUTHORIZED.\n",
        encoding="utf-8",
    )

    files = sorted(
        path
        for path in out.iterdir()
        if path.is_file() and path.name != "FILE-SHA.tsv"
    )
    manifest = ["sha256\tbytes\tpath"]
    for path in files:
        try:
            shown_path = path.relative_to(ROOT)
        except ValueError:
            shown_path = path
        manifest.append(
            f"{_sha256(path)}\t{path.stat().st_size}\t{shown_path}"
        )
    manifest_path = out / "FILE-SHA.tsv"
    manifest_path.write_text("\n".join(manifest) + "\n", encoding="utf-8")
    return {"out_dir": str(out), "file_manifest_sha256": _sha256(manifest_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dependency-report", type=Path, default=None)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--write-evidence", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=None)
    args = parser.parse_args(argv)

    report = build_lifecycle_report(args.dependency_report)
    if args.summary:
        print(
            json.dumps(
                {
                    "schema": report["schema"],
                    "current_state": report["lifecycle"]["current_state"],
                    "generation_ready": report["generation"]["ready_to_generate"],
                    "unmet_generation_conditions": report["generation"][
                        "unmet_condition_ids"
                    ],
                    "generation_requires_user_execution_approval": report[
                        "generation"
                    ]["generation_requires_user_execution_approval"],
                    "approval_evaluated": report["approval"]["evaluated"],
                    "request_package_created": report["lifecycle"][
                        "request_package_created"
                    ],
                    "execution_authorized": report["lifecycle"]["execution_authorized"],
                    "gates": report["gates"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    if args.write_evidence:
        out = write_evidence(report, args.out_dir)
        if not args.summary:
            print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
