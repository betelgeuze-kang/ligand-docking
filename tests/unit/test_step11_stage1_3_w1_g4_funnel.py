"""Step 11 Stage 1.3 W1 G4 funnel drop diagnosis & source audit unit tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_DIR = ROOT / "benchmarks" / "docking_search_v2"
sys.path.insert(0, str(SCRIPT_DIR))
import step11_stage1_3_g4_funnel_audit as m  # noqa: E402


REQUIRED_PRIMARY_REASONS = {
    "missing_uniprot_or_pdb_chain_mapping_or_missing_pdb_metadata",
    "obsolete_superseded_or_unreleased_pdb_id",
    "isoform_or_accession_parsing_failure",
    "multi_chain_heteromer_or_multi_target_mapping_ambiguity",
    "construct_mutation_chimera_sequence_mismatch",
    "sequence_identity_or_coverage_threshold_rejection",
    "unrelated_or_no_homology_sequence",
    "other_or_unclassified",
}


def test_zero_torch_import_of_stage_1_3_script():
    probe = (
        "import sys; sys.modules['torch'] = None; "
        f"sys.path.insert(0, r'{SCRIPT_DIR}'); "
        "import step11_stage1_3_g4_funnel_audit as m; "
        "assert m.SCHEMA_ID == 'betelgeuze.step11_stage1_3_w1_g4_funnel_audit/1.0.0'; "
        "assert m.STAGE == 'STEP11_STAGE1_3_RESEARCH_DISCOVERY'; "
        "assert all(v is False for v in m.CLAIM_FLAGS.values()); "
        "assert 'torch' not in sys.modules or sys.modules['torch'] is None; "
        "print('zero_torch_stage13_ok')"
    )
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "zero_torch_stage13_ok"


def _feature(**overrides):
    base = {
        "missing_metadata_or_chain_mapping": False,
        "obsolete_superseded_unreleased": False,
        "isoform_accession_parsing_failure": False,
        "multi_target_record": False,
        "heteromer_ambiguous_entity_ge_0_90": False,
        "max_valid_fident": None,
    }
    base.update(overrides)
    return base


def test_primary_drop_reason_classifier_mutually_exclusive_and_priority():
    assert (
        m.classify_primary_drop_reason(_feature())
        == "unrelated_or_no_homology_sequence"
    )
    assert (
        m.classify_primary_drop_reason(_feature(max_valid_fident=0.29))
        == "unrelated_or_no_homology_sequence"
    )
    assert (
        m.classify_primary_drop_reason(_feature(max_valid_fident=0.30))
        == "sequence_identity_or_coverage_threshold_rejection"
    )
    assert (
        m.classify_primary_drop_reason(_feature(max_valid_fident=0.70))
        == "sequence_identity_or_coverage_threshold_rejection"
    )
    assert (
        m.classify_primary_drop_reason(_feature(max_valid_fident=0.8999))
        == "sequence_identity_or_coverage_threshold_rejection"
    )
    assert (
        m.classify_primary_drop_reason(_feature(max_valid_fident=0.90))
        == "construct_mutation_chimera_sequence_mismatch"
    )
    assert (
        m.classify_primary_drop_reason(_feature(max_valid_fident=0.99))
        == "construct_mutation_chimera_sequence_mismatch"
    )
    assert (
        m.classify_primary_drop_reason(_feature(multi_target_record=True))
        == "multi_chain_heteromer_or_multi_target_mapping_ambiguity"
    )
    assert (
        m.classify_primary_drop_reason(
            _feature(heteromer_ambiguous_entity_ge_0_90=True)
        )
        == "multi_chain_heteromer_or_multi_target_mapping_ambiguity"
    )
    assert (
        m.classify_primary_drop_reason(
            _feature(isoform_accession_parsing_failure=True)
        )
        == "isoform_or_accession_parsing_failure"
    )
    assert (
        m.classify_primary_drop_reason(
            _feature(obsolete_superseded_unreleased=True)
        )
        == "obsolete_superseded_or_unreleased_pdb_id"
    )
    assert (
        m.classify_primary_drop_reason(
            _feature(missing_metadata_or_chain_mapping=True)
        )
        == "missing_uniprot_or_pdb_chain_mapping_or_missing_pdb_metadata"
    )
    # Priority ordering: higher-priority structural reasons win over alignment.
    assert (
        m.classify_primary_drop_reason(
            _feature(
                missing_metadata_or_chain_mapping=True,
                obsolete_superseded_unreleased=True,
                isoform_accession_parsing_failure=True,
                multi_target_record=True,
                max_valid_fident=0.99,
            )
        )
        == "missing_uniprot_or_pdb_chain_mapping_or_missing_pdb_metadata"
    )
    assert (
        m.classify_primary_drop_reason(
            _feature(multi_target_record=True, max_valid_fident=0.99)
        )
        == "multi_chain_heteromer_or_multi_target_mapping_ambiguity"
    )
    assert (
        m.classify_primary_drop_reason(_feature(max_valid_fident="invalid"))
        == "other_or_unclassified"
    )
    assert (
        m.classify_primary_drop_reason(_feature(max_valid_fident=True))
        == "other_or_unclassified"
    )
    assert (
        m.classify_primary_drop_reason(_feature(max_valid_fident=float("nan")))
        == "other_or_unclassified"
    )


def test_primary_reason_summary_and_partition_invariants():
    reasons = list(m.PRIMARY_REASON_ORDER)
    summary = m.summarize_primary_reasons(reasons)
    assert summary["dropped_total"] == 8
    assert summary["primary_reason_count_sum"] == 8
    assert [r["reason"] for r in summary["primary_reasons"]] == list(
        m.PRIMARY_REASON_ORDER
    )
    assert all(r["count"] == 1 for r in summary["primary_reasons"])
    assert abs(sum(r["percentage_of_dropped"] for r in summary["primary_reasons"]) - 100.0) < 1e-6
    with pytest.raises(ValueError):
        m.summarize_primary_reasons(["not_a_reason"])
    ok = m.assert_funnel_partition(
        candidate_endpoint_records=12,
        ligand_matched=10,
        retained_verified=3,
        dropped=7,
        primary_reason_counts=[1, 1, 0, 1, 2, 1, 1, 0],
    )
    assert ok["all_checks_pass"] is True
    assert ok["retained_plus_dropped_equals_ligand_matched"] is True
    assert ok["primary_reason_sum_equals_dropped"] is True
    with pytest.raises(ValueError):
        m.assert_funnel_partition(
            candidate_endpoint_records=12,
            ligand_matched=10,
            retained_verified=3,
            dropped=7,
            primary_reason_counts=[1, 1, 0, 1, 2, 1, 0, 0],
        )
    with pytest.raises(ValueError):
        m.assert_funnel_partition(
            candidate_endpoint_records=12,
            ligand_matched=10,
            retained_verified=4,
            dropped=7,
            primary_reason_counts=[1, 1, 0, 1, 2, 1, 1, 0],
        )
    with pytest.raises(ValueError):
        m.assert_funnel_partition(
            candidate_endpoint_records=12,
            ligand_matched=10,
            retained_verified=3,
            dropped=7,
            primary_reason_counts=[1, 1, 0],
        )


def _evidence_paths():
    return (
        ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_3_w1_g4_funnel_audit.json",
        ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_3_w1_g4_funnel_audit.md",
    )


def test_funnel_evidence_schema_claim_flags_and_accounting():
    ev_path, md_path = _evidence_paths()
    if not ev_path.is_file():
        pytest.skip("Stage 1.3 evidence JSON not generated yet")
    ev = json.loads(ev_path.read_text(encoding="utf-8"))
    assert ev["schema_id"] == "betelgeuze.step11_stage1_3_w1_g4_funnel_audit/1.0.0"
    assert ev["stage"] == "STEP11_STAGE1_3_RESEARCH_DISCOVERY"
    assert ev["base_commit"] == "f4b84b921b06f3055a52f00f2e69fcf03e220ed2"
    assert ev["branch"] == "w1/step11-stage1-3-g4-drop"
    assert len(ev["worker_commit_sha"]) == 40
    assert ev["claim_flags"] == {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    z = ev["zero_actions_and_prohibitions"]
    assert z["gpu_jobs"] == 0
    assert z["torch_imported_in_process"] is False
    assert z["network_calls_or_downloads"] == 0
    assert z["model_training_runs"] == 0
    assert z["sealed_r5_docking_runs"] == 0
    assert z["sealed_r5_scoring_runs"] == 0
    assert z["sealed_r5_rmsd_evaluations"] == 0
    assert z["vault_sealing_runs"] == 0
    assert z["new_license_restricted_ingestion"] == 0
    assert z["existing_files_modified"] == 0

    fa = ev["funnel_accounting"]
    eq = fa["equation"]
    assert eq["candidate_endpoint_records"] == 2627
    assert eq["records_without_ligand_match"] == 11
    assert eq["ligand_matched_records"] == 2616
    assert eq["retained_verified_records"] == 577
    assert eq["dropped_records"] == 2039
    assert eq["dropped_plus_retained_equals_ligand_matched"] is True
    assert 577 + 2039 == 2616
    assert fa["partition_invariants"]["all_checks_pass"] is True
    assert fa["partition_invariants"]["primary_reason_sum_equals_dropped"] is True
    primary_reasons = {r["reason"]: r for r in fa["primary_reasons_ordered"]}
    assert set(primary_reasons) == REQUIRED_PRIMARY_REASONS
    counts = {k: v["count"] for k, v in primary_reasons.items()}
    assert counts == {
        "missing_uniprot_or_pdb_chain_mapping_or_missing_pdb_metadata": 0,
        "obsolete_superseded_or_unreleased_pdb_id": 0,
        "isoform_or_accession_parsing_failure": 0,
        "multi_chain_heteromer_or_multi_target_mapping_ambiguity": 18,
        "construct_mutation_chimera_sequence_mismatch": 392,
        "sequence_identity_or_coverage_threshold_rejection": 877,
        "unrelated_or_no_homology_sequence": 752,
        "other_or_unclassified": 0,
    }
    assert sum(counts.values()) == 2039 == fa["primary_reason_count_sum"]
    assert all(
        r["count"] >= 0 and 0.0 <= r["percentage_of_dropped"] <= 100.0
        for r in fa["primary_reasons_ordered"]
    )
    assert abs(
        sum(r["percentage_of_dropped"] for r in fa["primary_reasons_ordered"])
        - 100.0
    ) < 1e-3
    assert all(
        count >= 0 for count in fa["secondary_reason_counts_nonexclusive"].values()
    )

    false_audit = ev["false_rejection_audit"]
    thr = false_audit["threshold_counts_over_all_2039_dropped"]
    assert thr["max_valid_fident_ge_0.99"] == 329
    assert thr["max_valid_fident_ge_0.95"] == 370
    assert thr["max_valid_fident_ge_0.90"] == 406
    assert thr["max_valid_fident_ge_0.70"] == 506
    assert thr["max_valid_fident_ge_0.30"] == 1286
    assert false_audit["no_valid_alignment_hit_at_floor"] == 641
    assert false_audit["aligned_below_0.30"] == 112
    assert false_audit["any_full_chain_span_hit_ge_0.30_cov_0.80"] == 830
    exact_block = false_audit["exact_rule_retained_vs_dropped"]
    assert exact_block["retained_verified_records"] == 577
    assert (
        exact_block["retained_verified_records_with_any_exact_sequence_match"]
        + exact_block["retained_verified_records_containment_only_no_exact_match"]
        == 577
    )
    assert exact_block["dropped_records_with_exact_or_containment_match"] == 0
    assert exact_block["dropped_records_short_chain_only_pdb_occurrence"] == 81
    assert (
        false_audit["plausible_false_rejection_candidates"][
            "fident_ge_0.90_count"
        ]
        == 406
    )
    assert false_audit["high_identity_ge0.90_with_any_full_chain_span_hit"] == 293
    assert (
        false_audit["high_identity_ge0.90_without_full_chain_span_hit_partial_or_construct"]
        == 113
    )

    rc = ev["recovery_dry_run"]
    assert rc["exact_current_rule_only"]["recoverable_dropped_records"] == 0
    assert rc["exact_current_rule_only"]["projected_clean_group_count"] == 71
    assert rc["exact_current_rule_only"]["projected_tier_a_independent_eval_counts"] == {
        "Kd": 1,
        "Ki": 4,
    }
    primary = rc["simulated_construct_isoform_recovery_primary"]
    assert primary["sequence_eligible_records_total"] == 286
    assert primary["sequence_eligible_records_tier_a"] == 112
    assert primary["local_cached_cif_3d_confirmed_records_total"] == 68
    assert primary["local_cached_cif_3d_confirmed_records_tier_a"] == 25
    assert primary["new_tier_a_groups"] == 25
    assert primary["new_tier_a_groups_clean_under_strict_current_rules"] == 0
    assert primary["recoverable_non_leaking_new_groups"] == 0
    meta_ub = rc["metadata_only_upper_bound_sensitivity"]
    assert meta_ub["recovered_records_total"] == 286
    assert meta_ub["recovered_records_tier_a"] == 112
    assert meta_ub["new_tier_a_groups"] == 98
    assert meta_ub["clean_new_tier_a_groups_under_strict_leakage_rules"] == 0
    assert (
        meta_ub[
            "sensitivity_clean_groups_ignoring_missing_contact_set_and_new_lit_unknown_not_allowed"
        ]
        == 37
    )
    assert meta_ub["max_total_tier_a_clean_groups_existing_plus_sensitivity"] == {
        "Kd": 5,
        "Ki": 70,
    }
    splits = rc["projected_unified_splits_and_governance"]
    assert splits["governance_verifier_pass"] is True
    assert splits["governance_verifier_violations_count"] == 0
    assert splits["governance_verifier_unique_group_count"] == 71
    assert splits["governance_verifier_unique_counts_by_split"] == {
        "train": 42,
        "dev": 12,
        "calibration": 5,
        "independent_eval": 12,
    }
    assert splits["projected_tier_a_independent_eval_counts"] == {"Kd": 1, "Ki": 4}
    assert splits["assignment_matches_stage1_1_v2"] is True
    assert len(splits["governance_verifier_records_split_digest_sha256"]) == 64
    assert len(splits["governance_verifier_records_content_digest_sha256"]) == 64
    gate = rc["gate_evaluation"]["gate_result"]
    assert gate["G4_TIER_A_STRICT"] == "BLOCKED"
    assert gate["G4_TIER_A_STRICT_PASS"] is False
    assert gate["failed_checks"] == [
        "binding_site_coverage_not_verified_3d_complete",
        "tier_a_eval_min_n_not_met",
    ]
    assert "PARTIAL_3D_SITE_UNVERIFIED" == gate["binding_site_coverage_status"]
    assert rc["honest_conclusion"][
        "realistically_reachable_N_ge_200_eval_from_current_Articles_cache_under_stage1_2_2_rules"
    ] is False

    matrix = ev["commercial_source_expansion_assessment"]
    assert matrix["zero_spin"] is True
    assert matrix["no_network_no_new_downloads"] is True
    assert matrix["no_license_restricted_ingestion"] is True
    source_names = {row["source"] for row in matrix["decision_matrix"]}
    for required in (
        "BindingDB_Articles_202612_local_snapshot_baseline",
        "BindingDB_full_CC_BY_4_0_direct_curated_catalog_beyond_local_Articles_subset",
        "ChEMBL",
        "BioLiP2",
        "BindingMOAD",
        "PLINDER",
        "PDBbind",
    ):
        assert required in source_names
    for row in matrix["decision_matrix"]:
        for field in (
            "source",
            "license",
            "license_documentation_basis",
            "commercial_usable_under_current_policy",
            "three_d_complex_availability",
            "experimental_kd_ki_availability",
            "expected_tier_a_strict_yield_after_prior_leakage_removal",
            "ingestion_status",
            "recommendation",
        ):
            assert field in row, (row["source"], field)
        if row["source"].endswith("baseline"):
            assert "ALREADY_INGESTED" in row["ingestion_status"]
        else:
            assert row["ingestion_status"] == "NOT_INGESTED"
    assert len(matrix["concrete_recommendations"]) >= 4
    assert ev["limitations_and_unknowns"]

    assert ev_path.stat().st_size < 2_000_000
    assert md_path.is_file() and md_path.stat().st_size < 2_000_000
    md = md_path.read_text(encoding="utf-8")
    assert "2,616" in md and "577" in md and "2,039" in md
    assert "PARTIAL_3D_SITE_UNVERIFIED" in md
    assert "Commercial-permissive source expansion assessment" in md
    # Expanded per-record work files: verify hash references when present.
    work = ev["input_provenance"]["work_artifacts"]
    for key, expected_count in (
        ("expanded_drop_dissection", 2039),
        ("expanded_recovery_simulation", 2039),
    ):
        info = work[key]
        if info.get("exists") and Path(info["path"]).is_file():
            assert info["sha256"] == m.sha256_file(Path(info["path"]))
            payload = json.loads(Path(info["path"]).read_text(encoding="utf-8"))
            assert len(payload["records"]) == expected_count
            assert payload["claim_flags"] == ev["claim_flags"]
            assert info["bytes"] == Path(info["path"]).stat().st_size
