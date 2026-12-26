"""Step 11 Stage 1.5 W1 raw R3.5/smina inventory + RR7 join tests."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_DIR = ROOT / "benchmarks" / "docking_search_v2"
sys.path.insert(0, str(SCRIPT_DIR))
import step11_stage1_5_r35_raw_inventory as m  # noqa: E402

EVIDENCE_JSON = (
    ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_5_w1_r35_raw_map.json"
)
EVIDENCE_MD = (
    ROOT / "benchmarks/docking_search_v2/evidence/step11_stage1_5_w1_r35_raw_map.md"
)


@lru_cache(maxsize=1)
def _evidence():
    if not EVIDENCE_JSON.is_file():
        pytest.skip("Stage 1.5 evidence JSON not generated yet")
    return json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _canonical():
    ev = _evidence()
    p = Path(ev["canonical_dataset"]["path"])
    if not p.is_file():
        pytest.skip("Stage 1.5 canonical dataset not present")
    return json.loads(p.read_text(encoding="utf-8"))


def test_zero_torch_import_of_stage_1_5_script():
    probe = (
        "import sys; sys.modules['torch'] = None; "
        f"sys.path.insert(0, r'{SCRIPT_DIR}'); "
        "import step11_stage1_5_r35_raw_inventory as m; "
        "assert m.SCHEMA_ID == 'betelgeuze.step11_stage1_5_w1_r35_raw_map/1.0.0'; "
        "assert m.STAGE == 'STEP11_STAGE1_5_RESEARCH_DISCOVERY'; "
        "assert m.VERSION == 'v0.13.0-beta'; "
        "assert all(v is False for v in m.CLAIM_FLAGS.values()); "
        "print('zero_torch_stage15_ok')"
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
    assert proc.stdout.strip() == "zero_torch_stage15_ok"


def test_normalization_and_join_behavior_synthetic():
    assert m.normalize_pdb_id(" 5SAK ") == "5sak"
    assert m.normalize_pdb_id("1a30") == "1a30"
    for bad in ("5SA", "5SAKX", "", None, 123):
        with pytest.raises(ValueError):
            m.normalize_pdb_id(bad)
    assert m.normalize_case_id(" 5SAK_ZRY ") == "5sak_zry"
    for bad in ("", "   ", None):
        with pytest.raises(ValueError):
            m.normalize_case_id(bad)
    assert m.normalize_join_key("5SAK", "5SAK_ZRY") == ("5sak", "5sak_zry")
    # Synthetic r35 row (no case_id) + smina row (case_id suffix) joined via
    # cohort manifest case_id mapping.
    manifest_case = {"5sak": "5SAK_ZRY"}
    r35_row = {"pdb_id": "5SAK", "configs": {"R3.5-MC-B0": {"top1_rmsd": 1.2, "pb_valid_and_le2": True, "pb_chem_valid": True}}}
    smina_row = {"pdb_id": "5SAK", "case_id": "5SAK_ZRY", "top1_rmsd": 1.4, "pb_valid_and_le2": True, "pb_chem_valid": True}
    pdb = m.normalize_pdb_id(r35_row["pdb_id"])
    r_case = m.normalize_case_id(manifest_case.get(pdb, r35_row["pdb_id"]))
    s_case = m.normalize_case_id(smina_row["case_id"])
    assert m.normalize_join_key(pdb, r_case) == m.normalize_join_key(pdb, s_case)
    assert m._extract_r35_metrics(r35_row)["pb_valid_and_le2"] is True
    assert m._extract_smina_metrics(smina_row)["top1_rmsd_le_2_0"] is True


def test_fail_closed_raw_predictions_missing_handling():
    assert m.classify_availability(True, True) == "PAIRED_AVAILABLE"
    assert m.classify_availability(True, False) == "BETELGEUZE_ONLY"
    assert m.classify_availability(False, False) == "RAW_PREDICTIONS_MISSING"
    # smina-only is not an allowed paired status; fail closed.
    assert m.classify_availability(False, True) == "RAW_PREDICTIONS_MISSING"
    # Missing raw is conserved only when vault denominator intact and raw empty.
    res = m.verify_denominator_conservation(
        cohort_label="CASF-2016",
        expected_n=285,
        vault_pdb_ids=[f"{i:04d}" for i in range(285)],
        raw_case_pdb_ids=[],
        availability_status="RAW_PREDICTIONS_MISSING",
    )
    assert res["conserved"] is True
    res_bad = m.verify_denominator_conservation(
        cohort_label="CASF-2016",
        expected_n=285,
        vault_pdb_ids=[f"{i:04d}" for i in range(285)],
        raw_case_pdb_ids=["0000"],
        availability_status="RAW_PREDICTIONS_MISSING",
    )
    assert res_bad["conserved"] is False
    ev = _evidence()
    for label in ("CASF-2016", "LIT-PCBA"):
        inv = ev["cohort_inventory"][label]
        assert inv["availability_status"] == "RAW_PREDICTIONS_MISSING"
        assert inv["raw_metrics_summary"]["betelgeuze_r35"] is None
        assert inv["raw_metrics_summary"]["smina"] is None
        assert inv["denominator_conservation"]["raw_case_count"] == 0
        assert inv["denominator_conservation"]["conserved"] is True
        assert len(inv["searched_paths"]) >= 10
        assert all("path" in sp and "exists" in sp for sp in inv["searched_paths"])
    canon = _canonical()
    for row in canon["cases"]:
        if row["availability_status"] == "RAW_PREDICTIONS_MISSING":
            assert row["raw_metrics"] is None
            assert row["searched_paths"]
    casf = ev["cohort_inventory"]["CASF-2016"]
    assert casf["partial_raw_artifacts"]["waveA_25_case_raw"]["n_raw_cases"] == 25
    assert casf["partial_raw_artifacts"]["wave10B_summary"]["n_scoring_ok"] == 283
    lit = ev["cohort_inventory"]["LIT-PCBA"]
    assert lit["partial_raw_artifacts"]["n_targets"] == 10
    assert lit["partial_raw_artifacts"]["n_reduced_targets"] == 5


def test_unknown_isolation_no_clean_contamination():
    assert m.partition_rr7_stratum(True, True) == "UNKNOWN_SEPARATE"
    assert m.partition_rr7_stratum(True, False) == "UNKNOWN_SEPARATE"
    assert m.partition_rr7_stratum(False, True) == "BB_OVERLAP"
    assert m.partition_rr7_stratum(False, False) == "BB_CLEAN"
    ev = _evidence()
    rr7 = ev["rr7_overlap_join"]
    assert rr7["union_strata_counts"] == {
        "UNKNOWN_SEPARATE": 13,
        "BB_OVERLAP": 191,
        "BB_CLEAN": 611,
    }
    unk = rr7["unknown_pair_details"]
    assert unk["unknown_side_pairs"] == 15
    assert unk["failed_or_unclassified_pdbs_total"] == 17
    assert unk["eval_pdbs_with_unknown_pair_count"] == 13
    assert len(unk["eval_pdbs_with_unknown_pair_and_bb_overlap"]) == 5
    assert len(unk["eval_pdbs_with_unknown_pair_without_bb_overlap"]) == 8
    assert rr7["overlapping_flag_sensitivities"]["unknown_not_separated_clean_contamination_count"] == 8
    canon = _canonical()
    unknown_pdbs = set(unk["eval_pdbs_with_unknown_pair"])
    for row in canon["cases"]:
        if row["pdb_id_normalized"] in unknown_pdbs:
            assert row["rr7_flags"]["rr7_stratum"] == "UNKNOWN_SEPARATE"
            assert row["rr7_flags"]["has_unknown_pair"] is True
    # No UNKNOWN_SEPARATE PDB may appear as BB_CLEAN in any cohort row.
    for row in canon["cases"]:
        if row["rr7_flags"]["has_unknown_pair"]:
            assert row["rr7_flags"]["rr7_stratum"] == "UNKNOWN_SEPARATE"


def test_denominator_conservation_vs_benchmark_card():
    # Pure synthetic conservation checks.
    good = m.verify_denominator_conservation(
        cohort_label="CASF-85",
        expected_n=3,
        vault_pdb_ids=["1a30", "1abc", "2xyz"],
        raw_case_pdb_ids=["1A30", "1ABC", "2XYZ"],
        availability_status="PAIRED_AVAILABLE",
    )
    assert good["conserved"] is True
    dup = m.verify_denominator_conservation(
        cohort_label="CASF-85",
        expected_n=3,
        vault_pdb_ids=["1a30", "1abc", "2xyz"],
        raw_case_pdb_ids=["1a30", "1a30", "2xyz"],
        availability_status="PAIRED_AVAILABLE",
    )
    assert dup["conserved"] is False
    extra = m.verify_denominator_conservation(
        cohort_label="CASF-85",
        expected_n=3,
        vault_pdb_ids=["1a30", "1abc", "2xyz"],
        raw_case_pdb_ids=["1a30", "1abc", "2xyz", "3zzz"],
        availability_status="PAIRED_AVAILABLE",
    )
    assert extra["conserved"] is False
    ev = _evidence()
    expected = {
        "CASF-85": (85, 85),
        "CASF-2016": (285, 0),
        "PB-120": (120, 120),
        "PB-Unseen-100": (100, 100),
        "Sealed-R3": (180, 180),
        "Sealed-R4-Drug": (120, 120),
        "LIT-PCBA": (10, 0),
    }
    for label, (n, raw_n) in expected.items():
        inv = ev["cohort_inventory"][label]
        assert inv["n_card"] == n
        assert inv["vault_pdb_count"] == n
        assert inv["denominator_conservation"]["raw_case_count"] == raw_n
        assert inv["denominator_conservation"]["conserved"] is True
    card = ev["benchmark_card_verification"]
    assert card["all_available_cohort_checks_match"] is True
    assert len(card["checks"]) >= 60
    assert all(ch["match"] for ch in card["checks"])
    assert ev["canonical_dataset"]["case_count"] == 900
    assert ev["canonical_dataset"]["cohort_case_counts"] == {
        "CASF-85": 85,
        "CASF-2016": 285,
        "PB-120": 120,
        "PB-Unseen-100": 100,
        "Sealed-R3": 180,
        "Sealed-R4-Drug": 120,
        "LIT-PCBA": 10,
    }


def test_raw_vs_card_headline_numbers_and_discrepancies():
    ev = _evidence()
    inv = ev["cohort_inventory"]
    def r35(label):
        return inv[label]["raw_metrics_summary"]["betelgeuze_r35"]
    def sm(label):
        return inv[label]["raw_metrics_summary"]["smina"]
    assert (r35("CASF-85")["pb_valid_and_le2"], sm("CASF-85")["pb_valid_and_le2"], r35("CASF-85")["best_pol_le2"], r35("CASF-85")["pb_chem_valid"]) == (45, 47, 70, 85)
    assert (r35("PB-120")["pb_valid_and_le2"], sm("PB-120")["pb_valid_and_le2"], r35("PB-120")["best_pol_le2"], r35("PB-120")["pb_chem_valid"]) == (86, 74, 106, 120)
    assert (r35("PB-Unseen-100")["pb_valid_and_le2"], sm("PB-Unseen-100")["pb_valid_and_le2"], r35("PB-Unseen-100")["best_pol_le2"], r35("PB-Unseen-100")["pb_chem_valid"]) == (55, 46, 76, 100)
    assert (r35("Sealed-R3")["pb_valid_and_le2"], sm("Sealed-R3")["pb_valid_and_le2"], r35("Sealed-R3")["best_pol_le2"], r35("Sealed-R3")["pb_chem_valid"]) == (87, 81, 136, 180)
    assert (r35("Sealed-R4-Drug")["pb_valid_and_le2"], sm("Sealed-R4-Drug")["pb_valid_and_le2"], r35("Sealed-R4-Drug")["pb_chem_valid"]) == (62, 47, 119)
    assert r35("CASF-85")["median_top1_rmsd"] == 1.9431
    assert sm("CASF-85")["median_top1_rmsd"] == 1.807
    assert r35("PB-120")["median_top1_rmsd"] == 1.2332
    assert sm("PB-120")["median_top1_rmsd"] == 1.4095
    assert r35("PB-Unseen-100")["median_top1_rmsd"] == 1.8064
    assert sm("PB-Unseen-100")["median_top1_rmsd"] == 2.0996
    assert r35("Sealed-R3")["median_top1_rmsd"] == 2.09
    assert sm("Sealed-R3")["median_top1_rmsd"] == 2.5255
    assert r35("Sealed-R4-Drug")["median_top1_rmsd"] == 1.8329
    assert sm("Sealed-R4-Drug")["median_top1_rmsd"] == 2.5619
    # Smina raw top1<=2 vs PB-Valid&<=2 metric-definition differences.
    assert sm("PB-120")["top1_rmsd_le_2_0"] == 75
    assert sm("PB-Unseen-100")["top1_rmsd_le_2_0"] == 47
    assert sm("Sealed-R4-Drug")["top1_rmsd_le_2_0"] == 51
    # Sealed-R4 paired/speed/timing checks.
    r4_checks = {c["check"]: c for c in ev["benchmark_card_verification"]["checks"]}
    assert r4_checks["Sealed-R4-Drug:paired_both"]["observed"] == 40
    assert r4_checks["Sealed-R4-Drug:paired_r35_only"]["observed"] == 22
    assert r4_checks["Sealed-R4-Drug:paired_smina_only"]["observed"] == 7
    assert r4_checks["Sealed-R4-Drug:paired_exact_two_sided_p"]["observed"] == 0.00813
    assert r4_checks["Sealed-R4-Drug:speed_ratio_mean_wall"]["observed"] == 4.0436
    # Pooled checks.
    assert r4_checks["All4Pooled:R3.5 PB-Valid&<=2A"]["observed"] == 273
    assert r4_checks["All4Pooled:smina PB-Valid&<=2A"]["observed"] == 248
    assert r4_checks["All4Pooled:Best-Pol<=2A"]["observed"] == 388
    assert r4_checks["DrugLike398:R3.5 PB-Valid&<=2A"]["observed"] == 253
    assert r4_checks["DrugLike398:smina PB-Valid&<=2A"]["observed"] == 229
    assert r4_checks["DrugLike398:Best-Pol<=2A"]["observed"] == 334
    assert r4_checks["DrugLike398:N"]["observed"] == 398
    # Explicit discrepancy notes.
    kinds = {d["kind"] for d in ev["benchmark_card_verification"]["discrepancies_and_notes"]}
    assert "metric_definition_top1_rmsd_vs_pb_valid_and_le2" in kinds
    assert "duplicate_alternate_config_conflict" in kinds
    assert "legacy_r3_eval_conflict" in kinds
    assert "invalid_first_attempt" in kinds
    assert "best_pol_field_absent" in kinds
    assert "raw_predictions_missing" in kinds


def test_rr7_exact_counts_and_join_invariants():
    ev = _evidence()
    rr7 = ev["rr7_overlap_join"]
    pc = rr7["pair_counts"]
    assert pc["span_pairs_total"] == 597
    assert pc["binding_binding_pairs"] == 570
    assert pc["unknown_side_pairs"] == 15
    assert pc["non_bb_non_unknown_pairs"] == 12
    assert pc["max_dir_contact_identity_ge_0_40_pairs"] == 519
    assert pc["strict_bidir_contact_identity_ge_0_40_pairs"] == 460
    assert pc["ligand_same_or_similar_pairs"] == 54
    assert pc["ligand_exact_inchikey_pairs"] == 52
    assert pc["ligand_exact_canonical_smiles_pairs"] == 52
    assert pc["ligand_ecfp4_ge_0_85_pairs"] == 54
    assert rr7["eval_union_pdb_count"] == 815
    assert rr7["unresolved_mapping_count"] == 0
    assert rr7["w2_exact_array_verification"]["all_exact_match"] is True
    expected_bb = {
        "CASF-2016": 40,
        "CASF-85": 15,
        "PB-120": 52,
        "PB-Unseen-100": 43,
        "Sealed-R3": 16,
        "Sealed-R4-Drug": 43,
        "LIT-PCBA": 2,
    }
    for label, exp in expected_bb.items():
        assert rr7["per_cohort"][label]["has_bb_overlap"] == exp
    assert rr7["union_counts"]["has_bb_overlap"] == 196
    assert rr7["union_counts"]["has_any_span_pair"] == 206
    assert rr7["union_counts"]["has_site_ge_040_maxdir"] == 187
    assert rr7["union_counts"]["has_site_ge_040_bidir"] == 167
    assert rr7["union_counts"]["has_ligand_similar"] == 42
    assert rr7["union_counts"]["has_unknown_pair"] == 13
    assert rr7["union_counts"]["has_non_bb_only_overlap"] == 2
    assert rr7["bb_clean_with_non_bb_only_overlap_count"] == 2
    assert rr7["bb_clean_without_non_bb_only_overlap_count"] == 609
    assert rr7["overlapping_flag_sensitivities"]["maxdir_vs_bidir"]["maxdir_true_bidir_false_pdbs"] == 20
    assert rr7["matched_train_pdb_ids_summary"]["empty_count"] == 609
    assert rr7["matched_train_pdb_ids_summary"]["nonempty_count"] == 206
    assert len(rr7["matched_train_pdb_ids_summary"]["per_pdb_hash_sha256"]) == 64
    canon = _canonical()
    assert canon["case_count"] == 900
    assert canon["rr7_pair_counts"] == pc
    # Canonical rows' flags match evidence per-cohort counts.
    for label in m.COHORT_ORDER:
        rows = [r for r in canon["cases"] if r["cohort"] == label]
        assert len(rows) == ev["cohort_inventory"][label]["n_card"]
        assert sum(1 for r in rows if r["rr7_flags"]["has_bb_overlap"]) == expected_bb[label]
        assert all(r["in_rr7_eval_scope"] is True for r in rows)
    # PB-120/PB-Unseen suffix case IDs joined correctly.
    pb120 = next(r for r in canon["cases"] if r["cohort"] == "PB-120" and r["pdb_id_normalized"] == "5sak")
    assert pb120["case_id_normalized"] == "5sak_zry"
    assert pb120["join_key"] == ["5sak", "5sak_zry"]
    assert pb120["raw_metrics"]["betelgeuze_r35"]["pb_valid_and_le2"] is True
    assert pb120["raw_metrics"]["smina"]["pb_valid_and_le2"] is True


def test_evidence_schema_claim_flags_and_canonical_integrity():
    ev = _evidence()
    assert ev["schema_id"] == "betelgeuze.step11_stage1_5_w1_r35_raw_map/1.0.0"
    assert ev["stage"] == "STEP11_STAGE1_5_RESEARCH_DISCOVERY"
    assert ev["version"] == "v0.13.0-beta"
    assert ev["base_commit"] == "2b09102eb7584894a54944a5f566873284a1dcc7"
    assert ev["branch"] == "w1/step11-stage1-5-r35-raw-map"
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
    assert z["new_docking_runs"] == 0
    assert z["new_scoring_runs"] == 0
    assert z["model_training_runs"] == 0
    assert z["model_retraining_runs"] == 0
    assert z["sealed_r5_vault_runs"] == 0
    assert z["sealed_r5_eval_runs"] == 0
    assert z["locked_v1_exists"] is False
    assert z["torch_imported_in_process"] is False
    assert z["zero_torch_runtime"] is True
    assert z["version"] == "v0.13.0-beta"
    assert z["G4_status"] == "BLOCKED"
    assert z["G6_status"] == "BLOCKED"
    assert z["STAGE2_TRAINING_AUTHORIZED"] is False
    assert z["cpu_threads_max_used"] <= 5
    assert z["network_requests"] == 0
    assert z["raw_per_case_blobs_in_git"] is False
    assert ev["canonical_dataset"]["claim_flags"] == ev["claim_flags"]
    assert ev["canonical_dataset"]["raw_per_case_blobs_in_git"] is False
    canon_path = Path(ev["canonical_dataset"]["path"])
    assert str(canon_path).startswith(
        "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/"
    )
    assert EVIDENCE_JSON.stat().st_size < 2_000_000
    assert EVIDENCE_MD.is_file() and EVIDENCE_MD.stat().st_size < 2_000_000
    md = EVIDENCE_MD.read_text(encoding="utf-8")
    assert "RAW_PREDICTIONS_MISSING" in md
    assert "UNKNOWN_SEPARATE" in md
    assert "BENCHMARK_CARD" in md
    assert "570" in md and "519" in md and "460" in md and "54" in md
    assert ev["limitations_and_unknowns"]


def test_local_canonical_dataset_integrity():
    ev = _evidence()
    canon = _canonical()
    canon_path = Path(ev["canonical_dataset"]["path"])
    if not canon_path.is_file():
        pytest.skip("Stage 1.5 canonical dataset not present")
    assert ev["canonical_dataset"]["sha256"] == m.sha256_file(canon_path)
    assert ev["canonical_dataset"]["bytes"] == canon_path.stat().st_size
    assert canon["claim_flags"] == ev["claim_flags"]
    assert canon["worker_commit_sha"] == ev["worker_commit_sha"]
    assert (
        canon["schema_id"]
        == "betelgeuze.step11_stage1_5_canonical_r35_rr7_cases/1.0.0"
    )
