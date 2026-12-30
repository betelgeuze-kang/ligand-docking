"""Tests for offline Lock-1 +49 expansion audit engine (stdlib only)."""
from __future__ import annotations

import copy
import math

import pytest

try:
    from betelgeuze_app import lock1_expansion_audit as audit
except ImportError:
    import lock1_expansion_audit as audit


def eligible_candidate(**updates):
    candidate = {
        "source": "RCSB_PDB",
        "license": "CC0 1.0",
        "release_date": "2020-06-01T12:00:00Z",
        "experimental_method": "X-RAY DIFFRACTION",
        "resolution_angstrom": 2.0,
        "r_free": 0.20,
        "is_non_polymer_ligand": True,
        "posebusters_0_3_1_dock_passed": True,
        "posebusters_0_3_1_redock_passed": True,
        "rdkit_prefilter_passed": True,
    }
    candidate.update(updates)
    return candidate


def safe_leakage_candidate(**updates):
    candidate = {
        "pdb_id": "SAFE001",
        "inchikey": "SAFE-INCHI-KEY",
        "canonical_smiles": "CCO",
        "ligand_ecfp4_tanimoto": 0.10,
        "P": 10,
        "A": 100,
        "B": 100,
        "I": 1,
        "fident": 0.10,
        "qcov": 0.10,
        "tcov": 0.10,
        "alnlen": 10,
        "binding_site_gapped_identity": 0.10,
        "pocket_similarity": 0.10,
        "tm_score": 0.10,
    }
    candidate.update(updates)
    return candidate


def test_module_constants_match_frozen_plan():
    assert audit.ALLOWED_SOURCES_AND_LICENSES == {
        "BindingDB_direct": "CC BY 4.0",
        "RCSB_PDB": "CC0 1.0",
    }
    assert audit.TEMPORAL_WINDOW_START_UTC == "2015-01-01T00:00:00Z"
    assert audit.TEMPORAL_WINDOW_END_UTC == "2026-12-23T00:00:00Z"
    assert audit.FORBIDDEN_EXPOSURE_TOKENS == ("4PCI", "2NJ")
    assert audit.EXPOSURE_STATES == (
        "UNEXPOSED_INDEPENDENT_ELIGIBLE",
        "PATH_B_DIAGNOSTIC_EXPOSED",
        "HISTORICAL_EXPOSED_EXCLUDED",
        "EXTERNAL_HOLD_EXCLUDED",
    )
    assert audit.LEDGER_REQUIRED_FIELDS == (
        "cluster_id",
        "pre_path_b_status",
        "reference_access_event_id",
        "post_path_b_status",
        "development_feedback_flag",
        "path_a_reuse_eligible",
    )
    assert audit.MEETING_150_ALONE_SUFFICIENT_FOR_SEALING is False
    assert audit.LOCK1_SEALING_ALLOWED is False
    assert audit.POST_PATH_B_EXPOSURE_REQUIRED_FRESH_CLUSTERS == 150


def test_eligibility_allowed_sources_and_licenses():
    for source, license_name in (
        ("BindingDB_direct", "CC BY 4.0"),
        ("RCSB_PDB", "CC0 1.0"),
    ):
        res = audit.audit_candidate_eligibility(
            eligible_candidate(source=source, license=license_name)
        )
        assert res["accepted"] is True
        assert res["eligible"] is True
        assert res["failure_codes"] == []
    mismatch = audit.audit_candidate_eligibility(
        eligible_candidate(source="RCSB_PDB", license="CC BY 4.0")
    )
    assert mismatch["accepted"] is False
    assert "source_license_pair_mismatch" in mismatch["failure_codes"]


@pytest.mark.parametrize(
    "source",
    [
        "ChEMBL",
        "PDBbind",
        "BioLiP",
        "BioLiP2",
        "HiQBind",
        "PubChem",
        "PDSP",
        "unknown",
        "BindingDB",
        "",
        None,
    ],
)
def test_eligibility_forbidden_sources_rejected(source):
    res = audit.audit_candidate_eligibility(eligible_candidate(source=source))
    assert res["accepted"] is False
    assert res["fail_closed_state"] == "UNKNOWN"
    assert "source_not_allowed" in res["failure_codes"]


def test_eligibility_license_missing_or_unknown_rejected():
    for lic in (None, "", "CC BY-SA 3.0", "NC"):
        res = audit.audit_candidate_eligibility(eligible_candidate(license=lic))
        assert res["accepted"] is False
        assert "license_not_allowed" in res["failure_codes"]


@pytest.mark.parametrize(
    "timestamp,expected",
    [
        ("2015-01-01T00:00:00Z", True),
        ("2026-12-23T00:00:00Z", True),
        ("2014-12-31T23:59:59Z", False),
        ("2026-12-23T00:00:01Z", False),
        ("2020-06-01T12:00:00+00:00", True),
        ("2020-06-01T12:00:00", False),
        ("2020-06-01", False),
        ("2020-06-01T12:00:00+09:00", False),
        ("not-a-date", False),
        (None, False),
    ],
)
def test_eligibility_time_window_boundaries(timestamp, expected):
    res = audit.audit_candidate_eligibility(
        eligible_candidate(release_date=timestamp)
    )
    assert res["accepted"] is expected
    if not expected:
        assert res["fail_closed_state"] == "UNKNOWN"


def test_eligibility_xray_method_normalization_and_rejection():
    for method in ("X-RAY DIFFRACTION", "x-ray", "X-ray"):
        res = audit.audit_candidate_eligibility(
            eligible_candidate(experimental_method=method)
        )
        assert res["accepted"] is True
    for method in ("NMR", "ELECTRON MICROSCOPY", "X-RAY? ", "", None):
        res = audit.audit_candidate_eligibility(
            eligible_candidate(experimental_method=method)
        )
        assert res["accepted"] is False
        assert "experimental_method_not_xray" in res["failure_codes"]


def test_eligibility_quality_boundaries_and_fail_closed_types():
    ok = audit.audit_candidate_eligibility(
        eligible_candidate(resolution_angstrom=2.5, r_free=0.28)
    )
    assert ok["accepted"] is True
    for updates, code in [
        ({"resolution_angstrom": 2.5001}, "resolution_above_2_5"),
        ({"r_free": 0.2801}, "r_free_above_0_28"),
        ({"resolution_angstrom": None}, "resolution_missing_or_invalid"),
        ({"resolution_angstrom": True}, "resolution_missing_or_invalid"),
        ({"resolution_angstrom": float("nan")}, "resolution_missing_or_invalid"),
        ({"r_free": None}, "r_free_missing_or_invalid"),
        ({"r_free": False}, "r_free_missing_or_invalid"),
        ({"r_free": float("inf")}, "r_free_missing_or_invalid"),
        ({"is_non_polymer_ligand": False}, "non_polymer_ligand_not_true"),
        ({"is_non_polymer_ligand": None}, "non_polymer_ligand_not_true"),
        ({"is_non_polymer_ligand": 1}, "non_polymer_ligand_not_true"),
        ({"posebusters_0_3_1_dock_passed": False}, "posebusters_0_3_1_dock_not_passed"),
        ({"posebusters_0_3_1_dock_passed": None}, "posebusters_0_3_1_dock_not_passed"),
        ({"posebusters_0_3_1_dock_passed": True}, "x"),  # replaced below
    ]:
        if code == "x":
            continue
        res = audit.audit_candidate_eligibility(eligible_candidate(**updates))
        assert res["accepted"] is False
        assert code in res["failure_codes"]
        assert res["fail_closed_state"] == "UNKNOWN"
    for update, code in [
        ("posebusters_0_3_1_redock_passed", "posebusters_0_3_1_redock_not_passed"),
        ("rdkit_prefilter_passed", "rdkit_prefilter_not_passed"),
    ]:
        for bad in (False, None, 0, "true"):
            res = audit.audit_candidate_eligibility(
                eligible_candidate(**{update: bad})
            )
            assert res["accepted"] is False
            assert code in res["failure_codes"]


def test_eligibility_explicit_exclusions_and_forbidden_tokens():
    for token in ("4PCI", "2nj", "x4pci_path"):
        res = audit.audit_candidate_eligibility(
            eligible_candidate(candidate_id=token)
        )
        assert res["accepted"] is False
        assert "forbidden_exposure_token_4pci_or_2nj" in res["failure_codes"]
    lit = audit.audit_candidate_eligibility(
        eligible_candidate(belongs_to_lit_pcba=True)
    )
    assert lit["accepted"] is False
    assert "lit_pcba_membership_excluded" in lit["failure_codes"]
    hold = audit.audit_candidate_eligibility(
        eligible_candidate(in_external_hold_87=True)
    )
    assert hold["accepted"] is False
    assert "external_hold_87_membership_excluded" in hold["failure_codes"]


