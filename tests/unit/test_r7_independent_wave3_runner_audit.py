"""Tests for the independent serialized scoring-runner report audit tool."""

from __future__ import annotations

import copy
import json

from tools.r7.audit_r7_wave3_runner import (
    WAVE3_RUNNER_AUDIT_CONTRACT,
    audit_runner_report,
    main,
)
from tests.unit.r7_sf_wave3_fixtures import (
    NOW,
    RecordingCancellingScorer,
    batch_for,
    make_approval,
    make_binding,
    make_mock_scorer,
    make_runner,
    wave3_context,
    synthetic_facts,
)


def _sf0_report(*, max_calls=4, scorer=None):
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, max_calls=max_calls)
    runner = make_runner(context, binding)
    if scorer is None:
        scorer = make_mock_scorer(context, binding)
    return runner.run_sf0(approval, batch, scorer=scorer, now=NOW).to_dict()


def _sf1_report():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, scope="SF-1", max_calls=4)
    runner = make_runner(context, binding, facts=synthetic_facts(context))
    return runner.prepare_sf1(approval, batch, now=NOW).to_dict()


def test_sf0_report_passes_audit_and_preserves_denominator():
    report = audit_runner_report(_sf0_report())
    assert report["audit_ok"] is True
    assert report["contract"] == WAVE3_RUNNER_AUDIT_CONTRACT
    assert report["status"] == "PASS"
    assert report["row_count"] == 4
    assert report["derived_summary"]["requested"] == 4
    assert report["derived_summary"]["pass"] == 4
    assert report["derived_summary"]["call_attempted"] == 4
    assert report["derived_summary"]["real_scorer_called"] == 0
    assert report["ledger_entry_count"] == 4
    assert report["violations"] == []


def test_sf0_cap_and_duplicate_reports_pass_audit():
    capped = audit_runner_report(_sf0_report(max_calls=2))
    assert capped["audit_ok"] is True
    assert capped["derived_summary"]["cap_not_run"] == 2
    assert capped["attempted_rows"] == 2
    assert capped["row_count"] == 4

    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, max_calls=4)
    scorer = RecordingCancellingScorer(context, binding, cancel_indices=(1,))
    runner = make_runner(context, binding)
    result = runner.run_sf0(approval, batch, scorer=scorer, now=NOW)
    report = audit_runner_report(result.to_dict())
    assert report["audit_ok"] is True
    assert report["derived_summary"]["score_failed"] == 1
    assert report["status_counts"]["FAILED"] == 1
    assert report["row_count"] == 4


def test_sf1_report_passes_audit_and_has_no_call_entries():
    raw = _sf1_report()
    report = audit_runner_report(raw)
    assert report["audit_ok"] is True
    assert report["scope"] == "SF-1"
    assert report["derived_summary"]["planned"] == 4
    assert report["attempted_rows"] == 0
    assert report["ledger_entry_count"] == 0
    assert report["planned_request_count"] == 4


def test_tampered_score_on_failed_row_is_detected():
    context = wave3_context()
    binding = make_binding(context)
    batch = batch_for(context)
    approval = make_approval(batch, binding, max_calls=4)
    scorer = RecordingCancellingScorer(context, binding, cancel_indices=(0,))
    runner = make_runner(context, binding)
    raw = runner.run_sf0(approval, batch, scorer=scorer, now=NOW).to_dict()
    tampered = copy.deepcopy(raw)
    failed = [row for row in tampered["rows"] if row["row_status"] == "FAILED"][0]
    failed["score"] = 1.0
    failed["score_binary64_hex"] = "3ff0000000000000"
    report = audit_runner_report(tampered)
    assert report["audit_ok"] is False
    codes = {entry["code"] for entry in report["violations"]}
    assert "NON_SCORED_ROW_WITH_SCORE" in codes
    assert "RESULT_DIGEST_MISMATCH" in codes


def test_removing_a_row_is_detected_by_denominator_and_summary():
    raw = _sf0_report()
    tampered = copy.deepcopy(raw)
    tampered["rows"].pop()
    report = audit_runner_report(tampered)
    assert report["audit_ok"] is False
    codes = {entry["code"] for entry in report["violations"]}
    assert "SUMMARY_COUNT_MISMATCH" in codes
    assert "RESULT_DIGEST_MISMATCH" in codes


