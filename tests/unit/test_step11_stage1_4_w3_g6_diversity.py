"""Step 11 Stage 1.4 G6 independent-cluster diversity feasibility tests."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = (
    ROOT
    / "benchmarks/docking_search_v2/step11_stage1_4_g6_diversity_audit.py"
)
EVIDENCE_JSON = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_4_w3_g6_diversity_audit.json"
)
EVIDENCE_MD = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_4_w3_g6_diversity_audit.md"
)
VAULT_ROOT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")
MAX_EVIDENCE_BYTES = 2 * 1024 * 1024
CLAIM_KEYS = {
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
}


def _load_module():
    pkg_dir = ROOT / "benchmarks/docking_search_v2"
    if str(pkg_dir) not in sys.path:
        sys.path.insert(0, str(pkg_dir))
    spec = importlib.util.spec_from_file_location(
        "step11_stage1_4_w3_g6_diversity_test", MODULE_PATH
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_zero_torch_import_succeeds_with_torch_none():
    before = sys.modules.get("torch", "__absent__")
    sys.modules["torch"] = None
    try:
        module = _load_module()
        assert module.SCHEMA_ID == (
            "betelgeuze.step11_stage1_4_w3_g6_diversity_audit/1.0.0"
        )
        assert module.STAGE == "STEP11_STAGE1_4_RESEARCH_DISCOVERY"
        assert module.BASE_COMMIT == (
            "98ab9c4bdcb9276d7cfda22d7efcdfd9fb977c20"
        )
        assert module.PROPOSED_V2_LABEL == (
            "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY"
        )
        assert module.DAY0_TARGET_N == 150
        assert module.DAY0_HARD_MIN_N == 100
        assert module.STRICT_V2_INDEPENDENT_CLUSTER_TARGET == 150
        assert sys.modules.get("torch") is None
        assert "import torch" not in MODULE_PATH.read_text(encoding="utf-8")
    finally:
        if before == "__absent__":
            sys.modules.pop("torch", None)
        else:
            sys.modules["torch"] = before


def test_cluster_first_representative_selection_deterministic_and_bounded():
    module = _load_module()
    entries_meta = {}
    clusters = []
    # Cluster A: 2 prefilter entries (ordered by resolution/rfree/pdb_id)
    for pdb_id, res, rfree in (
        ("A2", 2.4, 0.20),
        ("A1", 1.5, 0.18),
        ("A3", 1.9, 0.21),
    ):
        entries_meta[pdb_id] = {
            "is_prefilter_366": True,
            "has_chosen_ligand_metadata": True,
            "resolution": res,
            "r_free": rfree,
        }
    clusters.append(
        {"cluster_id": "cA", "candidate_entries": ["A3", "A2", "A1"]}
    )
    # Cluster B: 1 prefilter + 1 non-prefilter
    entries_meta["B1"] = {
        "is_prefilter_366": True,
        "has_chosen_ligand_metadata": True,
        "resolution": 2.0,
        "r_free": 0.19,
    }
    entries_meta["B2"] = {
        "is_prefilter_366": False,
        "has_chosen_ligand_metadata": False,
        "resolution": 0.9,
        "r_free": 0.05,
    }
    clusters.append(
        {"cluster_id": "cB", "candidate_entries": ["B2", "B1"]}
    )
    # Cluster C: only non-prefilter (ineligible)
    entries_meta["C1"] = {
        "is_prefilter_366": False,
        "has_chosen_ligand_metadata": False,
        "resolution": 0.8,
        "r_free": 0.05,
    }
    clusters.append({"cluster_id": "cC", "candidate_entries": ["C1"]})
    # Cluster D: 2 prefilter entries
    for pdb_id in ("D1", "D2"):
        entries_meta[pdb_id] = {
            "is_prefilter_366": True,
            "has_chosen_ligand_metadata": True,
            "resolution": 2.2,
            "r_free": 0.20,
        }
    clusters.append(
        {"cluster_id": "cD", "candidate_entries": ["D2", "D1"]}
    )
    first = module.select_cluster_representatives(
        clusters, entries_meta, max_downloads=100, max_per_cluster=2
    )
    second = module.select_cluster_representatives(
        clusters, entries_meta, max_downloads=100, max_per_cluster=2
    )
    assert first == second  # deterministic
    assert first["eligible_novel_clusters_total"] == 3
    assert first["ineligible_novel_clusters_total"] == 1
    assert first["eligible_novel_clusters_covered"] == 3
    assert first["selected_pdb_ids"] == ["A1", "B1", "D1", "A3", "D2"]
    assert first["primary_selected_count"] == 3
    assert first["secondary_selected_count"] == 2
    assert "C1" not in first["selected_pdb_ids"]
    assert first["within_budget"] is True
    by_pdb = {item["pdb_id"]: item for item in first["selected_entries"]}
    assert by_pdb["A1"]["selection_role"] == "primary"
    assert by_pdb["A3"]["selection_role"] == "secondary"
    assert by_pdb["B1"]["selection_role"] == "primary"
    assert by_pdb["D1"]["selection_role"] == "primary"
    assert by_pdb["D2"]["selection_role"] == "secondary"
    # Single-rep-per-cluster mode.
    single = module.select_cluster_representatives(
        clusters, entries_meta, max_downloads=100, max_per_cluster=1
    )
    assert single["selected_pdb_ids"] == ["A1", "B1", "D1"]
    assert single["secondary_selected_count"] == 0
    # Bounded <=500 with 300 eligible clusters, 3 candidates each.
    many_entries = {}
    many_clusters = []
    for i in range(300):
        members = []
        for k in range(3):
            pdb_id = f"P{i:03d}_{k}"
            members.append(pdb_id)
            many_entries[pdb_id] = {
                "is_prefilter_366": True,
                "has_chosen_ligand_metadata": True,
                "resolution": 1.0 + k * 0.1,
                "r_free": 0.2,
            }
        many_clusters.append(
            {"cluster_id": f"c{i:03d}", "candidate_entries": members}
        )
    bounded = module.select_cluster_representatives(
        many_clusters,
        many_entries,
        max_downloads=module.MAX_REPRESENTATIVE_DOWNLOADS,
        max_per_cluster=2,
    )
    assert bounded["selected_count"] == 500
    assert bounded["max_downloads"] == 500
    assert bounded["within_budget"] is True
    assert len(bounded["selected_pdb_ids"]) == len(
        set(bounded["selected_pdb_ids"])
    )
    assert bounded["primary_selected_count"] == 300
    assert bounded["secondary_selected_count"] == 200
    assert bounded["eligible_novel_clusters_covered"] == 300
    with pytest.raises(ValueError):
        module.select_cluster_representatives(
            clusters, entries_meta, max_downloads=10, max_per_cluster=3
        )


def test_non_sealing_zero_run_guard_fail_closed(tmp_path):
    module = _load_module()
    vault_available = VAULT_ROOT.is_dir()
    if vault_available:
        assert not (VAULT_ROOT / "locked_v1").exists()
    guard_root = VAULT_ROOT if vault_available else tmp_path / "absent_vault"
    clean = module.verify_non_sealing_guard(
        guard_root, action_records=[module._action("raw_cache_read")]
    )
    assert clean["locked_v1_exists"] is False
    assert clean["vault_sealed"] is False
    assert clean["runs_verified"] is True
    assert clean["gpu_jobs"] == 0
    assert clean["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    with pytest.raises(RuntimeError):
        module.verify_non_sealing_guard(
            guard_root, action_records=[module._action("rmsd_evaluation")]
        )
    fake_vault = tmp_path / "vault"
    (fake_vault / "locked_v1").mkdir(parents=True)
    with pytest.raises(RuntimeError):
        module.verify_non_sealing_guard(fake_vault, action_records=[])
    if vault_available:
        assert not (VAULT_ROOT / "locked_v1").exists()


def test_stage1_4_evidence_schema_labels_scope_and_metadata():
    assert EVIDENCE_JSON.is_file() and EVIDENCE_MD.is_file()
    assert EVIDENCE_JSON.stat().st_size < MAX_EVIDENCE_BYTES
    assert EVIDENCE_MD.stat().st_size < MAX_EVIDENCE_BYTES
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    md = EVIDENCE_MD.read_text(encoding="utf-8")
    assert evidence["schema_id"] == (
        "betelgeuze.step11_stage1_4_w3_g6_diversity_audit/1.0.0"
    )
    assert evidence["stage"] == "STEP11_STAGE1_4_RESEARCH_DISCOVERY"
    assert evidence["base_commit"] == (
        "98ab9c4bdcb9276d7cfda22d7efcdfd9fb977c20"
    )
    assert evidence["branch"] == "w3/step11-stage1-4-g6-diversity-150"
    code_sha = evidence["worker_code_commit_sha"]
    assert (
        isinstance(code_sha, str)
        and len(code_sha) == 40
        and all(ch in "0123456789abcdef" for ch in code_sha)
        and code_sha != evidence["base_commit"]
    )
    assert evidence["label"] == "PROPOSED_V2_FEASIBILITY_ONLY"
    assert evidence["proposed_v2_feasibility_only"] is True
    assert evidence["applied_to_stage1"] is False
    assert evidence["applied_to_stage1_evidence"] is False
    assert evidence["applied_to_frozen_stage1_evidence"] is False
    assert evidence["locked_v1_exists"] is False
    assert evidence["vault_sealed"] is False
    assert evidence["docking_runs_executed"] == 0
    assert evidence["model_inferences_executed"] == 0
    assert evidence["rmsd_evaluations_executed"] == 0
    assert evidence["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    assert set(evidence["claim_flags"]) == CLAIM_KEYS
    assert all(value is False for value in evidence["claim_flags"].values())
    guard_labels = evidence["guard_labels"]
    assert guard_labels["label"] == "PROPOSED_V2_FEASIBILITY_ONLY"
    assert guard_labels["applied_to_stage1"] == "applied_to_stage1=false"
    assert guard_labels["applied_to_stage1_evidence"] == (
        "applied_to_stage1_evidence=false"
    )
    assert guard_labels["locked_v1_exists"] == "locked_v1_exists=false"
    assert guard_labels["vault_sealed"] == "vault_sealed=false"
    assert guard_labels["docking_runs_executed"] == (
        "docking_runs_executed=0"
    )
    assert guard_labels["model_inferences_executed"] == (
        "model_inferences_executed=0"
    )
    assert guard_labels["rmsd_evaluations_executed"] == (
        "rmsd_evaluations_executed=0"
    )
    assert evidence["zero_run_audit"]["runs_verified"] is True
    assert evidence["zero_run_audit"]["forbidden_action_records"] == []
    assert evidence["zero_run_audit"]["gpu_jobs"] == 0
    assert evidence["environment"]["torch_imported"] is False
    assert evidence["environment"]["zero_torch_runtime"] is True
    assert evidence["environment"]["mmseqs_release"] == "15-6f452"
    if VAULT_ROOT.is_dir():
        assert not (VAULT_ROOT / "locked_v1").exists()
    for required_literal in (
        "PROPOSED_V2_FEASIBILITY_ONLY",
        "applied_to_stage1=false",
        "applied_to_stage1_evidence=false",
        "locked_v1_exists=false",
        "vault_sealed=false",
        "docking_runs_executed=0",
        "model_inferences_executed=0",
        "rmsd_evaluations_executed=0",
        "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
    ):
        assert required_literal in md
    assert evidence["raw_inputs_unchanged_during_run"] is True
    assert evidence["raw_input_missing"] == []
    assert evidence["raw_inputs_match_stage1_1_recorded_hashes"][
        "all_match"
    ] is True
    assert evidence["search_reference_files_unchanged"] is True
    g4 = evidence["g4_exclusion_coverage"]
    assert g4["g4_pool_json_present"] is False
    assert g4["g4_cohort_pdb_ids"] == 17075
    assert g4["g4_ligand_inchikeys"] == 1810
    assert g4["g4_ligand_canonical_smiles"] == 1810
    assert g4["g4_pdb_ids_subset_unique_prior_ids"] is True
    assert g4["g4_smiles_subset_ref_ligands_canonical_smiles"] is True
    assert g4["g4_inchikeys_subset_ref_ligands_inchikeys"] is True
    assert g4["g4_target_sequences_count"] == 1263
    assert g4["g4_target_sequences_present_in_ref_full"] == 1263
    assert g4["g4_target_sequences_extra_added"] == 0
    assert evidence["g4_fasta_sequences_verified_in_ref_full"] is True

    scope = evidence["scope_11346_breakdown"]
    assert scope["cached_counts"] == {
        "total_graphql_entries": 14146,
        "total_search_entries": 14146,
        "prefilter_passing_entries": 3166,
        "downloaded_selected_entries": 2800,
        "downloaded_results_entries": 2800,
        "graphql_missing_entries": 0,
        "undownloaded_total_11346": 11346,
        "prefilter_passing_undownloaded_366": 366,
        "nonprefilter_undownloaded_10980": 10980,
    }
    assert scope["prefilter_rule_reproduction_2025"][
        "rules_match_cached_stage1_prefilter"
    ] is True
    assert scope["prefilter_rule_reproduction_2025"][
        "computed_passing_entries"
    ] == 3166
    assert scope["prefilter_rule_reproduction_2025"][
        "computed_ligand_pass_total"
    ] == 3333
    assert scope["nonprefilter_10980_metadata_reevaluated_with_passing_ligand_count"] == 0
    assert scope["graphql_polymer_fetch"]["n_ids_requested"] == 11346
    assert scope["graphql_polymer_fetch"]["missing_polymer_metadata_count"] == 0
    assert scope["sequence_counts"]["all_11346"][
        "entries_with_polymer_sequences"
    ] == 11346
    assert scope["sequence_counts"]["all_11346"][
        "raw_sequence_occurrences"
    ] == 14415
    assert scope["sequence_counts"]["all_11346"]["unique_sequences"] == 7263
    assert scope["sequence_counts"]["prefilter_passing_366"][
        "raw_sequence_occurrences"
    ] == 427
    assert scope["sequence_counts"]["prefilter_passing_366"][
        "unique_sequences"
    ] == 268
    assert scope["sequence_counts"]["nonprefilter_undownloaded_10980"][
        "raw_sequence_occurrences"
    ] == 13988
    assert scope["sequence_counts"]["nonprefilter_undownloaded_10980"][
        "unique_sequences"
    ] == 7098


def test_stage1_4_evidence_clusters_selection_download_pb_leakage():
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    cl25 = evidence["sequence_clusters_2025_undownloaded"]
    mm = cl25["mmseqs_search"]
    assert mm["raw_hit_rows"] == 712353
    assert mm["parsed_rows"] == 712353
    assert mm["qualifying_full_chain_span_rows"] == 189095
    assert mm["unique_qualifying_sequence_edges"] == 100533
    assert mm["undownloaded_query_raw_rows"] == 655584
    assert mm["undownloaded_query_qualifying_rows"] == 172003
    assert mm["undownloaded_query_unique_qualifying_edges"] == 97904
    assert mm["undownloaded_query_qualifying_rows_by_query_stratum"] == {
        "nonprefilter_10980": 168129,
        "prefilter_366": 3874,
    }
    assert mm["undownloaded_query_unique_qualifying_edges_by_target_tag"][
        "prior_g4"
    ] == 16452
    primary = cl25["primary_undownloaded_cluster_analysis"]
    assert primary["total_candidate_entry_clusters"] == 2241
    assert primary["novel_independent_entry_clusters"] == 1629
    assert primary["reference_linked_entry_clusters"] == 612
    assert primary["novel_entry_count"] == 3898
    assert primary["novel_prefilter_366_entry_count"] == 41
    assert primary["novel_nonprefilter_10980_entry_count"] == 3857
    assert primary["novel_clusters_with_prefilter_366"] == 32
    assert primary["novel_clusters_only_nonprefilter_10980"] == 1597
    assert primary["novel_clusters_with_both_prefilter_366_and_nonprefilter"] == 16
    assert primary["prefilter_366_entries_in_novel_clusters"] == 41
    assert primary["prefilter_366_entries_in_reference_linked_clusters"] == 325
    assert primary["reference_linked_clusters_by_reference_source"] == {
        "existing772": 151,
        "prior_g4": 540,
        "priority313": 80,
    }
    selc = cl25["selected_2800_comparison"]
    assert selc["selected_2800_entry_cluster_count"] == 392
    assert selc["selected_2800_clusters_not_prior_g4_linked"] == 183
    assert selc["primary_undownloaded_novel_clusters_total"] == 1629
    assert selc["primary_novel_clusters_also_represented_in_selected_2800"] == 55
    assert selc["primary_novel_clusters_absent_from_selected_2800"] == 1574
    assert selc["primary_novel_366_clusters_also_represented_in_selected_2800"] == 8
    assert selc["primary_novel_366_clusters_absent_from_selected_2800"] == 24

    selection = evidence["representative_selection"]
    assert selection["eligible_novel_clusters_total"] == 32
    assert selection["eligible_novel_clusters_covered"] == 32
    assert selection["eligible_novel_clusters_uncovered"] == 0
    assert selection["ineligible_novel_clusters_total"] == 1597
    assert selection["selected_count"] == 39
    assert selection["primary_selected_count"] == 32
    assert selection["secondary_selected_count"] == 7
    assert len(selection["selected_pdb_ids"]) == 39
    assert selection["within_budget"] is True
    dl = evidence["download_manifest"]
    assert dl["selected_count"] == 39
    assert dl["attempted_new_count"] == 39
    assert dl["ok_count"] == 39 and dl["failed_count"] == 0
    assert dl["total_bytes"] == 13795173
    assert dl["total_bytes_gib"] == 0.012848
    assert dl["within_download_budget"] is True
    assert dl["max_downloads"] == 500
    assert dl["max_bytes_total"] == 15 * 1024 * 1024 * 1024

    pb = evidence["structural_and_posebusters"]
    assert pb["n_downloaded_representatives_checked"] == 39
    assert pb["structural_pass_count"] == 10
    assert pb["structural_reject_count"] == 29
    assert pb["structural_reject_reason_counts"] == {
        "ligand_instance_not_one": 22,
        "occupancy_not_one": 7,
    }
    assert pb["posebusters_version"] == "0.3.1"
    assert pb["posebusters_checked_count"] == 10
    assert pb["posebusters_pass_count"] == 10
    assert pb["posebusters_status_counts"] == {"pass": 10}
    assert pb["docking_or_inference_used"] is False
    assert pb["per_check_failure_breakdown"]["combined_failed_check_counts"] == {}
    assert pb["posebusters_pass_pdb_ids"] == [
        "9LKW", "9MFP", "9MFR", "9NMD", "9O26", "9PSQ", "9R08", "9R1P",
        "9UYZ", "9W5Z",
    ]
    leak = evidence["realized_net_clusters_and_leakage"]
    assert leak["n_pb_pass_representatives"] == 10
    assert leak["distinct_novel_clusters_among_pb_pass"] == 9
    assert leak["pdb_id_overlap_count"] == 0
    assert leak["exact_ligand_overlap_count"] == 4
    assert leak["tanimoto_ge_0.85_count"] == 4
    assert leak["max_tanimoto_overall"] == 1.0
    assert leak["full_chain_local_rejected_count"] == 7
    assert leak["full_chain_short_rejected_count"] == 6
    assert leak["full_chain_span_rejected_count"] == 0
    assert leak["full_chain_legacy_alnlen_diagnostic_rejected_count"] == 0
    assert leak["site_default_rejected_count"] == 1
    assert leak["site_short_rejected_count"] == 1
    assert leak["global_pairwise_rejected_count"] == 2
    assert leak["lit_bad_count"] == 1
    assert leak["lit_scan_summary"]["n_queries"] == 10
    assert leak["lit_scan_summary"]["n_lit_rows_scanned"] == 1565523
    assert leak["lit_declared_total_rows"] == 1565523
    assert leak["lit_row_count_matches_declared_total"] is True
    assert leak["binding_site_3d_verification_status"] == (
        "PARTIAL_3D_SITE_UNVERIFIED"
    )
    bsv = leak["binding_site_3d_verification"]
    assert bsv["true_crystal_3d_site_reference_sequences"] == 308
    assert bsv["full_chain_fallback_reference_sequences"] == 4775
    assert bsv["full_chain_fallback_verification_status"] == "UNKNOWN"
    assert bsv["certified_3d_binding_site_zero_leakage"] is False
    expected = {
        "default_47": (1, 1, 48, 16, 134),
        "seq_id_mode_89": (2, 2, 91, 37, 113),
        "global_pairwise_82": (3, 3, 85, 36, 114),
        "span_sensitivity_A_120": (5, 4, 125, 50, 100),
        "span_sensitivity_B_118": (5, 4, 123, 51, 99),
    }
    for key, (clean_reps, new_clusters, delivered_clean, delivered_clusters, deficit) in expected.items():
        row = leak["realized_net_clusters_by_baseline"][key]
        assert row["rescued_post_lit_clean_count"] == clean_reps
        assert row["new_independent_clusters_added"] == new_clusters
        assert row["delivered_total_clean_candidates"] == delivered_clean
        assert row["delivered_total_independent_clusters"] == delivered_clusters
        assert row["cluster_deficit_to_150"] == deficit
        assert row["verdict"] == "DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS"
    assert leak["overall_verdict"] == (
        "POST_2025_CLUSTER_FIRST_REALIZED_DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS"
    )
    assert leak["any_baseline_reaches_150_independent_clusters"] is False
    assert leak["exact_deficits_by_baseline"] == {
        "default_47": 134,
        "seq_id_mode_89": 113,
        "global_pairwise_82": 114,
        "span_sensitivity_A_120": 100,
        "span_sensitivity_B_118": 99,
    }
    assert leak["modes"]["span_sensitivity_A_120"]["clean_pdb_ids"] == [
        "9MFP", "9MFR", "9O26", "9PSQ", "9R1P"
    ]
    assert leak["modes"]["default_47"]["clean_pdb_ids"] == ["9PSQ"]


def test_stage1_4_evidence_2024_sensitivity_and_day0_vs_v2():
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    meta24 = evidence["sensitivity_2024_temporal_cutoff"]
    assert meta24["label"] == "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY"
    assert meta24["applied_to_stage1"] is False
    assert meta24["frozen_temporal_cutoff_unchanged"] == (
        "2025-01-01T00:00:00Z"
    )
    assert meta24["sensitivity_window"] == {
        "from": "2024-01-01T00:00:00Z",
        "to": "2024-12-31T23:59:59Z",
    }
    assert meta24["search_api"]["total_count"] == 6426
    assert meta24["search_api"]["n_unique_ids"] == 6426
    assert len(meta24["search_api"]["query_sha256"]) == 64
    assert meta24["graphql_metadata_fetch"]["n_ids_requested"] == 6426
    assert meta24["graphql_metadata_fetch"]["n_pages"] == 108
    counts = meta24["counts"]
    assert counts["search_total_count"] == 6426
    assert counts["entries_fetched"] == 6426
    assert counts["missing_entries_metadata_count"] == 0
    assert counts["missing_required_metadata_field_entries"] == 11
    assert counts["release_date_min"].startswith("2024-01-03")
    assert counts["release_date_max"].startswith("2024-12-25")
    assert counts["entries_with_polymer_sequences"] == 6426
    assert counts["raw_sequence_occurrences"] == 8482
    assert counts["unique_sequences"] == 3958
    assert counts["stage1_prefilter_passing_entries"] == 1513
    assert counts["stage1_prefilter_passing_ligand_total"] == 1540
    assert counts["prefilter_raw_sequence_occurrences"] == 1796
    assert counts["prefilter_unique_sequences"] == 587
    assert meta24["labels"]["protocol"] == (
        "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY"
    )
    assert meta24["labels"]["metadata_and_sequence_only"] is True
    assert meta24["labels"]["mmcif_downloads"] == 0
    assert meta24["labels"]["posebusters_or_leakage_assertion"] == (
        "NOT_RUN_2024_SENSITIVITY"
    )
    assert meta24["labels"]["applied_to_stage1"] is False
    cl24 = evidence["sensitivity_2024_clusters"]
    assert cl24["sequence_counts"]["entries_2024"] == 6426
    assert cl24["sequence_counts"]["unique_sequences_2024"] == 3958
    c24 = cl24["cluster_analysis"]
    assert c24["total_2024_entry_clusters"] == 1414
    assert c24["novel_independent_2024_entry_clusters"] == 759
    assert c24["reference_linked_2024_entry_clusters"] == 655
    assert c24["novel_2024_entry_count"] == 1454
    assert c24["reference_linked_2024_entry_count"] == 4972
    assert c24["novel_clusters_with_2024_prefilter_passing_entries"] == 65
    assert c24["novel_2024_prefilter_passing_entry_count"] == 106
    assert c24["reference_linked_2024_prefilter_passing_entry_count"] == 1407
    assert cl24["mmseqs_search"]["raw_hit_rows"] == 461034
    assert cl24["mmseqs_search"]["qualifying_full_chain_span_rows"] == 117056
    assert cl24["mmseqs_search"]["unique_qualifying_sequence_edges"] == 95620
    assert cl24["labels"]["mmcif_downloads"] == 0
    assert cl24["mmseqs_search"]["rows"] == 461034

    road = evidence["day0_vs_proposed_v2_roadmap"]["day0_vs_proposed_v2"]
    day0 = road["day0"]
    v2 = road["proposed_v2"]
    assert day0["target_n_structures"] == 150
    assert day0["hard_min_structures"] == 100
    assert day0["one_per_cluster_preference"] is True
    assert day0["frozen_stage1_status"] == "BLOCKED"
    assert day0["post2025_realized_best_clean_candidates"] == 125
    assert day0["day0_hard_min_100_met"] is True
    assert day0["day0_target_150_met"] is False
    assert day0["day0_clean_candidate_deficit_to_150"] == 25
    assert v2["label"] == "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY"
    assert v2["applied_to_stage1"] is False
    assert v2["frozen_temporal_cutoff_unchanged"] == (
        "2025-01-01T00:00:00Z"
    )
    assert v2["realized_total_independent_clusters_by_baseline"] == {
        "default_47": 16,
        "seq_id_mode_89": 37,
        "global_pairwise_82": 36,
        "span_sensitivity_A_120": 50,
        "span_sensitivity_B_118": 51,
    }
    assert v2["realized_deficits_to_150_independent_clusters"] == {
        "default_47": 134,
        "seq_id_mode_89": 113,
        "global_pairwise_82": 114,
        "span_sensitivity_A_120": 100,
        "span_sensitivity_B_118": 99,
    }
    assert v2["best_realized_total_independent_clusters"] == 51
    assert v2["best_realized_deficit_to_150"] == 99
    assert v2["any_baseline_reaches_150"] is False
    assert v2["verdict"] == (
        "NO_GO_CURRENT_2025_CLUSTER_FIRST_POOL_BELOW_150_CLUSTERS"
    )
    assert v2["post2025_cluster_first_denominator"][
        "novel_independent_entry_clusters_all_undownloaded"
    ] == 1629
    assert v2["post2025_cluster_first_denominator"][
        "novel_clusters_with_prefilter_366"
    ] == 32
    assert v2["cluster_first_design_gain_vs_stage1_top_resolution"][
        "stage1_top_resolution_baseline_clean_counts"
    ] == {
        "default_47": 47,
        "seq_id_mode_89": 89,
        "global_pairwise_82": 82,
        "span_sensitivity_A_120": 120,
        "span_sensitivity_B_118": 118,
    }
    assert v2["cluster_first_design_gain_vs_stage1_top_resolution"][
        "stage1_top_resolution_baseline_clusters"
    ] == {
        "default_47": 15,
        "seq_id_mode_89": 35,
        "global_pairwise_82": 33,
        "span_sensitivity_A_120": 46,
        "span_sensitivity_B_118": 47,
    }
    assert v2["cluster_first_design_gain_vs_stage1_top_resolution"][
        "cluster_first_representatives_selected"
    ] == 39
    assert v2["cluster_first_design_gain_vs_stage1_top_resolution"][
        "downloads_saved_vs_all_366_prefilter_tail_entries"
    ] == 327
    assert v2["sensitivity_2024_cutoff"][
        "metadata_and_sequence_only"
    ] is True
    assert v2["sensitivity_2024_cutoff"]["mmcif_downloads"] == 0
    assert v2["sensitivity_2024_cutoff"]["novel_2024_entry_clusters"] == 759
    assert v2["sensitivity_2024_cutoff"][
        "novel_2024_clusters_with_prefilter_passing_entries"
    ] == 65
    assert "UNSAMPLED_NONPREFILTER_10980" in v2[
        "nonprefilter_10980_scope_status"
    ]
    assert "PARTIAL_3D_SITE_UNVERIFIED" in v2["binding_site_3d_status"]
    assert len(v2["roadmap_steps"]) == 5


def test_2024_query_and_target_fasta_include_new_y_sequences_nonempty(
    tmp_path, monkeypatch
):
    module = _load_module()
    seq_2025 = "MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVQ"
    seq_novel = "ACDEFGHIKLMNPQRSTVWYACDEFGHIKL"
    seq_similar = "MKTAYIAKQRQISFVKSHFSRQLEERLGLIEVA"
    assert len(seq_2025) == len(seq_similar)
    assert len({seq_2025, seq_novel, seq_similar}) == 3
    analysis_dir = tmp_path / "analysis"
    analysis_dir.mkdir()
    metadata = {
        "entries": [
            {
                "pdb_id": "P24A",
                "polymer_sequences": [seq_novel],
                "prefilter_passing": True,
                "n_polymer_sequences": 1,
            },
            {
                "pdb_id": "P24B",
                "polymer_sequences": [seq_novel],
                "prefilter_passing": False,
                "n_polymer_sequences": 1,
            },
            {
                "pdb_id": "P24C",
                "polymer_sequences": [seq_similar],
                "prefilter_passing": True,
                "n_polymer_sequences": 1,
            },
            {
                "pdb_id": "P24D",
                "polymer_sequences": [seq_2025],
                "prefilter_passing": True,
                "n_polymer_sequences": 1,
            },
        ],
    }
    universe = {
        "sequence_by_id": {"s000000": seq_2025},
        "seq_tags_by_id": {"s000000": ["selected2800"]},
    }
    (analysis_dir / "metadata_2024_sensitivity.json").write_text(
        json.dumps(metadata), encoding="utf-8"
    )
    (analysis_dir / "sequence_universe_2025.json").write_text(
        json.dumps(universe), encoding="utf-8"
    )
    observed = {}

    def fake_run_easysearch(
        query_fasta,
        target_fasta,
        output_tsv,
        tmp_dir,
        *,
        extra_flags=(),
        threads=4,
    ):
        query_records = module._read_fasta_simple(Path(query_fasta))
        target_records = module._read_fasta_simple(Path(target_fasta))
        observed["query"] = dict(query_records)
        observed["target"] = dict(target_records)
        observed["threads"] = int(threads)
        rows = []
        if (
            query_records.get("y000001") == seq_similar
            and target_records.get("s000000") == seq_2025
        ):
            span = len(seq_2025)
            rows.append(
                "\t".join(
                    [
                        "y000001",
                        "s000000",
                        "0.900",
                        str(span),
                        str(span),
                        str(span),
                        "1",
                        str(span),
                        "1",
                        str(span),
                        "1e-10",
                        "100",
                    ]
                )
            )
        output_tsv = Path(output_tsv)
        output_tsv.parent.mkdir(parents=True, exist_ok=True)
        output_tsv.write_text(
            ("\n".join(rows) + "\n") if rows else "", encoding="utf-8"
        )
        return {
            "command": ["mmseqs", "easy-search", str(query_fasta)],
            "returncode": 0,
            "elapsed_sec": 0.01,
            "rows": len(rows),
            "output_path": str(output_tsv),
            "output_sha256": module._sha256_file(output_tsv),
            "query_fasta": str(query_fasta),
            "query_fasta_sha256": module._sha256_file(query_fasta),
            "target_fasta": str(target_fasta),
            "target_fasta_sha256": module._sha256_file(target_fasta),
            "threads": int(threads),
            "stderr_tail": "",
        }

    monkeypatch.setattr(module, "_run_easysearch", fake_run_easysearch)
    result = module.analyze_2024_sensitivity_clusters(
        metadata_dir=analysis_dir,
        analysis_dir=analysis_dir,
        work_dir=tmp_path / "work",
        action_log=None,
    )
    query_fasta = analysis_dir / "seq_queries_2024_sensitivity.fasta"
    target_fasta = (
        analysis_dir / "seq_targets_2024_plus_2025_plus_prior.fasta"
    )
    expected = {
        "s000000": seq_2025,
        "y000000": seq_novel,
        "y000001": seq_similar,
    }
    query_records = module._read_fasta_simple(query_fasta)
    target_records = module._read_fasta_simple(target_fasta)
    assert query_records == expected
    assert target_records == expected
    assert observed["query"] == expected
    assert observed["target"] == expected
    assert observed["threads"] == module.MAX_MMSEQS_THREADS
    for fasta_path in (query_fasta, target_fasta):
        lines = fasta_path.read_text(encoding="utf-8").splitlines()
        assert lines and len(lines) % 2 == 0
        assert all(lines[index].startswith(">") for index in range(0, len(lines), 2))
        assert all(lines[index + 1] for index in range(0, len(lines), 2))
        assert sum(1 for line in lines if not line.strip()) == 0
    sequence_counts = result["sequence_counts"]
    assert sequence_counts["entries_2024"] == 4
    assert sequence_counts["unique_sequences_2024"] == 3
    assert sequence_counts["unique_sequences_2024_new_not_in_2025_prior"] == 2
    clusters = result["cluster_analysis"]
    assert clusters["total_2024_entry_clusters"] == 2
    assert clusters["novel_independent_2024_entry_clusters"] == 1
    assert clusters["reference_linked_2024_entry_clusters"] == 1
    assert clusters["novel_2024_entry_count"] == 2
    assert clusters["reference_linked_2024_entry_count"] == 2
    assert clusters["novel_clusters_with_2024_prefilter_passing_entries"] == 1
    assert clusters["novel_2024_prefilter_passing_entry_count"] == 1
    assert clusters["reference_linked_2024_prefilter_passing_entry_count"] == 2
    assert result["mmseqs_search"]["rows"] == 1
    assert result["mmseqs_search"]["qualifying_full_chain_span_rows"] == 1
    assert result["mmseqs_search"]["unique_qualifying_sequence_edges"] == 1


def test_2024_sensitivity_rejects_empty_query_sequence(tmp_path, monkeypatch):
    module = _load_module()
    analysis_dir = tmp_path / "analysis"
    analysis_dir.mkdir()
    (analysis_dir / "metadata_2024_sensitivity.json").write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "pdb_id": "EMPTY1",
                        "polymer_sequences": [""],
                        "prefilter_passing": False,
                        "n_polymer_sequences": 1,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (analysis_dir / "sequence_universe_2025.json").write_text(
        json.dumps(
            {
                "sequence_by_id": {"s000000": "MKTAYIAK"},
                "seq_tags_by_id": {},
            }
        ),
        encoding="utf-8",
    )
    calls = {"n": 0}

    def fail_run(*args, **kwargs):
        calls["n"] += 1
        raise AssertionError("MMseqs search must not run on empty query")

    monkeypatch.setattr(module, "_run_easysearch", fail_run)
    with pytest.raises(ValueError) as exc:
        module.analyze_2024_sensitivity_clusters(
            metadata_dir=analysis_dir,
            analysis_dir=analysis_dir,
            work_dir=tmp_path / "work",
            action_log=None,
        )
    assert str(exc.value) == "empty_sequence_in_2024_query_fasta"
    assert calls["n"] == 0
    assert not (analysis_dir / "seq_queries_2024_sensitivity.fasta").exists()
    assert not (
        analysis_dir / "seq_targets_2024_plus_2025_plus_prior.fasta"
    ).exists()


def test_write_fasta_rejects_empty_sequence(tmp_path):
    module = _load_module()
    target = tmp_path / "empty.fasta"
    with pytest.raises(ValueError, match="empty_sequence_in_fasta"):
        module._write_fasta(target, [("seq1", "")])
    assert not target.exists()
    assert not target.with_name(target.name + ".tmp").exists()
