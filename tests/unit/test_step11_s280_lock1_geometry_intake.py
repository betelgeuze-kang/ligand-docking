#!/usr/bin/env python3
"""Pytest tests for Stage 2.8.0 W3 lock1 geometry intake gate v2 and controls.

Compatible with both import layouts:
  * repository placement: betelgeuze_app.lock1_geometry_intake
  * local test placement: lock1_geometry_intake
No local absolute paths, network access, reference ligand access or RMSD.
"""
from __future__ import annotations

import copy
import math
from pathlib import Path

try:
    from betelgeuze_app import lock1_geometry_intake as lgi
except ImportError:
    import lock1_geometry_intake as lgi


EXPECTED_CHECKS = (
    "RCPT-01_required_fields",
    "RCPT-02_unique_ids",
    "RCPT-03_exposure_token_exclusion",
    "RCPT-04_receptor_heavy_atom_parse",
    "RCPT-05_ligand_heavy_atom_parse",
    "RCPT-06_altloc_highest_occupancy",
    "RCPT-07_element_order_match",
    "RCPT-08_coordinate_finiteness_and_dimension",
    "RCPT-09_atom_count_match",
    "RCPT-10_format_rounding_tolerance",
    "RCPT-11_contact_definition_inclusive_le_4_0",
    "RCPT-12_distance_bins_recording_only",
    "RCPT-13_cluster_representative_integrity",
    "RCPT-14_invalid_candidate_ledger_retention",
    "RCPT-15_continuous_metrics_order_invariance",
    "RCPT-16_pair_non_independence_disclosure",
    "RCPT-17_no_reference_or_rmsd_evidence",
    "RCPT-18_non_sealing_attestation",
    "RCPT-19_w1_plan_interface_fields",
    "RCPT-20_path_b_exposure_exclusion",
    "RCPT-21_variable_denominator_no_coercion",
)

EXPECTED_CODES = (
    "INTAKE_MISSING_REQUIRED_FIELD",
    "INTAKE_DUPLICATE_ID",
    "INTAKE_FORBIDDEN_EXPOSURE_TOKEN",
    "INTAKE_MALFORMED_PDB_RECORD",
    "INTAKE_MALFORMED_LIGAND_RECORD",
    "INTAKE_ALTLOC_OCCUPANCY_TIE",
    "INTAKE_ELEMENT_ORDER_MISMATCH",
    "INTAKE_NONFINITE_COORDINATE",
    "INTAKE_WRONG_DIMENSION",
    "INTAKE_WRONG_ATOM_COUNT",
    "INTAKE_ROUNDING_TOLERANCE_EXCEEDED",
    "INTAKE_CONTACT_DEFINITION_VIOLATION",
    "INTAKE_THREE_ANGSTROM_FILTER_PROHIBITED",
    "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
    "INTAKE_INVALID_LEDGER_VIOLATION",
    "INTAKE_ORDER_SEMANTICS_VIOLATION",
    "INTAKE_PAIR_INDEPENDENCE_VIOLATION",
    "INTAKE_REFERENCE_OR_RMSD_ACCESS_VIOLATION",
    "INTAKE_NON_SEALING_ATTESTATION_VIOLATION",
    "INTAKE_W1_INTERFACE_MISMATCH",
    "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED",
    "INVALID_CANDIDATE_DENOMINATOR_COERCION",
)


def _atom_line(
    serial: int,
    name: str,
    altloc: str,
    resname: str,
    chain: str,
    resseq: int,
    x: float,
    y: float,
    z: float,
    occ: float,
    element: str,
    *,
    bfactor: float = 0.0,
) -> str:
    return (
        f"ATOM  {serial:5d} {name:<4s}{altloc:1s}{resname:>3s} {chain:1s}{resseq:4d}    "
        f"{x:8.3f}{y:8.3f}{z:8.3f}{occ:6.2f}{bfactor:6.2f}          {element:>2s}  "
    )


