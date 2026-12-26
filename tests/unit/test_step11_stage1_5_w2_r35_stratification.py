"""Step 11 Stage 1.5 W2 overlap-stratified R3.5 vs smina tests."""

from __future__ import annotations

import json
import hashlib
import math
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import step11_stage1_5_r35_stratification as audit  # noqa: E402

EVIDENCE_JSON = (
    ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step11_stage1_5_w2_r35_stratification.json"
)
EVIDENCE_MD = EVIDENCE_JSON.with_suffix(".md")
SUMMARY_JSON = (
    ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step11_stage1_5_r35_overlap_summary.json"
)
SUMMARY_MD = SUMMARY_JSON.with_suffix(".md")
BB_OVERLAP_KEY = "BB_OVERLAP_NOT_DETECTED"
CLAIM_KEYS = (
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
)


def test_zero_torch_import_and_metadata_claim_flags() -> None:
    code = (
        "import sys\n"
        "sys.modules['torch'] = None\n"
        "sys.modules['rdkit'] = None\n"
        f"sys.path.insert(0, {str(BENCH_DIR)!r})\n"
        "import step11_stage1_5_r35_stratification as mod\n"
        "assert sys.modules.get('torch') is None\n"
        "assert sys.modules.get('rdkit') is None\n"
        "assert mod.SCHEMA_ID == "
        "'betelgeuze.step11_stage1_5_w2_r35_stratification/1.0.0'\n"
        "assert mod.STAGE == "
        "'STEP11_STAGE1_5_R35_OVERLAP_AND_PURGE_AUDIT'\n"
        "assert mod.BASE_COMMIT == "
        "'2b09102eb7584894a54944a5f566873284a1dcc7'\n"
        "assert mod.BRANCH == "
        "'w2/step11-stage1-5-r35-stratification'\n"
        "assert mod.VERSION == 'v0.13.0-beta'\n"
        "assert mod.CLAIM_FLAGS == {'claim_safe': False, "
        "'calibrated': False, 'scientifically_validated': False, "
        "'scientific_validity_green': False, "
        "'product_qualified': False}\n"
        "assert callable(mod.wilson_ci)\n"
        "assert callable(mod.mcnemar_exact_two_sided)\n"
        "assert callable(mod.fisher_exact_two_sided)\n"
        "print('OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(ROOT),
        },
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "OK"
    assert all(v is False for v in audit.CLAIM_FLAGS.values())
    assert set(audit.CLAIM_FLAGS) == set(CLAIM_KEYS)


def test_wilson_ci_known_values() -> None:
    ci = audit.wilson_ci(5, 10)
    assert ci == pytest.approx([23.659309, 76.340691], abs=1e-4)
    assert audit.wilson_ci(0, 0) == [None, None]
    assert audit.wilson_ci(0, 10)[0] == 0.0
    assert audit.wilson_ci(10, 10)[1] == 100.0
    # Symmetry k <-> n-k
    lo, hi = audit.wilson_ci(2, 17)
    lo2, hi2 = audit.wilson_ci(15, 17)
    assert lo + hi2 == pytest.approx(100.0, abs=1e-6)
    assert hi + lo2 == pytest.approx(100.0, abs=1e-6)


def test_mcnemar_exact_known_values() -> None:
    # Sealed-R4-Drug: b=22, c=7, p=0.00813
    p_r4 = audit.mcnemar_exact_two_sided(22, 7)
    assert p_r4 == pytest.approx(0.008130058646202087, rel=1e-12)
    assert f"{p_r4:.5f}" == "0.00813"
    # Sealed Drug-like: p=0.0210
    p_dl = audit.mcnemar_exact_two_sided(62, 38)
    assert f"{p_dl:.4f}" == "0.0210"
    # All4: p=0.0223
    assert f"{audit.mcnemar_exact_two_sided(68, 43):.4f}" == "0.0223"
    # CASF-85: p=0.832
    assert f"{audit.mcnemar_exact_two_sided(10, 12):.3f}" == "0.832"
    assert audit.mcnemar_exact_two_sided(0, 0) == 1.0
    assert audit.mcnemar_exact_two_sided(1, 0) == 1.0
    assert audit.mcnemar_exact_two_sided(5, 0) == pytest.approx(0.0625)
    assert audit.mcnemar_exact_two_sided(2, 0) == pytest.approx(0.5)


def test_fisher_exact_known_values() -> None:
    # Classic Fisher tea-tasting table [[3,1],[1,3]]
    assert audit.fisher_exact_two_sided(3, 1, 1, 3) == pytest.approx(
        0.4857142857142857, rel=1e-12
    )
    # Perfect 10 vs 10 separation: two extreme tables each 1/C(20,10)
    p = audit.fisher_exact_two_sided(10, 0, 0, 10)
    assert p == pytest.approx(2.0 / math.comb(20, 10), rel=1e-12)
    # Symmetry under row/column swaps
    assert audit.fisher_exact_two_sided(8, 2, 1, 5) == pytest.approx(
        audit.fisher_exact_two_sided(1, 5, 8, 2), rel=1e-12
    )
    assert audit.fisher_exact_two_sided(0, 0, 0, 0) == 1.0


def test_bootstrap_did_paired_deterministic_and_point() -> None:
    diffs_ov = [1.0, 0.0, 1.0, -1.0, 0.0]
    diffs_cl = [0.0, 0.0, -1.0, 0.0, 1.0]
    r1 = audit.bootstrap_did_paired(
        diffs_ov, diffs_cl, seed=20261226, B=200
    )
    r2 = audit.bootstrap_did_paired(
        diffs_ov, diffs_cl, seed=20261226, B=200
    )
    assert r1 == r2
    assert r1 is not None
    expected_point = (
        sum(diffs_ov) / len(diffs_ov)
        - sum(diffs_cl) / len(diffs_cl)
    ) * 100.0
    assert r1["point_pp"] == pytest.approx(expected_point, abs=1e-6)
    assert r1["B"] == 200
    assert r1["seed"] == 20261226
    assert r1["bootstrap_95ci_pp"][0] <= r1["bootstrap_95ci_pp"][1]
    assert audit.bootstrap_did_paired([], [1.0], B=10) is None
    assert audit.bootstrap_did_paired([1.0], [], B=10) is None


def test_unknown_separate_priority_and_synthetic_partition() -> None:
    base = {
        "has_unknown_pair": False,
        "has_bb_overlap": False,
        "has_non_bb_only_overlap": False,
        "has_any_known_span_pair": False,
        "site_maxdir_ge_040": False,
        "site_bidir_ge_040": False,
        "ligand_similar": False,
    }
    # Unknown wins over B-B overlap and over ligand/contact flags.
    unknown_bb = {
        **base,
        "has_unknown_pair": True,
        "has_bb_overlap": True,
        "has_any_known_span_pair": True,
        "site_maxdir_ge_040": True,
        "site_bidir_ge_040": True,
        "ligand_similar": True,
    }
    cls_unknown = audit.classify_case_flags(unknown_bb)
    assert cls_unknown["BB"] == "UNKNOWN_SEPARATE"
    assert cls_unknown["SITE_MAXDIR"] == "UNKNOWN_SEPARATE"
    assert cls_unknown["SITE_BIDIR"] == "UNKNOWN_SEPARATE"
    assert cls_unknown["LIGAND"] == "UNKNOWN_SEPARATE"
    assert cls_unknown["ANY_KNOWN"] == "UNKNOWN_SEPARATE"

    overlap = {
        **base,
        "has_bb_overlap": True,
        "has_any_known_span_pair": True,
        "site_maxdir_ge_040": True,
        "site_bidir_ge_040": True,
        "ligand_similar": True,
    }
    assert audit.classify_case_flags(overlap)["BB"] == "BB_OVERLAP"

    # Non-BB-only known overlap stays in BB_OVERLAP_NOT_DETECTED but records flag.
    nonbb = {
        **base,
        "has_non_bb_only_overlap": True,
        "has_any_known_span_pair": True,
    }
    cls_nonbb = audit.classify_case_flags(nonbb)
    assert cls_nonbb["BB"] == "BB_OVERLAP_NOT_DETECTED"
    assert cls_nonbb["NON_BB_ONLY_FLAG"] is True
    assert cls_nonbb["ANY_KNOWN"] == "ANY_KNOWN_OVERLAP"

    clean = dict(base)
    cls_clean = audit.classify_case_flags(clean)
    assert cls_clean["BB"] == "BB_OVERLAP_NOT_DETECTED"
    assert cls_clean["LIGAND"] == "LIGAND_CLEAN"
    assert cls_clean["SITE_BIDIR"] == "SITE_CLEAN_BIDIR"

    # Synthetic partition exactness for BB family.
    cases = {
        "p1": cls_unknown,
        "p2": audit.classify_case_flags(overlap),
        "p3": cls_nonbb,
        "p4": cls_clean,
    }
    counts = {
        "BB_OVERLAP": sum(1 for v in cases.values() if v["BB"] == "BB_OVERLAP"),
        "BB_OVERLAP_NOT_DETECTED": sum(
            1
            for v in cases.values()
            if v["BB"] == "BB_OVERLAP_NOT_DETECTED"
        ),
        "UNKNOWN_SEPARATE": sum(
            1 for v in cases.values() if v["BB"] == "UNKNOWN_SEPARATE"
        ),
    }
    assert counts["BB_OVERLAP"] + counts["BB_OVERLAP_NOT_DETECTED"] + counts[
        "UNKNOWN_SEPARATE"
    ] == len(cases)


