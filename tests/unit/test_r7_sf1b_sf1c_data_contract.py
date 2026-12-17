"""Read-only regression tests for the Wave 14 SF-1B -> SF-1C data audit.

These tests never run a scorer, docking, CASF loader, preparation runner,
SF-1B reentry, or molecular calculation.  They only inspect the deterministic
audit report generated from already-stored artifacts and current source.
"""

from __future__ import annotations

import json

import pytest

from tools.r7 import audit_sf1b_sf1c_data_contract as audit


@pytest.fixture(scope="module")
def report() -> dict:
    return audit.build_report()


def test_stored_proposal_identity_is_not_product_proposal_fingerprint(
    report: dict,
) -> None:
    comparison = report["actual_values_comparison"][
        "context_and_proposal"
    ]["proposal_identity_comparison"]
    assert comparison["sf1b_contract"] != comparison[
        "product_proposal_schema_id"
    ]
    assert comparison["stored_equals_product_fingerprint"] is False
    assert comparison["directly_equivalent"] is False
    assert comparison["product_proposal_fingerprints_stored"] == 0
    assert comparison["stored_identity_count"] == 4
    assert report["actual_values_comparison"]["context_and_proposal"][
        "product_proposal_fields_present_in_stored_reentry"
    ] == []


def test_context_missing_product_fields_and_contracts(report: dict) -> None:
    comparison = report["actual_values_comparison"]["context_and_proposal"]
    missing = set(comparison["missing_product_context_fields"])
    assert {
        "charge_model",
        "ligand_partial_charges_sha256",
        "ligand_topology",
        "problem_fingerprint_sha256",
        "receptor_atom_count",
        "reference",
        "scorer_config_sha256",
        "scorer_id",
        "scorer_version",
        "search_space_fingerprint_sha256",
    } <= missing
    context_contract = comparison["context_value_comparisons"][
        "context_contract"
    ]
    assert context_contract["equal"] is False
    assert context_contract["stored"] == report["sf1b_contract_schema"][
        "contract_constants"
    ]["prepared_context"]
    assert context_contract["product_expected"] != context_contract["stored"]
    assert not any(
        comparison["stored_product_object_presence"].values()
    ), "stored reentry must not be reported as containing product objects"


def test_worker_receipt_is_not_product_worker_request(report: dict) -> None:
    comparison = report["actual_values_comparison"]["context_and_proposal"][
        "stored_worker_dry_run_vs_product_worker_request"
    ]
    assert comparison["stored_receipt_is_product_request_body"] is False
    assert comparison["stored_contract"] != comparison["product_contract"]
    assert comparison["missing_product_request_keys_in_stored_receipt"]
    assert comparison["stored_contract"] == report["sf1b_contract_schema"][
        "contract_constants"
    ]["dry_run"]
    assert comparison["product_contract"] == report[
        "product_contract_schema"
    ]["contract_constants"]["worker_request_contract"]


def test_bridge_reads_loaded_sf1a_and_not_stored_reentry(report: dict) -> None:
    bridge = report["bridge_source_audit"]
    flags = bridge["flags"]
    assert flags["consumes_loaded_sf1a_run"] is True
    assert flags["reads_stored_reentry"] is False
    assert flags["mentions_reentry_literal"] is False
    assert flags["calls_candidate_proposal_identities"] is True
    assert flags["labels_sf1b_identity_provenance_only"] is True
    assert flags["builds_product_worker_payload"] is True
    assert flags["has_score_pose_call"] is False
    assert bridge["functions"]["build_product_bridge"]["args"][0] == "loaded"


def test_manifest_context_and_artifact_digest_consistency(report: dict) -> None:
    values = report["actual_values_comparison"]
    identity = values["sf1a_manifest_and_reentry_identity"]
    assert identity["match"] is True
    assert identity["manifest_file_sha256"] == identity[
        "reentry_source_manifest_sha256"
    ]
    assert all(
        pair["equal"]
        for pair in values["stored_context_digest_comparisons"][
            "context_vs_receptor_reference"
        ]
    )
    assert all(
        pair["equal"]
        for pair in values["stored_context_digest_comparisons"][
            "artifact_digests_vs_receptor_reference"
        ]
    )

    relationships = {
        item["sf1b_digest"]: item
        for item in values["context_and_proposal"][
            "digest_relationships"
        ]
    }
    assert relationships["context.receptor_identity_sha256"][
        "relation"
    ] == "EQUIVALENT_BY_SHARED_CANONICAL_DERIVATION_NOT_MATERIALIZED"
    assert relationships["context.receptor_system_sha256"][
        "relation"
    ] == "SAME_NAME_DIFFERENT_DERIVATION_DO_NOT_COPY"
    assert relationships["context.receptor_identity_sha256"][
        "sf1b_value"
    ] != relationships["context.receptor_system_sha256"]["sf1b_value"]
    assert values["context_and_proposal"]["recomputability"][
        "product_context_fingerprint_present"
    ] is False


