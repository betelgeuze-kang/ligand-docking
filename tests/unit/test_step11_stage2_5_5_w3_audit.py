#!/usr/bin/env python3
"""Independent/Audit tests for Stage 2.5.5 W3 independent verification."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

MODULE_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "docking_search_v2"
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

import step11_stage2_5_5_w3_audit as audit  # noqa: E402


def _copy_evidence(tmp_path: Path) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    dst = tmp_path / "evidence.json"
    dst.write_bytes(audit.COMMITTED_EVIDENCE_JSON_S255.read_bytes())
    return dst


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, indent=2, sort_keys=True), encoding="utf-8")


def _verify_mutation(tmp_path: Path, mutate, *, check_raw: bool = False) -> None:
    path = _copy_evidence(tmp_path)
    obj = _load(path)
    mutate(obj)
    _write(path, obj)
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(path, check_raw=check_raw, require_local_detail_files=False)


def test_import_with_torch_disabled_in_fresh_process():
    code = (
        "import sys; sys.modules['torch'] = None; "
        f"sys.path.insert(0, {str(MODULE_DIR)!r}); "
        "import step11_stage2_5_5_w3_audit as a; "
        "assert a.STAGE2_5_5_SCHEMA_ID; "
        "assert a.OFFICIAL_K == 101"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr


def test_clean_committed_evidence_recomputes_and_passes():
    report = audit.verify_committed_evidence(audit.COMMITTED_EVIDENCE_JSON_S255)
    assert report["verified"] is True
    assert report["raw_recomputation_verified"] is True
    assert report["production_approval_status"] == (
        "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL"
    )
    assert report["local_detail_files_verified"] in {
        "verified_all", "verified_present_subset", "skipped_ci_absent",
    }


def test_committed_evidence_reports_counts_and_review_findings():
    evidence = _load(audit.COMMITTED_EVIDENCE_JSON_S255)
    assert evidence["ledger_rows_count"] == 48
    assert evidence["combined_summary"]["pass_pairs"] == 40
    assert evidence["combined_summary"]["fail_pairs"] == 8
    assert evidence["combined_summary"]["old31_failure_ids"] == ["N_10", "N_15", "P_02", "P_03"]
    assert evidence["combined_summary"]["new17_failure_ids"] == ["A_01", "A_02", "N_03", "S_03"]
    assert evidence["new17_summary"]["positions"] == 96
    assert evidence["new17_summary"]["selected_positions"] == 89
    assert evidence["new17_summary"]["expected_match_count"] == 12
    assert evidence["new17_summary"]["failure_ids"] == ["A_01", "A_02", "N_03", "S_03"]
    review = evidence["review_response"]
    p0 = review["p0_02_new17_independent_raw_recomputation"]
    assert p0["pairs"] == 17 and p0["gate_pass_pairs"] == 13 and p0["gate_fail_pairs"] == 4
    assert p0["p_05"]["observed_primary_label"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    assert p0["p_05"]["gate_pass_recomputed"] is True
    seq = review["sequence_duplicate_vs_pdb_novelty_interpretation"]
    assert seq["exact_sequence_match_candidates"] == ["1AXW", "1GSY", "1I0X"]
    assert seq["candidate_pairs_using_exact_prior_sequences"] == ["P_01", "P_02", "P_03", "N_04"]
    assert seq["exploratory_sensitivity"] == {
        "remaining_pairs": 13, "passing_pairs": 9,
        "excluded_pairs_with_exact_match_to_prior_4775_sequence_fasta": ["P_01", "P_02", "P_03", "N_04"],
        "note": "Exploratory sensitivity only; official 17-pair denominator is unchanged.",
    }
    assert evidence["ambiguity_controls"] == {
        "present": 0, "required": 2, "independently_validated": False,
    }
    assert evidence["old31_approval_status"]["approved"] is False
    assert evidence["all_invariants_preserved"] is True
    assert evidence["production_approval_gate"]["approved"] is False
    assert evidence["production_approval_gate"]["sealing_or_gate_mutation_allowed"] is False


def test_position_recomputation_and_multi_position_gate_rules_independent():
    built = audit.build_unified_dataset()
    ds = built["dataset"]
    assert audit.validate_unified_dataset(ds)["total_pairs"] == 48
    rows = {r["pair_id"]: r for r in ds["ledger_export"] if r["panel_id"] == audit.NEW17_PANEL_ID}
    assert len(rows) == 17
    assert rows["P_05"]["observed_primary_label"] == "UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    assert rows["P_05"]["gate_pass_recomputed"] is True
    assert rows["P_05"]["expected_match_recomputed"] is False
    assert rows["S_03"]["observed_primary_label"] == "WEAK_DOMAIN_NO_POCKET_SUPPORT"
    assert rows["S_03"]["gate_pass_recomputed"] is False
    assert rows["S_03"]["failure_class"] == "ACTUAL_CONTROL_FAILURE"
    assert rows["A_01"]["gate_pass_recomputed"] is False
    assert rows["A_02"]["gate_pass_recomputed"] is False
    assert rows["N_03"]["gate_pass_recomputed"] is False
    assert rows["A_01"]["gate_rule_recomputed"] == (
        "observed_primary_label == UNKNOWN_AMBIGUOUS_LIGAND_POSITION"
    )
    assert rows["P_05"]["gate_rule_recomputed"].startswith("multiposition:")


def test_tamper_status_and_approval_forged_fails_closed(tmp_path):
    def mutate(obj: dict) -> None:
        obj["status"] = "APPROVED_FOR_REVIEW_ONLY"
        obj["production_approval_gate"]["approved"] = True
        obj["production_approval_gate"]["status"] = "APPROVED_FOR_REVIEW_ONLY"

    _verify_mutation(tmp_path, mutate)


def test_tamper_duplicate_composite_key_in_ledger_fails_closed(tmp_path):
    def mutate(obj: dict) -> None:
        obj["ledger_export"][1] = copy.deepcopy(obj["ledger_export"][0])

    _verify_mutation(tmp_path, mutate)


def test_tamper_swapped_panel_metadata_in_ledger_fails_closed(tmp_path):
    def mutate(obj: dict) -> None:
        row = next(r for r in obj["ledger_export"] if r["pair_id"] == "N_15")
        row["query_pdb"], row["reference_pdb"] = row["reference_pdb"], row["query_pdb"]

    _verify_mutation(tmp_path, mutate)


def test_tamper_failure_deleted_from_ledger_fails_closed(tmp_path):
    def mutate(obj: dict) -> None:
        row = next(r for r in obj["ledger_export"] if r["pair_id"] == "N_15")
        row["gate_pass_recomputed"] = True
        row["failure_class"] = "NONE"
        obj["combined_summary"]["fail_pairs"] = 7
        obj["combined_summary"]["pass_pairs"] = 41
        obj["combined_summary"]["new17_failure_ids"] = ["A_01", "A_02", "N_03", "S_03"]
        obj["combined_summary"]["failure_pair_ids"].remove("N_15")
        obj["combined_summary"]["failure_composite_keys"].remove("stage2_5_2_fresh9::N_15")

    _verify_mutation(tmp_path, mutate)


def test_tamper_consistent_failure_deletion_with_recomputed_hashes_fails_raw(tmp_path):
    def mutate(obj: dict) -> None:
        row = next(r for r in obj["ledger_export"] if r["pair_id"] == "N_15")
        row["gate_pass_recomputed"] = True
        row["failure_class"] = "NONE"
        obj["ledger_canonical_sha256"] = audit.canonical_sha256(obj["ledger_export"])
        obj["position_ledger_canonical_sha256"] = audit.canonical_sha256(obj["position_ledger_export"])
        obj["position_ledger_export"][0]["observed_call"] = "TAMPERED"
        obj["position_ledger_canonical_sha256"] = audit.canonical_sha256(obj["position_ledger_export"])

    _verify_mutation(tmp_path, mutate, check_raw=True)


def test_tamper_mixed_protocol_version_and_hashes_fails_closed(tmp_path):
    def mutate(obj: dict) -> None:
        obj["protocol_version"] = "stage2_5_5.W3.other_version"
        obj["protocol_sha256"] = "0" * 64
        obj["target_set_sha256"] = "0" * 64
        obj["panel_hashes"][audit.NEW17_PANEL_ID]["commit"] = "0" * 40

    _verify_mutation(tmp_path, mutate)


def test_tamper_manifest_and_local_detail_file_fails_closed(tmp_path):
    path = _copy_evidence(tmp_path)
    obj = _load(path)
    detail = tmp_path / "tampered_detail.tsv"
    detail.write_text("tampered\n", encoding="utf-8")
    record = next(
        r for r in obj["manifest"]["local_files"]
        if r["role"] == "unified_48_pair_ledger_tsv"
    )
    record["path"] = str(detail)
    obj["manifest_sha256"] = audit.canonical_sha256(obj["manifest"])
    obj["committed_evidence_paths"]["manifest_local"] = str(tmp_path / "absent_manifest.json")
    _write(path, obj)
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(path, check_raw=False)

    path2 = _copy_evidence(tmp_path / "second")
    path2.parent.mkdir(parents=True, exist_ok=True)
    obj2 = _load(path2)
    obj2["manifest"]["local_files"][0]["sha256"] = "f" * 64
    obj2["manifest_sha256"] = audit.canonical_sha256(obj2["manifest"])
    _write(path2, obj2)
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(path2, check_raw=False)


def test_tamper_review_response_and_synthetic_claim_fails_closed(tmp_path):
    def mutate(obj: dict) -> None:
        obj["review_response"]["p0_02_new17_independent_raw_recomputation"]["gate_pass_pairs"] = 17
        obj["synthetic_fixture_isolated"] = True
        obj["production_dataset_contains_synthetic_rows"] = False
        obj["synthetic_positive_fixture_summary"]["replay_gate"]["approved"] = True

    _verify_mutation(tmp_path, mutate)


def test_tamper_synthetic_in_production_marker_fails_closed(tmp_path):
    def mutate(obj: dict) -> None:
        obj["production_dataset_contains_synthetic_rows"] = True

    _verify_mutation(tmp_path, mutate)


def test_cli_check_returns_zero_on_clean_evidence(capsys):
    rc = audit.main(["--check"])
    out = capsys.readouterr().out
    assert rc == 0
    assert '"verified": true' in out
