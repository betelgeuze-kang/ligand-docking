"""Synthetic integration and Stage 2.8.1 regression tests for the harness."""

from __future__ import annotations

import ast
import copy
import sys
from pathlib import Path

import pytest

from betelgeuze_app import lock1_expansion_audit as w2
from betelgeuze_app import lock1_geometry_intake as w3
from betelgeuze_app import pose_score_annex_stats as w1
from betelgeuze_app import step11_offline_eval_harness as harness

REPO_ROOT = Path(__file__).resolve().parents[2]
NEW_STAGE28_FILES = (
    "betelgeuze_app/pose_score_annex_stats.py",
    "tests/unit/test_step11_s280_pose_score_annex_stats.py",
    "betelgeuze_app/lock1_expansion_audit.py",
    "tests/unit/test_step11_s280_lock1_expansion_audit.py",
    "betelgeuze_app/lock1_geometry_intake.py",
    "tests/unit/test_step11_s280_lock1_geometry_intake.py",
    "betelgeuze_app/step11_offline_eval_harness.py",
    "tests/unit/test_step11_s280_offline_integration.py",
)
PRODUCTION_MODULES = (
    "betelgeuze_app/pose_score_annex_stats.py",
    "betelgeuze_app/lock1_expansion_audit.py",
    "betelgeuze_app/lock1_geometry_intake.py",
    "betelgeuze_app/step11_offline_eval_harness.py",
)
SEEDS = w1.ANNEX_POSE_SCORE_SEED_SET_V1
CHECKLIST_ALL_TRUE = {
    cid: True for cid in w2.PATH_A_LOCK1_CHECKLIST_CONDITION_IDS
}


def _eligible_leakage_candidate(**updates):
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
        "pdb_id": "9SYN",
        "inchikey": "SYN-INCHI-KEY",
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
        "local_alignment_identity": 0.10,
        "local_alignment_length": 10,
        "pocket_similarity": 0.10,
        "tm_score": 0.10,
    }
    candidate.update(updates)
    return candidate


def _atom_line(
    serial,
    name,
    altloc,
    resname,
    chain,
    resseq,
    x,
    y,
    z,
    occ,
    element,
    bfactor=0.0,
):
    return (
        f"ATOM  {serial:5d} {name:<4s}{altloc:1s}{resname:>3s} {chain:1s}{resseq:4d}    "
        f"{x:8.3f}{y:8.3f}{z:8.3f}{occ:6.2f}{bfactor:6.2f}          {element:>2s}  "
    )


def _valid_geometry_package():
    coords = [
        (1.234, 0.500, -0.250),
        (2.250, 0.500, -0.250),
        (1.600, 1.300, 0.000),
        (1.300, -0.200, 0.100),
    ]
    receptor_pdb_records = [
        _atom_line(1, "N", " ", "SER", "A", 42, 15.569, 21.601, -6.387, 0.70, "N"),
        _atom_line(2, "CA", "A", "CYS", "A", 42, 16.112, 20.257, -6.558, 0.72, "C"),
        _atom_line(3, "CA", "B", "CYS", "A", 42, 16.150, 20.300, -6.550, 0.28, "C"),
        _atom_line(4, "H", " ", "SER", "A", 42, 15.000, 20.000, -6.000, 1.00, "H"),
    ]
    attestation = copy.deepcopy(w3.NON_SEALING_ATTESTATION)
    return {
        "package_id": "synthetic_package_001",
        "intake_gate_id": w3.INTAKE_GATE_ID,
        "cluster_id": "synthetic_cluster_001",
        "representative_pdb_id": "9SYN",
        "cluster_member_pdb_ids": ["9SYN", "9SYO", "9SYP"],
        "cluster_member_count": 3,
        "representative_selection_rule": "frozen_cluster_inventory_representative_pdb_id",
        "candidate_id": "9SYN",
        "pdb_id": "9SYN",
        "ligand_atoms": [
            {"element": "C", "name": "C1"},
            {"element": "N", "name": "N2"},
            {"element": "O", "name": "O3"},
            {"element": "H", "name": "H4"},
        ],
        "coordinates": [list(row) for row in coords],
        "receptor_atoms": [
            {"element": "N", "coordinates": [15.569, 21.601, -6.387], "residue_key": "A:SER42"},
            {"element": "C", "coordinates": [16.112, 20.257, -6.558], "residue_key": "A:CYS42"},
        ],
        "receptor_pdb_records": receptor_pdb_records,
        "ligand_element_order": ["C", "N", "O", "H"],
        "pdb_coordinates": [list(row) for row in coords],
        "sdf_coordinates": [list(row) for row in coords],
        "contact_definition": "heavy-atom ligand-receptor pair distance <= 4.0 A inclusive",
        "ledger_rows": [
            {"candidate_id": "9SYN", "valid": True},
            {"candidate_id": "9SYX", "valid": True},
            {"candidate_id": "9SYI", "valid": False},
        ],
        "invalid_candidate_ids": ["9SYI"],
        "selected_candidate_ids": ["9SYN"],
        "pair_non_independence_disclosed": True,
        "continuous_metrics_order_invariant": True,
        "clusterings_primary": False,
        "reference_ligand_access_count": 0,
        "new_rmsd_computation_count": 0,
        "three_angstrom_filter_used": False,
        "w1_plan_linkage": {
            "intake_gate_id": w3.INTAKE_GATE_ID,
            "required_checks": list(w3.REQUIRED_CHECKS_21),
            "fail_closed_codes": list(w3.FAIL_CLOSED_CODES_22),
            "non_sealing_attestation": copy.deepcopy(attestation),
        },
        "observed_candidate_ids": ["9SYN", "9SYX", "9SYI"],
        "total_candidate_count": 3,
        "valid_candidate_count": 2,
        "invalid_candidate_count": 1,
        "total_pair_count": 3,
        "valid_pair_count": 1,
        "coercion_to_32_30_2_performed": False,
        "path_b_exposed": False,
        "path_b_exposed_cluster_ids": [],
        "non_sealing_attestation": attestation,
        "continuous_metrics_object": {"scope": "synthetic"},
    }


def _geometry_package_for_new_id(cid):
    package = copy.deepcopy(_valid_geometry_package())
    package["package_id"] = f"synthetic_package_{cid}"
    package["candidate_id"] = cid
    package["pdb_id"] = cid
    package["cluster_id"] = cid
    package["representative_pdb_id"] = cid
    package["cluster_member_pdb_ids"] = [cid, f"{cid}_X", f"{cid}_I"]
    package["cluster_member_count"] = 3
    package["ledger_rows"] = [
        {"candidate_id": cid, "valid": True},
        {"candidate_id": f"{cid}_X", "valid": True},
        {"candidate_id": f"{cid}_I", "valid": False},
    ]
    package["invalid_candidate_ids"] = [f"{cid}_I"]
    package["selected_candidate_ids"] = [cid]
    package["observed_candidate_ids"] = [cid, f"{cid}_X", f"{cid}_I"]
    return package


def _ledger_entry(cluster_id, **updates):
    entry = {
        "cluster_id": cluster_id,
        "pre_path_b_status": w2.EXPOSURE_STATE_UNEXPOSED,
        "reference_access_event_id": None,
        "post_path_b_status": w2.EXPOSURE_STATE_UNEXPOSED,
        "development_feedback_flag": False,
        "path_a_reuse_eligible": True,
    }
    entry.update(updates)
    return entry


def _preflight_cluster_ids():
    return [f"e{i:03d}" for i in range(101)] + [
        f"n{i:03d}" for i in range(49)
    ]


def _preflight_kwargs():
    existing = [f"e{i:03d}" for i in range(101)]
    new = [f"n{i:03d}" for i in range(49)]
    all_ids = existing + new
    return {
        "candidate": _eligible_leakage_candidate(),
        "eligibility_candidates": [
            _eligible_leakage_candidate(cluster_id=cid) for cid in new
        ],
        "leakage_candidates": [
            _eligible_leakage_candidate(cluster_id=cid) for cid in new
        ],
        "existing_clusters": existing,
        "new_candidates": new,
        "merge_edges": [],
        "exposure_ledger": [_ledger_entry(cid) for cid in all_ids],
        "sealed_cluster_ids": list(all_ids),
        "path_b_exposed_cluster_ids": [],
        "geometry_packages": [
            _geometry_package_for_new_id(cid) for cid in new
        ],
        "checklist_evidence": copy.deepcopy(CHECKLIST_ALL_TRUE),
    }


def _synthetic_geom_candidate(candidate_id, valid, x_offset):
    return {
        "candidate_id": candidate_id,
        "valid": valid,
        "coordinates": [
            [x_offset, 0.0, 0.0],
            [x_offset + 1.0, 0.0, 0.0],
        ],
        "ligand_atoms": [{"element": "C"}, {"element": "C"}],
    }


def _synthetic_run(target_id, seed, m, v, base_shift=0.0):
    candidates = [
        _synthetic_geom_candidate(
            f"{target_id}_s{seed}_c{index:02d}",
            index < v,
            base_shift + 2.0 * index,
        )
        for index in range(m)
    ]
    return {"target_id": target_id, "seed": seed, "candidates": candidates}


def _variable_denominator_target_runs():
    runs = []
    for target_id, m, v, shift in (
        ("TOY_TARGET_A", 32, 30, 0.0),
        ("TOY_TARGET_B", 28, 26, 100.0),
        ("TOY_TARGET_C", 10, 0, 200.0),
    ):
        for seed in SEEDS:
            runs.append(_synthetic_run(target_id, seed, m, v, shift))
    return runs


def _small_target_runs(target_id="TOY_SMALL"):
    return [_synthetic_run(target_id, seed, 4, 3) for seed in SEEDS]


def _compact_specs(target_id, m=4, v=3):
    return [
        {"cluster_id": target_id, "seed": seed, "m": m, "v": v}
        for seed in SEEDS
    ]


def _r02_cluster(success, **updates):
    record = {
        "validity_gate_passed": True,
        "v": 5,
        "top_k": 5,
        "eligible_count": 5,
        "r4_error": False,
        "valid_r4_error": False,
        "coverage_complete": True,
        "coverage_status": "complete",
        "invalid_in_selection": False,
        "validity_gate_breach": False,
        "success": success,
        "invalid_with_r4_error_count": 0,
    }
    record.update(updates)
    return record


def _r02_rows(pose_override=None, invalid_count=0):
    baseline = {}
    pose = {}
    for index in range(100):
        cid = f"c{index:03d}"
        baseline[cid] = _r02_cluster(
            False, invalid_with_r4_error_count=invalid_count
        )
        pose[cid] = _r02_cluster(
            True, invalid_with_r4_error_count=invalid_count
        )
    if pose_override is not None:
        override = dict(pose_override)
        override_success = override.pop("success", True)
        pose["c000"] = _r02_cluster(override_success, **override)
        pose["c000"]["invalid_with_r4_error_count"] = invalid_count
    return {"baseline_top5": baseline, "pose_score_top5": pose}


def test_build_preserved_gate_snapshot_exact_and_immutable():
    snap = harness.build_preserved_gate_snapshot()
    assert snap["main_merged"] is True
    assert snap["merged_main_commit"] == "4b96ef7098e892d0b171c86374d1d17c0ac370b9"
    assert snap["owner_v2_3_8_digest_signed"] is True
    assert snap["c3_satisfied"] is True
    assert snap["G4"] == "BLOCKED"
    assert snap["G6"] == "BLOCKED"
    assert snap["R4.1"] == "BLOCKED"
    assert snap["G_POSE_DIAG"] is False
    assert snap["lock1_sealing_allowed"] is False
    assert snap["locked_v1_exists"] is False
    assert snap["vault_sealed"] is False
    assert snap["real_execution_authorized"] is False
    assert snap["authorized_independent_evaluation_units"] == 0
    assert snap["claim_flags"] == {
        "calibrated": False,
        "claim_safe": False,
        "product_qualified": False,
        "scientific_validity_green": False,
        "scientifically_validated": False,
    }
    assert snap["non_execution_attestation"]["offline_only"] is True
    assert snap["non_execution_attestation"]["real_docking_performed"] is False
    snap["claim_flags"]["claim_safe"] = True
    snap["non_execution_attestation"]["real_docking_performed"] = True
    fresh = harness.build_preserved_gate_snapshot()
    assert fresh["claim_flags"]["claim_safe"] is False
    assert fresh["non_execution_attestation"]["real_docking_performed"] is False
    err = harness.OfflineHarnessError("X", "message")
    assert err.code == "X" and err.message == "message"


