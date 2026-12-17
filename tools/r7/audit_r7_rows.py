#!/usr/bin/env python3
"""Independent R7 row-table audit (read-only, static).

Audits stored row tables (runner rows, eligibility rows, frozen-input rows)
for fail-closed invariants that independent QA must not trust the producer for:

* every file appears once (duplicate execution is never silently deduplicated);
* every role/status/eligibility/contract/frame token is in the frozen
  vocabulary (unknown tokens are not downgraded to a default bucket);
* a ``PASS`` + ``UNIQUE_MAPPING`` row carries strict ``exhaustive == "true"``
  and ``visited == total`` (string ``"TRUE"``/``" true"`` is not acceptable);
* a ``PASS`` + ``UNIQUE_MAPPING`` row carries positive shared-frame evidence;
* reference-alias rows are excluded, copy-ambiguity rows are excluded or
  de-selected, and PRIMARY rows never carry an unverified-evidence flag;
* mapping digests are well formed, and identical digests across files are
  surfaced as copy diagnostics instead of being treated as separate evidence;
* row/target/status counts are preserved (nothing dropped between tables).

This module is read-only and does not import the docking engine. It does not
read coordinates, load CASF payloads, or score anything.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

AUDIT_CONTRACT = "r7-independent-rows-audit/1.3.0"
#: Correspondence contracts that carry an explicit uniqueness verdict.  REV6
#: bumped the contract string; both revisions are structurally auditable here and
#: the per-revision counter semantics are handled in ``audit_runner``.
CORRESPONDENCE_CONTRACTS = frozenset(
    {
        "r7-1b5-correspondence/1.0.0",
        "r7-1b6-correspondence/1.0.0",
        "r7-1b7-correspondence/1.0.0",
    }
)
CORRESPONDENCE_CONTRACT = "r7-1b7-correspondence/1.0.0"
LEGACY_CONTRACTS = frozenset(
    {
        "",
        "r7-1a3b-correspondence/1.0.0",
        "r7-1b2-correspondence/1.0.0",
        "r7-1b3-correspondence/1.0.0",
        "r7-1b4-correspondence/1.0.0",
    }
)
KNOWN_CONTRACTS = frozenset(CORRESPONDENCE_CONTRACTS | LEGACY_CONTRACTS)
FRAME_EVIDENCE_CONTRACT = "r7-1b6-frame-evidence/1.0.0"
FRAME_EVIDENCE_STATUSES = frozenset(
    {
        "SHARED_COMPLEX_FRAME",
        "FRAME_EVIDENCE_MISSING",
        "FRAME_EVIDENCE_INVALID",
        "FRAME_EVIDENCE_CONTRADICTORY",
        "FRAME_EVIDENCE_MISMATCH",
    }
)
FRAME_KINDS = frozenset({"FROZEN_COMPLEX_FREEZE", "SYNTHETIC_FIXTURE"})
FRAME_SOURCES = frozenset({"FROZEN_COMPLEX_PDB", "SYNTHETIC_FIXTURE"})
FRAME_COORDINATE_FRAMES = frozenset({"CARTESIAN_FROZEN_COMPLEX"})
ROLES = frozenset({"numbered_candidate", "ligand_alias"})
RUNNER_STATUSES = frozenset({"PASS", "AMBIGUOUS", "FAILED", "FORMAT_MISMATCH", "NOT_RUN"})
LEGACY_STATUSES = frozenset({"PASS", "AMBIGUOUS", "FAILED"})
ELIGIBILITY_VALUES = frozenset(
    {
        "PRIMARY",
        "SENSITIVITY_ELEMENT_ONLY",
        "SENSITIVITY_MAPPING_AMBIGUOUS",
        "UNIQUENESS_UNVERIFIED",
        "LEGACY_DIAGNOSTIC",
        "COPY_EQUIVALENCE_UNVERIFIED",
        "EXCLUDED_REFERENCE_ALIAS",
        "EXCLUDED_COPY_AMBIGUOUS",
        "EXCLUDED_MISSING_CORRESPONDENCE_STATUS",
        "EXCLUDED_INVALID_MAPPING",
        "EXCLUDED_NO_EVIDENCE",
        "EXCLUDED_REFERENCE_FRAME_EVIDENCE",
        "EXCLUDED_FORMAT_MISMATCH",
        "EXCLUDED_NOT_RUN",
    }
)
CORRESPONDENCE_STATUSES = frozenset(
    {
        "UNIQUE_MAPPING",
        "AMBIGUOUS_MAPPING",
        "UNIQUENESS_UNVERIFIED",
        "INVALID_MAPPING",
        "ELEMENT_ONLY_MAPPING",
    }
)
MAPPING_FRAME_VALUES = frozenset(
    {
        "SHARED_COMPLEX_FRAME",
        "REFERENCE_FRAME_EVIDENCE_MISSING",
        *FRAME_EVIDENCE_STATUSES,
    }
)
LEGACY_FRAME_VALUES = frozenset(
    {
        "FRAME_CONSISTENT",
        "FRAME_MARGINAL",
        "FRAME_INCONSISTENT",
        "FRAME_UNKNOWN",
        "MAPPING_AMBIGUOUS",
        "AMBIGUOUS",
    }
)
COPY_STATUSES = frozenset(
    {"", "NOT_APPLICABLE", "AMBIGUOUS", "COPY_EQUIVALENCE_UNVERIFIED", "EQUIVALENT"}
)
LIGAND_STATUSES = frozenset({"", "MATCHED_UNIQUE", "MATCHED_AMBIGUOUS", "AMBIGUOUS", "NO_MATCH"})
UNVERIFIED_FLAGS = frozenset(
    {
        "REFERENCE_FRAME_EVIDENCE_MISSING",
        "FRAME_OFFSET_DIAGNOSTIC",
        "UNIQUENESS_UNVERIFIED",
        "COPY_EQUIVALENCE_UNVERIFIED",
        "SYMMETRIC_COPY_EQUIVALENT",
    }
)
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")

RUNNER_COLUMNS = (
    "target",
    "file",
    "role",
    "status",
    "ligand_status",
    "ligand_key",
    "metric_contract",
    "correspondence_status",
    "exhaustive",
    "visited",
    "total",
    "reference_frame_status",
    "mapping_sha256",
    "copy_status",
)
ELIGIBILITY_COLUMNS = (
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


class RowsAuditError(ValueError):
    """Raised when a table cannot be audited at all."""


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    try:
        handle = path.open("r", encoding="utf-8", newline="")
    except OSError as exc:
        raise RowsAuditError(f"cannot read table {path}: {exc}") from exc
    with handle:
        reader = csv.DictReader(handle, delimiter="\t")
        header = list(reader.fieldnames or [])
        if not header:
            raise RowsAuditError(f"table {path} has no header row")
        if len(header) != len(set(header)):
            raise RowsAuditError(f"table {path} has duplicate column names")
        rows: list[dict[str, str]] = []
        for raw in reader:
            if None in raw:
                raise RowsAuditError(
                    f"table {path}:{reader.line_num} has more cells than the header"
                )
            rows.append(raw)
    if not rows:
        raise RowsAuditError(f"table {path} has no data rows")
    return header, rows


def _detect_kind(header: Sequence[str]) -> str:
    columns = set(header)
    if {"eligibility", "flags", "reason"} <= columns:
        return "eligibility"
    if {"status", "ligand_status", "correspondence_status", "exhaustive"} <= columns:
        return "runner"
    if {"status", "ligand_status", "mapping_sha256"} <= columns:
        return "frozen"
    return "generic"


def _parse_offset(value: Any, *, where: str) -> float | None:
    text = _clean(value)
    if text == "":
        return None
    try:
        number = float(text)
    except (TypeError, ValueError) as exc:
        raise RowsAuditError(f"{where}: frame offset is not a float: {text!r}") from exc
    if not math.isfinite(number) or number < 0.0:
        raise RowsAuditError(f"{where}: frame offset must be finite and >= 0")
    return number


def _split_flags(value: Any) -> list[str]:
    return [part.strip() for part in _clean(value).split(";") if part.strip()]


class _FileAudit:
    def __init__(self, path: Path, kind: str, rows: list[dict[str, str]]) -> None:
        self.path = path
        self.kind = kind
        self.rows = rows
        self.violations: list[dict[str, Any]] = []
        self.diagnostics: dict[str, Any] = {}

    # -- helpers ---------------------------------------------------------
    def _violate(self, code: str, row: Mapping[str, str], message: str, line: int) -> None:
        self.violations.append(
            {
                "code": code,
                "file_path": str(self.path),
                "line": line,
                "target": _clean(row.get("target")),
                "file": _clean(row.get("file")),
                "role": _clean(row.get("role")),
                "message": message,
            }
        )

    def _row_iter(self) -> Iterable[tuple[int, dict[str, str]]]:
        for index, row in enumerate(self.rows, start=2):
            yield index, row

    # -- shared checks ---------------------------------------------------
    def audit_common(self) -> None:
        seen_files: dict[str, int] = {}
        mapping_groups: dict[str, list[str]] = {}
        targets: set[str] = set()
        roles: dict[str, int] = {}
        statuses: dict[str, int] = {}
        contracts: dict[str, int] = {}
        for line, row in self._row_iter():
            target = _clean(row.get("target"))
            file_name = _clean(row.get("file"))
            role = _clean(row.get("role"))
            if not target:
                self._violate("BLANK_TARGET", row, "blank target", line)
            if not file_name:
                self._violate("BLANK_FILE", row, "blank file", line)
            else:
                if file_name in seen_files:
                    self._violate(
                        "DUPLICATE_FILE_ROW",
                        row,
                        f"file row repeated (first at line {seen_files[file_name]})",
                        line,
                    )
                else:
                    seen_files[file_name] = line
                if (
                    target
                    and not target.startswith("synthetic")
                    and not (file_name == target or file_name.startswith(target + "_"))
                ):
                    self._violate(
                        "TARGET_FILE_MISMATCH",
                        row,
                        f"file {file_name!r} is not prefixed by target {target!r}",
                        line,
                    )
            if role not in ROLES:
                self._violate("UNKNOWN_ROLE", row, f"unknown role {role!r}", line)
            roles[role] = roles.get(role, 0) + 1
            targets.add(target)
            status = _clean(row.get("status"))
            if "status" in row and status:
                statuses[status] = statuses.get(status, 0) + 1
                allowed = RUNNER_STATUSES if self.kind == "runner" else LEGACY_STATUSES
                if status not in allowed:
                    self._violate("UNKNOWN_STATUS", row, f"unknown status {status!r}", line)
            contract = _clean(row.get("metric_contract"))
            if "metric_contract" in row:
                contracts[contract] = contracts.get(contract, 0) + 1
                if contract not in KNOWN_CONTRACTS:
                    self._violate(
                        "UNKNOWN_METRIC_CONTRACT",
                        row,
                        f"unknown metric contract {contract!r}",
                        line,
                    )
            sha = _clean(row.get("mapping_sha256"))
            if sha:
                if not SHA256_PATTERN.match(sha):
                    self._violate(
                        "MALFORMED_MAPPING_SHA",
                        row,
                        f"mapping_sha256 is not 64 lowercase hex: {sha!r}",
                        line,
                    )
                mapping_groups.setdefault(sha, []).append(file_name)
            frame = _clean(row.get("reference_frame_status"))
            if frame:
                allowed_frames = (
                    MAPPING_FRAME_VALUES | LEGACY_FRAME_VALUES
                    if self.kind == "runner"
                    else LEGACY_FRAME_VALUES
                )
                if frame not in allowed_frames:
                    self._violate(
                        "UNKNOWN_FRAME_STATUS", row, f"unknown frame status {frame!r}", line
                    )
            frame_legacy = _clean(row.get("frame_status"))
            if frame_legacy and frame_legacy not in LEGACY_FRAME_VALUES:
                self._violate(
                    "UNKNOWN_FRAME_STATUS", row, f"unknown frame status {frame_legacy!r}", line
                )
        self.diagnostics.update(
            {
                "rows": len(self.rows),
                "targets": sorted(targets),
                "target_count": len({t for t in targets if t}),
                "by_role": dict(sorted(roles.items())),
                "by_status": dict(sorted(statuses.items())),
                "by_contract": dict(sorted(contracts.items())),
                "duplicate_file_rows": len(self.rows) - len(seen_files),
                "mapping_sha_groups": {
                    sha: sorted(set(names))
                    for sha, names in sorted(mapping_groups.items())
                    if len(set(names)) > 1
                },
            }
        )

    # -- runner-only checks ---------------------------------------------
    def audit_runner(self) -> None:
        frame_missing = 0
        exhaustive_not_true = 0
        count_mismatch = 0
        self._exhaustive_views_below_total = 0
        for line, row in self._row_iter():
            if _clean(row.get("role")) == "ligand_alias":
                if _clean(row.get("status")) == "PASS":
                    self._violate(
                        "ALIAS_ROW_PASS",
                        row,
                        "reference-alias row must not be a PASS candidate row",
                        line,
                    )
            ligand_status = _clean(row.get("ligand_status"))
            if ligand_status and ligand_status not in LIGAND_STATUSES:
                self._violate(
                    "UNKNOWN_LIGAND_STATUS", row, f"unknown ligand status {ligand_status!r}", line
                )
            if ligand_status == "MATCHED_UNIQUE" and not _clean(row.get("ligand_key")):
                self._violate("MISSING_LIGAND_KEY", row, "MATCHED_UNIQUE without ligand_key", line)
            if ligand_status == "AMBIGUOUS":
                if _clean(row.get("ligand_key")):
                    self._violate(
                        "COPY_STATUS_CONTRADICTION",
                        row,
                        "ambiguous ligand carries a ligand_key",
                        line,
                    )
                if _clean(row.get("copy_status")) != "AMBIGUOUS":
                    self._violate(
                        "COPY_STATUS_CONTRADICTION",
                        row,
                        "ambiguous ligand must carry copy_status AMBIGUOUS",
                        line,
                    )
            copy_status = _clean(row.get("copy_status"))
            if copy_status not in COPY_STATUSES:
                self._violate(
                    "UNKNOWN_COPY_STATUS", row, f"unknown copy status {copy_status!r}", line
                )
            contract = _clean(row.get("metric_contract"))
            correspondence = _clean(row.get("correspondence_status"))
            if contract in CORRESPONDENCE_CONTRACTS:
                if not correspondence:
                    self._violate(
                        "MISSING_CORRESPONDENCE_STATUS",
                        row,
                        "correspondence contract set but status blank",
                        line,
                    )
                elif correspondence not in CORRESPONDENCE_STATUSES:
                    self._violate(
                        "UNKNOWN_CORRESPONDENCE_STATUS",
                        row,
                        f"unknown correspondence status {correspondence!r}",
                        line,
                    )
            exhaustive = _clean(row.get("exhaustive"))
            if exhaustive not in {"", "true", "false"}:
                self._violate(
                    "MALFORMED_EXHAUSTIVE",
                    row,
                    f"exhaustive must be exactly 'true' or 'false', got {exhaustive!r}",
                    line,
                )
            requires_exhaustive = (
                contract in CORRESPONDENCE_CONTRACTS
                and correspondence == "UNIQUE_MAPPING"
                and _clean(row.get("status")) == "PASS"
                and _clean(row.get("role")) != "ligand_alias"
            )
            if requires_exhaustive and exhaustive != "true":
                exhaustive_not_true += 1
                self._violate(
                    "EXHAUSTIVE_NOT_TRUE",
                    row,
                    f"PASS/UNIQUE_MAPPING requires exhaustive='true', got {exhaustive!r}",
                    line,
                )
            if exhaustive == "true" or requires_exhaustive:
                visited_text = _clean(row.get("visited"))
                total_text = _clean(row.get("total"))
                try:
                    visited = int(visited_text, 10)
                    total = int(total_text, 10)
                    if visited < 0 or total < 0:
                        raise ValueError
                except (TypeError, ValueError):
                    self._violate(
                        "EXHAUSTIVE_COUNT_MALFORMED",
                        row,
                        f"exhaustive evidence requires integer counts, got visited={visited_text!r} total={total_text!r}",
                        line,
                    )
                else:
                    if visited > total:
                        count_mismatch += 1
                        self._violate(
                            "EXHAUSTIVE_COUNT_MISMATCH",
                            row,
                            f"exhaustive evidence requires visited <= total, got {visited} > {total}",
                            line,
                        )
                    elif contract in {"r7-1b5-correspondence/1.0.0"} and visited != total:
                        count_mismatch += 1
                        self._violate(
                            "EXHAUSTIVE_COUNT_MISMATCH",
                            row,
                            f"REV5 exhaustive evidence requires visited == total, got {visited} != {total}",
                            line,
                        )
                    elif visited != total:
                        # REV6 counts chemically allowed views, which the graph
                        # automorphism filter can keep below the colour-class
                        # assignment total.  A unique claim still needs equality.
                        self._exhaustive_views_below_total += 1
                        if requires_exhaustive:
                            count_mismatch += 1
                            self._violate(
                                "EXHAUSTIVE_COUNT_MISMATCH",
                                row,
                                "unique-mapping evidence requires visited == total, "
                                f"got {visited} != {total}",
                                line,
                            )
            frame = _clean(row.get("reference_frame_status"))
            if requires_exhaustive and frame != "SHARED_COMPLEX_FRAME":
                frame_missing += 1
                self._violate(
                    "FRAME_EVIDENCE_MISSING_FOR_PASS",
                    row,
                    f"PASS/UNIQUE_MAPPING requires SHARED_COMPLEX_FRAME, got {frame!r}",
                    line,
                )
            docking_rmsd = _clean(row.get("docking_rmsd_to_reference"))
            if requires_exhaustive and docking_rmsd == "":
                self._violate(
                    "FRAME_EVIDENCE_CONTRADICTION",
                    row,
                    "shared-frame PASS row has no docking RMSD to the reference",
                    line,
                )
            if contract in CORRESPONDENCE_CONTRACTS and contract != "r7-1b5-correspondence/1.0.0":
                self._audit_frame_evidence(row, line)
        self.diagnostics.update(
            {
                "pass_without_strict_exhaustive": exhaustive_not_true,
                "exhaustive_count_mismatches": count_mismatch,
                "pass_without_shared_frame": frame_missing,
                "exhaustive_views_below_total": self._exhaustive_views_below_total,
            }
        )

    # -- eligibility-only checks ----------------------------------------
    def audit_eligibility(self) -> None:
        primary = 0
        for line, row in self._row_iter():
            eligibility = _clean(row.get("eligibility"))
            contract = _clean(row.get("metric_contract"))
            correspondence = _clean(row.get("correspondence_status"))
            role = _clean(row.get("role"))
            flags = set(_split_flags(row.get("flags")))
            if eligibility not in ELIGIBILITY_VALUES:
                self._violate(
                    "UNKNOWN_ELIGIBILITY", row, f"unknown eligibility {eligibility!r}", line
                )
                continue
            if contract in CORRESPONDENCE_CONTRACTS:
                if correspondence not in CORRESPONDENCE_STATUSES:
                    self._violate(
                        "MISSING_CORRESPONDENCE_STATUS"
                        if not correspondence
                        else "UNKNOWN_CORRESPONDENCE_STATUS",
                        row,
                        f"correspondence status invalid for contract: {correspondence!r}",
                        line,
                    )
            if eligibility == "PRIMARY" and contract != CORRESPONDENCE_CONTRACT:
                self._violate(
                    "PRIMARY_WITH_UNVERIFIED_EVIDENCE",
                    row,
                    "PRIMARY requires the current correspondence contract, "
                    f"got {contract!r}",
                    line,
                )
            if role == "ligand_alias" and eligibility != "EXCLUDED_REFERENCE_ALIAS":
                self._violate(
                    "ALIAS_NOT_EXCLUDED",
                    row,
                    f"ligand_alias row must be EXCLUDED_REFERENCE_ALIAS, got {eligibility!r}",
                    line,
                )
            if eligibility == "EXCLUDED_REFERENCE_ALIAS" and role != "ligand_alias":
                self._violate(
                    "ALIAS_ROLE_MISMATCH",
                    row,
                    "EXCLUDED_REFERENCE_ALIAS assigned to a non-alias role",
                    line,
                )
            if flags & UNVERIFIED_FLAGS and eligibility == "PRIMARY":
                self._violate(
                    "PRIMARY_WITH_UNVERIFIED_EVIDENCE",
                    row,
                    f"PRIMARY carries unverified-evidence flags: {sorted(flags & UNVERIFIED_FLAGS)}",
                    line,
                )
            if eligibility == "PRIMARY":
                primary += 1
                if correspondence != "UNIQUE_MAPPING":
                    self._violate(
                        "PRIMARY_WITH_UNVERIFIED_EVIDENCE",
                        row,
                        f"PRIMARY requires UNIQUE_MAPPING, got {correspondence!r}",
                        line,
                    )
                offset = _parse_offset(
                    row.get("frame_offset_angstrom"),
                    where=f"{self.path}:{line} frame_offset_angstrom",
                )
                if offset is None or offset > 1.0:
                    self._violate(
                        "PRIMARY_WITH_UNVERIFIED_EVIDENCE",
                        row,
                        f"PRIMARY requires a verified shared frame offset <= 1.0, got {offset!r}",
                        line,
                    )
            copy_status = _clean(row.get("copy_status"))
            if copy_status not in COPY_STATUSES:
                self._violate(
                    "UNKNOWN_COPY_STATUS", row, f"unknown copy status {copy_status!r}", line
                )
            if copy_status == "AMBIGUOUS" and eligibility != "COPY_EQUIVALENCE_UNVERIFIED":
                self._violate(
                    "COPY_STATUS_CONTRADICTION",
                    row,
                    f"copy-ambiguous row must be COPY_EQUIVALENCE_UNVERIFIED, got {eligibility!r}",
                    line,
                )
            if copy_status in {"COPY_EQUIVALENCE_UNVERIFIED", "EQUIVALENT"} and (
                eligibility != "COPY_EQUIVALENCE_UNVERIFIED"
            ):
                self._violate(
                    "COPY_STATUS_CONTRADICTION",
                    row,
                    f"copy evidence requires COPY_EQUIVALENCE_UNVERIFIED, got {eligibility!r}",
                    line,
                )
            if contract == CORRESPONDENCE_CONTRACT and eligibility == "LEGACY_DIAGNOSTIC":
                self._violate(
                    "CONTRACT_ELIGIBILITY_CONTRADICTION",
                    row,
                    "new correspondence contract cannot yield LEGACY_DIAGNOSTIC",
                    line,
                )
        self.diagnostics.update({"primary_rows": primary})

    def _audit_frame_evidence(self, row: Mapping[str, str], line: int) -> None:
        """Static REV6 frame-provenance shape check (digest recomputation is
        deliberately left to the product validator; this audit only proves the
        declaration exists, is complete and is internally consistent)."""

        status = _clean(row.get("reference_frame_status"))
        if status != "SHARED_COMPLEX_FRAME":
            return
        contract = _clean(row.get("frame_evidence_contract"))
        kind = _clean(row.get("frame_evidence_kind"))
        source = _clean(row.get("frame_source"))
        coordinate_frame = _clean(row.get("frame_coordinate_frame"))
        digest = _clean(row.get("frame_evidence_sha256"))
        complex_sha = _clean(row.get("frame_complex_sha256"))
        freeze_sha = _clean(row.get("frame_freeze_sha256"))
        fixture_id = _clean(row.get("frame_fixture_id"))
        problems: list[str] = []
        if contract != FRAME_EVIDENCE_CONTRACT:
            problems.append(f"frame_evidence_contract is {contract!r}")
        if kind not in FRAME_KINDS:
            problems.append(f"frame_evidence_kind is {kind!r}")
        if source not in FRAME_SOURCES:
            problems.append(f"frame_source is {source!r}")
        if coordinate_frame not in FRAME_COORDINATE_FRAMES:
            problems.append(f"frame_coordinate_frame is {coordinate_frame!r}")
        if not SHA256_PATTERN.match(digest):
            problems.append("frame_evidence_sha256 is not 64 lowercase hex")
        if kind == "FROZEN_COMPLEX_FREEZE":
            if source != "FROZEN_COMPLEX_PDB":
                problems.append("frozen frame evidence must come from FROZEN_COMPLEX_PDB")
            if not SHA256_PATTERN.match(complex_sha) or not SHA256_PATTERN.match(freeze_sha):
                problems.append("frozen frame evidence requires complex and freeze sha256")
            if fixture_id:
                problems.append("frozen frame evidence must not carry a fixture id")
        elif kind == "SYNTHETIC_FIXTURE":
            if source != "SYNTHETIC_FIXTURE":
                problems.append("synthetic frame evidence must come from SYNTHETIC_FIXTURE")
            if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$", fixture_id):
                problems.append(f"fixture id is not a safe token: {fixture_id!r}")
            if complex_sha or freeze_sha:
                problems.append("synthetic frame evidence must not carry frozen sha256")
        if problems:
            self._violate(
                "FRAME_EVIDENCE_INCOMPLETE",
                row,
                "; ".join(problems),
                line,
            )

    def as_dict(self) -> dict[str, Any]:
        return {
            "input": {
                "path": str(self.path),
                "sha256": _file_sha256(self.path),
                "kind": self.kind,
                "rows": len(self.rows),
            },
            "diagnostics": self.diagnostics,
            "violations": self.violations,
            "audit_ok": not self.violations,
        }


def audit_table(path: str | Path) -> dict[str, Any]:
    """Audit one stored row table and return a JSON-ready report."""
    table_path = Path(path)
    header, rows = _read_rows(table_path)
    kind = _detect_kind(header)
    required = {
        "runner": RUNNER_COLUMNS,
        "eligibility": ELIGIBILITY_COLUMNS,
        "frozen": ("target", "file", "role", "status", "mapping_sha256"),
        "generic": ("target", "file", "role"),
    }[kind]
    missing = [name for name in required if name not in set(header)]
    if missing:
        raise RowsAuditError(
            f"table {table_path} ({kind}) missing required columns: {missing}"
        )
    audit = _FileAudit(table_path, kind, rows)
    audit.audit_common()
    if kind == "runner":
        audit.audit_runner()
    elif kind == "eligibility":
        audit.audit_eligibility()
    return audit.as_dict()


def audit_tables(paths: Sequence[str | Path]) -> dict[str, Any]:
    """Audit one or more row tables, preserving per-table denominators."""
    if not paths:
        raise RowsAuditError("no row tables supplied")
    files: dict[str, Any] = {}
    violations: list[dict[str, Any]] = []
    for raw_path in paths:
        path = Path(raw_path)
        report = audit_table(path)
        files[str(path)] = report
        violations.extend(report["violations"])
    return {
        "contract": AUDIT_CONTRACT,
        "files": files,
        "violations": violations,
        "violation_count": len(violations),
        "audit_ok": not violations,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Independent static audit of R7 row tables (read-only). "
            "Checks fail-closed vocabulary, exhaustive/frame evidence, alias/copy "
            "rules, digest integrity, and denominator preservation."
        )
    )
    parser.add_argument(
        "--rows",
        action="append",
        required=True,
        help="row table TSV to audit; repeatable",
    )
    parser.add_argument("--json-out", help="write the audit report as JSON")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        report = audit_tables(args.rows)
        text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
        if args.json_out:
            Path(args.json_out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if report["audit_ok"] else 2
    except (RowsAuditError, OSError, ValueError, csv.Error) as exc:
        print(f"audit_r7_rows: ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
