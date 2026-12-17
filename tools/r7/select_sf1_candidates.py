"""Deterministic SF-1 candidate selection from the frozen R7 population.

MAIN-owned Wave 4 tool.  Implements the rule frozen in
``docs/r7/R7-SF-1-SCORING-EXECUTION-REQUEST.md`` (rule id
``r7-sf1-preregistered-primary-candidate-id-v1``): eligible = numbered
candidates whose frozen eligibility is exactly ``PRIMARY``; sort by the bytewise
lexicographic tuple ``(target_id, candidate_id)`` ascending; take the first
target and its first four candidate ids.  Never backfills from another target;
never uses RMSD, coordinates or scores.  Read-only w.r.t. the population.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

SELECTION_CONTRACT = "r7-sf1-selection/1.0.0"
RULE_ID = "r7-sf1-preregistered-primary-candidate-id-v1"
CANDIDATE_SET_CONTRACT = "r7-sf1-candidate-set/1.0.0"
FIELD_MAP = {"target_id": "target", "candidate_id": "file", "role": "role"}


class SelectionError(ValueError):
    """Raised when the frozen rule cannot be executed honestly."""


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical(payload: object) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")


def select(rows: list[dict[str, str]]) -> dict:
    eligible: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(rows):
        missing = [c for c in FIELD_MAP.values() if c not in row]
        if missing:
            raise SelectionError(f"row {index}: missing columns {missing}")
        role = (row.get("role") or "").strip()
        eligibility = (row.get("eligibility") or "").strip()
        if eligibility != "PRIMARY":
            continue
        if role != "numbered_candidate":
            continue
        target = row["target"]
        candidate = row["file"]
        if not target or not candidate:
            raise SelectionError(f"row {index}: empty identifier")
        key = (target, candidate)
        if key in seen:
            raise SelectionError(f"row {index}: duplicate (target, candidate) {key}")
        seen.add(key)
        eligible.append(
            {
                "target_id": target,
                "candidate_id": candidate,
                "role": role,
                "eligibility": eligibility,
            }
        )
    if not eligible:
        raise SelectionError("no eligible PRIMARY numbered_candidate rows")
    eligible.sort(key=lambda r: (r["target_id"].encode("utf-8"), r["candidate_id"].encode("utf-8")))
    target = eligible[0]["target_id"]
    target_rows = [r["candidate_id"] for r in eligible if r["target_id"] == target]
    if len(target_rows) < 4:
        raise SelectionError(
            f"target {target!r} has {len(target_rows)} eligible rows; "
            "rule requires exactly four and forbids backfill"
        )
    candidate_ids = target_rows[:4]
    candidate_set_sha256 = hashlib.sha256(
        _canonical(
            {
                "contract": CANDIDATE_SET_CONTRACT,
                "target_id": target,
                "candidate_ids": candidate_ids,
            }
        )
    ).hexdigest()
    return {
        "contract": SELECTION_CONTRACT,
        "rule_id": RULE_ID,
        "field_map": FIELD_MAP,
        "eligible_rows": eligible,
        "eligible_targets": sorted({r["target_id"] for r in eligible}, key=lambda s: s.encode("utf-8")),
        "selected_target": target,
        "candidate_ids": candidate_ids,
        "candidate_set_contract": CANDIDATE_SET_CONTRACT,
        "candidate_set_sha256": candidate_set_sha256,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", required=True, help="frozen eligibility.rows.tsv")
    parser.add_argument("--root", default=".", help="repository root for relative paths")
    parser.add_argument("--outdir", required=True, help="output directory")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    rows_path = Path(args.rows).resolve()

    with rows_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    try:
        payload = select(rows)
    except SelectionError as error:
        print(f"select_sf1_candidates: error: {error}", file=sys.stderr)
        return 2

    try:
        population_rel = rows_path.relative_to(root).as_posix()
    except ValueError:
        print("select_sf1_candidates: --rows must live under --root", file=sys.stderr)
        return 2
    payload["population"] = {
        "path": population_rel,
        "sha256": _sha256_file(rows_path),
    }
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    body = json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=True)
    selection_sha256 = hashlib.sha256(
        (body + "\n").encode("utf-8")
    ).hexdigest()
    payload["selection_sha256"] = selection_sha256
    final = json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=True) + "\n"
    (outdir / "selection.json").write_text(final, encoding="utf-8")
    (outdir / "selection.md").write_text(
        "\n".join(
            [
                "# R7-SF-1 candidate selection record",
                "",
                f"- contract: `{SELECTION_CONTRACT}`",
                f"- rule_id: `{RULE_ID}`",
                f"- population: `{population_rel}`",
                f"- population_sha256: `{payload['population']['sha256']}`",
                f"- field_map: `{json.dumps(FIELD_MAP)}`",
                f"- eligible_targets: `{payload['eligible_targets']}`",
                f"- selected_target: `{payload['selected_target']}`",
                f"- candidate_ids: `{payload['candidate_ids']}`",
                f"- candidate_set_sha256: `{payload['candidate_set_sha256']}`",
                f"- selection_sha256: `{selection_sha256}`",
                "",
                "selection_sha256 covers selection.json (indent=1, sort_keys=True, trailing newline)",
                "with the selection_sha256 key removed; file sha256 is reported in the bundle manifest.",
                "",
                "Selection uses only frozen eligibility and bytewise ids; no RMSD/score input.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(json.dumps(json.loads(final), indent=1, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
