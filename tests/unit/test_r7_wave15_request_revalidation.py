"""Wave 15 MAIN: frozen Wave 14 request revalidation is explicit and static."""

from __future__ import annotations

from tools.r7 import revalidate_sf1c_wave14_request as revalidation


def test_wave14_request_is_frozen_stale_and_non_executable() -> None:
    report = revalidation.build_revalidation_report()
    package = report["wave14_request_package"]

    assert report["status"] == "WAVE14_REQUEST_STALE_REVALIDATED"
    assert report["executable"] is False
    assert report["ready_for_approval"] is False
    assert report["authorization"]["granted"] is False
    assert package["file_manifest_entries"] == 6
    assert package["file_manifest_matches"] == 6
    assert package["file_manifest_errors"] == []
    assert package["declared_status"] == "DRAFT_BLOCKED"
    assert package["declared_executable"] is False
    assert package["verifier_expected_exit"] == 1
    assert {
        item["path"] for item in package["source_pin_mismatches"]
    } == {
        "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
        "betelgeuze_engine_v2/docking/external_scoring_runner.py",
    }
    assert {
        item["path"] for item in package["verification_tool_mismatches"]
    } == {"betelgeuze_engine_v2/docking/external_real_scorer_entry.py"}
    assert package["request_draft_sha256"] == (
        "c2abe5e0f6a3bbe0447b84d79f07e0fc8241e2a21c60244cd0a368ab40b87dbc"
    )


def test_wave15_controls_are_resolved_but_do_not_authorize_execution() -> None:
    report = revalidation.build_revalidation_report()
    controls = report["wave15_control_revalidation"]
    remaining = report["remaining"]

    assert controls["all_eight_resolved"] is True
    assert len(controls["resolved_defect_ids"]) == 8
    assert controls["p0_7_runtime_identity_policy"]["status"] == (
        "FIXED_SYNTHETIC_VERIFIED_PENDING_FINAL_REVIEW"
    )
    assert remaining["request_blocker_rows"] == 16
    assert remaining["data_contract_remaining_gaps"] == ["PRODUCT-INTEGRATION-001"]
    assert report["gates"] == {
        "sf1c_execution_controls": "SYNTHETIC_VERIFIED_PENDING_FINAL_REVIEW",
        "sf1c_execution_request": "WAVE14_DRAFT_STALE_REVALIDATED",
        "sf1c_real_scoring": "NOT_AUTHORIZED",
        "production": "HOLD",
        "cumulative_evaluator_calls": 104,
    }