def test_path_a_preflight_happy_path_still_non_sealing_and_gates_preserved():
    result = harness.run_path_a_expansion_preflight(**_preflight_kwargs())
    assert result["status"] == "PASS"
    assert result["passed"] is True
    assert result["failure_codes"] == []
    assert result["eligibility"]["all_accepted"] is True
    assert result["leakage"]["all_accepted"] is True
    assert result["joint_reclustering_ok"] is True
    assert result["joint_reclustering"]["joint_total_clusters"] == 150
    assert result["joint_reclustering"]["net_new_clusters"] == 49
    assert result["joint_reclustering"]["meeting_150_alone_sufficient_for_sealing"] is False
    assert result["joint_reclustering"]["lock1_sealing_allowed"] is False
    assert result["pre_evaluation_recheck_ok"] is True
    assert result["pre_evaluation_non_exposure_recheck"]["recheck_passed"] is True
    assert result["pre_evaluation_non_exposure_recheck"]["scenario_2_fallback_triggered"] is False
    assert result["population_recheck_binding_ok"] is True
    binding = result["population_recheck_binding"]
    assert binding["ok"] is True
    assert binding["reclustered_population_count"] == 150
    assert binding["rechecked_eligible_count"] == 150
    assert binding["uncovered_reclustered_cluster_ids"] == []
    assert binding["exposed_reclustered_cluster_ids"] == []
    assert binding["contaminated_merged_components"] == []
    assert result["candidate_audit_binding_ok"] is True
    audit_binding = result["candidate_audit_binding"]
    assert audit_binding["ok"] is True
    assert audit_binding["new_node_count"] == 49
    assert audit_binding["new_node_ids"] == [
        f"n{i:03d}" for i in range(49)
    ]
    assert audit_binding["uncovered_eligibility_new_ids"] == []
    assert audit_binding["uncovered_leakage_new_ids"] == []
    assert audit_binding["mismatched_new_node_metadata_ids"] == []
    assert result["checklist_ok"] is True
    assert result["checklist"]["satisfied_count"] == 6
    assert result["geometry_intake_ok"] is True
    geometry_binding = result["geometry_intake"][
        "geometry_population_binding"
    ]
    assert geometry_binding["ok"] is True
    assert geometry_binding["new_candidates_count"] == 49
    assert geometry_binding["covered_geometry_new_count"] == 49
    assert geometry_binding["uncovered_geometry_new_ids"] == []
    assert result["geometry_population_binding_ok"] is True
    evaluation = result["geometry_intake"]["evaluations"][0]
    assert evaluation["status"] == "ADMITTED_NON_SEALING_AUDIT_PASS"
    assert evaluation["receipt"]["required_checks_evaluated"] == list(w3.REQUIRED_CHECKS_21)
    assert len(evaluation["receipt"]["check_results"]) == 21
    assert all(c["passed"] is True for c in evaluation["receipt"]["check_results"])
    assert evaluation["receipt"]["fail_closed_codes_triggered"] == []
    assert result["sealing_executed"] is False
    assert result["lock1_sealing_allowed"] is False
    assert result["locked_v1_exists"] is False
    assert result["vault_sealed"] is False
    assert result["real_execution_authorized"] is False
    assert result["authorized_independent_evaluation_units"] == 0
    assert result["preserved_gates"]["G4"] == "BLOCKED"
    assert result["preserved_gates"]["G6"] == "BLOCKED"
    assert result["preserved_gates"]["R4.1"] == "BLOCKED"
    assert result["preserved_gates"]["G_POSE_DIAG"] is False
    assert all(v is False for v in result["claim_flags"].values())
    assert all(v is False for v in result["preserved_gates"]["claim_flags"].values())
    assert result["non_execution_attestation"]["real_docking_performed"] is False


def test_path_a_preflight_live_sealing_request_rejected_and_never_seals():
    kwargs = _preflight_kwargs()
    kwargs["sealing_requested"] = True
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["sealing_requested"] is True
    assert "LIVE_SEALING_REQUEST_PROHIBITED" in result["failure_codes"]
    assert result["sealing_executed"] is False
    assert result["lock1_sealing_allowed"] is False
    assert result["real_execution_authorized"] is False
    assert result["authorized_independent_evaluation_units"] == 0


def test_path_a_preflight_path_b_exposure_line117_disqualification_and_150_fallback():
    kwargs = _preflight_kwargs()
    exposed = _ledger_entry(
        "sealed_toy_002",
        reference_access_event_id="evt-toy-002",
        post_path_b_status=w2.EXPOSURE_STATE_PATH_B,
        path_a_reuse_eligible=False,
    )
    kwargs["sealed_cluster_ids"] = ["sealed_toy_001", "sealed_toy_002"]
    kwargs["exposure_ledger"] = [_ledger_entry("sealed_toy_001"), exposed]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "PRE_EVALUATION_NON_EXPOSURE_RECHECK_FAILED" in result["failure_codes"]
    recheck = result["pre_evaluation_non_exposure_recheck"]
    assert recheck["recheck_passed"] is False
    assert recheck["accepted"] is False
    assert recheck["status"] == "FAIL_CLOSED"
    assert recheck["disqualified_clusters"] == ["sealed_toy_002"]
    assert recheck["surviving_eligible_clusters"] == ["sealed_toy_001"]
    assert recheck["counting_eligible_clusters"] == []
    assert recheck["scenario_2_fallback_triggered"] is True
    assert recheck["fallback_sequence"] == w2.SCENARIO_2_FALLBACK_SEQUENCE
    assert recheck["post_path_b_exposure_required_fresh_clusters"] == 150
    assert recheck["fresh_clusters_required"] == 150
    assert recheck["existing_101_cannot_count_toward_150_after_exposure"] is True
    assert recheck["sealing_time_eligibility_is_not_permanent_guarantee"] is True
    assert result["sealing_executed"] is False
    assert result["lock1_sealing_allowed"] is False
    ledger_entry = {
        e["cluster_id"]: e for e in result["exposure_ledger"]["entries"]
    }["sealed_toy_002"]
    assert ledger_entry["post_path_b_status"] == w2.EXPOSURE_STATE_PATH_B
    assert ledger_entry["path_a_reuse_eligible"] is False


@pytest.mark.parametrize(
    "mutation,expected_check,expected_code",
    [
        (
            lambda p: p.__setitem__("cluster_id", "4PCI_geom_case"),
            "RCPT-03_exposure_token_exclusion",
            "INTAKE_FORBIDDEN_EXPOSURE_TOKEN",
        ),
        (
            lambda p: p.__setitem__("path_b_exposed", True),
            "RCPT-20_path_b_exposure_exclusion",
            "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED",
        ),
        (
            lambda p: p.update(
                {
                    "total_candidate_count": 32,
                    "valid_candidate_count": 30,
                    "invalid_candidate_count": 2,
                    "total_pair_count": 496,
                    "valid_pair_count": 435,
                }
            ),
            "RCPT-21_variable_denominator_no_coercion",
            "INVALID_CANDIDATE_DENOMINATOR_COERCION",
        ),
    ],
)
def test_path_a_preflight_geometry_intake_failures_fail_preflight(
    mutation, expected_check, expected_code
):
    kwargs = _preflight_kwargs()
    package = _valid_geometry_package()
    mutation(package)
    kwargs["geometry_packages"] = [package]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["geometry_intake_ok"] is False
    assert "W3_GEOMETRY_INTAKE_FAILED" in result["failure_codes"]
    failure = result["geometry_intake"]["evaluations"][0]
    assert failure["status"] == "REJECTED_FAIL_CLOSED"
    assert failure["code"] == expected_code
    assert failure["check_id"] == expected_check
    assert result["sealing_executed"] is False
    assert result["lock1_sealing_allowed"] is False


def test_path_a_preflight_rejects_4pci_and_2nj_tokens():
    for token in ("4PCI", "2NJ"):
        kwargs = _preflight_kwargs()
        kwargs["eligibility_candidates"][0]["pdb_id"] = f"{token}_PDB"
        with pytest.raises(harness.OfflineHarnessError) as exc_info:
            harness.run_path_a_expansion_preflight(**kwargs)
        assert exc_info.value.code == "FORBIDDEN_EXPOSURE_TOKEN"
        assert token in exc_info.value.message


def test_path_a_preflight_joint_reclustering_shortfall_fails():
    kwargs = _preflight_kwargs()
    kwargs["new_candidates"] = [f"n{i:03d}" for i in range(48)]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["joint_reclustering_ok"] is False
    assert result["joint_reclustering"]["joint_total_clusters"] == 149
    assert result["joint_reclustering"]["meets_target_150"] is False
    assert "JOINT_RECLUSTERING_NET_GAIN_INSUFFICIENT" in result["failure_codes"]
    assert result["sealing_executed"] is False
    assert result["lock1_sealing_allowed"] is False


def test_s280_astra03_exposure_ledger_instance_copy_no_name_error_no_mutation():
    entries = [_ledger_entry(cid) for cid in _preflight_cluster_ids()]
    ledger = w2.ExposureAccessLedger.from_entries(entries)
    before = ledger.to_entries()
    kwargs = _preflight_kwargs()
    kwargs["exposure_ledger"] = ledger
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is True
    assert result["pre_evaluation_recheck_ok"] is True
    assert result["exposure_ledger"]["entries"] == before
    assert ledger.to_entries() == before


def test_s280_astra03_serialized_ledger_restores_all_post_states_losslessly():
    counted_ids = _preflight_cluster_ids()
    entries = [_ledger_entry(cid) for cid in counted_ids] + [
        _ledger_entry(
            "exposed",
            reference_access_event_id="evt-exposed",
            post_path_b_status=w2.EXPOSURE_STATE_PATH_B,
            path_a_reuse_eligible=False,
        ),
        _ledger_entry(
            "tainted",
            development_feedback_flag=True,
            post_path_b_status="DEVELOPMENT_FEEDBACK_TAINTED",
            path_a_reuse_eligible=False,
        ),
        _ledger_entry(
            "legacy",
            post_path_b_status="EXCLUDED_LEGACY",
            path_a_reuse_eligible=False,
        ),
    ]
    kwargs = _preflight_kwargs()
    kwargs["exposure_ledger"] = copy.deepcopy(entries)
    kwargs["sealed_cluster_ids"] = list(counted_ids)
    ordered_entries = sorted(entries, key=lambda e: e["cluster_id"])
    clean_result = harness.run_path_a_expansion_preflight(**kwargs)
    assert clean_result["passed"] is True
    assert clean_result["exposure_ledger"]["entries"] == ordered_entries
    by_id = {e["cluster_id"]: e for e in clean_result["exposure_ledger"]["entries"]}
    assert by_id["exposed"]["post_path_b_status"] == w2.EXPOSURE_STATE_PATH_B
    assert by_id["exposed"]["path_a_reuse_eligible"] is False
    assert by_id["tainted"]["post_path_b_status"] == "DEVELOPMENT_FEEDBACK_TAINTED"
    assert by_id["tainted"]["path_a_reuse_eligible"] is False
    assert by_id["legacy"]["post_path_b_status"] == "EXCLUDED_LEGACY"
    assert by_id["legacy"]["path_a_reuse_eligible"] is False

    kwargs["sealed_cluster_ids"] = list(counted_ids) + [
        "exposed",
        "tainted",
        "legacy",
    ]
    tainted_result = harness.run_path_a_expansion_preflight(**kwargs)
    assert tainted_result["passed"] is False
    recheck = tainted_result["pre_evaluation_non_exposure_recheck"]
    assert recheck["scenario_2_fallback_triggered"] is True
    assert set(recheck["disqualified_clusters"]) == {
        "exposed",
        "tainted",
        "legacy",
    }
    assert tainted_result["exposure_ledger"]["entries"] == ordered_entries


def test_s280_astra03_missing_sealed_cluster_not_auto_registered_scenario2():
    kwargs = _preflight_kwargs()
    kwargs["sealed_cluster_ids"] = ["sealed_toy_001", "ghost_cluster"]
    kwargs["exposure_ledger"] = [_ledger_entry("sealed_toy_001")]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert "PRE_EVALUATION_NON_EXPOSURE_RECHECK_FAILED" in result["failure_codes"]
    recheck = result["pre_evaluation_non_exposure_recheck"]
    assert recheck["recheck_passed"] is False
    assert recheck["missing_from_ledger_cluster_ids"] == ["ghost_cluster"]
    assert recheck["scenario_2_fallback_triggered"] is True
    assert recheck["fresh_clusters_required"] == 150
    assert "MISSING_LEDGER_ENTRY" in recheck["fail_closed_reason"]
    snapshot_ids = {
        e["cluster_id"] for e in result["exposure_ledger"]["entries"]
    }
    assert snapshot_ids == {"sealed_toy_001"}
    assert "ghost_cluster" not in snapshot_ids


