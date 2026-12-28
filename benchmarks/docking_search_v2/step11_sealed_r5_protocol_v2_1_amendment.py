#!/usr/bin/env python3
"""Step 11 Stage 2.2 W1 — Sealed-R5 Protocol v2.1 amendment & population freeze.

Pure-stdlib, zero-Torch, fail-closed machine-verifiable contract for the
Protocol v2.1 temporal-lower-bound amendment (2015-01-01T00:00:00Z through
2026-12-23T00:00:00Z) and the frozen 1,801-candidate / 479-preliminary-cluster
Stage 2.2 population manifest summary.

Protocol v2.1 amends ONLY the temporal lower bound of Protocol v2
(2021-01-01T00:00:00Z -> 2015-01-01T00:00:00Z). Every non-temporal structural,
ligand, PoseBusters 0.3.1, zero-leakage, cohort-diversity, Lock-1 state-machine,
and SAP invariant is carried over unchanged from the canonical Protocol v2
contract (protocol_sha256 = fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1).

Governance invariants:
- status = "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL";
- locked_v1_exists = False, vault_sealed = False;
- G4_STATUS = "BLOCKED", G6_STATUS = "BLOCKED";
- STAGE2_TRAINING_AUTHORIZED = False;
- all five claim flags remain False;
- Lock-1 sealing is never allowed while the contract is a draft.

No network, no mmCIF downloads, no docking, no model training/inference, no
RMSD evaluation, no GPU job, and no Torch dependency.
"""

from __future__ import annotations

import argparse
import copy
import functools
import hashlib
import hmac
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

try:
    import step11_sealed_r5_protocol_v2_contract as v2
except ModuleNotFoundError:  # pragma: no cover - robust direct-file import
    _HERE = Path(__file__).resolve().parent
    if str(_HERE) not in sys.path:
        sys.path.insert(0, str(_HERE))
    import step11_sealed_r5_protocol_v2_contract as v2

# ---------------------------------------------------------------------------
# Identity, paths, and governance constants
# ---------------------------------------------------------------------------

SCHEMA_ID = "betelgeuze.sealed_r5_protocol_v2_1_amendment/1.0.0"
PROTOCOL_VERSION = "2.1.0-draft-amendment"
STAGE = "STEP11_STAGE2_2_W1_PROTOCOL_V2_1_AMENDMENT"
STATUS_DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL = (
    "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL"
)
POPULATION_FREEZE_SCHEMA_ID = (
    "betelgeuze.step11_stage2_2_w1_population_freeze/1.0.0"
)

PARENT_PROTOCOL_V2_SHA256 = (
    "fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1"
)
PARENT_PROTOCOL_V2_SCHEMA_ID = (
    "betelgeuze.sealed_r5_protocol_v2_contract/1.0.0"
)
PARENT_PROTOCOL_V2_CONTRACT_PATH = (
    "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_sealed_r5_protocol_v2_contract.json"
)
PARENT_PROTOCOL_V2_CONTRACT_FILE_SHA256 = (
    "c4f2dcdaf1b5fbdc0047ee4be624cd62121a7e58667de84307f2cb0384c0ea54"
)
PARENT_PROTOCOL_V2_SOURCE_PATH = (
    "benchmarks/docking_search_v2/step11_sealed_r5_protocol_v2_contract.py"
)
PARENT_PROTOCOL_V2_SOURCE_SHA256 = (
    "dcb47d54135551a009fd68afab423f098a1aed38bbb6e76ec63fb8b583e65305"
)
AMENDMENT_SCOPE = "TEMPORAL_LOWER_BOUND_EXTENSION_ONLY_2015_01_01"
NON_TEMPORAL_INVARIANTS_UNCHANGED = True
CANONICAL_PROTOCOL_V2_1_SHA256 = (
    "0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8"
)

V1_REFERENCE_DOC = v2.V1_REFERENCE_DOC
V2_SPEC_DOC = v2.V2_SPEC_DOC
V2_1_SPEC_DOC = "docs/protocols/SEALED_R5_PROTOCOL_V2_1_AMENDMENT.md"

CLAIM_FLAGS: dict[str, bool] = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
G4_STATUS = "BLOCKED"
G6_STATUS = "BLOCKED"
STAGE2_TRAINING_AUTHORIZED = False
LOCKED_V1_EXISTS = False
VAULT_SEALED = False
REQUIRE_LOCK1_FREEZE_BEFORE_R41_TRAINING = True
SINGLE_SHOT_LOCK2_AUTO_DEMOTION = True
SINGLE_SHOT_LOCK2_AUTO_DEMOTION_TARGET = (
    v2.SINGLE_SHOT_LOCK2_AUTO_DEMOTION_TARGET
)

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = Path(__file__).resolve().parent / "evidence"
EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage2_2_w1_protocol_v2_1_contract.json"
)
POPULATION_FREEZE_JSON = (
    EVIDENCE_DIR / "step11_stage2_2_w1_population_freeze.json"
)

# ---------------------------------------------------------------------------
# Temporal lower-bound amendment (the ONLY protocol change)
# ---------------------------------------------------------------------------

DEFAULT_WINDOW_START_UTC_V2_1 = "2015-01-01T00:00:00Z"
WINDOW_END_UTC_V2_1 = "2026-12-23T00:00:00Z"
ALLOWED_CANDIDATE_WINDOWS_V2_1: list[str] = [
    "2025-01-01",
    "2024-01-01",
    "2023-01-01",
    "2022-01-01",
    "2021-01-01",
    "2020-01-01",
    "2019-01-01",
    "2018-01-01",
    "2017-01-01",
    "2016-01-01",
    "2015-01-01",
]
PARENT_V2_DEFAULT_WINDOW_START_UTC = v2.DEFAULT_WINDOW_START_UTC
PARENT_V2_ALLOWED_CANDIDATE_WINDOWS: list[str] = list(
    v2.ALLOWED_CANDIDATE_WINDOWS
)
RCSB_RELEASE_DATE_FIELD = v2.RCSB_RELEASE_DATE_FIELD
WINDOW_BOUNDARY_MODE_SNAPSHOT_INCLUSIVE = v2.WINDOW_BOUNDARY_MODE_SNAPSHOT_INCLUSIVE
ALLOWED_WINDOW_BOUNDARY_MODES: list[str] = list(
    v2.ALLOWED_WINDOW_BOUNDARY_MODES
)
SNAPSHOT_MAX_INITIAL_RELEASE_DATE = "2026-12-23T00:00:00Z"

# ---------------------------------------------------------------------------
# Stage 2.1 Option A evidence binding (read-only committed evidence)
# ---------------------------------------------------------------------------

OPTION_A_EVIDENCE_PATH = (
    "benchmarks/docking_search_v2/evidence/step11_stage2_1_option_a.json"
)
OPTION_A_EVIDENCE_SHA256 = (
    "7e15a836a578f81274c5a5f3562974053c5a41d75aa7b732da30373ee954a2e3"
)
OPTION_A_EVIDENCE_BYTES = 111824
OPTION_A_EVIDENCE_SCHEMA = "step11.option_a.feasibility/1"
OPTION_A_EVIDENCE_STATUS = "FEASIBILITY_ONLY_PENDING_OWNER_POLICY"
OPTION_A_WINDOW = "2015_2026_snapshot"
OPTION_A_REFERENCE_SCOPE = "strict_current_g4_scope"
OPTION_A_RULE = "span_b"
OPTION_A_PRELIMINARY_CLUSTERS = 479
OPTION_A_CANDIDATES = 1801
OPTION_A_COMPONENT_SHA256 = (
    "055f9cea98afb56adb2a814b8807c3f1f86e251e2a29a88b926b2837aadca270"
)
OPTION_A_BASELINE_2021_2026_CLUSTERS = 311
OPTION_A_BASELINE_2021_2026_CANDIDATES = 1079
OPTION_A_BASELINE_2021_2026_COMPONENT_SHA256 = (
    "d86f87be1ec2dd8b0f53a4d7f820ef38b5ccc88f009a69ecea3465b42362314a"
)
OPTION_A_CLUSTER_POLICY_COUNTS: dict[str, int] = {
    "span_b": 479,
    "span_a": 379,
    "local_strict": 110,
}
OPTION_A_LOCAL_STRICT_SENSITIVITY_CLUSTERS = 110
OPTION_A_HISTORICAL_RHO = 0.3352278514288797
OPTION_A_HISTORICAL_RHO_ROUNDED = 0.3352
OPTION_A_HISTORICAL_SELECTED_2800_INTERSECTION: dict[str, Any] = {
    "entries": 483,
    "passed": 162,
    "groups": 125,
    "groups_with_pass": 60,
    "multi_entry_groups": 56,
    "unordered_pairs": 3370,
    "pair_endpoint_pass_rate": 0.3231454005934718,
    "pair_weighted_rho": 0.3352278514288797,
}
OPTION_A_SCENARIO_PROJECTIONS: dict[str, dict[str, Any]] = {
    "conservative": {
        "expected_k": 140.71229386074793,
        "expected_k_rounded": 140.7,
        "pi_95": [122, 159],
        "prob_ge_100": 0.9999965879671916,
        "prob_ge_120": 0.9884889039669177,
        "prob_ge_150": 0.17597320736396208,
        "prob_ge_150_pct": 17.597320736396206,
        "prob_ge_150_pct_rounded": 17.60,
    },
    "empirical_median": {
        "expected_k": 160.09006500527266,
        "expected_k_rounded": 160.1,
        "pi_95": [141, 179],
        "prob_ge_100": 0.9999999999493003,
        "prob_ge_120": 0.9999898927202638,
        "prob_ge_150": 0.8615420982478882,
        "prob_ge_150_pct": 86.15420982478882,
        "prob_ge_150_pct_rounded": 86.15,
    },
    "optimistic": {
        "expected_k": 175.42624020607784,
        "expected_k_rounded": 175.4,
        "pi_95": [156, 195],
        "prob_ge_100": 0.9999999999999991,
        "prob_ge_120": 0.9999999965752726,
        "prob_ge_150": 0.9958222575548765,
        "prob_ge_150_pct": 99.58222575548766,
        "prob_ge_150_pct_rounded": 99.58,
    },
}
OPTION_A_CLUSTER_GROWTH_PCT = 54.0192926045016
OPTION_A_CANDIDATE_GROWTH_PCT = 66.9138090824838
OPTION_A_DELTA_CLUSTERS = 168
OPTION_A_DELTA_CANDIDATES = 722