def _valid_package() -> dict:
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
    attestation = copy.deepcopy(lgi.NON_SEALING_ATTESTATION)
    return {
        "package_id": "synthetic_package_001",
        "intake_gate_id": lgi.INTAKE_GATE_ID,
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
            "intake_gate_id": lgi.INTAKE_GATE_ID,
            "required_checks": list(lgi.REQUIRED_CHECKS_21),
            "fail_closed_codes": list(lgi.FAIL_CLOSED_CODES_22),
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


def _set_nested_true(package: dict) -> None:
    package["non_sealing_attestation"]["required_fields"]["lock1_sealing_allowed"] = True


def _few_heavy_ligand(package: dict) -> None:
    package["ligand_atoms"] = [{"element": "C"}, {"element": "H"}]
    package["ligand_element_order"] = ["C", "H"]
    package["coordinates"] = package["coordinates"][:2]
    package["pdb_coordinates"] = package["pdb_coordinates"][:2]
    package["sdf_coordinates"] = package["sdf_coordinates"][:2]


def _mutation_cases() -> list[tuple[str, str, str, callable, dict]]:
    def mut(fn):
        def apply(package: dict) -> None:
            fn(package)
        return apply

    return [
        ("missing_required_field", "RCPT-01_required_fields", "INTAKE_MISSING_REQUIRED_FIELD", mut(lambda p: p.pop("ligand_atoms")), {}),
        ("existing_ledger_duplicate", "RCPT-02_unique_ids", "INTAKE_DUPLICATE_ID", mut(lambda p: None), {"existing_ledger_ids": ["9SYN"]}),
        ("duplicate_ledger_row", "RCPT-02_unique_ids", "INTAKE_DUPLICATE_ID", mut(lambda p: p["ledger_rows"].append({"candidate_id": "9SYN", "valid": True})), {}),
        ("exposure_token_4pci", "RCPT-03_exposure_token_exclusion", "INTAKE_FORBIDDEN_EXPOSURE_TOKEN", mut(lambda p: p.__setitem__("cluster_id", "4PCI_case")), {}),
        ("exposure_token_2nj", "RCPT-03_exposure_token_exclusion", "INTAKE_FORBIDDEN_EXPOSURE_TOKEN", mut(lambda p: p.__setitem__("pdb_id", "2NJ_case")), {}),
        ("malformed_pdb_record", "RCPT-04_receptor_heavy_atom_parse", "INTAKE_MALFORMED_PDB_RECORD", mut(lambda p: p["receptor_pdb_records"].__setitem__(0, "ATOM  MALFORMED_RECORD")), {}),
        ("too_few_heavy_ligand_atoms", "RCPT-05_ligand_heavy_atom_parse", "INTAKE_MALFORMED_LIGAND_RECORD", mut(_few_heavy_ligand), {}),
        (
            "altloc_occupancy_tie",
            "RCPT-06_altloc_highest_occupancy",
            "INTAKE_ALTLOC_OCCUPANCY_TIE",
            mut(
                lambda p: p.__setitem__(
                    "receptor_pdb_records",
                    [
                        _atom_line(1, "CA", "A", "GLY", "A", 42, 16.112, 20.257, -6.558, 0.50, "C"),
                        _atom_line(2, "CA", "B", "GLY", "A", 42, 16.150, 20.300, -6.550, 0.50, "C"),
                    ],
                )
            ),
            {},
        ),
        ("element_order_mismatch", "RCPT-07_element_order_match", "INTAKE_ELEMENT_ORDER_MISMATCH", mut(lambda p: p.__setitem__("ligand_element_order", ["C", "O", "N", "H"])), {}),
        ("blank_ligand_element", "RCPT-07_element_order_match", "INTAKE_ELEMENT_ORDER_MISMATCH", mut(lambda p: p["ligand_atoms"][0].__setitem__("element", " ")), {}),
        ("nan_coordinate", "RCPT-08_coordinate_finiteness_and_dimension", "INTAKE_NONFINITE_COORDINATE", mut(lambda p: p["coordinates"].__setitem__(0, [float("nan"), 0.0, 0.0])), {}),
        ("inf_coordinate", "RCPT-08_coordinate_finiteness_and_dimension", "INTAKE_NONFINITE_COORDINATE", mut(lambda p: p["coordinates"].__setitem__(0, [float("inf"), 0.0, 0.0])), {}),
        ("bool_coordinate", "RCPT-08_coordinate_finiteness_and_dimension", "INTAKE_NONFINITE_COORDINATE", mut(lambda p: p["coordinates"].__setitem__(0, [True, 0.0, 0.0])), {}),
        ("wrong_dimension", "RCPT-08_coordinate_finiteness_and_dimension", "INTAKE_WRONG_DIMENSION", mut(lambda p: p["coordinates"].__setitem__(0, [1.0, 2.0])), {}),
        ("wrong_atom_count", "RCPT-09_atom_count_match", "INTAKE_WRONG_ATOM_COUNT", mut(lambda p: p["coordinates"].pop()), {}),
        ("pdb_rounding_over", "RCPT-10_format_rounding_tolerance", "INTAKE_ROUNDING_TOLERANCE_EXCEEDED", mut(lambda p: p["pdb_coordinates"].__setitem__(0, [1.2346, 0.5, -0.25])), {}),
        ("sdf_rounding_over", "RCPT-10_format_rounding_tolerance", "INTAKE_ROUNDING_TOLERANCE_EXCEEDED", mut(lambda p: p["sdf_coordinates"].__setitem__(0, [1.23406, 0.5, -0.25])), {}),
        ("contact_definition_strict_less", "RCPT-11_contact_definition_inclusive_le_4_0", "INTAKE_CONTACT_DEFINITION_VIOLATION", mut(lambda p: p.__setitem__("contact_definition", "heavy-atom distance " + "<" + " 4.0 A")), {}),
        ("three_angstrom_filter_used", "RCPT-12_distance_bins_recording_only", "INTAKE_THREE_ANGSTROM_FILTER_PROHIBITED", mut(lambda p: p.__setitem__("three_angstrom_filter_used", True)), {}),
        ("representative_not_member", "RCPT-13_cluster_representative_integrity", "INTAKE_CLUSTER_REPRESENTATIVE_INVALID", mut(lambda p: p.__setitem__("representative_pdb_id", "9OTHER")), {}),
        ("member_count_mismatch", "RCPT-13_cluster_representative_integrity", "INTAKE_CLUSTER_REPRESENTATIVE_INVALID", mut(lambda p: p.__setitem__("cluster_member_count", 2)), {}),
        ("invalid_candidate_selected", "RCPT-14_invalid_candidate_ledger_retention", "INTAKE_INVALID_LEDGER_VIOLATION", mut(lambda p: p["selected_candidate_ids"].append("9SYI")), {}),
        ("invalid_label_altered", "RCPT-14_invalid_candidate_ledger_retention", "INTAKE_INVALID_LEDGER_VIOLATION", mut(lambda p: p["ledger_rows"][2].__setitem__("valid", True)), {}),
        ("order_semantics_violation", "RCPT-15_continuous_metrics_order_invariance", "INTAKE_ORDER_SEMANTICS_VIOLATION", mut(lambda p: p.__setitem__("clusterings_primary", True)), {}),
        ("pair_independence_violation", "RCPT-16_pair_non_independence_disclosure", "INTAKE_PAIR_INDEPENDENCE_VIOLATION", mut(lambda p: p.__setitem__("pair_non_independence_disclosed", False)), {}),
        ("reference_access_count", "RCPT-17_no_reference_or_rmsd_evidence", "INTAKE_REFERENCE_OR_RMSD_ACCESS_VIOLATION", mut(lambda p: p.__setitem__("reference_ligand_access_count", 1)), {}),
        ("new_rmsd_count", "RCPT-17_no_reference_or_rmsd_evidence", "INTAKE_REFERENCE_OR_RMSD_ACCESS_VIOLATION", mut(lambda p: p.__setitem__("new_rmsd_computation_count", 1)), {}),
        ("non_sealing_attestation_true", "RCPT-18_non_sealing_attestation", "INTAKE_NON_SEALING_ATTESTATION_VIOLATION", mut(_set_nested_true), {}),
        ("non_sealing_attestation_missing", "RCPT-01_required_fields", "INTAKE_MISSING_REQUIRED_FIELD", mut(lambda p: p.pop("non_sealing_attestation")), {}),
        ("w1_interface_wrong_gate_id", "RCPT-19_w1_plan_interface_fields", "INTAKE_W1_INTERFACE_MISMATCH", mut(lambda p: p["w1_plan_linkage"].__setitem__("intake_gate_id", "wrong_gate")), {}),
        ("w1_interface_missing_key", "RCPT-19_w1_plan_interface_fields", "INTAKE_W1_INTERFACE_MISMATCH", mut(lambda p: p["w1_plan_linkage"].pop("required_checks")), {}),
        ("path_b_exposed_true", "RCPT-20_path_b_exposure_exclusion", "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED", mut(lambda p: p.__setitem__("path_b_exposed", True)), {}),
        ("path_b_exposed_cluster_in_list", "RCPT-20_path_b_exposure_exclusion", "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED", mut(lambda p: p["path_b_exposed_cluster_ids"].append("9SYN")), {}),
        ("denominator_declared_32_30_2", "RCPT-21_variable_denominator_no_coercion", "INVALID_CANDIDATE_DENOMINATOR_COERCION", mut(lambda p: p.update({"total_candidate_count": 32, "valid_candidate_count": 30, "invalid_candidate_count": 2, "total_pair_count": 496, "valid_pair_count": 435})), {}),
        ("denominator_coercion_flag", "RCPT-21_variable_denominator_no_coercion", "INVALID_CANDIDATE_DENOMINATOR_COERCION", mut(lambda p: p.__setitem__("coercion_to_32_30_2_performed", True)), {}),
        ("denominator_observed_padding", "RCPT-21_variable_denominator_no_coercion", "INVALID_CANDIDATE_DENOMINATOR_COERCION", mut(lambda p: p["observed_candidate_ids"].append("padded_id")), {}),
        ("denominator_ledger_deletion", "RCPT-21_variable_denominator_no_coercion", "INVALID_CANDIDATE_DENOMINATOR_COERCION", mut(lambda p: p["ledger_rows"].pop(1)), {}),
    ]


def _double_checked_low_occupancy_tie() -> list[str]:
    return [
        _atom_line(1, "CA", "A", "GLY", "A", 42, 0.0, 0.0, 0.0, 0.50, "C"),
        _atom_line(2, "CA", "B", "GLY", "A", 42, 0.1, 0.0, 0.0, 0.50, "C"),
    ]


def test_constant_ids_exact_and_counts():
    assert tuple(lgi.REQUIRED_CHECKS_21) == EXPECTED_CHECKS
    assert tuple(lgi.FAIL_CLOSED_CODES_22) == EXPECTED_CODES
    assert len(lgi.REQUIRED_CHECKS_21) == 21
    assert len(lgi.FAIL_CLOSED_CODES_22) == 22
    assert len(set(lgi.REQUIRED_CHECKS_21)) == 21
    assert len(set(lgi.FAIL_CLOSED_CODES_22)) == 22
    assert lgi.INTAKE_GATE_ID == "stage265_w3_expansion_49_geometry_intake_v2"
    assert lgi.NON_SEALING_ATTESTATION["attestation_status"] == "NON_SEALING_OFFLINE_INTAKE_ONLY"
    req = lgi.NON_SEALING_ATTESTATION["required_fields"]
    assert req["lock1_sealing_allowed"] is False
    assert req["vault_sealed"] is False
    assert req["locked_v1_exists"] is False
    assert req["real_execution_authorized"] is False
    assert req["network_download_allowed"] is False
    assert all(value is False for value in req["claim_flags"].values())
    assert lgi.ANNEX_POSE_SCORE_SEED_SET_V1 == (20260101, 20260102, 20260103, 20260104, 20260105)


def test_valid_synthetic_package_passes_and_non_sealing_receipt():
    package = _valid_package()
    first = lgi.evaluate_geometry_intake_package(package)
    second = lgi.evaluate_geometry_intake_package(package)
    assert first["status"] == "ADMITTED_NON_SEALING_AUDIT_PASS"
    assert first["intake_gate_id"] == "stage265_w3_expansion_49_geometry_intake_v2"
    assert first["required_checks_evaluated"] == list(EXPECTED_CHECKS)
    assert [c["check_id"] for c in first["check_results"]] == list(EXPECTED_CHECKS)
    assert all(c["passed"] is True for c in first["check_results"])
    assert first["fail_closed_codes_triggered"] == []
    assert first["geometry_integrity_sha256"] == second["geometry_integrity_sha256"]
    assert len(first["geometry_integrity_sha256"]) == 64
    assert first["denominator_record"]["total_candidate_count"] == 3
    assert first["denominator_record"]["valid_candidate_count"] == 2
    assert first["denominator_record"]["invalid_candidate_count"] == 1
    assert first["denominator_record"]["total_pair_count"] == 3
    assert first["denominator_record"]["valid_pair_count"] == 1
    assert first["non_sealing_attestation"] == lgi.NON_SEALING_ATTESTATION
    assert first["reference_ligand_access_count"] == 0
    assert first["network_access_count"] == 0
    assert first["new_rmsd_computation_count"] == 0
    assert first["lock1_sealing_allowed"] is False
    assert first["vault_sealed"] is False
    assert first["locked_v1_exists"] is False
    assert first["real_execution_authorized"] is False
    assert all(value is False for value in first["claim_flags"].values())
    # W1 interface contract exact lists are accepted.
    assert list(first["w1_linkage_contract"]["required_checks"]) == list(EXPECTED_CHECKS)
    assert list(first["w1_linkage_contract"]["fail_closed_codes"]) == list(EXPECTED_CODES)


def test_all_21_checks_and_22_codes_triggerable_with_exact_ids():
    seen_checks = set()
    seen_codes = set()
    cases = _mutation_cases()
    assert len(cases) >= 22
    for case_index, (name, expected_check, expected_code, mutator, kwargs) in enumerate(cases):
        package = _valid_package()
        mutator(package)
        try:
            lgi.evaluate_geometry_intake_package(package, **kwargs)
        except lgi.IntakeGateFailure as exc:
            assert exc.check_id == expected_check, f"{name}: check {exc.check_id} != {expected_check}"
            assert exc.code == expected_code, f"{name}: code {exc.code} != {expected_code}"
            assert exc.code in lgi.FAIL_CLOSED_CODES_22
            assert exc.check_id in lgi.REQUIRED_CHECKS_21
            receipt = exc.to_receipt()
            assert receipt["status"] == "REJECTED_FAIL_CLOSED"
            assert receipt["fail_closed_codes"] == [expected_code]
            assert receipt["failed_check_ids"] == [expected_check]
            assert receipt["no_normal_output_emitted"] is True
            assert receipt["non_sealing_attestation"] == lgi.NON_SEALING_ATTESTATION
            assert receipt["reference_ligand_access_count"] == 0
            assert receipt["network_access_count"] == 0
            assert receipt["new_rmsd_computation_count"] == 0
            seen_checks.add(exc.check_id)
            seen_codes.add(exc.code)
        else:
            raise AssertionError(f"case {case_index} {name} did not fail closed")
    assert seen_checks == set(EXPECTED_CHECKS)
    assert seen_codes == set(EXPECTED_CODES)


def test_altloc_tie_fallback_rule_vs_intake_fail_closed():
    records = lgi.parse_receptor_pdb_records(_double_checked_low_occupancy_tie())
    fallback = lgi.resolve_altloc_fallback(records)
    assert len(fallback) == 1
    assert fallback[0]["altloc"] == "A"
    package = _valid_package()
    package["receptor_pdb_records"] = _double_checked_low_occupancy_tie()
    try:
        lgi.evaluate_geometry_intake_package(package)
    except lgi.IntakeGateFailure as exc:
        assert exc.check_id == "RCPT-06_altloc_highest_occupancy"
        assert exc.code == "INTAKE_ALTLOC_OCCUPANCY_TIE"
    else:
        raise AssertionError("exact altloc occupancy tie must fail closed at intake")


def test_geometry_integrity_hash_mismatch_and_expected_hash():
    package = _valid_package()
    receipt = lgi.evaluate_geometry_intake_package(package)
    assert receipt["geometry_integrity_sha256"] == receipt["representative_geometry_record"]["geometry_integrity_sha256"]
    package_match = _valid_package()
    package_match["expected_geometry_integrity_sha256"] = receipt["geometry_integrity_sha256"]
    assert lgi.evaluate_geometry_intake_package(package_match)["geometry_integrity_sha256"] == receipt["geometry_integrity_sha256"]
    package_bad = _valid_package()
    package_bad["expected_geometry_integrity_sha256"] = "0" * 64
    try:
        lgi.evaluate_geometry_intake_package(package_bad)
    except lgi.IntakeGateFailure as exc:
        assert exc.check_id == "RCPT-13_cluster_representative_integrity"
        assert exc.code == "INTAKE_CLUSTER_REPRESENTATIVE_INVALID"
    else:
        raise AssertionError("geometry integrity hash mismatch must fail closed")


def _candidate(candidate_id: str, valid: bool, x_offset: float) -> dict:
    return {
        "candidate_id": candidate_id,
        "valid": valid,
        "coordinates": [[x_offset, 0.0, 0.0], [x_offset + 1.0, 0.0, 0.0]],
        "ligand_atoms": [{"element": "C"}, {"element": "C"}],
    }


def _synthetic_run(target_id: str, seed: int, m: int, v: int, base_shift: float = 0.0) -> dict:
    candidates = []
    for index in range(m):
        valid = index < v
        candidates.append(_candidate(f"{target_id}_s{seed}_c{index:02d}", valid, base_shift + 2.0 * index))
    return {"target_id": target_id, "seed": seed, "candidates": candidates}


def test_part_b_seed_set_validation_and_variable_denominator_controls():
    seeds = lgi.ANNEX_POSE_SCORE_SEED_SET_V1
    runs = [
        _synthetic_run("target_a", seeds[0], 4, 3),
        _synthetic_run("target_a", seeds[1], 5, 4),
        _synthetic_run("target_a", seeds[2], 3, 2),
        _synthetic_run("target_a", seeds[3], 6, 6),
        _synthetic_run("target_a", seeds[4], 2, 0),
    ]
    result = lgi.evaluate_multitarget_geometry_controls(runs)
    assert result["status"] == "OFFLINE_GEOMETRY_CONTROL_ANALYSIS_ONLY_NO_EXECUTION"
    assert result["execution_performed"] is False
    assert result["operational_seed_set_validated"] is True
    assert result["operational_seed_set_id"] == "annex_pose_score_seed_set_v1"
    assert result["operational_seed_set"] == list(seeds)
    assert result["summary"]["target_count"] == 1
    assert result["summary"]["run_count"] == 5
    assert result["summary"]["total_candidate_rows"] == 20
    assert result["summary"]["total_valid_candidate_rows"] == 15
    assert result["summary"]["total_invalid_candidate_rows_retained"] == 5
    assert result["summary"]["total_pair_count"] == 35
    assert result["summary"]["total_valid_pair_count"] == 25
    assert result["summary"]["invalid_candidates_retained_in_ledger"] is True
    assert result["summary"]["pairs_are_mutually_independent"] is False
    assert result["summary"]["statistical_inference_performed"] is False
    assert result["invalid_candidates_retained_in_ledger"] is True
    expected_runs = {
        seeds[0]: (4, 3, 1, 6, 3, "BLOCKED_CANDIDATE_POOL_SHORTFALL", ["candidate_pool_shortfall"]),
        seeds[1]: (5, 4, 1, 10, 6, "BLOCKED_CANDIDATE_POOL_SHORTFALL", ["candidate_pool_shortfall"]),
        seeds[2]: (3, 2, 1, 3, 1, "BLOCKED_CANDIDATE_POOL_SHORTFALL", ["candidate_pool_shortfall"]),
        seeds[3]: (6, 6, 0, 15, 15, "OK", []),
        seeds[4]: (2, 0, 2, 1, 0, "BLOCKED_NO_VALID_CANDIDATES", ["no_valid_candidates"]),
    }
    for run in result["runs"]:
        m, v, invalid, pairs, valid_pairs, status, codes = expected_runs[run["seed"]]
        assert (run["total_candidate_count_m"], run["valid_candidate_count_v"], run["invalid_candidate_count"]) == (m, v, invalid)
        assert (run["total_pair_count"], run["valid_pair_count"]) == (pairs, valid_pairs)
        assert run["denominator_status"] == status
        assert run["denominator_fail_closed_codes"] == codes
        assert len(run["ledger_candidates"]) == m
        assert len(run["invalid_candidate_ids"]) == invalid
        assert run["invalid_candidates_retained_in_ledger"] is True
        assert run["pairwise_geometry_summary"]["pair_count"] == pairs
        assert run["pairwise_geometry_summary"]["valid_pair_count"] == valid_pairs
        assert len(run["pairwise_geometry"]) == pairs
        assert run["three_angstrom_hard_filter_prohibited"] is True
        assert run["pairwise_non_independence_warning"] is True
        assert run["cluster_partition_order_dependence_warning"] is True
        for pair in run["pairwise_geometry"]:
            assert math.isfinite(pair["centroid_distance_A"])
            assert math.isfinite(pair["shape_signature_delta_max_A"])
    # Known geometry: seed0 candidate0 centroid 0.5, candidate1 centroid 2.5 -> distance 2.0; same shape -> delta 0.
    first_run = next(run for run in result["runs"] if run["seed"] == seeds[0])
    first_pair = first_run["pairwise_geometry"][0]
    assert first_pair["candidate_id_a"] == f"target_a_s{seeds[0]}_c00"
    assert first_pair["candidate_id_b"] == f"target_a_s{seeds[0]}_c01"
    assert abs(first_pair["centroid_distance_A"] - 2.0) <= 1e-12
    assert abs(first_pair["shape_signature_delta_max_A"] - 0.0) <= 1e-12
    assert first_run["pairwise_non_independence_warning"] is True
    assert result["pairwise_non_independence_warning"] is True
    assert "non-independent" in result["pairwise_non_independence_note"]
    assert result["cluster_partition_order_dependence_warning"] is True
    assert result["continuous_metrics_order_invariant_primary"] is True
    assert result["cluster_partitions_auxiliary_only"] is True
    assert result["three_angstrom_hard_filter_prohibited"] is True
    assert result["three_angstrom_policy"]["selection_filter"] is False
    assert result["three_angstrom_policy"]["exclusion_filter"] is False
    assert result["three_angstrom_policy"]["threshold_or_gate"] is False
    assert result["gates"]["G4"] == "BLOCKED"
    assert result["gates"]["G6"] == "BLOCKED"
    assert result["gates"]["R4.1"] == "BLOCKED"
    assert result["gates"]["G_POSE_DIAG"] is False
    assert all(value is False for value in result["claim_flags"].values())
    assert result["authorized_independent_evaluation_units"] == 0
    assert result["reference_ligand_access_count"] == 0
    assert result["network_access_count"] == 0
    assert result["new_rmsd_computation_count"] == 0
    assert result["lock1_sealing_allowed"] is False
    assert result["vault_sealed"] is False
    assert result["locked_v1_exists"] is False
    assert result["real_execution_authorized"] is False
    assert result["control_protocol_offline_scope"]["control_ids"] == [
        "non_near_geometric_control",
        "invalid_candidate_gate_control",
        "rigid_placement_pocket_null_control",
    ]


def test_part_b_rejects_invalid_seed_sets_and_denominator_coercion():
    seeds = lgi.ANNEX_POSE_SCORE_SEED_SET_V1
    valid_runs = [_synthetic_run("target_b", seed, 4, 3) for seed in seeds]
    # Unknown/old seed.
    bad_seed_runs = copy.deepcopy(valid_runs)
    bad_seed_runs[0]["seed"] = 2026
    for label, runs in (
        ("unknown_seed", bad_seed_runs),
        ("synthetic_only_seed", [dict(_synthetic_run("target_b", 9001, 4, 3))] + copy.deepcopy(valid_runs[1:])),
        ("missing_fifth_seed", copy.deepcopy(valid_runs[:4])),
        ("duplicate_seed", copy.deepcopy(valid_runs[:4]) + [copy.deepcopy(valid_runs[0])]),
    ):
        try:
            lgi.evaluate_multitarget_geometry_controls(runs)
        except lgi.GeometryControlError as exc:
            assert exc.code == "INVALID_OPERATIONAL_SEED_SET", label
        else:
            raise AssertionError(f"{label} must fail closed on operational seed validation")
    # Declared denominator forcing 32/30/2 on observed m=4, v=3.
    coerced = copy.deepcopy(valid_runs)
    coerced[0]["declared_denominator"] = {
        "total_candidate_count": 32,
        "valid_candidate_count": 30,
        "invalid_candidate_count": 2,
        "total_pair_count": 496,
        "valid_pair_count": 435,
        "coercion_to_32_30_2_performed": False,
    }
    try:
        lgi.evaluate_multitarget_geometry_controls(coerced)
    except lgi.GeometryControlError as exc:
        assert exc.code == "INVALID_CANDIDATE_DENOMINATOR_COERCION"
    else:
        raise AssertionError("declared 32/30/2 coercion must fail closed")
    # Coercion flag true.
    flag_runs = copy.deepcopy(valid_runs)
    flag_runs[0]["coercion_to_32_30_2_performed"] = True
    try:
        lgi.evaluate_multitarget_geometry_controls(flag_runs)
    except lgi.GeometryControlError as exc:
        assert exc.code == "INVALID_CANDIDATE_DENOMINATOR_COERCION"
    else:
        raise AssertionError("coercion flag true must fail closed")
    # Declared matching denominator accepted.
    matched = copy.deepcopy(valid_runs)
    matched[0]["declared_denominator"] = {
        "total_candidate_count": 4,
        "valid_candidate_count": 3,
        "invalid_candidate_count": 1,
        "total_pair_count": 6,
        "valid_pair_count": 3,
        "coercion_to_32_30_2_performed": False,
    }
    result = lgi.evaluate_multitarget_geometry_controls(matched)
    assert result["summary"]["run_count"] == 5


def test_part_b_variable_denominator_formulas_for_all_combinations():
    expected = {
        (32, 32): (0, 496, 496, "OK", []),
        (32, 30): (2, 496, 435, "OK", []),
        (24, 21): (3, 276, 210, "OK", []),
        (16, 16): (0, 120, 120, "OK", []),
        (10, 4): (6, 45, 6, "BLOCKED_CANDIDATE_POOL_SHORTFALL", ["candidate_pool_shortfall"]),
        (8, 0): (8, 28, 0, "BLOCKED_NO_VALID_CANDIDATES", ["no_valid_candidates"]),
    }
    for (m, v), (invalid, total_pairs, valid_pairs, status, codes) in expected.items():
        rows = [{"candidate_id": f"c{i}", "valid": i < v} for i in range(m)]
        record = lgi.compute_variable_denominator(rows)
        assert record["total_candidate_count"] == m
        assert record["valid_candidate_count"] == v
        assert record["invalid_candidate_count"] == invalid
        assert record["total_pair_count"] == total_pairs
        assert record["valid_pair_count"] == valid_pairs
        assert record["ledger_rows_retained"] == m
        assert record["invalid_rows_retained"] == invalid
        assert record["status"] == status
        assert record["fail_closed_codes"] == codes
        assert record["forbid_coercing_observed_denominator_to_32_30_2"] is True
    try:
        lgi.compute_variable_denominator([{"candidate_id": f"x{i}", "valid": True} for i in range(33)])
    except lgi.GeometryControlError as exc:
        assert exc.code == "INVALID_CANDIDATE_DENOMINATOR_COERCION"
    else:
        raise AssertionError("m>32 must fail closed")


def test_no_local_absolute_paths_in_production_or_test_source():
    token = "/" + "home/" + "betelgeuze"
    module_source = Path(lgi.__file__).read_text(encoding="utf-8")
    test_source = Path(__file__).read_text(encoding="utf-8")
    assert token not in module_source
    assert token not in test_source
    assert "urllib" not in module_source
    assert "requests" not in module_source
    assert "socket" not in module_source
    assert "subprocess" not in module_source
    assert "numpy" not in module_source
    assert ("import " + "pytest") not in test_source


def test_contact_inclusive_le_4_0_and_no_strict_less_notation_in_module():
    module_source = Path(lgi.__file__).read_text(encoding="utf-8")
    assert "<= 4.0" in module_source
    assert "heavy-atom distance <= 4.0 A inclusive" in module_source
    assert "3.0" in module_source
    assert "three_angstrom_hard_filter_prohibited" in module_source


def _one_candidate_package() -> dict:
    package = _valid_package()
    package["ledger_rows"] = [{"candidate_id": "9SYN", "valid": True}]
    package["invalid_candidate_ids"] = []
    package["selected_candidate_ids"] = ["9SYN"]
    package["observed_candidate_ids"] = ["9SYN"]
    package["total_candidate_count"] = 1
    package["valid_candidate_count"] = 1
    package["invalid_candidate_count"] = 0
    package["total_pair_count"] = 0
    package["valid_pair_count"] = 0
    return package


def test_strict_int_denominator_rejects_bool_and_float_declarations():
    assert lgi._is_strict_int(0) is True
    assert lgi._is_strict_int(1) is True
    assert lgi._is_strict_int(32) is True
    assert lgi._is_strict_int(True) is False
    assert lgi._is_strict_int(False) is False
    assert lgi._is_strict_int(1.0) is False
    assert lgi._is_strict_int(32.0) is False
    assert lgi._is_strict_int("1") is False
    # Intake package: bool values numerically equal observed (m=1, v=1, invalid=0, pairs=0).
    bool_equivalent = {
        "total_candidate_count": True,
        "valid_candidate_count": True,
        "invalid_candidate_count": False,
        "total_pair_count": False,
        "valid_pair_count": False,
    }
    for field, bool_value in bool_equivalent.items():
        package = _one_candidate_package()
        package[field] = bool_value
        try:
            lgi.evaluate_geometry_intake_package(package)
        except lgi.IntakeGateFailure as exc:
            assert exc.check_id == "RCPT-21_variable_denominator_no_coercion", field
            assert exc.code == "INVALID_CANDIDATE_DENOMINATOR_COERCION", field
        else:
            raise AssertionError(f"bool denominator field {field}={bool_value!r} must be rejected")
    # Intake package: float 1.0 equals observed valid_pair_count=1 on m=3, v=2 package.
    package = _valid_package()
    package["valid_pair_count"] = 1.0
    try:
        lgi.evaluate_geometry_intake_package(package)
    except lgi.IntakeGateFailure as exc:
        assert exc.check_id == "RCPT-21_variable_denominator_no_coercion"
        assert exc.code == "INVALID_CANDIDATE_DENOMINATOR_COERCION"
    else:
        raise AssertionError("float denominator field valid_pair_count=1.0 must be rejected")
    # Direct denominator validation: 1.0 and 32.0 numeric equality cases fail closed.
    rows_32 = [{"candidate_id": f"id_{index}", "valid": True} for index in range(32)]
    ids_32 = [row["candidate_id"] for row in rows_32]
    declared_32 = {
        "total_candidate_count": 32,
        "valid_candidate_count": 32,
        "invalid_candidate_count": 0,
        "total_pair_count": 496,
        "valid_pair_count": 496,
        "coercion_to_32_30_2_performed": False,
    }
    assert lgi.validate_declared_denominator(ids_32, rows_32, declared_32)["total_pair_count"] == 496
    for field, value in (
        ("total_candidate_count", 32.0),
        ("valid_candidate_count", 32.0),
        ("total_candidate_count", 1.0),
        ("valid_pair_count", 1.0),
        ("total_candidate_count", True),
        ("valid_candidate_count", False),
    ):
        bad = dict(declared_32)
        bad[field] = value
        try:
            lgi.validate_declared_denominator(ids_32, rows_32, bad)
        except lgi.GeometryControlError as exc:
            assert exc.code == "INVALID_CANDIDATE_DENOMINATOR_COERCION", (field, value)
        else:
            raise AssertionError(f"declared {field}={value!r} must be rejected")
    # Part B geometry controls: bool and float declared denominators fail closed.
    seeds = lgi.ANNEX_POSE_SCORE_SEED_SET_V1
    bool_runs = [_synthetic_run("target_bool_denom", seed, 1, 1) for seed in seeds]
    bool_runs[0].update(
        {
            "total_candidate_count": True,
            "valid_candidate_count": True,
            "invalid_candidate_count": False,
            "total_pair_count": False,
            "valid_pair_count": False,
        }
    )
    try:
        lgi.evaluate_multitarget_geometry_controls(bool_runs)
    except lgi.GeometryControlError as exc:
        assert exc.code == "INVALID_CANDIDATE_DENOMINATOR_COERCION"
    else:
        raise AssertionError("Part B bool denominator fields must be rejected")
    float_runs = [_synthetic_run("target_float_denom", seed, 2, 2) for seed in seeds]
    float_runs[0]["declared_denominator"] = {
        "total_candidate_count": 2,
        "valid_candidate_count": 2,
        "invalid_candidate_count": 0,
        "total_pair_count": 1,
        "valid_pair_count": 1.0,
        "coercion_to_32_30_2_performed": False,
    }
    try:
        lgi.evaluate_multitarget_geometry_controls(float_runs)
    except lgi.GeometryControlError as exc:
        assert exc.code == "INVALID_CANDIDATE_DENOMINATOR_COERCION"
    else:
        raise AssertionError("Part B float denominator fields must be rejected")


def test_selected_candidate_ids_validation_intake_and_controls():
    # Intake accepts tuple as well as list for selected_candidate_ids.
    package = _valid_package()
    package["selected_candidate_ids"] = ("9SYN",)
    assert lgi.evaluate_geometry_intake_package(package)["status"] == "ADMITTED_NON_SEALING_AUDIT_PASS"
    intake_bad_mutations = [
        ("duplicate", lambda p: p.__setitem__("selected_candidate_ids", ["9SYN", "9SYN"])),
        ("unknown", lambda p: p.__setitem__("selected_candidate_ids", ["9UNKNOWN"])),
        ("invalid_candidate", lambda p: p.__setitem__("selected_candidate_ids", ["9SYI"])),
        ("string", lambda p: p.__setitem__("selected_candidate_ids", "9SYN")),
        ("dict", lambda p: p.__setitem__("selected_candidate_ids", {"9SYN": True})),
        ("bytes", lambda p: p.__setitem__("selected_candidate_ids", b"9SYN")),
        ("blank_entry", lambda p: p.__setitem__("selected_candidate_ids", [" "])),
        ("non_string_entry", lambda p: p.__setitem__("selected_candidate_ids", [123])),
    ]
    for label, mutator in intake_bad_mutations:
        bad = _valid_package()
        mutator(bad)
        try:
            lgi.evaluate_geometry_intake_package(bad)
        except lgi.IntakeGateFailure as exc:
            assert exc.check_id == "RCPT-14_invalid_candidate_ledger_retention", label
            assert exc.code == "INTAKE_INVALID_LEDGER_VIOLATION", label
        else:
            raise AssertionError(f"intake selected_candidate_ids {label} must fail closed")
    # Part B controls: validation of provided selected_candidate_ids.
    seeds = lgi.ANNEX_POSE_SCORE_SEED_SET_V1
    valid_runs = [_synthetic_run("target_sel", seed, 4, 3) for seed in seeds]
    valid_id_0 = f"target_sel_s{seeds[0]}_c00"
    valid_id_1 = f"target_sel_s{seeds[0]}_c01"
    invalid_id = f"target_sel_s{seeds[0]}_c03"
    valid_runs[0]["selected_candidate_ids"] = [valid_id_0, valid_id_1]
    result = lgi.evaluate_multitarget_geometry_controls(valid_runs)
    first = next(run for run in result["runs"] if run["seed"] == seeds[0])
    assert first["selected_candidate_ids_provided"] is True
    assert first["selected_candidate_ids_validated"] is True
    assert first["selected_candidate_ids"] == [valid_id_0, valid_id_1]
    # Tuple accepted when valid.
    tuple_runs = [_synthetic_run("target_sel_tuple", seed, 4, 3) for seed in seeds]
    tuple_id = f"target_sel_tuple_s{seeds[0]}_c00"
    tuple_runs[0]["selected_candidate_ids"] = (tuple_id,)
    tuple_result = lgi.evaluate_multitarget_geometry_controls(tuple_runs)
    assert tuple_result["runs"][0]["selected_candidate_ids"] == [tuple_id]
    control_bad = [
        ("duplicate", [valid_id_0, valid_id_0]),
        ("unknown", ["unknown_candidate_id"]),
        ("invalid_candidate", [invalid_id]),
        ("string", valid_id_0),
        ("dict", {valid_id_0: True}),
        ("bytes", b"bytes_id"),
        ("blank_entry", [" "]),
        ("non_string_entry", [123]),
        ("none", None),
    ]
    for label, bad_value in control_bad:
        bad_runs = [_synthetic_run("target_sel", seed, 4, 3) for seed in seeds]
        if label in ("unknown", "invalid_candidate"):
            bad_runs[0]["selected_candidate_ids"] = bad_value
        elif label == "duplicate":
            bad_runs[0]["selected_candidate_ids"] = [bad_value[0], bad_value[0]]
        else:
            bad_runs[0]["selected_candidate_ids"] = bad_value
        try:
            lgi.evaluate_multitarget_geometry_controls(bad_runs)
        except lgi.GeometryControlError as exc:
            assert exc.code == "INVALID_SELECTED_CANDIDATE_IDS", label
        else:
            raise AssertionError(f"Part B selected_candidate_ids {label} must fail closed")
    # Direct helper validation returns normalized list and fails closed for invalid input types.
    rows = [{"candidate_id": "v1", "valid": True}, {"candidate_id": "i1", "valid": False}]
    assert lgi.validate_selected_candidate_ids(("v1",), rows) == ["v1"]
    for bad_selected in (["v1", "v1"], ["i1"], ["missing"], "v1", {"v1": True}, b"v1", [""], [1]):
        try:
            lgi.validate_selected_candidate_ids(bad_selected, rows)
        except lgi.GeometryControlError as exc:
            assert exc.code == "INVALID_SELECTED_CANDIDATE_IDS"
        else:
            raise AssertionError(f"validate_selected_candidate_ids accepted {bad_selected!r}")


def _padded_hydrogen_intake_package(element_value: str) -> dict:
    package = _valid_package()
    # Place the ligand hydrogen exactly on top of the first receptor heavy atom.
    receptor_heavy_coords = [15.569, 21.601, -6.387]
    package["coordinates"][3] = list(receptor_heavy_coords)
    package["pdb_coordinates"][3] = list(receptor_heavy_coords)
    package["sdf_coordinates"][3] = list(receptor_heavy_coords)
    package["ligand_atoms"][3]["element"] = element_value
    return package


def test_pr664_codex_04_padded_hydrogen_excluded_in_intake():
    assert lgi._normalize_element(" H ") == "H"
    assert lgi._normalize_element("h ") == "H"
    assert lgi._normalize_element("\tH\n") == "H"
    control_package = _padded_hydrogen_intake_package("H")
    control = lgi.evaluate_geometry_intake_package(control_package)
    control_record = control["representative_geometry_record"]
    assert control_record["ligand_heavy_atom_count"] == 3
    assert control_record["ligand_hydrogen_excluded_count"] == 1
    assert control_record["lig_rec_min_distance_A"] > 1.0
    assert control_record["contact_pair_count_le_4_0"] == 0
    assert control_record["pair_count_le_4_0"] == 0
    assert control_record["contact_residue_count_le_4_0"] == 0
    for padded_element in (" H ", "h ", "\tH\n"):
        padded_package = _padded_hydrogen_intake_package(padded_element)
        padded = lgi.evaluate_geometry_intake_package(padded_package)
        padded_record = padded["representative_geometry_record"]
        assert padded_record["ligand_heavy_atom_count"] == 3
        assert padded_record["ligand_hydrogen_excluded_count"] == 1
        assert padded_record["lig_rec_min_distance_A"] == control_record["lig_rec_min_distance_A"]
        assert padded_record["lig_rec_min_distance_A"] != 0.0
        assert padded_record["lig_rec_min_distance_A"] > 1.0
        assert padded_record["contact_pair_count_le_4_0"] == control_record["contact_pair_count_le_4_0"] == 0
        assert padded_record["pair_count_le_4_0"] == control_record["pair_count_le_4_0"] == 0
        assert padded_record["contact_residue_count_le_4_0"] == control_record["contact_residue_count_le_4_0"] == 0
        assert padded_record == control_record
    # Direct descriptor call with raw padded elements also excludes padded H.
    receptor_heavy = [
        {"element": "N", "coordinates": (15.569, 21.601, -6.387), "residue_key": "A:SER42"},
        {"element": "C", "coordinates": (16.112, 20.257, -6.558), "residue_key": "A:CYS42"},
    ]
    coords = [
        (1.234, 0.5, -0.25),
        (2.25, 0.5, -0.25),
        (1.6, 1.3, 0.0),
        (15.569, 21.601, -6.387),
    ]
    ligand_h = [{"element": "C"}, {"element": "N"}, {"element": "O"}, {"element": "H"}]
    ligand_padded = [{"element": "C"}, {"element": "N"}, {"element": "O"}, {"element": " H "}]
    desc_h = lgi._validate_geometry_descriptor(coords, receptor_heavy, ligand_h)
    desc_padded = lgi._validate_geometry_descriptor(coords, receptor_heavy, ligand_padded)
    assert desc_padded == desc_h
    assert desc_padded["lig_rec_min_distance_A"] == desc_h["lig_rec_min_distance_A"] > 1.0
    assert desc_padded["contact_pair_count_le_4_0"] == desc_h["contact_pair_count_le_4_0"] == 0


def _part_b_candidate_with_padded_h(candidate_id: str, valid: bool, hydrogen_element: str, *, use_elements: bool = False) -> dict:
    coords = [
        [0.0, 0.0, 0.0],
        [2.0, 0.0, 0.0],
        [0.0, 2.0, 0.0],
        [0.0, 0.0, 0.0],  # hydrogen sits exactly on top of the first ligand heavy atom
    ]
    if use_elements:
        return {
            "candidate_id": candidate_id,
            "valid": valid,
            "coordinates": coords,
            "elements": ["C", "C", "N", hydrogen_element],
        }
    return {
        "candidate_id": candidate_id,
        "valid": valid,
        "coordinates": coords,
        "ligand_atoms": [
            {"element": "C"},
            {"element": "C"},
            {"element": "N"},
            {"element": hydrogen_element},
        ],
    }


def _part_b_runs_with_hydrogen_element(element_value: str, *, use_elements: bool = False) -> list:
    seeds = lgi.ANNEX_POSE_SCORE_SEED_SET_V1
    runs = []
    for seed in seeds:
        candidates = [
            _part_b_candidate_with_padded_h(
                f"target_h_s{seed}_c{index:02d}",
                index < 3,
                element_value,
                use_elements=use_elements,
            )
            for index in range(4)
        ]
        runs.append({"target_id": "target_h", "seed": seed, "candidates": candidates})
    return runs


def test_pr664_codex_04_padded_hydrogen_excluded_in_multitarget_controls():
    for use_elements in (False, True):
        control = lgi.evaluate_multitarget_geometry_controls(
            _part_b_runs_with_hydrogen_element("H", use_elements=use_elements)
        )
        first_run = control["runs"][0]
        assert len(first_run["ledger_candidates"]) == 4
        for ledger_candidate in first_run["ledger_candidates"]:
            assert ledger_candidate["heavy_atom_count"] == 3
            assert len(ledger_candidate["shape_signature"]) == 3
        assert first_run["pairwise_geometry_summary"]["pair_count"] == 6
        for padded_element in (" H ", "h ", "\tH\n"):
            padded = lgi.evaluate_multitarget_geometry_controls(
                _part_b_runs_with_hydrogen_element(padded_element, use_elements=use_elements)
            )
            assert padded == control
            for run in padded["runs"]:
                for ledger_candidate in run["ledger_candidates"]:
                    assert ledger_candidate["heavy_atom_count"] == 3
                    assert len(ledger_candidate["shape_signature"]) == 3
    # Direct heavy-atom coordinate extraction excludes padded hydrogen (no 0-distance centroid shift).
    direct = lgi._heavy_atom_coordinates(
        _part_b_candidate_with_padded_h("direct", True, " H ")
    )
    assert len(direct) == 3
    assert direct == [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 2.0, 0.0)]


