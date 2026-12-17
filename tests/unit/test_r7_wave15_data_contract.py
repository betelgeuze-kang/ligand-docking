"""Wave 15 Agent A data-contract tests: synthetic checks only.

These tests load the read-only audit tool and its generated report.  They do
not build a real product bridge object, invoke a worker/scorer, run SP-1C,
dock, evaluate CASF, or perform molecular computation.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = ROOT / "tools/r7/audit_sf1b_sf1c_data_contract_wave15.py"
WAVE15_REPORT = (
    ROOT / "r7-evidence/r7-wave15-agent-a-data-contract/audit-report.json"
)
# Wave 15 evidence is frozen.  Wave 16 and Wave 17 necessarily change the
# execution controls and their regression tests; these exact transitions are
# declared here instead of regenerating (and thereby rewriting) Wave 15
# evidence.  The left side is the pin recorded in the frozen Wave 15 report;
# the right side is the accepted current source.
WAVE16_DECLARED_DRIFT = {
    "betelgeuze_engine_v2/docking/external_real_scorer_entry.py": (
        "dfa8661956ddde6b59a278e484216f6cdbbfe744fc3d54946efe0f5f1000ad3a",
        "85eca59c04c7b130c2dd4d925d572f8c7fedb455df86067734be863d7ec34e9d",
    ),
    "betelgeuze_engine_v2/docking/external_scoring_runner.py": (
        "49f48bfea6ef176a868290aa546a0820fba9d7b20f36d5f21aabadc5016517a0",
        "ed3e6bfa0a8fbb1471e5d50b619231f2bcbe218a1150a50be8ccecca27435e1f",
    ),
    "tests/unit/test_r7_wave15_execution_controls.py": (
        "a48070ec0e29a6325b65fff9f0184cff0c702f5303afb61d94015b1f377165cd",
        "4927759f62407cdfb6fb62fdcc118202f0da7d671aa993ac547a3eda4264ecdd",
    ),
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_tool():
    spec = importlib.util.spec_from_file_location(
        "r7_wave15_data_contract_audit", TOOL_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


AUDIT = _load_tool()


@pytest.fixture(scope="module")
def report() -> dict:
    return AUDIT.build_report()


def _check(report: dict, name: str) -> dict:
    matches = [
        check for check in report["synthetic_checks"] if check["name"] == name
    ]
    assert len(matches) == 1, f"expected one check named {name}, got {len(matches)}"
    return matches[0]


def test_all_remaining_findings_have_conservative_matrix_rows(report: dict) -> None:
    expected_ids = [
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
    ]
    rows = report["provenance_matrix"]
    assert rows
    assert report["classification"]["matrix_consistent"] is True
    assert report["findings"]["wave14_remaining_ids"] == expected_ids
    for finding_id in expected_ids:
        selected = [row for row in rows if finding_id in row["finding_ids"]]
        assert selected, f"no matrix rows for {finding_id}"
        assert all(
            row["verification_status"]
            in {
                "synthetic verified",
                "source-implemented but not materialized",
                "unresolved",
                "requires caller or scientific authority",
            }
            for row in selected
        )
        assert all(row["must_not_invent"] for row in selected)
        assert all(row["product_value_materialized"] is False for row in selected)
        assert all(row["scientifically_validated"] is False for row in selected)
        assert all(row["evidence"] for row in selected)


def test_no_finding_is_closed_by_synthetic_checks_alone(report: dict) -> None:
    classification = report["classification"]
    assert classification["resolved_in_wave15"] == []
    assert len(classification["remaining"]) == 10
    assert len(classification["remaining_blockers"]) == 9
    assert classification["remaining_gaps"] == ["PRODUCT-INTEGRATION-001"]
    assert classification["product_value_materialized_rows"] == 0
    assert classification["scientifically_validated_rows"] == 0
    assert report["findings"]["resolved_count_total_preserved_from_wave14"] == 5
    assert report["findings"]["total_findings"] == 15
    assert "Synthetic checks alone never close a finding" in report["findings"][
        "closure_criterion"
    ]


def test_all_synthetic_checks_pass(report: dict) -> None:
    counts = report["synthetic_check_counts"]
    assert counts["failed"] == 0
    assert counts["passed"] == counts["total"] == 13
    assert all(check.get("passed") is True for check in report["synthetic_checks"])


def test_wave14_evidence_is_immutable(report: dict) -> None:
    check = _check(report, "wave14_evidence_immutable")
    assert check["passed"] is True
    assert check["wave14_immutable"] is True
    for name, expected in AUDIT.WAVE14_EVIDENCE_SHA256.items():
        assert check["observed"][name]["expected"] == expected
        assert check["observed"][name]["observed"] == expected


def test_wave14_classification_has_not_drifted(report: dict) -> None:
    check = _check(report, "wave14_classification_no_drift")
    assert check["passed"] is True
    assert check["changed_remaining_gaps"] == []
    assert check["classification_summary_equal"] is True
    assert check["current_summary"]["remaining_count"] == 10
    assert check["current_summary"]["remaining_blocker_count"] == 9
    assert check["current_summary"]["remaining_gap_count"] == 1
    assert check["current_summary"]["resolved_count"] == 5


def test_amendment_documentation_discrepancy_is_preserved(report: dict) -> None:
    """MAIN keeps the Wave 14-pinned amendment text unchanged.

    The report records the 46-character wording as a documentation discrepancy
    instead of rewriting that document.  This test prevents the report from
    silently claiming a correction that is not present on disk.
    """

    check = _check(report, "key_source_hashes_unchanged")
    assert check["passed"] is True
    assert check["mismatches"] == []
    assert check["checked"] == list(AUDIT.KEY_CONTRACT_SOURCES)
    assert report["source_hashes"][AUDIT.AMENDMENT] == (
        "490580b2947fd593430feed8c1f7364a7bd13ce7ce51cfa68b8d75af6ee5b778"
    )

    risks = "\n".join(report["residual_risks"])
    assert "46-character" in risks
    assert "64-hex sha256" in risks
    assert "490580b2" in risks
    assert "DOC-CONTRACT-001" in risks
    assert "intentionally left unedited" in risks

    regeneration = report["wave14_report_regeneration"]
    assert regeneration["remaining_gaps_equal"] is True
    assert regeneration["classification_summary_equal"] is True
    assert regeneration["remaining_gap_evidence_drift"] == []


def test_stored_sf1b_evidence_has_no_product_objects(report: dict) -> None:
    check = _check(report, "stored_evidence_recheck")
    assert check["passed"] is True
    assert check["stored_product_object_presence"]
    assert all(value is False for value in check["stored_product_object_presence"].values())
    assert check["worker_dry_run_evaluator_calls"] == 0
    assert check["worker_dry_run_scorer_called"] is False
    assert check["product_top_level_keys"] == []
    assert check["reviewed_inputs_unchanged"] is True
    assert check["reviewed_inputs_checked"] == 12
    assert check["worker_dry_run_keys"] == AUDIT.EXPECTED_STORED_DRYRUN_KEYS
    assert check["worker_dry_run_contract"] == (
        "r7-sf1b-worker-serialization-dry-run/1.0.0"
    )


def test_product_context_schema_is_not_sf1b_context_schema(report: dict) -> None:
    check = _check(report, "context_schema")
    assert check["passed"] is True
    assert check["product_contract"] == "r7-sf-external-scoring-context/1.0.0"
    assert check["stored_sf1b_context_contract"] == "r7-sf1b-prepared-context/1.1.0"
    assert check["schema_id"] == "betelgeuze.r7_sf_external_scoring_context/1.0.0"
    assert check["dataclass_field_count"] == 14
    assert check["to_dict_key_count"] == 15
    assert check["schema_id_present_only_in_product"] is True
    assert check["missing_product_context_fields"] == AUDIT.EXPECTED_MISSING_CONTEXT_FIELDS
    assert check["extra_non_schema_keys"] == []


def test_charge_digest_contract_never_claims_scientific_validation(report: dict) -> None:
    check = _check(report, "charge_digest")
    assert check["passed"] is True
    assert check["digest_schema_id"] == "r7-sf1c-partial-charge-digest/1.0.0"
    assert check["digest_matches_expected_payload"] is True
    assert check["model_sensitive"] is True
    assert check["scientifically_validated"] is False
    assert check["claim_safe"] is False
    assert "total_charge_e_binary64_hex" in check["evidence_to_dict_keys"]


def test_proposal_identity_is_not_sf1b_proposal_identity(report: dict) -> None:
    check = _check(report, "proposal_scheme_non_equivalence")
    assert check["passed"] is True
    assert check["product_fingerprint_sensitive_to_index"] is True
    assert check["product_fingerprint_differs_from_sf1b_identity"] is True
    assert check["product_proposal_fingerprint"] != check[
        "sf1b_candidate_proposal_identity"
    ]
    assert check["product_proposal_schema_id"] == (
        "betelgeuze.engine_v2_docking_proposal/2.1.0"
    )
    assert check["sf1b_proposal_binding_contract"] == (
        "r7-sf1b-candidate-proposal-binding/1.0.0"
    )


def test_topology_reference_and_pose_schemes_do_not_silently_default(
    report: dict,
) -> None:
    topology = _check(report, "topology_identity")
    assert topology["passed"] is True
    assert topology["structure_independent_of_system_digest"] is True
    assert topology["structure_sensitive_to_formal_charges"] is True
    assert "coordinates" not in topology["to_dict_keys"]
    assert "partial_charges" not in topology["to_dict_keys"]

    reference = _check(report, "reference_identity")
    assert reference["passed"] is True
    assert reference["mapping_sensitive"] is True
    assert reference["schema_id"] == "betelgeuze.r7_sf_external_reference_binding/1.0.0"

    pose = _check(report, "pose_identity")
    assert pose["passed"] is True
    assert pose["successor_without_receipt_rejected"] is True
    assert pose["original_with_receipt_rejected"] is True
    assert pose["class_default_atom_mapping_is_none"] is True
    assert pose["class_default_proposal_index"] == 0
    assert pose["proposal_index_0_identity"] != pose["successor_identity"]


def test_worker_request_is_product_contract_and_requires_all_caller_fields(
    report: dict,
) -> None:
    constants = _check(report, "source_contract_constants")
    assert constants["passed"] is True
    assert constants["worker_request_contract"] == (
        "r7-sf1-native-scorer-worker-request/1.0.0"
    )
    assert constants["worker_request_contract"] == constants[
        "wave14_product_worker_request_contract"
    ]
    assert constants["stored_sf1b_context_contract"] == (
        "r7-sf1b-prepared-context/1.1.0"
    )

    signatures = _check(report, "required_caller_signatures")
    assert signatures["passed"] is True
    assert signatures["receptor_margin_angstrom_default"] == 4.0
    assert set(signatures["build_product_bridge_required"]) == {
        "loaded",
        "authority",
        "scorer_pin",
        "scorer_config",
        "backend_options",
        "backend_receipt",
        "pocket",
    }
    assert set(signatures["build_worker_payload_required"]) == {
        "external_proposal",
        "context",
        "scorer_pin",
        "scorer_config",
        "scorer_backend",
        "backend_options",
        "backend_receipt",
        "target",
        "authority_input_receipt_sha256",
    }
    assert set(signatures["prepare_target_scoring_inputs_required"]) == {
        "target_id",
        "loader",
        "registry",
        "scorer_pin",
    }
    assert set(signatures["prepare_candidate_scoring_input_required"]) == {
        "candidate",
        "prepared_target",
    }


def test_bridge_passes_identity_mapping_index_units_and_target_explicitly(
    report: dict,
) -> None:
    check = _check(report, "bridge_explicit_nondefaults")
    assert check["passed"] is True
    assert all(check["markers"].values())
    assert check["markers"]["explicit_identity_atom_mapping"] is True
    assert check["markers"]["explicit_pose_proposal_index"] is True
    assert check["markers"]["explicit_target_margin"] is True
    assert check["markers"]["explicit_angle_units"] is True


def test_report_declares_no_real_execution_and_keeps_residual_risks(
    report: dict,
) -> None:
    statement = report["no_real_execution_statement"]
    assert "no real scoring" in statement
    assert "no docking" in statement
    assert "no real product bridge object was built" in statement.lower()
    assert report["mode"] == "synthetic contract validation only"
    risks = "\n".join(report["residual_risks"])
    assert "All 9 remaining blockers and the 1 integration gap are unresolved" in risks
    assert "scientifically validated" in risks
    assert "pocket object is not supplied" in risks
    assert "SF-1C" in risks and "HOLD" in risks
    regeneration = report["wave14_report_regeneration"]
    assert regeneration["remaining_gaps_equal"] is True
    assert regeneration["classification_summary_equal"] is True
    assert isinstance(regeneration["changed_source_files_vs_wave14"], list)


def test_committed_report_binds_current_shared_source_and_test_pins(
    report: dict,
) -> None:
    """The committed report must bind the current shared sources and tests.

    Wave 14 and Wave 15 evidence is immutable and keeps its historical pins.
    Wave 16 has exactly one declared drift set for the execution controls and
    their tests.  Every other pin must still match both a fresh generation and
    the files on disk.  A later undeclared source/test edit must regenerate the
    Wave 15 report (which is forbidden) or fail here instead of silently
    leaving stale pins behind.  This test file is allowed to drift from its
    Wave 15 pin because a file cannot contain its own post-edit hash.
    """

    committed = json.loads(WAVE15_REPORT.read_text(encoding="utf-8"))
    assert set(committed["source_hashes"]) == set(report["source_hashes"])
    assert set(AUDIT.SHARED_EXECUTION_SOURCE_PINS) <= set(
        committed["source_hashes"]
    )
    assert set(AUDIT.WAVE15_TEST_PINS) <= set(committed["source_hashes"])
    self_relative = Path(__file__).resolve().relative_to(ROOT).as_posix()
    for relative, digest in committed["source_hashes"].items():
        current = report["source_hashes"][relative]
        if relative == self_relative:
            assert current == _sha256(ROOT / relative), relative
            continue
        declared = WAVE16_DECLARED_DRIFT.get(relative)
        if declared is not None:
            old_digest, new_digest = declared
            assert digest == old_digest, relative
            assert current == new_digest, relative
            assert current == _sha256(ROOT / relative), relative
        else:
            assert current == digest, relative
            assert current == _sha256(ROOT / relative), relative
