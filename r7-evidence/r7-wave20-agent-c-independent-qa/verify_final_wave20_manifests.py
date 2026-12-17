#!/usr/bin/env python3
"""Final Wave 20 manifest recertification after MAIN finalization.

Certifies row-by-row the Wave 20 baseline, Agent A, Agent B, lifecycle, and
this Agent C evidence manifests. The MAIN integration manifest is observed
mid-finalization for information only and is never certified here.

The Agent C manifest is self-referential: it covers this script and the two
receipt files this script writes. Therefore its manifest sha256 is recorded as
SELF_NOT_EMBEDDED in the TSV and its final hash is reported separately to the
lead. After the final C manifest is regenerated, run `--check` (read-only) to
verify every row of that final manifest.
"""
from __future__ import annotations

import argparse
import hashlib
from datetime import datetime, timezone
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TSV = HERE / "final-wave20-manifest-checks.tsv"
TXT = HERE / "final-manifest-check.txt"
C_MANIFEST = "r7-evidence/r7-wave20-agent-c-independent-qa/FILE-SHA.tsv"
CERTIFIED = (
    ("r7-evidence/r7-wave20-baseline/FILE-SHA.tsv", "root-sha-bytes-path", False),
    (
        "r7-evidence/r7-wave20-agent-a-evidence-contract/FILE-SHA.tsv",
        "root-sha-bytes-path",
        False,
    ),
    (
        "r7-evidence/r7-wave20-agent-b-runtime-closure/FILE-SHA.tsv",
        "root-sha-bytes-path",
        False,
    ),
    (
        "r7-evidence/r7-sf1c-wave20-request-lifecycle/FILE-SHA.tsv",
        "root-sha-bytes-path",
        False,
    ),
    (C_MANIFEST, "root-sha-bytes-path", True),
)
INFO_MAIN = "r7-evidence/r7-wave20-main-integration/FILE-SHA.tsv"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_one(
    rel_manifest: str, layout: str, self_manifest: bool
) -> tuple[dict[str, object], list[str]]:
    manifest = REPO / rel_manifest
    problems: list[str] = []
    if not manifest.is_file():
        return (
            {
                "manifest_path": rel_manifest,
                "manifest_sha256": "SELF_NOT_EMBEDDED" if self_manifest else "MISSING",
                "format": layout,
                "row_count": 0,
                "matched": "false",
                "mismatched": 1,
                "status": "FAILED",
                "note": "manifest missing",
            },
            [f"{rel_manifest}: manifest missing"],
        )
    lines = manifest.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "sha256\tbytes\tpath":
        problems.append(f"{rel_manifest}: unexpected manifest header")
        lines = []
    rows = [line for line in lines[1:] if line.strip()]
    for number, line in enumerate(rows, 2):
        parts = line.split("\t")
        if len(parts) != 3:
            problems.append(f"{rel_manifest}:{number}: expected 3 columns")
            continue
        expected_sha, expected_bytes, rel_path = parts
        try:
            expected_bytes_int = int(expected_bytes)
        except ValueError:
            problems.append(f"{rel_manifest}:{number}: invalid byte count")
            continue
        target = REPO / rel_path
        if not target.is_file():
            problems.append(f"{rel_manifest}:{number}: missing {rel_path}")
            continue
        if sha256(target) != expected_sha:
            problems.append(f"{rel_manifest}:{number}: sha256 mismatch {rel_path}")
        if target.stat().st_size != expected_bytes_int:
            problems.append(f"{rel_manifest}:{number}: bytes mismatch {rel_path}")
    row: dict[str, object] = {
        "manifest_path": rel_manifest,
        "manifest_sha256": "SELF_NOT_EMBEDDED" if self_manifest else sha256(manifest),
        "format": layout,
        "row_count": len(rows),
        "matched": "true" if not problems else "false",
        "mismatched": len(problems),
        "status": "OK" if not problems else "FAILED",
        "note": (
            "self-referential: hash not embedded; final hash reported externally; "
            "verified read-only after final regeneration"
            if self_manifest
            else ""
        ),
    }
    return row, problems