def test_pr664_codex_12_representative_structure_identity_binding():
    # Exact Codex counterexample: supplied geometry is 9SYN but representative is 9SYO.
    package = _valid_package()
    package["cluster_member_pdb_ids"] = ["9SYN", "9SYO"]
    package["cluster_member_count"] = 2
    package["representative_pdb_id"] = "9SYO"
    assert package["pdb_id"] == "9SYN"
    try:
        lgi.evaluate_geometry_intake_package(package)
    except lgi.IntakeGateFailure as exc:
        assert exc.code == "INTAKE_CLUSTER_REPRESENTATIVE_INVALID"
        assert exc.check_id == "RCPT-13_cluster_representative_integrity"
        assert exc.message == "supplied structure pdb_id does not match declared representative_pdb_id"
    else:
        raise AssertionError("supplied pdb_id 9SYN must not satisfy representative_pdb_id 9SYO")
    # Matching representative succeeds.
    matching = _valid_package()
    matching["cluster_member_pdb_ids"] = ["9SYN", "9SYO"]
    matching["cluster_member_count"] = 2
    matching["representative_pdb_id"] = "9SYN"
    assert lgi.evaluate_geometry_intake_package(matching)["status"] == "ADMITTED_NON_SEALING_AUDIT_PASS"
    # Case-insensitive trimmed comparison is accepted for pdb_id vs representative.
    normalized = _valid_package()
    normalized["cluster_member_pdb_ids"] = ["9SYN", "9SYO"]
    normalized["cluster_member_count"] = 2
    normalized["representative_pdb_id"] = " 9syn "
    assert lgi.evaluate_geometry_intake_package(normalized)["status"] == "ADMITTED_NON_SEALING_AUDIT_PASS"
    # Non-string or blank representative_pdb_id fails closed under RCPT-13.
    for bad_representative in ("", "   ", ["9SYN"]):
        bad = _valid_package()
        bad["representative_pdb_id"] = bad_representative
        try:
            lgi.evaluate_geometry_intake_package(bad)
        except lgi.IntakeGateFailure as exc:
            assert exc.code == "INTAKE_CLUSTER_REPRESENTATIVE_INVALID"
            assert exc.check_id == "RCPT-13_cluster_representative_integrity"
        else:
            raise AssertionError(f"representative_pdb_id {bad_representative!r} must fail closed")
    none_package = _valid_package()
    none_package["representative_pdb_id"] = None
    try:
        lgi.evaluate_geometry_intake_package(none_package)
    except lgi.IntakeGateFailure as exc:
        assert exc.code in ("INTAKE_MISSING_REQUIRED_FIELD", "INTAKE_CLUSTER_REPRESENTATIVE_INVALID")
    else:
        raise AssertionError("representative_pdb_id None must fail closed")


