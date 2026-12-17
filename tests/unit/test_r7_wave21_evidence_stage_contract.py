"""Synthetic contract tests for the Wave 21 evidence-stage contract.

No test executes a scorer, native extension, worker, docking engine, CASF
evaluation, molecular calculation, or evaluator.  Synthetic manifests and
records are created only under pytest temporary directories.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import inspect
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = ROOT / "tools/r7/sf1c_wave21_evidence_stage_contract.py"
W18_REPORT = ROOT / "r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json"
W19_CRITERIA = (
    ROOT / "r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json"
)
W20_TOOL = ROOT / "tools/r7/sf1c_wave20_g6_evidence_contract.py"
W21_BASELINE = ROOT / "r7-evidence/r7-wave21-baseline/FILE-SHA.tsv"
REAL_MANIFEST = ROOT / "r7-evidence/r7-sf1c-wave21-external-evidence/manifest.json"
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)

EXPECTED_PRE_FINDINGS = [
    "CTX-SCHEMA-001",
    "PROPOSAL-IDENTITY-001",
    "LIGAND-TOPOLOGY-001",
    "LIGAND-CHARGE-001",
    "CANDIDATE-POSE-001",
    "CANDIDATE-INGESTION-001",
    "SCORER-IDENTITY-001",
]
EXPECTED_DEFERRED_FINDINGS = [
    "WORKER-REQUEST-001",
    "PRODUCT-INTEGRATION-001",
]
EXPECTED_PRE_EVIDENCE = [
    "CTX-SCHEMA-001::RUNTIME_REQUIRED",
    "CTX-SCHEMA-001::AUTHORITY_REQUIRED",
    "CTX-SCHEMA-001::SCIENTIFIC_REQUIRED",
    "PROPOSAL-IDENTITY-001::RUNTIME_REQUIRED",
    "LIGAND-TOPOLOGY-001::RUNTIME_REQUIRED",
    "LIGAND-CHARGE-001::RUNTIME_REQUIRED",
    "LIGAND-CHARGE-001::SCIENTIFIC_REQUIRED",
    "CANDIDATE-POSE-001::RUNTIME_REQUIRED",
    "CANDIDATE-INGESTION-001::RUNTIME_REQUIRED",
    "CANDIDATE-INGESTION-001::AUTHORITY_REQUIRED",
    "SCORER-IDENTITY-001::RUNTIME_REQUIRED",
    "SCORER-IDENTITY-001::AUTHORITY_REQUIRED",
]
EXPECTED_DEFERRED_EVIDENCE = [
    "WORKER-REQUEST-001::RUNTIME_REQUIRED",
    "WORKER-REQUEST-001::AUTHORITY_REQUIRED",
    "PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED",
    "PRODUCT-INTEGRATION-001::AUTHORITY_REQUIRED",
]


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("wave21_stage_tool", TOOL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def g6_tool():
    spec = importlib.util.spec_from_file_location("wave20_g6_tool_for_w21", W20_TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def inputs():
    return {
        "data_contract": json.loads(W18_REPORT.read_text(encoding="utf-8")),
        "closure_criteria": json.loads(W19_CRITERIA.read_text(encoding="utf-8")),
    }


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _verify(tool, inputs, root, manifest_path, *, scope=None, now=NOW, **kwargs):
    return tool.verify_external_evidence(
        root,
        manifest_path,
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_scope=scope or tool.SYNTHETIC_EVIDENCE_SCOPE,
        expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
        now_utc=now,
        **kwargs,
    )


def _assert_deferred_not_pass(result, expected_ids=EXPECTED_DEFERRED_FINDINGS):
    items = result.get("deferred_items")
    assert isinstance(items, list)
    assert [item["finding_id"] for item in items] == expected_ids
    for item in items:
        assert item["pre_approval_g6_status"] == "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6"
        assert item["deferred_for_pre_approval_g6"] is True
        assert item["reported_as_pass"] is False
        assert item["reported_as_closed"] is False
        for entry in item.get("stage_evidence", []):
            assert entry["pre_approval_g6_status"] == (
                "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6"
            )
            assert entry["reported_as_pass"] is False
            assert entry["reported_as_closed"] is False


def test_source_inputs_and_baseline_are_pinned(tool, inputs):
    assert tool.WAVE18_REPORT_PATH == W18_REPORT
    assert tool.WAVE19_CLOSURE_CRITERIA_PATH == W19_CRITERIA
    assert _sha(W18_REPORT) == tool.WAVE18_REPORT_SHA256
    assert _sha(W19_CRITERIA) == tool.WAVE19_CLOSURE_CRITERIA_SHA256
    assert _sha(W20_TOOL) == tool.WAVE20_G6_CONTRACT_SHA256
    assert _sha(W21_BASELINE) == tool.WAVE21_BASELINE_SHA256
    assert tool.WAVE21_BASELINE_SHA256 == (
        "14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd"
    )
    lines = [
        line
        for line in W21_BASELINE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) - 1 == tool.WAVE21_BASELINE_ENTRY_COUNT == 511
    baseline_entries = tool.verify_baseline_entries()
    assert baseline_entries["header"] == ["sha256", "bytes", "path"]
    assert baseline_entries["entry_count"] == 511
    assert baseline_entries["all_match"] is True
    assert baseline_entries["mismatch_count"] == 0
    assert baseline_entries["mismatches"] == []
    assert tool.REAL_MANIFEST_PATH == REAL_MANIFEST
    assert "no scorer" in tool.NO_EXECUTION_STATEMENT.lower()
    assert "no sf1c request approval is issued" in tool.NO_EXECUTION_STATEMENT.lower()


def test_classification_covers_all_open_findings_without_closure(tool, inputs):
    report = tool.build_stage_classification(
        inputs["data_contract"], inputs["closure_criteria"]
    )
    assert report["schema"] == "r7-sf1c-wave21-evidence-stage-contract/1.0.0"
    assert report["item_count"] == 9
    assert report["blocker_count"] == 8
    assert report["gap_count"] == 1
    assert report["all_items_open"] is True
    assert report["closure_decision"]["closures_performed"] is False
    assert report["closure_decision"]["closed_finding_ids"] == []
    assert report["closure_decision"]["remaining_blocker_count"] == 8
    assert report["closure_decision"]["remaining_gap_count"] == 1
    finding_ids = [item["finding_id"] for item in report["findings"]]
    assert finding_ids == list(tool.EXPECTED_OPEN_FINDING_IDS)
    assert sorted(finding_ids) == sorted(
        EXPECTED_PRE_FINDINGS + EXPECTED_DEFERRED_FINDINGS
    )
    for finding in report["findings"]:
        assert finding["status"] == "OPEN_UNCHANGED"
        assert finding["closure_claimed"] is False
        assert finding["closure_status"] == "OPEN"
        assert finding["stage_counts"]["PRE_APPROVAL"] >= 0
        assert set(finding["stages_by_class"].values()) <= set(tool.STAGES)
        assert finding["source_citations"]["source"] == tool.WAVE19_CLOSURE_CRITERIA_REL
    for entry in report["evidence_items"]:
        assert entry["stage"] in tool.STAGES
        assert entry["reported_as_pass"] is False
        assert entry["reported_as_closed"] is False
        assert entry["deferred_for_pre_approval_g6"] == (
            entry["stage"] != "PRE_APPROVAL"
        )
        assert entry["pre_approval_g6_required"] == (entry["stage"] == "PRE_APPROVAL")

    eight = report["scope_summary"]["eight_blockers_fourteen_requirements"]
    assert eight["finding_count"] == 8
    assert eight["evidence_count"] == 14
    assert eight["stage_counts"] == {
        "PRE_APPROVAL": 12,
        "REQUEST_GENERATION": 1,
        "POST_REQUEST_APPROVAL": 1,
        "POST_EXECUTION": 0,
    }
    full = report["scope_summary"]["full_nine_finding_scope"]
    assert full["finding_count"] == 9
    assert full["evidence_count"] == 16
    assert full["stage_counts"] == {
        "PRE_APPROVAL": 12,
        "REQUEST_GENERATION": 1,
        "POST_REQUEST_APPROVAL": 2,
        "POST_EXECUTION": 1,
    }
    assert full["finding_stage_counts"] == {
        "PRE_APPROVAL": 7,
        "REQUEST_GENERATION": 0,
        "POST_REQUEST_APPROVAL": 1,
        "POST_EXECUTION": 1,
    }


def test_stage_lookup_is_7_12_and_two_deferrals(tool, inputs):
    report = tool.build_stage_classification(
        inputs["data_contract"], inputs["closure_criteria"]
    )
    lookup = tool.stage_classification_lookup(report)
    assert lookup["pre_approval_finding_ids"] == EXPECTED_PRE_FINDINGS
    assert lookup["pre_approval_evidence_ids"] == EXPECTED_PRE_EVIDENCE
    assert len(lookup["pre_approval_evidence_ids"]) == 12
    assert lookup["deferred_finding_ids"] == EXPECTED_DEFERRED_FINDINGS
    assert lookup["deferred_evidence_ids"] == EXPECTED_DEFERRED_EVIDENCE
    assert len(lookup["deferred_evidence_ids"]) == 4
    assert sorted(
        lookup["pre_approval_evidence_ids"] + lookup["deferred_evidence_ids"]
    ) == sorted(
        [
            f"{finding_id}::{evidence_class}"
            for finding_id in tool.EXPECTED_OPEN_FINDING_IDS
            for evidence_class in tool.EXPECTED_REQUIRED_CLASSES[finding_id]
        ]
    )
    assert lookup["evidence_stages"]["WORKER-REQUEST-001::RUNTIME_REQUIRED"] == (
        "REQUEST_GENERATION"
    )
    assert lookup["evidence_stages"]["WORKER-REQUEST-001::AUTHORITY_REQUIRED"] == (
        "POST_REQUEST_APPROVAL"
    )
    assert lookup["evidence_stages"]["PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED"] == (
        "POST_EXECUTION"
    )
    assert lookup["evidence_stages"][
        "PRODUCT-INTEGRATION-001::AUTHORITY_REQUIRED"
    ] == "POST_REQUEST_APPROVAL"
    assert lookup["finding_stages"]["CTX-SCHEMA-001"] == "PRE_APPROVAL"
    assert lookup["finding_stages"]["WORKER-REQUEST-001"] == "POST_REQUEST_APPROVAL"
    assert lookup["finding_stages"]["PRODUCT-INTEGRATION-001"] == "POST_EXECUTION"
    assert lookup["schema"] == "r7-sf1c-wave21-evidence-stage-contract/1.0.0"
    assert len(lookup["finding_stages"]) == 9
    assert len(lookup["evidence_stages"]) == 16


def test_stage_mapping_rationale_and_preapproval_flags(tool, inputs):
    report = tool.build_stage_classification(
        inputs["data_contract"], inputs["closure_criteria"]
    )
    by_id = {entry["evidence_id"]: entry for entry in report["evidence_items"]}
    for entry in report["evidence_items"]:
        if entry["finding_id"] in EXPECTED_PRE_FINDINGS:
            assert entry["stage"] == "PRE_APPROVAL"
            assert entry["pre_approval_g6_required"] is True
            assert entry["pre_approval_g6_status"] == "REQUIRED_PRE_APPROVAL_G6"
            assert entry["rationale"].startswith("PRE_APPROVAL:")
        else:
            assert entry["stage"] != "PRE_APPROVAL"
            assert entry["pre_approval_g6_required"] is False
            assert entry["pre_approval_g6_status"] == (
                "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6"
            )
            assert entry["rationale"].startswith(entry["stage"] + ":")
    assert "required_evidence[1]" in by_id[
        "WORKER-REQUEST-001::RUNTIME_REQUIRED"
    ]["rationale"]
    assert "required_evidence[0]" in by_id[
        "WORKER-REQUEST-001::AUTHORITY_REQUIRED"
    ]["rationale"]
    assert "circular" in by_id[
        "WORKER-REQUEST-001::AUTHORITY_REQUIRED"
    ]["rationale"]
    assert "ProductBridgeResult" in by_id[
        "PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED"
    ]["rationale"]
    assert by_id["CTX-SCHEMA-001::SCIENTIFIC_REQUIRED"]["stage"] == "PRE_APPROVAL"
    assert report["pre_approval_g6"]["required_finding_count"] == 7
    assert report["pre_approval_g6"]["required_evidence_count"] == 12
    assert report["pre_approval_g6"]["deferred_finding_ids"] == (
        EXPECTED_DEFERRED_FINDINGS
    )
    assert report["pre_approval_g6"]["deferred_evidence_count"] == 4
    assert report["pre_approval_g6"]["never_report_deferred_as_pass_or_closed"] is True
    assert report["pre_approval_g6"]["pre_approval_only"] is True
    assert report["pre_approval_g6"]["manifest_schema"] == tool.MANIFEST_SCHEMA
    assert report["pre_approval_g6"]["record_schema"] == tool.RECORD_SCHEMA
    assert report["pre_approval_g6"]["record_contract"] == tool.RECORD_CONTRACT
    assert report["pre_approval_g6"]["required_binding_keys"] == list(
        tool.REQUIRED_BINDING_KEYS
    )


def test_invalid_inputs_are_fail_closed(tool, inputs):
    changed = copy.deepcopy(inputs["closure_criteria"])
    changed["items"] = changed["items"][:-1]
    with pytest.raises(tool.StageContractInputError):
        tool.build_stage_classification(inputs["data_contract"], changed)

    changed = copy.deepcopy(inputs["closure_criteria"])
    target = changed["items"][0]
    target["finding_id"] = "UNKNOWN-001"
    with pytest.raises(tool.StageContractInputError):
        tool.build_stage_classification(inputs["data_contract"], changed)

    assert _sha(W18_REPORT) == tool.WAVE18_REPORT_SHA256
    assert list(inspect.signature(tool.build_stage_classification).parameters) == [
        "data_contract",
        "closure_criteria",
    ]


def test_public_api_signatures_and_levels(tool):
    sig = inspect.signature(tool.verify_external_evidence)
    assert list(sig.parameters) == [
        "evidence_root",
        "manifest_path",
        "data_contract",
        "closure_criteria",
        "expected_scope",
        "expected_binding",
        "now_utc",
        "deferred_finding_ids",
    ]
    for name in (
        "data_contract",
        "closure_criteria",
        "expected_scope",
        "expected_binding",
    ):
        assert sig.parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
        assert sig.parameters[name].default is inspect.Parameter.empty
    assert sig.parameters["now_utc"].default is None
    assert sig.parameters["deferred_finding_ids"].default == ()
    assert tool.verify_pre_approval_external_evidence is tool.verify_external_evidence
    synthetic_sig = inspect.signature(tool.build_synthetic_fixture)
    assert list(synthetic_sig.parameters) == [
        "root",
        "data_contract",
        "closure_criteria",
        "expected_binding",
        "now_utc",
        "deferred_finding_ids",
    ]
    assert synthetic_sig.parameters["root"].kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    for name in (
        "data_contract",
        "closure_criteria",
        "expected_binding",
        "now_utc",
        "deferred_finding_ids",
    ):
        assert synthetic_sig.parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
    assert synthetic_sig.parameters["deferred_finding_ids"].default is None
    assert tool.SCHEMA == "r7-sf1c-wave21-evidence-stage-contract/1.0.0"
    assert tool.REQUIRED_PHASE == "PRE_APPROVAL"
    assert tool.REAL_EVIDENCE_SCOPE == "REAL_EXTERNAL_EVIDENCE_ONLY"
    assert tool.SYNTHETIC_EVIDENCE_SCOPE == "SYNTHETIC_TEST_FIXTURE"
    assert list(tool.REQUIRED_BINDING_KEYS) == [
        "target_id",
        "candidate_ids",
        "input_identity",
    ]
    assert tool.SYNTHETIC_TEST_EXPECTED_BINDING["target_id"] == (
        "SYNTHETIC_W21_TARGET_ONLY"
    )
    assert tool.SYNTHETIC_TEST_EXPECTED_BINDING["candidate_ids"] == [
        "SYNTHETIC_W21_CANDIDATE_1",
        "SYNTHETIC_W21_CANDIDATE_2",
        "SYNTHETIC_W21_CANDIDATE_3",
        "SYNTHETIC_W21_CANDIDATE_4",
    ]
    assert tool.SYNTHETIC_TEST_EXPECTED_BINDING["input_identity"][
        "synthetic_fixture_only"
    ] is True
    for level in (
        "HASH_VERIFIED",
        "SEMANTIC_VERIFIED",
        "AUTHORITY_VERIFIED",
        "SCIENTIFICALLY_VALIDATED",
    ):
        assert level in tool.VERIFICATION_LEVELS
    assert tool.VERIFICATION_LEVELS["AUTHORITY_VERIFIED"].startswith(
        "Not established"
    )
    assert tool.VERIFICATION_LEVELS["SCIENTIFICALLY_VALIDATED"].startswith(
        "Not established"
    )


def test_missing_manifest_returns_real_absent_fail_closed(tool, inputs, tmp_path):
    absent = tmp_path / "no-such-evidence" / "manifest.json"
    result = tool.verify_pre_approval_external_evidence(
        absent.parent,
        absent,
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_scope=tool.REAL_EVIDENCE_SCOPE,
        expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
        now_utc=NOW,
    )
    assert result["met"] is False
    assert result["status"] == "MISSING_REAL_EXTERNAL_EVIDENCE"
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False
    assert result["required_finding_ids"] == EXPECTED_PRE_FINDINGS
    assert result["deferred_finding_ids"] == EXPECTED_DEFERRED_FINDINGS
    # Wave 20 reports missing items per required finding; the 7 findings here
    # carry the 12 required pre-approval evidence classes.
    assert len(result["missing_items"]) == 7
    assert {item["finding_id"] for item in result["missing_items"]} == set(
        EXPECTED_PRE_FINDINGS
    )
    assert sum(
        len(item.get("required_classes", [])) for item in result["missing_items"]
    ) == 12
    _assert_deferred_not_pass(result)
    assert not absent.exists()
    assert {item["finding_id"] for item in result["missing_items"]}.isdisjoint(
        EXPECTED_DEFERRED_FINDINGS
    )


def test_verifier_result_exposes_stage_contract_fields(tool, inputs, tmp_path):
    absent = tmp_path / "no-such-evidence" / "manifest.json"
    result = tool.verify_external_evidence(
        absent.parent,
        absent,
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_scope=tool.REAL_EVIDENCE_SCOPE,
        expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
        now_utc=NOW,
    )
    lookup = tool.stage_classification_lookup()
    assert result["met"] is False
    assert result["finding_stage"] == "PRE_APPROVAL"
    assert result["pre_approval_g6_required"] is True
    assert result["required_finding_ids"] == EXPECTED_PRE_FINDINGS
    assert result["required_evidence_ids"] == lookup["pre_approval_evidence_ids"]
    assert result["deferred_finding_ids"] == EXPECTED_DEFERRED_FINDINGS
    assert result["deferred_evidence_ids"] == lookup["deferred_evidence_ids"]
    assert result["finding_stages"] == lookup["finding_stages"]
    assert result["evidence_stages"] == lookup["evidence_stages"]
    assert result["stage_classification"] == lookup
    assert result["verification_levels"] == {
        "HASH_VERIFIED": False,
        "SEMANTIC_VERIFIED": False,
        "AUTHORITY_VERIFIED": False,
        "SCIENTIFICALLY_VALIDATED": False,
    }
    assert result["authority_verified"] is None
    assert result["scientifically_validated"] is None


def test_synthetic_preapproval_only_fixture_passes_without_deferred_claim(
    tool, inputs, tmp_path
):
    root = tmp_path / "pre-approval"
    fixture = tool.build_synthetic_fixture(
        root,
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
        now_utc=NOW,
    )
    manifest_path = fixture["manifest_path"]
    assert manifest_path == root / "manifest.json"
    assert fixture["manifest"]["schema"] == tool.MANIFEST_SCHEMA
    assert fixture["manifest"]["evidence_scope"] == tool.SYNTHETIC_EVIDENCE_SCOPE
    assert fixture["pre_approval_g6_only"] is True
    assert fixture["synthetic_only"] is True
    assert fixture["deferred_finding_ids"] == EXPECTED_DEFERRED_FINDINGS
    manifest_items = fixture["manifest"]["items"]
    assert len(manifest_items) == 7
    assert {item["finding_id"] for item in manifest_items} == set(
        EXPECTED_PRE_FINDINGS
    )
    assert sum(len(item["evidence"]) for item in manifest_items) == 12
    assert {
        evidence["evidence_class"]
        for item in manifest_items
        for evidence in item["evidence"]
    } <= {"RUNTIME_REQUIRED", "AUTHORITY_REQUIRED", "SCIENTIFIC_REQUIRED"}

    result = tool.verify_external_evidence(
        root,
        manifest_path,
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_scope=tool.SYNTHETIC_EVIDENCE_SCOPE,
        expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
        now_utc=NOW,
    )
    assert result["met"] is True
    assert result["status"] == "EXTERNAL_EVIDENCE_VALID"
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is True
    assert result["required_finding_ids"] == EXPECTED_PRE_FINDINGS
    assert result["deferred_finding_ids"] == EXPECTED_DEFERRED_FINDINGS
    assert result["evidence_scope"] == tool.SYNTHETIC_EVIDENCE_SCOPE
    assert result["sha256"] and len(result["sha256"]) == 64
    assert result.get("authority_verified") is None
    assert result.get("scientifically_validated") is None
    assert len(result["items"]) == 7
    assert all(
        item.get("finding_id") in EXPECTED_PRE_FINDINGS for item in result["items"]
    )
    _assert_deferred_not_pass(result)
    assert all(item.get("valid") is True for item in result["items"])
    assert all(item.get("missing_classes") == [] for item in result["items"])
    assert all(item.get("extra_classes") == [] for item in result["items"])
    for item in result["items"]:
        assert len(item["evidence"]) == len(item["required_classes"])
        for evidence in item["evidence"]:
            assert evidence["hash_valid"] is True
            assert evidence["record_valid"] is True
    # Deferred findings must not appear among the verified pre-approval items;
    # they remain represented only as explicitly non-eligible deferred items.
    assert {
        item.get("finding_id") for item in result["items"]
    }.isdisjoint(EXPECTED_DEFERRED_FINDINGS)
    assert all(
        item.get("finding_id") in EXPECTED_DEFERRED_FINDINGS
        for item in result.get("deferred_items", [])
    )


def test_legacy_8_14_worker_preapproval_fixture_is_rejected(
    tool, g6_tool, inputs, tmp_path
):
    root = tmp_path / "legacy"
    # The historical Wave 20 fixture defers only Product and therefore offers
    # Worker evidence before request approval.  Wave 21 must reject it.
    fixture = g6_tool._build_synthetic_fixture(
        root,
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
        now=NOW,
        deferred_finding_ids=("PRODUCT-INTEGRATION-001",),
    )
    items = fixture["manifest"]["items"]
    assert len(items) == 8
    assert sum(len(item["evidence"]) for item in items) == 14
    assert "WORKER-REQUEST-001" in {item["finding_id"] for item in items}
    result = tool.verify_external_evidence(
        root,
        fixture["manifest_path"],
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_scope=tool.SYNTHETIC_EVIDENCE_SCOPE,
        expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
        now_utc=NOW,
    )
    assert result["met"] is False
    assert result["status"] == "EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH"
    assert any(
        "worker-request-001" in str(item).lower()
        for item in result.get("errors", []) + result.get("missing_items", [])
    )
    _assert_deferred_not_pass(result)


def test_deferred_worker_evidence_offered_for_preapproval_is_rejected(
    tool, g6_tool, inputs, tmp_path
):
    root = tmp_path / "offered"
    fixture = tool.build_synthetic_fixture(
        root,
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
        now_utc=NOW,
    )
    full_root = tmp_path / "full"
    full = g6_tool._build_synthetic_fixture(
        full_root,
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
        now=NOW,
    )
    worker = next(
        copy.deepcopy(dict(item))
        for item in full["manifest"]["items"]
        if item["finding_id"] == "WORKER-REQUEST-001"
    )
    for evidence in worker["evidence"]:
        rel = evidence["path"]
        source = full_root / rel
        destination = root / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
    manifest = json.loads(fixture["manifest_path"].read_text(encoding="utf-8"))
    manifest["items"].append(worker)
    fixture["manifest_path"].write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    result = tool.verify_external_evidence(
        root,
        fixture["manifest_path"],
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_scope=tool.SYNTHETIC_EVIDENCE_SCOPE,
        expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
        now_utc=NOW,
    )
    assert result["met"] is False
    assert result["status"] == "EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH"
    errors = " ".join(result.get("errors", [])).lower()
    assert "worker" in errors or "deferred" in errors
    _assert_deferred_not_pass(result)


def test_caller_deferrals_may_only_subset_canonical_pair(tool, inputs, tmp_path):
    absent = tmp_path / "absent" / "manifest.json"
    for bad in (
        ("CTX-SCHEMA-001",),
        ("PRODUCT-INTEGRATION-001", "WORKER-REQUEST-001", "SCORER-IDENTITY-001"),
        ("UNKNOWN-001",),
    ):
        result = tool.verify_external_evidence(
            absent.parent,
            absent,
            data_contract=inputs["data_contract"],
            closure_criteria=inputs["closure_criteria"],
            expected_scope=tool.REAL_EVIDENCE_SCOPE,
            expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
            now_utc=NOW,
            deferred_finding_ids=bad,
        )
        assert result["met"] is False
        assert result["status"] == "EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH"
        assert result["required_finding_ids"] == EXPECTED_PRE_FINDINGS
        assert result["deferred_finding_ids"] == EXPECTED_DEFERRED_FINDINGS
        assert result["errors"]
        _assert_deferred_not_pass(result)

    # A subset (and an explicit canonical duplicate supplied by the same set)
    # remains fail-closed at the missing-manifest boundary.
    for allowed in ((), ("WORKER-REQUEST-001",), ("PRODUCT-INTEGRATION-001",)):
        result = tool.verify_external_evidence(
            absent.parent,
            absent,
            data_contract=inputs["data_contract"],
            closure_criteria=inputs["closure_criteria"],
            expected_scope=tool.REAL_EVIDENCE_SCOPE,
            expected_binding=copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING),
            now_utc=NOW,
            deferred_finding_ids=allowed,
        )
        assert result["met"] is False
        assert result["status"] == "MISSING_REAL_EXTERNAL_EVIDENCE"
        _assert_deferred_not_pass(result)


def test_validation_report_passes_and_never_claims_execution(tool, inputs):
    validation = tool.build_validation_report()
    assert validation["schema"] == (
        "r7-sf1c-wave21-evidence-stage-contract-validation/1.0.0"
    )
    assert validation["all_checks_passed"] is True
    checks = {item["name"]: item for item in validation["checks"]}
    expected = {
        "wave18_report_hash_matches_pinned",
        "wave19_closure_criteria_hash_matches_pinned",
        "wave20_g6_contract_hash_matches_pinned",
        "wave21_baseline_hash_matches_pinned",
        "wave21_baseline_entry_count",
        "wave21_baseline_entries_match_current_tree",
        "eight_blocker_fourteen_requirement_scope",
        "blocker_stage_counts_12_1_1_0",
        "full_stage_counts_12_1_2_1",
        "pre_approval_partition_7_findings_12_evidence",
        "all_nine_findings_remain_open",
        "missing_manifest_fails_closed",
        "synthetic_pre_approval_only_fixture_passes",
        "deferred_items_never_pass_or_closed",
        "historical_8_14_worker_pre_approval_partition_rejected",
        "deferred_worker_evidence_offered_for_pre_approval_rejected",
        "no_authority_or_scientific_validation_claimed",
    }
    assert expected <= set(checks)
    assert all(item["passed"] for item in checks.values())
    assert checks["historical_8_14_worker_pre_approval_partition_rejected"]["detail"][
        "manifest_item_count"
    ] == 8
    assert checks["historical_8_14_worker_pre_approval_partition_rejected"]["detail"][
        "manifest_evidence_count"
    ] == 14
    assert validation["stage_classification_summary"][
        "eight_blockers_fourteen_requirements"
    ]["stage_counts"] == {
        "PRE_APPROVAL": 12,
        "REQUEST_GENERATION": 1,
        "POST_REQUEST_APPROVAL": 1,
        "POST_EXECUTION": 0,
    }
    assert validation["stage_classification_summary"]["closures_performed"] is False
    assert validation["execution"] == {
        "no_scorer_or_worker_calls": True,
        "no_native_docking_casf_molecular_calls": True,
        "no_execution_approval_created": True,
        "no_finding_closures_claimed": True,
        "historical_cumulative_evaluator_calls": 104,
    }
    assert validation["synthetic_validation"]["fixture_persisted_in_repository"] is False
    assert validation["synthetic_validation"]["authority_verified_claimed"] is False
    assert validation["synthetic_validation"]["scientifically_validated_claimed"] is False
    assert validation["synthetic_validation"]["met"] is True
    assert validation["synthetic_validation"]["hash_verified"] is True
    assert validation["synthetic_validation"]["semantic_verified"] is True
    assert validation["real_manifest_state"]["present_at_build"] == REAL_MANIFEST.is_file()
    if not REAL_MANIFEST.is_file():
        assert validation["real_manifest_state"]["status"] == "NOT_PRESENT_AT_BUILD"
    assert validation["baseline"]["sha256"] == tool.WAVE21_BASELINE_SHA256
    assert validation["baseline"]["sha_matches_pinned"] is True
    assert validation["baseline"]["entries_all_match"] is True
    assert validation["baseline"]["entry_mismatch_count"] == 0
    assert "7 findings / 12 evidence entries" in validation["conclusion"]


def test_cli_writes_reports_and_provenance_matrix_to_requested_output(tool, tmp_path):
    output = tmp_path / "reports"
    rc = tool.main(["--output-dir", str(output), "--write"])
    assert rc == 0
    report_path = output / "evidence-stage-report.json"
    validation_path = output / "validation-report.json"
    matrix_path = output / "provenance-matrix.tsv"
    assert report_path.is_file()
    assert validation_path.is_file()
    assert matrix_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    validation = json.loads(validation_path.read_text(encoding="utf-8"))
    assert report["all_items_open"] is True
    assert validation["all_checks_passed"] is True
    lines = matrix_path.read_text(encoding="utf-8").splitlines()
    assert lines[0].split("\t") == list(tool.PROVENANCE_COLUMNS)
    rows = [line.split("\t") for line in lines[1:]]
    assert len(rows) == 16
    assert all(len(row) == len(tool.PROVENANCE_COLUMNS) for row in rows)
    stage_index = tool.PROVENANCE_COLUMNS.index("stage")
    stages = [row[stage_index] for row in rows]
    assert stages.count("PRE_APPROVAL") == 12
    assert stages.count("REQUEST_GENERATION") == 1
    assert stages.count("POST_REQUEST_APPROVAL") == 2
    assert stages.count("POST_EXECUTION") == 1
    header = lines[0].split("\t")
    required_index = header.index("finding_required_evidence")
    stage_index = header.index("stage")
    ctx_runtime = next(
        row
        for row in rows
        if row[0] == "CTX-SCHEMA-001" and row[stage_index] == "PRE_APPROVAL"
    )
    assert len(ctx_runtime[required_index].split(" | ")) >= 3
    assert not (output / "manifest.json").exists()
    assert not (output / "external-evidence").exists()


def test_stage_tool_does_not_import_scoring_or_execution_modules(tool):
    source = TOOL_PATH.read_text(encoding="utf-8").lower()
    for forbidden in (
        "subprocess",
        "external_scoring_runner",
        "external_real_scorer_entry",
        "import casf",
        "import dock",
        "native_extension",
    ):
        assert forbidden not in source
    assert "no scorer" in source
    assert "synthetic" in source
