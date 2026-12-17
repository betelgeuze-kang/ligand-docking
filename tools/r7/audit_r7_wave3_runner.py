#!/usr/bin/env python3
"""Independent audit of a serialized Agent B Wave 3 scoring-run report.

The report is a JSON ``ScoringRunResult.to_dict()`` payload.  This tool does
not import or run the scoring runner: it checks the serialized artifact only.
It verifies the run digest, scope authorization, per-candidate denominator,
score/status consistency, single-call ledger coverage, and the SF-1 prep-only
shape (no call entries, no real-scorer approval).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

WAVE3_RUNNER_AUDIT_CONTRACT = "r7-independent-wave3-runner/1.0.0"
RUN_REPORT_CONTRACT = "r7-sf-external-scoring-run-report/1.0.0"
SF0_SCOPE = "SF-0"
SF1_SCOPE = "SF-1"
RUN_SCOPES = frozenset({SF0_SCOPE, SF1_SCOPE})
ROW_STATUSES = frozenset({"PASS", "FAILED", "NOT_RUN"})
SCORE_STATUSES = frozenset({"SCORED", "SCORE_FAILED", "NOT_SCORED"})
STAGES = frozenset({"PREP", "SCORE", "PLAN", "DUPLICATE", "CAP"})
LEDGER_FINAL = frozenset({"SUCCEEDED", "FAILED", "CANCELLED"})
AUTH_BY_SCOPE = {
    SF0_SCOPE: "APPROVED_FOR_SYNTHETIC_MOCK_ONLY",
    SF1_SCOPE: "PREPARATION_ONLY",
}
REQUIRED_ROW_KEYS = (
    "run_id",
    "approval_digest_sha256",
    "target_id",
    "candidate_id",
    "source_kind",
    "source_receipt_sha256",
    "proposal_index",
    "candidate_identity_sha256",
    "context_fingerprint_sha256",
    "scorer_id",
    "scorer_version",
    "scorer_config_fingerprint_sha256",
    "backend_id",
    "proposal_fingerprint_sha256",
    "coordinate_evidence_sha256",
    "row_status",
    "score_status",
    "stage",
    "error_code",
    "error_message",
    "score",
    "score_binary64_hex",
    "call_ledger_id",
    "call_attempted",
    "call_plan_sha256",
    "scorer_receipt_sha256",
    "real_scorer_called",
)
REQUIRED_TOP_KEYS = (
    "contract",
    "scope",
    "run_id",
    "approval",
    "target_id",
    "context_fingerprint_sha256",
    "binding_sha256",
    "backend_id",
    "implementation_source_sha256",
    "scorer_config_fingerprint_sha256",
    "rows",
    "planned_requests",
    "call_entries",
    "summary",
    "authorization_status",
    "real_scorer_call_approved",
    "call_attempted_count",
    "real_scorer_call_count",
    "blocked_reason",
    "result_sha256",
)


class RunnerAuditError(ValueError):
    """The serialized report cannot be interpreted as a runner report."""


def _canonical_digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _is_hex64(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _score_hex(value: float) -> str:
    return struct.pack(">d", float(value)).hex()


def _violate(violations: list[dict[str, str]], code: str, detail: str) -> None:
    violations.append({"code": code, "detail": detail})


def audit_runner_report(report: Mapping[str, Any]) -> dict[str, Any]:
    """Audit one serialized ``ScoringRunResult`` payload."""
    if not isinstance(report, Mapping):
        raise RunnerAuditError("report must be a mapping")
    violations: list[dict[str, str]] = []
    missing = [key for key in REQUIRED_TOP_KEYS if key not in report]
    if missing:
        raise RunnerAuditError(
            "runner report is missing top-level key(s): " + ", ".join(missing)
        )
    if report.get("contract") != RUN_REPORT_CONTRACT:
        _violate(violations, "UNKNOWN_RUN_CONTRACT", "runner report contract is not known")
    scope = report.get("scope")
    if scope not in RUN_SCOPES:
        _violate(violations, "UNKNOWN_SCOPE", f"scope {scope!r} is not SF-0 or SF-1")
    if report.get("authorization_status") != AUTH_BY_SCOPE.get(scope):
        _violate(
            violations,
            "AUTHORIZATION_LABEL_MISMATCH",
            "authorization_status does not match the run scope",
        )
    if report.get("real_scorer_call_approved") is not False:
        _violate(
            violations,
            "REAL_SCORER_APPROVAL",
            "real_scorer_call_approved must be false",
        )
    if "blocked" not in str(report.get("blocked_reason", "")).lower():
        _violate(violations, "BLOCKED_REASON_MISSING", "blocked_reason is required")

    rows = report.get("rows")
    if not isinstance(rows, list) or not rows:
        raise RunnerAuditError("runner report must contain a non-empty rows list")
    if not all(isinstance(row, Mapping) for row in rows):
        raise RunnerAuditError("every runner row must be a mapping")
    planned = report.get("planned_requests")
    entries = report.get("call_entries")
    summary = report.get("summary")
    if not isinstance(planned, list) or not isinstance(entries, list):
        raise RunnerAuditError("planned_requests and call_entries must be lists")
    if not isinstance(summary, Mapping):
        raise RunnerAuditError("summary must be a mapping")

    expected_digest = report.get("result_sha256")
    unsigned = {key: value for key, value in report.items() if key != "result_sha256"}
    try:
        actual_digest = _canonical_digest(unsigned)
    except (TypeError, ValueError) as exc:
        raise RunnerAuditError(f"report is not canonical JSON: {exc}") from exc
    if expected_digest != actual_digest:
        _violate(violations, "RESULT_DIGEST_MISMATCH", "result_sha256 does not match payload")

    approval = report.get("approval")
    if not isinstance(approval, Mapping):
        raise RunnerAuditError("approval must be a mapping")
    approval_digest = approval.get("approval_digest_sha256")
    run_id = report.get("run_id")
    if not _is_hex64(approval_digest):
        _violate(violations, "APPROVAL_DIGEST_INVALID", "approval digest is malformed")
    elif run_id != f"run-{approval_digest[:24]}":
        _violate(violations, "RUN_ID_MISMATCH", "run_id is not derived from approval digest")
    if approval.get("scope") != scope:
        _violate(violations, "APPROVAL_SCOPE_MISMATCH", "approval scope differs from run scope")
    if approval.get("target_id") != report.get("target_id"):
        _violate(violations, "APPROVAL_TARGET_MISMATCH", "approval target differs from run target")
    if approval.get("context_fingerprint_sha256") != report.get(
        "context_fingerprint_sha256"
    ):
        _violate(violations, "APPROVAL_CONTEXT_MISMATCH", "approval context differs")
    if approval.get("binding_sha256") != report.get("binding_sha256"):
        _violate(violations, "APPROVAL_BINDING_MISMATCH", "approval binding differs")
    if approval.get("backend_id") != report.get("backend_id"):
        _violate(violations, "APPROVAL_BACKEND_MISMATCH", "approval backend differs")
    if approval.get("implementation_source_sha256") != report.get(
        "implementation_source_sha256"
    ):
        _violate(violations, "APPROVAL_SOURCE_MISMATCH", "approval source differs")
    if approval.get("scorer_config_fingerprint_sha256") != report.get(
        "scorer_config_fingerprint_sha256"
    ):
        _violate(violations, "APPROVAL_CONFIG_MISMATCH", "approval config differs")

    rows_by_ledger: dict[str, Mapping[str, Any]] = {}
    seen_candidates: set[str] = set()
    status_counts: Counter[str] = Counter()
    score_status_counts: Counter[str] = Counter()
    stage_counts: Counter[str] = Counter()
    attempted_rows = 0
    for index, row in enumerate(rows):
        missing_row = [key for key in REQUIRED_ROW_KEYS if key not in row]
        if missing_row:
            _violate(
                violations,
                "ROW_FIELDS_MISSING",
                f"row {index} missing {', '.join(missing_row)}",
            )
            continue
        candidate = row.get("candidate_id")
        if not isinstance(candidate, str) or not candidate:
            _violate(violations, "ROW_CANDIDATE_BLANK", f"row {index} has blank candidate_id")
        elif candidate in seen_candidates:
            _violate(violations, "DUPLICATE_CANDIDATE_ROW", f"duplicate row for {candidate}")
        else:
            seen_candidates.add(candidate)
        row_status = row.get("row_status")
        score_status = row.get("score_status")
        stage = row.get("stage")
        if row_status not in ROW_STATUSES:
            _violate(violations, "ROW_STATUS_UNKNOWN", f"row {index} status {row_status!r}")
        if score_status not in SCORE_STATUSES:
            _violate(
                violations, "SCORE_STATUS_UNKNOWN", f"row {index} score status {score_status!r}"
            )
        if stage not in STAGES:
            _violate(violations, "ROW_STAGE_UNKNOWN", f"row {index} stage {stage!r}")
        status_counts[str(row_status)] += 1
        score_status_counts[str(score_status)] += 1
        stage_counts[str(stage)] += 1
        if row.get("real_scorer_called") is not False:
            _violate(violations, "REAL_SCORER_CALLED", f"row {index} real_scorer_called is not false")
        if row.get("run_id") != run_id:
            _violate(violations, "ROW_RUN_ID_MISMATCH", f"row {index} run_id differs")
        if row.get("approval_digest_sha256") != approval_digest:
            _violate(violations, "ROW_APPROVAL_MISMATCH", f"row {index} approval digest differs")
        if row.get("target_id") != report.get("target_id"):
            _violate(violations, "ROW_TARGET_MISMATCH", f"row {index} target differs")
        if row.get("context_fingerprint_sha256") != report.get(
            "context_fingerprint_sha256"
        ):
            _violate(
                violations, "ROW_CONTEXT_MISMATCH", f"row {index} context fingerprint differs"
            )
        if row.get("backend_id") != report.get("backend_id"):
            _violate(violations, "ROW_BACKEND_MISMATCH", f"row {index} backend differs")
        if row.get("scorer_config_fingerprint_sha256") != report.get(
            "scorer_config_fingerprint_sha256"
        ):
            _violate(violations, "ROW_CONFIG_MISMATCH", f"row {index} config differs")
        if not isinstance(row.get("proposal_index"), int) or row.get("proposal_index") < 0:
            _violate(violations, "ROW_PROPOSAL_INDEX_INVALID", f"row {index} proposal index")
        for field in (
            "candidate_identity_sha256",
            "proposal_fingerprint_sha256",
            "coordinate_evidence_sha256",
            "approval_digest_sha256",
            "context_fingerprint_sha256",
        ):
            if not _is_hex64(row.get(field)):
                _violate(violations, "ROW_DIGEST_MALFORMED", f"row {index} {field}")

        score = row.get("score")
        score_text = row.get("score_binary64_hex")
        if score_status == "SCORED":
            if not isinstance(score, (int, float)) or isinstance(score, bool):
                _violate(violations, "SCORED_ROW_WITHOUT_SCORE", f"row {index} scored without score")
            elif score_text != _score_hex(score):
                _violate(violations, "SCORE_BITS_MISMATCH", f"row {index} score bits differ")
        else:
            if score is not None or score_text is not None:
                _violate(violations, "NON_SCORED_ROW_WITH_SCORE", f"row {index} carries a score")

        error_code = row.get("error_code")
        error_message = row.get("error_message")
        if row_status == "PASS":
            if score_status != "SCORED" or stage != "SCORE":
                _violate(violations, "PASS_ROW_INCONSISTENT", f"row {index} pass fields")
            if error_code is not None or error_message is not None:
                _violate(violations, "PASS_ROW_WITH_ERROR", f"row {index} pass carries error")
        elif row_status == "FAILED":
            if score_status == "SCORED":
                _violate(violations, "FAILED_ROW_SCORED", f"row {index} failed but scored")
            if not error_code or not error_message:
                _violate(violations, "FAILED_ROW_WITHOUT_ERROR", f"row {index} failed without error")
        elif row_status == "NOT_RUN":
            if score_status != "NOT_SCORED":
                _violate(violations, "NOT_RUN_ROW_INCONSISTENT", f"row {index} not-run fields")
            if stage != "PLAN" and error_code is None:
                _violate(
                    violations,
                    "NOT_RUN_ROW_WITHOUT_REASON",
                    f"row {index} not-run without an error code",
                )

        call_attempted = row.get("call_attempted")
        if not isinstance(call_attempted, bool):
            _violate(violations, "ROW_CALL_FLAG_INVALID", f"row {index} call_attempted")
        if call_attempted:
            attempted_rows += 1
            ledger_id = row.get("call_ledger_id")
            if not isinstance(ledger_id, str) or not ledger_id:
                _violate(violations, "CALL_ROW_WITHOUT_LEDGER", f"row {index} has no ledger id")
            elif ledger_id in rows_by_ledger:
                _violate(violations, "DUPLICATE_LEDGER_ROW", f"row {index} reuses ledger {ledger_id}")
            else:
                rows_by_ledger[ledger_id] = row
            if row.get("scorer_receipt_sha256") is not None and not _is_hex64(
                row.get("scorer_receipt_sha256")
            ):
                _violate(violations, "ROW_RECEIPT_MALFORMED", f"row {index} receipt digest")
        elif row.get("call_ledger_id") is not None:
            _violate(violations, "UNATTEMPTED_ROW_WITH_LEDGER", f"row {index} carries ledger id")

    entry_by_id: dict[str, Mapping[str, Any]] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            _violate(violations, "LEDGER_ENTRY_NOT_OBJECT", f"entry {index} is not a mapping")
            continue
        ledger_id = entry.get("ledger_id")
        if not isinstance(ledger_id, str) or not ledger_id:
            _violate(violations, "LEDGER_ID_BLANK", f"entry {index} has no ledger_id")
            continue
        if ledger_id in entry_by_id:
            _violate(violations, "LEDGER_ID_DUPLICATE", f"duplicate ledger id {ledger_id}")
        entry_by_id[ledger_id] = entry
        if entry.get("status") not in LEDGER_FINAL:
            _violate(violations, "LEDGER_NOT_FINAL", f"entry {index} status is not final")
        if entry.get("real_scorer_called") is not False:
            _violate(violations, "LEDGER_REAL_SCORER", f"entry {index} real_scorer_called")
        if entry.get("approval_digest_sha256") != approval_digest:
            _violate(violations, "LEDGER_APPROVAL_MISMATCH", f"entry {index} approval differs")
        if entry.get("run_id") != run_id:
            _violate(violations, "LEDGER_RUN_MISMATCH", f"entry {index} run differs")
    for ledger_id, row in rows_by_ledger.items():
        entry = entry_by_id.get(ledger_id)
        if entry is None:
            _violate(violations, "CALL_ROW_LEDGER_MISSING", f"no ledger entry for {ledger_id}")
            continue
        if entry.get("candidate_id") != row.get("candidate_id"):
            _violate(violations, "LEDGER_CANDIDATE_MISMATCH", f"ledger {ledger_id} candidate differs")
        if entry.get("proposal_fingerprint_sha256") != row.get(
            "proposal_fingerprint_sha256"
        ):
            _violate(violations, "LEDGER_PROPOSAL_MISMATCH", f"ledger {ledger_id} proposal differs")
    for ledger_id in entry_by_id:
        if ledger_id not in rows_by_ledger:
            _violate(violations, "LEDGER_ORPHAN", f"ledger entry {ledger_id} has no call row")

    row_count = len(rows)
    if report.get("call_attempted_count") != attempted_rows:
        _violate(violations, "CALL_ATTEMPTED_COUNT_MISMATCH", "call_attempted_count differs from rows")
    if report.get("real_scorer_call_count") != 0:
        _violate(violations, "REAL_SCORER_COUNT_NONZERO", "real_scorer_call_count must be zero")

    def _row_count(predicate) -> int:
        return sum(1 for row in rows if predicate(row))

    derived_summary = {
        "requested": row_count,
        "pass": _row_count(lambda row: row.get("row_status") == "PASS"),
        "failed": _row_count(lambda row: row.get("row_status") == "FAILED"),
        "not_run": _row_count(lambda row: row.get("row_status") == "NOT_RUN"),
        "scored": _row_count(lambda row: row.get("score_status") == "SCORED"),
        "score_failed": _row_count(lambda row: row.get("score_status") == "SCORE_FAILED"),
        "not_scored": _row_count(lambda row: row.get("score_status") == "NOT_SCORED"),
        "planned": _row_count(lambda row: row.get("stage") == "PLAN"),
        "duplicate": _row_count(lambda row: row.get("stage") == "DUPLICATE"),
        "cap_not_run": _row_count(lambda row: row.get("stage") == "CAP"),
        "prep_failed": _row_count(
            lambda row: row.get("stage") == "PREP" and row.get("row_status") == "FAILED"
        ),
        "call_attempted": attempted_rows,
        "real_scorer_called": 0,
    }
    for key, expected in derived_summary.items():
        if summary.get(key) != expected:
            _violate(
                violations,
                "SUMMARY_COUNT_MISMATCH",
                f"summary {key}={summary.get(key)!r} expected {expected!r}",
            )
    if summary.get("denominator_preserved") is not True:
        _violate(violations, "DENOMINATOR_NOT_PRESERVED", "summary denominator_preserved")
    if (
        derived_summary["pass"] + derived_summary["failed"] + derived_summary["not_run"]
        != row_count
    ):
        _violate(violations, "ROW_STATUS_DENOMINATOR", "row status counts do not sum to rows")
    if (
        derived_summary["scored"]
        + derived_summary["score_failed"]
        + derived_summary["not_scored"]
        != row_count
    ):
        _violate(violations, "SCORE_DENOMINATOR", "score status counts do not sum to rows")

    if scope == SF0_SCOPE:
        if planned:
            _violate(violations, "SF0_HAS_PLANNED_REQUESTS", "SF-0 cannot carry planned requests")
        if len(entries) != attempted_rows:
            _violate(violations, "SF0_LEDGER_COUNT_MISMATCH", "ledger entries do not cover attempted rows")
    elif scope == SF1_SCOPE:
        if entries:
            _violate(violations, "SF1_HAS_CALL_ENTRIES", "SF-1 must not carry call entries")
        plan_rows = [row for row in rows if row.get("stage") == "PLAN"]
        if len(planned) != len(plan_rows):
            _violate(violations, "SF1_PLAN_COUNT_MISMATCH", "planned requests do not cover PLAN rows")
        request_by_candidate = {
            request.get("candidate_id"): request
            for request in planned
            if isinstance(request, Mapping)
        }
        for index, request in enumerate(planned):
            if not isinstance(request, Mapping):
                _violate(violations, "SF1_REQUEST_NOT_OBJECT", f"request {index}")
                continue
            if request.get("authorization_status") != "NOT_APPROVED_FOR_REAL_CALL":
                _violate(violations, "SF1_AUTHORIZATION_MISMATCH", f"request {index} authorization")
            if request.get("real_scorer_call_approved") is not False:
                _violate(violations, "SF1_REAL_APPROVAL", f"request {index} real approval")
            if request.get("call_attempted") is not False:
                _violate(violations, "SF1_CALL_ATTEMPTED", f"request {index} call flag")
            if request.get("real_scorer_called") is not False:
                _violate(violations, "SF1_REAL_CALLED", f"request {index} real call flag")
            if not _is_hex64(request.get("request_sha256")):
                _violate(violations, "SF1_REQUEST_DIGEST", f"request {index} request_sha256")
        for row in plan_rows:
            request = request_by_candidate.get(row.get("candidate_id"))
            if request is None:
                _violate(
                    violations,
                    "SF1_PLAN_ROW_NO_REQUEST",
                    f"PLAN row {row.get('candidate_id')} has no planned request",
                )
                continue
            if request.get("proposal_fingerprint_sha256") != row.get(
                "proposal_fingerprint_sha256"
            ):
                _violate(
                    violations,
                    "SF1_REQUEST_PROPOSAL_MISMATCH",
                    f"request {row.get('candidate_id')} proposal differs",
                )
            if request.get("call_plan_sha256") != row.get("call_plan_sha256"):
                _violate(
                    violations,
                    "SF1_CALL_PLAN_MISMATCH",
                    f"request {row.get('candidate_id')} call plan differs",
                )

    audit_ok = not violations
    return {
        "contract": WAVE3_RUNNER_AUDIT_CONTRACT,
        "report_contract": report.get("contract"),
        "scope": scope,
        "audit_ok": audit_ok,
        "status": "PASS" if audit_ok else "VIOLATIONS",
        "row_count": row_count,
        "attempted_rows": attempted_rows,
        "ledger_entry_count": len(entries),
        "planned_request_count": len(planned),
        "status_counts": dict(sorted(status_counts.items())),
        "score_status_counts": dict(sorted(score_status_counts.items())),
        "stage_counts": dict(sorted(stage_counts.items())),
        "derived_summary": derived_summary,
        "violation_count": len(violations),
        "violations": violations,
        "source_sha256": actual_digest,
    }


def audit_file(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        report = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RunnerAuditError(f"cannot read runner report {source}: {exc}") from exc
    result = audit_runner_report(report)
    result["source"] = str(source)
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", required=True, help="ScoringRunResult JSON payload")
    parser.add_argument("--json-out", help="write the audit report as JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        report = audit_file(args.report)
    except RunnerAuditError as exc:
        print(f"wave3 runner audit failed: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2, sort_keys=True)
    if args.json_out:
        target = Path(args.json_out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if report["audit_ok"] else 1


if __name__ == "__main__":  # pragma: no cover - CLI
    raise SystemExit(main())
