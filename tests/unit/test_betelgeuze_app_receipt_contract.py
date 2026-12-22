from __future__ import annotations

import copy

import pytest

from betelgeuze_app.contracts import RUN_RECEIPT_SCHEMA_VERSION, RunReceipt
from betelgeuze_app.receipt_contract import (
    ALLOWED_STATUSES,
    ReceiptContractError,
    validate_run_receipt,
)


def _artifact(path: str = "result.json", **extra) -> dict:
    value = {"path": path, "sha256": "a" * 64, "size": 1}
    value.update(extra)
    return value


def _payload(status: str = "blocked", *, with_error: bool = True) -> dict:
    if with_error and status != "succeeded":
        error_value = {"code": "not_enabled", "message": "historical fixture"}
    else:
        error_value = None
    return {
        "schema_version": RUN_RECEIPT_SCHEMA_VERSION,
        "run_id": "run-1",
        "request_id": "req-1",
        "capability_key": "product:docking_vertical_slice",
        "status": status,
        "started_at": "2026-12-20T00:00:00Z",
        "finished_at": "2026-12-20T00:00:01Z",
        "code_revision": "",
        "artifacts": [_artifact(media_type="application/json")],
        "error": error_value,
    }


def test_all_terminal_statuses_are_allowed() -> None:
    assert ALLOWED_STATUSES == {"succeeded", "failed", "cancelled", "blocked"}
    for status in ("succeeded", "failed", "cancelled", "blocked"):
        validated = validate_run_receipt(_payload(status))
        assert isinstance(validated, RunReceipt)
        assert validated.status == status


@pytest.mark.parametrize("error", [{"code": "boom"}, {}])
def test_succeeded_rejects_any_error(error) -> None:
    payload = _payload("succeeded")
    payload["error"] = error
    with pytest.raises(ReceiptContractError) as exc_info:
        validate_run_receipt(payload)
    assert exc_info.value.code in {"success_with_error", "invalid_error"}


@pytest.mark.parametrize("status", ["failed", "cancelled"])
@pytest.mark.parametrize("error", [None, {}])
def test_failure_statuses_require_non_empty_error(status, error) -> None:
    payload = _payload(status)
    payload["error"] = error
    with pytest.raises(ReceiptContractError) as exc_info:
        validate_run_receipt(payload)
    assert exc_info.value.code == "error_required" or exc_info.value.code == "invalid_error"


@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_failure_statuses_accept_error_without_code(status) -> None:
    payload = _payload(status)
    payload["error"] = {"message": "owner-defined error"}
    assert validate_run_receipt(payload).status == status


def test_blocked_allows_null_error_to_preserve_historical_valid_receipts() -> None:
    # Existing test_receipt_accepts_null_error_and_list_artifacts uses blocked
    # with error=None; this semantic profile is additive and must not reject
    # that already-valid wire payload.
    payload = _payload("blocked")
    payload["error"] = None
    assert validate_run_receipt(payload).to_dict() == payload


def test_unknown_status_requires_explicit_compatibility_mode() -> None:
    payload = _payload("a_future_owner_defined_status")
    # The structural contract (unchanged) still accepts the historical fixture.
    assert RunReceipt.from_dict(payload).status == "a_future_owner_defined_status"
    with pytest.raises(ReceiptContractError) as exc_info:
        validate_run_receipt(payload)
    assert exc_info.value.code == "unknown_status"

    validated = validate_run_receipt(payload, allow_unknown_status=True)
    assert validated.status == "a_future_owner_defined_status"


@pytest.mark.parametrize("status", ["pending", "queued", "running"])
def test_known_nonterminal_statuses_are_rejected_even_in_compatibility_mode(
    status,
) -> None:
    payload = _payload(status)
    for allow_unknown_status in (False, True):
        with pytest.raises(ReceiptContractError) as exc_info:
            validate_run_receipt(
                payload,
                allow_unknown_status=allow_unknown_status,
            )
        assert exc_info.value.code == "non_terminal_status"


@pytest.mark.parametrize(
    ("started_at", "finished_at", "code"),
    [
        ("2026-12-20T00:00:00", "2026-12-20T00:00:01", "timezone_required"),
        ("2026-12-20", "2026-12-20T00:00:01Z", "timezone_required"),
        ("not-a-timestamp", "2026-12-20T00:00:01Z", "invalid_timestamp"),
        ("2026-12-20T00:00:01Z", "2026-12-20T00:00:00Z", "timestamp_order"),
        ("2026-12-20T00:00:00+09:00", "2026-12-19T14:59:59Z", "timestamp_order"),
    ],
)
def test_invalid_or_naive_or_reversed_timestamps_are_rejected(
    started_at, finished_at, code
) -> None:
    payload = _payload()
    payload["started_at"] = started_at
    payload["finished_at"] = finished_at
    with pytest.raises(ReceiptContractError) as exc_info:
        validate_run_receipt(payload)
    assert exc_info.value.code == code


@pytest.mark.parametrize(
    ("started_at", "finished_at"),
    [
        ("2026-12-20T00:00:00Z", "2026-12-20T00:00:00Z"),
        ("2026-12-20T00:00:00+09:00", "2026-12-19T15:00:01Z"),
        ("2026-12-20T00:00:00+09:00", "2026-12-20T00:00:00+09:00"),
    ],
)
def test_aware_and_ordered_timestamps_are_accepted(started_at, finished_at) -> None:
    payload = _payload()
    payload["started_at"] = started_at
    payload["finished_at"] = finished_at
    assert validate_run_receipt(payload).finished_at == finished_at


