#!/usr/bin/env python3
"""Independent R7 evidence validator (read-only).

Two independent checks:

1. ``FILE-SHA.tsv`` manifest verification. The manifest is parsed strictly
   (``sha256<TAB>files`` header, 64 lowercase hex digests, repository-relative
   POSIX paths, no traversal, no symlinks, no duplicate paths) and every listed
   file is re-hashed. Missing files, non-regular files, unsafe paths, and digest
   mismatches are failures; nothing is silently skipped.

2. Reproducibility of stored R7 evidence. When ``--reproduce-dir`` is supplied,
   the validator re-reads the stored source row table recorded in
   ``summary.json``, re-runs the read-only selection derivation, and compares
   the recomputed summary / eligibility rows / legacy audit field by field.
   A mismatch means the stored evidence no longer reflects the current code or
   the recorded source rows (for example after a contract revision that did not
   regenerate evidence).

This tool never writes to the evidence directory and never loads coordinates,
CASF payloads, or scorers. It does import the read-only ``r7_selection_rules``
module for the reproducibility check only.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

VALIDATOR_CONTRACT = "r7-independent-evidence/1.2.0"
MANIFEST_HEADERS = ("sha256\tfiles", "sha256\tfile")
#: Pre-R7-1B5 evidence tables list the path first and carry a byte size.
LEGACY_MANIFEST_HEADERS = ("# path\tsha256\tbytes",)
ELIGIBILITY_FIELDS = (
    "target",
    "file",
    "role",
    "eligibility",
    "metric_contract",
    "correspondence_status",
    "frame_offset_angstrom",
    "mapping_gap_angstrom",
    "mapping_sha256",
    "copy_status",
    "flags",
    "reason",
)


class EvidenceValidationError(ValueError):
    """Raised when a manifest or evidence bundle cannot be validated at all."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_lower_sha256(text: str) -> bool:
    if len(text) != 64:
        return False
    return all(character in "0123456789abcdef" for character in text)


def _normalize_relative_path(raw: str, *, where: str) -> str:
    """Reject absolute, traversal, and non-canonical manifest paths."""
    text = raw.strip()
    if not text:
        raise EvidenceValidationError(f"{where}: blank path")
    if "\x00" in text or "\n" in text or "\r" in text:
        raise EvidenceValidationError(f"{where}: control character in path")
    if "\\" in text:
        raise EvidenceValidationError(f"{where}: backslash path separator is not allowed")
    if text.startswith("/"):
        raise EvidenceValidationError(f"{where}: absolute path is not allowed")
    parts = PurePosixPath(text).parts
    if not parts:
        raise EvidenceValidationError(f"{where}: empty path")
    if any(part in {"", ".", ".."} for part in parts):
        raise EvidenceValidationError(f"{where}: non-canonical path {text!r}")
    if text.endswith("/"):
        raise EvidenceValidationError(f"{where}: directory path is not allowed")
    return "/".join(parts)


