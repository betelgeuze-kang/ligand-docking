"""CI-safe cross-worker integration tests for Step 11 Stage 2.2."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SUMMARY_MODULE_PATH = (
    REPO_ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "step11_stage2_2_eligibility_summary.py"
)
EVIDENCE_DIR = REPO_ROOT / "benchmarks" / "docking_search_v2" / "evidence"


def _load_summary_module():
    spec = importlib.util.spec_from_file_location(
        "step11_stage2_2_eligibility_summary_under_test", SUMMARY_MODULE_PATH
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_stage2_2_central_summary_builds_and_passes_all_checks(tmp_path):
    mod = _load_summary_module()
    summary = mod.build_stage2_2_summary(vault_root=tmp_path / "nonexistent_vault")
    assert summary["all_central_checks_passed"] is True
    assert all(summary["central_verification_checks"].values())
    assert summary["locked_v1_exists"] is False
    assert summary["vault_sealed"] is False
    assert summary["STAGE2_TRAINING_AUTHORIZED"] is False
    assert summary["G4_STATUS"] == "BLOCKED"
    assert summary["G6_STATUS"] == "BLOCKED"
    assert summary["claim_flags"] == mod.EXPECTED_CLAIM_FLAGS

    f = summary["end_to_end_funnel"]
    assert f["frozen_option_a_entries"] == 1801
    assert f["preliminary_span_b_clusters"] == 479
    assert f["download_ok"] == 1801
    assert f["download_failed"] == 0
    assert f["cryst_passed"] == 623
    assert f["cryst_failed"] == 1178
    assert f["pb_passed"] == 573
    assert f["pb_failed"] == 50
    assert f["preliminary_clusters_with_ge1_pb_pass"] == 196
    assert f["clusters_rescued_via_non_first_sorted_entry"] == 57
    assert f["clean_eligible_structures"] == 486
    assert f["K_realized_governing_span_b"] == 178
    assert summary["lock1_classification"]["status"] == "TARGET_MET_PENDING_OTHER_GATES"
    assert summary["lock1_classification"]["lock1_sealing_allowed"] is False

    sens = summary["critical_scientific_sensitivities"]
    assert sens["governing_span_b_strict_prior_g4"]["final_independent_clusters"] == 178
    assert sens["span_a_strict_prior_g4"]["final_independent_clusters"] == 130
    assert sens["global_pairwise_strict_prior_g4"]["final_independent_clusters"] == 106
    assert sens["span_a_and_global_pairwise_combined_strict_prior_g4"]["final_independent_clusters"] == 101
    assert sens["local_strict_unrestricted_coverage_prior_g4"]["final_independent_clusters"] == 39

    out_json = tmp_path / "summary.json"
    out_md = tmp_path / "summary.md"
    written = mod.write_summary(summary, output_json=out_json, output_md=out_md)
    assert written["json_bytes"] < mod.MAX_SUMMARY_BYTES
    assert "K_realized" in out_md.read_text(encoding="utf-8")


def test_committed_stage2_2_summary_matches_live_rebuild(tmp_path):
    mod = _load_summary_module()
    committed_json = EVIDENCE_DIR / "step11_stage2_2_eligibility_summary.json"
    committed_md = EVIDENCE_DIR / "step11_stage2_2_eligibility_summary.md"
    assert committed_json.is_file()
    assert committed_md.is_file()
    assert committed_json.stat().st_size < mod.MAX_SUMMARY_BYTES

    committed = json.loads(committed_json.read_text(encoding="utf-8"))
    rebuilt = mod.build_stage2_2_summary(vault_root=tmp_path / "nonexistent_vault")
    assert committed["protocol_bindings"] == rebuilt["protocol_bindings"]
    assert committed["worker_evidence_provenance"] == rebuilt["worker_evidence_provenance"]
    assert committed["end_to_end_funnel"] == rebuilt["end_to_end_funnel"]
    assert committed["lock1_classification"] == rebuilt["lock1_classification"]
    assert committed["critical_scientific_sensitivities"] == rebuilt["critical_scientific_sensitivities"]
    assert committed["p4_p5b_cross_audit_summary"] == rebuilt["p4_p5b_cross_audit_summary"]


def test_stage2_2_central_summary_fails_closed_if_locked_v1_exists(tmp_path):
    mod = _load_summary_module()
    fake_vault = tmp_path / "vault"
    (fake_vault / "locked_v1").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="locked_v1_absent"):
        mod.build_stage2_2_summary(vault_root=fake_vault)


def test_stage2_2_zero_torch_import_isolation():
    assert "torch" not in sys.modules
    mod = _load_summary_module()
    assert mod.SCHEMA_ID == "betelgeuze.step11_stage2_2_eligibility_summary/1.0.0"
    assert "torch" not in sys.modules