def test_leakage_channel1_boundaries_and_duplicates():
    assert audit.audit_five_channel_leakage(
        safe_leakage_candidate(ligand_ecfp4_tanimoto=0.85)
    )["accepted"] is False
    assert audit.audit_five_channel_leakage(
        safe_leakage_candidate(ligand_ecfp4_tanimoto=0.849999)
    )["accepted"] is True
    for key, code in [
        ("exact_pdb_id_duplicate", "exact_pdb_id_duplicate"),
        ("exact_inchikey_duplicate", "exact_inchikey_duplicate"),
        ("exact_smiles_duplicate", "exact_canonical_smiles_duplicate"),
    ]:
        res = audit.audit_five_channel_leakage(safe_leakage_candidate(**{key: True}))
        assert res["accepted"] is False
        assert code in res["failure_codes"]
    res = audit.audit_five_channel_leakage(
        safe_leakage_candidate(pdb_id="KNOWN"),
        known_pdb_ids={"KNOWN"},
    )
    assert res["accepted"] is False
    assert "exact_pdb_id_duplicate" in res["failure_codes"]
    invalid = audit.audit_five_channel_leakage(
        safe_leakage_candidate(ligand_ecfp4_tanimoto=float("nan"))
    )
    assert invalid["accepted"] is False
    assert "ligand_ecfp4_tanimoto_invalid_fail_closed" in invalid["failure_codes"]


def test_leakage_channel2_boundaries_and_denominators():
    base = safe_leakage_candidate(
        P=50, A=62, B=62, I=15, fident=0.1, qcov=0.1, tcov=0.1, alnlen=10
    )
    res = audit.audit_five_channel_leakage(base)
    assert res["accepted"] is False
    assert "full_chain_paired_global_leakage_ge_threshold" in res["failure_codes"]
    # Just below I/P threshold.
    res = audit.audit_five_channel_leakage(
        safe_leakage_candidate(P=50, A=62, B=62, I=14, fident=0.1, qcov=0.1, tcov=0.1, alnlen=10)
    )
    assert res["accepted"] is True
    # P below 50.
    res = audit.audit_five_channel_leakage(
        safe_leakage_candidate(P=49, A=49, B=49, I=49, fident=0.1, qcov=0.1, tcov=0.1, alnlen=10)
    )
    assert res["accepted"] is True
    for bad_payload in (
        {"P": 50, "A": 0, "B": 62, "I": 15},
        {"P": 50, "A": -1, "B": 62, "I": 15},
        {"P": 0, "A": 62, "B": 62, "I": 15},
        {"P": 50, "A": float("nan"), "B": 62, "I": 15},
        {"P": 50, "A": 62, "B": 0, "I": 15},
        {"P": 50, "A": 62, "B": 62, "I": -1},
    ):
        payload = safe_leakage_candidate(
            fident=0.1, qcov=0.1, tcov=0.1, alnlen=10, **bad_payload
        )
        res = audit.audit_five_channel_leakage(payload)
        assert res["accepted"] is False
        assert any(
            code.startswith("channel_2_") for code in res["failure_codes"]
        )


def test_leakage_channel3_channel4_channel5_boundaries():
    ch3_reject = audit.audit_five_channel_leakage(
        safe_leakage_candidate(fident=0.30, qcov=0.80, tcov=0.80, alnlen=10)
    )
    assert ch3_reject["accepted"] is False
    assert "mmseqs2_span_b_leakage_ge_threshold" in ch3_reject["failure_codes"]
    ch3_accept = audit.audit_five_channel_leakage(
        safe_leakage_candidate(fident=0.2999, qcov=0.7999, tcov=0.80, alnlen=10)
    )
    assert ch3_accept["accepted"] is True
    ch4_reject = audit.audit_five_channel_leakage(
        safe_leakage_candidate(fident=0.50, qcov=0.1, tcov=0.1, alnlen=50)
    )
    assert ch4_reject["accepted"] is False
    assert "local_high_identity_domain_leakage_ge_threshold" in ch4_reject["failure_codes"]
    ch4_accept = audit.audit_five_channel_leakage(
        safe_leakage_candidate(fident=0.4999, qcov=0.1, tcov=0.1, alnlen=49)
    )
    assert ch4_accept["accepted"] is True
    ch5_reject = audit.audit_five_channel_leakage(
        safe_leakage_candidate(binding_site_gapped_identity=0.40)
    )
    assert ch5_reject["accepted"] is False
    assert "binding_site_gapped_identity_ge_threshold" in ch5_reject["failure_codes"]
    ch5_accept = audit.audit_five_channel_leakage(
        safe_leakage_candidate(binding_site_gapped_identity=0.3999)
    )
    assert ch5_accept["accepted"] is True
    bad = audit.audit_five_channel_leakage(
        safe_leakage_candidate(binding_site_gapped_identity=float("inf"))
    )
    assert bad["accepted"] is False
    assert "channel_5_invalid_metric_fail_closed" in bad["failure_codes"]


def test_leakage_explicit_exclusion_sets_and_tokens():
    for payload, code in [
        ({"pdb_id": "4PCI_A"}, "forbidden_exposure_token_4pci_or_2nj"),
        ({"candidate_id": "2NJ_candidate"}, "forbidden_exposure_token_4pci_or_2nj"),
        ({"lit_pcba": True}, "lit_pcba_membership_excluded"),
        ({"external_hold_87": True}, "external_hold_87_membership_excluded"),
        ({"exclusion_sets": ["lit_pcba"]}, "lit_pcba_membership_excluded"),
    ]:
        res = audit.audit_five_channel_leakage(
            safe_leakage_candidate(**payload)
        )
        assert res["accepted"] is False
        assert code in res["failure_codes"]


def test_joint_reclustering_101_plus_55_merges_to_148_below_target():
    existing = [f"e{i:03d}" for i in range(101)]
    new = [f"n{i:03d}" for i in range(55)]
    edges = [(f"n{2*i:03d}", f"n{2*i+1:03d}") for i in range(8)]
    res = audit.compute_joint_reclustering_net_gain(existing, new, edges)
    assert res["joint_total_clusters"] == 148
    assert res["net_new_clusters"] == 47
    assert res["existing_cluster_merge_loss"] == 0
    assert res["new_candidate_merge_loss"] == 8
    assert res["absorbed_into_existing_clusters"] == 0
    assert res["meets_target_150"] is False
    assert res["shortfall_to_target_150"] == 2
    assert res["meeting_150_alone_sufficient_for_sealing"] is False
    assert res["lock1_sealing_allowed"] is False
    assert res["additional_requirement_status"] == (
        "CONDITIONAL_MINIMUM_SHORTFALL_NOT_CONFIRMED_ACQUISITION"
    )
    assert res["plus_49_is_conditional_minimum_not_confirmed_acquisition"] is True


def test_joint_reclustering_150_meeting_never_allows_sealing():
    existing = [f"e{i:03d}" for i in range(101)]
    new = [f"n{i:03d}" for i in range(49)]
    res = audit.compute_joint_reclustering_net_gain(existing, new, [])
    assert res["joint_total_clusters"] == 150
    assert res["net_new_clusters"] == 49
    assert res["meets_target_150"] is True
    assert res["shortfall_to_target_150"] == 0
    assert res["meeting_150_alone_sufficient_for_sealing"] is False
    assert res["lock1_sealing_allowed"] is False


def test_joint_reclustering_existing_merge_and_absorption_losses():
    existing = ["e0", "e1", "e2"]
    new = ["n0", "n1", "n2"]
    res = audit.compute_joint_reclustering_net_gain(
        existing, new, [("e0", "e1"), ("n0", "e2")]
    )
    assert res["existing_cluster_merge_loss"] == 1
    assert res["absorbed_into_existing_clusters"] == 1
    assert res["absorbed_into_existing_cluster_ids"] == ["n0"]
    assert res["pure_new_clusters"] == 2
    assert res["new_candidate_merge_loss"] == 0
    assert res["joint_total_clusters"] == 4
    assert res["net_new_clusters"] == 1
    assert res["meets_target_150"] is False
    for edges in ([("missing", "e0")], [("e0",)]):
        with pytest.raises(audit.AuditInputError):
            audit.compute_joint_reclustering_net_gain(existing, new, edges)
    with pytest.raises(audit.AuditInputError):
        audit.compute_joint_reclustering_net_gain(["e0", "e0"], new, [])


