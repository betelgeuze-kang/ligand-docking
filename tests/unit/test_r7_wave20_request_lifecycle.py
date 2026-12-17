"""Wave 20 request-lifecycle tests (synthetic fixtures, no execution)."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from tools.r7 import sf1c_wave20_g6_evidence_contract as G6
from tools.r7 import sf1c_wave20_request_lifecycle as lifecycle
from tools.r7 import sf1c_wave20_runtime_closure_contract as runtime

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
NOT_BEFORE = "2026-12-16T00:00:00Z"
EXPIRES_AT = "2026-12-17T00:00:00Z"


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _copy_file(root: Path, rel_path: str) -> Path:
    source = ROOT / rel_path
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _params() -> dict[str, Any]:
    candidates = list(lifecycle.WAVE14_CANDIDATE_IDS)
    return {
        "schema": lifecycle.REQUEST_PARAMETERS_SCHEMA,
        "evidence_scope": lifecycle.SYNTHETIC_EVIDENCE_SCOPE,
        "target_id": lifecycle.WAVE14_TARGET_ID,
        "candidate_ids": candidates,
        "planned_command": ["synthetic-static-contract-only"],
        "ledger_root": "r7-evidence/r7-sf1c-wave20-request-lifecycle/synthetic-ledger",
        "approval_binding_store_identity": {
            "store_kind": "production",
            "store_id": "SYNTHETIC_W20_STORE_ONLY",
        },
        "budget": {
            "max_scorer_calls": 4,
            "planned_calls": 4,
            "cumulative_before": 104,
            "cumulative_after_if_approved": 108,
            "single_use": True,
        },
        "approval_scope": {
            "target_id": lifecycle.WAVE14_TARGET_ID,
            "candidate_ids": candidates,
            "max_scorer_calls": 4,
            "single_use": True,
        },
    }


def _runtime_item_fields(
    item_id: str, kind: str, evidence_scope: str, binding: dict[str, Any]
) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "item_kind": kind,
        "approval_status": "APPROVED",
        "approval_id": f"SYNTHETIC-W20-RUNTIME-{item_id}",
        "evidence_scope": evidence_scope,
        "evidence_origin": "SYNTHETIC_TEST_FIXTURE",
        "target_binding": binding,
        "validity": {
            "not_before": NOT_BEFORE,
            "expires_at": EXPIRES_AT,
            "revoked": False,
        },
        "verification_method": "synthetic-static-contract-fixture",
    }


def _make_fixture(tmp_path: Path) -> dict[str, Any]:
    root = (tmp_path / "wave20-fixture").resolve()
    if root.is_relative_to(ROOT.resolve()):
        raise AssertionError("fixture must be outside the real repository")

    shutil.copytree(ROOT / lifecycle.WAVE14_PACKAGE_REL, root / lifecycle.WAVE14_PACKAGE_REL)
    for rel_path in (
        lifecycle.WAVE16_REVALIDATION_REL,
        lifecycle.REVIEW_INTAKE_REL,
        lifecycle.DATA_CONTRACT_REL,
        lifecycle.CLOSURE_CRITERIA_REL,
        lifecycle.RUNTIME_READINESS_REL,
    ):
        _copy_file(root, rel_path)

    intake = json.loads((ROOT / lifecycle.REVIEW_INTAKE_REL).read_text(encoding="utf-8"))
    for entry in intake["supporting_evidence"]:
        _copy_file(root, entry["path"])

    paths = lifecycle.default_paths(root)
    data_contract = json.loads(paths.data_contract.read_text(encoding="utf-8"))
    closure_criteria = json.loads(paths.closure_criteria.read_text(encoding="utf-8"))
    binding = lifecycle._expected_binding(
        paths,
        data_contract={"sha256": lifecycle._sha256_file(paths.data_contract)},
        closure_criteria={"sha256": lifecycle._sha256_file(paths.closure_criteria)},
    )

    # Synthetic external-evidence manifest for all nine open findings.
    external = G6._build_synthetic_fixture(
        root,
        data_contract=data_contract,
        closure_criteria=closure_criteria,
        expected_binding=binding,
        now=NOW,
    )
    paths.external_evidence.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(external["manifest_path"], paths.external_evidence)
    # PRODUCT-INTEGRATION-001 closure requires an authorized execution run and
    # persisted ProductBridgeResult; it is post-execution evidence, not a
    # pre-approval G6 input. Keep only the 8 pre-approval findings.
    manifest = json.loads(paths.external_evidence.read_text(encoding="utf-8"))
    manifest["items"] = [
        item
        for item in manifest["items"]
        if item["finding_id"] not in lifecycle.POST_EXECUTION_DEFERRED_FINDING_IDS
    ]
    _write_json(paths.external_evidence, manifest)
    for finding_id in lifecycle.POST_EXECUTION_DEFERRED_FINDING_IDS:
        deferred_dir = root / "evidence" / finding_id
        if deferred_dir.exists():
            shutil.rmtree(deferred_dir)

    # Synthetic follow-up runtime closure: receipts, verification, mapping.
    historical_sha = _sha_bytes(paths.runtime_readiness.read_bytes())
    receipt_rel: dict[str, str] = {}
    receipts: dict[str, dict[str, Any]] = {}
    ver_items: list[dict[str, Any]] = []
    map_items: list[dict[str, Any]] = []
    for item_id, kind in runtime.HISTORICAL_ITEM_SPECS:
        rel = f"r7-evidence/r7-sf1c-wave20-runtime-closure/receipts/{item_id.lower()}.json"
        receipt_rel[item_id] = rel
        receipt = {
            "schema": runtime.RECEIPT_SCHEMA,
            "schema_version": "1.0.0",
            **_runtime_item_fields(item_id, kind, runtime.SYNTHETIC_EVIDENCE_SCOPE, binding),
            "verification_result": "PASS",
        }
        receipts[item_id] = receipt
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        data = (json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n").encode()
        path.write_bytes(data)
        digest = _sha_bytes(data)
        ver_items.append(
            {
                "verification_contract": runtime.VERIFICATION_RECORD_CONTRACT,
                **_runtime_item_fields(item_id, kind, runtime.SYNTHETIC_EVIDENCE_SCOPE, binding),
                "verification_result": "PASS",
                "evidence_path": rel,
                "evidence_sha256": digest,
            }
        )
        map_items.append(
            {
                "item_id": item_id,
                "item_kind": kind,
                "closure_status": "CLOSED",
                "verification_result": "PASS",
                "closure_basis": "synthetic contract fixture",
                "verification_evidence_sha256": digest,
            }
        )
    verification = {
        "schema": runtime.VERIFICATION_SCHEMA,
        "schema_version": "1.0.0",
        "wave": 20,
        "evidence_scope": runtime.SYNTHETIC_EVIDENCE_SCOPE,
        "generated_by": "tests/unit/test_r7_wave20_request_lifecycle.py",
        "no_execution_statement": "Synthetic static fixture only; no execution.",
        "evaluator_cumulative_calls": 104,
        "historical_readiness_sha256": historical_sha,
        "contract": runtime.VERIFICATION_RECORD_CONTRACT,
        "items": ver_items,
    }
    ver_data = (json.dumps(verification, ensure_ascii=False, indent=2) + "\n").encode()
    paths.runtime_verification.parent.mkdir(parents=True, exist_ok=True)
    paths.runtime_verification.write_bytes(ver_data)
    mapping = {
        "schema": runtime.CLOSURE_MAPPING_SCHEMA,
        "schema_version": "1.0.0",
        "wave": 20,
        "evidence_scope": runtime.SYNTHETIC_EVIDENCE_SCOPE,
        "historical_readiness_sha256": historical_sha,
        "verification_sha256": _sha_bytes(ver_data),
        "contract": "1.0.0",
        "items": map_items,
    }
    paths.runtime_closure_mapping.parent.mkdir(parents=True, exist_ok=True)
    paths.runtime_closure_mapping.write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    _write_json(paths.request_parameters, _params())
    return {
        "root": root,
        "paths": paths,
        "binding": binding,
        "external": external,
        "data_contract": data_contract,
        "closure_criteria": closure_criteria,
    }


def test_real_repository_stays_draft_blocked() -> None:
    report = lifecycle.build_lifecycle_report(evidence_root=ROOT, synthetic_fixture=False, now_utc=NOW)
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["g6_validation"]["met"] is False
    assert report["all_generation_conditions_met"] is False
    assert report["request_package_exists"] is False
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    assert report["g6_validation"]["external_evidence_status"] == "MISSING_REAL_EXTERNAL_EVIDENCE"
    assert report["g6_validation"]["runtime_closure_status"] == "MISSING_RUNTIME_CLOSURE_EVIDENCE"
    assert report["unmet_generation_condition_ids"] == ["G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"]


def test_synthetic_g6_generates_ready_for_approval_without_authorizing_execution(
    tmp_path: Path,
) -> None:
    fixture = _make_fixture(tmp_path)
    root = fixture["root"]
    paths = fixture["paths"]

    before = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True, now_utc=NOW)
    assert before["g6_validation"]["met"] is True
    assert before["all_generation_conditions_met"] is True
    assert before["current_state"] == "DRAFT_BLOCKED"
    assert before["request_package_exists"] is False
    assert before["approval_phase"]["approval_issued"] is False
    assert before["approval_phase"]["execution_authorized"] is False
    assert before["g6_validation"]["external_evidence_status"] == "EXTERNAL_EVIDENCE_VALID"
    assert before["g6_validation"]["runtime_closure_status"] == "RUNTIME_CLOSURE_VERIFIED"

    wave14_draft = root / lifecycle.WAVE14_PACKAGE_REL / "request-draft.json"
    before_wave14_sha = _sha_bytes(wave14_draft.read_bytes())

    package = lifecycle.generate_request_package(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert package["ok"] is True
    assert package["request_package_status"] == "READY_FOR_APPROVAL"
    assert package["synthetic_only"] is True
    assert package["execution_authorized"] is False
    assert package["approval_issued"] is False
    assert package["independence_verified"] is True
    assert paths.request_out_dir.is_dir()
    assert not (paths.request_out_dir / "execution-authorization.json").exists()
    request_package = json.loads(
        (paths.request_out_dir / "request-package.json").read_text(encoding="utf-8")
    )
    assert request_package["schema"] != lifecycle.WAVE14_SCHEMA
    assert request_package["single_use"] is True
    assert request_package["execution_authorized"] is False
    assert request_package["approval_issued"] is False

    after = lifecycle.build_lifecycle_report(
        evidence_root=root,
        synthetic_fixture=True,
        request_package_dir=paths.request_out_dir,
        now_utc=NOW,
    )
    assert after["request_package_exists"] is True
    assert after["current_state"] == "READY_FOR_APPROVAL"
    assert after["approval_phase"]["approval_issued"] is False
    assert after["approval_phase"]["execution_authorized"] is False
    assert request_package["inputs"]["wave20_external_evidence"]["sha256"] == lifecycle._sha256_file(
        paths.external_evidence
    )
    assert request_package["inputs"]["wave19_runtime_verification"]["sha256"] == lifecycle._sha256_file(
        paths.runtime_verification
    )
    assert after["g6_validation"]["met"] is True
    assert _sha_bytes(wave14_draft.read_bytes()) == before_wave14_sha
    assert not (root / "r7-evidence/r7-sf1c-wave19-request").exists()


def test_external_evidence_semantic_scope_mismatch_blocks_g6(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    manifest_path = fixture["paths"].external_evidence
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["items"][0]["approval_scopes"] = ["NOT_THE_REQUIRED_SCOPE"]
    _write_json(manifest_path, manifest)

    report = lifecycle.build_lifecycle_report(
        evidence_root=fixture["root"], synthetic_fixture=True, now_utc=NOW
    )
    assert report["g6_validation"]["met"] is False
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["all_generation_conditions_met"] is False
    assert report["g6_validation"]["external_evidence_status"] != "EXTERNAL_EVIDENCE_VALID"
    with pytest.raises(lifecycle.RequestGenerationBlocked):
        lifecycle.generate_request_package(
            evidence_root=fixture["root"], synthetic_fixture=True, now_utc=NOW
        )


def test_external_evidence_record_content_tamper_detected_even_when_hashes_match(
    tmp_path: Path,
) -> None:
    fixture = _make_fixture(tmp_path)
    manifest_path = fixture["paths"].external_evidence
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    first = manifest["items"][0]["evidence"][0]
    record_path = fixture["root"] / first["path"]
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["verification_phase"] = "POST_EXECUTION"
    _write_json(record_path, record)
    first["sha256"] = lifecycle._sha256_file(record_path)
    _write_json(manifest_path, manifest)

    report = lifecycle.build_lifecycle_report(
        evidence_root=fixture["root"], synthetic_fixture=True, now_utc=NOW
    )
    assert report["g6_validation"]["met"] is False
    assert report["g6_validation"]["external_evidence_status"] != "EXTERNAL_EVIDENCE_VALID"


def test_synthetic_evidence_never_satisfies_real_g6_scope(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    report = lifecycle.build_lifecycle_report(
        evidence_root=fixture["root"], synthetic_fixture=False, now_utc=NOW
    )
    assert report["g6_validation"]["met"] is False
    assert report["g6_validation"]["external_evidence_status"] != "EXTERNAL_EVIDENCE_VALID"
    assert report["current_state"] == "DRAFT_BLOCKED"


def test_runtime_followup_tamper_blocks_g6_while_historical_readiness_is_unchanged(
    tmp_path: Path,
) -> None:
    fixture = _make_fixture(tmp_path)
    readiness_sha = lifecycle._sha256_file(fixture["paths"].runtime_readiness)
    verification_path = fixture["paths"].runtime_verification
    verification = json.loads(verification_path.read_text(encoding="utf-8"))
    verification["items"][0]["verification_result"] = "FAIL"
    _write_json(verification_path, verification)

    report = lifecycle.build_lifecycle_report(
        evidence_root=fixture["root"], synthetic_fixture=True, now_utc=NOW
    )
    assert report["g6_validation"]["met"] is False
    assert report["g6_validation"]["runtime_closure_status"] != "RUNTIME_CLOSURE_VERIFIED"
    assert lifecycle._sha256_file(fixture["paths"].runtime_readiness) == readiness_sha
    assert report["runtime_closure_evidence"]["historical_readiness_sha256"] == readiness_sha


def test_missing_request_parameters_blocks_generation(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    fixture["paths"].request_parameters.unlink()
    with pytest.raises(lifecycle.RequestGenerationBlocked) as excinfo:
        lifecycle.generate_request_package(
            evidence_root=fixture["root"], synthetic_fixture=True, now_utc=NOW
        )
    assert "REQUEST_PARAMETERS_MISSING" in excinfo.value.blocked_by


def test_generation_refuses_to_overwrite_existing_request(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    lifecycle.generate_request_package(
        evidence_root=fixture["root"], synthetic_fixture=True, now_utc=NOW
    )
    with pytest.raises(lifecycle.RequestGenerationBlocked) as excinfo:
        lifecycle.generate_request_package(
            evidence_root=fixture["root"], synthetic_fixture=True, now_utc=NOW
        )
    assert "OUTPUT_NOT_EMPTY" in excinfo.value.blocked_by


def test_review_intake_rejects_string_boolean(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    intake_path = fixture["root"] / lifecycle.REVIEW_INTAKE_REL
    intake = json.loads(intake_path.read_text(encoding="utf-8"))
    intake["execution_authorized"] = "false"
    _write_json(intake_path, intake)
    with pytest.raises(lifecycle.LifecycleInputError):
        lifecycle.build_lifecycle_report(
            evidence_root=fixture["root"], synthetic_fixture=True, now_utc=NOW
        )


def test_generated_package_binds_all_required_evidence_and_phase_boundaries(
    tmp_path: Path,
) -> None:
    fixture = _make_fixture(tmp_path)
    package = lifecycle.generate_request_package(
        evidence_root=fixture["root"], synthetic_fixture=True, now_utc=NOW
    )
    root = fixture["root"]
    for rel_path in (
        lifecycle.WAVE14_MANIFEST_REL,
        lifecycle.WAVE16_REVALIDATION_REL,
        lifecycle.REVIEW_INTAKE_REL,
        lifecycle.DATA_CONTRACT_REL,
        lifecycle.CLOSURE_CRITERIA_REL,
        lifecycle.RUNTIME_READINESS_REL,
        lifecycle.RUNTIME_VERIFICATION_REL,
        lifecycle.RUNTIME_CLOSURE_MAPPING_REL,
        lifecycle.EXTERNAL_EVIDENCE_REL,
        lifecycle.REQUEST_PARAMETERS_REL,
    ):
        assert (root / rel_path).is_file()
    paths = fixture["paths"]
    request_package = json.loads(
        (paths.request_out_dir / "request-package.json").read_text(encoding="utf-8")
    )
    assert request_package["phase_boundaries"]["circular_dependency_introduced"] is False
    after = lifecycle.build_lifecycle_report(
        evidence_root=root,
        synthetic_fixture=True,
        request_package_dir=paths.request_out_dir,
        now_utc=NOW,
    )
    assert after["g6_validation"]["met"] is True
    assert after["approval_phase"]["approval_issued"] is False
    assert after["approval_phase"]["execution_authorized"] is False
    deferred = request_package["phase_boundaries"]["post_execution_deferred_evidence"]
    assert any(item["finding_id"] == "PRODUCT-INTEGRATION-001" for item in deferred)
    for item in request_package["phase_boundaries"]["post_execution_deferred_evidence"]:
        assert item["used_as_pre_approval_gate"] is False


def test_product_integration_evidence_is_deferred_from_pre_approval_g6(
    tmp_path: Path,
) -> None:
    fixture = _make_fixture(tmp_path)
    root = fixture["root"]
    paths = fixture["paths"]
    report = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report["g6_validation"]["met"] is True
    deps = {item["finding_id"]: item for item in report["external_dependencies"]}
    assert deps["PRODUCT-INTEGRATION-001"]["evidence_requirement_phase"] == "POST_EXECUTION_DEFERRED"
    assert deps["PRODUCT-INTEGRATION-001"]["required_external_evidence_present"] is False
    other = [item for fid, item in deps.items() if fid != "PRODUCT-INTEGRATION-001"]
    assert len(other) == 8
    assert all(item["evidence_requirement_phase"] == "PRE_APPROVAL" for item in other)
    assert all(item["required_external_evidence_present"] is True for item in other)
    external = report["external_evidence_manifest"]
    assert external["met"] is True
    assert len(external["required_finding_ids"]) == 8
    assert external["deferred_finding_ids"] == ["PRODUCT-INTEGRATION-001"]
    assert external["deferred_items"]
    lifecycle.generate_request_package(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    package = json.loads((paths.request_out_dir / "request-package.json").read_text(encoding="utf-8"))
    boundary = [
        item for item in package["phase_boundaries"]["post_execution_deferred_evidence"]
        if item["finding_id"] == "PRODUCT-INTEGRATION-001"
    ]
    assert boundary and boundary[0]["used_as_pre_approval_gate"] is False


def test_product_integration_evidence_in_pre_approval_manifest_is_rejected(
    tmp_path: Path,
) -> None:
    fixture = _make_fixture(tmp_path)
    root = fixture["root"]
    paths = fixture["paths"]
    # Rebuild a manifest that includes all nine findings; the deferred
    # post-execution finding must not be accepted as pre-approval G6 evidence.
    external = G6._build_synthetic_fixture(
        root,
        data_contract=fixture["data_contract"],
        closure_criteria=fixture["closure_criteria"],
        expected_binding=fixture["binding"],
        now=NOW,
    )
    shutil.copy2(external["manifest_path"], paths.external_evidence)
    manifest = json.loads(paths.external_evidence.read_text(encoding="utf-8"))
    assert any(item["finding_id"] == "PRODUCT-INTEGRATION-001" for item in manifest["items"])
    report = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report["g6_validation"]["met"] is False
    assert report["g6_validation"]["external_evidence_status"] != "EXTERNAL_EVIDENCE_VALID"
    assert report["current_state"] == "DRAFT_BLOCKED"
    with pytest.raises(lifecycle.RequestGenerationBlocked):
        lifecycle.generate_request_package(
            evidence_root=root, synthetic_fixture=True, now_utc=NOW
        )


def test_generation_refuses_historical_subbranch_output(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root = fixture["root"]
    target = root / "r7-evidence/r7-wave19-agent-a-closure-criteria/zz-new-output"
    with pytest.raises(lifecycle.RequestGenerationBlocked) as excinfo:
        lifecycle.generate_request_package(
            evidence_root=root, synthetic_fixture=True, out_dir=target, now_utc=NOW
        )
    assert "HISTORICAL_EVIDENCE_ISOLATION" in excinfo.value.blocked_by
    assert not target.exists()
