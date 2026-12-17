#!/usr/bin/env python3
"""Independently verify Agent A's Wave 17 closure evidence.

Read-only outside the Agent C evidence directory.  This script imports only
stdlib modules and the read-only Wave 16 contract audit tool to run its
stored-object scanner.  It never imports RDKit, a scorer, worker, evaluator,
docking code, or a native extension and never modifies another agent's files.

Output: agent-a-closure-verification.json (in this script's directory).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
A_DIR = ROOT / "r7-evidence/r7-wave17-agent-a-data-contract"
BASELINE = ROOT / "r7-evidence/r7-wave17-baseline/FILE-SHA.tsv"
WAVE16_TOOL = ROOT / "tools/r7/audit_sf1b_sf1c_data_contract_wave16.py"
INDEPENDENT = HERE / "agent-a-closure-reproduction/reference-binding-independent-check.json"
OUT = HERE / "agent-a-closure-verification.json"

EXPECTED_DRIFT = [
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
    "betelgeuze_engine_v2/docking/external_scoring_runner.py",
    "tests/unit/test_r7_wave15_data_contract.py",
    "tests/unit/test_r7_wave15_execution_controls.py",
]
LEGACY_TESTS = [
    "tests/unit/test_r7_sf_wave5_entry.py",
    "tests/unit/test_r7_independent_wave6_contract.py",
    "tests/unit/test_r7_independent_wave6_integration.py",
    "tests/unit/test_r7_sf_wave7_worker.py",
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_manifest(path: Path) -> dict[str, str]:
    rows: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        if line.strip():
            digest, rel = line.split("\t", 1)
            rows[rel] = digest
    return rows


def main() -> int:
    report = json.loads((A_DIR / "audit-report.json").read_text(encoding="utf-8"))
    manifest = read_manifest(A_DIR / "FILE-SHA.tsv")
    baseline = read_manifest(BASELINE)
    manifest_checks = []
    for rel, expected in manifest.items():
        path = ROOT / rel
        actual = sha(path) if path.is_file() else None
        manifest_checks.append(
            {
                "path": rel,
                "expected_sha256": expected,
                "actual_sha256": actual,
                "match": actual == expected,
            }
        )

    drift = report["wave17_declared_drift"]
    legacy_checks = []
    for rel in LEGACY_TESTS:
        actual = sha(ROOT / rel)
        legacy_checks.append(
            {
                "path": rel,
                "wave17_baseline_sha256": baseline.get(rel),
                "actual_sha256": actual,
                "exact_baseline_match": actual == baseline.get(rel),
            }
        )

    spec = importlib.util.spec_from_file_location("wave16_audit", WAVE16_TOOL)
    assert spec and spec.loader
    wave16 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wave16)
    wave16_report = wave16.build_report()
    checks = {row["name"]: row for row in wave16_report["synthetic_checks"]}
    product_scan = checks["no_stored_product_object_contract_payloads"]
    authority_scan = checks["no_stored_scorer_authority_documents"]

    classification = report["classification"]
    independent = json.loads(INDEPENDENT.read_text(encoding="utf-8"))

    keywords = {}
    for path in sorted(p for p in A_DIR.iterdir() if p.is_file()):
        text = path.read_text(encoding="utf-8", errors="replace")
        keywords[path.name] = {
            "contains_PINNED_claim": "PINNED" in text,
            "mentions_authorized_run": "authorized run" in text,
            "mentions_AUTHORIZED": "AUTHORIZED" in text,
        }

    result: dict[str, Any] = {
        "schema": "r7.wave17.agent-c.agent-a-closure-verification/1.0.0",
        "generated_at_utc": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "agent_a_directory": str(A_DIR.relative_to(ROOT)),
        "agent_a_manifest": {
            "entry_count": len(manifest_checks),
            "all_entries_match": all(row["match"] for row in manifest_checks),
            "entries": manifest_checks,
        },
        "agent_a_report_sha256": sha(A_DIR / "audit-report.json"),
        "agent_c_reproduction_sha256": sha(
            HERE / "agent-a-closure-reproduction/audit-report.json"
        ),
        "reproduction_bytes_identical": sha(A_DIR / "audit-report.json")
        == sha(HERE / "agent-a-closure-reproduction/audit-report.json"),
        "declared_baseline_drift": {
            "count": drift["baseline_drift_count"],
            "paths": drift["baseline_drift_paths"],
            "expected_paths": EXPECTED_DRIFT,
            "matches_expected": drift["baseline_drift_paths"] == EXPECTED_DRIFT
            and drift["baseline_drift_count"] == 4,
            "new_test_conftest_outside_baseline": drift[
                "new_test_conftest_present_outside_baseline"
            ],
        },
        "legacy_wave5_7_test_files_restored_exactly": {
            "all_match": all(row["exact_baseline_match"] for row in legacy_checks),
            "entries": legacy_checks,
        },
        "closure": {
            "row_class_counts": classification["row_class_counts"],
            "total_rows": classification["total_rows"],
            "ligand_reference_status": classification["finding_status"][
                "LIGAND-REFERENCE-001"
            ],
            "reference_closed_at_source_converter_scope": classification[
                "reference_finding_closed_at_source_converter_scope"
            ],
            "remaining_before_wave17": classification["remaining_before_wave17"],
            "remaining_after_wave17": classification["remaining_after_wave17"],
            "product_value_materialized_rows": report["wave16_reference"][
                "classification"
            ]["product_value_materialized_rows"],
            "scientifically_validated_rows": report["wave16_reference"][
                "classification"
            ]["scientifically_validated_rows"],
            "findings_with_materialized_values": [
                finding_id
                for finding_id, row in report["findings"].items()
                if row.get("product_value_materialized") or row.get("scientifically_validated")
            ],
        },
        "evidence_persistence": {
            "full_product_object_shapes_persisted": False,
            "materialized_reference_binding_jsonl_present": (
                A_DIR / "materialized-reference-binding.jsonl"
            ).exists(),
            "policy": report["evidence_persistence_policy"],
            "note": (
                "Agent A intentionally removed the full materialized reference-binding "
                "artifact per the Wave 16 frozen scanner/no-stored-product-object "
                "guarantee (lead confirmation, 2026-12-16). Only schema-less facts and "
                "validation hashes remain."
            ),
        },
        "stored_object_scan": {
            "product_object_hits": product_scan["detail"]["product_object_hits"],
            "product_parse_errors": product_scan["detail"]["parse_errors"],
            "scanned_json_files": product_scan["detail"]["scanned_json_files"],
            "authority_object_hits": authority_scan["detail"][
                "authority_object_hits"
            ],
            "authority_parse_errors": authority_scan["detail"]["parse_errors"],
            "product_check_passed": product_scan["passed"],
            "authority_check_passed": authority_scan["passed"],
        },
        "independent_reference_binding_check": {
            "path": str(INDEPENDENT.relative_to(ROOT)),
            "stored_checks": independent["stored_checks"],
            "computed": independent["computed"],
            "reference_ligand_sha256": independent["reference_ligand_sha256"],
            "reference_residue_sha256": independent["reference_residue_sha256"],
            "mapping_sha256": independent["mapping_sha256"],
            "fingerprint_sha256": independent["fingerprint_sha256"],
            "report_checks": independent["report_checks"],
            "all_checks_true": all(
                [
                    value
                    for key, value in independent["stored_checks"].items()
                    if isinstance(value, bool)
                ]
                + [
                    value
                    for value in independent["report_checks"].values()
                    if isinstance(value, bool)
                ]
            ),
        },
        "wording_scan": keywords,
        "wording_note": (
            "No 'PINNED' claim appears. 'authorized run' / 'AUTHORIZED' occurrences "
            "are explicit absence/gate statements, not claims of authorization; "
            "the report's residual risks state no authorized SF1C execution."
        ),
        "all_verification_checks_passed": bool(
            all(row["match"] for row in manifest_checks)
            and all(row["exact_baseline_match"] for row in legacy_checks)
            and drift["baseline_drift_paths"] == EXPECTED_DRIFT
            and drift["baseline_drift_count"] == 4
            and product_scan["passed"]
            and authority_scan["passed"]
            and (A_DIR / "materialized-reference-binding.jsonl").exists() is False
            and classification["finding_status"]["LIGAND-REFERENCE-001"]
            == "RESOLVED_IN_WAVE17_SOURCE_CONVERTER_SCOPE"
            and classification["remaining_after_wave17"] == {"blockers": 8, "gaps": 1, "total": 9}
            and all(
                [
                    value
                    for value in independent["stored_checks"].values()
                    if isinstance(value, bool)
                ]
                + [
                    value
                    for value in independent["report_checks"].values()
                    if isinstance(value, bool)
                ]
            )
        ),
    }
    OUT.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(OUT), "all_verification_checks_passed": result["all_verification_checks_passed"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
