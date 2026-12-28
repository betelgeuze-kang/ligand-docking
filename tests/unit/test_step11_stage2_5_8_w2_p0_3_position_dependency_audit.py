from __future__ import annotations

import copy
import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks/docking_search_v2"))

import step11_stage2_5_8_w2_p0_3_position_dependency_audit as audit  # noqa: E402


@pytest.fixture(scope="module")
def protocol() -> dict:
    return audit.load_protocol()


@pytest.fixture(scope="module")
def controls() -> dict:
    return audit.load_controls()


@pytest.fixture(scope="module")
def analysis(protocol: dict, controls: dict) -> dict:
    return audit.analyze_controls(controls, protocol)


@pytest.fixture(scope="module")
def dependency_evidence() -> dict:
    return audit.load_json(audit.OUT_DEPENDENCY_JSON)


@pytest.fixture(scope="module")
def policy_evidence() -> dict:
    return audit.load_json(audit.OUT_POLICY_JSON)


def test_module_imports_with_torch_disabled() -> None:
    code = (
        "import sys; sys.modules['torch'] = None; "
        "sys.path.insert(0, 'benchmarks/docking_search_v2'); "
        "import step11_stage2_5_8_w2_p0_3_position_dependency_audit as audit; "
        "assert audit.TASK_ID == 'P0-3'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_protocol_hashes_and_post_hoc_declaration(protocol: dict) -> None:
    for name, expected in audit.PROTOCOL_SHA256.items():
        assert audit.sha256_file(audit.EVIDENCE_DIR / name) == expected
    assert protocol["status"] == "FROZEN_BEFORE_DERIVED_ANALYSIS"
    assert protocol["scope_statement"]["post_hoc"] is True
    assert protocol["scope_statement"]["no_threshold_tuning"] is True
    assert protocol["scope_statement"]["no_site_or_combination_reselection"] is True
    assert protocol["scope_statement"]["no_official_rule_replacement"] is True
    fixed = protocol["fixed_denominators"]
    assert fixed["m56"]["pair_records"] == 8
    assert fixed["m56"]["selected_for_primary_true"] == 88
    assert fixed["m56"]["selected_for_primary_false"] == 0
    assert fixed["m55"]["pair_records"] == 17
    assert fixed["m55"]["position_rows"] == 134
    assert fixed["m55"]["selected_for_primary_true"] == 104
    assert fixed["m55"]["selected_for_primary_false"] == 30
    assert fixed["m55"]["unique_pdb_pairs"] == 13
    combined = fixed["combined_controls"]
    assert combined["pair_records"] == 25
    assert combined["selected_position_rows"] == 192
    assert combined["expected_positive_pairs"] == 13
    assert combined["expected_nonpositive_pairs"] == 12
    assert combined["expected_nonpositive_split"]["expected_unknown_abstention"] == 5
    assert combined["expected_nonpositive_split"]["expected_definite_negative"] == 7
    assert set(protocol["control_policy_comparison"]["policies"]) == set(
        audit.POLICY_DEFINITIONS
    )
    assert protocol["control_policy_comparison"]["evaluation_denominators"]
    assert protocol["abstention_audit_definitions"]["abstention_trigger"]
    assert protocol["stop_failure_and_abstention_conditions"]["stop_closed"]


def test_frozen_results_and_88_position_ledger_are_preserved(
    analysis: dict, dependency_evidence: dict
) -> None:
    assert len(analysis["all_facts"]) == 25
    assert len(analysis["pairs_by_id"]) == 25
    assert sorted(len(rows) for rows in analysis["selected_rows_by_pair"].values()) == sorted(
        [2, 16, 50, 1, 1, 9, 8, 1]
        + [2, 2, 8, 4, 4, 8, 12, 6, 8, 4, 1, 1, 8, 32, 2, 1, 1]
    )
    preserved = dependency_evidence["frozen_results_preserved"]
    for panel, expected in {
        "m56": (8, 88, 6, 4, 4),
        "m55": (17, 104, 15, 13, 13),
    }.items():
        row = preserved[panel]
        assert row["pair_records"] == expected[0]
        assert row["selected_position_rows"] == expected[1]
        assert row["gate_pass_n"] == expected[2]
        assert row["label_success_n"] == expected[3]
        assert row["joint_success_n"] == expected[4]
    combined = preserved["combined"]
    assert (
        combined["pair_records"],
        combined["selected_position_rows"],
        combined["gate_pass_n"],
        combined["label_success_n"],
        combined["joint_success_n"],
    ) == (25, 192, 21, 17, 17)
    assert dependency_evidence["status"] == "POST_HOC_FROZEN_INPUT_AUDIT_COMPLETE"
    assert all(dependency_evidence["integrity_checks"].values())


def test_position_summary_has_weak_column_and_a03_18_cases(
    dependency_evidence: dict,
) -> None:
    position_summary = dependency_evidence["position_summary"]["m56"]
    assert position_summary["call_counts"]["WEAK_DOMAIN_NO_POCKET_SUPPORT"] == 18
    assert position_summary["call_counts"]["DOMAIN_ALIGNED_NO_POCKET_OVERLAP"] == 21
    assert position_summary["call_counts"]["PARTIAL_DOMAIN_POCKET_OVERLAP"] == 14
    assert position_summary["call_counts"]["INDETERMINATE_WEAK_DOMAIN_POCKET"] == 8
    assert position_summary["call_counts"]["NO_DOMAIN_HIT"] == 1
    assert position_summary["call_counts"]["SUPPORTED_DOMAIN_POCKET_OVERLAP"] == 26
    assert sum(position_summary["call_counts"].values()) == 88
    with audit.OUT_POSITION_TSV.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    a03 = [row for row in rows if row["pair_id"] == "M56_A03"]
    assert len(a03) == 50
    assert sum(row["position_primary_call"] == "WEAK_DOMAIN_NO_POCKET_SUPPORT" for row in a03) == 18
    assert sum(row["position_primary_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP" for row in a03) == 12
    assert sum(row["position_primary_call"] == "DOMAIN_ALIGNED_NO_POCKET_OVERLAP" for row in a03) == 20
    assert len(rows) == 192
    assert sum(row["selected_for_primary"] == "True" for row in rows) == 192


def test_focus_pair_raw_alignment_anchors_and_dependency_metrics(
    dependency_evidence: dict,
) -> None:
    focus = dependency_evidence["focus_pair_dependency_audit"]
    p01 = focus["M56_P01"]
    p02 = focus["M56_P02"]
    for pair_id, pair in (("M56_P01", p01), ("M56_P02", p02)):
        anchor = pair["raw_alignment_anchor"]
        assert anchor["pair_id"] == pair_id
        assert anchor["all_sha256_verified"] is True
        assert anchor["observed_sha256"] == anchor["expected_sha256"]
        assert pair["position_selection_audit"]["all_rows_selected_for_primary"] is True
        assert pair["position_selection_audit"]["site_or_combination_reselection_observed"] is False
    p01_anchor = p01["raw_alignment_anchor"]
    assert p01_anchor["original"] == {
        "query_id": "30QJ_A",
        "target_id": "30QL_A",
        "fident": 0.993,
        "alnlen": 327,
        "qstart": 1,
        "qend": 325,
        "tstart": 1,
        "tend": 327,
        "evalue": 1.007e-248,
        "bits": 673.0,
    }
    assert p01_anchor["extended"]["aligned_columns"] == 327
    assert p01_anchor["extended"]["gap_columns"] == 2
    assert p01_anchor["extended"]["identical_columns"] == 325
    assert p01_anchor["extended"]["mismatch_columns"] == 0
    p02_anchor = p02["raw_alignment_anchor"]
    assert p02_anchor["original"]["fident"] == 1.0
    assert p02_anchor["original"]["alnlen"] == 164
    assert p02_anchor["original"]["qstart"] == 2
    assert p02_anchor["original"]["qend"] == 165
    assert p02_anchor["original"]["tstart"] == 1
    assert p02_anchor["original"]["tend"] == 164
    assert p02_anchor["extended"]["aligned_columns"] == 164
    assert p02_anchor["extended"]["gap_columns"] == 0
    assert p02_anchor["extended"]["identical_columns"] == 164
    assert p02_anchor["extended"]["mismatch_columns"] == 0

    p01_metrics = p01["dependency_metrics"]
    assert p01_metrics["naive_cartesian_combinations"] == 9
    assert p01_metrics["non_reused_one_to_one_site_pair_upper_bound"] == 3
    assert p01_metrics["pair_level_independent_upper_bound"] == 1
    assert p01_metrics["n_supported_cells"] == 6
    assert p01_metrics["n_unsupported_cells"] == 3
    assert p01_metrics["selected_supported_fraction"] == pytest.approx(6 / 9)
    assert p01_metrics["row_and_column_marginals"]["query_sites"][0]["supported_fraction"] == pytest.approx(
        2 / 3
    )
    assert p01_metrics["row_and_column_marginals"]["reference_sites"][2]["supported_fraction"] == 0.0
    assert p01_metrics["leave_one_query_site_flip_count"] == 0
    assert p01_metrics["leave_one_reference_site_flip_count"] == 1
    assert p01_metrics["leave_one_cell_out"]["flip_count"] == 0
    assert p01_metrics["leave_one_cell_out"]["min_remaining_supported_fraction"] == pytest.approx(
        5 / 8
    )
    assert p01_metrics["leave_one_cell_out"]["max_remaining_supported_fraction"] == pytest.approx(
        6 / 8
    )
    assert p01_metrics["cell_removal_counts"]["cells_to_delete_for_uniform_any_call"] == 3
    assert p01_metrics["cell_removal_counts"]["cells_to_delete_for_uniform_supported"] == 3

    p02_metrics = p02["dependency_metrics"]
    assert p02_metrics["naive_cartesian_combinations"] == 8
    assert p02_metrics["non_reused_one_to_one_site_pair_upper_bound"] == 2
    assert p02_metrics["pair_level_independent_upper_bound"] == 1
    assert p02_metrics["n_supported_cells"] == 3
    assert p02_metrics["selected_supported_fraction"] == pytest.approx(3 / 8)
    assert p02_metrics["support_axis_concentration"]["query_site_share"] == pytest.approx(1 / 3)
    assert p02_metrics["support_axis_concentration"]["reference_site_share"] == pytest.approx(1.0)
    assert p02_metrics["leave_one_query_site_flip_count"] == 0
    assert p02_metrics["leave_one_reference_site_flip_count"] == 1
    assert p02_metrics["leave_one_cell_out"]["min_remaining_supported_fraction"] == pytest.approx(
        2 / 7
    )
    assert p02_metrics["leave_one_cell_out"]["max_remaining_supported_fraction"] == pytest.approx(
        3 / 7
    )
    assert p02_metrics["cell_removal_counts"]["cells_to_delete_for_uniform_any_call"] == 3
    assert p02_metrics["cell_removal_counts"]["cells_to_delete_for_uniform_supported"] == 5

    for pair in (p01, p02):
        assert pair["site_combination_matrix"]
        assert all(row["selected_for_primary"] is True for row in pair["site_combination_matrix"])
        supported = [
            row for row in pair["site_combination_matrix"] if row["call_class"] == "supported"
        ]
        uncertain = [
            row for row in pair["site_combination_matrix"] if row["call_class"] == "weak_or_indeterminate"
        ]
        assert supported and uncertain
        assert all(
            row["is_supported"] is True
            and row["is_uncertain"] is False
            and row["domain_structurally_supported"] is True
            for row in supported
        )
        assert all(
            row["is_supported"] is False
            and row["is_uncertain"] is True
            and row["domain_structurally_supported"] is False
            for row in uncertain
        )
        assert pair["gate_and_abstention_mechanism"]["abstention"][
            "observed_primary_label_is_abstention"
        ] is True


def test_policy_comparison_is_post_hoc_and_handles_zero_denominators(
    policy_evidence: dict,
) -> None:
    assert policy_evidence["scope_statement"]["post_hoc"] is True
    assert policy_evidence["scope_statement"]["alternative_policies_R2_R5_are_proposals_only"] is True
    assert policy_evidence["scope_statement"]["no_official_rule_replacement"] is True
    assert policy_evidence["scope_statement"]["no_threshold_tuning"] is True
    assert set(policy_evidence["policies"]) == set(audit.POLICY_DEFINITIONS)
    by_scope_policy = {
        (row["scope"], row["policy"]): row for row in policy_evidence["comparisons"]
    }
    expected_combined = {
        "R0_frozen_gate_pass": (12, 1, 9, 3),
        "R1_frozen_label_supported": (8, 5, 1, 11),
        "R2_unanimous_selected_supported": (8, 5, 1, 11),
        "R3_any_selected_supported": (12, 1, 4, 8),
        "R4_strict_majority_selected_supported": (9, 4, 1, 11),
        "R5_frozen_gate_and_label_supported": (8, 5, 0, 12),
    }
    for policy, counts in expected_combined.items():
        row = by_scope_policy[("combined_all", policy)]
        assert (row["tp"], row["fn"], row["fp"], row["tn"]) == counts
        assert row["denominator_zero"] == []
        assert row["sensitivity"] == pytest.approx(counts[0] / (counts[0] + counts[1]))
        assert row["false_positive_rate"] == pytest.approx(counts[2] / (counts[2] + counts[3]))
    positive_only = by_scope_policy[("combined_expected_positive", "R0_frozen_gate_pass")]
    assert positive_only["sensitivity"] == pytest.approx(12 / 13)
    assert positive_only["false_positive_rate"] is None
    assert "false_positive_rate" in positive_only["denominator_zero"]
    nonpositive_only = by_scope_policy[("combined_expected_nonpositive", "R0_frozen_gate_pass")]
    assert nonpositive_only["sensitivity"] is None
    assert "sensitivity" in nonpositive_only["denominator_zero"]
    unknown_only = by_scope_policy[("combined_expected_unknown", "R0_frozen_gate_pass")]
    assert unknown_only["false_positive_rate"] == pytest.approx(4 / 5)
    assert unknown_only["fp_on_expected_unknown"] == 4
    definite_negative_only = by_scope_policy[
        ("combined_expected_definite_negative", "R0_frozen_gate_pass")
    ]
    assert definite_negative_only["false_positive_rate"] == pytest.approx(5 / 7)
    assert definite_negative_only["fp_on_expected_definite_negative"] == 5


def test_abstention_audit_preserves_unknown_and_denominators(
    dependency_evidence: dict,
) -> None:
    combined = dependency_evidence["abstention_audit"]["combined"]
    assert combined["pair_count"] == 25
    assert combined["expected_positive_n"] == 13
    assert combined["expected_nonpositive_n"] == 12
    assert combined["expected_unknown_n"] == 5
    assert combined["expected_definite_negative_n"] == 7
    assert combined["expected_abstention_n"] == 5
    assert combined["observed_abstention_n"] == 9
    assert combined["expected_abstention_preserved_n"] == 4
    assert combined["expected_abstention_preserved_pair_ids"] == [
        "M56_A01",
        "M56_A03",
        "M55_A01",
        "M55_A02",
    ]
    assert combined["expected_abstention_missed_pair_ids"] == ["M56_A02"]
    assert combined["unexpected_abstention_pair_ids"] == [
        "M56_P01",
        "M56_P02",
        "M55_M05",
        "M55_M06",
        "M55_N03",
    ]
    assert combined["heterogeneous_selected_calls_n"] == 9
    assert combined["gate_pass_while_label_abstains_n"] == 8
    assert combined["selected_position_rows"] == 192
    assert combined["selected_supported_positions"] == 72
    assert combined["selected_uncertain_positions"] == 40
    assert combined["selected_definite_negative_positions"] == 80
    m56 = dependency_evidence["abstention_audit"]["m56"]
    assert m56["observed_abstention_n"] == 4
    assert m56["expected_abstention_missed_pair_ids"] == ["M56_A02"]
    assert m56["gate_pass_while_label_abstains_pair_ids"] == [
        "M56_A01",
        "M56_A03",
        "M56_P01",
        "M56_P02",
    ]
    m55 = dependency_evidence["abstention_audit"]["m55"]
    assert m55["observed_abstention_n"] == 5
    assert m55["observed_abstention_pair_ids"] == [
        "M55_A01",
        "M55_A02",
        "M55_M05",
        "M55_M06",
        "M55_N03",
    ]


def test_clopper_pearson_zero_failure_bounds_and_proposals(protocol: dict) -> None:
    assert audit.zero_failure_sensitivity_lower_bound(0) == 0.0
    assert audit.zero_failure_fp_upper_bound(0) == 1.0
    assert audit.zero_failure_sensitivity_lower_bound(29, two_sided=False) == pytest.approx(
        0.05 ** (1 / 29)
    )
    assert audit.zero_failure_sensitivity_lower_bound(36, two_sided=True) == pytest.approx(
        0.025 ** (1 / 36)
    )
    assert audit.zero_failure_fp_upper_bound(29, two_sided=False) == pytest.approx(
        1 - 0.05 ** (1 / 29)
    )
    assert audit.zero_failure_fp_upper_bound(36, two_sided=True) == pytest.approx(
        1 - 0.025 ** (1 / 36)
    )
    assert audit.min_n_zero_failure_sensitivity(0.90, two_sided=False) == 29
    assert audit.min_n_zero_failure_sensitivity(0.95, two_sided=False) == 59
    assert audit.min_n_zero_failure_sensitivity(0.90, two_sided=True) == 36
    assert audit.min_n_zero_failure_sensitivity(0.95, two_sided=True) == 72
    assert audit.min_n_zero_failure_fp(0.10, two_sided=False) == 29
    assert audit.min_n_zero_failure_fp(0.05, two_sided=False) == 59
    assert audit.min_n_zero_failure_fp(0.10, two_sided=True) == 36
    assert audit.min_n_zero_failure_fp(0.05, two_sided=True) == 72
    for n in (29, 36, 59, 72):
        assert 0.0 < audit.zero_failure_sensitivity_lower_bound(n) <= 1.0
        assert 0.0 <= audit.zero_failure_fp_upper_bound(n) < 1.0
        assert math.isfinite(audit.zero_failure_sensitivity_lower_bound(n))
        assert math.isfinite(audit.zero_failure_fp_upper_bound(n))
    validated = audit.validate_zero_failure_proposals(protocol)
    assert validated["recomputed_matches_protocol"] is True
    assert validated["official_criterion"] is False
    assert validated["adopted"] is False
    assert validated["status"] == "proposal_only_not_adopted_official_standard"
    assert protocol["independent_validation_sample_conditions_proposed"][
        "status"
    ] == "proposal_only_not_adopted_official_standard"


def test_all_tamper_counterexamples_are_rejected(
    protocol: dict, controls: dict, dependency_evidence: dict
) -> None:
    results = audit.run_tamper_counterexamples(controls, protocol)
    expected_names = [
        "delete_selected_position_row",
        "duplicate_position_row",
        "unclassified_position_call",
        "tamper_observed_pair_label",
        "flip_frozen_gate_pass",
        "tamper_protocol_denominator",
        "nonnumeric_threshold_field",
    ]
    assert [item["name"] for item in results] == expected_names
    assert all(item["rejected"] is True for item in results)
    assert all(item["error_type"] == "AuditError" for item in results)
    errors = {item["name"]: item["error"] for item in results}
    assert "position row count" in errors["delete_selected_position_row"]
    assert "duplicate pair_position_id" in errors["duplicate_position_row"]
    assert "unclassified position call" in errors["unclassified_position_call"]
    assert "selected true count mismatch" in errors["tamper_protocol_denominator"]
    assert [item["name"] for item in dependency_evidence["tamper_counterexamples"]] == expected_names
    assert all(item["rejected"] for item in dependency_evidence["tamper_counterexamples"])


def test_missing_and_duplicate_pair_rows_are_rejected(
    protocol: dict, controls: dict
) -> None:
    missing = copy.deepcopy(controls)
    missing["m56"]["pairs"] = missing["m56"]["pairs"][:-1]
    with pytest.raises(audit.AuditError, match="position references unknown pair"):
        audit.analyze_controls(missing, protocol)
    duplicate = copy.deepcopy(controls)
    duplicate["m56"]["pairs"].append(copy.deepcopy(duplicate["m56"]["pairs"][0]))
    with pytest.raises(audit.AuditError, match="duplicate pair_id"):
        audit.analyze_controls(duplicate, protocol)
    tampered_protocol = copy.deepcopy(protocol)
    tampered_protocol["fixed_denominators"]["m56"]["position_rows"] += 1
    with pytest.raises(audit.AuditError, match="position row count"):
        audit.analyze_controls(controls, tampered_protocol)


def test_deterministic_rebuild_matches_committed_bytes_without_cache(
    protocol: dict, controls: dict, dependency_evidence: dict
) -> None:
    anchors = {
        pair_id: dependency_evidence["focus_pair_dependency_audit"][pair_id][
            "raw_alignment_anchor"
        ]
        for pair_id in audit.FOCUS_PAIR_IDS
    }
    rebuilt = audit.build_artifacts(
        protocol,
        controls,
        anchor_records=anchors,
        alignment_dir=Path("/nonexistent/path/for/ci_rebuild"),
    )
    for filename in (
        audit.OUT_DEPENDENCY_JSON.name,
        audit.OUT_POLICY_JSON.name,
        audit.OUT_PAIR_TSV.name,
        audit.OUT_POSITION_TSV.name,
        audit.OUT_REPORT_MD.name,
        audit.OUT_MANIFEST_JSON.name,
    ):
        assert rebuilt[filename] == (audit.EVIDENCE_DIR / filename).read_bytes(), filename
    manifest = json.loads(rebuilt[audit.OUT_MANIFEST_JSON.name])
    assert manifest["file_count"] == 7
    assert {entry["path"] for entry in manifest["files"]} == set(audit.MANIFEST_MEMBER_NAMES)
    assert audit.OUT_DEPENDENCY_JSON.stat().st_size < 2 * 1024 * 1024
    assert audit.OUT_POLICY_JSON.stat().st_size < 2 * 1024 * 1024
    for name in (
        "p0_3_preanalysis_protocol.json",
        "p0_3_preanalysis_protocol.md",
        "p0_3_dependency_audit.json",
        "p0_3_control_policy_comparison.json",
        "p0_3_pair_summary.tsv",
        "p0_3_position_metrics.tsv",
        "p0_3_REPORT.ko.md",
        "p0_3_sha256_manifest.json",
    ):
        assert (audit.EVIDENCE_DIR / name).stat().st_size < 2 * 1024 * 1024


def test_verify_evidence_grades_absent_local_cache_honestly(tmp_path: Path) -> None:
    result = audit.verify_evidence(alignment_dir=tmp_path)
    assert result["status"] == "VERIFIED_CORE_LOCAL_ALIGNMENT_CACHE_ABSENT"
    assert result["local_alignment_cache_rechecked"] is False
    assert result["recomputed_files_byte_identical"] is True
    assert result["protocol_hashes_verified"] is True
    assert result["manifest_member_count"] == 7
    assert result["protocol_commit_ancestor_verified"] is False
    assert result["tamper_counterexamples_rejected"] == 7
    assert len(result["missing_local_alignment_files"]) == 8
    assert all(not Path(path).exists() for path in result["missing_local_alignment_files"])


def test_committed_evidence_verifies_end_to_end() -> None:
    result = audit.verify_evidence(require_git=False)
    assert result["recomputed_files_byte_identical"] is True
    assert result["protocol_hashes_verified"] is True
    assert result["manifest_member_count"] == 7
    assert result["tamper_counterexamples_rejected"] == 7
    assert result["status"] in {
        "VERIFIED_FULL_INCLUDING_LOCAL_ALIGNMENT_ANCHORS",
        "VERIFIED_CORE_LOCAL_ALIGNMENT_CACHE_ABSENT",
    }
    if result["local_alignment_cache_rechecked"]:
        assert result["missing_local_alignment_files"] == []
    else:
        assert result["missing_local_alignment_files"]


@pytest.mark.skipif(
    not all(
        (audit.ALIGNMENT_DIR / pair_id / name).is_file()
        for pair_id in audit.FOCUS_PAIR_IDS
        for name in ("query.fasta", "reference.fasta", "original.tsv", "extended.tsv")
    ),
    reason="local MMseqs2 alignment cache is absent in this environment",
)
def test_local_raw_alignment_files_reproduce_stored_anchors(
    protocol: dict, controls: dict, dependency_evidence: dict
) -> None:
    for pair_id in audit.FOCUS_PAIR_IDS:
        stored = dependency_evidence["focus_pair_dependency_audit"][pair_id][
            "raw_alignment_anchor"
        ]
        fresh = audit.extract_alignment_anchor(
            pair_id,
            protocol["frozen_inputs"]["raw_alignment_anchors"][pair_id],
            audit.load_pair_for_anchor(pair_id, controls),
            alignment_dir=audit.ALIGNMENT_DIR,
        )
        assert fresh == stored


def test_protocol_commit_lineage_and_file_scope_when_history_available() -> None:
    probe = subprocess.run(
        ["git", "-C", str(ROOT), "cat-file", "-e", f"{audit.PROTOCOL_COMMIT}^{{commit}}"],
        check=False,
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        pytest.skip("protocol commit is absent from local git history")
    ancestor = subprocess.run(
        [
            "git",
            "-C",
            str(ROOT),
            "merge-base",
            "--is-ancestor",
            audit.PROTOCOL_COMMIT,
            audit.archive.source_tip(ROOT, audit.EVIDENCE_DIR, audit.PROTOCOL_COMMIT),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert ancestor.returncode == 0, ancestor.stderr
    changed = subprocess.run(
        [
            "git",
            "-C",
            str(ROOT),
            "show",
            "--name-only",
            "--format=",
            audit.PROTOCOL_COMMIT,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert {line for line in changed.stdout.splitlines() if line} == {
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_8/w2/p0_3_preanalysis_protocol.json",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_8/w2/p0_3_preanalysis_protocol.md",
    }
    assert audit._git_ancestor_check() is True


def test_p0_1_artifacts_are_unchanged_and_not_mixed_into_p0_3_manifest() -> None:
    manifest_path = audit.EVIDENCE_DIR / "p0_1_sha256_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["file_count"] == len(manifest["files"])
    assert {entry["path"] for entry in manifest["files"]} == {
        "p0_1_coverage_aggregation.tsv",
        "p0_1_coverage_aggregation.json",
        "p0_1_central_coverage_crosscheck.json",
        "p0_1_coverage_REPORT.ko.md",
    }
    for entry in manifest["files"]:
        path = audit.EVIDENCE_DIR / entry["path"]
        data = path.read_bytes()
        assert len(data) == entry["bytes"]
        assert audit.sha256_bytes(data) == entry["sha256"]
    p03_manifest = json.loads(audit.OUT_MANIFEST_JSON.read_text(encoding="utf-8"))
    assert not {entry["path"] for entry in p03_manifest["files"]} & {
        entry["path"] for entry in manifest["files"]
    }
    assert audit.P0_1_COMMIT == "fc6ed4e803d3509b826521f8d11435445de57088"


def test_report_states_post_hoc_boundary_and_linked_evidence() -> None:
    report = audit.OUT_REPORT_MD.read_text(encoding="utf-8")
    assert "사후 분석" in report
    assert "새 공식 기준이 아니다" in report
    assert "임계값 조정, 위치·조합 재선택, 공식 규칙 교체는 하지 않았다" in report
    assert "기대 라벨 8쌍" in report
    assert "5쌍(" not in report
    assert "30QJ:A:A1J7D:406" in report
    assert "7M95:A:ZNC:201" in report
    assert "9개/8개 조합을 독립 반복으로 해석하면 안 된다" in report
    assert "제안일 뿐 공식 기준이 아니다" in report
    assert "로컬 정렬 원자료 캐시가 없는 환경" in report


def test_cli_verify_success() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            str(
                ROOT
                / "benchmarks/docking_search_v2/"
                "step11_stage2_5_8_w2_p0_3_position_dependency_audit.py"
            ),
            "verify",
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert result["recomputed_files_byte_identical"] is True
    assert result["manifest_member_count"] == 7
    assert result["tamper_counterexamples_rejected"] == 7