def test_exposure_ledger_required_fields_and_transitions():
    ledger = audit.ExposureAccessLedger()
    entry = ledger.register_cluster("c1")
    assert set(entry.keys()) == set(audit.LEDGER_REQUIRED_FIELDS)
    assert list(entry.keys()) == list(audit.LEDGER_REQUIRED_FIELDS)
    assert entry["pre_path_b_status"] == "UNEXPOSED_INDEPENDENT_ELIGIBLE"
    assert entry["post_path_b_status"] == "UNEXPOSED_INDEPENDENT_ELIGIBLE"
    assert entry["path_a_reuse_eligible"] is True
    assert ledger.is_path_a_reuse_eligible("c1") is True
    exposed = ledger.record_path_b_exposure("c1", "evt-001")
    assert exposed["reference_access_event_id"] == "evt-001"
    assert exposed["post_path_b_status"] == "PATH_B_DIAGNOSTIC_EXPOSED"
    assert exposed["path_a_reuse_eligible"] is False
    assert exposed["development_feedback_flag"] is False
    assert ledger.get_status("c1") == "PATH_B_DIAGNOSTIC_EXPOSED"
    assert ledger.is_path_a_reuse_eligible("c1") is False
    assert (
        ledger.PATH_B_EXPOSURE_BEFORE_PATH_A_PROHIBITED is True
    )
    assert (
        ledger.AUTOMATIC_REUSE_AS_PATH_A_UNEXPOSED_INDEPENDENT_PROHIBITED
        is True
    )
    assert (
        ledger.DEFAULT_PATH_A_REUSE_ELIGIBLE_AFTER_PATH_B_ACCESS is False
    )
    with pytest.raises(ValueError):
        ledger.record_path_b_exposure("c1", "")
    with pytest.raises(ValueError):
        ledger.register_cluster("c2", pre_path_b_status="PATH_B_DIAGNOSTIC_EXPOSED")
    hist = ledger.register_cluster(
        "c3", pre_path_b_status="HISTORICAL_EXPOSED_EXCLUDED"
    )
    assert hist["path_a_reuse_eligible"] is False
    ext = ledger.register_cluster(
        "c4", pre_path_b_status="EXTERNAL_HOLD_EXCLUDED"
    )
    assert ext["path_a_reuse_eligible"] is False
    feedback = ledger.register_cluster(
        "c5", development_feedback_flag=True
    )
    assert feedback["post_path_b_status"] == "PATH_B_DIAGNOSTIC_EXPOSED"
    assert feedback["path_a_reuse_eligible"] is False
    snap = ledger.snapshot()
    assert snap["entry_count"] == 4
    assert snap["required_per_cluster_fields"] == list(
        audit.LEDGER_REQUIRED_FIELDS
    )
    assert snap["path_b_exposure_before_path_a_prohibited"] is True
    assert sum(snap["state_counts"].values()) == 4


def test_pre_evaluation_recheck_fail_closed_and_scenario2_fallback():
    ledger = audit.ExposureAccessLedger()
    ledger.register_cluster("c1")
    ledger.register_cluster("c2")
    clean = audit.run_pre_evaluation_non_exposure_recheck(
        ledger, ["c1", "c2"]
    )
    assert clean["recheck_passed"] is True
    assert clean["accepted"] is True
    assert clean["scenario_2_fallback_triggered"] is False
    assert clean["remaining_eligible_cluster_count"] == 2
    assert clean["lock1_sealing_allowed"] is False
    ledger.record_path_b_exposure("c2", "evt-002")
    recheck = audit.run_pre_evaluation_non_exposure_recheck(
        ledger, ["c1", "c2"]
    )
    assert recheck["recheck_passed"] is False
    assert recheck["accepted"] is False
    assert recheck["status"] == "FAIL_CLOSED"
    assert recheck["fail_closed"] is True
    assert recheck["fail_closed_state"] == "UNKNOWN"
    assert recheck["disqualified_clusters"] == ["c2"]
    assert recheck["surviving_eligible_clusters"] == ["c1"]
    assert recheck["counting_eligible_clusters"] == []
    assert recheck["remaining_eligible_cluster_count"] == 0
    assert recheck["scenario_2_fallback_triggered"] is True
    assert recheck["fallback_sequence"] == (
        "SCENARIO_2_PATH_B_FIRST_EXPOSURE_OCCURS_EMERGENCY_FALLBACK_ONLY"
    )
    assert recheck["post_path_b_exposure_required_fresh_clusters"] == 150
    assert recheck["fresh_clusters_required"] == 150
    assert recheck["fresh_clusters_must_be_separate_from_existing_101"] is True
    assert (
        recheck["existing_101_cannot_count_toward_150_after_exposure"] is True
    )
    assert (
        recheck["sealing_time_eligibility_is_not_permanent_guarantee"] is True
    )
    assert recheck["lock1_sealing_allowed"] is False
    assert recheck["sealing_executed"] is False


def test_pre_evaluation_recheck_feedback_and_missing_ledger_fail_closed():
    entries = [
        {
            "cluster_id": "lead",
            "pre_path_b_status": "UNEXPOSED_INDEPENDENT_ELIGIBLE",
            "reference_access_event_id": None,
            "post_path_b_status": "PATH_B_DIAGNOSTIC_EXPOSED",
            "development_feedback_flag": True,
            "path_a_reuse_eligible": False,
        }
    ]
    res = audit.run_pre_evaluation_non_exposure_recheck(entries, ["lead"])
    assert res["recheck_passed"] is False
    assert res["scenario_2_fallback_triggered"] is True
    assert res["disqualified_clusters"] == ["lead"]
    missing = audit.run_pre_evaluation_non_exposure_recheck(entries, ["lead", "ghost"])
    assert missing["recheck_passed"] is False
    assert "ghost" in missing["missing_ledger_clusters"]
    assert missing["scenario_2_fallback_triggered"] is True


def test_checklist_six_exact_conditions_and_sealing_never_allowed():
    empty = audit.evaluate_path_a_lock1_checklist()
    assert empty["required_count"] == 6
    assert empty["satisfied_count"] == 0
    assert empty["satisfied_fraction"] == "0/6"
    assert [c["id"] for c in empty["conditions"]] == list(
        audit.PATH_A_LOCK1_CHECKLIST_CONDITION_IDS
    )
    assert empty["sealing_executed"] is False
    assert empty["lock1_sealing_allowed"] is False
    assert empty["path_a_authorized_now"] is False
    evidence = {cid: True for cid in audit.PATH_A_LOCK1_CHECKLIST_CONDITION_IDS}
    full = audit.evaluate_path_a_lock1_checklist(evidence)
    assert full["satisfied_count"] == 6
    assert full["all_conditions_satisfied"] is True
    assert full["missing_condition_ids"] == []
    assert full["sealing_executed"] is False
    assert full["lock1_sealing_allowed"] is False
    assert full["sealing_allowed_now"] is False
    assert full["path_a_authorized_now"] is False
    assert full["meeting_150_alone_sufficient_for_sealing"] is False
    assert full["gates"]["G4"] == "BLOCKED"
    assert full["gates"]["G6"] == "BLOCKED"
    assert full["gates"]["R4.1"] == "BLOCKED"
    assert full["gates"]["G_POSE_DIAG"] is False
    assert full["gates"]["lock1_sealing_allowed"] is False
    assert full["gates"]["locked_v1_exists"] is False
    assert full["gates"]["vault_sealed"] is False
    assert full["gates"]["real_execution_authorized"] is False
    assert full["gates"]["authorized_independent_evaluation_units"] == 0
    assert all(v is False for v in full["claim_flags"].values())
    count_form = audit.evaluate_path_a_lock1_checklist(
        {
            "unexposed_independent_clusters": 150,
            "leakage_reaudit_completed": True,
            "unresolved_leakage_overlap_count": 0,
            "w3_geometry_intake_gate_passed": True,
            "locked_v1_exists": True,
            "sealed_truth_present": True,
            "g6_lock1_gate_satisfied": True,
            "explicit_owner_sealing_approval": True,
        }
    )
    assert count_form["satisfied_count"] == 6
    assert count_form["lock1_sealing_allowed"] is False