# Frozen population manifest binding (persistent input, read only).
DEFAULT_FROZEN_POPULATION_MANIFEST_PATH = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/"
    "frozen_population_1801_manifest.json"
)
FROZEN_POPULATION_MANIFEST_SHA256 = (
    "a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b"
)
FROZEN_POPULATION_MANIFEST_BYTES = 1670324
FROZEN_POPULATION_MANIFEST_SCHEMA_ID = (
    "betelgeuze.step11_stage2_2_frozen_population_1801/1.0.0"
)
EXPECTED_FROZEN_N_ENTRIES = 1801
EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS = 479
EXPECTED_FROZEN_YEARS: tuple[int, ...] = tuple(range(2015, 2027))
EXPECTED_FROZEN_CLUSTER_SIZE_HISTOGRAM: dict[str, int] = {
    "1": 268,
    "2": 61,
    "3": 39,
    "4": 28,
    "5": 15,
    "6": 7,
    "7": 8,
    "8": 6,
    "9": 3,
    "10": 3,
    "11": 7,
    "12": 4,
    "13": 3,
    "14": 1,
    "15": 4,
    "16": 2,
    "18": 1,
    "20": 2,
    "21": 1,
    "22": 1,
    "23": 2,
    "24": 1,
    "25": 1,
    "28": 2,
    "29": 1,
    "31": 2,
    "33": 1,
    "34": 1,
    "42": 1,
    "47": 1,
    "50": 1,
    "85": 1,
}
EXPECTED_FROZEN_YEAR_COUNTS: dict[str, int] = {
    "2015": 108,
    "2016": 94,
    "2017": 120,
    "2018": 83,
    "2019": 149,
    "2020": 168,
    "2021": 103,
    "2022": 103,
    "2023": 140,
    "2024": 192,
    "2025": 291,
    "2026": 250,
}
STANDARD_OVERLAP_FLAG_KEYS: tuple[str, ...] = (
    "is_selected_2800",
    "is_prefilter_366",
    "is_existing772",
    "is_priority313",
    "is_representative39",
    "is_unaudited_327",
)

# ---------------------------------------------------------------------------
# Frozen zero-leakage policy constants carried over from Protocol v2
# ---------------------------------------------------------------------------

LIT_PCBA_LIBRARY_ROWS = 1565523
LIT_PCBA_TARGET_COUNT = 10
LIT_PCBA_SCAN_MODE = "streaming_fail_closed"
LIT_PCBA_OVERLAP_POLICY = (
    "exact_smiles_or_inchikey_or_ecfp4_tanimoto_ge_0.85_rejects"
)
STRICT_SCOPE_REFERENCE_PDB_IDS = 21548
STRICT_SCOPE_REFERENCE_LIGAND_SMILES = 7050
STRICT_SCOPE_REFERENCE_LIGAND_INCHIKEYS = 7312
STRICT_SCOPE_REFERENCE_FULL_CHAIN_SEQUENCES = 4775
STRICT_SCOPE_REFERENCE_SITE_SEQUENCE_ROWS = 5083

AMENDMENT_TEMPORAL_RATIONALE = (
    "Protocol v2.1 amends ONLY the temporal lower bound from "
    "2021-01-01T00:00:00Z to 2015-01-01T00:00:00Z through the unchanged "
    "frozen snapshot upper bound 2026-12-23T00:00:00Z. Stage 2.1 Option A "
    "(outcome-blind, governing strict_current_g4_scope, Span B, all "
    "non-temporal filters unweakened) projects 479 preliminary clusters / "
    "1,801 candidates versus 311 clusters / 1,079 candidates for 2021-2026 "
    "(+54.0% clusters, +66.9% candidates). Historical pair-weighted "
    "correlation rho=0.3352 yields empirical-median E[K]=160.1 (95% PI "
    "141-179) with P(K>=150)=86.15%. Honest sensitivity: conservative "
    "P(K>=150)=17.60%, optimistic 99.58%, and local-strict sensitivity "
    "leaves 110 clusters. Extending to 2015 reduces temporal novelty and "
    "these are model-conditional projections, not realized yield. All 1,801 "
    "original candidates must be evaluated before final eligibility; early "
    "single-representative cluster elimination is forbidden, and final "
    "binding-chain clusters are recomputed after structural, PoseBusters, "
    "attribution and leakage eligibility. Explicit owner approval is "
    "required before any Lock-1 build or seal."
)

_UTC_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_WINDOW_START_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T00:00:00Z$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_DIGEST_EXCLUDED_KEYS = frozenset(
    {"protocol_v2_1_sha256", "generated_at_utc"}
)

_MISSING = object()


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Deterministic population / evidence section builders
# ---------------------------------------------------------------------------


def _build_option_a_evidence_binding() -> dict[str, Any]:
    return {
        "evidence_path": OPTION_A_EVIDENCE_PATH,
        "evidence_sha256": OPTION_A_EVIDENCE_SHA256,
        "evidence_bytes": OPTION_A_EVIDENCE_BYTES,
        "evidence_schema": OPTION_A_EVIDENCE_SCHEMA,
        "evidence_status": OPTION_A_EVIDENCE_STATUS,
        "reference_scope": OPTION_A_REFERENCE_SCOPE,
        "rule": OPTION_A_RULE,
        "window": OPTION_A_WINDOW,
        "window_years": list(range(2015, 2027)),
        "window_start_utc": "2015-01-01T00:00:00Z",
        "window_end_utc": WINDOW_END_UTC_V2_1,
        "preliminary_clusters": OPTION_A_PRELIMINARY_CLUSTERS,
        "candidates": OPTION_A_CANDIDATES,
        "component_sha256": OPTION_A_COMPONENT_SHA256,
        "parent_v2_baseline_2021_2026_snapshot": {
            "preliminary_clusters": (
                OPTION_A_BASELINE_2021_2026_CLUSTERS
            ),
            "candidates": OPTION_A_BASELINE_2021_2026_CANDIDATES,
            "component_sha256": (
                OPTION_A_BASELINE_2021_2026_COMPONENT_SHA256
            ),
            "delta_preliminary_clusters": OPTION_A_DELTA_CLUSTERS,
            "delta_candidates": OPTION_A_DELTA_CANDIDATES,
            "cluster_growth_pct": OPTION_A_CLUSTER_GROWTH_PCT,
            "candidate_growth_pct": OPTION_A_CANDIDATE_GROWTH_PCT,
        },
        "cluster_policy_counts": dict(OPTION_A_CLUSTER_POLICY_COUNTS),
        "local_strict_sensitivity_clusters": (
            OPTION_A_LOCAL_STRICT_SENSITIVITY_CLUSTERS
        ),
        "historical_selected_2800_intersection": copy.deepcopy(
            OPTION_A_HISTORICAL_SELECTED_2800_INTERSECTION
        ),
        "empirical_rho": OPTION_A_HISTORICAL_RHO,
        "empirical_rho_rounded": OPTION_A_HISTORICAL_RHO_ROUNDED,
        "scenario_projections": copy.deepcopy(
            OPTION_A_SCENARIO_PROJECTIONS
        ),
        "scenario_order": [
            "conservative",
            "empirical_median",
            "optimistic",
        ],
        "projection_assumptions": (
            "Outcome-blind shared W1 entry pass rates, independent "
            "sequence-connected preliminary clusters, exchangeable entries "
            "within each preliminary cluster, Beta-Binomial within-cluster "
            "correlation rho applied to 2015-2026 Span B preliminary cluster "
            "sizes; exact Poisson-Binomial convolution."
        ),
        "historical_rho_use": (
            "sensitivity only; 2025+ selected-2800 overlap with historical "
            "Span B pass list (483 entries, 162 passed, 125 groups, 3,370 "
            "unordered multi-entry pairs, pair-weighted rho=0.3352); not "
            "realized yield on the 2015-2026 extension."
        ),
        "caveats": [
            "conservative_prob_ge_150_pct=17.60",
            "local_strict_sensitivity_clusters=110",
            "pre_2021_extension_reduces_temporal_novelty",
            "projection_is_model_conditional_not_realized_yield",
        ],
        "mmcif_downloads": 0,
        "stage2_training_authorized": False,
    }


def _build_temporal_window_policy(
    window_start_utc: str,
) -> dict[str, Any]:
    return {
        "window_start_utc": window_start_utc,
        "window_end_utc": WINDOW_END_UTC_V2_1,
        "window_boundary_mode": WINDOW_BOUNDARY_MODE_SNAPSHOT_INCLUSIVE,
        "allowed_window_boundary_modes": list(
            ALLOWED_WINDOW_BOUNDARY_MODES
        ),
        "snapshot_freeze_utc": SNAPSHOT_MAX_INITIAL_RELEASE_DATE,
        "snapshot_max_initial_release_date": (
            SNAPSHOT_MAX_INITIAL_RELEASE_DATE
        ),
        "allowed_candidate_windows": list(
            ALLOWED_CANDIDATE_WINDOWS_V2_1
        ),
        "provisional_default_window_start_utc": (
            DEFAULT_WINDOW_START_UTC_V2_1
        ),
        "parent_protocol_v2_default_window_start_utc": (
            PARENT_V2_DEFAULT_WINDOW_START_UTC
        ),
        "parent_protocol_v2_allowed_candidate_windows": list(
            PARENT_V2_ALLOWED_CANDIDATE_WINDOWS
        ),
        "provisional_pending_w1_feasibility_sync": False,
        "provisional_pending_w1_s201_sync": False,
        "rcsb_release_date_field": RCSB_RELEASE_DATE_FIELD,
        "amendment_scope": AMENDMENT_SCOPE,
        "temporal_change_from_parent_v2": {
            "from_window_start_utc": (
                PARENT_V2_DEFAULT_WINDOW_START_UTC
            ),
            "to_window_start_utc": window_start_utc,
            "window_end_utc_unchanged": WINDOW_END_UTC_V2_1,
            "from_allowed_candidate_windows": list(
                PARENT_V2_ALLOWED_CANDIDATE_WINDOWS
            ),
            "to_allowed_candidate_windows": list(
                ALLOWED_CANDIDATE_WINDOWS_V2_1
            ),
            "non_temporal_filters_weakened": False,
        },
        "option_a_evidence_sha256": OPTION_A_EVIDENCE_SHA256,
        "frozen_population_manifest_sha256": (
            FROZEN_POPULATION_MANIFEST_SHA256
        ),
        "window_feasibility_projection": {
            "option_a_2015_2026_snapshot": {
                "preliminary_clusters": OPTION_A_PRELIMINARY_CLUSTERS,
                "candidates": OPTION_A_CANDIDATES,
                "component_sha256": OPTION_A_COMPONENT_SHA256,
                "empirical_rho": OPTION_A_HISTORICAL_RHO,
                "empirical_rho_rounded": (
                    OPTION_A_HISTORICAL_RHO_ROUNDED
                ),
                "empirical_median_expected_k": (
                    OPTION_A_SCENARIO_PROJECTIONS["empirical_median"][
                        "expected_k"
                    ]
                ),
                "empirical_median_expected_k_rounded": 160.1,
                "empirical_median_pi_95": [141, 179],
                "empirical_median_prob_ge_150": (
                    OPTION_A_SCENARIO_PROJECTIONS["empirical_median"][
                        "prob_ge_150"
                    ]
                ),
                "empirical_median_prob_ge_150_pct_rounded": 86.15,
                "conservative_prob_ge_150_pct_rounded": 17.60,
                "optimistic_prob_ge_150_pct_rounded": 99.58,
                "local_strict_sensitivity_clusters": 110,
            }
        },
        "rationale": AMENDMENT_TEMPORAL_RATIONALE,
    }


