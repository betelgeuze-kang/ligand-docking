#!/usr/bin/env python3
"""Step 11 Stage 2.0 W2 — Sealed-R5 Protocol v2 contract & governance engine.

Pure-stdlib, zero-Torch, deterministic machine-verifiable contract for the
Sealed-R5 Protocol v2 draft. It encodes every non-weakening invariant frozen in
Protocol v1 (``docs/protocols/SEALED_R5_PREREGISTRATION.md``), resolves the
remaining Stage 1.5 methodological findings, and provides fail-closed
governance validation:

- P2-01: binding-chain-anchored 5 A heavy-atom cluster attribution with a
  deterministic biophysical tie-break and fail-closed union leakage audit over
  ALL contacting clusters for multi-cluster interfaces.
- P1-02: ONE pre-registered primary endpoint (exact two-sided McNemar vs
  ``smina --cpu 4``, alpha=0.05, no multiplicity penalty) plus a pre-registered
  secondary endpoint family with Holm-Bonferroni FWER control.
- P1-04: cluster-unit power / minimal detectable effect (MDE) grid computed by
  exact binomial enumeration over discordant pairs (N=100, 150, 180).

Governance invariants:
- status is ``DRAFT_AWAITING_OWNER_APPROVAL`` (never silently supersedes v1);
- ``locked_v1_exists = False``, ``vault_sealed = False``;
- G4/G6 remain BLOCKED and Stage 2 training remains unauthorized;
- all five claim flags remain False.

No network, no mmCIF downloads, no docking, no model training/inference, no
GPU, and no Torch dependency. All claim flags remain False.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import hmac
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist
from typing import Any, Mapping, Sequence

# ---------------------------------------------------------------------------
# Identity, paths, and governance constants
# ---------------------------------------------------------------------------

SCHEMA_ID = "betelgeuze.sealed_r5_protocol_v2_contract/1.0.0"
PROTOCOL_VERSION = "2.0.0-draft"
STAGE = "STEP11_STAGE2_SEALED_R5_PROTOCOL_V2_CONTRACT"
V1_REFERENCE_DOC = "docs/protocols/SEALED_R5_PREREGISTRATION.md"
V2_SPEC_DOC = "docs/protocols/SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md"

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

STATUS_DRAFT_AWAITING_OWNER_APPROVAL = "DRAFT_AWAITING_OWNER_APPROVAL"
SINGLE_SHOT_LOCK2_AUTO_DEMOTION_TARGET = "historical_holdout_reassessment"

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = Path(__file__).resolve().parent / "evidence"
EVIDENCE_JSON = (
    EVIDENCE_DIR / "step11_stage2_sealed_r5_protocol_v2_contract.json"
)

# ---------------------------------------------------------------------------
# Temporal window policy
# ---------------------------------------------------------------------------

DEFAULT_WINDOW_START_UTC = "2021-01-01T00:00:00Z"
WINDOW_END_UTC = None
ALLOWED_CANDIDATE_WINDOWS: list[str] = [
    "2025-01-01",
    "2024-01-01",
    "2023-01-01",
    "2022-01-01",
    "2021-01-01",
]
RCSB_RELEASE_DATE_FIELD = "rcsb_accession_info.initial_release_date"
POST_2025_MAX_INDEPENDENT_CLUSTERS = 66
POST_2024_MAX_NOVEL_PREFILTER_CLUSTERS = 65
POST_2025_PLUS_2024_UPPER_BOUND = 131
TEMPORAL_SHORTFALL_VS_TARGET = 19
W1_EVIDENCE_JSON_PATH = (
    "benchmarks/docking_search_v2/evidence/"
    "step11_stage2_w1_protocol_v2_feasibility.json"
)
W1_EVIDENCE_JSON_SHA256 = (
    "2628862c1322e964cf0a4a5d7a13da10194df9cec8168d697fd6a2f1102c9836"
)
W1_FEASIBILITY_VERDICT = (
    "PROTOCOL_V2_NO_CUTOFF_THROUGH_2021_REACHES_150_SPAN_B_STRICT; "
    "2021_CLEARS_100_HARD_MIN_WITH_20PCT_MARGIN_MEDIAN_ONLY"
)
TEMPORAL_RATIONALE = (
    "Protocol v1's frozen temporal cutoff (initial_release_date >= "
    "2025-01-01T00:00:00Z) yields at most 66 independent span clusters under "
    "the strict current G4 scope (single-policy maximum Span B; 68 under the "
    "evaluated-policy union and 0 officially sealed because the hard minimum "
    "was not met). Adding the 2024 calendar year yields at most 65 novel "
    "prefilter-passing clusters in the Stage 1.5 metadata/sequence-only "
    "sensitivity (actual structure-level yield is not asserted). Therefore "
    "2025 + 2024 alone has upper bound 66 + 65 = 131 < 150 target independent "
    "clusters (shortfall 19), which mathematically cannot satisfy N >= 150 "
    "even under 100% net pass rate. W1 multi-year RCSB metadata+sequence "
    "feasibility audit (2021-2025) further proves that no cutoff through "
    "2021-01-01T00:00:00Z projects >= 150 realized clusters under governing "
    "strict_current_g4_scope Span B (2021-2025 projected realized: "
    "110.94 conservative / 123.29 empirical-median / 132.91 optimistic; "
    "verified_g4_scope sensitivity: 132.75 / 147.27 / 155.41), though "
    "2021-01-01T00:00:00Z clears the >= 100 hard minimum in all scenarios "
    "and >= 120 in median/optimistic. Owner policy decision and approval "
    "are required before any Lock-1 build."
)

# ---------------------------------------------------------------------------
# Frozen structural & ligand invariants (identical or tighter than v1)
# ---------------------------------------------------------------------------

EXPTL_METHOD = "X-RAY DIFFRACTION"
RESOLUTION_MAX_ANGSTROM = 2.5
R_FREE_MAX = 0.28
OCCUPANCY_EXACT = 1.0
ALLOW_ALTLOC = False
ALLOW_COVALENT_STRUCT_CONN = False
SINGLE_BINDING_SITE_REQUIRED = True
COMPLETE_CCD_HEAVY_ATOMS_REQUIRED = True
POSEBUSTERS_VERSION = "0.3.1"
POSEBUSTERS_CONFIGS: list[str] = ["dock", "redock"]
POSEBUSTERS_PASS_RATE_REQUIRED = 1.0
HEAVY_ATOMS_MIN = 10
HEAVY_ATOMS_MAX = 60
MW_MIN_DA = 150.0
MW_MAX_DA = 750.0
ROTATABLE_BONDS_MIN = 0
ROTATABLE_BONDS_MAX = 15
REQUIRE_FULLY_SPECIFIED_STEREO = True
REQUIRE_SINGLE_FRAGMENT = True

# ---------------------------------------------------------------------------
# Frozen zero-leakage invariants
# ---------------------------------------------------------------------------

MMSEQS2_VERSION = "15-6f452"
MMSEQS2_BINARY_SHA256 = (
    "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7"
)
FULL_CHAIN_SEQ_IDENTITY_MAX = 0.30
FULL_CHAIN_CANONICAL_SPAN_RULE = "min(qcov,tcov)>=0.80"
FULL_CHAIN_PRIMARY_SPAN_RULE = "Span B (bidirectional min(qcov,tcov)>=0.80)"
FULL_CHAIN_MANDATORY_SENSITIVITY_ANALYSES: list[str] = [
    "Span A (max-directional span coverage >=0.80)",
    "local fident>=0.30",
]
BINDING_SITE_CONTACT_CUTOFF_ANGSTROM = 5.0
BINDING_SITE_SEQ_IDENTITY_MAX = 0.40
BINDING_SITE_ALIGNMENT_MODE = "gapped_qaln_taln_residue_level"
LIGAND_ECFP4_TANIMOTO_MAX = 0.85
LIGAND_ECFP4_MORGAN_RADIUS = 2
LIGAND_ECFP4_NBITS = 2048
EXACT_INCHIKEY_OVERLAP_ALLOWED = 0
EXACT_SMILES_OVERLAP_ALLOWED = 0
EXACT_PDB_OVERLAP_ALLOWED = 0
G4_EXCLUSION_SCOPE_GOVERNING = "strict_current_g4_scope"
G4_EXCLUSION_SCOPE_SENSITIVITY = "verified_g4_scope"
PRIOR_COHORTS_EXCLUDED: list[str] = [
    "R3.5-train-4269",
    "Cluster-Val-534",
    "CASF-2016-285",
    "CASF-85",
    "PoseBusters-120",
    "PB-Unseen-100",
    "Sealed-R3-180",
    "Sealed-R4-Drug-120",
    "LIT-PCBA-10",
    "G4-BindingDB-pool",
]
REQUIRE_P4_TRAIN_CROSS_LEAKAGE_GATE_BEFORE_LOCK1 = True

# ---------------------------------------------------------------------------
# Cohort size & diversity contract
# ---------------------------------------------------------------------------

HARD_MIN_INDEPENDENT_CLUSTERS = 100
TARGET_INDEPENDENT_CLUSTERS = 150
MAX_COMPLEXES_PER_INDEPENDENT_CLUSTER = 1
CLUSTER_ATTRIBUTION_POLICY = "binding_chain_anchored_5A_heavy_atom"
MULTI_CLUSTER_INTERFACE_LEAKAGE_RULE = (
    "union_fail_closed_all_contacting_clusters"
)

# ---------------------------------------------------------------------------
# Statistical analysis plan constants
# ---------------------------------------------------------------------------

PRIMARY_ENDPOINT = (
    "1_complex_per_independent_binding_chain_cluster_"
    "top1_pb_valid_rmsd_le_2A"
)
PRIMARY_ENDPOINT_COUNT = 1
PRIMARY_ENDPOINT_TEST = "exact_two_sided_mcnemar"
PRIMARY_COMPARATOR_BASELINE = "smina --cpu 4"
PRIMARY_ENDPOINT_ALPHA = 0.05
PRIMARY_MULTIPLE_TESTING_PENALTY = 0.0
PRIMARY_MULTIPLE_TESTING_ADJUSTMENT = "none_single_primary_endpoint"
SECONDARY_ENDPOINTS_FAMILY: list[str] = [
    "top3_pb_valid_rmsd_le_2A",
    "cluster_macro_top1_rate",
    "paired_cluster_bootstrap_95ci",
    "single_cluster_pocket_only_sensitivity",
    "ligand_flexibility_and_mw_strata",
]
SECONDARY_ENDPOINT_COUNT = 5
SECONDARY_MULTIPLE_TESTING_CORRECTION = "holm_bonferroni"
FAMILY_WISE_ALPHA = 0.05
MDE_N_CLUSTERS_GRID: tuple[int, ...] = (100, 150, 180)
MDE_DISCORDANCE_RATE_GRID: tuple[float, ...] = (0.15, 0.20, 0.25, 0.30)
DEFAULT_DISCORDANCE_RATE = 0.25
DEFAULT_TARGET_POWER = 0.80
DELTA_GRID_PERCENT_POINTS: tuple[float, ...] = (5.0, 8.0, 10.0, 12.0, 15.0)

ATTRIBUTION_STATUS_ASSIGNED = "ASSIGNED"
ATTRIBUTION_STATUS_UNKNOWN = "UNKNOWN_BINDING_CHAIN_CLUSTER"
ATTRIBUTION_MODE_SINGLE = "SINGLE_BINDING_CLUSTER"
ATTRIBUTION_MODE_MULTI = "MULTI_CLUSTER_INTERFACE_PRIMARY_CONTACT"

_WINDOW_START_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T00:00:00Z$")
_DIGEST_EXCLUDED_KEYS = frozenset({"protocol_sha256", "generated_at_utc"})
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

_MISSING = object()


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Exact statistics helpers (pure stdlib)
# ---------------------------------------------------------------------------


def _validate_nonnegative_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a non-negative integer")
    if value < 0:
        raise ValueError(f"{name} must be non-negative")
    return int(value)


def _log_binomial_tail_sum(n: int, k: int) -> float:
    """log(sum_{i=0}^{k} C(n,i) / 2^n), stable log-space recurrence."""
    if k < 0:
        return -math.inf
    if k >= n:
        return 0.0
    log_term = -float(n) * math.log(2.0)
    log_sum = log_term
    for i in range(k):
        log_term += math.log(n - i) - math.log(i + 1)
        hi = max(log_sum, log_term)
        lo = min(log_sum, log_term)
        log_sum = hi + math.log1p(math.exp(lo - hi))
    return log_sum


def exact_mcnemar_two_sided_p(n_b_only: int, n_s_only: int) -> float:
    """Exact two-sided binomial McNemar p-value (p=0.5 on discordant pairs).

    ``n_b_only`` is the number of pairs where only the candidate succeeded
    (b); ``n_s_only`` where only the baseline succeeded (c). With
    n = b + c discordant pairs and k = min(b, c), the exact two-sided
    p-value is ``min(1, 2 * sum_{i=0}^{k} C(n, i) / 2^n)``. b+c=0 -> 1.0.
    """
    b = _validate_nonnegative_int(n_b_only, "n_b_only")
    c = _validate_nonnegative_int(n_s_only, "n_s_only")
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    if n <= 2000:
        tail = sum(math.comb(n, i) for i in range(k + 1))
        p_value = (2.0 * tail) / (1 << n)
        return min(1.0, max(0.0, float(p_value)))
    log_tail = _log_binomial_tail_sum(n, k)
    return min(1.0, 2.0 * math.exp(log_tail))


def _validate_probability(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number in [0, 1]")
    number = float(value)
    if not math.isfinite(number) or number < 0.0 or number > 1.0:
        raise ValueError(f"{name} must be a finite number in [0, 1]")
    return number


def holm_bonferroni_adjust(
    p_values: Mapping[str, float] | Sequence[float],
) -> dict[str, float] | list[float]:
    """Holm-Bonferroni step-down adjusted p-values (capped at 1.0).

    For a mapping, returns a mapping of the same test names. For a sequence,
    returns a list in the original input order. Ordering ties are broken by
    test name (mapping) or original index (sequence); adjusted p-values are
    ``min(1, max_{j<=i} (m - j + 1) * p_(j))``.
    """
    if isinstance(p_values, Mapping):
        validated: dict[str, float] = {}
        for name, raw in p_values.items():
            text = str(name)
            if not text:
                raise ValueError("p-value test name must be non-empty")
            if text in validated:
                raise ValueError(f"duplicate test name: {text!r}")
            validated[text] = _validate_probability(
                raw, f"p_value[{text!r}]"
            )
        m = len(validated)
        if m == 0:
            return {}
        ordered = sorted(validated.items(), key=lambda item: (item[1], item[0]))
        adjusted: dict[str, float] = {}
        running_max = 0.0
        for rank, (name, raw_p) in enumerate(ordered, start=1):
            multiplier = m - rank + 1
            running_max = max(running_max, raw_p * float(multiplier))
            adjusted[name] = min(1.0, running_max)
        return {name: adjusted[name] for name in sorted(adjusted)}

    if isinstance(p_values, Sequence) and not isinstance(
        p_values, (str, bytes, bytearray)
    ):
        values = [
            _validate_probability(raw, f"p_value[{index}]")
            for index, raw in enumerate(p_values)
        ]
        m = len(values)
        if m == 0:
            return []
        ordered_indices = sorted(
            range(m), key=lambda index: (values[index], index)
        )
        adjusted_list = [0.0] * m
        running_max = 0.0
        for rank, index in enumerate(ordered_indices, start=1):
            multiplier = m - rank + 1
            running_max = max(running_max, values[index] * float(multiplier))
            adjusted_list[index] = min(1.0, running_max)
        return adjusted_list

    raise TypeError(
        "p_values must be a mapping or a non-string sequence of p-values"
    )


def _binomial_cdf_le(m: int, k: int, p: float) -> float:
    """Exact P(X <= k) for X ~ Binomial(m, p), stable for moderate m."""
    if k < 0:
        return 0.0
    if k >= m:
        return 1.0
    if m <= 0:
        return 1.0
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0
    if m <= 2000:
        term = (1.0 - p) ** m
        total = 0.0
        ratio = p / (1.0 - p)
        for i in range(k + 1):
            total += term
            if i < k:
                term *= ((m - i) / (i + 1)) * ratio
        return min(1.0, max(0.0, total))
    log_term = float(m) * math.log1p(-p)
    log_sum = log_term
    log_ratio = math.log(p) - math.log1p(-p)
    for i in range(k):
        log_term += math.log(m - i) - math.log(i + 1) + log_ratio
        hi = max(log_sum, log_term)
        lo = min(log_sum, log_term)
        log_sum = hi + math.log1p(math.exp(lo - hi))
    if log_sum < -745.0:
        return 0.0
    return min(1.0, max(0.0, math.exp(log_sum)))


@functools.lru_cache(maxsize=1024)
def _mcnemar_rejection_max_low(m: int, alpha: float) -> int:
    """Largest k <= m//2 rejected by exact two-sided McNemar at alpha."""
    if m <= 0:
        return -1
    lo, hi = 0, m // 2
    best = -1
    while lo <= hi:
        mid = (lo + hi) // 2
        p_value = exact_mcnemar_two_sided_p(mid, m - mid)
        if p_value <= alpha + 1e-12:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _exact_mcnemar_power_for_prob(m: int, p_b_only: float, alpha: float) -> float:
    """Exact power of two-sided exact McNemar with fixed m discordant pairs."""
    if m <= 0:
        return 0.0
    k_low = _mcnemar_rejection_max_low(m, alpha)
    if k_low < 0:
        return 0.0
    p = min(1.0, max(0.0, float(p_b_only)))
    lower_tail = _binomial_cdf_le(m, k_low, p)
    upper_tail = _binomial_cdf_le(m, k_low, 1.0 - p)
    return min(1.0, max(0.0, lower_tail + upper_tail))


