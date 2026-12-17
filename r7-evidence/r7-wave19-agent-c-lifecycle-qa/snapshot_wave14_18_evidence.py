#!/usr/bin/env python3
"""Snapshot Wave 14-18 evidence files for Wave 19 read-only integrity checks.

Usage:
  python3 snapshot_wave14_18_evidence.py            # write snapshot
  python3 snapshot_wave14_18_evidence.py --check    # verify against snapshot

Only reads existing r7-evidence/r7-wave14..18* directories. Writes only to
this script's directory (unless --check, which writes nothing).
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
WAVES = range(14, 19)
SCHEMA = "r7-wave19-evidence-integrity-snapshot/1.0.0"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def digest_rows(rows: list[dict]) -> str:
    payload = "".join(
        f"{row['sha256']}\t{row['bytes']}\t{row['path']}\n" for row in rows
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_snapshot() -> dict:
    dirs = sorted(
        p
        for p in EVIDENCE.iterdir()
        if p.is_dir() and any(f"wave{w}" in p.name for w in WAVES)
    )
    directories = []
    files = []
    for directory in dirs:
        rows = []
        for path in sorted(p for p in directory.rglob("*") if p.is_file()):
            rel = path.relative_to(REPO).as_posix()
            row = {
                "path": rel,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            rows.append(row)
            files.append(row)
        directories.append(
            {
                "directory": directory.relative_to(REPO).as_posix(),
                "file_count": len(rows),
                "total_bytes": sum(row["bytes"] for row in rows),
                "manifest_sha256": digest_rows(rows),
            }
        )
    files.sort(key=lambda row: row["path"])
    return {
        "schema": SCHEMA,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": {
            "rule": "r7-evidence/* directories whose name contains wave14..wave18 (inclusive)",
            "excluded": [
                "r7-evidence/r7-wave19-*",
                "r7-evidence/r7-evidence-* (none)",
                "all non-evidence files",
            ],
            "directory_count": len(directories),
            "file_count": len(files),
            "total_bytes": sum(row["bytes"] for row in files),
        },
        "digest_algorithm": "sha256 over sorted 'sha256\\tbytes\\tpath\\n' rows",
        "overall_manifest_sha256": digest_rows(files),
        "directories": directories,
        "files": files,
    }


def main() -> int:
    snapshot = build_snapshot()
    if "--check" in sys.argv:
        if not OUT.exists():
            print("snapshot missing", file=sys.stderr)
            return 2
        expected = json.loads(OUT.read_text(encoding="utf-8"))
        ok = (
            expected.get("schema") == snapshot["schema"]
            and expected.get("scope") == snapshot["scope"]
            and expected.get("directories") == snapshot["directories"]
            and expected.get("files") == snapshot["files"]
            and expected.get("overall_manifest_sha256")
            == snapshot["overall_manifest_sha256"]
        )
        print(
            json.dumps(
                {
                    "ok": ok,
                    "overall_manifest_sha256": snapshot["overall_manifest_sha256"],
                    "expected_overall_manifest_sha256": expected.get(
                        "overall_manifest_sha256"
                    ),
                    "files": snapshot["scope"]["file_count"],
                    "directories": snapshot["scope"]["directory_count"],
                },
                sort_keys=True,
            )
        )
        return 0 if ok else 1
    OUT.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "written": OUT.relative_to(REPO).as_posix(),
                "overall_manifest_sha256": snapshot["overall_manifest_sha256"],
                "files": snapshot["scope"]["file_count"],
                "directories": snapshot["scope"]["directory_count"],
                "total_bytes": snapshot["scope"]["total_bytes"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
