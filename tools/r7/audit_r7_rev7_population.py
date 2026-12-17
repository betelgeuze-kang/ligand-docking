#!/usr/bin/env python3
"""Independent static audit of an R7-1A3B REV7 population result (read-only).

This tool audits *stored* REV7 result rows and the optional run record. It
never imports the docking engine, never reloads CASF inputs, never reads
coordinates, and never calls a scorer. Every check is recomputed here from
the stored TSV/JSON text against independent copies of the approved REV7
pins and contract IDs, so a producer bug or a later edit to the stored rows
cannot be hidden by trusting the producer's own eligibility column.

Checks:

* schema (the 35 REV7 row columns, no duplicates, approved target set);
* independent eligibility recomputation from the raw row fields and
  comparison with the stored ``eligibility`` column;
* independent denominator recomputation and per-target breakdown
  (Original / Unique / Primary / Sensitivity / Unverified / Excluded /
  Failed) with funnel identities;
* strict PRIMARY-row invariants: role/status, literal exhaustive="true",
  visited == total > 0, pocket SUBSET_VERIFIED, approved complex SHA for the
  target, approved freeze SHA ``a86603af...``, approved contract IDs;
* no LEGACY_DIAGNOSTIC row and no non-REV7 correspondence contract;
* 4ivc numbered rows are all COPY_EQUIVALENCE_UNVERIFIED with the expected
  count;
* status / coordinate / pocket consistency invariants;
* distributions of graph scope, mapping gap, docking/aligned RMSD and the
  receptor-pocket subset computed from the stored rows;
* run-record cross-checks when ``--run-json`` is provided (run, selection,
  correspondence and frame-evidence contract IDs, pins, counts and
  denominator).

Tampering with a coordinate-derived field, status, eligibility or contract
cell in the TSV (or the run-record contract/counts) makes ``audit_ok`` false
and the process exits 1. The expected population sizes default to the frozen
REV7 population (370 rows, 71 4ivc COPY_EQUIVALENCE_UNVERIFIED rows) and are
overridable only for synthetic fixtures.

Usage::

    python3 tools/r7/audit_r7_rev7_population.py \
      --rows r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv \
      --run-json r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.json \
      --json-out audit.json
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import statistics
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

AUDIT_CONTRACT = "r7-independent-rev7-population-audit/1.0.0"

APPROVED_TARGETS: tuple[str, ...] = ("1gpk", "2xb8", "3b27", "3uo4", "4ivc")
APPROVED_COMPLEX_SHA256: dict[str, str] = {
    "1gpk": "e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08",
    "2xb8": "72cf49407f23d6649d7f67c505cc0a5f6ea774a059b9265a8faba331bbb8d652",
    "3b27": "27c68d5b56c8dc62c91dd057b8c4bff3cb405aac35a9165caada7b1ff1324361",
    "3uo4": "c3d819db7b24e3be4306cec4ce15b2765c9eaad350fdd6b7f14ccb29f693d372",
    "4ivc": "c1a395e4f3d53078b1ac56dd93fd09dd83db35f9a18637e05717a918e60a8d6f",
}
APPROVED_FREEZE_SHA256 = (
    "a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30"
)
APPROVED_MANIFEST_SHA256 = (
    "182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c"
)
APPROVED_COMPLEX_FREEZE_CONTRACT = "r7-1a3b-correspondence/1.0.0"
CORRESPONDENCE_CONTRACT = "r7-1b7-correspondence/1.0.0"
FRAME_EVIDENCE_CONTRACT = "r7-1b6-frame-evidence/1.0.0"
SELECTION_CONTRACT = "r7-1b7-selection-rules/1.0.0"
RUN_CONTRACT = "r7-1b7-run/3.1.0"

FRAME_KIND_FROZEN_COMPLEX = "FROZEN_COMPLEX_FREEZE"
FRAME_SOURCE_FROZEN_COMPLEX = "FROZEN_COMPLEX_PDB"
FRAME_COORDINATE_CARTESIAN = "CARTESIAN_FROZEN_COMPLEX"
SHARED_COMPLEX_FRAME = "SHARED_COMPLEX_FRAME"

ROW_COLUMNS: tuple[str, ...] = (
    "target",
    "file",
    "role",
    "status",
    "detail",
    "ligand_status",
    "ligand_key",
    "metric_contract",
    "aligned_conformer_rmsd",
    "docking_rmsd_to_reference",
    "reference_frame_status",
    "frame_source",
    "frame_evidence_contract",
    "frame_evidence_kind",
    "frame_coordinate_frame",
    "frame_complex_sha256",
    "frame_freeze_sha256",
    "frame_fixture_id",
    "frame_evidence_sha256",
    "best",
    "second",
    "gap",
    "visited",
    "total",
    "exhaustive",
    "candidates",
    "pocket_status",
    "pocket_fraction",
    "unit_status",
    "mapping_sha256",
    "atoms",
    "correspondence_status",
    "graph_scope",
    "copy_status",
    "eligibility",
)

PRIMARY = "PRIMARY"
SENSITIVITY_MAPPING_AMBIGUOUS = "SENSITIVITY_MAPPING_AMBIGUOUS"
SENSITIVITY_ELEMENT_ONLY = "SENSITIVITY_ELEMENT_ONLY"
UNIQUENESS_UNVERIFIED = "UNIQUENESS_UNVERIFIED"
COPY_EQUIVALENCE_UNVERIFIED = "COPY_EQUIVALENCE_UNVERIFIED"
LEGACY_DIAGNOSTIC = "LEGACY_DIAGNOSTIC"
EXCLUDED_REFERENCE_ALIAS = "EXCLUDED_REFERENCE_ALIAS"
EXCLUDED_FORMAT_MISMATCH = "EXCLUDED_FORMAT_MISMATCH"
EXCLUDED_NOT_RUN = "EXCLUDED_NOT_RUN"
EXCLUDED_COPY_AMBIGUOUS = "EXCLUDED_COPY_AMBIGUOUS"
EXCLUDED_INVALID_MAPPING = "EXCLUDED_INVALID_MAPPING"
EXCLUDED_MISSING_CORRESPONDENCE_STATUS = "EXCLUDED_MISSING_CORRESPONDENCE_STATUS"
EXCLUDED_NO_EVIDENCE = "EXCLUDED_NO_EVIDENCE"
EXCLUDED_REFERENCE_FRAME_EVIDENCE = "EXCLUDED_REFERENCE_FRAME_EVIDENCE"
EXCLUDED_POCKET_EVIDENCE = "EXCLUDED_POCKET_EVIDENCE"
EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS = "EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS"

ELIGIBILITY_BUCKETS = frozenset(
    {
        PRIMARY,
        SENSITIVITY_MAPPING_AMBIGUOUS,
        SENSITIVITY_ELEMENT_ONLY,
        UNIQUENESS_UNVERIFIED,
        COPY_EQUIVALENCE_UNVERIFIED,
        LEGACY_DIAGNOSTIC,
        EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS,
        EXCLUDED_COPY_AMBIGUOUS,
        EXCLUDED_INVALID_MAPPING,
        EXCLUDED_MISSING_CORRESPONDENCE_STATUS,
        EXCLUDED_REFERENCE_ALIAS,
        EXCLUDED_FORMAT_MISMATCH,
        EXCLUDED_NOT_RUN,
        EXCLUDED_NO_EVIDENCE,
        EXCLUDED_REFERENCE_FRAME_EVIDENCE,
        EXCLUDED_POCKET_EVIDENCE,
    }
)

UNIQUE_MAPPING = "UNIQUE_MAPPING"
AMBIGUOUS_MAPPING = "AMBIGUOUS_MAPPING"
ELEMENT_ONLY_MAPPING = "ELEMENT_ONLY_MAPPING"
INVALID_MAPPING = "INVALID_MAPPING"
MAPPING_STATUSES = frozenset(
    {
        UNIQUE_MAPPING,
        AMBIGUOUS_MAPPING,
        "UNIQUENESS_UNVERIFIED",
        INVALID_MAPPING,
        ELEMENT_ONLY_MAPPING,
    }
)
GRAPH_SCOPES = frozenset(
    {"ELEMENT_CONNECTIVITY_PRESERVING", "ELEMENTS_ONLY", ""}
)
ROLES = frozenset({"numbered_candidate", "ligand_alias"})
STATUSES = frozenset(
    {"PASS", "AMBIGUOUS", "FAILED", "FORMAT_MISMATCH", "NOT_RUN"}
)
POCKET_STATUSES = frozenset({"SUBSET_VERIFIED", "PARTIAL_SUBSET", "NOT_SUBSET"})
UNIT_STATUSES = frozenset({"PLAUSIBLE_ANGSTROM", "NANOMETER_SUSPECT", "OUT_OF_RANGE"})
POCKET_SUBSET_VERIFIED = "SUBSET_VERIFIED"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
UINT_RE = re.compile(r"^[0-9]+$")


def _is_sha256(text: object) -> bool:
    return isinstance(text, str) and bool(SHA256_RE.match(text))


def _strict_int(text: object) -> int | None:
    if not isinstance(text, str) or not UINT_RE.match(text):
        return None
    return int(text)


def _strict_float(text: object) -> float | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0.0:
        return None
    return value


def _as_number(text: object) -> float | None:
    """Like _strict_float but also allows signed values for diagnostics."""
    if not isinstance(text, str) or not text:
        return None
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _row_text(row: Mapping[str, object], key: str) -> str:
    value = row.get(key, "")
    return "" if value is None else str(value)


def _frame_pin_problems(row: Mapping[str, object]) -> list[str]:
    """Fail-closed frozen-complex frame/pin evidence check (independent)."""
    problems: list[str] = []
    if _row_text(row, "reference_frame_status") != SHARED_COMPLEX_FRAME:
        problems.append(
            "reference_frame_status is "
            f"{_row_text(row, 'reference_frame_status')!r}, not "
            f"{SHARED_COMPLEX_FRAME!r}"
        )
    expected_fields = {
        "frame_source": FRAME_SOURCE_FROZEN_COMPLEX,
        "frame_evidence_contract": FRAME_EVIDENCE_CONTRACT,
        "frame_evidence_kind": FRAME_KIND_FROZEN_COMPLEX,
        "frame_coordinate_frame": FRAME_COORDINATE_CARTESIAN,
    }
    for column, expected in expected_fields.items():
        value = _row_text(row, column)
        if value != expected:
            problems.append(f"{column} is {value!r}, not {expected!r}")
    target = _row_text(row, "target")
    if target not in APPROVED_COMPLEX_SHA256:
        problems.append(f"target {target!r} is not an approved REV7 target")
    else:
        complex_sha = _row_text(row, "frame_complex_sha256")
        if complex_sha != APPROVED_COMPLEX_SHA256[target]:
            problems.append(
                f"frame_complex_sha256 {complex_sha!r} is not the approved "
                f"pin for target {target!r}"
            )
    freeze_sha = _row_text(row, "frame_freeze_sha256")
    if freeze_sha != APPROVED_FREEZE_SHA256:
        problems.append(
            f"frame_freeze_sha256 {freeze_sha!r} is not the approved freeze "
            f"pin {APPROVED_FREEZE_SHA256!r}"
        )
    if _row_text(row, "frame_fixture_id"):
        problems.append("frame_fixture_id is non-empty for frozen complex evidence")
    for column in ("frame_evidence_sha256", "frame_complex_sha256", "frame_freeze_sha256"):
        if not _is_sha256(_row_text(row, column)):
            problems.append(f"{column} is not a lowercase sha256")
    return problems


def _unique_claim_problems(row: Mapping[str, object]) -> list[str]:
    problems: list[str] = []
    exhaustive = _row_text(row, "exhaustive")
    if exhaustive != "true":
        problems.append(f"exhaustive is {exhaustive!r}, not the literal 'true'")
    visited = _strict_int(_row_text(row, "visited"))
    total = _strict_int(_row_text(row, "total"))
    if visited is None:
        problems.append("visited is not a bare non-negative integer")
    if total is None:
        problems.append("total is not a bare non-negative integer")
    if visited is not None and total is not None:
        if visited <= 0 or total <= 0:
            problems.append("zero candidates: visited and total must be positive")
        elif visited != total:
            problems.append(f"visited ({visited}) != total ({total})")
    best = _strict_float(_row_text(row, "best"))
    if best is None:
        problems.append("best aligned RMSD is missing or not a finite non-negative number")
    for name in ("second", "gap"):
        text = _row_text(row, name)
        if text and _strict_float(text) is None:
            problems.append(f"{name} is not a finite non-negative number")
    if best is not None:
        second = _strict_float(_row_text(row, "second"))
        if second is not None and second + 1e-9 < best:
            problems.append("second aligned RMSD is smaller than the best")
    return problems


def recompute_eligibility(row: Mapping[str, object]) -> tuple[str, str]:
    """Independently recompute the REV7 eligibility bucket for one row."""
    role = _row_text(row, "role")
    status = _row_text(row, "status")
    metric = _row_text(row, "metric_contract")
    correspondence_status = _row_text(row, "correspondence_status")
    copy_status = _row_text(row, "copy_status")
    ligand_status = _row_text(row, "ligand_status")
    if role == "ligand_alias":
        return EXCLUDED_REFERENCE_ALIAS, "reference alias row"
    if status == "FORMAT_MISMATCH":
        return EXCLUDED_FORMAT_MISMATCH, "file format mismatch"
    if status == "NOT_RUN":
        return EXCLUDED_NOT_RUN, "not evaluated"
    if status == "AMBIGUOUS" or ligand_status == "AMBIGUOUS":
        return COPY_EQUIVALENCE_UNVERIFIED, "ambiguous ligand copy/identity"
    if metric != CORRESPONDENCE_CONTRACT:
        return LEGACY_DIAGNOSTIC, "not the REV7 correspondence contract"
    if copy_status == "AMBIGUOUS":
        return EXCLUDED_COPY_AMBIGUOUS, "copies are not interchangeable"
    if copy_status in (COPY_EQUIVALENCE_UNVERIFIED, "EQUIVALENT"):
        return COPY_EQUIVALENCE_UNVERIFIED, "copy equivalence unverified"
    if correspondence_status not in MAPPING_STATUSES:
        return EXCLUDED_MISSING_CORRESPONDENCE_STATUS, "unrecognised correspondence status"
    if correspondence_status == ELEMENT_ONLY_MAPPING:
        return SENSITIVITY_ELEMENT_ONLY, "element-only mapping"
    if correspondence_status == AMBIGUOUS_MAPPING:
        return SENSITIVITY_MAPPING_AMBIGUOUS, "ambiguous mapping"
    if correspondence_status == "UNIQUENESS_UNVERIFIED":
        return UNIQUENESS_UNVERIFIED, "uniqueness not established"
    if correspondence_status == INVALID_MAPPING:
        return EXCLUDED_INVALID_MAPPING, "invalid mapping"
    if correspondence_status == UNIQUE_MAPPING:
        problems = _unique_claim_problems(row)
        if problems:
            return UNIQUENESS_UNVERIFIED, "invalid uniqueness evidence: " + "; ".join(problems)
    frame_problems = _frame_pin_problems(row)
    if frame_problems:
        return (
            EXCLUDED_REFERENCE_FRAME_EVIDENCE,
            "frame evidence rejected: " + "; ".join(frame_problems),
        )
    if _row_text(row, "pocket_status") != POCKET_SUBSET_VERIFIED:
        return EXCLUDED_POCKET_EVIDENCE, "pocket evidence is not SUBSET_VERIFIED"
    if status == "PASS" and role == "numbered_candidate":
        return PRIMARY, "verified"
    return EXCLUDED_NO_EVIDENCE, f"status {status!r} with role {role!r}"


def _coordinate_problems(row: Mapping[str, object]) -> list[str]:
    problems: list[str] = []
    aligned = _strict_float(_row_text(row, "aligned_conformer_rmsd"))
    docking = _strict_float(_row_text(row, "docking_rmsd_to_reference"))
    best = _strict_float(_row_text(row, "best"))
    second_text = _row_text(row, "second")
    second = _strict_float(second_text) if second_text else None
    gap_text = _row_text(row, "gap")
    gap = _strict_float(gap_text) if gap_text else None
    for name in ("aligned_conformer_rmsd", "docking_rmsd_to_reference"):
        if _strict_float(_row_text(row, name)) is None:
            problems.append(f"{name} is missing, negative, or non-finite")
    if aligned is not None and docking is not None and docking + 1e-9 < aligned:
        problems.append(
            f"docking_rmsd_to_reference ({docking}) < aligned_conformer_rmsd ({aligned})"
        )
    if best is None:
        problems.append("best is missing, negative, or non-finite")
    if aligned is not None and best is not None and abs(aligned - best) > 1e-9:
        problems.append(f"aligned_conformer_rmsd ({aligned}) != best ({best})")
    if bool(second_text) != bool(gap_text):
        problems.append("second and gap must be present or absent together")
    if second is not None and best is not None:
        if second + 1e-9 < best:
            problems.append(f"second ({second}) < best ({best})")
        if gap is not None and abs(gap - (second - best)) > 1e-5:
            problems.append(
                f"gap ({gap}) != second - best ({second - best:.6f})"
            )
    visited = _strict_int(_row_text(row, "visited"))
    total = _strict_int(_row_text(row, "total"))
    if visited is None or total is None:
        problems.append("visited/total are not bare non-negative integers")
    elif visited < 1 or total < 1 or visited > total:
        problems.append(f"visited ({visited}) / total ({total}) outside 1..total")
    if _row_text(row, "exhaustive") not in ("true", "false"):
        problems.append("exhaustive is not literal 'true' or 'false'")
    pocket_status = _row_text(row, "pocket_status")
    if pocket_status not in POCKET_STATUSES:
        problems.append(f"unknown pocket_status {pocket_status!r}")
    fraction = _strict_float(_row_text(row, "pocket_fraction"))
    if fraction is None or fraction > 1.0 + 1e-9:
        problems.append("pocket_fraction is missing, negative, or greater than 1")
    else:
        if pocket_status == POCKET_SUBSET_VERIFIED and abs(fraction - 1.0) > 1e-9:
            problems.append(
                f"pocket_status SUBSET_VERIFIED with pocket_fraction {fraction}"
            )
        if pocket_status == "PARTIAL_SUBSET" and fraction >= 1.0 - 1e-9:
            problems.append(
                f"pocket_status PARTIAL_SUBSET with pocket_fraction {fraction}"
            )
    if _row_text(row, "unit_status") not in UNIT_STATUSES:
        problems.append(
            f"unknown unit_status {_row_text(row, 'unit_status')!r}"
        )
    if _row_text(row, "graph_scope") not in GRAPH_SCOPES:
        problems.append(f"unknown graph_scope {_row_text(row, 'graph_scope')!r}")
    if _row_text(row, "correspondence_status") not in (
        MAPPING_STATUSES | {""}
    ):
        problems.append(
            "unknown correspondence_status "
            f"{_row_text(row, 'correspondence_status')!r}"
        )
    if _row_text(row, "role") not in ROLES:
        problems.append(f"unknown role {_row_text(row, 'role')!r}")
    if _row_text(row, "status") not in STATUSES:
        problems.append(f"unknown status {_row_text(row, 'status')!r}")
    if _row_text(row, "eligibility") not in ELIGIBILITY_BUCKETS:
        problems.append(f"unknown eligibility {_row_text(row, 'eligibility')!r}")
    return problems


def _status_problems(row: Mapping[str, object]) -> list[str]:
    status = _row_text(row, "status")
    detail = _row_text(row, "detail")
    problems: list[str] = []
    if status == "PASS":
        if detail:
            problems.append("PASS row carries a non-empty detail")
        if _row_text(row, "pocket_status") != POCKET_SUBSET_VERIFIED:
            problems.append("PASS row does not have pocket_status SUBSET_VERIFIED")
        if _row_text(row, "unit_status") != "PLAUSIBLE_ANGSTROM":
            problems.append("PASS row does not have unit_status PLAUSIBLE_ANGSTROM")
        if not _row_text(row, "correspondence_status"):
            problems.append("PASS row carries no correspondence_status")
        if not _row_text(row, "best"):
            problems.append("PASS row carries no best aligned RMSD")
    elif status == "AMBIGUOUS":
        if not detail:
            problems.append("AMBIGUOUS row carries no detail")
        if _row_text(row, "ligand_status") != "AMBIGUOUS":
            problems.append("AMBIGUOUS row has non-AMBIGUOUS ligand_status")
        if _row_text(row, "copy_status") != "AMBIGUOUS":
            problems.append("AMBIGUOUS row has non-AMBIGUOUS copy_status")
    elif status == "FAILED":
        if not detail:
            problems.append("FAILED row carries no detail")
    return problems


def _contract_problems(row: Mapping[str, object]) -> list[str]:
    problems: list[str] = []
    metric = _row_text(row, "metric_contract")
    if metric != CORRESPONDENCE_CONTRACT:
        problems.append(
            f"metric_contract is {metric!r}, not {CORRESPONDENCE_CONTRACT!r}"
        )
    frame_contract = _row_text(row, "frame_evidence_contract")
    if frame_contract != FRAME_EVIDENCE_CONTRACT:
        problems.append(
            "frame_evidence_contract is "
            f"{frame_contract!r}, not {FRAME_EVIDENCE_CONTRACT!r}"
        )
    return problems


def _primary_problems(row: Mapping[str, object]) -> list[str]:
    problems: list[str] = []
    if _row_text(row, "role") != "numbered_candidate":
        problems.append(f"role is {_row_text(row, 'role')!r}")
    if _row_text(row, "status") != "PASS":
        problems.append(f"status is {_row_text(row, 'status')!r}")
    if _row_text(row, "exhaustive") != "true":
        problems.append(
            f"exhaustive is {_row_text(row, 'exhaustive')!r}, not literal 'true'"
        )
    visited = _strict_int(_row_text(row, "visited"))
    total = _strict_int(_row_text(row, "total"))
    if visited is None or total is None or visited <= 0 or total <= 0 or visited != total:
        problems.append(
            f"visited ({_row_text(row, 'visited')!r}) / total "
            f"({_row_text(row, 'total')!r}) not positive equal integers"
        )
    if _row_text(row, "pocket_status") != POCKET_SUBSET_VERIFIED:
        problems.append(
            f"pocket_status is {_row_text(row, 'pocket_status')!r}"
        )
    target = _row_text(row, "target")
    if target not in APPROVED_COMPLEX_SHA256:
        problems.append(f"target {target!r} is not approved")
    else:
        if _row_text(row, "frame_complex_sha256") != APPROVED_COMPLEX_SHA256[target]:
            problems.append("frame_complex_sha256 does not match the target pin")
    if _row_text(row, "frame_freeze_sha256") != APPROVED_FREEZE_SHA256:
        problems.append("frame_freeze_sha256 does not match the approved freeze")
    if _row_text(row, "metric_contract") != CORRESPONDENCE_CONTRACT:
        problems.append("metric_contract is not the REV7 correspondence contract")
    if _row_text(row, "frame_evidence_contract") != FRAME_EVIDENCE_CONTRACT:
        problems.append("frame_evidence_contract is not the REV7 frame contract")
    if _row_text(row, "reference_frame_status") != SHARED_COMPLEX_FRAME:
        problems.append("reference_frame_status is not SHARED_COMPLEX_FRAME")
    if _row_text(row, "frame_evidence_kind") != FRAME_KIND_FROZEN_COMPLEX:
        problems.append("frame_evidence_kind is not FROZEN_COMPLEX_FREEZE")
    if _row_text(row, "frame_source") != FRAME_SOURCE_FROZEN_COMPLEX:
        problems.append("frame_source is not FROZEN_COMPLEX_PDB")
    if _row_text(row, "frame_coordinate_frame") != FRAME_COORDINATE_CARTESIAN:
        problems.append("frame_coordinate_frame is not CARTESIAN_FROZEN_COMPLEX")
    if _row_text(row, "frame_fixture_id"):
        problems.append("frame_fixture_id is non-empty")
    if not _is_sha256(_row_text(row, "frame_evidence_sha256")):
        problems.append("frame_evidence_sha256 is not a lowercase sha256")
    aligned = _strict_float(_row_text(row, "aligned_conformer_rmsd"))
    best = _strict_float(_row_text(row, "best"))
    if aligned is None or best is None or abs(aligned - best) > 1e-9:
        problems.append("aligned_conformer_rmsd and best are missing or disagree")
    if _strict_float(_row_text(row, "docking_rmsd_to_reference")) is None:
        problems.append("docking_rmsd_to_reference is missing or non-finite")
    if _row_text(row, "detail"):
        problems.append("PRIMARY row carries a non-empty detail")
    return problems


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_rows(path: Path) -> tuple[list[str], list[dict[str, str]], list[str]]:
    """Read the TSV strictly; return header, rows, schema problems."""
    schema_problems: list[str] = []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        header = list(reader.fieldnames or [])
        raw_rows = list(reader)
    if tuple(header) != ROW_COLUMNS:
        missing = [c for c in ROW_COLUMNS if c not in header]
        extra = [c for c in header if c not in ROW_COLUMNS]
        schema_problems.append(
            "header does not match the 35 REV7 row columns exactly; "
            f"missing={missing} extra={extra} ordered={tuple(header) == ROW_COLUMNS}"
        )
    rows: list[dict[str, str]] = []
    for index, raw in enumerate(raw_rows, start=2):
        if None in raw:
            schema_problems.append(
                f"row {index} has extra tab-separated field(s): {raw[None]!r}"
            )
        row = {}
        for column in ROW_COLUMNS:
            value = raw.get(column, "")
            if value is None:
                schema_problems.append(f"row {index} is missing column {column!r}")
                value = ""
            row[column] = str(value)
        rows.append(row)
    return header, rows, schema_problems


def _status_counts(rows: Sequence[Mapping[str, str]]) -> dict[str, int]:
    counts = Counter(row.get("status", "") for row in rows)
    return {key: counts.get(key, 0) for key in sorted(STATUSES)}


def _eligibility_counts(rows: Sequence[Mapping[str, str]]) -> dict[str, int]:
    counts = Counter(row.get("eligibility", "") for row in rows)
    return {key: value for key, value in sorted(counts.items()) if value}


def _denominator(counts: Mapping[str, int], total_rows: int) -> dict[str, Any]:
    accounted = 0
    unexpected: list[str] = []
    negative: list[str] = []
    for eligibility, count in sorted(counts.items()):
        if isinstance(count, bool) or not isinstance(count, int):
            unexpected.append(str(eligibility))
            continue
        if count < 0:
            negative.append(str(eligibility))
            continue
        if eligibility in ELIGIBILITY_BUCKETS:
            accounted += count
        else:
            unexpected.append(str(eligibility))
    return {
        "total_rows": total_rows,
        "accounted_rows": accounted,
        "unaccounted_rows": total_rows - accounted,
        "unexpected_eligibilities": unexpected,
        "negative_counts": negative,
        "ok": accounted == total_rows and not unexpected and not negative,
    }


def _budgeted_counts(
    counts: Mapping[str, int],
) -> dict[str, int]:
    return {key: value for key, value in sorted(counts.items()) if value}


def _percentile(ordered: Sequence[float], fraction: float) -> float:
    if not ordered:
        raise ValueError("empty")
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _stats(values: Iterable[float]) -> dict[str, Any]:
    ordered = sorted(values)
    if not ordered:
        return {"count": 0}
    def rounded(value):
        return round(float(value), 6)

    return {
        "count": len(ordered),
        "min": rounded(ordered[0]),
        "p25": rounded(_percentile(ordered, 0.25)),
        "median": rounded(statistics.median(ordered)),
        "p75": rounded(_percentile(ordered, 0.75)),
        "max": rounded(ordered[-1]),
        "mean": rounded(statistics.fmean(ordered)),
    }


def _numeric_values(
    rows: Sequence[Mapping[str, str]], column: str
) -> tuple[list[float], int]:
    values: list[float] = []
    missing = 0
    for row in rows:
        text = row.get(column, "")
        value = _strict_float(text)
        if value is None:
            if text:
                # Malformed non-empty values are reported by coordinate checks.
                missing += 0
            else:
                missing += 1
            continue
        values.append(value)
    return values, missing


def _per_target(rows: Sequence[Mapping[str, str]]) -> dict[str, dict[str, Any]]:
    breakdown: dict[str, dict[str, Any]] = {}
    for target in APPROVED_TARGETS:
        sub = [row for row in rows if row.get("target") == target]
        numbered = [row for row in sub if row.get("role") == "numbered_candidate"]
        aliases = len(sub) - len(numbered)
        eligibility = Counter(row.get("eligibility", "") for row in numbered)
        primary = eligibility.get(PRIMARY, 0)
        sensitivity = (
            eligibility.get(SENSITIVITY_MAPPING_AMBIGUOUS, 0)
            + eligibility.get(SENSITIVITY_ELEMENT_ONLY, 0)
        )
        unverified = (
            eligibility.get(UNIQUENESS_UNVERIFIED, 0)
            + eligibility.get(COPY_EQUIVALENCE_UNVERIFIED, 0)
        )
        excluded = sum(
            count
            for bucket, count in eligibility.items()
            if bucket.startswith("EXCLUDED_")
        )
        legacy = eligibility.get(LEGACY_DIAGNOSTIC, 0)
        original = len(sub)
        unique = len(numbered)
        status_counts = Counter(row.get("status", "") for row in sub)
        breakdown[target] = {
            "original": original,
            "unique": unique,
            "aliases": aliases,
            "primary": primary,
            "sensitivity": sensitivity,
            "unverified": unverified,
            "excluded": excluded,
            "legacy": legacy,
            "failed": status_counts.get("FAILED", 0),
            "pass": status_counts.get("PASS", 0),
            "ambiguous": status_counts.get("AMBIGUOUS", 0),
            "eligibility": _budgeted_counts(eligibility),
            "funnel_ok": (
                original == unique + aliases
                and unique
                == primary + sensitivity + unverified + excluded + legacy
            ),
        }
    return breakdown


def _distributions(rows: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    gap_values, gap_missing = _numeric_values(rows, "gap")
    docking_values, docking_missing = _numeric_values(rows, "docking_rmsd_to_reference")
    aligned_values, aligned_missing = _numeric_values(rows, "aligned_conformer_rmsd")
    pocket_values, pocket_missing = _numeric_values(rows, "pocket_fraction")
    primary_rows = [row for row in rows if row.get("eligibility") == PRIMARY]
    gap_by_target = {}
    for target in APPROVED_TARGETS:
        target_gaps, _ = _numeric_values(
            [row for row in rows if row.get("target") == target], "gap"
        )
        gap_by_target[target] = {
            **_stats(target_gaps),
            "lt_0_25": sum(1 for value in target_gaps if value < 0.25),
            "lt_0_5": sum(1 for value in target_gaps if value < 0.5),
        }
    docking_by_target = {}
    aligned_by_target = {}
    pocket_by_target = {}
    for target in APPROVED_TARGETS:
        sub = [row for row in rows if row.get("target") == target]
        d_values, _ = _numeric_values(sub, "docking_rmsd_to_reference")
        a_values, _ = _numeric_values(sub, "aligned_conformer_rmsd")
        docking_by_target[target] = _stats(d_values)
        aligned_by_target[target] = _stats(a_values)
        pocket_by_target[target] = {
            "status_counts": _budgeted_counts(
                Counter(row.get("pocket_status", "") for row in sub)
            ),
            "fraction_stats": _stats(
                value
                for value in (
                    _strict_float(row.get("pocket_fraction", "")) for row in sub
                )
                if value is not None
            ),
        }
    pocket_status_counts = _budgeted_counts(
        Counter(row.get("pocket_status", "") for row in rows)
    )
    return {
        "graph_scope": _budgeted_counts(
            Counter(row.get("graph_scope", "") for row in rows)
        ),
        "correspondence_status": _budgeted_counts(
            Counter(row.get("correspondence_status", "") for row in rows)
        ),
        "role": _budgeted_counts(Counter(row.get("role", "") for row in rows)),
        "status": _budgeted_counts(Counter(row.get("status", "") for row in rows)),
        "mapping_gap": {
            "rows_with_gap": len(gap_values),
            "rows_without_gap": gap_missing,
            "stats": _stats(gap_values),
            "lt_0_25": sum(1 for value in gap_values if value < 0.25),
            "lt_0_5": sum(1 for value in gap_values if value < 0.5),
            "ge_0_25": sum(1 for value in gap_values if value >= 0.25),
            "by_target": gap_by_target,
        },
        "docking_rmsd_to_reference": {
            "rows_with_value": len(docking_values),
            "rows_without_value": docking_missing,
            "stats": _stats(docking_values),
            "gt_1_0": sum(1 for value in docking_values if value > 1.0),
            "gt_2_0": sum(1 for value in docking_values if value > 2.0),
            "gt_5_0": sum(1 for value in docking_values if value > 5.0),
            "zero": sum(1 for value in docking_values if value == 0.0),
            "primary": {
                "stats": _stats(
                    value
                    for value in (
                        _strict_float(row.get("docking_rmsd_to_reference", ""))
                        for row in primary_rows
                    )
                    if value is not None
                ),
                "gt_1_0": sum(
                    1
                    for row in primary_rows
                    if (_strict_float(row.get("docking_rmsd_to_reference", "")) or 0.0)
                    > 1.0
                ),
            },
            "by_target": docking_by_target,
        },
        "aligned_conformer_rmsd": {
            "rows_with_value": len(aligned_values),
            "rows_without_value": aligned_missing,
            "stats": _stats(aligned_values),
            "gt_1_0": sum(1 for value in aligned_values if value > 1.0),
            "gt_2_0": sum(1 for value in aligned_values if value > 2.0),
            "zero": sum(1 for value in aligned_values if value == 0.0),
            "by_target": aligned_by_target,
        },
        "pocket_subset": {
            "status_counts": pocket_status_counts,
            "rows_with_fraction": len(pocket_values),
            "rows_without_fraction": pocket_missing,
            "fraction_stats": _stats(pocket_values),
            "fraction_eq_1": sum(
                1 for value in pocket_values if abs(value - 1.0) <= 1e-9
            ),
            "fraction_lt_1": sum(1 for value in pocket_values if value < 1.0 - 1e-9),
            "by_target": pocket_by_target,
        },
    }


def _distribution_findings(distributions: Mapping[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    graph_scope = distributions["graph_scope"]
    unexpected = sorted(set(graph_scope) - GRAPH_SCOPES)
    if unexpected:
        findings.append(
            {
                "kind": "UNKNOWN_GRAPH_SCOPE",
                "detail": f"graph_scope values outside the REV7 vocabulary: {unexpected}",
            }
        )
    pocket_status = distributions["pocket_subset"]["status_counts"]
    unexpected_pocket = sorted(set(pocket_status) - POCKET_STATUSES)
    if unexpected_pocket:
        findings.append(
            {
                "kind": "UNKNOWN_POCKET_STATUS",
                "detail": f"pocket_status values outside the vocabulary: {unexpected_pocket}",
            }
        )
    return findings


def _run_record_problems(
    record: Mapping[str, Any],
    *,
    rows: Sequence[Mapping[str, str]],
    eligibility_counts: Mapping[str, int],
    denominator: Mapping[str, Any],
    run_json_path: Path,
) -> list[dict[str, Any]]:
    problems: list[dict[str, Any]] = []

    def mismatch(field: str, expected: Any, actual: Any) -> None:
        problems.append(
            {
                "field": field,
                "expected": expected,
                "actual": actual,
            }
        )

    contracts = {
        "contract": RUN_CONTRACT,
        "selection_contract": SELECTION_CONTRACT,
        "correspondence_contract": CORRESPONDENCE_CONTRACT,
        "frame_evidence_contract": FRAME_EVIDENCE_CONTRACT,
        "complex_freeze_contract": APPROVED_COMPLEX_FREEZE_CONTRACT,
    }
    for field, expected in contracts.items():
        if record.get(field) != expected:
            mismatch(field, expected, record.get(field))
    for field in ("approved_freeze_sha256", "complex_freeze_sha256"):
        if record.get(field) != APPROVED_FREEZE_SHA256:
            mismatch(field, APPROVED_FREEZE_SHA256, record.get(field))
    if record.get("approved_targets") != list(APPROVED_TARGETS):
        mismatch("approved_targets", list(APPROVED_TARGETS), record.get("approved_targets"))
    if record.get("manifest_sha256") != APPROVED_MANIFEST_SHA256:
        mismatch("manifest_sha256", APPROVED_MANIFEST_SHA256, record.get("manifest_sha256"))
    if record.get("total_rows") != len(rows):
        mismatch("total_rows", len(rows), record.get("total_rows"))
    if record.get("eligibility") != _budgeted_counts(dict(eligibility_counts)):
        mismatch(
            "eligibility",
            _budgeted_counts(dict(eligibility_counts)),
            record.get("eligibility"),
        )
    if record.get("denominator") != dict(denominator):
        mismatch("denominator", dict(denominator), record.get("denominator"))
    statuses = _status_counts(rows)
    for field, status in (
        ("pass", "PASS"),
        ("ambiguous", "AMBIGUOUS"),
        ("failed", "FAILED"),
        ("format_mismatch", "FORMAT_MISMATCH"),
        ("not_run", "NOT_RUN"),
    ):
        if record.get(field) != statuses.get(status, 0):
            mismatch(field, statuses.get(status, 0), record.get(field))
    computed_targets: dict[str, dict[str, int]] = {}
    for target in APPROVED_TARGETS:
        sub = [row for row in rows if row.get("target") == target]
        target_statuses = _status_counts(sub)
        values = {
            "pass": target_statuses.get("PASS", 0),
            "ambiguous": target_statuses.get("AMBIGUOUS", 0),
            "failed": target_statuses.get("FAILED", 0),
        }
        computed_targets[target] = {k: v for k, v in values.items() if v}
    recorded_targets = record.get("targets")
    if recorded_targets != computed_targets:
        mismatch("targets", computed_targets, recorded_targets)
    if not isinstance(record.get("status"), str) or not str(record.get("status")).startswith(
        "COMPLETED"
    ):
        mismatch("status", "COMPLETED*", record.get("status"))
    if not isinstance(record.get("run_id"), str) or not record.get("run_id"):
        mismatch("run_id", "non-empty string", record.get("run_id"))
    return problems


def audit(
    rows_path: Path,
    *,
    run_json_path: Path | None = None,
    expected_total_rows: int = 370,
    expected_4ivc_copy_equivalence: int = 71,
) -> dict[str, Any]:
    """Run every independent check; return the full report dictionary."""
    findings: list[dict[str, Any]] = []
    header, rows, schema_problems = load_rows(rows_path)
    audit_ok = True

    def add_finding(kind: str, count: int, detail: Any) -> None:
        nonlocal audit_ok
        audit_ok = False
        findings.append({"kind": kind, "count": count, "detail": detail})

    if schema_problems:
        add_finding("SCHEMA", len(schema_problems), schema_problems[:20])

    # Duplicate execution / file accounting.
    files = [row.get("file", "") for row in rows]
    duplicates = sorted(
        name for name, count in Counter(files).items() if count > 1 or not name
    )
    if duplicates:
        add_finding(
            "DUPLICATE_OR_EMPTY_FILE",
            len(duplicates),
            {"files": duplicates[:20], "file_count": len(files), "unique": len(set(files))},
        )

    total_rows = len(rows)
    if total_rows != expected_total_rows:
        add_finding(
            "ROW_COUNT_MISMATCH",
            1,
            {"expected": expected_total_rows, "actual": total_rows},
        )

    target_counts = Counter(row.get("target", "") for row in rows)
    unknown_targets = sorted(set(target_counts) - set(APPROVED_TARGETS))
    missing_targets = sorted(set(APPROVED_TARGETS) - set(target_counts))
    if unknown_targets or missing_targets:
        add_finding(
            "TARGET_SET_MISMATCH",
            len(unknown_targets) + len(missing_targets),
            {"unknown": unknown_targets, "missing": missing_targets},
        )

    # Independent eligibility recomputation.
    eligibility_mismatches: list[dict[str, str]] = []
    recomputed_counts: Counter[str] = Counter()
    for row in rows:
        recomputed, reason = recompute_eligibility(row)
        recomputed_counts[recomputed] += 1
        stored = row.get("eligibility", "")
        if stored != recomputed:
            eligibility_mismatches.append(
                {
                    "file": row.get("file", ""),
                    "target": row.get("target", ""),
                    "stored": stored,
                    "recomputed": recomputed,
                    "reason": reason,
                }
            )
    if eligibility_mismatches:
        add_finding(
            "ELIGIBILITY_MISMATCH",
            len(eligibility_mismatches),
            eligibility_mismatches[:20],
        )

    eligibility_counts = _eligibility_counts(rows)
    denominator = _denominator(eligibility_counts, total_rows)
    if not denominator["ok"]:
        add_finding("DENOMINATOR_NOT_OK", 1, denominator)
    legacy_rows = [
        row.get("file", "")
        for row in rows
        if row.get("eligibility") == LEGACY_DIAGNOSTIC
        or row.get("metric_contract") != CORRESPONDENCE_CONTRACT
    ]
    if legacy_rows:
        add_finding(
            "LEGACY_DIAGNOSTIC_PRESENT",
            len(legacy_rows),
            legacy_rows[:20],
        )

    # Per-target funnel; each target must satisfy its accounting identity.
    per_target = _per_target(rows)
    funnel_bad = {
        target: values
        for target, values in per_target.items()
        if not values["funnel_ok"]
    }
    if funnel_bad:
        add_finding("PER_TARGET_FUNNEL_MISMATCH", len(funnel_bad), funnel_bad)

    # Strict PRIMARY-row invariants.
    primary_rows = [row for row in rows if row.get("eligibility") == PRIMARY]
    primary_violations: list[dict[str, Any]] = []
    for row in primary_rows:
        problems = _primary_problems(row)
        if problems:
            primary_violations.append(
                {"file": row.get("file", ""), "problems": problems}
            )
    if primary_violations:
        add_finding(
            "PRIMARY_ROW_INVARIANT",
            len(primary_violations),
            primary_violations[:20],
        )

    # All-row frame pin evidence (the real population is frozen-complex only).
    frame_violations: list[dict[str, Any]] = []
    for row in rows:
        problems = _frame_pin_problems(row)
        if problems:
            frame_violations.append(
                {"file": row.get("file", ""), "problems": problems}
            )
    if frame_violations:
        add_finding("FRAME_PIN_EVIDENCE", len(frame_violations), frame_violations[:20])

    # Status, coordinate and pocket consistency (tamper detection).
    status_violations: list[dict[str, Any]] = []
    coordinate_violations: list[dict[str, Any]] = []
    contract_violations: list[dict[str, Any]] = []
    for row in rows:
        status_problems = _status_problems(row)
        if status_problems:
            status_violations.append(
                {"file": row.get("file", ""), "problems": status_problems}
            )
        coordinate_problems = _coordinate_problems(row)
        if coordinate_problems:
            coordinate_violations.append(
                {"file": row.get("file", ""), "problems": coordinate_problems}
            )
        contract_problems = _contract_problems(row)
        if contract_problems:
            contract_violations.append(
                {"file": row.get("file", ""), "problems": contract_problems}
            )
    if status_violations:
        add_finding("STATUS_INCONSISTENT", len(status_violations), status_violations[:20])
    if coordinate_violations:
        add_finding(
            "COORDINATE_FIELD_INVALID",
            len(coordinate_violations),
            coordinate_violations[:20],
        )
    if contract_violations:
        add_finding(
            "CONTRACT_VIOLATION",
            len(contract_violations),
            contract_violations[:20],
        )

    # 4ivc copy-equivalence invariant.
    ivc_rows = [row for row in rows if row.get("target") == "4ivc"]
    ivc_numbered = [
        row for row in ivc_rows if row.get("role") == "numbered_candidate"
    ]
    ivc_copy_equivalence = [
        row
        for row in ivc_rows
        if row.get("eligibility") == COPY_EQUIVALENCE_UNVERIFIED
    ]
    ivc_numbered_buckets = _budgeted_counts(
        Counter(row.get("eligibility", "") for row in ivc_numbered)
    )
    ivc_ok = (
        len(ivc_numbered) == expected_4ivc_copy_equivalence
        and len(ivc_copy_equivalence) == expected_4ivc_copy_equivalence
        and all(
            row.get("eligibility") == COPY_EQUIVALENCE_UNVERIFIED
            for row in ivc_numbered
        )
    )
    if not ivc_ok:
        add_finding(
            "FOUR_IVC_COPY_EQUIVALENCE",
            1,
            {
                "expected": expected_4ivc_copy_equivalence,
                "numbered": len(ivc_numbered),
                "copy_equivalence_total": len(ivc_copy_equivalence),
                "numbered_buckets": ivc_numbered_buckets,
            },
        )

    distributions = _distributions(rows)
    for finding in _distribution_findings(distributions):
        add_finding(finding["kind"], 1, finding["detail"])

    # Optional run-record cross-check.
    run_record: dict[str, Any] = {"provided": False}
    if run_json_path is not None:
        try:
            record = json.loads(run_json_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            add_finding(
                "RUN_RECORD_UNREADABLE",
                1,
                {"path": str(run_json_path), "error": str(exc)},
            )
            run_record = {
                "provided": True,
                "path": str(run_json_path),
                "ok": False,
                "error": str(exc),
            }
        else:
            if not isinstance(record, dict):
                add_finding(
                    "RUN_RECORD_INVALID",
                    1,
                    {"path": str(run_json_path), "error": "run record is not a JSON object"},
                )
                run_record = {
                    "provided": True,
                    "path": str(run_json_path),
                    "ok": False,
                }
            else:
                problems = _run_record_problems(
                    record,
                    rows=rows,
                    eligibility_counts=eligibility_counts,
                    denominator=denominator,
                    run_json_path=run_json_path,
                )
                if problems:
                    add_finding(
                        "RUN_RECORD_MISMATCH",
                        len(problems),
                        problems[:20],
                    )
                run_record = {
                    "provided": True,
                    "path": str(run_json_path),
                    "sha256": _sha256_file(run_json_path),
                    "ok": not problems,
                    "mismatches": problems[:20],
                    "run_id": record.get("run_id"),
                    "status": record.get("status"),
                    "contract": record.get("contract"),
                }

    # Explicit contract ID check (row files cannot carry the selection/run IDs).
    selection_contract_ok = (
        run_record.get("provided") is True and run_record.get("ok") is True
    ) or run_json_path is None
    checks = {
        "schema": not schema_problems,
        "row_count": total_rows == expected_total_rows,
        "denominator": denominator["ok"],
        "eligibility_recomputation": not eligibility_mismatches,
        "no_legacy_diagnostic": not legacy_rows,
        "primary_rows": not primary_violations,
        "frame_pins": not frame_violations,
        "four_ivc_copy_equivalence": ivc_ok,
        "status_consistency": not status_violations,
        "coordinate_consistency": not coordinate_violations,
        "contract_ids": not contract_violations,
        "selection_contract_via_run_record": selection_contract_ok,
        "run_record_consistency": (
            None if run_json_path is None else bool(run_record.get("ok", False))
        ),
        "distributions_known_vocabulary": not any(
            f["kind"] in {"UNKNOWN_GRAPH_SCOPE", "UNKNOWN_POCKET_STATUS"}
            for f in findings
        ),
    }

    if run_json_path is not None and not selection_contract_ok:
        audit_ok = False

    return {
        "contract": AUDIT_CONTRACT,
        "audit_ok": audit_ok,
        "checks": checks,
        "rows": {
            "path": str(rows_path),
            "sha256": _sha256_file(rows_path),
            "header": header,
            "total_rows": total_rows,
            "expected_total_rows": expected_total_rows,
        },
        "run_record": run_record,
        "summary": {
            "total_rows": total_rows,
            "role_counts": _budgeted_counts(Counter(row.get("role", "") for row in rows)),
            "status_counts": _budgeted_counts(
                Counter(row.get("status", "") for row in rows)
            ),
            "target_counts": _budgeted_counts(target_counts),
            "eligibility_counts": eligibility_counts,
            "recomputed_eligibility_counts": _budgeted_counts(recomputed_counts),
            "eligibility_sum": sum(eligibility_counts.values()),
            "legacy_diagnostic": len(legacy_rows),
            "primary_rows": len(primary_rows),
            "denominator": denominator,
            "four_ivc": {
                "rows": len(ivc_rows),
                "numbered_rows": len(ivc_numbered),
                "copy_equivalence_unverified": len(ivc_copy_equivalence),
                "expected_copy_equivalence": expected_4ivc_copy_equivalence,
                "numbered_buckets": ivc_numbered_buckets,
                "ok": ivc_ok,
            },
        },
        "per_target": per_target,
        "primary_checks": {
            "checked": len(primary_rows),
            "violations": primary_violations[:20],
            "violation_count": len(primary_violations),
            "invariants": [
                "role == numbered_candidate",
                "status == PASS",
                "exhaustive == 'true' (literal)",
                "visited == total > 0",
                "pocket_status == SUBSET_VERIFIED",
                "frame_complex_sha256 == approved target pin",
                "frame_freeze_sha256 == a86603af... (approved)",
                "metric_contract == r7-1b7-correspondence/1.0.0",
                "frame_evidence_contract == r7-1b6-frame-evidence/1.0.0",
                "frame evidence kind/source/coordinate frame are frozen-complex",
                "frame_evidence_sha256 is lowercase sha256",
            ],
        },
        "tamper_checks": {
            "eligibility_mismatches": eligibility_mismatches[:20],
            "eligibility_mismatch_count": len(eligibility_mismatches),
            "coordinate_violations": coordinate_violations[:20],
            "coordinate_violation_count": len(coordinate_violations),
            "status_violations": status_violations[:20],
            "status_violation_count": len(status_violations),
            "contract_violations": contract_violations[:20],
            "contract_violation_count": len(contract_violations),
            "frame_violations": frame_violations[:20],
            "frame_violation_count": len(frame_violations),
        },
        "distributions": distributions,
        "findings": findings,
        "finding_kinds": sorted({finding["kind"] for finding in findings}),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Independent read-only audit of a stored R7-1A3B REV7 population "
            "result (no CASF reload, no scorer, no coordinates)."
        )
    )
    parser.add_argument("--rows", required=True, type=Path, help="REV7 rows TSV")
    parser.add_argument(
        "--run-json",
        type=Path,
        default=None,
        help="optional run record JSON for contract/pin/count cross-checks",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="optional path to write the full audit JSON (read-only on inputs)",
    )
    parser.add_argument(
        "--expected-total-rows",
        type=int,
        default=370,
        help="expected row count (default: 370; override only for synthetic fixtures)",
    )
    parser.add_argument(
        "--expected-4ivc-copy-equivalence",
        type=int,
        default=71,
        help=(
            "expected 4ivc COPY_EQUIVALENCE_UNVERIFIED numbered rows "
            "(default: 71; override only for synthetic fixtures)"
        ),
    )
    args = parser.parse_args(argv)

    try:
        report = audit(
            args.rows,
            run_json_path=args.run_json,
            expected_total_rows=args.expected_total_rows,
            expected_4ivc_copy_equivalence=args.expected_4ivc_copy_equivalence,
        )
    except OSError as exc:
        print(
            json.dumps(
                {
                    "audit_ok": False,
                    "error": f"cannot read input: {exc}",
                },
                sort_keys=True,
            )
        )
        return 2

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    print(
        json.dumps(
            {
                "audit_ok": report["audit_ok"],
                "contract": report["contract"],
                "rows": report["summary"]["total_rows"],
                "primary": report["summary"]["primary_rows"],
                "eligibility_counts": report["summary"]["eligibility_counts"],
                "checks": report["checks"],
                "finding_kinds": report["finding_kinds"],
            },
            sort_keys=True,
        )
    )
    return 0 if report["audit_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
