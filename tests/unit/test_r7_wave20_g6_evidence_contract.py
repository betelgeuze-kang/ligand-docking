"""Synthetic contract tests for the Wave 20 G6 evidence verifier.

No test executes a scorer, native extension, worker, docking, CASF, molecular
calculation, or evaluator. Synthetic manifests and records are created only
under pytest temporary directories.
"""

from __future__ import annotations

import copy
import hashlib
import inspect
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = ROOT / "tools/r7/sf1c_wave20_g6_evidence_contract.py"
EVIDENCE_DIR = ROOT / "r7-evidence/r7-wave20-agent-a-evidence-contract"
W18_REPORT = ROOT / "r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json"
W19_CRITERIA = (
    ROOT / "r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json"
)
W20_BASELINE = ROOT / "r7-evidence/r7-wave20-baseline/FILE-SHA.tsv"
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)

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


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("wave20_g6_tool", TOOL_PATH)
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


def _binding(tool):
    return copy.deepcopy(tool.SYNTHETIC_TEST_EXPECTED_BINDING)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fresh(tmp_path, tool, inputs, tag: str, *, now=NOW, deferred_finding_ids=()):
    binding = _binding(tool)
    root = tmp_path / tag
    fixture = tool._build_synthetic_fixture(
        root,
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_binding=binding,
        now=now,
        deferred_finding_ids=deferred_finding_ids,
    )
    return root, fixture["manifest_path"], binding


def _manifest(root: Path) -> dict:
    return json.loads((root / "manifest.json").read_text(encoding="utf-8"))