def test_duplicate_artifact_paths_are_rejected() -> None:
    payload = _payload()
    payload["artifacts"] = [_artifact("result.json"), _artifact("result.json")]
    with pytest.raises(ReceiptContractError) as exc_info:
        validate_run_receipt(payload)
    assert exc_info.value.code == "duplicate_artifact_path"


def test_distinct_artifact_paths_are_accepted_and_extras_preserved() -> None:
    payload = _payload("failed")
    payload["error"] = {"code": "execution_failed"}
    payload["artifacts"] = [
        _artifact("partial/a.json", media_type="application/json"),
        _artifact("partial/b.json"),
    ]
    validated = validate_run_receipt(payload)
    assert validated.to_dict()["artifacts"] == payload["artifacts"]


@pytest.mark.parametrize("status", ["succeeded", "failed", "cancelled", "blocked"])
def test_empty_artifacts_are_allowed_for_all_terminal_statuses(status) -> None:
    payload = _payload(status)
    payload["artifacts"] = []
    assert validate_run_receipt(payload).artifacts == []


@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_failed_and_cancelled_receipts_may_carry_partial_artifacts(status) -> None:
    payload = _payload(status)
    payload["artifacts"] = [_artifact("partial-output.json")]
    validated = validate_run_receipt(payload)
    assert validated.status == status
    assert validated.to_dict()["artifacts"][0]["path"] == "partial-output.json"


def test_structural_errors_keep_their_existing_message_and_are_wrapped() -> None:
    payload = _payload()
    payload.pop("run_id")
    with pytest.raises(ReceiptContractError) as exc_info:
        validate_run_receipt(payload)
    assert exc_info.value.code == "invalid_receipt_structure"
    assert "missing required fields" in str(exc_info.value)

    payload = _payload()
    payload["artifacts"] = [
        {"path": "result.json", "sha256": "abc"},
    ]
    with pytest.raises(ReceiptContractError) as exc_info:
        validate_run_receipt(payload)
    assert exc_info.value.code == "invalid_receipt_structure"
    assert "sha256" in str(exc_info.value)


def test_error_code_must_be_nonempty_when_present() -> None:
    payload = _payload("failed")
    for code in ("", "   ", None, 0, False, [], {}):
        payload["error"] = {"code": code}
        with pytest.raises(ReceiptContractError) as exc_info:
            validate_run_receipt(payload)
        assert exc_info.value.code == "invalid_error_code"

    payload["error"] = {"code": "execution_failed"}
    assert validate_run_receipt(payload).status == "failed"


def test_run_receipt_object_is_structurally_revalidated_after_mutation() -> None:
    payload = _payload("failed")
    payload["error"] = {"code": "execution_failed"}
    receipt = RunReceipt.from_dict(payload)
    receipt.artifacts[0]["sha256"] = "not-a-valid-digest"

    with pytest.raises(ReceiptContractError) as object_exc:
        validate_run_receipt(receipt)
    assert object_exc.value.code == "invalid_receipt_structure"

    mapping_payload = copy.deepcopy(payload)
    mapping_payload["artifacts"][0]["sha256"] = "not-a-valid-digest"
    with pytest.raises(ReceiptContractError) as mapping_exc:
        validate_run_receipt(mapping_payload)
    assert mapping_exc.value.code == object_exc.value.code


def test_artifact_key_value_pair_list_mutation_is_rejected_like_mapping() -> None:
    payload = _payload("failed")
    payload["error"] = {"code": "execution_failed"}
    receipt = RunReceipt.from_dict(payload)
    pairs = list(receipt.artifacts[0].items())
    receipt.artifacts[0] = pairs

    with pytest.raises(ReceiptContractError) as object_exc:
        validate_run_receipt(receipt)
    assert object_exc.value.code == "invalid_receipt_structure"

    mapping_payload = copy.deepcopy(payload)
    mapping_payload["artifacts"][0] = list(pairs)
    with pytest.raises(ReceiptContractError) as mapping_exc:
        validate_run_receipt(mapping_payload)
    assert mapping_exc.value.code == object_exc.value.code


def test_run_receipt_object_returns_unchanged_instance() -> None:
    receipt = RunReceipt.from_dict(_payload("blocked"))
    original = copy.deepcopy(receipt.to_dict())
    validated = validate_run_receipt(receipt)
    assert validated is receipt
    assert validated.to_dict() == original


def test_existing_golden_receipt_shape_passes_semantics() -> None:
    # Same shape as tests/golden/test_betelgeuze_app_facade.py's historical
    # fixture: blocked, error present, one artifact without a size.
    payload = {
        "schema_version": RUN_RECEIPT_SCHEMA_VERSION,
        "run_id": "run-1",
        "request_id": "req-1",
        "capability_key": "product:docking_vertical_slice",
        "status": "blocked",
        "started_at": "2026-12-20T00:00:00Z",
        "finished_at": "2026-12-20T00:00:00Z",
        "code_revision": "",
        "artifacts": [{"path": "result.json", "sha256": "a" * 64}],
        "error": {"code": "not_enabled"},
    }
    assert validate_run_receipt(payload).to_dict() == payload


def test_invalid_receipt_object_type_is_rejected() -> None:
    with pytest.raises(ReceiptContractError) as exc_info:
        validate_run_receipt(["not-a-receipt"])  # type: ignore[arg-type]
    assert exc_info.value.code == "invalid_receipt"
