"""Unit tests for explicit v2.3.9-r2 contract mode in betelgeuze_app.lock1_expansion_audit."""
from __future__ import annotations

import pytest

from betelgeuze_app import lock1_expansion_audit as audit


def _base_v239_eligibility(**overrides):
    rec = {
        "pdb_id": "1M6W",
        "source": "RCSB_PDB",
        "license": "CC0 1.0",
        "release_date_utc": "2003-06-15T00:00:00Z",
        "experimental_method": "X-RAY DIFFRACTION",
        "resolution_angstrom": 1.85,
        "r_free": 0.21,
        "is_non_polymer_ligand": True,
        "posebusters_0_3_1_dock_passed": True,
        "posebusters_0_3_1_redock_passed": True,
        "rdkit_prefilter_passed": True,
        "lit_pcba": False,
        "external_hold_87": False,
    }
    rec.update(overrides)
    return rec


def _base_v239_leakage(**overrides):
    rec = {
        "pdb_id": "1M6W",
        "canonical_smiles": "CCO",
        "inchikey": "LFQSCWFLJHTTHZ-UHFFFAOYSA-N",
        "lit_pcba": False,
        "external_hold_87": False,
        "channel_1_exact_duplicates_and_ligand_overlap": {
            "exact_pdb_id_duplicate": False,
            "exact_inchikey_duplicate": False,
            "exact_smiles_duplicate": False,
            "ecfp4_tanimoto": 0.42,
        },
        "channel_2_full_chain_paired_global": {"no_hit": True},
        "channel_3_local_domain_alignment": {"no_hit": True},
        "5_binding_site_gapped_identity": {"no_hit": True},
        "structural_stratification": {
            "status": "MEASURED",
            "max_q_t_tmscore": 0.82,
            "max_qtmscore": 0.78,
            "max_ttmscore": 0.82,
            "max_alntmscore_raw": 1.023,
            "max_fident_any_hit": 0.24,
            "reference_scope": "ref5085_4875_of_5085_covered",
            "fullchain_3d_fident_ge_0_30": False,
        },
    }
    rec.update(overrides)
    return rec


def test_unknown_contract_version_fails_closed():
    with pytest.raises(audit.AuditInputError, match="unsupported_contract_version_fail_closed"):
        audit.audit_candidate_eligibility(_base_v239_eligibility(), contract_version="v9.9.9")
    with pytest.raises(audit.AuditInputError, match="unsupported_contract_version_fail_closed"):
        audit.audit_five_channel_leakage(_base_v239_leakage(), contract_version="unknown")
    with pytest.raises(audit.AuditInputError, match="unsupported_contract_version_fail_closed"):
        audit.evaluate_path_a_lock1_checklist({}, contract_version="")


def test_default_v238_strict_mode_byte_exact_and_unchanged():
    r_def = audit.audit_candidate_eligibility(_base_v239_eligibility())
    assert r_def["eligible"] is False
    assert "timestamp_out_of_window" in r_def["failure_codes"]
    # P2-01: default strict mode omits contract_version to preserve PR #664 return schema
    assert "contract_version" not in r_def

    cand_v238 = _base_v239_leakage(
        channel_4_pocket_similarity={"binding_site_similarity": 0.25},
        **{"5_binding_site_gapped_identity": {"binding_site_gapped_identity": 0.25}},
    )
    r_leak = audit.audit_five_channel_leakage(cand_v238)
    assert r_leak["leakage_free"] is False
    assert "channel_5_evidence_missing_fail_closed" in r_leak["failure_codes"]
    assert "contract_version" not in r_leak

    cand_v238_tm = dict(cand_v238, channel_5_structure_tm_score={"tm_score": 0.82})
    r_tm = audit.audit_five_channel_leakage(cand_v238_tm)
    assert r_tm["leakage_free"] is False
    assert "structure_tm_score_leakage_ge_threshold" in r_tm["failure_codes"]


