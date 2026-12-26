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
