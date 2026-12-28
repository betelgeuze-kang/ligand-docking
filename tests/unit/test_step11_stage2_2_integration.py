"""CI-safe cross-worker integration tests for Step 11 Stage 2.2 through 2.2.2."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SUMMARY_MODULE_PATH = (
    REPO_ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "step11_stage2_2_eligibility_summary.py"
)
EVIDENCE_DIR = REPO_ROOT / "benchmarks" / "docking_search_v2" / "evidence"
W1_CONTRACT_JSON = EVIDENCE_DIR / "step11_stage2_2_w1_protocol_v2_1_contract.json"
W2_AUDIT_JSON = EVIDENCE_DIR / "step11_stage2_2_w2_structural_pb_audit.json"
W3_LEAKAGE_JSON = (
    EVIDENCE_DIR / "step11_stage2_2_w3_leakage_and_attribution.json"
)
OPTION_A_JSON = EVIDENCE_DIR / "step11_stage2_1_option_a.json"


def _load_summary_module():
    spec = importlib.util.spec_from_file_location(
        "step11_stage2_2_eligibility_summary_under_test", SUMMARY_MODULE_PATH
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def test_stage2_2_central_summary_builds_and_passes_all_checks(tmp_path):
    mod = _load_summary_module()
    summary = mod.build_stage2_2_summary(vault_root=tmp_path / "nonexistent_vault")
    assert summary["all_central_checks_passed"] is True
    assert all(summary["central_verification_checks"].values())
    assert summary["locked_v1_exists"] is False
    assert summary["vault_sealed"] is False
    assert summary["STAGE2_TRAINING_AUTHORIZED"] is False
    assert summary["G4_STATUS"] == "BLOCKED"
    assert summary["G6_STATUS"] == "BLOCKED"
    assert summary["claim_flags"] == mod.EXPECTED_CLAIM_FLAGS

    assert summary["lock1_scope"] == "prescreened_global_pairwise"
    assert summary["lock1_sealing_allowed"] is False
    findings = summary["stage2_2_2_critical_audit_findings"]
    exposure = findings["p1_08_exposure_history_audit"]
    assert exposure["full_external_pool_875_training_overlaps"] == 8
    assert exposure["full_external_pool_875_eval_canonical_overlaps"] == 16
    assert exposure["full_external_pool_875_strict_prior_g4_overlaps"] == 68
    assert exposure["owner_decision_required_before_lock1"] is True
    audit = findings["p1_06_global_pairwise_completeness_audit"]
    assert audit["exhaustive_all_pairs"] is False
    assert audit["total_unique_discovered_missed_pairs"] == 1566
    assert audit["remaining_after_discovered_hits"] == 137
    assert audit["recomputed_K_after_discovered_misses"] == 40
    assert audit["diagnostic_count_status"] == "BLOCKED_HARD_MIN_NOT_MET"

    f = summary["end_to_end_funnel"]
    assert f["frozen_option_a_entries"] == 1801
    assert f["preliminary_span_b_clusters"] == 479
    assert f["download_ok"] == 1801
    assert f["download_failed"] == 0
    assert f["cryst_passed"] == 623
    assert f["cryst_failed"] == 1178
    assert f["pb_passed"] == 573
    assert f["pb_failed"] == 50
    assert f["preliminary_clusters_with_ge1_pb_pass"] == 196
    assert f["clusters_rescued_via_non_first_sorted_entry"] == 57
    # P0-01 + P0-02 + P1-01: Primary governing tier is strict Protocol v2 verbatim.
    assert f["governing_policy_id"] == "strict_protocol_v2_verbatim"
    assert f["clean_eligible_structures_strict_v2_verbatim"] == 277
    assert f["K_realized_strict_v2_verbatim"] == 101
    assert f["clean_eligible_structures_extended_span_b"] == 486
    assert f["K_realized_extended_span_b"] == 178
    assert summary["lock1_classification"]["status"] == "HARD_MIN_MET_TARGET_NOT_MET"
    assert summary["lock1_classification"]["lock1_sealing_allowed"] is False

    # P1-02: All 8 policy tiers independently graph-rebuilt.
    rebuilds = summary["policy_graph_rebuild_matrix"]
    assert set(rebuilds) == set(mod.REQUIRED_POLICY_IDS)
    assert rebuilds["strict_protocol_v2_verbatim"]["rebuilt_K_realized"] == 101
    assert rebuilds["global_pairwise_plus_stage15_site_cov"]["rebuilt_K_realized"] == 106
    assert rebuilds["span_b_plus_verbatim_site"]["rebuilt_K_realized"] == 166
    assert rebuilds["span_b_plus_stage15_site_cov"]["rebuilt_K_realized"] == 178
    assert rebuilds["span_a_plus_stage15_site_cov"]["rebuilt_K_realized"] == 130
    assert rebuilds["span_a_and_global_plus_verbatim_site"]["rebuilt_K_realized"] == 96
    assert rebuilds["local_strict_plus_verbatim_site"]["rebuilt_K_realized"] == 36
    assert rebuilds["strict_protocol_v2_verbatim_excl_external_non1801"]["rebuilt_K_realized"] == 96
    for pid in mod.REQUIRED_POLICY_IDS:
        assert rebuilds[pid]["independent_graph_rebuilt"] is True

    # P1-03: Stage 2.1 forecast non-null, accurate, and inside 95% PI for Span B.
    fc = summary["stage2_1_forecast_comparison"]
    assert fc["available"] is True
    assert fc["predicted_median_expected_K"] == pytest.approx(160.0901, abs=1e-3)
    assert fc["predicted_median_95_pi"] == [141, 179]
    assert fc["predicted_p_ge_150"] == pytest.approx(0.861542, abs=1e-4)
    assert fc["extended_span_b_inside_stage2_1_95_pi"] is True

    # P1-04: Self vs sibling vs external non-1801 separation explicitly populated.
    non_prior = summary["protocol_v2_rule_consistency_audit"][
        "protocol_v2_sec5_1_non_prior_g4_protected_pool"
    ]
    assert non_prior["pdb_self_match_count"] == 147
    assert non_prior["span_b_external_non1801_count"] == 87

    # P4/P5b high-domain overlap drops to 0 on strict verbatim 277 pool.
    corpora = summary["p4_p5b_cross_audit_summary"]["corpora"]
    assert corpora["P4"]["high_domain_ge_0_50_aln_ge_50_fwd_hits"] == 0
    assert corpora["P5b"]["high_domain_ge_0_50_aln_ge_50_fwd_hits"] == 0

    out_json = tmp_path / "summary.json"
    out_md = tmp_path / "summary.md"
    written = mod.write_summary(summary, output_json=out_json, output_md=out_md)
    assert written["json_bytes"] < mod.MAX_SUMMARY_BYTES
    md_text = out_md.read_text(encoding="utf-8")
    assert "None" not in md_text
    assert "160.09" in md_text
    assert "HARD_MIN_MET_TARGET_NOT_MET" in md_text


@pytest.mark.parametrize("without_private_files", [False, True])
def test_committed_stage2_2_summary_matches_live_rebuild(tmp_path, monkeypatch, without_private_files):
    if without_private_files:
        original = Path.is_file
        detail = json.loads(W3_LEAKAGE_JSON.read_text())["input_provenance"]
        private = {Path(detail[key]["path"]) for key in ("manifest", "full_candidate_detail")}
        private.add(Path(json.loads(W2_AUDIT_JSON.read_text())["persistent_detail"]["path"]))
        monkeypatch.setattr(Path, "is_file", lambda path: path not in private and original(path))
    mod = _load_summary_module()
    committed_json = EVIDENCE_DIR / "step11_stage2_2_eligibility_summary.json"
    committed_md = EVIDENCE_DIR / "step11_stage2_2_eligibility_summary.md"
    assert committed_json.is_file()
    assert committed_md.is_file()
    assert committed_json.stat().st_size < mod.MAX_SUMMARY_BYTES

    committed = json.loads(committed_json.read_text(encoding="utf-8"))
    rebuilt = mod.build_stage2_2_summary(vault_root=tmp_path / "nonexistent_vault")
    assert committed["stage"] == rebuilt["stage"] == "step11_stage2_2_2"
    assert committed["central_verification_checks"] == rebuilt["central_verification_checks"]
    key = "stage2_2_2_critical_audit_findings"
    assert committed[key] == rebuilt[key]
    assert committed_md.read_text(encoding="utf-8") == mod.render_stage2_2_summary_markdown(committed)
    assert committed["protocol_bindings"] == rebuilt["protocol_bindings"]
    saved = committed["worker_evidence_provenance"].copy()
    live = rebuilt["worker_evidence_provenance"].copy()
    assert saved.pop("local_detail_files_verified") == "verified_local_files"
    w2 = json.loads(W2_AUDIT_JSON.read_text(encoding="utf-8"))
    w3 = json.loads(W3_LEAKAGE_JSON.read_text(encoding="utf-8"))["input_provenance"]
    details = {
        "frozen_population_manifest": w3["manifest"],
        "w2_persistent_detail": w2["persistent_detail"],
        "w3_full_candidate_detail": w3["full_candidate_detail"],
    }
    statuses = {
        key: "verified" if Path(item["path"]).is_file() else "skipped_absent"
        for key, item in details.items()
    }
    assert rebuilt["local_detail_file_status"] == statuses
    expected = "skipped_ci_absent" if "skipped_absent" in statuses.values() else "verified_local_files"
    assert live.pop("local_detail_files_verified") == rebuilt["local_detail_files_verified"] == expected
    assert saved == live
    assert committed["end_to_end_funnel"] == rebuilt["end_to_end_funnel"]
    assert committed["lock1_classification"] == rebuilt["lock1_classification"]
    assert committed["policy_graph_rebuild_matrix"] == rebuilt["policy_graph_rebuild_matrix"]
    assert committed["stage2_1_forecast_comparison"] == rebuilt["stage2_1_forecast_comparison"]
    assert committed["p4_p5b_cross_audit_summary"] == rebuilt["p4_p5b_cross_audit_summary"]


def test_stage2_2_central_summary_fails_closed_on_missing_stage2_1_forecast(tmp_path):
    mod = _load_summary_module()
    bad_option_a = tmp_path / "bad_option_a.json"
    bad_option_a.write_text(json.dumps({"windows": {}}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="2015_2026_snapshot"):
        mod.build_stage2_2_summary(
            option_a_path=bad_option_a,
            vault_root=tmp_path / "nonexistent_vault",
        )


def test_stage2_2_central_summary_fails_closed_if_locked_v1_exists(tmp_path):
    mod = _load_summary_module()
    fake_vault = tmp_path / "vault"
    (fake_vault / "locked_v1").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="locked_v1_absent"):
        mod.build_stage2_2_summary(vault_root=fake_vault)


def test_stage2_2_zero_torch_import_isolation():
    assert "torch" not in sys.modules
    mod = _load_summary_module()
    assert mod.SCHEMA_ID == "betelgeuze.step11_stage2_2_eligibility_summary/1.2.0"
    assert "torch" not in sys.modules


# ---------------------------------------------------------------------------
# P0-03 adversarial tamper counterexamples (all must fail closed)
# ---------------------------------------------------------------------------


def test_tamper_duplicate_representative_pdb_fails_closed(tmp_path):
    mod = _load_summary_module()
    vault = tmp_path / "nonexistent_vault"

    # Counterexample #1a: all 101 primary representatives share one PDB ID.
    mutated = _read_json(W3_LEAKAGE_JSON)
    reps = mutated["final_independent_binding_chain_clusters"][
        "representatives"
    ]
    first_pdb = reps[0]["pdb_id"]
    for rep in reps:
        rep["pdb_id"] = first_pdb
    assert len({rep["pdb_id"] for rep in reps}) == 1
    bad_w3 = _write_json(tmp_path / "w3_duplicate_primary_reps.json", mutated)
    with pytest.raises(RuntimeError, match="w3_representative_pdb_ids_and_cluster_ids_unique"):
        mod.build_stage2_2_summary(
            w3_leakage_path=bad_w3, vault_root=vault
        )

    # Counterexample #1b: duplicate representative IDs in a policy tier.
    mutated_tier = _read_json(W3_LEAKAGE_JSON)
    tier = mutated_tier["eligibility_funnel"]["policy_graph_rebuilds"][
        "strict_protocol_v2_verbatim"
    ]
    tier["representative_pdb_ids"] = [tier["representative_pdb_ids"][0]] * len(
        tier["representative_pdb_ids"]
    )
    bad_w3_tier = _write_json(
        tmp_path / "w3_duplicate_tier_reps.json", mutated_tier
    )
    with pytest.raises(RuntimeError, match="w3_tier_representative_ids_unique"):
        mod.build_stage2_2_summary(
            w3_leakage_path=bad_w3_tier, vault_root=vault
        )


def test_tamper_wiped_global_pairwise_ids_fails_closed(tmp_path):
    mod = _load_summary_module()
    vault = tmp_path / "nonexistent_vault"

    # Counterexample #2a: wipe the governing channel ID list only.
    mutated_channel = _read_json(W3_LEAKAGE_JSON)
    mutated_channel["eligibility_funnel"][
        "governing_channel_rejected_pdb_ids"
    ]["full_chain_global_pairwise_strict_current_g4_scope"] = []
    bad_channel = _write_json(
        tmp_path / "w3_wiped_channel_global.json", mutated_channel
    )
    with pytest.raises(RuntimeError, match="w3_strict_global_pairwise_channel_matches_scope_ids"):
        mod.build_stage2_2_summary(
            w3_leakage_path=bad_channel, vault_root=vault
        )

    # Counterexample #2b: wipe the strict-scope rejected global_pairwise list.
    mutated_scope = _read_json(W3_LEAKAGE_JSON)
    mutated_scope["full_chain_sequence_leakage"]["scopes"][
        "strict_current_g4_scope"
    ]["rejected_pdb_ids"]["global_pairwise"] = []
    bad_scope = _write_json(
        tmp_path / "w3_wiped_scope_global.json", mutated_scope
    )
    with pytest.raises(RuntimeError, match="w3_strict_governing_full_chain_union_exact"):
        mod.build_stage2_2_summary(
            w3_leakage_path=bad_scope, vault_root=vault
        )


def test_tamper_lock1_status_for_k101_fails_closed(tmp_path):
    mod = _load_summary_module()
    vault = tmp_path / "nonexistent_vault"

    # Counterexample #3a: mutate primary Lock-1 status for K=101.
    mutated_primary = _read_json(W3_LEAKAGE_JSON)
    mutated_primary["lock1_classification"]["status"] = (
        "TARGET_MET_PENDING_OTHER_GATES"
    )
    bad_primary = _write_json(
        tmp_path / "w3_bad_lock1_primary.json", mutated_primary
    )
    with pytest.raises(RuntimeError, match="w3_lock1_status_matches_independent_k_recomputation"):
        mod.build_stage2_2_summary(
            w3_leakage_path=bad_primary, vault_root=vault
        )

    # Counterexample #3b: mutate the strict tier K=101 tier Lock-1 status.
    mutated_tier = _read_json(W3_LEAKAGE_JSON)
    mutated_tier["eligibility_funnel"]["policy_graph_rebuilds"][
        "strict_protocol_v2_verbatim"
    ]["lock1_status"] = "TARGET_MET_PENDING_OTHER_GATES"
    bad_tier = _write_json(tmp_path / "w3_bad_lock1_tier.json", mutated_tier)
    with pytest.raises(RuntimeError, match="w3_tier_lock1_statuses_match_independent_recomputation"):
        mod.build_stage2_2_summary(
            w3_leakage_path=bad_tier, vault_root=vault
        )


def test_tamper_w3_contract_hash_zeros_fails_closed(tmp_path):
    mod = _load_summary_module()
    vault = tmp_path / "nonexistent_vault"
    mutations = (
        ("protocol_sha256", "lock1_protocol_sha256"),
        ("protocol_v2_1_sha256", "lock1_protocol_v2_1"),
    )
    for field, name in mutations:
        mutated = _read_json(W3_LEAKAGE_JSON)
        mutated["lock1_classification"][field] = "0" * 64
        bad_w3 = _write_json(tmp_path / f"w3_zero_{name}.json", mutated)
        with pytest.raises(RuntimeError, match="w3_lock1_protocol"):
            mod.build_stage2_2_summary(
                w3_leakage_path=bad_w3, vault_root=vault
            )


def test_tamper_w1_v2_1_contract_hash_zeros_fails_closed(tmp_path):
    mod = _load_summary_module()
    vault = tmp_path / "nonexistent_vault"
    mutations = (
        ("protocol_v2_1_sha256", "v2_1_sha"),
        ("parent_protocol_v2_sha256", "parent_v2_sha"),
    )
    for field, name in mutations:
        mutated = _read_json(W1_CONTRACT_JSON)
        mutated[field] = "0" * 64
        bad_w1 = _write_json(tmp_path / f"w1_zero_{name}.json", mutated)
        with pytest.raises(RuntimeError, match="contract canonical validation failed"):
            mod.build_stage2_2_summary(
                w1_contract_path=bad_w1, vault_root=vault
            )


def test_tamper_stage2_1_probability_170_percent_fails_closed(tmp_path):
    mod = _load_summary_module()
    mutated = _read_json(OPTION_A_JSON)
    mutated["windows"]["2015_2026_snapshot"]["historical_rho_sensitivity"][
        "prob_ge_150"
    ] = 1.70
    bad_option_a = _write_json(tmp_path / "option_a_prob_170.json", mutated)
    with pytest.raises(RuntimeError, match="prob_ge_150"):
        mod.build_stage2_2_summary(
            option_a_path=bad_option_a,
            vault_root=tmp_path / "nonexistent_vault",
        )


def test_tamper_local_detail_sha256_mismatch_fails_closed(tmp_path):
    mod = _load_summary_module()
    vault = tmp_path / "nonexistent_vault"

    fake_w2_detail = tmp_path / "fake_w2_detail.json"
    fake_w2_detail.write_text("tampered w2 local detail", encoding="utf-8")
    mutated_w2 = _read_json(W2_AUDIT_JSON)
    mutated_w2["persistent_detail"]["path"] = str(fake_w2_detail)
    bad_w2 = _write_json(tmp_path / "w2_bad_local_detail.json", mutated_w2)
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        mod.build_stage2_2_summary(
            w2_audit_path=bad_w2, vault_root=vault
        )

    fake_w3_detail = tmp_path / "fake_w3_detail.json"
    fake_w3_detail.write_text("tampered w3 local detail", encoding="utf-8")
    mutated_w3 = _read_json(W3_LEAKAGE_JSON)
    mutated_w3["input_provenance"]["full_candidate_detail"]["path"] = str(
        fake_w3_detail
    )
    bad_w3 = _write_json(tmp_path / "w3_bad_local_detail.json", mutated_w3)
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        mod.build_stage2_2_summary(
            w3_leakage_path=bad_w3, vault_root=vault
        )


@pytest.mark.parametrize(
    "worker,field,value,check",
    [
        ("w1", "input_provenance.w3_evidence.sha256", "0" * 64, "w1_bound"),
        ("w2", "input_provenance.w3_evidence.sha256", "0" * 64, "w2_bound"),
        ("w1", "protocol_v2_1_contract_binding.binding_record.binding_valid", "true", "contract_lineage"),
        ("w1", "exposure_history_audit.zero_exposure_claim_verdict.observed_overlap_counts_external_non1801_union.training", 0, "union_counts"),
        ("w2", "honest_scope_classification.exhaustive_all_pairs", True, "completeness_scope"),
        ("w2", "missed_hits_analysis.total_unique_hit_pairs", 1, "cluster_impact"),
        ("w2", "missed_hits_analysis.cluster_impact_recomputation.remaining_after_discovered_miss_rejections.recomputed_K_realized", 101, "cluster_impact"),
    ],
)
def test_s222_audit_tampering(tmp_path, worker, field, value, check):
    mod = _load_summary_module()
    inputs = {
        "w1": ("s222_w1_exposure_path", mod.DEFAULT_S222_W1_EXPOSURE_PATH),
        "w2": ("s222_w2_global_pw_path", mod.DEFAULT_S222_W2_GLOBAL_PW_PATH),
    }
    arg, source = inputs[worker]
    payload = _read_json(source)
    node = payload
    *parents, key = field.split(".")
    for parent in parents:
        node = node[parent]
    assert key in node
    node[key] = value
    path = _write_json(tmp_path / "altered.json", payload)
    with pytest.raises(RuntimeError, match=check):
        mod.build_stage2_2_summary(vault_root=tmp_path / "vault", **{arg: path})