def test_s292_astra_01_pdb_identifier_normalization_in_rcpt20_rcpt02_rcpt13():
    def assert_intake_failure(package: dict, expected_check: str, expected_code: str, label: str, **kwargs) -> None:
        try:
            lgi.evaluate_geometry_intake_package(package, **kwargs)
        except lgi.IntakeGateFailure as exc:
            assert exc.check_id == expected_check, f"{label}: check {exc.check_id}"
            assert exc.code == expected_code, f"{label}: code {exc.code}"
        else:
            raise AssertionError(f"{label} must fail closed")

    def make_9syn_package_with_distinct_candidate() -> dict:
        # Distinct candidate_id avoids relying on candidate_id collision for PDB normalization.
        package_9syn = _valid_package()
        package_9syn["pdb_id"] = "9syn"
        package_9syn["representative_pdb_id"] = "9syn"
        package_9syn["cluster_member_pdb_ids"] = ["9SYN", "9SYO"]
        package_9syn["cluster_member_count"] = 2
        package_9syn["candidate_id"] = "9SYC"
        package_9syn["ledger_rows"] = [
            {"candidate_id": "9SYC", "valid": True},
            {"candidate_id": "9SYX", "valid": True},
            {"candidate_id": "9SYI", "valid": False},
        ]
        package_9syn["selected_candidate_ids"] = ["9SYC"]
        package_9syn["observed_candidate_ids"] = ["9SYC", "9SYX", "9SYI"]
        return package_9syn

    # RCPT-20: exposed PDB ID is normalized against "9SYN" package.
    package = _valid_package()
    package["path_b_exposed_cluster_ids"] = [" 9syn "]
    assert_intake_failure(
        package,
        "RCPT-20_path_b_exposure_exclusion",
        "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED",
        "exposed padded lowercase vs 9SYN package",
    )
    # RCPT-20: exposed PDB ID is normalized against "9syn" package.
    package_9syn = make_9syn_package_with_distinct_candidate()
    package_9syn["path_b_exposed_cluster_ids"] = [" 9SYN "]
    assert_intake_failure(
        package_9syn,
        "RCPT-20_path_b_exposure_exclusion",
        "INTAKE_PATH_B_EXPOSED_CLUSTER_PROHIBITED",
        "exposed padded uppercase vs 9syn package",
    )
    # RCPT-02: existing ledger PDB duplicate is normalized against valid 9SYN package.
    for existing_id in ("9syn", " 9syn "):
        package = _valid_package()
        assert_intake_failure(
            package,
            "RCPT-02_unique_ids",
            "INTAKE_DUPLICATE_ID",
            f"existing ledger {existing_id!r} vs 9SYN package",
            existing_ledger_ids=[existing_id],
    )
    # RCPT-02: existing ledger PDB duplicate is normalized against 9syn package.
    package_9syn_dup = make_9syn_package_with_distinct_candidate()
    assert_intake_failure(
        package_9syn_dup,
        "RCPT-02_unique_ids",
        "INTAKE_DUPLICATE_ID",
        "existing ledger 9SYN vs 9syn package",
        existing_ledger_ids=["9SYN"],
    )
    # RCPT-13: duplicate PDB member identifiers after normalized comparison are rejected.
    package_dup_members = _valid_package()
    package_dup_members["cluster_member_pdb_ids"] = ["9SYN", " 9syn "]
    package_dup_members["cluster_member_count"] = 2
    assert_intake_failure(
        package_dup_members,
        "RCPT-13_cluster_representative_integrity",
        "INTAKE_CLUSTER_REPRESENTATIVE_INVALID",
        "normalized duplicate cluster members",
    )
    # General cluster ID semantics stay case-sensitive: ClusterA != clustera.
    general_package = _valid_package()
    general_package["cluster_id"] = "ClusterA"
    receipt = lgi.evaluate_geometry_intake_package(general_package, existing_ledger_ids=["clustera"])
    assert receipt["status"] == "ADMITTED_NON_SEALING_AUDIT_PASS"