def _build_stage2_2_evaluation_mandate(
    frozen_manifest_sha256: str,
    frozen_manifest_bytes: int,
) -> dict[str, Any]:
    return {
        "window_start_utc": DEFAULT_WINDOW_START_UTC_V2_1,
        "window_end_utc": WINDOW_END_UTC_V2_1,
        "reference_scope": OPTION_A_REFERENCE_SCOPE,
        "rule": OPTION_A_RULE,
        "n_original_candidates": EXPECTED_FROZEN_N_ENTRIES,
        "n_preliminary_clusters": (
            EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS
        ),
        "preserve_all_1801_original_candidates": True,
        "forbid_single_representative_early_cluster_elimination": True,
        "recompute_final_clusters_after_structural_pb_attribution_leakage": (
            True
        ),
        "frozen_population_manifest_path": str(
            DEFAULT_FROZEN_POPULATION_MANIFEST_PATH
        ),
        "frozen_population_manifest_sha256": frozen_manifest_sha256,
        "frozen_population_manifest_bytes": frozen_manifest_bytes,
        "preliminary_cluster_unit": (
            "Outcome-blind span_b sequence-connected components over the "
            "frozen 2015-2026 strict_current_g4_scope candidate population; "
            "479 preliminary clusters covering all 1,801 original candidates."
        ),
        "final_cluster_unit": (
            "Binding-chain-anchored 5 A heavy-atom attribution clusters "
            "recomputed AFTER full structural, PoseBusters 0.3.1, "
            "attribution and zero-leakage eligibility over the entire "
            "evaluated 1,801-candidate pool; one complex maximum per final "
            "independent cluster."
        ),
        "evaluation_rule": (
            "All 1,801 original candidates must be processed through the "
            "full Lock-1 eligibility pipeline. Do NOT pick a single "
            "representative per preliminary cluster before structural, "
            "PoseBusters, attribution, or leakage evaluation; single "
            "representative early cluster elimination is forbidden."
        ),
        "owner_approval_required_before_lock1": True,
        "status": STATUS_DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL,
    }


@functools.lru_cache(maxsize=1)
def _parent_v2_sections_template() -> dict[str, Any]:
    """Return cached immutable-by-convention Protocol v2 sections.

    Builds the canonical Protocol v2 contract once with a fixed timestamp,
    verifies its canonical digest matches the pinned parent digest, and
    returns deep-copied sections for carry-over into v2.1.
    """
    parent = v2.build_protocol_v2_contract(
        window_start_utc="2021-01-01T00:00:00Z",
        generated_at_utc="2000-01-01T00:00:00Z",
    )
    digest = v2.compute_protocol_v2_digest(parent)
    if digest != PARENT_PROTOCOL_V2_SHA256:
        raise ValueError(
            "parent Protocol v2 canonical digest mismatch: "
            f"expected {PARENT_PROTOCOL_V2_SHA256}, got {digest}"
        )
    return {
        "frozen_structural_and_ligand_invariants": copy.deepcopy(
            parent["frozen_structural_and_ligand_invariants"]
        ),
        "frozen_zero_leakage_invariants": copy.deepcopy(
            parent["frozen_zero_leakage_invariants"]
        ),
        "cohort_diversity_contract": copy.deepcopy(
            parent["cohort_diversity_contract"]
        ),
        "statistical_analysis_plan": copy.deepcopy(
            parent["statistical_analysis_plan"]
        ),
        "stage1_5_findings_resolution": copy.deepcopy(
            parent["stage1_5_findings_resolution"]
        ),
        "lock1_approval_state_machine": copy.deepcopy(
            parent["lock1_approval_state_machine"]
        ),
    }


def _build_zero_leakage_invariants() -> dict[str, Any]:
    section = copy.deepcopy(
        _parent_v2_sections_template()["frozen_zero_leakage_invariants"]
    )
    section.update(
        {
            "lit_pcba_library_rows": LIT_PCBA_LIBRARY_ROWS,
            "lit_pcba_target_count": LIT_PCBA_TARGET_COUNT,
            "lit_pcba_scan_mode": LIT_PCBA_SCAN_MODE,
            "lit_pcba_overlap_policy": LIT_PCBA_OVERLAP_POLICY,
            "strict_scope_reference_pdb_ids": (
                STRICT_SCOPE_REFERENCE_PDB_IDS
            ),
            "strict_scope_reference_ligand_smiles": (
                STRICT_SCOPE_REFERENCE_LIGAND_SMILES
            ),
            "strict_scope_reference_ligand_inchikeys": (
                STRICT_SCOPE_REFERENCE_LIGAND_INCHIKEYS
            ),
            "strict_scope_reference_full_chain_sequences": (
                STRICT_SCOPE_REFERENCE_FULL_CHAIN_SEQUENCES
            ),
            "strict_scope_reference_site_sequence_rows": (
                STRICT_SCOPE_REFERENCE_SITE_SEQUENCE_ROWS
            ),
        }
    )
    return section


def _validate_window_start_utc_v2_1(window_start_utc: Any) -> str:
    if not isinstance(window_start_utc, str):
        raise ValueError(
            "window_start_utc_v2_1 must be a UTC timestamp string"
        )
    match = _WINDOW_START_RE.fullmatch(window_start_utc)
    if match is None:
        raise ValueError(
            "window_start_utc_v2_1 must match YYYY-MM-DDT00:00:00Z "
            f"(got {window_start_utc!r})"
        )
    if match.group(1) not in ALLOWED_CANDIDATE_WINDOWS_V2_1:
        raise ValueError(
            "window_start_utc_v2_1 date must be one of "
            f"{ALLOWED_CANDIDATE_WINDOWS_V2_1} "
            f"(got {window_start_utc!r})"
        )
    return window_start_utc


def _resolve_frozen_population_manifest_binding(
    manifest_path: Path | str | None = None,
) -> tuple[str, int]:
    path = (
        Path(manifest_path)
        if manifest_path is not None
        else DEFAULT_FROZEN_POPULATION_MANIFEST_PATH
    )
    if path.is_file():
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        size = len(raw)
        if (
            sha != FROZEN_POPULATION_MANIFEST_SHA256
            or size != FROZEN_POPULATION_MANIFEST_BYTES
        ):
            raise ValueError(
                "frozen population manifest drift: expected SHA-256 "
                f"{FROZEN_POPULATION_MANIFEST_SHA256} / "
                f"{FROZEN_POPULATION_MANIFEST_BYTES} bytes, got {sha} / "
                f"{size} bytes at {path}"
            )
        return sha, size
    if manifest_path is not None:
        raise FileNotFoundError(
            f"frozen population manifest not found: {path}"
        )
    # CI / detached checkouts may not mount the persistent vault path. The
    # canonical frozen manifest digest and byte size are pinned above and
    # verified whenever the path exists.
    return FROZEN_POPULATION_MANIFEST_SHA256, FROZEN_POPULATION_MANIFEST_BYTES


def _build_contract_payload(
    *,
    window_start_utc: str,
    generated_at_utc: str,
    frozen_manifest_sha256: str,
    frozen_manifest_bytes: int,
) -> dict[str, Any]:
    sections = _parent_v2_sections_template()
    contract: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "protocol_version": PROTOCOL_VERSION,
        "stage": STAGE,
        "status": STATUS_DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL,
        "generated_at_utc": generated_at_utc,
        "parent_protocol_v2_sha256": PARENT_PROTOCOL_V2_SHA256,
        "parent_protocol_v2_schema_id": PARENT_PROTOCOL_V2_SCHEMA_ID,
        "parent_protocol_v2_contract_path": (
            PARENT_PROTOCOL_V2_CONTRACT_PATH
        ),
        "parent_protocol_v2_contract_file_sha256": (
            PARENT_PROTOCOL_V2_CONTRACT_FILE_SHA256
        ),
        "parent_protocol_v2_source_path": PARENT_PROTOCOL_V2_SOURCE_PATH,
        "parent_protocol_v2_source_sha256": (
            PARENT_PROTOCOL_V2_SOURCE_SHA256
        ),
        "amendment_scope": AMENDMENT_SCOPE,
        "non_temporal_invariants_unchanged": (
            NON_TEMPORAL_INVARIANTS_UNCHANGED
        ),
        "v1_reference_doc": V1_REFERENCE_DOC,
        "v2_spec_doc": V2_SPEC_DOC,
        "v2_1_spec_doc": V2_1_SPEC_DOC,
        "v1_historical_record_preserved": True,
        "v2_historical_record_preserved": True,
        "supersedes_v1_only_upon_owner_approval": True,
        "supersedes_v2_temporal_policy_only_upon_owner_approval": True,
        "locked_v1_exists": LOCKED_V1_EXISTS,
        "vault_sealed": VAULT_SEALED,
        "stage2_training_authorized": STAGE2_TRAINING_AUTHORIZED,
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "STAGE2_TRAINING_AUTHORIZED": STAGE2_TRAINING_AUTHORIZED,
        "claim_flags": dict(CLAIM_FLAGS),
        "require_lock1_freeze_before_r41_training": (
            REQUIRE_LOCK1_FREEZE_BEFORE_R41_TRAINING
        ),
        "single_shot_lock2_auto_demotion": (
            SINGLE_SHOT_LOCK2_AUTO_DEMOTION
        ),
        "single_shot_lock2_auto_demotion_target": (
            SINGLE_SHOT_LOCK2_AUTO_DEMOTION_TARGET
        ),
        "temporal_window_policy": _build_temporal_window_policy(
            window_start_utc
        ),
        "option_a_evidence_binding": _build_option_a_evidence_binding(),
        "stage2_2_evaluation_mandate": (
            _build_stage2_2_evaluation_mandate(
                frozen_manifest_sha256, frozen_manifest_bytes
            )
        ),
        "frozen_structural_and_ligand_invariants": copy.deepcopy(
            sections["frozen_structural_and_ligand_invariants"]
        ),
        "frozen_zero_leakage_invariants": (
            _build_zero_leakage_invariants()
        ),
        "cohort_diversity_contract": copy.deepcopy(
            sections["cohort_diversity_contract"]
        ),
        "statistical_analysis_plan": copy.deepcopy(
            sections["statistical_analysis_plan"]
        ),
        "stage1_5_findings_resolution": copy.deepcopy(
            sections["stage1_5_findings_resolution"]
        ),
        "lock1_approval_state_machine": copy.deepcopy(
            sections["lock1_approval_state_machine"]
        ),
    }
    return contract