def test_offline_annex_variable_denominators_unknown_separation_and_controls():
    runs = _variable_denominator_target_runs()
    outcomes = {
        "baseline_top5": {
            "c01": "SUCCESS",
            "c02": "NON_SUCCESS",
            "c03": "SUCCESS",
            "c04": "NON_SUCCESS",
            "c05": "UNKNOWN",
            "c06": "SUCCESS",
            "c07": "NON_SUCCESS",
            "c08": "SUCCESS",
        },
        "pose_score_top5": {
            "c01": "SUCCESS",
            "c02": "SUCCESS",
            "c03": "SUCCESS",
            "c04": "NON_SUCCESS",
            "c05": "SUCCESS",
            "c06": "UNKNOWN",
            "c07": "SUCCESS",
            "c08": "SUCCESS",
        },
    }
    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=runs,
        cluster_outcomes=outcomes,
        secondary_differences={
            "ANNEX_SEC_TOP1": [1, 0, 1],
            "sec_geometry_control": [1, 1, 0],
        },
    )
    assert result["status"] == "OFFLINE_SYNTHETIC_ANALYSIS_ONLY"
    assert result["execution_performed"] is False
    assert result["score_direction"] == "lower_is_better"
    assert result["partial_with_failures"] is True

    budget = result["budget"]
    assert budget["summary"]["execution_count"] == 60
    assert budget["summary"]["clusters_recorded"] == 3
    assert budget["summary"]["baseline_execution_count"] == 15
    assert budget["summary"]["initial_execution_count"] == 15
    assert budget["summary"]["residual_only_execution_count"] == 15
    assert budget["summary"]["reused_execution_count"] == 15
    assert budget["summary"]["issued_shared_responses_count"] == 15
    assert budget["summary"]["r4_candidate_evaluations_used"] == 280
    assert budget["summary"]["shared_batch_calls_used"] == 10
    assert budget["baseline_top5_r4_call_count_total"] == 0
    assert budget["residual_only_r4_call_count_total"] == 0
    assert budget["shared_response_reuse_r4_call_count_total"] == 0
    assert budget["initial_r4_call_count_total"] == 280
    assert budget["initial_shared_batch_calls_total"] == 10
    assert budget["baseline_top5_zero_r4_calls"] is True
    assert budget["residual_only_zero_r4_calls"] is True
    assert budget["shared_response_reuse_zero_r4_calls"] is True
    assert budget["shared_response_reuse_present"] is True
    assert budget["multi_arm_same_cluster_seed_present"] is True
    assert budget["max_arm_records_per_cluster_seed"] == 4
    assert budget["residual_only_additional_r4_calls"] == 0
    assert {
        (r["cluster_id"], r["seed"]): (r["m"], r["v"])
        for r in budget["executions"]
    }[("TOY_TARGET_A", SEEDS[0])] == (32, 30)
    assert {
        (r["cluster_id"], r["seed"]): (r["m"], r["v"])
        for r in budget["executions"]
    }[("TOY_TARGET_B", SEEDS[0])] == (28, 26)
    assert {
        (r["cluster_id"], r["seed"]): (r["m"], r["v"])
        for r in budget["executions"]
    }[("TOY_TARGET_C", SEEDS[0])] == (10, 0)

    agg = result["outcome_aggregation"]
    assert agg["raw_outcome_state_preserved"] is True
    assert agg["raw_outcome_state"]["baseline_top5"]["c05"] == "UNKNOWN"
    assert agg["raw_outcome_state"]["pose_score_top5"]["c06"] == "UNKNOWN"
    assert agg["raw_state_table"]["baseline_top5"]["counts"] == {
        "SUCCESS": 4,
        "FAILURE": 3,
        "UNKNOWN": 1,
    }
    assert agg["raw_state_table"]["pose_score_top5"]["counts"] == {
        "SUCCESS": 6,
        "FAILURE": 1,
        "UNKNOWN": 1,
    }
    prim = agg["primary_table"]["pose_score_top5"]
    assert prim["evaluable_count"] == 7
    assert prim["unknown_count"] == 1
    assert prim["partial_with_failures"] is True
    assert prim["confirmatory_blocked"] is True
    assert prim["primary_success_rate"] == 6 / 7
    cons = agg["conservative_diagnostic_table"]["per_variant"]["pose_score_top5"]
    assert cons["conservative_success_rate"] == 6 / 8
    assert prim["primary_success_rate"] > cons["conservative_success_rate"]
    assert cons["diagnostic_only"] is True
    assert cons["never_used_for_primary_claim"] is True
    assert agg["primary_paired_differences"] == {
        "c01": 0,
        "c02": 1,
        "c03": 0,
        "c04": 0,
        "c07": 1,
        "c08": 0,
    }
    assert agg["conservative_paired_differences"]["c05"] == 1
    assert agg["conservative_paired_differences"]["c06"] == -1
    assert agg["total_unknown_count"] == 2
    assert agg["primary_paired_complete_cluster_count"] == 6
    assert agg["confirmatory_claim_allowed"] is False
    assert agg["synthetic_non_authoritative"] is True
    assert agg["partial_with_failures"] is True

    hyp = result["hypothesis_family"]
    assert hyp["partial_with_failures"] is True
    assert hyp["status"] == "TESTED"
    assert hyp["primary_outcome"] == "UNKNOWN"
    assert hyp["primary_rejected"] is False
    assert hyp["confirmatory_gate_checks"]["partial_with_failures_false"] is False
    assert hyp["confirmatory_gate_checks"]["two_sided"] is True
    assert hyp["confirmatory_gate_checks"]["path_a_approved"] is False
    primary_test = hyp["primary_contrast"]["test"]
    assert primary_test["method"] == "exact_integer_dp_sign_flip"
    assert primary_test["monte_carlo_used"] is False
    assert primary_test["total_sign_patterns"] == 64
    assert hyp["hierarchical_fixed_sequence"]["secondary_gate_run"] is False
    assert hyp["secondary_tests"]["ANNEX_SEC_TOP1"]["status"] == (
        "EXPLORATORY_ONLY_UNLESS_SEPARATELY_APPROVED"
    )
    assert hyp["secondary_tests"]["ANNEX_SEC_TOP1"]["holm_adjusted_p"] is None
    assert hyp["secondary_tests"]["sec_geometry_control"]["status"] == (
        "NOT_TESTED_PRIMARY_GATE_NOT_REJECTED"
    )
    assert hyp["secondary_tests"]["sec_geometry_control"]["p_value_two_sided"] is None
    assert hyp["confirmatory_claim_allowed"] is False

    geom = result["geometry_controls"]
    assert geom["summary"]["target_count"] == 3
    assert geom["summary"]["run_count"] == 15
    assert geom["summary"]["total_candidate_rows"] == 350
    assert geom["summary"]["total_valid_candidate_rows"] == 280
    assert geom["summary"]["total_invalid_candidate_rows_retained"] == 70
    assert geom["summary"]["total_pair_count"] == 4595
    assert geom["summary"]["total_valid_pair_count"] == 3800
    assert geom["summary"]["invalid_candidates_retained_in_ledger"] is True
    assert geom["summary"]["pairs_are_mutually_independent"] is False
    assert geom["summary"]["statistical_inference_performed"] is False
    assert geom["pairwise_non_independence_warning"] is True
    assert geom["execution_performed"] is False
    assert geom["three_angstrom_hard_filter_prohibited"] is True
    zero_v_run = next(
        run
        for run in geom["runs"]
        if run["target_id"] == "TOY_TARGET_C" and run["seed"] == SEEDS[0]
    )
    assert zero_v_run["total_candidate_count_m"] == 10
    assert zero_v_run["valid_candidate_count_v"] == 0
    assert zero_v_run["invalid_candidate_count"] == 10
    assert len(zero_v_run["invalid_candidate_ids"]) == 10
    assert zero_v_run["invalid_candidates_retained_in_ledger"] is True
    assert zero_v_run["denominator_status"] == "BLOCKED_NO_VALID_CANDIDATES"
    assert geom["gates"]["G4"] == "BLOCKED"
    assert geom["gates"]["G6"] == "BLOCKED"
    assert geom["gates"]["R4.1"] == "BLOCKED"
    assert geom["gates"]["G_POSE_DIAG"] is False
    assert all(v is False for v in geom["claim_flags"].values())

    consistency = result["cross_module_consistency"]
    assert consistency["compared_key_count"] == 15
    assert consistency["matched_key_count"] == 15
    assert consistency["w1_key_count"] == 15
    assert consistency["w3_key_count"] == 15
    assert consistency["missing_in_w1"] == []
    assert consistency["missing_in_w3"] == []
    assert consistency["mismatches"] == []
    assert consistency["mismatch_count"] == 0
    assert consistency["passed"] is True
    assert result["preserved_gates"]["G4"] == "BLOCKED"
    assert result["preserved_gates"]["R4.1"] == "BLOCKED"
    assert result["sealing_executed"] is False
    assert result["lock1_sealing_allowed"] is False
    assert result["real_execution_authorized"] is False
    assert result["authorized_independent_evaluation_units"] == 0
    assert all(v is False for v in result["claim_flags"].values())
    assert result["confirmatory_claim_allowed"] is False


def test_s280_astra01_all_unknown_returns_not_testable_without_fabricated_diff():
    runs = _small_target_runs("TOY_UNKNOWN_ONLY")
    outcomes = {
        "baseline_top5": {"c1": "UNKNOWN", "c2": "UNKNOWN"},
        "pose_score_top5": {"c1": "UNKNOWN", "c2": "UNKNOWN"},
    }
    secondary = {"ANNEX_SEC_TOP1": [1, 1], "sec_a": [1, 1]}
    for primary_arg in (None, []):
        result = harness.run_offline_annex_and_geometry_analysis(
            target_runs=runs,
            cluster_outcomes=outcomes,
            primary_differences=primary_arg,
            secondary_differences=secondary,
        )
        assert result["partial_with_failures"] is True
        agg = result["outcome_aggregation"]
        assert agg["primary_paired_differences"] == {}
        assert agg["primary_paired_complete_cluster_count"] == 0
        assert agg["total_unknown_count"] == 4
        assert agg["p2_primary_confirmatory_claim_blocked"] is True
        assert agg["confirmatory_claim_allowed"] is False
        hyp = result["hypothesis_family"]
        assert hyp["status"] == "NOT_TESTABLE"
        assert hyp["primary_outcome"] == "UNKNOWN"
        assert hyp["primary_p_value"] is None
        assert hyp["primary_p_value_two_sided"] is None
        assert hyp["primary_p_value_one_sided"] is None
        assert hyp["primary_rejected"] is False
        assert hyp["primary_gate_passed"] is False
        assert hyp["confirmatory_claim_allowed"] is False
        assert hyp["primary_contrast"]["test"] is None
        assert hyp["primary_contrast"]["p_value_used"] is None
        assert hyp["hierarchical_fixed_sequence"]["secondary_gate_run"] is False
        for metric in ("ANNEX_SEC_TOP1", "sec_a"):
            sec = hyp["secondary_tests"][metric]
            assert sec["status"] == "NOT_TESTED_NO_PRIMARY_DATA"
            assert sec["p_value_two_sided"] is None
            assert sec["p_value_one_sided"] is None
            assert sec["holm_adjusted_p"] is None
            assert sec["rejected_at_alpha"] is False
            assert sec["included_in_holm_confirmatory_family"] is False
        assert result["claim_flags"] == {
            "calibrated": False,
            "claim_safe": False,
            "product_qualified": False,
            "scientific_validity_green": False,
            "scientifically_validated": False,
        }
        assert result["confirmatory_claim_allowed"] is False


def test_offline_annex_path_a_approved_exact_dp_and_conditional_holm_sanitized():
    runs = _small_target_runs("TOY_HOLM")
    outcomes = {
        "baseline_top5": {f"c{i:03d}": "NON_SUCCESS" for i in range(100)},
        "pose_score_top5": {f"c{i:03d}": "SUCCESS" for i in range(100)},
    }
    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=runs,
        cluster_outcomes=outcomes,
        secondary_differences={
            "ANNEX_SEC_TOP1": [1] * 100,
            "sec_a": [1] * 100,
            "sec_b": [1] + [0] * 99,
        },
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
    )
    assert result["partial_with_failures"] is False
    assert result["outcome_aggregation"]["primary_table"]["pose_score_top5"][
        "partial_with_failures"
    ] is False
    assert result["outcome_aggregation"]["primary_paired_complete_cluster_count"] == 100
    hyp = result["hypothesis_family"]
    assert hyp["status"] == "TESTED"
    assert hyp["partial_with_failures"] is False
    assert hyp["primary_outcome"] == "REJECTED"
    assert hyp["primary_rejected"] is True
    assert hyp["primary_gate_passed"] is True
    assert hyp["confirmatory_gate_checks"] == {
        "path_a_approved": True,
        "two_sided": True,
        "delta_gt_zero": True,
        "p_lt_alpha": True,
        "partial_with_failures_false": True,
        "min_clusters_ge_100": True,
        "alpha_frozen_0_05": True,
    }
    assert result["partial_with_failures"] is False
    assert result["r02_failure_reasons"] == []
    assert result["fail_closed_stop"] is False
    assert result["confirmatory_test_eligible"] is True
    primary_test = hyp["primary_contrast"]["test"]
    assert primary_test["method"] == "exact_integer_dp_sign_flip"
    assert primary_test["monte_carlo_used"] is False
    assert primary_test["n"] == 100
    assert primary_test["total_sign_patterns"] == 1 << 100
    assert primary_test["two_sided_numerator"] == 2
    assert primary_test["two_sided_denominator"] == 1 << 100
    assert hyp["hierarchical_fixed_sequence"]["secondary_gate_run"] is True
    sec_top1 = hyp["secondary_tests"]["ANNEX_SEC_TOP1"]
    assert sec_top1["status"] == "EXPLORATORY_ONLY_UNLESS_SEPARATELY_APPROVED"
    assert sec_top1["included_in_holm_confirmatory_family"] is False
    assert sec_top1["holm_adjusted_p"] is None
    sec_a = hyp["secondary_tests"]["sec_a"]
    assert sec_a["included_in_holm_confirmatory_family"] is True
    assert sec_a["holm_adjusted_p"] is not None
    assert sec_a["rejected_at_alpha"] is True
    assert sec_a["status"] == "REJECTED"
    sec_b = hyp["secondary_tests"]["sec_b"]
    assert sec_b["holm_adjusted_p"] >= sec_a["holm_adjusted_p"]
    assert sec_b["rejected_at_alpha"] is False
    assert sec_b["status"] == "NOT_REJECTED"
    assert hyp["raw_w1_confirmatory_claim_allowed"] is True
    assert hyp["confirmatory_claim_allowed"] is False
    assert result["confirmatory_claim_allowed"] is False
    assert all(v is False for v in result["claim_flags"].values())
    assert result["preserved_gates"]["G4"] == "BLOCKED"
    assert result["preserved_gates"]["R4.1"] == "BLOCKED"
    assert result["sealing_executed"] is False
    assert result["lock1_sealing_allowed"] is False


def test_s280_astra02_cross_module_mismatch_fail_closed():
    runs = _small_target_runs("TOY_MISMATCH")
    records = [
        {
            "cluster_id": "TOY_MISMATCH",
            "seed": seed,
            "m": 4,
            "v": 2 if index == 0 else 3,
        }
        for index, seed in enumerate(SEEDS)
    ]
    with pytest.raises(harness.OfflineHarnessError) as exc_info:
        harness.run_offline_annex_and_geometry_analysis(
            target_runs=runs,
            execution_records=records,
        )
    assert exc_info.value.code == "CROSS_MODULE_DENOMINATOR_MISMATCH"
    assert "TOY_MISMATCH" in exc_info.value.message


def test_s280_astra02_disjoint_w1_w3_keysets_fail_closed():
    runs = _small_target_runs("TOY_W3_ONLY")
    records = _compact_specs("TOY_W1_ONLY")
    with pytest.raises(harness.OfflineHarnessError) as exc_info:
        harness.run_offline_annex_and_geometry_analysis(
            target_runs=runs,
            execution_records=records,
        )
    assert exc_info.value.code == "CROSS_MODULE_KEY_SET_MISMATCH"
    message = exc_info.value.message
    assert "missing_in_w1" in message and "missing_in_w3" in message
    assert "TOY_W3_ONLY" in message
    assert "TOY_W1_ONLY" in message


def test_s280_astra02_partial_missing_key_in_w1_fails_closed():
    runs = _small_target_runs("TOY_PARTIAL")
    records = _compact_specs("TOY_PARTIAL")[:4]
    with pytest.raises(harness.OfflineHarnessError) as exc_info:
        harness.run_offline_annex_and_geometry_analysis(
            target_runs=runs,
            execution_records=records,
        )
    assert exc_info.value.code == "CROSS_MODULE_KEY_SET_MISMATCH"
    assert "missing_in_w1" in exc_info.value.message
    assert str(SEEDS[4]) in exc_info.value.message
    assert "missing_in_w3=[]" in exc_info.value.message


