"""Wave 17 MAIN: request-row dependency audit is static and fail-closed."""

from __future__ import annotations

from tools.r7 import audit_sf1c_wave17_request_dependencies as audit


def test_dependency_table_covers_all_request_blockers_without_cycle() -> None:
    report = audit.build_dependency_report()
    rows = report["dependency_graph"]["rows"]
    row_ids = {row["blocker_id"] for row in rows}
    summary = report["dependency_graph"]["summary"]

    assert report["schema"] == "r7-sf1c-wave17-request-dependency-audit/1.0.0"
    assert len(rows) == 16
    assert rows[0]["row_id"] == 1
    assert len({row["row_id"] for row in rows}) == 16
    assert len({row["blocker_id"] for row in rows}) == 16
    assert len(report["dependency_graph"]["edges"]) == 35
    assert report["dependency_graph"]["has_cycle"] is False
    assert summary["has_cycle"] is False
    assert len(summary["topological_order"]) == 16
    assert set(summary["topological_order"]) == row_ids

    # Every dependency edge points at a known request row.
    for edge in report["dependency_graph"]["edges"]:
        assert edge["prerequisite"] in row_ids
        assert edge["dependent"] in row_ids


def test_dependency_flags_split_software_authority_approval_materialization_and_science() -> None:
    report = audit.build_dependency_report()
    rows = {row["blocker_id"]: row for row in report["dependency_graph"]["rows"]}
    summary = report["dependency_graph"]["summary"]

    assert set(summary["software_implementation_rows"]) == {
        "SF1C-REQUEST-001",
        "CTX-SCHEMA-001",
        "PROPOSAL-IDENTITY-001",
        "LIGAND-TOPOLOGY-001",
        "LIGAND-CHARGE-001",
        "LIGAND-REFERENCE-001",
        "CANDIDATE-POSE-001",
        "CANDIDATE-INGESTION-001",
        "SCORER-IDENTITY-001",
        "WORKER-REQUEST-001",
    }
    assert set(summary["external_authority_rows"]) >= {
        "PIN-RUNTIME-IDENTITY",
        "PIN-SCORER-IDENTITY",
        "POCKET-AUTHORITY-001",
        "SCORER-IDENTITY-001",
        "WORKER-REQUEST-001",
    }
    assert set(summary["explicit_approval_rows"]) >= {
        "SF1C-REQUEST-001",
        "SF1C-APPROVAL-001",
        "PRODUCT-INTEGRATION-001",
    }
    assert set(summary["authorized_materialization_rows"]) >= {
        "CTX-SCHEMA-001",
        "PROPOSAL-IDENTITY-001",
        "LIGAND-TOPOLOGY-001",
        "CANDIDATE-POSE-001",
        "WORKER-REQUEST-001",
    }
    assert summary["scientific_decision_rows"] == ["POCKET-AUTHORITY-001", "LIGAND-CHARGE-001"]

    assert rows["PRODUCT-INTEGRATION-001"]["depends_on_request_rows"] == [
        "SF1C-REQUEST-001",
        "SF1C-APPROVAL-001",
    ]
    assert "POCKET-AUTHORITY-001" in rows["CTX-SCHEMA-001"]["depends_on_request_rows"]
    assert "SCORER-IDENTITY-001" in rows["CANDIDATE-INGESTION-001"]["depends_on_request_rows"]
    assert rows["SF1C-REQUEST-001"]["current_status"] == "OPEN_REQUEST_LEVEL_WAVE16"
    assert rows["LIGAND-CHARGE-001"]["scientific_decision_required"] is True