def test_module_is_stdlib_only_without_local_home_paths():
    import ast
    from pathlib import Path

    source = Path(audit.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    allowed = {
        "__future__", "copy", "datetime", "itertools", "math", "re", "typing",
    }
    assert imported <= allowed
    # Ensure no user-specific absolute home path prefix appears in source.
    assert "/" + "home" not in source


def ledger_entry(cluster_id, **updates):
    entry = {
        "cluster_id": cluster_id,
        "pre_path_b_status": "UNEXPOSED_INDEPENDENT_ELIGIBLE",
        "reference_access_event_id": None,
        "post_path_b_status": "UNEXPOSED_INDEPENDENT_ELIGIBLE",
        "development_feedback_flag": False,
        "path_a_reuse_eligible": True,
    }
    entry.update(updates)
    return entry


def test_ledger_lossless_round_trip_core_and_stricter_post_states():
    entries = [
        ledger_entry("clean"),
        ledger_entry(
            "path_b",
            reference_access_event_id="evt-b",
            post_path_b_status="PATH_B_DIAGNOSTIC_EXPOSED",
            path_a_reuse_eligible=False,
        ),
        ledger_entry(
            "exposed_alias",
            reference_access_event_id="evt-alias",
            post_path_b_status="EXPOSED_PATH_B",
            path_a_reuse_eligible=False,
        ),
        ledger_entry(
            "feedback_tainted",
            development_feedback_flag=True,
            post_path_b_status="DEVELOPMENT_FEEDBACK_TAINTED",
            path_a_reuse_eligible=False,
        ),
        ledger_entry(
            "legacy_excluded",
            post_path_b_status="EXCLUDED_LEGACY",
            path_a_reuse_eligible=False,
        ),
        ledger_entry(
            "historical",
            pre_path_b_status="HISTORICAL_EXPOSED_EXCLUDED",
            post_path_b_status="HISTORICAL_EXPOSED_EXCLUDED",
            path_a_reuse_eligible=False,
        ),
        ledger_entry(
            "external",
            pre_path_b_status="EXTERNAL_HOLD_EXCLUDED",
            post_path_b_status="EXTERNAL_HOLD_EXCLUDED",
            path_a_reuse_eligible=False,
        ),
    ]
    ledger = audit.ExposureAccessLedger.from_entries(entries)
    round_tripped = {
        e["cluster_id"]: e for e in ledger.to_entries()
    }
    for expected in entries:
        assert round_tripped[expected["cluster_id"]] == expected
    restored = audit.ExposureAccessLedger.from_entries(ledger.to_entries())
    assert restored.to_entries() == ledger.to_entries()
    init_ledger = audit.ExposureAccessLedger(entries=entries)
    assert init_ledger.to_entries() == ledger.to_entries()
    assert ledger.get_status("exposed_alias") == "EXPOSED_PATH_B"
    assert ledger.is_path_a_reuse_eligible("exposed_alias") is False
    assert (
        ledger.get_status("feedback_tainted")
        == "DEVELOPMENT_FEEDBACK_TAINTED"
    )
    assert ledger.get_status("legacy_excluded") == "EXCLUDED_LEGACY"
    assert ledger.is_path_a_reuse_eligible("legacy_excluded") is False
    snap = ledger.snapshot()
    assert snap["entry_count"] == 7
    assert sum(snap["state_counts"].values()) == 7
    assert snap["state_counts"]["EXPOSED_PATH_B"] == 1
    assert snap["state_counts"]["DEVELOPMENT_FEEDBACK_TAINTED"] == 1
    assert snap["state_counts"]["EXCLUDED_LEGACY"] == 1


def test_ledger_rejects_duplicate_cluster_id_entries_and_cluster_ids():
    duplicate_entries = [ledger_entry("dup"), ledger_entry("dup")]
    with pytest.raises(audit.AuditInputError, match="duplicate"):
        audit.ExposureAccessLedger.from_entries(duplicate_entries)
    with pytest.raises(audit.AuditInputError, match="duplicate"):
        audit.ExposureAccessLedger(entries=duplicate_entries)
    with pytest.raises(audit.AuditInputError, match="duplicate"):
        audit.ExposureAccessLedger(entries=[ledger_entry("dup")], cluster_ids=["dup"])
    with pytest.raises(audit.AuditInputError, match="duplicate"):
        audit.ExposureAccessLedger(cluster_ids=["dup", "dup"])


@pytest.mark.parametrize(
    "tampered",
    [
        ledger_entry(
            "bad_pre",
            pre_path_b_status="HISTORICAL_EXPOSED_EXCLUDED",
            post_path_b_status="UNEXPOSED_INDEPENDENT_ELIGIBLE",
            path_a_reuse_eligible=True,
        ),
        ledger_entry(
            "bad_event",
            reference_access_event_id="evt-1",
            post_path_b_status="UNEXPOSED_INDEPENDENT_ELIGIBLE",
            path_a_reuse_eligible=True,
        ),
        ledger_entry(
            "bad_feedback",
            development_feedback_flag=True,
            post_path_b_status="UNEXPOSED_INDEPENDENT_ELIGIBLE",
            path_a_reuse_eligible=True,
        ),
        ledger_entry(
            "bad_eligible",
            reference_access_event_id="evt-2",
            post_path_b_status="EXPOSED_PATH_B",
            path_a_reuse_eligible=True,
        ),
        ledger_entry(
            "bad_core_eligible",
            post_path_b_status="PATH_B_DIAGNOSTIC_EXPOSED",
            path_a_reuse_eligible=True,
        ),
        ledger_entry(
            "bad_shorthand",
            pre_path_b_status="HISTORICAL_EXPOSED_EXCLUDED",
            post_path_b_status="UNEXPOSED",
            path_a_reuse_eligible=True,
        ),
        ledger_entry(
            "bad_feedback_flag_only",
            development_feedback_flag=True,
            post_path_b_status="UNEXPOSED",
            path_a_reuse_eligible=True,
        ),
    ],
)
def test_ledger_tampered_state_inconsistency_rejected(tampered):
    with pytest.raises(audit.AuditInputError, match="LEDGER_STATE_INCONSISTENCY"):
        audit.ExposureAccessLedger.from_entries([tampered])
    with pytest.raises(audit.AuditInputError, match="LEDGER_STATE_INCONSISTENCY"):
        audit.ExposureAccessLedger(entries=[tampered])


@pytest.mark.parametrize(
    "field,value",
    [
        ("development_feedback_flag", 1),
        ("development_feedback_flag", "false"),
        ("development_feedback_flag", None),
        ("path_a_reuse_eligible", 1),
        ("path_a_reuse_eligible", "true"),
        ("path_a_reuse_eligible", None),
    ],
)
def test_ledger_rejects_invalid_exact_bool_types(field, value):
    entry = ledger_entry("bad-bool")
    entry[field] = value
    with pytest.raises(audit.AuditInputError, match="LEDGER_STATE_INCONSISTENCY"):
        audit.ExposureAccessLedger.from_entries([entry])


@pytest.mark.parametrize(
    "mutator",
    [
        lambda e: e.pop("post_path_b_status"),
        lambda e: e.pop("path_a_reuse_eligible"),
        lambda e: e.pop("reference_access_event_id"),
        lambda e: e.update(cluster_id=""),
        lambda e: e.update(cluster_id=None),
        lambda e: e.update(pre_path_b_status="UNKNOWN_PRE"),
        lambda e: e.update(post_path_b_status="UNKNOWN_POST"),
        lambda e: e.update(reference_access_event_id=""),
    ],
)
def test_ledger_rejects_malformed_and_unknown_status_entries(mutator):
    entry = ledger_entry("malformed")
    mutator(entry)
    with pytest.raises(audit.AuditInputError):
        audit.ExposureAccessLedger.from_entries([entry])


def test_recheck_missing_ledger_entry_fail_closed_without_auto_register():
    ledger = audit.ExposureAccessLedger()
    ledger.register_cluster("present")
    before = ledger.entries
    res = audit.run_pre_evaluation_non_exposure_recheck(
        ledger, ["present", "missing"]
    )
    assert ledger.entries == before
    assert "missing" not in ledger
    assert len(ledger) == 1
    assert res["missing_from_ledger_cluster_ids"] == ["missing"]
    assert res["missing_ledger_clusters"] == ["missing"]
    assert "missing" in res["disqualified_cluster_ids"]
    assert "missing" in res["disqualified_clusters"]
    assert res["recheck_passed"] is False
    assert res["accepted"] is False
    assert res["status"] == "FAIL_CLOSED"
    assert res["scenario"] == "SCENARIO_2_FRESH_150_CLUSTERS_REQUIRED"
    assert res["fallback_sequence"] == (
        "SCENARIO_2_PATH_B_FIRST_EXPOSURE_OCCURS_EMERGENCY_FALLBACK_ONLY"
    )
    assert res["lock1_sealing_allowed"] is False
    assert res["sealing_executed"] is False
    assert "MISSING_LEDGER_ENTRY" in res["fail_closed_reason"]
    assert "MISSING_LEDGER_ENTRY" in res["fail_closed_reasons"]
    assert res["scenario_2_fallback_triggered"] is True
    assert res["counting_eligible_clusters"] == []
    assert res["fresh_clusters_required"] == 150
    assert res["G4"] == "BLOCKED"
    assert res["G6"] == "BLOCKED"
    assert res["R4.1"] == "BLOCKED"
    assert res["G_POSE_DIAG"] is False
    assert all(v is False for v in res["claim_flags"].values())
    assert res["claim_flags_all_false"] is True


def test_recheck_empty_and_duplicate_sealed_ids_raise_fail_closed():
    ledger = audit.ExposureAccessLedger(cluster_ids=["c1", "c2"])
    with pytest.raises(audit.AuditInputError):
        audit.run_pre_evaluation_non_exposure_recheck(ledger, [])
    with pytest.raises(audit.AuditInputError):
        audit.run_pre_evaluation_non_exposure_recheck(
            ledger, ["c1", "c1"]
        )
    with pytest.raises(audit.AuditInputError):
        audit.run_pre_evaluation_non_exposure_recheck(
            audit.ExposureAccessLedger(), None
        )


def test_recheck_sequence_entries_restored_strictly_via_from_entries():
    entries = [
        ledger_entry("clean"),
        ledger_entry(
            "tainted",
            development_feedback_flag=True,
            post_path_b_status="DEVELOPMENT_FEEDBACK_TAINTED",
            path_a_reuse_eligible=False,
        ),
        ledger_entry(
            "legacy",
            post_path_b_status="EXCLUDED_LEGACY",
            path_a_reuse_eligible=False,
        ),
    ]
    res = audit.run_pre_evaluation_non_exposure_recheck(
        entries, ["clean", "tainted", "legacy"]
    )
    assert res["recheck_passed"] is False
    assert res["scenario"] == "SCENARIO_2_FRESH_150_CLUSTERS_REQUIRED"
    assert res["disqualified_cluster_ids"] == ["legacy", "tainted"]
    assert res["surviving_eligible_clusters"] == ["clean"]
    assert res["counting_eligible_clusters"] == []
    assert res["fresh_clusters_required"] == 150
    assert res["fallback_sequence"] == (
        "SCENARIO_2_PATH_B_FIRST_EXPOSURE_OCCURS_EMERGENCY_FALLBACK_ONLY"
    )
    assert res["lock1_sealing_allowed"] is False
    assert res["sealing_executed"] is False
    with pytest.raises(audit.AuditInputError, match="duplicate"):
        audit.run_pre_evaluation_non_exposure_recheck(
            [ledger_entry("dup"), ledger_entry("dup")], ["dup"]
        )
    bad = ledger_entry(
        "tampered",
        post_path_b_status="EXPOSED_PATH_B",
        path_a_reuse_eligible=True,
    )
    with pytest.raises(audit.AuditInputError, match="LEDGER_STATE_INCONSISTENCY"):
        audit.run_pre_evaluation_non_exposure_recheck([bad], ["tampered"])


def test_recheck_clean_restored_stricter_ledger_passes_only_unexposed():
    entries = [
        ledger_entry("ok"),
        ledger_entry(
            "legacy",
            post_path_b_status="EXCLUDED_LEGACY",
            path_a_reuse_eligible=False,
        ),
    ]
    res = audit.run_pre_evaluation_non_exposure_recheck(entries, ["ok"])
    assert res["recheck_passed"] is True
    assert res["scenario"] == "SCENARIO_1_PATH_A_FIRST_LOCK1_PRIORITY"
    assert res["lock1_sealing_allowed"] is False
    assert res["sealing_executed"] is False


def canonical_five_channel_candidate(**updates):
    candidate = {
        "ligand_ecfp4_tanimoto": 0.10,
        "P": 10,
        "A": 100,
        "B": 100,
        "I": 1,
        "local_alignment_identity": 0.10,
        "local_alignment_length": 10,
        "pocket_similarity": 0.10,
        "tm_score": 0.10,
    }
    candidate.update(updates)
    return candidate


def test_pr664_empty_leakage_candidate_fails_closed_with_all_five_missing_codes():
    res = audit.audit_five_channel_leakage({})
    assert res["accepted"] is False
    assert res["leakage_free"] is False
    assert res["status"] != "LEAKAGE_FREE"
    assert res["status"] == "FAIL_CLOSED"
    for index in range(1, 6):
        code = f"channel_{index}_evidence_missing_fail_closed"
        assert code in res["failure_codes"]
    assert res["missing_evidence_channels"] == [1, 2, 3, 4, 5]
    assert res["all_channels_have_evidence"] is False
    channel_keys = (
        "channel_1_exact_duplicates_and_ligand_overlap",
        "channel_2_full_chain_paired_global",
        "channel_3_local_domain_alignment",
        "channel_4_pocket_similarity",
        "channel_5_structure_tm_score",
    )
    for index, key in enumerate(channel_keys, start=1):
        channel = res["channels"][key]
        assert channel["triggered"] is True
        assert f"channel_{index}_evidence_missing_fail_closed" in channel[
            "failure_codes"
        ]
        assert channel["evidence_missing"] is True


@pytest.mark.parametrize(
    "channel_number,keys_to_remove",
    [
        (1, ("ligand_ecfp4_tanimoto",)),
        (2, ("P", "A", "B", "I")),
        (2, ("P",)),
        (3, ("local_alignment_identity", "local_alignment_length")),
        (3, ("local_alignment_length",)),
        (4, ("pocket_similarity",)),
        (5, ("tm_score",)),
    ],
)
def test_pr664_omitting_any_single_channel_fails_closed(
    channel_number, keys_to_remove
):
    baseline = canonical_five_channel_candidate()
    assert audit.audit_five_channel_leakage(baseline)["accepted"] is True
    candidate = dict(baseline)
    for key in keys_to_remove:
        candidate.pop(key, None)
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert res["status"] != "LEAKAGE_FREE"
    assert (
        f"channel_{channel_number}_evidence_missing_fail_closed"
        in res["failure_codes"]
    )


def test_pr664_validated_no_hit_passes_cleanly_when_other_channels_pass():
    candidate = {
        "ligand_ecfp4_tanimoto": 0.10,
        "P": 10,
        "A": 100,
        "B": 100,
        "I": 1,
        "channel_3_no_hit": True,
        "channel_4_no_hit": True,
        "tm_score": 0.10,
    }
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is True
    assert res["leakage_free"] is True
    assert res["status"] == "LEAKAGE_FREE"
    assert res["failure_codes"] == []
    assert res["missing_evidence_channels"] == []
    assert res["channels"]["channel_3_local_domain_alignment"]["no_hit"] is True
    assert res["channels"]["channel_4_pocket_similarity"]["no_hit"] is True
    all_nohit_top = {
        f"channel_{index}_no_hit": True for index in range(1, 6)
    }
    assert audit.audit_five_channel_leakage(all_nohit_top)["accepted"] is True
    all_nohit_nested = {
        "channel_1_exact_duplicates_and_ligand_overlap": {"no_hit": True},
        "channel_2_full_chain_paired_global": {"no_hit": True},
        "channel_3_local_domain_alignment": {"no_hit": True},
        "channel_4_pocket_similarity": {"no_hit": True},
        "channel_5_structure_tm_score": {"no_hit": True},
    }
    nested = audit.audit_five_channel_leakage(all_nohit_nested)
    assert nested["accepted"] is True
    assert nested["missing_evidence_channels"] == []


@pytest.mark.parametrize("bad_no_hit", [1, "true", "yes", None, []])
def test_pr664_non_bool_no_hit_fails_closed(bad_no_hit):
    candidate = canonical_five_channel_candidate()
    candidate.pop("local_alignment_identity")
    candidate.pop("local_alignment_length")
    candidate["channel_3_no_hit"] = bad_no_hit
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert res["status"] != "LEAKAGE_FREE"
    assert "channel_3_no_hit_invalid_fail_closed" in res["failure_codes"]
    # Invalid no_hit also supplied alongside metrics must fail closed.
    with_metric = canonical_five_channel_candidate(channel_3_no_hit=bad_no_hit)
    res2 = audit.audit_five_channel_leakage(with_metric)
    assert res2["accepted"] is False
    assert "channel_3_no_hit_invalid_fail_closed" in res2["failure_codes"]


def test_pr664_no_hit_false_without_metrics_fails_closed():
    candidate = canonical_five_channel_candidate()
    candidate.pop("local_alignment_identity")
    candidate.pop("local_alignment_length")
    candidate["channel_3_no_hit"] = False
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert "channel_3_evidence_missing_fail_closed" in res["failure_codes"]
    nested = {
        "ligand_ecfp4_tanimoto": 0.10,
        "P": 10,
        "A": 100,
        "B": 100,
        "I": 1,
        "channel_3_local_domain_alignment": {"no_hit": False},
        "channel_4_no_hit": True,
        "tm_score": 0.10,
    }
    res_nested = audit.audit_five_channel_leakage(nested)
    assert res_nested["accepted"] is False
    assert (
        "channel_3_evidence_missing_fail_closed"
        in res_nested["failure_codes"]
    )


def test_pr664_no_hit_true_cannot_bypass_violating_metrics():
    tanimoto_conflict = canonical_five_channel_candidate(
        channel_1_no_hit=True, ligand_ecfp4_tanimoto=0.90
    )
    res1 = audit.audit_five_channel_leakage(tanimoto_conflict)
    assert res1["accepted"] is False
    assert res1["status"] != "LEAKAGE_FREE"
    assert "ligand_ecfp4_tanimoto_ge_0_85" in res1["failure_codes"]
    tm_conflict = canonical_five_channel_candidate(
        channel_5_no_hit=True, tm_score=0.65
    )
    res2 = audit.audit_five_channel_leakage(tm_conflict)
    assert res2["accepted"] is False
    assert "structure_tm_score_leakage_ge_threshold" in res2["failure_codes"]
    nested_conflict = canonical_five_channel_candidate()
    nested_conflict["channel_5_structure_tm_score"] = {
        "no_hit": True,
        "tm_score": 0.65,
    }
    res3 = audit.audit_five_channel_leakage(nested_conflict)
    assert res3["accepted"] is False
    assert "structure_tm_score_leakage_ge_threshold" in res3["failure_codes"]


def test_pr664_nested_new_channel_metrics_supported():
    candidate = {
        "channel_1_exact_duplicates_and_ligand_overlap": {
            "ligand_ecfp4_tanimoto": 0.10
        },
        "channel_2_full_chain_paired_global": {
            "P": 10,
            "A": 100,
            "B": 100,
            "I": 1,
        },
        "channel_3_local_domain_alignment": {
            "identity": 0.10,
            "length": 10,
        },
        "channel_4_pocket_similarity": {"pocket_similarity": 0.10},
        "channel_5_structure_tm_score": {"tm_score": 0.10},
    }
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is True
    assert res["status"] == "LEAKAGE_FREE"


def test_s284_astra_01_exact_counterexample_fails_closed_with_conflict_and_hit_codes():
    candidate = {
        "channel_1_no_hit": True,
        "channel_2": {
            "no_hit": True,
            "P": 100,
            "A": 100,
            "B": 100,
            "I": 10,
        },
        "P": 100,
        "A": 100,
        "B": 100,
        "I": 40,
        "channel_3_no_hit": True,
        "channel_4_no_hit": True,
        "channel_5_no_hit": True,
    }
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert res["status"] != "LEAKAGE_FREE"
    assert res["status"] == "FAIL_CLOSED"
    assert (
        "channel_2_conflicting_duplicate_metric_fail_closed"
        in res["failure_codes"]
    )
    assert (
        "full_chain_paired_global_leakage_ge_threshold"
        in res["failure_codes"]
    )
    channel = res["channels"]["channel_2_full_chain_paired_global"]
    assert channel["conflicting_duplicate_metric"] is True
    assert channel["metric_values_by_field"]["I"] == [10, 40]
    assert channel["triggered"] is True


@pytest.mark.parametrize(
    "channel_number,candidate,expected_codes",
    [
        (
            1,
            {
                "channel_1_exact_duplicates_and_ligand_overlap": {
                    "ligand_ecfp4_tanimoto": 0.10
                },
                "ligand_ecfp4_tanimoto": 0.90,
                "P": 10,
                "A": 100,
                "B": 100,
                "I": 1,
                "channel_3_no_hit": True,
                "channel_4_no_hit": True,
                "tm_score": 0.10,
            },
            (
                "channel_1_conflicting_duplicate_metric_fail_closed",
                "ligand_ecfp4_tanimoto_ge_0_85",
            ),
        ),
        (
            3,
            {
                "ligand_ecfp4_tanimoto": 0.10,
                "P": 10,
                "A": 100,
                "B": 100,
                "I": 1,
                "channel_3_local_domain_alignment": {
                    "local_alignment_identity": 0.10,
                    "local_alignment_length": 50,
                },
                "local_domain_identity": 0.60,
                "channel_4_no_hit": True,
                "tm_score": 0.10,
            },
            (
                "channel_3_conflicting_duplicate_metric_fail_closed",
                "local_domain_alignment_leakage_ge_threshold",
            ),
        ),
        (
            4,
            {
                "ligand_ecfp4_tanimoto": 0.10,
                "P": 10,
                "A": 100,
                "B": 100,
                "I": 1,
                "channel_3_no_hit": True,
                "channel_4_pocket_similarity": {
                    "pocket_similarity": 0.10
                },
                "pocket_similarity": 0.95,
                "tm_score": 0.10,
            },
            (
                "channel_4_conflicting_duplicate_metric_fail_closed",
                "pocket_similarity_leakage_ge_threshold",
            ),
        ),
        (
            5,
            {
                "ligand_ecfp4_tanimoto": 0.10,
                "P": 10,
                "A": 100,
                "B": 100,
                "I": 1,
                "channel_3_no_hit": True,
                "channel_4_no_hit": True,
                "channel_5_structure_tm_score": {"tm_score": 0.10},
                "tm_score": 0.65,
            },
            (
                "channel_5_conflicting_duplicate_metric_fail_closed",
                "structure_tm_score_leakage_ge_threshold",
            ),
        ),
    ],
)
def test_s284_astra_01_nested_vs_top_conflicts_on_channels_1_3_4_5(
    channel_number, candidate, expected_codes
):
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert res["status"] != "LEAKAGE_FREE"
    for code in expected_codes:
        assert code in res["failure_codes"]
    assert res["channels"][
        {
            1: "channel_1_exact_duplicates_and_ligand_overlap",
            3: "channel_3_local_domain_alignment",
            4: "channel_4_pocket_similarity",
            5: "channel_5_structure_tm_score",
        }[channel_number]
    ]["conflicting_duplicate_metric"] is True


@pytest.mark.parametrize(
    "channel_number,nested_key,top_key,section_payload",
    [
        (
            1,
            "channel_1_exact_duplicates_and_ligand_overlap",
            "channel_1_no_hit",
            {"no_hit": True},
        ),
        (
            2,
            "channel_2",
            "channel_2_no_hit",
            {"no_hit": True},
        ),
        (
            3,
            "channel_3_local_domain_alignment",
            "channel_3_no_hit",
            {"no_hit": True},
        ),
        (
            4,
            "channel_4_pocket_similarity",
            "channel_4_no_hit",
            {"no_hit": True},
        ),
        (
            5,
            "channel_5_structure_tm_score",
            "channel_5_no_hit",
            {"no_hit": True},
        ),
    ],
)
def test_s284_astra_01_conflicting_no_hit_flags_across_nested_and_top_fail_closed(
    channel_number, nested_key, top_key, section_payload
):
    candidate = canonical_five_channel_candidate()
    candidate[nested_key] = dict(section_payload)
    candidate[top_key] = False
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert res["status"] != "LEAKAGE_FREE"
    assert (
        f"channel_{channel_number}_conflicting_no_hit_fail_closed"
        in res["failure_codes"]
    )


def test_s284_astra_01_conflicting_metric_below_threshold_still_fails_closed():
    candidate = {
        "ligand_ecfp4_tanimoto": 0.10,
        "P": 10,
        "A": 100,
        "B": 100,
        "I": 1,
        "channel_3_local_domain_alignment": {
            "local_alignment_identity": 0.10,
            "local_alignment_length": 10,
        },
        "local_domain_identity": 0.20,
        "channel_4_no_hit": True,
        "tm_score": 0.10,
    }
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        in res["failure_codes"]
    )
    assert (
        "local_domain_alignment_leakage_ge_threshold"
        not in res["failure_codes"]
    )


