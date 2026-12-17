"""Read-only revalidation of the frozen Wave 14 SF-1C request package.

This tool never constructs a request, calls a scorer/worker, or edits Wave 14
evidence. It re-hashes the frozen package, compares its source pins with the
current worktree, and joins the frozen Wave 14 blockers with Wave 15 control
evidence. Output records that the Wave 14 request is stale and non-executable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_REL = Path("r7-evidence/r7-sf1c-wave14-request")
AUDIT_REL = Path("r7-evidence/r7-wave15-agent-a-data-contract/audit-report.json")
C_REPORT_REL = Path("r7-evidence/r7-wave15-agent-c-independent-qa/verification-report.json")
C_TESTS_REL = Path("tests/unit/test_r7_wave15_independent_qa.py")
B_TESTS_REL = Path("tests/unit/test_r7_wave15_execution_controls.py")
MAIN_TEST_REL = Path("tests/unit/test_r7_wave15_main_integration.py")
SCHEMA = "r7-sf1c-wave15-request-revalidation/1.0.0"
OUTPUT_REL = Path("r7-evidence/r7-sf1c-wave15-request-revalidation")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _manifest(path: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        if not line.strip():
            continue
        digest, rel = line.split("\t", 1)
        rows.append({"path": rel, "sha256": digest})
    return rows


def _compare_pins(package_dir: Path) -> tuple[list[dict], list[dict], int]:
    source_pins = _read_json(package_dir / "source-pins.json")
    source_mismatches: list[dict] = []
    tool_mismatches: list[dict] = []
    for rel, record in sorted(source_pins.get("sources", {}).items()):
        path = ROOT / rel
        current = _sha256(path) if path.is_file() else None
        if current != record.get("sha256"):
            source_mismatches.append(
                {
                    "path": rel,
                    "approved_sha256": record.get("sha256"),
                    "current_sha256": current,
                }
            )
    for rel, record in sorted(source_pins.get("verification_tools", {}).items()):
        path = ROOT / rel
        current = _sha256(path) if path.is_file() else None
        if current != record.get("sha256"):
            tool_mismatches.append(
                {
                    "path": rel,
                    "approved_sha256": record.get("sha256"),
                    "current_sha256": current,
                }
            )
    return source_mismatches, tool_mismatches, len(source_pins.get("sources", {}))


def build_revalidation_report() -> dict[str, Any]:
    package_dir = ROOT / PACKAGE_REL
    request = _read_json(package_dir / "request-draft.json")
    manifest = _manifest(package_dir / "FILE-SHA.tsv")
    manifest_errors: list[str] = []
    for row in manifest:
        path = ROOT / row["path"]
        if not path.is_file():
            manifest_errors.append(f"missing: {row['path']}")
        elif _sha256(path) != row["sha256"]:
            manifest_errors.append(f"sha mismatch: {row['path']}")

    source_mismatches, tool_mismatches, source_count = _compare_pins(package_dir)
    audit = _read_json(ROOT / AUDIT_REL)
    c_report = _read_json(ROOT / C_REPORT_REL)
    classification = audit["classification"]
    findings = audit["findings"]

    c_defects = {item["id"]: item for item in c_report["resolved_wave14_defects"]}
    resolved_ids = set(c_defects)
    blockers = request["blockers"]
    resolved_defects: list[dict] = []
    for item in blockers:
        defect_id = item.get("id")
        if defect_id not in resolved_ids:
            continue
        evidence = c_defects[defect_id]
        resolved_defects.append(
            {
                "id": defect_id,
                "wave14_request_severity": item.get("severity"),
                "evidence_test": evidence.get("test"),
                "status": evidence.get("status"),
                "verified_by": str(C_REPORT_REL),
            }
        )
    remaining = [item for item in blockers if item.get("id") not in resolved_ids]
    data_remaining = set(classification["remaining"])
    remaining_gap_ids = [
        item["id"] for item in remaining if item["id"] in set(classification["remaining_gaps"])
    ]
    p0_7_test_file_sha = _sha256(ROOT / B_TESTS_REL)
    main_test_sha = _sha256(ROOT / MAIN_TEST_REL)
    resolved_ids_expected = {
        "SF1C-C1-COMMAND-UNBOUND",
        "SF1C-C2-LEDGER-UNBOUND",
        "SF1C-C3-PRECALL-NO-ROW",
        "SF1C-C3-CANCEL-MISCLASSIFIED",
        "SF1C-C3-RESOURCE-NO-RESULT",
        "SF1C-C4-NATIVE-COUNTER-UNCHECKED",
        "SF1C-C5-ORDER-UNCHECKED",
        "SF1C-C6-REQUEST-UNBOUND",
    }
    return {
        "schema": SCHEMA,
        "generated_by": "tools/r7/revalidate_sf1c_wave14_request.py",
        "mode": "read-only static revalidation; no molecular execution",
        "no_execution_statement": (
            "No scorer, worker, native engine, CASF evaluation, docking, or "
            "molecular computation was invoked. No Wave 14 evidence was written."
        ),
        "wave14_request_package": {
            "path": str(PACKAGE_REL),
            "status": "FROZEN_WAVE14_EVIDENCE_UNCHANGED",
            "file_manifest_entries": len(manifest),
            "file_manifest_matches": len(manifest) - len(manifest_errors),
            "file_manifest_errors": manifest_errors,
            "request_draft_sha256": _sha256(package_dir / "request-draft.json"),
            "declared_status": request.get("status"),
            "declared_executable": request.get("executable"),
            "declared_ready_for_approval": request.get("ready_for_approval"),
            "source_pin_count": source_count,
            "source_pin_mismatches": source_mismatches,
            "verification_tool_mismatches": tool_mismatches,
            "verifier_expected_exit": 1 if (source_mismatches or tool_mismatches) else 0,
            "verifier_failure_reason": (
                "current worktree source hashes differ from the frozen Wave 14 pins; "
                "the frozen package must not be executed"
                if (source_mismatches or tool_mismatches)
                else "no drift detected"
            ),
        },
        "wave15_control_revalidation": {
            "resolved_defects": resolved_defects,
            "resolved_defect_ids": sorted(resolved_ids),
            "expected_resolved_defect_ids": sorted(resolved_ids_expected),
            "all_eight_resolved": resolved_ids == resolved_ids_expected,
            "independent_qa_report": str(C_REPORT_REL),
            "independent_qa_status": c_report.get("status"),
            "independent_qa_test_summary": c_report.get("test_summary"),
            "p0_7_runtime_identity_policy": {
                "status": "FIXED_SYNTHETIC_VERIFIED_PENDING_FINAL_REVIEW",
                "test_file": str(B_TESTS_REL),
                "test_file_sha256": p0_7_test_file_sha,
                "reference": "r7-evidence/r7-wave15-agent-b-execution-control/README.md",
            },
            "main_integration_test": {
                "test_file": str(MAIN_TEST_REL),
                "test_file_sha256": main_test_sha,
                "purpose": "same approval across unrelated ledger parents rejected",
            },
        },
        "remaining": {
            "request_blocker_rows": len(remaining),
            "request_blocker_ids": [item["id"] for item in remaining],
            "data_contract_remaining_ids": classification["remaining"],
            "data_contract_remaining_blockers": classification["remaining_blockers"],
            "data_contract_remaining_gaps": classification["remaining_gaps"],
            "remaining_gap_rows_in_request": remaining_gap_ids,
            "synthetic_only_rows_materialized": classification["product_value_materialized_rows"],
            "scientifically_validated_rows": classification["scientifically_validated_rows"],
            "data_contract_total_findings": findings.get("total_findings"),
            "data_contract_preserved_resolved_count": findings.get(
                "resolved_count_total_preserved_from_wave14"
            ),
        },
        "gates": {
            "sf1c_execution_controls": "SYNTHETIC_VERIFIED_PENDING_FINAL_REVIEW",
            "sf1c_execution_request": "WAVE14_DRAFT_STALE_REVALIDATED",
            "sf1c_real_scoring": "NOT_AUTHORIZED",
            "production": "HOLD",
            "cumulative_evaluator_calls": 104,
        },
        "authorization": {
            "granted": False,
            "explicit_user_approval": None,
        },
        "executable": False,
        "ready_for_approval": False,
        "status": "WAVE14_REQUEST_STALE_REVALIDATED",
        "next_action": (
            "Do not execute the frozen Wave 14 request. Build a new SF-1C request "
            "only after the remaining data-contract blockers and real product "
            "bindings are resolved and separately approved."
        ),
        "source_snapshot": {
            rel: _sha256(ROOT / rel)
            for rel in (
                "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
                "betelgeuze_engine_v2/docking/external_scoring_runner.py",
                "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py",
                "betelgeuze_engine_v2/docking/r7_sf1b_sf1c_product_bridge.py",
                "docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md",
            )
        },
    }


def _readme(report: dict[str, Any], report_sha: str) -> str:
    pkg = report["wave14_request_package"]
    controls = report["wave15_control_revalidation"]
    remaining = report["remaining"]
    lines = [
        "# Wave 15 SF-1C request revalidation",
        "",
        "Status: **WAVE14_REQUEST_STALE_REVALIDATED**",
        "",
        "This is a read-only revalidation of the frozen Wave 14 request package.",
        "No Wave 14 evidence was modified and no execution was authorized.",
        "",
        "## Frozen Wave 14 package",
        "",
        f"- Manifest: {pkg['file_manifest_matches']}/{pkg['file_manifest_entries']} files match.",
        f"- request-draft.json SHA-256: `{pkg['request_draft_sha256']}`",
        f"- Source pins: {len(pkg['source_pin_mismatches'])}/{pkg['source_pin_count']} drifted from the frozen pins.",
        f"- Verification-tool pins: {len(pkg['verification_tool_mismatches'])} drifted.",
        f"- Revalidation verifier expected exit: `{pkg['verifier_expected_exit']}`.",
        "",
    ]
    for item in pkg["source_pin_mismatches"]:
        lines.append(
            f"  - {item['path']}: frozen `{item['approved_sha256']}` -> current `{item['current_sha256']}`"
        )
    lines += [
        "",
        "The frozen package is therefore retained unchanged but marked stale and",
        "non-executable. Its embedded source pins cannot validate the current",
        "Wave 15 worktree.",
        "",
        "## Resolved Wave 15 controls",
        "",
        f"- Resolved Wave 14 execution-control defects: {len(controls['resolved_defect_ids'])}/8.",
        "- Independent QA status: `" + str(controls["independent_qa_status"]) + "`.",
        "- P0-7 runtime-identity policy: `"
        + controls["p0_7_runtime_identity_policy"]["status"]
        + "`.",
        "- MAIN cross-parent ledger binding test file SHA-256: `"
        + controls["main_integration_test"]["test_file_sha256"]
        + "`.",
        "",
        "The resolved control defects are synthetic-verified. They do not close",
        "the remaining product data-contract blockers or authorize real scoring.",
        "",
        "## Remaining blockers",
        "",
        f"- Wave 14 request blocker rows remaining: {remaining['request_blocker_rows']}.",
        "- Data-contract audit: "
        + f"{len(remaining['data_contract_remaining_blockers'])} blockers and "
        + f"{len(remaining['data_contract_remaining_gaps'])} integration gap remain unresolved.",
        "- Product-value rows materialized: "
        + str(remaining["synthetic_only_rows_materialized"])
        + "; scientifically validated rows: "
        + str(remaining["scientifically_validated_rows"])
        + ".",
        "",
        "## Gates",
        "",
        "| Gate | Value |",
        "| --- | --- |",
    ]
    for key, value in report["gates"].items():
        lines.append(f"| {key} | {value} |")
    lines += [
        "",
        "## Evidence",
        "",
        f"- Revalidation report: `revalidation-report.json` (`{report_sha}`)",
        f"- Frozen package manifest: `../r7-sf1c-wave14-request/FILE-SHA.tsv`",
        f"- Independent QA report: `../r7-wave15-agent-c-independent-qa/verification-report.json`",
        f"- Data-contract report: `../r7-wave15-agent-a-data-contract/audit-report.json`",
        "",
        "No real scoring was run. Cumulative evaluator count remains 104.",
        "",
    ]
    return "\n".join(lines)


def write_output(out_dir: Path) -> dict[str, Any]:
    report = build_revalidation_report()
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "revalidation-report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    report_sha = _sha256(report_path)
    readme_path = out_dir / "README.md"
    readme_path.write_text(_readme(report, report_sha), encoding="utf-8")
    manifest_path = out_dir / "FILE-SHA.tsv"
    manifest_lines = ["sha256\tfiles"]
    for path in (readme_path, report_path):
        rel = path.resolve().relative_to(ROOT.resolve()).as_posix()
        manifest_lines.append(f"{_sha256(path)}\t{rel}")
    manifest_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=str(ROOT / OUTPUT_REL))
    args = parser.parse_args(argv)
    report = write_output(Path(args.out_dir).resolve())
    pkg = report["wave14_request_package"]
    print(
        "status="
        + report["status"]
        + " manifest="
        + str(pkg["file_manifest_matches"])
        + "/"
        + str(pkg["file_manifest_entries"])
        + " source_drift="
        + str(len(pkg["source_pin_mismatches"]))
        + " resolved_controls="
        + str(len(report["wave15_control_revalidation"]["resolved_defect_ids"]))
        + " remaining_rows="
        + str(report["remaining"]["request_blocker_rows"])
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
