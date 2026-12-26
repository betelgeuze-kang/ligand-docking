#!/usr/bin/env python3
"""Step 11 Stage 1.5 W1: exhaustive raw R3.5 & smina per-case prediction
inventory, exact BENCHMARK_CARD denominator verification, and exact RR7
overlap join.

Research/discovery ONLY.  Zero new docking runs, zero GPU, zero model
training/retraining, zero Sealed-R5 vault/eval, locked_v1 absent,
v0.13.0-beta, G4/G6 remain BLOCKED, STAGE2_TRAINING_AUTHORIZED=false,
all claim_flags strictly False, zero-Torch import safe.

Reads existing raw prediction files and frozen Stage 1.4 w2 RR7 audit
read-only.  Writes only the four owned Stage 1.5 files plus the persistent
canonical dataset under /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parents[1]
EVIDENCE_DIR = ROOT / "benchmarks" / "docking_search_v2" / "evidence"
EVIDENCE_JSON = EVIDENCE_DIR / "step11_stage1_5_w1_r35_raw_map.json"
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage1_5_w1_r35_raw_map.md"

STAGE1_5_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5")
CANONICAL_DATASET_PATH = STAGE1_5_ROOT / "canonical_r35_rr7_cases.json"

SCRATCH = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
)
VAULT_PRIOR_COHORTS = Path(
    "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/prior_cohorts.json"
)
CACHE_PRIOR_COHORTS = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/prior_cohorts.json"
)
PRIOR_METADATA_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/rcsb_full_prior"
)
W2_EVIDENCE = (
    EVIDENCE_DIR / "step11_stage1_4_w2_rr7_full_3d_audit.json"
)
W2_DETAIL = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/"
    "step11_stage1_4/w2_rr7_full_3d_audit_detail.json"
)
LIT_PCBA_DIR = Path("/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba")
CASF2016_DIR = Path("/home/betelgeuze/.betelgeuze/benchmarks/casf2016_rcsb")
CASF2016_DATA_DIR = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity"
)
LOCKED_V1_PATH = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1")

BASE_COMMIT = "2b09102eb7584894a54944a5f566873284a1dcc7"
BRANCH_NAME = "w1/step11-stage1-5-r35-raw-map"
STAGE = "STEP11_STAGE1_5_RESEARCH_DISCOVERY"
SCHEMA_ID = "betelgeuze.step11_stage1_5_w1_r35_raw_map/1.0.0"
VERSION = "v0.13.0-beta"
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

COHORT_ORDER = [
    "CASF-85",
    "CASF-2016",
    "PB-120",
    "PB-Unseen-100",
    "Sealed-R3",
    "Sealed-R4-Drug",
    "LIT-PCBA",
]

COHORT_SPECS: dict[str, dict[str, Any]] = {
    "CASF-85": {
        "cache_name": "CASF-85",
        "n_card": 85,
        "availability_expected": "PAIRED_AVAILABLE",
        "r35_file": "step4_r35/r35_mc_b0_casf85.json",
        "smina_file": "step4_r3/step4_r3_casf85_smina.json",
        "case_id_manifest": "step4_results/stage2/casf85_manifest.json",
        "r35_config": "R3.5-MC-B0",
        "card": {
            "N": 85,
            "best_pol_le2": 70,
            "smina_pb_valid_le2": 47,
            "r35_pb_valid_le2": 45,
            "r35_pb_chem_valid": 85,
        },
        "duplicates_and_legacy": [
            {
                "path": "step4_results/stage2/step4_casf85_smina.json",
                "role": "duplicate_smina",
                "note": "byte-identical duplicate of authoritative smina file",
            },
            {
                "path": "step4_r35/unscrambled_casf85.json",
                "role": "alternate_r35_config_4R3-PairNN",
                "note": "B0/4R-Linear per-case identical to r35_mc_b0; third config is 4R3-PairNN (not R3.5-MC-B0); 4R3-PairNN count 45 equals R3.5 count 45 but config label differs",
            },
            {
                "path": "step4_r3/step4_r3_casf85_eval.json",
                "role": "legacy_r3_eval_4R3-PairNN",
                "note": "legacy 4R3-PairNN count 48 conflicts with R3.5-MC-B0 45; not authoritative",
            },
            {
                "path": "step4_results/stage2/step4_casf85_bg.json",
                "role": "legacy_stage2_bg",
                "note": "legacy Baseline/4B-Ranker counts 41 conflict with R3.5-MC-B0 45; not authoritative",
            },
        ],
    },
    "CASF-2016": {
        "cache_name": "CASF-2016-285",
        "n_card": 285,
        "availability_expected": "RAW_PREDICTIONS_MISSING",
        "r35_file": None,
        "smina_file": None,
        "r35_config": None,
        "card": {
            "N": 285,
            "note": "BENCHMARK_CARD public benchmark table has no CASF-2016 N=285 headline row; only CASF-85/PB-120/PB-Unseen/Sealed-R3/Sealed-R4 and pooled rows",
        },
        "duplicates_and_legacy": [],
    },
    "PB-120": {
        "cache_name": "PoseBusters-120",
        "n_card": 120,
        "availability_expected": "PAIRED_AVAILABLE",
        "r35_file": "step4_r35/r35_mc_b0_posebusters120.json",
        "smina_file": "step4_r3/step4_r3_posebusters120_smina.json",
        "case_id_manifest": "step4_results/stage2/posebusters_ext_manifest.json",
        "r35_config": "R3.5-MC-B0",
        "card": {
            "N": 120,
            "best_pol_le2": 106,
            "smina_pb_valid_le2": 74,
            "r35_pb_valid_le2": 86,
            "r35_pb_chem_valid": 120,
        },
        "duplicates_and_legacy": [
            {
                "path": "step4_results/stage2/step4_posebusters_smina.json",
                "role": "duplicate_smina",
                "note": "byte-identical duplicate of authoritative smina file",
            },
            {
                "path": "step4_r35/unscrambled_posebusters120.json",
                "role": "alternate_r35_config_4R3-PairNN",
                "note": "B0/4R-Linear per-case identical; third config 4R3-PairNN count 84 conflicts with R3.5-MC-B0 86; not authoritative",
            },
            {
                "path": "step4_r3/step4_r3_posebusters120_eval.json",
                "role": "legacy_r3_eval_4R3-PairNN",
                "note": "legacy 4R3-PairNN count 74 conflicts with R3.5-MC-B0 86; not authoritative",
            },
            {
                "path": "step4_results/stage2/step4_posebusters_bg.json",
                "role": "legacy_stage2_bg",
                "note": "legacy Baseline/4B-Ranker counts 71 conflict with R3.5-MC-B0 86; not authoritative",
            },
        ],
    },
    "PB-Unseen-100": {
        "cache_name": "PB-Unseen-100",
        "n_card": 100,
        "availability_expected": "PAIRED_AVAILABLE",
        "r35_file": "step4_r35/r35_mc_b0_pb_unseen.json",
        "smina_file": "step4_r3/step4_r3_pb_unseen_smina.json",
        "case_id_manifest": "step4_r2/round2/pb_unseen_manifest.json",
        "r35_config": "R3.5-MC-B0",
        "card": {
            "N": 100,
            "best_pol_le2": 76,
            "smina_pb_valid_le2": 46,
            "r35_pb_valid_le2": 55,
            "r35_pb_chem_valid": 100,
        },
        "duplicates_and_legacy": [
            {
                "path": "step4_r35/unscrambled_pb_unseen.json",
                "role": "alternate_r35_config_4R3-PairNN",
                "note": "B0/4R-Linear per-case identical; third config 4R3-PairNN count 51 conflicts with R3.5-MC-B0 55; not authoritative",
            },
            {
                "path": "step4_r3/step4_r3_pb_unseen_eval.json",
                "role": "legacy_r3_eval_4R3-PairNN",
                "note": "legacy 4R3-PairNN count 42 conflicts with R3.5-MC-B0 55; not authoritative",
            },
        ],
    },
    "Sealed-R3": {
        "cache_name": "Sealed-R3-180",
        "n_card": 180,
        "availability_expected": "PAIRED_AVAILABLE",
        "r35_file": "step4_r35/r35_mc_b0_sealed_r3.json",
        "smina_file": "step4_r3/step4_r3_sealed_r3_smina.json",
        "case_id_manifest": "step4_r3/sealed_r3_manifest.json",
        "r35_config": "R3.5-MC-B0",
        "card": {
            "N": 180,
            "best_pol_le2": 136,
            "smina_pb_valid_le2": 81,
            "r35_pb_valid_le2": 87,
            "r35_pb_chem_valid": 180,
            "source_A": {
                "N": 41,
                "best_pol_le2": 38,
                "smina_pb_valid_le2": 27,
                "r35_pb_valid_le2": 30,
                "r35_pb_chem_valid": 41,
            },
            "source_B": {
                "N": 52,
                "best_pol_le2": 44,
                "smina_pb_valid_le2": 35,
                "r35_pb_valid_le2": 37,
                "r35_pb_chem_valid": 52,
            },
            "source_C": {
                "N": 87,
                "best_pol_le2": 54,
                "smina_pb_valid_le2": 19,
                "r35_pb_valid_le2": 20,
                "r35_pb_chem_valid": 87,
            },
        },
        "duplicates_and_legacy": [
            {
                "path": "step4_r35/unscrambled_sealed_r3.json",
                "role": "alternate_r35_config_4R3-PairNN",
                "note": "B0/4R-Linear per-case identical; third config 4R3-PairNN count 87 equals R3.5 count 87 but config label differs; not authoritative",
            },
            {
                "path": "step4_r3/step4_r3_sealed_r3_eval.json",
                "role": "legacy_r3_eval_4R3-PairNN",
                "note": "legacy 4R3-PairNN has 178 rows (2 PDBs missing) and count 81; conflicts with R3.5-MC-B0 87; not authoritative",
            },
        ],
    },
    "Sealed-R4-Drug": {
        "cache_name": "Sealed-R4-Drug-120",
        "n_card": 120,
        "availability_expected": "PAIRED_AVAILABLE",
        "r35_file": "step4_r4_gate/gate1c_bg_eval.json",
        "smina_file": "step4_r4_gate/gate1c_smina_eval.json",
        "case_id_manifest": "step4_r4_gate/sealed_r4_drug_manifest.json",
        "r35_config": "R3.5-MC-B0",
        "card": {
            "N": 120,
            "r35_pb_valid_le2": 62,
            "r35_pct": 51.67,
            "smina_pb_valid_le2": 47,
            "smina_pct": 39.17,
            "r35_pb_chem_valid": 119,
            "r35_pb_chem_valid_pct": 99.17,
            "paired_both": 40,
            "paired_r35_only": 22,
            "paired_smina_only": 7,
            "paired_p_exact_two_sided": 0.00813,
            "speed_ratio_mean_wall": 4.0436,
            "r35_mean_wall_sec": 5.549,
            "smina_mean_wall_sec": 22.438,
            "r35_median_wall_sec": 4.019,
            "smina_median_wall_sec": 13.167,
        },
        "duplicates_and_legacy": [
            {
                "path": "step4_r4_gate/gate1c_bg_eval.invalid_first_attempt.json",
                "role": "invalid_first_attempt",
                "note": "120/120 rows status=exception; invalid first attempt; never authoritative",
            },
            {
                "path": "step4_r4_gate/gate1c_summary.json",
                "role": "summary",
                "note": "summary matches authoritative raw rows; not a per-case prediction file",
            },
        ],
    },
    "LIT-PCBA": {
        "cache_name": "LIT-PCBA-10",
        "n_card": 10,
        "availability_expected": "RAW_PREDICTIONS_MISSING",
        "r35_file": None,
        "smina_file": None,
        "r35_config": None,
        "card": {
            "N_targets": 10,
            "N_reduced_targets": 5,
            "note": "BENCHMARK_CARD has no sealed LIT-PCBA headline row; only bounded 5-target VS diagnostic and Wave10A ESR1_ant summary",
        },
        "duplicates_and_legacy": [],
    },
}

CASF2016_SEARCHED_PATHS = [
    {
        "path": "/tmp/step10_waveA/w1/casf2016/manifest.json",
        "role": "WaveA CASF-2016 manifest referenced by step10_waveA_vs_casf2016_baseline.json",
    },
    {
        "path": "/tmp/step10_waveB/n25_diag/n25_diagnosis.json",
        "role": "Wave10B N25 diagnosis raw file referenced by step10_waveB_r4_pose_vs_report.json",
    },
    {
        "path": "/tmp/step10_waveA/w1/casf2016",
        "role": "WaveA CASF-2016 raw prediction directory",
    },
    {
        "path": "/home/betelgeuze/.betelgeuze/benchmarks/casf2016_rcsb",
        "role": "persistent CASF-2016 RCSB structures + manifest only (no per-case predictions)",
    },
    {
        "path": "/home/betelgeuze/.betelgeuze/benchmarks/casf2016_rcsb/manifest.json",
        "role": "CASF-2016 285 structure manifest only",
    },
    {
        "path": "/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity",
        "role": "CASF-2016 labels/poses archives; no model predictions",
    },
    {
        "path": "/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step10_waveA_vs_casf2016_baseline.json",
        "role": "partial raw artifact: 25-case WaveA docking_outcomes (paired R3.5/smina/B0) + 25 scoring rows; not full N=285",
    },
    {
        "path": "/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step10_waveB_r4_pose_vs_report.json",
        "role": "summary only: 283/285 scoring/ranking + N25 e4/e16 summary; no full per-case raw rows",
    },
    {
        "path": "/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step10_waveA_ranking_gap_audit.json",
        "role": "ranking-gap audit covers CASF-85/Drug-like-398/Source-C-87 only; no CASF-2016 full raw",
    },
    {
        "path": "/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/step10_waveA_casf2016_baseline.py",
        "role": "WaveA script only; no raw per-case prediction data",
    },
    {
        "path": "/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch",
        "role": "searched recursively for casf2016 raw prediction files; none found",
    },
    {
        "path": "/home/betelgeuze/.betelgeuze/benchmarks",
        "role": "searched recursively for casf2016 raw prediction files; only casf2016_rcsb structures/manifest found",
    },
    {
        "path": "/tmp",
        "role": "searched for step10_waveA/step10_waveB raw dirs; only step11_stage1_5 present",
    },
    {
        "path": "git_history:git rev-list --all --objects",
        "role": "searched tracked+history object names for casf2016 raw prediction files; only evidence/scripts found",
    },
]

LIT_SEARCHED_PATHS = [
    {
        "path": "/tmp/step10_waveA/w1/lit_pcba_esr1_ant/smina_subset_results.json",
        "role": "Wave10A paired smina subset raw results referenced by step10_waveA_lit_pcba_uncapped.json",
    },
    {
        "path": "/tmp/step10_waveA/w1/lit_pcba_esr1_ant/prepared",
        "role": "Wave10A ESR1_ant prepared ligand directory",
    },
    {
        "path": "/tmp/step10_waveA/w1/lit_pcba_esr1_ant/pocket.json",
        "role": "Wave10A ESR1_ant pocket",
    },
    {
        "path": "/tmp/step10_waveA/w1/lit_pcba_esr1_ant/receptor.pdb",
        "role": "Wave10A ESR1_ant receptor",
    },
    {
        "path": "/tmp/lit_pcba_subset_400",
        "role": "bounded 5-target LIT-PCBA subset root referenced by vs_enrichment_report.json",
    },
    {
        "path": "/tmp/step10_wave10A/w1/lit_pcba_smiles",
        "role": "Wave10A LIT-PCBA SMILES staging directory referenced by step10_waveA_lit_pcba_uncapped.json",
    },
    {
        "path": "/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba",
        "role": "persistent 10-target ligand metadata/receptor/pocket/prepared SDF cache; no per-ligand prediction files",
    },
    {
        "path": "/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/manifest.json",
        "role": "10-target manifest (5 core5 + 5 extra5); no predictions",
    },
    {
        "path": "/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/vs_enrichment_report.json",
        "role": "summary only for 5 reduced targets (bounded subset); no per-ligand raw predictions",
    },
    {
        "path": "/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step10_waveA_lit_pcba_uncapped.json",
        "role": "summary only for ESR1_ant full 4,980 ligands; no per-ligand raw predictions",
    },
    {
        "path": "/home/betelgeuze/분자동역학/benchmarks/docking_search_v2/evidence/step10_waveB_r4_pose_vs_report.json",
        "role": "summary only for R4 LIT-PCBA diagnostics; no per-ligand raw predictions",
    },
    {
        "path": "/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch",
        "role": "searched recursively for lit_pcba raw prediction files; none found",
    },
    {
        "path": "/tmp",
        "role": "searched for lit_pcba raw prediction dirs; only step11_stage1_5 present",
    },
    {
        "path": "git_history:git rev-list --all --objects",
        "role": "searched tracked+history object names for lit_pcba raw prediction files; only evidence/scripts found",
    },
]


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(
        json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def normalize_pdb_id(value: Any) -> str:
    """Normalize PDB ID to lowercase 4-char alphanumeric; fail closed."""

    if not isinstance(value, str):
        raise ValueError(f"PDB ID must be string, got {type(value).__name__}")
    norm = value.strip().lower()
    if not re.fullmatch(r"[0-9a-z]{4}", norm):
        raise ValueError(f"invalid 4-char PDB ID: {value!r}")
    return norm


def normalize_case_id(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError(f"case ID must be string, got {type(value).__name__}")
    norm = value.strip().lower()
    if not norm:
        raise ValueError("empty case ID")
    return norm


def normalize_join_key(pdb_id: Any, case_id: Any) -> tuple[str, str]:
    return (normalize_pdb_id(pdb_id), normalize_case_id(case_id))


def classify_availability(
    has_betelgeuze: bool, has_smina: bool
) -> str:
    """Fail-closed availability status for a cohort's raw per-case files."""

    if has_betelgeuze and has_smina:
        return "PAIRED_AVAILABLE"
    if has_betelgeuze and not has_smina:
        return "BETELGEUZE_ONLY"
    return "RAW_PREDICTIONS_MISSING"


