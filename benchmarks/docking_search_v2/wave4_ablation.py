#!/usr/bin/env python3
"""Step 7 Priority 2 Wave 4 empirical A/B ablation runner.

Standalone benchmark runner: it never imports ``tools/`` or ``torch``.  It runs
the flagship ``v2+ils+r35`` docking pipeline on the four local public cohorts
with the exact frozen evaluation configuration and a 4-way opt-in matrix:

    A0 = default
    A1 = guided_seeds=True
    A2 = post_relax=True
    A3 = guided_seeds=True + post_relax=True

For each case/config it evaluates the product top-5 poses with PoseBusters
0.3.1 redock and symmetry-corrected RDKit heavy-atom RMSD, records timings,
post-relax coordinate-only diagnostics, and a separate *post-hoc* offline
fixed-radius GB polar proxy re-rank diagnostic (weight 0.05, element radii and
ligand partial charges matching post_relax).  The offline re-rank never alters
product scores or rankings.  All claims remain False.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import statistics
import sys
import time
from typing import Any, Mapping, Sequence


SCHEMA_ID = "betelgeuze.step7_wave4_ablation_report/1.0.0"
PROTOCOL_ID = "step7-wave4-ablation-4way/1.0.0"
BASE_COMMIT = "594872c21403900a6b495eaa99309e22751ef597"
CONFIG_NAMES = ("A0", "A1", "A2", "A3")
CONFIG_DESCRIPTIONS = {
    "A0": "default flagship v2+ils+r35",
    "A1": "guided_seeds=True",
    "A2": "post_relax=True (coordinate-only, product scores/ranking kept)",
    "A3": "guided_seeds=True + post_relax=True",
}
CONFIG_OVERRIDES = {
    "A0": {},
    "A1": {"guided_seeds": True},
    "A2": {"post_relax": True},
    "A3": {"guided_seeds": True, "post_relax": True},
}
EVAL_CONFIG = {
    "top_k": 5,
    "refine": True,
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_exhaustiveness": 16,
    "ils_mc_steps": 0,
    "ils_n_polish": 32,
    "ils_thread_count": 4,
    "ils_grid_spacing": 0.30,
    "rescorer_r2_enabled": True,
    "rescorer_r2_model": "default",
    "rescorer_r3_model": "r35",
}
COHORT_ORDER = ("casf85", "posebusters120", "pb_unseen", "sealed_r3")
DEFAULT_MANIFEST_PATHS = {
    "casf85": "/tmp/betelgeuze_casf85/manifest.json",
    "posebusters120": "/tmp/betelgeuze_posebusters_ext/manifest.json",
    "pb_unseen": "/tmp/betelgeuze_pb_unseen/manifest.json",
    "sealed_r3": (
        "/home/betelgeuze/.gemini/antigravity/brain/"
        "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/"
        "sealed_r3_manifest.json"
    ),
}
DEFAULT_SMINA_CACHE_DIR = (
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3"
)
DEFAULT_PRIOR_R35_DIR = (
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35"
)
DEFAULT_REPORT_PATH = (
    "benchmarks/docking_search_v2/evidence/wave4_ablation_report.json"
)
DEFAULT_MARKDOWN_PATH = (
    "benchmarks/docking_search_v2/evidence/wave4_ablation_report.md"
)
DEFAULT_COMPACT_PATH = (
    "benchmarks/docking_search_v2/evidence/wave4_ablation_outcomes.json"
)
GBSA_WEIGHT = 0.05
PB_RMSD_SUCCESS_ANGSTROM = 2.0
SOURCE_C_GROUP = "sealed_r3_sourceC_new_rcsb_2024_2026"
COHORT_LABELS = (
    ("CASF-85", "casf85"),
    ("PB-120", "posebusters120"),
    ("PB-Unseen-100", "pb_unseen"),
    ("Sealed-R3", "sealed_r3"),
    ("Source C-87", "source_c_87"),
    ("Drug-like-398", "drug_like_398"),
    ("All-485", "all_485"),
)
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_json(value: Any) -> str:
    payload = json.dumps(
        value, allow_nan=False, ensure_ascii=True, sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def _as_bool(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, float) and math.isnan(value):
        return False
    return bool(value)


def categorize_pb_failure(name: str) -> str:
    lowered = str(name).lower()
    if "chirality" in lowered or "stereo" in lowered:
        return "stereochemistry"
    if "bond_length" in lowered:
        return "bond_lengths"
    if "bond_angle" in lowered:
        return "bond_angles"
    if "steric" in lowered or "clash" in lowered:
        return "steric_clash"
    if "flat" in lowered:
        return "flatness"
    if "energy" in lowered:
        return "internal_energy"
    if "volume_overlap" in lowered:
        return "volume_overlap"
    if "distance" in lowered:
        return "distance"
    if (
        "loaded" in lowered
        or "sanit" in lowered
        or "inchi" in lowered
        or "connected" in lowered
        or "formula" in lowered
        or "bonds" in lowered
    ):
        return "chemical_sanity"
    if "cofactor" in lowered or "waters" in lowered:
        return "cofactor_water"
    return "other"


def failure_categories(fails: Sequence[str]) -> list[str]:
    return sorted({categorize_pb_failure(name) for name in fails})


def pose_result(
    *,
    rank: int,
    candidate_id: str,
    score: float,
    rmsd: float | None,
    pb_chem_valid: bool,
    pb_fails: Sequence[str],
) -> dict[str, Any]:
    fails = [str(item) for item in pb_fails]
    return {
        "rank": int(rank),
        "candidate_id": str(candidate_id),
        "score": float(score),
        "rmsd": None if rmsd is None else float(rmsd),
        "pb_chem_valid": bool(pb_chem_valid),
        "pb_fails": fails,
        "pb_failure_categories": failure_categories(fails),
        "pb_valid_and_le2": bool(
            pb_chem_valid
            and rmsd is not None
            and float(rmsd) <= PB_RMSD_SUCCESS_ANGSTROM
        ),
    }


def summarize_pose_results(pose_results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    top3 = pose_results[:3]
    top5 = pose_results[:5]
    top1 = pose_results[0] if pose_results else None
    return {
        "success_top1": bool(top1 and top1.get("pb_valid_and_le2") is True),
        "success_top3": any(p.get("pb_valid_and_le2") is True for p in top3),
        "success_top5": any(p.get("pb_valid_and_le2") is True for p in top5),
        "pb_chem_valid_top1": bool(top1 and top1.get("pb_chem_valid") is True),
        "pb_chem_valid_top5_any": any(
            p.get("pb_chem_valid") is True for p in top5
        ),
        "top1_rmsd": None if top1 is None else top1.get("rmsd"),
        "top1_candidate_id": None if top1 is None else top1.get("candidate_id"),
        "top1_score": None if top1 is None else top1.get("score"),
        "top1_pb_fails": [] if top1 is None else list(top1.get("pb_fails", [])),
        "top1_pb_failure_categories": (
            [] if top1 is None else list(top1.get("pb_failure_categories", []))
        ),
        "pb_failure_categories_top5_poses": sorted(
            {
                category
                for pose in top5
                for category in pose.get("pb_failure_categories", [])
            }
        ),
    }


def select_gbsa_rerank(
    pose_results: Sequence[Mapping[str, Any]],
    gb_energies: Sequence[float],
    *,
    gb_weight: float = GBSA_WEIGHT,
) -> dict[str, Any]:
    """Post-hoc offline GB-polar proxy rerank of product top-k poses.

    Lower fixed-radius GB polar energy is selected.  This ONLY produces a
    diagnostic selection; it never changes product scores or rankings.
    """

    energies = [float(value) for value in gb_energies]
    if len(energies) != len(pose_results) or not pose_results:
        return {
            "post_hoc_diagnostic": True,
            "does_not_change_product_scores": True,
            "available": False,
            "gb_weight": float(gb_weight),
            "pose_count": len(pose_results),
            "gb_energies": energies,
            "weighted_gb_energies": [],
            "selected_rank": None,
            "selected_candidate_id": None,
            "selected_gb_energy": None,
            "selected_weighted_gb_energy": None,
            "selection_changed_vs_product_top1": False,
            "top1_pb_valid_and_le2": False,
            "top1_pb_chem_valid": False,
            "top1_rmsd": None,
            "top1_pb_fails": [],
        }
    weighted = [float(gb_weight) * value for value in energies]
    selected_index = min(
        range(len(energies)),
        key=lambda idx: (weighted[idx], int(pose_results[idx].get("rank", idx + 1)), str(pose_results[idx].get("candidate_id", ""))),
    )
    selected = pose_results[selected_index]
    return {
        "post_hoc_diagnostic": True,
        "does_not_change_product_scores": True,
        "available": True,
        "gb_weight": float(gb_weight),
        "pose_count": len(pose_results),
        "gb_energies": energies,
        "weighted_gb_energies": weighted,
        "selected_index": int(selected_index),
        "selected_rank": int(selected.get("rank", selected_index + 1)),
        "selected_candidate_id": str(selected.get("candidate_id", "")),
        "selected_gb_energy": float(energies[selected_index]),
        "selected_weighted_gb_energy": float(weighted[selected_index]),
        "selection_changed_vs_product_top1": bool(selected_index != 0),
        "top1_pb_valid_and_le2": bool(
            selected.get("pb_valid_and_le2") is True
        ),
        "top1_pb_chem_valid": bool(selected.get("pb_chem_valid") is True),
        "top1_rmsd": selected.get("rmsd"),
        "top1_pb_fails": list(selected.get("pb_fails", [])),
    }


def mcnemar_exact_test(
    first: Sequence[bool],
    second: Sequence[bool],
) -> dict[str, Any]:
    """Exact two-sided McNemar test on paired binary outcomes."""

    first_list = [bool(value) for value in first]
    second_list = [bool(value) for value in second]
    if len(first_list) != len(second_list):
        raise ValueError("paired success sequences must have equal length")
    b = sum(1 for a, c in zip(first_list, second_list) if a and not c)
    c = sum(1 for a, d in zip(first_list, second_list) if d and not a)
    n = b + c
    if n == 0:
        p_value = 1.0
    else:
        tail = sum(math.comb(n, k) for k in range(0, min(b, c) + 1))
        p_value = min(1.0, 2.0 * tail / float(2**n))
    return {
        "n_paired": len(first_list),
        "discordant_first_only": int(b),
        "discordant_second_only": int(c),
        "p_value": float(p_value),
        "method": "exact two-sided McNemar binomial test",
    }


def _rate_block(success_count: int, n: int) -> dict[str, Any]:
    rate = float(success_count) / float(n) if n > 0 else None
    return {
        "success": int(success_count),
        "n": int(n),
        "rate": rate,
        "pct": None if rate is None else 100.0 * rate,
    }


def _summary_stats(values: Sequence[float]) -> dict[str, Any]:
    numbers = [float(value) for value in values if math.isfinite(float(value))]
    if not numbers:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "p95": None,
            "min": None,
            "max": None,
            "sum": 0.0,
        }
    ordered = sorted(numbers)
    p95_index = min(len(ordered) - 1, int(math.ceil(0.95 * len(ordered))) - 1)
    return {
        "n": len(numbers),
        "mean": float(statistics.fmean(numbers)),
        "median": float(statistics.median(numbers)),
        "p95": float(ordered[p95_index]),
        "min": float(min(numbers)),
        "max": float(max(numbers)),
        "sum": float(sum(numbers)),
    }


def _cohort_case_ids(
    cases: Sequence[Mapping[str, Any]],
) -> dict[str, list[str]]:
    all_ids = [str(case["case_id"]) for case in cases]
    source_c = [
        str(case["case_id"])
        for case in cases
        if str(case.get("source_group") or "") == SOURCE_C_GROUP
    ]
    source_c_set = set(source_c)
    cohorts = {
        "CASF-85": [
            str(case["case_id"]) for case in cases if case["cohort"] == "casf85"
        ],
        "PB-120": [
            str(case["case_id"])
            for case in cases
            if case["cohort"] == "posebusters120"
        ],
        "PB-Unseen-100": [
            str(case["case_id"])
            for case in cases
            if case["cohort"] == "pb_unseen"
        ],
        "Sealed-R3": [
            str(case["case_id"])
            for case in cases
            if case["cohort"] == "sealed_r3"
        ],
        "Source C-87": source_c,
        "Drug-like-398": [
            cid for cid in all_ids if cid not in source_c_set
        ],
        "All-485": all_ids,
    }
    return cohorts


COHORT_SELECTOR_ALIASES = {
    "casf85": "casf85",
    "casf-85": "casf85",
    "pb120": "posebusters120",
    "posebusters120": "posebusters120",
    "posebusters_120": "posebusters120",
    "pb_unseen": "pb_unseen",
    "pb-unseen-100": "pb_unseen",
    "pb_unseen_100": "pb_unseen",
    "pb100": "pb_unseen",
    "sealed_r3": "sealed_r3",
    "sealed-r3": "sealed_r3",
    "source_c_87": "source_c_87",
    "source-c-87": "source_c_87",
    "source_c": "source_c_87",
    "drug_like_398": "drug_like_398",
    "drug-like-398": "drug_like_398",
    "all": "all_485",
    "all_485": "all_485",
    "all-485": "all_485",
}


def select_cases(
    cases: Sequence[Mapping[str, Any]],
    cohort_selectors: Sequence[str] | str | None,
) -> list[dict[str, Any]]:
    """Deterministically select a union of documented cohort subsets."""

    if cohort_selectors is None:
        tokens = ["all"]
    elif isinstance(cohort_selectors, str):
        tokens = [
            token.strip()
            for token in cohort_selectors.split(",")
            if token.strip()
        ]
    else:
        tokens = []
        for item in cohort_selectors:
            tokens.extend(
                token.strip() for token in str(item).split(",") if token.strip()
            )
    if not tokens:
        tokens = ["all"]
    canonical: set[str] = set()
    for token in tokens:
        key = token.strip().lower()
        if key not in COHORT_SELECTOR_ALIASES:
            raise ValueError(
                f"unknown cohort selector {token!r}; expected one of "
                f"{sorted(COHORT_SELECTOR_ALIASES)}"
            )
        canonical.add(COHORT_SELECTOR_ALIASES[key])
    if "all_485" in canonical:
        return [dict(case) for case in cases]
    selected_ids: set[str] = set()
    for case in cases:
        cid = str(case["case_id"])
        cohort = case["cohort"]
        source_group = str(case.get("source_group") or "")
        if "casf85" in canonical and cohort == "casf85":
            selected_ids.add(cid)
        if "posebusters120" in canonical and cohort == "posebusters120":
            selected_ids.add(cid)
        if "pb_unseen" in canonical and cohort == "pb_unseen":
            selected_ids.add(cid)
        if "sealed_r3" in canonical and cohort == "sealed_r3":
            selected_ids.add(cid)
        if (
            "source_c_87" in canonical
            and cohort == "sealed_r3"
            and source_group == SOURCE_C_GROUP
        ):
            selected_ids.add(cid)
        if "drug_like_398" in canonical and source_group != SOURCE_C_GROUP:
            selected_ids.add(cid)
    return [dict(case) for case in cases if str(case["case_id"]) in selected_ids]


def _compact_post_relax(summary: Mapping[str, Any]) -> dict[str, Any]:
    poses_raw = summary.get("poses")
    poses: list[dict[str, Any]] = []
    if isinstance(poses_raw, Sequence) and not isinstance(poses_raw, (str, bytes)):
        for pose in poses_raw:
            if not isinstance(pose, Mapping):
                continue
            poses.append(
                {
                    "rank": int(pose.get("rank", 0)),
                    "accepted": bool(pose.get("accepted")),
                    "energy_before": float(pose.get("energy_before", 0.0)),
                    "energy_after": float(pose.get("energy_after", 0.0)),
                    "energy_delta": float(pose.get("energy_delta", 0.0)),
                    "gb_energy_before": float(pose.get("gb_energy_before", 0.0)),
                    "gb_energy_after": float(pose.get("gb_energy_after", 0.0)),
                    "pb_valid_before": bool(pose.get("pb_valid_before")),
                    "pb_valid_after": bool(pose.get("pb_valid_after")),
                    "iterations": int(pose.get("iterations", 0)),
                    "max_displacement": float(pose.get("max_displacement", 0.0)),
                }
            )
    validity_preserved = all(
        bool(p["pb_valid_before"]) == bool(p["pb_valid_after"]) for p in poses
    )
    return {
        "enabled": bool(summary.get("enabled", True)),
        "accepted_count": int(summary.get("accepted_count", 0)),
        "rejected_count": int(summary.get("rejected_count", 0)),
        "relaxed_count": int(summary.get("relaxed_count", len(poses))),
        "top_k": int(summary.get("top_k", len(poses))),
        "gb_weight": float(summary.get("gb_weight", GBSA_WEIGHT)),
        "backend": str(summary.get("backend", "")),
        "gb_model": str(summary.get("gb_model", "")),
        "iterations_budget": int(summary.get("iterations_budget", 0)),
        "max_displacement_angstrom": float(
            summary.get("max_displacement_angstrom", 0.0)
        ),
        "timings_sec": float(summary.get("timings_sec", 0.0)),
        "poses": poses,
        "pb_validity_preserved": bool(validity_preserved),
        "pb_validity_regression_count": sum(
            1
            for p in poses
            if p["pb_valid_before"] and not p["pb_valid_after"]
        ),
        "energy_delta_case_total": float(
            sum(p["energy_delta"] for p in poses)
        ),
        "gb_energy_delta_case_total": float(
            sum(p["gb_energy_after"] - p["gb_energy_before"] for p in poses)
        ),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }


def _case_gbsa_value(
    outcomes_by_case: Mapping[str, Mapping[str, Any]],
    case_id: str,
    config_name: str,
    key: str,
) -> bool:
    row = outcomes_by_case.get(case_id)
    if not isinstance(row, Mapping):
        return False
    configs = row.get("configs")
    if not isinstance(configs, Mapping):
        return False
    config_row = configs.get(config_name)
    if not isinstance(config_row, Mapping):
        return False
    if config_row.get("status") != "ok":
        return False
    rerank = config_row.get("gbsa_rerank")
    if not isinstance(rerank, Mapping) or rerank.get("available") is not True:
        return False
    return bool(rerank.get(key) is True)


def aggregate_outcomes(
    cases: Sequence[Mapping[str, Any]],
    outcomes_by_case: Mapping[str, Mapping[str, Any]],
    *,
    all_cases: Sequence[Mapping[str, Any]] | None = None,
    eval_config: Mapping[str, Any] | None = None,
    budget_label: str | None = None,
    cohort_selectors: Sequence[str] | None = None,
    manifest_provenance: Sequence[Mapping[str, Any]] | None = None,
    smina_by_case: Mapping[str, Mapping[str, Any]] | None = None,
    smina_provenance: Mapping[str, Any] | None = None,
    prior_r35_by_case: Mapping[str, Mapping[str, Any]] | None = None,
    prior_r35_provenance: Mapping[str, Any] | None = None,
    base_commit: str = BASE_COMMIT,
    generated_at_utc: str | None = None,
    failures: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Aggregate per-case/config outcomes into the report JSON payload."""

    cases_list = list(cases)
    full_cases_list = list(all_cases) if all_cases is not None else cases_list
    ids_in_order = [str(case["case_id"]) for case in cases_list]
    selected_ids_set = set(ids_in_order)
    cohorts = _cohort_case_ids(full_cases_list)
    smina = dict(smina_by_case or {})
    prior = dict(prior_r35_by_case or {})
    failure_rows = list(failures or [])
    actual_eval_config = dict(eval_config or EVAL_CONFIG)
    fast_budget = (
        int(actual_eval_config.get("ils_exhaustiveness", 16)) != 16
        or int(actual_eval_config.get("ils_n_polish", 32)) != 32
        or int(actual_eval_config.get("ils_thread_count", 4)) != 4
        or float(actual_eval_config.get("ils_grid_spacing", 0.30)) != 0.30
    )
    effective_budget_label = (
        str(budget_label)
        if budget_label is not None
        else ("fast_reduced_search_budget" if fast_budget else "frozen_e16_p32")
    )

    report: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "protocol_id": PROTOCOL_ID,
        "generated_at_utc": generated_at_utc
        or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "base_commit": str(base_commit),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
        "claim_boundary": (
            "Uncalibrated research-prototype empirical ablation on public "
            "redocking cohorts. No scientific validity, calibrated affinity, "
            "product qualification, or claim-safe validation is asserted. "
            "The offline GBSA-proxy rerank is post-hoc diagnostic only and "
            "does not alter product scores or product rankings."
        ),
        "protocol": {
            "pipeline_eval_config": actual_eval_config,
            "configs": {
                name: {
                    "description": CONFIG_DESCRIPTIONS[name],
                    "overrides": dict(CONFIG_OVERRIDES[name]),
                }
                for name in CONFIG_NAMES
            },
            "metric": {
                "primary": "top-1 PB-Valid & symmetry-corrected heavy-atom RMSD <= 2.0 A",
                "top3": "any of product top-3 poses PB-Valid & RMSD <= 2.0 A",
                "top5": "any of product top-5 poses PB-Valid & RMSD <= 2.0 A",
                "pb_version": "PoseBusters 0.3.1 redock full_report",
                "rmsd_method": (
                    "RDKit rdMolAlign.CalcRMS (symmetry-aware, maxMatches=1000) "
                    "on RDKit-removed-hydrogen heavy atoms; GetBestRMS fallback"
                ),
                "pb_chem_valid": (
                    "all PoseBusters redock columns except rmsd_<=_2A are true"
                ),
                "denominator": "intention-to-treat: all manifest cases; failures/timeouts count as failures",
            },
            "offline_gbsa_rerank": {
                "enabled": True,
                "post_hoc_diagnostic": True,
                "does_not_change_product_scores": True,
                "gb_weight": GBSA_WEIGHT,
                "energy": "fixed_born_polar_solvation_numpy(gb_numpy); lower is better",
                "radii": "post_relax element radii table",
                "charges": (
                    "same ligand partial/formal charge selection as post_relax "
                    "(prepared ligand if atom counts align, else original formal charges)"
                ),
                "poses_reranked": "product top-5 poses (top_k=5)",
            },
            "timing_note": (
                "wall_sec is measured around run_docking_pipeline under the "
                "parallel worker configuration (nominal 4 threads per worker); "
                "absolute wall times are not directly comparable to sequential "
                "1x4-thread published timings. PB evaluation time recorded separately."
            ),
            "pb_audit_policy": (
                "Top-1 pose is always audited once with PoseBusters 0.3.1 "
                "redock. Additional top-3/top-5 candidate poses are audited "
                "only when RMSD <= 2.0 A and a lower tier has not already "
                "succeeded; each pose is audited at most once and the "
                "GBSA-rerank-selected pose reuses audited results (at most "
                "one extra single-pose audit if the selected pose was not "
                "already audited and has RMSD <= 2.0 A). PB Chem-Valid top-1 "
                "failure categories are over always-audited top-1 poses."
            ),
            "cohort_selectors": list(cohort_selectors or ["all_485"]),
        },
        "budget": {
            "label": effective_budget_label,
            "pipeline_eval_config": actual_eval_config,
            "fast_reduced_budget": bool(fast_budget),
            "not_comparable_to_sealed_e16_p32_tables": bool(fast_budget),
            "note": (
                "Reduced search budget is an explicitly labeled diagnostic "
                "ablation; it does not alter or replace sealed e16/p32 "
                "benchmark tables in BENCHMARK_CARD.md."
                if fast_budget
                else "Frozen e16/p32 evaluation configuration."
            ),
        },
        **CLAIM_FLAGS,
        "inputs": {
            "manifest_provenance": list(manifest_provenance or []),
            "volatile_local_tmp_inputs": any(
                str(case.get("init_sdf", "")).startswith("/tmp/")
                for case in cases_list
            ),
            "input_data_committed": False,
            "case_count": len(cases_list),
            "manifest_case_count_total": len(full_cases_list),
            "not_evaluated_case_count": max(
                0, len(full_cases_list) - len(cases_list)
            ),
            "case_ids_sha256": sha256_json(ids_in_order),
            "cohort_selectors": list(cohort_selectors or ["all_485"]),
        },
        "baseline_provenance": {
            "cached_smina": dict(smina_provenance or {}),
            "prior_cached_r35_crosscheck": dict(prior_r35_provenance or {}),
        },
        "cohorts": {},
        "cohorts_evaluated": [],
        "not_evaluated": {},
        "mcnemar": {},
        "failures": failure_rows,
        "completed_case_count": sum(
            1
            for cid in ids_in_order
            if cid in outcomes_by_case
            and all(
                cfg in outcomes_by_case[cid].get("configs", {})
                for cfg in CONFIG_NAMES
            )
        ),
        "missing_case_count": sum(
            1 for cid in ids_in_order if cid not in outcomes_by_case
        ),
    }

    for cohort_label, _ in COHORT_LABELS:
        full_case_ids = cohorts[cohort_label]
        case_ids = [cid for cid in full_case_ids if cid in selected_ids_set]
        n = len(full_case_ids)
        if not full_case_ids or len(case_ids) != len(full_case_ids):
            report["cohorts"][cohort_label] = {
                "evaluated": False,
                "n_cases": len(full_case_ids),
                "n_selected": len(case_ids),
                "not_evaluated_reason": (
                    "cohort_not_fully_covered_by_requested_subset"
                    if case_ids
                    else "cohort_not_in_requested_subset"
                ),
                "configs": {},
                "cached_smina": None,
                "mcnemar": {},
            }
            report["not_evaluated"][cohort_label] = {
                "n_required": len(full_case_ids),
                "n_selected": len(case_ids),
                "reason": (
                    "partially_selected_not_reported_as_full_cohort_rate"
                    if case_ids
                    else "not_run_in_diagnostic_subset"
                ),
            }
            continue
        report["cohorts_evaluated"].append(cohort_label)
        cohort_section: dict[str, Any] = {
            "evaluated": True,
            "n_cases": n,
            "configs": {},
            "cached_smina": None,
            "mcnemar": {},
        }
        for config_name in CONFIG_NAMES:
            ok_rows: list[Mapping[str, Any]] = []
            for cid in case_ids:
                row = outcomes_by_case.get(cid)
                config_row = (
                    row.get("configs", {}).get(config_name)
                    if isinstance(row, Mapping)
                    else None
                )
                if isinstance(config_row, Mapping) and config_row.get("status") == "ok":
                    ok_rows.append(config_row)
            def ok_value(cid: str, key: str) -> bool:
                row = outcomes_by_case.get(cid)
                config_row = (
                    row.get("configs", {}).get(config_name)
                    if isinstance(row, Mapping)
                    else None
                )
                return bool(
                    isinstance(config_row, Mapping)
                    and config_row.get("status") == "ok"
                    and config_row.get(key) is True
                )
            success_top1 = sum(ok_value(cid, "success_top1") for cid in case_ids)
            success_top3 = sum(ok_value(cid, "success_top3") for cid in case_ids)
            success_top5 = sum(ok_value(cid, "success_top5") for cid in case_ids)
            chem_top1 = sum(
                ok_value(cid, "pb_chem_valid_top1") for cid in case_ids
            )
            chem_top5_any = sum(
                ok_value(cid, "pb_chem_valid_top5_any") for cid in case_ids
            )
            top1_rmsds = [
                float(row["top1_rmsd"])
                for row in ok_rows
                if isinstance(row.get("top1_rmsd"), (int, float))
                and math.isfinite(float(row["top1_rmsd"]))
            ]
            wall_values = [
                float(row["wall_sec"])
                for row in ok_rows
                if isinstance(row.get("wall_sec"), (int, float))
            ]
            guided_values = [
                float(row.get("guided_seeds_ms", 0.0)) for row in ok_rows
            ]
            post_values = [
                float(row.get("post_relax_ms", 0.0)) for row in ok_rows
            ]
            eval_values = [
                float(row["eval_sec"])
                for row in ok_rows
                if isinstance(row.get("eval_sec"), (int, float))
            ]
            fail_categories_top1: dict[str, int] = {}
            fail_categories_top5: dict[str, int] = {}
            raw_fail_counts: dict[str, int] = {}
            for row in ok_rows:
                for category in row.get("top1_pb_failure_categories", []) or []:
                    fail_categories_top1[category] = (
                        fail_categories_top1.get(category, 0) + 1
                    )
                for category in row.get("pb_failure_categories_top5_poses", []) or []:
                    fail_categories_top5[category] = (
                        fail_categories_top5.get(category, 0) + 1
                    )
                for fail_name in row.get("top1_pb_fails", []) or []:
                    raw_fail_counts[str(fail_name)] = (
                        raw_fail_counts.get(str(fail_name), 0) + 1
                    )
            # Offline GBSA rerank aggregates.
            gbsa_rows = [
                row.get("gbsa_rerank")
                for row in ok_rows
                if isinstance(row.get("gbsa_rerank"), Mapping)
            ]
            gbsa_available = [
                entry for entry in gbsa_rows if entry.get("available") is True
            ]
            gbsa_success = sum(
                1
                for cid in case_ids
                if _case_gbsa_value(
                    outcomes_by_case, cid, config_name, "available"
                )
                and _case_gbsa_value(
                    outcomes_by_case, cid, config_name, "top1_pb_valid_and_le2"
                )
            )
            gbsa_chem_valid = sum(
                1
                for cid in case_ids
                if _case_gbsa_value(
                    outcomes_by_case, cid, config_name, "available"
                )
                and _case_gbsa_value(
                    outcomes_by_case, cid, config_name, "top1_pb_chem_valid"
                )
            )
            gbsa_changed = sum(
                1
                for entry in gbsa_available
                if bool(entry.get("selection_changed_vs_product_top1"))
            )
            gbsa_rmsds = [
                float(entry["top1_rmsd"])
                for entry in gbsa_available
                if isinstance(entry.get("top1_rmsd"), (int, float))
                and math.isfinite(float(entry["top1_rmsd"]))
            ]
            # Coordinate-only post_relax aggregates.
            post_entries = [
                row.get("post_relax")
                for row in ok_rows
                if isinstance(row.get("post_relax"), Mapping)
            ]
            post_poses = [
                pose
                for entry in post_entries
                for pose in entry.get("poses", [])
                if isinstance(pose, Mapping)
            ]
            post_energy_deltas = [
                float(pose["energy_delta"]) for pose in post_poses
            ]
            post_gb_deltas = [
                float(pose["gb_energy_after"]) - float(pose["gb_energy_before"])
                for pose in post_poses
            ]
            post_summary = {
                "enabled": config_name in {"A2", "A3"},
                "cases_with_metadata": len(post_entries),
                "accepted_poses_total": sum(
                    int(entry.get("accepted_count", 0)) for entry in post_entries
                ),
                "rejected_poses_total": sum(
                    int(entry.get("rejected_count", 0)) for entry in post_entries
                ),
                "accepted_cases": sum(
                    1
                    for entry in post_entries
                    if int(entry.get("accepted_count", 0)) > 0
                ),
                "pose_energy_delta": _summary_stats(post_energy_deltas),
                "pose_gb_energy_delta": _summary_stats(post_gb_deltas),
                "case_energy_delta_total": _summary_stats(
                    [
                        float(entry.get("energy_delta_case_total", 0.0))
                        for entry in post_entries
                    ]
                ),
                "pb_validity_preserved_cases": sum(
                    1
                    for entry in post_entries
                    if entry.get("pb_validity_preserved") is True
                ),
                "pb_validity_regression_poses": sum(
                    int(entry.get("pb_validity_regression_count", 0))
                    for entry in post_entries
                ),
                "pose_iterations": _summary_stats(
                    [float(pose["iterations"]) for pose in post_poses]
                ),
                "pose_max_displacement": _summary_stats(
                    [float(pose["max_displacement"]) for pose in post_poses]
                ),
                "backend_counts": {},
            }
            backend_counts: dict[str, int] = {}
            for entry in post_entries:
                backend = str(entry.get("backend", ""))
                backend_counts[backend] = backend_counts.get(backend, 0) + 1
            post_summary["backend_counts"] = backend_counts
            cohort_section["configs"][config_name] = {
                "n_cases": n,
                "n_ok": len(ok_rows),
                "n_failed": n - len(ok_rows),
                "success_top1": _rate_block(success_top1, n),
                "success_top3": _rate_block(success_top3, n),
                "success_top5": _rate_block(success_top5, n),
                "pb_chem_valid_top1": _rate_block(chem_top1, n),
                "pb_chem_valid_top5_any": _rate_block(chem_top5_any, n),
                "pb_failure_categories_top1": dict(
                    sorted(fail_categories_top1.items())
                ),
                "pb_failure_categories_top5_poses": dict(
                    sorted(fail_categories_top5.items())
                ),
                "pb_failure_columns_top1": dict(sorted(raw_fail_counts.items())),
                "top1_rmsd": _summary_stats(top1_rmsds),
                "timing": {
                    "wall_sec": _summary_stats(wall_values),
                    "pb_eval_sec": _summary_stats(eval_values),
                    "guided_seeds_ms": _summary_stats(guided_values),
                    "post_relax_ms": _summary_stats(post_values),
                },
                "post_relax": post_summary,
                "gbsa_rerank": {
                    "post_hoc_diagnostic": True,
                    "does_not_change_product_scores": True,
                    "gb_weight": GBSA_WEIGHT,
                    "available_cases": len(gbsa_available),
                    "top1_success": _rate_block(gbsa_success, n),
                    "pb_chem_valid_top1": _rate_block(gbsa_chem_valid, n),
                    "selection_changed_vs_product_top1_cases": int(gbsa_changed),
                    "top1_rmsd": _summary_stats(gbsa_rmsds),
                },
            }
        # Deltas vs A0 and cached smina (percentage points and counts).
        base_config = cohort_section["configs"]["A0"]
        for cfg in ("A1", "A2", "A3"):
            target = cohort_section["configs"][cfg]
            deltas: dict[str, Any] = {}
            for metric in (
                "success_top1",
                "success_top3",
                "success_top5",
                "pb_chem_valid_top1",
                "pb_chem_valid_top5_any",
            ):
                target_block = target[metric]
                base_block = base_config[metric]
                target_rate = target_block.get("rate")
                base_rate = base_block.get("rate")
                deltas[metric] = {
                    "delta_count": int(
                        target_block.get("success", 0)
                        - base_block.get("success", 0)
                    ),
                    "delta_pp": (
                        None
                        if target_rate is None or base_rate is None
                        else 100.0 * (target_rate - base_rate)
                    ),
                }
            target["deltas_vs_A0"] = deltas
        # Smina baseline block.
        if smina:
            smina_success = 0
            smina_chem = 0
            smina_rmsds: list[float] = []
            smina_walls: list[float] = []
            smina_missing = 0
            for cid in case_ids:
                entry = smina.get(cid)
                if not isinstance(entry, Mapping):
                    smina_missing += 1
                    continue
                if entry.get("success") is True:
                    smina_success += 1
                if entry.get("pb_chem_valid") is True:
                    smina_chem += 1
                if isinstance(entry.get("top1_rmsd"), (int, float)):
                    smina_rmsds.append(float(entry["top1_rmsd"]))
                if isinstance(entry.get("elapsed_sec"), (int, float)):
                    smina_walls.append(float(entry["elapsed_sec"]))
            cohort_section["cached_smina"] = {
                "success_top1": _rate_block(smina_success, n),
                "pb_chem_valid_top1": _rate_block(smina_chem, n),
                "top1_rmsd": _summary_stats(smina_rmsds),
                "wall_sec": _summary_stats(smina_walls),
                "missing_cases": smina_missing,
            }
            for cfg in CONFIG_NAMES:
                target = cohort_section["configs"][cfg]
                target["delta_vs_smina"] = {}
                for metric in ("success_top1", "pb_chem_valid_top1"):
                    target_block = target[metric]
                    smina_block = cohort_section["cached_smina"][metric]
                    target_rate = target_block.get("rate")
                    smina_rate = smina_block.get("rate")
                    target["delta_vs_smina"][metric] = {
                        "delta_count": int(
                            target_block.get("success", 0)
                            - smina_block.get("success", 0)
                        ),
                        "delta_pp": (
                            None
                            if target_rate is None or smina_rate is None
                            else 100.0 * (target_rate - smina_rate)
                        ),
                    }
        # McNemar comparisons.
        def outcome_success(cid: str, cfg: str) -> bool:
            row = outcomes_by_case.get(cid)
            cfg_row = row.get("configs", {}).get(cfg) if isinstance(row, Mapping) else None
            return bool(
                isinstance(cfg_row, Mapping)
                and cfg_row.get("status") == "ok"
                and cfg_row.get("success_top1") is True
            )
        comparisons: dict[str, Any] = {}
        for cfg in ("A1", "A2", "A3"):
            comparisons[f"{cfg}_vs_A0"] = mcnemar_exact_test(
                [outcome_success(cid, cfg) for cid in case_ids],
                [outcome_success(cid, "A0") for cid in case_ids],
            )
        if smina:
            smina_success_by_id = {
                cid: bool(smina.get(cid, {}).get("success") is True)
                if isinstance(smina.get(cid), Mapping)
                else False
                for cid in case_ids
            }
            for cfg in CONFIG_NAMES:
                comparisons[f"{cfg}_vs_smina"] = mcnemar_exact_test(
                    [outcome_success(cid, cfg) for cid in case_ids],
                    [smina_success_by_id[cid] for cid in case_ids],
                )
        cohort_section["mcnemar"] = comparisons
        # Coordinate-only relax score/ranking preservation vs A0/A1.
        for cfg, baseline in (("A2", "A0"), ("A3", "A1")):
            pairs = []
            for cid in case_ids:
                row = outcomes_by_case.get(cid)
                if not isinstance(row, Mapping):
                    continue
                a = row.get("configs", {}).get(cfg)
                b = row.get("configs", {}).get(baseline)
                if not (
                    isinstance(a, Mapping)
                    and isinstance(b, Mapping)
                    and a.get("status") == "ok"
                    and b.get("status") == "ok"
                ):
                    continue
                pairs.append((a, b))
            scores_identical = sum(
                1
                for a, b in pairs
                if a.get("top_pose_scores") == b.get("top_pose_scores")
            )
            ranking_ids_identical = sum(
                1
                for a, b in pairs
                if [p.get("candidate_id") for p in a.get("top_pose_scores", [])]
                == [p.get("candidate_id") for p in b.get("top_pose_scores", [])]
            )
            cohort_section["configs"][cfg][
                "coordinate_only_conservation"
            ] = {
                "baseline_config": baseline,
                "paired_ok_cases": len(pairs),
                "top_pose_scores_identical_cases": scores_identical,
                "ranking_candidate_ids_identical_cases": ranking_ids_identical,
                "product_scores_and_ranking_unchanged": bool(
                    len(pairs) == scores_identical == ranking_ids_identical
                ),
            }
        report["cohorts"][cohort_label] = cohort_section

    # Prior cached R3.5 cross-check (optional).
    if prior:
        cross: dict[str, Any] = {}
        for cohort_label, _ in COHORT_LABELS:
            if cohort_label not in report["cohorts_evaluated"]:
                continue
            ids = cohorts[cohort_label]
            prior_success = 0
            prior_available = 0
            for cid in ids:
                entry = prior.get(cid)
                if isinstance(entry, Mapping) and entry.get("available") is True:
                    prior_available += 1
                    if entry.get("success_top1") is True:
                        prior_success += 1
            cross[cohort_label] = {
                "cached_r35_available_cases": prior_available,
                "cached_r35_top1_success": _rate_block(
                    prior_success, prior_available
                ),
                "A0_top1_success": report["cohorts"][cohort_label]["configs"]["A0"][
                    "success_top1"
                ],
            }
        report["prior_cached_r35_crosscheck"] = cross
    return report