def test_s284_astra_01_identical_duplicates_allowed_across_nested_and_top():
    candidate = {
        "channel_1": {"ligand_ecfp4_tanimoto": 0.10},
        "ligand_ecfp4_tanimoto": 0.10,
        "channel_2": {"P": 10, "A": 100, "B": 100, "I": 1},
        "P": 10,
        "A": 100,
        "B": 100,
        "I": 1,
        "channel_3": {"identity": 0.10, "length": 10},
        "local_alignment_identity": 0.10,
        "local_alignment_length": 10,
        "channel_4": {"pocket_similarity": 0.10},
        "pocket_similarity": 0.10,
        "channel_5": {"tm_score": 0.10},
        "tm_score": 0.10,
    }
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is True
    assert res["status"] == "LEAKAGE_FREE"


def test_s284_astra_01_incompatible_bool_vs_int_duplicate_fails_closed():
    candidate = {
        "channel_1_no_hit": True,
        "channel_2": {"no_hit": True, "P": 100, "A": 100, "B": 100, "I": 10},
        "P": 100,
        "A": 100,
        "B": 100,
        "I": True,
        "channel_3_no_hit": True,
        "channel_4_no_hit": True,
        "channel_5_no_hit": True,
    }
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert (
        "channel_2_conflicting_duplicate_metric_fail_closed"
        in res["failure_codes"]
    )
    assert "channel_2_non_finite_or_invalid_metric" in res["failure_codes"]


