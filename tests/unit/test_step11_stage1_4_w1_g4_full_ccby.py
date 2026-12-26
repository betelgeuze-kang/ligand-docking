"""Step 11 Stage 1.4 W1 G4 full BindingDB CC BY 4.0 + qaln/taln audit tests."""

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
import step11_stage1_4_g4_full_ccby_audit as m  # noqa: E402


def test_zero_torch_import_of_stage_1_4_script():
    probe = (
        "import sys; sys.modules['torch'] = None; "
        f"sys.path.insert(0, r'{SCRIPT_DIR}'); "
        "import step11_stage1_4_g4_full_ccby_audit as m; "
        "assert m.SCHEMA_ID == 'betelgeuze.step11_stage1_4_w1_g4_full_ccby_audit/1.0.0'; "
        "assert m.STAGE == 'STEP11_STAGE1_4_RESEARCH_DISCOVERY'; "
        "assert all(v is False for v in m.CLAIM_FLAGS.values()); "
        "print('zero_torch_stage14_ok')"
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "zero_torch_stage14_ok"


def test_strict_ccby_raw_source_whitelist_synthetic_rows():
    accepted = [
        "Curated from the literature by BindingDB",
        "  Curated from the literature by BindingDB  ",
    ]
    for raw in accepted:
        assert m.is_direct_bindingdb_ccby_raw_source(raw) is True
        res = m.classify_raw_source_whitelist(raw)
        assert res["accepted"] is True
        assert res["canonical"] == "BindingDB"
    rejected = [
        "ChEMBL",
        "PubChem",
        "US Patent",
        "Patents",
        "PDSP Ki",
        "Taylor Research Group, UCSD",
        "CSAR",
        "D3R",
        "WIPO",
        "Covid-19",
        "ITC",
        "HostGuest",
        "BindingDB",
        "Unknown source",
        "",
        "   ",
        None,
    ]
    for raw in rejected:
        assert m.is_direct_bindingdb_ccby_raw_source(raw) is False, raw
        res = m.classify_raw_source_whitelist(raw)
        assert res["accepted"] is False, raw
        assert res["canonical"] is None
        assert res["reason"] in {
            "blank_raw_source",
            "not_direct_bindingdb_ccby_4_0",
        }


def test_qaln_taln_length_validation_and_gap_contact_identity():
    good = [
        {
            "query": "cseq_a",
            "target": "pseq_b",
            "fident": 1.0,
            "alnlen": 5,
            "qlen": 4,
            "tlen": 5,
            "qstart": 1,
            "qend": 4,
            "tstart": 1,
            "tend": 5,
            "evalue": 1e-5,
            "bits": 20.0,
            "qseq": "A-CDE",
            "tseq": "ABCDE",
        }
    ]
    res = m.validate_qaln_taln_hits(good)
    assert res["all_hits_valid"] is True
    assert res["hits_checked"] == 1
    # Gap handling: qpos advances only on non-gap query columns.
    hit = good[0]
    assert m.qaln_contact_identity(hit, [0, 1, 2]) == pytest.approx(1.0)
    assert m.qaln_contact_identity(hit, [0]) == pytest.approx(1.0)
    # Contact at query position 3 maps to target index 3 (D/D) after gap skip.
    assert m.qaln_contact_identity(hit, [3]) == pytest.approx(1.0)
    # Mismatch / X / target gap:
    bad_id = {
        **hit,
        "qseq": "A-CXE",
        "tseq": "ABCDD",
    }
    # pos0 A/A match; pos1 q '-' skip; pos2 C/C match; pos3 X -> excluded;
    # pos4 E/D mismatch (contact set indices 0..3 -> 2/4)
    assert m.qaln_contact_identity(bad_id, [0, 1, 2, 3]) == pytest.approx(0.5)
    # Unequal qaln/taln lengths fail closed.
    bad = [{**hit, "qseq": "A-CDE", "tseq": "ABCD"}]
    with pytest.raises(ValueError):
        m.validate_qaln_taln_hits(bad)
    # Length mismatch vs alnlen fails closed.
    bad2 = [{**good[0], "alnlen": 6}]
    with pytest.raises(ValueError):
        m.validate_qaln_taln_hits(bad2)
    # Missing alignment strings fail closed.
    bad3 = [{k: v for k, v in good[0].items() if k not in {"qseq", "tseq"}}]
    with pytest.raises(ValueError):
        m.validate_qaln_taln_hits(bad3)
    with pytest.raises(ValueError):
        m.qaln_contact_identity({**hit, "qseq": "A-CDE", "tseq": "ABCD"}, [0, 1])


def _evidence_paths():
    return (
        ROOT
        / "benchmarks/docking_search_v2/evidence/step11_stage1_4_w1_g4_full_ccby_audit.json",
        ROOT
        / "benchmarks/docking_search_v2/evidence/step11_stage1_4_w1_g4_full_ccby_audit.md",
    )


def test_stage1_4_evidence_schema_qaln_71_to_18_and_funnel():
    ev_path, md_path = _evidence_paths()
    if not ev_path.is_file():
        pytest.skip("Stage 1.4 evidence JSON not generated yet")
    ev = json.loads(ev_path.read_text(encoding="utf-8"))
    assert ev["schema_id"] == "betelgeuze.step11_stage1_4_w1_g4_full_ccby_audit/1.0.0"
    assert ev["stage"] == "STEP11_STAGE1_4_RESEARCH_DISCOVERY"
    assert ev["base_commit"] == "98ab9c4bdcb9276d7cfda22d7efcdfd9fb977c20"
    assert ev["branch"] == "w1/step11-stage1-4-g4-full-ccby"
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
    assert z["model_training_runs"] == 0
    assert z["sealed_r5_docking_runs"] == 0
    assert z["sealed_r5_scoring_runs"] == 0
    assert z["sealed_r5_rmsd_evaluations"] == 0
    assert z["vault_sealing_runs"] == 0
    assert z["locked_v1_exists"] is False
    assert z["restricted_data_ingested"] == 0
    assert z["restricted_archives_downloaded"] == 0
    assert z["http_concurrent_workers_max_used"] <= 2
    assert z["cpu_threads_max_used"] <= 5

    q = ev["pr653_qaln_taln_precision_dissection"]
    assert q["validation"]["all_hits_valid"] is True
    assert q["validation"]["all_len_qaln_eq_taln_eq_alnlen"] is True
    assert q["legacy_qseq_cache_rejected"]["legacy_total_hits"] == 3369
    assert (
        q["legacy_qseq_cache_rejected"][
            "legacy_hits_failing_qaln_taln_length_validation"
        ]
        == 3324
    )
    rep = q["reproduction"]
    assert rep["qaln_total_hits"] == 3369
    assert rep["groups_total"] == 328
    assert rep["binding_site_ge_0.40_groups_total"] == 296
    assert rep["legacy_71_clean_group_count"] == 71
    assert rep["legacy_71_clean_newly_flagged_under_qaln_taln"] == 53
    assert rep["clean_groups_remaining_under_qaln_taln"] == 18
    assert rep["reproduces_pr653_counts"] is True
    newly = q["newly_flagged_53_details"]
    assert len(newly) == 53
    assert len({d["group_id"] for d in newly}) == 53
    for d in newly:
        for field in (
            "group_id",
            "tier_conditions",
            "assay_type",
            "ligand_inchikey",
            "max_binding_site_identity",
        ):
            assert field in d
        assert d["max_binding_site_identity"] >= 0.40
        hit = d["qualifying_hit"]
        for field in (
            "fident",
            "alnlen",
            "prior_target_sequence_hash",
            "prior_cohorts",
            "candidate_contact_set_pdb_ids",
        ):
            assert field in hit
    rem = q["remaining_clean_summary"]
    assert rem["clean_group_count"] == 18
    assert rem["tier_a_strict_counts"] == {"Kd": 0, "Ki": 3}
    assert rem["tier_b_relaxed_counts"] == {"Kd": 8, "Ki": 7}
    assert rem["split_counts_using_stage1_1_v2_manifest"] == {
        "train": 2,
        "dev": 7,
        "calibration": 1,
        "independent_eval": 8,
    }
    assert rem["tier_a_strict_split_counts_using_stage1_1_v2_manifest"] == {
        "independent_eval|Ki": 3
    }
    corr = ev["stage1_3_wording_correction"]
    assert corr["corrected_korean_wording"] == "현재 동결 기준 및 조사된 복구 시나리오에서 하한 미달"
    assert "not under any possible rule revision" in corr[
        "corrected_english_explanation"
    ]
    assert corr["old_statement_quote"]
    assert corr["overbroad_implication_retracted"]

    raw = ev["bindingdb_full_archive_audit"]
    assert raw["raw_rows_total"] == 3247008
    assert raw["direct_whitelist_rows"] == 93088
    assert raw["rejected_rows_total"] == 3153920
    assert raw["raw_source_counts"] == {
        "CSAR": 818,
        "ChEMBL": 1658234,
        "Curated from the literature by BindingDB": 93088,
        "D3R": 2990,
        "PDSP Ki": 27715,
        "PubChem": 102553,
        "Taylor Research Group, UCSD": 274,
        "US Patent": 1351383,
        "WIPO": 9953,
    }
    assert sum(raw["rejected_source_counts"].values()) == 3153920
    assert raw["download"]["archive_bytes"] == 594896669
    assert raw["download"]["md5_matches_sidecar"] is True
    assert raw["download"]["archive_md5"] == "e7742cf2bb73e7febe4430f7bc2f2d3e"
    assert (
        raw["download"]["archive_sha256"]
        == "35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c"
    )
    assert raw["direct_rows_only_work_file"]["contains_restricted_rows"] is False

    fc = ev["full_ccby_funnel"]["funnel_counts"]
    assert fc["raw_bindingdb_all_rows"] == 3247008
    assert fc["direct_ccby_whitelist_rows"] == 93088
    assert fc["rejected_non_direct_rows"] == 3153920
    assert fc["valid_pdb_id_rows"] == 6805
    assert fc["empty_2d_no_pdb_rows"] == 86283
    assert fc["malformed_pdb_rows"] == 0
    assert fc["rows_with_numeric_kd_or_ki"] == 2625
    assert fc["numeric_endpoints_on_valid_pdb_rows"] == 2628
    assert fc["candidate_endpoints_after_stage1_strict_rules_and_rdkit"] == 2628
    assert fc["unique_candidate_pdb_ids"] == 11983
    lm = ev["full_ccby_funnel"]["ligand_match"]["summary"]
    assert lm["records_with_ligand_match"] == 2617
    assert lm["records_without_ligand_match"] == 11
    assert lm["pdb_occurrences_metadata_missing"] == 26
    sv = ev["full_ccby_funnel"]["sequence_verification"]["summary"]
    assert sv["endpoint_records_with_verified_structure_metadata"] == 577
    assert sv["endpoint_records_no_verifying_sequence_match"] == 2040
    assert sv["verified_unique_pdb_count"] == 458
    mc = ev["full_ccby_funnel"]["mmcif_confirmation"]["summary"]
    assert mc["confirmed_records"] == 576
    assert mc["confirmed_unique_pdb_count"] == 455
    assert mc["unconfirmed_records"] == 1
    bs = ev["full_ccby_funnel"]["binding_site_contact_sets"]
    assert bs["target_sequence_count"] == 123
    assert bs["target_sequences_with_contact_sets"] == 116
    assert len(bs["target_sequences_without_contact_sets"]) == 7
    assert bs["total_contact_sets"] == 429
    ded = ev["full_ccby_funnel"]["dedup"]
    assert ded["input_confirmed_records"] == 576
    assert ded["kept_groups"] == 328
    assert ded["conflict_groups"] == 16
    assert ded["groups_total"] == 328
    assert ded["overlap_with_stage1_328_groups"] == 328
    assert ded["new_group_ids_vs_stage1_328"] == []
    leak = ev["full_ccby_funnel"]["prior_leakage_audit"]
    assert leak["clean_groups_count"] == 18
    assert leak["binding_site_identity_ge_0.40_groups_corrected_qaln_taln"] == 296
    assert leak["flag_reason_counts"] == {
        "binding_site_contact_set_missing_for_some_target_seq": 8,
        "binding_site_identity_ge_0.40": 296,
        "full_chain_identity_ge_0.30": 218,
        "ligand_exact_canonical_smiles_overlap": 57,
        "ligand_exact_inchikey_overlap": 57,
        "ligand_tanimoto_ge_0.85": 63,
        "lit_pcba_ligand_exact_canonical_smiles_overlap": 67,
        "lit_pcba_ligand_tanimoto_ge_0.85": 76,
        "pdb_id_overlap_raw_cell": 60,
        "pdb_id_overlap_verified": 22,
    }
    bs3d = ev["full_ccby_funnel"]["binding_site_3d_coverage"]
    assert bs3d["status"] == "PARTIAL_3D_SITE_UNVERIFIED"
    assert bs3d["candidate_target_sequence_count"] == 123
    assert bs3d["candidate_sequences_with_contact_sets"] == 116

    sp = ev["projected_unified_splits_and_governance"]
    assert sp["projected_clean_group_count"] == 18
    assert sp["projected_component_count"] == 9
    assert sp["assign_actual_counts"] == {
        "train": 9,
        "dev": 3,
        "calibration": 0,
        "independent_eval": 6,
    }
    assert sp["projected_tier_a_unique_group_counts"] == {"Kd": 0, "Ki": 3}
    assert sp["projected_tier_a_independent_eval_counts"] == {"Kd": 0, "Ki": 2}
    v = sp["governance_verifier"]
    assert v["pass"] is True
    assert v["violations"] == []
    assert v["unique_group_count"] == 18
    assert v["unique_counts_by_split"] == {
        "train": 9,
        "dev": 3,
        "calibration": 0,
        "independent_eval": 6,
    }
    assert v["unique_tier_a_eval_counts"] == {"Kd": 0, "Ki": 2}
    assert len(v["records_split_digest_sha256"]) == 64
    assert len(v["records_content_digest_sha256"]) == 64
    gate = ev["g4_promotion_gate"]
    assert gate["G4_TIER_A_STRICT"] == "BLOCKED"
    assert gate["G4_TIER_A_STRICT_PASS"] is False
    assert gate["failed_checks"] == [
        "binding_site_coverage_not_verified_3d_complete",
        "tier_a_eval_min_n_not_met",
    ]
    assert gate["binding_site_3d_coverage_status"] == "PARTIAL_3D_SITE_UNVERIFIED"
    assert gate["checks"]["license_cleared"] is True
    assert gate["checks"]["mmseqs_attestation_ok"] is True
    assert gate["checks"]["unified_split_audit_pass"] is True
    hyp = ev["g4_gate_if_binding_site_3d_later_verified"]
    assert hyp["clearly_labeled_hypothetical_not_authorized"] is True
    assert hyp["G4_TIER_A_STRICT"] == "BLOCKED"
    assert hyp["failed_checks"] == ["tier_a_eval_min_n_not_met"]
    assert ev["g4_gate_sensitivity_diagnostic"]["official_promotion_authorized"] is False
    assert ev["g4_gate_sensitivity_diagnostic"]["official_verdict"] == "BLOCKED"
    assert ev["n_ge_200_verdict"]["n_ge_200_met"] is False
    assert ev["n_ge_200_verdict"]["max_tier_a_eval_count"] == 2
    base = ev["net_new_vs_stage1_baseline"]["stage1_articles_legacy_baseline_71_clean"]
    assert base["clean_groups"] == 71
    assert base["tier_a_strict_unique_group_counts"] == {"Kd": 5, "Ki": 33}
    assert base["tier_a_strict_independent_eval_counts"] == {"Kd": 1, "Ki": 4}
    assert ev["net_new_vs_stage1_baseline"]["stage1_articles_corrected_qaln_taln_18_clean"]["clean_groups"] == 18
    http = ev["http_download_and_resource_summary"]
    assert http["total_stage1_4_download_bytes_estimate"] < 15 * 1024**3
    assert http["within_15gib_download_budget"] is True
    assert http["disk_free_ge_50gib"] is True
    assert http["concurrent_http_workers_max_used"] <= 2
    assert http["restricted_archives_downloaded"] == []
    assert ev["limitations_and_unknowns"]

    assert ev_path.stat().st_size < 2_000_000
    assert md_path.is_file() and md_path.stat().st_size < 2_000_000
    md = md_path.read_text(encoding="utf-8")
    assert "71→18" in md
    assert "현재 동결 기준 및 조사된 복구 시나리오에서 하한 미달" in md
    assert "N>=200" in md
    assert "PARTIAL_3D_SITE_UNVERIFIED" in md
    # Optional persistent work files: verify hash references if present.
    for name in ("candidate_deduped_full", "full_funnel_expanded"):
        info = ev["work_artifacts"][name]
        if info.get("exists") and Path(info["path"]).is_file():
            assert info["sha256"] == m.sha256_file(Path(info["path"]))
            assert info["bytes"] == Path(info["path"]).stat().st_size


def test_pr654_t1_frozen_rcsb_cache_prefers_v2_over_trailing_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #654 Thread 1: legacy frozen chunks must not overwrite v2 chunks."""
    frozen_root = tmp_path / "frozen_cache"
    full_dir = frozen_root / "rcsb_full_candidate"
    full_dir.mkdir(parents=True)
    v2_payload = {
        "requested_ids": ["1abc"],
        "returned_count": 1,
        "entries": {"1abc": {"rcsb_id": "1ABC", "marker": "v2"}},
        "cache_provenance": {
            "schema_version": m.RCSB_CHUNK_NORMALIZATION_SCHEMA_VERSION,
            "query_sha256": "b" * 64,
            "with_sequences": True,
            "requested_ids": ["1abc"],
        },
    }
    legacy_payload = {
        "requested_ids": ["1abc"],
        "returned_count": 1,
        "entries": {"1abc": {"rcsb_id": "1ABC", "marker": "legacy"}},
    }
    assert m._is_v2_provenance_rcsb_chunk(v2_payload) is True
    assert m._is_v2_provenance_rcsb_chunk(legacy_payload) is False
    for mutation in (
        {"schema_version": "betelgeuze.rcsb_graphql_chunk/v1_legacy"},
        {"query_sha256": "not-a-sha"},
        {"query_sha256": "B" * 64},
        {"with_sequences": 1},
        {"requested_ids": "1abc"},
    ):
        bad = json.loads(json.dumps(v2_payload))
        bad["cache_provenance"].update(mutation)
        assert m._is_v2_provenance_rcsb_chunk(bad) is False, mutation

    (full_dir / "chunk_00000000000000000001.json").write_text(
        json.dumps(v2_payload), encoding="utf-8"
    )
    (full_dir / "chunk_zzzzzzzzzzzzzzzzzzzz.json").write_text(
        json.dumps(legacy_payload), encoding="utf-8"
    )
    monkeypatch.setattr(m, "FROZEN_CACHE", frozen_root)
    entries, file_count, tree_sha = m._load_frozen_rcsb_cache(
        "rcsb_full_candidate"
    )
    assert entries == {"1abc": {"rcsb_id": "1ABC", "marker": "v2"}}
    assert file_count == 2
    assert len(tree_sha) == 64

    # All-legacy frozen cache keeps legacy fallback for compatibility.
    legacy_dir = frozen_root / "rsrc_light_candidate"
    legacy_dir.mkdir()
    (legacy_dir / "chunk_zzzzzzzzzzzzzzzzzzzz.json").write_text(
        json.dumps(legacy_payload), encoding="utf-8"
    )
    legacy_entries, legacy_count, _ = m._load_frozen_rcsb_cache(
        "rsrc_light_candidate"
    )
    assert legacy_entries == legacy_payload["entries"]
    assert legacy_count == 1


def test_pr654_t2_run_mmseqs_qaln_search_binds_cache_to_fasta_and_params(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #654 Thread 2: stale MMseqs2 outputs are discarded and rerun."""
    stage_dir = tmp_path / "mmseqs_stage"
    fake_bin = tmp_path / "mmseqs_fake"
    fake_bin.write_text("#!/bin/false\n", encoding="utf-8")
    monkeypatch.setattr(m, "MMSEQS_BIN", fake_bin)
    run_calls: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: object):
        run_calls.append(list(cmd))
        out_path = Path(cmd[4])
        out_path.write_text(
            f"hit-batch-{len(run_calls)}\n", encoding="utf-8"
        )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(m.subprocess, "run", fake_run)

    query = {"q1": "AAAA", "q2": "CCCC"}
    targets = {"t1": "AAAA"}
    base_kwargs = {
        "stage_name": "pr654_stage",
        "min_seq_id": 0.0,
        "evalue": 10.0,
        "max_seqs": 200,
        "with_alignment": True,
    }
    expected_format = (
        "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,"
        "evalue,bits,qaln,taln"
    )

    first = m.run_mmseqs_qaln_search(
        stage_dir, query, targets, **base_kwargs
    )
    assert len(run_calls) == 1
    meta = first["meta"]
    assert meta["query_fasta_sha256"] == m.sha256_text(
        m._render_mmseqs_fasta(query, "cseq")
    )
    assert meta["target_fasta_sha256"] == m.sha256_text(
        m._render_mmseqs_fasta(targets, "pseq")
    )
    assert meta["min_seq_id"] == 0.0
    assert meta["evalue"] == 10.0
    assert meta["max_seqs"] == 200
    assert meta["with_alignment"] is True
    assert meta["format_output"] == expected_format
    assert meta["output_sha256"] == m.sha256_file(stage_dir / "search.m8")

    # Identical inputs/params reuse the verified cache.
    second = m.run_mmseqs_qaln_search(
        stage_dir, query, targets, **base_kwargs
    )
    assert len(run_calls) == 1
    assert second["output_sha256"] == first["output_sha256"]

    # (a) target_seqs change invalidates the cache.
    expanded_targets = {**targets, "t2": "GGGG"}
    third = m.run_mmseqs_qaln_search(
        stage_dir, query, expanded_targets, **base_kwargs
    )
    assert len(run_calls) == 2
    assert third["meta"]["target_count"] == 2
    assert (
        third["meta"]["target_fasta_sha256"]
        != first["meta"]["target_fasta_sha256"]
    )
    assert ">pseq_t2" in (stage_dir / "target.fasta").read_text(
        encoding="utf-8"
    )

    # (b) evalue or min_seq_id change invalidates the cache.
    evalue_kwargs = {**base_kwargs, "evalue": 1e-5}
    fourth = m.run_mmseqs_qaln_search(
        stage_dir, query, expanded_targets, **evalue_kwargs
    )
    assert len(run_calls) == 3
    assert fourth["meta"]["evalue"] == 1e-5
    m.run_mmseqs_qaln_search(
        stage_dir, query, expanded_targets, **evalue_kwargs
    )
    assert len(run_calls) == 3
    minid_kwargs = {**evalue_kwargs, "min_seq_id": 0.5}
    fifth = m.run_mmseqs_qaln_search(
        stage_dir, query, expanded_targets, **minid_kwargs
    )
    assert len(run_calls) == 4
    assert fifth["meta"]["min_seq_id"] == 0.5

    # (c) Missing meta parameters/hashes force fail-closed rerun + repair.
    meta_path = stage_dir / "meta.json"
    required_meta_keys = (
        "query_fasta_sha256",
        "target_fasta_sha256",
        "min_seq_id",
        "evalue",
        "max_seqs",
        "with_alignment",
        "format_output",
        "output_sha256",
    )
    for missing_key in required_meta_keys:
        current_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        corrupted = dict(current_meta)
        corrupted.pop(missing_key)
        meta_path.write_text(json.dumps(corrupted), encoding="utf-8")
        runs_before = len(run_calls)
        repaired = m.run_mmseqs_qaln_search(
            stage_dir, query, expanded_targets, **minid_kwargs
        )
        assert len(run_calls) == runs_before + 1, missing_key
        for key in required_meta_keys:
            assert key in repaired["meta"], (missing_key, key)

    # Stale FASTA / output bytes on disk also force a rerun.
    (stage_dir / "target.fasta").write_text(
        ">pseq_t1\nXXXX\n", encoding="utf-8"
    )
    runs_before = len(run_calls)
    m.run_mmseqs_qaln_search(
        stage_dir, query, expanded_targets, **minid_kwargs
    )
    assert len(run_calls) == runs_before + 1
    (stage_dir / "search.m8").write_text("tampered\n", encoding="utf-8")
    runs_before = len(run_calls)
    m.run_mmseqs_qaln_search(
        stage_dir, query, expanded_targets, **minid_kwargs
    )
    assert len(run_calls) == runs_before + 1