def test_raw_sealed_headline_counts_and_manifest_sources() -> None:
    required_raw_paths = []
    for spec in audit.BASE_COHORT_RAW_SPECS.values():
        required_raw_paths.extend(
            [Path(spec["r35"]), Path(spec["smina"])]
        )
    required_raw_paths.extend(
        [
            audit.R3_DIR / "sealed_r3_manifest.json",
            audit.R3_DIR / "train_r3_manifest.json",
            audit.R4_GATE_DIR / "sealed_r4_drug_manifest.json",
            audit.R4_GATE_DIR / "gate1c_summary.json",
        ]
    )
    missing = [
        str(path)
        for path in required_raw_paths
        if not path.is_file()
    ]
    if missing:
        pytest.skip(
            "local raw prediction artifacts absent: "
            + "; ".join(missing[:3])
        )
    raw_loaded = audit.load_raw_prediction_sources()
    base = raw_loaded["base_records"]
    expected = {
        "CASF-85": (85, 45, 47),
        "PB-120": (120, 86, 74),
        "PB-Unseen-100": (100, 55, 46),
        "Sealed-R3": (180, 87, 81),
        "Sealed-R4-Drug": (120, 62, 47),
    }
    for cohort, (n, bg_k, sm_k) in expected.items():
        r35 = base[cohort]["r35"]
        smina = base[cohort]["smina"]
        assert len(r35) == n and len(smina) == n
        assert sum(1 for v in r35.values() if v["success"] is True) == bg_k
        assert sum(1 for v in smina.values() if v["success"] is True) == sm_k

    def _pool(parts):
        r35 = {}
        sm = {}
        for part in parts:
            r35.update(base[part]["r35"])
            sm.update(base[part]["smina"])
        return r35, sm

    # Sealed-R3 source groups and A+B=93.
    r3_r35 = base["Sealed-R3"]["r35"]
    a_ids = {
        p
        for p, v in r3_r35.items()
        if v["source_group"] == audit.R3_SOURCE_GROUPS["A"]
    }
    b_ids = {
        p
        for p, v in r3_r35.items()
        if v["source_group"] == audit.R3_SOURCE_GROUPS["B"]
    }
    c_ids = {
        p
        for p, v in r3_r35.items()
        if v["source_group"] == audit.R3_SOURCE_GROUPS["C"]
    }
    assert (len(a_ids), len(b_ids), len(c_ids)) == (41, 52, 87)
    assert len(a_ids | b_ids) == 93

    # Drug-like pooled N=398 exact Sealed counts.
    r35 = {
        **base["CASF-85"]["r35"],
        **base["PB-120"]["r35"],
        **base["PB-Unseen-100"]["r35"],
        **{
            p: r3_r35[p]
            for p in a_ids | b_ids
        },
    }
    sm = {
        **base["CASF-85"]["smina"],
        **base["PB-120"]["smina"],
        **base["PB-Unseen-100"]["smina"],
        **{
            p: base["Sealed-R3"]["smina"][p]
            for p in a_ids | b_ids
        },
    }
    assert len(r35) == 398 and len(sm) == 398
    assert sum(1 for v in r35.values() if v["success"] is True) == 253
    assert sum(1 for v in sm.values() if v["success"] is True) == 229
    assert sum(1 for v in r35.values() if v["pb_chem_valid"] is True) == 398
    assert sum(
        1
        for v in r35.values()
        if v["best_polished_rmsd_valid"] is not None
        and v["best_polished_rmsd_valid"] <= 2.0
    ) == 334

    # All4 pooled N=485.
    r35_all, sm_all = _pool(
        ["Sealed-R3", "CASF-85", "PB-120", "PB-Unseen-100"]
    )
    assert len(r35_all) == 485 and len(sm_all) == 485
    assert sum(1 for v in r35_all.values() if v["success"] is True) == 273
    assert sum(1 for v in sm_all.values() if v["success"] is True) == 248
    assert sum(
        1 for v in r35_all.values() if v["pb_chem_valid"] is True
    ) == 485
    assert sum(
        1
        for v in r35_all.values()
        if v["best_polished_rmsd_valid"] is not None
        and v["best_polished_rmsd_valid"] <= 2.0
    ) == 388

    # Literal 4-cohort list N=425 (not sealed Drug-like N=398).
    r35_4, sm_4 = _pool(
        ["CASF-85", "PB-120", "PB-Unseen-100", "Sealed-R4-Drug"]
    )
    assert len(r35_4) == 425 and len(sm_4) == 425
    assert sum(1 for v in r35_4.values() if v["success"] is True) == 248
    assert sum(1 for v in sm_4.values() if v["success"] is True) == 214
    assert sum(
        1 for v in r35_4.values() if v["pb_chem_valid"] is True
    ) == 424

    manifest = audit._verify_manifest_sources(base)
    assert manifest["sealed_r3"]["all_pdb_ids_equal_manifest"] is True
    assert all(
        c["pdb_id_sets_equal"]
        for c in manifest["sealed_r3"]["source_group_checks"].values()
    )


def test_stage1_4_counts_and_mapping_verification() -> None:
    if not (
        audit.STAGE14_DETAIL_JSON.is_file()
        and audit.STAGE14_EVIDENCE_JSON.is_file()
    ):
        pytest.skip("Stage 1.4 detail/evidence cache missing")
    mapping = audit.load_stage1_4_mapping()
    counts = mapping["verification"]["counts"]
    assert counts == {
        "span_pairs_total": 597,
        "binding_binding_pairs": 570,
        "maxdir_ge_040_pairs": 519,
        "bidir_ge_040_pairs": 460,
        "ligand_similar_pairs": 54,
        "unknown_side_pairs": 15,
        "failed_or_unclassified_pdbs": 17,
    }
    assert mapping["verification"]["counts_match"] is True
    assert (
        mapping["verification"]["ligand_similar_pdb_pool_count"]
        == 42
    )