def _write_manifest(root: Path, manifest: dict) -> None:
    (root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _item(manifest: dict, finding_id: str) -> dict:
    return next(item for item in manifest["items"] if item["finding_id"] == finding_id)


def _rewrite_record(root: Path, manifest: dict, item: dict, index: int, record: dict) -> None:
    evidence = item["evidence"][index]
    path = root / evidence["path"]
    path.write_text(
        json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    evidence["sha256"] = _sha(path)
    _write_manifest(root, manifest)


def _verify(tool, root: Path, manifest_path: Path, inputs: dict, binding, **kw):
    return tool.verify_external_evidence(
        root,
        manifest_path,
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_scope=kw.get("scope", tool.SYNTHETIC_EVIDENCE_SCOPE),
        expected_binding=kw.get("expected_binding", binding),
        now_utc=kw.get("now", NOW),
        deferred_finding_ids=kw.get("deferred_finding_ids", ()),
    )


def test_public_contract_constants_and_signature(tool):
    assert tool.MANIFEST_SCHEMA == "r7-sf1c-wave20-external-evidence/1.0.0"
    assert tool.RECORD_SCHEMA == "r7-sf1c-wave20-external-evidence-record/1.0.0"
    assert (
        tool.RECORD_CONTRACT
        == "r7-sf1c-wave20-external-evidence-verification/1.0.0"
    )
    assert tool.CONTRACT_VERSION == "1.0.0"
    assert tool.REAL_EVIDENCE_SCOPE == "REAL_EXTERNAL_EVIDENCE_ONLY"
    assert tool.SYNTHETIC_EVIDENCE_SCOPE == "SYNTHETIC_TEST_FIXTURE"
    assert tool.REQUIRED_PHASE == "PRE_APPROVAL"
    assert set(tool.EVIDENCE_CLASSES) == {
        "RUNTIME_REQUIRED",
        "AUTHORITY_REQUIRED",
        "SCIENTIFIC_REQUIRED",
    }
    assert set(tool.VALID_APPROVAL_STATUSES) == {
        "APPROVED",
        "NOT_APPROVED",
        "REVOKED",
        "EXPIRED",
        "UNVERIFIED",
    }
    assert set(tool.VALID_VERIFICATION_RESULTS) == {"PASS", "FAIL", "UNVERIFIED"}
    assert set(tool.VALID_VERIFICATION_PHASES) == {
        "PRE_APPROVAL",
        "POST_EXECUTION",
    }
    signature = inspect.signature(tool.verify_external_evidence)
    assert list(signature.parameters) == [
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
        "now_utc",
        "deferred_finding_ids",
    ):
        assert signature.parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
    assert signature.parameters["now_utc"].default is None
    assert signature.parameters["deferred_finding_ids"].default == ()
    assert callable(tool.verify_external_evidence)


def test_missing_manifest_returns_structured_missing_result(tool, inputs, tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    result = tool.verify_external_evidence(
        root,
        root / "manifest.json",
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_scope=tool.REAL_EVIDENCE_SCOPE,
        expected_binding=_binding(tool),
        now_utc=NOW,
    )
    assert set(result) == {
        "met",
        "status",
        "hash_verified",
        "semantic_verified",
        "sha256",
        "evidence_scope",
        "items",
        "missing_items",
        "errors",
        "checks",
        "required_finding_ids",
        "deferred_finding_ids",
        "deferred_items",
    }
    assert result["met"] is False
    assert result["status"] == "MISSING_REAL_EXTERNAL_EVIDENCE"
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False
    assert result["sha256"] is None
    assert result["evidence_scope"] is None
    assert result["items"] == []
    assert result["errors"] == []
    assert result["checks"] == []
    assert [item["finding_id"] for item in result["missing_items"]] == EXPECTED_OPEN_IDS
    assert [item["kind"] for item in result["missing_items"]].count("GAP") == 1
    assert result["required_finding_ids"] == EXPECTED_OPEN_IDS
    assert result["deferred_finding_ids"] == []
    assert result["deferred_items"] == []
    assert not (root / "manifest.json").exists()
    assert not tool.REAL_MANIFEST_PATH.exists()
    assert not tool.REAL_MANIFEST_PATH.parent.exists()


def test_valid_synthetic_manifest_is_met(tool, inputs, tmp_path):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, "valid")
    before = manifest_path.read_bytes()
    result = _verify(tool, root, manifest_path, inputs, binding)
    assert result["met"] is True
    assert result["status"] == "EXTERNAL_EVIDENCE_VALID"
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is True
    assert result["sha256"] == hashlib.sha256(before).hexdigest()
    assert result["evidence_scope"] == tool.SYNTHETIC_EVIDENCE_SCOPE
    assert result["errors"] == []
    assert len(result["items"]) == 9
    assert result["missing_items"] == []
    assert result["checks"] and all(check["passed"] for check in result["checks"])
    assert result["required_finding_ids"] == EXPECTED_OPEN_IDS
    assert result["deferred_finding_ids"] == []
    assert result["deferred_items"] == []
    assert {item["finding_id"] for item in result["items"]} == set(EXPECTED_OPEN_IDS)
    for item in result["items"]:
        assert item["valid"] is True
        assert item["approval_scopes_valid"] is True
        assert item["missing_classes"] == []
        assert item["extra_classes"] == []
        assert {entry["evidence_class"] for entry in item["evidence"]} == set(
            item["required_classes"]
        )
        assert all(entry["hash_valid"] and entry["record_valid"] for entry in item["evidence"])
    assert manifest_path.read_bytes() == before


def test_hash_and_semantic_verification_are_independent(tool, inputs, tmp_path):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, "independence")
    manifest = _manifest(root)
    proposal = _item(manifest, "PROPOSAL-IDENTITY-001")
    entry = proposal["evidence"][0]
    record_path = root / entry["path"]
    record = json.loads(record_path.read_text(encoding="utf-8"))

    # Valid JSON with different bytes: SHA fails, semantic validation still passes.
    record_path.write_text(
        json.dumps(record, indent=4, sort_keys=False, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    result = _verify(tool, root, manifest_path, inputs, binding)
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is True
    assert result["met"] is False
    assert result["status"] == "EXTERNAL_EVIDENCE_INVALID"
    assert any("sha256_mismatch" in error for error in result["errors"])

    # Matching bytes for invalid JSON: SHA passes, semantic validation fails.
    record_path.write_text("{\n", encoding="utf-8")
    entry["sha256"] = _sha(record_path)
    _write_manifest(root, manifest)
    result = _verify(tool, root, manifest_path, inputs, binding)
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is False
    assert result["met"] is False
    assert any("record_json_invalid" in error for error in result["errors"])
    assert "PROPOSAL-IDENTITY-001" in {
        item["finding_id"] for item in result["missing_items"]
    }


@pytest.mark.parametrize(
    ("case", "expected", "expected_hash"),
    [
        ("manifest_schema", "manifest_schema_mismatch", True),
        ("manifest_schema_version", "manifest_schema_version_mismatch", True),
        ("manifest_scope", "manifest_evidence_scope_mismatch", True),
        ("missing_generated_by", "manifest_missing_field:generated_by", True),
        ("missing_items", "manifest_missing_field:items", False),
        ("items_not_list", "manifest_items_not_list", False),
        ("manifest_not_mapping", "manifest_not_mapping", False),
        ("invalid_json", "manifest_json_invalid", False),
    ],
)
def test_manifest_structure_failures_are_structured(
    tool, inputs, tmp_path, case, expected, expected_hash
):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, f"m-{case}")
    manifest = _manifest(root)
    if case == "manifest_schema":
        manifest["schema"] = "wrong/1.0.0"
        _write_manifest(root, manifest)
    elif case == "manifest_schema_version":
        manifest["schema_version"] = "9.9.9"
        _write_manifest(root, manifest)
    elif case == "manifest_scope":
        manifest["evidence_scope"] = tool.REAL_EVIDENCE_SCOPE
        _write_manifest(root, manifest)
    elif case == "missing_generated_by":
        manifest.pop("generated_by")
        _write_manifest(root, manifest)
    elif case == "missing_items":
        manifest.pop("items")
        _write_manifest(root, manifest)
    elif case == "items_not_list":
        manifest["items"] = {}
        _write_manifest(root, manifest)
    elif case == "manifest_not_mapping":
        manifest_path.write_text("[]\n", encoding="utf-8")
    elif case == "invalid_json":
        manifest_path.write_text("{\n", encoding="utf-8")
    result = _verify(tool, root, manifest_path, inputs, binding)
    assert result["met"] is False
    assert result["status"] == "EXTERNAL_EVIDENCE_INVALID"
    assert result["semantic_verified"] is False
    assert result["hash_verified"] is expected_hash
    assert result["errors"]
    assert any(expected in error for error in result["errors"])


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("schema", "schema_mismatch"),
        ("schema_version", "schema_version_mismatch"),
        ("contract", "contract_mismatch"),
        ("finding_id", "finding_id_mismatch"),
        ("evidence_class", "evidence_class_mismatch"),
        ("evidence_scope", "evidence_scope_mismatch"),
        ("missing_field", "missing_approval_id"),
        ("empty_approval_id", "approval_id_invalid"),
        ("naive_issued_at", "issued_at_not_timezone_aware_iso8601"),
        ("empty_method", "verification_method_invalid"),
        ("origin_real", "evidence_origin_scope_mismatch"),
        ("phase_post", "post_execution_rejected"),
        ("phase_bogus", "verification_phase_unsupported"),
        ("status_not_approved", "not_approved:NOT_APPROVED"),
        ("status_revoked", "not_approved:REVOKED"),
        ("status_expired", "not_approved:EXPIRED"),
        ("status_unverified", "not_approved:UNVERIFIED"),
        ("result_fail", "verification_not_pass:FAIL"),
        ("result_unverified", "verification_not_pass:UNVERIFIED"),
        ("revoked_true", ":revoked"),
        ("revoked_string", "revoked_not_strict_bool"),
        ("expired", ":expired"),
        ("not_yet_valid", "not_yet_valid"),
        ("inverted_window", "validity_window_inverted"),
        ("missing_validity_key", "validity_missing_revoked"),
        ("naive_not_before", "not_before_not_timezone_aware_iso8601"),
        ("naive_expires_at", "expires_at_not_timezone_aware_iso8601"),
        ("target_reordered", "target_binding_mismatch"),
        ("target_extra", "target_binding_mismatch"),
        ("target_missing_input", "target_binding_mismatch"),
        ("target_input_changed", "target_binding_mismatch"),
        ("target_not_mapping", "target_binding_not_mapping"),
        ("scope_missing", "scope_set_mismatch"),
        ("scope_extra", "scope_set_mismatch"),
        ("scope_duplicate", "duplicate_scope"),
        ("scope_whitespace", "scope_set_mismatch"),
    ],
)
def test_invalid_records_rejected_with_hash_independence(
    tool, inputs, tmp_path, case, expected
):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, f"r-{case}")
    manifest = _manifest(root)
    proposal = _item(manifest, "PROPOSAL-IDENTITY-001")
    entry = proposal["evidence"][0]
    record = json.loads((root / entry["path"]).read_text(encoding="utf-8"))
    if case == "schema":
        record["schema"] = "wrong"
    elif case == "schema_version":
        record["schema_version"] = "9.9.9"
    elif case == "contract":
        record["contract"] = "wrong"
    elif case == "finding_id":
        record["finding_id"] = "OTHER-FINDING-001"
    elif case == "evidence_class":
        record["evidence_class"] = "AUTHORITY_REQUIRED"
    elif case == "evidence_scope":
        record["evidence_scope"] = tool.REAL_EVIDENCE_SCOPE
    elif case == "missing_field":
        record.pop("approval_id")
    elif case == "empty_approval_id":
        record["approval_id"] = ""
    elif case == "naive_issued_at":
        record["issued_at"] = "2026-12-16T12:00:00"
    elif case == "empty_method":
        record["verification_method"] = ""
    elif case == "origin_real":
        record["evidence_origin"] = "REAL_EXTERNAL"
    elif case == "phase_post":
        record["verification_phase"] = "POST_EXECUTION"
    elif case == "phase_bogus":
        record["verification_phase"] = "LATER"
    elif case.startswith("status_"):
        record["approval_status"] = {
            "status_not_approved": "NOT_APPROVED",
            "status_revoked": "REVOKED",
            "status_expired": "EXPIRED",
            "status_unverified": "UNVERIFIED",
        }[case]
    elif case.startswith("result_"):
        record["verification_result"] = {
            "result_fail": "FAIL",
            "result_unverified": "UNVERIFIED",
        }[case]
    elif case == "revoked_true":
        record["validity"]["revoked"] = True
    elif case == "revoked_string":
        record["validity"]["revoked"] = "false"
    elif case == "expired":
        record["validity"]["not_before"] = (NOW - timedelta(hours=2)).isoformat()
        record["validity"]["expires_at"] = (NOW - timedelta(hours=1)).isoformat()
    elif case == "not_yet_valid":
        record["validity"]["not_before"] = (NOW + timedelta(hours=1)).isoformat()
        record["validity"]["expires_at"] = (NOW + timedelta(hours=2)).isoformat()
    elif case == "inverted_window":
        record["validity"]["not_before"] = (NOW + timedelta(hours=1)).isoformat()
        record["validity"]["expires_at"] = (NOW - timedelta(hours=1)).isoformat()
    elif case == "missing_validity_key":
        record["validity"].pop("revoked")
    elif case == "naive_not_before":
        record["validity"]["not_before"] = "2026-12-15T12:00:00"
    elif case == "naive_expires_at":
        record["validity"]["expires_at"] = "2026-12-17T12:00:00"
    elif case == "target_reordered":
        record["target_binding"]["candidate_ids"] = list(
            reversed(record["target_binding"]["candidate_ids"])
        )
    elif case == "target_extra":
        record["target_binding"]["extra"] = "not allowed"
    elif case == "target_missing_input":
        record["target_binding"].pop("input_identity")
    elif case == "target_input_changed":
        record["target_binding"]["input_identity"]["wave"] = 999
    elif case == "target_not_mapping":
        record["target_binding"] = ["not", "a", "mapping"]
    elif case == "scope_missing":
        record["approval_scopes"] = record["approval_scopes"][:-1]
    elif case == "scope_extra":
        record["approval_scopes"] = record["approval_scopes"] + ["extra-scope"]
    elif case == "scope_duplicate":
        record["approval_scopes"] = record["approval_scopes"] + [
            record["approval_scopes"][0]
        ]
    elif case == "scope_whitespace":
        record["approval_scopes"][0] = record["approval_scopes"][0] + " "
    else:  # pragma: no cover
        raise AssertionError(case)
    _rewrite_record(root, manifest, proposal, 0, record)
    result = _verify(tool, root, manifest_path, inputs, binding)
    assert result["met"] is False
    assert result["status"] == "EXTERNAL_EVIDENCE_INVALID"
    assert result["semantic_verified"] is False
    assert result["hash_verified"] is True
    assert any(expected in error for error in result["errors"])


