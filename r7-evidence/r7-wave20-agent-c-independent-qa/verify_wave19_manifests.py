#!/usr/bin/env python3
"""Verify frozen Wave 19 evidence manifests, Wave 20 baseline, and Wave 20 peer manifests.

Read-only except for its own wave19-manifest-checks.tsv output in this script's directory.
Supports the two manifest layouts used by Wave 19/20:
- `sha256<TAB>path` with paths relative to the manifest directory (Agent A);
- `sha256<TAB>bytes<TAB>path` with repository-root-relative paths.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OUT = HERE / "wave19-manifest-checks.tsv"
CHECKS = (
    (
        "r7-evidence/r7-sf1c-wave19-request-lifecycle/FILE-SHA.tsv",
        "root-sha-bytes-path",
    ),
    (
        "r7-evidence/r7-wave19-agent-a-closure-criteria/FILE-SHA.tsv",
        "relative-sha-path",
    ),
    (
        "r7-evidence/r7-wave19-agent-b-runtime-readiness/FILE-SHA.tsv",
        "root-sha-bytes-path",
    ),
    (
        "r7-evidence/r7-wave19-agent-c-lifecycle-qa/FILE-SHA.tsv",
        "root-sha-bytes-path",
    ),
    (
        "r7-evidence/r7-wave19-baseline/FILE-SHA.tsv",
        "root-sha-bytes-path",
    ),
    (
        "r7-evidence/r7-wave19-main-integration/FILE-SHA.tsv",
        "root-sha-bytes-path",
    ),
    (
        "r7-evidence/r7-wave20-baseline/FILE-SHA.tsv",
        "root-sha-bytes-path",
    ),
    (
        "r7-evidence/r7-wave20-agent-a-evidence-contract/FILE-SHA.tsv",
        "root-sha-bytes-path",
    ),
    (
        "r7-evidence/r7-wave20-agent-b-runtime-closure/FILE-SHA.tsv",
        "root-sha-bytes-path",
    ),
    (
        "r7-evidence/r7-sf1c-wave20-request-lifecycle/FILE-SHA.tsv",
        "root-sha-bytes-path",
    ),
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_one(rel_manifest: str, layout: str) -> tuple[dict, list[str]]:
    manifest = REPO / rel_manifest
    lines = manifest.read_text(encoding="utf-8").splitlines()
    if not lines or not lines[0].startswith("sha256\t"):
        raise RuntimeError(f"unexpected manifest header: {rel_manifest}")
    problems: list[str] = []
    rows = lines[1:]
    for number, line in enumerate(rows, 2):
        if not line.strip():
            continue
        parts = line.split("\t")
        if layout == "relative-sha-path":
            if len(parts) != 2:
                problems.append(f"{rel_manifest}:{number}: expected 2 columns")
                continue
            expected_sha, rel_path = parts
            target = manifest.parent / rel_path
            expected_bytes = None
        elif layout == "root-sha-bytes-path":
            if len(parts) != 3:
                problems.append(f"{rel_manifest}:{number}: expected 3 columns")
                continue
            expected_sha, expected_bytes, rel_path = parts
            expected_bytes = int(expected_bytes)
            target = REPO / rel_path
        else:
            raise RuntimeError(f"unknown layout: {layout}")
        if not target.is_file():
            problems.append(f"{rel_manifest}:{number}: missing {rel_path}")
            continue
        actual_sha = sha256_file(target)
        actual_bytes = target.stat().st_size
        if actual_sha != expected_sha:
            problems.append(f"{rel_manifest}:{number}: sha256 mismatch {rel_path}")
        if expected_bytes is not None and actual_bytes != expected_bytes:
            problems.append(f"{rel_manifest}:{number}: bytes mismatch {rel_path}")
    row = {
        "manifest_path": rel_manifest,
        "manifest_sha256": sha256_file(manifest),
        "format": layout,
        "row_count": len([line for line in rows if line.strip()]),
        "matched": "true" if not problems else "false",
        "mismatched": len(problems),
        "status": "OK" if not problems else "FAILED",
    }
    return row, problems


def main() -> int:
    rows = []
    all_problems: list[str] = []
    for rel_manifest, layout in CHECKS:
        row, problems = verify_one(rel_manifest, layout)
        rows.append(row)
        all_problems.extend(problems)
    header = (
        "manifest_path\tmanifest_sha256\tformat\trow_count\tmatched\t"
        "mismatched\tstatus\n"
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
            )
        )
        + "\n"
        for row in rows
    )
    OUT.write_text(header + body, encoding="utf-8")
    print(f"manifests={len(rows)} rows={sum(row['row_count'] for row in rows)}")
    for row in rows:
        print(
            f"{row['status']} {row['row_count']:4d} {row['manifest_sha256']} "
            f"{row['manifest_path']}"
        )
    for problem in all_problems:
        print(problem, file=sys.stderr)
    return 0 if not all_problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
