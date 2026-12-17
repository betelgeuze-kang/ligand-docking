#!/usr/bin/env python3
"""Read-only Phase 1 integrity snapshot for Wave 14-21 evidence and baselines.

Scope: every directory directly under r7-evidence/ whose name contains
"wave14" through "wave21" (inclusive), plus r7-wave22-baseline.

Checks performed:
  * The frozen Wave 21 Agent C snapshot (43 dirs / 275 files, digest
    d9209c0c...) still matches the current Wave 14-20 evidence subset and the
    Wave 21 baseline.
  * Wave 21 Agent A/B/C/MAIN/lifecycle and baseline FILE-SHA manifests have
    their frozen SHA-256 values and all rows still match the current tree.
  * Wave 21 baseline (511 rows) and Wave 22 baseline (511 rows) both match
    the current tree and are byte-identical at Phase 1 start.
  * The Wave 14-19 evidence subset matches the frozen Wave 20 snapshot.

The default mode writes evidence-integrity-snapshot.json in this directory.
`--check` re-hashes only this snapshot's evidence scope and compares it to the
saved JSON. It intentionally does not re-run the source-tree baseline rows,
because Wave 22 implementation is expected to change Wave 22 source files
after this Phase 1 snapshot. `--baseline-check` checks the two baselines
against the current source tree explicitly.

This script only reads repository files. It writes only its own snapshot JSON
in default mode and never invokes scorer/native/worker/CASF/docking/molecular
or evaluator code.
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

PRIOR_WAVE21_SNAPSHOT = (
    EVIDENCE
    / "r7-wave21-agent-c-approval-dependency-qa"
    / "evidence-integrity-snapshot.json"
)
WAVE20_REFERENCE = (
    EVIDENCE
    / "r7-wave20-agent-c-independent-qa"
    / "evidence-integrity-snapshot.json"
)
WAVE21_BASELINE = EVIDENCE / "r7-wave21-baseline"
WAVE22_BASELINE = EVIDENCE / "r7-wave22-baseline"

SCHEMA = "r7-wave22-evidence-integrity-snapshot/1.0.0"
PRIOR_WAVE21_SCHEMA = "r7-wave21-evidence-integrity-snapshot/1.0.0"
PRIOR_WAVE21_DIGEST = (
    "d9209c0c120a2ed0558beb565b2ea393339e3c06a17ded5bbaa1594f225b28e1"
)
PRIOR_WAVE21_COUNTS = {
    "directory_count": 43,
    "file_count": 275,
    "total_bytes": 6091662,
}
PRIOR_WAVE21_SHA256 = (
    "ed92e22c24ca1b634c4087ad166fb1dfe5d68804c4f6d5cb3a04473052642210"
)
BASELINE_SHA256 = (
    "14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd"
)
EXPECTED_BASELINE_ROWS = 511

# Frozen Wave 21 evidence manifest pins. MAIN integration is self-excluding,
# so its 6 rows and sha256 are pinned here as the Phase 1 starting value.
WAVE21_MANIFEST_PINS = {
    "baseline": (
        "r7-evidence/r7-wave21-baseline/FILE-SHA.tsv",
        BASELINE_SHA256,
        511,
    ),
    "agent_a": (
        "r7-evidence/r7-wave21-agent-a-evidence-stages/FILE-SHA.tsv",
        "960a51b88fc0061a60160fb4327630354cb2fa66663087ae47c8374b15e90972",
        9,
    ),
    "agent_b": (
        "r7-evidence/r7-wave21-agent-b-runtime-stages/FILE-SHA.tsv",
        "87872822549f0990ff7e3215fc294fed75dde4b90cf8b9fb8fbb3c708624e452",
        7,
    ),
    "agent_c": (
        "r7-evidence/r7-wave21-agent-c-approval-dependency-qa/FILE-SHA.tsv",
        "befa23194852bceed5c296cd755fff937cf1d2b43a0690278d8e89c19b5eb25e",
        14,
    ),
    "main_integration": (
        "r7-evidence/r7-wave21-main-integration/FILE-SHA.tsv",
        "a5205fc433c0eca5c277bcaa86abe4b5af84b95526c61540b4d0147050f6af66",
        6,
    ),
    "lifecycle": (
        "r7-evidence/r7-sf1c-wave21-request-lifecycle/FILE-SHA.tsv",
        "850866c0c281399ad8566a8d8a8201173715479fe6c7cabe37e11087fe34f05b",
        9,
    ),
}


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


def evidence_dirs(waves: range, extras: tuple[Path, ...] = ()) -> list[Path]:
    found = {
        path
        for path in EVIDENCE.iterdir()
        if path.is_dir() and any(f"wave{wave}" in path.name for wave in waves)
    }
    found.update(path for path in extras if path.is_dir())
    return sorted(found)


def old_wave21_scope() -> list[Path]:
    return evidence_dirs(range(14, 21), extras=(WAVE21_BASELINE,))


def wave20_scope() -> list[Path]:
    return evidence_dirs(range(14, 20))


def phase1_scope() -> list[Path]:
    return evidence_dirs(range(14, 22), extras=(WAVE22_BASELINE,))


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


def manifest_rows_check(manifest_path: Path) -> tuple[int, list[str]]:
    problems: list[str] = []
    if not manifest_path.is_file():
        return 0, ["manifest_missing"]
    lines = manifest_path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "sha256\tbytes\tpath":
        return 0, ["unexpected_header"]
    row_count = 0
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
        data = target.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected_sha:
            problems.append(f"sha_mismatch:{rel_path}")
        try:
            size_ok = len(data) == int(expected_bytes)
        except ValueError:
            size_ok = False
        if not size_ok:
            problems.append(f"bytes_mismatch:{rel_path}")
        row_count += 1
    return row_count, problems


def baseline_check(label: str, manifest_path: Path, expected_sha: str) -> dict:
    exists = manifest_path.is_file()
    row_count = 0
    problems: list[str] = []
    actual_sha = None
    if exists:
        actual_sha = sha256_file(manifest_path)
        row_count, problems = manifest_rows_check(manifest_path)
    return {
        "label": label,
        "path": manifest_path.relative_to(REPO).as_posix(),
        "exists": exists,
        "manifest_sha256": actual_sha,
        "expected_manifest_sha256": expected_sha,
        "sha256_matches": actual_sha == expected_sha,
        "row_count": row_count,
        "expected_row_count": EXPECTED_BASELINE_ROWS,
        "all_rows_match": not problems,
        "matches": (
            exists
            and actual_sha == expected_sha
            and row_count == EXPECTED_BASELINE_ROWS
            and not problems
        ),
        "problems": problems,
    }


def wave21_manifest_pin_check() -> dict:
    result: dict = {}
    for label, (rel_path, expected_sha, expected_rows) in WAVE21_MANIFEST_PINS.items():
        manifest_path = REPO / rel_path
        exists = manifest_path.is_file()
        actual_sha = sha256_file(manifest_path) if exists else None
        row_count, problems = manifest_rows_check(manifest_path)
        result[label] = {
            "path": rel_path,
            "exists": exists,
            "expected_sha256": expected_sha,
            "actual_sha256": actual_sha,
            "sha256_unchanged": actual_sha == expected_sha,
            "expected_row_count": expected_rows,
            "row_count": row_count,
            "all_rows_match": not problems,
            "problems": problems,
            "unchanged": (
                exists
                and actual_sha == expected_sha
                and row_count == expected_rows
                and not problems
            ),
        }
    return result


def compare_snapshot_subset(
    reference_snapshot: Path,
    current_dirs: list[Path],
) -> dict:
    if not reference_snapshot.is_file():
        return {
            "path": reference_snapshot.relative_to(REPO).as_posix(),
            "exists": False,
            "matches": False,
            "differences": [{"kind": "reference_missing"}],
        }
    old = json.loads(reference_snapshot.read_text(encoding="utf-8"))
    old_files = {row["path"]: row for row in old.get("files", [])}
    old_dirs = {row["directory"] for row in old.get("directories", [])}
    directory_rows, current_files = collect(current_dirs)
    current_map = {row["path"]: row for row in current_files}
    current_dir_names = {row["directory"] for row in directory_rows}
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
    for directory in sorted(old_dirs - current_dir_names):
        differences.append({"kind": "directory_missing", "directory": directory})
    for directory in sorted(current_dir_names - old_dirs):
        differences.append({"kind": "directory_extra", "directory": directory})
    overall = digest_rows(current_files)
    matches = (
        not differences
        and old.get("overall_manifest_sha256") == overall
        and old.get("scope", {}).get("directory_count") == len(current_dirs)
        and old.get("scope", {}).get("file_count") == len(current_files)
    )
    return {
        "path": reference_snapshot.relative_to(REPO).as_posix(),
        "exists": True,
        "sha256": sha256_file(reference_snapshot),
        "schema": old.get("schema"),
        "overall_manifest_sha256": old.get("overall_manifest_sha256"),
        "current_overall_manifest_sha256": overall,
        "scope": old.get("scope"),
        "current_scope": {
            "directory_count": len(current_dirs),
            "file_count": len(current_files),
            "total_bytes": sum(row["bytes"] for row in current_files),
        },
        "matches": matches,
        "differences": differences,
    }


def prior_wave21_snapshot_check() -> dict:
    result = compare_snapshot_subset(PRIOR_WAVE21_SNAPSHOT, old_wave21_scope())
    prior_digest_ok = (
        result.get("overall_manifest_sha256") == PRIOR_WAVE21_DIGEST
        and result.get("current_overall_manifest_sha256") == PRIOR_WAVE21_DIGEST
    )
    prior_counts_ok = (
        result.get("scope")
        == {
            "rule": (
                "r7-evidence/* directories whose name contains "
                "wave14..wave20 (inclusive), plus r7-wave21-baseline"
            ),
            **PRIOR_WAVE21_COUNTS,
        }
        and result.get("current_scope", {}).get("directory_count")
        == PRIOR_WAVE21_COUNTS["directory_count"]
        and result.get("current_scope", {}).get("file_count")
        == PRIOR_WAVE21_COUNTS["file_count"]
        and result.get("current_scope", {}).get("total_bytes")
        == PRIOR_WAVE21_COUNTS["total_bytes"]
    )
    prior_file_pin_ok = result.get("sha256") == PRIOR_WAVE21_SHA256
    result.update(
        {
            "expected_schema": PRIOR_WAVE21_SCHEMA,
            "expected_overall_manifest_sha256": PRIOR_WAVE21_DIGEST,
            "expected_scope_counts": PRIOR_WAVE21_COUNTS,
            "expected_snapshot_sha256": PRIOR_WAVE21_SHA256,
            "digest_unchanged": prior_digest_ok,
            "counts_unchanged": prior_counts_ok,
            "snapshot_sha_pinned": prior_file_pin_ok,
            "matches": bool(result["matches"] and prior_digest_ok and prior_counts_ok and prior_file_pin_ok),
        }
    )
    return result


def build_snapshot(*, verify_baselines: bool) -> dict:
    directories = phase1_scope()
    directory_rows, file_rows = collect(directories)
    overall = digest_rows(file_rows)
    prior = prior_wave21_snapshot_check()
    pins = wave21_manifest_pin_check()
    wave20 = compare_snapshot_subset(WAVE20_REFERENCE, wave20_scope())
    wave21_baseline = baseline_check(
        "wave21_baseline", WAVE21_BASELINE / "FILE-SHA.tsv", BASELINE_SHA256
    )
    wave22_baseline = baseline_check(
        "wave22_baseline", WAVE22_BASELINE / "FILE-SHA.tsv", BASELINE_SHA256
    )
    wave22_baseline["bytes"] = (
        (WAVE22_BASELINE / "FILE-SHA.tsv").stat().st_size
        if (WAVE22_BASELINE / "FILE-SHA.tsv").is_file()
        else None
    )
    wave22_baseline["byte_identical_to_wave21_baseline"] = (
        (WAVE22_BASELINE / "FILE-SHA.tsv").is_file()
        and (WAVE21_BASELINE / "FILE-SHA.tsv").is_file()
        and (WAVE22_BASELINE / "FILE-SHA.tsv").read_bytes()
        == (WAVE21_BASELINE / "FILE-SHA.tsv").read_bytes()
    )
    if verify_baselines:
        baseline_ok = wave21_baseline["matches"] and wave22_baseline["matches"]
    else:
        # --check uses the saved Phase 1 baseline results instead of rehashing
        # source rows that Wave 22 implementation may legitimately change.
        saved = None
        if OUT.is_file():
            try:
                saved = json.loads(OUT.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                saved = None
        if saved is None:
            return {}
        wave21_baseline = saved.get("wave21_baseline_manifest", {})
        wave22_baseline = saved.get("wave22_baseline_manifest", {})
        baseline_ok = bool(
            wave21_baseline.get("matches") and wave22_baseline.get("matches")
        )
    return {
        "schema": SCHEMA,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": {
            "rule": (
                "r7-evidence/* directories whose name contains "
                "wave14..wave21 (inclusive), plus r7-wave22-baseline"
            ),
            "directory_count": len(directories),
            "file_count": len(file_rows),
            "total_bytes": sum(row["bytes"] for row in file_rows),
        },
        "digest_algorithm": "sha256 over sorted 'sha256\\tbytes\\tpath\\n' rows",
        "overall_manifest_sha256": overall,
        "prior_wave21_snapshot_check": prior,
        "wave20_reference_snapshot_check": wave20,
        "wave21_manifest_pins": pins,
        "wave21_baseline_manifest": wave21_baseline,
        "wave22_baseline_manifest": wave22_baseline,
        "directories": directory_rows,
        "files": file_rows,
        "_baseline_ok": baseline_ok,
    }


def summarize(snapshot: dict, *, current_check: bool = False) -> dict:
    pins_ok = all(row["unchanged"] for row in snapshot["wave21_manifest_pins"].values())
    old_ok = bool(snapshot["prior_wave21_snapshot_check"]["matches"])
    wave20_ok = bool(snapshot["wave20_reference_snapshot_check"]["matches"])
    baseline_ok = bool(snapshot.pop("_baseline_ok"))
    ok = old_ok and wave20_ok and pins_ok and baseline_ok
    summary = {
        "schema": snapshot["schema"],
        "generated_at_utc": snapshot.get("generated_at_utc"),
        "scope": snapshot["scope"],
        "overall_manifest_sha256": snapshot["overall_manifest_sha256"],
        "prior_wave21_snapshot_matches": old_ok,
        "prior_wave21_snapshot_sha256": snapshot["prior_wave21_snapshot_check"]["sha256"],
        "prior_wave21_digest_unchanged": snapshot["prior_wave21_snapshot_check"]["digest_unchanged"],
        "prior_wave21_counts_unchanged": snapshot["prior_wave21_snapshot_check"]["counts_unchanged"],
        "wave20_reference_matches": wave20_ok,
        "wave21_manifest_pins_ok": pins_ok,
        "wave21_baseline_rows": snapshot["wave21_baseline_manifest"]["row_count"],
        "wave21_baseline_matches": snapshot["wave21_baseline_manifest"]["matches"],
        "wave22_baseline_rows": snapshot["wave22_baseline_manifest"]["row_count"],
        "wave22_baseline_matches": snapshot["wave22_baseline_manifest"]["matches"],
        "wave22_baseline_sha256": snapshot["wave22_baseline_manifest"]["manifest_sha256"],
        "wave22_byte_identical_to_wave21": snapshot["wave22_baseline_manifest"][
            "byte_identical_to_wave21_baseline"
        ],
        "ok": ok,
    }
    if current_check:
        summary["mode"] = "check"
        summary["baseline_source_recheck"] = "skipped (Phase 1 snapshot preserves baseline result)"
    return summary


def check_saved_snapshot() -> int:
    if not OUT.is_file():
        print("snapshot missing", file=sys.stderr)
        return 2
    saved = json.loads(OUT.read_text(encoding="utf-8"))
    directories = phase1_scope()
    directory_rows, file_rows = collect(directories)
    current = build_snapshot(verify_baselines=False)
    expected = json.loads(json.dumps(saved))
    expected.pop("generated_at_utc", None)
    expected.pop("_baseline_ok", None)
    observed = json.loads(json.dumps(current))
    observed.pop("generated_at_utc", None)
    observed.pop("_baseline_ok", None)
    current_scope = current["scope"]
    saved_scope = saved.get("scope", {})
    evidence_unchanged = (
        expected == observed
        and saved_scope == current_scope
        and saved.get("overall_manifest_sha256")
        == current["overall_manifest_sha256"]
        and saved.get("directories") == directory_rows
        and saved.get("files") == file_rows
    )
    summary = summarize(current, current_check=True)
    summary["evidence_snapshot_unchanged"] = evidence_unchanged
    summary["saved_snapshot_sha256"] = sha256_file(OUT)
    summary["ok"] = bool(summary["ok"] and evidence_unchanged)
    print(json.dumps(summary, sort_keys=True, ensure_ascii=False))
    return 0 if summary["ok"] else 1


def main() -> int:
    if "--baseline-check" in sys.argv:
        wave21 = baseline_check(
            "wave21_baseline", WAVE21_BASELINE / "FILE-SHA.tsv", BASELINE_SHA256
        )
        wave22 = baseline_check(
            "wave22_baseline", WAVE22_BASELINE / "FILE-SHA.tsv", BASELINE_SHA256
        )
        out = {
            "wave21_baseline": wave21,
            "wave22_baseline": wave22,
            "ok": bool(wave21["matches"] and wave22["matches"]),
        }
        print(json.dumps(out, sort_keys=True, ensure_ascii=False))
        return 0 if out["ok"] else 1
    if "--check" in sys.argv:
        return check_saved_snapshot()
    snapshot = build_snapshot(verify_baselines=True)
    out = summarize(snapshot)
    OUT.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    out["written"] = OUT.relative_to(REPO).as_posix()
    print(json.dumps(out, sort_keys=True, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
