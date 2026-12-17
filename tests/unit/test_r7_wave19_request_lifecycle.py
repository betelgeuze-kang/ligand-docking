"""Wave 19 SF-1C request lifecycle tests.

These tests exercise static lifecycle and synthetic request-generation controls only.
They never perform a scorer call, worker call, native call, or molecular calculation.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from tools.r7 import sf1c_wave19_request_lifecycle as lifecycle

ROOT = Path(__file__).resolve().parents[2]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_file(root: Path, rel_path: str) -> Path:
    source = ROOT / rel_path
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def _make_fixture(tmp_path: Path) -> Path:
    """Build a self-contained, outside-repo synthetic evidence root."""

    root = (tmp_path / "wave19-fixture").resolve()
    if root.is_relative_to(ROOT.resolve()):
        raise AssertionError("test fixture must be outside the real repository")

    # Frozen Wave 14 package and its Wave 16 stale revalidation.
    shutil.copytree(ROOT / lifecycle.WAVE14_PACKAGE_REL, root / lifecycle.WAVE14_PACKAGE_REL)
    _copy_file(root, lifecycle.WAVE16_REVALIDATION_REL)

    # Review intake and its required Wave 18 supporting evidence.
    _copy_file(root, lifecycle.REVIEW_INTAKE_REL)
    for rel_path in (
        lifecycle.WAVE18_B_VERIFICATION_REL,
        lifecycle.WAVE18_MAIN_MANIFEST_REL,
        lifecycle.WAVE18_A_AUDIT_REPORT_REL,
    ):
        _copy_file(root, rel_path)

    # Latest Wave 18 data contract and Wave 19 closure criteria.
    _copy_file(root, lifecycle.DATA_CONTRACT_REL)
    _copy_file(root, lifecycle.CLOSURE_CRITERIA_REL)
    _copy_file(root, lifecycle.RUNTIME_READINESS_REL)

    closure = lifecycle._load_json(root / lifecycle.CLOSURE_CRITERIA_REL, "fixture closure criteria")
    closure_items = lifecycle._strict_list(closure["items"], "closure.items")

    evidence_dir = root / "r7-evidence/r7-wave19-external-evidence"
    (evidence_dir / "evidence").mkdir(parents=True, exist_ok=True)
    manifest_items = []
    for item in sorted(closure_items, key=lambda value: value["finding_id"]):
        finding_id = item["finding_id"]
        entries = []
        for evidence_class in sorted(item["required_classes"]):
            evidence_path = evidence_dir / "evidence" / finding_id / f"{evidence_class}.txt"
            evidence_path.parent.mkdir(parents=True, exist_ok=True)
            evidence_path.write_text(
                f"SYNTHETIC_TEST_FIXTURE only: {finding_id} {evidence_class}\n",
                encoding="utf-8",
            )
            entries.append(
                {
                    "evidence_class": evidence_class,
                    "path": evidence_path.relative_to(root).as_posix(),
                    "sha256": _sha256(evidence_path),
                }
            )
        manifest_items.append(
            {
                "finding_id": finding_id,
                "approval_scopes": ["SYNTHETIC_TEST_FIXTURE_NO_REAL_APPROVAL"],
                "evidence": entries,
            }
        )
    manifest = {
        "schema": lifecycle.EXTERNAL_EVIDENCE_SCHEMA,
        "evidence_scope": lifecycle.EXTERNAL_SYNTHETIC_SCOPE,
        "items": manifest_items,
    }
    (evidence_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    parameters = {
        "schema": lifecycle.REQUEST_PARAMETERS_SCHEMA,
        "evidence_scope": lifecycle.SYNTHETIC_EVIDENCE_SCOPE,
        "target_id": lifecycle.WAVE14_TARGET_ID,
        "candidate_ids": list(lifecycle.WAVE14_CANDIDATE_IDS),
        "planned_command": [
            "python3",
            "-m",
            "betelgeuze_engine_v2.docking.external_real_scorer_entry",
            "--synthetic-fixture-only",
        ],
        "ledger_root": "r7-evidence/r7-wave19-synthetic-ledger",
        "approval_binding_store_identity": {
            "store_kind": "production",
            "store_id": "synthetic-fixture-store",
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
    params_path = root / lifecycle.REQUEST_PARAMETERS_REL
    params_path.parent.mkdir(parents=True, exist_ok=True)
    params_path.write_text(
        json.dumps(parameters, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return root


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _resign_package_manifest(root: Path, package_dir: Path) -> None:
    manifest_path = package_dir / "FILE-SHA.tsv"
    rows = [line for line in manifest_path.read_text(encoding="utf-8").splitlines() if line]
    entries = {}
    for line in rows[1:]:
        digest, size, rel_path = line.split("	")
        entries[rel_path] = (digest, int(size))
    package_path = package_dir / "request-package.json"
    rel_path = package_path.resolve().relative_to(root.resolve()).as_posix()
    entries[rel_path] = (_sha256(package_path), package_path.stat().st_size)
    lines = ["sha256\tbytes\tpath"]
    for path, (digest, size) in sorted(entries.items()):
        lines.append(f"{digest}\t{size}\t{path}")
    manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _refresh_intake_hash(root: Path, rel_path: str) -> None:
    intake_path = root / lifecycle.REVIEW_INTAKE_REL
    intake = _read_json(intake_path)
    for entry in intake["supporting_evidence"]:
        if entry["path"] == rel_path:
            entry["sha256"] = _sha256(root / rel_path)
            break
    else:
        raise AssertionError(f"supporting evidence entry not found: {rel_path}")
    _write_json(intake_path, intake)


def test_real_repo_state_is_draft_blocked_with_g6_only_unmet() -> None:
    report = lifecycle.build_lifecycle_report()

    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["all_generation_conditions_met"] is False
    conditions = {condition["id"]: condition for condition in report["generation_conditions"]}
    assert conditions["G1_FROZEN_WAVE14_REQUEST_PRESERVED"]["met"] is True
    assert conditions["G2_FROZEN_WAVE14_REQUEST_STALE_NOT_EXECUTABLE"]["met"] is True
    assert conditions["G3_EXECUTION_CONTROLS_FINAL_REVIEW_ACCEPTED"]["met"] is True
    assert conditions["G4_LATEST_DATA_CONTRACT_CLASSIFIED"]["met"] is True
    assert conditions["G5_REMAINING_ITEMS_CLASSIFIED_WITH_NON_SOFTWARE_CLOSURE_CRITERIA"]["met"] is True
    assert conditions["G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"]["met"] is False
    assert report["unmet_generation_condition_ids"] == ["G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"]
    assert report["request_package_exists"] is False
    assert report["request_generator"]["implemented"] is True
    assert report["request_generator"]["status"] == "IMPLEMENTED_BLOCKED_BY_GENERATION_CONDITIONS"
    assert report["approval_phase"]["evaluated"] is False
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    assert report["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert report["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert report["gates"]["production"] == "HOLD"
    assert report["gates"]["cumulative_evaluator_calls"] == 104


def test_real_repo_generation_is_blocked_and_creates_no_request() -> None:
    before = _sha256(ROOT / lifecycle.WAVE14_MANIFEST_REL)
    request_package = ROOT / "r7-evidence/r7-sf1c-wave19-request/request-package.json"
    existed_before = request_package.exists()

    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc_info:
        lifecycle.generate_request_package()

    assert exc_info.value.blocked_by == (
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT",
    )
    assert _sha256(ROOT / lifecycle.WAVE14_MANIFEST_REL) == before
    assert request_package.exists() is existed_before


def test_synthetic_fixture_generates_ready_for_approval_only(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)

    before_manifest = _sha256(root / lifecycle.WAVE14_MANIFEST_REL)
    before_draft = _sha256(root / lifecycle.WAVE14_PACKAGE_REL / "request-draft.json")

    initial = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)
    assert initial["all_generation_conditions_met"] is True
    assert initial["current_state"] == "DRAFT_BLOCKED"
    assert initial["request_package_exists"] is False
    assert initial["approval_phase"]["evaluated"] is False

    generation = lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    assert generation["request_package_status"] == "READY_FOR_APPROVAL"
    assert generation["execution_authorized"] is False
    assert generation["approval_issued"] is False
    assert generation["synthetic_only"] is True

    package_dir = root / "r7-evidence/r7-sf1c-wave19-request"
    package = _read_json(package_dir / "request-package.json")
    assert package["schema"] == lifecycle.REQUEST_SCHEMA
    assert package["status"] == "READY_FOR_APPROVAL"
    assert package["single_use"] is True
    assert package["execution_authorized"] is False
    assert package["approval_issued"] is False
    assert package["contracts"] == lifecycle._live_contracts()
    assert package["wave14_independence"]["output_dir_isolated_from_wave14"] is True
    assert package["wave14_independence"]["new_request_contract_differs_from_wave14"] is True

    validation = lifecycle._validate_request_package(package_dir, root, synthetic_fixture=True)
    assert validation["request_package_status"] == "READY_FOR_APPROVAL"
    assert validation["execution_authorized"] is False
    assert validation["approval_issued"] is False

    after_manifest = _sha256(root / lifecycle.WAVE14_MANIFEST_REL)
    after_draft = _sha256(root / lifecycle.WAVE14_PACKAGE_REL / "request-draft.json")
    assert after_manifest == before_manifest
    assert after_draft == before_draft

    post = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)
    assert post["current_state"] == "READY_FOR_APPROVAL"
    assert post["request_package_exists"] is True
    assert post["request_generator"]["emits_status_only"] == "READY_FOR_APPROVAL"
    assert post["request_generator"]["approval_granting"] is False
    assert post["request_generator"]["execution_authorized"] is False
    assert post["approval_phase"]["evaluated"] is False
    assert post["approval_phase"]["approval_issued"] is False
    assert post["approval_phase"]["execution_authorized"] is False
    assert post["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert post["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert post["gates"]["production"] == "HOLD"
    assert post["gates"]["cumulative_evaluator_calls"] == 104
    assert all(
        condition["evaluated"] is False and condition["met"] is False
        for condition in post["approval_phase"]["conditions"]
    )


def test_missing_external_evidence_blocks_generation(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    (root / lifecycle.EXTERNAL_EVIDENCE_REL).unlink()

    report = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)
    conditions = {condition["id"]: condition for condition in report["generation_conditions"]}
    assert conditions["G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"]["met"] is False
    assert report["all_generation_conditions_met"] is False
    assert report["current_state"] == "DRAFT_BLOCKED"

    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc_info:
        lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    assert exc_info.value.blocked_by == (
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT",
    )
    assert not (root / "r7-evidence/r7-sf1c-wave19-request/request-package.json").exists()


def test_missing_request_parameters_is_an_explicit_generation_block(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    (root / lifecycle.REQUEST_PARAMETERS_REL).unlink()

    report = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)
    assert report["all_generation_conditions_met"] is True
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["request_generator"]["implemented"] is True
    assert report["request_generator"]["status"] == "IMPLEMENTED_BLOCKED_BY_REQUEST_PARAMETERS"
    assert "REQUEST_PARAMETERS_MISSING" in report["request_generator"]["blocked_by"]
    assert report["request_package_exists"] is False

    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc_info:
        lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    assert exc_info.value.blocked_by == ("REQUEST_PARAMETERS_MISSING",)
    assert not (root / "r7-evidence/r7-sf1c-wave19-request/request-package.json").exists()


def test_string_boolean_in_review_intake_is_rejected(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    path = root / lifecycle.REVIEW_INTAKE_REL
    intake = _read_json(path)
    intake["approval_phase_started"] = "false"
    _write_json(path, intake)

    with pytest.raises(lifecycle.LifecycleInputError, match="expected JSON boolean"):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)


def test_string_boolean_in_closure_criteria_is_rejected(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    path = root / lifecycle.CLOSURE_CRITERIA_REL
    closure = _read_json(path)
    closure["items"][0]["can_close_synthetic_only"] = "false"
    _write_json(path, closure)

    with pytest.raises(lifecycle.LifecycleInputError, match="expected JSON boolean"):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)


def test_missing_top_level_boolean_is_rejected(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    path = root / lifecycle.REVIEW_INTAKE_REL
    intake = _read_json(path)
    del intake["execution_authorized"]
    _write_json(path, intake)

    with pytest.raises(lifecycle.LifecycleInputError):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)


def test_duplicate_json_keys_are_rejected(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    path = root / lifecycle.REVIEW_INTAKE_REL
    raw = path.read_text(encoding="utf-8")
    assert raw.endswith("}\n")
    path.write_text(
        raw[:-2]
        + ',\n  "verdict": "ACCEPTED_FOR_SYNTHETIC_SCOPE"\n}\n',
        encoding="utf-8",
    )

    with pytest.raises(lifecycle.LifecycleInputError, match="duplicate JSON key"):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)


def test_schema_suffix_and_bad_top_level_shape_are_rejected(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    path = root / lifecycle.REVIEW_INTAKE_REL
    intake = _read_json(path)
    intake["schema"] = lifecycle.REVIEW_INTAKE_SCHEMA + "/evil"
    _write_json(path, intake)

    with pytest.raises(lifecycle.LifecycleInputError, match="schema mismatch"):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)

    _write_json(path, ["not", "a", "mapping"])
    with pytest.raises(lifecycle.LifecycleInputError):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)


def test_data_contract_required_class_tamper_is_rejected(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    path = root / lifecycle.DATA_CONTRACT_REL
    report = _read_json(path)
    report["classification"]["finding_classes"]["CTX-SCHEMA-001"]["required_classes"].remove(
        "RUNTIME_REQUIRED"
    )
    _write_json(path, report)
    _refresh_intake_hash(root, lifecycle.DATA_CONTRACT_REL)

    with pytest.raises(lifecycle.LifecycleInputError, match="required classes"):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)


def test_external_evidence_missing_required_class_is_rejected(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    path = root / lifecycle.EXTERNAL_EVIDENCE_REL
    manifest = _read_json(path)
    manifest["items"][0]["evidence"].pop(0)
    _write_json(path, manifest)

    with pytest.raises(lifecycle.LifecycleInputError, match="does not cover required classes"):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)


def test_external_evidence_hash_tamper_is_rejected(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    path = root / lifecycle.EXTERNAL_EVIDENCE_REL
    manifest = _read_json(path)
    manifest["items"][0]["evidence"][0]["sha256"] = "0" * 64
    _write_json(path, manifest)

    with pytest.raises(lifecycle.LifecycleInputError, match="sha256 mismatch"):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)


def test_generation_refuses_non_empty_output_and_wave14_overlap(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)

    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc_info:
        lifecycle.generate_request_package(
            evidence_root=root,
            out_dir=root / lifecycle.WAVE14_PACKAGE_REL / "nested",
            synthetic_fixture=True,
        )
    assert exc_info.value.blocked_by == ("WAVE14_ISOLATION",)

    lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc_info:
        lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    assert exc_info.value.blocked_by == ("OUTPUT_NOT_EMPTY",)


def test_request_package_reusing_wave14_schema_is_rejected(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    package_dir = root / "r7-evidence/r7-sf1c-wave19-request"
    package = _read_json(package_dir / "request-package.json")
    package["schema"] = lifecycle.WAVE14_SCHEMA
    _write_json(package_dir / "request-package.json", package)

    with pytest.raises(lifecycle.RequestIndependenceError, match="schema mismatch"):
        lifecycle._validate_request_package(package_dir, root, synthetic_fixture=True)


def test_write_evidence_writes_complete_manifest_without_creating_request(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    report = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)
    out_dir = root / "r7-evidence/r7-sf1c-wave19-request-lifecycle-test-output"

    result = lifecycle.write_evidence(report, out_dir=out_dir, evidence_root=root)
    assert result["ok"] is True
    assert (out_dir / "lifecycle-report.json").is_file()
    assert (out_dir / "generation-conditions.tsv").is_file()
    assert (out_dir / "approval-conditions.tsv").is_file()
    assert (out_dir / "external-dependencies.tsv").is_file()
    assert (out_dir / "transition-matrix.tsv").is_file()
    assert (out_dir / "generator-status.json").is_file()
    assert (out_dir / "FILE-SHA.tsv").is_file()
    assert not (root / "r7-evidence/r7-sf1c-wave19-request/request-package.json").exists()

    manifest_path = out_dir / "FILE-SHA.tsv"
    lines = [line for line in manifest_path.read_text(encoding="utf-8").splitlines() if line]
    assert lines[0] == "sha256\tbytes\tpath"
    entries = {}
    for line in lines[1:]:
        digest, size, rel_path = line.split("\t")
        entries[rel_path] = (digest, int(size))
        file_path = root / rel_path
        assert file_path.is_file()
        assert hashlib.sha256(file_path.read_bytes()).hexdigest() == digest
        assert file_path.stat().st_size == int(size)
    assert entries


def test_synthetic_mode_flag_must_be_a_json_boolean(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    with pytest.raises(lifecycle.LifecycleInputError, match="synthetic_fixture must be a JSON boolean"):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture="false")
    with pytest.raises(lifecycle.LifecycleInputError, match="synthetic_fixture must be a JSON boolean"):
        lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=1)


def test_runtime_readiness_tamper_is_rejected(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    readiness_path = root / lifecycle.RUNTIME_READINESS_REL
    readiness = _read_json(readiness_path)
    readiness["evaluator_cumulative_calls"] = 105
    _write_json(readiness_path, readiness)
    with pytest.raises(lifecycle.LifecycleInputError, match="evaluator accounting mismatch"):
        lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)


def test_request_package_rejects_input_hash_tamper(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    package_dir = root / "r7-evidence/r7-sf1c-wave19-request"
    readiness_path = root / lifecycle.RUNTIME_READINESS_REL
    readiness = _read_json(readiness_path)
    readiness["no_execution_statement"] = readiness["no_execution_statement"] + " tampers"
    _write_json(readiness_path, readiness)
    with pytest.raises(lifecycle.RequestIndependenceError, match="input digest mismatch: wave19_runtime_readiness"):
        lifecycle._validate_request_package(package_dir, root, synthetic_fixture=True)


def test_request_package_rejects_runtime_input_binding_path_tamper(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    package_dir = root / "r7-evidence/r7-sf1c-wave19-request"
    package = _read_json(package_dir / "request-package.json")
    package["inputs"]["wave19_runtime_readiness"]["path"] = "r7-evidence/tampered.json"
    _write_json(package_dir / "request-package.json", package)
    _resign_package_manifest(root, package_dir)
    with pytest.raises(lifecycle.RequestIndependenceError, match="input path mismatch for wave19_runtime_readiness"):
        lifecycle._validate_request_package(package_dir, root, synthetic_fixture=True)


def test_request_package_rejects_approval_binding_weakening(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    package_dir = root / "r7-evidence/r7-sf1c-wave19-request"
    package = _read_json(package_dir / "request-package.json")
    package["approval_bindings_required"]["approval_condition_ids"] = ["A1"]
    package["approval_bindings_required"]["approver"] = "synthetic_fixture"
    _write_json(package_dir / "request-package.json", package)
    _resign_package_manifest(root, package_dir)
    with pytest.raises(lifecycle.RequestIndependenceError, match="approver must be explicit_user_only"):
        lifecycle._validate_request_package(package_dir, root, synthetic_fixture=True)
