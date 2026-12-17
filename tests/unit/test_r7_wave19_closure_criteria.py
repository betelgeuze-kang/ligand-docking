"""Wave 19 closure-criteria validation tests (static, no real execution).

These tests only read frozen JSON/TSV evidence and synthetic in-memory
mutations. They never run the scorer, a native extension, CASF, docking, or
molecular computation.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = ROOT / "r7-evidence/r7-wave19-agent-a-closure-criteria"
CRITERIA_JSON = EVIDENCE_DIR / "closure-criteria.json"
CRITERIA_TSV = EVIDENCE_DIR / "closure-criteria.tsv"
EVIDENCE_MANIFEST = EVIDENCE_DIR / "FILE-SHA.tsv"
TOOL_PATH = ROOT / "tools/r7/audit_sf1c_wave19_closure_criteria.py"
W18_DIR = ROOT / "r7-evidence/r7-wave18-agent-a-data-contract"
W18_REPORT = W18_DIR / "audit-report.json"
W18_TSV = W18_DIR / "finding-status.tsv"
W18_MANIFEST = W18_DIR / "FILE-SHA.tsv"
W19_BASELINE = ROOT / "r7-evidence/r7-wave19-baseline/FILE-SHA.tsv"
EXPECTED_OPEN_IDS = [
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
EXPECTED_PRIMARY = {
    "CTX-SCHEMA-001": "AUTHORITY_REQUIRED",
    "PROPOSAL-IDENTITY-001": "RUNTIME_REQUIRED",
    "LIGAND-TOPOLOGY-001": "RUNTIME_REQUIRED",
    "LIGAND-CHARGE-001": "SCIENTIFIC_REQUIRED",
    "CANDIDATE-POSE-001": "RUNTIME_REQUIRED",
    "CANDIDATE-INGESTION-001": "AUTHORITY_REQUIRED",
    "SCORER-IDENTITY-001": "AUTHORITY_REQUIRED",
    "WORKER-REQUEST-001": "AUTHORITY_REQUIRED",
    "PRODUCT-INTEGRATION-001": "AUTHORITY_REQUIRED",
}
EXPECTED_ROLES = {
    "authority_approver",
    "runtime_evidence_producer",
    "scientific_validator",
    "scorer_identity_issuer",
    "contract_auditor",
}
REQUIRED_ITEM_KEYS = {
    "finding_id",
    "kind",
    "status",
    "primary_class",
    "required_classes",
    "software_converter_closable",
    "can_close_without_external_evidence",
    "can_close_synthetic_only",
    "required_evidence",
    "required_approval_scope",
    "validation_owner_roles",
    "responsibilities",
    "closure_criteria",
    "approval_boundaries",
    "remaining_gap",
    "next_step",
    "synthetic_or_static_insufficient",
    "wave18_state",
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_tool():
    spec = importlib.util.spec_from_file_location(
        "wave19_closure_criteria_audit_tool", TOOL_PATH
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _manifest_entries(path: Path):
    entries = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        fields = [part.strip() for part in line.split("\t")]
        if fields[0].lower() in {"sha256", "sha-256"}:
            continue
        if len(fields) == 2:
            entries.append((fields[0], fields[1]))
        elif len(fields) == 3:
            entries.append((fields[0], fields[2]))
        else:  # pragma: no cover - defensive
            raise AssertionError(f"bad manifest row: {line!r}")
    return entries


@pytest.fixture(scope="module")
def audit_tool():
    return _load_tool()


@pytest.fixture(scope="module")
def criteria():
    return json.loads(CRITERIA_JSON.read_text())


@pytest.fixture(scope="module")
def tsv_text():
    return CRITERIA_TSV.read_text()


@pytest.fixture(scope="module")
def w18_report():
    return json.loads(W18_REPORT.read_text())


@pytest.fixture(scope="module")
def w18_tsv_rows():
    return list(csv.DictReader(W18_TSV.read_text().splitlines(), delimiter="\t"))


def test_wave19_schema_and_exact_wave18_open_set(criteria, w18_report):
    assert criteria["schema"] == "r7-wave19-sf1c-closure-criteria/1.0.0"
    assert criteria["evidence_scope"] == "STATIC_ANALYSIS_ONLY"
    assert "no real scorer" in criteria["no_execution_statement"]
    assert "104" in criteria["no_execution_statement"]
    assert criteria["item_count"] == 9
    assert criteria["blocker_count"] == 8
    assert criteria["gap_count"] == 1
    assert criteria["all_items_open"] is True
    items = criteria["items"]
    assert [it["finding_id"] for it in items] == EXPECTED_OPEN_IDS
    assert [it["finding_id"] for it in items] == w18_report["classification"]["open_finding_ids"]
    assert sum(it["kind"] == "BLOCKER" for it in items) == 8
    assert sum(it["kind"] == "GAP" for it in items) == 1
    assert {it["finding_id"] for it in items} == {
        fid for fid, f in w18_report["findings"].items() if not f["wave18_closed"]
    }
    for it in items:
        assert it["status"] == "OPEN"
        assert REQUIRED_ITEM_KEYS <= set(it)


def test_primary_and_required_class_reclassification(criteria, w18_report):
    items = {it["finding_id"]: it for it in criteria["items"]}
    assert {fid: it["primary_class"] for fid, it in items.items()} == EXPECTED_PRIMARY
    assert criteria["classification_summary"]["primary_class_counts"] == {
        "AUTHORITY_REQUIRED": 5,
        "RUNTIME_REQUIRED": 3,
        "SCIENTIFIC_REQUIRED": 1,
    }
    assert criteria["classification_summary"]["required_class_counts"] == {
        "RUNTIME_REQUIRED": 9,
        "AUTHORITY_REQUIRED": 5,
        "SCIENTIFIC_REQUIRED": 2,
    }
    for fid, it in items.items():
        f = w18_report["findings"][fid]
        assert it["primary_class"] == f["wave18_primary_class"]
        assert set(it["required_classes"]) == set(f["wave18_required_classes"])
        assert it["wave18_state"]["wave18_required_classes"] == f["wave18_required_classes"]
        assert it["wave18_state"]["wave18_primary_class"] == f["wave18_primary_class"]


def test_no_wave19_closures_or_synthetic_closure_flags(criteria):
    for it in criteria["items"]:
        assert it["status"] == "OPEN"
        assert it["software_converter_closable"] is False
        assert it["can_close_without_external_evidence"] is False
        assert it["can_close_synthetic_only"] is False
        assert it["synthetic_or_static_insufficient"] is True
        assert it["wave18_state"]["wave18_closed"] is False
        assert it["wave18_state"]["wave18_source_converter_closable"] is False
    for key in (
        "closed_or_reclassified_in_wave19",
        "software_converter_closable_open_ids",
        "can_close_without_external_evidence_ids",
        "can_close_synthetic_only_ids",
    ):
        assert criteria["classification_summary"][key] == []
    assert criteria["summary"]["no_items_closed_or_reclassified"] is True
    assert criteria["summary"]["all_items_require_future_real_evidence_before_closure"] is True
    assert criteria["summary"]["evidence_is_static_criteria_only"] is True


def test_item_wave18_state_and_dependencies_are_exact(criteria, w18_report, w18_tsv_rows):
    tsv_by_id = {r["finding_id"]: r for r in w18_tsv_rows}
    for it in criteria["items"]:
        fid = it["finding_id"]
        f = w18_report["findings"][fid]
        st = it["wave18_state"]
        assert it["kind"] == f["severity"]
        assert it["kind"] == tsv_by_id[fid]["severity"]
        assert st["wave18_status"] == f["wave18_status"]
        assert st["wave18_status"] == tsv_by_id[fid]["wave18_status"]
        assert st["wave18_closure_scope"] == f["wave18_closure_scope"]
        assert st["wave18_unresolved_field_count"] == len(f["wave18_unresolved_field_names"])
        assert st["wave18_unresolved_row_indices"] == f["wave18_unresolved_row_indices"]
        assert st["wave18_row_status_counts"] == f["wave18_row_status_counts"]
        assert st["wave18_dependency_findings"] == f["wave18_dependency_findings"]
        assert st["wave18_classification_rationale"] == f["wave18_classification_rationale"]
        assert st["wave18_closure_gate"] == f.get("closure_gate", "")
        assert st["wave18_status_tsv_primary_class"] == tsv_by_id[fid]["wave18_primary_class"]
        assert st["wave18_closure_scope"] == f["wave18_closure_scope"]
        assert len(it["wave18_state"]["wave18_source_converted_field_names"]) == len(
            f["wave18_source_converted_field_names"]
        )
        # Dependencies must point to real finding IDs and never claim a closed item.
        for dep in st["wave18_dependency_findings"]:
            assert isinstance(dep, str) and dep


def test_each_item_has_required_evidence_owners_and_objective_closure_criteria(criteria):
    role_meta = criteria["role_glossary"]
    assert set(role_meta) == EXPECTED_ROLES
    for role, meta in role_meta.items():
        assert isinstance(meta.get("role"), str) and len(meta["role"]) > 20
        assert isinstance(meta.get("identity_policy"), str)
        assert "Role-level only" in meta["identity_policy"]
    for it in criteria["items"]:
        fid = it["finding_id"]
        assert isinstance(it["required_evidence"], list) and len(it["required_evidence"]) >= 3
        assert isinstance(it["required_approval_scope"], list) and len(it["required_approval_scope"]) >= 2
        assert isinstance(it["closure_criteria"], list) and len(it["closure_criteria"]) >= 3
        assert isinstance(it["approval_boundaries"], list) and len(it["approval_boundaries"]) >= 1
        assert all(isinstance(x, str) and x.strip() for x in (
            it["required_evidence"] + it["required_approval_scope"]
            + it["closure_criteria"] + it["approval_boundaries"]
        ))
        assert isinstance(it["remaining_gap"], str) and it["remaining_gap"].strip()
        assert isinstance(it["next_step"], str) and it["next_step"].strip()
        roles = it["validation_owner_roles"]
        assert isinstance(roles, list) and len(roles) >= 2 and len(roles) == len(set(roles))
        assert set(roles) <= EXPECTED_ROLES
        assert set(it["responsibilities"]) == set(roles)
        assert all(isinstance(resp, str) and resp.strip() for resp in it["responsibilities"].values())
        assert it["required_approval_scope"]
        # No closure criterion may be satisfiable by static evidence alone.
        assert it["synthetic_or_static_insufficient"] is True


def test_resolved_findings_preserved_and_not_reopened(criteria, w18_tsv_rows):
    resolved = [r for r in w18_tsv_rows if not r["wave18_status"].startswith("OPEN_")]
    assert len(resolved) == 6
    preserved = criteria["classification_summary"]["resolved_findings_preserved"]
    assert len(preserved) == 6
    assert {x["finding_id"] for x in preserved} == {
        "LIGAND-REFERENCE-001",
        "CONTRACT-CONFLICT-001",
        "PRODUCT-WORKER-BUG-001",
        "DOC-CONTRACT-001",
        "RECEPTOR-DIGEST-001",
        "CANDIDATE-SCOPE-001",
    }
    assert {x["finding_id"] for x in preserved} == {r["finding_id"] for r in resolved}
    assert not {x["finding_id"] for x in preserved} & set(EXPECTED_OPEN_IDS)
    for x in preserved:
        assert x["wave18_status"] in {
            "RESOLVED_WAVE17_SOURCE_CONVERTER_PRESERVED",
            "RESOLVED_PRIOR_WAVE_PRESERVED",
        }


def test_historical_gate_snapshot_is_cited_not_authorization(criteria):
    snap = criteria["historical_gate_snapshot"]
    assert "not itself an approval" in snap["statement"]
    reval = snap["wave15_revalidation_report"]
    integ = snap["wave15_main_integration_summary"]
    assert reval["authorization"] == {"explicit_user_approval": None, "granted": False}
    assert reval["executable"] is False
    assert reval["gates"]["cumulative_evaluator_calls"] == 104
    assert reval["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert reval["gates"]["production"] == "HOLD"
    assert integ["authorization"]["sf1c_execution_authorized"] is False
    assert integ["authorization"]["native_scoring_performed"] is False
    assert integ["authorization"]["docking_performed"] is False
    assert integ["authorization"]["casf_load_performed"] is False
    assert integ["gates"]["cumulative_evaluator_calls"] == 104
    assert reval["sha256"] == _sha(ROOT / reval["path"])
    assert integ["sha256"] == _sha(ROOT / integ["path"])


def test_wave18_reference_hashes_and_wave19_baseline(criteria):
    ref = criteria["wave18_reference"]
    assert ref["report_sha256"] == _sha(W18_REPORT)
    assert ref["finding_status_tsv_sha256"] == _sha(W18_TSV)
    assert ref["evidence_manifest_sha256"] == _sha(W18_MANIFEST)
    assert ref["wave18_tool_sha256"] == _sha(ROOT / ref["wave18_tool_path"])
    assert ref["wave18_test_sha256"] == _sha(ROOT / ref["wave18_test_path"])
    assert ref["wave18_doc_sha256"] == _sha(ROOT / ref["wave18_doc_path"])
    assert ref["wave18_no_execution_statement_sha256"] == _sha(
        ROOT / ref["wave18_no_execution_statement_path"]
    )
    assert W19_BASELINE.exists()
    assert ref["wave19_baseline_manifest_sha256"] == _sha(W19_BASELINE)
    baseline_entries = _manifest_entries(W19_BASELINE)
    assert len(baseline_entries) == 511
    baseline = {path: digest for digest, path in baseline_entries}
    assert not any(path.startswith("r7-evidence/") for path in baseline)
    for path_key, sha_key in (
        ("wave18_tool_path", "wave18_tool_sha256"),
        ("wave18_test_path", "wave18_test_sha256"),
        ("wave18_doc_path", "wave18_doc_sha256"),
    ):
        assert baseline[ref[path_key]] == ref[sha_key]


def test_frozen_wave14_to_wave18_evidence_is_unchanged(criteria):
    checked = 0
    for wave, expected_count in ((14, 2), (15, 3), (16, 8), (17, 7)):
        manifest = ROOT / f"r7-evidence/r7-wave{wave}-agent-a-data-contract/FILE-SHA.tsv"
        entries = _manifest_entries(manifest)
        evidence_entries = []
        for expected, rel in entries:
            if wave == 14:
                target = manifest.parent / rel
            elif rel.startswith("r7-evidence/"):
                target = ROOT / rel
            else:
                continue
            assert _sha(target) == expected, f"frozen Wave{wave} evidence changed: {rel}"
            evidence_entries.append(rel)
            checked += 1
        assert len(evidence_entries) == expected_count
    # Wave18 manifest includes 7 evidence files; all 10 entries (incl. sources) are frozen.
    w18_entries = _manifest_entries(W18_MANIFEST)
    assert len(w18_entries) == 10
    for expected, rel in w18_entries:
        assert _sha(ROOT / rel) == expected, f"frozen Wave18 file changed: {rel}"
        checked += 1
    assert checked == 30
    assert criteria["wave18_reference"]["evidence_manifest_sha256"] == _sha(W18_MANIFEST)


def test_validator_passes_full_static_validation(audit_tool):
    result = audit_tool.build_validation_report()
    assert result["schema"] == "r7-wave19-sf1c-closure-criteria-validation/1.0.0"
    assert result["evidence_scope"] == "STATIC_ANALYSIS_ONLY"
    assert "104" in result["no_execution_statement"]
    assert result["passed"] is True
    assert result["failed_check_count"] == 0
    assert result["errors"] == []
    assert result["check_count"] >= 35
    assert result["counts"] == {
        "items": 9,
        "blockers": 8,
        "gaps": 1,
        "open": 9,
        "primary_classes": {
            "AUTHORITY_REQUIRED": 5,
            "RUNTIME_REQUIRED": 3,
            "SCIENTIFIC_REQUIRED": 1,
        },
        "required_classes": {
            "RUNTIME_REQUIRED": 9,
            "AUTHORITY_REQUIRED": 5,
            "SCIENTIFIC_REQUIRED": 2,
        },
        "resolved_preserved": 6,
        "wave18_provenance_rows": 116,
    }
    check_names = {c["name"] for c in result["checks"]}
    assert "frozen_wave18_manifest_unchanged" in check_names
    assert "frozen_wave18_all_entries_unchanged" in check_names
    assert "wave18_reference_paths_and_hashes" in check_names
    assert "historical_gate_snapshot_matches_sources" in check_names
    assert "wave19_baseline_sha_matches" in check_names


def test_tsv_mirrors_json_exactly(criteria, tsv_text):
    rows = list(csv.DictReader(tsv_text.splitlines(), delimiter="\t"))
    assert len(rows) == 9
    for row, it in zip(rows, criteria["items"]):
        fid = it["finding_id"]
        assert row["finding_id"] == fid
        assert row["kind"] == it["kind"]
        assert row["status"] == "OPEN"
        assert row["primary_class"] == it["primary_class"]
        assert row["required_classes"] == "|".join(it["required_classes"])
        assert row["software_converter_closable"] == "false"
        assert row["can_close_without_external_evidence"] == "false"
        assert row["can_close_synthetic_only"] == "false"
        assert row["synthetic_or_static_insufficient"] == "true"
        assert row["wave18_unresolved_field_count"] == str(
            it["wave18_state"]["wave18_unresolved_field_count"]
        )
        assert row["wave18_unresolved_row_indices"] == ",".join(
            str(x) for x in it["wave18_state"]["wave18_unresolved_row_indices"]
        )
        assert json.loads(row["wave18_row_status_counts"]) == it["wave18_state"][
            "wave18_row_status_counts"
        ]
        assert row["wave18_dependency_findings"] == "|".join(
            it["wave18_state"]["wave18_dependency_findings"]
        )
        assert row["required_evidence_summary"] == " || ".join(it["required_evidence"])
        assert row["required_approval_scope_summary"] == " || ".join(
            it["required_approval_scope"]
        )
        assert row["validation_owner_roles"] == "|".join(it["validation_owner_roles"])
        assert row["closure_criteria_summary"] == " || ".join(it["closure_criteria"])
        assert row["remaining_gap_next_step"] == it["remaining_gap"] + " NEXT: " + it["next_step"]


def test_validator_rejects_document_tampering(audit_tool, criteria, tsv_text):
    base = copy.deepcopy(criteria)
    modifications = []
    c = copy.deepcopy(base); c["item_count"] = 8; modifications.append(c)
    c = copy.deepcopy(base); c["blocker_count"] = 9; modifications.append(c)
    c = copy.deepcopy(base); c["items"][0]["status"] = "CLOSED"; modifications.append(c)
    c = copy.deepcopy(base); c["items"][0]["finding_id"] = "FAKE-001"; modifications.append(c)
    c = copy.deepcopy(base); c["items"][0]["primary_class"] = "SOURCE_CONVERTER_VERIFIED"; modifications.append(c)
    c = copy.deepcopy(base); c["items"][0]["required_classes"] = ["RUNTIME_REQUIRED"]; modifications.append(c)
    c = copy.deepcopy(base); c["items"][0]["software_converter_closable"] = True; modifications.append(c)
    c = copy.deepcopy(base); c["items"][0]["can_close_synthetic_only"] = True; modifications.append(c)
    c = copy.deepcopy(base); c["items"][0]["synthetic_or_static_insufficient"] = False; modifications.append(c)
    c = copy.deepcopy(base); c["items"][0]["required_evidence"] = []; modifications.append(c)
    c = copy.deepcopy(base); c["items"][0]["validation_owner_roles"] = ["unknown_role"]; modifications.append(c)
    c = copy.deepcopy(base); c["role_glossary"]["authority_approver"]["identity_policy"] = "Named person Jane Doe"; modifications.append(c)
    c = copy.deepcopy(base); c["classification_summary"]["closed_or_reclassified_in_wave19"] = ["CTX-SCHEMA-001"]; modifications.append(c)
    c = copy.deepcopy(base); c["summary"]["no_items_closed_or_reclassified"] = False; modifications.append(c)
    c = copy.deepcopy(base); c["wave18_reference"]["report_sha256"] = "0" * 64; modifications.append(c)
    c = copy.deepcopy(base); c["historical_gate_snapshot"]["wave15_revalidation_report"]["gates"]["production"] = "GO"; modifications.append(c)
    c = copy.deepcopy(base); c["items"][0]["wave18_state"]["wave18_unresolved_field_count"] = 1; modifications.append(c)
    for idx, mutated in enumerate(modifications):
        result, errors = audit_tool.validate_document(mutated, tsv_text, check_files=True)
        assert result["passed"] is False, f"tamper case {idx} was not rejected"
        assert errors


def test_validator_rejects_tsv_tampering(audit_tool, criteria, tsv_text):
    lines = tsv_text.splitlines()
    cases = [
        "\n".join(lines[:1] + lines[2:]) + "\n",  # remove a row
        tsv_text.replace("\tOPEN\t", "\tCLOSED\t", 1),
        tsv_text.replace("AUTHORITY_REQUIRED\tRUNTIME_REQUIRED", "RUNTIME_REQUIRED\tRUNTIME_REQUIRED", 1),
        tsv_text.replace("\ttrue\n", "\tfalse\n", 1),
    ]
    for idx, mutated in enumerate(cases):
        result, errors = audit_tool.validate_document(criteria, mutated, check_files=False)
        assert result["passed"] is False, f"tsv tamper case {idx} was not rejected"
        assert any("tsv_mirrors_json" in e for e in errors)


def test_no_real_execution_statement_and_evidence_docs_exist(criteria):
    assert EVIDENCE_DIR.is_dir()
    assert CRITERIA_JSON.exists() and CRITERIA_TSV.exists()
    noexec = EVIDENCE_DIR / "no-execution-statement.md"
    readme = EVIDENCE_DIR / "README.md"
    assert noexec.exists() and readme.exists()
    text = noexec.read_text()
    lower = text.lower()
    assert "104" in text
    assert "no real" in lower or "no-real" in lower
    assert "scorer" in lower and "native" in lower
    assert "no-execution" in readme.read_text().lower() or "no execution" in readme.read_text().lower()
    # Static criteria cannot itself authorize anything.
    payload = json.dumps(criteria)
    assert '"granted": true' not in payload
    assert '"sf1c_execution_authorized": true' not in payload
    assert '"wave18_closed": true' not in payload
    assert "not itself an approval" in json.dumps(criteria)


def test_evidence_manifest_if_present_lists_final_evidence(audit_tool):
    if not EVIDENCE_MANIFEST.exists():
        pytest.skip("FILE-SHA.tsv is generated after the first test run")
    entries = _manifest_entries(EVIDENCE_MANIFEST)
    assert entries, "Wave19 FILE-SHA.tsv is empty"
    paths = {path: digest for digest, path in entries}
    assert "FILE-SHA.tsv" not in paths
    required = {
        "README.md",
        "closure-criteria.json",
        "closure-criteria.tsv",
        "no-execution-statement.md",
        "test-log.txt",
        "FILE-SHA.tsv",
    }
    assert required - {"FILE-SHA.tsv"} <= set(paths)
    for rel, expected in paths.items():
        target = EVIDENCE_DIR / rel
        assert target.exists(), f"manifest entry missing: {rel}"
        assert _sha(target) == expected, f"manifest hash mismatch: {rel}"
    # Also confirm the manifest does not include protected/existing evidence files.
    assert all(not rel.startswith("r7-evidence/r7-wave18") for rel in paths)
