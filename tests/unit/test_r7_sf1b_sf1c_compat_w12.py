"""Wave 12 tests for the static SF-1B -> SF-1C compatibility audit.

The audit tool is loaded without importing any product module.  Tests use:
* the stored SF-1A run directory read-only (hash snapshot before/after),
* synthetic AST source snippets for extraction helpers,
* synthetic JSON SF-1A fixture directories under ``tmp_path``.

No NativeScorerV1, scorer, RDKit, native extension or CASF input is touched.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = REPO_ROOT / "tools" / "r7" / "audit_sf1b_sf1c_compatibility.py"
SF1A_RUN = REPO_ROOT / "r7-evidence" / "r7-sf1a-1gpk-001" / "sf1a-run"
W12_REPORT = (
    REPO_ROOT / "r7-evidence" / "r7-sf1b-sf1c-compat-w12" / "audit-report.json"
)


def _load_tool() -> Any:
    spec = importlib.util.spec_from_file_location("audit_sf1b_sf1c_compat", TOOL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = _load_tool()


def _snapshot(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


# ---------------------------------------------------------------------------
# AST helper tests (synthetic source snippet)
# ---------------------------------------------------------------------------

SNIPPET = """CONTRACT = "sample/1.0.0"


class Thing:
    alpha: int
    beta: str

    def to_dict(self):
        return {"alpha": 1}


def builder():
    _sha({"candidate_id": "c", "digest": "d"})
    payload = {"one": 1, "two": 2}
    return {"result": {"nested": 3}}


def caller():
    Thing(alpha=1, beta=2)
    return None


def scope_a():
    obj.foo


def scope_b():
    obj.bar
    return None