def test_s280_astra02_extra_w1_key_missing_in_w3_fails_closed():
    runs = _small_target_runs("TOY_EXTRA")
    records = _compact_specs("TOY_EXTRA") + [
        {"cluster_id": "TOY_EXTRA_ORPHAN", "seed": SEEDS[0], "m": 4, "v": 3}
    ]
    with pytest.raises(harness.OfflineHarnessError) as exc_info:
        harness.run_offline_annex_and_geometry_analysis(
            target_runs=runs,
            execution_records=records,
        )
    assert exc_info.value.code == "CROSS_MODULE_KEY_SET_MISMATCH"
    assert "missing_in_w1=[]" in exc_info.value.message
    assert "missing_in_w3" in exc_info.value.message
    assert "TOY_EXTRA_ORPHAN" in exc_info.value.message


def test_s280_astra02_duplicate_w3_target_seed_fails_closed():
    runs = _small_target_runs("TOY_DUP_W3")
    runs.append(copy.deepcopy(runs[0]))
    with pytest.raises(harness.OfflineHarnessError) as exc_info:
        harness.run_offline_annex_and_geometry_analysis(target_runs=runs)
    assert exc_info.value.code == "DUPLICATE_W3_TARGET_SEED"
    assert "TOY_DUP_W3" in exc_info.value.message


def test_s280_astra02_empty_cross_module_keys_fail_closed():
    with pytest.raises(harness.OfflineHarnessError) as exc1:
        harness.run_offline_annex_and_geometry_analysis(target_runs=[])
    assert exc1.value.code == "EMPTY_CROSS_MODULE_KEYS"
    runs = _small_target_runs("TOY_EMPTY_W1")
    with pytest.raises(harness.OfflineHarnessError) as exc2:
        harness.run_offline_annex_and_geometry_analysis(
            target_runs=runs,
            execution_records=[],
        )
    assert exc2.value.code == "EMPTY_CROSS_MODULE_KEYS"


def test_s280_astra06_compact_spec_records_true_shared_multi_arm_sequence():
    runs = _small_target_runs("TOY_MULTI")
    records = _compact_specs("TOY_MULTI", m=4, v=3)
    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=runs,
        execution_records=records,
    )
    budget = result["budget"]
    summary = budget["summary"]
    assert summary["execution_count"] == 20
    assert summary["baseline_execution_count"] == 5
    assert summary["initial_execution_count"] == 5
    assert summary["residual_only_execution_count"] == 5
    assert summary["reused_execution_count"] == 5
    assert summary["issued_shared_responses_count"] == 5
    assert summary["r4_candidate_evaluations_used"] == 15
    assert summary["shared_batch_calls_used"] == 5
    assert budget["max_arm_records_per_cluster_seed"] == 4
    assert budget["multi_arm_same_cluster_seed_present"] is True
    per_key = [
        r
        for r in budget["executions"]
        if r["cluster_id"] == "TOY_MULTI" and r["seed"] == SEEDS[0]
    ]
    assert len(per_key) == 4
    by_arm = {r["arm"]: r for r in per_key}
    assert by_arm["baseline_top5"]["baseline_top5"] is True
    assert by_arm["baseline_top5"]["r4_call_count"] == 0
    assert by_arm["baseline_top5"]["shared_batch_calls"] == 0
    assert by_arm["pose_score_top5"]["r4_call_count"] == 3
    assert by_arm["pose_score_top5"]["shared_batch_calls"] == 1
    assert by_arm["vs_rank_top5"]["reused_arm"] is True
    assert by_arm["vs_rank_top5"]["r4_call_count"] == 0
    assert by_arm["vs_rank_top5"]["shared_batch_calls"] == 0
    assert by_arm["residual_only"]["residual_only"] is True
    assert by_arm["residual_only"]["r4_call_count"] == 0
    assert by_arm["residual_only"]["shared_batch_calls"] == 0
    assert {(r["m"], r["v"]) for r in per_key} == {(4, 3)}
    assert result["cross_module_consistency"]["compared_key_count"] == 5
    assert result["cross_module_consistency"]["missing_in_w1"] == []
    assert result["cross_module_consistency"]["missing_in_w3"] == []
    assert result["cross_module_consistency"]["mismatches"] == []


def test_s280_astra06_explicit_same_key_arm_records_supported():
    runs = _small_target_runs("TOY_EXPLICIT_ARMS")
    records = []
    for seed in SEEDS:
        records.extend(
            [
                {
                    "cluster_id": "TOY_EXPLICIT_ARMS",
                    "seed": seed,
                    "m": 4,
                    "v": 3,
                    "arm": "baseline_top5",
                    "baseline_top5": True,
                },
                {
                    "cluster_id": "TOY_EXPLICIT_ARMS",
                    "seed": seed,
                    "m": 4,
                    "v": 3,
                    "arm": "pose_score_top5",
                    "r4_call_count": 3,
                    "shared_batch_calls": 1,
                },
                {
                    "cluster_id": "TOY_EXPLICIT_ARMS",
                    "seed": seed,
                    "m": 4,
                    "v": 3,
                    "arm": "vs_rank_top5",
                    "reused_arm": True,
                },
                {
                    "cluster_id": "TOY_EXPLICIT_ARMS",
                    "seed": seed,
                    "m": 4,
                    "v": 3,
                    "arm": "residual_only",
                    "residual_only": True,
                },
            ]
        )
    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=runs,
        execution_records=records,
    )
    summary = result["budget"]["summary"]
    assert summary["baseline_execution_count"] == 5
    assert summary["initial_execution_count"] == 5
    assert summary["reused_execution_count"] == 5
    assert summary["residual_only_execution_count"] == 5
    assert summary["r4_candidate_evaluations_used"] == 15
    assert summary["shared_batch_calls_used"] == 5
    assert result["cross_module_consistency"]["compared_key_count"] == 5


def test_s280_astra06_orphan_reuse_without_initial_fails_closed():
    runs = _small_target_runs("TOY_ORPHAN_REUSE")
    records = [
        {
            "cluster_id": "TOY_ORPHAN_REUSE",
            "seed": SEEDS[0],
            "m": 4,
            "v": 3,
            "arm": "vs_rank_top5",
            "reused_arm": True,
        }
    ]
    with pytest.raises(w1.AnnexStatsError) as exc_info:
        harness.run_offline_annex_and_geometry_analysis(
            target_runs=runs,
            execution_records=records,
        )
    assert exc_info.value.code == w1.REUSE_WITHOUT_INITIAL_RESPONSE


def test_s280_astra06_budget_ceiling_above_frozen_limit_fails_closed():
    runs = _small_target_runs("TOY_CEILING")
    for kwargs in (
        {"max_r4_candidate_evaluations": 999999},
        {"max_shared_batch_calls": 506},
        {"max_clusters": 102},
    ):
        with pytest.raises(w1.AnnexStatsError) as exc_info:
            harness.run_offline_annex_and_geometry_analysis(
                target_runs=runs,
                **kwargs,
            )
        assert exc_info.value.code == w1.BUDGET_CEILING_EXCEEDS_FROZEN_LIMIT


def test_s280_astra06_duplicate_cluster_seed_arm_fails_closed():
    runs = _small_target_runs("TOY_DUP_ARM")
    records = [
        {
            "cluster_id": "TOY_DUP_ARM",
            "seed": SEEDS[0],
            "m": 4,
            "v": 3,
            "arm": "pose_score_top5",
        },
        {
            "cluster_id": "TOY_DUP_ARM",
            "seed": SEEDS[0],
            "m": 4,
            "v": 3,
            "arm": "pose_score_top5",
        },
    ]
    with pytest.raises(w1.AnnexStatsError) as exc_info:
        harness.run_offline_annex_and_geometry_analysis(
            target_runs=runs,
            execution_records=records,
        )
    assert exc_info.value.code == w1.DUPLICATE_CLUSTER_SEED_ARM


def test_offline_annex_rejects_higher_is_better():
    with pytest.raises(w1.AnnexStatsError) as exc_info:
        harness.run_offline_annex_and_geometry_analysis(
            target_runs=_small_target_runs(),
            score_direction="higher_is_better",
        )
    assert exc_info.value.code == w1.INVALID_SCORE_DIRECTION


def test_offline_annex_rejects_4pci_and_2nj_tokens():
    for token in ("4PCI", "2NJ"):
        runs = _small_target_runs(f"TOY_{token}_TARGET")
        with pytest.raises(harness.OfflineHarnessError) as exc_info:
            harness.run_offline_annex_and_geometry_analysis(target_runs=runs)
        assert exc_info.value.code == "FORBIDDEN_EXPOSURE_TOKEN"
        assert token in exc_info.value.message


def test_s281_astra01_alpha_frozen_and_aggregate_never_authorizes_claim():
    rows = _r02_rows()
    agg = w1.aggregate_cluster_outcomes(
        rows, path="PATH_A_LOCK1_150", path_a_activation_approved=True
    )
    assert agg["confirmatory_claim_allowed"] is False
    assert agg["confirmatory_claim_authority"] == (
        "evaluate_annex_hypothesis_family_only"
    )
    assert agg["confirmatory_test_eligible"] is True
    assert agg["partial_with_failures"] is False
    assert agg["fail_closed_stop"] is False
    assert agg["r02_failure_reasons"] == []

    with pytest.raises(w1.AnnexStatsError) as exc_info:
        harness.run_offline_annex_and_geometry_analysis(
            target_runs=_small_target_runs("TOY_ALPHA"),
            cluster_outcomes=rows,
            path="PATH_A_LOCK1_150",
            path_a_activation_approved=True,
            alpha=0.1,
        )
    assert exc_info.value.code == w1.NON_FROZEN_CONFIRMATORY_ALPHA

    non_confirm = harness.run_offline_annex_and_geometry_analysis(
        target_runs=_small_target_runs("TOY_ALPHA"),
        cluster_outcomes=rows,
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=False,
        alpha=0.1,
    )
    hyp = non_confirm["hypothesis_family"]
    assert hyp["alpha_frozen_0_05"] is False
    assert hyp["confirmatory_gate_checks"]["alpha_frozen_0_05"] is False
    assert hyp["primary_rejected"] is False
    assert hyp["confirmatory_claim_allowed"] is False
    assert non_confirm["confirmatory_claim_allowed"] is False

    identical = {
        "baseline_top5": {f"c{i:03d}": "SUCCESS" for i in range(100)},
        "pose_score_top5": {f"c{i:03d}": "SUCCESS" for i in range(100)},
    }
    agg_identical = w1.aggregate_cluster_outcomes(
        identical,
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
    )
    assert agg_identical["confirmatory_claim_allowed"] is False
    assert agg_identical["confirmatory_test_eligible"] is True
    assert agg_identical["partial_with_failures"] is False
    assert agg_identical["fail_closed_stop"] is False
    assert agg_identical["r02_failure_reasons"] == []

    res_identical = harness.run_offline_annex_and_geometry_analysis(
        target_runs=_small_target_runs("TOY_IDENTICAL"),
        cluster_outcomes=identical,
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
    )
    assert res_identical["confirmatory_test_eligible"] is True
    assert res_identical["confirmatory_claim_allowed"] is False
    assert res_identical["outcome_aggregation"][
        "confirmatory_claim_allowed"
    ] is False
    assert res_identical["hypothesis_family"][
        "confirmatory_claim_allowed"
    ] is False
    assert res_identical["partial_with_failures"] is False
    assert res_identical["r02_failure_reasons"] == []
    assert res_identical["fail_closed_stop"] is False
    assert all(v is False for v in res_identical["claim_flags"].values())


@pytest.mark.parametrize(
    "case_id,pose_override,expected_reasons,expected_fail_stop,expected_status",
    [
        (
            "no_valid_candidates",
            {
                "validity_gate_passed": True,
                "v": 0,
                "eligible_count": 0,
                "r4_error": True,
                "success": False,
            },
            ["no_valid_candidates"],
            False,
            "TESTED",
        ),
        (
            "candidate_pool_shortfall",
            {
                "validity_gate_passed": True,
                "v": 3,
                "top_k": 5,
                "eligible_count": 3,
                "coverage_complete": True,
                "r4_error": False,
                "success": True,
            },
            ["candidate_pool_shortfall"],
            False,
            "TESTED",
        ),
        (
            "coverage_partial",
            {
                "validity_gate_passed": True,
                "v": 5,
                "r4_error": False,
                "coverage_complete": False,
                "success": True,
            },
            ["coverage_partial"],
            False,
            "TESTED",
        ),
        (
            "coverage_unavailable",
            {
                "validity_gate_passed": True,
                "v": 5,
                "coverage_status": "unavailable",
                "success": True,
            },
            ["coverage_unavailable"],
            False,
            "TESTED",
        ),
        (
            "invalid_pose_score",
            {
                "validity_gate_passed": True,
                "v": 5,
                "success": True,
                "invalid_in_selection": True,
            },
            ["invalid_pose_score"],
            True,
            "FAIL_CLOSED_STOP",
        ),
    ],
)
def test_s281_astra02_r02_triggers_propagate_through_harness(
    case_id,
    pose_override,
    expected_reasons,
    expected_fail_stop,
    expected_status,
):
    rows = _r02_rows(pose_override=pose_override)
    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=_small_target_runs("TOY_R02"),
        cluster_outcomes=rows,
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
        secondary_differences={
            "ANNEX_SEC_TOP1": [1] * 100,
            "sec_a": [1] * 100,
        },
    )
    assert result["r02_failure_reasons"] == expected_reasons
    assert result["partial_with_failures"] is True
    assert result["fail_closed_stop"] is expected_fail_stop
    assert result["confirmatory_test_eligible"] is False
    assert result["confirmatory_claim_allowed"] is False
    assert all(v is False for v in result["claim_flags"].values())

    agg = result["outcome_aggregation"]
    assert agg["r02_failure_reasons"] == expected_reasons
    assert agg["partial_with_failures"] is True
    assert agg["fail_closed_stop"] is expected_fail_stop
    assert agg["confirmatory_test_eligible"] is False
    assert agg["confirmatory_claim_allowed"] is False

    hyp = result["hypothesis_family"]
    assert hyp["r02_failure_reasons"] == expected_reasons
    assert hyp["partial_with_failures"] is True
    assert hyp["fail_closed_stop"] is expected_fail_stop
    assert hyp["status"] == expected_status
    assert hyp["primary_rejected"] is False
    assert hyp["confirmatory_claim_allowed"] is False
    assert hyp["confirmatory_gate_checks"]["partial_with_failures_false"] is False
    assert all(v is False for v in hyp["claim_flags"].values())
    if expected_fail_stop:
        assert hyp["immediate_fail_closed_stop"] is True
        assert hyp["primary_p_value"] is None
        for metric in ("ANNEX_SEC_TOP1", "sec_a"):
            sec = hyp["secondary_tests"][metric]
            assert sec["status"] == "NOT_TESTED_FAIL_CLOSED_STOP"
            assert sec["test"] is None
            assert sec["p_value_two_sided"] is None
            assert sec["holm_adjusted_p"] is None
            assert sec["included_in_holm_confirmatory_family"] is False
    else:
        assert hyp["primary_outcome"] == "UNKNOWN"
        for metric in ("ANNEX_SEC_TOP1", "sec_a"):
            sec = hyp["secondary_tests"][metric]
            assert sec["holm_adjusted_p"] is None
            assert sec["included_in_holm_confirmatory_family"] is False


