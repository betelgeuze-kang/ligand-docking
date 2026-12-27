"""CI-safe tests for Stage 2.5.2 W1 G4 recovery audit."""

from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = (
    REPO
    / "benchmarks/docking_search_v2/step11_stage2_5_2_w1_g4_recovery_audit.py"
)
EVIDENCE_DIR = (
    REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1"
)
EVIDENCE_JSON = EVIDENCE_DIR / "step11_stage2_5_2_w1_g4_recovery_audit.json"
EVIDENCE_MD = EVIDENCE_DIR / "step11_stage2_5_2_w1_g4_recovery_audit.md"


def _load_module():
    spec = importlib.util.spec_from_file_location("stage252_audit", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = _load_module()


def _rec(rid: str, value: float, assay_type: str = "Ki", target: str = "tgt", ik: str = "IK"):
    return {
        "record_id": rid,
        "target_seq_sha256": target,
        "ligand_inchikey": ik,
        "assay_type": assay_type,
        "value_nm": value,
    }


# ---------------------------------------------------------------------------
# Fail-closed source provenance
# ---------------------------------------------------------------------------


def test_source_hash_verification_passes_and_rejects_tamper(tmp_path):
    path = tmp_path / "source.json"
    path.write_text('{"x": 1}\n', encoding="utf-8")
    digest = audit.sha256_file(path)
    ok = audit.verify_source_hashes(
        expected={"source": digest}, paths={"source": path}
    )
    assert ok["all_sources_present"] is True
    assert ok["all_hashes_match"] is True
    assert ok["mismatches"] == []

    tampered = audit.verify_source_hashes(
        expected={"source": "0" * 64}, paths={"source": path}
    )
    assert tampered["all_hashes_match"] is False
    assert tampered["mismatches"][0]["reason"] == "sha256_mismatch"
    assert tampered["mismatches"][0]["expected"] == "0" * 64


def test_source_hash_verification_fails_closed_on_missing(tmp_path):
    missing = tmp_path / "absent.json"
    result = audit.verify_source_hashes(
        expected={"source": "a" * 64}, paths={"source": missing}
    )
    assert result["all_sources_present"] is False
    assert result["all_hashes_match"] is False
    assert result["mismatches"][0]["reason"] == "missing"


# ---------------------------------------------------------------------------
# P1: occurrences vs unique activities vs comparison counts
# ---------------------------------------------------------------------------


def test_p1_ledger_separates_record_summary_and_comparison_counts():
    no_target = "no_target_sequence_match_in_cif"
    element = "ligand_element_composition_mismatch"
    valid_reason = "valid_strict_3d_ligand_target_contact"
    invalid_record = {
        "activity_id": 10,
        "strict_3d_valid": False,
        "strict_3d_valid_hits": [],
        "strict_3d_nonvalid_hits": [
            {"reason": no_target, "pdb_id": "1ABC"},
            {"reason": no_target, "pdb_id": "2ABC"},
            {"reason": element, "pdb_id": "3ABC"},
        ],
        "strict_3d_reason_summary": {no_target: 2, element: 1},
    }
    valid_record = {
        "activity_id": 20,
        "strict_3d_valid": True,
        "strict_3d_valid_hits": [{"pdb_id": "4ABC"}],
        "strict_3d_nonvalid_hits": [{"reason": no_target, "pdb_id": "5ABC"}],
        "strict_3d_reason_summary": {},
    }
    audit_payload = {
        "records": [invalid_record, valid_record],
        "record_reason_counts": {no_target: 2, element: 1, "valid": 1},
        "all_hit_reason_counts": {
            no_target: 3,
            element: 1,
            valid_reason: 1,
        },
    }
    ledger = audit.build_p1_reason_ledger(audit_payload)
    assert ledger["counts_match_stored_record_counts"] is True
    assert ledger["counts_match_stored_hit_counts"] is True
    den = ledger["denominators"]
    assert den["unique_activities_total"] == 2
    assert den["valid_activities"] == 1
    assert den["invalid_activities"] == 1
    assert den["comparison_hits_total"] == 5
    assert den["comparison_valid_hits"] == 1
    assert den["comparison_nonvalid_hits"] == 4
    rows = {r["reason"]: r for r in ledger["rows"]}
    assert rows[no_target]["comparison_nonvalid_occurrences"] == 3
    assert rows[no_target]["comparison_unique_activities"] == 2
    assert rows[no_target]["invalid_activity_summary_occurrences"] == 2
    assert rows[no_target]["invalid_activity_summary_unique_activities"] == 1
    assert rows[element]["comparison_unique_activities"] == 1
    assert rows[valid_reason]["reproduced_record_reason_count"] == 1
    assert ledger["multi_reason_activity_distribution"] == {"1": 1, "2": 1}
    # In this synthetic example both activities carry no_target only in the
    # reconciliation fields if denominators match; ensure fields exist.
    assert "p1_reconciliation" in ledger


# ---------------------------------------------------------------------------
# Dedup / group rebuild
# ---------------------------------------------------------------------------


def test_dedup_keeps_median_and_drops_conflict():
    kept_records = [
        _rec("r1", 10.0),
        _rec("r2", 10.0),
        _rec("r3", 10.0),
    ]
    # log10 values 1,1,1 => std 0, kept.
    result = audit.dedup_affinity_records(kept_records)
    assert result["kept_groups"] == 1
    assert result["conflict_groups"] == 0
    assert result["kept"][0]["median_nM"] == pytest.approx(10.0)
    assert result["kept"][0]["record_ids"] == ["r1", "r2", "r3"]

    conflict_records = [_rec("r1", 1.0), _rec("r2", 1000.0)]
    result2 = audit.dedup_affinity_records(conflict_records)
    assert result2["kept_groups"] == 0
    assert result2["conflict_groups"] == 1
    assert result2["conflicts"][0]["log10_nM_std"] > 0.5


def test_dedup_separates_assay_type_and_rejects_invalid():
    rows = [
        _rec("r1", 5.0, assay_type="Ki"),
        _rec("r2", 5.0, assay_type="Kd"),
    ]
    result = audit.dedup_affinity_records(rows)
    assert result["unique_groups"] == 2
    assert result["kept_groups"] == 2
    with pytest.raises(ValueError):
        audit.dedup_affinity_records([_rec("r1", 5.0, assay_type="IC50")])
    with pytest.raises(ValueError):
        audit.dedup_affinity_records([_rec("r1", 0.0)])


def test_rebuild_recovered_groups_uses_only_strict_valid_hits():
    rows_payload = {
        "rows": [
            {
                "row_number": 1,
                "rdkit_inchikey": "IK1",
                "ligand_provided_inchikey": "IK1-PROV",
                "rdkit_canonical_smiles": "CC",
                "tier_conditions": "Tier-A_Strict",
                "target_sequence_hashes": ["h1"],
                "pdb_ids": [],
                "assay_values": [["Ki", 10.0], ["Kd", 20.0]],
                "doi": "10.1/x",
                "pmid": "123",
                "reactant_set_id": "RS1",
            },
            {
                "row_number": 2,
                "rdkit_inchikey": "IK2",
                "ligand_provided_inchikey": "IK2",
                "rdkit_canonical_smiles": "CCC",
                "tier_conditions": "Tier-A_Strict",
                "target_sequence_hashes": ["h2"],
                "pdb_ids": [],
                "assay_values": [["Ki", 30.0]],
                "doi": "",
                "pmid": "",
                "reactant_set_id": "",
            },
        ]
    }
    strict_records = [
        {
            "record_id": "BDB:1:Ki",
            "strict_3d_valid": True,
            "strict_3d_valid_hits": [{"pdb_id": "1ABC"}],
        },
        {
            "record_id": "BDB:1:Kd",
            "strict_3d_valid": True,
            "strict_3d_valid_hits": [{"pdb_id": "1ABC"}],
        },
        {
            "record_id": "BDB:2:Ki",
            "strict_3d_valid": False,
            "strict_3d_valid_hits": [],
        },
    ]
    result = audit.rebuild_recovered_groups(
        rows_payload, strict_records, {"h1": "MAAA", "h2": "MBBB"}
    )
    assert result["rows_with_valid_hit"] == 1
    assert result["endpoint_count"] == 2
    assert {e["assay_type"] for e in result["endpoints"]} == {"Ki", "Kd"}
    assert result["dedup"]["kept_groups"] == 2
    assert all(g["verified_pdb_ids"] == ["1ABC"] for g in result["dedup"]["groups"])
    assert all(g["tier_conditions"] == "Tier-A_Strict" for g in result["dedup"]["groups"])


# ---------------------------------------------------------------------------
# Exposure fail-closed
# ---------------------------------------------------------------------------


def test_exposure_detects_injected_training_or_eval_pdb():
    source_sets = {
        "training_manifest_4269": ["1abc", "2DEF"],
        "eval_canonical_900_unique_pdb": ["3ghi"],
        "historical_docking_rmsd_models_union": ["4jkl"],
        "strict_prior_g4_scope_21548": ["5mno"],
        "locked_v1_sealed_runs": [],
    }
    clean = audit.evaluate_exposure_overlaps(
        ["6pqr", "7stu"], source_sets
    )
    assert clean["fail_closed_pass"] is True
    assert clean["overlap_counts"]["training_manifest_4269"] == 0

    injected = audit.evaluate_exposure_overlaps(["1ABC", "7stu"], source_sets)
    assert injected["fail_closed_pass"] is False
    assert injected["overlap_counts"]["training_manifest_4269"] == 1
    assert injected["failures"][0]["source"] == "training_manifest_4269"

    injected_eval = audit.evaluate_exposure_overlaps(["3GHI"], source_sets)
    assert injected_eval["fail_closed_pass"] is False
    assert injected_eval["overlap_counts"]["eval_canonical_900_unique_pdb"] == 1

    injected_dock = audit.evaluate_exposure_overlaps(["4JKL"], source_sets)
    assert injected_dock["fail_closed_pass"] is False

    strict_only = audit.evaluate_exposure_overlaps(["5MNO"], source_sets)
    assert strict_only["overlap_counts"]["strict_prior_g4_scope_21548"] == 1
    assert strict_only["fail_closed_pass"] is True

    locked = audit.evaluate_exposure_overlaps(
        ["9abc"], {**source_sets, "locked_v1_sealed_runs": ["9abc"]}
    )
    assert locked["fail_closed_pass"] is False


def test_chembl_license_is_ineligible_under_frozen_contract():
    contract = {
        "license_whitelist": {
            "allowed": {
                "BindingDB_direct": {"license": "CC BY 4.0"},
                "RCSB_PDB": {"license": "CC0 1.0"},
            },
            "rejected": {"ChEMBL": "CC BY-SA 3.0"},
        }
    }
    result = audit.verify_chembl_license(contract)
    assert result["license_eligible"] is False
    assert result["whitelisted_for_g4"] is False
    assert "rejected" in result["reason"]


# ---------------------------------------------------------------------------
# Zero-torch import + committed evidence contract
# ---------------------------------------------------------------------------


def test_zero_torch_import_succeeds():
    code = (
        "import importlib.util, sys; "
        "sys.modules['torch'] = None; "
        "spec = importlib.util.spec_from_file_location('m', r'%s'); "
        "mod = importlib.util.module_from_spec(spec); "
        "spec.loader.exec_module(mod); "
        "assert mod.PURE_STDLIB_OK if hasattr(mod, 'PURE_STDLIB_OK') else True; "
        "print('import-ok')" % SCRIPT
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "import-ok" in proc.stdout


def test_committed_evidence_is_compact_and_consistent():
    assert EVIDENCE_JSON.is_file()
    assert EVIDENCE_MD.is_file()
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    assert evidence["audit_status"] == "READY_FOR_CENTRAL_REVIEW"
    assert evidence["g4_gate_result"]["G4_STATUS"] == "BLOCKED"
    assert evidence["g4_gate_result"]["existing_frozen_tier_a_strict_eval_counts"] == {
        "Ki": 2,
        "Kd": 0,
    }
    assert evidence["g4_gate_result"]["new_formal_independent_eval_increment"] == 0
    assert evidence["source_hash_verification"]["all_hashes_match"] is True
    assert all(v is False for v in evidence["claim_flags"].values())
    assert evidence["frozen_invariants"]["official_K"] == 101

    p1 = evidence["p1_reason_ledger"]
    assert p1["denominators"]["unique_activities_total"] == 406
    assert p1["p1_reconciliation"]["reconciliation_ok"] is True
    assert p1["p1_reconciliation"]["record_summary_occurrences_907"] == 907
    assert p1["p1_reconciliation"]["comparison_hit_occurrences_918"] == 918
    assert p1["p1_reconciliation"]["unique_activities_129"] == 129
    assert p1["p1_reconciliation"]["invalid_only_activity_denominator_119"] == 119
    assert p1["p1_reconciliation"]["valid_record_activity_overlap_10"] == 10
    assert p1["p1_reconciliation"]["valid_record_no_target_hit_occurrences_11"] == 11

    rec = evidence["bindingdb_recovered_audit"]
    assert rec["tier_a_numeric_rows_raw"] == 9999
    assert rec["tier_a_numeric_rdkit_valid_rows"] == 9967
    assert rec["rows_with_existing_pdb_metadata"] == 1021
    assert rec["rows_without_existing_pdb_metadata"] == 8946
    assert rec["candidate_triples"] == 1058
    assert rec["candidate_rows"] == 568
    assert rec["candidate_pdbs"] == 565
    assert rec["strict_valid_records"] == 553
    assert rec["strict_valid_rows"] == 548
    assert rec["strict_valid_pdbs"] == 540
    assert rec["strict_valid_ligand_inchikeys"] == 329
    assert rec["dedup_kept_groups"] == 381
    assert rec["dedup_conflict_groups"] == 14
    assert rec["clean_group_count"] == 6
    assert len(rec["clean_groups_new"]) == 2
    assert set(rec["clean_groups_new"]) == {
        "G4GROUP:31649e5a97693745d6ff",
        "G4GROUP:5cfd1e4fbce6190a2090",
    }
    assert evidence["new2_clean_pdbs"] == ["2JAJ", "3I4A"]
    assert evidence["new2_exposure_fail_closed_pass"] is True

    chembl = evidence["chembl_funnel"]
    assert chembl["raw_activities"] == 2064
    assert chembl["raw_assays"] == 48
    assert chembl["accepted_strict_kd_nm_equality"] == 406
    assert chembl["strict_3d_valid_records"] == 37
    assert chembl["dedup_unique_groups"] == 18
    assert chembl["dedup_kept_groups"] == 15
    assert chembl["dedup_conflict_groups"] == 3
    assert chembl["leakage_clean_group_count"] == 0
    assert chembl["lit_pcba_scan_completed"] is True
    assert chembl["lit_pcba_scan_result"]["exact_canonical_smiles_hit_count"] == 0
    assert chembl["lit_pcba_scan_result"]["tanimoto_ge_0.85_hit_count"] == 0
    assert evidence["chembl_license_check"]["license_eligible"] is False

    split = evidence["split_diagnostic"]
    assert split["frozen_baseline_clean_group_count"] == 18
    assert split["new_formal_independent_eval_increment"] == 0
    assert split["best_case_upper_bound_if_all_new_clean_counted_as_tier_a_eval"] == {
        "Kd": 0,
        "Ki": 4,
    }
    assert split["best_case_deficit_to_200"] == {"Kd": 200, "Ki": 196}

    exposure = evidence["exposure_audit"]
    new2_rep = exposure["candidate_reports"]["new2_clean_pdbs"]
    assert new2_rep["failures"] in ({}, [])
    assert all(v == 0 for v in new2_rep["overlap_counts"].values())
    assert evidence["exposure_audit"]["locked_v1_exists"] is False

    md = EVIDENCE_MD.read_text(encoding="utf-8")
    for needle in [
        "907",
        "918",
        "129",
        "G4_STATUS = BLOCKED",
        "2/200",
        "31649e5a97693745d6ff",
        "5cfd1e4fbce6190a2090",
    ]:
        assert needle in md

    total_bytes = sum(p.stat().st_size for p in EVIDENCE_DIR.rglob("*") if p.is_file())
    assert total_bytes < 2 * 1024 * 1024
    csv_files = sorted(EVIDENCE_DIR.glob("*.csv"))
    assert len(csv_files) == 4
    for path in csv_files:
        with path.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        assert rows, f"empty ledger {path.name}"
    with (EVIDENCE_DIR / "activity_unit_ledger.csv").open(
        "r", encoding="utf-8", newline=""
    ) as fh:
        activity_rows = {
            row["reason"]: row for row in csv.DictReader(fh)
        }
    no_target_row = activity_rows["no_target_sequence_match_in_cif"]
    assert no_target_row["reproduced_record_reason_count"] == "907"
    assert no_target_row["invalid_activity_summary_unique_activities"] == "119"
    assert no_target_row["comparison_nonvalid_occurrences"] == "918"
    assert no_target_row["comparison_unique_activities"] == "129"