def parse_manifest(path: str | Path) -> dict[str, Any]:
    """Parse a strict ``FILE-SHA.tsv`` manifest into a JSON-ready document."""
    manifest_path = Path(path)
    try:
        lines = manifest_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise EvidenceValidationError(f"cannot read manifest {manifest_path}: {exc}") from exc
    if not lines:
        raise EvidenceValidationError(f"manifest {manifest_path} is empty")
    header = lines[0]
    legacy = header in LEGACY_MANIFEST_HEADERS
    if header not in MANIFEST_HEADERS and not legacy:
        raise EvidenceValidationError(
            f"manifest {manifest_path}: expected one of "
            f"{MANIFEST_HEADERS + LEGACY_MANIFEST_HEADERS}, got {header!r}"
        )
    entries: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    seen_digests: dict[str, list[str]] = {}
    for line_number, raw_line in enumerate(lines[1:], start=2):
        if raw_line.strip() == "":
            raise EvidenceValidationError(
                f"manifest {manifest_path}:{line_number}: blank line in manifest"
            )
        fields = raw_line.split("\t")
        expected_fields = 3 if legacy else 2
        if len(fields) != expected_fields:
            raise EvidenceValidationError(
                f"manifest {manifest_path}:{line_number}: expected "
                f"{expected_fields} tab-separated fields, got {len(fields)}"
            )
        if legacy:
            raw_path, digest, raw_size = fields
            if not raw_size.isascii() or not raw_size.isdigit():
                raise EvidenceValidationError(
                    f"manifest {manifest_path}:{line_number}: byte size is not a "
                    f"bare non-negative integer: {raw_size!r}"
                )
        else:
            digest, raw_path = fields
            raw_size = None
        if not _is_lower_sha256(digest):
            raise EvidenceValidationError(
                f"manifest {manifest_path}:{line_number}: digest is not 64 lowercase "
                f"hex: {digest!r}"
            )
        relative = _normalize_relative_path(
            raw_path, where=f"manifest {manifest_path}:{line_number}"
        )
        if relative in seen_paths:
            raise EvidenceValidationError(
                f"manifest {manifest_path}:{line_number}: duplicate path {relative!r}"
            )
        seen_paths.add(relative)
        seen_digests.setdefault(digest, []).append(relative)
        entry: dict[str, Any] = {
            "line": line_number,
            "path": relative,
            "sha256": digest,
        }
        if raw_size is not None:
            entry["size_bytes"] = int(raw_size)
        entries.append(entry)
    if not entries:
        raise EvidenceValidationError(f"manifest {manifest_path} has no file entries")
    duplicate_digests = {
        digest: sorted(paths)
        for digest, paths in seen_digests.items()
        if len(set(paths)) > 1
    }
    return {
        "path": str(manifest_path),
        "sha256": _sha256_file(manifest_path),
        "header": header,
        "entries": entries,
        "rows": len(entries),
        "duplicate_digests": duplicate_digests,
    }


def verify_manifest(manifest: str | Path, *, root: str | Path = ".") -> dict[str, Any]:
    """Re-hash every manifest entry against ``root`` and report failures."""
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise EvidenceValidationError(f"root is not a directory: {root_path}")
    parsed = parse_manifest(manifest)
    failures: list[dict[str, Any]] = []
    checked = 0
    for entry in parsed["entries"]:
        checked += 1
        relative = entry["path"]
        raw_target = root_path / relative
        target = raw_target.resolve()
        failure: dict[str, Any] | None = None
        try:
            target.relative_to(root_path)
        except ValueError:
            failure = {
                "status": "UNSAFE_PATH",
                "message": f"path escapes root: {relative!r}",
            }
        if failure is None:
            if raw_target.is_symlink():
                failure = {"status": "SYMLINK", "message": "manifest path is a symlink"}
            elif not target.exists():
                failure = {"status": "MISSING", "message": "listed file is missing"}
            elif not target.is_file():
                failure = {"status": "NOT_REGULAR", "message": "listed path is not a regular file"}
            else:
                actual = _sha256_file(target)
                if actual != entry["sha256"]:
                    failure = {
                        "status": "HASH_MISMATCH",
                        "message": "sha256 mismatch",
                        "expected_sha256": entry["sha256"],
                        "actual_sha256": actual,
                    }
                elif (
                    "size_bytes" in entry
                    and target.stat().st_size != entry["size_bytes"]
                ):
                    failure = {
                        "status": "SIZE_MISMATCH",
                        "message": "byte size mismatch",
                        "expected_size_bytes": entry["size_bytes"],
                        "actual_size_bytes": target.stat().st_size,
                    }
        if failure is not None:
            failures.append(
                {
                    "line": entry["line"],
                    "path": relative,
                    **failure,
                }
            )
    status_counts: dict[str, int] = {}
    for failure in failures:
        status_counts[failure["status"]] = status_counts.get(failure["status"], 0) + 1
    return {
        "manifest": parsed,
        "root": str(root_path),
        "checked": checked,
        "ok_count": checked - len(failures),
        "failures": failures,
        "status_counts": dict(sorted(status_counts.items())),
        "ok": not failures,
        "status": "PASS" if not failures else "FAIL",
    }