def _normal_approx_power_for_prob(
    m: int, p_b_only: float, alpha: float
) -> float:
    """Two-sided normal-approximation power without continuity correction."""
    if m <= 0:
        return 0.0
    normal = NormalDist()
    z = normal.inv_cdf(1.0 - alpha / 2.0)
    effect = abs(2.0 * p_b_only - 1.0) * math.sqrt(m)
    return min(
        1.0,
        max(
            0.0,
            normal.cdf(effect - z) + normal.cdf(-effect - z),
        ),
    )


def _solve_delta_for_power(
    power_fn,
    m: int,
    discordance_rate: float,
    alpha: float,
    target_power: float,
) -> float | None:
    """Smallest delta with power_fn(p=0.5+delta/(2d)) >= target_power."""
    if m <= 0:
        return None

    def power_at(delta: float) -> float:
        p_b_only = 0.5 + delta / (2.0 * discordance_rate)
        if p_b_only < 0.5:
            p_b_only = 0.5
        elif p_b_only > 1.0:
            p_b_only = 1.0
        return power_fn(m, p_b_only, alpha)

    upper = float(discordance_rate)
    if power_at(upper) + 1e-12 < target_power:
        return None
    if power_at(0.0) >= target_power:
        return 0.0
    lo, hi = 0.0, upper
    for _ in range(90):
        mid = (lo + hi) / 2.0
        if power_at(mid) >= target_power:
            hi = mid
        else:
            lo = mid
    return hi


def _round_float(value: float | None, digits: int = 12) -> float | None:
    if value is None:
        return None
    rounded = round(float(value), digits)
    if rounded == 0.0:
        return 0.0
    return rounded


def compute_mcnemar_power_and_mde(
    n_clusters: int,
    discordance_rate: float = DEFAULT_DISCORDANCE_RATE,
    alpha: float = PRIMARY_ENDPOINT_ALPHA,
    target_power: float = DEFAULT_TARGET_POWER,
) -> dict[str, Any]:
    """Exact McNemar power grid and exact/normal 80%-power MDE.

    Model: ``m = round(n_clusters * discordance_rate)`` discordant cluster
    pairs, with b-only outcome ``K ~ Binomial(m, p)`` where
    ``p = 0.5 + delta / (2 * discordance_rate)``. Power is the exact
    binomial sum over all k in the exact two-sided McNemar rejection region
    at level alpha. The MDE is the smallest delta whose exact enumeration
    power reaches ``target_power`` (bisection); a normal-approximation MDE
    using the same m is also reported for transparency.
    """
    if (
        isinstance(n_clusters, bool)
        or not isinstance(n_clusters, int)
        or n_clusters <= 0
    ):
        raise ValueError("n_clusters must be a positive integer")
    if isinstance(discordance_rate, bool) or not isinstance(
        discordance_rate, (int, float)
    ):
        raise ValueError("discordance_rate must be a number in (0, 1]")
    d = float(discordance_rate)
    if not math.isfinite(d) or d <= 0.0 or d > 1.0:
        raise ValueError("discordance_rate must be a number in (0, 1]")
    if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
        raise ValueError("alpha must be a number in (0, 1)")
    alpha_value = float(alpha)
    if not math.isfinite(alpha_value) or not 0.0 < alpha_value < 1.0:
        raise ValueError("alpha must be a number in (0, 1)")
    if isinstance(target_power, bool) or not isinstance(
        target_power, (int, float)
    ):
        raise ValueError("target_power must be a number in (0, 1)")
    power_target = float(target_power)
    if not math.isfinite(power_target) or not 0.0 < power_target < 1.0:
        raise ValueError("target_power must be a number in (0, 1)")

    n = int(n_clusters)
    m = int(round(n * d))
    power_rows: list[dict[str, Any]] = []
    for delta_pp in DELTA_GRID_PERCENT_POINTS:
        delta = delta_pp / 100.0
        p_b_only = 0.5 + delta / (2.0 * d)
        exact_power = _exact_mcnemar_power_for_prob(
            m, p_b_only, alpha_value
        )
        normal_power = _normal_approx_power_for_prob(m, p_b_only, alpha_value)
        power_rows.append(
            {
                "delta_pp": float(delta_pp),
                "delta_fraction": delta,
                "p_b_only_given_discordant": _round_float(p_b_only),
                "exact_power": _round_float(exact_power),
                "normal_approximation_power": _round_float(normal_power),
            }
        )

    exact_mde = _solve_delta_for_power(
        _exact_mcnemar_power_for_prob,
        m,
        d,
        alpha_value,
        power_target,
    )
    normal_mde = _solve_delta_for_power(
        _normal_approx_power_for_prob,
        m,
        d,
        alpha_value,
        power_target,
    )
    exact_power_at_mde = None
    if exact_mde is not None:
        p_at_mde = min(1.0, 0.5 + exact_mde / (2.0 * d))
        exact_power_at_mde = _exact_mcnemar_power_for_prob(
            m, p_at_mde, alpha_value
        )

    return {
        "n_clusters": n,
        "discordance_rate": _round_float(d),
        "discordant_pairs_m": m,
        "alpha": _round_float(alpha_value),
        "target_power": _round_float(power_target),
        "test": PRIMARY_ENDPOINT_TEST,
        "alternative_model": (
            "K ~ Binomial(m, 0.5 + delta / (2 * discordance_rate)) with "
            "m = round(n_clusters * discordance_rate); exact two-sided "
            "McNemar rejection region at level alpha"
        ),
        "delta_grid_percent_points": [
            float(v) for v in DELTA_GRID_PERCENT_POINTS
        ],
        "power_by_delta": power_rows,
        "mde": {
            "target_power": _round_float(power_target),
            "alpha": _round_float(alpha_value),
            "discordant_pairs_m": m,
            "exact_enumeration_delta_fraction": _round_float(exact_mde),
            "exact_enumeration_delta_percent_points": _round_float(
                None if exact_mde is None else exact_mde * 100.0, 6
            ),
            "exact_enumeration_power_at_mde": _round_float(
                exact_power_at_mde
            ),
            "normal_approximation_delta_fraction": _round_float(normal_mde),
            "normal_approximation_delta_percent_points": _round_float(
                None if normal_mde is None else normal_mde * 100.0, 6
            ),
        },
    }
