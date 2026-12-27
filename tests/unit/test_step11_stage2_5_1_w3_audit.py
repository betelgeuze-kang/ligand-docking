from __future__ import annotations

import copy
import csv
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_DIR = ROOT / "benchmarks" / "docking_search_v2"
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

import step11_stage2_5_1_w3_audit as audit  # noqa: E402


@pytest.fixture(scope="module")
def real_w2_bundle():
    return audit.load_w2_evidence()


@pytest.fixture(scope="module")
def roster_ids():
    return audit._verify_prior_inputs()["roster_ids"]


def _assert_fails_closed(callable_obj, *args, **kwargs):
    with pytest.raises(audit.ApprovalGateError) as exc:
        callable_obj(*args, **kwargs)
    assert isinstance(exc.value, RuntimeError)
    return str(exc.value)


def _tsv_bytes(rows: list[dict[str, str]]) -> bytes:
    assert rows
    fieldnames = list(rows[0].keys())
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, fieldnames=fieldnames, delimiter="\t", lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _replace_bundle_file(
    bundle: dict, name: str, payload: bytes, sha: str | None = None
) -> None:
    item = dict(bundle["files"][name])
    item["payload"] = payload
    item["sha256"] = sha or audit.sha256_bytes(payload)
    bundle["files"][name] = item


