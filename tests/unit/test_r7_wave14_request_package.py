"""Wave 14 MAIN: static SF-1C request-package checks.

The package builder only reads metadata and hashes files.  These tests never
invoke a scorer, worker, proxy, or docking entry point.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
from betelgeuze_engine_v2.docking import r7_sf1b_sf1c_product_bridge as bridge
from tools.r7 import build_sf1c_wave14_request as builder


ROOT = Path(__file__).resolve().parents[2]


def _temp_package_dir() -> Path:
    return Path(
        tempfile.mkdtemp(
            prefix=".tmp-wave14-request-package-",
            dir=ROOT / "r7-evidence",
        )
    )


def test_build_request_package_is_static_non_executable_binding() -> None:
    package = builder.build_request_package(ROOT)
    request = package["request-draft.json"]
    artifacts = package["artifact-pins.json"]
    source_pins = package["source-pins.json"]
    runtime_pins = package["runtime-pins.json"]
    budget = package["budget-and-stop-conditions.json"]

    assert request["status"] == "DRAFT_BLOCKED"
    assert request["executable"] is False
    assert request["ready_for_approval"] is False
    assert request["authorization"]["granted"] is False
    assert request["authorization"]["explicit_user_approval"] is None
    assert request["candidate_ids"] == [
        "1gpk_159",
        "1gpk_182",
        "1gpk_194",
        "1gpk_231",
    ]
    assert request["candidate_count"] == 4
    assert request["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    assert request["gates"]["production"] == "HOLD"
    assert request["gates"]["cumulative_evaluator_calls"] == 104
    assert request["runner_binding"]["status"] == "NOT_CONSTRUCTED"
    assert request["product_binding"]["status"] == "INCOMPLETE"
    assert request["product_binding"]["approved_pocket"] is None
    assert request["product_binding"]["scorer_identity_pin"] is None
    assert request["product_binding"]["context_fingerprint_sha256"] is None
    assert request["sf1b_binding"]["role"] == "provenance_only_not_direct_bridge_input"

    assert request["contracts"]["entry"] == entry.SF1_ENTRY_CONTRACT
    assert request["contracts"]["scoring_request"] == entry.SF1_SCORING_REQUEST_CONTRACT
    assert request["contracts"]["execution_approval"] == (
        entry.SF1_EXECUTION_APPROVAL_CONTRACT
    )
    assert request["contracts"]["product_bridge"] == bridge.SF1C_PRODUCT_BRIDGE_CONTRACT

    assert artifacts["selection"]["file"]["sha256"] == (
        builder._sha256_file(ROOT / builder.SELECTION_REL)
    )
    serialization = source_pins["sources"][
        "betelgeuze_engine_v2/molecular/serialization.py"
    ]
    assert serialization["wave14_change_note"]
    adapter = source_pins["sources"][
        "betelgeuze_engine_v2/docking/external_real_scorer_adapter.py"
    ]
    assert adapter["wave14_change_note"]
    assert runtime_pins["review_status"] == "OBSERVED_NOT_APPROVED"
    assert runtime_pins["observed_build_info"]["approved"] is False
    assert budget["budget_document"]["max_scorer_calls"] == 4
    assert budget["evaluator_accounting"]["cumulative_before"] == 104
    assert budget["evaluator_accounting"]["allowed_for_this_draft"] == 0
    assert budget["evaluator_accounting"]["planned_if_explicitly_approved"] == 4
    assert budget["evaluator_accounting"]["max_retries"] == 0
    assert budget["evaluator_accounting"]["max_backfills"] == 0

    blocker_ids = {item["id"] for item in request["blockers"]}
    assert {
        "PIN-RUNTIME-IDENTITY",
        "PIN-SCORER-IDENTITY",
        "POCKET-AUTHORITY-001",
        "SF1C-REQUEST-001",
        "SF1C-APPROVAL-001",
        "PRODUCT-INTEGRATION-001",
        "RUNTIME-METADATA-REVIEW",
    } <= blocker_ids

    audit = request["data_contract_audit"]
    assert audit["report_file"]["sha256"] == builder._sha256_file(
        ROOT / builder.AGENT_A_AUDIT_REL
    )
    summary = audit["classification_summary"]
    assert summary["total_findings"] == 15
    assert summary["resolved_count"] == 5
    assert summary["remaining_blocker_count"] == 9
    assert summary["remaining_gap_count"] == 1
    assert set(summary["remaining_ids"]) <= blocker_ids
    assert audit["required_request_fields"]["candidates"][
        "required_candidate_ids"
    ] == request["candidate_ids"]
    assert "SF1B proposal_identities for product DockingProposal fingerprints" in (
        audit["required_request_fields"]["context_and_proposal"][
            "disallowed_substitutions"
        ]
    )

    resolved = {item["id"] for item in request["resolved_issues"]}
    assert "WORKER-STRICT-JSON-FIX" in resolved
    assert "SCORER-SOURCE-PIN-TYPO-FIX" in resolved


def test_write_read_and_verify_request_package_roundtrip() -> None:
    package_dir = _temp_package_dir()
    try:
        builder.write_request_package(package_dir, ROOT, replace=True)
        assert builder.verify_request_package(package_dir, ROOT) == []
        names = sorted(path.name for path in package_dir.iterdir() if path.is_file())
        assert names == [
            "FILE-SHA.tsv",
            "README.md",
            "artifact-pins.json",
            "budget-and-stop-conditions.json",
            "request-draft.json",
            "runtime-pins.json",
            "source-pins.json",
        ]
        request = json.loads(
            (package_dir / "request-draft.json").read_text(encoding="utf-8")
        )
        assert request["status"] == "DRAFT_BLOCKED"
        manifest_lines = (package_dir / "FILE-SHA.tsv").read_text(
            encoding="utf-8"
        ).splitlines()
        assert len(manifest_lines) == 7
    finally:
        shutil.rmtree(package_dir, ignore_errors=True)


def test_verify_request_package_detects_executable_or_pin_tampering() -> None:
    package_dir = _temp_package_dir()
    try:
        builder.write_request_package(package_dir, ROOT, replace=True)
        request_path = package_dir / "request-draft.json"
        original = request_path.read_text(encoding="utf-8")
        payload = json.loads(original)
        payload["executable"] = True
        payload["candidate_ids"] = ["1gpk_159", "1gpk_182", "1gpk_194", "1gpk_999"]
        request_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        errors = builder.verify_request_package(package_dir, ROOT)
        assert any("executable" in error for error in errors)
        assert any("candidate" in error.lower() for error in errors)

        request_path.write_text(original, encoding="utf-8")
        source_path = package_dir / "source-pins.json"
        source_payload = json.loads(source_path.read_text(encoding="utf-8"))
        source_payload["sources"]["betelgeuze_engine_v2/docking/scorer_v1.py"][
            "sha256"
        ] = "0" * 64
        source_path.write_text(
            json.dumps(source_payload, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        errors = builder.verify_request_package(package_dir, ROOT)
        assert any("source pin mismatch" in error for error in errors)
        assert any("package file SHA mismatch" in error for error in errors)
    finally:
        shutil.rmtree(package_dir, ignore_errors=True)
