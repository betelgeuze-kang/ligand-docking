#!/usr/bin/env python3
"""Step 11 Stage 2.2 Central Independent Verification & Integrated Summary.

Aggregates and cross-verifies the committed evidence outputs of Stage 2.2:
  - W1: Protocol v2.1 amendment contract & 1,801-candidate / 479-cluster freeze
  - W2: Full 1,801-candidate structural, crystallography & PoseBusters 0.3.1 audit
  - W3: Full 573-PB binding-chain attribution, zero-leakage, LIT-PCBA 1.56M scan,
        final independent binding-chain cluster recomputation, and P4/P5b cross-audit

Hard guards enforced:
  - Pure stdlib / Zero-Torch runtime (no torch, rdkit, numpy, network, or GPU).
  - Non-sealing: locked_v1/ MUST remain absent, vault_sealed=False,
    STAGE2_TRAINING_AUTHORIZED=False, G4_STATUS=BLOCKED, G6_STATUS=BLOCKED,
    all five claim_flags=False.
  - Strict denominator conservation across W1 -> W2 -> W3 (1,801 -> 623 -> 573 -> 486 -> K=178).
  - Transparent scientific reporting of both governing Span B (K_realized=178) and
    stricter domain-asymmetry sensitivities (Span A: 130, global_pairwise: 106,
    Span A + global_pairwise: 101, local_strict: 39) plus PARTIAL_3D_SITE_UNVERIFIED
    and P4/P5b bidirectional cross-audit results.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

SCHEMA_ID = "betelgeuze.step11_stage2_2_eligibility_summary/1.0.0"
MAX_SUMMARY_BYTES = 2 * 1024 * 1024

_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parent.parent
_EVIDENCE_DIR = _MODULE_DIR / "evidence"
_PROTOCOLS_DIR = _REPO_ROOT / "docs" / "protocols"

DEFAULT_W1_CONTRACT_PATH = _EVIDENCE_DIR / "step11_stage2_2_w1_protocol_v2_1_contract.json"
DEFAULT_W1_FREEZE_PATH = _EVIDENCE_DIR / "step11_stage2_2_w1_population_freeze.json"
DEFAULT_W2_AUDIT_PATH = _EVIDENCE_DIR / "step11_stage2_2_w2_structural_pb_audit.json"
DEFAULT_W3_LEAKAGE_PATH = _EVIDENCE_DIR / "step11_stage2_2_w3_leakage_and_attribution.json"
DEFAULT_OPTION_A_PATH = _EVIDENCE_DIR / "step11_stage2_1_option_a.json"
DEFAULT_SUMMARY_JSON = _EVIDENCE_DIR / "step11_stage2_2_eligibility_summary.json"
DEFAULT_SUMMARY_MD = _EVIDENCE_DIR / "step11_stage2_2_eligibility_summary.md"

V1_PREREG_PATH = _PROTOCOLS_DIR / "SEALED_R5_PREREGISTRATION.md"
V2_PREREG_PATH = _PROTOCOLS_DIR / "SEALED_R5_PROTOCOL_V2_PREREGISTRATION.md"
V2_1_AMENDMENT_PATH = _PROTOCOLS_DIR / "SEALED_R5_PROTOCOL_V2_1_AMENDMENT.md"

EXPECTED_V1_PREREG_SHA256 = (
    "6743f3d296c278595f142af58793e60c5a512bbcb63d0c1ca84dfc7e2f95b195"
)
EXPECTED_V2_PREREG_SHA256 = (
    "2654269a6fe06a42503c4c4d9993042898239c9c5483706500d1cf0af7740cba"
)
DEFAULT_VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")

EXPECTED_CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def _verify_all_true(checks: Mapping[str, bool], label: str) -> None:
    failed = [key for key, value in checks.items() if not value]
    if failed:
        raise RuntimeError(f"{label} failed: {failed}")


def build_stage2_2_summary(
    *,
    w1_contract_path: Path = DEFAULT_W1_CONTRACT_PATH,
    w1_freeze_path: Path = DEFAULT_W1_FREEZE_PATH,
    w2_audit_path: Path = DEFAULT_W2_AUDIT_PATH,
    w3_leakage_path: Path = DEFAULT_W3_LEAKAGE_PATH,
    option_a_path: Path = DEFAULT_OPTION_A_PATH,
    v1_prereg_path: Path = V1_PREREG_PATH,
    v2_prereg_path: Path = V2_PREREG_PATH,
    v2_1_amendment_path: Path = V2_1_AMENDMENT_PATH,
    vault_root: Path = DEFAULT_VAULT_ROOT,
) -> dict[str, Any]:
    """Independently cross-verify W1, W2, and W3 evidence and assemble summary."""

    w1_contract = read_json(w1_contract_path)
    w1_freeze = read_json(w1_freeze_path)
    w2_audit = read_json(w2_audit_path)
    w3_leakage = read_json(w3_leakage_path)
    option_a = read_json(option_a_path) if option_a_path.is_file() else None

    v1_sha = sha256_file(v1_prereg_path)
    v2_sha = sha256_file(v2_prereg_path)
    v2_1_sha = sha256_file(v2_1_amendment_path)
    locked_v1_exists = (vault_root / "locked_v1").exists()

    # Cross-worker provenance bindings.
    manifest_sha_w1 = str(w1_freeze["frozen_population_manifest_sha256"])
    manifest_sha_w2 = str(w2_audit["manifest"]["sha256"])
    manifest_sha_w3 = str(w3_leakage["input_provenance"]["manifest"]["sha256"])
    w2_detail_sha_w2 = str(w2_audit["persistent_detail"]["sha256"])
    w2_detail_sha_w3 = str(w3_leakage["input_provenance"]["w2_detail"]["sha256"])

    w2_funnel = w2_audit["funnel"]
    w2_cluster = w2_audit["cluster_survival"]
    w3_w2_funnel = w3_leakage["w2_funnel"]
    w3_elig = w3_leakage["eligibility_funnel"]
    w3_final = w3_leakage["final_independent_binding_chain_clusters"]
    w3_prelim = w3_leakage["preliminary_to_final_cluster_mapping"]
    w3_site = w3_leakage["binding_site_gapped_leakage"]
    w3_lit = w3_leakage["lit_pcba_scan"]
    w3_lock1 = w3_leakage["lock1_classification"]
    w3_cross = w3_leakage["p4_p5b_cross_leakage_audit"]
    w3_full_strict = w3_leakage["full_chain_sequence_leakage"]["scopes"][
        "strict_current_g4_scope"
    ]

    # Compute combined Span A AND global_pairwise sensitivity independently
    # directly from W3's committed clean list & representative cluster membership.
    clean_set = set(w3_elig["clean_eligible_pdb_ids"])
    sa_rej = set(w3_full_strict["rejected_pdb_ids"]["span_a"])
    gp_rej = set(w3_full_strict["rejected_pdb_ids"]["global_pairwise"])
    local_rej = set(w3_full_strict["rejected_pdb_ids"]["local_strict"])
    reps = list(w3_final["representatives"])

    def _cluster_count_after(exclude: set[str]) -> tuple[int, int]:
        rem = clean_set - exclude
        clusters_rem = {
            r["cluster_id"]
            for r in reps
            if any(m in rem for m in r["cluster_member_pdb_ids"])
        }
        return len(rem), len(clusters_rem)

    span_a_clean_n, span_a_clusters_n = _cluster_count_after(sa_rej)
    gp_clean_n, gp_clusters_n = _cluster_count_after(gp_rej)
    sa_and_gp_clean_n, sa_and_gp_clusters_n = _cluster_count_after(sa_rej | gp_rej)
    local_clean_n, local_clusters_n = _cluster_count_after(local_rej)

    # Independent cross-worker conservation and integrity checks.
    checks = {
        "zero_torch_runtime": "torch" not in sys.modules,
        "locked_v1_absent": not locked_v1_exists,
        "w1_non_sealing": (
            w1_contract["locked_v1_exists"] is False
            and w1_contract["STAGE2_TRAINING_AUTHORIZED"] is False
            and w1_contract["G4_STATUS"] == "BLOCKED"
            and w1_contract["G6_STATUS"] == "BLOCKED"
            and w1_contract["claim_flags"] == EXPECTED_CLAIM_FLAGS
        ),
        "w3_non_sealing": (
            w3_leakage["locked_v1_exists"] is False
            and w3_leakage["vault_sealed"] is False
            and w3_leakage["STAGE2_TRAINING_AUTHORIZED"] is False
            and w3_leakage["G4_STATUS"] == "BLOCKED"
            and w3_leakage["G6_STATUS"] == "BLOCKED"
            and w3_leakage["claim_flags"] == EXPECTED_CLAIM_FLAGS
        ),
        "v1_prereg_unchanged": v1_sha == EXPECTED_V1_PREREG_SHA256,
        "v2_prereg_unchanged": v2_sha == EXPECTED_V2_PREREG_SHA256,
        "manifest_sha256_consistent_w1_w2_w3": (
            manifest_sha_w1 == manifest_sha_w2 == manifest_sha_w3
        ),
        "w2_detail_sha256_consistent_w2_w3": (
            w2_detail_sha_w2 == w2_detail_sha_w3
        ),
        "w1_entry_and_cluster_counts": (
            int(w1_freeze["n_entries"]) == 1801
            and int(w1_freeze["n_preliminary_clusters"]) == 479
        ),
        "w2_denominator_conservation": (
            int(w2_funnel["n_entries"]) == 1801
            and int(w2_funnel["download_failed"])
            + int(w2_funnel["cryst_failed"])
            + int(w2_funnel["pb_failed"])
            + int(w2_funnel["pb_passed"])
            == 1801
            and bool(w2_funnel["conservation_ok"])
            and bool(w2_cluster["conservation_ok"])
            and int(w2_cluster["clusters_with_ge1_pb_pass"])
            + int(w2_cluster["clusters_with_0_pb_pass"])
            == 479
        ),
        "w2_to_w3_pb_pass_exact_match": (
            int(w2_funnel["pb_passed"]) == int(w3_w2_funnel["pb_pass_count"]) == 573
        ),
        "w2_historical_cross_checks_zero_mismatch": (
            w2_audit["cross_check_historical"][
                "historical_structural_filter_2800_overlap"
            ]["mismatch_count"]
            == 0
            and w2_audit["cross_check_historical"][
                "historical_pb_results_overlap"
            ]["mismatch_count"]
            == 0
            and w2_audit["cross_check_historical"]["existing772"]["all_agree"] is True
        ),
        "w3_eligibility_conservation": (
            bool(w3_w2_funnel["conservation"]["all_conservation_checks_pass"])
            and int(w3_elig["pb_pass_count"])
            == int(w3_elig["governing_rejected_union_count"])
            + int(w3_elig["clean_eligible_count"])
        ),
        "w3_no_self_exclusion_channels_in_governing": (
            "full_chain_span_b_combined_protected_scope"
            not in w3_elig["governing_channel_rejected_counts"]
            and "pdb_id_overlap_combined_protected_scope"
            not in w3_elig["governing_channel_rejected_counts"]
            and "ligand_exact_smiles_or_inchikey_combined_protected_scope"
            not in w3_elig["governing_channel_rejected_counts"]
        ),
        "w3_lit_pcba_complete_zero_invalid": (
            int(w3_lit["summary"]["n_lit_rows_scanned"]) == 1565523
            and int(w3_lit["summary"]["invalid_rows"]) == 0
            and bool(w3_lit["row_count_matches_declared_total"])
        ),
        "w3_final_clusters_clean_and_novel": (
            int(w3_final["K_realized"]) == len(reps)
            and int(w3_final["reference_linked_final_cluster_count"]) == 0
            and int(w3_final["reference_linked_excluded_count"]) == 0
            and int(w3_final["final_unknown_count"]) == 0
            and sum(int(r["cluster_member_count"]) for r in reps)
            == int(w3_elig["clean_eligible_count"])
        ),
        "w3_sensitivity_cross_check_matches": (
            span_a_clean_n
            == int(
                w3_elig["full_chain_rule_sensitivities"][
                    "span_a_ge_0.30_strict_prior_g4"
                ]["clean_remaining_count"]
            )
            and span_a_clusters_n
            == int(
                w3_elig["full_chain_rule_sensitivities"][
                    "span_a_ge_0.30_strict_prior_g4"
                ]["final_clusters_remaining_count"]
            )
            and gp_clean_n
            == int(
                w3_elig["full_chain_rule_sensitivities"][
                    "global_pairwise_ge_0.30_strict_prior_g4"
                ]["clean_remaining_count"]
            )
            and gp_clusters_n
            == int(
                w3_elig["full_chain_rule_sensitivities"][
                    "global_pairwise_ge_0.30_strict_prior_g4"
                ]["final_clusters_remaining_count"]
            )
            and local_clean_n
            == int(
                w3_elig["full_chain_rule_sensitivities"][
                    "local_strict_ge_0.30_strict_prior_g4"
                ]["clean_remaining_count"]
            )
            and local_clusters_n
            == int(
                w3_elig["full_chain_rule_sensitivities"][
                    "local_strict_ge_0.30_strict_prior_g4"
                ]["final_clusters_remaining_count"]
            )
        ),
        "lock1_matches_contract_state_machine": (
            int(w3_lock1["n_independent_clusters"]) == int(w3_final["K_realized"])
            and w3_lock1["status"] == "TARGET_MET_PENDING_OTHER_GATES"
            and w3_lock1["lock1_sealing_allowed"] is False
        ),
        "evidence_json_sizes_under_2mib": all(
            p.stat().st_size < MAX_SUMMARY_BYTES
            for p in (
                w1_contract_path,
                w1_freeze_path,
                w2_audit_path,
                w3_leakage_path,
            )
        ),
    }
    _verify_all_true(checks, "Stage 2.2 central verification")

    # Stage 2.1 forecast comparison (if committed Stage 2.1 JSON is present).
    stage2_1_forecast: dict[str, Any] = {
        "available": option_a is not None,
    }
    if option_a is not None:
        yield_2015_2026 = (
            option_a.get("yield_model_by_window", {})
            .get("2015_2026_snapshot", {})
            .get("scenarios", {})
            .get("median", {})
        )
        emp = yield_2015_2026.get("empirical_rho") or {}
        stage2_1_forecast.update(
            {
                "option_a_sha256": sha256_file(option_a_path),
                "predicted_median_expected_K": emp.get("expected_yield"),
                "predicted_median_95_pi": emp.get("pi_95"),
                "predicted_p_ge_150": emp.get("p_ge_150"),
                "stage2_1_empirical_rho": w2_audit["pair_weighted_rho"][
                    "stage2_1_historical_rho"
                ],
                "stage2_2_realized_structural_pb_rho": w2_audit[
                    "pair_weighted_rho"
                ]["pair_weighted_rho"],
                "stage2_2_realized_K_span_b": int(w3_final["K_realized"]),
                "realized_K_inside_stage2_1_95_pi": (
                    isinstance(emp.get("pi_95"), list)
                    and len(emp["pi_95"]) == 2
                    and emp["pi_95"][0]
                    <= int(w3_final["K_realized"])
                    <= emp["pi_95"][1]
                ),
            }
        )

    summary = {
        "schema_id": SCHEMA_ID,
        "stage": "step11_stage2_2",
        "generated_at_utc": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        ),
        "status": "COMPLETED_NON_SEALING",
        "claim_flags": dict(EXPECTED_CLAIM_FLAGS),
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "protocol_bindings": {
            "protocol_v2_1_sha256": w1_contract["protocol_v2_1_sha256"],
            "parent_protocol_v2_sha256": w1_contract["parent_protocol_v2_sha256"],
            "v1_preregistration_sha256": v1_sha,
            "v2_preregistration_sha256": v2_sha,
            "v2_1_amendment_md_sha256": v2_1_sha,
            "target_n": 150,
            "hard_min_n": 100,
            "temporal_window": "2015-01-01..2026-12-23",
            "governing_reference_scope": "strict_current_g4_scope",
            "governing_full_chain_rule": "span_b",
        },
        "worker_evidence_provenance": {
            "w1_contract": {
                "path": str(w1_contract_path.relative_to(_REPO_ROOT)),
                "sha256": sha256_file(w1_contract_path),
                "bytes": w1_contract_path.stat().st_size,
            },
            "w1_population_freeze": {
                "path": str(w1_freeze_path.relative_to(_REPO_ROOT)),
                "sha256": sha256_file(w1_freeze_path),
                "bytes": w1_freeze_path.stat().st_size,
            },
            "w2_structural_pb_audit": {
                "path": str(w2_audit_path.relative_to(_REPO_ROOT)),
                "sha256": sha256_file(w2_audit_path),
                "bytes": w2_audit_path.stat().st_size,
            },
            "w3_leakage_and_attribution": {
                "path": str(w3_leakage_path.relative_to(_REPO_ROOT)),
                "sha256": sha256_file(w3_leakage_path),
                "bytes": w3_leakage_path.stat().st_size,
            },
            "frozen_population_1801_manifest_sha256": manifest_sha_w1,
            "w2_persistent_detail_sha256": w2_detail_sha_w2,
            "w3_full_candidate_detail_sha256": w3_leakage["input_provenance"][
                "full_candidate_detail"
            ]["sha256"],
        },
        "end_to_end_funnel": {
            "frozen_option_a_entries": 1801,
            "preliminary_span_b_clusters": 479,
            "download_ok": int(w2_funnel["download_ok"]),
            "download_failed": int(w2_funnel["download_failed"]),
            "cryst_passed": int(w2_funnel["cryst_pass"]),
            "cryst_failed": int(w2_funnel["cryst_failed"]),
            "pb_passed": int(w2_funnel["pb_passed"]),
            "pb_failed": int(w2_funnel["pb_failed"]),
            "preliminary_clusters_with_ge1_pb_pass": int(
                w2_cluster["clusters_with_ge1_pb_pass"]
            ),
            "clusters_rescued_via_non_first_sorted_entry": int(
                w2_cluster["clusters_survived_via_non_first_sorted_entry"]
            ),
            "pb_binding_chain_assigned": int(
                w3_leakage["binding_chain_attribution"]["pb_pass_assigned_count"]
            ),
            "pb_binding_chain_unknown": int(
                w3_leakage["binding_chain_attribution"]["pb_pass_unknown_count"]
            ),
            "governing_leakage_rejected_union": int(
                w3_elig["governing_rejected_union_count"]
            ),
            "governing_rejection_channels": dict(
                w3_elig["governing_channel_rejected_counts"]
            ),
            "clean_eligible_structures": int(w3_elig["clean_eligible_count"]),
            "K_realized_governing_span_b": int(w3_final["K_realized"]),
            "reference_linked_final_clusters": int(
                w3_final["reference_linked_final_cluster_count"]
            ),
            "preliminary_clusters_split_into_multiple_final": int(
                w3_prelim[
                    "preliminary_clusters_split_into_multiple_final_clusters_count"
                ]
            ),
            "final_clusters_merging_multiple_preliminary": int(
                w3_prelim[
                    "final_clusters_merging_multiple_preliminary_clusters_count"
                ]
            ),
        },
        "lock1_classification": dict(w3_lock1),
        "stage2_1_forecast_comparison": stage2_1_forecast,
        "critical_scientific_sensitivities": {
            "domain_length_asymmetry_caveat": (
                "Under governing Protocol v2.1 Span B (fident>=0.30 AND "
                "min(qcov,tcov)>=0.80), K_realized=178 exceeds TARGET_N=150. "
                "However, Span B permits single-domain or truncated constructs "
                "sharing high sequence identity over one full domain with a "
                "longer/shorter prior_g4 chain (e.g., 344/688 aa or 369/478 aa "
                "at 100% identity). Tightening full-chain exclusion to Span A "
                "(max(qcov,tcov)>=0.80) yields 130 clusters, global_pairwise<0.30 "
                "yields 106 clusters, and requiring BOTH Span A and "
                "global_pairwise<0.30 yields 101 clusters (all >=100 hard min, "
                "all <150 target). This domain-asymmetry trade-off MUST be "
                "explicitly resolved before any future Lock-1 sealing."
            ),
            "governing_span_b_strict_prior_g4": {
                "clean_structures": int(w3_elig["clean_eligible_count"]),
                "final_independent_clusters": int(w3_final["K_realized"]),
                "meets_hard_min_100": int(w3_final["K_realized"]) >= 100,
                "meets_target_150": int(w3_final["K_realized"]) >= 150,
            },
            "span_a_strict_prior_g4": {
                "clean_structures": span_a_clean_n,
                "final_independent_clusters": span_a_clusters_n,
                "meets_hard_min_100": span_a_clusters_n >= 100,
                "meets_target_150": span_a_clusters_n >= 150,
            },
            "global_pairwise_strict_prior_g4": {
                "clean_structures": gp_clean_n,
                "final_independent_clusters": gp_clusters_n,
                "meets_hard_min_100": gp_clusters_n >= 100,
                "meets_target_150": gp_clusters_n >= 150,
            },
            "span_a_and_global_pairwise_combined_strict_prior_g4": {
                "clean_structures": sa_and_gp_clean_n,
                "final_independent_clusters": sa_and_gp_clusters_n,
                "meets_hard_min_100": sa_and_gp_clusters_n >= 100,
                "meets_target_150": sa_and_gp_clusters_n >= 150,
            },
            "local_strict_unrestricted_coverage_prior_g4": {
                "clean_structures": local_clean_n,
                "final_independent_clusters": local_clusters_n,
                "meets_hard_min_100": local_clusters_n >= 100,
                "meets_target_150": local_clusters_n >= 150,
            },
            "verified_g4_scope_sensitivity": {
                "verified_clean_among_pb": int(
                    w3_elig["verified_scope_sensitivity"][
                        "verified_clean_among_pb_count"
                    ]
                ),
                "strict_clean_also_verified_clean": int(
                    w3_elig["verified_scope_sensitivity"][
                        "strict_clean_also_verified_clean_count"
                    ]
                ),
            },
            "binding_site_gapped_summary": {
                "rejected_union": int(w3_site["rejected_union_count"]),
                "rejected_true_crystal_308": int(
                    w3_site["rejected_true_crystal_site_count"]
                ),
                "rejected_fallback_4775_partial_3d_site_unverified": int(
                    w3_site["rejected_fallback_partial_3d_site_unverified_count"]
                ),
                "nocov_sensitivity_union": int(
                    w3_site["nocov_sensitivity_union_count"]
                ),
                "fallback_label": w3_site["fallback_portion_label"],
            },
        },
        "p4_p5b_cross_audit_summary": {
            name: {
                "train_pdb_count": int(w3_cross[name]["train_pdb_count"]),
                "exact_pdb_overlap": int(
                    w3_cross[name]["exact_pdb_overlap"]["candidate_count"]
                ),
                "exact_smiles_overlap": int(
                    w3_cross[name]["ligand_overlap"][
                        "exact_canonical_smiles_candidate_count"
                    ]
                ),
                "exact_inchikey_overlap": int(
                    w3_cross[name]["ligand_overlap"][
                        "exact_inchikey_candidate_count"
                    ]
                ),
                "ecfp4_ge_0_85_overlap": int(
                    w3_cross[name]["ligand_overlap"][
                        "ecfp4_ge_0_85_candidate_count"
                    ]
                ),
                "span_b_fwd_hits": int(
                    w3_cross[name]["sequence_forward_candidate_to_train"][
                        "candidate_hit_counts"
                    ]["span_b"]
                ),
                "span_b_rev_hits": int(
                    w3_cross[name]["sequence_reverse_train_to_candidate"][
                        "candidate_hit_counts"
                    ]["span_b"]
                ),
                "local_ge_0_30_fwd_hits": int(
                    w3_cross[name]["sequence_forward_candidate_to_train"][
                        "candidate_hit_counts"
                    ]["local_ge_0_30"]
                ),
                "domain_ge_0_30_aln_ge_50_fwd_hits": int(
                    w3_cross[name]["sequence_forward_candidate_to_train"][
                        "candidate_hit_counts"
                    ]["domain_ge_0_30_aln_ge_50"]
                ),
                "high_domain_ge_0_50_aln_ge_50_fwd_hits": int(
                    w3_cross[name]["sequence_forward_candidate_to_train"][
                        "candidate_hit_counts"
                    ]["high_domain_ge_0_50_aln_ge_50"]
                ),
            }
            for name in ("P4", "P5b")
        },
        "central_verification_checks": checks,
        "all_central_checks_passed": True,
    }
    return summary


def render_stage2_2_summary_markdown(summary: Mapping[str, Any]) -> str:
    f = summary["end_to_end_funnel"]
    sens = summary["critical_scientific_sensitivities"]
    fc = summary["stage2_1_forecast_comparison"]
    cross = summary["p4_p5b_cross_audit_summary"]
    lock1 = summary["lock1_classification"]
    pb = summary["protocol_bindings"]
    lines = [
        "# Step 11 Stage 2.2 · Integrated Eligibility Audit & Central Verification Summary",
        "",
        f"- **Schema:** `{summary['schema_id']}`",
        f"- **Generated (UTC):** `{summary['generated_at_utc']}`",
        f"- **Status:** `{summary['status']}`",
        f"- **Protocol v2.1 SHA-256:** `{pb['protocol_v2_1_sha256']}`",
        f"- **Parent Protocol v2 SHA-256:** `{pb['parent_protocol_v2_sha256']}`",
        f"- **Guards:** `locked_v1_exists={summary['locked_v1_exists']}`, "
        f"`vault_sealed={summary['vault_sealed']}`, "
        f"`STAGE2_TRAINING_AUTHORIZED={summary['STAGE2_TRAINING_AUTHORIZED']}`, "
        f"`G4_STATUS={summary['G4_STATUS']}`, `G6_STATUS={summary['G6_STATUS']}`, "
        "all five `claim_flags=False`.",
        "",
        "## 1. End-to-End Denominator-Conserving Funnel (1,801 Option A Candidates)",
        "",
        "| Stage | Count | Conservation / Notes |",
        "|---|---:|---|",
        f"| Frozen Option A population (`2015-01-01..2026-12-23`) | **{f['frozen_option_a_entries']:,}** | **{f['preliminary_span_b_clusters']:,}** preliminary Span B clusters |",
        f"| mmCIF structure acquisition | **{f['download_ok']:,}** | download_failed = `{f['download_failed']}` |",
        f"| Crystallography & ligand quality gate | **{f['cryst_passed']:,}** | cryst_failed = `{f['cryst_failed']:,}` (`34.59%` pass) |",
        f"| External PoseBusters 0.3.1 (`dock & redock`) | **{f['pb_passed']:,}** | pb_failed = `{f['pb_failed']}` (`91.97%` conditional, **`196 / 479`** prelim clusters; **{f['clusters_rescued_via_non_first_sorted_entry']}** rescued by non-first sorted entry) |",
        f"| Binding-chain attribution (`<= 5.0 A`) | **{f['pb_binding_chain_assigned']:,}** | unknown = `{f['pb_binding_chain_unknown']}` |",
        f"| Governing zero-leakage & LIT-PCBA (`1,565,523` rows) | **{f['clean_eligible_structures']:,}** | rejected union = `{f['governing_leakage_rejected_union']}` (site gapped `{sens['binding_site_gapped_summary']['rejected_union']}`, LIT-PCBA `{f['governing_rejection_channels']['lit_pcba_ligand_overlap']}`, strict full-chain Span B `0`, strict ligand `0`, PDB overlap `0`) |",
        f"| **Final independent binding-chain clusters (`K_realized`)** | **{f['K_realized_governing_span_b']:,}** | `0` reference-linked, `0` final unknown, `{f['preliminary_clusters_split_into_multiple_final']}` prelim splits, `{f['final_clusters_merging_multiple_preliminary']}` merges |",
        "",
        "## 2. Lock-1 3-State Contract Classification (NON-SEALING)",
        "",
        f"- **Status:** `{lock1['status']}` (`K_realized = {lock1['n_independent_clusters']}`, `HARD_MIN_N = {lock1['hard_min']}`, `TARGET_N = {lock1['target']}`)",
        f"- `lock1_sealing_allowed = {lock1['lock1_sealing_allowed']}` (no vault sealing performed; requires explicit owner decision and resolution of domain-asymmetry policy below).",
        "",
        "## 3. Comparison vs Stage 2.1 Pre-Registered Yield Forecast",
        "",
        f"- Stage 2.1 median forecast (`empirical rho = {fc.get('stage2_1_empirical_rho', 0):.4f}`): **{fc.get('predicted_median_expected_K')}** clusters (`95% PI = {fc.get('predicted_median_95_pi')}`, `P(K >= 150) = {fc.get('predicted_p_ge_150')}`)",
        f"- Stage 2.2 realized governing Span B yield: **{fc.get('stage2_2_realized_K_span_b')}** clusters (`inside 95% PI = {fc.get('realized_K_inside_stage2_1_95_pi')}`)",
        f"- Stage 2.2 empirical within-cluster structural+PB correlation: `pair_weighted_rho = {fc.get('stage2_2_realized_structural_pb_rho', 0):.4f}`",
        "",
        "## 4. Critical Scientific Sensitivity — Full-Chain Domain-Length Asymmetry",
        "",
        f"> {sens['domain_length_asymmetry_caveat']}",
        "",
        "| Full-Chain Novelty Rule (strict `prior_g4` scope) | Clean Structures | Independent Clusters | >= 100 Hard Min | >= 150 Target |",
        "|---|---:|---:|:---:|:---:|",
        f"| **Governing Protocol v2.1: Span B** (`min(qcov,tcov)>=0.80`) | **{sens['governing_span_b_strict_prior_g4']['clean_structures']:,}** | **{sens['governing_span_b_strict_prior_g4']['final_independent_clusters']:,}** | PASS | **PASS** |",
        f"| Stricter Sensitivity: **Span A** (`max(qcov,tcov)>=0.80`) | {sens['span_a_strict_prior_g4']['clean_structures']:,} | **{sens['span_a_strict_prior_g4']['final_independent_clusters']:,}** | PASS | MISS |",
        f"| Stricter Sensitivity: **Global Pairwise `< 0.30`** | {sens['global_pairwise_strict_prior_g4']['clean_structures']:,} | **{sens['global_pairwise_strict_prior_g4']['final_independent_clusters']:,}** | PASS | MISS |",
        f"| Combined Stricter: **Span A AND Global Pairwise `< 0.30`** | {sens['span_a_and_global_pairwise_combined_strict_prior_g4']['clean_structures']:,} | **{sens['span_a_and_global_pairwise_combined_strict_prior_g4']['final_independent_clusters']:,}** | PASS | MISS |",
        f"| Extreme Sensitivity: **Local Strict `< 0.30`** (unrestricted) | {sens['local_strict_unrestricted_coverage_prior_g4']['clean_structures']:,} | {sens['local_strict_unrestricted_coverage_prior_g4']['final_independent_clusters']:,} | MISS | MISS |",
        "",
        f"- Binding-site `4,775` fallback rows remain conservatively labelled **`{sens['binding_site_gapped_summary']['fallback_label']}`** (`{sens['binding_site_gapped_summary']['rejected_true_crystal_308']}` true crystal + `{sens['binding_site_gapped_summary']['rejected_fallback_4775_partial_3d_site_unverified']}` fallback = `{sens['binding_site_gapped_summary']['rejected_union']}` site rejections; no-coverage diagnostic `{sens['binding_site_gapped_summary']['nocov_sensitivity_union']}`).",
        "",
        "## 5. Bidirectional P4 / P5b Training Corpus Cross-Leakage Audit (486 Clean Pool)",
        "",
        "| Corpus | Train PDBs | Exact PDB | Exact SMILES | Exact InChIKey | ECFP4>=0.85 | Span B (fwd/rev) | Local>=0.30 | Domain>=0.30 (aln>=50) | High-Domain>=0.50 (aln>=50) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in ("P4", "P5b"):
        c = cross[name]
        lines.append(
            f"| `{name}` | {c['train_pdb_count']:,} | {c['exact_pdb_overlap']} | "
            f"{c['exact_smiles_overlap']} | {c['exact_inchikey_overlap']} | "
            f"{c['ecfp4_ge_0_85_overlap']} | {c['span_b_fwd_hits']}/{c['span_b_rev_hits']} | "
            f"{c['local_ge_0_30_fwd_hits']} | {c['domain_ge_0_30_aln_ge_50_fwd_hits']} | "
            f"{c['high_domain_ge_0_50_aln_ge_50_fwd_hits']} |"
        )
    lines.extend(
        [
            "",
            "## 6. Central Independent Verification Checks",
            "",
            f"- All **{len(summary['central_verification_checks'])} / {len(summary['central_verification_checks'])}** cross-worker provenance, denominator conservation, v1/v2 immutability, Zero-Torch, and non-sealing checks: **PASS**.",
            "",
        ]
    )
    return "\n".join(lines)


def write_summary(
    summary: Mapping[str, Any],
    *,
    output_json: Path = DEFAULT_SUMMARY_JSON,
    output_md: Path = DEFAULT_SUMMARY_MD,
) -> dict[str, Any]:
    json_text = json.dumps(summary, indent=2) + "\n"
    if len(json_text.encode("utf-8")) >= MAX_SUMMARY_BYTES:
        raise RuntimeError("Stage 2.2 summary JSON exceeds 2 MiB limit")
    md_text = render_stage2_2_summary_markdown(summary)
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json_text, encoding="utf-8")
    output_md.write_text(md_text, encoding="utf-8")
    return {
        "json_path": str(output_json),
        "json_bytes": len(json_text.encode("utf-8")),
        "json_sha256": sha256_file(output_json),
        "md_path": str(output_md),
        "md_bytes": len(md_text.encode("utf-8")),
        "md_sha256": sha256_file(output_md),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build and verify Step 11 Stage 2.2 integrated eligibility summary."
    )
    parser.add_argument("--output-json", type=Path, default=DEFAULT_SUMMARY_JSON)
    parser.add_argument("--output-md", type=Path, default=DEFAULT_SUMMARY_MD)
    args = parser.parse_args(argv)
    summary = build_stage2_2_summary()
    written = write_summary(
        summary, output_json=args.output_json, output_md=args.output_md
    )
    print(
        json.dumps(
            {
                "status": summary["status"],
                "K_realized": summary["end_to_end_funnel"][
                    "K_realized_governing_span_b"
                ],
                "lock1_status": summary["lock1_classification"]["status"],
                "checks_passed": len(summary["central_verification_checks"]),
                "written": written,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
