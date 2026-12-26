"""Step 11 Stage 1 w1 G4 qualification pipeline unit tests (pure/zero-Torch)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks" / "docking_search_v2"))
import step11_g4_bindingdb_pipeline as p  # noqa: E402


def test_license_filter_accepts_only_direct_bindingdb_ccby():
    assert p.canonical_license_source("Curated from the literature by BindingDB") == "BindingDB"
    assert p.canonical_license_source("BindingDB") == "BindingDB"
    rejected = [
        "ChEMBL",
        "PubChem",
        "PDSP",
        "BioLiP",
        "BioLiP2",
        "HiQBind",
        "PDBbind",
        "Taylor Research Group, UCSD",
        "",
        "   ",
        None,
        "Unknown source",
    ]
    for raw in rejected:
        assert p.canonical_license_source(raw) is None, raw
        reason = p.license_reject_reason(raw)
        assert "rejected" in reason or "blank" in reason
    assert "ChEMBL" in p.license_reject_reason("ChEMBL")
    assert "Taylor" in p.license_reject_reason("Taylor Research Group, UCSD")


def test_kd_ki_strict_separation_no_pooling_or_ic50():
    assert p.parse_affinity_nm(" 8.7") == {
        "status": "numeric",
        "value_nm": 8.7,
        "operator": None,
    }
    for raw, status in (
        ("<5", "censored"),
        (">100", "censored"),
        ("~7", "censored"),
        ("0", "nonpositive"),
        ("-3", "nonpositive"),
        ("nan", "nonfinite"),
        ("inf", "nonfinite"),
        ("", "missing"),
        (None, "missing"),
        ("abc", "unparseable"),
    ):
        assert p.parse_affinity_nm(raw)["status"] == status, raw
    recs = [
        {
            "record_id": "kd1",
            "target_seq_sha256": "tseq",
            "ligand_inchikey": "LIG",
            "assay_type": "Kd",
            "value_nm": 10.0,
        },
        {
            "record_id": "ki1",
            "target_seq_sha256": "tseq",
            "ligand_inchikey": "LIG",
            "assay_type": "Ki",
            "value_nm": 20.0,
        },
    ]
    dd = p.dedup_affinity_groups(recs)
    assert dd["kept_groups"] == 2
    assert {g["assay_type"] for g in dd["groups"]} == {"Kd", "Ki"}
    with pytest.raises(ValueError, match="Kd or Ki"):
        p.dedup_affinity_groups([{**recs[0], "assay_type": "IC50"}])
    with pytest.raises(ValueError):
        p.dedup_affinity_groups([{**recs[0], "assay_type": "unknown"}])


def test_censored_duplicate_filter_and_median_conflict_drop():
    def r(rid, nm):
        return {
            "record_id": rid,
            "target_seq_sha256": "tseq",
            "ligand_inchikey": "LIG",
            "assay_type": "Ki",
            "value_nm": nm,
        }
    dd = p.dedup_affinity_groups([r("a", 10.0), r("b", 11.0)])
    assert dd["duplicate_groups"] == 1
    assert dd["kept_groups"] == 1
    assert dd["conflict_groups"] == 0
    assert dd["duplicate_extra_records_collapsed"] == 1
    g = dd["groups"][0]
    # median is taken on log10(nM) and converted back to nM (geometric median)
    assert g["median_nM"] == pytest.approx((10.0 * 11.0) ** 0.5, rel=1e-12)
    assert g["n_records"] == 2
    dd2 = p.dedup_affinity_groups([r("c", 1.0), r("d", 1000.0)])
    assert dd2["kept_groups"] == 0
    assert dd2["conflict_groups"] == 1
    assert dd2["conflict_records"] == 2
    assert dd2["groups"] == []
    # log10 std threshold boundary: 2-fold values <=0.5 std
    dd3 = p.dedup_affinity_groups([r("e", 10.0), r("f", 12.0)])
    assert dd3["kept_groups"] == 1


def test_temperature_ph_and_tier_a_b_separation():
    assert p.parse_ph("7.4000")["valid_tier_a"] is True
    assert p.parse_ph("5.0")["valid_tier_a"] is True
    assert p.parse_ph("9.0")["valid_tier_a"] is True
    assert p.parse_ph("4.99")["valid_tier_a"] is False
    assert p.parse_ph("9.01")["valid_tier_a"] is False
    assert p.parse_ph("")["status"] == "missing"
    assert p.parse_temperature_c("22.00 C") == {
        "status": "present",
        "value_c": 22.0,
        "valid_tier_a": True,
    }
    assert p.parse_temperature_c(" 4.00 C")["valid_tier_a"] is True
    assert p.parse_temperature_c("45.00 C")["valid_tier_a"] is True
    assert p.parse_temperature_c("0.00 C")["valid_tier_a"] is False
    assert p.parse_temperature_c("46.00 C")["valid_tier_a"] is False
    assert p.parse_temperature_c("1390.75 C")["valid_tier_a"] is False
    assert p.parse_temperature_c("")["status"] == "missing"
    ph_ok = p.parse_ph("7.4")
    t_ok = p.parse_temperature_c("25.00 C")
    assert p.assign_tier(ph_ok, t_ok) == "Tier-A_Strict"
    for ph, temp in (
        (p.parse_ph(""), t_ok),
        (ph_ok, p.parse_temperature_c("")),
        (p.parse_ph("4.0"), t_ok),
        (ph_ok, p.parse_temperature_c("50.00 C")),
        (p.parse_ph(""), p.parse_temperature_c("")),
    ):
        assert p.assign_tier(ph, temp) == "Tier-B_Relaxed-Conditions"


def test_pdb_id_multi_parse_and_fail_closed_malformed():
    res = p.parse_pdb_id_cell("1abc, 2DEF;1abc 3ghi")
    assert res["status"] == "ok"
    assert res["pdb_ids"] == ["1abc", "2def", "3ghi"]
    assert res["duplicate_within_cell"] == 1
    assert p.parse_pdb_id_cell("")["status"] == "empty"
    for raw in ("bad", "1abc,bad2", "123", "1abc,12"):
        r = p.parse_pdb_id_cell(raw)
        assert r["status"] == "malformed"
        assert r["invalid_tokens"]
    with pytest.raises(ValueError):
        p.normalize_pdb_id("bad!")


def test_mmseqs_component_indivisibility_and_deterministic_splits():
    comps = p.connected_components(
        ["s1", "s2", "s3", "s4", "s5", "s6"],
        [("s1", "s2"), ("s2", "s3"), ("s5", "s6")],
    )
    assert comps == [["s1", "s2", "s3"], ["s4"], ["s5", "s6"]]
    items = [f"g{i}" for i in range(10)]
    item_to_comp = {f"g{i}": f"c{i // 2}" for i in range(10)}
    res1 = p.assign_splits_by_components(
        components=[f"c{i}" for i in range(5)],
        item_to_component=item_to_comp,
        items=items,
    )
    res2 = p.assign_splits_by_components(
        components=[f"c{i}" for i in range(5)],
        item_to_component=item_to_comp,
        items=items,
    )
    assert res1["items_by_split"] == res2["items_by_split"]
    assert res1["component_indivisible"] is True
    for cid in {item_to_comp[i] for i in items}:
        members = [i for i in items if item_to_comp[i] == cid]
        splits = {
            sp for sp, ids in res1["items_by_split"].items() if set(members) & set(ids)
        }
        assert len(splits) == 1
    assert sum(res1["actual_counts"].values()) == len(items)
    assert set(res1["items_by_split"]) == {
        "train",
        "dev",
        "calibration",
        "independent_eval",
    }


def test_surrogate_e_v040_qualification_ban():
    p.assert_no_surrogate_qualification(uses_surrogate=False, label="experimental Kd/Ki")
    with pytest.raises(ValueError, match="PROHIBITED surrogate"):
        p.assert_no_surrogate_qualification(uses_surrogate=True, label="-e_v040")


def test_compact_manifest_fail_closed_on_raw_blobs():
    good = {"splits": [{"group_id": "g1", "split": "train"}], "counts": {"n": 1}}
    p.assert_compact_manifest_no_raw(good)
    for bad in (
        {"raw_sequences": ["SEQ"]},
        {"splits": [{"sequence": "ACDE"}]},
        {"note": "X" * 600},
        {"pdb_text": "ATOM..."},
    ):
        with pytest.raises(ValueError):
            p.assert_compact_manifest_no_raw(bad)


def test_zero_torch_runtime_import_with_torch_blocked():
    probe = (
        "import sys; sys.modules['torch'] = None; "
        "sys.path.insert(0, r'"
        + str(ROOT / "benchmarks" / "docking_search_v2")
        + "'); "
        "import step11_g4_bindingdb_pipeline as p; "
        "assert p.canonical_license_source('BindingDB') == 'BindingDB'; "
        "print('zero_torch_ok')"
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
    assert proc.stdout.strip() == "zero_torch_ok"


def test_committed_evidence_and_manifest_schema_when_present():
    ev_path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_w1_g4_qualification.json"
    man_path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_w1_g4_splits_manifest.json"
    if not (ev_path.is_file() and man_path.is_file()):
        return
    ev = json.loads(ev_path.read_text(encoding="utf-8"))
    man = json.loads(man_path.read_text(encoding="utf-8"))
    assert ev["schema_id"] == p.SCHEMA_ID
    assert ev["stage"] == "STAGE_1_ONLY"
    assert ev["claim_flags"] == p.ALL_CLAIM_FLAGS
    assert ev["base_sha"] == p.BASE_SHA
    assert len(ev["worker_sha"]) == 40
    z = ev["prohibitions_and_zero_actions"]
    assert z["sealed_r5_docking_runs"] == 0
    assert z["sealed_r5_model_inference_runs"] == 0
    assert z["sealed_r5_rmsd_evaluations"] == 0
    assert z["gpu_jobs"] == 0
    assert z["surrogate_e_v040_g4_fallback_used"] is False
    assert z["torch_imported_in_process"] is False
    assert z["git_proof"]["protected_paths_changed_base_to_worker"] == []
    for hv in z["git_proof"]["rescorer_hashes"].values():
        assert hv["unchanged"] is True
    assert ev["g4_verdict"]["G4_TIER_A_STRICT"] == "BLOCKED"
    assert ev["g4_verdict"]["G4_TIER_A_STRICT_PASS"] is False
    assert ev["g4_verdict"]["G4_TIER_B_RELAXED"]["promoted_to_G4_PASS"] is False
    assert ev["leakage_audit"]["real_mmseqs2_executed"] is True
    assert ev["leakage_audit"]["rr7_existing_cohorts_cross_audit"]["hits_ge_0_30_full_chain_cov80_count"] >= 0
    assert ev["leakage_audit"]["lit_pcba_ligand_scan"]["ligands_scanned"] == 1565523
    assert ev["leakage_audit"]["lit_pcba_ligand_scan"]["all_rows_accounted"] is True
    assert ev["funnel"]["ordered_count_funnel"]["after_dedup_kept_groups"] == 328
    assert ev["funnel"]["ordered_count_funnel"]["after_leakage_clean_groups"] == 71
    assert man["schema_id"] == p.MANIFEST_SCHEMA
    assert man["claim_flags"] == p.ALL_CLAIM_FLAGS
    assert len(man["splits"]) == 71
    by_pool = {}
    for item in man["splits"]:
        by_pool.setdefault((item["tier"], item["assay_type"], item["component_id"]), set()).add(
            item["split"]
        )
    assert all(len(v) == 1 for v in by_pool.values())
    p.assert_compact_manifest_no_raw(man)
    # Evidence and manifest must not be giant raw-data carriers
    assert ev_path.stat().st_size < 2_000_000
    assert man_path.stat().st_size < 2_000_000


# ---------------------------------------------------------------------------
# Step 11 Stage 1.1 remediation tests (P0-01 v2 splits, P0-02 dynamic gate,
# P0-03 RR7 re-aggregation, evidence schema/claim flags)
# ---------------------------------------------------------------------------


def test_core_module_level_reexports_identity():
    import step11_sequence_alignment_core as core

    for symbol in (
        "parse_mmseqs_file",
        "parse_mmseqs_rows",
        "aligned_span",
        "span_coverage",
        "is_full_chain_hit",
        "is_local_hit",
        "build_connected_components",
        "build_multimodal_components",
    ):
        assert getattr(p, symbol) is getattr(core, symbol), symbol


def _load_stage1_1_manifest():
    path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_unified_splits_v2.json"
    if not path.is_file():
        pytest.skip("Stage 1.1 unified v2 manifest not generated yet")
    return path, json.loads(path.read_text(encoding="utf-8"))


def test_unified_splits_v2_manifest_and_independent_audit():
    path, manifest = _load_stage1_1_manifest()
    assert manifest["schema_id"] == p.UNIFIED_SPLITS_V2_SCHEMA
    assert manifest["stage"] == p.STAGE1_1_STAGE
    assert manifest["base_sha"] == p.STAGE1_1_BASE_SHA
    assert manifest["day0_commit"] == p.DAY0_COMMIT_SHA
    assert len(manifest["worker_sha"]) == 40
    assert manifest["worker_sha"] == manifest["worker_commit_sha"]
    assert manifest["claim_flags"] == p.ALL_CLAIM_FLAGS
    assert manifest["binding_site_3d_coverage_status"] == "PARTIAL_3D_SITE_UNVERIFIED"
    p.assert_compact_manifest_no_raw(manifest)
    assert path.stat().st_size < 2_000_000
    records = manifest["splits"]
    assert len(records) == 71
    required_fields = {
        "group_id",
        "split",
        "tier",
        "assay_type",
        "component_id",
        "target_seq_sha256",
        "target_sequence_hashes",
        "ligand_inchikey",
        "ligand_canonical_smiles",
        "median_nM",
        "median_log10_nM",
        "verified_pdb_ids",
    }
    assert all(required_fields.issubset(r) for r in records)
    group_ids = [r["group_id"] for r in records]
    assert len(group_ids) == len(set(group_ids)) == 71
    assert all(r["split"] in p.SPLIT_NAMES for r in records)
    # Whole unified components are indivisible and appear in exactly one split.
    comp_splits = {}
    for r in records:
        comp_splits.setdefault(r["component_id"], set()).add(r["split"])
    assert all(len(v) == 1 for v in comp_splits.values())
    # Top-level audit_edges has exactly the five frozen typed modalities.
    assert set(manifest["audit_edges"]) == set(p.TYPED_EDGE_TYPES)
    gid_set = set(group_ids)
    for edge in manifest["audit_edges"]["sequence_full_chain"]:
        assert edge["source"] in gid_set and edge["target"] in gid_set
        assert edge.get("edge_reason")
    for edge in manifest["audit_edges"]["binding_site"]:
        assert edge["source"] in gid_set and edge["target"] in gid_set
        assert float(edge["max_contact_identity"]) >= p.BINDING_SITE_MIN_IDENTITY
    for edge in manifest["audit_edges"]["ligand_exact_inchikey"]:
        assert edge["source"] in gid_set and edge["target"] in gid_set
        assert edge["ligand_inchikey"]
    for edge in manifest["audit_edges"]["ligand_exact_smiles"]:
        assert edge["source"] in gid_set and edge["target"] in gid_set
        assert edge["ligand_canonical_smiles"]
    for edge in manifest["audit_edges"]["ligand_ecfp4_tanimoto"]:
        assert edge["source"] in gid_set and edge["target"] in gid_set
        assert float(edge["tanimoto"]) >= p.MORGAN_TANIMOTO_MIN
    # Independent audit via canonical governance module (direct **kwargs splat, P0-04).
    gov_inputs = p.build_unified_split_governance_inputs_v2(manifest)
    assert len(gov_inputs["records"]) == 71
    assert set(gov_inputs) == {
        "records",
        "sequence_edges",
        "site_edges",
        "ligand_tanimoto_edges",
        "min_tanimoto",
    }
    audit = p.audit_unified_splits_v2(
        gov_inputs["records"],
        {
            "sequence_full_chain": gov_inputs["sequence_edges"],
            "binding_site": gov_inputs["site_edges"],
            "ligand_ecfp4_tanimoto": gov_inputs["ligand_tanimoto_edges"],
        },
        min_tanimoto=gov_inputs["min_tanimoto"],
    )
    assert audit["pass"] is True
    assert audit["violations"] == []
    cbt = audit["counts_by_type"]
    assert cbt["records_checked"] == 71
    assert cbt["splits_present"] == 4
    assert cbt["split_pairs_checked"] == 6
    for key in (
        "pdb_id_overlap",
        "ligand_exact_inchikey_overlap",
        "ligand_exact_canonical_smiles_overlap",
        "ligand_ecfp4_tanimoto_overlap",
        "sequence_component_overlap",
        "binding_site_overlap",
        "group_id_split_conflict",
        "duplicate_group_id",
        "empty_records_prohibited",
        "expected_group_id_mismatch",
        "record_schema_violation",
        "unresolved_edge_violation",
        "violations_total",
    ):
        assert cbt[key] == 0, key
    assert manifest["unified_split_audit"]["pass"] is True
    assert manifest["unified_split_audit"]["violations"] == []
    # 3UFU/4CX3 and 3UFV/4CX4 groups must share one split (and component).
    by_gid = {r["group_id"]: r for r in records}
    for ik, gids in (
        (
            "CSFKTRORRCGDRY-XLIONFOSSA-N",
            ["G4GROUP:035a9aceee864c4a03f0", "G4GROUP:0549d78a8b7636459d07"],
        ),
        (
            "ZWYPXJQSZOXLSP-NQIIRXRSSA-N",
            ["G4GROUP:1affa0b250490b03cf1d", "G4GROUP:cd5646237c27830ba29c"],
        ),
        (
            "YNZFFALZMRAPHQ-SYYKKAFVSA-N",
            [
                "G4GROUP:ddb0ce878114bbb5fb7a",
                "G4GROUP:9e6c00c9512208340044",
                "G4GROUP:51fa9defa0c855f66c69",
            ],
        ),
    ):
        assert all(g in by_gid for g in gids)
        assert all(by_gid[g]["ligand_inchikey"] == ik for g in gids)
        assert len({by_gid[g]["split"] for g in gids}) == 1
        assert len({by_gid[g]["component_id"] for g in gids}) == 1
    proof_3ufu = manifest["proof_pairs"]["3UFU_4CX3_CSFKTRORRCGDRY-XLIONFOSSA-N"]
    proof_3ufv = manifest["proof_pairs"]["3UFV_4CX4_ZWYPXJQSZOXLSP-NQIIRXRSSA-N"]
    assert proof_3ufu["same_split"] is True and proof_3ufu["same_unified_component"] is True
    assert proof_3ufv["same_split"] is True and proof_3ufv["same_unified_component"] is True
    # Old Stage 1 manifest untouched.
    old_manifest = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_w1_g4_splits_manifest.json"
    assert p.sha256_file(old_manifest) == p.STAGE1_SPLITS_MANIFEST_SHA256
    old_obj = json.loads(old_manifest.read_text(encoding="utf-8"))
    assert old_obj["schema_id"] == p.MANIFEST_SCHEMA
    assert len(old_obj["splits"]) == 71
    old_stage_sha = manifest["provenance"]["old_clean_self_components_stage"]["output_sha256"]
    assert old_stage_sha == p.EXPECTED_G4_CLEAN_SELF_COMPONENTS_SHA256
    assert manifest["counts"]["old_v1_manifest_sha256"] == p.STAGE1_SPLITS_MANIFEST_SHA256
    assert manifest["counts"]["old_v1_manifest_sha256_matches_stage1_expected"] is True


def test_unified_split_audit_detects_synthetic_cross_split_violations():
    base_records = [
        {
            "group_id": "g1",
            "split": "train",
            "tier": "Tier-A_Strict",
            "assay_type": "Kd",
            "verified_pdb_ids": ["1abc"],
            "ligand_inchikey": "IK1",
            "ligand_canonical_smiles": "CC",
            "target_sequence_hashes": ["h1"],
        },
        {
            "group_id": "g2",
            "split": "independent_eval",
            "tier": "Tier-B_Relaxed-Conditions",
            "assay_type": "Ki",
            "verified_pdb_ids": ["2def"],
            "ligand_inchikey": "IK2",
            "ligand_canonical_smiles": "CCC",
            "target_sequence_hashes": ["h2"],
        },
    ]
    clean_edges = {
        "sequence_full_chain": [],
        "binding_site": [],
        "ligand_exact_inchikey": [],
        "ligand_exact_smiles": [],
        "ligand_ecfp4_tanimoto": [],
    }
    clean = p.audit_unified_splits_v2(base_records, clean_edges)
    assert clean["pass"] is True and clean["violations"] == []
    violating_records = [
        {**base_records[0]},
        {
            **base_records[1],
            "verified_pdb_ids": ["1abc"],
            "ligand_inchikey": "IK1",
            "ligand_canonical_smiles": "CC",
            "target_sequence_hashes": ["h1"],
        },
    ]
    violating_edges = {
        "sequence_full_chain": [{"source": "g1", "target": "g2"}],
        "binding_site": [{"source": "g1", "target": "g2", "max_contact_identity": 0.5}],
        "ligand_exact_inchikey": [],
        "ligand_exact_smiles": [],
        "ligand_ecfp4_tanimoto": [
            {"source": "g1", "target": "g2", "tanimoto": 0.91}
        ],
    }
    bad = p.audit_unified_splits_v2(violating_records, violating_edges)
    assert bad["pass"] is False
    cbt = bad["counts_by_type"]
    for key in (
        "pdb_id_overlap",
        "ligand_exact_inchikey_overlap",
        "ligand_exact_canonical_smiles_overlap",
        "ligand_ecfp4_tanimoto_overlap",
        "sequence_component_overlap",
        "binding_site_overlap",
    ):
        assert cbt[key] >= 1, key
    assert cbt["violations_total"] == len(bad["violations"])
    # Unresolved endpoints fail closed.
    unresolved = p.audit_unified_splits_v2(
        base_records,
        {
            **clean_edges,
            "sequence_full_chain": [{"source": "g1", "target": "missing_group"}],
        },
    )
    assert unresolved["pass"] is False
    assert unresolved["counts_by_type"]["unresolved_edge_violation"] >= 1


def test_dynamic_g4_gate_toggles_all_conditions_and_matches_evidence():
    base = {
        "license_result": {"cleared": True, "rejected_leaked": 0},
        "mmseqs_attestation": {"ok": True},
        "leakage_audit_result": {"executed": True, "retained_violations": 0},
        "unified_split_audit": {
            "pass": True,
            "violations": [],
            "unique_group_count": 200,
            "records_match_unique_groups": True,
            "unique_tier_a_eval_counts": {"Kd": 200, "Ki": 0},
            "records_split_digest_sha256": "1" * 64,
            "records_content_digest_sha256": "2" * 64,
            "audit_inputs_digest_sha256": "3" * 64,
            "audit_protocol_digest_sha256": __import__(
                "benchmarks.docking_search_v2.step11_data_governance",
                fromlist=["G4_OFFICIAL_AUDIT_PROTOCOL_DIGEST_SHA256"],
            ).G4_OFFICIAL_AUDIT_PROTOCOL_DIGEST_SHA256,
        },
        "binding_site_coverage_status": "VERIFIED_3D_COMPLETE",
        "tier_a_eval_counts": {"Kd": 200, "Ki": 0},
        "min_eval_n": 200,
    }
    ok = p.evaluate_g4_gate(**base)
    assert ok["G4_TIER_A_STRICT"] == "PASS"
    assert ok["G4_TIER_A_STRICT_PASS"] is True
    assert ok["failed_checks"] == []
    assert ok["blocking_reasons"] == []
    assert ok["claim_flags"] == p.ALL_CLAIM_FLAGS
    toggles = [
        ({"license_result": {"cleared": False, "rejected_leaked": 0}}, "license_not_cleared"),
        ({"license_result": {"cleared": True, "rejected_leaked": 1}}, "license_rejected_leaked_nonzero"),
        ({"license_result": {"cleared": True, "rejected_leaked": True}}, "license_rejected_leaked_nonzero"),
        ({"mmseqs_attestation": {"ok": False}}, "mmseqs_attestation_not_ok"),
        ({"leakage_audit_result": {"executed": False, "retained_violations": 0}}, "leakage_audit_not_executed"),
        ({"leakage_audit_result": {"executed": True, "retained_violations": 2}}, "retained_leakage_nonzero"),
        ({"unified_split_audit": {"pass": False, "violations": []}}, "unified_split_audit_not_pass"),
        ({"unified_split_audit": {"pass": True, "violations": [{"type": "x"}]}}, "unified_split_violations_present"),
        ({"binding_site_coverage_status": "PARTIAL_3D_SITE_UNVERIFIED"}, "binding_site_coverage_not_verified_3d_complete"),
        ({"binding_site_coverage_status": "UNKNOWN"}, "binding_site_coverage_not_verified_3d_complete"),
        ({"tier_a_eval_counts": {"Kd": 199, "Ki": 0}}, "tier_a_eval_min_n_not_met"),
        ({"tier_a_eval_counts": {"Kd": True}}, "tier_a_eval_min_n_not_met"),
        ({"tier_a_eval_counts": {}}, "tier_a_eval_min_n_not_met"),
        ({"min_eval_n": True}, "tier_a_eval_min_n_not_met"),
    ]
    for patch, expected_code in toggles:
        inputs = {**base, **patch}
        res = p.evaluate_g4_gate(**inputs)
        assert res["G4_TIER_A_STRICT"] == "BLOCKED", patch
        assert res["G4_TIER_A_STRICT_PASS"] is False, patch
        assert expected_code in res["failed_checks"], (patch, res["failed_checks"])
        assert res["blocking_reasons"], patch
    malformed = p.evaluate_g4_gate(
        license_result=None,
        mmseqs_attestation=None,
        leakage_audit_result=None,
        unified_split_audit=None,
        binding_site_coverage_status=None,
        tier_a_eval_counts=None,
        min_eval_n=None,
    )
    assert malformed["G4_TIER_A_STRICT"] == "BLOCKED"
    assert malformed["G4_TIER_A_STRICT_PASS"] is False
    assert len(malformed["failed_checks"]) == 12
    src = Path(p.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "leakage_real = True",
        "license_cleared = True",
        "retained_zero_leakage = True",
        '"real_mmseqs2_executed": True',
    ):
        assert forbidden not in src
    ev_path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_qualification.json"
    if not ev_path.is_file():
        pytest.skip("Stage 1.1 qualification evidence not generated yet")
    ev = json.loads(ev_path.read_text(encoding="utf-8"))
    recomputed = p.evaluate_g4_gate(**ev["gate_inputs"])
    for key in (
        "G4_TIER_A_STRICT",
        "G4_TIER_A_STRICT_PASS",
        "passed",
        "binding_site_coverage_status",
        "tier_a_eval_counts",
        "max_tier_a_eval_count",
        "min_eval_n",
        "unified_split_violations_count",
    ):
        assert recomputed[key] == ev["g4_verdict"][key], key
    assert set(ev["g4_verdict"]["failed_checks"]) <= set(recomputed["failed_checks"])
    for chk_name, chk_val in ev["g4_verdict"]["checks"].items():
        assert recomputed["checks"][chk_name] == chk_val, chk_name
    assert len(recomputed["blocking_reasons"]) == len(recomputed["failed_checks"])
    assert ev["g4_verdict"]["G4_TIER_A_STRICT"] == "BLOCKED"
    assert ev["g4_verdict"]["G4_TIER_A_STRICT_PASS"] is False
    assert ev["g4_verdict"]["binding_site_3d_coverage_status"] == "PARTIAL_3D_SITE_UNVERIFIED"
    assert "binding_site_coverage_not_verified_3d_complete" in ev["g4_verdict"]["failed_checks"]
    assert "tier_a_eval_min_n_not_met" in ev["g4_verdict"]["failed_checks"]


def test_binding_site_status_derivation_and_dynamic_raw_checks(monkeypatch, tmp_path):
    partial = p.derive_binding_site_3d_coverage_status(
        candidate_target_sequence_count=123,
        candidate_sequences_with_contact_sets=116,
        clean_target_sequence_count=33,
        clean_sequences_with_contact_sets=33,
        prior_pdb_count=5084,
        prior_pdbs_with_local_3d_receptor_and_ligand=318,
        prior_3d_contact_reference_sets_extracted=0,
        prior_3d_contact_extraction_executed=False,
    )
    assert partial["status"] == "PARTIAL_3D_SITE_UNVERIFIED"
    complete = p.derive_binding_site_3d_coverage_status(
        candidate_target_sequence_count=123,
        candidate_sequences_with_contact_sets=123,
        clean_target_sequence_count=33,
        clean_sequences_with_contact_sets=33,
        prior_pdb_count=5084,
        prior_pdbs_with_local_3d_receptor_and_ligand=5084,
        prior_3d_contact_reference_sets_extracted=5084,
        prior_3d_contact_extraction_executed=True,
    )
    assert complete["status"] == "VERIFIED_3D_COMPLETE"
    unknown = p.derive_binding_site_3d_coverage_status(
        candidate_target_sequence_count=123,
        candidate_sequences_with_contact_sets=0,
        clean_target_sequence_count=33,
        clean_sequences_with_contact_sets=0,
        prior_pdb_count=0,
        prior_pdbs_with_local_3d_receptor_and_ligand=0,
        prior_3d_contact_reference_sets_extracted=0,
        prior_3d_contact_extraction_executed=False,
    )
    assert unknown["status"] == "UNKNOWN"
    if p.BINDINGDB_ZIP.is_file():
        audit = p.audit_raw_license_archive()
        assert audit["cleared"] is True
        assert audit["rejected_leaked"] == 0
        assert audit["rows_total"] == 93709
        assert audit["allowed_rows"] == 93023
        assert audit["rejected_rows"] == 686
        assert audit["raw_whitelist_labels"] == sorted(p.RAW_DIRECT_BINDINGDB_LABELS)
        assert audit["archive_sha256"] == p.sha256_file(p.BINDINGDB_ZIP)
        assert audit["archive_sha256"] == (
            "46d8c7b8f576399a8279f54d9b69f11a2eb2be774ceb2a855189ac6eeb400669"
        )
    if p.MMSEQS_READY.is_file():
        att = p.verify_mmseqs2_attestation()
        assert att["ok"] is True
        assert att["all_stages_ok"] is True
        assert att["release_contains_15-6f452"] is True
        assert set(att["stages"]) == set(p.REQUIRED_MMSEQS_STAGES)
        assert all(stage["ok"] for stage in att["stages"].values())
        missing_ready = tmp_path / "missing_mmseqs_ready.json"
        monkeypatch.setattr(p, "MMSEQS_READY", missing_ready)
        bad = p.verify_mmseqs2_attestation(ready_path=missing_ready)
        assert bad["ok"] is False
        assert "mmseqs_ready_marker_missing" in bad["failures"]


def test_rr7_span_vs_legacy_counts_from_raw_or_synthetic():
    import step11_sequence_alignment_core as core

    # Pure synthetic gap-inflated boundary: alnlen/qlen=0.85 but span=0.75.
    synthetic = {
        "query": "q",
        "target": "t",
        "fident": 0.40,
        "alnlen": 85,
        "mismatch": None,
        "gapopen": None,
        "qstart": 1,
        "qend": 75,
        "tstart": 1,
        "tend": 75,
        "evalue": 1e-5,
        "bits": 50.0,
        "qlen": 100,
        "tlen": 100,
        "has_span": True,
        "has_lengths": True,
        "span_valid": True,
        "query_aligned_span": 75,
        "target_aligned_span": 75,
        "query_span_coverage": 0.75,
        "target_span_coverage": 0.75,
        "alnlen_query_ratio": 0.85,
        "alnlen_target_ratio": 0.85,
        "alnlen_ratio": 0.85,
        "coverage_basis": "span",
    }
    assert core.is_full_chain_hit(synthetic, 0.30, 0.80) is False
    assert core.is_legacy_alnlen_full_chain_hit(synthetic, 0.30, 0.80) is True
    raw = (
        Path("/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby")
        / "mmseqs"
        / "rr7_train_vs_eval"
        / "search.m8"
    )
    if not raw.is_file():
        return
    meta = json.loads((raw.parent / "meta.json").read_text(encoding="utf-8"))
    assert p.sha256_file(raw) == meta["output_sha256"] == p.EXPECTED_RR7_SEARCH_SHA256
    hits = core.parse_mmseqs_file(raw)
    assert len(hits) == 73041
    assert sum(1 for h in hits if core.is_local_hit(h, 0.30)) == 54559
    assert sum(1 for h in hits if core.is_full_chain_hit(h, 0.30, 0.80)) == 597
    assert sum(1 for h in hits if core.is_legacy_alnlen_full_chain_hit(h, 0.30, 0.80)) == 611
    assert sum(1 for h in hits if h["query"] == h["target"]) == 31
    gap = [h for h in hits if h["alnlen"] > h["qlen"] or h["alnlen"] > h["tlen"]]
    assert len(gap) == 274
    assert sum(1 for h in gap if h["fident"] >= 0.30) == 70
    assert sum(1 for h in gap if core.is_legacy_alnlen_full_chain_hit(h, 0.30, 0.80)) == 63
    assert sum(1 for h in gap if core.is_full_chain_hit(h, 0.30, 0.80)) == 63
    assert max(h["fident"] for h in hits) == 1.0


def test_stage1_1_evidence_schema_claim_flags_and_rr7_audit():
    ev_path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_qualification.json"
    md_path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_qualification.md"
    rr7_path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_rr7_audit.json"
    rr7_md_path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_rr7_audit.md"
    if not (ev_path.is_file() and rr7_path.is_file()):
        pytest.skip("Stage 1.1 evidence files not generated yet")
    ev = json.loads(ev_path.read_text(encoding="utf-8"))
    rr7 = json.loads(rr7_path.read_text(encoding="utf-8"))
    assert ev["schema_id"] == p.QUALIFICATION_STAGE1_1_SCHEMA
    assert ev["stage"] == p.STAGE1_1_STAGE
    assert ev["base_sha"] == p.STAGE1_1_BASE_SHA
    assert ev["day0_commit"] == p.DAY0_COMMIT_SHA
    assert len(ev["worker_sha"]) == 40
    assert ev["claim_flags"] == p.ALL_CLAIM_FLAGS
    z = ev["prohibitions_and_zero_actions"]
    assert z["gpu_jobs"] == 0 and z["gpu_commands_executed"] == 0
    assert z["model_training_runs"] == 0 and z["r41_training_runs"] == 0
    assert z["sealed_r5_docking_runs"] == 0
    assert z["sealed_r5_model_inference_runs"] == 0
    assert z["sealed_r5_rmsd_evaluations"] == 0
    assert z["torch_imported_in_process"] is False
    assert z["zero_torch_runtime"] is True
    assert z["surrogate_e_v040_g4_fallback_used"] is False
    assert z["version_bump"] is False
    assert z["push_pr_tag_executed"] is False
    assert z["stage2_started"] is False
    assert z["git_proof"]["protected_paths_changed_base_to_worker"] == []
    assert all(v["unchanged"] is True for v in z["git_proof"]["rescorer_hashes"].values())
    assert z["git_proof"]["old_stage1_manifest_unchanged"] is True
    assert ev["g4_verdict"]["G4_TIER_A_STRICT"] == "BLOCKED"
    assert ev["g4_verdict"]["binding_site_3d_coverage_status"] == "PARTIAL_3D_SITE_UNVERIFIED"
    assert ev["g4_verdict"]["G4_TIER_B_RELAXED"]["promoted_to_G4_PASS"] is False
    assert ev["license_and_provenance"]["raw_license_audit"]["cleared"] is True
    assert ev["license_and_provenance"]["raw_license_audit"]["rows_total"] == 93709
    assert ev["mmseqs2"]["attestation"]["ok"] is True
    v2_path = ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_unified_splits_v2.json"
    assert ev["unified_splits_v2"]["sha256"] == p.sha256_file(v2_path)
    assert ev["unified_splits_v2"]["unified_split_audit"]["pass"] is True
    funnel = ev["funnel"]["funnel_2616_to_577_sequence_matching_diagnostic"]
    ec = funnel["exact_counts"]
    assert ec["records_with_ligand_match"] == 2616
    assert ec["records_without_ligand_match"] == 11
    assert ec["records_verified_after_sequence_check"] == 577
    assert ec["records_with_no_verifying_sequence_match"] == 2039
    assert (
        ec["verified_records_with_any_exact_sequence_match"]
        + ec["verified_records_containment_only_no_exact_match"]
        == 577
    )
    assert sum(ec["mismatch_occurrence_categories_exact"].values()) == 64671
    assert funnel["approximate_sample_audit"]["sample_size"] == 200
    assert funnel["approximate_sample_audit"]["approximate_not_exact"] is True
    # RR7 audit evidence.
    assert rr7["schema_id"] == p.RR7_AUDIT_STAGE1_1_SCHEMA
    assert rr7["stage"] == p.STAGE1_1_STAGE
    assert rr7["base_sha"] == p.STAGE1_1_BASE_SHA
    assert rr7["day0_commit"] == p.DAY0_COMMIT_SHA
    assert len(rr7["worker_sha"]) == 40
    assert rr7["claim_flags"] == p.ALL_CLAIM_FLAGS
    assert rr7["rr7_verdict"] == "FAIL"
    assert rr7["rr7_audit_complete"] is False
    assert rr7["raw_file"]["sha256_actual"] == p.EXPECTED_RR7_SEARCH_SHA256
    assert rr7["raw_file"]["sha256_matches_meta"] is True
    sv = rr7["span_vs_legacy"]
    assert sv["total_hits"] == 73041
    assert sv["local_fident_ge_0_30_count"] == 54559
    assert sv["span_full_chain_count"] == 597
    assert sv["legacy_alnlen_full_chain_count"] == 611
    assert sv["identical_sequence_hash_pair_count"] == 31
    assert sv["gap_inflated"]["total"] == 274
    assert sv["gap_inflated"]["fident_ge_0_30"] == 70
    assert sv["gap_inflated"]["legacy_full"] == 63
    assert sv["gap_inflated"]["span_full"] == 63
    assert sv["max_fident_observed"] == 1.0
    role = rr7["chain_role_separation"]
    recon = role["prior_metadata_sequence_reconstruction"]
    assert recon["reproducible"] is True
    assert recon["reconstructed_unique_sequence_count"] == 3454
    breakdown = role["span_full_chain_597_role_breakdown"]
    assert breakdown["pairs_total"] == 597
    assert sum(breakdown["query_role_target_role_matrix"].values()) == 597
    assert breakdown["pairs_with_any_unknown_role"] > 0
    assert len(breakdown["span_or_legacy_pair_details"]) == 597
    assert role["chain_role_classification"]["pdb_chain_role_observations"]
    assert role["chain_role_classification"]["mixed_role_sequence_count"] >= 0
    ligand = rr7["ligand_level_rr7_audit"]
    assert ligand["exact_inchikey_overlap_count"] == 170
    assert ligand["exact_canonical_smiles_overlap_count"] == 170
    assert ligand["ecfp4_pairs_ge_threshold_count"] == 453
    assert ligand["ecfp4_pairs_ge_threshold_same_inchikey_count"] == 170
    assert ligand["ecfp4_pairs_ge_threshold_non_identical_inchikey_count"] == 283
    assert ligand["ecfp4_max_tanimoto"] == 1.0
    assert ligand["missing_descriptor_counts_unknown"] == {"train": 0, "eval_union": 0}
    lit_status = ligand["lit_pcba_full_library_ligand_audit"]["rr7_full_library_ligand_audit_status"]
    assert "UNKNOWN" in lit_status
    assert rr7["does_not_claim"]
    assert rr7["remaining_unknowns"]
    assert ev_path.stat().st_size < 2_000_000
    assert rr7_path.stat().st_size < 2_000_000
    assert md_path.is_file() and "BLOCKED" in md_path.read_text(encoding="utf-8")
    assert rr7_md_path.is_file() and "FAIL" in rr7_md_path.read_text(encoding="utf-8")
