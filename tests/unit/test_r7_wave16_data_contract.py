"""Synthetic-only regression tests for the Wave 16 SF-1B->SF-1C audit.

These tests read stored evidence and source text; they do not import the
product/scorer/native stack and do not run scoring, CASF, docking, or molecular
computation.  They assert that Wave 16 did not invent closures or values.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = (
    REPO_ROOT
    / "tools/r7/audit_sf1b_sf1c_data_contract_wave16.py"
)
EVIDENCE_DIR = REPO_ROOT / "r7-evidence/r7-wave16-agent-a-data-contract"

EXPECTED_FINDINGS = [
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "LIGAND-REFERENCE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
    "WORKER-REQUEST-001",
    "PRODUCT-INTEGRATION-001",
    "CONTRACT-CONFLICT-001",
    "PRODUCT-WORKER-BUG-001",
    "DOC-CONTRACT-001",
    "RECEPTOR-DIGEST-001",
    "CANDIDATE-SCOPE-001",
]
RESOLVED_IDS = {
    "CONTRACT-CONFLICT-001",
    "PRODUCT-WORKER-BUG-001",
    "DOC-CONTRACT-001",
    "RECEPTOR-DIGEST-001",
    "CANDIDATE-SCOPE-001",
}
OPEN_IDS = {
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "LIGAND-REFERENCE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
    "WORKER-REQUEST-001",
    "PRODUCT-INTEGRATION-001",
}
AUTHORITY_REQUIRED_IDS = {
    "CTX-SCHEMA-001",
    "LIGAND-CHARGE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
    "WORKER-REQUEST-001",
    "PRODUCT-INTEGRATION-001",
}
REQUEST_IDS = [
    "PIN-RUNTIME-IDENTITY",
    "PIN-SCORER-IDENTITY",
    "POCKET-AUTHORITY-001",
    "SF1C-REQUEST-001",
    "SF1C-APPROVAL-001",
    "PRODUCT-INTEGRATION-001",
    "RUNTIME-METADATA-REVIEW",
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "LIGAND-REFERENCE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
    "WORKER-REQUEST-001",
]
DECLARED_DRIFT_PATHS = {
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py",
    "betelgeuze_engine_v2/docking/external_scoring_runner.py",
    "tests/unit/test_r7_wave15_data_contract.py",
    "tests/unit/test_r7_wave15_execution_controls.py",
}
WAVE15_PINS = {
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py": "dfa8661956ddde6b59a278e484216f6cdbbfe744fc3d54946efe0f5f1000ad3a",
    "betelgeuze_engine_v2/docking/external_scoring_runner.py": "49f48bfea6ef176a868290aa546a0820fba9d7b20f36d5f21aabadc5016517a0",
    "tests/unit/test_r7_wave15_data_contract.py": "dc3102a7fed4311fd5c0cc24688547c60914e706213744480d8de56f8d0a57de",
    "tests/unit/test_r7_wave15_execution_controls.py": "a48070ec0e29a6325b65fff9f0184cff0c702f5303afb61d94015b1f377165cd",
}
WAVE16_BASELINE_SHA256 = (
    "cd90d7d751acd319b1f8296e6aa03c6378c0bf9c73661edab673fedb8768b7e6"
)


def _load_tool():
    spec = importlib.util.spec_from_file_location(
        "audit_sf1b_sf1c_data_contract_wave16", TOOL_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load_tool()


@pytest.fixture(scope="module")
def report(tool):
    return tool.build_report()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_report_header_and_no_execution_statement(report):
    assert report["schema"] == "r7-wave16-agent-a-data-contract-audit-report/1.0.0"
    assert report["schema_version"] == 1
    assert report["mode"] == "read_only_audit_with_synthetic_checks"
    assert "No real scoring, CASF, docking, native extension, or molecular computation" in (
        report["no_real_execution_statement"]
    )
    assert "worker_calls=0" in report["no_real_execution_statement"]
    assert "scorer_calls=0" in report["no_real_execution_statement"]
    assert "evaluator_calls=0" in report["no_real_execution_statement"]
    assert report["synthetic_check_summary"]["passed"] == report[
        "synthetic_check_summary"
    ]["count"]
    assert report["synthetic_check_summary"]["failed"] == []


def test_finding_roster_and_before_after_counts(report):
    assert list(report["findings"]) == EXPECTED_FINDINGS
    classification = report["classification"]
    assert classification["total_findings"] == 15
    assert classification["resolved_preserved_count"] == 5
    assert classification["resolved_preserved_from_wave14"] == [
        "CONTRACT-CONFLICT-001",
        "PRODUCT-WORKER-BUG-001",
        "DOC-CONTRACT-001",
        "RECEPTOR-DIGEST-001",
        "CANDIDATE-SCOPE-001",
    ]
    assert classification["resolved_in_wave15"] == []
    assert classification["resolved_in_wave16"] == []
    assert classification["new_closures_in_wave16"] == []
    assert classification["partial_closures_in_wave16"] == []
    assert classification["delta"] == {"blockers": 0, "gaps": 0, "total": 0}
    before = classification["remaining_before_wave16"]
    after = classification["remaining_after_wave16"]
    assert before["blocker_count"] == 9 and before["gap_count"] == 1
    assert after["blocker_count"] == 9 and after["gap_count"] == 1
    assert before["ids"] == after["ids"]
    assert set(after["ids"]) == OPEN_IDS
    assert classification["matrix_row_count"] == 116
    assert classification["product_value_materialized_rows"] == 0
    assert classification["scientifically_validated_rows"] == 0
    assert classification["matrix_consistent"] is True


def test_resolved_and_open_finding_statuses(report):
    findings = report["findings"]
    for fid in RESOLVED_IDS:
        item = findings[fid]
        assert item["resolved"] is True
        assert item["wave14_resolved"] is True
        assert item["resolved_in_wave15"] is False
        assert item["resolved_in_wave16"] is False
        assert item["closed_in_wave16"] is False
        assert item["wave16_status"] == "RESOLVED_IN_WAVE14_PRESERVED"
        assert item["wave15_matrix_row_count"] == 0
        assert item["product_value_materialized"] is False
        assert item["scientifically_validated"] is False
    for fid in OPEN_IDS:
        item = findings[fid]
        assert item["resolved"] is False
        assert item["closed_in_wave16"] is False
        assert item["resolved_in_wave15"] is False
        assert item["resolved_in_wave16"] is False
        assert item["wave16_status"] == "OPEN_IN_WAVE16_UNCHANGED"
        assert item["wave15_matrix_row_count"] > 0
        assert item["product_value_materialized"] is False
        assert item["scientifically_validated"] is False
        assert item["partial_closure"]
        for field in (
            "input_source",
            "required_field",
            "identity_transformation",
            "missing_or_unverified",
            "closure_gate",
            "wave16_evidence",
        ):
            assert isinstance(item[field], str) and item[field].strip(), (fid, field)
    blockers = [f for f in findings.values() if f["severity"] == "BLOCKER"]
    gaps = [f for f in findings.values() if f["severity"] == "GAP"]
    assert len(blockers) == 11 and len(gaps) == 4
    assert sum(1 for f in blockers if not f["resolved"]) == 9
    assert sum(1 for f in gaps if not f["resolved"]) == 1


def test_severity_roster_matches_wave14_15(report):
    """The nine remaining blockers and one remaining gap are exact."""
    size = {"BLOCKER": 11, "GAP": 4}
    findings = report["findings"]
    assert sum(1 for f in findings.values() if f["severity"] == "BLOCKER") == size[
        "BLOCKER"
    ]
    assert sum(1 for f in findings.values() if f["severity"] == "GAP") == size["GAP"]
    open_blockers = [
        fid for fid in OPEN_IDS if findings[fid]["severity"] == "BLOCKER"
    ]
    open_gaps = [fid for fid in OPEN_IDS if findings[fid]["severity"] == "GAP"]
    assert set(open_blockers) == OPEN_IDS - {"PRODUCT-INTEGRATION-001"}
    assert open_gaps == ["PRODUCT-INTEGRATION-001"]
    assert {fid for fid in findings if findings[fid]["authority_required"]} == (
        AUTHORITY_REQUIRED_IDS
    )


def test_request_blockers_all_unchanged(report):
    rows = report["request_blockers"]
    assert len(rows) == 16
    assert report["request_blocker_columns"] == [
        "row_id",
        "blocker_id",
        "scope",
        "also_request_level",
        "status",
        "resolved",
        "authority_required",
        "evidence",
        "closure_gate",
    ]
    assert [row["blocker_id"] for row in rows] == REQUEST_IDS
    assert all(row["resolved"] is False for row in rows)
    assert all(
        row["status"]
        in {"OPEN_REQUEST_LEVEL_WAVE16", "OPEN_IN_WAVE16_UNCHANGED"}
        for row in rows
    )
    request_only = [row for row in rows if row["scope"] == "request_level"]
    data_rows = [row for row in rows if row["scope"] != "request_level"]
    assert len(request_only) == 6
    assert len(data_rows) == 10
    assert all(row["authority_required"] is True for row in request_only)
    assert all(
        row["authority_required"] == report["findings"][row["blocker_id"]]["authority_required"]
        for row in data_rows
    )
    assert all(row["evidence"].strip() and row["closure_gate"].strip() for row in rows)
    classification = report["classification"]
    assert classification["request_blocker_rows"] == 16
    assert classification["request_level_rows"] == 6
    assert classification["request_level_including_shared_rows"] == 7
    assert classification["data_contract_blocker_rows"] == 9
    assert classification["shared_gap_rows"] == 1
    assert set(classification["data_contract_row_ids"]) == OPEN_IDS


def test_provenance_matrix_is_unmaterialized(report):
    rows = report["provenance_matrix"]
    assert len(rows) == 116
    assert report["provenance_matrix_columns"] == [
        "finding_ids",
        "consumer_object",
        "consumer_fields",
        "input_source",
        "required_field",
        "identity_transformation",
        "missing_or_unverified",
        "closure_gate",
        "wave15_verification_status",
        "wave15_stored_sf1b_source_field",
        "stored_value_present",
        "scientific_authority_required",
        "must_not_invent",
        "product_value_materialized",
        "scientifically_validated",
        "wave16_status",
        "wave16_evidence",
    ]
    assert all(rows)
    for row in rows:
        assert row["finding_ids"]
        assert set(row["finding_ids"]) <= OPEN_IDS
        assert row["product_value_materialized"] is False
        assert row["scientifically_validated"] is False
        assert row["wave16_status"] == "OPEN_UNCHANGED_IN_WAVE16"
        assert isinstance(row["stored_value_present"], bool)
        for field in (
            "input_source",
            "consumer_object",
            "identity_transformation",
            "missing_or_unverified",
            "closure_gate",
            "wave16_evidence",
        ):
            assert row[field], (field, row)
    assert sum(1 for row in rows if row["stored_value_present"]) == 15
    assert sum(1 for row in rows if row["scientific_authority_required"]) == 5
    counts = report["classification"]["matrix_verification_status_counts"]
    assert counts == {
        "requires caller or scientific authority": 23,
        "source-implemented but not materialized": 49,
        "synthetic verified": 43,
        "unresolved": 1,
    }
    by_finding = report["classification"]["matrix_rows_by_finding"]
    assert by_finding["CTX-SCHEMA-001"] == 16
    assert by_finding["PRODUCT-INTEGRATION-001"] == 2
    assert sum(by_finding[fid] for fid in RESOLVED_IDS) == 0


def test_wave14_wave15_evidence_immutable_and_hashes(report):
    w14 = report["wave14_evidence_integrity"]
    w15 = report["wave15_evidence_integrity"]
    assert w14["all_evidence_files_match"] is True
    assert w15["all_evidence_files_match"] is True
    assert w15["manifest_sha256"] == (
        "3803d2a286016b47403ee07d34f0a1d7a2cbd8d2db34a2ba8efb1e7d305f1698"
    )
    assert w15["manifest_entries_hash_consistent_with_expected_files"] is True
    for entry in w14["files"].values():
        assert entry["matches"] is True
        assert entry["expected_sha256"] == entry["observed_sha256"]
    for entry in w15["files"].values():
        assert entry["matches"] is True
        assert entry["expected_sha256"] == entry["observed_sha256"]


def test_wave16_baseline_is_intact(report):
    baseline = (
        REPO_ROOT / "r7-evidence/r7-wave16-baseline/FILE-SHA.tsv"
    )
    assert _sha256(baseline) == WAVE16_BASELINE_SHA256
    assert report["source_drift"]["wave16_baseline_manifest_sha256"] == (
        WAVE16_BASELINE_SHA256
    )
    check = next(
        c for c in report["synthetic_checks"] if c["name"] == "wave16_baseline_manifest_intact"
    )
    assert check["passed"] is True
    assert report["source_drift"]["key_contract_source_drift"] == []
    assert report["source_drift"]["drift_check_passed"] is True
    assert report["source_drift"]["additional_drift_found"] is False
    assert report["source_drift"]["additional_drift_paths"] == []


def test_declared_drift_is_exactly_four_paths(report):
    drift = report["source_drift"]
    assert set(drift["declared_allowed_paths"]) == DECLARED_DRIFT_PATHS
    assert drift["declared_drift_complete"] is True
    assert drift["only_declared_paths_drift"] is True
    assert drift["wave15_report_sha256"] == (
        "7bc10a9132ef492da83a1adc9d61b77879e8ccfebcc6cd1a90dfa3eafa140423"
    )
    assert drift["wave15_report_modified_by_agent_a"] is False
    assert drift["wave15_evidence_modified_by_agent_a"] is False
    assert drift["wave15_test_modified_by_agent_a"] is False
    metadata = {item["path"]: item for item in drift["declared_drift_metadata"]}
    assert set(metadata) == DECLARED_DRIFT_PATHS
    for path, item in metadata.items():
        assert item["wave15_pin_sha256"] == WAVE15_PINS[path]
        assert item["wave16_baseline_sha256"] == WAVE15_PINS[path]
        assert item["changed_since_wave15"] is True
        current = _sha256(REPO_ROOT / path)
        assert item["current_sha256"] == current, path
    assert set(drift["observed_drift_paths"]) == DECLARED_DRIFT_PATHS


def test_wave15_regeneration_preserves_report_contents(report):
    regen = report["wave15_report_regeneration"]
    assert regen["classification_equal"] is True
    assert regen["findings_summary_equal"] is True
    assert regen["provenance_matrix_equal"] is True
    assert regen["source_hashes_equal_to_committed"] is False
    assert set(regen["source_hash_drift_paths"]) == DECLARED_DRIFT_PATHS
    assert regen["byte_identical_not_checked"] is True


def test_stored_sf1a_inputs_are_formal_charge_only(report):
    sf1a = report["stored_evidence_recheck"]["sf1a"]
    assert sf1a["candidate_count"] == 4
    assert sf1a["candidate_ids"] == [
        "1gpk_159",
        "1gpk_182",
        "1gpk_194",
        "1gpk_231",
    ]
    assert sf1a["result_status"] == "COMPLETED"
    assert sf1a["result_candidate_count"] == 4
    assert sf1a["result_candidate_rows"] == 4
    assert sf1a["sf1a_partial_charge_or_gasteiger_text_hits"] == []
    for cid, ligand in sf1a["ligands"].items():
        assert ligand["atom_count"] == 37, cid
        assert ligand["topology_atoms"] == 37, cid
        assert ligand["bond_count"] == 39, cid
        assert ligand["topology_bonds"] == 39, cid
        assert ligand["explicit_hydrogen_count"] == 19, cid
        assert ligand["heavy_atom_count"] == 18, cid
        assert ligand["charge_model"] == "formal-charge/1.0.0", cid
        assert ligand["charge_policy"] == "r7-sf1a-formal-charge-only/1.0.0", cid
        assert ligand["formal_charge_count"] == 37, cid
        assert ligand["product_charge_fields_present"] == ["charge_model"], cid
    assert report["stored_evidence_recheck"]["no_partial_charge_values_in_sf1a"] is True


def test_stored_sf1b_context_is_not_product_context(report):
    stored = report["stored_evidence_recheck"]
    sf1b = stored["sf1b"]
    assert sf1b["context_key_count"] == 14
    assert sf1b["product_context_keys_present"] == []
    assert sf1b["proposal_identity_count"] == 4
    assert sf1b["worker_dry_run_contract"] == (
        "r7-sf1b-worker-serialization-dry-run/1.0.0"
    )
    assert sf1b["worker_request_body_present"] is False
    assert sf1b["worker_request_contract_present"] is False
    assert sf1b["evaluator_calls"] == 0
    assert sf1b["scorer_called"] is False
    assert sf1b["worker_dry_run_keys"] == [
        "candidate_ids",
        "contract",
        "evaluator_calls",
        "request_sha256",
        "scorer_called",
        "serialized_bytes",
    ]
    assert stored["stored_product_objects_absent_from_sf1a_sf1b"] is True
    ref = stored["receptor_reference"]
    assert ref["pocket_geometry_present"] is False
    assert "pocket_atom_indices" in ref["pocket_keys_present"]
    assert "pocket_definition_sha256" in ref["pocket_keys_present"]
    assert "center" not in ref["pocket_keys_present"]
    assert "radius" not in ref["pocket_keys_present"]
    assert stored["reference_record"]["product_reference_fields_present"] == []


def test_no_product_or_authority_objects_stored(report):
    scan = report["authority_scan"]
    assert scan["no_product_objects_stored"] is True
    assert scan["no_authority_objects_stored"] is True
    assert scan["product_object_hits"] == []
    assert scan["authority_object_hits"] == []
    assert scan["hits"] == []
    assert scan["parse_errors"] == []
    assert scan["excluded_wave16_prefix"] == (
        "r7-evidence/r7-wave16-agent-a-data-contract/"
    )
    assert scan["scanned_json_files"] >= 150


def test_bridge_source_paths_are_source_only_and_fail_closed(report):
    bridge = report["bridge_source_audit"]
    assert bridge["sha256"] == (
        "417f6a25cb168e11a979bbc6645a274e1bc7e292cd854a53b9efa0fb06b76ff5"
    )
    assert bridge["constants"]["bridge_contract"] == "r7-sf1c-product-bridge/1.0.0"
    assert bridge["constants"]["amendment_contract"] == (
        "r7-sf1c-product-bridge-amendment/1.0.0"
    )
    assert all(bridge["constant_strings_present"].values())
    charge = bridge["charge_path"]
    assert charge["charge_model_name_function"] == "_charge_model_name"
    assert charge["charge_model_name_line"] == 201
    assert charge["gasteiger_function"] == "_gasteiger_partial_charges"
    assert charge["gasteiger_function_line"] == 206
    assert charge["rdkit_compute_line"] == 215
    assert charge["rdkit_iterations"] == 12
    assert charge["throw_on_param_failure"] is True
    assert charge["fails_closed_on_charge_failure"] is True
    assert charge["scientifically_validated_default_false"] is True
    assert charge["claim_safe_default_false"] is True
    assert charge["charge_evidence_class"] == "ChargeModelEvidence"
    assert bridge["ligand_topology_path"]["product_topology_class"] == (
        "ExternalLigandTopology"
    )
    assert bridge["ligand_topology_path"][
        "shared_charge_and_topology_scope_checks"
    ] is True
    assert bridge["pocket_validation"]["requires_pocket_definition"] is True
    assert bridge["pocket_validation"]["requires_known_pocket_scope"] is True
    assert bridge["pocket_validation"]["requires_frame_and_source_artifact"] is True
    authority = bridge["authority"]
    assert authority["class"] == "ProductBridgeAuthority"
    assert authority["line"] == 495
    assert authority["never_invents_fields"] is True
    assert authority["caller_supplied_every_field"] is True
    assert bridge["result_flags"] == {
        "worker_invoked_false": True,
        "scorer_called_false": True,
        "scientifically_validated_false_literal": True,
    }


def test_evidence_tsv_renderers_match_files(report, tool):
    expected = {
        "provenance-matrix.tsv": tool.render_provenance_matrix_tsv(report),
        "finding-status.tsv": tool.render_finding_status_tsv(report),
        "request-blocker-status.tsv": tool.render_request_blocker_tsv(report),
    }
    for name, rendered in expected.items():
        path = EVIDENCE_DIR / name
        assert path.is_file(), path
        assert path.read_text(encoding="utf-8") == rendered, name


def test_report_and_test_log_and_no_execution_files_exist():
    assert (EVIDENCE_DIR / "audit-report.json").is_file()
    assert (EVIDENCE_DIR / "README.md").is_file()
    assert (EVIDENCE_DIR / "no-execution-statement.md").is_file()
    assert (EVIDENCE_DIR / "test-log.txt").is_file()
    assert (EVIDENCE_DIR / "verification-report.json").is_file()
    assert (EVIDENCE_DIR / "FILE-SHA.tsv").is_file()
    verification = json.loads((EVIDENCE_DIR / "verification-report.json").read_text())
    assert verification["schema"] == "r7-wave16-agent-a-verification-report/1.0.0"
    assert verification["agent"] == "Agent A"
    report = json.loads((EVIDENCE_DIR / "audit-report.json").read_text())
    assert report["no_real_execution_statement"].startswith("No real scoring")
    readme = (EVIDENCE_DIR / "README.md").read_text(encoding="utf-8")
    assert "116" in readme
    assert "9 blocker" in readme and "1 gap" in readme
    no_exec = (EVIDENCE_DIR / "no-execution-statement.md").read_text(encoding="utf-8")
    assert "No real scoring" in no_exec
    assert "worker_calls" in no_exec


def test_evidence_file_sha_manifest_covers_payload_and_matches():
    manifest = EVIDENCE_DIR / "FILE-SHA.tsv"
    lines = [
        line
        for line in manifest.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert lines
    assert lines[0].split("\t")[0] in {"sha256", "path"}
    entries = [line.split("\t") for line in lines[1:]]
    paths = {entry[-1] for entry in entries}
    required = {
        "docs/r7/R7-SF1C-DATA-CONTRACT-WAVE16.md",
        "tools/r7/audit_sf1b_sf1c_data_contract_wave16.py",
        "tests/unit/test_r7_wave16_data_contract.py",
        "r7-evidence/r7-wave16-agent-a-data-contract/README.md",
        "r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json",
        "r7-evidence/r7-wave16-agent-a-data-contract/provenance-matrix.tsv",
        "r7-evidence/r7-wave16-agent-a-data-contract/finding-status.tsv",
        "r7-evidence/r7-wave16-agent-a-data-contract/request-blocker-status.tsv",
        "r7-evidence/r7-wave16-agent-a-data-contract/verification-report.json",
        "r7-evidence/r7-wave16-agent-a-data-contract/no-execution-statement.md",
        "r7-evidence/r7-wave16-agent-a-data-contract/test-log.txt",
    }
    assert required <= paths
    assert all(
        line.split("\t")[-1] != "r7-evidence/r7-wave16-agent-a-data-contract/FILE-SHA.tsv"
        for line in lines[1:]
    )
    for digest, path in entries:
        full = REPO_ROOT / path
        assert full.is_file(), path
        assert _sha256(full) == digest, path
