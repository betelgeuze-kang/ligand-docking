#!/usr/bin/env python3
"""Step 11 Stage 1.5 W2 — overlap-stratified R3.5 vs smina re-aggregation.

Independent audit computed directly from raw per-case prediction files plus the
Stage 1.4 W2 RR7 full-3D evidence/detail cache. Zero new docking, zero GPU,
zero training, zero Sealed-R5 vault/eval, Zero-Torch (stdlib only).
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import random
import shutil
from statistics import mean, median
import subprocess
from typing import Any, Mapping, Sequence

import step11_sequence_alignment_core as alignment_core

SCHEMA_ID = "betelgeuze.step11_stage1_5_w2_r35_stratification/1.0.0"
STAGE = "STEP11_STAGE1_5_R35_OVERLAP_AND_PURGE_AUDIT"
BASE_COMMIT = "2b09102eb7584894a54944a5f566873284a1dcc7"
BRANCH = "w2/step11-stage1-5-r35-stratification"
VERSION = "v0.13.0-beta"
WORKER = "w2-api-ops"

CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_DIR = ROOT / "benchmarks" / "docking_search_v2"
EVIDENCE_DIR = BENCHMARK_DIR / "evidence"
BENCHMARK_CARD = ROOT / "BENCHMARK_CARD.md"
EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage1_5_w2_r35_stratification.json"
)
EVIDENCE_MD = (
    EVIDENCE_DIR / "step11_stage1_5_w2_r35_stratification.md"
)
STAGE14_EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage1_4_w2_rr7_full_3d_audit.json"
)
STAGE14_DETAIL_JSON = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/"
    "cache/step11_stage1_4/w2_rr7_full_3d_audit_detail.json"
)
SCRATCH = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch"
)
R35_DIR = SCRATCH / "step4_r35"
R3_DIR = SCRATCH / "step4_r3"
R4_GATE_DIR = SCRATCH / "step4_r4_gate"
LIT_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba")
CASF2016_RCSB_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/casf2016_rcsb"
)
CASF2016_DATA_ROOT = Path(
    "/home/betelgeuze/분자동역학/data/public_benchmarks/"
    "pdbbind_casf_pose_affinity"
)
CASF2016_SDF_LIST = CASF2016_DATA_ROOT / "data_5_sdf.list"
WORK_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5"
)
DETAIL_CACHE_JSON = WORK_ROOT / "w2_r35_stratification_detail.json"

R35_CONFIG = "R3.5-MC-B0"
EXPECTED_SPAN_PAIRS = 597
EXPECTED_BB_PAIRS = 570
EXPECTED_MAXDIR_GE_040_PAIRS = 517
EXPECTED_BIDIR_GE_040_PAIRS = 459
EXPECTED_LIGAND_SIMILAR_PAIRS = 18
EXPECTED_LIGAND_SIMILAR_PDB_POOL = 13
EXPECTED_UNKNOWN_SIDE_PAIRS = 15
EXPECTED_FAILED_OR_UNCLASSIFIED_PDBS = 17
BOOTSTRAP_SEED = 20261226
BOOTSTRAP_B = 10000
WILSON_Z = 1.959963984540054
BB_OVERLAP_NOT_DETECTED = "BB_OVERLAP_NOT_DETECTED"
BB_CLEAN_LEGACY_ALIAS = "BB_CLEAN"
BB_OVERLAP_NOT_DETECTED_KOR = "결합 체인 중복 미검출군"
INDIVIDUAL_COHORT_KEYS = (
    "CASF-85",
    "PB-120",
    "PB-Unseen-100",
    "Sealed-R3",
    "Sealed-R4-Drug",
)
CLUSTER_METRIC_POOL_KEYS = ("DRUG_LIKE_SEALED_398", "ALL4_SEALED_485")
STRATUM_SCOPE_GUARANTEES = {
    "rr7_bb_span_overlap_not_detected": True,
    "unknown_cases_separated": True,
    "full_protein_family_independence_proven": False,
    "full_binding_site_independence_proven": False,
    "full_chemical_scaffold_independence_proven": False,
    "model_selection_independence_proven": False,
}
MULTIPLICITY_ALPHA = 0.05
R4_CORRECTED_VERDICT_KO = (
    "개별 정확 McNemar 검정 명목상 유의(p=0.0213)이나 사후 층화 및 "
    "다중 비교 한계가 있는 탐색적 긍정 결과이며, 신규 독립 코호트에서 "
    "사전등록된 주평가 지표로 재검증이 필요하다"
)
R4_CORRECTED_VERDICT_EN = (
    "Nominally significant in the individual exact McNemar test "
    "(p=0.0213), but this is an exploratory positive result limited by "
    "post-hoc stratification and multiple comparisons; confirmation in a "
    "new independent cohort with a preregistered primary evaluation "
    "metric is required."
)
UNIFIED_SUPERIORITY_CONCLUSION_KO = (
    "풀링(Drug-like 398, All4 485) 및 다중비교 보정 기준에서 Betelgeuze의 "
    "smina 대비 통계적 우월성은 어느 코호트에서도 입증되지 않음(0개 코호트). "
    "Sealed-R4-Drug BB_OVERLAP_NOT_DETECTED(N=77, K=36 clusters)는 +12.99%p의 "
    "명목상 정확 McNemar p=0.0213을 보이나 BB 5개 코호트 가족 "
    "Bonferroni=0.10635, Holm=0.10635(>0.05)로 유의성이 유지되지 않으며, "
    "클러스터 동일가중치(Macro) +9.10%p 95% CI [-4.86, +23.06]%p 및 "
    "클러스터 대표 1개 기준 p=0.6875로 비유의한 탐색적 신호이다. "
    "SITE_CLEAN_BIDIR(+12.20%p, 명목 p=0.0213)는 BB 5-코호트 검정 집합과 "
    "별도의 탐색적 검정 범위(distinct exploratory family)이며, 별도 SITE "
    "5-코호트 Bonferroni/Holm 보정값도 0.10635(>0.05)이다. 두 계층을 합쳐 "
    "단정하지 않는다."
)
UNIFIED_SUPERIORITY_CONCLUSION_EN = (
    "Under pooled strata (DRUG_LIKE_SEALED_398 N=398; ALL4_SEALED_485 "
    "N=485) and multiplicity-corrected criteria, statistical superiority of "
    "Betelgeuze over smina is not demonstrated in any cohort (0 cohorts). "
    "Sealed-R4-Drug BB_OVERLAP_NOT_DETECTED (N=77, K=36 clusters) shows a "
    "+12.99pp nominal exact McNemar p=0.0213, but in the BB 5-cohort family "
    "Bonferroni=0.10635 and Holm=0.10635 (>0.05), so significance is not "
    "maintained; the cluster equal-weight (macro) delta is +9.10pp 95% CI "
    "[-4.86, +23.06]pp and the 1-representative-per-cluster p=0.6875, so "
    "this is a non-significant exploratory signal. SITE_CLEAN_BIDIR "
    "(+12.20pp, nominal p=0.0213) is a distinct exploratory family from the "
    "BB 5-cohort test set; its separate SITE 5-cohort Bonferroni/Holm "
    "adjusted p-values are also 0.10635 (>0.05). The BB and SITE strata "
    "are not combined into a superiority claim."
)
BB_MULTIPLICITY_TEST_FAMILY = (
    "BB_OVERLAP_NOT_DETECTED_betelgeuze_vs_smina_exact_mcnemar_"
    "5_individual_cohorts"
)
SITE_CLEAN_BIDIR_MULTIPLICITY_TEST_FAMILY = (
    "SITE_CLEAN_BIDIR_betelgeuze_vs_smina_exact_mcnemar_"
    "5_individual_cohorts"
)
MULTI_CLUSTER_EXCLUSION_LIMITATION = (
    "The primary multi-cluster PDB assignment takes the sequence cluster "
    "of the lexicographically first cached eval target-sequence SHA-256 "
    "hash. This rule is outcome-blind (labels/outcomes never used), but "
    "SHA-256 lexicographic selection does not guarantee biological "
    "binding-chain representativeness of the selected cluster or cluster "
    "representative for multi-cluster PDBs."
)
MULTI_CLUSTER_EXCLUSION_RECOMMENDATION = (
    "For Sealed-R5 Protocol v2, pre-register and freeze a "
    "binding-chain-anchored (binding-chain-centered; 결합 체인 중심) "
    "cluster attribution rule before sealed evaluation, rather than "
    "relying on SHA-256 lexicographic ordering."
)
EVAL_TARGET_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/"
    "mmseqs/rr7_train_vs_eval/target.fasta"
)
EVAL_TARGET_FASTA_SHA256 = (
    "7a164f73a03e2ec7511a35acdb6be80a31786dbbd21c7a6e7a14ad2a5c162a9a"
)
PRIOR_METADATA_DIR = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/"
    "cache/rcsb_full_prior"
)
PRIOR_COHORTS_CACHE = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/"
    "cache/prior_cohorts.json"
)
PRIOR_COHORTS_CACHE_SHA256 = (
    "bb8e24c84a2e432563d179722aaeca985e44c0f96a472ae5bc74630ae6022c0c"
)
MMSEQS2_BIN = Path(
    "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/"
    "mmseqs/bin/mmseqs"
)
MMSEQS2_BIN_SHA256 = (
    "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
)
MMSEQS2_RELEASE = "15-6f452"
SEQUENCE_CLUSTER_MIN_SEQ_ID = 0.30
SEQUENCE_CLUSTER_MIN_SPAN_COVERAGE = 0.80
SEQUENCE_CLUSTER_THREADS = 4
SEQUENCE_CLUSTER_ID_PREFIX = "seqcluster30id80span:"
SEQUENCE_CLUSTER_CACHE_DIR = (
    WORK_ROOT / "w2_rr7_eval_seq_mmseqs_30id_80span_self"
)
PRIOR_CACHE_COHORT_NAMES = {
    "CASF-85": "CASF-85",
    "PB-120": "PoseBusters-120",
    "PB-Unseen-100": "PB-Unseen-100",
    "Sealed-R3": "Sealed-R3-180",
    "Sealed-R4-Drug": "Sealed-R4-Drug-120",
}
TOP1_RMSD_DEFINITION = (
    "top1_rmsd = symmetry-corrected heavy-atom RMSD (angstrom) of the "
    "top-1 ranked collected pose vs the crystal ligand under the sealed "
    "manifest protocol; R3.5 uses configs['R3.5-MC-B0']['top1_rmsd'], "
    "smina uses row['top1_rmsd']; headline success pb_valid_and_le2 = "
    "PoseBusters chemical validity AND top1_rmsd <= 2.0 A (ITT denominator); "
    "no missing values are imputed."
)

BASE_COHORT_RAW_SPECS = {
    "CASF-85": {
        "r35": R35_DIR / "r35_mc_b0_casf85.json",
        "smina": R3_DIR / "step4_r3_casf85_smina.json",
        "r35_eval": R3_DIR / "step4_r3_casf85_eval.json",
        "raw_cases": 85,
        "label": "CASF-85 (unseen core)",
    },
    "PB-120": {
        "r35": R35_DIR / "r35_mc_b0_posebusters120.json",
        "smina": R3_DIR / "step4_r3_posebusters120_smina.json",
        "r35_eval": R3_DIR / "step4_r3_posebusters120_eval.json",
        "raw_cases": 120,
        "label": "PoseBusters-120",
    },
    "PB-Unseen-100": {
        "r35": R35_DIR / "r35_mc_b0_pb_unseen.json",
        "smina": R3_DIR / "step4_r3_pb_unseen_smina.json",
        "r35_eval": R3_DIR / "step4_r3_pb_unseen_eval.json",
        "raw_cases": 100,
        "label": "PB-Unseen-100",
    },
    "Sealed-R3": {
        "r35": R35_DIR / "r35_mc_b0_sealed_r3.json",
        "smina": R3_DIR / "step4_r3_sealed_r3_smina.json",
        "r35_eval": R3_DIR / "step4_r3_sealed_r3_eval.json",
        "raw_cases": 180,
        "label": "Sealed-R3 overall",
    },
    "Sealed-R4-Drug": {
        "r35": R4_GATE_DIR / "gate1c_bg_eval.json",
        "smina": R4_GATE_DIR / "gate1c_smina_eval.json",
        "r35_eval": None,
        "raw_cases": 120,
        "label": "Sealed-R4-Drug",
    },
}

R3_SOURCE_GROUPS = {
    "A": "sealed_r3_sourceA_unused_posebusters",
    "B": "sealed_r3_sourceB_astex85",
    "C": "sealed_r3_sourceC_new_rcsb_2024_2026",
}

SOURCE_SUBCOHORTS = {
    "Sealed-R3-SourceA": ("Sealed-R3", "A"),
    "Sealed-R3-SourceB": ("Sealed-R3", "B"),
    "Sealed-R3-SourceC": ("Sealed-R3", "C"),
}
SOURCE_AB_KEY = "Sealed-R3-SourceAB"

POOL_SPECS = {
    "DRUG_LIKE_SEALED_398": {
        "label": "Drug-like pooled (Source C excluded)",
        "kind": "pooled_analysis_set",
        "parts": [
            "CASF-85",
            "PB-120",
            "PB-Unseen-100",
            "Sealed-R3-SourceA",
            "Sealed-R3-SourceB",
        ],
        "composition": (
            "CASF-85 (85) + PB-120 (120) + PB-Unseen-100 (100) + "
            "Sealed-R3 Sources A+B (41+52=93; Source C 87 excluded) = 398; "
            "exact BENCHMARK_CARD Drug-like pooled (Source C excluded)"
        ),
        "N": 398,
        "expected": {
            "betelgeuze_top1_k": 253,
            "smina_top1_k": 229,
            "betelgeuze_pb_chem_valid_k": 398,
            "betelgeuze_best_pol_le_2A_k": 334,
            "mcnemar_sealed_string": "0.0210",
        },
    },
    "DRUG_LIKE_4COHORT_425": {
        "label": "Literal 4-cohort drug-like list {CASF-85,PB-120,PB-Unseen-100,Sealed-R4-Drug}",
        "kind": "pooled_analysis_set_non_sealed_headline",
        "parts": [
            "CASF-85",
            "PB-120",
            "PB-Unseen-100",
            "Sealed-R4-Drug",
        ],
        "composition": (
            "CASF-85 (85) + PB-120 (120) + PB-Unseen-100 (100) + "
            "Sealed-R4-Drug (120) = 425; NOT the same as "
            "DRUG_LIKE_SEALED_398 (which excludes Source C but uses "
            "Sealed-R3 Sources A+B, not Sealed-R4-Drug)"
        ),
        "N": 425,
        "expected": {
            "betelgeuze_top1_k": 248,
            "smina_top1_k": 214,
            "betelgeuze_pb_chem_valid_k": 424,
            "mcnemar_sealed_string": None,
            "not_sealed_headline": True,
        },
    },
    "ALL4_SEALED_485": {
        "label": "All 4 cohorts pooled",
        "kind": "pooled_analysis_set",
        "parts": [
            "Sealed-R3",
            "CASF-85",
            "PB-120",
            "PB-Unseen-100",
        ],
        "composition": (
            "Sealed-R3 overall (180) + CASF-85 (85) + PB-120 (120) + "
            "PB-Unseen-100 (100) = 485; exact BENCHMARK_CARD All 4 "
            "cohorts pooled"
        ),
        "N": 485,
        "expected": {
            "betelgeuze_top1_k": 273,
            "smina_top1_k": 248,
            "betelgeuze_pb_chem_valid_k": 485,
            "betelgeuze_best_pol_le_2A_k": 388,
            "mcnemar_sealed_string": "0.0223",
        },
    },
}

# Expected sealed headline counts from BENCHMARK_CARD.md §1 + §2.
SEALED_HEADLINE_EXPECTED = {
    "CASF-85": {
        "N": 85,
        "betelgeuze_top1_k": 45,
        "smina_top1_k": 47,
        "betelgeuze_pb_chem_valid_k": 85,
        "smina_pb_chem_valid_k": 85,
        "betelgeuze_best_pol_le_2A_k": 70,
        "mcnemar_sealed_string": "0.832",
        "sealed_table": "BENCHMARK_CARD §1 CASF-85 row",
    },
    "PB-120": {
        "N": 120,
        "betelgeuze_top1_k": 86,
        "smina_top1_k": 74,
        "betelgeuze_pb_chem_valid_k": 120,
        "betelgeuze_best_pol_le_2A_k": 106,
        "mcnemar_sealed_string": "0.050",
        "sealed_table": "BENCHMARK_CARD §1 PoseBusters-120 row",
    },
    "PB-Unseen-100": {
        "N": 100,
        "betelgeuze_top1_k": 55,
        "smina_top1_k": 46,
        "betelgeuze_pb_chem_valid_k": 100,
        "betelgeuze_best_pol_le_2A_k": 76,
        "mcnemar_sealed_string": "0.136",
        "sealed_table": "BENCHMARK_CARD §1 PB-Unseen-100 row",
    },
    "Sealed-R3": {
        "N": 180,
        "betelgeuze_top1_k": 87,
        "smina_top1_k": 81,
        "betelgeuze_pb_chem_valid_k": 180,
        "betelgeuze_best_pol_le_2A_k": 136,
        "mcnemar_sealed_string": "0.345",
        "sealed_table": "BENCHMARK_CARD §1 Sealed-R3 overall row",
    },
    "Sealed-R3-SourceA": {
        "N": 41,
        "betelgeuze_top1_k": 30,
        "smina_top1_k": 27,
        "betelgeuze_pb_chem_valid_k": 41,
        "betelgeuze_best_pol_le_2A_k": 38,
        "sealed_table": "BENCHMARK_CARD §1 Source A row",
    },
    "Sealed-R3-SourceB": {
        "N": 52,
        "betelgeuze_top1_k": 37,
        "smina_top1_k": 35,
        "betelgeuze_pb_chem_valid_k": 52,
        "betelgeuze_best_pol_le_2A_k": 44,
        "sealed_table": "BENCHMARK_CARD §1 Source B row",
    },
    "Sealed-R3-SourceC": {
        "N": 87,
        "betelgeuze_top1_k": 20,
        "smina_top1_k": 19,
        "betelgeuze_pb_chem_valid_k": 87,
        "betelgeuze_best_pol_le_2A_k": 54,
        "sealed_table": "BENCHMARK_CARD §1 Source C row",
    },
    "Sealed-R4-Drug": {
        "N": 120,
        "betelgeuze_top1_k": 62,
        "smina_top1_k": 47,
        "betelgeuze_pb_chem_valid_k": 119,
        "mcnemar_sealed_string": "0.00813",
        "sealed_table": "BENCHMARK_CARD §2 Sealed-R4-Drug row",
    },
    "DRUG_LIKE_SEALED_398": {
        "N": 398,
        "betelgeuze_top1_k": 253,
        "smina_top1_k": 229,
        "betelgeuze_pb_chem_valid_k": 398,
        "betelgeuze_best_pol_le_2A_k": 334,
        "mcnemar_sealed_string": "0.0210",
        "sealed_table": "BENCHMARK_CARD §1 Drug-like pooled row",
    },
    "ALL4_SEALED_485": {
        "N": 485,
        "betelgeuze_top1_k": 273,
        "smina_top1_k": 248,
        "betelgeuze_pb_chem_valid_k": 485,
        "betelgeuze_best_pol_le_2A_k": 388,
        "mcnemar_sealed_string": "0.0223",
        "sealed_table": "BENCHMARK_CARD §1 All 4 cohorts pooled row",
    },
}

STRATUM_NAMES = [
    "ALL_ORIGINAL",
    "BB_OVERLAP",
    BB_OVERLAP_NOT_DETECTED,
    "UNKNOWN_SEPARATE",
    "SITE_GE_040_MAXDIR",
    "SITE_CLEAN_MAXDIR",
    "SITE_GE_040_BIDIR",
    "SITE_CLEAN_BIDIR",
    "LIGAND_SIMILAR",
    "LIGAND_CLEAN",
    "ANY_KNOWN_OVERLAP",
    "ANY_KNOWN_CLEAN",
]
BB_FAMILY_STRATA = [
    "ALL_ORIGINAL",
    "BB_OVERLAP",
    BB_OVERLAP_NOT_DETECTED,
    "UNKNOWN_SEPARATE",
]
SITE_MAXDIR_STRATA = [
    "ALL_ORIGINAL",
    "SITE_GE_040_MAXDIR",
    "SITE_CLEAN_MAXDIR",
    "UNKNOWN_SEPARATE",
]
SITE_BIDIR_STRATA = [
    "ALL_ORIGINAL",
    "SITE_GE_040_BIDIR",
    "SITE_CLEAN_BIDIR",
    "UNKNOWN_SEPARATE",
]
LIGAND_STRATA = [
    "ALL_ORIGINAL",
    "LIGAND_SIMILAR",
    "LIGAND_CLEAN",
    "UNKNOWN_SEPARATE",
]
ANY_KNOWN_STRATA = [
    "ALL_ORIGINAL",
    "ANY_KNOWN_OVERLAP",
    "ANY_KNOWN_CLEAN",
    "UNKNOWN_SEPARATE",
]
BB_SENSITIVITY_STRATA = [
    "ALL_ORIGINAL",
    "BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE",
    "UNKNOWN_SEPARATE_NOT_BB",
    "NON_BB_ONLY_OVERLAP_KNOWN",
    "TRULY_CLEAN_KNOWN",
]


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{__import__('os').getpid()}")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


# ---------------------------------------------------------------------------
# Exact statistics helpers (pure stdlib)
# ---------------------------------------------------------------------------


def wilson_ci(
    k: int, n: int, z: float = WILSON_Z
) -> list[float | None]:
    """Wilson score 95% CI in percentage points; n=0 -> [None, None]."""
    if n <= 0:
        return [None, None]
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = (
        z
        * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
        / denom
    )
    lo = max(0.0, center - half) * 100.0
    hi = min(1.0, center + half) * 100.0
    return [round(lo, 6), round(hi, 6)]


def mcnemar_exact_two_sided(b: int, c: int) -> float:
    """Exact two-sided binomial McNemar p-value (p=0.5, b+c discordant).

    b = Betelgeuze-only wins, c = smina-only wins. b+c=0 -> 1.0.
    Two-sided p = min(1, 2 * sum_{i=0}^{min(b,c)} C(b+c,i)/2^(b+c)).
    """
    if b < 0 or c < 0:
        raise ValueError("discordant counts must be non-negative")
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / float(2**n)
    return min(1.0, 2.0 * tail)


def _hypergeom_pmf(a: int, b: int, c: int, d: int, x: int) -> float:
    r1 = a + b
    r2 = c + d
    c1 = a + c
    total = r1 + r2
    if x < max(0, c1 - r2) or x > min(r1, c1):
        return 0.0
    return (
        math.comb(r1, x)
        * math.comb(r2, c1 - x)
        / float(math.comb(total, c1))
    )


def fisher_exact_two_sided(
    a: int, b: int, c: int, d: int
) -> float:
    """Exact two-sided Fisher test for [[a,b],[c,d]] (sum p<=p_obs)."""
    for v in (a, b, c, d):
        if v < 0:
            raise ValueError("Fisher table counts must be non-negative")
    total = a + b + c + d
    if total == 0:
        return 1.0
    r1 = a + b
    c1 = a + c
    r2 = c + d
    lo = max(0, c1 - r2)
    hi = min(r1, c1)
    p_obs = _hypergeom_pmf(a, b, c, d, a)
    probs = [
        _hypergeom_pmf(a, b, c, d, x) for x in range(lo, hi + 1)
    ]
    p = sum(pr for pr in probs if pr <= p_obs * (1.0 + 1e-12))
    return min(1.0, max(0.0, p))


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        raise ValueError("empty values")
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def bootstrap_did_paired(
    diffs_overlap: Sequence[float],
    diffs_clean: Sequence[float],
    *,
    seed: int = BOOTSTRAP_SEED,
    B: int = BOOTSTRAP_B,
) -> dict[str, Any] | None:
    """Paired-case stratified bootstrap 95% CI for difference-in-differences.

    Point = (mean(Betelgeuze-smina)_overlap -
             mean(Betelgeuze-smina)_clean) * 100 percentage points.
    Resampling unit: paired cases within each stratum independently with
    replacement, B replicates, seed=20261226. Deterministic pure Python.
    """
    n_ov = len(diffs_overlap)
    n_cl = len(diffs_clean)
    if n_ov == 0 or n_cl == 0:
        return None
    d_ov = [float(x) for x in diffs_overlap]
    d_cl = [float(x) for x in diffs_clean]
    point = (mean(d_ov) - mean(d_cl)) * 100.0
    rng = random.Random(seed)
    boot: list[float] = []
    for _ in range(B):
        s_ov = 0.0
        for _ in range(n_ov):
            s_ov += d_ov[rng.randrange(n_ov)]
        s_cl = 0.0
        for _ in range(n_cl):
            s_cl += d_cl[rng.randrange(n_cl)]
        boot.append(
            (s_ov / n_ov - s_cl / n_cl) * 100.0
        )
    boot.sort()
    return {
        "point_pp": round(point, 6),
        "bootstrap_95ci_pp": [
            round(_percentile(boot, 0.025), 6),
            round(_percentile(boot, 0.975), 6),
        ],
        "B": int(B),
        "seed": int(seed),
        "n_paired_overlap": n_ov,
        "n_paired_clean": n_cl,
        "resampling_unit": (
            "paired cases within stratum independently with replacement "
            "(d_i = Betelgeuze success - smina success; DiD = mean(d)_overlap "
            "- mean(d)_clean)"
        ),
    }


# ---------------------------------------------------------------------------
# Multiplicity adjustments (P1-02) and target/cluster-unit metrics (P1-04)
# ---------------------------------------------------------------------------


def _validated_p_values(
    p_values: Mapping[str, float],
) -> dict[str, float]:
    if not isinstance(p_values, Mapping):
        raise TypeError("p_values must be a mapping of test name -> p-value")
    out: dict[str, float] = {}
    for name, raw in p_values.items():
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(f"invalid p-value for {name!r}: {raw!r}")
        value = float(raw)
        if not math.isfinite(value) or value < 0.0 or value > 1.0:
            raise ValueError(
                f"p-value out of [0, 1] for {name!r}: {value!r}"
            )
        out[str(name)] = value
    return out


def bonferroni_adjust(
    p_values: Mapping[str, float], *, m: int | None = None
) -> dict[str, float]:
    """Bonferroni-adjusted p-values: min(1, p_i * m), m=N by default."""
    values = _validated_p_values(p_values)
    if not values and m is None:
        return {}
    tests = len(values) if m is None else int(m)
    if tests <= 0:
        raise ValueError("Bonferroni m must be a positive integer")
    if tests < len(values):
        raise ValueError("Bonferroni m must be >= number of p-values")
    return {
        name: min(1.0, p * float(tests))
        for name, p in sorted(values.items())
    }


def holm_bonferroni_adjust(
    p_values: Mapping[str, float],
) -> dict[str, float]:
    """Holm-Bonferroni step-down adjusted p-values (deterministic order).

    Sort p_(1) <= ... <= p_(m) (ties broken by test name), then
    p_adj_(i) = min(1, max_{j<=i} (m-j+1) * p_(j)).
    """
    values = _validated_p_values(p_values)
    m = len(values)
    if m == 0:
        return {}
    ordered = sorted(values.items(), key=lambda item: (item[1], item[0]))
    adjusted: dict[str, float] = {}
    running_max = 0.0
    for rank, (name, raw_p) in enumerate(ordered, start=1):
        multiplier = m - rank + 1
        running_max = max(running_max, raw_p * float(multiplier))
        adjusted[name] = min(1.0, running_max)
    return {name: adjusted[name] for name in sorted(adjusted)}


def _compute_clean_stratum_multiplicity(
    comparisons: Mapping[str, Mapping[str, Any]],
    *,
    family: str,
    test_family: str,
    official_stratum_name: str,
    stratum_name_korean: str | None,
    separate_from_test_family: str | None = None,
) -> dict[str, Any]:
    """Multiplicity corrections for one 5-cohort clean-stratum family."""
    nominal: dict[str, float] = {}
    per_cohort: dict[str, Any] = {}
    for cohort in INDIVIDUAL_COHORT_KEYS:
        comp = comparisons[cohort][family]
        summary = comp["clean_stratum_betelgeuze_vs_smina"]
        b = int(summary["betelgeuze_only_win"])
        c = int(summary["smina_only_win"])
        raw_p = mcnemar_exact_two_sided(b, c)
        nominal[cohort] = raw_p
        per_cohort[cohort] = {
            "N": int(summary["N"]),
            "betelgeuze_top1_k": int(summary["betelgeuze_top1_k"]),
            "betelgeuze_top1_pct": summary["betelgeuze_top1_pct"],
            "smina_top1_k": int(summary["smina_top1_k"]),
            "smina_top1_pct": summary["smina_top1_pct"],
            "delta_top1_pp": summary["delta_top1_pp"],
            "betelgeuze_only_win": b,
            "smina_only_win": c,
            "nominal_exact_mcnemar_p": round(raw_p, 12),
            "nominal_exact_mcnemar_p_unrounded": raw_p,
            "nominal_p_lt_0_05": bool(raw_p < MULTIPLICITY_ALPHA),
        }
    bonf = bonferroni_adjust(nominal)
    holm = holm_bonferroni_adjust(nominal)
    ordered = sorted(nominal.items(), key=lambda item: (item[1], item[0]))
    m = len(nominal)
    holm_steps = []
    running_max = 0.0
    for rank, (cohort, raw_p) in enumerate(ordered, start=1):
        multiplier = m - rank + 1
        raw_adj = raw_p * float(multiplier)
        running_max = max(running_max, raw_adj)
        adj = min(1.0, running_max)
        holm_steps.append(
            {
                "rank": rank,
                "cohort": cohort,
                "nominal_exact_mcnemar_p": round(raw_p, 12),
                "multiplier_m_minus_rank_plus_1": multiplier,
                "uncapped_adjusted_p": raw_adj,
                "holm_adjusted_p": round(adj, 12),
                "reject_at_0_05": bool(adj < MULTIPLICITY_ALPHA),
            }
        )
    for cohort in per_cohort:
        raw_p = nominal[cohort]
        per_cohort[cohort].update(
            {
                "bonferroni_adjusted_p": round(bonf[cohort], 12),
                "holm_bonferroni_adjusted_p": round(holm[cohort], 12),
                "bonferroni_reject_at_0_05": bool(
                    bonf[cohort] < MULTIPLICITY_ALPHA
                ),
                "holm_reject_at_0_05": bool(
                    holm[cohort] < MULTIPLICITY_ALPHA
                ),
                "test_role": "exploratory",
            }
        )
    r4_nominal = nominal["Sealed-R4-Drug"]
    r4_bonf = bonf["Sealed-R4-Drug"]
    r4_holm = holm["Sealed-R4-Drug"]
    bonf_sig_count = sum(
        1 for v in bonf.values() if v < MULTIPLICITY_ALPHA
    )
    holm_sig_count = sum(
        1 for v in holm.values() if v < MULTIPLICITY_ALPHA
    )
    out: dict[str, Any] = {
        "test_family": test_family,
        "official_stratum_name": official_stratum_name,
        "stratum_name_korean": stratum_name_korean,
        "test_role": "exploratory",
        "post_hoc": True,
        "preregistered": False,
        "cohorts_in_family": list(INDIVIDUAL_COHORT_KEYS),
        "n_tests": m,
        "alpha": MULTIPLICITY_ALPHA,
        "nominal_tests": per_cohort,
        "bonferroni": {
            "method": "Bonferroni: min(1, p_i * m)",
            "m": m,
            "alpha": MULTIPLICITY_ALPHA,
            "adjusted_p_values": {
                k: round(v, 12) for k, v in bonf.items()
            },
            "reject_at_0_05": {
                k: bool(v < MULTIPLICITY_ALPHA)
                for k, v in bonf.items()
            },
            "any_reject_at_0_05": any(
                v < MULTIPLICITY_ALPHA for v in bonf.values()
            ),
        },
        "holm_bonferroni": {
            "method": (
                "Holm-Bonferroni step-down: sort ascending (ties by "
                "cohort name), p_adj_(i)=min(1, max_{j<=i} "
                "(m-j+1)*p_(j))"
            ),
            "m": m,
            "alpha": MULTIPLICITY_ALPHA,
            "ordered_cohorts": [name for name, _ in ordered],
            "steps": holm_steps,
            "adjusted_p_values": {
                k: round(v, 12) for k, v in holm.items()
            },
            "reject_at_0_05": {
                k: bool(v < MULTIPLICITY_ALPHA)
                for k, v in holm.items()
            },
            "any_reject_at_0_05": any(
                v < MULTIPLICITY_ALPHA for v in holm.values()
            ),
        },
        "sealed_r4_drug": {
            "N": int(per_cohort["Sealed-R4-Drug"]["N"]),
            "delta_top1_pp": per_cohort["Sealed-R4-Drug"][
                "delta_top1_pp"
            ],
            "nominal_exact_mcnemar_p": round(r4_nominal, 12),
            "bonferroni_adjusted_p": round(r4_bonf, 12),
            "holm_bonferroni_adjusted_p": round(r4_holm, 12),
            "alpha": MULTIPLICITY_ALPHA,
            "nominal_p_lt_0_05": bool(r4_nominal < MULTIPLICITY_ALPHA),
            "bonferroni_reject_at_0_05": bool(
                r4_bonf < MULTIPLICITY_ALPHA
            ),
            "holm_reject_at_0_05": bool(r4_holm < MULTIPLICITY_ALPHA),
            "significant_after_multiplicity_adjustment": False,
            "test_role": "exploratory",
        },
        "significant_cohort_count_after_bonferroni": bonf_sig_count,
        "significant_cohort_count_after_holm": holm_sig_count,
        "any_cohort_statistically_superior_after_multiplicity_adjustment": (
            bonf_sig_count > 0 or holm_sig_count > 0
        ),
        "families_are_separate_not_combined": True,
        "corrected_verdict_ko": R4_CORRECTED_VERDICT_KO,
        "corrected_verdict_en": R4_CORRECTED_VERDICT_EN,
        "unified_superiority_conclusion_ko": (
            UNIFIED_SUPERIORITY_CONCLUSION_KO
        ),
        "unified_superiority_conclusion_en": (
            UNIFIED_SUPERIORITY_CONCLUSION_EN
        ),
    }
    if separate_from_test_family is not None:
        out["separate_exploratory_family"] = True
        out["separate_from_test_family"] = separate_from_test_family
        out["not_combined_with_bb_family"] = True
    else:
        out["separate_exploratory_family"] = True
    return out


def compute_bb_overlap_not_detected_multiplicity(
    comparisons: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Multiplicity corrections for the 5-cohort BB_OVERLAP_NOT_DETECTED family."""
    return _compute_clean_stratum_multiplicity(
        comparisons,
        family="BB",
        test_family=BB_MULTIPLICITY_TEST_FAMILY,
        official_stratum_name=BB_OVERLAP_NOT_DETECTED,
        stratum_name_korean=BB_OVERLAP_NOT_DETECTED_KOR,
    )