def test_v239_r2_eligibility_window_and_quality_preserved():
    r_ok = audit.audit_candidate_eligibility(_base_v239_eligibility(), contract_version="v2.3.9-r2")
    assert r_ok["eligible"] is True
    assert r_ok["contract_version"] == "v2.3.9-r2"
    assert r_ok["temporal_window"] == ["1998-01-01T00:00:00Z", "2026-12-23T00:00:00Z"]

    r_old = audit.audit_candidate_eligibility(
        _base_v239_eligibility(release_date_utc="1997-12-31T23:59:59Z"),
        contract_version="v2.3.9-r2",
    )
    assert r_old["eligible"] is False
    assert "timestamp_out_of_window" in r_old["failure_codes"]

    r_cryo = audit.audit_candidate_eligibility(
        _base_v239_eligibility(experimental_method="ELECTRON MICROSCOPY"),
        contract_version="v2.3.9-r2",
    )
    assert r_cryo["eligible"] is False
    assert "experimental_method_not_xray" in r_cryo["failure_codes"]


def test_v239_r2_high_tm_score_separates_primary_from_fold_novel():
    res = audit.audit_five_channel_leakage(_base_v239_leakage(), contract_version="v2.3.9-r2")
    assert res["primary_leakage_gate_passed"] is True
    assert res["structural_stratification_complete"] is True
    assert res["fold_novel_eligible"] is False
    assert res["structural_stratum"] == "STRUCTURALLY_RELATED_GE_0_50"
    assert res["structural_stratification"]["max_alntmscore_raw"] == pytest.approx(1.023)


def test_v239_r2_low_tm_score_is_fold_novel_only_when_primary_passes():
    cand = _base_v239_leakage()
    cand["structural_stratification"].update(
        {"max_q_t_tmscore": 0.44, "max_qtmscore": 0.41, "max_ttmscore": 0.44}
    )
    res = audit.audit_five_channel_leakage(cand, contract_version="v2.3.9-r2")
    assert res["primary_leakage_gate_passed"] is True
    assert res["structural_stratification_complete"] is True
    assert res["fold_novel_eligible"] is True
    assert res["structural_stratum"] == "STRICT_LOW_STRUCTURAL_SIMILARITY_LT_0_50"

    # P0-05 coupling invariant: if primary hard gate fails, fold_novel_eligible MUST be False!
    cand_fail_primary = _base_v239_leakage()
    cand_fail_primary["channel_1_exact_duplicates_and_ligand_overlap"]["ecfp4_tanimoto"] = 0.90
    cand_fail_primary["structural_stratification"].update(
        {"max_q_t_tmscore": 0.35, "max_qtmscore": 0.32, "max_ttmscore": 0.35}
    )
    res_fail = audit.audit_five_channel_leakage(cand_fail_primary, contract_version="v2.3.9-r2")
    assert res_fail["primary_leakage_gate_passed"] is False
    assert res_fail["fold_novel_eligible"] is False


@pytest.mark.parametrize(
    "missing_key",
    [
        "max_q_t_tmscore",
        "max_qtmscore",
        "max_ttmscore",
        "max_alntmscore_raw",
        "max_fident_any_hit",
        "reference_scope",
        "fullchain_3d_fident_ge_0_30",
    ],
)
def test_v239_r2_measured_requires_all_independent_fields(missing_key):
    cand = _base_v239_leakage()
    del cand["structural_stratification"][missing_key]
    res = audit.audit_five_channel_leakage(cand, contract_version="v2.3.9-r2")
    assert res["primary_leakage_gate_passed"] is False
    assert res["structural_stratification_complete"] is False
    assert res["fold_novel_eligible"] is False


def test_v239_r2_measured_rejects_inconsistent_max_qt():
    cand = _base_v239_leakage()
    cand["structural_stratification"]["max_q_t_tmscore"] = 0.50  # inconsistent with max(0.78, 0.82)
    res = audit.audit_five_channel_leakage(cand, contract_version="v2.3.9-r2")
    assert res["primary_leakage_gate_passed"] is False
    assert "structural_stratification_inconsistent_max_qt_fail_closed" in res["failure_codes"]


