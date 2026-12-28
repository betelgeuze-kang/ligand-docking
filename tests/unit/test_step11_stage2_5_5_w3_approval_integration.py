#!/usr/bin/env python3
"""Four-panel approval integration and adversarial tamper tests for Stage 2.5.5 W3."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

MODULE_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "docking_search_v2"
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

import step11_stage2_5_5_w3_audit as audit  # noqa: E402


@pytest.fixture(scope="module")
def production_dataset() -> dict:
    return audit.build_unified_dataset()["dataset"]


@pytest.fixture(scope="module")
def synthetic_fixture() -> dict:
    return audit.build_synthetic_positive_fixture_48()


def _write_json(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, indent=2, sort_keys=True), encoding="utf-8")


def _copy_committed_evidence(tmp_path: Path) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "evidence.json"
    path.write_bytes(audit.COMMITTED_EVIDENCE_JSON_S255.read_bytes())
    return path


def test_production_dataset_preserves_failures_and_panels(production_dataset):
    summary = audit.validate_unified_dataset(production_dataset)
    assert summary["synthetic"] is False
    assert summary["total_pairs"] == 48
    assert summary["pass_pairs"] == 40
    assert summary["fail_pairs"] == 8
    assert summary["failure_pair_ids"] == ["A_01", "A_02", "N_03", "N_10", "N_15", "P_02", "P_03", "S_03"]
    assert summary["failure_composite_keys"] == audit.EXPECTED_COMBINED_FAILURE_KEYS
    assert dict(summary["panel_counts"]) == audit.EXPECTED_PANEL_COUNTS
    assert production_dataset["old31_summary"]["fail_pairs"] == 4
    assert production_dataset["old31_summary"]["failure_ids"] == ["N_10", "N_15", "P_02", "P_03"]
    assert production_dataset["new17_summary"]["fail_pairs"] == 4
    assert production_dataset["new17_summary"]["failure_ids"] == ["A_01", "A_02", "N_03", "S_03"]
    assert production_dataset["new17_summary"]["positions"] == 96
    assert production_dataset["new17_summary"]["selected_positions"] == 89
    assert len(production_dataset["position_ledger_export"]) == 96
    assert production_dataset["controls_pass"] is False


def test_production_dataset_tamper_duplicate_swap_missing_version_fails_closed(production_dataset):
    # Duplicate composite key / missing row.
    ds = copy.deepcopy(production_dataset)
    ds["ledger_export"][1] = copy.deepcopy(ds["ledger_export"][0])
    ds["ledger_canonical_sha256"] = audit.canonical_sha256(ds["ledger_export"])
    with pytest.raises(audit.AuditError):
        audit.validate_unified_dataset(ds)

    ds = copy.deepcopy(production_dataset)
    ds["ledger_export"] = ds["ledger_export"][:-1]
    with pytest.raises(audit.AuditError):
        audit.validate_unified_dataset(ds)

    # Swapped panel metadata.
    ds = copy.deepcopy(production_dataset)
    row = next(r for r in ds["ledger_export"] if r["pair_id"] == "A_01")
    row["query_pdb"], row["reference_pdb"] = row["reference_pdb"], row["query_pdb"]
    with pytest.raises(audit.AuditError):
        audit.validate_unified_dataset(ds)

    # Mixed protocol version / commit / panel hash.
    ds = copy.deepcopy(production_dataset)
    ds["protocol_version"] = "stage2_5_4.W3.old_version"
    with pytest.raises(audit.AuditError):
        audit.validate_unified_dataset(ds)

    ds = copy.deepcopy(production_dataset)
    ds["source_commits"]["w2_new17_submission"] = "0" * 40
    with pytest.raises(audit.AuditError):
        audit.validate_unified_dataset(ds)

    ds = copy.deepcopy(production_dataset)
    ds["panel_hashes"][audit.NEW17_PANEL_ID]["source_results_sha256"] = "0" * 64
    with pytest.raises(audit.AuditError):
        audit.validate_unified_dataset(ds)

    # Failure deletion cannot make production controls pass.
    ds = copy.deepcopy(production_dataset)
    row = next(r for r in ds["ledger_export"] if r["pair_id"] == "N_15")
    row["gate_pass_recomputed"] = True
    row["failure_class"] = "NONE"
    with pytest.raises(audit.AuditError):
        audit.validate_unified_dataset(ds)


def test_production_real_gate_remains_blocked_without_and_with_bundle(production_dataset):
    gate = audit.evaluate_unified_approval_gate(production_dataset)
    assert gate["approved"] is False
    assert gate["approval_granted"] is False
    assert gate["new_criterion_application_authorized"] is False
    assert gate["status"] == "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL"
    assert gate["sealing_or_gate_mutation_allowed"] is False
    assert gate["final_sealing_allowed"] is False
    assert gate["r4_1_entry_authorized"] is False
    assert "ACTUAL_CONTROL_FAILURES" in " ".join(gate["blockers"])

    bundle = audit.build_unified_approval_bundle(
        production_dataset,
        approval_id="approval-prod-test",
        single_use_nonce="nonce-prod-test",
        issued_by="central_reviewer",
    )
    gate_with_bundle = audit.evaluate_unified_approval_gate(
        production_dataset,
        bundle["approval_bundle"],
        trusted_anchor=bundle["trusted_anchor"],
    )
    assert gate_with_bundle["approved"] is False
    assert gate_with_bundle["status"] == "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL"
    assert gate_with_bundle["new_criterion_application_authorized"] is False


def test_synthetic_positive_fixture_success_path_is_isolated_and_non_sealing(synthetic_fixture):
    assert synthetic_fixture["origin_marker"] == audit.SYNTHETIC_ORIGIN_MARKER
    assert synthetic_fixture["synthetic_fixture_isolated"] is True
    ds = synthetic_fixture["dataset"]
    summary = audit.validate_unified_dataset(ds)
    assert summary["synthetic"] is True
    assert summary["total_pairs"] == 48 and summary["pass_pairs"] == 48 and summary["fail_pairs"] == 0
    assert ds["controls_pass"] is True

    gate = synthetic_fixture["positive_gate"]
    assert gate["approved"] is True
    assert gate["status"] == "APPROVED_FOR_REVIEW_ONLY"
    assert gate["approval_for_review_only"] is True
    assert gate["sealing_or_gate_mutation_allowed"] is False
    assert gate["final_sealing_allowed"] is False
    assert gate["r4_1_entry_authorized"] is False
    assert gate["new_criterion_application_authorized"] is True

    # The same synthetic positive bundle is rejected unless explicitly isolated.
    bundle = synthetic_fixture["approval_bundle"]
    anchor = synthetic_fixture["trusted_anchor"]
    rejected = audit.evaluate_unified_approval_gate(ds, bundle, trusted_anchor=anchor, allow_synthetic=False)
    assert rejected["approved"] is False
    assert rejected["status"] == "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION"
    assert synthetic_fixture["production_rejection_gate"]["status"] == "BLOCKED_SYNTHETIC_EVIDENCE_REJECTED_IN_PRODUCTION"

    # Missing approval fails closed even on synthetic data.
    missing = audit.evaluate_unified_approval_gate(ds, None, allow_synthetic=True)
    assert missing["approved"] is False
    assert missing["status"] == "BLOCKED_MISSING_CENTRAL_APPROVAL_BUNDLE"


def test_synthetic_positive_bundle_success_replay_and_consumption(synthetic_fixture, tmp_path):
    ds = synthetic_fixture["dataset"]
    bundle = synthetic_fixture["approval_bundle"]
    anchor = synthetic_fixture["trusted_anchor"]
    used: set[str] = set()
    first = audit.evaluate_unified_approval_gate(
        ds, bundle, trusted_anchor=anchor, allow_synthetic=True,
        used_nonces=used, consume_approval=True,
    )
    assert first["approved"] is True
    assert first["consumed_in_ledger"] is True
    assert bundle["approval_id"] in used and bundle["single_use_nonce"] in used

    replay = audit.evaluate_unified_approval_gate(
        ds, bundle, trusted_anchor=anchor, allow_synthetic=True, used_nonces=used,
    )
    assert replay["approved"] is False
    assert "APPROVAL_REUSE_REJECTED" in replay["blockers"]
    assert replay["tampering_or_mismatch_detected"] is True

    ledger = tmp_path / "nonce_ledger.json"
    consumed = audit.evaluate_unified_approval_gate(
        ds, bundle, trusted_anchor=anchor, allow_synthetic=True, ledger_path=ledger, consume_approval=True,
    )
    assert consumed["approved"] is True
    assert ledger.is_file()
    replay2 = audit.evaluate_unified_approval_gate(
        ds, bundle, trusted_anchor=anchor, allow_synthetic=True, ledger_path=ledger,
    )
    assert replay2["approved"] is False
    assert "APPROVAL_REUSE_REJECTED" in replay2["blockers"]


def test_approval_bundle_boolean_scope_tamper_and_anchor_mismatch_blocked(synthetic_fixture):
    ds = synthetic_fixture["dataset"]
    good_bundle = synthetic_fixture["approval_bundle"]
    good_anchor = synthetic_fixture["trusted_anchor"]

    # Tampered field without reattestation.
    tampered = copy.deepcopy(good_bundle)
    tampered["protocol_sha256"] = "0" * 64
    res = audit.evaluate_unified_approval_gate(ds, tampered, trusted_anchor=good_anchor, allow_synthetic=True)
    assert res["approved"] is False
    assert res["status"] == "BLOCKED_APPROVAL_VERIFICATION_FAILED"

    # Booleans-only / missing binding evidence.
    booleans = {"approved": True, "approval_granted": True, "new_criterion_application_authorized": True}
    res = audit.evaluate_unified_approval_gate(ds, booleans, trusted_anchor=good_anchor, allow_synthetic=True)
    assert res["approved"] is False
    assert "APPROVAL_BUNDLE_BOOLEANS_ONLY_OR_INCOMPLETE" in res["blockers"]

    # Scope widening: sealing allowed must fail closed.
    scope = copy.deepcopy(good_bundle)
    scope["approval_scope"]["allows_sealing"] = True
    scope["attestation"]["body_sha256"] = audit.canonical_sha256(
        {k: v for k, v in scope.items() if k != "attestation"}
    )
    res = audit.evaluate_unified_approval_gate(ds, scope, trusted_anchor=good_anchor, allow_synthetic=True)
    assert res["approved"] is False
    assert "NON_SEALING_SCOPE_VIOLATION" in res["blockers"]

    # Reattested body for another approval_id but stale trusted anchor.
    rebound = copy.deepcopy(good_bundle)
    rebound["approval_id"] = "forged-approval"
    rebound["attestation"]["body_sha256"] = audit.canonical_sha256(
        {k: v for k, v in rebound.items() if k != "attestation"}
    )
    res = audit.evaluate_unified_approval_gate(ds, rebound, trusted_anchor=good_anchor, allow_synthetic=True)
    assert res["approved"] is False
    assert "TRUSTED_ANCHOR_MISMATCH_OR_REBOUND_TO_WRONG_DATA" in res["blockers"]

    # Missing trusted anchor must fail.
    res = audit.evaluate_unified_approval_gate(ds, good_bundle, trusted_anchor=None, allow_synthetic=True)
    assert res["approved"] is False
    assert "TRUSTED_ANCHOR_MISSING" in res["blockers"]

    # Production issuer cannot approve synthetic fixture.
    wrong_issuer = audit.build_unified_approval_bundle(
        ds,
        approval_id="prod-issuer-for-synthetic",
        single_use_nonce="nonce-prod-issuer",
        issued_by="central_reviewer",
    )
    res = audit.evaluate_unified_approval_gate(
        ds, wrong_issuer["approval_bundle"], trusted_anchor=wrong_issuer["trusted_anchor"], allow_synthetic=True,
    )
    assert res["approved"] is False
    assert "SYNTHETIC_DATASET_REQUIRES_ISOLATED_SYNTHETIC_ISSUER" in res["blockers"]


def test_approval_gate_rejects_tampered_synthetic_dataset(synthetic_fixture):
    ds = copy.deepcopy(synthetic_fixture["dataset"])
    row = next(r for r in ds["ledger_export"] if r["pair_id"] == "P_01")
    row["gate_pass_recomputed"] = False
    row["failure_class"] = "ACTUAL_CONTROL_FAILURE"
    result = audit.evaluate_unified_approval_gate(
        ds,
        synthetic_fixture["approval_bundle"],
        trusted_anchor=synthetic_fixture["trusted_anchor"],
        allow_synthetic=True,
    )
    assert result["approved"] is False
    assert result["status"] == "BLOCKED_DATASET_VERIFICATION_FAILED"
    assert result["tampering_or_mismatch_detected"] is True


def test_verify_committed_evidence_tamper_cases_fail_closed(tmp_path):
    # Approved status forged.
    path = _copy_committed_evidence(tmp_path / "status")
    obj = json.loads(path.read_text(encoding="utf-8"))
    obj["production_approval_gate"]["approved"] = True
    obj["status"] = "APPROVED_FOR_REVIEW_ONLY"
    _write_json(path, obj)
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(path, check_raw=False)

    # Hash zeroed.
    path = _copy_committed_evidence(tmp_path / "hash")
    obj = json.loads(path.read_text(encoding="utf-8"))
    obj["protocol_sha256"] = "0" * 64
    obj["ledger_canonical_sha256"] = "0" * 64
    _write_json(path, obj)
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(path, check_raw=False)

    # Manifest tamper.
    path = _copy_committed_evidence(tmp_path / "manifest")
    obj = json.loads(path.read_text(encoding="utf-8"))
    obj["manifest"]["local_files"][0]["size"] += 1
    obj["manifest_sha256"] = audit.canonical_sha256(obj["manifest"])
    _write_json(path, obj)
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(path, check_raw=False)

    # Failure set tamper.
    path = _copy_committed_evidence(tmp_path / "failure")
    obj = json.loads(path.read_text(encoding="utf-8"))
    obj["actual_control_failure_ids"] = []
    obj["combined_summary"]["fail_pairs"] = 0
    _write_json(path, obj)
    with pytest.raises(audit.AuditError):
        audit.verify_committed_evidence(path, check_raw=False)


def test_evidence_values_match_raw_and_hold_blocked_status():
    evidence = json.loads(audit.COMMITTED_EVIDENCE_JSON_S255.read_text(encoding="utf-8"))
    assert evidence["status"] == "BLOCKED_ACTUAL_CONTROL_FAILURES_AND_MISSING_CENTRAL_APPROVAL"
    assert evidence["approval_status"] == "BLOCKED"
    assert evidence["production_approval_gate"]["approved"] is False
    assert evidence["production_approval_gate"]["new_criterion_application_authorized"] is False
    assert evidence["production_approval_gate"]["final_sealing_allowed"] is False
    assert evidence["production_approval_gate"]["r4_1_entry_authorized"] is False
    assert evidence["synthetic_fixture_isolated"] is True
    assert evidence["production_dataset_contains_synthetic_rows"] is False
    assert evidence["synthetic_approval_gate_checks_isolated"] is True
    assert evidence["old31_approval_status"]["approved"] is False
    assert evidence["new17_actual_priority_status"] == (
        "ACTUAL_17_PAIR_PRIORITY_SEPARATE_FROM_OLD31_APPROVAL"
    )
    priority_rows = evidence["new17_actual_priority_table"]
    assert len(priority_rows) == 17
    assert sum(1 for r in priority_rows if r["gate_pass_recomputed"]) == 13
    assert sum(1 for r in priority_rows if not r["gate_pass_recomputed"]) == 4
    assert evidence["ambiguity_controls"]["present"] == 0
    assert evidence["ambiguity_controls"]["required"] == 2
    guards = evidence["non_sealing_guards"]
    assert guards["G4_STATUS"] == "BLOCKED"
    assert guards["G6_STATUS"] == "BLOCKED"
    assert guards["STAGE2_TRAINING_AUTHORIZED"] is False
    assert guards["vault_sealed"] is False
    assert guards["official_K"] == 101
    assert all(v is False for v in guards["claim_flags"].values())
    assert evidence["w3_invariants"]["official_K_preserved"] == 101
    assert evidence["w3_invariants"]["four_hp7_unknown_preserved"] is True
    assert evidence["w3_invariants"]["counts"]["roster"] == 293
    assert evidence["w3_invariants"]["counts"]["corrected_clear_198"] == 198
    assert evidence["w3_invariants"]["counts"]["structural_pb_pass"] == 82
    assert evidence["w3_invariants"]["counts"]["corrected_clear_and_pb_pass_37"] == 37