def test_s285_astra_n01_mapping_top_level_I_with_nested_I_fails_closed():
    candidate = {
        "channel_1_no_hit": True,
        "channel_2": {"P": 100, "A": 100, "B": 100, "I": 10},
        "I": {},
        "channel_3_no_hit": True,
        "channel_4_no_hit": True,
        "channel_5_no_hit": True,
    }
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert res["status"] != "LEAKAGE_FREE"
    assert res["status"] == "FAIL_CLOSED"
    assert (
        "channel_2_conflicting_duplicate_metric_fail_closed"
        in res["failure_codes"]
    )
    assert "channel_2_non_finite_or_invalid_metric" in res["failure_codes"]
    channel = res["channels"]["channel_2_full_chain_paired_global"]
    assert channel["conflicting_duplicate_metric"] is True
    assert channel["triggered"] is True


@pytest.mark.parametrize(
    "mutate,expected_code",
    [
        (
            lambda c: c.update(tm_score={}),
            "channel_5_invalid_metric_fail_closed",
        ),
        (
            lambda c: c.update(ligand_ecfp4_tanimoto={}),
            "ligand_ecfp4_tanimoto_invalid_fail_closed",
        ),
        (
            lambda c: c.update(channel_1_no_hit={}),
            "channel_1_no_hit_invalid_fail_closed",
        ),
        (
            lambda c: c.update(
                channel_2={"P": 100, "A": 100, "B": 100, "I": {}}
            ),
            "channel_2_non_finite_or_invalid_metric",
        ),
        (
            lambda c: c.update(
                channel_2={
                    "P": 100,
                    "A": 100,
                    "B": 100,
                    "I": 10,
                },
                channel_2_no_hit={},
            ),
            "channel_2_no_hit_invalid_fail_closed",
        ),
        (
            lambda c: c.update(pocket_similarity={}),
            "channel_4_invalid_metric_fail_closed",
        ),
    ],
)
def test_s285_astra_n01_mapping_typed_scalar_metrics_fail_closed(
    mutate, expected_code
):
    candidate = {
        "channel_1_no_hit": True,
        "P": 100,
        "A": 100,
        "B": 100,
        "I": 10,
        "channel_3_no_hit": True,
        "channel_4_no_hit": True,
        "tm_score": 0.10,
    }
    mutate(candidate)
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert res["status"] != "LEAKAGE_FREE"
    assert expected_code in res["failure_codes"]


