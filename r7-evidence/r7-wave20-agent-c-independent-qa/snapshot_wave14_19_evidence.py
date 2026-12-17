#!/usr/bin/env python3
"""Read-only integrity snapshot for Wave 14-19 evidence (Wave 20 Agent C Phase 1).

Scope: every directory directly under r7-evidence/ whose name contains
"wave14" through "wave19". The script also compares the Wave 14-18 subset
against the frozen Wave 19 independent-QA snapshot and fails closed if any
old evidence file was changed, removed, or added.

Usage:
  python3 snapshot_wave14_19_evidence.py           # write this directory's snapshot
  python3 snapshot_wave14_19_evidence.py --check   # verify against saved snapshot

Only reads repository evidence. Writes only evidence-integrity-snapshot.json in
this script's directory (never with --check).
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
EVIDENCE = REPO / "r7-evidence"
OUT = HERE / "evidence-integrity-snapshot.json"
WAVE19_REFERENCE = (
    EVIDENCE
    / "r7-wave19-agent-c-lifecycle-qa"
    / "evidence-integrity-snapshot.json"
)
SCHEMA = "r7-wave20-evidence-integrity-snapshot/1.0.0"
OLD_WAVES = range(14, 19)
ALL_WAVES = range(14, 20)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def digest_rows(rows: list[dict]) -> str:
    payload = "".join(
        f"{row['sha256']}\t{row['bytes']}\t{row['path']}\n" for row in rows
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def evidence_dirs(waves: range) -> list[Path]:
    return sorted(
        path
        for path in EVIDENCE.iterdir()
        if path.is_dir() and any(f"wave{wave}" in path.name for wave in waves)
    )


def collect(directories: list[Path]) -> tuple[list[dict], list[dict]]:
    directory_rows: list[dict] = []
    file_rows: list[dict] = []
    for directory in directories:
        rows: list[dict] = []
        for path in sorted(p for p in directory.rglob("*") if p.is_file()):
            row = {
                "path": path.relative_to(REPO).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            rows.append(row)
            file_rows.append(row)
        directory_rows.append(
            {
                "directory": directory.relative_to(REPO).as_posix(),
                "file_count": len(rows),
                "total_bytes": sum(row["bytes"] for row in rows),
                "manifest_sha256": digest_rows(rows),
            }
        )
    file_rows.sort(key=lambda row: row["path"])
    return directory_rows, file_rows


def reference_comparison() -> dict:
    if not WAVE19_REFERENCE.is_file():
        return {
            "path": WAVE19_REFERENCE.relative_to(REPO).as_posix(),
            "exists": False,
            "matches": False,
            "differences": [{"kind": "reference_missing"}],
        }
    old = json.loads(WAVE19_REFERENCE.read_text(encoding="utf-8"))
    old_files = {row["path"]: row for row in old.get("files", [])}
    old_dirs = {row["directory"] for row in old.get("directories", [])}
    current_dirs = evidence_dirs(OLD_WAVES)
    _, current_files = collect(current_dirs)
    current_map = {row["path"]: row for row in current_files}
    differences: list[dict] = []
    for path in sorted(set(old_files) - set(current_map)):
        differences.append({"kind": "missing", "path": path})
    for path in sorted(set(current_map) - set(old_files)):
        differences.append({"kind": "extra", "path": path})
    for path in sorted(set(old_files) & set(current_map)):
        before = old_files[path]
        after = current_map[path]
        if before["sha256"] != after["sha256"] or before["bytes"] != after["bytes"]:
            differences.append(
                {
                    "kind": "changed",
                    "path": path,
                    "old_sha256": before["sha256"],
                    "old_bytes": before["bytes"],
                    "new_sha256": after["sha256"],
                    "new_bytes": after["bytes"],
                }
            )
    current_dir_names = {path.relative_to(REPO).as_posix() for path in current_dirs}
    for directory in sorted(old_dirs - current_dir_names):
        differences.append({"kind": "directory_missing", "directory": directory})
    for directory in sorted(current_dir_names - old_dirs):
        differences.append({"kind": "directory_extra", "directory": directory})
    matches = (
        not differences
        and old.get("overall_manifest_sha256") == digest_rows(current_files)
        and old.get("scope", {}).get("directory_count") == len(current_dirs)
        and old.get("scope", {}).get("file_count") == len(current_files)
    )
    return {
        "path": WAVE19_REFERENCE.relative_to(REPO).as_posix(),
        "exists": True,
        "sha256": sha256_file(WAVE19_REFERENCE),
        "schema": old.get("schema"),
        "overall_manifest_sha256": old.get("overall_manifest_sha256"),
        "scope": old.get("scope"),
        "matches": matches,
        "differences": differences,
    }


def build_snapshot() -> dict:
    directories = evidence_dirs(ALL_WAVES)
    directory_rows, file_rows = collect(directories)
    return {
        "schema": SCHEMA,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": {
            "rule": (
                "r7-evidence/* directories whose name contains "
                "wave14..wave19 (inclusive)"
            ),
            "directory_count": len(directories),
            "file_count": len(file_rows),
            "total_bytes": sum(row["bytes"] for row in file_rows),
        },
        "digest_algorithm": "sha256 over sorted 'sha256\\tbytes\\tpath\\n' rows",
        "overall_manifest_sha256": digest_rows(file_rows),
        "reference_wave19_snapshot": reference_comparison(),
        "directories": directory_rows,
        "files": file_rows,
    }


def main() -> int:
    snapshot = build_snapshot()
    if "--check" in sys.argv:
        if not OUT.is_file():
            print("snapshot missing", file=sys.stderr)
            return 2
        expected = json.loads(OUT.read_text(encoding="utf-8"))
        comparable = dict(snapshot)
        comparable.pop("generated_at_utc", None)
        expected_comparable = dict(expected)
        expected_comparable.pop("generated_at_utc", None)
        ok = comparable == expected_comparable
        summary = {
            "ok": ok,
            "directories": snapshot["scope"]["directory_count"],
            "files": snapshot["scope"]["file_count"],
            "total_bytes": snapshot["scope"]["total_bytes"],
            "overall_manifest_sha256": snapshot["overall_manifest_sha256"],
            "expected_overall_manifest_sha256": expected.get(
                "overall_manifest_sha256"
            ),
            "wave14_18_matches_wave19_snapshot": snapshot[
                "reference_wave19_snapshot"
            ]["matches"],
        }
        print(json.dumps(summary, sort_keys=True))
        return 0 if ok and summary["wave14_18_matches_wave19_snapshot"] else 1
    OUT.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "written": OUT.relative_to(REPO).as_posix(),
                "directories": snapshot["scope"]["directory_count"],
                "files": snapshot["scope"]["file_count"],
                "total_bytes": snapshot["scope"]["total_bytes"],
                "overall_manifest_sha256": snapshot["overall_manifest_sha256"],
                "wave14_18_matches_wave19_snapshot": snapshot[
                    "reference_wave19_snapshot"
                ]["matches"],
            },
            sort_keys=True,
        )
    )
    return 0 if snapshot["reference_wave19_snapshot"]["matches"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
