#!/usr/bin/env python3
"""Compare Wave15 stored audit/revalidation reports with Wave17 read-only reruns.

Every recovered tool observation is classified.  Differences that are only
SHA-256 fields reflect the intentional HISTORICAL_SOURCE_DRIFT (the old pin
describes Wave15, the rerun hashes the current Wave17 tree).  Any difference
outside a SHA-256 field is reported as an unexpected semantic difference.

Read-only.  Writes comparison JSON/TSV under the Wave17 Agent C evidence dir.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PAIRS = [
    {
        "name": "wave15_data_contract_audit",
        "original": "r7-evidence/r7-wave15-agent-a-data-contract/audit-report.json",
        "reproduction": "r7-evidence/r7-wave17-agent-c-independent-qa/"
        "wave15-data-contract-reproduction/audit-report.json",
        "tool": "tools/r7/audit_sf1b_sf1c_data_contract_wave15.py",
        "command": "tools/r7/audit_sf1b_sf1c_data_contract_wave15.py "
        "--out <wave17>/wave15-data-contract-reproduction/audit-report.json "
        "--no-matrix",
    },
    {
        "name": "wave15_request_revalidation",
        "original": "r7-evidence/r7-sf1c-wave15-request-revalidation/"
        "revalidation-report.json",
        "reproduction": "r7-evidence/r7-wave17-agent-c-independent-qa/"
        "wave15-request-revalidation-reproduction/revalidation-report.json",
        "tool": "tools/r7/revalidate_sf1c_wave14_request.py",
        "command": "tools/r7/revalidate_sf1c_wave14_request.py "
        "--out-dir <wave17>/wave15-request-revalidation-reproduction",
    },
]


def _diff_paths(left: Any, right: Any, path: str = "") -> list[str]:
    if type(left) is not type(right):
        return [path or "<root-type>"]
    if isinstance(left, dict):
        out: list[str] = []
        for key in sorted(set(left) | set(right)):
            child = f"{path}/{key}" if path else key
            if key not in left or key not in right:
                out.append(child)
            else:
                out.extend(_diff_paths(left[key], right[key], child))
        return out
    if isinstance(left, list):
        if len(left) != len(right):
            return [f"{path}[length {len(left)} != {len(right)}]"]
        out = []
        for index, (lvalue, rvalue) in enumerate(zip(left, right)):
            out.extend(_diff_paths(lvalue, rvalue, f"{path}[{index}]"))
        return out
    return [path or "<root>"] if left != right else []


def _metrics(name: str, data: dict[str, Any]) -> dict[str, Any]:
    if name == "wave15_data_contract_audit":
        return {
            "classification": {
                key: data.get("classification", {}).get(key)
                for key in (
                    "resolved_in_wave15",
                    "remaining",
                    "remaining_blockers",
                    "remaining_gaps",
                    "verification_status_counts",
                    "matrix_row_count",
                    "matrix_consistent",
                    "product_value_materialized_rows",
                    "scientifically_validated_rows",
                )
            },
            "synthetic_check_counts": data.get("synthetic_check_counts"),
            "provenance_matrix_rows": len(data.get("provenance_matrix", [])),
            "findings": len(data.get("findings", [])),
        }
    return {
        "status": data.get("status"),
        "executable": data.get("executable"),
        "ready_for_approval": data.get("ready_for_approval"),
        "remaining_rows": len(data.get("remaining", [])),
        "wave14_request_package": {
            key: data.get("wave14_request_package", {}).get(key)
            for key in (
                "declared_status",
                "file_manifest_entries",
                "file_manifest_matches",
                "file_manifest_errors",
            )
        },
        "wave15_control_revalidation": {
            key: data.get("wave15_control_revalidation", {}).get(key)
            for key in ("all_eight_resolved", "resolved_control_count")
        },
    }


def main() -> int:
    report: dict[str, Any] = {
        "schema": "r7-sf1c-wave17-wave15-reproduction-compare/1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "root": str(ROOT),
        "pairs": [],
    }
    for pair in PAIRS:
        original_path = ROOT / pair["original"]
        reproduction_path = ROOT / pair["reproduction"]
        original = json.loads(original_path.read_text(encoding="utf-8"))
        reproduction = json.loads(reproduction_path.read_text(encoding="utf-8"))
        differences = _diff_paths(original, reproduction)
        annotated = []
        for path in differences:
            leaf = path.rsplit("/", 1)[-1]
            top_group = path.split("/", 1)[0]
            expected_hash_field = (
                "sha256" in leaf.lower()
                or top_group in {"source_hashes", "source_snapshot"}
            )
            annotated.append(
                {
                    "json_path": path,
                    "classification": (
                        "EXPECTED_HASH_REFLECTION_OF_HISTORICAL_DRIFT"
                        if expected_hash_field
                        else "UNEXPECTED_SEMANTIC_DIFFERENCE"
                    ),
                }
            )
        report["pairs"].append(
            {
                "name": pair["name"],
                "tool": pair["tool"],
                "command": pair["command"],
                "original_report": pair["original"],
                "reproduction_report": pair["reproduction"],
                "original_sha256": _sha(original_path),
                "reproduction_sha256": _sha(reproduction_path),
                "difference_count": len(annotated),
                "differences": annotated,
                "unexpected_differences": [
                    diff
                    for diff in annotated
                    if diff["classification"] != "EXPECTED_HASH_REFLECTION_OF_HISTORICAL_DRIFT"
                ],
                "semantic_result_equal_excluding_sha256_fields": not any(
                    diff["classification"] != "EXPECTED_HASH_REFLECTION_OF_HISTORICAL_DRIFT"
                    for diff in annotated
                ),
                "original_metrics": _metrics(pair["name"], original),
                "reproduction_metrics": _metrics(pair["name"], reproduction),
                "metrics_equal": _metrics(pair["name"], original)
                == _metrics(pair["name"], reproduction),
            }
        )
    report["all_semantic_results_equal_excluding_sha256_fields"] = all(
        pair["semantic_result_equal_excluding_sha256_fields"] for pair in report["pairs"]
    )
    (HERE / "wave15-reproduction-comparison.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    fields = [
        "name",
        "tool",
        "difference_count",
        "unexpected_difference_count",
        "semantic_result_equal_excluding_sha256_fields",
        "metrics_equal",
    ]
    (HERE / "wave15-reproduction-comparison.tsv").write_text(
        "\t".join(fields)
        + "\n"
        + "".join(
            "\t".join(
                [
                    pair["name"],
                    pair["tool"],
                    str(pair["difference_count"]),
                    str(len(pair["unexpected_differences"])),
                    str(pair["semantic_result_equal_excluding_sha256_fields"]),
                    str(pair["metrics_equal"]),
                ]
            )
            + "\n"
            for pair in report["pairs"]
        ),
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def _sha(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    raise SystemExit(main())
