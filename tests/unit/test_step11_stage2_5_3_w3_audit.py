#!/usr/bin/env python3
"""Unit and tamper tests for Stage 2.5.3 W3 three-panel control verifier."""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

MODULE_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "docking_search_v2"
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

import step11_stage2_5_3_w3_audit as audit  # noqa: E402


def _replace_file(snapshot, key: str, data: bytes):
    mutated = copy.deepcopy(snapshot)
    mutated["files"][key]["bytes"] = data
    mutated["files"][key]["expected_sha256"] = hashlib.sha256(data).hexdigest()
    return mutated


def _mutate_tsv(snapshot, key: str, fn):
    _, rows = audit.parse_tsv(snapshot["files"][key]["bytes"], key)
    fields = list(rows[0].keys())
    new_rows = copy.deepcopy(rows)
    fn(new_rows)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(new_rows)
    return _replace_file(snapshot, key, buf.getvalue().encode("utf-8"))


def _mutate_json(snapshot, key: str, fn):
    obj = json.loads(snapshot["files"][key]["bytes"].decode("utf-8"))
    fn(obj)
    data = (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return _replace_file(snapshot, key, data)


@pytest.fixture(scope="module")
def snapshot():
    return audit.load_panel_snapshot()


@pytest.fixture(scope="module")
def panel_audit(snapshot):
    return audit.verify_panels(snapshot)


@pytest.fixture(scope="module")
def invariants():
    return audit.verify_w3_invariants()


@pytest.fixture(scope="module")
def synthetic():
    return audit.build_synthetic_positive_fixture()


@pytest.fixture(scope="module")
def committed():
    return audit.verify_committed_evidence()


def test_zero_torch_import_cleanly():
    code = (
        "import sys; sys.modules['torch'] = None; "
        f"sys.path.insert(0, {str(MODULE_DIR)!r}); "
        "import step11_stage2_5_3_w3_audit as a; "
        "assert hasattr(a, 'verify_panels') and hasattr(a, 'load_panel_snapshot'); "
        "print('OK')"
    )
    out = subprocess.check_output([sys.executable, "-c", code]).decode().strip()
    assert out == "OK"


def test_panel_recomputation_11_8_8_and_31_ledger(panel_audit):
    panels = panel_audit["panels"]
    assert panels["stage2_5_old13"]["total_pairs"] == 13
    assert panels["stage2_5_old13"]["pass_pairs"] == 11
    assert panels["stage2_5_old13"]["fail_pairs"] == 2
    assert panels["stage2_5_old13"]["failure_ids"] == ["P_02", "P_03"]
    assert panels["stage2_5_1_new9"]["total_pairs"] == 9
    assert panels["stage2_5_1_new9"]["pass_pairs"] == 8
    assert panels["stage2_5_1_new9"]["failure_ids"] == ["N_10"]
    assert panels["stage2_5_2_fresh9"]["total_pairs"] == 9
    assert panels["stage2_5_2_fresh9"]["pass_pairs"] == 8
    assert panels["stage2_5_2_fresh9"]["failure_ids"] == ["N_15"]
    rows = panel_audit["ledger_export"]
    assert len(rows) == 31
    assert len({r["control_uid"] for r in rows}) == 31
    assert len({(r["panel_id"], r["pair_id"]) for r in rows}) == 31
    assert sum(1 for r in rows if r["gate_pass_recomputed"]) == 27
    assert sorted(r["pair_id"] for r in rows if not r["gate_pass_recomputed"]) == [
        "N_10", "N_15", "P_02", "P_03",
    ]
    old22 = [r for r in rows if r["panel_id"] != "stage2_5_2_fresh9"]
    assert len(old22) == 22
    assert sum(1 for r in old22 if r["gate_pass_recomputed"]) == 19
    assert panel_audit["combined"]["old13_plus_new9"]["pass_pairs"] == 19
    assert panel_audit["combined"]["all_panels_32"]["total_pairs"] == 31
    assert panel_audit["combined"]["all_panels_32"]["pass_pairs"] == 27
    assert panel_audit["combined"]["all_panels_32"]["technical_summary_only"] is True
    assert panel_audit["controls_pass"] is False
    assert panel_audit["failures_vs_missing_inputs"]["actual_control_failures"] == [
        "P_02", "P_03", "N_10", "N_15",
    ]
    assert panel_audit["failures_vs_missing_inputs"]["missing_panel_inputs"] == []


def test_registry_and_full_commit_binding(panel_audit):
    assert panel_audit["source_commits"] == {
        "w2_old": audit.W2_OLD_COMMIT,
        "w2_followup": audit.W2_FOLLOWUP_COMMIT,
        "w2_fresh": audit.W2_FRESH_COMMIT,
        "w2_fresh_prereg": audit.W2_FRESH_PREREG_COMMIT,
    }
    for commit in panel_audit["source_commits"].values():
        assert len(commit) == 40
    assert panel_audit["registry_sha256"] == "71fa1201e148c544c1787185103a79d7ca7768efa33ed7ff445e2ce86f8400a7"
    assert panel_audit["denominators_sha256"] == "4f369dd13a50260efde33073ac54bbc43390ca38dd639386ee78f3caed97268b"
    assert panel_audit["fresh_summary_sha256"] == "60e1d7c3c1ca54b5665751b5c39a30363a1a169e6cca419a04eff84a8ee9599f"
    assert panel_audit["manifest_verification"]["entry_count"] == 48
    assert panel_audit["manifest_verification"]["repo_entries_verified"] == 30
    assert (panel_audit["manifest_verification"]["external_entries_verified"]
            + len(panel_audit["manifest_verification"]["external_entries_absent"])) == 18


def test_failure_metrics_causes_and_n15_alternate_position(panel_audit):
    diag = {d["pair_id"]: d for d in panel_audit["failure_diagnostics"]}
    assert set(diag) == {"P_02", "P_03", "N_10", "N_15"}
    assert diag["P_02"]["cause_code"] == "INSUFFICIENT_PRIMARY_POCKET_OVERLAP"
    assert abs(diag["P_02"]["primary_pocket_overlap"] - 0.265873) < 1e-5
    assert diag["P_02"]["observed_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    assert diag["P_03"]["cause_code"] == "DOMAIN_UNSUPPORTED_DUE_TO_CA_RMSD"
    assert abs(diag["P_03"]["ca_rmsd_angstrom"] - 4.084668) < 1e-5
    assert diag["P_03"]["domain_structurally_supported"] is False
    assert diag["N_10"]["cause_code"] == "DOMAIN_UNSUPPORTED_DUE_TO_CA_RMSD"
    assert abs(diag["N_10"]["ca_rmsd_angstrom"] - 5.028837) < 1e-5
    assert diag["N_10"]["primary_pocket_overlap"] == 0.0
    assert diag["N_15"]["cause_code"] == "POCKET_OVERLAP_ABOVE_SUPPORTED_THRESHOLD"
    assert abs(diag["N_15"]["primary_pocket_overlap"] - 0.514706) < 1e-5
    assert diag["N_15"]["alternate_position_overlap"] == 0.0
    assert diag["N_15"]["alternate_position_used_as_substitute"] is False
    assert diag["N_15"]["registered_failure_preserved"] is True
    assert panel_audit["n15_alternate_position"]["substituted_for_registered_outcome"] is False
    assert panel_audit["n15_alternate_position"]["registered_failure_preserved"] is True
    n15 = [r for r in panel_audit["ledger_export"] if r["pair_id"] == "N_15"][0]
    assert n15["gate_pass_recomputed"] is False
    assert n15["observed_call_recomputed"] == "SUPPORTED_DOMAIN_POCKET_OVERLAP"


def test_missing_fresh_panel_fails_closed(snapshot, panel_audit):
    mutated = copy.deepcopy(snapshot)
    del mutated["files"]["fresh_raw_results"]
    with pytest.raises(audit.AuditError, match="missing required panel input"):
        audit.verify_panels(mutated)
    # Missing old/followup panel also fails closed.
    for key in ("old_raw_results", "followup_raw_results"):
        m = copy.deepcopy(snapshot)
        del m["files"][key]
        with pytest.raises(audit.AuditError):
            audit.verify_panels(m)
    # Synthetic approval gate refuses a dataset with the fresh panel removed.
    syn = audit.build_synthetic_positive_fixture()
    dataset = copy.deepcopy(syn["dataset"])
    del dataset["panels"]["stage2_5_2_fresh9"]
    res = audit.evaluate_three_panel_approval_gate(
        dataset, syn["approval_bundle"], trusted_anchor=syn["trusted_anchor"], allow_synthetic=True
    )
    assert res["approved"] is False
    assert res["status"] == "BLOCKED_MISSING_REQUIRED_THREE_PANEL_LEDGER"
    assert res["tampering_or_mismatch_detected"] is True
    assert panel_audit["combined"]["all_panels_32"]["total_pairs"] == 31


def test_duplicate_panel_row_or_id_swap_fails_closed(snapshot):
    def duplicate(rows):
        rows.append(copy.deepcopy(rows[0]))
    with pytest.raises(audit.AuditError):
        audit.verify_panels(_mutate_tsv(snapshot, "fresh_raw_results", duplicate))

    def duplicate_old(rows):
        rows.append(copy.deepcopy(rows[0]))
    with pytest.raises(audit.AuditError):
        audit.verify_panels(_mutate_tsv(snapshot, "old_raw_results", duplicate_old))

    def swap_ids(rows):
        rows[0]["query_pdb"], rows[0]["reference_pdb"] = rows[0]["reference_pdb"], rows[0]["query_pdb"]
    with pytest.raises(audit.AuditError):
        audit.verify_panels(_mutate_tsv(snapshot, "fresh_raw_results", swap_ids))

    def swap_pre_reg_ids(obj):
        pairs = obj["new_control_panel_rule"]["pairs"]
        pairs[0]["query_pdb"], pairs[0]["reference_pdb"] = pairs[0]["reference_pdb"], pairs[0]["query_pdb"]
    with pytest.raises(audit.AuditError):
        audit.verify_panels(_mutate_json(snapshot, "fresh_pre_registration", swap_pre_reg_ids))

    def duplicate_registry(rows):
        rows[1]["control_uid"] = rows[0]["control_uid"]
        rows[1]["pair_id"] = rows[0]["pair_id"]
    with pytest.raises(audit.AuditError, match="duplicate registry composite key"):
        audit.verify_panels(_mutate_tsv(snapshot, "control_registry", duplicate_registry))


def test_denominator_shrink_and_failure_deletion_fail_closed(snapshot):
    def shrink(obj):
        obj["explicit_control_ids"]["stage2_5_2_fresh9"].remove("N_15")
    with pytest.raises(audit.AuditError):
        audit.verify_panels(_mutate_json(snapshot, "control_panel_denominators", shrink))

    def shrink_counts(obj):
        obj["panels"]["stage2_5_old13"]["pass_pairs"] = 13
        obj["panels"]["stage2_5_old13"]["fail_pairs"] = 0
    with pytest.raises(audit.AuditError):
        audit.verify_panels(_mutate_json(snapshot, "control_panel_denominators", shrink_counts))

    def delete_failure(rows):
        row = [r for r in rows if r["pair_id"] == "N_15"][0]
        row["observed_call"] = "DOMAIN_ALIGNED_NO_POCKET_OVERLAP"
        row["expected_match"] = "1"
        row["gate_pass"] = "1"
    with pytest.raises(audit.AuditError, match="raw observed_call"):
        audit.verify_panels(_mutate_tsv(snapshot, "fresh_raw_results", delete_failure))

    def delete_failure_row(rows):
        rows[:] = [r for r in rows if r["pair_id"] != "N_15"]
    with pytest.raises(audit.AuditError, match="expected 9 raw rows"):
        audit.verify_panels(_mutate_tsv(snapshot, "fresh_raw_results", delete_failure_row))

    def delete_old_failure(rows):
        row = [r for r in rows if r["pair_id"] == "P_02"][0]
        row["gate_pass"] = "1"
    with pytest.raises(audit.AuditError):
        audit.verify_panels(_mutate_tsv(snapshot, "old_raw_results", delete_old_failure))


def test_hash_mismatch_mixed_version_and_manifest_tamper_fail_closed(snapshot):
    # Hash mismatch with untouched expected digest.
    bad = copy.deepcopy(snapshot)
    bad["files"]["fresh_raw_results"]["bytes"] += b"\n"
    with pytest.raises(audit.AuditError, match="SHA-256 mismatch"):
        audit.verify_panels(bad)

    # Mixing followup v1 rows into the fresh panel slot.
    mixed = _replace_file(
        snapshot, "fresh_raw_results", snapshot["files"]["followup_raw_results"]["bytes"]
    )
    with pytest.raises(audit.AuditError):
        audit.verify_panels(mixed)

    # Mixing old pre-registration into followup slot.
    mixed_pre = _replace_file(
        snapshot, "followup_pre_registration", snapshot["files"]["old_pre_registration"]["bytes"]
    )
    with pytest.raises(audit.AuditError):
        audit.verify_panels(mixed_pre)

    # Pre-registration blob differs from pinned prereg commit.
    altered_pre = _replace_file(
        snapshot, "fresh_pre_registration",
        snapshot["files"]["fresh_pre_registration"]["bytes"] + b"\n",
    )
    with pytest.raises(audit.AuditError, match="pre-registration blob differs"):
        audit.verify_panels(altered_pre)

    # Manifest entry hash tamper.
    def tamper_manifest(obj):
        obj["files"][0]["sha256"] = "0" * 64
    with pytest.raises(audit.AuditError, match="manifest SHA mismatch"):
        audit.verify_panels(_mutate_json(snapshot, "sha256_manifest", tamper_manifest))

    # Protocol digest tamper.
    bad_proto = copy.deepcopy(snapshot)
    bad_proto["protocol_bytes"] = b"tampered protocol"
    with pytest.raises(audit.AuditError, match="Protocol v2.2 SHA mismatch"):
        audit.verify_panels(bad_proto)


def test_fresh_summary_and_followup_table_tamper_fail_closed(snapshot):
    def wrong_summary(obj):
        obj["panel_gate_pass"] = True
    with pytest.raises(audit.AuditError, match="fresh_control_summary outcome mismatch"):
        audit.verify_panels(_mutate_json(snapshot, "fresh_control_summary", wrong_summary))

    def drop_case(rows):
        rows.pop()
    with pytest.raises(audit.AuditError, match="updated cases count drift"):
        audit.verify_panels(_mutate_tsv(snapshot, "followup_updated_cases", drop_case))

    def drop_hit(rows):
        rows.pop()
    with pytest.raises(audit.AuditError, match="updated hit count drift"):
        audit.verify_panels(_mutate_tsv(snapshot, "followup_updated_hits", drop_hit))

    def drop_cluster(rows):
        rows.pop()
    with pytest.raises(audit.AuditError, match="updated cluster count drift"):
        audit.verify_panels(_mutate_tsv(snapshot, "followup_updated_clusters", drop_cluster))


def test_invariants_293_219_198_51_37_82_and_clusters(invariants):
    counts = invariants["counts"]
    assert counts["roster"] == 293
    assert counts["reported_clear_198_field"] == 219
    assert counts["corrected_clear_198"] == 198
    assert counts["wrongly_included_21"] == 21
    assert counts["wrongly_included_and_pb_pass_14"] == 14
    assert counts["reported_clear_and_pb_pass_51"] == 51
    assert counts["corrected_clear_and_pb_pass_37"] == 37
    assert counts["crystallography_pass"] == 87
    assert counts["structural_pb_pass"] == 82
    assert counts["removed_14"] == audit.REMOVED_14
    assert counts["posebusters_reject_within_crystallography_pass"] == 5
    assert invariants["four_hp7_unknown_preserved"] is True
    assert invariants["official_K_preserved"] == 101
    scenarios = invariants["scenarios"]
    assert scenarios["baseline_573_only"]["cluster_count"] == 197
    assert scenarios["all_early_293_added"]["cluster_count"] == 303
    assert scenarios["structural_pb_pass_early_added"]["cluster_count"] == 228
    assert scenarios["reported_clear_structural_pb_pass_added"]["cluster_count"] == 215
    assert scenarios["corrected_clear_structural_pb_pass_added"]["cluster_count"] == 212
    assert scenarios["corrected_clear_structural_pb_pass_added"]["new_only_cluster_count"] == 15
    assert scenarios["corrected_clear_structural_pb_pass_added"]["early_structures_added"] == 37
    assert invariants["old_w2_commits_preserved"] == {
        "old": audit.W2_OLD_COMMIT,
        "followup": audit.W2_FOLLOWUP_COMMIT,
    }


def test_existing_two_w3_entrypoints_have_identical_blocked_state():
    roster_ids = sorted(
        r["pdb_id"]
        for r in audit.parse_tsv(
            (audit.REPO_ROOT / audit.EV_W3_252 / "early_candidates_293_corrected.tsv").read_bytes(),
            "roster",
        )[1]
    )
    state = audit.verify_existing_entrypoints(roster_ids)
    assert state["old_normalized_state"] == state["new_normalized_state"] == {
        "approved": False,
        "new_criterion_application_authorized": False,
        "central_approval_received": False,
    }
    assert state["all_identical_blocked"] is True
    assert state["old_entrypoint_status"].startswith("BLOCKED")
    assert state["new_entrypoint_status"].startswith("BLOCKED")


def test_approval_gate_blocks_real_data_bools_only_and_synthetic_production(synthetic, panel_audit):
    real_dataset = dict(panel_audit)
    real_dataset["failure_ids"] = ["P_02", "P_03", "N_10", "N_15"]
    real_dataset["synthetic_fixture"] = False
    real_gate = audit.evaluate_three_panel_approval_gate(real_dataset)
    assert real_gate["approved"] is False
    assert real_gate["new_criterion_application_authorized"] is False
    assert real_gate["status"] == "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL"
    assert real_gate["actual_control_failures"] == ["P_02", "P_03", "N_10", "N_15"]
    assert real_gate["missing_central_approval"] is True
    # A supplied synthetic bundle cannot authorize real data even with allow_synthetic=True.
    fake = audit.evaluate_three_panel_approval_gate(
        real_dataset,
        synthetic["approval_bundle"],
        trusted_anchor=synthetic["trusted_anchor"],
        allow_synthetic=True,
    )
    assert fake["approved"] is False

    bools = {
        "controls_complete": True,
        "controls_pass": True,
        "pocket_verification_complete": True,
        "pocket_verification_pass": True,
        "central_approval_received": True,
        "new_criterion_application_authorized": True,
    }
    bool_gate = audit.evaluate_three_panel_approval_gate(
        synthetic["dataset"], bools, trusted_anchor=bools, allow_synthetic=True
    )
    assert bool_gate["approved"] is False
    assert bool_gate["status"] == "BLOCKED_APPROVAL_VERIFICATION_FAILED"
    assert "BOOLEANS_ONLY" in bool_gate["blockers"][0]

    prod = audit.evaluate_three_panel_approval_gate(
        synthetic["dataset"],
        synthetic["approval_bundle"],
        trusted_anchor=synthetic["trusted_anchor"],
        allow_synthetic=False,
    )
    assert prod["approved"] is False
    assert prod["status"] == "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION"


def test_synthetic_positive_fixture_and_approval_tamper_resistance(synthetic):
    pos = synthetic["positive_gate"]
    assert pos["approved"] is True
    assert pos["approval_for_review_only"] is True
    assert pos["sealing_or_gate_mutation_allowed"] is False
    assert pos["status"] == "APPROVED_FOR_REVIEW_ONLY"
    assert pos["new_criterion_application_authorized"] is True
    assert synthetic["replay_gate"]["approved"] is False
    assert synthetic["production_rejection_gate"]["approved"] is False
    assert synthetic["missing_approval_gate"]["approved"] is False
    assert synthetic["trusted_anchor_sha256"] == audit.canonical_sha256(synthetic["trusted_anchor"])
    assert all(v is False for v in synthetic["approval_bundle"]["approval_scope"].values())

    dataset = synthetic["dataset"]
    bundle = synthetic["approval_bundle"]
    anchor = synthetic["trusted_anchor"]

    # Missing approval bundle.
    res = audit.evaluate_three_panel_approval_gate(dataset, None, allow_synthetic=True)
    assert res["approved"] is False

    # Body tampered after anchor was produced.
    tampered = copy.deepcopy(bundle)
    tampered["approval_id"] = "TAMPERED-ID"
    res = audit.evaluate_three_panel_approval_gate(
        dataset, tampered, trusted_anchor=anchor, allow_synthetic=True
    )
    assert res["approved"] is False
    assert res["tampering_or_mismatch_detected"] is True

    # Rehashed body but trusted anchor still binds original body.
    rehashed = copy.deepcopy(tampered)
    body = {k: v for k, v in rehashed.items() if k != "attestation"}
    rehashed["attestation"] = {
        "method": bundle["attestation"]["method"],
        "body_sha256": audit.canonical_sha256(body),
    }
    res = audit.evaluate_three_panel_approval_gate(
        dataset, rehashed, trusted_anchor=anchor, allow_synthetic=True
    )
    assert res["approved"] is False

    # Anchor rebound to wrong dataset/protocol.
    bad_anchor = copy.deepcopy(anchor)
    bad_anchor["protocol_sha256"] = "f" * 64
    res = audit.evaluate_three_panel_approval_gate(
        dataset, bundle, trusted_anchor=bad_anchor, allow_synthetic=True
    )
    assert res["approved"] is False

    # Missing anchor.
    res = audit.evaluate_three_panel_approval_gate(
        dataset, bundle, trusted_anchor=None, allow_synthetic=True
    )
    assert res["approved"] is False

    # Reused approval ID/nonce.
    res = audit.evaluate_three_panel_approval_gate(
        dataset,
        bundle,
        trusted_anchor=anchor,
        allow_synthetic=True,
        used_nonces={bundle["approval_id"]},
    )
    assert res["approved"] is False
    assert "APPROVAL_REUSE_REJECTED" in res["blockers"]

    # Non-sealing scope violation (trying to authorize sealing/training).
    scope_bad = copy.deepcopy(bundle)
    scope_bad["approval_scope"]["allows_sealing"] = True
    res = audit.evaluate_three_panel_approval_gate(
        dataset, scope_bad, trusted_anchor=anchor, allow_synthetic=True
    )
    assert res["approved"] is False
    assert res["sealing_or_gate_mutation_allowed"] is False

    # Source commit rebinding to old22-only cannot authorize.
    old22 = copy.deepcopy(dataset)
    old22["source_commits"]["w2_fresh"] = "0" * 40
    res = audit.evaluate_three_panel_approval_gate(
        old22, bundle, trusted_anchor=anchor, allow_synthetic=True
    )
    assert res["approved"] is False

    # Target-set denominator (293) cannot be shrunk/replaced.
    bad_target = copy.deepcopy(dataset)
    bad_target["target_count"] = 31
    res = audit.evaluate_three_panel_approval_gate(
        bad_target, bundle, trusted_anchor=anchor, allow_synthetic=True
    )
    assert res["approved"] is False
    assert res["status"] == "BLOCKED_TARGET_SET_BINDING_MISMATCH"

    # Approval consumption ledger: first use consumes both IDs, second use is rejected.
    used = set()
    first = audit.evaluate_three_panel_approval_gate(
        dataset, bundle, trusted_anchor=anchor, allow_synthetic=True,
        used_nonces=used, consume_approval=True,
    )
    second = audit.evaluate_three_panel_approval_gate(
        dataset, bundle, trusted_anchor=anchor, allow_synthetic=True,
        used_nonces=used,
    )
    assert first["approved"] is True and first["consumed_in_ledger"] is True
    assert second["approved"] is False


def test_committed_evidence_non_sealing_and_under_2mib(committed, panel_audit):
    evidence = committed
    json_path = audit.DEFAULT_EVIDENCE_DIR / "three_panel_control_audit.json"
    md_path = audit.DEFAULT_EVIDENCE_DIR / "three_panel_control_audit.md"
    tsv_path = audit.DEFAULT_EVIDENCE_DIR / "control_recompute_ledger_31.tsv"
    hashes_path = audit.DEFAULT_EVIDENCE_DIR / "panel_hashes.json"
    assert json_path.stat().st_size < 2 * 1024 * 1024
    assert md_path.stat().st_size < 2 * 1024 * 1024
    assert evidence["status"] == "READY_FOR_CENTRAL_REVIEW"
    assert evidence["central_acceptance"] == "SEPARATE_NOT_ASSUMED"
    assert evidence["protocol_reference"]["protocol_sha256"] == audit.PROTOCOL_SHA256
    assert evidence["protocol_reference"]["official_K_preserved"] == 101
    assert evidence["protocol_reference"]["official_K_changed"] is False
    assert evidence["protocol_reference"]["new_criterion_applied"] is False
    assert evidence["protocol_reference"]["new_criterion_application_authorized"] is False
    binding = evidence["target_set_binding"]
    assert binding["roster_count"] == 293
    assert binding["roster_file_sha256"] == "e73ef8f9095eda47215dfb3217689fe70a557e29fb35f7ce384326f7f4b4709f"
    assert binding["protocol_sha256"] == audit.PROTOCOL_SHA256
    assert binding["central_approval_evidence_status"] == "ABSENT"
    assert binding["central_approval_file_emitted"] is False
    followup = evidence["input_hashes"]["followup_tables"]
    assert followup["updated_case_results"]["rows"] == 97
    assert followup["updated_hit_calls"]["rows"] == 431
    assert followup["updated_cluster_results"]["rows"] == 53
    guards = evidence["non_sealing_guards"]
    assert guards["G4_STATUS"] == "BLOCKED"
    assert guards["G6_STATUS"] == "BLOCKED"
    assert guards["STAGE2_TRAINING_AUTHORIZED"] is False
    assert guards["vault_sealed"] is False
    assert guards["official_K_preserved"] == 101
    assert guards["real_approval_issued"] is False
    assert all(v is False for v in guards["claim_flags"].values())
    approval = evidence["approval_verification"]
    assert approval["real_data_gate"]["approved"] is False
    assert approval["real_data_gate"]["new_criterion_application_authorized"] is False
    assert approval["real_approval_issued"] is False
    assert approval["official_approval_file_written"] is False
    assert approval["synthetic_positive_fixture"]["positive_status"] == "APPROVED_FOR_REVIEW_ONLY"
    assert approval["synthetic_positive_fixture"]["production_rejection_approved"] is False
    assert approval["booleans_only_approval_rejected"]["approved"] is False
    assert evidence["invariants"]["two_existing_w3_entrypoints_same_approval_state"] is True
    assert evidence["control_ledger"]["ledger_canonical_sha256"] == panel_audit["ledger_canonical_sha256"]
    assert hashlib.sha256(tsv_path.read_bytes()).hexdigest() == evidence["control_ledger"]["ledger_tsv_sha256"]
    assert hashlib.sha256(hashes_path.read_bytes()).hexdigest() == evidence["outputs"]["panel_hashes_json_sha256"]
    assert hashlib.sha256(md_path.read_bytes()).hexdigest() == evidence["outputs"]["evidence_md_sha256"]
    text = md_path.read_text(encoding="utf-8")
    assert "G4_STATUS: `BLOCKED`" in text
    assert "27/31" in text
    assert "P_02" in text and "P_03" in text and "N_10" in text and "N_15" in text
    # All committed evidence files exist in the intended directory only.
    assert not (audit.DEFAULT_EVIDENCE_DIR / "central_approval.json").exists()


def test_committed_ledger_tsv_matches_recomputed_ledger_and_manifest(committed):
    tsv_path = audit.DEFAULT_EVIDENCE_DIR / "control_recompute_ledger_31.tsv"
    _, rows = audit.parse_tsv(tsv_path.read_bytes(), "control_recompute_ledger_31.tsv")
    assert len(rows) == 31
    assert len({r["control_uid"] for r in rows}) == 31
    assert {r["panel_id"] for r in rows} == set(audit.EXPECTED_PANEL_IDS)
    assert sum(1 for r in rows if r["gate_pass_recomputed"] == "True") == 27
    assert sorted(r["pair_id"] for r in rows if r["gate_pass_recomputed"] == "False") == [
        "N_10", "N_15", "P_02", "P_03",
    ]
    expected_rows = committed["control_ledger"]["rows"]
    assert len(expected_rows) == 31
    assert len({r["control_uid"] for r in expected_rows}) == 31
    panel_hashes = json.loads(
        (audit.DEFAULT_EVIDENCE_DIR / "panel_hashes.json").read_text(encoding="utf-8")
    )
    assert panel_hashes["schema_id"] == "betelgeuze.step11_stage2_5_3.w3.panel_hashes/1.0.0"
    assert panel_hashes["protocol_sha256"] == audit.PROTOCOL_SHA256
    assert set(panel_hashes["source_commits"]) == {
        "w2_old", "w2_followup", "w2_fresh", "w2_fresh_prereg",
    }
    assert set(panel_hashes["panel_hashes"]) == set(audit.EXPECTED_PANEL_IDS)
    assert panel_hashes["manifest_sha256"] == "ff509d1386a67d6bb60b6590172979acf1ace1737d690270b8c232df3d91cb70"
    # verify-only CLI accepts the committed evidence.
    out = subprocess.check_output(
        [sys.executable, str(MODULE_DIR / "step11_stage2_5_3_w3_audit.py"), "--verify-only"]
    ).decode()
    parsed = json.loads(out)
    assert parsed["status"] == "READY_FOR_CENTRAL_REVIEW"
    assert parsed["real_data_gate_status"] == "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL"


def test_verify_committed_evidence_detects_tamper(tmp_path):
    src = audit.DEFAULT_EVIDENCE_DIR
    dst = tmp_path / "w3"
    shutil.copytree(src, dst)
    tsv = dst / "control_recompute_ledger_31.tsv"
    tsv.write_bytes(tsv.read_bytes() + b"\n")
    with pytest.raises(audit.AuditError, match="ledger TSV SHA mismatch"):
        audit.verify_committed_evidence(dst)

    # Also detect tampered non-sealing guard / approval in JSON.
    shutil.rmtree(dst)
    shutil.copytree(src, dst)
    jp = dst / "three_panel_control_audit.json"
    obj = json.loads(jp.read_text(encoding="utf-8"))
    obj["non_sealing_guards"]["G4_STATUS"] = "READY"
    jp.write_text(json.dumps(obj, indent=2), encoding="utf-8")
    with pytest.raises(audit.AuditError, match="non-sealing guards altered"):
        audit.verify_committed_evidence(dst)
