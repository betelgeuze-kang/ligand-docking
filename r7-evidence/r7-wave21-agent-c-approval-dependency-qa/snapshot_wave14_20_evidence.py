#!/usr/bin/env python3
"""Read-only integrity snapshot for Wave 14-20 evidence + Wave 21 baseline.

Scope: every directory directly under r7-evidence/ whose name contains
"wave14" through "wave20" (inclusive), plus the frozen Wave 21 baseline
directory. The script compares the Wave 14-19 subset against the frozen
Wave 20 independent-QA snapshot and verifies the Wave 21 baseline manifest.
It fails closed if any old evidence file was changed, removed, or added.

Usage:
  python3 snapshot_wave14_20_evidence.py           # write this directory's snapshot
  python3 snapshot_wave14_20_evidence.py --check   # verify against saved snapshot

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
WAVE20_REFERENCE = (
    EVIDENCE
    / "r7-wave20-agent-c-independent-qa"
    / "evidence-integrity-snapshot.json"
)
WAVE21_BASELINE = EVIDENCE / "r7-wave21-baseline"
WAVE21_BASELINE_MANIFEST = WAVE21_BASELINE / "FILE-SHA.tsv"
SCHEMA = "r7-wave21-evidence-integrity-snapshot/1.0.0"
OLD_WAVES = range(14, 20)
ALL_WAVES = range(14, 21)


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


def evidence_dirs(waves: range, *, include_baseline: bool = False) -> list[Path]:
    found = {
        path
        for path in EVIDENCE.iterdir()
        if path.is_dir() and any(f"wave{wave}" in path.name for wave in waves)
    }
    if include_baseline and WAVE21_BASELINE.is_dir():
        found.add(WAVE21_BASELINE)
    return sorted(found)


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


def baseline_manifest_check() -> dict:
    if not WAVE21_BASELINE_MANIFEST.is_file():
        return {
            "path": WAVE21_BASELINE_MANIFEST.relative_to(REPO).as_posix(),
            "exists": False,
            "matches": False,
            "row_count": 0,
            "problems": ["manifest_missing"],
        }
    lines = WAVE21_BASELINE_MANIFEST.read_text(encoding="utf-8").splitlines()
    problems: list[str] = []
    rows: list[list[str]] = []
    if not lines or lines[0] != "sha256\tbytes\tpath":
        problems.append("unexpected_header")
    else:
        for number, line in enumerate(lines[1:], 2):
            parts = line.split("\t")
            if len(parts) != 3:
                problems.append(f"line_{number}_columns")
                continue
            expected_sha, expected_bytes, rel_path = parts
            target = REPO / rel_path
            if not target.is_file():
                problems.append(f"missing:{rel_path}")
                continue
            if sha256_file(target) != expected_sha:
                problems.append(f"sha_mismatch:{rel_path}")
            try:
                size_ok = target.stat().st_size == int(expected_bytes)
            except ValueError:
                size_ok = False
            if not size_ok:
                problems.append(f"bytes_mismatch:{rel_path}")
            rows.append(parts)
    return {
        "path": WAVE21_BASELINE_MANIFEST.relative_to(REPO).as_posix(),
        "exists": True,
        "manifest_sha256": sha256_file(WAVE21_BASELINE_MANIFEST),
        "row_count": len(rows),
        "matches": not problems,
        "problems": problems,
    }


def reference_comparison() -> dict:
    if not WAVE20_REFERENCE.is_file():
        return {
            "path": WAVE20_REFERENCE.relative_to(REPO).as_posix(),
            "exists": False,
            "matches": False,
            "differences": [{"kind": "reference_missing"}],
        }
    old = json.loads(WAVE20_REFERENCE.read_text(encoding="utf-8"))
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
        "path": WAVE20_REFERENCE.relative_to(REPO).as_posix(),
        "exists": True,
        "sha256": sha256_file(WAVE20_REFERENCE),
        "schema": old.get("schema"),
        "overall_manifest_sha256": old.get("overall_manifest_sha256"),
        "scope": old.get("scope"),
        "matches": matches,
        "differences": differences,
    }


def build_snapshot() -> dict:
    directories = evidence_dirs(ALL_WAVES, include_baseline=True)
    directory_rows, file_rows = collect(directories)
    return {
        "schema": SCHEMA,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": {
            "rule": (
                "r7-evidence/* directories whose name contains "
                "wave14..wave20 (inclusive), plus r7-wave21-baseline"
            ),
            "directory_count": len(directories),
            "file_count": len(file_rows),
            "total_bytes": sum(row["bytes"] for row in file_rows),
        },
        "digest_algorithm": "sha256 over sorted 'sha256\\tbytes\\tpath\\n' rows",
        "overall_manifest_sha256": digest_rows(file_rows),
        "reference_wave14_19_snapshot": reference_comparison(),
        "wave21_baseline_manifest": baseline_manifest_check(),
        "directories": directory_rows,
        "files": file_rows,
    }


def summary(snapshot: dict, expected: dict | None = None) -> dict:
    result = {
        "directories": snapshot["scope"]["directory_count"],
        "files": snapshot["scope"]["file_count"],
        "total_bytes": snapshot["scope"]["total_bytes"],
        "overall_manifest_sha256": snapshot["overall_manifest_sha256"],
        "wave14_19_matches_wave20_snapshot": snapshot[
            "reference_wave14_19_snapshot"
        ]["matches"],
        "wave21_baseline_rows": snapshot["wave21_baseline_manifest"]["row_count"],
        "wave21_baseline_matches": snapshot["wave21_baseline_manifest"]["matches"],
    }
    if expected is not None:
        result["expected_overall_manifest_sha256"] = expected.get(
            "overall_manifest_sha256"
        )
    return result


def main() -> int:
    snapshot = build_snapshot()
    ok_extra = (
        snapshot["reference_wave14_19_snapshot"]["matches"]
        and snapshot["wave21_baseline_manifest"]["matches"]
    )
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
        out = summary(snapshot, expected)
        out["ok"] = ok
        print(json.dumps(out, sort_keys=True))
        return 0 if ok and ok_extra else 1
    OUT.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    out = summary(snapshot)
    out["written"] = OUT.relative_to(REPO).as_posix()
    print(json.dumps(out, sort_keys=True))
    return 0 if ok_extra else 1


if __name__ == "__main__":
    raise SystemExit(main())