def test_pr664_codex_15_geometry_digest_binds_coordinates_and_elements():
    base_package = _valid_package()
    base_receipt = lgi.evaluate_geometry_intake_package(base_package)
    base_record = base_receipt["representative_geometry_record"]
    base_digest = base_record["geometry_integrity_sha256"]
    base_coord_digest = base_record["validated_geometry_coordinates_sha256"]
    assert len(base_digest) == 64
    assert len(base_coord_digest) == 64

    def assert_stale_expected_fails(package: dict, stale_hash: str, label: str) -> None:
        package["expected_geometry_integrity_sha256"] = stale_hash
        try:
            lgi.evaluate_geometry_intake_package(package)
        except lgi.IntakeGateFailure as exc:
            assert exc.check_id == "RCPT-13_cluster_representative_integrity", label
            assert exc.code == "INTAKE_CLUSTER_REPRESENTATIVE_INVALID", label
        else:
            raise AssertionError(f"stale geometry digest must fail closed: {label}")

    # Original expected digest is admitted.
    expected_match = copy.deepcopy(base_package)
    expected_match["expected_geometry_integrity_sha256"] = base_digest
    assert lgi.evaluate_geometry_intake_package(expected_match)["geometry_integrity_sha256"] == base_digest

    # Exact Codex counterexample: first ligand atom x += 0.2 in all coordinate representations.
    moved = copy.deepcopy(base_package)
    for key in ("coordinates", "pdb_coordinates", "sdf_coordinates"):
        moved[key][0][0] += 0.2
    moved_record = lgi.evaluate_geometry_intake_package(moved)["representative_geometry_record"]
    assert moved_record["geometry_integrity_sha256"] != base_digest
    assert moved_record["validated_geometry_coordinates_sha256"] != base_coord_digest
    assert_stale_expected_fails(copy.deepcopy(moved), base_digest, "ligand coordinate x+0.2 stale digest")

    # Negative zero normalizes to positive zero in the canonical geometry digest.
    neg_zero = copy.deepcopy(base_package)
    for key in ("coordinates", "pdb_coordinates", "sdf_coordinates"):
        neg_zero[key][2][2] = -0.0
    neg_zero_record = lgi.evaluate_geometry_intake_package(neg_zero)["representative_geometry_record"]
    assert neg_zero_record["geometry_integrity_sha256"] == base_digest
    assert neg_zero_record["validated_geometry_coordinates_sha256"] == base_coord_digest

    # Perturb a receptor heavy atom coordinate by 0.2 A while min distance/contact metrics stay identical.
    far_package = copy.deepcopy(base_package)
    far_package["receptor_pdb_records"].append(
        _atom_line(5, "O", " ", "HOH", "B", 1, 100.0, 100.0, 100.0, 1.00, "O")
    )
    far_package["receptor_atoms"].append(
        {"element": "O", "coordinates": [100.0, 100.0, 100.0], "residue_key": "B:HOH1"}
    )
    far_receipt = lgi.evaluate_geometry_intake_package(far_package)
    far_record = far_receipt["representative_geometry_record"]
    assert far_record["lig_rec_min_distance_A"] == base_record["lig_rec_min_distance_A"]
    assert far_record["contact_pair_count_le_4_0"] == base_record["contact_pair_count_le_4_0"] == 0
    moved_far = copy.deepcopy(far_package)
    moved_far["receptor_pdb_records"][-1] = _atom_line(
        5, "O", " ", "HOH", "B", 1, 100.2, 100.0, 100.0, 1.00, "O"
    )
    moved_far["receptor_atoms"][-1]["coordinates"] = [100.2, 100.0, 100.0]
    moved_far_record = lgi.evaluate_geometry_intake_package(moved_far)["representative_geometry_record"]
    assert moved_far_record["lig_rec_min_distance_A"] == far_record["lig_rec_min_distance_A"]
    assert moved_far_record["contact_pair_count_le_4_0"] == far_record["contact_pair_count_le_4_0"] == 0
    assert moved_far_record["geometry_integrity_sha256"] != far_record["geometry_integrity_sha256"]
    assert (
        moved_far_record["validated_geometry_coordinates_sha256"]
        != far_record["validated_geometry_coordinates_sha256"]
    )
    assert_stale_expected_fails(
        copy.deepcopy(moved_far),
        far_record["geometry_integrity_sha256"],
        "receptor coordinate x+0.2 stale digest",
    )

    # Changing a ligand element (C -> N) with same coordinates/heavy count changes both digests.
    ligand_element = copy.deepcopy(base_package)
    ligand_element["ligand_atoms"][0]["element"] = "N"
    ligand_element["ligand_element_order"][0] = "N"
    ligand_element_record = lgi.evaluate_geometry_intake_package(ligand_element)["representative_geometry_record"]
    assert ligand_element_record["ligand_heavy_atom_count"] == base_record["ligand_heavy_atom_count"]
    assert ligand_element_record["geometry_integrity_sha256"] != base_digest
    assert ligand_element_record["validated_geometry_coordinates_sha256"] != base_coord_digest
    assert_stale_expected_fails(
        copy.deepcopy(ligand_element), base_digest, "ligand element C->N stale digest"
    )

    # Changing a receptor element (N -> C) with same coordinates/heavy count changes both digests.
    receptor_element = copy.deepcopy(base_package)
    receptor_element["receptor_pdb_records"][0] = _atom_line(
        1, "N", " ", "SER", "A", 42, 15.569, 21.601, -6.387, 0.70, "C"
    )
    receptor_element_record = lgi.evaluate_geometry_intake_package(receptor_element)["representative_geometry_record"]
    assert receptor_element_record["receptor_heavy_atom_count"] == base_record["receptor_heavy_atom_count"]
    assert receptor_element_record["geometry_integrity_sha256"] != base_digest
    assert receptor_element_record["validated_geometry_coordinates_sha256"] != base_coord_digest
    assert_stale_expected_fails(
        copy.deepcopy(receptor_element), base_digest, "receptor element N->C stale digest"
    )
