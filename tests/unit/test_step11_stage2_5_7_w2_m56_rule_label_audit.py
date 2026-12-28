from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks/docking_search_v2"))

import step11_stage2_5_7_w2_m56_rule_label_audit as audit  # noqa: E402

EXPECTED_PAIRS = ("M56_A01", "M56_A02", "M56_A03", "M56_P01", "M56_P02", "M56_P03", "M56_N01", "M56_N02")


@pytest.fixture(scope="module")
def bundle() -> dict:
    return audit.load_upstream_bundle()


@pytest.fixture(scope="module")
def recomputed(bundle: dict) -> dict:
    return audit.recompute_and_validate(
        copy.deepcopy(bundle["pre_registration"]),
        copy.deepcopy(bundle["pair_rows"]),
        copy.deepcopy(bundle["position_rows"]),
        copy.deepcopy(bundle["ledger_rows"]),
        copy.deepcopy(bundle["group_rows"]),
    )


def _require_file(path: Path) -> None:
    assert path.is_file(), f"required committed evidence missing: {path}"


def test_zero_torch_import() -> None:
    code = (
        "import sys; sys.modules['torch'] = None; "
        "sys.path.insert(0, 'benchmarks/docking_search_v2'); "
        "import step11_stage2_5_7_w2_m56_rule_label_audit as a; "
        "print(a.AUDIT_ID)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert proc.stdout.strip() == audit.AUDIT_ID


def test_upstream_manifest_and_preregistration_pins(bundle: dict) -> None:
    manifest_info = audit.verify_upstream_manifest()
    assert manifest_info["manifest_sha256"] == audit.UPSTREAM_MANIFEST_SHA256
    assert manifest_info["pre_registration_sha256"] == audit.UPSTREAM_PRE_REGISTRATION_SHA256
    assert manifest_info["manifest_entry_count"] == 16
    assert manifest_info["verified_file_count"] == 16
    assert manifest_info["file_set_exact"] is True
    pre_reg = bundle["pre_registration"]
    assert pre_reg["panel_id"] == audit.PANEL_ID
    assert pre_reg["preregistration_status"] == "FROZEN_BEFORE_EVALUATION"
    assert pre_reg["counts"]["pairs"] == 8
    assert pre_reg["counts"]["unique_pdbs"] == 16
    assert pre_reg["counts"]["multi_position_site_combinations_total"] == 88
    assert pre_reg["counts"]["query_site_instances_total"] == 26
    assert pre_reg["counts"]["reference_site_instances_total"] == 18
    assert pre_reg["expected_group_counts"] == audit.EXPECTED_GROUP_COUNTS
    validated = audit.validate_pre_registration(pre_reg)
    assert validated["panel_id"] == audit.PANEL_ID
    assert validated["thresholds_match"] is True
    roster_pdbs = {
        pdb for row in pre_reg["panel_roster"] for pdb in (row["query_pdb"], row["reference_pdb"])
    }
    assert set(validated["selected_pdbs"]) == roster_pdbs


def test_git_ancestry_pin_when_repository_available() -> None:
    info = audit.verify_git_ancestry()
    if not info.get("available"):
        pytest.skip("git history unavailable in this checkout")
    assert info["verified"] is True
    assert info["preregistration_commit_type"] == "commit"
    assert info["submission_commit_type"] == "commit"
    assert info["preregistration_commit_is_ancestor_of_submission"] is True


def test_recomputes_all_8_pairs_and_88_positions(bundle: dict, recomputed: dict) -> None:
    assert [r["pair_id"] for r in recomputed["pair_records"]] == list(EXPECTED_PAIRS)
    assert len(recomputed["pair_records"]) == 8
    assert len(recomputed["position_records"]) == 88
    assert len(recomputed["pair_record_by_id"]) == 8
    assert len(recomputed["position_record_by_id"]) == 88
    assert recomputed["ledger_summary"] == {
        "ledger_rows_verified": 88,
        "missing": 0,
        "duplicates": 0,
    }
    for record in recomputed["pair_records"]:
        assert record["recomputed_equals_frozen"] is True
        assert record["selected_site_combination_count"] == (
            record["query_site_count"] * record["reference_site_count"]
        )
        assert len(record["position_records"]) == record["selected_site_combination_count"]
    assert all(
        record["source_row"]["selected_for_primary"] == "True"
        and record["source_row"]["position_reason"] == "evaluated"
        and record["source_row"]["position_status"] == "OK_EVALUATED"
        for record in recomputed["position_records"]
    )
    calls = Counter(record["recomputed_call"] for record in recomputed["position_records"])
    assert calls == Counter(
        {
            "SUPPORTED_DOMAIN_POCKET_OVERLAP": 26,
            "DOMAIN_ALIGNED_NO_POCKET_OVERLAP": 21,
            "WEAK_DOMAIN_NO_POCKET_SUPPORT": 18,
            "PARTIAL_DOMAIN_POCKET_OVERLAP": 14,
            "INDETERMINATE_WEAK_DOMAIN_POCKET": 8,
            "NO_DOMAIN_HIT": 1,
        }
    )


def test_pair_outcomes_match_frozen_ledger_and_rules(recomputed: dict) -> None:
    outcomes = {
        record["pair_id"]: (
            record["expected_primary_call"],
            record["observed_primary_label_recomputed"],
            record["gate_pass_recomputed"],
            record["label_match_recomputed"],
            record["failure_or_abstention_class"],
        )
        for record in recomputed["pair_records"]
    }
    assert outcomes["M56_A01"][:4] == (
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        True,
        True,
    )
    assert outcomes["M56_A02"][:4] == (
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "SUPPORTED_DOMAIN_POCKET_OVERLAP",
        False,
        False,
    )
    assert outcomes["M56_A03"][:4] == (
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        True,
        True,
    )
    assert outcomes["M56_P01"][:4] == (
        "SUPPORTED_DOMAIN_POCKET_OVERLAP",
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        True,
        False,
    )
    assert outcomes["M56_P01"][4] == "selected_primary_pass"
    assert outcomes["M56_P02"][:4] == (
        "SUPPORTED_DOMAIN_POCKET_OVERLAP",
        "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        True,
        False,
    )
    assert outcomes["M56_P02"][4] == "selected_primary_pass"
    assert outcomes["M56_P03"][:4] == (
        "SUPPORTED_DOMAIN_POCKET_OVERLAP",
        "SUPPORTED_DOMAIN_POCKET_OVERLAP",
        True,
        True,
    )
    assert outcomes["M56_N01"][:4] == (
        "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
        "PARTIAL_DOMAIN_POCKET_OVERLAP",
        False,
        False,
    )
    assert outcomes["M56_N01"][4] == "selected_position_pair_gate_failure"
    assert outcomes["M56_N02"][:4] == ("NO_DOMAIN_HIT", "NO_DOMAIN_HIT", True, True)
    counts = {record["pair_id"]: record["position_call_counts"] for record in recomputed["pair_records"]}
    assert counts["M56_A02"] == {"SUPPORTED_DOMAIN_POCKET_OVERLAP": 16}
    assert counts["M56_P01"] == {
        "SUPPORTED_DOMAIN_POCKET_OVERLAP": 6,
        "INDETERMINATE_WEAK_DOMAIN_POCKET": 3,
    }
    assert counts["M56_P02"] == {
        "SUPPORTED_DOMAIN_POCKET_OVERLAP": 3,
        "INDETERMINATE_WEAK_DOMAIN_POCKET": 5,
    }
    by_id = {record["pair_id"]: record for record in recomputed["pair_records"]}
    for pair_id in ("M56_P01", "M56_P02"):
        assert by_id[pair_id]["audit_outcome_category"] == "positive_abstained_under_success_rule"
        assert by_id[pair_id]["gate_pass_recomputed"] is True
        assert by_id[pair_id]["label_match_recomputed"] is False
        assert by_id[pair_id]["strict_joint_success"] is False


def _call_from_position_metrics(record: dict) -> str:
    if record["no_domain_hit"]:
        return "NO_DOMAIN_HIT"
    overlap = float(record["overlap"])
    domain_supported = (
        int(record["n_resolved_ca_pairs"]) >= audit.MIN_RESOLVED_CA_PAIRS
        and float(record["alignment_fraction_resolved"]) >= audit.MIN_ALIGNMENT_FRACTION
        and float(record["ca_rmsd_angstrom"]) <= audit.MAX_CA_RMSD
        and float(record["fraction_ca_within_5A"]) >= audit.MIN_CA_WITHIN_5A_FRACTION
    )
    if domain_supported:
        if overlap >= audit.POCKET_OVERLAP_SUPPORTED:
            return "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        if overlap >= audit.POCKET_OVERLAP_PARTIAL:
            return "PARTIAL_DOMAIN_POCKET_OVERLAP"
        return "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
    if overlap >= audit.POCKET_OVERLAP_SUPPORTED:
        return "INDETERMINATE_WEAK_DOMAIN_POCKET"
    return "WEAK_DOMAIN_NO_POCKET_SUPPORT"


def test_each_position_recomputed_from_domain_and_contact_evidence(recomputed: dict) -> None:
    for record in recomputed["position_records"]:
        assert record["frozen_calls"]["primary_call"] == record["recomputed_call"]
        if record["no_domain_hit"]:
            assert record["frozen_domain_supported"] is None
            assert set(record["domain_checks"].values()) == {None}
        else:
            assert record["frozen_domain_supported"] == record["recomputed_domain_supported"]
        assert record["recomputed_call"] == _call_from_position_metrics(record)
        source = record["source_row"]
        frozen_flag = (
            "" if record["no_domain_hit"] else str(record["recomputed_domain_supported"])
        )
        assert source["domain_structurally_supported"] == frozen_flag
        assert source["primary_pocket_overlap"] == (
            "" if record["overlap"] is None else str(record["overlap"])
        )
        query_tokens = (
            source["query_contact_residues"].split(";")
            if source["query_contact_residues"]
            else []
        )
        reference_tokens = (
            source["reference_contact_residues"].split(";")
            if source["reference_contact_residues"]
            else []
        )
        if record["no_domain_hit"]:
            assert source["n_both_contact"] == ""
            assert source["n_resolved_ca_pairs"] == ""
        else:
            assert source["n_both_contact"] == str(record["n_both_contact"])
            assert source["n_resolved_ca_pairs"] == str(record["n_resolved_ca_pairs"])
            assert len(query_tokens) == record["query_contact_count"]
            assert len(reference_tokens) == record["reference_contact_count"]
            assert len(query_tokens) == len(record["query_contact_tokens"])
            assert len(reference_tokens) == len(record["reference_contact_tokens"])
            assert record["n_both_contact"] <= min(
                record["query_contact_count"], record["reference_contact_count"]
            )
            if record["n_both_contact"] > 0:
                assert record["query_contact_count"] > 0
                assert record["reference_contact_count"] > 0
            if not record["recomputed_domain_supported"] and not record["no_domain_hit"]:
                assert record["failed_domain_checks"]
            else:
                assert record["failed_domain_checks"] == []


def test_focus_pair_position_trace_has_all_34_positions(recomputed: dict) -> None:
    trace = audit.build_focus_position_trace(
        recomputed["pair_records"], recomputed["position_records"]
    )
    assert trace["focus_pair_count"] == 4
    assert trace["focus_position_count"] == 34
    assert trace["total_pair_count"] == 8
    assert trace["total_position_count"] == 88
    assert [pair["pair_id"] for pair in trace["focus_pairs"]] == list(audit.EXPECTED_FOCUS_PAIRS)
    assert {pair["pair_id"]: pair["position_count"] for pair in trace["focus_pairs"]} == {
        "M56_P01": 9,
        "M56_P02": 8,
        "M56_A02": 16,
        "M56_N01": 1,
    }
    assert {pair["pair_id"] for pair in trace["remaining_pairs"]} == {
        "M56_A01",
        "M56_A03",
        "M56_P03",
        "M56_N02",
    }
    assert trace["remaining_position_count"] == 54
    p01 = next(pair for pair in trace["focus_pairs"] if pair["pair_id"] == "M56_P01")
    assert p01["position_call_counts"] == {
        "SUPPORTED_DOMAIN_POCKET_OVERLAP": 6,
        "INDETERMINATE_WEAK_DOMAIN_POCKET": 3,
    }
    p01_first = p01["positions"][0]
    assert p01_first["primary_call_recomputed"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    assert p01_first["alignment_fraction_resolved"] >= audit.MIN_ALIGNMENT_FRACTION
    assert p01_first["fraction_ca_within_5A"] >= audit.MIN_CA_WITHIN_5A_FRACTION
    assert p01_first["n_both_contact"] > 0
    assert p01_first["query_contact_residues"]
    assert p01_first["reference_contact_residues"]
    assert p01_first["primary_pocket_overlap"] >= audit.POCKET_OVERLAP_SUPPORTED
    n01 = next(pair for pair in trace["focus_pairs"] if pair["pair_id"] == "M56_N01")
    n01_pos = n01["positions"][0]
    assert n01_pos["primary_call_recomputed"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    assert n01_pos["position_status"] == "OK_EVALUATED"
    assert n01_pos["n_both_contact"] == 6
    assert audit.POCKET_OVERLAP_PARTIAL <= n01_pos["primary_pocket_overlap"] < audit.POCKET_OVERLAP_SUPPORTED
    assert n01_pos["domain_structurally_supported_recomputed"] is True
    assert n01_pos["failed_domain_checks"] == []


def test_strict_metrics_separate_gate_pass_from_label_match(bundle: dict, recomputed: dict) -> None:
    strict = audit.build_strict_metric_summary(
        recomputed["pair_records"], bundle["group_rows"], bundle["pre_registration"]
    )
    assert strict["strict_denominator"] == {
        "pair_count": 8,
        "position_count": 88,
        "group_count": 5,
        "structural_pair_count": 8,
        "target_group_count": 8,
    }
    headline = strict["headline"]
    assert headline["gate_rule_pass_count"] == 6
    assert headline["gate_rule_pass_denominator"] == 8
    assert headline["label_match_count"] == 4
    assert headline["label_match_denominator"] == 8
    assert headline["gate_pass_and_label_match_count"] == 4
    assert headline["gate_pass_but_label_mismatch_count"] == 2
    assert headline["gate_fail_count"] == 2
    assert headline["label_mismatch_count"] == 4
    assert strict["gate_rule_pass_by_success_rule"] == {
        "exact_expected_call": {"pair_count": 6, "gate_pass_count": 4, "label_match_count": 4},
        "multiposition_positive_support": {
            "pair_count": 2,
            "gate_pass_count": 2,
            "label_match_count": 0,
        },
    }
    mismatch = strict["gate_pass_but_label_mismatch"]
    assert mismatch["pair_ids"] == ["M56_P01", "M56_P02"]
    assert [row["pair_id"] for row in mismatch["affected_pairs"]] == ["M56_P01", "M56_P02"]
    assert [row["pair_id"] for row in strict["pair_outcomes"] if row["gate_minus_label"]] == [
        "M56_P01",
        "M56_P02",
    ]
    group_by_name = {row["group"]: row for row in strict["groups"]}
    assert group_by_name["ambiguous_multi_position"]["n_pairs"] == 3
    assert group_by_name["ambiguous_multi_position"]["gate_pass_count"] == 2
    assert group_by_name["ambiguous_multi_position"]["label_match_count"] == 2
    assert group_by_name["multiposition_positive_site_matched"]["gate_pass_count"] == 2
    assert group_by_name["multiposition_positive_site_matched"]["label_match_count"] == 0
    assert group_by_name["domain_matched_pocket_discordant_negative"]["gate_pass_count"] == 0
    assert group_by_name["domain_matched_pocket_discordant_negative"]["label_match_count"] == 0


def test_ambiguity_independence_and_baseline_separation(bundle: dict, recomputed: dict) -> None:
    limits = audit.build_ambiguity_independence_limits(
        recomputed["pair_records"], bundle["pre_registration"]
    )
    m56 = limits["m56_ambiguity_group"]
    assert m56["pair_count"] == 3
    assert m56["pair_ids"] == ["M56_A01", "M56_A02", "M56_A03"]
    assert m56["unique_structural_pair_count"] == 3
    assert m56["unique_target_group_count"] == 3
    assert m56["structural_pairs"] == ["30TX--30TY", "33GZ--33HA", "9OHA--9OJE"]
    assert m56["target_group_ids"] == ["DHX8_Q14562", "PYCR1_P32322", "UPPS_Q5F5X2"]
    assert m56["gate_pass_count"] == 2
    assert m56["label_match_count"] == 2
    assert m56["abstention_matches_expected_count"] == 2
    sep = limits["baseline_separation"]
    assert sep["old31"]["n_pairs"] == 31
    assert sep["old31"]["gate_pass_count"] == 27
    assert sep["old31"]["gate_failed_pair_ids"] == ["P_02", "P_03", "N_10", "N_15"]
    assert sep["prior17"]["n_pairs"] == 17
    assert sep["prior17"]["unique_structural_pair_count"] == 16
    assert sep["prior17"]["ambiguity_pair_count"] == 2
    assert sep["prior17"]["ambiguity_pair_ids"] == ["A_01", "A_02"]
    assert sep["prior17"]["ambiguity_unique_structural_pairs"] == ["1HK1--1HK4", "4Z69--4ZBQ"]
    assert sep["prior17"]["ambiguity_gate_pass_count"] == 0
    assert sep["m55"]["n_pairs"] == 17
    assert sep["m55"]["unique_structural_pair_count"] == 13
    assert sep["m55"]["gate_pass_count"] == 15
    assert sep["m55"]["ambiguity_pair_count"] == 2
    assert sep["m55"]["ambiguity_unique_structural_pairs"] == ["4LUF--4LUH"]
    assert sep["m55"]["m55_m05_m06_gate_pass"] == {"M55_M05": True, "M55_M06": True}
    assert sep["m55"]["m55_u01_n03_failed"] == {"M55_U01": True, "M55_N03": True}
    assert limits["boundary_statement"]


def test_prior_reuse_cross_audit_core_and_limitations(bundle: dict) -> None:
    prior = audit.build_prior_reuse_audit(bundle["pre_registration"], include_live=False)
    assert prior["core_summary"] == {
        "id_overlap_zero": True,
        "sequence_overlap_zero": True,
        "ligand_overlap_zero": True,
        "target_group_declared_overlap_zero": True,
        "literature_declared_overlap_zero": True,
        "baseline_preserved": True,
    }
    ids = prior["id_reuse_audit"]
    assert ids["selected_panel_pdb_count"] == 16
    assert ids["selected_vs_prior_union_pdb_overlap"] == []
    assert ids["prior_pdb_union_count"] == 674
    assert ids["m56_declared_prior_local_cif_file_count"] == 4935
    assert ids["m56_declared_prior_local_cif_unique_pdbs"] == 4746
    assert set(ids["selected_vs_prior_local_cif_inventory_overlap"]) == {
        "31XQ",
        "32CS",
        "7LML",
        "7LMW",
    }
    assert ids["prior_pdb_sets"]["domain97_pdbs"]
    assert len(ids["prior_pdb_sets"]["all573_pdbs"]) == 573
    seq = prior["sequence_reuse_audit"]
    assert seq["selected_panel_sequence_count"] == 15
    assert seq["selected_panel_sequence_sha256_verified"] is True
    assert seq["selected_vs_prior17_sequence_overlap"] == []
    assert seq["selected_vs_m55_sequence_overlap"] == []
    assert seq["selected_panel_vs_prior_panel_sequence_overlap_count"] == 0
    assert seq["m56_declared_reference_fasta_sequence_count"] == 4775
    assert seq["prior_reference_fasta_metadata_status"] == (
        "sequence_hash_headers_only_no_pdb_or_uniprot_annotations"
    )
    assert "pdb_id" in seq["prior_reference_fasta_metadata_unlinkable_fields"]
    lig = prior["ligand_reuse_audit"]
    assert len(lig["selected_panel_target_ccds"]) == 16
    assert lig["prior_panel_control_ligand_union_count"] == 94
    assert lig["selected_vs_prior_control_ligand_overlap"] == []
    assert lig["prior_alt_overlap_with_target_ligands"] == ["PLM"]
    target = prior["target_group_reuse_audit"]
    assert target["selected_panel_uniprot_accession_count"] == 8
    assert target["declared_selected_prior_uniprot_overlap"] == []
    assert prior["literature_reuse_audit"]["m56_declared_selected_panel_citation_direct_overlap"] == []
    base = prior["baseline_preservation_audit"]
    assert base["old31_pair_result_count"] == 31
    assert base["prior17_pair_result_count"] == 17
    assert base["m55_pair_result_count"] == 17
    assert base["m55_ambiguity_row_count"] == 2
    assert base["m55_ambiguity_structural_pairs"] == ["4LUF--4LUH"]


def test_live_prior_cif_metadata_scan_if_local_caches_present(bundle: dict) -> None:
    required_paths = [
        audit.PRIOR_REFERENCE_FASTA_DEFAULT,
        audit.PRIOR_UNIPROT_CACHE_DEFAULT,
        *audit.PRIOR_CIF_ROOTS,
    ]
    if not all(path.exists() for path in required_paths):
        pytest.skip("local prior caches absent; live CIF metadata scan not runnable")
    prior = audit.build_prior_reuse_audit(bundle["pre_registration"], include_live=True)
    checks = prior["live_optional_checks"]
    ref = checks["reference_fasta"]
    assert ref["available"] is True
    assert ref["recomputed_sequence_count"] == 4775
    assert ref["m56_declared_sequence_count"] == 4775
    assert ref["sha256_matches_declared"] is True
    assert ref["sequence_count_matches_m56"] is True
    assert ref["selected_exact_match_count"] == 0
    cache = checks["prior_uniprot_cache"]
    assert cache["available"] is True
    assert cache["recomputed_prior_accession_count"] == 273
    assert cache["m56_declared_prior_accession_count"] == 274
    assert cache["accession_count_matches_m56"] is False
    assert cache["selected_exact_accession_overlap_count"] == 0
    cif_scan = checks["prior_cif_metadata_scan"]
    assert cif_scan["available"] is True
    assert cif_scan["required_prior_pdb_count"] == 674
    assert cif_scan["local_cif_file_count"] == 4935
    assert cif_scan["scanned_required_pdb_count"] == 674
    assert cif_scan["all_declared_counts_match"] is True
    assert cif_scan["selected_uniprot_overlap_count"] == 0
    assert cif_scan["selected_citation_overlap_count"] == 0


def test_tamper_counterexamples_detect_all_13_cases(bundle: dict) -> None:
    tamper = audit.run_tamper_counterexamples(
        bundle["pre_registration"],
        bundle["pair_rows"],
        bundle["position_rows"],
        bundle["ledger_rows"],
        bundle["group_rows"],
    )
    assert tamper["case_count"] == 13
    assert tamper["detected_count"] == 13
    assert tamper["all_detected"] is True
    assert all(case["detected"] is True for case in tamper["cases"])
    expected_ids = {
        "omit_pair_row",
        "duplicate_position_row",
        "p01_abstention_rewritten_as_supported",
        "p01_ledger_label_match_flipped",
        "a02_gate_pass_flipped",
        "p01_domain_flag_flipped",
        "n01_overlap_band_mutated",
        "p01_contact_residue_dropped",
        "a03_reference_chain_emptied",
    }
    assert expected_ids.issubset({case["case"] for case in tamper["cases"]})


def test_recompute_rejects_semantic_ledger_tamper(bundle: dict) -> None:
    pair_rows = copy.deepcopy(bundle["pair_rows"])
    p01 = next(row for row in pair_rows if row["pair_id"] == "M56_P01")
    p01["observed_primary_label"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    p01["label_match"] = "False"
    with pytest.raises(ValueError):
        audit.recompute_and_validate(
            copy.deepcopy(bundle["pre_registration"]),
            pair_rows,
            copy.deepcopy(bundle["position_rows"]),
            copy.deepcopy(bundle["ledger_rows"]),
            copy.deepcopy(bundle["group_rows"]),
        )
    position_rows = copy.deepcopy(bundle["position_rows"])
    position_rows[0]["domain_structurally_supported"] = "False"
    with pytest.raises(ValueError):
        audit.recompute_and_validate(
            copy.deepcopy(bundle["pre_registration"]),
            copy.deepcopy(bundle["pair_rows"]),
            position_rows,
            copy.deepcopy(bundle["ledger_rows"]),
            copy.deepcopy(bundle["group_rows"]),
        )


def test_committed_evidence_verifies_without_external_caches(tmp_path: Path) -> None:
    evidence_dir = audit.EVIDENCE_DIR
    manifest = evidence_dir / audit.MANIFEST_FILE
    if not manifest.is_file():
        pytest.skip("Stage 2.5.7 committed evidence not generated in this checkout")
    _require_file(evidence_dir / audit.REPORT_FILE)
    _require_file(evidence_dir / audit.FOCUS_FILE)
    expected = set(audit.AUDIT_OUTPUT_FILENAMES) | {audit.MANIFEST_FILE}
    assert {p.name for p in evidence_dir.iterdir() if p.is_file()} == expected
    manifest_data = json.loads(manifest.read_text())
    assert manifest_data["panel_id"] == audit.PANEL_ID
    assert manifest_data["audit_id"] == audit.AUDIT_ID
    assert manifest_data["file_count"] == len(audit.AUDIT_OUTPUT_FILENAMES)
    for name in audit.AUDIT_OUTPUT_FILENAMES:
        path = evidence_dir / name
        _require_file(path)
        assert path.stat().st_size < 2 * 1024 * 1024
    for entry in manifest_data["files"]:
        path = evidence_dir / entry["path"]
        payload = path.read_bytes()
        assert len(payload) == entry["bytes"]
        assert hashlib.sha256(payload).hexdigest() == entry["sha256"]
    result = audit.verify_evidence(
        evidence_dir,
        reference_fasta=tmp_path / "absent_reference.fasta",
        uniprot_cache=tmp_path / "absent_cache.json",
    )
    assert result["verify_status"] == "VERIFIED_EVIDENCE_AND_RECOMPUTATION"
    assert result["files_verified"] == len(expected)
    assert result["manifest_entries_verified"] == len(audit.AUDIT_OUTPUT_FILENAMES)
    assert result["pairs_recomputed"] == 8
    assert result["positions_recomputed"] == 88
    assert result["groups_verified"] == 5
    assert result["tamper_cases_detected"] == "13/13"
    assert result["upstream_manifest_verified"] is True


def test_evidence_tamper_and_extra_file_rejected(tmp_path: Path) -> None:
    source = audit.EVIDENCE_DIR
    if not (source / audit.MANIFEST_FILE).is_file():
        pytest.skip("Stage 2.5.7 committed evidence not generated in this checkout")
    copied = tmp_path / "evidence"
    shutil.copytree(source, copied)
    pair_path = copied / audit.PAIR_FILE
    pair_path.write_text(pair_path.read_text() + "\n")
    with pytest.raises(ValueError, match="manifest bytes mismatch|manifest SHA-256 mismatch"):
        audit.verify_evidence(copied)
    shutil.rmtree(copied)
    shutil.copytree(source, copied)
    (copied / "extra.txt").write_text("unexpected")
    with pytest.raises(ValueError, match="audit evidence file set mismatch"):
        audit.verify_evidence(copied)
    shutil.rmtree(copied)
    shutil.copytree(source, copied)
    focus = json.loads((copied / audit.FOCUS_FILE).read_text())
    focus["focus_pairs"][0]["position_count"] += 1
    (copied / audit.FOCUS_FILE).write_text(json.dumps(focus, indent=2) + "\n")
    with pytest.raises(ValueError):
        audit.verify_evidence(copied)


def test_cli_verify_committed_evidence(tmp_path: Path) -> None:
    if not (audit.EVIDENCE_DIR / audit.MANIFEST_FILE).is_file():
        pytest.skip("Stage 2.5.7 committed evidence not generated in this checkout")
    proc = subprocess.run(
        [
            sys.executable,
            str(ROOT / "benchmarks/docking_search_v2/step11_stage2_5_7_w2_m56_rule_label_audit.py"),
            "verify",
            "--output-dir",
            str(audit.EVIDENCE_DIR),
            "--reference-fasta",
            str(tmp_path / "missing_ref.fasta"),
            "--uniprot-cache",
            str(tmp_path / "missing_cache.json"),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    result = json.loads(proc.stdout)
    assert result["verify_status"] == "VERIFIED_EVIDENCE_AND_RECOMPUTATION"
    assert result["pairs_recomputed"] == 8
    assert result["positions_recomputed"] == 88