def test_nested_binding_dict_order_is_not_significant(tool, inputs, tmp_path):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, "binding-order")
    manifest = _manifest(root)
    proposal = _item(manifest, "PROPOSAL-IDENTITY-001")
    entry = proposal["evidence"][0]
    record = json.loads((root / entry["path"]).read_text(encoding="utf-8"))
    binding_value = record["target_binding"]
    reordered_binding = {
        key: binding_value[key]
        for key in reversed(list(binding_value.keys()))
    }
    reordered_binding["input_identity"] = {
        key: binding_value["input_identity"][key]
        for key in reversed(list(binding_value["input_identity"].keys()))
    }
    record["target_binding"] = reordered_binding
    _rewrite_record(root, manifest, proposal, 0, record)
    result = _verify(tool, root, manifest_path, inputs, binding)
    assert result["met"] is True
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is True


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("manifest_missing_scope", "scope_set_mismatch"),
        ("manifest_extra_scope", "scope_set_mismatch"),
        ("manifest_duplicate_scope", "duplicate_scope"),
        ("manifest_scope_whitespace", "scope_set_mismatch"),
        ("manifest_nonempty_scope", "scope_not_nonempty_string"),
        ("manifest_missing_scopes_key", "manifest_item_missing_approval_scopes"),
    ],
)
def test_manifest_approval_scopes_are_exact_sets(
    tool, inputs, tmp_path, case, expected
):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, f"s-{case}")
    manifest = _manifest(root)
    proposal = _item(manifest, "PROPOSAL-IDENTITY-001")
    scopes = proposal["approval_scopes"]
    if case == "manifest_missing_scope":
        proposal["approval_scopes"] = scopes[:-1]
    elif case == "manifest_extra_scope":
        proposal["approval_scopes"] = scopes + ["extra"]
    elif case == "manifest_duplicate_scope":
        proposal["approval_scopes"] = scopes + [scopes[0]]
    elif case == "manifest_scope_whitespace":
        proposal["approval_scopes"] = [scopes[0] + " "] + scopes[1:]
    elif case == "manifest_nonempty_scope":
        proposal["approval_scopes"] = [""] + scopes[1:]
    elif case == "manifest_missing_scopes_key":
        proposal.pop("approval_scopes")
    _write_manifest(root, manifest)
    result = _verify(tool, root, manifest_path, inputs, binding)
    assert result["met"] is False
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is False
    assert any(expected in error for error in result["errors"])


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("extra_class", "extra_evidence_classes:AUTHORITY_REQUIRED"),
        ("duplicate_class", "duplicate_evidence_class:RUNTIME_REQUIRED"),
        ("missing_class", "missing_required_evidence_classes:SCIENTIFIC_REQUIRED"),
        ("invalid_class", "invalid_evidence_class"),
        ("missing_evidence_class_key", "missing_evidence_class"),
    ],
)
def test_class_sets_are_exact_and_required(tool, inputs, tmp_path, case, expected):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, f"c-{case}")
    manifest = _manifest(root)
    if case in ("extra_class", "duplicate_class"):
        proposal = _item(manifest, "PROPOSAL-IDENTITY-001")
        base_entry = proposal["evidence"][0]
        base_record = json.loads((root / base_entry["path"]).read_text(encoding="utf-8"))
        if case == "extra_class":
            cls = "AUTHORITY_REQUIRED"
        else:
            cls = "RUNTIME_REQUIRED"
        record = copy.deepcopy(base_record)
        record["evidence_class"] = cls
        rel = f"evidence/PROPOSAL-IDENTITY-001/{case}-{cls}.json"
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        proposal["evidence"].append(
            {"evidence_class": cls, "path": rel, "sha256": _sha(path)}
        )
        _write_manifest(root, manifest)
    elif case == "missing_class":
        ctx = _item(manifest, "CTX-SCHEMA-001")
        ctx["evidence"].pop()
        _write_manifest(root, manifest)
    elif case == "invalid_class":
        proposal = _item(manifest, "PROPOSAL-IDENTITY-001")
        proposal["evidence"][0]["evidence_class"] = "RUNTIME"
        _write_manifest(root, manifest)
    elif case == "missing_evidence_class_key":
        proposal = _item(manifest, "PROPOSAL-IDENTITY-001")
        proposal["evidence"][0].pop("evidence_class")
        _write_manifest(root, manifest)
    result = _verify(tool, root, manifest_path, inputs, binding)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert result["hash_verified"] is True
    assert any(expected in error for error in result["errors"])


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("missing_item", "finding_not_covered"),
        ("duplicate_item", "duplicate_finding_id"),
        ("unknown_item", "unknown_finding_id"),
    ],
)
def test_finding_set_is_exactly_the_nine_open_ids(
    tool, inputs, tmp_path, case, expected
):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, f"f-{case}")
    manifest = _manifest(root)
    proposal = _item(manifest, "PROPOSAL-IDENTITY-001")
    if case == "missing_item":
        manifest["items"] = [
            item
            for item in manifest["items"]
            if item["finding_id"] != "PROPOSAL-IDENTITY-001"
        ]
    elif case == "duplicate_item":
        manifest["items"].append(copy.deepcopy(proposal))
    elif case == "unknown_item":
        proposal["finding_id"] = "UNKNOWN-FINDING-001"
    _write_manifest(root, manifest)
    result = _verify(tool, root, manifest_path, inputs, binding)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any(expected in error for error in result["errors"])
    if case in ("missing_item", "unknown_item"):
        assert "PROPOSAL-IDENTITY-001" in {
            item["finding_id"] for item in result["missing_items"]
        }