def test_v239_r2_measured_rejects_threshold_crossing_counterexample():
    # Astra v2.3.9-r3 P1 counterexample: within 1e-4 tolerance, yet crosses the 0.50 threshold!
    cand = _base_v239_leakage()
    cand["structural_stratification"].update(
        {
            "max_q_t_tmscore": 0.49995,
            "max_qtmscore": 0.50000,
            "max_ttmscore": 0.42000,
        }
    )
    res = audit.audit_five_channel_leakage(cand, contract_version="v2.3.9-r2")
    assert res["primary_leakage_gate_passed"] is False
    assert res["structural_stratification_complete"] is False
    assert res["fold_novel_eligible"] is False
    assert "structural_stratification_inconsistent_max_qt_fail_closed" in res["failure_codes"]

    # Reverse boundary crossing (submitted >= 0.50 while reconstructed max < 0.50) also fails closed
    cand_rev = _base_v239_leakage()
    cand_rev["structural_stratification"].update(
        {
            "max_q_t_tmscore": 0.50002,
            "max_qtmscore": 0.49998,
            "max_ttmscore": 0.42000,
        }
    )
    res_rev = audit.audit_five_channel_leakage(cand_rev, contract_version="v2.3.9-r2")
    assert res_rev["primary_leakage_gate_passed"] is False
    assert res_rev["fold_novel_eligible"] is False
    assert "structural_stratification_inconsistent_max_qt_fail_closed" in res_rev["failure_codes"]

    # Same-side rounding within 1e-4 passes and records reconstructed_max_q_t_tmscore
    cand_ok = _base_v239_leakage()
    cand_ok["structural_stratification"].update(
        {
            "max_q_t_tmscore": 0.49992,
            "max_qtmscore": 0.49995,
            "max_ttmscore": 0.42000,
        }
    )
    res_ok = audit.audit_five_channel_leakage(cand_ok, contract_version="v2.3.9-r2")
    assert res_ok["primary_leakage_gate_passed"] is True
    assert res_ok["fold_novel_eligible"] is True
    assert res_ok["structural_stratification"]["reconstructed_max_q_t_tmscore"] == pytest.approx(0.49995)


def test_v239_r2_no_hit_requires_verified_search_and_all_none_metrics():
    valid_no_hit = {
        "status": "NO_HIT",
        "search_executed": True,
        "max_q_t_tmscore": None,
        "max_qtmscore": None,
        "max_ttmscore": None,
        "max_alntmscore_raw": None,
        "max_fident_any_hit": None,
        "reference_scope": "ref5085_4875_of_5085_covered",
        "fullchain_3d_fident_ge_0_30": False,
    }
    res = audit.audit_five_channel_leakage(
        _base_v239_leakage(structural_stratification=valid_no_hit),
        contract_version="v2.3.9-r2",
    )
    assert res["primary_leakage_gate_passed"] is True
    assert res["structural_stratification_complete"] is True
    assert res["fold_novel_eligible"] is False
    assert res["structural_stratum"] == "UNKNOWN_NO_HIT"

    # Unverified NO_HIT (missing search_executed=True) fails closed
    unverified = dict(valid_no_hit, search_executed=False)
    r_unv = audit.audit_five_channel_leakage(
        _base_v239_leakage(structural_stratification=unverified),
        contract_version="v2.3.9-r2",
    )
    assert r_unv["primary_leakage_gate_passed"] is False
    assert "structural_stratification_no_hit_unverified_fail_closed" in r_unv["failure_codes"]

    # NO_HIT conflicting with ANY non-None numeric metric (e.g. max_qtmscore=0.0) fails closed
    for field in ("max_q_t_tmscore", "max_qtmscore", "max_ttmscore", "max_alntmscore_raw", "max_fident_any_hit"):
        bad = dict(valid_no_hit, **{field: 0.0})
        r_bad = audit.audit_five_channel_leakage(
            _base_v239_leakage(structural_stratification=bad),
            contract_version="v2.3.9-r2",
        )
        assert r_bad["primary_leakage_gate_passed"] is False
        assert "structural_stratification_no_hit_metric_conflict_fail_closed" in r_bad["failure_codes"]


