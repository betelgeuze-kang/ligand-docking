#!/usr/bin/env python3
"""Independent R7 evaluation-metrics audit (read-only).

Purpose
-------
Recompute the frozen evaluation contract from *ranked candidate tables* without
touching CASF payloads, scorers, or production code:

* Top-1 / Top-5 accuracy with an explicit native-RMSD success threshold
  (default 2.0 Angstrom) and an explicit, preserved denominator of targets.
* Native-RMSD summary statistics.
* Inversion rate between an original and a successor ranking of the *same*
  candidate set (evaluation contract: no post-hoc removal, denominator kept).
* Score-attempt denominator accounting
  (attempted == scored + failed, total == attempted + ineligible + not_attempted).

Design rules enforced here (fail-closed):

* A duplicate ``(target, candidate_id)`` row is a hard error - it means a
  candidate was executed twice or the table mixes runs.
* A target present in the table but absent from a declared target denominator is
  a hard error by default (context/candidate crossing).
* A declared target without ranked candidates is reported as missing and makes
  the report incomplete; it is never silently dropped.
* Ranks and RMSDs must be finite positive integers / non-negative floats;
  blank or malformed values never become a silent miss.

This module is an audit tool only: it has no imports from the docking engine and
performs no scoring.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

AUDIT_CONTRACT = "r7-independent-metrics/1.0.0"
DEFAULT_THRESHOLD_ANGSTROM = 2.0
DEFAULT_KS: tuple[int, ...] = (1, 5)
REQUIRED_BUCKETS: tuple[str, ...] = (
    "attempted",
    "scored",
    "failed",
    "ineligible",
    "not_attempted",
)
RANK_REQUIRED_COLUMNS: tuple[str, ...] = ("target", "candidate_id", "rank", "native_rmsd")


class MetricsAuditError(ValueError):
    """Raised when an input table violates the evaluation contract."""


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]], int]:
    """Read a strict TSV table, returning header, raw rows, and last line number."""
    try:
        handle = path.open("r", encoding="utf-8", newline="")
    except OSError as exc:
        raise MetricsAuditError(f"cannot read table {path}: {exc}") from exc
    with handle:
        reader = csv.DictReader(handle, delimiter="\t")
        header = list(reader.fieldnames or [])
        if not header:
            raise MetricsAuditError(f"table {path} has no header row")
        if len(header) != len(set(header)):
            raise MetricsAuditError(f"table {path} has duplicate column names: {header}")
        rows: list[dict[str, str]] = []
        for raw in reader:
            if None in raw:
                raise MetricsAuditError(
                    f"table {path}:{reader.line_num} has more cells than the header"
                )
            rows.append(raw)
        return header, rows, reader.line_num


def _clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _parse_positive_int(value: Any, *, where: str) -> int:
    text = _clean(value)
    if text == "":
        raise MetricsAuditError(f"{where}: missing integer")
    try:
        number = int(text, 10)
    except (TypeError, ValueError) as exc:
        raise MetricsAuditError(f"{where}: not an integer: {text!r}") from exc
    if number < 1:
        raise MetricsAuditError(f"{where}: must be >= 1, got {number}")
    return number


def _parse_nonnegative_int(value: Any, *, where: str) -> int:
    text = _clean(value)
    if text == "":
        raise MetricsAuditError(f"{where}: missing integer")
    try:
        number = int(text, 10)
    except (TypeError, ValueError) as exc:
        raise MetricsAuditError(f"{where}: not an integer: {text!r}") from exc
    if number < 0:
        raise MetricsAuditError(f"{where}: must be >= 0, got {number}")
    return number


def _parse_rmsd(value: Any, *, where: str) -> float:
    text = _clean(value)
    if text == "":
        raise MetricsAuditError(f"{where}: missing native RMSD")
    try:
        rmsd = float(text)
    except (TypeError, ValueError) as exc:
        raise MetricsAuditError(f"{where}: not a float: {text!r}") from exc
    if not math.isfinite(rmsd) or rmsd < 0.0:
        raise MetricsAuditError(f"{where}: RMSD must be finite and >= 0, got {text!r}")
    return rmsd


def _normalize_rank_row(raw: Mapping[str, Any], index: int) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise MetricsAuditError(f"rank row {index}: expected a mapping")
    where = f"rank row {index}"
    target = _clean(raw.get("target"))
    candidate = _clean(raw.get("candidate_id"))
    if not target:
        raise MetricsAuditError(f"{where}: blank target")
    if not candidate:
        raise MetricsAuditError(f"{where}: blank candidate_id")
    rank = _parse_positive_int(raw.get("rank"), where=f"{where} rank")
    rmsd = _parse_rmsd(raw.get("native_rmsd"), where=f"{where} native_rmsd")
    proposal_index = None
    if raw.get("proposal_index") not in (None, ""):
        proposal_index = _parse_nonnegative_int(
            raw.get("proposal_index"), where=f"{where} proposal_index"
        )
    status = _clean(raw.get("status"))
    if status and status != "SCORED":
        raise MetricsAuditError(
            f"{where}: rank table must contain only SCORED candidates, got {status!r}"
        )
    return {
        "target": target,
        "candidate_id": candidate,
        "rank": rank,
        "native_rmsd": rmsd,
        "proposal_index": proposal_index,
        "line": raw.get("line", index),
    }


def read_rank_table(path: str | Path) -> list[dict[str, Any]]:
    """Read a strict ranked-candidate TSV.

    Required columns: ``target``, ``candidate_id``, ``rank``, ``native_rmsd``.
    Optional columns: ``proposal_index``, ``status`` (must be SCORED when set).
    """
    table_path = Path(path)
    header, rows, _ = _read_tsv(table_path)
    columns = set(header)
    missing = [name for name in RANK_REQUIRED_COLUMNS if name not in columns]
    if missing:
        raise MetricsAuditError(f"table {table_path} missing columns: {missing}")
    parsed: list[dict[str, Any]] = []
    for raw in rows:
        parsed.append(_normalize_rank_row(raw, len(parsed) + 2))
    if not parsed:
        raise MetricsAuditError(f"table {table_path} has no ranked candidates")
    return parsed


def _normalize_ks(ks: Iterable[int]) -> list[int]:
    values = sorted({int(k) for k in ks})
    if not values:
        raise MetricsAuditError("at least one top-k value is required")
    if any(k < 1 for k in values):
        raise MetricsAuditError(f"top-k values must be >= 1, got {values}")
    return values


def _validate_threshold(threshold: float) -> float:
    value = float(threshold)
    if not math.isfinite(value) or value <= 0.0:
        raise MetricsAuditError(f"success threshold must be finite and > 0, got {threshold!r}")
    return value


def _order_key(row: Mapping[str, Any]) -> tuple[int, tuple[int, int], str]:
    proposal = row.get("proposal_index")
    if proposal is None:
        proposal_key = (1, 0)
    else:
        proposal_key = (0, int(proposal))
    return (int(row["rank"]), proposal_key, str(row["candidate_id"]))


def topk_accuracy(
    rows: Sequence[Mapping[str, Any]],
    *,
    ks: Iterable[int] = DEFAULT_KS,
    threshold: float = DEFAULT_THRESHOLD_ANGSTROM,
    denominator: Iterable[str] | None = None,
    strict_denominator: bool = True,
) -> dict[str, Any]:
    """Top-k target accuracy with a preserved, explicit target denominator.

    Evaluation contract: a target counts as a hit at k when at least one of its
    first k ranked candidates has native RMSD <= ``threshold``. The ranking is
    ordered by ``rank``, then ``proposal_index`` (if present), then
    ``candidate_id``; no post-hoc candidate removal is permitted.
    """
    threshold_value = _validate_threshold(threshold)
    k_values = _normalize_ks(ks)
    by_target: dict[str, list[dict[str, Any]]] = {}
    seen: set[tuple[str, str]] = set()
    for index, raw in enumerate(rows):
        normalized = _normalize_rank_row(raw, index)
        key = (normalized["target"], normalized["candidate_id"])
        if key in seen:
            raise MetricsAuditError(
                f"duplicate ranked candidate {key[1]!r} for target {key[0]!r}: "
                "duplicate execution or mixed runs"
            )
        seen.add(key)
        by_target.setdefault(normalized["target"], []).append(normalized)
    if not by_target:
        raise MetricsAuditError("no ranked candidates")

    declared: list[str] | None = None
    if denominator is not None:
        declared = []
        seen_targets: set[str] = set()
        for raw_target in denominator:
            target = _clean(raw_target)
            if not target:
                raise MetricsAuditError("blank target in declared denominator")
            if target in seen_targets:
                raise MetricsAuditError(f"duplicate target {target!r} in declared denominator")
            seen_targets.add(target)
            declared.append(target)
        if not declared:
            raise MetricsAuditError("declared denominator is empty")
        extra = sorted(set(by_target) - set(declared))
        if extra and strict_denominator:
            raise MetricsAuditError(
                f"rank table contains targets outside the declared denominator: {extra}"
            )
        missing = sorted(set(declared) - set(by_target))
        evaluated = [target for target in declared if target in by_target]
    else:
        extra = []
        missing = []
        evaluated = sorted(by_target)

    if not evaluated:
        raise MetricsAuditError("no evaluated targets after denominator intersection")

    targets: dict[str, Any] = {}
    hit_targets: dict[int, list[str]] = {k: [] for k in k_values}
    for target in evaluated:
        ordered = sorted(by_target[target], key=_order_key)
        hits = {
            k: any(row["native_rmsd"] <= threshold_value for row in ordered[:k])
            for k in k_values
        }
        for k in k_values:
            if hits[k]:
                hit_targets[k].append(target)
        targets[target] = {
            "candidates": len(ordered),
            "hits": {f"top_{k}": bool(hits[k]) for k in k_values},
            "top_k_candidates": {
                f"top_{k}": [row["candidate_id"] for row in ordered[:k]] for k in k_values
            },
            "best_native_rmsd": min(row["native_rmsd"] for row in ordered),
        }

    topk: dict[str, Any] = {}
    for k in k_values:
        hits = len(hit_targets[k])
        topk[f"top_{k}"] = {
            "k": k,
            "hits": hits,
            "evaluated_targets": len(evaluated),
            "accuracy": hits / len(evaluated),
            "hit_targets": hit_targets[k],
        }
    return {
        "threshold_angstrom": threshold_value,
        "ks": k_values,
        "targets": targets,
        "topk": topk,
        "candidate_denominator": sum(len(rows_for) for rows_for in by_target.values()),
        "evaluated_candidates": sum(targets[t]["candidates"] for t in evaluated),
        "declared_targets": declared,
        "evaluated_targets": evaluated,
        "missing_targets": missing,
        "extra_targets": extra,
        "complete": not missing,
    }


def rmsd_summary(values: Iterable[float]) -> dict[str, Any]:
    """Summarize native RMSDs without dropping malformed values."""
    samples: list[float] = []
    for index, value in enumerate(values):
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise MetricsAuditError(f"rmsd value {index}: not a float: {value!r}") from exc
        if not math.isfinite(number) or number < 0.0:
            raise MetricsAuditError(
                f"rmsd value {index}: must be finite and >= 0, got {value!r}"
            )
        samples.append(number)
    if not samples:
        return {
            "n": 0,
            "min": None,
            "max": None,
            "mean": None,
            "median": None,
            "p90": None,
            "stdev": None,
        }
    ordered = sorted(samples)
    count = len(ordered)
    p90_rank = max(1, math.ceil(0.90 * count))
    return {
        "n": count,
        "min": ordered[0],
        "max": ordered[-1],
        "mean": sum(ordered) / count,
        "median": statistics.median(ordered),
        "p90": ordered[p90_rank - 1],
        "stdev": statistics.stdev(ordered) if count > 1 else 0.0,
    }


def _normalize_rank_only_row(raw: Mapping[str, Any], index: int, key: str = "rank") -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise MetricsAuditError(f"rank row {index}: expected a mapping")
    where = f"rank row {index}"
    target = _clean(raw.get("target"))
    candidate = _clean(raw.get("candidate_id"))
    if not target or not candidate:
        raise MetricsAuditError(f"{where}: blank target or candidate_id")
    return {
        "target": target,
        "candidate_id": candidate,
        "rank": _parse_positive_int(raw.get(key), where=f"{where} {key}"),
    }


def _rank_map(rows: Sequence[Mapping[str, Any]], *, label: str) -> dict[str, dict[str, int]]:
    by_target: dict[str, dict[str, int]] = {}
    for index, raw in enumerate(rows):
        normalized = _normalize_rank_only_row(raw, index)
        candidates = by_target.setdefault(normalized["target"], {})
        if normalized["candidate_id"] in candidates:
            raise MetricsAuditError(
                f"{label}: duplicate candidate {normalized['candidate_id']!r} "
                f"for target {normalized['target']!r}"
            )
        candidates[normalized["candidate_id"]] = normalized["rank"]
    if not by_target:
        raise MetricsAuditError(f"{label}: no ranked candidates")
    for target, candidates in by_target.items():
        if len(set(candidates.values())) != len(candidates):
            raise MetricsAuditError(f"{label}: duplicate ranks for target {target!r}")
        expected = set(range(1, len(candidates) + 1))
        if set(candidates.values()) != expected:
            raise MetricsAuditError(
                f"{label}: ranks for target {target!r} are not a permutation of "
                f"1..{len(candidates)}"
            )
    return by_target


def inversion_rate_between(
    original_rows: Sequence[Mapping[str, Any]],
    successor_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Inversion rate between two rankings of the *same* candidate set.

    The evaluation contract forbids post-hoc candidate removal. Both tables must
    declare the same targets and, per target, exactly the same candidate set;
    otherwise this raises instead of silently recomputing a denominator.
    """
    original = _rank_map(original_rows, label="original ranking")
    successor = _rank_map(successor_rows, label="successor ranking")
    original_targets = set(original)
    successor_targets = set(successor)
    if original_targets != successor_targets:
        raise MetricsAuditError(
            "original/successor target sets differ: "
            f"original-only={sorted(original_targets - successor_targets)}, "
            f"successor-only={sorted(successor_targets - original_targets)}"
        )
    targets: dict[str, Any] = {}
    total_pairs = 0
    total_inversions = 0
    top1_changes = 0
    for target in sorted(original):
        original_ranks = original[target]
        successor_ranks = successor[target]
        if set(original_ranks) != set(successor_ranks):
            raise MetricsAuditError(
                f"{target!r}: candidate sets differ: "
                f"original-only={sorted(set(original_ranks) - set(successor_ranks))}, "
                f"successor-only={sorted(set(successor_ranks) - set(original_ranks))}"
            )
        original_order = sorted(
            original_ranks, key=lambda name: (original_ranks[name], name)
        )
        inversions = 0
        for index, first in enumerate(original_order):
            for second in original_order[index + 1 :]:
                if successor_ranks[first] > successor_ranks[second]:
                    inversions += 1
        pair_count = len(original_order) * (len(original_order) - 1) // 2
        original_top = original_order[0]
        successor_top = min(successor_ranks, key=lambda name: successor_ranks[name])
        changed = original_top != successor_top
        targets[target] = {
            "candidates": len(original_ranks),
            "pairs": pair_count,
            "inversions": inversions,
            "inversion_rate": inversions / pair_count if pair_count else 0.0,
            "original_top1": original_top,
            "successor_top1": successor_top,
            "top1_selection_changed": changed,
            "original_top1_successor_rank": successor_ranks[original_top],
        }
        total_pairs += pair_count
        total_inversions += inversions
        top1_changes += int(changed)
    return {
        "targets": targets,
        "pairs": total_pairs,
        "inversions": total_inversions,
        "inversion_rate": total_inversions / total_pairs if total_pairs else 0.0,
        "target_count": len(original),
        "top1_selection_changes": top1_changes,
        "top1_selection_change_rate": top1_changes / len(original),
        "same_candidate_sets": True,
    }