@pytest.mark.parametrize(
    ("case", "expected", "expected_hash"),
    [
        ("traversal", "evidence_path_not_safe_relative", False),
        ("absolute", "evidence_path_absolute", False),
        ("backslash", "evidence_path_unsafe_character", False),
        ("missing_file", "evidence_file_unreadable", False),
        ("bad_sha_format", "sha256_not_64_hex", False),
        ("duplicate_path", "duplicate_path_within_finding", True),
    ],
)
def test_evidence_paths_files_and_hashes_are_checked(
    tool, inputs, tmp_path, case, expected, expected_hash
):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, f"p-{case}")
    manifest = _manifest(root)
    proposal = _item(manifest, "PROPOSAL-IDENTITY-001")
    entry = proposal["evidence"][0]
    if case == "traversal":
        entry["path"] = "../escape.json"
    elif case == "absolute":
        entry["path"] = "/tmp/escape.json"
    elif case == "backslash":
        entry["path"] = "evidence\\escape.json"
    elif case == "missing_file":
        (root / entry["path"]).unlink()
    elif case == "bad_sha_format":
        entry["sha256"] = "not-a-sha256"
    elif case == "duplicate_path":
        # Same path reused for a second class in the same finding.
        duplicate = copy.deepcopy(entry)
        duplicate["evidence_class"] = "AUTHORITY_REQUIRED"
        proposal["evidence"].append(duplicate)
    _write_manifest(root, manifest)
    result = _verify(tool, root, manifest_path, inputs, binding)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert result["hash_verified"] is expected_hash
    assert any(expected in error for error in result["errors"])
    assert not Path("/tmp/escape.json").exists()
    assert not (root.parent / "escape.json").exists()


