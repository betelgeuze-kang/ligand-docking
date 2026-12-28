from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
UPSTREAM_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2"
EVIDENCE_DIR = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage2_5_8/w2"

BASE_COMMIT = "8313b42173444d5d37fd662f85c8a3e2d6c8f4cd"
PANEL_ID = "stage2_5_6_w2_independent_ambiguity_cross_target_v1"
TASK_ID = "stage2_5_8_w2_p0_1_ledger_dynamic_reaggregation_v1"
SCHEMA_ID = "betelgeuze.step11_stage2_5_8_w2_p0_1_coverage_aggregation/1.0.0"
MANIFEST_SCHEMA_ID = "betelgeuze.step11_stage2_5_8_w2_p0_1_manifest/1.0.0"
UPSTREAM_MANIFEST = "sha256_manifest.json"
UPSTREAM_POSITION_LEDGER = "recomputed_position_ledger.tsv"
UPSTREAM_PAIR_RESULTS = "recomputed_pair_results.tsv"
UPSTREAM_POSITION_LEDGER_SHA256 = (
    "137ffc9ea96f7a50ff0c477d726429eb8e6911d9cb4795ce755f5b7bd2bb66a7"
)
UPSTREAM_PAIR_RESULTS_SHA256 = (
    "478c27cedd70a57d6caf23c3c9a47c251e84cc86c4a1a7732998817ddc71bd27"
)

COVERAGE_TSV = "p0_1_coverage_aggregation.tsv"
SUMMARY_JSON = "p0_1_coverage_aggregation.json"
CROSSCHECK_JSON = "p0_1_central_coverage_crosscheck.json"
REPORT_MD = "p0_1_coverage_REPORT.ko.md"
MANIFEST_JSON = "p0_1_sha256_manifest.json"
OUTPUT_FILES = (COVERAGE_TSV, SUMMARY_JSON, CROSSCHECK_JSON, REPORT_MD)

DEFAULT_CENTRAL_COVERAGE = Path(
    "/home/betelgeuze/Documents/dsh-step11-s25-20261227-fbacad/"
    "followup-s257/review-8OoEQQ0f/coverage.csv"
)
CENTRAL_SOURCE_LOGICAL_NAME = "followup-s257/review-8OoEQQ0f/coverage.csv"

EXPECTED_PAIR_IDS = (
    "M56_A01",
    "M56_A02",
    "M56_A03",
    "M56_P01",
    "M56_P02",
    "M56_P03",
    "M56_N01",
    "M56_N02",
)
EXPECTED_PAIR_COUNTS = {
    "M56_A01": 2,
    "M56_A02": 16,
    "M56_A03": 50,
    "M56_P01": 9,
    "M56_P02": 8,
    "M56_P03": 1,
    "M56_N01": 1,
    "M56_N02": 1,
}
EXPECTED_TOTAL_POSITIONS = 88
EXPECTED_GATE_PASS = 6
EXPECTED_LABEL_MATCH = 4
EXPECTED_JOINT_SUCCESS = 4
EXPECTED_GATE_FAILED_PAIR_IDS = ("M56_A02", "M56_N01")
EXPECTED_LABEL_MISMATCH_PAIR_IDS = ("M56_A02", "M56_N01", "M56_P01", "M56_P02")
EXPECTED_WEAK_TOTAL = 18
EXPECTED_A03_WEAK = 18
EXPECTED_A03_PARTIAL = 12
EXPECTED_A03_ALIGNED_NO_POCKET = 20

POSITION_CATEGORIES = (
    "SUPPORTED_DOMAIN_POCKET_OVERLAP",
    "PARTIAL_DOMAIN_POCKET_OVERLAP",
    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    "INDETERMINATE_WEAK_DOMAIN_POCKET",
    "WEAK_DOMAIN_NO_POCKET_SUPPORT",
    "NO_DOMAIN_HIT",
)
LEGACY_POSITION_CATEGORIES = tuple(
    category
    for category in POSITION_CATEGORIES
    if category != "WEAK_DOMAIN_NO_POCKET_SUPPORT"
)
KNOWN_M57_POSITION_CALLS = POSITION_CATEGORIES + ("NONCONTACT_CANDIDATE_CHAIN",)
DEDICATED_WEAK_CATEGORY = "WEAK_DOMAIN_NO_POCKET_SUPPORT"

PAIR_REQUIRED_COLUMNS = (
    "pair_id",
    "group",
    "structural_pair_id",
    "target_group_id",
    "query_pdb",
    "reference_pdb",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "expected_primary_call",
    "success_rule_id",
    "observed_primary_label",
    "gate_pass",
    "label_match",
    "gate_pass_and_label_match",
    "position_count",
)
LEDGER_REQUIRED_COLUMNS = (
    "panel_id",
    "pair_id",
    "pair_position_id",
    "query_site_key",
    "reference_site_key",
    "position_primary_call",
    "position_observed_call",
    "recomputed_call",
    "pair_observed_call",
    "gate_pass",
)
COVERAGE_COLUMNS = (
    "pair_id",
    "group",
    "structural_pair_id",
    "target_group_id",
    "query_pdb",
    "reference_pdb",
    "query_target_ligand_ccd",
    "reference_target_ligand_ccd",
    "total_positions",
    "named_positions_all_categories",
    "legacy_named_positions_without_weak",
    "unrepresented_positions",
    "unclassified_new_value_positions",
    *POSITION_CATEGORIES,
    "gate_pass",
    "label_match",
    "gate_pass_and_label_match",
    "expected_primary_call",
    "observed_primary_label",
    "success_rule_id",
)


class CoverageAggregationError(ValueError):
    """Raised when the frozen ledger cannot be safely aggregated."""


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise CoverageAggregationError(f"JSON root must be object: {path}")
    return payload


def _read_tsv(
    path: Path, required_columns: Sequence[str], context: str
) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    if not fieldnames:
        raise CoverageAggregationError(f"{context}: empty TSV header")
    missing = [col for col in required_columns if col not in fieldnames]
    if missing:
        raise CoverageAggregationError(f"{context}: missing columns {missing}")
    for index, row in enumerate(rows, start=2):
        if None in row:
            raise CoverageAggregationError(
                f"{context}: row {index} has extra fields beyond header"
            )
        for col in fieldnames:
            if row.get(col) is None:
                raise CoverageAggregationError(
                    f"{context}: row {index} missing value for {col}"
                )
    return fieldnames, rows


def _parse_bool(value: Any, context: str) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip()
    if text == "True":
        return True
    if text == "False":
        return False
    raise CoverageAggregationError(f"{context}: invalid boolean {value!r}")