@pytest.mark.parametrize("bad_status", ["NOT_SEARCHED", "SEARCH_FAILED"])
def test_v239_r2_incomplete_stratification_fails_closed(bad_status):
    cand = _base_v239_leakage(
        structural_stratification={
            "status": bad_status,
            "reference_scope": "ref5085",
            "fullchain_3d_fident_ge_0_30": False,
        }
    )
    res = audit.audit_five_channel_leakage(cand, contract_version="v2.3.9-r2")
    assert res["primary_leakage_gate_passed"] is False
    assert res["structural_stratification_complete"] is False
    assert res["fold_novel_eligible"] is False
    assert "structural_stratification_incomplete_fail_closed" in res["failure_codes"]


def test_v239_r2_hard_gates_and_symmetric_3d_fullchain_fident_enforced():
    c_bs = _base_v239_leakage()
    c_bs["5_binding_site_gapped_identity"] = {"binding_site_gapped_identity": 0.40}
    r_bs = audit.audit_five_channel_leakage(c_bs, contract_version="v2.3.9-r2")
    assert r_bs["primary_leakage_gate_passed"] is False
    assert "binding_site_gapped_identity_ge_threshold" in r_bs["failure_codes"]

    c_7khv = _base_v239_leakage()
    c_7khv["structural_stratification"]["fullchain_3d_fident_ge_0_30"] = True
    r_7khv = audit.audit_five_channel_leakage(c_7khv, contract_version="v2.3.9-r2")
    assert r_7khv["primary_leakage_gate_passed"] is False
    assert "structural_3d_fullchain_fident_ge_0_30_rejected" in r_7khv["failure_codes"]


def test_v239_r2_checklist_blocks_boolean_bypass_and_never_seals():
    # P0-05 critical: direct boolean override CANNOT bypass missing stratification_complete!
    ev_bypass_attempt = {
        "full_leakage_channel_reaudit_zero_unresolved_overlap": True,
        "conditions": {"full_leakage_channel_reaudit_zero_unresolved_overlap": True},
        "unexposed_independent_clusters": 155,
        "joint_reclustering_completed": True,
        "leakage_reaudit_completed": True,
        "primary_leakage_gate_passed": True,
        "structural_stratification_complete": False,
        "unresolved_leakage_overlap_count": 0,
        "w3_geometry_intake_gate_passed": True,
    }
    r_byp = audit.evaluate_path_a_lock1_checklist(ev_bypass_attempt, contract_version="v2.3.9-r2")
    cond2 = [c for c in r_byp["conditions"] if c["id"] == "full_leakage_channel_reaudit_zero_unresolved_overlap"][0]
    assert cond2["satisfied"] is False
    assert r_byp["satisfied_count"] == 2
    assert r_byp["lock1_sealing_allowed"] is False

    # Passing real evidence satisfies Condition 2 while keeping sealing permanently blocked
    ev_ok = dict(ev_bypass_attempt, structural_stratification_complete=True)
    r_ok = audit.evaluate_path_a_lock1_checklist(ev_ok, contract_version="v2.3.9-r2")
    cond2_ok = [c for c in r_ok["conditions"] if c["id"] == "full_leakage_channel_reaudit_zero_unresolved_overlap"][0]
    assert cond2_ok["satisfied"] is True
    assert r_ok["satisfied_count"] == 3
    assert r_ok["contract_version"] == "v2.3.9-r2"
    assert r_ok["lock1_sealing_allowed"] is False
    assert r_ok["locked_v1_exists"] is False
    assert r_ok["vault_sealed"] is False
    assert r_ok["claim_flags_all_false"] is True