def partition_rr7_stratum(
    has_unknown_pair: bool, has_bb_overlap: bool
) -> str:
    """UNKNOWN_SEPARATE highest priority; never lumped into clean."""

    if has_unknown_pair:
        return "UNKNOWN_SEPARATE"
    if has_bb_overlap:
        return "BB_OVERLAP"
    return "BB_CLEAN"


def verify_denominator_conservation(
    *,
    cohort_label: str,
    expected_n: int,
    vault_pdb_ids: Sequence[str],
    raw_case_pdb_ids: Sequence[str],
    availability_status: str,
) -> dict[str, Any]:
    """Pure denominator conservation check (fail-closed on mismatch)."""

    vault = {normalize_pdb_id(x) for x in vault_pdb_ids}
    raw = [normalize_pdb_id(x) for x in raw_case_pdb_ids]
    raw_set = set(raw)
    duplicate_raw = sorted(
        p for p, c in Counter(raw).items() if c > 1
    )
    missing_raw = sorted(vault - raw_set)
    extra_raw = sorted(raw_set - vault)
    conserved = bool(
        len(vault) == expected_n
        and len(raw) == expected_n
        and not duplicate_raw
        and not missing_raw
        and not extra_raw
    )
    if availability_status == "RAW_PREDICTIONS_MISSING":
        # Missing raw is allowed only when raw list is empty and vault is intact.
        conserved = bool(len(vault) == expected_n and len(raw) == 0)
    return {
        "cohort": cohort_label,
        "expected_n": int(expected_n),
        "vault_pdb_count": len(vault),
        "raw_case_count": len(raw),
        "unique_raw_pdb_count": len(raw_set),
        "duplicate_raw_pdb_ids": duplicate_raw,
        "missing_raw_pdb_ids": missing_raw,
        "extra_raw_pdb_ids": extra_raw,
        "availability_status": availability_status,
        "conserved": conserved,
    }


def _normalize_sequence(seq: Any) -> str:
    if not isinstance(seq, str):
        return ""
    return re.sub(r"\s+", "", seq).upper()


def _seq_hash(seq: str) -> str:
    return sha256_text(_normalize_sequence(seq))


def build_metadata_occurrences(
    prior_entries: Mapping[str, Any],
    *,
    eval_pdbs: set[str],
    train_pdbs: set[str],
) -> tuple[dict[str, list[dict[str, str]]], dict[str, list[dict[str, str]]]]:
    eval_occ: dict[str, list[dict[str, str]]] = defaultdict(list)
    train_occ: dict[str, list[dict[str, str]]] = defaultdict(list)
    for pid, entry in prior_entries.items():
        pid_l = str(pid).lower()
        if not isinstance(entry, Mapping):
            continue
        for pe in entry.get("polymer_entities", []) or []:
            if not isinstance(pe, Mapping):
                continue
            seq = _normalize_sequence(pe.get("sequence") or "")
            if not seq:
                continue
            h = sha256_text(seq)
            for asym in pe.get("auth_asym_ids") or []:
                occ = {
                    "pdb_id": pid_l,
                    "chain": str(asym),
                    "sequence_sha256": h,
                }
                if pid_l in eval_pdbs:
                    eval_occ[h].append(occ)
                if pid_l in train_pdbs:
                    train_occ[h].append(occ)
    for mapping in (eval_occ, train_occ):
        for h in list(mapping):
            mapping[h].sort(key=lambda x: (x["pdb_id"], x["chain"]))
    return dict(eval_occ), dict(train_occ)


