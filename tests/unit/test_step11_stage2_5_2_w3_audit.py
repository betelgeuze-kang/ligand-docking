from __future__ import annotations

import copy
import csv
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = REPO_ROOT / "benchmarks/docking_search_v2/step11_stage2_5_2_w3_audit.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("step11_stage2_5_2_w3_audit", MODULE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


w3 = _load_module()


def _read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def _dummy_ledgers(n: int = 293):
    roster = []
    structure = []
    for idx in range(n):
        pid = f"X{idx:03d}"
        roster.append(
            {
                "pdb_id": pid,
                "diagnostic_sequence_exclusion": "False",
                "diagnostic_short_hold": "False",
                "diagnostic_ligand_exclusion": "False",
            }
        )
        structure.append(
            {
                "pdb_id": pid,
                "prior_sequence_clear": "True",
                "prior_ligand_clear": "True",
                "prior_clear_198": "True",
                "crystallography_status": "pass",
                "posebusters_status": "pass",
                "coordinate_status": "present",
            }
        )
    return roster, structure


def _rebind_attestation(bundle: dict) -> dict:
    bundle["attestation"]["body_sha256"] = w3._approval_body_digest(bundle)
    return bundle


def test_zero_torch_import_and_non_sealing_flags():
    script = (
        "import sys, importlib.util; "
        "sys.modules['torch'] = None; "
        f"spec = importlib.util.spec_from_file_location('w3_zero_torch', {str(MODULE_PATH)!r}); "
        "m = importlib.util.module_from_spec(spec); sys.modules[spec.name] = m; "
        "spec.loader.exec_module(m); "
        "assert m._NON_SEALING['locked_v1_exists'] is False; "
        "assert m._NON_SEALING['vault_sealed'] is False; "
        "assert m._NON_SEALING['STAGE2_TRAINING_AUTHORIZED'] is False; "
        "assert m._NON_SEALING['G4_STATUS'] == 'BLOCKED'; "
        "assert m._NON_SEALING['G6_STATUS'] == 'BLOCKED'; "
        "assert all(v is False for v in m._NON_SEALING['claim_flags'].values())"
    )
    proc = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_prior_clear_requires_all_three_explicit_false():
    clear_row = {
        "diagnostic_sequence_exclusion": "False",
        "diagnostic_short_hold": "False",
        "diagnostic_ligand_exclusion": "False",
    }
    assert w3.evaluate_prior_clear_flags(clear_row)["corrected_prior_clear_198"] is True
    for key in clear_row:
        row = dict(clear_row)
        row[key] = "True"
        flags = w3.evaluate_prior_clear_flags(row)
        assert flags["corrected_prior_clear_198"] is False
        assert flags[key] is True

    missing = dict(clear_row)
    missing.pop("diagnostic_short_hold")
    with pytest.raises(w3.AuditError):
        w3.evaluate_prior_clear_flags(missing)

    for bad in (None, 0, 1, "yes", "0", ""):
        row = dict(clear_row)
        row["diagnostic_short_hold"] = bad
        with pytest.raises(w3.AuditError):
            w3.evaluate_prior_clear_flags(row)

    short_hold_case = dict(clear_row)
    short_hold_case["diagnostic_short_hold"] = "True"
    flags = w3.evaluate_prior_clear_flags(short_hold_case)
    assert flags["corrected_sequence_clear"] is False
    assert flags["corrected_prior_clear_198"] is False
    # Legacy formula erroneously passed this row; explicit regression guard.
    assert (not (short_hold_case["diagnostic_sequence_exclusion"] == "True")) and (
        not (short_hold_case["diagnostic_ligand_exclusion"] == "True")
    )