def test_expected_scope_cannot_be_promoted(tool, inputs, tmp_path):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, "promotion")
    result = _verify(
        tool, root, manifest_path, inputs, binding, scope=tool.REAL_EVIDENCE_SCOPE
    )
    assert result["met"] is False
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is False
    assert any("manifest_evidence_scope_mismatch" in error for error in result["errors"])
    assert any("evidence_scope_mismatch" in error for error in result["errors"])
    assert any("evidence_origin_scope_mismatch" in error for error in result["errors"])
    bad_scope = _verify(tool, root, manifest_path, inputs, binding, scope="UNSUPPORTED")
    assert bad_scope["met"] is False
    assert bad_scope["semantic_verified"] is False
    assert any("expected_scope_unsupported" in error for error in bad_scope["errors"])


def test_validity_window_is_inclusive_and_naive_now_is_rejected(
    tool, inputs, tmp_path
):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, "boundary")
    manifest = _manifest(root)
    for item in manifest["items"]:
        for entry in item["evidence"]:
            path = root / entry["path"]
            record = json.loads(path.read_text(encoding="utf-8"))
            record["validity"] = {
                "not_before": NOW.isoformat(),
                "expires_at": NOW.isoformat(),
                "revoked": False,
            }
            path.write_text(
                json.dumps(record, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            entry["sha256"] = _sha(path)
    _write_manifest(root, manifest)

    at_boundary = _verify(tool, root, manifest_path, inputs, binding)
    assert at_boundary["met"] is True
    assert at_boundary["hash_verified"] is True
    assert at_boundary["semantic_verified"] is True

    after = _verify(
        tool, root, manifest_path, inputs, binding, now=NOW + timedelta(seconds=1)
    )
    assert after["met"] is False
    assert after["hash_verified"] is True
    assert after["semantic_verified"] is False
    assert any(":expired" in error for error in after["errors"])

    before = _verify(
        tool, root, manifest_path, inputs, binding, now=NOW - timedelta(seconds=1)
    )
    assert before["met"] is False
    assert before["hash_verified"] is True
    assert before["semantic_verified"] is False
    assert any("not_yet_valid" in error for error in before["errors"])

    naive = _verify(
        tool,
        root,
        manifest_path,
        inputs,
        binding,
        now=datetime(2026, 12, 16, 12, 0),
    )
    assert naive["met"] is False
    assert naive["hash_verified"] is True
    assert naive["semantic_verified"] is False
    assert any("now_utc_not_timezone_aware" in error for error in naive["errors"])


def test_deferred_product_integration_requires_eight_and_can_be_met(
    tool, inputs, tmp_path
):
    deferred = ("PRODUCT-INTEGRATION-001",)
    root, manifest_path, binding = _fresh(
        tmp_path,
        tool,
        inputs,
        "deferred-product-integration",
        deferred_finding_ids=deferred,
    )
    manifest = _manifest(root)
    assert len(manifest["items"]) == 8
    # 16 total required class entries for all nine findings; PRODUCT-INTEGRATION-001
    # contributes two (RUNTIME_REQUIRED, AUTHORITY_REQUIRED), so eight findings need 14.
    assert sum(len(item["evidence"]) for item in manifest["items"]) == 14
    assert deferred[0] not in {item["finding_id"] for item in manifest["items"]}

    result = _verify(
        tool,
        root,
        manifest_path,
        inputs,
        binding,
        deferred_finding_ids=deferred,
    )
    assert result["met"] is True
    assert result["status"] == "EXTERNAL_EVIDENCE_VALID"
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is True
    assert result["required_finding_ids"] == [
        finding_id for finding_id in EXPECTED_OPEN_IDS if finding_id != deferred[0]
    ]
    assert result["deferred_finding_ids"] == [deferred[0]]
    assert len(result["deferred_items"]) == 1
    deferred_item = result["deferred_items"][0]
    assert deferred_item["finding_id"] == deferred[0]
    assert deferred_item["kind"] == "GAP"
    assert deferred_item["primary_class"] == "AUTHORITY_REQUIRED"
    assert set(deferred_item["required_classes"]) == {
        "RUNTIME_REQUIRED",
        "AUTHORITY_REQUIRED",
    }
    assert isinstance(deferred_item["reason"], str) and deferred_item["reason"]
    assert deferred_item["basis"]
    assert len(result["items"]) == 8
    assert result["missing_items"] == []
    assert result["errors"] == []

    # Default remains all nine: the same 8-finding manifest is incomplete then.
    default_result = _verify(tool, root, manifest_path, inputs, binding)
    assert default_result["met"] is False
    assert default_result["required_finding_ids"] == EXPECTED_OPEN_IDS
    assert default_result["deferred_finding_ids"] == []
    assert default_result["deferred_items"] == []
    assert {
        item["finding_id"] for item in default_result["missing_items"]
    } == {"PRODUCT-INTEGRATION-001"}


def test_manifest_with_deferred_finding_evidence_is_rejected_preapproval(
    tool, inputs, tmp_path
):
    deferred = ("PRODUCT-INTEGRATION-001",)
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, "deferred-extra")
    assert len(_manifest(root)["items"]) == 9
    result = _verify(
        tool,
        root,
        manifest_path,
        inputs,
        binding,
        deferred_finding_ids=deferred,
    )
    assert result["met"] is False
    assert result["status"] == "EXTERNAL_EVIDENCE_INVALID"
    assert result["semantic_verified"] is False
    assert result["required_finding_ids"] == [
        finding_id for finding_id in EXPECTED_OPEN_IDS if finding_id != deferred[0]
    ]
    assert result["deferred_finding_ids"] == [deferred[0]]
    assert len(result["deferred_items"]) == 1
    assert any(
        "deferred_finding_not_preapproval_evidence:PRODUCT-INTEGRATION-001" in error
        for error in result["errors"]
    )
    assert any("manifest_finding_set_mismatch_with_open_findings" in error for error in result["errors"])


def test_deferred_finding_ids_missing_manifest_exposes_separation(
    tool, inputs, tmp_path
):
    root = tmp_path / "missing-deferred"
    root.mkdir()
    deferred = ("PRODUCT-INTEGRATION-001",)
    result = tool.verify_external_evidence(
        root,
        root / "manifest.json",
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_scope=tool.REAL_EVIDENCE_SCOPE,
        expected_binding=_binding(tool),
        now_utc=NOW,
        deferred_finding_ids=deferred,
    )
    assert result["met"] is False
    assert result["status"] == "MISSING_REAL_EXTERNAL_EVIDENCE"
    assert result["errors"] == []
    assert result["required_finding_ids"] == [
        finding_id for finding_id in EXPECTED_OPEN_IDS if finding_id != deferred[0]
    ]
    assert result["deferred_finding_ids"] == [deferred[0]]
    assert len(result["deferred_items"]) == 1
    assert [item["finding_id"] for item in result["missing_items"]] == [
        finding_id for finding_id in EXPECTED_OPEN_IDS if finding_id != deferred[0]
    ]


@pytest.mark.parametrize(
    ("bad_deferred", "expected_error"),
    [
        (("UNKNOWN-FINDING-001",), "deferred_finding_id_unknown:UNKNOWN-FINDING-001"),
        (
            ("PRODUCT-INTEGRATION-001", "PRODUCT-INTEGRATION-001"),
            "deferred_finding_id_duplicate:PRODUCT-INTEGRATION-001",
        ),
        (("LIGAND-REFERENCE-001",), "deferred_finding_id_unknown:LIGAND-REFERENCE-001"),
        (("PRODUCT-INTEGRATION-001", 7), "deferred_finding_id_not_string:1"),
        ("PRODUCT-INTEGRATION-001", "deferred_finding_ids_not_sequence"),
    ],
)
def test_invalid_deferred_finding_ids_fail_closed(
    tool, inputs, tmp_path, bad_deferred, expected_error
):
    root, manifest_path, binding = _fresh(tmp_path, tool, inputs, "bad-deferred")
    result = _verify(
        tool,
        root,
        manifest_path,
        inputs,
        binding,
        deferred_finding_ids=bad_deferred,
    )
    assert result["met"] is False
    assert result["status"] == "EXTERNAL_EVIDENCE_INVALID"
    assert result["semantic_verified"] is False
    assert result["required_finding_ids"] == EXPECTED_OPEN_IDS
    assert result["deferred_items"] == []
    assert any(expected_error in error for error in result["errors"])


def test_invalid_deferred_id_with_missing_manifest_fails_closed(
    tool, inputs, tmp_path
):
    root = tmp_path / "missing-bad-deferred"
    root.mkdir()
    result = tool.verify_external_evidence(
        root,
        root / "manifest.json",
        data_contract=inputs["data_contract"],
        closure_criteria=inputs["closure_criteria"],
        expected_scope=tool.REAL_EVIDENCE_SCOPE,
        expected_binding=_binding(tool),
        now_utc=NOW,
        deferred_finding_ids=("UNKNOWN-FINDING-001",),
    )
    assert result["met"] is False
    assert result["status"] == "MISSING_REAL_EXTERNAL_EVIDENCE"
    assert result["required_finding_ids"] == EXPECTED_OPEN_IDS
    assert result["deferred_items"] == []
    assert "deferred_finding_id_unknown:UNKNOWN-FINDING-001" in result["errors"]


def test_build_validation_report_is_synthetic_only(tool):
    report = tool.build_validation_report()
    assert report["schema"] == "r7-sf1c-wave20-g6-evidence-contract-validation/1.0.0"
    assert report["evidence_scope"] == tool.SYNTHETIC_EVIDENCE_SCOPE
    assert report["external_evidence_state"]["real_manifest_exists"] is False
    missing = report["external_evidence_state"]["missing_check"]
    assert missing["met"] is False
    assert missing["status"] == "MISSING_REAL_EXTERNAL_EVIDENCE"
    assert missing["missing_item_count"] == 9
    assert missing["missing_finding_ids"] == EXPECTED_OPEN_IDS
    assert missing["errors"] == []
    synthetic = report["synthetic_fixture_validation"]
    assert synthetic["met"] is True
    assert synthetic["status"] == "EXTERNAL_EVIDENCE_VALID"
    assert synthetic["hash_verified"] is True
    assert synthetic["semantic_verified"] is True
    assert synthetic["item_count"] == 9
    assert synthetic["missing_item_count"] == 0
    assert synthetic["error_count"] == 0
    baseline = report["frozen_inputs"]["wave20_baseline"]
    assert baseline["matches_expected"] is True
    assert baseline["expected_entry_count"] == 511
    assert baseline["entry_count"] == 511
    separation = report["pre_post_approval_separation"]
    assert separation["deferred_finding_ids"] == ["PRODUCT-INTEGRATION-001"]
    assert separation["required_finding_count"] == 8
    assert len(separation["required_finding_ids"]) == 8
    assert "PRODUCT-INTEGRATION-001" not in separation["required_finding_ids"]
    # Full nine-finding fixture has 16 required evidence classes; PRODUCT-INTEGRATION-001
    # contributes two of them, leaving 14 required entries for the other eight findings.
    assert separation["evidence_entry_count"] == 14
    assert separation["met"] is True
    assert separation["status"] == "EXTERNAL_EVIDENCE_VALID"
    assert len(separation["deferred_items"]) == 1
    assert separation["deferred_items"][0]["finding_id"] == "PRODUCT-INTEGRATION-001"
    assert separation["deferred_items"][0]["reason_present"] is True
    assert separation["deferred_items"][0]["basis_present"] is True
    assert report["no_execution"]["evaluator_calls_this_wave"] == 0
    assert report["no_execution"]["cumulative_evaluator_calls_reported_by_wave19"] == 104
    assert report["execution_approval"]["granted"] is False
    assert not tool.REAL_MANIFEST_PATH.exists()


def test_evidence_artifacts_if_present_are_consistent(tool):
    if not EVIDENCE_DIR.exists():
        pytest.skip("Wave 20 evidence directory not generated yet")
    expected_docs = [
        EVIDENCE_DIR / "README.md",
        EVIDENCE_DIR / "G6-EVIDENCE-CONTRACT.md",
        EVIDENCE_DIR / "no-execution-statement.md",
        EVIDENCE_DIR / "validation-report.json",
    ]
    for path in expected_docs:
        assert path.is_file(), path
    report = json.loads(
        (EVIDENCE_DIR / "validation-report.json").read_text(encoding="utf-8")
    )
    assert report == tool.build_validation_report()
    manifest_path = EVIDENCE_DIR / "FILE-SHA.tsv"
    if not manifest_path.exists():
        pytest.skip("Wave 20 evidence manifest not generated yet")
    lines = manifest_path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "sha256\tbytes\tpath"
    rows = [line.split("\t") for line in lines[1:] if line.strip()]
    assert rows
    listed = {parts[2] for parts in rows}
    for path in expected_docs:
        assert str(path.relative_to(ROOT)) in listed
    for parts in rows:
        assert len(parts) == 3
        sha, size, rel = parts
        target = ROOT / rel
        assert target.is_file(), rel
        assert len(sha) == 64
        assert int(size) == target.stat().st_size
        assert sha == _sha(target)
    assert str(manifest_path.relative_to(ROOT)) not in listed
    assert (EVIDENCE_DIR / "test-log.txt").exists()
