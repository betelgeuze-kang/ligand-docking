"""Wave 22 independent cross-stage static QA (synthetic fixtures only).

This file is intentionally separate from the Wave 22 MAIN/A/B contract tests.
It exercises the cross-contract invariants only:

* the worker request body materialization is deferred to REQUEST_GENERATION;
* G6 pre-approval never requires a worker request body or SF-1C approval;
* deferred/post-execution evidence cannot be promoted to pre-approval PASS;
* Agent A's evidence/runtime mapping has zero stage conflicts and agrees with B;
* MAIN's synthetic lifecycle reaches READY_FOR_APPROVAL without approval or
  execution authority, while the real repository stays DRAFT_BLOCKED.

No scorer, native extension, worker, CASF, docking, molecular, bridge or
external evidence producer/verifier is invoked.  Every fixture is created
under pytest's tmp_path; the only real-repository reads are static JSON/source
files and frozen synthetic input contracts.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import pytest

from tools.r7 import sf1c_wave21_evidence_stage_contract as a_stage
from tools.r7 import sf1c_wave22_evidence_runtime_mapping as a_mapping
from tools.r7 import sf1c_wave22_request_lifecycle as lifecycle
from tools.r7 import sf1c_wave22_runtime_stage_contract as runtime
from tools.r7.sf1c_request_lifecycle import (
    LifecycleTransitionError,
    validate_generator_output_status,
    validate_transition,
)

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
NOW_STR = "2026-12-16T12:00:00Z"
WORKER_COMPONENT = "WORKER_REQUEST_MATERIALIZATION"
STANDALONE_BINDING = {
    "target_id": "1gpk",
    "candidate_ids": ["1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231"],
    "input_identity": {
        "wave19_runtime_readiness_sha256": runtime.HISTORICAL_READINESS_SHA256,
        "wave22_baseline_manifest_sha256": (
            runtime.HISTORICAL_BASELINE_MANIFEST_SHA256
        ),
        "origin": "synthetic-wave22-cross-stage-independent-qa",
    },
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _json_bytes(value: Any) -> bytes:
    return (
        json.dumps(
            value, ensure_ascii=False, indent=2, sort_keys=True
        ).encode("utf-8")
        + b"\n"
    )


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_json_bytes(value))


def _component_doc(spec: dict[str, Any]) -> dict[str, Any]:
    required = bool(spec["required_for_pre_approval"])
    return {
        "component_id": spec["component_id"],
        "phase": spec["phase"],
        "required_for_pre_approval": required,
        "status": (
            runtime.COMPONENT_PASS
            if required
            else runtime.DEFERRED_STATUS_BY_STAGE[spec["phase"]]
        ),
        "evidence_ref": (
            f"synthetic:pre-approval:{spec['component_id']}" if required else None
        ),
    }


def _items_doc() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item_id in runtime.HISTORICAL_ITEM_IDS:
        items.append(
            {
                "item_id": item_id,
                "item_kind": runtime.HISTORICAL_ITEM_KINDS[item_id],
                "historical_status": runtime.HISTORICAL_ITEM_STATUSES[item_id],
                "components": [
                    _component_doc(spec)
                    for spec in runtime.STAGE_COMPONENT_SPECS
                    if spec["item_id"] == item_id
                ],
            }
        )
    return items


def _verification_doc(binding: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": runtime.VERIFICATION_SCHEMA,
        "schema_version": runtime.CONTRACT_VERSION,
        "contract": runtime.VERIFICATION_CONTRACT,
        "wave": 22,
        "evidence_scope": runtime.SYNTHETIC_EVIDENCE_SCOPE,
        "verification_origin": runtime.EVIDENCE_ORIGIN_BY_SCOPE[
            runtime.SYNTHETIC_EVIDENCE_SCOPE
        ],
        "generated_by": "tests/unit/test_r7_wave22_cross_stage_qa.py",
        "no_execution_statement": (
            "Synthetic cross-stage QA fixture only; no scorer, native, worker, "
            "CASF, docking, molecular, bridge or evaluator call was made."
        ),
        "evaluator_cumulative_calls": 104,
        "historical_readiness_sha256": runtime.HISTORICAL_READINESS_SHA256,
        "target_binding": copy.deepcopy(binding),
        "stage_dependencies": runtime._expected_stage_dependencies_json(),
        "items": _items_doc(),
    }


def _mapping_doc(
    verification: dict[str, Any], verification_sha256: str
) -> dict[str, Any]:
    return {
        "schema": runtime.MAPPING_SCHEMA,
        "schema_version": runtime.CONTRACT_VERSION,
        "contract": runtime.MAPPING_CONTRACT,
        "wave": 22,
        "evidence_scope": verification["evidence_scope"],
        "verification_origin": verification["verification_origin"],
        "generated_by": verification["generated_by"],
        "no_execution_statement": verification["no_execution_statement"],
        "evaluator_cumulative_calls": 104,
        "historical_readiness_sha256": runtime.HISTORICAL_READINESS_SHA256,
        "verification_sha256": verification_sha256,
        "target_binding": copy.deepcopy(verification["target_binding"]),
        "stage_dependencies": copy.deepcopy(verification["stage_dependencies"]),
        "items": copy.deepcopy(verification["items"]),
    }


def _write_closure_package(
    work_dir: Path,
    binding: dict[str, Any],
    *,
    readiness_path: Path | None = None,
    mutate_items: Callable[[list[dict[str, Any]]], None] | None = None,
) -> dict[str, Any]:
    verification = _verification_doc(binding)
    if mutate_items is not None:
        mutate_items(verification["items"])
    verification_bytes = _json_bytes(verification)
    mapping = _mapping_doc(verification, _sha256_bytes(verification_bytes))
    package_dir = work_dir / "runtime-package"
    package_dir.mkdir(parents=True, exist_ok=True)
    verification_path = package_dir / "runtime-stage-verification.json"
    mapping_path = package_dir / "pre-approval-closure-mapping.json"
    verification_path.write_bytes(verification_bytes)
    mapping_path.write_bytes(_json_bytes(mapping))
    return runtime.verify_pre_approval_runtime_closure(
        work_dir,
        readiness_path=(
            readiness_path
            if readiness_path is not None
            else ROOT / runtime.HISTORICAL_READINESS_REL
        ),
        verification_path=verification_path,
        mapping_path=mapping_path,
        expected_scope=runtime.SYNTHETIC_EVIDENCE_SCOPE,
        expected_binding=binding,
        now_utc=NOW_STR,
    )


def _copy_fixture_file(root: Path, rel_path: str) -> Path:
    source = ROOT / rel_path
    if not source.is_file():
        raise AssertionError(f"missing frozen fixture input: {rel_path}")
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def _request_parameters() -> dict[str, Any]:
    return {
        "schema": lifecycle.REQUEST_PARAMETERS_SCHEMA,
        "evidence_scope": lifecycle.SYNTHETIC_EVIDENCE_SCOPE,
        "target_id": lifecycle.WAVE14_TARGET_ID,
        "candidate_ids": list(lifecycle.WAVE14_CANDIDATE_IDS),
        "planned_command": ["synthetic-wave22-cross-stage-no-execution"],
        "ledger_root": "r7-evidence/r7-sf1c-wave22-request-lifecycle/synthetic-ledger",
        "approval_binding_store_identity": {
            "store_kind": "production",
            "store_id": "SYNTHETIC-WAVE22-CROSS-STAGE-STORE",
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
            "candidate_ids": list(lifecycle.WAVE14_CANDIDATE_IDS),
            "max_scorer_calls": 4,
            "single_use": True,
        },
    }


def _make_synthetic_fixture(tmp_path: Path) -> dict[str, Any]:
    root = (tmp_path / "wave22-cross-stage-fixture").resolve()
    if root.is_relative_to(ROOT.resolve()):
        raise AssertionError("synthetic fixture must live outside the repository")
    shutil.copytree(
        ROOT / lifecycle.WAVE14_PACKAGE_REL,
        root / lifecycle.WAVE14_PACKAGE_REL,
    )
    for rel_path in (
        lifecycle.WAVE16_REVALIDATION_REL,
        lifecycle.REVIEW_INTAKE_REL,
        lifecycle.DATA_CONTRACT_REL,
        lifecycle.CLOSURE_CRITERIA_REL,
        lifecycle.RUNTIME_READINESS_REL,
    ):
        _copy_fixture_file(root, rel_path)
    intake = _read_json(root / lifecycle.REVIEW_INTAKE_REL)
    for support in intake["supporting_evidence"]:
        _copy_fixture_file(root, support["path"])

    paths = lifecycle.default_paths(root)
    data_contract = _read_json(paths.data_contract)
    closure_criteria = _read_json(paths.closure_criteria)
    binding = lifecycle._expected_binding(
        paths,
        data_contract={"sha256": _sha256_file(paths.data_contract)},
        closure_criteria={"sha256": _sha256_file(paths.closure_criteria)},
    )

    external = a_stage.build_synthetic_fixture(
        root,
        data_contract=data_contract,
        closure_criteria=closure_criteria,
        expected_binding=binding,
        now_utc=NOW,
    )
    paths.external_evidence.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(external["manifest_path"], paths.external_evidence)

    verification = _verification_doc(binding)
    verification_bytes = _json_bytes(verification)
    mapping = _mapping_doc(verification, _sha256_bytes(verification_bytes))
    paths.runtime_verification.parent.mkdir(parents=True, exist_ok=True)
    paths.runtime_verification.write_bytes(verification_bytes)
    paths.runtime_closure_mapping.write_bytes(_json_bytes(mapping))
    _write_json(paths.request_parameters, _request_parameters())

    return {
        "root": root,
        "paths": paths,
        "binding": binding,
        "external": external,
    }


def test_wave22_worker_materialization_is_deferred_and_never_preapproval_gate() -> None:
    # Runtime stage contract: 9 historical items, 22 components = 12 + 10.
    assert len(runtime.HISTORICAL_ITEM_IDS) == 9
    assert len(runtime.STAGE_COMPONENT_SPECS) == 22
    assert len(runtime.REQUIRED_PRE_APPROVAL_COMPONENT_IDS) == 12
    assert len(runtime.DEFERRED_COMPONENT_IDS) == 10
    required = set(runtime.REQUIRED_PRE_APPROVAL_COMPONENT_IDS)
    deferred = set(runtime.DEFERRED_COMPONENT_IDS)
    assert required.isdisjoint(deferred)
    assert required | deferred == {
        spec["component_id"] for spec in runtime.STAGE_COMPONENT_SPECS
    }
    worker = runtime.COMPONENT_SPEC_BY_ID[WORKER_COMPONENT]
    assert worker["phase"] == runtime.STAGE_REQUEST_GENERATION
    assert worker["required_for_pre_approval"] is False
    assert WORKER_COMPONENT not in required
    assert WORKER_COMPONENT in deferred
    assert runtime.COMPONENT_SPEC_BY_ID["WORKER_REQUEST_SCOPE_PRE_APPROVAL"][
        "phase"
    ] == runtime.STAGE_PRE_APPROVAL
    assert runtime.COMPONENT_SPEC_BY_ID["WORKER_REQUEST_SCOPE_PRE_APPROVAL"][
        "required_for_pre_approval"
    ] is True
    assert runtime.COMPONENT_SPEC_BY_ID["WORKER_RUNTIME_IDENTITY_REVIEW"][
        "required_for_pre_approval"
    ] is True

    # MAIN's phase boundaries and worker lookup agree with B's Wave22 contract.
    main_worker = lifecycle._worker_materialization_spec()
    assert main_worker["component_id"] == WORKER_COMPONENT
    assert main_worker["phase"] == runtime.STAGE_REQUEST_GENERATION
    assert main_worker["required_for_pre_approval"] is False
    phase = lifecycle._phase_boundaries()
    assert phase["worker_request_materialization"] == {
        "component_id": WORKER_COMPONENT,
        "phase": runtime.STAGE_REQUEST_GENERATION,
        "required_for_pre_approval": False,
        "used_as_pre_approval_gate": False,
    }
    assert phase["required_before_request_generation"] == []
    assert phase["deferred_runtime_component_ids"] == list(
        runtime.DEFERRED_COMPONENT_IDS
    )
    assert phase["historical_runtime_item_ids"] == list(runtime.HISTORICAL_ITEM_IDS)
    assert phase["historical_items_preserved"] is True
    assert phase["historical_readiness_mutated"] is False
    assert phase["circular_dependency_introduced"] is False
    assert phase["required_external_finding_ids"] == list(
        a_stage.PRE_APPROVAL_FINDING_IDS
    )
    assert phase["required_external_evidence_count"] == 12
    assert [row["finding_id"] for row in phase["deferred_findings"]] == [
        "WORKER-REQUEST-001",
        "PRODUCT-INTEGRATION-001",
    ]


def test_agent_a_mapping_has_zero_stage_conflicts_and_agrees_with_b_and_main() -> None:
    report = a_mapping.build_mapping_report()
    mapping = report["mapping"]
    validation = report["validation"]
    assert validation["all_checks_passed"] is True
    assert validation["check_count"] == 16
    assert validation["passed_check_count"] == 16
    assert validation["failed_check_names"] == []

    counts = mapping["counts"]
    for key, expected in a_mapping.EXPECTED_MAPPING_COUNTS.items():
        assert counts[key] == expected, key
    assert counts["direct_stage_conflict_count"] == 0
    assert counts["mapping_conflict_count"] == 0
    assert counts["evidence_total"] == 16
    assert counts["component_total"] == 22
    assert mapping["stage_counts"]["components"] == {
        runtime.STAGE_PRE_APPROVAL: 12,
        runtime.STAGE_REQUEST_GENERATION: 2,
        runtime.STAGE_POST_REQUEST_APPROVAL: 2,
        runtime.STAGE_POST_EXECUTION: 6,
    }
    assert mapping["stage_counts"]["evidence"] == {
        runtime.STAGE_PRE_APPROVAL: 12,
        runtime.STAGE_REQUEST_GENERATION: 1,
        runtime.STAGE_POST_REQUEST_APPROVAL: 2,
        runtime.STAGE_POST_EXECUTION: 1,
    }

    worker_pairs = [
        row
        for row in mapping["direct_mapping_pairs"]
        if row["component_id"] == WORKER_COMPONENT
    ]
    assert len(worker_pairs) == 1
    worker_pair = worker_pairs[0]
    assert worker_pair["evidence_id"] == "WORKER-REQUEST-001::RUNTIME_REQUIRED"
    assert worker_pair["evidence_stage"] == runtime.STAGE_REQUEST_GENERATION
    assert worker_pair["component_phase"] == runtime.STAGE_REQUEST_GENERATION
    assert worker_pair["stage_match"] is True
    assert worker_pair["stage_conflict"] is False
    assert worker_pair["component_required_for_pre_approval"] is False
    assert worker_pair["evidence_pre_approval_g6_required"] is False

    component_rows = [
        row
        for row in mapping["runtime_components"]
        if row["component_id"] == WORKER_COMPONENT
    ]
    assert len(component_rows) == 1
    assert component_rows[0]["phase"] == runtime.STAGE_REQUEST_GENERATION
    assert component_rows[0]["required_for_pre_approval"] is False
    assert component_rows[0]["deferred"] is True

    # Agent A pins the A/B source files it mapped; compare those pins to live
    # source and to Agent B's actual stage counts.
    for rel_path, pinned_sha in a_mapping.PINNED_SOURCE_SHAS.items():
        assert _sha256_file(ROOT / rel_path) == pinned_sha, rel_path
    assert a_mapping.PINNED_SOURCE_SHAS[a_mapping.B_TOOL_REL] == _sha256_file(
        ROOT / a_mapping.B_TOOL_REL
    )
    assert mapping["counts"]["pre_approval_component_count"] == len(
        runtime.REQUIRED_PRE_APPROVAL_COMPONENT_IDS
    )
    assert mapping["counts"]["component_total"] == len(
        runtime.STAGE_COMPONENT_SPECS
    )


def test_synthetic_runtime_closure_verifies_without_worker_request_body(
    tmp_path: Path,
) -> None:
    result = _write_closure_package(tmp_path, STANDALONE_BINDING)
    assert result["met"] is True
    assert result["status"] == runtime.STATUS_VERIFIED
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is True
    assert result["binding_verified"] is True
    assert result["historical_readiness_sha256"] == (
        runtime.HISTORICAL_READINESS_SHA256
    )
    assert result["evaluator_cumulative_calls"] == 104
    assert result["historical_items_preserved_once"] is True
    assert result["historical_closure_status"] == (
        "INCOMPLETE_HISTORICAL_ITEMS_PRESERVED"
    )
    assert len(result["historical_items"]) == 9
    for item in result["historical_items"]:
        assert item["historical_item_closure_status"] == (
            runtime.HISTORICAL_ITEM_NOT_CLOSED
        )
    assert len(result["required_pre_approval_component_ids"]) == 12
    assert len(result["deferred_component_ids"]) == 10
    assert WORKER_COMPONENT in result["deferred_component_ids"]
    assert WORKER_COMPONENT not in result["required_pre_approval_component_ids"]
    assert result["required_pre_approval_components_met"] is True
    assert result["execution_approval_required_for_pre_approval"] is False
    assert result["request_generation_required_for_pre_approval"] is False
    worker_deferred = [
        row
        for row in result["deferred_components"]
        if row["component_id"] == WORKER_COMPONENT
    ]
    assert len(worker_deferred) == 1
    assert worker_deferred[0]["phase"] == runtime.STAGE_REQUEST_GENERATION
    assert worker_deferred[0]["required_for_pre_approval"] is False
    assert worker_deferred[0]["status"] == runtime.DEFERRED_STATUS_BY_STAGE[
        runtime.STAGE_REQUEST_GENERATION
    ]
    # No worker request body file is created or consulted by the pre-approval
    # runtime evaluator; the positive result above exists without one.
    assert not list(tmp_path.rglob("worker-request*.json"))


@pytest.mark.parametrize(
    ("component_id", "claimed_status"),
    [
        (WORKER_COMPONENT, runtime.COMPONENT_PASS),
        ("RUNTIME_SESSION_RECEIPT", "CLOSED_PASS"),
        ("PRODUCT_CONTEXT_OUTPUTS", runtime.COMPONENT_PASS),
    ],
)
def test_deferred_component_preapproval_pass_claim_is_rejected(
    tmp_path: Path, component_id: str, claimed_status: str
) -> None:
    def inject_deferred_pass(items: list[dict[str, Any]]) -> None:
        seen = 0
        for item in items:
            for component in item["components"]:
                if component["component_id"] == component_id:
                    component["status"] = claimed_status
                    component["evidence_ref"] = (
                        "synthetic:illegal-deferred-preapproval-claim"
                    )
                    seen += 1
        assert seen == 1, component_id

    result = _write_closure_package(
        tmp_path, STANDALONE_BINDING, mutate_items=inject_deferred_pass
    )
    assert result["met"] is False
    assert result["status"] == runtime.STATUS_INVALID
    assert result["semantic_verified"] is False
    # The hash links were recomputed for the mutated package; rejection is a
    # semantic rule, not merely a stale manifest hash.
    assert result["hash_verified"] is True
    assert any(
        "deferred component" in error and "must not claim" in error
        for error in result["errors"]
    ), result["errors"]


def test_historical_readiness_pass_claim_and_tamper_fail_closed(
    tmp_path: Path,
) -> None:
    readiness = _read_json(ROOT / runtime.HISTORICAL_READINESS_REL)
    readiness["unconfirmed_items"][0]["status"] = "PASS"
    tampered_readiness = tmp_path / "tampered-runtime-readiness.json"
    tampered_readiness.write_bytes(_json_bytes(readiness))

    historical = runtime.verify_historical_runtime_readiness(tampered_readiness)
    assert historical["valid"] is False
    assert any(
        "sha256 mismatch" in error for error in historical["errors"]
    ), historical["errors"]

    result = _write_closure_package(
        tmp_path, STANDALONE_BINDING, readiness_path=tampered_readiness
    )
    assert result["met"] is False
    assert result["status"] == runtime.STATUS_HISTORICAL_INVALID
    assert any(
        "sha256 mismatch" in error for error in result["errors"]
    ), result["errors"]
    # The nine historical IDs and ten deferred components stay visible even
    # when the pinned historical report fails closed.
    assert len(result["historical_item_ids"]) == 9
    assert len(result["deferred_component_ids"]) == 10
    assert result["historical_items_preserved_once"] is True
    assert result["required_pre_approval_components_met"] is False


def test_synthetic_main_lifecycle_reaches_ready_for_approval_without_approval(
    tmp_path: Path,
) -> None:
    fixture = _make_synthetic_fixture(tmp_path)
    root = fixture["root"]
    before = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert before["all_generation_conditions_met"] is True
    assert before["current_state"] == "DRAFT_BLOCKED"
    assert before["request_package_exists"] is False
    assert before["g6_validation"]["met"] is True
    assert before["g6_validation"]["external_evidence_status"] == (
        "EXTERNAL_EVIDENCE_VALID"
    )
    assert before["g6_validation"]["runtime_closure_status"] == (
        "PRE_APPROVAL_RUNTIME_VERIFIED"
    )
    closure = before["runtime_closure_evidence"]
    assert closure["historical_item_count"] == 9
    assert closure["historical_items_preserved_once"] is True
    assert closure["required_pre_approval_component_count"] == 12
    assert closure["deferred_component_count"] == 10
    assert closure["worker_request_materialization_phase"] == (
        runtime.STAGE_REQUEST_GENERATION
    )
    assert closure["worker_request_materialization_required_for_pre_approval"] is False
    assert before["approval_phase"]["approval_issued"] is False
    assert before["approval_phase"]["execution_authorized"] is False
    assert before["approval_dependency_assessment"]["execution_authorized"] is False
    assert before["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert before["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"

    request_dir = root / lifecycle.DEFAULT_REQUEST_OUT_REL
    assert not request_dir.exists()
    generated = lifecycle.generate_request_package(
        evidence_root=root,
        out_dir=request_dir,
        synthetic_fixture=True,
        now_utc=NOW,
    )
    assert generated["request_package_status"] == "READY_FOR_APPROVAL"
    assert generated["approval_issued"] is False
    assert generated["execution_authorized"] is False

    package = _read_json(request_dir / "request-package.json")
    assert package["status"] == "READY_FOR_APPROVAL"
    assert package["approval_issued"] is False
    assert package["execution_authorized"] is False
    assert package["single_use"] is True
    assert package["request_contract"]["approval_issued"] is False
    assert package["request_contract"]["execution_authorized"] is False
    assert not (request_dir / "approval-record.json").exists()

    # Without approval evidence the generated request cannot be approved, and
    # the generator itself cannot emit APPROVED/CONSUMED.
    with pytest.raises(LifecycleTransitionError):
        validate_transition("READY_FOR_APPROVAL", "APPROVED", evidence={})
    with pytest.raises(LifecycleTransitionError):
        validate_generator_output_status("APPROVED")
    with pytest.raises(LifecycleTransitionError):
        validate_generator_output_status("CONSUMED")

    after = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert after["request_package_exists"] is True
    assert after["current_state"] == "READY_FOR_APPROVAL"
    assert after["approval_phase"]["approval_issued"] is False
    assert after["approval_phase"]["execution_authorized"] is False
    assert after["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert after["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"


@pytest.mark.parametrize(
    "deferred_finding_id",
    ["WORKER-REQUEST-001", "PRODUCT-INTEGRATION-001"],
)
def test_main_rejects_deferred_finding_injected_into_preapproval_manifest(
    tmp_path: Path, deferred_finding_id: str
) -> None:
    fixture = _make_synthetic_fixture(tmp_path)
    root = fixture["root"]
    paths = fixture["paths"]
    manifest = _read_json(paths.external_evidence)
    records = sorted((root / "evidence").glob("*/*.json"))
    assert records
    template = _read_json(records[0])
    injected = copy.deepcopy(template)
    injected["finding_id"] = deferred_finding_id
    injected["approval_id"] = (
        f"SYNTHETIC-ILLEGAL-PREAPPROVAL-{deferred_finding_id}"
    )
    injected_rel = (
        Path("evidence") / deferred_finding_id / "CROSS_STAGE_INJECTED.json"
    )
    injected_path = root / injected_rel
    injected_path.parent.mkdir(parents=True, exist_ok=True)
    injected_path.write_bytes(_json_bytes(injected))
    manifest["items"].append(
        {
            "finding_id": deferred_finding_id,
            "approval_scopes": template["approval_scopes"],
            "evidence": [
                {
                    "evidence_class": injected["evidence_class"],
                    "path": injected_rel.as_posix(),
                    "sha256": _sha256_file(injected_path),
                }
            ],
        }
    )
    _write_json(paths.external_evidence, manifest)

    report = lifecycle.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report["all_generation_conditions_met"] is False
    assert report["g6_validation"]["met"] is False
    assert report["g6_validation"]["external_evidence_status"] != (
        "EXTERNAL_EVIDENCE_VALID"
    )
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False

    out_dir = root / lifecycle.DEFAULT_REQUEST_OUT_REL
    with pytest.raises(lifecycle.RequestGenerationBlocked):
        lifecycle.generate_request_package(
            evidence_root=root,
            out_dir=out_dir,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert not out_dir.exists()


def test_real_repo_default_stays_draft_blocked_and_unauthorized() -> None:
    report = lifecycle.build_lifecycle_report(
        evidence_root=ROOT, synthetic_fixture=False, now_utc=NOW
    )
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["request_package_exists"] is False
    assert report["all_generation_conditions_met"] is False
    assert report["unmet_generation_condition_ids"] == [
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"
    ]
    assert report["g6_validation"]["met"] is False
    assert report["g6_validation"]["external_evidence_status"] == (
        "MISSING_REAL_EXTERNAL_EVIDENCE"
    )
    assert report["g6_validation"]["runtime_closure_status"] == (
        "MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE"
    )
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    assert report["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert report["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert report["runtime_closure_evidence"]["historical_item_count"] == 9
    assert report["runtime_closure_evidence"][
        "worker_request_materialization_required_for_pre_approval"
    ] is False
    assert not (ROOT / lifecycle.DEFAULT_REQUEST_OUT_REL).exists()