def _synthetic_passing_bundle_and_policy(real_w2: dict) -> tuple[dict, dict]:
    """Synthetic test-only W2 bundle with all 13 controls passing.

    This is built only inside a unit test, never in production evidence, and
    proves the positive path exists without issuing or mutating any real
    approval or changing the real W2 failure result.
    """

    bundle = copy.deepcopy(real_w2)
    controls = list(csv.DictReader(io.StringIO(
        bundle["files"]["pocket_controls.tsv"]["payload"].decode("utf-8")
    ), delimiter="\t"))
    for row in controls:
        if row["pair_id"] == "P_02":
            row["observed_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            row["expected_match"] = "1"
            row["gate_pass"] = "1"
            row["primary_pocket_overlap"] = "0.800000"
            row["domain_structurally_supported"] = "1"
        elif row["pair_id"] == "P_03":
            row["observed_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            row["expected_match"] = "1"
            row["gate_pass"] = "1"
            row["ca_rmsd_angstrom"] = "3.094668"
            row["primary_pocket_overlap"] = "0.885350"
            row["domain_structurally_supported"] = "1"
    new_controls_payload = _tsv_bytes(controls)
    controls_sha = audit.sha256_bytes(new_controls_payload)
    _replace_bundle_file(bundle, "pocket_controls.tsv", new_controls_payload)

    summary = copy.deepcopy(bundle["summary"])
    panel = summary["control_panel"]
    panel["n_gate_pass"] = 13
    panel["panel_gate_pass"] = True
    panel["by_group"]["positive_homolog"]["successes"] = 6
    panel["by_group"]["positive_homolog"]["call_counts"] = {
        "SUPPORTED_DOMAIN_POCKET_OVERLAP": 6
    }
    for row in summary.get("control_rows", []):
        if row.get("pair_id") in ("P_02", "P_03"):
            row["observed_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
            row["expected_match"] = True
            row["gate_pass"] = True
    summary["output_hashes"]["pocket_controls.tsv"] = controls_sha
    summary_payload = json.dumps(summary, indent=2, sort_keys=True).encode("utf-8")
    _replace_bundle_file(bundle, "pocket_audit_summary.json", summary_payload)
    bundle["summary"] = summary
    bundle["controls"] = controls
    bundle["source_kind"] = "git_object"
    bundle["source_commit"] = "synthetic-positive-w2-test-only"
    bundle["bundle_sha256"] = audit.sha256_text("synthetic-positive-w2-bundle")

    policy = copy.deepcopy(audit.DEFAULT_POLICY)
    policy.update(
        {
            "controls_passed": 13,
            "controls_failed_ids": [],
            "panel_gate_pass": True,
            "w2_expected_hashes": {},
            "w2_commit": "synthetic-positive-w2-test-only",
            "require_controls_pass_for_authorization": True,
            "require_central_anchor": True,
        }
    )
    return bundle, policy


def _approval_payload(
    policy: dict, bundle: dict, **overrides
) -> dict:
    payload = {
        "schema_id": "betelgeuze.step11_stage2_5_1.w3_central_approval/1.0.0",
        "approval_source": "CENTRAL_INDEPENDENT_REVIEW",
        "protocol_sha256": policy["protocol_sha256"],
        "target_set_sha256": policy["target_set_sha256"],
        "w2_evidence_bundle_sha256": bundle["bundle_sha256"],
        "w2_commit": policy["w2_commit"],
        "controls_pass": True,
        "pocket_verification_pass": True,
        "central_approval_received": True,
        "new_criterion_application_authorized": True,
        "non_sealing": True,
        "training_authorized": False,
        "sealing_authorized": False,
        "approval_id": "TEST-SYNTHETIC-APPROVAL-1",
        "nonce": "test-synthetic-nonce-1",
        "issued_at_utc": "2026-12-27T14:42:00Z",
        "scope": "unit-test synthetic positive path only",
    }
    payload.update(overrides)
    return payload


def test_zero_torch_import_and_no_sealing_side_effects():
    code = (
        "import sys; sys.modules['torch'] = None; "
        "sys.path.insert(0, %r); "
        "import step11_stage2_5_1_w3_audit as m; "
        "assert sys.modules['torch'] is None; "
        "print(m.DEFAULT_POLICY['controls_passed'], m.DEFAULT_POLICY['panel_gate_pass'])"
    ) % str(MODULE_DIR)
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    out = subprocess.check_output(
        [sys.executable, "-c", code], text=True, env=env, timeout=60
    )
    assert out.strip() == "11 False"


def test_real_w2_controls_fail_and_cannot_authorize(real_w2_bundle, roster_ids, tmp_path):
    result = audit.audit_w2_evidence(real_w2_bundle)
    assert result["controls"]["n_total"] == 13
    assert result["controls"]["n_pass"] == 11
    assert result["controls"]["failure_ids"] == ["P_02", "P_03"]
    assert result["controls_pass"] is False
    assert result["failure_reason"] == "W2_CONTROLS_FAILED_P_02_P_03"
    reasons = {row["pair_id"]: row for row in result["controls"]["failures"]}
    assert reasons["P_02"]["recomputed_observed_call"] == "PARTIAL_DOMAIN_POCKET_OVERLAP"
    assert reasons["P_03"]["recomputed_observed_call"] == "INDETERMINATE_WEAK_DOMAIN_POCKET"
    gate = audit.evaluate_central_approval_gate(
        roster_ids,
        real_w2_bundle,
        central_approval_path=tmp_path / "missing.json",
        trusted_central_approval_sha256="0" * 64,
    )
    assert gate["status"] == "BLOCKED_CENTRAL_APPROVAL_OR_W2_CONTROLS_GATE"
    assert gate["new_criterion_application_authorized"] is False
    assert gate["central_approval_received"] is False
    assert "W2 controls did not pass" in gate["blocked_reason"]


@pytest.mark.parametrize(
    "mutation",
    [
        "missing_file",
        "file_sha",
        "summary_count",
        "control_tsv_observed",
        "control_tsv_metrics",
        "hit_call",
        "case_call",
        "cluster_count",
    ],
)
def test_w2_tamper_variants_fail_closed(real_w2_bundle, mutation):
    bundle = copy.deepcopy(real_w2_bundle)
    if mutation == "missing_file":
        del bundle["files"]["pocket_controls.tsv"]
    elif mutation == "file_sha":
        bundle["files"]["pocket_controls.tsv"]["sha256"] = "0" * 64
    elif mutation == "summary_count":
        bundle["summary"]["control_panel"]["n_gate_pass"] = 13
    elif mutation == "control_tsv_observed":
        bundle["controls"][1]["observed_call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
        bundle["controls"][1]["expected_match"] = "1"
        bundle["controls"][1]["gate_pass"] = "1"
    elif mutation == "control_tsv_metrics":
        bundle["controls"][1]["primary_pocket_overlap"] = "0.800000"
    elif mutation == "hit_call":
        bundle["hits"][0]["call"] = "SUPPORTED_DOMAIN_POCKET_OVERLAP"
    elif mutation == "case_call":
        bundle["cases"][0]["case_call"] = "SUPPORTED_OVERLAP"
    elif mutation == "cluster_count":
        bundle["clusters"][0]["primary_cluster_loses_all_members"] = "0"
    _assert_fails_closed(audit.audit_w2_evidence, bundle)


def test_w2_commit_and_missing_bundle_fail_closed(real_w2_bundle):
    bundle = copy.deepcopy(real_w2_bundle)
    bundle["source_commit"] = "0" * 40
    _assert_fails_closed(audit.audit_w2_evidence, bundle)
    _assert_fails_closed(audit.load_w2_evidence, w2_evidence_dir=Path("/nonexistent"))


def test_duplicate_targets_and_missing_anchor_fail_closed(real_w2_bundle, roster_ids):
    duplicated = [roster_ids[0]] + list(roster_ids)
    _assert_fails_closed(
        audit.verify_central_approval_bundle,
        duplicated,
        real_w2_bundle,
        central_approval_path="/nonexistent",
        trusted_central_approval_sha256="0" * 64,
    )


def test_booleans_only_and_tampered_approval_fail_closed(
    real_w2_bundle, roster_ids, tmp_path
):
    # Booleans-only JSON is never sufficient even if its six flags are true.
    bools_only = tmp_path / "bools_only.json"
    bools_payload = {
        "controls_complete": True,
        "controls_pass": True,
        "pocket_verification_complete": True,
        "pocket_verification_pass": True,
        "central_approval_received": True,
        "new_criterion_application_authorized": True,
    }
    bools_only.write_text(json.dumps(bools_payload), encoding="utf-8")
    gate = audit.evaluate_central_approval_gate(
        roster_ids,
        real_w2_bundle,
        central_approval_path=bools_only,
        trusted_central_approval_sha256=audit.sha256_file(bools_only),
    )
    assert gate["new_criterion_application_authorized"] is False
    assert gate["central_approval_received"] is False

    bundle, policy = _synthetic_passing_bundle_and_policy(real_w2_bundle)
    approval = _approval_payload(policy, bundle)
    approval_file = tmp_path / "approval.json"
    approval_file.write_text(json.dumps(approval), encoding="utf-8")
    anchor = audit.sha256_file(approval_file)
    _assert_fails_closed(
        audit.verify_central_approval_bundle,
        roster_ids,
        bundle,
        policy=policy,
        central_approval_path=bools_only,
        trusted_central_approval_sha256=audit.sha256_file(bools_only),
    )
    # Tampering the anchored file after computing its trusted digest fails.
    approval_file.write_text(json.dumps(approval), encoding="utf-8")
    _assert_fails_closed(
        audit.verify_central_approval_bundle,
        roster_ids,
        bundle,
        policy=policy,
        central_approval_path=approval_file,
        trusted_central_approval_sha256="0" * 64,
    )
    assert anchor != "0" * 64


def test_synthetic_positive_approval_contract_and_replay_fail_closed(
    real_w2_bundle, roster_ids, tmp_path
):
    bundle, policy = _synthetic_passing_bundle_and_policy(real_w2_bundle)
    approval_file = tmp_path / "approval.json"
    approval_file.write_text(
        json.dumps(_approval_payload(policy, bundle)), encoding="utf-8"
    )
    anchor = audit.sha256_file(approval_file)
    _assert_fails_closed(
        audit.verify_central_approval_bundle,
        roster_ids,
        bundle,
        policy=policy,
        central_approval_path=tmp_path / "absent_approval.json",
        trusted_central_approval_sha256=anchor,
    )
    ledger = tmp_path / "ledger.json"
    result = audit.verify_central_approval_bundle(
        roster_ids,
        bundle,
        policy=policy,
        central_approval_path=approval_file,
        trusted_central_approval_sha256=anchor,
        ledger_path=ledger,
        consume_approval=True,
    )
    assert result["status"] == "READY_FOR_CENTRAL_APPROVED_NEW_CRITERION_APPLICATION"
    assert result["new_criterion_application_authorized"] is True
    assert result["central_approval_received"] is True
    assert result["non_sealing"] is True
    assert result["training_authorized"] is False
    assert result["sealing_authorized"] is False
    assert result["consumed_in_ledger"] is True
    assert ledger.is_file()

    # Reusing the same approval ID/nonce is rejected.
    _assert_fails_closed(
        audit.verify_central_approval_bundle,
        roster_ids,
        bundle,
        policy=policy,
        central_approval_path=approval_file,
        trusted_central_approval_sha256=anchor,
        ledger_path=ledger,
        consume_approval=True,
    )
    # Any mismatch in protocol, target, bundle, commit, or sealing fields fails.
    for mutate in (
        {"protocol_sha256": "0" * 64},
        {"target_set_sha256": "0" * 64},
        {"w2_evidence_bundle_sha256": "0" * 64},
        {"w2_commit": "wrong-commit"},
        {"training_authorized": True},
        {"sealing_authorized": True},
        {"new_criterion_application_authorized": False},
        {"approval_id": ""},
        {"issued_at_utc": "not-a-date"},
        {"scope": "   "},
    ):
        payload = _approval_payload(policy, bundle, **mutate)
        bad = tmp_path / f"bad_{len(list(tmp_path.glob('bad_*.json')))}.json"
        bad.write_text(json.dumps(payload), encoding="utf-8")
        _assert_fails_closed(
            audit.verify_central_approval_bundle,
            roster_ids,
            bundle,
            policy=policy,
            central_approval_path=bad,
            trusted_central_approval_sha256=audit.sha256_file(bad),
        )


def test_approval_schema_rejects_missing_fields_and_wrong_source(
    real_w2_bundle, roster_ids, tmp_path
):
    bundle, policy = _synthetic_passing_bundle_and_policy(real_w2_bundle)
    for overrides in (
        {"approval_source": "WORKER_SELF_APPROVAL"},
        {"schema_id": "wrong"},
        {"controls_pass": False},
        {"pocket_verification_pass": False},
        {"central_approval_received": False},
        {"nonce": ""},
    ):
        payload = _approval_payload(policy, bundle, **overrides)
        path = tmp_path / "bad_schema.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        _assert_fails_closed(
            audit.verify_central_approval_bundle,
            roster_ids,
            bundle,
            policy=policy,
            central_approval_path=path,
            trusted_central_approval_sha256=audit.sha256_file(path),
        )


def test_p1_roster_4hp7_and_worker_fail_closed(tmp_path):
    prior = audit._verify_prior_inputs()
    assert len(prior["roster_ids"]) == 293
    assert len(set(prior["roster_ids"])) == 293
    assert "4HP7" not in set(prior["roster_ids"])

    # Missing coordinate / wrong digest never becomes a pass.
    missing = audit._structural_pb_worker(
        {
            "pdb_id": "2WPN",
            "cif_path": tmp_path / "missing.cif.gz",
            "sha256_gz": "0" * 64,
            "ccd": "SBY",
            "ligand": {},
            "tmp_dir": str(tmp_path / "tmp"),
        }
    )
    assert missing["coordinate_integrity_ok"] is False
    assert missing["crystallography"]["status"] == "reject"
    assert "worker_error" in missing
    corrupt = tmp_path / "corrupt.cif.gz"
    corrupt.write_bytes(b"not-a-real-cif")
    bad_sha = audit._structural_pb_worker(
        {
            "pdb_id": "2WPN",
            "cif_path": corrupt,
            "sha256_gz": "0" * 64,
            "ccd": "SBY",
            "ligand": {},
            "tmp_dir": str(tmp_path / "tmp"),
        }
    )
    assert bad_sha["coordinate_integrity_ok"] is False
    assert "coordinate_sha256_mismatch" in bad_sha["worker_error"]


def test_committed_stage251_evidence_is_non_sealing_and_separates_counts():
    evidence_path = (
        ROOT
        / "benchmarks"
        / "docking_search_v2"
        / "evidence"
        / "step11_stage2_5_1"
        / "w3"
        / "central_and_structure_audit.json"
    )
    if not evidence_path.is_file():
        pytest.skip("Stage 2.5.1 evidence not generated yet")
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert evidence["status"].startswith("BLOCKED")
    assert evidence["central_approval_status"]["new_criterion_application_authorized"] is False
    assert evidence["central_approval_status"]["central_approval_received"] is False
    assert evidence["w2_controls_and_pockets_gate"]["controls_recomputed"]["n_pass"] == 11
    assert evidence["w2_controls_and_pockets_gate"]["controls_recomputed"]["failure_ids"] == [
        "P_02",
        "P_03",
    ]
    structural = evidence["structural_pb_audit"]
    assert structural["denominator"] == 293
    assert structural["coordinate_present_count"] == 293
    assert structural["all_293_accounted"] is True
    assert structural["structural_pb_pass_count"] == structural["posebusters_pass_count"]
    pb_status = structural["posebusters_status_counts"]
    assert pb_status["pass"] == structural["structural_pb_pass_count"]
    assert sum(pb_status.values()) == 293
    assert evidence["post_structural_diagnostic"]["official_K_changed"] is False
    assert evidence["post_structural_diagnostic"]["new_pocket_criterion_applied"] is False
    sensitivity = evidence["post_structural_diagnostic"][
        "post_structural_sequence_cluster_sensitivity"
    ]
    assert sensitivity["status"] == "COMPUTED_DIAGNOSTIC_ONLY"
    assert sensitivity["structural_pass_early_count"] == 82
    assert sensitivity["baseline_573_structure_clusters"] == 197
    assert sensitivity["combined_573_plus_structural_pass_early_clusters"] == 228
    assert evidence["post_structural_diagnostic"]["prior_preliminary_sequence_only"][
        "combined_573_plus_293_structure_clusters"
    ] == 303
    assert evidence["r41_readiness"]["status"] == "BLOCKED"
    assert evidence["r41_readiness"]["STAGE2_TRAINING_AUTHORIZED"] is False
    guards = evidence["non_sealing_guards"]
    assert guards["locked_v1_exists"] is False
    assert guards["vault_sealed"] is False
    assert guards["STAGE2_TRAINING_AUTHORIZED"] is False
    assert guards["G4_STATUS"] == "BLOCKED"
    assert guards["G6_STATUS"] == "BLOCKED"
    assert all(value is False for value in guards["claim_flags"].values())


def test_prior_clear_requires_three_explicit_false_flags_and_excludes_short_hold():
    base = {
        "diagnostic_sequence_exclusion": False,
        "diagnostic_short_hold": True,
        "diagnostic_ligand_exclusion": False,
    }
    flags = audit._prior_clear_flags(base, base, "3AJK")
    assert flags["diagnostic_short_hold"] is True
    # Legacy formula (only sequence+ligand) wrongly returned True for 21 rows.
    assert not (
        (not flags["diagnostic_sequence_exclusion"])
        and (not flags["diagnostic_short_hold"])
        and (not flags["diagnostic_ligand_exclusion"])
    )
    missing = {
        "diagnostic_sequence_exclusion": False,
        "diagnostic_ligand_exclusion": False,
    }
    with pytest.raises(audit.ApprovalGateError):
        audit._prior_clear_flags(missing, missing, "3AJK")
    invalid = dict(base, diagnostic_short_hold="maybe")
    with pytest.raises(audit.ApprovalGateError):
        audit._prior_clear_flags(invalid, invalid, "3AJK")


def test_prior_clear_ledger_rejects_duplicate_missing_and_inconsistent_flags():
    prior = audit._verify_prior_inputs()
    evidence = prior["evidence"]
    roster_rows = prior["roster_rows"]
    rows, flags = audit._validate_prior_clear_ledger(evidence, roster_rows)
    assert len(rows) == 293 and len(flags) == 293
    assert flags["3AJK"]["diagnostic_short_hold"] is True
    assert flags["3AJK"]["diagnostic_sequence_exclusion"] is False
    assert flags["3AJK"]["diagnostic_ligand_exclusion"] is False

    duplicate = copy.deepcopy(evidence)
    duplicate["candidate_results"][1]["pdb_id"] = duplicate[
        "candidate_results"
    ][0]["pdb_id"]
    with pytest.raises(audit.ApprovalGateError):
        audit._validate_prior_clear_ledger(duplicate, roster_rows)

    missing = copy.deepcopy(evidence)
    missing["candidate_results"].pop()
    with pytest.raises(audit.ApprovalGateError):
        audit._validate_prior_clear_ledger(missing, roster_rows)

    bad_flag = copy.deepcopy(evidence)
    for row in bad_flag["candidate_results"]:
        if row["pdb_id"] == "3AJK":
            row.pop("diagnostic_short_hold")
    with pytest.raises(audit.ApprovalGateError):
        audit._validate_prior_clear_ledger(bad_flag, roster_rows)

    bad_roster = copy.deepcopy(roster_rows)
    bad_roster[0]["diagnostic_short_hold"] = ""
    with pytest.raises(audit.ApprovalGateError):
        audit._validate_prior_clear_ledger(evidence, bad_roster)


def test_corrected_stage252_evidence_counts_dual_w2_and_span_scenarios():
    evidence_path = (
        ROOT
        / "benchmarks"
        / "docking_search_v2"
        / "evidence"
        / "step11_stage2_5_2"
        / "w3"
        / "central_and_structure_audit.json"
    )
    if not evidence_path.is_file():
        pytest.skip("Stage 2.5.2 evidence not generated yet")
    assert evidence_path.stat().st_size < 2 * 1024 * 1024
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    correction = evidence["prior_clear_correction"]
    counts = correction["counts"]
    assert counts["legacy_reported_clear_219"] == 219
    assert counts["corrected_clear_198"] == 198
    assert counts["wrongly_included_21"] == 21
    assert counts["wrongly_included_and_pb_pass_14"] == 14
    assert counts["legacy_reported_clear_and_pb_pass_51"] == 51
    assert counts["corrected_clear_and_pb_pass_37"] == 37
    assert set(
        correction["removed_wrongly_included_structural_pb_pass_ids"]
    ) == {
        "3AJK",
        "3U05",
        "3U08",
        "3U0U",
        "4AGZ",
        "4AH0",
        "4AH1",
        "4BE2",
        "4FXM",
        "4IJ0",
        "4ITD",
        "4NCW",
        "4O5W",
        "4O5X",
    }
    structural = evidence["structural_pb_audit"]
    assert structural["crystallography_pass_count"] == 87
    assert structural["posebusters_pass_count"] == 82
    assert structural["structural_pb_pass_count"] == 82
    assert structural["denominator"] == 293
    assert structural["coordinate_present_count"] == 293
    assert evidence["four_hp7_unknown"]["status"] == "UNKNOWN_NO_POLYMER_SEQUENCE"

    w2 = evidence["w2_controls_and_pockets_gate"]
    p0 = evidence["p0_central_verifier"]
    assert p0["old_w2_controls_passed"] is False
    assert p0["old_w2_control_failure_ids"] == ["P_02", "P_03"]
    assert w2["old_w2_controls_recomputed"]["n_pass"] == 11
    assert p0["followup_w2_controls_passed"] is False
    assert p0["followup_w2_control_failure_ids"] == ["N_10"]
    assert w2["followup_w2_controls_recomputed"]["n_pass"] == 8
    assert w2["followup_w2_controls_recomputed"]["n_total"] == 9
    assert w2["dual_w2_verification"]["hardened_approval_gate"]["approved"] is False
    assert w2["central_approval_received"] is False
    assert w2["new_criterion_application_authorized"] is False

    scenarios = evidence["corrected_span_b_sensitivity"]["scenarios"]
    assert scenarios["baseline_573_only"]["cluster_count"] == 197
    assert scenarios["all_early_293_added"]["cluster_count"] == 303
    assert scenarios["structural_pb_pass_early_added"]["cluster_count"] == 228
    assert scenarios["reported_clear_structural_pb_pass_added"]["cluster_count"] == 215
    assert scenarios["corrected_clear_structural_pb_pass_added"]["cluster_count"] == 212
    assert (
        scenarios["corrected_clear_structural_pb_pass_added"][
            "new_only_cluster_count"
        ]
        == 15
    )
    assert evidence["corrected_span_b_sensitivity"]["official_primary_K_remains"] == 101
    assert evidence["corrected_span_b_sensitivity"]["official_K_changed"] is False
    assert evidence["corrected_span_b_sensitivity"]["new_criterion_applied"] is False

    tsv_path = evidence_path.parent / "early_candidates_293_structure.tsv"
    diff_path = evidence_path.parent / "prior_clear_correction_diff.tsv"
    tsv_rows = list(csv.DictReader(tsv_path.open(encoding="utf-8"), delimiter="\t"))
    diff_rows = list(csv.DictReader(diff_path.open(encoding="utf-8"), delimiter="\t"))
    assert len(tsv_rows) == 293
    assert sum(1 for r in tsv_rows if r["prior_clear_198_corrected"] == "True") == 198
    assert sum(1 for r in tsv_rows if r["prior_clear_198_legacy_reported"] == "True") == 219
    assert sum(1 for r in tsv_rows if r["prior_clear_198"] == "True") == 198
    assert (
        sum(
            1
            for r in tsv_rows
            if r["prior_clear_198_corrected"] == "True"
            and r["structural_pb_pass"] == "True"
        )
        == 37
    )
    assert len(diff_rows) == 21
    assert sum(1 for r in diff_rows if r["structural_pb_pass"] == "True") == 14
    assert audit.sha256_file(diff_path) == correction["diff_tsv_sha256"]
