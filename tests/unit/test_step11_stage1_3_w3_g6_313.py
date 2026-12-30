"""Step 11 Stage 1.3 G6 priority-313 separate-protocol v2 feasibility tests."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = (
    ROOT
    / "benchmarks/docking_search_v2/step11_stage1_3_g6_313_feasibility.py"
)
EVIDENCE_JSON = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_3_w3_g6_313_feasibility.json"
)
EVIDENCE_MD = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_3_w3_g6_313_feasibility.md"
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
        "step11_stage1_3_w3_g6_313_test", MODULE_PATH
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
            "betelgeuze.step11_stage1_3_w3_g6_313_feasibility/1.0.0"
        )
        assert module.STAGE == "STEP11_STAGE1_3_RESEARCH_DISCOVERY"
        assert module.BASE_COMMIT == (
            "f4b84b921b06f3055a52f00f2e69fcf03e220ed2"
        )
        assert module.PROPOSED_V2_LABEL == "PROPOSED_V2_FEASIBILITY_ONLY"
        base = module._load_base()
        assert hasattr(base, "posebusters_check_one_candidate")
        assert sys.modules.get("torch") is None
        assert "import torch" not in MODULE_PATH.read_text(encoding="utf-8")
    finally:
        if before == "__absent__":
            sys.modules.pop("torch", None)
        else:
            sys.modules["torch"] = before


def test_priority_strata_pure_invariant_and_evidence_sets():
    module = _load_module()
    bucket_by_pdb = {}
    for i in range(229):
        bucket_by_pdb[f"A{i:03d}"] = "no_other_nonpoly_within_5A"
    for i in range(84):
        bucket_by_pdb[f"B{i:03d}"] = "only_solvent_or_buffer_within_5A"
    for i in range(68):
        bucket_by_pdb[f"C{i:03d}"] = (
            "solvent_or_buffer_and_other_within_5A"
        )
    for i in range(148):
        bucket_by_pdb[f"D{i:03d}"] = "only_non_solvent_other_within_5A"
    result = module.partition_priority_strata(bucket_by_pdb)
    assert result["strata_counts"] == {
        "stratum_229_no_other_pooled": 229,
        "stratum_84_solvent_only_pooled": 84,
    }
    assert result["priority_total_count"] == 313
    assert 229 + 84 == 313
    assert result["zero_overlap_between_strata"] is True
    assert result["zero_overlap_verified"] is True
    set_229 = set(result["strata_ids"]["stratum_229_no_other_pooled"])
    set_84 = set(result["strata_ids"]["stratum_84_solvent_only_pooled"])
    assert set_229.isdisjoint(set_84)
    assert set_229 | set_84 == set(result["priority_313_pdb_ids"])
    assert len(set_229 | set_84) == 313
    assert len(result["stratum_by_pdb"]) == 313
    assert all(
        not pdb_id.startswith(("C", "D"))
        for pdb_id in result["priority_313_pdb_ids"]
    )
    if EVIDENCE_JSON.is_file():
        evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
        scope = evidence["scope_313"]
        assert scope["strata_counts"] == {
            "stratum_229_no_other_pooled": 229,
            "stratum_84_solvent_only_pooled": 84,
        }
        assert scope["priority_total_count"] == 313
        assert scope["zero_overlap_between_strata"] is True
        assert scope["zero_overlap_verified"] is True
        ev_229 = set(scope["strata_ids"]["stratum_229_no_other_pooled"])
        ev_84 = set(scope["strata_ids"]["stratum_84_solvent_only_pooled"])
        assert len(ev_229) == 229 and len(ev_84) == 84
        assert ev_229.isdisjoint(ev_84)
        assert ev_229 | ev_84 == set(scope["priority_313_pdb_ids"])
        assert len(scope["priority_313_pdb_ids"]) == 313
        assert len(scope["stratum_by_pdb"]) == 313
        assert len(ev_229 | ev_84) == len(ev_229) + len(ev_84) == 313


def _write_synthetic_per_pocket_cif(path: Path) -> None:
    import gemmi

    st = gemmi.Structure()
    st.name = "TEST"
    st.cell = gemmi.UnitCell(100, 100, 100, 90, 90, 90)
    st.spacegroup_hm = "P 1"
    st.add_model(gemmi.Model("1"))

    def atom(name: str, element: str, xyz: tuple[float, float, float]):
        atom_obj = gemmi.Atom()
        atom_obj.name = name
        atom_obj.element = gemmi.Element(element)
        atom_obj.pos = gemmi.Position(*xyz)
        return atom_obj

    def chain(name: str, residues):
        ch = gemmi.Chain(name)
        for rname, seqid, ent, atoms in residues:
            res = gemmi.Residue()
            res.name = rname
            res.seqid = gemmi.SeqId(str(seqid))
            res.entity_type = ent
            for atom_name, element, xyz in atoms:
                res.add_atom(atom(atom_name, element, xyz))
            ch.add_residue(res)
        return ch

    model = st[0]
    # Chain A copy is near SO4 (solvent/buffer contact); chain C copy is clean
    # and far away; deterministic selection must choose clean copy C despite
    # chain-name ordering A < C.
    model.add_chain(
        chain(
            "A",
            [
                ("LIG", "1", gemmi.EntityType.NonPolymer, [("C1", "C", (0, 10, 0))]),
            ],
        )
    )
    model.add_chain(
        chain(
            "B",
            [
                ("SO4", "3", gemmi.EntityType.NonPolymer, [("S", "S", (0, 12, 0))]),
            ],
        )
    )
    model.add_chain(
        chain(
            "C",
            [
                ("LIG", "1", gemmi.EntityType.NonPolymer, [("C1", "C", (50, 50, 50))]),
            ],
        )
    )
    path.write_text(st.make_mmcif_document().as_string(), encoding="utf-8")


def test_per_pocket_selects_clean_copy_while_pooled_reports_contact(tmp_path):
    module = _load_module()
    cif_path = tmp_path / "TEST.cif"
    _write_synthetic_per_pocket_cif(cif_path)
    result = module.audit_per_pocket_candidate(
        {
            "pdb_id": "TEST",
            "ccd": "LIG",
            "stratum": "stratum_84_solvent_only_pooled",
            "pooled_bucket": "only_solvent_or_buffer_within_5A",
        },
        tmp_path,
    )
    assert result["status"] == "ok"
    assert result["pooled_bucket"] == "only_solvent_or_buffer_within_5A"
    assert result["per_pocket_bucket"] == "no_other_nonpoly_within_5A"
    assert result["cleaner_than_pooled"] is True
    assert result["bucket_rank_delta_vs_pooled"] == 1
    assert result["canonical_chain"] == "C"
    assert result["canonical_seqid"] == "1"
    assert result["n_copies"] == 2
    buckets_by_chain = {
        copy_item["chain"]: copy_item["bucket"]
        for copy_item in result["copies"]
    }
    assert buckets_by_chain == {
        "A": "only_solvent_or_buffer_within_5A",
        "C": "no_other_nonpoly_within_5A",
    }
    assert result["pooled_bucket_matches_scope"] is True


def test_non_sealing_zero_run_guard_fail_closed(tmp_path):
    from tests.unit._vault_test_fixtures import (
        make_isolated_pre_sealing_vault,
        synthetic_readonly_post_sealing_vault,
    )

    module = _load_module()
    isolated_vault = make_isolated_pre_sealing_vault(tmp_path)
    assert not (isolated_vault / "locked_v1").exists()
    clean = module.verify_non_sealing_guard(
        isolated_vault,
        action_records=[module._action("raw_cache_read")],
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
            isolated_vault,
            action_records=[module._action("docking_run")],
        )
    with synthetic_readonly_post_sealing_vault(tmp_path) as (fake_vault, _):
        with pytest.raises(RuntimeError):
            module.verify_non_sealing_guard(fake_vault, action_records=[])
    assert not (isolated_vault / "locked_v1").exists()


def test_stage1_3_evidence_schema_labels_and_guards():
    assert EVIDENCE_JSON.is_file() and EVIDENCE_MD.is_file()
    assert EVIDENCE_JSON.stat().st_size < MAX_EVIDENCE_BYTES
    assert EVIDENCE_MD.stat().st_size < MAX_EVIDENCE_BYTES
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    md = EVIDENCE_MD.read_text(encoding="utf-8")
    assert evidence["schema_id"] == (
        "betelgeuze.step11_stage1_3_w3_g6_313_feasibility/1.0.0"
    )
    assert evidence["stage"] == "STEP11_STAGE1_3_RESEARCH_DISCOVERY"
    assert evidence["base_commit"] == (
        "f4b84b921b06f3055a52f00f2e69fcf03e220ed2"
    )
    assert evidence["branch"] == "w3/step11-stage1-3-g6-313"
    code_sha = evidence["worker_code_commit_sha"]
    assert (
        isinstance(code_sha, str)
        and len(code_sha) == 40
        and all(ch in "0123456789abcdef" for ch in code_sha)
        and code_sha != evidence["base_commit"]
    )
    assert evidence["label"] == "PROPOSED_V2_FEASIBILITY_ONLY"
    assert evidence["proposed_v2_feasibility_only"] is True
    assert evidence["feasibility_only"] is True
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
    assert evidence["locked_v1_exists"] is False
    for required_literal in (
        "PROPOSED_V2_FEASIBILITY_ONLY",
        "applied_to_stage1=false",
        "applied_to_stage1_evidence=false",
        "locked_v1_exists=false",
        "vault_sealed=false",
        "docking_runs_executed=0",
        "model_inferences_executed=0",
        "rmsd_evaluations_executed=0",
    ):
        assert required_literal in md
    assert evidence["raw_inputs_unchanged_during_run"] is True
    assert evidence["candidate_mmif_files_unchanged"] is True
    assert evidence["lit_input_files_unchanged"] is True
    assert (
        evidence["raw_inputs_match_stage1_1_recorded_hashes"]["all_match"]
        is True
    )
    assert evidence["raw_input_sha256_current"] == evidence[
        "raw_input_file_sha256"
    ]


def test_stage1_3_evidence_exact_scope_per_pocket_pb_leakage_counts():
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    scope = evidence["scope_313"]
    assert scope["symmetric_with_other_nonpoly_count"] == 529
    assert scope["buckets_529"] == {
        "no_other_nonpoly_within_5A": 229,
        "only_solvent_or_buffer_within_5A": 84,
        "solvent_or_buffer_and_other_within_5A": 68,
        "only_non_solvent_other_within_5A": 148,
    }
    assert scope["strata_counts"] == {
        "stratum_229_no_other_pooled": 229,
        "stratum_84_solvent_only_pooled": 84,
    }
    assert scope["priority_total_count"] == 313
    assert scope["zero_overlap_between_strata"] is True
    assert scope["zero_overlap_verified"] is True
    assert scope["missing_cif_count_529"] == 0
    assert scope["stage1_2_1_evidence_verification"]["matches_recomputed"] is True
    assert scope["excluded_bucket_counts"] == {
        "solvent_or_buffer_and_other_within_5A": 68,
        "only_non_solvent_other_within_5A": 148,
    }

    pp = evidence["per_pocket_audit"]
    assert pp["entries_checked"] == 313
    assert pp["missing_cif_count"] == 0
    assert pp["parse_error_count"] == 0
    assert pp["total_copies_audited"] == 761
    assert pp["cleaner_than_pooled_count"] == 32
    assert pp["cleaner_than_pooled_by_stratum"] == {
        "stratum_84_solvent_only_pooled": sorted(
            pp["cleaner_than_pooled_pdb_ids"]
        )
    }
    crosstab = pp["pooled_vs_per_pocket_crosstab"]
    assert crosstab["no_other_nonpoly_within_5A"][
        "no_other_nonpoly_within_5A"
    ] == 229
    assert crosstab["only_solvent_or_buffer_within_5A"][
        "no_other_nonpoly_within_5A"
    ] == 32
    assert crosstab["only_solvent_or_buffer_within_5A"][
        "only_solvent_or_buffer_within_5A"
    ] == 52
    assert sum(
        sum(row.values()) for row in crosstab.values()
    ) == 313
    assert pp["per_pocket_cleanest_bucket_counts"] == {
        "no_other_nonpoly_within_5A": 261,
        "only_solvent_or_buffer_within_5A": 52,
        "solvent_or_buffer_and_other_within_5A": 0,
        "only_non_solvent_other_within_5A": 0,
    }
    assert len(pp["canonical_copy_stats"]["canonical_assignments"]) == 313

    pb = evidence["posebusters"]
    assert pb["posebusters_version"] == "0.3.1"
    assert pb["configs"] == ["dock", "redock"]
    assert pb["crystal_protein_ligand_only"] is True
    assert pb["docking_or_inference_used"] is False
    assert pb["total_checked"] == 313
    assert pb["pass_count"] == 232
    assert pb["reject_count"] == 81
    assert pb["status_counts"] == {"pass": 232, "reject": 81}
    assert pb["reason_counts"] == {
        "pb_failed": 32,
        "rdkit_sanitize_failed": 2,
        "template_atom_mismatch": 47,
    }
    assert pb["by_stratum"]["stratum_229_no_other_pooled"][
        "status_counts"
    ] == {"pass": 169, "reject": 60}
    assert pb["by_stratum"]["stratum_84_solvent_only_pooled"][
        "status_counts"
    ] == {"pass": 63, "reject": 21}
    assert len(pb["pass_pdb_ids"]) == 232
    assert len(pb["reject_pdb_ids"]) == 81
    assert set(pb["pass_pdb_ids"]).isdisjoint(pb["reject_pdb_ids"])
    assert pb["per_check_failure_breakdown"]["combined_failed_check_counts"] == {
        "double_bond_flatness": 4,
        "internal_energy": 2,
        "minimum_distance_to_protein": 62,
        "volume_overlap_with_protein": 4,
    }

    leak = evidence["leakage_audit"]
    assert leak["n_pb_pass"] == 232
    assert leak["pb_pass_stratum_counts"] == {
        "stratum_229_no_other_pooled": 169,
        "stratum_84_solvent_only_pooled": 63,
    }
    assert leak["pdb_id_overlap_count"] == 15
    assert leak["exact_ligand_overlap_count"] == 49
    assert leak["tanimoto_ge_0.85_count"] == 49
    assert leak["site_default_rejected_count"] == 44
    assert leak["site_short_rejected_count"] == 51
    assert leak["full_chain_local_rejected_count"] == 192
    assert leak["full_chain_short_rejected_count"] == 163
    assert leak["span_full_chain_rejected_count"] == 148
    assert leak["global_pairwise_rejected_count"] == 95
    assert leak["binding_site_3d_verification_status"] == (
        "PARTIAL_3D_SITE_UNVERIFIED"
    )
    bsv = leak["binding_site_3d_verification"]
    assert bsv["true_crystal_3d_site_reference_sequences"] == 308
    assert bsv["full_chain_fallback_reference_sequences"] == 4775
    assert bsv["full_chain_fallback_verification_status"] == "UNKNOWN"
    assert bsv["certified_3d_binding_site_zero_leakage"] is False
    assert leak["g4_exclusion_coverage"]["g4_cohort_pdb_ids"] == 17075
    assert leak["g4_exclusion_coverage"][
        "g4_smiles_subset_ref_ligands_canonical_smiles"
    ] is True
    expected_post = {
        "default_47": 22,
        "seq_id_mode_89": 37,
        "global_pairwise_82": 36,
        "span_sensitivity_A_120": 43,
        "span_sensitivity_B_118": 44,
    }
    for key, expected in expected_post.items():
        mode = leak["modes"][key]
        assert mode["post_lit_clean_count"] == expected
        assert len(mode["clean_pdb_ids"]) == expected
        assert sum(mode["clean_count_by_stratum"].values()) == expected
    assert leak["modes"]["default_47"]["pre_lit_clean_count"] == 25
    assert leak["modes"]["seq_id_mode_89"]["pre_lit_clean_count"] == 44
    assert leak["modes"]["global_pairwise_82"]["pre_lit_clean_count"] == 42
    assert leak["modes"]["span_sensitivity_A_120"]["pre_lit_clean_count"] == 52
    assert leak["modes"]["span_sensitivity_B_118"]["pre_lit_clean_count"] == 53
    assert leak["baseline_intersections_with_new_pb_pass"] == {
        key: 0 for key in expected_post
    }
    assert leak["baseline_intersections_with_new_clean"] == {
        key: 0 for key in expected_post
    }
    lit = evidence["mmseqs2_and_lit_searches"]["lit_scan"]
    assert lit["summary"]["n_queries"] == 232
    assert lit["summary"]["n_lit_rows_scanned"] == 1565523
    assert lit["declared_total_rows"] == 1565523
    assert lit["row_count_matches_declared_total"] is True
    assert lit["summary"]["n_exact_overlap"] == 22
    assert lit["summary"]["n_tanimoto_ge_0.85"] == 32
    baseline = evidence["baseline_verification"]
    assert baseline["counts_match_expected"] is True
    assert {
        key: value["count"]
        for key, value in baseline["baselines"].items()
    } == {
        "default_47": 47,
        "seq_id_mode_89": 89,
        "global_pairwise_82": 82,
        "span_sensitivity_A_120": 120,
        "span_sensitivity_B_118": 118,
    }


def test_stage1_3_evidence_cluster_net_increment_and_honest_verdict():
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    clusters = evidence["cluster_net_increment"]
    assert clusters["all_cluster_regressions_match"] is True
    regression = clusters["stage1_1_existing_772_cluster_regression"]
    for rule in (
        "canonical_unified_span_ge_0.80_fident_ge_0.30",
        "local_fident_ge_0.30_unconstrained",
        "legacy_alnlen_ge_0.80_diagnostic_only",
    ):
        assert regression[rule]["matches_stage1_1_reference"] is True
    rows = {row["baseline_key"]: row for row in clusters["baseline_rows"]}
    assert set(rows) == {
        "default_47",
        "seq_id_mode_89",
        "global_pairwise_82",
        "span_sensitivity_A_120",
        "span_sensitivity_B_118",
    }
    expected = {
        "default_47": (47, 22, 15, 1, 16, 134),
        "seq_id_mode_89": (89, 37, 35, 10, 45, 105),
        "global_pairwise_82": (82, 36, 33, 9, 42, 108),
        "span_sensitivity_A_120": (120, 43, 46, 14, 60, 90),
        "span_sensitivity_B_118": (118, 44, 47, 15, 62, 88),
    }
    for key, (base_clean, rescued_clean, base_clusters, new_clusters, total, deficit) in expected.items():
        row = rows[key]
        assert row["baseline_clean_count"] == base_clean
        assert row["rescued_clean_count_after_lit"] == rescued_clean
        assert sum(row["rescued_clean_count_by_stratum"].values()) == rescued_clean
        assert row["baseline_cluster_count"] == base_clusters
        assert row["new_independent_clusters_count"] == new_clusters
        assert sum(
            row["new_independent_clusters_by_stratum_type"].values()
        ) == new_clusters
        assert row["delivered_total_clusters"] == total
        assert row["total_clusters_after_union_minus_baseline"] == new_clusters
        assert row["baseline_components_merged_by_rescued"] == 0
        assert row["cluster_target"] == 150
        assert row["cluster_deficit"] == deficit
        assert row["cluster_target_met"] is False
        assert row["verdict"] == "DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS"
        assert row["delivered_total_clean_candidates"] == (
            base_clean + rescued_clean
        )
        new_members = row["new_independent_cluster_members"]
        assert sum(item["rescued_count"] for item in new_members) == (
            row["new_clean_rescued_in_new_independent_clusters_count"]
        )
    assert clusters["all_baselines_below_150_independent_clusters"] is True
    assert clusters["any_baseline_reaches_150_independent_clusters"] is False
    assert clusters["overall_verdict"] == (
        "DOES_NOT_CLOSE_150_INDEPENDENT_CLUSTER_GAP_UNDER_ANY_BASELINE"
    )
    assert clusters["exact_cluster_deficits_by_baseline"] == {
        "default_47": 134,
        "seq_id_mode_89": 105,
        "global_pairwise_82": 108,
        "span_sensitivity_A_120": 90,
        "span_sensitivity_B_118": 88,
    }
    assert evidence["overall_verdict"] == (
        "DOES_NOT_CLOSE_150_INDEPENDENT_CLUSTER_GAP_UNDER_ANY_BASELINE"
    )
