#!/usr/bin/env python3
"""R7-1A-3B summary: aggregate the single coordinate-correspondence run.

Reads the run record and the row table written by ``run_coordinate_correspondence``;
it never touches pickles, RDKit or coordinates again.
"""

from __future__ import annotations

from pathlib import Path
import json
import statistics

CONTRACT = "r7-1a3b-summary/1.0.0"
STATUSES = ("PASS", "AMBIGUOUS", "FAILED", "FORMAT_MISMATCH", "NOT_RUN")


def read_rows(path: str | Path) -> list[dict[str, str]]:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    return [dict(zip(header, line.split("\t"))) for line in lines[1:] if line]


def _bucket() -> dict[str, int]:
    return {status: 0 for status in STATUSES}


def _stats(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"min": None, "median": None, "max": None}
    ordered = sorted(values)
    return {"min": ordered[0], "median": statistics.median(ordered), "max": ordered[-1]}


def summarize(rows: list[dict[str, str]], run: dict[str, object]) -> dict[str, object]:
    totals = _bucket()
    by_target: dict[str, dict[str, object]] = {}
    by_role: dict[str, dict[str, object]] = {}
    ligand_status: dict[str, int] = {}
    frame_status: dict[str, int] = {}
    pocket_status: dict[str, int] = {}
    unit_status: dict[str, int] = {}
    frame_rmsd: list[float] = []
    aligned_rmsd: list[float] = []
    docking_rmsd: list[float] = []
    pocket_fraction: list[float] = []
    mapping_by_file: dict[str, str] = {}

    for row in rows:
        status = row["status"]
        totals[status] = totals.get(status, 0) + 1
        target = row["target"]
        role = row.get("role", "")
        for table in (by_target.setdefault(target, {"rows": 0, **_bucket()}),
                      by_role.setdefault(role, {"rows": 0, **_bucket()})):
            table["rows"] += 1
            table[status] = table.get(status, 0) + 1
        ligand_status[row["ligand_status"]] = ligand_status.get(row["ligand_status"], 0) + 1
        frame_value = row.get("reference_frame_status", "") or row.get("frame_status", "")
        frame_status[frame_value] = frame_status.get(frame_value, 0) + 1
        pocket_status[row["pocket_status"]] = pocket_status.get(row["pocket_status"], 0) + 1
        unit_status[row["unit_status"]] = unit_status.get(row["unit_status"], 0) + 1
        if row.get("frame_rmsd"):
            frame_rmsd.append(float(row["frame_rmsd"]))
        if row.get("aligned_conformer_rmsd"):
            aligned_rmsd.append(float(row["aligned_conformer_rmsd"]))
        if row.get("docking_rmsd_to_reference"):
            docking_rmsd.append(float(row["docking_rmsd_to_reference"]))
        if row["pocket_fraction"]:
            pocket_fraction.append(float(row["pocket_fraction"]))
        mapping_by_file[row["file"]] = row["mapping_sha256"]

    return {
        "contract": CONTRACT,
        "run_id": run.get("run_id"),
        "run_status": run.get("status"),
        "total_rows": len(rows),
        "totals": totals,
        "by_target": by_target,
        "by_role": by_role,
        "ligand_status": ligand_status,
        "frame_status": frame_status,
        "pocket_status": pocket_status,
        "unit_status": unit_status,
        "frame_rmsd": _stats(frame_rmsd),
        "aligned_conformer_rmsd": _stats(aligned_rmsd),
        "docking_rmsd_to_reference": _stats(docking_rmsd),
        "pocket_fraction": _stats(pocket_fraction),
        "mapping_sha256_unique": len(set(mapping_by_file.values())),
    }


def write_summary(rows_path: str | Path, run_json_path: str | Path, out_path: str | Path) -> dict[str, object]:
    rows = read_rows(rows_path)
    run = json.loads(Path(run_json_path).read_text(encoding="utf-8"))
    summary = summarize(rows, run)
    Path(out_path).write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def markdown(summary: dict[str, object]) -> str:
    lines = [
        f"# R7-1A-3B coordinate correspondence ({summary['run_id']})",
        "",
        f"- rows: {summary['total_rows']}",
        "- totals: " + ", ".join(f"{k}={v}" for k, v in summary["totals"].items()),
        "",
        "| target | rows | PASS | AMBIGUOUS | FAILED | FORMAT_MISMATCH | NOT_RUN |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for target in sorted(summary["by_target"]):
        table = summary["by_target"][target]
        lines.append(
            f"| {target} | {table['rows']} | {table['PASS']} | {table['AMBIGUOUS']} | "
            f"{table['FAILED']} | {table['FORMAT_MISMATCH']} | {table['NOT_RUN']} |"
        )
    lines += ["", "| role | rows | PASS | AMBIGUOUS | FAILED |", "| --- | ---: | ---: | ---: | ---: |"]
    for role in sorted(summary["by_role"]):
        table = summary["by_role"][role]
        lines.append(f"| {role} | {table['rows']} | {table['PASS']} | {table['AMBIGUOUS']} | {table['FAILED']} |")
    lines += [
        "",
        f"- ligand_status: {summary['ligand_status']}",
        f"- frame_status: {summary['frame_status']}",
        f"- pocket_status: {summary['pocket_status']}",
        f"- unit_status: {summary['unit_status']}",
        f"- frame_rmsd: {summary['frame_rmsd']}",
        f"- pocket_fraction: {summary['pocket_fraction']}",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", required=True)
    parser.add_argument("--run-json", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--md", default=None)
    args = parser.parse_args(argv)
    summary = write_summary(args.rows, args.run_json, args.out)
    if args.md:
        Path(args.md).write_text(markdown(summary), encoding="utf-8")
    print(json.dumps({"total_rows": summary["total_rows"], "totals": summary["totals"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