def test_evidence_schema_partition_headlines_did_and_missing_raw() -> None:
    if not EVIDENCE_JSON.is_file() or not EVIDENCE_MD.is_file():
        pytest.skip("evidence absent before evidence commit")
    raw_bytes = EVIDENCE_JSON.read_bytes()
    md_bytes = EVIDENCE_MD.read_bytes()
    assert len(raw_bytes) < 2 * 1024 * 1024
    assert len(md_bytes) < 2 * 1024 * 1024
    ev = json.loads(raw_bytes.decode("utf-8"))
    required = {
        "schema",
        "stage",
        "worker",
        "branch",
        "base_commit",
        "worker_commit_sha",
        "version",
        "claim_flags",
        "hard_boundaries_zero_runs",
        "raw_prediction_sources_provenance",
        "manifest_verification",
        "methods",
        "stage1_4_rr7_mapping_verification",
        "sealed_headline_verification",
        "cohorts",
        "leakage_inflation_and_generalization",
        "missing_raw_predictions",
        "cohort_coverage",
        "detail_cache",
        "limitations_and_unknowns",
    }
    assert required <= set(ev)
    assert ev["schema"] == audit.SCHEMA_ID
    assert ev["stage"] == audit.STAGE
    assert ev["base_commit"] == audit.BASE_COMMIT
    assert ev["branch"] == audit.BRANCH
    assert ev["version"] == "v0.13.0-beta"
    assert ev["worker_commit_sha"]
    assert ev["claim_flags"] == audit.CLAIM_FLAGS
    for key in CLAIM_KEYS:
        assert ev[key] is False
    hb = ev["hard_boundaries_zero_runs"]
    assert hb["new_docking_runs"] == 0
    assert hb["new_smina_runs"] == 0
    assert hb["gpu_jobs_executed"] == 0
    assert hb["training_runs_executed"] == 0
    assert hb["sealed_r5_vault_reads"] == 0
    assert hb["network_calls"] == 0
    assert hb["locked_v1_exists"] is False
    assert hb["version"] == "v0.13.0-beta"
    assert hb["G4_status"] == "BLOCKED"
    assert hb["G6_status"] == "BLOCKED"
    assert hb["STAGE2_TRAINING_AUTHORIZED"] is False

    v4 = ev["stage1_4_rr7_mapping_verification"]
    assert v4["counts"] == {
        "span_pairs_total": 597,
        "binding_binding_pairs": 570,
        "maxdir_ge_040_pairs": 519,
        "bidir_ge_040_pairs": 460,
        "ligand_similar_pairs": 54,
        "unknown_side_pairs": 15,
        "failed_or_unclassified_pdbs": 17,
    }
    assert v4["all_categories_match_stage1_4_detail"] is True
    assert v4["partition_assertions_all_passed"] is True
    assert v4["ligand_similar_pdb_pool_count"] == 42
    assert v4["ligand_similar_pair_pool_count"] == 54
    cross = v4["eval_815_partition_crosscheck"]
    assert cross["matches_coordinator_target"] is True
    assert cross["total_unique_eval_pdbs"] == 815
    assert cross["unknown_separate_count"] == 13
    assert cross["bb_overlap_count"] == 191
    assert cross["bb_clean_count"] == 611
    assert cross["non_bb_only_overlap_in_bb_clean_count"] == 2
    assert cross["truly_clean_no_known_overlap_count"] == 609
    assert cross["bb_overlap_and_unknown_cooccurrence_count"] == 5
    assert cross["bb_overlap_and_unknown_cooccurrence_pdb_ids"] == [
        "6ysp",
        "7cl8",
        "7kb1",
        "7nlv",
        "9jkz",
    ]
    assert cross["non_bb_only_overlap_in_bb_clean_pdb_ids"] == [
        "6b73",
        "7n4n",
    ]

    sv = ev["sealed_headline_verification"]
    assert sv["all_match"] is True
    assert sv["discrepancies"] == []
    expected_all = sv["expected"]
    obs_all = sv["observed_all_original"]
    expected_core = {
        "CASF-85": (85, 45, 47),
        "PB-120": (120, 86, 74),
        "PB-Unseen-100": (100, 55, 46),
        "Sealed-R3": (180, 87, 81),
        "Sealed-R4-Drug": (120, 62, 47),
        "DRUG_LIKE_SEALED_398": (398, 253, 229),
        "ALL4_SEALED_485": (485, 273, 248),
    }
    for key, (n, bg, sm) in expected_core.items():
        assert obs_all[key]["N"] == n
        assert obs_all[key]["betelgeuze_top1_k"] == bg
        assert obs_all[key]["smina_top1_k"] == sm
        assert expected_all[key]["N"] == n
    assert obs_all["DRUG_LIKE_SEALED_398"][
        "betelgeuze_pb_chem_valid_k"
    ] == 398
    assert obs_all["ALL4_SEALED_485"][
        "betelgeuze_pb_chem_valid_k"
    ] == 485
    assert obs_all["Sealed-R4-Drug"]["mcnemar_exact_two_sided_p"] == pytest.approx(
        0.008130058646, abs=1e-9
    )
    assert obs_all["DRUG_LIKE_SEALED_398"][
        "mcnemar_exact_two_sided_p"
    ] == pytest.approx(0.020978735678, abs=1e-9)
    assert obs_all["ALL4_SEALED_485"]["mcnemar_exact_two_sided_p"] == pytest.approx(
        0.022297954802, abs=1e-9
    )

    cohorts = ev["cohorts"]
    assert {
        "CASF-85",
        "PB-120",
        "PB-Unseen-100",
        "Sealed-R3",
        "Sealed-R3-SourceA",
        "Sealed-R3-SourceB",
        "Sealed-R3-SourceC",
        "Sealed-R3-SourceAB",
        "Sealed-R4-Drug",
        "DRUG_LIKE_SEALED_398",
        "DRUG_LIKE_4COHORT_425",
        "ALL4_SEALED_485",
    } <= set(cohorts)
    assert cohorts["DRUG_LIKE_SEALED_398"]["N"] == 398
    assert cohorts["DRUG_LIKE_4COHORT_425"]["N"] == 425
    assert cohorts["ALL4_SEALED_485"]["N"] == 485
    for key, table in cohorts.items():
        n_all = table["strata"]["BB"]["ALL_ORIGINAL"]["N"]
        assert n_all == table["N"]
        bb = table["strata"]["BB"]
        assert (
            bb["BB_OVERLAP"]["N"]
            + bb["BB_CLEAN"]["N"]
            + bb["UNKNOWN_SEPARATE"]["N"]
            == n_all
        )
        for family, clean, overlap in [
            (
                "SITE_MAXDIR",
                "SITE_CLEAN_MAXDIR",
                "SITE_GE_040_MAXDIR",
            ),
            (
                "SITE_BIDIR",
                "SITE_CLEAN_BIDIR",
                "SITE_GE_040_BIDIR",
            ),
            ("LIGAND", "LIGAND_CLEAN", "LIGAND_SIMILAR"),
            ("ANY_KNOWN", "ANY_KNOWN_CLEAN", "ANY_KNOWN_OVERLAP"),
        ]:
            fam = table["strata"][family]
            assert (
                fam[overlap]["N"]
                + fam[clean]["N"]
                + fam["UNKNOWN_SEPARATE"]["N"]
                == n_all
            )
            unknown_ids = set(fam["UNKNOWN_SEPARATE"]["case_ids"])
            assert not (
                unknown_ids & set(fam[clean]["case_ids"])
            )
            assert not (
                unknown_ids & set(fam[overlap]["case_ids"])
            )
        assert table["partitions"]["BB"][
            "sum_equals_ALL_ORIGINAL"
        ] is True
        assert table["partitions"]["BB"][
            "unknown_disjoint_from_clean_and_overlap"
        ] is True
        bbs = table["strata"]["BB_SENSITIVITY"]
        assert (
            bbs["BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE"]["N"]
            + bbs["UNKNOWN_SEPARATE_NOT_BB"]["N"]
            + bbs["NON_BB_ONLY_OVERLAP_KNOWN"]["N"]
            + bbs["TRULY_CLEAN_KNOWN"]["N"]
            == n_all
        )
        assert table["partitions"]["BB_SENSITIVITY"][
            "sum_equals_ALL_ORIGINAL"
        ] is True
        assert (
            bbs["BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE"]["N"]
            >= bb["BB_OVERLAP"]["N"]
        )
        # Missing fields are fail-closed with explicit missing counts.
        all_stats = bb["ALL_ORIGINAL"]
        assert "rmsd_stats_detail" in all_stats
        assert "best_pol_le_2A" in all_stats
        assert "pb_chem_valid" in all_stats
        assert "betelgeuze_only_win" in all_stats
        assert "smina_only_win" in all_stats
        assert "mcnemar_exact_two_sided_p" in all_stats
    # R4 best_pol field absent -> fail-closed None + missing count 120.
    r4_all = cohorts["Sealed-R4-Drug"]["strata"]["BB"]["ALL_ORIGINAL"]
    assert r4_all["best_pol_le_2A"]["betelgeuze"]["k"] is None
    assert (
        r4_all["best_pol_le_2A"]["betelgeuze"]["missing_count"]
        == 120
    )
    assert (
        cohorts["DRUG_LIKE_SEALED_398"]["strata"]["BB"]["ALL_ORIGINAL"][
            "best_pol_le_2A"
        ]["betelgeuze"]["k"]
        == 334
    )

    comps = ev["leakage_inflation_and_generalization"][
        "per_cohort_comparisons"
    ]
    for key in cohorts:
        for fam in ("BB", "SITE_BIDIR"):
            c = comps[key][fam]
            assert "betelgeuze_overlap_vs_clean" in c
            assert "smina_overlap_vs_clean" in c
            assert "fisher_exact_two_sided_p" in c[
                "betelgeuze_overlap_vs_clean"
            ]
            did = c["difference_in_differences"]
            if did is not None:
                assert did["seed"] == 20261226
                assert did["B"] == 10000
                assert len(did["bootstrap_95ci_pp"]) == 2
                assert (
                    did["bootstrap_95ci_pp"][0]
                    <= did["bootstrap_95ci_pp"][1]
                )
        clean_b = comps[key]["BB"][
            "clean_stratum_betelgeuze_vs_smina"
        ]
        assert "fisher_exact_two_sided_bg_vs_smina_p" in clean_b
        assert "mcnemar_exact_two_sided_p" in clean_b
        assert "betelgeuze_wilson_95ci" in clean_b
        assert "smina_wilson_95ci" in clean_b
    ans = ev["leakage_inflation_and_generalization"]["answers"]
    assert "question_a_overlap_inflation_vs_confounding" in ans
    assert "question_b_clean_generalization_vs_smina" in ans
    assert (
        ans["question_b_clean_generalization_vs_smina"][
            "pooled_significance_flags"
        ]["DRUG_LIKE_SEALED_398"]["BB_CLEAN"]
        is False
    )
    assert (
        ans["question_b_clean_generalization_vs_smina"][
            "pooled_significance_flags"
        ]["ALL4_SEALED_485"]["SITE_CLEAN_BIDIR"]
        is False
    )
    assert (
        ans["question_b_clean_generalization_vs_smina"][
            "per_cohort"
        ]["Sealed-R4-Drug"]["BB_CLEAN"][
            "significant_positive_at_0_05_mcnemar"
        ]
        is True
    )

    missing = ev["missing_raw_predictions"]
    for label in ("CASF-2016-285", "LIT-PCBA"):
        assert missing[label]["status"] == "RAW_PREDICTIONS_MISSING"
        assert missing[label]["fail_closed"] is True
        assert missing[label]["metrics"] is None
        assert missing[label]["per_stratum_metrics"] is None
        assert missing[label]["no_fabrication_or_new_docking"] is True
        assert missing[label]["searched_paths"]
        assert all(
            "path" in p and "exists" in p
            for p in missing[label]["searched_paths"]
        )
    lit_ctx = missing["LIT-PCBA"][
        "local_evidence_found_but_unusable"
    ]["stage1_4_rr7_overlap_context"]
    assert lit_ctx["bb_overlap_pdbs"]["detail_count"] == 2
    assert ev["cohort_coverage"]["missing_raw_metrics"] == {
        "CASF-2016-285": None,
        "LIT-PCBA": None,
    }
    assert len(ev["limitations_and_unknowns"]) >= 5
    assert ev["detail_cache"]["written"] is True
    assert ev["detail_cache"]["no_raw_coordinates_or_raw_protein_sequences"] is True
    if ev["detail_cache"].get("sha256") and Path(
        ev["detail_cache"]["path"]
    ).is_file():
        import hashlib

        assert (
            hashlib.sha256(
                Path(ev["detail_cache"]["path"]).read_bytes()
            ).hexdigest()
            == ev["detail_cache"]["sha256"]
        )
        detail = json.loads(
            Path(ev["detail_cache"]["path"]).read_text(
                encoding="utf-8"
            )
        )
        assert detail["claim_flags"] == audit.CLAIM_FLAGS