def test_pr664_codex10_pdb_duplicate_case_insensitive_exact_counterexample():
    res = audit.audit_five_channel_leakage(
        safe_leakage_candidate(pdb_id="1ABC"),
        known_pdb_ids={"1abc"},
    )
    assert res["accepted"] is False
    assert res["status"] != "LEAKAGE_FREE"
    assert "exact_pdb_id_duplicate" in res["failure_codes"]
    channel_1 = res["channels"]["channel_1_exact_duplicates_and_ligand_overlap"]
    assert channel_1["triggered"] is True
    assert "exact_pdb_id_duplicate" in channel_1["failure_codes"]


@pytest.mark.parametrize(
    "candidate_pdb_id,known_pdb_id",
    [
        ("1abc", "1ABC"),
        (" 1AbC ", "1ABC"),
        ("1ABC", " 1aBc "),
        (" 1AbC ", " 1aBc "),
    ],
)
def test_pr664_codex10_pdb_duplicate_reverse_case_and_whitespace(
    candidate_pdb_id, known_pdb_id
):
    res = audit.audit_five_channel_leakage(
        safe_leakage_candidate(pdb_id=candidate_pdb_id),
        known_pdb_ids={known_pdb_id},
    )
    assert res["accepted"] is False
    assert "exact_pdb_id_duplicate" in res["failure_codes"]


@pytest.mark.parametrize(
    "candidate_inchikey,known_inchikey",
    [
        ("SAFE-INCHI-KEY", "safe-inchi-key"),
        ("safe-inchi-key", "SAFE-INCHI-KEY"),
        (" SafE-InChI-Key ", "safe-inchi-key"),
    ],
)
def test_pr664_codex10_inchikey_duplicate_case_insensitive(
    candidate_inchikey, known_inchikey
):
    res = audit.audit_five_channel_leakage(
        safe_leakage_candidate(inchikey=candidate_inchikey),
        known_inchikeys={known_inchikey},
    )
    assert res["accepted"] is False
    assert res["status"] != "LEAKAGE_FREE"
    assert "exact_inchikey_duplicate" in res["failure_codes"]


def test_pr664_codex10_nested_candidate_pdb_id_case_insensitive():
    candidate = safe_leakage_candidate()
    candidate.pop("pdb_id")
    candidate["channel_1"] = {"pdb_id": "1abc"}
    res = audit.audit_five_channel_leakage(
        candidate, known_pdb_ids={"1ABC"}
    )
    assert res["accepted"] is False
    assert "exact_pdb_id_duplicate" in res["failure_codes"]


def test_pr664_codex10_forbidden_token_case_insensitivity_consistent():
    for token in ("4pci", "2Nj", " 4pci "):
        eligibility = audit.audit_candidate_eligibility(
            eligible_candidate(candidate_id=token)
        )
        assert eligibility["accepted"] is False
        assert (
            "forbidden_exposure_token_4pci_or_2nj"
            in eligibility["failure_codes"]
        )
        leakage = audit.audit_five_channel_leakage(
            safe_leakage_candidate(pdb_id=token)
        )
        assert leakage["accepted"] is False
        assert (
            "forbidden_exposure_token_4pci_or_2nj"
            in leakage["failure_codes"]
        )


def test_pr664_codex13_explicit_and_legacy_channel3_metrics_pass_together():
    candidate = safe_leakage_candidate(
        local_alignment_identity=0.20,
        local_alignment_length=20,
    )
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is True
    assert res["status"] == "LEAKAGE_FREE"
    assert res["failure_codes"] == []
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        not in res["failure_codes"]
    )
    channel_3 = res["channels"]["channel_3_local_domain_alignment"]
    assert channel_3["conflicting_duplicate_metric"] is False
    assert channel_3["metric_evidence_present"] is True
    assert channel_3["evidence_source"] == "explicit_local_domain"
    assert channel_3["metrics"]["explicit_local_identity"] == 0.20
    assert channel_3["metrics"]["explicit_local_length"] == 20.0
    assert channel_3["metrics"]["legacy_identity"] == 0.10
    assert channel_3["metrics"]["legacy_length"] == 10.0


def test_pr664_codex13_explicit_safe_but_violating_legacy_metrics_fail_closed():
    local_violation = safe_leakage_candidate(
        local_alignment_identity=0.20,
        local_alignment_length=20,
        fident=0.50,
        alnlen=60,
    )
    res1 = audit.audit_five_channel_leakage(local_violation)
    assert res1["accepted"] is False
    assert (
        "local_domain_alignment_leakage_ge_threshold"
        in res1["failure_codes"]
    )
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        not in res1["failure_codes"]
    )
    span_violation = safe_leakage_candidate(
        local_alignment_identity=0.20,
        local_alignment_length=20,
        fident=0.35,
        qcov=0.90,
        tcov=0.90,
        alnlen=10,
    )
    res2 = audit.audit_five_channel_leakage(span_violation)
    assert res2["accepted"] is False
    assert "mmseqs2_span_b_leakage_ge_threshold" in res2["failure_codes"]
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        not in res2["failure_codes"]
    )


def test_pr664_codex13_explicit_local_violation_with_safe_legacy_fails_closed():
    candidate = safe_leakage_candidate(
        local_alignment_identity=0.50,
        local_alignment_length=60,
    )
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert (
        "local_domain_alignment_leakage_ge_threshold"
        in res["failure_codes"]
    )
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        not in res["failure_codes"]
    )


def test_pr664_codex13_conflicting_values_within_explicit_local_group():
    candidate = safe_leakage_candidate(
        local_alignment_identity=0.20,
        local_alignment_length=50,
        local_domain_identity=0.35,
    )
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        in res["failure_codes"]
    )
    assert (
        "local_domain_alignment_leakage_ge_threshold"
        not in res["failure_codes"]
    )
    assert (
        res["channels"]["channel_3_local_domain_alignment"][
            "conflicting_duplicate_metric"
        ]
        is True
    )


