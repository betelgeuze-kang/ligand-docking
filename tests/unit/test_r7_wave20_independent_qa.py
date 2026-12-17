"""Independent Wave 20 QA (synthetic fixtures only; never real execution).

Owned by Wave 20 Agent C.  Every fixture lives under pytest ``tmp_path``;
no scorer, worker, native binary, CASF, docking, molecular, or evaluator
path is invoked by this file.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from tools.r7 import sf1c_wave20_g6_evidence_contract as A
from tools.r7 import sf1c_wave20_request_lifecycle as L
from tools.r7 import sf1c_wave20_runtime_closure_contract as B

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
NOT_BEFORE = "2026-12-16T00:00:00Z"
EXPIRES_AT = "2026-12-17T00:00:00Z"


# ---------------------------------------------------------------------------
# Fixture construction (independent of the MAIN test helper)
# ---------------------------------------------------------------------------


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_file(path: Path) -> str:
    return _sha_bytes(path.read_bytes())


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _copy(root: Path, rel: str) -> None:
    src = ROOT / rel
    dst = root / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _external_binding(fx: dict[str, Any]) -> dict[str, Any]:
    root = fx["root"]
    return {
        "target_id": L.WAVE14_TARGET_ID,
        "candidate_ids": list(L.WAVE14_CANDIDATE_IDS),
        "input_identity": {
            "wave14_manifest_sha256": _sha_file(root / L.WAVE14_MANIFEST_REL),
            "wave14_request_draft_sha256": L.WAVE14_REQUEST_SHA256,
            "wave16_revalidation_sha256": _sha_file(root / L.WAVE16_REVALIDATION_REL),
            "wave18_data_contract_sha256": _sha_file(root / L.DATA_CONTRACT_REL),
            "wave19_closure_criteria_sha256": _sha_file(root / L.CLOSURE_CRITERIA_REL),
            "wave19_runtime_readiness_sha256": _sha_file(root / L.RUNTIME_READINESS_REL),
        },
    }


def _external_record(
    finding_id: str,
    evidence_class: str,
    scopes: list[str],
    binding: dict[str, Any],
    *,
    verification_phase: str = "PRE_APPROVAL",
) -> dict[str, Any]:
    return {
        "schema": A.RECORD_SCHEMA,
        "schema_version": "1.0.0",
        "contract": A.RECORD_CONTRACT,
        "finding_id": finding_id,
        "evidence_class": evidence_class,
        "evidence_scope": A.SYNTHETIC_EVIDENCE_SCOPE,
        "verification_phase": verification_phase,
        "approval_status": "APPROVED",
        "approval_id": f"SYNTHETIC-APPROVAL-{finding_id}-{evidence_class}",
        "approval_scopes": list(scopes),
        "issued_at": NOT_BEFORE,
        "target_binding": binding,
        "verification_result": "PASS",
        "verification_method": "synthetic-static-contract-fixture",
        "evidence_origin": "SYNTHETIC_TEST_FIXTURE",
        "validity": {
            "not_before": NOT_BEFORE,
            "expires_at": EXPIRES_AT,
            "revoked": False,
        },
    }


def _write_external_fixture(
    fx: dict[str, Any],
    closure_criteria: dict[str, Any],
    *,
    include_deferred: bool = False,
    record_phase: str = "PRE_APPROVAL",
) -> None:
    root = fx["root"]
    manifest_items: list[dict[str, Any]] = []
    for item in closure_criteria["items"]:
        finding_id = item["finding_id"]
        if (
            finding_id in L.POST_EXECUTION_DEFERRED_FINDING_IDS
            and not include_deferred
        ):
            continue
        scopes = list(item["required_approval_scope"])
        evidence_entries: list[dict[str, Any]] = []
        for evidence_class in item["required_classes"]:
            rel = (
                "r7-evidence/r7-sf1c-wave20-external-evidence/evidence/"
                f"{finding_id}/{evidence_class.lower()}.json"
            )
            record = _external_record(
                finding_id,
                evidence_class,
                scopes,
                fx["binding"],
                verification_phase=record_phase,
            )
            path = root / rel
            _write(path, record)
            evidence_entries.append(
                {
                    "evidence_class": evidence_class,
                    "path": rel,
                    "sha256": _sha_file(path),
                }
            )
        manifest_items.append(
            {
                "finding_id": finding_id,
                "approval_scopes": scopes,
                "evidence": evidence_entries,
            }
        )
    manifest = {
        "schema": A.MANIFEST_SCHEMA,
        "schema_version": "1.0.0",
        "evidence_scope": A.SYNTHETIC_EVIDENCE_SCOPE,
        "generated_by": "wave20-agent-c-independent-synthetic-fixture",
        "items": manifest_items,
    }
    _write(root / L.EXTERNAL_EVIDENCE_REL, manifest)


def _runtime_fields(
    item_id: str, kind: str, binding: dict[str, Any]
) -> dict[str, Any]:
    return {
        "item_id": item_id,
        "item_kind": kind,
        "approval_status": "APPROVED",
        "approval_id": f"SYNTHETIC-RUNTIME-{item_id}",
        "evidence_scope": B.SYNTHETIC_EVIDENCE_SCOPE,
        "evidence_origin": "SYNTHETIC_TEST_FIXTURE",
        "target_binding": binding,
        "validity": {
            "not_before": NOT_BEFORE,
            "expires_at": EXPIRES_AT,
            "revoked": False,
        },
        "verification_method": "synthetic-static-contract-fixture",
    }


def _write_runtime_fixture(fx: dict[str, Any]) -> None:
    root = fx["root"]
    readiness_path = root / L.RUNTIME_READINESS_REL
    readiness_sha = _sha_file(readiness_path)
    verification_items: list[dict[str, Any]] = []
    mapping_items: list[dict[str, Any]] = []
    for item_id, kind in B.HISTORICAL_ITEM_SPECS:
        rel = (
            "r7-evidence/r7-sf1c-wave20-runtime-closure/receipts/"
            f"{item_id.lower()}.json"
        )
        receipt = {
            "schema": B.RECEIPT_SCHEMA,
            "schema_version": "1.0.0",
            "verification_result": "PASS",
            **_runtime_fields(item_id, kind, fx["binding"]),
        }
        receipt_path = root / rel
        _write(receipt_path, receipt)
        digest = _sha_file(receipt_path)
        verification_items.append(
            {
                "verification_contract": B.VERIFICATION_RECORD_CONTRACT,
                "verification_result": "PASS",
                "evidence_path": rel,
                "evidence_sha256": digest,
                **_runtime_fields(item_id, kind, fx["binding"]),
            }
        )
        mapping_items.append(
            {
                "item_id": item_id,
                "item_kind": kind,
                "closure_status": "CLOSED",
                "verification_result": "PASS",
                "closure_basis": "synthetic follow-up closure fixture",
                "verification_evidence_sha256": digest,
            }
        )
    verification = {
        "schema": B.VERIFICATION_SCHEMA,
        "schema_version": "1.0.0",
        "wave": 20,
        "evidence_scope": B.SYNTHETIC_EVIDENCE_SCOPE,
        "generated_by": "wave20-agent-c-independent-synthetic-fixture",
        "no_execution_statement": "Synthetic static fixture only; no execution.",
        "evaluator_cumulative_calls": 104,
        "historical_readiness_sha256": readiness_sha,
        "contract": B.VERIFICATION_RECORD_CONTRACT,
        "items": verification_items,
    }
    verification_path = root / L.RUNTIME_VERIFICATION_REL
    _write(verification_path, verification)
    mapping = {
        "schema": B.CLOSURE_MAPPING_SCHEMA,
        "schema_version": "1.0.0",
        "wave": 20,
        "evidence_scope": B.SYNTHETIC_EVIDENCE_SCOPE,
        "historical_readiness_sha256": readiness_sha,
        "verification_sha256": _sha_file(verification_path),
        "contract": "1.0.0",
        "items": mapping_items,
    }
    _write(root / L.RUNTIME_CLOSURE_MAPPING_REL, mapping)


def _params() -> dict[str, Any]:
    return {
        "schema": L.REQUEST_PARAMETERS_SCHEMA,
        "evidence_scope": L.SYNTHETIC_EVIDENCE_SCOPE,
        "target_id": L.WAVE14_TARGET_ID,
        "candidate_ids": list(L.WAVE14_CANDIDATE_IDS),
        "planned_command": ["synthetic-static-contract-only"],
        "ledger_root": "r7-evidence/r7-sf1c-wave20-request-lifecycle/synthetic-ledger",
        "approval_binding_store_identity": {
            "store_kind": "production",
            "store_id": "SYNTHETIC-W20-PRODUCTION-STORE-ONLY",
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


def _make_fixture(tmp_path: Path) -> dict[str, Any]:
    root = (tmp_path / "wave20-synthetic-root").resolve()
    root.mkdir(parents=True, exist_ok=True)
    if root.is_relative_to(ROOT.resolve()):
        raise AssertionError("synthetic fixture root must be outside the repository")
    shutil.copytree(ROOT / L.WAVE14_PACKAGE_REL, root / L.WAVE14_PACKAGE_REL)
    for rel in (
        L.WAVE16_REVALIDATION_REL,
        L.REVIEW_INTAKE_REL,
        L.DATA_CONTRACT_REL,
        L.CLOSURE_CRITERIA_REL,
        L.RUNTIME_READINESS_REL,
    ):
        _copy(root, rel)
    intake = _load(root / L.REVIEW_INTAKE_REL)
    for entry in intake["supporting_evidence"]:
        _copy(root, entry["path"])

    fx: dict[str, Any] = {"root": root}
    fx["binding"] = _external_binding(fx)
    fx["data_contract"] = _load(root / L.DATA_CONTRACT_REL)
    fx["closure_criteria"] = _load(root / L.CLOSURE_CRITERIA_REL)
    _write_external_fixture(fx, fx["closure_criteria"])
    _write_runtime_fixture(fx)
    _write(root / L.REQUEST_PARAMETERS_REL, _params())
    return fx


def _verify_a(
    fx: dict[str, Any],
    *,
    manifest_path: Path | None = None,
    expected_scope: str = A.SYNTHETIC_EVIDENCE_SCOPE,
    expected_binding: Any = None,
    now_utc: Any = NOW,
    data_contract: Any = None,
    closure_criteria: Any = None,
    deferred_finding_ids: Any = None,
) -> dict[str, Any]:
    root = fx["root"]
    return A.verify_external_evidence(
        root,
        manifest_path if manifest_path is not None else root / L.EXTERNAL_EVIDENCE_REL,
        data_contract=fx["data_contract"] if data_contract is None else data_contract,
        closure_criteria=(
            fx["closure_criteria"] if closure_criteria is None else closure_criteria
        ),
        expected_scope=expected_scope,
        expected_binding=fx["binding"] if expected_binding is None else expected_binding,
        now_utc=now_utc,
        deferred_finding_ids=(
            list(L.POST_EXECUTION_DEFERRED_FINDING_IDS)
            if deferred_finding_ids is None
            else deferred_finding_ids
        ),
    )


def _verify_b(
    fx: dict[str, Any],
    *,
    expected_scope: str = B.SYNTHETIC_EVIDENCE_SCOPE,
    expected_binding: Any = None,
    now_utc: Any = NOW,
) -> dict[str, Any]:
    return B.verify_runtime_closure(
        fx["root"],
        expected_scope=expected_scope,
        expected_binding=fx["binding"] if expected_binding is None else expected_binding,
        now_utc=now_utc,
    )


def _reseal_request_manifest(root: Path, out_dir: Path) -> None:
    files = sorted(
        path
        for path in out_dir.rglob("*")
        if path.is_file() and path.name != "FILE-SHA.tsv"
    )
    lines = ["sha256\tbytes\tpath"]
    for path in files:
        lines.append(
            f"{_sha_file(path)}\t{path.stat().st_size}\t"
            f"{path.relative_to(root).as_posix()}"
        )
    (out_dir / "FILE-SHA.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _tree_hash(root: Path, rel: str) -> str:
    base = root / rel
    rows = []
    for path in sorted(p for p in base.rglob("*") if p.is_file()):
        rows.append(f"{path.relative_to(root).as_posix()}\t{_sha_file(path)}")
    return _sha_bytes(("\n".join(rows) + "\n").encode("utf-8"))


# ---------------------------------------------------------------------------
# Layer A: external evidence contract
# ---------------------------------------------------------------------------


def test_real_repository_stays_draft_blocked_without_side_effects(tmp_path: Path) -> None:
    wave14_before = _tree_hash(ROOT, L.WAVE14_PACKAGE_REL)
    report = L.build_lifecycle_report(
        evidence_root=ROOT, synthetic_fixture=False, now_utc=NOW
    )
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["all_generation_conditions_met"] is False
    assert report["g6_validation"]["met"] is False
    assert report["g6_validation"]["external_evidence_status"] == (
        "MISSING_REAL_EXTERNAL_EVIDENCE"
    )
    assert report["g6_validation"]["runtime_closure_status"] == (
        "MISSING_RUNTIME_CLOSURE_EVIDENCE"
    )
    assert report["generation_conditions"][-1]["id"] == (
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"
    )
    assert report["generation_conditions"][-1]["met"] is False
    assert report["unmet_generation_condition_ids"] == [
        "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT"
    ]
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    assert report["gates"]["cumulative_evaluator_calls"] == 104
    assert report["gates"]["sf1c_execution_approval"] == "NOT_AUTHORIZED"
    assert report["gates"]["sf1c_real_scoring"] == "NOT_AUTHORIZED"
    out_dir = tmp_path / "must-not-be-created"
    with pytest.raises(L.RequestGenerationBlocked) as exc:
        L.generate_request_package(
            evidence_root=ROOT,
            out_dir=out_dir,
            synthetic_fixture=False,
            now_utc=NOW,
        )
    assert "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT" in exc.value.blocked_by
    assert not out_dir.exists()
    assert _tree_hash(ROOT, L.WAVE14_PACKAGE_REL) == wave14_before


def test_missing_manifests_are_structured_failures() -> None:
    paths = L.default_paths(ROOT)
    binding = {
        "target_id": L.WAVE14_TARGET_ID,
        "candidate_ids": list(L.WAVE14_CANDIDATE_IDS),
        "input_identity": {
            "wave14_manifest_sha256": _sha_file(ROOT / L.WAVE14_MANIFEST_REL),
            "wave14_request_draft_sha256": L.WAVE14_REQUEST_SHA256,
            "wave16_revalidation_sha256": _sha_file(ROOT / L.WAVE16_REVALIDATION_REL),
            "wave18_data_contract_sha256": _sha_file(ROOT / L.DATA_CONTRACT_REL),
            "wave19_closure_criteria_sha256": _sha_file(ROOT / L.CLOSURE_CRITERIA_REL),
            "wave19_runtime_readiness_sha256": _sha_file(ROOT / L.RUNTIME_READINESS_REL),
        },
    }
    data_contract = _load(ROOT / L.DATA_CONTRACT_REL)
    closure_criteria = _load(ROOT / L.CLOSURE_CRITERIA_REL)
    external = A.verify_external_evidence(
        ROOT,
        paths.external_evidence,
        data_contract=data_contract,
        closure_criteria=closure_criteria,
        expected_scope=A.REAL_EVIDENCE_SCOPE,
        expected_binding=binding,
        now_utc=NOW,
    )
    assert external["met"] is False
    assert external["status"] == "MISSING_REAL_EXTERNAL_EVIDENCE"
    runtime_result = B.verify_runtime_closure(
        ROOT,
        expected_scope=B.REAL_EVIDENCE_SCOPE,
        expected_binding=binding,
        now_utc=NOW,
    )
    assert runtime_result["met"] is False
    assert runtime_result["status"] == "MISSING_RUNTIME_CLOSURE_EVIDENCE"


def test_external_contract_rejects_malformed_inputs_structurally(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    for kwargs in (
        {"expected_scope": "NOT_A_SCOPE"},
        {"expected_binding": {}},
        {"now_utc": datetime(2026, 12, 16, 12, 0, 0)},
        {"data_contract": []},
    ):
        result = _verify_a(fx, **kwargs)
        assert result["met"] is False


def test_real_external_and_runtime_evidence_absent_before_approval() -> None:
    # Real evidence directories do not get synthesized by this QA harness.
    paths = L.default_paths(ROOT)
    assert paths.external_evidence.exists() is False
    assert paths.runtime_verification.exists() is False
    assert paths.runtime_closure_mapping.exists() is False
    assert (ROOT / L.DEFAULT_REQUEST_OUT_REL).exists() is False


def test_external_positive_synthetic_fixture(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    result = _verify_a(fx)
    if result["met"] is not True:
        raise AssertionError(result["errors"][:5])
    assert result["status"] == "EXTERNAL_EVIDENCE_VALID"
    assert result["evidence_scope"] == A.SYNTHETIC_EVIDENCE_SCOPE
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is True
    assert len(result["items"]) == 8
    assert sum(len(item["evidence"]) for item in result["items"]) == 14
    assert set(result["required_finding_ids"]) == set(L.PRE_APPROVAL_FINDING_IDS)
    assert result["deferred_finding_ids"] == ["PRODUCT-INTEGRATION-001"]
    assert [item["finding_id"] for item in result["deferred_items"]] == [
        "PRODUCT-INTEGRATION-001"
    ]


def test_external_default_contract_requires_all_nine_findings(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    _write_external_fixture(fx, fx["closure_criteria"], include_deferred=True)
    result = _verify_a(fx, deferred_finding_ids=[])
    if result["met"] is not True:
        raise AssertionError(result["errors"][:5])
    assert len(result["items"]) == 9
    assert sum(len(item["evidence"]) for item in result["items"]) == 16
    assert set(result["required_finding_ids"]) == set(L.PRE_APPROVAL_FINDING_IDS) | {
        "PRODUCT-INTEGRATION-001"
    }
    assert result["deferred_finding_ids"] == []
    assert result["deferred_items"] == []


def test_external_deferred_item_in_preapproval_manifest_is_rejected(
    tmp_path: Path,
) -> None:
    fx = _make_fixture(tmp_path)
    _write_external_fixture(fx, fx["closure_criteria"], include_deferred=True)
    result = _verify_a(fx)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert "deferred_finding_not_preapproval_evidence:PRODUCT-INTEGRATION-001" in result["errors"]


def test_external_post_execution_record_is_still_rejected(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    manifest_path = fx["root"] / L.EXTERNAL_EVIDENCE_REL
    manifest = _load(manifest_path)
    entry = manifest["items"][0]["evidence"][0]
    record_path = fx["root"] / entry["path"]
    record = _load(record_path)
    record["verification_phase"] = "POST_EXECUTION"
    _write(record_path, record)
    entry["sha256"] = _sha_file(record_path)
    _write(manifest_path, manifest)
    result = _verify_a(fx)
    assert result["met"] is False
    assert result["semantic_verified"] is False
    assert any("post_execution_rejected" in error for error in result["errors"])


@pytest.mark.parametrize(
    "deferred_ids",
    [
        "PRODUCT-INTEGRATION-001",
        ["PRODUCT-INTEGRATION-001", "PRODUCT-INTEGRATION-001"],
        ["UNKNOWN-999"],
        [123],
    ],
)
def test_external_invalid_deferred_ids_fail_closed_without_shrinking_required(
    tmp_path: Path, deferred_ids: Any
) -> None:
    fx = _make_fixture(tmp_path)
    result = _verify_a(fx, deferred_finding_ids=deferred_ids)
    assert result["met"] is False
    assert set(result["required_finding_ids"]) == set(L.PRE_APPROVAL_FINDING_IDS) | {
        "PRODUCT-INTEGRATION-001"
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("approval_status", "PENDING"),
        ("approval_status", "REJECTED"),
        ("verification_phase", "POST_EXECUTION"),
        ("verification_result", "FAIL"),
        ("verification_result", "UNVERIFIED"),
        ("evidence_scope", A.REAL_EVIDENCE_SCOPE),
        ("evidence_origin", "REAL_EXTERNAL"),
        ("schema", "r7-sf1c-wave20-external-evidence-record/9.9.9"),
        ("contract", "r7-sf1c-wave20-external-evidence-verification/9.9.9"),
        ("schema_version", "9.9.9"),
        ("approval_id", ""),
        ("approval_scopes", []),
        ("approval_scopes", ["NOT_A_REQUIRED_APPROVAL_SCOPE"]),
        ("finding_id", "UNKNOWN-999"),
        ("evidence_class", "UNKNOWN_CLASS"),
        ("target_binding", {"target_id": "wrong", "candidate_ids": [], "input_identity": {}}),
        (
            "validity",
            {
                "not_before": "2026-12-18T00:00:00Z",
                "expires_at": EXPIRES_AT,
                "revoked": False,
            },
        ),
        (
            "validity",
            {
                "not_before": NOT_BEFORE,
                "expires_at": "2026-12-15T00:00:00Z",
                "revoked": False,
            },
        ),
        (
            "validity",
            {
                "not_before": NOT_BEFORE,
                "expires_at": EXPIRES_AT,
                "revoked": True,
            },
        ),
        (
            "validity",
            {
                "not_before": NOT_BEFORE,
                "expires_at": EXPIRES_AT,
                "revoked": "false",
            },
        ),
        ("issued_at", "not-a-time"),
    ],
)
def test_external_record_semantics_reject_resealed_tampering(
    tmp_path: Path, field: str, value: Any
) -> None:
    fx = _make_fixture(tmp_path)
    manifest_path = fx["root"] / L.EXTERNAL_EVIDENCE_REL
    manifest = _load(manifest_path)
    entry = manifest["items"][0]["evidence"][0]
    record_path = fx["root"] / entry["path"]
    record = _load(record_path)
    record[field] = value
    _write(record_path, record)
    entry["sha256"] = _sha_file(record_path)
    _write(manifest_path, manifest)
    result = _verify_a(fx)
    assert result["met"] is False
    assert result["semantic_verified"] is False


def test_external_hash_mismatch_is_independent_from_semantics(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    manifest_path = fx["root"] / L.EXTERNAL_EVIDENCE_REL
    manifest = _load(manifest_path)
    entry = manifest["items"][0]["evidence"][0]
    record_path = fx["root"] / entry["path"]
    record = _load(record_path)
    record["approval_id"] = "SYNTHETIC-APPROVAL-ROTATED-ONLY"
    _write(record_path, record)
    # Manifest still carries the old digest: hash must fail while semantics pass.
    result = _verify_a(fx)
    assert result["met"] is False
    assert result["hash_verified"] is False
    assert result["semantic_verified"] is True
    # Reseal the manifest digest: the same record is semantically valid.
    entry["sha256"] = _sha_file(record_path)
    _write(manifest_path, manifest)
    assert _verify_a(fx)["met"] is True


@pytest.mark.parametrize(
    "operation",
    [
        "missing_item",
        "duplicate_item",
        "unknown_finding",
        "missing_evidence_class",
        "duplicate_evidence_class",
        "unknown_evidence_class",
        "missing_manifest_key",
        "wrong_manifest_scope",
        "wrong_manifest_schema",
        "wrong_manifest_schema_version",
        "manifest_item_scopes_wrong",
        "manifest_evidence_path_escapes",
    ],
)
def test_external_manifest_exact_set_and_shape(tmp_path: Path, operation: str) -> None:
    fx = _make_fixture(tmp_path)
    manifest_path = fx["root"] / L.EXTERNAL_EVIDENCE_REL
    manifest = _load(manifest_path)
    if operation == "missing_item":
        manifest["items"].pop()
    elif operation == "duplicate_item":
        manifest["items"].append(copy.deepcopy(manifest["items"][0]))
    elif operation == "unknown_finding":
        manifest["items"][0]["finding_id"] = "UNKNOWN-999"
    elif operation == "missing_evidence_class":
        manifest["items"][0]["evidence"].pop()
    elif operation == "duplicate_evidence_class":
        manifest["items"][0]["evidence"].append(
            copy.deepcopy(manifest["items"][0]["evidence"][0])
        )
    elif operation == "unknown_evidence_class":
        manifest["items"][0]["evidence"][0]["evidence_class"] = "UNKNOWN_CLASS"
    elif operation == "missing_manifest_key":
        manifest.pop("generated_by")
    elif operation == "wrong_manifest_scope":
        manifest["evidence_scope"] = A.REAL_EVIDENCE_SCOPE
    elif operation == "wrong_manifest_schema":
        manifest["schema"] = "r7-sf1c-wave20-external-evidence/9.9.9"
    elif operation == "wrong_manifest_schema_version":
        manifest["schema_version"] = "9.9.9"
    elif operation == "manifest_item_scopes_wrong":
        manifest["items"][0]["approval_scopes"] = []
    elif operation == "manifest_evidence_path_escapes":
        manifest["items"][0]["evidence"][0]["path"] = "../outside.json"
    _write(manifest_path, manifest)
    assert _verify_a(fx)["met"] is False


def test_external_synthetic_manifest_cannot_satisfy_real_scope(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    result = _verify_a(fx, expected_scope=A.REAL_EVIDENCE_SCOPE)
    assert result["met"] is False
    assert result["evidence_scope"] in (None, A.SYNTHETIC_EVIDENCE_SCOPE)


# ---------------------------------------------------------------------------
# Layer B: runtime closure contract
# ---------------------------------------------------------------------------


def test_runtime_positive_synthetic_fixture(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    result = _verify_b(fx)
    if result["met"] is not True:
        raise AssertionError(result["errors"][:5])
    assert result["status"] == "RUNTIME_CLOSURE_VERIFIED"
    assert result["hash_verified"] is True
    assert result["semantic_verified"] is True
    assert len(result["closed_item_ids"]) == 9
    assert len(result["unclosed_item_ids"]) == 0
    assert result["historical_readiness_sha256"] == B.HISTORICAL_READINESS_SHA256


def test_runtime_strict_booleans_and_invalid_time_fail(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    assert _verify_b(fx, now_utc="2026-12-16T12:00:00Z")["met"] is False
    assert _verify_b(fx, now_utc=datetime(2026, 12, 16, 12, 0, 0))["met"] is False
    assert _verify_b(fx, now_utc=NOW - timedelta(days=2))["met"] is False
    assert _verify_b(fx, now_utc=NOW + timedelta(days=2))["met"] is False


@pytest.mark.parametrize(
    "operation",
    [
        "missing_verification_item",
        "duplicate_verification_item",
        "unknown_verification_item",
        "missing_mapping_item",
        "duplicate_mapping_item",
        "unknown_mapping_item",
        "mapping_status_open",
        "mapping_result_fail",
        "verification_kind_wrong",
        "verification_contract_wrong",
        "mapping_kind_wrong",
        "mapping_closure_basis_empty",
        "verification_result_fail",
        "verification_evaluator_105",
        "verification_scope_real",
        "verification_readiness_link_wrong",
        "receipt_approval_tamper",
        "receipt_hash_stale",
        "receipt_missing",
        "receipt_path_escapes",
        "revoked_string",
        "mapping_link_wrong",
        "missing_verification_file",
        "missing_mapping_file",
    ],
)
def test_runtime_mutations_fail_closed(tmp_path: Path, operation: str) -> None:
    fx = _make_fixture(tmp_path)
    root = fx["root"]
    v_path = root / L.RUNTIME_VERIFICATION_REL
    m_path = root / L.RUNTIME_CLOSURE_MAPPING_REL
    v = _load(v_path)
    m = _load(m_path)
    receipt_rel = v["items"][0]["evidence_path"]
    receipt_path = root / receipt_rel
    receipt = _load(receipt_path)

    if operation == "missing_verification_file":
        v_path.unlink()
    elif operation == "missing_mapping_file":
        m_path.unlink()
    elif operation == "missing_verification_item":
        v["items"].pop()
    elif operation == "duplicate_verification_item":
        v["items"].append(copy.deepcopy(v["items"][0]))
    elif operation == "unknown_verification_item":
        extra = copy.deepcopy(v["items"][0])
        extra["item_id"] = "UNKNOWN-999"
        v["items"].append(extra)
    elif operation == "missing_mapping_item":
        m["items"].pop()
    elif operation == "duplicate_mapping_item":
        m["items"].append(copy.deepcopy(m["items"][0]))
    elif operation == "unknown_mapping_item":
        extra = copy.deepcopy(m["items"][0])
        extra["item_id"] = "UNKNOWN-999"
        m["items"].append(extra)
    elif operation == "mapping_status_open":
        m["items"][0]["closure_status"] = "OPEN"
    elif operation == "mapping_result_fail":
        m["items"][0]["verification_result"] = "FAIL"
    elif operation == "mapping_kind_wrong":
        expected_kind = dict(B.HISTORICAL_ITEM_SPECS)[m["items"][0]["item_id"]]
        m["items"][0]["item_kind"] = (
            "BLOCKING_ITEM" if expected_kind == "UNCONFIRMED_ITEM" else "UNCONFIRMED_ITEM"
        )
    elif operation == "mapping_closure_basis_empty":
        m["items"][0]["closure_basis"] = ""
    elif operation == "verification_kind_wrong":
        expected_kind = dict(B.HISTORICAL_ITEM_SPECS)[v["items"][0]["item_id"]]
        v["items"][0]["item_kind"] = (
            "BLOCKING_ITEM" if expected_kind == "UNCONFIRMED_ITEM" else "UNCONFIRMED_ITEM"
        )
    elif operation == "verification_contract_wrong":
        v["items"][0]["verification_contract"] = "r7-sf1c-wave20-runtime-verification-record/9.9.9"
    elif operation == "verification_result_fail":
        v["items"][0]["verification_result"] = "FAIL"
    elif operation == "verification_evaluator_105":
        v["evaluator_cumulative_calls"] = 105
    elif operation == "verification_scope_real":
        v["evidence_scope"] = B.REAL_EVIDENCE_SCOPE
    elif operation == "verification_readiness_link_wrong":
        v["historical_readiness_sha256"] = "0" * 64
    elif operation == "receipt_approval_tamper":
        receipt["approval_status"] = "REVOKED"
        _write(receipt_path, receipt)
        v["items"][0]["evidence_sha256"] = _sha_file(receipt_path)
    elif operation == "receipt_hash_stale":
        receipt["approval_id"] = "SYNTHETIC-ROTATED-ONLY"
        _write(receipt_path, receipt)
    elif operation == "receipt_missing":
        receipt_path.unlink()
    elif operation == "receipt_path_escapes":
        v["items"][0]["evidence_path"] = "../escape.json"
    elif operation == "revoked_string":
        v["items"][0]["validity"]["revoked"] = "false"
        receipt["validity"]["revoked"] = "false"
        _write(receipt_path, receipt)
        v["items"][0]["evidence_sha256"] = _sha_file(receipt_path)
    elif operation == "mapping_link_wrong":
        m["items"][0]["verification_evidence_sha256"] = "0" * 64

    if operation not in ("missing_verification_file", "missing_mapping_file"):
        _write(v_path, v)
        m["verification_sha256"] = _sha_file(v_path)
        _write(m_path, m)
    result = _verify_b(fx)
    assert result["met"] is False
    assert result["status"] != "RUNTIME_CLOSURE_VERIFIED"


@pytest.mark.parametrize(
    "mutation",
    [
        "approval_status",
        "approval_id",
        "evidence_origin",
        "target_binding",
        "validity_expired",
        "validity_revoked",
        "verification_method",
    ],
)
def test_runtime_followup_record_metadata_is_bound(
    tmp_path: Path, mutation: str
) -> None:
    fx = _make_fixture(tmp_path)
    root = fx["root"]
    v_path = root / L.RUNTIME_VERIFICATION_REL
    m_path = root / L.RUNTIME_CLOSURE_MAPPING_REL
    v = _load(v_path)
    m = _load(m_path)
    item = v["items"][0]
    receipt_path = root / item["evidence_path"]
    receipt = _load(receipt_path)
    for record in (item, receipt):
        if mutation == "approval_status":
            record["approval_status"] = "PENDING"
        elif mutation == "approval_id":
            record["approval_id"] = ""
        elif mutation == "evidence_origin":
            record["evidence_origin"] = "REAL_EXTERNAL"
        elif mutation == "target_binding":
            bad_binding = copy.deepcopy(fx["binding"])
            bad_binding["target_id"] = "wrong"
            record["target_binding"] = bad_binding
        elif mutation == "validity_expired":
            record["validity"] = {
                "not_before": NOT_BEFORE,
                "expires_at": "2026-12-15T00:00:00Z",
                "revoked": False,
            }
        elif mutation == "validity_revoked":
            record["validity"] = {
                "not_before": NOT_BEFORE,
                "expires_at": EXPIRES_AT,
                "revoked": True,
            }
        elif mutation == "verification_method":
            record["verification_method"] = ""
    _write(receipt_path, receipt)
    item["evidence_sha256"] = _sha_file(receipt_path)
    _write(v_path, v)
    m["verification_sha256"] = _sha_file(v_path)
    _write(m_path, m)
    result = _verify_b(fx)
    assert result["met"] is False
    assert result["status"] != "RUNTIME_CLOSURE_VERIFIED"


def test_runtime_mapping_top_level_verification_link_is_bound(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    root = fx["root"]
    mapping_path = root / L.RUNTIME_CLOSURE_MAPPING_REL
    mapping = _load(mapping_path)
    mapping["verification_sha256"] = "0" * 64
    _write(mapping_path, mapping)
    result = _verify_b(fx)
    assert result["met"] is False
    assert result["status"] != "RUNTIME_CLOSURE_VERIFIED"


def test_runtime_historical_readiness_is_pinned_and_mutations_do_not_promote(
    tmp_path: Path,
) -> None:
    original_sha = _sha_file(ROOT / L.RUNTIME_READINESS_REL)
    assert original_sha == B.HISTORICAL_READINESS_SHA256
    fx = _make_fixture(tmp_path)
    assert _verify_b(fx)["met"] is True
    readiness_path = fx["root"] / L.RUNTIME_READINESS_REL
    readiness = _load(readiness_path)
    readiness["summary"]["row_count"] = 20
    _write(readiness_path, readiness)
    result = _verify_b(fx)
    assert result["met"] is False
    assert result["status"] != "RUNTIME_CLOSURE_VERIFIED"
    assert result["checks"]["historical_report_unchanged"] is False
    # The real historical file is untouched.
    assert _sha_file(ROOT / L.RUNTIME_READINESS_REL) == original_sha


def test_runtime_historical_arrays_are_not_required_by_followup_contract(
    tmp_path: Path,
) -> None:
    fx = _make_fixture(tmp_path)
    verification = _load(fx["root"] / L.RUNTIME_VERIFICATION_REL)
    mapping = _load(fx["root"] / L.RUNTIME_CLOSURE_MAPPING_REL)
    assert "unconfirmed_items" not in verification
    assert "blocking_items" not in verification
    assert "unconfirmed_items" not in mapping
    assert "blocking_items" not in mapping
    assert _verify_b(fx)["met"] is True


# ---------------------------------------------------------------------------
# MAIN lifecycle integration
# ---------------------------------------------------------------------------


def test_lifecycle_generation_reaches_only_ready_for_approval(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    root = fx["root"]
    wave14_before = _tree_hash(root, L.WAVE14_PACKAGE_REL)
    before = L.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert before["current_state"] == "DRAFT_BLOCKED"
    assert before["all_generation_conditions_met"] is True
    assert before["g6_validation"]["met"] is True
    assert before["g6_validation"]["status"] == (
        "VALIDATED_EXTERNAL_EVIDENCE_AND_RUNTIME_CLOSURE"
    )
    assert before["g6_validation"]["pre_approval_only"] is True
    assert before["g6_validation"]["post_execution_evidence_deferred"] is True
    assert before["data_contract"]["pre_approval_evidence_finding_count"] == 8
    assert before["data_contract"]["post_execution_deferred_finding_ids"] == [
        "PRODUCT-INTEGRATION-001"
    ]
    assert set(before["external_evidence_manifest"]["required_finding_ids"]) == set(
        L.PRE_APPROVAL_FINDING_IDS
    )
    assert before["external_evidence_manifest"]["deferred_finding_ids"] == [
        "PRODUCT-INTEGRATION-001"
    ]
    dependencies = {
        row["finding_id"]: row for row in before["external_dependencies"]
    }
    assert set(dependencies) == set(L.PRE_APPROVAL_FINDING_IDS) | {
        "PRODUCT-INTEGRATION-001"
    }
    deferred = dependencies["PRODUCT-INTEGRATION-001"]
    assert deferred["evidence_requirement_phase"] == "POST_EXECUTION_DEFERRED"
    assert deferred["required_external_evidence_present"] is False
    for finding_id in L.PRE_APPROVAL_FINDING_IDS:
        row = dependencies[finding_id]
        assert row["evidence_requirement_phase"] == "PRE_APPROVAL"
        assert row["required_external_evidence_present"] is True
    assert before["request_package_exists"] is False
    assert all(cond["met"] is True for cond in before["generation_conditions"])
    assert len(before["generation_conditions"]) == 6
    before_gen = L.generate_request_package(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert before_gen["ok"] is True
    assert before_gen["request_package_status"] == "READY_FOR_APPROVAL"
    assert before_gen["synthetic_only"] is True
    assert before_gen["approval_issued"] is False
    assert before_gen["execution_authorized"] is False
    assert before_gen["independence_verified"] is True
    out_dir = root / L.DEFAULT_REQUEST_OUT_REL
    package = _load(out_dir / "request-package.json")
    assert package["status"] == "READY_FOR_APPROVAL"
    assert package["schema"] == L.REQUEST_SCHEMA
    assert package["schema"] != L.WAVE14_SCHEMA
    assert package["single_use"] is True
    assert package["approval_issued"] is False
    assert package["execution_authorized"] is False
    assert package["bound_values"]["cumulative_evaluator_calls"] == 104
    assert package["bound_values"]["planned_evaluator_calls"] == 4
    assert package["bound_values"]["external_evidence_manifest_sha256"] == _sha_file(
        root / L.EXTERNAL_EVIDENCE_REL
    )
    assert package["bound_values"]["runtime_verification_sha256"] == _sha_file(
        root / L.RUNTIME_VERIFICATION_REL
    )
    assert package["bound_values"]["all_closure_items_open_at_wave19"] is True
    assert len(package["inputs"]) == 10
    assert len(package["generation_conditions"]) == 6
    after = L.build_lifecycle_report(
        evidence_root=root,
        synthetic_fixture=True,
        request_package_dir=out_dir,
        now_utc=NOW,
    )
    assert after["current_state"] == "READY_FOR_APPROVAL"
    assert after["request_package_exists"] is True
    assert after["g6_validation"]["met"] is True
    assert after["g6_validation"]["pre_approval_only"] is True
    assert after["approval_phase"]["approval_issued"] is False
    assert after["approval_phase"]["execution_authorized"] is False
    assert _tree_hash(root, L.WAVE14_PACKAGE_REL) == wave14_before
    assert not (root / L.HISTORICAL_WAVE19_REQUEST_REL).exists()


@pytest.mark.parametrize(
    "failure",
    [
        "external_manifest_missing",
        "external_manifest_semantic_tamper",
        "runtime_verification_missing",
        "runtime_mapping_semantic_tamper",
        "historical_readiness_tamper",
        "external_manifest_contains_deferred_evidence",
        "external_post_execution_record",
    ],
)
def test_lifecycle_g6_requires_both_valid_external_and_runtime_evidence(
    tmp_path: Path, failure: str
) -> None:
    fx = _make_fixture(tmp_path)
    root = fx["root"]
    if failure == "external_manifest_missing":
        (root / L.EXTERNAL_EVIDENCE_REL).unlink()
    elif failure == "external_manifest_semantic_tamper":
        manifest_path = root / L.EXTERNAL_EVIDENCE_REL
        manifest = _load(manifest_path)
        entry = manifest["items"][0]["evidence"][0]
        record_path = root / entry["path"]
        record = _load(record_path)
        record["approval_status"] = "PENDING"
        _write(record_path, record)
        entry["sha256"] = _sha_file(record_path)
        _write(manifest_path, manifest)
    elif failure == "runtime_verification_missing":
        (root / L.RUNTIME_VERIFICATION_REL).unlink()
    elif failure == "runtime_mapping_semantic_tamper":
        mapping_path = root / L.RUNTIME_CLOSURE_MAPPING_REL
        mapping = _load(mapping_path)
        mapping["items"][0]["closure_status"] = "OPEN"
        _write(mapping_path, mapping)
    elif failure == "historical_readiness_tamper":
        readiness_path = root / L.RUNTIME_READINESS_REL
        readiness = _load(readiness_path)
        readiness["summary"]["row_count"] = 20
        _write(readiness_path, readiness)
    elif failure == "external_manifest_contains_deferred_evidence":
        _write_external_fixture(fx, fx["closure_criteria"], include_deferred=True)
    elif failure == "external_post_execution_record":
        manifest_path = root / L.EXTERNAL_EVIDENCE_REL
        manifest = _load(manifest_path)
        entry = manifest["items"][0]["evidence"][0]
        record_path = root / entry["path"]
        record = _load(record_path)
        record["verification_phase"] = "POST_EXECUTION"
        _write(record_path, record)
        entry["sha256"] = _sha_file(record_path)
        _write(manifest_path, manifest)

    if failure == "historical_readiness_tamper":
        # THIS contract rejects tampered historical readiness with an explicit
        # LifecycleInputError before a report or output package can exist.
        with pytest.raises(L.LifecycleInputError):
            L.build_lifecycle_report(
                evidence_root=root, synthetic_fixture=True, now_utc=NOW
            )
        out_dir = tmp_path / "blocked-output"
        with pytest.raises(L.LifecycleInputError):
            L.generate_request_package(
                evidence_root=root,
                out_dir=out_dir,
                synthetic_fixture=True,
                now_utc=NOW,
            )
        assert not out_dir.exists()
        return

    report = L.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report["g6_validation"]["met"] is False
    assert report["all_generation_conditions_met"] is False
    assert report["current_state"] == "DRAFT_BLOCKED"
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    out_dir = tmp_path / "blocked-output"
    with pytest.raises(L.RequestGenerationBlocked) as exc:
        L.generate_request_package(
            evidence_root=root,
            out_dir=out_dir,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT" in exc.value.blocked_by
    assert not out_dir.exists()


def test_lifecycle_g6_rejects_external_preapproval_deferred_partition_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fx = _make_fixture(tmp_path)
    root = fx["root"]
    real = A.verify_external_evidence

    def mismatched(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = dict(real(*args, **kwargs))
        result["required_finding_ids"] = list(L.PRE_APPROVAL_FINDING_IDS) + [
            "PRODUCT-INTEGRATION-001"
        ]
        return result

    monkeypatch.setattr(A, "verify_external_evidence", mismatched)
    report = L.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=True, now_utc=NOW
    )
    assert report["g6_validation"]["met"] is False
    assert report["g6_validation"]["external_evidence_status"] == (
        "EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH"
    )
    assert report["all_generation_conditions_met"] is False
    assert report["current_state"] == "DRAFT_BLOCKED"
    out_dir = tmp_path / "partition-mismatch-output"
    with pytest.raises(L.RequestGenerationBlocked) as exc:
        L.generate_request_package(
            evidence_root=root,
            out_dir=out_dir,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT" in exc.value.blocked_by
    assert not out_dir.exists()


def test_synthetic_fixture_cannot_satisfy_real_g6(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    root = fx["root"]
    report = L.build_lifecycle_report(
        evidence_root=root, synthetic_fixture=False, now_utc=NOW
    )
    assert report["g6_validation"]["met"] is False
    assert report["all_generation_conditions_met"] is False
    assert report["approval_phase"]["approval_issued"] is False
    assert report["approval_phase"]["execution_authorized"] is False
    out_dir = tmp_path / "synthetic-as-real-output"
    with pytest.raises(L.RequestGenerationBlocked) as exc:
        L.generate_request_package(
            evidence_root=root,
            out_dir=out_dir,
            synthetic_fixture=False,
            now_utc=NOW,
        )
    assert "G6_REQUIRED_EXTERNAL_EVIDENCE_AND_APPROVALS_PRESENT" in exc.value.blocked_by
    assert not out_dir.exists()


def test_lifecycle_missing_or_invalid_request_parameters(
    tmp_path: Path,
) -> None:
    fx = _make_fixture(tmp_path)
    root = fx["root"]
    params_path = root / L.REQUEST_PARAMETERS_REL
    out_dir = tmp_path / "missing-params-output"
    params_path.unlink()
    with pytest.raises(L.RequestGenerationBlocked) as exc:
        L.generate_request_package(
            evidence_root=root,
            out_dir=out_dir,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert "REQUEST_PARAMETERS_MISSING" in exc.value.blocked_by
    assert not out_dir.exists()

    for field, value in (
        ("store_kind", "synthetic"),
        ("cumulative_before", 105),
        ("max_scorer_calls", 5),
        ("single_use", "true"),
    ):
        fx2 = _make_fixture(tmp_path / f"case-{field}-{value}")
        params = _params()
        if field == "store_kind":
            params["approval_binding_store_identity"]["store_kind"] = "synthetic"
        elif field == "cumulative_before":
            params["budget"]["cumulative_before"] = 105
        elif field == "max_scorer_calls":
            params["budget"]["max_scorer_calls"] = 5
        else:
            params["budget"]["single_use"] = "true"
        _write(fx2["root"] / L.REQUEST_PARAMETERS_REL, params)
        out2 = tmp_path / f"out-{field}"
        with pytest.raises(L.LifecycleInputError):
            L.generate_request_package(
                evidence_root=fx2["root"],
                out_dir=out2,
                synthetic_fixture=True,
                now_utc=NOW,
            )
        assert not out2.exists()


@pytest.mark.parametrize(
    "mutation",
    [
        "schema",
        "evidence_scope",
        "target_id",
        "candidate_ids",
        "planned_command_empty",
        "planned_command_non_string",
        "ledger_root_missing",
        "store_identity_missing",
        "store_id_empty",
        "store_kind_missing",
        "budget_planned_5",
        "budget_cumulative_after_109",
        "approval_scope_candidate_wrong",
        "approval_scope_max_5",
        "approval_scope_single_use_string",
    ],
)
def test_lifecycle_request_parameter_fields_fail_closed(
    tmp_path: Path, mutation: str
) -> None:
    fx = _make_fixture(tmp_path / mutation)
    params = _params()
    if mutation == "schema":
        params["schema"] = "r7-sf1c-wave20-request-parameters/9.9.9"
    elif mutation == "evidence_scope":
        params["evidence_scope"] = A.REAL_EVIDENCE_SCOPE
    elif mutation == "target_id":
        params["target_id"] = "wrong"
    elif mutation == "candidate_ids":
        params["candidate_ids"] = ["wrong"]
    elif mutation == "planned_command_empty":
        params["planned_command"] = []
    elif mutation == "planned_command_non_string":
        params["planned_command"] = [123]
    elif mutation == "ledger_root_missing":
        params.pop("ledger_root")
    elif mutation == "store_identity_missing":
        params.pop("approval_binding_store_identity")
    elif mutation == "store_id_empty":
        params["approval_binding_store_identity"]["store_id"] = ""
    elif mutation == "store_kind_missing":
        params["approval_binding_store_identity"].pop("store_kind")
    elif mutation == "budget_planned_5":
        params["budget"]["planned_calls"] = 5
    elif mutation == "budget_cumulative_after_109":
        params["budget"]["cumulative_after_if_approved"] = 109
    elif mutation == "approval_scope_candidate_wrong":
        params["approval_scope"]["candidate_ids"] = ["wrong"]
    elif mutation == "approval_scope_max_5":
        params["approval_scope"]["max_scorer_calls"] = 5
    elif mutation == "approval_scope_single_use_string":
        params["approval_scope"]["single_use"] = "true"
    _write(fx["root"] / L.REQUEST_PARAMETERS_REL, params)
    out_dir = tmp_path / f"out-{mutation}"
    with pytest.raises(L.LifecycleInputError):
        L.generate_request_package(
            evidence_root=fx["root"],
            out_dir=out_dir,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert not out_dir.exists()


@pytest.mark.parametrize(
    "operation",
    [
        "missing_review_intake",
        "review_verdict_tamper",
        "review_supporting_hash_tamper",
        "missing_data_contract",
        "missing_closure_criteria",
        "closure_status_tamper",
        "missing_runtime_readiness",
        "missing_wave14_manifest",
        "wave14_manifest_digest_tamper",
    ],
)
def test_lifecycle_missing_and_tampered_preapproval_inputs_fail_closed(
    tmp_path: Path, operation: str
) -> None:
    fx = _make_fixture(tmp_path / operation)
    root = fx["root"]
    if operation == "missing_review_intake":
        (root / L.REVIEW_INTAKE_REL).unlink()
    elif operation == "review_verdict_tamper":
        p = root / L.REVIEW_INTAKE_REL
        value = _load(p)
        value["verdict"] = "REJECTED"
        _write(p, value)
    elif operation == "review_supporting_hash_tamper":
        p = root / L.REVIEW_INTAKE_REL
        value = _load(p)
        value["supporting_evidence"][0]["sha256"] = "0" * 64
        _write(p, value)
    elif operation == "missing_data_contract":
        (root / L.DATA_CONTRACT_REL).unlink()
    elif operation == "missing_closure_criteria":
        (root / L.CLOSURE_CRITERIA_REL).unlink()
    elif operation == "closure_status_tamper":
        p = root / L.CLOSURE_CRITERIA_REL
        value = _load(p)
        value["items"][0]["status"] = "CLOSED"
        _write(p, value)
    elif operation == "missing_runtime_readiness":
        (root / L.RUNTIME_READINESS_REL).unlink()
    elif operation == "missing_wave14_manifest":
        (root / L.WAVE14_MANIFEST_REL).unlink()
    elif operation == "wave14_manifest_digest_tamper":
        p = root / L.WAVE14_MANIFEST_REL
        lines = p.read_text(encoding="utf-8").splitlines()
        cols = lines[1].split("\t")
        cols[0] = "0" * 64
        lines[1] = "\t".join(cols)
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(L.LifecycleInputError):
        L.build_lifecycle_report(
            evidence_root=root, synthetic_fixture=True, now_utc=NOW
        )
    out_dir = tmp_path / f"out-{operation}"
    with pytest.raises(L.LifecycleInputError):
        L.generate_request_package(
            evidence_root=root,
            out_dir=out_dir,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert not out_dir.exists()


def test_lifecycle_strict_flags_and_repo_synthetic_boundary(tmp_path: Path) -> None:
    fixture = _make_fixture(tmp_path)
    with pytest.raises(L.LifecycleInputError):
        L.build_lifecycle_report(
            evidence_root=ROOT, synthetic_fixture=True, now_utc=NOW
        )
    with pytest.raises(L.LifecycleInputError):
        L.generate_request_package(
            evidence_root=ROOT,
            out_dir=tmp_path / "repo-synthetic",
            synthetic_fixture=True,
            now_utc=NOW,
        )
    with pytest.raises(L.LifecycleInputError):
        L.build_lifecycle_report(
            evidence_root=fixture["root"],
            synthetic_fixture="true",
            now_utc=NOW,
        )
    with pytest.raises(L.LifecycleInputError):
        L.build_lifecycle_report(
            evidence_root=fixture["root"],
            synthetic_fixture=1,
            now_utc=NOW,
        )


@pytest.mark.parametrize(
    "mutation",
    [
        "condition_missing",
        "condition_duplicate",
        "condition_unknown_id",
        "condition_met_false",
        "condition_met_string",
        "package_schema_wrong",
        "status_approved",
        "approval_issued_true",
        "execution_authorized_true",
        "synthetic_only_string",
        "request_contract_approval_true",
        "request_contract_missing",
        "bound_values_cumulative_105",
        "inputs_missing_entry",
        "source_pins_tamper",
        "approval_bindings_approver_tamper",
        "approval_bindings_missing",
        "phase_boundaries_tamper",
        "generated_by_tamper",
        "no_execution_statement_tamper",
        "wave14_independence_false",
        "manifest_extra_file",
        "manifest_missing_file",
        "inputs_hash_tamper",
    ],
)
def test_generated_request_package_rejects_tampering_and_approval_claims(
    tmp_path: Path, mutation: str
) -> None:
    fx = _make_fixture(tmp_path)
    root = fx["root"]
    out_dir = root / "request-output"
    L.generate_request_package(
        evidence_root=root,
        out_dir=out_dir,
        synthetic_fixture=True,
        now_utc=NOW,
    )
    package_path = out_dir / "request-package.json"
    package = _load(package_path)
    if mutation == "condition_missing":
        package["generation_conditions"].pop()
    elif mutation == "condition_duplicate":
        package["generation_conditions"].append(
            copy.deepcopy(package["generation_conditions"][0])
        )
    elif mutation == "condition_unknown_id":
        package["generation_conditions"][0]["id"] = "UNKNOWN_CONDITION"
    elif mutation == "condition_met_false":
        package["generation_conditions"][0]["met"] = False
    elif mutation == "condition_met_string":
        package["generation_conditions"][0]["met"] = "true"
    elif mutation == "package_schema_wrong":
        package["schema"] = "r7-sf1c-wave20-execution-request/9.9.9"
    elif mutation == "status_approved":
        package["status"] = "APPROVED"
    elif mutation == "approval_issued_true":
        package["approval_issued"] = True
    elif mutation == "execution_authorized_true":
        package["execution_authorized"] = True
    elif mutation == "synthetic_only_string":
        package["synthetic_only"] = "true"
    elif mutation == "request_contract_approval_true":
        package["request_contract"]["approval_issued"] = True
    elif mutation == "request_contract_missing":
        package.pop("request_contract")
    elif mutation == "bound_values_cumulative_105":
        package["bound_values"]["cumulative_evaluator_calls"] = 105
    elif mutation == "inputs_missing_entry":
        package["inputs"].pop("wave20_external_evidence")
    elif mutation == "source_pins_tamper":
        package["source_pins"]["note"] = "TAMPERED"
    elif mutation == "approval_bindings_approver_tamper":
        package["approval_bindings_required"]["approver"] = "model_can_approve"
    elif mutation == "approval_bindings_missing":
        package.pop("approval_bindings_required")
    elif mutation == "phase_boundaries_tamper":
        package["phase_boundaries"]["circular_dependency_introduced"] = True
    elif mutation == "generated_by_tamper":
        package["generated_by"] = "other-tool"
    elif mutation == "no_execution_statement_tamper":
        package["no_execution_statement"] = ""
    elif mutation == "inputs_hash_tamper":
        package["inputs"]["wave14_manifest"]["sha256"] = "0" * 64
    elif mutation == "manifest_missing_file":
        (out_dir / "phase-boundaries.json").unlink()
    elif mutation == "wave14_independence_false":
        package["wave14_independence"]["wave14_package_after_generation_verified"] = False
    elif mutation == "manifest_extra_file":
        extra = out_dir / "unexpected.txt"
        extra.write_text("extra", encoding="utf-8")
    _write(package_path, package)
    _reseal_request_manifest(root, out_dir)
    with pytest.raises(L.LifecycleInputError):
        L.build_lifecycle_report(
            evidence_root=root,
            synthetic_fixture=True,
            request_package_dir=out_dir,
            now_utc=NOW,
        )


def test_generated_request_output_safety_and_no_overwrite(tmp_path: Path) -> None:
    fx = _make_fixture(tmp_path)
    root = fx["root"]
    wave14_before = _tree_hash(root, L.WAVE14_PACKAGE_REL)
    out_dir = root / "safe-request-output"
    L.generate_request_package(
        evidence_root=root,
        out_dir=out_dir,
        synthetic_fixture=True,
        now_utc=NOW,
    )
    package_before = _sha_file(out_dir / "request-package.json")
    with pytest.raises(L.RequestGenerationBlocked) as exc:
        L.generate_request_package(
            evidence_root=root,
            out_dir=out_dir,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert "OUTPUT_NOT_EMPTY" in exc.value.blocked_by
    assert _sha_file(out_dir / "request-package.json") == package_before

    outside = tmp_path / "outside-output"
    with pytest.raises(L.RequestGenerationBlocked) as exc:
        L.generate_request_package(
            evidence_root=root,
            out_dir=outside,
            synthetic_fixture=True,
            now_utc=NOW,
        )
    assert "OUTPUT_PATH" in exc.value.blocked_by
    assert not outside.exists()

    for forbidden_rel, code in (
        (L.WAVE14_PACKAGE_REL, "WAVE14_ISOLATION"),
        (L.HISTORICAL_WAVE19_REQUEST_REL, "WAVE19_ISOLATION"),
        (
            "r7-evidence/r7-wave19-agent-a-closure-criteria/new-output",
            "HISTORICAL_EVIDENCE_ISOLATION",
        ),
    ):
        target = root / forbidden_rel
        target_existed = target.exists()
        with pytest.raises(L.RequestGenerationBlocked) as exc:
            L.generate_request_package(
                evidence_root=root,
                out_dir=target,
                synthetic_fixture=True,
                now_utc=NOW,
            )
        assert code in exc.value.blocked_by
        if not target_existed:
            assert not target.exists()
    assert _tree_hash(root, L.WAVE14_PACKAGE_REL) == wave14_before
    assert not (root / L.HISTORICAL_WAVE19_REQUEST_REL).exists()

    allowed = root / "r7-evidence/r7-wave20-agent-c-new-output"
    generated = L.generate_request_package(
        evidence_root=root,
        out_dir=allowed,
        synthetic_fixture=True,
        now_utc=NOW,
    )
    assert generated["ok"] is True
    assert (allowed / "request-package.json").is_file()
    allowed_report = L.build_lifecycle_report(
        evidence_root=root,
        synthetic_fixture=True,
        request_package_dir=allowed,
        now_utc=NOW,
    )
    assert allowed_report["request_package_exists"] is True
    assert allowed_report["current_state"] == "READY_FOR_APPROVAL"


def test_baseline_and_historical_evidence_integrity_read_only() -> None:
    baseline = ROOT / "r7-evidence/r7-wave20-baseline/FILE-SHA.tsv"
    assert baseline.is_file()
    rows = [
        line
        for line in baseline.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert rows[0].split("\t")[:2] == ["sha256", "bytes"]
    assert len(rows) - 1 == 511
    mismatches: list[str] = []
    for line in rows[1:]:
        digest, size, rel = line.split("\t", 2)
        path = ROOT / rel
        if not path.is_file():
            mismatches.append(f"missing:{rel}")
        elif _sha_file(path) != digest or path.stat().st_size != int(size):
            mismatches.append(f"changed:{rel}")
    assert mismatches == []
    # The Wave 19 frozen snapshot script/check is owned by this same directory
    # and is rerun separately for the final evidence snapshot.
    for p in (
        L.EXTERNAL_EVIDENCE_REL,
        L.RUNTIME_VERIFICATION_REL,
        L.RUNTIME_CLOSURE_MAPPING_REL,
        L.REQUEST_PARAMETERS_REL,
    ):
        assert not (ROOT / p).exists()
