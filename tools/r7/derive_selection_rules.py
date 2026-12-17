#!/usr/bin/env python3
"""R7-1B REV7: derive fail-closed eligibility from recorded rows (static only).

Explicit modes keep the three populations separate:

* ``real``      recomputes every row with the approved frozen-complex frame
                 pins (``rules.APPROVED_FRAME_PINS`` or ``--approved-pins``)
                 and compares the result row-by-row with the recorded
                 ``eligibility`` and contract columns. Any mismatch, malformed
                 pin table or non-accounting denominator refuses to write
                 population outputs and exits 4. ``--result-json`` additionally
                 checks the batch summary against the recomputed summary.
* ``legacy``    unpinned analysis of old-contract rows only; real frame pins
                 are never applied.
* ``synthetic`` unpinned analysis of synthetic fixture rows only; real frame
                 pins are never applied.

No coordinates are read, no CASF input is loaded and nothing is executed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from betelgeuze_engine_v2.docking import r7_correspondence_contract as correspondence
from betelgeuze_engine_v2.docking import r7_selection_rules as rules

FIELDS = [
    "target",
    "file",
    "role",
    "eligibility",
    "metric_contract",
    "correspondence_status",
    "frame_offset_angstrom",
    "mapping_gap_angstrom",
    "mapping_sha256",
    "copy_status",
    "flags",
    "reason",
]
MODES = ("real", "legacy", "synthetic")
MISMATCH_EXIT = 4
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and bool(_SHA256.fullmatch(value))


def _load_approved_pins(path: Path) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("approved pins file must contain a JSON object")
    return raw


def _validate_pins(pins: object) -> dict:
    if not isinstance(pins, dict):
        raise ValueError("approved pins must be an object")
    targets = pins.get("complex_sha256_by_target")
    if not isinstance(targets, dict) or not targets:
        raise ValueError("approved pins need a non-empty complex_sha256_by_target map")
    if not all(isinstance(key, str) and _is_sha256(value) for key, value in targets.items()):
        raise ValueError("approved pins contain a malformed target sha256")
    if not _is_sha256(pins.get("freeze_sha256")):
        raise ValueError("approved pins need a freeze_sha256")
    if pins.get("frame_evidence_contract") != correspondence.FRAME_EVIDENCE_CONTRACT:
        raise ValueError("approved pins frame_evidence_contract mismatch")
    if pins.get("required_kind") != correspondence.FRAME_KIND_FROZEN_COMPLEX:
        raise ValueError("approved pins required_kind must be the frozen complex kind")
    return pins


def _refuse(out_dir: Path, mode: str, rows_path: Path, mismatches: list[dict]) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = {
        "status": "MISMATCH",
        "contract": rules.CONTRACT_ID,
        "mode": mode,
        "source": {
            "rows": str(rows_path),
            "rows_sha256": _sha256(rows_path),
        },
        "mismatches": mismatches,
    }
    (out_dir / "mismatch.json").write_text(
        json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps({"status": "MISMATCH", "mode": mode,
                      "mismatches": mismatches[:20]}, sort_keys=True))
    return MISMATCH_EXIT


def _compare_runner_record(record: object, summary: rules.SelectionSummary) -> tuple[dict, list[dict]]:
    mismatches: list[dict] = []
    if not isinstance(record, dict):
        mismatches.append({"kind": "result_json_record", "detail": "record is not an object"})
        return {"provided": True, "ok": False}, mismatches
    info = {
        "provided": True,
        "contract": record.get("contract"),
        "status": record.get("status"),
        "total_rows": record.get("total_rows"),
    }
    if record.get("total_rows") != summary.total_rows:
        mismatches.append({
            "kind": "result_json_total_rows",
            "recorded": record.get("total_rows"),
            "recomputed": summary.total_rows,
        })
    recorded_counts = record.get("eligibility")
    if not isinstance(recorded_counts, dict):
        mismatches.append({"kind": "result_json_eligibility_missing"})
    else:
        try:
            normalized = {str(key): int(value) for key, value in recorded_counts.items()}
        except (TypeError, ValueError):
            mismatches.append({"kind": "result_json_eligibility_malformed"})
        else:
            recomputed = summary.eligibility_counts()
            if normalized != recomputed:
                mismatches.append({
                    "kind": "result_json_eligibility_mismatch",
                    "recorded": dict(sorted(normalized.items())),
                    "recomputed": recomputed,
                })
    denominator = record.get("denominator")
    if not isinstance(denominator, dict) or denominator.get("ok") is not True:
        mismatches.append({"kind": "result_json_denominator_not_ok"})
    info["ok"] = not mismatches
    return info, mismatches


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument("--approved-pins", type=Path)
    parser.add_argument("--result-json", type=Path)
    args = parser.parse_args(argv)
    if args.mode != "real" and args.approved_pins is not None:
        parser.error("--approved-pins is only valid with --mode real")
    if args.mode != "real" and args.result_json is not None:
        parser.error("--result-json is only valid with --mode real")

    rows_path = args.rows.resolve()
    out_dir = args.out_dir.resolve()
    with rows_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    if not rows:
        print("empty rows", file=sys.stderr)
        return 2

    mismatches: list[dict] = []
    pins: dict | None = None
    pins_info: dict = {"applied": False, "source": "none", "sha256": None}
    if args.mode == "real":
        try:
            if args.approved_pins is not None:
                pins_path = args.approved_pins.resolve()
                pins = _validate_pins(_load_approved_pins(pins_path))
                pins_info = {
                    "applied": True,
                    "source": "file",
                    "path": str(pins_path),
                    "sha256": _sha256(pins_path),
                }
            else:
                pins = _validate_pins(rules.APPROVED_FRAME_PINS)
                pins_info = {
                    "applied": True,
                    "source": "APPROVED_FRAME_PINS",
                    "sha256": None,
                }
        except (OSError, ValueError, TypeError) as exc:
            mismatches.append({"kind": "approved_pins_invalid", "detail": str(exc)})
        # identify duplicates before trusting a row-by-row comparison
        if args.mode == "real":
            seen: set[str] = set()
            duplicates: list[str] = []
            for row in rows:
                name = row.get("file", "")
                if name in seen and name not in duplicates:
                    duplicates.append(name)
                seen.add(name)
            if duplicates:
                mismatches.append({"kind": "duplicate_file", "files": sorted(duplicates)})

    if mismatches:
        return _refuse(out_dir, args.mode, rows_path, mismatches)

    outcomes, summary = rules.evaluate_rows(rows, approved_pins=pins)
    ordered = sorted(rows, key=lambda r: r.get("file", ""))
    if len(outcomes) != len(ordered):
        mismatches.append({"kind": "outcome_count_mismatch"})
    for row, outcome in zip(ordered, outcomes):
        recorded = row.get("eligibility", "")
        if args.mode == "real":
            if not recorded:
                mismatches.append({
                    "kind": "eligibility_missing",
                    "file": row.get("file", ""),
                })
            elif recorded != outcome.eligibility:
                mismatches.append({
                    "kind": "eligibility_mismatch",
                    "file": row.get("file", ""),
                    "recorded": recorded,
                    "recomputed": outcome.eligibility,
                })
            metric_contract = row.get("metric_contract", "")
            if metric_contract != rules.CORRESPONDENCE_CONTRACT:
                mismatches.append({
                    "kind": "metric_contract_mismatch",
                    "file": row.get("file", ""),
                    "recorded": metric_contract,
                    "expected": rules.CORRESPONDENCE_CONTRACT,
                })
            if metric_contract != outcome.metric_contract:
                mismatches.append({
                    "kind": "metric_contract_outcome_mismatch",
                    "file": row.get("file", ""),
                    "recorded": metric_contract,
                    "recomputed": outcome.metric_contract,
                })
            correspondence_status = row.get("correspondence_status", "")
            if correspondence_status != outcome.correspondence_status:
                mismatches.append({
                    "kind": "correspondence_status_mismatch",
                    "file": row.get("file", ""),
                    "recorded": correspondence_status,
                    "recomputed": outcome.correspondence_status,
                })
            frame_contract = row.get("frame_evidence_contract", "")
            if frame_contract and frame_contract != correspondence.FRAME_EVIDENCE_CONTRACT:
                mismatches.append({
                    "kind": "frame_evidence_contract_mismatch",
                    "file": row.get("file", ""),
                    "recorded": frame_contract,
                    "expected": correspondence.FRAME_EVIDENCE_CONTRACT,
                })
        elif recorded and recorded != outcome.eligibility:
            mismatches.append({
                "kind": "eligibility_mismatch",
                "file": row.get("file", ""),
                "recorded": recorded,
                "recomputed": outcome.eligibility,
            })

    denominator = summary.denominator()
    if not denominator["ok"]:
        mismatches.append({"kind": "denominator_not_ok", **denominator})

    runner_info: dict = {"provided": False}
    if args.result_json is not None:
        try:
            result_path = args.result_json.resolve()
            record = json.loads(result_path.read_text(encoding="utf-8"))
            runner_info = {"provided": True, "path": str(result_path),
                           "sha256": _sha256(result_path)}
        except (OSError, ValueError) as exc:
            mismatches.append({"kind": "result_json_unreadable", "detail": str(exc)})
        else:
            checked, record_mismatches = _compare_runner_record(record, summary)
            runner_info.update(checked)
            mismatches.extend(record_mismatches)

    if mismatches:
        return _refuse(out_dir, args.mode, rows_path, mismatches)

    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "eligibility.rows.tsv").open("w", newline="\n", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=FIELDS, delimiter="\t", lineterminator="\n"
        )
        writer.writeheader()
        for outcome in outcomes:
            record = outcome.as_dict()
            writer.writerow(
                {
                    name: (";".join(record[name]) if name == "flags" else record[name])
                    for name in FIELDS
                }
            )

    summary_doc = summary.as_dict()
    summary_doc["mode"] = args.mode
    summary_doc["approved_pins"] = pins_info
    summary_doc["eligible_population_contract"] = rules.CORRESPONDENCE_CONTRACT
    summary_doc["runner_record"] = runner_info
    summary_doc["source"] = {
        "rows": str(rows_path),
        "rows_sha256": _sha256(rows_path),
        "rows_count": len(rows),
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    audit = rules.audit_legacy_rows(rows)
    audit["source_rows_sha256"] = summary_doc["source"]["rows_sha256"]
    (out_dir / "legacy-audit.json").write_text(
        json.dumps(audit, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    lines = [
        f"# R7-1B REV7 eligibility summary (mode: {args.mode})",
        "",
        f"- contract: `{summary_doc['contract']}`",
        f"- mode: `{args.mode}`",
        f"- approved pins: `{pins_info['source']}` (applied: {pins_info['applied']})",
        f"- source rows: `{rows_path.name}` SHA `{summary_doc['source']['rows_sha256']}`",
        f"- total rows: {summary_doc['total_rows']}",
        f"- primary: {summary_doc['primary']}",
        f"- sensitivity (mapping ambiguous): {summary_doc['sensitivity_mapping_ambiguous']}",
        f"- legacy diagnostic: {summary_doc['legacy_diagnostic']}",
        f"- denominator ok: {denominator['ok']} "
        f"(accounted {denominator['accounted_rows']} / {denominator['total_rows']})",
        "",
        "## Exclusions",
        "",
        "| reason | rows |",
        "| --- | ---: |",
    ]
    for reason, count in summary_doc["exclusions"].items():
        lines.append(f"| `{reason}` | {count} |")
    lines += [
        "",
        "## Flags",
        "",
        "| flag | rows |",
        "| --- | ---: |",
    ]
    for flag, count in summary_doc["flags"].items():
        lines.append(f"| `{flag}` | {count} |")
    lines += [
        "",
        "## Denominator / runner result check",
        "",
        "| item | value |",
        "| --- | --- |",
        f"| denominator ok | {denominator['ok']} |",
        f"| unaccounted rows | {denominator['unaccounted_rows']} |",
        f"| runner record provided | {runner_info.get('provided')} |",
        f"| runner record ok | {runner_info.get('ok', None)} |",
        "",
        "## Legacy audit",
        "",
        "| item | value |",
        "| --- | --- |",
    ]
    for key, value in sorted(audit.items()):
        lines.append(f"| `{key}` | {value} |")
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "OK",
                "mode": args.mode,
                "legacy": summary.legacy_diagnostic,
                "primary": summary.primary,
                "exclusions": summary.exclusions,
                "denominator": denominator,
                "legacy_primary_rows": audit["legacy_primary_rows"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