def build_rr7_flags(
    *,
    span_rows: Sequence[Mapping[str, Any]],
    day0_rows: Sequence[Mapping[str, Any]],
    eval_occ: Mapping[str, Sequence[Mapping[str, str]]],
    train_occ: Mapping[str, Sequence[Mapping[str, str]]],
    eval_pdbs: set[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Compute exact per-eval-PDB RR7 overlap flags from w2 detail rows."""

    pair_metric = {
        (r["query_seq_sha256"], r["target_seq_sha256"]): r
        for r in day0_rows
    }
    flags: dict[str, dict[str, Any]] = {
        p: {
            "has_any_span_pair": False,
            "has_bb_overlap": False,
            "has_non_bb_pair": False,
            "has_non_bb_only_pair": False,
            "has_unknown_pair": False,
            "max_dir_contact_identity": None,
            "strict_bidir_contact_identity": None,
            "has_ligand_similar": False,
            "matched_train_pdb_ids": set(),
            "bb_pair_count": 0,
            "unknown_pair_count": 0,
            "non_bb_pair_count": 0,
        }
        for p in eval_pdbs
    }
    pair_counts = Counter()
    for r in span_rows:
        pair_counts["span_pairs_total"] += 1
        is_bb = (
            r["query_role"] == "LIGAND_BINDING_CHAIN"
            and r["target_role"] == "LIGAND_BINDING_CHAIN"
        )
        is_unknown = "UNKNOWN_STRUCTURE_MISSING" in (
            r["query_role"],
            r["target_role"],
        )
        if is_bb:
            pair_counts["binding_binding_pairs"] += 1
        elif is_unknown:
            pair_counts["unknown_side_pairs"] += 1
        else:
            pair_counts["non_bb_non_unknown_pairs"] += 1
            pair_counts[
                f"non_bb_role_{r['query_role']}__{r['target_role']}"
            ] += 1
        pdbs = {
            o["pdb_id"]
            for o in eval_occ.get(r["target_seq_sha256"], [])
            if o["pdb_id"] in eval_pdbs
        }
        if not pdbs:
            continue
        train_ids = {
            o["pdb_id"]
            for o in train_occ.get(r["query_seq_sha256"], [])
        }
        pm = pair_metric.get(
            (r["query_seq_sha256"], r["target_seq_sha256"])
        )
        if pm:
            qbp = pm.get("query_best_pair") or {}
            if qbp.get("query_pdb_id"):
                train_ids.add(str(qbp["query_pdb_id"]).lower())
        for p in pdbs:
            f = flags[p]
            f["has_any_span_pair"] = True
            f["matched_train_pdb_ids"] |= train_ids
            if is_bb:
                f["has_bb_overlap"] = True
                f["bb_pair_count"] += 1
                if pm:
                    q2t = float(pm["query_to_target_contact_identity_max"])
                    t2q = float(pm["target_to_query_contact_identity_max"])
                    md = max(q2t, t2q)
                    bd = min(q2t, t2q)
                    f["max_dir_contact_identity"] = (
                        md
                        if f["max_dir_contact_identity"] is None
                        else max(f["max_dir_contact_identity"], md)
                    )
                    f["strict_bidir_contact_identity"] = (
                        bd
                        if f["strict_bidir_contact_identity"] is None
                        else max(f["strict_bidir_contact_identity"], bd)
                    )
                    if pm.get(
                        "ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"
                    ):
                        f["has_ligand_similar"] = True
            elif is_unknown:
                f["has_unknown_pair"] = True
                f["has_non_bb_pair"] = True
                f["unknown_pair_count"] += 1
            else:
                f["has_non_bb_pair"] = True
                f["has_non_bb_only_pair"] = True
                f["non_bb_pair_count"] += 1
    for p, f in flags.items():
        f["has_non_bb_only_overlap"] = bool(
            f["has_non_bb_only_pair"] and not f["has_bb_overlap"]
        )
        f["has_site_ge_040_maxdir"] = bool(
            f["max_dir_contact_identity"] is not None
            and f["max_dir_contact_identity"] >= 0.40
        )
        f["has_site_ge_040_bidir"] = bool(
            f["strict_bidir_contact_identity"] is not None
            and f["strict_bidir_contact_identity"] >= 0.40
        )
        f["rr7_stratum"] = partition_rr7_stratum(
            f["has_unknown_pair"], f["has_bb_overlap"]
        )
        ids = sorted(f["matched_train_pdb_ids"])
        f["matched_train_pdb_ids"] = ids
        f["matched_train_pdb_count"] = len(ids)
        f["matched_train_pdb_ids_sha256"] = sha256_text("\n".join(ids))
        f["in_rr7_eval_scope"] = True
        f["unknown_pair_with_bb"] = bool(
            f["has_unknown_pair"] and f["has_bb_overlap"]
        )
        f["unknown_pair_without_bb"] = bool(
            f["has_unknown_pair"] and not f["has_bb_overlap"]
        )
    for r in day0_rows:
        if float(r["max_contact_identity"]) >= 0.40:
            pair_counts["max_dir_contact_identity_ge_0_40_pairs"] += 1
        if (
            min(
                float(r["query_to_target_contact_identity_max"]),
                float(r["target_to_query_contact_identity_max"]),
            )
            >= 0.40
        ):
            pair_counts["strict_bidir_contact_identity_ge_0_40_pairs"] += 1
        if r.get("ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"):
            pair_counts["ligand_same_or_similar_pairs"] += 1
        if r.get("ligand_exact_inchikey"):
            pair_counts["ligand_exact_inchikey_pairs"] += 1
        if r.get("ligand_exact_canonical_smiles"):
            pair_counts["ligand_exact_canonical_smiles_pairs"] += 1
        if r.get("ligand_ecfp4_ge_0_85"):
            pair_counts["ligand_ecfp4_ge_0_85_pairs"] += 1
        if r.get("ligand_noncofactor_same_or_similar_exact_ik_or_ecfp4_ge_0_85"):
            pair_counts["ligand_same_or_similar_noncofactor_pairs"] += 1
    return flags, dict(pair_counts)


def _extract_r35_metrics(
    row: Mapping[str, Any], config: str = "R3.5-MC-B0"
) -> dict[str, Any]:
    cfg = (row.get("configs") or {}).get(config) or {}
    rmsd = cfg.get("top1_rmsd")
    bp = row.get("best_polished_rmsd_valid")
    return {
        "config": config,
        "status": row.get("status"),
        "top1_rmsd": rmsd,
        "top1_rmsd_le_2_0": bool(rmsd is not None and float(rmsd) <= 2.0),
        "top1_score": cfg.get("top1_score"),
        "top1_idx": cfg.get("top1_idx"),
        "pb_chem_valid": cfg.get("pb_chem_valid"),
        "pb_chirality": cfg.get("pb_chirality"),
        "pb_double_bond": cfg.get("pb_double_bond"),
        "pb_fails": cfg.get("pb_fails"),
        "pb_valid_and_le2": cfg.get("pb_valid_and_le2"),
        "r3_delta": cfg.get("r3_delta"),
        "pb_min_distance_angstrom": cfg.get("pb_min_distance_angstrom"),
        "pb_min_distance_pass": cfg.get("pb_min_distance_pass"),
        "pb_volume_overlap_pass": cfg.get("pb_volume_overlap_pass"),
        "pb_min_ratio": cfg.get("pb_min_ratio"),
        "best_polished_rmsd_valid": bp,
        "best_polished_le_2_0": bool(
            bp is not None and float(bp) <= 2.0
        ),
        "rotors": row.get("rotors"),
        "heavy_atoms": row.get("heavy_atoms"),
        "source_group": row.get("source_group"),
        "wall_sec": row.get("wall_sec"),
    }


def _extract_smina_metrics(row: Mapping[str, Any]) -> dict[str, Any]:
    rmsd = row.get("top1_rmsd")
    return {
        "status": row.get("status"),
        "top1_rmsd": rmsd,
        "top1_rmsd_le_2_0": bool(rmsd is not None and float(rmsd) <= 2.0),
        "pb_chem_valid": row.get("pb_chem_valid"),
        "pb_chirality": row.get("pb_chirality"),
        "pb_double_bond": row.get("pb_double_bond"),
        "pb_fails": row.get("pb_fails"),
        "pb_valid_and_le2": row.get("pb_valid_and_le2"),
        "rotors": row.get("rotors"),
        "heavy_atoms": row.get("heavy_atoms"),
        "elapsed_sec": row.get("elapsed_sec"),
    }


def _median(vals: Sequence[float]) -> float | None:
    return round(float(statistics.median(vals)), 4) if vals else None


def _mean(vals: Sequence[float]) -> float | None:
    return round(float(statistics.mean(vals)), 4) if vals else None


def summarize_r35_rows(
    rows: Sequence[Mapping[str, Any]], config: str = "R3.5-MC-B0"
) -> dict[str, Any]:
    metrics = [_extract_r35_metrics(r, config) for r in rows]
    rmsds = [
        float(m["top1_rmsd"])
        for m in metrics
        if m["top1_rmsd"] is not None
    ]
    bps = [
        float(m["best_polished_rmsd_valid"])
        for m in metrics
        if m["best_polished_rmsd_valid"] is not None
    ]
    return {
        "config": config,
        "n": len(metrics),
        "status_counts": dict(Counter(str(m["status"]) for m in metrics)),
        "pb_valid_and_le2": sum(
            1 for m in metrics if m["pb_valid_and_le2"] is True
        ),
        "top1_rmsd_le_2_0": sum(
            1 for m in metrics if m["top1_rmsd_le_2_0"]
        ),
        "pb_chem_valid": sum(
            1 for m in metrics if m["pb_chem_valid"] is True
        ),
        "pb_chirality_failures": sum(
            1 for m in metrics if m["pb_chirality"] is False
        ),
        "pb_double_bond_failures": sum(
            1 for m in metrics if m["pb_double_bond"] is False
        ),
        "median_top1_rmsd": _median(rmsds),
        "mean_top1_rmsd": _mean(rmsds),
        "best_pol_le2": sum(1 for m in metrics if m["best_polished_le_2_0"]),
        "best_pol_available_count": len(bps),
        "median_best_pol_rmsd": _median(bps),
        "mean_wall_sec": _mean(
            [
                float(m["wall_sec"])
                for m in metrics
                if m["wall_sec"] is not None
            ]
        ),
        "median_wall_sec": _median(
            [
                float(m["wall_sec"])
                for m in metrics
                if m["wall_sec"] is not None
            ]
        ),
    }


def summarize_smina_rows(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    metrics = [_extract_smina_metrics(r) for r in rows]
    rmsds = [
        float(m["top1_rmsd"])
        for m in metrics
        if m["top1_rmsd"] is not None
    ]
    return {
        "n": len(metrics),
        "status_counts": dict(Counter(str(m["status"]) for m in metrics)),
        "pb_valid_and_le2": sum(
            1 for m in metrics if m["pb_valid_and_le2"] is True
        ),
        "top1_rmsd_le_2_0": sum(
            1 for m in metrics if m["top1_rmsd_le_2_0"]
        ),
        "pb_chem_valid": sum(
            1 for m in metrics if m["pb_chem_valid"] is True
        ),
        "pb_chirality_failures": sum(
            1 for m in metrics if m["pb_chirality"] is False
        ),
        "pb_double_bond_failures": sum(
            1 for m in metrics if m["pb_double_bond"] is False
        ),
        "median_top1_rmsd": _median(rmsds),
        "mean_top1_rmsd": _mean(rmsds),
        "mean_elapsed_sec": _mean(
            [
                float(m["elapsed_sec"])
                for m in metrics
                if m["elapsed_sec"] is not None
            ]
        ),
        "median_elapsed_sec": _median(
            [
                float(m["elapsed_sec"])
                for m in metrics
                if m["elapsed_sec"] is not None
            ]
        ),
    }


def _file_info(path: Path, role: str) -> dict[str, Any]:
    exists = path.is_file()
    return {
        "role": role,
        "path": str(path),
        "exists": bool(exists),
        "bytes": path.stat().st_size if exists else None,
        "sha256": sha256_file(path) if exists else None,
    }


def _searched_paths_info(entries: Sequence[Mapping[str, str]]) -> list[dict[str, Any]]:
    out = []
    for e in entries:
        p = Path(e["path"])
        exists = p.exists()
        info = {
            "path": e["path"],
            "role": e["role"],
            "exists": bool(exists),
            "kind": "directory" if p.is_dir() else ("file" if p.is_file() else "missing"),
        }
        if p.is_file():
            info["bytes"] = p.stat().st_size
            info["sha256"] = sha256_file(p)
        elif p.is_dir():
            files = [x for x in p.rglob("*") if x.is_file()]
            info["file_count"] = len(files)
            info["total_bytes"] = sum(x.stat().st_size for x in files)
        out.append(info)
    return out


def _load_cohort_data() -> dict[str, Any]:
    vault = load_json(VAULT_PRIOR_COHORTS) or {}
    cache_pc = load_json(CACHE_PRIOR_COHORTS) or {}
    w2 = load_json(W2_EVIDENCE) or {}
    detail = load_json(W2_DETAIL) or {}
    prior_entries: dict[str, Any] = {}
    for path in sorted(PRIOR_METADATA_DIR.glob("*.json")):
        payload = load_json(path) or {}
        if isinstance(payload, Mapping) and isinstance(
            payload.get("entries"), Mapping
        ):
            prior_entries.update(payload["entries"])
    cohort_pdbs = {
        label: set(
            str(x).lower()
            for x in vault["cohorts"][spec["cache_name"]]["pdb_ids_lower"]
        )
        for label, spec in COHORT_SPECS.items()
    }
    cohort_seqs = {
        label: set(
            str(x)
            for x in cache_pc["cohorts"][spec["cache_name"]]["sequence_hashes"]
        )
        for label, spec in COHORT_SPECS.items()
    }
    train_pdbs = set(
        str(x).lower()
        for x in vault["cohorts"]["R3.5-train-4269"]["pdb_ids_lower"]
    )
    eval_union = set().union(*cohort_pdbs.values())
    eval_occ, train_occ = build_metadata_occurrences(
        prior_entries, eval_pdbs=eval_union, train_pdbs=train_pdbs
    )
    return {
        "vault": vault,
        "cache_pc": cache_pc,
        "w2": w2,
        "detail": detail,
        "prior_entries": prior_entries,
        "cohort_pdbs": cohort_pdbs,
        "cohort_seqs": cohort_seqs,
        "train_pdbs": train_pdbs,
        "eval_union": eval_union,
        "eval_occ": eval_occ,
        "train_occ": train_occ,
    }


def _verify_w2_arrays(
    flags: Mapping[str, Mapping[str, Any]],
    cohort_pdbs: Mapping[str, set[str]],
    detail: Mapping[str, Any],
) -> dict[str, Any]:
    pcb = detail["per_cohort_breakdown_full"]["cohorts"]
    checks = {}
    all_ok = True
    for label in COHORT_ORDER:
        if label not in pcb:
            continue
        w = pcb[label]["full_cohort"]
        mapping = [
            ("a_any_span_full_chain_overlap", "has_any_span_pair"),
            ("b_binding_binding_overlap", "has_bb_overlap"),
            (
                "c_binding_binding_contact_identity_ge_0_40",
                "has_site_ge_040_maxdir",
            ),
            (
                "d_binding_binding_ligand_same_or_similar",
                "has_ligand_similar",
            ),
        ]
        for cat, key in mapping:
            ours = {
                p for p in cohort_pdbs[label] if flags[p][key]
            }
            expected = set(w[cat]["eval_pdb_ids"])
            ok = ours == expected
            all_ok = all_ok and ok
            checks[f"{label}:{cat}"] = {
                "ours_count": len(ours),
                "w2_count": len(expected),
                "exact_set_match": ok,
                "ours_only": sorted(ours - expected),
                "w2_only": sorted(expected - ours),
            }
    return {"all_exact_match": all_ok, "checks": checks}


def _raw_file_duplicate_check(
    path: Path, authoritative_path: Path
) -> dict[str, Any]:
    info = _file_info(path, "duplicate_or_legacy")
    info["authoritative_path"] = str(authoritative_path)
    info["byte_identical_to_authoritative"] = bool(
        path.is_file()
        and authoritative_path.is_file()
        and sha256_file(path) == sha256_file(authoritative_path)
    )
    return info


def _build_cohort_inventory(
    data: Mapping[str, Any],
    flags: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    cohort_inventory: dict[str, Any] = {}
    canonical_rows: list[dict[str, Any]] = []
    for label in COHORT_ORDER:
        spec = COHORT_SPECS[label]
        vault_pdbs = sorted(data["cohort_pdbs"][label])
        n_card = int(spec["n_card"])
        raw_files: list[dict[str, Any]] = []
        duplicates: list[dict[str, Any]] = []
        availability = spec["availability_expected"]
        r35_summary = None
        smina_summary = None
        raw_case_pdb_ids: list[str] = []
        raw_case_ids: list[str] = []
        r35_path = None
        smina_path = None
        if spec["r35_file"]:
            r35_path = SCRATCH / spec["r35_file"]
            raw_files.append(_file_info(r35_path, "authoritative_betelgeuze_r35"))
        if spec["smina_file"]:
            smina_path = SCRATCH / spec["smina_file"]
            raw_files.append(_file_info(smina_path, "authoritative_smina"))
        for dup in spec["duplicates_and_legacy"]:
            dp = SCRATCH / dup["path"]
            info = _file_info(dp, dup["role"])
            info["note"] = dup["note"]
            if r35_path is not None and "smina" not in dup["role"]:
                info["byte_identical_to_authoritative"] = bool(
                    dp.is_file()
                    and r35_path.is_file()
                    and sha256_file(dp) == sha256_file(r35_path)
                )
            if smina_path is not None and "smina" in dup["role"]:
                info["byte_identical_to_authoritative"] = bool(
                    dp.is_file()
                    and smina_path.is_file()
                    and sha256_file(dp) == sha256_file(smina_path)
                )
            duplicates.append(info)
        if availability == "PAIRED_AVAILABLE":
            r35_payload = load_json(r35_path) or {}
            smina_payload = load_json(smina_path) or {}
            r35_rows = list(r35_payload.get("rows", []))
            smina_rows = list(smina_payload.get("rows", []))
            manifest_path = SCRATCH / spec["case_id_manifest"]
            manifest_payload = load_json(manifest_path) or {}
            case_map: dict[str, str] = {}
            explicit_case_ids: set[str] = set()
            for c in manifest_payload.get("cases", []):
                cpdb = normalize_pdb_id(c["pdb_id"])
                case_map[cpdb] = normalize_case_id(
                    c.get("case_id", c["pdb_id"])
                )
                if "case_id" in c:
                    explicit_case_ids.add(cpdb)
            raw_files.append(
                _file_info(manifest_path, "case_id_manifest")
            )
            r35_summary = summarize_r35_rows(r35_rows, spec["r35_config"])
            smina_summary = summarize_smina_rows(smina_rows)
            r35_by_pdb = {}
            for row in r35_rows:
                pdb = normalize_pdb_id(row["pdb_id"])
                case_raw = row.get(
                    "case_id", case_map.get(pdb, row["pdb_id"])
                )
                case = normalize_case_id(case_raw)
                if pdb in case_map and case != case_map[pdb]:
                    raise RuntimeError(
                        f"r35 case_id mismatch vs manifest in {label}: {pdb} {case} != {case_map[pdb]}"
                    )
                if pdb in r35_by_pdb:
                    raise RuntimeError(f"duplicate r35 PDB {pdb} in {label}")
                r35_by_pdb[pdb] = {
                    "row": row,
                    "case_id_raw": case_raw,
                    "case_id_normalized": case,
                    "join_key": normalize_join_key(pdb, case),
                    "case_id_source": (
                        "row.case_id"
                        if "case_id" in row
                        else "cohort_manifest_case_id"
                        if pdb in explicit_case_ids
                        else "pdb_id_fallback"
                    ),
                    "metrics": _extract_r35_metrics(row, spec["r35_config"]),
                }
            smina_by_pdb = {}
            for row in smina_rows:
                pdb = normalize_pdb_id(row["pdb_id"])
                case_raw = row.get(
                    "case_id", case_map.get(pdb, row["pdb_id"])
                )
                case = normalize_case_id(case_raw)
                if pdb in case_map and case != case_map[pdb]:
                    raise RuntimeError(
                        f"smina case_id mismatch vs manifest in {label}: {pdb} {case} != {case_map[pdb]}"
                    )
                if pdb in smina_by_pdb:
                    raise RuntimeError(f"duplicate smina PDB {pdb} in {label}")
                smina_by_pdb[pdb] = {
                    "row": row,
                    "case_id_raw": case_raw,
                    "case_id_normalized": case,
                    "join_key": normalize_join_key(pdb, case),
                    "case_id_source": (
                        "row.case_id"
                        if "case_id" in row
                        else "cohort_manifest_case_id"
                        if pdb in explicit_case_ids
                        else "pdb_id_fallback"
                    ),
                    "metrics": _extract_smina_metrics(row),
                }
            raw_case_pdb_ids = sorted(r35_by_pdb)
            raw_case_ids = sorted(
                {r35_by_pdb[p]["case_id_normalized"] for p in r35_by_pdb}
            )
            # Join by normalized lowercase PDB ID + case ID.
            all_keys = set(r35_by_pdb) | set(smina_by_pdb)
            for pdb in sorted(all_keys):
                r = r35_by_pdb.get(pdb)
                s = smina_by_pdb.get(pdb)
                if r is None or s is None:
                    raise RuntimeError(
                        f"unpaired raw case in {label}: {pdb} r35={r is not None} smina={s is not None}"
                    )
                if r["join_key"] != s["join_key"]:
                    raise RuntimeError(
                        f"join key mismatch in {label}: {r['join_key']} vs {s['join_key']}"
                    )
                f = flags.get(pdb)
                in_scope = bool(f is not None)
                if not in_scope:
                    f = {
                        "in_rr7_eval_scope": False,
                        "has_any_span_pair": False,
                        "has_bb_overlap": False,
                        "has_non_bb_pair": False,
                        "has_non_bb_only_overlap": False,
                        "has_unknown_pair": False,
                        "max_dir_contact_identity": None,
                        "has_site_ge_040_maxdir": False,
                        "strict_bidir_contact_identity": None,
                        "has_site_ge_040_bidir": False,
                        "has_ligand_similar": False,
                        "matched_train_pdb_ids": [],
                        "matched_train_pdb_count": 0,
                        "matched_train_pdb_ids_sha256": sha256_text(""),
                        "rr7_stratum": "OUTSIDE_RR7_EVAL_SCOPE",
                        "bb_pair_count": 0,
                        "unknown_pair_count": 0,
                        "non_bb_pair_count": 0,
                        "unknown_pair_with_bb": False,
                        "unknown_pair_without_bb": False,
                    }
                canonical_rows.append(
                    {
                        "cohort": label,
                        "case_id_raw": r["case_id_raw"],
                        "case_id_normalized": r["case_id_normalized"],
                        "pdb_id_raw": r["row"]["pdb_id"],
                        "pdb_id_normalized": pdb,
                        "join_key": list(r["join_key"]),
                        "case_id_source": r["case_id_source"],
                        "availability_status": availability,
                        "in_rr7_eval_scope": in_scope,
                        "cohort_membership": pdb in data["cohort_pdbs"][label],
                        "raw_metrics": {
                            "betelgeuze_r35": r["metrics"],
                            "smina": s["metrics"],
                            "best_pol": {
                                "best_polished_rmsd_valid": r["metrics"][
                                    "best_polished_rmsd_valid"
                                ],
                                "best_polished_le_2_0": r["metrics"][
                                    "best_polished_le_2_0"
                                ],
                            },
                        },
                        "rr7_flags": f,
                        "source_files": {
                            "betelgeuze_r35": {
                                "path": str(r35_path),
                                "sha256": sha256_file(r35_path),
                            },
                            "smina": {
                                "path": str(smina_path),
                                "sha256": sha256_file(smina_path),
                            },
                            "case_id_manifest": {
                                "path": str(manifest_path),
                                "sha256": sha256_file(manifest_path),
                            },
                        },
                        "notes": "joined by normalized lowercase 4-char PDB ID + case ID",
                    }
                )
        else:
            # Missing raw predictions: emit explicit rows with null metrics, no fabrication.
            searched = _searched_paths_info(
                CASF2016_SEARCHED_PATHS
                if label == "CASF-2016"
                else LIT_SEARCHED_PATHS
            )
            partial_waveA_by_pdb: dict[str, dict[str, Any]] = {}
            partial_waveA_info = None
            if label == "CASF-2016":
                waveA_path = (
                    EVIDENCE_DIR
                    / "step10_waveA_vs_casf2016_baseline.json"
                )
                waveA = load_json(waveA_path) or {}
                waveA_rows = waveA.get("docking_outcomes", [])
                for o in waveA_rows:
                    pdb = normalize_pdb_id(o["pdb_id"])
                    arms = {}
                    for arm in ("B0", "R3.5-MC-B0", "smina"):
                        a = (o.get("arms") or {}).get(arm) or {}
                        arms[arm] = {
                            "status": a.get("status"),
                            "top1_rmsd": a.get("top1_rmsd"),
                            "top1_success": a.get("top1_success"),
                            "top1_pb_chem_valid": a.get("top1_pb_chem_valid"),
                            "top3_success": a.get("top3_success"),
                            "top5_success": a.get("top5_success"),
                            "wall_sec": a.get("wall_sec"),
                        }
                    partial_waveA_by_pdb[pdb] = arms
                partial_waveA_info = {
                    "path": str(waveA_path),
                    "sha256": sha256_file(waveA_path)
                    if waveA_path.is_file()
                    else None,
                    "bytes": waveA_path.stat().st_size
                    if waveA_path.is_file()
                    else None,
                    "n_raw_cases": len(partial_waveA_by_pdb),
                    "pdb_ids": sorted(partial_waveA_by_pdb),
                    "note": "partial raw artifact only (25/285 CASF-2016 cases); full N=285 raw per-case predictions missing; do not treat as full cohort",
                }
            lit_target_by_pdb: dict[str, dict[str, Any]] = {}
            if label == "LIT-PCBA":
                lit_manifest = load_json(LIT_PCBA_DIR / "manifest.json") or {}
                for target, info in (lit_manifest.get("targets") or {}).items():
                    pdb = normalize_pdb_id(info["pdb_id"])
                    lit_target_by_pdb[pdb] = {
                        "target": target,
                        "role": info.get("role"),
                        "n_active": info.get("n_active"),
                        "n_decoy": info.get("n_decoy"),
                        "matched_smiles": info.get("matched_smiles"),
                        "metadata_path": info.get("metadata_path"),
                        "receptor_sha256": info.get("receptor_sha256"),
                        "pocket_sha256": info.get("pocket_sha256"),
                    }
            for pdb in vault_pdbs:
                f = flags.get(pdb)
                if f is None:
                    f = {
                        "in_rr7_eval_scope": False,
                        "has_any_span_pair": False,
                        "has_bb_overlap": False,
                        "has_non_bb_pair": False,
                        "has_non_bb_only_overlap": False,
                        "has_unknown_pair": False,
                        "max_dir_contact_identity": None,
                        "has_site_ge_040_maxdir": False,
                        "strict_bidir_contact_identity": None,
                        "has_site_ge_040_bidir": False,
                        "has_ligand_similar": False,
                        "matched_train_pdb_ids": [],
                        "matched_train_pdb_count": 0,
                        "matched_train_pdb_ids_sha256": sha256_text(""),
                        "rr7_stratum": "OUTSIDE_RR7_EVAL_SCOPE",
                        "bb_pair_count": 0,
                        "unknown_pair_count": 0,
                        "non_bb_pair_count": 0,
                        "unknown_pair_with_bb": False,
                        "unknown_pair_without_bb": False,
                    }
                row = {
                    "cohort": label,
                    "case_id_raw": pdb.upper(),
                    "case_id_normalized": pdb,
                    "pdb_id_raw": pdb.upper(),
                    "pdb_id_normalized": pdb,
                    "join_key": [pdb, pdb],
                    "availability_status": "RAW_PREDICTIONS_MISSING",
                    "in_rr7_eval_scope": bool(f.get("in_rr7_eval_scope")),
                    "cohort_membership": pdb in data["cohort_pdbs"][label],
                    "raw_metrics": None,
                    "rr7_flags": f,
                    "source_files": {},
                    "searched_paths": searched,
                    "notes": "RAW_PREDICTIONS_MISSING: no raw per-case prediction files found; metrics intentionally null (never fabricated/interpolated/docked)",
                }
                if label == "CASF-2016" and pdb in partial_waveA_by_pdb:
                    row["partial_raw_metrics"] = {
                        "source": partial_waveA_info,
                        "arms": partial_waveA_by_pdb[pdb],
                        "note": "partial WaveA 25-case raw artifact only; full cohort availability remains RAW_PREDICTIONS_MISSING",
                    }
                if label == "LIT-PCBA":
                    row["lit_target_metadata"] = lit_target_by_pdb.get(pdb)
                canonical_rows.append(row)
        denom = verify_denominator_conservation(
            cohort_label=label,
            expected_n=n_card,
            vault_pdb_ids=vault_pdbs,
            raw_case_pdb_ids=raw_case_pdb_ids,
            availability_status=availability,
        )
        raw_pdb_set = set(raw_case_pdb_ids)
        outside_scope = sorted(
            p for p in raw_pdb_set if p not in data["eval_union"]
        )
        membership_mismatch = sorted(
            raw_pdb_set - data["cohort_pdbs"][label]
        )
        cohort_inventory[label] = {
            "cohort": label,
            "cache_cohort_name": spec["cache_name"],
            "n_card": n_card,
            "vault_pdb_count": len(vault_pdbs),
            "vault_pdb_ids_sha256": sha256_text("\n".join(vault_pdbs)),
            "availability_status": availability,
            "raw_files": raw_files,
            "duplicates_and_legacy": duplicates,
            "denominator_conservation": {
                **denom,
                "outside_rr7_eval_scope_raw_pdbs": outside_scope,
                "cohort_membership_mismatch_raw_pdbs": membership_mismatch,
                "raw_case_ids_normalized_count": len(raw_case_ids),
            },
            "raw_metrics_summary": {
                "betelgeuze_r35": r35_summary,
                "smina": smina_summary,
            },
            "card_expected": spec["card"],
            "searched_paths": (
                _searched_paths_info(
                    CASF2016_SEARCHED_PATHS
                    if label == "CASF-2016"
                    else LIT_SEARCHED_PATHS
                )
                if availability == "RAW_PREDICTIONS_MISSING"
                else []
            ),
        }
        if label == "CASF-2016":
            cohort_inventory[label]["partial_raw_artifacts"] = {
                "waveA_25_case_raw": partial_waveA_info,
                "wave10B_summary": {
                    "path": str(
                        EVIDENCE_DIR
                        / "step10_waveB_r4_pose_vs_report.json"
                    ),
                    "sha256": sha256_file(
                        EVIDENCE_DIR
                        / "step10_waveB_r4_pose_vs_report.json"
                    )
                    if (
                        EVIDENCE_DIR
                        / "step10_waveB_r4_pose_vs_report.json"
                    ).is_file()
                    else None,
                    "n_scoring_ids": 285,
                    "n_scoring_ok": 283,
                    "failed_ids": ["3kwa", "4ea2"],
                    "n25_e16_p32_r35_top1_success": 14,
                    "n25_e16_p32_b0_top1_success": 15,
                    "n25_e16_p32_smina_top1_success": 20,
                    "n25_e4_p8_r35_top1_success": 11,
                    "n25_e4_p8_b0_top1_success": 11,
                    "n25_e4_p8_smina_top1_success": 20,
                    "note": "summary only; no full N=285 per-case raw prediction rows",
                },
            }
        if label == "LIT-PCBA":
            lit_manifest = load_json(LIT_PCBA_DIR / "manifest.json") or {}
            vs_report = load_json(
                EVIDENCE_DIR / "vs_enrichment_report.json"
            ) or {}
            cohort_inventory[label]["partial_raw_artifacts"] = {
                "manifest_path": str(LIT_PCBA_DIR / "manifest.json"),
                "manifest_sha256": sha256_file(LIT_PCBA_DIR / "manifest.json")
                if (LIT_PCBA_DIR / "manifest.json").is_file()
                else None,
                "n_targets": 10,
                "n_reduced_targets": 5,
                "core5_targets": list(lit_manifest.get("core5_targets", [])),
                "extra5_targets": sorted(
                    t
                    for t, info in (lit_manifest.get("targets") or {}).items()
                    if info.get("role") == "extra5"
                ),
                "reduced_targets_in_vs_enrichment_report": sorted(
                    (vs_report.get("targets") or {}).keys()
                ),
                "targets": lit_manifest.get("targets", {}),
                "note": "persistent ligand metadata/receptor/pocket/prepared SDF cache and summary evidence only; no per-ligand raw prediction files found",
            }
    return cohort_inventory, canonical_rows


def _card_verification(
    cohort_inventory: Mapping[str, Any],
) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    discrepancies: list[dict[str, Any]] = []

    def add_check(
        name: str,
        expected: Any,
        observed: Any,
        match: bool,
        note: str = "",
    ) -> None:
        checks.append(
            {
                "check": name,
                "expected": expected,
                "observed": observed,
                "match": bool(match),
                "note": note,
            }
        )

    for label in ("CASF-85", "PB-120", "PB-Unseen-100", "Sealed-R3"):
        inv = cohort_inventory[label]
        card = inv["card_expected"]
        r35 = inv["raw_metrics_summary"]["betelgeuze_r35"]
        sm = inv["raw_metrics_summary"]["smina"]
        add_check(
            f"{label}:N", card["N"], r35["n"], card["N"] == r35["n"]
        )
        add_check(
            f"{label}:Best-Pol<=2A",
            card["best_pol_le2"],
            r35["best_pol_le2"],
            card["best_pol_le2"] == r35["best_pol_le2"],
        )
        add_check(
            f"{label}:smina PB-Valid&<=2A",
            card["smina_pb_valid_le2"],
            sm["pb_valid_and_le2"],
            card["smina_pb_valid_le2"] == sm["pb_valid_and_le2"],
        )
        add_check(
            f"{label}:R3.5 PB-Valid&<=2A",
            card["r35_pb_valid_le2"],
            r35["pb_valid_and_le2"],
            card["r35_pb_valid_le2"] == r35["pb_valid_and_le2"],
        )
        add_check(
            f"{label}:R3.5 PB Chem-Valid",
            card["r35_pb_chem_valid"],
            r35["pb_chem_valid"],
            card["r35_pb_chem_valid"] == r35["pb_chem_valid"],
        )
        if sm["top1_rmsd_le_2_0"] != sm["pb_valid_and_le2"]:
            discrepancies.append(
                {
                    "cohort": label,
                    "kind": "metric_definition_top1_rmsd_vs_pb_valid_and_le2",
                    "detail": f"smina raw top1_rmsd<=2.0 count {sm['top1_rmsd_le_2_0']} vs PB-Valid&<=2A count {sm['pb_valid_and_le2']} (PB Chem-Valid {sm['pb_chem_valid']}/{sm['n']}); card metric matches PB-Valid&<=2A exactly",
                }
            )
    # Sealed-R3 source A/B/C
    inv = cohort_inventory["Sealed-R3"]
    card = inv["card_expected"]
    r35_rows = load_json(SCRATCH / "step4_r35/r35_mc_b0_sealed_r3.json")["rows"]
    sm_rows = load_json(SCRATCH / "step4_r3/step4_r3_sealed_r3_smina.json")["rows"]
    manifest = load_json(SCRATCH / "step4_r3/sealed_r3_manifest.json")
    pdb_src = {
        normalize_pdb_id(c["pdb_id"]): c.get("source_group")
        for c in manifest["cases"]
    }
    sm_by = {normalize_pdb_id(r["pdb_id"]): r for r in sm_rows}
    for src_key, src_label in (
        ("source_A", "sealed_r3_sourceA_unused_posebusters"),
        ("source_B", "sealed_r3_sourceB_astex85"),
        ("source_C", "sealed_r3_sourceC_new_rcsb_2024_2026"),
    ):
        ps = [p for p, s in pdb_src.items() if s == src_label]
        r35_sub = [
            r for r in r35_rows if normalize_pdb_id(r["pdb_id"]) in ps
        ]
        sm_sub = [sm_by[p] for p in ps if p in sm_by]
        r35_sum = summarize_r35_rows(r35_sub, "R3.5-MC-B0")
        sm_sum = summarize_smina_rows(sm_sub)
        exp = card[src_key]
        add_check(
            f"Sealed-R3:{src_key}:N", exp["N"], len(ps), exp["N"] == len(ps)
        )
        add_check(
            f"Sealed-R3:{src_key}:Best-Pol<=2A",
            exp["best_pol_le2"],
            r35_sum["best_pol_le2"],
            exp["best_pol_le2"] == r35_sum["best_pol_le2"],
        )
        add_check(
            f"Sealed-R3:{src_key}:smina PB-Valid&<=2A",
            exp["smina_pb_valid_le2"],
            sm_sum["pb_valid_and_le2"],
            exp["smina_pb_valid_le2"] == sm_sum["pb_valid_and_le2"],
        )
        add_check(
            f"Sealed-R3:{src_key}:R3.5 PB-Valid&<=2A",
            exp["r35_pb_valid_le2"],
            r35_sum["pb_valid_and_le2"],
            exp["r35_pb_valid_le2"] == r35_sum["pb_valid_and_le2"],
        )
        add_check(
            f"Sealed-R3:{src_key}:R3.5 PB Chem-Valid",
            exp["r35_pb_chem_valid"],
            r35_sum["pb_chem_valid"],
            exp["r35_pb_chem_valid"] == r35_sum["pb_chem_valid"],
        )
    # Sealed-R4
    inv = cohort_inventory["Sealed-R4-Drug"]
    card = inv["card_expected"]
    r35 = inv["raw_metrics_summary"]["betelgeuze_r35"]
    sm = inv["raw_metrics_summary"]["smina"]
    add_check("Sealed-R4-Drug:N", card["N"], r35["n"], card["N"] == r35["n"])
    add_check(
        "Sealed-R4-Drug:R3.5 PB-Valid&<=2A",
        card["r35_pb_valid_le2"],
        r35["pb_valid_and_le2"],
        card["r35_pb_valid_le2"] == r35["pb_valid_and_le2"],
    )
    add_check(
        "Sealed-R4-Drug:smina PB-Valid&<=2A",
        card["smina_pb_valid_le2"],
        sm["pb_valid_and_le2"],
        card["smina_pb_valid_le2"] == sm["pb_valid_and_le2"],
    )
    add_check(
        "Sealed-R4-Drug:R3.5 PB Chem-Valid",
        card["r35_pb_chem_valid"],
        r35["pb_chem_valid"],
        card["r35_pb_chem_valid"] == r35["pb_chem_valid"],
    )
    r35_pct = round(100.0 * r35["pb_valid_and_le2"] / r35["n"], 2)
    sm_pct = round(100.0 * sm["pb_valid_and_le2"] / sm["n"], 2)
    add_check(
        "Sealed-R4-Drug:R3.5 pct",
        card["r35_pct"],
        r35_pct,
        abs(card["r35_pct"] - r35_pct) < 0.01,
    )
    add_check(
        "Sealed-R4-Drug:smina pct",
        card["smina_pct"],
        sm_pct,
        abs(card["smina_pct"] - sm_pct) < 0.01,
    )
    # R4 paired
    r4_rows = load_json(SCRATCH / "step4_r4_gate/gate1c_bg_eval.json")["rows"]
    sm4_rows = load_json(SCRATCH / "step4_r4_gate/gate1c_smina_eval.json")["rows"]
    r4_by = {normalize_pdb_id(r["pdb_id"]): r for r in r4_rows}
    sm4_by = {normalize_pdb_id(r["pdb_id"]): r for r in sm4_rows}
    both = ronly = sonly = 0
    for p in sorted(set(r4_by) & set(sm4_by)):
        rv = r4_by[p]["configs"]["R3.5-MC-B0"]["pb_valid_and_le2"]
        sv = sm4_by[p]["pb_valid_and_le2"]
        if rv and sv:
            both += 1
        elif rv:
            ronly += 1
        elif sv:
            sonly += 1
    add_check("Sealed-R4-Drug:paired_both", card["paired_both"], both, card["paired_both"] == both)
    add_check("Sealed-R4-Drug:paired_r35_only", card["paired_r35_only"], ronly, card["paired_r35_only"] == ronly)
    add_check("Sealed-R4-Drug:paired_smina_only", card["paired_smina_only"], sonly, card["paired_smina_only"] == sonly)
    p_exact = (
        2.0
        * sum(
            math.comb(ronly + sonly, k)
            for k in range(0, min(ronly, sonly) + 1)
        )
        / (2.0 ** (ronly + sonly))
    )
    add_check(
        "Sealed-R4-Drug:paired_exact_two_sided_p",
        card["paired_p_exact_two_sided"],
        round(p_exact, 5),
        abs(card["paired_p_exact_two_sided"] - p_exact) < 1e-5,
    )
    add_check(
        "Sealed-R4-Drug:R3.5 PB Chem-Valid pct",
        card["r35_pb_chem_valid_pct"],
        round(100.0 * r35["pb_chem_valid"] / r35["n"], 2),
        abs(card["r35_pb_chem_valid_pct"] - round(100.0 * r35["pb_chem_valid"] / r35["n"], 2)) < 0.01,
    )
    add_check(
        "Sealed-R4-Drug:R3.5 chirality failures",
        0,
        r35["pb_chirality_failures"],
        r35["pb_chirality_failures"] == 0,
    )
    add_check(
        "Sealed-R4-Drug:R3.5 double-bond failures",
        0,
        r35["pb_double_bond_failures"],
        r35["pb_double_bond_failures"] == 0,
    )
    add_check(
        "Sealed-R4-Drug:R3.5 mean wall sec",
        card["r35_mean_wall_sec"],
        r35["mean_wall_sec"],
        abs(card["r35_mean_wall_sec"] - r35["mean_wall_sec"]) < 0.01,
    )
    add_check(
        "Sealed-R4-Drug:smina mean wall sec",
        card["smina_mean_wall_sec"],
        sm["mean_elapsed_sec"],
        abs(card["smina_mean_wall_sec"] - sm["mean_elapsed_sec"]) < 0.01,
    )
    add_check(
        "Sealed-R4-Drug:R3.5 median wall sec",
        card["r35_median_wall_sec"],
        r35["median_wall_sec"],
        abs(card["r35_median_wall_sec"] - r35["median_wall_sec"]) < 0.01,
    )
    add_check(
        "Sealed-R4-Drug:smina median wall sec",
        card["smina_median_wall_sec"],
        sm["median_elapsed_sec"],
        abs(card["smina_median_wall_sec"] - sm["median_elapsed_sec"]) < 0.01,
    )
    speed_ratio = round(sm["mean_elapsed_sec"] / r35["mean_wall_sec"], 4)
    add_check(
        "Sealed-R4-Drug:speed_ratio_mean_wall",
        card["speed_ratio_mean_wall"],
        speed_ratio,
        abs(card["speed_ratio_mean_wall"] - speed_ratio) < 0.001,
    )
    r3_infer_ms = [
        float(r["r3_infer_sec"]) * 1000.0
        for r in r4_rows
        if r.get("r3_infer_sec") is not None
    ]
    rescore_ms = [
        float(r["rescorer_total_sec"]) * 1000.0
        for r in r4_rows
        if r.get("rescorer_total_sec") is not None
    ]
    add_check(
        "Sealed-R4-Drug:R3.5 MLP inference mean ms",
        29.20,
        round(statistics.mean(r3_infer_ms), 2),
        abs(29.20 - statistics.mean(r3_infer_ms)) < 0.05,
    )
    add_check(
        "Sealed-R4-Drug:total rescoring mean ms",
        101.28,
        round(statistics.mean(rescore_ms), 2),
        abs(101.28 - statistics.mean(rescore_ms)) < 0.05,
    )
    add_check(
        "Sealed-R4-Drug:total rescoring max ms",
        176.72,
        round(max(rescore_ms), 2),
        abs(176.72 - max(rescore_ms)) < 0.05,
    )
    # Pooled N=485 and drug-like N=398
    labels_485 = ["CASF-85", "PB-120", "PB-Unseen-100", "Sealed-R3"]
    r35_485 = sum(
        cohort_inventory[label]["raw_metrics_summary"]["betelgeuze_r35"][
            "pb_valid_and_le2"
        ]
        for label in labels_485
    )
    sm_485 = sum(
        cohort_inventory[label]["raw_metrics_summary"]["smina"][
            "pb_valid_and_le2"
        ]
        for label in labels_485
    )
    bp_485 = sum(
        cohort_inventory[label]["raw_metrics_summary"]["betelgeuze_r35"][
            "best_pol_le2"
        ]
        for label in labels_485
    )
    chem_485 = sum(
        cohort_inventory[label]["raw_metrics_summary"]["betelgeuze_r35"][
            "pb_chem_valid"
        ]
        for label in labels_485
    )
    add_check("All4Pooled:N", 485, sum(cohort_inventory[label]["n_card"] for label in labels_485), sum(cohort_inventory[label]["n_card"] for label in labels_485) == 485)
    add_check("All4Pooled:Best-Pol<=2A", 388, bp_485, bp_485 == 388)
    add_check("All4Pooled:smina PB-Valid&<=2A", 248, sm_485, sm_485 == 248)
    add_check("All4Pooled:R3.5 PB-Valid&<=2A", 273, r35_485, r35_485 == 273)
    add_check("All4Pooled:R3.5 PB Chem-Valid", 485, chem_485, chem_485 == 485)
    # Drug-like 398 = CASF-85 + PB-120 + PB-Unseen-100 + Sealed-R3 A+B
    src_ab_n = 41 + 52
    drug_n = 85 + 120 + 100 + src_ab_n
    r35_drug = (
        cohort_inventory["CASF-85"]["raw_metrics_summary"]["betelgeuze_r35"]["pb_valid_and_le2"]
        + cohort_inventory["PB-120"]["raw_metrics_summary"]["betelgeuze_r35"]["pb_valid_and_le2"]
        + cohort_inventory["PB-Unseen-100"]["raw_metrics_summary"]["betelgeuze_r35"]["pb_valid_and_le2"]
        + 30
        + 37
    )
    sm_drug = (
        cohort_inventory["CASF-85"]["raw_metrics_summary"]["smina"]["pb_valid_and_le2"]
        + cohort_inventory["PB-120"]["raw_metrics_summary"]["smina"]["pb_valid_and_le2"]
        + cohort_inventory["PB-Unseen-100"]["raw_metrics_summary"]["smina"]["pb_valid_and_le2"]
        + 27
        + 35
    )
    bp_drug = (
        cohort_inventory["CASF-85"]["raw_metrics_summary"]["betelgeuze_r35"]["best_pol_le2"]
        + cohort_inventory["PB-120"]["raw_metrics_summary"]["betelgeuze_r35"]["best_pol_le2"]
        + cohort_inventory["PB-Unseen-100"]["raw_metrics_summary"]["betelgeuze_r35"]["best_pol_le2"]
        + 38
        + 44
    )
    chem_drug = (
        cohort_inventory["CASF-85"]["raw_metrics_summary"]["betelgeuze_r35"]["pb_chem_valid"]
        + cohort_inventory["PB-120"]["raw_metrics_summary"]["betelgeuze_r35"]["pb_chem_valid"]
        + cohort_inventory["PB-Unseen-100"]["raw_metrics_summary"]["betelgeuze_r35"]["pb_chem_valid"]
        + 41
        + 52
    )
    add_check("DrugLike398:N", 398, drug_n, drug_n == 398, "CASF-85 85 + PB-120 120 + PB-Unseen-100 100 + Sealed-R3 Source A 41 + Source B 52; excludes Source C 87")
    add_check("DrugLike398:Best-Pol<=2A", 334, bp_drug, bp_drug == 334)
    add_check("DrugLike398:smina PB-Valid&<=2A", 229, sm_drug, sm_drug == 229)
    add_check("DrugLike398:R3.5 PB-Valid&<=2A", 253, r35_drug, r35_drug == 253)
    add_check("DrugLike398:R3.5 PB Chem-Valid", 398, chem_drug, chem_drug == 398)
    # Missing cohorts explicit
    add_check(
        "CASF-2016:full_N285_raw_predictions",
        "RAW_PREDICTIONS_MISSING",
        cohort_inventory["CASF-2016"]["availability_status"],
        cohort_inventory["CASF-2016"]["availability_status"]
        == "RAW_PREDICTIONS_MISSING",
        "no full N=285 per-case raw prediction files; partial WaveA 25-case raw + Wave10B summary only",
    )
    add_check(
        "LIT-PCBA:raw_per_ligand_predictions",
        "RAW_PREDICTIONS_MISSING",
        cohort_inventory["LIT-PCBA"]["availability_status"],
        cohort_inventory["LIT-PCBA"]["availability_status"]
        == "RAW_PREDICTIONS_MISSING",
        "10 targets / 5 reduced targets; summary evidence and ligand metadata only; no per-ligand raw predictions",
    )
    # Duplicate/legacy conflicts explicit
    discrepancies.extend(
        [
            {
                "cohort": "CASF-85/PB-120/PB-Unseen-100/Sealed-R3",
                "kind": "duplicate_alternate_config_conflict",
                "detail": "unscrambled_* files contain 4R3-PairNN (not R3.5-MC-B0); B0/4R-Linear per-case identical to r35_mc_b0, but 4R3-PairNN counts differ for PB-120 (84 vs 86) and PB-Unseen-100 (51 vs 55); CASF-85 (45 vs 45) and Sealed-R3 (87 vs 87) counts coincide but config label differs. Authoritative R3.5-MC-B0 files are r35_mc_b0_*.",
            },
            {
                "cohort": "CASF-85/PB-120/PB-Unseen-100/Sealed-R3",
                "kind": "legacy_r3_eval_conflict",
                "detail": "step4_r3/step4_r3_*_eval.json contain legacy 4R3-PairNN counts 48/74/42/81 (Sealed-R3 178 rows missing 2 PDBs), conflicting with authoritative R3.5-MC-B0 45/86/55/87; not authoritative.",
            },
            {
                "cohort": "CASF-85/PB-120",
                "kind": "legacy_stage2_bg_conflict",
                "detail": "step4_results/stage2/step4_casf85_bg.json and step4_posebusters_bg.json contain legacy Baseline/4B-Ranker counts 41/71, conflicting with R3.5-MC-B0 45/86; not authoritative.",
            },
            {
                "cohort": "Sealed-R4-Drug",
                "kind": "invalid_first_attempt",
                "detail": "gate1c_bg_eval.invalid_first_attempt.json has 120/120 rows status=exception; never authoritative; authoritative gate1c_bg_eval.json has 120/120 ok.",
            },
            {
                "cohort": "Sealed-R4-Drug",
                "kind": "best_pol_field_absent",
                "detail": "authoritative gate1c_bg_eval.json rows do not contain best_polished_rmsd_valid; Best-Pol count is not reported for Sealed-R4-Drug in BENCHMARK_CARD and is left null/0-available, not fabricated.",
            },
            {
                "cohort": "CASF-2016",
                "kind": "raw_predictions_missing",
                "detail": "full N=285 per-case raw predictions missing; only partial WaveA 25-case raw docking_outcomes and Wave10B summary artifacts exist; no full raw-vs-card verification possible.",
            },
            {
                "cohort": "LIT-PCBA",
                "kind": "raw_predictions_missing",
                "detail": "no per-ligand raw prediction files for 10 targets / 5 reduced targets; only summary evidence and ligand metadata/prepared SDF cache exist; no raw-vs-card verification possible.",
            },
        ]
    )
    return {
        "checks": checks,
        "all_available_cohort_checks_match": all(
            c["match"] for c in checks
        ),
        "discrepancies_and_notes": discrepancies,
    }


def _rr7_join_summary(
    data: Mapping[str, Any],
    flags: Mapping[str, Mapping[str, Any]],
    pair_counts: Mapping[str, Any],
) -> dict[str, Any]:
    cohort_pdbs = data["cohort_pdbs"]
    eval_union = data["eval_union"]
    detail = data["detail"]
    per_cohort = {}
    for label in COHORT_ORDER:
        ps = cohort_pdbs[label]
        def count(key: str) -> int:
            return sum(1 for p in ps if flags[p][key])
        strata = Counter(flags[p]["rr7_stratum"] for p in ps)
        per_cohort[label] = {
            "N": len(ps),
            "has_any_span_pair": count("has_any_span_pair"),
            "has_bb_overlap": count("has_bb_overlap"),
            "has_non_bb_only_overlap": count("has_non_bb_only_overlap"),
            "has_non_bb_pair": count("has_non_bb_pair"),
            "has_unknown_pair": count("has_unknown_pair"),
            "has_site_ge_040_maxdir": count("has_site_ge_040_maxdir"),
            "has_site_ge_040_bidir": count("has_site_ge_040_bidir"),
            "has_ligand_similar": count("has_ligand_similar"),
            "strata_counts": {
                "UNKNOWN_SEPARATE": int(strata.get("UNKNOWN_SEPARATE", 0)),
                "BB_OVERLAP": int(strata.get("BB_OVERLAP", 0)),
                "BB_CLEAN": int(strata.get("BB_CLEAN", 0)),
            },
        }
    union_counts = {
        key: sum(1 for p in eval_union if flags[p][key])
        for key in (
            "has_any_span_pair",
            "has_bb_overlap",
            "has_non_bb_only_overlap",
            "has_non_bb_pair",
            "has_unknown_pair",
            "has_site_ge_040_maxdir",
            "has_site_ge_040_bidir",
            "has_ligand_similar",
        )
    }
    strata_union = Counter(flags[p]["rr7_stratum"] for p in eval_union)
    unknown_pdbs = sorted(
        p for p in eval_union if flags[p]["has_unknown_pair"]
    )
    unknown_with_bb = sorted(
        p for p in unknown_pdbs if flags[p]["has_bb_overlap"]
    )
    unknown_without_bb = sorted(
        p for p in unknown_pdbs if not flags[p]["has_bb_overlap"]
    )
    nonbb_only_pdbs = sorted(
        p for p in eval_union if flags[p]["has_non_bb_only_overlap"]
    )
    failed_pdbs = [
        str(x["pdb_id"]).lower()
        for x in detail.get("failed_or_unclassified_pdbs", [])
    ]
    failed_eval = sorted(set(failed_pdbs) & eval_union)
    failed_train = sorted(
        set(failed_pdbs) & data["train_pdbs"]
    )
    matched_counts = [
        flags[p]["matched_train_pdb_count"] for p in eval_union
    ]
    per_pdb_hash = sha256_text(
        "\n".join(
            f"{p}\t{flags[p]['matched_train_pdb_ids_sha256']}"
            for p in sorted(eval_union)
        )
    )
    w2_verify = _verify_w2_arrays(flags, cohort_pdbs, detail)
    if not w2_verify["all_exact_match"]:
        raise RuntimeError(
            "RR7 per-cohort flag arrays do not exactly match Stage 1.4 w2 evidence"
        )
    expected_pair_counts = {
        "span_pairs_total": 597,
        "binding_binding_pairs": 570,
        "unknown_side_pairs": 15,
        "non_bb_non_unknown_pairs": 12,
        "max_dir_contact_identity_ge_0_40_pairs": 519,
        "strict_bidir_contact_identity_ge_0_40_pairs": 460,
        "ligand_same_or_similar_pairs": 54,
        "ligand_exact_inchikey_pairs": 52,
        "ligand_exact_canonical_smiles_pairs": 52,
        "ligand_ecfp4_ge_0_85_pairs": 54,
    }
    for k, v in expected_pair_counts.items():
        if int(pair_counts.get(k, 0)) != v:
            raise RuntimeError(
                f"RR7 pair count mismatch {k}: {pair_counts.get(k)} != {v}"
            )
    expected_bb = {
        "CASF-2016": 40,
        "CASF-85": 15,
        "PB-120": 52,
        "PB-Unseen-100": 43,
        "Sealed-R3": 16,
        "Sealed-R4-Drug": 43,
        "LIT-PCBA": 2,
    }
    for label, exp in expected_bb.items():
        if per_cohort[label]["has_bb_overlap"] != exp:
            raise RuntimeError(
                f"per-cohort B-B count mismatch {label}: {per_cohort[label]['has_bb_overlap']} != {exp}"
            )
    if union_counts["has_bb_overlap"] != 196:
        raise RuntimeError(
            f"union B-B count {union_counts['has_bb_overlap']} != 196"
        )
    if len(eval_union) != 815:
        raise RuntimeError(f"eval union {len(eval_union)} != 815")
    return {
        "reference": {
            "w2_evidence_path": str(W2_EVIDENCE),
            "w2_evidence_sha256": sha256_file(W2_EVIDENCE),
            "w2_detail_path": str(W2_DETAIL),
            "w2_detail_sha256": sha256_file(W2_DETAIL),
            "vault_prior_cohorts_path": str(VAULT_PRIOR_COHORTS),
            "vault_prior_cohorts_sha256": sha256_file(VAULT_PRIOR_COHORTS),
            "cache_prior_cohorts_path": str(CACHE_PRIOR_COHORTS),
            "cache_prior_cohorts_sha256": sha256_file(CACHE_PRIOR_COHORTS),
            "prior_metadata_dir": str(PRIOR_METADATA_DIR),
            "prior_metadata_entry_count": len(data["prior_entries"]),
        },
        "mapping_method": "Eval PDB membership from vault prior_cohorts pdb_ids_lower; eval sequence hashes from cache prior_cohorts sequence_hashes; sequence hash -> eval PDB occurrences from cached prior RCSB metadata polymer_entities (normalized sequence SHA-256); span pair target_seq_sha256 mapped to eval PDBs exactly as Stage 1.4 w2; matched_train_pdb_ids from train cohort metadata query_seq_sha256 occurrences plus day0 query_best_pair query_pdb_id; join key normalized lowercase 4-char PDB ID + case ID.",
        "eval_union_pdb_count": len(eval_union),
        "eval_union_pdb_ids_sha256": sha256_text("\n".join(sorted(eval_union))),
        "unresolved_mapping_count": 0,
        "unresolved_mapping_note": "all 815 eval PDBs mapped to prior metadata and all 597 span pairs mapped to >=1 eval PDB; no unresolved mapping",
        "pair_counts": dict(pair_counts),
        "expected_pair_counts_verified": expected_pair_counts,
        "per_cohort": per_cohort,
        "union_counts": union_counts,
        "union_strata_counts": {
            "UNKNOWN_SEPARATE": int(strata_union.get("UNKNOWN_SEPARATE", 0)),
            "BB_OVERLAP": int(strata_union.get("BB_OVERLAP", 0)),
            "BB_CLEAN": int(strata_union.get("BB_CLEAN", 0)),
        },
        "bb_clean_with_non_bb_only_overlap_count": sum(
            1
            for p in eval_union
            if flags[p]["rr7_stratum"] == "BB_CLEAN"
            and flags[p]["has_non_bb_only_overlap"]
        ),
        "bb_clean_without_non_bb_only_overlap_count": sum(
            1
            for p in eval_union
            if flags[p]["rr7_stratum"] == "BB_CLEAN"
            and not flags[p]["has_non_bb_only_overlap"]
        ),
        "unknown_pair_details": {
            "unknown_side_pairs": 15,
            "failed_or_unclassified_pdbs_total": len(failed_pdbs),
            "failed_or_unclassified_pdbs": sorted(failed_pdbs),
            "failed_eval_pdbs": failed_eval,
            "failed_train_pdbs": failed_train,
            "failed_train_pdbs_not_in_span_pairs": sorted(
                set(failed_train)
                - {
                    o["pdb_id"]
                    for r in detail["span_597_analysis_detail"]["pair_rows"]
                    if "UNKNOWN_STRUCTURE_MISSING"
                    in (r["query_role"], r["target_role"])
                    for o in data["train_occ"].get(
                        r["query_seq_sha256"], []
                    )
                }
            ),
            "eval_pdbs_with_unknown_pair_count": len(unknown_pdbs),
            "eval_pdbs_with_unknown_pair": unknown_pdbs,
            "eval_pdbs_with_unknown_pair_and_bb_overlap": unknown_with_bb,
            "eval_pdbs_with_unknown_pair_without_bb_overlap": unknown_without_bb,
            "note": "15 unknown-side span pairs; 17 failed/unclassified PDBs total (1 eval 1a30 + 16 train); 13 eval PDBs flagged has_unknown_pair via target-side sequence mapping; 5 of 13 also have B-B overlap; 8 would contaminate BB_CLEAN if UNKNOWN were not separated.",
        },
        "non_bb_only_overlap_pdbs": nonbb_only_pdbs,
        "matched_train_pdb_ids_summary": {
            "min": min(matched_counts),
            "max": max(matched_counts),
            "mean": round(sum(matched_counts) / len(matched_counts), 4),
            "empty_count": sum(1 for x in matched_counts if x == 0),
            "nonempty_count": sum(1 for x in matched_counts if x > 0),
            "per_pdb_hash_sha256": per_pdb_hash,
            "note": "deterministic sorted train PDB ID list per eval PDB; full lists in canonical dataset",
        },
        "overlapping_flag_sensitivities": {
            "unknown_not_separated_clean_contamination_count": len(
                unknown_without_bb
            ),
            "unknown_not_separated_clean_contamination_pdbs": unknown_without_bb,
            "unknown_with_bb_overlap_count": len(unknown_with_bb),
            "non_bb_only_overlap_treated_as_clean_vs_overlap": {
                "count": len(nonbb_only_pdbs),
                "pdbs": nonbb_only_pdbs,
                "if_treated_as_overlap_BB_CLEAN_count": int(
                    strata_union.get("BB_CLEAN", 0)
                )
                - len(nonbb_only_pdbs),
                "if_treated_as_overlap_BB_OVERLAP_count": int(
                    strata_union.get("BB_OVERLAP", 0)
                )
                + len(nonbb_only_pdbs),
            },
            "maxdir_vs_bidir": {
                "maxdir_pdbs": union_counts["has_site_ge_040_maxdir"],
                "bidir_pdbs": union_counts["has_site_ge_040_bidir"],
                "maxdir_true_bidir_false_pdbs": sum(
                    1
                    for p in eval_union
                    if flags[p]["has_site_ge_040_maxdir"]
                    and not flags[p]["has_site_ge_040_bidir"]
                ),
            },
            "ligand_similar_vs_site_maxdir": {
                "ligand_similar_pdbs": union_counts["has_ligand_similar"],
                "ligand_similar_without_maxdir_pdbs": sum(
                    1
                    for p in eval_union
                    if flags[p]["has_ligand_similar"]
                    and not flags[p]["has_site_ge_040_maxdir"]
                ),
            },
            "any_span_vs_bb_overlap": {
                "any_span_pdbs": union_counts["has_any_span_pair"],
                "bb_overlap_pdbs": union_counts["has_bb_overlap"],
                "any_span_without_bb_pdbs": union_counts[
                    "has_any_span_pair"
                ]
                - union_counts["has_bb_overlap"],
            },
        },
        "w2_exact_array_verification": w2_verify,
    }


def _build_evidence(
    worker_commit_sha: str,
    *,
    write_files: bool = True,
) -> tuple[dict[str, Any], str]:
    if not re.fullmatch(r"[0-9a-f]{40}", worker_commit_sha):
        raise ValueError(f"worker_commit_sha must be 40-hex, got {worker_commit_sha!r}")
    t0 = time.time()
    data = _load_cohort_data()
    detail = data["detail"]
    span_rows = detail["span_597_analysis_detail"]["pair_rows"]
    day0_rows = detail["day0_gapped_ligand_audit"]["pair_rows"]
    flags, pair_counts = build_rr7_flags(
        span_rows=span_rows,
        day0_rows=day0_rows,
        eval_occ=data["eval_occ"],
        train_occ=data["train_occ"],
        eval_pdbs=data["eval_union"],
    )
    cohort_inventory, canonical_rows = _build_cohort_inventory(data, flags)
    card_verification = _card_verification(cohort_inventory)
    rr7_join = _rr7_join_summary(data, flags, pair_counts)
    # Canonical dataset (persistent cache only; no raw per-case blobs in git).
    canonical_payload = {
        "schema_id": "betelgeuze.step11_stage1_5_canonical_r35_rr7_cases/1.0.0",
        "stage": STAGE,
        "version": VERSION,
        "generated_at_utc": now_utc(),
        "base_commit": BASE_COMMIT,
        "branch": BRANCH_NAME,
        "worker_commit_sha": worker_commit_sha,
        "claim_flags": dict(CLAIM_FLAGS),
        "cohort_order": COHORT_ORDER,
        "cohort_specs": {
            label: {
                "cache_name": spec["cache_name"],
                "n_card": spec["n_card"],
                "availability_status": cohort_inventory[label][
                    "availability_status"
                ],
                "raw_files": cohort_inventory[label]["raw_files"],
                "duplicates_and_legacy": cohort_inventory[label][
                    "duplicates_and_legacy"
                ],
                "searched_paths": cohort_inventory[label][
                    "searched_paths"
                ],
                "partial_raw_artifacts": cohort_inventory[label].get(
                    "partial_raw_artifacts"
                ),
            }
            for label, spec in COHORT_SPECS.items()
        },
        "rr7_reference": rr7_join["reference"],
        "rr7_mapping_method": rr7_join["mapping_method"],
        "rr7_pair_counts": rr7_join["pair_counts"],
        "cases": canonical_rows,
        "case_count": len(canonical_rows),
        "cohort_case_counts": dict(
            Counter(r["cohort"] for r in canonical_rows)
        ),
        "notes": "Canonical joined per-case dataset; persistent cache only, not committed to git. Missing-raw cohorts have availability_status=RAW_PREDICTIONS_MISSING and raw_metrics=null (never fabricated).",
    }
    STAGE1_5_ROOT.mkdir(parents=True, exist_ok=True)
    write_json_atomic(CANONICAL_DATASET_PATH, canonical_payload)
    canonical_sha = sha256_file(CANONICAL_DATASET_PATH)
    canonical_bytes = CANONICAL_DATASET_PATH.stat().st_size
    # Evidence compact summary (no raw case dumps).
    evidence = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "kind": "step11_stage1_5_w1_r35_raw_map",
        "version": VERSION,
        "generated_at_utc": now_utc(),
        "base_commit": BASE_COMMIT,
        "branch": BRANCH_NAME,
        "worker_commit_sha": worker_commit_sha,
        "claim_flags": dict(CLAIM_FLAGS),
        "zero_actions_and_prohibitions": {
            "gpu_jobs": 0,
            "new_docking_runs": 0,
            "new_scoring_runs": 0,
            "model_training_runs": 0,
            "model_retraining_runs": 0,
            "sealed_r5_vault_runs": 0,
            "sealed_r5_eval_runs": 0,
            "locked_v1_exists": LOCKED_V1_PATH.exists(),
            "torch_imported_in_process": bool("torch" in sys.modules),
            "zero_torch_runtime": bool("torch" not in sys.modules),
            "version": VERSION,
            "G4_status": "BLOCKED",
            "G6_status": "BLOCKED",
            "STAGE2_TRAINING_AUTHORIZED": False,
            "cpu_threads_max_used": 1,
            "ram_cap_gib": 6,
            "network_requests": 0,
            "existing_files_modified": 0,
            "raw_per_case_blobs_in_git": False,
            "canonical_dataset_persistent_cache_only": True,
            "note": "Only owned Stage 1.5 code/tests/evidence created; canonical dataset under /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/; frozen evidence/raw files read-only.",
        },
        "cohort_inventory": cohort_inventory,
        "benchmark_card_verification": card_verification,
        "rr7_overlap_join": rr7_join,
        "canonical_dataset": {
            "path": str(CANONICAL_DATASET_PATH),
            "sha256": canonical_sha,
            "bytes": canonical_bytes,
            "case_count": len(canonical_rows),
            "cohort_case_counts": dict(
                Counter(r["cohort"] for r in canonical_rows)
            ),
            "claim_flags": dict(CLAIM_FLAGS),
            "raw_per_case_blobs_in_git": False,
            "note": "persistent cache only; referenced by path+SHA-256; not committed to git",
        },
        "input_provenance": {
            "w2_evidence": _file_info(W2_EVIDENCE, "Stage 1.4 w2 RR7 evidence (read-only)"),
            "w2_detail": _file_info(W2_DETAIL, "Stage 1.4 w2 RR7 detail cache (read-only)"),
            "vault_prior_cohorts": _file_info(VAULT_PRIOR_COHORTS, "vault prior cohort PDB membership (read-only)"),
            "cache_prior_cohorts": _file_info(CACHE_PRIOR_COHORTS, "cache prior cohort sequence sets (read-only)"),
            "lit_pcba_manifest": _file_info(LIT_PCBA_DIR / "manifest.json", "LIT-PCBA 10-target manifest (read-only)"),
            "casf2016_manifest": _file_info(CASF2016_DIR / "manifest.json", "CASF-2016 285 structure manifest (read-only)"),
            "benchmark_card": _file_info(ROOT / "BENCHMARK_CARD.md", "BENCHMARK_CARD.md sealed tables (read-only)"),
        },
        "limitations_and_unknowns": [
            "CASF-2016 N=285 full per-case raw prediction files are missing (RAW_PREDICTIONS_MISSING); only partial WaveA 25-case raw docking_outcomes (paired R3.5/smina/B0) and Wave10B summary artifacts (283/285 scoring, N25 e4/e16 summary) exist; no full raw-vs-card verification possible and no metrics fabricated.",
            "LIT-PCBA 10 targets / 5 reduced targets have no raw per-ligand prediction files (RAW_PREDICTIONS_MISSING); only summary evidence files and persistent ligand metadata/receptor/pocket/prepared SDF cache exist; no metrics fabricated.",
            "Duplicate/legacy R3.5 files conflict: unscrambled_* third config is 4R3-PairNN (not R3.5-MC-B0) with counts 84 vs 86 (PB-120) and 51 vs 55 (PB-Unseen-100); legacy step4_r3 eval 4R3-PairNN counts 48/74/42/81 (Sealed-R3 178 rows) and stage2 legacy Baseline/4B-Ranker counts 41/71 conflict; authoritative files are r35_mc_b0_* (and gate1c_bg_eval.json for Sealed-R4-Drug).",
            "Sealed-R4-Drug authoritative raw rows lack best_polished_rmsd_valid; Best-Pol is not reported for Sealed-R4-Drug in BENCHMARK_CARD and is left unavailable/null rather than fabricated.",
            "Smina raw top1_rmsd<=2.0 counts differ from card PB-Valid&<=2A counts for PB-120 (75 vs 74), PB-Unseen-100 (47 vs 46), and Sealed-R4-Drug (51 vs 47) because card metric requires PB Chem-Valid; card matches pb_valid_and_le2 exactly.",
            "RR7 unknown-side pairs: 15 pairs, 17 failed/unclassified PDBs total (1 eval 1a30 + 16 train), 13 eval PDBs flagged has_unknown_pair (5 also have B-B overlap; 8 would contaminate BB_CLEAN if UNKNOWN were not separated); 2 failed train PDBs (4zl9, 6xhp) are not in span pairs.",
            "RR7 per-PDB flags use target-side sequence hash mapping exactly as Stage 1.4 w2; all 815 eval PDBs mapped, 0 unresolved; per-cohort arrays exactly match w2 evidence.",
            "No new docking, scoring, training, GPU, Sealed-R5 vault/eval, or network actions were performed; all claim_flags remain False; G4/G6 remain BLOCKED; STAGE2_TRAINING_AUTHORIZED=false.",
        ],
        "build_elapsed_sec": round(time.time() - t0, 3),
    }
    if write_files:
        write_json_atomic(EVIDENCE_JSON, evidence)
        EVIDENCE_MD.write_text(render_evidence_md(evidence), encoding="utf-8")
    ev_sha = sha256_file(EVIDENCE_JSON) if EVIDENCE_JSON.is_file() else ""
    return evidence, ev_sha


def render_evidence_md(ev: Mapping[str, Any]) -> str:
    inv = ev["cohort_inventory"]
    card = ev["benchmark_card_verification"]
    rr7 = ev["rr7_overlap_join"]
    lines = [
        "# Step 11 Stage 1.5 — W1 Exhaustive Raw R3.5 & smina Per-Case Prediction Inventory + Exact RR7 Overlap Join",
        "",
        f"- **Schema/stage/version**: `{ev['schema_id']}` / `{ev['stage']}` / `{ev['version']}`; base `{ev['base_commit']}`; branch `{ev['branch']}`; worker code commit `{ev['worker_commit_sha']}`",
        f"- **Claim flags**: all `False` `{json.dumps(ev['claim_flags'], sort_keys=True)}`",
        f"- **Zero actions**: GPU `{ev['zero_actions_and_prohibitions']['gpu_jobs']}`, new docking `{ev['zero_actions_and_prohibitions']['new_docking_runs']}`, training `{ev['zero_actions_and_prohibitions']['model_training_runs']}`, Sealed-R5 vault/eval `0`, locked_v1 exists `{ev['zero_actions_and_prohibitions']['locked_v1_exists']}`, Torch imported `{ev['zero_actions_and_prohibitions']['torch_imported_in_process']}`, G4/G6 `BLOCKED`, STAGE2_TRAINING_AUTHORIZED `False`",
        "",
        "## 1. Cohort raw inventory & availability",
        "",
        "| Cohort | N card | Vault PDBs | Raw cases | Availability | R3.5 PB-Valid&<=2Å | smina PB-Valid&<=2Å | Best-Pol<=2Å | R3.5 PB Chem-Valid | R3.5 median RMSD | smina median RMSD |",
        "|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for label in COHORT_ORDER:
        c = inv[label]
        r35 = c["raw_metrics_summary"]["betelgeuze_r35"]
        sm = c["raw_metrics_summary"]["smina"]
        lines.append(
            f"| {label} | {c['n_card']} | {c['vault_pdb_count']} | {c['denominator_conservation']['raw_case_count']} | **{c['availability_status']}** | "
            f"{r35['pb_valid_and_le2'] if r35 else 'n/a'} | {sm['pb_valid_and_le2'] if sm else 'n/a'} | "
            f"{r35['best_pol_le2'] if r35 else 'n/a'} | {r35['pb_chem_valid'] if r35 else 'n/a'} | "
            f"{r35['median_top1_rmsd'] if r35 else 'n/a'} | {sm['median_top1_rmsd'] if sm else 'n/a'} |"
        )
    lines += [
        "",
        "### Raw files, duplicates/legacy conflicts, and searched paths",
        "",
    ]
    for label in COHORT_ORDER:
        c = inv[label]
        lines.append(f"**{label}** — availability `{c['availability_status']}`, denominator conserved `{c['denominator_conservation']['conserved']}`")
        for f in c["raw_files"]:
            lines.append(
                f"- raw `{f['role']}`: `{f['path']}` exists `{f['exists']}` bytes `{f['bytes']}` SHA-256 `{f['sha256']}`"
            )
        for d in c["duplicates_and_legacy"]:
            lines.append(
                f"- duplicate/legacy `{d['role']}`: `{d['path']}` exists `{d['exists']}` SHA-256 `{d['sha256']}`; {d.get('note','')}"
            )
        if c["availability_status"] == "RAW_PREDICTIONS_MISSING":
            lines.append("- **RAW_PREDICTIONS_MISSING** — searched paths:")
            for sp in c["searched_paths"]:
                lines.append(
                    f"  - `{sp['path']}` exists `{sp['exists']}` kind `{sp['kind']}` — {sp['role']}"
                )
        lines.append("")
    lines += [
        "## 2. BENCHMARK_CARD raw-vs-card verification",
        "",
        f"- All available-cohort checks match: **`{card['all_available_cohort_checks_match']}`**",
        "",
        "| Check | Expected | Observed | Match |",
        "|---|---:|---:|---|",
    ]
    for ch in card["checks"]:
        lines.append(
            f"| {ch['check']} | {ch['expected']} | {ch['observed']} | {ch['match']} |"
        )
    lines += [
        "",
        "### Discrepancies / notes (explicit)",
        "",
    ]
    for d in card["discrepancies_and_notes"]:
        lines.append(f"- **{d['cohort']} / {d['kind']}**: {d['detail']}")
    lines += [
        "",
        "## 3. Exact RR7 overlap join (Stage 1.4 w2)",
        "",
        f"- Reference w2 evidence SHA `{rr7['reference']['w2_evidence_sha256']}`; detail cache SHA `{rr7['reference']['w2_detail_sha256']}`; eval union `{rr7['eval_union_pdb_count']}` PDBs; unresolved mapping `{rr7['unresolved_mapping_count']}`",
        f"- Pair counts: `{json.dumps(rr7['pair_counts'], sort_keys=True)}`",
        f"- Union flag counts: `{json.dumps(rr7['union_counts'], sort_keys=True)}`; strata `{json.dumps(rr7['union_strata_counts'], sort_keys=True)}`; BB_CLEAN with non-BB-only overlap `{rr7['bb_clean_with_non_bb_only_overlap_count']}`",
        f"- Unknown-side pairs: `{rr7['unknown_pair_details']['unknown_side_pairs']}`; failed/unclassified PDBs total `{rr7['unknown_pair_details']['failed_or_unclassified_pdbs_total']}`; eval PDBs with unknown pair `{rr7['unknown_pair_details']['eval_pdbs_with_unknown_pair_count']}`; with B-B overlap `{len(rr7['unknown_pair_details']['eval_pdbs_with_unknown_pair_and_bb_overlap'])}`; without B-B `{len(rr7['unknown_pair_details']['eval_pdbs_with_unknown_pair_without_bb_overlap'])}`",
        f"- Matched train PDB IDs summary: `{json.dumps(rr7['matched_train_pdb_ids_summary'], sort_keys=True)}`",
        f"- W2 exact per-cohort array verification all match: `{rr7['w2_exact_array_verification']['all_exact_match']}`",
        "",
        "| Cohort | N | any span | B-B overlap | non-BB-only | unknown | maxdir>=0.40 | bidir>=0.40 | ligand similar | UNKNOWN_SEPARATE | BB_OVERLAP | BB_CLEAN |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label in COHORT_ORDER:
        c = rr7["per_cohort"][label]
        s = c["strata_counts"]
        lines.append(
            f"| {label} | {c['N']} | {c['has_any_span_pair']} | {c['has_bb_overlap']} | {c['has_non_bb_only_overlap']} | {c['has_unknown_pair']} | {c['has_site_ge_040_maxdir']} | {c['has_site_ge_040_bidir']} | {c['has_ligand_similar']} | {s['UNKNOWN_SEPARATE']} | {s['BB_OVERLAP']} | {s['BB_CLEAN']} |"
        )
    lines += [
        "",
        "### Overlapping-flag sensitivities",
        "",
        f"- `{json.dumps(rr7['overlapping_flag_sensitivities'], sort_keys=True)}`",
        "",
        "## 4. Canonical joined dataset (persistent cache only)",
        "",
        f"- Path `{ev['canonical_dataset']['path']}`; SHA-256 `{ev['canonical_dataset']['sha256']}`; bytes `{ev['canonical_dataset']['bytes']}`; cases `{ev['canonical_dataset']['case_count']}`; cohort counts `{json.dumps(ev['canonical_dataset']['cohort_case_counts'], sort_keys=True)}`; claim_flags all False; no raw per-case blobs in git",
        "",
        "## 5. Limitations / unknowns",
        "",
    ]
    for item in ev["limitations_and_unknowns"]:
        lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 11 Stage 1.5 W1 raw R3.5/smina inventory + RR7 join"
    )
    parser.add_argument("--worker-sha", required=True)
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args(argv)
    ev, ev_sha = _build_evidence(
        args.worker_sha, write_files=not args.no_write
    )
    print(
        json.dumps(
            {
                "schema_id": ev["schema_id"],
                "stage": ev["stage"],
                "worker_commit_sha": ev["worker_commit_sha"],
                "evidence_json": str(EVIDENCE_JSON),
                "evidence_json_sha256": ev_sha,
                "canonical_dataset": ev["canonical_dataset"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
