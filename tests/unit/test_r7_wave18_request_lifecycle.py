"""Wave 18 MAIN: SF-1C request lifecycle separates generation from approval."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tools.r7 import sf1c_request_lifecycle as life


def _generation_evidence() -> dict[str, bool]:
    return {
        "generation_conditions_met": True,
        "request_package_created": True,
        "static_preflight_passed": True,
        "independent_review_passed": True,
    }


def _approval_evidence() -> dict[str, bool]:
    return {
        "explicit_user_approval_present": True,
        "approval_binds_request_package_digest": True,
        "approval_binds_command": True,
        "approval_binds_ledger_root": True,
        "approval_binds_production_store_identity": True,
        "approval_binds_evaluator_budget": True,
        "static_preflight_passed": True,
        "independent_review_passed": True,
    }


def test_generation_gate_has_no_execution_approval_dependency() -> None:
    report = life.build_lifecycle_report()
    generation = report["generation"]

    assert report["schema"] == "r7-sf1c-request-lifecycle/1.0.0"
    assert [item["id"] for item in generation["conditions"]] == list(
        life.GENERATION_CONDITION_MAP
    )
    assert [item["source_condition_id"] for item in generation["conditions"]] == list(
        life.GENERATION_CONDITION_MAP.values()
    )
    assert "C7_EXPLICIT_SF1C_EXECUTION_APPROVAL_PRESENT" not in {
        item["source_condition_id"] for item in generation["conditions"]
    }
    assert "C8_NEW_REQUEST_GENERATOR_BINDS_LIVE_CONTRACTS_AND_PINS" not in {
        item["source_condition_id"] for item in generation["conditions"]
    }

    fix = report["circularity_fix"]
    assert fix["removed_generation_condition_ids"] == list(
        life.REMOVED_CIRCULAR_CONDITION_IDS
    )
    assert fix["execution_approval_required_to_generate"] is False
    assert fix["execution_approval_required_to_approve"] is True
    assert fix["generation_before_user_approval_allowed"] is True
    assert report["approval"]["approval_required_before_generation"] is False
    assert generation["generation_requires_user_execution_approval"] is False


def test_current_lifecycle_is_draft_blocked_without_request_or_execution() -> None:
    report = life.build_lifecycle_report()
    run = report["lifecycle"]

    assert report["lifecycle"]["current_state"] == "DRAFT_BLOCKED"
    assert run["request_package_created"] is False
    assert run["execution_authorized"] is False
    assert run["approval_issued"] is False
    assert report["generation"]["ready_to_generate"] is False
    assert report["generation"]["request_package_created"] is False
    assert report["generation"]["unmet_condition_ids"] == [
        "G3_EXECUTION_CONTROL_CONTRACT_FINALIZED",
        "G5_SOFTWARE_IMPLEMENTABLE_DATA_BLOCKERS_CLOSED",
        "G6_REQUIRED_AUTHORITY_AND_RUNTIME_INPUTS_PRESENT",
    ]
    assert report["approval"]["evaluated"] is False
    assert all(item["met"] is False for item in report["approval"]["conditions"])
    assert report["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert report["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert report["gates"]["cumulative_evaluator_calls"] == 104


def test_generation_reaches_ready_for_approval_without_user_approval() -> None:
    result = life.validate_transition(
        "DRAFT_BLOCKED",
        "READY_FOR_APPROVAL",
        _generation_evidence(),
    )

    assert result["to"] == "READY_FOR_APPROVAL"
    assert result["required_evidence"] == [
        "generation_conditions_met",
        "request_package_created",
    ]
    assert "explicit_user_approval_present" not in result["required_evidence"]
    with pytest.raises(life.LifecycleTransitionError):
        life.validate_transition(
            "DRAFT_BLOCKED",
            "APPROVED",
            {**_generation_evidence(), **_approval_evidence()},
        )
    with pytest.raises(life.LifecycleTransitionError):
        life.validate_transition("READY_FOR_APPROVAL", "CONSUMED", {})


def test_ready_for_approval_requires_every_approval_binding() -> None:
    evidence = _approval_evidence()
    result = life.validate_transition("READY_FOR_APPROVAL", "APPROVED", evidence)
    assert result["to"] == "APPROVED"
    assert "explicit_user_approval_present" in result["required_evidence"]

    for missing_key in life.TRANSITION_REQUIREMENTS[
        ("READY_FOR_APPROVAL", "APPROVED")
    ]:
        partial = dict(evidence)
        partial.pop(missing_key)
        with pytest.raises(life.LifecycleTransitionError, match=missing_key):
            life.validate_transition("READY_FOR_APPROVAL", "APPROVED", partial)


def test_generator_may_only_emit_ready_for_approval() -> None:
    design = life.build_lifecycle_report()["generator_design"]
    assert design["contract"] == life.GENERATOR_CONTRACT
    assert design["output_status"] == "READY_FOR_APPROVAL"
    assert design["implemented"] is False

    life.validate_generator_output_status("READY_FOR_APPROVAL")
    for forbidden in (
        "DRAFT_BLOCKED",
        "APPROVED",
        "CONSUMED",
        "COMPLETED",
        "REVIEW_REQUIRED",
    ):
        with pytest.raises(life.LifecycleTransitionError):
            life.validate_generator_output_status(forbidden)


def test_approval_is_single_use_and_terminal_after_completion_or_review() -> None:
    assert life.TRANSITIONS["APPROVED"] == ("CONSUMED",)
    assert life.TRANSITIONS["COMPLETED"] == ()
    assert life.TRANSITIONS["REVIEW_REQUIRED"] == ()
    assert [
        state for state in life.STATUSES if "APPROVED" in life.TRANSITIONS[state]
    ] == ["READY_FOR_APPROVAL"]

    life.validate_transition(
        "APPROVED", "CONSUMED", {"single_use_claim_issued": True}
    )
    life.validate_transition(
        "CONSUMED",
        "COMPLETED",
        {"scorer_result_verified": True, "result_digest_preserved": True},
    )
    life.validate_transition(
        "CONSUMED", "REVIEW_REQUIRED", {"review_evidence_preserved": True}
    )
    with pytest.raises(life.LifecycleTransitionError):
        life.validate_transition("COMPLETED", "CONSUMED", {})
    with pytest.raises(life.LifecycleTransitionError):
        life.validate_transition("CONSUMED", "READY_FOR_APPROVAL", {})
    with pytest.raises(life.LifecycleTransitionError):
        life.validate_transition("APPROVED", "CONSUMED", {})

    # The directed transition graph must be acyclic.
    state: dict[str, int] = {}

    def visit(node: str) -> None:
        assert state.get(node, 0) != 1, f"cycle through {node}"
        if state.get(node) == 2:
            return
        state[node] = 1
        for target in life.TRANSITIONS[node]:
            visit(target)
        state[node] = 2

    for node in life.STATUSES:
        visit(node)


def test_evidence_writer_emits_manifest_and_no_request_package(tmp_path: Path) -> None:
    report = life.build_lifecycle_report()
    result = life.write_evidence(report, tmp_path)
    names = {path.name for path in tmp_path.iterdir()}

    assert {
        "lifecycle-report.json",
        "generation-conditions.tsv",
        "approval-conditions.tsv",
        "transition-matrix.tsv",
        "no-execution-statement.md",
        "FILE-SHA.tsv",
    } <= names
    assert result["file_manifest_sha256"] == hashlib.sha256(
        (tmp_path / "FILE-SHA.tsv").read_bytes()
    ).hexdigest()

    manifest_lines = (tmp_path / "FILE-SHA.tsv").read_text(encoding="utf-8").splitlines()
    assert manifest_lines[0] == "sha256\tbytes\tpath"
    for line in manifest_lines[1:]:
        digest, size, rel = line.split("\t")
        target = Path(rel)
        assert target.is_file()
        assert target.stat().st_size == int(size)
        assert hashlib.sha256(target.read_bytes()).hexdigest() == digest

    assert "did not create a new SF-1C request package" in (
        tmp_path / "no-execution-statement.md"
    ).read_text(encoding="utf-8")