"""


def test_module_constants_and_lines() -> None:
    assert tool.module_constants(SNIPPET) == {"CONTRACT": ("sample/1.0.0", 1)}
    assert tool.function_line(SNIPPET, "builder") == 12
    assert tool.function_line(SNIPPET, "caller") == 18
    assert tool.method_line(SNIPPET, "Thing", "to_dict") == 8
    assert tool.class_line(SNIPPET, "Thing") == 4
    assert tool.class_line(SNIPPET, "Missing") is None


def test_missing_function_or_class_raises_audit_error() -> None:
    with pytest.raises(tool.AuditError):
        tool.function_line(SNIPPET, "nope")
    with pytest.raises(tool.AuditError):
        tool.class_fields(SNIPPET, "Missing")
    with pytest.raises(tool.AuditError):
        tool.return_dict_keys(SNIPPET, "missing")
    with pytest.raises(tool.AuditError):
        tool._parse("def broken(:\n")
    with pytest.raises(tool.AuditError):
        tool.string_line(SNIPPET, "not-present")


def test_class_fields_and_return_dict_extraction() -> None:
    assert tool.class_fields(SNIPPET, "Thing") == {"alpha": 5, "beta": 6}
    assert tool.return_dict_keys(
        SNIPPET, "to_dict", class_name="Thing"
    ) == {"alpha": 9}
    assert tool.return_nested_dict_keys(SNIPPET, "builder", "result") == {
        "nested": 15
    }
    assert tool.call_dict_keys(SNIPPET, "builder", "_sha") == {
        "candidate_id": 13,
        "digest": 13,
    }
    assert tool.assigned_dict_keys(SNIPPET, "builder", "payload") == {
        "one": 14,
        "two": 14,
    }
    assert tool.constructor_keywords(SNIPPET, "caller", "Thing") == {
        "alpha": 19,
        "beta": 19,
    }


def test_attribute_line_respects_function_scope() -> None:
    assert tool.attribute_line(SNIPPET, "obj", "bar") == 28
    assert tool.attribute_line(SNIPPET, "obj", "foo", function_name="scope_a") == 24
    assert tool.attribute_line(SNIPPET, "obj", "bar", function_name="scope_b") == 28
    with pytest.raises(tool.AuditError):
        tool.attribute_line(SNIPPET, "obj", "bar", function_name="scope_a")
    with pytest.raises(tool.AuditError):
        tool.attribute_line(SNIPPET, "obj", "missing")
    assert tool.name_line(SNIPPET, "_sha") == 13
    assert tool.string_line(SNIPPET, "scope_b") == 27


def test_diff_helper_orders_missing_and_extra() -> None:
    missing, extra = tool._diff({"a", "b"}, {"b", "c"})
    assert missing == ["c"]
    assert extra == ["a"]


# ---------------------------------------------------------------------------
# Synthetic SF-1A artifact fixture tests
# ---------------------------------------------------------------------------


def _write_sf1a_run(
    root: Path,
    *,
    candidate_ids: tuple[str, ...] = ("1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231"),
    manifest_complete: bool = True,
    manifest_status: str = "COMPLETED",
    shared_topology: bool = True,
) -> Path:
    run = root / "sf1a-run"
    run.mkdir(parents=True, exist_ok=True)
    topology_payload = {
        "contract": "r7-sf1a-ligand-topology/1.0.0",
        "elements": ["C", "C", "O"],
        "formal_charges": [0, 0, 0],
        "bonds": [[0, 1, 1.0]],
    }

    for index, candidate_id in enumerate(candidate_ids):
        ligand_dir = run / "ligands" / candidate_id
        ligand_dir.mkdir(parents=True, exist_ok=True)
        topology_sha = "a" * 64 if shared_topology else f"{index}" * 64
        charge_sha = "b" * 64
        record = {
            "contract": "r7-sf1a-molecule-artifact/1.0.0",
            "atom_count": 3,
            "digests": {
                "identity_sha256": f"{index + 1}" * 64,
                "coordinates_sha256": f"{index + 2}" * 64,
                "topology_sha256": topology_sha,
                "charge_sha256": charge_sha,
            },
            "source_record": {
                "prepared_coordinate_sha256": f"{index + 3}" * 64,
                "charge_model": "formal-charge/1.0.0",
                "record": {"formal_charges": [0, 0, 0]},
                "atom_order": ["C", "C", "O"],
            },
        }
        (ligand_dir / "record.json").write_text(
            json.dumps(record), encoding="utf-8"
        )
        topology = dict(topology_payload)
        if not shared_topology:
            topology["formal_charges"] = [index, 0, 0]
        (ligand_dir / "topology.json").write_text(
            json.dumps(topology), encoding="utf-8"
        )

    reference_dir = run / "reference"
    reference_dir.mkdir(parents=True, exist_ok=True)
    reference = {
        "contract": "r7-sf1a-molecule-artifact/1.0.0",
        "source_record": {
            "record": {
                "coordinate_frame": "CARTESIAN_FROZEN_COMPLEX",
                "mapping_sha256": "c" * 64,
            }
        },
    }
    (reference_dir / "record.json").write_text(
        json.dumps(reference), encoding="utf-8"
    )

    receptor_dir = run / "receptor"
    receptor_dir.mkdir(parents=True, exist_ok=True)
    receptor = {
        "contract": "r7-sf1a-molecule-artifact/1.0.0",
        "atom_count": 7,
        "source_record": {
            "receptor_system_sha256": "d" * 64,
            "receptor_coordinates_sha256": "e" * 64,
            "pocket_definition_sha256": "f" * 64,
        },
    }
    (receptor_dir / "record.json").write_text(
        json.dumps(receptor), encoding="utf-8"
    )

    manifest = {
        "contract": "r7-sf1a-artifact-manifest/1.0.0",
        "store_contract": "r7-sf1a-artifact-store/1.0.0",
        "status": manifest_status,
        "complete": manifest_complete,
        "required_candidate_ids": list(candidate_ids),
        "candidate_statuses": {candidate_id: "COMPLETED" for candidate_id in candidate_ids},
        "counts": {
            "completed_candidates": len(candidate_ids),
            "failed_candidates": 0,
            "required_candidates": 4,
        },
    }
    (run / "artifact_manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    result = {
        "contract": "r7-sf1a-preparation-runner/1.0.0",
        "kind": "preparation-run-result",
        "scorer_status": "BLOCKED",
        "result": {
            "scorer_called": False,
            "evaluator_calls_before": 0,
            "evaluator_calls_after": 0,
        },
    }
    (run / "result.json").write_text(json.dumps(result), encoding="utf-8")
    return run


def test_audit_sf1a_run_reads_synthetic_artifacts_without_mutation(
    tmp_path: Path,
) -> None:
    run = _write_sf1a_run(tmp_path)
    before = _snapshot(run)
    report = tool.audit_sf1a_run(run)
    after = _snapshot(run)

    assert before == after
    assert report["complete_artifacts"] is True
    assert report["required_candidate_ids"] == [
        "1gpk_159",
        "1gpk_182",
        "1gpk_194",
        "1gpk_231",
    ]
    assert report["all_candidates_share_topology_artifact"] is True
    assert report["all_candidates_share_topology_digest"] is True
    assert report["all_candidates_share_charge_digest"] is True
    assert report["candidate_topology_artifact_unique_count"] == 1
    assert report["reference"]["product_reference_fields_present"] == {
        "reference_ligand_sha256": False,
        "reference_residue_sha256": False,
        "mapping_sha256": True,
        "coordinate_frame_id": False,
    }
    assert report["reference"]["coordinate_frame"] == "CARTESIAN_FROZEN_COMPLEX"
    assert report["reference"]["all_product_reference_fields_present"] is False
    assert report["result"]["scorer_status"] == "BLOCKED"
    assert report["result"]["runner_scorer_called"] is False
    assert report["artifact_policy"] == {
        "read_only": True,
        "json_only": True,
        "scorer_calls": 0,
    }
    for candidate in report["candidates"]:
        assert candidate["partial_charge_keys"] == []
        assert candidate["atom_name_keys"] == []
        assert candidate["charge_model"] == "formal-charge/1.0.0"


def test_audit_sf1a_run_detects_incomplete_and_non_shared_fixture(
    tmp_path: Path,
) -> None:
    run = _write_sf1a_run(
        tmp_path,
        manifest_complete=False,
        manifest_status="INCOMPLETE",
        shared_topology=False,
    )
    report = tool.audit_sf1a_run(run)
    assert report["complete_artifacts"] is False
    assert report["manifest_complete"] is False
    assert report["manifest_status"] == "INCOMPLETE"
    assert report["candidate_files_complete"] is True
    assert report["candidate_topology_artifact_unique_count"] == 4
    assert report["candidate_topology_digest_unique_count"] == 4
    assert report["all_candidates_share_topology_artifact"] is False
    assert report["all_candidates_share_topology_digest"] is False


def test_audit_sf1a_run_flags_missing_candidate_file(tmp_path: Path) -> None:
    run = _write_sf1a_run(tmp_path)
    (run / "ligands" / "1gpk_231" / "topology.json").unlink()
    report = tool.audit_sf1a_run(run)
    assert report["complete_artifacts"] is False
    assert report["candidate_files_complete"] is False
    missing = [
        candidate
        for candidate in report["candidates"]
        if candidate["candidate_id"] == "1gpk_231"
    ]
    assert len(missing) == 1
    assert missing[0]["topology_present"] is False


def test_audit_sf1a_run_detects_partial_charge_and_reference_fields(
    tmp_path: Path,
) -> None:
    run = _write_sf1a_run(tmp_path)
    record_path = run / "ligands" / "1gpk_159" / "record.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["source_record"]["partial_charges"] = [0.1, 0.2, 0.3]
    record_path.write_text(json.dumps(record), encoding="utf-8")
    reference_path = run / "reference" / "record.json"
    reference = json.loads(reference_path.read_text(encoding="utf-8"))
    reference["source_record"]["record"].update(
        {
            "reference_ligand_sha256": "1" * 64,
            "reference_residue_sha256": "2" * 64,
            "coordinate_frame_id": "CARTESIAN_FROZEN_COMPLEX",
        }
    )
    reference_path.write_text(json.dumps(reference), encoding="utf-8")

    report = tool.audit_sf1a_run(run)
    candidate = report["candidates"][0]
    assert candidate["partial_charge_keys"] == ["partial_charges"]
    assert report["reference"]["all_product_reference_fields_present"] is True


def test_audit_sf1a_run_missing_manifest_raises(tmp_path: Path) -> None:
    run = _write_sf1a_run(tmp_path)
    (run / "artifact_manifest.json").unlink()
    with pytest.raises(tool.AuditError):
        tool.audit_sf1a_run(run)
    with pytest.raises(tool.AuditError):
        tool.audit_sf1a_run(tmp_path / "does-not-exist")


# ---------------------------------------------------------------------------
# Real stored-artifact report test (read-only)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def real_report() -> dict[str, Any]:
    """Return the immutable Wave 12 report, not a Wave 13 regeneration.

    The historical report must keep its original 11-BLOCKER verdict and
    ``PRODUCT-WORKER-BUG-001`` evidence.  Wave 13 fixed the worker bug, so
    regenerating this report from current source would deliberately re-freeze
    past evidence; the live Wave 13 audit is exercised in
    ``test_r7_wave13_worker_fix_audit.py``.
    """
    before = _snapshot(SF1A_RUN)
    report = json.loads(W12_REPORT.read_text(encoding="utf-8"))
    after = _snapshot(SF1A_RUN)
    assert before == after
    return report


def test_tool_imports_no_product_or_scorer_code() -> None:
    tree = ast.parse(TOOL_PATH.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    for name in imported:
        assert not name.startswith("betelgeuze_engine_v2")
        assert not name.startswith("rdkit")
        assert not name.startswith("torch")
        assert not name.startswith("numpy")
    called_names = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "NativeScorerV1" not in called_names
    assert "score_pose" not in called_names


def test_real_report_is_zero_scorer_and_blocked(
    real_report: dict[str, Any],
) -> None:
    assert real_report["contract"] == tool.CONTRACT
    assert real_report["scorer_calls"] == 0
    assert real_report["native_scorer_calls"] == 0
    assert real_report["product_modules_imported"] == []
    assert real_report["audit_mode"] == "static-ast-and-stored-json"
    assert real_report["summary"]["verdict"] == "BLOCKED"
    assert real_report["summary"]["sf1c_direct_use_ready"] is False
    assert real_report["product_scoring_references_to_sf1b"] == []

    statuses = {
        finding["id"]: finding["status"] for finding in real_report["findings"]
    }
    assert statuses["SF1A-ARTIFACTS-001"] == "PASS"
    assert statuses["CANDIDATE-IDENTITY-GRANULARITY-001"] == "PASS"
    for finding_id in (
        "CTX-SCHEMA-001",
        "PROPOSAL-IDENTITY-001",
        "CONTRACT-CONFLICT-001",
        "LIGAND-TOPOLOGY-001",
        "LIGAND-CHARGE-001",
        "LIGAND-REFERENCE-001",
        "CANDIDATE-POSE-001",
        "CANDIDATE-INGESTION-001",
        "SCORER-IDENTITY-001",
        "WORKER-REQUEST-001",
        "PRODUCT-WORKER-BUG-001",
    ):
        assert statuses[finding_id] == "BLOCKER"
    for finding_id in (
        "DOC-CONTRACT-001",
        "RECEPTOR-DIGEST-001",
        "CANDIDATE-SCOPE-001",
        "PRODUCT-INTEGRATION-001",
    ):
        assert statuses[finding_id] == "GAP"


def test_real_report_stored_run_and_field_comparisons(
    real_report: dict[str, Any],
) -> None:
    sf1a = real_report["sf1a_run"]
    assert sf1a["complete_artifacts"] is True
    assert sf1a["manifest_status"] == "COMPLETED"
    assert sf1a["required_candidate_ids"] == [
        "1gpk_159",
        "1gpk_182",
        "1gpk_194",
        "1gpk_231",
    ]
    assert sf1a["result"]["runner_scorer_called"] is False
    assert sf1a["result"]["scorer_status"] == "BLOCKED"
    assert sf1a["all_candidates_share_topology_artifact"] is True
    assert sf1a["reference"]["all_product_reference_fields_present"] is False
    assert all(
        candidate["partial_charge_keys"] == []
        for candidate in sf1a["candidates"]
    )

    comparisons = real_report["field_comparisons"]
    context = comparisons["context"]
    assert context["missing_from_sf1b"] == sorted(
        [
            "charge_model",
            "ligand_partial_charges_sha256",
            "ligand_topology",
            "problem_fingerprint_sha256",
            "receptor_atom_count",
            "reference",
            "schema_id",
            "scorer_config_sha256",
            "scorer_id",
            "scorer_version",
            "search_space_fingerprint_sha256",
        ]
    )
    assert context["worker_constructor_kwargs_missing"] == []
    assert context["worker_constructor_kwargs_extra"] == []
    assert context["topology_fields_missing_from_sf1b"] == [
        "bonds",
        "elements",
        "formal_charges",
        "system_sha256",
    ]
    assert context["reference_fields_missing_from_sf1b"] == [
        "coordinate_frame_id",
        "mapping_sha256",
        "reference_ligand_sha256",
        "reference_residue_sha256",
    ]
    assert context["scorer_fields_missing_from_sf1b"] == [
        "problem_fingerprint_sha256",
        "scorer_config_sha256",
        "scorer_id",
        "scorer_version",
        "search_space_fingerprint_sha256",
    ]

    proposal = comparisons["proposal_identity"]
    assert proposal["intersection"] == []
    assert "coordinate_fingerprint_sha256" in proposal["missing_product_keys"]
    assert "seed" in proposal["missing_product_keys"]
    assert "torsion_angles" in proposal["missing_product_keys"]
    assert "rotation" in proposal["missing_product_keys"]
    assert "translation" in proposal["missing_product_keys"]
    assert "schema_id" in proposal["missing_product_keys"]
    assert "docking_proposal_fingerprint_sha256" in proposal["sf1b_identity_keys"]

    pose = comparisons["external_pose_input"]
    assert "coordinates" in pose["missing_from_sf1b_candidate"]
    assert "partial_charges_sha256" in pose["missing_from_sf1b_candidate"]
    assert "context_fingerprint_sha256" in pose["missing_from_sf1b_candidate"]

    worker = comparisons["worker_request"]
    assert worker["missing_from_sf1b_request"] == sorted(
        [
            "authority_input_receipt_sha256",
            "backend_options",
            "backend_receipt",
            "backend_receipt_sha256",
            "config_fingerprint_sha256",
            "context_fingerprint_sha256",
            "external_proposal",
            "proposal_fingerprint_sha256",
            "scorer_backend",
            "scorer_config",
            "scorer_context_fingerprint_sha256",
            "scorer_pin",
            "target",
        ]
    )
    assert "target" in worker["missing_from_sf1b_request"]
    assert "external_proposal" in worker["missing_from_sf1b_request"]


def test_real_report_exact_evidence_lines(real_report: dict[str, Any]) -> None:
    by_id = {finding["id"]: finding for finding in real_report["findings"]}
    worker_bug = by_id["PRODUCT-WORKER-BUG-001"]
    assert worker_bug["details"]["worker_bug_line"] == 1304
    assert worker_bug["details"]["worker_authority_line"] == 661
    assert any(
        item.endswith("external_real_scorer_worker.py:1304")
        for item in worker_bug["evidence"]
    )
    assert by_id["DOC-CONTRACT-001"]["details"][
        "documented_context_contract"
    ] == "r7-sf1b-prepared-context/1.0.0"
    assert by_id["DOC-CONTRACT-001"]["details"][
        "implemented_context_contract"
    ] == "r7-sf1b-prepared-context/1.1.0"
    conflict = by_id["CONTRACT-CONFLICT-001"]
    assert any(
        "R7-SF-1B-EXECUTION-REQUEST.md:216" in item
        for item in conflict["evidence"]
    )
    assert any(
        "R7-SF-1B-EXECUTION-REQUEST.md:208" in item
        for item in conflict["evidence"]
    )


# ---------------------------------------------------------------------------
# CLI tests with a stubbed report builder (no repeated full audit)
# ---------------------------------------------------------------------------


def test_cli_exit_codes_and_atomic_json_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report_payload = {
        "summary": {"BLOCKER": 1, "GAP": 0, "PASS": 0},
        "scorer_calls": 0,
    }
    monkeypatch.setattr(
        tool, "build_compatibility_report", lambda root, run: report_payload
    )
    out = tmp_path / "report.json"
    fake_run = tmp_path / "run"
    fake_run.mkdir()

    assert (
        tool.main(
            [
                "--repo-root",
                str(tmp_path),
                "--sf1a-run",
                str(fake_run),
                "--json-out",
                str(out),
                "--fail-on-blocker",
            ]
        )
        == 1
    )
    assert json.loads(out.read_text(encoding="utf-8")) == report_payload

    blocked = tmp_path / "blocked.json"
    assert (
        tool.main(
            [
                "--repo-root",
                str(tmp_path),
                "--sf1a-run",
                str(fake_run),
                "--json-out",
                str(blocked),
            ]
        )
        == 0
    )
    assert json.loads(blocked.read_text(encoding="utf-8")) == report_payload

    monkeypatch.setattr(
        tool,
        "build_compatibility_report",
        lambda root, run: {"summary": {"BLOCKER": 0, "GAP": 0, "PASS": 0}},
    )
    assert tool.main(
        [
            "--repo-root",
            str(tmp_path),
            "--sf1a-run",
            str(fake_run),
            "--json-out",
            str(tmp_path / "clean.json"),
            "--fail-on-blocker",
        ]
    ) == 0


def test_cli_refuses_to_write_inside_sf1a_run_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        tool,
        "build_compatibility_report",
        lambda root, run: {"summary": {"BLOCKER": 0, "GAP": 0, "PASS": 0}},
    )
    fake_run = tmp_path / "run"
    fake_run.mkdir()
    inside = fake_run / "report.json"
    assert (
        tool.main(
            [
                "--repo-root",
                str(tmp_path),
                "--sf1a-run",
                str(fake_run),
                "--json-out",
                str(inside),
            ]
        )
        == 2
    )
    assert not inside.exists()


def test_cli_returns_2_on_audit_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(root: Path, run: Path) -> dict[str, Any]:
        raise tool.AuditError("synthetic audit failure")

    monkeypatch.setattr(tool, "build_compatibility_report", broken)
    assert tool.main(["--repo-root", str(tmp_path), "--sf1a-run", str(tmp_path)]) == 2
    assert "synthetic audit failure" in capsys.readouterr().err