def _resolve_source_rows(summary_path: Path, raw_rows: str) -> Path | None:
    candidate = Path(raw_rows)
    candidates: list[Path] = []
    if candidate.is_absolute():
        candidates.append(candidate)
    else:
        candidates.extend([REPO_ROOT / candidate, summary_path.parent / candidate])
    if "/r7-evidence/" in str(raw_rows):
        archived = str(raw_rows).split("/r7-evidence/", 1)[1]
        candidates.append(REPO_ROOT / "r7-evidence" / archived)
    for path in candidates:
        if path.is_file():
            return path
    return None


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    if isinstance(value, Mapping):
        for key in value:
            child = f"{prefix}.{key}" if prefix else str(key)
            flat.update(_flatten(value[key], child))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            flat.update(_flatten(item, f"{prefix}[{index}]"))
    else:
        flat[prefix] = value
    return flat


def _diff_fields(stored: Any, recomputed: Any) -> list[dict[str, Any]]:
    stored_flat = _flatten(stored)
    recomputed_flat = _flatten(recomputed)
    mismatches: list[dict[str, Any]] = []
    for field in sorted(set(stored_flat) | set(recomputed_flat)):
        if field not in stored_flat:
            mismatches.append({"field": field, "stored": "<absent>", "recomputed": recomputed_flat[field]})
        elif field not in recomputed_flat:
            mismatches.append({"field": field, "stored": stored_flat[field], "recomputed": "<absent>"})
        elif stored_flat[field] != recomputed_flat[field]:
            mismatches.append(
                {
                    "field": field,
                    "stored": stored_flat[field],
                    "recomputed": recomputed_flat[field],
                }
            )
    return mismatches


def _read_rows(path: Path) -> list[dict[str, str]]:
    try:
        handle = path.open("r", encoding="utf-8", newline="")
    except OSError as exc:
        raise EvidenceValidationError(f"cannot read rows {path}: {exc}") from exc
    with handle:
        reader = csv.DictReader(handle, delimiter="\t")
        rows = [row for row in reader if row]
    if not rows:
        raise EvidenceValidationError(f"rows table {path} has no data rows")
    return rows


def _reproduction_pins(rows: Sequence[Mapping[str, Any]]):
    """Use the pinned selection path for real-population row tables.

    Synthetic fixture tables (or any table that is not restricted to the five
    approved targets) keep the historical unpinned behaviour, which is the only
    mode allowed to accept SYNTHETIC_FIXTURE frame evidence.  A table containing
    real targets must be reproduced with the approved complex/freeze pins so a
    synthetic or transplanted frame can never be re-derived as PRIMARY.
    """
    from betelgeuze_engine_v2.docking import r7_selection_rules as rules

    targets = {
        str(row.get("target", "")).strip()
        for row in rows
        if str(row.get("target", "")).strip()
    }
    if targets and targets <= set(rules.APPROVED_TARGETS):
        return rules.APPROVED_FRAME_PINS
    return None