def test_v239_r2_p2_defensive_guards():
    # P2-A: MEASURED with search_executed=False must fail closed
    cand_bad_search = _base_v239_leakage()
    cand_bad_search["structural_stratification"]["search_executed"] = False
    r_s = audit.audit_five_channel_leakage(cand_bad_search, contract_version="v2.3.9-r2")
    assert r_s["primary_leakage_gate_passed"] is False
    assert r_s["structural_stratification_complete"] is False
    assert "structural_stratification_measured_search_not_executed_fail_closed" in r_s["failure_codes"]

    # P2-B: NO_HIT missing any of the 5 metric keys (instead of explicit None) must fail closed
    for missing_field in (
        "max_q_t_tmscore",
        "max_qtmscore",
        "max_ttmscore",
        "max_alntmscore_raw",
        "max_fident_any_hit",
    ):
        no_hit_missing = {
            "status": "NO_HIT",
            "search_executed": True,
            "max_q_t_tmscore": None,
            "max_qtmscore": None,
            "max_ttmscore": None,
            "max_alntmscore_raw": None,
            "max_fident_any_hit": None,
            "reference_scope": "ref5085_4875_of_5085_covered",
            "fullchain_3d_fident_ge_0_30": False,
        }
        del no_hit_missing[missing_field]
        r_nh = audit.audit_five_channel_leakage(
            _base_v239_leakage(structural_stratification=no_hit_missing),
            contract_version="v2.3.9-r2",
        )
        assert r_nh["primary_leakage_gate_passed"] is False
        assert "structural_stratification_no_hit_missing_metric_key_fail_closed" in r_nh["failure_codes"]

    # P2-C: unresolved_leakage_overlap_count=False (bool == 0 in Python) must NOT satisfy Condition 2
    ev_bool_zero = {
        "unexposed_independent_clusters": 155,
        "joint_reclustering_completed": True,
        "leakage_reaudit_completed": True,
        "primary_leakage_gate_passed": True,
        "structural_stratification_complete": True,
        "unresolved_leakage_overlap_count": False,
        "w3_geometry_intake_gate_passed": True,
    }
    r_bz = audit.evaluate_path_a_lock1_checklist(ev_bool_zero, contract_version="v2.3.9-r2")
    cond2_bz = [c for c in r_bz["conditions"] if c["id"] == "full_leakage_channel_reaudit_zero_unresolved_overlap"][0]
    assert cond2_bz["satisfied"] is False

    ev_bool_alias = dict(ev_bool_zero, unresolved_leakage_overlap_count=0, unresolved_leakage_overlaps=False)
    r_ba = audit.evaluate_path_a_lock1_checklist(ev_bool_alias, contract_version="v2.3.9-r2")
    cond2_ba = [c for c in r_ba["conditions"] if c["id"] == "full_leakage_channel_reaudit_zero_unresolved_overlap"][0]
    assert cond2_ba["satisfied"] is False


def test_v239_r2_channel_5_alias_consistent_for_valid_and_malformed():
    # GitHub Codex PR #670 P2: malformed binding-site evidence in channel_5 alias MUST fail closed
    cand_bad = _base_v239_leakage(channel_5={"binding_site_gapped_identity": "invalid"})
    r_bad = audit.audit_five_channel_leakage(cand_bad, contract_version="v2.3.9-r2")
    assert r_bad["primary_leakage_gate_passed"] is False
    assert r_bad["accepted"] is False
    assert "channel_5_binding_site_invalid_metric_fail_closed" in r_bad["failure_codes"]

    # Exceeding threshold via channel_5 alias MUST fail closed
    cand_high = _base_v239_leakage()
    del cand_high["5_binding_site_gapped_identity"]
    cand_high["channel_5"] = {"binding_site_gapped_identity": 0.40}
    r_high = audit.audit_five_channel_leakage(cand_high, contract_version="v2.3.9-r2")
    assert r_high["primary_leakage_gate_passed"] is False
    assert "binding_site_gapped_identity_ge_threshold" in r_high["failure_codes"]

    # Valid binding-site evidence supplied solely through channel_5 alias MUST pass
    cand_ok = _base_v239_leakage()
    del cand_ok["5_binding_site_gapped_identity"]
    cand_ok["channel_5"] = {"binding_site_gapped_identity": 0.25}
    r_ok = audit.audit_five_channel_leakage(cand_ok, contract_version="v2.3.9-r2")
    assert r_ok["primary_leakage_gate_passed"] is True
    assert r_ok["accepted"] is True

    # Valid no_hit supplied solely through channel_5 alias MUST pass
    cand_nh = _base_v239_leakage()
    del cand_nh["5_binding_site_gapped_identity"]
    cand_nh["channel_5"] = {"no_hit": True}
    r_nh = audit.audit_five_channel_leakage(cand_nh, contract_version="v2.3.9-r2")
    assert r_nh["primary_leakage_gate_passed"] is True
    assert r_nh["accepted"] is True
