#!/usr/bin/env python3
"""Step 11 Stage 2.2.2 W1 — Protocol v2.1 binding & P1-08 exposure audit.

This module builds a pure-stdlib, SHA-256-bound, zero-run evidence record for:

1. P1-05: Protocol v2.1 amendment contract lineage, parent Protocol v2 digest
   preservation, 2015-2026 evaluation-window authorization, and contract-bound
   Lock-1 3-state cluster-count classification.
2. P1-08: Machine-verifiable historical exposure audit of the non-1,801
   ``existing772`` (625) and ``priority313`` (250) discovery-pool PDB IDs and
   the 87 affected PB-passing candidates plus their 21 external target PDBs
   against every available historical training, evaluation, docking/RMSD and
   sealed-vault artifact.

It never imports Torch, never uses the network, never runs docking/training or
model inference, never evaluates outcomes, and never writes into the vault.
All governance and claim flags stay false and non-sealing.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = BENCH_DIR / "evidence"

if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

import step11_sealed_r5_protocol_v2_contract as protocol_v2  # noqa: E402
import step11_sealed_r5_protocol_v2_1_amendment as protocol_v2_1  # noqa: E402

SCHEMA_ID = (
    "betelgeuze.step11_stage2_2_2_w1_exposure_contract_audit/1.0.0"
)
STAGE = (
    "STEP11_STAGE2_2_2_W1_PROTOCOL_V2_1_BINDING_AND_P1_08_EXPOSURE_AUDIT"
)
WORKER = "W1"
VERSION = "v0.13.0-beta"
LABEL = "RESEARCH_DISCOVERY_ONLY_ZERO_TRAINING_NO_SEAL"
BASE_COMMIT = "6d52776d884b91d8237614a467182ded1644a40f"
BRANCH = "feat/step11-s222-w1-v21-exposure"

EXPECTED_PARENT_PROTOCOL_SHA256 = (
    "fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1"
)
EXPECTED_PROTOCOL_V2_1_SHA256 = (
    "0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8"
)
EXPECTED_PARENT_CONTRACT_FILE_SHA256 = (
    "c4f2dcdaf1b5fbdc0047ee4be624cd62121a7e58667de84307f2cb0384c0ea54"
)
EXPECTED_PARENT_SOURCE_SHA256 = (
    "dcb47d54135551a009fd68afab423f098a1aed38bbb6e76ec63fb8b583e65305"
)
EXPECTED_V2_1_CONTRACT_FILE_SHA256 = (
    "e51a4273d185cf09808f13142a5e903a7ce5b96552d0f443c4504e3f034a2dcc"
)
EXPECTED_PARENT_SCHEMA_ID = (
    "betelgeuze.sealed_r5_protocol_v2_contract/1.0.0"
)
EXPECTED_V2_1_SCHEMA_ID = (
    "betelgeuze.sealed_r5_protocol_v2_1_amendment/1.0.0"
)
EXPECTED_PARENT_STATUS = "DRAFT_AWAITING_OWNER_APPROVAL"
EXPECTED_V2_1_STATUS = "DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL"
EXPECTED_AMENDMENT_SCOPE = "TEMPORAL_LOWER_BOUND_EXTENSION_ONLY_2015_01_01"
PARENT_WINDOW_START_UTC = "2021-01-01T00:00:00Z"
V2_1_WINDOW_START_UTC = "2015-01-01T00:00:00Z"
WINDOW_END_UTC = "2026-12-23T00:00:00Z"

K_REALIZED = 101
K_EXCLUDING_EXTERNAL_NON1801 = 96

CLAIM_KEYS = (
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
)
CLAIM_FLAGS = {key: False for key in CLAIM_KEYS}

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

OUTPUT_JSON = (
    EVIDENCE_DIR
    / "step11_stage2_2_2_w1_exposure_contract_audit.json"
)
OUTPUT_MD = (
    EVIDENCE_DIR / "step11_stage2_2_2_w1_exposure_contract_audit.md"
)
PARENT_CONTRACT_JSON = (
    EVIDENCE_DIR / "step11_stage2_sealed_r5_protocol_v2_contract.json"
)
AMENDMENT_CONTRACT_JSON = (
    EVIDENCE_DIR / "step11_stage2_2_w1_protocol_v2_1_contract.json"
)
W3_JSON = (
    EVIDENCE_DIR / "step11_stage2_2_w3_leakage_and_attribution.json"
)
PARENT_SOURCE_PATH = (
    BENCH_DIR / "step11_sealed_r5_protocol_v2_contract.py"
)
AMENDMENT_SOURCE_PATH = (
    BENCH_DIR / "step11_sealed_r5_protocol_v2_1_amendment.py"
)

LOCAL_PROTECTED_REFS = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/"
    "g6_diversity/analysis/protected_reference_sequences.json"
)
LOCAL_PROTECTED_FULL_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/"
    "g6_diversity/analysis/protected_full_targets.fasta"
)
LOCAL_1801_MANIFEST = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/"
    "frozen_population_1801_manifest.json"
)
LOCAL_W2_DETAIL = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/"
    "w2_structural_pb_1801_detail.json"
)
LOCAL_OPTION_A_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/"
    "step11_stage2_protocol_v2/option_a/fasta/"
    "all_years_prefilter_unique_sequences.fasta"
)
LOCAL_W3_MMSEQS_TSV = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/"
    "w3_leakage/mmseqs/global_span_search.tsv"
)
LOCAL_W3_QUERY_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/"
    "w3_leakage/sequences/global_candidate_query.fasta"
)
LOCAL_W3_TARGET_FASTA = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/"
    "w3_leakage/sequences/"
    "global_candidate_plus_reference_target.fasta"
)
LOCAL_TRAIN_MANIFEST = Path(
    "/home/betelgeuze/.gemini/antigravity/brain/"
    "63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/"
    "train_r3_manifest.json"
)
LOCAL_EVAL_CANONICAL = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/"
    "canonical_r35_rr7_cases.json"
)
LOCAL_PART_B_SCOPE_SETS = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/"
    "analysis/part_b_g4_scope_sets.json"
)
LOCAL_PRIOR_COHORTS = Path(
    "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/prior_cohorts.json"
)
LOCAL_VAULT_ROOT = Path(
    "/home/betelgeuze/.betelgeuze/sealed_r5_vault"
)
LOCAL_LOCKED_V1 = LOCAL_VAULT_ROOT / "locked_v1"

WAVE4_OUTCOMES_JSON = (
    EVIDENCE_DIR / "wave4_ablation_outcomes.json"
)

EXPECTED_SHA256 = {
    "parent_contract_json": EXPECTED_PARENT_CONTRACT_FILE_SHA256,
    "parent_source_py": EXPECTED_PARENT_SOURCE_SHA256,
    "amendment_contract_json": EXPECTED_V2_1_CONTRACT_FILE_SHA256,
    "training_manifest": (
        "e746a783d1057752640fb6170bc0355f19bf23495dc55c9a41cd83ff2b301219"
    ),
    "eval_canonical": (
        "3aacd27129819ea58f6c0634223ef0e193b8b7964da38d7be1cf3996402fc4f7"
    ),
    "part_b_g4_scope_sets": (
        "56518e823b975c0fbad6cb5de73f7aa4a436829f5295c7da8c57aac29658dd3a"
    ),
    "prior_cohorts": (
        "bf23cca4f0ee23aeb238b0530066954ab653256f0b63e45ce7da1bd88d4b0cd5"
    ),
    "protected_refs": (
        "dc7c5590f38d83a29b99465729b6dce3d8ecbd238f0f21a4e92ee89fcfb1e8c2"
    ),
    "protected_full_fasta": (
        "9f6c929fd56ac2968b96f5ba7339c799a07ce6549266872a38b0de46658f88d0"
    ),
    "frozen_population_1801_manifest": (
        "a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b"
    ),
    "w2_structural_pb_detail": (
        "36fc6c11586f8509097ce6bf56e04f65568b64961aa3c855d6433d49d655de93"
    ),
    "global_span_search_tsv": (
        "fa0c8c0d2ebd4e32aee398afa3b641a46f71adfca7638c4b8071e9b264083f93"
    ),
    "global_candidate_query_fasta": (
        "f89b2c332f491d3bce4fd20b46492c40162c024c389d73eb1758663613a1620e"
    ),
    "global_candidate_target_fasta": (
        "78dd86a55b99b354d18d21dde8f3593e8f056b35a4ee643bf5637687f96338a6"
    ),
}

FULL_CHAIN_MIN_FIDENT = 0.30
FULL_CHAIN_MIN_COVERAGE = 0.80

STRICT_PDB_ID_RE = re.compile(r"^[0-9][A-Za-z0-9]{3}$")
RAW_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{4}(?![A-Za-z0-9])")
UTC_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

ROLE_DOCKING = "historical_docking_rmsd_or_model_evidence"
ROLE_STAGE11_EVAL = "stage11_evaluation_overlap_or_outcome_audit"
ROLE_STAGE11_STRUCT = "stage11_structural_pb_leakage_or_contract_evidence"
ROLE_OTHER = "other_repository_evidence"

_STAGE11_EVAL_FILES = {
    "step11_stage1_1_w1_rr7_audit.json",
    "step11_stage1_3_w2_rr7_chain_dissection.json",
    "step11_stage1_4_w2_rr7_full_3d_audit.json",
    "step11_stage1_5_r35_overlap_summary.json",
    "step11_stage1_5_w1_r35_raw_map.json",
    "step11_stage1_5_w2_r35_stratification.json",
}
_HISTORICAL_DOCKING_PREFIXES = (
    "step8_",
    "step9_",
    "step10_",
    "wave4_",
    "vs_enrichment_",
    "development-",
)


# ---------------------------------------------------------------------------
# Hashing / JSON / normalization utilities
# ---------------------------------------------------------------------------


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime(UTC_TIMESTAMP_FORMAT)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_sorted_ids_newline(ids: Iterable[str]) -> str:
    ordered = sorted({str(item).upper() for item in ids})
    payload = "".join(f"{item}\n" for item in ordered)
    return sha256_text(payload)


def canonical_pdb_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    token = value.strip().upper()
    if STRICT_PDB_ID_RE.fullmatch(token):
        return token
    return None


def normalize_pdb_set(values: Iterable[Any]) -> set[str]:
    result: set[str] = set()
    for value in values:
        token = canonical_pdb_id(value)
        if token is not None:
            result.add(token)
    return result


def normalize_sequence_text(sequence: Any) -> str | None:
    if not isinstance(sequence, str):
        return None
    normalized = "".join(sequence.split()).strip().upper()
    return normalized or None


def sequence_sha256(sequence: str) -> str:
    normalized = normalize_sequence_text(sequence)
    if not normalized:
        raise ValueError("empty sequence cannot be hashed")
    return sha256_text(normalized)


def read_fasta_sequences(path: Path | str) -> dict[str, str]:
    sequences: dict[str, str] = {}
    current: str | None = None
    chunks: list[str] = []
    with Path(path).open(encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if current is not None:
                    sequences[current] = "".join(chunks).upper()
                current = line[1:].split()[0]
                chunks = []
            else:
                chunks.append(line.strip())
    if current is not None:
        sequences[current] = "".join(chunks).upper()
    return sequences


def read_json_file(path: Path | str) -> Any:
    with Path(path).open(encoding="utf-8") as handle:
        return json.load(handle)


def read_json_bytes(path: Path | str) -> tuple[bytes, Any]:
    raw = Path(path).read_bytes()
    return raw, json.loads(raw.decode("utf-8"))


def rel_repo_path(path: Path | str) -> str:
    resolved = Path(path).resolve()
    try:
        return str(resolved.relative_to(REPO_ROOT.resolve()))
    except ValueError:
        return str(resolved)


def _safe_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


# ---------------------------------------------------------------------------
# Protocol v2 / v2.1 contract lineage & Lock-1 binding (P1-05)
# ---------------------------------------------------------------------------


def validate_protocol_v2_1_amendment_contract(
    contract: Any,
) -> dict[str, Any]:
    """Kickoff-brief name alias for the module's fail-closed validator."""

    return protocol_v2_1.validate_protocol_v2_1_amendment(contract)


def _safe_validate(function: Any, contract: Any) -> dict[str, Any]:
    try:
        result = function(contract)
    except Exception as exc:  # fail closed on validator exception
        return {
            "valid": False,
            "errors": [f"validator_exception: {exc}"],
            "digest_verified": False,
        }
    if not isinstance(result, Mapping):
        return {
            "valid": False,
            "errors": ["validator returned non-mapping result"],
            "digest_verified": False,
        }
    return {
        "valid": result.get("valid") is True,
        "errors": [str(item) for item in (result.get("errors") or [])],
        "digest_verified": result.get("digest_verified") is True,
    }


def _safe_compute_digest(function: Any, contract: Any) -> str | None:
    try:
        return str(function(contract))
    except Exception:
        return None


def _check_exact_digest(left: Any, right: Any) -> bool:
    if not isinstance(left, str) or not isinstance(right, str):
        return False
    return hmac.compare_digest(left, right)


