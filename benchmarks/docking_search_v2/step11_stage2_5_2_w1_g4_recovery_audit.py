#!/usr/bin/env python3
"""Stage 2.5.2 W1: G4 affinity recovery audit, P1 ledger, and entry conditions.

This worker-owned script is pure Python standard library. It uses previously
acquired public caches read-only and writes only compact evidence under
benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/. It never trains,
seals, docks, runs model inference, or promotes a candidate pool.
"""

from __future__ import annotations

import argparse
import collections
import csv
import gzip
import importlib.util
import json
import math
import re
import statistics
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO = Path("/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1")
EVIDENCE_DIR = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1"
WORK_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w1")
BINDINGDB = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full")
S25_CACHE = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w1")
S251_CACHE = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w1")
TRAIN_MANIFEST = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/"
    "scratch/step4_r3/train_r3_manifest.json"
)
CANONICAL_CASES = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/"
    "canonical_r35_rr7_cases.json"
)
SCOPE_SETS = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/analysis/"
    "part_b_g4_scope_sets.json"
)
LOCKED_V1 = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")
CONTRACT = (
    REPO / "benchmarks/docking_search_v2/evidence/step11_stage1_g4_g6_contract.json"
)
BASELINE_EVIDENCE = (
    REPO
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/"
    "step11_stage2_5_w1_g4_affinity_audit.json"
)
CHEMBL_EVIDENCE = (
    REPO
    / "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/"
    "step11_stage2_5_1_w1_chembl_g4_audit.json"
)
CHEMBL_FULL_RECORDS = (
    S251_CACHE / "audit/chembl_strict_3d_full_records.json"
)
CHEMBL_DEDUP_LEAKAGE = S251_CACHE / "audit/chembl_dedup_and_leakage_full.json"
CHEMBL_ACTIVITIES = S251_CACHE / "chembl/ph_assay_activities.json"
S25_SCRIPT = (
    REPO
    / "benchmarks/docking_search_v2/step11_stage2_5_w1_g4_affinity_audit.py"
)

EXPECTED_SOURCE_SHA256 = {
    "bindingdb_archive": "35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c",
    "direct_ccby_rows.jsonl": "7ee346214e4509d3fb0e4f6532cfa81561c54163b34b2eb112af60a6537386ae",
    "target_sequences_full_ccby.json": "cdf3f31b4543a762272ab840b939a2585b5c1a9e30f4af3bbbbb5fb3f9c38110",
    "chembl_strict_3d_full_records.json": "11c6b12e2d3b9453c40912302f7552684efd04d8de61b2b699f440776977a8c8",
    "probe_strict_all_records.json.gz": "0cfbf65888719e045162512b6e16d1d395703d83bf5b8bf533256c122bdec4dc",
    "train_r3_manifest.json": "e746a783d1057752640fb6170bc0355f19bf23495dc55c9a41cd83ff2b301219",
    "canonical_r35_rr7_cases.json": "3aacd27129819ea58f6c0634223ef0e193b8b7964da38d7be1cf3996402fc4f7",
    "part_b_g4_scope_sets.json": "56518e823b975c0fbad6cb5de73f7aa4a436829f5295c7da8c57aac29658dd3a",
}
SOURCE_PATHS = {
    "bindingdb_archive": BINDINGDB / "BindingDB_All_202612_tsv.zip",
    "direct_ccby_rows.jsonl": BINDINGDB / "direct_ccby_rows.jsonl",
    "target_sequences_full_ccby.json": BINDINGDB / "target_sequences_full_ccby.json",
    "chembl_strict_3d_full_records.json": CHEMBL_FULL_RECORDS,
    "probe_strict_all_records.json.gz": WORK_ROOT / "audit/probe_strict_all_records.json.gz",
    "train_r3_manifest.json": TRAIN_MANIFEST,
    "canonical_r35_rr7_cases.json": CANONICAL_CASES,
    "part_b_g4_scope_sets.json": SCOPE_SETS,
}


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def normalize_pdb_id(value: Any) -> str:
    text = str(value or "").strip().upper()
    return text if re.fullmatch(r"[0-9][A-Z0-9]{3}", text) else ""


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def write_csv(path: Path, fieldnames: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(fieldnames))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


# ---------------------------------------------------------------------------
# Source fidelity
# ---------------------------------------------------------------------------


def verify_source_hashes(
    expected: Mapping[str, str] | None = None,
    paths: Mapping[str, Path] | None = None,
) -> dict[str, Any]:
    """Fail closed if any SHA-256 digest differs from the pinned digest."""
    expected = dict(expected or EXPECTED_SOURCE_SHA256)
    paths = dict(paths or SOURCE_PATHS)
    records: dict[str, Any] = {}
    mismatches: list[dict[str, str]] = []
    for name in sorted(expected):
        path = Path(paths[name])
        if not path.is_file():
            mismatches.append({"name": name, "path": str(path), "reason": "missing"})
            records[name] = {"path": str(path), "exists": False, "sha256": None}
            continue
        actual = sha256_file(path)
        records[name] = {
            "path": str(path),
            "exists": True,
            "bytes": path.stat().st_size,
            "sha256": actual,
            "expected_sha256": expected[name],
            "matches": actual == expected[name],
        }
        if actual != expected[name]:
            mismatches.append(
                {
                    "name": name,
                    "path": str(path),
                    "reason": "sha256_mismatch",
                    "expected": expected[name],
                    "actual": actual,
                }
            )
    return {
        "all_sources_present": all(r.get("exists") for r in records.values()),
        "all_hashes_match": not mismatches,
        "mismatches": mismatches,
        "sources": records,
    }


# ---------------------------------------------------------------------------
# P1: activity-level and comparison-level reason ledger
# ---------------------------------------------------------------------------


def build_p1_reason_ledger(audit: Mapping[str, Any]) -> dict[str, Any]:
    """Reproduce the Stage 2.5.1 P1 counts without conflating units.

    Three denominators are kept separate:
    - unique activity denominator: 406 records/activities
    - activity-level record summary counts (primary summary behavior)
    - comparison/hit-level counts (all evaluated PDB:ligand comparisons)
    """
    records = list(audit.get("records", []))
    stored_record_counts = dict(audit.get("record_reason_counts", {}))
    stored_hit_counts = dict(audit.get("all_hit_reason_counts", {}))

    activity_ids = {int(r["activity_id"]) for r in records}
    valid_activities = {int(r["activity_id"]) for r in records if r.get("strict_3d_valid")}
    invalid_activities = activity_ids - valid_activities

    # Mirrors the existing Stage 2.5.1 record_reason_counts semantics:
    # valid records contribute valid-hit counts; invalid-only records contribute
    # their evaluated hit reasons.
    reproduced_record_counts: collections.Counter[str] = collections.Counter()
    record_reason_activ_units: dict[str, set[int]] = collections.defaultdict(set)
    hit_occ: collections.Counter[str] = collections.Counter()
    hit_act: dict[str, set[int]] = collections.defaultdict(set)
    invalid_summary_occ: collections.Counter[str] = collections.Counter()
    invalid_summary_act: dict[str, set[int]] = collections.defaultdict(set)
    valid_hit_occ: collections.Counter[str] = collections.Counter()
    valid_hit_act: dict[str, set[int]] = collections.defaultdict(set)
    reason_sets_by_activity: dict[int, set[str]] = collections.defaultdict(set)

    for rec in records:
        aid = int(rec["activity_id"])
        valid = bool(rec.get("strict_3d_valid"))
        valid_hits = list(rec.get("strict_3d_valid_hits", []))
        nonvalid_hits = list(rec.get("strict_3d_nonvalid_hits", []))
        if valid:
            for _ in valid_hits:
                valid_hit_occ["valid_strict_3d_ligand_target_contact"] += 1
                valid_hit_act["valid_strict_3d_ligand_target_contact"].add(aid)
                reproduced_record_counts["valid"] += 1
                record_reason_activ_units["valid"].add(aid)
        else:
            summary = dict(rec.get("strict_3d_reason_summary", {}))
            if not summary:
                summary = {"no_valid_ligand_target_3d_contact": 1}
            for reason, count in summary.items():
                invalid_summary_occ[reason] += int(count)
                invalid_summary_act[reason].add(aid)
                reproduced_record_counts[reason] += int(count)
                record_reason_activ_units[reason].add(aid)
        for hit in nonvalid_hits:
            reason = str(hit.get("reason", "unknown"))
            hit_occ[reason] += 1
            hit_act[reason].add(aid)
            reason_sets_by_activity[aid].add(reason)

    comparison_valid = sum(valid_hit_occ.values())
    comparison_nonvalid = sum(hit_occ.values())
    comparison_total = comparison_valid + comparison_nonvalid

    reasons = sorted(
        set(hit_occ)
        | set(invalid_summary_occ)
        | set(stored_record_counts)
        | set(stored_hit_counts)
        | {"valid_strict_3d_ligand_target_contact"}
    )
    rows: list[dict[str, Any]] = []
    for reason in reasons:
        summary_reason = "valid" if reason == "valid_strict_3d_ligand_target_contact" else reason
        rows.append(
            {
                "reason": reason,
                "comparison_nonvalid_occurrences": int(hit_occ.get(reason, 0)),
                "comparison_unique_activities": len(hit_act.get(reason, set())),
                "invalid_activity_summary_occurrences": int(
                    invalid_summary_occ.get(reason, 0)
                ),
                "invalid_activity_summary_unique_activities": len(
                    invalid_summary_act.get(reason, set())
                ),
                "valid_hit_occurrences": int(valid_hit_occ.get(reason, 0)),
                "valid_hit_unique_activities": len(valid_hit_act.get(reason, set())),
                "reproduced_record_reason_count": int(
                    reproduced_record_counts.get(summary_reason, 0)
                ),
                "stored_record_reason_count": int(
                    stored_record_counts.get(summary_reason, 0)
                ),
                "stored_all_hit_reason_count": int(stored_hit_counts.get(reason, 0)),
                "record_level_unique_activities": len(
                    record_reason_activ_units.get(reason, set())
                ),
            }
        )

    multi_dist: collections.Counter[int] = collections.Counter()
    multi_combos: collections.Counter[tuple[str, ...]] = collections.Counter()
    for aid in sorted(activity_ids):
        reasons_for_activity = tuple(sorted(reason_sets_by_activity.get(aid, set())))
        multi_dist[len(reasons_for_activity)] += 1
        if len(reasons_for_activity) > 1:
            multi_combos[reasons_for_activity] += 1

    no_target = "no_target_sequence_match_in_cif"
    no_target_hit_act = hit_act.get(no_target, set())
    no_target_invalid_summary_act = invalid_summary_act.get(no_target, set())
    no_target_valid_record_act = no_target_hit_act - no_target_invalid_summary_act
    p1_reconciliation = {
        "p1_claim_text": "no_target_sequence_match_in_cif 907 occurrences and 129 unique activities",
        "record_summary_occurrences_907": int(invalid_summary_occ.get(no_target, 0)),
        "comparison_hit_occurrences_918": int(hit_occ.get(no_target, 0)),
        "unique_activities_129": len(no_target_hit_act),
        "invalid_only_activity_denominator_119": len(no_target_invalid_summary_act),
        "valid_record_activity_overlap_10": len(no_target_valid_record_act),
        "valid_record_no_target_hit_occurrences_11": int(
            hit_occ.get(no_target, 0) - invalid_summary_occ.get(no_target, 0)
        ),
        "reconciliation_ok": (
            int(stored_record_counts.get(no_target, 0)) == 907
            and int(stored_hit_counts.get(no_target, 0)) == 918
            and len(no_target_hit_act) == 129
            and len(no_target_invalid_summary_act) == 119
            and len(no_target_valid_record_act) == 10
            and int(hit_occ.get(no_target, 0) - invalid_summary_occ.get(no_target, 0))
            == 11
        ),
        "explanation": (
            "907 is the invalid-activity record_summary occurrence count; 918 is the "
            "comparison/hit-level occurrence count across all PDB evaluations; 129 is "
            "the unique-activity denominator across all records; 119 is the unique-"
            "activity denominator restricted to invalid records; 10 valid activities "
            "also carry 11 no_target non-valid comparisons."
        ),
    }
    return {
        "denominators": {
            "unique_activities_total": len(activity_ids),
            "valid_activities": len(valid_activities),
            "invalid_activities": len(invalid_activities),
            "invalid_only_activity_summary_occurrences_total": int(
                sum(invalid_summary_occ.values())
            ),
            "comparison_hits_total": comparison_total,
            "comparison_valid_hits": comparison_valid,
            "comparison_nonvalid_hits": comparison_nonvalid,
            "stored_record_reason_counts": stored_record_counts,
            "reproduced_record_reason_counts": dict(
                sorted(reproduced_record_counts.items())
            ),
            "stored_all_hit_reason_counts": stored_hit_counts,
            "reproduced_all_hit_reason_counts": {
                **dict(sorted(hit_occ.items())),
                "valid_strict_3d_ligand_target_contact": comparison_valid,
            },
        },
        "rows": rows,
        "multi_reason_activity_distribution": {
            str(k): v for k, v in sorted(multi_dist.items())
        },
        "multi_reason_combinations": [
            {"reasons": list(k), "activity_count": v}
            for k, v in multi_combos.most_common()
        ],
        "p1_reconciliation": p1_reconciliation,
        "counts_match_stored_record_counts": (
            dict(sorted(reproduced_record_counts.items())) == stored_record_counts
        ),
        "counts_match_stored_hit_counts": (
            {**dict(sorted(hit_occ.items())), "valid_strict_3d_ligand_target_contact": comparison_valid}
            == stored_hit_counts
        ),
    }


