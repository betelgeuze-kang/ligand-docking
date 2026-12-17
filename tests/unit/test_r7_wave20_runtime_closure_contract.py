"""Wave 20 runtime-closure contract tests (static, synthetic, no execution).

All fixtures are copied into ``tmp_path``. The frozen Wave 19 report is read
only; no scorer, native extension, worker, bridge, CASF, docking, molecular,
or evaluator path is invoked.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = ROOT / "tools/r7/sf1c_wave20_runtime_closure_contract.py"
NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
NOT_BEFORE = "2026-12-16T00:00:00Z"
EXPIRES_AT = "2026-12-17T00:00:00Z"


def _load_contract():
    spec = importlib.util.spec_from_file_location(
        "sf1c_wave20_runtime_closure_contract_under_test", TOOL_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONTRACT = _load_contract()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _binding() -> dict[str, Any]:
    return {
        "target_id": "1gpk",
        "candidate_ids": ["1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231"],
        "input_identity": {
            "wave14_manifest_sha256": "a" * 64,
            "wave14_request_draft_sha256": "b" * 64,
            "wave16_revalidation_sha256": "c" * 64,
            "wave18_data_contract_sha256": "d" * 64,
            "wave19_closure_criteria_sha256": "e" * 64,
            "wave19_runtime_readiness_sha256": CONTRACT.HISTORICAL_READINESS_SHA256,
        },
    }


def _validity() -> dict[str, Any]:
    return {"not_before": NOT_BEFORE, "expires_at": EXPIRES_AT, "revoked": False}


def _item_fields(item_id: str, kind: str) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "item_kind": kind,
        "approval_status": "APPROVED",
        "approval_id": f"synthetic-approval:{item_id}",
        "evidence_scope": CONTRACT.SYNTHETIC_EVIDENCE_SCOPE,
        "evidence_origin": "SYNTHETIC_TEST_FIXTURE",
        "target_binding": _binding(),
        "validity": _validity(),
        "verification_method": "synthetic-static-closure-fixture",
    }


def _receipt(item_id: str, kind: str) -> dict[str, Any]:
    receipt = {"schema": CONTRACT.RECEIPT_SCHEMA, "schema_version": "1.0.0"}
    receipt.update(_item_fields(item_id, kind))
    receipt["verification_result"] = "PASS"
    return receipt


def _verification_item(
    item_id: str, kind: str, receipt_path: str
) -> dict[str, Any]:
    item = {
        "verification_contract": CONTRACT.VERIFICATION_RECORD_CONTRACT,
    }
    item.update(_item_fields(item_id, kind))
    item["verification_result"] = "PASS"
    item["evidence_path"] = receipt_path
    item["evidence_sha256"] = "0" * 64
    return item


@dataclass
class Fixture:
    root: Path
    historical_sha: str
    receipts: dict[str, dict[str, Any]] = field(default_factory=dict)
    verification: dict[str, Any] = field(default_factory=dict)
    mapping: dict[str, Any] = field(default_factory=dict)
    receipt_rel: dict[str, str] = field(default_factory=dict)

    def receipt_path(self, item_id: str) -> Path:
        return self.root / self.receipt_rel[item_id]

    def write_receipts_and_reseal(self) -> None:
        """Write receipts and recompute all receipt hashes and links."""
        for item_id, receipt in self.receipts.items():
            path = self.receipt_path(item_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            data = (json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n").encode()
            path.write_bytes(data)
            digest = _sha(data)
            for ver_item in self.verification["items"]:
                if ver_item["item_id"] == item_id:
                    ver_item["evidence_sha256"] = digest
            for map_item in self.mapping["items"]:
                if map_item["item_id"] == item_id:
                    map_item["verification_evidence_sha256"] = digest
        self.write_verification(reseal_mapping=True)
        self.write_mapping()

    def write_verification(self, *, reseal_mapping: bool = True) -> None:
        path = self.root / CONTRACT.RUNTIME_VERIFICATION_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        data = (json.dumps(self.verification, ensure_ascii=False, indent=2) + "\n").encode()
        path.write_bytes(data)
        if reseal_mapping:
            self.mapping["verification_sha256"] = _sha(data)

    def write_mapping(self) -> None:
        path = self.root / CONTRACT.RUNTIME_CLOSURE_MAPPING_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        data = (json.dumps(self.mapping, ensure_ascii=False, indent=2) + "\n").encode()
        path.write_bytes(data)


def _make_fixture(tmp_path: Path, *, include_followup: bool = True) -> Fixture:
    root = tmp_path / "evidence-root"
    historical_source = ROOT / CONTRACT.HISTORICAL_READINESS_REL
    historical_bytes = historical_source.read_bytes()
    historical_dest = root / CONTRACT.HISTORICAL_READINESS_REL
    historical_dest.parent.mkdir(parents=True, exist_ok=True)
    historical_dest.write_bytes(historical_bytes)
    historical_sha = _sha(historical_bytes)
    assert historical_sha == CONTRACT.HISTORICAL_READINESS_SHA256

    receipt_rel: dict[str, str] = {}
    receipts: dict[str, dict[str, Any]] = {}
    ver_items: list[dict[str, Any]] = []
    map_items: list[dict[str, Any]] = []
    for item_id, kind in CONTRACT.HISTORICAL_ITEM_SPECS:
        relative = (
            "r7-evidence/r7-sf1c-wave20-runtime-closure/receipts/"
            f"{item_id.lower()}.json"
        )
        receipt_rel[item_id] = relative
        receipts[item_id] = _receipt(item_id, kind)
        ver_items.append(_verification_item(item_id, kind, relative))
        map_items.append(
            {
                "item_id": item_id,
                "item_kind": kind,
                "closure_status": "CLOSED",
                "verification_result": "PASS",
                "closure_basis": "synthetic unit fixture", 
                "verification_evidence_sha256": "0" * 64,
            }
        )

    verification = {
        "schema": CONTRACT.VERIFICATION_SCHEMA,
        "schema_version": "1.0.0",
        "wave": 20,
        "evidence_scope": CONTRACT.SYNTHETIC_EVIDENCE_SCOPE,
        "generated_by": "tests/unit/test_r7_wave20_runtime_closure_contract.py",
        "no_execution_statement": "Synthetic static fixture only; no execution.",
        "evaluator_cumulative_calls": 104,
        "historical_readiness_sha256": historical_sha,
        "contract": CONTRACT.VERIFICATION_RECORD_CONTRACT,
        "items": ver_items,
    }
    mapping = {
        "schema": CONTRACT.CLOSURE_MAPPING_SCHEMA,
        "schema_version": "1.0.0",
        "wave": 20,
        "evidence_scope": CONTRACT.SYNTHETIC_EVIDENCE_SCOPE,
        "historical_readiness_sha256": historical_sha,
        "verification_sha256": "0" * 64,
        "contract": "1.0.0",
        "items": map_items,
    }
    fixture = Fixture(
        root=root,
        historical_sha=historical_sha,
        receipts=receipts,
        verification=verification,
        mapping=mapping,
        receipt_rel=receipt_rel,
    )
    if include_followup:
        fixture.write_receipts_and_reseal()
    return fixture


def _verify(
    fixture: Fixture,
    *,
    expected_scope: str = CONTRACT.SYNTHETIC_EVIDENCE_SCOPE,
    expected_binding: dict[str, Any] | None = None,
    now_utc: datetime = NOW,
    **kwargs: Any,
) -> dict[str, Any]:
    return CONTRACT.verify_runtime_closure(
        fixture.root,
        expected_scope=expected_scope,
        expected_binding=expected_binding if expected_binding is not None else _binding(),
        now_utc=now_utc,
        **kwargs,
    )


def _assert_not_closed(result: dict[str, Any], item_id: str | None = None) -> None:
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_CLOSURE_INVALID
    if item_id is not None:
        assert item_id not in result["closed_item_ids"]
        assert item_id in result["unclosed_item_ids"]


def test_historical_readiness_is_pinned_and_blocked() -> None:
    result = CONTRACT.verify_historical_runtime_readiness(ROOT)
    assert result["ok"] is True
    assert result["valid"] is True
    assert result["status"] == CONTRACT.STATUS_HISTORICAL_PRESERVED
    assert result["sha256"] == CONTRACT.HISTORICAL_READINESS_SHA256
    assert result["evaluator_cumulative_calls"] == 104
    assert result["row_count"] == 21
    assert result["unconfirmed_item_ids"] == [
        item for item, _ in CONTRACT.HISTORICAL_UNCONFIRMED_ITEMS
    ]
    assert result["blocking_item_ids"] == [
        item for item, _ in CONTRACT.HISTORICAL_BLOCKING_ITEMS
    ]
    assert len(result["all_item_ids"]) == 9


def test_default_real_followup_evidence_remains_absent() -> None:
    verification = ROOT / CONTRACT.RUNTIME_VERIFICATION_REL
    mapping = ROOT / CONTRACT.RUNTIME_CLOSURE_MAPPING_REL
    assert not verification.exists()
    assert not mapping.exists()
    result = CONTRACT.verify_runtime_closure(
        ROOT,
        expected_scope=CONTRACT.REAL_EVIDENCE_SCOPE,
        expected_binding=_binding(),
        now_utc=NOW,
    )
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_MISSING_CLOSURE
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False
    assert result["errors"] == []
    assert result["closed_item_ids"] == []
    assert result["unclosed_item_ids"] == [
        item for item, _ in CONTRACT.HISTORICAL_ITEM_SPECS
    ]
    assert [entry["item_id"] for entry in result["missing_items"]] == [
        item for item, _ in CONTRACT.HISTORICAL_ITEM_SPECS
    ]


def test_valid_synthetic_closure_of_all_nine_items(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    result = _verify(fixture)
    assert result["met"] is True
    assert result["status"] == CONTRACT.STATUS_CLOSURE_VERIFIED
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is True
    assert result["errors"] == []
    assert result["closed_item_ids"] == [
        item for item, _ in CONTRACT.HISTORICAL_ITEM_SPECS
    ]
    assert result["unclosed_item_ids"] == []
    assert result["missing_items"] == []
    # Closure never grants approval or execution authority.
    assert "approval_issued" not in result
    assert "execution_authorized" not in result


def test_future_closure_with_empty_unconfirmed_and_blocking_lists(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    fixture.verification["unconfirmed_items"] = []
    fixture.verification["blocking_items"] = []
    fixture.mapping["unconfirmed_items"] = []
    fixture.mapping["blocking_items"] = []
    fixture.write_verification()
    fixture.write_mapping()
    result = _verify(fixture)
    assert result["met"] is True
    assert result["errors"] == []


@pytest.mark.parametrize("missing", ["verification", "mapping", "both"])
def test_missing_followup_returns_missing_without_raising(
    tmp_path: Path, missing: str
) -> None:
    fixture = _make_fixture(tmp_path)
    if missing in ("verification", "both"):
        (fixture.root / CONTRACT.RUNTIME_VERIFICATION_REL).unlink()
    if missing in ("mapping", "both"):
        (fixture.root / CONTRACT.RUNTIME_CLOSURE_MAPPING_REL).unlink()
    result = _verify(fixture)
    assert result["met"] is False
    assert result["status"] == CONTRACT.STATUS_MISSING_CLOSURE
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False
    assert result["errors"] == []
    assert result["closed_item_ids"] == []
    assert len(result["unclosed_item_ids"]) == 9
    assert len(result["missing_items"]) == 9


def test_historical_mutation_is_rejected_even_when_links_are_resealed(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    historical_path = fixture.root / CONTRACT.HISTORICAL_READINESS_REL
    historical = json.loads(historical_path.read_text())
    historical["summary"]["state"] = "CLOSED"
    data = (json.dumps(historical, ensure_ascii=False, indent=2) + "\n").encode()
    historical_path.write_bytes(data)
    new_sha = _sha(data)
    fixture.verification["historical_readiness_sha256"] = new_sha
    fixture.mapping["historical_readiness_sha256"] = new_sha
    fixture.mapping["verification_sha256"] = _sha(
        (json.dumps(fixture.verification, ensure_ascii=False, indent=2) + "\n").encode()
    )
    fixture.write_verification()
    fixture.write_mapping()

    historical_result = CONTRACT.verify_historical_runtime_readiness(fixture.root)
    assert historical_result["valid"] is False
    assert historical_result["status"] == CONTRACT.STATUS_HISTORICAL_INVALID
    assert any("sha256_mismatch" in error for error in historical_result["errors"])

    result = _verify(fixture)
    _assert_not_closed(result)
    assert "historical" in result["errors"][0] or any(
        "historical" in error for error in result["errors"]
    )
    assert result["closed_item_ids"] == []


@pytest.mark.parametrize(
    "target",
    [
        "verification_missing",
        "verification_duplicate",
        "verification_unknown",
        "mapping_missing",
        "mapping_duplicate",
        "mapping_unknown",
        "verification_empty",
        "mapping_empty",
    ],
)
def test_incomplete_duplicate_or_unknown_item_sets_are_rejected(
    tmp_path: Path, target: str
) -> None:
    fixture = _make_fixture(tmp_path)
    if target == "verification_missing":
        fixture.verification["items"].pop()
    elif target == "verification_duplicate":
        fixture.verification["items"].append(copy.deepcopy(fixture.verification["items"][0]))
    elif target == "verification_unknown":
        unknown = copy.deepcopy(fixture.verification["items"][0])
        unknown["item_id"] = "UNKNOWN-OPEN-ITEM"
        fixture.verification["items"].append(unknown)
    elif target == "mapping_missing":
        fixture.mapping["items"].pop()
    elif target == "mapping_duplicate":
        fixture.mapping["items"].append(copy.deepcopy(fixture.mapping["items"][0]))
    elif target == "mapping_unknown":
        unknown = copy.deepcopy(fixture.mapping["items"][0])
        unknown["item_id"] = "UNKNOWN-OPEN-ITEM"
        fixture.mapping["items"].append(unknown)
    elif target == "verification_empty":
        fixture.verification["items"] = []
    elif target == "mapping_empty":
        fixture.mapping["items"] = []
    fixture.write_verification()
    fixture.write_mapping()
    result = _verify(fixture)
    _assert_not_closed(result)
    assert result["semantic_verified"] is False
    if target.startswith("verification"):
        assert result["hash_verified"] is False


def test_non_closed_mapping_status_and_fail_result_do_not_close(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    fixture.mapping["items"][0]["closure_status"] = "OPEN"
    fixture.write_mapping()
    result = _verify(fixture)
    _assert_not_closed(result, fixture.mapping["items"][0]["item_id"])
    assert result["semantic_verified"] is False
    assert len(result["closed_item_ids"]) == 8


def test_non_approved_or_missing_approval_is_rejected(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    item_id = fixture.verification["items"][0]["item_id"]
    fixture.verification["items"][0]["approval_status"] = "PENDING"
    fixture.receipts[item_id]["approval_status"] = "PENDING"
    fixture.write_receipts_and_reseal()
    result = _verify(fixture)
    _assert_not_closed(result, item_id)
    assert result["semantic_verified"] is False
    assert result["hash_verified"] is True

    fixture2 = _make_fixture(tmp_path / "second")
    fixture2.verification["items"][0]["approval_id"] = ""
    fixture2.write_verification()
    result2 = _verify(fixture2)
    _assert_not_closed(result2, fixture2.verification["items"][0]["item_id"])


@pytest.mark.parametrize(
    "mutation",
    [
        "wrong_target",
        "wrong_candidate_order",
        "extra_candidate",
        "wrong_input_identity",
        "missing_target",
    ],
)
def test_wrong_target_candidate_or_input_binding_is_rejected(
    tmp_path: Path, mutation: str
) -> None:
    fixture = _make_fixture(tmp_path)
    binding = _binding()
    if mutation == "wrong_target":
        binding["target_id"] = "2xyz"
    elif mutation == "wrong_candidate_order":
        binding["candidate_ids"] = list(reversed(binding["candidate_ids"]))
    elif mutation == "extra_candidate":
        binding["candidate_ids"] = binding["candidate_ids"] + ["1gpk_999"]
    elif mutation == "wrong_input_identity":
        binding["input_identity"]["wave14_manifest_sha256"] = "f" * 64
    elif mutation == "missing_target":
        binding.pop("target_id")
    fixture.verification["items"][0]["target_binding"] = binding
    fixture.receipts[fixture.verification["items"][0]["item_id"]]["target_binding"] = copy.deepcopy(binding)
    fixture.write_receipts_and_reseal()
    result = _verify(fixture)
    _assert_not_closed(result, fixture.verification["items"][0]["item_id"])
    assert result["semantic_verified"] is False
    assert result["hash_verified"] is True


def test_synthetic_scope_or_origin_promotion_is_rejected(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    # Synthetic fixture under an expected-real verification run is rejected.
    result = _verify(fixture, expected_scope=CONTRACT.REAL_EVIDENCE_SCOPE)
    _assert_not_closed(result)
    assert result["semantic_verified"] is False
    assert result["hash_verified"] is True

    # Promoting one receipt to REAL_EXTERNAL while expected_scope is synthetic.
    item_id = fixture.verification["items"][0]["item_id"]
    fixture.receipts[item_id]["evidence_origin"] = "REAL_EXTERNAL"
    fixture.write_receipts_and_reseal()
    result2 = _verify(fixture)
    _assert_not_closed(result2, item_id)
    assert result2["semantic_verified"] is False


@pytest.mark.parametrize(
    "mutation",
    [
        "verification_schema",
        "verification_contract",
        "verification_version",
        "mapping_schema",
        "mapping_contract",
        "mapping_version",
        "receipt_schema",
        "receipt_version",
    ],
)
def test_wrong_schema_or_contract_is_rejected(tmp_path: Path, mutation: str) -> None:
    fixture = _make_fixture(tmp_path)
    if mutation == "verification_schema":
        fixture.verification["schema"] = "r7-sf1c-wave20-runtime-verification/0.9.0"
        fixture.write_verification()
    elif mutation == "verification_contract":
        fixture.verification["contract"] = "r7-sf1c-wave20-runtime-verification-record/0.9.0"
        fixture.write_verification()
    elif mutation == "verification_version":
        fixture.verification["schema_version"] = "2.0.0"
        fixture.write_verification()
    elif mutation == "mapping_schema":
        fixture.mapping["schema"] = "r7-sf1c-wave20-runtime-closure-mapping/0.9.0"
        fixture.write_mapping()
    elif mutation == "mapping_contract":
        fixture.mapping["contract"] = "unsupported-contract"
        fixture.write_mapping()
    elif mutation == "mapping_version":
        fixture.mapping["schema_version"] = "2.0.0"
        fixture.write_mapping()
    elif mutation == "receipt_schema":
        item_id = next(iter(fixture.receipts))
        fixture.receipts[item_id]["schema"] = "r7-sf1c-wave20-runtime-verification-receipt/0.9.0"
        fixture.write_receipts_and_reseal()
    elif mutation == "receipt_version":
        item_id = next(iter(fixture.receipts))
        fixture.receipts[item_id]["schema_version"] = "2.0.0"
        fixture.write_receipts_and_reseal()
    result = _verify(fixture)
    _assert_not_closed(result)
    assert result["semantic_verified"] is False


@pytest.mark.parametrize(
    "mutation",
    ["expired", "not_yet_valid", "revoked", "revoked_string", "expires_before_start"],
)
def test_invalid_validity_window_or_strict_revocation_is_rejected(
    tmp_path: Path, mutation: str
) -> None:
    fixture = _make_fixture(tmp_path)
    item_id = fixture.verification["items"][0]["item_id"]
    validity = _validity()
    if mutation == "expired":
        validity["expires_at"] = "2026-12-16T11:59:59Z"
    elif mutation == "not_yet_valid":
        validity["not_before"] = "2026-12-16T12:00:01Z"
    elif mutation == "revoked":
        validity["revoked"] = True
    elif mutation == "revoked_string":
        validity["revoked"] = "false"
    elif mutation == "expires_before_start":
        validity["expires_at"] = "2026-12-15T23:59:59Z"
    fixture.verification["items"][0]["validity"] = validity
    fixture.receipts[item_id]["validity"] = copy.deepcopy(validity)
    fixture.write_receipts_and_reseal()
    result = _verify(fixture)
    _assert_not_closed(result, item_id)
    assert result["semantic_verified"] is False


def test_receipt_hash_mismatch_is_distinct_from_semantic_validity(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    item_id = fixture.verification["items"][0]["item_id"]
    path = fixture.receipt_path(item_id)
    path.write_bytes(path.read_bytes() + b" ")
    result = _verify(fixture)
    _assert_not_closed(result, item_id)
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is True
    item = next(entry for entry in result["items"] if entry["item_id"] == item_id)
    assert item["receipt_hash_verified"] is False
    assert item["closed"] is False


def test_matching_receipt_hash_with_semantic_violation_is_rejected(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    item_id = fixture.verification["items"][0]["item_id"]
    fixture.receipts[item_id]["approval_status"] = "REJECTED"
    fixture.verification["items"][0]["approval_status"] = "REJECTED"
    fixture.write_receipts_and_reseal()
    result = _verify(fixture)
    _assert_not_closed(result, item_id)
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is False


def test_wrong_historical_sha_link_is_rejected(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    fixture.verification["historical_readiness_sha256"] = "1" * 64
    fixture.write_verification()
    result = _verify(fixture)
    _assert_not_closed(result)
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False


def test_wrong_mapping_verification_sha_is_rejected(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    fixture.mapping["verification_sha256"] = "2" * 64
    fixture.write_mapping()
    result = _verify(fixture)
    _assert_not_closed(result)
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is False


def test_missing_required_fields_and_bad_expected_binding(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    del fixture.verification["items"][0]["verification_method"]
    fixture.write_verification()
    result = _verify(fixture)
    _assert_not_closed(result, fixture.verification["items"][0]["item_id"])
    assert result["semantic_verified"] is False

    bad_binding = {"target_id": "1gpk", "candidate_ids": "not-a-list", "input_identity": {}}
    result2 = _verify(fixture, expected_binding=bad_binding)
    assert result2["met"] is False
    assert result2["status"] == CONTRACT.STATUS_CLOSURE_INVALID
    assert result2["errors"]
    assert result2["closed_item_ids"] == []