def compute_protocol_v2_1_digest(contract: Mapping[str, Any]) -> str:
    """Canonical SHA-256 digest over sorted-key UTF-8 JSON.

    Excludes top-level ``protocol_v2_1_sha256`` and ``generated_at_utc`` so
    the digest is stable across generation timestamps and self-hashing.
    """
    if not isinstance(contract, Mapping):
        raise TypeError("contract must be a mapping")
    payload: dict[str, Any] = {}
    for key, value in contract.items():
        if not isinstance(key, str):
            raise TypeError("contract keys must be strings")
        if key in _DIGEST_EXCLUDED_KEYS:
            continue
        payload[key] = value
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_protocol_v2_1_amendment(
    *,
    window_start_utc: str = DEFAULT_WINDOW_START_UTC_V2_1,
    generated_at_utc: str | None = None,
    frozen_population_manifest_path: Path | str | None = None,
) -> dict[str, Any]:
    """Build the deterministic Protocol v2.1 amendment contract.

    Only the temporal lower-bound window is parameterized among the frozen
    candidate windows (default ``2015-01-01T00:00:00Z``). Every non-temporal
    invariant is inherited verbatim from the canonical Protocol v2 contract.
    All claim flags remain False; Lock-1/vault existence fields remain False.
    """
    window = _validate_window_start_utc_v2_1(window_start_utc)
    if generated_at_utc is None:
        timestamp = _now_utc()
    else:
        if (
            not isinstance(generated_at_utc, str)
            or not generated_at_utc.strip()
        ):
            raise ValueError("generated_at_utc must be a non-empty string")
        timestamp = generated_at_utc
    manifest_sha, manifest_bytes = (
        _resolve_frozen_population_manifest_binding(
            frozen_population_manifest_path
        )
    )
    contract = _build_contract_payload(
        window_start_utc=window,
        generated_at_utc=timestamp,
        frozen_manifest_sha256=manifest_sha,
        frozen_manifest_bytes=manifest_bytes,
    )
    contract["protocol_v2_1_sha256"] = compute_protocol_v2_1_digest(
        contract
    )
    return contract


# ---------------------------------------------------------------------------
# Fail-closed validator helpers
# ---------------------------------------------------------------------------


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _expect_exact(
    errors: list[str],
    container: Mapping[str, Any],
    prefix: str,
    key: str,
    expected: Any,
) -> None:
    path = f"{prefix}.{key}" if prefix else key
    if key not in container:
        errors.append(f"{path}: missing")
        return
    value = container[key]
    if expected is None:
        if value is not None:
            errors.append(f"{path}: expected None, got {value!r}")
        return
    if isinstance(expected, bool):
        if value is not expected:
            errors.append(f"{path}: expected {expected!r}, got {value!r}")
        return
    if isinstance(expected, int):
        if not _is_integer(value) or value != expected:
            errors.append(f"{path}: expected {expected!r}, got {value!r}")
        return
    if isinstance(expected, float):
        if not _is_finite_number(value) or float(value) != expected:
            errors.append(f"{path}: expected {expected!r}, got {value!r}")
        return
    if isinstance(expected, str):
        if not isinstance(value, str) or value != expected:
            errors.append(f"{path}: expected {expected!r}, got {value!r}")
        return
    if isinstance(expected, (list, tuple)):
        if not isinstance(value, (list, tuple)) or list(value) != list(
            expected
        ):
            errors.append(
                f"{path}: expected {list(expected)!r}, got {value!r}"
            )
        return
    if value != expected:
        errors.append(f"{path}: expected {expected!r}, got {value!r}")


def _expect_exact_keys(
    errors: list[str],
    mapping: Mapping[str, Any],
    prefix: str,
    expected_keys: Sequence[str],
) -> None:
    expected_set = set(expected_keys)
    for key in sorted(expected_set):
        if key not in mapping:
            path = f"{prefix}.{key}" if prefix else key
            errors.append(f"{path}: missing")
    actual_keys = set(mapping.keys())
    extra = actual_keys - expected_set
    for key in sorted(extra, key=lambda item: str(item)):
        path = f"{prefix}.{key}" if prefix else str(key)
        errors.append(f"{path}: unexpected key")


def _validate_expected_structure(
    errors: list[str],
    path: str,
    actual: Any,
    expected: Any,
) -> None:
    """Recursively require exact canonical structure and deterministic values."""
    if isinstance(expected, Mapping):
        if not isinstance(actual, Mapping):
            errors.append(
                f"{path}: must be a mapping, got {type(actual).__name__}"
            )
            return
        _expect_exact_keys(errors, actual, path, list(expected.keys()))
        for key in expected:
            if key in actual:
                child = f"{path}.{key}" if path else str(key)
                _validate_expected_structure(
                    errors, child, actual[key], expected[key]
                )
        return
    if isinstance(expected, (list, tuple)):
        if not isinstance(actual, (list, tuple)):
            errors.append(
                f"{path}: expected list, got {type(actual).__name__}"
            )
            return
        if len(actual) != len(expected):
            errors.append(
                f"{path}: expected {len(expected)} items, "
                f"got {len(actual)}"
            )
        for index, expected_item in enumerate(expected):
            if index >= len(actual):
                break
            _validate_expected_structure(
                errors,
                f"{path}[{index}]",
                actual[index],
                expected_item,
            )
        return
    if expected is None:
        if actual is not None:
            errors.append(f"{path}: expected None, got {actual!r}")
        return
    if isinstance(expected, bool):
        if actual is not expected:
            errors.append(f"{path}: expected {expected!r}, got {actual!r}")
        return
    if isinstance(expected, int):
        if not _is_integer(actual) or actual != expected:
            errors.append(f"{path}: expected {expected!r}, got {actual!r}")
        return
    if isinstance(expected, float):
        if not _is_finite_number(actual):
            errors.append(
                f"{path}: expected finite number {expected!r}, "
                f"got {actual!r}"
            )
            return
        tolerance = (
            1e-4
            if path.endswith("_percent_points")
            else 1e-7 * max(1.0, abs(expected))
        )
        if abs(float(actual) - expected) > tolerance:
            errors.append(
                f"{path}: expected {expected!r} (tolerance {tolerance!r}), "
                f"got {actual!r}"
            )
        return
    if isinstance(expected, str):
        if not isinstance(actual, str) or actual != expected:
            errors.append(f"{path}: expected {expected!r}, got {actual!r}")
        return
    if actual != expected:
        errors.append(f"{path}: expected {expected!r}, got {actual!r}")