# ---------------------------------------------------------------------------
# Binding-chain-anchored cluster attribution (P2-01)
# ---------------------------------------------------------------------------


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _normalize_chain_entry(
    entry: Mapping[str, Any]
) -> tuple[dict[str, Any] | None, str | None]:
    auth_raw = entry.get("auth_asym_id")
    auth_asym_id = auth_raw.strip() if isinstance(auth_raw, str) else ""
    residue_count = entry.get("contact_residue_count")
    atom_count = entry.get("contact_atom_count")
    min_distance = entry.get("min_heavy_atom_distance_angstrom")
    if not _is_integer(residue_count) or residue_count < 0:
        return None, f"invalid_contact_residue_count:{auth_asym_id or '?'}"
    if not _is_integer(atom_count) or atom_count < 0:
        return None, f"invalid_contact_atom_count:{auth_asym_id or '?'}"
    if not _is_finite_number(min_distance) or float(min_distance) < 0.0:
        return None, f"invalid_min_heavy_atom_distance:{auth_asym_id or '?'}"
    cluster_raw = entry.get("cluster_id")
    cluster_id = cluster_raw.strip() if isinstance(cluster_raw, str) else ""
    seq_raw = entry.get("seq_sha256")
    seq_sha256 = seq_raw.strip() if isinstance(seq_raw, str) else ""
    return (
        {
            "auth_asym_id": auth_asym_id,
            "contact_residue_count": int(residue_count),
            "contact_atom_count": int(atom_count),
            "min_heavy_atom_distance_angstrom": float(min_distance),
            "cluster_id": cluster_id,
            "seq_sha256": seq_sha256,
        },
        None,
    )


def assign_binding_chain_cluster(
    pdb_id: str,
    contacting_chains: Sequence[Mapping[str, Any]],
    *,
    contact_cutoff_angstrom: float = BINDING_SITE_CONTACT_CUTOFF_ANGSTROM,
) -> dict[str, Any]:
    """Assign a PDB complex to one binding-chain-anchored sequence cluster.

    A contacting chain is one with ``contact_residue_count > 0``,
    ``contact_atom_count > 0``, and
    ``min_heavy_atom_distance_angstrom <= contact_cutoff_angstrom``.
    Contacting chains are aggregated by ``cluster_id`` (a homodimer's two
    chains in the same cluster sum residue/atom contacts and take the
    minimum heavy-atom distance). If no contacting chain remains, or any
    contacting chain lacks a non-empty ``cluster_id`` or ``seq_sha256``,
    attribution fails closed with ``UNKNOWN_BINDING_CHAIN_CLUSTER``.

    For multi-cluster interfaces the primary cluster is chosen deterministically
    by (1) highest total contact_residue_count, (2) highest total
    contact_atom_count, (3) lowest min_heavy_atom_distance_angstrom, then
    (4) lexicographic ``(cluster_id, min_seq_sha256, min_auth_asym_id)``.
    ``leakage_audit_cluster_ids`` always contains the union of ALL contacting
    clusters (fail-closed), never only the selected primary cluster.
    """
    if not isinstance(pdb_id, str) or not pdb_id.strip():
        raise ValueError("pdb_id must be a non-empty string")
    if isinstance(contacting_chains, (str, bytes, bytearray)) or not isinstance(
        contacting_chains, Sequence
    ):
        raise TypeError("contacting_chains must be a sequence of chain mappings")
    if not _is_finite_number(contact_cutoff_angstrom) or float(
        contact_cutoff_angstrom
    ) <= 0.0:
        raise ValueError("contact_cutoff_angstrom must be a positive number")
    cutoff = float(contact_cutoff_angstrom)

    contacting: list[dict[str, Any]] = []
    fail_reasons: list[str] = []
    missing_metadata_reasons: list[str] = []
    known_cluster_ids: set[str] = set()
    unresolved_contacting_chains: list[str] = []

    for index, entry in enumerate(contacting_chains):
        if not isinstance(entry, Mapping):
            fail_reasons.append(f"chain_entry_{index}_not_mapping")
            continue
        normalized, reason = _normalize_chain_entry(entry)
        if normalized is None:
            fail_reasons.append(reason or f"chain_entry_{index}_invalid")
            continue
        if (
            normalized["contact_residue_count"] <= 0
            or normalized["contact_atom_count"] <= 0
            or normalized["min_heavy_atom_distance_angstrom"] > cutoff
        ):
            # Not a contacting chain within cutoff (and/or no contacts).
            continue
        chain_label = normalized["auth_asym_id"] or f"chain_{index}"
        if normalized["cluster_id"]:
            known_cluster_ids.add(normalized["cluster_id"])
        if not normalized["cluster_id"]:
            missing_metadata_reasons.append(
                f"missing_cluster_id_for_contacting_chain:{chain_label}"
            )
        if not normalized["seq_sha256"]:
            missing_metadata_reasons.append(
                f"missing_seq_sha256_for_contacting_chain:{chain_label}"
            )
        if not normalized["cluster_id"] or not normalized["seq_sha256"]:
            unresolved_contacting_chains.append(chain_label)
        contacting.append(normalized)

    all_known_sorted = sorted(known_cluster_ids)
    base_result: dict[str, Any] = {
        "pdb_id": pdb_id,
        "contact_cutoff_angstrom": cutoff,
        "contacting_chain_count": len(contacting),
        "all_contacting_cluster_ids": all_known_sorted,
        "leakage_audit_cluster_ids": all_known_sorted,
        "attribution_mode": None,
        "is_multi_cluster_interface": False,
        "tie_break_reason": None,
        "aggregated_clusters": {},
        "unresolved_contacting_chain_ids": sorted(
            set(unresolved_contacting_chains)
        ),
    }

    if not contacting:
        reasons = list(fail_reasons)
        if not reasons:
            if not contacting_chains:
                reasons.append("no_contacting_chains_provided")
            else:
                reasons.append("no_contacting_chain_within_cutoff")
        return {
            **base_result,
            "status": ATTRIBUTION_STATUS_UNKNOWN,
            "assigned_cluster_id": None,
            "is_usable_for_sealed_r5": False,
            "fail_closed_reason": "; ".join(reasons),
            "fail_closed_reasons": reasons,
        }

    if missing_metadata_reasons or fail_reasons:
        reasons = list(fail_reasons) + list(missing_metadata_reasons)
        return {
            **base_result,
            "status": ATTRIBUTION_STATUS_UNKNOWN,
            "assigned_cluster_id": None,
            "is_usable_for_sealed_r5": False,
            "fail_closed_reason": "; ".join(reasons),
            "fail_closed_reasons": reasons,
        }

    aggregates: dict[str, dict[str, Any]] = {}
    for chain in contacting:
        cid = chain["cluster_id"]
        agg = aggregates.get(cid)
        if agg is None:
            agg = {
                "cluster_id": cid,
                "chain_ids": [],
                "seq_sha256s": [],
                "total_contact_residue_count": 0,
                "total_contact_atom_count": 0,
                "min_heavy_atom_distance_angstrom": math.inf,
            }
            aggregates[cid] = agg
        agg["chain_ids"].append(chain["auth_asym_id"])
        agg["seq_sha256s"].append(chain["seq_sha256"])
        agg["total_contact_residue_count"] += chain["contact_residue_count"]
        agg["total_contact_atom_count"] += chain["contact_atom_count"]
        agg["min_heavy_atom_distance_angstrom"] = min(
            agg["min_heavy_atom_distance_angstrom"],
            chain["min_heavy_atom_distance_angstrom"],
        )

    normalized_aggregates: dict[str, dict[str, Any]] = {}
    for cid in sorted(aggregates):
        agg = aggregates[cid]
        chain_ids = sorted(agg["chain_ids"])
        seq_hashes = sorted(set(agg["seq_sha256s"]))
        min_auth = min(chain_ids) if chain_ids else ""
        normalized_aggregates[cid] = {
            "cluster_id": cid,
            "chain_ids": chain_ids,
            "seq_sha256s": seq_hashes,
            "total_contact_residue_count": int(
                agg["total_contact_residue_count"]
            ),
            "total_contact_atom_count": int(agg["total_contact_atom_count"]),
            "min_heavy_atom_distance_angstrom": float(
                agg["min_heavy_atom_distance_angstrom"]
            ),
            "min_seq_sha256": seq_hashes[0] if seq_hashes else "",
            "min_auth_asym_id": min_auth,
        }

    def sort_key(cluster: Mapping[str, Any]) -> tuple[Any, ...]:
        return (
            -int(cluster["total_contact_residue_count"]),
            -int(cluster["total_contact_atom_count"]),
            float(cluster["min_heavy_atom_distance_angstrom"]),
            str(cluster["cluster_id"]),
            str(cluster["min_seq_sha256"]),
            str(cluster["min_auth_asym_id"]),
        )

    ranked = sorted(normalized_aggregates.values(), key=sort_key)
    winner = ranked[0]
    cluster_ids_sorted = sorted(normalized_aggregates)
    is_multi = len(cluster_ids_sorted) > 1
    tie_break_reason: str | None = None
    if is_multi:
        runner_up = ranked[1]
        if (
            winner["total_contact_residue_count"]
            != runner_up["total_contact_residue_count"]
        ):
            tie_break_reason = "total_contact_residue_count"
        elif (
            winner["total_contact_atom_count"]
            != runner_up["total_contact_atom_count"]
        ):
            tie_break_reason = "total_contact_atom_count"
        elif (
            winner["min_heavy_atom_distance_angstrom"]
            != runner_up["min_heavy_atom_distance_angstrom"]
        ):
            tie_break_reason = "min_heavy_atom_distance_angstrom"
        else:
            tie_break_reason = (
                "lexicographic_cluster_id_min_seq_sha256_min_auth_asym_id"
            )

    return {
        **base_result,
        "status": ATTRIBUTION_STATUS_ASSIGNED,
        "assigned_cluster_id": winner["cluster_id"],
        "attribution_mode": (
            ATTRIBUTION_MODE_MULTI if is_multi else ATTRIBUTION_MODE_SINGLE
        ),
        "is_multi_cluster_interface": is_multi,
        "is_usable_for_sealed_r5": True,
        "fail_closed_reason": None,
        "fail_closed_reasons": [],
        "tie_break_reason": tie_break_reason,
        "all_contacting_cluster_ids": cluster_ids_sorted,
        "leakage_audit_cluster_ids": cluster_ids_sorted,
        "aggregated_clusters": normalized_aggregates,
    }