def test_s281_astra02_layer3_normal_invalid_exclusion_preserves_partial_false():
    rows = _r02_rows(invalid_count=2)
    agg = w1.aggregate_cluster_outcomes(
        rows,
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
    )
    assert agg["r02_failure_reasons"] == []
    assert agg["partial_with_failures"] is False
    assert agg["fail_closed_stop"] is False
    assert agg["confirmatory_test_eligible"] is True
    assert agg["confirmatory_claim_allowed"] is False
    assert agg["diagnostic_counters"]["invalid_with_r4_error_count"] == 400

    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=_small_target_runs("TOY_LAYER3"),
        cluster_outcomes=rows,
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
        secondary_differences={"sec_a": [1] * 100},
    )
    assert result["r02_failure_reasons"] == []
    assert result["partial_with_failures"] is False
    assert result["fail_closed_stop"] is False
    assert result["confirmatory_test_eligible"] is True
    assert result["confirmatory_claim_allowed"] is False
    assert result["outcome_aggregation"]["diagnostic_counters"][
        "invalid_with_r4_error_count"
    ] == 400
    hyp = result["hypothesis_family"]
    assert hyp["r02_failure_reasons"] == []
    assert hyp["partial_with_failures"] is False
    assert hyp["fail_closed_stop"] is False
    assert hyp["status"] == "TESTED"
    assert hyp["primary_outcome"] == "REJECTED"
    assert hyp["primary_rejected"] is True
    assert hyp["raw_w1_confirmatory_claim_allowed"] is True
    assert hyp["confirmatory_claim_allowed"] is False
    assert hyp["secondary_tests"]["sec_a"]["rejected_at_alpha"] is True
    assert all(v is False for v in hyp["claim_flags"].values())
    assert all(v is False for v in result["claim_flags"].values())
    assert result["preserved_gates"]["G4"] == "BLOCKED"
    assert result["preserved_gates"]["R4.1"] == "BLOCKED"
    assert result["sealing_executed"] is False
    assert result["lock1_sealing_allowed"] is False


def test_s282_astra01_exact_counterexample_propagates_fail_closed_stop():
    rows = _r02_rows()
    rows["pose_score_top5"]["c000"] = {
        "validity_gate_passed": True,
        "v": 3,
        "eligible_count": 3,
        "top_k": 5,
        "coverage_status": "complete",
        "invalid_in_selection": True,
    }
    expected_reasons = [
        "candidate_pool_shortfall",
        "coverage_partial",
        "invalid_pose_score",
    ]
    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=_small_target_runs("TOY_S282_COUNTEREXAMPLE"),
        cluster_outcomes=rows,
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
        secondary_differences={
            "ANNEX_SEC_TOP1": [1] * 100,
            "sec_a": [1] * 100,
        },
    )
    assert result["partial_with_failures"] is True
    assert result["r02_failure_reasons"] == expected_reasons
    assert result["fail_closed_stop"] is True
    assert result["confirmatory_test_eligible"] is False
    assert result["confirmatory_claim_allowed"] is False

    agg = result["outcome_aggregation"]
    assert agg["partial_with_failures"] is True
    assert agg["r02_failure_reasons"] == expected_reasons
    assert agg["fail_closed_stop"] is True
    assert agg["confirmatory_claim_allowed"] is False
    unit = agg["raw_state_table"]["pose_score_top5"][
        "unit_classifications"
    ]["c000"]
    assert unit["outcome"] == "UNKNOWN"
    assert unit["r02_tier"] == w1.TIER2
    assert unit["r02_failure_reasons"] == expected_reasons
    assert unit["fail_closed_stop"] is True
    assert unit["immediate_fail_closed_stop"] is True

    hyp = result["hypothesis_family"]
    assert hyp["status"] == "FAIL_CLOSED_STOP"
    assert hyp["partial_with_failures"] is True
    assert hyp["r02_failure_reasons"] == expected_reasons
    assert hyp["fail_closed_stop"] is True
    assert hyp["immediate_fail_closed_stop"] is True
    assert hyp["primary_rejected"] is False
    assert hyp["primary_gate_passed"] is False
    assert hyp["primary_p_value"] is None
    assert hyp["confirmatory_claim_allowed"] is False
    assert hyp["confirmatory_gate_checks"]["partial_with_failures_false"] is False
    assert hyp["hierarchical_fixed_sequence"]["primary_gate_passed"] is False
    assert hyp["hierarchical_fixed_sequence"]["secondary_gate_run"] is False
    for metric in ("ANNEX_SEC_TOP1", "sec_a"):
        sec = hyp["secondary_tests"][metric]
        assert sec["status"] == "NOT_TESTED_FAIL_CLOSED_STOP"
        assert sec["test"] is None
        assert sec["p_value_two_sided"] is None
        assert sec["p_value_one_sided"] is None
        assert sec["holm_adjusted_p"] is None
        assert sec["adjusted_p_lt_alpha"] is False
        assert sec["rejected_at_alpha"] is False
        assert sec["included_in_holm_confirmatory_family"] is False
    assert all(v is False for v in hyp["claim_flags"].values())
    assert all(v is False for v in result["claim_flags"].values())
    assert result["sealing_executed"] is False
    assert result["lock1_sealing_allowed"] is False
    assert result["real_execution_authorized"] is False
    assert result["authorized_independent_evaluation_units"] == 0
    assert result["preserved_gates"]["G4"] == "BLOCKED"
    assert result["preserved_gates"]["R4.1"] == "BLOCKED"


def test_pr664_codex01_empty_leakage_candidate_fails_preflight():
    kwargs = _preflight_kwargs()
    kwargs["leakage_candidates"] = [{}]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "FIVE_CHANNEL_LEAKAGE_FAILED" in result["failure_codes"]
    assert result["leakage"]["all_accepted"] is False
    leakage = result["leakage"]["results"][0]
    assert leakage["accepted"] is False
    assert leakage["status"] == "FAIL_CLOSED"
    assert leakage["missing_evidence_channels"] == [1, 2, 3, 4, 5]
    for channel in range(1, 6):
        assert f"channel_{channel}_evidence_missing_fail_closed" in leakage[
            "failure_codes"
        ]
    # Population binding fixture remains valid, isolating the leakage failure.
    assert result["population_recheck_binding_ok"] is True


def test_pr664_codex02_missing_paired_counterpart_blocks_confirmatory_claim():
    baseline = {f"c{i:03d}": "NON_SUCCESS" for i in range(101)}
    pose = {f"c{i:03d}": "SUCCESS" for i in range(100)}
    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=_small_target_runs("TOY_CODEX02"),
        cluster_outcomes={
            "baseline_top5": baseline,
            "pose_score_top5": pose,
        },
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
    )
    assert result["missing_paired_counterpart_count"] == 1
    assert result["missing_paired_counterpart_clusters"] == ["c100"]
    assert result["outcome_aggregation"][
        "missing_paired_counterpart_count"
    ] == 1
    assert result["outcome_aggregation"][
        "missing_paired_counterpart_clusters"
    ] == ["c100"]
    assert "coverage_partial" in result["r02_failure_reasons"]
    assert "coverage_partial" in result["outcome_aggregation"][
        "r02_failure_reasons"
    ]
    assert result["partial_with_failures"] is True
    assert result["confirmatory_test_eligible"] is False
    assert result["confirmatory_claim_allowed"] is False
    hyp = result["hypothesis_family"]
    assert hyp["partial_with_failures"] is True
    assert hyp["missing_paired_counterpart_count"] == 1
    assert hyp["status"] == "TESTED"
    assert hyp["primary_outcome"] == "UNKNOWN"
    assert hyp["primary_rejected"] is False
    assert hyp["confirmatory_claim_allowed"] is False
    assert hyp["confirmatory_gate_checks"][
        "partial_with_failures_false"
    ] is False
    assert all(v is False for v in hyp["claim_flags"].values())
    assert all(v is False for v in result["claim_flags"].values())


def test_pr664_codex03_untestable_secondary_retained_in_holm_family():
    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=_small_target_runs("TOY_CODEX03"),
        cluster_outcomes=_r02_rows(),
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
        secondary_differences={
            "sec_a": [1] * 6 + [0] * 94,
            "sec_b": [],
        },
    )
    hyp = result["hypothesis_family"]
    assert hyp["status"] == "TESTED"
    assert hyp["primary_gate_passed"] is True
    assert hyp["hierarchical_fixed_sequence"]["secondary_gate_run"] is True
    assert hyp["raw_w1_confirmatory_claim_allowed"] is True
    assert hyp["confirmatory_claim_allowed"] is False
    sec_a = hyp["secondary_tests"]["sec_a"]
    sec_b = hyp["secondary_tests"]["sec_b"]
    assert sec_a["raw_p"] == 0.03125
    assert sec_a["holm_adjusted_p"] == 0.0625
    assert sec_a["adjusted_p_lt_alpha"] is False
    assert sec_a["rejected_at_alpha"] is False
    assert sec_a["status"] == "NOT_REJECTED"
    assert sec_b["status"] == "NOT_TESTABLE"
    assert sec_b["raw_p"] == 1.0
    assert sec_b["conservative_holm_p"] == 1.0
    assert sec_b["holm_adjusted_p"] == 1.0
    assert sec_b["rejected_at_alpha"] is False
    assert sec_b["delta_gt_zero"] is False
    assert sec_b["test"] is None
    assert sec_b["included_in_holm_confirmatory_family"] is True
    assert all(v is False for v in result["claim_flags"].values())


def _padded_hydrogen_intake_package(element_value):
    package = copy.deepcopy(_valid_geometry_package())
    receptor_heavy_coords = [15.569, 21.601, -6.387]
    package["coordinates"][3] = list(receptor_heavy_coords)
    package["pdb_coordinates"][3] = list(receptor_heavy_coords)
    package["sdf_coordinates"][3] = list(receptor_heavy_coords)
    package["ligand_atoms"][3]["element"] = element_value
    return package


def test_pr664_codex04_padded_hydrogen_excluded_geometry_identical():
    control = w3.evaluate_geometry_intake_package(
        _padded_hydrogen_intake_package("H")
    )
    padded = w3.evaluate_geometry_intake_package(
        _padded_hydrogen_intake_package(" H ")
    )
    assert control["status"] == "ADMITTED_NON_SEALING_AUDIT_PASS"
    assert padded["status"] == "ADMITTED_NON_SEALING_AUDIT_PASS"
    h_record = control["representative_geometry_record"]
    padded_record = padded["representative_geometry_record"]
    assert h_record["ligand_heavy_atom_count"] == 3
    assert padded_record["ligand_heavy_atom_count"] == 3
    assert padded_record["ligand_hydrogen_excluded_count"] == 1
    assert (
        padded_record["lig_rec_min_distance_A"]
        == h_record["lig_rec_min_distance_A"]
        > 1.0
    )
    assert (
        padded_record["contact_pair_count_le_4_0"]
        == h_record["contact_pair_count_le_4_0"]
        == 0
    )
    assert padded_record == h_record


def test_pr664_codex05_exact_counterexample_unrelated_sealed_cluster_fails_closed():
    kwargs = _preflight_kwargs()
    all_ids = _preflight_cluster_ids()
    kwargs["exposure_ledger"] = [
        _ledger_entry(cid) for cid in all_ids
    ] + [_ledger_entry("sealed_toy_001")]
    kwargs["sealed_cluster_ids"] = ["sealed_toy_001"]
    kwargs["path_b_exposed_cluster_ids"] = list(all_ids)
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "EXPOSURE_RECHECK_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["pre_evaluation_recheck_ok"] is True
    assert result["pre_evaluation_non_exposure_recheck"][
        "recheck_passed"
    ] is True
    binding = result["population_recheck_binding"]
    assert binding["ok"] is False
    assert binding["reclustered_population_count"] == 150
    assert binding["rechecked_eligible_count"] == 1
    assert set(binding["uncovered_reclustered_cluster_ids"]) == set(all_ids)
    assert set(binding["exposed_reclustered_cluster_ids"]) == set(all_ids)
    assert binding["contaminated_merged_components"] == []


def test_pr664_codex05_one_unsealed_counted_cluster_fails_closed():
    kwargs = _preflight_kwargs()
    all_ids = _preflight_cluster_ids()
    missing_id = all_ids[-1]
    kwargs["sealed_cluster_ids"] = [
        cid for cid in all_ids if cid != missing_id
    ]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert "EXPOSURE_RECHECK_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["pre_evaluation_recheck_ok"] is True
    binding = result["population_recheck_binding"]
    assert binding["ok"] is False
    assert binding["reclustered_population_count"] == 150
    assert binding["rechecked_eligible_count"] == 149
    assert binding["uncovered_reclustered_cluster_ids"] == [missing_id]
    assert binding["exposed_reclustered_cluster_ids"] == []
    assert binding["contaminated_merged_components"] == []