def validate_protocol_v2_1_amendment(contract: Any) -> dict[str, Any]:
    """Fail-closed validator for the Sealed-R5 Protocol v2.1 amendment.

    Returns ``{"valid": bool, "errors": list[str], "digest_verified": bool}``
    and never raises on malformed contract content. Any weakened threshold,
    temporal-window violation, governance change, mandate relaxation,
    Option A binding tamper, claim-flag true value, or digest mismatch makes
    the contract invalid even when an attacker recomputes the digest.
    """
    errors: list[str] = []
    digest_verified = False
    if not isinstance(contract, Mapping):
        return {
            "valid": False,
            "errors": ["contract: must be a mapping"],
            "digest_verified": False,
        }
    if any(not isinstance(key, str) for key in contract.keys()):
        return {
            "valid": False,
            "errors": ["contract: keys must all be strings"],
            "digest_verified": False,
        }

    expected_generated = "2000-01-01T00:00:00Z"
    generated_at = contract.get("generated_at_utc")
    if isinstance(generated_at, str) and _UTC_TIMESTAMP_RE.fullmatch(
        generated_at
    ):
        expected_generated = generated_at
    else:
        errors.append(
            "generated_at_utc: missing or invalid UTC timestamp "
            f"(got {generated_at!r})"
        )

    expected_window = DEFAULT_WINDOW_START_UTC_V2_1
    temporal_policy = contract.get("temporal_window_policy")
    if not isinstance(temporal_policy, Mapping):
        errors.append("temporal_window_policy: missing or not a mapping")
    else:
        window_start = temporal_policy.get("window_start_utc")
        if not isinstance(window_start, str):
            errors.append(
                "temporal_window_policy.window_start_utc: expected UTC "
                f"timestamp string, got {window_start!r}"
            )
        else:
            match = _WINDOW_START_RE.fullmatch(window_start)
            if match is None:
                errors.append(
                    "temporal_window_policy.window_start_utc: invalid "
                    f"format {window_start!r}"
                )
            elif match.group(1) not in ALLOWED_CANDIDATE_WINDOWS_V2_1:
                errors.append(
                    "temporal_window_policy.window_start_utc: date not in "
                    "allowed candidate windows "
                    f"{ALLOWED_CANDIDATE_WINDOWS_V2_1}, got "
                    f"{window_start!r}"
                )
            else:
                expected_window = window_start

    # Explicit governance checks (also enforced by expected-structure compare).
    _expect_exact(errors, contract, "", "schema_id", SCHEMA_ID)
    _expect_exact(errors, contract, "", "protocol_version", PROTOCOL_VERSION)
    _expect_exact(errors, contract, "", "stage", STAGE)
    _expect_exact(
        errors,
        contract,
        "",
        "status",
        STATUS_DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL,
    )
    _expect_exact(
        errors,
        contract,
        "",
        "parent_protocol_v2_sha256",
        PARENT_PROTOCOL_V2_SHA256,
    )
    _expect_exact(
        errors, contract, "", "amendment_scope", AMENDMENT_SCOPE
    )
    _expect_exact(
        errors,
        contract,
        "",
        "non_temporal_invariants_unchanged",
        True,
    )
    _expect_exact(errors, contract, "", "locked_v1_exists", False)
    _expect_exact(errors, contract, "", "vault_sealed", False)
    _expect_exact(
        errors, contract, "", "stage2_training_authorized", False
    )
    _expect_exact(errors, contract, "", "G4_STATUS", G4_STATUS)
    _expect_exact(errors, contract, "", "G6_STATUS", G6_STATUS)
    _expect_exact(
        errors,
        contract,
        "",
        "STAGE2_TRAINING_AUTHORIZED",
        STAGE2_TRAINING_AUTHORIZED,
    )
    _expect_exact(
        errors,
        contract,
        "",
        "require_lock1_freeze_before_r41_training",
        True,
    )
    _expect_exact(
        errors, contract, "", "single_shot_lock2_auto_demotion", True
    )
    _expect_exact(
        errors,
        contract,
        "",
        "single_shot_lock2_auto_demotion_target",
        SINGLE_SHOT_LOCK2_AUTO_DEMOTION_TARGET,
    )
    claim_flags = contract.get("claim_flags")
    if not isinstance(claim_flags, Mapping):
        errors.append("claim_flags: missing or not a mapping")
    else:
        _expect_exact_keys(
            errors, claim_flags, "claim_flags", list(CLAIM_FLAGS.keys())
        )
        for key in CLAIM_FLAGS:
            if key in claim_flags and claim_flags[key] is not False:
                errors.append(
                    f"claim_flags.{key}: must be False, got "
                    f"{claim_flags[key]!r}"
                )

    # Full canonical expected-structure comparison (catches every weakening
    # or silent extra/missing knob, even with attacker-recomputed digest).
    try:
        expected = _build_contract_payload(
            window_start_utc=expected_window,
            generated_at_utc=expected_generated,
            frozen_manifest_sha256=FROZEN_POPULATION_MANIFEST_SHA256,
            frozen_manifest_bytes=FROZEN_POPULATION_MANIFEST_BYTES,
        )
        expected["protocol_v2_1_sha256"] = compute_protocol_v2_1_digest(
            expected
        )
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive
        errors.append(f"contract: expected payload build failed: {exc}")
    else:
        _validate_expected_structure(errors, "", contract, expected)

    digest = contract.get("protocol_v2_1_sha256")
    if not isinstance(digest, str) or not _SHA256_HEX_RE.fullmatch(digest):
        errors.append(
            "protocol_v2_1_sha256: missing or invalid SHA-256 digest"
        )
    else:
        try:
            computed = compute_protocol_v2_1_digest(contract)
        except (TypeError, ValueError) as exc:
            errors.append(
                f"protocol_v2_1_sha256: digest computation error: {exc}"
            )
        else:
            digest_verified = hmac.compare_digest(digest, computed)
            if not digest_verified:
                errors.append(
                    "protocol_v2_1_sha256: digest mismatch against "
                    "canonical contract payload"
                )

    # Deduplicate while preserving deterministic first-seen order.
    unique_errors: list[str] = []
    seen: set[str] = set()
    for error in errors:
        if error not in seen:
            seen.add(error)
            unique_errors.append(error)
    return {
        "valid": not unique_errors and digest_verified,
        "errors": unique_errors,
        "digest_verified": digest_verified,
    }


def assert_valid_protocol_v2_1_amendment(contract: Any) -> None:
    """Raise ``ValueError`` if the Protocol v2.1 amendment is invalid."""
    result = validate_protocol_v2_1_amendment(contract)
    if not result["valid"]:
        details = "; ".join(result["errors"]) or "unknown_validation_error"
        raise ValueError(
            "Sealed-R5 Protocol v2.1 amendment validation failed "
            f"(digest_verified={result['digest_verified']}): {details}"
        )


# ---------------------------------------------------------------------------
# Lock-1 3-state cluster-count gate bound to the validated v2.1 contract
# ---------------------------------------------------------------------------


def classify_lock1_cluster_count_status_v2_1(
    n_independent_clusters: int,
    *,
    contract: Mapping[str, Any] | object = _MISSING,
    hard_min: int | None = None,
    target: int | None = None,
) -> dict[str, Any]:
    """Classify independent cluster count against the validated v2.1 contract.

    Callers cannot lower the target (150) or hard minimum (100); legacy
    threshold arguments may only confirm the validated contract values.
    Sealing is always ``False`` while the contract remains a draft amendment.
    """
    if contract is _MISSING:
        contract = build_protocol_v2_1_amendment(
            generated_at_utc="2000-01-01T00:00:00Z"
        )
    if not isinstance(contract, Mapping):
        raise ValueError("a Protocol v2.1 contract mapping is required")
    assert_valid_protocol_v2_1_amendment(contract)
    cohort = contract["cohort_diversity_contract"]
    hard = cohort["hard_min_independent_clusters"]
    goal = cohort["target_independent_clusters"]
    for name, supplied, expected in (
        ("hard_min", hard_min, hard),
        ("target", target, goal),
    ):
        if supplied is not None and (
            not _is_integer(supplied) or supplied != expected
        ):
            raise ValueError(
                f"{name} conflicts with the validated Protocol v2.1 contract"
            )
    if not _is_integer(n_independent_clusters) or (
        n_independent_clusters < 0
    ):
        raise ValueError(
            "n_independent_clusters must be a non-negative integer"
        )
    n = int(n_independent_clusters)
    if n < hard:
        status = v2.LOCK1_STATE_BLOCKED_HARD_MIN_NOT_MET
        reason = (
            f"n_independent_clusters={n} < hard_min={hard}; Lock-1 is "
            "blocked and must not be sealed or weakened"
        )
        requires_amendment = False
    elif n < goal:
        status = v2.LOCK1_STATE_HARD_MIN_MET_TARGET_NOT_MET
        reason = (
            f"hard_min={hard} <= n_independent_clusters={n} < target={goal}; "
            "hard minimum is met but target is not, so Lock-1 remains "
            "blocked unless an explicit owner-approved protocol amendment "
            "with a new digest is pre-registered"
        )
        requires_amendment = True
    else:
        status = v2.LOCK1_STATE_TARGET_MET_PENDING_OTHER_GATES
        reason = (
            f"n_independent_clusters={n} >= target={goal}; cluster-count "
            "gate passed but Lock-1 sealing remains disallowed while this "
            "v2.1 contract is a draft and until all other PoseBusters, "
            "leakage, provenance, and owner gates pass"
        )
        requires_amendment = False
    return {
        "n_independent_clusters": n,
        "hard_min": hard,
        "target": goal,
        "hard_min_independent_clusters": hard,
        "target_independent_clusters": goal,
        "status": status,
        "lock1_sealing_allowed": False,
        "cluster_count_gate_passed": n >= goal,
        "requires_protocol_amendment_with_new_digest": requires_amendment,
        "pending_other_gates": (
            list(v2.LOCK1_PENDING_OTHER_GATES) if n >= goal else []
        ),
        "reason": reason,
        "protocol_v2_1_sha256": contract["protocol_v2_1_sha256"],
        "parent_protocol_v2_sha256": contract["parent_protocol_v2_sha256"],
        "contract_status": contract["status"],
    }


# ---------------------------------------------------------------------------
# Frozen 1,801-candidate / 479-preliminary-cluster population freeze summary
# ---------------------------------------------------------------------------


def _canonical_compact_json(obj: Any) -> str:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _compute_component_sha256(preliminary_clusters: Any) -> str:
    return hashlib.sha256(
        _canonical_compact_json(preliminary_clusters).encode("utf-8")
    ).hexdigest()


def _validate_manifest_for_freeze(manifest: Any) -> dict[str, Any]:
    if not isinstance(manifest, Mapping):
        raise ValueError("frozen population manifest must be a JSON object")
    required_top = {
        "schema_id",
        "window",
        "window_start_utc",
        "window_end_utc",
        "reference_scope",
        "rule",
        "option_a_evidence_sha256",
        "component_sha256",
        "n_entries",
        "n_preliminary_clusters",
        "preliminary_clusters",
        "entries",
    }
    missing = sorted(required_top - set(manifest.keys()))
    if missing:
        raise ValueError(
            f"frozen population manifest missing keys: {missing}"
        )
    if manifest["schema_id"] != FROZEN_POPULATION_MANIFEST_SCHEMA_ID:
        raise ValueError(
            "unexpected frozen population manifest schema_id: "
            f"{manifest['schema_id']!r}"
        )
    if manifest["window"] != OPTION_A_WINDOW:
        raise ValueError(
            f"unexpected frozen population window: {manifest['window']!r}"
        )
    if manifest["window_start_utc"] != DEFAULT_WINDOW_START_UTC_V2_1:
        raise ValueError(
            "unexpected frozen population window_start_utc: "
            f"{manifest['window_start_utc']!r}"
        )
    if manifest["window_end_utc"] != WINDOW_END_UTC_V2_1:
        raise ValueError(
            "unexpected frozen population window_end_utc: "
            f"{manifest['window_end_utc']!r}"
        )
    if manifest["reference_scope"] != OPTION_A_REFERENCE_SCOPE:
        raise ValueError(
            "unexpected frozen population reference_scope: "
            f"{manifest['reference_scope']!r}"
        )
    if manifest["rule"] != OPTION_A_RULE:
        raise ValueError(
            f"unexpected frozen population rule: {manifest['rule']!r}"
        )
    if manifest["option_a_evidence_sha256"] != OPTION_A_EVIDENCE_SHA256:
        raise ValueError(
            "frozen population manifest option_a_evidence_sha256 mismatch"
        )
    entries = manifest["entries"]
    clusters = manifest["preliminary_clusters"]
    if not isinstance(entries, list) or not isinstance(clusters, list):
        raise ValueError(
            "frozen population manifest entries/preliminary_clusters must "
            "be lists"
        )
    if (
        not _is_integer(manifest["n_entries"])
        or manifest["n_entries"] != EXPECTED_FROZEN_N_ENTRIES
        or manifest["n_entries"] != len(entries)
    ):
        raise ValueError(
            "frozen population n_entries denominator mismatch: "
            f"declared={manifest['n_entries']!r}, actual={len(entries)}"
        )
    if (
        not _is_integer(manifest["n_preliminary_clusters"])
        or manifest["n_preliminary_clusters"]
        != EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS
        or manifest["n_preliminary_clusters"] != len(clusters)
    ):
        raise ValueError(
            "frozen population n_preliminary_clusters denominator mismatch: "
            f"declared={manifest['n_preliminary_clusters']!r}, "
            f"actual={len(clusters)}"
        )
    computed_component = _compute_component_sha256(clusters)
    if (
        manifest["component_sha256"] != computed_component
        or manifest["component_sha256"] != OPTION_A_COMPONENT_SHA256
    ):
        raise ValueError(
            "frozen population component_sha256 mismatch: manifest="
            f"{manifest['component_sha256']!r}, computed="
            f"{computed_component!r}, Option A="
            f"{OPTION_A_COMPONENT_SHA256!r}"
        )
    return manifest