def _normalize_target_records(
    records: Mapping[str, Mapping[str, Any]] | Sequence[Mapping[str, Any]],
) -> list[tuple[str, Mapping[str, Any]]]:
    if isinstance(records, Mapping):
        items = list(records.items())
    else:
        items = []
        for index, record in enumerate(records):
            if not isinstance(record, Mapping):
                raise MetricsAuditError(f"denominator record {index}: expected a mapping")
            items.append((record.get("target"), record))
    normalized: list[tuple[str, Mapping[str, Any]]] = []
    seen: set[str] = set()
    for raw_target, record in items:
        target = _clean(raw_target)
        if not target:
            raise MetricsAuditError("blank target in denominator records")
        if target in seen:
            raise MetricsAuditError(f"duplicate denominator record for target {target!r}")
        seen.add(target)
        normalized.append((target, record))
    if not normalized:
        raise MetricsAuditError("no denominator records")
    return normalized


def denominator_report(
    records: Mapping[str, Mapping[str, Any]] | Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Validate score-attempt denominator accounting per target and in aggregate."""
    normalized = _normalize_target_records(records)
    targets: dict[str, Any] = {}
    aggregate = {bucket: 0 for bucket in REQUIRED_BUCKETS}
    aggregate["total"] = 0
    violations: list[str] = []
    for target, record in normalized:
        values: dict[str, int] = {}
        for bucket in REQUIRED_BUCKETS:
            if bucket not in record:
                raise MetricsAuditError(f"{target!r}: missing denominator bucket {bucket!r}")
            values[bucket] = _parse_nonnegative_int(
                record[bucket], where=f"{target!r} {bucket}"
            )
        total = None
        if record.get("total") not in (None, ""):
            total = _parse_nonnegative_int(record["total"], where=f"{target!r} total")
        target_violations: list[str] = []
        if values["attempted"] != values["scored"] + values["failed"]:
            target_violations.append("attempted != scored + failed")
        expected_total = (
            values["attempted"] + values["ineligible"] + values["not_attempted"]
        )
        if total is not None and total != expected_total:
            target_violations.append("total != attempted + ineligible + not_attempted")
        targets[target] = {
            **values,
            "total": total if total is not None else expected_total,
            "total_derived": expected_total,
            "consistent": not target_violations,
            "violations": target_violations,
        }
        for bucket in REQUIRED_BUCKETS:
            aggregate[bucket] += values[bucket]
        aggregate["total"] += targets[target]["total"]
        violations.extend(f"{target}: {message}" for message in target_violations)
    if aggregate["attempted"] != aggregate["scored"] + aggregate["failed"]:
        violations.append("aggregate: attempted != scored + failed")
    aggregate_expected = (
        aggregate["attempted"] + aggregate["ineligible"] + aggregate["not_attempted"]
    )
    if aggregate["total"] != aggregate_expected:
        violations.append("aggregate: total != attempted + ineligible + not_attempted")
    return {
        "targets": targets,
        "aggregate": aggregate,
        "required_buckets": list(REQUIRED_BUCKETS),
        "target_count": len(normalized),
        "consistent": not violations,
        "violations": violations,
    }


def read_target_denominators(path: str | Path) -> list[dict[str, str]]:
    """Read a target denominator TSV (``target`` + five buckets, optional ``total``)."""
    table_path = Path(path)
    header, rows, _ = _read_tsv(table_path)
    missing = [bucket for bucket in REQUIRED_BUCKETS if bucket not in header]
    if missing or "target" not in header:
        raise MetricsAuditError(
            f"table {table_path} missing denominator columns: "
            f"{missing + ([] if 'target' in header else ['target'])}"
        )
    return rows


def read_rank_only_table(path: str | Path) -> list[dict[str, str]]:
    """Read a ranking TSV with ``target``, ``candidate_id``, ``rank``."""
    table_path = Path(path)
    header, rows, _ = _read_tsv(table_path)
    required = ("target", "candidate_id", "rank")
    missing = [name for name in required if name not in header]
    if missing:
        raise MetricsAuditError(f"table {table_path} missing ranking columns: {missing}")
    if not rows:
        raise MetricsAuditError(f"table {table_path} has no ranked candidates")
    return rows


def read_denominator_targets(path: str | Path) -> list[str]:
    """Read one declared target per line (``#`` comments and blank lines ignored)."""
    table_path = Path(path)
    targets: list[str] = []
    seen: set[str] = set()
    try:
        lines = table_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise MetricsAuditError(f"cannot read denominator list {table_path}: {exc}") from exc
    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        target = stripped.split("\t", 1)[0].strip()
        if not target:
            raise MetricsAuditError(f"denominator list {table_path}:{number}: blank target")
        if target in seen:
            raise MetricsAuditError(
                f"denominator list {table_path}:{number}: duplicate target {target!r}"
            )
        seen.add(target)
        targets.append(target)
    if not targets:
        raise MetricsAuditError(f"denominator list {table_path} is empty")
    return targets


def audit_rank_table(
    rows: Sequence[Mapping[str, Any]],
    *,
    ks: Iterable[int] = DEFAULT_KS,
    threshold: float = DEFAULT_THRESHOLD_ANGSTROM,
    denominator: Iterable[str] | None = None,
    strict_denominator: bool = True,
) -> dict[str, Any]:
    """Top-k accuracy plus native-RMSD summary for one ranked-candidate table."""
    topk = topk_accuracy(
        rows,
        ks=ks,
        threshold=threshold,
        denominator=denominator,
        strict_denominator=strict_denominator,
    )
    return {
        "topk": topk,
        "rmsd": rmsd_summary(row["native_rmsd"] for row in rows),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Independent R7 evaluation-metrics audit (read-only). "
            "Recomputes Top-k accuracy, RMSD summary, inversion rate, and "
            "denominator accounting from TSV tables."
        )
    )
    parser.add_argument("--ranks", required=True, help="ranked-candidate TSV")
    parser.add_argument(
        "--ks",
        default=",".join(str(k) for k in DEFAULT_KS),
        help="comma-separated top-k values (default: 1,5)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD_ANGSTROM,
        help="native-RMSD success threshold in Angstrom (default: 2.0)",
    )
    parser.add_argument("--denominator", help="declared target list, one per line")
    parser.add_argument("--inversions-original", help="original ranking TSV")
    parser.add_argument("--inversions-successor", help="successor ranking TSV")
    parser.add_argument("--denominators", help="score-attempt denominator TSV")
    parser.add_argument("--json-out", help="write the audit report as JSON")
    parser.add_argument(
        "--allow-missing-targets",
        action="store_true",
        help="do not fail the audit when a declared target has no ranked candidates",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        ks = [int(part) for part in args.ks.split(",") if part.strip()]
        ranks_path = Path(args.ranks)
        rows = read_rank_table(ranks_path)
        denominator = (
            read_denominator_targets(args.denominator) if args.denominator else None
        )
        audit = audit_rank_table(
            rows,
            ks=ks,
            threshold=args.threshold,
            denominator=denominator,
            strict_denominator=False,
        )
        report: dict[str, Any] = {
            "contract": AUDIT_CONTRACT,
            "inputs": {
                "ranks": {
                    "path": str(ranks_path),
                    "sha256": _file_sha256(ranks_path),
                    "rows": len(rows),
                }
            },
            "ranks": audit,
            "inversions": None,
            "denominators": None,
        }
        if bool(args.inversions_original) != bool(args.inversions_successor):
            raise MetricsAuditError(
                "--inversions-original and --inversions-successor must be supplied together"
            )
        if args.inversions_original:
            original_path = Path(args.inversions_original)
            successor_path = Path(args.inversions_successor)
            report["inversions"] = inversion_rate_between(
                read_rank_only_table(original_path),
                read_rank_only_table(successor_path),
            )
            report["inputs"]["inversions"] = {
                "original": {
                    "path": str(original_path),
                    "sha256": _file_sha256(original_path),
                },
                "successor": {
                    "path": str(successor_path),
                    "sha256": _file_sha256(successor_path),
                },
            }
        if args.denominators:
            denominator_path = Path(args.denominators)
            report["denominators"] = denominator_report(read_target_denominators(denominator_path))
            report["inputs"]["denominators"] = {
                "path": str(denominator_path),
                "sha256": _file_sha256(denominator_path),
            }
        coverage_ok = bool(audit["topk"]["complete"]) or bool(args.allow_missing_targets)
        extra_ok = not audit["topk"]["extra_targets"]
        denominator_ok = (
            report["denominators"] is None or bool(report["denominators"]["consistent"])
        )
        report["audit_ok"] = coverage_ok and extra_ok and denominator_ok
        text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
        if args.json_out:
            Path(args.json_out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if report["audit_ok"] else 2
    except (MetricsAuditError, OSError, ValueError, csv.Error) as exc:
        print(f"audit_r7_metrics: ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
