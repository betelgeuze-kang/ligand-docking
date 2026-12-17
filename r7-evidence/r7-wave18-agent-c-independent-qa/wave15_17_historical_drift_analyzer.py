#!/usr/bin/env python3
"""Read-only Wave15/16/17 historical manifest classification for Wave18 Agent C.

Historical manifests (Wave15, Wave16, Wave17 agent and baseline evidence) are
treated as frozen recording-time pins. This script never edits them or their
recorded hashes. It answers two separate questions for every historical
manifest entry:

1. Are the historical evidence files still present and byte-identical to the
   digest recorded in that manifest?
2. Which non-evidence paths (product source, tests, tools, docs) still match
   the historical recording, and which are HISTORICAL_SOURCE_DRIFT against the
   current Wave18 worktree?

It also snapshots every file in each historical evidence directory (including
self-excluded manifests and unlisted files) so evidence modification or
removal after the fact is visible. It writes only to the explicitly supplied
--out-dir.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
WAVES = ("wave15", "wave16", "wave17")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def role(path: str) -> str:
    if path.startswith("r7-evidence/"):
        return "evidence"
    if path.startswith("betelgeuze_engine_v2/"):
        return "product_source"
    if path.startswith("tests/"):
        return "test"
    if path.startswith("tools/"):
        return "tool"
    if path.startswith("docs/"):
        return "doc"
    if path in ("pyproject.toml", "pytest.ini", "conftest.py"):
        return "config"
    return "other"


def parse_manifest(path: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        # Historical manifests use either tabs or runs of spaces (some use
        # sha256<TAB>bytes<TAB>path and some sha256<space>path).
        parts = line.split()
        head = parts[0].strip()
        if len(head) != 64 or any(c not in "0123456789abcdef" for c in head):
            continue
        if len(parts) < 2:
            continue
        rows.append((head, parts[-1].strip()))
    return rows


def discover_manifests(root: Path) -> list[tuple[str, Path, str]]:
    found: list[tuple[str, Path, str]] = []
    for wave in WAVES:
        patterns = [
            f"r7-evidence/r7-{wave}-*",
            f"r7-evidence/r7-sf1c-{wave}-*",
        ]
        directories: set[Path] = set()
        for pattern in patterns:
            for path in sorted(root.glob(pattern)):
                if path.is_dir() and (path / "FILE-SHA.tsv").is_file():
                    directories.add(path)
        for directory in sorted(directories):
            found.append((wave, directory, str(directory.relative_to(root))))
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument(
        "--out-dir",
        default=str(Path(__file__).resolve().parent),
    )
    args = parser.parse_args()
    root = Path(args.root).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    classification: list[dict[str, Any]] = []
    preservation: list[dict[str, Any]] = []
    manifests_out: dict[str, Any] = {}
    summary: dict[str, Any] = {
        "schema": "r7-sf1c-wave18-wave15-17-historical-drift/1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "classification_vocabulary": [
            "EVIDENCE_PRESERVED",
            "CURRENT_SOURCE_MATCH",
            "HISTORICAL_SOURCE_DRIFT",
            "MISSING",
        ],
        "preservation_vocabulary": [
            "PRESERVED_LISTED",
            "PRESENT_SELF_EXCLUDED_MANIFEST",
            "PRESENT_UNLISTED",
            "MISSING_FROM_ENTRY_LIST",
            "MODIFIED_AFTER_RECORDING",
        ],
        "note": (
            "Wave15/16/17 manifests are treated as frozen historical evidence "
            "pins. No historical manifest, evidence file, or recorded hash is "
            "rewritten or re-pinned; all source drift below is reported as "
            "historical observation only."
        ),
        "manifests": manifests_out,
    }

    for wave, directory, rel_dir in discover_manifests(root):
        manifest_path = directory / "FILE-SHA.tsv"
        manifest_rel = str(manifest_path.relative_to(root))
        manifest_sha = sha256(manifest_path)
        rows = parse_manifest(manifest_path)
        listed = {path for _digest, path in rows}
        entry_out: list[dict[str, Any]] = []
        counts = {
            "entry_count": len(rows),
            "evidence_entries": 0,
            "evidence_preserved": 0,
            "evidence_missing_or_modified": 0,
            "non_evidence_entries": 0,
            "current_source_match": 0,
            "historical_source_drift": 0,
            "missing": 0,
        }
        for recorded, rel_path in rows:
            path = root / rel_path
            entry_role = role(rel_path)
            current = sha256(path) if path.is_file() else None
            matches = current == recorded
            if current is None:
                cls = "MISSING"
                counts["missing"] += 1
            elif matches:
                cls = (
                    "EVIDENCE_PRESERVED"
                    if entry_role == "evidence"
                    else "CURRENT_SOURCE_MATCH"
                )
            else:
                cls = "HISTORICAL_SOURCE_DRIFT"
            if entry_role == "evidence":
                counts["evidence_entries"] += 1
                if cls == "EVIDENCE_PRESERVED":
                    counts["evidence_preserved"] += 1
                else:
                    counts["evidence_missing_or_modified"] += 1
            else:
                counts["non_evidence_entries"] += 1
                if cls == "CURRENT_SOURCE_MATCH":
                    counts["current_source_match"] += 1
                elif cls == "HISTORICAL_SOURCE_DRIFT":
                    counts["historical_source_drift"] += 1
            record = {
                "wave": wave,
                "manifest_directory": rel_dir,
                "manifest_path": manifest_rel,
                "manifest_sha256": manifest_sha,
                "path": rel_path,
                "role": entry_role,
                "recorded_sha256": recorded,
                "current_sha256": current,
                "current_bytes": path.stat().st_size if path.is_file() else None,
                "classification": cls,
            }
            classification.append(record)
            entry_out.append(record)

        directory_rows: list[dict[str, Any]] = []
        for path in sorted(p for p in directory.rglob("*") if p.is_file()):
            rel_path = str(path.relative_to(root))
            current = sha256(path)
            is_manifest = path == manifest_path
            is_listed = rel_path in listed
            if is_manifest:
                state = "PRESENT_SELF_EXCLUDED_MANIFEST"
            elif is_listed:
                recorded = next(
                    digest for digest, rel in rows if rel == rel_path
                )
                state = (
                    "PRESERVED_LISTED"
                    if current == recorded
                    else "MODIFIED_AFTER_RECORDING"
                )
            else:
                state = "PRESENT_UNLISTED"
            record = {
                "wave": wave,
                "manifest_directory": rel_dir,
                "path": rel_path,
                "current_sha256": current,
                "current_bytes": path.stat().st_size,
                "listed_in_manifest": is_listed,
                "is_manifest_file": is_manifest,
                "preservation_state": state,
            }
            preservation.append(record)
            directory_rows.append(record)
        # Recorded evidence entries that do not exist on disk at all.
        for recorded, rel_path in rows:
            if role(rel_path) == "evidence" and not (root / rel_path).is_file():
                directory_rows.append(
                    {
                        "wave": wave,
                        "manifest_directory": rel_dir,
                        "path": rel_path,
                        "current_sha256": None,
                        "current_bytes": None,
                        "listed_in_manifest": True,
                        "is_manifest_file": False,
                        "preservation_state": "MISSING_FROM_ENTRY_LIST",
                    }
                )

        manifests_out[rel_dir] = {
            "wave": wave,
            "manifest_path": manifest_rel,
            "manifest_sha256": manifest_sha,
            "manifest_bytes": manifest_path.stat().st_size,
            "entry_count": len(rows),
            "counts": counts,
            "entries": entry_out,
            "directory_files": directory_rows,
        }

    all_evidence = [r for r in classification if r["role"] == "evidence"]
    all_non_evidence = [r for r in classification if r["role"] != "evidence"]
    drift_paths = sorted(
        {
            r["path"]
            for r in all_non_evidence
            if r["classification"] == "HISTORICAL_SOURCE_DRIFT"
        }
    )
    missing_paths = sorted(
        {r["path"] for r in classification if r["classification"] == "MISSING"}
    )
    modified_evidence = sorted(
        {
            r["path"]
            for r in preservation
            if r["preservation_state"] in ("MODIFIED_AFTER_RECORDING", "MISSING_FROM_ENTRY_LIST")
        }
    )
    unlisted_files = sorted(
        {r["path"] for r in preservation if r["preservation_state"] == "PRESENT_UNLISTED"}
    )
    summary["totals"] = {
        "manifest_count": len(manifests_out),
        "entry_count": len(classification),
        "evidence_entries": len(all_evidence),
        "evidence_preserved": sum(
            1 for r in all_evidence if r["classification"] == "EVIDENCE_PRESERVED"
        ),
        "evidence_missing_or_modified": sum(
            1 for r in all_evidence if r["classification"] != "EVIDENCE_PRESERVED"
        ),
        "non_evidence_entries": len(all_non_evidence),
        "current_source_match": sum(
            1 for r in all_non_evidence if r["classification"] == "CURRENT_SOURCE_MATCH"
        ),
        "historical_source_drift": sum(
            1 for r in all_non_evidence if r["classification"] == "HISTORICAL_SOURCE_DRIFT"
        ),
        "missing": len(missing_paths),
        "modified_or_missing_historical_evidence": modified_evidence,
        "unlisted_historical_directory_files": unlisted_files,
        "unique_historical_source_drift_paths": drift_paths,
        "unique_missing_paths": missing_paths,
        "per_wave": {
            wave: {
                "manifest_count": sum(
                    1 for m in manifests_out.values() if m["wave"] == wave
                ),
                "evidence_entries": sum(
                    1 for r in all_evidence if r["wave"] == wave
                ),
                "evidence_preserved": sum(
                    1
                    for r in all_evidence
                    if r["wave"] == wave
                    and r["classification"] == "EVIDENCE_PRESERVED"
                ),
                "current_source_match": sum(
                    1
                    for r in all_non_evidence
                    if r["wave"] == wave
                    and r["classification"] == "CURRENT_SOURCE_MATCH"
                ),
                "historical_source_drift": sum(
                    1
                    for r in all_non_evidence
                    if r["wave"] == wave
                    and r["classification"] == "HISTORICAL_SOURCE_DRIFT"
                ),
            }
            for wave in WAVES
        },
    }
    summary["historical_source_drift_paths"] = drift_paths

    (out_dir / "wave15-17-historical-drift.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    tsv_header = (
        "wave\tmanifest_directory\tpath\trole\trecorded_sha256\t"
        "current_sha256\tclassification\n"
    )
    (out_dir / "wave15-17-historical-drift.tsv").write_text(
        tsv_header
        + "".join(
            "\t".join(
                [
                    r["wave"],
                    r["manifest_directory"],
                    r["path"],
                    r["role"],
                    r["recorded_sha256"],
                    r["current_sha256"] or "",
                    r["classification"],
                ]
            )
            + "\n"
            for r in classification
        ),
        encoding="utf-8",
    )
    pres_header = (
        "wave\tmanifest_directory\tpath\tlisted_in_manifest\tis_manifest_file\t"
        "current_sha256\tpreservation_state\n"
    )
    (out_dir / "wave15-17-evidence-preservation.tsv").write_text(
        pres_header
        + "".join(
            "\t".join(
                [
                    r["wave"],
                    r["manifest_directory"],
                    r["path"],
                    str(r["listed_in_manifest"]).lower(),
                    str(r["is_manifest_file"]).lower(),
                    r["current_sha256"] or "",
                    r["preservation_state"],
                ]
            )
            + "\n"
            for r in preservation
        ),
        encoding="utf-8",
    )

    print(
        json.dumps(
            {
                "ok": True,
                "out_dir": str(out_dir),
                "totals": summary["totals"],
                "drift_paths": drift_paths,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
