#!/usr/bin/env python3
"""Independent R7 performance/evaluation audit (read-only, synthetic-safe).

Wave 2 extends the R7 metrics audit with the comparisons the scoring review
asked for:

* Top-1 / Top-5 accuracy with an explicit native-RMSD threshold, reported as a
  per-target macro average (every declared target has the same weight, even a
  target with zero valid candidates) and a per-candidate micro average
  (successful candidates / evaluated candidates).
* Native-RMSD summary statistics for the evaluated candidates.
* Pairwise inversion rate between original and successor rankings, with
  deterministic tie-breaking: ``(rank, proposal_index, candidate_id)`` and
  *never* native RMSD.  Ties are legal here; ranks need not be a permutation.
* All-fail and zero-valid-candidate targets are reported explicitly; declared
  target denominators are preserved and never silently dropped.
* Optional population cost summary over static planning counts (for example
  the 360 numbered candidates and batch cap 64 from the R7-SF feasibility
  document).  It reads a static TSV; it never opens CASF payloads.

Design rules (fail-closed): duplicate ``(target, candidate_id)`` rows, extra
targets outside a declared denominator, malformed/blank numeric fields,
non-finite or negative RMSDs, duplicate target declarations, and candidate-set
mismatches in an inversion comparison are hard errors.  Rows whose status is
present and not ``SCORED`` are rejected here: failed/unscored attempts belong in
the denominator table, not in the ranked-candidate table.

This module is an audit tool only: it imports no docking/scoring code and never
loads CASF data.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

try:  # imported as ``tools.r7.audit_r7_performance`` from the repository root
    from tools.r7.audit_r7_metrics import (
        denominator_report,
        read_denominator_targets,
        read_target_denominators,
        rmsd_summary,
    )
except ImportError:  # executed directly as ``python tools/r7/audit_r7_performance.py``
    from audit_r7_metrics import (  # type: ignore[no-redef]
        denominator_report,
        read_denominator_targets,
        read_target_denominators,
        rmsd_summary,
    )

PERFORMANCE_CONTRACT = "r7-independent-performance/1.1.0"
DEFAULT_THRESHOLD_ANGSTROM = 2.0
DEFAULT_KS: tuple[int, ...] = (1, 5)
DEFAULT_CALL_CAP = 64
TIE_BREAK_POLICY = "rank, then proposal_index, then candidate_id; never native_rmsd"
RANK_REQUIRED_COLUMNS: tuple[str, ...] = ("target", "candidate_id", "rank", "native_rmsd")


class PerformanceAuditError(ValueError):
    """Raised when an input table violates the performance-audit contract."""


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read a strict TSV table. Blank lines are skipped; row widths must match."""
    try:
        handle = path.open("r", encoding="utf-8", newline="")
    except OSError as exc:
        raise PerformanceAuditError(f"cannot read table {path}: {exc}") from exc
    with handle:
        reader = csv.reader(handle, delimiter="\t")
        header: list[str] | None = None
        rows: list[dict[str, str]] = []
        for line_number, cells in enumerate(reader, start=1):
            if not cells or all(cell.strip() == "" for cell in cells):
                continue
            if header is None:
                header = [cell.strip() for cell in cells]
                if any(not name for name in header):
                    raise PerformanceAuditError(
                        f"{path}:{line_number}: blank header column"
                    )
                if len(header) != len(set(header)):
                    raise PerformanceAuditError(
                        f"{path}:{line_number}: duplicate column in header"
                    )
                continue
            if len(cells) != len(header):
                raise PerformanceAuditError(
                    f"{path}:{line_number}: expected {len(header)} columns, got {len(cells)}"
                )
            rows.append(dict(zip(header, cells)))
    if header is None:
        raise PerformanceAuditError(f"table {path} has no header row")
    return header, rows


