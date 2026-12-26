"""Step 11 Stage 1 G6 Sealed-R5 Lock-1 preregistration/evidence/tests."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
EVIDENCE_JSON = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage1_w3_g6_sealed_r5_lock1.json"
)
EVIDENCE_MD = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/step11_stage1_w3_g6_sealed_r5_lock1.md"
)
DOC_PATH = ROOT / "docs/protocols/SEALED_R5_PREREGISTRATION.md"
BUILDER_PATH = ROOT / "benchmarks/docking_search_v2/step11_g6_sealed_r5_builder.py"
VAULT = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault")


def _load_builder():
    spec = importlib.util.spec_from_file_location(
        "step11_g6_builder_test", BUILDER_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _evidence():
    assert EVIDENCE_JSON.is_file() and EVIDENCE_MD.is_file()
    return json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))


def test_preregistration_schema_temporal_and_zero_runs():
    ev = _evidence()
    doc = DOC_PATH.read_text(encoding="utf-8")
    assert ev["schema_id"] == "betelgeuze.step11_stage1_w3_g6_sealed_r5_lock1/1.0.0"
    assert ev["base_sha"] == "275e69427abb6fb401c1e25d3d39376db6dab5ec"
    assert ev["status"] == "BLOCKED"
    assert ev["locked_v1_exists"] is False
    assert ev["claim_flags"] == {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }
    assert ev["runs"]["docking_runs_executed"] == 0
    assert ev["runs"]["model_inferences_executed"] == 0
    assert ev["runs"]["rmsd_evaluations_executed"] == 0
    assert ev["temporal_cutoff"] == "2025-01-01T00:00:00Z"
    assert ev["temporal_cutoff"] >= "2025-01-01T00:00:00Z"
    assert "2025-01-01" in doc and "LOCK-1" in doc.upper() or "Lock-1" in doc
    assert "BLOCKED" in doc
    assert "Lock-2" in doc and "historical_holdout_reassessment" in doc
    assert "Stage 2" in doc
    # Contract funnel arithmetic and hard-min blocking.
    funnel = ev["funnel"]
    assert funnel["rcsb_search_total_entries"] == 14146
    assert funnel["structural_filter"]["candidate_entries"] == 2800
    assert funnel["structural_filter"]["struct_pass"] == 837
    assert funnel["posebusters_crystal_self_check"]["pass"] == 772
    assert ev["clean_counts"]["hard_min_required"] == 100
    assert ev["clean_counts"]["target_n"] == 150
    assert (
        max(
            ev["clean_counts"][k]
            for k in (
                "mmseqs2_default_fident_strict_after_LIT",
                "mmseqs2_seq_id_mode_shorter_after_LIT",
                "global_pairwise_verified_after_LIT",
            )
        )
        < 100
    )
    assert ev["posebusters"]["version"] == "0.3.1"
    assert ev["posebusters"]["configs"] == ["dock", "redock"]
    assert ev["posebusters"]["docking_or_inference_used"] is False


def test_builder_zero_torch_and_contract_constants(monkeypatch):
    # Import must not require or execute any Torch/model code.
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    b = _load_builder()
    assert b.BASE_COMMIT == "275e69427abb6fb401c1e25d3d39376db6dab5ec"
    assert b.TEMPORAL_CUTOFF == "2025-01-01T00:00:00Z"
    assert b.MMSEQS_RELEASE == "15-6f452"
    assert b.MMSEQS_FULL_CHAIN_IDENTITY_MAX_EXCLUSIVE == 0.30
    assert b.MMSEQS_BINDING_SITE_IDENTITY_MAX_EXCLUSIVE == 0.40
    assert b.MORGAN_RADIUS == 2 and b.MORGAN_NBITS == 2048
    assert b.MORGAN_TANIMOTO_MAX_EXCLUSIVE == 0.85
    assert b.HARD_MIN_N == 100 and b.TARGET_N == 150
    assert b.eligibility_verdict(99) == "BLOCKED_HARD_MIN_NOT_MET"
    assert b.eligibility_verdict(100) != "BLOCKED_HARD_MIN_NOT_MET"
    req = b.rcsb_search_request()
    nodes = req["query"]["nodes"]
    assert any(
        n["parameters"]["attribute"] == "rcsb_accession_info.initial_release_date"
        and n["parameters"]["value"] == "2025-01-01T00:00:00Z"
        for n in nodes
    )
    assert any(
        n["parameters"]["attribute"] == "exptl.method"
        and n["parameters"]["value"] == "X-RAY DIFFRACTION"
        for n in nodes
    )
    assert all(v is False for v in b.ALL_CLAIM_FLAGS_FALSE.values())
    assert b.ZERO_RUN_COUNTS["docking_runs_executed"] == 0
    assert "<" not in str(b.PRIOR_COHORTS) or isinstance(b.PRIOR_COHORTS, tuple)
    src = BUILDER_PATH.read_text(encoding="utf-8")
    assert "import torch" not in src


def test_zero_overlap_against_prior_manifests_and_g4_pool():
    ev = _evidence()
    assert ev["leakage"]["pdb_id_overlap_with_prior_all_and_g4_pool_count"] == 46
    assert ev["clean_candidate_pdb_ids"]
    assert all(ev["leakage"]["clean_prior_pdb_id_overlap"] == 0 for _ in [0])
    clean_ids = {x.lower() for x in ev["clean_candidate_pdb_ids"]}
    # Verify against persistent w1 G4 pool and any locally available prior manifests.
    g4 = Path("/tmp/step11_stage1/g4_exclusion_pool.json")
    if g4.is_file():
        pool = json.loads(g4.read_text(encoding="utf-8"))
        assert clean_ids.isdisjoint({x.lower() for x in pool.get("pdb_ids", [])})
    prev = Path("/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/prior_cohorts.json")
    if prev.is_file():
        d = json.loads(prev.read_text(encoding="utf-8"))
        for cohort in d["cohorts"].values():
            assert clean_ids.isdisjoint({x.lower() for x in cohort["pdb_ids_lower"]})
    # Embedded per-cohort zero overlap proof in evidence.
    for cohort, count in ev["leakage"]["clean_overlap_by_cohort"].items():
        assert count == 0, cohort


def test_locked_vault_integrity_or_skip_if_blocked_without_vault():
    ev = _evidence()
    locked = VAULT / "locked_v1"
    if not locked.exists():
        assert ev["locked_v1_exists"] is False
        assert ev["sealed_r5_manifest_sha256"] is None
        pytest.skip("locked_v1 absent as expected for BLOCKED Stage-1 hard-min failure")
    b = _load_builder()
    assert locked.is_dir()
    assert b.vault_permission_contract_ok(locked)
    manifest = VAULT / "work" / "sealed_r5_manifest.json"
    assert manifest.is_file()
    assert (
        ev["sealed_r5_manifest_sha256"]
        == __import__("hashlib").sha256(manifest.read_bytes()).hexdigest()
    )


# ---------------------------------------------------------------------------
# Stage 1.1 remediation tests (P1-01/P1-02/P1-03/P1-04 + P2 evidence schema)
# ---------------------------------------------------------------------------

PIPELINE_PATH = (
    ROOT / "benchmarks/docking_search_v2/step11_g6_sealed_r5_pipeline.py"
)
REPRO_AUDIT_JSON = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_1_w3_g6_repro_audit.json"
)
REPRO_AUDIT_MD = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_1_w3_g6_repro_audit.md"
)
EXPANSION_JSON = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_1_w3_g6_expansion_feasibility.json"
)
EXPANSION_MD = (
    ROOT
    / "benchmarks/docking_search_v2/evidence/"
    "step11_stage1_1_w3_g6_expansion_feasibility.md"
)
VAULT_WORK = VAULT / "work"


def _load_core():
    pkg_dir = ROOT / "benchmarks/docking_search_v2"
    if str(pkg_dir) not in sys.path:
        sys.path.insert(0, str(pkg_dir))
    import step11_sequence_alignment_core as core

    return core


def _load_pipeline():
    spec = importlib.util.spec_from_file_location(
        "step11_g6_pipeline_test", PIPELINE_PATH
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _required_claim_flags_false():
    return {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }


def test_core_reexports_identical_in_builder_and_pipeline():
    core = _load_core()
    b = _load_builder()
    p = _load_pipeline()
    symbols = [
        "parse_mmseqs_file",
        "parse_mmseqs_rows",
        "aligned_span",
        "span_coverage",
        "is_full_chain_hit",
        "is_local_hit",
        "build_connected_components",
        "build_multimodal_components",
    ]
    for name in symbols:
        assert getattr(b, name) is getattr(core, name), name
        assert getattr(p, name) is getattr(core, name), name


def test_builder_summarize_blocked_status_fail_closed():
    b = _load_builder()
    required_keys = {
        "status",
        "blocked",
        "runs",
        "missing_runs_keys",
        "runs_verified",
        "claim_flags",
        "claim_flags_all_false",
        "claim_flags_missing_keys",
        "claim_flags_invalid_keys",
        "missing_fields",
        "locked_v1_exists",
        "lock_state",
        "integrity_ok",
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    }
    valid = {
        "status": "BLOCKED",
        "vault": {"locked_v1_exists": False},
        "runs": {
            key: 0 for key in (
                "docking_runs_executed",
                "model_inferences_executed",
                "rmsd_evaluations_executed",
            )
        },
        "claim_flags": _required_claim_flags_false(),
    }
    res = b.summarize_blocked_status(valid)
    assert required_keys <= set(res)
    assert res["status"] == "BLOCKED" and res["blocked"] is True
    assert res["runs_verified"] is True
    assert res["missing_runs_keys"] == []
    assert res["claim_flags_all_false"] is True
    assert res["locked_v1_exists"] is False
    assert res["lock_state"] == "LOCK1_NOT_SEALED_BLOCKED"
    assert res["integrity_ok"] is True
    assert all(res[key] is False for key in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    ))

    # Missing runs key => UNKNOWN (string, not 0) + BLOCKED.
    ev = copy.deepcopy(valid)
    del ev["runs"]["model_inferences_executed"]
    res = b.summarize_blocked_status(ev)
    assert res["runs"]["model_inferences_executed"] == "UNKNOWN"
    assert res["runs"]["model_inferences_executed"] != 0
    assert res["missing_runs_keys"] == ["model_inferences_executed"]
    assert res["runs_verified"] is False
    assert res["status"] == "BLOCKED" and res["blocked"] is True
    assert res["integrity_ok"] is False

    # Non-int / bool / negative / present nonzero run values fail closed.
    for bad_value, expected in (
        (1, 1),
        (True, "UNKNOWN"),
        ("0", "UNKNOWN"),
        (-1, "UNKNOWN"),
        (0.0, "UNKNOWN"),
    ):
        ev = copy.deepcopy(valid)
        ev["runs"]["docking_runs_executed"] = bad_value
        res = b.summarize_blocked_status(ev)
        assert res["runs"]["docking_runs_executed"] == expected
        assert res["runs_verified"] is False
        assert res["status"] == "BLOCKED"

    # Empty and partial claim flags => claim_flags_all_false False + BLOCKED.
    required_flags = sorted(_required_claim_flags_false())
    for partial in ({}, {"claim_safe": False}):
        ev = copy.deepcopy(valid)
        ev["claim_flags"] = partial
        res = b.summarize_blocked_status(ev)
        assert res["claim_flags_all_false"] is False
        assert res["claim_flags_missing_keys"] == sorted(
            key for key in required_flags if key not in partial
        )
        assert res["status"] == "BLOCKED"
        assert res["integrity_ok"] is False

    # True/non-bool claim flags => invalid keys listed + BLOCKED.
    for bad_flags in (
        {**copy.deepcopy(valid["claim_flags"]), "claim_safe": True},
        {**copy.deepcopy(valid["claim_flags"]), "calibrated": 0},
    ):
        ev = copy.deepcopy(valid)
        ev["claim_flags"] = bad_flags
        res = b.summarize_blocked_status(ev)
        assert res["claim_flags_all_false"] is False
        assert res["claim_flags_invalid_keys"]
        assert res["status"] == "BLOCKED"

    # Missing top-level fields / non-mapping evidence fail closed.
    for bad_evidence, expected_missing in (
        (None, ["claim_flags", "runs", "status", "vault"]),
        ({}, ["claim_flags", "runs", "status", "vault"]),
        ({"status": "BLOCKED"}, ["claim_flags", "runs", "vault"]),
    ):
        res = b.summarize_blocked_status(bad_evidence)
        assert res["missing_fields"] == expected_missing
        assert res["status"] == "BLOCKED"
        assert res["locked_v1_exists"] is False
        assert all(
            res["runs"][key] == "UNKNOWN"
            for key in (
                "docking_runs_executed",
                "model_inferences_executed",
                "rmsd_evaluations_executed",
            )
        )
        assert res["claim_flags_all_false"] is False

    # Missing/invalid vault/locked_v1_exists fails closed to False/BLOCKED.
    ev = copy.deepcopy(valid)
    ev["vault"] = {}
    res = b.summarize_blocked_status(ev)
    assert res["locked_v1_exists"] is False
    assert res["status"] == "BLOCKED"
    ev = copy.deepcopy(valid)
    ev["locked_v1_exists"] = "yes"
    res = b.summarize_blocked_status(ev)
    assert res["locked_v1_exists"] is False
    assert res["status"] == "BLOCKED"

    # Unverified SEALED-style evidence (wrong lock_state / missing manifest SHA / no physical vault verification) fails closed (P0-02).
    unverified_ev = {
        "status": "SEALED",
        "vault": {"locked_v1_exists": True},
        "locked_v1_exists": True,
        "lock_state": "LOCK1_SEALED",
        "runs": copy.deepcopy(valid["runs"]),
        "claim_flags": _required_claim_flags_false(),
    }
    res_unverified = b.summarize_blocked_status(unverified_ev)
    assert res_unverified["status"] == "BLOCKED" and res_unverified["blocked"] is True

    # Valid SEALED-style evidence stays dynamic ONLY with LOCK1_UNTOUCHED + matching 64-hex SHA + structured physical vault verification.
    ev = {
        "status": "SEALED",
        "vault": {
            "locked_v1_exists": True,
            "sealed_r5_manifest_sha256": "d" * 64,
            "vault_dir": "/tmp/mock_locked_v1",
        },
        "locked_v1_exists": True,
        "lock_state": "LOCK1_UNTOUCHED",
        "runs": copy.deepcopy(valid["runs"]),
        "claim_flags": _required_claim_flags_false(),
    }
    res = b.summarize_blocked_status(
        ev,
        vault_verification={
            "ok": True,
            "lock_state": "LOCK1_UNTOUCHED",
            "runs": copy.deepcopy(valid["runs"]),
            "manifest_path": "/tmp/mock_locked_v1/manifest.json",
            "manifest_sha256": "d" * 64,
            "vault_dir": "/tmp/mock_locked_v1",
            "files_checked": 150,
            "all_files_exist": True,
            "all_files_read_only": True,
            "all_sha256_match": True,
            **_required_claim_flags_false(),
        },
    )
    assert res["status"] == "SEALED" and res["blocked"] is False
    assert res["locked_v1_exists"] is True
    assert res["lock_state"] == "LOCK1_UNTOUCHED"


def test_pipeline_summarize_g6_counts_from_raw_is_dynamic():
    p = _load_pipeline()
    core = _load_core()
    sf1 = [
        {"status": "pass"},
        {"status": "reject", "reason": "alpha"},
    ]
    pb1 = [
        {"status": "pass"},
        {"status": "reject", "reason": "beta"},
    ]
    qc1 = [{"pdb_id": "A"}, {"pdb_id": "B"}, {"pdb_id": "C"}]
    edges1 = [("0", "1")]
    r1 = p.summarize_g6_counts_from_raw(
        structural_filter_entries=sf1,
        pb_entries=pb1,
        query_candidates=qc1,
        self_edges=edges1,
        node_ids=["0", "1", "2"],
    )
    expected_comp = core.build_connected_components(["0", "1", "2"], edges1)
    assert r1["structural_filter_counts"]["pass"] == 1
    assert r1["structural_filter_counts"]["reject"] == 1
    assert r1["structural_filter_counts"]["alpha"] == 1
    assert r1["posebusters_counts"]["beta"] == 1
    assert r1["n_query_candidates"] == 3
    assert r1["self_cluster_count"] == expected_comp["component_count"] == 2
    assert r1["largest_cluster"] == 2

    sf2 = [{"status": "pass"}] * 5 + [
        {"status": "reject", "reason": "gamma"},
        {"status": "reject", "reason": "delta"},
    ]
    pb2 = [{"status": "pass"}] * 4
    qc2 = [{"pdb_id": f"P{i}"} for i in range(5)]
    edges2 = [("0", "1"), ("1", "2"), ("3", "4")]
    r2 = p.summarize_g6_counts_from_raw(
        structural_filter_entries=sf2,
        pb_entries=pb2,
        query_candidates=qc2,
        self_edges=edges2,
        node_ids=[str(i) for i in range(5)],
    )
    assert r2 != r1
    assert r2["structural_filter_counts"]["pass"] == 5
    assert r2["posebusters_counts"]["pass"] == 4
    assert r2["n_query_candidates"] == 5
    assert r2["self_cluster_count"] == 2
    assert r2["largest_cluster"] == 3

    # Empty node_ids derived from candidate pdb_id (or index fallback).
    r3 = p.summarize_g6_counts_from_raw(
        structural_filter_entries=[],
        pb_entries=[],
        query_candidates=[{"pdb_id": "X"}, {"pdb_id": "Y"}, {}],
        self_edges=[("X", "Y")],
    )
    assert r3["n_query_candidates"] == 3
    assert r3["self_cluster_count"] == 2
    assert r3["largest_cluster"] == 2
    assert r3["structural_filter_counts"] == {}
    assert r3["posebusters_counts"] == {}

    # classify_lini_record synthetic dynamic subtype assignment.
    base_record = {
        "pdb_id": "T",
        "ccd": "LIG",
        "found": 2,
        "n_chosen": 2,
        "chosen": [
            {
                "chain": "A",
                "seqid": "1",
                "n_heavy": 10,
                "contact_signature": [[1, "ALA"], [2, "GLY"]],
                "chain_sequence_sha256": "same",
            },
            {
                "chain": "B",
                "seqid": "1",
                "n_heavy": 10,
                "contact_signature": [[1, "ALA"], [2, "GLY"]],
                "chain_sequence_sha256": "same",
            },
        ],
        "other_nonpoly": {},
    }
    assert p.classify_lini_record(base_record)["subtype"] == "symmetric_homomultimer"
    other = copy.deepcopy(base_record)
    other["other_nonpoly"] = {"SO4": 2}
    assert p.classify_lini_record(other)["subtype"] == "multi_ligand_heterogeneous_nonpolymer"
    asym = copy.deepcopy(base_record)
    asym["chosen"][1]["contact_signature"] = [[9, "TRP"]]
    assert p.classify_lini_record(asym)["subtype"] == "same_chain_or_asymmetric_pockets"
    assert p.classify_lini_record({"error": "bad"})["subtype"] == "other_or_unparseable"


def test_pipeline_audit_zero_run_counters_dynamic():
    p = _load_pipeline()
    clean_audit = p.audit_zero_run_counters(
        [p.make_action_record("raw_cache_read"), p.make_action_record("mmseqs_parse")]
    )
    assert clean_audit["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    assert clean_audit["runs_verified"] is True
    assert clean_audit["forbidden_action_records"] == []
    bad = p.audit_zero_run_counters(
        [
            p.make_action_record("docking_run"),
            p.make_action_record("rmsd_evaluation"),
        ]
    )
    assert bad["runs"]["docking_runs_executed"] == 1
    assert bad["runs"]["rmsd_evaluations_executed"] == 1
    assert bad["runs_verified"] is False
    assert len(bad["forbidden_action_records"]) == 2


def test_repro_audit_evidence_schema_and_p1_02_binding_site_status():
    assert REPRO_AUDIT_JSON.is_file() and REPRO_AUDIT_MD.is_file()
    ev = json.loads(REPRO_AUDIT_JSON.read_text(encoding="utf-8"))
    md = REPRO_AUDIT_MD.read_text(encoding="utf-8")
    assert ev["schema_id"] == "betelgeuze.step11_stage1_1_w3_g6_repro_audit/1.0.0"
    assert ev["contract_schema_id"] == "betelgeuze.step11_stage1_1_contract/1.0.0"
    assert ev["status"] == "BLOCKED" and ev["blocked"] is True
    assert ev["locked_v1_exists"] is False
    assert ev["sealed_r5_manifest_sha256"] is None
    assert ev["lock_state"] == "LOCK1_NOT_SEALED_BLOCKED"
    assert ev["locked_v1_exists"] is False
    assert not (VAULT / "locked_v1").exists()
    assert ev["claim_flags"] == _required_claim_flags_false()
    assert ev["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    assert ev["zero_run_audit"]["runs_verified"] is True
    assert ev["zero_run_audit"]["forbidden_action_records"] == []
    assert ev["zero_run_audit"]["gpu_jobs"] == 0
    assert ev["zero_run_audit"]["audited_action_count"] > 0
    assert ev["raw_inputs_unchanged_during_build"] is True

    # P1-02 binding-site verification status split.
    assert ev["binding_site_3d_verification_status"] == "PARTIAL_3D_SITE_UNVERIFIED"
    bs = ev["binding_site_3d_verification"]
    assert bs["binding_site_3d_verification_status"] == "PARTIAL_3D_SITE_UNVERIFIED"
    assert bs["true_crystal_3d_site_reference_sequences"] == 308
    assert bs["full_chain_fallback_reference_sequences"] == 4775
    assert bs["full_chain_fallback_verification_status"] == "UNKNOWN"
    assert bs["certified_3d_binding_site_zero_leakage"] is False
    assert bs["per_portion"]["true_crystal_3d_site_le5A"]["count"] == 308
    assert bs["per_portion"]["full_chain_fallback"]["status"] == "UNKNOWN"
    ref_site_map_path = VAULT_WORK / "ref_site_map.json"
    if ref_site_map_path.is_file():
        site_map = json.loads(ref_site_map_path.read_text(encoding="utf-8"))
        raw_true = sum(1 for x in site_map if x.get("ref_type") == "crystal_site_le5A")
        raw_fallback = sum(
            1 for x in site_map if x.get("ref_type") == "full_chain_fallback"
        )
        assert raw_true == bs["true_crystal_3d_site_reference_sequences"] == 308
        assert raw_fallback == bs["full_chain_fallback_reference_sequences"] == 4775

    # Dynamic Stage-1 leakage / clean / cluster reproduction.
    assert ev["clean_counts"]["mmseqs2_default_fident_strict_after_LIT"] == 47
    assert ev["clean_counts"]["mmseqs2_seq_id_mode_shorter_after_LIT"] == 89
    assert ev["clean_counts"]["global_pairwise_verified_after_LIT"] == 82
    assert ev["clean_counts"]["hard_min_required"] == 100
    assert ev["clean_counts"]["target_n"] == 150
    assert ev["clean_counts"]["blocked_hard_min_not_met"] is True
    assert ev["leakage"]["mmseqs2"]["self_mmseqs2_clusters_fident_ge_0.30"] == 58
    assert ev["leakage"]["largest_cluster"] == 603
    assert ev["leakage"]["pdb_id_overlap_with_prior_all_and_g4_pool_count"] == 46
    assert ev["leakage"]["n_pb_pass_audited"] == 772
    assert ev["leakage"]["mmseqs2"]["full_chain_default_fident_ge_0.30_queries"] == 702
    assert ev["leakage"]["mmseqs2"]["full_chain_global_verified_ge_0.30_queries"] == 361
    assert ev["leakage"]["mmseqs2"]["binding_site_ge_0.40_queries_default"] == 151
    assert ev["leakage"]["ligand"]["exact_overlap_queries"] == 138
    assert ev["leakage"]["ligand"]["tanimoto_ge_0.85_queries"] == 142
    assert ev["leakage"]["ligand"]["lit_pcba_scan_queries_union"] == 107
    assert ev["leakage"]["clean_prior_pdb_id_overlap"] == 0
    assert ev["leakage"]["clean_candidates_zero_leakage_assertion"] is True
    assert len(ev["clean_candidate_pdb_ids"]) == 82

    # Self-cluster sensitivity table exact dynamic results + gap note.
    rows = {row["definition"]: row for row in ev["cluster_sensitivity"]["table"]}
    local = rows["A_local_fident_ge_0.30_unconstrained_coverage"]
    unified = rows[
        "B_unified_full_chain_span_coverage_ge_0.80_fident_ge_0.30"
    ]
    legacy = rows["B_legacy_alnlen_ratio_diagnostic_only"]
    assert local["cluster_count"] == 58 and local["largest_cluster"] == 603
    assert unified["cluster_count"] == 225 and unified["largest_cluster"] == 68
    assert legacy["cluster_count"] == 223 and legacy["largest_cluster"] == 68
    assert local["span_columns_present"] is False
    assert unified["span_columns_present"] is True
    assert "gap" in ev["cluster_sensitivity"]["note"].lower()
    assert "not evidence of a single series deposition" in ev[
        "cluster_sensitivity"
    ]["note"]
    span = ev["unified_span_sequence_sensitivity"]
    assert span["applied_to_stage1_evidence"] is False
    assert span["contract_change_sensitivity"] is True
    assert span["unified_span_full_chain_rejected_queries"] == 581
    assert span["local_fident_full_chain_rejected_queries"] == 702
    span_rows = {r["base_reason_set"]: r for r in span["rows"]}
    assert span_rows["default_strict_mm_site_base"][
        "unified_span_pre_lit_clean_count"
    ] == 141
    assert span_rows["default_strict_mm_site_base"][
        "unified_span_post_lit_clean_count"
    ] == 118
    assert span_rows["short_mode_site_base"][
        "unified_span_pre_lit_clean_count"
    ] == 143
    assert span_rows["short_mode_site_base"][
        "unified_span_post_lit_clean_count"
    ] == 120
    assert md.startswith("# Step 11 Stage 1.1")
    assert "BLOCKED" in md and "PARTIAL_3D_SITE_UNVERIFIED" in md

    # Stage-1 artifact mode reconciliation is documented and matches old evidence.
    old_ev = _evidence()
    assert (
        ev["clean_counts"]["default_fident_stage1_artifact_variant"][
            "post_lit_clean_count"
        ]
        == old_ev["clean_counts"]["mmseqs2_default_fident_strict_after_LIT"]
    )
    assert (
        ev["clean_counts"]["default_fident_mm_site_literal_variant"][
            "pre_lit_clean_count"
        ]
        == 55
    )
    assert (
        ev["clean_counts"]["default_fident_mm_site_literal_variant"][
            "post_lit_clean_count"
        ]
        == 46
    )
    comparison = ev["stage1_regression_comparison"]
    assert comparison["available"] is True
    assert comparison["match_count"] > comparison["mismatch_count"]
    match_fields = set(comparison["matches"])
    for field in (
        "clean_counts.mmseqs2_default_fident_strict_after_LIT",
        "clean_counts.mmseqs2_seq_id_mode_shorter_after_LIT",
        "clean_counts.global_pairwise_verified_after_LIT",
        "leakage.n_pb_pass_audited",
        "leakage.self_mmseqs2_clusters_fident_ge_0.30",
        "leakage.largest_cluster",
        "status",
        "runs",
        "claim_flags",
        "locked_v1_exists",
    ):
        assert field in match_fields, field

    # Raw input hashes recorded and still match current cached input files.
    for name, expected_sha in ev["raw_input_file_sha256"].items():
        path = VAULT_WORK / name
        if path.is_file():
            assert (
                hashlib.sha256(path.read_bytes()).hexdigest() == expected_sha
            ), name
    assert ev["span_alignment_artifacts"]["metadata"]["raw_cache_unchanged"] is True


def test_expansion_feasibility_evidence_schema_and_required_sections():
    assert EXPANSION_JSON.is_file() and EXPANSION_MD.is_file()
    exp = json.loads(EXPANSION_JSON.read_text(encoding="utf-8"))
    md = EXPANSION_MD.read_text(encoding="utf-8")
    assert (
        exp["schema_id"]
        == "betelgeuze.step11_stage1_1_w3_g6_expansion_feasibility/1.0.0"
    )
    assert (
        exp["status"]
        == "HYPOTHESIS_SENSITIVITY_ONLY_NOT_APPLIED_TO_STAGE1"
    )
    assert exp["stage1_status"] == "BLOCKED"
    assert exp["hypothesis_sensitivity_only"] is True
    assert exp["applied_to_stage1_evidence"] is False
    assert exp["downloads_executed"] is False
    assert exp["vault_sealed"] is False
    assert exp["locked_v1_exists"] is False
    assert exp["lock_state"] == "LOCK1_NOT_SEALED_BLOCKED"
    assert exp["sealed_r5_manifest_sha256"] is None
    assert not (VAULT / "locked_v1").exists()
    assert exp["claim_flags"] == _required_claim_flags_false()
    assert exp["runs"] == {
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
    }
    assert exp["zero_run_audit"]["runs_verified"] is True
    assert exp["zero_run_audit"]["forbidden_action_records"] == []
    assert exp["binding_site_3d_verification_status"] == "PARTIAL_3D_SITE_UNVERIFIED"
    assert exp["raw_inputs_unchanged_during_build"] is True
    assert all(
        isinstance(value, str)
        for value in exp["derived_new_cache_output_sha256"].values()
    )

    # ligand_instance_not_one subtype counts sum to raw rejected count.
    cls = exp["ligand_instance_not_one_classification"]
    counts = cls["subtype_counts"]
    assert set(counts) == {
        "symmetric_homomultimer",
        "same_chain_or_asymmetric_pockets",
        "multi_ligand_heterogeneous_nonpolymer",
        "other_or_unparseable",
    }
    assert sum(counts.values()) == cls["classified_entries_count"] == 1012
    assert cls["subtype_sum_matches_input"] is True
    raw_sf_path = VAULT_WORK / "structural_filter_results.json"
    if raw_sf_path.is_file():
        raw_sf = json.loads(raw_sf_path.read_text(encoding="utf-8"))["entries"]
        raw_lini = sum(
            1
            for entry in raw_sf
            if entry.get("reason") == "ligand_instance_not_one"
        )
        assert raw_lini == sum(counts.values()) == 1012
    assert counts["symmetric_homomultimer"] == 128
    assert counts["same_chain_or_asymmetric_pockets"] == 61
    assert counts["multi_ligand_heterogeneous_nonpolymer"] == 823
    assert counts["other_or_unparseable"] == 0
    for subtype in (
        "symmetric_homomultimer",
        "same_chain_or_asymmetric_pockets",
        "multi_ligand_heterogeneous_nonpolymer",
    ):
        assert cls["subtype_examples"][subtype]

    # Remaining undownloaded metadata feasibility.
    und = exp["undownloaded_366_metadata_feasibility"]
    assert und["remaining_undownloaded_count"] == 366
    assert und["selection_requested"] == 2800
    assert und["selection_matches_sorted_top_by_resolution_rfree_pdb_id"] is True
    assert und["downloads_executed_this_analysis"] == 0
    assert "METADATA_RATE_ESTIMATE_ONLY_NOT_EXACT" in und["estimate_label"]
    assert und["prefilter_entries_with_passing_ligand"] == 3166

    # Symmetric homomultimer rescue hypothesis.
    rescue = exp["symmetric_homomultimer_rescue"]
    assert rescue["hypothesis_sensitivity_only"] is True
    assert rescue["applied_to_stage1_evidence"] is False
    assert rescue["vault_sealed"] is False
    rs = rescue["rescue_summary"]
    assert rs["posebusters_version"] == "0.3.1"
    assert rs["docking_or_inference_used"] is False
    assert rs["structural_pass_count"] == 88
    assert rs["posebusters_pass_count"] == 83
    assert rescue["leakage_against_prior_g4"]["lit_scan_status"] == "COMPLETED"
    assert rescue["leakage_against_prior_g4"]["lit_scan_summary"][
        "n_lit_rows_scanned"
    ] == 1565523
    net = rescue["net_clean_gain_vs_frozen"]
    assert net["default_fident_strict_stage1_artifact"][
        "rescue_post_lit_clean_count"
    ] == 0
    assert net["seq_id_mode_short"]["rescue_post_lit_clean_count"] == 2
    assert net["global_pairwise_verified"]["rescue_post_lit_clean_count"] == 1
    assert net["seq_id_mode_short"]["net_clean_gain_count"] == 2
    assert net["seq_id_mode_short"]["union_clean_after_rescue_count"] == 91
    assert net["global_pairwise_verified"]["union_clean_after_rescue_count"] == 83
    assert net["default_fident_strict_stage1_artifact"][
        "rescue_post_lit_clean_status"
    ] == "MEASURED"
    overlap = rescue["overlap_with_existing_772_pb_pass_and_clean_sets"]
    assert overlap["existing_772_pb_pass_pdb_ids_intersection_with_rescue_pb_pass"] == 0
    assert overlap["exact_ligand_overlap_with_existing_772_pb_pass_count"] >= 0
    assert overlap["local_full_chain_sequence_overlap_with_existing_772_pb_pass_count"] >= 0

    # Unified span coverage contract-change sensitivity (not applied).
    unified = exp["unified_span_coverage_sensitivity"]
    assert unified["applied_to_stage1_evidence"] is False
    assert "NOT_APPLIED_TO_STAGE1" in unified["label"]
    table = {
        row["definition"]: row
        for row in unified["self_cluster_sensitivity"]["table"]
    }
    assert table["A_local_fident_ge_0.30_unconstrained_coverage"][
        "cluster_count"
    ] == 58
    assert table[
        "B_unified_full_chain_span_coverage_ge_0.80_fident_ge_0.30"
    ]["cluster_count"] == 225
    assert table[
        "B_unified_full_chain_span_coverage_ge_0.80_fident_ge_0.30"
    ]["largest_cluster"] == 68
    us = unified["unified_span_sequence_sensitivity"]
    assert us["unified_span_full_chain_rejected_queries"] == 581
    assert us["local_fident_full_chain_rejected_queries"] == 702
    assert us["applied_to_stage1_evidence"] is False

    # G4 exclusion pool scope sensitivity (contract-change only).
    g4 = exp["g4_exclusion_scope_sensitivity"]
    assert g4["applied_to_stage1_evidence"] is False
    assert g4["contract_change_sensitivity"] is True
    assert set(g4["scopes"]) == {
        "full_raw_g4_pool",
        "verified_455_pdb_ids",
        "clean_71_groups",
    }
    full_scope = g4["scopes"]["full_raw_g4_pool"]
    assert full_scope["scope_counts"]["pdb_ids"] == 17075
    assert all(
        value is True
        for value in full_scope["modified_leakage_recompute"][
            "full_scope_reproduces_frozen_counts"
        ].values()
    )
    assert full_scope["modified_leakage_recompute"][
        "net_clean_gain_vs_frozen"
    ]["default_fident_strict_stage1_artifact"]["net_clean_gain_count"] == 0
    verified_scope = g4["scopes"]["verified_455_pdb_ids"]
    clean_scope = g4["scopes"]["clean_71_groups"]
    assert verified_scope["scope_counts"]["pdb_ids"] == 455
    assert clean_scope["scope_counts"]["pdb_ids"] == 79
    assert verified_scope["modified_leakage_recompute"][
        "net_clean_gain_vs_frozen"
    ]["default_fident_strict_stage1_artifact"]["net_clean_gain_count"] == 11
    assert verified_scope["modified_leakage_recompute"][
        "net_clean_gain_vs_frozen"
    ]["global_pairwise_verified"]["net_clean_gain_count"] == 40
    assert clean_scope["modified_leakage_recompute"][
        "net_clean_gain_vs_frozen"
    ]["seq_id_mode_short"]["net_clean_gain_count"] == 27
    assert "G4" in md and "symmetric" in md.lower()
    assert "BLOCKED" in md


def test_pipeline_avoids_old_derived_summary_reads_and_hardcoded_outcome_tables():
    src = PIPELINE_PATH.read_text(encoding="utf-8")
    for forbidden_name in (
        "final_summary.json",
        "leakage_analysis2.json",
        "global_clean.json",
        "leakage_short_mode.json",
    ):
        assert forbidden_name not in src
    # Core dynamic functions exist and are exported.
    p = _load_pipeline()
    for name in (
        "summarize_g6_counts_from_raw",
        "build_g6_evidence",
        "build_g6_expansion_feasibility",
        "write_g6_evidence",
        "write_g6_expansion_feasibility",
        "compute_leakage_components",
        "compute_leakage_modes",
        "compute_binding_site_reference_status",
        "audit_zero_run_counters",
        "classify_ligand_instance_not_one_mmcif",
        "posebusters_check_one_candidate",
        "run_symmetric_homomultimer_rescue",
        "compute_g4_exclusion_scope_sensitivity",
    ):
        assert hasattr(p, name), name
