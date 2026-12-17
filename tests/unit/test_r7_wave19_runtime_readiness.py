from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = REPO_ROOT / "tools/r7/audit_sf1c_wave19_runtime_readiness.py"
EVIDENCE = REPO_ROOT / "r7-evidence/r7-wave19-agent-b-runtime-readiness"
REPORT_PATH = EVIDENCE / "runtime-readiness.json"
MATRIX_PATH = EVIDENCE / "identity-matrix.tsv"


def _load_tool():
    spec = importlib.util.spec_from_file_location(
        "wave19_runtime_readiness_audit", TOOL_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_report() -> dict:
    return json.loads(REPORT_PATH.read_text(encoding="utf-8"))


def test_wave19_report_contract_and_source_hashes() -> None:
    report = _load_report()
    assert report["schema"] == "r7-wave19-runtime-identity-readiness/1.0.0"
    assert report["wave"] == 19
    assert report["evaluator_cumulative_calls"] == 104
    assert report["summary"]["cumulative_evaluator_calls"] == 104

    baseline = report["baseline"]
    assert baseline["manifest_path"] == "r7-evidence/r7-wave19-baseline/FILE-SHA.tsv"
    assert baseline["entries"] == 511
    assert baseline["matched"] == 511
    assert baseline["missing"] == []
    assert baseline["mismatched"] == []
    assert baseline["malformed"] == []
    assert baseline["all_match"] is True
    assert (
        hashlib.sha256((REPO_ROOT / baseline["manifest_path"]).read_bytes()).hexdigest()
        == baseline["manifest_sha256"]
        == "14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd"
    )

    rows = report["rows"]
    assert len(rows) == report["summary"]["row_count"] == 21
    assert len({row["row_id"] for row in rows}) == len(rows)

    required_row_keys = {
        "row_id",
        "domain",
        "subject",
        "observed",
        "approval_scope",
        "runtime_verification",
        "discrepancy",
        "next_required_evidence",
        "owner_role",
        "blocking",
    }
    assert set(report["runtime_verification_legend"]) == {
        "SYNTHETIC_VERIFIED",
        "RUNTIME_REQUIRED",
        "UNVERIFIED",
    }
    for row in rows:
        assert required_row_keys <= set(row)
        assert row["owner_role"]
        assert isinstance(row["discrepancy"], list)
        assert isinstance(row["next_required_evidence"], list)
        assert row["next_required_evidence"]
        assert row["runtime_verification"] in report["runtime_verification_legend"]
        assert set(row["approval_scope"]) == {
            "status",
            "approval_id",
            "consumed",
            "detail",
        }
        observed = row["observed"]
        assert observed["path"]
        assert observed["sha256"]
        assert observed["status"]
        source = REPO_ROOT / observed["path"]
        assert source.is_file()
        assert hashlib.sha256(source.read_bytes()).hexdigest() == observed["sha256"]
        for additional in observed["additional_sources"]:
            source = REPO_ROOT / additional["path"]
            assert source.is_file()
            assert (
                hashlib.sha256(source.read_bytes()).hexdigest()
                == additional["sha256"]
            )

    assert report["sf1c_execution_approval"]["present"] is False
    assert report["sf1c_execution_approval"]["approval_ids"] == []
    assert report["sf1c_execution_approval"]["matching_artifacts"] == []
    assert report["sf1c_execution_approval"]["lifecycle_state"] == "DRAFT_BLOCKED"
    assert report["summary"]["sf1c_execution_approval_present"] is False
    assert "real scorer" in report["no_execution_statement"].lower()
    assert "104" in report["no_execution_statement"]


def test_required_approval_scope_and_runtime_readiness_semantics() -> None:
    report = _load_report()
    rows = {row["row_id"]: row for row in report["rows"]}

    sf1a = rows["SF1A_APPROVAL_SCOPE"]
    assert sf1a["approval_scope"]["status"] == (
        "APPROVED_AND_CONSUMED_PREPARATION_ONLY"
    )
    assert sf1a["approval_scope"]["consumed"] is True
    assert sf1a["observed"]["value"]["approval"]["evaluator_calls_allowed"] == 0
    assert sf1a["runtime_verification"] == "UNVERIFIED"

    sf1b = rows["SF1B_APPROVAL_SCOPE"]
    assert sf1b["approval_scope"]["consumed"] is True
    assert sf1b["approval_scope"]["approval_id"] == "r7-sf1b-1gpk-001"
    assert sf1b["observed"]["value"]["reentry"]["scorer_called"] is False
    assert sf1b["observed"]["value"]["reentry"]["evaluator_calls"] == 0
    assert sf1b["observed"]["value"]["preflight"]["execution_authorized"] is True
    assert (
        sf1b["observed"]["value"]["approval_request"]["status"]
        == "PENDING_APPROVAL"
    )

    absence = rows["SF1C_APPROVAL_ABSENCE"]
    assert absence["approval_scope"]["status"] == "NOT_EVALUATED_NO_SF1C_REQUEST"
    assert absence["approval_scope"]["approval_id"] is None
    assert absence["approval_scope"]["consumed"] is False
    assert all(
        condition["met"] is False
        and condition["status"] == "NOT_EVALUATED_NO_REQUEST"
        for condition in absence["observed"]["value"]["approval_conditions"]
    )
    assert absence["observed"]["value"]["sf1c_approval_artifact_paths"] == []

    runtime = rows["RUNTIME_IDENTITY_CURRENT"]
    runtime_value = runtime["observed"]["value"]
    assert runtime_value["review_status"] == "OBSERVED_NOT_APPROVED"
    assert runtime_value["approved_runtime_identity_pin_present"] is False
    assert runtime_value["wave4_synthetic_values_are_not_real_runtime_evidence"] is True
    assert runtime["runtime_verification"] == "RUNTIME_REQUIRED"

    scorer = rows["SCORER_IDENTITY_PIN"]
    assert scorer["observed"]["value"]["stored_real_pin_present"] is False
    assert "scorer_context_fingerprint_sha256" in scorer["observed"]["value"][
        "class_fields"
    ]
    receipt = rows["SCORER_BACKEND_RECEIPT"]
    assert receipt["observed"]["value"]["stored_backend_receipt_present"] is False
    assert receipt["observed"]["value"]["observed_build_info_is_not_a_receipt"] is True

    worker = rows["WORKER_REQUEST"]
    worker_value = worker["observed"]["value"]
    assert worker_value["complete_product_worker_request_present"] is False
    assert worker_value["sf1b_worker_dry_run"]["serialized_bytes"] == 2662
    assert worker_value["sf1b_worker_dry_run"]["scorer_called"] is False
    assert worker_value["sf1b_worker_dry_run"]["evaluator_calls"] == 0
    assert rows["WORKER_RUNTIME_IDENTITY"]["observed"]["value"][
        "worker_runtime_verified"
    ] is False

    bridge = rows["PRODUCT_BRIDGE_AUTHORITY"]
    bridge_value = bridge["observed"]["value"]
    assert bridge_value["stored_product_authority_present"] is False
    assert bridge_value["stored_product_outputs_present"] is False
    assert bridge_value["wave14_b_synthetic_bridge_tests"]["passed"] == 6
    assert bridge_value["stored_sf1b_reentry_is_loaded_sf1a_run"] is False
    assert bridge_value["stored_sf1b_reentry_direct_bridge_input_accepted"] is False

    context = rows["PRODUCT_CONTEXT_INPUTS"]
    context_value = context["observed"]["value"]
    assert context_value["product_binding_status"] == "INCOMPLETE"
    assert context_value["approved_pocket"] is None
    assert context_value["product_context_outputs_stored"] is False
    assert context["runtime_verification"] == "RUNTIME_REQUIRED"

    request_row = rows["SF1C_EXECUTION_REQUEST"]
    request_value = request_row["observed"]["value"]
    assert request_value["wave14_request_status"] == "DRAFT_BLOCKED"
    assert request_value["wave14_request_executable"] is False
    assert request_value["wave16_revalidation_status"] == (
        "WAVE14_REQUEST_STALE_REVALIDATED"
    )
    assert request_value["wave16_executable"] is False
    assert request_value["lifecycle_current_state"] == "DRAFT_BLOCKED"
    assert request_value["generation_ready_to_generate"] is False
    assert len(request_value["generation_unmet_condition_ids"]) == 3

    stale = rows["REQUEST_SOURCE_PIN_STALENESS"]
    stale_value = stale["observed"]["value"]
    assert stale_value["entry_pin_stale"] is True
    assert stale_value["runner_pin_stale"] is True
    assert stale_value["adapter_pin_matches"] is True

    budget = rows["EVALUATOR_BUDGET"]
    budget_value = budget["observed"]["value"]
    assert budget_value["wave14_gates_cumulative_evaluator_calls"] == 104
    assert budget_value["wave16_gates_cumulative_evaluator_calls"] == 104
    assert budget_value["wave18_gates_cumulative_evaluator_calls"] == 104
    assert budget_value["wave14_budget_binding"]["evaluator_accounting"][
        "cumulative_before"
    ] == 104

    provenance = rows["SF1B_CONTEXT_PROVENANCE"]
    assert provenance["observed"]["value"]["reentry_contract"] == (
        "r7-sf1b-reentry/1.0.0"
    )
    assert provenance["observed"]["value"]["reentry_scorer_called"] is False
    assert provenance["observed"]["value"]["reentry_evaluator_calls"] == 0


def test_wave18_review_and_production_store_policy_rows() -> None:
    report = _load_report()
    rows = {row["row_id"]: row for row in report["rows"]}

    review = rows["WAVE18_SYNTHETIC_SCOPE_CONCLUSION"]
    review_value = review["observed"]["value"]
    assert review_value["lead_supplied_review_conclusion"].startswith(
        "ACCEPTED_FOR_SYNTHETIC_SCOPE"
    )
    intake = review_value["persisted_review_intake"]
    assert intake["present"] is True
    assert intake["verdict"] == "ACCEPTED_FOR_SYNTHETIC_SCOPE"
    assert intake["production_factory_p0"]["status"] == "CLOSED"
    assert intake["execution_authorized"] is False
    assert intake["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert intake["evidence_scope"] == "SYNTHETIC_SOFTWARE_SCOPE_ONLY"
    assert review["runtime_verification"] == "SYNTHETIC_VERIFIED"
    assert review["approval_scope"]["status"] == (
        "SYNTHETIC_SCOPE_ONLY_NO_SF1C_EXECUTION_AUTHORIZATION"
    )

    policy = rows["WAVE18_PRODUCTION_FACTORY_CONTROL"]
    policy_value = policy["observed"]["value"]
    entry_policy = policy_value["entry_policy"]
    assert entry_policy["legacy_strict_exception_present"] is False
    assert entry_policy["strict_production_binding_expression"] == (
        "strict_production_binding = production_mode"
    )
    assert entry_policy["production_mode_expression"] == (
        "production_mode = scorer_factory is None or is_production_factory"
    )
    assert entry_policy["production_mode_used_for_verify"] is True
    assert entry_policy["production_mode_used_for_claim"] is True
    assert entry_policy["mixed_markers_fail_closed"] is True
    adapter_policy = policy_value["adapter_factory_separation"]
    assert adapter_policy["production_factory_has_is_production_seam"] is True
    assert adapter_policy["production_factory_has_test_double_marker"] is False
    assert adapter_policy["test_double_factory_has_is_test_double_seam"] is True
    assert adapter_policy["test_double_factory_has_is_test_double_factory"] is True
    assert adapter_policy["test_double_factory_has_production_marker"] is False
    assert policy_value["wave18_production_factory_tests"]["result"].startswith(
        "26 passed"
    )
    assert policy["runtime_verification"] == "SYNTHETIC_VERIFIED"

    store = rows["PRODUCTION_BINDING_STORE_IDENTITY"]
    store_value = store["observed"]["value"]
    assert store_value["approved_production_binding_store_identity_present"] is False
    assert store_value["bound_sf1c_approval_present"] is False
    assert store_value["sf1c_approval_artifact_paths"] == []
    assert store["runtime_verification"] == "RUNTIME_REQUIRED"


def test_identity_matrix_is_tab_separated_and_matches_report() -> None:
    report = _load_report()
    raw = MATRIX_PATH.read_text(encoding="utf-8")
    lines = raw.splitlines()
    assert lines
    assert lines[0].split("\t") == [
        "row_id",
        "domain",
        "subject",
        "observed_value",
        "observed_path",
        "observed_sha256",
        "additional_sources",
        "approval_scope",
        "runtime_verification",
        "discrepancy",
        "next_required_evidence",
        "owner_role",
        "blocking",
    ]
    assert " " not in lines[0], "matrix header must be tab-separated, not space-separated"
    with MATRIX_PATH.open(encoding="utf-8", newline="") as handle:
        matrix_rows = list(csv.DictReader(handle, delimiter="\t"))
    assert len(matrix_rows) == len(report["rows"]) == 21
    for matrix_row, report_row in zip(matrix_rows, report["rows"]):
        assert matrix_row["row_id"] == report_row["row_id"]
        assert matrix_row["domain"] == report_row["domain"]
        assert matrix_row["subject"] == report_row["subject"]
        assert json.loads(matrix_row["observed_value"]) == report_row["observed"][
            "value"
        ]
        assert matrix_row["observed_path"] == report_row["observed"]["path"]
        assert matrix_row["observed_sha256"] == report_row["observed"]["sha256"]
        assert json.loads(matrix_row["additional_sources"]) == report_row[
            "observed"
        ]["additional_sources"]
        assert json.loads(matrix_row["approval_scope"]) == report_row[
            "approval_scope"
        ]
        assert matrix_row["runtime_verification"] == report_row[
            "runtime_verification"
        ]
        assert matrix_row["discrepancy"] == " | ".join(report_row["discrepancy"])
        assert matrix_row["next_required_evidence"] == " | ".join(
            report_row["next_required_evidence"]
        )
        assert matrix_row["owner_role"] == report_row["owner_role"]
        assert matrix_row["blocking"] == (
            "true" if report_row["blocking"] else "false"
        )


def test_audit_report_is_reproducible_from_static_inputs() -> None:
    tool = _load_tool()
    stored = _load_report()
    rebuilt = tool.build_report(REPO_ROOT)
    assert rebuilt == stored
    assert stored["baseline"]["all_match"] is True
    assert stored["summary"]["row_count"] == 21
    assert stored["summary"]["cumulative_evaluator_calls"] == 104
    assert stored["summary"]["sf1c_execution_approval_present"] is False
    # The no-execution statement and README are present alongside the report.
    assert (EVIDENCE / "README.md").is_file()
    assert (EVIDENCE / "no-execution-statement.md").is_file()
    assert "No real SF-1C" in (EVIDENCE / "no-execution-statement.md").read_text(
        encoding="utf-8"
    )


def test_unconfirmed_and_blocking_items_cover_required_readiness_gaps() -> None:
    report = _load_report()
    unconfirmed_ids = {item["id"] for item in report["unconfirmed_items"]}
    assert {
        "UNCONFIRMED-RUNTIME-IDENTITY",
        "UNCONFIRMED-SCORER-IDENTITY",
        "UNCONFIRMED-WORKER",
        "UNCONFIRMED-PRODUCT-CONTEXT",
    } <= unconfirmed_ids
    assert "UNCONFIRMED-W18-REVIEW" not in unconfirmed_ids

    blocking_ids = {item["id"] for item in report["blocking_items"]}
    assert blocking_ids == {f"BLOCKER-0{i}" for i in range(1, 6)}
    blocking_row_ids = {
        row_id for item in report["blocking_items"] for row_id in item["rows"]
    }
    report_blocking_rows = set(report["summary"]["blocking_rows"])
    assert blocking_row_ids <= report_blocking_rows
    assert "SF1C_APPROVAL_ABSENCE" in report_blocking_rows
    assert "PRODUCTION_BINDING_STORE_IDENTITY" in report_blocking_rows
    assert "WAVE18_SYNTHETIC_SCOPE_CONCLUSION" not in report_blocking_rows