def test_generation_gate_is_closed_and_wave14_request_stays_frozen() -> None:
    report = audit.build_dependency_report()
    generation = report["new_request_generation"]
    conditions = {item["id"]: item for item in generation["conditions"]}
    package = report["inputs"]["wave14_package_manifest"]

    assert report["mode"].startswith("read-only")
    assert package["ok"] is True
    assert package["entries"] == 6
    assert package["matches"] == 6
    assert report["inputs"]["wave14_request_draft_sha256"] == (
        "c2abe5e0f6a3bbe0447b84d79f07e0fc8241e2a21c60244cd0a368ab40b87dbc"
    )
    assert report["execution_contract_cross_check"]["wave14_revalidation_status"] == (
        "WAVE14_REQUEST_STALE_REVALIDATED"
    )
    assert report["execution_contract_cross_check"]["cross_check_result"] == (
        "BLOCKED_FROZEN_WAVE14_REQUEST_IS_STALE"
    )
    assert generation["new_request_package_created"] is False
    assert generation["wave14_request_preserved"] is True
    assert generation["ready"] is False
    assert conditions["C1_FROZEN_WAVE14_REQUEST_PRESERVED"]["met"] is True
    assert conditions["C2_FROZEN_WAVE14_REQUEST_MARKED_STALE_NOT_EXECUTABLE"]["met"] is True
    assert conditions["C3_WAVE17_PRODUCTION_STORE_KIND_CORRECTION_FINALIZED"]["met"] is False
    assert conditions["C6_EXTERNAL_AUTHORITY_ARTIFACTS_PRESENT"]["met"] is False
    assert conditions["C7_EXPLICIT_SF1C_EXECUTION_APPROVAL_PRESENT"]["met"] is False
    assert "C6_EXTERNAL_AUTHORITY_ARTIFACTS_PRESENT" in generation["unmet_condition_ids"]
    assert "C7_EXPLICIT_SF1C_EXECUTION_APPROVAL_PRESENT" in generation["unmet_condition_ids"]

    assert report["gates"] == {
        "wave17_source_synthetic_development": "IN_PROGRESS",
        "sf1c_real_scoring": "NOT_AUTHORIZED",
        "sf1b_additional_reentry": "PROHIBITED",
        "r7_1c_docking": "HOLD",
        "r8_scoring": "HOLD",
        "production": "HOLD",
        "cumulative_evaluator_calls": 104,
    }


def test_data_contract_bridge_keeps_remaining_blockers_explicit() -> None:
    report = audit.build_dependency_report()
    bridge = report["data_contract_bridge"]
    agent_a = report["inputs"]["agent_a_report"]

    assert bridge["classification_complete"] is True
    assert bridge["request_ids_match"] is True
    assert bridge["request_blocker_row_count"] == 16
    assert bridge["matrix_row_count"] == 116
    assert report["inputs"]["agent_a_report"]["is_wave17_report"] is True
    assert bridge["remaining_blocker_count"] == 8
    assert bridge["remaining_gap_count"] == 1
    assert bridge["remaining_ids"] == [
        "CTX-SCHEMA-001",
        "PROPOSAL-IDENTITY-001",
        "LIGAND-TOPOLOGY-001",
        "LIGAND-CHARGE-001",
        "CANDIDATE-POSE-001",
        "CANDIDATE-INGESTION-001",
        "SCORER-IDENTITY-001",
        "WORKER-REQUEST-001",
        "PRODUCT-INTEGRATION-001",
    ]
    assert agent_a["classification_remaining_blockers"] == bridge["remaining_ids"][:8]
    assert agent_a["classification_remaining_gaps"] == ["PRODUCT-INTEGRATION-001"]
    assert "wave17-agent-a-data-contract" in agent_a["request_rows_source"]
    assert set(report["dependency_graph"]["summary"]["software_rows_unresolved"]) == {
        "CTX-SCHEMA-001",
        "PROPOSAL-IDENTITY-001",
        "LIGAND-TOPOLOGY-001",
        "LIGAND-CHARGE-001",
        "CANDIDATE-POSE-001",
        "CANDIDATE-INGESTION-001",
        "SCORER-IDENTITY-001",
        "WORKER-REQUEST-001",
    }
