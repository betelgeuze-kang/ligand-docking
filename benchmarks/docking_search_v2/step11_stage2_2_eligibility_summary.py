#!/usr/bin/env python3
"""Step 11 Stage 2.2.2 Central Independent Verification & Integrated Summary.

Aggregates and cross-verifies the committed evidence outputs of Stage 2.2 through 2.2.2:
  - W1: Protocol v2.1 amendment contract & 1,801-candidate / 479-cluster freeze
  - W2: Full 1,801-candidate structural, crystallography & PoseBusters 0.3.1 audit
  - W3: Full 573-PB binding-chain attribution, Protocol v2 §5.2/§5.3 verbatim
        prescreen, LIT-PCBA 1.56M scan, independent post-eligibility cluster
        graph rebuilds across ALL 8 policy combinations, P1-04 self-vs-external
        protected pool separation, and bidirectional P4/P5b cross-audit.

Hard guards enforced:
  - Pure stdlib / Zero-Torch runtime (no torch, rdkit, numpy, network, or GPU).
  - Non-sealing: locked_v1/ MUST remain absent, vault_sealed=False,
    STAGE2_TRAINING_AUTHORIZED=False, G4_STATUS=BLOCKED, G6_STATUS=BLOCKED,
    all five claim_flags=False.
  - Strict denominator conservation across W1 -> W2 -> W3 (1,801 -> 623 -> 573 -> 277 -> K=101
    under strict Protocol v2 verbatim, and 573 -> 486 -> K=178 under extended Span B + Stage 1.5
    site coverage exploratory tier).
  - Non-null validation of Stage 2.1 forecast loading (resolving P1-03).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

SCHEMA_ID = "betelgeuze.step11_stage2_2_eligibility_summary/1.2.0"
MAX_SUMMARY_BYTES = 2 * 1024 * 1024

_MODULE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _MODULE_DIR.parent.parent
_EVIDENCE_DIR = _MODULE_DIR / "evidence"
_PROTOCOLS_DIR = _REPO_ROOT / "docs" / "protocols"

DEFAULT_W1_CONTRACT_PATH = _EVIDENCE_DIR / "step11_stage2_2_w1_protocol_v2_1_contract.json"
DEFAULT_W1_FREEZE_PATH = _EVIDENCE_DIR / "step11_stage2_2_w1_population_freeze.json"
DEFAULT_W2_AUDIT_PATH = _EVIDENCE_DIR / "step11_stage2_2_w2_structural_pb_audit.json"
DEFAULT_W3_LEAKAGE_PATH = _EVIDENCE_DIR / "step11_stage2_2_w3_leakage_and_attribution.json"
DEFAULT_S222_W1_EXPOSURE_PATH = (
    _EVIDENCE_DIR / "step11_stage2_2_2_w1_exposure_contract_audit.json"
)
DEFAULT_S222_W2_GLOBAL_PW_PATH = (
    _EVIDENCE_DIR / "step11_stage2_2_2_w2_global_pairwise_audit.json"
)
DEFAULT_OPTION_A_PATH = _EVIDENCE_DIR / "step11_stage2_1_option_a.json"
DEFAULT_PARENT_CONTRACT_PATH = (
    _EVIDENCE_DIR / "step11_stage2_sealed_r5_protocol_v2_contract.json"
)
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
EXPECTED_PROTOCOL_V2_1_SHA256 = (
    "0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8"
)
EXPECTED_PARENT_PROTOCOL_V2_SHA256 = (
    "fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1"
)
DEFAULT_VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")

EXPECTED_CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}

REQUIRED_POLICY_IDS = (
    "strict_protocol_v2_verbatim",
    "global_pairwise_plus_stage15_site_cov",
    "span_b_plus_verbatim_site",
    "span_b_plus_stage15_site_cov",
    "span_a_plus_stage15_site_cov",
    "span_a_and_global_plus_verbatim_site",
    "local_strict_plus_verbatim_site",
    "strict_protocol_v2_verbatim_excl_external_non1801",
)

BASE_POLICY_CHANNEL_KEYS = (
    "binding_chain_attribution_unknown",
    "manifest_structural_or_ligand_metadata_revalidation",
    "polymer_chain_sequences_missing",
    "pdb_id_overlap_strict_current_g4_scope",
    "ligand_parse_failed",
    "ligand_exact_smiles_or_inchikey_strict_current_g4_scope",
    "ligand_ecfp4_ge_0.85_strict_current_g4_scope",
    "binding_site_sequence_missing",
    "lit_pcba_ligand_overlap",
)
PROTOCOL_V2_1_VERSION = "2.1.0-draft-amendment"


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


def _display_repo_path(path: Path) -> str:
    try:
        return str(path.relative_to(_REPO_ROOT))
    except ValueError:
        return str(path)


def _verify_all_true(checks: Mapping[str, bool], label: str) -> None:
    failed = [key for key, value in checks.items() if not value]
    if failed:
        raise RuntimeError(f"{label} failed: {failed}")


def _expected_lock1_status(
    k: int, hard_min: int = 100, target: int = 150
) -> str:
    """Independent 3-state Lock-1 cluster-count classification."""

    if isinstance(k, bool) or not isinstance(k, int) or k < 0:
        raise RuntimeError(f"Invalid independent cluster count: {k!r}")
    if k < hard_min:
        return "BLOCKED_HARD_MIN_NOT_MET"
    if k < target:
        return "HARD_MIN_MET_TARGET_NOT_MET"
    return "TARGET_MET_PENDING_OTHER_GATES"


def _import_benchmark_module(module_name: str) -> Any:
    module_dir = str(_MODULE_DIR)
    if module_dir not in sys.path:
        sys.path.insert(0, module_dir)
    return importlib.import_module(module_name)


def _verify_protocol_contracts(
    w1_contract: Mapping[str, Any],
    parent_contract_path: Path,
) -> dict[str, Any]:
    """Cryptographically re-validate Protocol v2.1 and parent v2 lineage."""

    try:
        amendment = _import_benchmark_module(
            "step11_sealed_r5_protocol_v2_1_amendment"
        )
        parent_mod = _import_benchmark_module(
            "step11_sealed_r5_protocol_v2_contract"
        )
    except Exception as exc:
        raise RuntimeError(
            f"Unable to import canonical protocol contract modules: {exc}"
        ) from exc
    try:
        w1_validation = amendment.validate_protocol_v2_1_amendment(
            w1_contract
        )
    except Exception as exc:
        raise RuntimeError(
            f"W1 Protocol v2.1 contract validation error: {exc}"
        ) from exc
    if not (
        w1_validation.get("valid") is True
        and w1_validation.get("digest_verified") is True
    ):
        raise RuntimeError(
            "W1 Protocol v2.1 contract canonical validation failed: "
            f"{w1_validation.get('errors')}"
        )
    if (
        w1_contract.get("protocol_v2_1_sha256")
        != EXPECTED_PROTOCOL_V2_1_SHA256
    ):
        raise RuntimeError(
            "W1 Protocol v2.1 digest does not match canonical digest"
        )
    if not parent_contract_path.is_file():
        raise RuntimeError(
            f"Parent Protocol v2 contract evidence missing: "
            f"{parent_contract_path}"
        )
    try:
        parent_contract = read_json(parent_contract_path)
    except Exception as exc:
        raise RuntimeError(
            f"Unable to read parent Protocol v2 contract: {exc}"
        ) from exc
    try:
        parent_validation = parent_mod.validate_protocol_v2_contract(
            parent_contract
        )
    except Exception as exc:
        raise RuntimeError(
            f"Parent Protocol v2 contract validation error: {exc}"
        ) from exc
    if not (
        parent_validation.get("valid") is True
        and parent_validation.get("digest_verified") is True
    ):
        raise RuntimeError(
            "Parent Protocol v2 contract canonical validation failed: "
            f"{parent_validation.get('errors')}"
        )
    parent_sha = str(parent_contract.get("protocol_sha256"))
    if parent_sha != EXPECTED_PARENT_PROTOCOL_V2_SHA256:
        raise RuntimeError(
            "Parent Protocol v2 digest does not match canonical digest"
        )
    if w1_contract.get("parent_protocol_v2_sha256") != parent_sha:
        raise RuntimeError(
            "W1 Protocol v2.1 parent lineage digest mismatch: "
            f"{w1_contract.get('parent_protocol_v2_sha256')!r} != "
            f"{parent_sha!r}"
        )
    parent_file_sha = sha256_file(parent_contract_path)
    if (
        w1_contract.get("parent_protocol_v2_contract_file_sha256")
        != parent_file_sha
    ):
        raise RuntimeError(
            "W1 Protocol v2.1 parent contract file SHA-256 mismatch"
        )
    return {
        "amendment_module": amendment,
        "parent_module": parent_mod,
        "parent_contract": parent_contract,
        "w1_validation": w1_validation,
        "parent_validation": parent_validation,
    }


def _verify_local_detail_file(
    label: str,
    raw_path: Any,
    expected_sha: Any,
    *,
    require_local: bool,
) -> str:
    if not isinstance(raw_path, str) or not raw_path:
        if require_local:
            raise RuntimeError(
                f"Required local {label} path missing from evidence"
            )
        return "skipped_absent"
    path = Path(raw_path)
    if not path.is_file():
        if require_local:
            raise RuntimeError(
                f"Required local {label} file missing: {path}"
            )
        return "skipped_absent"
    actual_sha = sha256_file(path)
    if not isinstance(expected_sha, str) or actual_sha != expected_sha:
        raise RuntimeError(
            f"Local {label} SHA-256 mismatch at {path}: "
            f"expected={expected_sha!r} actual={actual_sha!r}"
        )
    return "verified"


def _verify_local_detail_files(
    w2_audit: Mapping[str, Any],
    w3_leakage: Mapping[str, Any],
    *,
    require_local: bool,
) -> dict[str, Any]:
    status: dict[str, str] = {}
    w3_prov = w3_leakage.get("input_provenance") or {}
    manifest = w3_prov.get("manifest") or {}
    status["frozen_population_manifest"] = _verify_local_detail_file(
        "frozen_population_manifest",
        manifest.get("path"),
        manifest.get("sha256"),
        require_local=require_local,
    )
    w2_detail = w2_audit.get("persistent_detail") or {}
    status["w2_persistent_detail"] = _verify_local_detail_file(
        "w2_persistent_detail",
        w2_detail.get("path"),
        w2_detail.get("sha256"),
        require_local=require_local,
    )
    w3_detail = w3_prov.get("full_candidate_detail")
    if isinstance(w3_detail, Mapping):
        status["w3_full_candidate_detail"] = _verify_local_detail_file(
            "w3_full_candidate_detail",
            w3_detail.get("path"),
            w3_detail.get("sha256"),
            require_local=require_local,
        )
    else:
        if require_local:
            raise RuntimeError(
                "Required local W3 full_candidate_detail metadata missing"
            )
        status["w3_full_candidate_detail"] = "skipped_absent"
    if all(value == "verified" for value in status.values()):
        overall = "verified_local_files"
    else:
        overall = "skipped_ci_absent"
    return {
        "local_detail_file_status": status,
        "local_detail_files_verified": overall,
    }


def _extract_stage2_1_forecast(
    option_a: Mapping[str, Any],
    option_a_path: Path,
    w2_audit: Mapping[str, Any],
    *,
    strict_v2_k: int,
    extended_span_b_k: int,
) -> dict[str, Any]:
    """Load Stage 2.1 2015-2026 empirical-rho median forecast (P1-03 fix)."""

    window_block = (option_a.get("windows") or {}).get("2015_2026_snapshot")
    if not isinstance(window_block, Mapping):
        raise RuntimeError(
            "Stage 2.1 Option A JSON missing windows['2015_2026_snapshot']"
        )
    emp = window_block.get("historical_rho_sensitivity")
    if not isinstance(emp, Mapping):
        raise RuntimeError(
            "Stage 2.1 Option A JSON missing historical_rho_sensitivity"
        )
    raw_pi_95 = emp.get("pi_95")
    if not isinstance(raw_pi_95, (list, tuple)) or len(raw_pi_95) != 2:
        raise RuntimeError(
            "Invalid 95% prediction interval in Stage 2.1 forecast"
        )
    try:
        expected_k = float(emp["expected_k"])
        pi_95 = [int(raw_pi_95[0]), int(raw_pi_95[1])]
        prob_ge_100 = float(emp["prob_ge_100"])
        prob_ge_150 = float(emp["prob_ge_150"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(
            f"Invalid numeric values in Stage 2.1 forecast: {exc}"
        ) from exc
    if not (
        math.isfinite(expected_k)
        and math.isfinite(prob_ge_100)
        and math.isfinite(prob_ge_150)
    ):
        raise RuntimeError("Invalid numeric values in Stage 2.1 forecast")
    if not (0.0 <= prob_ge_100 <= 1.0):
        raise RuntimeError(
            "Stage 2.1 forecast prob_ge_100 out of [0, 1]: "
            f"{prob_ge_100!r}"
        )
    if not (0.0 <= prob_ge_150 <= 1.0):
        raise RuntimeError(
            "Stage 2.1 forecast prob_ge_150 out of [0, 1]: "
            f"{prob_ge_150!r}"
        )
    if not (prob_ge_150 <= prob_ge_100 + 1e-12):
        raise RuntimeError(
            "Stage 2.1 forecast probability monotonicity violated: "
            f"prob_ge_150={prob_ge_150!r} > prob_ge_100={prob_ge_100!r}"
        )
    if not (
        len(pi_95) == 2
        and 0 <= pi_95[0] <= pi_95[1] <= 479
        and pi_95[0] <= expected_k <= pi_95[1]
    ):
        raise RuntimeError(
            "Stage 2.1 forecast 95% prediction interval bounds violated: "
            f"pi_95={pi_95!r} expected_k={expected_k!r}"
        )
    return {
        "available": True,
        "option_a_sha256": sha256_file(option_a_path),
        "forecast_basis_note": (
            "Stage 2.1 yield projection was modeled on Span B + Stage 1.5 "
            "site-coverage filtering (apples-to-apples comparison is against "
            "extended Span B K=178, NOT strict Protocol v2 verbatim K=101 "
            "which additionally applies §5.2 global pairwise and §5.3 verbatim "
            "binding-site identity filters)."
        ),
        "predicted_median_expected_K": round(expected_k, 4),
        "predicted_median_95_pi": pi_95,
        "predicted_p_ge_100": round(prob_ge_100, 6),
        "predicted_p_ge_150": round(prob_ge_150, 6),
        "stage2_1_empirical_rho": w2_audit["pair_weighted_rho"][
            "stage2_1_historical_rho"
        ],
        "stage2_2_realized_structural_pb_rho": w2_audit["pair_weighted_rho"][
            "pair_weighted_rho"
        ],
        "stage2_2_realized_K_extended_span_b": extended_span_b_k,
        "extended_span_b_prediction_error": round(
            extended_span_b_k - expected_k, 4
        ),
        "extended_span_b_inside_stage2_1_95_pi": bool(
            pi_95[0] <= extended_span_b_k <= pi_95[1]
        ),
        "stage2_2_realized_K_strict_protocol_v2_verbatim": strict_v2_k,
        "strict_verbatim_inside_stage2_1_95_pi": bool(
            pi_95[0] <= strict_v2_k <= pi_95[1]
        ),
    }


def build_stage2_2_summary(
    *,
    w1_contract_path: Path = DEFAULT_W1_CONTRACT_PATH,
    w1_freeze_path: Path = DEFAULT_W1_FREEZE_PATH,
    w2_audit_path: Path = DEFAULT_W2_AUDIT_PATH,
    w3_leakage_path: Path = DEFAULT_W3_LEAKAGE_PATH,
    s222_w1_exposure_path: Path = DEFAULT_S222_W1_EXPOSURE_PATH,
    s222_w2_global_pw_path: Path = DEFAULT_S222_W2_GLOBAL_PW_PATH,
    option_a_path: Path = DEFAULT_OPTION_A_PATH,
    v1_prereg_path: Path = V1_PREREG_PATH,
    v2_prereg_path: Path = V2_PREREG_PATH,
    v2_1_amendment_path: Path = V2_1_AMENDMENT_PATH,
    parent_contract_path: Path = DEFAULT_PARENT_CONTRACT_PATH,
    vault_root: Path = DEFAULT_VAULT_ROOT,
    require_local_detail_files: bool = False,
) -> dict[str, Any]:
    """Independently cross-verify W1, W2, and W3 evidence and assemble summary."""

    w1_contract = read_json(w1_contract_path)
    protocol_checks = _verify_protocol_contracts(
        w1_contract, parent_contract_path
    )
    w1_freeze = read_json(w1_freeze_path)
    w2_audit = read_json(w2_audit_path)
    w3_leakage = read_json(w3_leakage_path)
    if not option_a_path.is_file():
        raise FileNotFoundError(
            f"Required Stage 2.1 Option A evidence missing: {option_a_path}"
        )
    option_a = read_json(option_a_path)
    local_detail_status = _verify_local_detail_files(
        w2_audit,
        w3_leakage,
        require_local=bool(require_local_detail_files),
    )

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
    rebuilds = w3_elig["policy_graph_rebuilds"]
    two_tier = w3_elig["two_tier_overlap"]
    non_prior_sep = w3_elig["combined_protected_self_overlap_diagnostic"]
    reps = list(w3_final["representatives"])

    strict_v2_block = rebuilds["strict_protocol_v2_verbatim"]
    extended_sb_block = rebuilds["span_b_plus_stage15_site_cov"]
    stage2_1_forecast = _extract_stage2_1_forecast(
        option_a,
        option_a_path,
        w2_audit,
        strict_v2_k=int(strict_v2_block["rebuilt_K_realized"]),
        extended_span_b_k=int(extended_sb_block["rebuilt_K_realized"]),
    )

    # Protocol v2 / v2.1 prose vs machine contract vs W3 rule consistency audit.
    v2_1_zero_leak = w1_contract["frozen_zero_leakage_invariants"]
    rule_consistency_audit = {
        "protocol_v2_sec5_2_global_pairwise": {
            "prose_requirement": (
                "Protocol v2 §5.2 L179: A candidate must not be certified clean "
                "if any governing full-chain/global verification rejects it."
            ),
            "machine_contract_field": v2_1_zero_leak[
                "full_chain_canonical_span_rule"
            ],
            "w3_primary_governing_enforces_global_pairwise": (
                "full_chain_global_pairwise_strict_current_g4_scope"
                in w3_elig["governing_channel_rejected_counts"]
            ),
            "resolution": (
                "P0-01 RESOLVED: global_pairwise < 0.30 is enforced in primary "
                "governing policy strict_protocol_v2_verbatim (K=101); "
                "Span B without global_pairwise (K=178) is explicitly separated "
                "as an exploratory tier requiring owner amendment to §5.2."
            ),
        },
        "protocol_v2_sec5_3_binding_site_identity": {
            "prose_requirement": (
                "Protocol v2 §5.3 L185: Gapped binding-site identity >= 0.40 "
                "rejects; clean requires < 0.40 (no extra coverage override)."
            ),
            "machine_contract_threshold": v2_1_zero_leak[
                "binding_site_seq_identity_max"
            ],
            "w3_primary_governing_site_rule": w3_site["governing_site_rule"],
            "verbatim_rejected_count": int(w3_site["rejected_union_count"]),
            "stage15_coverage_rejected_count": int(
                w3_site["stage15_coverage_sensitivity_union_count"]
            ),
            "resolution": (
                "P0-02 RESOLVED: verbatim gapped_identity < 0.40 (81 rejected) "
                "is enforced in primary governing policy strict_protocol_v2_verbatim; "
                "Stage 1.5 coverage rule (39 rejected) is tracked separately."
            ),
        },
        "protocol_v2_sec5_1_non_prior_g4_protected_pool": {
            "pdb_self_match_count": int(
                non_prior_sep["pdb_id_same_pdb_self_match_count"]
            ),
            "span_b_same_pdb_self_only_count": int(
                non_prior_sep["span_b_same_pdb_self_only_count"]
            ),
            "span_b_intra_1801_sibling_only_count": int(
                non_prior_sep["span_b_intra_1801_sibling_only_count"]
            ),
            "span_b_external_non1801_count": int(
                non_prior_sep["span_b_external_non1801_count"]
            ),
            "rebuilt_K_if_excluding_external_non1801": int(
                rebuilds["strict_protocol_v2_verbatim_excl_external_non1801"][
                    "rebuilt_K_realized"
                ]
            ),
            "resolution": (
                "P1-04 RESOLVED: exact self-comparisons and intra-1801 pool "
                "siblings are separated from unsealed non-1801 discovery pool "
                "entries (existing772/priority313, prior exposure detected; "
                "see P1-08), with an explicit rebuilt diagnostic tier (K=96)."
            ),
        },
    }

    # ---- P0-03 hardened independent recomputation from raw evidence ----
    amendment_mod = protocol_checks["amendment_module"]
    w2_entries = w2_audit.get("entries")
    if not isinstance(w2_entries, list):
        raise RuntimeError("W2 audit entries missing or not a list")
    pb_pass_set = {
        str(entry["pdb_id"])
        for entry in w2_entries
        if isinstance(entry, Mapping) and entry.get("pb_pass")
    }
    w2_pb_pass_entry_count = sum(
        1
        for entry in w2_entries
        if isinstance(entry, Mapping) and entry.get("pb_pass")
    )
    pb_pass_set_extraction_ok = (
        len(pb_pass_set) == w2_pb_pass_entry_count == 573
        and int(w2_funnel["pb_passed"]) == 573
    )

    rep_pdbs = [str(r["pdb_id"]) for r in reps]
    rep_cluster_ids = [str(r["cluster_id"]) for r in reps]
    rep_member_seen: set[str] = set()
    rep_members_unique = True
    rep_member_counts_match = True
    rep_in_own_cluster = True
    rep_clusters_pairwise_disjoint = True
    for rep in reps:
        members = [str(p) for p in rep["cluster_member_pdb_ids"]]
        member_set = set(members)
        if len(members) != len(member_set):
            rep_members_unique = False
        if int(rep["cluster_member_count"]) != len(members):
            rep_member_counts_match = False
        if str(rep["pdb_id"]) not in member_set:
            rep_in_own_cluster = False
        if rep_member_seen & member_set:
            rep_clusters_pairwise_disjoint = False
        rep_member_seen |= member_set
    clean_eligible_list = [
        str(pdb_id) for pdb_id in w3_elig["clean_eligible_pdb_ids"]
    ]
    clean_set = set(clean_eligible_list)
    final_cluster_ids = list(w3_final["final_cluster_ids"])
    reps_unique_and_complete = (
        len(reps) == int(w3_final["K_realized"])
        and len(set(rep_pdbs)) == len(reps)
        and len(set(rep_cluster_ids)) == len(reps)
        and len(final_cluster_ids) == len(set(final_cluster_ids))
        and set(rep_cluster_ids) == set(final_cluster_ids)
    )
    rep_cluster_partition_exact = (
        rep_members_unique
        and rep_member_counts_match
        and rep_in_own_cluster
        and rep_clusters_pairwise_disjoint
        and rep_member_seen == clean_set
    )

    governing_channels_raw = w3_elig[
        "governing_channel_rejected_pdb_ids"
    ]
    governing_channels = {
        str(name): {str(pdb_id) for pdb_id in (values or [])}
        for name, values in governing_channels_raw.items()
    }
    governing_channel_counts = w3_elig[
        "governing_channel_rejected_counts"
    ]
    governing_channel_counts_exact = (
        set(governing_channel_counts) == set(governing_channels)
        and all(
            int(governing_channel_counts[name])
            == len(governing_channels[name])
            and len(governing_channels_raw[name])
            == len(governing_channels[name])
            for name in governing_channels
        )
    )
    recomputed_rejected_union: set[str] = set()
    for channel_set in governing_channels.values():
        recomputed_rejected_union |= channel_set
    recomputed_rejected_union_exact = (
        recomputed_rejected_union
        == set(
            str(pdb_id)
            for pdb_id in w3_elig["governing_rejected_union_pdb_ids"]
        )
        and len(recomputed_rejected_union)
        == int(w3_elig["governing_rejected_union_count"])
    )
    pb_pass_partition_exact = (
        len(clean_set) == len(clean_eligible_list)
        and len(recomputed_rejected_union) == len(
            set(w3_elig["governing_rejected_union_pdb_ids"])
        )
        and len(clean_set & recomputed_rejected_union) == 0
        and clean_set | recomputed_rejected_union == pb_pass_set
    )

    strict_scope_block = w3_leakage[
        "full_chain_sequence_leakage"
    ]["scopes"]["strict_current_g4_scope"]
    strict_rejected = strict_scope_block["rejected_pdb_ids"]
    strict_span_b = {str(pdb_id) for pdb_id in strict_rejected["span_b"]}
    strict_global_pairwise = {
        str(pdb_id) for pdb_id in strict_rejected["global_pairwise"]
    }
    strict_governing_full = {
        str(pdb_id)
        for pdb_id in strict_scope_block[
            "governing_full_chain_rejected_pdb_ids"
        ]
    }
    strict_channel_counts = strict_scope_block[
        "channel_rejected_counts"
    ]
    strict_global_matches_governing_channel = (
        governing_channels.get(
            "full_chain_global_pairwise_strict_current_g4_scope", set()
        )
        == strict_global_pairwise
    )
    strict_span_b_matches_governing_channel = (
        governing_channels.get(
            "full_chain_span_b_strict_current_g4_scope", set()
        )
        == strict_span_b
    )
    strict_governing_union_exact = (
        strict_governing_full == (strict_span_b | strict_global_pairwise)
    )
    strict_global_count_exact = (
        len(strict_rejected["global_pairwise"])
        == len(strict_global_pairwise)
        == int(strict_channel_counts["global_pairwise"])
    )

    site_true_crystal_reject = {
        str(pdb_id)
        for pdb_id in w3_site.get("rejected_true_crystal_pdb_ids", [])
    }
    site_fallback_reject = {
        str(pdb_id)
        for pdb_id in w3_site.get(
            "rejected_fallback_partial_3d_site_unverified_pdb_ids", []
        )
    }
    site_verbatim_reject = (
        site_true_crystal_reject | site_fallback_reject
    )
    site_verbatim_union_exact = site_verbatim_reject == {
        str(pdb_id)
        for pdb_id in w3_site.get("rejected_union_pdb_ids", [])
    }
    site_stage15_cov_reject = {
        str(pdb_id)
        for pdb_id in w3_site.get(
            "stage15_coverage_sensitivity_union_pdb_ids", []
        )
    }
    site_stage15_union_exact = site_stage15_cov_reject == (
        {
            str(pdb_id)
            for pdb_id in w3_site.get(
                "stage15_coverage_sensitivity_true_crystal_pdb_ids", []
            )
        }
        | {
            str(pdb_id)
            for pdb_id in w3_site.get(
                "stage15_coverage_sensitivity_fallback_pdb_ids", []
            )
        }
    )

    base_non_seq_site_reject: set[str] = set()
    for key in BASE_POLICY_CHANNEL_KEYS:
        base_non_seq_site_reject |= governing_channels.get(key, set())
    span_a_reject = {
        str(pdb_id) for pdb_id in strict_rejected["span_a"]
    }
    local_strict_reject = {
        str(pdb_id) for pdb_id in strict_rejected["local_strict"]
    }
    ext_non1801_reject = {
        str(pdb_id)
        for pdb_id in non_prior_sep.get(
            "span_b_external_non1801_pdb_ids", []
        )
    }
    policy_rejections = {
        "strict_protocol_v2_verbatim": (
            base_non_seq_site_reject
            | strict_span_b
            | strict_global_pairwise
            | site_verbatim_reject
        ),
        "global_pairwise_plus_stage15_site_cov": (
            base_non_seq_site_reject
            | strict_span_b
            | strict_global_pairwise
            | site_stage15_cov_reject
        ),
        "span_b_plus_verbatim_site": (
            base_non_seq_site_reject
            | strict_span_b
            | site_verbatim_reject
        ),
        "span_b_plus_stage15_site_cov": (
            base_non_seq_site_reject
            | strict_span_b
            | site_stage15_cov_reject
        ),
        "span_a_plus_stage15_site_cov": (
            base_non_seq_site_reject
            | span_a_reject
            | site_stage15_cov_reject
        ),
        "span_a_and_global_plus_verbatim_site": (
            base_non_seq_site_reject
            | span_a_reject
            | strict_global_pairwise
            | site_verbatim_reject
        ),
        "local_strict_plus_verbatim_site": (
            base_non_seq_site_reject
            | local_strict_reject
            | site_verbatim_reject
        ),
        "strict_protocol_v2_verbatim_excl_external_non1801": (
            base_non_seq_site_reject
            | strict_span_b
            | strict_global_pairwise
            | site_verbatim_reject
            | ext_non1801_reject
        ),
    }

    policy_recompute_mismatches: list[str] = []
    tier_rep_ids_unique = True
    tier_reps_in_pb_pass = True
    tier_reps_in_clean_pool = True
    tier_protocol_digests_bound = True
    tier_lock1_status_valid = True
    tier_lock1_threshold_flags_valid = True
    tier_sealing_disallowed = True
    for policy_id in REQUIRED_POLICY_IDS:
        if policy_id not in rebuilds:
            policy_recompute_mismatches.append(policy_id)
            tier_rep_ids_unique = False
            tier_reps_in_pb_pass = False
            tier_reps_in_clean_pool = False
            tier_protocol_digests_bound = False
            tier_lock1_status_valid = False
            tier_lock1_threshold_flags_valid = False
            tier_sealing_disallowed = False
            continue
        block = rebuilds[policy_id]
        rejected = policy_rejections[policy_id] & pb_pass_set
        clean = pb_pass_set - rejected
        if (
            int(block["pb_rejected_union_count"]) != len(rejected)
            or int(block["clean_structure_count"]) != len(clean)
        ):
            policy_recompute_mismatches.append(policy_id)
        rep_ids = [
            str(pdb_id)
            for pdb_id in block.get("representative_pdb_ids", [])
        ]
        rebuilt_k = int(block["rebuilt_K_realized"])
        if len(rep_ids) != len(set(rep_ids)) or len(rep_ids) != rebuilt_k:
            tier_rep_ids_unique = False
        if not set(rep_ids) <= pb_pass_set:
            tier_reps_in_pb_pass = False
        if not set(rep_ids) <= clean:
            tier_reps_in_clean_pool = False
        if (
            block.get("protocol_v2_1_sha256")
            != w1_contract["protocol_v2_1_sha256"]
            or block.get("parent_protocol_v2_sha256")
            != w1_contract["parent_protocol_v2_sha256"]
        ):
            tier_protocol_digests_bound = False
        expected_tier_status = _expected_lock1_status(rebuilt_k)
        if block.get("lock1_status") != expected_tier_status:
            tier_lock1_status_valid = False
        try:
            v2_1_tier_class = (
                amendment_mod.classify_lock1_cluster_count_status_v2_1(
                    rebuilt_k
                )
            )
        except Exception:
            tier_lock1_status_valid = False
        else:
            if v2_1_tier_class.get("status") != expected_tier_status:
                tier_lock1_status_valid = False
        if (
            bool(block.get("meets_hard_min_100")) != (rebuilt_k >= 100)
            or bool(block.get("meets_target_150")) != (rebuilt_k >= 150)
        ):
            tier_lock1_threshold_flags_valid = False
        if block.get("lock1_sealing_allowed") is not False:
            tier_sealing_disallowed = False

    final_k_realized = int(w3_final["K_realized"])
    expected_w3_lock1_status = _expected_lock1_status(final_k_realized)
    try:
        v2_1_lock1_class = (
            amendment_mod.classify_lock1_cluster_count_status_v2_1(
                final_k_realized
            )
        )
        v2_1_lock1_class_ok = True
    except Exception:
        v2_1_lock1_class = {}
        v2_1_lock1_class_ok = False
    lock1_status_matches_independent = (
        w3_lock1.get("status") == expected_w3_lock1_status
    )
    lock1_status_matches_v2_1_classifier = (
        v2_1_lock1_class_ok
        and w3_lock1.get("status") == v2_1_lock1_class.get("status")
    )
    lock1_digest_binding_v2_1 = (
        w3_lock1.get("protocol_v2_1_sha256")
        == w1_contract["protocol_v2_1_sha256"]
        == EXPECTED_PROTOCOL_V2_1_SHA256
    )
    lock1_digest_binding_parent_v2 = (
        w3_lock1.get("parent_protocol_v2_sha256")
        == w1_contract["parent_protocol_v2_sha256"]
        == EXPECTED_PARENT_PROTOCOL_V2_SHA256
    )
    lock1_protocol_sha256_binds_v2_1 = (
        w3_lock1.get("protocol_sha256")
        == w1_contract["protocol_v2_1_sha256"]
        == EXPECTED_PROTOCOL_V2_1_SHA256
    )
    lock1_protocol_version_binds_v2_1 = (
        w3_lock1.get("protocol_version") == PROTOCOL_V2_1_VERSION
        and w1_contract.get("protocol_version") == PROTOCOL_V2_1_VERSION
    )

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
        "w1_protocol_v2_1_contract_valid_and_digest_verified": (
            protocol_checks["w1_validation"].get("valid") is True
            and protocol_checks["w1_validation"].get("digest_verified")
            is True
        ),
        "parent_protocol_v2_contract_valid_and_digest_verified": (
            protocol_checks["parent_validation"].get("valid") is True
            and protocol_checks["parent_validation"].get(
                "digest_verified"
            )
            is True
        ),
        "local_detail_files_intact": all(
            value in {"verified", "skipped_absent"}
            for value in local_detail_status[
                "local_detail_file_status"
            ].values()
        ),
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
        "w2_pb_pass_set_independently_extracted_573": (
            pb_pass_set_extraction_ok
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
        "w3_governing_enforces_protocol_v2_verbatim": (
            w3_elig["governing_policy_id"] == "strict_protocol_v2_verbatim"
            and "full_chain_global_pairwise_strict_current_g4_scope"
            in w3_elig["governing_channel_rejected_counts"]
            and w3_site["governing_site_rule"]
            == "protocol_v2_sec5_3_verbatim_gapped_identity_ge_0.40"
        ),
        "w3_no_self_exclusion_channels_in_governing": (
            "full_chain_span_b_combined_protected_scope"
            not in w3_elig["governing_channel_rejected_counts"]
            and "pdb_id_overlap_combined_protected_scope"
            not in w3_elig["governing_channel_rejected_counts"]
            and "ligand_exact_smiles_or_inchikey_combined_protected_scope"
            not in w3_elig["governing_channel_rejected_counts"]
        ),
        "w3_all_8_policies_independently_graph_rebuilt": (
            all(pid in rebuilds for pid in REQUIRED_POLICY_IDS)
            and all(
                bool(rebuilds[pid]["independent_graph_rebuilt"])
                and int(rebuilds[pid]["reference_linked_final_cluster_count"]) == 0
                and int(rebuilds[pid]["final_unknown_count"]) == 0
                and len(rebuilds[pid]["representative_pdb_ids"])
                == int(rebuilds[pid]["rebuilt_K_realized"])
                for pid in REQUIRED_POLICY_IDS
            )
        ),
        "w3_policy_graph_rebuilds_counts_independently_recomputed": (
            not policy_recompute_mismatches
        ),
        "w3_tier_representative_ids_unique_and_complete": (
            tier_rep_ids_unique
        ),
        "w3_tier_representatives_within_pb_pass_set": tier_reps_in_pb_pass,
        "w3_tier_representatives_within_independent_clean_pool": (
            tier_reps_in_clean_pool
        ),
        "w3_tier_protocol_v2_1_and_parent_digests_bound": (
            tier_protocol_digests_bound
        ),
        "w3_tier_lock1_statuses_match_independent_recomputation": (
            tier_lock1_status_valid
        ),
        "w3_tier_lock1_threshold_flags_match_rebuilt_k": (
            tier_lock1_threshold_flags_valid
        ),
        "w3_tier_lock1_sealing_disallowed": tier_sealing_disallowed,
        "w3_lit_pcba_complete_zero_invalid": (
            int(w3_lit["summary"]["n_lit_rows_scanned"]) == 1565523
            and int(w3_lit["summary"]["invalid_rows"]) == 0
            and bool(w3_lit["row_count_matches_declared_total"])
        ),
        "w3_final_clusters_clean_and_novel": (
            int(w3_final["K_realized"]) == len(reps)
            and int(w3_final["K_realized"])
            == int(strict_v2_block["rebuilt_K_realized"])
            and int(w3_final["reference_linked_final_cluster_count"]) == 0
            and int(w3_final["reference_linked_excluded_count"]) == 0
            and int(w3_final["final_unknown_count"]) == 0
            and sum(int(r["cluster_member_count"]) for r in reps)
            == int(w3_elig["clean_eligible_count"])
        ),
        "w3_representative_pdb_ids_and_cluster_ids_unique_and_complete": (
            reps_unique_and_complete
        ),
        "w3_cluster_member_partition_exact_clean_eligible": (
            rep_cluster_partition_exact
        ),
        "w3_governing_channel_counts_exact_match_channel_ids": (
            governing_channel_counts_exact
        ),
        "w3_governing_rejected_union_independently_recomputed": (
            recomputed_rejected_union_exact
        ),
        "w3_pb_pass_strict_clean_rejected_partition_exact": (
            pb_pass_partition_exact
        ),
        "w3_strict_global_pairwise_channel_matches_scope_ids": (
            strict_global_matches_governing_channel
        ),
        "w3_strict_span_b_channel_matches_scope_ids": (
            strict_span_b_matches_governing_channel
        ),
        "w3_strict_governing_full_chain_union_exact": (
            strict_governing_union_exact
        ),
        "w3_strict_global_pairwise_count_matches_scope_ids": (
            strict_global_count_exact
        ),
        "w3_site_verbatim_rejected_union_exact": site_verbatim_union_exact,
        "w3_site_stage15_union_exact": site_stage15_union_exact,
        "stage2_1_forecast_loaded_and_finite": (
            stage2_1_forecast["available"] is True
            and isinstance(stage2_1_forecast["predicted_median_expected_K"], float)
            and isinstance(stage2_1_forecast["predicted_median_95_pi"], list)
            and len(stage2_1_forecast["predicted_median_95_pi"]) == 2
            and isinstance(stage2_1_forecast["predicted_p_ge_150"], float)
            and stage2_1_forecast["extended_span_b_inside_stage2_1_95_pi"] is True
        ),
        "two_tier_overlap_nested_verified": (
            bool(two_tier["strict_verbatim_is_subset_of_extended_span_b"])
            and int(two_tier["strict_verbatim_clean_count"])
            == int(strict_v2_block["clean_structure_count"])
            and int(two_tier["extended_span_b_clean_count"])
            == int(extended_sb_block["clean_structure_count"])
        ),
        "lock1_matches_contract_state_machine": (
            int(w3_lock1["n_independent_clusters"]) == int(w3_final["K_realized"])
            and w3_lock1["status"] == strict_v2_block["lock1_status"]
            and w3_lock1["lock1_sealing_allowed"] is False
        ),
        "w3_lock1_status_matches_independent_k_recomputation": (
            lock1_status_matches_independent
        ),
        "w3_lock1_status_matches_w1_v2_1_classifier": (
            lock1_status_matches_v2_1_classifier
        ),
        "w3_lock1_protocol_v2_1_sha256_binds_w1_contract": (
            lock1_digest_binding_v2_1
        ),
        "w3_lock1_parent_protocol_v2_sha256_binds_w1_contract": (
            lock1_digest_binding_parent_v2
        ),
        "w3_lock1_protocol_sha256_equals_v2_1_digest": (
            lock1_protocol_sha256_binds_v2_1
        ),
        "w3_lock1_protocol_version_is_v2_1": (
            lock1_protocol_version_binds_v2_1
        ),
        "evidence_json_sizes_under_2mib": all(
            p.stat().st_size < MAX_SUMMARY_BYTES
            for p in (
                w1_contract_path,
                w1_freeze_path,
                w2_audit_path,
                w3_leakage_path,
                s222_w1_exposure_path,
                s222_w2_global_pw_path,
            )
        ),
    }

    # Keep the historical W3 denominators, but qualify their scope with both audits.
    _verify_all_true(checks, "Stage 2.2.2 central verification")
    s222_w1 = read_json(s222_w1_exposure_path)
    s222_w2 = read_json(s222_w2_global_pw_path)
    for worker, audit, schema in (
        ("w1", s222_w1, "w1_exposure_contract_audit"),
        ("w2", s222_w2, "w2_global_pairwise_audit"),
    ):
        checks[f"s222_{worker}_bound_and_non_sealing"] = (
            audit["input_provenance"]["w3_evidence"]["sha256"]
            == sha256_file(w3_leakage_path)
            and audit["schema_id"] == f"betelgeuze.step11_stage2_2_2_{schema}/1.0.0"
        )
        checks[f"s222_{worker}_guards"] = (
            audit["locked_v1_exists"] is False
            and audit["vault_sealed"] is False
            and audit["STAGE2_TRAINING_AUTHORIZED"] is False
            and audit["G4_STATUS"] == audit["G6_STATUS"] == "BLOCKED"
            and audit["claim_flags"] == EXPECTED_CLAIM_FLAGS
            and all(v is False for v in audit["claim_flags"].values())
        )
    binding = s222_w1["protocol_v2_1_contract_binding"]["binding_record"]
    checks["s222_w1_contract_lineage"] = (
        s222_w1["lock1_sealing_allowed"] is False
        and s222_w1["stage2_training_authorized"] is False
        and binding["binding_valid"] is True
        and binding["lock1_sealing_allowed"] is False
        and binding["n_independent_clusters"] == final_k_realized
        and binding["protocol_v2_1_contract_file_sha256"]
        == sha256_file(w1_contract_path)
        and binding["parent_protocol_v2_contract_file_sha256"]
        == sha256_file(parent_contract_path)
        and binding["protocol_v2_1_sha256"]
        == s222_w1["protocol_v2_1_sha256"]
        == EXPECTED_PROTOCOL_V2_1_SHA256
        and binding["parent_protocol_v2_sha256"]
        == s222_w1["parent_protocol_v2_sha256"]
        == EXPECTED_PARENT_PROTOCOL_V2_SHA256
    )
    exposure = s222_w1["exposure_history_audit"]
    scan = exposure["source_artifacts"]["repo_evidence_json_scan"]
    checks["s222_w1_scan_binds_w2"] = (
        scan["excluded_derived_outputs"] == sorted(
            [DEFAULT_S222_W1_EXPOSURE_PATH.name, DEFAULT_SUMMARY_JSON.name]
        )
        and [row["sha256"] for row in scan["files"]
             if row["path"] == _display_repo_path(DEFAULT_S222_W2_GLOBAL_PW_PATH)]
        == [sha256_file(s222_w2_global_pw_path)]
    )
    verdict = exposure["zero_exposure_claim_verdict"]
    reconciliation = s222_w1["protocol_v2_section_5_1_reconciliation"]
    policy = reconciliation["policy_decision_dependency"]
    checks["s222_w1_p1_08_exposure_gate_honestly_reported"] = (
        verdict["verdict"]
        == "ZERO_EXPOSURE_CLAIM_REFUTED_FOR_FULL_EXTERNAL_POOL_FAIL_CLOSED"
        and verdict["zero_exposure_claim_verified"] is False
        and verdict["fail_closed_gate_triggered"] is True
        and policy["owner_decision_required_before_lock1"] is True
        and policy["strict_protocol_v2_verbatim_K_realized"] == final_k_realized
        and policy["K_if_external_non1801_excluded"]
        == rebuilds["strict_protocol_v2_verbatim_excl_external_non1801"][
            "rebuilt_K_realized"
        ]
        and set(exposure["audited_sets"]["affected_87_pb_pass_candidates"]["pdb_ids"])
        == ext_non1801_reject
        and reconciliation["reconciliation_verdict"]
        == "OWNER_POLICY_DECISION_REQUIRED_LOCK1_NOT_SEALABLE"
    )
    for group, suffix, size in (
        ("external_non1801_union", "external_non1801_union", 875),
        ("affected_87_pb_pass_candidates", "affected_87_candidates", 87),
        ("affected_87_external_targets", "external_targets_21", 21),
    ):
        ids = set(exposure["audited_sets"][group]["pdb_ids"])
        matrix = exposure["exposure_matrix_by_audited_set"][group]
        counts = verdict["observed_overlap_counts_" + suffix]
        checks[f"s222_w1_{group}_counts"] = len(ids) == size == matrix[
            "set_size"
        ] and all(
            counts[key]
            == row["count"]
            == len(set(row["pdb_ids"]))
            == len(row["pdb_ids"])
            and set(row["pdb_ids"]) <= ids
            for key, source in (
                ("training", "training_manifest_4269"),
                ("eval5_canonical", "eval_canonical_900_cases"),
                ("strict_prior_g4_21548", "strict_prior_g4_scope_21548"),
                (
                    "historical_docking_rmsd_outcome_metrics",
                    "historical_docking_rmsd_outcome_metrics",
                ),
                ("locked_v1_sealed_runs", "locked_v1_sealed_runs"),
            )
            for row in [matrix["source_overlaps"][source]]
        )
    external = verdict["observed_overlap_counts_external_non1801_union"]
    candidates = verdict["observed_overlap_counts_affected_87_candidates"]
    targets = verdict["observed_overlap_counts_external_targets_21"]
    checks["s222_w1_exposure_disposition"] = (
        any(external.values())
        and external["locked_v1_sealed_runs"] == 0
        and not any(candidates.values())
        and targets["strict_prior_g4_21548"] > 0
        and exposure["prior_w3_note_refuted_for_full_external_pool"] is True
    )
    miss = s222_w2["missed_hits_analysis"]
    scope = s222_w2["honest_scope_classification"]
    layer = s222_w2["layer2_composition_audit"]
    impact = miss["cluster_impact_recomputation"]
    remaining = impact["remaining_after_discovered_miss_rejections"]
    hits = miss["all_discovered_hit_pairs"]
    affected = {pid for hit in hits for pid in hit["pdb_ids"]}
    affected_reps = affected & set(rep_pdbs)
    checks["s222_w2_p1_06_completeness_scope_honestly_reported"] = (
        scope["w3_prior_claim_boundary"] == "prescreened_global_pairwise"
        and scope["certified_scope_label"]
        == "expanded_permissive_and_composition_audited"
        and scope["exhaustive_all_pairs"] is False
        and scope["w3_original_claim_still_valid"] is False
        and scope["residual_unscreened_pairs"]
        == layer["unscreened_pairs_not_aligned"]
        > 0
        and layer["remaining_unscreened_pairs"] - layer["union_sample_aligned"]
        == scope["residual_unscreened_pairs"]
        and layer["uniform_random_sample_aligned"] > 0
        and 0
        <= layer["uniform_random_sample_hits"] / layer["uniform_random_sample_aligned"]
        == layer["uniform_random_sample_empirical_miss_rate"]
        <= scope["clopper_pearson_one_sided_95_upper_miss_rate"]
        == layer["clopper_pearson_one_sided_95_upper_miss_rate"]
        <= 1
    )
    checks["s222_w2_discovered_hits_and_cluster_impact"] = (
        len({(h["query_sha256"], h["target_sha256"]) for h in hits})
        == len(hits)
        == miss["total_unique_hit_pairs"]
        > 0
        and all(0.30 <= h["identity"] <= 1 for h in hits)
        and affected == set(miss["affected_clean_pdb_ids"]) <= clean_set
        and affected_reps
        == {pid for hit in hits for pid in hit["representative_pdb_ids"]}
        and len(clean_set) == miss["original_clean_structure_count"]
        and final_k_realized == miss["original_representative_count"]
        and affected_reps == set(miss["affected_representative_pdb_ids"])
        and len(affected) == miss["newly_rejected_clean_structure_count"]
        and len(affected_reps) == miss["newly_rejected_representative_count"]
        and clean_set - affected == set(miss["remaining_clean_pdb_ids"])
        and len(clean_set - affected)
        == remaining["clean_structure_count"]
        == miss["remaining_clean_structure_count"]
        and impact["full_277_w3_reproduction_check"]["computed_K_realized"]
        == final_k_realized
        and set(remaining["representative_pdb_ids"]) <= clean_set - affected
        and len(remaining["representative_pdb_ids"])
        == len(remaining["final_cluster_ids"])
        == remaining["recomputed_K_realized"]
        and remaining["recomputed_K_realized"]
        == len(set(remaining["representative_pdb_ids"]))
        == len(set(remaining["final_cluster_ids"]))
        == final_k_realized + remaining["delta_K_vs_w3_101"]
    )
    _verify_all_true(checks, "Stage 2.2.2 central verification")

    summary = {
        "schema_id": SCHEMA_ID,
        "stage": "step11_stage2_2_2",
        "generated_at_utc": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        ),
        "status": "COMPLETED_NON_SEALING",
        "lock1_scope": scope["w3_prior_claim_boundary"],
        "lock1_sealing_allowed": False,
        "claim_flags": dict(EXPECTED_CLAIM_FLAGS),
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "local_detail_files_verified": local_detail_status[
            "local_detail_files_verified"
        ],
        "local_detail_file_status": dict(
            local_detail_status["local_detail_file_status"]
        ),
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
            "primary_governing_policy_id": "strict_protocol_v2_verbatim",
        },
        "worker_evidence_provenance": {
            "w1_contract": {
                "path": _display_repo_path(w1_contract_path),
                "sha256": sha256_file(w1_contract_path),
                "bytes": w1_contract_path.stat().st_size,
            },
            "w1_population_freeze": {
                "path": _display_repo_path(w1_freeze_path),
                "sha256": sha256_file(w1_freeze_path),
                "bytes": w1_freeze_path.stat().st_size,
            },
            "w2_structural_pb_audit": {
                "path": _display_repo_path(w2_audit_path),
                "sha256": sha256_file(w2_audit_path),
                "bytes": w2_audit_path.stat().st_size,
            },
            "w3_leakage_and_attribution": {
                "path": _display_repo_path(w3_leakage_path),
                "sha256": sha256_file(w3_leakage_path),
                "bytes": w3_leakage_path.stat().st_size,
            },
            "s222_w1_exposure_contract_audit": {
                "path": _display_repo_path(s222_w1_exposure_path),
                "sha256": sha256_file(s222_w1_exposure_path),
                "bytes": s222_w1_exposure_path.stat().st_size,
            },
            "s222_w2_global_pairwise_audit": {
                "path": _display_repo_path(s222_w2_global_pw_path),
                "sha256": sha256_file(s222_w2_global_pw_path),
                "bytes": s222_w2_global_pw_path.stat().st_size,
            },
            "frozen_population_1801_manifest_sha256": manifest_sha_w1,
            "w2_persistent_detail_sha256": w2_detail_sha_w2,
            "w3_full_candidate_detail_sha256": w3_leakage["input_provenance"][
                "full_candidate_detail"
            ]["sha256"],
            "local_detail_files_verified": local_detail_status[
                "local_detail_files_verified"
            ],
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
            "governing_policy_id": "strict_protocol_v2_verbatim",
            "governing_leakage_rejected_union": int(
                w3_elig["governing_rejected_union_count"]
            ),
            "governing_rejection_channels": dict(
                w3_elig["governing_channel_rejected_counts"]
            ),
            "clean_eligible_structures_strict_v2_verbatim": int(
                w3_elig["clean_eligible_count"]
            ),
            "K_realized_strict_v2_verbatim": int(w3_final["K_realized"]),
            "clean_eligible_structures_extended_span_b": int(
                extended_sb_block["clean_structure_count"]
            ),
            "K_realized_extended_span_b": int(extended_sb_block["rebuilt_K_realized"]),
            "reference_linked_final_clusters": int(
                w3_final["reference_linked_final_cluster_count"]
            ),
            "preliminary_clusters_split_into_multiple_final": int(
                w3_prelim[
                    "preliminary_clusters_split_into_multiple_final_clusters_count"
                ]
            ),
            "final_clusters_merging_multiple_preliminary": int(
                w3_prelim["final_clusters_merging_multiple_preliminary_clusters_count"]
            ),
        },
        "lock1_classification": dict(w3_lock1),
        "protocol_v2_rule_consistency_audit": rule_consistency_audit,
        "policy_graph_rebuild_matrix": {
            pid: {
                key: value
                for key, value in rebuilds[pid].items()
                if key != "representative_pdb_ids"
            }
            for pid in REQUIRED_POLICY_IDS
        },
        "two_tier_overlap": dict(two_tier),
        "stage2_1_forecast_comparison": stage2_1_forecast,
        "binding_site_gapped_summary": {
            "governing_rule": w3_site["governing_site_rule"],
            "verbatim_rejected_union": int(w3_site["rejected_union_count"]),
            "verbatim_rejected_true_crystal_308": int(
                w3_site["rejected_true_crystal_site_count"]
            ),
            "verbatim_rejected_fallback_4775_partial_3d_site_unverified": int(
                w3_site["rejected_fallback_partial_3d_site_unverified_count"]
            ),
            "stage15_coverage_rejected_union": int(
                w3_site["stage15_coverage_sensitivity_union_count"]
            ),
            "verbatim_vs_stage15_coverage_delta": int(
                w3_site["verbatim_vs_stage15_coverage_delta_count"]
            ),
            "fallback_label": w3_site["fallback_portion_label"],
        },
        "p4_p5b_cross_audit_summary": {
            "evaluated_clean_pool": "strict_protocol_v2_verbatim",
            "evaluated_clean_structure_count": int(w3_elig["clean_eligible_count"]),
            "corpora": {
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
        },
        "stage2_2_2_critical_audit_findings": {
            "p1_08_exposure_history_audit": {
                "status": s222_w1["status"],
                "zero_exposure_claim_verdict": verdict["verdict"],
                "full_external_pool_875_training_overlaps": external["training"],
                "full_external_pool_875_eval_canonical_overlaps": external[
                    "eval5_canonical"
                ],
                "full_external_pool_875_strict_prior_g4_overlaps": external[
                    "strict_prior_g4_21548"
                ],
                "affected_87_candidates_training_overlaps": candidates["training"],
                "affected_87_candidates_eval_canonical_overlaps": candidates[
                    "eval5_canonical"
                ],
                "affected_87_candidates_strict_prior_g4_overlaps": candidates[
                    "strict_prior_g4_21548"
                ],
                "matched_external_targets_in_strict_prior_g4": targets[
                    "strict_prior_g4_21548"
                ],
                "reconciliation_verdict": reconciliation["reconciliation_verdict"],
                "owner_decision_required_before_lock1": policy[
                    "owner_decision_required_before_lock1"
                ],
            },
            "p1_06_global_pairwise_completeness_audit": {
                "w3_prior_claim_boundary": scope["w3_prior_claim_boundary"],
                "audit_scope_label": scope["certified_scope_label"],
                "exhaustive_all_pairs": scope["exhaustive_all_pairs"],
                "residual_unscreened_pairs": scope["residual_unscreened_pairs"],
                "total_unique_discovered_missed_pairs": len(hits),
                "affected_clean_structures_out_of_277": len(affected),
                "affected_representatives_out_of_101": len(affected_reps),
                "remaining_after_discovered_hits": remaining["clean_structure_count"],
                "recomputed_K_after_discovered_misses": remaining[
                    "recomputed_K_realized"
                ],
                "diagnostic_count_status": _expected_lock1_status(
                    remaining["recomputed_K_realized"]
                ),
                "uniform_random_stratum_empirical_miss_rate": layer[
                    "uniform_random_sample_empirical_miss_rate"
                ],
                "clopper_pearson_95_upper_miss_rate": scope[
                    "clopper_pearson_one_sided_95_upper_miss_rate"
                ],
            },
        },
        "central_verification_checks": checks,
        "all_central_checks_passed": True,
    }
    return summary


def render_stage2_2_summary_markdown(summary: Mapping[str, Any]) -> str:
    f = summary["end_to_end_funnel"]
    fc = summary["stage2_1_forecast_comparison"]
    cross = summary["p4_p5b_cross_audit_summary"]["corpora"]
    lock1 = summary["lock1_classification"]
    pb = summary["protocol_bindings"]
    rebuilds = summary["policy_graph_rebuild_matrix"]
    two_tier = summary["two_tier_overlap"]
    site = summary["binding_site_gapped_summary"]
    non_prior = summary["protocol_v2_rule_consistency_audit"][
        "protocol_v2_sec5_1_non_prior_g4_protected_pool"
    ]
    s222 = summary["stage2_2_2_critical_audit_findings"]
    p108 = s222["p1_08_exposure_history_audit"]
    p106 = s222["p1_06_global_pairwise_completeness_audit"]
    lines = [
        "# Step 11 Stage 2.2.2 · Integrated Eligibility Audit & Central Verification Summary",
        "",
        f"**Lock-1 remains blocked.** W3 classified the prescreen only. After rejecting newly discovered hits, "
        f"the diagnostic rebuild yields **{p106['recomputed_K_after_discovered_misses']} clusters** "
        f"(`{p106['diagnostic_count_status']}`). The remaining pairs have not been exhaustively checked.",
        "",
        f"- **Schema:** `{summary['schema_id']}`",
        f"- **Generated (UTC):** `{summary['generated_at_utc']}`",
        f"- **Status:** `{summary['status']}`",
        f"- **Protocol v2.1 SHA-256:** `{pb['protocol_v2_1_sha256']}`",
        f"- **Parent Protocol v2 SHA-256:** `{pb['parent_protocol_v2_sha256']}`",
        f"- **Primary Governing Policy:** `{pb['primary_governing_policy_id']}` (Protocol v2 §5.2 Global Pairwise `< 0.30` + §5.3 Verbatim Gapped Site `< 0.40`)",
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
        f"| **W3 prescreen only (Protocol v2 §5.2+§5.3 Verbatim)** | **{f['clean_eligible_structures_strict_v2_verbatim']:,}** | rejected union = `{f['governing_leakage_rejected_union']}` (global pairwise `{f['governing_rejection_channels']['full_chain_global_pairwise_strict_current_g4_scope']}`, verbatim site `{site['verbatim_rejected_union']}`, LIT-PCBA `{f['governing_rejection_channels']['lit_pcba_ligand_overlap']}`, Span B `0`, strict ligand `0`, PDB `0`) |",
        f"| **W3 prescreened clusters (`strict_protocol_v2_verbatim`)** | **{f['K_realized_strict_v2_verbatim']:,}** | `0` reference-linked, `0` final unknown -> **`{lock1['status']}`** |",
        f"| Extended Exploratory Tier (`span_b_plus_stage15_site_cov`) | **{f['clean_eligible_structures_extended_span_b']:,} / {f['K_realized_extended_span_b']:,}** | Omits §5.2 global pairwise & adds Stage 1.5 site coverage; requires explicit owner protocol amendment if adopted |",
        "",
        "## 2. Independent Post-Eligibility Graph Rebuild Matrix (All 8 Policy Tiers — P1-02 Resolved)",
        "",
        "Every row below removes that policy's rejected structures FIRST and rebuilds the Span B connected-component graph, contract attribution, and outcome-blind representatives from scratch.",
        "",
        "| Policy Tier | Clean | Rebuilt K_realized | Stale Survival | Graph Δ | >=100 Hard Min | >=150 Target | Lock-1 Status |",
        "|---|---:|---:|---:|---:|:---:|:---:|---|",
    ]
    for pid in REQUIRED_POLICY_IDS:
        b = rebuilds[pid]
        lines.append(
            f"| `{pid}` | {b['clean_structure_count']:,} | **{b['rebuilt_K_realized']:,}** | "
            f"{b['stale_cluster_survival_vs_extended_span_b']:,} | {b['graph_rebuild_vs_stale_delta']:+d} | "
            f"{'PASS' if b['meets_hard_min_100'] else 'MISS'} | "
            f"{'PASS' if b['meets_target_150'] else 'MISS'} | `{b['lock1_status']}` |"
        )
    lines.extend(
        [
            "",
            f"- **Two-tier overlap disclosure:** `strict_protocol_v2_verbatim` (`{two_tier['strict_verbatim_clean_count']}` structures / `{two_tier['strict_verbatim_rebuilt_K']}` clusters) is strictly nested (`{two_tier['strict_verbatim_is_subset_of_extended_span_b']}`) inside `span_b_plus_stage15_site_cov` (`{two_tier['extended_span_b_clean_count']}` structures / `{two_tier['extended_span_b_rebuilt_K']}` clusters); `{two_tier['shared_representative_pdb_count']}` representative PDBs are shared. They are overlapping tiers, NOT independent cohorts.",
            f"- **Binding-site rule separation (P0-02):** Protocol v2 §5.3 verbatim (`gapped_identity >= 0.40`) rejects **{site['verbatim_rejected_union']}** (`{site['verbatim_rejected_true_crystal_308']}` true crystal + `{site['verbatim_rejected_fallback_4775_partial_3d_site_unverified']}` `{site['fallback_label']}` fallback) vs Stage 1.5 coverage rule **{site['stage15_coverage_rejected_union']}** (Δ = `{site['verbatim_vs_stage15_coverage_delta']}`).",
            f"- **Non-`prior_g4` protected pool separation (P1-04):** `existing772`/`priority313` PDB self-matches = `{non_prior['pdb_self_match_count']}`; Span B hits decompose into exact same-PDB self = `{non_prior['span_b_same_pdb_self_only_count']}`, intra-1,801 pool siblings = `{non_prior['span_b_intra_1801_sibling_only_count']}`, external non-1,801 unsealed discovery candidates = `{non_prior['span_b_external_non1801_count']}` (rebuilt `K = {non_prior['rebuilt_K_if_excluding_external_non1801']}` if additionally excluded).",
            "",
            "## 3. Comparison vs Stage 2.1 Pre-Registered Yield Forecast (P1-03 Resolved)",
            "",
            f"- Stage 2.1 median forecast (`empirical rho = {fc['stage2_1_empirical_rho']:.4f}`, modeled on Span B + Stage 1.5 site rule): **{fc['predicted_median_expected_K']:.2f}** clusters (`95% PI = {fc['predicted_median_95_pi']}`, `P(K >= 150) = {fc['predicted_p_ge_150']*100:.2f}%`, `P(K >= 100) = {fc['predicted_p_ge_100']*100:.2f}%`)",
            f"- Extended Span B apples-to-apples realized yield: **{fc['stage2_2_realized_K_extended_span_b']}** clusters (error `{fc['extended_span_b_prediction_error']:+.2f}`, inside 95% PI = **`{fc['extended_span_b_inside_stage2_1_95_pi']}`**)",
            f"- W3 prescreened Protocol v2 yield (includes §5.2 global pairwise + §5.3 verbatim site): **{fc['stage2_2_realized_K_strict_protocol_v2_verbatim']}** clusters (inside Span-B-modeled 95% PI = `{fc['strict_verbatim_inside_stage2_1_95_pi']}`)",
            f"- Stage 2.2 empirical within-cluster structural+PB correlation: `pair_weighted_rho = {fc['stage2_2_realized_structural_pb_rho']:.4f}`",
            "",
            "## 4. Bidirectional P4 / P5b Training Corpus Cross-Leakage Audit (277 W3 prescreen survivors)",
            "",
            "| Corpus | Train PDBs | Exact PDB | Exact SMILES | Exact InChIKey | ECFP4>=0.85 | Span B (fwd/rev) | Local>=0.30 | Domain>=0.30 (aln>=50) | High-Domain>=0.50 (aln>=50) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for name in ("P4", "P5b"):
        c = cross[name]
        lines.append(
            f"| `{name}` | {c['train_pdb_count']:,} | {c['exact_pdb_overlap']} | "
            f"{c['exact_smiles_overlap']} | {c['exact_inchikey_overlap']} | "
            f"{c['ecfp4_ge_0_85_overlap']} | {c['span_b_fwd_hits']}/{c['span_b_rev_hits']} | "
            f"{c['local_ge_0_30_fwd_hits']} | {c['domain_ge_0_30_aln_ge_50_fwd_hits']} | "
            f"**{c['high_domain_ge_0_50_aln_ge_50_fwd_hits']}** |"
        )
    lines.extend(
        [
            "",
            "## 5. Stage 2.2.2 Critical Audit Findings (P1-08 Exposure & P1-06 Global Pairwise Completeness)",
            "",
            f"- **P1-08 Machine-Verifiable Exposure Audit (`{p108['zero_exposure_claim_verdict']}`):** "
            f"The 87 affected PB-passing candidates have `{p108['affected_87_candidates_training_overlaps']}` training / `{p108['affected_87_candidates_eval_canonical_overlaps']}` eval / `{p108['affected_87_candidates_strict_prior_g4_overlaps']}` strict `prior_g4` overlaps, "
            f"but the full 875 non-1,801 `existing772`/`priority313` pool has **`{p108['full_external_pool_875_training_overlaps']}` training, `{p108['full_external_pool_875_eval_canonical_overlaps']}` eval canonical (with RMSD outcomes), and `{p108['full_external_pool_875_strict_prior_g4_overlaps']}` strict `prior_g4`** overlaps (`{p108['matched_external_targets_in_strict_prior_g4']}`/21 matched external targets inside `prior_g4`). Verdict: **`{p108['reconciliation_verdict']}`**.",
            f"- **P1-06 Global Pairwise Completeness Audit (`{p106['audit_scope_label']}`):** "
            f"W3's `K=101` certifies **`{p106['w3_prior_claim_boundary']}`** ONLY. Expanded permissive MMseqs2 + stratified composition-bounded Biopython alignment discovered **`{p106['total_unique_discovered_missed_pairs']:,}` missed `global_pairwise >= 0.30` pairs** affecting **`{p106['affected_clean_structures_out_of_277']}/277`** clean structures and **`{p106['affected_representatives_out_of_101']}/101`** representatives (diagnostic rebuild on {p106['remaining_after_discovered_hits']} survivors **`K = {p106['recomputed_K_after_discovered_misses']}`**; uniform-random empirical miss rate `{p106['uniform_random_stratum_empirical_miss_rate']*100:.2f}%`, CP95 upper bound `{p106['clopper_pearson_95_upper_miss_rate']*100:.2f}%`). {p106['residual_unscreened_pairs']:,} pairs remain unaligned. This is not an exhaustive result.",
            "",
            "## 6. Central Independent Verification Checks",
            "",
            f"- All **{len(summary['central_verification_checks'])} / {len(summary['central_verification_checks'])}** cross-worker provenance, denominator conservation, Protocol v2 prescreen consistency, 8-tier independent graph rebuild, Stage 2.1 forecast non-null/probability-bound validation, Stage 2.2.2 W1/W2 binding, v1/v2 immutability, Zero-Torch, and non-sealing checks: **PASS**.",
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
        raise RuntimeError("Stage 2.2.2 summary JSON exceeds 2 MiB limit")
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
        description="Build and verify Step 11 Stage 2.2.2 integrated eligibility summary."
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
                "K_realized_strict_v2_verbatim": summary["end_to_end_funnel"][
                    "K_realized_strict_v2_verbatim"
                ],
                "K_realized_extended_span_b": summary["end_to_end_funnel"][
                    "K_realized_extended_span_b"
                ],
                "lock1_scope": summary["lock1_scope"],
                "lock1_sealing_allowed": summary["lock1_sealing_allowed"],
                "diagnostic_after_misses": summary["stage2_2_2_critical_audit_findings"]["p1_06_global_pairwise_completeness_audit"],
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