def assign_binding_chain_clusters_batch(
    assignments: (
        Mapping[str, Sequence[Mapping[str, Any]]]
        | Sequence[Mapping[str, Any]]
    ),
    *,
    contact_cutoff_angstrom: float = BINDING_SITE_CONTACT_CUTOFF_ANGSTROM,
) -> dict[str, Any]:
    """Batch binding-chain cluster attribution with deterministic summary."""
    records: list[tuple[str, Sequence[Mapping[str, Any]]]] = []
    if isinstance(assignments, Mapping):
        for pdb_id, chains in assignments.items():
            if not isinstance(pdb_id, str) or not pdb_id.strip():
                raise ValueError("assignment keys must be non-empty PDB IDs")
            records.append((pdb_id, chains))
    elif isinstance(assignments, Sequence) and not isinstance(
        assignments, (str, bytes, bytearray)
    ):
        seen: set[str] = set()
        for index, item in enumerate(assignments):
            if not isinstance(item, Mapping):
                raise TypeError(
                    f"batch assignment entry {index} must be a mapping"
                )
            pdb_id = item.get("pdb_id")
            if not isinstance(pdb_id, str) or not pdb_id.strip():
                raise ValueError(
                    f"batch assignment entry {index} missing pdb_id"
                )
            if pdb_id in seen:
                raise ValueError(f"duplicate pdb_id in batch: {pdb_id!r}")
            seen.add(pdb_id)
            chains = item.get(
                "contacting_chains",
                item.get("chains", _MISSING),
            )
            if chains is _MISSING:
                raise ValueError(
                    f"batch assignment entry {pdb_id!r} missing "
                    "contacting_chains"
                )
            records.append((pdb_id, chains))
    else:
        raise TypeError(
            "assignments must be a mapping of pdb_id -> chains or a "
            "sequence of batch entries"
        )

    results = [
        assign_binding_chain_cluster(
            pdb_id,
            chains,
            contact_cutoff_angstrom=contact_cutoff_angstrom,
        )
        for pdb_id, chains in sorted(records, key=lambda item: item[0])
    ]
    single_count = sum(
        1
        for result in results
        if result["status"] == ATTRIBUTION_STATUS_ASSIGNED
        and not result["is_multi_cluster_interface"]
    )
    multi_count = sum(
        1
        for result in results
        if result["status"] == ATTRIBUTION_STATUS_ASSIGNED
        and result["is_multi_cluster_interface"]
    )
    unknown_count = sum(
        1
        for result in results
        if result["status"] == ATTRIBUTION_STATUS_UNKNOWN
    )
    assigned_ids = sorted(
        {
            result["assigned_cluster_id"]
            for result in results
            if result["status"] == ATTRIBUTION_STATUS_ASSIGNED
            and result["assigned_cluster_id"] is not None
        }
    )
    leakage_ids: set[str] = set()
    for result in results:
        leakage_ids.update(result["leakage_audit_cluster_ids"])
    return {
        "total_pdbs": len(results),
        "assigned_count": single_count + multi_count,
        "assigned_single_cluster_count": single_count,
        "assigned_multi_cluster_interface_count": multi_count,
        "fail_closed_unknown_count": unknown_count,
        "unique_cluster_count": len(assigned_ids),
        "unique_assigned_cluster_count": len(assigned_ids),
        "unique_assigned_cluster_ids": assigned_ids,
        "leakage_audit_unique_cluster_count": len(leakage_ids),
        "leakage_audit_unique_cluster_ids": sorted(leakage_ids),
        "contact_cutoff_angstrom": float(contact_cutoff_angstrom),
        "results": results,
    }


# ---------------------------------------------------------------------------
# Protocol v2 contract builder and canonical digest
# ---------------------------------------------------------------------------


def _validate_window_start_utc(window_start_utc: Any) -> str:
    if not isinstance(window_start_utc, str):
        raise ValueError("window_start_utc must be a UTC timestamp string")
    match = _WINDOW_START_RE.fullmatch(window_start_utc)
    if match is None:
        raise ValueError(
            "window_start_utc must match YYYY-MM-DDT00:00:00Z "
            f"(got {window_start_utc!r})"
        )
    if match.group(1) not in ALLOWED_CANDIDATE_WINDOWS:
        raise ValueError(
            "window_start_utc date must be one of "
            f"{ALLOWED_CANDIDATE_WINDOWS} (got {window_start_utc!r})"
        )
    return window_start_utc


