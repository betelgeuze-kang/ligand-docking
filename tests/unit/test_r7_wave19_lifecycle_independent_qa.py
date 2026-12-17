"""Wave 19 Agent C independent request-lifecycle QA tests.

All tests are static/synthetic: they only copy frozen JSON/TSV/TXT evidence into
``tmp_path`` and exercise pure-Python lifecycle validation. They never call a
scorer, worker, native extension, CASF, docking code, or any molecular/RDKit
calculation and never create a real execution request.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from pathlib import Path
from typing import Callable

import pytest

from tools.r7 import sf1c_wave19_request_lifecycle as lifecycle

ROOT = Path(__file__).resolve().parents[2]
WAVE19_QA_REL = "r7-evidence/r7-wave19-agent-c-lifecycle-qa"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_file(root: Path, rel_path: str) -> Path:
    target = root / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / rel_path, target)
    return target


def _write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _make_fixture(tmp_path: Path) -> Path:
    """Create a self-contained synthetic evidence root outside the repository."""

    root = (tmp_path / "wave19-c-fixture").resolve()
    if root.is_relative_to(ROOT.resolve()):
        raise AssertionError("synthetic fixture must be outside the repository")
    shutil.copytree(ROOT / lifecycle.WAVE14_PACKAGE_REL, root / lifecycle.WAVE14_PACKAGE_REL)
    for rel_path in (
        lifecycle.WAVE16_REVALIDATION_REL,
        lifecycle.REVIEW_INTAKE_REL,
        lifecycle.WAVE18_B_VERIFICATION_REL,
        lifecycle.WAVE18_MAIN_MANIFEST_REL,
        lifecycle.WAVE18_A_AUDIT_REPORT_REL,
        lifecycle.DATA_CONTRACT_REL,
        lifecycle.CLOSURE_CRITERIA_REL,
        lifecycle.RUNTIME_READINESS_REL,
    ):
        _copy_file(root, rel_path)

    closure = _read_json(root / lifecycle.CLOSURE_CRITERIA_REL)
    evidence_dir = root / "r7-evidence/r7-wave19-external-evidence"
    (evidence_dir / "evidence").mkdir(parents=True, exist_ok=True)
    items = []
    for item in sorted(closure["items"], key=lambda value: value["finding_id"]):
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
        items.append(
            {
                "finding_id": finding_id,
                "approval_scopes": ["SYNTHETIC_TEST_FIXTURE_NO_REAL_APPROVAL"],
                "evidence": entries,
            }
        )
    _write_json(
        evidence_dir / "manifest.json",
        {
            "schema": lifecycle.EXTERNAL_EVIDENCE_SCHEMA,
            "evidence_scope": lifecycle.EXTERNAL_SYNTHETIC_SCOPE,
            "items": items,
        },
    )

    params_path = root / lifecycle.REQUEST_PARAMETERS_REL
    params_path.parent.mkdir(parents=True, exist_ok=True)
    _write_json(
        params_path,
        {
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
        },
    )
    return root


def _generate(root: Path) -> Path:
    lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    return root / lifecycle.DEFAULT_REQUEST_OUT_REL


def _resign_package_manifest(root: Path, package_dir: Path) -> None:
    manifest_path = package_dir / "FILE-SHA.tsv"
    entries = {}
    for line in manifest_path.read_text(encoding="utf-8").splitlines()[1:]:
        digest, size, rel_path = line.split("\t")
        entries[rel_path] = (digest, int(size))
    package_path = package_dir / "request-package.json"
    entries[package_path.relative_to(root).as_posix()] = (
        _sha256(package_path),
        package_path.stat().st_size,
    )
    lines = ["sha256\tbytes\tpath"]
    for rel_path, (digest, size) in sorted(entries.items()):
        lines.append(f"{digest}\t{size}\t{rel_path}")
    manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _accepted_package_tampering(
    root: Path,
    package_dir: Path,
    cases: dict[str, Callable[[dict], None]],
) -> list[str]:
    package_path = package_dir / "request-package.json"
    manifest_path = package_dir / "FILE-SHA.tsv"
    original_package = package_path.read_bytes()
    original_manifest = manifest_path.read_bytes()
    accepted: list[str] = []
    for name, mutate in cases.items():
        try:
            package = _read_json(package_path)
            mutate(package)
            _write_json(package_path, package)
            _resign_package_manifest(root, package_dir)
            try:
                lifecycle.build_lifecycle_report(
                    evidence_root=root,
                    synthetic_fixture=True,
                    request_package_dir=package_dir,
                )
            except lifecycle.LifecycleInputError:
                pass
            except Exception as exc:  # unexpected exception must not be a pass
                accepted.append(f"{name}: unexpected {type(exc).__name__}: {exc}")
            else:
                accepted.append(name)
        finally:
            package_path.write_bytes(original_package)
            manifest_path.write_bytes(original_manifest)
    return accepted


def test_real_repo_report_is_static_draft_blocked_with_g6_only() -> None:
    report = lifecycle.build_lifecycle_report()
    conditions = {item["id"]: item for item in report["generation_conditions"]}
    assert list(conditions) == [
        "G1_FROZEN_WAVE14_REQUEST_PRESERVED",
        "G2_FROZEN_WAVE14_REQUEST_STALE_NOT_EXECUTABLE",
        "G3_EXECUTION_CONTROLS_FINAL_REVIEW_ACCEPTED",
        "G4_LATEST_DATA_CONTRACT_CLASSIFIED",
        "G5_REMAINING_ITEMS_CLASSIFIED_WITH_NON_SOFTWARE_CLOSURE_CRITERIA",
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT",
    ]
    assert all(item["met"] is True for item in list(conditions.values())[:5])
    assert conditions["G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"]["met"] is False
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["all_generation_conditions_met"] is False
    assert report["unmet_generation_condition_ids"] == [
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"
    ]
    assert report["request_package_exists"] is False
    assert report["approval_phase"]["evaluated"] is False
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    assert all(item["evaluated"] is False and item["met"] is False for item in report["approval_phase"]["conditions"])
    assert report["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert report["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert report["gates"]["production"] == "HOLD"
    assert report["gates"]["cumulative_evaluator_calls"] == 104


def test_real_repo_generation_is_blocked_without_creating_request() -> None:
    package_path = ROOT / lifecycle.DEFAULT_REQUEST_OUT_REL / "request-package.json"
    before = _sha256(ROOT / lifecycle.WAVE14_MANIFEST_REL)
    existed_before = package_path.exists()
    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc_info:
        lifecycle.generate_request_package()
    assert exc_info.value.blocked_by == ("G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT",)
    assert package_path.exists() is existed_before
    assert _sha256(ROOT / lifecycle.WAVE14_MANIFEST_REL) == before


def test_synthetic_fixture_generates_ready_for_approval_but_never_approved(tmp_path: Path) -> None:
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
    package_dir = root / lifecycle.DEFAULT_REQUEST_OUT_REL
    package = _read_json(package_dir / "request-package.json")
    assert package["status"] == "READY_FOR_APPROVAL"
    assert package["single_use"] is True
    assert package["execution_authorized"] is False
    assert package["approval_issued"] is False
    assert package["request_contract"] == {
        "schema": lifecycle.REQUEST_SCHEMA,
        "single_use": True,
        "approval_issued": False,
        "execution_authorized": False,
    }
    assert [item["id"] for item in package["generation_conditions"]] == [
        "G1_FROZEN_WAVE14_REQUEST_PRESERVED",
        "G2_FROZEN_WAVE14_REQUEST_STALE_NOT_EXECUTABLE",
        "G3_EXECUTION_CONTROLS_FINAL_REVIEW_ACCEPTED",
        "G4_LATEST_DATA_CONTRACT_CLASSIFIED",
        "G5_REMAINING_ITEMS_CLASSIFIED_WITH_NON_SOFTWARE_CLOSURE_CRITERIA",
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT",
    ]
    assert all(item["met"] is True for item in package["generation_conditions"])
    assert package["bound_values"]["budget"]["cumulative_before"] == 104
    assert package["bound_values"]["budget"]["cumulative_after_if_approved"] == 108
    assert package["bound_values"]["budget"]["max_scorer_calls"] == 4
    assert package["bound_values"]["budget"]["planned_calls"] == 4
    assert _sha256(root / lifecycle.WAVE14_MANIFEST_REL) == before_manifest
    assert _sha256(root / lifecycle.WAVE14_PACKAGE_REL / "request-draft.json") == before_draft
    report = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)
    assert report["current_state"] == "READY_FOR_APPROVAL"
    assert report["request_package_exists"] is True
    assert report["approval_phase"]["evaluated"] is False
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    assert report["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert report["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert report["gates"]["production"] == "HOLD"
    assert report["gates"]["cumulative_evaluator_calls"] == 104
    assert report["request_generator"]["emits_status_only"] == "READY_FOR_APPROVAL"


def test_synthetic_fixture_flag_and_missing_evidence_fail_closed(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    for bad_flag in ("true", "false", 1, 0, None, []):
        with pytest.raises(lifecycle.LifecycleInputError):
            lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=bad_flag)
        with pytest.raises(lifecycle.LifecycleInputError):
            lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=bad_flag)
    assert not (root / lifecycle.DEFAULT_REQUEST_OUT_REL).exists()
    (root / "r7-evidence/r7-wave19-external-evidence/manifest.json").unlink()
    report = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)
    assert report["all_generation_conditions_met"] is False
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["unmet_generation_condition_ids"] == [
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"
    ]
    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc_info:
        lifecycle.generate_request_package(evidence_root=root, synthetic_fixture=True)
    assert "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT" in exc_info.value.blocked_by
    assert not (root / lifecycle.DEFAULT_REQUEST_OUT_REL / "request-package.json").exists()


def test_generation_condition_ids_must_be_complete_unique_and_known(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    package_dir = _generate(root)
    accepted = _accepted_package_tampering(
        root,
        package_dir,
        {
            "duplicate_condition_id": lambda p: p["generation_conditions"][1].update(
                id=p["generation_conditions"][0]["id"]
            ),
            "unknown_condition_id": lambda p: p["generation_conditions"][2].update(
                id="G9_UNKNOWN_CONDITION"
            ),
            "missing_condition_id": lambda p: p["generation_conditions"][3].pop("id"),
        },
    )
    assert not accepted, f"tampered generation condition ids were accepted: {accepted}"


def test_generation_condition_metadata_and_boolean_are_bound(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    package_dir = _generate(root)
    accepted = _accepted_package_tampering(
        root,
        package_dir,
        {
            "wrong_evidence_sha": lambda p: p["generation_conditions"][0].update(
                evidence_sha256="0" * 64
            ),
            "wrong_evidence_path": lambda p: p["generation_conditions"][1].update(
                evidence_path="r7-evidence/evil.json"
            ),
            "wrong_status": lambda p: p["generation_conditions"][2].update(
                status="FABRICATED_STATUS"
            ),
            "wrong_detail": lambda p: p["generation_conditions"][3].update(detail="fabricated"),
            "met_string": lambda p: p["generation_conditions"][0].update(met="true"),
            "met_int": lambda p: p["generation_conditions"][1].update(met=1),
            "met_missing": lambda p: p["generation_conditions"][2].pop("met"),
        },
    )
    assert not accepted, f"tampered generation condition metadata was accepted: {accepted}"


def test_request_contract_provenance_and_no_execution_statement_are_bound(
    tmp_path: Path,
) -> None:
    root = _make_fixture(tmp_path)
    package_dir = _generate(root)
    accepted = _accepted_package_tampering(
        root,
        package_dir,
        {
            "request_contract_execution_authorized": lambda p: p["request_contract"].update(
                execution_authorized=True
            ),
            "request_contract_approval_issued": lambda p: p["request_contract"].update(
                approval_issued=True
            ),
            "request_contract_single_use": lambda p: p["request_contract"].update(
                single_use=False
            ),
            "request_contract_schema": lambda p: p["request_contract"].update(schema="evil"),
            "no_execution_statement": lambda p: p.update(
                no_execution_statement="Execution is authorized now."
            ),
            "generated_by": lambda p: p.update(generated_by="untrusted-tool"),
            "generation_report_schema": lambda p: p.update(
                generation_report_schema="untrusted-schema"
            ),
        },
    )
    assert not accepted, f"tampered package provenance/claim fields were accepted: {accepted}"


def test_wave14_independence_extra_claim_is_not_allowed_to_weaken(
    tmp_path: Path,
) -> None:
    root = _make_fixture(tmp_path)
    package_dir = _generate(root)
    accepted = _accepted_package_tampering(
        root,
        package_dir,
        {
            "wave14_after_generation_verified_false": lambda p: p["wave14_independence"].update(
                wave14_package_after_generation_verified=False
            ),
            "wave14_after_generation_verified_removed": lambda p: p[
                "wave14_independence"
            ].pop("wave14_package_after_generation_verified"),
        },
    )
    assert not accepted, f"weakened Wave 14 independence claims were accepted: {accepted}"


def _lifecycle_is_rejected(root: Path) -> bool:
    try:
        report = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)
    except lifecycle.LifecycleInputError:
        return True
    return report.get("all_generation_conditions_met") is not True


def test_external_and_closure_condition_ids_are_unique_and_known(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    external_path = root / "r7-evidence/r7-wave19-external-evidence/manifest.json"
    closure_path = root / lifecycle.CLOSURE_CRITERIA_REL
    for name, path in (("external", external_path), ("closure", closure_path)):
        original = path.read_bytes()
        try:
            for mutation in ("duplicate", "unknown", "missing"):
                path.write_bytes(original)
                data = _read_json(path)
                items = data["items"]
                if mutation == "duplicate":
                    items.append(copy.deepcopy(items[0]))
                elif mutation == "unknown":
                    items[0]["finding_id"] = "UNKNOWN-FINDING-999"
                else:
                    items.pop(0)
                _write_json(path, data)
                assert _lifecycle_is_rejected(root), f"{name} accepted {mutation} id"
        finally:
            path.write_bytes(original)


def test_request_package_hash_bindings_and_source_pins_reject_tampering(
    tmp_path: Path,
) -> None:
    root = _make_fixture(tmp_path)
    package_dir = _generate(root)
    accepted = _accepted_package_tampering(
        root,
        package_dir,
        {
            "source_pin_sha": lambda p: p["source_pins"]["paths"][0].update(sha256="0" * 64),
            "source_pin_removed": lambda p: p["source_pins"]["paths"].pop(0),
            "source_pin_note": lambda p: p["source_pins"].update(note="approval granted"),
            "input_sha": lambda p: p["inputs"]["request_parameters"].update(sha256="0" * 64),
            "input_path": lambda p: p["inputs"]["request_parameters"].update(
                path="r7-evidence/evil.json"
            ),
            "input_key_missing": lambda p: p["inputs"].pop("request_parameters"),
            "bound_budget": lambda p: p["bound_values"]["budget"].update(max_scorer_calls=5),
            "approval_condition_ids": lambda p: p["approval_bindings_required"].update(
                approval_condition_ids=["A1"]
            ),
            "approver": lambda p: p["approval_bindings_required"].update(
                approver="synthetic_fixture"
            ),
            "top_level_status": lambda p: p.update(status="APPROVED"),
        },
    )
    assert not accepted, f"tampered package bindings were accepted: {accepted}"


def test_wave14_package_after_generation_is_verified_and_isolated(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    _generate(root)
    package_dir = root / lifecycle.DEFAULT_REQUEST_OUT_REL
    draft = root / lifecycle.WAVE14_PACKAGE_REL / "request-draft.json"
    before = draft.read_bytes()
    draft.write_bytes(before + b"\n")
    try:
        with pytest.raises(lifecycle.LifecycleInputError):
            lifecycle._validate_request_package(package_dir, root, synthetic_fixture=True)
    finally:
        draft.write_bytes(before)
    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc_info:
        lifecycle.generate_request_package(
            evidence_root=root,
            synthetic_fixture=True,
            out_dir=root / lifecycle.WAVE14_PACKAGE_REL,
        )
    assert "WAVE14_ISOLATION" in exc_info.value.blocked_by
    nonempty = root / "nonempty-output"
    nonempty.mkdir()
    (nonempty / "keep.txt").write_text("keep\n", encoding="utf-8")
    with pytest.raises(lifecycle.RequestGenerationBlocked) as exc_info:
        lifecycle.generate_request_package(
            evidence_root=root, synthetic_fixture=True, out_dir=nonempty
        )
    assert "OUTPUT_NOT_EMPTY" in exc_info.value.blocked_by


def test_request_parameters_and_evaluator_budget_are_strict(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    params_path = root / lifecycle.REQUEST_PARAMETERS_REL
    original = params_path.read_bytes()
    mutations = {
        "single_use_string": lambda p: p["budget"].update(single_use="true"),
        "max_five": lambda p: p["budget"].update(max_scorer_calls=5),
        "planned_five": lambda p: p["budget"].update(planned_calls=5),
        "before_103": lambda p: p["budget"].update(cumulative_before=103),
        "after_107": lambda p: p["budget"].update(cumulative_after_if_approved=107),
        "scope_real": lambda p: p.update(evidence_scope=lifecycle.REAL_EVIDENCE_SCOPE),
        "store_kind_synthetic": lambda p: p["approval_binding_store_identity"].update(
            store_kind="synthetic"
        ),
        "store_id_empty": lambda p: p["approval_binding_store_identity"].update(store_id=""),
        "target_other": lambda p: p.update(target_id="other"),
        "candidate_other": lambda p: p.update(candidate_ids=["other"]),
    }
    accepted: list[str] = []
    for name, mutate in mutations.items():
        params_path.write_bytes(original)
        data = _read_json(params_path)
        mutate(data)
        _write_json(params_path, data)
        try:
            report = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)
            blocked = report["request_generator"]["blocked_by"]
            if "REQUEST_PARAMETERS_INVALID" not in blocked:
                accepted.append(name)
        except lifecycle.LifecycleInputError:
            pass
        finally:
            params_path.write_bytes(original)
    assert not accepted, f"invalid request parameters were accepted: {accepted}"


def test_write_evidence_stays_inside_root_and_writes_verified_manifest(tmp_path: Path) -> None:
    root = _make_fixture(tmp_path)
    report = lifecycle.build_lifecycle_report(evidence_root=root, synthetic_fixture=True)
    out_dir = root / "r7-evidence/r7-sf1c-wave19-test-report"
    result = lifecycle.write_evidence(report, out_dir=out_dir, evidence_root=root)
    assert result["ok"] is True
    manifest = out_dir / "FILE-SHA.tsv"
    assert manifest.is_file()
    entries = manifest.read_text(encoding="utf-8").splitlines()
    assert entries[0] == "sha256\tbytes\tpath"
    assert len(entries) == 1 + 7
    for line in entries[1:]:
        digest, size, rel_path = line.split("\t")
        path = root / rel_path
        assert path.is_file()
        assert _sha256(path) == digest
        assert path.stat().st_size == int(size)
    with pytest.raises(lifecycle.LifecycleInputError):
        lifecycle.write_evidence(report, out_dir=tmp_path / "outside-root", evidence_root=root)
    assert not (tmp_path / "outside-root").exists()


def test_agent_a_closure_preserves_wave18_open_items_without_new_closures() -> None:
    closure = _read_json(ROOT / lifecycle.CLOSURE_CRITERIA_REL)
    data_contract = _read_json(ROOT / lifecycle.DATA_CONTRACT_REL)
    assert closure["schema"] == lifecycle.CLOSURE_CRITERIA_SCHEMA
    assert closure["item_count"] == 9
    assert closure["blocker_count"] == 8
    assert closure["gap_count"] == 1
    assert closure["all_items_open"] is True
    assert closure["summary"]["no_items_closed_or_reclassified"] is True
    assert closure["classification_summary"]["closed_or_reclassified_in_wave19"] == []
    open_ids = data_contract["classification"]["open_finding_ids"]
    assert open_ids == [item["finding_id"] for item in closure["items"]]
    assert closure["classification_summary"]["open_finding_ids"] == open_ids
    assert data_contract["classification"]["closed_in_wave18"] == []
    assert data_contract["classification"]["source_converter_closable_open_finding_ids"] == []
    for item in closure["items"]:
        assert item["status"] == "OPEN"
        assert item["software_converter_closable"] is False
        assert item["can_close_without_external_evidence"] is False
        assert item["can_close_synthetic_only"] is False
        assert item["wave18_state"]["wave18_closed"] is False
        assert item["wave18_state"]["wave18_source_converter_closable"] is False
        assert item["wave18_state"]["wave18_status"] == "OPEN_RECLASSIFIED_NO_CLOSURE"
    assert closure["wave18_reference"]["report_path"] == lifecycle.DATA_CONTRACT_REL
    assert closure["wave18_reference"]["report_sha256"] == _sha256(ROOT / lifecycle.DATA_CONTRACT_REL)


def test_wave19_historical_wave14_18_evidence_matches_phase1_snapshot() -> None:
    snapshot_path = ROOT / WAVE19_QA_REL / "evidence-integrity-snapshot.json"
    snapshot = _read_json(snapshot_path)
    file_rows = []
    for entry in snapshot["files"]:
        path = ROOT / entry["path"]
        assert path.is_file(), f"historical evidence missing: {entry['path']}"
        assert path.stat().st_size == entry["bytes"]
        assert _sha256(path) == entry["sha256"], f"historical evidence changed: {entry['path']}"
        file_rows.append(
            f"{entry['sha256']}\t{entry['bytes']}\t{entry['path']}\n"
        )
    file_rows.sort(key=lambda row: row.split("\t")[2])
    digest = hashlib.sha256("".join(file_rows).encode("utf-8")).hexdigest()
    assert digest == snapshot["overall_manifest_sha256"]
    assert snapshot["scope"]["file_count"] == len(snapshot["files"])