def test_recomputed_digest_but_wrong_counts_is_caught():
    raw = _sf0_report()
    tampered = copy.deepcopy(raw)
    tampered["rows"][0]["score"] = 99.0
    tampered["rows"][0]["score_binary64_hex"] = "4058c00000000000"
    tampered["summary"]["scored"] = 3
    unsigned = {key: value for key, value in tampered.items() if key != "result_sha256"}
    from tools.r7.audit_r7_wave3_runner import _canonical_digest

    tampered["result_sha256"] = _canonical_digest(unsigned)
    report = audit_runner_report(tampered)
    assert report["audit_ok"] is False
    codes = {entry["code"] for entry in report["violations"]}
    assert "SUMMARY_COUNT_MISMATCH" in codes
    assert "ROW_FIELDS_ABSENT" not in codes


def test_scope_authorization_and_real_approval_tampering_is_caught():
    raw = _sf0_report()
    tampered = copy.deepcopy(raw)
    tampered["authorization_status"] = "PREPARATION_ONLY"
    tampered["real_scorer_call_approved"] = True
    tampered["blocked_reason"] = "approved"
    report = audit_runner_report(tampered)
    assert report["audit_ok"] is False
    codes = {entry["code"] for entry in report["violations"]}
    assert "AUTHORIZATION_LABEL_MISMATCH" in codes
    assert "REAL_SCORER_APPROVAL" in codes
    assert "BLOCKED_REASON_MISSING" in codes


def test_sf1_with_call_entries_or_real_approval_is_rejected():
    raw = _sf1_report()
    tampered = copy.deepcopy(raw)
    request = tampered["planned_requests"][0]
    request["authorization_status"] = "APPROVED"
    request["call_attempted"] = True
    report = audit_runner_report(tampered)
    assert report["audit_ok"] is False
    codes = {entry["code"] for entry in report["violations"]}
    assert "SF1_AUTHORIZATION_MISMATCH" in codes
    assert "SF1_CALL_ATTEMPTED" in codes

    sf0 = copy.deepcopy(_sf0_report())
    tampered_sf0 = copy.deepcopy(sf0)
    tampered_sf0["planned_requests"] = copy.deepcopy(_sf1_report()["planned_requests"])
    report = audit_runner_report(tampered_sf0)
    assert report["audit_ok"] is False
    assert "SF0_HAS_PLANNED_REQUESTS" in {
        entry["code"] for entry in report["violations"]
    }


def test_orphan_ledger_entry_and_mismatched_candidate_are_rejected():
    raw = _sf0_report()
    tampered = copy.deepcopy(raw)
    tampered["call_entries"][0]["candidate_id"] = "not-a-row"
    report = audit_runner_report(tampered)
    assert report["audit_ok"] is False
    assert "LEDGER_CANDIDATE_MISMATCH" in {
        entry["code"] for entry in report["violations"]
    }

    tampered = copy.deepcopy(raw)
    tampered["call_entries"].pop()
    report = audit_runner_report(tampered)
    assert report["audit_ok"] is False
    codes = {entry["code"] for entry in report["violations"]}
    assert "CALL_ROW_LEDGER_MISSING" in codes
    assert "SF0_LEDGER_COUNT_MISMATCH" in codes


def test_unattempted_row_carrying_a_ledger_id_is_rejected():
    raw = _sf0_report(max_calls=2)
    tampered = copy.deepcopy(raw)
    not_run = [row for row in tampered["rows"] if row["stage"] == "CAP"][0]
    not_run["call_ledger_id"] = "call-000001"
    report = audit_runner_report(tampered)
    assert report["audit_ok"] is False
    assert "UNATTEMPTED_ROW_WITH_LEDGER" in {
        entry["code"] for entry in report["violations"]
    }


def test_malformed_report_is_rejected_with_a_clear_error():
    import pytest

    from tools.r7.audit_r7_wave3_runner import RunnerAuditError

    with pytest.raises(RunnerAuditError):
        audit_runner_report({"rows": []})
    with pytest.raises(RunnerAuditError):
        audit_runner_report("not a mapping")  # type: ignore[arg-type]


def test_cli_returns_status_and_writes_json(tmp_path):
    raw = _sf0_report()
    source = tmp_path / "runner-report.json"
    source.write_text(json.dumps(raw), encoding="utf-8")
    output = tmp_path / "audit.json"

    assert main(["--report", str(source), "--json-out", str(output)]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["audit_ok"] is True
    assert payload["contract"] == WAVE3_RUNNER_AUDIT_CONTRACT

    tampered = copy.deepcopy(raw)
    tampered["rows"][0]["row_status"] = "PASS"
    tampered["rows"][0]["score"] = None
    tampered["rows"][0]["score_status"] = "SCORED"
    tampered["rows"][0]["score_binary64_hex"] = None
    source.write_text(json.dumps(tampered), encoding="utf-8")
    assert main(["--report", str(source), "--json-out", str(output)]) == 1
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["audit_ok"] is False

    missing = tmp_path / "missing.json"
    assert main(["--report", str(missing), "--json-out", str(output)]) == 2