def test_roster_structure_duplicate_missing_ids_and_bad_fields_fail_closed():
    roster, structure = _dummy_ledgers()
    validated = w3.validate_roster_structure_ledger(roster, structure)
    assert len(validated) == 293

    dup_roster = copy.deepcopy(roster)
    dup_roster[1]["pdb_id"] = dup_roster[0]["pdb_id"]
    with pytest.raises(w3.AuditError):
        w3.validate_roster_structure_ledger(dup_roster, structure)

    missing_structure = copy.deepcopy(structure)
    missing_structure.pop()
    with pytest.raises(w3.AuditError):
        w3.validate_roster_structure_ledger(roster, missing_structure)

    dup_structure = copy.deepcopy(structure)
    dup_structure[1]["pdb_id"] = dup_structure[0]["pdb_id"]
    with pytest.raises(w3.AuditError):
        w3.validate_roster_structure_ledger(roster, dup_structure)

    bad_flag = copy.deepcopy(roster)
    bad_flag[0]["diagnostic_short_hold"] = "maybe"
    with pytest.raises(w3.AuditError):
        w3.validate_roster_structure_ledger(bad_flag, structure)

    bad_field = copy.deepcopy(structure)
    bad_field[0].pop("posebusters_status")
    with pytest.raises(w3.AuditError):
        w3.validate_roster_structure_ledger(roster, bad_field)


def test_correction_counts_recomputed_from_raw_293_ledgers():
    roster_rows = _read_tsv(w3._PRIOR_W3_ROSTER)
    structure_rows = _read_tsv(w3._PRIOR_STRUCTURE_TSV)
    structure_by_pdb = {row["pdb_id"]: row for row in structure_rows}
    assert len(roster_rows) == 293
    assert len(structure_by_pdb) == 293
    raw_reported = {
        row["pdb_id"]
        for row in structure_rows
        if row["prior_clear_198"] == "True"
    }
    raw_corrected = {
        row["pdb_id"]
        for row in roster_rows
        if row["diagnostic_sequence_exclusion"].lower() == "false"
        and row["diagnostic_short_hold"].lower() == "false"
        and row["diagnostic_ligand_exclusion"].lower() == "false"
    }
    raw_pb_pass = {
        row["pdb_id"] for row in structure_rows if row["structural_pb_pass"] == "True"
    }
    raw_wrong = raw_reported - raw_corrected
    expected_removed_14 = {
        "3AJK", "3U05", "3U08", "3U0U", "4AGZ", "4AH0", "4AH1",
        "4BE2", "4FXM", "4IJ0", "4ITD", "4NCW", "4O5W", "4O5X",
    }
    assert len(raw_reported) == 219
    assert len(raw_corrected) == 198
    assert len(raw_wrong) == 21
    assert raw_wrong & raw_pb_pass == expected_removed_14
    assert len(raw_reported & raw_pb_pass) == 51
    assert len(raw_corrected & raw_pb_pass) == 37
    assert len(raw_pb_pass) == 82
    assert sum(row["crystallography_status"] == "pass" for row in structure_rows) == 87
    assert sum(row["posebusters_status"] == "pass" for row in structure_rows) == 82
    assert sum(row["coordinate_status"] == "present" for row in structure_rows) == 293
    assert "4HP7" not in {row["pdb_id"] for row in roster_rows}

    context = w3.load_w3_correction_context()
    assert set(context["reported_clear_ids"]) == raw_reported
    assert set(context["corrected_clear_ids"]) == raw_corrected
    assert set(context["wrongly_included_and_pb_pass_ids"]) == expected_removed_14
    assert context["counts"]["reported_clear_198_field"] == 219
    assert context["counts"]["corrected_clear_198"] == 198
    assert context["counts"]["reported_clear_and_pb_pass_51"] == 51
    assert context["counts"]["corrected_clear_and_pb_pass_37"] == 37
    assert context["counts"]["wrongly_included_21"] == 21
    assert context["counts"]["wrongly_included_and_pb_pass_14"] == 14
    assert len(context["diff_rows"]) == 21