def test_pr664_codex05_exposed_member_of_merged_component_fails_closed():
    kwargs = _preflight_kwargs()
    existing = [f"e{i:03d}" for i in range(101)]
    new = [f"n{i:03d}" for i in range(50)]
    all_ids = existing + new
    exposed_id = "n000"
    entries = []
    for cid in all_ids:
        if cid == exposed_id:
            entries.append(
                _ledger_entry(
                    cid,
                    reference_access_event_id="evt-merged-exposed",
                    post_path_b_status=w2.EXPOSURE_STATE_PATH_B,
                    path_a_reuse_eligible=False,
                )
            )
        else:
            entries.append(_ledger_entry(cid))
    kwargs["existing_clusters"] = existing
    kwargs["new_candidates"] = new
    kwargs["merge_edges"] = [("e000", exposed_id)]
    kwargs["exposure_ledger"] = entries
    kwargs["sealed_cluster_ids"] = list(all_ids)
    kwargs["path_b_exposed_cluster_ids"] = [exposed_id]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["joint_reclustering_ok"] is True
    assert result["joint_reclustering"]["joint_total_clusters"] == 150
    assert result["joint_reclustering"]["net_new_clusters"] == 49
    assert "EXPOSURE_RECHECK_POPULATION_MISMATCH" in result["failure_codes"]
    binding = result["population_recheck_binding"]
    assert binding["ok"] is False
    assert binding["reclustered_population_count"] == 151
    assert binding["contaminated_merged_components"] == [
        ["e000", "n000"]
    ]
    assert binding["exposed_reclustered_cluster_ids"] == [exposed_id]
    assert binding["uncovered_reclustered_cluster_ids"] == [exposed_id]


def test_s284_astra01_conflicting_channel2_duplicate_metrics_fails_preflight():
    exact_candidate = {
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
    kwargs = _preflight_kwargs()
    kwargs["leakage_candidates"] = [exact_candidate]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["leakage"]["all_accepted"] is False
    assert "FIVE_CHANNEL_LEAKAGE_FAILED" in result["failure_codes"]
    leakage = result["leakage"]["results"][0]
    assert leakage["accepted"] is False
    assert leakage["status"] == "FAIL_CLOSED"
    assert (
        "channel_2_conflicting_duplicate_metric_fail_closed"
        in leakage["failure_codes"]
    )
    assert (
        "full_chain_paired_global_leakage_ge_threshold"
        in leakage["failure_codes"]
    )
    assert (
        "channel_2_no_hit_conflicts_with_hit_metric_fail_closed"
        in leakage["failure_codes"]
    )
    channel = leakage["channels"]["channel_2_full_chain_paired_global"]
    assert channel["triggered"] is True
    assert channel["conflicting_duplicate_metric"] is True
    assert channel["metric_values_by_field"]["I"] == [10, 40]
    # Population binding fixture remains valid; failure is isolated to leakage.
    assert result["population_recheck_binding_ok"] is True


@pytest.mark.parametrize(
    "outcomes,expected_missing,expected_ids",
    [
        (
            {
                "baseline_top5": {
                    f"b{i:03d}": "SUCCESS" for i in range(101)
                },
                "pose_score_top5": {},
            },
            101,
            [f"b{i:03d}" for i in range(101)],
        ),
        (
            {
                "baseline_top5": {},
                "pose_score_top5": {
                    f"p{i:03d}": "SUCCESS" for i in range(100)
                },
            },
            100,
            [f"p{i:03d}" for i in range(100)],
        ),
    ],
)
def test_s284_astra02_single_absent_primary_arm_e2e(
    outcomes, expected_missing, expected_ids
):
    agg = w1.aggregate_cluster_outcomes(
        copy.deepcopy(outcomes),
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
    )
    assert agg["paired_union_cluster_count"] == expected_missing
    assert agg["missing_paired_counterpart_count"] == expected_missing
    assert agg["missing_paired_counterpart_clusters"] == sorted(expected_ids)
    assert "coverage_partial" in agg["r02_failure_reasons"]
    assert agg["partial_with_failures"] is True
    assert agg["confirmatory_test_eligible"] is False
    assert agg["confirmatory_claim_allowed"] is False

    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=_small_target_runs("TOY_S284_ASTRA02"),
        cluster_outcomes=outcomes,
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
    )
    assert result["missing_paired_counterpart_count"] == expected_missing
    assert result["missing_paired_counterpart_clusters"] == sorted(
        expected_ids
    )
    assert result["outcome_aggregation"][
        "missing_paired_counterpart_count"
    ] == expected_missing
    assert result["outcome_aggregation"][
        "missing_paired_counterpart_clusters"
    ] == sorted(expected_ids)
    assert "coverage_partial" in result["r02_failure_reasons"]
    assert "coverage_partial" in result["outcome_aggregation"][
        "r02_failure_reasons"
    ]
    assert result["partial_with_failures"] is True
    assert result["confirmatory_test_eligible"] is False
    assert result["confirmatory_claim_allowed"] is False
    hyp = result["hypothesis_family"]
    assert hyp["status"] == "NOT_TESTABLE"
    assert hyp["primary_outcome"] == "UNKNOWN"
    assert hyp["primary_rejected"] is False
    assert hyp["partial_with_failures"] is True
    assert hyp["missing_paired_counterpart_count"] == expected_missing
    assert hyp["confirmatory_claim_allowed"] is False
    assert all(v is False for v in hyp["claim_flags"].values())
    assert all(v is False for v in result["claim_flags"].values())


def test_pr664_codex06_exact_counterexample_unrelated_audits_fails_closed():
    kwargs = _preflight_kwargs()
    new_ids = [f"n{i:03d}" for i in range(49)]
    kwargs["new_candidates"] = [
        {"candidate_id": cid, "source": "PDBbind"} for cid in new_ids
    ]
    unrelated = _eligible_leakage_candidate(candidate_id="9SYN")
    kwargs["eligibility_candidates"] = [unrelated]
    kwargs["leakage_candidates"] = [copy.deepcopy(unrelated)]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "CANDIDATE_AUDIT_POPULATION_MISMATCH" in result["failure_codes"]
    audit_binding = result["candidate_audit_binding"]
    assert audit_binding["ok"] is False
    assert set(audit_binding["uncovered_eligibility_new_ids"]) == set(
        new_ids
    )
    assert set(audit_binding["uncovered_leakage_new_ids"]) == set(new_ids)
    assert set(audit_binding["mismatched_new_node_metadata_ids"]) == set(
        new_ids
    )


@pytest.mark.parametrize("side", ["eligibility", "leakage"])
def test_pr664_codex06_partial_new_candidate_audit_coverage_fails_closed(side):
    kwargs = _preflight_kwargs()
    if side == "eligibility":
        kwargs["eligibility_candidates"] = kwargs[
            "eligibility_candidates"
        ][:-1]
    else:
        kwargs["leakage_candidates"] = kwargs["leakage_candidates"][:-1]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "CANDIDATE_AUDIT_POPULATION_MISMATCH" in result["failure_codes"]
    audit_binding = result["candidate_audit_binding"]
    assert audit_binding["ok"] is False
    if side == "eligibility":
        assert audit_binding["uncovered_eligibility_new_ids"] == ["n048"]
        assert audit_binding["uncovered_leakage_new_ids"] == []
    else:
        assert audit_binding["uncovered_eligibility_new_ids"] == []
        assert audit_binding["uncovered_leakage_new_ids"] == ["n048"]


def test_pr664_codex06_new_node_metadata_smuggling_fails_closed():
    kwargs = _preflight_kwargs()
    new_ids = [f"n{i:03d}" for i in range(49)]
    kwargs["new_candidates"] = [
        {
            "cluster_id": cid,
            **({"source": "PDBbind"} if cid == "n000" else {}),
        }
        for cid in new_ids
    ]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "CANDIDATE_AUDIT_POPULATION_MISMATCH" in result["failure_codes"]
    audit_binding = result["candidate_audit_binding"]
    assert audit_binding["ok"] is False
    assert audit_binding["uncovered_eligibility_new_ids"] == []
    assert audit_binding["uncovered_leakage_new_ids"] == []
    assert audit_binding["mismatched_new_node_metadata_ids"] == ["n000"]


def test_s285_astra_n01_mapping_typed_scalar_metric_fails_preflight():
    candidate = {
        "channel_1_no_hit": True,
        "channel_2": {"P": 100, "A": 100, "B": 100, "I": 10},
        "I": {},
        "channel_3_no_hit": True,
        "channel_4_no_hit": True,
        "channel_5_no_hit": True,
    }
    kwargs = _preflight_kwargs()
    kwargs["leakage_candidates"] = [candidate]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["leakage"]["all_accepted"] is False
    leakage = result["leakage"]["results"][0]
    assert leakage["accepted"] is False
    assert leakage["status"] == "FAIL_CLOSED"
    assert (
        "channel_2_conflicting_duplicate_metric_fail_closed"
        in leakage["failure_codes"]
    )
    assert (
        "channel_2_non_finite_or_invalid_metric"
        in leakage["failure_codes"]
    )
    channel = leakage["channels"]["channel_2_full_chain_paired_global"]
    assert channel["conflicting_duplicate_metric"] is True
    assert channel["triggered"] is True


def test_s286_astra01_source_alias_audit_type_separation_fails_closed():
    kwargs = _preflight_kwargs()
    new_ids = [f"n{i:03d}" for i in range(49)]
    eligibility_rows = copy.deepcopy(kwargs["eligibility_candidates"])
    for row in eligibility_rows:
        row.pop("source", None)
        row["data_source"] = "RCSB_PDB"
    leakage_rows = copy.deepcopy(kwargs["leakage_candidates"])
    for row in leakage_rows:
        row["source"] = "PDBbind"
    kwargs["eligibility_candidates"] = eligibility_rows
    kwargs["leakage_candidates"] = leakage_rows
    kwargs["new_candidates"] = [
        {"candidate_id": "n000", "source": "PDBbind"}
        if cid == "n000"
        else cid
        for cid in new_ids
    ]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "CANDIDATE_AUDIT_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["eligibility"]["all_accepted"] is True
    assert result["leakage"]["all_accepted"] is True
    audit_binding = result["candidate_audit_binding"]
    assert audit_binding["ok"] is False
    assert audit_binding["uncovered_eligibility_new_ids"] == []
    assert audit_binding["uncovered_leakage_new_ids"] == []
    assert audit_binding["mismatched_new_node_metadata_ids"] == ["n000"]


def test_s286_astra01_reverse_audit_type_tm_score_smuggling_fails_closed():
    kwargs = _preflight_kwargs()
    new_ids = [f"n{i:03d}" for i in range(49)]
    eligibility_rows = copy.deepcopy(kwargs["eligibility_candidates"])
    leakage_rows = copy.deepcopy(kwargs["leakage_candidates"])
    for row in eligibility_rows:
        if row.get("cluster_id") == "n000":
            row["tm_score"] = 0.65
    for row in leakage_rows:
        if row.get("cluster_id") == "n000":
            row["tm_score"] = 0.2
    kwargs["eligibility_candidates"] = eligibility_rows
    kwargs["leakage_candidates"] = leakage_rows
    kwargs["new_candidates"] = [
        {"candidate_id": "n000", "tm_score": 0.65}
        if cid == "n000"
        else cid
        for cid in new_ids
    ]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "CANDIDATE_AUDIT_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["eligibility"]["all_accepted"] is True
    assert result["leakage"]["all_accepted"] is True
    audit_binding = result["candidate_audit_binding"]
    assert audit_binding["ok"] is False
    assert audit_binding["uncovered_eligibility_new_ids"] == []
    assert audit_binding["uncovered_leakage_new_ids"] == []
    assert audit_binding["mismatched_new_node_metadata_ids"] == ["n000"]


def test_s286_astra01_eligibility_alias_conflict_license_id_fails_closed():
    kwargs = _preflight_kwargs()
    new_ids = [f"n{i:03d}" for i in range(49)]
    kwargs["new_candidates"] = [
        {"candidate_id": "n000", "license_id": "GPL-3.0"}
        if cid == "n000"
        else cid
        for cid in new_ids
    ]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "CANDIDATE_AUDIT_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["eligibility"]["all_accepted"] is True
    assert result["leakage"]["all_accepted"] is True
    audit_binding = result["candidate_audit_binding"]
    assert audit_binding["ok"] is False
    assert audit_binding["uncovered_eligibility_new_ids"] == []
    assert audit_binding["uncovered_leakage_new_ids"] == []
    assert audit_binding["mismatched_new_node_metadata_ids"] == ["n000"]


@pytest.mark.parametrize(
    "mutation,expected_code",
    [
        (
            lambda row: row.__setitem__("tm_score", {}),
            "channel_5_invalid_metric_fail_closed",
        ),
        (
            lambda row: row.__setitem__("channel_1_no_hit", {}),
            "channel_1_no_hit_invalid_fail_closed",
        ),
    ],
)
def test_s285_astra_n01_mapping_typed_scalar_metrics_fail_preflight(
    mutation, expected_code
):
    kwargs = _preflight_kwargs()
    leakage_rows = copy.deepcopy(kwargs["leakage_candidates"])
    mutation(leakage_rows[0])
    kwargs["leakage_candidates"] = leakage_rows
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["leakage"]["all_accepted"] is False
    leakage = result["leakage"]["results"][0]
    assert leakage["accepted"] is False
    assert leakage["status"] == "FAIL_CLOSED"
    assert expected_code in leakage["failure_codes"]


