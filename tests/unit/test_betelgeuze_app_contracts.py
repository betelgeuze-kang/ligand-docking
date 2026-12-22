from __future__ import annotations

import json
from pathlib import Path

import pytest

from betelgeuze_app.contracts import (
    RUN_RECEIPT_SCHEMA_VERSION,
    RUN_REQUEST_SCHEMA_VERSION,
    RunReceipt,
    RunRequest,
)


ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = ROOT / "docs" / "refactoring" / "contracts"


def _request_payload() -> dict:
    return {
        "schema_version": RUN_REQUEST_SCHEMA_VERSION,
        "request_id": "req-1",
        "lane": "P0",
        "capability_key": "product:docking_vertical_slice",
        "inputs": {"receptor": "r.pdb"},
        "config": {"seed": 0},
    }


def _receipt_payload() -> dict:
    return {
        "schema_version": RUN_RECEIPT_SCHEMA_VERSION,
        "run_id": "run-1",
        "request_id": "req-1",
        "capability_key": "product:docking_vertical_slice",
        "status": "blocked",
        "started_at": "2026-12-20T00:00:00Z",
        "finished_at": "2026-12-20T00:00:00Z",
        "code_revision": "",
        "artifacts": [
            {
                "path": "result.json",
                "sha256": "a" * 64,
                "size": 0,
                "media_type": "application/json",
            }
        ],
        "error": {"code": "not_enabled", "details": {"scope": "product"}},
    }


def _load_schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))


def test_contract_output_keys_match_schema_required_fields():
    request_schema = _load_schema("run-request.schema.json")
    receipt_schema = _load_schema("run-receipt.schema.json")
    request = RunRequest.from_dict(_request_payload())
    receipt = RunReceipt.from_dict(_receipt_payload())

    assert set(request.to_dict()) == set(request_schema["required"])
    assert set(receipt.to_dict()) == set(receipt_schema["required"])
    assert request_schema["additionalProperties"] is False
    assert receipt_schema["additionalProperties"] is False


def test_artifact_schema_matches_contract_validation():
    schema = _load_schema("run-receipt.schema.json")
    artifact = schema["properties"]["artifacts"]["items"]
    assert artifact["additionalProperties"] is True
    assert set(artifact["required"]) == {"path", "sha256"}
    assert artifact["properties"]["path"]["minLength"] == 1
    assert artifact["properties"]["sha256"]["pattern"] == "^[0-9a-f]{64}$"
    assert artifact["properties"]["size"] == {"type": "integer", "minimum": 0}
    assert "enum" not in schema["properties"]["status"]


def test_run_request_round_trip_and_serialization_shape():
    payload = _request_payload()
    request = RunRequest.from_dict(payload)
    assert request.to_dict() == payload
    assert request.to_dict()["inputs"] == payload["inputs"]


def test_run_receipt_round_trip_preserves_artifact_extras_and_error():
    payload = _receipt_payload()
    receipt = RunReceipt.from_dict(payload)
    assert receipt.to_dict() == payload
    assert receipt.to_dict()["artifacts"][0]["media_type"] == "application/json"
    assert receipt.to_dict()["error"] == payload["error"]


def test_receipt_accepts_future_nonempty_status_and_empty_code_revision():
    payload = _receipt_payload()
    payload["status"] = "a_future_owner_defined_status"
    payload["code_revision"] = ""
    assert RunReceipt.from_dict(payload).to_dict() == payload


def test_receipt_accepts_null_error_and_list_artifacts():
    payload = _receipt_payload()
    payload["error"] = None
    payload["artifacts"] = [{"path": "x", "sha256": "0" * 64}]
    receipt = RunReceipt.from_dict(payload)
    assert receipt.to_dict()["error"] is None
    assert receipt.to_dict()["artifacts"] == payload["artifacts"]


@pytest.mark.parametrize("field_name", sorted(_request_payload()))
def test_run_request_from_dict_rejects_missing_field(field_name):
    payload = _request_payload()
    payload.pop(field_name)
    with pytest.raises(ValueError, match="missing required fields"):
        RunRequest.from_dict(payload)