def test_span_b_selected_only_counts_and_excluded_bridge_counterexample():
    context = w3.load_w3_correction_context()
    span = w3.build_span_b_sensitivity(context)
    assert {
        name: row["cluster_count"] for name, row in span["scenarios"].items()
    } == {
        "baseline_573_only": 197,
        "all_early_293_added": 303,
        "structural_pb_pass_early_added": 228,
        "reported_clear_structural_pb_pass_added": 215,
        "corrected_clear_structural_pb_pass_added": 212,
    }
    corrected = span["scenarios"]["corrected_clear_structural_pb_pass_added"]
    assert corrected["early_structures_added"] == 37
    assert corrected["new_only_cluster_count"] == 15
    assert corrected["new_only_early_member_count"] == 18
    assert span["official_K_changed"] is False
    assert span["official_primary_K_remains"] == 101
    assert span["new_criterion_applied"] is False

    baseline = {"B1": ["s1"]}
    early = {"E1": ["s2"], "E2": ["s3"]}
    edges = [("s1", "s2"), ("s2", "s3")]
    # Excluding the middle structure E1 removes the s2 bridge, so B1 and E2 split.
    without_bridge = w3._span_clusters_for_selection({**baseline, "E2": early["E2"]}, {"B1"}, edges)
    assert without_bridge["cluster_count"] == 2
    assert without_bridge["selected_sequence_count"] == 2
    # Including the bridge connects all three.
    with_bridge = w3._span_clusters_for_selection({**baseline, **early}, {"B1"}, edges)
    assert with_bridge["cluster_count"] == 1
    assert with_bridge["selected_sequence_count"] == 3
    baseline_only = w3._span_clusters_for_selection(dict(baseline), {"B1"}, edges)
    assert baseline_only["cluster_count"] == 1
    assert baseline_only["selected_sequence_count"] == 1


def test_w2_dual_verification_recomputes_controls_and_pocket_counts():
    old_bundle, followup_bundle, plan = w3.load_w2_dual_bundles()
    dual = w3.verify_w2_dual(old_bundle, followup_bundle, plan)
    assert dual["old_controls_pass"] is False
    assert dual["followup_controls_pass"] is False
    assert dual["all_controls_pass"] is False
    assert dual["pocket_integrity_pass"] is True
    old_controls = dual["old"]["controls"]
    assert old_controls["n_total"] == 13
    assert old_controls["n_pass"] == 11
    assert old_controls["failure_ids"] == ["P_02", "P_03"]
    new_controls = dual["followup"]["new_controls"]
    assert new_controls["n_total"] == 9
    assert new_controls["n_pass"] == 8
    assert new_controls["failure_ids"] == ["N_10"]
    old = dual["old"]
    assert old["n_cases"] == 97
    assert old["n_hits"] == 431
    assert old["n_clusters"] == 53
    assert old["affected"] == 53
    assert old["losing_all_members"] == 49
    assert sum(old["hit_call_counts"].values()) == 431
    assert sum(w3._count_case_calls(list(old["case_calls"].values())).values()) == 97
    followup = dual["followup"]
    assert followup["n_updated_cases"] == 97
    assert followup["n_updated_hits"] == 431
    assert followup["n_updated_clusters"] == 53


def test_w2_tampered_or_incomplete_bundle_fails_closed():
    old_bundle, followup_bundle, plan = w3.load_w2_dual_bundles()
    tampered_old = copy.deepcopy(old_bundle)
    tampered_old["files"]["pocket_controls.tsv"]["bytes_payload"] += b"\n#tamper"
    with pytest.raises(w3.AuditError):
        w3.verify_w2_dual(tampered_old, followup_bundle, plan)

    missing_follow = copy.deepcopy(followup_bundle)
    missing_follow["files"].pop("control_ligand_positions.tsv")
    with pytest.raises(w3.AuditError):
        w3.verify_w2_dual(old_bundle, missing_follow, plan)

    tampered_plan = copy.deepcopy(plan)
    tampered_plan["unexpected_swap"] = True
    with pytest.raises(w3.AuditError):
        w3.verify_w2_dual(old_bundle, followup_bundle, tampered_plan)

    missing_plan = copy.deepcopy(plan)
    missing_plan.pop("ref_to_prior_ids")
    with pytest.raises(w3.AuditError):
        w3.verify_w2_dual(old_bundle, followup_bundle, missing_plan)


