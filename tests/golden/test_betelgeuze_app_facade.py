from __future__ import annotations

import json
from pathlib import Path

import pytest

from betelgeuze_app.capabilities import build_capability_snapshot
from betelgeuze_app.cli import main as cli_main
from betelgeuze_app.contracts import (
    CapabilityDescriptor,
    RunReceipt,
    RunRequest,
    canonical_json_bytes,
    canonical_json_sha256,
)
from betelgeuze_app.facade import UnifiedFacade


ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "tests" / "golden" / "facade_capability_golden.json"
GOLDEN_KEYS = (
    "registry_key",
    "producer",
    "status",
    "claim_state",
    "accounting_green",
    "scientific_validity_green",
    "execution_enabled",
    "internal_execution_enabled",
    "customer_execution_enabled",
    "claim_safe",
    "owner",
    "risk",
    "blockers",
)


def _projection(snapshot: dict) -> list[dict]:
    return [
        {key: row[key] for key in GOLDEN_KEYS}
        for row in snapshot["capabilities"]
    ]


def test_snapshot_is_deterministic_and_hashable():
    first = build_capability_snapshot(ROOT)
    second = build_capability_snapshot(ROOT)
    assert first == second
    without_hash = dict(first)
    without_hash.pop("snapshot_sha256")
    assert first["snapshot_sha256"] == canonical_json_sha256(without_hash)
    assert canonical_json_bytes(first) == canonical_json_bytes(second)


def test_snapshot_contains_both_producers_and_expected_rows():
    snapshot = build_capability_snapshot(ROOT)
    assert snapshot["producers"]["product"]["loaded"] is True
    assert snapshot["producers"]["product"]["verification_status"] == (
        "product_capability_matrix_verified"
    )
    assert snapshot["producers"]["product"]["capability_count"] == 13
    assert snapshot["producers"]["engine_v2"]["loaded"] is True
    assert snapshot["producers"]["engine_v2"]["capability_count"] == 45
    assert snapshot["summary"]["capability_count"] == 58
    keys = {row["registry_key"] for row in snapshot["capabilities"]}
    assert "product:contracts_core" in keys
    assert "engine_v2:v2_cpu_reference_orchestrator" in keys
    assert snapshot["policy"]["execution_enabled"] is False
    assert snapshot["policy"]["customer_execution_enabled"] is False


def test_all_facade_execution_flags_are_locked():
    snapshot = build_capability_snapshot(ROOT)
    rows = snapshot["capabilities"]
    assert all(row["execution_enabled"] is False for row in rows)
    assert all(row["customer_execution_enabled"] is False for row in rows)
    assert any(row["internal_execution_enabled"] is True for row in rows)
    assert snapshot["summary"]["execution_enabled_count"] == 0
    assert snapshot["summary"]["customer_execution_enabled_count"] == 0


def test_claim_safe_boundary_is_limited_to_restricted_product_rows():
    snapshot = build_capability_snapshot(ROOT)
    safe = {row["registry_key"] for row in snapshot["capabilities"] if row["claim_safe"]}
    assert safe == {
        "product:contracts_core",
        "product:topology_provenance",
        "product:nxn_guard",
        "product:ci_truthfulness",
        "product:docking_vertical_slice",
    }
    assert snapshot["summary"]["scientific_validity_green_count"] == 0


def test_golden_projection_matches_committed_snapshot():
    snapshot = build_capability_snapshot(ROOT)
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert _projection(snapshot) == golden


def test_missing_producer_roots_degrade_without_raising(tmp_path):
    snapshot = build_capability_snapshot(tmp_path, include_engine=False)
    assert snapshot["summary"]["capability_count"] == 0
    assert snapshot["producers"]["product"]["loaded"] is False
    assert snapshot["producers"]["engine_v2"]["loaded"] is False
    assert snapshot["policy"]["execution_enabled"] is False


def test_doctor_reports_read_only_surface_healthy():
    result = UnifiedFacade(ROOT).doctor()
    assert result["healthy"] is True
    statuses = {item["check"]: item["status"] for item in result["checks"]}
    assert statuses["product_capability_matrix_present"] == "pass"
    assert statuses["product_capability_matrix_verified"] == "pass"
    assert statuses["engine_v2_capability_producer"] == "pass"
    assert statuses["capability_execution_locked"] == "pass"


def test_cli_capabilities_and_status_are_json(capsys):
    assert cli_main(["capabilities"]) == 0
    capabilities = json.loads(capsys.readouterr().out)
    assert capabilities["summary"]["capability_count"] == 58
    assert cli_main(["status"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["snapshot_sha256"] == capabilities["snapshot_sha256"]
    assert status["policy"]["read_only"] is True


def test_cli_doctor_json_and_human_output(capsys):
    assert cli_main(["doctor", "--json"]) == 0
    doctor = json.loads(capsys.readouterr().out)
    assert doctor["healthy"] is True
    assert cli_main(["doctor"]) == 0
    text = capsys.readouterr().out
    assert "healthy=True" in text
    assert "capability_execution_locked: capabilities=58" in text


def test_pass_through_delegates_without_rewriting_arguments(monkeypatch):
    import betelgeuze_engine_v2.cli_dispatch as engine_dispatch
    import betelgeuze_product.cli as product_cli

    calls: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(product_cli, "main", lambda argv: calls.append(("product", argv)) or 7)
    monkeypatch.setattr(
        engine_dispatch,
        "main",
        lambda argv: calls.append(("engine", argv)) or 9,
    )
    facade = UnifiedFacade(ROOT)
    assert facade.product_main(["--status"]) == 7
    assert facade.engine_main(["verify-result", "bundle.json"], mode="dispatch") == 9
    assert calls == [
        ("product", ["--status"]),
        ("engine", ["verify-result", "bundle.json"]),
    ]


def test_run_contracts_are_serializable():
    request = RunRequest(
        request_id="req-1",
        lane="P0",
        capability_key="product:docking_vertical_slice",
        inputs={"receptor": "r.pdb"},
        config={"seed": 0},
    )
    receipt = RunReceipt(
        run_id="run-1",
        request_id="req-1",
        capability_key="product:docking_vertical_slice",
        status="blocked",
        started_at="2026-12-20T00:00:00Z",
        finished_at="2026-12-20T00:00:00Z",
        artifacts=({"path": "result.json", "sha256": "a" * 64},),
        error={"code": "not_enabled"},
    )
    assert request.to_dict()["inputs"] == {"receptor": "r.pdb"}
    assert receipt.to_dict()["status"] == "blocked"
    assert receipt.to_dict()["error"]["code"] == "not_enabled"


def test_capability_descriptor_refuses_execution_grant():
    with pytest.raises(ValueError, match="read-only"):
        CapabilityDescriptor(
            registry_key="product:x",
            capability_id="x",
            producer="product",
            domain="test",
            status="partial",
            claim_state="restricted_local_allowed",
            accounting_green=False,
            scientific_validity_green=False,
            execution_enabled=True,
            internal_execution_enabled=False,
            customer_execution_enabled=False,
            claim_safe=False,
            owner="test",
            risk="R3",
        )