@pytest.mark.parametrize("field_name", sorted(_receipt_payload()))
def test_run_receipt_from_dict_rejects_missing_field(field_name):
    payload = _receipt_payload()
    payload.pop(field_name)
    with pytest.raises(ValueError, match="missing required fields"):
        RunReceipt.from_dict(payload)


@pytest.mark.parametrize("contract", [RunRequest, RunReceipt])
def test_from_dict_rejects_extra_top_level_fields(contract):
    payload = _request_payload() if contract is RunRequest else _receipt_payload()
    payload["unexpected"] = True
    with pytest.raises(ValueError, match="unexpected fields"):
        contract.from_dict(payload)


@pytest.mark.parametrize("contract", [RunRequest, RunReceipt])
def test_from_dict_rejects_non_mapping_payload(contract):
    with pytest.raises(ValueError, match="must be a mapping"):
        contract.from_dict(["not", "a", "mapping"])


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    [
        ("schema_version", "betelgeuze.run_request/9.9.9"),
        ("request_id", ""),
        ("request_id", "   "),
        ("request_id", 1),
        ("lane", ""),
        ("lane", None),
        ("capability_key", "\t"),
        ("inputs", None),
        ("inputs", []),
        ("inputs", "x"),
        ("config", []),
        ("config", 3),
    ],
)
def test_run_request_rejects_invalid_values(field_name, bad_value):
    payload = _request_payload()
    payload[field_name] = bad_value
    with pytest.raises(ValueError, match=field_name):
        RunRequest.from_dict(payload)


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    [
        ("schema_version", "betelgeuze.run_receipt/9.9.9"),
        ("run_id", ""),
        ("run_id", "   "),
        ("run_id", 1),
        ("request_id", ""),
        ("capability_key", " "),
        ("status", ""),
        ("status", "   "),
        ("status", 3),
        ("started_at", ""),
        ("finished_at", "\n"),
        ("code_revision", 0),
        ("error", []),
        ("error", "not-a-mapping"),
        ("artifacts", "not-a-sequence"),
        ("artifacts", None),
    ],
)
def test_run_receipt_rejects_invalid_values(field_name, bad_value):
    payload = _receipt_payload()
    payload[field_name] = bad_value
    with pytest.raises(ValueError, match=field_name):
        RunReceipt.from_dict(payload)


@pytest.mark.parametrize(
    "artifact",
    [
        {"path": "result.json"},
        {"sha256": "a" * 64},
        {"path": "", "sha256": "a" * 64},
        {"path": "   ", "sha256": "a" * 64},
        {"path": 7, "sha256": "a" * 64},
        {"path": "result.json", "sha256": "abc"},
        {"path": "result.json", "sha256": "a" * 63},
        {"path": "result.json", "sha256": "a" * 65},
        {"path": "result.json", "sha256": "A" * 64},
        {"path": "result.json", "sha256": "g" * 64},
        {"path": "result.json", "sha256": "a" * 64 + "\n"},
        {"path": "result.json", "sha256": 1},
        {"path": "result.json", "sha256": "a" * 64, "size": -1},
        {"path": "result.json", "sha256": "a" * 64, "size": 1.5},
        {"path": "result.json", "sha256": "a" * 64, "size": True},
        {"path": "result.json", "sha256": "a" * 64, "size": "1"},
    ],
)
def test_run_receipt_rejects_invalid_artifacts(artifact):
    payload = _receipt_payload()
    payload["artifacts"] = [artifact]
    with pytest.raises(ValueError, match="artifacts"):
        RunReceipt.from_dict(payload)


@pytest.mark.parametrize("artifact", [["not", "a", "mapping"], "x", None])
def test_run_receipt_rejects_non_mapping_artifact(artifact):
    payload = _receipt_payload()
    payload["artifacts"] = [artifact]
    with pytest.raises(ValueError, match="must be a mapping"):
        RunReceipt.from_dict(payload)
