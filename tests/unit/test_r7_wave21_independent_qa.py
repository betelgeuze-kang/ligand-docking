"""Wave 21 Agent C independent QA (static, synthetic-only, no execution).

The tests use only temporary copies of the frozen evidence inputs.  No scorer,
native hook, worker, docking, molecular, CASF or real evaluation path is called.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from tools.r7 import sf1c_wave21_evidence_stage_contract as A
from tools.r7 import sf1c_wave21_request_lifecycle as L
from tools.r7 import sf1c_wave21_runtime_stage_contract as B
from tools.r7.sf1c_request_lifecycle import (
    LifecycleTransitionError,
    validate_generator_output_status,
    validate_transition,
)

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
EXPECTED_ERRORS = (
    L.LifecycleInputError,
    L.RequestIndependenceError,
    L.RequestGenerationBlocked,
)


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_file(path: Path) -> str:
    return _sha_bytes(path.read_bytes())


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


def _copy_file(root: Path, rel_path: str) -> Path:
    source = ROOT / rel_path
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def _params() -> dict[str, Any]:
    return {
        "schema": L.REQUEST_PARAMETERS_SCHEMA,
        "evidence_scope": L.SYNTHETIC_EVIDENCE_SCOPE,
        "target_id": L.WAVE14_TARGET_ID,
        "candidate_ids": list(L.WAVE14_CANDIDATE_IDS),
        "planned_command": ["synthetic-wave21-no-execution"],
        "ledger_root": "r7-evidence/r7-sf1c-wave21-request-lifecycle/synthetic-ledger",
        "approval_binding_store_identity": {
            "store_kind": "production",
            "store_id": "SYNTHETIC_WAVE21_STORE_ONLY",
        },
        "budget": {
            "max_scorer_calls": 4,
            "planned_calls": 4,
            "cumulative_before": 104,
            "cumulative_after_if_approved": 108,
            "single_use": True,
        },
        "approval_scope": {
            "target_id": L.WAVE14_TARGET_ID,
            "candidate_ids": list(L.WAVE14_CANDIDATE_IDS),
            "max_scorer_calls": 4,
            "single_use": True,
        },
    }


def _runtime_items(binding: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for item_id in B.HISTORICAL_ITEM_IDS:
        components = []
        for spec in B.STAGE_COMPONENT_SPECS:
            if spec["item_id"] != item_id:
                continue
            required = spec["required_for_pre_approval"]
            components.append(
                {
                    "component_id": spec["component_id"],
                    "phase": spec["phase"],
                    "required_for_pre_approval": required,
                    "status": (
                        B.COMPONENT_PASS
                        if required
                        else B.DEFERRED_STATUS_BY_STAGE[spec["phase"]]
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
                "item_kind": B.HISTORICAL_ITEM_KINDS[item_id],
                "historical_status": B.HISTORICAL_ITEM_STATUSES[item_id],
                "components": components,
            }
        )
    return items


def _runtime_docs(binding: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    statement = (
        "Synthetic Wave 21 contract fixture only; no scorer, native, worker, "
        "bridge, molecular or evaluator call was made."
    )
    verification = {
        "schema": B.VERIFICATION_SCHEMA,
        "schema_version": B.CONTRACT_VERSION,
        "contract": B.VERIFICATION_CONTRACT,
        "wave": 21,
        "evidence_scope": B.SYNTHETIC_EVIDENCE_SCOPE,
        "verification_origin": B.EVIDENCE_ORIGIN_BY_SCOPE[B.SYNTHETIC_EVIDENCE_SCOPE],
        "generated_by": "tests/unit/test_r7_wave21_independent_qa.py",
        "no_execution_statement": statement,
        "evaluator_cumulative_calls": 104,
        "historical_readiness_sha256": B.HISTORICAL_READINESS_SHA256,
        "target_binding": copy.deepcopy(binding),
        "stage_dependencies": B._expected_stage_dependencies_json(),
        "items": _runtime_items(binding),
    }
    mapping = {
        "schema": B.MAPPING_SCHEMA,
        "schema_version": B.CONTRACT_VERSION,
        "contract": B.MAPPING_CONTRACT,
        "wave": 21,
        "evidence_scope": B.SYNTHETIC_EVIDENCE_SCOPE,
        "verification_origin": B.EVIDENCE_ORIGIN_BY_SCOPE[B.SYNTHETIC_EVIDENCE_SCOPE],
        "generated_by": "tests/unit/test_r7_wave21_independent_qa.py",
        "no_execution_statement": statement,
        "evaluator_cumulative_calls": 104,
        "historical_readiness_sha256": B.HISTORICAL_READINESS_SHA256,
        "verification_sha256": _sha_bytes(_json_bytes(verification)),
        "target_binding": copy.deepcopy(binding),
        "stage_dependencies": copy.deepcopy(verification["stage_dependencies"]),
        "items": copy.deepcopy(verification["items"]),
    }
    return verification, mapping


def _write_b_docs(
    paths: Any,
    verification: dict[str, Any],
    mapping: dict[str, Any],
    *,
    recompute_mapping_sha: bool = True,
) -> None:
    verification_bytes = _json_bytes(verification)
    if recompute_mapping_sha:
        mapping = copy.deepcopy(mapping)
        mapping["verification_sha256"] = _sha_bytes(verification_bytes)
    paths.runtime_verification.parent.mkdir(parents=True, exist_ok=True)
    paths.runtime_verification.write_bytes(verification_bytes)
    paths.runtime_closure_mapping.parent.mkdir(parents=True, exist_ok=True)
    paths.runtime_closure_mapping.write_bytes(_json_bytes(mapping))


def _make_fixture(tmp_path: Path) -> dict[str, Any]:
    root = (tmp_path / "wave21-fixture").resolve()
    if root.is_relative_to(ROOT.resolve()):
        raise AssertionError("fixture must be outside the real repository")
    shutil.copytree(ROOT / L.WAVE14_PACKAGE_REL, root / L.WAVE14_PACKAGE_REL)
    for rel_path in (
        L.WAVE16_REVALIDATION_REL,
        L.REVIEW_INTAKE_REL,
        L.DATA_CONTRACT_REL,
        L.CLOSURE_CRITERIA_REL,
        L.RUNTIME_READINESS_REL,
    ):
        _copy_file(root, rel_path)
    intake = _read_json(root / L.REVIEW_INTAKE_REL)
    for entry in intake["supporting_evidence"]:
        _copy_file(root, entry["path"])

    paths = L.default_paths(root)
    data_contract = _read_json(paths.data_contract)
    closure_criteria = _read_json(paths.closure_criteria)
    binding = L._expected_binding(
        paths,
        data_contract={"sha256": _sha_file(paths.data_contract)},
        closure_criteria={"sha256": _sha_file(paths.closure_criteria)},
    )
    external = A.build_synthetic_fixture(
        root,
        data_contract=data_contract,
        closure_criteria=closure_criteria,
        expected_binding=binding,
        now_utc=NOW,
    )
    paths.external_evidence.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(external["manifest_path"], paths.external_evidence)
    verification, mapping = _runtime_docs(binding)
    _write_b_docs(paths, verification, mapping)
    _write_json(paths.request_parameters, _params())
    return {
        "root": root,
        "paths": paths,
        "binding": binding,
        "external": external,
        "data_contract": data_contract,
        "closure_criteria": closure_criteria,
    }


def _verify_a(
    fixture: dict[str, Any],
    *,
    manifest: Path | None = None,
    expected_scope: str = A.SYNTHETIC_EVIDENCE_SCOPE,
    expected_binding: dict[str, Any] | None = None,
    deferred_finding_ids: tuple[str, ...] = (),
) -> dict[str, Any]:
    return A.verify_external_evidence(
        fixture["root"],
        manifest or fixture["paths"].external_evidence,
        data_contract=fixture["data_contract"],
        closure_criteria=fixture["closure_criteria"],
        expected_scope=expected_scope,
        expected_binding=expected_binding or fixture["binding"],
        now_utc=NOW,
        deferred_finding_ids=deferred_finding_ids,
    )


def _verify_b(
    fixture: dict[str, Any],
    *,
    readiness: Path | None = None,
    verification: Path | None = None,
    mapping: Path | None = None,
    expected_scope: str = B.SYNTHETIC_EVIDENCE_SCOPE,
    expected_binding: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return B.verify_pre_approval_runtime_closure(
        fixture["root"],
        readiness_path=readiness or fixture["paths"].runtime_readiness,
        verification_path=verification or fixture["paths"].runtime_verification,
        mapping_path=mapping or fixture["paths"].runtime_closure_mapping,
        expected_scope=expected_scope,
        expected_binding=expected_binding or fixture["binding"],
        now_utc=NOW,
    )


def _seal_package(root: Path, package_dir: Path) -> None:
    files = sorted(
        path
        for path in package_dir.iterdir()
        if path.is_file() and path.name != "FILE-SHA.tsv"
    )
    lines = ["sha256\tbytes\tpath"]
    for path in files:
        lines.append(
            f"{_sha_file(path)}\t{path.stat().st_size}\t{path.relative_to(root).as_posix()}"
        )
    (package_dir / "FILE-SHA.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _add_deferred_record(
    fixture: dict[str, Any], finding_id: str = "WORKER-REQUEST-001"
) -> None:
    root, paths = fixture["root"], fixture["paths"]
    manifest = _read_json(paths.external_evidence)
    record_path = next((root / "evidence").glob("CTX-SCHEMA-001/*.json"))
    record = _read_json(record_path)
    deferred = copy.deepcopy(record)
    deferred["finding_id"] = finding_id
    deferred["approval_id"] = f"SYNTHETIC-TEST-APPROVAL-{finding_id}"
    deferred_path = root / f"evidence/{finding_id}/{deferred['evidence_class']}.json"
    _write_json(deferred_path, deferred)
    manifest["items"].append(
        {
            "finding_id": finding_id,
            "approval_scopes": record["approval_scopes"],
            "evidence": [
                {
                    "evidence_class": deferred["evidence_class"],
                    "path": deferred_path.relative_to(root).as_posix(),
                    "sha256": _sha_file(deferred_path),
                }
            ],
        }
    )
    _write_json(paths.external_evidence, manifest)


def _write_package_bytes(package_dir: Path, root: Path, package: dict[str, Any]) -> None:
    _write_json(package_dir / "request-package.json", package)
    _seal_package(root, package_dir)


def _selected_evidence_hashes() -> dict[str, str]:
    paths = [
        ROOT / L.WAVE14_PACKAGE_REL / "FILE-SHA.tsv",
        ROOT / L.WAVE16_REVALIDATION_REL,
        ROOT / L.REVIEW_INTAKE_REL,
        ROOT / L.DATA_CONTRACT_REL,
        ROOT / L.CLOSURE_CRITERIA_REL,
        ROOT / L.RUNTIME_READINESS_REL,
        ROOT / "r7-evidence/r7-wave20-agent-a-data-contract/FILE-SHA.tsv",
        ROOT / "r7-evidence/r7-wave20-agent-b-runtime-closure/FILE-SHA.tsv",
    ]
    return {path.relative_to(ROOT).as_posix(): _sha_file(path) for path in paths if path.is_file()}


def test_real_repo_is_g6_blocked_without_approval_execution_or_budget() -> None:
    before = _selected_evidence_hashes()
    report = L.build_lifecycle_report(
        evidence_root=ROOT, synthetic_fixture=False, now_utc=NOW
    )
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["all_generation_conditions_met"] is False
    assert report["unmet_generation_condition_ids"] == [
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"
    ]
    g6 = report["g6_validation"]
    assert g6["met"] is False
    assert g6["external_evidence_status"] == "MISSING_REAL_EXTERNAL_EVIDENCE"
    assert g6["runtime_closure_status"] == "MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE"
    assert report["request_generator"]["approval_granting"] is False
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    assert report["approval_phase"]["evaluated"] is False
    assert report["gates"]["cumulative_evaluator_calls"] == 104
    assert report["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert report["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert report["gates"]["wave21_request_lifecycle"] == "DRAFT_BLOCKED"
    assert _selected_evidence_hashes() == before
    assert not (ROOT / L.DEFAULT_REQUEST_OUT_REL / "request-package.json").exists()
    assert not (ROOT / "r7-evidence/r7-sf1c-wave21-request/approval-record.json").exists()

    with pytest.raises(LifecycleTransitionError):
        validate_transition("READY_FOR_APPROVAL", "APPROVED", evidence={})
    with pytest.raises(LifecycleTransitionError):
        validate_generator_output_status("APPROVED")


def test_phase_boundaries_and_statically_separated_modules_show_no_cycle() -> None:
    phase = L._phase_boundaries()
    assert phase["required_before_request_generation"] == []
    assert phase["pre_approval_evidence_grants_execution_approval"] is False
    assert phase["pre_approval_evidence_consumes_evaluator_budget"] is False
    assert phase["post_execution_evidence_cannot_satisfy_g6_before_approval"] is True
    assert phase["post_request_approval_evidence_cannot_satisfy_g6_before_approval"] is True
    assert phase["circular_dependency_introduced"] is False
    assert phase["required_external_finding_ids"] == list(A.PRE_APPROVAL_FINDING_IDS)
    assert phase["required_external_evidence_count"] == 12
    assert len(phase["historical_runtime_item_ids"]) == 9
    assert len(phase["deferred_runtime_component_ids"]) == 9
    assert {item["finding_id"] for item in phase["deferred_findings"]} == set(
        A.DEFERRED_FINDING_IDS
    )

    forbidden = {
        "betelgeuze_engine_v2",
        "subprocess",
        "socket",
        "external_scoring_runner",
        "external_real_scorer_entry",
        "sf1c_execution_approval",
    }
    module_files = {
        "A": ROOT / "tools/r7/sf1c_wave21_evidence_stage_contract.py",
        "B": ROOT / "tools/r7/sf1c_wave21_runtime_stage_contract.py",
        "MAIN": ROOT / "tools/r7/sf1c_wave21_request_lifecycle.py",
    }
    for label, path in module_files.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
            elif isinstance(node, ast.Call):
                target = node.func
                name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", "")
                assert name not in {"validate_transition", "validate_generator_output_status"}, (label, name)
        for module in imports:
            top = module.split(".")[0]
            assert top not in forbidden, (label, module)
            assert module not in {
                "tools.r7.sf1c_wave21_request_lifecycle",
                "tools.r7.sf1c_wave21_runtime_stage_contract",
                "tools.r7.sf1c_wave21_evidence_stage_contract",
            } or label == "MAIN", (label, module)
        if label == "A":
            assert "tools.r7.sf1c_wave21_runtime_stage_contract" not in imports
            assert "tools.r7.sf1c_wave21_request_lifecycle" not in imports
        if label == "B":
            assert "tools.r7.sf1c_wave21_evidence_stage_contract" not in imports
            assert "tools.r7.sf1c_wave21_request_lifecycle" not in imports


def test_synthetic_generation_reaches_ready_without_approval_or_budget(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root, paths = fixture["root"], fixture["paths"]
    wave14_before = {
        "manifest": _sha_file(root / L.WAVE14_PACKAGE_REL / "FILE-SHA.tsv"),
        "draft": _sha_file(root / L.WAVE14_REQUEST_DRAFT_REL),
    }
    report = L.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["all_generation_conditions_met"] is True
    g6 = report["g6_validation"]
    assert g6["met"] is True
    assert g6["external_evidence_status"] == "EXTERNAL_EVIDENCE_VALID"
    assert g6["runtime_closure_status"] == "PRE_APPROVAL_RUNTIME_VERIFIED"
    assert g6["phase_boundaries"]["circular_dependency_introduced"] is False
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    assert report["approval_dependency_assessment"]["g6_requires_execution_result"] is False

    a_result = _verify_a(fixture)
    assert a_result["met"] is True
    assert a_result["status"] == "EXTERNAL_EVIDENCE_VALID"
    assert a_result["required_finding_ids"] == list(A.PRE_APPROVAL_FINDING_IDS)
    assert a_result["deferred_finding_ids"] == list(A.DEFERRED_FINDING_IDS)
    assert len(a_result["items"]) == 7
    assert sum(len(item["evidence"]) for item in a_result["items"]) == 12
    for item in a_result["deferred_items"]:
        assert item["pre_approval_g6_status"] == "NOT_ELIGIBLE_FOR_PRE_APPROVAL_G6"
        assert item["reported_as_pass"] is False
        assert item["reported_as_closed"] is False

    b_result = _verify_b(fixture)
    assert b_result["met"] is True
    assert b_result["status"] == B.STATUS_VERIFIED
    assert b_result["historical_item_ids"] == list(B.HISTORICAL_ITEM_IDS)
    assert b_result["required_for_pre_approval"] == list(
        B.REQUIRED_PRE_APPROVAL_COMPONENT_IDS
    )
    assert b_result["deferred_ids"] == list(B.DEFERRED_COMPONENT_IDS)
    assert b_result["execution_approval_required_for_pre_approval"] is False
    assert b_result["request_generation_required_for_pre_approval"] is False
    assert b_result["evaluator_cumulative_calls"] == 104
    assert not {
        "REQUEST_GENERATION",
        "POST_REQUEST_APPROVAL",
        "REAL_RUNTIME_SESSION_BINDING",
        "APPROVAL_STORE_BINDING",
    } & set(b_result["required_for_pre_approval"])
    assert all(item["historical_open"] is True for item in b_result["historical_items"])
    assert all(
        component["status"] == B.COMPONENT_PASS
        for component in b_result["required_pre_approval_components"]
    )
    assert all(
        component["status"] not in ("PASS", "CLOSED")
        for component in b_result["deferred_components"]
    )

    request_dir = root / "r7-evidence/r7-sf1c-wave21-request"
    generated = L.generate_request_package(
        evidence_root=root,
        out_dir=request_dir,
        synthetic_fixture=True,
        now_utc=NOW,
    )
    assert generated["request_package_status"] == "READY_FOR_APPROVAL"
    assert generated["execution_authorized"] is False
    assert generated["approval_issued"] is False
    assert generated["manifest_entry_count"] == 8
    package = _read_json(request_dir / "request-package.json")
    assert package["schema"] == L.REQUEST_SCHEMA
    assert package["status"] == "READY_FOR_APPROVAL"
    assert package["approval_issued"] is False
    assert package["execution_authorized"] is False
    assert package["single_use"] is True
    assert package["synthetic_only"] is True
    assert package["request_contract"] == {
        "schema": L.REQUEST_SCHEMA,
        "single_use": True,
        "approval_issued": False,
        "execution_authorized": False,
    }
    assert package["generated_by"] == "tools/r7/sf1c_wave21_request_lifecycle.py"
    assert [condition["id"] for condition in package["generation_conditions"]] == [
        "G1_FROZEN_WAVE14_REQUEST_PRESERVED",
        "G2_FROZEN_WAVE14_REQUEST_STALE_NOT_EXECUTABLE",
        "G3_EXECUTION_CONTROLS_FINAL_REVIEW_ACCEPTED",
        "G4_LATEST_DATA_CONTRACT_CLASSIFIED",
        "G5_REMAINING_ITEMS_CLASSIFIED_WITH_NON_SOFTWARE_CLOSURE_CRITERIA",
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT",
    ]
    assert all(condition["met"] is True for condition in package["generation_conditions"])
    assert package["bound_values"]["cumulative_evaluator_calls"] == 104
    assert package["bound_values"]["planned_evaluator_calls"] == 4
    assert package["bound_values"]["all_closure_items_open_at_wave19"] is True
    assert package["phase_boundaries"] == L._phase_boundaries()
    assert package["source_pins"] == L._source_pins()
    source_text = json.dumps(package["source_pins"], ensure_ascii=False)
    for rel in (
        "tools/r7/sf1c_wave21_evidence_stage_contract.py",
        "tools/r7/sf1c_wave21_runtime_stage_contract.py",
        "tools/r7/sf1c_wave21_request_lifecycle.py",
    ):
        assert rel in source_text
    assert package["wave14_independence"]["wave14_package_after_generation_verified"] is True
    assert package["wave14_independence"]["output_dir_isolated_from_wave14"] is True
    assert not (request_dir / "approval-record.json").exists()
    assert not any("approval" in path.name and "required" not in path.name for path in request_dir.iterdir())
    assert {
        "manifest": _sha_file(root / L.WAVE14_PACKAGE_REL / "FILE-SHA.tsv"),
        "draft": _sha_file(root / L.WAVE14_REQUEST_DRAFT_REL),
    } == wave14_before

    after = L.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert after["current_state"] == "READY_FOR_APPROVAL"
    assert after["approval_phase"]["approval_issued"] is False
    assert after["approval_phase"]["execution_authorized"] is False
    assert after["approval_phase"]["evaluated"] is False
    assert after["gates"]["cumulative_evaluator_calls"] == 104
    assert _sha_file(root / L.WAVE14_PACKAGE_REL / "FILE-SHA.tsv") == wave14_before["manifest"]


def test_strict_booleans_and_review_intake_tamper_fail_closed(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root, paths = fixture["root"], fixture["paths"]
    for bad in ("true", "false", 1, 0, None):
        with pytest.raises(L.LifecycleInputError):
            L.build_lifecycle_report(
                evidence_root=root, synthetic_fixture=bad, now_utc=NOW
            )
    with pytest.raises(L.LifecycleInputError):
        L.generate_request_package(
            evidence_root=root,
            out_dir=root / "r7-evidence/r7-sf1c-wave21-request-bad",
            synthetic_fixture="true",
            now_utc=NOW,
        )

    intake_path = paths.review_intake
    original = intake_path.read_bytes()
    intake = json.loads(original)
    intake["approval_phase_started"] = "false"
    _write_json(intake_path, intake)
    with pytest.raises(EXPECTED_ERRORS):
        L.build_lifecycle_report(evidence_root=root, synthetic_fixture=True, now_utc=NOW)
    intake_path.write_bytes(original)
    intake = json.loads(original)
    intake["supporting_evidence"][0]["sha256"] = "0" * 64
    _write_json(intake_path, intake)
    with pytest.raises(EXPECTED_ERRORS):
        L.build_lifecycle_report(evidence_root=root, synthetic_fixture=True, now_utc=NOW)
    intake_path.write_bytes(original)
    assert L.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )["all_generation_conditions_met"] is True


def test_external_stage_rejects_missing_deferred_and_tampered_evidence(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root, paths = fixture["root"], fixture["paths"]
    absent = root / "absent-manifest.json"
    missing = A.verify_external_evidence(
        root,
        absent,
        data_contract=fixture["data_contract"],
        closure_criteria=fixture["closure_criteria"],
        expected_scope=A.SYNTHETIC_EVIDENCE_SCOPE,
        expected_binding=fixture["binding"],
        now_utc=NOW,
    )
    assert missing["met"] is False
    assert "MISSING" in missing["status"]
    assert missing["required_finding_ids"] == list(A.PRE_APPROVAL_FINDING_IDS)
    assert missing["deferred_finding_ids"] == list(A.DEFERRED_FINDING_IDS)
    assert all(
        item["reported_as_pass"] is False and item["reported_as_closed"] is False
        for item in missing["deferred_items"]
    )

    with pytest.raises(Exception):
        A.build_synthetic_fixture(
            root / "deferral-error-fixture",
            data_contract=fixture["data_contract"],
            closure_criteria=fixture["closure_criteria"],
            expected_binding=fixture["binding"],
            now_utc=NOW,
            deferred_finding_ids=("UNKNOWN-FINDING",),
        )

    subset = _verify_a(fixture, deferred_finding_ids=("WORKER-REQUEST-001",))
    assert subset["met"] is True
    bad_deferred = _verify_a(fixture, deferred_finding_ids=("CTX-SCHEMA-001",))
    assert bad_deferred["met"] is False

    scope_bad = _verify_a(fixture, expected_scope=A.REAL_EVIDENCE_SCOPE)
    assert scope_bad["met"] is False
    binding_bad = _verify_a(fixture, expected_binding={**fixture["binding"], "target_id": "other"})
    assert binding_bad["met"] is False

    record_path = next((root / "evidence").glob("CTX-SCHEMA-001/*.json"))
    original_record = record_path.read_bytes()
    record_path.write_bytes(original_record + b" ")
    tampered = _verify_a(fixture)
    assert tampered["met"] is False
    assert tampered["hash_verified"] is False
    record_path.write_bytes(original_record)

    _add_deferred_record(fixture, "WORKER-REQUEST-001")
    deferred = _verify_a(fixture)
    assert deferred["met"] is False
    assert deferred["status"] == "EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH"
    assert deferred["required_finding_ids"] == list(A.PRE_APPROVAL_FINDING_IDS)
    assert deferred["deferred_finding_ids"] == list(A.DEFERRED_FINDING_IDS)

    fixture2 = _make_fixture(tmp_path / "main-deferred")
    _add_deferred_record(fixture2, "PRODUCT-INTEGRATION-001")
    report = L.build_lifecycle_report(
        evidence_root=fixture2["root"], synthetic_fixture=True, now_utc=NOW
    )
    assert report["all_generation_conditions_met"] is False
    assert report["g6_validation"]["met"] is False
    assert report["g6_validation"]["external_evidence_status"] != "EXTERNAL_EVIDENCE_VALID"
    assert report["g6_validation"]["phase_boundaries"]["post_execution_evidence_cannot_satisfy_g6_before_approval"] is True
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False


def test_runtime_stage_preserves_historical_items_and_rejects_mutations(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root, paths = fixture["root"], fixture["paths"]
    positive = _verify_b(fixture)
    assert positive["met"] is True
    assert positive["status"] == B.STATUS_VERIFIED
    assert positive["historical_item_ids"] == list(B.HISTORICAL_ITEM_IDS)
    assert len(positive["historical_items"]) == 9
    assert all(item["historical_open"] is True for item in positive["historical_items"])
    assert all(component["status"] == B.COMPONENT_PASS for component in positive["required_pre_approval_components"])
    assert all(
        component["status"] not in ("PASS", "CLOSED")
        for component in positive["deferred_components"]
    )
    assert positive["expected_scope"] == B.SYNTHETIC_EVIDENCE_SCOPE
    assert positive["evaluator_cumulative_calls"] == 104

    absent = root / "absent-runtime-file.json"
    missing = B.verify_pre_approval_runtime_closure(
        root,
        readiness_path=paths.runtime_readiness,
        verification_path=absent,
        mapping_path=root / "absent-runtime-mapping.json",
        expected_scope=B.SYNTHETIC_EVIDENCE_SCOPE,
        expected_binding=fixture["binding"],
        now_utc=NOW,
    )
    assert missing["met"] is False
    assert missing["status"] == B.STATUS_MISSING_EVIDENCE
    assert missing["historical_item_ids"] == list(B.HISTORICAL_ITEM_IDS)
    assert missing["errors"] == []

    readiness_before = paths.runtime_readiness.read_bytes()
    tampered_readiness = root / "tampered-readiness.json"
    doc = json.loads(readiness_before)
    doc["tamper"] = True
    _write_json(tampered_readiness, doc)
    bad_readiness = _verify_b(fixture, readiness=tampered_readiness)
    assert bad_readiness["met"] is False
    assert bad_readiness["status"] == B.STATUS_HISTORICAL_INVALID
    assert paths.runtime_readiness.read_bytes() == readiness_before

    base_verification = _read_json(paths.runtime_verification)
    base_mapping = _read_json(paths.runtime_closure_mapping)
    original_bytes = (
        paths.runtime_verification.read_bytes(),
        paths.runtime_closure_mapping.read_bytes(),
    )

    def run_mutation(mutator: Any, *, recompute_mapping_sha: bool = True) -> dict[str, Any]:
        verification = copy.deepcopy(base_verification)
        mapping = copy.deepcopy(base_mapping)
        mutator(verification, mapping)
        _write_b_docs(
            paths,
            verification,
            mapping,
            recompute_mapping_sha=recompute_mapping_sha,
        )
        return _verify_b(fixture)

    mutations: list[tuple[str, Any]] = []

    def m_wave(doc: dict[str, Any], _mapping: dict[str, Any]) -> None:
        doc["wave"] = 22

    mutations.append(("wave", m_wave))

    def m_schema(doc: dict[str, Any], _mapping: dict[str, Any]) -> None:
        doc["schema"] = "r7-sf1c-wave21-runtime-stage-verification/9.9.9"

    mutations.append(("schema", m_schema))

    def m_budget(doc: dict[str, Any], _mapping: dict[str, Any]) -> None:
        doc["evaluator_cumulative_calls"] = 105

    mutations.append(("budget", m_budget))

    def m_budget_string(doc: dict[str, Any], _mapping: dict[str, Any]) -> None:
        doc["evaluator_cumulative_calls"] = "104"

    mutations.append(("budget_string", m_budget_string))

    def m_statement(doc: dict[str, Any], _mapping: dict[str, Any]) -> None:
        doc["no_execution_statement"] = False

    mutations.append(("statement", m_statement))

    def m_missing_item(doc: dict[str, Any], mapping: dict[str, Any]) -> None:
        doc["items"].pop(0)
        mapping["items"].pop(0)

    mutations.append(("missing_item", m_missing_item))

    def m_duplicate_item(doc: dict[str, Any], mapping: dict[str, Any]) -> None:
        duplicate = copy.deepcopy(doc["items"][0])
        doc["items"].append(copy.deepcopy(duplicate))
        mapping["items"].append(copy.deepcopy(duplicate))

    mutations.append(("duplicate_item", m_duplicate_item))

    def m_unknown_item(doc: dict[str, Any], mapping: dict[str, Any]) -> None:
        doc["items"][0]["item_id"] = "UNKNOWN-ITEM"
        mapping["items"][0]["item_id"] = "UNKNOWN-ITEM"

    mutations.append(("unknown_item", m_unknown_item))

    def m_required_fail(doc: dict[str, Any], _mapping: dict[str, Any]) -> None:
        for item in doc["items"]:
            for component in item["components"]:
                if component["required_for_pre_approval"]:
                    component["status"] = B.COMPONENT_FAIL
                    return

    mutations.append(("required_fail", m_required_fail))

    def m_deferred_pass(doc: dict[str, Any], _mapping: dict[str, Any]) -> None:
        for item in doc["items"]:
            for component in item["components"]:
                if not component["required_for_pre_approval"]:
                    component["status"] = B.COMPONENT_PASS
                    return

    mutations.append(("deferred_pass", m_deferred_pass))

    def m_required_phase(doc: dict[str, Any], _mapping: dict[str, Any]) -> None:
        for item in doc["items"]:
            for component in item["components"]:
                if component["required_for_pre_approval"]:
                    component["phase"] = B.STAGE_POST_REQUEST_APPROVAL
                    return

    mutations.append(("required_phase", m_required_phase))

    def m_required_bool(doc: dict[str, Any], _mapping: dict[str, Any]) -> None:
        for item in doc["items"]:
            for component in item["components"]:
                if component["required_for_pre_approval"]:
                    component["required_for_pre_approval"] = 1
                    return

    mutations.append(("required_bool", m_required_bool))

    def m_item_kind(doc: dict[str, Any], mapping: dict[str, Any]) -> None:
        doc["items"][0]["item_kind"] = "WRONG_KIND"
        mapping["items"][0]["item_kind"] = "WRONG_KIND"

    mutations.append(("item_kind", m_item_kind))

    def m_binding(doc: dict[str, Any], mapping: dict[str, Any]) -> None:
        doc["target_binding"]["target_id"] = "other-target"
        mapping["target_binding"]["target_id"] = "other-target"

    mutations.append(("binding", m_binding))

    def m_mapping_item(doc: dict[str, Any], mapping: dict[str, Any]) -> None:
        mapping["items"].pop(0)

    mutations.append(("mapping_item", m_mapping_item))

    def m_mapping_status(doc: dict[str, Any], mapping: dict[str, Any]) -> None:
        for item in mapping["items"]:
            for component in item["components"]:
                if not component["required_for_pre_approval"]:
                    component["status"] = B.COMPONENT_PASS
                    return
        raise AssertionError("fixture has no deferred component to mutate")

    mutations.append(("mapping_status", m_mapping_status))

    for name, mutator in mutations:
        result = run_mutation(mutator)
        assert result["met"] is False, name
        assert result["status"] != B.STATUS_VERIFIED, name
        assert result["semantic_verified"] is False, name

    verification_bytes = paths.runtime_verification.read_bytes()
    mapping = _read_json(paths.runtime_closure_mapping)
    mapping["verification_sha256"] = "0" * 64
    mapping_path = paths.runtime_closure_mapping
    _write_json(mapping_path, mapping)
    mismatch = _verify_b(fixture)
    assert mismatch["met"] is False
    assert mismatch["hash_verified"] is False
    assert paths.runtime_verification.read_bytes() == verification_bytes

    paths.runtime_verification.write_bytes(original_bytes[0])
    paths.runtime_closure_mapping.write_bytes(original_bytes[1])
    assert _verify_b(fixture)["met"] is True


def test_runtime_wave_field_is_required_and_strictly_integer_21(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    paths = fixture["paths"]
    verification = _read_json(paths.runtime_verification)
    mapping = _read_json(paths.runtime_closure_mapping)
    original = (paths.runtime_verification.read_bytes(), paths.runtime_closure_mapping.read_bytes())

    missing_wave_v = copy.deepcopy(verification)
    missing_wave_v.pop("wave", None)
    missing_wave_m = copy.deepcopy(mapping)
    missing_wave_m.pop("wave", None)
    _write_b_docs(paths, missing_wave_v, missing_wave_m)
    missing_result = _verify_b(fixture)
    assert missing_result["met"] is False, "missing wave must fail closed"
    assert missing_result["semantic_verified"] is False

    paths.runtime_verification.write_bytes(original[0])
    paths.runtime_closure_mapping.write_bytes(original[1])
    string_wave_v = copy.deepcopy(verification)
    string_wave_v["wave"] = "21"
    string_wave_m = copy.deepcopy(mapping)
    string_wave_m["wave"] = "21"
    _write_b_docs(paths, string_wave_v, string_wave_m)
    string_result = _verify_b(fixture)
    assert string_result["met"] is False, "string wave must fail closed"
    assert string_result["semantic_verified"] is False

    paths.runtime_verification.write_bytes(original[0])
    paths.runtime_closure_mapping.write_bytes(original[1])


def test_request_package_condition_and_binding_tamper_fails_closed(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root = fixture["root"]
    request_dir = root / "r7-evidence/r7-sf1c-wave21-request"
    L.generate_request_package(
        evidence_root=root,
        out_dir=request_dir,
        synthetic_fixture=True,
        now_utc=NOW,
    )
    valid = _read_json(request_dir / "request-package.json")
    valid_bytes = (request_dir / "request-package.json").read_bytes()

    def mutate_and_write(mutator: Any) -> None:
        package = copy.deepcopy(valid)
        mutator(package)
        _write_package_bytes(request_dir, root, package)

    def expect_rejected(label: str, mutator: Any) -> None:
        mutate_and_write(mutator)
        with pytest.raises(L.LifecycleInputError):
            L._validate_request_package(
                request_dir, root, synthetic_fixture=True, now_utc=NOW
            )
        with pytest.raises(L.LifecycleInputError):
            L.build_lifecycle_report(
                evidence_root=root,
                synthetic_fixture=True,
                request_package_dir=request_dir,
                now_utc=NOW,
            )
        assert label

    def condition_missing(p: dict[str, Any]) -> None:
        p["generation_conditions"].pop()

    def condition_duplicate(p: dict[str, Any]) -> None:
        p["generation_conditions"].append(copy.deepcopy(p["generation_conditions"][0]))

    def condition_unknown(p: dict[str, Any]) -> None:
        p["generation_conditions"][0]["id"] = "G7_UNKNOWN"

    def condition_met_false(p: dict[str, Any]) -> None:
        p["generation_conditions"][0]["met"] = False

    def condition_met_string(p: dict[str, Any]) -> None:
        p["generation_conditions"][0]["met"] = "true"

    def condition_extra_key(p: dict[str, Any]) -> None:
        p["generation_conditions"][0]["extra"] = True

    def condition_evidence_sha(p: dict[str, Any]) -> None:
        p["generation_conditions"][0]["evidence_sha256"] = "0" * 64

    def condition_status(p: dict[str, Any]) -> None:
        p["generation_conditions"][0]["status"] = "WRONG"

    def status_approved(p: dict[str, Any]) -> None:
        p["status"] = "APPROVED"

    def approval_issued(p: dict[str, Any]) -> None:
        p["approval_issued"] = True

    def execution_authorized(p: dict[str, Any]) -> None:
        p["execution_authorized"] = True

    def synthetic_type(p: dict[str, Any]) -> None:
        p["synthetic_only"] = "true"

    def single_use(p: dict[str, Any]) -> None:
        p["single_use"] = False

    def contract_approval(p: dict[str, Any]) -> None:
        p["request_contract"]["approval_issued"] = True

    def contract_schema(p: dict[str, Any]) -> None:
        p["request_contract"]["schema"] = "other-contract"

    def report_schema(p: dict[str, Any]) -> None:
        p["generation_report_schema"] = "other-report"

    def generated_by(p: dict[str, Any]) -> None:
        p["generated_by"] = "user"

    def no_execution(p: dict[str, Any]) -> None:
        p["no_execution_statement"] = ""

    def source_pin(p: dict[str, Any]) -> None:
        if isinstance(p["source_pins"], dict):
            if "paths" in p["source_pins"]:
                p["source_pins"]["paths"][0]["sha256"] = "0" * 64
            else:
                p["source_pins"]["tampered"] = True
        else:
            p["source_pins"] = {"tampered": True}

    def contract_extra(p: dict[str, Any]) -> None:
        if isinstance(p["contracts"], dict):
            p["contracts"]["tampered"] = True
        else:
            p["contracts"] = {"tampered": True}

    def input_missing(p: dict[str, Any]) -> None:
        p["inputs"].pop(next(iter(p["inputs"])))

    def bound_budget(p: dict[str, Any]) -> None:
        p["bound_values"]["cumulative_evaluator_calls"] = 105

    def bound_scope(p: dict[str, Any]) -> None:
        p["bound_values"]["approval_scope"]["single_use"] = False

    def approval_binding(p: dict[str, Any]) -> None:
        p["approval_bindings_required"]["approver"] = "anonymous"

    def independence_flag(p: dict[str, Any]) -> None:
        p["wave14_independence"]["wave14_package_after_generation_verified"] = False

    def phase_boundary(p: dict[str, Any]) -> None:
        p["phase_boundaries"]["circular_dependency_introduced"] = True

    def target_id(p: dict[str, Any]) -> None:
        p["target_id"] = "other-target"

    def candidate_ids(p: dict[str, Any]) -> None:
        p["candidate_ids"] = list(p["candidate_ids"][:-1])

    cases = [
        ("condition_missing", condition_missing),
        ("condition_duplicate", condition_duplicate),
        ("condition_unknown", condition_unknown),
        ("condition_met_false", condition_met_false),
        ("condition_met_string", condition_met_string),
        ("condition_extra_key", condition_extra_key),
        ("condition_evidence_sha", condition_evidence_sha),
        ("condition_status", condition_status),
        ("status_approved", status_approved),
        ("approval_issued", approval_issued),
        ("execution_authorized", execution_authorized),
        ("synthetic_type", synthetic_type),
        ("single_use", single_use),
        ("contract_approval", contract_approval),
        ("contract_schema", contract_schema),
        ("report_schema", report_schema),
        ("generated_by", generated_by),
        ("no_execution", no_execution),
        ("source_pin", source_pin),
        ("contract_extra", contract_extra),
        ("input_missing", input_missing),
        ("bound_budget", bound_budget),
        ("bound_scope", bound_scope),
        ("approval_binding", approval_binding),
        ("independence_flag", independence_flag),
        ("phase_boundary", phase_boundary),
        ("target_id", target_id),
        ("candidate_ids", candidate_ids),
    ]
    for label, mutator in cases:
        expect_rejected(label, mutator)
        (request_dir / "request-package.json").write_bytes(valid_bytes)
        _seal_package(root, request_dir)

    extra = request_dir / "extra.txt"
    extra.write_text("unexpected\n", encoding="utf-8")
    _seal_package(root, request_dir)
    with pytest.raises(L.LifecycleInputError):
        L._validate_request_package(request_dir, root, synthetic_fixture=True, now_utc=NOW)
    extra.unlink()
    (request_dir / "no-execution-statement.md").unlink()
    with pytest.raises(L.LifecycleInputError):
        L._validate_request_package(request_dir, root, synthetic_fixture=True, now_utc=NOW)


def test_generation_rejects_historical_overlap_nonempty_and_outside_paths(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root = fixture["root"]
    root_evidence = root / "r7-evidence"
    root_evidence.mkdir(parents=True, exist_ok=True)
    for name in (
        "r7-wave19-agent-a-closure-criteria",
        "r7-wave16-agent-c-independent-qa",
    ):
        (root_evidence / name).mkdir(parents=True, exist_ok=True)

    cases = [
        (root / L.WAVE14_PACKAGE_REL / "new-request", "WAVE14_ISOLATION"),
        (root / L.HISTORICAL_WAVE19_REQUEST_REL / "new-request", "WAVE19_ISOLATION"),
        (root / L.HISTORICAL_WAVE20_REQUEST_REL / "new-request", "WAVE20_ISOLATION"),
        (
            root_evidence / "r7-wave19-agent-a-closure-criteria" / "new-request",
            "HISTORICAL_EVIDENCE_ISOLATION",
        ),
        (
            root_evidence / "r7-wave16-agent-c-independent-qa" / "new-request",
            "HISTORICAL_EVIDENCE_ISOLATION",
        ),
        (tmp_path / "outside-request", "OUTPUT_PATH"),
    ]
    for out_dir, code in cases:
        with pytest.raises(L.RequestGenerationBlocked) as exc:
            L.generate_request_package(
                evidence_root=root,
                out_dir=out_dir,
                synthetic_fixture=True,
                now_utc=NOW,
            )
        assert code in exc.value.blocked_by, (code, exc.value.blocked_by)
        assert not (out_dir / "request-package.json").exists()

    symlink_out = tmp_path / "outside-target"
    symlink_out.mkdir()
    link = root / "r7-evidence/r7-wave21-outside-link"
    link.symlink_to(symlink_out, target_is_directory=True)
    with pytest.raises(L.RequestGenerationBlocked) as exc:
        L.generate_request_package(
            evidence_root=root,
            out_dir=link,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert "OUTPUT_PATH" in exc.value.blocked_by
    assert not (symlink_out / "request-package.json").exists()

    historical_target = root_evidence / "r7-wave19-agent-a-closure-criteria"
    symlink_historical = root / "r7-evidence/r7-wave21-historical-link"
    symlink_historical.symlink_to(historical_target, target_is_directory=True)
    with pytest.raises(L.RequestGenerationBlocked) as exc:
        L.generate_request_package(
            evidence_root=root,
            out_dir=symlink_historical,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert "HISTORICAL_EVIDENCE_ISOLATION" in exc.value.blocked_by
    assert not (historical_target / "request-package.json").exists()

    nonempty = root_evidence / "r7-sf1c-wave21-request"
    nonempty.mkdir(parents=True, exist_ok=True)
    (nonempty / "existing.txt").write_text("keep\n", encoding="utf-8")
    with pytest.raises(L.RequestGenerationBlocked) as exc:
        L.generate_request_package(
            evidence_root=root,
            out_dir=nonempty,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert "OUTPUT_NOT_EMPTY" in exc.value.blocked_by
    assert not (nonempty / "request-package.json").exists()
    assert (nonempty / "existing.txt").read_text(encoding="utf-8") == "keep\n"


def test_package_relocated_inside_historical_evidence_is_rejected(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    root = fixture["root"]
    src = root / "r7-evidence/r7-sf1c-wave21-request"
    L.generate_request_package(
        evidence_root=root,
        out_dir=src,
        synthetic_fixture=True,
        now_utc=NOW,
    )
    dst = root / "r7-evidence/r7-wave19-agent-a-closure-criteria/relocated-request"
    shutil.copytree(src, dst)
    prefix = src.relative_to(root).as_posix()
    new_prefix = dst.relative_to(root).as_posix()
    manifest_path = dst / "FILE-SHA.tsv"
    lines = manifest_path.read_text(encoding="utf-8").splitlines()
    rewritten = [lines[0]]
    for line in lines[1:]:
        sha, size, rel = line.split("\t")
        assert rel.startswith(prefix)
        rewritten.append(f"{sha}\t{size}\t{new_prefix}{rel[len(prefix):]}")
    manifest_path.write_text("\n".join(rewritten) + "\n", encoding="utf-8")
    with pytest.raises(L.LifecycleInputError):
        L._validate_request_package(dst, root, synthetic_fixture=True, now_utc=NOW)
