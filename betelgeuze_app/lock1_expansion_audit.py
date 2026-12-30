"""Path-A Lock-1 +49 offline license/quality/leakage/reclustering/exposure audit.

Offline, stdlib-only engine matching the frozen v2.3.8 Lock-1 expansion plan.
This module never downloads, trains, docks, scores molecules, accesses reference
ligands or sealed truth, or authorizes Lock-1 sealing.
"""
from __future__ import annotations

import copy
import itertools
import math
import re
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_ID = "betelgeuze.stage2_8_0.lock1_expansion_audit/1.0.0"
PLAN_SCHEMA_ID = "betelgeuze.stage2_6_12.lock1_expansion_49_plan/1.0.0"
PLAN_VERSION = "v2.3.8"

ALLOWED_SOURCES_AND_LICENSES: dict[str, str] = {
    "BindingDB_direct": "CC BY 4.0",
    "RCSB_PDB": "CC0 1.0",
}
FORBIDDEN_SOURCES: tuple[str, ...] = (
    "ChEMBL",
    "PDBbind",
    "BioLiP",
    "BioLiP2",
    "HiQBind",
    "PubChem",
    "PDSP",
    "unknown",
)
TEMPORAL_WINDOW_START_UTC = "2015-01-01T00:00:00Z"
TEMPORAL_WINDOW_START_UTC_V2_3_9_R2 = "1998-01-01T00:00:00Z"
TEMPORAL_WINDOW_END_UTC = "2026-12-23T00:00:00Z"
CONTRACT_VERSION_V2_3_8_STRICT = "v2.3.8"
CONTRACT_VERSION_V2_3_9_R2 = "v2.3.9-r2"
SUPPORTED_CONTRACT_VERSIONS: tuple[str, ...] = (
    CONTRACT_VERSION_V2_3_8_STRICT,
    CONTRACT_VERSION_V2_3_9_R2,
)
STRUCTURAL_STRATIFICATION_STATUSES: tuple[str, ...] = (
    "MEASURED",
    "NO_HIT",
    "NOT_SEARCHED",
    "SEARCH_FAILED",
)
_XRAY_METHODS = {"x-ray", "x-ray diffraction", "xray", "xray diffraction"}
RESOLUTION_MAX_ANGSTROM = 2.5
R_FREE_MAX = 0.28

FORBIDDEN_EXPOSURE_TOKENS: tuple[str, ...] = ("4PCI", "2NJ")
LIGAND_ECFP4_TANIMOTO_REJECT_GE = 0.85
FULL_CHAIN_P_MIN = 50
FULL_CHAIN_PA_MIN = 0.80
FULL_CHAIN_PB_MIN = 0.80
FULL_CHAIN_IP_MIN = 0.30
MMSEQS2_FIDENT_MIN = 0.30
MMSEQS2_COVERAGE_MIN = 0.80
LOCAL_FIDENT_MIN = 0.50
LOCAL_DOMAIN_IDENTITY_MIN = 0.50
LOCAL_ALNLEN_MIN = 50
BINDING_SITE_GAPPED_IDENTITY_MIN = 0.40
POCKET_SIMILARITY_REJECT_GE = 0.80
TM_SCORE_REJECT_GE = 0.50

FIVE_STAGE_CHANNEL_NAMES: tuple[str, ...] = (
    "1_exact_duplicates_and_ligand_overlap",
    "2_full_chain_paired_global",
    "3_mmseqs2_span_b",
    "4_local_high_identity_domain",
    "5_binding_site_gapped_identity",
)
CHANNEL_1_EXACT_DUPLICATES = FIVE_STAGE_CHANNEL_NAMES[0]
CHANNEL_2_FULL_CHAIN_PAIRED_GLOBAL = FIVE_STAGE_CHANNEL_NAMES[1]
CHANNEL_3_MMSEQS2_SPAN_B = FIVE_STAGE_CHANNEL_NAMES[2]
CHANNEL_4_LOCAL_HIGH_IDENTITY = FIVE_STAGE_CHANNEL_NAMES[3]
CHANNEL_5_BINDING_SITE_GAPPED = FIVE_STAGE_CHANNEL_NAMES[4]
CHANNEL_3_LOCAL_DOMAIN_ALIGNMENT = "channel_3_local_domain_alignment"
CHANNEL_4_POCKET_SIMILARITY = "channel_4_pocket_similarity"
CHANNEL_5_STRUCTURE_TM_SCORE = "channel_5_structure_tm_score"
CHANNEL_1_CANONICAL = "channel_1_exact_duplicates_and_ligand_overlap"
CHANNEL_2_CANONICAL = "channel_2_full_chain_paired_global"
CANONICAL_FIVE_STAGE_CHANNEL_NAMES: tuple[str, ...] = (
    CHANNEL_1_CANONICAL,
    CHANNEL_2_CANONICAL,
    CHANNEL_3_LOCAL_DOMAIN_ALIGNMENT,
    CHANNEL_4_POCKET_SIMILARITY,
    CHANNEL_5_STRUCTURE_TM_SCORE,
)
CHANNEL_EVIDENCE_MISSING_CODES: tuple[str, ...] = tuple(
    f"channel_{index}_evidence_missing_fail_closed" for index in range(1, 6)
)

TARGET_CLUSTERS = 150
REQUIRED_ADDITIONAL_CLUSTERS = 49
CONDITIONAL_MINIMUM_STATUS = (
    "CONDITIONAL_MINIMUM_SHORTFALL_NOT_CONFIRMED_ACQUISITION"
)
MEETING_150_ALONE_SUFFICIENT_FOR_SEALING = False
LOCK1_SEALING_ALLOWED = False
PLUS_49_IS_CONDITIONAL_MINIMUM_NOT_CONFIRMED_ACQUISITION = True
TREAT_PLUS_49_AS_CONFIRMED_ACQUISITION_PROHIBITED = True

EXPOSURE_STATE_UNEXPOSED = "UNEXPOSED_INDEPENDENT_ELIGIBLE"
EXPOSURE_STATE_PATH_B = "PATH_B_DIAGNOSTIC_EXPOSED"
EXPOSURE_STATE_HISTORICAL = "HISTORICAL_EXPOSED_EXCLUDED"
EXPOSURE_STATE_EXTERNAL_HOLD = "EXTERNAL_HOLD_EXCLUDED"
EXPOSURE_STATES: tuple[str, ...] = (
    EXPOSURE_STATE_UNEXPOSED,
    EXPOSURE_STATE_PATH_B,
    EXPOSURE_STATE_HISTORICAL,
    EXPOSURE_STATE_EXTERNAL_HOLD,
)
PRE_PATH_B_STATUS_ALLOWED: tuple[str, ...] = (
    EXPOSURE_STATE_UNEXPOSED,
    EXPOSURE_STATE_HISTORICAL,
    EXPOSURE_STATE_EXTERNAL_HOLD,
)
LEDGER_REQUIRED_FIELDS: tuple[str, ...] = (
    "cluster_id",
    "pre_path_b_status",
    "reference_access_event_id",
    "post_path_b_status",
    "development_feedback_flag",
    "path_a_reuse_eligible",
)
PATH_B_EXPOSURE_BEFORE_PATH_A_PROHIBITED = True
PATH_B_ACCESS_CREATES_EXPOSURE_EVENT = True
PRE_EVALUATION_NON_EXPOSURE_RECHECK_REQUIRED = True
SCENARIO_2_FALLBACK_SEQUENCE = (
    "SCENARIO_2_PATH_B_FIRST_EXPOSURE_OCCURS_EMERGENCY_FALLBACK_ONLY"
)
SCENARIO_1_SEQUENCE = "SCENARIO_1_PATH_A_FIRST_LOCK1_PRIORITY"
POST_PATH_B_EXPOSURE_REQUIRED_FRESH_CLUSTERS = 150
EXISTING_101_CANNOT_COUNT_AFTER_EXPOSURE = True
SEALING_TIME_ELIGIBILITY_IS_NOT_PERMANENT_GUARANTEE = True

PATH_A_LOCK1_CHECKLIST_ID = "path_a_lock1_sealing_checklist"
PATH_A_LOCK1_CHECKLIST_APPLIES_TO = (
    "LOCK1_150_EXPANSION_TRACK path A formal Lock-1 sealing"
)
PATH_A_LOCK1_CHECKLIST_CONDITION_IDS: tuple[str, ...] = (
    "unexposed_independent_clusters_ge_150_after_joint_reclustering",
    "full_leakage_channel_reaudit_zero_unresolved_overlap",
    "w3_geometry_intake_gate_passed",
    "sealed_truth_and_locked_v1_present",
    "g6_lock1_gate_satisfied",
    "explicit_owner_sealing_approval",
)
W3_GEOMETRY_INTAKE_GATE_ID = "stage265_w3_expansion_49_geometry_intake_v2"

PRESERVED_GATES: dict[str, Any] = {
    "G4": "BLOCKED",
    "G6": "BLOCKED",
    "R4.1": "BLOCKED",
    "G_POSE_DIAG": False,
    "lock1_sealing_allowed": False,
    "locked_v1_exists": False,
    "vault_sealed": False,
    "real_execution_authorized": False,
    "authorized_independent_evaluation_units": 0,
}
PRESERVED_CLAIM_FLAGS: dict[str, bool] = {
    "calibrated": False,
    "claim_safe": False,
    "product_qualified": False,
    "scientific_validity_green": False,
    "scientifically_validated": False,
}

_LIT_PCBA_KEYS = (
    "lit_pcba",
    "belongs_to_lit_pcba",
    "in_lit_pcba",
    "is_lit_pcba",
    "lit_pcba_member",
    "lit_pcba_membership",
)
_EXTERNAL_HOLD_87_KEYS = (
    "external_hold_87",
    "in_external_hold_87",
    "external_hold_87_member",
    "is_external_hold_87",
    "external_hold_87_pool_member",
    "external_non_1801_hold_87",
    "external_non_1801_history_hold",
    "in_external_non_1801_history_hold",
    "external_non1801_history_hold",
)


class AuditInputError(ValueError):
    """Raised for structurally invalid audit inputs."""


def _is_real_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return _is_real_number(value) and math.isfinite(float(value))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _parse_utc_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if not re.search(r"(Z|[+-]\d\d:\d\d)$", text):
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        return None
    return parsed.astimezone(timezone.utc)