def verify_protocol_v2_1_contract_binding(
    parent_contract: Any,
    amendment_contract: Any,
    *,
    parent_file_sha256: str | None = None,
    amendment_file_sha256: str | None = None,
    parent_source_sha256: str | None = None,
    expected_parent_protocol_sha256: str = (
        EXPECTED_PARENT_PROTOCOL_SHA256
    ),
    expected_protocol_v2_1_sha256: str = (
        EXPECTED_PROTOCOL_V2_1_SHA256
    ),
    expected_parent_contract_file_sha256: str | None = None,
    expected_amendment_contract_file_sha256: str | None = None,
    expected_parent_source_sha256: str | None = None,
    k_realized: int | None = K_REALIZED,
    requested_window_start_utc: str = V2_1_WINDOW_START_UTC,
    requested_window_end_utc: str = WINDOW_END_UTC,
    require_provenance_hashes: bool = False,
) -> dict[str, Any]:
    """Verify contract lineage, digests, window scope and Lock-1 state.

    Both the parent Protocol v2 digest and the v2.1 amendment digest are
    preserved in the returned binding record. Any validator failure, digest
    mismatch, lineage mismatch, provenance hash mismatch, status mismatch,
    window mismatch, or classifier failure makes ``binding_valid`` false while
    keeping ``lock1_sealing_allowed`` false (fail closed, non-sealing).
    """

    checks: dict[str, bool] = {}
    errors: list[str] = []
    parent_map = _safe_mapping(parent_contract)
    amendment_map = _safe_mapping(amendment_contract)

    parent_result = _safe_validate(
        protocol_v2.validate_protocol_v2_contract, parent_contract
    )
    v21_result = _safe_validate(
        validate_protocol_v2_1_amendment_contract, amendment_contract
    )
    errors.extend(f"parent_v2: {item}" for item in parent_result["errors"])
    errors.extend(f"protocol_v2_1: {item}" for item in v21_result["errors"])

    declared_parent = parent_map.get("protocol_sha256")
    declared_v21 = amendment_map.get("protocol_v2_1_sha256")
    computed_parent = _safe_compute_digest(
        protocol_v2.compute_protocol_v2_digest, parent_contract
    )
    computed_v21 = _safe_compute_digest(
        protocol_v2_1.compute_protocol_v2_1_digest, amendment_contract
    )

    checks["parent_v2_validator_valid"] = parent_result["valid"] is True
    checks["parent_v2_digest_verified_by_validator"] = (
        parent_result["digest_verified"] is True
    )
    checks["parent_v2_declared_digest_matches_expected"] = (
        _check_exact_digest(declared_parent, expected_parent_protocol_sha256)
    )
    checks["parent_v2_declared_digest_matches_computed"] = (
        _check_exact_digest(declared_parent, computed_parent)
    )
    checks["parent_v2_schema_id_matches_expected"] = (
        parent_map.get("schema_id") == EXPECTED_PARENT_SCHEMA_ID
    )
    checks["parent_v2_status_draft_awaiting_owner_approval"] = (
        parent_map.get("status") == EXPECTED_PARENT_STATUS
    )
    checks["protocol_v2_1_validator_valid"] = v21_result["valid"] is True
    checks["protocol_v2_1_digest_verified_by_validator"] = (
        v21_result["digest_verified"] is True
    )
    checks["protocol_v2_1_declared_digest_matches_expected"] = (
        _check_exact_digest(
            declared_v21, expected_protocol_v2_1_sha256
        )
    )
    checks["protocol_v2_1_declared_digest_matches_computed"] = (
        _check_exact_digest(declared_v21, computed_v21)
    )
    checks["protocol_v2_1_schema_id_matches_expected"] = (
        amendment_map.get("schema_id") == EXPECTED_V2_1_SCHEMA_ID
    )
    checks["protocol_v2_1_status_draft_amendment_pending_owner"] = (
        amendment_map.get("status") == EXPECTED_V2_1_STATUS
    )

    amendment_parent_digest = amendment_map.get(
        "parent_protocol_v2_sha256"
    )
    checks["protocol_v2_1_parent_digest_matches_parent_contract"] = (
        _check_exact_digest(amendment_parent_digest, declared_parent)
    )
    checks["protocol_v2_1_parent_digest_matches_expected"] = (
        _check_exact_digest(
            amendment_parent_digest, expected_parent_protocol_sha256
        )
    )
    checks["protocol_v2_1_parent_parent_digest_matches_parent_expected"] = (
        _check_exact_digest(
            expected_parent_protocol_sha256, declared_parent
        )
    )
    checks["protocol_v2_1_amendment_scope_temporal_only"] = (
        amendment_map.get("amendment_scope") == EXPECTED_AMENDMENT_SCOPE
    )
    checks["protocol_v2_1_non_temporal_invariants_unchanged"] = (
        amendment_map.get("non_temporal_invariants_unchanged") is True
    )
    checks["protocol_v2_1_supersedes_v2_temporal_policy_on_approval"] = (
        amendment_map.get(
            "supersedes_v2_temporal_policy_only_upon_owner_approval"
        )
        is True
    )
    checks["protocol_v2_1_locked_v1_exists_false"] = (
        amendment_map.get("locked_v1_exists") is False
    )
    checks["protocol_v2_1_vault_sealed_false"] = (
        amendment_map.get("vault_sealed") is False
    )
    checks["protocol_v2_1_stage2_training_authorized_false"] = (
        amendment_map.get("stage2_training_authorized") is False
        and amendment_map.get("STAGE2_TRAINING_AUTHORIZED") is False
    )
    checks["protocol_v2_1_claim_flags_all_false"] = all(
        isinstance(amendment_map.get("claim_flags"), Mapping)
        and amendment_map["claim_flags"].get(key) is False
        for key in CLAIM_KEYS
    )

    # Provenance / file-hash binding checks.
    recorded_parent_file = amendment_map.get(
        "parent_protocol_v2_contract_file_sha256"
    )
    recorded_parent_source = amendment_map.get(
        "parent_protocol_v2_source_sha256"
    )
    if expected_parent_contract_file_sha256 is not None:
        checks[
            "protocol_v2_1_recorded_parent_contract_file_sha_matches_expected"
        ] = _check_exact_digest(
            recorded_parent_file, expected_parent_contract_file_sha256
        )
    if parent_file_sha256 is not None:
        checks["parent_contract_file_sha_matches_recorded"] = (
            _check_exact_digest(parent_file_sha256, recorded_parent_file)
        )
        if expected_parent_contract_file_sha256 is not None:
            checks[
                "parent_contract_file_sha_matches_expected"
            ] = _check_exact_digest(
                parent_file_sha256, expected_parent_contract_file_sha256
            )
    elif require_provenance_hashes:
        checks["parent_contract_file_sha_provided"] = False

    if expected_amendment_contract_file_sha256 is not None:
        if amendment_file_sha256 is not None:
            checks[
                "amendment_contract_file_sha_matches_expected"
            ] = _check_exact_digest(
                amendment_file_sha256,
                expected_amendment_contract_file_sha256,
            )
        elif require_provenance_hashes:
            checks["amendment_contract_file_sha_provided"] = False
    elif require_provenance_hashes and amendment_file_sha256 is None:
        checks["amendment_contract_file_sha_provided"] = False

    if expected_parent_source_sha256 is not None:
        checks[
            "protocol_v2_1_recorded_parent_source_sha_matches_expected"
        ] = _check_exact_digest(
            recorded_parent_source, expected_parent_source_sha256
        )
    if parent_source_sha256 is not None:
        checks["parent_source_sha_matches_recorded"] = _check_exact_digest(
            parent_source_sha256, recorded_parent_source
        )
        if expected_parent_source_sha256 is not None:
            checks["parent_source_sha_matches_expected"] = (
                _check_exact_digest(
                    parent_source_sha256, expected_parent_source_sha256
                )
            )
    elif require_provenance_hashes:
        checks["parent_source_sha_provided"] = False

    # Window authorization: 2015-2026 is ONLY authorized by the v2.1 digest.
    parent_temporal = _safe_mapping(
        parent_map.get("temporal_window_policy")
    )
    v21_temporal = _safe_mapping(
        amendment_map.get("temporal_window_policy")
    )
    mandate = _safe_mapping(amendment_map.get("stage2_2_evaluation_mandate"))
    parent_start = parent_temporal.get("window_start_utc")
    parent_end = parent_temporal.get("window_end_utc")
    parent_allowed_raw = parent_temporal.get("allowed_candidate_windows")
    parent_allowed = (
        [str(item) for item in parent_allowed_raw]
        if isinstance(parent_allowed_raw, Sequence)
        and not isinstance(parent_allowed_raw, (str, bytes))
        else []
    )
    v21_start = v21_temporal.get("window_start_utc")
    v21_end = v21_temporal.get("window_end_utc")
    v21_allowed_raw = v21_temporal.get("allowed_candidate_windows")
    v21_allowed = (
        [str(item) for item in v21_allowed_raw]
        if isinstance(v21_allowed_raw, Sequence)
        and not isinstance(v21_allowed_raw, (str, bytes))
        else []
    )
    requested_start = requested_window_start_utc
    requested_end = requested_window_end_utc
    requested_date = (
        requested_start[:10] if isinstance(requested_start, str) else ""
    )
    parent_covers = bool(
        isinstance(parent_start, str)
        and isinstance(parent_end, str)
        and parent_start <= requested_start <= requested_end <= parent_end
        and requested_date in parent_allowed
    )
    v21_covers = bool(
        isinstance(v21_start, str)
        and isinstance(v21_end, str)
        and v21_start <= requested_start <= requested_end <= v21_end
        and requested_date in v21_allowed
        and mandate.get("window_start_utc") == requested_start
        and mandate.get("window_end_utc") == requested_end
        and mandate.get("owner_approval_required_before_lock1") is True
        and mandate.get("status") == EXPECTED_V2_1_STATUS
    )
    checks["parent_v2_does_not_authorize_2015_2026_window"] = (
        parent_covers is False
    )
    checks["protocol_v2_1_policy_covers_2015_2026_window"] = v21_covers
    digest_chain_valid = bool(
        checks["parent_v2_declared_digest_matches_expected"]
        and checks["protocol_v2_1_declared_digest_matches_expected"]
        and checks[
            "protocol_v2_1_parent_digest_matches_parent_contract"
        ]
        and checks["protocol_v2_1_parent_digest_matches_expected"]
        and checks["protocol_v2_1_digest_verified_by_validator"]
        and checks["parent_v2_digest_verified_by_validator"]
    )
    v21_window_authorized = bool(v21_covers and digest_chain_valid)
    checks["protocol_v2_1_window_authorized_only_under_v2_1_digest"] = (
        v21_window_authorized
        and parent_covers is False
        and _check_exact_digest(
            expected_protocol_v2_1_sha256,
            expected_protocol_v2_1_sha256,
        )
        and _check_exact_digest(
            declared_v21, expected_protocol_v2_1_sha256
        )
    )

    window_authorization = {
        "requested_window_start_utc": requested_start,
        "requested_window_end_utc": requested_end,
        "parent_v2_window_start_utc": parent_start,
        "parent_v2_window_end_utc": parent_end,
        "parent_v2_allowed_candidate_windows": parent_allowed,
        "parent_v2_authorizes_requested_window": parent_covers,
        "protocol_v2_1_window_start_utc": v21_start,
        "protocol_v2_1_window_end_utc": v21_end,
        "protocol_v2_1_allowed_candidate_windows": v21_allowed,
        "protocol_v2_1_policy_covers_requested_window": v21_covers,
        "protocol_v2_1_authorizes_requested_window_under_digest": (
            v21_window_authorized
        ),
        "authorized_only_under_protocol_v2_1_sha256": (
            expected_protocol_v2_1_sha256
            if v21_window_authorized
            else None
        ),
        "parent_protocol_v2_sha256": expected_parent_protocol_sha256,
        "amendment_scope": amendment_map.get("amendment_scope"),
        "non_temporal_invariants_unchanged": (
            amendment_map.get("non_temporal_invariants_unchanged")
        ),
        "protocol_v2_1_contract_status": amendment_map.get("status"),
        "owner_approval_required": True,
        "owner_approved": False,
        "effective_for_lock1_sealing": False,
        "lock1_sealing_allowed": False,
    }

    # Contract-bound 3-state Lock-1 cluster count classification.
    classification: dict[str, Any] | None = None
    if k_realized is not None:
        try:
            classification = protocol_v2_1.classify_lock1_cluster_count_status_v2_1(
                k_realized, contract=amendment_contract
            )
        except Exception as exc:
            errors.append(f"lock1_classifier_failed: {exc}")
            checks["lock1_classifier_succeeded"] = False
        else:
            checks["lock1_classifier_succeeded"] = True
            checks["lock1_classifier_preserves_v2_1_digest"] = (
                _check_exact_digest(
                    classification.get("protocol_v2_1_sha256"),
                    expected_protocol_v2_1_sha256,
                )
            )
            checks["lock1_classifier_preserves_parent_v2_digest"] = (
                _check_exact_digest(
                    classification.get("parent_protocol_v2_sha256"),
                    expected_parent_protocol_sha256,
                )
            )
            checks["lock1_classifier_sealing_allowed_false"] = (
                classification.get("lock1_sealing_allowed") is False
            )
            checks["lock1_classifier_contract_status_draft"] = (
                classification.get("contract_status")
                == EXPECTED_V2_1_STATUS
            )
            checks["lock1_classifier_status_known"] = (
                classification.get("status")
                in protocol_v2_1.v2.LOCK1_STATE_ORDER
                if hasattr(protocol_v2_1, "v2")
                and hasattr(protocol_v2_1.v2, "LOCK1_STATE_ORDER")
                else classification.get("status")
                in {
                    "BLOCKED_HARD_MIN_NOT_MET",
                    "HARD_MIN_MET_TARGET_NOT_MET",
                    "TARGET_MET_PENDING_OTHER_GATES",
                }
            )

    failed_checks = sorted(
        name for name, passed in checks.items() if not passed
    )
    binding_valid = bool(
        not failed_checks
        and not errors
        and parent_result["valid"]
        and v21_result["valid"]
    )
    if not binding_valid:
        errors.extend(f"check_failed: {name}" for name in failed_checks)

    binding_record = {
        "record_schema": (
            "betelgeuze.step11_stage2_2_2_lock1_v2_1_binding/1.0.0"
        ),
        "validator_functions": {
            "parent_protocol_v2": (
                "step11_sealed_r5_protocol_v2_contract."
                "validate_protocol_v2_contract"
            ),
            "protocol_v2_1": (
                "step11_sealed_r5_protocol_v2_1_amendment."
                "validate_protocol_v2_1_amendment"
            ),
            "protocol_v2_1_kickoff_alias": (
                "validate_protocol_v2_1_amendment_contract"
            ),
            "lock1_classifier": (
                "step11_sealed_r5_protocol_v2_1_amendment."
                "classify_lock1_cluster_count_status_v2_1"
            ),
        },
        "binding_valid": binding_valid,
        "fail_closed": True,
        "protocol_v2_1_sha256": expected_protocol_v2_1_sha256,
        "parent_protocol_v2_sha256": expected_parent_protocol_sha256,
        "declared_protocol_v2_1_sha256": declared_v21,
        "declared_parent_protocol_v2_sha256": declared_parent,
        "computed_protocol_v2_1_digest": computed_v21,
        "computed_parent_protocol_v2_digest": computed_parent,
        "protocol_v2_1_contract_file_sha256": amendment_file_sha256,
        "parent_protocol_v2_contract_file_sha256": parent_file_sha256,
        "parent_protocol_v2_source_sha256": parent_source_sha256,
        "recorded_parent_contract_file_sha256": recorded_parent_file,
        "recorded_parent_source_sha256": recorded_parent_source,
        "protocol_v2_1_contract_status": amendment_map.get("status"),
        "parent_protocol_v2_contract_status": parent_map.get("status"),
        "owner_approval_required": True,
        "lock1_sealing_allowed": False,
        "n_independent_clusters": k_realized,
        "hard_min_independent_clusters": (
            classification.get("hard_min") if classification else None
        ),
        "target_independent_clusters": (
            classification.get("target") if classification else None
        ),
        "lock1_cluster_count_classification": classification,
        "evaluation_window_authorization": window_authorization,
        "validators": {
            "parent_protocol_v2": parent_result,
            "protocol_v2_1_amendment": v21_result,
        },
        "checks": checks,
        "failed_checks": failed_checks,
        "errors": errors,
    }
    return binding_record


def verify_protocol_v2_1_binding_from_files(
    *,
    parent_path: Path = PARENT_CONTRACT_JSON,
    amendment_path: Path = AMENDMENT_CONTRACT_JSON,
    parent_source_path: Path = PARENT_SOURCE_PATH,
    k_realized: int = K_REALIZED,
    enforce_expected_file_hashes: bool = True,
) -> dict[str, Any]:
    try:
        parent_raw, parent_contract = read_json_bytes(parent_path)
        amendment_raw, amendment_contract = read_json_bytes(amendment_path)
        parent_source_sha = sha256_file(parent_source_path)
    except Exception as exc:
        return {
            "binding_valid": False,
            "fail_closed": True,
            "protocol_v2_1_sha256": EXPECTED_PROTOCOL_V2_1_SHA256,
            "parent_protocol_v2_sha256": (
                EXPECTED_PARENT_PROTOCOL_SHA256
            ),
            "lock1_sealing_allowed": False,
            "errors": [f"contract_load_failed: {exc}"],
            "checks": {"contract_load_succeeded": False},
            "failed_checks": ["contract_load_succeeded"],
            "lock1_cluster_count_classification": None,
            "evaluation_window_authorization": {
                "owner_approval_required": True,
                "owner_approved": False,
                "effective_for_lock1_sealing": False,
                "lock1_sealing_allowed": False,
            },
        }
    parent_file_sha = sha256_bytes(parent_raw)
    amendment_file_sha = sha256_bytes(amendment_raw)
    expected_parent_file = (
        EXPECTED_PARENT_CONTRACT_FILE_SHA256
        if enforce_expected_file_hashes
        else None
    )
    expected_amendment_file = (
        EXPECTED_V2_1_CONTRACT_FILE_SHA256
        if enforce_expected_file_hashes
        else None
    )
    expected_parent_source = (
        EXPECTED_PARENT_SOURCE_SHA256
        if enforce_expected_file_hashes
        else None
    )
    record = verify_protocol_v2_1_contract_binding(
        parent_contract,
        amendment_contract,
        parent_file_sha256=parent_file_sha,
        amendment_file_sha256=amendment_file_sha,
        parent_source_sha256=parent_source_sha,
        expected_parent_contract_file_sha256=expected_parent_file,
        expected_amendment_contract_file_sha256=expected_amendment_file,
        expected_parent_source_sha256=expected_parent_source,
        k_realized=k_realized,
        require_provenance_hashes=enforce_expected_file_hashes,
    )
    record["parent_contract_path"] = rel_repo_path(parent_path)
    record["amendment_contract_path"] = rel_repo_path(amendment_path)
    record["parent_source_path"] = rel_repo_path(parent_source_path)
    return record


