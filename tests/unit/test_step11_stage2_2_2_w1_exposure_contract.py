"""Tests for Step 11 Stage 2.2.2 W1 Protocol v2.1 binding & P1-08 audit."""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = ROOT / "benchmarks" / "docking_search_v2"
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import step11_sealed_r5_protocol_v2_1_amendment as amendment_mod  # noqa: E402
import step11_sealed_r5_protocol_v2_contract as parent_mod  # noqa: E402
import step11_stage2_2_2_exposure_and_contract_audit as audit  # noqa: E402

EVIDENCE_DIR = BENCH_DIR / "evidence"
OUTPUT_JSON = EVIDENCE_DIR / (
    "step11_stage2_2_2_w1_exposure_contract_audit.json"
)
OUTPUT_MD = EVIDENCE_DIR / (
    "step11_stage2_2_2_w1_exposure_contract_audit.md"
)
PARENT_CONTRACT_JSON = EVIDENCE_DIR / (
    "step11_stage2_sealed_r5_protocol_v2_contract.json"
)
AMENDMENT_CONTRACT_JSON = EVIDENCE_DIR / (
    "step11_stage2_2_w1_protocol_v2_1_contract.json"
)
PARENT_SOURCE_PATH = BENCH_DIR / "step11_sealed_r5_protocol_v2_contract.py"
EXPECTED_SET_COUNTS = {
    "external_existing772_non1801": 625,
    "external_priority313_non1801": 250,
    "external_non1801_union": 875,
    "affected_87_pb_pass_candidates": 87,
    "affected_87_external_targets": 21,
}
EXPECTED_OVERLAP_MATRIX = {
    "external_existing772_non1801": {
        "training_manifest_4269": 4,
        "eval_canonical_900_cases": 12,
        "strict_prior_g4_scope_21548": 46,
        "historical_docking_rmsd_outcome_metrics": 12,
        "locked_v1_sealed_runs": 0,
    },
    "external_priority313_non1801": {
        "training_manifest_4269": 4,
        "eval_canonical_900_cases": 4,
        "strict_prior_g4_scope_21548": 22,
        "historical_docking_rmsd_outcome_metrics": 4,
        "locked_v1_sealed_runs": 0,
    },
    "external_non1801_union": {
        "training_manifest_4269": 8,
        "eval_canonical_900_cases": 16,
        "strict_prior_g4_scope_21548": 68,
        "historical_docking_rmsd_outcome_metrics": 16,
        "locked_v1_sealed_runs": 0,
    },
    "affected_87_pb_pass_candidates": {
        "training_manifest_4269": 0,
        "eval_canonical_900_cases": 0,
        "strict_prior_g4_scope_21548": 0,
        "historical_docking_rmsd_outcome_metrics": 0,
        "locked_v1_sealed_runs": 0,
    },
    "affected_87_external_targets": {
        "training_manifest_4269": 0,
        "eval_canonical_900_cases": 0,
        "strict_prior_g4_scope_21548": 7,
        "historical_docking_rmsd_outcome_metrics": 0,
        "locked_v1_sealed_runs": 0,
    },
}
EXPECTED_TRAIN_OVERLAPS = {
    "10QF",
    "14CN",
    "14CP",
    "14CQ",
    "24ZP",
    "24ZQ",
    "37EU",
    "8ZIO",
}
EXPECTED_EVAL_OVERLAPS = {
    "45NZ",
    "8VNX",
    "8VUB",
    "8VUM",
    "9BO0",
    "9BO2",
    "9D04",
    "9F8H",
    "9FSJ",
    "9HK5",
    "9HYH",
    "9MSV",
    "9OO9",
    "9Q9B",
    "9R25",
    "9S18",
}
EXPECTED_STRICT_TARGET_OVERLAPS = {
    "9BQ7",
    "9BQA",
    "9D5E",
    "9D5F",
    "9D5H",
    "9D5P",
    "9KJN",
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _sha256_sorted_ids(ids: list[str]) -> str:
    payload = "".join(f"{item}\n" for item in sorted(ids))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@pytest.fixture(scope="module")
def evidence() -> dict[str, Any]:
    assert OUTPUT_JSON.exists()
    return json.loads(OUTPUT_JSON.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def parent_contract() -> dict[str, Any]:
    return json.loads(
        PARENT_CONTRACT_JSON.read_text(encoding="utf-8")
    )


@pytest.fixture(scope="module")
def amendment_contract() -> dict[str, Any]:
    return json.loads(
        AMENDMENT_CONTRACT_JSON.read_text(encoding="utf-8")
    )


def _bind_valid_kwargs() -> dict[str, Any]:
    return {
        "parent_file_sha256": _sha256_file(PARENT_CONTRACT_JSON),
        "amendment_file_sha256": _sha256_file(
            AMENDMENT_CONTRACT_JSON
        ),
        "parent_source_sha256": _sha256_file(PARENT_SOURCE_PATH),
        "expected_parent_contract_file_sha256": (
            audit.EXPECTED_PARENT_CONTRACT_FILE_SHA256
        ),
        "expected_amendment_contract_file_sha256": (
            audit.EXPECTED_V2_1_CONTRACT_FILE_SHA256
        ),
        "expected_parent_source_sha256": (
            audit.EXPECTED_PARENT_SOURCE_SHA256
        ),
        "k_realized": audit.K_REALIZED,
        "require_provenance_hashes": True,
    }


def _local_caches_available() -> bool:
    required = (
        audit.LOCAL_PROTECTED_REFS,
        audit.LOCAL_PROTECTED_FULL_FASTA,
        audit.LOCAL_1801_MANIFEST,
        audit.LOCAL_W2_DETAIL,
        audit.LOCAL_OPTION_A_FASTA,
        audit.LOCAL_W3_MMSEQS_TSV,
        audit.LOCAL_W3_QUERY_FASTA,
        audit.LOCAL_W3_TARGET_FASTA,
        audit.LOCAL_TRAIN_MANIFEST,
        audit.LOCAL_EVAL_CANONICAL,
        audit.LOCAL_PART_B_SCOPE_SETS,
        audit.LOCAL_PRIOR_COHORTS,
    )
    return all(path.exists() for path in required)


# ---------------------------------------------------------------------------
# Import hygiene / committed evidence contract
# ---------------------------------------------------------------------------


def test_zero_torch_import_hygiene() -> None:
    code = (
        "import sys\n"
        "sys.modules['torch'] = None\n"
        "sys.modules['rdkit'] = None\n"
        "sys.modules['numpy'] = None\n"
        f"sys.path.insert(0, {str(BENCH_DIR)!r})\n"
        "import step11_stage2_2_2_exposure_and_contract_audit as mod\n"
        "assert sys.modules['torch'] is None\n"
        "assert mod.EXPECTED_PARENT_PROTOCOL_SHA256 == "
        "'fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1'\n"
        "assert mod.EXPECTED_PROTOCOL_V2_1_SHA256 == "
        "'0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8'\n"
        "assert mod.V2_1_WINDOW_START_UTC == '2015-01-01T00:00:00Z'\n"
        "assert mod.PARENT_WINDOW_START_UTC == '2021-01-01T00:00:00Z'\n"
        "assert callable(mod.validate_protocol_v2_1_amendment_contract)\n"
        "assert callable(mod.build_audit_evidence)\n"
        "print('IMPORT_OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "IMPORT_OK" in proc.stdout
    assert not hasattr(audit, "torch")


def test_committed_evidence_exists_and_size_guard(
    evidence: dict[str, Any],
) -> None:
    raw = OUTPUT_JSON.read_bytes()
    assert len(raw) < 2 * 1024 * 1024
    assert OUTPUT_MD.exists()
    assert OUTPUT_MD.stat().st_size > 2000
    assert evidence["schema_id"] == audit.SCHEMA_ID
    assert evidence["stage"] == audit.STAGE
    assert evidence["worker"] == "W1"
    assert evidence["base_commit"] == audit.BASE_COMMIT
    assert evidence["branch"] == audit.BRANCH
    assert evidence["status"] == (
        "COMPLETED_NON_SEALING_EXPOSURE_DETECTED_FAIL_CLOSED"
    )
    assert evidence["claim_flags"] == {
        key: False for key in audit.CLAIM_KEYS
    }
    assert evidence["G4_STATUS"] == "BLOCKED"
    assert evidence["G6_STATUS"] == "BLOCKED"
    assert evidence["STAGE2_TRAINING_AUTHORIZED"] is False
    assert evidence["stage2_training_authorized"] is False
    assert evidence["locked_v1_exists"] is False
    assert evidence["locked_v1_absent"] is True
    assert evidence["vault_sealed"] is False
    assert evidence["lock1_sealing_allowed"] is False
    guard = evidence["guard"]
    assert guard["locked_v1_exists"] is False
    assert guard["vault_sealed"] is False
    assert guard["vault_writes_performed"] is False
    for key in (
        "network_calls",
        "mmcif_downloads",
        "docking_runs_executed",
        "model_inferences_executed",
        "rmsd_evaluations_executed",
        "gpu_jobs",
    ):
        assert guard[key] == 0
    assert guard["zero_torch_runtime"] is True
    assert guard["claim_flags"] == {
        key: False for key in audit.CLAIM_KEYS
    }


def test_committed_evidence_metadata_and_limitations(
    evidence: dict[str, Any],
) -> None:
    assert evidence["locked_v1_exists"] is False
    assert evidence["protocol_v2_1_sha256"] == (
        audit.EXPECTED_PROTOCOL_V2_1_SHA256
    )
    assert evidence["parent_protocol_v2_sha256"] == (
        audit.EXPECTED_PARENT_PROTOCOL_SHA256
    )
    assert isinstance(evidence["limitations"], list)
    assert len(evidence["limitations"]) >= 5
    md = OUTPUT_MD.read_text(encoding="utf-8")
    assert "Protocol v2.1 Contract Lineage" in md
    assert "P1-08 Machine-Verifiable Exposure-History Audit" in md
    assert "ZERO_EXPOSURE_CLAIM_REFUTED" in md
    assert audit.EXPECTED_PROTOCOL_V2_1_SHA256 in md
    assert audit.EXPECTED_PARENT_PROTOCOL_SHA256 in md
    assert "locked_v1" in md


# ---------------------------------------------------------------------------
# Task 1: Protocol v2.1 contract lineage & Lock-1 binding (P1-05)
# ---------------------------------------------------------------------------


def test_committed_protocol_binding_preserves_both_digests(
    evidence: dict[str, Any],
    parent_contract: dict[str, Any],
    amendment_contract: dict[str, Any],
) -> None:
    section = evidence["protocol_v2_1_contract_binding"]
    record = section["binding_record"]
    assert record["binding_valid"] is True
    assert record["failed_checks"] == []
    assert all(record["checks"].values())
    assert record["protocol_v2_1_sha256"] == (
        audit.EXPECTED_PROTOCOL_V2_1_SHA256
    )
    assert record["parent_protocol_v2_sha256"] == (
        audit.EXPECTED_PARENT_PROTOCOL_SHA256
    )
    assert record["declared_protocol_v2_1_sha256"] == (
        audit.EXPECTED_PROTOCOL_V2_1_SHA256
    )
    assert record["declared_parent_protocol_v2_sha256"] == (
        audit.EXPECTED_PARENT_PROTOCOL_SHA256
    )
    assert record["lock1_sealing_allowed"] is False
    assert record["owner_approval_required"] is True
    assert record["protocol_v2_1_contract_status"] == (
        "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL"
    )
    assert record["validators"]["parent_protocol_v2"]["valid"] is True
    assert record["validators"]["parent_protocol_v2"][
        "digest_verified"
    ] is True
    assert record["validators"]["protocol_v2_1_amendment"][
        "valid"
    ] is True
    assert record["validators"]["protocol_v2_1_amendment"][
        "digest_verified"
    ] is True
    assert record["validator_functions"]["protocol_v2_1"] == (
        "step11_sealed_r5_protocol_v2_1_amendment."
        "validate_protocol_v2_1_amendment"
    )
    assert record["validator_functions"][
        "protocol_v2_1_kickoff_alias"
    ] == "validate_protocol_v2_1_amendment_contract"
    assert parent_contract["protocol_sha256"] == (
        audit.EXPECTED_PARENT_PROTOCOL_SHA256
    )
    assert amendment_contract["protocol_v2_1_sha256"] == (
        audit.EXPECTED_PROTOCOL_V2_1_SHA256
    )
    assert amendment_contract["parent_protocol_v2_sha256"] == (
        parent_contract["protocol_sha256"]
    )
    assert amendment_contract[
        "parent_protocol_v2_contract_file_sha256"
    ] == _sha256_file(PARENT_CONTRACT_JSON)
    assert _sha256_file(PARENT_CONTRACT_JSON) == (
        audit.EXPECTED_PARENT_CONTRACT_FILE_SHA256
    )
    assert _sha256_file(PARENT_SOURCE_PATH) == (
        audit.EXPECTED_PARENT_SOURCE_SHA256
    )
    assert _sha256_file(AMENDMENT_CONTRACT_JSON) == (
        audit.EXPECTED_V2_1_CONTRACT_FILE_SHA256
    )
    assert parent_mod.compute_protocol_v2_digest(parent_contract) == (
        audit.EXPECTED_PARENT_PROTOCOL_SHA256
    )
    assert amendment_mod.compute_protocol_v2_1_digest(
        amendment_contract
    ) == audit.EXPECTED_PROTOCOL_V2_1_SHA256
    assert section["lock1_binding_record"][
        "protocol_v2_1_sha256"
    ] == audit.EXPECTED_PROTOCOL_V2_1_SHA256
    assert section["lock1_binding_record"][
        "parent_protocol_v2_sha256"
    ] == audit.EXPECTED_PARENT_PROTOCOL_SHA256


def test_committed_window_authorization_and_lock1_classification(
    evidence: dict[str, Any],
) -> None:
    section = evidence["protocol_v2_1_contract_binding"]
    window = section["evaluation_window_authorization"]
    assert window["requested_window_start_utc"] == (
        "2015-01-01T00:00:00Z"
    )
    assert window["requested_window_end_utc"] == (
        "2026-12-23T00:00:00Z"
    )
    assert window["parent_v2_window_start_utc"] == (
        "2021-01-01T00:00:00Z"
    )
    assert window["parent_v2_authorizes_requested_window"] is False
    assert "2015-01-01" in (
        window["protocol_v2_1_allowed_candidate_windows"]
    )
    assert "2015-01-01" not in (
        window["parent_v2_allowed_candidate_windows"]
    )
    assert window["protocol_v2_1_policy_covers_requested_window"] is True
    assert window[
        "protocol_v2_1_authorizes_requested_window_under_digest"
    ] is True
    assert window["authorized_only_under_protocol_v2_1_sha256"] == (
        audit.EXPECTED_PROTOCOL_V2_1_SHA256
    )
    assert window["parent_protocol_v2_sha256"] == (
        audit.EXPECTED_PARENT_PROTOCOL_SHA256
    )
    assert window["owner_approval_required"] is True
    assert window["owner_approved"] is False
    assert window["effective_for_lock1_sealing"] is False
    assert window["lock1_sealing_allowed"] is False
    assert window["protocol_v2_1_contract_status"] == (
        "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL"
    )

    classification = section["lock1_cluster_count_classification"]
    assert classification["n_independent_clusters"] == 101
    assert classification["hard_min"] == 100
    assert classification["target"] == 150
    assert classification["status"] == (
        "HARD_MIN_MET_TARGET_NOT_MET"
    )
    assert classification["lock1_sealing_allowed"] is False
    assert classification["protocol_v2_1_sha256"] == (
        audit.EXPECTED_PROTOCOL_V2_1_SHA256
    )
    assert classification["parent_protocol_v2_sha256"] == (
        audit.EXPECTED_PARENT_PROTOCOL_SHA256
    )
    assert classification["contract_status"] == (
        "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL"
    )
    sensitivity = section["policy_sensitivity_classification_K96"]
    assert sensitivity["n_independent_clusters"] == 96
    assert sensitivity["status"] == "BLOCKED_HARD_MIN_NOT_MET"
    assert sensitivity["lock1_sealing_allowed"] is False
    assert sensitivity["protocol_v2_1_sha256"] == (
        audit.EXPECTED_PROTOCOL_V2_1_SHA256
    )
    policy = evidence["protocol_v2_section_5_1_reconciliation"][
        "policy_decision_dependency"
    ]
    assert policy["strict_protocol_v2_verbatim_K_realized"] == 101
    assert policy["strict_protocol_v2_verbatim_status"] == (
        "HARD_MIN_MET_TARGET_NOT_MET"
    )
    assert policy["K_if_external_non1801_excluded"] == 96
    assert policy["status_if_external_non1801_excluded"] == (
        "BLOCKED_HARD_MIN_NOT_MET"
    )
    assert policy["owner_decision_required_before_lock1"] is True
    assert policy["w3_final_K_realized"] == 101
    assert policy["w3_policy_rebuilt_K_excl_external_non1801"] == 96


def test_lock1_classifier_never_seals_while_v2_1_is_draft(
    amendment_contract: dict[str, Any],
) -> None:
    expected = {
        99: "BLOCKED_HARD_MIN_NOT_MET",
        100: "HARD_MIN_MET_TARGET_NOT_MET",
        101: "HARD_MIN_MET_TARGET_NOT_MET",
        149: "HARD_MIN_MET_TARGET_NOT_MET",
        150: "TARGET_MET_PENDING_OTHER_GATES",
        200: "TARGET_MET_PENDING_OTHER_GATES",
    }
    for count, status in expected.items():
        result = amendment_mod.classify_lock1_cluster_count_status_v2_1(
            count, contract=amendment_contract
        )
        assert result["status"] == status
        assert result["lock1_sealing_allowed"] is False
        assert result["protocol_v2_1_sha256"] == (
            audit.EXPECTED_PROTOCOL_V2_1_SHA256
        )
        assert result["parent_protocol_v2_sha256"] == (
            audit.EXPECTED_PARENT_PROTOCOL_SHA256
        )
        assert result["contract_status"] == (
            "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL"
        )
    for bad_count in (-1, 1.5, "101", True):
        with pytest.raises(ValueError):
            amendment_mod.classify_lock1_cluster_count_status_v2_1(
                bad_count, contract=amendment_contract
            )
    with pytest.raises(ValueError):
        amendment_mod.classify_lock1_cluster_count_status_v2_1(
            101, contract=amendment_contract, hard_min=90
        )
    with pytest.raises(ValueError):
        amendment_mod.classify_lock1_cluster_count_status_v2_1(
            101, contract=amendment_contract, target=120
        )


def test_protocol_binding_tamper_and_lineage_mismatch_fail_closed(
    parent_contract: dict[str, Any],
    amendment_contract: dict[str, Any],
) -> None:
    kwargs = _bind_valid_kwargs()
    baseline = audit.verify_protocol_v2_1_contract_binding(
        parent_contract, amendment_contract, **kwargs
    )
    assert baseline["binding_valid"] is True
    assert baseline["lock1_sealing_allowed"] is False

    # 1) v2.1 declared digest tampered.
    bad_digest = copy.deepcopy(amendment_contract)
    bad_digest["protocol_v2_1_sha256"] = "0" * 64
    result = audit.verify_protocol_v2_1_contract_binding(
        parent_contract, bad_digest, **kwargs
    )
    assert result["binding_valid"] is False
    assert result["lock1_sealing_allowed"] is False
    assert "protocol_v2_1_declared_digest_matches_expected" in (
        result["failed_checks"]
    )
    assert result["validators"]["protocol_v2_1_amendment"][
        "valid"
    ] is False

    # 2) v2.1 field weakened with attacker-recomputed digest.
    bad_scope = copy.deepcopy(amendment_contract)
    bad_scope["amendment_scope"] = "TEMPORAL_AND_FILTER_RELAXATION"
    bad_scope["protocol_v2_1_sha256"] = (
        amendment_mod.compute_protocol_v2_1_digest(bad_scope)
    )
    result = audit.verify_protocol_v2_1_contract_binding(
        parent_contract, bad_scope, **kwargs
    )
    assert result["binding_valid"] is False
    assert result["lock1_sealing_allowed"] is False
    assert result["validators"]["protocol_v2_1_amendment"][
        "valid"
    ] is False

    # 3) v2.1 parent digest lineage changed with recomputed child digest.
    bad_lineage = copy.deepcopy(amendment_contract)
    bad_lineage["parent_protocol_v2_sha256"] = "a" * 64
    bad_lineage["protocol_v2_1_sha256"] = (
        amendment_mod.compute_protocol_v2_1_digest(bad_lineage)
    )
    result = audit.verify_protocol_v2_1_contract_binding(
        parent_contract, bad_lineage, **kwargs
    )
    assert result["binding_valid"] is False
    assert result["lock1_sealing_allowed"] is False
    assert "protocol_v2_1_parent_digest_matches_parent_contract" in (
        result["failed_checks"]
    )

    # 4) Parent contract digest tampered.
    bad_parent = copy.deepcopy(parent_contract)
    bad_parent["protocol_sha256"] = "b" * 64
    result = audit.verify_protocol_v2_1_contract_binding(
        bad_parent, amendment_contract, **kwargs
    )
    assert result["binding_valid"] is False
    assert result["lock1_sealing_allowed"] is False
    assert result["validators"]["parent_protocol_v2"]["valid"] is False

    # 5) Provenance hashes mismatched (parent file / amendment / source).
    for key, value in (
        ("parent_file_sha256", "f" * 64),
        ("amendment_file_sha256", "e" * 64),
        ("parent_source_sha256", "d" * 64),
    ):
        overridden = dict(kwargs)
        overridden[key] = value
        result = audit.verify_protocol_v2_1_contract_binding(
            parent_contract, amendment_contract, **overridden
        )
        assert result["binding_valid"] is False
        assert result["lock1_sealing_allowed"] is False

    # 6) Out-of-policy window request is not authorized.
    bad_window = dict(kwargs)
    bad_window["requested_window_start_utc"] = "2014-01-01T00:00:00Z"
    result = audit.verify_protocol_v2_1_contract_binding(
        parent_contract, amendment_contract, **bad_window
    )
    assert result["binding_valid"] is False
    assert result["lock1_sealing_allowed"] is False
    assert result["evaluation_window_authorization"][
        "protocol_v2_1_authorizes_requested_window_under_digest"
    ] is False

    # 7) Invalid K is rejected fail-closed.
    bad_k = dict(kwargs)
    bad_k["k_realized"] = -1
    result = audit.verify_protocol_v2_1_contract_binding(
        parent_contract, amendment_contract, **bad_k
    )
    assert result["binding_valid"] is False
    assert result["lock1_sealing_allowed"] is False
    assert "lock1_classifier_succeeded" in result["failed_checks"]

    # 8) Even K >= target cannot seal while draft.
    high_k = dict(kwargs)
    high_k["k_realized"] = 200
    result = audit.verify_protocol_v2_1_contract_binding(
        parent_contract, amendment_contract, **high_k
    )
    assert result["binding_valid"] is True
    assert result["lock1_cluster_count_classification"]["status"] == (
        "TARGET_MET_PENDING_OTHER_GATES"
    )
    assert result["lock1_sealing_allowed"] is False
    assert result["lock1_cluster_count_classification"][
        "lock1_sealing_allowed"
    ] is False


# ---------------------------------------------------------------------------
# Task 2: Machine-verifiable exposure audit (P1-08)
# ---------------------------------------------------------------------------


def test_committed_exposure_audit_sets_and_counts(
    evidence: dict[str, Any],
) -> None:
    exposure = evidence["exposure_history_audit"]
    audited_sets = exposure["audited_sets"]
    assert {
        name: payload["count"]
        for name, payload in audited_sets.items()
    } == EXPECTED_SET_COUNTS
    for name, payload in audited_sets.items():
        ids = payload["pdb_ids"]
        assert len(ids) == len(set(ids)) == payload["count"]
        assert ids == sorted(ids)
        assert all(audit.canonical_pdb_id(item) == item for item in ids)
        assert payload["pdb_ids_sha256_newline"] == (
            _sha256_sorted_ids(ids)
        )
    external_union = set(
        audited_sets["external_non1801_union"]["pdb_ids"]
    )
    existing = set(
        audited_sets["external_existing772_non1801"]["pdb_ids"]
    )
    priority = set(
        audited_sets["external_priority313_non1801"]["pdb_ids"]
    )
    affected = set(
        audited_sets["affected_87_pb_pass_candidates"]["pdb_ids"]
    )
    targets = set(
        audited_sets["affected_87_external_targets"]["pdb_ids"]
    )
    assert external_union == existing | priority
    assert existing.isdisjoint(priority)
    assert external_union.isdisjoint(affected)
    assert targets <= external_union
    assert len(targets) == 21

    matrix = exposure["exposure_matrix_by_audited_set"]
    for set_name, expected_sources in (
        EXPECTED_OVERLAP_MATRIX.items()
    ):
        observed = {
            source: payload["count"]
            for source, payload in matrix[set_name][
                "source_overlaps"
            ].items()
        }
        assert observed == expected_sources
        for payload in matrix[set_name][
            "source_overlaps"
        ].values():
            assert payload["count"] == len(payload["pdb_ids"])
    assert matrix["external_non1801_union"]["exposure_detected"] is True
    assert matrix["external_non1801_union"][
        "zero_exposure_verified"
    ] is False
    assert matrix["affected_87_pb_pass_candidates"][
        "exposure_detected"
    ] is False
    assert matrix["affected_87_pb_pass_candidates"][
        "zero_exposure_verified"
    ] is True

    verdict = exposure["zero_exposure_claim_verdict"]
    assert exposure["prior_w3_prose_note_claim_supported"] is False
    assert exposure["prior_w3_note_refuted_for_full_external_pool"] is True
    assert verdict["zero_exposure_claim_verified"] is False
    assert verdict["exposure_detected"] is True
    assert verdict["fail_closed_gate_triggered"] is True
    assert verdict["verdict"] == (
        "ZERO_EXPOSURE_CLAIM_REFUTED_FOR_FULL_EXTERNAL_POOL"
        "_FAIL_CLOSED"
    )
    assert verdict[
        "requested_zero_counts_hold_for_affected_87_candidates"
    ] is True
    assert verdict[
        "requested_zero_counts_hold_for_full_external_pool"
    ] is False
    assert verdict["observed_overlap_counts_external_non1801_union"] == {
        "training": 8,
        "eval5_canonical": 16,
        "strict_prior_g4_21548": 68,
        "historical_docking_rmsd_outcome_metrics": 16,
        "locked_v1_sealed_runs": 0,
    }
    assert verdict[
        "observed_overlap_counts_affected_87_candidates"
    ] == {
        "training": 0,
        "eval5_canonical": 0,
        "strict_prior_g4_21548": 0,
        "historical_docking_rmsd_outcome_metrics": 0,
        "locked_v1_sealed_runs": 0,
    }
    assert verdict[
        "observed_overlap_counts_external_targets_21"
    ] == {
        "training": 0,
        "eval5_canonical": 0,
        "strict_prior_g4_21548": 7,
        "historical_docking_rmsd_outcome_metrics": 0,
        "locked_v1_sealed_runs": 0,
    }


def test_committed_nonzero_overlap_details(
    evidence: dict[str, Any],
) -> None:
    exposure = evidence["exposure_history_audit"]
    details = exposure["overlap_details"]
    assert set(
        details["training_overlaps_external_union"]["pdb_ids"]
    ) == EXPECTED_TRAIN_OVERLAPS
    assert details["training_overlaps_external_union"][
        "all_overlapping_cases_are_train_split"
    ] is True
    assert set(
        details["eval_overlaps_external_union"]["pdb_ids"]
    ) == EXPECTED_EVAL_OVERLAPS
    assert details["eval_overlaps_external_union"][
        "with_raw_metrics_count"
    ] == 16
    assert details["eval_overlaps_external_union"][
        "with_rmsd_raw_metrics_count"
    ] == 16
    assert set(
        details["eval_overlap_pdb_ids_with_rmsd_metrics"]
    ) == EXPECTED_EVAL_OVERLAPS
    strict = details["strict_prior_g4_overlaps_external_union"]
    assert len(strict["pdb_ids"]) == 68
    assert strict["in_G4_BindingDB_pool_count"] == 48
    assert strict["in_R3_5_train_count"] == 8
    assert strict["in_sealed_eval_cohorts_count"] == 16
    assert EXPECTED_TRAIN_OVERLAPS <= set(strict["pdb_ids"])
    assert EXPECTED_EVAL_OVERLAPS <= set(strict["pdb_ids"])
    assert set(
        details["external_targets_in_strict_prior_g4"]
    ) == EXPECTED_STRICT_TARGET_OVERLAPS
    assert details["external_targets_in_training"] == []
    assert details["external_targets_in_eval_canonical"] == []
    matched = details[
        "affected_87_candidates_matching_strict_prior_g4_targets"
    ]
    assert matched["count"] == 15
    assert "9BQC" in matched["pdb_ids"]
    assert "9KJG" in matched["pdb_ids"]
    assert "9TPD" in matched["pdb_ids"]

    recon = exposure[
        "external_target_mapping_reconstruction"
    ]
    assert recon["matches_w3_87_candidate_set_exactly"] is True
    assert recon["reconstructed_candidate_count"] == 87
    assert recon["reconstructed_target_count"] == 21
    assert recon["w3_sample_hits_verified"] == 15
    assert recon["w3_sample_hits_total"] == 15
    assert recon["pb_pass_pdb_count"] == 573
    assert len(
        recon["candidate_to_external_target_pdbs"]
    ) == 87
    assert recon["candidate_to_external_target_pdbs"]["13SF"] == [
        "13SK",
        "13SL",
        "13SO",
    ]

    sources = exposure["source_artifacts"]
    assert sources["training_manifest"]["unique_pdb_ids"] == 4269
    assert sources["eval_canonical"]["case_count"] == 900
    assert sources["eval_canonical"]["unique_pdb_ids"] == 815
    assert sources["strict_prior_g4_scope"][
        "strict_current_g4_scope_pdb_count"
    ] == 21548
    assert sources["strict_prior_g4_scope"][
        "strict_equals_protected_prior_g4_lower"
    ] is True
    assert sources["wave4_ablation_outcomes"]["row_count"] == 272
    assert sources["wave4_ablation_outcomes"]["unique_case_ids"] == 272
    assert sources["wave4_ablation_outcomes"][
        "cases_with_rmsd_metrics"
    ] == 272
    assert sources["sealed_r5_vault_locked_v1"]["exists"] is False
    assert sources["sealed_r5_vault_locked_v1"]["absent"] is True

    docking_aggregate = details[
        "historical_docking_role_aggregate_raw_overlap_by_set"
    ]
    assert set(
        docking_aggregate["external_non1801_union"]["pdb_ids"]
    ) == EXPECTED_TRAIN_OVERLAPS | {"45NZ"}
    assert docking_aggregate["external_non1801_union"]["count"] == 9
    assert docking_aggregate["affected_87_pb_pass_candidates"][
        "count"
    ] == 0
    assert docking_aggregate["affected_87_external_targets"][
        "count"
    ] == 0


def test_committed_section_5_1_reconciliation(
    evidence: dict[str, Any],
) -> None:
    section = evidence["protocol_v2_section_5_1_reconciliation"]
    union = section["protected_union_counts"]
    assert union["strict_current_g4_scope_pdb_ids"] == 21548
    assert union["G4_BindingDB_pool_pdb_ids"] == 17075
    overlap = section["external_non1801_overlap_with_protected_union"]
    assert overlap["external_union_count"] == 875
    assert overlap["overlap_count"] == 68
    assert len(overlap["overlap_pdb_ids"]) == 68
    assert overlap["overlap_by_prior_cohort_membership_counts"][
        "G4-BindingDB-pool"
    ] == 48
    assert overlap["overlap_by_prior_cohort_membership_counts"][
        "R3.5-train-4269"
    ] == 8
    targets = section["matched_external_target_reconciliation"]
    assert targets["external_target_count"] == 21
    assert targets["external_targets_in_strict_prior_g4_count"] == 7
    assert set(
        targets["external_targets_in_strict_prior_g4"]
    ) == EXPECTED_STRICT_TARGET_OVERLAPS
    assert targets[
        "affected_87_candidates_matching_strict_prior_g4_targets"
    ] == 15
    work = evidence["exposure_history_audit"][
        "what_was_done_on_external_pools"
    ]
    assert work["all_zero_run_verified"] is True
    assert all(
        record["all_three_run_counters_zero"]
        for record in work["records"]
    )
    assert len(work["records"]) == 5
    assert section["reconciliation_verdict"] == (
        "OWNER_POLICY_DECISION_REQUIRED_LOCK1_NOT_SEALABLE"
    )


def test_committed_evidence_provenance_hashes_are_real(
    evidence: dict[str, Any],
) -> None:
    provenance = evidence["input_provenance"]
    assert provenance["expected_hash_checks"]["all_match"] is True
    for check in provenance["expected_hash_checks"][
        "checks"
    ].values():
        assert check["matches"] is True
    for key, recorded_sha in provenance["hashes"].items():
        path = Path(provenance["hash_source_paths"].get(key, ""))
        if path.exists() and path.is_file():
            assert _sha256_file(path) == recorded_sha
    assert _sha256_file(PARENT_CONTRACT_JSON) == (
        provenance["hashes"]["parent_contract_json"]
    )
    assert _sha256_file(PARENT_SOURCE_PATH) == (
        provenance["hashes"]["parent_source_py"]
    )
    assert _sha256_file(AMENDMENT_CONTRACT_JSON) == (
        provenance["hashes"]["amendment_contract_json"]
    )
    assert provenance["w3_evidence"]["sha256"] == (
        _sha256_file(EVIDENCE_DIR / (
            "step11_stage2_2_w3_leakage_and_attribution.json"
        ))
    )
    assert provenance["w3_evidence"]["bytes"] == (
        EVIDENCE_DIR / (
            "step11_stage2_2_w3_leakage_and_attribution.json"
        )
    ).stat().st_size

    exposure = evidence["exposure_history_audit"]
    scan = exposure["source_artifacts"][
        "repo_evidence_json_scan"
    ]
    derived = {OUTPUT_JSON.name, "step11_stage2_2_eligibility_summary.json"}
    assert scan["excluded_derived_outputs"] == sorted(derived)
    expected_files = sorted(
        path
        for path in EVIDENCE_DIR.glob("*.json")
        if path.name not in derived
    )
    assert scan["n_json_files_scanned"] == len(expected_files)
    scanned_names = {
        Path(record["path"]).name for record in scan["files"]
    }
    assert scanned_names == {path.name for path in expected_files}
    for record in scan["files"]:
        path = ROOT / record["path"]
        assert path.exists()
        assert _sha256_file(path) == record["sha256"]
        assert path.stat().st_size == record["bytes"]
        assert record["role"] in {
            audit.ROLE_DOCKING,
            audit.ROLE_STAGE11_EVAL,
            audit.ROLE_STAGE11_STRUCT,
            audit.ROLE_OTHER,
        }
    repo_scan = exposure["source_artifacts"][
        "repo_wide_json_scan"
    ]
    assert repo_scan["n_outside_evidence_json_hits"] == 0
    assert repo_scan["outside_evidence_json_hits"] == []
    assert repo_scan["n_repo_json_files_scanned"] >= 400


# ---------------------------------------------------------------------------
# Synthetic fail-closed exposure detection tests
# ---------------------------------------------------------------------------


def test_synthetic_clean_sets_verify_zero_exposure() -> None:
    result = audit.audit_exposure_for_set(
        {"1AAA"},
        {
            "training_manifest_4269": {"2BBB"},
            "eval_canonical_900_cases": {"3CCC"},
            "strict_prior_g4_scope_21548": {"4DDD"},
            "historical_docking_rmsd_outcome_metrics": {"5EEE"},
            "locked_v1_sealed_runs": set(),
        },
    )
    assert result["exposure_detected"] is False
    assert result["zero_exposure_verified"] is True
    assert result["verdict"] == "ZERO_EXPOSURE_VERIFIED"
    assert result["fail_closed"] is True
    assert result["nonzero_overlap_sources"] == []


def test_synthetic_injected_training_pdb_fails_closed() -> None:
    result = audit.detect_exposure_claim_violations(
        {"1AAA", "10QF"},
        training_pdb_ids={"10QF", "2BBB"},
        eval_pdb_ids={"3CCC"},
        strict_prior_g4_pdb_ids={"4DDD"},
    )
    assert result["exposure_detected"] is True
    assert result["zero_exposure_verified"] is False
    assert result["fail_closed"] is True
    assert result["verdict"] == "EXPOSURE_DETECTED_FAIL_CLOSED"
    overlap = result["source_overlaps"]["training_manifest"]
    assert overlap["count"] == 1
    assert overlap["pdb_ids"] == ["10QF"]


def test_synthetic_injected_eval_pdb_fails_closed() -> None:
    result = audit.detect_exposure_claim_violations(
        {"1AAA", "45NZ"},
        training_pdb_ids={"2BBB"},
        eval_pdb_ids={"45NZ"},
        strict_prior_g4_pdb_ids={"4DDD"},
    )
    assert result["exposure_detected"] is True
    assert result["zero_exposure_verified"] is False
    assert result["verdict"] == "EXPOSURE_DETECTED_FAIL_CLOSED"
    overlap = result["source_overlaps"]["eval_canonical"]
    assert overlap["count"] == 1
    assert overlap["pdb_ids"] == ["45NZ"]


@pytest.mark.parametrize(
    "field,source_name,value",
    [
        (
            "strict_prior_g4_pdb_ids",
            "strict_prior_g4_scope",
            "9BQ7",
        ),
        (
            "docking_rmsd_outcome_pdb_ids",
            "historical_docking_rmsd_outcome_metrics",
            "8VNX",
        ),
    ],
)
def test_synthetic_injected_strict_or_docking_pdb_fails_closed(
    field: str, source_name: str, value: str
) -> None:
    kwargs: dict[str, Any] = {
        "training_pdb_ids": {"2BBB"},
        "eval_pdb_ids": {"3CCC"},
        "strict_prior_g4_pdb_ids": {"4DDD"},
    }
    kwargs[field] = {value}
    result = audit.detect_exposure_claim_violations(
        {"1AAA", value}, **kwargs
    )
    assert result["exposure_detected"] is True
    assert result["zero_exposure_verified"] is False
    overlap = result["source_overlaps"][source_name]
    assert overlap["count"] == 1
    assert overlap["pdb_ids"] == [value]


def test_synthetic_locked_v1_exists_fails_closed() -> None:
    result = audit.detect_exposure_claim_violations(
        {"1AAA"},
        training_pdb_ids={"2BBB"},
        eval_pdb_ids={"3CCC"},
        strict_prior_g4_pdb_ids={"4DDD"},
        locked_v1_exists=True,
    )
    assert result["exposure_detected"] is True
    assert result["zero_exposure_verified"] is False
    assert "sealed_r5_locked_v1_exists" in (
        result["nonzero_overlap_sources"]
    )
    assert result["verdict"] == "EXPOSURE_DETECTED_FAIL_CLOSED"


def test_synthetic_exposure_computed_not_hardcoded() -> None:
    base = audit.audit_exposure_for_set(
        {"1AAA", "2BBB"},
        {
            "training_manifest_4269": {"2BBB"},
            "eval_canonical_900_cases": set(),
        },
    )
    assert base["source_overlaps"]["training_manifest_4269"][
        "count"
    ] == 1
    more = audit.audit_exposure_for_set(
        {"1AAA", "2BBB", "3CCC"},
        {
            "training_manifest_4269": {"2BBB", "3CCC"},
            "eval_canonical_900_cases": set(),
        },
    )
    assert more["source_overlaps"]["training_manifest_4269"][
        "count"
    ] == 2
    assert more["source_overlaps"]["training_manifest_4269"][
        "pdb_ids"
    ] == ["2BBB", "3CCC"]


# ---------------------------------------------------------------------------
# Synthetic reconstruction logic tests
# ---------------------------------------------------------------------------


def test_synthetic_external_target_mapping_reconstruction(
    tmp_path: Path,
) -> None:
    query_seq = "MAAAACCCC"
    target_seq = "MDDDDEEEE"
    query_hash = hashlib.sha256(query_seq.encode()).hexdigest()
    target_hash = hashlib.sha256(target_seq.encode()).hexdigest()
    tsv = (
        f"cs_{query_hash}\tseq_{target_hash}\t0.950\t9\t9\t9\t"
        "1\t9\t1\t9\t1e-5\t30\n"
        f"cs_{query_hash}\tseq_{target_hash}\t0.200\t9\t9\t9\t"
        "1\t2\t1\t2\t1.0\t5\n"
    )
    result = audit.reconstruct_external_non1801_target_map(
        w2_detail={
            "entries": [
                {
                    "pdb_id": "1CND",
                    "pb_pass": True,
                    "contacts": {
                        "all_polymer_chains": [
                            {
                                "seq_sha256": query_hash,
                                "polymer_sequence": query_seq,
                            }
                        ],
                        "contacting_chains": [],
                    },
                }
            ]
        },
        manifest={
            "entries": [{"pdb_id": "1CND", "sequences": []}]
        },
        option_a_fasta={},
        protected_refs={
            "full_target_sources": {"ex:2TGT:0": "existing772"}
        },
        protected_full_fasta={"ex:2TGT:0": target_seq},
        global_span_tsv_path=_write_temp_tsv(tmp_path, tsv),
    )
    assert result["candidate_pdb_ids"] == ["1CND"]
    assert result["external_target_pdb_ids"] == ["2TGT"]
    assert result["candidate_to_external_target_pdbs"] == {
        "1CND": ["2TGT"]
    }
    assert result["tsv_rows"] == 2
    assert result["qualifying_span_b_rows_with_known_query_and_target"] == 1
    assert result["pb_pass_pdb_count"] == 1


def test_synthetic_reconstruction_rejects_malformed_tsv(
    tmp_path: Path,
) -> None:
    query_seq = "MAAAACCCC"
    target_seq = "MDDDDEEEE"
    query_hash = hashlib.sha256(query_seq.encode()).hexdigest()
    target_hash = hashlib.sha256(target_seq.encode()).hexdigest()
    with pytest.raises(ValueError):
        audit.reconstruct_external_non1801_target_map(
            w2_detail={
                "entries": [
                    {
                        "pdb_id": "1CND",
                        "pb_pass": True,
                        "contacts": {
                            "all_polymer_chains": [
                                {
                                    "seq_sha256": query_hash,
                                    "polymer_sequence": query_seq,
                                }
                            ],
                            "contacting_chains": [],
                        },
                    }
                ]
            },
            manifest={"entries": [{"pdb_id": "1CND", "sequences": []}]},
            option_a_fasta={},
            protected_refs={
                "full_target_sources": {"ex:2TGT:0": "existing772"}
            },
            protected_full_fasta={"ex:2TGT:0": target_seq},
            global_span_tsv_path=_write_temp_tsv(
                tmp_path,
                f"cs_{query_hash}\tseq_{target_hash}\t0.95\n"
            ),
        )


def _write_temp_tsv(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "span.tsv"
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Local-cache cross-checks (CI-safe skip when absent)
# ---------------------------------------------------------------------------


def test_local_caches_recompute_exposure_facts(tmp_path: Path) -> None:
    if not _local_caches_available():
        pytest.skip("local caches absent in CI; committed evidence validated")
    protected_refs = json.loads(
        audit.LOCAL_PROTECTED_REFS.read_text(encoding="utf-8")
    )
    manifest = json.loads(
        audit.LOCAL_1801_MANIFEST.read_text(encoding="utf-8")
    )
    manifest_pdbs = {
        audit.canonical_pdb_id(entry["pdb_id"])
        for entry in manifest["entries"]
    }
    ref = protected_refs["reference_pdb_ids_by_source"]
    existing = {
        audit.canonical_pdb_id(item) for item in ref["existing772_lower"]
    } - manifest_pdbs
    priority = {
        audit.canonical_pdb_id(item)
        for item in ref["priority313_lower"]
    } - manifest_pdbs
    assert len(existing) == 625
    assert len(priority) == 250
    assert len(existing | priority) == 875

    train = json.loads(
        audit.LOCAL_TRAIN_MANIFEST.read_text(encoding="utf-8")
    )
    train_pdbs = {
        audit.canonical_pdb_id(case["pdb_id"])
        for case in train["cases"]
    }
    eval_cases = json.loads(
        audit.LOCAL_EVAL_CANONICAL.read_text(encoding="utf-8")
    )
    eval_pdbs = {
        audit.canonical_pdb_id(
            case.get("pdb_id_normalized")
            or case.get("case_id_normalized")
        )
        for case in eval_cases["cases"]
    }
    scope = json.loads(
        audit.LOCAL_PART_B_SCOPE_SETS.read_text(encoding="utf-8")
    )
    strict = {
        audit.canonical_pdb_id(item)
        for item in scope["strict_current_g4_scope"]["pdb_ids"]
    }
    assert len(train_pdbs) == 4269
    assert len(eval_pdbs) == 815
    assert len(strict) == 21548
    union = existing | priority
    assert union & train_pdbs == EXPECTED_TRAIN_OVERLAPS
    assert union & eval_pdbs == EXPECTED_EVAL_OVERLAPS
    assert len(union & strict) == 68
    from tests.unit._vault_test_fixtures import (
        make_isolated_pre_sealing_vault,
        synthetic_readonly_post_sealing_vault,
    )

    isolated_vault = make_isolated_pre_sealing_vault(tmp_path)
    assert not (isolated_vault / "locked_v1").exists()
    with synthetic_readonly_post_sealing_vault(tmp_path) as (_post_vault, locked):
        assert locked.is_dir()

    w3 = json.loads(
        (EVIDENCE_DIR / (
            "step11_stage2_2_w3_leakage_and_attribution.json"
        )).read_text(encoding="utf-8")
    )
    affected = {
        audit.canonical_pdb_id(item)
        for item in w3["eligibility_funnel"][
            "combined_protected_self_overlap_diagnostic"
        ]["span_b_external_non1801_pdb_ids"]
    }
    assert len(affected) == 87
    assert affected & train_pdbs == set()
    assert affected & eval_pdbs == set()
    assert affected & strict == set()
    recon = audit.reconstruct_external_non1801_target_map(
        w2_detail=json.loads(
            audit.LOCAL_W2_DETAIL.read_text(encoding="utf-8")
        ),
        manifest=manifest,
        option_a_fasta=audit.read_fasta_sequences(
            audit.LOCAL_OPTION_A_FASTA
        ),
        protected_refs=protected_refs,
        protected_full_fasta=audit.read_fasta_sequences(
            audit.LOCAL_PROTECTED_FULL_FASTA
        ),
        global_span_tsv_path=audit.LOCAL_W3_MMSEQS_TSV,
    )
    assert set(recon["candidate_pdb_ids"]) == affected
    assert len(recon["external_target_pdb_ids"]) == 21
    assert set(recon["external_target_pdb_ids"]) & strict == (
        EXPECTED_STRICT_TARGET_OVERLAPS
    )


def test_local_rebuild_matches_committed_evidence(
    evidence: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    if not _local_caches_available():
        pytest.skip("local caches absent in CI; committed evidence validated")
    from tests.unit._vault_test_fixtures import make_isolated_pre_sealing_vault

    iso_vault = make_isolated_pre_sealing_vault(tmp_path)
    monkeypatch.setattr(audit, "LOCAL_LOCKED_V1", iso_vault / "locked_v1")
    fresh = audit.build_audit_evidence(
        generated_at_utc="2000-01-01T00:00:00Z"
    )
    assert fresh["protocol_v2_1_contract_binding"] == (
        evidence["protocol_v2_1_contract_binding"]
    )
    # Compare all historical fields and independently pin the expanded live scan.
    live = copy.deepcopy(fresh["exposure_history_audit"])
    prior = copy.deepcopy(evidence["exposure_history_audit"])
    scan = live["source_artifacts"].pop("repo_wide_json_scan")
    original = prior["source_artifacts"].pop("repo_wide_json_scan")
    assert live["source_artifacts"]["sealed_r5_vault_locked_v1"]["exists"] is False
    live["source_artifacts"]["sealed_r5_vault_locked_v1"]["path"] = (
        prior["source_artifacts"]["sealed_r5_vault_locked_v1"]["path"]
    )
    assert live == prior
    additions = {
        path.relative_to(ROOT).as_posix()
        for path in EVIDENCE_DIR.glob("step11_stage2_5*/**/*.json")
    }
    assert len(additions) == 84
    for required_addition in (
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_9/w2/"
        "evidence_eligibility_protocol.json",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_9/w2/"
        "external_evidence_audit.json",
        "benchmarks/docking_search_v2/evidence/step11_stage2_5_9/w2/"
        "sha256_manifest.json",
    ):
        assert required_addition in additions
    for key in ("n_repo_json_files_scanned", "n_repo_json_files_outside_evidence_scanned"):
        assert scan[key] == original[key] + len(additions)
    assert original["outside_evidence_json_hits"] == []
    hits = sorted(scan["outside_evidence_json_hits"], key=lambda row: row["path"])
    assert scan["n_outside_evidence_json_hits"] == len(hits) == 22
    for row in hits:
        assert row["path"] in additions
        assert row["sha256"] == audit.sha256_file(ROOT / row["path"])
    # Includes exact per-set PDB overlaps, paths and hashes, independent of walk order.
    assert hashlib.sha256(json.dumps(hits, sort_keys=True).encode()).hexdigest() == (
        "bd63c2907a9791522679de12f32ef471267c507b0b41d42ed3a71d915133d9f9"
    )
    assert fresh["protocol_v2_section_5_1_reconciliation"] == (
        evidence["protocol_v2_section_5_1_reconciliation"]
    )
    assert fresh["status"] == evidence["status"]
    assert fresh["claim_flags"] == evidence["claim_flags"]


def test_expected_local_source_hashes() -> None:
    if not _local_caches_available():
        pytest.skip("local caches absent in CI; committed hashes validated")
    path_by_hash_name = {
        "training_manifest": audit.LOCAL_TRAIN_MANIFEST,
        "eval_canonical": audit.LOCAL_EVAL_CANONICAL,
        "part_b_g4_scope_sets": audit.LOCAL_PART_B_SCOPE_SETS,
        "prior_cohorts": audit.LOCAL_PRIOR_COHORTS,
        "protected_refs": audit.LOCAL_PROTECTED_REFS,
        "protected_full_fasta": audit.LOCAL_PROTECTED_FULL_FASTA,
        "frozen_population_1801_manifest": audit.LOCAL_1801_MANIFEST,
        "w2_structural_pb_detail": audit.LOCAL_W2_DETAIL,
        "global_span_search_tsv": audit.LOCAL_W3_MMSEQS_TSV,
        "global_candidate_query_fasta": audit.LOCAL_W3_QUERY_FASTA,
        "global_candidate_target_fasta": audit.LOCAL_W3_TARGET_FASTA,
    }
    for name, path in path_by_hash_name.items():
        assert audit.sha256_file(path) == audit.EXPECTED_SHA256[name]