# ---------------------------------------------------------------------------
# P1-02: multiple-testing corrections and primary/exploratory metadata
# ---------------------------------------------------------------------------


def test_p1_02_bonferroni_holm_unit_adjustments() -> None:
    pvals = {"a": 0.01, "b": 0.04, "c": 0.035, "d": 0.005}
    bonf = audit.bonferroni_adjust(pvals)
    assert bonf == {
        "a": pytest.approx(0.04),
        "b": pytest.approx(0.16),
        "c": pytest.approx(0.14),
        "d": pytest.approx(0.02),
    }
    capped = audit.bonferroni_adjust({"a": 0.6, "b": 0.01})
    assert capped["a"] == 1.0
    assert capped["b"] == pytest.approx(0.02)

    holm = audit.holm_bonferroni_adjust(pvals)
    # Sorted: d=0.005 x4=0.02; a=0.01 x3=0.03; c=0.035 x2=0.07;
    # b=0.04 x1=0.04 -> cumulative max keeps b at 0.07.
    assert holm["d"] == pytest.approx(0.02)
    assert holm["a"] == pytest.approx(0.03)
    assert holm["c"] == pytest.approx(0.07)
    assert holm["b"] == pytest.approx(0.07)
    assert all(
        holm[k] <= bonf[k] + 1e-12
        for k in pvals
    )
    assert audit.bonferroni_adjust({}) == {}
    assert audit.holm_bonferroni_adjust({}) == {}
    with pytest.raises(ValueError):
        audit.bonferroni_adjust({"bad": 1.5})
    with pytest.raises(ValueError):
        audit.holm_bonferroni_adjust({"bad": -0.01})


def test_p1_02_evidence_multiplicity_and_test_roles() -> None:
    ev = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    mm = ev["multiplicity_adjustments"]
    assert mm["cohorts_in_family"] == [
        "CASF-85",
        "PB-120",
        "PB-Unseen-100",
        "Sealed-R3",
        "Sealed-R4-Drug",
    ]
    assert mm["n_tests"] == 5
    assert mm["alpha"] == 0.05
    assert mm["test_role"] == "exploratory"
    assert mm["post_hoc"] is True and mm["preregistered"] is False
    assert set(mm["nominal_tests"]) == set(mm["cohorts_in_family"])

    recomputed_raw = {}
    for cohort in mm["cohorts_in_family"]:
        row = mm["nominal_tests"][cohort]
        raw = audit.mcnemar_exact_two_sided(
            row["betelgeuze_only_win"], row["smina_only_win"]
        )
        recomputed_raw[cohort] = raw
        assert row["nominal_exact_mcnemar_p"] == pytest.approx(
            round(raw, 12), abs=1e-12
        )
        assert row["nominal_exact_mcnemar_p_unrounded"] == pytest.approx(
            raw, abs=1e-15
        )
        assert row["bonferroni_adjusted_p"] == pytest.approx(
            round(min(1.0, raw * 5.0), 12), abs=1e-12
        )
        assert row["test_role"] == "exploratory"

    expected_bonf = audit.bonferroni_adjust(recomputed_raw)
    expected_holm = audit.holm_bonferroni_adjust(recomputed_raw)
    for cohort in mm["cohorts_in_family"]:
        row = mm["nominal_tests"][cohort]
        assert row["bonferroni_adjusted_p"] == pytest.approx(
            round(expected_bonf[cohort], 12), abs=1e-12
        )
        assert row["holm_bonferroni_adjusted_p"] == pytest.approx(
            round(expected_holm[cohort], 12), abs=1e-12
        )
    assert mm["bonferroni"]["any_reject_at_0_05"] is False
    assert mm["holm_bonferroni"]["any_reject_at_0_05"] is False
    assert mm["holm_bonferroni"]["ordered_cohorts"][0] == "Sealed-R4-Drug"
    assert [s["rank"] for s in mm["holm_bonferroni"]["steps"]] == [
        1,
        2,
        3,
        4,
        5,
    ]

    r4 = mm["sealed_r4_drug"]
    assert r4["N"] == 77
    assert r4["delta_top1_pp"] == pytest.approx(12.987013, abs=1e-6)
    assert r4["nominal_exact_mcnemar_p"] == pytest.approx(
        0.021270751953, abs=1e-12
    )
    assert f"{r4['nominal_exact_mcnemar_p']:.4f}" == "0.0213"
    assert r4["bonferroni_adjusted_p"] == pytest.approx(
        0.106353759766, abs=1e-12
    )
    assert r4["holm_bonferroni_adjusted_p"] == pytest.approx(
        0.106353759766, abs=1e-12
    )
    assert f"{r4['bonferroni_adjusted_p']:.5f}" == "0.10635"
    assert f"{r4['holm_bonferroni_adjusted_p']:.5f}" == "0.10635"
    assert r4["nominal_p_lt_0_05"] is True
    assert r4["significant_after_multiplicity_adjustment"] is False
    assert r4["test_role"] == "exploratory"

    expected_verdict = (
        "개별 정확 McNemar 검정 명목상 유의(p=0.0213)이나 사후 층화 및 "
        "다중 비교 한계가 있는 탐색적 긍정 결과이며, 신규 독립 코호트에서 "
        "사전등록된 주평가 지표로 재검증이 필요하다"
    )
    assert mm["corrected_verdict_ko"] == expected_verdict
    ans_b = ev["leakage_inflation_and_generalization"]["answers"][
        "question_b_clean_generalization_vs_smina"
    ]
    assert ans_b["corrected_verdict_ko"] == expected_verdict
    assert expected_verdict in ans_b["summary"]
    assert expected_verdict in EVIDENCE_MD.read_text(encoding="utf-8")
    # Nominal flag remains True for backward compatibility, while the
    # corrected multiplicity-aware verdict is explicit.
    assert ans_b["per_cohort"]["Sealed-R4-Drug"][
        "BB_OVERLAP_NOT_DETECTED"
    ]["significant_positive_at_0_05_mcnemar"] is True
    assert (
        ans_b["per_cohort"]["Sealed-R4-Drug"]["BB_OVERLAP_NOT_DETECTED"][
            "test_role"
        ]
        == "exploratory"
    )

    trm = ev["test_role_metadata"]
    assert set(trm) == {"primary", "exploratory"}
    assert trm["primary"]["tests"]
    assert all(
        t["test_role"] == "primary" for t in trm["primary"]["tests"]
    )
    assert all(
        t["scope"] == "ALL_ORIGINAL" for t in trm["primary"]["tests"]
    )
    assert trm["exploratory"]["tests"]
    assert all(
        t["test_role"] == "exploratory"
        for t in trm["exploratory"]["tests"]
    )
    assert all(
        t["preregistered"] is False
        for t in trm["exploratory"]["tests"]
    )
    aa = ev["cohorts"]["CASF-85"]["strata"]["BB"]
    assert aa["ALL_ORIGINAL"]["test_role"] == "primary"
    assert (
        aa["BB_OVERLAP_NOT_DETECTED"]["test_role"] == "exploratory"
    )


# ---------------------------------------------------------------------------
# P1-03: official BB_OVERLAP_NOT_DETECTED label, legacy alias, scope metadata
# ---------------------------------------------------------------------------