def _markdown_for_report(report: Mapping[str, Any]) -> str:
    lines = [
        "# Step 7 Wave 4 empirical A/B ablation (A0–A3)",
        "",
        f"- **claim_safe / calibrated / scientifically_validated**: "
        f"{report.get('claim_safe')} / {report.get('calibrated')} / "
        f"{report.get('scientifically_validated')}",
        f"- **protocol**: `{report.get('protocol_id')}`; "
        f"base commit `{report.get('base_commit')}`",
        f"- **case coverage**: completed {report.get('completed_case_count')}/"
        f"{report.get('inputs', {}).get('case_count')} cases; "
        f"missing {report.get('missing_case_count')}; "
        f"volatile /tmp inputs: {report.get('inputs', {}).get('volatile_local_tmp_inputs')}",
        "",
        "## 1. Protocol and configurations",
        "",
        "Exact pipeline evaluation config: `"
        + json.dumps(report["protocol"]["pipeline_eval_config"], sort_keys=True)
        + "`.",
        "",
        f"- **budget**: `{report.get('budget', {}).get('label')}`; "
        f"fast reduced budget: {report.get('budget', {}).get('fast_reduced_budget')} "
        f"(not comparable to sealed e16/p32 tables: "
        f"{report.get('budget', {}).get('not_comparable_to_sealed_e16_p32_tables')})",
        f"- **cohorts evaluated**: "
        + ", ".join(
            f"`{label}` ({report['cohorts'][label]['n_cases']})"
            for label in report.get("cohorts_evaluated", [])
        ),
        f"- **cohorts not evaluated**: "
        + (
            ", ".join(
                f"`{label}` (selected {entry.get('n_selected')}/"
                f"{entry.get('n_required')})"
                for label, entry in report.get("not_evaluated", {}).items()
            )
            or "none"
        ),
        "",
        "| Config | Description |",
        "|---|---|",
    ]
    for name in CONFIG_NAMES:
        lines.append(
            f"| `{name}` | {CONFIG_DESCRIPTIONS[name]} |"
        )
    lines.extend(
        [
            "",
            "Primary metric: product top-1 `PB-Valid & symmetry-corrected "
            "heavy-atom RMSD <= 2.0 A` (PoseBusters 0.3.1 redock full report; "
            "RDKit `CalcRMS` on heavy atoms). Top-3/top-5 are any-of-N "
            "within the product top-k poses. ITT denominator includes failures.",
            "",
            "Offline GB-polar fixed-radius proxy rerank (`gb_weight=0.05`, "
            "same element radii and ligand charges as `post_relax`) is a "
            "**post-hoc diagnostic only**; it never changes product scores or "
            "rankings.",
            "",
            "## 2. Success rates by cohort",
            "",
            "| Cohort | Config | Top-1 PB-Valid & <=2A | Top-3 | Top-5 | PB Chem-Valid top-1 |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    def cell(block: Mapping[str, Any]) -> str:
        if not block or block.get("n", 0) == 0:
            return "n/a"
        return f"{block['success']}/{block['n']} ({block.get('pct', 0.0):.1f}%)"
    for cohort_label, _ in COHORT_LABELS:
        if cohort_label not in report.get("cohorts_evaluated", []):
            continue
        cohort = report["cohorts"][cohort_label]
        for cfg in CONFIG_NAMES:
            c = cohort["configs"][cfg]
            lines.append(
                f"| {cohort_label} | `{cfg}` | {cell(c['success_top1'])} | "
                f"{cell(c['success_top3'])} | {cell(c['success_top5'])} | "
                f"{cell(c['pb_chem_valid_top1'])} |"
            )
        if cohort.get("cached_smina"):
            sm = cohort["cached_smina"]
            lines.append(
                f"| {cohort_label} | `smina (cached)` | "
                f"{cell(sm['success_top1'])} | n/a | n/a | "
                f"{cell(sm['pb_chem_valid_top1'])} |"
            )
    lines.extend(
        [
            "",
            "## 3. Exact two-sided McNemar tests (top-1 success)",
            "",
            "| Cohort | Comparison | Discordant cfg1-only | Discordant baseline-only | p-value |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for cohort_label, _ in COHORT_LABELS:
        if cohort_label not in report.get("cohorts_evaluated", []):
            continue
        for comparison, entry in report["cohorts"][cohort_label][
            "mcnemar"
        ].items():
            lines.append(
                f"| {cohort_label} | `{comparison}` | "
                f"{entry['discordant_first_only']} | "
                f"{entry['discordant_second_only']} | "
                f"{entry['p_value']:.6g} |"
            )
    lines.extend(
        [
            "",
            "## 4. Timing, post-relax and offline GBSA-proxy diagnostics",
            "",
            "| Cohort | Config | wall mean / median (s) | guided ms mean | post_relax ms mean | post_relax accepted/rejected | post-relax energy delta mean | PB validity preserved | GBSA-rerank top-1 (diagnostic) |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for cohort_label, _ in COHORT_LABELS:
        if cohort_label not in report.get("cohorts_evaluated", []):
            continue
        cohort = report["cohorts"][cohort_label]
        for cfg in CONFIG_NAMES:
            c = cohort["configs"][cfg]
            t = c["timing"]
            pr = c["post_relax"]
            def fmt(value: Any, digits: int = 3) -> str:
                return "n/a" if value is None else f"{float(value):.{digits}f}"
            lines.append(
                f"| {cohort_label} | `{cfg}` | "
                f"{fmt(t['wall_sec']['mean'])} / {fmt(t['wall_sec']['median'])} | "
                f"{fmt(t['guided_seeds_ms']['mean'])} | "
                f"{fmt(t['post_relax_ms']['mean'])} | "
                f"{pr['accepted_poses_total']}/{pr['rejected_poses_total']} | "
                f"{fmt(pr['pose_energy_delta']['mean'])} | "
                f"{pr['pb_validity_preserved_cases']}/{pr['cases_with_metadata']} | "
                f"{cell(c['gbsa_rerank']['top1_success'])} |"
            )
    lines.extend(
        [
            "",
            "## 5. Failed / missing cases",
            "",
        ]
    )
    failures = report.get("failures", [])
    if failures:
        lines.append(
            f"- failed/timeout rows: {len(failures)} "
            "(see report JSON `failures` for exact errors)"
        )
        for failure in failures[:20]:
            lines.append(
                f"  - `{failure.get('case_id')}` / `{failure.get('config')}`: "
                f"{failure.get('error')}"
            )
    else:
        lines.append("- No per-config worker failures recorded.")
    lines.extend(
        [
            "",
            "## 6. Limitations and honest boundary",
            "",
            "- The four-way ablation is a fixed, pre-declared opt-in comparison; "
            "results are reported as-is without cherry-picking or retuning.",
            "- This is an empirical redocking benchmark (public curated cohorts), "
            "not a prospective therapeutic or affinity prediction validation.",
            "- Absolute wall-times are measured under parallel worker load "
            "(6 workers x 4 threads nominal) and are not directly comparable to "
            "sequential published timings; guided_seeds and post_relax phases "
            "are measured by the pipeline timers.",
            "- The offline GBSA-proxy rerank is a post-hoc diagnostic over the "
            "product top-5 poses; it does not modify product scores/rankings and "
            "is not a validated energetic ranking.",
            "- PoseBusters chemical validity and redocking RMSD are geometric / "
            "chemistry diagnostics, not proof of binding affinity or claim-safe "
            "scientific validity. All claim flags remain false.",
            "",
        ]
    )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Data loading / provenance / smina cache
# ---------------------------------------------------------------------------

def load_cases(
    manifest_paths: Mapping[str, str | Path],
    *,
    max_cases: int = 0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cases: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    seen: set[str] = set()
    for cohort in COHORT_ORDER:
        raw_path = manifest_paths.get(cohort)
        if raw_path is None:
            continue
        path = Path(raw_path)
        if not path.is_file():
            raise FileNotFoundError(f"manifest not found for {cohort}: {path}")
        document = json.loads(path.read_text(encoding="utf-8"))
        raw_cases = list(document.get("cases", []))
        provenance.append(
            {
                "cohort": cohort,
                "name": document.get("name"),
                "path": str(path),
                "sha256": sha256_file(path),
                "size_bytes": path.stat().st_size,
                "total": len(raw_cases),
                "pdb_list_sha256_newline": document.get(
                    "pdb_list_sha256_newline"
                ),
                "source_composition": document.get("source_composition"),
                "sealed": bool(document.get("sealed", False)),
            }
        )
        for case in raw_cases:
            case_id = str(case.get("case_id") or case.get("pdb_id"))
            if not case_id:
                raise ValueError(f"case without case_id/pdb_id in {path}")
            if case_id in seen:
                raise ValueError(f"duplicate case_id across cohorts: {case_id}")
            seen.add(case_id)
            for key in ("receptor_pdb", "init_sdf", "crystal_sdf", "pocket_json"):
                value = case.get(key)
                if not isinstance(value, str) or not Path(value).is_file():
                    raise FileNotFoundError(
                        f"missing input {key} for {case_id}: {value}"
                    )
            pocket = case.get("pocket")
            if not isinstance(pocket, Mapping):
                pocket = json.loads(
                    Path(case["pocket_json"]).read_text(encoding="utf-8")
                )
            cases.append(
                {
                    "case_id": case_id,
                    "pdb_id": str(case.get("pdb_id")),
                    "cohort": cohort,
                    "source_group": case.get("source_group"),
                    "group": case.get("group"),
                    "receptor_pdb": str(case["receptor_pdb"]),
                    "init_sdf": str(case["init_sdf"]),
                    "crystal_sdf": str(case["crystal_sdf"]),
                    "pocket_json": str(case["pocket_json"]),
                    "pocket": {
                        "center": [float(v) for v in pocket["center"]],
                        "size": [float(v) for v in pocket["size"]],
                    },
                    "heavy_atoms": int(case.get("heavy_atoms", 0)),
                    "rotatable_bonds": int(case.get("rotatable_bonds", 0)),
                }
            )
    if max_cases and max_cases > 0:
        cases = cases[:max_cases]
    return cases, provenance


def load_smina_cache(
    cache_dir: str | Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    directory = Path(cache_dir)
    files = {
        "casf85": "step4_r3_casf85_smina.json",
        "posebusters120": "step4_r3_posebusters120_smina.json",
        "pb_unseen": "step4_r3_pb_unseen_smina.json",
        "sealed_r3": "step4_r3_sealed_r3_smina.json",
    }
    rows_by_case: dict[str, dict[str, Any]] = {}
    provenance: dict[str, Any] = {
        "source": "cached_per_cohort_smina_json",
        "cache_dir": str(directory),
        "files": [],
        "coverage": "exact per-case cached outcomes keyed by case_id",
        "note": "reused cached smina Mode A outcomes; no smina rerun",
    }
    for cohort, filename in files.items():
        path = directory / filename
        if not path.is_file():
            provenance["files"].append(
                {
                    "cohort": cohort,
                    "path": str(path),
                    "available": False,
                }
            )
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        rows = list(document.get("rows", []))
        provenance["files"].append(
            {
                "cohort": cohort,
                "path": str(path),
                "sha256": sha256_file(path),
                "available": True,
                "mode": document.get("mode"),
                "smina_bin": document.get("smina_bin"),
                "n_rows": len(rows),
                "evaluated_at_utc": document.get("evaluated_at_utc"),
            }
        )
        for row in rows:
            case_id = str(row.get("case_id") or row.get("pdb_id"))
            rows_by_case[case_id] = {
                "cohort": cohort,
                "success": bool(row.get("pb_valid_and_le2")),
                "pb_chem_valid": bool(row.get("pb_chem_valid")),
                "top1_rmsd": row.get("top1_rmsd"),
                "elapsed_sec": row.get("elapsed_sec"),
                "pb_fails": list(row.get("pb_fails", []) or []),
                "status": row.get("status"),
            }
    return rows_by_case, provenance


def load_prior_r35_cache(
    cache_dir: str | Path,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    directory = Path(cache_dir)
    files = {
        "casf85": "r35_mc_b0_casf85.json",
        "posebusters120": "r35_mc_b0_posebusters120.json",
        "pb_unseen": "r35_mc_b0_pb_unseen.json",
        "sealed_r3": "r35_mc_b0_sealed_r3.json",
    }
    rows_by_case: dict[str, dict[str, Any]] = {}
    provenance: dict[str, Any] = {
        "source": "cached_prior_step4_r35_results",
        "cache_dir": str(directory),
        "files": [],
    }
    for cohort, filename in files.items():
        path = directory / filename
        if not path.is_file():
            provenance["files"].append(
                {"cohort": cohort, "path": str(path), "available": False}
            )
            continue
        document = json.loads(path.read_text(encoding="utf-8"))
        rows = list(document.get("rows", []))
        provenance["files"].append(
            {
                "cohort": cohort,
                "path": str(path),
                "sha256": sha256_file(path),
                "available": True,
                "n_rows": len(rows),
                "model": document.get("model"),
            }
        )
        for row in rows:
            case_id = str(row.get("case_id") or row.get("pdb_id"))
            pdb_id = str(row.get("pdb_id"))
            config = (
                row.get("configs", {}).get("R3.5-MC-B0", {})
                if isinstance(row.get("configs"), Mapping)
                else {}
            )
            entry = {
                "available": row.get("status") == "ok",
                "success_top1": bool(config.get("pb_valid_and_le2")),
                "top1_rmsd": config.get("top1_rmsd"),
                "top1_score": config.get("top1_score"),
            }
            rows_by_case[case_id] = entry
            rows_by_case[pdb_id] = entry
    return rows_by_case, provenance


# ---------------------------------------------------------------------------
# Worker execution (lazy heavy imports)
# ---------------------------------------------------------------------------

_WORKER_PB: Any = None
_WORKER_THREADS = 4


def _worker_init(threads_per_worker: int) -> None:
    global _WORKER_THREADS
    _WORKER_THREADS = int(threads_per_worker)
    os.environ["OMP_NUM_THREADS"] = str(_WORKER_THREADS)
    os.environ["OPENBLAS_NUM_THREADS"] = str(_WORKER_THREADS)
    os.environ["MKL_NUM_THREADS"] = str(_WORKER_THREADS)
    os.environ["NUMEXPR_NUM_THREADS"] = str(_WORKER_THREADS)
    os.environ["RAYON_NUM_THREADS"] = str(_WORKER_THREADS)


def _get_posebusters() -> Any:
    global _WORKER_PB
    if _WORKER_PB is None:
        from posebusters import PoseBusters
        _WORKER_PB = PoseBusters(config="redock")
    return _WORKER_PB


def _prepare_case_context(case: Mapping[str, Any]) -> dict[str, Any]:
    """Prepare RDKit templates/RMSD helper and GB ligand parameters once."""

    import numpy as np
    from rdkit import Chem, RDLogger
    from rdkit.Chem import rdMolAlign
    RDLogger.DisableLog("rdApp.*")

    init_path = case["init_sdf"]
    template_raw = Chem.SDMolSupplier(
        init_path, removeHs=False, sanitize=False
    )[0]
    template_sanitized = Chem.SDMolSupplier(
        init_path, removeHs=False, sanitize=True
    )[0]
    crystal = Chem.SDMolSupplier(
        case["crystal_sdf"], removeHs=False, sanitize=True
    )[0]
    if template_raw is None or template_sanitized is None or crystal is None:
        raise ValueError("RDKit could not parse ligand template/crystal SDF")
    template_noh = Chem.RemoveHs(Chem.Mol(template_sanitized))
    heavy_idx = [
        atom.GetIdx()
        for atom in template_sanitized.GetAtoms()
        if atom.GetAtomicNum() > 1
    ]
    crystal_noh = Chem.RemoveHs(Chem.Mol(crystal))
    if template_noh.GetNumAtoms() != len(heavy_idx):
        raise ValueError("template heavy atom count mismatch")

    def rmsd_fn(coordinates: Sequence[Sequence[float]]) -> float | None:
        mol = Chem.Mol(template_noh)
        conformer = mol.GetConformer()
        for target_index, source_index in enumerate(heavy_idx):
            xyz = coordinates[source_index]
            conformer.SetAtomPosition(
                target_index,
                (float(xyz[0]), float(xyz[1]), float(xyz[2])),
            )
        try:
            return float(
                rdMolAlign.CalcRMS(mol, crystal_noh, maxMatches=1000)
            )
        except Exception:
            try:
                return float(
                    rdMolAlign.GetBestRMS(
                        Chem.Mol(mol), Chem.Mol(crystal_noh), maxMatches=1000
                    )
                )
            except Exception:
                return None

    # Exact ligand GB charges/radii matching pipeline post_relax:
    # load with the same strict default preparation path once per case.
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_app.docking_scoring import prepare_scoring_systems
    from betelgeuze_engine_v2.docking import post_relax as pr

    orig_ligand = dp._load_structure(
        Path(case["init_sdf"]), "ligand", backend="numpy"
    )
    _, altloc_policy, connectivity_policy = dp._resolve_receptor_cleaning(
        "strict", None, None
    )
    orig_receptor = dp._load_structure(
        Path(case["receptor_pdb"]),
        "receptor",
        backend="numpy",
        altloc_policy=altloc_policy,
        connectivity_policy=connectivity_policy,
    )
    _, prepared_ligand, _ = prepare_scoring_systems(
        orig_receptor, orig_ligand, pocket=case["pocket"]
    )
    orig_count = int(orig_ligand.atom_count)
    if prepared_ligand.atom_count == orig_count:
        charge_atoms = prepared_ligand.atoms
    else:
        charge_atoms = orig_ligand.atoms
    charges: list[float] = []
    for atom in charge_atoms:
        partial = getattr(atom, "partial_charge_e", None)
        charges.append(
            float(partial)
            if partial is not None
            else float(getattr(atom, "formal_charge", 0))
        )
    if len(charges) != orig_count:
        charges = [
            float(getattr(atom, "formal_charge", 0))
            for atom in orig_ligand.atoms
        ]
    elements = [str(atom.element) for atom in orig_ligand.atoms]
    radii = pr.effective_born_radii_angstrom(elements)
    return {
        "template_raw": template_raw,
        "rmsd_fn": rmsd_fn,
        "gb_charges": np.asarray(charges, dtype=np.float64),
        "gb_radii": np.asarray(radii, dtype=np.float64),
        "ligand_atom_count": orig_count,
    }


def _write_multi_pose_sdf(
    template_sdf: Any,
    coordinates_list: Sequence[Sequence[Sequence[float]]],
    out_sdf: Path,
    names: Sequence[str],
) -> None:
    from rdkit import Chem
    writer = Chem.SDWriter(str(out_sdf))
    writer.SetForceV3000(False)
    for coordinates, name in zip(coordinates_list, names):
        mol = Chem.Mol(template_sdf)
        mol.SetProp("_Name", str(name))
        conformer = mol.GetConformer()
        for atom_index, xyz in enumerate(coordinates):
            conformer.SetAtomPosition(
                atom_index,
                (float(xyz[0]), float(xyz[1]), float(xyz[2])),
            )
        writer.write(mol)
    writer.close()


def _failed_config_result(
    *,
    status: str,
    error: str,
    wall_sec: float,
    guided_seeds_enabled: bool,
    post_relax_enabled: bool,
) -> dict[str, Any]:
    return {
        "status": status,
        "error": str(error),
        "wall_sec": float(wall_sec),
        "eval_sec": 0.0,
        "guided_seeds_enabled": bool(guided_seeds_enabled),
        "post_relax_enabled": bool(post_relax_enabled),
        "guided_seeds_ms": 0.0,
        "post_relax_ms": 0.0,
        "pipeline_timings_sec": {},
        "success_top1": False,
        "success_top3": False,
        "success_top5": False,
        "pb_chem_valid_top1": False,
        "pb_chem_valid_top5_any": False,
        "top1_rmsd": None,
        "top1_candidate_id": None,
        "top1_score": None,
        "top1_pb_fails": ["pipeline_failed"],
        "top1_pb_failure_categories": ["pipeline_failure"],
        "pb_failure_categories_top5_poses": ["pipeline_failure"],
        "pose_results": [],
        "top_pose_scores": [],
        "post_relax": None,
        "gbsa_rerank": {
            "post_hoc_diagnostic": True,
            "does_not_change_product_scores": True,
            "available": False,
            "gb_weight": GBSA_WEIGHT,
            "pose_count": 0,
            "gb_energies": [],
            "weighted_gb_energies": [],
            "selected_rank": None,
            "selected_candidate_id": None,
            "selected_gb_energy": None,
            "selected_weighted_gb_energy": None,
            "selection_changed_vs_product_top1": False,
            "top1_pb_valid_and_le2": False,
            "top1_pb_chem_valid": False,
            "top1_rmsd": None,
            "top1_pb_fails": [],
        },
    }


def _audit_pose_indices(
    *,
    context: Mapping[str, Any],
    case: Mapping[str, Any],
    indices: Sequence[int],
    coordinates_list: Sequence[Sequence[Sequence[float]]],
    out_dir: Path,
    config_name: str,
    tag: str,
) -> tuple[dict[int, tuple[bool, list[str]]], float]:
    indices = [int(index) for index in indices]
    if not indices:
        return {}, 0.0
    out_sdf = out_dir / f"wave4_pb_{tag}.sdf"
    _write_multi_pose_sdf(
        context["template_raw"],
        [coordinates_list[index] for index in indices],
        out_sdf,
        [
            f"{case['case_id']}_{config_name}_{tag}_rank{index + 1}"
            for index in indices
        ],
    )
    started = time.perf_counter()
    try:
        frame = _get_posebusters().bust(
            [str(out_sdf)],
            case["crystal_sdf"],
            case["receptor_pdb"],
        )
        audited: dict[int, tuple[bool, list[str]]] = {}
        for row_index, pose_index in enumerate(indices):
            row = frame.iloc[row_index]
            fails = [
                str(column)
                for column in frame.columns
                if column not in {"rmsd_≤_2å", "rmsd_<=_2å"}
                and not _as_bool(row[column])
            ]
            audited[pose_index] = (len(fails) == 0, fails)
        return audited, time.perf_counter() - started
    except Exception as exc:
        error_name = f"pb_error:{type(exc).__name__}"
        return (
            {index: (False, [error_name]) for index in indices},
            time.perf_counter() - started,
        )


def _run_one_config(
    case: Mapping[str, Any],
    config_name: str,
    context: Mapping[str, Any],
    work_root: Path,
    eval_config: Mapping[str, Any],
) -> dict[str, Any]:
    import numpy as np
    from betelgeuze_app.docking_pipeline import run_docking_pipeline
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config
    from betelgeuze_engine_v2.docking import post_relax as pr

    overrides = CONFIG_OVERRIDES[config_name]
    enabled_guided = bool(overrides.get("guided_seeds", False))
    enabled_post = bool(overrides.get("post_relax", False))
    out_dir = work_root / f"{case['case_id']}_{config_name}"
    out_dir.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    try:
        result = run_docking_pipeline(
            case["receptor_pdb"],
            case["init_sdf"],
            out_dir,
            pocket=case["pocket"],
            scorer_v2_config=ScorerV2Config(),
            **dict(eval_config),
            **overrides,
        )
    except Exception as exc:
        wall = time.perf_counter() - start
        return _failed_config_result(
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
            wall_sec=wall,
            guided_seeds_enabled=enabled_guided,
            post_relax_enabled=enabled_post,
        )
    wall = time.perf_counter() - start
    if result.get("status") != "ok":
        return _failed_config_result(
            status="failed",
            error=str(result.get("error", "pipeline status failed")),
            wall_sec=wall,
            guided_seeds_enabled=enabled_guided,
            post_relax_enabled=enabled_post,
        )
    try:
        top_poses_path = Path(
            str(result.get("top_poses_json_path", out_dir / "top_poses.json"))
        )
        top_poses = json.loads(top_poses_path.read_text(encoding="utf-8"))
        raw_poses = list(top_poses.get("poses", []))[:5]
        timings_raw = result.get("timings_sec", {}) or {}
        pipeline_timings = {
            str(key): float(value)
            for key, value in timings_raw.items()
            if isinstance(value, (int, float)) and math.isfinite(float(value))
        }
        guided_ms = (
            1000.0 * float(pipeline_timings.get("guided_seeds", 0.0))
            if enabled_guided
            else 0.0
        )
        post_ms = (
            1000.0 * float(pipeline_timings.get("post_relax", 0.0))
            if enabled_post
            else 0.0
        )
        template_raw = context["template_raw"]
        rmsd_fn = context["rmsd_fn"]
        coordinates_list = [
            np.asarray(pose["coordinates"], dtype=np.float64).tolist()
            for pose in raw_poses
        ]
        rmsds = [rmsd_fn(coordinates) for coordinates in coordinates_list]
        poses_for_eval: list[dict[str, Any]] = []
        for index, pose in enumerate(raw_poses):
            entry = pose_result(
                rank=int(pose.get("rank", index + 1)),
                candidate_id=str(pose.get("candidate_id", "")),
                score=float(pose.get("score", 0.0)),
                rmsd=rmsds[index],
                pb_chem_valid=False,
                pb_fails=[],
            )
            entry["pb_audited"] = False
            poses_for_eval.append(entry)
        audited: dict[int, tuple[bool, list[str]]] = {}
        eval_sec = 0.0

        def audit(indices: Sequence[int], tag: str) -> None:
            nonlocal eval_sec
            new_indices = sorted(
                {
                    int(index)
                    for index in indices
                    if 0 <= int(index) < len(poses_for_eval)
                    and int(index) not in audited
                }
            )
            if not new_indices:
                return
            results, elapsed = _audit_pose_indices(
                context=context,
                case=case,
                indices=new_indices,
                coordinates_list=coordinates_list,
                out_dir=out_dir,
                config_name=config_name,
                tag=tag,
            )
            eval_sec += elapsed
            for index, (chem_valid, fails) in results.items():
                audited[index] = (chem_valid, fails)
                pose = raw_poses[index]
                replacement = pose_result(
                    rank=int(pose.get("rank", index + 1)),
                    candidate_id=str(pose.get("candidate_id", "")),
                    score=float(pose.get("score", 0.0)),
                    rmsd=rmsds[index],
                    pb_chem_valid=chem_valid,
                    pb_fails=fails,
                )
                replacement["pb_audited"] = True
                poses_for_eval[index] = replacement

        def qualifies(index: int) -> bool:
            return bool(
                index in audited
                and audited[index][0]
                and rmsds[index] is not None
                and float(rmsds[index]) <= PB_RMSD_SUCCESS_ANGSTROM
            )

        # Audit top-1 always; then only RMSD<=2 candidates for top-3/top-5
        # tiers when a lower tier has not already succeeded (short-circuit).
        if poses_for_eval:
            audit([0], "top1")
            if not qualifies(0) and len(poses_for_eval) > 1:
                top3_candidates = [
                    index
                    for index in range(1, min(3, len(poses_for_eval)))
                    if rmsds[index] is not None
                    and float(rmsds[index]) <= PB_RMSD_SUCCESS_ANGSTROM
                ]
                audit(top3_candidates, "top3")
            if not any(
                qualifies(index) for index in range(0, min(3, len(poses_for_eval)))
            ):
                top5_candidates = [
                    index
                    for index in range(3, min(5, len(poses_for_eval)))
                    if rmsds[index] is not None
                    and float(rmsds[index]) <= PB_RMSD_SUCCESS_ANGSTROM
                ]
                audit(top5_candidates, "top5")
        # Offline post-hoc GB-polar fixed-radius re-rank of product top-k.
        charges = context["gb_charges"]
        radii = context["gb_radii"]
        gb_energies: list[float] = []
        if len(charges) == context["ligand_atom_count"]:
            gb_module = pr._load_gb_numpy_module()
            for index, pose in enumerate(raw_poses):
                coordinates = np.asarray(
                    pose["coordinates"], dtype=np.float64
                )
                if coordinates.shape != (len(charges), 3):
                    gb_energies = []
                    break
                evaluated_gb = gb_module.evaluate_fixed_born_polar_solvation_numpy(
                    coordinates,
                    charges,
                    radii,
                    solute_dielectric=1.0,
                    solvent_dielectric=78.5,
                    minimum_pair_distance_angstrom=0.35,
                    max_atoms=512,
                )
                gb_energies.append(float(evaluated_gb["energy"]))
        rerank: dict[str, Any]
        if len(gb_energies) == len(poses_for_eval):
            for pose, energy in zip(poses_for_eval, gb_energies):
                pose["gb_energy"] = float(energy)
                pose["gbsa_weighted_energy"] = float(GBSA_WEIGHT * energy)
            rerank = select_gbsa_rerank(
                poses_for_eval, gb_energies, gb_weight=GBSA_WEIGHT
            )
            selected_index = rerank.get("selected_index")
            if (
                isinstance(selected_index, int)
                and selected_index not in audited
                and rmsds[selected_index] is not None
                and float(rmsds[selected_index]) <= PB_RMSD_SUCCESS_ANGSTROM
            ):
                audit([selected_index], "rerank_selected")
                rerank = select_gbsa_rerank(
                    poses_for_eval, gb_energies, gb_weight=GBSA_WEIGHT
                )
        else:
            rerank = select_gbsa_rerank(
                poses_for_eval, [], gb_weight=GBSA_WEIGHT
            )
        summary = summarize_pose_results(poses_for_eval)
        post_relax_summary = None
        if enabled_post and isinstance(result.get("post_relax"), Mapping):
            post_relax_summary = _compact_post_relax(result["post_relax"])
        top_pose_scores = [
            {
                "rank": int(pose.get("rank", index + 1)),
                "candidate_id": str(pose.get("candidate_id", "")),
                "score": float(pose.get("score", 0.0)),
                "rescorer_r3_delta": (
                    None
                    if pose.get("rescorer_r3_delta") is None
                    else float(pose["rescorer_r3_delta"])
                ),
                "rescorer_r3_score": (
                    None
                    if pose.get("rescorer_r3_score") is None
                    else float(pose["rescorer_r3_score"])
                ),
            }
            for index, pose in enumerate(raw_poses)
        ]
        return {
            "status": "ok",
            "error": None,
            "wall_sec": float(wall),
            "eval_sec": float(eval_sec),
            "guided_seeds_enabled": enabled_guided,
            "post_relax_enabled": enabled_post,
            "guided_seeds_ms": float(guided_ms),
            "post_relax_ms": float(post_ms),
            "pipeline_timings_sec": pipeline_timings,
            "success_top1": bool(summary["success_top1"]),
            "success_top3": bool(summary["success_top3"]),
            "success_top5": bool(summary["success_top5"]),
            "pb_chem_valid_top1": bool(summary["pb_chem_valid_top1"]),
            "pb_chem_valid_top5_any": bool(summary["pb_chem_valid_top5_any"]),
            "top1_rmsd": summary["top1_rmsd"],
            "top1_candidate_id": summary["top1_candidate_id"],
            "top1_score": summary["top1_score"],
            "top1_pb_fails": summary["top1_pb_fails"],
            "top1_pb_failure_categories": summary[
                "top1_pb_failure_categories"
            ],
            "pb_failure_categories_top5_poses": summary[
                "pb_failure_categories_top5_poses"
            ],
            "pb_audited_pose_indices": sorted(audited),
            "pose_results": poses_for_eval,
            "top_pose_scores": top_pose_scores,
            "post_relax": post_relax_summary,
            "gbsa_rerank": rerank,
        }
    except Exception as exc:
        return _failed_config_result(
            status="failed",
            error=f"postprocessing error: {type(exc).__name__}: {exc}",
            wall_sec=wall,
            guided_seeds_enabled=enabled_guided,
            post_relax_enabled=enabled_post,
        )


def process_case_entry(task: Mapping[str, Any]) -> dict[str, Any]:
    """Worker entry: run all 4 configs for one case and return one row."""

    case = task["case"]
    work_root = Path(task["work_root"])
    eval_config = dict(task.get("eval_config", EVAL_CONFIG))
    work_root.mkdir(parents=True, exist_ok=True)
    config_results: dict[str, dict[str, Any]] = {}
    try:
        context = _prepare_case_context(case)
    except Exception as exc:
        error = f"case_context_error: {type(exc).__name__}: {exc}"
        for config_name in CONFIG_NAMES:
            overrides = CONFIG_OVERRIDES[config_name]
            config_results[config_name] = _failed_config_result(
                status="failed",
                error=error,
                wall_sec=0.0,
                guided_seeds_enabled=bool(overrides.get("guided_seeds", False)),
                post_relax_enabled=bool(overrides.get("post_relax", False)),
            )
        return {
            "case_id": case["case_id"],
            "pdb_id": case["pdb_id"],
            "cohort": case["cohort"],
            "source_group": case.get("source_group"),
            "heavy_atoms": int(case.get("heavy_atoms", 0)),
            "rotatable_bonds": int(case.get("rotatable_bonds", 0)),
            "configs": config_results,
        }
    for config_name in CONFIG_NAMES:
        config_results[config_name] = _run_one_config(
            case, config_name, context, work_root, eval_config
        )
    return {
        "case_id": case["case_id"],
        "pdb_id": case["pdb_id"],
        "cohort": case["cohort"],
        "source_group": case.get("source_group"),
        "heavy_atoms": int(case.get("heavy_atoms", 0)),
        "rotatable_bonds": int(case.get("rotatable_bonds", 0)),
        "configs": config_results,
    }


def _append_jsonl(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(payload, allow_nan=False, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
        handle.flush()


def _load_outcomes_jsonl(path: Path) -> dict[str, dict[str, Any]]:
    outcomes: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return outcomes
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                row = json.loads(text)
            except json.JSONDecodeError:
                print(
                    f"warning: skipping malformed outcomes line {line_number}",
                    flush=True,
                )
                continue
            case_id = row.get("case_id")
            if isinstance(case_id, str) and isinstance(row.get("configs"), Mapping):
                outcomes[case_id] = row
    return outcomes


def _compact_outcomes_payload(
    cases: Sequence[Mapping[str, Any]],
    outcomes_by_case: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    rows = []
    for case in cases:
        cid = case["case_id"]
        outcome = outcomes_by_case.get(cid)
        if not isinstance(outcome, Mapping):
            continue
        configs = {}
        for cfg in CONFIG_NAMES:
            entry = outcome.get("configs", {}).get(cfg)
            if not isinstance(entry, Mapping):
                continue
            post = entry.get("post_relax")
            post_compact = None
            if isinstance(post, Mapping):
                post_compact = {
                    "enabled": post.get("enabled"),
                    "accepted_count": post.get("accepted_count"),
                    "rejected_count": post.get("rejected_count"),
                    "gb_weight": post.get("gb_weight"),
                    "backend": post.get("backend"),
                    "timings_sec": post.get("timings_sec"),
                    "pb_validity_preserved": post.get("pb_validity_preserved"),
                    "pb_validity_regression_count": post.get(
                        "pb_validity_regression_count"
                    ),
                    "energy_delta_case_total": post.get(
                        "energy_delta_case_total"
                    ),
                    "gb_energy_delta_case_total": post.get(
                        "gb_energy_delta_case_total"
                    ),
                    "accepted_energy_delta_total": float(
                        sum(
                            float(p.get("energy_delta", 0.0))
                            for p in post.get("poses", [])
                            if p.get("accepted")
                        )
                    ),
                }
            configs[cfg] = {
                "status": entry.get("status"),
                "error": entry.get("error"),
                "wall_sec": entry.get("wall_sec"),
                "eval_sec": entry.get("eval_sec"),
                "guided_seeds_ms": entry.get("guided_seeds_ms"),
                "post_relax_ms": entry.get("post_relax_ms"),
                "success_top1": entry.get("success_top1"),
                "success_top3": entry.get("success_top3"),
                "success_top5": entry.get("success_top5"),
                "pb_chem_valid_top1": entry.get("pb_chem_valid_top1"),
                "pb_chem_valid_top5_any": entry.get(
                    "pb_chem_valid_top5_any"
                ),
                "top1_rmsd": entry.get("top1_rmsd"),
                "top1_candidate_id": entry.get("top1_candidate_id"),
                "top1_score": entry.get("top1_score"),
                "top1_pb_fails": entry.get("top1_pb_fails"),
                "top1_pb_failure_categories": entry.get(
                    "top1_pb_failure_categories"
                ),
                "pb_failure_categories_top5_poses": entry.get(
                    "pb_failure_categories_top5_poses"
                ),
                "post_relax": post_compact,
                "gbsa_rerank": {
                    "available": entry.get("gbsa_rerank", {}).get("available"),
                    "selected_rank": entry.get("gbsa_rerank", {}).get(
                        "selected_rank"
                    ),
                    "selected_candidate_id": entry.get(
                        "gbsa_rerank", {}
                    ).get("selected_candidate_id"),
                    "selected_gb_energy": entry.get("gbsa_rerank", {}).get(
                        "selected_gb_energy"
                    ),
                    "selection_changed_vs_product_top1": entry.get(
                        "gbsa_rerank", {}
                    ).get("selection_changed_vs_product_top1"),
                    "top1_pb_valid_and_le2": entry.get(
                        "gbsa_rerank", {}
                    ).get("top1_pb_valid_and_le2"),
                    "top1_pb_chem_valid": entry.get("gbsa_rerank", {}).get(
                        "top1_pb_chem_valid"
                    ),
                    "top1_rmsd": entry.get("gbsa_rerank", {}).get("top1_rmsd"),
                    "post_hoc_diagnostic": True,
                    "does_not_change_product_scores": True,
                },
                "top_pose_scores": entry.get("top_pose_scores"),
            }
        rows.append(
            {
                "case_id": cid,
                "pdb_id": case["pdb_id"],
                "cohort": case["cohort"],
                "source_group": case.get("source_group"),
                "heavy_atoms": case.get("heavy_atoms"),
                "rotatable_bonds": case.get("rotatable_bonds"),
                "configs": configs,
            }
        )
    return {
        "schema_id": "betelgeuze.step7_wave4_ablation_outcomes/1.0.0",
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "case_count": len(rows),
        "rows": rows,
    }


def run_benchmark(
    cases: Sequence[Mapping[str, Any]],
    outcomes_path: Path,
    work_root: Path,
    *,
    workers: int,
    threads_per_worker: int,
    resume: bool,
    eval_config: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    if resume:
        outcomes = _load_outcomes_jsonl(outcomes_path)
    else:
        outcomes_path.parent.mkdir(parents=True, exist_ok=True)
        outcomes_path.write_text("", encoding="utf-8")
        outcomes = {}
    pending = [
        case
        for case in cases
        if case["case_id"] not in outcomes
        or not all(
            cfg in outcomes[case["case_id"]].get("configs", {})
            for cfg in CONFIG_NAMES
        )
    ]
    if not pending:
        return outcomes
    print(
        f"wave4_ablation: total_cases={len(cases)} done={len(outcomes)} "
        f"pending={len(pending)} workers={workers} threads/worker={threads_per_worker} "
        f"eval_config={dict(eval_config or EVAL_CONFIG)}",
        flush=True,
    )
    context = mp.get_context("spawn")
    started = time.perf_counter()
    completed_now = 0
    with ProcessPoolExecutor(
        max_workers=workers,
        mp_context=context,
        initializer=_worker_init,
        initargs=(threads_per_worker,),
    ) as executor:
        future_map = {
            executor.submit(
                process_case_entry,
                {
                    "case": dict(case),
                    "work_root": str(work_root),
                    "eval_config": dict(eval_config or EVAL_CONFIG),
                },
            ): case
            for case in pending
        }
        for future in as_completed(future_map):
            case = future_map[future]
            try:
                row = future.result()
            except Exception as exc:
                row = {
                    "case_id": case["case_id"],
                    "pdb_id": case["pdb_id"],
                    "cohort": case["cohort"],
                    "source_group": case.get("source_group"),
                    "heavy_atoms": case.get("heavy_atoms", 0),
                    "rotatable_bonds": case.get("rotatable_bonds", 0),
                    "configs": {
                        cfg: _failed_config_result(
                            status="failed",
                            error=f"worker_exception: {type(exc).__name__}: {exc}",
                            wall_sec=0.0,
                            guided_seeds_enabled=bool(
                                CONFIG_OVERRIDES[cfg].get("guided_seeds", False)
                            ),
                            post_relax_enabled=bool(
                                CONFIG_OVERRIDES[cfg].get("post_relax", False)
                            ),
                        )
                        for cfg in CONFIG_NAMES
                    },
                }
            _append_jsonl(outcomes_path, row)
            outcomes[case["case_id"]] = row
            completed_now += 1
            if completed_now % 5 == 0 or completed_now == len(pending):
                elapsed = time.perf_counter() - started
                rate = completed_now / elapsed if elapsed > 0 else 0.0
                remaining = len(pending) - completed_now
                eta = remaining / rate if rate > 0 else 0.0
                print(
                    f"wave4_ablation: done_now={completed_now}/{len(pending)} "
                    f"total_done={len(outcomes)}/{len(cases)} "
                    f"elapsed={elapsed:.1f}s rate={rate:.2f} cases/s eta={eta:.0f}s "
                    f"last={case['case_id']}",
                    flush=True,
                )
    return outcomes


def _default_manifest_map(args_manifests: Sequence[str] | None) -> dict[str, str]:
    values = dict(DEFAULT_MANIFEST_PATHS)
    for item in args_manifests or []:
        if "=" not in item:
            raise ValueError(f"--manifest must be COHORT=PATH, got {item!r}")
        cohort, path = item.split("=", 1)
        cohort = cohort.strip()
        if cohort not in COHORT_ORDER:
            raise ValueError(
                f"--manifest cohort must be one of {COHORT_ORDER}, got {cohort!r}"
            )
        values[cohort] = path
    return values


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run/aggregate Step 7 Wave 4 A0-A3 ablation benchmark."
    )
    parser.add_argument("--out-dir", default="/tmp/wave4_ablation")
    parser.add_argument("--report-out", default=DEFAULT_REPORT_PATH)
    parser.add_argument("--markdown-out", default=DEFAULT_MARKDOWN_PATH)
    parser.add_argument("--compact-out", default=DEFAULT_COMPACT_PATH)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--threads-per-worker", type=int, default=4)
    parser.add_argument(
        "--cohorts",
        default="all_485",
        help=(
            "comma-separated cohort selectors: casf85, posebusters120/"
            "pb120, pb_unseen, sealed_r3, source_c_87, drug_like_398, all_485"
        ),
    )
    parser.add_argument("--ils-exhaustiveness", type=int, default=16)
    parser.add_argument("--ils-n-polish", type=int, default=32)
    parser.add_argument("--ils-thread-count", type=int, default=4)
    parser.add_argument("--ils-grid-spacing", type=float, default=0.30)
    parser.add_argument("--budget-label", default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--aggregate-only", action="store_true")
    parser.add_argument("--max-cases", type=int, default=0)
    parser.add_argument(
        "--manifest",
        action="append",
        default=[],
        help="override COHORT=PATH manifest (repeatable)",
    )
    parser.add_argument(
        "--smina-cache-dir", default=DEFAULT_SMINA_CACHE_DIR
    )
    parser.add_argument(
        "--prior-r35-cache-dir", default=DEFAULT_PRIOR_R35_DIR
    )
    parser.add_argument("--base-commit", default=BASE_COMMIT)
    parser.add_argument(
        "--keep-work-dir",
        action="store_true",
        help="do not clean per-case temp work dirs (debug only)",
    )
    args = parser.parse_args(argv)
    if args.workers < 1:
        raise SystemExit("--workers must be >= 1")
    if args.threads_per_worker < 1:
        raise SystemExit("--threads-per-worker must be >= 1")
    if args.ils_exhaustiveness < 1:
        raise SystemExit("--ils-exhaustiveness must be >= 1")
    if args.ils_n_polish < 1:
        raise SystemExit("--ils-n-polish must be >= 1")
    if args.ils_thread_count < 1:
        raise SystemExit("--ils-thread-count must be >= 1")
    if not math.isfinite(args.ils_grid_spacing) or args.ils_grid_spacing <= 0:
        raise SystemExit("--ils-grid-spacing must be a finite positive number")
    eval_config = {
        **EVAL_CONFIG,
        "ils_exhaustiveness": int(args.ils_exhaustiveness),
        "ils_n_polish": int(args.ils_n_polish),
        "ils_thread_count": int(args.ils_thread_count),
        "ils_grid_spacing": float(args.ils_grid_spacing),
    }
    manifest_paths = _default_manifest_map(args.manifest)
    all_cases, manifest_provenance = load_cases(manifest_paths)
    cohort_selectors = [
        token.strip() for token in args.cohorts.split(",") if token.strip()
    ] or ["all_485"]
    cases = select_cases(all_cases, cohort_selectors)
    if args.max_cases > 0:
        cases = cases[: args.max_cases]
    print(
        f"wave4_ablation: selected_cases={len(cases)}/{len(all_cases)} "
        f"cohorts={','.join(cohort_selectors)} budget={args.budget_label or 'auto'} "
        f"eval_config={eval_config}",
        flush=True,
    )
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    outcomes_path = out_dir / "outcomes.jsonl"
    work_root = out_dir / "work"
    if args.aggregate_only:
        outcomes = _load_outcomes_jsonl(outcomes_path)
        if not outcomes and (out_dir / "outcomes.json").is_file():
            outcomes = {
                row["case_id"]: row
                for row in json.loads(
                    (out_dir / "outcomes.json").read_text(encoding="utf-8")
                )
            }
    else:
        outcomes = run_benchmark(
            cases,
            outcomes_path,
            work_root,
            workers=args.workers,
            threads_per_worker=args.threads_per_worker,
            resume=bool(args.resume),
            eval_config=eval_config,
        )
    if not args.keep_work_dir:
        # Remove per-case work dirs after successful run (keep JSONL).
        try:
            import shutil
            if work_root.is_dir():
                shutil.rmtree(work_root, ignore_errors=True)
        except Exception:
            pass
    smina_rows, smina_provenance = load_smina_cache(args.smina_cache_dir)
    prior_rows, prior_provenance = load_prior_r35_cache(
        args.prior_r35_cache_dir
    )
    prior_rows_by_case = {}
    for case in cases:
        cid = case["case_id"]
        if cid in prior_rows:
            prior_rows_by_case[cid] = prior_rows[cid]
        elif str(case["pdb_id"]) in prior_rows:
            prior_rows_by_case[cid] = prior_rows[str(case["pdb_id"])]
    failures = []
    for case in cases:
        row = outcomes.get(case["case_id"])
        if not isinstance(row, Mapping):
            failures.append(
                {
                    "case_id": case["case_id"],
                    "config": "*",
                    "error": "missing_outcome_row",
                }
            )
            continue
        for cfg in CONFIG_NAMES:
            entry = row.get("configs", {}).get(cfg)
            if not isinstance(entry, Mapping) or entry.get("status") != "ok":
                failures.append(
                    {
                        "case_id": case["case_id"],
                        "config": cfg,
                        "error": (
                            entry.get("error")
                            if isinstance(entry, Mapping)
                            else "missing_config_outcome"
                        ),
                    }
                )
    report = aggregate_outcomes(
        cases,
        outcomes,
        all_cases=all_cases,
        eval_config=eval_config,
        budget_label=args.budget_label,
        cohort_selectors=cohort_selectors,
        manifest_provenance=manifest_provenance,
        smina_by_case=smina_rows,
        smina_provenance=smina_provenance,
        prior_r35_by_case=prior_rows_by_case,
        prior_r35_provenance=prior_provenance,
        base_commit=args.base_commit,
        failures=failures,
    )
    report_path = Path(args.report_out)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    markdown_path = Path(args.markdown_out)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(
        _markdown_for_report(report), encoding="utf-8"
    )
    if args.compact_out:
        compact = _compact_outcomes_payload(cases, outcomes)
        compact_path = Path(args.compact_out)
        compact_path.parent.mkdir(parents=True, exist_ok=True)
        compact_path.write_text(
            json.dumps(
                compact, allow_nan=False, sort_keys=True, separators=(",", ":")
            )
            + "\n",
            encoding="utf-8",
        )
        report["compact_outcomes"] = {
            "path": str(args.compact_out),
            "sha256": sha256_file(compact_path),
            "case_count": compact["case_count"],
        }
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    print(
        f"wave4_ablation: report={report_path} markdown={markdown_path} "
        f"compact={args.compact_out} complete={report['completed_case_count']}/{len(cases)}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
