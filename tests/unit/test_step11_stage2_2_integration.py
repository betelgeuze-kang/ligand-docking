"""CI-safe cross-worker integration tests for Step 11 Stage 2.2 / 2.2.1."""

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
    # P0-01 + P0-02 + P1-01: Primary governing tier is strict Protocol v2 verbatim.
    assert f["governing_policy_id"] == "strict_protocol_v2_verbatim"
    assert f["clean_eligible_structures_strict_v2_verbatim"] == 277
    assert f["K_realized_strict_v2_verbatim"] == 101
    assert f["clean_eligible_structures_extended_span_b"] == 486
    assert f["K_realized_extended_span_b"] == 178
    assert summary["lock1_classification"]["status"] == "HARD_MIN_MET_TARGET_NOT_MET"
    assert summary["lock1_classification"]["lock1_sealing_allowed"] is False

    # P1-02: All 8 policy tiers independently graph-rebuilt.
    rebuilds = summary["policy_graph_rebuild_matrix"]
    assert set(rebuilds) == set(mod.REQUIRED_POLICY_IDS)
    assert rebuilds["strict_protocol_v2_verbatim"]["rebuilt_K_realized"] == 101
    assert rebuilds["global_pairwise_plus_stage15_site_cov"]["rebuilt_K_realized"] == 106
    assert rebuilds["span_b_plus_verbatim_site"]["rebuilt_K_realized"] == 166
    assert rebuilds["span_b_plus_stage15_site_cov"]["rebuilt_K_realized"] == 178
    assert rebuilds["span_a_plus_stage15_site_cov"]["rebuilt_K_realized"] == 130
    assert rebuilds["span_a_and_global_plus_verbatim_site"]["rebuilt_K_realized"] == 96
    assert rebuilds["local_strict_plus_verbatim_site"]["rebuilt_K_realized"] == 36
    assert rebuilds["strict_protocol_v2_verbatim_excl_external_non1801"]["rebuilt_K_realized"] == 96
    for pid in mod.REQUIRED_POLICY_IDS:
        assert rebuilds[pid]["independent_graph_rebuilt"] is True

    # P1-03: Stage 2.1 forecast non-null, accurate, and inside 95% PI for Span B.
    fc = summary["stage2_1_forecast_comparison"]
    assert fc["available"] is True
    assert fc["predicted_median_expected_K"] == pytest.approx(160.0901, abs=1e-3)
    assert fc["predicted_median_95_pi"] == [141, 179]
    assert fc["predicted_p_ge_150"] == pytest.approx(0.861542, abs=1e-4)
    assert fc["extended_span_b_inside_stage2_1_95_pi"] is True

    # P1-04: Self vs sibling vs external non-1801 separation explicitly populated.
    non_prior = summary["protocol_v2_rule_consistency_audit"][
        "protocol_v2_sec5_1_non_prior_g4_protected_pool"
    ]
    assert non_prior["pdb_self_match_count"] == 147
    assert non_prior["span_b_external_non1801_count"] == 87

    # P4/P5b high-domain overlap drops to 0 on strict verbatim 277 pool.
    corpora = summary["p4_p5b_cross_audit_summary"]["corpora"]
    assert corpora["P4"]["high_domain_ge_0_50_aln_ge_50_fwd_hits"] == 0
    assert corpora["P5b"]["high_domain_ge_0_50_aln_ge_50_fwd_hits"] == 0

    out_json = tmp_path / "summary.json"
    out_md = tmp_path / "summary.md"
    written = mod.write_summary(summary, output_json=out_json, output_md=out_md)
    assert written["json_bytes"] < mod.MAX_SUMMARY_BYTES
    md_text = out_md.read_text(encoding="utf-8")
    assert "None" not in md_text
    assert "160.09" in md_text
    assert "HARD_MIN_MET_TARGET_NOT_MET" in md_text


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
    assert committed["policy_graph_rebuild_matrix"] == rebuilt["policy_graph_rebuild_matrix"]
    assert committed["stage2_1_forecast_comparison"] == rebuilt["stage2_1_forecast_comparison"]
    assert committed["p4_p5b_cross_audit_summary"] == rebuilt["p4_p5b_cross_audit_summary"]


def test_stage2_2_central_summary_fails_closed_on_missing_stage2_1_forecast(tmp_path):
    mod = _load_summary_module()
    bad_option_a = tmp_path / "bad_option_a.json"
    bad_option_a.write_text(json.dumps({"windows": {}}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="2015_2026_snapshot"):
        mod.build_stage2_2_summary(
            option_a_path=bad_option_a,
            vault_root=tmp_path / "nonexistent_vault",
        )


def test_stage2_2_central_summary_fails_closed_if_locked_v1_exists(tmp_path):
    mod = _load_summary_module()
    fake_vault = tmp_path / "vault"
    (fake_vault / "locked_v1").mkdir(parents=True)
    with pytest.raises(RuntimeError, match="locked_v1_absent"):
        mod.build_stage2_2_summary(vault_root=fake_vault)


def test_stage2_2_zero_torch_import_isolation():
    assert "torch" not in sys.modules
    mod = _load_summary_module()
    assert mod.SCHEMA_ID == "betelgeuze.step11_stage2_2_eligibility_summary/1.1.0"
    assert "torch" not in sys.modules