def test_real_w2_failure_blocks_even_boolean_only_fake_approval():
    old_bundle, followup_bundle, plan = w3.load_w2_dual_bundles()
    dual = w3.verify_w2_dual(old_bundle, followup_bundle, plan)
    fake_booleans = {
        "controls_complete": True,
        "controls_pass": True,
        "pocket_verification_complete": True,
        "pocket_verification_pass": True,
        "central_approval_received": True,
        "new_criterion_application_authorized": True,
    }
    gate = w3.evaluate_central_approval_gate(
        dual,
        approval_bundle=fake_booleans,
        trusted_anchor=fake_booleans,
    )
    assert gate["status"] == "BLOCKED_W2_CONTROLS_OR_BINDING"
    assert gate["approved"] is False
    assert gate["gate_mutations_allowed"] is False
    assert any("OLD_W2_CONTROLS_FAILED_11_OF_13" in b for b in gate["blockers"])
    assert any("FOLLOWUP_W2_CONTROLS_FAILED_8_OF_9" in b for b in gate["blockers"])


def test_approval_gate_positive_fixture_and_production_rejection():
    fixture = w3.build_synthetic_positive_fixture()
    assert fixture["positive_gate"]["status"] == "APPROVED_FOR_REVIEW_ONLY"
    assert fixture["positive_gate"]["approved"] is True
    assert fixture["positive_gate"]["sealing_or_gate_mutation_allowed"] is False
    assert fixture["positive_gate"]["approval_for_review_only"] is True
    assert fixture["production_rejection_gate"]["status"] == "BLOCKED_APPROVAL_VERIFICATION_FAILED"
    assert fixture["production_rejection_gate"]["approved"] is False
    scope = fixture["approval_bundle"]["approval_scope"]
    assert all(
        scope[key] is False
        for key in (
            "allows_g4_unlock", "allows_g6_unlock", "allows_sealing",
            "allows_training", "allows_inference", "allows_docking",
            "allows_official_k_change", "allows_r41_training",
        )
    )

    # A production policy cannot opt into a synthetic approval via allow_synthetic.
    production_policy = w3.build_default_policy()
    prod_gate = w3.evaluate_central_approval_gate(
        fixture["w2_dual"],
        production_policy,
        approval_bundle=fixture["approval_bundle"],
        trusted_anchor=fixture["trusted_anchor"],
        allow_synthetic=True,
    )
    assert prod_gate["approved"] is False
    assert prod_gate["status"] == "BLOCKED_APPROVAL_VERIFICATION_FAILED"


def test_approval_gate_rejects_missing_tampered_mismatched_and_reused():
    fixture = w3.build_synthetic_positive_fixture()
    policy = fixture["policy"]
    dual = fixture["w2_dual"]
    anchor = fixture["trusted_anchor"]
    bundle = fixture["approval_bundle"]

    def gate(b, *, anchor_override=None, allow_synthetic=True, nonces=None, consume=False):
        return w3.evaluate_central_approval_gate(
            dual,
            policy,
            approval_bundle=b,
            trusted_anchor=anchor if anchor_override is None else anchor_override,
            allow_synthetic=allow_synthetic,
            used_approval_nonces=nonces,
            consume_approval=consume,
        )

    assert gate(None)["status"] == "BLOCKED_MISSING_CENTRAL_APPROVAL_BUNDLE"
    assert gate(bundle, anchor_override={})["approved"] is False

    missing_field = copy.deepcopy(bundle)
    missing_field.pop("protocol_sha256")
    assert gate(_rebind_attestation(missing_field))["approved"] is False

    for key, bad_value in (
        ("protocol_sha256", "c" * 64),
        ("target_set_sha256", "d" * 64),
        ("target_count", 294),
        ("w2_old_commit", "0" * 40),
        ("w2_old_bundle_sha256", "e" * 64),
        ("w2_old_summary_sha256", "f" * 64),
    ):
        mutated = copy.deepcopy(bundle)
        mutated[key] = bad_value
        assert gate(_rebind_attestation(mutated))["approved"] is False

    for section, key, bad_value in (
        ("w2_old_controls", "n_pass", 12),
        ("w2_new_controls", "n_pass", 8),
        ("w2_pocket_integrity", "affected", 52),
        ("booleans", "old_controls_pass", False),
        ("approval_scope", "allows_training", True),
    ):
        mutated = copy.deepcopy(bundle)
        mutated[section][key] = bad_value
        assert gate(_rebind_attestation(mutated))["approved"] is False

    tampered_attestation = copy.deepcopy(bundle)
    tampered_attestation["attestation"]["body_sha256"] = "0" * 64
    assert gate(tampered_attestation)["approved"] is False

    bad_anchor = copy.deepcopy(anchor)
    bad_anchor["target_count"] = 294
    assert gate(bundle, anchor_override=bad_anchor)["approved"] is False

    reused = {"SYNTHETIC-W3-APPROVAL-0001"}
    replay = gate(bundle, nonces=reused)
    assert replay["approved"] is False
    assert replay["status"] == "BLOCKED_APPROVAL_VERIFICATION_FAILED"

    nonces: set[str] = set()
    consumed = gate(bundle, nonces=nonces, consume=True)
    assert consumed["approved"] is True
    assert bundle["single_use_nonce"] in nonces
    assert bundle["approval_id"] in nonces
    replay_after_consume = gate(bundle, nonces=nonces)
    assert replay_after_consume["approved"] is False

    # Reusing an old approval after the W2 bundle changes must fail.
    changed_dual = copy.deepcopy(dual)
    changed_dual["old"]["bundle_sha256"] = "1" * 64
    changed_gate = w3.evaluate_central_approval_gate(
        changed_dual,
        policy,
        approval_bundle=bundle,
        trusted_anchor=anchor,
        allow_synthetic=True,
    )
    assert changed_gate["approved"] is False