def test_p1_03_official_label_alias_and_scope_guarantees() -> None:
    ev = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    assert ev["stratum_scope_guarantees"] == {
        "rr7_bb_span_overlap_not_detected": True,
        "unknown_cases_separated": True,
        "full_protein_family_independence_proven": False,
        "full_binding_site_independence_proven": False,
        "full_chemical_scaffold_independence_proven": False,
        "model_selection_independence_proven": False,
    }
    assert ev["stratum_name_aliases"] == {
        "official_stratum_name": "BB_OVERLAP_NOT_DETECTED",
        "korean": "결합 체인 중복 미검출군",
        "legacy_json_alias": "BB_CLEAN",
    }
    expected_clean_n = {
        "CASF-85": 69,
        "PB-120": 67,
        "PB-Unseen-100": 56,
        "Sealed-R3": 164,
        "Sealed-R4-Drug": 77,
        "DRUG_LIKE_SEALED_398": 269,
        "ALL4_SEALED_485": 356,
    }
    for key, table in ev["cohorts"].items():
        bb = table["strata"]["BB"]
        primary = bb["BB_OVERLAP_NOT_DETECTED"]
        alias = bb["BB_CLEAN"]
        assert primary == alias
        assert primary["official_stratum_name"] == "BB_OVERLAP_NOT_DETECTED"
        assert primary["legacy_alias"] == "BB_CLEAN"
        assert primary["test_role"] == "exploratory"
        assert (
            bb["BB_OVERLAP"]["N"]
            + primary["N"]
            + bb["UNKNOWN_SEPARATE"]["N"]
            == table["N"]
        )
        assert table["partitions"]["BB"]["partition_members"] == [
            "BB_OVERLAP",
            "BB_OVERLAP_NOT_DETECTED",
            "UNKNOWN_SEPARATE",
        ]
        assert table["partitions"]["BB"]["sum_equals_ALL_ORIGINAL"] is True
        if key in expected_clean_n:
            assert primary["N"] == expected_clean_n[key]

    comps = ev["leakage_inflation_and_generalization"][
        "per_cohort_comparisons"
    ]
    for key, comp in comps.items():
        bb = comp["BB"]
        assert bb["clean_stratum"] == "BB_OVERLAP_NOT_DETECTED"
        assert bb["legacy_clean_stratum_alias"] == "BB_CLEAN"
        clean = bb["clean_stratum_betelgeuze_vs_smina"]
        assert clean["legacy_alias"] == "BB_CLEAN"
        assert clean["test_role"] == "exploratory"
        assert bb["clean_N"] == ev["cohorts"][key]["strata"]["BB"][
            "BB_OVERLAP_NOT_DETECTED"
        ]["N"]

    ans_b = ev["leakage_inflation_and_generalization"]["answers"][
        "question_b_clean_generalization_vs_smina"
    ]
    assert ans_b["legacy_alias"] == "BB_CLEAN"
    for key, row in ans_b["per_cohort"].items():
        assert row["BB_OVERLAP_NOT_DETECTED"] == row["BB_CLEAN"]
        assert (
            row["BB_OVERLAP_NOT_DETECTED"]["legacy_alias"] == "BB_CLEAN"
        )
    for key, row in ans_b["pooled"].items():
        assert row["BB_OVERLAP_NOT_DETECTED"] == row["BB_CLEAN"]
    for key, flags in ans_b["pooled_significance_flags"].items():
        assert (
            flags["BB_OVERLAP_NOT_DETECTED"] == flags["BB_CLEAN"]
        )
    assert (
        ans_b["significant_positive_cohorts_BB_OVERLAP_NOT_DETECTED"]
        == ans_b["significant_positive_cohorts_BB_CLEAN"]
        == ["Sealed-R4-Drug"]
    )
    assert ans_b["stratum_name_aliases"] == {
        "official": "BB_OVERLAP_NOT_DETECTED",
        "legacy_json_alias": "BB_CLEAN",
    }

    md = EVIDENCE_MD.read_text(encoding="utf-8")
    assert "BB_OVERLAP_NOT_DETECTED" in md
    assert "결합 체인 중복 미검출군" in md
    assert "BB_CLEAN" not in md
    assert "| CASF-85 | BB_OVERLAP_NOT_DETECTED |" in md


# ---------------------------------------------------------------------------
# P1-04: target/sequence-cluster unit metrics invariants
# ---------------------------------------------------------------------------


def _synthetic_cluster_cases() -> dict[str, dict[str, dict[str, object]]]:
    # cluster A: 2 cases; B: 1 case; C: 3 cases (unequal cluster sizes)
    outcomes = {
        "p1": (True, False),
        "p2": (True, True),
        "p3": (True, False),
        "p4": (False, True),
        "p5": (False, False),
        "p6": (True, False),
    }
    return {
        pid: {
            "r35": {"success": bg},
            "smina": {"success": sm},
        }
        for pid, (bg, sm) in outcomes.items()
    }


def test_p1_04_cluster_metric_helper_invariants() -> None:
    cases = _synthetic_cluster_cases()
    cluster_map = {
        "p1": "A",
        "p2": "A",
        "p3": "B",
        "p4": "C",
        "p5": "C",
        "p6": "C",
    }
    records = audit.group_cases_by_cluster(
        sorted(cases), cases, cluster_map
    )
    assert [r["cluster_id"] for r in records] == ["A", "B", "C"]
    assert [r["N"] for r in records] == [2, 1, 3]
    assert sum(r["N"] for r in records) == len(cases)
    assert records[0]["pdb_ids"] == ["p1", "p2"]
    assert records[0]["betelgeuze_top1_k"] == 2
    assert records[0]["smina_top1_k"] == 1

    macro = audit.cluster_macro_averaged_accuracy(records)
    # A: BG 2/2=1, sm 1/2=.5; B: BG 1/1=1, sm 0/1=0;
    # C: BG 1/3, sm 1/3. Equal weight over A,B,C.
    exp_bg = (1.0 + 1.0 + 1.0 / 3.0) / 3.0 * 100.0
    exp_sm = (0.5 + 0.0 + 1.0 / 3.0) / 3.0 * 100.0
    assert macro is not None
    assert macro["n_clusters"] == 3
    assert macro["n_cases"] == 6
    assert macro["equal_weight_per_cluster"] is True
    assert macro["betelgeuze_cluster_macro_pct"] == pytest.approx(
        exp_bg, abs=1e-6
    )
    assert macro["smina_cluster_macro_pct"] == pytest.approx(
        exp_sm, abs=1e-6
    )
    assert macro["delta_pp"] == pytest.approx(
        exp_bg - exp_sm, abs=1e-6
    )
    assert audit.cluster_macro_averaged_accuracy([]) is None

    reps = audit.select_cluster_representatives(records)
    assert reps == {"A": "p1", "B": "p3", "C": "p4"}
    # Representative selection is outcome-blind: changing successes does
    # not change the selected lexicographically first PDB IDs.
    mutated = {
        pid: {
            "r35": {"success": False},
            "smina": {"success": True},
        }
        for pid in cases
    }
    mutated_records = audit.group_cases_by_cluster(
        sorted(mutated), mutated, cluster_map
    )
    assert audit.select_cluster_representatives(mutated_records) == reps

    boot1 = audit.cluster_bootstrap_paired_delta(
        records, seed=20261226, B=200
    )
    boot2 = audit.cluster_bootstrap_paired_delta(
        records, seed=20261226, B=200
    )
    assert boot1 == boot2
    assert boot1 is not None
    assert boot1["seed"] == 20261226
    assert boot1["B"] == 200
    assert boot1["n_clusters"] == 3
    assert boot1["n_cases"] == 6
    # Case-weighted point: BG 4/6, sm 2/6 -> +33.333...pp.
    assert boot1["point_pp"] == pytest.approx(
        (4.0 / 6.0 - 2.0 / 6.0) * 100.0, abs=1e-5
    )
    assert boot1["cluster_macro_point_pp"] == pytest.approx(
        exp_bg - exp_sm, abs=1e-5
    )
    ci = boot1["bootstrap_95ci_pp"]
    assert len(ci) == 2 and ci[0] <= ci[1]
    mci = boot1["cluster_macro_bootstrap_95ci_pp"]
    assert len(mci) == 2 and mci[0] <= mci[1]
    assert boot1["case_weighted"]["bootstrap_95ci_pp"] == ci
    assert boot1["cluster_macro_averaged"]["bootstrap_95ci_pp"] == mci
    assert audit.cluster_bootstrap_paired_delta([], B=10) is None
    with pytest.raises(ValueError):
        audit.cluster_bootstrap_paired_delta(records, B=0)

    block = audit.build_cluster_metric_block(
        sorted(cases), cases, cluster_map, seed=20261226, B=100
    )
    assert block["test_role"] == "exploratory"
    assert block["N"] == 6
    assert block["n_clusters"] == 3
    assert block["cluster_size_sum"] == 6
    rep = block["representative_one_per_cluster"]
    assert rep["n_clusters"] == 3
    assert rep["n_representative_structures"] == 3
    assert rep["representative_pdb_ids"] == ["p1", "p3", "p4"]
    assert rep["representative_pdb_ids_sha256"] == hashlib.sha256(
        ("\n".join(["p1", "p3", "p4"]) + "\n").encode("utf-8")
    ).hexdigest()
    assert rep["N"] == 3
    # reps: p1 (T,F), p3 (T,F), p4 (F,T) -> BG 2/3, sm 1/3, b=2,c=1,p=1.0
    assert rep["betelgeuze_top1_k"] == 2
    assert rep["smina_top1_k"] == 1
    assert rep["delta_top1_pp"] == pytest.approx(
        (2.0 / 3.0 - 1.0 / 3.0) * 100.0, abs=1e-6
    )
    assert rep["mcnemar_exact_two_sided_p"] == pytest.approx(1.0)
    assert rep["betelgeuze_only_win"] == 2
    assert rep["smina_only_win"] == 1