def _first_present(mapping: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in mapping:
            return mapping[key]
    return None


def _contains_forbidden_token(value: Any) -> bool:
    if isinstance(value, str):
        lowered = value.lower()
        return any(tok.lower() in lowered for tok in FORBIDDEN_EXPOSURE_TOKENS)
    if isinstance(value, Mapping):
        return any(
            _contains_forbidden_token(k) or _contains_forbidden_token(v)
            for k, v in value.items()
        )
    if isinstance(value, (list, tuple, set, frozenset)):
        return any(_contains_forbidden_token(v) for v in value)
    return False


def _declares_membership(candidate: Mapping[str, Any], keys: Sequence[str]) -> bool:
    for key in keys:
        if candidate.get(key) is True:
            return True
    for list_key in (
        "exclusion_sets",
        "membership_sets",
        "excluded_sets",
        "collection_memberships",
    ):
        value = candidate.get(list_key)
        if isinstance(value, (list, tuple, set, frozenset)):
            lowered = {str(item).lower() for item in value}
            for key in keys:
                if key.lower() in lowered:
                    return True
    return False


def _explicit_exclusion_codes(candidate: Mapping[str, Any]) -> list[str]:
    codes: list[str] = []
    if _contains_forbidden_token(candidate):
        codes.append("forbidden_exposure_token_4pci_or_2nj")
        for token in FORBIDDEN_EXPOSURE_TOKENS:
            if token.lower() in repr(candidate).lower():
                codes.append(f"forbidden_exposure_token_{token.upper()}")
    if _declares_membership(candidate, _LIT_PCBA_KEYS) or "lit-pcba" in str(
        candidate.get("source", "")
    ).lower():
        codes.append("lit_pcba_membership_excluded")
    if _declares_membership(candidate, _EXTERNAL_HOLD_87_KEYS):
        codes.append("external_hold_87_membership_excluded")
    return sorted(dict.fromkeys(codes))


def _resolve_contract_version(contract_version: str | None) -> str:
    """Resolve contract version; None defaults to frozen PR #664 strict mode."""
    if contract_version is None:
        return CONTRACT_VERSION_V2_3_8_STRICT
    if not isinstance(contract_version, str) or contract_version not in SUPPORTED_CONTRACT_VERSIONS:
        raise AuditInputError(
            f"unsupported_contract_version_fail_closed: {contract_version!r}"
        )
    return contract_version


def audit_candidate_eligibility(
    candidate: Mapping[str, Any],
    *,
    forbidden_tokens: Sequence[str] = FORBIDDEN_EXPOSURE_TOKENS,
    contract_version: str | None = None,
) -> dict[str, Any]:
    """Audit license, UTC time window, X-ray quality and RDKit prefilter gates."""
    resolved_contract = _resolve_contract_version(contract_version)
    window_start_utc = (
        TEMPORAL_WINDOW_START_UTC_V2_3_9_R2
        if resolved_contract == CONTRACT_VERSION_V2_3_9_R2
        else TEMPORAL_WINDOW_START_UTC
    )
    failure_codes: list[str] = []
    reasons: list[str] = []
    normalized: dict[str, Any] = {}
    if not isinstance(candidate, Mapping):
        return {
            "accepted": False,
            "eligible": False,
            "status": "FAIL_CLOSED",
            "failure_codes": ["invalid_candidate_record"],
            "rejection_codes": ["invalid_candidate_record"],
            "reasons": ["candidate record is not a mapping"],
            "fail_closed_state": "UNKNOWN",
            "normalized": {},
        }
    # Source and license whitelist.
    source = _first_present(candidate, ("source", "data_source", "provenance_source"))
    license_name = _first_present(candidate, ("license", "license_name"))
    normalized["source"] = source
    normalized["license"] = license_name
    if not _is_nonempty_str(source) or source not in ALLOWED_SOURCES_AND_LICENSES:
        failure_codes.append("source_not_allowed")
        reasons.append("source is missing or not in the frozen whitelist")
    if not _is_nonempty_str(license_name) or license_name not in tuple(
        ALLOWED_SOURCES_AND_LICENSES.values()
    ):
        failure_codes.append("license_not_allowed")
        reasons.append("license is missing or not in the frozen whitelist")
    if (
        _is_nonempty_str(source)
        and _is_nonempty_str(license_name)
        and source in ALLOWED_SOURCES_AND_LICENSES
        and ALLOWED_SOURCES_AND_LICENSES[source] != license_name
    ):
        failure_codes.append("source_license_pair_mismatch")
        reasons.append("source/license pair does not match the whitelist")
    # Explicit forbidden sources / tokens / membership sets.
    if _is_nonempty_str(source) and source in FORBIDDEN_SOURCES:
        if "source_not_allowed" not in failure_codes:
            failure_codes.append("source_not_allowed")
    if (
        _contains_forbidden_token(candidate)
        or forbidden_tokens != FORBIDDEN_EXPOSURE_TOKENS
    ):
        extra_codes = _explicit_exclusion_codes(candidate)
        if forbidden_tokens != FORBIDDEN_EXPOSURE_TOKENS:
            for token in forbidden_tokens:
                if _is_nonempty_str(token) and token.lower() in repr(candidate).lower():
                    extra_codes.append(f"forbidden_exposure_token_{token.upper()}")
        for code in sorted(set(extra_codes)):
            if code not in failure_codes:
                failure_codes.append(code)
                reasons.append(f"explicit exclusion triggered: {code}")
    else:
        for code in _explicit_exclusion_codes(candidate):
            if code not in failure_codes:
                failure_codes.append(code)
                reasons.append(f"explicit exclusion triggered: {code}")
    # Temporal window, strict UTC timezone required.
    timestamp = _first_present(
        candidate,
        (
            # Tier 1: release dates must always win over deposition/publication.
            "release_date",
            "release_date_utc",
            "released_at_utc",
            "pdb_release_date",
            "release_timestamp",
            "date_utc",
            "timestamp",
            "date",
            # Tier 2: deposition dates are fallback precedence only.
            "deposition_date",
            "deposition_date_utc",
            # Tier 3: publication dates are last-resort fallback only.
            "publication_date",
            "publication_date_utc",
        ),
    )
    parsed = _parse_utc_timestamp(timestamp)
    start = _parse_utc_timestamp(window_start_utc)
    end = _parse_utc_timestamp(TEMPORAL_WINDOW_END_UTC)
    normalized["timestamp_utc"] = (
        parsed.isoformat().replace("+00:00", "Z") if parsed is not None else None
    )
    if parsed is None:
        failure_codes.append("timestamp_missing_or_invalid_utc")
        reasons.append("missing or non-UTC ISO-8601 timestamp")
    elif start is not None and end is not None and not (start <= parsed <= end):
        failure_codes.append("timestamp_out_of_window")
        reasons.append("timestamp outside frozen UTC window")
    # X-ray crystallography and quality gates (missing/null/bool/non-finite all fail).
    method = _first_present(candidate, ("experimental_method", "method"))
    method_norm = method.strip().lower() if isinstance(method, str) else None
    normalized["experimental_method"] = method
    if method_norm not in _XRAY_METHODS:
        failure_codes.append("experimental_method_not_xray")
        reasons.append("experimental_method must be X-RAY DIFFRACTION/X-ray")
    resolution = candidate.get("resolution_angstrom")
    if "resolution_angstrom" not in candidate and "resolution" in candidate:
        resolution = candidate.get("resolution")
    if not _is_finite_number(resolution) or float(resolution) <= 0.0:
        failure_codes.append("resolution_missing_or_invalid")
        reasons.append("resolution_angstrom missing, non-numeric or non-finite")
    else:
        normalized["resolution_angstrom"] = float(resolution)
        if float(resolution) > RESOLUTION_MAX_ANGSTROM:
            failure_codes.append("resolution_above_2_5")
            reasons.append("resolution exceeds 2.5 A")
    r_free = candidate.get("r_free")
    if "r_free" not in candidate and "rfree" in candidate:
        r_free = candidate.get("rfree")
    if not _is_finite_number(r_free) or not (0.0 <= float(r_free) <= 1.0):
        failure_codes.append("r_free_missing_or_invalid")
        reasons.append("r_free missing, non-numeric, non-finite or out of [0,1]")
    else:
        normalized["r_free"] = float(r_free)
        if float(r_free) > R_FREE_MAX:
            failure_codes.append("r_free_above_0_28")
            reasons.append("r_free exceeds 0.28")
    boolean_gates = (
        ("is_non_polymer_ligand", "non_polymer_ligand_not_true"),
        (
            "posebusters_0_3_1_dock_passed",
            "posebusters_0_3_1_dock_not_passed",
        ),
        (
            "posebusters_0_3_1_redock_passed",
            "posebusters_0_3_1_redock_not_passed",
        ),
        ("rdkit_prefilter_passed", "rdkit_prefilter_not_passed"),
    )
    for field, code in boolean_gates:
        value = candidate.get(field)
        normalized[field] = value
        if value is not True:
            failure_codes.append(code)
            reasons.append(f"{field} must be boolean true")
    failure_codes = sorted(dict.fromkeys(failure_codes))
    accepted = len(failure_codes) == 0
    out = {
        "accepted": accepted,
        "eligible": accepted,
        "status": "ELIGIBLE" if accepted else "FAIL_CLOSED",
        "failure_codes": failure_codes,
        "rejection_codes": list(failure_codes),
        "reasons": reasons,
        "fail_closed_state": "ACCEPTED_VALIDATED" if accepted else "UNKNOWN",
        "normalized": normalized,
        "whitelist": dict(ALLOWED_SOURCES_AND_LICENSES),
        "temporal_window": [window_start_utc, TEMPORAL_WINDOW_END_UTC],
        "thresholds": {
            "resolution_angstrom_max": RESOLUTION_MAX_ANGSTROM,
            "r_free_max": R_FREE_MAX,
        },
    }
    if resolved_contract == CONTRACT_VERSION_V2_3_9_R2:
        out["contract_version"] = resolved_contract
    return out


def _nested(candidate: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = candidate.get(key)
    return value if isinstance(value, Mapping) else {}


def _metric(
    candidate: Mapping[str, Any], nested_key: str, keys: Sequence[str]
) -> tuple[bool, Any]:
    nested = _nested(candidate, nested_key)
    for source in (nested, candidate):
        for key in keys:
            if key in source:
                return True, source.get(key)
    return False, None


def _metric_in(
    candidate: Mapping[str, Any],
    nested_keys: Sequence[str],
    aliases: Sequence[str],
) -> tuple[bool, Any]:
    entries = _metric_values_in(candidate, nested_keys, aliases)
    if not entries:
        return False, None
    return True, entries[0][1]


def _metric_values_in(
    candidate: Mapping[str, Any],
    nested_keys: Sequence[str],
    aliases: Sequence[str],
) -> list[tuple[str, Any]]:
    found: list[tuple[str, Any]] = []
    for nested_key in nested_keys:
        container = candidate.get(nested_key)
        if isinstance(container, Mapping):
            for alias in aliases:
                if alias in container:
                    found.append(
                        (f"{nested_key}.{alias}", container.get(alias))
                    )
    for alias in aliases:
        if alias not in candidate:
            continue
        value = candidate.get(alias)
        # A top-level Mapping under a key that is also a channel container
        # name is treated as the channel container, not as a scalar metric.
        if alias in nested_keys and isinstance(value, Mapping):
            if any(nested_alias in value for nested_alias in aliases) or (
                "no_hit" in value
            ):
                continue
            # Empty/unrecognized Mapping is a malformed scalar metric, not a
            # valid channel container: collect it so validation fails closed.
        # Malformed Mapping-typed scalar metric values must NOT be skipped:
        # they are collected so conflict/type validation fails closed.
        found.append((alias, value))
    return found


def _values_equivalent(left: Any, right: Any) -> bool:
    """Type-aware equality for duplicate logical-metric conflict checks."""
    if type(left) is bool or type(right) is bool:
        try:
            return type(left) is type(right) and left == right
        except Exception:  # noqa: BLE001 - fail closed on hostile equality
            return False
    if _is_real_number(left) and _is_real_number(right):
        left_f = float(left)
        right_f = float(right)
        if not (math.isfinite(left_f) and math.isfinite(right_f)):
            return False
        return left_f == right_f
    try:
        return type(left) is type(right) and left == right
    except Exception:  # noqa: BLE001 - fail closed on hostile equality
        return False


def _entries_conflict(entries: Sequence[tuple[str, Any]]) -> bool:
    values = [value for _, value in entries]
    if len(values) < 2:
        return False
    first = values[0]
    return any(not _values_equivalent(first, other) for other in values[1:])


def _metric_conflict_code(channel_index: int) -> str:
    return f"channel_{channel_index}_conflicting_duplicate_metric_fail_closed"


def _no_hit_conflict_code(channel_index: int) -> str:
    return f"channel_{channel_index}_conflicting_no_hit_fail_closed"


def _no_hit_state(
    candidate: Mapping[str, Any],
    channel_index: int,
    nested_keys: Sequence[str],
) -> dict[str, Any]:
    raw: list[Any] = []
    top_key = f"channel_{channel_index}_no_hit"
    if top_key in candidate:
        raw.append(candidate.get(top_key))
    for nested_key in dict.fromkeys(nested_keys):
        nested = candidate.get(nested_key)
        if isinstance(nested, Mapping) and "no_hit" in nested:
            raw.append(nested.get("no_hit"))
    invalid = any(type(value) is not bool for value in raw)
    has_true = any(type(value) is bool and value is True for value in raw)
    has_false = any(type(value) is bool and value is False for value in raw)
    conflict = has_true and has_false
    supplied = bool(raw)
    valid_true = (not invalid) and (not conflict) and has_true
    return {
        "supplied": supplied,
        "raw": raw,
        "has_invalid": invalid,
        "has_conflict": conflict,
        "invalid_or_conflict": invalid or conflict,
        "valid_true": valid_true,
        "has_false": has_false,
    }


def audit_five_channel_leakage(
    candidate: Mapping[str, Any],
    *,
    known_pdb_ids: Iterable[str] | None = None,
    known_inchikeys: Iterable[str] | None = None,
    known_canonical_smiles: Iterable[str] | None = None,
    contract_version: str | None = None,
) -> dict[str, Any]:
    """Audit all five mandatory leakage channels with fail-closed evidence checks.

    Every channel requires either its metric evidence or an explicit strict
    ``no_hit=True`` (bool exact) marker. Missing evidence fails closed with
    ``channel_<1..5>_evidence_missing_fail_closed``.

    When ``contract_version="v2.3.9-r2"`` is explicitly requested, preserves all
    five original v2.3.8 sequence+3D-binding-site hard gates while requiring
    mandatory structural TM-score stratification (separating
    ``primary_leakage_gate_passed``, ``structural_stratification_complete``, and
    ``fold_novel_eligible``; never coercing NO_HIT/UNKNOWN to 0.0 or fold-novel).
    """
    resolved_contract = _resolve_contract_version(contract_version)
    if resolved_contract == CONTRACT_VERSION_V2_3_9_R2:
        return _audit_five_channel_leakage_v239_r2(
            candidate,
            known_pdb_ids=known_pdb_ids,
            known_inchikeys=known_inchikeys,
            known_canonical_smiles=known_canonical_smiles,
        )
    if not isinstance(candidate, Mapping):
        missing = list(CHANNEL_EVIDENCE_MISSING_CODES)
        return {
            "accepted": False,
            "leakage_free": False,
            "status": "FAIL_CLOSED",
            "failure_codes": ["invalid_candidate_record"] + missing,
            "rejection_codes": ["invalid_candidate_record"] + missing,
            "reasons": ["candidate record is not a mapping"],
            "channels": {},
            "channel_results": {},
            "missing_evidence_channels": [1, 2, 3, 4, 5],
            "fail_closed_state": "UNKNOWN",
        }
    failures: list[str] = []
    reasons: list[str] = []
    channel_results: dict[str, dict[str, Any]] = {}

    def add(code: str, reason: str) -> None:
        if code not in failures:
            failures.append(code)
            reasons.append(reason)

    def add_codes(codes: list[str], label: str) -> None:
        for code in codes:
            add(code, f"{label}: {code}")

    # Explicit exclusion sets / forbidden tokens.
    for code in _explicit_exclusion_codes(candidate):
        add(code, f"explicit exclusion: {code}")

    # ------------------------------------------------------------------
    # Channel 1: exact duplicates and ligand similarity.
    # ------------------------------------------------------------------
    ch1_codes: list[str] = []
    ch1_nested_keys = (
        CHANNEL_1_CANONICAL,
        CHANNEL_1_EXACT_DUPLICATES,
        "channel_1",
    )
    ch1_nohit = _no_hit_state(candidate, 1, ch1_nested_keys)
    if ch1_nohit["has_invalid"]:
        ch1_codes.append("channel_1_no_hit_invalid_fail_closed")
    if ch1_nohit["has_conflict"]:
        ch1_codes.append(_no_hit_conflict_code(1))
    ch1_conflicting_duplicate_metric = False
    pdb_set = (
        {str(x).strip().upper() for x in known_pdb_ids}
        if known_pdb_ids is not None
        else set()
    )
    inchi_set = (
        {str(x).strip().upper() for x in known_inchikeys}
        if known_inchikeys is not None
        else set()
    )
    smiles_set = (
        {str(x) for x in known_canonical_smiles}
        if known_canonical_smiles is not None
        else set()
    )
    pdb_flag_entries = _metric_values_in(
        candidate,
        ch1_nested_keys,
        (
            "exact_pdb_id_duplicate",
            "pdb_id_duplicate",
            "known_pdb_id_match",
            "exact_pdb_overlap",
        ),
    )
    inchikey_flag_entries = _metric_values_in(
        candidate,
        ch1_nested_keys,
        (
            "exact_inchikey_duplicate",
            "inchikey_duplicate",
            "exact_inchi_key_overlap",
            "exact_inchikey_overlap",
        ),
    )
    smiles_flag_entries = _metric_values_in(
        candidate,
        ch1_nested_keys,
        (
            "exact_smiles_duplicate",
            "canonical_smiles_duplicate",
            "smiles_duplicate",
            "exact_smiles_overlap",
        ),
    )
    pdb_id_entries = _metric_values_in(
        candidate, ch1_nested_keys, ("pdb_id", "pdb", "structure_id")
    )
    inchikey_entries = _metric_values_in(
        candidate, ch1_nested_keys, ("inchikey", "inchi_key")
    )
    smiles_entries = _metric_values_in(
        candidate,
        ch1_nested_keys,
        ("canonical_smiles", "smiles", "ligand_canonical_smiles"),
    )
    pdb_id_normalized_entries = [
        (
            alias,
            value.strip().upper() if isinstance(value, str) else value,
        )
        for alias, value in pdb_id_entries
    ]
    inchikey_normalized_entries = [
        (
            alias,
            value.strip().upper() if isinstance(value, str) else value,
        )
        for alias, value in inchikey_entries
    ]
    for entries in (
        pdb_flag_entries,
        inchikey_flag_entries,
        smiles_flag_entries,
        pdb_id_normalized_entries,
        inchikey_normalized_entries,
        smiles_entries,
    ):
        if _entries_conflict(entries):
            ch1_conflicting_duplicate_metric = True
    if ch1_conflicting_duplicate_metric:
        ch1_codes.append(_metric_conflict_code(1))
    if any(
        type(value) is bool and value is True
        for _, value in pdb_flag_entries
    ) or any(
        isinstance(value, str) and value in pdb_set
        for _, value in pdb_id_normalized_entries
    ):
        ch1_codes.append("exact_pdb_id_duplicate")
    if any(
        type(value) is bool and value is True
        for _, value in inchikey_flag_entries
    ) or any(
        isinstance(value, str) and value in inchi_set
        for _, value in inchikey_normalized_entries
    ):
        ch1_codes.append("exact_inchikey_duplicate")
    if any(
        type(value) is bool and value is True
        for _, value in smiles_flag_entries
    ) or any(
        isinstance(value, str) and value in smiles_set
        for _, value in smiles_entries
    ):
        ch1_codes.append("exact_canonical_smiles_duplicate")
    tanimoto_entries = _metric_values_in(
        candidate,
        ch1_nested_keys,
        (
            "ligand_ecfp4_tanimoto",
            "ecfp4_tanimoto",
            "ligand_ligand_ecfp4_tanimoto",
            "max_ligand_ecfp4_tanimoto",
            "tanimoto",
        ),
    )
    if _entries_conflict(tanimoto_entries):
        ch1_conflicting_duplicate_metric = True
        ch1_codes.append(_metric_conflict_code(1))
    tanimoto: float | None = None
    ch1_metric_violation = False
    for alias, value in tanimoto_entries:
        if not _is_finite_number(value) or not (0.0 <= float(value) <= 1.0):
            ch1_codes.append("ligand_ecfp4_tanimoto_invalid_fail_closed")
            ch1_metric_violation = True
        else:
            if tanimoto is None:
                tanimoto = float(value)
            if float(value) >= LIGAND_ECFP4_TANIMOTO_REJECT_GE:
                if "ligand_ecfp4_tanimoto_ge_0_85" not in ch1_codes:
                    ch1_codes.append("ligand_ecfp4_tanimoto_ge_0_85")
                ch1_metric_violation = True
    ch1_metric_present = len(tanimoto_entries) > 0
    if ch1_nohit["valid_true"] and ch1_metric_violation:
        ch1_codes.append("channel_1_no_hit_conflicts_with_hit_metric_fail_closed")
    if not ch1_metric_present and not ch1_nohit["valid_true"]:
        ch1_codes.append("channel_1_evidence_missing_fail_closed")
    channel_results[CHANNEL_1_EXACT_DUPLICATES] = {
        "triggered": bool(ch1_codes),
        "failure_codes": ch1_codes,
        "ligand_ecfp4_tanimoto": tanimoto,
        "threshold_reject_ge": LIGAND_ECFP4_TANIMOTO_REJECT_GE,
        "metric_evidence_present": ch1_metric_present,
        "no_hit": ch1_nohit["valid_true"],
        "no_hit_supplied": ch1_nohit["supplied"],
        "evidence_missing": "channel_1_evidence_missing_fail_closed" in ch1_codes,
        "conflicting_duplicate_metric": ch1_conflicting_duplicate_metric,
    }
    channel_results[CHANNEL_1_CANONICAL] = channel_results[
        CHANNEL_1_EXACT_DUPLICATES
    ]
    add_codes(ch1_codes, "channel 1")

    # ------------------------------------------------------------------
    # Channel 2: full-chain paired global alignment.
    # ------------------------------------------------------------------
    ch2_codes: list[str] = []
    ch2_nested_keys = (
        CHANNEL_2_CANONICAL,
        CHANNEL_2_FULL_CHAIN_PAIRED_GLOBAL,
        "channel_2",
    )
    ch2_nohit = _no_hit_state(candidate, 2, ch2_nested_keys)
    if ch2_nohit["has_invalid"]:
        ch2_codes.append("channel_2_no_hit_invalid_fail_closed")
    if ch2_nohit["has_conflict"]:
        ch2_codes.append(_no_hit_conflict_code(2))
    ch2_fields = {
        "P": ("P", "p", "paired_identical_residues"),
        "A": ("A", "a", "aligned_length_a", "paired_global_A"),
        "B": ("B", "b", "aligned_length_b", "paired_global_B"),
        "I": ("I", "i", "identical_residues", "paired_global_I"),
    }
    ch2_entries: dict[str, list[tuple[str, Any]]] = {}
    for field, aliases in ch2_fields.items():
        ch2_entries[field] = _metric_values_in(
            candidate, ch2_nested_keys, aliases
        )
    ch2_any = any(len(entries) > 0 for entries in ch2_entries.values())
    ch2_complete = all(len(entries) > 0 for entries in ch2_entries.values())
    ch2_conflicting_duplicate_metric = False
    for field, entries in ch2_entries.items():
        if _entries_conflict(entries):
            ch2_conflicting_duplicate_metric = True
    if ch2_conflicting_duplicate_metric:
        ch2_codes.append(_metric_conflict_code(2))
    p_metrics: dict[str, Any] = {}
    p_metric_values_by_field: dict[str, list[int]] = {}
    ch2_valid_values: dict[str, list[int]] = {field: [] for field in ch2_fields}
    ch2_metric_violation = False
    for field, entries in ch2_entries.items():
        for _, value in entries:
            if not _is_int(value) or value < 0:
                if "channel_2_non_finite_or_invalid_metric" not in ch2_codes:
                    ch2_codes.append("channel_2_non_finite_or_invalid_metric")
                ch2_metric_violation = True
            else:
                int_value = int(value)
                if int_value not in ch2_valid_values[field]:
                    ch2_valid_values[field].append(int_value)
    if all(ch2_valid_values[field] for field in ch2_fields):
        p_metric_values_by_field = {
            field: sorted(values) for field, values in ch2_valid_values.items()
        }
        p_metrics = {
            field: p_metric_values_by_field[field][0]
            for field in ("P", "A", "B", "I")
        }
        for P, A, B, I in itertools.product(
            p_metric_values_by_field["P"],
            p_metric_values_by_field["A"],
            p_metric_values_by_field["B"],
            p_metric_values_by_field["I"],
        ):
            if A <= 0 or B <= 0 or P <= 0:
                if (
                    "channel_2_zero_or_negative_denominator"
                    not in ch2_codes
                ):
                    ch2_codes.append(
                        "channel_2_zero_or_negative_denominator"
                    )
                ch2_metric_violation = True
            elif (
                P >= FULL_CHAIN_P_MIN
                and 10 * P >= 8 * A
                and 10 * P >= 8 * B
                and 10 * I >= 3 * P
            ):
                if (
                    "full_chain_paired_global_leakage_ge_threshold"
                    not in ch2_codes
                ):
                    ch2_codes.append(
                        "full_chain_paired_global_leakage_ge_threshold"
                    )
                ch2_metric_violation = True
    if not ch2_complete and ch2_any:
        if "channel_2_metrics_missing_fail_closed" not in ch2_codes:
            ch2_codes.append("channel_2_metrics_missing_fail_closed")
    if ch2_nohit["valid_true"] and ch2_metric_violation:
        if (
            "channel_2_no_hit_conflicts_with_hit_metric_fail_closed"
            not in ch2_codes
        ):
            ch2_codes.append(
                "channel_2_no_hit_conflicts_with_hit_metric_fail_closed"
            )
    if not ch2_complete and not ch2_nohit["valid_true"]:
        if "channel_2_evidence_missing_fail_closed" not in ch2_codes:
            ch2_codes.append("channel_2_evidence_missing_fail_closed")
    elif ch2_any and not ch2_complete:
        if "channel_2_evidence_missing_fail_closed" not in ch2_codes:
            ch2_codes.append("channel_2_evidence_missing_fail_closed")
    channel_results[CHANNEL_2_FULL_CHAIN_PAIRED_GLOBAL] = {
        "triggered": bool(ch2_codes),
        "failure_codes": ch2_codes,
        "metrics": p_metrics,
        "metric_values_by_field": p_metric_values_by_field,
        "thresholds": {
            "P_min": FULL_CHAIN_P_MIN,
            "P_over_A_min": FULL_CHAIN_PA_MIN,
            "P_over_B_min": FULL_CHAIN_PB_MIN,
            "I_over_P_min": FULL_CHAIN_IP_MIN,
        },
        "metric_evidence_present": ch2_complete,
        "no_hit": ch2_nohit["valid_true"],
        "no_hit_supplied": ch2_nohit["supplied"],
        "evidence_missing": "channel_2_evidence_missing_fail_closed" in ch2_codes,
        "conflicting_duplicate_metric": ch2_conflicting_duplicate_metric,
    }
    channel_results[CHANNEL_2_CANONICAL] = channel_results[
        CHANNEL_2_FULL_CHAIN_PAIRED_GLOBAL
    ]
    add_codes(ch2_codes, "channel 2")

    # ------------------------------------------------------------------
    # Channel 3: local domain alignment (new mandatory schema) plus the
    # legacy MMseqs2 Span B compatibility rule and code.
    # ------------------------------------------------------------------
    ch3_codes: list[str] = []
    ch3_nested_keys = (
        CHANNEL_3_LOCAL_DOMAIN_ALIGNMENT,
        "local_domain_alignment",
        CHANNEL_3_MMSEQS2_SPAN_B,
        "mmseqs2_span_b",
        "channel_3",
    )
    ch3_nohit = _no_hit_state(candidate, 3, ch3_nested_keys)
    if ch3_nohit["has_invalid"]:
        ch3_codes.append("channel_3_no_hit_invalid_fail_closed")
    if ch3_nohit["has_conflict"]:
        ch3_codes.append(_no_hit_conflict_code(3))
    ch3_local_nested_keys = (
        CHANNEL_3_LOCAL_DOMAIN_ALIGNMENT,
        "local_domain_alignment",
        CHANNEL_3_MMSEQS2_SPAN_B,
        "mmseqs2_span_b",
        "channel_3",
    )
    explicit_local_identity_aliases = (
        "local_alignment_identity",
        "local_alignment_fident",
        "local_domain_identity",
        "local_domain_fident",
        "local_fident",
        "local_identity_fident",
        "local_sequence_identity",
        "local_alignment_identity_score",
        "local_domain_sequence_identity",
        "local_identity",
        "local_high_identity_fident",
    )
    explicit_local_length_aliases = (
        "local_alignment_length",
        "local_domain_length",
        "local_alignment_alnlen",
        "local_domain_alnlen",
        "local_alnlen",
        "local_length",
        "local_alignment_len",
        "aln_length",
        "local_high_identity_alnlen",
    )
    legacy_identity_aliases = (
        "fident",
        "mmseqs2_fident",
        "identity",
        "sequence_identity",
    )
    legacy_length_aliases = (
        "alnlen",
        "alignment_length",
        "alignment_len",
        "length",
    )
    explicit_id_entries = _metric_values_in(
        candidate,
        ch3_local_nested_keys,
        explicit_local_identity_aliases,
    )
    explicit_len_entries = _metric_values_in(
        candidate,
        ch3_local_nested_keys,
        explicit_local_length_aliases,
    )
    legacy_identity_entries = _metric_values_in(
        candidate,
        ch3_local_nested_keys,
        legacy_identity_aliases,
    )
    legacy_length_entries = _metric_values_in(
        candidate,
        ch3_local_nested_keys,
        legacy_length_aliases,
    )
    mm_f_entries = _metric_values_in(
        candidate,
        ch3_nested_keys,
        ("fident", "mmseqs2_fident"),
    )
    mm_q_entries = _metric_values_in(
        candidate,
        ch3_nested_keys,
        ("qcov", "query_span_coverage", "mmseqs2_qcov"),
    )
    mm_t_entries = _metric_values_in(
        candidate,
        ch3_nested_keys,
        ("tcov", "target_span_coverage", "mmseqs2_tcov"),
    )
    # Conflict checks are strictly within each logical group. Explicit local
    # domain metrics and legacy MMseqs2/generic metrics are distinct results
    # and must never be compared against each other as duplicates.
    ch3_conflicting_duplicate_metric = False
    for entries in (
        explicit_id_entries,
        explicit_len_entries,
        legacy_identity_entries,
        legacy_length_entries,
        mm_q_entries,
        mm_t_entries,
    ):
        if _entries_conflict(entries):
            ch3_conflicting_duplicate_metric = True
    if ch3_conflicting_duplicate_metric:
        ch3_codes.append(_metric_conflict_code(3))
    ch3_metric_violation = False
    valid_explicit_identity: list[float] = []
    valid_explicit_length: list[float] = []
    valid_legacy_identity: list[float] = []
    valid_legacy_length: list[float] = []
    for entries, target, is_identity in (
        (explicit_id_entries, valid_explicit_identity, True),
        (explicit_len_entries, valid_explicit_length, False),
        (legacy_identity_entries, valid_legacy_identity, True),
        (legacy_length_entries, valid_legacy_length, False),
    ):
        for _, value in entries:
            if is_identity:
                if not _is_finite_number(value) or not (
                    0.0 <= float(value) <= 1.0
                ):
                    if "channel_3_invalid_metric_fail_closed" not in ch3_codes:
                        ch3_codes.append("channel_3_invalid_metric_fail_closed")
                    ch3_metric_violation = True
                else:
                    target.append(float(value))
            else:
                if not _is_finite_number(value) or float(value) < 0.0:
                    if "channel_3_invalid_metric_fail_closed" not in ch3_codes:
                        ch3_codes.append("channel_3_invalid_metric_fail_closed")
                    ch3_metric_violation = True
                else:
                    target.append(float(value))
    explicit_any = bool(explicit_id_entries or explicit_len_entries)
    explicit_complete = bool(explicit_id_entries and explicit_len_entries)
    legacy_any = bool(legacy_identity_entries or legacy_length_entries)
    legacy_complete = bool(legacy_identity_entries and legacy_length_entries)
    if explicit_any:
        ch3_evidence_complete = explicit_complete
        ch3_evidence_source = "explicit_local_domain"
    else:
        ch3_evidence_complete = legacy_complete
        ch3_evidence_source = "legacy_local_fallback"
    ch3_local_any = explicit_any or legacy_any
    # Explicit local-domain alignment threshold.
    if valid_explicit_identity and valid_explicit_length and any(
        identity >= LOCAL_DOMAIN_IDENTITY_MIN
        and length >= LOCAL_ALNLEN_MIN
        for identity in valid_explicit_identity
        for length in valid_explicit_length
    ):
        if "local_domain_alignment_leakage_ge_threshold" not in ch3_codes:
            ch3_codes.append("local_domain_alignment_leakage_ge_threshold")
        if "local_high_identity_domain_leakage_ge_threshold" not in ch3_codes:
            ch3_codes.append("local_high_identity_domain_leakage_ge_threshold")
        ch3_metric_violation = True
    # Legacy local fallback threshold (evaluated when legacy metrics are
    # present, independently of explicit local-domain results).
    if valid_legacy_identity and valid_legacy_length and any(
        identity >= LOCAL_FIDENT_MIN and length >= LOCAL_ALNLEN_MIN
        for identity in valid_legacy_identity
        for length in valid_legacy_length
    ):
        if "local_domain_alignment_leakage_ge_threshold" not in ch3_codes:
            ch3_codes.append("local_domain_alignment_leakage_ge_threshold")
        if "local_high_identity_domain_leakage_ge_threshold" not in ch3_codes:
            ch3_codes.append("local_high_identity_domain_leakage_ge_threshold")
        ch3_metric_violation = True
    # Legacy MMseqs2 Span B rule (preserved for backward compatibility).
    fident = mm_f_entries[0][1] if mm_f_entries else None
    qcov = mm_q_entries[0][1] if mm_q_entries else None
    tcov = mm_t_entries[0][1] if mm_t_entries else None
    mm_nested_present = any(
        isinstance(candidate.get(key), Mapping)
        for key in (CHANNEL_3_MMSEQS2_SPAN_B, "mmseqs2_span_b")
    )
    mm_legacy_active = bool(
        mm_q_entries
        or mm_t_entries
        or (mm_f_entries and mm_nested_present)
    )
    if mm_legacy_active:
        if not (mm_f_entries and mm_q_entries and mm_t_entries):
            ch3_codes.append("channel_3_metrics_missing_fail_closed")
        else:
            valid_mm_f: list[float] = []
            valid_mm_q: list[float] = []
            valid_mm_t: list[float] = []
            for entries, target in (
                (mm_f_entries, valid_mm_f),
                (mm_q_entries, valid_mm_q),
                (mm_t_entries, valid_mm_t),
            ):
                for _, value in entries:
                    if not _is_finite_number(value) or not (
                        0.0 <= float(value) <= 1.0
                    ):
                        if (
                            "channel_3_invalid_metric_fail_closed"
                            not in ch3_codes
                        ):
                            ch3_codes.append(
                                "channel_3_invalid_metric_fail_closed"
                            )
                        ch3_metric_violation = True
                    else:
                        target.append(float(value))
            if valid_mm_f and valid_mm_q and valid_mm_t:
                for mf, mq, mt in itertools.product(
                    valid_mm_f, valid_mm_q, valid_mm_t
                ):
                    if mf >= MMSEQS2_FIDENT_MIN and min(
                        mq, mt
                    ) >= MMSEQS2_COVERAGE_MIN:
                        if (
                            "mmseqs2_span_b_leakage_ge_threshold"
                            not in ch3_codes
                        ):
                            ch3_codes.append(
                                "mmseqs2_span_b_leakage_ge_threshold"
                            )
                        ch3_metric_violation = True
    if (
        ch3_nohit["valid_true"]
        and ch3_evidence_complete
        and ch3_metric_violation
    ):
        if (
            "channel_3_no_hit_conflicts_with_hit_metric_fail_closed"
            not in ch3_codes
        ):
            ch3_codes.append(
                "channel_3_no_hit_conflicts_with_hit_metric_fail_closed"
            )
    if not ch3_evidence_complete:
        if ch3_local_any:
            if "channel_3_metrics_missing_fail_closed" not in ch3_codes:
                ch3_codes.append("channel_3_metrics_missing_fail_closed")
        if not ch3_nohit["valid_true"] or ch3_local_any:
            if "channel_3_evidence_missing_fail_closed" not in ch3_codes:
                ch3_codes.append("channel_3_evidence_missing_fail_closed")
    channel_results[CHANNEL_3_LOCAL_DOMAIN_ALIGNMENT] = {
        "triggered": bool(ch3_codes),
        "failure_codes": ch3_codes,
        "metrics": {
            "explicit_local_identity": valid_explicit_identity[0]
            if valid_explicit_identity
            else None,
            "explicit_local_length": valid_explicit_length[0]
            if valid_explicit_length
            else None,
            "legacy_identity": valid_legacy_identity[0]
            if valid_legacy_identity
            else None,
            "legacy_length": valid_legacy_length[0]
            if valid_legacy_length
            else None,
            "local_alignment_identity": (
                valid_explicit_identity[0]
                if valid_explicit_identity
                else valid_legacy_identity[0]
                if valid_legacy_identity
                else None
            ),
            "local_alignment_length": (
                valid_explicit_length[0]
                if valid_explicit_length
                else valid_legacy_length[0]
                if valid_legacy_length
                else None
            ),
            "fident": float(fident) if _is_finite_number(fident) else None,
            "qcov": float(qcov) if _is_finite_number(qcov) else None,
            "tcov": float(tcov) if _is_finite_number(tcov) else None,
        },
        "thresholds": {
            "local_identity_min": LOCAL_DOMAIN_IDENTITY_MIN,
            "local_alnlen_min": LOCAL_ALNLEN_MIN,
            "legacy_local_identity_min": LOCAL_FIDENT_MIN,
            "fident_min": MMSEQS2_FIDENT_MIN,
            "min_coverage_min": MMSEQS2_COVERAGE_MIN,
        },
        "metric_evidence_present": ch3_evidence_complete,
        "evidence_source": ch3_evidence_source,
        "explicit_local_evidence_present": explicit_complete,
        "legacy_local_evidence_present": legacy_complete,
        "no_hit": ch3_nohit["valid_true"],
        "no_hit_supplied": ch3_nohit["supplied"],
        "evidence_missing": "channel_3_evidence_missing_fail_closed" in ch3_codes,
        "conflicting_duplicate_metric": ch3_conflicting_duplicate_metric,
    }
    channel_results[CHANNEL_3_MMSEQS2_SPAN_B] = channel_results[
        CHANNEL_3_LOCAL_DOMAIN_ALIGNMENT
    ]
    add_codes(ch3_codes, "channel 3")

    # ------------------------------------------------------------------
    # Channel 4: binding-pocket similarity (new mandatory schema) plus
    # the legacy binding-site gapped identity compatibility rule.
    # ------------------------------------------------------------------
    ch4_codes: list[str] = []
    ch4_nested_keys = (
        CHANNEL_4_POCKET_SIMILARITY,
        CHANNEL_4_LOCAL_HIGH_IDENTITY,
        "pocket_similarity",
        "local_high_identity_domain",
        "channel_4",
    )
    ch4_nohit = _no_hit_state(candidate, 4, ch4_nested_keys)
    if ch4_nohit["has_invalid"]:
        ch4_codes.append("channel_4_no_hit_invalid_fail_closed")
    if ch4_nohit["has_conflict"]:
        ch4_codes.append(_no_hit_conflict_code(4))
    pocket_entries = _metric_values_in(
        candidate,
        ch4_nested_keys,
        (
            "pocket_similarity",
            "pocket_identity",
            "pocket_similarity_score",
            "binding_pocket_similarity",
            "binding_pocket_identity",
            "binding_site_similarity",
            "binding_site_identity",
            "binding_pocket_score",
            "pocket_identity_score",
            "pocket_similarity_ratio",
            "pocket_tanimoto",
            "pocket_fident",
            "pocket_similarity_max",
            "binding_site_pocket_similarity",
            "pocket_similarity_value",
            "pocket_score",
            "similarity",
            "identity",
            "score",
        ),
    )
    ch4_conflicting_duplicate_metric = _entries_conflict(pocket_entries)
    if ch4_conflicting_duplicate_metric:
        ch4_codes.append(_metric_conflict_code(4))
    ch4_metric_violation = False
    valid_pocket_vals: list[float] = []
    for _, value in pocket_entries:
        if not _is_finite_number(value) or not (0.0 <= float(value) <= 1.0):
            ch4_codes.append("channel_4_invalid_metric_fail_closed")
            ch4_metric_violation = True
        else:
            valid_pocket_vals.append(float(value))
            if float(value) >= POCKET_SIMILARITY_REJECT_GE:
                if "pocket_similarity_leakage_ge_threshold" not in ch4_codes:
                    ch4_codes.append("pocket_similarity_leakage_ge_threshold")
                ch4_metric_violation = True
    if ch4_nohit["valid_true"] and ch4_metric_violation:
        if (
            "channel_4_no_hit_conflicts_with_hit_metric_fail_closed"
            not in ch4_codes
        ):
            ch4_codes.append(
                "channel_4_no_hit_conflicts_with_hit_metric_fail_closed"
            )
    if not pocket_entries and not ch4_nohit["valid_true"]:
        ch4_codes.append("channel_4_evidence_missing_fail_closed")
    # Legacy binding-site gapped identity rule/codes.
    bs_entries = _metric_values_in(
        candidate,
        (
            CHANNEL_5_BINDING_SITE_GAPPED,
            "binding_site_gapped_identity",
            "channel_5",
        ),
        (
            "binding_site_gapped_identity",
            "binding_site_gapped",
            "gapped_identity",
            "identity",
        ),
    )
    bs_identity = bs_entries[0][1] if bs_entries else None
    legacy_bs_codes: list[str] = []
    if _entries_conflict(bs_entries):
        legacy_bs_codes.append(_metric_conflict_code(5))
    if bs_entries:
        for _, bs_value in bs_entries:
            if not _is_finite_number(bs_value) or not (
                0.0 <= float(bs_value) <= 1.0
            ):
                if (
                    "channel_5_invalid_metric_fail_closed"
                    not in legacy_bs_codes
                ):
                    legacy_bs_codes.append(
                        "channel_5_invalid_metric_fail_closed"
                    )
            elif float(bs_value) >= BINDING_SITE_GAPPED_IDENTITY_MIN:
                if (
                    "binding_site_gapped_identity_ge_threshold"
                    not in legacy_bs_codes
                ):
                    legacy_bs_codes.append(
                        "binding_site_gapped_identity_ge_threshold"
                    )
    channel_results[CHANNEL_4_POCKET_SIMILARITY] = {
        "triggered": bool(ch4_codes),
        "failure_codes": ch4_codes,
        "metrics": {
            "pocket_similarity": valid_pocket_vals[0]
            if valid_pocket_vals
            else None
        },
        "thresholds": {"pocket_similarity_reject_ge": POCKET_SIMILARITY_REJECT_GE},
        "metric_evidence_present": bool(pocket_entries),
        "no_hit": ch4_nohit["valid_true"],
        "no_hit_supplied": ch4_nohit["supplied"],
        "evidence_missing": "channel_4_evidence_missing_fail_closed" in ch4_codes,
        "conflicting_duplicate_metric": ch4_conflicting_duplicate_metric,
    }
    channel_results[CHANNEL_4_LOCAL_HIGH_IDENTITY] = channel_results[
        CHANNEL_4_POCKET_SIMILARITY
    ]
    add_codes(ch4_codes, "channel 4")

    # ------------------------------------------------------------------
    # Channel 5: structure TM-score (new mandatory schema) plus legacy
    # binding-site gapped identity compatibility codes.
    # ------------------------------------------------------------------
    ch5_codes: list[str] = []
    ch5_nested_keys = (
        CHANNEL_5_STRUCTURE_TM_SCORE,
        CHANNEL_5_BINDING_SITE_GAPPED,
        "structure_tm_score",
        "binding_site_gapped_identity",
        "channel_5",
    )
    ch5_nohit = _no_hit_state(candidate, 5, ch5_nested_keys)
    if ch5_nohit["has_invalid"]:
        ch5_codes.append("channel_5_no_hit_invalid_fail_closed")
    if ch5_nohit["has_conflict"]:
        ch5_codes.append(_no_hit_conflict_code(5))
    tm_entries = _metric_values_in(
        candidate,
        ch5_nested_keys,
        (
            "tm_score",
            "structure_tm_score",
            "structural_tm_score",
            "max_tm_score",
            "tm_score_max",
            "tm_score_value",
            "structure_tm",
            "tm_score_global",
            "max_tm",
            "tmscore",
            "tm",
            "score",
            "value",
        ),
    )
    ch5_conflicting_duplicate_metric = _entries_conflict(tm_entries)
    if ch5_conflicting_duplicate_metric:
        ch5_codes.append(_metric_conflict_code(5))
    ch5_metric_violation = False
    valid_tm_vals: list[float] = []
    for _, value in tm_entries:
        if not _is_finite_number(value) or not (0.0 <= float(value) <= 1.0):
            ch5_codes.append("channel_5_invalid_metric_fail_closed")
            ch5_metric_violation = True
        else:
            valid_tm_vals.append(float(value))
            if float(value) >= TM_SCORE_REJECT_GE:
                if "structure_tm_score_leakage_ge_threshold" not in ch5_codes:
                    ch5_codes.append("structure_tm_score_leakage_ge_threshold")
                ch5_metric_violation = True
    if ch5_nohit["valid_true"] and ch5_metric_violation:
        if (
            "channel_5_no_hit_conflicts_with_hit_metric_fail_closed"
            not in ch5_codes
        ):
            ch5_codes.append(
                "channel_5_no_hit_conflicts_with_hit_metric_fail_closed"
            )
    if not tm_entries and not ch5_nohit["valid_true"]:
        ch5_codes.append("channel_5_evidence_missing_fail_closed")
    ch5_codes.extend(legacy_bs_codes)
    channel_results[CHANNEL_5_STRUCTURE_TM_SCORE] = {
        "triggered": bool(ch5_codes),
        "failure_codes": ch5_codes,
        "tm_score": valid_tm_vals[0] if valid_tm_vals else None,
        "binding_site_gapped_identity": float(bs_identity)
        if _is_finite_number(bs_identity)
        else None,
        "thresholds": {
            "tm_score_reject_ge": TM_SCORE_REJECT_GE,
            "binding_site_gapped_identity_min": BINDING_SITE_GAPPED_IDENTITY_MIN,
        },
        "metric_evidence_present": bool(tm_entries),
        "no_hit": ch5_nohit["valid_true"],
        "no_hit_supplied": ch5_nohit["supplied"],
        "evidence_missing": "channel_5_evidence_missing_fail_closed" in ch5_codes,
        "conflicting_duplicate_metric": ch5_conflicting_duplicate_metric,
    }
    channel_results[CHANNEL_5_BINDING_SITE_GAPPED] = channel_results[
        CHANNEL_5_STRUCTURE_TM_SCORE
    ]
    add_codes(ch5_codes, "channel 5")

    failures = sorted(dict.fromkeys(failures))
    accepted = len(failures) == 0
    missing_evidence_channels = [
        index
        for index, code in enumerate(CHANNEL_EVIDENCE_MISSING_CODES, start=1)
        if code in failures
    ]
    channel_aliases = {
        "channel_1": channel_results[CHANNEL_1_EXACT_DUPLICATES],
        "channel_2": channel_results[CHANNEL_2_FULL_CHAIN_PAIRED_GLOBAL],
        "channel_3": channel_results[CHANNEL_3_LOCAL_DOMAIN_ALIGNMENT],
        "channel_4": channel_results[CHANNEL_4_POCKET_SIMILARITY],
        "channel_5": channel_results[CHANNEL_5_STRUCTURE_TM_SCORE],
    }
    return {
        "accepted": accepted,
        "leakage_free": accepted,
        "status": "LEAKAGE_FREE" if accepted else "FAIL_CLOSED",
        "failure_codes": failures,
        "rejection_codes": list(failures),
        "reasons": reasons,
        "fail_closed_state": "ACCEPTED_VALIDATED" if accepted else "UNKNOWN",
        "channels": channel_results,
        "channel_results": channel_results,
        **channel_aliases,
        "five_stage_checklist": list(CANONICAL_FIVE_STAGE_CHANNEL_NAMES),
        "legacy_channel_names": list(FIVE_STAGE_CHANNEL_NAMES),
        "channel_names": list(CANONICAL_FIVE_STAGE_CHANNEL_NAMES),
        "missing_evidence_channels": missing_evidence_channels,
        "all_channels_have_evidence": len(missing_evidence_channels) == 0,
    }


def _audit_five_channel_leakage_v239_r2(
    candidate: Mapping[str, Any],
    *,
    known_pdb_ids: Iterable[str] | None = None,
    known_inchikeys: Iterable[str] | None = None,
    known_canonical_smiles: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Explicit v2.3.9-r2 contract: v2.3.8 5 hard gates + mandatory TM-score stratification."""
    if not isinstance(candidate, Mapping):
        return {
            "accepted": False,
            "leakage_free": False,
            "primary_leakage_gate_passed": False,
            "structural_stratification_complete": False,
            "fold_novel_eligible": False,
            "structural_stratum": "UNKNOWN_INVALID_CANDIDATE",
            "status": "FAIL_CLOSED",
            "contract_version": CONTRACT_VERSION_V2_3_9_R2,
            "failure_codes": ["invalid_candidate_record", "structural_stratification_evidence_missing_fail_closed"],
            "rejection_codes": ["invalid_candidate_record", "structural_stratification_evidence_missing_fail_closed"],
            "reasons": ["candidate record is not a mapping"],
            "fail_closed_state": "UNKNOWN",
        }

    base = audit_five_channel_leakage(
        candidate,
        known_pdb_ids=known_pdb_ids,
        known_inchikeys=known_inchikeys,
        known_canonical_smiles=known_canonical_smiles,
        contract_version=CONTRACT_VERSION_V2_3_8_STRICT,
    )
    hard_failures: list[str] = []
    reasons: list[str] = []

    tm_hard_only_codes = {
        "channel_5_evidence_missing_fail_closed",
        "structure_tm_score_leakage_ge_threshold",
        "channel_5_invalid_metric_fail_closed",
        "channel_5_no_hit_invalid_fail_closed",
        "channel_5_no_hit_conflicts_with_hit_metric_fail_closed",
        "channel_4_evidence_missing_fail_closed",
    }
    for code in base["failure_codes"]:
        if code not in tm_hard_only_codes:
            hard_failures.append(code)
            reasons.append(f"v2.3.8 hard gate failure: {code}")

    # Enforce v2.3.8 Channel 5 (3D binding-site gapped identity < 0.40) strictly
    bs_nested = (
        CHANNEL_5_BINDING_SITE_GAPPED,
        "binding_site_gapped_identity",
        "channel_5",
    )
    bs_nohit = _no_hit_state(candidate, 5, bs_nested)
    bs_entries = _metric_values_in(
        candidate,
        bs_nested,
        (
            "binding_site_gapped_identity",
            "binding_site_gapped",
            "gapped_identity",
            "identity",
        ),
    )
    bs_metric_bad = False
    for _, val in bs_entries:
        if not _is_finite_number(val) or not (0.0 <= float(val) <= 1.0):
            if "channel_5_binding_site_invalid_metric_fail_closed" not in hard_failures:
                hard_failures.append("channel_5_binding_site_invalid_metric_fail_closed")
                reasons.append("binding-site gapped identity is non-finite or out of [0,1]")
            bs_metric_bad = True
        elif float(val) >= BINDING_SITE_GAPPED_IDENTITY_MIN:
            if "binding_site_gapped_identity_ge_threshold" not in hard_failures:
                hard_failures.append("binding_site_gapped_identity_ge_threshold")
                reasons.append("binding-site gapped identity >= 0.40")
            bs_metric_bad = True
    if bs_nohit["has_invalid"]:
        hard_failures.append("channel_5_binding_site_no_hit_invalid_fail_closed")
        reasons.append("binding-site no_hit must be strict bool")
    if bs_nohit["valid_true"] and bs_metric_bad:
        hard_failures.append("channel_5_binding_site_no_hit_conflict_fail_closed")
        reasons.append("binding-site no_hit conflicts with violating metric")
    if not bs_entries and not bs_nohit["valid_true"]:
        hard_failures.append("channel_5_binding_site_evidence_missing_fail_closed")
        reasons.append("binding-site gapped identity evidence missing (neither measured nor verified no_hit)")

    # Mandatory structural stratification evaluation (Astra P0-05 strict hardening)
    strat = candidate.get("structural_stratification")
    strat_complete = False
    raw_fold_novel = False
    stratum = "UNKNOWN_MISSING"
    strat_summary: dict[str, Any] = {}
    _NUMERIC_STRAT_FIELDS = (
        "max_q_t_tmscore",
        "max_qtmscore",
        "max_ttmscore",
        "max_alntmscore_raw",
        "max_fident_any_hit",
    )

    if not isinstance(strat, Mapping):
        hard_failures.append("structural_stratification_evidence_missing_fail_closed")
        reasons.append("v2.3.9-r2 requires structural_stratification mapping")
    else:
        st = strat.get("status")
        if st not in STRUCTURAL_STRATIFICATION_STATUSES:
            hard_failures.append("structural_stratification_status_invalid_fail_closed")
            reasons.append(f"invalid structural_stratification status: {st!r}")
        else:
            ref_scope = strat.get("reference_scope")
            flag_3d = strat.get("fullchain_3d_fident_ge_0_30")
            scope_ok = _is_nonempty_str(ref_scope)
            flag_ok = isinstance(flag_3d, bool)
            if not scope_ok:
                hard_failures.append("structural_stratification_reference_scope_missing_fail_closed")
                reasons.append("structural_stratification.reference_scope must be non-empty string")
            if not flag_ok:
                hard_failures.append("structural_stratification_3d_fident_flag_missing_fail_closed")
                reasons.append("structural_stratification.fullchain_3d_fident_ge_0_30 must be explicit bool")
            elif flag_3d is True:
                hard_failures.append("structural_3d_fullchain_fident_ge_0_30_rejected")
                reasons.append("symmetric 3D-guided full-chain fident >= 0.30 rejected")

            if st == "MEASURED":
                metric_errors = False
                if strat.get("search_executed") is False:
                    hard_failures.append("structural_stratification_measured_search_not_executed_fail_closed")
                    reasons.append("MEASURED structural_stratification cannot have search_executed=False")
                    metric_errors = True
                parsed_nums: dict[str, float] = {}
                for field in _NUMERIC_STRAT_FIELDS:
                    val = strat.get(field)
                    if not _is_finite_number(val) or float(val) < 0.0:
                        metric_errors = True
                    else:
                        fval = float(val)
                        if field == "max_fident_any_hit" and fval > 1.0:
                            metric_errors = True
                        parsed_nums[field] = fval
                if not metric_errors:
                    # Mathematical consistency: max_h max(q_h, t_h) == max(max_h q_h, max_h t_h)
                    # Reject BOTH >1e-4 divergence AND any boundary-crossing discrepancy across TM_SCORE_REJECT_GE (0.50).
                    expected_mqt = max(parsed_nums["max_qtmscore"], parsed_nums["max_ttmscore"])
                    submitted_mqt = parsed_nums["max_q_t_tmscore"]
                    if (
                        abs(submitted_mqt - expected_mqt) > 1e-4
                        or (submitted_mqt < TM_SCORE_REJECT_GE) != (expected_mqt < TM_SCORE_REJECT_GE)
                    ):
                        hard_failures.append("structural_stratification_inconsistent_max_qt_fail_closed")
                        reasons.append("max_q_t_tmscore inconsistent with max(max_qtmscore, max_ttmscore)")
                        metric_errors = True
                if metric_errors:
                    if (
                        "structural_stratification_inconsistent_max_qt_fail_closed" not in hard_failures
                        and "structural_stratification_measured_search_not_executed_fail_closed" not in hard_failures
                    ):
                        hard_failures.append("structural_stratification_invalid_or_missing_metric_fail_closed")
                        reasons.append("MEASURED structural_stratification requires all 5 finite non-negative independent metrics")
                elif scope_ok and flag_ok:
                    strat_complete = True
                    # Classify strictly from independently reconstructed max(max_qtmscore, max_ttmscore)
                    raw_fold_novel = expected_mqt < TM_SCORE_REJECT_GE
                    stratum = (
                        "STRICT_LOW_STRUCTURAL_SIMILARITY_LT_0_50"
                        if raw_fold_novel
                        else "STRUCTURALLY_RELATED_GE_0_50"
                    )
                    strat_summary = {
                        "status": "MEASURED",
                        **parsed_nums,
                        "reconstructed_max_q_t_tmscore": expected_mqt,
                        "reference_scope": ref_scope,
                        "fullchain_3d_fident_ge_0_30": flag_3d,
                        "fold_novel_threshold": TM_SCORE_REJECT_GE,
                    }
            elif st == "NO_HIT":
                no_hit_err = False
                if strat.get("search_executed") is not True:
                    hard_failures.append("structural_stratification_no_hit_unverified_fail_closed")
                    reasons.append("NO_HIT structural_stratification requires search_executed=True")
                    no_hit_err = True
                if any(field not in strat for field in _NUMERIC_STRAT_FIELDS):
                    hard_failures.append("structural_stratification_no_hit_missing_metric_key_fail_closed")
                    reasons.append("NO_HIT structural_stratification requires all 5 numeric metric keys explicitly present as None")
                    no_hit_err = True
                elif any(strat.get(field) is not None for field in _NUMERIC_STRAT_FIELDS):
                    hard_failures.append("structural_stratification_no_hit_metric_conflict_fail_closed")
                    reasons.append("NO_HIT structural_stratification must have all 5 numeric metrics as None")
                    no_hit_err = True
                if not no_hit_err and scope_ok and flag_ok:
                    strat_complete = True
                    raw_fold_novel = False
                    stratum = "UNKNOWN_NO_HIT"
                    strat_summary = {
                        "status": "NO_HIT",
                        "search_executed": True,
                        **{field: None for field in _NUMERIC_STRAT_FIELDS},
                        "reference_scope": ref_scope,
                        "fullchain_3d_fident_ge_0_30": flag_3d,
                        "fold_novel_threshold": TM_SCORE_REJECT_GE,
                    }
            else:
                hard_failures.append("structural_stratification_incomplete_fail_closed")
                reasons.append(f"structural stratification incomplete: {st}")
                strat_complete = False
                raw_fold_novel = False
                stratum = f"UNKNOWN_{st}"
                strat_summary = {"status": st, **{field: None for field in _NUMERIC_STRAT_FIELDS}}

    hard_failures = sorted(dict.fromkeys(hard_failures))
    primary_passed = len(hard_failures) == 0 and strat_complete
    # Coupling invariant (Astra P0-05): fold_novel_eligible MUST be False if primary hard gate failed!
    fold_novel_eligible = bool(primary_passed and raw_fold_novel)
    return {
        "accepted": primary_passed,
        "leakage_free": primary_passed,
        "primary_leakage_gate_passed": primary_passed,
        "structural_stratification_complete": strat_complete,
        "fold_novel_eligible": fold_novel_eligible,
        "structural_stratum": stratum,
        "structural_stratification": strat_summary,
        "status": "LEAKAGE_FREE_PRIMARY_STRATIFIED" if primary_passed else "FAIL_CLOSED",
        "contract_version": CONTRACT_VERSION_V2_3_9_R2,
        "failure_codes": hard_failures,
        "rejection_codes": list(hard_failures),
        "reasons": reasons,
        "fail_closed_state": "ACCEPTED_VALIDATED" if primary_passed else "UNKNOWN",
        "channels": base["channels"],
        "channel_results": base["channel_results"],
        "five_stage_checklist": list(FIVE_STAGE_CHANNEL_NAMES),
        "legacy_channel_names": list(FIVE_STAGE_CHANNEL_NAMES),
        "channel_names": list(FIVE_STAGE_CHANNEL_NAMES),
        "all_channels_have_evidence": primary_passed,
    }


def _normalize_node(item: Any) -> str | int:
    if isinstance(item, Mapping):
        for key in ("candidate_id", "cluster_id", "id", "node_id"):
            value = item.get(key)
            if isinstance(value, (str, int)) and not isinstance(value, bool):
                return value
        raise AuditInputError("node mapping missing string/int identifier")
    if isinstance(item, (str, int)) and not isinstance(item, bool):
        return item
    raise AuditInputError("node identifier must be str or int")


class _UnionFind:
    def __init__(self, nodes: Iterable[Any]) -> None:
        self.parent = {node: node for node in nodes}

    def find(self, node: Any) -> Any:
        root = node
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[node] != node:
            nxt = self.parent[node]
            self.parent[node] = root
            node = nxt
        return root

    def union(self, a: Any, b: Any) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if str(ra) <= str(rb):
            self.parent[rb] = ra
        else:
            self.parent[ra] = rb


def compute_joint_reclustering_net_gain(
    existing_clusters: Sequence[Any],
    new_candidates: Sequence[Any],
    merge_edges: Sequence[Any] | None = None,
    *,
    edges: Sequence[Any] | None = None,
    target_clusters: int = TARGET_CLUSTERS,
    required_additional_clusters: int = REQUIRED_ADDITIONAL_CLUSTERS,
) -> dict[str, Any]:
    """Deterministically union-find joint reclustering of existing + new nodes."""
    if isinstance(existing_clusters, (str, bytes)) or not isinstance(
        existing_clusters, Sequence
    ):
        raise AuditInputError("existing_clusters must be a sequence")
    if isinstance(new_candidates, (str, bytes)) or not isinstance(
        new_candidates, Sequence
    ):
        raise AuditInputError("new_candidates must be a sequence")
    edge_list = merge_edges if merge_edges is not None else edges
    if edge_list is None:
        edge_list = ()
    if isinstance(edge_list, (str, bytes)) or not isinstance(edge_list, Sequence):
        raise AuditInputError("merge_edges must be a sequence")
    if not _is_int(target_clusters) or target_clusters < 1:
        raise AuditInputError("target_clusters must be positive int")
    existing_ids = [_normalize_node(item) for item in existing_clusters]
    new_ids = [_normalize_node(item) for item in new_candidates]
    if len(set(map(str, existing_ids))) != len(existing_ids):
        raise AuditInputError("duplicate existing cluster id")
    if len(set(map(str, new_ids))) != len(new_ids):
        raise AuditInputError("duplicate new candidate id")
    existing_set = set(map(str, existing_ids))
    if existing_set & set(map(str, new_ids)):
        raise AuditInputError("existing/new node id overlap")
    nodes = existing_ids + new_ids
    node_lookup = {str(node): node for node in nodes}
    uf = _UnionFind(nodes)
    normalized_edges: list[tuple[str, str]] = []
    for edge in edge_list:
        if isinstance(edge, Mapping):
            if "a" in edge and "b" in edge:
                a_raw, b_raw = edge["a"], edge["b"]
            elif "source" in edge and "target" in edge:
                a_raw, b_raw = edge["source"], edge["target"]
            elif "u" in edge and "v" in edge:
                a_raw, b_raw = edge["u"], edge["v"]
            else:
                raise AuditInputError("merge edge mapping missing endpoints")
        elif isinstance(edge, (list, tuple, set, frozenset)):
            if len(edge) != 2:
                raise AuditInputError("merge edge must contain exactly two endpoints")
            a_raw, b_raw = tuple(edge)
        else:
            raise AuditInputError("merge edge must be a pair")
        a_id, b_id = _normalize_node(a_raw), _normalize_node(b_raw)
        if str(a_id) not in node_lookup or str(b_id) not in node_lookup:
            raise AuditInputError("merge edge references unknown node")
        uf.union(node_lookup[str(a_id)], node_lookup[str(b_id)])
        normalized_edges.append(tuple(sorted((str(a_id), str(b_id)))))
    components: dict[Any, list[Any]] = {}
    for node in nodes:
        components.setdefault(uf.find(node), []).append(node)
    component_list = sorted(
        [sorted((str(n) for n in members)) for members in components.values()],
        key=lambda members: members[0],
    )
    existing_str = set(map(str, existing_ids))
    new_str = set(map(str, new_ids))
    existing_components_after = 0
    new_components_after = 0
    pure_new_components = 0
    absorbed_new: list[str] = []
    component_members: list[dict[str, Any]] = []
    for members in component_list:
        has_existing = any(m in existing_str for m in members)
        has_new = any(m in new_str for m in members)
        if has_existing:
            existing_components_after += 1
        if has_new:
            new_components_after += 1
            if not has_existing:
                pure_new_components += 1
            else:
                absorbed_new.extend(m for m in members if m in new_str)
        component_members.append(
            {
                "members": members,
                "contains_existing": has_existing,
                "contains_new": has_new,
                "kind": (
                    "existing_only"
                    if has_existing and not has_new
                    else "new_only"
                    if has_new and not has_existing
                    else "mixed"
                ),
            }
        )
    E, N = len(existing_ids), len(new_ids)
    joint_total = len(component_list)
    existing_merge_loss = E - existing_components_after
    new_merge_loss = N - new_components_after
    absorbed_count = len(absorbed_new)
    net_new_clusters = joint_total - E
    meets_target = joint_total >= target_clusters
    shortfall = max(0, target_clusters - joint_total)
    return {
        "existing_cluster_count": E,
        "new_candidate_count": N,
        "merge_edge_count": len(normalized_edges),
        "existing_cluster_merge_loss": existing_merge_loss,
        "existing_merge_loss": existing_merge_loss,
        "new_candidate_merge_loss": new_merge_loss,
        "new_new_merge_loss": new_merge_loss,
        "absorbed_into_existing_clusters": absorbed_count,
        "absorbed_new_candidates": absorbed_count,
        "absorbed_into_existing_cluster_ids": sorted(set(absorbed_new)),
        "net_new_clusters": net_new_clusters,
        "net_increment_clusters": net_new_clusters,
        "pure_new_clusters": pure_new_components,
        "joint_total_clusters": joint_total,
        "reclustered_total_clusters": joint_total,
        "existing_components_after": existing_components_after,
        "new_components_after": new_components_after,
        "target_clusters": target_clusters,
        "required_additional_clusters": required_additional_clusters,
        "meets_target_150": meets_target,
        "meets_required_additional_49": net_new_clusters
        >= required_additional_clusters,
        "shortfall_to_target_150": shortfall,
        "additional_requirement_status": CONDITIONAL_MINIMUM_STATUS,
        "plus_49_status": CONDITIONAL_MINIMUM_STATUS,
        "conditional_minimum_shortfall_not_confirmed_acquisition": True,
        "plus_49_is_conditional_minimum_not_confirmed_acquisition": (
            PLUS_49_IS_CONDITIONAL_MINIMUM_NOT_CONFIRMED_ACQUISITION
        ),
        "treat_plus_49_as_confirmed_acquisition_prohibited": (
            TREAT_PLUS_49_AS_CONFIRMED_ACQUISITION_PROHIBITED
        ),
        "meeting_150_alone_sufficient_for_sealing": (
            MEETING_150_ALONE_SUFFICIENT_FOR_SEALING
        ),
        "lock1_sealing_allowed": LOCK1_SEALING_ALLOWED,
        "component_members": component_members,
        "normalized_edges": sorted(set(normalized_edges)),
    }


UNEXPOSED_STATUS_ALIASES = frozenset(
    {EXPOSURE_STATE_UNEXPOSED, "UNEXPOSED"}
)
RECORDED_STRICTER_POST_STATUSES = (
    "EXPOSED_PATH_B",
    "DEVELOPMENT_FEEDBACK_TAINTED",
    "EXCLUDED_LEGACY",
)
ALLOWED_PRE_PATH_B_STATUSES = frozenset(PRE_PATH_B_STATUS_ALLOWED) | frozenset(
    {"UNEXPOSED"}
)
ALLOWED_POST_PATH_B_STATUSES = (
    frozenset(EXPOSURE_STATES)
    | UNEXPOSED_STATUS_ALIASES
    | frozenset(RECORDED_STRICTER_POST_STATUSES)
)
LEDGER_STATE_INCONSISTENCY_CODE = "LEDGER_STATE_INCONSISTENCY"
MISSING_LEDGER_ENTRY_REASON = "MISSING_LEDGER_ENTRY"
SCENARIO_2_FRESH_150_CLUSTERS_REQUIRED = "SCENARIO_2_FRESH_150_CLUSTERS_REQUIRED"


def _is_unexposed_status(status: Any) -> bool:
    return isinstance(status, str) and status in UNEXPOSED_STATUS_ALIASES


def _ledger_inconsistency(message: str) -> None:
    raise AuditInputError(f"{LEDGER_STATE_INCONSISTENCY_CODE}: {message}")


def _validate_restored_ledger_entry(entry: Any) -> dict[str, Any]:
    """Validate and losslessly restore exactly the six frozen ledger fields."""
    if not isinstance(entry, Mapping):
        _ledger_inconsistency("serialized ledger entry must be a mapping")
    missing = [field for field in LEDGER_REQUIRED_FIELDS if field not in entry]
    if missing:
        _ledger_inconsistency(f"missing required fields: {missing}")
    cluster_id = entry.get("cluster_id")
    if not _is_nonempty_str(cluster_id):
        _ledger_inconsistency("cluster_id must be a non-empty string")
    pre_status = entry.get("pre_path_b_status")
    if not isinstance(pre_status, str) or pre_status not in ALLOWED_PRE_PATH_B_STATUSES:
        _ledger_inconsistency(f"unknown pre_path_b_status: {pre_status!r}")
    event_id = entry.get("reference_access_event_id")
    if event_id is not None and not _is_nonempty_str(event_id):
        _ledger_inconsistency(
            "reference_access_event_id must be null or a non-empty string"
        )
    feedback_flag = entry.get("development_feedback_flag")
    if type(feedback_flag) is not bool:
        _ledger_inconsistency(
            "development_feedback_flag must be an exact bool"
        )
    post_status = entry.get("post_path_b_status")
    if not isinstance(post_status, str) or post_status not in ALLOWED_POST_PATH_B_STATUSES:
        _ledger_inconsistency(f"unknown post_path_b_status: {post_status!r}")
    reuse_eligible = entry.get("path_a_reuse_eligible")
    if type(reuse_eligible) is not bool:
        _ledger_inconsistency("path_a_reuse_eligible must be an exact bool")
    trigger_exposed = (
        not _is_unexposed_status(pre_status)
        or event_id is not None
        or feedback_flag is True
    )
    post_unexposed = _is_unexposed_status(post_status)
    if trigger_exposed and post_unexposed:
        _ledger_inconsistency(
            "post_path_b_status cannot be unexposed while pre status, "
            "reference_access_event_id or development_feedback_flag requires exposure"
        )
    if trigger_exposed and reuse_eligible is True:
        _ledger_inconsistency(
            "path_a_reuse_eligible=True contradicts exposure triggers"
        )
    if not post_unexposed and reuse_eligible is True:
        _ledger_inconsistency(
            "path_a_reuse_eligible=True contradicts non-unexposed post_path_b_status"
        )
    return {
        "cluster_id": cluster_id,
        "pre_path_b_status": pre_status,
        "reference_access_event_id": event_id,
        "post_path_b_status": post_status,
        "development_feedback_flag": feedback_flag,
        "path_a_reuse_eligible": reuse_eligible,
    }


class ExposureAccessLedger:
    """Four-state pre/post Path-B exposure and Path-A independence ledger."""

    STATES = EXPOSURE_STATES
    REQUIRED_FIELDS = LEDGER_REQUIRED_FIELDS
    PRE_PATH_B_STATUS_ALLOWED = PRE_PATH_B_STATUS_ALLOWED
    RECORDED_STRICTER_POST_STATUSES = RECORDED_STRICTER_POST_STATUSES
    PATH_B_EXPOSURE_BEFORE_PATH_A_PROHIBITED = (
        PATH_B_EXPOSURE_BEFORE_PATH_A_PROHIBITED
    )
    PATH_B_ACCESS_CREATES_EXPOSURE_EVENT = PATH_B_ACCESS_CREATES_EXPOSURE_EVENT
    AUTOMATIC_REUSE_AS_PATH_A_UNEXPOSED_INDEPENDENT_PROHIBITED = True
    DEFAULT_PATH_A_REUSE_ELIGIBLE_AFTER_PATH_B_ACCESS = False
    LEDGER_STATE_INCONSISTENCY_CODE = LEDGER_STATE_INCONSISTENCY_CODE

    def __init__(
        self,
        entries: Sequence[Any] | Mapping[str, Any] | None = None,
        *,
        cluster_ids: Sequence[str] | None = None,
    ) -> None:
        self._entries: dict[str, dict[str, Any]] = {}
        if entries is not None:
            raw_entries: Sequence[Any]
            if isinstance(entries, Mapping):
                if "entries" in entries and isinstance(
                    entries.get("entries"), Sequence
                ) and not isinstance(entries.get("entries"), (str, bytes)):
                    raw_entries = entries["entries"]
                elif "cluster_id" in entries:
                    raw_entries = [entries]
                elif all(isinstance(v, Mapping) for v in entries.values()):
                    raw_entries = list(entries.values())
                else:
                    _ledger_inconsistency("unsupported serialized entries mapping")
            elif isinstance(entries, Sequence) and not isinstance(entries, (str, bytes)):
                raw_entries = entries
            else:
                _ledger_inconsistency("entries must be a sequence or mapping")
            for item in raw_entries:
                if not isinstance(item, Mapping):
                    _ledger_inconsistency(
                        "serialized entry must be a mapping (use cluster_ids for bare ids)"
                    )
                restored = _validate_restored_ledger_entry(item)
                cluster_id = restored["cluster_id"]
                if cluster_id in self._entries:
                    raise AuditInputError(f"duplicate cluster_id: {cluster_id}")
                self._entries[cluster_id] = restored
        if cluster_ids is not None:
            if isinstance(cluster_ids, (str, bytes)) or not isinstance(
                cluster_ids, Sequence
            ):
                raise AuditInputError("cluster_ids must be a sequence")
            for cluster_id in cluster_ids:
                if not isinstance(cluster_id, str):
                    raise AuditInputError("cluster_id must be non-empty str")
                self.register_cluster(cluster_id)

    @classmethod
    def from_entries(cls, entries: Sequence[Mapping[str, Any]]) -> "ExposureAccessLedger":
        if isinstance(entries, Mapping):
            return cls(entries=entries)
        if isinstance(entries, (str, bytes)) or not isinstance(entries, Sequence):
            raise AuditInputError("from_entries requires a sequence of entries")
        return cls(entries=list(entries))

    @property
    def entries(self) -> list[dict[str, Any]]:
        return [copy.deepcopy(self._entries[k]) for k in sorted(self._entries)]

    @property
    def ledger(self) -> list[dict[str, Any]]:
        return self.entries

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, cluster_id: str) -> bool:
        return cluster_id in self._entries

    def __getitem__(self, cluster_id: str) -> dict[str, Any]:
        return self.get_entry(cluster_id)

    def get_ledger(self) -> dict[str, dict[str, Any]]:
        return self.entries_by_cluster()

    def register_cluster(
        self,
        cluster_id: str,
        pre_path_b_status: str = EXPOSURE_STATE_UNEXPOSED,
        reference_access_event_id: str | None = None,
        development_feedback_flag: bool = False,
    ) -> dict[str, Any]:
        if not _is_nonempty_str(cluster_id):
            raise AuditInputError("cluster_id must be non-empty str")
        if cluster_id in self._entries:
            raise AuditInputError(f"duplicate cluster_id: {cluster_id}")
        if pre_path_b_status not in ALLOWED_PRE_PATH_B_STATUSES:
            raise AuditInputError(
                f"invalid pre_path_b_status: {pre_path_b_status!r}"
            )
        if type(development_feedback_flag) is not bool:
            raise AuditInputError("development_feedback_flag must be exact bool")
        if reference_access_event_id is not None and not _is_nonempty_str(
            reference_access_event_id
        ):
            raise AuditInputError("reference_access_event_id must be non-empty str")
        post_status = (
            EXPOSURE_STATE_PATH_B
            if development_feedback_flag or reference_access_event_id is not None
            else pre_path_b_status
        )
        eligible = (
            _is_unexposed_status(pre_path_b_status)
            and reference_access_event_id is None
            and development_feedback_flag is False
        )
        entry = {
            "cluster_id": cluster_id,
            "pre_path_b_status": pre_path_b_status,
            "reference_access_event_id": reference_access_event_id,
            "post_path_b_status": post_status,
            "development_feedback_flag": development_feedback_flag,
            "path_a_reuse_eligible": eligible,
        }
        self._entries[cluster_id] = entry
        return copy.deepcopy(entry)

    # Alias for callers using shorter registration verb.
    add_cluster = register_cluster

    def record_path_b_exposure(
        self,
        cluster_id: str,
        reference_access_event_id: str,
        development_feedback_flag: bool = False,
    ) -> dict[str, Any]:
        if cluster_id not in self._entries:
            raise AuditInputError(f"unknown cluster_id: {cluster_id}")
        if not _is_nonempty_str(reference_access_event_id):
            raise AuditInputError(
                "reference_access_event_id_required_for_any_path_b_access"
            )
        if type(development_feedback_flag) is not bool:
            raise AuditInputError("development_feedback_flag must be exact bool")
        entry = self._entries[cluster_id]
        entry["reference_access_event_id"] = reference_access_event_id
        entry["post_path_b_status"] = EXPOSURE_STATE_PATH_B
        entry["development_feedback_flag"] = (
            bool(entry.get("development_feedback_flag")) or development_feedback_flag
        )
        entry["path_a_reuse_eligible"] = False
        return copy.deepcopy(entry)

    record_path_b_access = record_path_b_exposure
    expose_via_path_b = record_path_b_exposure

    def record_development_feedback(
        self, cluster_id: str, development_feedback_flag: bool = True
    ) -> dict[str, Any]:
        if cluster_id not in self._entries:
            raise AuditInputError(f"unknown cluster_id: {cluster_id}")
        if type(development_feedback_flag) is not bool:
            raise AuditInputError("development_feedback_flag must be exact bool")
        entry = self._entries[cluster_id]
        entry["development_feedback_flag"] = development_feedback_flag
        if development_feedback_flag:
            entry["path_a_reuse_eligible"] = False
            if _is_unexposed_status(entry["post_path_b_status"]):
                entry["post_path_b_status"] = EXPOSURE_STATE_PATH_B
        return copy.deepcopy(entry)

    def get_entry(self, cluster_id: str) -> dict[str, Any]:
        if cluster_id not in self._entries:
            raise AuditInputError(f"unknown cluster_id: {cluster_id}")
        return copy.deepcopy(self._entries[cluster_id])

    def get_status(self, cluster_id: str) -> str:
        return self.get_entry(cluster_id)["post_path_b_status"]

    def is_path_a_reuse_eligible(self, cluster_id: str) -> bool:
        return self.get_entry(cluster_id)["path_a_reuse_eligible"]

    is_reuse_eligible = is_path_a_reuse_eligible
    path_a_reuse_eligible = is_path_a_reuse_eligible
    get_path_b_status = get_status

    def to_entries(self) -> list[dict[str, Any]]:
        return self.entries

    def entries_by_cluster(self) -> dict[str, dict[str, Any]]:
        return {entry["cluster_id"]: entry for entry in self.entries}

    def to_dict(self) -> dict[str, Any]:
        return self.entries_by_cluster()

    def snapshot(self) -> dict[str, Any]:
        entries = self.entries
        counts = {state: 0 for state in EXPOSURE_STATES}
        for entry in entries:
            status = entry["post_path_b_status"]
            counts[status] = counts.get(status, 0) + 1
        return {
            "ledger_id": "path_b_pre_post_access_ledger_v1",
            "entries": entries,
            "entry_count": len(entries),
            "state_counts": counts,
            "required_per_cluster_fields": list(LEDGER_REQUIRED_FIELDS),
            "exposure_states": list(EXPOSURE_STATES),
            "path_b_exposure_before_path_a_prohibited": (
                PATH_B_EXPOSURE_BEFORE_PATH_A_PROHIBITED
            ),
            "audit_ledger_preserved": True,
            "gates": dict(PRESERVED_GATES),
            "claim_flags": dict(PRESERVED_CLAIM_FLAGS),
        }


def _restore_ledger_for_recheck(ledger: Any) -> ExposureAccessLedger:
    if isinstance(ledger, ExposureAccessLedger):
        return ledger
    if isinstance(ledger, Mapping):
        if "entries" in ledger and isinstance(ledger.get("entries"), Sequence):
            raw = list(ledger["entries"])
        elif "cluster_id" in ledger:
            raw = [ledger]
        elif all(isinstance(v, Mapping) for v in ledger.values()):
            raw = list(ledger.values())
        else:
            raise AuditInputError("ledger mapping must contain serialized entries")
    elif isinstance(ledger, Sequence) and not isinstance(ledger, (str, bytes)):
        raw = list(ledger)
    else:
        raise AuditInputError("unsupported ledger input")
    return ExposureAccessLedger.from_entries(raw)


def run_pre_evaluation_non_exposure_recheck(
    ledger: Any,
    sealed_eligible_cluster_ids: Sequence[str] | None = None,
    *,
    sealed_cluster_ids: Sequence[str] | None = None,
    path_b_exposed_cluster_ids: Sequence[str] | None = None,
    exposed_cluster_ids: Sequence[str] | None = None,
    exposed_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Astra line-117 pre-evaluation non-exposure recheck (fail-closed).

    Raises ``AuditInputError`` when ``sealed_eligible_cluster_ids`` is empty or
    contains duplicate IDs (after resolving the ``sealed_cluster_ids`` alias).
    Missing sealed cluster IDs are never auto-registered: they are recorded in
    ``missing_from_ledger_cluster_ids`` and disqualified with
    ``fail_closed_reason`` containing ``MISSING_LEDGER_ENTRY``.
    """
    ledger_obj = _restore_ledger_for_recheck(ledger)
    by_id = ledger_obj.entries_by_cluster()
    if sealed_eligible_cluster_ids is None and sealed_cluster_ids is not None:
        sealed_eligible_cluster_ids = sealed_cluster_ids
    if sealed_eligible_cluster_ids is None:
        sealed = [
            cid
            for cid, entry in by_id.items()
            if _is_unexposed_status(entry.get("pre_path_b_status"))
        ]
    else:
        if isinstance(sealed_eligible_cluster_ids, (str, bytes)) or not isinstance(
            sealed_eligible_cluster_ids, Sequence
        ):
            raise AuditInputError("sealed_eligible_cluster_ids must be a sequence")
        sealed = list(sealed_eligible_cluster_ids)
    if len(sealed) == 0:
        raise AuditInputError("sealed_eligible_cluster_ids must be non-empty")
    if any(not _is_nonempty_str(cid) for cid in sealed):
        raise AuditInputError("sealed_eligible_cluster_ids must be non-empty strings")
    if len(set(sealed)) != len(sealed):
        raise AuditInputError("duplicate sealed_eligible_cluster_ids")
    explicit_exposed: set[str] = set()
    for values in (
        path_b_exposed_cluster_ids,
        exposed_cluster_ids,
        exposed_ids,
    ):
        if values is not None:
            if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
                raise AuditInputError("exposed cluster ids must be a sequence")
            explicit_exposed.update(values)
    disqualifications: list[dict[str, Any]] = []
    missing_from_ledger: list[str] = []
    for cid in sealed:
        entry = by_id.get(cid)
        if entry is None:
            missing_from_ledger.append(cid)
            disqualifications.append(
                {
                    "cluster_id": cid,
                    "pre_path_b_status": None,
                    "post_path_b_status": None,
                    "reference_access_event_id": None,
                    "development_feedback_flag": False,
                    "path_a_reuse_eligible": False,
                    "reasons": [MISSING_LEDGER_ENTRY_REASON],
                    "reason": MISSING_LEDGER_ENTRY_REASON,
                    "disqualified_fail_closed": True,
                }
            )
            continue
        pre = entry.get("pre_path_b_status")
        post = entry.get("post_path_b_status")
        post_unexposed = _is_unexposed_status(post)
        feedback = entry.get("development_feedback_flag")
        eligible = entry.get("path_a_reuse_eligible")
        exposed = (
            cid in explicit_exposed
            or not post_unexposed
            or entry.get("reference_access_event_id") is not None
            or eligible is False
            or feedback is True
        )
        if exposed:
            reasons = []
            if cid in explicit_exposed:
                reasons.append("EXPLICITLY_EXPOSED_CLUSTER_ID")
            if not post_unexposed:
                reasons.append("PATH_B_DIAGNOSTIC_EXPOSURE_BEFORE_EVALUATION")
            if entry.get("reference_access_event_id") is not None:
                reasons.append("PATH_B_REFERENCE_ACCESS_EVENT_PRESENT")
            if eligible is False:
                reasons.append("PATH_A_REUSE_ELIGIBLE_FALSE")
            if feedback is True:
                reasons.append("DEVELOPMENT_FEEDBACK_INDEPENDENCE_LOSS")
            disqualifications.append(
                {
                    "cluster_id": cid,
                    "pre_path_b_status": pre,
                    "post_path_b_status": post,
                    "reference_access_event_id": entry.get(
                        "reference_access_event_id"
                    ),
                    "development_feedback_flag": feedback,
                    "path_a_reuse_eligible": eligible,
                    "reasons": sorted(dict.fromkeys(reasons)),
                    "disqualified_fail_closed": True,
                }
            )
    disqualified_ids = sorted({d["cluster_id"] for d in disqualifications})
    missing_from_ledger = sorted(missing_from_ledger)
    fallback_triggered = bool(disqualifications)
    recheck_passed = not disqualifications
    surviving = sorted(set(sealed) - set(disqualified_ids))
    if fallback_triggered:
        recheck_status = "FAIL_CLOSED"
        counting_eligible: list[str] = []
        all_reasons = sorted(
            {
                reason
                for d in disqualifications
                for reason in d.get("reasons", [])
            }
        )
        fail_closed_reason = ";".join(all_reasons)
        scenario = SCENARIO_2_FRESH_150_CLUSTERS_REQUIRED
    else:
        recheck_status = "PASS"
        counting_eligible = surviving
        fail_closed_reason = None
        scenario = SCENARIO_1_SEQUENCE
    return {
        "schema_id": SCHEMA_ID,
        "recheck": "pre_evaluation_non_exposure_recheck",
        "status": recheck_status,
        "recheck_status": recheck_status,
        "recheck_passed": recheck_passed,
        "accepted": recheck_passed,
        "fail_closed": not recheck_passed,
        "fail_closed_state": "ACCEPTED_VALIDATED"
        if recheck_passed
        else "UNKNOWN",
        "fail_closed_reason": fail_closed_reason,
        "fail_closed_reasons": (
            sorted(
                {
                    reason
                    for d in disqualifications
                    for reason in d.get("reasons", [])
                }
            )
            if fallback_triggered
            else []
        ),
        "scenario": scenario,
        "sealed_eligible_clusters": sealed,
        "disqualified_clusters": disqualified_ids,
        "disqualified_cluster_ids": disqualified_ids,
        "disqualifications": disqualifications,
        "missing_from_ledger_cluster_ids": missing_from_ledger,
        "missing_ledger_clusters": missing_from_ledger,
        "surviving_eligible_clusters": surviving,
        "surviving_independent_cluster_ids": surviving,
        "counting_eligible_clusters": counting_eligible,
        "remaining_eligible_cluster_count": len(counting_eligible),
        "sealing_time_eligible_cluster_count": len(sealed),
        "scenario_2_fallback_triggered": fallback_triggered,
        "scenario_2_emergency_fallback_triggered": fallback_triggered,
        "fallback_triggered": fallback_triggered,
        "fallback_sequence": SCENARIO_2_FALLBACK_SEQUENCE
        if fallback_triggered
        else SCENARIO_1_SEQUENCE,
        "post_path_b_exposure_required_fresh_clusters": (
            POST_PATH_B_EXPOSURE_REQUIRED_FRESH_CLUSTERS
        ),
        "scenario_2_required_fresh_clusters": (
            POST_PATH_B_EXPOSURE_REQUIRED_FRESH_CLUSTERS
        ),
        "fresh_clusters_required": POST_PATH_B_EXPOSURE_REQUIRED_FRESH_CLUSTERS
        if fallback_triggered
        else 0,
        "fresh_clusters_must_be_separate_from_existing_101": fallback_triggered,
        "existing_101_cannot_count_toward_150_after_exposure": fallback_triggered,
        "exposed_clusters_excluded_before_recount": True,
        "remaining_unexposed_independent_eligible_clusters_from_existing_101": 0
        if fallback_triggered
        else len(counting_eligible),
        "pre_evaluation_non_exposure_recheck_required": (
            PRE_EVALUATION_NON_EXPOSURE_RECHECK_REQUIRED
        ),
        "sealing_time_eligibility_is_not_permanent_guarantee": (
            SEALING_TIME_ELIGIBILITY_IS_NOT_PERMANENT_GUARANTEE
        ),
        "path_b_exposure_before_path_a_prohibited": (
            PATH_B_EXPOSURE_BEFORE_PATH_A_PROHIBITED
        ),
        "lock1_sealing_allowed": False,
        "sealing_executed": False,
        "G4": "BLOCKED",
        "G6": "BLOCKED",
        "R4.1": "BLOCKED",
        "G_POSE_DIAG": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "real_execution_authorized": False,
        "authorized_independent_evaluation_units": 0,
        "gates": dict(PRESERVED_GATES),
        "claim_flags": dict(PRESERVED_CLAIM_FLAGS),
        "claim_flags_all_false": all(
            v is False for v in PRESERVED_CLAIM_FLAGS.values()
        ),
    }


pre_evaluation_non_exposure_recheck = run_pre_evaluation_non_exposure_recheck


def evaluate_path_a_lock1_checklist(
    evidence: Mapping[str, Any] | None = None,
    *,
    contract_version: str | None = None,
    **keyword_conditions: Any,
) -> dict[str, Any]:
    """Evaluate the six frozen Path-A Lock-1 checklist conditions offline."""
    resolved_contract = _resolve_contract_version(contract_version)
    if evidence is None:
        ev: Mapping[str, Any] = {}
    elif isinstance(evidence, Mapping):
        ev = evidence
    else:
        raise AuditInputError("evidence must be a mapping")
    if keyword_conditions:
        ev = {**dict(ev), **keyword_conditions}

    def bool_cond(condition_id: str) -> bool | None:
        if condition_id not in ev:
            return None
        value = ev.get(condition_id)
        if isinstance(value, bool):
            return value
        if isinstance(value, Mapping) and isinstance(value.get("satisfied"), bool):
            return value["satisfied"]
        return False

    conditions_map = ev.get("conditions")
    if isinstance(conditions_map, Mapping):
        # Map/list forms are folded into a normalized view below.
        def nested_satisfied(cid: str) -> bool | None:
            value = conditions_map.get(cid)
            if isinstance(value, bool):
                return value
            if isinstance(value, Mapping) and isinstance(value.get("satisfied"), bool):
                return value["satisfied"]
            return None

    else:
        def nested_satisfied(cid: str) -> bool | None:
            return None

    cond_list = ev.get("conditions")
    if isinstance(cond_list, Sequence) and not isinstance(cond_list, (str, bytes)):
        by_id = {
            item.get("id"): item
            for item in cond_list
            if isinstance(item, Mapping) and isinstance(item.get("id"), str)
        }

        def list_satisfied(cid: str) -> bool | None:
            item = by_id.get(cid)
            if isinstance(item, Mapping) and isinstance(item.get("satisfied"), bool):
                return item["satisfied"]
            return None

    else:
        def list_satisfied(cid: str) -> bool | None:
            return None

    def decide(cid: str) -> bool:
        # Astra P0-05: Under explicit v2.3.9-r2, Condition 2 CANNOT be bypassed by direct
        # boolean shortcut overrides; it MUST verify primary_leakage_gate_passed AND
        # structural_stratification_complete AND leakage_reaudit_completed AND zero overlaps.
        if (
            resolved_contract == CONTRACT_VERSION_V2_3_9_R2
            and cid == PATH_A_LOCK1_CHECKLIST_CONDITION_IDS[1]
        ):
            ov_count = ev.get("unresolved_leakage_overlap_count")
            ov_alias = ev.get("unresolved_leakage_overlaps")
            return (
                ev.get("leakage_reaudit_completed") is True
                and ev.get("primary_leakage_gate_passed") is True
                and ev.get("structural_stratification_complete") is True
                and _is_int(ov_count)
                and ov_count == 0
                and (ov_alias is None or (_is_int(ov_alias) and ov_alias == 0))
            )
        for fn in (bool_cond, nested_satisfied, list_satisfied):
            value = fn(cid)
            if value is not None:
                return value
        # Evidence aliases/counts.
        if cid == PATH_A_LOCK1_CHECKLIST_CONDITION_IDS[0]:
            count = ev.get("unexposed_independent_clusters")
            if _is_int(count):
                return count >= 150 and ev.get("joint_reclustering_completed") is not False
            return False
        if cid == PATH_A_LOCK1_CHECKLIST_CONDITION_IDS[1]:
            return (
                ev.get("leakage_reaudit_completed") is True
                and ev.get("unresolved_leakage_overlap_count") == 0
                and ev.get("unresolved_leakage_overlaps") in (None, 0)
            )
        if cid == PATH_A_LOCK1_CHECKLIST_CONDITION_IDS[2]:
            return (
                ev.get("w3_geometry_intake_gate_passed") is True
                or ev.get("w3_intake_gate_passed") is True
            )
        if cid == PATH_A_LOCK1_CHECKLIST_CONDITION_IDS[3]:
            return (
                ev.get("locked_v1_exists") is True
                and ev.get("sealed_truth_present") is True
            )
        if cid == PATH_A_LOCK1_CHECKLIST_CONDITION_IDS[4]:
            return ev.get("g6_lock1_gate_satisfied") is True
        if cid == PATH_A_LOCK1_CHECKLIST_CONDITION_IDS[5]:
            return ev.get("explicit_owner_sealing_approval") is True
        return False

    condition_results = []
    for cid in PATH_A_LOCK1_CHECKLIST_CONDITION_IDS:
        item: dict[str, Any] = {
            "id": cid,
            "required": True,
            "satisfied": decide(cid),
        }
        if cid == PATH_A_LOCK1_CHECKLIST_CONDITION_IDS[2]:
            item["intake_gate_id"] = W3_GEOMETRY_INTAKE_GATE_ID
        condition_results.append(item)
    satisfied_count = sum(1 for c in condition_results if c["satisfied"])
    missing = [c["id"] for c in condition_results if not c["satisfied"]]
    out = {
        "schema_id": SCHEMA_ID,
        "checklist_id": PATH_A_LOCK1_CHECKLIST_ID,
        "applies_to": PATH_A_LOCK1_CHECKLIST_APPLIES_TO,
        "conditions": condition_results,
        "required_count": len(PATH_A_LOCK1_CHECKLIST_CONDITION_IDS),
        "satisfied_count": satisfied_count,
        "satisfied_fraction": f"{satisfied_count}/6",
        "all_conditions_satisfied": satisfied_count == 6,
        "missing_condition_ids": missing,
        "locked_v1_required": True,
        "locked_v1_exists_required_value": True,
        "vault_sealed_required": True,
        "vault_sealed_required_value": True,
        "owner_selected_primary_sequence": True,
        "pre_evaluation_non_exposure_recheck_required": True,
        "path_a_authorized_now": False,
        "path_a_sealing_authorized": False,
        "sealing_allowed_now": False,
        "sealing_executed": False,
        "lock1_sealing_allowed": False,
        "meeting_150_alone_sufficient_for_sealing": False,
        "sealing_blocked_reason": (
            "offline audit module cannot execute or authorize Lock-1 sealing; "
            "all contract gates, owner approval, W3 intake gate and sealed truth remain required"
        ),
        "G4": "BLOCKED",
        "G6": "BLOCKED",
        "R4.1": "BLOCKED",
        "G_POSE_DIAG": False,
        "lock1_sealing_allowed": False,
        "locked_v1_exists": False,
        "vault_sealed": False,
        "real_execution_authorized": False,
        "authorized_independent_evaluation_units": 0,
        "gates": {
            **PRESERVED_GATES,
            "owner_v2_3_1_digest_signed": False,
            "owner_v2_3_2_digest_signed": False,
            "owner_v2_3_3_digest_signed": False,
            "owner_v2_3_4_digest_signed": False,
            "owner_v2_3_5_digest_signed": False,
            "owner_v2_3_6_digest_signed": False,
            "owner_v2_3_7_digest_signed": False,
            "owner_v2_3_8_digest_signed": False,
        },
        "claim_flags": dict(PRESERVED_CLAIM_FLAGS),
        "claim_flags_all_false": all(
            v is False for v in PRESERVED_CLAIM_FLAGS.values()
        ),
    }
    if resolved_contract == CONTRACT_VERSION_V2_3_9_R2:
        out["contract_version"] = resolved_contract
    return out


__all__ = [
    "SCHEMA_ID",
    "PLAN_SCHEMA_ID",
    "PLAN_VERSION",
    "ALLOWED_SOURCES_AND_LICENSES",
    "FORBIDDEN_SOURCES",
    "TEMPORAL_WINDOW_START_UTC",
    "TEMPORAL_WINDOW_START_UTC_V2_3_9_R2",
    "TEMPORAL_WINDOW_END_UTC",
    "CONTRACT_VERSION_V2_3_8_STRICT",
    "CONTRACT_VERSION_V2_3_9_R2",
    "SUPPORTED_CONTRACT_VERSIONS",
    "STRUCTURAL_STRATIFICATION_STATUSES",
    "RESOLUTION_MAX_ANGSTROM",
    "R_FREE_MAX",
    "FORBIDDEN_EXPOSURE_TOKENS",
    "FIVE_STAGE_CHANNEL_NAMES",
    "CANONICAL_FIVE_STAGE_CHANNEL_NAMES",
    "CHANNEL_1_CANONICAL",
    "CHANNEL_2_CANONICAL",
    "CHANNEL_3_LOCAL_DOMAIN_ALIGNMENT",
    "CHANNEL_4_POCKET_SIMILARITY",
    "CHANNEL_5_STRUCTURE_TM_SCORE",
    "CHANNEL_EVIDENCE_MISSING_CODES",
    "POCKET_SIMILARITY_REJECT_GE",
    "TM_SCORE_REJECT_GE",
    "EXPOSURE_STATES",
    "LEDGER_REQUIRED_FIELDS",
    "TARGET_CLUSTERS",
    "REQUIRED_ADDITIONAL_CLUSTERS",
    "CONDITIONAL_MINIMUM_STATUS",
    "MEETING_150_ALONE_SUFFICIENT_FOR_SEALING",
    "LOCK1_SEALING_ALLOWED",
    "POST_PATH_B_EXPOSURE_REQUIRED_FRESH_CLUSTERS",
    "UNEXPOSED_STATUS_ALIASES",
    "RECORDED_STRICTER_POST_STATUSES",
    "LEDGER_STATE_INCONSISTENCY_CODE",
    "MISSING_LEDGER_ENTRY_REASON",
    "SCENARIO_2_FRESH_150_CLUSTERS_REQUIRED",
    "PATH_A_LOCK1_CHECKLIST_CONDITION_IDS",
    "PRESERVED_GATES",
    "PRESERVED_CLAIM_FLAGS",
    "AuditInputError",
    "audit_candidate_eligibility",
    "audit_five_channel_leakage",
    "compute_joint_reclustering_net_gain",
    "ExposureAccessLedger",
    "run_pre_evaluation_non_exposure_recheck",
    "evaluate_path_a_lock1_checklist",
]