@pytest.mark.parametrize(
    "id_style,conflict_kind",
    [
        ("string", "source"),
        ("id_only_mapping", "source"),
        ("string", "license"),
        ("id_only_mapping", "license"),
    ],
)
def test_s287_astra01_id_only_candidates_check_audit_row_alias_conflicts(
    id_style, conflict_kind
):
    kwargs = _preflight_kwargs()
    new_ids = [f"n{i:03d}" for i in range(49)]
    eligibility_rows = copy.deepcopy(kwargs["eligibility_candidates"])
    for row in eligibility_rows:
        if row.get("cluster_id") == "n000":
            if conflict_kind == "source":
                row["source"] = "RCSB_PDB"
                row["data_source"] = "PDBbind"
            else:
                row["license"] = "CC0 1.0"
                row["license_id"] = "GPL-3.0"
    kwargs["eligibility_candidates"] = eligibility_rows
    if id_style == "id_only_mapping":
        kwargs["new_candidates"] = [
            {"cluster_id": "n000"} if cid == "n000" else cid
            for cid in new_ids
        ]
    else:
        kwargs["new_candidates"] = list(new_ids)
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "CANDIDATE_AUDIT_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["eligibility"]["all_accepted"] is True
    assert result["leakage"]["all_accepted"] is True
    audit_binding = result["candidate_audit_binding"]
    assert audit_binding["ok"] is False
    assert audit_binding["uncovered_eligibility_new_ids"] == []
    assert audit_binding["uncovered_leakage_new_ids"] == []
    assert audit_binding["mismatched_new_node_metadata_ids"] == ["n000"]


def test_pr664_codex07_unrelated_geometry_package_fails_closed():
    kwargs = _preflight_kwargs()
    kwargs["geometry_packages"] = [
        _geometry_package_for_new_id("UNRELATED_001")
    ]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "GEOMETRY_INTAKE_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["geometry_intake"]["all_accepted"] is False
    assert result["geometry_intake"]["evaluations"][0]["accepted"] is True
    binding = result["geometry_intake"]["geometry_population_binding"]
    assert binding["ok"] is False
    assert binding["new_candidates_count"] == 49
    assert binding["covered_geometry_new_count"] == 0
    assert binding["uncovered_geometry_new_ids"] == [
        f"n{i:03d}" for i in range(49)
    ]


def test_pr664_codex07_partial_geometry_coverage_fails_closed():
    kwargs = _preflight_kwargs()
    kwargs["geometry_packages"] = kwargs["geometry_packages"][:-1]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "GEOMETRY_INTAKE_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["geometry_intake"]["all_accepted"] is False
    binding = result["geometry_intake"]["geometry_population_binding"]
    assert binding["ok"] is False
    assert binding["new_candidates_count"] == 49
    assert binding["covered_geometry_new_count"] == 48
    assert binding["uncovered_geometry_new_ids"] == ["n048"]


def test_pr664_codex08_ledger_derived_sealed_population_passes_and_exposure_fails():
    kwargs = _preflight_kwargs()
    kwargs.pop("sealed_cluster_ids", None)
    kwargs.pop("sealed_eligible_cluster_ids", None)
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is True
    assert result["status"] == "PASS"
    assert result["failure_codes"] == []
    assert result["pre_evaluation_recheck_ok"] is True
    binding = result["population_recheck_binding"]
    assert binding["ok"] is True
    assert binding["rechecked_eligible_count"] == 150
    assert binding["uncovered_reclustered_cluster_ids"] == []
    assert binding["exposed_reclustered_cluster_ids"] == []

    bad_kwargs = _preflight_kwargs()
    bad_kwargs.pop("sealed_cluster_ids", None)
    bad_kwargs.pop("sealed_eligible_cluster_ids", None)
    entries = copy.deepcopy(bad_kwargs["exposure_ledger"])
    for entry in entries:
        if entry["cluster_id"] == "n000":
            entry["reference_access_event_id"] = "evt-codex08-exposed"
            entry["post_path_b_status"] = w2.EXPOSURE_STATE_PATH_B
            entry["path_a_reuse_eligible"] = False
    bad_kwargs["exposure_ledger"] = entries
    bad = harness.run_path_a_expansion_preflight(**bad_kwargs)
    assert bad["passed"] is False
    assert bad["status"] == "FAIL_CLOSED"
    assert bad["pre_evaluation_recheck_ok"] is False
    bad_binding = bad["population_recheck_binding"]
    assert bad_binding["ok"] is False
    assert "n000" in bad_binding["uncovered_reclustered_cluster_ids"]
    assert "n000" in bad_binding["exposed_reclustered_cluster_ids"]
    assert "PRE_EVALUATION_NON_EXPOSURE_RECHECK_FAILED" in bad[
        "failure_codes"
    ]
    assert "EXPOSURE_RECHECK_POPULATION_MISMATCH" in bad["failure_codes"]


def test_pr664_codex09_zero_eligible_shortfall_blocks_confirmatory_claim():
    pose = {f"c{i:02d}": "SUCCESS" for i in range(99)}
    pose["c99"] = {"v": 5, "eligible_count": 0, "success": False}
    outcomes = {
        "baseline_top5": {
            f"c{i:02d}": "NON_SUCCESS" for i in range(100)
        },
        "pose_score_top5": pose,
    }
    result = harness.run_offline_annex_and_geometry_analysis(
        target_runs=_small_target_runs("TOY_CODEX09"),
        cluster_outcomes=outcomes,
        path="PATH_A_LOCK1_150",
        path_a_activation_approved=True,
    )
    assert result["partial_with_failures"] is True
    assert "candidate_pool_shortfall" in result["r02_failure_reasons"]
    assert "candidate_pool_shortfall" in result["outcome_aggregation"][
        "r02_failure_reasons"
    ]
    assert result["confirmatory_test_eligible"] is False
    assert result["confirmatory_claim_allowed"] is False
    hyp = result["hypothesis_family"]
    assert hyp["partial_with_failures"] is True
    assert hyp["confirmatory_gate_checks"][
        "partial_with_failures_false"
    ] is False
    assert hyp["primary_gate_passed"] is False
    assert hyp["confirmatory_claim_allowed"] is False
    assert all(v is False for v in hyp["claim_flags"].values())
    assert all(v is False for v in result["claim_flags"].values())


def test_pr664_codex10_case_insensitive_pdb_id_duplicate_blocks_preflight():
    kwargs = _preflight_kwargs()
    leakage_rows = copy.deepcopy(kwargs["leakage_candidates"])
    leakage_rows[0]["pdb_id"] = "1ABC"
    kwargs["leakage_candidates"] = leakage_rows
    kwargs["known_pdb_ids"] = ["1abc"]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["leakage"]["all_accepted"] is False
    leakage = result["leakage"]["results"][0]
    assert leakage["accepted"] is False
    assert "exact_pdb_id_duplicate" in leakage["failure_codes"]


def test_s289_astra01_unvalidated_package_identity_keys_do_not_cover_missing_geometry():
    kwargs = _preflight_kwargs()
    packages = copy.deepcopy(kwargs["geometry_packages"])
    packages = [
        package
        for package in packages
        if package.get("candidate_id") != "n048"
    ]
    assert len(packages) == 48
    unrelated = _geometry_package_for_new_id("UNRELATED_001")
    unrelated["representative_id"] = "n048"
    unrelated["cluster_representative_id"] = "n048"
    packages.append(unrelated)
    kwargs["geometry_packages"] = packages
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "GEOMETRY_INTAKE_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["geometry_intake"]["all_accepted"] is False
    binding = result["geometry_intake"]["geometry_population_binding"]
    assert binding["ok"] is False
    assert binding["new_candidates_count"] == 49
    assert binding["covered_geometry_new_count"] == 48
    assert "n048" in binding["uncovered_geometry_new_ids"]


def test_s290_astra01_cluster_id_1to1_counterexample_fails_closed():
    kwargs = _preflight_kwargs()
    packages = copy.deepcopy(kwargs["geometry_packages"])
    packages = [
        package
        for package in packages
        if package.get("candidate_id") != "n048"
    ]
    assert len(packages) == 48
    mutated = False
    for package in packages:
        if package.get("candidate_id") == "n047":
            package["cluster_id"] = "n048"
            assert package["representative_pdb_id"] == "n047"
            mutated = True
    assert mutated
    kwargs["geometry_packages"] = packages
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "GEOMETRY_INTAKE_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["geometry_intake"]["all_accepted"] is False
    binding = result["geometry_intake"]["geometry_population_binding"]
    assert binding["ok"] is False
    assert binding["new_candidates_count"] == 49
    assert binding["covered_geometry_new_count"] == 48
    assert binding["uncovered_geometry_new_ids"] == ["n047"]
    assert binding["duplicate_geometry_cluster_ids"] == []


def test_s290_astra01_duplicate_geometry_cluster_ids_fail_closed():
    kwargs = _preflight_kwargs()
    packages = copy.deepcopy(kwargs["geometry_packages"])
    packages.append(copy.deepcopy(packages[0]))
    kwargs["geometry_packages"] = packages
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "GEOMETRY_INTAKE_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["geometry_intake"]["all_accepted"] is False
    binding = result["geometry_intake"]["geometry_population_binding"]
    assert binding["ok"] is False
    assert binding["new_candidates_count"] == 49
    assert binding["covered_geometry_new_count"] == 49
    assert binding["uncovered_geometry_new_ids"] == []
    assert binding["duplicate_geometry_cluster_ids"] == ["n000"]


def test_pr664_codex11_channel_scoped_generic_score_aliases_pass():
    kwargs = _preflight_kwargs()
    leakage_rows = copy.deepcopy(kwargs["leakage_candidates"])
    for row in leakage_rows:
        row.pop("pocket_similarity", None)
        row.pop("tm_score", None)
        row["channel_4"] = {"score": 0.2}
        row["channel_5"] = {"score": 0.3}
    kwargs["leakage_candidates"] = leakage_rows
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is True
    assert result["status"] == "PASS"
    assert result["leakage"]["all_accepted"] is True
    assert result["candidate_audit_binding"]["ok"] is True
    assert result["candidate_audit_binding"][
        "mismatched_new_node_metadata_ids"
    ] == []
    assert result["failure_codes"] == []


def test_pr664_codex11_same_channel_conflicting_score_alias_fails_closed():
    kwargs = _preflight_kwargs()
    leakage_rows = copy.deepcopy(kwargs["leakage_candidates"])
    for row in leakage_rows:
        row["channel_5"] = {"score": 0.3}
        row["tm_score"] = 0.65
    kwargs["leakage_candidates"] = leakage_rows
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["leakage"]["all_accepted"] is False
    assert result["candidate_audit_binding"]["ok"] is False
    leakage = result["leakage"]["results"][0]
    assert leakage["accepted"] is False
    assert (
        "channel_5_conflicting_duplicate_metric_fail_closed"
        in leakage["failure_codes"]
    )
    assert (
        "structure_tm_score_leakage_ge_threshold"
        in leakage["failure_codes"]
    )


def test_pr664_codex12_representative_structure_identity_mismatch_fails_preflight():
    kwargs = _preflight_kwargs()
    packages = copy.deepcopy(kwargs["geometry_packages"])
    first = packages[0]
    original_pdb = first["pdb_id"]
    original_rep = first["representative_pdb_id"]
    assert original_pdb == original_rep
    replacement = next(
        member
        for member in first["cluster_member_pdb_ids"]
        if member != original_rep
    )
    first["representative_pdb_id"] = replacement
    kwargs["geometry_packages"] = packages
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["geometry_intake"]["all_accepted"] is False
    failure = result["geometry_intake"]["evaluations"][0]
    assert failure["status"] == "REJECTED_FAIL_CLOSED"
    assert failure["code"] == "INTAKE_CLUSTER_REPRESENTATIVE_INVALID"
    assert failure["check_id"] == "RCPT-13_cluster_representative_integrity"
    assert "W3_GEOMETRY_INTAKE_FAILED" in result["failure_codes"]


def test_s291_astra_n01_extra_geometry_receipt_fails_closed():
    kwargs = _preflight_kwargs()
    packages = copy.deepcopy(kwargs["geometry_packages"])
    packages.append(_geometry_package_for_new_id("EXTRA_999"))
    kwargs["geometry_packages"] = packages
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert "GEOMETRY_INTAKE_POPULATION_MISMATCH" in result["failure_codes"]
    assert result["geometry_intake"]["all_accepted"] is False
    binding = result["geometry_intake"]["geometry_population_binding"]
    assert binding["ok"] is False
    assert binding["new_candidates_count"] == 49
    assert binding["covered_geometry_new_count"] == 49
    assert binding["uncovered_geometry_new_ids"] == []
    assert binding["duplicate_geometry_cluster_ids"] == []
    assert binding["extra_geometry_cluster_ids"] == ["EXTRA_999"]


def test_s292_astra_01_pdb_identifier_normalization_fails_preflight():
    # RCPT-20: padded lowercase exposed PDB ID must block 9SYN geometry.
    kwargs = _preflight_kwargs()
    packages = copy.deepcopy(kwargs["geometry_packages"])
    first = packages[0]
    first["pdb_id"] = "9SYN"
    first["representative_pdb_id"] = "9SYN"
    first["cluster_member_pdb_ids"] = ["9SYN", "9SYO", "9SYP"]
    first["cluster_member_count"] = 3
    first["path_b_exposed_cluster_ids"] = [" 9syn "]
    kwargs["geometry_packages"] = packages
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["geometry_intake"]["all_accepted"] is False
    failure = result["geometry_intake"]["evaluations"][0]
    assert failure["status"] == "REJECTED_FAIL_CLOSED"
    assert failure["code"] == "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED"
    assert failure["check_id"] == "RCPT-20_path_b_exposure_exclusion"
    assert "W3_GEOMETRY_INTAKE_FAILED" in result["failure_codes"]

    # RCPT-02: lowercase existing ledger PDB ID must block 9SYN geometry.
    kwargs2 = _preflight_kwargs()
    packages2 = copy.deepcopy(kwargs2["geometry_packages"])
    first2 = packages2[0]
    first2["pdb_id"] = "9SYN"
    first2["representative_pdb_id"] = "9SYN"
    first2["cluster_member_pdb_ids"] = ["9SYN", "9SYO", "9SYP"]
    first2["cluster_member_count"] = 3
    kwargs2["geometry_packages"] = packages2
    kwargs2["existing_ledger_ids"] = ["9syn"]
    result2 = harness.run_path_a_expansion_preflight(**kwargs2)
    assert result2["passed"] is False
    assert result2["status"] == "FAIL_CLOSED"
    assert result2["geometry_intake"]["all_accepted"] is False
    failure2 = result2["geometry_intake"]["evaluations"][0]
    assert failure2["status"] == "REJECTED_FAIL_CLOSED"
    assert failure2["code"] == "INTAKE_DUPLICATE_ID"
    assert failure2["check_id"] == "RCPT-02_unique_ids"
    assert "W3_GEOMETRY_INTAKE_FAILED" in result2["failure_codes"]


