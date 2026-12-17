#!/usr/bin/env python3
"""Read-only Wave15 historical manifest drift classification for Wave17 Agent C.

The Wave15 manifests are historical evidence pins.  This script never edits
them and never rewrites their pins.  It separates two questions:

1. Are the historical Wave15 evidence files themselves still present and
   byte-identical to the hashes recorded in their own FILE-SHA.tsv?
2. Which non-evidence paths recorded by those manifests (product source,
   tests, tools, docs) still match the Wave15 recording, and which are
   HISTORICAL_SOURCE_DRIFT against the current Wave17 worktree?

The script only reads files.  It writes its reports under the explicitly
supplied --out-dir (the Wave17 Agent C evidence directory).
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]

MANIFESTS = {
    "agent-a-data-contract": {
        "agent": "Wave15 Agent A (data contract)",
        "manifest": "r7-evidence/r7-wave15-agent-a-data-contract/FILE-SHA.tsv",
        "directory": "r7-evidence/r7-wave15-agent-a-data-contract",
        # Wave16 Agent A audit-report.json records this historical pin.
        "external_manifest_pin": (
            "3803d2a286016b47403ee07d34f0a1d7a2cbd8d2db34a2ba8efb1e7d305f1698"
        ),
        "external_manifest_pin_source": (
            "r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json"
        ),
    },
    "agent-b-execution-control": {
        "agent": "Wave15 Agent B (execution control)",
        "manifest": "r7-evidence/r7-wave15-agent-b-execution-control/FILE-SHA.tsv",
        "directory": "r7-evidence/r7-wave15-agent-b-execution-control",
        "external_manifest_pin": None,
        "external_manifest_pin_source": None,
    },
    "agent-c-independent-qa": {
        "agent": "Wave15 Agent C (independent QA)",
        "manifest": "r7-evidence/r7-wave15-agent-c-independent-qa/FILE-SHA.tsv",
        "directory": "r7-evidence/r7-wave15-agent-c-independent-qa",
        "external_manifest_pin": None,
        "external_manifest_pin_source": None,
    },
    "main-integration": {
        "agent": "Wave15 MAIN integration",
        "manifest": "r7-evidence/r7-wave15-main-integration/FILE-SHA.tsv",
        "directory": "r7-evidence/r7-wave15-main-integration",
        "external_manifest_pin": "2e4fcb85888289e2ad638c20d250f55092f8aabc9479a1197542d92edd0b251e",
        "external_manifest_pin_source": "current Wave17 worktree (no earlier external pin found)",
    },
    "request-revalidation": {
        "agent": "Wave15 SF-1C request revalidation",
        "manifest": "r7-evidence/r7-sf1c-wave15-request-revalidation/FILE-SHA.tsv",
        "directory": "r7-evidence/r7-sf1c-wave15-request-revalidation",
        "external_manifest_pin": None,
        "external_manifest_pin_source": None,
    },
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _role(path: str) -> str:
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
    return "other"


def _parse_manifest(path: Path) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        head = parts[0].strip()
        if len(head) != 64 or any(c not in "0123456789abcdef" for c in head):
            # Header row (sha256/path, sha256/bytes/path, sha256/files).
            continue
        if len(parts) < 2:
            continue
        rows.append((head, parts[-1].strip()))
    return rows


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

    classifications: list[dict[str, Any]] = []
    preservation: list[dict[str, Any]] = []
    summary: dict[str, Any] = {
        "schema": "r7-sf1c-wave17-wave15-historical-drift/1.0.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "classification_vocabulary": [
            "EVIDENCE_PRESERVED",
            "CURRENT_SOURCE_MATCH",
            "HISTORICAL_SOURCE_DRIFT",
            "MISSING",
        ],
        "note": (
            "Wave15 manifests are treated as frozen historical evidence pins; "
            "no historical manifest is rewritten or re-pinned."
        ),
        "manifests": {},
    }

    for key, meta in MANIFESTS.items():
        manifest_path = root / meta["manifest"]
        directory = root / meta["directory"]
        manifest_sha = _sha256(manifest_path)
        rows = _parse_manifest(manifest_path)
        listed = {path for _digest, path in rows}
        external_pin = meta["external_manifest_pin"]
        manifest_entry: dict[str, Any] = {
            "agent": meta["agent"],
            "manifest_path": meta["manifest"],
            "manifest_current_sha256": manifest_sha,
            "manifest_current_bytes": manifest_path.stat().st_size,
            "manifest_external_pin": external_pin,
            "manifest_external_pin_source": meta["external_manifest_pin_source"],
            "manifest_matches_external_pin": (
                manifest_sha == external_pin if external_pin else None
            ),
            "entry_count": len(rows),
            "entries": [],
        }
        for recorded, rel_path in rows:
            path = root / rel_path
            role = _role(rel_path)
            current = _sha256(path) if path.is_file() else None
            matches = current == recorded
            if current is None:
                classification = "MISSING"
            elif matches:
                classification = (
                    "EVIDENCE_PRESERVED" if role == "evidence" else "CURRENT_SOURCE_MATCH"
                )
            else:
                classification = "HISTORICAL_SOURCE_DRIFT"
            if role == "evidence":
                evidence_preservation = (
                    "MISSING"
                    if current is None
                    else ("PRESERVED" if matches else "MODIFIED_AFTER_WAVE15")
                )
                reproduction = "N/A"
            else:
                evidence_preservation = "N/A"
                reproduction = (
                    "MISSING"
                    if current is None
                    else ("CURRENT_MATCH" if matches else "DRIFT_FROM_WAVE15_PIN")
                )
            record = {
                "manifest_key": key,
                "manifest_agent": meta["agent"],
                "manifest_path": meta["manifest"],
                "manifest_sha256": manifest_sha,
                "path": rel_path,
                "role": role,
                "recorded_sha256": recorded,
                "current_sha256": current,
                "current_bytes": path.stat().st_size if path.is_file() else None,
                "evidence_preservation": evidence_preservation,
                "current_source_reproduction": reproduction,
                "classification": classification,
            }
            classifications.append(record)
            manifest_entry["entries"].append(record)

        # Snapshot every file in the historical evidence directory, including
        # the self-excluded manifest and any files not listed in it.
        dir_rows: list[dict[str, Any]] = []
        if directory.is_dir():
            for path in sorted(p for p in directory.rglob("*") if p.is_file()):
                rel_path = path.relative_to(root).as_posix()
                current = _sha256(path)
                is_manifest = rel_path == meta["manifest"]
                is_listed = rel_path in listed
                if is_manifest:
                    preservation_state = (
                        "PRESENT_SELF_EXCLUDED_MANIFEST"
                        if current == manifest_sha
                        else "UNEXPECTED_MANIFEST_CHANGE"
                    )
                elif is_listed:
                    recorded = next(
                        digest for digest, rel in rows if rel == rel_path
                    )
                    preservation_state = (
                        "PRESERVED_LISTED" if current == recorded else "MODIFIED_AFTER_WAVE15"
                    )
                else:
                    preservation_state = "PRESENT_UNLISTED"
                record = {
                    "manifest_key": key,
                    "manifest_agent": meta["agent"],
                    "directory": meta["directory"],
                    "path": rel_path,
                    "current_sha256": current,
                    "current_bytes": path.stat().st_size,
                    "listed_in_manifest": is_listed,
                    "is_manifest_file": is_manifest,
                    "preservation_state": preservation_state,
                }
                preservation.append(record)
                dir_rows.append(record)
        manifest_entry["directory_files"] = dir_rows
        manifest_entry["counts"] = {
            "evidence_entries": sum(
                1 for row in manifest_entry["entries"] if row["role"] == "evidence"
            ),
            "evidence_preserved": sum(
                1
                for row in manifest_entry["entries"]
                if row["role"] == "evidence"
                and row["classification"] == "EVIDENCE_PRESERVED"
            ),
            "evidence_missing_or_drifted": sum(
                1
                for row in manifest_entry["entries"]
                if row["role"] == "evidence"
                and row["classification"] != "EVIDENCE_PRESERVED"
            ),
            "non_evidence_entries": sum(
                1 for row in manifest_entry["entries"] if row["role"] != "evidence"
            ),
            "current_source_match": sum(
                1
                for row in manifest_entry["entries"]
                if row["role"] != "evidence"
                and row["classification"] == "CURRENT_SOURCE_MATCH"
            ),
            "historical_source_drift": sum(
                1
                for row in manifest_entry["entries"]
                if row["classification"] == "HISTORICAL_SOURCE_DRIFT"
            ),
            "missing": sum(
                1
                for row in manifest_entry["entries"]
                if row["classification"] == "MISSING"
            ),
        }
        manifest_entry["evidence_files_preserved"] = (
            manifest_entry["counts"]["evidence_missing_or_drifted"] == 0
        )
        manifest_entry["has_historical_source_drift"] = (
            manifest_entry["counts"]["historical_source_drift"] > 0
        )
        summary["manifests"][key] = manifest_entry

    summary["totals"] = {
        "manifests": len(MANIFESTS),
        "entries": len(classifications),
        "evidence_entries": sum(
            1 for row in classifications if row["role"] == "evidence"
        ),
        "evidence_preserved": sum(
            1
            for row in classifications
            if row["role"] == "evidence" and row["classification"] == "EVIDENCE_PRESERVED"
        ),
        "current_source_match": sum(
            1
            for row in classifications
            if row["role"] != "evidence"
            and row["classification"] == "CURRENT_SOURCE_MATCH"
        ),
        "historical_source_drift": sum(
            1 for row in classifications if row["classification"] == "HISTORICAL_SOURCE_DRIFT"
        ),
        "missing": sum(
            1 for row in classifications if row["classification"] == "MISSING"
        ),
        "all_wave15_evidence_files_preserved": all(
            row["evidence_preservation"] == "PRESERVED"
            for row in classifications
            if row["role"] == "evidence"
        ),
    }
    summary["historical_source_drift_paths"] = [
        {
            "manifest_key": row["manifest_key"],
            "path": row["path"],
            "role": row["role"],
            "wave15_sha256": row["recorded_sha256"],
            "current_sha256": row["current_sha256"],
        }
        for row in classifications
        if row["classification"] == "HISTORICAL_SOURCE_DRIFT"
    ]

    class_fields = [
        "manifest_key",
        "manifest_agent",
        "path",
        "role",
        "recorded_sha256",
        "current_sha256",
        "current_bytes",
        "evidence_preservation",
        "current_source_reproduction",
        "classification",
    ]
    (out_dir / "wave15-historical-drift.tsv").write_text(
        "\t".join(class_fields)
        + "\n"
        + "".join(
            "\t".join(
                "" if row[field] is None else str(row[field]) for field in class_fields
            )
            + "\n"
            for row in classifications
        ),
        encoding="utf-8",
    )
    pres_fields = [
        "manifest_key",
        "path",
        "current_sha256",
        "current_bytes",
        "listed_in_manifest",
        "is_manifest_file",
        "preservation_state",
    ]
    (out_dir / "wave15-evidence-preservation.tsv").write_text(
        "\t".join(pres_fields)
        + "\n"
        + "".join(
            "\t".join(
                "" if row[field] is None else str(row[field]) for field in pres_fields
            )
            + "\n"
            for row in preservation
        ),
        encoding="utf-8",
    )
    (out_dir / "wave15-historical-drift.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "manifests": {
                    key: entry["counts"]
                    for key, entry in summary["manifests"].items()
                },
                "totals": summary["totals"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