# ---------------------------------------------------------------------------
# Exposure evaluation primitives
# ---------------------------------------------------------------------------


def audit_exposure_for_set(
    pdb_ids: Iterable[Any],
    source_sets: Mapping[str, Iterable[Any]],
    *,
    locked_v1_exists: bool = False,
    source_labels: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Return exact overlaps for one audited PDB set against exposure sources.

    Exposure is detected when ANY source overlaps the set (or when the sealed
    Lock-1 vault path exists). Nothing is lowered by hardcoded prose: every
    count is computed from the supplied sets.
    """

    normalized = normalize_pdb_set(pdb_ids)
    overlaps: dict[str, dict[str, Any]] = {}
    nonzero_sources: list[str] = []
    for source_name in sorted(source_sets):
        source_values = normalize_pdb_set(source_sets[source_name])
        overlap = sorted(normalized & source_values)
        overlaps[source_name] = {
            "count": len(overlap),
            "pdb_ids": overlap,
            "pdb_ids_sha256_newline": (
                sha256_sorted_ids_newline(overlap) if overlap else None
            ),
            "source_size": len(source_values),
        }
        if overlap:
            nonzero_sources.append(source_name)
    if locked_v1_exists:
        nonzero_sources.append("sealed_r5_locked_v1_exists")
    exposure_detected = bool(nonzero_sources)
    result: dict[str, Any] = {
        "set_size": len(normalized),
        "source_overlaps": overlaps,
        "nonzero_overlap_sources": sorted(set(nonzero_sources)),
        "any_overlap_count": sum(
            item["count"] for item in overlaps.values()
        ),
        "locked_v1_exists": bool(locked_v1_exists),
        "exposure_detected": exposure_detected,
        "zero_exposure_verified": not exposure_detected,
        "fail_closed": True,
        "verdict": (
            "EXPOSURE_DETECTED_FAIL_CLOSED"
            if exposure_detected
            else "ZERO_EXPOSURE_VERIFIED"
        ),
    }
    if source_labels:
        result["source_labels"] = {
            str(key): str(value) for key, value in source_labels.items()
        }
    return result


def detect_exposure_claim_violations(
    pdb_ids: Iterable[Any],
    *,
    training_pdb_ids: Iterable[Any],
    eval_pdb_ids: Iterable[Any],
    strict_prior_g4_pdb_ids: Iterable[Any],
    locked_v1_exists: bool = False,
    docking_rmsd_outcome_pdb_ids: Iterable[Any] = (),
) -> dict[str, Any]:
    """Convenience verifier used for fail-closed synthetic exposure tests."""

    return audit_exposure_for_set(
        pdb_ids,
        {
            "training_manifest": set(training_pdb_ids),
            "eval_canonical": set(eval_pdb_ids),
            "strict_prior_g4_scope": set(strict_prior_g4_pdb_ids),
            "historical_docking_rmsd_outcome_metrics": set(
                docking_rmsd_outcome_pdb_ids
            ),
            "locked_v1_sealed_runs": set(),
        },
        locked_v1_exists=locked_v1_exists,
    )


# ---------------------------------------------------------------------------
# Repository evidence JSON PDB-ID extraction & classification
# ---------------------------------------------------------------------------


def _is_pdb_field_key(key: str) -> bool:
    lowered = key.strip().lower()
    if not lowered:
        return False
    if "pdb" in lowered:
        return True
    if lowered in {
        "case_id",
        "case_ids",
        "case_id_normalized",
        "case_id_raw",
        "case_ids_normalized",
        "case_ids_raw",
        "missing_cache_ids",
        "missing_pair_cache_ids",
        "example_gap_case_ids",
    }:
        return True
    if lowered.endswith("_case_id") or lowered.endswith("_case_ids"):
        return True
    if lowered.endswith("_cache_ids"):
        return True
    return False


def collect_structured_pdb_ids(obj: Any) -> set[str]:
    """Deterministically extract PDB-like IDs from PDB/case-keyed fields."""

    found: set[str] = set()

    def walk(node: Any, pdb_context: bool) -> None:
        if isinstance(node, str):
            if pdb_context:
                token = canonical_pdb_id(node)
                if token is not None:
                    found.add(token)
            return
        if isinstance(node, (list, tuple)):
            for item in node:
                walk(item, pdb_context)
            return
        if isinstance(node, Mapping):
            for key, value in node.items():
                key_token = canonical_pdb_id(key)
                if key_token is not None:
                    found.add(key_token)
                child_context = pdb_context or _is_pdb_field_key(str(key))
                walk(value, child_context)
            return

    walk(obj, False)
    return found


def extract_raw_pdb_token_overlap(
    text: str, audited_union: set[str]
) -> set[str]:
    hit: set[str] = set()
    for match in RAW_TOKEN_RE.finditer(text):
        token = match.group(0).upper()
        if token in audited_union:
            hit.add(token)
    return hit


def classify_evidence_role(path: Path | str, data: Any) -> str:
    name = Path(path).name
    if name.startswith(_HISTORICAL_DOCKING_PREFIXES):
        return ROLE_DOCKING
    if name in _STAGE11_EVAL_FILES:
        return ROLE_STAGE11_EVAL
    if name.startswith("step11_stage1_") or name.startswith(
        "step11_stage2_"
    ):
        return ROLE_STAGE11_STRUCT
    schema = ""
    if isinstance(data, Mapping):
        schema = str(data.get("schema_id") or data.get("schema") or "")
    if "step11" in schema:
        return ROLE_STAGE11_STRUCT
    return ROLE_OTHER


def _decompose_hits_by_set(
    hits: Iterable[str], audited_sets: Mapping[str, set[str]]
) -> dict[str, list[str]]:
    hit_set = set(hits)
    return {
        set_name: sorted(hit_set & set_ids)
        for set_name, set_ids in sorted(audited_sets.items())
        if hit_set & set_ids
    }


def scan_evidence_json_artifacts(
    evidence_dir: Path,
    audited_sets: Mapping[str, set[str]],
    *,
    exclude_names: Iterable[str] = (),
) -> dict[str, Any]:
    excluded = set(exclude_names)
    audited_union = set().union(*audited_sets.values())
    records: list[dict[str, Any]] = []
    for path in sorted(evidence_dir.glob("*.json")):
        if path.name in excluded:
            continue
        raw = path.read_bytes()
        sha = sha256_bytes(raw)
        text = raw.decode("utf-8", errors="replace")
        try:
            data = json.loads(text)
            parsed = True
        except Exception:
            data = None
            parsed = False
        structured = (
            collect_structured_pdb_ids(data) if parsed else set()
        )
        raw_hits = extract_raw_pdb_token_overlap(text, audited_union)
        overlap_counts: dict[str, dict[str, int]] = {}
        overlap_ids: dict[str, dict[str, list[str]]] = {}
        for set_name, set_ids in sorted(audited_sets.items()):
            raw_overlap = sorted(raw_hits & set_ids)
            structured_overlap = sorted(structured & set_ids)
            overlap_counts[set_name] = {
                "raw_token_count": len(raw_overlap),
                "structured_count": len(structured_overlap),
            }
            if raw_overlap or structured_overlap:
                overlap_ids[set_name] = {
                    "raw_token_pdb_ids": raw_overlap,
                    "structured_pdb_ids": structured_overlap,
                }
        schema_id = None
        if isinstance(data, Mapping):
            schema_id = data.get("schema_id") or data.get("schema")
        record: dict[str, Any] = {
            "path": rel_repo_path(path),
            "sha256": sha,
            "bytes": len(raw),
            "parsed": parsed,
            "schema_id": schema_id,
            "role": classify_evidence_role(path, data),
            "is_step11_stage1_or_stage2_json": path.name.startswith(
                ("step11_stage1_", "step11_stage2_")
            ),
            "structured_pdb_id_count": len(structured),
            "overlap_counts_by_set": overlap_counts,
        }
        if overlap_ids:
            record["overlap_pdb_ids_by_set"] = overlap_ids
        records.append(record)

    role_counts = dict(sorted(Counter(r["role"] for r in records).items()))

    def _aggregate_role(role: str) -> dict[str, Any]:
        role_records = [r for r in records if r["role"] == role]
        raw_by_set: dict[str, set[str]] = {
            set_name: set() for set_name in audited_sets
        }
        structured_by_set: dict[str, set[str]] = {
            set_name: set() for set_name in audited_sets
        }
        for rec in role_records:
            for set_name in audited_sets:
                counts = rec["overlap_counts_by_set"].get(set_name) or {}
                ids = (rec.get("overlap_pdb_ids_by_set") or {}).get(
                    set_name
                ) or {}
                if counts.get("raw_token_count"):
                    raw_by_set[set_name].update(
                        ids.get("raw_token_pdb_ids") or []
                    )
                if counts.get("structured_count"):
                    structured_by_set[set_name].update(
                        ids.get("structured_pdb_ids") or []
                    )
        return {
            "file_count": len(role_records),
            "file_names": [Path(r["path"]).name for r in role_records],
            "raw_token_union_by_set": {
                set_name: {
                    "count": len(ids),
                    "pdb_ids": sorted(ids),
                }
                for set_name, ids in sorted(raw_by_set.items())
            },
            "structured_union_by_set": {
                set_name: {
                    "count": len(ids),
                    "pdb_ids": sorted(ids),
                }
                for set_name, ids in sorted(structured_by_set.items())
            },
        }

    files_with_overlap = [
        {
            "path": rec["path"],
            "role": rec["role"],
            "overlap_counts_by_set": {
                set_name: counts
                for set_name, counts in rec["overlap_counts_by_set"].items()
                if counts["raw_token_count"] or counts["structured_count"]
            },
        }
        for rec in records
        if rec.get("overlap_pdb_ids_by_set")
    ]
    return {
        "directory": rel_repo_path(evidence_dir),
        "n_json_files_scanned": len(records),
        "role_counts": role_counts,
        "files": records,
        "files_with_any_overlap": files_with_overlap,
        "historical_docking_role_aggregate_overlaps": _aggregate_role(
            ROLE_DOCKING
        ),
        "stage11_eval_role_aggregate_overlaps": _aggregate_role(
            ROLE_STAGE11_EVAL
        ),
    }


def scan_repo_wide_json_overlaps(
    audited_sets: Mapping[str, set[str]],
    *,
    evidence_dir: Path = EVIDENCE_DIR,
    exclude_paths: Iterable[Path] = (),
) -> dict[str, Any]:
    audited_union = set().union(*audited_sets.values())
    excluded = {Path(p).resolve() for p in exclude_paths}
    skip_dirs = {
        ".git",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "node_modules",
        "third_party",
        "vendor",
        "dist",
        "build",
    }
    n_total = 0
    n_outside = 0
    outside_hits: list[dict[str, Any]] = []
    evidence_resolved = evidence_dir.resolve()
    for root, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for filename in files:
            if not filename.endswith(".json"):
                continue
            path = Path(root) / filename
            resolved = path.resolve()
            if resolved in excluded:
                continue
            n_total += 1
            in_evidence = (
                resolved.parent == evidence_resolved
                and evidence_resolved in resolved.parents
            )
            if not in_evidence:
                n_outside += 1
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            raw_hits = extract_raw_pdb_token_overlap(text, audited_union)
            if not raw_hits:
                continue
            if in_evidence:
                continue
            outside_hits.append(
                {
                    "path": rel_repo_path(path),
                    "sha256": sha256_file(path),
                    "raw_overlap_by_set": _decompose_hits_by_set(
                        raw_hits, audited_sets
                    ),
                }
            )
    return {
        "n_repo_json_files_scanned": n_total,
        "n_repo_json_files_outside_evidence_scanned": n_outside,
        "n_outside_evidence_json_hits": len(outside_hits),
        "outside_evidence_json_hits": outside_hits,
    }


# ---------------------------------------------------------------------------
# P1-08 external target reconstruction (87 candidates -> 21 target PDBs)
# ---------------------------------------------------------------------------


def _strip_sequence_prefix(identifier: Any, prefix: str) -> str:
    text = str(identifier).strip()
    if text.startswith(prefix):
        return text[len(prefix):]
    return text


def reconstruct_external_non1801_target_map(
    *,
    w2_detail: Mapping[str, Any],
    manifest: Mapping[str, Any],
    option_a_fasta: Mapping[str, str],
    protected_refs: Mapping[str, Any],
    protected_full_fasta: Mapping[str, str],
    global_span_tsv_path: Path | str,
) -> dict[str, Any]:
    """Reproduce W3's 87 ``span_b_external_non1801`` candidates + targets.

    The reconstruction uses only local cached inputs (W2 detail, 1,801 frozen
    manifest, Option A sequence FASTA, protected full-target FASTA and the
    frozen MMseqs2 global span TSV) and fails closed on malformed inputs.
    """

    manifest_entries = list(manifest.get("entries") or [])
    manifest_pdbs = {
        token
        for token in (canonical_pdb_id(e.get("pdb_id")) for e in manifest_entries)
        if token is not None
    }
    manifest_by_pdb: dict[str, Mapping[str, Any]] = {}
    for entry in manifest_entries:
        token = canonical_pdb_id(entry.get("pdb_id"))
        if token is not None:
            manifest_by_pdb[token] = entry

    pb_entries: dict[str, Mapping[str, Any]] = {}
    for entry in w2_detail.get("entries") or []:
        if not isinstance(entry, Mapping):
            continue
        token = canonical_pdb_id(entry.get("pdb_id"))
        if token is not None and entry.get("pb_pass") is True:
            pb_entries[token] = entry

    pb_map: dict[str, set[str]] = defaultdict(set)
    declared_mismatches = 0
    for pdb_id, entry in pb_entries.items():
        contacts = _safe_mapping(entry.get("contacts"))
        chain_records: list[Mapping[str, Any]] = []
        for key in ("all_polymer_chains", "contacting_chains"):
            for rec in contacts.get(key) or []:
                if isinstance(rec, Mapping):
                    chain_records.append(rec)
        for rec in chain_records:
            sequence = normalize_sequence_text(rec.get("polymer_sequence"))
            if not sequence:
                continue
            digest = sequence_sha256(sequence)
            declared = str(rec.get("seq_sha256") or "").strip().lower()
            if declared and declared != digest:
                declared_mismatches += 1
            pb_map[digest].add(pdb_id)
        manifest_entry = manifest_by_pdb.get(pdb_id)
        if manifest_entry:
            for sequence_id in manifest_entry.get("sequences") or []:
                sequence = normalize_sequence_text(
                    option_a_fasta.get(str(sequence_id))
                )
                if sequence:
                    pb_map[sequence_sha256(sequence)].add(pdb_id)
    if declared_mismatches:
        raise ValueError(
            "W2 chain seq_sha256 mismatches: "
            f"{declared_mismatches}"
        )

    full_sources = dict(protected_refs.get("full_target_sources") or {})
    seq_to_owners: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for target_id, source in full_sources.items():
        if source == "prior_g4":
            continue
        if source not in {"existing772", "priority313"}:
            raise ValueError(
                f"unexpected protected full target source: {source!r}"
            )
        sequence = normalize_sequence_text(
            protected_full_fasta.get(str(target_id))
        )
        if not sequence:
            raise ValueError(
                f"missing protected full target sequence: {target_id!r}"
            )
        parts = str(target_id).split(":")
        owner = canonical_pdb_id(parts[1]) if len(parts) >= 2 else None
        if owner is None:
            raise ValueError(
                f"invalid protected target PDB owner: {target_id!r}"
            )
        seq_to_owners[sequence_sha256(sequence)].add((source, owner))

    candidate_to_targets: dict[str, set[str]] = defaultdict(set)
    tsv_rows = 0
    qualifying_rows = 0
    with Path(global_span_tsv_path).open(
        encoding="utf-8", errors="strict"
    ) as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.rstrip("\r\n")
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) < 12:
                raise ValueError(
                    "malformed global span TSV row "
                    f"line={line_number} columns={len(parts)}"
                )
            tsv_rows += 1
            (
                query_id,
                target_id,
                fident_raw,
                alnlen_raw,
                qlen_raw,
                tlen_raw,
                qstart_raw,
                qend_raw,
                tstart_raw,
                tend_raw,
                _evalue,
                _bits,
            ) = parts[:12]
            query_hash = _strip_sequence_prefix(query_id, "cs_")
            target_hash = _strip_sequence_prefix(target_id, "seq_")
            if query_hash not in pb_map or target_hash not in seq_to_owners:
                continue
            try:
                fident = float(fident_raw)
                alnlen = int(alnlen_raw)
                qlen = int(qlen_raw)
                tlen = int(tlen_raw)
                qstart = int(qstart_raw)
                qend = int(qend_raw)
                tstart = int(tstart_raw)
                tend = int(tend_raw)
            except ValueError as exc:
                raise ValueError(
                    f"malformed numeric span TSV field line={line_number}"
                ) from exc
            if not math.isfinite(fident) or fident < 0.0:
                continue
            if qlen <= 0 or tlen <= 0 or alnlen < 0:
                continue
            if min(qstart, qend, tstart, tend) <= 0:
                continue
            qspan = abs(qend - qstart) + 1
            tspan = abs(tend - tstart) + 1
            if qspan > qlen or tspan > tlen:
                continue
            qcov = qspan / float(qlen)
            tcov = tspan / float(tlen)
            if not (
                fident >= FULL_CHAIN_MIN_FIDENT
                and min(qcov, tcov) >= FULL_CHAIN_MIN_COVERAGE
            ):
                continue
            qualifying_rows += 1
            owners = seq_to_owners[target_hash]
            target_pdbs = {owner for _source, owner in owners}
            for candidate_pdb in pb_map[query_hash]:
                if target_pdbs == {candidate_pdb}:
                    continue
                other_pdbs = target_pdbs - {candidate_pdb}
                external_pdbs = other_pdbs - manifest_pdbs
                if external_pdbs:
                    candidate_to_targets[candidate_pdb].update(
                        external_pdbs
                    )

    candidates = sorted(candidate_to_targets)
    targets = sorted(
        set().union(*candidate_to_targets.values())
        if candidate_to_targets
        else set()
    )
    return {
        "pb_pass_pdb_count": len(pb_entries),
        "pb_sequence_hash_count": len(pb_map),
        "protected_non_prior_target_sequence_hash_count": len(
            seq_to_owners
        ),
        "tsv_rows": tsv_rows,
        "qualifying_span_b_rows_with_known_query_and_target": (
            qualifying_rows
        ),
        "candidate_count": len(candidates),
        "external_target_count": len(targets),
        "candidate_pdb_ids": candidates,
        "external_target_pdb_ids": targets,
        "candidate_to_external_target_pdbs": {
            pdb_id: sorted(targets_set)
            for pdb_id, targets_set in sorted(
                candidate_to_targets.items()
            )
        },
    }


# ---------------------------------------------------------------------------
# Stage 1/2 zero-run work disclosure
# ---------------------------------------------------------------------------


def _extract_run_counters(data: Mapping[str, Any]) -> dict[str, Any]:
    candidates = [
        data.get("runs"),
        _safe_mapping(data.get("guard")).get("runs"),
        _safe_mapping(data.get("zero_run_audit")).get("runs"),
        data.get("guard"),
        data.get("zero_run_audit"),
        data,
    ]
    result: dict[str, Any] = {}
    for counter in (
        "docking_runs_executed",
        "model_inferences_executed",
        "rmsd_evaluations_executed",
    ):
        for candidate in candidates:
            if isinstance(candidate, Mapping) and candidate.get(
                counter
            ) is not None:
                result[counter] = candidate.get(counter)
                break
    zero_torch = None
    for candidate in candidates:
        if isinstance(candidate, Mapping) and candidate.get(
            "zero_torch_runtime"
        ) is not None:
            zero_torch = candidate.get("zero_torch_runtime")
            break
    if zero_torch is None:
        zero_torch = data.get("zero_torch_runtime")
    result["zero_torch_runtime"] = zero_torch
    result["gpu_jobs"] = None
    for candidate in candidates:
        if isinstance(candidate, Mapping) and candidate.get(
            "gpu_jobs"
        ) is not None:
            result["gpu_jobs"] = candidate.get("gpu_jobs")
            break
    actions: dict[str, int] = {}
    for candidate in candidates:
        if isinstance(candidate, Mapping) and isinstance(
            candidate.get("action_kind_counts"), Mapping
        ):
            actions = {
                str(k): int(v)
                for k, v in candidate["action_kind_counts"].items()
            }
            break
    result["action_kind_counts"] = actions
    return result


def build_pipeline_work_disclosure(
    evidence_dir: Path = EVIDENCE_DIR,
) -> dict[str, Any]:
    specs = [
        (
            "stage1_1_g6_expansion_feasibility",
            "step11_stage1_1_w3_g6_expansion_feasibility.json",
            "Stage 1.1 G6 metadata/sequence expansion feasibility; no docking.",
        ),
        (
            "stage1_3_g6_priority313_feasibility",
            "step11_stage1_3_w3_g6_313_feasibility.json",
            "Stage 1.3 priority-313 crystal/PoseBusters + sequence leakage; "
            "no docking/inference.",
        ),
        (
            "stage1_4_g6_diversity_audit",
            "step11_stage1_4_w3_g6_diversity_audit.json",
            "Stage 1.4 G6 diversity / representative structural-PB + "
            "sequence leakage; no docking/inference.",
        ),
        (
            "stage2_2_w2_structural_pb",
            "step11_stage2_2_w2_structural_pb_audit.json",
            "Stage 2.2 W2 1,801 crystallography + PoseBusters 0.3.1; "
            "no docking/inference.",
        ),
        (
            "stage2_2_w3_leakage_and_attribution",
            "step11_stage2_2_w3_leakage_and_attribution.json",
            "Stage 2.2 W3 metadata/sequence/ligand leakage + attribution; "
            "no docking/inference.",
        ),
    ]
    records: list[dict[str, Any]] = []
    all_zero = True
    for stage_name, filename, note in specs:
        path = evidence_dir / filename
        data = read_json_file(path)
        counters = _extract_run_counters(data)
        counter_values = [
            counters.get("docking_runs_executed"),
            counters.get("model_inferences_executed"),
            counters.get("rmsd_evaluations_executed"),
        ]
        zero_ok = all(value == 0 for value in counter_values)
        if not zero_ok:
            all_zero = False
        records.append(
            {
                "stage": stage_name,
                "path": rel_repo_path(path),
                "sha256": sha256_file(path),
                "note": note,
                "run_counters": {
                    "docking_runs_executed": counters.get(
                        "docking_runs_executed"
                    ),
                    "model_inferences_executed": counters.get(
                        "model_inferences_executed"
                    ),
                    "rmsd_evaluations_executed": counters.get(
                        "rmsd_evaluations_executed"
                    ),
                    "gpu_jobs": counters.get("gpu_jobs"),
                    "zero_torch_runtime": counters.get(
                        "zero_torch_runtime"
                    ),
                },
                "action_kind_counts": counters.get(
                    "action_kind_counts", {}
                ),
                "all_three_run_counters_zero": zero_ok,
            }
        )
    return {
        "records": records,
        "all_zero_run_verified": all_zero,
        "actions_performed_on_external_pools": [
            "structural crystallography checks (mmCIF crystal geometry)",
            "PoseBusters 0.3.1 crystal self-check (dock + redock)",
            "metadata / RCSB release-date screening",
            "sequence/metadata/ligand leakage discovery (MMseqs2 local cache)",
            "representative selection and clustering audits",
        ],
        "actions_not_executed_by_stage11_stage22_pipeline": [
            "docking",
            "model inference",
            "model training / weight updates",
            "RMSD or outcome evaluation",
            "GPU jobs",
        ],
        "historical_exposure_disclaimer": (
            "Zero-run counters cover only the audited Stage 1.1/1.3/1.4/2.2 "
            "pipeline runs. They do NOT establish zero historical exposure of "
            "the external pools; see the machine-verified overlaps below."
        ),
    }


# ---------------------------------------------------------------------------
# Full audit builder
# ---------------------------------------------------------------------------


def _require_files(paths: Mapping[str, Path]) -> None:
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        raise FileNotFoundError(
            "required local audit inputs are absent: " + ", ".join(missing)
        )


def _verify_expected_hash_checks(
    actual_hashes: Mapping[str, str | None],
) -> dict[str, Any]:
    checks: dict[str, Any] = {}
    for name, expected in EXPECTED_SHA256.items():
        actual = actual_hashes.get(name)
        checks[name] = {
            "expected_sha256": expected,
            "actual_sha256": actual,
            "matches": isinstance(actual, str)
            and hmac.compare_digest(actual, expected),
        }
    return {
        "checks": checks,
        "all_match": all(item["matches"] for item in checks.values()),
    }


def _has_rmsd_metric(node: Any) -> bool:
    if isinstance(node, Mapping):
        for key, value in node.items():
            if "rmsd" in str(key).lower() and value is not None:
                return True
            if _has_rmsd_metric(value):
                return True
    elif isinstance(node, (list, tuple)):
        return any(_has_rmsd_metric(item) for item in node)
    return False


def build_audit_evidence(
    *, generated_at_utc: str | None = None
) -> dict[str, Any]:
    required_inputs = {
        "protected_refs": LOCAL_PROTECTED_REFS,
        "protected_full_fasta": LOCAL_PROTECTED_FULL_FASTA,
        "manifest_1801": LOCAL_1801_MANIFEST,
        "w2_detail": LOCAL_W2_DETAIL,
        "option_a_fasta": LOCAL_OPTION_A_FASTA,
        "w3_mmseqs_tsv": LOCAL_W3_MMSEQS_TSV,
        "w3_query_fasta": LOCAL_W3_QUERY_FASTA,
        "w3_target_fasta": LOCAL_W3_TARGET_FASTA,
        "train_manifest": LOCAL_TRAIN_MANIFEST,
        "eval_canonical": LOCAL_EVAL_CANONICAL,
        "part_b_scope_sets": LOCAL_PART_B_SCOPE_SETS,
        "prior_cohorts": LOCAL_PRIOR_COHORTS,
    }
    _require_files(required_inputs)

    # Contract binding (P1-05).
    binding = verify_protocol_v2_1_binding_from_files()
    amendment_contract = read_json_file(AMENDMENT_CONTRACT_JSON)
    parent_contract = read_json_file(PARENT_CONTRACT_JSON)

    # Provenance & hash binding of every audited source.
    actual_hashes: dict[str, str | None] = {
        "parent_contract_json": sha256_file(PARENT_CONTRACT_JSON),
        "parent_source_py": sha256_file(PARENT_SOURCE_PATH),
        "amendment_contract_json": sha256_file(AMENDMENT_CONTRACT_JSON),
        "training_manifest": sha256_file(LOCAL_TRAIN_MANIFEST),
        "eval_canonical": sha256_file(LOCAL_EVAL_CANONICAL),
        "part_b_g4_scope_sets": sha256_file(LOCAL_PART_B_SCOPE_SETS),
        "prior_cohorts": sha256_file(LOCAL_PRIOR_COHORTS),
        "protected_refs": sha256_file(LOCAL_PROTECTED_REFS),
        "protected_full_fasta": sha256_file(LOCAL_PROTECTED_FULL_FASTA),
        "frozen_population_1801_manifest": sha256_file(
            LOCAL_1801_MANIFEST
        ),
        "w2_structural_pb_detail": sha256_file(LOCAL_W2_DETAIL),
        "global_span_search_tsv": sha256_file(LOCAL_W3_MMSEQS_TSV),
        "global_candidate_query_fasta": sha256_file(
            LOCAL_W3_QUERY_FASTA
        ),
        "global_candidate_target_fasta": sha256_file(
            LOCAL_W3_TARGET_FASTA
        ),
    }
    hash_checks = _verify_expected_hash_checks(actual_hashes)
    if not hash_checks["all_match"]:
        failed_hash_names = [
            name
            for name, item in hash_checks["checks"].items()
            if not item["matches"]
        ]
        raise ValueError(
            "audited source SHA-256 mismatch: "
            + ", ".join(failed_hash_names)
        )

    protected_refs = read_json_file(LOCAL_PROTECTED_REFS)
    manifest = read_json_file(LOCAL_1801_MANIFEST)
    w2_detail = read_json_file(LOCAL_W2_DETAIL)
    w3 = read_json_file(W3_JSON)
    w3_sha = sha256_file(W3_JSON)
    w3_bytes = W3_JSON.stat().st_size
    option_a_fasta = read_fasta_sequences(LOCAL_OPTION_A_FASTA)
    protected_full_fasta = read_fasta_sequences(
        LOCAL_PROTECTED_FULL_FASTA
    )

    # Exact audited sets.
    manifest_pdbs = normalize_pdb_set(
        entry.get("pdb_id") for entry in manifest.get("entries") or []
    )
    pdb_by_source = dict(
        protected_refs.get("reference_pdb_ids_by_source") or {}
    )
    existing772_all = normalize_pdb_set(
        pdb_by_source.get("existing772_lower") or []
    )
    priority313_all = normalize_pdb_set(
        pdb_by_source.get("priority313_lower") or []
    )
    prior_g4_all = normalize_pdb_set(
        pdb_by_source.get("prior_g4_lower") or []
    )
    existing772_non1801 = existing772_all - manifest_pdbs
    priority313_non1801 = priority313_all - manifest_pdbs
    external_union = existing772_non1801 | priority313_non1801

    diagnostic = (
        w3.get("eligibility_funnel", {}).get(
            "combined_protected_self_overlap_diagnostic", {}
        )
        if isinstance(w3.get("eligibility_funnel"), Mapping)
        else {}
    )
    w3_affected_87 = normalize_pdb_set(
        diagnostic.get("span_b_external_non1801_pdb_ids") or []
    )
    reconstruction = reconstruct_external_non1801_target_map(
        w2_detail=w2_detail,
        manifest=manifest,
        option_a_fasta=option_a_fasta,
        protected_refs=protected_refs,
        protected_full_fasta=protected_full_fasta,
        global_span_tsv_path=LOCAL_W3_MMSEQS_TSV,
    )
    reconstructed_candidates = normalize_pdb_set(
        reconstruction["candidate_pdb_ids"]
    )
    external_targets = normalize_pdb_set(
        reconstruction["external_target_pdb_ids"]
    )
    reconstruction_matches_w3 = (
        reconstructed_candidates == w3_affected_87
        and len(w3_affected_87) == 87
        and len(reconstruction["candidate_to_external_target_pdbs"])
        == 87
        and len(external_targets) == 21
    )
    if not reconstruction_matches_w3:
        raise ValueError(
            "external target reconstruction does not match W3 87-candidate "
            "diagnostic"
        )
    sample_hits = list(diagnostic.get("external_non1801_sample_hits") or [])
    sample_hits_verified = 0
    for sample in sample_hits:
        if not isinstance(sample, Mapping):
            continue
        query = canonical_pdb_id(sample.get("query_pdb_id"))
        expected_targets = normalize_pdb_set(
            sample.get("external_target_pdb_ids") or []
        )
        actual_targets = set(
            reconstruction["candidate_to_external_target_pdbs"].get(
                query or "", []
            )
        )
        if expected_targets <= actual_targets:
            sample_hits_verified += 1
    if sample_hits_verified != len(sample_hits):
        raise ValueError("W3 external_non1801_sample_hits mismatch")

    # Training manifest.
    train_cases = list(
        read_json_file(LOCAL_TRAIN_MANIFEST).get("cases") or []
    )
    training_pdbs: set[str] = set()
    train_split_by_pdb: dict[str, set[str]] = defaultdict(set)
    for case in train_cases:
        token = canonical_pdb_id(case.get("pdb_id"))
        if token is None:
            continue
        training_pdbs.add(token)
        split = case.get("split")
        if split is not None:
            train_split_by_pdb[token].add(str(split))
    training_splits = Counter(
        str(case.get("split"))
        for case in train_cases
        if case.get("split") is not None
    )

    # Eval canonical 900 cases (and whether raw docking/RMSD metrics exist).
    eval_data = read_json_file(LOCAL_EVAL_CANONICAL)
    eval_cases = list(eval_data.get("cases") or [])
    eval_pdbs: set[str] = set()
    eval_cohorts_by_pdb: dict[str, set[str]] = defaultdict(set)
    eval_has_raw_metrics_by_pdb: dict[str, bool] = {}
    eval_has_rmsd_by_pdb: dict[str, bool] = {}
    eval_cohort_counts: Counter[str] = Counter()
    for case in eval_cases:
        token = canonical_pdb_id(
            case.get("pdb_id_normalized")
            or case.get("case_id_normalized")
            or case.get("pdb_id_raw")
            or case.get("case_id_raw")
        )
        if token is None:
            continue
        eval_pdbs.add(token)
        cohort = str(case.get("cohort") or "")
        if cohort:
            eval_cohorts_by_pdb[token].add(cohort)
            eval_cohort_counts[cohort] += 1
        raw_metrics = case.get("raw_metrics")
        if raw_metrics is not None:
            eval_has_raw_metrics_by_pdb[token] = True
            if _has_rmsd_metric(raw_metrics):
                eval_has_rmsd_by_pdb[token] = True
    eval_rmsd_metric_ids = {
        token for token, flag in eval_has_rmsd_by_pdb.items() if flag
    }

    # Wave 4 ablation outcomes (historical docking/RMSD outcomes).
    wave4 = read_json_file(WAVE4_OUTCOMES_JSON)
    wave4_case_ids: set[str] = set()
    wave4_rmsd_ids: set[str] = set()
    wave4_rows = list(wave4.get("rows") or [])
    for row in wave4_rows:
        if not isinstance(row, Mapping):
            continue
        tokens = {
            token
            for token in (
                canonical_pdb_id(row.get("case_id")),
                canonical_pdb_id(row.get("pdb_id")),
            )
            if token is not None
        }
        for token in tokens:
            wave4_case_ids.add(token)
            if _has_rmsd_metric(row):
                wave4_rmsd_ids.add(token)
    docking_rmsd_metric_ids = (
        eval_rmsd_metric_ids | wave4_rmsd_ids
    )

    # Strict current G4 scope PDB IDs.
    scope_data = read_json_file(LOCAL_PART_B_SCOPE_SETS)
    strict_scope = dict(
        scope_data.get("strict_current_g4_scope") or {}
    )
    verified_scope = dict(
        scope_data.get("verified_g4_scope") or {}
    )
    strict_prior_g4 = normalize_pdb_set(
        strict_scope.get("pdb_ids") or []
    )
    verified_prior_g4 = normalize_pdb_set(
        verified_scope.get("pdb_ids") or []
    )
    strict_equals_protected_prior_g4 = (
        strict_prior_g4 == prior_g4_all
    )
    if not strict_equals_protected_prior_g4:
        raise ValueError(
            "strict_current_g4_scope.pdb_ids != protected prior_g4_lower"
        )

    # Prior cohort membership breakdown (supporting provenance only).
    prior_cohorts_data = read_json_file(LOCAL_PRIOR_COHORTS)
    prior_cohort_sets = {
        str(name): normalize_pdb_set(
            dict(body).get("pdb_ids_lower") or []
        )
        for name, body in dict(
            prior_cohorts_data.get("cohorts") or {}
        ).items()
    }
    prior_cohorts_union = set().union(*prior_cohort_sets.values())
    if prior_cohorts_union != strict_prior_g4:
        raise ValueError(
            "prior_cohorts union does not equal strict prior_g4 scope"
        )

    # Vault check.
    locked_v1_exists = LOCAL_LOCKED_V1.exists()
    vault_sealed = bool(amendment_contract.get("vault_sealed"))

    # Exposure evaluation per exact set.
    source_sets = {
        "training_manifest_4269": training_pdbs,
        "eval_canonical_900_cases": eval_pdbs,
        "strict_prior_g4_scope_21548": strict_prior_g4,
        "historical_docking_rmsd_outcome_metrics": (
            docking_rmsd_metric_ids
        ),
        "locked_v1_sealed_runs": set(),
    }
    source_labels = {
        "training_manifest_4269": (
            "R3 training manifest cases (4,269 unique PDB IDs)"
        ),
        "eval_canonical_900_cases": (
            "Canonical R3.5/RR7 evaluation cases (900 cases, "
            "815 unique PDB IDs)"
        ),
        "strict_prior_g4_scope_21548": (
            "strict_current_g4_scope.pdb_ids (21,548 PDB IDs)"
        ),
        "historical_docking_rmsd_outcome_metrics": (
            "CANONICAL eval raw_metrics RMSD fields union wave4 ablation "
            "outcomes RMSD fields"
        ),
        "locked_v1_sealed_runs": (
            "Sealed-R5 locked_v1 vault runs (absent, 0)"
        ),
    }
    audited_sets = {
        "external_existing772_non1801": existing772_non1801,
        "external_priority313_non1801": priority313_non1801,
        "external_non1801_union": external_union,
        "affected_87_pb_pass_candidates": w3_affected_87,
        "affected_87_external_targets": external_targets,
    }
    set_exposures: dict[str, dict[str, Any]] = {}
    for set_name, set_ids in audited_sets.items():
        exposure = audit_exposure_for_set(
            set_ids,
            source_sets,
            locked_v1_exists=locked_v1_exists,
            source_labels=source_labels,
        )
        # Reflect locked_v1 existence in the locked overlap record.
        locked_row = exposure["source_overlaps"]["locked_v1_sealed_runs"]
        locked_row["vault_locked_v1_exists"] = locked_v1_exists
        if locked_v1_exists:
            locked_row["vault_locked_v1_path"] = str(LOCAL_LOCKED_V1)
        set_exposures[set_name] = exposure

    # Source-specific overlap details for the two key sets.
    def _overlap_ids(set_name: str, source_name: str) -> list[str]:
        return list(
            set_exposures[set_name]["source_overlaps"][source_name][
                "pdb_ids"
            ]
        )

    train_overlap_union = _overlap_ids(
        "external_non1801_union", "training_manifest_4269"
    )
    eval_overlap_union = _overlap_ids(
        "external_non1801_union", "eval_canonical_900_cases"
    )
    strict_overlap_union = _overlap_ids(
        "external_non1801_union", "strict_prior_g4_scope_21548"
    )
    training_overlap_details = {
        "pdb_ids": train_overlap_union,
        "by_split": {
            token: sorted(train_split_by_pdb.get(token, set()))
            for token in train_overlap_union
        },
        "all_overlapping_cases_are_train_split": all(
            "train" in train_split_by_pdb.get(token, set())
            for token in train_overlap_union
        ),
    }
    eval_overlap_details = {
        "pdb_ids": eval_overlap_union,
        "by_cohort": {
            token: sorted(eval_cohorts_by_pdb.get(token, set()))
            for token in eval_overlap_union
        },
        "with_raw_metrics_count": sum(
            1
            for token in eval_overlap_union
            if eval_has_raw_metrics_by_pdb.get(token)
        ),
        "with_rmsd_raw_metrics_count": sum(
            1
            for token in eval_overlap_union
            if eval_has_rmsd_by_pdb.get(token)
        ),
    }
    strict_overlap_details = {
        "pdb_ids": strict_overlap_union,
        "by_prior_cohort_membership_counts": {
            cohort: len(set(strict_overlap_union) & ids)
            for cohort, ids in sorted(prior_cohort_sets.items())
        },
        "in_G4_BindingDB_pool_count": len(
            set(strict_overlap_union)
            & prior_cohort_sets.get("G4-BindingDB-pool", set())
        ),
        "in_R3_5_train_count": len(
            set(strict_overlap_union)
            & prior_cohort_sets.get("R3.5-train-4269", set())
        ),
        "in_sealed_eval_cohorts_count": len(
            set(strict_overlap_union)
            & (
                prior_cohort_sets.get("Sealed-R3-180", set())
                | prior_cohort_sets.get("Sealed-R4-Drug-120", set())
            )
        ),
    }

    # Target-side strict overlap and 87-candidate matching analysis.
    targets_in_strict = sorted(
        external_targets & strict_prior_g4
    )
    targets_in_training = sorted(
        external_targets & training_pdbs
    )
    targets_in_eval = sorted(external_targets & eval_pdbs)
    affected_candidates_hitting_strict_targets = sorted(
        candidate
        for candidate, targets in reconstruction[
            "candidate_to_external_target_pdbs"
        ].items()
        if set(targets) & strict_prior_g4
    )

    # The downstream summary binds this audit's digest. Including it here
    # would invalidate the audit every time the summary is regenerated.
    derived = (OUTPUT_JSON, EVIDENCE_DIR / "step11_stage2_2_eligibility_summary.json")
    artifact_scan = scan_evidence_json_artifacts(
        EVIDENCE_DIR,
        audited_sets,
        exclude_names={path.name for path in derived},
    )
    repo_scan = scan_repo_wide_json_overlaps(
        audited_sets,
        evidence_dir=EVIDENCE_DIR,
        exclude_paths=derived,
    )

    artifact_scan["excluded_derived_outputs"] = sorted(path.name for path in derived)
    docking_role_aggregate = artifact_scan[
        "historical_docking_role_aggregate_overlaps"
    ]["raw_token_union_by_set"]
    eval_role_aggregate = artifact_scan[
        "stage11_eval_role_aggregate_overlaps"
    ]["raw_token_union_by_set"]

    # Stage 1/2 work disclosure.
    pipeline_work = build_pipeline_work_disclosure(EVIDENCE_DIR)

    # Policy §5.1 reconciliation.
    k_101 = protocol_v2_1.classify_lock1_cluster_count_status_v2_1(
        K_REALIZED, contract=amendment_contract
    )
    k_96 = protocol_v2_1.classify_lock1_cluster_count_status_v2_1(
        K_EXCLUDING_EXTERNAL_NON1801, contract=amendment_contract
    )
    w3_k = w3.get("final_independent_binding_chain_clusters", {}).get(
        "K_realized"
    )
    w3_policy_k = (
        w3.get("eligibility_funnel", {})
        .get("policy_graph_rebuilds", {})
        .get("strict_protocol_v2_verbatim", {})
        .get("rebuilt_K_realized")
    )
    w3_policy_k_excl = (
        w3.get("eligibility_funnel", {})
        .get("policy_graph_rebuilds", {})
        .get(
            "strict_protocol_v2_verbatim_excl_external_non1801", {}
        )
        .get("rebuilt_K_realized")
    )
    if not (
        w3_k == K_REALIZED
        and w3_policy_k == K_REALIZED
        and w3_policy_k_excl == K_EXCLUDING_EXTERNAL_NON1801
    ):
        raise ValueError("W3 K_realized values do not match 101 / 96")

    w3_prior_note = str(
        diagnostic.get("note")
        or (
            "external non-1801 existing772/priority313 ... 0 training, "
            "0 docking, and 0 evaluation exposure"
        )
    )

    # Verdict aggregation.
    external_union_exposure = set_exposures[
        "external_non1801_union"
    ]
    affected_87_exposure = set_exposures[
        "affected_87_pb_pass_candidates"
    ]
    targets_21_exposure = set_exposures[
        "affected_87_external_targets"
    ]
    zero_exposure_claim_verified = (
        not external_union_exposure["exposure_detected"]
    )
    exposure_detected = bool(
        external_union_exposure["exposure_detected"]
        or affected_87_exposure["exposure_detected"]
        or targets_21_exposure["exposure_detected"]
        or locked_v1_exists
    )
    overall_status = (
        "COMPLETED_NON_SEALING_EXPOSURE_DETECTED_FAIL_CLOSED"
        if exposure_detected
        else "COMPLETED_NON_SEALING_ZERO_EXPOSURE_VERIFIED"
    )

    # Runtime zero-Torch inspection (no import attempted).
    torch_imported = "torch" in sys.modules
    torch_module_present = "torch" in sys.modules
    torch_is_none_sentinel = sys.modules.get("torch", object()) is None
    zero_torch_runtime = bool(
        not torch_imported
        or sys.modules.get("torch") is None
    )

    guard = {
        "guard": "stage2_2_2_non_sealing_zero_run_guard",
        "vault_root": str(LOCAL_VAULT_ROOT),
        "locked_v1_path": str(LOCAL_LOCKED_V1),
        "locked_v1_exists": locked_v1_exists,
        "locked_v1_absent": not locked_v1_exists,
        "vault_sealed": vault_sealed,
        "vault_writes_performed": False,
        "network_calls": 0,
        "mmcif_downloads": 0,
        "docking_runs_executed": 0,
        "model_inferences_executed": 0,
        "rmsd_evaluations_executed": 0,
        "gpu_jobs": 0,
        "zero_torch_runtime": zero_torch_runtime,
        "torch": {
            "torch_imported": torch_imported,
            "torch_module_present": torch_module_present,
            "torch_is_none_sentinel": torch_is_none_sentinel,
        },
        "claim_flags": dict(CLAIM_FLAGS),
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
    }

    evidence: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "stage": STAGE,
        "worker": WORKER,
        "version": VERSION,
        "label": LABEL,
        "base_commit": BASE_COMMIT,
        "branch": BRANCH,
        "generated_at_utc": generated_at_utc or utc_now_iso(),
        "status": overall_status,
        "claim_flags": dict(CLAIM_FLAGS),
        "G4_STATUS": "BLOCKED",
        "G6_STATUS": "BLOCKED",
        "STAGE2_TRAINING_AUTHORIZED": False,
        "stage2_training_authorized": False,
        "locked_v1_exists": locked_v1_exists,
        "locked_v1_absent": not locked_v1_exists,
        "vault_sealed": vault_sealed,
        "lock1_sealing_allowed": False,
        "protocol_v2_1_sha256": EXPECTED_PROTOCOL_V2_1_SHA256,
        "parent_protocol_v2_sha256": EXPECTED_PARENT_PROTOCOL_SHA256,
        "guard": guard,
        "input_provenance": {
            "hashes": actual_hashes,
            "expected_hash_checks": hash_checks,
            "w3_evidence": {
                "path": rel_repo_path(W3_JSON),
                "sha256": w3_sha,
                "bytes": w3_bytes,
            },
            "source_paths": {
                key: str(path)
                for key, path in required_inputs.items()
            },
            "hash_source_paths": {
                "training_manifest": str(LOCAL_TRAIN_MANIFEST),
                "eval_canonical": str(LOCAL_EVAL_CANONICAL),
                "part_b_g4_scope_sets": str(LOCAL_PART_B_SCOPE_SETS),
                "prior_cohorts": str(LOCAL_PRIOR_COHORTS),
                "protected_refs": str(LOCAL_PROTECTED_REFS),
                "protected_full_fasta": str(LOCAL_PROTECTED_FULL_FASTA),
                "frozen_population_1801_manifest": str(
                    LOCAL_1801_MANIFEST
                ),
                "w2_structural_pb_detail": str(LOCAL_W2_DETAIL),
                "global_span_search_tsv": str(LOCAL_W3_MMSEQS_TSV),
                "global_candidate_query_fasta": str(
                    LOCAL_W3_QUERY_FASTA
                ),
                "global_candidate_target_fasta": str(
                    LOCAL_W3_TARGET_FASTA
                ),
                "parent_contract_json": str(PARENT_CONTRACT_JSON),
                "parent_source_py": str(PARENT_SOURCE_PATH),
                "amendment_contract_json": str(
                    AMENDMENT_CONTRACT_JSON
                ),
            },
            "parent_contract_path": rel_repo_path(
                PARENT_CONTRACT_JSON
            ),
            "amendment_contract_path": rel_repo_path(
                AMENDMENT_CONTRACT_JSON
            ),
            "parent_source_path": rel_repo_path(PARENT_SOURCE_PATH),
            "amendment_source_path": rel_repo_path(
                AMENDMENT_SOURCE_PATH
            ),
            "vault_locked_v1_path": str(LOCAL_LOCKED_V1),
        },
        "protocol_v2_1_contract_binding": {
            "parent_v2_contract": {
                "path": rel_repo_path(PARENT_CONTRACT_JSON),
                "file_sha256": actual_hashes[
                    "parent_contract_json"
                ],
                "expected_protocol_sha256": (
                    EXPECTED_PARENT_PROTOCOL_SHA256
                ),
                "declared_protocol_sha256": parent_contract.get(
                    "protocol_sha256"
                ),
                "window_start_utc": _safe_mapping(
                    parent_contract.get("temporal_window_policy")
                ).get("window_start_utc"),
                "allowed_candidate_windows": _safe_mapping(
                    parent_contract.get("temporal_window_policy")
                ).get("allowed_candidate_windows"),
            },
            "protocol_v2_1_amendment_contract": {
                "path": rel_repo_path(AMENDMENT_CONTRACT_JSON),
                "file_sha256": actual_hashes[
                    "amendment_contract_json"
                ],
                "expected_protocol_v2_1_sha256": (
                    EXPECTED_PROTOCOL_V2_1_SHA256
                ),
                "declared_protocol_v2_1_sha256": (
                    amendment_contract.get("protocol_v2_1_sha256")
                ),
                "declared_parent_protocol_v2_sha256": (
                    amendment_contract.get("parent_protocol_v2_sha256")
                ),
                "status": amendment_contract.get("status"),
                "amendment_scope": amendment_contract.get(
                    "amendment_scope"
                ),
                "window_start_utc": _safe_mapping(
                    amendment_contract.get("temporal_window_policy")
                ).get("window_start_utc"),
                "window_end_utc": _safe_mapping(
                    amendment_contract.get("temporal_window_policy")
                ).get("window_end_utc"),
                "allowed_candidate_windows": _safe_mapping(
                    amendment_contract.get("temporal_window_policy")
                ).get("allowed_candidate_windows"),
                "evaluation_mandate": amendment_contract.get(
                    "stage2_2_evaluation_mandate"
                ),
            },
            "binding_record": binding,
            "lock1_binding_record": {
                "binding_valid": binding.get("binding_valid"),
                "protocol_v2_1_sha256": binding.get(
                    "protocol_v2_1_sha256"
                ),
                "parent_protocol_v2_sha256": binding.get(
                    "parent_protocol_v2_sha256"
                ),
                "lock1_sealing_allowed": binding.get(
                    "lock1_sealing_allowed"
                ),
                "protocol_v2_1_contract_status": binding.get(
                    "protocol_v2_1_contract_status"
                ),
                "owner_approval_required": binding.get(
                    "owner_approval_required"
                ),
                "n_independent_clusters": binding.get(
                    "n_independent_clusters"
                ),
                "hard_min_independent_clusters": binding.get(
                    "hard_min_independent_clusters"
                ),
                "target_independent_clusters": binding.get(
                    "target_independent_clusters"
                ),
                "lock1_cluster_count_classification": binding.get(
                    "lock1_cluster_count_classification"
                ),
                "evaluation_window_authorization": binding.get(
                    "evaluation_window_authorization"
                ),
            },
            "evaluation_window_authorization": binding.get(
                "evaluation_window_authorization"
            ),
            "lock1_cluster_count_classification": binding.get(
                "lock1_cluster_count_classification"
            ),
            "policy_sensitivity_classification_K96": k_96,
        },
        "exposure_history_audit": {
            "claim_under_audit": (
                "external non-1801 existing772/priority313 PDBs have "
                "0 training, 0 docking, and 0 evaluation exposure"
            ),
            "prior_w3_prose_note": w3_prior_note,
            "prior_w3_prose_note_claim_supported": False,
            "prior_w3_note_refuted_for_full_external_pool": (
                not zero_exposure_claim_verified
            ),
            "audited_sets": {
                name: {
                    "count": len(ids),
                    "pdb_ids_sha256_newline": (
                        sha256_sorted_ids_newline(ids)
                    ),
                    "pdb_ids": sorted(ids),
                }
                for name, ids in audited_sets.items()
            },
            "set_construction": {
                "manifest_1801_count": len(manifest_pdbs),
                "existing772_all_count": len(existing772_all),
                "existing772_minus_1801_count": len(
                    existing772_non1801
                ),
                "existing772_1801_overlap_count": len(
                    existing772_all & manifest_pdbs
                ),
                "priority313_all_count": len(priority313_all),
                "priority313_minus_1801_count": len(
                    priority313_non1801
                ),
                "priority313_1801_overlap_count": len(
                    priority313_all & manifest_pdbs
                ),
                "external_union_count": len(external_union),
                "existing772_priority313_disjoint": (
                    not (existing772_all & priority313_all)
                ),
                "external_union_disjoint_from_1801": (
                    not (external_union & manifest_pdbs)
                ),
                "external_union_disjoint_from_affected_87": (
                    not (external_union & w3_affected_87)
                ),
                "affected_87_count": len(w3_affected_87),
                "affected_87_all_in_1801": (
                    w3_affected_87 <= manifest_pdbs
                ),
                "affected_87_all_in_w2_pb_pass": (
                    w3_affected_87
                    <= normalize_pdb_set(
                        e.get("pdb_id")
                        for e in (w2_detail.get("entries") or [])
                        if e.get("pb_pass") is True
                    )
                ),
                "affected_87_external_targets_count": len(
                    external_targets
                ),
                "affected_87_external_targets_subset_of_external_union": (
                    external_targets <= external_union
                ),
                "affected_87_external_target_sources": dict(
                    Counter(
                        source
                        for targets in reconstruction[
                            "candidate_to_external_target_pdbs"
                        ].values()
                        for target in targets
                        for source in (
                            "existing772"
                            if target in existing772_non1801
                            else "priority313"
                        )
                    )
                ),
            },
            "external_target_mapping_reconstruction": {
                "method": (
                    "Reconstruct Span B (fident>=0.30, min(qcov,tcov)>=0.80) "
                    "MMseqs2 hits from W2 chain sequences + Option A "
                    "manifest sequences against non-prior_g4 protected full "
                    "target sequences; subtract the 1,801 manifest PDBs."
                ),
                "provenance_hashes": {
                    "w2_detail": actual_hashes[
                        "w2_structural_pb_detail"
                    ],
                    "protected_refs": actual_hashes[
                        "protected_refs"
                    ],
                    "protected_full_fasta": actual_hashes[
                        "protected_full_fasta"
                    ],
                    "option_a_fasta": sha256_file(
                        LOCAL_OPTION_A_FASTA
                    ),
                    "global_span_search_tsv": actual_hashes[
                        "global_span_search_tsv"
                    ],
                },
                "pb_pass_pdb_count": reconstruction[
                    "pb_pass_pdb_count"
                ],
                "pb_sequence_hash_count": reconstruction[
                    "pb_sequence_hash_count"
                ],
                "protected_non_prior_target_sequence_hash_count": (
                    reconstruction[
                        "protected_non_prior_target_sequence_hash_count"
                    ]
                ),
                "tsv_rows": reconstruction["tsv_rows"],
                "qualifying_span_b_rows_with_known_query_and_target": (
                    reconstruction[
                        "qualifying_span_b_rows_with_known_query_and_target"
                    ]
                ),
                "reconstructed_candidate_count": reconstruction[
                    "candidate_count"
                ],
                "reconstructed_target_count": reconstruction[
                    "external_target_count"
                ],
                "matches_w3_87_candidate_set_exactly": (
                    reconstruction_matches_w3
                ),
                "w3_sample_hits_verified": sample_hits_verified,
                "w3_sample_hits_total": len(sample_hits),
                "candidate_to_external_target_pdbs": (
                    reconstruction[
                        "candidate_to_external_target_pdbs"
                    ]
                ),
            },
            "source_artifacts": {
                "training_manifest": {
                    "path": str(LOCAL_TRAIN_MANIFEST),
                    "sha256": actual_hashes["training_manifest"],
                    "total_cases": len(train_cases),
                    "unique_pdb_ids": len(training_pdbs),
                    "split_counts": dict(sorted(training_splits.items())),
                    "field_extracted": "cases[].pdb_id",
                },
                "eval_canonical": {
                    "path": str(LOCAL_EVAL_CANONICAL),
                    "sha256": actual_hashes["eval_canonical"],
                    "case_count": len(eval_cases),
                    "unique_pdb_ids": len(eval_pdbs),
                    "cohort_case_counts": dict(
                        sorted(eval_cohort_counts.items())
                    ),
                    "cases_with_raw_metrics_pdb_count": len(
                        eval_has_raw_metrics_by_pdb
                    ),
                    "cases_with_rmsd_raw_metrics_pdb_count": len(
                        eval_rmsd_metric_ids
                    ),
                    "fields_extracted": (
                        "pdb_id_normalized / case_id_normalized; "
                        "raw_metrics RMSD fields"
                    ),
                },
                "strict_prior_g4_scope": {
                    "path": str(LOCAL_PART_B_SCOPE_SETS),
                    "sha256": actual_hashes[
                        "part_b_g4_scope_sets"
                    ],
                    "strict_current_g4_scope_pdb_count": len(
                        strict_prior_g4
                    ),
                    "verified_g4_scope_pdb_count": len(
                        verified_prior_g4
                    ),
                    "strict_equals_protected_prior_g4_lower": (
                        strict_equals_protected_prior_g4
                    ),
                    "field_extracted": (
                        "strict_current_g4_scope.pdb_ids"
                    ),
                },
                "prior_cohorts_breakdown": {
                    "path": str(LOCAL_PRIOR_COHORTS),
                    "sha256": actual_hashes["prior_cohorts"],
                    "cohort_counts": {
                        name: len(ids)
                        for name, ids in sorted(
                            prior_cohort_sets.items()
                        )
                    },
                    "union_count": len(prior_cohorts_union),
                    "union_equals_strict_prior_g4": (
                        prior_cohorts_union == strict_prior_g4
                    ),
                },
                "external_protected_reference_sequences": {
                    "path": str(LOCAL_PROTECTED_REFS),
                    "sha256": actual_hashes["protected_refs"],
                    "counts": protected_refs.get("counts"),
                },
                "wave4_ablation_outcomes": {
                    "path": rel_repo_path(WAVE4_OUTCOMES_JSON),
                    "sha256": sha256_file(WAVE4_OUTCOMES_JSON),
                    "row_count": len(wave4_rows),
                    "unique_case_ids": len(wave4_case_ids),
                    "cases_with_rmsd_metrics": len(wave4_rmsd_ids),
                },
                "sealed_r5_vault_locked_v1": {
                    "path": str(LOCAL_LOCKED_V1),
                    "exists": locked_v1_exists,
                    "absent": not locked_v1_exists,
                    "vault_sealed": vault_sealed,
                    "exposure_count": 0 if not locked_v1_exists else 1,
                },
                "repo_evidence_json_scan": artifact_scan,
                "repo_wide_json_scan": repo_scan,
            },
            "exposure_matrix_by_audited_set": set_exposures,
            "overlap_details": {
                "training_overlaps_external_union": (
                    training_overlap_details
                ),
                "eval_overlaps_external_union": eval_overlap_details,
                "strict_prior_g4_overlaps_external_union": (
                    strict_overlap_details
                ),
                "historical_docking_role_aggregate_raw_overlap_by_set": (
                    docking_role_aggregate
                ),
                "stage11_eval_role_aggregate_raw_overlap_by_set": (
                    eval_role_aggregate
                ),
                "eval_overlap_pdb_ids_with_rmsd_metrics": sorted(
                    set(eval_overlap_union) & eval_rmsd_metric_ids
                ),
                "eval_overlap_pdb_ids_without_rmsd_metrics": sorted(
                    set(eval_overlap_union) - eval_rmsd_metric_ids
                ),
                "external_targets_in_strict_prior_g4": (
                    targets_in_strict
                ),
                "external_targets_in_training": targets_in_training,
                "external_targets_in_eval_canonical": (
                    targets_in_eval
                ),
                "affected_87_candidates_matching_strict_prior_g4_targets": (
                    {
                        "count": len(
                            affected_candidates_hitting_strict_targets
                        ),
                        "pdb_ids": (
                            affected_candidates_hitting_strict_targets
                        ),
                    }
                ),
            },
            "zero_exposure_claim_verdict": {
                "requested_expected_overlap_counts": {
                    "training": 0,
                    "eval5_canonical": 0,
                    "strict_prior_g4_21548": 0,
                    "locked_v1_sealed_runs": 0,
                },
                "observed_overlap_counts_external_non1801_union": {
                    "training": set_exposures[
                        "external_non1801_union"
                    ]["source_overlaps"]["training_manifest_4269"][
                        "count"
                    ],
                    "eval5_canonical": set_exposures[
                        "external_non1801_union"
                    ]["source_overlaps"][
                        "eval_canonical_900_cases"
                    ][
                        "count"
                    ],
                    "strict_prior_g4_21548": set_exposures[
                        "external_non1801_union"
                    ]["source_overlaps"][
                        "strict_prior_g4_scope_21548"
                    ][
                        "count"
                    ],
                    "locked_v1_sealed_runs": set_exposures[
                        "external_non1801_union"
                    ]["source_overlaps"]["locked_v1_sealed_runs"][
                        "count"
                    ],
                    "historical_docking_rmsd_outcome_metrics": (
                        set_exposures["external_non1801_union"][
                            "source_overlaps"
                        ][
                            "historical_docking_rmsd_outcome_metrics"
                        ]["count"]
                    ),
                },
                "observed_overlap_counts_affected_87_candidates": {
                    "training": set_exposures[
                        "affected_87_pb_pass_candidates"
                    ]["source_overlaps"]["training_manifest_4269"][
                        "count"
                    ],
                    "eval5_canonical": set_exposures[
                        "affected_87_pb_pass_candidates"
                    ]["source_overlaps"][
                        "eval_canonical_900_cases"
                    ][
                        "count"
                    ],
                    "strict_prior_g4_21548": set_exposures[
                        "affected_87_pb_pass_candidates"
                    ]["source_overlaps"][
                        "strict_prior_g4_scope_21548"
                    ][
                        "count"
                    ],
                    "locked_v1_sealed_runs": set_exposures[
                        "affected_87_pb_pass_candidates"
                    ]["source_overlaps"]["locked_v1_sealed_runs"][
                        "count"
                    ],
                    "historical_docking_rmsd_outcome_metrics": (
                        set_exposures[
                            "affected_87_pb_pass_candidates"
                        ]["source_overlaps"][
                            "historical_docking_rmsd_outcome_metrics"
                        ][
                            "count"
                        ]
                    ),
                },
                "observed_overlap_counts_external_targets_21": {
                    "training": set_exposures[
                        "affected_87_external_targets"
                    ]["source_overlaps"]["training_manifest_4269"][
                        "count"
                    ],
                    "eval5_canonical": set_exposures[
                        "affected_87_external_targets"
                    ]["source_overlaps"][
                        "eval_canonical_900_cases"
                    ][
                        "count"
                    ],
                    "strict_prior_g4_21548": set_exposures[
                        "affected_87_external_targets"
                    ]["source_overlaps"][
                        "strict_prior_g4_scope_21548"
                    ][
                        "count"
                    ],
                    "locked_v1_sealed_runs": set_exposures[
                        "affected_87_external_targets"
                    ]["source_overlaps"]["locked_v1_sealed_runs"][
                        "count"
                    ],
                    "historical_docking_rmsd_outcome_metrics": (
                        set_exposures[
                            "affected_87_external_targets"
                        ]["source_overlaps"][
                            "historical_docking_rmsd_outcome_metrics"
                        ]["count"]
                    ),
                },
                "requested_zero_counts_hold_for_affected_87_candidates": (
                    affected_87_exposure["zero_exposure_verified"]
                ),
                "requested_zero_counts_hold_for_full_external_pool": (
                    zero_exposure_claim_verified
                ),
                "zero_exposure_claim_verified": (
                    zero_exposure_claim_verified
                ),
                "exposure_detected": exposure_detected,
                "fail_closed_gate_triggered": exposure_detected,
                "verdict": (
                    "ZERO_EXPOSURE_CLAIM_REFUTED_FOR_FULL_EXTERNAL_POOL"
                    "_FAIL_CLOSED"
                    if exposure_detected
                    else "ZERO_EXPOSURE_CLAIM_VERIFIED"
                ),
            },
            "what_was_done_on_external_pools": pipeline_work,
        },
        "protocol_v2_section_5_1_reconciliation": {
            "protected_union_counts": {
                "strict_current_g4_scope_pdb_ids": len(
                    strict_prior_g4
                ),
                "G4_BindingDB_pool_pdb_ids": len(
                    prior_cohort_sets.get(
                        "G4-BindingDB-pool", set()
                    )
                ),
                "non_G4_prior_cohorts_pdb_ids": len(
                    set().union(
                        *[
                            ids
                            for name, ids in prior_cohort_sets.items()
                            if name != "G4-BindingDB-pool"
                        ]
                    )
                ),
                "protected_combined_reference_pdb_ids": len(
                    existing772_all | priority313_all | prior_g4_all
                ),
            },
            "external_non1801_overlap_with_protected_union": {
                "external_union_count": len(external_union),
                "overlap_count": len(strict_overlap_union),
                "overlap_pdb_ids": strict_overlap_union,
                "overlap_fraction": (
                    round(
                        len(strict_overlap_union)
                        / len(external_union),
                        6,
                    )
                    if external_union
                    else None
                ),
                "overlap_by_prior_cohort_membership_counts": (
                    strict_overlap_details[
                        "by_prior_cohort_membership_counts"
                    ]
                ),
                "note": (
                    "68/875 non-1801 existing772/priority313 PDB IDs are "
                    "already inside strict_current_g4_scope.pdb_ids "
                    "(21,548). The previous W3 prose note claiming "
                    "0 training/docking/evaluation exposure for the external "
                    "pool is refuted by historical training, evaluation and "
                    "docking/RMSD artifacts."
                ),
            },
            "matched_external_target_reconciliation": {
                "external_target_count": len(external_targets),
                "external_targets_in_strict_prior_g4": targets_in_strict,
                "external_targets_in_strict_prior_g4_count": len(
                    targets_in_strict
                ),
                "external_targets_in_training": targets_in_training,
                "external_targets_in_eval_canonical": (
                    targets_in_eval
                ),
                "affected_87_candidates_matching_strict_prior_g4_targets": (
                    len(affected_candidates_hitting_strict_targets)
                ),
                "note": (
                    "7 of the 21 external target PDBs (9BQ7, 9BQA, 9D5E, "
                    "9D5F, 9D5H, 9D5P, 9KJN) are inside the G4-BindingDB-"
                    "pool component of strict_current_g4_scope; 15 of the 87 "
                    "affected candidates match at least one such target."
                ),
            },
            "policy_decision_dependency": {
                "strict_protocol_v2_verbatim_K_realized": K_REALIZED,
                "strict_protocol_v2_verbatim_status": k_101.get(
                    "status"
                ),
                "strict_protocol_v2_verbatim_lock1_sealing_allowed": (
                    k_101.get("lock1_sealing_allowed")
                ),
                "K_if_external_non1801_excluded": (
                    K_EXCLUDING_EXTERNAL_NON1801
                ),
                "status_if_external_non1801_excluded": k_96.get(
                    "status"
                ),
                "lock1_sealing_allowed_if_excluded": k_96.get(
                    "lock1_sealing_allowed"
                ),
                "contract_bound_classification_K101": k_101,
                "contract_bound_classification_K96": k_96,
                "w3_final_K_realized": w3_k,
                "w3_policy_rebuilt_K_strict_protocol_v2_verbatim": (
                    w3_policy_k
                ),
                "w3_policy_rebuilt_K_excl_external_non1801": (
                    w3_policy_k_excl
                ),
                "owner_decision_required_before_lock1": True,
                "reason": (
                    "Under strict verbatim Protocol v2 as implemented by W3, "
                    "K=101 (HARD_MIN_MET_TARGET_NOT_MET) holds ONLY if the "
                    "unsealed non-1801 existing772/priority313 discovery pools "
                    "are not treated as leakage. Interpreting Protocol v2 "
                    "§5.1's protected union strictly against those pools "
                    "excludes the 87 affected candidates and drops K to 96 "
                    "(BLOCKED_HARD_MIN_NOT_MET). In addition, the machine "
                    "audit refutes zero historical exposure of the full "
                    "external pool (8 training, 16 eval canonical with RMSD "
                    "metrics, 68 strict prior_g4) and finds 7/21 matched "
                    "external targets already inside strict_current_g4_scope. "
                    "An explicit owner §5.1 policy decision and approval are "
                    "required before any Lock-1 build or seal."
                ),
            },
            "reconciliation_verdict": (
                "OWNER_POLICY_DECISION_REQUIRED_LOCK1_NOT_SEALABLE"
            ),
        },
        "limitations": [
            "Read-only local audit: no network, mmCIF download, docking, "
            "model inference, training, RMSD evaluation, GPU job or vault "
            "write was performed; locked_v1 does not exist.",
            "The previous W3 prose note is preserved unedited in W3 "
            "evidence as the historical record; this Stage 2.2.2 audit "
            "machine-verifies it and refutes its zero-exposure claim for "
            "the full non-1801 external pool.",
            "K=101 and K=96 are read from W3 policy-graph rebuild evidence "
            "and contract-bound through classify_lock1_cluster_count_"
            "status_v2_1; this audit does not rerun MMseqs2 or rebuild "
            "clusters.",
            "Exposure is decided by case-insensitive PDB-ID membership in "
            "the listed frozen artifacts plus raw 4-character token presence "
            "in repository JSON evidence; exact overlapping IDs are listed.",
            "The 87 affected candidates have 0 overlap with training/eval/"
            "strict prior_g4/docking metrics, but 7 of their 21 external "
            "target PDBs are inside the strict G4-BindingDB pool and 15/87 "
            "candidates match those targets; therefore the K=101 eligibility "
            "is explicitly policy-dependent and not authorized for sealing.",
            "CI tests validate committed evidence without requiring local "
            "caches under /home/betelgeuze/.betelgeuze/ or "
            "/home/betelgeuze/.gemini/; full regeneration tests skip when "
            "those caches are absent.",
        ],
    }
    return evidence


# ---------------------------------------------------------------------------
# Markdown rendering / writing / CLI
# ---------------------------------------------------------------------------


def _cell(value: Any) -> str:
    text = str(value).replace("|", "\\|").replace("\n", " ")
    return text


def _ids_block(ids: Sequence[str], *, max_inline: int | None = None) -> str:
    items = [str(item) for item in ids]
    if max_inline is not None and len(items) > max_inline:
        items = items[:max_inline] + [
            f"... ({len(ids) - max_inline} more, see JSON)"
        ]
    return ", ".join(f"`{item}`" for item in items) if items else "(none)"


def render_markdown(evidence: Mapping[str, Any]) -> str:
    binding = evidence["protocol_v2_1_contract_binding"]
    record = binding["binding_record"]
    window = binding["evaluation_window_authorization"]
    classification = binding["lock1_cluster_count_classification"]
    sensitivity = binding.get(
        "policy_sensitivity_classification_K96"
    )
    exposure = evidence["exposure_history_audit"]
    recon = exposure["external_target_mapping_reconstruction"]
    matrix = exposure["exposure_matrix_by_audited_set"]
    verdict = exposure["zero_exposure_claim_verdict"]
    details = exposure["overlap_details"]
    section_51 = evidence["protocol_v2_section_5_1_reconciliation"]
    work = exposure["what_was_done_on_external_pools"]
    sources = exposure["source_artifacts"]
    artifact_scan = sources["repo_evidence_json_scan"]
    repo_scan = sources["repo_wide_json_scan"]

    lines: list[str] = []
    add = lines.append
    add(
        "# Step 11 Stage 2.2.2 · W1 Protocol v2.1 Contract Binding & "
        "P1-08 Exposure-History Audit"
    )
    add("")
    add(f"- **Schema:** `{evidence['schema_id']}`")
    add(f"- **Stage:** `{evidence['stage']}`")
    add(f"- **Generated (UTC):** `{evidence['generated_at_utc']}`")
    add(
        f"- **Base commit / branch:** `{evidence['base_commit']}` / "
        f"`{evidence['branch']}`"
    )
    add(f"- **Status:** `{evidence['status']}`")
    add(
        "- **Guards:** "
        f"`locked_v1_exists={evidence['locked_v1_exists']}`, "
        f"`vault_sealed={evidence['vault_sealed']}`, "
        f"`STAGE2_TRAINING_AUTHORIZED={evidence['STAGE2_TRAINING_AUTHORIZED']}`, "
        f"`G4_STATUS={evidence['G4_STATUS']}`, "
        f"`G6_STATUS={evidence['G6_STATUS']}`, "
        f"`lock1_sealing_allowed={evidence['lock1_sealing_allowed']}`"
    )
    add("- **Claim flags:** all five `False`.")
    add(
        "- **Zero-run / zero-Torch runtime:** "
        f"`{evidence['guard']['zero_torch_runtime']}`; network calls = "
        f"`{evidence['guard']['network_calls']}`, mmCIF downloads = "
        f"`{evidence['guard']['mmcif_downloads']}`, docking = "
        f"`{evidence['guard']['docking_runs_executed']}`, model inference = "
        f"`{evidence['guard']['model_inferences_executed']}`, RMSD = "
        f"`{evidence['guard']['rmsd_evaluations_executed']}`, GPU jobs = "
        f"`{evidence['guard']['gpu_jobs']}`."
    )
    add("")

    # --- Section 1: P1-05 ---
    add("## 1. Protocol v2.1 Contract Lineage & Lock-1 Binding (P1-05)")
    add("")
    add(
        "| Role | Path | File SHA-256 | Contract digest | "
        "Validator valid / digest verified |"
    )
    add("|---|---|---|---|---|")
    add(
        "| Parent Protocol v2 contract | "
        f"`{binding['parent_v2_contract']['path']}` | "
        f"`{binding['parent_v2_contract']['file_sha256']}` | "
        f"`protocol_sha256 = {binding['parent_v2_contract']['declared_protocol_sha256']}` | "
        f"`{record['validators']['parent_protocol_v2']['valid']}` / "
        f"`{record['validators']['parent_protocol_v2']['digest_verified']}` |"
    )
    add(
        "| Protocol v2.1 amendment | "
        f"`{binding['protocol_v2_1_amendment_contract']['path']}` | "
        f"`{binding['protocol_v2_1_amendment_contract']['file_sha256']}` | "
        f"`protocol_v2_1_sha256 = {binding['protocol_v2_1_amendment_contract']['declared_protocol_v2_1_sha256']}` | "
        f"`{record['validators']['protocol_v2_1_amendment']['valid']}` / "
        f"`{record['validators']['protocol_v2_1_amendment']['digest_verified']}` |"
    )
    add("")
    add(
        f"- **Binding valid (fail-closed):** `{record['binding_valid']}`; "
        f"failed checks: `{record.get('failed_checks') or []}`."
    )
    add(
        "- **Preserved digests in binding record:** "
        f"`protocol_v2_1_sha256 = {record['protocol_v2_1_sha256']}`, "
        f"`parent_protocol_v2_sha256 = {record['parent_protocol_v2_sha256']}`."
    )
    add(
        "- **Lineage:** v2.1 `parent_protocol_v2_sha256` == parent "
        "`protocol_sha256`; v2.1 `parent_protocol_v2_contract_file_sha256` "
        f"= `{record['recorded_parent_contract_file_sha256']}`; parent "
        "source SHA-256 = "
        f"`{record['recorded_parent_source_sha256']}`."
    )
    add(
        f"- **v2.1 draft status:** `{record['protocol_v2_1_contract_status']}` "
        f"(owner approval required = `{record['owner_approval_required']}`)."
    )
    add("")
    add("### 1.1 2015-2026 evaluation window authorization")
    add("")
    add(
        f"- Parent v2 window start is `{window['parent_v2_window_start_utc']}` "
        f"with allowed windows `{window['parent_v2_allowed_candidate_windows']}`; "
        "it does **not** authorize the `2015-01-01..2026-12-23` window "
        f"(`parent_v2_authorizes_requested_window = {window['parent_v2_authorizes_requested_window']}`)."
    )
    add(
        f"- Protocol v2.1 defines `{window['protocol_v2_1_window_start_utc']}` "
        f"through `{window['protocol_v2_1_window_end_utc']}` "
        f"(`amendment_scope = {window['amendment_scope']}`) and is the ONLY "
        "contract digest under which that window is authorized "
        f"(`protocol_v2_1_authorizes_requested_window_under_digest = "
        f"{window['protocol_v2_1_authorizes_requested_window_under_digest']}`)."
    )
    add(
        "- The v2.1 amendment is still `DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL`: "
        f"`owner_approved = {window['owner_approved']}`, "
        f"`effective_for_lock1_sealing = {window['effective_for_lock1_sealing']}`, "
        f"`lock1_sealing_allowed = {window['lock1_sealing_allowed']}`."
    )
    add("")
    add("### 1.2 Contract-bound Lock-1 3-state classification")
    add("")
    if isinstance(classification, Mapping):
        add(
            f"- **K_realized = {classification['n_independent_clusters']}** "
            f"(hard min `{classification['hard_min']}`, target "
            f"`{classification['target']}`) -> "
            f"**`{classification['status']}`**"
        )
        add(
            "- Preserves both digests: "
            f"`protocol_v2_1_sha256 = {classification['protocol_v2_1_sha256']}`, "
            f"`parent_protocol_v2_sha256 = {classification['parent_protocol_v2_sha256']}`."
        )
        add(
            f"- `lock1_sealing_allowed = {classification['lock1_sealing_allowed']}`, "
            f"`contract_status = {classification['contract_status']}`, "
            f"`requires_protocol_amendment_with_new_digest = "
            f"{classification['requires_protocol_amendment_with_new_digest']}`."
        )
    if isinstance(sensitivity, Mapping):
        add(
            f"- Policy-sensitivity classification at excluded-external K="
            f"{K_EXCLUDING_EXTERNAL_NON1801}: "
            f"`{sensitivity['status']}` (`lock1_sealing_allowed = "
            f"{sensitivity['lock1_sealing_allowed']}`)."
        )
    add("")

    # --- Section 2: P1-08 ---
    add("## 2. P1-08 Machine-Verifiable Exposure-History Audit")
    add("")
    add(f"- **Claim under audit:** {exposure['claim_under_audit']}")
    add(
        f"- **Prior W3 prose note zero-exposure claim supported:** "
        f"`{exposure['prior_w3_prose_note_claim_supported']}`; "
        f"**refuted for full external pool:** "
        f"`{exposure['prior_w3_note_refuted_for_full_external_pool']}`."
    )
    add(
        f"- **Zero-exposure claim verdict:** **`{verdict['verdict']}`**; "
        f"`exposure_detected = {verdict['exposure_detected']}`, "
        f"`fail_closed_gate_triggered = {verdict['fail_closed_gate_triggered']}`."
    )
    add("")
    add("### 2.1 Exact audited sets")
    add("")
    add("| Audited set | Count | Sorted-newline SHA-256 |")
    add("|---|---:|---|")
    for name, payload in exposure["audited_sets"].items():
        add(
            f"| `{name}` | {payload['count']} | "
            f"`{payload['pdb_ids_sha256_newline']}` |"
        )
    add("")
    sc = exposure["set_construction"]
    add(
        f"- Existing772: all `{sc['existing772_all_count']}`, 1,801 overlap "
        f"`{sc['existing772_1801_overlap_count']}`, non-1801 "
        f"**`{sc['existing772_minus_1801_count']}`**. Priority313: all "
        f"`{sc['priority313_all_count']}`, 1,801 overlap "
        f"`{sc['priority313_1801_overlap_count']}`, non-1801 "
        f"**`{sc['priority313_minus_1801_count']}`**; disjoint = "
        f"`{sc['existing772_priority313_disjoint']}`; union = "
        f"**`{sc['external_union_count']}`**."
    )
    add(
        f"- Affected 87 PB-passing candidates: all in 1,801 = "
        f"`{sc['affected_87_all_in_1801']}`, all in W2 PB-pass = "
        f"`{sc['affected_87_all_in_w2_pb_pass']}`; external targets = "
        f"**`{sc['affected_87_external_targets_count']}`** (subset of the "
        f"non-1801 union = "
        f"`{sc['affected_87_external_targets_subset_of_external_union']}`)."
    )
    add(
        f"- External target mapping reconstructed independently and matches "
        f"W3's 87-candidate set exactly: "
        f"`{recon['matches_w3_87_candidate_set_exactly']}`; W3 sample hits "
        f"verified `{recon['w3_sample_hits_verified']}/"
        f"{recon['w3_sample_hits_total']}`."
    )
    add("")
    add("### 2.2 Exposure overlap matrix (exact machine counts)")
    add("")
    add(
        "| Audited set | vs training 4,269 | vs eval canonical 900 | "
        "vs strict prior_g4 21,548 | vs docking/RMSD outcome metrics | "
        "vs locked_v1 sealed runs |"
    )
    add("|---|---:|---:|---:|---:|---:|")
    for name in (
        "external_existing772_non1801",
        "external_priority313_non1801",
        "external_non1801_union",
        "affected_87_pb_pass_candidates",
        "affected_87_external_targets",
    ):
        overlaps = matrix[name]["source_overlaps"]
        add(
            f"| `{name}` ({matrix[name]['set_size']}) | "
            f"{overlaps['training_manifest_4269']['count']} | "
            f"{overlaps['eval_canonical_900_cases']['count']} | "
            f"{overlaps['strict_prior_g4_scope_21548']['count']} | "
            f"{overlaps['historical_docking_rmsd_outcome_metrics']['count']} | "
            f"{overlaps['locked_v1_sealed_runs']['count']} |"
        )
    add("")
    add(
        "**Honest correction of the brief's expected zero counts:** the "
        "requested zeros (`0` training, `0` eval canonical, `0` strict "
        "prior_g4, `0` locked_v1) **do hold for the 87 affected candidates** "
        f"(`{verdict['requested_zero_counts_hold_for_affected_87_candidates']}` "
        "and for the 21 external targets except 7 strict prior_g4 overlaps), "
        "but they **DO NOT hold for the full 625+250 non-1801 external "
        f"pool** (`requested_zero_counts_hold_for_full_external_pool = "
        f"{verdict['requested_zero_counts_hold_for_full_external_pool']}`). "
        "The audit therefore reports the exact nonzero counts rather than "
        "fabricating zeros, and fails closed."
    )
    add("")
    add("### 2.3 Nonzero overlap detail")
    add("")
    tr = details["training_overlaps_external_union"]
    ev = details["eval_overlaps_external_union"]
    st = details["strict_prior_g4_overlaps_external_union"]
    add(
        f"- **Training manifest (8 overlaps, all train split = "
        f"`{tr['all_overlapping_cases_are_train_split']}`):** "
        f"{_ids_block(tr['pdb_ids'])}; per-PDB split: "
        f"`{tr['by_split']}`."
    )
    add(
        f"- **Eval canonical 900 (16 overlaps; with raw metrics = "
        f"`{ev['with_raw_metrics_count']}`, with RMSD raw metrics = "
        f"`{ev['with_rmsd_raw_metrics_count']}`):** "
        f"{_ids_block(ev['pdb_ids'])}; by cohort: `{ev['by_cohort']}`."
    )
    add(
        f"- **Strict prior_g4 21,548 (68 overlaps; G4-BindingDB-pool = "
        f"`{st['in_G4_BindingDB_pool_count']}`, R3.5-train = "
        f"`{st['in_R3_5_train_count']}`, sealed eval cohorts = "
        f"`{st['in_sealed_eval_cohorts_count']}`):**"
    )
    add("")
    add(f"  {_ids_block(st['pdb_ids'])}")
    add("")
    add(
        f"- **External target strict overlap (7/21):** "
        f"{_ids_block(details['external_targets_in_strict_prior_g4'])}; "
        f"external targets in training = "
        f"`{len(details['external_targets_in_training'])}`, in eval = "
        f"`{len(details['external_targets_in_eval_canonical'])}`."
    )
    matched_strict = details[
        "affected_87_candidates_matching_strict_prior_g4_targets"
    ]
    add(
        f"- **Affected candidates matching a strict-prior_g4 target:** "
        f"`{matched_strict['count']}`/87: "
        f"{_ids_block(matched_strict['pdb_ids'])}."
    )
    add(
        "- **Historical docking/RMSD evidence artifacts (repo role "
        f"`{ROLE_DOCKING}`):** raw-token overlap per set = "
        f"`{details['historical_docking_role_aggregate_raw_overlap_by_set']}`."
    )
    add(
        "- **Stage 1.5 evaluation-outcome audit artifact (`r35_stratification`):** "
        f"raw-token overlap per set = "
        f"`{details['stage11_eval_role_aggregate_raw_overlap_by_set']}`."
    )
    add(
        f"- **Eval canonical overlaps with RMSD raw metrics (16):** "
        f"{_ids_block(details['eval_overlap_pdb_ids_with_rmsd_metrics'])}."
    )
    add("")

    add("### 2.4 Audited source artifacts (path + SHA-256)")
    add("")
    add("| Source | Path | SHA-256 | Records |")
    add("|---|---|---|---:|")
    add(
        "| Training manifest | "
        f"`{sources['training_manifest']['path']}` | "
        f"`{sources['training_manifest']['sha256']}` | "
        f"{sources['training_manifest']['unique_pdb_ids']} unique PDBs / "
        f"{sources['training_manifest']['total_cases']} cases |"
    )
    add(
        "| Eval canonical 900 cases | "
        f"`{sources['eval_canonical']['path']}` | "
        f"`{sources['eval_canonical']['sha256']}` | "
        f"{sources['eval_canonical']['case_count']} cases / "
        f"{sources['eval_canonical']['unique_pdb_ids']} unique PDBs |"
    )
    add(
        "| Strict prior_g4 scope sets | "
        f"`{sources['strict_prior_g4_scope']['path']}` | "
        f"`{sources['strict_prior_g4_scope']['sha256']}` | "
        f"{sources['strict_prior_g4_scope']['strict_current_g4_scope_pdb_count']} PDBs |"
    )
    add(
        "| Prior cohorts breakdown | "
        f"`{sources['prior_cohorts_breakdown']['path']}` | "
        f"`{sources['prior_cohorts_breakdown']['sha256']}` | "
        f"{sources['prior_cohorts_breakdown']['union_count']} union PDBs |"
    )
    add(
        "| Protected external reference sequences | "
        f"`{sources['external_protected_reference_sequences']['path']}` | "
        f"`{sources['external_protected_reference_sequences']['sha256']}` | "
        "772 existing772 / 313 priority313 |"
    )
    add(
        "| Wave 4 ablation outcomes | "
        f"`{sources['wave4_ablation_outcomes']['path']}` | "
        f"`{sources['wave4_ablation_outcomes']['sha256']}` | "
        f"{sources['wave4_ablation_outcomes']['unique_case_ids']} case IDs / "
        f"{sources['wave4_ablation_outcomes']['cases_with_rmsd_metrics']} with RMSD |"
    )
    add(
        "| Sealed-R5 `locked_v1` | "
        f"`{sources['sealed_r5_vault_locked_v1']['path']}` | n/a | "
        f"exists = `{sources['sealed_r5_vault_locked_v1']['exists']}` "
        f"(absent = `{sources['sealed_r5_vault_locked_v1']['absent']}`) |"
    )
    add("")
    add("- Both JSON scans exclude this audit and its downstream eligibility summary to avoid circular hashes.")
    add(
        f"- **Repo evidence JSON scan:** `{artifact_scan['n_json_files_scanned']}` "
        f"files under `{artifact_scan['directory']}`; role counts = "
        f"`{artifact_scan['role_counts']}`; files with any overlap = "
        f"`{len(artifact_scan['files_with_any_overlap'])}`."
    )
    add(
        f"- **Repo-wide JSON scan:** `{repo_scan['n_repo_json_files_scanned']}` "
        f"JSON files scanned (`{repo_scan['n_repo_json_files_outside_evidence_scanned']}` "
        f"outside evidence); outside-evidence JSON hits = "
        f"`{repo_scan['n_outside_evidence_json_hits']}`."
    )
    add(
        "- **Historical docking-role artifacts audited:** "
        + ", ".join(
            f"`{name}`"
            for name in artifact_scan[
                "historical_docking_role_aggregate_overlaps"
            ]["file_names"]
        )
        + "."
    )
    add("")
    add("#### Repo evidence JSON files containing audited PDB IDs")
    add("")
    add("| File | Role | Nonzero overlap counts by set |")
    add("|---|---|---|")
    for item in artifact_scan["files_with_any_overlap"]:
        counts = {
            set_name: {
                "raw": values["raw_token_count"],
                "structured": values["structured_count"],
            }
            for set_name, values in item[
                "overlap_counts_by_set"
            ].items()
        }
        add(
            f"| `{Path(item['path']).name}` | `{item['role']}` | "
            f"`{counts}` |"
        )
    add("")

    add("### 2.5 What WAS done on `existing772` / `priority313`")
    add("")
    add(
        f"- **Stage 1.1/1.3/1.4/2.2 zero-run counters all zero:** "
        f"`{work['all_zero_run_verified']}`."
    )
    add(
        "- **Performed on these pools within the audited pipeline:** "
        + "; ".join(
            work["actions_performed_on_external_pools"]
        )
        + "."
    )
    add(
        "- **NOT executed by the audited Stage 1.1/1.3/1.4/2.2 pipeline:** "
        + "; ".join(work["actions_not_executed_by_stage11_stage22_pipeline"])
        + "."
    )
    add(
        "- **Important historical-exposure distinction:** these zero-run "
        "counters describe this pipeline's own runs only. Historical frozen "
        "artifacts already contain 8 external-pool PDB IDs in the 4,269-case "
        "R3 training manifest, 16 in the canonical 900-case evaluation set "
        "(all 16 with `raw_metrics` including R3.5 RMSD outcomes; plus "
        "`45NZ` in `wave4_ablation_outcomes`), and 68 in the strict "
        "prior_g4 PDB-ID scope."
    )
    add("")

    # --- Section 3: §5.1 reconciliation ---
    add("## 3. Protocol v2 §5.1 Reconciliation & Owner Decision")
    add("")
    add(
        f"- **Protected union (`strict_current_g4_scope`):** "
        f"`{section_51['protected_union_counts']['strict_current_g4_scope_pdb_ids']}` "
        "PDB IDs (17,075 G4-BindingDB-pool + prior cohorts; union 21,548)."
    )
    add(
        f"- **Non-1801 external union overlap with controlled union:** "
        f"`{section_51['external_non1801_overlap_with_protected_union']['overlap_count']}` "
        f"/ `{section_51['external_non1801_overlap_with_protected_union']['external_union_count']}` "
        f"(`{section_51['external_non1801_overlap_with_protected_union']['overlap_fraction']}`)."
    )
    add(
        f"- **Matched external targets:** 21 total; "
        f"`{section_51['matched_external_target_reconciliation']['external_targets_in_strict_prior_g4_count']}` "
        "inside strict prior_g4; 0 in training; 0 in eval canonical; "
        f"`{section_51['matched_external_target_reconciliation']['affected_87_candidates_matching_strict_prior_g4_targets']}`/87 "
        "affected candidates match a strict-prior_g4 target."
    )
    pd = section_51["policy_decision_dependency"]
    add(
        f"- **K under W3 strict verbatim = `{pd['strict_protocol_v2_verbatim_K_realized']}` "
        f"(`{pd['strict_protocol_v2_verbatim_status']}`)**; if non-1801 "
        f"external pools are excluded, **K = `{pd['K_if_external_non1801_excluded']}` "
        f"(`{pd['status_if_external_non1801_excluded']}`)**."
    )
    add(
        f"- **Owner decision required before Lock-1:** "
        f"`{pd['owner_decision_required_before_lock1']}`; "
        f"**reconciliation verdict:** "
        f"`{section_51['reconciliation_verdict']}`."
    )
    add(f"- **Reason:** {pd['reason']}")
    add("")

    add("## 4. Non-Sealing Guard & Limitations")
    add("")
    add(
        "- `locked_v1/` is absent, `vault_sealed = False`, "
        "`STAGE2_TRAINING_AUTHORIZED = False`, `G4_STATUS = BLOCKED`, "
        "`G6_STATUS = BLOCKED`, and all five claim flags remain `False`."
    )
    add("- Zero Torch: the audit imports only Python stdlib + protocol "
        "contract modules; no model/docking dependency is imported.")
    add("- No network, mmCIF download, docking, model inference, training, "
        "RMSD evaluation, GPU job or vault write was executed.")
    for item in evidence["limitations"]:
        add(f"- {item}")
    add("")
    return "\n".join(lines) + "\n"


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.tmp.",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        os.chmod(path, 0o644)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def serialize_json(evidence: Mapping[str, Any]) -> str:
    return (
        json.dumps(
            evidence,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    )


def main(argv: Sequence[str] | None = None) -> int:
    del argv  # deterministic CLI: no options required
    evidence = build_audit_evidence()
    json_text = serialize_json(evidence)
    encoded = json_text.encode("utf-8")
    if len(encoded) >= 2 * 1024 * 1024:
        raise RuntimeError(
            "evidence JSON exceeds 2 MiB limit: "
            f"{len(encoded)} bytes"
        )
    markdown_text = render_markdown(evidence)
    write_text_atomic(OUTPUT_JSON, json_text)
    write_text_atomic(OUTPUT_MD, markdown_text)
    summary = {
        "schema_id": evidence["schema_id"],
        "status": evidence["status"],
        "binding_valid": evidence[
            "protocol_v2_1_contract_binding"
        ]["binding_record"]["binding_valid"],
        "lock1_sealing_allowed": evidence["lock1_sealing_allowed"],
        "zero_exposure_claim_verified": evidence[
            "exposure_history_audit"
        ]["zero_exposure_claim_verdict"][
            "zero_exposure_claim_verified"
        ],
        "evidence_json_bytes": len(encoded),
        "evidence_json_path": rel_repo_path(OUTPUT_JSON),
        "evidence_md_path": rel_repo_path(OUTPUT_MD),
    }
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