def build_population_freeze_summary(
    manifest_path: Path | str | None = None,
    *,
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    """Build the compact frozen 1,801-candidate / 479-cluster summary JSON."""
    path = (
        Path(manifest_path)
        if manifest_path is not None
        else DEFAULT_FROZEN_POPULATION_MANIFEST_PATH
    )
    raw = path.read_bytes()
    manifest_sha = hashlib.sha256(raw).hexdigest()
    manifest_bytes = len(raw)
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            f"frozen population manifest is not valid JSON: {exc}"
        ) from exc
    manifest = _validate_manifest_for_freeze(manifest)
    if generated_at_utc is None:
        timestamp = _now_utc()
    else:
        if (
            not isinstance(generated_at_utc, str)
            or not generated_at_utc.strip()
        ):
            raise ValueError("generated_at_utc must be a non-empty string")
        timestamp = generated_at_utc

    entries = manifest["entries"]
    clusters = manifest["preliminary_clusters"]

    pdb_ids_by_year: dict[str, list[str]] = defaultdict(list)
    seen_pdb_ids: set[str] = set()
    cluster_members_by_id: dict[str, list[str]] = {}
    for cluster in clusters:
        if not isinstance(cluster, Mapping):
            raise ValueError("preliminary cluster must be a mapping")
        for key in ("cluster_id", "members", "size"):
            if key not in cluster:
                raise ValueError(
                    f"preliminary cluster missing key: {key}"
                )
        cluster_id = cluster["cluster_id"]
        members = cluster["members"]
        size = cluster["size"]
        if not isinstance(cluster_id, str) or not cluster_id:
            raise ValueError("preliminary cluster_id must be non-empty")
        if cluster_id in cluster_members_by_id:
            raise ValueError(f"duplicate preliminary cluster_id: {cluster_id}")
        if not isinstance(members, list) or not all(
            isinstance(member, str) and member for member in members
        ):
            raise ValueError(
                f"preliminary cluster {cluster_id} members invalid"
            )
        if not _is_integer(size) or size != len(members):
            raise ValueError(
                f"preliminary cluster {cluster_id} size mismatch"
            )
        if len(set(members)) != len(members):
            raise ValueError(
                f"preliminary cluster {cluster_id} has duplicate members"
            )
        cluster_members_by_id[cluster_id] = list(members)

    member_to_cluster: dict[str, str] = {}
    ccd_counts: Counter[str] = Counter()
    standard_true_counts: Counter[str] = Counter()
    standard_false_counts: Counter[str] = Counter()
    source_provenance_counts: Counter[str] = Counter()
    flag_combinations: Counter[tuple[str, ...]] = Counter()
    year_counts_counter: Counter[int] = Counter()

    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError("entry must be a mapping")
        required_entry = {
            "pdb_id",
            "year",
            "preliminary_cluster_id",
            "preliminary_cluster_size",
            "initial_release_date",
            "chosen_ligand",
            "source_flags",
        }
        missing_entry = sorted(required_entry - set(entry.keys()))
        if missing_entry:
            raise ValueError(
                f"entry missing keys {missing_entry}: {entry.get('pdb_id')!r}"
            )
        pdb_id = entry["pdb_id"]
        if not isinstance(pdb_id, str) or not pdb_id:
            raise ValueError("entry pdb_id must be a non-empty string")
        if pdb_id in seen_pdb_ids:
            raise ValueError(f"duplicate PDB ID in frozen manifest: {pdb_id}")
        seen_pdb_ids.add(pdb_id)
        year = entry["year"]
        if not _is_integer(year) or year not in EXPECTED_FROZEN_YEARS:
            raise ValueError(f"invalid entry year for {pdb_id}: {year!r}")
        release_date = entry["initial_release_date"]
        if (
            not isinstance(release_date, str)
            or not release_date.startswith(f"{year:04d}-")
            or not (
                "2015-01-01T00:00:00Z"
                <= release_date
                <= WINDOW_END_UTC_V2_1
            )
        ):
            raise ValueError(
                f"entry release date/year mismatch for {pdb_id}: "
                f"{release_date!r} / {year}"
            )
        cluster_id = entry["preliminary_cluster_id"]
        if cluster_id not in cluster_members_by_id:
            raise ValueError(
                f"entry {pdb_id} references unknown preliminary cluster "
                f"{cluster_id!r}"
            )
        if pdb_id not in cluster_members_by_id[cluster_id]:
            raise ValueError(
                f"entry {pdb_id} not in preliminary cluster {cluster_id}"
            )
        if pdb_id in member_to_cluster:
            raise ValueError(
                f"entry {pdb_id} appears in multiple clusters"
            )
        member_to_cluster[pdb_id] = cluster_id
        cluster_size = entry["preliminary_cluster_size"]
        if (
            not _is_integer(cluster_size)
            or cluster_size != len(cluster_members_by_id[cluster_id])
        ):
            raise ValueError(
                f"entry {pdb_id} preliminary_cluster_size mismatch"
            )
        chosen_ligand = entry["chosen_ligand"]
        if not isinstance(chosen_ligand, Mapping):
            raise ValueError(f"entry {pdb_id} chosen_ligand invalid")
        ccd = chosen_ligand.get("ccd")
        if not isinstance(ccd, str) or not ccd:
            raise ValueError(
                f"entry {pdb_id} chosen_ligand.ccd missing or invalid"
            )
        ccd_counts[ccd] += 1
        source_flags = entry["source_flags"]
        if not isinstance(source_flags, Mapping):
            raise ValueError(f"entry {pdb_id} source_flags invalid")
        if "source" in source_flags:
            source_value = source_flags["source"]
            if not isinstance(source_value, str) or not source_value:
                raise ValueError(
                    f"entry {pdb_id} source_flags.source invalid"
                )
            if (
                set(source_flags.keys()) - {"source"}
                or len(source_flags) != 1
            ):
                raise ValueError(
                    f"entry {pdb_id} source provenance flags inconsistent"
                )
            source_provenance_counts[source_value] += 1
            flag_combinations[("source",)] += 1
        else:
            if set(source_flags.keys()) != set(STANDARD_OVERLAP_FLAG_KEYS):
                raise ValueError(
                    f"entry {pdb_id} standard source flags key mismatch"
                )
            true_flags: list[str] = []
            for flag_key in STANDARD_OVERLAP_FLAG_KEYS:
                value = source_flags[flag_key]
                if not isinstance(value, bool):
                    raise ValueError(
                        f"entry {pdb_id} source_flags.{flag_key} not bool"
                    )
                if value:
                    standard_true_counts[flag_key] += 1
                    true_flags.append(flag_key)
                else:
                    standard_false_counts[flag_key] += 1
            flag_combinations[tuple(sorted(true_flags))] += 1
        pdb_ids_by_year[str(year)].append(pdb_id)
        year_counts_counter[year] += 1

    if set(member_to_cluster) != seen_pdb_ids:
        raise ValueError(
            "frozen population cluster membership/entry denominator mismatch"
        )
    if len(seen_pdb_ids) != EXPECTED_FROZEN_N_ENTRIES:
        raise ValueError("frozen population PDB ID count mismatch")

    year_counts = {
        str(year): int(year_counts_counter.get(year, 0))
        for year in EXPECTED_FROZEN_YEARS
    }
    if year_counts != EXPECTED_FROZEN_YEAR_COUNTS:
        raise ValueError(
            "frozen population year counts mismatch: "
            f"expected {EXPECTED_FROZEN_YEAR_COUNTS}, got {year_counts}"
        )
    for year_key in year_counts:
        pdb_ids_by_year[year_key].sort()

    cluster_size_histogram = {
        str(size): int(count)
        for size, count in sorted(
            Counter(cluster["size"] for cluster in clusters).items()
        )
    }
    if cluster_size_histogram != EXPECTED_FROZEN_CLUSTER_SIZE_HISTOGRAM:
        raise ValueError(
            "frozen population cluster size histogram mismatch: expected "
            f"{EXPECTED_FROZEN_CLUSTER_SIZE_HISTOGRAM}, got "
            f"{cluster_size_histogram}"
        )

    sum_year_counts = sum(year_counts.values())
    sum_members = sum(len(cluster["members"]) for cluster in clusters)
    sum_pdb_ids_by_year = sum(
        len(ids) for ids in pdb_ids_by_year.values()
    )
    sum_histogram_clusters = sum(cluster_size_histogram.values())
    sum_k_times_count_k = sum(
        int(size) * int(count)
        for size, count in cluster_size_histogram.items()
    )
    sum_ccd_counts = sum(ccd_counts.values())
    standard_overlap_entries = sum(
        1
        for entry in entries
        if "source" not in entry["source_flags"]
    )
    source_only_entries = sum(
        1 for entry in entries if "source" in entry["source_flags"]
    )
    any_standard_overlap = sum(
        1
        for entry in entries
        if "source" not in entry["source_flags"]
        and any(entry["source_flags"].values())
    )
    conserved = (
        EXPECTED_FROZEN_N_ENTRIES
        == sum_year_counts
        == sum_members
        == sum_pdb_ids_by_year
        == sum_k_times_count_k
        == sum_ccd_counts
        == len(seen_pdb_ids)
        and EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS
        == len(clusters)
        == sum_histogram_clusters
        and sum_histogram_clusters
        == sum(cluster_size_histogram.values())
        and sum_k_times_count_k == sum_members
    )
    if not conserved:
        raise ValueError(
            "frozen population denominator conservation failed: "
            f"entries={sum_year_counts}, members={sum_members}, "
            f"k*count={sum_k_times_count_k}, clusters="
            f"{sum_histogram_clusters}"
        )
    if standard_overlap_entries + source_only_entries != len(entries):
        raise ValueError("source_flags partition denominator mismatch")

    flag_combination_rows = [
        {"flags": list(flags), "count": int(count)}
        for flags, count in sorted(
            flag_combinations.items(), key=lambda item: (-item[1], item[0])
        )
    ]

    selected_sorted_ccd = sorted(
        ccd_counts.items(), key=lambda item: (-item[1], item[0])
    )
    return {
        "schema_id": POPULATION_FREEZE_SCHEMA_ID,
        "status": STATUS_DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL,
        "generated_at_utc": timestamp,
        "source_manifest": {
            "path": str(path),
            "sha256": manifest_sha,
            "bytes": manifest_bytes,
            "schema_id": manifest["schema_id"],
            "window": manifest["window"],
            "window_start_utc": manifest["window_start_utc"],
            "window_end_utc": manifest["window_end_utc"],
            "reference_scope": manifest["reference_scope"],
            "rule": manifest["rule"],
            "option_a_evidence_sha256": (
                manifest["option_a_evidence_sha256"]
            ),
            "component_sha256": manifest["component_sha256"],
            "raw_sequences_committed": False,
            "raw_structures_committed": False,
        },
        "n_entries": EXPECTED_FROZEN_N_ENTRIES,
        "n_preliminary_clusters": (
            EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS
        ),
        "n_clusters": EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS,
        "n_pdb_ids": EXPECTED_FROZEN_N_ENTRIES,
        "frozen_population_manifest_sha256": manifest_sha,
        "frozen_population_manifest_bytes": manifest_bytes,
        "manifest_sha256": manifest_sha,
        "manifest_bytes": manifest_bytes,
        "component_sha256": manifest["component_sha256"],
        "preliminary_cluster_size_histogram": cluster_size_histogram,
        "pdb_ids_by_year": {
            str(year): pdb_ids_by_year[str(year)]
            for year in EXPECTED_FROZEN_YEARS
        },
        "year_counts": year_counts,
        "preliminary_clusters": {
            "n_clusters": EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS,
            "n_entries": EXPECTED_FROZEN_N_ENTRIES,
            "component_sha256": manifest["component_sha256"],
            "component_digest_definition": (
                "sha256(canonical compact sorted-key JSON of the manifest "
                "preliminary_clusters list of {cluster_id,members,size})"
            ),
            "size_histogram": cluster_size_histogram,
            "size_histogram_clusters_total": sum_histogram_clusters,
            "size_histogram_entries_total": sum_k_times_count_k,
        },
        "chosen_ligand_ccd_counts": {
            ccd: int(count) for ccd, count in selected_sorted_ccd
        },
        "chosen_ligand_ccd_summary": {
            "n_distinct_ccd": len(ccd_counts),
            "total_entries": int(sum_ccd_counts),
            "max_count": int(selected_sorted_ccd[0][1]),
            "top_ccd": selected_sorted_ccd[0][0],
            "top_ccd_count": int(selected_sorted_ccd[0][1]),
        },
        "source_flags_breakdown": {
            "n_entries_total": len(entries),
            "n_entries_with_standard_overlap_flags": (
                standard_overlap_entries
            ),
            "n_entries_with_source_provenance_only": (
                source_only_entries
            ),
            "standard_overlap_flag_true_counts": {
                key: int(standard_true_counts.get(key, 0))
                for key in STANDARD_OVERLAP_FLAG_KEYS
            },
            "standard_overlap_flag_false_counts": {
                key: int(standard_false_counts.get(key, 0))
                for key in STANDARD_OVERLAP_FLAG_KEYS
            },
            "existing_local_cache_overlap_counts": {
                **{
                    key: int(standard_true_counts.get(key, 0))
                    for key in STANDARD_OVERLAP_FLAG_KEYS
                },
                "any_standard_overlap_flag": int(any_standard_overlap),
            },
            "source_provenance_counts": {
                key: int(value)
                for key, value in sorted(
                    source_provenance_counts.items()
                )
            },
            "flag_combinations": flag_combination_rows,
        },
        "denominator_conservation_contract": {
            "expected_n_entries": EXPECTED_FROZEN_N_ENTRIES,
            "expected_n_preliminary_clusters": (
                EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS
            ),
            "sum_year_counts": int(sum_year_counts),
            "sum_pdb_ids_by_year": int(sum_pdb_ids_by_year),
            "sum_preliminary_cluster_member_counts": int(sum_members),
            "sum_cluster_size_histogram_clusters": int(
                sum_histogram_clusters
            ),
            "sum_cluster_size_k_times_count_k": int(
                sum_k_times_count_k
            ),
            "sum_chosen_ligand_ccd_counts": int(sum_ccd_counts),
            "equation": (
                "1801 = sum(year_counts) = sum(k * count_k) = "
                "sum(preliminary_cluster_members)"
            ),
            "conserved": True,
        },
        "mirror_absent_v1_v2_guards": {
            "locked_v1_exists": False,
            "vault_sealed": False,
            "G4_STATUS": G4_STATUS,
            "G6_STATUS": G6_STATUS,
            "STAGE2_TRAINING_AUTHORIZED": False,
            "claim_flags": dict(CLAIM_FLAGS),
            "mmcif_downloads": 0,
            "docking_runs_executed": 0,
            "model_inferences_executed": 0,
            "rmsd_evaluations_executed": 0,
            "gpu_jobs_executed": 0,
            "stage2_training_authorized": False,
        },
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "STAGE2_TRAINING_AUTHORIZED": STAGE2_TRAINING_AUTHORIZED,
        "stage2_training_authorized": STAGE2_TRAINING_AUTHORIZED,
        "locked_v1_exists": LOCKED_V1_EXISTS,
        "vault_sealed": VAULT_SEALED,
        "claim_flags": dict(CLAIM_FLAGS),
        "raw_sequences_committed": False,
        "raw_structures_committed": False,
    }