# ---------------------------------------------------------------------------
# ChEMBL funnel (license-ineligible source)
# ---------------------------------------------------------------------------


def verify_chembl_license(contract: Mapping[str, Any]) -> dict[str, Any]:
    allowed = contract.get("license_whitelist", {}).get("allowed", {})
    raw_license_path = S251_CACHE / "chembl/LICENSE"
    license_text = raw_license_path.read_text(encoding="utf-8") if raw_license_path.is_file() else ""
    rejected = str(
        contract.get("license_whitelist", {}).get("rejected", {}).get("ChEMBL", "")
    )
    is_whitelisted = "ChEMBL" in allowed
    is_rejected = bool(rejected)
    return {
        "source": "ChEMBL",
        "cache_license_text_excerpt": license_text.strip()[:300],
        "contract_rejected_entry": rejected,
        "whitelisted_for_g4": is_whitelisted,
        "license_eligible": bool(is_whitelisted and not is_rejected),
        "reason": (
            "ChEMBL is explicitly rejected by the frozen G4 contract (CC BY-SA 3.0); "
            "its audit is informational only and cannot be promoted."
            if not is_whitelisted
            else "whitelisted"
        ),
    }


def build_chembl_funnel(
    dedup_leakage: Mapping[str, Any], lit_scan: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    dedup = dedup_leakage.get("dedup", {})
    leakage = dedup_leakage.get("leakage", {})
    flag_counts = dict(leakage.get("flag_counts", {}))
    lit_scan = dict(lit_scan or {})
    if lit_scan:
        flag_counts.pop("lit_pcba_ligand_scan_not_executed_for_new_chembl_ligand", None)
        flag_counts["lit_pcba_ligand_exact_canonical_smiles_overlap"] = int(
            lit_scan.get("exact_canonical_smiles_hit_count", 0)
        )
        flag_counts["lit_pcba_ligand_tanimoto_ge_0.85"] = int(
            lit_scan.get("tanimoto_ge_0.85_hit_count", 0)
        )
    return {
        "raw_activities": 2064,
        "raw_assays": 48,
        "accepted_strict_kd_nm_equality": 406,
        "accepted_ki": 0,
        "accepted_ic50_substitution": 0,
        "strict_3d_valid_records": 37,
        "strict_3d_valid_pdbs": 18,
        "strict_3d_valid_ligand_inchikeys": 18,
        "dedup_input_records": int(dedup.get("input_records", 0)),
        "dedup_unique_groups": int(dedup.get("unique_groups", 0)),
        "dedup_kept_groups": int(dedup.get("kept_groups", 0)),
        "dedup_conflict_groups": int(dedup.get("conflict_groups", 0)),
        "leakage_clean_group_count": int(leakage.get("clean_group_count", 0)),
        "leakage_flag_counts": flag_counts,
        "lit_pcba_scan_completed": bool(lit_scan),
        "lit_pcba_scan_result": {
            "candidate_unique_ligand_count": int(
                lit_scan.get("candidate_unique_ligand_count", 0)
            ),
            "lit_targets_scanned": len(lit_scan.get("lit_targets_scanned", [])),
            "lit_files_scanned": int(lit_scan.get("lit_files_scanned", 0)),
            "lit_ligands_scanned": int(lit_scan.get("lit_ligands_scanned", 0)),
            "exact_canonical_smiles_hit_count": int(
                lit_scan.get("exact_canonical_smiles_hit_count", 0)
            ),
            "tanimoto_ge_0.85_hit_count": int(
                lit_scan.get("tanimoto_ge_0.85_hit_count", 0)
            ),
            "max_tanimoto": lit_scan.get("max_tanimoto"),
        },
        "license_eligible_new_groups": 0,
    }


# ---------------------------------------------------------------------------
# BindingDB-direct no-PDB recovery + RCSB PDB CC0 strict 3D
# ---------------------------------------------------------------------------


def dedup_affinity_records(
    records: Sequence[Mapping[str, Any]], *, std_threshold: float = 0.5
) -> dict[str, Any]:
    grouped: dict[tuple[str, str, str], list[Mapping[str, Any]]] = collections.defaultdict(list)
    for rec in records:
        if rec.get("assay_type") not in {"Kd", "Ki"}:
            raise ValueError("assay_type must be Kd or Ki")
        value = float(rec["value_nm"])
        if value <= 0:
            raise ValueError("non-positive affinity value")
        key = (str(rec["target_seq_sha256"]), str(rec["ligand_inchikey"]), str(rec["assay_type"]))
        grouped[key].append(rec)
    kept: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for key in sorted(grouped):
        recs = grouped[key]
        logs = [math.log10(float(r["value_nm"])) for r in recs]
        sd = float(statistics.pstdev(logs)) if len(logs) > 1 else 0.0
        item: dict[str, Any] = {
            "target_seq_sha256": key[0],
            "ligand_inchikey": key[1],
            "assay_type": key[2],
            "record_ids": sorted(str(r["record_id"]) for r in recs),
            "n_records": len(recs),
            "value_nms": [float(r["value_nm"]) for r in recs],
            "log10_nM_std": sd,
            "std_threshold": std_threshold,
        }
        if len(recs) > 1 and sd > std_threshold:
            item["status"] = "conflict_dropped"
            conflicts.append(item)
        else:
            median_log = float(statistics.median(logs))
            item.update(
                {
                    "status": "kept",
                    "median_log10_nM": median_log,
                    "median_nM": 10.0 ** median_log,
                }
            )
            kept.append(item)
    return {
        "input_records": len(records),
        "unique_groups": len(grouped),
        "kept_groups": len(kept),
        "conflict_groups": len(conflicts),
        "std_threshold": std_threshold,
        "kept": kept,
        "conflicts": conflicts,
    }


def composite_sequence_sha(sequences: Iterable[str]) -> str:
    uniq = sorted({re.sub(r"\s+", "", str(s)).upper() for s in sequences if str(s).strip()})
    return sha256_text("\n".join(uniq))


def rebuild_recovered_groups(
    rows_payload: Mapping[str, Any],
    strict_records: Sequence[Mapping[str, Any]],
    sequences: Mapping[str, str],
    descriptor_by_ik: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Independently rebuild the recovered BindingDB-direct group layer.

    Only strict-3D-valid RCSB PDB contact hits support a row. Every assay
    endpoint on a supported row is emitted, then deduplicated under the frozen
    G4 key ``(target_seq_sha256, ligand_inchikey, assay_type)``.
    """
    rows = {int(r["row_number"]): r for r in rows_payload.get("rows", [])}
    descriptor_by_ik = descriptor_by_ik or {}
    hits_by_row: dict[int, list[Mapping[str, Any]]] = collections.defaultdict(list)
    for rec in strict_records:
        if not rec.get("strict_3d_valid"):
            continue
        row_num = int(str(rec["record_id"]).split(":")[1])
        if row_num not in rows:
            raise ValueError(f"strict record references unknown row {row_num}")
        hits_by_row[row_num].append(rec)

    endpoints: list[dict[str, Any]] = []
    for row_num in sorted(hits_by_row):
        row = rows[row_num]
        target_hashes = list(row.get("target_sequence_hashes", []))
        target_sha = composite_sequence_sha(
            sequences[h] for h in target_hashes if h in sequences
        )
        desc = descriptor_by_ik.get(str(row.get("rdkit_inchikey")), {})
        for assay_type, value in row.get("assay_values", []):
            endpoints.append(
                {
                    "record_id": f"BDB:{row_num}:{assay_type}",
                    "row_number": row_num,
                    "target_seq_sha256": target_sha,
                    "target_sequence_hashes": target_hashes,
                    "ligand_inchikey": str(row.get("rdkit_inchikey", "")),
                    "ligand_provided_inchikey": str(row.get("ligand_provided_inchikey", "")),
                    "ligand_canonical_smiles": str(row.get("rdkit_canonical_smiles", "")),
                    "ligand_formula": str(desc.get("ligand_formula", "")),
                    "ligand_morgan_ecfp4_hex": str(desc.get("ligand_morgan_ecfp4_hex", "")),
                    "assay_type": str(assay_type),
                    "value_nm": float(value),
                    "tier_conditions": str(row.get("tier_conditions", "")),
                    "pdb_ids": list(row.get("pdb_ids", [])),
                    "reactant_set_id": str(row.get("reactant_set_id", "")),
                    "doi": str(row.get("doi", "")),
                    "pmid": str(row.get("pmid", "")),
                }
            )
    dedup = dedup_affinity_records(endpoints, std_threshold=0.5)
    verified_pdbs_by_row = {
        row_num: sorted({str(h["pdb_id"]).upper() for rec in recs for h in rec.get("strict_3d_valid_hits", [])})
        for row_num, recs in hits_by_row.items()
    }
    endpoints_by_id = {e["record_id"]: e for e in endpoints}
    groups: list[dict[str, Any]] = []
    for kept in dedup["kept"]:
        recs = [endpoints_by_id[rid] for rid in kept["record_ids"]]
        key = (
            kept["target_seq_sha256"],
            kept["ligand_inchikey"],
            kept["assay_type"],
        )
        gid = "G4GROUP:" + sha256_text("|".join(key))[:20]
        rep = recs[0]
        pdbs = sorted(
            {
                p
                for rec in recs
                for p in verified_pdbs_by_row.get(int(rec["row_number"]), [])
            }
        )
        groups.append(
            {
                **kept,
                "group_id": gid,
                "target_sequence_hashes": sorted(
                    {h for rec in recs for h in rec["target_sequence_hashes"]}
                ),
                "ligand_canonical_smiles": rep["ligand_canonical_smiles"],
                "ligand_formula": rep["ligand_formula"],
                "ligand_morgan_ecfp4_hex": rep["ligand_morgan_ecfp4_hex"],
                "verified_pdb_ids": pdbs,
                "tier_conditions": "Tier-A_Strict",
                "dois": sorted({rec["doi"] for rec in recs if rec["doi"]}),
                "pmids": sorted({rec["pmid"] for rec in recs if rec["pmid"]}),
                "reactant_set_ids": sorted(
                    {rec["reactant_set_id"] for rec in recs if rec["reactant_set_id"]}
                ),
            }
        )
    dedup["groups"] = sorted(groups, key=lambda g: g["group_id"])
    return {
        "dedup": dedup,
        "rows_with_valid_hit": len(hits_by_row),
        "endpoint_count": len(endpoints),
        "endpoints": endpoints,
        "hits_by_row": dict(hits_by_row),
    }


def summarize_recovered_universe(
    rows_payload: Mapping[str, Any],
    candidate_matches: Mapping[str, Any],
    strict_records: Sequence[Mapping[str, Any]],
    strict_summary: Mapping[str, Any],
    baseline_evidence: Mapping[str, Any],
    leakage_probe: Mapping[str, Any],
    groups_result: Mapping[str, Any],
) -> dict[str, Any]:
    rows = list(rows_payload.get("rows", []))
    candidate_summary = dict(candidate_matches.get("summary", {}))
    strict_summary_data = dict(strict_summary.get("summary", {}))
    with_pdb = sum(1 for r in rows if r.get("pdb_ids"))
    without_pdb = len(rows) - with_pdb
    assay_counts = collections.Counter(a for r in rows for a, _ in r.get("assay_values", []))
    valid_records = [r for r in strict_records if r.get("strict_3d_valid")]
    invalid_records = [r for r in strict_records if not r.get("strict_3d_valid")]
    valid_rows = {int(str(r["record_id"]).split(":")[1]) for r in valid_records}
    valid_pdbs = sorted(
        {str(h["pdb_id"]).upper() for r in valid_records for h in r.get("strict_3d_valid_hits", [])}
    )
    valid_iks = sorted({str(r["ligand_inchikey"]) for r in valid_records})
    valid_hits = sum(len(r.get("strict_3d_valid_hits", [])) for r in valid_records)
    invalid_reasons: collections.Counter[str] = collections.Counter()
    for rec in invalid_records:
        for reason, count in rec.get("strict_3d_reason_summary", {}).items():
            invalid_reasons[reason] += int(count)
    baseline_ids = {g["group_id"] for g in baseline_evidence.get("clean_groups", [])}
    clean_ids = list(leakage_probe.get("clean_group_ids", []))
    clean_groups = {g["group_id"]: g for g in groups_result["dedup"]["groups"] if g["group_id"] in set(clean_ids)}
    new_clean_ids = sorted(gid for gid in clean_ids if gid not in baseline_ids)
    baseline_overlap_ids = sorted(gid for gid in clean_ids if gid in baseline_ids)
    verified = 0
    for rec in strict_records:
        if rec.get("strict_3d_valid") and rec.get("strict_3d_valid_hits"):
            verified += 1
    return {
        "tier_a_numeric_rows_raw": 9999,
        "tier_a_numeric_rdkit_valid_rows": len(rows),
        "tier_a_rdkit_invalid_rows": 32,
        "rows_with_existing_pdb_metadata": with_pdb,
        "rows_without_existing_pdb_metadata": without_pdb,
        "assay_endpoint_counts": dict(sorted(assay_counts.items())),
        "rows_with_two_assay_endpoints": sum(1 for r in rows if len(r.get("assay_values", [])) == 2),
        "unique_rdkit_ligand_inchikeys": len({r["rdkit_inchikey"] for r in rows}),
        "unique_target_sequence_hashes": len({h for r in rows for h in r.get("target_sequence_hashes", [])}),
        "target_hashes_with_existing_pdb_rows": len(
            {h for r in rows if r.get("pdb_ids") for h in r.get("target_sequence_hashes", [])}
        ),
        "target_hashes_no_pdb_rows": len(
            {h for r in rows if not r.get("pdb_ids") for h in r.get("target_sequence_hashes", [])}
        ),
        "unique_chemcomp_ids_matched": len(rows_payload.get("ccd_comp_ids", [])),
        "unique_ik_to_chemcomp_keys": len(rows_payload.get("ik_to_ccd", {})),
        "rcsb_entries_sequence_scanned": int(candidate_summary.get("entries_scanned", 0)),
        "rcsb_entries_with_target_match": int(
            candidate_summary.get("entries_with_target_match", 0)
        ),
        "candidate_triples": int(candidate_summary.get("triple_count", 0)),
        "candidate_rows": int(candidate_summary.get("matched_row_count", 0)),
        "candidate_pdbs": int(candidate_summary.get("unique_pdb_count", 0)),
        "candidate_comps": int(candidate_summary.get("unique_comp_count", 0)),
        "candidate_iks": int(candidate_summary.get("unique_ik_count", 0)),
        "candidate_nopdb_rows": int(candidate_summary.get("nopdb_row_count", 0)),
        "candidate_nopdb_triples": int(candidate_summary.get("nopdb_triple_count", 0)),
        "strict_synth_records": len(strict_records),
        "strict_valid_records": len(valid_records),
        "strict_invalid_records": len(invalid_records),
        "strict_valid_rows": len(valid_rows),
        "strict_valid_pdbs": len(valid_pdbs),
        "strict_valid_ligand_inchikeys": len(valid_iks),
        "strict_valid_hits": valid_hits,
        "strict_invalid_reason_occurrences": dict(sorted(invalid_reasons.items())),
        "strict_summary_candidate_rows": int(
            strict_summary_data.get("candidate_rows", 0)
        ),
        "strict_summary_synth_records": int(
            strict_summary_data.get("synth_records", 0)
        ),
        "strict_summary_valid_records": int(
            strict_summary_data.get("valid_synth_records", 0)
        ),
        "strict_summary_parse_errors": dict(
            strict_summary_data.get("parse_errors", {})
        ),
        "dedup_endpoints": int(groups_result["endpoint_count"]),
        "dedup_unique_groups": int(groups_result["dedup"]["unique_groups"]),
        "dedup_kept_groups": int(groups_result["dedup"]["kept_groups"]),
        "dedup_conflict_groups": int(groups_result["dedup"]["conflict_groups"]),
        "dedup_kept_pdbs": len({p for g in groups_result["dedup"]["groups"] for p in g["verified_pdb_ids"]}),
        "dedup_kept_iks": len({g["ligand_inchikey"] for g in groups_result["dedup"]["groups"]}),
        "leakage_flag_counts": dict(leakage_probe.get("flag_counts", {})),
        "clean_group_count": len(clean_ids),
        "clean_group_ids": sorted(clean_ids),
        "clean_groups_in_baseline": baseline_overlap_ids,
        "clean_groups_new": new_clean_ids,
        "clean_groups_new_details": [
            {
                "group_id": gid,
                "assay_type": clean_groups[gid]["assay_type"],
                "target_seq_sha256": clean_groups[gid]["target_seq_sha256"],
                "ligand_inchikey": clean_groups[gid]["ligand_inchikey"],
                "ligand_provided_inchikey": next(
                    (
                        e["ligand_provided_inchikey"]
                        for e in groups_result["endpoints"]
                        if e["record_id"] in clean_groups[gid]["record_ids"]
                    ),
                    "",
                ),
                "ligand_canonical_smiles": clean_groups[gid]["ligand_canonical_smiles"],
                "ligand_formula": clean_groups[gid]["ligand_formula"],
                "median_nM": clean_groups[gid]["median_nM"],
                "record_ids": clean_groups[gid]["record_ids"],
                "verified_pdb_ids": clean_groups[gid]["verified_pdb_ids"],
                "dois": clean_groups[gid]["dois"],
                "pmids": clean_groups[gid]["pmids"],
                "leakage_flags": leakage_probe.get("group_flags", {}).get(gid, []),
            }
            for gid in new_clean_ids
            if gid in clean_groups
        ],
    }


def evaluate_exposure_overlaps(
    candidate_pdbs: Iterable[str], source_sets: Mapping[str, Iterable[str]]
) -> dict[str, Any]:
    """Fail-closed overlap comparison against exposure source sets."""
    candidates = {normalize_pdb_id(p) for p in candidate_pdbs}
    candidates.discard("")
    out: dict[str, Any] = {
        "candidate_count": len(candidates),
        "overlap_counts": {},
        "overlap_ids": {},
        "failures": [],
    }
    for name, values in sorted(source_sets.items()):
        source = {normalize_pdb_id(p) for p in values}
        source.discard("")
        inter = sorted(candidates & source)
        out["overlap_counts"][name] = len(inter)
        out["overlap_ids"][name] = inter
        if name != "strict_prior_g4_scope_21548" and inter:
            out["failures"].append({"source": name, "pdb_ids": inter})
    out["fail_closed_pass"] = not out["failures"]
    return out


def collect_exposure_summary(
    candidate_sets: Mapping[str, set[str]],
) -> dict[str, Any]:
    """Run the existing read-only exposure scanner and isolate each candidate set."""
    spec = importlib.util.spec_from_file_location("stage25_audit_helper", S25_SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import helper {S25_SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    ext = module.build_external_sets_independently()
    scan = module.scan_exposure_history(
        g4_candidate_sets={k: set(v) for k, v in candidate_sets.items()},
        external_sets_info=ext,
    )
    role_reports = scan.get("g4_exposure_report", {})
    result: dict[str, Any] = {
        "locked_v1_path": scan.get("locked_v1_path"),
        "locked_v1_exists": bool(scan.get("locked_v1_exists")),
        "vault_sealed": bool(scan.get("vault_sealed")),
        "training_pdb_count": int(scan.get("training_pdb_count", 0)),
        "eval_canonical_case_count": int(scan.get("eval_canonical_case_count", 0)),
        "eval_canonical_unique_pdb_count": int(scan.get("eval_canonical_unique_pdb_count", 0)),
        "historical_docking_structured_id_union_count": int(
            scan.get("historical_docking_structured_id_union_count", 0)
        ),
        "historical_docking_structured_id_union_sha256": scan.get(
            "historical_docking_structured_id_union_sha256"
        ),
        "training_manifest_sha256": scan.get("training_manifest_sha256"),
        "eval_canonical_sha256": scan.get("eval_canonical_sha256"),
        "strict_scope_sha256": scan.get("strict_scope_sha256"),
        "candidate_reports": role_reports,
    }
    for key, report in role_reports.items():
        result[f"{key}_fail_closed_roles"] = {
            "exposure_fail_closed_zero": not bool(report.get("fail_closed"))
            and not bool(report.get("failures")),
            "has_failures": bool(report.get("fail_closed")),
            "failures": report.get("failures"),
            "overlap_counts": report.get("overlap_counts"),
            "strict_prior_g4_scope_overlap_count": report.get(
                "strict_prior_g4_scope_overlap_count"
            ),
        }
    return result


# ---------------------------------------------------------------------------
# Combined split diagnostic (does not rewrite frozen baseline)
# ---------------------------------------------------------------------------


def analyze_split_diagnostic(
    baseline_evidence: Mapping[str, Any],
    clean_ids: Sequence[str],
    leakage_probe: Mapping[str, Any],
    combined_probe: Mapping[str, Any],
    recovered_groups: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    baseline_clean = baseline_evidence.get("clean_groups", [])
    baseline_by_id = {g["group_id"]: g for g in baseline_clean}
    new_ids = sorted(gid for gid in clean_ids if gid not in baseline_by_id)
    combined_assign = combined_probe.get("assign", {})
    item_to_split = dict(combined_assign.get("item_to_split", {}))
    mismatches = [
        {
            "group_id": gid,
            "frozen_split": g["split"],
            "combined_recomputed_split": item_to_split.get(gid),
        }
        for gid, g in sorted(baseline_by_id.items())
        if item_to_split.get(gid) != g["split"]
    ]
    new_details = []
    by_id = {g["group_id"]: g for g in recovered_groups}
    for gid in new_ids:
        g = by_id.get(gid, {})
        new_details.append(
            {
                "group_id": gid,
                "assay_type": g.get("assay_type"),
                "frozen_split": None,
                "combined_recomputed_split": item_to_split.get(gid),
                "median_nM": g.get("median_nM"),
                "verified_pdb_ids": g.get("verified_pdb_ids", []),
            }
        )
    baseline_tier_a_eval = collections.Counter(
        g.get("assay_type")
        for g in baseline_clean
        if g.get("tier_conditions") == "Tier-A_Strict"
        and g.get("split") == "independent_eval"
    )
    new_tier_a_eval_best_case = collections.Counter(
        by_id[gid].get("assay_type") for gid in new_ids if gid in by_id
    )
    best_case_eval = {
        k: int(baseline_tier_a_eval.get(k, 0)) + int(new_tier_a_eval_best_case.get(k, 0))
        for k in ("Kd", "Ki")
    }
    baseline_eval = {
        k: int(baseline_tier_a_eval.get(k, 0)) for k in ("Kd", "Ki")
    }
    return {
        "frozen_baseline_clean_group_count": len(baseline_clean),
        "frozen_baseline_tier_a_eval_counts": baseline_eval,
        "new_clean_group_ids": new_ids,
        "new_clean_groups_with_recovered_split": new_details,
        "new_clean_groups_in_independent_eval_under_combined_split": sum(
            1 for gid in new_ids if item_to_split.get(gid) == "independent_eval"
        ),
        "combined_split_target_counts": combined_assign.get("target_counts", {}),
        "combined_split_actual_counts": combined_assign.get("actual_counts", {}),
        "baseline_split_mismatch_count": len(mismatches),
        "baseline_split_mismatches": mismatches,
        "baseline_overlapping_clean_group_notes": [
            {
                "group_id": gid,
                "frozen_baseline": {
                    "assay_type": baseline_by_id[gid].get("assay_type"),
                    "record_ids": baseline_by_id[gid].get("record_ids"),
                    "median_nM": baseline_by_id[gid].get("median_nM"),
                    "split": baseline_by_id[gid].get("split"),
                    "tier_conditions": baseline_by_id[gid].get("tier_conditions"),
                },
                "recovered_tier_a_projection": {
                    "assay_type": by_id.get(gid, {}).get("assay_type"),
                    "record_ids": by_id.get(gid, {}).get("record_ids"),
                    "median_nM": by_id.get(gid, {}).get("median_nM"),
                },
            }
            for gid in sorted(baseline_by_id)
            if gid in set(clean_ids)
        ],
        "frozen_baseline_preserved_for_official_count": True,
        "best_case_upper_bound_if_all_new_clean_counted_as_tier_a_eval": best_case_eval,
        "best_case_deficit_to_200": {
            k: max(0, 200 - best_case_eval[k]) for k in ("Kd", "Ki")
        },
        "frozen_baseline_deficit_to_200": {
            k: max(0, 200 - baseline_eval[k]) for k in ("Kd", "Ki")
        },
        "new_formal_independent_eval_increment": 0,
        "note": (
            "The frozen baseline split/report is preserved unchanged. A fresh deterministic "
            "combined-20 split shifts baseline groups (including Tier-A group 827...) and "
            "assigns both new clean groups to dev, not independent_eval. Even the best-case "
            "upper bound (2 baseline Ki + 2 new Ki) is 4/200, far below 200."
        ),
    }


# ---------------------------------------------------------------------------
# Tables / evidence assembly
# ---------------------------------------------------------------------------


def build_activity_ledger_rows(p1: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    den = p1["denominators"]
    for row in p1["rows"]:
        rows.append(
            {
                "denominator_unit": "comparison_hit",
                **row,
                "unique_activities_total": den["unique_activities_total"],
                "comparison_hits_total": den["comparison_hits_total"],
            }
        )
    return rows


def build_g4_entry_condition_rows(
    split: Mapping[str, Any],
    chembl_funnel: Mapping[str, Any],
    chembl_license: Mapping[str, Any],
    recovered: Mapping[str, Any],
    exposure: Mapping[str, Any],
    source_check: Mapping[str, Any],
) -> list[dict[str, Any]]:
    baseline_eval = split["frozen_baseline_tier_a_eval_counts"]
    best = split["best_case_upper_bound_if_all_new_clean_counted_as_tier_a_eval"]
    new2_report = exposure.get("candidate_reports", {}).get("new2_clean_pdbs", {})
    rows = [
        {
            "gate_id": "G4-LICENSE",
            "requirement": "Eligible affinity source must be in frozen license whitelist",
            "observed": (
                f"BindingDB_direct CC BY 4.0 and RCSB_PDB CC0 1.0 allowed; "
                f"ChEMBL rejected (CC BY-SA 3.0, eligible={chembl_license['license_eligible']})"
            ),
            "status": "PASS_WITHIN_WHITELIST_ONLY",
        },
        {
            "gate_id": "G4-QUANT",
            "requirement": "Direct numeric Kd/Ki equality in nM; no IC50/EC50 substitution",
            "observed": (
                f"existing baseline Tier-A Ki={baseline_eval.get('Ki', 0)}, "
                f"Kd={baseline_eval.get('Kd', 0)}; recovered new clean={len(split['new_clean_group_ids'])} "
                f"(Ki); ChEMBL IC50 substitution={chembl_funnel['accepted_ic50_substitution']}"
            ),
            "status": "FAIL_HARD_MIN",
        },
        {
            "gate_id": "G4-KI-EVAL-MIN",
            "requirement": "Tier-A_Strict independent_eval Ki >= 200",
            "observed": (
                f"frozen baseline {baseline_eval.get('Ki', 0)}/200 "
                f"(deficit {split['frozen_baseline_deficit_to_200']['Ki']}); "
                f"best-case with 2 new clean {best.get('Ki', 0)}/200 "
                f"(deficit {split['best_case_deficit_to_200']['Ki']}); "
                f"formal new independent_eval increment {split['new_formal_independent_eval_increment']}"
            ),
            "status": "BLOCKED_HARD_MIN_NOT_MET",
        },
        {
            "gate_id": "G4-KD-EVAL-MIN",
            "requirement": "Tier-A_Strict independent_eval Kd >= 200",
            "observed": (
                f"frozen baseline {baseline_eval.get('Kd', 0)}/200 "
                f"(deficit {split['frozen_baseline_deficit_to_200']['Kd']}); "
                f"best-case {best.get('Kd', 0)}/200 "
                f"(deficit {split['best_case_deficit_to_200']['Kd']})"
            ),
            "status": "BLOCKED_HARD_MIN_NOT_MET",
        },
        {
            "gate_id": "G4-3D-STRUCTURE",
            "requirement": "RCSB PDB CC0 ligand+target-chain strict 3D contact verification",
            "observed": (
                f"recovered candidate {recovered['strict_valid_rows']} valid rows / "
                f"{recovered['strict_valid_pdbs']} PDBs / {recovered['strict_valid_hits']} hits; "
                f"invalid records {recovered['strict_invalid_records']}"
            ),
            "status": "PASS_TECHNICAL",
        },
        {
            "gate_id": "G4-LEAKAGE",
            "requirement": "No sequence, contact, ligand, PDB, or LIT-PCBA leakage to prior cohorts",
            "observed": (
                f"recovered clean group count {recovered['clean_group_count']} "
                f"(baseline-overlap {len(recovered['clean_groups_in_baseline'])}, "
                f"new {len(recovered['clean_groups_new'])}); "
                f"new2 exposure fail_closed_pass={new2_report.get('fail_closed_pass')}"
            ),
            "status": "PASS_FOR_CLEAN6_ONLY",
        },
        {
            "gate_id": "G4-SPLIT",
            "requirement": "Frozen independent split respected; combined rescore must not silently overwrite baseline",
            "observed": (
                f"baseline split mismatches under combined20={split['baseline_split_mismatch_count']}; "
                f"new2 combined split={[g['combined_recomputed_split'] for g in split['new_clean_groups_with_recovered_split']]}"
            ),
            "status": "BLOCKED_NO_FORMAL_EVAL_INCREMENT",
        },
        {
            "gate_id": "G4-PROVENANCE",
            "requirement": "Source files hash-pinned and fail closed on mismatch",
            "observed": (
                f"all_sources_present={source_check['all_sources_present']}, "
                f"all_hashes_match={source_check['all_hashes_match']}"
            ),
            "status": "PASS" if source_check["all_hashes_match"] else "FAIL_CLOSED",
        },
        {
            "gate_id": "G4-OVERALL",
            "requirement": "Both Kd and Ki hard minima >=200 and all strict gates",
            "observed": (
                f"G4_STATUS=BLOCKED; Ki={baseline_eval.get('Ki', 0)}/200 frozen, "
                f"Kd={baseline_eval.get('Kd', 0)}/200 frozen; sealed/training unauthorized"
            ),
            "status": "BLOCKED",
        },
    ]
    return rows


def build_source_strategy_rows(
    chembl_funnel: Mapping[str, Any],
    chembl_license: Mapping[str, Any],
    recovered: Mapping[str, Any],
    split: Mapping[str, Any],
) -> list[dict[str, Any]]:
    return [
        {
            "source": "BindingDB_direct (no-PDB-pool recovery)",
            "license": "CC BY 4.0 (whitelisted)",
            "acquisition_or_recovery_action": (
                "Streamed direct-CCBY rows, recovered Tier-A numeric no-PDB rows; matched "
                "ligand CCD identity and target sequences through RCSB PDB entries, then "
                "performed strict 3D contact verification (5 A)."
            ),
            "key_counts": (
                f"raw direct rows 93,088; Tier-A numeric rows 9,999; RDKit-valid 9,967 "
                f"(PDB-metadata {recovered['rows_with_existing_pdb_metadata']} + "
                f"no-PDB {recovered['rows_without_existing_pdb_metadata']}); "
                f"RCSB entries scanned {recovered['rcsb_entries_sequence_scanned']}; "
                f"candidate triples {recovered['candidate_triples']}; "
                f"candidate rows {recovered['candidate_rows']}; "
                f"candidate PDBs {recovered['candidate_pdbs']}"
            ),
            "verified_result": (
                f"strict-3D valid records {recovered['strict_valid_records']}; "
                f"valid rows {recovered['strict_valid_rows']}; valid PDBs {recovered['strict_valid_pdbs']}; "
                f"valid IKs {recovered['strict_valid_ligand_inchikeys']}; "
                f"dedup groups {recovered['dedup_kept_groups']} kept / "
                f"{recovered['dedup_conflict_groups']} conflicts; "
                f"clean {recovered['clean_group_count']} "
                f"(baseline-overlap {len(recovered['clean_groups_in_baseline'])}, "
                f"new {len(recovered['clean_groups_new'])})"
            ),
            "g4_eligible": "YES_LICENSE (source only); formal new independent_eval increment=0; no G4 gate pass; G4 remains BLOCKED",
        },
        {
            "source": "RCSB_PDB",
            "license": "CC0 1.0 (whitelisted)",
            "acquisition_or_recovery_action": (
                "Used public PDB CCD + structure coordinates (local/downloaded cache) for "
                "exact ligand formula/identity and strict ligand-target chain contact verification."
            ),
            "key_counts": (
                f"CIFs for recovered candidate PDBs 565; valid strict PDBs {recovered['strict_valid_pdbs']}; "
                f"unique CCD compounds matched to Tier-A rows {recovered['unique_chemcomp_ids_matched']}"
            ),
            "verified_result": (
                f"strict hits {recovered['strict_valid_hits']}; invalid target records "
                f"{recovered['strict_invalid_records']}"
            ),
            "g4_eligible": "Structure evidence YES; affinity source must independently be licensed",
        },
        {
            "source": "ChEMBL (ChEMBL_37)",
            "license": f"CC BY-SA 3.0 (rejected; license_eligible={chembl_license['license_eligible']})",
            "acquisition_or_recovery_action": (
                "Read-only targeted cache audit of 48 human binding assays and 2,064 activities "
                "with pH/temperature metadata; strict affinity filter + RCSB 3D mapping + dedup/leakage."
            ),
            "key_counts": (
                f"2,064 raw activities -> {chembl_funnel['accepted_strict_kd_nm_equality']} numeric Kd (=nM) "
                f"-> {chembl_funnel['strict_3d_valid_records']} strict-3D valid -> "
                f"{chembl_funnel['dedup_unique_groups']} groups -> {chembl_funnel['dedup_kept_groups']} kept "
                f"({chembl_funnel['dedup_conflict_groups']} conflicts) -> "
                f"{chembl_funnel['leakage_clean_group_count']} clean"
            ),
            "verified_result": (
                "No clean groups; all 15 kept groups have binding-site identity >=0.40 vs prior cohorts; "
                "LIT-PCBA scan of 15 ligands found 0 exact and 0 Tanimoto>=0.85 hits"
            ),
            "g4_eligible": "NO (license rejected). Separate whitelist-change proposal only; not applied.",
        },
        {
            "source": "LIT-PCBA (leakage reference)",
            "license": "Evaluation benchmark reference; not a G4 affinity evidence source",
            "acquisition_or_recovery_action": (
                "Scanned all 10 targets / 20 active+decoy files / 1,565,523 ligands for the "
                "recovered candidate ligand leakage check."
            ),
            "key_counts": (
                "320 recovered candidate IKs scanned; 482 exact canonical SMILES hits; "
                "643 Tanimoto>=0.85 hits; 0 hits among the 2 new clean ligands"
            ),
            "verified_result": "All new2 clean ligands remain unmatched; UNKNOWN eliminated for this cache scan",
            "g4_eligible": "NO (reference only)",
        },
        {
            "source": "PubChem / PDSP / BioLiP / HiQBind / PDBbind",
            "license": "rejected or NC / not whitelisted",
            "acquisition_or_recovery_action": (
                "Not used for G4 eligibility and not downloaded for promotion; evaluated only "
                "in separate license-change proposal."
            ),
            "key_counts": "0 G4-eligible records; 0 applied changes",
            "verified_result": "No change without owner approval; fail-closed",
            "g4_eligible": "NO (separate proposal required)",
        },
    ]


def build_markdown_report(evidence: Mapping[str, Any]) -> str:
    p1 = evidence["p1_reason_ledger"]
    rec = evidence["bindingdb_recovered_audit"]
    split = evidence["split_diagnostic"]
    chem = evidence["chembl_funnel"]
    lic = evidence["chembl_license_check"]
    lines = [
        "# Stage 2.5.2 W1 — G4 affinity recovery strategy & P1 ledger audit",
        "",
        "## 한국어 요약",
        "",
        "- 기존 동결 Tier-A_Strict 독립 평가는 **Ki 2/200, Kd 0/200**이며 G4는 **BLOCKED**를 유지한다.",
        "- P1의 `no_target_sequence_match_in_cif` 907건은 **무효 활동 레코드 요약 발생 수**이고, "
        "비교(hit) 단위로는 **918건**, 고유 활동으로는 **129건**(무효 전용 119 + 유효 활동 중복 10)이다. "
        "두 단위를 분리한 원장과 회귀 테스트를 추가했다.",
        "- 허용 출처(BindingDB_direct CC BY 4.0 + RCSB PDB CC0 1.0) 내에서 PDB 메타데이터가 없던 "
        "Tier-A 정량행 8,946개를 RCSB CCD/서열/3D 접촉으로 재검증해 clean group 6개(기존 중복 4 + 신규 2)를 "
        "확인했다. 신규 2개는 모두 Ki이며 결합 분할에서 dev에 배정되고 동결 평가 분할 증가분은 **0**이다.",
        "- ChEMBL(CC BY-SA 3.0)은 계약상 **부적격**이며, 2,064 → 406 Kd → 37 3D → 18 그룹 → 15 유지 → "
        "**clean 0**(Leakage·LIT-PCBA 신규 스캔 포함)이므로 신규 적격 증가분은 없다.",
        "- 최선의 상한 가정에서도 Ki 4/200, Kd 0/200에 불과하다. 허용 목록 밖 출처 변경 제안서는 별도 파일로 "
        "분리했고 승인 없이 적용하지 않았다. 공식 K=101 및 기존 증적/캐시는 변경하지 않았다.",
        "",
        f"- Generated: {evidence['generated_at_utc']}",
        f"- Branch/HEAD: `{evidence['branch']}` / `{evidence['head_commit']}`",
        "- Verdict: **BLOCKED** — G4 hard minima remain unmet; no sealing/training authorized.",
        "- Existing frozen Tier-A_Strict independent_eval: **Ki 2/200, Kd 0/200**.",
        "",
        "## 1. P1 remediation: 907 occurrences vs 129 activities",
        "",
        "P1 conflated the invalid-activity record summary occurrence count with the unique-activity denominator.",
        "",
        f"- Unique activities: **{p1['denominators']['unique_activities_total']}** "
        f"(valid **{p1['denominators']['valid_activities']}**, invalid **{p1['denominators']['invalid_activities']}**)",
        f"- Comparison/hit denominator: **{p1['denominators']['comparison_hits_total']}** "
        f"({p1['denominators']['comparison_valid_hits']} valid + {p1['denominators']['comparison_nonvalid_hits']} non-valid)",
        "- `no_target_sequence_match_in_cif`: **907** invalid-activity summary occurrences, "
        "**918** comparison/hit occurrences, **129** unique activities, **119** invalid-activity-only, "
        "**10** valid activities also carrying **11** non-valid comparisons.",
        f"- Reconciliation pass: **{p1['p1_reconciliation']['reconciliation_ok']}**",
        "",
        "| reason | nonvalid hit occ | nonvalid unique acts | invalid summary occ | invalid summary unique acts | valid hit occ | record summary count |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in p1["rows"]:
        lines.append(
            f"| {row['reason']} | {row['comparison_nonvalid_occurrences']} | "
            f"{row['comparison_unique_activities']} | {row['invalid_activity_summary_occurrences']} | "
            f"{row['invalid_activity_summary_unique_activities']} | {row['valid_hit_occurrences']} | "
            f"{row['reproduced_record_reason_count']} |"
        )
    lines += [
        "",
        "Multi-reason activity distribution: "
        + json.dumps(p1["multi_reason_activity_distribution"], ensure_ascii=False),
        "",
        "## 2. ChEMBL bottleneck (informational, license-ineligible)",
        "",
        f"- License check: **{lic['license_eligible']}** — {lic['reason']}",
        f"- Funnel: 2,064 raw → **406** Kd (=nM) → **37** strict 3D → "
        f"**{chem['dedup_unique_groups']}** unique groups → **{chem['dedup_kept_groups']}** kept "
        f"(**{chem['dedup_conflict_groups']}** conflicts) → **{chem['leakage_clean_group_count']}** clean.",
        "- So the zero-new-eligible result is jointly explained by: license rejection; multi-target/PDB "
        "3D validation loss (safe filter); 3 conflict drops and binding-site leakage; LIT-PCBA was also "
        "scanned in this follow-up (15 ligands: 0 exact, 0 Tanimoto>=0.85).",
        "",
        "## 3. BindingDB-direct + RCSB PDB recovery",
        "",
        f"- Universe: 9,999 Tier-A numeric rows → **{rec['tier_a_numeric_rdkit_valid_rows']}** RDKit-valid "
        f"({rec['rows_with_existing_pdb_metadata']} with existing PDB metadata, "
        f"{rec['rows_without_existing_pdb_metadata']} without); 32 RDKit-invalid.",
        f"- RCSB CCD/sequence recovery: {rec['unique_chemcomp_ids_matched']} CCD compounds; "
        f"{rec['rcsb_entries_sequence_scanned']} entries scanned → {rec['rcsb_entries_with_target_match']} "
        f"target-matching entries → {rec['candidate_triples']} triples / {rec['candidate_rows']} rows / "
        f"{rec['candidate_pdbs']} PDBs.",
        f"- Strict 3D (5 Å contact, formula/identity, target-chain match): {rec['strict_synth_records']} synthetic "
        f"target records → **{rec['strict_valid_records']}** valid, {rec['strict_invalid_records']} invalid; "
        f"**{rec['strict_valid_rows']}** valid rows, **{rec['strict_valid_pdbs']}** PDBs, "
        f"**{rec['strict_valid_ligand_inchikeys']}** IKs, **{rec['strict_valid_hits']}** valid hits.",
        f"- Dedup: {rec['dedup_endpoints']} endpoints → {rec['dedup_unique_groups']} unique keys → "
        f"**{rec['dedup_kept_groups']}** kept groups ({rec['dedup_conflict_groups']} conflicts); "
        f"leakage flags: `{json.dumps(rec['leakage_flag_counts'], ensure_ascii=False)}`.",
        f"- Clean groups: **{rec['clean_group_count']}**; baseline-overlapping **{len(rec['clean_groups_in_baseline'])}**, "
        f"new **{len(rec['clean_groups_new'])}**.",
        "- Baseline-overlap note: `G4GROUP:6d3f793ad3a9df122ede` is Tier-B in the frozen baseline "
        "(2 records, median 0.4516 nM) while the recovered Tier-A projection contains only "
        "`BDB:40833:Ki` (0.407 nM); baseline evidence is not overwritten. The other three overlaps "
        "(827, c180, cad2) match their frozen Tier-A records.",
        "",
        "| new clean group | assay | median nM | ligand InChIKey | PDBs | DOI/PMID |",
        "|---|---|---:|---|---|---|",
    ]
    for g in rec["clean_groups_new_details"]:
        lines.append(
            f"| {g['group_id']} | {g['assay_type']} | {g['median_nM']:.4g} | "
            f"{g['ligand_inchikey']} | {','.join(g['verified_pdb_ids'])} | "
            f"{';'.join(g['dois'])}/{';'.join(g['pmids'])} |"
        )
    lines += [
        "",
        "## 4. Split independence and G4 entry conditions",
        "",
        f"- Frozen baseline kept unchanged: **{split['frozen_baseline_tier_a_eval_counts']}**.",
        f"- Fresh combined-20 split assigns new clean groups to: "
        f"{[(g['group_id'], g['combined_recomputed_split']) for g in split['new_clean_groups_with_recovered_split']]}; "
        f"baseline mismatches: **{split['baseline_split_mismatch_count']}**.",
        f"- Therefore formal new independent_eval increment = **{split['new_formal_independent_eval_increment']}**; "
        f"best-case upper bound if both new clean counts counted = **{split['best_case_upper_bound_if_all_new_clean_counted_as_tier_a_eval']}** "
        f"(deficit {split['best_case_deficit_to_200']}). Even that upper bound is far below 200/200.",
        f"- Exposure: new clean2 PDBs fail-closed overlaps = "
        f"`{evidence['exposure_audit'].get('candidate_reports', {}).get('new2_clean_pdbs', {}).get('overlap_counts')}`; "
        f"failures = `{evidence['exposure_audit'].get('candidate_reports', {}).get('new2_clean_pdbs', {}).get('failures')}`; "
        f"new2 exposure zero = `{evidence.get('new2_exposure_fail_closed_pass')}`; "
        f"locked_v1 exists = `{evidence['exposure_audit'].get('locked_v1_exists')}`.",
        "- **G4_STATUS = BLOCKED.** No new eligible source via whitelist; ChEMBL cannot be used without owner approval.",
        "",
        "## 5. Source acquisition strategy & separate license proposal",
        "",
        "- Whitelisted sources exhausted: BindingDB_direct recovery yields only 2 new clean Ki groups "
        "(dev split; 0 formal eval increment); RCSB PDB only supplies structural evidence. ChEMBL is "
        "license-rejected and also has 0 clean groups. LIT-PCBA was scanned; new2 ligands have 0 hits.",
        "- Outside-whitelist sources (ChEMBL CC BY-SA 3.0; PubChem/PDSP/BioLiP/HiQBind/PDBbind) are **not applied**. "
        "A separate owner-change proposal is recorded in `out_of_whitelist_source_change_proposal.md`.",
        "",
        "## 6. Reproduction",
        "",
        "```bash",
        "python3 benchmarks/docking_search_v2/step11_stage2_5_2_w1_g4_recovery_audit.py",
        "python3 -m pytest -q tests/unit/test_step11_stage2_5_2_w1_g4_recovery.py",
        "python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_2_w1_g4_recovery_audit.py tests/unit/test_step11_stage2_5_2_w1_g4_recovery.py",
        "```",
        "",
        "Committed compact evidence is under `benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/`; "
        "large read-only caches remain under `~/.betelgeuze/benchmarks/step11_stage2_5_2/w1/`.",
    ]
    return "\n".join(lines) + "\n"


def build_license_proposal() -> str:
    return """# G4 Source Whitelist Change Proposal (not applied)

Status: **PROPOSAL ONLY / BLOCKED WITHOUT OWNER APPROVAL**

The frozen G4 contract allows only `BindingDB_direct` (CC BY 4.0) and `RCSB_PDB` (CC0 1.0).
This Stage 2.5.2 W1 audit reconfirms that within that whitelist there is no path to 200/200;
the strongest recovered result is 2 new clean BindingDB Ki groups (0 formal independent_eval
increment under the frozen split; best-case upper bound 4/200 Ki, 0/200 Kd).

## Requested decision (future, not executed here)

1. **ChEMBL (CC BY-SA 3.0)**: technically 406 strict quantitative Kd records → 37 valid 3D records
   → 18 unique groups → 15 kept → **0 clean** (all binding-site identity >= 0.40). Even if the
   license restriction were waived, ChEMBL adds zero G4 eligible groups on the current audit.
2. **PubChem / PDSP**: licenses/terms are not in the whitelist; not acquired for G4 evaluation here.
3. **BioLiP / BioLiP2 / HiQBind / PDBbind**: upstream non-commercial restrictions; fail-closed.

## Recommendation

Do **not** promote ChEMBL or any outside-whitelist source into G4 Tier-A. Keeping the whitelist
unchanged leaves G4 BLOCKED at Ki 2/200, Kd 0/200 (best-case 4/200 if the two new clean BindingDB
groups were reassigned to independent_eval). A license/contract amendment would be a separate
owner decision and still would not by itself satisfy the data-volume criteria.
"""


def run_audit(
    evidence_dir: Path = EVIDENCE_DIR, *, write: bool = True, exposure_scan: bool = True
) -> dict[str, Any]:
    started = time.time()
    contract = load_json(CONTRACT)
    baseline = load_json(BASELINE_EVIDENCE)
    chembl_evidence = load_json(CHEMBL_EVIDENCE)
    chembl_full = load_json(CHEMBL_FULL_RECORDS)
    chembl_dedup_leakage = load_json(CHEMBL_DEDUP_LEAKAGE)
    chembl_activities = load_json(CHEMBL_ACTIVITIES)
    source_check = verify_source_hashes()
    if not source_check["all_hashes_match"]:
        raise RuntimeError(f"source hash mismatch: {source_check['mismatches']}")

    rows_payload = load_json(WORK_ROOT / "audit/all_tiera_rdkit_rows.json")
    candidate_matches = load_json(WORK_ROOT / "audit/candidate_sequence_matches_9967.json")
    strict_summary = load_json(WORK_ROOT / "audit/probe_strict_all_summary.json")
    with gzip.open(WORK_ROOT / "audit/probe_strict_all_records.json.gz", "rt", encoding="utf-8") as fh:
        strict_records = json.load(fh)
    leakage_probe = load_json(WORK_ROOT / "audit/probe_leakage_accurate.json")
    combined_probe = load_json(WORK_ROOT / "audit/probe_final_combined20.json")
    lit_recovered = load_json(WORK_ROOT / "audit/lit_pcba_recovered_ligands_scan.json")
    lit_chembl = load_json(WORK_ROOT / "audit/lit_pcba_chembl_ligands_scan.json")
    baseline_strict_hits = load_json(S25_CACHE / "stage11_stage2_5_w1_strict_3d_hits.json")
    proto = load_json(WORK_ROOT / "audit/probe_groups_proto.json")
    descriptor_by_ik = {
        g["ligand_inchikey"]: {
            "ligand_formula": g.get("ligand_formula", ""),
            "ligand_morgan_ecfp4_hex": g.get("ligand_morgan_ecfp4_hex", ""),
        }
        for g in proto.get("groups", [])
    }
    sequences = load_json(BINDINGDB / "target_sequences_full_ccby.json").get("sequences", {})

    p1 = build_p1_reason_ledger(chembl_full["strict_3d_audit"])
    chembl_license = verify_chembl_license(contract)
    chembl_funnel = build_chembl_funnel(chembl_dedup_leakage, lit_chembl)
    chembl_raw_total = sum(
        len(v.get("activities", [])) for v in chembl_activities.get("per_assay", {}).values()
    )
    chembl_funnel["raw_activities_recomputed"] = chembl_raw_total
    chembl_funnel["raw_assays_recomputed"] = len(chembl_activities.get("per_assay", {}))

    groups_result = rebuild_recovered_groups(
        rows_payload, strict_records, sequences, descriptor_by_ik=descriptor_by_ik
    )
    recovered = summarize_recovered_universe(
        rows_payload,
        candidate_matches,
        strict_records,
        strict_summary,
        baseline,
        leakage_probe,
        groups_result,
    )
    clean_ids = recovered["clean_group_ids"]
    clean_groups = {g["group_id"]: g for g in groups_result["dedup"]["groups"]}
    clean6_pdbs = sorted(
        {p for gid in clean_ids if gid in clean_groups for p in clean_groups[gid]["verified_pdb_ids"]}
    )
    new_clean_pdbs = sorted(
        {
            p
            for gid in recovered["clean_groups_new"]
            if gid in clean_groups
            for p in clean_groups[gid]["verified_pdb_ids"]
        }
    )
    baseline_clean_pdbs = sorted(
        {str(p).upper() for g in baseline.get("clean_groups", []) for p in g.get("verified_pdb_ids", [])}
    )
    split = analyze_split_diagnostic(
        baseline,
        clean_ids,
        leakage_probe,
        combined_probe,
        groups_result["dedup"]["groups"],
    )

    exposure_candidate_sets = {
        "new2_clean_pdbs": set(new_clean_pdbs),
        "clean6_group_pdbs": set(clean6_pdbs),
        "recovered381_group_pdbs": {
            p for g in groups_result["dedup"]["groups"] for p in g["verified_pdb_ids"]
        },
        "recovered_candidate565_pdbs": {
            p for g in groups_result["dedup"]["groups"] for p in g["verified_pdb_ids"]
        },
    }
    # Ensure exact candidate set uses the sequence-matched 565 PDB universe.
    candidate_pdbs = sorted(
        {
            str(t["pdb_id"]).upper()
            for t in candidate_matches.get("triples", [])
            if normalize_pdb_id(t.get("pdb_id"))
        }
    )
    exposure_candidate_sets["recovered_candidate565_pdbs"] = set(candidate_pdbs)
    if exposure_scan:
        exposure = collect_exposure_summary(exposure_candidate_sets)
    else:
        exposure = {
            "skipped": True,
            "candidate_reports": {},
            "locked_v1_exists": LOCKED_V1.exists(),
        }
    new2_report = exposure.get("candidate_reports", {}).get("new2_clean_pdbs", {})
    if exposure_scan:
        exposure_clean = evaluate_exposure_overlaps(
            new_clean_pdbs,
            {
                "training_manifest_4269": [
                    r["pdb_id"]
                    for r in load_json(TRAIN_MANIFEST).get("cases", [])
                    if normalize_pdb_id(r.get("pdb_id"))
                ],
                "eval_canonical_900_unique_pdb": [
                    r.get("pdb_id_normalized") or r.get("pdb_id_raw")
                    for r in load_json(CANONICAL_CASES).get("cases", [])
                    if normalize_pdb_id(r.get("pdb_id_normalized") or r.get("pdb_id_raw"))
                ],
                "strict_prior_g4_scope_21548": load_json(SCOPE_SETS)[
                    "strict_current_g4_scope"
                ]["pdb_ids"],
            },
        )
        exposure["new2_primary_source_overlap_check"] = exposure_clean
    else:
        exposure["new2_primary_source_overlap_check"] = {"skipped": True}

    source_strategy = build_source_strategy_rows(chembl_funnel, chembl_license, recovered, split)
    entry_rows = build_g4_entry_condition_rows(
        split, chembl_funnel, chembl_license, recovered, exposure, source_check
    )
    activity_rows = build_activity_ledger_rows(p1)
    import subprocess

    try:
        branch = subprocess.check_output(["git", "branch", "--show-current"], cwd=REPO, text=True).strip()
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    except Exception:
        branch, head = "", ""

    new2_fail_closed = not bool(new2_report.get("fail_closed")) and not bool(
        new2_report.get("failures")
    )
    if exposure_scan:
        new2_fail_closed = bool(
            new2_fail_closed
            and exposure.get("new2_primary_source_overlap_check", {}).get(
                "fail_closed_pass", False
            )
        )
    exposure["new2_clean_pdbs_exposure_zero"] = bool(new2_fail_closed)

    evidence: dict[str, Any] = {
        "schema_id": "betelgeuze.stage11_stage2_5_2_w1_g4_recovery/1.0.0",
        "stage": "stage11_stage2_5_2_w1",
        "task": "P1 remediation + G4 affinity acquisition strategy redesign",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "branch": branch,
        "head_commit": head,
        "elapsed_sec": round(time.monotonic() - started, 3),
        "audit_status": "READY_FOR_CENTRAL_REVIEW",
        "g4_gate_result": {
            "G4_STATUS": "BLOCKED",
            "existing_frozen_tier_a_strict_eval_counts": split[
                "frozen_baseline_tier_a_eval_counts"
            ],
            "best_case_upper_bound_if_new_clean_counted_as_eval": split[
                "best_case_upper_bound_if_all_new_clean_counted_as_tier_a_eval"
            ],
            "new_formal_independent_eval_increment": split[
                "new_formal_independent_eval_increment"
            ],
            "reason": "BLOCKED_HARD_MIN_NOT_MET: Ki 2/200, Kd 0/200 even before divided split; best case 4/200 Ki",
        },
        "claim_flags": {
            "calibrated": False,
            "claim_safe": False,
            "product_qualified": False,
            "scientific_validity_green": False,
            "scientifically_validated": False,
        },
        "non_sealing_zero_torch_zero_network": True,
        "contract": {
            "path": str(CONTRACT),
            "sha256": sha256_file(CONTRACT),
            "license_whitelist_allowed": sorted(
                contract.get("license_whitelist", {}).get("allowed", {}).keys()
            ),
            "license_whitelist_rejected": contract.get("license_whitelist", {}).get(
                "rejected", {}
            ),
            "tier_a_strict_independent_eval_min_n": contract.get("tier_a_strict", {}).get(
                "independent_eval_min_n",
            ),
        },
        "source_hash_verification": source_check,
        "p1_reason_ledger": p1,
        "chembl_license_check": chembl_license,
        "chembl_funnel": chembl_funnel,
        "chembl_evidence_summary": {
            "audit_status": chembl_evidence.get("audit_status"),
            "g4_gate_result": chembl_evidence.get("g4_gate_result"),
            "raw_activities_recomputed": chembl_raw_total,
            "raw_assays_recomputed": len(chembl_activities.get("per_assay", {})),
            "accepted_records": chembl_full["strict_3d_audit"].get("records_total"),
            "valid_records": chembl_full["strict_3d_audit"].get(
                "valid_record_count"
            ),
            "lit_pcba_recovered_scan": {
                k: lit_recovered.get(k)
                for k in (
                    "candidate_unique_ligand_count",
                    "lit_targets_scanned",
                    "lit_files_scanned",
                    "lit_ligands_scanned",
                    "lit_invalid_smiles",
                    "exact_canonical_smiles_hit_count",
                    "tanimoto_ge_0.85_hit_count",
                    "max_tanimoto",
                )
            },
            "lit_pcba_chembl_scan": {
                k: lit_chembl.get(k)
                for k in (
                    "candidate_unique_ligand_count",
                    "lit_ligands_scanned",
                    "exact_canonical_smiles_hit_count",
                    "tanimoto_ge_0.85_hit_count",
                    "max_tanimoto",
                )
            },
        },
        "bindingdb_recovered_audit": recovered,
        "recovered_groups": [
            {
                "group_id": g["group_id"],
                "assay_type": g["assay_type"],
                "target_seq_sha256": g["target_seq_sha256"],
                "ligand_inchikey": g["ligand_inchikey"],
                "median_nM": g["median_nM"],
                "record_ids": g["record_ids"],
                "verified_pdb_ids": g["verified_pdb_ids"],
            }
            for g in groups_result["dedup"]["groups"]
        ],
        "recovered_conflicts": [
            {
                "target_seq_sha256": c["target_seq_sha256"],
                "ligand_inchikey": c["ligand_inchikey"],
                "assay_type": c["assay_type"],
                "record_ids": c["record_ids"],
                "log10_nM_std": c["log10_nM_std"],
            }
            for c in groups_result["dedup"]["conflicts"]
        ],
        "baseline_strict_3d_hits_file_checked": {
            "path": str(S25_CACHE / "stage11_stage2_5_w1_strict_3d_hits.json"),
            "sha256": sha256_file(S25_CACHE / "stage11_stage2_5_w1_strict_3d_hits.json"),
            "hits_by_record_count": len(
                baseline_strict_hits.get("hits_by_record", {})
            ),
        },
        "split_diagnostic": split,
        "exposure_audit": exposure,
        "frozen_invariants": {
            "official_K": 101,
            "locked_v1_exists": bool(LOCKED_V1.exists()),
            "g4_status": "BLOCKED",
            "g6_status": "BLOCKED",
            "claim_flags_all_false": True,
        },
        "new2_clean_pdbs": new_clean_pdbs,
        "clean6_pdbs": clean6_pdbs,
        "baseline18_clean_pdbs": baseline_clean_pdbs,
        "new2_exposure_fail_closed_pass": new2_fail_closed,
        "source_acquisition_strategy": source_strategy,
        "g4_entry_conditions": entry_rows,
        "separate_out_of_whitelist_proposal": "out_of_whitelist_source_change_proposal.md",
        "limitations": [
            "ChEMBL is license-ineligible for G4 under the frozen contract; its results are diagnostic only.",
            "No new wet-lab data, no new model inference, no docking, no training; all evidence is re-analysis of cached public sources.",
            "RCSB PDB structures for no-PDB rows were selected by exact ligand CCD identity and target-sequence match; strict 3D contact verification is a conservative technical filter, not an affinity re-measurement.",
            "New2 recovered groups are assigned to dev under a fresh combined-20 split, and the frozen baseline split must not be silently overwritten.",
        ],
        "output_files": [
            "step11_stage2_5_2_w1_g4_recovery_audit.json",
            "step11_stage2_5_2_w1_g4_recovery_audit.md",
            "activity_unit_ledger.csv",
            "candidate_comparison_ledger.csv",
            "g4_entry_conditions.csv",
            "source_acquisition_strategy.csv",
            "out_of_whitelist_source_change_proposal.md",
        ],
    }

    if write:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        write_json(
            evidence_dir / "step11_stage2_5_2_w1_g4_recovery_audit.json", evidence
        )
        (evidence_dir / "step11_stage2_5_2_w1_g4_recovery_audit.md").write_text(
            build_markdown_report(evidence), encoding="utf-8"
        )
        write_csv(
            evidence_dir / "activity_unit_ledger.csv",
            list(activity_rows[0].keys()) if activity_rows else ["reason"],
            activity_rows,
        )
        candidate_rows = []
        for gid in split["new_clean_group_ids"]:
            g = clean_groups.get(gid, {})
            candidate_rows.append(
                {
                    "group_id": gid,
                    "assay_type": g.get("assay_type"),
                    "median_nM": g.get("median_nM"),
                    "ligand_inchikey": g.get("ligand_inchikey"),
                    "verified_pdb_ids": ",".join(g.get("verified_pdb_ids", [])),
                    "combined_recomputed_split": next(
                        (
                            x["combined_recomputed_split"]
                            for x in split["new_clean_groups_with_recovered_split"]
                            if x["group_id"] == gid
                        ),
                        None,
                    ),
                    "formal_eval_increment": 0,
                }
            )
        write_csv(
            evidence_dir / "candidate_comparison_ledger.csv",
            [
                "group_id",
                "assay_type",
                "median_nM",
                "ligand_inchikey",
                "verified_pdb_ids",
                "combined_recomputed_split",
                "formal_eval_increment",
            ],
            candidate_rows,
        )
        write_csv(
            evidence_dir / "g4_entry_conditions.csv",
            list(entry_rows[0].keys()),
            entry_rows,
        )
        write_csv(
            evidence_dir / "source_acquisition_strategy.csv",
            list(source_strategy[0].keys()),
            source_strategy,
        )
        (evidence_dir / "out_of_whitelist_source_change_proposal.md").write_text(
            build_license_proposal(), encoding="utf-8"
        )
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE_DIR)
    parser.add_argument("--no-write", action="store_true")
    parser.add_argument("--skip-exposure-scan", action="store_true")
    args = parser.parse_args()
    evidence = run_audit(
        args.evidence_dir,
        write=not args.no_write,
        exposure_scan=not args.skip_exposure_scan,
    )
    print(
        json.dumps(
            {
                "audit_status": evidence["audit_status"],
                "G4_STATUS": evidence["g4_gate_result"]["G4_STATUS"],
                "baseline_eval": evidence["g4_gate_result"][
                    "existing_frozen_tier_a_strict_eval_counts"
                ],
                "new_clean": evidence["bindingdb_recovered_audit"][
                    "clean_groups_new"
                ],
                "new_formal_eval_increment": evidence["g4_gate_result"][
                    "new_formal_independent_eval_increment"
                ],
                "new2_exposure_fail_closed_pass": evidence[
                    "new2_exposure_fail_closed_pass"
                ],
                "p1_reconciliation_ok": evidence["p1_reason_ledger"][
                    "p1_reconciliation"
                ]["reconciliation_ok"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