def _parse_positive_int(value: Any, context: str) -> int:
    text = str(value).strip()
    if not text.isdigit():
        raise CoverageAggregationError(f"{context}: invalid integer {value!r}")
    number = int(text)
    if number <= 0:
        raise CoverageAggregationError(f"{context}: integer must be positive")
    return number


def _manifest_file_map(manifest: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    files = manifest.get("files")
    if not isinstance(files, list):
        raise CoverageAggregationError("upstream manifest has no files list")
    mapping: dict[str, dict[str, Any]] = {}
    for entry in files:
        if not isinstance(entry, dict) or "path" not in entry:
            raise CoverageAggregationError("upstream manifest contains invalid entry")
        name = str(entry["path"])
        if name in mapping:
            raise CoverageAggregationError(f"upstream manifest duplicate path: {name}")
        mapping[name] = entry
    return mapping


def load_upstream_bundle(upstream_dir: Path = UPSTREAM_DIR) -> dict[str, Any]:
    """Load and hash-verify the frozen Stage 2.5.7 pair and position tables."""
    manifest_path = upstream_dir / UPSTREAM_MANIFEST
    position_path = upstream_dir / UPSTREAM_POSITION_LEDGER
    pair_path = upstream_dir / UPSTREAM_PAIR_RESULTS
    for path in (manifest_path, position_path, pair_path):
        if not path.is_file():
            raise CoverageAggregationError(f"required upstream file missing: {path}")
    manifest = _read_json(manifest_path)
    manifest_files = _manifest_file_map(manifest)
    source_infos: dict[str, dict[str, Any]] = {}
    expected_hashes = {
        UPSTREAM_POSITION_LEDGER: UPSTREAM_POSITION_LEDGER_SHA256,
        UPSTREAM_PAIR_RESULTS: UPSTREAM_PAIR_RESULTS_SHA256,
    }
    for name, expected_sha in expected_hashes.items():
        if name not in manifest_files:
            raise CoverageAggregationError(f"upstream manifest lacks {name}")
        entry = manifest_files[name]
        path = upstream_dir / name
        payload = path.read_bytes()
        actual_sha = sha256_bytes(payload)
        if actual_sha != expected_sha:
            raise CoverageAggregationError(
                f"frozen upstream hash mismatch for {name}: {actual_sha}"
            )
        if int(entry.get("bytes", -1)) != len(payload):
            raise CoverageAggregationError(
                f"frozen upstream byte-size mismatch for {name}"
            )
        if str(entry.get("sha256")) != actual_sha:
            raise CoverageAggregationError(
                f"upstream manifest hash mismatch for {name}"
            )
        source_infos[name] = {
            "relative_path": (
                "benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/" + name
            ),
            "bytes": len(payload),
            "sha256": actual_sha,
            "upstream_manifest_entry_verified": True,
        }
    _, pair_rows = _read_tsv(
        pair_path, PAIR_REQUIRED_COLUMNS, "upstream pair results"
    )
    _, ledger_rows = _read_tsv(
        position_path, LEDGER_REQUIRED_COLUMNS, "upstream position ledger"
    )
    return {
        "upstream_dir": upstream_dir,
        "manifest": manifest,
        "manifest_sha256": sha256_file(manifest_path),
        "source_infos": source_infos,
        "pair_rows": pair_rows,
        "ledger_rows": ledger_rows,
    }


def _validated_pair_metadata(
    pair_rows: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    if len(pair_rows) != len(EXPECTED_PAIR_IDS):
        raise CoverageAggregationError(
            f"pair row denominator mismatch: expected {len(EXPECTED_PAIR_IDS)}, "
            f"got {len(pair_rows)}"
        )
    seen: set[str] = set()
    metadata: dict[str, dict[str, Any]] = {}
    for row in pair_rows:
        pair_id = str(row.get("pair_id", "")).strip()
        if not pair_id:
            raise CoverageAggregationError("pair row has empty pair_id")
        if pair_id in seen:
            raise CoverageAggregationError(f"duplicate pair row: {pair_id}")
        if pair_id not in EXPECTED_PAIR_IDS:
            raise CoverageAggregationError(f"unexpected pair row: {pair_id}")
        seen.add(pair_id)
        position_count = _parse_positive_int(
            row.get("position_count"), f"pair {pair_id} position_count"
        )
        if position_count != EXPECTED_PAIR_COUNTS[pair_id]:
            raise CoverageAggregationError(
                f"pair {pair_id} denominator mismatch: expected "
                f"{EXPECTED_PAIR_COUNTS[pair_id]}, got {position_count}"
            )
        gate_pass = _parse_bool(row.get("gate_pass"), f"pair {pair_id} gate_pass")
        label_match = _parse_bool(row.get("label_match"), f"pair {pair_id} label_match")
        joint = _parse_bool(
            row.get("gate_pass_and_label_match"),
            f"pair {pair_id} gate_pass_and_label_match",
        )
        if joint != (gate_pass and label_match):
            raise CoverageAggregationError(
                f"pair {pair_id} joint success inconsistent with gate/label"
            )
        metadata[pair_id] = {
            "pair_id": pair_id,
            "group": str(row["group"]),
            "structural_pair_id": str(row["structural_pair_id"]),
            "target_group_id": str(row["target_group_id"]),
            "query_pdb": str(row["query_pdb"]),
            "reference_pdb": str(row["reference_pdb"]),
            "query_target_ligand_ccd": str(row["query_target_ligand_ccd"]),
            "reference_target_ligand_ccd": str(row["reference_target_ligand_ccd"]),
            "expected_primary_call": str(row["expected_primary_call"]),
            "success_rule_id": str(row["success_rule_id"]),
            "observed_primary_label": str(row["observed_primary_label"]),
            "gate_pass": gate_pass,
            "label_match": label_match,
            "gate_pass_and_label_match": joint,
            "position_count": position_count,
        }
    missing = [pair_id for pair_id in EXPECTED_PAIR_IDS if pair_id not in seen]
    if missing:
        raise CoverageAggregationError(f"missing pair rows: {missing}")
    total_positions = sum(item["position_count"] for item in metadata.values())
    if total_positions != EXPECTED_TOTAL_POSITIONS:
        raise CoverageAggregationError(
            f"global denominator mismatch: expected {EXPECTED_TOTAL_POSITIONS}, "
            f"got {total_positions}"
        )
    gate_pass_ids = sorted(
        pair_id
        for pair_id, item in metadata.items()
        if item["gate_pass"]
    )
    label_mismatch_ids = sorted(
        pair_id
        for pair_id, item in metadata.items()
        if not item["label_match"]
    )
    joint_count = sum(
        1 for item in metadata.values() if item["gate_pass_and_label_match"]
    )
    if len(gate_pass_ids) != EXPECTED_GATE_PASS:
        raise CoverageAggregationError(
            f"gate pass denominator mismatch: expected {EXPECTED_GATE_PASS}, "
            f"got {len(gate_pass_ids)}"
        )
    if len(label_mismatch_ids) != len(EXPECTED_PAIR_IDS) - EXPECTED_LABEL_MATCH:
        raise CoverageAggregationError("label mismatch denominator mismatch")
    if tuple(label_mismatch_ids) != EXPECTED_LABEL_MISMATCH_PAIR_IDS:
        raise CoverageAggregationError(
            f"label mismatch roster changed: {label_mismatch_ids}"
        )
    if joint_count != EXPECTED_JOINT_SUCCESS:
        raise CoverageAggregationError(
            f"joint success denominator mismatch: expected {EXPECTED_JOINT_SUCCESS}, "
            f"got {joint_count}"
        )
    failed = sorted(
        pair_id for pair_id, item in metadata.items() if not item["gate_pass"]
    )
    if tuple(failed) != EXPECTED_GATE_FAILED_PAIR_IDS:
        raise CoverageAggregationError(f"gate failure roster changed: {failed}")
    return metadata


def _validate_ledger_rows(
    ledger_rows: Sequence[Mapping[str, Any]],
    pair_metadata: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, int]]:
    by_pair: dict[str, list[dict[str, Any]]] = {
        pair_id: [] for pair_id in EXPECTED_PAIR_IDS
    }
    seen_position_ids: set[str] = set()
    seen_combinations: set[tuple[str, str, str]] = set()
    unknown_calls: list[str] = []
    unrepresented_calls: list[str] = []
    consistency_errors: list[str] = []
    for row in ledger_rows:
        pair_id = str(row["pair_id"]).strip()
        position_id = str(row["pair_position_id"]).strip()
        if pair_id not in pair_metadata:
            raise CoverageAggregationError(f"ledger row has unknown pair_id: {pair_id}")
        if str(row["panel_id"]) != PANEL_ID:
            raise CoverageAggregationError(
                f"ledger panel_id mismatch for {position_id}: {row['panel_id']}"
            )
        if not position_id:
            raise CoverageAggregationError(f"empty pair_position_id for pair {pair_id}")
        if position_id in seen_position_ids:
            raise CoverageAggregationError(f"duplicate pair_position_id: {position_id}")
        seen_position_ids.add(position_id)
        combination = (
            pair_id,
            str(row["query_site_key"]),
            str(row["reference_site_key"]),
        )
        if combination in seen_combinations:
            raise CoverageAggregationError(
                f"duplicate site combination for {position_id}: {combination}"
            )
        seen_combinations.add(combination)
        call = str(row["position_primary_call"]).strip()
        observed_call = str(row["position_observed_call"]).strip()
        recomputed_call = str(row["recomputed_call"]).strip()
        if call != observed_call or call != recomputed_call:
            consistency_errors.append(
                f"{position_id}: primary={call!r} observed={observed_call!r} "
                f"recomputed={recomputed_call!r}"
            )
        if call not in KNOWN_M57_POSITION_CALLS:
            unknown_calls.append(f"{position_id}:{call}")
            continue
        if call not in POSITION_CATEGORIES:
            unrepresented_calls.append(f"{position_id}:{call}")
        if not str(row["pair_observed_call"]).strip():
            raise CoverageAggregationError(
                f"empty pair_observed_call for {position_id}"
            )
        row_gate = _parse_bool(row["gate_pass"], f"{position_id} gate_pass")
        if row_gate != pair_metadata[pair_id]["gate_pass"]:
            raise CoverageAggregationError(
                f"{position_id} gate_pass disagrees with pair metadata"
            )
        by_pair[pair_id].append(dict(row))
    if consistency_errors:
        raise CoverageAggregationError(
            "position call columns inconsistent: " + "; ".join(consistency_errors[:5])
        )
    if unknown_calls:
        raise CoverageAggregationError(
            "unclassified/new position call value(s): " + "; ".join(unknown_calls[:5])
        )
    if unrepresented_calls:
        raise CoverageAggregationError(
            "allowed but unrepresented position call value(s): "
            + "; ".join(unrepresented_calls[:5])
        )
    for pair_id in EXPECTED_PAIR_IDS:
        expected_count = pair_metadata[pair_id]["position_count"]
        actual_count = len(by_pair[pair_id])
        if actual_count == 0:
            raise CoverageAggregationError(
                f"pair {pair_id} missing from position ledger"
            )
        if actual_count != expected_count:
            raise CoverageAggregationError(
                f"pair {pair_id} denominator mismatch: expected {expected_count} "
                f"ledger rows, got {actual_count}"
            )
    total_rows = sum(len(rows) for rows in by_pair.values())
    if total_rows != EXPECTED_TOTAL_POSITIONS:
        raise CoverageAggregationError(
            f"ledger denominator mismatch: expected {EXPECTED_TOTAL_POSITIONS}, "
            f"got {total_rows}"
        )
    if len(ledger_rows) != total_rows:
        raise CoverageAggregationError("ledger row count mismatch after grouping")
    return by_pair, {
        "ledger_rows": len(ledger_rows),
        "unique_pair_position_ids": len(seen_position_ids),
        "unique_site_combinations": len(seen_combinations),
        "missing_rows": 0,
        "duplicate_pair_position_ids": 0,
        "duplicate_site_combinations": 0,
        "unknown_position_call_rows": 0,
        "unrepresented_position_call_rows": 0,
    }


def aggregate_position_ledger(
    pair_rows: Sequence[Mapping[str, Any]],
    ledger_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Dynamically recompute pair coverage from the frozen position ledger."""
    pair_metadata = _validated_pair_metadata(pair_rows)
    by_pair, ledger_checks = _validate_ledger_rows(ledger_rows, pair_metadata)
    coverage_rows: list[dict[str, Any]] = []
    global_counts: Counter[str] = Counter()
    for pair_id in EXPECTED_PAIR_IDS:
        metadata = pair_metadata[pair_id]
        rows = by_pair[pair_id]
        counts = Counter(str(row["position_primary_call"]).strip() for row in rows)
        category_counts = {category: int(counts.get(category, 0)) for category in POSITION_CATEGORIES}
        for category in POSITION_CATEGORIES:
            global_counts[category] += category_counts[category]
        total = len(rows)
        named_all = sum(category_counts.values())
        legacy_named = sum(
            category_counts[category] for category in LEGACY_POSITION_CATEGORIES
        )
        unrepresented = total - named_all
        if named_all != total or unrepresented != 0:
            raise CoverageAggregationError(
                f"pair {pair_id} has unrepresented positions: {unrepresented}"
            )
        if total != metadata["position_count"]:
            raise CoverageAggregationError(
                f"pair {pair_id} aggregation denominator mismatch"
            )
        coverage_row = {
            "pair_id": pair_id,
            "group": metadata["group"],
            "structural_pair_id": metadata["structural_pair_id"],
            "target_group_id": metadata["target_group_id"],
            "query_pdb": metadata["query_pdb"],
            "reference_pdb": metadata["reference_pdb"],
            "query_target_ligand_ccd": metadata["query_target_ligand_ccd"],
            "reference_target_ligand_ccd": metadata["reference_target_ligand_ccd"],
            "total_positions": total,
            "named_positions_all_categories": named_all,
            "legacy_named_positions_without_weak": legacy_named,
            "unrepresented_positions": unrepresented,
            "unclassified_new_value_positions": 0,
            **category_counts,
            "gate_pass": metadata["gate_pass"],
            "label_match": metadata["label_match"],
            "gate_pass_and_label_match": metadata["gate_pass_and_label_match"],
            "expected_primary_call": metadata["expected_primary_call"],
            "observed_primary_label": metadata["observed_primary_label"],
            "success_rule_id": metadata["success_rule_id"],
        }
        coverage_rows.append(coverage_row)
    if sum(row["total_positions"] for row in coverage_rows) != EXPECTED_TOTAL_POSITIONS:
        raise CoverageAggregationError("global aggregation total mismatch")
    if global_counts[DEDICATED_WEAK_CATEGORY] != EXPECTED_WEAK_TOTAL:
        raise CoverageAggregationError(
            f"dedicated WEAK total mismatch: {global_counts[DEDICATED_WEAK_CATEGORY]}"
        )
    a03 = next(row for row in coverage_rows if row["pair_id"] == "M56_A03")
    if a03[DEDICATED_WEAK_CATEGORY] != EXPECTED_A03_WEAK:
        raise CoverageAggregationError("M56_A03 WEAK dedicated count mismatch")
    if a03["PARTIAL_DOMAIN_POCKET_OVERLAP"] != EXPECTED_A03_PARTIAL:
        raise CoverageAggregationError("M56_A03 PARTIAL dedicated count mismatch")
    if (
        a03["DOMAIN_ALIGNED_NO_POCKET_OVERLAP"]
        != EXPECTED_A03_ALIGNED_NO_POCKET
    ):
        raise CoverageAggregationError(
            "M56_A03 DOMAIN_ALIGNED_NO_POCKET dedicated count mismatch"
        )
    if sum(
        a03[category] for category in POSITION_CATEGORIES
    ) != a03["total_positions"]:
        raise CoverageAggregationError("M56_A03 category subtotal mismatch")
    gate_pass_count = sum(1 for row in coverage_rows if row["gate_pass"])
    label_match_count = sum(1 for row in coverage_rows if row["label_match"])
    joint_count = sum(
        1 for row in coverage_rows if row["gate_pass_and_label_match"]
    )
    if (
        gate_pass_count != EXPECTED_GATE_PASS
        or label_match_count != EXPECTED_LABEL_MATCH
        or joint_count != EXPECTED_JOINT_SUCCESS
    ):
        raise CoverageAggregationError("headline metric preservation check failed")
    totals = {
        "pair_count": len(coverage_rows),
        "total_positions": sum(row["total_positions"] for row in coverage_rows),
        "named_positions_all_categories": sum(
            row["named_positions_all_categories"] for row in coverage_rows
        ),
        "legacy_named_positions_without_weak": sum(
            row["legacy_named_positions_without_weak"] for row in coverage_rows
        ),
        "unrepresented_positions": sum(
            row["unrepresented_positions"] for row in coverage_rows
        ),
        "unclassified_new_value_positions": 0,
        "gate_pass_count": gate_pass_count,
        "gate_pass_denominator": len(coverage_rows),
        "label_match_count": label_match_count,
        "label_match_denominator": len(coverage_rows),
        "gate_pass_and_label_match_count": joint_count,
        "gate_pass_and_label_match_denominator": len(coverage_rows),
        "failed_gate_pair_ids": sorted(
            row["pair_id"] for row in coverage_rows if not row["gate_pass"]
        ),
        "label_mismatch_pair_ids": sorted(
            row["pair_id"] for row in coverage_rows if not row["label_match"]
        ),
        "category_counts": {
            category: int(global_counts[category]) for category in POSITION_CATEGORIES
        },
    }
    return {
        "pair_rows": coverage_rows,
        "totals": totals,
        "ledger_guard": ledger_checks,
        "dedicated_column_checks": {
            "dedicated_column": DEDICATED_WEAK_CATEGORY,
            "m56_a03": {
                "DOMAIN_ALIGNED_NO_POCKET_OVERLAP": a03[
                    "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
                ],
                "PARTIAL_DOMAIN_POCKET_OVERLAP": a03[
                    "PARTIAL_DOMAIN_POCKET_OVERLAP"
                ],
                "WEAK_DOMAIN_NO_POCKET_SUPPORT": a03[
                    "WEAK_DOMAIN_NO_POCKET_SUPPORT"
                ],
                "sum": sum(a03[category] for category in POSITION_CATEGORIES),
                "total_positions": a03["total_positions"],
            },
            "global_WEAK_DOMAIN_NO_POCKET_SUPPORT": global_counts[
                DEDICATED_WEAK_CATEGORY
            ],
            "legacy_unnamed_count_repaired": global_counts[
                DEDICATED_WEAK_CATEGORY
            ],
            "all_pair_subtotals_match_total": all(
                row["named_positions_all_categories"] == row["total_positions"]
                for row in coverage_rows
            ),
        },
    }


def crosscheck_central_coverage(
    coverage_rows: Sequence[Mapping[str, Any]],
    central_rows: Sequence[Mapping[str, str]],
    *,
    central_sha256: str,
) -> dict[str, Any]:
    """Compare our ledger-derived coverage to central coverage.csv (never a source)."""
    by_pair = {str(row["pair_id"]): row for row in coverage_rows}
    central_by_pair: dict[str, Mapping[str, str]] = {}
    for row in central_rows:
        name = str(row.get("pair", "")).strip()
        if not name:
            continue
        if name in central_by_pair:
            raise CoverageAggregationError(f"duplicate pair in central coverage: {name}")
        central_by_pair[name] = row
    differences: list[dict[str, Any]] = []
    pair_comparisons: list[dict[str, Any]] = []
    all_pairs = sorted(set(by_pair) | set(central_by_pair))
    required_central_columns = (
        "pair",
        "total",
        "w2_named_counts",
        "unrepresented",
        "gate",
        "match",
        *POSITION_CATEGORIES,
    )
    if central_rows:
        missing_columns = [
            col for col in required_central_columns if col not in central_rows[0]
        ]
        if missing_columns:
            raise CoverageAggregationError(
                f"central coverage missing columns: {missing_columns}"
            )
    for pair_id in all_pairs:
        ours = by_pair.get(pair_id)
        central = central_by_pair.get(pair_id)
        if ours is None or central is None:
            differences.append(
                {
                    "pair_id": pair_id,
                    "field": "pair_presence",
                    "ours": ours is not None,
                    "central": central is not None,
                }
            )
            continue
        expected = {
            "total": int(ours["total_positions"]),
            "w2_named_counts": int(ours["legacy_named_positions_without_weak"]),
            "unrepresented": int(ours["unrepresented_positions"])
            + int(ours[DEDICATED_WEAK_CATEGORY]),
            "gate": bool(ours["gate_pass"]),
            "match": bool(ours["label_match"]),
            **{
                category: int(ours[category])
                for category in POSITION_CATEGORIES
            },
        }
        central_parsed: dict[str, Any] = {
            "total": int(central["total"]),
            "w2_named_counts": int(central["w2_named_counts"]),
            "unrepresented": int(central["unrepresented"]),
            "gate": _parse_bool(central["gate"], f"central {pair_id} gate"),
            "match": _parse_bool(central["match"], f"central {pair_id} match"),
            **{
                category: int(central[category])
                for category in POSITION_CATEGORIES
            },
        }
        pair_diffs = []
        for field, expected_value in expected.items():
            if central_parsed[field] != expected_value:
                pair_diffs.append(
                    {
                        "pair_id": pair_id,
                        "field": field,
                        "ours": expected_value,
                        "central": central_parsed[field],
                    }
                )
        differences.extend(pair_diffs)
        pair_comparisons.append(
            {
                "pair_id": pair_id,
                "match": not pair_diffs,
                "fields_compared": sorted(expected),
                "central_total": central_parsed["total"],
                "our_total": expected["total"],
                "central_legacy_named_counts": central_parsed["w2_named_counts"],
                "our_legacy_named_counts": expected["w2_named_counts"],
                "central_unrepresented_legacy": central_parsed["unrepresented"],
                "our_restored_weak_count": int(ours[DEDICATED_WEAK_CATEGORY]),
            }
        )
    if len(coverage_rows) != len(EXPECTED_PAIR_IDS):
        differences.append(
            {
                "pair_id": None,
                "field": "coverage_pair_count",
                "ours": len(coverage_rows),
                "central": len(central_rows),
            }
        )
    return {
        "schema_id": "betelgeuze.step11_stage2_5_8_w2_p0_1_central_crosscheck/1.0.0",
        "source_logical_name": CENTRAL_SOURCE_LOGICAL_NAME,
        "source_sha256": central_sha256,
        "used_as_aggregation_source": False,
        "purpose": "cross-check only; all counts are derived from the frozen Stage 2.5.7 ledger",
        "pair_count_compared": len(pair_comparisons),
        "all_match": not differences and len(pair_comparisons) == len(EXPECTED_PAIR_IDS),
        "differences": differences,
        "pair_comparisons": pair_comparisons,
        "mapping_notes": {
            "central_w2_named_counts": (
                "central legacy named counts sum all categories except "
                "WEAK_DOMAIN_NO_POCKET_SUPPORT"
            ),
            "central_unrepresented": (
                "central legacy unrepresented count equals our restored "
                "WEAK_DOMAIN_NO_POCKET_SUPPORT count; our corrected coverage has "
                "unrepresented_positions=0"
            ),
        },
    }


def _coverage_tsv_text(coverage_rows: Sequence[Mapping[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=list(COVERAGE_COLUMNS),
        delimiter="\t",
        lineterminator="\n",
        extrasaction="ignore",
    )
    writer.writeheader()
    for row in coverage_rows:
        writer.writerow({column: row[column] for column in COVERAGE_COLUMNS})
    return buffer.getvalue()


def _summary_payload(
    bundle: Mapping[str, Any],
    aggregation: Mapping[str, Any],
) -> dict[str, Any]:
    totals = aggregation["totals"]
    return {
        "schema_id": SCHEMA_ID,
        "task_id": TASK_ID,
        "panel_id": PANEL_ID,
        "base_commit": BASE_COMMIT,
        "scope_note": (
            "Stage 2.5.8 P0-1 dynamic re-aggregation of the frozen Stage 2.5.7 "
            "8-pair/88-position ledger. Adds the dedicated "
            "WEAK_DOMAIN_NO_POCKET_SUPPORT column and fails closed on missing, "
            "duplicate, unclassified, unrepresented, or denominator-mismatched input. "
            "Frozen 2.5.7 ledger files are read-only sources and are not modified."
        ),
        "upstream_source_preservation": {
            "preserved": True,
            "upstream_commit": BASE_COMMIT,
            "upstream_manifest_sha256": bundle["manifest_sha256"],
            "source_files": bundle["source_infos"],
            "upstream_files_modified_or_rewritten": False,
        },
        "input_integrity_guard": {
            "source_is_frozen_m57_position_ledger": True,
            "central_coverage_used_as_source": False,
            "ledger_guard": aggregation["ledger_guard"],
            "pair_metadata_guard": {
                "pair_count": len(EXPECTED_PAIR_IDS),
                "expected_position_counts": EXPECTED_PAIR_COUNTS,
                "total_positions": EXPECTED_TOTAL_POSITIONS,
                "gate_pass_expected": EXPECTED_GATE_PASS,
                "label_match_expected": EXPECTED_LABEL_MATCH,
                "joint_success_expected": EXPECTED_JOINT_SUCCESS,
                "missing_rows": 0,
                "duplicates": 0,
                "unclassified_values": 0,
                "denominator_consistent": True,
            },
            "allowed_position_call_categories": list(POSITION_CATEGORIES),
            "known_but_unrepresented_categories_blocked": [
                "NONCONTACT_CANDIDATE_CHAIN"
            ],
        },
        "headline": {
            "pair_count": 8,
            "total_positions": totals["total_positions"],
            "named_positions_all_categories": totals[
                "named_positions_all_categories"
            ],
            "legacy_named_positions_without_weak": totals[
                "legacy_named_positions_without_weak"
            ],
            "unrepresented_positions": 0,
            "unclassified_new_value_positions": 0,
            "gate_pass_count": totals["gate_pass_count"],
            "gate_pass_denominator": 8,
            "label_match_count": totals["label_match_count"],
            "label_match_denominator": 8,
            "gate_pass_and_label_match_count": totals[
                "gate_pass_and_label_match_count"
            ],
            "gate_pass_and_label_match_denominator": 8,
            "failed_gate_pair_ids": totals["failed_gate_pair_ids"],
            "label_mismatch_pair_ids": totals["label_mismatch_pair_ids"],
            "category_counts": totals["category_counts"],
        },
        "dedicated_weak_column": aggregation["dedicated_column_checks"],
        "baseline_preservation": {
            "m56_gate_pass": "6/8 preserved",
            "m56_label_match": "4/8 preserved",
            "m56_joint_success": "4/8 preserved",
            "m56_failed_gate_pair_ids": list(EXPECTED_GATE_FAILED_PAIR_IDS),
            "m56_label_mismatch_pair_ids": list(EXPECTED_LABEL_MISMATCH_PAIR_IDS),
            "m56_pair_verdicts_changed": False,
            "m56_frozen_ledger_preserved": True,
            "old_denominators_replaced": False,
        },
        "per_pair_coverage": list(aggregation["pair_rows"]),
        "integrity_checks": {
            "every_pair_named_count_equals_total": True,
            "sum_pair_totals_equals_88": True,
            "m56_a03_subtotals": "20 DOMAIN_ALIGNED_NO_POCKET_OVERLAP + "
            "12 PARTIAL_DOMAIN_POCKET_OVERLAP + 18 WEAK_DOMAIN_NO_POCKET_SUPPORT = 50",
            "m56_a03_total": 50,
            "global_total": 88,
            "pair_total_formula": (
                "SUPPORTED_DOMAIN_POCKET_OVERLAP + PARTIAL_DOMAIN_POCKET_OVERLAP + "
                "DOMAIN_ALIGNED_NO_POCKET_OVERLAP + INDETERMINATE_WEAK_DOMAIN_POCKET + "
                "WEAK_DOMAIN_NO_POCKET_SUPPORT + NO_DOMAIN_HIT"
            ),
        },
    }


def _render_report(
    summary: Mapping[str, Any],
    crosscheck: Mapping[str, Any],
    coverage_rows: Sequence[Mapping[str, Any]],
) -> str:
    lines: list[str] = []
    lines.append("# Stage 2.5.8 W2 · P0-1 원장 동적 재집계 및 A03 전용 열 보완")
    lines.append("")
    lines.append(
        f"- 기준 커밋: `{BASE_COMMIT}` (Stage 2.5.7 동결 제출)"
    )
    lines.append("\n".join([
        "",
        "## 1. 보존 범위와 방법",
        f"- Stage 2.5.7 원장을 수정하지 않고 읽기 전용 입력으로 사용했다: "
        f"`{UPSTREAM_POSITION_LEDGER}` (88행), `{UPSTREAM_PAIR_RESULTS}` (8행).",
        f"- 원장 SHA-256: `{summary['upstream_source_preservation']['source_files'][UPSTREAM_POSITION_LEDGER]['sha256']}`",
        f"- 쌍 결과 SHA-256: `{summary['upstream_source_preservation']['source_files'][UPSTREAM_PAIR_RESULTS]['sha256']}`",
        "- 개선된 코드는 88개 위치 원장 행에서 쌍별·전역 소계를 매번 동적으로 계산한다. "
        "중앙 `coverage.csv`는 계산 입력으로 사용하지 않고 교차검증에만 사용했다.",
    ]))
    lines.append("")
    lines.append("## 2. 쌍별 동적 재집계")
    lines.append("")
    header = (
        "| pair_id | total | SUPPORTED | PARTIAL | ALIGNED_NO_POCKET | "
        "INDETERMINATE | WEAK | NO_DOMAIN_HIT | named | unrepresented | "
        "gate | label_match | joint |"
    )
    lines.append(header)
    lines.append(
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|"
    )
    for row in coverage_rows:
        lines.append(
            f"| {row['pair_id']} | {row['total_positions']} | "
            f"{row['SUPPORTED_DOMAIN_POCKET_OVERLAP']} | "
            f"{row['PARTIAL_DOMAIN_POCKET_OVERLAP']} | "
            f"{row['DOMAIN_ALIGNED_NO_POCKET_OVERLAP']} | "
            f"{row['INDETERMINATE_WEAK_DOMAIN_POCKET']} | "
            f"{row['WEAK_DOMAIN_NO_POCKET_SUPPORT']} | "
            f"{row['NO_DOMAIN_HIT']} | {row['named_positions_all_categories']} | "
            f"{row['unrepresented_positions']} | {row['gate_pass']} | "
            f"{row['label_match']} | {row['gate_pass_and_label_match']} |"
        )
    totals = summary["headline"]
    lines.append("")
    lines.append(
        f"- 전용 열 `WEAK_DOMAIN_NO_POCKET_SUPPORT` 추가: M56_A03 "
        f"20 + 12 + 18 = 50, 전체 WEAK={summary['dedicated_weak_column']['global_WEAK_DOMAIN_NO_POCKET_SUPPORT']}건."
    )
    lines.append(
        f"- 전체 범주 합계: {totals['named_positions_all_categories']}/"
        f"{totals['total_positions']} (누락 0, 중복 0, 신규 미분류 0, 분모 불일치 0)."
    )
    lines.append(
        f"- 기존 규칙 보존: gate pass {totals['gate_pass_count']}/8, "
        f"label match {totals['label_match_count']}/8, "
        f"동시 만족 {totals['gate_pass_and_label_match_count']}/8."
    )
    lines.append(
        f"- 실패 쌍: gate `{', '.join(totals['failed_gate_pair_ids'])}`; "
        f"label mismatch `{', '.join(totals['label_mismatch_pair_ids'])}`."
    )
    lines.append("")
    lines.append("## 3. Fail-closed 무결성 가드")
    lines.append(
        "- 누락 행/쌍, 중복 `pair_position_id`·사이트 조합, "
        "미분류 신규 호출값, 알려졌지만 미표현된 호출값, "
        "쌍별·전역 분모 불일치, pair gate와 원장 gate 불일치를 `CoverageAggregationError`로 차단한다."
    )
    lines.append(
        "- 기존 2.5.7 판정·기대 라벨·규칙 ID·기준값은 변경하지 않았으며, "
        "A03 32/50 집계 누락만 전용 열로 복원했다."
    )
    lines.append("")
    lines.append("## 4. 중앙 coverage.csv 교차검증")
    lines.append(
        f"- 논리 출처: `{CENTRAL_SOURCE_LOGICAL_NAME}`, SHA-256 `{crosscheck['source_sha256']}`; "
        "계산 입력으로 사용하지 않음 (`used_as_aggregation_source=false`)."
    )
    if crosscheck.get("all_match"):
        lines.append(
            "- 중앙 8쌍의 전체·범주·gate·match·복원된 WEAK 수가 본 동적 재집계와 모두 일치했다."
        )
    else:
        lines.append(
            f"- 중앙 교차검증 불일치: `{crosscheck.get('differences')}` "
            "(교차검증은 원장 재집계를 대체하지 않음)."
        )
    lines.append("")
    lines.append("## 5. 범위와 미해결")
    lines.append(
        "- 이 산출물은 원장 보존·재집계 정합성 보완이며, 규칙 재판정·구조 좌표 재계산·"
        "A02/N01 기대 라벨 변경을 수행하지 않는다. M56의 기존 과학적 결론과 미해결 쟁점을 그대로 보존한다."
    )
    lines.append(
        "- 중앙 수용은 별도이며, 공식 K=101 및 G4·G6·R4.1 차단 상태는 변경하지 않는다."
    )
    lines.append("")
    lines.append("## 6. 재현 명령")
    lines.append("```bash")
    lines.append(
        "python3 benchmarks/docking_search_v2/"
        "step11_stage2_5_8_w2_p0_1_coverage_aggregation.py audit"
    )
    lines.append(
        "python3 benchmarks/docking_search_v2/"
        "step11_stage2_5_8_w2_p0_1_coverage_aggregation.py verify"
    )
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def _json_text(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _build_manifest(
    output_dir: Path,
    bundle: Mapping[str, Any],
    crosscheck: Mapping[str, Any],
) -> dict[str, Any]:
    entries = []
    for name in OUTPUT_FILES:
        path = output_dir / name
        payload = path.read_bytes()
        entries.append(
            {
                "path": name,
                "bytes": len(payload),
                "sha256": sha256_bytes(payload),
            }
        )
    return {
        "schema_id": MANIFEST_SCHEMA_ID,
        "task_id": TASK_ID,
        "base_commit": BASE_COMMIT,
        "upstream_manifest_sha256": bundle["manifest_sha256"],
        "upstream_source_sha256": {
            name: info["sha256"]
            for name, info in bundle["source_infos"].items()
        },
        "central_crosscheck_source_sha256": crosscheck["source_sha256"],
        "file_count": len(entries),
        "files": entries,
        "self_hash_excluded_note": "manifest does not include its own hash",
    }


def _load_central_coverage(
    central_coverage: Path | None,
) -> tuple[str, list[dict[str, str]] | None]:
    if central_coverage is None or not Path(central_coverage).is_file():
        return "CENTRAL_COVERAGE_NOT_AVAILABLE_LOCAL", None
    path = Path(central_coverage)
    payload = path.read_bytes()
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return sha256_bytes(payload), rows


def build_artifacts(
    upstream_dir: Path = UPSTREAM_DIR,
    central_coverage: Path | None = DEFAULT_CENTRAL_COVERAGE,
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    list[dict[str, Any]],
    dict[str, str],
]:
    bundle = load_upstream_bundle(upstream_dir)
    aggregation = aggregate_position_ledger(
        bundle["pair_rows"], bundle["ledger_rows"]
    )
    central_sha, central_rows = _load_central_coverage(central_coverage)
    if central_rows is None:
        crosscheck = {
            "schema_id": (
                "betelgeuze.step11_stage2_5_8_w2_p0_1_central_crosscheck/1.0.0"
            ),
            "source_logical_name": CENTRAL_SOURCE_LOGICAL_NAME,
            "source_sha256": central_sha,
            "used_as_aggregation_source": False,
            "status": "CENTRAL_COVERAGE_NOT_AVAILABLE_LOCAL",
            "all_match": None,
            "differences": [],
            "pair_comparisons": [],
        }
    else:
        crosscheck = crosscheck_central_coverage(
            aggregation["pair_rows"], central_rows, central_sha256=central_sha
        )
        crosscheck["status"] = (
            "CROSSCHECK_MATCH"
            if crosscheck["all_match"]
            else "CROSSCHECK_MISMATCH"
        )
    return _assemble_artifacts(bundle, aggregation, crosscheck)


def _assemble_artifacts(
    bundle: Mapping[str, Any],
    aggregation: Mapping[str, Any],
    crosscheck: Mapping[str, Any],
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    list[dict[str, Any]],
    dict[str, str],
]:
    summary = _summary_payload(bundle, aggregation)
    summary["central_coverage_crosscheck"] = {
        "source_logical_name": crosscheck["source_logical_name"],
        "source_sha256": crosscheck["source_sha256"],
        "used_as_aggregation_source": False,
        "all_match": crosscheck.get("all_match"),
        "status": crosscheck.get("status"),
        "crosscheck_file": CROSSCHECK_JSON,
    }
    report = _render_report(summary, crosscheck, aggregation["pair_rows"])
    contents = {
        COVERAGE_TSV: _coverage_tsv_text(aggregation["pair_rows"]),
        SUMMARY_JSON: _json_text(summary),
        CROSSCHECK_JSON: _json_text(crosscheck),
        REPORT_MD: report,
    }
    return summary, crosscheck, aggregation["pair_rows"], contents


def _validate_committed_crosscheck_fallback(payload: Mapping[str, Any]) -> None:
    """Validate a committed cross-check when the central file is unavailable locally."""
    if payload.get("used_as_aggregation_source") is not False:
        raise CoverageAggregationError(
            "central crosscheck must not be an aggregation source"
        )
    status = payload.get("status")
    if status == "CENTRAL_COVERAGE_NOT_AVAILABLE_LOCAL":
        if payload.get("all_match") is not None:
            raise CoverageAggregationError("unavailable crosscheck must not claim match")
        return
    if payload.get("all_match") is not True:
        raise CoverageAggregationError("committed central crosscheck is not all_match=true")
    comparisons = payload.get("pair_comparisons")
    if not isinstance(comparisons, list) or len(comparisons) != len(EXPECTED_PAIR_IDS):
        raise CoverageAggregationError("committed central crosscheck pair count mismatch")
    if payload.get("differences") != []:
        raise CoverageAggregationError("committed central crosscheck has differences")
    if not all(item.get("match") is True for item in comparisons):
        raise CoverageAggregationError("committed central crosscheck pair mismatch")


def write_artifacts(
    output_dir: Path = EVIDENCE_DIR,
    upstream_dir: Path = UPSTREAM_DIR,
    central_coverage: Path | None = DEFAULT_CENTRAL_COVERAGE,
) -> dict[str, Any]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    bundle = load_upstream_bundle(upstream_dir)
    summary, crosscheck, _rows, contents = build_artifacts(
        upstream_dir=upstream_dir, central_coverage=central_coverage
    )
    for name, text in contents.items():
        (output_dir / name).write_text(text, encoding="utf-8")
    manifest = _build_manifest(output_dir, bundle, crosscheck)
    (output_dir / MANIFEST_JSON).write_text(_json_text(manifest), encoding="utf-8")
    return {
        "status": "AUDIT_WRITTEN",
        "output_dir": str(output_dir),
        "files": list(OUTPUT_FILES) + [MANIFEST_JSON],
        "headline": summary["headline"],
        "central_crosscheck": summary["central_coverage_crosscheck"],
        "manifest_sha256": sha256_file(output_dir / MANIFEST_JSON),
    }


def verify_artifacts(
    evidence_dir: Path = EVIDENCE_DIR,
    upstream_dir: Path = UPSTREAM_DIR,
    central_coverage: Path | None = DEFAULT_CENTRAL_COVERAGE,
) -> dict[str, Any]:
    evidence_dir = Path(evidence_dir)
    manifest_path = evidence_dir / MANIFEST_JSON
    if not manifest_path.is_file():
        raise CoverageAggregationError(f"manifest missing: {manifest_path}")
    manifest = _read_json(manifest_path)
    files = manifest.get("files")
    if not isinstance(files, list):
        raise CoverageAggregationError("manifest files list missing")
    manifest_map = {}
    for entry in files:
        if not isinstance(entry, dict) or "path" not in entry:
            raise CoverageAggregationError("manifest invalid file entry")
        name = str(entry["path"])
        if name in manifest_map:
            raise CoverageAggregationError(f"manifest duplicate file: {name}")
        path = evidence_dir / name
        if not path.is_file():
            raise CoverageAggregationError(f"manifest file missing: {name}")
        payload = path.read_bytes()
        if len(payload) != int(entry.get("bytes", -1)):
            raise CoverageAggregationError(f"manifest byte mismatch: {name}")
        if sha256_bytes(payload) != str(entry.get("sha256")):
            raise CoverageAggregationError(f"manifest sha mismatch: {name}")
        manifest_map[name] = entry
    if set(manifest_map) != set(OUTPUT_FILES):
        raise CoverageAggregationError(
            f"manifest file set mismatch: {sorted(manifest_map)}"
        )
    bundle = load_upstream_bundle(upstream_dir)
    aggregation = aggregate_position_ledger(
        bundle["pair_rows"], bundle["ledger_rows"]
    )
    central_sha, central_rows = _load_central_coverage(central_coverage)
    if central_rows is not None:
        crosscheck = crosscheck_central_coverage(
            aggregation["pair_rows"], central_rows, central_sha256=central_sha
        )
        crosscheck["status"] = (
            "CROSSCHECK_MATCH"
            if crosscheck["all_match"]
            else "CROSSCHECK_MISMATCH"
        )
    else:
        committed_crosscheck_path = evidence_dir / CROSSCHECK_JSON
        if not committed_crosscheck_path.is_file():
            raise CoverageAggregationError("committed central crosscheck missing")
        crosscheck = _read_json(committed_crosscheck_path)
        _validate_committed_crosscheck_fallback(crosscheck)
    summary, crosscheck, _rows, contents = _assemble_artifacts(
        bundle, aggregation, crosscheck
    )
    for name, expected_text in contents.items():
        actual_path = evidence_dir / name
        if actual_path.read_text(encoding="utf-8") != expected_text:
            raise CoverageAggregationError(
                f"committed evidence differs from deterministic recomputation: {name}"
            )
    if manifest.get("base_commit") != BASE_COMMIT:
        raise CoverageAggregationError("manifest base_commit mismatch")
    if manifest.get("upstream_manifest_sha256") != bundle["manifest_sha256"]:
        raise CoverageAggregationError("manifest upstream hash mismatch")
    return {
        "status": "VERIFIED_EVIDENCE_AND_REAGGREGATION",
        "files_verified": len(manifest_map),
        "pair_count": len(summary["per_pair_coverage"]),
        "position_count": summary["headline"]["total_positions"],
        "m56_a03_weak_count": summary["dedicated_weak_column"]["m56_a03"][
            "WEAK_DOMAIN_NO_POCKET_SUPPORT"
        ],
        "gate_pass": summary["headline"]["gate_pass_count"],
        "label_match": summary["headline"]["label_match_count"],
        "joint_success": summary["headline"]["gate_pass_and_label_match_count"],
        "central_crosscheck_local_available": (
            central_coverage is not None and Path(central_coverage).is_file()
        ),
        "manifest_sha256": sha256_file(manifest_path),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    audit_parser = sub.add_parser("audit")
    audit_parser.add_argument("--output-dir", type=Path, default=EVIDENCE_DIR)
    audit_parser.add_argument("--upstream-dir", type=Path, default=UPSTREAM_DIR)
    audit_parser.add_argument(
        "--central-coverage", type=Path, default=DEFAULT_CENTRAL_COVERAGE
    )
    verify_parser = sub.add_parser("verify")
    verify_parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE_DIR)
    verify_parser.add_argument("--upstream-dir", type=Path, default=UPSTREAM_DIR)
    verify_parser.add_argument(
        "--central-coverage", type=Path, default=DEFAULT_CENTRAL_COVERAGE
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "audit":
            result = write_artifacts(
                args.output_dir, args.upstream_dir, args.central_coverage
            )
        else:
            result = verify_artifacts(
                args.evidence_dir, args.upstream_dir, args.central_coverage
            )
    except (CoverageAggregationError, OSError, ValueError, KeyError) as exc:
        print(json.dumps({"status": "BLOCKED", "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
