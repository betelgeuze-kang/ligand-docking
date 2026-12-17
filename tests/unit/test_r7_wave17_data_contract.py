"""Wave17 data-contract audit tests (synthetic only, no real execution)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = ROOT / "tools/r7/audit_sf1b_sf1c_data_contract_wave17.py"
EVIDENCE = ROOT / "r7-evidence/r7-wave17-agent-a-data-contract"

import sys

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from betelgeuze_engine_v2.molecular.models import StructureProvenance


def _load_tool():
    spec = importlib.util.spec_from_file_location("r7_wave17_tool", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load_tool()


@pytest.fixture(scope="module")
def report(tool):
    return tool.build_report()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_report_schema_and_no_execution(report):
    assert report["schema"] == "r7-wave17-sf1b-sf1c-data-contract-audit/1.0.0"
    assert report["generated_by"] == "tools/r7/audit_sf1b_sf1c_data_contract_wave17.py"
    assert "no scorer" in report["no_real_execution_statement"].lower()
    assert "no authority" in report["no_real_execution_statement"].lower()
    assert report["baseline"]["matches_expected"] is True
    assert report["baseline"]["entry_count"] == 495
    assert report["classification"]["total_rows"] == 116


def test_all_15_findings_and_remaining_counts(report):
    statuses = report["classification"]["finding_status"]
    assert len(statuses) == 15
    assert statuses["LIGAND-REFERENCE-001"] == "RESOLVED_IN_WAVE17_SOURCE_CONVERTER_SCOPE"
    assert statuses["CTX-SCHEMA-001"] == "OPEN"
    assert statuses["PRODUCT-INTEGRATION-001"] == "OPEN"
    assert report["remaining_after_wave17"] == {"blockers": 8, "gaps": 1, "total": 9}


def test_classification_sets_complete_and_disjoint(tool):
    sets = (tool.A_ROWS, tool.B_ROWS, tool.C_ROWS, tool.D_ROWS)
    combined = set().union(*sets)
    assert combined == set(range(1, 117))
    assert sum(len(s) for s in sets) == 116
    assert len(tool.A_ROWS) == 1
    assert len(tool.B_ROWS) == 58
    assert len(tool.C_ROWS) == 33
    assert len(tool.D_ROWS) == 24
    assert tool.REFERENCE_CLOSING_ROWS == frozenset(range(32, 38))


def test_provenance_matrix_has_116_rows_and_wave17_columns(report):
    rows = report["provenance_matrix"]
    assert len(rows) == 116
    assert [r["row_index"] for r in rows] == list(range(1, 117))
    assert {r["wave17_category"] for r in rows} == {
        "A_STORED_EVIDENCE_ONLY",
        "B_SOURCE_CONVERTER",
        "C_RUNTIME_OBSERVATION_REQUIRED",
        "D_SCIENTIFIC_OR_AUTHORITY_DECISION_REQUIRED",
    }
    assert all(r["scientifically_validated"] is False for r in rows)


def test_reference_binding_closure_and_ligand_validation(report):
    classification = report["classification"]
    ref = report["wave17_artifacts"]["reference_binding_facts"]
    validation = report["wave17_artifacts"]["reference_validation"]
    assert classification["reference_finding_closed_at_source_converter_scope"] is True
    assert validation["receptor_matches_sf1b_identity"] is True
    assert validation["reference_coordinate_digest_matches_stored"] is True
    assert validation["reference_coordinate_digest"] == "76e9be5eee08fbe61c86aa7cfa4460c275222b5e306c821a3a49342b863e8de1"
    assert ref["reference_frame_id"].startswith("r7-sf1c-frame-v1-")
    assert ref["reference_coordinate_sha256"] == validation["reference_coordinate_digest"]
    assert all(item["matches_stored_sf1b_context"] is True for item in report["wave17_artifacts"]["ligand_system_checks"])
    assert report["wave17_artifacts"]["ligand_topology_all_same_structure"] is True


def test_evidence_immutability(wave14=None):
    manifests = ROOT / "r7-evidence"
    for name in ("r7-wave14-agent-a-data-contract", "r7-wave15-agent-a-data-contract", "r7-wave16-agent-a-data-contract"):
        manifest = manifests / name / "FILE-SHA.tsv"
        for line in manifest.read_text().splitlines():
            if line.startswith("sha256") or not line.strip():
                continue
            expected, rel = line.split("\t", 1)
            target = (manifest.parent / rel) if "/" not in rel else (ROOT / rel)
            if not target.exists():
                continue
            if rel.startswith("tests/") or rel.startswith("tools/") or rel.startswith("docs/"):
                continue
            assert _sha(target) == expected, f"evidence changed: {name}/{rel}"


def test_synthetic_all_atom_conversion_is_deterministic(tool):
    topology = {
        "atoms": [
            {"index": 0, "name": "C1", "element": "C", "atomic_number": 6, "formal_charge": 0, "aromatic": False, "residue_identity": None},
            {"index": 1, "name": "H1", "element": "H", "atomic_number": 1, "formal_charge": 0, "aromatic": False, "residue_identity": None},
        ],
        "bonds": [{"begin": 0, "end": 1, "order": "SINGLE", "aromatic": False}],
    }
    provenance = StructureProvenance(
        source_format="synthetic", source_id="synthetic-1", source_sha256="0" * 64,
        parser_name="synthetic", parser_version="1.0.0",
        operations=("synthetic",), parent_sha256=(),
        source_digest_verified=True, transformation_chain_verified=True,
    )
    first = tool._all_atom_system(topology, [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], system_id="synthetic-1", provenance=provenance, residue_name="LIG", hetero=True)
    second = tool._all_atom_system(topology, [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]], system_id="synthetic-1", provenance=provenance, residue_name="LIG", hetero=True)
    assert first.atoms[0].name == "C1"
    assert first.bonds[0].order == 1.0
    assert tool.canonical_system_sha256(first) == tool.canonical_system_sha256(second)


def test_pose_and_proposal_helpers_use_product_schemas(tool):
    mapping = [0, 1]
    assert tool._mapping_sha(mapping) == tool._sha({"schema_id": tool.MAPPING_SCHEMA, "atom_mapping": mapping})
    fp = tool._coordinate_fingerprint([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    assert isinstance(fp, str) and len(fp) == 64
    assert tool.ADAPTER_CONTRACT == "r7-sf-external-pose-adapter/1.0.0"
    assert tool.PROPOSAL_SCHEMA == "betelgeuze.engine_v2_docking_proposal/2.1.0"


def test_committed_evidence_files_present_and_hashed():
    for name in ("audit-report.json", "provenance-matrix.tsv", "finding-status.tsv", "request-blocker-status.tsv", "README.md", "no-execution-statement.md", "FILE-SHA.tsv"):
        assert (EVIDENCE / name).is_file(), name
    assert not (EVIDENCE / "materialized-reference-binding.jsonl").exists()
    data = json.loads((EVIDENCE / "audit-report.json").read_text())
    assert data["remaining_after_wave17"]["blockers"] == 8
    artifacts = data["wave17_artifacts"]
    assert artifacts["reference_binding_fingerprint_sha256"] == "cde546025e1b2c745963265f0d0a5a96e40011d09e7032d803db56112ac11e9f"
    assert "reference_binding" not in artifacts
    assert "reference_binding_json" not in artifacts
    assert "schema_id" not in artifacts["context_core_partial"]
    assert "schema_id" not in artifacts["proposal_surface_partial"]
    assert "coordinates" not in artifacts["pose_inputs"][0]
    assert "elements" not in artifacts["ligand_topology_structures"][0]
    assert data["evidence_persistence_policy"].startswith("No ExternalScoringContext")