def test_pr664_codex13_conflicting_values_within_legacy_group():
    candidate = safe_leakage_candidate(
        local_alignment_identity=0.20,
        local_alignment_length=20,
        fident=0.10,
        mmseqs2_fident=0.25,
        alnlen=10,
    )
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is False
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        in res["failure_codes"]
    )
    assert (
        "local_domain_alignment_leakage_ge_threshold"
        not in res["failure_codes"]
    )
    assert (
        "mmseqs2_span_b_leakage_ge_threshold"
        not in res["failure_codes"]
    )
    assert (
        res["channels"]["channel_3_local_domain_alignment"][
            "conflicting_duplicate_metric"
        ]
        is True
    )


def test_pr664_codex13_legacy_local_fallback_threshold_when_explicit_absent():
    accepted_candidate = safe_leakage_candidate(
        fident=0.45,
        alnlen=60,
    )
    res = audit.audit_five_channel_leakage(accepted_candidate)
    assert res["accepted"] is True
    assert res["status"] == "LEAKAGE_FREE"
    assert res["failure_codes"] == []
    assert (
        "local_domain_alignment_leakage_ge_threshold"
        not in res["failure_codes"]
    )
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        not in res["failure_codes"]
    )
    rejected_candidate = safe_leakage_candidate(
        fident=0.55,
        alnlen=60,
    )
    rejected = audit.audit_five_channel_leakage(rejected_candidate)
    assert rejected["accepted"] is False
    assert (
        "local_domain_alignment_leakage_ge_threshold"
        in rejected["failure_codes"]
    )
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        not in rejected["failure_codes"]
    )


@pytest.mark.parametrize(
    "candidate,expected_accepted",
    [
        (
            safe_leakage_candidate(
                local_alignment_identity=0.4999,
                local_alignment_length=50,
            ),
            True,
        ),
        (
            safe_leakage_candidate(
                local_alignment_identity=0.50,
                local_alignment_length=50,
            ),
            False,
        ),
        (
            safe_leakage_candidate(fident=0.4999, alnlen=50),
            True,
        ),
        (
            safe_leakage_candidate(fident=0.50, alnlen=50),
            False,
        ),
    ],
)
def test_s294_astra_01_frozen_local_threshold_boundary_explicit_and_legacy(
    candidate, expected_accepted
):
    res = audit.audit_five_channel_leakage(candidate)
    assert res["accepted"] is expected_accepted
    if expected_accepted:
        assert res["status"] == "LEAKAGE_FREE"
        assert res["failure_codes"] == []
    else:
        assert res["status"] != "LEAKAGE_FREE"
        assert (
            "local_domain_alignment_leakage_ge_threshold"
            in res["failure_codes"]
        )
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        not in res["failure_codes"]
    )
    channel_3 = res["channels"]["channel_3_local_domain_alignment"]
    assert channel_3["thresholds"]["local_identity_min"] == 0.50
    assert channel_3["thresholds"]["local_alnlen_min"] == 50
    assert channel_3["thresholds"]["legacy_local_identity_min"] == 0.50


def test_s294_astra_01_frozen_threshold_constants_restored():
    assert audit.LOCAL_FIDENT_MIN == 0.50
    assert audit.LOCAL_DOMAIN_IDENTITY_MIN == 0.50
    assert audit.LOCAL_ALNLEN_MIN == 50
    assert audit.MMSEQS2_FIDENT_MIN == 0.30
    assert audit.MMSEQS2_COVERAGE_MIN == 0.80


def eligible_without_release_date(**updates):
    candidate = eligible_candidate(**updates)
    candidate.pop("release_date", None)
    return candidate


def test_s296_release_date_utc_out_of_window_beats_in_window_deposition_date():
    candidate = eligible_without_release_date(
        release_date_utc="2026-12-24T00:00:00Z",
        deposition_date="2026-12-01T00:00:00Z",
    )
    res = audit.audit_candidate_eligibility(candidate)
    assert res["accepted"] is False
    assert "timestamp_out_of_window" in res["failure_codes"]
    assert res["normalized"]["timestamp_utc"] == "2026-12-24T00:00:00Z"


def test_s296_in_window_release_date_utc_beats_early_deposition_date():
    candidate = eligible_without_release_date(
        release_date_utc="2020-06-15T00:00:00Z",
        deposition_date="2019-11-01T00:00:00Z",
    )
    res = audit.audit_candidate_eligibility(candidate)
    assert res["accepted"] is True
    assert res["failure_codes"] == []
    assert res["normalized"]["timestamp_utc"] == "2020-06-15T00:00:00Z"


def test_s296_pdb_release_date_beats_deposition_date_both_directions():
    rejected = audit.audit_candidate_eligibility(
        eligible_without_release_date(
            pdb_release_date="2026-12-24T00:00:00Z",
            deposition_date="2026-12-01T00:00:00Z",
        )
    )
    assert rejected["accepted"] is False
    assert "timestamp_out_of_window" in rejected["failure_codes"]
    assert (
        rejected["normalized"]["timestamp_utc"] == "2026-12-24T00:00:00Z"
    )
    accepted = audit.audit_candidate_eligibility(
        eligible_without_release_date(
            pdb_release_date="2020-06-15T00:00:00Z",
            deposition_date="2019-11-01T00:00:00Z",
        )
    )
    assert accepted["accepted"] is True
    assert accepted["normalized"]["timestamp_utc"] == "2020-06-15T00:00:00Z"


@pytest.mark.parametrize(
    "release_key",
    [
        "release_date_utc",
        "released_at_utc",
        "pdb_release_date",
        "release_timestamp",
        "date_utc",
        "timestamp",
        "date",
    ],
)
def test_s296_all_release_aliases_precede_deposition_date(release_key):
    rejected = audit.audit_candidate_eligibility(
        eligible_without_release_date(
            **{
                release_key: "2026-12-24T00:00:00Z",
                "deposition_date": "2026-12-01T00:00:00Z",
            }
        )
    )
    assert rejected["accepted"] is False
    assert "timestamp_out_of_window" in rejected["failure_codes"]
    assert (
        rejected["normalized"]["timestamp_utc"] == "2026-12-24T00:00:00Z"
    )
    accepted = audit.audit_candidate_eligibility(
        eligible_without_release_date(
            **{
                release_key: "2020-06-15T00:00:00Z",
                "deposition_date_utc": "2019-11-01T00:00:00Z",
            }
        )
    )
    assert accepted["accepted"] is True
    assert accepted["normalized"]["timestamp_utc"] == "2020-06-15T00:00:00Z"


@pytest.mark.parametrize(
    "release_timestamp,publication_timestamp,expected_accepted,expected_timestamp",
    [
        (
            "2020-06-15T00:00:00Z",
            "2026-12-24T00:00:00Z",
            True,
            "2020-06-15T00:00:00Z",
        ),
        (
            "2026-12-24T00:00:00Z",
            "2020-06-15T00:00:00Z",
            False,
            "2026-12-24T00:00:00Z",
        ),
        (
            "2020-06-15T00:00:00Z",
            "2019-11-01T00:00:00Z",
            True,
            "2020-06-15T00:00:00Z",
        ),
    ],
)
def test_s296_release_date_precedes_publication_date(
    release_timestamp, publication_timestamp, expected_accepted, expected_timestamp
):
    res = audit.audit_candidate_eligibility(
        eligible_without_release_date(
            release_date_utc=release_timestamp,
            publication_date=publication_timestamp,
        )
    )
    assert res["accepted"] is expected_accepted
    assert res["normalized"]["timestamp_utc"] == expected_timestamp


@pytest.mark.parametrize(
    "deposition_timestamp,publication_timestamp,expected_accepted,expected_timestamp",
    [
        (
            "2020-06-15T00:00:00Z",
            "2026-12-24T00:00:00Z",
            True,
            "2020-06-15T00:00:00Z",
        ),
        (
            "2026-12-24T00:00:00Z",
            "2020-06-15T00:00:00Z",
            False,
            "2026-12-24T00:00:00Z",
        ),
    ],
)
def test_s296_deposition_date_precedes_publication_date_when_no_release(
    deposition_timestamp, publication_timestamp, expected_accepted, expected_timestamp
):
    res = audit.audit_candidate_eligibility(
        eligible_without_release_date(
            deposition_date=deposition_timestamp,
            publication_date_utc=publication_timestamp,
        )
    )
    assert res["accepted"] is expected_accepted
    assert res["normalized"]["timestamp_utc"] == expected_timestamp