def reproduce_summary(evidence_dir: str | Path) -> dict[str, Any]:
    """Re-run the stored summary derivation and diff it field by field."""
    directory = Path(evidence_dir)
    summary_path = directory / "summary.json"
    if not summary_path.is_file():
        return {"artifact": "summary.json", "status": "ABSENT"}
    try:
        stored = json.loads(summary_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "artifact": "summary.json",
            "status": "ERROR",
            "message": f"cannot read stored summary: {exc}",
        }
    source = stored.get("source") if isinstance(stored, Mapping) else None
    if not isinstance(source, Mapping) or not source.get("rows"):
        return {
            "artifact": "summary.json",
            "status": "ERROR",
            "message": "stored summary has no source.rows",
        }
    rows_path = _resolve_source_rows(summary_path, str(source["rows"]))
    if rows_path is None:
        return {
            "artifact": "summary.json",
            "status": "ERROR",
            "message": f"source rows not found: {source['rows']!r}",
            "source_rows": str(source["rows"]),
        }
    try:
        from betelgeuze_engine_v2.docking import r7_selection_rules as rules
    except Exception as exc:  # pragma: no cover - import failure is reported, not raised
        return {
            "artifact": "summary.json",
            "status": "ERROR",
            "message": f"cannot import r7_selection_rules: {exc}",
            "source_rows": str(rows_path),
        }

    try:
        rows = _read_rows(rows_path)
        recomputed_summary = rules.evaluate_rows(rows, approved_pins=_reproduction_pins(rows))[1].as_dict()
    except Exception as exc:
        return {
            "artifact": "summary.json",
            "status": "ERROR",
            "message": f"recomputation failed: {exc}",
            "source_rows": str(rows_path),
        }
    stored_without_source = {
        key: value for key, value in stored.items() if key != "source"
    }
    mismatches = _diff_fields(stored_without_source, recomputed_summary)
    rows_sha = _sha256_file(rows_path)
    sha_ok = rows_sha == source.get("rows_sha256")
    count_ok = len(rows) == source.get("rows_count")
    status = "MATCH" if not mismatches and sha_ok and count_ok else "MISMATCH"
    result: dict[str, Any] = {
        "artifact": "summary.json",
        "status": status,
        "summary_path": str(summary_path),
        "source_rows": str(rows_path),
        "rows_sha256": rows_sha,
        "rows_count": len(rows),
        "source_sha_matches": sha_ok,
        "source_count_matches": count_ok,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
    }
    legacy_path = directory / "legacy-audit.json"
    if legacy_path.is_file():
        try:
            stored_legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
            recomputed_legacy = rules.audit_legacy_rows(rows)
            recomputed_legacy["source_rows_sha256"] = rows_sha
            legacy_mismatches = _diff_fields(stored_legacy, recomputed_legacy)
            result["legacy_audit"] = {
                "status": "MATCH" if not legacy_mismatches else "MISMATCH",
                "mismatch_count": len(legacy_mismatches),
                "mismatches": legacy_mismatches,
            }
            if legacy_mismatches:
                result["status"] = "MISMATCH"
        except (OSError, json.JSONDecodeError) as exc:
            result["legacy_audit"] = {"status": "ERROR", "message": str(exc)}
            result["status"] = "MISMATCH"
    return result