def test_p1_04_evidence_target_cluster_metrics_invariants() -> None:
    ev = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    tcm = ev["target_cluster_metrics"]
    assert tcm["test_role"] == "exploratory"
    assert tcm["official_stratum_name"] == "BB_OVERLAP_NOT_DETECTED"
    cl = tcm["clustering"]
    assert cl["min_seq_id"] == 0.30
    assert cl["min_span_coverage_query"] == 0.80
    assert cl["min_span_coverage_target"] == 0.80
    assert cl["n_sequences"] == 632
    assert cl["n_clusters"] == 335
    assert sum(cl["cluster_size_distribution"].values()) == 335
    assert cl["singleton_cluster_count"] == 252
    assert cl["unique_nonself_edge_count"] == 1303
    assert len(cl["sequence_to_cluster_sha256"]) == 64
    search = cl["search"]
    assert search["query_equals_target_cached_eval_sequences_only"] is True
    assert search["input_fasta_sha256"] == audit.EVAL_TARGET_FASTA_SHA256
    assert search["mmseqs_binary_sha256"] == audit.MMSEQS2_BIN_SHA256
    assert search["min_seq_id"] == 0.30
    assert search["threads"] <= 4
    assert search["network_used"] is False
    assert search["docking_runs"] == 0
    assert search["gpu_jobs"] == 0
    mv = cl["target_hash_mapping_verification"]
    assert mv["mapped_cohort_pdb_count"] == 605
    assert mv["stage1_4_observation_hash_sets_all_match"] is True
    assert mv["all_cached_cohort_sequence_sets_match"] is True
    assert mv["stage1_4_observation_hash_sets_checked"] == 177
    assign = cl["case_cluster_assignment"]
    assert assign["n_assigned_cases"] == 605
    assert assign["multi_cluster_case_count"] == 42
    assert "lexicographically first" in assign["assignment_rule"]

    required_clean_cohorts = [
        "CASF-85",
        "PB-120",
        "PB-Unseen-100",
        "Sealed-R3",
        "Sealed-R4-Drug",
    ]
    required_pools = ["DRUG_LIKE_SEALED_398", "ALL4_SEALED_485"]
    assert set(tcm["scopes"]) == set(required_clean_cohorts) | set(
        required_pools
    )
    for key in required_clean_cohorts + required_pools:
        scope_map = tcm["scopes"][key]
        assert "BB_OVERLAP_NOT_DETECTED" in scope_map
        if key in required_pools:
            assert "ALL_ORIGINAL" in scope_map
        else:
            assert set(scope_map) == {"BB_OVERLAP_NOT_DETECTED"}

    for key, scope_map in tcm["scopes"].items():
        for scope_name, block in scope_map.items():
            stats_key = scope_name
            stats = ev["cohorts"][key]["strata"]["BB"][stats_key]
            assert block["test_role"] == "exploratory"
            assert block["N"] == stats["N"]
            assert block["cluster_size_sum"] == block["N"]
            assert 1 <= block["n_clusters"] <= block["N"]
            assert block["cluster_size_min"] >= 1
            assert block["cluster_size_max"] <= block["N"]

            macro = block["cluster_macro_averaged"]
            assert macro["n_cases"] == block["N"]
            assert macro["n_clusters"] == block["n_clusters"]
            assert macro["equal_weight_per_cluster"] is True
            assert macro["delta_pp"] == pytest.approx(
                macro["betelgeuze_cluster_macro_pct"]
                - macro["smina_cluster_macro_pct"],
                abs=1e-6,
            )

            boot = block["cluster_bootstrap"]
            assert boot["seed"] == 20261226
            assert boot["B"] == 10000
            assert boot["n_clusters"] == block["n_clusters"]
            assert boot["n_cases"] == block["N"]
            assert boot["point_pp"] == pytest.approx(
                stats["delta_top1_pp"], abs=1e-5
            )
            ci = boot["bootstrap_95ci_pp"]
            assert len(ci) == 2 and ci[0] <= ci[1]
            mci = boot["cluster_macro_bootstrap_95ci_pp"]
            assert len(mci) == 2 and mci[0] <= mci[1]
            assert boot["case_weighted"]["point_pp"] == boot["point_pp"]
            assert boot["case_weighted"]["bootstrap_95ci_pp"] == ci
            assert boot["cluster_macro_averaged"][
                "point_pp"
            ] == pytest.approx(macro["delta_pp"], abs=1e-5)
            assert boot["cluster_macro_averaged"][
                "bootstrap_95ci_pp"
            ] == mci

            rep = block["representative_one_per_cluster"]
            assert rep["test_role"] == "exploratory"
            assert "lexicographically first PDB ID" in rep["rule"]
            assert rep["n_clusters"] == block["n_clusters"]
            assert rep["n_representative_structures"] == block["n_clusters"]
            assert rep["N"] == block["n_clusters"]
            rep_ids = rep["representative_pdb_ids"]
            assert len(rep_ids) == len(set(rep_ids)) == block["n_clusters"]
            assert rep_ids == sorted(rep_ids)
            assert rep["representative_pdb_ids_sha256"] == hashlib.sha256(
                ("\n".join(rep_ids) + "\n").encode("utf-8")
            ).hexdigest()
            assert rep["betelgeuze_top1_pct"] == pytest.approx(
                rep["betelgeuze_top1_k"] / rep["N"] * 100.0, abs=1e-6
            )
            assert rep["smina_top1_pct"] == pytest.approx(
                rep["smina_top1_k"] / rep["N"] * 100.0, abs=1e-6
            )
            assert rep["delta_top1_pp"] == pytest.approx(
                rep["betelgeuze_top1_pct"] - rep["smina_top1_pct"],
                abs=1e-5,
            )
            assert rep["mcnemar_exact_two_sided_p"] == pytest.approx(
                round(
                    audit.mcnemar_exact_two_sided(
                        rep["betelgeuze_only_win"],
                        rep["smina_only_win"],
                    ),
                    12,
                ),
                abs=1e-12,
            )

    # Deep invariants from persistent detail cache (when present): verifies
    # cluster assignment uniqueness, representative=min PDB per cluster,
    # macro accuracy, representative metrics and cluster sizes.
    detail_path = Path(ev["detail_cache"]["path"])
    if not detail_path.is_file():
        return
    detail = json.loads(detail_path.read_text(encoding="utf-8"))
    cluster_info = detail["target_sequence_clusters"]
    seq_to_cluster = cluster_info["sequence_to_cluster"]
    assignments = cluster_info["pdb_cluster_assignments"]
    assert len(assignments) == 605
    for pid, rec in assignments.items():
        hs = sorted(rec["target_sequence_hashes"])
        assert hs
        assert rec["primary_target_sequence_hash"] == hs[0]
        assert rec["assigned_cluster_id"] == seq_to_cluster[hs[0]]
        assert rec["member_cluster_ids"] == sorted(
            {seq_to_cluster[h] for h in hs}
        )
    assert (
        sum(1 for rec in assignments.values() if rec["n_member_clusters"] > 1)
        == 42
    )

    for key, scope_map in tcm["scopes"].items():
        detail_cases = detail["cohorts"][key]["cases"]
        for scope_name, block in scope_map.items():
            if scope_name == "ALL_ORIGINAL":
                pids = sorted(detail_cases)
            else:
                pids = sorted(
                    pid
                    for pid, case in detail_cases.items()
                    if case["strata"]["BB"] == scope_name
                )
            assert len(pids) == block["N"]
            grouped: dict[str, list[str]] = {}
            for pid in pids:
                cid = assignments[pid]["assigned_cluster_id"]
                grouped.setdefault(cid, []).append(pid)
            assert len(grouped) == block["n_clusters"]
            assert sum(len(v) for v in grouped.values()) == block["N"]
            expected_reps = sorted(
                min(members) for members in grouped.values()
            )
            rep = block["representative_one_per_cluster"]
            assert rep["representative_pdb_ids"] == expected_reps
            # Recompute macro accuracy from raw detail success values.
            bg_rates = []
            sm_rates = []
            for members in grouped.values():
                n = len(members)
                bg_k = sum(
                    1
                    for pid in members
                    if detail_cases[pid]["raw_r35"]["success"] is True
                )
                sm_k = sum(
                    1
                    for pid in members
                    if detail_cases[pid]["raw_smina"]["success"] is True
                )
                bg_rates.append(bg_k / n)
                sm_rates.append(sm_k / n)
            macro = block["cluster_macro_averaged"]
            assert macro["betelgeuze_cluster_macro_pct"] == pytest.approx(
                sum(bg_rates) / len(bg_rates) * 100.0, abs=1e-5
            )
            assert macro["smina_cluster_macro_pct"] == pytest.approx(
                sum(sm_rates) / len(sm_rates) * 100.0, abs=1e-5
            )
            # Representative metrics recomputed from raw detail values.
            rep_bg = sum(
                1
                for pid in expected_reps
                if detail_cases[pid]["raw_r35"]["success"] is True
            )
            rep_sm = sum(
                1
                for pid in expected_reps
                if detail_cases[pid]["raw_smina"]["success"] is True
            )
            rep_b = sum(
                1
                for pid in expected_reps
                if detail_cases[pid]["raw_r35"]["success"] is True
                and detail_cases[pid]["raw_smina"]["success"] is False
            )
            rep_c = sum(
                1
                for pid in expected_reps
                if detail_cases[pid]["raw_r35"]["success"] is False
                and detail_cases[pid]["raw_smina"]["success"] is True
            )
            assert rep["betelgeuze_top1_k"] == rep_bg
            assert rep["smina_top1_k"] == rep_sm
            assert rep["betelgeuze_only_win"] == rep_b
            assert rep["smina_only_win"] == rep_c
            assert rep["delta_top1_pp"] == pytest.approx(
                (rep_bg - rep_sm) / len(expected_reps) * 100.0, abs=1e-5
            )
            assert rep["mcnemar_exact_two_sided_p"] == pytest.approx(
                round(audit.mcnemar_exact_two_sided(rep_b, rep_c), 12),
                abs=1e-12,
            )


