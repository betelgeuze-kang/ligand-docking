"""Wave 22 runtime-stage contract tests (static, synthetic, no execution).

All synthetic fixtures live under ``tmp_path``. The frozen Wave 19 report is
read only and pinned by SHA-256; no scorer, native extension, worker, bridge,
CASF, docking, molecular, or evaluator path is invoked.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = ROOT / "tools/r7/sf1c_wave22_runtime_stage_contract.py"
READINESS = (
    ROOT / "r7-evidence/r7-wave19-agent-b-runtime-readiness/runtime-readiness.json"
)
NOW = "2026-12-16T12:00:00Z"


def _load_contract():
    spec = importlib.util.spec_from_file_location(
        "sf1c_wave22_runtime_stage_contract_under_test", TOOL_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONTRACT = _load_contract()
CHECKOUT = ROOT


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _binding() -> dict[str, Any]:
    return {
        "target_id": "1gpk",
        "candidate_ids": ["1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231"],
        "input_identity": {
            "wave19_runtime_readiness_sha256": (
                CONTRACT.HISTORICAL_READINESS_SHA256
            ),
            "wave22_baseline_manifest_sha256": (
                CONTRACT.HISTORICAL_BASELINE_MANIFEST_SHA256
            ),
            "wave22_fixture_note": "synthetic-wave22-test-binding",
        },
    }


def _component_doc(spec: dict[str, Any]) -> dict[str, Any]:
    if spec["required_for_pre_approval"]:
        status = CONTRACT.COMPONENT_PASS
        evidence_ref = f"synthetic:pre-approval:{spec['component_id']}"
    else:
        status = CONTRACT.DEFERRED_STATUS_BY_STAGE[spec["phase"]]
        evidence_ref = None
    return {
        "component_id": spec["component_id"],
        "phase": spec["phase"],
        "required_for_pre_approval": spec["required_for_pre_approval"],
        "status": status,
        "evidence_ref": evidence_ref,
    }


def _items_doc() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item_id in CONTRACT.HISTORICAL_ITEM_IDS:
        items.append(
            {
                "item_id": item_id,
                "item_kind": CONTRACT.HISTORICAL_ITEM_KINDS[item_id],
                "historical_status": CONTRACT.HISTORICAL_ITEM_STATUSES[item_id],
                "components": [
                    _component_doc(spec)
                    for spec in CONTRACT.STAGE_COMPONENT_SPECS
                    if spec["item_id"] == item_id
                ],
            }
        )
    return items


def _verification_doc() -> dict[str, Any]:
    return {
        "schema": CONTRACT.VERIFICATION_SCHEMA,
        "schema_version": CONTRACT.CONTRACT_VERSION,
        "contract": CONTRACT.VERIFICATION_CONTRACT,
        "wave": 22,
        "evidence_scope": CONTRACT.SYNTHETIC_EVIDENCE_SCOPE,
        "verification_origin": CONTRACT.EVIDENCE_ORIGIN_BY_SCOPE[
            CONTRACT.SYNTHETIC_EVIDENCE_SCOPE
        ],
        "generated_by": "synthetic-wave22-test-fixture",
        "no_execution_statement": (
            "Synthetic contract fixture only; no scorer, native, worker, "
            "bridge, molecular, or evaluator call was made."
        ),
        "evaluator_cumulative_calls": 104,
        "historical_readiness_sha256": CONTRACT.HISTORICAL_READINESS_SHA256,
        "target_binding": _binding(),
        "stage_dependencies": CONTRACT._expected_stage_dependencies_json(),
        "items": _items_doc(),
    }


def _mapping_doc(
    verification: dict[str, Any], *, verification_sha256: str | None = None
) -> dict[str, Any]:
    verification_sha = verification_sha256 or "0" * 64
    return {
        "schema": CONTRACT.MAPPING_SCHEMA,
        "schema_version": CONTRACT.CONTRACT_VERSION,
        "contract": CONTRACT.MAPPING_CONTRACT,
        "wave": 22,
        "evidence_scope": verification["evidence_scope"],
        "verification_origin": verification["verification_origin"],
        "generated_by": "synthetic-wave22-test-fixture",
        "no_execution_statement": verification["no_execution_statement"],
        "evaluator_cumulative_calls": 104,
        "historical_readiness_sha256": CONTRACT.HISTORICAL_READINESS_SHA256,
        "verification_sha256": verification_sha,
        "target_binding": copy.deepcopy(verification["target_binding"]),
        "stage_dependencies": copy.deepcopy(verification["stage_dependencies"]),
        "items": copy.deepcopy(verification["items"]),
    }


def _json_bytes(obj: dict[str, Any]) -> bytes:
    return (
        json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True).encode(
            "utf-8"
        )
        + b"\n"
    )


def _write_package(
    tmp_path: Path,
    *,
    verification: dict[str, Any] | None = None,
    mapping: dict[str, Any] | None = None,
    readiness_path: Path = READINESS,
    recompute_mapping_sha: bool = True,
    verification_raw: bytes | None = None,
    mapping_raw: bytes | None = None,
) -> tuple[Path, Path, Path]:
    verification_doc = verification or _verification_doc()
    verification_bytes = (
        verification_raw
        if verification_raw is not None
        else _json_bytes(verification_doc)
    )
    mapping_doc = mapping or _mapping_doc(
        verification_doc, verification_sha256=_sha(verification_bytes)
    )
    if mapping is not None and recompute_mapping_sha:
        mapping_doc = copy.deepcopy(mapping)
        mapping_doc["verification_sha256"] = _sha(verification_bytes)
    mapping_bytes = (
        mapping_raw if mapping_raw is not None else _json_bytes(mapping_doc)
    )
    package = tmp_path / "wave22-package"
    package.mkdir(parents=True, exist_ok=True)
    verification_path = package / "runtime-stage-verification.json"
    mapping_path = package / "pre-approval-closure-mapping.json"
    verification_path.write_bytes(verification_bytes)
    mapping_path.write_bytes(mapping_bytes)
    return readiness_path, verification_path, mapping_path


def _verify(
    tmp_path: Path,
    *,
    readiness_path: Path = READINESS,
    verification_path: Path | None = None,
    mapping_path: Path | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    if verification_path is None:
        verification_path = tmp_path / "absent-verification.json"
    if mapping_path is None:
        mapping_path = tmp_path / "absent-mapping.json"
    params: dict[str, Any] = {
        "expected_scope": CONTRACT.SYNTHETIC_EVIDENCE_SCOPE,
        "expected_binding": _binding(),
        "now_utc": NOW,
    }
    params.update(overrides)
    return CONTRACT.verify_pre_approval_runtime_closure(
        tmp_path,
        readiness_path=readiness_path,
        verification_path=verification_path,
        mapping_path=mapping_path,
        **params,
    )


def _write_and_verify(
    tmp_path: Path,
    *,
    verification: dict[str, Any] | None = None,
    mapping: dict[str, Any] | None = None,
    readiness_path: Path = READINESS,
    recompute_mapping_sha: bool = True,
    **overrides: Any,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    verification_doc = verification or _verification_doc()
    mapping_doc = mapping or _mapping_doc(
        verification_doc,
        verification_sha256=_sha(_json_bytes(verification_doc)),
    )
    readiness, verification_path, mapping_path = _write_package(
        tmp_path,
        verification=verification_doc,
        mapping=mapping_doc,
        readiness_path=readiness_path,
        recompute_mapping_sha=recompute_mapping_sha,
    )
    result = _verify(
        tmp_path,
        readiness_path=readiness,
        verification_path=verification_path,
        mapping_path=mapping_path,
        **overrides,
    )
    return result, verification_doc, mapping_doc


def _first_deferred(verification: dict[str, Any]) -> dict[str, Any]:
    for item in verification["items"]:
        for component in item["components"]:
            if component["status"] in CONTRACT.DEFERRED_COMPONENT_STATUS_VALUES:
                return component
    raise AssertionError("fixture has no deferred component")


def _component(
    verification: dict[str, Any], component_id: str
) -> dict[str, Any]:
    for item in verification["items"]:
        for component in item["components"]:
            if component["component_id"] == component_id:
                return component
    raise AssertionError(f"component not found: {component_id}")


def _item(verification: dict[str, Any], item_id: str) -> dict[str, Any]:
    for item in verification["items"]:
        if item["item_id"] == item_id:
            return item
    raise AssertionError(f"item not found: {item_id}")


def test_default_real_repo_has_no_wave22_evidence_and_stays_missing():
    assert not (CHECKOUT / CONTRACT.DEFAULT_VERIFICATION_REL).exists()
    assert not (CHECKOUT / CONTRACT.DEFAULT_MAPPING_REL).exists()
    assert _sha(READINESS.read_bytes()) == CONTRACT.HISTORICAL_READINESS_SHA256
    result = CONTRACT.verify_pre_approval_runtime_closure(
        CHECKOUT,
        expected_scope=CONTRACT.REAL_EVIDENCE_SCOPE,
        expected_binding=_binding(),
        now_utc=NOW,
    )
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_MISSING_EVIDENCE
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False
    assert result["errors"] == []
    assert result["historical_item_ids"] == list(CONTRACT.HISTORICAL_ITEM_IDS)
    assert result["missing_item_ids"] == list(CONTRACT.HISTORICAL_ITEM_IDS)
    assert not (CHECKOUT / CONTRACT.DEFAULT_VERIFICATION_REL).exists()
    assert not (CHECKOUT / CONTRACT.DEFAULT_MAPPING_REL).exists()


def test_wave22_worker_request_materialization_is_request_generation_only(
    tmp_path: Path,
):
    assert len(CONTRACT.STAGE_COMPONENT_SPECS) == 22
    assert len(CONTRACT.REQUIRED_PRE_APPROVAL_COMPONENT_IDS) == 12
    assert len(CONTRACT.DEFERRED_COMPONENT_IDS) == 10
    assert "WORKER_REQUEST_MATERIALIZATION" in CONTRACT.DEFERRED_COMPONENT_IDS
    spec = CONTRACT.COMPONENT_SPEC_BY_ID["WORKER_REQUEST_MATERIALIZATION"]
    assert spec["phase"] == CONTRACT.STAGE_REQUEST_GENERATION
    assert spec["required_for_pre_approval"] is False
    assert "complete product worker request" not in spec["description"].lower()
    assert "complete request must be stored" not in spec["rationale"].lower()
    scope_spec = CONTRACT.COMPONENT_SPEC_BY_ID["WORKER_REQUEST_SCOPE_PRE_APPROVAL"]
    assert scope_spec["phase"] == CONTRACT.STAGE_PRE_APPROVAL
    assert scope_spec["required_for_pre_approval"] is True
    assert "schema" in scope_spec["description"].lower()
    assert "input-scope" in scope_spec["description"].lower()
    result, _, _ = _write_and_verify(tmp_path)
    assert result["met"] is True
    assert result["deferred_component_statuses"][
        "WORKER_REQUEST_MATERIALIZATION"
    ] == "DEFERRED_TO_REQUEST_GENERATION"
    assert len(result["historical_items"]) == 9


def test_positive_synthetic_fixture_meets_pre_approval_without_sf1c_approval(
    tmp_path: Path,
):
    readiness, verification_path, mapping_path = _write_package(tmp_path)
    result = _verify(
        tmp_path,
        readiness_path=readiness,
        verification_path=verification_path,
        mapping_path=mapping_path,
    )
    assert result["met"] is True
    assert result["status"] == CONTRACT.STATUS_VERIFIED
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is True
    assert result["binding_verified"] is True
    assert result["pre_approval_components_met"] is True
    assert result["required_for_pre_approval"] == list(
        CONTRACT.REQUIRED_PRE_APPROVAL_COMPONENT_IDS
    )
    assert result["deferred_ids"] == list(CONTRACT.DEFERRED_COMPONENT_IDS)
    assert result["missing_item_ids"] == []
    assert result["missing_component_ids"] == []
    assert result["errors"] == []
    assert result["historical_item_ids"] == list(CONTRACT.HISTORICAL_ITEM_IDS)
    assert len(result["historical_items"]) == 9
    assert len({item["item_id"] for item in result["historical_items"]}) == 9
    assert result["execution_approval_required_for_pre_approval"] is False
    assert result["request_generation_required_for_pre_approval"] is False
    assert result["issuer_authority_verified"] is False
    assert result["evaluator_cumulative_calls"] == 104
    assert result["stage_dependencies_valid"] is True
    assert result["expected_scope"] == CONTRACT.SYNTHETIC_EVIDENCE_SCOPE
    assert result["evidence_scope"] == CONTRACT.SYNTHETIC_EVIDENCE_SCOPE
    assert result["verification_origin"] == "SYNTHETIC_TEST_FIXTURE"
    # The fixture has no SF-1C approval fields and still reaches pre-approval
    # met=True: pre-approval never requires an execution approval to exist.
    verification_doc = _verification_doc()
    assert "approval_id" not in verification_doc
    assert "execution_approval" not in verification_doc
    assert all(
        "approval" not in key.lower() for key in verification_doc
    )
    # Historical item status must never become PASS/CLOSED.
    for item in result["historical_items"]:
        assert item["historical_status"] in (
            "UNCONFIRMED",
            "OPEN_BLOCKER",
        )
        assert item["historical_open"] is True
        assert item["historical_item_closure_status"] != "PASS"
    # All required pre-approval components are PASS; all deferred components
    # remain in non-PASS deferred statuses.
    assert result["required_pre_approval_components"]
    for component in result["required_pre_approval_components"]:
        assert component["status"] == CONTRACT.COMPONENT_PASS
        assert component["passed"] is True
    assert result["deferred_components"]
    for component in result["deferred_components"]:
        assert component["status"] in CONTRACT.DEFERRED_COMPONENT_STATUS_VALUES
        assert component["status"] not in ("PASS", "CLOSED")
    assert result["deferred_component_statuses"] == {
        component["component_id"]: component["expected_status"]
        for component in result["deferred_components"]
    }
    # The expected deferred statuses are present explicitly.
    for spec in CONTRACT.STAGE_COMPONENT_SPECS:
        if not spec["required_for_pre_approval"]:
            assert result["deferred_component_statuses"][
                spec["component_id"]
            ] == CONTRACT.DEFERRED_STATUS_BY_STAGE[spec["phase"]]


def test_positive_fixture_reports_all_nine_items_and_component_breakdown(
    tmp_path: Path,
):
    result, _, _ = _write_and_verify(tmp_path)
    assert result["met"] is True
    ids = [item["item_id"] for item in result["historical_items"]]
    assert ids == list(CONTRACT.HISTORICAL_ITEM_IDS)
    assert len(ids) == len(set(ids)) == 9
    assert result["historical_item_ids"] == list(CONTRACT.HISTORICAL_ITEM_IDS)
    for item in result["historical_items"]:
        assert item["components"]
        phases = {component["phase"] for component in item["components"]}
        assert phases <= set(CONTRACT.STAGE_VALUES)
        for component in item["components"]:
            assert component["component_id"] in CONTRACT.COMPONENT_SPEC_BY_ID
            assert component["required_for_pre_approval"] == (
                component["phase"] == CONTRACT.STAGE_PRE_APPROVAL
            )
    # BLOCKER-01 is split exactly into request generation and post-request
    # approval, and neither is a pre-approval requirement.
    blocker01 = next(
        item for item in result["historical_items"] if item["item_id"] == "BLOCKER-01"
    )
    assert {component["component_id"] for component in blocker01["components"]} == {
        "REQUEST_GENERATION",
        "POST_REQUEST_APPROVAL",
    }
    assert all(
        component["required_for_pre_approval"] is False
        for component in blocker01["components"]
    )
    # BLOCKER-05 is split into pre-approval store identity and deferred
    # approval-store binding.
    blocker05 = next(
        item for item in result["historical_items"] if item["item_id"] == "BLOCKER-05"
    )
    assert {component["component_id"] for component in blocker05["components"]} == {
        "PRODUCTION_BINDING_STORE_IDENTITY",
        "APPROVAL_STORE_BINDING",
    }
    statuses = {
        component["component_id"]: component
        for component in blocker05["components"]
    }
    assert statuses["PRODUCTION_BINDING_STORE_IDENTITY"]["status"] == "PASS"
    assert statuses["APPROVAL_STORE_BINDING"]["status"] == "DEFERRED_TO_APPROVAL"


def test_missing_package_returns_structured_missing_without_exception(tmp_path: Path):
    result = _verify(tmp_path)
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_MISSING_EVIDENCE
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False
    assert result["errors"] == []
    assert result["missing_item_ids"] == list(CONTRACT.HISTORICAL_ITEM_IDS)
    assert result["missing_followup_files"] == ["verification", "mapping"]
    assert result["historical_item_ids"] == list(CONTRACT.HISTORICAL_ITEM_IDS)
    assert len(result["historical_items"]) == 9
    assert all(
        component["status"] == CONTRACT.COMPONENT_MISSING
        for component in result["required_pre_approval_components"]
    )
    for component in result["deferred_components"]:
        spec = CONTRACT.COMPONENT_SPEC_BY_ID[component["component_id"]]
        assert component["status"] == CONTRACT.DEFERRED_STATUS_BY_STAGE[
            spec["phase"]
        ]


def test_missing_default_evidence_does_not_require_expected_binding(tmp_path: Path):
    result = CONTRACT.verify_pre_approval_runtime_closure(
        tmp_path,
        readiness_path=READINESS,
        expected_scope=CONTRACT.SYNTHETIC_EVIDENCE_SCOPE,
        now_utc=NOW,
    )
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_MISSING_EVIDENCE
    assert result["errors"] == []


def test_historical_wave19_hash_change_fails_closed(tmp_path: Path):
    altered = tmp_path / "runtime-readiness-altered.json"
    original = READINESS.read_bytes()
    altered.write_bytes(original + b"\n")
    assert _sha(altered.read_bytes()) != CONTRACT.HISTORICAL_READINESS_SHA256
    result, _, _ = _write_and_verify(
        tmp_path / "package", readiness_path=altered
    )
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_HISTORICAL_INVALID
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False
    assert any("sha256 mismatch" in error for error in result["errors"])
    assert result["historical_item_ids"] == list(CONTRACT.HISTORICAL_ITEM_IDS)
    assert len(result["historical_items"]) == 9


def test_missing_historical_report_fails_closed_without_exception(tmp_path: Path):
    missing = tmp_path / "does-not-exist.json"
    result, _, _ = _write_and_verify(tmp_path, readiness_path=missing)
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_HISTORICAL_INVALID
    assert result["historical_item_ids"] == list(CONTRACT.HISTORICAL_ITEM_IDS)
    assert result["errors"]


@pytest.mark.parametrize("mutation", ["missing", "duplicate"])
def test_historical_item_coverage_is_validated_even_if_pin_is_recomputed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: str
):
    document = json.loads(READINESS.read_text(encoding="utf-8"))
    if mutation == "missing":
        document["unconfirmed_items"] = document["unconfirmed_items"][1:]
    else:
        document["unconfirmed_items"].append(
            copy.deepcopy(document["unconfirmed_items"][0])
        )
    path = tmp_path / f"historical-{mutation}.json"
    data = _json_bytes(document)
    path.write_bytes(data)
    monkeypatch.setattr(CONTRACT, "HISTORICAL_READINESS_SHA256", _sha(data))
    result = CONTRACT.verify_historical_runtime_readiness(path)
    assert result["valid"] is False
    assert any(
        f"{mutation}" in error or "duplicate" in error
        for error in result["errors"]
    )


def test_missing_item_in_verification_fails_closed(tmp_path: Path):
    verification = _verification_doc()
    removed = verification["items"].pop(0)["item_id"]
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_INVALID
    assert result["semantic_verified"] is False
    assert removed in result["missing_item_ids"]
    assert all(
        error for error in result["errors"] if "missing" in error or removed in error
    )
    assert result["historical_item_ids"] == list(CONTRACT.HISTORICAL_ITEM_IDS)


def test_duplicate_item_in_verification_fails_closed(tmp_path: Path):
    verification = _verification_doc()
    verification["items"].append(copy.deepcopy(verification["items"][0]))
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any("duplicate item" in error for error in result["errors"])


def test_missing_required_component_fails_closed(tmp_path: Path):
    verification = _verification_doc()
    item = _item(verification, "UNCONFIRMED-WORKER")
    removed = next(
        component
        for component in item["components"]
        if component["required_for_pre_approval"]
    )
    item["components"].remove(removed)
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert removed["component_id"] in result["missing_component_ids"]
    assert removed["component_id"] in result["failed_required_pre_approval_component_ids"]
    assert any("missing" in error for error in result["errors"])


def test_duplicate_component_fails_closed(tmp_path: Path):
    verification = _verification_doc()
    item = _item(verification, "UNCONFIRMED-SCORER-IDENTITY")
    item["components"].append(copy.deepcopy(item["components"][0]))
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any("duplicate component" in error for error in result["errors"])


@pytest.mark.parametrize("claimed_status", ["PASS", "CLOSED"])
def test_deferred_component_claimed_pass_or_closed_is_rejected(
    tmp_path: Path, claimed_status: str
):
    verification = _verification_doc()
    deferred = _first_deferred(verification)
    deferred["status"] = claimed_status
    deferred["evidence_ref"] = "synthetic:illegal-pre-approval-claim"
    mapping = _mapping_doc(
        verification,
        verification_sha256=_sha(_json_bytes(verification)),
    )
    result = _verify_after_write(
        tmp_path, verification=verification, mapping=mapping
    )
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert result["hash_verified"] is True
    assert any(
        "deferred component" in error
        and ("must not claim" in error or "deferred status" in error)
        for error in result["errors"]
    )


def _verify_after_write(
    tmp_path: Path,
    *,
    verification: dict[str, Any],
    mapping: dict[str, Any] | None = None,
) -> dict[str, Any]:
    mapping_doc = mapping or _mapping_doc(
        verification, verification_sha256=_sha(_json_bytes(verification))
    )
    readiness, verification_path, mapping_path = _write_package(
        tmp_path,
        verification=verification,
        mapping=mapping_doc,
        recompute_mapping_sha=mapping is None,
    )
    return _verify(
        tmp_path,
        readiness_path=readiness,
        verification_path=verification_path,
        mapping_path=mapping_path,
    )


def test_deferred_pass_claim_only_in_mapping_is_rejected(tmp_path: Path):
    verification = _verification_doc()
    mapping = _mapping_doc(
        verification,
        verification_sha256=_sha(_json_bytes(verification)),
    )
    deferred = _first_deferred(mapping)
    deferred["status"] = "PASS"
    result = _verify_after_write(
        tmp_path, verification=verification, mapping=mapping
    )
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any("deferred component" in error for error in result["errors"])
    assert any("mapping." in error for error in result["errors"])


def test_post_approval_component_cannot_be_moved_into_pre_approval(tmp_path: Path):
    verification = _verification_doc()
    component = _component(verification, "REQUEST_GENERATION")
    component["phase"] = CONTRACT.STAGE_PRE_APPROVAL
    component["required_for_pre_approval"] = True
    component["status"] = CONTRACT.COMPONENT_PASS
    component["evidence_ref"] = "synthetic:illegal-post-approval-promotion"
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any(
        "REQUEST_GENERATION" in error
        and ("phase" in error or "required_for_pre_approval" in error)
        for error in result["errors"]
    )


def test_circular_stage_precondition_is_rejected(tmp_path: Path):
    verification = _verification_doc()
    verification["stage_dependencies"] = {
        CONTRACT.STAGE_PRE_APPROVAL: [],
        CONTRACT.STAGE_REQUEST_GENERATION: [CONTRACT.STAGE_POST_REQUEST_APPROVAL],
        CONTRACT.STAGE_POST_REQUEST_APPROVAL: [CONTRACT.STAGE_REQUEST_GENERATION],
        CONTRACT.STAGE_POST_EXECUTION: [CONTRACT.STAGE_POST_REQUEST_APPROVAL],
    }
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert result["stage_dependencies_valid"] is False
    assert any(
        "circular precondition" in error or "stage_dependencies" in error
        for error in result["errors"]
    )


def test_pre_approval_cannot_depend_on_post_request_approval(tmp_path: Path):
    verification = _verification_doc()
    verification["stage_dependencies"][CONTRACT.STAGE_PRE_APPROVAL] = [
        CONTRACT.STAGE_POST_REQUEST_APPROVAL
    ]
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any(
        "must not depend on later stages" in error or "stage_dependencies" in error
        for error in result["errors"]
    )


def test_invalid_verification_schema_is_rejected_with_separate_hash_flag(
    tmp_path: Path,
):
    verification = _verification_doc()
    verification["schema"] = "invalid-schema/9.9.9"
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is False
    assert result["status"] == CONTRACT.STATUS_INVALID
    assert any("schema mismatch" in error for error in result["errors"])


def test_invalid_contract_version_and_wave_are_rejected(tmp_path: Path):
    verification = _verification_doc()
    verification["contract"] = "invalid-contract"
    verification["schema_version"] = "9.9.9"
    verification["wave"] = 23
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any("contract mismatch" in error for error in result["errors"])
    assert any("schema_version" in error for error in result["errors"])
    assert any("wave must be 22" in error for error in result["errors"])


@pytest.mark.parametrize("document_kind", ["verification", "mapping"])
@pytest.mark.parametrize("invalid_wave", ["missing", "22", True, 23])
def test_wave_field_is_required_strict_integer_22(
    tmp_path: Path, document_kind: str, invalid_wave: Any
) -> None:
    verification = _verification_doc()
    mapping = _mapping_doc(
        verification,
        verification_sha256=_sha(_json_bytes(verification)),
    )
    target = verification if document_kind == "verification" else mapping
    if invalid_wave == "missing":
        del target["wave"]
    else:
        target["wave"] = invalid_wave

    result, _, _ = _write_and_verify(
        tmp_path,
        verification=verification,
        mapping=mapping,
    )

    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert f"{document_kind}.wave must be 22" in result["errors"]


def test_invalid_mapping_schema_is_rejected(tmp_path: Path):
    verification = _verification_doc()
    mapping = _mapping_doc(
        verification,
        verification_sha256=_sha(_json_bytes(verification)),
    )
    mapping["schema"] = "invalid-mapping-schema"
    mapping["verification_sha256"] = _sha(_json_bytes(verification))
    result = _verify_after_write(
        tmp_path, verification=verification, mapping=mapping
    )
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any("mapping.schema mismatch" in error for error in result["errors"])


def test_wrong_expected_scope_and_origin_are_rejected(tmp_path: Path):
    verification = _verification_doc()
    verification["evidence_scope"] = CONTRACT.REAL_EVIDENCE_SCOPE
    verification["verification_origin"] = CONTRACT.EVIDENCE_ORIGIN_BY_SCOPE[
        CONTRACT.REAL_EVIDENCE_SCOPE
    ]
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any("does not match expected_scope" in error or "scope" in error for error in result["errors"])


def test_invalid_expected_scope_and_binding_are_rejected(tmp_path: Path):
    result, _, _ = _write_and_verify(
        tmp_path,
        expected_scope="NOT_A_SCOPE",
        expected_binding={"target_id": "1gpk", "candidate_ids": [], "input_identity": {}},
    )
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert result["binding_verified"] is False
    assert any("expected_binding" in error for error in result["errors"])


def test_wrong_target_binding_is_rejected(tmp_path: Path):
    verification = _verification_doc()
    verification["target_binding"]["candidate_ids"] = ["1gpk_159"]
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["binding_verified"] is False
    assert result["semantic_verified"] is False
    assert any("target_binding" in error for error in result["errors"])


def test_mapping_verification_hash_mismatch_is_hash_only(tmp_path: Path):
    readiness, verification_path, mapping_path = _write_package(tmp_path)
    # Keep semantics valid while changing the bytes hashed by the mapping.
    verification_path.write_bytes(verification_path.read_bytes() + b"\n")
    result = _verify(
        tmp_path,
        readiness_path=readiness,
        verification_path=verification_path,
        mapping_path=mapping_path,
    )
    assert result["met"] is False
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is True
    assert result["binding_verified"] is True
    assert any("verification_sha256 mismatch" in error for error in result["errors"])


def test_semantic_tamper_with_matching_hash_is_semantic_only(tmp_path: Path):
    verification = _verification_doc()
    component = _component(verification, "RUNTIME_IDENTITY_PIN_REVIEW")
    component["evidence_ref"] = ""
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is False
    assert any("evidence_ref" in error for error in result["errors"])


def test_required_component_non_pass_is_rejected(tmp_path: Path):
    verification = _verification_doc()
    component = _component(verification, "RUNTIME_IDENTITY_PIN_REVIEW")
    component["status"] = CONTRACT.COMPONENT_FAIL
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert "RUNTIME_IDENTITY_PIN_REVIEW" in result[
        "failed_required_pre_approval_component_ids"
    ]
    assert any("not PASS" in error for error in result["errors"])


def test_required_component_cannot_be_deferred_as_pre_approval(tmp_path: Path):
    verification = _verification_doc()
    component = _component(verification, "SCORER_BACKEND_RECEIPT_REVIEW")
    component["status"] = "DEFERRED_TO_APPROVAL"
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any(
        "pre-approval component" in error and "deferred" in error
        for error in result["errors"]
    )


def test_deferred_status_cannot_be_used_in_wrong_phase(tmp_path: Path):
    verification = _verification_doc()
    component = _component(verification, "REQUEST_GENERATION")
    component["status"] = "DEFERRED_TO_APPROVAL"
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any("deferred status must be" in error for error in result["errors"])


def test_wrong_phase_and_required_flag_for_deferred_component_are_rejected(
    tmp_path: Path,
):
    verification = _verification_doc()
    component = _component(verification, "APPROVAL_STORE_BINDING")
    component["phase"] = CONTRACT.STAGE_PRE_APPROVAL
    component["required_for_pre_approval"] = True
    result, _, _ = _write_and_verify(tmp_path, verification=verification)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any("phase must be" in error for error in result["errors"])


def test_invalid_json_verification_fails_closed(tmp_path: Path):
    readiness, verification_path, mapping_path = _write_package(tmp_path)
    verification_path.write_bytes(b"{not-json")
    result = _verify(
        tmp_path,
        readiness_path=readiness,
        verification_path=verification_path,
        mapping_path=mapping_path,
    )
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_INVALID
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False
    assert any("invalid JSON" in error for error in result["errors"])


def test_invalid_json_mapping_fails_closed(tmp_path: Path):
    readiness, verification_path, mapping_path = _write_package(tmp_path)
    mapping_path.write_bytes(b"{not-json")
    result = _verify(
        tmp_path,
        readiness_path=readiness,
        verification_path=verification_path,
        mapping_path=mapping_path,
    )
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_INVALID
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False
    assert any("invalid JSON" in error for error in result["errors"])


def test_historical_repo_file_is_not_modified_by_verification(tmp_path: Path):
    before = _sha(READINESS.read_bytes())
    result, _, _ = _write_and_verify(tmp_path)
    assert result["met"] is True
    assert _sha(READINESS.read_bytes()) == before == CONTRACT.HISTORICAL_READINESS_SHA256
    assert result["historical_readiness"]["sha256"] == before


def test_now_utc_and_no_execution_statement_are_validated(tmp_path: Path):
    result, _, _ = _write_and_verify(tmp_path, now_utc="not-a-timestamp")
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any("now_utc" in error for error in result["errors"])
    verification = _verification_doc()
    verification["no_execution_statement"] = ""
    result, _, _ = _write_and_verify(tmp_path / "empty", verification=verification)
    assert result["met"] is False
    assert any("no_execution_statement" in error for error in result["errors"])


def test_missing_only_one_of_two_followup_files_is_missing(tmp_path: Path):
    readiness, verification_path, mapping_path = _write_package(tmp_path)
    mapping_path.unlink()
    result = _verify(
        tmp_path,
        readiness_path=readiness,
        verification_path=verification_path,
        mapping_path=mapping_path,
    )
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_MISSING_EVIDENCE
    assert "mapping" in result["missing_followup_files"]


def test_historical_deferred_items_are_never_silently_closed(tmp_path: Path):
    result, _, _ = _write_and_verify(tmp_path)
    assert result["met"] is True
    assert result["historical_closure_status"] == (
        "INCOMPLETE_HISTORICAL_ITEMS_PRESERVED"
    )
    for item in result["historical_items"]:
        assert item["historical_status"] != "PASS"
        assert item["historical_item_closure_status"] == (
            CONTRACT.HISTORICAL_ITEM_NOT_CLOSED
        )
        assert any(
            component["required_for_pre_approval"] is False
            for component in item["components"]
        ) or item["item_id"] == "BLOCKER-03"
    assert result["deferred_component_ids"] == list(
        CONTRACT.DEFERRED_COMPONENT_IDS
    )


def test_followup_empty_historical_lists_are_not_required(tmp_path: Path):
    verification = _verification_doc()
    verification["unconfirmed_items"] = []
    verification["blocking_items"] = []
    mapping = _mapping_doc(
        verification,
        verification_sha256=_sha(_json_bytes(verification)),
    )
    mapping["unconfirmed_items"] = []
    mapping["blocking_items"] = []
    result = _verify_after_write(
        tmp_path, verification=verification, mapping=mapping
    )
    assert result["met"] is True
    assert result["errors"] == []
    assert len(result["historical_items"]) == 9


def test_missing_item_in_mapping_fails_closed(tmp_path: Path):
    verification = _verification_doc()
    mapping = _mapping_doc(
        verification,
        verification_sha256=_sha(_json_bytes(verification)),
    )
    removed = mapping["items"].pop(1)["item_id"]
    result = _write_and_verify(
        tmp_path, verification=verification, mapping=mapping
    )[0]
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert removed in result["mapping_missing_item_ids"]
    assert any("mapping" in error and "missing" in error for error in result["errors"])