def test_candidate_scope_and_absent_product_fields(report: dict) -> None:
    values = report["actual_values_comparison"]
    checks = values["candidate_checks"]
    assert checks["candidate_count"] == 4
    assert checks["unique_topology_digest_count"] == 1
    assert checks["unique_charge_digest_count"] == 1
    assert checks["unique_prepared_coordinate_digest_count"] == 4
    assert checks["all_topology_match_binding"] is True
    assert checks["all_charge_match_binding"] is True
    assert checks["all_proposal_identities_valid_sha256"] is True
    assert checks["all_proposal_identities_unique"] is True
    assert checks["worker_dry_run_candidate_ids_match"] is True
    for row in values["candidate_rows"]:
        assert row["product_docking_proposal_fingerprint_sha256"] is None
        assert row["partial_charges_present"] is False


def test_worker_identity_bug_is_resolved_statically(report: dict) -> None:
    validation = report["product_contract_schema"][
        "worker_identity_validation"
    ]
    assert validation["uses_context_ligand_topology_system_sha256"] is True
    assert validation["uses_context_ligand_system_sha256"] is False
    assert validation["uses_canonical_system_sha256"] is True
    findings = {item["id"]: item for item in report["remaining_gaps"]}
    assert findings["PRODUCT-WORKER-BUG-001"]["resolved"] is True
    assert findings["PRODUCT-WORKER-BUG-001"]["severity"] == "BLOCKER"


def test_classification_preserves_prior_11_blockers_and_4_gaps(
    report: dict,
) -> None:
    inventory = report["prior_requirement_inventory"]
    assert len(inventory["blocker_ids"]) == 11
    assert len(inventory["gap_ids"]) == 4
    assert inventory["total"] == 15

    summary = report["classification_summary"]
    assert summary["total_findings"] == 15
    assert summary["resolved_count"] == 5
    assert summary["resolved_blocker_count"] == 2
    assert summary["resolved_gap_count"] == 3
    assert summary["remaining_count"] == 10
    assert summary["remaining_blocker_count"] == 9
    assert summary["remaining_gap_count"] == 1
    assert set(summary["remaining_blocker_ids"]) == {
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
    assert summary["remaining_gap_ids"] == ["PRODUCT-INTEGRATION-001"]

    mapping = report["resolution_mapping"]
    assert len(mapping["blockers"]) == 11
    assert len(mapping["gaps"]) == 4
    for row in mapping["blockers"] + mapping["gaps"]:
        assert row["mechanism"]
        assert row["evidence"]


def test_no_execution_statement_is_zero(report: dict) -> None:
    no_exec = report["no_execution_statement"]
    for key in (
        "native_scorer_invocations",
        "molecular_calculations",
        "scoring_invocations",
        "docking_invocations",
        "casf_reloads",
        "sf1a_repreparations",
        "sf1b_reruns",
        "existing_files_modified",
    ):
        assert no_exec[key] == 0


WAVE15_DECLARED_SOURCE_CHANGES = frozenset(
    {
        "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
        "betelgeuze_engine_v2/docking/external_scoring_runner.py",
    }
)


def test_committed_report_is_reproducible(report: dict) -> None:
    """Wave 14 report is immutable; only declared Wave 15 source drift is allowed."""
    path = (
        audit.ROOT
        / "r7-evidence/r7-wave14-agent-a-data-contract/audit-report.json"
    )
    committed = json.loads(path.read_text(encoding="utf-8"))
    committed_hashes = committed["source_files_hashes"]
    current_hashes = report["source_files_hashes"]
    changed = {
        rel
        for rel in committed_hashes
        if committed_hashes[rel] != current_hashes.get(rel)
    }
    assert changed == set(WAVE15_DECLARED_SOURCE_CHANGES)
    normalized = json.loads(json.dumps(report))
    normalized["source_files_hashes"] = {
        **current_hashes,
        **{rel: committed_hashes[rel] for rel in changed},
    }
    expected = json.dumps(
        normalized, ensure_ascii=False, indent=2, sort_keys=True
    ) + "\n"
    assert path.read_text(encoding="utf-8") == expected