def compute_site_clean_bidir_multiplicity(
    comparisons: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Multiplicity corrections for the distinct SITE_CLEAN_BIDIR family."""
    return _compute_clean_stratum_multiplicity(
        comparisons,
        family="SITE_BIDIR",
        test_family=SITE_CLEAN_BIDIR_MULTIPLICITY_TEST_FAMILY,
        official_stratum_name="SITE_CLEAN_BIDIR",
        stratum_name_korean=None,
        separate_from_test_family=BB_MULTIPLICITY_TEST_FAMILY,
    )


def _paired_case_success(
    cases: Mapping[str, Mapping[str, Any]], pid: str
) -> tuple[bool, bool]:
    case = cases[pid]
    bg = case["r35"]["success"]
    sm = case["smina"]["success"]
    if not isinstance(bg, bool) or not isinstance(sm, bool):
        raise ValueError(
            f"fail-closed: missing/non-bool paired success for {pid!r}"
        )
    return bg, sm


def group_cases_by_cluster(
    pids: Sequence[str],
    cases: Mapping[str, Mapping[str, Any]],
    cluster_map: Mapping[str, str],
) -> list[dict[str, Any]]:
    """Group scope PDB cases by assigned sequence cluster (deterministic)."""
    groups: dict[str, list[str]] = defaultdict(list)
    missing = [pid for pid in pids if pid not in cluster_map]
    if missing:
        raise KeyError(f"missing cluster assignment for cases: {missing[:20]}")
    seen: set[str] = set()
    for pid in pids:
        if pid in seen:
            raise ValueError(f"duplicate case in scope: {pid!r}")
        seen.add(pid)
        groups[str(cluster_map[pid])].append(pid)
    records: list[dict[str, Any]] = []
    for cluster_id in sorted(groups):
        group_pids = sorted(groups[cluster_id])
        bg_vals = []
        sm_vals = []
        for pid in group_pids:
            bg, sm = _paired_case_success(cases, pid)
            bg_vals.append(bg)
            sm_vals.append(sm)
        n = len(group_pids)
        records.append(
            {
                "cluster_id": cluster_id,
                "pdb_ids": group_pids,
                "N": n,
                "betelgeuze_top1_k": sum(1 for v in bg_vals if v),
                "smina_top1_k": sum(1 for v in sm_vals if v),
                "betelgeuze_only_win": sum(
                    1 for b, s in zip(bg_vals, sm_vals) if b and not s
                ),
                "smina_only_win": sum(
                    1 for b, s in zip(bg_vals, sm_vals) if not b and s
                ),
            }
        )
    return records


def cluster_macro_averaged_accuracy(
    cluster_records: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Equal-weight-per-sequence-cluster macro success rates and delta."""
    records = sorted(
        cluster_records, key=lambda rec: str(rec["cluster_id"])
    )
    if not records:
        return None
    bg_rates: list[float] = []
    sm_rates: list[float] = []
    sizes: list[int] = []
    for rec in records:
        n = int(rec["N"])
        if n <= 0:
            raise ValueError(
                f"cluster {rec['cluster_id']!r} has non-positive N={n}"
            )
        bg_rates.append(int(rec["betelgeuze_top1_k"]) / float(n))
        sm_rates.append(int(rec["smina_top1_k"]) / float(n))
        sizes.append(n)
    macro_bg = mean(bg_rates)
    macro_sm = mean(sm_rates)
    return {
        "n_clusters": len(records),
        "n_cases": sum(sizes),
        "equal_weight_per_cluster": True,
        "betelgeuze_cluster_macro_pct": round(macro_bg * 100.0, 6),
        "smina_cluster_macro_pct": round(macro_sm * 100.0, 6),
        "delta_pp": round((macro_bg - macro_sm) * 100.0, 6),
        "cluster_size_min": min(sizes),
        "cluster_size_max": max(sizes),
        "cluster_size_mean": round(mean(sizes), 6),
        "definition": (
            "unweighted mean over sequence clusters of per-cluster "
            "top-1 success rate (k_c / N_c); each unique sequence cluster "
            "has equal weight regardless of case count"
        ),
    }


def select_cluster_representatives(
    cluster_records: Sequence[Mapping[str, Any]],
) -> dict[str, str]:
    """Deterministic one representative per cluster: first sorted PDB ID."""
    reps: dict[str, str] = {}
    for rec in sorted(
        cluster_records, key=lambda item: str(item["cluster_id"])
    ):
        pids = sorted(str(p) for p in rec.get("pdb_ids", []))
        if not pids:
            raise ValueError(
                f"cluster {rec.get('cluster_id')!r} has no PDB IDs"
            )
        reps[str(rec["cluster_id"])] = pids[0]
    return reps


def _success_only_stats(
    pids: Sequence[str],
    cases: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Paired top-1 success statistics using only success fields."""
    n = len(pids)
    if n == 0:
        raise ValueError("success summary requires at least one case")
    bg_k = 0
    sm_k = 0
    b = 0
    c = 0
    for pid in pids:
        bg, sm = _paired_case_success(cases, pid)
        bg_k += int(bg)
        sm_k += int(sm)
        b += int(bg and not sm)
        c += int(sm and not bg)
    return {
        "N": n,
        "betelgeuze_top1_k": bg_k,
        "betelgeuze_top1_pct": round(bg_k / n * 100.0, 6),
        "betelgeuze_wilson_95ci": wilson_ci(bg_k, n),
        "smina_top1_k": sm_k,
        "smina_top1_pct": round(sm_k / n * 100.0, 6),
        "smina_wilson_95ci": wilson_ci(sm_k, n),
        "delta_top1_pp": round((bg_k - sm_k) / n * 100.0, 6),
        "betelgeuze_only_win": b,
        "smina_only_win": c,
        "mcnemar_exact_two_sided_p": round(
            mcnemar_exact_two_sided(b, c), 12
        ),
    }


def cluster_bootstrap_paired_delta(
    cluster_records: Sequence[Mapping[str, Any]],
    *,
    seed: int = BOOTSTRAP_SEED,
    B: int = BOOTSTRAP_B,
) -> dict[str, Any] | None:
    """Sequence-cluster paired bootstrap 95% CI for Betelgeuze - smina.

    Resampling unit = sequence cluster with replacement (all paired PDB
    cases in each sampled cluster are included). Reports both case-weighted
    and equal-weight-per-cluster macro delta CIs from the same draws.
    """
    if int(B) <= 0:
        raise ValueError("B must be a positive integer")
    records = sorted(
        cluster_records, key=lambda rec: str(rec["cluster_id"])
    )
    if not records:
        return None
    compact: list[tuple[int, int, int, float, float]] = []
    for rec in records:
        n = int(rec["N"])
        if n <= 0:
            raise ValueError(
                f"cluster {rec['cluster_id']!r} has non-positive N={n}"
            )
        bg_k = int(rec["betelgeuze_top1_k"])
        sm_k = int(rec["smina_top1_k"])
        if bg_k < 0 or sm_k < 0 or bg_k > n or sm_k > n:
            raise ValueError(
                f"cluster {rec['cluster_id']!r} k out of range"
            )
        compact.append(
            (
                n,
                bg_k,
                sm_k,
                bg_k / float(n),
                sm_k / float(n),
            )
        )
    m = len(compact)
    total_n = sum(item[0] for item in compact)
    total_bg = sum(item[1] for item in compact)
    total_sm = sum(item[2] for item in compact)
    point_case = (total_bg - total_sm) / float(total_n) * 100.0
    macro_bg = mean(item[3] for item in compact)
    macro_sm = mean(item[4] for item in compact)
    point_macro = (macro_bg - macro_sm) * 100.0
    rng = random.Random(seed)
    case_boot: list[float] = []
    macro_boot: list[float] = []
    for _ in range(int(B)):
        draw_n = 0
        draw_bg = 0
        draw_sm = 0
        draw_macro_bg = 0.0
        draw_macro_sm = 0.0
        for _ in range(m):
            rec = compact[rng.randrange(m)]
            draw_n += rec[0]
            draw_bg += rec[1]
            draw_sm += rec[2]
            draw_macro_bg += rec[3]
            draw_macro_sm += rec[4]
        case_boot.append((draw_bg - draw_sm) / float(draw_n) * 100.0)
        macro_boot.append(
            (draw_macro_bg / m - draw_macro_sm / m) * 100.0
        )
    case_boot.sort()
    macro_boot.sort()
    case_ci = [
        round(_percentile(case_boot, 0.025), 6),
        round(_percentile(case_boot, 0.975), 6),
    ]
    macro_ci = [
        round(_percentile(macro_boot, 0.025), 6),
        round(_percentile(macro_boot, 0.975), 6),
    ]
    return {
        "point_pp": round(point_case, 6),
        "bootstrap_95ci_pp": case_ci,
        "cluster_macro_point_pp": round(point_macro, 6),
        "cluster_macro_bootstrap_95ci_pp": macro_ci,
        "case_weighted": {
            "point_pp": round(point_case, 6),
            "bootstrap_95ci_pp": case_ci,
        },
        "cluster_macro_averaged": {
            "point_pp": round(point_macro, 6),
            "bootstrap_95ci_pp": macro_ci,
        },
        "B": int(B),
        "seed": int(seed),
        "n_clusters": m,
        "n_cases": total_n,
        "resampling_unit": (
            "sequence cluster (MMseqs2 30% id / 80% span connected "
            "component) with replacement; all paired PDB cases in each "
            "sampled cluster are included"
        ),
        "statistic": (
            "(Betelgeuze rate - smina rate) * 100 percentage points; "
            "paired PDB cases within cluster; percentile 95% CI"
        ),
    }


# ---------------------------------------------------------------------------
# Raw prediction loading
# ---------------------------------------------------------------------------


def _strict_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _strict_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _prediction_record(
    pdb_id_raw: str,
    *,
    engine: str,
    success: Any,
    top1_rmsd: Any,
    pb_chem_valid: Any,
    best_polished_rmsd_valid: Any = None,
    source_group: Any = None,
    status: Any = None,
) -> dict[str, Any]:
    return {
        "pdb_id": str(pdb_id_raw).strip().lower(),
        "pdb_id_raw": str(pdb_id_raw),
        "engine": engine,
        "status": status,
        "success": _strict_bool(success),
        "top1_rmsd": _strict_float(top1_rmsd),
        "pb_chem_valid": _strict_bool(pb_chem_valid),
        "best_polished_rmsd_valid": _strict_float(
            best_polished_rmsd_valid
        ),
        "source_group": source_group,
    }


def _load_r35_rows(path: Path) -> dict[str, dict[str, Any]]:
    doc = load_json(path)
    rows = doc["rows"]
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        cfg = row.get("configs", {}).get(R35_CONFIG)
        if not isinstance(cfg, Mapping):
            raise ValueError(
                f"{path}: missing config {R35_CONFIG} for row {row.get('pdb_id')}"
            )
        rec = _prediction_record(
            row["pdb_id"],
            engine="betelgeuze_v2_ils_r35_mc_b0",
            success=cfg.get("pb_valid_and_le2"),
            top1_rmsd=cfg.get("top1_rmsd"),
            pb_chem_valid=cfg.get("pb_chem_valid"),
            best_polished_rmsd_valid=row.get(
                "best_polished_rmsd_valid"
            ),
            source_group=row.get("source_group"),
            status=row.get("status"),
        )
        pid = rec["pdb_id"]
        if pid in out:
            raise ValueError(f"{path}: duplicate pdb_id {pid}")
        out[pid] = rec
    return out


def _load_smina_rows(path: Path) -> dict[str, dict[str, Any]]:
    doc = load_json(path)
    rows = doc["rows"]
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        rec = _prediction_record(
            row["pdb_id"],
            engine="smina",
            success=row.get("pb_valid_and_le2"),
            top1_rmsd=row.get("top1_rmsd"),
            pb_chem_valid=row.get("pb_chem_valid"),
            best_polished_rmsd_valid=None,
            source_group=row.get("source_group"),
            status=row.get("status"),
        )
        pid = rec["pdb_id"]
        if pid in out:
            raise ValueError(f"{path}: duplicate pdb_id {pid}")
        out[pid] = rec
    return out


def _file_meta(path: Path, role: str, used: bool = True) -> dict[str, Any]:
    exists = path.is_file()
    return {
        "path": str(path),
        "role": role,
        "used_for_metrics": used,
        "exists": exists,
        "bytes": path.stat().st_size if exists else None,
        "sha256": sha256_file(path) if exists else None,
    }


def load_raw_prediction_sources() -> dict[str, Any]:
    """Load the five raw per-case cohorts and return provenance."""
    base: dict[str, dict[str, dict[str, Any]]] = {}
    sources: list[dict[str, Any]] = []
    for cohort, spec in BASE_COHORT_RAW_SPECS.items():
        r35 = _load_r35_rows(spec["r35"])
        smina = _load_smina_rows(spec["smina"])
        if len(r35) != spec["raw_cases"] or len(smina) != spec["raw_cases"]:
            raise ValueError(
                f"{cohort}: expected {spec['raw_cases']} rows, got "
                f"r35={len(r35)} smina={len(smina)}"
            )
        if set(r35) != set(smina):
            raise ValueError(
                f"{cohort}: r35/smina PDB ID sets differ: "
                f"{sorted(set(r35) ^ set(smina))[:20]}"
            )
        base[cohort] = {"r35": r35, "smina": smina}
        sources.append(
            _file_meta(spec["r35"], f"{cohort} R3.5-MC-B0 raw rows")
        )
        sources.append(
            _file_meta(spec["smina"], f"{cohort} smina paired raw rows")
        )
        if spec.get("r35_eval") is not None:
            sources.append(
                _file_meta(
                    spec["r35_eval"],
                    f"{cohort} step4_r3 eval rows (provenance only; "
                    "R3.5-MC-B0 metrics taken from step4_r35 file)",
                    used=False,
                )
            )
    # supplementary manifests and R4 summary provenance
    for p, role in [
        (
            R3_DIR / "sealed_r3_manifest.json",
            "Sealed-R3 manifest (source_group A/B/C verification)",
        ),
        (
            R3_DIR / "train_r3_manifest.json",
            "R3 training manifest (4,269 cases; provenance only)",
        ),
        (
            R4_GATE_DIR / "sealed_r4_drug_manifest.json",
            "Sealed-R4-Drug manifest (120 cases; provenance only)",
        ),
        (
            R4_GATE_DIR / "gate1c_summary.json",
            "R4 Gate 1C summary (sealed headline Mcnemar verification)",
        ),
    ]:
        sources.append(_file_meta(p, role, used=False))
    # unscrambled R3.5 files if present (inspected provenance)
    for p in sorted(R35_DIR.glob("unscrambled_*.json")):
        sources.append(
            _file_meta(
                p,
                "R3.5 unscrambled diagnostic rows (not used for sealed "
                "headline; provenance only)",
                used=False,
            )
        )
    return {"base_records": base, "provenance": sources}


def _verify_manifest_sources(
    base_records: Mapping[str, Mapping[str, Mapping[str, Any]]]
) -> dict[str, Any]:
    """Verify Sealed-R3 A/B/C source groups against manifest; R4 count."""
    out: dict[str, Any] = {}
    manifest_path = R3_DIR / "sealed_r3_manifest.json"
    manifest = load_json(manifest_path)
    by_group: dict[str, set[str]] = defaultdict(set)
    manifest_pdbs: set[str] = set()
    for case in manifest["cases"]:
        pid = str(case["pdb_id"]).lower()
        manifest_pdbs.add(pid)
        sg = case.get("source_group")
        if sg:
            by_group[sg].add(pid)
    r35 = base_records["Sealed-R3"]["r35"]
    r35_group_map: dict[str, set[str]] = defaultdict(set)
    for pid, rec in r35.items():
        r35_group_map[str(rec.get("source_group"))].add(pid)
    checks = {}
    for code, label in R3_SOURCE_GROUPS.items():
        checks[code] = {
            "source_group": label,
            "manifest_count": len(by_group.get(label, set())),
            "raw_rows_count": len(r35_group_map.get(label, set())),
            "pdb_id_sets_equal": by_group.get(label, set())
            == r35_group_map.get(label, set()),
        }
    r3_all_equal = set(r35) == manifest_pdbs
    r4_manifest = load_json(
        R4_GATE_DIR / "sealed_r4_drug_manifest.json"
    )
    r4_pdbs = {
        str(c["pdb_id"]).lower() for c in r4_manifest["cases"]
    }
    out["sealed_r3"] = {
        "manifest_path": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "manifest_total": manifest.get("total"),
        "raw_r35_rows": len(r35),
        "all_pdb_ids_equal_manifest": r3_all_equal,
        "source_group_checks": checks,
    }
    out["sealed_r4_drug"] = {
        "manifest_total": r4_manifest.get("total"),
        "raw_r35_rows": len(base_records["Sealed-R4-Drug"]["r35"]),
        "pdb_id_sets_equal": set(
            base_records["Sealed-R4-Drug"]["r35"]
        )
        == r4_pdbs,
    }
    return out


# ---------------------------------------------------------------------------
# Stage 1.4 RR7 mapping and flag construction
# ---------------------------------------------------------------------------


def load_stage1_4_mapping(
    detail_path: Path = STAGE14_DETAIL_JSON,
    evidence_path: Path = STAGE14_EVIDENCE_JSON,
) -> dict[str, Any]:
    """Verify exact Stage 1.4 counts and build PDB -> RR7 flag mapping."""
    if not detail_path.is_file() or not evidence_path.is_file():
        raise FileNotFoundError(
            "Stage 1.4 detail cache/evidence missing: "
            f"{detail_path} / {evidence_path}"
        )
    detail = load_json(detail_path)
    stage14_ev = load_json(evidence_path)
    span_rows = detail["span_597_analysis_detail"]["pair_rows"]
    day0_rows = detail["day0_gapped_ligand_audit"]["pair_rows"]
    if len(span_rows) != EXPECTED_SPAN_PAIRS:
        raise ValueError(f"span pair count {len(span_rows)} != 597")
    bb_rows = [
        r
        for r in span_rows
        if r["query_role"] == "LIGAND_BINDING_CHAIN"
        and r["target_role"] == "LIGAND_BINDING_CHAIN"
    ]
    if len(bb_rows) != EXPECTED_BB_PAIRS:
        raise ValueError(f"B-B pair count {len(bb_rows)} != 570")
    if len(day0_rows) != EXPECTED_BB_PAIRS:
        raise ValueError(f"day0 pair count {len(day0_rows)} != 570")
    day0_by_key = {
        (r["query_seq_sha256"], r["target_seq_sha256"]): r
        for r in day0_rows
    }
    maxdir_rows = [
        r
        for r in day0_rows
        if r.get("max_contact_identity") is not None
        and r["max_contact_identity"] >= 0.40
    ]
    bidir_rows = [
        r
        for r in day0_rows
        if r.get("query_to_target_contact_identity_max") is not None
        and r.get("target_to_query_contact_identity_max") is not None
        and min(
            r["query_to_target_contact_identity_max"],
            r["target_to_query_contact_identity_max"],
        )
        >= 0.40
    ]
    ligand_rows = [
        r
        for r in day0_rows
        if r.get(
            "ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"
        )
    ]
    unknown_pairs = [
        r
        for r in span_rows
        if r["query_role"] == "UNKNOWN_STRUCTURE_MISSING"
        or r["target_role"] == "UNKNOWN_STRUCTURE_MISSING"
    ]
    failed_pdbs = detail["unknowns"]["failed_or_unclassified_pdbs"]
    counts = {
        "span_pairs_total": len(span_rows),
        "binding_binding_pairs": len(bb_rows),
        "maxdir_ge_040_pairs": len(maxdir_rows),
        "bidir_ge_040_pairs": len(bidir_rows),
        "ligand_similar_pairs": len(ligand_rows),
        "unknown_side_pairs": len(unknown_pairs),
        "failed_or_unclassified_pdbs": len(failed_pdbs),
    }
    if (
        counts["maxdir_ge_040_pairs"] != EXPECTED_MAXDIR_GE_040_PAIRS
        or counts["bidir_ge_040_pairs"] != EXPECTED_BIDIR_GE_040_PAIRS
        or counts["ligand_similar_pairs"]
        != EXPECTED_LIGAND_SIMILAR_PAIRS
        or counts["unknown_side_pairs"] != EXPECTED_UNKNOWN_SIDE_PAIRS
        or counts["failed_or_unclassified_pdbs"]
        != EXPECTED_FAILED_OR_UNCLASSIFIED_PDBS
    ):
        raise ValueError(
            f"Stage 1.4 counts verification failed: {counts}"
        )
    # Verify Stage 1.4 evidence summary agrees with detail.
    day0_summary = stage14_ev[
        "day0_multimodal_audit_gapped_qaln_taln_and_true_ligands"
    ]
    if day0_summary.get("binding_binding_pairs_total") != 570:
        raise ValueError("Stage 1.4 evidence B-B total mismatch")
    if day0_summary.get("binding_binding_pairs_max_contact_identity_ge_0_40") != 517:
        raise ValueError("Stage 1.4 evidence max-dir >=0.40 mismatch")
    if day0_summary.get("binding_binding_pairs_exact_inchikey") != 18:
        raise ValueError("Stage 1.4 evidence exact IK mismatch")
    if day0_summary.get("binding_binding_pairs_ecfp4_ge_0_85") != 18:
        raise ValueError("Stage 1.4 evidence ECFP4 mismatch")
    if day0_summary.get("binding_binding_pairs_ligand_same_or_similar") != 18:
        raise ValueError("Stage 1.4 evidence ligand same/similar mismatch")
    # PDB -> target sequence hashes from observations + evidence unknown
    # target mapping (the only eval target with no observation is 1a30).
    pdb_hashes: dict[str, set[str]] = defaultdict(set)
    for obs in detail["observations"]:
        pid = str(obs["pdb_id"]).lower()
        pdb_hashes[pid].add(obs["sequence_sha256"])
    unknown_map_ev = stage14_ev[
        "unknowns_and_reproducibility"
    ].get("unknown_hash_to_metadata_pdbs", {})
    eval_unknown_map = unknown_map_ev.get(
        "eval_target_unknown_hashes", {}
    )
    for h, pdbs in eval_unknown_map.items():
        for pid in pdbs:
            pdb_hashes[str(pid).lower()].add(h)
    # Index span pairs by target hash.
    pairs_by_target: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in span_rows:
        pairs_by_target[r["target_seq_sha256"]].append(r)
    # Verify every target hash in span pairs is mapped to >=1 local PDB.
    # build hash -> pdbs map
    hash_to_pdbs: dict[str, set[str]] = defaultdict(set)
    for pid, hs in pdb_hashes.items():
        for h in hs:
            hash_to_pdbs[h].add(pid)
    unmapped_target_hashes = sorted(
        h for h in pairs_by_target if h not in hash_to_pdbs
    )
    if unmapped_target_hashes:
        raise ValueError(
            f"Unmapped Stage 1.4 target hashes: {unmapped_target_hashes}"
        )
    # Verify ligand-similar 54-pair/42-PDB pool from detail cohort
    # breakdown (requested cohort union; includes LIT-PCBA-10).
    cb = detail["per_cohort_breakdown_full"]["cohorts"]
    ligand_pool_pdbs: set[str] = set()
    maxdir_pool_pdbs: set[str] = set()
    cohort_ctx = [
        "CASF-2016",
        "CASF-85",
        "LIT-PCBA",
        "PB-120",
        "PB-Unseen-100",
        "Sealed-R3",
        "Sealed-R4-Drug",
    ]
    for label in cohort_ctx:
        if label in cb:
            ligand_pool_pdbs.update(
                cb[label]["full_cohort"][
                    "d_binding_binding_ligand_same_or_similar"
                ]["eval_pdb_ids"]
            )
            maxdir_pool_pdbs.update(
                cb[label]["full_cohort"][
                    "c_binding_binding_contact_identity_ge_0_40"
                ]["eval_pdb_ids"]
            )
    # pair-derived PDB pools for all observations (eval cohorts are subset);
    # verify stage1.4 ligand pool exactly 42 PDBs.
    ligand_pool_from_obs = sorted(
        {
            p
            for r in ligand_rows
            for p in hash_to_pdbs.get(
                r["target_seq_sha256"], set()
            )
        }
    )
    if len(ligand_pool_pdbs) != EXPECTED_LIGAND_SIMILAR_PDB_POOL:
        raise ValueError(
            f"ligand-similar PDB pool {len(ligand_pool_pdbs)} != {EXPECTED_LIGAND_SIMILAR_PDB_POOL}"
        )
    pair_rows_by_key = {
        (r["query_seq_sha256"], r["target_seq_sha256"]): r
        for r in span_rows
    }
    flag_cache: dict[str, dict[str, Any]] = {}

    def get_pdb_flags(pid_raw: str) -> dict[str, Any]:
        pid = str(pid_raw).lower()
        cached = flag_cache.get(pid)
        if cached is not None:
            return cached
        hs = pdb_hashes.get(pid, set())
        pairs: list[dict[str, Any]] = []
        for h in hs:
            pairs.extend(pairs_by_target.get(h, ()))
        # de-dup pair rows by (query,target)
        seen: set[tuple[str, str]] = set()
        uniq_pairs = []
        for r in pairs:
            key = (r["query_seq_sha256"], r["target_seq_sha256"])
            if key not in seen:
                seen.add(key)
                uniq_pairs.append(r)
        has_unknown = any(
            r["query_role"] == "UNKNOWN_STRUCTURE_MISSING"
            or r["target_role"] == "UNKNOWN_STRUCTURE_MISSING"
            for r in uniq_pairs
        )
        bb_pairs = [
            r
            for r in uniq_pairs
            if r["query_role"] == "LIGAND_BINDING_CHAIN"
            and r["target_role"] == "LIGAND_BINDING_CHAIN"
        ]
        nonbb_known_pairs = [
            r
            for r in uniq_pairs
            if r["query_role"] != "UNKNOWN_STRUCTURE_MISSING"
            and r["target_role"] != "UNKNOWN_STRUCTURE_MISSING"
            and not (
                r["query_role"] == "LIGAND_BINDING_CHAIN"
                and r["target_role"] == "LIGAND_BINDING_CHAIN"
            )
        ]
        known_pairs = [
            r
            for r in uniq_pairs
            if r["query_role"] != "UNKNOWN_STRUCTURE_MISSING"
            and r["target_role"] != "UNKNOWN_STRUCTURE_MISSING"
        ]
        day0_for_pdb = [
            day0_by_key[
                (
                    r["query_seq_sha256"],
                    r["target_seq_sha256"],
                )
            ]
            for r in bb_pairs
            if (
                r["query_seq_sha256"],
                r["target_seq_sha256"],
            )
            in day0_by_key
        ]
        site_maxdir = any(
            r.get("max_contact_identity") is not None
            and r["max_contact_identity"] >= 0.40
            for r in day0_for_pdb
        )
        site_bidir = any(
            r.get("query_to_target_contact_identity_max") is not None
            and r.get("target_to_query_contact_identity_max") is not None
            and min(
                r["query_to_target_contact_identity_max"],
                r["target_to_query_contact_identity_max"],
            )
            >= 0.40
            for r in day0_for_pdb
        )
        ligand_similar = any(
            r.get(
                "ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"
            )
            for r in day0_for_pdb
        )
        flags = {
            "pdb_id": pid,
            "target_sequence_hashes": sorted(hs),
            "has_any_span_pair": bool(uniq_pairs),
            "has_any_known_span_pair": bool(known_pairs),
            "has_unknown_pair": bool(has_unknown),
            "has_bb_overlap": bool(bb_pairs),
            "has_non_bb_only_overlap": bool(nonbb_known_pairs)
            and not bool(bb_pairs)
            and not bool(has_unknown),
            "has_non_bb_known_overlap": bool(nonbb_known_pairs),
            "site_maxdir_ge_040": bool(site_maxdir),
            "site_bidir_ge_040": bool(site_bidir),
            "ligand_similar": bool(ligand_similar),
            "n_span_pairs": len(uniq_pairs),
            "n_bb_pairs": len(bb_pairs),
            "n_unknown_pairs": sum(
                1
                for r in uniq_pairs
                if r["query_role"] == "UNKNOWN_STRUCTURE_MISSING"
                or r["target_role"] == "UNKNOWN_STRUCTURE_MISSING"
            ),
            "n_maxdir_ge_040_pairs": sum(
                1
                for r in day0_for_pdb
                if r.get("max_contact_identity") is not None
                and r["max_contact_identity"] >= 0.40
            ),
            "n_bidir_ge_040_pairs": sum(
                1
                for r in day0_for_pdb
                if r.get("query_to_target_contact_identity_max")
                is not None
                and r.get("target_to_query_contact_identity_max")
                is not None
                and min(
                    r["query_to_target_contact_identity_max"],
                    r["target_to_query_contact_identity_max"],
                )
                >= 0.40
            ),
            "n_ligand_similar_pairs": sum(
                1
                for r in day0_for_pdb
                if r.get(
                    "ligand_same_or_similar_exact_ik_or_ecfp4_ge_0_85"
                )
            ),
        }
        flag_cache[pid] = flags
        return flags

    return {
        "detail": detail,
        "stage14_evidence": stage14_ev,
        "span_rows": span_rows,
        "day0_rows": day0_rows,
        "day0_by_key": day0_by_key,
        "pair_rows_by_key": pair_rows_by_key,
        "pdb_hashes": pdb_hashes,
        "hash_to_pdbs": hash_to_pdbs,
        "eval_unknown_map": eval_unknown_map,
        "get_pdb_flags": get_pdb_flags,
        "verification": {
            "counts": counts,
            "expected": {
                "span_pairs_total": 597,
                "binding_binding_pairs": 570,
                "maxdir_ge_040_pairs": 517,
                "bidir_ge_040_pairs": 459,
                "ligand_similar_pairs": 18,
                "unknown_side_pairs": 15,
                "failed_or_unclassified_pdbs": 17,
            },
            "counts_match": True,
            "ligand_similar_pdb_pool": sorted(ligand_pool_pdbs),
            "ligand_similar_pdb_pool_count": len(ligand_pool_pdbs),
            "ligand_similar_pdb_pool_from_observations_count": len(
                ligand_pool_from_obs
            ),
            "ligand_similar_pair_pool_count": len(ligand_rows),
            "maxdir_pdb_pool_from_cohort_breakdown_count": len(
                maxdir_pool_pdbs
            ),
            "bidir_pdb_pool_note": (
                "bidir 459 pair pool verified at pair level (cohort-scoped); case-level "
                "pool computed from mapped PDB flags"
            ),
            "unknown_eval_target_hash_to_pdbs": eval_unknown_map,
            "detail_path": str(detail_path),
            "detail_sha256": sha256_file(detail_path),
            "detail_bytes": detail_path.stat().st_size,
            "stage1_4_evidence_path": str(evidence_path),
            "stage1_4_evidence_sha256": sha256_file(evidence_path),
            "stage1_4_evidence_bytes": evidence_path.stat().st_size,
        },
    }


# ---------------------------------------------------------------------------
# Cached eval sequence hashes, MMseqs2 30%-id/80%-span clustering, and
# target/cluster-unit metrics (P1-04)
# ---------------------------------------------------------------------------


def _normalize_protein_sequence(value: Any) -> str:
    return "".join(str(value or "").split()).upper()


def read_fasta_hash_sequences(path: Path) -> dict[str, str]:
    """Read cached eval sequences keyed by sequence SHA-256 (fail-closed)."""
    if not path.is_file():
        raise FileNotFoundError(f"cached eval sequence FASTA missing: {path}")
    out: dict[str, str] = {}
    name: str | None = None
    chunks: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith(">"):
            if name is not None:
                seq = _normalize_protein_sequence("".join(chunks))
                if not name.startswith("seq_"):
                    raise ValueError(f"unexpected FASTA header in {path}: {name}")
                digest = name[len("seq_") :].strip().lower()
                if not seq:
                    raise ValueError(f"empty sequence for {name} in {path}")
                actual = hashlib.sha256(seq.encode("utf-8")).hexdigest()
                if actual != digest:
                    raise ValueError(
                        f"FASTA sequence hash mismatch for {name} in {path}"
                    )
                if digest in out:
                    raise ValueError(f"duplicate FASTA header {name} in {path}")
                out[digest] = seq
            name = line[1:].split()[0]
            chunks = []
        else:
            chunks.append(line)
    if name is not None:
        seq = _normalize_protein_sequence("".join(chunks))
        if not name.startswith("seq_"):
            raise ValueError(f"unexpected FASTA header in {path}: {name}")
        digest = name[len("seq_") :].strip().lower()
        if not seq:
            raise ValueError(f"empty sequence for {name} in {path}")
        actual = hashlib.sha256(seq.encode("utf-8")).hexdigest()
        if actual != digest:
            raise ValueError(
                f"FASTA sequence hash mismatch for {name} in {path}"
            )
        if digest in out:
            raise ValueError(f"duplicate FASTA header {name} in {path}")
        out[digest] = seq
    if not out:
        raise ValueError(f"no sequences parsed from {path}")
    return out


def _directory_tree_digest(directory: Path) -> dict[str, Any]:
    files = sorted(directory.glob("*.json")) if directory.is_dir() else []
    digest = hashlib.sha256()
    total_bytes = 0
    for path in files:
        data = path.read_bytes()
        total_bytes += len(data)
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(data).digest())
    return {
        "path": str(directory),
        "pattern": "*.json",
        "file_count": len(files),
        "total_bytes": total_bytes,
        "tree_sha256": digest.hexdigest(),
    }


def load_prior_metadata_entries(
    directory: Path = PRIOR_METADATA_DIR,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Load cached RCSB prior metadata entries (read-only, offline)."""
    if not directory.is_dir():
        raise FileNotFoundError(f"prior metadata cache missing: {directory}")
    entries: dict[str, dict[str, Any]] = {}
    for path in sorted(directory.glob("*.json")):
        doc = load_json(path)
        chunk = doc.get("entries", {}) if isinstance(doc, Mapping) else {}
        if not isinstance(chunk, Mapping):
            continue
        for key, value in chunk.items():
            if isinstance(value, Mapping):
                entries[str(key).strip().lower()] = dict(value)
    if len(entries) < 5000:
        raise ValueError(
            f"prior metadata entries unexpectedly small: {len(entries)}"
        )
    return entries, _directory_tree_digest(directory)


def build_eval_pdb_target_hash_map(
    cohorts: Mapping[str, Mapping[str, Any]],
    target_sequences: Mapping[str, str],
    prior_entries: Mapping[str, Mapping[str, Any]],
) -> dict[str, list[str]]:
    """Map every cohort PDB to its cached official eval target sequence hashes.

    Uses cached RCSB prior metadata polymer-entity sequences restricted to
    the exact cached eval sequence FASTA hash universe. This reproduces the
    Stage 1.4 per-cohort sequence sets without any new network access.
    """
    target_hashes = set(target_sequences)
    all_pdbs = sorted(
        {pid for cohort in cohorts.values() for pid in cohort["pdb_ids"]}
    )
    out: dict[str, list[str]] = {}
    for pid in all_pdbs:
        entry = prior_entries.get(pid)
        if not isinstance(entry, Mapping):
            raise ValueError(f"no cached prior metadata for cohort PDB {pid}")
        hashes: set[str] = set()
        for entity in entry.get("polymer_entities", []) or []:
            if not isinstance(entity, Mapping):
                continue
            seq = _normalize_protein_sequence(entity.get("sequence"))
            if not seq:
                continue
            digest = hashlib.sha256(seq.encode("utf-8")).hexdigest()
            if digest in target_hashes:
                hashes.add(digest)
        if not hashes:
            raise ValueError(
                f"no cached official eval target hash mapped to PDB {pid}"
            )
        out[pid] = sorted(hashes)
    return out


def verify_pdb_target_hash_mapping(
    cohorts: Mapping[str, Mapping[str, Any]],
    pdb_hashes: Mapping[str, Sequence[str]],
    mapping: Mapping[str, Any],
    *,
    target_sequences: Mapping[str, str],
    prior_entries_meta: Mapping[str, Any],
) -> dict[str, Any]:
    """Verify target hash mapping against Stage 1.4 observations & cache."""
    target_hashes = set(target_sequences)
    missing_from_fasta = sorted(
        {
            h
            for hs in pdb_hashes.values()
            for h in hs
            if h not in target_hashes
        }
    )
    if missing_from_fasta:
        raise ValueError(
            "mapped target hashes missing from cached eval FASTA: "
            f"{missing_from_fasta[:10]}"
        )
    # Every Stage 1.4 observation-derived hash set must match exactly.
    obs_mismatches: list[dict[str, Any]] = []
    checked_obs = 0
    for pid, hs in sorted(pdb_hashes.items()):
        flags = mapping["get_pdb_flags"](pid)
        flag_hashes = sorted(flags["target_sequence_hashes"])
        if flag_hashes:
            checked_obs += 1
            if flag_hashes != sorted(hs):
                obs_mismatches.append(
                    {
                        "pdb_id": pid,
                        "stage1_4_observation_hashes": flag_hashes,
                        "prior_metadata_eval_hashes": sorted(hs),
                    }
                )
    if obs_mismatches:
        raise ValueError(
            "Stage 1.4 observation target hashes disagree with cached eval "
            f"target mapping: {obs_mismatches[:5]}"
        )
    # Cached per-cohort sequence sets must be reproduced exactly.
    if not PRIOR_COHORTS_CACHE.is_file():
        raise FileNotFoundError(
            f"prior cohorts cache missing: {PRIOR_COHORTS_CACHE}"
        )
    cache_sha = sha256_file(PRIOR_COHORTS_CACHE)
    if cache_sha != PRIOR_COHORTS_CACHE_SHA256:
        raise ValueError(
            "prior_cohorts.json sha256 mismatch: "
            f"{cache_sha} != {PRIOR_COHORTS_CACHE_SHA256}"
        )
    prior_cache = load_json(PRIOR_COHORTS_CACHE)
    cached_cohorts = prior_cache.get("cohorts", {})
    cohort_checks: dict[str, Any] = {}
    for cohort_key, cache_name in PRIOR_CACHE_COHORT_NAMES.items():
        pids = cohorts[cohort_key]["pdb_ids"]
        derived = sorted(
            {h for pid in pids for h in pdb_hashes[pid]}
        )
        cached = sorted(
            cached_cohorts.get(cache_name, {}).get("sequence_hashes", [])
        )
        match = derived == cached
        cohort_checks[cohort_key] = {
            "cache_cohort_name": cache_name,
            "derived_unique_eval_sequences": len(derived),
            "cached_unique_eval_sequences": len(cached),
            "sets_equal": match,
        }
        if not match:
            raise ValueError(
                f"{cohort_key}: derived eval sequence set does not match "
                f"cached {cache_name} sequence_hashes"
            )
    return {
        "target_fasta_path": str(EVAL_TARGET_FASTA),
        "target_fasta_sha256": EVAL_TARGET_FASTA_SHA256,
        "target_sequence_count": len(target_sequences),
        "mapped_cohort_pdb_count": len(pdb_hashes),
        "all_mapped_hashes_in_target_fasta": True,
        "stage1_4_observation_hash_sets_checked": checked_obs,
        "stage1_4_observation_hash_sets_all_match": True,
        "prior_cohorts_cache_path": str(PRIOR_COHORTS_CACHE),
        "prior_cohorts_cache_sha256": cache_sha,
        "prior_metadata_tree": dict(prior_entries_meta),
        "cached_cohort_sequence_set_checks": cohort_checks,
        "all_cached_cohort_sequence_sets_match": True,
        "mapping_method": (
            "prior_entries.polymer_entities sequence normalized uppercase -> "
            "sha256, restricted to cached eval target.fasta sequence hash "
            "universe; reproduces Stage 1.4 observation hash sets and cached "
            "prior_cohorts per-cohort sequence_hashes exactly"
        ),
    }


def ensure_mmseqs2_eval_self_search(
    target_sequences: Mapping[str, str],
    *,
    cache_dir: Path = SEQUENCE_CLUSTER_CACHE_DIR,
    fasta_path: Path = EVAL_TARGET_FASTA,
) -> dict[str, Any]:
    """Reuse or run one local MMseqs2 self-search on cached eval sequences.

    No network/docking/GPU/inference: local pinned 15-6f452 binary only,
    threads fixed to <=4, query == target == cached eval sequence FASTA.
    """
    if not fasta_path.is_file():
        raise FileNotFoundError(f"cached eval FASTA missing: {fasta_path}")
    fasta_sha = sha256_file(fasta_path)
    if fasta_path == EVAL_TARGET_FASTA and fasta_sha != EVAL_TARGET_FASTA_SHA256:
        raise ValueError(
            "cached eval FASTA sha256 mismatch: "
            f"{fasta_sha} != {EVAL_TARGET_FASTA_SHA256}"
        )
    if not MMSEQS2_BIN.is_file():
        raise FileNotFoundError(f"pinned MMseqs2 binary missing: {MMSEQS2_BIN}")
    binary_sha = sha256_file(MMSEQS2_BIN)
    if binary_sha != MMSEQS2_BIN_SHA256:
        raise ValueError(
            "MMseqs2 binary sha256 mismatch: "
            f"{binary_sha} != {MMSEQS2_BIN_SHA256}"
        )
    cache_dir.mkdir(parents=True, exist_ok=True)
    output_path = cache_dir / "search.m8"
    meta_path = cache_dir / "meta.json"
    tmp_path = cache_dir / "tmp"
    log_path = cache_dir / "run.log"
    format_output = (
        "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,"
        "evalue,bits"
    )
    command = [
        str(MMSEQS2_BIN),
        "easy-search",
        str(fasta_path),
        str(fasta_path),
        str(output_path),
        str(tmp_path),
        "--min-seq-id",
        f"{SEQUENCE_CLUSTER_MIN_SEQ_ID:g}",
        "-c",
        "0.0",
        "--cov-mode",
        "0",
        "-e",
        "100000",
        "-s",
        "7.5",
        "--max-seqs",
        "10000",
        "--add-self-matches",
        "1",
        "--threads",
        str(SEQUENCE_CLUSTER_THREADS),
        "--format-output",
        format_output,
    ]
    base_meta: dict[str, Any] = {
        "stage": "w2_rr7_eval_cached_sequence_self_search_30id_80span",
        "input_fasta_path": str(fasta_path),
        "input_fasta_sha256": fasta_sha,
        "input_sequence_count": len(target_sequences),
        "query_fasta": str(fasta_path),
        "target_fasta": str(fasta_path),
        "query_equals_target_cached_eval_sequences_only": True,
        "mmseqs_binary": str(MMSEQS2_BIN),
        "mmseqs_binary_sha256": binary_sha,
        "mmseqs_release": MMSEQS2_RELEASE,
        "min_seq_id": SEQUENCE_CLUSTER_MIN_SEQ_ID,
        "min_span_coverage_query": SEQUENCE_CLUSTER_MIN_SPAN_COVERAGE,
        "min_span_coverage_target": SEQUENCE_CLUSTER_MIN_SPAN_COVERAGE,
        "span_coverage_basis": (
            "span-based (end-start+1)/seq_len; core.is_full_chain_hit; "
            "alnlen/seq_len never used"
        ),
        "format_output": format_output,
        "threads": SEQUENCE_CLUSTER_THREADS,
        "command": command,
        "output_path": str(output_path),
        "network_used": False,
        "docking_runs": 0,
        "gpu_jobs": 0,
    }
    if output_path.is_file() and meta_path.is_file():
        existing = load_json(meta_path)
        if (
            isinstance(existing, Mapping)
            and existing.get("command") == command
            and existing.get("input_fasta_sha256") == fasta_sha
            and existing.get("mmseqs_binary_sha256") == binary_sha
            and existing.get("min_seq_id") == SEQUENCE_CLUSTER_MIN_SEQ_ID
            and existing.get("min_span_coverage_query")
            == SEQUENCE_CLUSTER_MIN_SPAN_COVERAGE
            and existing.get("min_span_coverage_target")
            == SEQUENCE_CLUSTER_MIN_SPAN_COVERAGE
            and existing.get("threads") == SEQUENCE_CLUSTER_THREADS
            and existing.get("output_sha256") == sha256_file(output_path)
        ):
            reused = dict(existing)
            reused["cache_hit"] = True
            reused["reused_existing_local_cache"] = True
            return reused
    if tmp_path.exists():
        shutil.rmtree(tmp_path, ignore_errors=True)
    if output_path.exists():
        output_path.unlink()
    t0 = __import__("time").time()
    proc = subprocess.run(
        command,
        cwd=str(cache_dir),
        capture_output=True,
        text=True,
        timeout=900,
        env={
            **__import__("os").environ,
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    )
    elapsed = round(__import__("time").time() - t0, 4)
    log_path.write_text(
        "CMD: " + " ".join(command) + "\n\nSTDOUT:\n" + proc.stdout
        + "\nSTDERR:\n" + proc.stderr,
        encoding="utf-8",
    )
    if proc.returncode != 0 or not output_path.is_file():
        raise ValueError(
            "MMseqs2 cached-eval self-search failed "
            f"code={proc.returncode}: {proc.stderr[-500:]}"
        )
    shutil.rmtree(tmp_path, ignore_errors=True)
    with output_path.open("r", encoding="utf-8", errors="replace") as fh:
        rows = sum(1 for line in fh if line.strip())
    meta = {
        **base_meta,
        "returncode": proc.returncode,
        "wall_sec": elapsed,
        "output_rows": rows,
        "output_bytes": output_path.stat().st_size,
        "output_sha256": sha256_file(output_path),
        "completed_at_utc": now_utc(),
        "cache_hit": False,
        "reused_existing_local_cache": False,
    }
    write_json_atomic(meta_path, meta)
    return dict(meta)


def build_eval_sequence_clusters(
    search_output_path: Path,
    target_sequences: Mapping[str, str],
) -> dict[str, Any]:
    """Build deterministic 30%-id/80%-span sequence clusters from self-search."""
    hits = alignment_core.parse_mmseqs_file(
        search_output_path,
        columns=alignment_core.LEGACY_ALIGN_COLUMNS,
    )
    target_hashes = set(target_sequences)
    passing_rows = 0
    self_hits = 0
    edge_pairs: set[tuple[str, str]] = set()
    for hit in hits:
        q = str(hit["query"])
        t = str(hit["target"])
        qh = q[len("seq_") :] if q.startswith("seq_") else q
        th = t[len("seq_") :] if t.startswith("seq_") else t
        if qh not in target_hashes or th not in target_hashes:
            raise ValueError(
                f"self-search hit references sequence outside cached eval "
                f"FASTA: {q} -> {t}"
            )
        if not alignment_core.is_full_chain_hit(
            hit,
            SEQUENCE_CLUSTER_MIN_SEQ_ID,
            SEQUENCE_CLUSTER_MIN_SPAN_COVERAGE,
        ):
            continue
        passing_rows += 1
        if qh == th:
            self_hits += 1
            continue
        edge_pairs.add(tuple(sorted((qh, th))))
    components = alignment_core.build_connected_components(
        sorted(target_hashes),
        sorted(edge_pairs),
    )
    sequence_to_cluster: dict[str, str] = {}
    cluster_members: dict[str, list[str]] = {}
    for core_id, members in sorted(
        components["components_by_id"].items()
    ):
        cluster_id = f"{SEQUENCE_CLUSTER_ID_PREFIX}{core_id}"
        cluster_members[cluster_id] = sorted(str(m) for m in members)
        for member in members:
            if str(member) in sequence_to_cluster:
                raise ValueError(
                    f"sequence assigned to multiple clusters: {member}"
                )
            sequence_to_cluster[str(member)] = cluster_id
    if set(sequence_to_cluster) != target_hashes:
        raise ValueError("sequence clustering did not partition eval sequences")
    size_dist: dict[str, int] = defaultdict(int)
    for members in cluster_members.values():
        size_dist[str(len(members))] += 1
    canonical_map_sha = hashlib.sha256(
        json.dumps(
            sequence_to_cluster, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()
    return {
        "sequence_to_cluster": dict(sorted(sequence_to_cluster.items())),
        "cluster_members": dict(sorted(cluster_members.items())),
        "summary": {
            "definition": (
                "Deterministic connected components of cached eval target "
                "sequences linked by MMseqs2 15-6f452 easy-search self-hits "
                "passing canonical core.is_full_chain_hit(fident >= 0.30, "
                "query_span_coverage >= 0.80, target_span_coverage >= 0.80); "
                "span-based coverage only; synthetic sequence-cluster labels, "
                "not biological protein-family or target-independence proof"
            ),
            "min_seq_id": SEQUENCE_CLUSTER_MIN_SEQ_ID,
            "min_span_coverage_query": SEQUENCE_CLUSTER_MIN_SPAN_COVERAGE,
            "min_span_coverage_target": SEQUENCE_CLUSTER_MIN_SPAN_COVERAGE,
            "coverage_basis": "span-based (end-start+1)/seq_len",
            "predicate": (
                "alignment_core.is_full_chain_hit(hit, 0.30, 0.80)"
            ),
            "n_sequences": len(target_sequences),
            "n_clusters": len(cluster_members),
            "n_passing_hit_rows": passing_rows,
            "n_passing_self_hit_rows": self_hits,
            "unique_nonself_edge_count": len(edge_pairs),
            "component_count": components["component_count"],
            "cluster_size_distribution": {
                k: size_dist[k] for k in sorted(size_dist, key=int)
            },
            "singleton_cluster_count": size_dist.get("1", 0),
            "largest_cluster_size": max(
                len(v) for v in cluster_members.values()
            ),
            "sequence_to_cluster_sha256": canonical_map_sha,
            "cluster_id_prefix": SEQUENCE_CLUSTER_ID_PREFIX,
        },
    }


def resolve_case_cluster_assignments(
    pdb_hashes: Mapping[str, Sequence[str]],
    sequence_to_cluster: Mapping[str, str],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Assign each PDB/case a unique sequence cluster deterministically.

    Rule (outcome-blind, fixed): take the lexicographically first cached eval
    target-sequence SHA-256 hash of the PDB and use its sequence cluster.
    Multi-cluster PDBs are recorded explicitly and never selected by outcome.
    """
    assignments: dict[str, dict[str, Any]] = {}
    multi_cluster: list[dict[str, Any]] = []
    for pid in sorted(pdb_hashes):
        hashes = sorted(str(h) for h in pdb_hashes[pid])
        if not hashes:
            raise ValueError(f"PDB {pid} has no cached eval target hash")
        missing = [h for h in hashes if h not in sequence_to_cluster]
        if missing:
            raise ValueError(
                f"PDB {pid} target hashes not clustered: {missing}"
            )
        member_clusters = sorted(
            {str(sequence_to_cluster[h]) for h in hashes}
        )
        primary_hash = hashes[0]
        assigned = str(sequence_to_cluster[primary_hash])
        rec = {
            "pdb_id": pid,
            "target_sequence_hashes": hashes,
            "primary_target_sequence_hash": primary_hash,
            "assigned_cluster_id": assigned,
            "member_cluster_ids": member_clusters,
            "n_target_sequence_hashes": len(hashes),
            "n_member_clusters": len(member_clusters),
        }
        assignments[pid] = rec
        if len(member_clusters) > 1:
            multi_cluster.append(rec)
    summary = {
        "assignment_rule": (
            "each PDB/case assigned to the MMseqs2 30%-id/80%-span "
            "sequence cluster of its lexicographically first cached eval "
            "target-sequence SHA-256 hash; outcome-blind fixed rule; "
            "multi-cluster PDBs recorded explicitly"
        ),
        "n_assigned_cases": len(assignments),
        "multi_cluster_case_count": len(multi_cluster),
        "multi_cluster_case_ids": sorted(
            rec["pdb_id"] for rec in multi_cluster
        ),
        "multi_cluster_details": [
            {
                "pdb_id": rec["pdb_id"],
                "primary_target_sequence_hash": rec[
                    "primary_target_sequence_hash"
                ],
                "assigned_cluster_id": rec["assigned_cluster_id"],
                "member_cluster_ids": rec["member_cluster_ids"],
            }
            for rec in multi_cluster
        ],
    }
    return assignments, summary


# ---------------------------------------------------------------------------
# Stratum assignment, cohort construction, and summary statistics
# ---------------------------------------------------------------------------


def classify_case_flags(flags: Mapping[str, Any]) -> dict[str, str | bool]:
    """Assign all mutually-exclusive stratum family labels for one case.

    UNKNOWN_SEPARATE has highest priority in EVERY family and is never
    merged into a clean/overlap stratum.
    """
    unknown = bool(flags["has_unknown_pair"])
    bb_overlap = bool(flags["has_bb_overlap"])
    nonbb_only = bool(flags["has_non_bb_only_overlap"])
    if bb_overlap:
        bb_sensitivity = "BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE"
    elif unknown:
        bb_sensitivity = "UNKNOWN_SEPARATE_NOT_BB"
    elif nonbb_only:
        bb_sensitivity = "NON_BB_ONLY_OVERLAP_KNOWN"
    else:
        bb_sensitivity = "TRULY_CLEAN_KNOWN"
    if unknown:
        return {
            "BB": "UNKNOWN_SEPARATE",
            "BB_SENSITIVITY": bb_sensitivity,
            "SITE_MAXDIR": "UNKNOWN_SEPARATE",
            "SITE_BIDIR": "UNKNOWN_SEPARATE",
            "LIGAND": "UNKNOWN_SEPARATE",
            "ANY_KNOWN": "UNKNOWN_SEPARATE",
            "NON_BB_ONLY_FLAG": nonbb_only,
        }
    return {
        "BB": "BB_OVERLAP" if bb_overlap else BB_OVERLAP_NOT_DETECTED,
        "BB_SENSITIVITY": bb_sensitivity,
        "SITE_MAXDIR": (
            "SITE_GE_040_MAXDIR"
            if flags["site_maxdir_ge_040"]
            else "SITE_CLEAN_MAXDIR"
        ),
        "SITE_BIDIR": (
            "SITE_GE_040_BIDIR"
            if flags["site_bidir_ge_040"]
            else "SITE_CLEAN_BIDIR"
        ),
        "LIGAND": (
            "LIGAND_SIMILAR"
            if flags["ligand_similar"]
            else "LIGAND_CLEAN"
        ),
        "ANY_KNOWN": (
            "ANY_KNOWN_OVERLAP"
            if flags["has_any_known_span_pair"]
            else "ANY_KNOWN_CLEAN"
        ),
        "NON_BB_ONLY_FLAG": nonbb_only,
    }


def _make_cohort_recordset(
    r35: Mapping[str, Mapping[str, Any]],
    smina: Mapping[str, Mapping[str, Any]],
    mapping: Mapping[str, Any],
    *,
    label: str,
    kind: str,
    composition: str,
    notes: Sequence[str] = (),
) -> dict[str, Any]:
    if set(r35) != set(smina):
        raise ValueError(
            f"{label}: r35/smina PDB sets differ: "
            f"{sorted(set(r35) ^ set(smina))[:20]}"
        )
    cases: dict[str, dict[str, Any]] = {}
    for pid in sorted(r35):
        flags = mapping["get_pdb_flags"](pid)
        strata = classify_case_flags(flags)
        cases[pid] = {
            "pdb_id": pid,
            "flags": flags,
            "strata": strata,
            "r35": dict(r35[pid]),
            "smina": dict(smina[pid]),
        }
    return {
        "label": label,
        "kind": kind,
        "composition": composition,
        "notes": list(notes),
        "N": len(cases),
        "pdb_ids": sorted(cases),
        "cases": cases,
    }


def build_all_cohort_records(
    base_records: Mapping[str, Mapping[str, Mapping[str, Any]]],
    mapping: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """Build base cohorts, Sealed-R3 source subcohorts, and pooled sets."""
    cohorts: dict[str, dict[str, Any]] = {}
    for key, spec in BASE_COHORT_RAW_SPECS.items():
        cohorts[key] = _make_cohort_recordset(
            base_records[key]["r35"],
            base_records[key]["smina"],
            mapping,
            label=spec["label"],
            kind=(
                "sealed_cohort"
                if key.startswith("Sealed")
                else "sealed_cohort_core"
            ),
            composition=(
                f"{spec['label']} raw per-case predictions "
                f"(N={spec['raw_cases']}; r35 config {R35_CONFIG} + paired "
                "smina rows)"
            ),
            notes=(
                [
                    "Sealed-R3 source-group subcohorts below partition this "
                    "cohort into A/B/C (41/52/87)."
                ]
                if key == "Sealed-R3"
                else []
            ),
        )
    # Sealed-R3 source subcohorts from r35 source_group (verified against
    # sealed_r3_manifest.json in verification step).
    r3 = cohorts["Sealed-R3"]
    for sub_key, (parent, code) in SOURCE_SUBCOHORTS.items():
        sg = R3_SOURCE_GROUPS[code]
        pids = sorted(
            pid
            for pid, case in r3["cases"].items()
            if case["r35"].get("source_group") == sg
        )
        sub_r35 = {pid: r3["cases"][pid]["r35"] for pid in pids}
        sub_sm = {pid: r3["cases"][pid]["smina"] for pid in pids}
        cohorts[sub_key] = _make_cohort_recordset(
            sub_r35,
            sub_sm,
            mapping,
            label=f"Sealed-R3 Source {code}",
            kind="sealed_cohort_subset",
            composition=f"Sealed-R3 source_group={sg} subset",
        )
    ab_pids = sorted(
        set(cohorts["Sealed-R3-SourceA"]["pdb_ids"])
        | set(cohorts["Sealed-R3-SourceB"]["pdb_ids"])
    )
    cohorts[SOURCE_AB_KEY] = _make_cohort_recordset(
        {p: r3["cases"][p]["r35"] for p in ab_pids},
        {p: r3["cases"][p]["smina"] for p in ab_pids},
        mapping,
        label="Sealed-R3 Sources A+B (Source C excluded)",
        kind="sealed_cohort_subset",
        composition=(
            "Sealed-R3 Source A (41) + Source B (52) = 93; exact "
            "R3.5 training/eval drug-like component used in "
            "DRUG_LIKE_SEALED_398"
        ),
    )
    # Pooled analysis sets
    for pool_key, spec in POOL_SPECS.items():
        seen: dict[str, str] = {}
        r35: dict[str, Mapping[str, Any]] = {}
        smina: dict[str, Mapping[str, Any]] = {}
        for part in spec["parts"]:
            for pid, case in cohorts[part]["cases"].items():
                if pid in seen:
                    raise ValueError(
                        f"{pool_key}: duplicate PDB {pid} in {part} and "
                        f"{seen[pid]}"
                    )
                seen[pid] = part
                r35[pid] = case["r35"]
                smina[pid] = case["smina"]
        if len(seen) != spec["N"]:
            raise ValueError(
                f"{pool_key}: N={len(seen)} != expected {spec['N']}"
            )
        cohorts[pool_key] = _make_cohort_recordset(
            r35,
            smina,
            mapping,
            label=spec["label"],
            kind=spec["kind"],
            composition=spec["composition"],
            notes=(
                [
                    "NOT the sealed BENCHMARK_CARD Drug-like pooled N=398; "
                    "do not mislabel."
                ]
                if pool_key == "DRUG_LIKE_4COHORT_425"
                else []
            ),
        )
    return cohorts


def verify_mapping_against_stage1_4_breakdown(
    mapping: Mapping[str, Any],
    cohorts: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Compare PDB flags to Stage 1.4 per_cohort_breakdown_full sets."""
    cb = mapping["detail"]["per_cohort_breakdown_full"]["cohorts"]
    if not CASF2016_SDF_LIST.is_file():
        raise FileNotFoundError(
            f"CASF-2016 local SDF list missing: {CASF2016_SDF_LIST}"
        )
    casf_lines = CASF2016_SDF_LIST.read_text(encoding="utf-8")
    casf285 = sorted(
        {
            line.strip().split("_", 1)[0].lower()
            for line in casf_lines.splitlines()
            if line.strip()
        }
    )
    if len(casf285) != 285:
        raise ValueError(
            f"CASF-2016 local SDF list yielded {len(casf285)} PDB IDs != 285"
        )
    lit_manifest = load_json(LIT_ROOT / "manifest.json")
    lit_pdbs = sorted(
        {
            str(v["pdb_id"]).lower()
            for v in lit_manifest.get("targets", {}).values()
            if v.get("pdb_id")
        }
    )
    scope = {
        "CASF-2016": casf285,
        "CASF-85": cohorts["CASF-85"]["pdb_ids"],
        "PB-120": cohorts["PB-120"]["pdb_ids"],
        "PB-Unseen-100": cohorts["PB-Unseen-100"]["pdb_ids"],
        "Sealed-R3": cohorts["Sealed-R3"]["pdb_ids"],
        "Sealed-R4-Drug": cohorts["Sealed-R4-Drug"]["pdb_ids"],
        "LIT-PCBA": lit_pdbs,
    }
    cat_map = {
        "any_span": "a_any_span_full_chain_overlap",
        "bb_overlap": "b_binding_binding_overlap",
        "site_maxdir": "c_binding_binding_contact_identity_ge_0_40",
        "ligand_similar": "d_binding_binding_ligand_same_or_similar",
    }
    checks: dict[str, Any] = {}
    all_match = True
    for label, pids in scope.items():
        if label not in cb:
            raise ValueError(f"Stage 1.4 detail missing cohort {label}")
        flags_by_pid = {
            pid: mapping["get_pdb_flags"](pid) for pid in pids
        }
        expected_sets = {}
        actual_sets = {
            "any_span": {
                p for p, f in flags_by_pid.items() if f["has_any_span_pair"]
            },
            "bb_overlap": {
                p for p, f in flags_by_pid.items() if f["has_bb_overlap"]
            },
            "site_maxdir": {
                p
                for p, f in flags_by_pid.items()
                if f["site_maxdir_ge_040"]
            },
            "ligand_similar": {
                p
                for p, f in flags_by_pid.items()
                if f["ligand_similar"]
            },
        }
        cohort_checks = {}
        for short, cat_key in cat_map.items():
            detail_ids = set(cb[label]["full_cohort"][cat_key]["eval_pdb_ids"])
            expected_sets[short] = detail_ids
            match = detail_ids == actual_sets[short]
            all_match = all_match and match
            cohort_checks[short] = {
                "detail_count": len(detail_ids),
                "mapped_count": len(actual_sets[short]),
                "sets_equal": match,
                "detail_minus_mapped": sorted(
                    detail_ids - actual_sets[short]
                ),
                "mapped_minus_detail": sorted(
                    actual_sets[short] - detail_ids
                ),
            }
        checks[label] = {
            "cohort_pdbs_checked": len(pids),
            "categories": cohort_checks,
            "unknown_eval_pdbs": sorted(
                p
                for p, f in flags_by_pid.items()
                if f["has_unknown_pair"]
            ),
        }
    eval_unknown_pdbs = sorted(
        {
            p
            for c in checks.values()
            for p in c["unknown_eval_pdbs"]
        }
    )
    # Coordinator cross-check across all 815 unique RR7 eval PDBs:
    # 13 UNKNOWN_SEPARATE + 191 BB_OVERLAP + 611 BB_OVERLAP_NOT_DETECTED
    # (611 = 2 non-BB-only + 609 truly clean), with 5 eval PDBs having
    # both a B-B pair and an unknown-side pair (UNKNOWN takes priority).
    raw_eval_pdbs: set[str] = set(casf285)
    for label in (
        "PB-120",
        "PB-Unseen-100",
        "Sealed-R3",
        "Sealed-R4-Drug",
        "CASF-85",
    ):
        raw_eval_pdbs.update(cohorts[label]["pdb_ids"])
    raw_eval_pdbs.update(lit_pdbs)
    eval815 = sorted(raw_eval_pdbs)
    flags815 = {
        pid: mapping["get_pdb_flags"](pid) for pid in eval815
    }
    unknown815 = sorted(
        p for p, f in flags815.items() if f["has_unknown_pair"]
    )
    bb_all815 = sorted(
        p for p, f in flags815.items() if f["has_bb_overlap"]
    )
    bb_overlap_without_unknown = sorted(
        p
        for p in bb_all815
        if not flags815[p]["has_unknown_pair"]
    )
    bb_unknown_cooccurrence = sorted(
        p for p in bb_all815 if flags815[p]["has_unknown_pair"]
    )
    bb_clean = sorted(
        p
        for p, f in flags815.items()
        if not f["has_unknown_pair"]
        and not f["has_bb_overlap"]
    )
    non_bb_only_clean = sorted(
        p for p in bb_clean if flags815[p]["has_non_bb_only_overlap"]
    )
    truly_clean = sorted(
        p for p in bb_clean if p not in set(non_bb_only_clean)
    )
    any_known_overlap = sorted(
        p
        for p, f in flags815.items()
        if not f["has_unknown_pair"]
        and f["has_any_known_span_pair"]
    )
    unknown_only_not_bb = sorted(
        p for p in unknown815 if p not in set(bb_all815)
    )
    crosscheck = {
        "total_unique_eval_pdbs": len(eval815),
        "unknown_separate_count": len(unknown815),
        "unknown_separate_pdb_ids": unknown815,
        "bb_overlap_count": len(bb_overlap_without_unknown),
        "bb_overlap_pdb_ids": bb_overlap_without_unknown,
        "bb_clean_count": len(bb_clean),
        "bb_overlap_not_detected_count": len(bb_clean),
        "bb_overlap_not_detected_korean": BB_OVERLAP_NOT_DETECTED_KOR,
        "bb_clean_legacy_alias": BB_CLEAN_LEGACY_ALIAS,
        "non_bb_only_overlap_in_bb_clean_count": len(
            non_bb_only_clean
        ),
        "non_bb_only_overlap_in_bb_clean_pdb_ids": non_bb_only_clean,
        "truly_clean_no_known_overlap_count": len(truly_clean),
        "stratum_scope_guarantees": dict(STRATUM_SCOPE_GUARANTEES),
        "bb_overlap_and_unknown_cooccurrence_count": len(
            bb_unknown_cooccurrence
        ),
        "bb_overlap_and_unknown_cooccurrence_pdb_ids": (
            bb_unknown_cooccurrence
        ),
        "bb_overlap_including_unknown_cooccurrence_count": len(
            bb_all815
        ),
        "unknown_only_not_bb_count": len(unknown_only_not_bb),
        "unknown_only_not_bb_pdb_ids": unknown_only_not_bb,
        "any_known_overlap_excluding_unknown_count": len(
            any_known_overlap
        ),
        "coordinator_target": {
            "total_unique_eval_pdbs": 815,
            "unknown_separate_count": 13,
            "bb_overlap_count": 191,
            "bb_clean_count": 611,
            "non_bb_only_overlap_in_bb_clean_count": 2,
            "truly_clean_no_known_overlap_count": 609,
            "bb_overlap_and_unknown_cooccurrence_count": 5,
        },
        "matches_coordinator_target": bool(
            len(eval815) == 815
            and len(unknown815) == 13
            and len(bb_overlap_without_unknown) == 191
            and len(bb_clean) == 611
            and len(non_bb_only_clean) == 2
            and len(truly_clean) == 609
            and len(bb_unknown_cooccurrence) == 5
            and len(bb_overlap_without_unknown)
            + len(bb_clean)
            + len(unknown815)
            == 815
        ),
        "eval_815_pdb_ids_sha256": hashlib.sha256(
            ("\n".join(eval815) + "\n").encode("utf-8")
        ).hexdigest(),
        "casf2016_pdb_source": {
            "path": str(CASF2016_SDF_LIST),
            "sha256": sha256_file(CASF2016_SDF_LIST),
            "unique_pdb_count": len(casf285),
            "note": (
                "CASF-2016 285 core PDB IDs derived from local public "
                "archive data_5_sdf.list (228/22,777 rows -> 285 unique "
                "core PDB prefixes); used only for RR7 eval-PDB flag "
                "cross-check, not for predictions."
            ),
        },
    }
    if not crosscheck["matches_coordinator_target"]:
        raise ValueError(
            "815 eval PDB partition cross-check failed: "
            + json.dumps(
                {
                    k: crosscheck[k]
                    for k in (
                        "total_unique_eval_pdbs",
                        "unknown_separate_count",
                        "bb_overlap_count",
                        "bb_clean_count",
                        "non_bb_only_overlap_in_bb_clean_count",
                        "truly_clean_no_known_overlap_count",
                        "bb_overlap_and_unknown_cooccurrence_count",
                    )
                },
                sort_keys=True,
            )
        )
    return {
        "all_categories_match_stage1_4_detail": all_match,
        "scope": checks,
        "eval_cohort_pdbs_with_unknown_pair": eval_unknown_pdbs,
        "eval_cohort_pdb_unknown_pair_count": len(eval_unknown_pdbs),
        "eval_815_partition_crosscheck": crosscheck,
        "lit_pcba_rr7_context": {
            "manifest_path": str(LIT_ROOT / "manifest.json"),
            "manifest_sha256": sha256_file(LIT_ROOT / "manifest.json"),
            "lit_pcba_target_pdbs": lit_pdbs,
            "any_span_pdbs": checks["LIT-PCBA"]["categories"][
                "any_span"
            ],
            "bb_overlap_pdbs": checks["LIT-PCBA"]["categories"][
                "bb_overlap"
            ],
            "site_maxdir_pdbs": checks["LIT-PCBA"]["categories"][
                "site_maxdir"
            ],
            "ligand_similar_pdbs": checks["LIT-PCBA"]["categories"][
                "ligand_similar"
            ],
            "note": (
                "Exact Stage 1.4 LIT-PCBA-10 RR7 overlap context: "
                "any-span PDBs [1fap, 4jpg, 6b73]; true B-B overlapping "
                "targets [1fap, 4jpg] (the two overlapping targets); "
                "ligand-similar [1fap]. Raw per-ligand predictions are "
                "absent, so with/without-overlap stratification cannot be "
                "computed without fabricating rows."
            ),
        },
    }


def _stats_from_values(
    success_bg: Sequence[bool | None],
    success_sm: Sequence[bool | None],
    rmsd_bg: Sequence[float | None],
    rmsd_sm: Sequence[float | None],
    bestpol_bg: Sequence[float | None],
    bestpol_sm: Sequence[float | None],
    pbchem_bg: Sequence[bool | None],
    pbchem_sm: Sequence[bool | None],
) -> dict[str, Any]:
    n = len(success_bg)
    if n != len(success_sm) or n != len(rmsd_bg) or n != len(rmsd_sm):
        raise ValueError("case count mismatch in stats")

    def _rate(
        vals: Sequence[bool | None],
    ) -> tuple[int, int, float | None, list[float | None] | None]:
        missing = sum(1 for v in vals if not isinstance(v, bool))
        k = sum(1 for v in vals if v is True)
        if missing > 0:
            return k, missing, None, None
        pct = round(k / n * 100.0, 6) if n > 0 else None
        ci = wilson_ci(k, n) if n > 0 else [None, None]
        return k, missing, pct, ci

    bg_k, bg_miss, bg_pct, bg_ci = _rate(success_bg)
    sm_k, sm_miss, sm_pct, sm_ci = _rate(success_sm)
    if bg_miss == 0 and sm_miss == 0 and n > 0:
        delta_pp = round((bg_k / n - sm_k / n) * 100.0, 6)
    elif n == 0:
        delta_pp = None
    else:
        delta_pp = None
    b = sum(
        1
        for x, y in zip(success_bg, success_sm)
        if x is True and y is False
    )
    c = sum(
        1
        for x, y in zip(success_bg, success_sm)
        if x is False and y is True
    )
    both = sum(
        1
        for x, y in zip(success_bg, success_sm)
        if x is True and y is True
    )
    neither = sum(
        1
        for x, y in zip(success_bg, success_sm)
        if x is False and y is False
    )
    missing_pairs = sum(
        1
        for x, y in zip(success_bg, success_sm)
        if not isinstance(x, bool) or not isinstance(y, bool)
    )
    if bg_miss == 0 and sm_miss == 0:
        mcnemar_p = mcnemar_exact_two_sided(b, c)
    else:
        mcnemar_p = None

    def _rmsd_stats(
        vals: Sequence[float | None],
    ) -> dict[str, Any]:
        valid = [
            float(v)
            for v in vals
            if isinstance(v, (int, float))
            and not isinstance(v, bool)
            and math.isfinite(float(v))
        ]
        missing = n - len(valid)
        if missing > 0 or not valid:
            return {
                "median": None,
                "mean": None,
                "n_valid": len(valid),
                "n_missing": missing,
            }
        return {
            "median": round(median(valid), 6),
            "mean": round(mean(valid), 6),
            "n_valid": len(valid),
            "n_missing": 0,
        }

    bg_rmsd = _rmsd_stats(rmsd_bg)
    sm_rmsd = _rmsd_stats(rmsd_sm)

    def _bestpol(
        vals: Sequence[float | None],
    ) -> dict[str, Any]:
        missing = sum(
            1
            for v in vals
            if v is None
            or isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(float(v))
        )
        if n == 0:
            return {"k": None, "pct": None, "missing_count": 0}
        if missing > 0:
            return {"k": None, "pct": None, "missing_count": missing}
        k = sum(1 for v in vals if float(v) <= 2.0)  # type: ignore[arg-type]
        return {
            "k": k,
            "pct": round(k / n * 100.0, 6),
            "missing_count": 0,
        }

    def _pbchem(
        vals: Sequence[bool | None],
    ) -> dict[str, Any]:
        missing = sum(1 for v in vals if not isinstance(v, bool))
        k = sum(1 for v in vals if v is True)
        if n == 0:
            return {"k": None, "pct": None, "missing_count": 0}
        if missing > 0:
            return {"k": None, "pct": None, "missing_count": missing}
        return {
            "k": k,
            "pct": round(k / n * 100.0, 6),
            "missing_count": 0,
        }

    paired_status = (
        "paired"
        if n > 0 and missing_pairs == 0
        else ("RAW_PREDICTIONS_MISSING" if n == 0 else "PAIRED_DATA_MISSING")
    )
    return {
        "test_role": "exploratory",
        "N": n,
        "betelgeuze_top1_k": bg_k,
        "betelgeuze_top1_pct": bg_pct,
        "betelgeuze_wilson_95ci": bg_ci,
        "smina_top1_k": sm_k,
        "smina_top1_pct": sm_pct,
        "smina_wilson_95ci": sm_ci,
        "delta_top1_pp": delta_pp,
        "betelgeuze_only_win": b,
        "smina_only_win": c,
        "both_win": both,
        "neither_win": neither,
        "discordant_counts": {
            "betelgeuze_only_win": b,
            "smina_only_win": c,
        },
        "mcnemar_exact_two_sided_p": (
            round(mcnemar_p, 12) if mcnemar_p is not None else None
        ),
        "betelgeuze_missing_success_field_count": bg_miss,
        "smina_missing_success_field_count": sm_miss,
        "paired_success_missing_count": missing_pairs,
        "smina_paired_status": paired_status,
        "betelgeuze_median_rmsd": bg_rmsd["median"],
        "betelgeuze_mean_rmsd": bg_rmsd["mean"],
        "smina_median_rmsd": sm_rmsd["median"],
        "smina_mean_rmsd": sm_rmsd["mean"],
        "rmsd_stats_detail": {
            "betelgeuze": {
                **bg_rmsd,
                "median_rmsd": bg_rmsd["median"],
                "mean_rmsd": bg_rmsd["mean"],
            },
            "smina": {
                **sm_rmsd,
                "median_rmsd": sm_rmsd["median"],
                "mean_rmsd": sm_rmsd["mean"],
            },
            "definition": TOP1_RMSD_DEFINITION,
        },
        "best_pol_le_2A": {
            "metric": (
                "best_polished_rmsd_valid <= 2.0 A (top-level raw field; "
                "present for step4_r35 cohorts/pools without R4, absent for "
                "R4 and all smina rows -> fail-closed None + missing count)"
            ),
            "betelgeuze": _bestpol(bestpol_bg),
            "smina": _bestpol(bestpol_sm),
        },
        "pb_chem_valid": {
            "betelgeuze": _pbchem(pbchem_bg),
            "smina": _pbchem(pbchem_sm),
        },
    }


def summarize_cases(
    pdb_ids: Sequence[str],
    cases: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Compute full per-stratum metrics for a set of cases."""
    pids = list(pdb_ids)
    for pid in pids:
        if pid not in cases:
            raise KeyError(f"case {pid} missing from cohort recordset")
    success_bg = [cases[p]["r35"]["success"] for p in pids]
    success_sm = [cases[p]["smina"]["success"] for p in pids]
    rmsd_bg = [cases[p]["r35"]["top1_rmsd"] for p in pids]
    rmsd_sm = [cases[p]["smina"]["top1_rmsd"] for p in pids]
    bestpol_bg = [
        cases[p]["r35"]["best_polished_rmsd_valid"] for p in pids
    ]
    bestpol_sm = [
        cases[p]["smina"]["best_polished_rmsd_valid"] for p in pids
    ]
    pbchem_bg = [cases[p]["r35"]["pb_chem_valid"] for p in pids]
    pbchem_sm = [cases[p]["smina"]["pb_chem_valid"] for p in pids]
    return _stats_from_values(
        success_bg,
        success_sm,
        rmsd_bg,
        rmsd_sm,
        bestpol_bg,
        bestpol_sm,
        pbchem_bg,
        pbchem_sm,
    )


def build_cluster_metric_block(
    pids: Sequence[str],
    cases: Mapping[str, Mapping[str, Any]],
    cluster_map: Mapping[str, str],
    *,
    seed: int = BOOTSTRAP_SEED,
    B: int = BOOTSTRAP_B,
) -> dict[str, Any]:
    """Compute (a) cluster bootstrap, (b) macro accuracy, (c) 1 rep/cluster."""
    pid_list = sorted(str(pid) for pid in pids)
    records = group_cases_by_cluster(pid_list, cases, cluster_map)
    if not records:
        raise ValueError("cluster metric block requires at least one case")
    macro = cluster_macro_averaged_accuracy(records)
    bootstrap = cluster_bootstrap_paired_delta(records, seed=seed, B=B)
    reps = select_cluster_representatives(records)
    rep_pids = sorted(reps.values())
    if len(rep_pids) != len(reps):
        raise ValueError(
            "representative selection must yield exactly one unique PDB per "
            "cluster"
        )
    rep_stats = _success_only_stats(rep_pids, cases)
    rep_block = {
        "test_role": "exploratory",
        "rule": (
            "within each sequence cluster, select the lexicographically "
            "first PDB ID among in-scope cases (outcome-blind deterministic "
            "fixed rule; data labels/outcomes never used)"
        ),
        "n_clusters": len(reps),
        "n_representative_structures": len(rep_pids),
        "representative_pdb_ids": rep_pids,
        "representative_pdb_ids_sha256": hashlib.sha256(
            ("\n".join(rep_pids) + "\n").encode("utf-8")
        ).hexdigest(),
        "N": rep_stats["N"],
        "betelgeuze_top1_k": rep_stats["betelgeuze_top1_k"],
        "betelgeuze_top1_pct": rep_stats["betelgeuze_top1_pct"],
        "betelgeuze_wilson_95ci": rep_stats[
            "betelgeuze_wilson_95ci"
        ],
        "smina_top1_k": rep_stats["smina_top1_k"],
        "smina_top1_pct": rep_stats["smina_top1_pct"],
        "smina_wilson_95ci": rep_stats["smina_wilson_95ci"],
        "delta_top1_pp": rep_stats["delta_top1_pp"],
        "betelgeuze_only_win": rep_stats["betelgeuze_only_win"],
        "smina_only_win": rep_stats["smina_only_win"],
        "mcnemar_exact_two_sided_p": rep_stats[
            "mcnemar_exact_two_sided_p"
        ],
    }
    sizes = [int(rec["N"]) for rec in records]
    return {
        "test_role": "exploratory",
        "N": len(pid_list),
        "n_clusters": len(records),
        "cluster_size_sum": sum(sizes),
        "cluster_size_min": min(sizes),
        "cluster_size_max": max(sizes),
        "cluster_size_mean": round(mean(sizes), 6),
        "cluster_bootstrap": bootstrap,
        "cluster_macro_averaged": macro,
        "representative_one_per_cluster": rep_block,
    }


def _direction_sign(value: float | None) -> int:
    if value is None:
        return 0
    if value > 0.0:
        return 1
    if value < 0.0:
        return -1
    return 0


def _build_multi_cluster_exclusion_entry(
    original_block: Mapping[str, Any],
    filtered_block: Mapping[str, Any],
    excluded_count: int,
    *,
    seed: int,
    B: int,
) -> dict[str, Any]:
    orig_macro = original_block["cluster_macro_averaged"]["delta_pp"]
    orig_case = original_block["cluster_bootstrap"]["case_weighted"][
        "point_pp"
    ]
    f_macro = filtered_block["cluster_macro_averaged"]["delta_pp"]
    f_case = filtered_block["cluster_bootstrap"]["case_weighted"][
        "point_pp"
    ]
    orig_macro_dir = _direction_sign(orig_macro)
    orig_case_dir = _direction_sign(orig_case)
    f_macro_dir = _direction_sign(f_macro)
    f_case_dir = _direction_sign(f_case)
    macro_dir_kept = f_macro_dir == orig_macro_dir
    case_dir_kept = f_case_dir == orig_case_dir
    return {
        "test_role": "exploratory",
        "N": filtered_block["N"],
        "n_clusters": filtered_block["n_clusters"],
        "excluded_multi_cluster_case_count": int(excluded_count),
        "cluster_macro_delta_pp": f_macro,
        "cluster_macro_bootstrap_95ci_pp": filtered_block[
            "cluster_bootstrap"
        ]["cluster_macro_averaged"]["bootstrap_95ci_pp"],
        "case_weighted_delta_pp": f_case,
        "case_weighted_bootstrap_95ci_pp": filtered_block[
            "cluster_bootstrap"
        ]["case_weighted"]["bootstrap_95ci_pp"],
        "cluster_macro_point_pp": filtered_block["cluster_bootstrap"][
            "cluster_macro_averaged"
        ]["point_pp"],
        "case_weighted_point_pp": filtered_block["cluster_bootstrap"][
            "case_weighted"
        ]["point_pp"],
        "included_original": {
            "N": original_block["N"],
            "n_clusters": original_block["n_clusters"],
            "cluster_macro_delta_pp": orig_macro,
            "case_weighted_delta_pp": orig_case,
        },
        "delta_change_vs_original_included_pp": {
            "cluster_macro": round(f_macro - orig_macro, 6),
            "case_weighted": round(f_case - orig_case, 6),
        },
        "direction_maintained": bool(
            macro_dir_kept and case_dir_kept
        ),
        "direction_maintained_detail": {
            "cluster_macro": bool(macro_dir_kept),
            "case_weighted": bool(case_dir_kept),
        },
        "seed": int(seed),
        "B": int(B),
    }


def compute_target_cluster_metrics(
    cohorts: Mapping[str, Mapping[str, Any]],
    cohort_strata: Mapping[str, Mapping[str, Any]],
    pdb_cluster_assignments: Mapping[str, Mapping[str, Any]],
    clustering_summary: Mapping[str, Any],
    *,
    seed: int = BOOTSTRAP_SEED,
    B: int = BOOTSTRAP_B,
) -> dict[str, Any]:
    """Compute P1-04 target/cluster metrics for required scopes."""
    scopes: dict[str, Any] = {}
    scope_pids: dict[str, dict[str, list[str]]] = {}
    scope_cluster_maps: dict[str, dict[str, dict[str, str]]] = {}
    cohort_keys = list(INDIVIDUAL_COHORT_KEYS) + list(CLUSTER_METRIC_POOL_KEYS)
    for key in cohort_keys:
        cases = cohorts[key]["cases"]
        stratum_stats = cohort_strata[key]["strata"]["BB"][
            BB_OVERLAP_NOT_DETECTED
        ]
        clean_pids = list(stratum_stats["case_ids"])
        clean_cluster_map = {
            pid: str(pdb_cluster_assignments[pid]["assigned_cluster_id"])
            for pid in clean_pids
        }
        scope_pids[key] = {BB_OVERLAP_NOT_DETECTED: clean_pids}
        scope_cluster_maps[key] = {
            BB_OVERLAP_NOT_DETECTED: clean_cluster_map
        }
        entry = {
            BB_OVERLAP_NOT_DETECTED: build_cluster_metric_block(
                clean_pids,
                cases,
                clean_cluster_map,
                seed=seed,
                B=B,
            )
        }
        if key in CLUSTER_METRIC_POOL_KEYS:
            all_pids = list(cohorts[key]["pdb_ids"])
            all_cluster_map = {
                pid: str(
                    pdb_cluster_assignments[pid]["assigned_cluster_id"]
                )
                for pid in all_pids
            }
            scope_pids[key]["ALL_ORIGINAL"] = all_pids
            scope_cluster_maps[key]["ALL_ORIGINAL"] = all_cluster_map
            entry["ALL_ORIGINAL"] = build_cluster_metric_block(
                all_pids,
                cases,
                all_cluster_map,
                seed=seed,
                B=B,
            )
        scopes[key] = entry
    multi_cluster_pids = {
        pid
        for pid, rec in pdb_cluster_assignments.items()
        if int(rec.get("n_member_clusters", 1)) > 1
    }
    exclusion_scopes: dict[str, Any] = {}
    for key in cohort_keys:
        cases = cohorts[key]["cases"]
        exclusion_scopes[key] = {}
        for scope_name, pids in scope_pids[key].items():
            filtered_pids = [
                pid for pid in pids if pid not in multi_cluster_pids
            ]
            filtered_block = build_cluster_metric_block(
                filtered_pids,
                cases,
                scope_cluster_maps[key][scope_name],
                seed=seed,
                B=B,
            )
            exclusion_scopes[key][scope_name] = (
                _build_multi_cluster_exclusion_entry(
                    scopes[key][scope_name],
                    filtered_block,
                    len(pids) - len(filtered_pids),
                    seed=seed,
                    B=B,
                )
            )
    multi_cluster_exclusion_sensitivity = {
        "test_role": "exploratory",
        "description": (
            "Sensitivity analysis excluding all multi-cluster PDBs (members "
            "of more than one MMseqs2 30%-id/80%-span sequence cluster in "
            "the 605 assigned eval cases); only single-cluster-attributed "
            "cases are retained. Reports post-exclusion N, n_clusters, "
            "equal-weight cluster macro delta and paired-cluster bootstrap "
            "95% CI, case-weighted delta and paired-cluster bootstrap 95% "
            "CI (seed=20261226, B=10000), and delta change/direction "
            "versus the included-original analysis."
        ),
        "multi_cluster_case_count_in_605_assigned_cases": len(
            multi_cluster_pids
        ),
        "multi_cluster_case_ids_sha256": hashlib.sha256(
            ("\n".join(sorted(multi_cluster_pids)) + "\n").encode("utf-8")
        ).hexdigest(),
        "bootstrap_seed": int(seed),
        "bootstrap_B": int(B),
        "methodological_limitations": [
            MULTI_CLUSTER_EXCLUSION_LIMITATION,
            (
                "Excluding multi-cluster PDBs is a sensitivity analysis "
                "only; it does not replace the primary case-level sealed "
                "analysis or the full cluster-unit metrics, and the "
                "remaining single-cluster assignment still uses the "
                "outcome-blind lexicographic SHA-256 rule."
            ),
        ],
        "sealed_r5_protocol_v2_recommendation": (
            MULTI_CLUSTER_EXCLUSION_RECOMMENDATION
        ),
        "scopes": exclusion_scopes,
    }
    return {
        "test_role": "exploratory",
        "official_stratum_name": BB_OVERLAP_NOT_DETECTED,
        "stratum_name_korean": BB_OVERLAP_NOT_DETECTED_KOR,
        "scopes": scopes,
        "multi_cluster_exclusion_sensitivity": (
            multi_cluster_exclusion_sensitivity
        ),
        "clustering": dict(clustering_summary),
        "metric_definitions": {
            "a_cluster_bootstrap": (
                "sequence-cluster unit paired bootstrap: resample sequence "
                "clusters with replacement (B=10000, seed=20261226), include "
                "all paired PDB cases assigned to each sampled cluster; "
                "report 95% percentile CI for Betelgeuze - smina delta_pp "
                "(both case-weighted and equal-weight cluster macro variants)"
            ),
            "b_cluster_macro_averaged": (
                "equal weight per unique sequence cluster: mean over "
                "clusters of per-cluster success rate for each engine, then "
                "delta_pp = BG macro - smina macro"
            ),
            "c_deterministic_representative": (
                "one representative PDB per sequence cluster = "
                "lexicographically first PDB ID in that cluster within the "
                "evaluated scope (fixed outcome-blind rule); report success "
                "rates, delta_pp, and exact two-sided McNemar p-value on the "
                "representative set"
            ),
            "d_multi_cluster_exclusion_sensitivity": (
                "exclude the 42 multi-cluster PDBs from the 605 mapped "
                "cases and recompute N, n_clusters, cluster macro delta "
                "and case-weighted delta with paired-cluster bootstrap "
                "95% CI (seed=20261226, B=10000) for each required "
                "scope; report delta change and direction maintenance "
                "versus included original. SHA-256 lexicographic-first "
                "cluster selection is outcome-blind but not guaranteed to "
                "be biologically binding-chain representative; "
                "binding-chain-anchored attribution should be fixed in "
                "Sealed-R5 Protocol v2 preregistration."
            ),
        },
    }


def _stratum_case_ids(
    cohort: Mapping[str, Any], family: str, stratum: str
) -> list[str]:
    if stratum == "ALL_ORIGINAL":
        return list(cohort["pdb_ids"])
    if family == "BB" and stratum == BB_CLEAN_LEGACY_ALIAS:
        stratum = BB_OVERLAP_NOT_DETECTED
    # classify_case_flags uses family keys BB / SITE_MAXDIR / SITE_BIDIR /
    # LIGAND / ANY_KNOWN; map "ANY_KNOWN" family name to key.
    key = "ANY_KNOWN" if family == "ANY_KNOWN" else family
    return sorted(
        pid
        for pid, case in cohort["cases"].items()
        if case["strata"][key] == stratum
    )


def compute_cohort_strata(
    cohorts: Mapping[str, Mapping[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Compute per-cohort × family × stratum statistics and partitions."""
    families = {
        "BB": (
            BB_FAMILY_STRATA,
            {
                "BB_OVERLAP",
                BB_OVERLAP_NOT_DETECTED,
                "UNKNOWN_SEPARATE",
            },
        ),
        "SITE_MAXDIR": (
            SITE_MAXDIR_STRATA,
            {
                "SITE_GE_040_MAXDIR",
                "SITE_CLEAN_MAXDIR",
                "UNKNOWN_SEPARATE",
            },
        ),
        "SITE_BIDIR": (
            SITE_BIDIR_STRATA,
            {
                "SITE_GE_040_BIDIR",
                "SITE_CLEAN_BIDIR",
                "UNKNOWN_SEPARATE",
            },
        ),
        "LIGAND": (
            LIGAND_STRATA,
            {
                "LIGAND_SIMILAR",
                "LIGAND_CLEAN",
                "UNKNOWN_SEPARATE",
            },
        ),
        "ANY_KNOWN": (
            ANY_KNOWN_STRATA,
            {
                "ANY_KNOWN_OVERLAP",
                "ANY_KNOWN_CLEAN",
                "UNKNOWN_SEPARATE",
            },
        ),
        "BB_SENSITIVITY": (
            BB_SENSITIVITY_STRATA,
            {
                "BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE",
                "UNKNOWN_SEPARATE_NOT_BB",
                "NON_BB_ONLY_OVERLAP_KNOWN",
                "TRULY_CLEAN_KNOWN",
            },
        ),
    }
    out: dict[str, dict[str, Any]] = {}
    for key, cohort in cohorts.items():
        cases = cohort["cases"]
        family_stats: dict[str, Any] = {}
        partitions: dict[str, Any] = {}
        for family, (stratum_order, partition_names) in families.items():
            strata: dict[str, Any] = {}
            for stratum in stratum_order:
                pids = _stratum_case_ids(cohort, family, stratum)
                stats = summarize_cases(pids, cases)
                stats["test_role"] = (
                    "primary"
                    if stratum == "ALL_ORIGINAL"
                    else "exploratory"
                )
                if stratum != "ALL_ORIGINAL":
                    stats["case_ids"] = pids
                strata[stratum] = stats
            partition_ids: list[str] = []
            for name in sorted(partition_names):
                partition_ids.extend(
                    _stratum_case_ids(cohort, family, name)
                )
            sum_n = sum(
                strata[name]["N"] for name in partition_names
            )
            partitions[family] = {
                "partition_members": sorted(partition_names),
                "sum_partition_N": sum_n,
                "ALL_ORIGINAL_N": strata["ALL_ORIGINAL"]["N"],
                "sum_equals_ALL_ORIGINAL": (
                    sum_n == strata["ALL_ORIGINAL"]["N"]
                ),
                "partition_case_count_sum_correct": (
                    sum_n == len(partition_ids)
                    and len(partition_ids) == len(set(partition_ids))
                ),
                "unknown_disjoint_from_clean_and_overlap": (
                    not (
                        set(
                            _stratum_case_ids(
                                cohort, family, "UNKNOWN_SEPARATE"
                            )
                        )
                        & set(
                            {
                                p
                                for name in partition_names
                                if name != "UNKNOWN_SEPARATE"
                                for p in _stratum_case_ids(
                                    cohort, family, name
                                )
                            }
                        )
                    )
                ),
            }
            if family == "BB":
                bb_primary = strata[BB_OVERLAP_NOT_DETECTED]
                bb_primary["legacy_alias"] = BB_CLEAN_LEGACY_ALIAS
                bb_primary["official_stratum_name"] = (
                    BB_OVERLAP_NOT_DETECTED
                )
                # Backward-compatible JSON alias: identical data object.
                strata[BB_CLEAN_LEGACY_ALIAS] = bb_primary
            family_stats[family] = strata
        non_bb_only_cases = sorted(
            pid
            for pid, case in cases.items()
            if case["strata"]["NON_BB_ONLY_FLAG"]
        )
        out[key] = {
            "label": cohort["label"],
            "kind": cohort["kind"],
            "composition": cohort["composition"],
            "notes": cohort["notes"],
            "N": cohort["N"],
            "pdb_ids": cohort["pdb_ids"],
            "strata": family_stats,
            "partitions": partitions,
            "non_bb_only_flag_count": len(non_bb_only_cases),
            "non_bb_only_flag_case_ids": non_bb_only_cases,
            "unknown_separate_case_ids": sorted(
                pid
                for pid, case in cases.items()
                if case["flags"]["has_unknown_pair"]
            ),
            "bb_overlap_case_ids": sorted(
                pid
                for pid, case in cases.items()
                if case["strata"]["BB"] == "BB_OVERLAP"
            ),
            "ligand_similar_case_ids": sorted(
                pid
                for pid, case in cases.items()
                if case["strata"]["LIGAND"] == "LIGAND_SIMILAR"
            ),
            "site_ge_040_bidir_case_ids": sorted(
                pid
                for pid, case in cases.items()
                if case["strata"]["SITE_BIDIR"] == "SITE_GE_040_BIDIR"
            ),
            "site_ge_040_maxdir_case_ids": sorted(
                pid
                for pid, case in cases.items()
                if case["strata"]["SITE_MAXDIR"]
                == "SITE_GE_040_MAXDIR"
            ),
        }
    return out


def verify_sealed_headlines(
    cohorts: Mapping[str, Mapping[str, Any]],
    cohort_strata: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Verify ALL_ORIGINAL counts/p-values against sealed headline values."""
    checks: list[dict[str, Any]] = []
    discrepancies: list[dict[str, Any]] = []
    observed_summary: dict[str, Any] = {}
    expectations: dict[str, dict[str, Any]] = {
        k: dict(v) for k, v in SEALED_HEADLINE_EXPECTED.items()
    }
    # Pool expectations also carry expected values in POOL_SPECS.
    for pool_key, spec in POOL_SPECS.items():
        exp = spec.get("expected", {})
        merged = expectations.setdefault(pool_key, {})
        for k in [
            "betelgeuze_top1_k",
            "smina_top1_k",
            "betelgeuze_pb_chem_valid_k",
            "betelgeuze_best_pol_le_2A_k",
            "mcnemar_sealed_string",
        ]:
            if k in exp and exp[k] is not None:
                merged.setdefault(k, exp[k])
        merged.setdefault("N", spec["N"])
    # Standard cohort expected N fallback from raw case counts.
    for key, spec in BASE_COHORT_RAW_SPECS.items():
        expectations.setdefault(key, {})
        expectations[key].setdefault("N", spec["raw_cases"])
    for key, expected in expectations.items():
        if key not in cohort_strata:
            discrepancies.append(
                {"cohort": key, "issue": "cohort missing from computed output"}
            )
            continue
        stats = cohort_strata[key]["strata"]["BB"]["ALL_ORIGINAL"]
        obs: dict[str, Any] = {
            "N": stats["N"],
            "betelgeuze_top1_k": stats["betelgeuze_top1_k"],
            "smina_top1_k": stats["smina_top1_k"],
            "betelgeuze_pb_chem_valid_k": stats["pb_chem_valid"][
                "betelgeuze"
            ]["k"],
            "smina_pb_chem_valid_k": stats["pb_chem_valid"]["smina"]["k"],
            "betelgeuze_best_pol_le_2A_k": stats["best_pol_le_2A"][
                "betelgeuze"
            ]["k"],
            "betelgeuze_top1_pct": stats["betelgeuze_top1_pct"],
            "smina_top1_pct": stats["smina_top1_pct"],
            "delta_top1_pp": stats["delta_top1_pp"],
            "betelgeuze_only_win": stats["betelgeuze_only_win"],
            "smina_only_win": stats["smina_only_win"],
            "mcnemar_exact_two_sided_p": stats[
                "mcnemar_exact_two_sided_p"
            ],
        }
        observed_summary[key] = obs
        for metric in [
            "N",
            "betelgeuze_top1_k",
            "smina_top1_k",
            "betelgeuze_pb_chem_valid_k",
            "smina_pb_chem_valid_k",
            "betelgeuze_best_pol_le_2A_k",
        ]:
            if metric not in expected or expected[metric] is None:
                continue
            match = obs[metric] == expected[metric]
            row = {
                "cohort": key,
                "metric": metric,
                "expected": expected[metric],
                "observed": obs[metric],
                "match": match,
            }
            checks.append(row)
            if not match:
                discrepancies.append(row)
        if expected.get("mcnemar_sealed_string") is not None:
            sealed_str = str(expected["mcnemar_sealed_string"])
            p = obs["mcnemar_exact_two_sided_p"]
            decimals = (
                len(sealed_str.split(".")[1])
                if "." in sealed_str
                else 0
            )
            observed_str = (
                f"{float(p):.{decimals}f}" if p is not None else None
            )
            match = observed_str == sealed_str
            row = {
                "cohort": key,
                "metric": "mcnemar_exact_two_sided_p_sealed_format",
                "expected": sealed_str,
                "observed": observed_str,
                "observed_unrounded": p,
                "match": match,
            }
            checks.append(row)
            if not match:
                discrepancies.append(row)
    return {
        "checks": checks,
        "discrepancies": discrepancies,
        "all_match": len(discrepancies) == 0,
        "observed_all_original": observed_summary,
        "expected": expectations,
        "source": (
            "BENCHMARK_CARD.md §1 sealed public benchmark table and §2 "
            "Sealed-R4-Drug Phase 1 table"
        ),
    }


def _paired_diffs_for_pids(
    pids: Sequence[str],
    cases: Mapping[str, Mapping[str, Any]],
) -> list[float]:
    diffs: list[float] = []
    for pid in pids:
        bg = cases[pid]["r35"]["success"]
        sm = cases[pid]["smina"]["success"]
        if isinstance(bg, bool) and isinstance(sm, bool):
            diffs.append(float(int(bg) - int(sm)))
    return diffs


def _fisher_engine_contrast(
    overlap_stats: Mapping[str, Any],
    clean_stats: Mapping[str, Any],
    engine: str,
) -> dict[str, Any]:
    k_key = f"{engine}_top1_k"
    pct_key = f"{engine}_top1_pct"
    ci_key = f"{engine}_wilson_95ci"
    o_k = int(overlap_stats[k_key])
    o_n = int(overlap_stats["N"])
    c_k = int(clean_stats[k_key])
    c_n = int(clean_stats["N"])
    o_pct = overlap_stats[pct_key]
    c_pct = clean_stats[pct_key]
    p = (
        fisher_exact_two_sided(o_k, o_n - o_k, c_k, c_n - c_k)
        if o_n > 0 and c_n > 0
        else None
    )
    delta = (
        round(o_pct - c_pct, 6)
        if o_pct is not None and c_pct is not None
        else None
    )
    return {
        "overlap_N": o_n,
        "clean_N": c_n,
        "overlap_k": o_k,
        "clean_k": c_k,
        "overlap_pct": o_pct,
        "clean_pct": c_pct,
        "overlap_wilson_95ci": overlap_stats[ci_key],
        "clean_wilson_95ci": clean_stats[ci_key],
        "delta_pp_overlap_minus_clean": delta,
        "fisher_exact_two_sided_p": round(p, 12) if p is not None else None,
    }


def _clean_vs_smina_summary(stats: Mapping[str, Any]) -> dict[str, Any]:
    bg_k = int(stats["betelgeuze_top1_k"])
    sm_k = int(stats["smina_top1_k"])
    n = int(stats["N"])
    fisher_p = (
        fisher_exact_two_sided(bg_k, n - bg_k, sm_k, n - sm_k)
        if n > 0
        else None
    )
    p = stats["mcnemar_exact_two_sided_p"]
    delta = stats["delta_top1_pp"]
    return {
        "test_role": "exploratory",
        "N": n,
        "betelgeuze_top1_k": bg_k,
        "betelgeuze_top1_pct": stats["betelgeuze_top1_pct"],
        "betelgeuze_wilson_95ci": stats["betelgeuze_wilson_95ci"],
        "smina_top1_k": sm_k,
        "smina_top1_pct": stats["smina_top1_pct"],
        "smina_wilson_95ci": stats["smina_wilson_95ci"],
        "delta_top1_pp": delta,
        "betelgeuze_only_win": stats["betelgeuze_only_win"],
        "smina_only_win": stats["smina_only_win"],
        "mcnemar_exact_two_sided_p": p,
        "fisher_exact_two_sided_bg_vs_smina_p": (
            round(fisher_p, 12) if fisher_p is not None else None
        ),
        "significant_positive_at_0_05_mcnemar": bool(
            delta is not None
            and delta > 0
            and p is not None
            and p < 0.05
        ),
    }


def compute_comparisons(
    cohorts: Mapping[str, Mapping[str, Any]],
    cohort_strata: Mapping[str, Mapping[str, Any]],
    *,
    B: int = BOOTSTRAP_B,
) -> dict[str, dict[str, Any]]:
    """Compute within-engine Fisher contrasts and DiD per cohort/pool."""
    specs = {
        "BB": ("BB_OVERLAP", BB_OVERLAP_NOT_DETECTED),
        "SITE_BIDIR": ("SITE_GE_040_BIDIR", "SITE_CLEAN_BIDIR"),
        "SITE_MAXDIR": ("SITE_GE_040_MAXDIR", "SITE_CLEAN_MAXDIR"),
    }
    out: dict[str, Any] = {}
    for key, cohort in cohorts.items():
        cohort_out: dict[str, Any] = {}
        cases = cohort["cases"]
        family_stats = cohort_strata[key]["strata"]
        for family, (overlap_name, clean_name) in specs.items():
            ov_stats = family_stats[family][overlap_name]
            cl_stats = family_stats[family][clean_name]
            unknown_stats = family_stats[family]["UNKNOWN_SEPARATE"]
            bg_contrast = _fisher_engine_contrast(
                ov_stats, cl_stats, "betelgeuze"
            )
            sm_contrast = _fisher_engine_contrast(
                ov_stats, cl_stats, "smina"
            )
            diffs_ov = _paired_diffs_for_pids(
                ov_stats["case_ids"], cases
            )
            diffs_cl = _paired_diffs_for_pids(
                cl_stats["case_ids"], cases
            )
            did = bootstrap_did_paired(
                diffs_ov, diffs_cl, seed=BOOTSTRAP_SEED, B=B
            )
            clean_summary = _clean_vs_smina_summary(cl_stats)
            if family == "BB":
                clean_summary["legacy_alias"] = BB_CLEAN_LEGACY_ALIAS
                clean_summary["official_stratum_name"] = (
                    BB_OVERLAP_NOT_DETECTED
                )
            cohort_out[family] = {
                "overlap_stratum": overlap_name,
                "clean_stratum": clean_name,
                "clean_stratum_korean": (
                    BB_OVERLAP_NOT_DETECTED_KOR
                    if family == "BB"
                    else None
                ),
                "legacy_clean_stratum_alias": (
                    BB_CLEAN_LEGACY_ALIAS if family == "BB" else None
                ),
                "unknown_stratum": "UNKNOWN_SEPARATE",
                "overlap_N": ov_stats["N"],
                "clean_N": cl_stats["N"],
                "unknown_N": unknown_stats["N"],
                "betelgeuze_overlap_vs_clean": bg_contrast,
                "smina_overlap_vs_clean": sm_contrast,
                "difference_in_differences": did,
                "clean_stratum_betelgeuze_vs_smina": (
                    clean_summary
                ),
                "overlap_stratum_betelgeuze_vs_smina": (
                    _clean_vs_smina_summary(ov_stats)
                ),
            }
        # Ligand-similar family: Fisher/McNemar contrasts, no required DiD
        ov_stats = family_stats["LIGAND"]["LIGAND_SIMILAR"]
        cl_stats = family_stats["LIGAND"]["LIGAND_CLEAN"]
        cohort_out["LIGAND"] = {
            "overlap_stratum": "LIGAND_SIMILAR",
            "clean_stratum": "LIGAND_CLEAN",
            "unknown_stratum": "UNKNOWN_SEPARATE",
            "overlap_N": ov_stats["N"],
            "clean_N": cl_stats["N"],
            "unknown_N": family_stats["LIGAND"][
                "UNKNOWN_SEPARATE"
            ]["N"],
            "betelgeuze_overlap_vs_clean": _fisher_engine_contrast(
                ov_stats, cl_stats, "betelgeuze"
            ),
            "smina_overlap_vs_clean": _fisher_engine_contrast(
                ov_stats, cl_stats, "smina"
            ),
            "clean_stratum_betelgeuze_vs_smina": (
                _clean_vs_smina_summary(cl_stats)
            ),
            "overlap_stratum_betelgeuze_vs_smina": (
                _clean_vs_smina_summary(ov_stats)
            ),
        }
        # Overlap-flag sensitivity: ANY_KNOWN_OVERLAP vs BB_OVERLAP
        any_ov = family_stats["ANY_KNOWN"]["ANY_KNOWN_OVERLAP"]
        any_cl = family_stats["ANY_KNOWN"]["ANY_KNOWN_CLEAN"]
        bb_ov = family_stats["BB"]["BB_OVERLAP"]
        bb_sens = family_stats["BB_SENSITIVITY"]
        bb_sens_names = [
            "BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE",
            "UNKNOWN_SEPARATE_NOT_BB",
            "NON_BB_ONLY_OVERLAP_KNOWN",
            "TRULY_CLEAN_KNOWN",
        ]
        cohort_out["OVERLAP_FLAG_SENSITIVITY"] = {
            "definition": (
                "BB_OVERLAP = true B-B overlap; ANY_KNOWN_OVERLAP = any "
                "known span pair (B-B or non-BB known); "
                "BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE moves the 5 "
                "eval PDBs that have both B-B and unknown-side pairs into "
                "the overlap flag for sensitivity only; "
                "NON_BB_ONLY_OVERLAP_KNOWN reports the 2 eval PDBs with "
                "only non-BB known overlaps separately; primary strata "
                "keep UNKNOWN_SEPARATE highest priority and never merge it "
                "into clean/overlap."
            ),
            "bb_overlap_N": bb_ov["N"],
            "any_known_overlap_N": any_ov["N"],
            "bb_overlap_and_unknown_cooccurrence_N": bb_sens[
                "BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE"
            ]["N"],
            "unknown_separate_not_bb_N": bb_sens[
                "UNKNOWN_SEPARATE_NOT_BB"
            ]["N"],
            "non_bb_only_overlap_known_N": bb_sens[
                "NON_BB_ONLY_OVERLAP_KNOWN"
            ]["N"],
            "truly_clean_known_N": bb_sens["TRULY_CLEAN_KNOWN"]["N"],
            "bb_sensitivity_strata_compact": {
                name: {
                    "N": bb_sens[name]["N"],
                    "betelgeuze_top1_k": bb_sens[name][
                        "betelgeuze_top1_k"
                    ],
                    "betelgeuze_top1_pct": bb_sens[name][
                        "betelgeuze_top1_pct"
                    ],
                    "smina_top1_k": bb_sens[name]["smina_top1_k"],
                    "smina_top1_pct": bb_sens[name]["smina_top1_pct"],
                    "delta_top1_pp": bb_sens[name][
                        "delta_top1_pp"
                    ],
                    "case_ids": bb_sens[name]["case_ids"],
                }
                for name in bb_sens_names
            },
            "betelgeuze_bb_including_unknown_vs_truly_clean": (
                _fisher_engine_contrast(
                    bb_sens[
                        "BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE"
                    ],
                    bb_sens["TRULY_CLEAN_KNOWN"],
                    "betelgeuze",
                )
            ),
            "smina_bb_including_unknown_vs_truly_clean": (
                _fisher_engine_contrast(
                    bb_sens[
                        "BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE"
                    ],
                    bb_sens["TRULY_CLEAN_KNOWN"],
                    "smina",
                )
            ),
            "non_bb_only_CLEAN_cases_count": len(
                cohort_strata[key]["non_bb_only_flag_case_ids"]
            ),
            "non_bb_only_case_ids": cohort_strata[key][
                "non_bb_only_flag_case_ids"
            ],
            "any_known_overlap_betelgeuze_top1_k": any_ov[
                "betelgeuze_top1_k"
            ],
            "any_known_overlap_smina_top1_k": any_ov[
                "smina_top1_k"
            ],
            "any_known_clean_betelgeuze_top1_k": any_cl[
                "betelgeuze_top1_k"
            ],
            "any_known_clean_smina_top1_k": any_cl["smina_top1_k"],
            "betelgeuze_overlap_vs_clean_any_known": (
                _fisher_engine_contrast(
                    any_ov, any_cl, "betelgeuze"
                )
            ),
            "smina_overlap_vs_clean_any_known": (
                _fisher_engine_contrast(any_ov, any_cl, "smina")
            ),
        }
        out[key] = cohort_out
    return out


def build_answers(
    cohorts: Mapping[str, Mapping[str, Any]],
    cohort_strata: Mapping[str, Mapping[str, Any]],
    comparisons: Mapping[str, Mapping[str, Any]],
    multiplicity: Mapping[str, Any] | None = None,
    site_multiplicity: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build explicit structured and narrative answers to (a) and (b)."""
    if multiplicity is None:
        multiplicity = compute_bb_overlap_not_detected_multiplicity(
            comparisons
        )
    if site_multiplicity is None:
        site_multiplicity = compute_site_clean_bidir_multiplicity(
            comparisons
        )
    # Question (a): overlap inflation vs target-difficulty confounding.
    diag: dict[str, Any] = {}
    bb_did_positive_ci: list[str] = []
    bidir_did_positive_ci: list[str] = []
    for key in cohorts:
        comp = comparisons[key]
        bb = comp["BB"]
        bid = comp["SITE_BIDIR"]
        bb_did = bb["difference_in_differences"]
        bid_did = bid["difference_in_differences"]
        diag[key] = {
            "BB": {
                "betelgeuze_overlap_minus_clean_pp": bb[
                    "betelgeuze_overlap_vs_clean"
                ]["delta_pp_overlap_minus_clean"],
                "betelgeuze_fisher_p": bb[
                    "betelgeuze_overlap_vs_clean"
                ]["fisher_exact_two_sided_p"],
                "smina_overlap_minus_clean_pp": bb[
                    "smina_overlap_vs_clean"
                ]["delta_pp_overlap_minus_clean"],
                "smina_fisher_p": bb[
                    "smina_overlap_vs_clean"
                ]["fisher_exact_two_sided_p"],
                "did_pp": bb_did["point_pp"] if bb_did else None,
                "did_bootstrap_95ci_pp": (
                    bb_did["bootstrap_95ci_pp"] if bb_did else None
                ),
            },
            "SITE_BIDIR": {
                "betelgeuze_overlap_minus_clean_pp": bid[
                    "betelgeuze_overlap_vs_clean"
                ]["delta_pp_overlap_minus_clean"],
                "betelgeuze_fisher_p": bid[
                    "betelgeuze_overlap_vs_clean"
                ]["fisher_exact_two_sided_p"],
                "smina_overlap_minus_clean_pp": bid[
                    "smina_overlap_vs_clean"
                ]["delta_pp_overlap_minus_clean"],
                "smina_fisher_p": bid[
                    "smina_overlap_vs_clean"
                ]["fisher_exact_two_sided_p"],
                "did_pp": bid_did["point_pp"] if bid_did else None,
                "did_bootstrap_95ci_pp": (
                    bid_did["bootstrap_95ci_pp"] if bid_did else None
                ),
            },
        }
        if (
            bb_did
            and bb_did["bootstrap_95ci_pp"][0] is not None
            and bb_did["bootstrap_95ci_pp"][0] > 0.0
        ):
            bb_did_positive_ci.append(key)
        if (
            bid_did
            and bid_did["bootstrap_95ci_pp"][0] is not None
            and bid_did["bootstrap_95ci_pp"][0] > 0.0
        ):
            bidir_did_positive_ci.append(key)
    # Question (b): clean-stratum performance vs smina.
    clean_rows: dict[str, Any] = {}
    for key in cohorts:
        bb_clean_summary = comparisons[key]["BB"][
            "clean_stratum_betelgeuze_vs_smina"
        ]
        clean_rows[key] = {
            BB_OVERLAP_NOT_DETECTED: bb_clean_summary,
            BB_CLEAN_LEGACY_ALIAS: bb_clean_summary,
            "SITE_CLEAN_BIDIR": comparisons[key]["SITE_BIDIR"][
                "clean_stratum_betelgeuze_vs_smina"
            ],
        }
    sig_bb_clean = sorted(
        k
        for k, v in clean_rows.items()
        if v[BB_OVERLAP_NOT_DETECTED][
            "significant_positive_at_0_05_mcnemar"
        ]
    )
    sig_bidir_clean = sorted(
        k
        for k, v in clean_rows.items()
        if v["SITE_CLEAN_BIDIR"][
            "significant_positive_at_0_05_mcnemar"
        ]
    )
    pooled_keys = [
        k for k in POOL_SPECS if k in clean_rows
    ]
    pooled_clean_summary = {
        k: clean_rows[k] for k in pooled_keys
    }
    def _fmt_clean(key: str, fam: str) -> str:
        r = clean_rows[key][fam]
        return (
            f"{key} {fam}: N={r['N']}, R3.5={r['betelgeuze_top1_k']}/"
            f"{r['N']} ({r['betelgeuze_top1_pct']}%) vs smina="
            f"{r['smina_top1_k']}/{r['N']} ({r['smina_top1_pct']}%), "
            f"delta={r['delta_top1_pp']}pp, McNemar p="
            f"{r['mcnemar_exact_two_sided_p']}, Fisher p="
            f"{r['fisher_exact_two_sided_bg_vs_smina_p']}"
        )
    def _fmt_did(key: str, fam: str) -> str:
        c = comparisons[key][fam]
        bg = c["betelgeuze_overlap_vs_clean"]
        sm = c["smina_overlap_vs_clean"]
        did = c["difference_in_differences"]
        ci = (
            f"[{did['bootstrap_95ci_pp'][0]}, "
            f"{did['bootstrap_95ci_pp'][1]}]"
            if did
            else "NA"
        )
        return (
            f"{key} {fam}: BG overlap-clean={bg['delta_pp_overlap_minus_clean']}pp "
            f"(Fisher p={bg['fisher_exact_two_sided_p']}), smina="
            f"{sm['delta_pp_overlap_minus_clean']}pp "
            f"(p={sm['fisher_exact_two_sided_p']}), DiD="
            f"{did['point_pp'] if did else None}pp CI={ci}"
        )

    pooled_did_text = " | ".join(
        _fmt_did(k, fam)
        for k in pooled_keys
        for fam in ("BB", "SITE_BIDIR")
    )
    answer_a = (
        "Overlap inflation test: DiD = (Betelgeuze - smina) on overlap "
        "minus that on clean, paired-case stratified bootstrap 95% CI "
        "(seed=20261226, B=10000). Pooled results: "
        + pooled_did_text
        + ". Positive DiD with 95% CI excluding 0: BB cohorts "
        + f"{bb_did_positive_ci}; SITE_BIDIR cohorts "
        + f"{bidir_did_positive_ci}. "
        "Smina is the negative control (not trained on R3.5-train-4269): "
        "when smina also rises on overlap (e.g., Sealed-R3 BB smina "
        "overlap-clean +39.79pp, Fisher p=0.0030 vs BG +36.13pp, "
        "p=0.0076; SITE_BIDIR smina +47.65pp, p=0.0057), that is "
        "target-difficulty confounding rather than Betelgeuze-specific "
        "inflation; the DiD isolates the excess and can be zero or "
        "negative when smina benefits more on overlap. Honest read: "
        "nominal (unadjusted 95% CI) positive DiD signals exist for "
        "ALL4_SEALED_485 BB and PB-Unseen-100 BB, while pooled "
        "DRUG_LIKE_SEALED_398 BB and all pooled SITE_BIDIR DiD CIs "
        "include 0, so overlap inflation cannot be established uniformly "
        "at 0.05; clean-stratum comparisons answer (b)."
    )
    pooled_clean_text = " | ".join(
        _fmt_clean(k, fam)
        for k in pooled_keys
        for fam in (BB_OVERLAP_NOT_DETECTED, "SITE_CLEAN_BIDIR")
    )
    sig_clean_pool = {
        k: {
            BB_OVERLAP_NOT_DETECTED: clean_rows[k][
                BB_OVERLAP_NOT_DETECTED
            ][
                "significant_positive_at_0_05_mcnemar"
            ],
            BB_CLEAN_LEGACY_ALIAS: clean_rows[k][
                BB_OVERLAP_NOT_DETECTED
            ][
                "significant_positive_at_0_05_mcnemar"
            ],
            "SITE_CLEAN_BIDIR": clean_rows[k]["SITE_CLEAN_BIDIR"][
                "significant_positive_at_0_05_mcnemar"
            ],
        }
        for k in pooled_keys
    }
    answer_b = (
        "BB_OVERLAP_NOT_DETECTED (결합 체인 중복 미검출군) and "
        "SITE_CLEAN_BIDIR generalization vs smina: "
        + pooled_clean_text
        + ". On pooled DRUG_LIKE_SEALED_398 and ALL4_SEALED_485 "
        "BB_OVERLAP_NOT_DETECTED strata the deltas are positive but NOT "
        "statistically significant (nominal McNemar p>0.05; Fisher "
        "p>0.05). Sealed-R4-Drug shows a nominal unadjusted exact "
        "McNemar p=0.0213 on BB_OVERLAP_NOT_DETECTED (delta +12.99pp, "
        "N=77, K=36 clusters) and a nominal p=0.0213 on SITE_CLEAN_BIDIR "
        "(delta +12.20pp), but in the BB 5-cohort BB_OVERLAP_NOT_DETECTED "
        "exploratory exact McNemar family the Bonferroni and "
        "Holm-Bonferroni adjusted p-values are both 0.10635 (> "
        "alpha=0.05), so significance is not maintained; cluster "
        "equal-weight (macro) delta is +9.10pp 95% CI [-4.86, +23.06]pp "
        "and the 1-representative-per-cluster p=0.6875, making this a "
        "non-significant exploratory signal. SITE_CLEAN_BIDIR is a "
        "distinct exploratory family from the BB 5-cohort test set; its "
        "separate SITE 5-cohort Bonferroni/Holm adjusted p-values are "
        "also 0.10635 (>0.05), and the BB and SITE strata are not "
        "combined into a superiority claim. Under pooled strata "
        "(DRUG_LIKE_SEALED_398 N=398; ALL4_SEALED_485 N=485) and "
        "multiplicity-corrected criteria, statistical superiority of "
        "Betelgeuze over smina is not demonstrated in any cohort "
        "(0 cohorts). CASF-85 "
        "BB_OVERLAP_NOT_DETECTED deltas are negative (-5.80pp/-5.48pp) "
        "and not significant. Unadjusted nominal p<0.05 cohorts "
        f"(descriptive only): BB family {sig_bb_clean}; separate SITE "
        f"family {sig_bidir_clean}. After 5-cohort multiplicity "
        "correction, 0 cohorts remain significant in either family. "
        f"Corrected verdict: "
        f"{R4_CORRECTED_VERDICT_KO}."
    )
    return {
        "question_a_overlap_inflation_vs_confounding": {
            "summary": answer_a,
            "per_cohort": diag,
            "positive_did_ci_BB_cohorts": bb_did_positive_ci,
            "positive_did_ci_SITE_BIDIR_cohorts": bidir_did_positive_ci,
            "pooled_clean_and_did": {
                k: {
                    "BB": diag[k]["BB"],
                    "SITE_BIDIR": diag[k]["SITE_BIDIR"],
                }
                for k in pooled_keys
            },
        },
        "question_b_clean_generalization_vs_smina": {
            "summary": answer_b,
            "test_role": "exploratory",
            "corrected_verdict_ko": R4_CORRECTED_VERDICT_KO,
            "corrected_verdict_en": R4_CORRECTED_VERDICT_EN,
            "unified_superiority_conclusion_ko": (
                UNIFIED_SUPERIORITY_CONCLUSION_KO
            ),
            "unified_superiority_conclusion_en": (
                UNIFIED_SUPERIORITY_CONCLUSION_EN
            ),
            "legacy_alias": BB_CLEAN_LEGACY_ALIAS,
            "multiplicity_adjustments": dict(multiplicity),
            "site_clean_bidir_multiplicity_adjustments": dict(
                site_multiplicity
            ),
            "multiplicity_families_are_separate_not_combined": True,
            "significant_cohort_count_after_bonferroni": {
                "BB_OVERLAP_NOT_DETECTED": int(
                    multiplicity.get(
                        "significant_cohort_count_after_bonferroni", 0
                    )
                ),
                "SITE_CLEAN_BIDIR": int(
                    site_multiplicity.get(
                        "significant_cohort_count_after_bonferroni", 0
                    )
                ),
            },
            "significant_cohort_count_after_holm": {
                "BB_OVERLAP_NOT_DETECTED": int(
                    multiplicity.get(
                        "significant_cohort_count_after_holm", 0
                    )
                ),
                "SITE_CLEAN_BIDIR": int(
                    site_multiplicity.get(
                        "significant_cohort_count_after_holm", 0
                    )
                ),
            },
            "any_cohort_superior_after_multiplicity_adjustment": bool(
                multiplicity.get(
                    "any_cohort_statistically_superior_after_multiplicity_adjustment",
                    False,
                )
                or site_multiplicity.get(
                    "any_cohort_statistically_superior_after_multiplicity_adjustment",
                    False,
                )
            ),
            "pooled_superiority_not_demonstrated": True,
            "n_cohorts_with_demonstrated_superiority": 0,
            "per_cohort": clean_rows,
            "pooled": pooled_clean_summary,
            "significant_positive_cohorts_BB_OVERLAP_NOT_DETECTED": (
                sig_bb_clean
            ),
            "significant_positive_cohorts_BB_CLEAN": sig_bb_clean,
            "significant_positive_cohorts_SITE_CLEAN_BIDIR": (
                sig_bidir_clean
            ),
            "nominal_p_lt_0_05_cohorts_BB_OVERLAP_NOT_DETECTED": (
                sig_bb_clean
            ),
            "nominal_p_lt_0_05_cohorts_SITE_CLEAN_BIDIR": (
                sig_bidir_clean
            ),
            "significant_cohorts_after_multiplicity_adjustment": {
                "BB_OVERLAP_NOT_DETECTED": [],
                "SITE_CLEAN_BIDIR": [],
            },
            "pooled_significance_flags": sig_clean_pool,
            "stratum_name_aliases": {
                "official": BB_OVERLAP_NOT_DETECTED,
                "legacy_json_alias": BB_CLEAN_LEGACY_ALIAS,
            },
        },
    }


# ---------------------------------------------------------------------------
# Missing-raw declarations and persistent detail/evidence builders
# ---------------------------------------------------------------------------


def build_missing_raw_declarations(
    mapping: Mapping[str, Any],
) -> dict[str, Any]:
    """Document exact searched paths for unavailable CASF-2016/LIT raw rows."""
    casf_paths = [
        (R35_DIR, "R3.5 raw rows directory (only casf85/pb120/pb_unseen/sealed_r3 files)"),
        (R3_DIR, "Step 4 R3 eval/smina raw rows directory (only casf85/pb120/pb_unseen/sealed_r3)"),
        (R4_GATE_DIR, "Sealed-R4 gate raw rows directory (no CASF-2016)"),
        (
            SCRATCH / "step4_results",
            "Step4 results directory (CASF-85 only; no CASF-2016-285)",
        ),
        (
            Path("/tmp/step10_waveA/w1/casf2016"),
            "Step10 WaveA CASF-2016 run directory referenced by local evidence (absent)",
        ),
        (Path("/tmp/step10_waveA"), "Step10 WaveA temp root (absent)"),
        (
            CASF2016_RCSB_ROOT,
            "CASF-2016 local RCSB receptor cache (261 PDB structures only, no model predictions)",
        ),
        (
            EVIDENCE_DIR / "step10_waveA_vs_casf2016_baseline.json",
            "Local CASF-2016 baseline evidence: N=25 reduced e4/p8 diagnostic, not sealed e16/p32 and not N=285",
        ),
        (
            EVIDENCE_DIR / "step10_waveA_vs_casf2016_baseline.md",
            "Local CASF-2016 baseline markdown: same N=25 reduced-budget diagnostic",
        ),
        (
            EVIDENCE_DIR / "step10_waveC_w1_eval_audit.json",
            "Wave10C evaluation audit (evaluation protocol audit, not N=285 raw predictions)",
        ),
        (
            EVIDENCE_DIR / "step11_stage1_4_w2_rr7_full_3d_audit.json",
            "Stage 1.4 RR7 overlap evidence (no CASF-2016 docking/prediction rows)",
        ),
        (
            Path(
                "/mnt/193005ba-8531-4d0b-87c2-43c01ee2ce25/"
                "capacity-offload/2026-08-29/data/molecular-dynamics/"
                "data/public_benchmarks/pdbbind_casf_pose_affinity"
            ),
            "CASF-2016 public benchmark archive referenced by Wave10A baseline "
            "(affinity labels/ligand reference pickles/22,777 decoy pickles; "
            "no R3.5/smina per-case raw prediction rows)",
        ),
        (
            Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4"),
            "Stage 1.4 persistent work root (RR7 metadata/mmCIF, no CASF-2016 predictions)",
        ),
    ]
    searched_casf = []
    for p, note in casf_paths:
        exists = p.exists()
        searched_casf.append(
            {
                "path": str(p),
                "exists": exists,
                "search_note": note,
                "file_count": (
                    len(list(p.iterdir())) if p.is_dir() else (1 if p.is_file() else 0)
                ),
            }
        )
    # Inspect local baseline / LIT evidence for honest notes (no new runs).
    baseline_diag: dict[str, Any] = {}
    baseline_path = EVIDENCE_DIR / "step10_waveA_vs_casf2016_baseline.json"
    if baseline_path.is_file():
        bl = load_json(baseline_path)
        baseline_diag = {
            "path": str(baseline_path),
            "sha256": sha256_file(baseline_path),
            "docking_outcomes_n": len(bl.get("docking_outcomes", [])),
            "dataset_available_receptor_complex_pdb_count": bl.get(
                "dataset", {}
            ).get("receptor_complex_pdb_count_available_locally"),
            "protocol_budget_label": bl.get("protocol", {}).get(
                "budget_label"
            ),
            "usable_as_sealed_285": False,
            "reason": (
                "Only 25/285 structures have local receptor coordinates; "
                "reduced fast budget (e4/p8/refine=False; smina "
                "exhaustiveness 4), not sealed-e16/p32 and not the N=285 "
                "per-case raw prediction population; cannot be included "
                "or extrapolated to N=285."
            ),
        }
    lit_paths = [
        (Path("/tmp/step10_waveA"), "LIT Wave10A temp root (absent)"),
        (Path("/tmp/step10_wave10A"), "LIT SMILES provenance temp root (absent)"),
        (Path("/tmp/lit_pcba_subset_400"), "Step7 subset temp root (absent)"),
        (Path("/tmp/lit_pcba_vs_enrichment"), "Step7 VS enrichment temp root (absent)"),
        (
            LIT_ROOT,
            "LIT-PCBA persistent data root: 10 targets with actives/decoys TSV, metadata, pockets, receptors, prepared SDFs, manifest; no R3.5/smina per-ligand score rows",
        ),
        (
            LIT_ROOT / "ESR1_ant" / "actives.tsv.gz",
            "ESR1_ant labels (100 actives; labels only, no predictions)",
        ),
        (
            LIT_ROOT / "ESR1_ant" / "decoys.tsv.gz",
            "ESR1_ant labels (4,880 decoys; labels only, no predictions)",
        ),
        (
            EVIDENCE_DIR / "step10_waveA_lit_pcba_uncapped.json",
            "ESR1_ant uncapped N=4,980 aggregate metrics/top1 only; per-ligand rows not committed (TP53 per-ligand rows explicitly not committed)",
        ),
        (
            EVIDENCE_DIR / "vs_enrichment_report.json",
            "Bounded 5-target subset aggregate metrics only; no per-ligand rows",
        ),
        (
            EVIDENCE_DIR / "step10_waveA_ranking_gap_audit.json",
            "Aggregate ranking-gap audit; no LIT per-ligand predictions",
        ),
        (
            EVIDENCE_DIR / "step10_waveA_lit_pcba_uncapped.md",
            "LIT markdown aggregate report; no per-ligand rows",
        ),
        (
            LIT_ROOT / "manifest.json",
            "LIT-PCBA 10-target manifest (target->PDB mapping only)",
        ),
    ]
    searched_lit = []
    for p, note in lit_paths:
        exists = p.exists()
        searched_lit.append(
            {
                "path": str(p),
                "exists": exists,
                "search_note": note,
                "file_count": (
                    len(list(p.iterdir())) if p.is_dir() else (1 if p.is_file() else 0)
                ),
            }
        )
    lit_manifest = load_json(LIT_ROOT / "manifest.json")
    lit_targets = sorted(lit_manifest.get("targets", {}))
    lit_uncapped: dict[str, Any] = {}
    lit_uncapped_path = (
        EVIDENCE_DIR / "step10_waveA_lit_pcba_uncapped.json"
    )
    if lit_uncapped_path.is_file():
        lu = load_json(lit_uncapped_path)
        lit_uncapped = {
            "path": str(lit_uncapped_path),
            "sha256": sha256_file(lit_uncapped_path),
            "target": lu.get("dataset_provenance", {}).get("target"),
            "n_rows_aggregate": lu.get("r35_full_decoy", {}).get("n_rows"),
            "has_per_ligand_rows": False,
            "note": (
                "Aggregate metrics/top1 only; no per-ligand score rows "
                "committed locally."
            ),
        }
    lit_vs: dict[str, Any] = {}
    vs_path = EVIDENCE_DIR / "vs_enrichment_report.json"
    if vs_path.is_file():
        vs = load_json(vs_path)
        lit_vs = {
            "path": str(vs_path),
            "sha256": sha256_file(vs_path),
            "targets": sorted(vs.get("targets", {})),
            "pooled_schema_only": "aggregate metrics; per-ligand rows absent",
        }
    lit_ctx = mapping["verification"].get(
        "lit_pcba_rr7_context"
    ) or {}
    # fill lit context from mapping verification scope if not attached
    if not lit_ctx:
        lit_ctx = {
            "note": (
                "Stage 1.4 LIT-PCBA-10 RR7 mapping verified separately; "
                "see stage1_4_rr7_mapping_verification.scope['LIT-PCBA']."
            )
        }
    return {
        "CASF-2016-285": {
            "status": "RAW_PREDICTIONS_MISSING",
            "cohort": "CASF-2016 (N=285)",
            "fail_closed": True,
            "metrics": None,
            "per_stratum_metrics": None,
            "required": (
                "raw per-case R3.5-MC-B0 and smina predictions for all 285 "
                "CASF-2016 cases to include the 285 cohort"
            ),
            "searched_paths": searched_casf,
            "git_history_search": (
                "searched git log --all --name-only for casf2016: only "
                "step10_waveA_vs_casf2016_baseline.{json,md} and "
                "step10_waveA_casf2016_baseline.py (N=25 reduced-budget "
                "diagnostic), no N=285 per-case prediction rows"
            ),
            "local_evidence_found_but_unusable": baseline_diag,
            "no_fabrication_or_new_docking": True,
        },
        "LIT-PCBA": {
            "status": "RAW_PREDICTIONS_MISSING",
            "cohort": "LIT-PCBA (ESR1_ant N=4,980 labels; 10 persistent targets)",
            "fail_closed": True,
            "metrics": None,
            "per_stratum_metrics": None,
            "required": (
                "raw per-target/per-ligand R3.5/smina score rows or "
                "per-case top1 predictions to stratify with/without the 2 "
                "B-B-overlapping targets"
            ),
            "searched_paths": searched_lit,
            "local_targets": lit_targets,
            "local_evidence_found_but_unusable": {
                "step10_waveA_lit_pcba_uncapped": lit_uncapped,
                "vs_enrichment_report": lit_vs,
                "stage1_4_rr7_overlap_context": lit_ctx,
            },
            "no_fabrication_or_new_docking": True,
        },
    }


def build_detail_payload(
    *,
    cohorts: Mapping[str, Mapping[str, Any]],
    cohort_strata: Mapping[str, Mapping[str, Any]],
    mapping: Mapping[str, Any],
    comparisons: Mapping[str, Mapping[str, Any]],
    missing_raw: Mapping[str, Any],
    target_sequence_clusters: Mapping[str, Any] | None = None,
    pdb_cluster_assignments: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Full per-case detail cache under the persistent Stage 1.5 work root."""
    detail_cohorts: dict[str, Any] = {}
    for key, cohort in cohorts.items():
        cases_out: dict[str, Any] = {}
        for pid, case in cohort["cases"].items():
            cluster_assignment = (
                pdb_cluster_assignments.get(pid)
                if pdb_cluster_assignments is not None
                else None
            )
            cases_out[pid] = {
                "flags": case["flags"],
                "strata": case["strata"],
                "raw_r35": case["r35"],
                "raw_smina": case["smina"],
                "stage1_4_target_sequence_hashes": case["flags"][
                    "target_sequence_hashes"
                ],
                "target_sequence_hashes_cached_eval": (
                    list(cluster_assignment["target_sequence_hashes"])
                    if cluster_assignment is not None
                    else []
                ),
                "sequence_cluster_id": (
                    cluster_assignment["assigned_cluster_id"]
                    if cluster_assignment is not None
                    else None
                ),
                "sequence_cluster_assignment": (
                    dict(cluster_assignment)
                    if cluster_assignment is not None
                    else None
                ),
            }
        detail_cohorts[key] = {
            "label": cohort["label"],
            "kind": cohort["kind"],
            "composition": cohort["composition"],
            "N": cohort["N"],
            "pdb_ids": cohort["pdb_ids"],
            "cases": cases_out,
        }
    return {
        "schema": SCHEMA_ID,
        "stage": STAGE,
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "version": VERSION,
        "generated_at_utc": now_utc(),
        "claim_flags": dict(CLAIM_FLAGS),
        "stage1_4_rr7_mapping_verification": mapping["verification"],
        "cohorts": detail_cohorts,
        "cohort_strata_counts": {
            key: {
                family: {
                    stratum: stats["N"]
                    for stratum, stats in fam.items()
                }
                for family, fam in table["strata"].items()
            }
            for key, table in cohort_strata.items()
        },
        "comparisons": comparisons,
        "missing_raw_predictions": missing_raw,
        "target_sequence_clusters": (
            dict(target_sequence_clusters)
            if target_sequence_clusters is not None
            else None
        ),
        "bootstrap": {
            "seed": BOOTSTRAP_SEED,
            "B": BOOTSTRAP_B,
            "resampling_unit": (
                "paired cases within stratum independently, d_i = "
                "success_Betelgeuze - success_smina; DiD = mean(d)_overlap "
                "- mean(d)_clean; percentile 95% CI"
            ),
        },
        "no_raw_coordinates_or_raw_protein_sequences": True,
    }


def _compact_evidence_for_size(evidence: dict[str, Any]) -> None:
    """Drop repeated case_id lists from every stratum if over budget."""
    for cohort in evidence.get("cohorts", {}).values():
        for fam in cohort.get("strata", {}).values():
            for stats in fam.values():
                stats.pop("case_ids", None)


def build_test_role_metadata() -> dict[str, Any]:
    """Explicit primary vs exploratory test-role metadata."""
    primary_tests = []
    for key in SEALED_HEADLINE_EXPECTED:
        primary_tests.append(
            {
                "test_id": f"sealed_headline_{key}_ALL_ORIGINAL",
                "cohort_or_pool": key,
                "scope": "ALL_ORIGINAL",
                "metric": (
                    "top1 success pb_valid_and_le2 counts/rates + exact "
                    "two-sided McNemar Betelgeuze vs smina"
                ),
                "test_role": "primary",
                "source": "BENCHMARK_CARD.md §1/§2 sealed tables",
                "preregistered_sealed_headline": True,
            }
        )
    exploratory_tests = [
        {
            "test_id": (
                "bb_overlap_not_detected_5_cohort_exact_mcnemar_"
                "bonferroni_holm_family"
            ),
            "cohorts": list(INDIVIDUAL_COHORT_KEYS),
            "scope": BB_OVERLAP_NOT_DETECTED,
            "metric": "exact two-sided McNemar Betelgeuze vs smina",
            "test_role": "exploratory",
            "preregistered": False,
            "multiplicity": "Bonferroni + Holm-Bonferroni, m=5, alpha=0.05",
        },
        {
            "test_id": (
                "site_clean_bidir_5_cohort_exact_mcnemar_"
                "bonferroni_holm_family"
            ),
            "cohorts": list(INDIVIDUAL_COHORT_KEYS),
            "scope": "SITE_CLEAN_BIDIR",
            "metric": "exact two-sided McNemar Betelgeuze vs smina",
            "test_role": "exploratory",
            "preregistered": False,
            "multiplicity": (
                "Bonferroni + Holm-Bonferroni, m=5, alpha=0.05; distinct "
                "exploratory family, not combined with the BB family"
            ),
        },
        {
            "test_id": "all_stratum_stratified_contrasts_and_did",
            "scope": (
                "BB_OVERLAP_NOT_DETECTED, BB_OVERLAP, SITE_*, LIGAND*, "
                "ANY_KNOWN*, BB_SENSITIVITY, DiD"
            ),
            "metric": (
                "stratified Fisher/McNemar contrasts, paired-case "
                "bootstrap DiD"
            ),
            "test_role": "exploratory",
            "preregistered": False,
        },
        {
            "test_id": "target_sequence_cluster_unit_metrics",
            "scope": (
                "5 individual cohorts + 2 pools; "
                "BB_OVERLAP_NOT_DETECTED and pool ALL_ORIGINAL"
            ),
            "metric": (
                "sequence-cluster paired bootstrap, cluster macro-averaged "
                "accuracy, deterministic 1 representative/cluster"
            ),
            "test_role": "exploratory",
            "preregistered": False,
        },
        {
            "test_id": "multi_cluster_exclusion_sensitivity_42_pdb",
            "scope": (
                "5 individual cohorts + 2 pools; BB_OVERLAP_NOT_DETECTED "
                "and pool ALL_ORIGINAL; 42 multi-cluster PDBs excluded"
            ),
            "metric": (
                "single-cluster-only N/K, cluster macro and case-weighted "
                "delta with paired-cluster bootstrap 95% CI, delta change "
                "and direction maintenance versus included analysis"
            ),
            "test_role": "exploratory",
            "preregistered": False,
        },
        {
            "test_id": "overlap_flag_and_site_ligand_sensitivity",
            "scope": "ANY_KNOWN_OVERLAP, BB_SENSITIVITY, site/ligand strata",
            "metric": "sensitivity contrasts",
            "test_role": "exploratory",
            "preregistered": False,
        },
    ]
    return {
        "primary": {
            "definition": (
                "Pre-specified sealed BENCHMARK_CARD headline comparisons "
                "on ALL_ORIGINAL raw cases; reported unchanged for sealed "
                "reproduction verification (Discrepancies=0)."
            ),
            "tests": primary_tests,
        },
        "exploratory": {
            "definition": (
                "Post-hoc RR7 overlap-stratified, multiplicity-adjusted, "
                "sensitivity, and target/cluster-unit analyses; not "
                "preregistered, hypothesis-generating only; require "
                "independent-cohort confirmation with preregistered "
                "primary metrics."
            ),
            "tests": exploratory_tests,
        },
    }


def build_stage1_5(
    *,
    worker_commit_sha: str = "",
    write_detail: bool = True,
    write_evidence: bool = False,
    bootstrap_B: int = BOOTSTRAP_B,
) -> dict[str, Any]:
    raw_loaded = load_raw_prediction_sources()
    base_records = raw_loaded["base_records"]
    manifest_verification = _verify_manifest_sources(base_records)
    mapping = load_stage1_4_mapping()
    cohorts = build_all_cohort_records(base_records, mapping)
    mapping_verification = verify_mapping_against_stage1_4_breakdown(
        mapping, cohorts
    )
    if not mapping_verification[
        "all_categories_match_stage1_4_detail"
    ]:
        raise ValueError(
            "Stage 1.4 mapping verification failed: "
            + json.dumps(
                {
                    k: v["categories"]
                    for k, v in mapping_verification["scope"].items()
                },
                sort_keys=True,
            )[:2000]
        )
    # P1-04: cached eval sequence hashes + local MMseqs2 30%-id/80%-span
    # self-clusters (cached local FASTA only; no network/docking/GPU).
    if sha256_file(EVAL_TARGET_FASTA) != EVAL_TARGET_FASTA_SHA256:
        raise ValueError("cached eval target FASTA sha256 mismatch")
    target_sequences = read_fasta_hash_sequences(EVAL_TARGET_FASTA)
    prior_entries, prior_meta = load_prior_metadata_entries()
    pdb_target_hashes = build_eval_pdb_target_hash_map(
        cohorts, target_sequences, prior_entries
    )
    pdb_target_hash_verification = verify_pdb_target_hash_mapping(
        cohorts,
        pdb_target_hashes,
        mapping,
        target_sequences=target_sequences,
        prior_entries_meta=prior_meta,
    )
    sequence_search_meta = ensure_mmseqs2_eval_self_search(
        target_sequences, cache_dir=SEQUENCE_CLUSTER_CACHE_DIR
    )
    sequence_cluster_build = build_eval_sequence_clusters(
        Path(sequence_search_meta["output_path"]), target_sequences
    )
    sequence_to_cluster = sequence_cluster_build["sequence_to_cluster"]
    pdb_cluster_assignments, cluster_assignment_summary = (
        resolve_case_cluster_assignments(
            pdb_target_hashes, sequence_to_cluster
        )
    )
    clustering_summary = {
        **sequence_cluster_build["summary"],
        "search": dict(sequence_search_meta),
        "target_hash_mapping_verification": pdb_target_hash_verification,
        "case_cluster_assignment": cluster_assignment_summary,
        "test_role": "exploratory",
        "stratum_scope_guarantees": dict(STRATUM_SCOPE_GUARANTEES),
    }
    cohort_strata = compute_cohort_strata(cohorts)
    sealed_verification = verify_sealed_headlines(
        cohorts, cohort_strata
    )
    if not sealed_verification["all_match"]:
        raise ValueError(
            "Sealed headline verification failed: "
            + json.dumps(
                sealed_verification["discrepancies"],
                sort_keys=True,
            )[:2000]
        )
    comparisons = compute_comparisons(
        cohorts, cohort_strata, B=bootstrap_B
    )
    multiplicity = compute_bb_overlap_not_detected_multiplicity(comparisons)
    multiplicity_site = compute_site_clean_bidir_multiplicity(comparisons)
    answers = build_answers(
        cohorts,
        cohort_strata,
        comparisons,
        multiplicity=multiplicity,
        site_multiplicity=multiplicity_site,
    )
    multiplicity_families_summary = {
        "families_are_separate_not_combined": True,
        "bb_overlap_not_detected_5_cohort_family": {
            "test_family": multiplicity["test_family"],
            "n_tests": multiplicity["n_tests"],
            "significant_cohort_count_after_bonferroni": multiplicity[
                "significant_cohort_count_after_bonferroni"
            ],
            "significant_cohort_count_after_holm": multiplicity[
                "significant_cohort_count_after_holm"
            ],
            "any_cohort_statistically_superior_after_multiplicity_adjustment": (
                multiplicity[
                    "any_cohort_statistically_superior_after_multiplicity_adjustment"
                ]
            ),
        },
        "site_clean_bidir_5_cohort_family": {
            "test_family": multiplicity_site["test_family"],
            "n_tests": multiplicity_site["n_tests"],
            "significant_cohort_count_after_bonferroni": (
                multiplicity_site[
                    "significant_cohort_count_after_bonferroni"
                ]
            ),
            "significant_cohort_count_after_holm": multiplicity_site[
                "significant_cohort_count_after_holm"
            ],
            "any_cohort_statistically_superior_after_multiplicity_adjustment": (
                multiplicity_site[
                    "any_cohort_statistically_superior_after_multiplicity_adjustment"
                ]
            ),
        },
        "n_cohorts_with_demonstrated_superiority": 0,
        "pooled_and_multiplicity_adjusted_superiority_not_demonstrated": True,
        "unified_superiority_conclusion_ko": (
            UNIFIED_SUPERIORITY_CONCLUSION_KO
        ),
        "unified_superiority_conclusion_en": (
            UNIFIED_SUPERIORITY_CONCLUSION_EN
        ),
    }
    target_cluster_metrics = compute_target_cluster_metrics(
        cohorts,
        cohort_strata,
        pdb_cluster_assignments,
        clustering_summary,
        seed=BOOTSTRAP_SEED,
        B=bootstrap_B,
    )
    # Attach LIT RR7 context to missing raw declaration
    missing_raw = build_missing_raw_declarations(mapping)
    missing_raw["LIT-PCBA"]["local_evidence_found_but_unusable"][
        "stage1_4_rr7_overlap_context"
    ] = mapping_verification["lit_pcba_rr7_context"]
    # Partition assertions (all families) and exact BB denominator sums.
    partition_checks: dict[str, Any] = {}
    all_partition_ok = True
    for key, table in cohort_strata.items():
        family_checks = {}
        for family, p in table["partitions"].items():
            ok = bool(
                p["sum_equals_ALL_ORIGINAL"]
                and p["partition_case_count_sum_correct"]
                and p["unknown_disjoint_from_clean_and_overlap"]
            )
            all_partition_ok = all_partition_ok and ok
            family_checks[family] = {
                "sum_partition_N": p["sum_partition_N"],
                "ALL_ORIGINAL_N": p["ALL_ORIGINAL_N"],
                "sum_equals_ALL_ORIGINAL": p[
                    "sum_equals_ALL_ORIGINAL"
                ],
                "unknown_disjoint_from_clean_and_overlap": p[
                    "unknown_disjoint_from_clean_and_overlap"
                ],
                "ok": ok,
            }
        partition_checks[key] = family_checks
    if not all_partition_ok:
        raise ValueError("partition assertion failed for at least one cohort")
    detail_payload = build_detail_payload(
        cohorts=cohorts,
        cohort_strata=cohort_strata,
        mapping=mapping,
        comparisons=comparisons,
        missing_raw=missing_raw,
        target_sequence_clusters={
            "clustering": clustering_summary,
            "sequence_to_cluster": sequence_to_cluster,
            "cluster_members": sequence_cluster_build["cluster_members"],
            "pdb_cluster_assignments": pdb_cluster_assignments,
        },
        pdb_cluster_assignments=pdb_cluster_assignments,
    )
    detail_path = DETAIL_CACHE_JSON
    detail_written = False
    detail_sha = None
    detail_bytes = None
    if write_detail:
        WORK_ROOT.mkdir(parents=True, exist_ok=True)
        write_json_atomic(detail_path, detail_payload)
        detail_written = True
        detail_sha = sha256_file(detail_path)
        detail_bytes = detail_path.stat().st_size
    # Provenance
    raw_sources = list(raw_loaded["provenance"])
    raw_sources.append(
        {
            "path": str(STAGE14_EVIDENCE_JSON),
            "role": "Stage 1.4 RR7 full 3D evidence (read-only)",
            "used_for_metrics": True,
            "exists": STAGE14_EVIDENCE_JSON.is_file(),
            "bytes": STAGE14_EVIDENCE_JSON.stat().st_size,
            "sha256": sha256_file(STAGE14_EVIDENCE_JSON),
        }
    )
    raw_sources.append(
        {
            "path": str(STAGE14_DETAIL_JSON),
            "role": "Stage 1.4 RR7 full 3D persistent detail cache (read-only)",
            "used_for_metrics": True,
            "exists": STAGE14_DETAIL_JSON.is_file(),
            "bytes": STAGE14_DETAIL_JSON.stat().st_size,
            "sha256": sha256_file(STAGE14_DETAIL_JSON),
        }
    )
    raw_sources.append(
        {
            "path": str(BENCHMARK_CARD),
            "role": "BENCHMARK_CARD.md sealed tables (read-only reference)",
            "used_for_metrics": False,
            "exists": BENCHMARK_CARD.is_file(),
            "bytes": BENCHMARK_CARD.stat().st_size if BENCHMARK_CARD.is_file() else None,
            "sha256": sha256_file(BENCHMARK_CARD) if BENCHMARK_CARD.is_file() else None,
        }
    )
    raw_sources.append(
        {
            "path": str(EVAL_TARGET_FASTA),
            "role": (
                "cached eval target sequence FASTA (sequence hashes only; "
                "read-only input to local MMseqs2 30%-id/80%-span self-search)"
            ),
            "used_for_metrics": True,
            "exists": EVAL_TARGET_FASTA.is_file(),
            "bytes": EVAL_TARGET_FASTA.stat().st_size,
            "sha256": sha256_file(EVAL_TARGET_FASTA),
        }
    )
    raw_sources.append(
        {
            "path": str(PRIOR_METADATA_DIR),
            "role": (
                "cached RCSB prior metadata (PDB -> polymer-entity sequence "
                "hashes only; read-only offline mapping verification)"
            ),
            "used_for_metrics": True,
            "exists": PRIOR_METADATA_DIR.is_dir(),
            "file_count": prior_meta["file_count"],
            "bytes": prior_meta["total_bytes"],
            "tree_sha256": prior_meta["tree_sha256"],
            "sha256": prior_meta["tree_sha256"],
        }
    )
    raw_sources.append(
        {
            "path": str(PRIOR_COHORTS_CACHE),
            "role": (
                "cached prior_cohorts.json (per-cohort sequence hash set "
                "verification only; read-only)"
            ),
            "used_for_metrics": True,
            "exists": PRIOR_COHORTS_CACHE.is_file(),
            "bytes": PRIOR_COHORTS_CACHE.stat().st_size,
            "sha256": sha256_file(PRIOR_COHORTS_CACHE),
        }
    )
    hard_boundaries = {
        "new_docking_runs": 0,
        "new_smina_runs": 0,
        "gpu_jobs_executed": 0,
        "torch_imported": False,
        "zero_torch_runtime": True,
        "training_runs_executed": 0,
        "retraining_runs_executed": 0,
        "sealed_r5_vault_reads": 0,
        "sealed_r5_eval_runs": 0,
        "sealed_r5_docking_runs": 0,
        "sealed_r5_scoring_runs": 0,
        "network_calls": 0,
        "new_downloads": 0,
        "locked_v1_exists": Path(
            "/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1"
        ).exists(),
        "version": VERSION,
        "G4_status": "BLOCKED",
        "G6_status": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
        "raw_data_committed": False,
        "existing_repo_files_edited": False,
        "local_mmseqs2_cached_eval_sequence_self_search": True,
        "local_mmseqs2_threads_cap": SEQUENCE_CLUSTER_THREADS,
        "local_mmseqs2_network_calls": 0,
        "cpu_threads": (
            "pure Python single-thread except one local cached-eval-sequence "
            "MMseqs2 self-search capped at 4 threads (<=5 thread cap)"
        ),
        "ram_cap": "<=~6 GiB",
        "large_intermediates_root": str(WORK_ROOT),
    }
    evidence = {
        "schema": SCHEMA_ID,
        "stage": STAGE,
        "worker": WORKER,
        "branch": BRANCH,
        "base_commit": BASE_COMMIT,
        "worker_commit_sha": worker_commit_sha,
        "version": VERSION,
        "generated_at_utc": now_utc(),
        "claim_flags": dict(CLAIM_FLAGS),
        **CLAIM_FLAGS,
        "hard_boundaries_zero_runs": hard_boundaries,
        "raw_prediction_sources_provenance": raw_sources,
        "manifest_verification": manifest_verification,
        "stratum_scope_guarantees": dict(STRATUM_SCOPE_GUARANTEES),
        "stratum_name_aliases": {
            "official_stratum_name": BB_OVERLAP_NOT_DETECTED,
            "korean": BB_OVERLAP_NOT_DETECTED_KOR,
            "legacy_json_alias": BB_CLEAN_LEGACY_ALIAS,
        },
        "test_role_metadata": build_test_role_metadata(),
        "multiplicity_adjustments": multiplicity,
        "multiplicity_adjustments_site_clean_bidir": multiplicity_site,
        "multiplicity_families_summary": multiplicity_families_summary,
        "target_cluster_metrics": target_cluster_metrics,
        "methods": {
            "cohort_and_pool_composition": {
                "DRUG_LIKE_SEALED_398": POOL_SPECS[
                    "DRUG_LIKE_SEALED_398"
                ]["composition"],
                "DRUG_LIKE_4COHORT_425": POOL_SPECS[
                    "DRUG_LIKE_4COHORT_425"
                ]["composition"],
                "ALL4_SEALED_485": POOL_SPECS[
                    "ALL4_SEALED_485"
                ]["composition"],
                "never_mislabel_398_as_425_or_vice_versa": True,
            },
            "strata": {
                "ALL_ORIGINAL": (
                    "all raw cases in the cohort/pool (ITT; must match sealed "
                    "headline counts exactly)"
                ),
                "BB_partition": (
                    "Mutually exclusive per case/PDB with UNKNOWN_SEPARATE "
                    "highest priority: UNKNOWN_SEPARATE = has_unknown_pair; "
                    "BB_OVERLAP = not unknown and has_bb_overlap; "
                    "BB_OVERLAP_NOT_DETECTED (결합 체인 중복 미검출군) = not "
                    "unknown and not has_bb_overlap (includes non-BB-only "
                    "overlaps; separate non_bb_only flag and "
                    "ANY_KNOWN_OVERLAP sensitivity reported). Scope "
                    "guarantee is RR7 B-B span overlap not detected only; "
                    "protein-family, binding-site, chemical-scaffold and "
                    "model-selection independence are NOT proven "
                    "(stratum_scope_guarantees). Assert BB_OVERLAP + "
                    "BB_OVERLAP_NOT_DETECTED + UNKNOWN_SEPARATE == "
                    "ALL_ORIGINAL. Legacy JSON key BB_CLEAN is retained as "
                    "an identical-data alias (legacy_alias='BB_CLEAN') for "
                    "backward compatibility only."
                ),
                "SITE_maxdir": (
                    "UNKNOWN_SEPARATE highest priority; SITE_GE_040_MAXDIR = "
                    "not unknown and any B-B pair for PDB with "
                    "max(query_to_target,target_to_query) gapped contact "
                    "identity >=0.40 (517-pair cohort-scoped pool); SITE_CLEAN_MAXDIR = "
                    "not unknown and not >=0.40."
                ),
                "SITE_bidir": (
                    "UNKNOWN_SEPARATE highest priority; SITE_GE_040_BIDIR = "
                    "not unknown and any B-B pair for PDB with "
                    "min(query_to_target,target_to_query) >=0.40 "
                    "(459-pair cohort-scoped pool); SITE_CLEAN_BIDIR = not unknown and "
                    "not >=0.40."
                ),
                "LIGAND": (
                    "UNKNOWN_SEPARATE highest priority; LIGAND_SIMILAR = "
                    "not unknown and any B-B pair for PDB with exact "
                    "InChIKey OR ECFP4 Tanimoto >=0.85 (18-pair cohort-scoped pool; "
                    "self-cohort train-train/eval-eval pairs excluded); LIGAND_CLEAN = not "
                    "unknown and not similar."
                ),
            "ANY_KNOWN_OVERLAP_sensitivity": (
                "ANY_KNOWN_OVERLAP = not unknown and any known span pair "
                "(B-B or non-BB known); ANY_KNOWN_CLEAN = not unknown "
                "and no known span pair; UNKNOWN_SEPARATE highest."
            ),
            "BB_SENSITIVITY": (
                "Sensitivity partition (not primary): "
                "BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE = has_bb_overlap "
                "regardless of unknown (moves the 5 eval PDBs with BOTH "
                "B-B and unknown-side pairs into overlap); "
                "UNKNOWN_SEPARATE_NOT_BB = unknown and no B-B pair; "
                "NON_BB_ONLY_OVERLAP_KNOWN = not unknown, not B-B, but has "
                "known non-BB span overlap (2 eval PDBs: 7n4n, 6b73); "
                "TRULY_CLEAN_KNOWN = not unknown and no known span overlap "
                "(609 of 815 eval PDBs). Primary strata keep "
                "UNKNOWN_SEPARATE highest priority."
            ),
            "eval_815_crosscheck": (
                "All 815 unique RR7 eval PDBs (CASF-2016 285 + PB-120 120 + "
                "PB-Unseen-100 100 + Sealed-R3 180 + Sealed-R4-Drug 120 + "
                "LIT-PCBA 10; CASF-85 subset of CASF-2016) cross-checked "
                "from Stage 1.4 detail observations + unknown target "
                "mapping: 13 UNKNOWN_SEPARATE + 191 BB_OVERLAP + 611 "
                "BB_OVERLAP_NOT_DETECTED = 815; 611 = 2 non-BB-only + 609 "
                "no-known-overlap; "
                "5 PDBs (6ysp, 7cl8, 7kb1, 7nlv, 9jkz) have both B-B and "
                "unknown-side pairs."
            ),
                "case_flag_mapping": (
                    "Eval PDB -> target sequence hashes via Stage 1.4 detail "
                    "observations (sequence_sha256->pdb_id) plus Stage 1.4 "
                    "evidence unknown eval target mapping (1a30), then all "
                    "span_597_analysis_detail.pair_rows whose "
                    "target_seq_sha256 belongs to that PDB; case flags union "
                    "across all target sequence hashes/chains of the PDB; "
                    "UNKNOWN_SEPARATE if any pair has either role unknown."
                ),
                "verification": (
                    "Flags compared set-for-set against Stage 1.4 "
                    "per_cohort_breakdown_full categories a/b/c/d for "
                    "CASF-85, PB-120, PB-Unseen-100, Sealed-R3, "
                    "Sealed-R4-Drug and LIT-PCBA."
                ),
            },
            "statistics": {
                "top1_metric": (
                    "pb_valid_and_le2 = PoseBusters chemical validity AND "
                    "top1_rmsd <= 2.0 A (ITT denominator; N raw cases)"
                ),
                "top1_rmsd_definition": TOP1_RMSD_DEFINITION,
                "wilson_95ci": (
                    "Wilson score interval with z="
                    f"{WILSON_Z} (NormalDist().inv_cdf(0.975)); reported "
                    "in percentage points [lo_pct, hi_pct]; n=0 -> "
                    "[None, None]."
                ),
                "mcnemar": (
                    "Exact two-sided McNemar/binomial test on discordant "
                    "pairs (b=Betelgeuze-only win, c=smina-only win): "
                    "p=min(1, 2*sum_{i=0}^{min(b,c)} C(b+c,i)/2^(b+c)); "
                    "b+c=0 -> 1.0."
                ),
                "fisher": (
                    "Exact two-sided Fisher test (sum of hypergeometric "
                    "probabilities <= observed) on 2x2 success/failure "
                    "counts; reported for BB_OVERLAP vs "
                    "BB_OVERLAP_NOT_DETECTED and "
                    "SITE_GE_040_BIDIR vs SITE_CLEAN_BIDIR within each "
                    "engine; unpaired Fisher also reported for clean "
                    "stratum Betelgeuze vs smina alongside paired McNemar."
                ),
                "multiplicity_adjustments": (
                    "Two distinct exploratory 5-cohort Betelgeuze vs smina "
                    "exact McNemar families (m=5 each) are computed "
                    "separately in pure Python: (1) BB_OVERLAP_NOT_DETECTED "
                    "and (2) SITE_CLEAN_BIDIR. Bonferroni (min(1,p_i*m)) "
                    "and Holm-Bonferroni step-down adjusted p-values are "
                    "reported for each family at alpha=0.05; the BB and "
                    "SITE strata are kept as separate exploratory test "
                    "families and are not combined into a superiority "
                    "claim. Both families are exploratory/post-hoc; sealed "
                    "ALL_ORIGINAL headline comparisons remain primary and "
                    "unadjusted in the test-role metadata."
                ),
                "target_cluster_unit_metrics": (
                    "Cached eval target sequence hashes "
                    "(Stage 1.4 target.fasta; 632 sequences) are clustered "
                    "by local pinned MMseqs2 15-6f452 easy-search self-search "
                    "(threads=4, query==target, no network) as connected "
                    "components under canonical is_full_chain_hit "
                    "(fident>=0.30 AND span-based query coverage>=0.80 AND "
                    "target coverage>=0.80). Cases are assigned to the "
                    "cluster of their lexicographically first cached eval "
                    "target hash (outcome-blind; multi-cluster PDBs listed). "
                    "Reported: (a) sequence-cluster paired bootstrap "
                    "(seed=20261226, B=10000) for delta_pp, (b) equal-weight "
                    "cluster macro-averaged success rates/delta_pp, (c) one "
                    "deterministic representative PDB per cluster "
                    "(lexicographically first PDB ID) with success rates, "
                    "delta_pp, and exact McNemar p-value. (d) "
                    "multi_cluster_exclusion_sensitivity excludes the 42 "
                    "multi-cluster PDBs (of 605 mapped cases) and recomputes "
                    "single-cluster-only N, K, cluster macro delta/95% CI "
                    "and case-weighted delta/95% CI (seed=20261226, "
                    "B=10000), delta change and direction maintenance. "
                    "SHA-256 lexicographic-first cluster selection is "
                    "outcome-blind but does not guarantee biological "
                    "binding-chain representativeness; Sealed-R5 Protocol "
                    "v2 preregistration should fix a binding-chain-anchored "
                    "cluster attribution rule. These are exploratory "
                    "target-correlation-aware sensitivity metrics, not "
                    "proof of independent targets."
                ),
                "difference_in_differences": (
                    "DiD = (Betelgeuze - smina rate)_OVERLAP - "
                    "(Betelgeuze - smina rate)_CLEAN in percentage points; "
                    "paired cases; bootstrap resamples paired cases within "
                    "each stratum independently with replacement, B=10000, "
                    f"seed={BOOTSTRAP_SEED}, percentile 95% CI, "
                    "deterministic pure Python."
                ),
                "missing_data_policy": (
                    "Fail-closed: missing/non-finite fields yield None plus "
                    "explicit missing counts; no imputation; best_pol_le_2A "
                    "absent in R4 raw rows and smina rows reported as "
                    "None with missing_count=N."
                ),
                "pb_chem_valid_note": (
                    "pb_chem_valid from raw fields (R3.5 config / smina "
                    "row); reported if present; missing count explicit."
                ),
                "best_pol_le_2A_note": (
                    "best_polished_rmsd_valid <= 2.0 A is top-level R3.5 "
                    "raw field representing the best polished pose oracle; "
                    "it matches BENCHMARK_CARD Best-Pol <=2A counts where "
                    "present (CASF-85 70, PB-120 106, PB-Unseen 76, "
                    "Sealed-R3 136, Drug-like 334, All4 388) and is NOT the "
                    "top-1 headline success metric."
                ),
            },
            "raw_sources_used": [
                "step4_r35/r35_mc_b0_{casf85,posebusters120,pb_unseen,sealed_r3}.json config R3.5-MC-B0",
                "step4_r3/step4_r3_{casf85,posebusters120,pb_unseen,sealed_r3}_smina.json",
                "step4_r4_gate/gate1c_bg_eval.json config R3.5-MC-B0 + gate1c_smina_eval.json",
                "Stage 1.4 RR7 detail cache + evidence (mapping/verification)",
                "Stage 1.4 cached eval target.fasta + rcsb_full_prior metadata + prior_cohorts.json (hash mapping verification)",
                "Local pinned MMseqs2 15-6f452 self-search on cached eval sequences only (4 threads; no network)",
                "BENCHMARK_CARD.md sealed tables (verification only)",
            ],
        },
        "stage1_4_rr7_mapping_verification": {
            **mapping_verification,
            **mapping["verification"],
            "partition_assertions_all_passed": all_partition_ok,
            "partition_checks": partition_checks,
            "unknown_pair_note": (
                "Stage 1.4 counts verified (cohort-scoped): 570 B-B pairs, 517 max-dir "
                ">=0.40, 459 strict-bidir >=0.40, 18 ligand same/similar, "
                "15 unknown-side pairs, 17 failed/unclassified PDBs; eval "
                "cohort PDBs with >=1 unknown-side pair = "
                f"{len(mapping_verification['eval_cohort_pdbs_with_unknown_pair'])}."
            ),
        },
        "sealed_headline_verification": sealed_verification,
        "cohorts": cohort_strata,
        "cohort_metadata": {
            key: {
                "label": cohort["label"],
                "kind": cohort["kind"],
                "composition": cohort["composition"],
                "notes": cohort["notes"],
                "N": cohort["N"],
            }
            for key, cohort in cohorts.items()
        },
        "leakage_inflation_and_generalization": {
            "per_cohort_comparisons": comparisons,
            "overlap_flag_sensitivity": {
                key: comparisons[key]["OVERLAP_FLAG_SENSITIVITY"]
                for key in cohorts
            },
            "answers": answers,
        },
        "missing_raw_predictions": missing_raw,
        "cohort_coverage": {
            "available_raw_prediction_cohorts": [
                "CASF-85",
                "PB-120",
                "PB-Unseen-100",
                "Sealed-R3",
                "Sealed-R3-SourceA",
                "Sealed-R3-SourceB",
                "Sealed-R3-SourceC",
                "Sealed-R3-SourceAB",
                "Sealed-R4-Drug",
            ],
            "available_pooled_sets": list(POOL_SPECS),
            "missing_raw_cohorts": {
                "CASF-2016-285": "RAW_PREDICTIONS_MISSING",
                "LIT-PCBA": "RAW_PREDICTIONS_MISSING",
            },
            "missing_raw_metrics": {
                "CASF-2016-285": None,
                "LIT-PCBA": None,
            },
            "missing_raw_per_stratum_metrics": {
                "CASF-2016-285": None,
                "LIT-PCBA": None,
            },
        },
        "detail_cache": {
            "path": str(detail_path),
            "written": detail_written,
            "sha256": detail_sha,
            "bytes": detail_bytes,
            "no_raw_coordinates_or_raw_protein_sequences": True,
        },
        "limitations_and_unknowns": [
            "CASF-2016 (N=285) raw per-case R3.5/smina predictions are not present locally: RAW_PREDICTIONS_MISSING with exact searched paths; the local N=25 CASF-2016 baseline is a reduced e4/p8 diagnostic and is not sealed-e16/p32 comparable, so it is not used or extrapolated.",
            "LIT-PCBA raw per-target/per-ligand score rows are not committed locally: RAW_PREDICTIONS_MISSING; only ESR1_ant N=4,980 aggregate metrics and bounded 5-target aggregate VS report exist; cannot stratify with/without the two B-B-overlapping targets (1fap, 4jpg) without fabricating rows.",
            "Stage 1.4 RR7 unknown-side pairs (15 pairs; 17 failed/unclassified PDBs; 13 of 815 unique eval PDBs have an unknown-side pair) are kept in UNKNOWN_SEPARATE with highest priority in every family and never merged into clean or overlap strata. Five eval PDBs (6ysp, 7cl8, 7kb1, 7nlv, 9jkz) have both a B-B pair and an unknown-side pair; they stay in UNKNOWN_SEPARATE in primary strata and are tested separately in BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE sensitivity (196 overlap incl. unknown co-occurrence vs 191 primary BB_OVERLAP).",
            "BB_OVERLAP_NOT_DETECTED (결합 체인 중복 미검출군; legacy JSON alias key retained for backward compatibility in JSON only) includes non-BB-only overlaps (2 eval PDBs: 7n4n PB-120 and 6b73 LIT-PCBA; B-A/A-B/A-A known span pairs), leaving 609 with no known RR7 span overlap (not proven globally independent); exact non_bb_only counts/IDs, NON_BB_ONLY_OVERLAP_KNOWN and ANY_KNOWN_OVERLAP sensitivity are reported separately. This label certifies only that RR7 B-B span overlap was not detected; full protein-family, binding-site, chemical-scaffold and model-selection independence are NOT proven (stratum_scope_guarantees all four false).",
            (
                f"LIGAND_SIMILAR has a {mapping['verification']['ligand_similar_pair_pool_count']}-pair/"
                f"{mapping['verification']['ligand_similar_pdb_pool_count']}-PDB pre-priority cohort-scoped pool "
                "(train-train/eval-eval self-comparisons excluded); any PDB with an unknown-side pair remains in "
                "UNKNOWN_SEPARATE under the highest-priority rule."
            ),
            "best_pol_le_2A is absent for Sealed-R4-Drug raw rows and for all smina rows; fail-closed None + missing_count is reported and no imputation is performed.",
            "Bootstrap CIs are paired-case stratified percentiles (seed=20261226, B=10000); they quantify within-cohort/pool sampling variability only; smina is a negative-control baseline not trained on R3.5-train-4269, but target-difficulty confounding is addressed by the DiD rather than assumed absent.",
            "Pooled (DRUG_LIKE_SEALED_398 N=398, ALL4_SEALED_485 N=485) and multiplicity-corrected criteria: statistical superiority of Betelgeuze over smina is not demonstrated in any cohort (0 cohorts). Sealed-R4-Drug BB_OVERLAP_NOT_DETECTED (N=77, K=36 clusters) shows +12.99pp nominal exact McNemar p=0.0213, but BB 5-cohort family Bonferroni=0.10635 and Holm=0.10635 (>0.05), so significance is not maintained; cluster macro +9.10pp 95% CI [-4.86, +23.06]pp and 1-representative-per-cluster p=0.6875 confirm a non-significant exploratory signal. SITE_CLEAN_BIDIR (+12.20pp, nominal p=0.0213) is a distinct exploratory family from the BB 5-cohort test set and its separate SITE 5-cohort Bonferroni/Holm adjusted p-values are also 0.10635 (>0.05); the two strata are not combined into a claim.",
            "Target/sequence-cluster metrics are exploratory sensitivity analyses: sequence clusters are MMseqs2 30%-id/80%-span connected components of cached eval target sequences (not biological family or proven independent-target labels); 42 multi-chain PDBs span multiple clusters and are assigned deterministically to the cluster of their lexicographically first cached eval target hash (outcome-blind); one deterministic lexicographic-first representative PDB per cluster is selected for (c). Multi-cluster exclusion sensitivity removes the 42 multi-cluster PDBs and recomputes single-cluster-only metrics; SHA-256 lexicographic cluster selection is outcome-blind but does not guarantee biological binding-chain representativeness, so Sealed-R5 Protocol v2 should pre-register a binding-chain-anchored cluster attribution rule. Cluster-unit CIs, macro/representative metrics and exclusion sensitivity do not replace the case-level primary analysis.",
            "No new docking, GPU, training, Sealed-R5 vault/eval, network or docking/inference runs occurred; one local CPU MMseqs2 15-6f452 self-search over cached eval sequences only (4 threads, no network) was used for target sequence clustering; all claim flags remain false; G4/G6 remain BLOCKED; STAGE2_TRAINING_AUTHORIZED=false.",
        ],
    }
    if write_evidence:
        raw_json = json.dumps(evidence, indent=2, sort_keys=True) + "\n"
        if len(raw_json.encode("utf-8")) >= 2 * 1024 * 1024:
            _compact_evidence_for_size(evidence)
            raw_json = json.dumps(
                evidence, indent=2, sort_keys=True
            ) + "\n"
        if len(raw_json.encode("utf-8")) >= 2 * 1024 * 1024:
            raise ValueError(
                f"evidence JSON too large: {len(raw_json.encode('utf-8'))}"
            )
        EVIDENCE_JSON.write_text(raw_json, encoding="utf-8")
        md = render_md(evidence)
        if len(md.encode("utf-8")) >= 2 * 1024 * 1024:
            raise ValueError("evidence MD too large")
        EVIDENCE_MD.write_text(md, encoding="utf-8")
    return evidence


def _fmt_k_pct_ci(
    k: int,
    pct: float | None,
    ci: Sequence[float | None] | None,
) -> str:
    if pct is None:
        return f"{k} (NA)"
    ci_s = (
        f"[{ci[0]:.2f},{ci[1]:.2f}]"
        if ci and ci[0] is not None and ci[1] is not None
        else "[NA]"
    )
    return f"{k} ({pct:.2f}%; {ci_s})"


def _fmt_rmsd(med: float | None, mn: float | None) -> str:
    if med is None or mn is None:
        return "NA"
    return f"{med:.4f}/{mn:.4f}"


def render_md(evidence: Mapping[str, Any]) -> str:
    lines: list[str] = []
    lines.extend(
        [
            "# Step 11 Stage 1.5 W2 — Overlap-Stratified R3.5 vs smina Re-Aggregation",
            "",
            f"- **Schema:** `{evidence['schema']}`",
            f"- **Stage:** `{evidence['stage']}`; branch `{evidence['branch']}`",
            f"- **Base commit:** `{evidence['base_commit']}`; worker code SHA: `{evidence['worker_commit_sha']}`",
            f"- **Version:** `{evidence['version']}`; worker `{evidence['worker']}`",
            f"- **Claim flags:** all five strictly false `{evidence['claim_flags']}`",
            "- **Hard boundaries:** zero new docking/smina/GPU/training/retraining/Sealed-R5 vault/eval/network; "
            f"locked_v1 exists=`{evidence['hard_boundaries_zero_runs']['locked_v1_exists']}`; "
            f"G4/G6=`{evidence['hard_boundaries_zero_runs']['G4_status']}/{evidence['hard_boundaries_zero_runs']['G6_status']}`; "
            f"STAGE2_TRAINING_AUTHORIZED=`{evidence['hard_boundaries_zero_runs']['STAGE2_TRAINING_AUTHORIZED']}`",
            f"- **Stratum scope guarantees:** `{json.dumps(evidence['stratum_scope_guarantees'], sort_keys=True)}` "
            f"(official BB clean stratum name: `{BB_OVERLAP_NOT_DETECTED}` = `{BB_OVERLAP_NOT_DETECTED_KOR}`; legacy JSON key alias retained)",
            f"- **Test roles:** primary `{len(evidence['test_role_metadata']['primary']['tests'])}` sealed ALL_ORIGINAL headline tests; "
            f"exploratory `{len(evidence['test_role_metadata']['exploratory']['tests'])}` post-hoc stratified/multiplicity/cluster test families",
            "",
            "## 1. Coverage, raw provenance, and missing-raw declarations",
            "",
            "Available raw per-case cohorts: CASF-85, PB-120, PB-Unseen-100, Sealed-R3 (A/B/C source splits), Sealed-R4-Drug; pooled sets: "
            "`DRUG_LIKE_SEALED_398`, `DRUG_LIKE_4COHORT_425`, `ALL4_SEALED_485`.",
            "",
            f"- `DRUG_LIKE_SEALED_398`: {evidence['methods']['cohort_and_pool_composition']['DRUG_LIKE_SEALED_398']}",
            f"- `DRUG_LIKE_4COHORT_425`: {evidence['methods']['cohort_and_pool_composition']['DRUG_LIKE_4COHORT_425']}",
            f"- `ALL4_SEALED_485`: {evidence['methods']['cohort_and_pool_composition']['ALL4_SEALED_485']}",
            "",
            "### Missing-raw declarations (fail-closed; no fabrication/interpolation/new docking)",
            "",
        ]
    )
    for label, item in evidence["missing_raw_predictions"].items():
        lines.append(
            f"- **{label}: `{item['status']}`** — required: {item['required']}"
        )
        if item.get("git_history_search"):
            lines.append(
                f"  - Git history search: {item['git_history_search']}"
            )
        if item.get("local_evidence_found_but_unusable"):
            for k, v in item["local_evidence_found_but_unusable"].items():
                if isinstance(v, dict):
                    lines.append(
                        f"  - local evidence found but unusable: `{k}` "
                        f"{json.dumps({kk: vv for kk, vv in v.items() if kk not in {'sha256'}}, sort_keys=True)[:600]}"
                    )
                else:
                    lines.append(f"  - {k}: {v}")
        lines.append("  - searched paths:")
        for p in item["searched_paths"]:
            lines.append(
                f"    - `{p['path']}` exists=`{p['exists']}` — {p['search_note']}"
            )
    lines.extend(
        [
            "",
            "## 2. Stage 1.4 RR7 mapping verification",
            "",
        ]
    )
    vr = evidence["stage1_4_rr7_mapping_verification"]
    counts = vr["counts"]
    lines.extend(
        [
            f"- Verified exact counts: span pairs `{counts['span_pairs_total']}`, B-B pairs `{counts['binding_binding_pairs']}`, "
            f"max-dir >=0.40 `{counts['maxdir_ge_040_pairs']}`, strict-bidir >=0.40 `{counts['bidir_ge_040_pairs']}`, "
            f"ligand same/similar `{counts['ligand_similar_pairs']}`, unknown-side pairs `{counts['unknown_side_pairs']}`, "
            f"failed/unclassified PDBs `{counts['failed_or_unclassified_pdbs']}`.",
            f"- Ligand-similar pool: {counts['ligand_similar_pairs']} cohort-scoped pairs / {vr['ligand_similar_pair_pool_count']} pair rows; "
            f"{vr['ligand_similar_pdb_pool_count']} PDBs pre-UNKNOWN priority; "
            f"Stage 1.4 detail mapping match all categories=`{vr['all_categories_match_stage1_4_detail']}`; "
            f"eval-cohort PDBs with unknown pair=`{vr['eval_cohort_pdb_unknown_pair_count']}` "
            f"`{vr['eval_cohort_pdbs_with_unknown_pair']}`.",
            f"- Partition assertions all cohorts/families passed: `{vr['partition_assertions_all_passed']}`.",
            f"- 815 unique eval PDB cross-check: `{json.dumps({k: v for k, v in vr['eval_815_partition_crosscheck'].items() if k in {'total_unique_eval_pdbs', 'unknown_separate_count', 'bb_overlap_count', 'bb_overlap_not_detected_count', 'non_bb_only_overlap_in_bb_clean_count', 'truly_clean_no_known_overlap_count', 'bb_overlap_and_unknown_cooccurrence_count', 'bb_overlap_and_unknown_cooccurrence_pdb_ids', 'non_bb_only_overlap_in_bb_clean_pdb_ids', 'matches_coordinator_target', 'stratum_scope_guarantees'}}, sort_keys=True)}`",
            f"- LIT-PCBA RR7 overlap context: {json.dumps(vr['lit_pcba_rr7_context'], sort_keys=True)[:1200]}",
            "",
            "## 3. Sealed headline verification (`ALL_ORIGINAL`)",
            "",
            "| Cohort/pool | N obs/exp | BG k obs/exp | smina k obs/exp | BG PB-Valid obs/exp | Best-Pol obs/exp | McNemar p obs/exp | Match |",
            "|---|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    obs_all = evidence["sealed_headline_verification"]["observed_all_original"]
    exp_all = evidence["sealed_headline_verification"]["expected"]
    for key in exp_all:
        obs = obs_all.get(key, {})
        exp = exp_all[key]
        lines.append(
            f"| {key} | {obs.get('N')}/{exp.get('N')} | "
            f"{obs.get('betelgeuze_top1_k')}/{exp.get('betelgeuze_top1_k')} | "
            f"{obs.get('smina_top1_k')}/{exp.get('smina_top1_k')} | "
            f"{obs.get('betelgeuze_pb_chem_valid_k')}/{exp.get('betelgeuze_pb_chem_valid_k')} | "
            f"{obs.get('betelgeuze_best_pol_le_2A_k')}/{exp.get('betelgeuze_best_pol_le_2A_k')} | "
            f"{obs.get('mcnemar_exact_two_sided_p')}/{exp.get('mcnemar_sealed_string')} | "
            f"{'PASS' if all(c['match'] for c in evidence['sealed_headline_verification']['checks'] if c['cohort'] == key) else 'FAIL'} |"
        )
    lines.extend(
        [
            "",
            f"- Sealed headline verification all_match=`{evidence['sealed_headline_verification']['all_match']}`; "
            f"discrepancies=`{evidence['sealed_headline_verification']['discrepancies']}`.",
            "",
            "## 4. Per-cohort/pool × stratum results",
            "",
            "Column definitions: BG = Betelgeuze R3.5-MC-B0; sm = smina; k (%) [Wilson 95% CI in % points]; "
            "Δpp = BG - smina; b/c = BG-only wins / smina-only wins; McNemar p exact two-sided; "
            "RMSD median/mean in Å from top1_rmsd; Best-Pol = BG best_polished_rmsd_valid <=2.0 count; "
            "PB-Valid = BG/sm pb_chem_valid counts. Missing fields are NA + explicit missing_count in JSON.",
            "",
            "| Cohort/pool | Stratum | N | BG k (%) [CI] | sm k (%) [CI] | Δpp | b/c | McNemar p | BG RMSD med/mean | sm RMSD med/mean | Best-Pol BG | PB-Valid BG/sm |",
            "|---|---|---:|---|---|---:|---|---:|---|---|---:|---|",
        ]
    )
    stratum_lookup = [
        ("ALL_ORIGINAL", "BB"),
        ("BB_OVERLAP", "BB"),
        (BB_OVERLAP_NOT_DETECTED, "BB"),
        ("UNKNOWN_SEPARATE", "BB"),
        ("SITE_GE_040_MAXDIR", "SITE_MAXDIR"),
        ("SITE_CLEAN_MAXDIR", "SITE_MAXDIR"),
        ("SITE_GE_040_BIDIR", "SITE_BIDIR"),
        ("SITE_CLEAN_BIDIR", "SITE_BIDIR"),
        ("LIGAND_SIMILAR", "LIGAND"),
        ("LIGAND_CLEAN", "LIGAND"),
        ("ANY_KNOWN_OVERLAP", "ANY_KNOWN"),
        ("ANY_KNOWN_CLEAN", "ANY_KNOWN"),
        (
            "BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE",
            "BB_SENSITIVITY",
        ),
        ("UNKNOWN_SEPARATE_NOT_BB", "BB_SENSITIVITY"),
        ("NON_BB_ONLY_OVERLAP_KNOWN", "BB_SENSITIVITY"),
        ("TRULY_CLEAN_KNOWN", "BB_SENSITIVITY"),
    ]
    for key, table in evidence["cohorts"].items():
        for stratum, fam in stratum_lookup:
            st = table["strata"][fam][stratum]
            bg_ci = st["betelgeuze_wilson_95ci"]
            sm_ci = st["smina_wilson_95ci"]
            bg_str = _fmt_k_pct_ci(
                st["betelgeuze_top1_k"],
                st["betelgeuze_top1_pct"],
                bg_ci,
            )
            sm_str = _fmt_k_pct_ci(
                st["smina_top1_k"],
                st["smina_top1_pct"],
                sm_ci,
            )
            lines.append(
                f"| {key} | {stratum} | {st['N']} | {bg_str} | {sm_str} | "
                f"{st['delta_top1_pp']} | {st['betelgeuze_only_win']}/{st['smina_only_win']} | "
                f"{st['mcnemar_exact_two_sided_p']} | "
                f"{_fmt_rmsd(st['betelgeuze_median_rmsd'], st['betelgeuze_mean_rmsd'])} | "
                f"{_fmt_rmsd(st['smina_median_rmsd'], st['smina_mean_rmsd'])} | "
                f"{st['best_pol_le_2A']['betelgeuze']['k']} | "
                f"{st['pb_chem_valid']['betelgeuze']['k']}/{st['pb_chem_valid']['smina']['k']} |"
            )
    lines.extend(
        [
            "",
            "## 5. Leakage inflation & generalization tests",
            "",
            "DiD = (BG - smina)_OVERLAP - (BG - smina)_BB_OVERLAP_NOT_DETECTED in percentage points; paired-case stratified bootstrap 95% CI "
            f"(seed={BOOTSTRAP_SEED}, B={BOOTSTRAP_B}, percentile). UNKNOWN_SEPARATE excluded from clean/overlap and reported separately.",
            "",
            "| Cohort/pool | Family | BG overlap-clean Δpp | BG Fisher p | smina overlap-clean Δpp | smina Fisher p | DiD pp [95% CI] | non-BB-only cases |",
            "|---|---|---:|---:|---:|---:|---|---:|",
        ]
    )
    for key, comp in evidence["leakage_inflation_and_generalization"][
        "per_cohort_comparisons"
    ].items():
        for fam in ("BB", "SITE_BIDIR", "SITE_MAXDIR"):
            c = comp[fam]
            bg = c["betelgeuze_overlap_vs_clean"]
            sm = c["smina_overlap_vs_clean"]
            did = c["difference_in_differences"]
            did_str = (
                f"{did['point_pp']} [{did['bootstrap_95ci_pp'][0]}, {did['bootstrap_95ci_pp'][1]}]"
                if did
                else "NA"
            )
            nonbb = (
                comp["OVERLAP_FLAG_SENSITIVITY"][
                    "non_bb_only_CLEAN_cases_count"
                ]
                if fam == "BB"
                else ""
            )
            lines.append(
                f"| {key} | {fam} | {bg['delta_pp_overlap_minus_clean']} | "
                f"{bg['fisher_exact_two_sided_p']} | "
                f"{sm['delta_pp_overlap_minus_clean']} | "
                f"{sm['fisher_exact_two_sided_p']} | {did_str} | {nonbb} |"
            )
    lines.extend(
        [
            "",
            "## 6. BB_OVERLAP_NOT_DETECTED (결합 체인 중복 미검출군) and SITE_CLEAN_BIDIR generalization vs smina (question b)",
            "",
            "| Cohort/pool | Clean stratum | N | BG k (%) [CI] | sm k (%) [CI] | Δpp | b/c | McNemar p | Fisher p | Significant (p<0.05, Δ>0) |",
            "|---|---|---:|---|---|---:|---|---:|---:|---|",
        ]
    )
    ans_b = evidence["leakage_inflation_and_generalization"]["answers"][
        "question_b_clean_generalization_vs_smina"
    ]
    for key, row in ans_b["per_cohort"].items():
        for fam in (BB_OVERLAP_NOT_DETECTED, "SITE_CLEAN_BIDIR"):
            c = row[fam]
            lines.append(
                f"| {key} | {fam} | {c['N']} | "
                f"{_fmt_k_pct_ci(c['betelgeuze_top1_k'], c['betelgeuze_top1_pct'], c['betelgeuze_wilson_95ci'])} | "
                f"{_fmt_k_pct_ci(c['smina_top1_k'], c['smina_top1_pct'], c['smina_wilson_95ci'])} | "
                f"{c['delta_top1_pp']} | {c['betelgeuze_only_win']}/{c['smina_only_win']} | "
                f"{c['mcnemar_exact_two_sided_p']} | "
                f"{c['fisher_exact_two_sided_bg_vs_smina_p']} | "
                f"{c['significant_positive_at_0_05_mcnemar']} |"
            )
    mm = evidence["multiplicity_adjustments"]
    mm_site = evidence["multiplicity_adjustments_site_clean_bidir"]
    lines.extend(
        [
            "",
            "### 6.1 Multiplicity adjustments — 5-cohort BB_OVERLAP_NOT_DETECTED exact McNemar family",
            "",
            f"Exploratory post-hoc family: m={mm['n_tests']}, alpha={mm['alpha']}, test_role=`{mm['test_role']}`, "
            "Bonferroni and Holm-Bonferroni adjusted p-values computed in pure Python from discordant b/c counts.",
            "",
            "| Cohort | N | Δpp | b/c | Nominal exact McNemar p | Bonferroni p | Holm-Bonferroni p | Reject at alpha=0.05 |",
            "|---|---:|---:|---|---:|---:|---:|---|",
        ]
    )
    for key in INDIVIDUAL_COHORT_KEYS:
        r = mm["nominal_tests"][key]
        lines.append(
            f"| {key} | {r['N']} | {r['delta_top1_pp']} | "
            f"{r['betelgeuze_only_win']}/{r['smina_only_win']} | "
            f"{r['nominal_exact_mcnemar_p']} | "
            f"{r['bonferroni_adjusted_p']} | "
            f"{r['holm_bonferroni_adjusted_p']} | "
            f"{r['holm_reject_at_0_05']} |"
        )
    lines.append("")
    r4mm = mm["sealed_r4_drug"]
    lines.extend(
        [
            f"- Family-level rejection: Bonferroni any=`{mm['bonferroni']['any_reject_at_0_05']}`, "
            f"Holm any=`{mm['holm_bonferroni']['any_reject_at_0_05']}` at alpha={mm['alpha']}.",
            f"- Sealed-R4-Drug BB_OVERLAP_NOT_DETECTED: N={r4mm['N']}, Δpp={r4mm['delta_top1_pp']}, "
            f"nominal exact McNemar p={r4mm['nominal_exact_mcnemar_p']}, "
            f"Bonferroni p={r4mm['bonferroni_adjusted_p']}, "
            f"Holm-Bonferroni p={r4mm['holm_bonferroni_adjusted_p']}, "
            f"nominal p<0.05=`{r4mm['nominal_p_lt_0_05']}`, "
            f"significant after correction=`{r4mm['significant_after_multiplicity_adjustment']}`.",
            f"- **Corrected verdict (Sealed-R4-Drug):** {mm['corrected_verdict_ko']} "
            f"({mm['corrected_verdict_en']})",
            "",
            "### 6.2 Multiplicity adjustments — SITE_CLEAN_BIDIR 5-cohort exact McNemar family (distinct exploratory family; not combined with BB)",
            "",
            f"Exploratory post-hoc family distinct from the BB 5-cohort test set: m={mm_site['n_tests']}, alpha={mm_site['alpha']}, "
            f"test_role=`{mm_site['test_role']}`, not_combined_with_bb_family=`{mm_site['not_combined_with_bb_family']}`. "
            "Bonferroni and Holm-Bonferroni adjusted p-values computed separately in pure Python from discordant b/c counts.",
            "",
            "| Cohort | N | Δpp | b/c | Nominal exact McNemar p | Bonferroni p | Holm-Bonferroni p | Reject at alpha=0.05 |",
            "|---|---:|---:|---|---:|---:|---:|---|",
        ]
    )
    for key in INDIVIDUAL_COHORT_KEYS:
        r = mm_site["nominal_tests"][key]
        lines.append(
            f"| {key} | {r['N']} | {r['delta_top1_pp']} | "
            f"{r['betelgeuze_only_win']}/{r['smina_only_win']} | "
            f"{r['nominal_exact_mcnemar_p']} | "
            f"{r['bonferroni_adjusted_p']} | "
            f"{r['holm_bonferroni_adjusted_p']} | "
            f"{r['holm_reject_at_0_05']} |"
        )
    r4mm_site = mm_site["sealed_r4_drug"]
    lines.extend(
        [
            "",
            f"- SITE family-level rejection: Bonferroni any=`{mm_site['bonferroni']['any_reject_at_0_05']}`, "
            f"Holm any=`{mm_site['holm_bonferroni']['any_reject_at_0_05']}` at alpha={mm_site['alpha']}; "
            f"significant cohort count Bonferroni={mm_site['significant_cohort_count_after_bonferroni']}, "
            f"Holm={mm_site['significant_cohort_count_after_holm']}.",
            f"- Sealed-R4-Drug SITE_CLEAN_BIDIR: N={r4mm_site['N']}, Δpp={r4mm_site['delta_top1_pp']}, "
            f"nominal exact McNemar p={r4mm_site['nominal_exact_mcnemar_p']}, "
            f"Bonferroni p={r4mm_site['bonferroni_adjusted_p']}, "
            f"Holm-Bonferroni p={r4mm_site['holm_bonferroni_adjusted_p']}, "
            f"nominal p<0.05=`{r4mm_site['nominal_p_lt_0_05']}`, "
            f"significant after correction=`{r4mm_site['significant_after_multiplicity_adjustment']}`.",
            f"- **Unified corrected conclusion:** {UNIFIED_SUPERIORITY_CONCLUSION_KO} "
            f"({UNIFIED_SUPERIORITY_CONCLUSION_EN})",
        ]
    )
    tcm = evidence["target_cluster_metrics"]
    cl = tcm["clustering"]
    search = cl["search"]
    mapping_v = cl["target_hash_mapping_verification"]
    assign = cl["case_cluster_assignment"]
    lines.extend(
        [
            "",
            "## 7. Target/sequence-cluster unit metrics (exploratory, P1-04)",
            "",
            "- **Clustering:** "
            f"`{cl['definition']}`; min_seq_id=`{cl['min_seq_id']}`, "
            f"span coverage query/target >= `{cl['min_span_coverage_query']}`/`{cl['min_span_coverage_target']}`, "
            f"n_sequences=`{cl['n_sequences']}`, n_clusters=`{cl['n_clusters']}`, "
            f"unique_nonself_edges=`{cl['unique_nonself_edge_count']}`, "
            f"size_distribution=`{json.dumps(cl['cluster_size_distribution'], sort_keys=True)}`, "
            f"sequence_to_cluster_sha256=`{cl['sequence_to_cluster_sha256']}`.",
            f"- **Local self-search provenance:** binary=`{search['mmseqs_binary']}` sha256=`{search['mmseqs_binary_sha256']}` "
            f"release=`{search['mmseqs_release']}`, threads=`{search['threads']}`, "
            f"input cached eval FASTA sha256=`{search['input_fasta_sha256']}`, "
            f"output rows=`{search.get('output_rows')}`, cache_hit=`{search.get('cache_hit')}`, "
            f"network_used=`{search['network_used']}`, docking_runs=`{search['docking_runs']}`, gpu_jobs=`{search['gpu_jobs']}`.",
            f"- **Case mapping verification:** cached eval target.fasta sha256=`{mapping_v['target_fasta_sha256']}`, "
            f"mapped cohort PDBs=`{mapping_v['mapped_cohort_pdb_count']}`, "
            f"Stage 1.4 observation hash sets all match=`{mapping_v['stage1_4_observation_hash_sets_all_match']}` "
            f"(checked {mapping_v['stage1_4_observation_hash_sets_checked']}), "
            f"cached per-cohort sequence sets all match=`{mapping_v['all_cached_cohort_sequence_sets_match']}`.",
            f"- **Case-to-cluster assignment:** {assign['assignment_rule']}; "
            f"assigned cases=`{assign['n_assigned_cases']}`, multi-cluster cases=`{assign['multi_cluster_case_count']}` "
            f"`{assign['multi_cluster_case_ids']}`.",
            "- **Metrics:** (a) sequence-cluster paired bootstrap (seed=20261226, B=10000) case-weighted and macro CIs; "
            "(b) equal-weight sequence-cluster macro-averaged accuracy; "
            "(c) one deterministic lexicographically-first representative PDB per cluster with exact McNemar p. "
            "(d) multi-cluster exclusion sensitivity (42 multi-cluster PDBs excluded; single-cluster-only cases). "
            "All are exploratory target-correlation-aware sensitivity metrics, not proof of independent targets.",
            "",
            "| Cohort/pool | Scope | N | clusters | Cluster bootstrap Δpp [95% CI] (case-weighted; macro) | Macro BG% | Macro sm% | Macro Δpp | Rep N | Rep BG k (%) | Rep sm k (%) | Rep Δpp | Rep McNemar p |",
            "|---|---|---:|---:|---|---:|---:|---:|---:|---|---|---:|---:|",
        ]
    )
    for key, scope_map in tcm["scopes"].items():
        scope_order = [BB_OVERLAP_NOT_DETECTED]
        if "ALL_ORIGINAL" in scope_map:
            scope_order.append("ALL_ORIGINAL")
        for scope_name in scope_order:
            block = scope_map[scope_name]
            boot = block["cluster_bootstrap"]
            macro = block["cluster_macro_averaged"]
            rep = block["representative_one_per_cluster"]
            boot_text = (
                f"{boot['case_weighted']['point_pp']} "
                f"[{boot['case_weighted']['bootstrap_95ci_pp'][0]}, "
                f"{boot['case_weighted']['bootstrap_95ci_pp'][1]}]; "
                f"{boot['cluster_macro_averaged']['point_pp']} "
                f"[{boot['cluster_macro_averaged']['bootstrap_95ci_pp'][0]}, "
                f"{boot['cluster_macro_averaged']['bootstrap_95ci_pp'][1]}]"
            )
            rep_bg = _fmt_k_pct_ci(
                rep["betelgeuze_top1_k"],
                rep["betelgeuze_top1_pct"],
                rep["betelgeuze_wilson_95ci"],
            )
            rep_sm = _fmt_k_pct_ci(
                rep["smina_top1_k"],
                rep["smina_top1_pct"],
                rep["smina_wilson_95ci"],
            )
            lines.append(
                f"| {key} | {scope_name} | {block['N']} | {block['n_clusters']} | "
                f"{boot_text} | {macro['betelgeuze_cluster_macro_pct']} | "
                f"{macro['smina_cluster_macro_pct']} | {macro['delta_pp']} | "
                f"{rep['N']} | {rep_bg} | {rep_sm} | {rep['delta_top1_pp']} | "
                f"{rep['mcnemar_exact_two_sided_p']} |"
            )
    mce = tcm["multi_cluster_exclusion_sensitivity"]
    lines.extend(
        [
            "",
            "### 7.1 Multi-cluster exclusion sensitivity (P2-01; 42 multi-cluster PDBs excluded; exploratory)",
            "",
            f"- Excluded multi-cluster PDBs: `{mce['multi_cluster_case_count_in_605_assigned_cases']}` "
            "of 605 mapped cases (single-cluster-attributed cases only); "
            f"bootstrap seed=`{mce['bootstrap_seed']}`, B=`{mce['bootstrap_B']}`.",
            f"- Methodological limitation: {mce['methodological_limitations'][0]}",
            f"- Recommendation: {mce['sealed_r5_protocol_v2_recommendation']}",
            "",
            "| Cohort/pool | Scope | Included N/K | Excluded multi-cluster | Single-cluster N/K | Macro Δpp [95% CI] | Case-weighted Δpp [95% CI] | Δ vs included (macro; case) | Direction maintained |",
            "|---|---|---:|---:|---:|---|---|---|---|",
        ]
    )
    for key, scope_map in mce["scopes"].items():
        scope_order = [BB_OVERLAP_NOT_DETECTED]
        if "ALL_ORIGINAL" in scope_map:
            scope_order.append("ALL_ORIGINAL")
        for scope_name in scope_order:
            row = scope_map[scope_name]
            orig = row["included_original"]
            dchg = row["delta_change_vs_original_included_pp"]
            lines.append(
                f"| {key} | {scope_name} | {orig['N']}/{orig['n_clusters']} | "
                f"{row['excluded_multi_cluster_case_count']} | "
                f"{row['N']}/{row['n_clusters']} | "
                f"{row['cluster_macro_delta_pp']} "
                f"[{row['cluster_macro_bootstrap_95ci_pp'][0]}, "
                f"{row['cluster_macro_bootstrap_95ci_pp'][1]}] | "
                f"{row['case_weighted_delta_pp']} "
                f"[{row['case_weighted_bootstrap_95ci_pp'][0]}, "
                f"{row['case_weighted_bootstrap_95ci_pp'][1]}] | "
                f"{dchg['cluster_macro']}; {dchg['case_weighted']} | "
                f"{row['direction_maintained']} |"
            )
    ans_a = evidence["leakage_inflation_and_generalization"]["answers"][
        "question_a_overlap_inflation_vs_confounding"
    ]
    lines.extend(
        [
            "",
            "## 8. Honest answers and sensitivity",
            "",
            f"- **Question (a) overlap inflation:** {ans_a['summary']}",
            f"- Positive DiD 95% CI cohorts (BB): `{ans_a['positive_did_ci_BB_cohorts']}`; (SITE_BIDIR): `{ans_a['positive_did_ci_SITE_BIDIR_cohorts']}`.",
            f"- **Question (b) BB_OVERLAP_NOT_DETECTED generalization:** {ans_b['summary']}",
            f"- Unadjusted nominal p<0.05 cohorts (descriptive only; not multiplicity-adjusted) on BB_OVERLAP_NOT_DETECTED: `{ans_b['nominal_p_lt_0_05_cohorts_BB_OVERLAP_NOT_DETECTED']}`; "
            f"on the distinct SITE_CLEAN_BIDIR family: `{ans_b['nominal_p_lt_0_05_cohorts_SITE_CLEAN_BIDIR']}`; "
            f"significant after 5-cohort multiplicity correction: `{ans_b['significant_cohorts_after_multiplicity_adjustment']}`.",
            f"- **Corrected verdict:** {ans_b['corrected_verdict_ko']}",
            f"- **Unified superiority conclusion:** {ans_b['unified_superiority_conclusion_ko']}",
            "",
            "### Overlap-flag sensitivity (non-BB-only overlaps kept in BB_OVERLAP_NOT_DETECTED vs ANY_KNOWN_OVERLAP)",
            "",
            "| Cohort/pool | BB_OVERLAP N | ANY_KNOWN_OVERLAP N | non-BB-only cases in BB_OVERLAP_NOT_DETECTED | ANY_KNOWN BG Δpp | ANY_KNOWN BG Fisher p | ANY_KNOWN smina Δpp | ANY_KNOWN smina Fisher p |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for key, sens in evidence["leakage_inflation_and_generalization"][
        "overlap_flag_sensitivity"
    ].items():
        bg = sens["betelgeuze_overlap_vs_clean_any_known"]
        sm = sens["smina_overlap_vs_clean_any_known"]
        lines.append(
            f"| {key} | {sens['bb_overlap_N']} | {sens['any_known_overlap_N']} | "
            f"{sens['non_bb_only_CLEAN_cases_count']} | "
            f"{bg['delta_pp_overlap_minus_clean']} | {bg['fisher_exact_two_sided_p']} | "
            f"{sm['delta_pp_overlap_minus_clean']} | {sm['fisher_exact_two_sided_p']} |"
        )
    lines.extend(
        [
            "",
            "## 9. Limitations / unknowns",
            "",
        ]
    )
    for item in evidence["limitations_and_unknowns"]:
        lines.append(f"- {item}")
    lines.append(
        f"- Persistent detail cache: `{evidence['detail_cache']['path']}` "
        f"written=`{evidence['detail_cache']['written']}` "
        f"sha256=`{evidence['detail_cache']['sha256']}` bytes=`{evidence['detail_cache']['bytes']}`."
    )
    lines.append("")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Step 11 Stage 1.5 W2 overlap-stratified R3.5 vs smina audit"
    )
    parser.add_argument(
        "--worker-commit-sha",
        default="",
        help="worker code commit SHA to record in evidence",
    )
    parser.add_argument(
        "--write-evidence",
        action="store_true",
        help="write evidence JSON/MD under benchmarks/docking_search_v2/evidence/",
    )
    parser.add_argument(
        "--bootstrap-b",
        type=int,
        default=BOOTSTRAP_B,
        help="bootstrap replicates (default 10000)",
    )
    args = parser.parse_args(argv)
    worker_sha = args.worker_commit_sha.strip()
    if not worker_sha:
        import subprocess

        try:
            worker_sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                cwd=str(ROOT),
                text=True,
            ).strip()
        except Exception:
            worker_sha = ""
    evidence = build_stage1_5(
        worker_commit_sha=worker_sha,
        write_detail=True,
        write_evidence=args.write_evidence,
        bootstrap_B=args.bootstrap_b,
    )
    summary = {
        "schema": evidence["schema"],
        "stage": evidence["stage"],
        "worker_commit_sha": evidence["worker_commit_sha"],
        "claim_flags": evidence["claim_flags"],
        "sealed_verification_all_match": evidence[
            "sealed_headline_verification"
        ]["all_match"],
        "stage1_4_counts": evidence[
            "stage1_4_rr7_mapping_verification"
        ]["counts"],
        "cohorts": {
            key: {
                "N": table["N"],
                "ALL_ORIGINAL": {
                    "betelgeuze_top1_k": table["strata"]["BB"][
                        "ALL_ORIGINAL"
                    ]["betelgeuze_top1_k"],
                    "smina_top1_k": table["strata"]["BB"][
                        "ALL_ORIGINAL"
                    ]["smina_top1_k"],
                },
                "BB_OVERLAP_N": table["strata"]["BB"][
                    "BB_OVERLAP"
                ]["N"],
                "BB_OVERLAP_NOT_DETECTED_N": table["strata"]["BB"][
                    BB_OVERLAP_NOT_DETECTED
                ]["N"],
                "UNKNOWN_SEPARATE_N": table["strata"]["BB"][
                    "UNKNOWN_SEPARATE"
                ]["N"],
            }
            for key, table in evidence["cohorts"].items()
        },
        "missing_raw": {
            k: v["status"]
            for k, v in evidence["missing_raw_predictions"].items()
        },
        "detail_cache": evidence["detail_cache"],
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