def reproduce_eligibility_rows(evidence_dir: str | Path) -> dict[str, Any]:
    """Re-derive eligibility rows and compare them to the stored table."""
    directory = Path(evidence_dir)
    rows_path = directory / "eligibility.rows.tsv"
    if not rows_path.is_file():
        return {"artifact": "eligibility.rows.tsv", "status": "ABSENT"}
    summary_path = directory / "summary.json"
    if not summary_path.is_file():
        return {
            "artifact": "eligibility.rows.tsv",
            "status": "ERROR",
            "message": "summary.json is required to locate the source rows",
        }
    try:
        stored_summary = json.loads(summary_path.read_text(encoding="utf-8"))
        raw_source = stored_summary["source"]["rows"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        return {
            "artifact": "eligibility.rows.tsv",
            "status": "ERROR",
            "message": f"cannot resolve source rows: {exc}",
        }
    source_rows_path = _resolve_source_rows(summary_path, str(raw_source))
    if source_rows_path is None:
        return {
            "artifact": "eligibility.rows.tsv",
            "status": "ERROR",
            "message": f"source rows not found: {raw_source!r}",
        }
    try:
        from betelgeuze_engine_v2.docking import r7_selection_rules as rules
    except Exception as exc:  # pragma: no cover - import failure is reported, not raised
        return {
            "artifact": "eligibility.rows.tsv",
            "status": "ERROR",
            "message": f"cannot import r7_selection_rules: {exc}",
        }

    try:
        source_rows = _read_rows(source_rows_path)
        stored_rows = _read_rows(rows_path)
        outcomes, _ = rules.evaluate_rows(source_rows, approved_pins=_reproduction_pins(source_rows))
    except Exception as exc:
        return {
            "artifact": "eligibility.rows.tsv",
            "status": "ERROR",
            "message": f"recomputation failed: {exc}",
        }
    expected = [outcome.as_dict() for outcome in outcomes]
    mismatches: list[dict[str, Any]] = []
    if len(stored_rows) != len(expected):
        mismatches.append(
            {
                "row": None,
                "field": "<row_count>",
                "stored": len(stored_rows),
                "recomputed": len(expected),
            }
        )
    for index, (stored_row, expected_row) in enumerate(zip(stored_rows, expected)):
        for field in ELIGIBILITY_FIELDS:
            stored_value: Any = stored_row.get(field, "<absent>")
            expected_value: Any = expected_row.get(field, "<absent>")
            if field == "flags":
                stored_value = [part for part in str(stored_value).split(";") if part]
                expected_value = list(expected_value)
            if stored_value != expected_value:
                mismatches.append(
                    {
                        "row": index + 2,
                        "target": stored_row.get("target", ""),
                        "file": stored_row.get("file", ""),
                        "field": field,
                        "stored": stored_value,
                        "recomputed": expected_value,
                    }
                )
    return {
        "artifact": "eligibility.rows.tsv",
        "status": "MATCH" if not mismatches else "MISMATCH",
        "rows": len(stored_rows),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
    }


def reproduce_evidence(evidence_dir: str | Path) -> dict[str, Any]:
    """Run every available reproducibility check for one evidence directory."""
    directory = Path(evidence_dir)
    if not directory.is_dir():
        raise EvidenceValidationError(f"evidence directory does not exist: {directory}")
    summary = reproduce_summary(directory)
    eligibility = reproduce_eligibility_rows(directory)
    checks = {
        "summary": summary,
        "eligibility_rows": eligibility,
    }
    present = [check for check in checks.values() if check["status"] != "ABSENT"]
    if not present:
        raise EvidenceValidationError(
            f"evidence directory {directory} has no summary.json or eligibility.rows.tsv"
        )
    mismatched = [name for name, check in checks.items() if check["status"] == "MISMATCH"]
    errored = [name for name, check in checks.items() if check["status"] == "ERROR"]
    return {
        "evidence_dir": str(directory),
        "checks": checks,
        "mismatched_checks": mismatched,
        "errored_checks": errored,
        "status": "MISMATCH" if mismatched else ("ERROR" if errored else "MATCH"),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Independent R7 evidence validation (read-only): verify a FILE-SHA.tsv "
            "manifest and optionally reproduce stored R7 summary/eligibility evidence."
        )
    )
    parser.add_argument("--manifest", required=True, help="FILE-SHA.tsv manifest to verify")
    parser.add_argument(
        "--root",
        default=".",
        help="repository root against which manifest paths resolve (default: .)",
    )
    parser.add_argument(
        "--reproduce-dir",
        action="append",
        default=[],
        help="evidence directory to reproduce; repeatable",
    )
    parser.add_argument("--json-out", help="write the validation report as JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        manifest_report = verify_manifest(args.manifest, root=args.root)
        reproduction: list[dict[str, Any]] = []
        for directory in args.reproduce_dir:
            reproduction.append(reproduce_evidence(directory))
        reproduction_ok = all(
            item["status"] not in {"MISMATCH", "ERROR"} for item in reproduction
        )
        report: dict[str, Any] = {
            "contract": VALIDATOR_CONTRACT,
            "manifest": manifest_report,
            "reproduction": reproduction,
            "reproduction_ok": reproduction_ok,
            "audit_ok": manifest_report["ok"] and reproduction_ok,
        }
        text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
        if args.json_out:
            Path(args.json_out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if report["audit_ok"] else 2
    except (EvidenceValidationError, OSError, ValueError, csv.Error) as exc:
        print(f"validate_r7_evidence: ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
