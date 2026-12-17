#!/usr/bin/env python3
"""Independent Wave 3 execution-control audit (static TSV only).

This tool compares the eligibility recorded in a runner row table with an
independent re-evaluation through ``r7_selection_rules.evaluate_rows`` using the
approved frame pins.  It also reports the complete observed eligibility
vocabulary, the fraction of rows in each bucket, and verifies that the
denominator is preserved (every input row, including failed, not-run, legacy,
copy, uniqueness and excluded rows, appears in exactly one bucket).

A frozen-population artifact is written only when every row agrees.  A tampered
or stale row therefore produces a ``MISMATCH`` report, a nonzero exit code and
no frozen-population output.  It reads no coordinates, imports no scoring code,
and never opens CASF data.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from betelgeuze_engine_v2.docking import r7_selection_rules as rules  # noqa: E402
from tools.r7 import run_coordinate_correspondence as runner  # noqa: E402

WAVE3_AUDIT_CONTRACT = "r7-independent-wave3-execution/1.0.0"
EXPECTED_ROW_COLUMNS = tuple(runner.ROW_COLUMNS)
REQUIRED_COLUMNS = tuple(EXPECTED_ROW_COLUMNS)


class Wave3AuditError(ValueError):
    """The row table cannot be audited under the Wave 3 contract."""


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_rows(path: str | Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read a strict runner row table, preserving each column exactly."""
    source = Path(path)
    try:
        handle = source.open("r", encoding="utf-8", newline="")
    except OSError as exc:
        raise Wave3AuditError(f"cannot read row table {source}: {exc}") from exc
    with handle:
        reader = csv.reader(handle, delimiter="\t")
        header: list[str] | None = None
        rows: list[dict[str, str]] = []
        for line_number, cells in enumerate(reader, start=1):
            if not cells or all(cell == "" for cell in cells):
                continue
            if header is None:
                header = list(cells)
                if any(not name for name in header):
                    raise Wave3AuditError(f"{source}:{line_number}: blank column name")
                if len(header) != len(set(header)):
                    raise Wave3AuditError(f"{source}:{line_number}: duplicate column name")
                missing = [name for name in REQUIRED_COLUMNS if name not in header]
                if missing:
                    raise Wave3AuditError(
                        f"{source}:{line_number}: missing required column(s): "
                        + ", ".join(missing)
                    )
                continue
            if len(cells) != len(header):
                raise Wave3AuditError(
                    f"{source}:{line_number}: expected {len(header)} fields, got {len(cells)}"
                )
            rows.append(dict(zip(header, cells)))
    if header is None:
        raise Wave3AuditError(f"row table {source} has no header")
    return header, rows


def _counts(values: Sequence[str]) -> dict[str, int]:
    return dict(sorted(Counter(values).items()))