# ---------------------------------------------------------------------------
# Round 2 P1-08: remove official-JSON overclaim wording and record
# separate BB / SITE multiplicity families with 0 significant cohorts
# ---------------------------------------------------------------------------


def test_p1_08_no_overclaim_wording_and_separate_multiplicity_families() -> None:
    assert SUMMARY_JSON.is_file() and SUMMARY_MD.is_file()
    w2_text = EVIDENCE_JSON.read_text(encoding="utf-8")
    summary_text = SUMMARY_JSON.read_text(encoding="utf-8")
    forbidden = (
        "only Sealed-R4-Drug is significantly positive",
        "only significant positive cohort",
        "only Sealed-R4-Drug remains significant",
        "remains significant",
    )
    for text in (w2_text, summary_text):
        for phrase in forbidden:
            assert phrase not in text

    ev = json.loads(w2_text)
    summary = json.loads(summary_text)
    spr = summary["stratified_performance_results"]
    for label, doc in (("w2", ev), ("summary", spr)):
        assert label
        bb = doc["multiplicity_adjustments"]
        site = doc["multiplicity_adjustments_site_clean_bidir"]
        assert bb["official_stratum_name"] == "BB_OVERLAP_NOT_DETECTED"
        assert site["official_stratum_name"] == "SITE_CLEAN_BIDIR"
        assert bb["test_family"] != site["test_family"]
        assert bb["families_are_separate_not_combined"] is True
        assert site["not_combined_with_bb_family"] is True
        assert site["separate_from_test_family"] == bb["test_family"]
        for fam in (bb, site):
            assert fam["n_tests"] == 5
            assert fam["cohorts_in_family"] == [
                "CASF-85",
                "PB-120",
                "PB-Unseen-100",
                "Sealed-R3",
                "Sealed-R4-Drug",
            ]
            assert fam["significant_cohort_count_after_bonferroni"] == 0
            assert fam["significant_cohort_count_after_holm"] == 0
            assert fam["bonferroni"]["any_reject_at_0_05"] is False
            assert fam["holm_bonferroni"]["any_reject_at_0_05"] is False
            assert all(
                v is False
                for v in fam["bonferroni"]["reject_at_0_05"].values()
            )
            assert all(
                v is False
                for v in fam["holm_bonferroni"]["reject_at_0_05"].values()
            )
            assert (
                fam[
                    "any_cohort_statistically_superior_after_multiplicity_adjustment"
                ]
                is False
            )
        r4_bb = bb["sealed_r4_drug"]
        assert r4_bb["N"] == 77
        assert r4_bb["delta_top1_pp"] == pytest.approx(12.987013)
        assert r4_bb["nominal_exact_mcnemar_p"] == pytest.approx(
            0.021270751953, abs=1e-12
        )
        assert r4_bb["bonferroni_adjusted_p"] == pytest.approx(
            0.106353759766, abs=1e-12
        )
        assert r4_bb["holm_bonferroni_adjusted_p"] == pytest.approx(
            0.106353759766, abs=1e-12
        )
        assert f"{r4_bb['bonferroni_adjusted_p']:.5f}" == "0.10635"
        assert f"{r4_bb['holm_bonferroni_adjusted_p']:.5f}" == "0.10635"
        assert r4_bb["significant_after_multiplicity_adjustment"] is False
        r4_site = site["sealed_r4_drug"]
        assert r4_site["N"] == 82
        assert r4_site["delta_top1_pp"] == pytest.approx(12.195122)
        assert r4_site["nominal_exact_mcnemar_p"] == pytest.approx(
            0.021270751953, abs=1e-12
        )
        assert f"{r4_site['bonferroni_adjusted_p']:.5f}" == "0.10635"
        assert f"{r4_site['holm_bonferroni_adjusted_p']:.5f}" == "0.10635"
        assert r4_site["significant_after_multiplicity_adjustment"] is False
        fam_sum = doc["multiplicity_families_summary"]
        assert fam_sum["families_are_separate_not_combined"] is True
        assert fam_sum["n_cohorts_with_demonstrated_superiority"] == 0
        assert (
            fam_sum[
                "pooled_and_multiplicity_adjusted_superiority_not_demonstrated"
            ]
            is True
        )
        assert "0 cohorts" in fam_sum["unified_superiority_conclusion_en"]
        assert "0개 코호트" in fam_sum["unified_superiority_conclusion_ko"]

    # Exact numerical elements of the unified scientific conclusion.
    r4_block = ev["target_cluster_metrics"]["scopes"]["Sealed-R4-Drug"][
        "BB_OVERLAP_NOT_DETECTED"
    ]
    assert r4_block["N"] == 77
    assert r4_block["n_clusters"] == 36
    macro = r4_block["cluster_macro_averaged"]
    assert macro["delta_pp"] == pytest.approx(9.097222, abs=1e-6)
    mci = r4_block["cluster_bootstrap"]["cluster_macro_averaged"][
        "bootstrap_95ci_pp"
    ]
    assert mci == pytest.approx([-4.861111, 23.055556], abs=1e-6)
    rep = r4_block["representative_one_per_cluster"]
    assert rep["n_clusters"] == 36
    assert rep["mcnemar_exact_two_sided_p"] == pytest.approx(0.6875)
    pooled = ev["cohorts"]
    assert pooled["DRUG_LIKE_SEALED_398"]["N"] == 398
    assert pooled["ALL4_SEALED_485"]["N"] == 485
    ans_b = ev["leakage_inflation_and_generalization"]["answers"][
        "question_b_clean_generalization_vs_smina"
    ]
    assert ans_b["n_cohorts_with_demonstrated_superiority"] == 0
    assert ans_b["significant_cohorts_after_multiplicity_adjustment"] == {
        "BB_OVERLAP_NOT_DETECTED": [],
        "SITE_CLEAN_BIDIR": [],
    }
    assert ans_b["pooled_superiority_not_demonstrated"] is True

    summary_a = summary["executive_answers"][
        "a_clean_stratum_generalization_vs_smina"
    ]
    assert "0 cohorts" in summary_a["answer"]
    assert "0개 코호트" in summary_a["unified_superiority_conclusion_ko"]
    assert "BB_OVERLAP_NOT_DETECTED" in summary_a["question"]
    assert "BB_CLEAN" not in summary_a["question"]
    combined = " ".join(
        [
            summary_a["answer"],
            summary_a["unified_superiority_conclusion_en"],
            summary_a["unified_superiority_conclusion_ko"],
            summary["executive_answers"][
                "b_headline_accuracy_overlap_inflation_vs_genuine_generalization"
            ]["answer"],
            summary["executive_answers"][
                "b_headline_accuracy_overlap_inflation_vs_genuine_generalization"
            ]["unified_superiority_conclusion_ko"],
            *[
                x for x in summary["residual_risks_and_unknowns"]
                if isinstance(x, str)
            ],
        ]
    )
    assert "0 cohorts" in combined
    assert "0개 코호트" in combined
    assert "0.10635" in combined
    assert "[-4.86" in combined
    assert "0.6875" in combined
    summary_md = SUMMARY_MD.read_text(encoding="utf-8")
    assert "0 cohorts" in summary_md or "0개 코호트" in summary_md
    assert "0.10635" in summary_md


# ---------------------------------------------------------------------------
# Round 2 P2-01: 42 multi-cluster PDB exclusion sensitivity analysis
# ---------------------------------------------------------------------------