def _text(value: Any, *, name: str, where: str) -> str:
    if not isinstance(value, str):
        raise PerformanceAuditError(f"{where}: {name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise PerformanceAuditError(f"{where}: {name} is blank")
    return cleaned


def _integer(value: Any, *, name: str, where: str, minimum: int) -> int:
    if isinstance(value, bool):
        raise PerformanceAuditError(f"{where}: {name} must be an integer")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or not cleaned.isdigit():
            raise PerformanceAuditError(f"{where}: {name} must be a bare integer")
        number = int(cleaned)
    else:
        raise PerformanceAuditError(f"{where}: {name} must be an integer")
    if number < minimum:
        raise PerformanceAuditError(f"{where}: {name} must be >= {minimum}")
    return number


def _rmsd(value: Any, *, where: str) -> float:
    if isinstance(value, bool) or value is None:
        raise PerformanceAuditError(f"{where}: native_rmsd must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise PerformanceAuditError(f"{where}: native_rmsd is not a number") from exc
    if not math.isfinite(number) or number < 0.0:
        raise PerformanceAuditError(
            f"{where}: native_rmsd must be finite and non-negative"
        )
    return number


def _proposal_index(value: Any, *, where: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    return _integer(value, name="proposal_index", where=where, minimum=0)


def _fingerprint(value: Any, *, name: str, where: str) -> str:
    """Optional lowercase 64-hex provenance fingerprint; blank means absent."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise PerformanceAuditError(f"{where}: {name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        return ""
    if len(cleaned) != 64 or any(char not in "0123456789abcdef" for char in cleaned):
        raise PerformanceAuditError(
            f"{where}: {name} must be 64 lowercase hexadecimal characters"
        )
    return cleaned


def _normalize_rank_row(raw: Mapping[str, Any], index: int) -> dict[str, Any]:
    where = f"row {index}"
    target = _text(raw.get("target"), name="target", where=where)
    candidate = _text(raw.get("candidate_id"), name="candidate_id", where=where)
    rank = _integer(raw.get("rank"), name="rank", where=where, minimum=1)
    proposal = _proposal_index(raw.get("proposal_index"), where=where)
    status = raw.get("status", "")
    if status is None:
        status = ""
    if not isinstance(status, str):
        raise PerformanceAuditError(f"{where}: status must be a string")
    if status.strip() not in ("", "SCORED"):
        raise PerformanceAuditError(
            f"{where}: status {status!r} is not a ranked SCORED candidate row"
        )
    row = {
        "target": target,
        "candidate_id": candidate,
        "rank": rank,
        "proposal_index": proposal,
        "native_rmsd": _rmsd(raw.get("native_rmsd"), where=where),
        "status": status.strip(),
    }
    for column in ("context_fingerprint_sha256", "scorer_config_sha256"):
        if raw.get(column) not in (None, ""):
            row[column] = _fingerprint(raw.get(column), name=column, where=where)
    return row


def read_performance_table(
    path: str | Path, *, require_rmsd: bool = True
) -> list[dict[str, Any]]:
    """Read a ranked-candidate table; an empty body is allowed for zero-valid reports."""
    header, raw_rows = _read_tsv(Path(path))
    required = ("target", "candidate_id", "rank", "native_rmsd") if require_rmsd else (
        "target",
        "candidate_id",
        "rank",
    )
    missing = [column for column in required if column not in header]
    if missing:
        raise PerformanceAuditError(
            f"table {path} is missing required column(s): {', '.join(missing)}"
        )
    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_rows, start=1):
        if require_rmsd:
            rows.append(_normalize_rank_row(raw, index))
        else:
            where = f"row {index}"
            target = _text(raw.get("target"), name="target", where=where)
            candidate = _text(raw.get("candidate_id"), name="candidate_id", where=where)
            rank = _integer(raw.get("rank"), name="rank", where=where, minimum=1)
            proposal = _proposal_index(raw.get("proposal_index"), where=where)
            status = raw.get("status", "") or ""
            if not isinstance(status, str):
                raise PerformanceAuditError(f"{where}: status must be a string")
            if status.strip() not in ("", "SCORED"):
                raise PerformanceAuditError(
                    f"{where}: status {status!r} is not a ranked SCORED candidate row"
                )
            row = {
                "target": target,
                "candidate_id": candidate,
                "rank": rank,
                "proposal_index": proposal,
            }
            for column in ("context_fingerprint_sha256", "scorer_config_sha256"):
                if raw.get(column) not in (None, ""):
                    row[column] = _fingerprint(raw.get(column), name=column, where=where)
            rows.append(row)
    return rows


def _normalize_ks(ks: Iterable[int]) -> list[int]:
    values: list[int] = []
    for raw in ks:
        if isinstance(raw, bool):
            raise PerformanceAuditError("k must be a positive integer")
        number = _integer(raw, name="k", where="ks", minimum=1) if isinstance(raw, str) else raw
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise PerformanceAuditError("k must be a positive integer")
        values.append(number)
    if not values:
        raise PerformanceAuditError("ks must contain at least one k")
    if len(values) != len(set(values)):
        raise PerformanceAuditError("ks contains duplicate values")
    return sorted(values)


def _normalize_threshold(threshold: float) -> float:
    if isinstance(threshold, bool):
        raise PerformanceAuditError("threshold must be a finite non-negative number")
    try:
        number = float(threshold)
    except (TypeError, ValueError) as exc:
        raise PerformanceAuditError(
            "threshold must be a finite non-negative number"
        ) from exc
    if not math.isfinite(number) or number < 0.0:
        raise PerformanceAuditError("threshold must be a finite non-negative number")
    return number


def _normalize_declared_targets(targets: Sequence[str] | None) -> list[str] | None:
    if targets is None:
        return None
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in targets:
        target = _text(raw, name="target", where="declared targets")
        if target in seen:
            raise PerformanceAuditError(f"duplicate declared target {target!r}")
        seen.add(target)
        normalized.append(target)
    return sorted(normalized)


def _order_key(row: Mapping[str, Any]) -> tuple[int, tuple[int, int], str]:
    """Deterministic candidate order; native RMSD is deliberately absent."""
    proposal = row.get("proposal_index")
    proposal_key = (0, proposal) if proposal is not None else (1, 0)
    return (int(row["rank"]), proposal_key, str(row["candidate_id"]))


def _group_by_target(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (row["target"], row["candidate_id"])
        if key in seen:
            raise PerformanceAuditError(
                f"duplicate ranked row for target {row['target']!r}, candidate "
                f"{row['candidate_id']!r}"
            )
        seen.add(key)
        grouped.setdefault(row["target"], []).append(dict(row))
    return grouped


def _rank_tie_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    counts: dict[int, int] = {}
    for row in rows:
        counts[row["rank"]] = counts.get(row["rank"], 0) + 1
    tied = [
        {"rank": rank, "candidates": count}
        for rank, count in sorted(counts.items())
        if count > 1
    ]
    return {"tied_rank_groups": tied, "tied_group_count": len(tied)}


def performance_report(
    rows: Sequence[Mapping[str, Any]],
    *,
    ks: Iterable[int] = DEFAULT_KS,
    threshold: float = DEFAULT_THRESHOLD_ANGSTROM,
    declared_targets: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Compute Top-k / RMSD / candidate-level metrics over ranked candidate rows.

    ``rows`` may be empty when ``declared_targets`` supplies the denominator;
    such targets are reported as zero-valid-candidate targets (all Top-k hits
    are false, candidate micro is undefined ``None``) and the target macro
    denominator still includes them.
    """
    k_values = _normalize_ks(ks)
    cutoff = _normalize_threshold(threshold)
    declared = _normalize_declared_targets(declared_targets)
    normalized: list[dict[str, Any]] = []
    for index, row in enumerate(rows, start=1):
        if "native_rmsd" not in row:
            raise PerformanceAuditError(f"row {index}: native_rmsd is missing")
        normalized.append(_normalize_rank_row(row, index))

    grouped = _group_by_target(normalized)
    if declared is None:
        if not grouped:
            raise PerformanceAuditError(
                "no ranked candidates and no declared target denominator"
            )
        targets = sorted(grouped)
    else:
        extra = sorted(set(grouped) - set(declared))
        if extra:
            raise PerformanceAuditError(
                f"ranked rows contain target(s) outside the declared denominator: {extra}"
            )
        targets = declared

    target_results: dict[str, Any] = {}
    total_candidates = 0
    total_successes = 0
    all_rmsd: list[float] = []
    targets_with_ties: list[str] = []
    tied_group_total = 0
    evaluated_targets: list[str] = []
    zero_candidate_targets: list[str] = []
    all_fail_targets: list[str] = []
    hits: dict[str, list[str]] = {f"top_{k}": [] for k in k_values}
    slot_hits: dict[str, int] = {f"top_{k}": 0 for k in k_values}
    slot_counts: dict[str, int] = {f"top_{k}": 0 for k in k_values}

    for target in targets:
        target_rows = grouped.get(target, [])
        if not target_rows:
            zero_candidate_targets.append(target)
        else:
            evaluated_targets.append(target)
        ordered = sorted(target_rows, key=_order_key)
        ties = _rank_tie_summary(ordered)
        if ties["tied_group_count"]:
            targets_with_ties.append(target)
            tied_group_total += ties["tied_group_count"]
        candidates = len(ordered)
        total_candidates += candidates
        rmsds = [row["native_rmsd"] for row in ordered]
        all_rmsd.extend(rmsds)
        successes = sum(1 for value in rmsds if value <= cutoff)
        total_successes += successes
        target_hits: dict[str, bool] = {}
        top_k_candidates: dict[str, list[str]] = {}
        for k in k_values:
            label = f"top_{k}"
            selected = ordered[:k]
            top_k_candidates[label] = [row["candidate_id"] for row in selected]
            hit = any(row["native_rmsd"] <= cutoff for row in selected)
            target_hits[label] = hit
            if hit:
                hits[label].append(target)
            slot_counts[label] += len(selected)
            slot_hits[label] += sum(
                1 for row in selected if row["native_rmsd"] <= cutoff
            )
        if candidates == 0:
            all_fail = False
        else:
            all_fail = successes == 0
            if all_fail:
                all_fail_targets.append(target)
        target_results[target] = {
            "candidates": candidates,
            "ordered_candidates": [row["candidate_id"] for row in ordered],
            "top_k_candidates": top_k_candidates,
            "hits": target_hits,
            "successful_candidates": successes,
            "best_native_rmsd": min(rmsds) if rmsds else None,
            "all_fail": all_fail,
            "zero_valid_candidates": candidates == 0,
            "tied_rank_groups": ties["tied_rank_groups"],
        }

    target_count = len(targets)
    topk: dict[str, Any] = {}
    for k in k_values:
        label = f"top_{k}"
        hit_count = len(hits[label])
        slot_count = slot_counts[label]
        topk[label] = {
            "k": k,
            "hits": hit_count,
            "hit_targets": sorted(hits[label]),
            "denominator_targets": target_count,
            "macro_accuracy": hit_count / target_count if target_count else None,
            "slot_hits": slot_hits[label],
            "evaluated_slots": slot_count,
            "slot_micro_accuracy": (
                slot_hits[label] / slot_count if slot_count else None
            ),
        }

    extra_targets = sorted(set(grouped) - set(declared)) if declared is not None else []
    missing_targets = sorted(set(declared) - set(grouped)) if declared is not None else []
    per_target_success_rates: dict[str, Any] = {}
    for target in targets:
        entry = target_results[target]
        candidates = entry["candidates"]
        per_target_success_rates[target] = {
            "candidates": candidates,
            "successful_candidates": entry["successful_candidates"],
            "candidate_success_rate": (
                entry["successful_candidates"] / candidates if candidates else None
            ),
            "topk_hits": dict(entry["hits"]),
            "all_fail": entry["all_fail"],
            "zero_valid_candidates": entry["zero_valid_candidates"],
        }
    return {
        "contract": PERFORMANCE_CONTRACT,
        "threshold_angstrom": cutoff,
        "ks": k_values,
        "tie_break_policy": TIE_BREAK_POLICY,
        "target_count": target_count,
        "declared_targets": sorted(targets),
        "evaluated_targets": sorted(evaluated_targets),
        "missing_targets": missing_targets,
        "zero_candidate_targets": sorted(zero_candidate_targets),
        "extra_targets": extra_targets,
        "complete": not missing_targets and not extra_targets,
        "evaluated_candidates": total_candidates,
        "targets": target_results,
        "topk": topk,
        "candidate_micro": {
            "successful_candidates": total_successes,
            "evaluated_candidates": total_candidates,
            "accuracy": total_successes / total_candidates if total_candidates else None,
        },
        "per_target_success_rates": per_target_success_rates,
        "rmsd_summary": rmsd_summary(all_rmsd),
        "all_fail_targets": sorted(all_fail_targets),
        "zero_valid_candidate_targets": sorted(zero_candidate_targets),
        "ties": {
            "policy": TIE_BREAK_POLICY,
            "targets_with_tied_ranks": sorted(targets_with_ties),
            "tied_rank_group_count": tied_group_total,
        },
    }


def inversion_report(
    original_rows: Sequence[Mapping[str, Any]],
    successor_rows: Sequence[Mapping[str, Any]],
    *,
    declared_targets: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Pairwise inversion rate with deterministic rank ties.

    Candidate sets must be identical per target. Ties use proposal_index then
    candidate_id; native RMSD is never consulted. A target with fewer than two
    candidates has no pairs and an undefined rate (``None``); declared targets
    with zero candidates are retained in the denominator report.
    """
    declared = _normalize_declared_targets(declared_targets)

    def normalize_side(
        rows: Sequence[Mapping[str, Any]], side: str
    ) -> dict[str, dict[str, dict[str, Any]]]:
        table: dict[str, dict[str, dict[str, Any]]] = {}
        duplicates: set[tuple[str, str]] = set()
        for index, raw in enumerate(rows, start=1):
            where = f"{side} row {index}"
            target = _text(raw.get("target"), name="target", where=where)
            candidate = _text(raw.get("candidate_id"), name="candidate_id", where=where)
            rank = _integer(raw.get("rank"), name="rank", where=where, minimum=1)
            proposal = _proposal_index(raw.get("proposal_index"), where=where)
            status = raw.get("status", "") or ""
            if not isinstance(status, str):
                raise PerformanceAuditError(f"{where}: status must be a string")
            if status.strip() not in ("", "SCORED"):
                raise PerformanceAuditError(
                    f"{where}: status {status!r} is not a ranked SCORED candidate row"
                )
            key = (target, candidate)
            if key in duplicates:
                raise PerformanceAuditError(
                    f"duplicate {side} row for target {target!r}, candidate {candidate!r}"
                )
            duplicates.add(key)
            table.setdefault(target, {})[candidate] = {
                "target": target,
                "candidate_id": candidate,
                "rank": rank,
                "proposal_index": proposal,
            }
        return table

    original = normalize_side(original_rows, "original")
    successor = normalize_side(successor_rows, "successor")
    if declared is not None:
        extra = sorted((set(original) | set(successor)) - set(declared))
        if extra:
            raise PerformanceAuditError(
                f"inversion rows contain target(s) outside the declared denominator: {extra}"
            )
        targets = declared
    else:
        if set(original) != set(successor):
            raise PerformanceAuditError(
                "original and successor target sets differ: "
                f"original-only={sorted(set(original) - set(successor))}, "
                f"successor-only={sorted(set(successor) - set(original))}"
            )
        targets = sorted(original)

    results: dict[str, Any] = {}
    total_pairs = 0
    total_inversions = 0
    total_changes = 0
    evaluated_targets: list[str] = []
    zero_candidate_targets: list[str] = []
    original_ties = 0
    successor_ties = 0
    for target in targets:
        left = original.get(target, {})
        right = successor.get(target, {})
        left_ids = set(left)
        right_ids = set(right)
        if left_ids != right_ids:
            raise PerformanceAuditError(
                f"{target!r}: original/successor candidate sets differ: "
                f"original-only={sorted(left_ids - right_ids)}, "
                f"successor-only={sorted(right_ids - left_ids)}"
            )
        candidates = len(left_ids)
        if candidates == 0:
            zero_candidate_targets.append(target)
        else:
            evaluated_targets.append(target)
        left_order = sorted(left, key=lambda cid: _order_key(left[cid]))
        right_order = sorted(right, key=lambda cid: _order_key(right[cid]))
        right_position = {cid: index for index, cid in enumerate(right_order)}
        inversions = 0
        for i, first in enumerate(left_order):
            for second in left_order[i + 1:]:
                if right_position[first] > right_position[second]:
                    inversions += 1
        pairs = candidates * (candidates - 1) // 2
        total_pairs += pairs
        total_inversions += inversions
        original_top = left_order[0] if left_order else None
        successor_top = right_order[0] if right_order else None
        changed = (
            (original_top != successor_top) if candidates else None
        )
        if changed:
            total_changes += 1
        original_tied = _rank_tie_summary(list(left.values()))["tied_group_count"]
        successor_tied = _rank_tie_summary(list(right.values()))["tied_group_count"]
        original_ties += original_tied
        successor_ties += successor_tied
        results[target] = {
            "candidates": candidates,
            "pairs": pairs,
            "inversions": inversions,
            "inversion_rate": inversions / pairs if pairs else None,
            "original_top1": original_top,
            "successor_top1": successor_top,
            "top1_selection_changed": changed,
            "original_tied_rank_groups": original_tied,
            "successor_tied_rank_groups": successor_tied,
        }

    evaluated_count = len(evaluated_targets)
    return {
        "contract": PERFORMANCE_CONTRACT,
        "tie_break_policy": TIE_BREAK_POLICY,
        "targets": results,
        "target_count": len(targets),
        "evaluated_targets": sorted(evaluated_targets),
        "target_count_with_candidates": evaluated_count,
        "zero_candidate_targets": sorted(zero_candidate_targets),
        "pairs": total_pairs,
        "inversions": total_inversions,
        "inversion_rate": total_inversions / total_pairs if total_pairs else None,
        "top1_selection_changes": total_changes,
        "top1_selection_change_rate": (
            total_changes / evaluated_count if evaluated_count else None
        ),
        "complete": not zero_candidate_targets,
        "ties": {
            "original_tied_rank_group_count": original_ties,
            "successor_tied_rank_group_count": successor_ties,
        },
    }


def comparable_inversion_report(
    original_rows: Sequence[Mapping[str, Any]],
    successor_rows: Sequence[Mapping[str, Any]],
    *,
    declared_targets: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Inversion rate restricted to comparable original/successor pairs.

    A comparable candidate pair has the same target, is present in both
    rankings, and both rows carry the same non-empty
    ``context_fingerprint_sha256`` and ``scorer_config_sha256``.  Candidates
    lacking either fingerprint, present on only one side, or differing in
    context/config are excluded and reported instead of being silently treated
    as comparable.  The pair denominator is the number of unordered candidate
    pairs among the comparable candidates of each target.  Native RMSD is never
    used for ordering or comparability.
    """
    declared = _normalize_declared_targets(declared_targets)

    def normalize_side(
        rows: Sequence[Mapping[str, Any]], side: str
    ) -> dict[str, dict[str, dict[str, Any]]]:
        table: dict[str, dict[str, dict[str, Any]]] = {}
        duplicates: set[tuple[str, str]] = set()
        for index, raw in enumerate(rows, start=1):
            where = f"{side} row {index}"
            target = _text(raw.get("target"), name="target", where=where)
            candidate = _text(raw.get("candidate_id"), name="candidate_id", where=where)
            rank = _integer(raw.get("rank"), name="rank", where=where, minimum=1)
            proposal = _proposal_index(raw.get("proposal_index"), where=where)
            status = raw.get("status", "") or ""
            if not isinstance(status, str):
                raise PerformanceAuditError(f"{where}: status must be a string")
            if status.strip() not in ("", "SCORED"):
                raise PerformanceAuditError(
                    f"{where}: status {status!r} is not a ranked SCORED candidate row"
                )
            context = _fingerprint(
                raw.get("context_fingerprint_sha256"),
                name="context_fingerprint_sha256",
                where=where,
            )
            config = _fingerprint(
                raw.get("scorer_config_sha256"),
                name="scorer_config_sha256",
                where=where,
            )
            if not context:
                raise PerformanceAuditError(
                    f"{where}: comparable inversion requires context_fingerprint_sha256"
                )
            if not config:
                raise PerformanceAuditError(
                    f"{where}: comparable inversion requires scorer_config_sha256"
                )
            key = (target, candidate)
            if key in duplicates:
                raise PerformanceAuditError(
                    f"duplicate {side} row for target {target!r}, candidate {candidate!r}"
                )
            duplicates.add(key)
            table.setdefault(target, {})[candidate] = {
                "target": target,
                "candidate_id": candidate,
                "rank": rank,
                "proposal_index": proposal,
                "context_fingerprint_sha256": context,
                "scorer_config_sha256": config,
            }
        return table

    original = normalize_side(original_rows, "original")
    successor = normalize_side(successor_rows, "successor")
    union_targets = set(original) | set(successor)
    if declared is not None:
        extra = sorted(union_targets - set(declared))
        if extra:
            raise PerformanceAuditError(
                "comparable inversion rows contain target(s) outside the declared "
                f"denominator: {extra}"
            )
        targets = declared
    else:
        targets = sorted(union_targets)

    results: dict[str, Any] = {}
    total_pairs = 0
    total_inversions = 0
    total_comparable = 0
    total_excluded = 0
    total_changes = 0
    evaluated_targets: list[str] = []
    zero_comparable_targets: list[str] = []
    excluded_totals = {
        "missing_original": 0,
        "missing_successor": 0,
        "context_mismatch": 0,
        "config_mismatch": 0,
    }
    for target in targets:
        left = original.get(target, {})
        right = successor.get(target, {})
        left_ids = set(left)
        right_ids = set(right)
        common = left_ids & right_ids
        missing_original = sorted(right_ids - left_ids)
        missing_successor = sorted(left_ids - right_ids)
        context_mismatch: list[str] = []
        config_mismatch: list[str] = []
        comparable: list[str] = []
        for candidate in sorted(common):
            context_differs = (
                left[candidate]["context_fingerprint_sha256"]
                != right[candidate]["context_fingerprint_sha256"]
            )
            config_differs = (
                left[candidate]["scorer_config_sha256"]
                != right[candidate]["scorer_config_sha256"]
            )
            if context_differs:
                context_mismatch.append(candidate)
            if config_differs:
                config_mismatch.append(candidate)
            if not context_differs and not config_differs:
                comparable.append(candidate)
        excluded_union = (left_ids | right_ids) - set(comparable)
        target_excluded = {
            "missing_original": missing_original,
            "missing_successor": missing_successor,
            "context_mismatch": context_mismatch,
            "config_mismatch": config_mismatch,
            "excluded_candidates": len(excluded_union),
        }
        excluded_totals["missing_original"] += len(missing_original)
        excluded_totals["missing_successor"] += len(missing_successor)
        excluded_totals["context_mismatch"] += len(context_mismatch)
        excluded_totals["config_mismatch"] += len(config_mismatch)
        total_excluded += len(excluded_union)
        total_comparable += len(comparable)
        if len(comparable) == 0:
            zero_comparable_targets.append(target)
        else:
            evaluated_targets.append(target)
        left_order = sorted(comparable, key=lambda cid: _order_key(left[cid]))
        right_order = sorted(comparable, key=lambda cid: _order_key(right[cid]))
        right_position = {cid: index for index, cid in enumerate(right_order)}
        inversions = 0
        for i, first in enumerate(left_order):
            for second in left_order[i + 1:]:
                if right_position[first] > right_position[second]:
                    inversions += 1
        pairs = len(comparable) * (len(comparable) - 1) // 2
        total_pairs += pairs
        total_inversions += inversions
        original_top = left_order[0] if left_order else None
        successor_top = right_order[0] if right_order else None
        changed = (
            (original_top != successor_top) if len(comparable) else None
        )
        if changed:
            total_changes += 1
        results[target] = {
            "candidates": len(left_ids | right_ids),
            "comparable_candidates": len(comparable),
            "comparable_candidate_ids": comparable,
            "pairs": pairs,
            "pair_denominator": pairs,
            "inversions": inversions,
            "inversion_rate": inversions / pairs if pairs else None,
            "original_top1": original_top,
            "successor_top1": successor_top,
            "top1_selection_changed": changed,
            "excluded": target_excluded,
        }

    evaluated_count = len(evaluated_targets)
    return {
        "contract": PERFORMANCE_CONTRACT,
        "tie_break_policy": TIE_BREAK_POLICY,
        "comparability": {
            "required_columns": [
                "context_fingerprint_sha256",
                "scorer_config_sha256",
            ],
            "definition": (
                "same target and candidate present in both rankings with equal "
                "non-empty context_fingerprint_sha256 and scorer_config_sha256"
            ),
        },
        "targets": results,
        "target_count": len(targets),
        "evaluated_targets": sorted(evaluated_targets),
        "zero_comparable_targets": sorted(zero_comparable_targets),
        "comparable_candidates": total_comparable,
        "excluded_candidates": total_excluded,
        "excluded_candidate_reasons": excluded_totals,
        "pairs": total_pairs,
        "pair_denominator": total_pairs,
        "inversions": total_inversions,
        "inversion_rate": total_inversions / total_pairs if total_pairs else None,
        "top1_selection_changes": total_changes,
        "top1_selection_change_rate": (
            total_changes / evaluated_count if evaluated_count else None
        ),
        "complete": not zero_comparable_targets,
    }


def population_cost_summary(
    rows: Sequence[Mapping[str, Any]],
    *,
    default_call_cap: int = DEFAULT_CALL_CAP,
    declared_targets: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Summarize static per-target numbered-candidate counts against a call cap."""
    default_cap = _integer(
        default_call_cap,
        name="default_call_cap",
        where="population cost",
        minimum=1,
    )
    declared = _normalize_declared_targets(declared_targets)
    targets: dict[str, Any] = {}
    for index, raw in enumerate(rows, start=1):
        where = f"population row {index}"
        target = _text(raw.get("target"), name="target", where=where)
        if target in targets:
            raise PerformanceAuditError(f"{where}: duplicate target {target!r}")
        count = _integer(
            raw.get("numbered_candidates"),
            name="numbered_candidates",
            where=where,
            minimum=0,
        )
        cap_value = raw.get("call_cap")
        cap = (
            default_cap
            if cap_value is None or (isinstance(cap_value, str) and not cap_value.strip())
            else _integer(cap_value, name="call_cap", where=where, minimum=1)
        )
        targets[target] = {
            "target": target,
            "numbered_candidates": count,
            "call_cap": cap,
            "scorer_calls_under_cap": min(count, cap),
            "overflow": max(0, count - cap),
            "within_cap": count <= cap,
        }
    if declared is not None:
        missing = sorted(set(declared) - set(targets))
        extra = sorted(set(targets) - set(declared))
        if missing:
            raise PerformanceAuditError(
                f"population cost table is missing declared target(s): {missing}"
            )
        if extra:
            raise PerformanceAuditError(
                f"population cost table has target(s) outside the denominator: {extra}"
            )
        ordered_targets = declared
    else:
        ordered_targets = sorted(targets)
    if not ordered_targets:
        raise PerformanceAuditError("population cost table has no targets")

    total_candidates = sum(targets[t]["numbered_candidates"] for t in ordered_targets)
    total_calls = sum(targets[t]["scorer_calls_under_cap"] for t in ordered_targets)
    total_overflow = sum(targets[t]["overflow"] for t in ordered_targets)
    over_cap = [t for t in ordered_targets if not targets[t]["within_cap"]]
    return {
        "contract": PERFORMANCE_CONTRACT,
        "default_call_cap": default_cap,
        "target_count": len(ordered_targets),
        "targets": {t: targets[t] for t in ordered_targets},
        "total_candidates": total_candidates,
        "total_scorer_calls_under_cap": total_calls,
        "total_overflow": total_overflow,
        "targets_over_cap": over_cap,
        "targets_within_cap": [t for t in ordered_targets if targets[t]["within_cap"]],
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--ranks",
        help="ranked-candidate TSV (optional only when --population is used alone)",
    )
    parser.add_argument("--ks", default="1,5", help="comma-separated k values (default: 1,5)")
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD_ANGSTROM,
        help="native-RMSD success threshold in Angstrom (default: 2.0)",
    )
    parser.add_argument(
        "--targets",
        help="declared target denominator, one target per line (comments allowed)",
    )
    parser.add_argument(
        "--denominators",
        help="score-attempt denominator TSV (attempted/scored/failed/ineligible/not_attempted)",
    )
    parser.add_argument("--inversions-original", help="original ranking TSV")
    parser.add_argument("--inversions-successor", help="successor ranking TSV")
    parser.add_argument(
        "--comparable-inversions-original",
        help="original TSV for context/config-comparable inversion denominator",
    )
    parser.add_argument(
        "--comparable-inversions-successor",
        help="successor TSV for context/config-comparable inversion denominator",
    )
    parser.add_argument("--population", help="static population cost TSV")
    parser.add_argument(
        "--call-cap",
        type=int,
        default=DEFAULT_CALL_CAP,
        help="default per-target scorer call cap for --population (default: 64)",
    )
    parser.add_argument("--json-out", help="write the audit report as JSON")
    parser.add_argument(
        "--allow-missing-targets",
        action="store_true",
        help="allow declared targets with zero valid candidates without failing the audit",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        ks = [int(part) for part in args.ks.split(",") if part.strip()]
        declared = (
            read_denominator_targets(args.targets) if args.targets else None
        )
        ranks_path = Path(args.ranks) if args.ranks else None
        if ranks_path is None:
            if not args.population:
                raise PerformanceAuditError(
                    "--ranks is required unless --population is supplied on its own"
                )
            if (
                args.inversions_original
                or args.inversions_successor
                or args.comparable_inversions_original
                or args.comparable_inversions_successor
            ):
                raise PerformanceAuditError(
                    "inversion comparison requires --ranks"
                )
            rows = []
        else:
            rows = read_performance_table(ranks_path, require_rmsd=True)
        report: dict[str, Any] = {
            "contract": PERFORMANCE_CONTRACT,
            "inputs": {},
            "performance": None,
            "inversions": None,
            "comparable_inversions": None,
            "denominators": None,
            "population_cost": None,
        }
        if ranks_path is not None:
            report["inputs"]["ranks"] = {
                "path": str(ranks_path),
                "sha256": _file_sha256(ranks_path),
                "rows": len(rows),
            }
            report["performance"] = performance_report(
                rows,
                ks=ks,
                threshold=args.threshold,
                declared_targets=declared,
            )
        if bool(args.inversions_original) != bool(args.inversions_successor):
            raise PerformanceAuditError(
                "--inversions-original and --inversions-successor must be supplied together"
            )
        if args.inversions_original:
            original_path = Path(args.inversions_original)
            successor_path = Path(args.inversions_successor)
            original = read_performance_table(original_path, require_rmsd=False)
            successor = read_performance_table(successor_path, require_rmsd=False)
            if (not original or not successor) and declared is None:
                raise PerformanceAuditError(
                    "empty inversion ranking requires --targets to declare the denominator"
                )
            report["inversions"] = inversion_report(
                original, successor, declared_targets=declared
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
        if bool(args.comparable_inversions_original) != bool(
            args.comparable_inversions_successor
        ):
            raise PerformanceAuditError(
                "--comparable-inversions-original and "
                "--comparable-inversions-successor must be supplied together"
            )
        if args.comparable_inversions_original:
            original_path = Path(args.comparable_inversions_original)
            successor_path = Path(args.comparable_inversions_successor)
            original = read_performance_table(original_path, require_rmsd=False)
            successor = read_performance_table(successor_path, require_rmsd=False)
            report["comparable_inversions"] = comparable_inversion_report(
                original, successor, declared_targets=declared
            )
            report["inputs"]["comparable_inversions"] = {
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
            report["denominators"] = denominator_report(
                read_target_denominators(denominator_path)
            )
            report["inputs"]["denominators"] = {
                "path": str(denominator_path),
                "sha256": _file_sha256(denominator_path),
            }
        if args.population:
            population_path = Path(args.population)
            _, population_rows = _read_tsv(population_path)
            report["population_cost"] = population_cost_summary(
                population_rows,
                default_call_cap=args.call_cap,
                declared_targets=declared,
            )
            report["inputs"]["population"] = {
                "path": str(population_path),
                "sha256": _file_sha256(population_path),
            }
        coverage_ok = (
            ranks_path is None
            or bool(report["performance"]["complete"])
            or bool(args.allow_missing_targets)
        )
        denominator_ok = (
            report["denominators"] is None
            or bool(report["denominators"]["consistent"])
        )
        report["audit_ok"] = coverage_ok and denominator_ok
        text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
        if args.json_out:
            Path(args.json_out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if report["audit_ok"] else 2
    except (PerformanceAuditError, OSError, ValueError, csv.Error) as exc:
        print(f"audit_r7_performance: ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
