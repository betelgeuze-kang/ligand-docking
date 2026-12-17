"""Wave 22 request-lifecycle tests (synthetic fixtures, no execution)."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from tools.r7 import sf1c_wave21_evidence_stage_contract as A
from tools.r7 import sf1c_wave22_request_lifecycle as lifecycle
from tools.r7 import sf1c_wave22_runtime_stage_contract as runtime
from tools.r7.sf1c_request_lifecycle import (
    TRANSITION_REQUIREMENTS,
    LifecycleTransitionError,
    validate_generator_output_status,
    validate_transition,
)

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _copy_file(root: Path, rel_path: str) -> Path:
    source = ROOT / rel_path
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
        + b"\n"
    )


def _params() -> dict[str, Any]:
    candidates = list(lifecycle.WAVE14_CANDIDATE_IDS)
    return {
        "schema": lifecycle.REQUEST_PARAMETERS_SCHEMA,
        "evidence_scope": lifecycle.SYNTHETIC_EVIDENCE_SCOPE,
        "target_id": lifecycle.WAVE14_TARGET_ID,
        "candidate_ids": candidates,
        "planned_command": ["synthetic-wave22-no-execution"],
        "ledger_root": "r7-evidence/r7-sf1c-wave22-request-lifecycle/synthetic-ledger",
        "approval_binding_store_identity": {
            "store_kind": "production",
            "store_id": "SYNTHETIC_WAVE22_STORE_ONLY",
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


def _runtime_items(binding: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item_id in runtime.HISTORICAL_ITEM_IDS:
        components = []
        for spec in runtime.STAGE_COMPONENT_SPECS:
            if spec["item_id"] != item_id:
                continue
            required = spec["required_for_pre_approval"]
            components.append(
                {
                    "component_id": spec["component_id"],
                    "phase": spec["phase"],
                    "required_for_pre_approval": required,
                    "status": (
                        runtime.COMPONENT_PASS
                        if required
                        else runtime.DEFERRED_STATUS_BY_STAGE[spec["phase"]]
                    ),
                    "evidence_ref": (
                        f"synthetic:pre-approval:{spec['component_id']}"
                        if required
                        else None
                    ),
                }
            )
        items.append(
            {
                "item_id": item_id,
                "item_kind": runtime.HISTORICAL_ITEM_KINDS[item_id],
                "historical_status": runtime.HISTORICAL_ITEM_STATUSES[item_id],
                "components": components,
            }
        )
    return items


def _write_runtime_package(
    root: Path, paths: Any, binding: dict[str, Any]
) -> None:
    items = _runtime_items(binding)
    statement = (
        "Synthetic Wave 22 contract fixture only; no scorer, native, worker, "
        "bridge, molecular or evaluator call was made."
    )
    verification = {
        "schema": runtime.VERIFICATION_SCHEMA,
        "schema_version": runtime.CONTRACT_VERSION,
        "contract": runtime.VERIFICATION_CONTRACT,
        "wave": 22,
        "evidence_scope": runtime.SYNTHETIC_EVIDENCE_SCOPE,
        "verification_origin": runtime.EVIDENCE_ORIGIN_BY_SCOPE[
            runtime.SYNTHETIC_EVIDENCE_SCOPE
        ],
        "generated_by": "tests/unit/test_r7_wave22_request_lifecycle.py",
        "no_execution_statement": statement,
        "evaluator_cumulative_calls": lifecycle.CUMULATIVE_EVALUATOR_CALLS,
        "historical_readiness_sha256": runtime.HISTORICAL_READINESS_SHA256,
        "target_binding": binding,
        "stage_dependencies": runtime._expected_stage_dependencies_json(),
        "items": items,
    }
    verification_bytes = _json_bytes(verification)
    paths.runtime_verification.parent.mkdir(parents=True, exist_ok=True)
    paths.runtime_verification.write_bytes(verification_bytes)
    mapping = {
        "schema": runtime.MAPPING_SCHEMA,
        "schema_version": runtime.CONTRACT_VERSION,
        "contract": runtime.MAPPING_CONTRACT,
        "wave": 22,
        "evidence_scope": runtime.SYNTHETIC_EVIDENCE_SCOPE,
        "verification_origin": runtime.EVIDENCE_ORIGIN_BY_SCOPE[
            runtime.SYNTHETIC_EVIDENCE_SCOPE
        ],
        "generated_by": "tests/unit/test_r7_wave22_request_lifecycle.py",
        "no_execution_statement": statement,
        "evaluator_cumulative_calls": lifecycle.CUMULATIVE_EVALUATOR_CALLS,
        "historical_readiness_sha256": runtime.HISTORICAL_READINESS_SHA256,
        "verification_sha256": _sha_bytes(verification_bytes),
        "target_binding": binding,
        "stage_dependencies": runtime._expected_stage_dependencies_json(),
        "items": copy.deepcopy(items),
    }
    paths.runtime_closure_mapping.parent.mkdir(parents=True, exist_ok=True)
    paths.runtime_closure_mapping.write_bytes(_json_bytes(mapping))


def _make_fixture(tmp_path: Path) -> dict[str, Any]:
    root = (tmp_path / "wave22-fixture").resolve()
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

    intake = _read_json(root / lifecycle.REVIEW_INTAKE_REL)
    for entry in intake["supporting_evidence"]:
        _copy_file(root, entry["path"])

    paths = lifecycle.default_paths(root)
    data_contract = _read_json(paths.data_contract)
    closure_criteria = _read_json(paths.closure_criteria)
    binding = lifecycle._expected_binding(
        paths,
        data_contract={"sha256": lifecycle._sha256_file(paths.data_contract)},
        closure_criteria={"sha256": lifecycle._sha256_file(paths.closure_criteria)},
    )

    # Synthetic pre-approval external evidence: 7 findings / 12 records only.
    external = A.build_synthetic_fixture(
        root,
        data_contract=data_contract,
        closure_criteria=closure_criteria,
        expected_binding=binding,
        now_utc=NOW,
    )
    paths.external_evidence.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(external["manifest_path"], paths.external_evidence)

    _write_runtime_package(root, paths, binding)
    _write_json(paths.request_parameters, _params())

    return {
        "root": root,
        "paths": paths,
        "binding": binding,
        "external": external,
        "data_contract": data_contract,
        "closure_criteria": closure_criteria,
    }


def test_real_repository_stays_draft_blocked_without_cycle() -> None:
    report = lifecycle.build_lifecycle_report(
        evidence_root=ROOT, synthetic_fixture=False, now_utc=NOW
    )
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["request_package_exists"] is False
    assert report["all_generation_conditions_met"] is False
    assert report["unmet_generation_condition_ids"] == [
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"
    ]
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    assert report["request_generator"]["approval_granting"] is False
    assert report["request_generator"]["status"] == (
        "IMPLEMENTED_BLOCKED_BY_GENERATION_CONDITIONS"
    )
    g6 = report["g6_validation"]
    assert g6["met"] is False
    assert g6["external_evidence_status"] == "MISSING_REAL_EXTERNAL_EVIDENCE"
    assert g6["runtime_closure_status"] == "MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE"
    phase = report["g6_validation"]["phase_boundaries"]
    assert len(phase["historical_runtime_item_ids"]) == 9
    assert len(phase["deferred_runtime_component_ids"]) == 10
    assert phase["required_external_finding_ids"] == list(A.PRE_APPROVAL_FINDING_IDS)
    assert phase["required_external_evidence_count"] == 12
    assert [item["finding_id"] for item in phase["deferred_findings"]] == [
        "WORKER-REQUEST-001",
        "PRODUCT-INTEGRATION-001",
    ]
    assert phase["circular_dependency_introduced"] is False
    assert phase["historical_items_preserved"] is True
    assert phase["historical_deferred_never_pass"] is True
    assert phase["pre_approval_evidence_grants_execution_approval"] is False
    assert phase["pre_approval_evidence_consumes_evaluator_budget"] is False
    assert report["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert report["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert report["gates"]["wave21_final_review"] == (
        "ACCEPTED_WITH_REQUIRED_CORRECTION"
    )
    assert report["gates"]["wave22_request_lifecycle"] == "DRAFT_BLOCKED"
    assert not (ROOT / lifecycle.DEFAULT_REQUEST_OUT_REL).exists()


def test_synthetic_ready_for_approval_requires_no_sf1c_approval(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root, paths = fixture["root"], fixture["paths"]
    report = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report["all_generation_conditions_met"] is True
    assert report["unmet_generation_condition_ids"] == []
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["request_generator"]["status"] == "IMPLEMENTED_READY_TO_GENERATE"
    g6 = report["g6_validation"]
    assert g6["met"] is True
    assert g6["external_evidence_status"] == "EXTERNAL_EVIDENCE_VALID"
    assert g6["runtime_closure_status"] == "PRE_APPROVAL_RUNTIME_VERIFIED"
    assert g6["phase_boundaries"]["historical_items_preserved"] is True
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False

    request_dir = root / "r7-evidence/r7-sf1c-wave22-request"
    generated = lifecycle.generate_request_package(
        evidence_root=root,
        out_dir=request_dir,
        synthetic_fixture=True,
        now_utc=NOW,
    )
    assert generated["request_package_status"] == "READY_FOR_APPROVAL"
    assert generated["request_package_path"] == "r7-evidence/r7-sf1c-wave22-request/request-package.json"
    package = _read_json(request_dir / "request-package.json")
    assert package["status"] == "READY_FOR_APPROVAL"
    assert package["approval_issued"] is False
    assert package["execution_authorized"] is False
    assert package["single_use"] is True
    assert package["request_contract"]["approval_issued"] is False
    assert package["request_contract"]["execution_authorized"] is False
    assert not (request_dir / "approval-record.json").exists()

    after = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert after["current_state"] == "READY_FOR_APPROVAL"
    assert after["request_package_exists"] is True
    assert after["approval_phase"]["approval_issued"] is False
    assert after["approval_phase"]["execution_authorized"] is False
    assert after["approval_phase"]["evaluated"] is False
    assert after["gates"]["wave22_request_lifecycle"] == "READY_FOR_APPROVAL"

    validated = lifecycle._validate_request_package(
        request_dir, root, synthetic_fixture=True, now_utc=NOW
    )
    assert validated["manifest_sha256"]
    assert validated["request_package_sha256"]


def test_wave22_worker_request_materialization_is_request_generation_stage() -> None:
    spec = runtime.COMPONENT_SPEC_BY_ID["WORKER_REQUEST_MATERIALIZATION"]
    assert spec["phase"] == "REQUEST_GENERATION"
    assert spec["required_for_pre_approval"] is False
    assert "WORKER_REQUEST_MATERIALIZATION" not in runtime.REQUIRED_PRE_APPROVAL_COMPONENT_IDS
    assert "WORKER_REQUEST_MATERIALIZATION" in runtime.DEFERRED_COMPONENT_IDS
    assert len(runtime.HISTORICAL_ITEM_IDS) == 9
    assert len(runtime.STAGE_COMPONENT_SPECS) == 22
    assert len(runtime.REQUIRED_PRE_APPROVAL_COMPONENT_IDS) == 12
    assert len(runtime.DEFERRED_COMPONENT_IDS) == 10
    phase = lifecycle._phase_boundaries()
    assert phase["worker_request_materialization"] == {
        "component_id": "WORKER_REQUEST_MATERIALIZATION",
        "phase": "REQUEST_GENERATION",
        "required_for_pre_approval": False,
        "used_as_pre_approval_gate": False,
    }
    assert "WORKER_REQUEST_MATERIALIZATION" in phase["deferred_runtime_component_ids"]
    assert phase["required_before_request_generation"] == []
    assert phase["circular_dependency_introduced"] is False
    assert phase["historical_items_preserved"] is True
    assert phase["post_request_approval_evidence_cannot_satisfy_g6_before_approval"] is True


def test_explicit_approval_transition_requires_evidence_and_is_not_granted() -> None:
    required = TRANSITION_REQUIREMENTS[("READY_FOR_APPROVAL", "APPROVED")]
    assert required
    with pytest.raises(LifecycleTransitionError):
        validate_transition("READY_FOR_APPROVAL", "APPROVED", evidence={})
    assert not lifecycle._approval_section(True)["approval_issued"]
    assert not lifecycle._approval_section(True)["execution_authorized"]
    assert not lifecycle._approval_section(False)["approval_issued"]
    with pytest.raises(LifecycleTransitionError):
        validate_generator_output_status("APPROVED")
    with pytest.raises(LifecycleTransitionError):
        validate_generator_output_status("CONSUMED")


def test_deferred_worker_and_product_evidence_rejected_pre_approval(
    tmp_path: Path,
) -> None:
    fixture = _make_fixture(tmp_path)
    root, paths = fixture["root"], fixture["paths"]
    manifest = _read_json(paths.external_evidence)
    assert len(manifest["items"]) == 7
    assert {item["finding_id"] for item in manifest["items"]} == set(
        A.PRE_APPROVAL_FINDING_IDS
    )
    record_path = next(
        (root / "evidence").glob("CTX-SCHEMA-001/*.json")
    )
    record = _read_json(record_path)
    deferred = copy.deepcopy(record)
    deferred["finding_id"] = "WORKER-REQUEST-001"
    deferred["approval_id"] = "SYNTHETIC-TEST-APPROVAL-WORKER-REQUEST-001"
    deferred_path = root / "evidence/WORKER-REQUEST-001/CROSS_CONTRACT_OR_AUTHORITY_EVIDENCE.json"
    deferred_path.parent.mkdir(parents=True, exist_ok=True)
    deferred_path.write_bytes(_json_bytes(deferred))
    manifest["items"].append(
        {
            "finding_id": "WORKER-REQUEST-001",
            "approval_scopes": record["approval_scopes"],
            "evidence": [
                {
                    "evidence_class": deferred["evidence_class"],
                    "path": str(deferred_path.relative_to(root)),
                    "sha256": _sha_bytes(deferred_path.read_bytes()),
                }
            ],
        }
    )
    _write_json(paths.external_evidence, manifest)
    report = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report["g6_validation"]["external_evidence_status"] != "EXTERNAL_EVIDENCE_VALID"
    assert report["g6_validation"]["met"] is False
    assert report["all_generation_conditions_met"] is False
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False


def test_missing_or_tampered_runtime_blocks_g6_without_cycle(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root, paths = fixture["root"], fixture["paths"]
    before = paths.runtime_readiness.read_bytes()

    paths.runtime_verification.unlink()
    report = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report["all_generation_conditions_met"] is False
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["g6_validation"]["external_evidence_status"] == "EXTERNAL_EVIDENCE_VALID"
    assert report["g6_validation"]["status"] == "BLOCKED_RUNTIME_CLOSURE_NOT_VALID"
    assert report["g6_validation"]["met"] is False
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False

    tampered = _json_bytes(json.loads(before.decode("utf-8")) | {"tamper": True})
    paths.runtime_readiness.write_bytes(tampered)
    report2 = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report2["g6_validation"]["status"] == "BLOCKED_EXTERNAL_EVIDENCE_NOT_VALID"
    assert report2["g6_validation"]["met"] is False
    assert report2["g6_validation"]["runtime_closure_status"] != "PRE_APPROVAL_RUNTIME_VERIFIED"
    assert report2["all_generation_conditions_met"] is False


def test_missing_request_parameters_blocks_generation(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root, paths = fixture["root"], fixture["paths"]
    paths.request_parameters.unlink()
    report = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["request_generator"]["status"] == (
        "IMPLEMENTED_BLOCKED_BY_REQUEST_PARAMETERS"
    )
    assert "REQUEST_PARAMETERS_MISSING" in report["request_generator"]["blocked_by"]
    assert report["approval_phase"]["approval_issued"] is False
    with pytest.raises(lifecycle.RequestGenerationBlocked):
        lifecycle.generate_request_package(
            evidence_root=root,
            out_dir=root / "r7-evidence/r7-sf1c-wave22-request",
            synthetic_fixture=True,
            now_utc=NOW,
        )


def test_generation_rejects_historical_evidence_output_and_nonempty_output(
    tmp_path: Path,
) -> None:
    fixture = _make_fixture(tmp_path)
    root = fixture["root"]
    blocked = root / "r7-evidence/r7-wave21-main-integration/new-request"
    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc:
        lifecycle.generate_request_package(
            evidence_root=root, out_dir=blocked, synthetic_fixture=True, now_utc=NOW
        )
    assert "HISTORICAL_EVIDENCE_ISOLATION" in exc.value.blocked_by
    assert not blocked.exists()

    request_dir = root / "r7-evidence/r7-sf1c-wave22-request"
    request_dir.mkdir(parents=True)
    (request_dir / "unrelated.txt").write_text("occupied\n", encoding="utf-8")
    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc2:
        lifecycle.generate_request_package(
            evidence_root=root, out_dir=request_dir, synthetic_fixture=True, now_utc=NOW
        )
    assert "OUTPUT_NOT_EMPTY" in exc2.value.blocked_by


def test_generated_package_binds_inputs_and_rejects_tamper(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root, paths = fixture["root"], fixture["paths"]
    request_dir = root / "r7-evidence/r7-sf1c-wave22-request"
    lifecycle.generate_request_package(
        evidence_root=root, out_dir=request_dir, synthetic_fixture=True, now_utc=NOW
    )
    package = _read_json(request_dir / "request-package.json")
    assert set(package["inputs"]) == {
        "wave14_manifest",
        "wave16_revalidation",
        "wave22_review_intake",
        "wave18_data_contract",
        "wave19_closure_criteria",
        "wave19_runtime_readiness",
        "wave22_external_evidence",
        "wave22_runtime_closure_mapping",
        "wave22_runtime_verification",
        "request_parameters",
    }
    assert package["inputs"]["wave22_runtime_verification"]["path"] == (
        lifecycle.RUNTIME_VERIFICATION_REL
    )
    assert lifecycle._validate_request_package(
        request_dir, root, synthetic_fixture=True, now_utc=NOW
    )["manifest_sha256"]

    # Any later mutation of a bound input must invalidate the package binding.
    data = paths.external_evidence.read_bytes()
    paths.external_evidence.write_bytes(data + b"\n")
    with pytest.raises(lifecycle.RequestIndependenceError):
        lifecycle._validate_request_package(
            request_dir, root, synthetic_fixture=True, now_utc=NOW
        )


def test_review_intake_boolean_and_supporting_hashes_are_strict(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root, paths = fixture["root"], fixture["paths"]
    intake = _read_json(paths.review_intake)

    tampered = dict(intake)
    tampered["approval_phase_started"] = "false"
    _write_json(paths.review_intake, tampered)
    with pytest.raises(lifecycle.LifecycleInputError):
        lifecycle.build_lifecycle_report(
            evidence_root=root, synthetic_fixture=True, now_utc=NOW
        )

    _write_json(paths.review_intake, intake)
    support = intake["supporting_evidence"][0]["path"]
    (root / support).write_bytes((root / support).read_bytes() + b" ")
    with pytest.raises(lifecycle.LifecycleInputError):
        lifecycle.build_lifecycle_report(
            evidence_root=root, synthetic_fixture=True, now_utc=NOW
        )


def test_request_package_relocated_inside_historical_evidence_is_rejected(
    tmp_path: Path,
) -> None:
    fixture = _make_fixture(tmp_path)
    root = fixture["root"]
    source = root / "r7-evidence/r7-sf1c-wave22-request"
    lifecycle.generate_request_package(
        evidence_root=root,
        out_dir=source,
        synthetic_fixture=True,
        now_utc=NOW,
    )
    relocated = root / "r7-evidence/r7-wave19-agent-a-closure-criteria/relocated-request"
    shutil.copytree(source, relocated)
    with pytest.raises(lifecycle.RequestIndependenceError):
        lifecycle._validate_request_package(
            relocated, root, synthetic_fixture=True, now_utc=NOW
        )
    with pytest.raises(lifecycle.LifecycleInputError):
        lifecycle.build_lifecycle_report(
            evidence_root=root,
            synthetic_fixture=True,
            request_package_dir=relocated,
            now_utc=NOW,
        )