def validate_population_freeze_summary(summary: Any) -> dict[str, Any]:
    """Fail-closed validator for the committed population freeze summary."""
    errors: list[str] = []
    if not isinstance(summary, Mapping):
        return {
            "valid": False,
            "errors": ["summary: must be a mapping"],
        }
    _expect_exact(
        errors, summary, "", "schema_id", POPULATION_FREEZE_SCHEMA_ID
    )
    _expect_exact(
        errors,
        summary,
        "",
        "status",
        STATUS_DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL,
    )
    _expect_exact(
        errors,
        summary,
        "",
        "n_entries",
        EXPECTED_FROZEN_N_ENTRIES,
    )
    _expect_exact(
        errors,
        summary,
        "",
        "n_preliminary_clusters",
        EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS,
    )
    _expect_exact(
        errors,
        summary,
        "",
        "n_clusters",
        EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS,
    )
    _expect_exact(errors, summary, "", "n_pdb_ids", 1801)
    for key in (
        "frozen_population_manifest_sha256",
        "manifest_sha256",
    ):
        _expect_exact(
            errors,
            summary,
            "",
            key,
            FROZEN_POPULATION_MANIFEST_SHA256,
        )
    for key in ("frozen_population_manifest_bytes", "manifest_bytes"):
        _expect_exact(
            errors,
            summary,
            "",
            key,
            FROZEN_POPULATION_MANIFEST_BYTES,
        )
    _expect_exact(
        errors,
        summary,
        "",
        "component_sha256",
        OPTION_A_COMPONENT_SHA256,
    )
    _expect_exact(
        errors, summary, "", "raw_sequences_committed", False
    )
    _expect_exact(
        errors, summary, "", "raw_structures_committed", False
    )
    _expect_exact(errors, summary, "", "G4_STATUS", "BLOCKED")
    _expect_exact(errors, summary, "", "G6_STATUS", "BLOCKED")
    _expect_exact(
        errors, summary, "", "STAGE2_TRAINING_AUTHORIZED", False
    )
    _expect_exact(errors, summary, "", "stage2_training_authorized", False)
    _expect_exact(errors, summary, "", "locked_v1_exists", False)
    _expect_exact(errors, summary, "", "vault_sealed", False)
    summary_claim_flags = summary.get("claim_flags")
    if not isinstance(summary_claim_flags, Mapping):
        errors.append("claim_flags: missing or not a mapping")
    else:
        for key in CLAIM_FLAGS:
            if summary_claim_flags.get(key) is not False:
                errors.append(f"claim_flags.{key}: must be False")
    source = summary.get("source_manifest")
    if not isinstance(source, Mapping):
        errors.append("source_manifest: missing or not a mapping")
    else:
        _expect_exact(
            errors,
            source,
            "source_manifest",
            "sha256",
            FROZEN_POPULATION_MANIFEST_SHA256,
        )
        _expect_exact(
            errors,
            source,
            "source_manifest",
            "bytes",
            FROZEN_POPULATION_MANIFEST_BYTES,
        )
        _expect_exact(
            errors,
            source,
            "source_manifest",
            "reference_scope",
            OPTION_A_REFERENCE_SCOPE,
        )
        _expect_exact(
            errors, source, "source_manifest", "rule", OPTION_A_RULE
        )
        _expect_exact(
            errors,
            source,
            "source_manifest",
            "raw_sequences_committed",
            False,
        )
        _expect_exact(
            errors,
            source,
            "source_manifest",
            "raw_structures_committed",
            False,
        )
    year_counts = summary.get("year_counts")
    if not isinstance(year_counts, Mapping):
        errors.append("year_counts: missing or not a mapping")
    else:
        for year in EXPECTED_FROZEN_YEARS:
            key = str(year)
            expected_count = EXPECTED_FROZEN_YEAR_COUNTS[key]
            _expect_exact(
                errors, year_counts, "year_counts", key, expected_count
            )
        if sum(
            value for value in year_counts.values() if _is_integer(value)
        ) != EXPECTED_FROZEN_N_ENTRIES:
            errors.append(
                "year_counts: denominator sum must equal 1801"
            )
    pdb_ids_by_year = summary.get("pdb_ids_by_year")
    if not isinstance(pdb_ids_by_year, Mapping):
        errors.append("pdb_ids_by_year: missing or not a mapping")
    else:
        all_ids: list[str] = []
        for year in EXPECTED_FROZEN_YEARS:
            key = str(year)
            ids = pdb_ids_by_year.get(key)
            if not isinstance(ids, list) or not all(
                isinstance(item, str) and item for item in ids
            ):
                errors.append(f"pdb_ids_by_year.{key}: invalid list")
                continue
            if len(ids) != EXPECTED_FROZEN_YEAR_COUNTS[key]:
                errors.append(
                    f"pdb_ids_by_year.{key}: expected "
                    f"{EXPECTED_FROZEN_YEAR_COUNTS[key]} IDs, got "
                    f"{len(ids)}"
                )
            if ids != sorted(ids):
                errors.append(
                    f"pdb_ids_by_year.{key}: IDs must be sorted"
                )
            all_ids.extend(ids)
        if len(set(all_ids)) != EXPECTED_FROZEN_N_ENTRIES:
            errors.append(
                "pdb_ids_by_year: union must contain exactly 1,801 "
                "unique PDB IDs"
            )
    clusters = summary.get("preliminary_clusters")
    if not isinstance(clusters, Mapping):
        errors.append("preliminary_clusters: missing or not a mapping")
    else:
        _expect_exact(
            errors,
            clusters,
            "preliminary_clusters",
            "component_sha256",
            OPTION_A_COMPONENT_SHA256,
        )
        histogram = clusters.get("size_histogram")
        if not isinstance(histogram, Mapping):
            errors.append(
                "preliminary_clusters.size_histogram: missing or not a "
                "mapping"
            )
        else:
            if {
                str(k): v for k, v in histogram.items()
            } != EXPECTED_FROZEN_CLUSTER_SIZE_HISTOGRAM:
                errors.append(
                    "preliminary_clusters.size_histogram: must equal the "
                    "frozen 479-cluster histogram"
                )
            if sum(
                v for v in histogram.values() if _is_integer(v)
            ) != EXPECTED_FROZEN_N_PRELIMINARY_CLUSTERS:
                errors.append(
                    "preliminary_clusters.size_histogram: cluster count "
                    "must equal 479"
                )
            if sum(
                int(k) * v
                for k, v in histogram.items()
                if str(k).isdigit() and _is_integer(v)
            ) != EXPECTED_FROZEN_N_ENTRIES:
                errors.append(
                    "preliminary_clusters.size_histogram: entry count must "
                    "equal 1801"
                )
    ccd_counts = summary.get("chosen_ligand_ccd_counts")
    if not isinstance(ccd_counts, Mapping) or not ccd_counts:
        errors.append(
            "chosen_ligand_ccd_counts: missing or empty mapping"
        )
    elif sum(
        value for value in ccd_counts.values() if _is_integer(value)
    ) != EXPECTED_FROZEN_N_ENTRIES:
        errors.append(
            "chosen_ligand_ccd_counts: total must equal 1801"
        )
    conservation = summary.get("denominator_conservation_contract")
    if not isinstance(conservation, Mapping):
        errors.append(
            "denominator_conservation_contract: missing or not a mapping"
        )
    else:
        for key, expected_value in (
            ("expected_n_entries", 1801),
            ("expected_n_preliminary_clusters", 479),
            ("sum_year_counts", 1801),
            ("sum_pdb_ids_by_year", 1801),
            ("sum_preliminary_cluster_member_counts", 1801),
            ("sum_cluster_size_histogram_clusters", 479),
            ("sum_cluster_size_k_times_count_k", 1801),
            ("sum_chosen_ligand_ccd_counts", 1801),
        ):
            _expect_exact(
                errors,
                conservation,
                "denominator_conservation_contract",
                key,
                expected_value,
            )
        _expect_exact(
            errors,
            conservation,
            "denominator_conservation_contract",
            "conserved",
            True,
        )
    guards = summary.get("mirror_absent_v1_v2_guards")
    if not isinstance(guards, Mapping):
        errors.append(
            "mirror_absent_v1_v2_guards: missing or not a mapping"
        )
    else:
        _expect_exact(errors, guards, "mirror_absent_v1_v2_guards", "G4_STATUS", "BLOCKED")
        _expect_exact(errors, guards, "mirror_absent_v1_v2_guards", "G6_STATUS", "BLOCKED")
        _expect_exact(errors, guards, "mirror_absent_v1_v2_guards", "STAGE2_TRAINING_AUTHORIZED", False)
        _expect_exact(errors, guards, "mirror_absent_v1_v2_guards", "locked_v1_exists", False)
        _expect_exact(errors, guards, "mirror_absent_v1_v2_guards", "vault_sealed", False)
        flags = guards.get("claim_flags")
        if not isinstance(flags, Mapping):
            errors.append("mirror_absent_v1_v2_guards.claim_flags: invalid")
        else:
            for key in CLAIM_FLAGS:
                if flags.get(key) is not False:
                    errors.append(
                        f"mirror_absent_v1_v2_guards.claim_flags.{key}: "
                        "must be False"
                    )
    return {"valid": not errors, "errors": errors}