def audit_rows(
    rows: Sequence[Mapping[str, str]],
    *,
    expected_rows: int | None = None,
    freeze_out: str | Path | None = None,
    source_path: str | Path | None = None,
) -> dict[str, Any]:
    """Re-evaluate eligibility row by row and report the denominator trace."""
    normalized = [dict(row) for row in rows]
    seen_files: set[str] = set()
    for index, row in enumerate(normalized, start=1):
        file_name = row.get("file", "")
        if not file_name:
            raise Wave3AuditError(f"row {index}: file is blank")
        if file_name in seen_files:
            raise Wave3AuditError(f"row {index}: duplicate file {file_name!r}")
        seen_files.add(file_name)
        if not row.get("target", ""):
            raise Wave3AuditError(f"row {index}: target is blank")
        if not row.get("role", ""):
            raise Wave3AuditError(f"row {index}: role is blank")
        if not row.get("status", ""):
            raise Wave3AuditError(f"row {index}: status is blank")

    outcomes, summary = rules.evaluate_rows(
        normalized, approved_pins=rules.APPROVED_FRAME_PINS
    )
    outcome_by_file = {outcome.file: outcome for outcome in outcomes}
    if set(outcome_by_file) != seen_files:
        raise Wave3AuditError("re-evaluation did not preserve the input file set")

    mismatches: list[dict[str, str]] = []
    recorded_values: list[str] = []
    recomputed_values: list[str] = []
    for row in normalized:
        file_name = row["file"]
        outcome = outcome_by_file[file_name]
        recorded = row.get("eligibility", "")
        recomputed = outcome.eligibility
        recorded_values.append(recorded)
        recomputed_values.append(recomputed)
        if recorded != recomputed:
            mismatches.append(
                {
                    "file": file_name,
                    "target": row.get("target", ""),
                    "recorded": recorded,
                    "recomputed": recomputed,
                    "recomputed_reason": outcome.reason,
                }
            )

    summary_doc = summary.as_dict()
    bucket_sum = (
        summary.primary
        + summary.sensitivity_mapping_ambiguous
        + summary.sensitivity_element_only
        + summary.uniqueness_unverified
        + summary.copy_equivalence_unverified
        + summary.legacy_diagnostic
        + sum(summary.exclusions.values())
    )
    status_counts = _counts([row["status"] for row in normalized])
    recorded_counts = _counts(recorded_values)
    recomputed_counts = _counts(recomputed_values)
    total = len(normalized)
    status_denominator_ok = sum(status_counts.values()) == total
    eligibility_denominator_ok = bucket_sum == total
    observed_ok = all(recorded_values) and all(recomputed_values)
    denominator_ok = status_denominator_ok and eligibility_denominator_ok and observed_ok
    expected_ok = expected_rows is None or total == expected_rows
    audit_ok = not mismatches and denominator_ok and expected_ok

    vocabulary = sorted(set(recomputed_counts) | set(recorded_counts))
    eligibility_rates = {
        name: (count / total if total else None)
        for name, count in sorted(recomputed_counts.items())
    }
    primary_rate = summary.primary / total if total else None
    report: dict[str, Any] = {
        "contract": WAVE3_AUDIT_CONTRACT,
        "status": "MATCH" if audit_ok else "MISMATCH",
        "audit_ok": audit_ok,
        "total_rows": total,
        "expected_rows": expected_rows,
        "expected_rows_ok": expected_ok,
        "row_columns": list(EXPECTED_ROW_COLUMNS),
        "row_column_count": len(EXPECTED_ROW_COLUMNS),
        "status_counts": status_counts,
        "recorded_eligibility_counts": recorded_counts,
        "recomputed_eligibility_counts": recomputed_counts,
        "eligibility_vocabulary": vocabulary,
        "eligibility_rates": eligibility_rates,
        "primary_count": summary.primary,
        "primary_eligibility_rate": primary_rate,
        "eligibility_summary": summary_doc,
        "denominator": {
            "input_rows": total,
            "status_rows": sum(status_counts.values()),
            "recorded_rows": len(recorded_values),
            "eligibility_bucket_rows": bucket_sum,
            "status_denominator_ok": status_denominator_ok,
            "eligibility_denominator_ok": eligibility_denominator_ok,
            "observed_eligibility_ok": observed_ok,
            "denominator_preserved": denominator_ok,
        },
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
    }
    if source_path is not None:
        source = Path(source_path)
        report["source"] = {
            "path": str(source),
            "sha256": _file_sha256(source),
            "rows": total,
        }

    freeze_written = False
    if freeze_out is not None:
        target = Path(freeze_out)
        if audit_ok:
            payload = {
                "contract": WAVE3_AUDIT_CONTRACT,
                "status": "MATCH",
                "total_rows": total,
                "source": report.get("source"),
                "eligibility_summary": summary_doc,
                "status_counts": status_counts,
                "recorded_eligibility_counts": recorded_counts,
                "recomputed_eligibility_counts": recomputed_counts,
                "eligibility_rates": eligibility_rates,
                "primary_eligibility_rate": primary_rate,
            }
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(target.suffix + ".tmp")
            temporary.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            temporary.replace(target)
            freeze_written = True
        report["freeze_out"] = str(target)
    report["freeze_written"] = freeze_written
    return report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", required=True, help="runner row table (TSV)")
    parser.add_argument(
        "--expected-rows",
        type=int,
        help="require exactly this many input rows (for example 370)",
    )
    parser.add_argument("--json-out", help="write the audit report as JSON")
    parser.add_argument(
        "--freeze-out",
        help="write a frozen-population marker only when every row matches",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        _, rows = read_rows(args.rows)
        report = audit_rows(
            rows,
            expected_rows=args.expected_rows,
            freeze_out=args.freeze_out,
            source_path=args.rows,
        )
    except (Wave3AuditError, OSError, ValueError, csv.Error) as exc:
        print(f"audit_r7_wave3_execution: ERROR: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["audit_ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
