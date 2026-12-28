from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "benchmarks/docking_search_v2"))

import step11_stage2_5_9_w2_external_expected_label_audit as audit  # noqa: E402


@pytest.fixture(scope="module")
def artifacts() -> dict:
    return audit.build_artifacts()


def _copy_evidence(tmp_path: Path) -> Path:
    destination = tmp_path / "evidence"
    shutil.copytree(audit.EVIDENCE_DIR, destination)
    return destination


def _verdict_protocol(**flags: bool) -> dict:
    claims = [
        {"claim_id": f"X-C{index}", "decisive": decisive}
        for index, decisive in enumerate(flags.values(), start=1)
    ]
    return {"claim_matrix": {"M56_X": {"claims": claims}}}


def _verdict_rows(statuses: list[str], flags: list[bool]) -> list[dict]:
    return [
        {
            "pair_id": "M56_X",
            "claim_id": f"X-C{index}",
            "decisive": flag,
            "claim_status": status,
        }
        for index, (status, flag) in enumerate(
            zip(statuses, flags, strict=True), start=1
        )
    ]


def test_module_imports_offline_with_torch_disabled() -> None:
    code = (
        "import sys; sys.modules['torch'] = None; "
        "sys.path.insert(0, 'benchmarks/docking_search_v2'); "
        "import step11_stage2_5_9_w2_external_expected_label_audit as audit; "
        "assert audit.TASK_ID == 'p0_external_expected_label_audit_a02_n01'; "
        "assert audit.OFFICIAL_K == 101; "
        "assert audit.EXPECTED_PAIR_COUNT == 8; "
        "assert audit.EXPECTED_POSITION_COUNT == 88"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr


def test_frozen_protocol_and_m56_inputs_are_verified(artifacts: dict) -> None:
    for name, expected in audit.PROTOCOL_FILES_SHA256.items():
        assert audit.sha256_file(audit.EVIDENCE_DIR / name) == expected
    for name, expected in audit.FROZEN_M56_FILES_SHA256.items():
        assert audit.sha256_file(audit.M56_EVIDENCE_DIR / name) == expected
    frozen = artifacts["frozen"]
    assert frozen["m56_pair_count"] == 8
    assert frozen["m56_position_count"] == 88
    assert frozen["claim_count"] == 11
    assert frozen["decisive_claim_count"] == 7
    protocol = artifacts["protocol"]
    assert protocol["preregistration_status"] == (
        "FROZEN_BEFORE_EXTERNAL_EVIDENCE_RETRIEVAL"
    )
    assert protocol["scope"]["frozen_panel_preserved"]["official_k"] == 101
    for gate in ("g4_status", "g6_status", "r41_status"):
        assert protocol["scope"]["frozen_panel_preserved"][gate] == "BLOCKED"


def test_source_registry_covers_all_unique_retrieval_records(
    artifacts: dict,
) -> None:
    rows = artifacts["source_rows"]
    assert len(rows) == 46
    assert len({row["source_id"] for row in rows}) == 46
    assert len({row["source_name"] for row in rows}) == 46
    assert {row["source_name"] for row in rows} == set(audit.RETRIEVAL_RECORDS)
    for row in rows:
        assert row["source_id"].startswith("S259-W2-")
        assert row["requested_url"].startswith("https://")
        assert row["final_url"].startswith("https://")
        assert row["retrieved_at_utc"].endswith("Z")
        assert isinstance(row["http_status"], int)
        assert row["bytes"] > 0
        assert len(row["sha256"]) == 64
        assert row["source_class"] in {
            "primary_peer_reviewed_article",
            "official_pdb_record",
            "public_primary_database_record",
            "preprint_conference_thesis_patent",
            "review_or_secondary_commentary",
        }
        if row["access_level"] in (
            "ACCESS_BLOCKED_HTTP_403",
            "SERVICE_ERROR_HTTP_503",
        ):
            assert row["can_be_decisive"] is False
            assert row["evidentiary_eligibility"] == "INELIGIBLE_ACCESS_ERROR"
    status_counts = artifacts["audit"]["summary"]["http_status_counts"]
    assert status_counts == {"200": 38, "403": 5, "503": 3}


def test_claim_and_pair_denominators_are_frozen(artifacts: dict) -> None:
    audit_doc = artifacts["audit"]
    claim_rows = artifacts["claim_rows"]
    pair_rows = artifacts["pair_rows"]
    assert len(claim_rows) == 11
    assert sum(bool(row["decisive"]) for row in claim_rows) == 7
    assert {row["pair_id"] for row in claim_rows} == {"M56_A02", "M56_N01"}
    assert [row["pair_id"] for row in pair_rows] == ["M56_A02", "M56_N01"]
    assert audit_doc["denominators"] == {
        "audited_pairs": 2,
        "frozen_panel_pairs": 8,
        "frozen_panel_positions": 88,
        "claims_total": 11,
        "decisive_claims": 7,
        "nondecisive_claims": 4,
        "decisive_supported": 2,
        "decisive_inaccessible": 5,
        "decisive_conflicting": 0,
        "decisive_insufficient": 0,
        "unresolved_claims_total": 7,
        "abstained_pair_count": 2,
        "abstained_pairs": ["M56_A02", "M56_N01"],
    }
    required_pair_fields = {
        "pair_id",
        "query_pdb",
        "reference_pdb",
        "query_ligand_ccd",
        "reference_ligand_ccd",
        "expected_label",
        "pair_verdict",
        "decisive_claim_statuses",
        "nondecisive_claim_statuses",
        "unresolved_claims",
        "source_ids",
    }
    required_claim_fields = {
        "claim_id",
        "pair_id",
        "claim",
        "decisive",
        "claim_status",
        "directness",
        "supporting_source_ids",
        "conflicting_source_ids",
        "evidence_locators",
        "inference_steps",
        "unresolved_reason",
    }
    for row in pair_rows:
        assert required_pair_fields <= set(row)
        assert row["pair_verdict"] == "INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN"
        assert row["frozen_label_preserved"] is True
        assert row["proposed_label_change"] is None
    expected_labels = {
        "M56_A02": "UNKNOWN_AMBIGUOUS_LIGAND_POSITION",
        "M56_N01": "DOMAIN_ALIGNED_NO_POCKET_OVERLAP",
    }
    for row in pair_rows:
        assert row["expected_label"] == expected_labels[row["pair_id"]]
        assert (
            audit_doc["recommended_disposition"]["proposed_labels"][row["pair_id"]]
            == expected_labels[row["pair_id"]]
        )
    for row in claim_rows:
        assert required_claim_fields <= set(row)
        assert len(row["evidence_locators"]) == len(row["evidence_ids"])
        assert set(row["attempted_source_ids"]) >= set(row["supporting_source_ids"])


def test_claim_statuses_are_fail_closed_on_synthetic_mutations(
    artifacts: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    protocol = artifacts["protocol"]
    evidence_items = artifacts["evidence_items"]
    outcomes = copy.deepcopy(audit.CLAIM_OUTCOMES)
    # N01-C2 has only abstract + access-barrier evidence; it cannot be promoted
    # to SUPPORTED_DIRECT without an eligible primary source.
    outcomes["N01-C2"] = {
        **outcomes["N01-C2"],
        "claim_status": "SUPPORTED_DIRECT",
        "directness": "DIRECT_EXACT",
        "inference_steps": [],
        "unresolved_reason": "",
    }
    monkeypatch.setattr(audit, "CLAIM_OUTCOMES", outcomes)
    with pytest.raises(audit.AuditError, match="lacks supporting evidence"):
        audit.build_claim_rows(protocol, evidence_items)


def test_pair_verdict_truth_table_and_fail_closed_cases() -> None:
    supported_flags = [True, True]
    supported_protocol = _verdict_protocol(first=True, second=True)
    supported_rows = _verdict_rows(
        ["SUPPORTED_DIRECT", "SUPPORTED_INFERRED"], supported_flags
    )
    assert (
        audit.derive_pair_verdict(
            "M56_X", supported_rows, supported_protocol
        )
        == "EXPECTED_LABEL_SUPPORTED_BY_EXTERNAL_EVIDENCE"
    )
    insufficient_rows = _verdict_rows(
        ["SUPPORTED_INFERRED", "INACCESSIBLE_RECORDED"], supported_flags
    )
    assert (
        audit.derive_pair_verdict(
            "M56_X", insufficient_rows, supported_protocol
        )
        == "INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN"
    )
    insufficient_rows = _verdict_rows(
        ["SUPPORTED_INFERRED", "INSUFFICIENT_EVIDENCE"], supported_flags
    )
    assert (
        audit.derive_pair_verdict(
            "M56_X", insufficient_rows, supported_protocol
        )
        == "INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN"
    )
    conflict_rows = _verdict_rows(
        ["SUPPORTED_INFERRED", "CONFLICTING_EVIDENCE"], supported_flags
    )
    direct_conflict = [
        {
            "claim_id": "X-C2",
            "stance": "CONFLICTING",
            "decisive_support_allowed": True,
        }
    ]
    assert (
        audit.derive_pair_verdict(
            "M56_X", conflict_rows, supported_protocol, direct_conflict
        )
        == "EXPECTED_LABEL_CONTRADICTED_BY_EXTERNAL_EVIDENCE"
    )
    mixed_conflict = [
        {
            "claim_id": "X-C2",
            "stance": "CONFLICTING",
            "decisive_support_allowed": True,
        },
        {
            "claim_id": "X-C2",
            "stance": "SUPPORTING",
            "decisive_support_allowed": True,
        },
    ]
    assert (
        audit.derive_pair_verdict(
            "M56_X", conflict_rows, supported_protocol, mixed_conflict
        )
        == "CONFLICTING_EXTERNAL_EVIDENCE_UNKNOWN"
    )
    assert (
        audit.derive_pair_verdict(
            "M56_X", conflict_rows, supported_protocol, None
        )
        == "CONFLICTING_EXTERNAL_EVIDENCE_UNKNOWN"
    )
    no_decisive_flags = [False, False]
    no_decisive_protocol = _verdict_protocol(first=False, second=False)
    no_decisive_rows = _verdict_rows(
        ["SUPPORTED_DIRECT", "SUPPORTED_INFERRED"], no_decisive_flags
    )
    with pytest.raises(audit.AuditError, match="no decisive claims"):
        audit.derive_pair_verdict(
            "M56_X", no_decisive_rows, no_decisive_protocol
        )
    mismatched_rows = [
        {
            "pair_id": "M56_X",
            "claim_id": "X-C1",
            "decisive": True,
            "claim_status": "SUPPORTED_DIRECT",
        }
    ]
    with pytest.raises(audit.AuditError, match="denominator mismatch"):
        audit.derive_pair_verdict(
            "M56_X", mismatched_rows, supported_protocol
        )


def test_evidence_eligibility_and_traceability(artifacts: dict) -> None:
    source_by_id = {row["source_id"]: row for row in artifacts["source_rows"]}
    claim_rows = {row["claim_id"]: row for row in artifacts["claim_rows"]}
    evidence_items = artifacts["evidence_items"]
    assert len(evidence_items) == 47
    for item in evidence_items:
        assert item["source_id"] in source_by_id
        source = source_by_id[item["source_id"]]
        assert item["source_name"] == source["source_name"]
        assert item["source_sha256"] == source["sha256"]
        assert item["source_bytes"] == source["bytes"]
        assert item["locator"]
        assert item["excerpt"]
        assert item["excerpt_sha256"] == audit.sha256_bytes(
            item["excerpt"].encode("utf-8")
        )
        assert item["support_status"] in {
            "SUPPORTS",
            "CONFLICTS",
            "INACCESSIBLE",
            "CONTEXT_ONLY",
            "INSUFFICIENT",
        }
        if item["decisive_support_allowed"]:
            assert source["can_be_decisive"] is True
            assert item["directness"] in {
                "DIRECT_EXACT",
                "DIRECT_PROTEIN_LIGAND",
                "INFERRED_SINGLE_STEP",
            }
            assert item["stance"] in {"SUPPORTING", "CONFLICTING"}
        if source["access_level"] in (
            "ABSTRACT_ONLY",
            "METADATA_ONLY",
            "METADATA_AND_ABSTRACT",
            "SEARCH_METADATA_AND_ABSTRACTS",
            "ACCESS_BLOCKED_HTTP_403",
            "SERVICE_ERROR_HTTP_503",
        ):
            assert item["decisive_support_allowed"] is False
    for claim_id, row in claim_rows.items():
        for evidence_id in row["evidence_ids"]:
            evidence = next(
                item
                for item in evidence_items
                if item["evidence_id"] == evidence_id
            )
            assert evidence["claim_id"] == claim_id
            if row["claim_status"].startswith("SUPPORTED_"):
                eligible = [
                    item
                    for item in evidence_items
                    if item["claim_id"] == claim_id
                    and item["stance"] == "SUPPORTING"
                    and (
                        not row["decisive"]
                        or item["decisive_support_allowed"]
                    )
                ]
                assert eligible
        if row["claim_status"] == "INACCESSIBLE_RECORDED":
            assert any(
                item["stance"] == "ACCESS_BARRIER"
                for item in evidence_items
                if item["claim_id"] == claim_id
            )
            assert row["unresolved_reason"]


def test_build_is_deterministic_manifest_complete_and_small(
    artifacts: dict,
) -> None:
    rebuilt = audit.build_artifacts()
    assert rebuilt["files"] == artifacts["files"]
    assert set(artifacts["files"]) == set(audit.OUTPUT_FILE_NAMES)
    manifest = json.loads(
        artifacts["files"]["sha256_manifest.json"].decode("utf-8")
    )
    expected_paths = sorted(
        set(audit.PROTOCOL_FILES_SHA256)
        | (set(audit.OUTPUT_FILE_NAMES) - {"sha256_manifest.json"})
    )
    actual_paths = [entry["path"] for entry in manifest["files"]]
    assert len(actual_paths) == len(set(actual_paths))
    assert set(actual_paths) == set(expected_paths)
    assert manifest["manifest_excludes_self"] is True
    for entry in manifest["files"]:
        path = audit.EVIDENCE_DIR / entry["path"]
        data = path.read_bytes()
        assert entry["bytes"] == len(data)
        assert entry["sha256"] == audit.sha256_bytes(data)
        assert len(data) < 2 * 1024 * 1024
    for name, data in artifacts["files"].items():
        assert (audit.EVIDENCE_DIR / name).read_bytes() == data
        assert len(data) < 2 * 1024 * 1024
    result = audit.verify_evidence()
    assert result["status"] == "VERIFY_OK"
    assert result["source_cache_verification"] is None


def test_verify_detects_tampering_and_fail_closed_errors(
    tmp_path: Path,
) -> None:
    for name in (
        "source_registry.tsv",
        "claim_evidence.tsv",
        "external_evidence_audit.json",
        "REPORT.ko.md",
        "sha256_manifest.json",
    ):
        evidence_dir = _copy_evidence(tmp_path / name.replace(".", "_"))
        path = evidence_dir / name
        path.write_bytes(path.read_bytes() + b"tampered")
        with pytest.raises(audit.AuditError):
            audit.verify_evidence(evidence_dir)
    extra_dir = _copy_evidence(tmp_path / "extra")
    (extra_dir / "unexpected.txt").write_text("extra", encoding="utf-8")
    with pytest.raises(audit.AuditError, match="unexpected evidence files"):
        audit.verify_evidence(extra_dir)
    protocol_dir = _copy_evidence(tmp_path / "protocol")
    protocol_path = protocol_dir / "evidence_eligibility_protocol.json"
    protocol_path.write_bytes(protocol_path.read_bytes() + b" ")
    with pytest.raises(audit.AuditError, match="frozen protocol hash mismatch"):
        audit.verify_evidence(protocol_dir)
    missing_cache = tmp_path / "no_such_cache"
    with pytest.raises(audit.AuditError, match="source cache directory missing"):
        audit.validate_source_cache(missing_cache)
    empty_cache = tmp_path / "empty_cache"
    empty_cache.mkdir()
    with pytest.raises(audit.AuditError, match="missing="):
        audit.validate_source_cache(empty_cache)


def test_tampered_m56_input_is_rejected(tmp_path: Path) -> None:
    tampered_dir = tmp_path / "m56"
    shutil.copytree(audit.M56_EVIDENCE_DIR, tampered_dir)
    ledger = tampered_dir / "all_position_ledger.tsv"
    ledger.write_bytes(ledger.read_bytes() + b"\n")
    with pytest.raises(audit.AuditError, match="frozen M56 hash mismatch"):
        audit._load_protocol_and_verify(
            audit.EVIDENCE_DIR, m56_dir=tampered_dir
        )


def test_report_and_json_record_limits_and_reproducible_commands(
    artifacts: dict,
) -> None:
    report = (
        audit.EVIDENCE_DIR / "REPORT.ko.md"
    ).read_text(encoding="utf-8")
    audit_doc = artifacts["audit"]
    assert "HTTP 403" in report
    assert "HTTP 503" in report
    assert "INSUFFICIENT_EXTERNAL_EVIDENCE_UNKNOWN" in report
    assert "UNKNOWN_AMBIGUOUS_LIGAND_POSITION" in report
    assert "DOMAIN_ALIGNED_NO_POCKET_OVERLAP" in report
    assert "W3" in report
    assert "자체 좌표 재계산" in report
    assert "해시" in report
    assert audit_doc["scope_and_invariants"]["frozen_labels_modified"] is False
    assert audit_doc["scope_and_invariants"]["own_geometry_recomputed"] is False
    assert audit_doc["scope_and_invariants"]["w3_outputs_used_as_truth"] is False
    assert audit_doc["scope_and_invariants"]["official_approval_issued"] is False
    assert audit_doc["scope_and_invariants"]["g4_status"] == "BLOCKED"
    assert audit_doc["scope_and_invariants"]["g6_status"] == "BLOCKED"
    assert audit_doc["scope_and_invariants"]["r41_status"] == "BLOCKED"
    completed = subprocess.run(
        [
            sys.executable,
            str(
                ROOT
                / "benchmarks/docking_search_v2/"
                "step11_stage2_5_9_w2_external_expected_label_audit.py"
            ),
            "verify",
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["status"] == "VERIFY_OK"
    assert len(payload["files_verified"]) == 7


def test_source_cache_verification_skips_or_checks_local_cache() -> None:
    if not audit.DEFAULT_SOURCE_DIR.is_dir():
        pytest.skip("local source cache not present in CI checkout")
    result = audit.validate_source_cache()
    assert result["source_snapshots_verified"] == 46
    assert result["excerpt_checks"] == 47
    assert result["http_status_counts"] == {"200": 38, "403": 5, "503": 3}