# ---------------------------------------------------------------------------
# Evidence writer / CLI
# ---------------------------------------------------------------------------


def write_evidence_json_atomic(
    path: Path, payload: Mapping[str, Any]
) -> None:
    """Atomically write canonical indented JSON evidence."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(
        f".{target.name}.tmp.{os.getpid()}"
    )
    try:
        tmp_path.write_text(
            json.dumps(payload, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(target)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Generate and self-validate the Sealed-R5 Protocol v2.1 "
            "amendment contract and frozen 1,801-candidate population "
            "summary JSONs (pure stdlib, zero-Torch, no network)."
        )
    )
    parser.add_argument(
        "--contract-output",
        type=Path,
        default=EVIDENCE_JSON,
        help="Amendment contract JSON output path.",
    )
    parser.add_argument(
        "--population-output",
        type=Path,
        default=POPULATION_FREEZE_JSON,
        help="Population freeze summary JSON output path.",
    )
    parser.add_argument(
        "--manifest-path",
        type=Path,
        default=DEFAULT_FROZEN_POPULATION_MANIFEST_PATH,
        help="Frozen 1,801-candidate manifest JSON input path.",
    )
    parser.add_argument(
        "--window-start-utc",
        default=DEFAULT_WINDOW_START_UTC_V2_1,
        help=(
            "Protocol v2.1 temporal lower bound "
            f"(default: {DEFAULT_WINDOW_START_UTC_V2_1})."
        ),
    )
    parser.add_argument(
        "--generated-at-utc",
        default=None,
        help="Optional fixed generated_at_utc timestamp for deterministic reruns.",
    )
    args = parser.parse_args(argv)

    contract = build_protocol_v2_1_amendment(
        window_start_utc=args.window_start_utc,
        generated_at_utc=args.generated_at_utc,
        frozen_population_manifest_path=args.manifest_path,
    )
    write_evidence_json_atomic(args.contract_output, contract)
    reloaded = json.loads(args.contract_output.read_text(encoding="utf-8"))
    assert_valid_protocol_v2_1_amendment(reloaded)

    population = build_population_freeze_summary(
        args.manifest_path,
        generated_at_utc=args.generated_at_utc,
    )
    write_evidence_json_atomic(args.population_output, population)
    reloaded_population = json.loads(
        args.population_output.read_text(encoding="utf-8")
    )
    population_validation = validate_population_freeze_summary(
        reloaded_population
    )
    if not population_validation["valid"]:
        raise ValueError(
            "Population freeze summary validation failed: "
            + "; ".join(population_validation["errors"])
        )

    contract_sha = hashlib.sha256(
        args.contract_output.read_bytes()
    ).hexdigest()
    population_sha = hashlib.sha256(
        args.population_output.read_bytes()
    ).hexdigest()
    summary = {
        "schema_id": reloaded["schema_id"],
        "protocol_version": reloaded["protocol_version"],
        "status": reloaded["status"],
        "protocol_v2_1_sha256": reloaded["protocol_v2_1_sha256"],
        "parent_protocol_v2_sha256": reloaded["parent_protocol_v2_sha256"],
        "contract_output": str(args.contract_output),
        "contract_bytes": args.contract_output.stat().st_size,
        "contract_file_sha256": contract_sha,
        "contract_valid": True,
        "population_output": str(args.population_output),
        "population_bytes": args.population_output.stat().st_size,
        "population_file_sha256": population_sha,
        "population_valid": True,
        "n_entries": reloaded_population["n_entries"],
        "n_preliminary_clusters": reloaded_population[
            "n_preliminary_clusters"
        ],
        "manifest_sha256": reloaded_population["source_manifest"]["sha256"],
        "manifest_bytes": reloaded_population["source_manifest"]["bytes"],
    }
    print(json.dumps(summary, sort_keys=True))
    return 0


__all__ = [
    "SCHEMA_ID",
    "PROTOCOL_VERSION",
    "STAGE",
    "STATUS_DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL",
    "POPULATION_FREEZE_SCHEMA_ID",
    "PARENT_PROTOCOL_V2_SHA256",
    "AMENDMENT_SCOPE",
    "NON_TEMPORAL_INVARIANTS_UNCHANGED",
    "CANONICAL_PROTOCOL_V2_1_SHA256",
    "DEFAULT_WINDOW_START_UTC_V2_1",
    "WINDOW_END_UTC_V2_1",
    "ALLOWED_CANDIDATE_WINDOWS_V2_1",
    "OPTION_A_EVIDENCE_PATH",
    "OPTION_A_EVIDENCE_SHA256",
    "OPTION_A_PRELIMINARY_CLUSTERS",
    "OPTION_A_CANDIDATES",
    "OPTION_A_HISTORICAL_RHO",
    "DEFAULT_FROZEN_POPULATION_MANIFEST_PATH",
    "FROZEN_POPULATION_MANIFEST_SHA256",
    "FROZEN_POPULATION_MANIFEST_BYTES",
    "CLAIM_FLAGS",
    "G4_STATUS",
    "G6_STATUS",
    "STAGE2_TRAINING_AUTHORIZED",
    "EVIDENCE_JSON",
    "POPULATION_FREEZE_JSON",
    "compute_protocol_v2_1_digest",
    "build_protocol_v2_1_amendment",
    "validate_protocol_v2_1_amendment",
    "assert_valid_protocol_v2_1_amendment",
    "classify_lock1_cluster_count_status_v2_1",
    "build_population_freeze_summary",
    "validate_population_freeze_summary",
    "write_evidence_json_atomic",
    "main",
]


if __name__ == "__main__":
    sys.exit(main())
