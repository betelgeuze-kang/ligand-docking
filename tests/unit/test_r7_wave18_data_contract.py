"""Synthetic/read-only checks for the Wave 18 SF-1B -> SF-1C contract audit."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = REPO_ROOT / "tools/r7/audit_sf1b_sf1c_data_contract_wave18.py"
WAVE17_REPORT = REPO_ROOT / "r7-evidence/r7-wave17-agent-a-data-contract/audit-report.json"
WAVE18_DIR = REPO_ROOT / "r7-evidence/r7-wave18-agent-a-data-contract"
SF1A_RUN = REPO_ROOT / "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"
SF1B_REENTRY = REPO_ROOT / "r7-evidence/r7-sf1b-1gpk-001/reentry.json"
WAVE16_TOOL = REPO_ROOT / "tools/r7/audit_sf1b_sf1c_data_contract_wave16.py"


def _load_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool() -> Any:
    return _load_module(TOOL_PATH, "r7_wave18_data_contract_audit_for_test")


@pytest.fixture(scope="module")
def report(tool: Any) -> dict[str, Any]:
    return tool.build_report()


def _canonical_sha(payload: object) -> str:
    blob = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def test_wave17_scope_and_116_rows_are_preserved(report: dict[str, Any]) -> None:
    wave17 = json.loads(WAVE17_REPORT.read_text(encoding="utf-8"))
    assert len(report["findings"]) == 15
    assert set(report["findings"]) == set(wave17["findings"])
    assert len(report["provenance_matrix"]) == 116
    assert len(report["request_blockers"]) == 16
    assert report["wave17_reference"]["finding_ids"] == list(wave17["findings"])
    assert report["classification"]["open_finding_ids"] == [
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


def test_only_the_four_wave18_classification_labels_are_used(report: dict[str, Any]) -> None:
    classes = report["classification"]
    assert classes["row_status_counts"] == {
        "SOURCE_CONVERTER_VERIFIED": 58,
        "RUNTIME_REQUIRED": 33,
        "AUTHORITY_REQUIRED": 21,
        "SCIENTIFIC_REQUIRED": 4,
    }
    assert classes["primary_class_counts"] == {
        "SOURCE_CONVERTER_VERIFIED": 0,
        "RUNTIME_REQUIRED": 3,
        "AUTHORITY_REQUIRED": 5,
        "SCIENTIFIC_REQUIRED": 1,
    }
    assert classes["required_class_counts"] == {
        "RUNTIME_REQUIRED": 9,
        "AUTHORITY_REQUIRED": 5,
        "SCIENTIFIC_REQUIRED": 2,
    }
    assert classes["remaining_before_wave18"] == {"blockers": 8, "gaps": 1, "total": 9}
    assert classes["remaining_after_wave18"] == {"blockers": 8, "gaps": 1, "total": 9}
    assert classes["closed_in_wave18"] == []
    allowed = {
        "SOURCE_CONVERTER_VERIFIED",
        "RUNTIME_REQUIRED",
        "AUTHORITY_REQUIRED",
        "SCIENTIFIC_REQUIRED",
    }
    for info in classes["finding_classes"].values():
        assert info["primary_class"] in allowed
        assert info["primary_class"] in info["required_classes"]
        assert info["source_converter_closable"] is False
    for row in report["provenance_matrix"]:
        assert row["wave18_row_class"] in allowed
    row_114 = report["provenance_matrix"][113]
    assert row_114["wave18_row_class"] == "AUTHORITY_REQUIRED"
    assert row_114["wave18_row_stored_evidence_only"] is True
    assert row_114["wave18_row_source_converter_verified"] is False


def test_open_findings_are_reclassified_but_not_closed(report: dict[str, Any]) -> None:
    for finding_id in report["classification"]["open_finding_ids"]:
        finding = report["findings"][finding_id]
        assert finding["wave18_status"] == "OPEN_RECLASSIFIED_NO_CLOSURE"
        assert finding["wave18_closed"] is False
        assert finding["wave18_source_converter_closable"] is False
        assert finding["product_value_materialized"] is False
        assert finding["scientifically_validated"] is False
        info = report["classification"]["finding_classes"][finding_id]
        assert info["unresolved_row_indices"]
        assert info["closure_scope"].startswith(("Partial only:", "None:"))
    assert (
        report["classification"]["finding_classes"]["CTX-SCHEMA-001"]["primary_class"]
        == "AUTHORITY_REQUIRED"
    )
    assert (
        report["classification"]["finding_classes"]["LIGAND-CHARGE-001"]["primary_class"]
        == "SCIENTIFIC_REQUIRED"
    )
    assert (
        report["classification"]["finding_classes"]["CANDIDATE-INGESTION-001"][
            "primary_class"
        ]
        == "AUTHORITY_REQUIRED"
    )
    assert report["classification"]["finding_classes"]["LIGAND-TOPOLOGY-001"][
        "required_classes"
    ] == ["RUNTIME_REQUIRED"]


def test_reference_closure_is_preserved_not_reopened(report: dict[str, Any]) -> None:
    wave17 = json.loads(WAVE17_REPORT.read_text(encoding="utf-8"))
    reference = report["findings"]["LIGAND-REFERENCE-001"]
    assert reference["wave18_closed"] is True
    assert reference["wave18_primary_class"] == "SOURCE_CONVERTER_VERIFIED"
    assert reference["wave18_required_classes"] == []
    assert reference["wave18_status"] == "RESOLVED_WAVE17_SOURCE_CONVERTER_PRESERVED"
    assert report["classification"]["remaining_after_wave18"]["total"] == 9
    assert reference["wave18_status"] != "OPEN_RECLASSIFIED_NO_CLOSURE"
    assert report["source_converter_verification"]["wave17_reference_closure_preserved"]
    assert (
        report["source_converter_verification"][
            "wave17_reference_binding_fingerprint_sha256"
        ]
        == wave17["wave17_artifacts"]["reference_binding_fingerprint_sha256"]
    )
    for finding_id in (
        "CONTRACT-CONFLICT-001",
        "PRODUCT-WORKER-BUG-001",
        "DOC-CONTRACT-001",
        "RECEPTOR-DIGEST-001",
        "CANDIDATE-SCOPE-001",
    ):
        assert report["findings"][finding_id]["wave18_status"] == (
            "RESOLVED_PRIOR_WAVE_PRESERVED"
        )


def test_source_converted_structures_are_recomputed_independently(
    report: dict[str, Any],
) -> None:
    context = json.loads(SF1B_REENTRY.read_text(encoding="utf-8"))["context"]
    candidate_ids = sorted(pair[0] for pair in context["ligand_system_sha256"])
    verification = report["source_converter_verification"]
    assert candidate_ids == verification["candidate_ids"]
    assert verification["candidate_count"] == 4
    assert verification["candidate_atom_counts"] == [37, 37, 37, 37]
    assert verification["candidate_bond_counts"] == [39, 39, 39, 39]
    assert verification["formal_charge_models"] == ["formal-charge/1.0.0"]
    assert verification["formal_charge_policies"] == ["r7-sf1a-formal-charge-only/1.0.0"]
    assert verification["partial_charge_field_names_in_sf1a"] == []
    assert verification["topology_all_same_structure"] is True
    assert verification["sf1b_context_key_count"] == 14
    assert verification["sf1b_context_has_product_field_names"] == []
    assert verification["sf1b_context_has_scorer_field_names"] == []
    assert verification["worker_dry_run_has_request_body"] is False
    assert verification["sf1a_result_status"] == "COMPLETED"
    assert verification["sf1a_result_candidate_count"] == 4
    assert verification["sf1a_result_scorer_called"] is False
    assert verification["sf1a_result_evaluator_calls"] is None
    assert verification["pocket_atom_count"] == 4162
    assert verification["receptor_atom_count"] == 4162

    symbols = {
        1: "H", 5: "B", 6: "C", 7: "N", 8: "O", 9: "F", 14: "Si",
        15: "P", 16: "S", 17: "Cl", 35: "Br", 53: "I",
    }
    checks = {check["candidate_id"]: check for check in verification["topology_structure_checks"]}
    for candidate_id in candidate_ids:
        topology = json.loads(
            (SF1A_RUN / "ligands" / candidate_id / "topology.json").read_text(
                encoding="utf-8"
            )
        )
        candidate = json.loads(
            (SF1A_RUN / "candidate_arrays" / f"{candidate_id}.json").read_text(
                encoding="utf-8"
            )
        )
        elements = [symbols[int(atom["atomic_number"])] for atom in topology["atoms"]]
        bonds = sorted(
            [min(int(b["begin"]), int(b["end"])), max(int(b["begin"]), int(b["end"]))]
            for b in topology["bonds"]
        )
        formal_charges = [int(atom["formal_charge"]) for atom in topology["atoms"]]
        structure_sha = _canonical_sha(
            {
                "schema_id": "betelgeuze.r7_sf_external_ligand_topology/1.0.0",
                "elements": elements,
                "bonds": bonds,
                "formal_charges": formal_charges,
            }
        )
        mapping_sha = _canonical_sha(
            {
                "schema_id": "betelgeuze.r7_sf_external_atom_mapping/1.0.0",
                "atom_mapping": list(range(len(elements))),
            }
        )
        fingerprint = _canonical_sha(
            {
                "schema_id": "betelgeuze.engine_v2_pose_coordinates/1.1.0",
                "coordinates": {
                    "shape": [len(candidate["prepared_coordinates"]), 3],
                    "values_hex": [
                        float(value).hex()
                        for row in candidate["prepared_coordinates"]
                        for value in row
                    ],
                },
            }
        )
        assert structure_sha == checks[candidate_id]["structure_sha256"]
        assert mapping_sha == checks[candidate_id]["mapping_sha256"]
        assert fingerprint == checks[candidate_id]["coordinate_evidence_sha256"]
        assert checks[candidate_id]["structure_matches_wave17"] is True
        assert checks[candidate_id]["mapping_matches_wave17"] is True
        assert checks[candidate_id]["coordinate_evidence_matches_wave17"] is True


def test_no_authority_or_scientific_value_is_claimed(report: dict[str, Any]) -> None:
    verification = report["source_converter_verification"]
    assert verification["wave17_reference_validation"][
        "reference_coordinate_digest_matches_stored"
    ] is True
    assert verification["wave17_reference_validation"][
        "receptor_matches_sf1b_identity"
    ] is True
    for finding in report["findings"].values():
        assert finding["product_value_materialized"] is False
        assert finding["scientifically_validated"] is False
    for row in report["provenance_matrix"]:
        assert row["product_value_materialized"] is False
        assert row["scientifically_validated"] is False
        assert row["must_not_invent"] is not None
    assert report["report_self_scan"]["no_full_product_or_authority_object_shape"] is True
    assert report["report_self_scan"]["product_authority_object_hits"] == []
    assert report["source_converter_verification"]["partial_charge_field_names_in_sf1a"] == []


def test_evidence_manifests_baseline_and_source_hashes(report: dict[str, Any]) -> None:
    baseline = report["baseline"]
    assert baseline["sha256"] == baseline["expected_sha256"]
    assert baseline["entry_count"] == 503
    assert baseline["matches_expected"] is True
    for name in ("wave14", "wave15", "wave16", "wave17"):
        assert report["evidence_manifests"][name]["evidence_all_match"] is True
    # Wave 15's manifest also pins a control test outside the evidence
    # directory; MAIN's allowed control-test update is reported, not hidden.
    wave15_manifest = report["evidence_manifests"]["wave15"]
    assert wave15_manifest["entry_count"] == 6
    assert wave15_manifest["evidence_entry_count"] == 3
    assert [item["path"] for item in wave15_manifest["mismatches"]] == [
        "tests/unit/test_r7_wave15_data_contract.py"
    ]
    assert all(item["exists"] for item in report["source_hashes"].values())
    assert all(
        item["sha256"] for item in report["source_hashes"].values() if item["exists"]
    )
    # Agent A's own Wave18 artifacts and baseline changes are reported, not hidden.
    assert report["baseline_drift"]["mismatch_count"] == len(
        report["baseline_drift"]["mismatch_paths"]
    )
    assert "tools/r7/audit_sf1b_sf1c_data_contract_wave18.py" in report["source_hashes"]


def test_evidence_views_match_report(report: dict[str, Any]) -> None:
    assert WAVE18_DIR.is_dir()
    audit = json.loads((WAVE18_DIR / "audit-report.json").read_text(encoding="utf-8"))
    assert audit["classification"] == report["classification"]
    with (WAVE18_DIR / "provenance-matrix.tsv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    assert len(rows) == 116
    assert [int(row["row_index"]) for row in rows] == list(range(1, 117))
    assert [row["wave18_row_class"] for row in rows] == [
        row["wave18_row_class"] for row in report["provenance_matrix"]
    ]
    assert all(row["wave18_row_evidence_refs"] for row in rows)
    with (WAVE18_DIR / "finding-status.tsv").open(encoding="utf-8", newline="") as handle:
        finding_rows = list(csv.DictReader(handle, delimiter="\t"))
    assert len(finding_rows) == 15
    assert {row["finding_id"] for row in finding_rows} == set(report["findings"])
    with (WAVE18_DIR / "request-blocker-status.tsv").open(
        encoding="utf-8", newline=""
    ) as handle:
        request_rows = list(csv.DictReader(handle, delimiter="\t"))
    assert len(request_rows) == 16
    assert {row["blocker_id"] for row in request_rows} == {
        row["blocker_id"] for row in report["request_blockers"]
    }


def test_frozen_wave16_scanner_sees_no_product_or_authority_objects() -> None:
    scanner = _load_module(WAVE16_TOOL, "r7_wave16_scanner_for_wave18_test")
    scan = scanner._scan_stored_objects()
    assert scan["parse_errors"] == []
    assert scan["no_product_objects_stored"] is True
    assert scan["no_authority_objects_stored"] is True
    assert scan["product_object_hits"] == []
    assert scan["authority_object_hits"] == []