def test_p2_01_multi_cluster_exclusion_sensitivity_invariants() -> None:
    assert SUMMARY_JSON.is_file() and SUMMARY_MD.is_file()
    ev = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    summary = json.loads(SUMMARY_JSON.read_text(encoding="utf-8"))
    tcm = ev["target_cluster_metrics"]
    mce = tcm["multi_cluster_exclusion_sensitivity"]
    assert mce["test_role"] == "exploratory"
    assert mce["multi_cluster_case_count_in_605_assigned_cases"] == 42
    assert mce["bootstrap_seed"] == 20261226
    assert mce["bootstrap_B"] == 10000
    assert len(mce["multi_cluster_case_ids_sha256"]) == 64
    assert "binding-chain-anchored" in mce[
        "sealed_r5_protocol_v2_recommendation"
    ]
    assert "결합 체인 중심" in mce[
        "sealed_r5_protocol_v2_recommendation"
    ]
    limitation_text = " ".join(mce["methodological_limitations"])
    assert "outcome-blind" in limitation_text
    assert "binding-chain" in limitation_text
    assert "SHA-256" in limitation_text
    assert "Protocol v2" in mce["sealed_r5_protocol_v2_recommendation"]

    required_cohorts = [
        "CASF-85",
        "PB-120",
        "PB-Unseen-100",
        "Sealed-R3",
        "Sealed-R4-Drug",
        "DRUG_LIKE_SEALED_398",
        "ALL4_SEALED_485",
    ]
    assert set(mce["scopes"]) == set(required_cohorts)
    for key, scope_map in mce["scopes"].items():
        assert BB_OVERLAP_KEY in scope_map
        if key in ("DRUG_LIKE_SEALED_398", "ALL4_SEALED_485"):
            assert "ALL_ORIGINAL" in scope_map
        else:
            assert set(scope_map) == {BB_OVERLAP_KEY}
        for scope_name, row in scope_map.items():
            orig = tcm["scopes"][key][scope_name]
            assert row["test_role"] == "exploratory"
            assert row["seed"] == 20261226
            assert row["B"] == 10000
            assert row["included_original"]["N"] == orig["N"]
            assert row["included_original"]["n_clusters"] == orig[
                "n_clusters"
            ]
            assert row["included_original"]["cluster_macro_delta_pp"] == (
                pytest.approx(orig["cluster_macro_averaged"]["delta_pp"])
            )
            assert row["excluded_multi_cluster_case_count"] == (
                orig["N"] - row["N"]
            )
            assert 0 <= row["excluded_multi_cluster_case_count"] <= 42
            assert row["N"] == (
                orig["N"] - row["excluded_multi_cluster_case_count"]
            )
            assert 1 <= row["n_clusters"] <= orig["n_clusters"]
            assert row["N"] >= row["n_clusters"]
            assert row["cluster_macro_point_pp"] == pytest.approx(
                row["cluster_macro_delta_pp"], abs=1e-9
            )
            assert row["case_weighted_point_pp"] == pytest.approx(
                row["case_weighted_delta_pp"], abs=1e-9
            )
            for ci in (
                row["cluster_macro_bootstrap_95ci_pp"],
                row["case_weighted_bootstrap_95ci_pp"],
            ):
                assert len(ci) == 2
                assert ci[0] <= ci[1]
            change = row["delta_change_vs_original_included_pp"]
            assert change["cluster_macro"] == pytest.approx(
                row["cluster_macro_delta_pp"]
                - row["included_original"]["cluster_macro_delta_pp"],
                abs=1e-6,
            )
            assert change["case_weighted"] == pytest.approx(
                row["case_weighted_delta_pp"]
                - row["included_original"]["case_weighted_delta_pp"],
                abs=1e-6,
            )
            assert row["direction_maintained"] == (
                row["direction_maintained_detail"]["cluster_macro"]
                and row["direction_maintained_detail"]["case_weighted"]
            )

    # Required direction checks for Drug-like / All4 / Sealed-R4.
    for key in ("DRUG_LIKE_SEALED_398", "ALL4_SEALED_485", "Sealed-R4-Drug"):
        for scope_name, row in mce["scopes"][key].items():
            assert row["direction_maintained"] is True, (key, scope_name)
            assert row["cluster_macro_delta_pp"] > 0.0
            assert row["case_weighted_delta_pp"] > 0.0

    r4 = mce["scopes"]["Sealed-R4-Drug"][BB_OVERLAP_KEY]
    assert r4["N"] == 71
    assert r4["n_clusters"] == 31
    assert r4["excluded_multi_cluster_case_count"] == 6
    assert r4["cluster_macro_delta_pp"] == pytest.approx(
        10.564516, abs=1e-6
    )
    assert r4["cluster_macro_bootstrap_95ci_pp"] == pytest.approx(
        [-5.485887, 27.018145], abs=1e-6
    )
    assert r4["case_weighted_delta_pp"] == pytest.approx(
        14.084507, abs=1e-6
    )
    assert r4["case_weighted_bootstrap_95ci_pp"] == pytest.approx(
        [1.818182, 25.675986], abs=1e-6
    )
    dl = mce["scopes"]["DRUG_LIKE_SEALED_398"][BB_OVERLAP_KEY]
    assert (dl["N"], dl["n_clusters"], dl["excluded_multi_cluster_case_count"]) == (
        240,
        150,
        29,
    )
    all4 = mce["scopes"]["ALL4_SEALED_485"][BB_OVERLAP_KEY]
    assert (
        all4["N"],
        all4["n_clusters"],
        all4["excluded_multi_cluster_case_count"],
    ) == (327, 168, 29)

    # Summary JSON and MD carry the same sensitivity block/table.
    s_mce = summary["stratified_performance_results"][
        "target_cluster_metrics_summary"
    ]["multi_cluster_exclusion_sensitivity"]
    assert s_mce["multi_cluster_case_count_in_605_assigned_cases"] == 42
    assert s_mce["scopes"] == mce["scopes"]
    summary_md = SUMMARY_MD.read_text(encoding="utf-8")
    assert "Multi-Cluster PDB(42개) 제외 민감도" in summary_md
    assert "binding-chain-anchored" in summary_md
    assert "| `Sealed-R4-Drug` | `BB_OVERLAP_NOT_DETECTED` | 77/36 | 6 |" in summary_md
    w2_md = EVIDENCE_MD.read_text(encoding="utf-8")
    assert "Multi-cluster exclusion sensitivity" in w2_md
    assert "42 multi-cluster PDBs excluded" in w2_md


# ---------------------------------------------------------------------------
# Round 2 P2-02: historical vs current verification version separation
# ---------------------------------------------------------------------------


def test_p2_02_verification_version_separation_and_evidence_sync() -> None:
    assert SUMMARY_JSON.is_file() and SUMMARY_MD.is_file()
    summary = json.loads(SUMMARY_JSON.read_text(encoding="utf-8"))
    cc = summary["coordinator_cross_verification"]
    hist = cc["historical_stage1_5_research_branch_verification"]
    cur = cc["current_p1_remediation_branch_verification"]
    assert hist["branch"] == "research/step11-stage1-5-r35-overlap"
    assert hist["main_at_time"] == (
        "f4b84b921b06f3055a52f00f2e69fcf03e220ed2"
    )
    assert hist["pytest_passed"] == 270
    assert hist["pytest_skipped"] == 1
    assert hist["repository_hygiene"]["changed_count"] == 81
    assert hist["repository_hygiene_changed_count"] == 81
    assert cur["branch"] == "feat/step11-stage1-5-official-correction"
    assert cur["main_commit"] == (
        "a7ca2550fa0938923e6612948308ce2a64affb82"
    )
    assert isinstance(cur["pytest_passed"], int) and cur["pytest_passed"] > 0
    assert cur["pytest_failed"] == 0
    assert cur["ruff_stage1_5_python"] == "All checks passed (0 errors)"
    assert cur["zero_torch_import_probe"].startswith("PASS")
    assert cur["locked_v1_absent"] is True
    assert cur["all_claim_flags_false"] is True
    assert hist["branch"] != cur["branch"]
    assert hist["main_at_time"] != cur["main_commit"]
    assert cc["verification_records_separated_by_branch"] is True

    # The same separated records are present at top level.
    assert summary[
        "historical_stage1_5_research_branch_verification"
    ] == hist
    assert summary[
        "current_p1_remediation_branch_verification"
    ] == cur
    assert "main_untouched_commit" not in summary
    assert "integration_branch" not in summary
    assert summary["main_base_commit"] == cur["main_commit"]
    assert summary["current_main_commit"] == cur["main_commit"]
    assert summary["current_official_correction_branch"] == cur["branch"]
    assert summary["historical_stage1_5_research_branch"] == hist["branch"]
    assert summary["historical_stage1_5_main_at_time"] == hist[
        "main_at_time"
    ]
    basis = summary["historical_stage1_5_research_basis"]
    assert basis["branch"] == hist["branch"]
    assert basis["main_at_time"] == hist["main_at_time"]
    assert basis["base_commit"] == (
        "2b09102eb7584894a54944a5f566873284a1dcc7"
    )

    assert summary["claim_flags"] == audit.CLAIM_FLAGS
    assert all(
        v is False for v in summary["claim_flags"].values()
    )
    hb = summary["hard_boundaries_verified"]
    assert hb["torch_imported"] is False
    assert hb["locked_v1_exists"] is False
    assert hb["new_docking_runs"] == 0
    assert hb["gpu_jobs"] == 0

    # Evidence file sizes, hashes, and < 2 MiB contract.
    w2_bytes = EVIDENCE_JSON.read_bytes()
    assert len(w2_bytes) < 2 * 1024 * 1024
    ef = summary["evidence_files_stage1_5"]
    assert ef["w2_json_bytes"] == len(w2_bytes)
    assert ef["w2_json_sha256"] == hashlib.sha256(w2_bytes).hexdigest()
    w2_md_bytes = EVIDENCE_MD.read_bytes()
    assert ef["w2_md_bytes"] == len(w2_md_bytes)
    assert ef["w2_md_sha256"] == hashlib.sha256(w2_md_bytes).hexdigest()
    assert ef["all_claim_flags_false"] is True
    assert ef["all_under_2_mib"] is True
    for path in (
        EVIDENCE_JSON,
        EVIDENCE_MD,
        ROOT
        / "benchmarks"
        / "docking_search_v2"
        / "evidence"
        / "step11_stage1_5_w1_r35_raw_map.json",
        ROOT
        / "benchmarks"
        / "docking_search_v2"
        / "evidence"
        / "step11_stage1_5_w3_train_purge_g6_union.json",
        SUMMARY_JSON,
    ):
        assert path.stat().st_size < 2 * 1024 * 1024
    summary_md = SUMMARY_MD.read_text(encoding="utf-8")
    assert "f4b84b921b06f3055a52f00f2e69fcf03e220ed2" in summary_md
    assert "a7ca2550fa0938923e6612948308ce2a64affb82" in summary_md