def compute_protocol_v2_digest(contract: Mapping[str, Any]) -> str:
    """Canonical SHA-256 digest over sorted-key UTF-8 JSON.

    Excludes top-level ``protocol_sha256`` and ``generated_at_utc`` so the
    digest is stable across generation timestamps and self-hashing.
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


def _build_power_and_mde_grid() -> dict[str, Any]:
    return {
        str(n): compute_mcnemar_power_and_mde(
            n,
            discordance_rate=DEFAULT_DISCORDANCE_RATE,
            alpha=PRIMARY_ENDPOINT_ALPHA,
            target_power=DEFAULT_TARGET_POWER,
        )
        for n in MDE_N_CLUSTERS_GRID
    }


def _build_mde_sensitivity_grid() -> dict[str, Any]:
    return {
        str(n): {
            f"{rate:.2f}": compute_mcnemar_power_and_mde(
                n,
                discordance_rate=rate,
                alpha=PRIMARY_ENDPOINT_ALPHA,
                target_power=DEFAULT_TARGET_POWER,
            )["mde"]
            for rate in MDE_DISCORDANCE_RATE_GRID
        }
        for n in MDE_N_CLUSTERS_GRID
    }


def build_protocol_v2_contract(
    *,
    window_start_utc: str = DEFAULT_WINDOW_START_UTC,
    generated_at_utc: str | None = None,
) -> dict[str, Any]:
    """Build the deterministic Sealed-R5 Protocol v2 draft contract.

    ``window_start_utc`` is parameterized among the frozen candidate windows
    (default provisional ``2023-01-01T00:00:00Z``). ``generated_at_utc`` is
    excluded from ``protocol_sha256``; tests may pass a fixed timestamp for
    bit-identical contracts. All claim flags remain False and Lock-1/vault
    existence fields remain False.
    """
    window = _validate_window_start_utc(window_start_utc)
    if generated_at_utc is None:
        timestamp = _now_utc()
    else:
        if not isinstance(generated_at_utc, str) or not generated_at_utc.strip():
            raise ValueError("generated_at_utc must be a non-empty string")
        timestamp = generated_at_utc

    power_grid = _build_power_and_mde_grid()
    sensitivity_grid = _build_mde_sensitivity_grid()

    contract: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "protocol_version": PROTOCOL_VERSION,
        "stage": STAGE,
        "status": STATUS_DRAFT_AWAITING_OWNER_APPROVAL,
        "generated_at_utc": timestamp,
        "v1_reference_doc": V1_REFERENCE_DOC,
        "v2_spec_doc": V2_SPEC_DOC,
        "supersedes_v1_only_upon_owner_approval": True,
        "v1_historical_record_preserved": True,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "stage2_training_authorized": False,
        "G4_STATUS": G4_STATUS,
        "G6_STATUS": G6_STATUS,
        "STAGE2_TRAINING_AUTHORIZED": STAGE2_TRAINING_AUTHORIZED,
        "claim_flags": dict(CLAIM_FLAGS),
        "require_lock1_freeze_before_r41_training": True,
        "single_shot_lock2_auto_demotion": True,
        "single_shot_lock2_auto_demotion_target": (
            SINGLE_SHOT_LOCK2_AUTO_DEMOTION_TARGET
        ),
        "temporal_window_policy": {
            "window_start_utc": window,
            "window_end_utc": WINDOW_END_UTC,
            "provisional_pending_w1_feasibility_sync": False,
            "allowed_candidate_windows": list(ALLOWED_CANDIDATE_WINDOWS),
            "rcsb_release_date_field": RCSB_RELEASE_DATE_FIELD,
            "provisional_default_window_start_utc": (
                DEFAULT_WINDOW_START_UTC
            ),
            "rationale": TEMPORAL_RATIONALE,
            "w1_feasibility_sync": {
                "w1_evidence_json_path": W1_EVIDENCE_JSON_PATH,
                "w1_evidence_json_sha256": W1_EVIDENCE_JSON_SHA256,
                "w1_verdict": W1_FEASIBILITY_VERDICT,
                "earliest_cutoff_evaluated": "2021-01-01T00:00:00Z",
                "unaudited_327_2025_novel_clusters_strict_span_b": 0,
                "strict_span_b_2021_2025_novel_prefilter_clusters": 311,
                "strict_span_b_2021_2025_projected_realized_clusters": {
                    "conservative": 110.9389,
                    "empirical_median": 123.2852,
                    "optimistic": 132.907,
                },
                "verified_span_b_2021_2025_projected_realized_clusters": {
                    "conservative": 132.7498,
                    "empirical_median": 147.2718,
                    "optimistic": 155.4146,
                },
                "target_150_met_strict_scope_through_2021": False,
                "hard_min_100_met_strict_scope_2021_all_scenarios": True,
                "owner_decision_required_for_target_150": True,
            },
            "window_feasibility_bounds": {
                "post_2025_max_independent_clusters": (
                    POST_2025_MAX_INDEPENDENT_CLUSTERS
                ),
                "post_2024_max_novel_prefilter_passing_clusters": (
                    POST_2024_MAX_NOVEL_PREFILTER_CLUSTERS
                ),
                "post_2025_plus_2024_upper_bound_clusters": (
                    POST_2025_PLUS_2024_UPPER_BOUND
                ),
                "target_independent_clusters": (
                    TARGET_INDEPENDENT_CLUSTERS
                ),
                "shortfall_vs_target": TEMPORAL_SHORTFALL_VS_TARGET,
                "conclusion": (
                    "66 + 65 = 131 < 150: 2025 plus 2024 alone cannot "
                    "satisfy N >= 150 independent clusters; W1 2021-2025 "
                    "feasibility audit confirms 2021-01-01 clears >= 100 "
                    "hard-min (110.94-132.91 strict Span B) but still does "
                    "not project >= 150 under strict_current_g4_scope."
                ),
            },
        },
        "frozen_structural_and_ligand_invariants": {
            "v1_alignment": "IDENTICAL_OR_TIGHTER_THAN_PROTOCOL_V1",
            "exptl_method": EXPTL_METHOD,
            "resolution_max_angstrom": RESOLUTION_MAX_ANGSTROM,
            "r_free_max": R_FREE_MAX,
            "occupancy_exact": OCCUPANCY_EXACT,
            "allow_altloc": ALLOW_ALTLOC,
            "allow_covalent_struct_conn": ALLOW_COVALENT_STRUCT_CONN,
            "single_binding_site_required": SINGLE_BINDING_SITE_REQUIRED,
            "complete_ccd_heavy_atoms_required": (
                COMPLETE_CCD_HEAVY_ATOMS_REQUIRED
            ),
            "posebusters_version": POSEBUSTERS_VERSION,
            "posebusters_configs": list(POSEBUSTERS_CONFIGS),
            "posebusters_pass_rate_required": (
                POSEBUSTERS_PASS_RATE_REQUIRED
            ),
            "heavy_atoms_min": HEAVY_ATOMS_MIN,
            "heavy_atoms_max": HEAVY_ATOMS_MAX,
            "mw_min_da": MW_MIN_DA,
            "mw_max_da": MW_MAX_DA,
            "rotatable_bonds_min": ROTATABLE_BONDS_MIN,
            "rotatable_bonds_max": ROTATABLE_BONDS_MAX,
            "require_fully_specified_stereo": (
                REQUIRE_FULLY_SPECIFIED_STEREO
            ),
            "require_single_fragment": REQUIRE_SINGLE_FRAGMENT,
        },
        "frozen_zero_leakage_invariants": {
            "v1_alignment": "IDENTICAL_OR_TIGHTER_THAN_PROTOCOL_V1",
            "mmseqs2_version": MMSEQS2_VERSION,
            "mmseqs2_binary_sha256": MMSEQS2_BINARY_SHA256,
            "full_chain_seq_identity_max": FULL_CHAIN_SEQ_IDENTITY_MAX,
            "full_chain_canonical_span_rule": (
                FULL_CHAIN_CANONICAL_SPAN_RULE
            ),
            "full_chain_primary_span_rule": FULL_CHAIN_PRIMARY_SPAN_RULE,
            "full_chain_mandatory_sensitivity_analyses": list(
                FULL_CHAIN_MANDATORY_SENSITIVITY_ANALYSES
            ),
            "binding_site_contact_cutoff_angstrom": (
                BINDING_SITE_CONTACT_CUTOFF_ANGSTROM
            ),
            "binding_site_seq_identity_max": (
                BINDING_SITE_SEQ_IDENTITY_MAX
            ),
            "binding_site_alignment_mode": BINDING_SITE_ALIGNMENT_MODE,
            "ligand_ecfp4_tanimoto_max": LIGAND_ECFP4_TANIMOTO_MAX,
            "ligand_ecfp4_morgan_radius": LIGAND_ECFP4_MORGAN_RADIUS,
            "ligand_ecfp4_nbits": LIGAND_ECFP4_NBITS,
            "exact_inchikey_overlap_allowed": (
                EXACT_INCHIKEY_OVERLAP_ALLOWED
            ),
            "exact_smiles_overlap_allowed": EXACT_SMILES_OVERLAP_ALLOWED,
            "exact_pdb_overlap_allowed": EXACT_PDB_OVERLAP_ALLOWED,
            "g4_exclusion_scope_governing": G4_EXCLUSION_SCOPE_GOVERNING,
            "g4_exclusion_scope_sensitivity": (
                G4_EXCLUSION_SCOPE_SENSITIVITY
            ),
            "prior_cohorts_excluded": list(PRIOR_COHORTS_EXCLUDED),
            "require_p4_train_cross_leakage_gate_before_lock1": (
                REQUIRE_P4_TRAIN_CROSS_LEAKAGE_GATE_BEFORE_LOCK1
            ),
        },
        "cohort_diversity_contract": {
            "hard_min_independent_clusters": (
                HARD_MIN_INDEPENDENT_CLUSTERS
            ),
            "target_independent_clusters": TARGET_INDEPENDENT_CLUSTERS,
            "max_complexes_per_independent_cluster": (
                MAX_COMPLEXES_PER_INDEPENDENT_CLUSTER
            ),
            "cluster_attribution_policy": CLUSTER_ATTRIBUTION_POLICY,
            "multi_cluster_interface_leakage_rule": (
                MULTI_CLUSTER_INTERFACE_LEAKAGE_RULE
            ),
        },
        "statistical_analysis_plan": {
            "primary_endpoint": PRIMARY_ENDPOINT,
            "primary_endpoint_count": PRIMARY_ENDPOINT_COUNT,
            "primary_endpoints": [PRIMARY_ENDPOINT],
            "primary_endpoint_description": (
                "Paired top-1 success (PoseBusters-valid and "
                "symmetry-corrected heavy-atom RMSD <= 2.0 A) on ONE "
                "complex per independent binding-chain cluster (N "
                "clusters)."
            ),
            "primary_endpoint_test": PRIMARY_ENDPOINT_TEST,
            "primary_comparator_baseline": PRIMARY_COMPARATOR_BASELINE,
            "primary_endpoint_alpha": PRIMARY_ENDPOINT_ALPHA,
            "primary_multiple_testing_penalty": (
                PRIMARY_MULTIPLE_TESTING_PENALTY
            ),
            "primary_multiple_testing_adjustment": (
                PRIMARY_MULTIPLE_TESTING_ADJUSTMENT
            ),
            "secondary_endpoints_family": list(
                SECONDARY_ENDPOINTS_FAMILY
            ),
            "secondary_endpoint_count": SECONDARY_ENDPOINT_COUNT,
            "multiple_testing_correction": (
                SECONDARY_MULTIPLE_TESTING_CORRECTION
            ),
            "family_wise_alpha": FAMILY_WISE_ALPHA,
            "exploratory_only_claims_prohibited": True,
            "post_hoc_subgroup_promotion_prohibited": True,
            "affinity_kd_ki_pooling_prohibited": True,
            "power_analysis_unit": (
                "one complex per independent binding-chain cluster"
            ),
            "mde_target_power": DEFAULT_TARGET_POWER,
            "mde_alpha": PRIMARY_ENDPOINT_ALPHA,
            "mde_n_clusters_grid": list(MDE_N_CLUSTERS_GRID),
            "mde_discordance_rate_grid": list(
                MDE_DISCORDANCE_RATE_GRID
            ),
            "mde_delta_grid_percent_points": [
                float(v) for v in DELTA_GRID_PERCENT_POINTS
            ],
            "power_and_mde_grid": power_grid,
            "mde_discordance_sensitivity_grid": sensitivity_grid,
        },
        "stage1_5_findings_resolution": {
            "P2-01": {
                "finding": (
                    "Multi-cluster PDB attribution by lexicographic first "
                    "target hash lacks biological binding-chain "
                    "representativeness."
                ),
                "resolution": (
                    "Pre-register binding-chain-anchored 5 A heavy-atom "
                    "cluster attribution with deterministic contact-based "
                    "tie-break and fail-closed union leakage audit over all "
                    "contacting clusters."
                ),
                "implemented_by": "assign_binding_chain_cluster",
                "cluster_attribution_policy": (
                    CLUSTER_ATTRIBUTION_POLICY
                ),
                "multi_cluster_interface_leakage_rule": (
                    MULTI_CLUSTER_INTERFACE_LEAKAGE_RULE
                ),
                "binding_site_contact_cutoff_angstrom": (
                    BINDING_SITE_CONTACT_CUTOFF_ANGSTROM
                ),
            },
            "P1-02": {
                "finding": (
                    "Primary vs multiplicity-corrected secondary statistical "
                    "families were not pre-registered."
                ),
                "resolution": (
                    "Single primary endpoint with zero multiple-testing "
                    "penalty; secondary endpoint family controlled by "
                    "Holm-Bonferroni at FWER 0.05."
                ),
                "primary_endpoint": PRIMARY_ENDPOINT,
                "primary_endpoint_count": PRIMARY_ENDPOINT_COUNT,
                "multiple_testing_correction": (
                    SECONDARY_MULTIPLE_TESTING_CORRECTION
                ),
                "family_wise_alpha": FAMILY_WISE_ALPHA,
            },
            "P1-04": {
                "finding": (
                    "Cluster-unit power/MDE for the Sealed-R5 clustered "
                    "design was not reported."
                ),
                "resolution": (
                    "Cluster-unit primary analysis with exact McNemar "
                    "power/MDE grid over N=100,150,180 independent clusters "
                    "and discordance rates 0.15/0.20/0.25/0.30."
                ),
                "implemented_by": "compute_mcnemar_power_and_mde",
                "n_clusters_grid": list(MDE_N_CLUSTERS_GRID),
                "discordance_rate_grid": list(
                    MDE_DISCORDANCE_RATE_GRID
                ),
                "target_power": DEFAULT_TARGET_POWER,
            },
        },
    }
    contract["protocol_sha256"] = compute_protocol_v2_digest(contract)
    return contract


# ---------------------------------------------------------------------------
# Fail-closed protocol v2 validator
# ---------------------------------------------------------------------------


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
            errors.append(f"{path}: expected {list(expected)!r}, got {value!r}")
        return
    if value != expected:
        errors.append(f"{path}: expected {expected!r}, got {value!r}")


def _expect_number_le(
    errors: list[str],
    container: Mapping[str, Any],
    prefix: str,
    key: str,
    upper: float,
    *,
    allow_zero_lower_exclusive: bool = True,
) -> None:
    path = f"{prefix}.{key}" if prefix else key
    if key not in container:
        errors.append(f"{path}: missing")
        return
    value = container[key]
    if not _is_finite_number(value):
        errors.append(f"{path}: must be a finite number, got {value!r}")
        return
    number = float(value)
    lower_ok = number > 0.0 if allow_zero_lower_exclusive else number >= 0.0
    if not lower_ok or number > upper:
        errors.append(
            f"{path}: weakened/out-of-range threshold (must be <= "
            f"{upper!r} and satisfy lower bound), got {value!r}"
        )


def _expect_number_ge(
    errors: list[str],
    container: Mapping[str, Any],
    prefix: str,
    key: str,
    lower: float,
) -> None:
    path = f"{prefix}.{key}" if prefix else key
    if key not in container:
        errors.append(f"{path}: missing")
        return
    value = container[key]
    if not _is_finite_number(value):
        errors.append(f"{path}: must be a finite number, got {value!r}")
        return
    if float(value) < lower:
        errors.append(
            f"{path}: weakened/out-of-range threshold (must be >= "
            f"{lower!r}), got {value!r}"
        )


def _expect_int_range(
    errors: list[str],
    container: Mapping[str, Any],
    prefix: str,
    key: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> None:
    path = f"{prefix}.{key}" if prefix else key
    if key not in container:
        errors.append(f"{path}: missing")
        return
    value = container[key]
    if not _is_integer(value):
        errors.append(f"{path}: expected integer, got {value!r}")
        return
    if minimum is not None and value < minimum:
        errors.append(
            f"{path}: weakened/out-of-range integer (must be >= "
            f"{minimum}), got {value!r}"
        )
    if maximum is not None and value > maximum:
        errors.append(
            f"{path}: weakened/out-of-range integer (must be <= "
            f"{maximum}), got {value!r}"
        )


def _require_section(
    errors: list[str], contract: Mapping[str, Any], key: str
) -> Mapping[str, Any] | None:
    if key not in contract:
        errors.append(f"{key}: missing")
        return None
    section = contract[key]
    if not isinstance(section, Mapping):
        errors.append(f"{key}: must be a mapping")
        return None
    return section


def _validate_temporal_policy(
    errors: list[str], contract: Mapping[str, Any]
) -> None:
    section_name = "temporal_window_policy"
    section = _require_section(errors, contract, section_name)
    if section is None:
        return
    window_start = section.get("window_start_utc")
    if not isinstance(window_start, str):
        errors.append(
            f"{section_name}.window_start_utc: expected UTC timestamp string, "
            f"got {window_start!r}"
        )
    else:
        match = _WINDOW_START_RE.fullmatch(window_start)
        if match is None:
            errors.append(
                f"{section_name}.window_start_utc: invalid format "
                f"{window_start!r}"
            )
        elif match.group(1) not in ALLOWED_CANDIDATE_WINDOWS:
            errors.append(
                f"{section_name}.window_start_utc: date not in allowed "
                f"candidate windows {ALLOWED_CANDIDATE_WINDOWS}, "
                f"got {window_start!r}"
            )
    _expect_exact(errors, section, section_name, "window_end_utc", None)
    _expect_exact(
        errors,
        section,
        section_name,
        "provisional_pending_w1_feasibility_sync",
        False,
    )
    w1_sync = _require_section(errors, section, "w1_feasibility_sync")
    if w1_sync is not None:
        w1_prefix = f"{section_name}.w1_feasibility_sync"
        _expect_exact(
            errors,
            w1_sync,
            w1_prefix,
            "w1_evidence_json_path",
            W1_EVIDENCE_JSON_PATH,
        )
        _expect_exact(
            errors,
            w1_sync,
            w1_prefix,
            "w1_evidence_json_sha256",
            W1_EVIDENCE_JSON_SHA256,
        )
        _expect_exact(
            errors,
            w1_sync,
            w1_prefix,
            "target_150_met_strict_scope_through_2021",
            False,
        )
        _expect_exact(
            errors,
            w1_sync,
            w1_prefix,
            "owner_decision_required_for_target_150",
            True,
        )
    _expect_exact(
        errors,
        section,
        section_name,
        "allowed_candidate_windows",
        ALLOWED_CANDIDATE_WINDOWS,
    )
    _expect_exact(
        errors,
        section,
        section_name,
        "rcsb_release_date_field",
        RCSB_RELEASE_DATE_FIELD,
    )
    rationale = section.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        errors.append(f"{section_name}.rationale: missing or empty")
    else:
        for token in ("2025-01-01", "2024", "66", "65", "131", "150"):
            if token not in rationale:
                errors.append(
                    f"{section_name}.rationale: missing required feasibility "
                    f"fact {token!r}"
                )
    bounds = _require_section(
        errors, section, "window_feasibility_bounds"
    )
    if bounds is not None:
        bounds_prefix = f"{section_name}.window_feasibility_bounds"
        _expect_exact(
            errors,
            bounds,
            bounds_prefix,
            "post_2025_max_independent_clusters",
            POST_2025_MAX_INDEPENDENT_CLUSTERS,
        )
        _expect_exact(
            errors,
            bounds,
            bounds_prefix,
            "post_2024_max_novel_prefilter_passing_clusters",
            POST_2024_MAX_NOVEL_PREFILTER_CLUSTERS,
        )
        _expect_exact(
            errors,
            bounds,
            bounds_prefix,
            "post_2025_plus_2024_upper_bound_clusters",
            POST_2025_PLUS_2024_UPPER_BOUND,
        )
        _expect_exact(
            errors,
            bounds,
            bounds_prefix,
            "target_independent_clusters",
            TARGET_INDEPENDENT_CLUSTERS,
        )
        _expect_exact(
            errors,
            bounds,
            bounds_prefix,
            "shortfall_vs_target",
            TEMPORAL_SHORTFALL_VS_TARGET,
        )


def _validate_structural_and_ligand_invariants(
    errors: list[str], contract: Mapping[str, Any]
) -> None:
    name = "frozen_structural_and_ligand_invariants"
    section = _require_section(errors, contract, name)
    if section is None:
        return
    _expect_exact(errors, section, name, "exptl_method", EXPTL_METHOD)
    _expect_number_le(
        errors, section, name, "resolution_max_angstrom",
        RESOLUTION_MAX_ANGSTROM,
    )
    _expect_number_le(errors, section, name, "r_free_max", R_FREE_MAX)
    _expect_exact(
        errors, section, name, "occupancy_exact", OCCUPANCY_EXACT
    )
    _expect_exact(
        errors, section, name, "allow_altloc", ALLOW_ALTLOC
    )
    _expect_exact(
        errors,
        section,
        name,
        "allow_covalent_struct_conn",
        ALLOW_COVALENT_STRUCT_CONN,
    )
    _expect_exact(
        errors,
        section,
        name,
        "single_binding_site_required",
        SINGLE_BINDING_SITE_REQUIRED,
    )
    _expect_exact(
        errors,
        section,
        name,
        "complete_ccd_heavy_atoms_required",
        COMPLETE_CCD_HEAVY_ATOMS_REQUIRED,
    )
    _expect_exact(
        errors, section, name, "posebusters_version", POSEBUSTERS_VERSION
    )
    _expect_exact(
        errors,
        section,
        name,
        "posebusters_configs",
        POSEBUSTERS_CONFIGS,
    )
    _expect_exact(
        errors,
        section,
        name,
        "posebusters_pass_rate_required",
        POSEBUSTERS_PASS_RATE_REQUIRED,
    )
    _expect_int_range(
        errors, section, name, "heavy_atoms_min", minimum=HEAVY_ATOMS_MIN
    )
    _expect_int_range(
        errors, section, name, "heavy_atoms_max", maximum=HEAVY_ATOMS_MAX
    )
    heavy_min = section.get("heavy_atoms_min")
    heavy_max = section.get("heavy_atoms_max")
    if _is_integer(heavy_min) and _is_integer(heavy_max) and (
        heavy_min > heavy_max
    ):
        errors.append(
            f"{name}.heavy_atoms_min: must be <= heavy_atoms_max"
        )
    _expect_number_ge(
        errors, section, name, "mw_min_da", MW_MIN_DA
    )
    _expect_number_le(
        errors, section, name, "mw_max_da", MW_MAX_DA
    )
    mw_min = section.get("mw_min_da")
    mw_max = section.get("mw_max_da")
    if _is_finite_number(mw_min) and _is_finite_number(mw_max) and (
        float(mw_min) > float(mw_max)
    ):
        errors.append(f"{name}.mw_min_da: must be <= mw_max_da")
    _expect_int_range(
        errors,
        section,
        name,
        "rotatable_bonds_min",
        minimum=ROTATABLE_BONDS_MIN,
    )
    _expect_int_range(
        errors,
        section,
        name,
        "rotatable_bonds_max",
        maximum=ROTATABLE_BONDS_MAX,
    )
    rot_min = section.get("rotatable_bonds_min")
    rot_max = section.get("rotatable_bonds_max")
    if _is_integer(rot_min) and _is_integer(rot_max) and rot_min > rot_max:
        errors.append(
            f"{name}.rotatable_bonds_min: must be <= rotatable_bonds_max"
        )
    _expect_exact(
        errors,
        section,
        name,
        "require_fully_specified_stereo",
        REQUIRE_FULLY_SPECIFIED_STEREO,
    )
    _expect_exact(
        errors,
        section,
        name,
        "require_single_fragment",
        REQUIRE_SINGLE_FRAGMENT,
    )


def _validate_zero_leakage_invariants(
    errors: list[str], contract: Mapping[str, Any]
) -> None:
    name = "frozen_zero_leakage_invariants"
    section = _require_section(errors, contract, name)
    if section is None:
        return
    _expect_exact(
        errors, section, name, "mmseqs2_version", MMSEQS2_VERSION
    )
    _expect_exact(
        errors,
        section,
        name,
        "mmseqs2_binary_sha256",
        MMSEQS2_BINARY_SHA256,
    )
    _expect_number_le(
        errors,
        section,
        name,
        "full_chain_seq_identity_max",
        FULL_CHAIN_SEQ_IDENTITY_MAX,
    )
    _expect_exact(
        errors,
        section,
        name,
        "full_chain_canonical_span_rule",
        FULL_CHAIN_CANONICAL_SPAN_RULE,
    )
    _expect_exact(
        errors,
        section,
        name,
        "full_chain_primary_span_rule",
        FULL_CHAIN_PRIMARY_SPAN_RULE,
    )
    _expect_exact(
        errors,
        section,
        name,
        "full_chain_mandatory_sensitivity_analyses",
        FULL_CHAIN_MANDATORY_SENSITIVITY_ANALYSES,
    )
    _expect_number_le(
        errors,
        section,
        name,
        "binding_site_contact_cutoff_angstrom",
        BINDING_SITE_CONTACT_CUTOFF_ANGSTROM,
    )
    _expect_number_le(
        errors,
        section,
        name,
        "binding_site_seq_identity_max",
        BINDING_SITE_SEQ_IDENTITY_MAX,
    )
    _expect_exact(
        errors,
        section,
        name,
        "binding_site_alignment_mode",
        BINDING_SITE_ALIGNMENT_MODE,
    )
    _expect_number_le(
        errors,
        section,
        name,
        "ligand_ecfp4_tanimoto_max",
        LIGAND_ECFP4_TANIMOTO_MAX,
    )
    _expect_exact(
        errors,
        section,
        name,
        "ligand_ecfp4_morgan_radius",
        LIGAND_ECFP4_MORGAN_RADIUS,
    )
    _expect_exact(
        errors,
        section,
        name,
        "ligand_ecfp4_nbits",
        LIGAND_ECFP4_NBITS,
    )
    _expect_exact(
        errors,
        section,
        name,
        "exact_inchikey_overlap_allowed",
        EXACT_INCHIKEY_OVERLAP_ALLOWED,
    )
    _expect_exact(
        errors,
        section,
        name,
        "exact_smiles_overlap_allowed",
        EXACT_SMILES_OVERLAP_ALLOWED,
    )
    _expect_exact(
        errors,
        section,
        name,
        "exact_pdb_overlap_allowed",
        EXACT_PDB_OVERLAP_ALLOWED,
    )
    _expect_exact(
        errors,
        section,
        name,
        "g4_exclusion_scope_governing",
        G4_EXCLUSION_SCOPE_GOVERNING,
    )
    _expect_exact(
        errors,
        section,
        name,
        "g4_exclusion_scope_sensitivity",
        G4_EXCLUSION_SCOPE_SENSITIVITY,
    )
    _expect_exact(
        errors,
        section,
        name,
        "prior_cohorts_excluded",
        PRIOR_COHORTS_EXCLUDED,
    )
    _expect_exact(
        errors,
        section,
        name,
        "require_p4_train_cross_leakage_gate_before_lock1",
        REQUIRE_P4_TRAIN_CROSS_LEAKAGE_GATE_BEFORE_LOCK1,
    )


def _validate_cohort_diversity_contract(
    errors: list[str], contract: Mapping[str, Any]
) -> None:
    name = "cohort_diversity_contract"
    section = _require_section(errors, contract, name)
    if section is None:
        return
    _expect_int_range(
        errors,
        section,
        name,
        "hard_min_independent_clusters",
        minimum=HARD_MIN_INDEPENDENT_CLUSTERS,
    )
    _expect_int_range(
        errors,
        section,
        name,
        "target_independent_clusters",
        minimum=TARGET_INDEPENDENT_CLUSTERS,
    )
    _expect_exact(
        errors,
        section,
        name,
        "max_complexes_per_independent_cluster",
        MAX_COMPLEXES_PER_INDEPENDENT_CLUSTER,
    )
    _expect_exact(
        errors,
        section,
        name,
        "cluster_attribution_policy",
        CLUSTER_ATTRIBUTION_POLICY,
    )
    _expect_exact(
        errors,
        section,
        name,
        "multi_cluster_interface_leakage_rule",
        MULTI_CLUSTER_INTERFACE_LEAKAGE_RULE,
    )
    hard_min = section.get("hard_min_independent_clusters")
    target = section.get("target_independent_clusters")
    if _is_integer(hard_min) and _is_integer(target) and hard_min > target:
        errors.append(
            f"{name}.hard_min_independent_clusters: must be <= "
            "target_independent_clusters"
        )


def _close_enough(
    actual: Any, expected: Any, tolerance: float = 1e-8
) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return actual is expected
    if isinstance(expected, (int, float)) and isinstance(
        actual, (int, float)
    ):
        if not math.isfinite(float(actual)):
            return False
        return abs(float(actual) - float(expected)) <= tolerance * max(
            1.0, abs(float(expected))
        )
    return actual == expected


def _validate_power_cell(
    errors: list[str],
    prefix: str,
    cell: Any,
    expected: Mapping[str, Any],
) -> bool:
    ok = True
    if not isinstance(cell, Mapping):
        errors.append(f"{prefix}: must be a mapping")
        return False
    for key in ("n_clusters", "discordance_rate", "discordant_pairs_m"):
        if key not in cell or not _close_enough(
            cell.get(key), expected[key], tolerance=1e-9
        ):
            errors.append(
                f"{prefix}.{key}: mismatch with computed power/MDE value"
            )
            ok = False
    rows = cell.get("power_by_delta")
    expected_rows = expected["power_by_delta"]
    if not isinstance(rows, list) or len(rows) != len(expected_rows):
        errors.append(
            f"{prefix}.power_by_delta: must be a list of "
            f"{len(expected_rows)} delta rows"
        )
        return False
    for index, (row, exp_row) in enumerate(zip(rows, expected_rows)):
        row_prefix = f"{prefix}.power_by_delta[{index}]"
        if not isinstance(row, Mapping):
            errors.append(f"{row_prefix}: must be a mapping")
            ok = False
            continue
        if not _close_enough(
            row.get("delta_pp"), exp_row["delta_pp"], tolerance=1e-9
        ):
            errors.append(f"{row_prefix}.delta_pp: mismatch")
            ok = False
        for key in ("exact_power", "normal_approximation_power"):
            if not _close_enough(
                row.get(key), exp_row[key], tolerance=1e-8
            ):
                errors.append(
                    f"{row_prefix}.{key}: mismatch with computed value"
                )
                ok = False
    mde = cell.get("mde")
    expected_mde = expected["mde"]
    if not isinstance(mde, Mapping):
        errors.append(f"{prefix}.mde: must be a mapping")
        return False
    for key in (
        "discordant_pairs_m",
        "exact_enumeration_delta_fraction",
        "exact_enumeration_delta_percent_points",
        "exact_enumeration_power_at_mde",
        "normal_approximation_delta_fraction",
        "normal_approximation_delta_percent_points",
    ):
        if key not in mde or not _close_enough(
            mde.get(key), expected_mde[key], tolerance=1e-7
        ):
            errors.append(
                f"{prefix}.mde.{key}: mismatch with computed value"
            )
            ok = False
    return ok


def _validate_sap_into(
    errors: list[str],
    sap: Any,
    *,
    prefix: str,
    require_sensitivity_grid: bool,
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "primary_endpoint": None,
        "primary_endpoint_count": None,
        "secondary_endpoint_count": None,
        "multiple_testing_correction": None,
        "family_wise_alpha": None,
        "power_and_mde_grid_verified": False,
        "n_clusters_covered": [],
    }
    if not isinstance(sap, Mapping):
        errors.append(f"{prefix}: must be a mapping")
        return info

    primary = sap.get("primary_endpoint")
    if not isinstance(primary, str):
        errors.append(
            f"{prefix}.primary_endpoint: must be a single endpoint string, "
            f"got {primary!r}"
        )
    else:
        info["primary_endpoint"] = primary
        if primary != PRIMARY_ENDPOINT:
            errors.append(
                f"{prefix}.primary_endpoint: expected frozen endpoint "
                f"{PRIMARY_ENDPOINT!r}, got {primary!r}"
            )
    primary_count = sap.get("primary_endpoint_count")
    if "primary_endpoint_count" not in sap:
        errors.append(f"{prefix}.primary_endpoint_count: missing")
    elif not _is_integer(primary_count) or primary_count != 1:
        errors.append(
            f"{prefix}.primary_endpoint_count: must be exactly 1 primary "
            f"endpoint, got {primary_count!r}"
        )
    else:
        info["primary_endpoint_count"] = primary_count
    if "primary_endpoints" in sap:
        endpoints = sap.get("primary_endpoints")
        if (
            not isinstance(endpoints, (list, tuple))
            or len(endpoints) != 1
            or endpoints[0] != PRIMARY_ENDPOINT
        ):
            errors.append(
                f"{prefix}.primary_endpoints: must contain exactly the "
                f"single frozen primary endpoint, got {endpoints!r}"
            )
    _expect_exact(
        errors,
        sap,
        prefix,
        "primary_endpoint_test",
        PRIMARY_ENDPOINT_TEST,
    )
    _expect_exact(
        errors,
        sap,
        prefix,
        "primary_comparator_baseline",
        PRIMARY_COMPARATOR_BASELINE,
    )
    _expect_number_le(
        errors,
        sap,
        prefix,
        "primary_endpoint_alpha",
        PRIMARY_ENDPOINT_ALPHA,
    )
    _expect_exact(
        errors,
        sap,
        prefix,
        "primary_multiple_testing_penalty",
        PRIMARY_MULTIPLE_TESTING_PENALTY,
    )
    adjustment = sap.get("primary_multiple_testing_adjustment", _MISSING)
    if adjustment is not _MISSING and (
        not isinstance(adjustment, str) or adjustment != PRIMARY_MULTIPLE_TESTING_ADJUSTMENT
    ):
        errors.append(
            f"{prefix}.primary_multiple_testing_adjustment: expected "
            f"{PRIMARY_MULTIPLE_TESTING_ADJUSTMENT!r}, got {adjustment!r}"
        )

    _expect_exact(
        errors,
        sap,
        prefix,
        "secondary_endpoints_family",
        SECONDARY_ENDPOINTS_FAMILY,
    )
    secondary_family = sap.get("secondary_endpoints_family")
    if isinstance(secondary_family, (list, tuple)):
        info["secondary_endpoint_count"] = len(secondary_family)
    else:
        info["secondary_endpoint_count"] = None
    if "secondary_endpoint_count" in sap:
        _expect_exact(
            errors,
            sap,
            prefix,
            "secondary_endpoint_count",
            SECONDARY_ENDPOINT_COUNT,
        )
    mtc = sap.get("multiple_testing_correction", _MISSING)
    if mtc is _MISSING:
        errors.append(
            f"{prefix}.multiple_testing_correction: missing "
            "Holm-Bonferroni correction"
        )
    elif mtc != SECONDARY_MULTIPLE_TESTING_CORRECTION:
        errors.append(
            f"{prefix}.multiple_testing_correction: expected "
            f"{SECONDARY_MULTIPLE_TESTING_CORRECTION!r}, got {mtc!r}"
        )
    else:
        info["multiple_testing_correction"] = mtc
    _expect_number_le(
        errors,
        sap,
        prefix,
        "family_wise_alpha",
        FAMILY_WISE_ALPHA,
    )
    alpha_value = sap.get("family_wise_alpha")
    if _is_finite_number(alpha_value):
        info["family_wise_alpha"] = float(alpha_value)
    _expect_exact(
        errors,
        sap,
        prefix,
        "exploratory_only_claims_prohibited",
        True,
    )
    _expect_exact(
        errors,
        sap,
        prefix,
        "post_hoc_subgroup_promotion_prohibited",
        True,
    )
    _expect_exact(
        errors,
        sap,
        prefix,
        "affinity_kd_ki_pooling_prohibited",
        True,
    )

    grid = _require_section(errors, sap, "power_and_mde_grid")
    grid_ok = grid is not None
    if grid is not None:
        covered: list[int] = []
        for n in MDE_N_CLUSTERS_GRID:
            key = str(n)
            if key not in grid:
                errors.append(
                    f"{prefix}.power_and_mde_grid.{key}: missing"
                )
                grid_ok = False
                continue
            expected = compute_mcnemar_power_and_mde(
                n,
                discordance_rate=DEFAULT_DISCORDANCE_RATE,
                alpha=PRIMARY_ENDPOINT_ALPHA,
                target_power=DEFAULT_TARGET_POWER,
            )
            cell_ok = _validate_power_cell(
                errors,
                f"{prefix}.power_and_mde_grid.{key}",
                grid[key],
                expected,
            )
            if cell_ok:
                covered.append(n)
            else:
                grid_ok = False
        info["n_clusters_covered"] = sorted(covered)
        info["power_and_mde_grid_verified"] = grid_ok and len(covered) == len(
            MDE_N_CLUSTERS_GRID
        )

    sensitivity = sap.get("mde_discordance_sensitivity_grid", _MISSING)
    if sensitivity is _MISSING:
        if require_sensitivity_grid:
            errors.append(
                f"{prefix}.mde_discordance_sensitivity_grid: missing"
            )
    else:
        if not isinstance(sensitivity, Mapping):
            errors.append(
                f"{prefix}.mde_discordance_sensitivity_grid: must be a "
                "mapping"
            )
        else:
            for n in MDE_N_CLUSTERS_GRID:
                n_key = str(n)
                n_entry = sensitivity.get(n_key)
                if not isinstance(n_entry, Mapping):
                    errors.append(
                        f"{prefix}.mde_discordance_sensitivity_grid.{n_key}: "
                        "missing or not a mapping"
                    )
                    continue
                for rate in MDE_DISCORDANCE_RATE_GRID:
                    rate_key = f"{rate:.2f}"
                    if rate_key not in n_entry:
                        errors.append(
                            f"{prefix}.mde_discordance_sensitivity_grid."
                            f"{n_key}.{rate_key}: missing"
                        )
                        continue
                    expected_mde = compute_mcnemar_power_and_mde(
                        n,
                        discordance_rate=rate,
                        alpha=PRIMARY_ENDPOINT_ALPHA,
                        target_power=DEFAULT_TARGET_POWER,
                    )["mde"]
                    mde_entry = n_entry[rate_key]
                    if not isinstance(mde_entry, Mapping):
                        errors.append(
                            f"{prefix}.mde_discordance_sensitivity_grid."
                            f"{n_key}.{rate_key}: must be a mapping"
                        )
                        continue
                    for key in (
                        "discordant_pairs_m",
                        "exact_enumeration_delta_fraction",
                        "exact_enumeration_delta_percent_points",
                        "normal_approximation_delta_fraction",
                        "normal_approximation_delta_percent_points",
                    ):
                        if not _close_enough(
                            mde_entry.get(key),
                            expected_mde[key],
                            tolerance=1e-7,
                        ):
                            errors.append(
                                f"{prefix}.mde_discordance_sensitivity_grid."
                                f"{n_key}.{rate_key}.{key}: mismatch with "
                                "computed value"
                            )
    return info


def _validate_sap(
    errors: list[str], contract: Mapping[str, Any]
) -> None:
    name = "statistical_analysis_plan"
    sap = _require_section(errors, contract, name)
    if sap is None:
        return
    _validate_sap_into(
        errors,
        sap,
        prefix=name,
        require_sensitivity_grid=True,
    )


def _validate_findings_resolution(
    errors: list[str], contract: Mapping[str, Any]
) -> None:
    name = "stage1_5_findings_resolution"
    section = _require_section(errors, contract, name)
    if section is None:
        return
    for finding in ("P2-01", "P1-02", "P1-04"):
        if finding not in section:
            errors.append(f"{name}.{finding}: missing")
        elif not isinstance(section[finding], Mapping):
            errors.append(f"{name}.{finding}: must be a mapping")
    p2 = section.get("P2-01")
    if isinstance(p2, Mapping):
        _expect_exact(
            errors,
            p2,
            f"{name}.P2-01",
            "cluster_attribution_policy",
            CLUSTER_ATTRIBUTION_POLICY,
        )
        _expect_exact(
            errors,
            p2,
            f"{name}.P2-01",
            "multi_cluster_interface_leakage_rule",
            MULTI_CLUSTER_INTERFACE_LEAKAGE_RULE,
        )
    p1_02 = section.get("P1-02")
    if isinstance(p1_02, Mapping):
        _expect_exact(
            errors,
            p1_02,
            f"{name}.P1-02",
            "primary_endpoint",
            PRIMARY_ENDPOINT,
        )
        _expect_exact(
            errors,
            p1_02,
            f"{name}.P1-02",
            "primary_endpoint_count",
            PRIMARY_ENDPOINT_COUNT,
        )
        _expect_exact(
            errors,
            p1_02,
            f"{name}.P1-02",
            "multiple_testing_correction",
            SECONDARY_MULTIPLE_TESTING_CORRECTION,
        )
        _expect_exact(
            errors,
            p1_02,
            f"{name}.P1-02",
            "family_wise_alpha",
            FAMILY_WISE_ALPHA,
        )


def validate_protocol_v2_contract(contract: Any) -> dict[str, Any]:
    """Fail-closed validator for the Sealed-R5 Protocol v2 contract.

    Returns ``{"valid": bool, "errors": list[str], "digest_verified": bool}``
    and never raises on malformed contract content. Any weakened threshold,
    governance violation, claim-flag true value, multiple primary endpoint,
    missing Holm-Bonferroni correction, or digest mismatch invalidates it.
    """
    errors: list[str] = []
    digest_verified = False
    if not isinstance(contract, Mapping):
        return {
            "valid": False,
            "errors": ["contract: must be a mapping"],
            "digest_verified": False,
        }

    _expect_exact(errors, contract, "", "schema_id", SCHEMA_ID)
    _expect_exact(errors, contract, "", "protocol_version", PROTOCOL_VERSION)
    _expect_exact(
        errors, contract, "", "status", STATUS_DRAFT_AWAITING_OWNER_APPROVAL
    )
    _expect_exact(
        errors, contract, "", "v1_reference_doc", V1_REFERENCE_DOC
    )
    _expect_exact(errors, contract, "", "v2_spec_doc", V2_SPEC_DOC)
    _expect_exact(
        errors,
        contract,
        "",
        "supersedes_v1_only_upon_owner_approval",
        True,
    )
    _expect_exact(
        errors, contract, "", "v1_historical_record_preserved", True
    )
    _expect_exact(errors, contract, "", "locked_v1_exists", False)
    _expect_exact(errors, contract, "", "vault_sealed", False)
    _expect_exact(errors, contract, "", "stage2_training_authorized", False)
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
        for key in CLAIM_FLAGS:
            if key not in claim_flags:
                errors.append(f"claim_flags.{key}: missing")
            elif claim_flags[key] is not False:
                errors.append(
                    f"claim_flags.{key}: must be False, got "
                    f"{claim_flags[key]!r}"
                )
        for key, value in claim_flags.items():
            if key not in CLAIM_FLAGS and value is not False:
                errors.append(
                    f"claim_flags.{key}: unexpected non-false claim flag "
                    f"{value!r}"
                )

    generated_at = contract.get("generated_at_utc")
    if not isinstance(generated_at, str) or not generated_at.strip():
        errors.append("generated_at_utc: missing or invalid timestamp")

    _validate_temporal_policy(errors, contract)
    _validate_structural_and_ligand_invariants(errors, contract)
    _validate_zero_leakage_invariants(errors, contract)
    _validate_cohort_diversity_contract(errors, contract)
    _validate_sap(errors, contract)
    _validate_findings_resolution(errors, contract)

    digest = contract.get("protocol_sha256")
    if not isinstance(digest, str) or not _SHA256_HEX_RE.fullmatch(digest):
        errors.append("protocol_sha256: missing or invalid SHA-256 digest")
    else:
        try:
            computed = compute_protocol_v2_digest(contract)
        except (TypeError, ValueError) as exc:
            errors.append(f"protocol_sha256: digest computation error: {exc}")
        else:
            digest_verified = hmac.compare_digest(digest, computed)
            if not digest_verified:
                errors.append(
                    "protocol_sha256: digest mismatch against canonical "
                    "contract payload"
                )

    return {
        "valid": not errors and digest_verified,
        "errors": errors,
        "digest_verified": digest_verified,
    }


def assert_valid_protocol_v2_contract(contract: Any) -> None:
    """Raise ``ValueError`` if the Protocol v2 contract fails validation."""
    result = validate_protocol_v2_contract(contract)
    if not result["valid"]:
        details = "; ".join(result["errors"]) or "unknown_validation_error"
        raise ValueError(
            f"Sealed-R5 Protocol v2 contract validation failed "
            f"(digest_verified={result['digest_verified']}): {details}"
        )


def evaluate_preregistered_sap_contract(
    sap_spec: Mapping[str, Any],
) -> dict[str, Any]:
    """Fail-closed evaluation of a pre-registered SAP specification.

    Accepts either the SAP mapping itself or a full Protocol v2 contract
    mapping containing ``statistical_analysis_plan``. Returns parsed fields
    and all errors; ``valid`` is True only when every pre-registered rule
    (single primary endpoint, Holm-Bonferroni secondary family, prohibitions,
    and embedded power/MDE grid) passes.
    """
    errors: list[str] = []
    if not isinstance(sap_spec, Mapping):
        return {
            "valid": False,
            "errors": ["sap: must be a mapping"],
            "claim_flags": dict(CLAIM_FLAGS),
            "primary_endpoint": None,
            "primary_endpoint_count": None,
            "secondary_endpoint_count": None,
            "multiple_testing_correction": None,
            "family_wise_alpha": None,
            "power_and_mde_grid_verified": False,
            "n_clusters_covered": [],
        }
    sap: Mapping[str, Any] = sap_spec
    if (
        "primary_endpoint" not in sap_spec
        and isinstance(sap_spec.get("statistical_analysis_plan"), Mapping)
    ):
        sap = sap_spec["statistical_analysis_plan"]
    info = _validate_sap_into(
        errors,
        sap,
        prefix="statistical_analysis_plan",
        require_sensitivity_grid=False,
    )
    return {
        "valid": not errors,
        "errors": errors,
        "claim_flags": dict(CLAIM_FLAGS),
        "primary_endpoint": info["primary_endpoint"],
        "primary_endpoint_count": info["primary_endpoint_count"],
        "secondary_endpoint_count": info["secondary_endpoint_count"],
        "multiple_testing_correction": info["multiple_testing_correction"],
        "family_wise_alpha": info["family_wise_alpha"],
        "power_and_mde_grid_verified": info["power_and_mde_grid_verified"],
        "n_clusters_covered": info["n_clusters_covered"],
    }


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
            "Generate and self-validate the Sealed-R5 Protocol v2 draft "
            "contract evidence JSON (pure stdlib, zero-Torch, no network)."
        )
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=EVIDENCE_JSON,
        help="Output JSON path (default: committed evidence path).",
    )
    parser.add_argument(
        "--window-start-utc",
        default=DEFAULT_WINDOW_START_UTC,
        help=(
            "Provisional temporal window start UTC "
            f"(default: {DEFAULT_WINDOW_START_UTC})."
        ),
    )
    args = parser.parse_args(argv)

    contract = build_protocol_v2_contract(
        window_start_utc=args.window_start_utc
    )
    write_evidence_json_atomic(args.output, contract)
    reloaded = json.loads(args.output.read_text(encoding="utf-8"))
    assert_valid_protocol_v2_contract(reloaded)
    reloaded["protocol_sha256"]
    summary = {
        "schema_id": reloaded["schema_id"],
        "protocol_version": reloaded["protocol_version"],
        "status": reloaded["status"],
        "protocol_sha256": reloaded["protocol_sha256"],
        "output": str(args.output),
        "bytes": args.output.stat().st_size,
        "valid": True,
    }
    print(json.dumps(summary, sort_keys=True))
    return 0


__all__ = [
    "SCHEMA_ID",
    "PROTOCOL_VERSION",
    "STAGE",
    "V1_REFERENCE_DOC",
    "V2_SPEC_DOC",
    "CLAIM_FLAGS",
    "G4_STATUS",
    "G6_STATUS",
    "STAGE2_TRAINING_AUTHORIZED",
    "STATUS_DRAFT_AWAITING_OWNER_APPROVAL",
    "SINGLE_SHOT_LOCK2_AUTO_DEMOTION_TARGET",
    "ROOT",
    "EVIDENCE_DIR",
    "EVIDENCE_JSON",
    "DEFAULT_WINDOW_START_UTC",
    "WINDOW_END_UTC",
    "ALLOWED_CANDIDATE_WINDOWS",
    "TEMPORAL_RATIONALE",
    "EXPTL_METHOD",
    "RESOLUTION_MAX_ANGSTROM",
    "R_FREE_MAX",
    "OCCUPANCY_EXACT",
    "POSEBUSTERS_VERSION",
    "POSEBUSTERS_CONFIGS",
    "POSEBUSTERS_PASS_RATE_REQUIRED",
    "HEAVY_ATOMS_MIN",
    "HEAVY_ATOMS_MAX",
    "MW_MIN_DA",
    "MW_MAX_DA",
    "ROTATABLE_BONDS_MIN",
    "ROTATABLE_BONDS_MAX",
    "MMSEQS2_VERSION",
    "MMSEQS2_BINARY_SHA256",
    "FULL_CHAIN_SEQ_IDENTITY_MAX",
    "FULL_CHAIN_CANONICAL_SPAN_RULE",
    "BINDING_SITE_CONTACT_CUTOFF_ANGSTROM",
    "BINDING_SITE_SEQ_IDENTITY_MAX",
    "BINDING_SITE_ALIGNMENT_MODE",
    "LIGAND_ECFP4_TANIMOTO_MAX",
    "LIGAND_ECFP4_MORGAN_RADIUS",
    "LIGAND_ECFP4_NBITS",
    "G4_EXCLUSION_SCOPE_GOVERNING",
    "G4_EXCLUSION_SCOPE_SENSITIVITY",
    "PRIOR_COHORTS_EXCLUDED",
    "HARD_MIN_INDEPENDENT_CLUSTERS",
    "TARGET_INDEPENDENT_CLUSTERS",
    "MAX_COMPLEXES_PER_INDEPENDENT_CLUSTER",
    "CLUSTER_ATTRIBUTION_POLICY",
    "MULTI_CLUSTER_INTERFACE_LEAKAGE_RULE",
    "PRIMARY_ENDPOINT",
    "PRIMARY_ENDPOINT_COUNT",
    "PRIMARY_ENDPOINT_TEST",
    "PRIMARY_COMPARATOR_BASELINE",
    "PRIMARY_ENDPOINT_ALPHA",
    "SECONDARY_ENDPOINTS_FAMILY",
    "SECONDARY_MULTIPLE_TESTING_CORRECTION",
    "FAMILY_WISE_ALPHA",
    "MDE_N_CLUSTERS_GRID",
    "MDE_DISCORDANCE_RATE_GRID",
    "DELTA_GRID_PERCENT_POINTS",
    "ATTRIBUTION_STATUS_ASSIGNED",
    "ATTRIBUTION_STATUS_UNKNOWN",
    "ATTRIBUTION_MODE_SINGLE",
    "ATTRIBUTION_MODE_MULTI",
    "exact_mcnemar_two_sided_p",
    "holm_bonferroni_adjust",
    "compute_mcnemar_power_and_mde",
    "assign_binding_chain_cluster",
    "assign_binding_chain_clusters_batch",
    "compute_protocol_v2_digest",
    "build_protocol_v2_contract",
    "validate_protocol_v2_contract",
    "assert_valid_protocol_v2_contract",
    "evaluate_preregistered_sap_contract",
    "write_evidence_json_atomic",
    "main",
]


if __name__ == "__main__":
    sys.exit(main())