def test_evidence_build_and_writers_are_non_sealing_below_2mib(tmp_path, capsys):
    evidence = w3.build_w3_evidence()
    assert evidence["status"] == "READY_FOR_CENTRAL_REVIEW"
    assert evidence["central_approval_gate"]["without_supplied_approval_status"] == "BLOCKED_W2_CONTROLS_OR_BINDING"
    assert evidence["central_approval_gate"]["approved"] is False
    assert evidence["non_sealing_guards"]["locked_v1_exists"] is False
    assert evidence["non_sealing_guards"]["vault_sealed"] is False
    assert evidence["non_sealing_guards"]["STAGE2_TRAINING_AUTHORIZED"] is False
    assert evidence["non_sealing_guards"]["G4_STATUS"] == "BLOCKED"
    assert evidence["non_sealing_guards"]["G6_STATUS"] == "BLOCKED"
    assert all(v is False for v in evidence["non_sealing_guards"]["claim_flags"].values())
    assert evidence["span_b_sensitivity"]["official_K"] == 101
    assert evidence["span_b_sensitivity"]["official_K_changed"] is False
    assert evidence["prior_clear_correction"]["reported_clear_198"]["count"] == 219
    assert evidence["prior_clear_correction"]["corrected_clear_198"]["count"] == 198
    assert len(
        evidence["prior_clear_correction"]["intersection_change"]["removed_14_pdb_ids"]
    ) == 14
    assert evidence["central_approval_gate"]["booleans_only_insufficient"] is True
    assert "w3_audit_json_sha256" not in evidence["artifacts"]

    out_dir = tmp_path / "w3"
    exit_code = w3.main(["--output-dir", str(out_dir)])
    assert exit_code == 0
    stdout_payload = json.loads(capsys.readouterr().out)
    json_path = out_dir / "w3_audit.json"
    md_path = out_dir / "w3_audit.md"
    assert json_path.is_file() and md_path.is_file()
    assert json_path.stat().st_size < 2 * 1024 * 1024
    written = json.loads(json_path.read_text(encoding="utf-8"))
    assert stdout_payload["w3_audit_json_sha256"] == w3.sha256_file(json_path)
    assert written["artifacts"]["w3_audit_md_sha256"] == w3.sha256_file(md_path)
    for name, rows_expected in (
        ("early_candidates_293_corrected.tsv", 293),
        ("correction_diff_21_reported_clear.tsv", 21),
        ("span_b_selected_only_scenarios.tsv", 5),
    ):
        path = out_dir / name
        assert path.is_file()
        assert len(_read_tsv(path)) == rows_expected
        assert written["artifacts"][f"{name[:-4]}_tsv_sha256"] == w3.sha256_file(path)
    assert written["artifacts"]["span_b_selected_only_membership_tsv_sha256"] == w3.sha256_file(
        out_dir / "span_b_selected_only_membership.tsv"
    )
    assert (out_dir / "span_b_selected_only_membership.tsv").stat().st_size < 2 * 1024 * 1024