def test_pr664_codex13_local_domain_and_legacy_channel3_groups_separate():
    kwargs = _preflight_kwargs()
    eligibility_rows = copy.deepcopy(kwargs["eligibility_candidates"])
    leakage_rows = copy.deepcopy(kwargs["leakage_candidates"])
    for rows in (eligibility_rows, leakage_rows):
        for row in rows:
            row["local_alignment_identity"] = 0.20
            row["local_alignment_length"] = 20
            row["fident"] = 0.10
            row["alnlen"] = 10
    kwargs["eligibility_candidates"] = eligibility_rows
    kwargs["leakage_candidates"] = leakage_rows
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is True
    assert result["status"] == "PASS"
    assert result["leakage"]["all_accepted"] is True
    assert result["candidate_audit_binding"]["ok"] is True
    assert result["failure_codes"] == []
    channel_3 = result["leakage"]["results"][0]["channels"][
        "channel_3_local_domain_alignment"
    ]
    assert channel_3["triggered"] is False
    assert "channel_3_conflicting_duplicate_metric_fail_closed" not in channel_3[
        "failure_codes"
    ]

    # Intra-group explicit local identity conflict still fails closed.
    conflict_kwargs = _preflight_kwargs()
    conflict_rows = copy.deepcopy(conflict_kwargs["leakage_candidates"])
    for row in conflict_rows:
        row["local_alignment_identity"] = 0.20
        row["local_alignment_length"] = 20
        row["local_domain_identity"] = 0.35
        row["fident"] = 0.10
        row["alnlen"] = 10
    conflict_kwargs["leakage_candidates"] = conflict_rows
    conflict_result = harness.run_path_a_expansion_preflight(**conflict_kwargs)
    assert conflict_result["passed"] is False
    assert conflict_result["leakage"]["all_accepted"] is False
    conflict_codes = conflict_result["leakage"]["results"][0][
        "failure_codes"
    ]
    assert (
        "channel_3_conflicting_duplicate_metric_fail_closed"
        in conflict_codes
    )
    assert conflict_result["candidate_audit_binding"]["ok"] is False

    # Explicit local-domain threshold breach still fails closed.
    threshold_kwargs = _preflight_kwargs()
    threshold_rows = copy.deepcopy(threshold_kwargs["leakage_candidates"])
    for row in threshold_rows:
        row["local_alignment_identity"] = 0.50
        row["local_alignment_length"] = 60
        row["fident"] = 0.10
        row["alnlen"] = 10
    threshold_kwargs["leakage_candidates"] = threshold_rows
    threshold_result = harness.run_path_a_expansion_preflight(**threshold_kwargs)
    assert threshold_result["passed"] is False
    assert threshold_result["leakage"]["all_accepted"] is False
    threshold_codes = threshold_result["leakage"]["results"][0][
        "failure_codes"
    ]
    assert (
        "local_domain_alignment_leakage_ge_threshold" in threshold_codes
    )
    assert threshold_result["candidate_audit_binding"]["ok"] is False


def test_pr664_codex14_frozen_path_a_floor_violations_fail_closed():
    # target_clusters=149 with 149 joint clusters must fail closed.
    kwargs = _preflight_kwargs()
    kwargs["existing_clusters"] = kwargs["existing_clusters"][:-1]
    kwargs["target_clusters"] = 149
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["joint_reclustering"]["total_joint_clusters"] == 149
    assert result["joint_reclustering"]["meets_target_150"] is False
    assert "FROZEN_PATH_A_FLOOR_VIOLATED" in result["failure_codes"]
    assert result["joint_reclustering_ok"] is False

    # required_additional_clusters=48 must fail closed.
    kwargs2 = _preflight_kwargs()
    kwargs2["required_additional_clusters"] = 48
    result2 = harness.run_path_a_expansion_preflight(**kwargs2)
    assert result2["passed"] is False
    assert result2["status"] == "FAIL_CLOSED"
    assert result2["joint_reclustering"]["meets_required_additional_49"] is False
    assert "FROZEN_PATH_A_FLOOR_VIOLATED" in result2["failure_codes"]
    assert result2["joint_reclustering_ok"] is False

    # bool/non-int floor parameters must also fail closed.
    for bad_target, bad_required in ((True, 49), (150.0, 49), (150, True)):
        bad_kwargs = _preflight_kwargs()
        bad_kwargs["target_clusters"] = bad_target
        bad_kwargs["required_additional_clusters"] = bad_required
        bad_result = harness.run_path_a_expansion_preflight(**bad_kwargs)
        assert bad_result["passed"] is False
        assert "FROZEN_PATH_A_FLOOR_VIOLATED" in bad_result["failure_codes"]


def test_pr664_codex16_deposition_and_publication_dates_separate_from_release():
    # Exact CODEX-16: earlier deposition_date alongside June release date passes.
    kwargs = _preflight_kwargs()
    eligibility_rows = copy.deepcopy(kwargs["eligibility_candidates"])
    for row in eligibility_rows:
        row["release_date_utc"] = "2020-06-01T12:00:00Z"
        row["deposition_date"] = "2020-05-01T12:00:00Z"
    kwargs["eligibility_candidates"] = eligibility_rows
    direct = w2.audit_candidate_eligibility(eligibility_rows[0])
    assert direct["accepted"] is True
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is True
    assert result["status"] == "PASS"
    assert result["candidate_audit_binding"]["ok"] is True
    assert result["failure_codes"] == []

    # publication_date alongside release_date_utc also passes.
    pub_kwargs = _preflight_kwargs()
    pub_rows = copy.deepcopy(pub_kwargs["eligibility_candidates"])
    for row in pub_rows:
        row["release_date_utc"] = "2020-06-01T12:00:00Z"
        row["publication_date"] = "2019-12-01T12:00:00Z"
    pub_kwargs["eligibility_candidates"] = pub_rows
    pub_direct = w2.audit_candidate_eligibility(pub_rows[0])
    assert pub_direct["accepted"] is True
    pub_result = harness.run_path_a_expansion_preflight(**pub_kwargs)
    assert pub_result["passed"] is True
    assert pub_result["candidate_audit_binding"]["ok"] is True

    # Conflicting deposition_date vs deposition_date_utc still fails closed.
    dep_bad_kwargs = _preflight_kwargs()
    dep_bad_rows = copy.deepcopy(dep_bad_kwargs["eligibility_candidates"])
    for row in dep_bad_rows:
        row["deposition_date"] = "2020-05-01T12:00:00Z"
        row["deposition_date_utc"] = "2020-05-02T12:00:00Z"
    dep_bad_kwargs["eligibility_candidates"] = dep_bad_rows
    dep_bad = harness.run_path_a_expansion_preflight(**dep_bad_kwargs)
    assert dep_bad["passed"] is False
    assert dep_bad["candidate_audit_binding"]["ok"] is False
    assert "CANDIDATE_AUDIT_POPULATION_MISMATCH" in dep_bad["failure_codes"]

    # Conflicting release_date vs release_date_utc still fails closed.
    rel_bad_kwargs = _preflight_kwargs()
    rel_bad_rows = copy.deepcopy(rel_bad_kwargs["eligibility_candidates"])
    for row in rel_bad_rows:
        row["release_date"] = "2020-06-01T12:00:00Z"
        row["release_date_utc"] = "2020-06-02T12:00:00Z"
    rel_bad_kwargs["eligibility_candidates"] = rel_bad_rows
    rel_bad = harness.run_path_a_expansion_preflight(**rel_bad_kwargs)
    assert rel_bad["passed"] is False
    assert rel_bad["candidate_audit_binding"]["ok"] is False
    assert "CANDIDATE_AUDIT_POPULATION_MISMATCH" in rel_bad["failure_codes"]


def test_pr664_codex15_geometry_digest_binding_fails_preflight():
    kwargs = _preflight_kwargs()
    packages = copy.deepcopy(kwargs["geometry_packages"])
    package = packages[0]
    base_receipt = w3.evaluate_geometry_intake_package(copy.deepcopy(package))
    expected_hash = base_receipt["representative_geometry_record"][
        "geometry_integrity_sha256"
    ]
    package["expected_geometry_integrity_sha256"] = expected_hash
    for key in ("coordinates", "pdb_coordinates", "sdf_coordinates"):
        package[key][0][0] += 0.2
    kwargs["geometry_packages"] = packages
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["geometry_intake"]["all_accepted"] is False
    assert "W3_GEOMETRY_INTAKE_FAILED" in result["failure_codes"]
    failure = result["geometry_intake"]["evaluations"][0]
    assert failure["status"] == "REJECTED_FAIL_CLOSED"
    assert failure["code"] == "INTAKE_CLUSTER_REPRESENTATIVE_INVALID"
    assert failure["check_id"] == "RCPT-13_cluster_representative_integrity"


def test_s293_astra_n01_reverse_pdb_case_normalization_fails_preflight():
    kwargs = _preflight_kwargs()
    packages = copy.deepcopy(kwargs["geometry_packages"])
    package = packages[0]
    package["pdb_id"] = "9syn"
    package["representative_pdb_id"] = "9syn"
    package["cluster_member_pdb_ids"] = ["9SYN", "9SYO"]
    package["cluster_member_count"] = 2
    assert package["candidate_id"] == "n000"
    assert package["candidate_id"].upper() != "9SYN"
    kwargs["geometry_packages"] = packages
    kwargs["existing_ledger_ids"] = ["9SYN"]
    result = harness.run_path_a_expansion_preflight(**kwargs)
    assert result["passed"] is False
    assert result["status"] == "FAIL_CLOSED"
    assert result["geometry_intake"]["all_accepted"] is False
    failure = result["geometry_intake"]["evaluations"][0]
    assert failure["status"] == "REJECTED_FAIL_CLOSED"
    assert failure["code"] == "INTAKE_DUPLICATE_ID"
    assert failure["check_id"] == "RCPT-02_unique_ids"
    assert "W3_GEOMETRY_INTAKE_FAILED" in result["failure_codes"]


def test_s296_release_date_precedence_without_release_date_fails_and_passes():
    # Direction 1: out-of-window release_date_utc beats in-window deposition_date.
    kwargs = _preflight_kwargs()
    bad_rows = []
    for row in kwargs["eligibility_candidates"]:
        record = copy.deepcopy(row)
        record.pop("release_date", None)
        record["release_date_utc"] = "2026-12-24T00:00:00Z"
        record["deposition_date"] = "2026-12-01T00:00:00Z"
        bad_rows.append(record)
    kwargs["eligibility_candidates"] = bad_rows
    bad_result = harness.run_path_a_expansion_preflight(**kwargs)
    assert bad_result["passed"] is False
    assert bad_result["status"] == "FAIL_CLOSED"
    assert bad_result["eligibility"]["all_accepted"] is False
    for row_result in bad_result["eligibility"]["results"]:
        assert row_result["accepted"] is False
        assert "timestamp_out_of_window" in row_result["failure_codes"]
        assert (
            row_result["normalized"]["timestamp_utc"]
            == "2026-12-24T00:00:00Z"
        )
    assert "CANDIDATE_ELIGIBILITY_FAILED" in bad_result["failure_codes"]

    # Direction 2: in-window release_date_utc beats earlier deposition_date.
    kwargs2 = _preflight_kwargs()
    good_rows = []
    for row in kwargs2["eligibility_candidates"]:
        record = copy.deepcopy(row)
        record.pop("release_date", None)
        record["release_date_utc"] = "2020-06-15T00:00:00Z"
        record["deposition_date"] = "2019-11-01T00:00:00Z"
        good_rows.append(record)
    kwargs2["eligibility_candidates"] = good_rows
    good_result = harness.run_path_a_expansion_preflight(**kwargs2)
    assert good_result["passed"] is True
    assert good_result["status"] == "PASS"
    assert good_result["eligibility"]["all_accepted"] is True
    for row_result in good_result["eligibility"]["results"]:
        assert row_result["accepted"] is True
        assert (
            row_result["normalized"]["timestamp_utc"]
            == "2020-06-15T00:00:00Z"
        )
    assert good_result["failure_codes"] == []


def test_stage28_hygiene_stdlib_only_no_local_home_paths_no_trailing_whitespace():
    home_token = "/home/" + "betelgeuze"
    for rel in NEW_STAGE28_FILES:
        source = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert home_token not in source, rel
        for line_no, line in enumerate(source.splitlines(), 1):
            assert line == line.rstrip(), f"trailing whitespace: {rel}:{line_no}"
    allowed_stdlib = set(sys.stdlib_module_names) | {"__future__", "betelgeuze_app"}
    forbidden_runtime = {
        "urllib",
        "urllib3",
        "requests",
        "socket",
        "http",
        "ftplib",
        "numpy",
        "rdkit",
        "subprocess",
    }
    for rel in PRODUCTION_MODULES:
        source = (REPO_ROOT / rel).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        assert imported <= allowed_stdlib, (rel, imported - allowed_stdlib)
        assert not (imported & forbidden_runtime), (rel, imported & forbidden_runtime)
    harness_source = (
        REPO_ROOT / "betelgeuze_app/step11_offline_eval_harness.py"
    ).read_text(encoding="utf-8")
    assert "run_docking_pipeline" not in harness_source
    assert "rescorer_r4_pose_vs" not in harness_source
    assert "subprocess" not in harness_source
    assert "numpy" not in harness_source
    assert "[1, 1, 1, 1, 1, 1, 1, 1]" not in harness_source
    for token in (
        "r02_failure_reasons",
        "fail_closed_stop",
        "confirmatory_test_eligible",
        "partial_with_failures=partial_with_failures",
        "r02_failure_reasons=r02_failure_reasons",
        "fail_closed_stop=fail_closed_stop",
    ):
        assert token in harness_source
