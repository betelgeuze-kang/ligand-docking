"""Step 11 Stage 1.5 R3.5 purge viability + unified G6 cluster tests."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = (
    ROOT
    / "benchmarks/docking_search_v2/step11_stage1_5_train_purge_and_g6_union.py"
)
EVIDENCE_JSON = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_5_w3_train_purge_g6_union.json"
)
EVIDENCE_MD = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_5_w3_train_purge_g6_union.md"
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
        "step11_stage1_5_w3_test", MODULE_PATH
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_zero_torch_import_and_constants():
    before = sys.modules.get("torch", "__absent__")
    sys.modules["torch"] = None
    try:
        module = _load_module()
        assert module.SCHEMA_ID == (
            "betelgeuze.step11_stage1_5_w3_train_purge_g6_union/1.0.0"
        )
        assert module.STAGE == (
            "STEP11_STAGE1_5_R35_OVERLAP_AND_PURGE_AUDIT"
        )
        assert module.BASE_COMMIT == (
            "2b09102eb7584894a54944a5f566873284a1dcc7"
        )
        assert module.BRANCH == (
            "w3/step11-stage1-5-train-purge-g6-union"
        )
        assert module.VERSION == "v0.13.0-beta"
        assert module.STAGE2_TRAINING_AUTHORIZED is False
        assert sys.modules.get("torch") is None
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "import torch" not in source
        assert "torch." not in source
    finally:
        if before == "__absent__":
            sys.modules.pop("torch", None)
        else:
            sys.modules["torch"] = before


def test_purge_monotonicity_pure_and_evidence():
    module = _load_module()
    good = {
        "P1_EXACT_PDB": 4269,
        "P2_BB_OVERLAP": 3758,
        "P3_BB_SITE_LIGAND_MAXDIR": 3782,
        "P3_BB_SITE_LIGAND_STRICTBIDIR": 3812,
        "P3_LIGAND_SIMILAR_ONLY": 4143,
        "P4_FULL_POLYMER_597": 3744,
    }
    check = module.purge_monotonicity_check(good)
    assert check["P4_le_P2_le_P1_le_4269"] is True
    assert check["P3_nested_relations_hold"] is True
    assert check["all_monotonicity_checks_pass"] is True
    bad = dict(good)
    bad["P4_FULL_POLYMER_597"] = 3800  # P4 > P2 violates
    assert module.purge_monotonicity_check(bad)[
        "P4_le_P2_le_P1_le_4269"
    ] is False
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    mono = evidence["part_a_r35_train_purge"]["monotonicity"]
    assert mono["all_monotonicity_checks_pass"] is True
    assert mono["survivor_counts"] == good
    assert mono["P4_le_P2_le_P1_le_4269"] is True
    assert mono["P3_nested_relations_hold"] is True


def test_venn_dedup_set_algebra_and_zero_duplicates():
    module = _load_module()
    v = module.venn_dedup_pools(
        {
            "pool1": ["A", "B", "C"],
            "pool2": ["D", "E"],
            "pool3": ["F"],
        }
    )
    assert v["row_count_total"] == 6
    assert v["union_unique_pdb_count"] == 6
    assert v["duplicates_removed_by_pdb_dedup"] == 0
    assert v["triple_overlap_count"] == 0
    assert all(x["count"] == 0 for x in v["pair_overlaps"].values())
    assert all(x == 0 for x in v["within_pool_duplicate_counts"].values())
    assert v["zero_duplicates_after_dedup"] is True
    overlap = module.venn_dedup_pools(
        {
            "pool1": ["A", "B", "A"],
            "pool2": ["B", "C"],
            "pool3": ["C", "D"],
        }
    )
    assert overlap["within_pool_duplicate_counts"]["pool1"] == 1
    assert overlap["pair_overlaps"]["pool1__pool2"]["count"] == 1
    assert overlap["pair_overlaps"]["pool1__pool3"]["count"] == 0
    assert overlap["pair_overlaps"]["pool2__pool3"]["count"] == 1
    assert overlap["union_unique_pdb_count"] == 4
    assert overlap["duplicates_removed_by_pdb_dedup"] == 3
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    ven = evidence["part_b_g6_unified_union"]["pool_summary"][
        "venn_pb_pass"
    ]
    assert evidence["part_b_g6_unified_union"]["pool_summary"][
        "entries_total"
    ] == 1014
    assert evidence["part_b_g6_unified_union"]["pool_summary"][
        "unique_pdbs_after_dedup"
    ] == 1014
    assert evidence["part_b_g6_unified_union"]["pool_summary"][
        "duplicates_after_dedup"
    ] == 0
    assert ven["row_count_total"] == 1014
    assert ven["union_unique_pdb_count"] == 1014
    assert ven["duplicates_removed_by_pdb_dedup"] == 0
    assert ven["triple_overlap_count"] == 0
    assert all(x["count"] == 0 for x in ven["pair_overlaps"].values())
    assert all(x == 0 for x in ven["within_pool_duplicate_counts"].values())


def test_stage1_3_vs_stage1_4_reconciliation_invariants():
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    recon = evidence["part_b_g6_unified_union"][
        "reconciliation_stage1_3_vs_stage1_4"
    ]
    assert recon["actual_stage1_3_evidence_filename"] == (
        "step11_stage1_3_w3_g6_313_feasibility.json"
    )
    assert recon["user_mentioned_filename_exists"] is False
    assert recon["stage1_3_via_git_show_research_branch"][
        "matches_worktree_file"
    ] is True
    assert recon["diagnosis"] == (
        "DIFFERENT_CANDIDATE_POOLS_SHARING_BASELINE_47_NOT_SAME_POOL_CONTRADICTION"
    )
    assert recon["span_b_baseline_clusters"] == 47
    assert recon["stage1_3"]["priority_313_pdb_count"] == 313
    assert recon["stage1_3"]["priority_313_pb_pass_count"] == 232
    assert recon["stage1_3"]["span_b_clean_count"] == 44
    assert recon["stage1_3"]["new_independent_clusters"] == 15
    assert recon["stage1_3"]["delivered_total_clusters"] == 62
    assert 47 + 15 == 62
    assert recon["stage1_4"]["selected_representative_count"] == 39
    assert recon["stage1_4"]["undownloaded_366_pb_pass_count"] == 10
    assert recon["stage1_4"]["span_b_clean_count"] == 5
    assert recon["stage1_4"]["new_independent_clusters"] == 4
    assert recon["stage1_4"]["delivered_total_clusters"] == 51
    assert 47 + 4 == 51
    assert recon["pool_overlaps"][
        "priority313_vs_stage14_selected_representatives"
    ]["count"] == 0
    assert recon["pool_overlaps"][
        "priority313_pb_pass_vs_stage14_pb_pass"
    ]["count"] == 0
    assert recon["baseline_pool1_span_b_clean"]["count"] == 118
    unified = recon["unified_span_b_result_strict_scope"]
    assert unified["clusters"] == 66
    assert unified["clean_candidates"] == 167
    assert unified["baseline_containing_components"] == 47
    assert unified["new_independent_clusters_beyond_baseline"] == 19
    assert unified["matches_expected_pool_sum"] is True
    assert 47 + 15 + 4 == 66
    assert recon["stage1_3"]["post_lit_clean_counts_by_baseline"] == {
        "default_47": 22,
        "seq_id_mode_89": 37,
        "global_pairwise_82": 36,
        "span_sensitivity_A_120": 43,
        "span_sensitivity_B_118": 44,
    }
    assert recon["stage1_4"]["post_lit_clean_counts_by_baseline"] == {
        "default_47": 1,
        "seq_id_mode_89": 2,
        "global_pairwise_82": 3,
        "span_sensitivity_A_120": 5,
        "span_sensitivity_B_118": 5,
    }


def test_stage1_5_evidence_schema_guards_labels_and_provenance():
    assert EVIDENCE_JSON.is_file() and EVIDENCE_MD.is_file()
    assert EVIDENCE_JSON.stat().st_size < MAX_EVIDENCE_BYTES
    assert EVIDENCE_MD.stat().st_size < MAX_EVIDENCE_BYTES
    ev = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    md = EVIDENCE_MD.read_text(encoding="utf-8")
    assert ev["schema_id"] == (
        "betelgeuze.step11_stage1_5_w3_train_purge_g6_union/1.0.0"
    )
    assert ev["stage"] == (
        "STEP11_STAGE1_5_R35_OVERLAP_AND_PURGE_AUDIT"
    )
    assert ev["base_commit"] == (
        "2b09102eb7584894a54944a5f566873284a1dcc7"
    )
    assert ev["branch"] == "w3/step11-stage1-5-train-purge-g6-union"
    code_sha = ev["worker_code_commit_sha"]
    assert (
        isinstance(code_sha, str)
        and len(code_sha) == 40
        and all(c in "0123456789abcdef" for c in code_sha)
        and code_sha != ev["base_commit"]
    )
    assert ev["version"] == "v0.13.0-beta"
    assert ev["G4_STATUS"] == "BLOCKED"
    assert ev["G6_STATUS"] == "BLOCKED"
    assert ev["stage2_training_authorized"] is False
    assert ev["applied_to_stage1"] is False
    assert ev["applied_to_stage1_evidence"] is False
    assert ev["applied_to_frozen_stage1_evidence"] is False
    assert ev["locked_v1_exists"] is False
    assert ev["vault_sealed"] is False
    assert ev["docking_runs_executed"] == 0
    assert ev["model_inferences_executed"] == 0
    assert ev["rmsd_evaluations_executed"] == 0
    assert ev["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    assert set(ev["claim_flags"]) == CLAIM_KEYS
    assert all(v is False for v in ev["claim_flags"].values())
    gl = ev["guard_labels"]
    assert gl["applied_to_stage1"] == "applied_to_stage1=false"
    assert gl["applied_to_stage1_evidence"] == (
        "applied_to_stage1_evidence=false"
    )
    assert gl["locked_v1_exists"] == "locked_v1_exists=false"
    assert gl["vault_sealed"] == "vault_sealed=false"
    assert gl["stage2_training_authorized"] == (
        "stage2_training_authorized=false"
    )
    assert gl["G4_STATUS"] == "G4_STATUS=BLOCKED"
    assert gl["G6_STATUS"] == "G6_STATUS=BLOCKED"
    assert gl["docking_runs_executed"] == "docking_runs_executed=0"
    assert gl["model_inferences_executed"] == (
        "model_inferences_executed=0"
    )
    assert gl["rmsd_evaluations_executed"] == (
        "rmsd_evaluations_executed=0"
    )
    assert ev["zero_run_audit"]["runs_verified"] is True
    assert ev["zero_run_audit"]["forbidden_action_records"] == []
    assert ev["zero_run_audit"]["gpu_jobs"] == 0
    assert ev["environment"]["torch_imported"] is False
    assert ev["environment"]["zero_torch_runtime"] is True
    assert ev["environment"]["mmseqs_release"] == "15-6f452"
    assert ev["environment"]["network_downloads"] == 0
    assert not (VAULT_ROOT / "locked_v1").exists()
    prov = ev["input_provenance"]
    assert prov["missing_inputs"] == []
    assert prov["inputs_unchanged_read_only"] is True
    for check in prov["recorded_hash_consistency"].values():
        assert check["all_checked_match"] is True
        assert check["checked_files"] > 0
        assert check["mismatched_files"] == []
    for literal in (
        "applied_to_stage1=false",
        "applied_to_stage1_evidence=false",
        "locked_v1_exists=false",
        "vault_sealed=false",
        "stage2_training_authorized=false",
        "G4_STATUS=BLOCKED",
        "G6_STATUS=BLOCKED",
        "docking_runs_executed=0",
        "model_inferences_executed=0",
        "rmsd_evaluations_executed=0",
        "v0.13.0-beta",
    ):
        assert literal in md


def test_part_a_purge_metrics_attribution_ligands_and_viability():
    ev = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    a = ev["part_a_r35_train_purge"]
    assert a["train_manifest"]["verified_cases"] == 4269
    assert a["train_manifest"]["unique_pdb_ids"] == 4269
    assert a["sequence_mapping"]["train_pdbs_with_metadata_sequence"] == 4269
    assert a["sequence_mapping"]["unique_sequence_hashes"] == 2932
    assert a["sequence_mapping"]["train_pdbs_missing_sequence"] == 0
    assert a["rr7_pair_mapping"]["pair_rows_total"] == 597
    assert a["rr7_pair_mapping"]["binding_binding_pairs"] == 570
    assert a["rr7_pair_mapping"][
        "train_pdbs_in_span_pairs_sequence_hash_mapping"
    ] == 525
    assert a["rr7_pair_mapping"]["needed_span_train_pdbs"] == 525
    assert a["rr7_pair_mapping"]["unresolved_train_sequence_hashes"] == 0
    assert a["rr7_given_counts_verification"]["matches_expected"] is True
    assert a["eval_cohorts"]["eval_union_pdb_count"] == 815
    assert a["eval_cohorts"]["exact_train_eval_overlap_count"] == 0
    assert a["pair_sets"] == {
        "binding_binding_pairs": 570,
        "maxdir_site_ge_0_40_pairs": 519,
        "strict_bidir_site_ge_0_40_pairs": 460,
        "ligand_similar_pairs": 54,
        "maxdir_or_ligand_pairs": 519,
        "strict_bidir_or_ligand_pairs": 460,
        "ligand_similar_inside_maxdir": 54,
        "ligand_similar_inside_strict_bidir": 54,
        "ligand_similar_unique_train_sequence_hashes": 52,
        "ligand_similar_train_pdbs_sequence_hash_mapping": 126,
        "ligand_similar_train_pdbs_best_pair_direct": 51,
    }
    expected = {
        "P1_EXACT_PDB": (0, 4269, 2932, 1603, 2751, 1560, 2188),
        "P2_BB_OVERLAP": (511, 3758, 2629, 1516, 2357, 1310, 2012),
        "P3_BB_SITE_LIGAND_MAXDIR": (487, 3782, 2645, 1517, 2369, 1318, 2022),
        "P3_BB_SITE_LIGAND_STRICTBIDIR": (457, 3812, 2671, 1524, 2389, 1329, 2037),
        "P3_LIGAND_SIMILAR_ONLY": (126, 4143, 2878, 1586, 2656, 1506, 2135),
        "P4_FULL_POLYMER_597": (525, 3744, 2615, 1509, 2356, 1310, 2005),
    }
    for name, (rm, surv, seq, clusters, ik, scaffolds, mclusters) in expected.items():
        p = a["policy_metrics"][name]
        assert p["removed_complex_count"] == rm
        assert p["surviving_complex_count"] == surv
        assert p["unique_surviving_pdbs"] == surv
        assert p["surviving_binding_chain_sequence_hashes"] == seq
        assert p["mmseqs2_span_cluster_stats"]["cluster_count"] == clusters
        assert p["unique_ligands_inchikey"] == ik
        assert p["unique_murcko_scaffolds"] == scaffolds
        assert p["manifest_cluster_id_count"] == mclusters
        assert p["ligand_metadata_coverage"]["canonical_smiles_available"] == surv
        assert p["ligand_metadata_coverage"]["canonicalization_failures"] == 0
        assert p["ligand_metadata_coverage"]["murcko_scaffold_available"] == surv
        assert p["ligand_metadata_coverage"]["murcko_scaffold_failure_count"] == 0
    base = a["baseline"]
    assert base["complex_count"] == 4269
    assert base["unique_sequence_hashes"] == 2932
    assert base["mmseqs2_span_cluster_stats"]["cluster_count"] == 1603
    assert base["unique_ligands_inchikey"] == 2751
    assert base["unique_murcko_scaffolds"] == 1560
    assert base["ligand_failures"]["parse"] == 0
    assert base["ligand_failures"]["inchikey"] == 0
    assert base["ligand_failures"]["murcko"] == 0
    assert base["ligand_failures"]["empty_acyclic_murcko_scaffold_count"] == 783
    assert base["unique_murcko_scaffolds_including_empty_class"] == 1561
    assert a["monotonicity"]["all_monotonicity_checks_pass"] is True
    assert a["viability"]["verdict"] == (
        "CONDITIONAL_VIABILITY_FOR_CLEAN_R41_POSE_RANKER_RETRAINING_"
        "ONLY_WITH_P4_STRICTEST_PURGE"
    )
    assert a["viability"]["p1_p2_p3_insufficient_for_clean_corpus"] is True
    assert a["viability"]["p4_strictest_required"] is True
    assert a["viability"]["stage2_training_authorized"] is False
    assert a["viability"]["no_training_executed"] is True
    # attribution P4 exact rows
    att4 = a["per_cohort_purge_attribution"]["P4_FULL_POLYMER_597"]
    rows4 = {r["eval_cohort"]: r for r in att4["rows"]}
    assert rows4["PB-120"]["train_complexes_lost_attributed_nonexclusive"] == 295
    assert rows4["PB-120"]["train_complexes_lost_attributed_exclusive"] == 227
    assert rows4["PB-Unseen-100"]["train_complexes_lost_attributed_nonexclusive"] == 169
    assert rows4["Sealed-R4-Drug"]["train_complexes_lost_attributed_nonexclusive"] == 117
    assert rows4["CASF-2016"]["train_complexes_lost_attributed_nonexclusive"] == 28
    assert rows4["CASF-85"]["train_complexes_lost_attributed_nonexclusive"] == 17
    assert rows4["Sealed-R3"]["train_complexes_lost_attributed_nonexclusive"] == 44
    assert rows4["LIT-PCBA"]["train_complexes_lost_attributed_nonexclusive"] == 21
    assert att4["unique_train_pdbs_attributed_to_any_cohort"] == 525
    assert att4["policy_removed_unique_train_pdbs"] == 525
    assert att4["unattributed_train_pdbs"] == []
    assert att4["train_pdbs_attributed_to_multiple_cohorts"] == 102
    att2 = a["per_cohort_purge_attribution"]["P2_BB_OVERLAP"]
    assert att2["policy_removed_unique_train_pdbs"] == 511
    assert att2["unique_train_pdbs_attributed_to_any_cohort"] == 511
    assert att2["unattributed_train_pdbs"] == []
    assert att2["rows"][0]["eval_cohort"] == "PB-120"
    assert att2["rows"][0]["train_complexes_lost_attributed_nonexclusive"] == 284
    att1 = a["per_cohort_purge_attribution"]["P1_EXACT_PDB"]
    assert att1["policy_removed_unique_train_pdbs"] == 0
    assert all(
        r["train_complexes_lost_attributed_nonexclusive"] == 0
        for r in att1["rows"]
    )


def test_part_b_unified_clusters_scopes_and_verdict():
    ev = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    b = ev["part_b_g6_unified_union"]
    assert b["pool_summary"]["entries_total"] == 1014
    assert b["pool_summary"]["unique_pdbs_after_dedup"] == 1014
    assert b["pool_summary"]["duplicates_after_dedup"] == 0
    assert b["pool_summary"]["existing_clean_union_by_baseline"] == {
        "default_47": 70,
        "seq_id_mode_89": 128,
        "global_pairwise_82": 121,
        "span_sensitivity_A_120": 168,
        "span_sensitivity_B_118": 167,
    }
    strict_def = b["g4_scope_definitions"]["strict_current_g4_scope"]
    verified_def = b["g4_scope_definitions"]["verified_g4_scope"]
    assert strict_def["g4_component_counts"] == {
        "pdb_ids": 17075,
        "ligand_canonical_smiles": 1810,
        "ligand_inchikeys": 1810,
        "target_sequence_hashes": 1263,
    }
    assert strict_def["non_g4_prior_component_counts"] == {
        "pdb_ids": 4473,
        "ligand_canonical_smiles": 5478,
        "ligand_inchikeys": 5758,
    }
    assert strict_def["combined_counts"] == {
        "pdb_ids": 21548,
        "ligand_canonical_smiles": 7050,
        "ligand_inchikeys": 7312,
        "full_target_sequence_rows": 4775,
        "site_target_sequence_rows": 5083,
    }
    assert strict_def["matches_frozen_ref_ligands"] is True
    assert verified_def["verified_455_component_counts"] == {
        "pdb_ids": 455,
        "ligand_canonical_smiles": 280,
        "ligand_inchikeys": 349,
        "target_sequence_hashes": 448,
    }
    assert verified_def["clean_71_component_counts"] == {
        "group_count": 71,
        "pdb_ids": 79,
        "ligand_canonical_smiles": 57,
        "ligand_inchikeys": 57,
        "target_sequence_hashes": 33,
    }
    assert verified_def["verified_union_g4_component_counts"][
        "target_sequence_hashes"
    ] == 481
    assert verified_def["verified_union_g4_component_counts"][
        "ligand_canonical_smiles"
    ] == 297
    assert verified_def["combined_counts"] == {
        "pdb_ids": 4928,
        "ligand_canonical_smiles": 5727,
        "ligand_inchikeys": 6048,
        "full_target_sequence_rows": 3590,
        "site_target_sequence_rows": 3898,
    }
    assert verified_def["contract_change_sensitivity"] is True
    assert verified_def["applied_to_stage1"] is False
    leak = b["leakage_rejection_counts_and_clean_sets"]
    assert {
        k: leak["strict_current_g4_scope"]["modes"][k][
            "post_lit_clean_count"
        ]
        for k in (
            "default_47",
            "seq_id_mode_89",
            "global_pairwise_82",
            "span_sensitivity_A_120",
            "span_sensitivity_B_118",
        )
    } == {
        "default_47": 70,
        "seq_id_mode_89": 128,
        "global_pairwise_82": 120,
        "span_sensitivity_A_120": 168,
        "span_sensitivity_B_118": 167,
    }
    assert {
        k: leak["verified_g4_scope"]["modes"][k]["post_lit_clean_count"]
        for k in (
            "default_47",
            "seq_id_mode_89",
            "global_pairwise_82",
            "span_sensitivity_A_120",
            "span_sensitivity_B_118",
        )
    } == {
        "default_47": 90,
        "seq_id_mode_89": 160,
        "global_pairwise_82": 158,
        "span_sensitivity_A_120": 186,
        "span_sensitivity_B_118": 187,
    }
    cl = b["unified_independent_clusters"]
    strict_span_expected = {
        "default_47": 17,
        "seq_id_mode_89": 47,
        "global_pairwise_82": 44,
        "span_sensitivity_A_120": 64,
        "span_sensitivity_B_118": 66,
    }
    strict_local_expected = {
        "default_47": 17,
        "seq_id_mode_89": 38,
        "global_pairwise_82": 37,
        "span_sensitivity_A_120": 50,
        "span_sensitivity_B_118": 51,
    }
    verified_span_expected = {
        "default_47": 27,
        "seq_id_mode_89": 58,
        "global_pairwise_82": 57,
        "span_sensitivity_A_120": 71,
        "span_sensitivity_B_118": 72,
    }
    verified_local_expected = {
        "default_47": 25,
        "seq_id_mode_89": 47,
        "global_pairwise_82": 49,
        "span_sensitivity_A_120": 53,
        "span_sensitivity_B_118": 54,
    }
    for key in strict_span_expected:
        assert cl["span"]["scopes"]["strict_current_g4_scope"][key][
            "clusters"
        ] == strict_span_expected[key]
        assert cl["span"]["scopes"]["strict_current_g4_scope"][key][
            "clean_candidate_count"
        ] == {
            "default_47": 70,
            "seq_id_mode_89": 128,
            "global_pairwise_82": 120,
            "span_sensitivity_A_120": 168,
            "span_sensitivity_B_118": 167,
        }[key]
        assert cl["local"]["scopes"]["strict_current_g4_scope"][key][
            "clusters"
        ] == strict_local_expected[key]
        assert cl["span"]["scopes"]["verified_g4_scope"][key][
            "clusters"
        ] == verified_span_expected[key]
        assert cl["local"]["scopes"]["verified_g4_scope"][key][
            "clusters"
        ] == verified_local_expected[key]
    union_strict_span = cl["span"]["scopes"]["strict_current_g4_scope"][
        "union_all_clean_modes"
    ]
    assert union_strict_span["clean_candidate_count"] == 173
    assert union_strict_span["clusters"] == 68
    assert union_strict_span["deficit_to_150"] == 82
    assert len(union_strict_span["clean_pdb_ids"]) == 173
    assert cl["local"]["scopes"]["strict_current_g4_scope"][
        "union_all_clean_modes"
    ]["clusters"] == 52
    assert cl["span"]["scopes"]["verified_g4_scope"][
        "union_all_clean_modes"
    ]["clusters"] == 74
    assert cl["local"]["scopes"]["verified_g4_scope"][
        "union_all_clean_modes"
    ]["clusters"] == 55
    assert cl["span"]["all_pb_pass_unfiltered"]["cluster_count"] == 286
    assert cl["local"]["all_pb_pass_unfiltered"]["cluster_count"] == 79
    for key in strict_span_expected:
        v = cl["span"]["validation_against_stage1_3_stage1_4"][key]
        assert v["matches_stage1_3_stage1_4_span_counts"] is True
    verdict = b["verdict"]
    assert verdict[
        "protocol_v1_audited_pool_and_evaluated_policies_below_150"
    ] is True
    assert verdict["verdict"] == (
        "PROTOCOL_V1_AUDITED_POOL_AND_EVALUATED_POLICIES_BELOW_150_"
        "REQUIRES_PROTOCOL_V2_OR_NEW_SOURCE"
    )
    assert verdict[
        "strict_current_g4_union_all_clean_modes_span_clusters"
    ] == 68
    assert verdict[
        "strict_current_g4_union_all_clean_modes_local_clusters"
    ] == 52
    assert verdict["strict_current_g4_union_deficits_to_150"] == {
        "span": 82,
        "local": 98,
    }
    assert verdict[
        "verified_scope_sensitivity_union_all_clean_modes_span_clusters"
    ] == 74
    assert verdict[
        "verified_scope_sensitivity_union_all_clean_modes_local_clusters"
    ] == 55
    assert verdict[
        "protocol_v2_temporal_sensitivity_reference"
    ]["novel_2024_clusters"] == 1852
    assert verdict[
        "protocol_v2_temporal_sensitivity_reference"
    ]["novel_2024_clusters_with_prefilter_passing_entries"] == 197
    assert verdict[
        "protocol_v2_temporal_sensitivity_reference"
    ]["applied_to_stage1"] is False
    assert verdict[
        "protocol_v2_temporal_sensitivity_reference"
    ]["metadata_and_sequence_only"] is True
    assert verdict["below_150_all_modes_all_scopes"] is True
    gapped = b["fresh_unified_searches"]["site_gapped_validation"]
    assert gapped["rows_checked"] == 1638
    assert gapped["qaln_taln_length_invariant_failures"] == 0
    assert gapped["threshold_0.40_classification_flips"] == 0
    lit = b["lit_cache"]
    assert lit["combined_bad_pdb_count"] == 140
    assert lit["all_pools_scanned_1565523_rows"] is True
    assert lit["all_pools_query_counts_match"] is True
    assert b["fresh_strict_vs_existing_frozen_union"]["default_47"][
        "exact_match"
    ] is True
    assert b["fresh_strict_vs_existing_frozen_union"]["span_sensitivity_B_118"][
        "exact_match"
    ] is True
    assert b["fresh_strict_vs_existing_frozen_union"]["global_pairwise_82"][
        "missing_vs_existing"
    ] == ["9O26"]


def test_p1_05_dynamic_chain_role_vs_train_mapping_separation():
    ev = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    a = ev["part_a_r35_train_purge"]
    m = a["rr7_pair_mapping"]
    audit = a["rr7_chain_role_and_train_mapping_audit"]
    assert m["rr7_total_span_pairs"] == 597
    assert m["binding_binding_pairs"] == 570
    assert m["known_non_binding_binding_pair_count"] == 12
    assert m["unknown_chain_role_pair_count"] == 15
    assert 570 + 12 + 15 == 597
    assert m["chain_role_partition_sum"] == 597
    assert m["chain_role_partition_invariant_holds"] is True
    assert m["failed_or_unclassified_structure_count"] == 17
    assert m["mapped_span_train_pdb_count"] == 525
    assert m["total_span_train_pdb_count"] == 525
    assert m["unmapped_train_seq_hash_count"] == 0
    for key in (
        "rr7_total_span_pairs",
        "unknown_chain_role_pair_count",
        "mapped_span_train_pdb_count",
        "total_span_train_pdb_count",
        "unmapped_train_seq_hash_count",
    ):
        assert m[key] == audit[key]
    assert audit["chain_role_partition_invariant_holds"] is True
    assert audit["chain_role_vs_train_mapping_separated"] is True
    assert "15 of 597" in audit["interpretation"]
    assert "0 unmapped train sequence hashes" in audit["interpretation"]
    summary = a["viability"]["summary"]
    limits = " ".join(a["limitations"])
    top_limits = " ".join(ev["limitations_and_unknowns"])
    md = EVIDENCE_MD.read_text(encoding="utf-8")
    combined = "\n".join([summary, limits, top_limits, md])
    assert "15 chain-role-unknown span pairs" in summary
    assert "17 failed/unclassified RR7 structures" in summary
    assert "525/525 span train PDBs mapped" in summary
    assert "0 unmapped train sequence hashes" in summary
    assert "separate from the chain-role observation gap" in summary
    assert "525/525 span train PDBs mapped" in limits
    assert "0 unmapped train sequence hashes" in limits
    assert "15 pair rows have unknown chain role" in limits
    assert "17 failed/unclassified structures" in limits
    assert "separate from training-data mapping" in limits
    assert "chain-role observation gap" in top_limits
    assert "525/525 span train PDBs mapped" in md
    assert "unknown-chain-role" in md
    source = MODULE_PATH.read_text(encoding="utf-8")
    for pattern in (
        r"\b14\s+(?:unknown|pair rows?|span pairs?)",
        r"resolving the 14",
        r"14 pair rows",
        r"outside train-mapped structures",
    ):
        assert re.search(pattern, source) is None
        assert re.search(pattern, combined) is None


def test_p1_06_g6_count_separation_scope_and_required_rates():
    ev = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    b = ev["part_b_g6_unified_union"]
    v = b["verdict"]
    assert v["single_policy_max_independent_span_clusters"] == 66
    assert v["single_policy_max_independent_span_clusters_policy"] == (
        "span_sensitivity_B_118"
    )
    assert v[
        "single_policy_max_independent_span_clusters_policy_label"
    ] == "Span B"
    assert v["union_all_evaluated_policies_independent_span_clusters"] == 68
    assert v["union_all_evaluated_policies_clean_candidate_count"] == 173
    assert v[
        "union_all_evaluated_policies_independent_local_clusters"
    ] == 52
    assert v["sealed_r5_locked_complex_count"] == 0
    assert v["g6_count_summary_ko"] == (
        "단일 방식 최대 독립 클러스터 66개(Span B), "
        "조사된 5개 방식 합집합 68개, 공식 Sealed-R5 봉인 0건"
    )
    top_sep = b["g6_count_separation"]
    assert top_sep["single_policy_max_independent_span_clusters"] == 66
    assert (
        top_sep["union_all_evaluated_policies_independent_span_clusters"]
        == 68
    )
    assert top_sep["sealed_r5_locked_complex_count"] == 0
    assert top_sep["summary_ko"] == v["g6_count_summary_ko"]
    assert v["verdict"] == (
        "PROTOCOL_V1_AUDITED_POOL_AND_EVALUATED_POLICIES_BELOW_150_"
        "REQUIRES_PROTOCOL_V2_OR_NEW_SOURCE"
    )
    assert v[
        "protocol_v1_audited_pool_and_evaluated_policies_below_150"
    ] is True
    assert "EXHAUSTED" not in v["verdict"]
    assert "exhaust" not in v["upper_bound_interpretation"].lower()
    assert "not a single official protocol count" in v[
        "upper_bound_interpretation"
    ]
    assert "not asserted" in v["upper_bound_interpretation"]
    scope = v["audited_pool_scope"]
    assert scope["undownloaded_366_candidate_count"] == 366
    assert scope["structurally_audited_representative_count"] == 39
    assert scope["unaudited_residual_candidate_count"] == 327
    assert scope["structural_audit_is_complete"] is False
    assert "not a proof of complete structural coverage" in scope["note"]
    ref = v["protocol_v2_temporal_sensitivity_reference"]
    assert ref["metadata_sequence_candidate_count_2024"] == 197
    assert ref["required_new_clusters_for_150"] == {
        "span_sensitivity_A_120": 86,
        "span_sensitivity_B_118": 84,
        "union_all_evaluated_policies": 82,
    }
    assert ref["required_net_pass_rate_fraction"] == {
        "span_sensitivity_A_120": "86/197",
        "span_sensitivity_B_118": "84/197",
        "union_all_evaluated_policies": "82/197",
    }
    assert ref["required_net_pass_rate_percent"] == {
        "span_sensitivity_A_120": 43.65,
        "span_sensitivity_B_118": 42.64,
        "union_all_evaluated_policies": 41.62,
    }
    assert ref["actual_150_achievement_unverified"] is True
    assert "metadata/sequence-level candidates only" in ref["note"]
    sep = b["sensitivity_2024_reference_separate_not_applied"]
    assert sep["required_net_pass_rate_percent"] == (
        ref["required_net_pass_rate_percent"]
    )
    assert sep["metadata_sequence_candidate_count_2024"] == 197
    assert sep["actual_150_achievement_unverified"] is True
    md = EVIDENCE_MD.read_text(encoding="utf-8")
    source = MODULE_PATH.read_text(encoding="utf-8")
    raw = EVIDENCE_JSON.read_text(encoding="utf-8")
    for old_claim in (
        "PROTOCOL_V1_POST_2025_AUDITED_UNIFIED_CLEAN_POOL_EXHAUSTED",
        "PROTOCOL_V1_POST_2025_AUDITED_UNIFIED_CLEAN_POOL_EXHAUSTED_BELOW_150_"
        "REQUIRES_PROTOCOL_V2_TEMPORAL_RELAXATION_OR_NEW_SOURCE",
        "mathematically exhausted",
    ):
        assert old_claim not in md
        assert old_claim not in source
        assert old_claim not in raw
    assert "EXHAUSTED" not in md
    assert "EXHAUSTED" not in source
    assert "EXHAUSTED" not in raw
    assert "단일 방식 최대 독립 클러스터 66개(Span B)" in md
    assert "조사된 5개 방식 합집합 68개" in md
    assert "공식 Sealed-R5 봉인 0건" in md
    assert "43.65" in md and "42.64" in md and "41.62" in md
    assert "metadata/sequence-level candidates only" in " ".join(
        ev["limitations_and_unknowns"]
    )