def verify_info_main() -> tuple[dict[str, object], list[str]]:
    row, problems = verify_one(INFO_MAIN, "root-sha-bytes-path", False)
    row["note"] = (
        "observed mid-finalization, informational only; reviewer/MAIN verifies "
        "final manifest"
    )
    return row, problems


def build() -> tuple[list[dict[str, object]], list[str], dict[str, object], list[str]]:
    rows: list[dict[str, object]] = []
    problems: list[str] = []
    for rel, layout, self_manifest in CERTIFIED:
        row, row_problems = verify_one(rel, layout, self_manifest)
        rows.append(row)
        problems.extend(row_problems)
    main_row, main_problems = verify_info_main()
    return rows, problems, main_row, main_problems


def render(
    rows: list[dict[str, object]],
    problems: list[str],
    main_row: dict[str, object],
    main_problems: list[str],
) -> tuple[str, str, str]:
    checked = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    header = (
        "manifest_path\tmanifest_sha256\tformat\trow_count\tmatched\t"
        "mismatched\tstatus\tnote\n"
    )
    body = "".join(
        "\t".join(
            str(row[key])
            for key in (
                "manifest_path",
                "manifest_sha256",
                "format",
                "row_count",
                "matched",
                "mismatched",
                "status",
                "note",
            )
        )
        + "\n"
        for row in rows
    )
    tsv = header + body
    lines = [
        "Wave 20 Agent C final manifest recertification",
        f"checked_at_utc: {checked}",
        "scope: certified Wave 20 baseline, Agent A, Agent B, lifecycle, and C manifests",
        "historical: earlier 10-manifest/1,083-row check (wave19-manifest-checks.tsv) "
        "included lifecycle manifest e9770f68... and is superseded by this record",
        "self-reference: C manifest sha is SELF_NOT_EMBEDDED in these receipts; "
        "final C manifest hash is reported to the lead and verified read-only after "
        "final regeneration",
        "",
        "certified:",
    ]
    for row in rows:
        lines.append(
            f"{row['status']} rows={row['row_count']} matched={row['matched']} "
            f"mismatched={row['mismatched']} sha256={row['manifest_sha256']} "
            f"{row['manifest_path']}"
        )
    lines.extend(
        [
            "",
            "informational only (NOT C-certified):",
            f"{main_row['status']} rows={main_row['row_count']} "
            f"observed_sha256={main_row['manifest_sha256']} "
            f"{main_row['manifest_path']}",
            "note: observed mid-finalization, informational only; reviewer/MAIN "
            "verifies final manifest",
            "",
            f"certified_problems={len(problems)}",
            f"informational_main_problems={len(main_problems)}",
        ]
    )
    text = "\n".join(lines) + "\n"
    return tsv, text, checked


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="write receipt files")
    parser.add_argument("--check", action="store_true", help="verify only, write nothing")
    args = parser.parse_args()
    if not args.write and not args.check:
        args.write = True
    rows, problems, main_row, main_problems = build()
    tsv, text, checked = render(rows, problems, main_row, main_problems)
    if args.write:
        TSV.write_text(tsv, encoding="utf-8")
        TXT.write_text(text, encoding="utf-8")
        print(f"wrote {TSV.name} and {TXT.name} at {checked}")
    print(f"certified manifests={len(rows)} rows={sum(int(r['row_count']) for r in rows)}")
    print(f"certified_problems={len(problems)}")
    for row in rows:
        print(
            f"{row['status']} rows={row['row_count']} "
            f"sha256={row['manifest_sha256']} {row['manifest_path']}"
        )
    print(
        f"INFO_MAIN observed_sha256={main_row['manifest_sha256']} "
        f"rows={main_row['row_count']} problems={len(main_problems)} "
        "(observed mid-finalization, informational only; reviewer/MAIN verifies final manifest)"
    )
    for problem in problems:
        print(problem, file=sys.stderr)
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
