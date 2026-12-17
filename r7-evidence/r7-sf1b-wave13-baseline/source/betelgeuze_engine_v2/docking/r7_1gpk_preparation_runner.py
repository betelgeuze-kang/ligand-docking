"""SF-1A 1GPK preparation runner (Wave 8).

This module is the isolated execution seam for SF-1A preparation.  It is
deliberately fail-closed: real CASF inputs and real frozen complexes are only
loaded through injected seams that must be approved separately, no scorer can
be reached, and SF-1A outputs bind preparation artifacts only (never SF-1B
common-target / docking-proposal state).  Wave 8 adds single-use approval
expiry/nonce/claim binding, source-SHA pins, preparation binding, resource
limits, the stop policy matrix and full reload verification.
"""

from __future__ import annotations

import hashlib
import json
import os
import resource
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, Sequence, runtime_checkable

from . import r7_1gpk_preparation as prep
from . import r7_sf1a_artifact_store as artifact_store

__all__ = [
    "ADDRESS_SPACE_LIMIT_BYTES",
    "ADDRESS_SPACE_LIMIT_KIND",
    "ADDRESS_SPACE_LIMIT_UNAVAILABLE",
    "OBSERVED_MEMORY_KIND",
    "APPROVAL_EXPIRED",
    "APPROVAL_FILE_SHA_MISMATCH",
    "APPROVAL_MISSING",
    "APPROVAL_NOT_APPROVED",
    "APPROVAL_INVALID",
    "BINDING_INPUT_MISSING",
    "CASF_FILE_SHA_MISMATCH",
    "CASF_TUPLE_INVALID",
    "CANDIDATE_ARTIFACT_PERSISTENCE_FAILED",
    "CLAIM_ALREADY_CONSUMED",
    "CLAIM_PATH_MISMATCH",
    "CLAIM_REQUIRED",
    "EVALUATOR_BUDGET_MISMATCH",
    "FRAME_COMPLEX_SHA_MISMATCH",
    "FRAME_FREEZE_SHA_MISMATCH",
    "LIGAND_ROLE_INVALID",
    "OUTPUT_DIR_NOT_EMPTY",
    "OUTPUT_DIR_REQUIRED",
    "PERSISTENCE_FAILED",
    "POCKET_ROLE_INVALID",
    "PREPARATION_BINDING_CONTRACT",
    "PREPARATION_POLICY_MISMATCH",
    "REAL_CASF_LOADING_BLOCKED",
    "REFERENCE_MAPPING_SHA_MISMATCH",
    "RELOAD_VERIFICATION_FAILED",
    "RESOURCE_LIMIT_EXCEEDED",
    "RESOURCE_METRICS_UNAVAILABLE",
    "RUNNER_CONTRACT",
    "RUNNER_SCORER_STATUS",
    "SCORER_CALL_BLOCKED",
    "SF1A_APPROVAL_CONTRACT",
    "SOURCE_FILE_MISSING",
    "SOURCE_SHA_MISMATCH",
    "WALL_TIME_LIMIT_SECONDS",
    "BlockedFrozenComplexProvider",
    "BlockedRealCASFLoader",
    "CASFTwoMolTuple",
    "CASFTwoMolTupleLoader",
    "CandidateExecutionRecord",
    "CandidateFailure",
    "FileSingleUseClaim",
    "FrozenComplexInput",
    "FrozenComplexProvider",
    "PreflightResult",
    "PreparationRunResult",
    "SF1AApprovalArtifact",
    "SF1ABindingInputs",
    "SF1APreparationRunner",
    "SF1AResourceLimit",
    "SingleUseClaimReceipt",
    "assert_scorer_blocked",
    "claim_single_use",
    "compute_source_binding_sha256",
    "load_approval_file",
    "preflight_runner",
    "preparation_binding_payload",
    "preparation_binding_sha256",
    "source_binding_paths",
    "verify_approval_file_sha256",
    "verify_claim_path_binding",
    "verify_frozen_bindings",
    "verify_result_evidence_file",
    "verify_source_bindings",
    "build_candidate_set_for_approval",
]

RUNNER_CONTRACT = "r7-sf1a-preparation-runner/1.0.0"
SF1A_APPROVAL_CONTRACT = "r7-sf1a-execution-approval/1.0.0"
PREPARATION_BINDING_CONTRACT = "r7-sf1a-preparation-binding/1.0.0"
RUNNER_SCORER_STATUS = "BLOCKED"
CANDIDATE_ARTIFACT_PERSISTENCE_FAILED = (
    artifact_store.CANDIDATE_ARTIFACT_PERSISTENCE_FAILED
)

WALL_TIME_LIMIT_SECONDS = 300
ADDRESS_SPACE_LIMIT_BYTES = 4 * 1024 * 1024 * 1024
ADDRESS_SPACE_LIMIT_KIND = "RLIMIT_AS"
ADDRESS_SPACE_LIMIT_UNAVAILABLE = "ADDRESS_SPACE_LIMIT_UNAVAILABLE"
OBSERVED_MEMORY_KIND = "peak_rss"

CASF_FILE_SHA_MISMATCH = prep.CASF_FILE_SHA_MISMATCH
REV7_MAPPING_SHA_MISMATCH = prep.REV7_MAPPING_SHA_MISMATCH
ATOM_COUNT_MISMATCH = prep.ATOM_COUNT_MISMATCH
APPROVAL_MISSING = "APPROVAL_MISSING"
APPROVAL_NOT_APPROVED = "APPROVAL_NOT_APPROVED"
APPROVAL_INVALID = "APPROVAL_INVALID"
APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
APPROVAL_FILE_SHA_MISMATCH = APPROVAL_INVALID
BINDING_INPUT_MISSING = "BINDING_INPUT_MISSING"
CASF_TUPLE_INVALID = "CASF_TUPLE_INVALID"
CLAIM_ALREADY_CONSUMED = "CLAIM_ALREADY_CONSUMED"
CLAIM_PATH_MISMATCH = APPROVAL_INVALID
CLAIM_REQUIRED = "CLAIM_REQUIRED"
EVALUATOR_BUDGET_MISMATCH = "EVALUATOR_BUDGET_MISMATCH"
FRAME_COMPLEX_SHA_MISMATCH = "FRAME_COMPLEX_SHA_MISMATCH"
FRAME_FREEZE_SHA_MISMATCH = "FRAME_FREEZE_SHA_MISMATCH"
LIGAND_ROLE_INVALID = "LIGAND_ROLE_INVALID"
OUTPUT_DIR_NOT_EMPTY = "OUTPUT_DIR_NOT_EMPTY"
OUTPUT_DIR_REQUIRED = "OUTPUT_DIR_REQUIRED"
PERSISTENCE_FAILED = "PERSISTENCE_FAILED"
POCKET_ROLE_INVALID = "POCKET_ROLE_INVALID"
PREPARATION_POLICY_MISMATCH = "PREPARATION_POLICY_MISMATCH"
REAL_CASF_LOADING_BLOCKED = "REAL_CASF_LOADING_BLOCKED"
REFERENCE_MAPPING_SHA_MISMATCH = "REFERENCE_MAPPING_SHA_MISMATCH"
RELOAD_VERIFICATION_FAILED = "RELOAD_VERIFICATION_FAILED"
RESOURCE_LIMIT_EXCEEDED = "RESOURCE_LIMIT_EXCEEDED"
RESOURCE_METRICS_UNAVAILABLE = "RESOURCE_METRICS_UNAVAILABLE"
SCORER_CALL_BLOCKED = "SCORER_CALL_BLOCKED"
SOURCE_FILE_MISSING = "SOURCE_FILE_MISSING"
SOURCE_SHA_MISMATCH = "SOURCE_SHA_MISMATCH"

EVALUATOR_CALLS_AT_WAVE7_AUTHORING = 104

# Stop-policy matrix (Wave 8): these codes abort the whole run immediately.
# Individual candidate geometry/preparation failures are handled separately.
INPUT_SHA_ABORT_CODES = frozenset(
    {
        prep.CASF_FILE_SHA_MISMATCH,
        prep.REV7_MAPPING_SHA_MISMATCH,
        FRAME_COMPLEX_SHA_MISMATCH,
        FRAME_FREEZE_SHA_MISMATCH,
        REFERENCE_MAPPING_SHA_MISMATCH,
        SOURCE_SHA_MISMATCH,
    }
)
RUNTIME_ISOLATION_ABORT_CODES = frozenset(
    {
        REAL_CASF_LOADING_BLOCKED,
        SOURCE_FILE_MISSING,
        RESOURCE_METRICS_UNAVAILABLE,
        CASF_TUPLE_INVALID,
    }
)
PERSISTENCE_ABORT_CODES = frozenset(
    {
        PERSISTENCE_FAILED,
        RELOAD_VERIFICATION_FAILED,
        OUTPUT_DIR_NOT_EMPTY,
    }
)
RUN_ABORT_CODES = (
    INPUT_SHA_ABORT_CODES
    | RUNTIME_ISOLATION_ABORT_CODES
    | PERSISTENCE_ABORT_CODES
    | frozenset({RESOURCE_LIMIT_EXCEEDED, ADDRESS_SPACE_LIMIT_UNAVAILABLE})
)

SOURCE_BINDING_FIELDS = (
    "loader_source_sha256",
    "provider_source_sha256",
    "runner_source_sha256",
    "policy_document_sha256",
)

DEFAULT_SOURCE_BINDING_PATHS: dict[str, Path] = {
    "loader_source_sha256": Path("betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py"),
    "provider_source_sha256": Path(
        "betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py"
    ),
    "runner_source_sha256": Path(
        "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py"
    ),
    "policy_document_sha256": Path("docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md"),
}


def _canonical_json(payload: object) -> str:
    return prep._canonical_json(payload)


def _canonical_sha256(payload: object) -> str:
    return prep._canonical_sha256(payload)


def _require_sha256(value: object, name: str, *, code: str) -> str:
    return prep._require_sha256(value, name, code=code)


def _positions(
    molecule: Any, *, candidate_id: str | None = None
) -> tuple[tuple[float, float, float], ...]:
    return prep._positions(molecule, candidate_id=candidate_id)


def _element_order(molecule: Any) -> tuple[str, ...]:
    return prep._atom_element_order(molecule)


def _element_counts(order: Sequence[str]) -> tuple[tuple[str, int], ...]:
    return prep._element_counts_by_order(order)


def _heavy_indices(
    molecule: Any, *, candidate_id: str | None = None
) -> tuple[int, ...]:
    return prep._heavy_atom_indices(molecule, candidate_id=candidate_id)


def _coordinates_payload(
    positions: Sequence[Sequence[float]],
) -> list[list[float]]:
    return [[float(x), float(y), float(z)] for x, y, z in positions]


def _coordinates_from_payload(
    payload: object, name: str
) -> tuple[tuple[float, float, float], ...]:
    if not isinstance(payload, list):
        raise prep.PreparationError(prep.INVALID_FIELD, f"{name} must be a list")
    positions: list[tuple[float, float, float]] = []
    for item in payload:
        if not isinstance(item, list) or len(item) != 3:
            raise prep.PreparationError(
                prep.INVALID_FIELD, f"{name} entries must be [x, y, z] triples"
            )
        if any(type(value) not in (int, float) for value in item):
            raise prep.PreparationError(
                prep.INVALID_FIELD, f"{name} coordinates must be numeric"
            )
        positions.append((float(item[0]), float(item[1]), float(item[2])))
    return tuple(positions)


@runtime_checkable
class CASFTwoMolTupleLoader(Protocol):
    """Injected CASF 2-Mol loader seam (production loading is blocked)."""

    def load(self, *, candidate_id: str, expected_sha256: str) -> CASFTwoMolTuple: ...


@dataclass(frozen=True, slots=True)
class CASFTwoMolTuple:
    """A verified 2-Mol tuple: Mol0 is ligand, Mol1 is pocket diagnostics only."""

    candidate_id: str
    file_sha256: str
    ligand_molecule: Any
    pocket_molecule: Any

    def __post_init__(self) -> None:
        prep._require_text(self.candidate_id, "candidate_id", code=CASF_TUPLE_INVALID)
        _require_sha256(self.file_sha256, "file_sha256", code=CASF_TUPLE_INVALID)


class BlockedRealCASFLoader:
    """Default loader: real CASF input loading is forbidden in this wave."""

    def load(self, *, candidate_id: str, expected_sha256: str) -> CASFTwoMolTuple:
        raise prep.PreparationError(
            REAL_CASF_LOADING_BLOCKED,
            "real CASF 2-Mol tuple loading is blocked; synthetic loader seam required",
            candidate_id=candidate_id,
        )


@runtime_checkable
class FrozenComplexProvider(Protocol):
    """Injected provider for the frozen 1gpk complex/reference seam."""

    def load(self) -> FrozenComplexInput: ...


@dataclass(frozen=True, slots=True)
class FrozenComplexInput:
    complex_file_sha256: str
    frame_freeze_sha256: str
    reference_mapping_sha256: str
    receptor_molecule: Any
    pocket_atom_indices: tuple[int, ...]
    reference_molecule: Any

    def __post_init__(self) -> None:
        _require_sha256(
            self.complex_file_sha256,
            "complex_file_sha256",
            code=FRAME_COMPLEX_SHA_MISMATCH,
        )
        _require_sha256(
            self.frame_freeze_sha256,
            "frame_freeze_sha256",
            code=FRAME_FREEZE_SHA_MISMATCH,
        )
        _require_sha256(
            self.reference_mapping_sha256,
            "reference_mapping_sha256",
            code=REFERENCE_MAPPING_SHA_MISMATCH,
        )


class BlockedFrozenComplexProvider:
    """Default provider: real frozen-complex loading is forbidden in this wave."""

    def load(self) -> FrozenComplexInput:
        raise prep.PreparationError(
            REAL_CASF_LOADING_BLOCKED,
            "real frozen 1gpk complex loading is blocked; synthetic provider seam required",
        )


@dataclass(frozen=True, slots=True)
class SF1ABindingInputs:
    candidate_set: Any
    casf_loader: Any
    complex_provider: Any


def _default_casf_shas() -> dict[str, str]:
    return {
        cid: prep.FROZEN_CASF_FILE_SHA256[cid] for cid in prep.APPROVED_CANDIDATE_IDS
    }


def _default_mapping_shas() -> dict[str, str]:
    return {
        cid: prep.APPROVED_REV7_MAPPING_SHAS[cid] for cid in prep.APPROVED_CANDIDATE_IDS
    }


@dataclass(frozen=True, slots=True)
class SF1AApprovalArtifact:
    approval_id: str
    status: str = "PENDING"
    target_id: str = prep.TARGET_ID
    preparation_policy: str = prep.PRESERVE_EXPLICIT_H
    candidate_ids: tuple[str, ...] = prep.APPROVED_CANDIDATE_IDS
    casf_file_sha256_by_candidate: Mapping[str, str] = field(
        default_factory=_default_casf_shas
    )
    rev7_mapping_sha256_by_candidate: Mapping[str, str] = field(
        default_factory=_default_mapping_shas
    )
    rev7_rows_sha256: str = prep.REV7_ROWS_SHA256
    frame_complex_sha256: str = prep.FRAME_COMPLEX_SHA256
    frame_freeze_sha256: str = prep.FRAME_FREEZE_SHA256
    reference_mapping_sha256: str = prep.REFERENCE_MAPPING_SHA256
    reference_mapping_artifact_sha256: str = prep.REFERENCE_MAPPING_ARTIFACT_SHA256
    candidate_set_sha256: str = prep.CANDIDATE_SET_SHA256
    selection_sha256: str = prep.SELECTION_SHA256
    selection_file_sha256: str = prep.SELECTION_FILE_SHA256
    evaluator_global_calls_before: int = EVALUATOR_CALLS_AT_WAVE7_AUTHORING
    evaluator_calls_allowed: int = 0
    approval_nonce: str = ""
    approval_message_id: str = ""
    claim_path: str = ""
    issued_at: str | int | float | None = None
    expires_at: str | int | float | None = None
    loader_source_sha256: str = ""
    provider_source_sha256: str = ""
    runner_source_sha256: str = ""
    policy_document_sha256: str = ""
    wall_time_limit_seconds: int = WALL_TIME_LIMIT_SECONDS
    address_space_limit_bytes: int = ADDRESS_SPACE_LIMIT_BYTES

    def __post_init__(self) -> None:
        prep._require_text(self.approval_id, "approval_id", code=APPROVAL_INVALID)
        prep._require_text(self.status, "status", code=APPROVAL_INVALID)
        prep._require_text(self.target_id, "target_id", code=APPROVAL_INVALID)
        prep._require_text(
            self.preparation_policy,
            "preparation_policy",
            code=prep.PREPARATION_POLICY_INVALID,
        )
        object.__setattr__(self, "candidate_ids", tuple(self.candidate_ids))
        object.__setattr__(
            self,
            "casf_file_sha256_by_candidate",
            dict(self.casf_file_sha256_by_candidate),
        )
        object.__setattr__(
            self,
            "rev7_mapping_sha256_by_candidate",
            dict(self.rev7_mapping_sha256_by_candidate),
        )
        if (
            type(self.evaluator_global_calls_before) is not int
            or type(self.evaluator_calls_allowed) is not int
        ):
            raise prep.PreparationError(
                EVALUATOR_BUDGET_MISMATCH,
                "evaluator counts must be integers",
            )
        for name in (
            "approval_nonce",
            "approval_message_id",
            "claim_path",
            "loader_source_sha256",
            "provider_source_sha256",
            "runner_source_sha256",
            "policy_document_sha256",
        ):
            if not isinstance(getattr(self, name), str):
                raise prep.PreparationError(
                    APPROVAL_INVALID, f"{name} must be a string"
                )
        for name in ("issued_at", "expires_at"):
            value = getattr(self, name)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (str, int, float))
            ):
                raise prep.PreparationError(
                    APPROVAL_INVALID, f"{name} must be ISO-8601 text or epoch seconds"
                )
        for name in ("wall_time_limit_seconds", "address_space_limit_bytes"):
            if type(getattr(self, name)) is not int:
                raise prep.PreparationError(
                    APPROVAL_INVALID, f"{name} must be an integer"
                )
        _require_approval_sha256(
            self.reference_mapping_sha256, "reference_mapping_sha256"
        )
        _require_approval_sha256(
            self.reference_mapping_artifact_sha256,
            "reference_mapping_artifact_sha256",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": SF1A_APPROVAL_CONTRACT,
            "approval_id": self.approval_id,
            "status": self.status,
            "target_id": self.target_id,
            "preparation_policy": self.preparation_policy,
            "candidate_ids": list(self.candidate_ids),
            "casf_file_sha256_by_candidate": dict(self.casf_file_sha256_by_candidate),
            "rev7_mapping_sha256_by_candidate": dict(
                self.rev7_mapping_sha256_by_candidate
            ),
            "rev7_rows_sha256": self.rev7_rows_sha256,
            "frame_complex_sha256": self.frame_complex_sha256,
            "frame_freeze_sha256": self.frame_freeze_sha256,
            "reference_mapping_sha256": self.reference_mapping_sha256,
            "reference_mapping_artifact_sha256": (
                self.reference_mapping_artifact_sha256
            ),
            "candidate_set_sha256": self.candidate_set_sha256,
            "selection_sha256": self.selection_sha256,
            "selection_file_sha256": self.selection_file_sha256,
            "evaluator_global_calls_before": self.evaluator_global_calls_before,
            "evaluator_calls_allowed": self.evaluator_calls_allowed,
            "approval_nonce": self.approval_nonce,
            "approval_message_id": self.approval_message_id,
            "claim_path": self.claim_path,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "loader_source_sha256": self.loader_source_sha256,
            "provider_source_sha256": self.provider_source_sha256,
            "runner_source_sha256": self.runner_source_sha256,
            "policy_document_sha256": self.policy_document_sha256,
            "wall_time_limit_seconds": self.wall_time_limit_seconds,
            "address_space_limit_bytes": self.address_space_limit_bytes,
        }

    def to_json(self) -> str:
        return _canonical_json(self.to_dict())

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> SF1AApprovalArtifact:
        if not isinstance(payload, Mapping):
            raise prep.PreparationError(
                APPROVAL_INVALID, "approval artifact must be a JSON object"
            )
        if payload.get("contract") != SF1A_APPROVAL_CONTRACT:
            raise prep.PreparationError(
                APPROVAL_INVALID,
                f"approval contract must be {SF1A_APPROVAL_CONTRACT!r}",
            )
        allowed = set(cls.__dataclass_fields__) | {
            "contract",
            "rev7_reference_mapping_sha256",
        }
        unknown = sorted(set(payload) - allowed)
        if unknown:
            raise prep.PreparationError(
                APPROVAL_INVALID,
                f"approval artifact has unknown fields: {', '.join(unknown)}",
            )
        if "approval_id" not in payload:
            raise prep.PreparationError(
                APPROVAL_INVALID, "approval artifact requires approval_id"
            )
        fields = {
            key: value
            for key, value in payload.items()
            if key not in {"contract", "rev7_reference_mapping_sha256"}
        }
        legacy_alias = payload.get("rev7_reference_mapping_sha256")
        if legacy_alias is not None:
            legacy_digest = payload.get("reference_mapping_sha256")
            if legacy_digest is not None and legacy_digest != legacy_alias:
                raise prep.PreparationError(
                    APPROVAL_INVALID,
                    "approval reference_mapping_sha256 and "
                    "rev7_reference_mapping_sha256 disagree",
                )
            fields["reference_mapping_sha256"] = legacy_alias
        try:
            return cls(**fields)
        except TypeError as exc:
            raise prep.PreparationError(
                APPROVAL_INVALID, f"approval artifact fields invalid: {exc}"
            ) from exc


@contextmanager
def _synthetic_anchor_scope(approval: SF1AApprovalArtifact, *, enabled: bool) -> Any:
    """QA-only: temporarily align prep frozen maps with synthetic approval pins.

    Only entered when the caller explicitly selects synthetic QA mode.  The
    original frozen dictionaries are restored when the scope exits.
    """

    if not enabled:
        yield
        return
    original_casf = prep.FROZEN_CASF_FILE_SHA256
    original_mapping = prep.APPROVED_REV7_MAPPING_SHAS
    scoped_casf = dict(original_casf)
    scoped_mapping = dict(original_mapping)
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        casf_sha = approval.casf_file_sha256_by_candidate.get(candidate_id)
        mapping_sha = approval.rev7_mapping_sha256_by_candidate.get(candidate_id)
        if casf_sha is None or mapping_sha is None:
            raise prep.PreparationError(
                APPROVAL_INVALID,
                f"approval pins missing for candidate {candidate_id}",
                candidate_id=candidate_id,
            )
        scoped_casf[candidate_id] = casf_sha
        scoped_mapping[candidate_id] = mapping_sha
    prep.FROZEN_CASF_FILE_SHA256 = scoped_casf
    prep.APPROVED_REV7_MAPPING_SHAS = scoped_mapping
    try:
        yield
    finally:
        prep.FROZEN_CASF_FILE_SHA256 = original_casf
        prep.APPROVED_REV7_MAPPING_SHAS = original_mapping


def build_candidate_set_for_approval(
    approval: SF1AApprovalArtifact | None,
    *,
    synthetic_qa: bool = False,
) -> Any:
    """Construct the approved candidate set bound to the approval pins."""

    if approval is None or not isinstance(approval, SF1AApprovalArtifact):
        raise prep.PreparationError(
            APPROVAL_MISSING, "SF-1A approval artifact is required"
        )
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        _require_approval_sha256(
            approval.casf_file_sha256_by_candidate.get(candidate_id),
            f"casf_file_sha256_by_candidate[{candidate_id}]",
        )
        _require_approval_sha256(
            approval.rev7_mapping_sha256_by_candidate.get(candidate_id),
            f"rev7_mapping_sha256_by_candidate[{candidate_id}]",
        )
    with _synthetic_anchor_scope(approval, enabled=synthetic_qa):
        pins = tuple(
            prep.ApprovedCandidatePin(
                candidate_id=candidate_id,
                rev7_mapping_sha256=approval.rev7_mapping_sha256_by_candidate[
                    candidate_id
                ],
                heavy_atom_count=prep.APPROVED_HEAVY_ATOM_COUNT,
                casf_file_sha256=approval.casf_file_sha256_by_candidate[candidate_id],
            )
            for candidate_id in approval.candidate_ids
        )
        return prep.ApprovedCandidateSet(
            contract=prep.SELECTION_CONTRACT,
            target_id=approval.target_id,
            candidate_set_sha256=approval.candidate_set_sha256,
            selection_sha256=approval.selection_sha256,
            selection_file_sha256=approval.selection_file_sha256,
            pins=pins,
        )


def _parse_timestamp(value: object, name: str) -> float:
    if isinstance(value, bool):
        raise prep.PreparationError(
            APPROVAL_INVALID, f"{name} must be ISO-8601 text or epoch seconds"
        )
    if isinstance(value, (int, float)):
        if value != value:  # NaN
            raise prep.PreparationError(APPROVAL_INVALID, f"{name} is not finite")
        return float(value)
    if not isinstance(value, str) or not value.strip():
        raise prep.PreparationError(
            APPROVAL_INVALID, f"{name} is required (ISO-8601 with timezone or epoch)"
        )
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise prep.PreparationError(
            APPROVAL_INVALID, f"{name} is not parseable ISO-8601: {value!r}"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise prep.PreparationError(
            APPROVAL_INVALID, f"{name} must include a timezone offset"
        )
    return parsed.timestamp()


def _now_epoch(now: datetime | int | float | str | None = None) -> float:
    if now is None:
        return datetime.now(timezone.utc).timestamp()
    if isinstance(now, datetime):
        if now.tzinfo is None or now.utcoffset() is None:
            raise prep.PreparationError(
                APPROVAL_INVALID,
                "current time for expiry checks must be timezone-aware",
            )
        return now.timestamp()
    return _parse_timestamp(now, "now")


def _require_approval_sha256(value: object, name: str) -> str:
    if not isinstance(value, str):
        raise prep.PreparationError(
            APPROVAL_INVALID, f"{name} must be 64 hex characters"
        )
    if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
        raise prep.PreparationError(
            APPROVAL_INVALID,
            f"{name} must be 64 lowercase hex characters",
        )
    return value


def verify_frozen_bindings(
    approval: SF1AApprovalArtifact | None,
    *,
    now: datetime | int | float | str | None = None,
    synthetic_qa: bool = False,
) -> None:
    """Enforce approval identity, single-use fields and all frozen anchors."""

    if approval is None or not isinstance(approval, SF1AApprovalArtifact):
        raise prep.PreparationError(
            APPROVAL_MISSING, "SF-1A approval artifact is required"
        )
    if approval.status != "APPROVED":
        raise prep.PreparationError(
            APPROVAL_NOT_APPROVED,
            f"SF-1A approval status is {approval.status!r}; APPROVED required",
        )
    if not approval.approval_message_id.strip():
        raise prep.PreparationError(
            APPROVAL_INVALID, "approval_message_id is required and must be non-empty"
        )
    if not approval.approval_nonce.strip():
        raise prep.PreparationError(
            APPROVAL_INVALID, "approval_nonce is required and must be non-empty"
        )
    if not approval.claim_path.strip():
        raise prep.PreparationError(
            APPROVAL_INVALID, "approval claim_path is required and must be non-empty"
        )
    issued = _parse_timestamp(approval.issued_at, "issued_at")
    expires = _parse_timestamp(approval.expires_at, "expires_at")
    if not issued < expires:
        raise prep.PreparationError(
            APPROVAL_INVALID, "approval issued_at must be strictly before expires_at"
        )
    current = _now_epoch(now)
    if current < issued:
        raise prep.PreparationError(
            APPROVAL_INVALID, "approval is not yet valid (issued_at is in the future)"
        )
    if current >= expires:
        raise prep.PreparationError(
            APPROVAL_EXPIRED, "approval has expired (expires_at reached)"
        )
    for field_name in SOURCE_BINDING_FIELDS:
        _require_approval_sha256(getattr(approval, field_name), field_name)
    if approval.wall_time_limit_seconds != WALL_TIME_LIMIT_SECONDS:
        raise prep.PreparationError(
            APPROVAL_INVALID,
            f"SF-1A wall_time_limit_seconds must equal {WALL_TIME_LIMIT_SECONDS}",
        )
    if approval.address_space_limit_bytes != ADDRESS_SPACE_LIMIT_BYTES:
        raise prep.PreparationError(
            APPROVAL_INVALID,
            f"SF-1A address_space_limit_bytes must equal {ADDRESS_SPACE_LIMIT_BYTES}",
        )
    if approval.target_id != prep.TARGET_ID:
        raise prep.PreparationError(
            prep.TARGET_ID_MISMATCH, "SF-1A approval target is not 1gpk"
        )
    if approval.preparation_policy not in prep.SUPPORTED_PREPARATION_POLICIES:
        raise prep.PreparationError(
            prep.PREPARATION_POLICY_INVALID,
            f"unsupported preparation policy {approval.preparation_policy!r}",
        )
    if approval.candidate_ids != prep.APPROVED_CANDIDATE_IDS:
        raise prep.PreparationError(
            prep.CANDIDATE_ORDER_MISMATCH,
            "SF-1A approval candidate order differs from the approved set",
        )
    if approval.rev7_rows_sha256 != prep.REV7_ROWS_SHA256:
        raise prep.PreparationError(
            prep.REV7_ROWS_SHA_MISMATCH,
            "SF-1A approval REV7 results TSV SHA does not match the frozen anchor",
        )
    if not synthetic_qa and approval.frame_complex_sha256 != prep.FRAME_COMPLEX_SHA256:
        raise prep.PreparationError(
            FRAME_COMPLEX_SHA_MISMATCH,
            "SF-1A approval frame complex SHA does not match the frozen anchor",
        )
    if not synthetic_qa and approval.frame_freeze_sha256 != prep.FRAME_FREEZE_SHA256:
        raise prep.PreparationError(
            FRAME_FREEZE_SHA_MISMATCH,
            "SF-1A approval frame freeze SHA does not match the frozen anchor",
        )
    if (
        not synthetic_qa
        and approval.reference_mapping_sha256 != prep.REFERENCE_MAPPING_SHA256
    ):
        raise prep.PreparationError(
            REFERENCE_MAPPING_SHA_MISMATCH,
            "SF-1A approval reference mapping SHA does not match the frozen anchor",
        )
    if (
        not synthetic_qa
        and approval.reference_mapping_artifact_sha256
        != prep.REFERENCE_MAPPING_ARTIFACT_SHA256
    ):
        raise prep.PreparationError(
            REFERENCE_MAPPING_SHA_MISMATCH,
            "SF-1A approval reference mapping artifact SHA does not match the "
            "frozen anchor",
        )
    if approval.reference_mapping_artifact_sha256 == approval.reference_mapping_sha256:
        raise prep.PreparationError(
            REFERENCE_MAPPING_SHA_MISMATCH,
            "SF-1A approval reference mapping artifact SHA and REV7 digest "
            "must be distinct identities",
        )
    if (
        approval.candidate_set_sha256 != prep.CANDIDATE_SET_SHA256
        or approval.selection_sha256 != prep.SELECTION_SHA256
        or approval.selection_file_sha256 != prep.SELECTION_FILE_SHA256
    ):
        raise prep.PreparationError(
            prep.INVALID_SHA256,
            "SF-1A approval selection/candidate-set SHAs do not match the frozen selection",
        )
    if (
        approval.evaluator_global_calls_before
        != prep.EVALUATOR_GLOBAL_CALLS_AT_AUTHORING
        or approval.evaluator_calls_allowed != prep.EVALUATOR_CALLS_ALLOWED
    ):
        raise prep.PreparationError(
            EVALUATOR_BUDGET_MISMATCH,
            "SF-1A approval evaluator budget/block differs from the frozen counters",
        )
    for candidate_id in prep.APPROVED_CANDIDATE_IDS:
        expected_casf = prep.FROZEN_CASF_FILE_SHA256[candidate_id]
        expected_mapping = prep.APPROVED_REV7_MAPPING_SHAS[candidate_id]
        if (
            not synthetic_qa
            and approval.casf_file_sha256_by_candidate.get(candidate_id)
            != expected_casf
        ):
            raise prep.PreparationError(
                prep.CASF_FILE_SHA_MISMATCH,
                f"SF-1A approval CASF SHA for {candidate_id} does not match the frozen manifest",
                candidate_id=candidate_id,
            )
        if (
            not synthetic_qa
            and approval.rev7_mapping_sha256_by_candidate.get(candidate_id)
            != expected_mapping
        ):
            raise prep.PreparationError(
                prep.REV7_MAPPING_SHA_MISMATCH,
                f"SF-1A approval mapping SHA for {candidate_id} does not match the REV7 row",
                candidate_id=candidate_id,
            )


def source_binding_paths() -> dict[str, Path]:
    """Source files bound by approval source-SHA pins (Agent A/runner/policy)."""

    return dict(DEFAULT_SOURCE_BINDING_PATHS)


def _path_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise prep.PreparationError(
            SOURCE_FILE_MISSING, f"cannot read pinned source file {path}: {exc}"
        ) from exc
    return digest.hexdigest()


def compute_source_binding_sha256() -> dict[str, str]:
    """Return actual SHA-256 for the pinned source files; fail closed if absent."""

    result: dict[str, str] = {}
    for field_name, path in source_binding_paths().items():
        if field_name not in SOURCE_BINDING_FIELDS:
            raise prep.PreparationError(
                APPROVAL_INVALID, f"unknown source binding field {field_name!r}"
            )
        if not path.is_file():
            raise prep.PreparationError(
                SOURCE_FILE_MISSING,
                f"required pinned source file is missing for {field_name}: {path}",
            )
        result[field_name] = _path_sha256(path)
    return result


def verify_source_bindings(
    approval: SF1AApprovalArtifact | None,
    *,
    source_paths: Mapping[str, str | os.PathLike[str]] | None = None,
) -> None:
    """Verify approval source-SHA pins against actual files (fail closed)."""

    if approval is None or not isinstance(approval, SF1AApprovalArtifact):
        raise prep.PreparationError(
            APPROVAL_MISSING, "SF-1A approval artifact is required"
        )
    paths: Mapping[str, str | os.PathLike[str]] = (
        source_paths if source_paths is not None else source_binding_paths()
    )
    for field_name in SOURCE_BINDING_FIELDS:
        expected = _require_approval_sha256(getattr(approval, field_name), field_name)
        if field_name not in paths:
            raise prep.PreparationError(
                SOURCE_FILE_MISSING,
                f"no source path configured for pinned field {field_name}",
            )
        path = Path(os.fspath(paths[field_name]))
        if not path.is_file():
            raise prep.PreparationError(
                SOURCE_FILE_MISSING,
                f"required pinned source file is missing for {field_name}: {path}",
            )
        actual = _path_sha256(path)
        if actual != expected:
            raise prep.PreparationError(
                SOURCE_SHA_MISMATCH,
                f"pinned source SHA mismatch for {field_name}: "
                f"expected {expected}, got {actual} ({path})",
            )


def verify_approval_file_sha256(
    path: str | os.PathLike[str], expected_sha256: object
) -> bytes:
    """Read approval file bytes only after validating its pinned SHA-256."""

    expected = _require_approval_sha256(expected_sha256, "approval_sha256")
    try:
        raw = Path(os.fspath(path)).read_bytes()
    except OSError as exc:
        raise prep.PreparationError(
            APPROVAL_INVALID, f"cannot read approval file {path}: {exc}"
        ) from exc
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected:
        raise prep.PreparationError(
            APPROVAL_FILE_SHA_MISMATCH,
            f"approval file SHA-256 mismatch: expected {expected}, got {actual}",
        )
    return raw


def load_approval_file(
    path: str | os.PathLike[str],
    expected_sha256: object,
) -> SF1AApprovalArtifact:
    """Verify external approval file SHA first, then parse the artifact JSON."""

    raw = verify_approval_file_sha256(path, expected_sha256)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise prep.PreparationError(
            APPROVAL_INVALID, f"approval file is not valid JSON: {exc}"
        ) from exc
    if not isinstance(payload, Mapping):
        raise prep.PreparationError(
            APPROVAL_INVALID, "approval file must contain a JSON object"
        )
    return SF1AApprovalArtifact.from_dict(payload)


def _normalize_claim_path(value: str | os.PathLike[str]) -> str:
    return os.path.abspath(os.path.normpath(os.fspath(value)))


def verify_claim_path_binding(
    approval: SF1AApprovalArtifact | None,
    claim_path: str | os.PathLike[str] | None,
) -> None:
    """The provided claim path must equal the path bound into the approval."""

    if approval is None or not isinstance(approval, SF1AApprovalArtifact):
        raise prep.PreparationError(
            APPROVAL_MISSING, "SF-1A approval artifact is required"
        )
    if claim_path is None:
        raise prep.PreparationError(CLAIM_REQUIRED, "single-use claim path is required")
    if not approval.claim_path.strip():
        raise prep.PreparationError(
            APPROVAL_INVALID, "approval claim_path is required and must be non-empty"
        )
    try:
        provided = _normalize_claim_path(claim_path)
        bound = _normalize_claim_path(approval.claim_path)
    except (TypeError, ValueError) as exc:
        raise prep.PreparationError(
            CLAIM_PATH_MISMATCH, f"claim path is invalid: {exc}"
        ) from exc
    if provided != bound:
        raise prep.PreparationError(
            CLAIM_PATH_MISMATCH,
            f"claim path {provided!r} differs from approval-bound claim_path {bound!r}",
        )


@dataclass(frozen=True, slots=True)
class SingleUseClaimReceipt:
    claim_path: str
    approval_id: str
    claim_sha256: str
    approval_sha256: str | None = None
    approval_nonce: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_path": self.claim_path,
            "approval_id": self.approval_id,
            "claim_sha256": self.claim_sha256,
            "approval_sha256": self.approval_sha256,
            "approval_nonce": self.approval_nonce,
        }


class FileSingleUseClaim:
    """Atomic, single-use claim file (O_CREAT | O_EXCL)."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        if not isinstance(path, (str, os.PathLike)):
            raise prep.PreparationError(
                CLAIM_REQUIRED, "single-use claim path is required"
            )
        text = os.fspath(path)
        if not isinstance(text, str) or not text:
            raise prep.PreparationError(
                CLAIM_REQUIRED, "single-use claim path must be non-empty text"
            )
        self.path = text

    def claim_once(
        self,
        approval_id: str,
        *,
        approval_sha256: str | None = None,
        approval_nonce: str | None = None,
    ) -> SingleUseClaimReceipt:
        prep._require_text(approval_id, "approval_id", code=APPROVAL_INVALID)
        if approval_sha256 is not None:
            _require_approval_sha256(approval_sha256, "approval_sha256")
        if approval_nonce is not None:
            if not isinstance(approval_nonce, str) or not approval_nonce.strip():
                raise prep.PreparationError(
                    APPROVAL_INVALID, "approval_nonce must be non-empty text"
                )
        claim_payload = {
            "contract": RUNNER_CONTRACT,
            "kind": "single-use-claim",
            "approval_id": approval_id,
            "approval_sha256": approval_sha256,
            "approval_nonce": approval_nonce,
            "consumed": True,
        }
        claim_sha = _canonical_sha256(claim_payload)
        full = dict(claim_payload, claim_sha256=claim_sha)
        encoded = _canonical_json(full).encode("utf-8") + b"\n"
        parent = Path(self.path).parent
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise prep.PreparationError(
                CLAIM_REQUIRED, f"cannot create claim directory: {exc}"
            ) from exc
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        try:
            fd = os.open(self.path, flags, 0o600)
        except FileExistsError as exc:
            raise prep.PreparationError(
                CLAIM_ALREADY_CONSUMED,
                f"single-use claim already exists: {self.path}",
            ) from exc
        except OSError as exc:
            raise prep.PreparationError(
                CLAIM_REQUIRED, f"cannot create single-use claim: {exc}"
            ) from exc
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            raise prep.PreparationError(
                CLAIM_REQUIRED, f"cannot write single-use claim: {exc}"
            ) from exc
        return SingleUseClaimReceipt(
            claim_path=self.path,
            approval_id=approval_id,
            claim_sha256=claim_sha,
            approval_sha256=approval_sha256,
            approval_nonce=approval_nonce,
        )


def claim_single_use(
    path: str | os.PathLike[str],
    approval_id: str,
    *,
    approval_sha256: str | None = None,
    approval_nonce: str | None = None,
) -> SingleUseClaimReceipt:
    return FileSingleUseClaim(path).claim_once(
        approval_id,
        approval_sha256=approval_sha256,
        approval_nonce=approval_nonce,
    )


@dataclass(frozen=True, slots=True)
class PreflightResult:
    ready: bool
    refusals: tuple[str, ...]
    approval_id: str | None

    @property
    def refusal_codes(self) -> tuple[str, ...]:
        return tuple(refusal.split(":", 1)[0] for refusal in self.refusals)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ready": self.ready,
            "refusals": list(self.refusals),
            "approval_id": self.approval_id,
        }


def preflight_runner(
    approval: SF1AApprovalArtifact | None,
    *,
    binding_inputs: SF1ABindingInputs | None = None,
    claim_path: str | os.PathLike[str] | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    policy: str = prep.PRESERVE_EXPLICIT_H,
    now: datetime | int | float | str | None = None,
    synthetic_qa: bool = False,
    source_paths: Mapping[str, str | os.PathLike[str]] | None = None,
) -> PreflightResult:
    """Pure preflight gate; never writes files or loads any input."""

    refusals: list[str] = []
    approval_id: str | None = None
    if approval is None:
        refusals.append(f"{APPROVAL_MISSING}: SF-1A approval artifact is absent")
    elif not isinstance(approval, SF1AApprovalArtifact):
        refusals.append(f"{APPROVAL_MISSING}: approval must be an SF1AApprovalArtifact")
    else:
        approval_id = approval.approval_id
        if approval.status != "APPROVED":
            refusals.append(
                f"{APPROVAL_NOT_APPROVED}: approval status {approval.status!r} is not APPROVED"
            )
        frozen_ok = True
        try:
            verify_frozen_bindings(approval, now=now, synthetic_qa=synthetic_qa)
        except prep.PreparationError as exc:
            frozen_ok = False
            refusal = f"{exc.code}: {exc}"
            if not any(item.startswith(f"{exc.code}:") for item in refusals):
                refusals.append(refusal)
        if frozen_ok:
            try:
                verify_source_bindings(approval, source_paths=source_paths)
            except prep.PreparationError as exc:
                refusal = f"{exc.code}: {exc}"
                if not any(item.startswith(f"{exc.code}:") for item in refusals):
                    refusals.append(refusal)

    if policy not in prep.SUPPORTED_PREPARATION_POLICIES:
        refusals.append(
            f"{prep.PREPARATION_POLICY_INVALID}: unsupported policy {policy!r}"
        )
    elif (
        isinstance(approval, SF1AApprovalArtifact)
        and policy != approval.preparation_policy
    ):
        refusals.append(
            f"{PREPARATION_POLICY_MISMATCH}: runner policy {policy!r} differs from "
            f"approval policy {approval.preparation_policy!r}"
        )

    if binding_inputs is None:
        refusals.append(
            f"{BINDING_INPUT_MISSING}: binding inputs (candidate set/loader/provider) are absent"
        )
    elif not isinstance(binding_inputs, SF1ABindingInputs):
        refusals.append(
            f"{BINDING_INPUT_MISSING}: binding_inputs must be an SF1ABindingInputs object"
        )
    else:
        candidate_set = binding_inputs.candidate_set
        if not isinstance(candidate_set, prep.ApprovedCandidateSet):
            refusals.append(
                f"{BINDING_INPUT_MISSING}: approved candidate set is missing or invalid"
            )
        else:
            # ApprovedCandidateSet.__post_init__ revalidates its pins against
            # prep's frozen maps.  In explicit synthetic-QA mode the CLI built
            # the set inside a synthetic anchor scope, so the same scope must
            # wrap this revalidation or every non-frozen QA pin is rejected.
            try:
                if isinstance(approval, SF1AApprovalArtifact) and synthetic_qa:
                    with _synthetic_anchor_scope(approval, enabled=True):
                        candidate_set.__post_init__()
                else:
                    candidate_set.__post_init__()
            except prep.PreparationError as exc:
                refusals.append(f"{exc.code}: {exc}")
            if isinstance(approval, SF1AApprovalArtifact):
                if (
                    candidate_set.candidate_set_sha256 != approval.candidate_set_sha256
                    or candidate_set.selection_sha256 != approval.selection_sha256
                    or candidate_set.selection_file_sha256
                    != approval.selection_file_sha256
                ):
                    refusals.append(
                        f"{prep.INVALID_SHA256}: candidate set selection pins differ from approval"
                    )
                for candidate_id in prep.APPROVED_CANDIDATE_IDS:
                    try:
                        pin = candidate_set.pin_for(candidate_id)
                    except prep.PreparationError as exc:
                        refusals.append(f"{exc.code}: {exc}")
                        continue
                    if (
                        pin.casf_file_sha256
                        != approval.casf_file_sha256_by_candidate.get(candidate_id)
                    ):
                        refusals.append(
                            f"{prep.CASF_FILE_SHA_MISMATCH}: candidate set CASF pin for "
                            f"{candidate_id} differs from approval"
                        )
                    if (
                        pin.rev7_mapping_sha256
                        != approval.rev7_mapping_sha256_by_candidate.get(candidate_id)
                    ):
                        refusals.append(
                            f"{prep.REV7_MAPPING_SHA_MISMATCH}: candidate set mapping pin for "
                            f"{candidate_id} differs from approval"
                        )
        if not callable(getattr(binding_inputs.casf_loader, "load", None)):
            refusals.append(
                f"{BINDING_INPUT_MISSING}: CASF 2-Mol tuple loader seam is missing"
            )
        if not callable(getattr(binding_inputs.complex_provider, "load", None)):
            refusals.append(
                f"{BINDING_INPUT_MISSING}: frozen complex provider seam is missing"
            )

    if claim_path is None:
        refusals.append(f"{CLAIM_REQUIRED}: single-use claim path is required")
    else:
        try:
            claim_text = os.fspath(claim_path)
        except TypeError:
            refusals.append(f"{CLAIM_REQUIRED}: claim path is not path-like")
        else:
            if not isinstance(claim_text, str) or not claim_text:
                refusals.append(f"{CLAIM_REQUIRED}: claim path must be non-empty text")
            else:
                if isinstance(approval, SF1AApprovalArtifact) and frozen_ok:
                    try:
                        verify_claim_path_binding(approval, claim_text)
                    except prep.PreparationError as exc:
                        refusal = f"{exc.code}: {exc}"
                        if not any(
                            item.startswith(f"{exc.code}:") for item in refusals
                        ):
                            refusals.append(refusal)
                if Path(claim_text).exists():
                    refusals.append(
                        f"{CLAIM_ALREADY_CONSUMED}: claim already exists: {claim_text}"
                    )

    if output_dir is None:
        refusals.append(f"{OUTPUT_DIR_REQUIRED}: output directory is required")
    else:
        try:
            output_text = os.fspath(output_dir)
        except TypeError:
            refusals.append(f"{OUTPUT_DIR_REQUIRED}: output directory is not path-like")
        else:
            if not isinstance(output_text, str) or not output_text:
                refusals.append(
                    f"{OUTPUT_DIR_REQUIRED}: output directory must be non-empty text"
                )
            else:
                output_path = Path(output_text)
                if output_path.exists():
                    if not output_path.is_dir():
                        refusals.append(
                            f"{OUTPUT_DIR_NOT_EMPTY}: output path is not an empty directory"
                        )
                    elif any(output_path.iterdir()):
                        refusals.append(
                            f"{OUTPUT_DIR_NOT_EMPTY}: output directory is not empty"
                        )

    return PreflightResult(
        ready=not refusals,
        refusals=tuple(refusals),
        approval_id=approval_id,
    )


@dataclass(frozen=True, slots=True)
class CandidateFailure:
    candidate_id: str
    error_code: str
    message: str
    stage: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": RUNNER_CONTRACT,
            "candidate_id": self.candidate_id,
            "error_code": self.error_code,
            "message": self.message,
            "stage": self.stage,
            "status": "FAILED",
        }


@dataclass(frozen=True, slots=True)
class CandidateExecutionRecord:
    candidate_id: str
    status: str
    status_detail: str
    casf_file_sha256: str
    rev7_mapping_sha256: str
    preparation_policy: str
    raw_coordinates: tuple[tuple[float, float, float], ...] | None
    prepared_coordinates: tuple[tuple[float, float, float], ...] | None
    raw_coordinate_sha256: str | None
    prepared_coordinate_sha256: str | None
    raw_atom_order: tuple[str, ...] | None
    prepared_atom_order: tuple[str, ...] | None
    hydrogen_parent_map: tuple[tuple[int, int], ...] | None
    prepared_ligand_sha256: str | None
    receptor_coordinates_sha256: str
    reference_coordinates_sha256: str
    reference_mapping_sha256: str
    wall_elapsed_seconds: float | None
    peak_rss_bytes: int | None
    reload_verified: bool
    failure: CandidateFailure | None
    pocket_diagnostics: dict[str, Any] | None = None
    hydrogen_geometry: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "contract": RUNNER_CONTRACT,
            "candidate_id": self.candidate_id,
            "status": self.status,
            "status_detail": self.status_detail,
            "casf_file_sha256": self.casf_file_sha256,
            "rev7_mapping_sha256": self.rev7_mapping_sha256,
            "preparation_policy": self.preparation_policy,
            "raw_coordinates": (
                _coordinates_payload(self.raw_coordinates)
                if self.raw_coordinates is not None
                else None
            ),
            "prepared_coordinates": (
                _coordinates_payload(self.prepared_coordinates)
                if self.prepared_coordinates is not None
                else None
            ),
            "raw_coordinate_sha256": self.raw_coordinate_sha256,
            "prepared_coordinate_sha256": self.prepared_coordinate_sha256,
            "raw_atom_order": (
                list(self.raw_atom_order) if self.raw_atom_order is not None else None
            ),
            "prepared_atom_order": (
                list(self.prepared_atom_order)
                if self.prepared_atom_order is not None
                else None
            ),
            "hydrogen_parent_map": (
                [list(pair) for pair in self.hydrogen_parent_map]
                if self.hydrogen_parent_map is not None
                else None
            ),
            "prepared_ligand_sha256": self.prepared_ligand_sha256,
            "receptor_coordinates_sha256": self.receptor_coordinates_sha256,
            "reference_coordinates_sha256": self.reference_coordinates_sha256,
            "reference_mapping_sha256": self.reference_mapping_sha256,
            "wall_elapsed_seconds": self.wall_elapsed_seconds,
            "peak_rss_bytes": self.peak_rss_bytes,
            "reload_verified": self.reload_verified,
            "failure": self.failure.to_dict() if self.failure is not None else None,
            "pocket_diagnostics": self.pocket_diagnostics,
        }
        if self.hydrogen_geometry is not None:
            payload["hydrogen_geometry"] = self.hydrogen_geometry
        return payload


def hydrogen_geometry_entries(
    rows: Sequence["CandidateExecutionRecord" | Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Return per-ligand gate reports with their candidate id attached."""

    entries: list[dict[str, Any]] = []
    for row in rows:
        if isinstance(row, CandidateExecutionRecord):
            payload = row.to_dict()
        else:
            payload = dict(row)
        evidence = payload.get("hydrogen_geometry")
        if (
            isinstance(evidence, Mapping)
            and evidence.get("contract") == prep.HYDROGEN_GEOMETRY_CONTRACT
        ):
            entry = dict(evidence)
            entry["candidate_id"] = payload.get("candidate_id")
            entries.append(entry)
    return entries


def summarize_hydrogen_geometry(
    rows: Sequence["CandidateExecutionRecord" | Mapping[str, Any]],
) -> dict[str, Any]:
    """Aggregate persisted gate reports without inventing missing evidence."""

    payloads = [
        row.to_dict() if isinstance(row, CandidateExecutionRecord) else dict(row)
        for row in rows
    ]
    entries = hydrogen_geometry_entries(rows)
    entries_by_id = {entry.get("candidate_id"): entry for entry in entries}
    status = "PASS"
    if not payloads:
        status = "NOT_RUN"
    for payload in payloads:
        evidence = entries_by_id.get(payload.get("candidate_id"))
        if evidence is None or evidence.get("accepted") is not True:
            status = "FAIL" if entries else "NOT_RUN"
            break
    reported = len(entries)
    return {
        "contract": prep.HYDROGEN_GEOMETRY_CONTRACT,
        "status": status,
        "accepted": status == "PASS",
        "violation_count": sum(
            int(entry.get("violation_count") or 0) for entry in entries
        ),
        "candidate_count": len(payloads),
        "reported_candidate_count": reported,
        "candidates": [
            {
                "candidate_id": entry.get("candidate_id"),
                "status": entry.get("status"),
                "accepted": entry.get("accepted"),
                "violation_count": entry.get("violation_count"),
            }
            for entry in entries
        ],
    }


@dataclass(frozen=True, slots=True)
class PreparationRunResult:
    contract: str
    approval_id: str
    status: str
    preparation_policy: str
    attempted_count: int
    completed_count: int
    failed_count: int
    not_run_count: int
    candidate_count: int
    candidates: tuple[CandidateExecutionRecord, ...]
    failures: tuple[CandidateFailure, ...]
    receptor_system_sha256: str
    receptor_coordinates_sha256: str
    reference_coordinates_sha256: str
    reference_mapping_sha256: str
    preparation_binding_sha256: str | None
    claim_receipt: SingleUseClaimReceipt
    abort_code: str | None
    abort_message: str | None
    wall_elapsed_seconds: float
    wall_time_limit_seconds: int
    peak_rss_bytes: int
    address_space_limit_bytes: int
    address_space_limit_kind: str = ADDRESS_SPACE_LIMIT_KIND
    observed_memory_kind: str = OBSERVED_MEMORY_KIND
    scorer_called: bool = False
    scorer_status: str = RUNNER_SCORER_STATUS
    evaluator_calls_before: int = EVALUATOR_CALLS_AT_WAVE7_AUTHORING
    evaluator_calls_after: int = EVALUATOR_CALLS_AT_WAVE7_AUTHORING
    output_dir: str = ""
    address_space_limit_enforced: bool = False
    applied_soft_limit_bytes: int | None = None
    applied_hard_limit_bytes: int | None = None
    hydrogen_geometry: tuple[dict[str, Any], ...] | None = None
    hydrogen_geometry_status: dict[str, Any] | None = None
    sf1b_called: bool = False
    sf1c_called: bool = False
    sf1b_calls: int = 0
    sf1c_calls: int = 0
    native_scorer_calls: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract": self.contract,
            "approval_id": self.approval_id,
            "status": self.status,
            "preparation_policy": self.preparation_policy,
            "attempted_count": self.attempted_count,
            "completed_count": self.completed_count,
            "failed_count": self.failed_count,
            "not_run_count": self.not_run_count,
            "candidate_count": self.candidate_count,
            "candidates": [candidate.to_dict() for candidate in self.candidates],
            "failures": [failure.to_dict() for failure in self.failures],
            "receptor_system_sha256": self.receptor_system_sha256,
            "receptor_coordinates_sha256": self.receptor_coordinates_sha256,
            "reference_coordinates_sha256": self.reference_coordinates_sha256,
            "reference_mapping_sha256": self.reference_mapping_sha256,
            "preparation_binding_sha256": self.preparation_binding_sha256,
            "claim_receipt": self.claim_receipt.to_dict(),
            "abort_code": self.abort_code,
            "abort_message": self.abort_message,
            "wall_elapsed_seconds": self.wall_elapsed_seconds,
            "wall_time_limit_seconds": self.wall_time_limit_seconds,
            "peak_rss_bytes": self.peak_rss_bytes,
            "address_space_limit_bytes": self.address_space_limit_bytes,
            "address_space_limit_kind": self.address_space_limit_kind,
            "observed_memory_kind": self.observed_memory_kind,
            "address_space_limit_enforced": self.address_space_limit_enforced,
            "applied_soft_limit_bytes": self.applied_soft_limit_bytes,
            "applied_hard_limit_bytes": self.applied_hard_limit_bytes,
            "resource_metrics": {
                "wall_elapsed_seconds": self.wall_elapsed_seconds,
                "wall_time_limit_seconds": self.wall_time_limit_seconds,
                "peak_rss_bytes": self.peak_rss_bytes,
                "address_space_limit_bytes": self.address_space_limit_bytes,
                "address_space_limit_kind": self.address_space_limit_kind,
                "observed_memory_kind": self.observed_memory_kind,
                "address_space_limit_enforced": self.address_space_limit_enforced,
                "applied_soft_limit_bytes": self.applied_soft_limit_bytes,
                "applied_hard_limit_bytes": self.applied_hard_limit_bytes,
            },
            "scorer_called": self.scorer_called,
            "scorer_status": self.scorer_status,
            "evaluator_calls_before": self.evaluator_calls_before,
            "evaluator_calls_after": self.evaluator_calls_after,
            "output_dir": self.output_dir,
            "hydrogen_geometry": (
                [dict(entry) for entry in self.hydrogen_geometry]
                if self.hydrogen_geometry is not None
                else None
            ),
            "hydrogen_geometry_status": self.hydrogen_geometry_status,
            "sf1b_called": self.sf1b_called,
            "sf1c_called": self.sf1c_called,
            "sf1b_calls": self.sf1b_calls,
            "sf1c_calls": self.sf1c_calls,
            "native_scorer_calls": self.native_scorer_calls,
        }

    def to_json(self) -> str:
        return _canonical_json(self.to_dict())


def preparation_binding_payload(
    *,
    approval_id: str,
    preparation_policy: str,
    receptor_system_sha256: str,
    receptor_coordinates_sha256: str,
    reference_coordinates_sha256: str,
    reference_mapping_sha256: str,
    candidates: Sequence[Mapping[str, Any] | CandidateExecutionRecord],
) -> str:
    """SF-1A-only binding digest over preparation artifacts (no SF-1B fields)."""

    candidate_rows: list[dict[str, Any]] = []
    for candidate in candidates:
        if isinstance(candidate, CandidateExecutionRecord):
            payload = candidate.to_dict()
        else:
            payload = dict(candidate)
        candidate_rows.append(
            {
                "candidate_id": payload.get("candidate_id"),
                "status": payload.get("status"),
                "casf_file_sha256": payload.get("casf_file_sha256"),
                "rev7_mapping_sha256": payload.get("rev7_mapping_sha256"),
                "raw_coordinate_sha256": payload.get("raw_coordinate_sha256"),
                "prepared_coordinate_sha256": payload.get("prepared_coordinate_sha256"),
                "prepared_ligand_sha256": payload.get("prepared_ligand_sha256"),
                "hydrogen_parent_map": payload.get("hydrogen_parent_map"),
            }
        )
    payload = {
        "contract": PREPARATION_BINDING_CONTRACT,
        "kind": "sf1a-preparation-binding",
        "approval_id": approval_id,
        "preparation_policy": preparation_policy,
        "receptor_system_sha256": receptor_system_sha256,
        "receptor_coordinates_sha256": receptor_coordinates_sha256,
        "reference_coordinates_sha256": reference_coordinates_sha256,
        "reference_mapping_sha256": reference_mapping_sha256,
        "candidates": candidate_rows,
    }
    return payload


def compute_preparation_binding_sha256(
    **kwargs: Any,
) -> str:
    return _canonical_sha256(preparation_binding_payload(**kwargs))


preparation_binding_sha256 = compute_preparation_binding_sha256


def assert_scorer_blocked(*_args: Any, **_kwargs: Any) -> None:
    """Explicit block: SF-1A never calls NativeScorerV1 or any scorer."""

    raise prep.PreparationError(
        SCORER_CALL_BLOCKED,
        "scoring is blocked for SF-1A; NativeScorerV1 calls remain at 104",
    )


def _write_json(path: Path, payload: object) -> None:
    """Exclusive atomic write; never overwrites or leaves partial results."""

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise prep.PreparationError(
            PERSISTENCE_FAILED, f"cannot create evidence directory: {exc}"
        ) from exc
    encoded = (_canonical_json(payload) + "\n").encode("utf-8")
    temp_path: str | None = None
    try:
        fd, temp_path = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
        )
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temp_path, path)
    except FileExistsError as exc:
        raise prep.PreparationError(
            PERSISTENCE_FAILED, f"evidence path already exists: {path}"
        ) from exc
    except OSError as exc:
        raise prep.PreparationError(
            PERSISTENCE_FAILED, f"cannot persist evidence {path.name}: {exc}"
        ) from exc
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def _write_json_replace(path: Path, payload: object) -> None:
    """Atomic replace write for the incremental progress checkpoint.

    ``progress.json`` is rewritten repeatedly while a run is in flight.  The
    final evidence files (result/ledger/claim receipt) keep using the exclusive
    ``_write_json`` path and are never overwritten.
    """

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise prep.PreparationError(
            PERSISTENCE_FAILED, f"cannot create progress directory: {exc}"
        ) from exc
    encoded = (_canonical_json(payload) + "\n").encode("utf-8")
    temp_path: str | None = None
    try:
        fd, temp_path = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
        )
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    except OSError as exc:
        raise prep.PreparationError(
            PERSISTENCE_FAILED, f"cannot persist progress {path.name}: {exc}"
        ) from exc
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED, f"cannot reload {path.name}: {exc}"
        ) from exc


def _default_peak_rss_bytes() -> int:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    if sys.platform == "darwin":
        return int(usage.ru_maxrss)
    return int(usage.ru_maxrss) * 1024


class SF1AResourceLimit:
    """Small SF-1A wall-clock + RLIMIT_AS/observed-RSS limit helper.

    ``address_space_limit_bytes`` is the RLIMIT_AS address-space cap; process
    memory is observed as peak RSS (``ru_maxrss``) and checked against the same
    numeric limit. RLIMIT_AS is only applied when ``apply_address_space_limit``
    is explicitly called. Clock and memory readers are injectable for tests.
    """

    def __init__(
        self,
        *,
        wall_time_limit_seconds: int = WALL_TIME_LIMIT_SECONDS,
        address_space_limit_bytes: int = ADDRESS_SPACE_LIMIT_BYTES,
        clock: Callable[[], float] | None = None,
        memory_reader: Callable[[], int] | None = None,
        rlimit_getter: Callable[[int], tuple[int, int]] | None = None,
        rlimit_setter: Callable[[int, tuple[int, int]], None] | None = None,
    ) -> None:
        if (
            isinstance(wall_time_limit_seconds, bool)
            or not isinstance(wall_time_limit_seconds, int)
            or wall_time_limit_seconds <= 0
        ):
            raise prep.PreparationError(
                APPROVAL_INVALID, "wall_time_limit_seconds must be a positive integer"
            )
        if (
            isinstance(address_space_limit_bytes, bool)
            or not isinstance(address_space_limit_bytes, int)
            or address_space_limit_bytes <= 0
        ):
            raise prep.PreparationError(
                APPROVAL_INVALID, "address_space_limit_bytes must be a positive integer"
            )
        self.wall_time_limit_seconds = wall_time_limit_seconds
        self.address_space_limit_bytes = address_space_limit_bytes
        self._clock = clock or time.monotonic
        self._memory_reader = memory_reader or _default_peak_rss_bytes
        self._rlimit_getter = rlimit_getter or resource.getrlimit
        self._rlimit_setter = rlimit_setter
        self._start_time: float | None = None
        self._last_metrics: dict[str, Any] | None = None
        self._address_space_limit_enforced = False
        self._applied_soft_limit_bytes: int | None = None
        self._applied_hard_limit_bytes: int | None = None
        self._original_rlimit: tuple[int, int] | None = None
        self._limit_modified = False

    def start(self) -> None:
        if self._start_time is None:
            self._start_time = float(self._clock())

    def elapsed(self) -> float:
        if self._start_time is None:
            return 0.0
        return max(0.0, float(self._clock()) - self._start_time)

    def peak_rss_bytes(self) -> int:
        try:
            value = int(self._memory_reader())
        except Exception as exc:
            raise prep.PreparationError(
                RESOURCE_METRICS_UNAVAILABLE,
                f"cannot read observed peak RSS: {exc}",
            ) from exc
        if value < 0:
            raise prep.PreparationError(
                RESOURCE_METRICS_UNAVAILABLE, "observed peak RSS is negative"
            )
        return value

    def check(self, stage: str, *, candidate_id: str | None = None) -> dict[str, Any]:
        elapsed = self.elapsed()
        peak_rss = self.peak_rss_bytes()
        metrics = {
            "wall_elapsed_seconds": elapsed,
            "wall_time_limit_seconds": self.wall_time_limit_seconds,
            "peak_rss_bytes": peak_rss,
            "address_space_limit_bytes": self.address_space_limit_bytes,
            "address_space_limit_kind": ADDRESS_SPACE_LIMIT_KIND,
            "observed_memory_kind": OBSERVED_MEMORY_KIND,
            "address_space_limit_enforced": self.address_space_limit_enforced,
            "applied_soft_limit_bytes": self.applied_soft_limit_bytes,
            "applied_hard_limit_bytes": self.applied_hard_limit_bytes,
            "stage": stage,
        }
        self._last_metrics = metrics
        if elapsed > self.wall_time_limit_seconds:
            raise prep.PreparationError(
                RESOURCE_LIMIT_EXCEEDED,
                f"wall time limit exceeded at {stage}: {elapsed:.6f}s > "
                f"{self.wall_time_limit_seconds}s",
                candidate_id=candidate_id,
            )
        if peak_rss > self.address_space_limit_bytes:
            raise prep.PreparationError(
                RESOURCE_LIMIT_EXCEEDED,
                f"observed memory limit exceeded at {stage}: {peak_rss} bytes > "
                f"{self.address_space_limit_bytes} bytes",
                candidate_id=candidate_id,
            )
        return metrics

    def metrics(self) -> dict[str, Any]:
        elapsed = self.elapsed()
        peak_rss = self.peak_rss_bytes()
        return {
            "wall_elapsed_seconds": elapsed,
            "wall_time_limit_seconds": self.wall_time_limit_seconds,
            "peak_rss_bytes": peak_rss,
            "address_space_limit_bytes": self.address_space_limit_bytes,
            "address_space_limit_kind": ADDRESS_SPACE_LIMIT_KIND,
            "observed_memory_kind": OBSERVED_MEMORY_KIND,
            "address_space_limit_enforced": self.address_space_limit_enforced,
            "applied_soft_limit_bytes": self.applied_soft_limit_bytes,
            "applied_hard_limit_bytes": self.applied_hard_limit_bytes,
        }

    @property
    def address_space_limit_enforced(self) -> bool:
        """True only after RLIMIT_AS was read and the cap was actually applied."""

        return self._address_space_limit_enforced

    @property
    def applied_soft_limit_bytes(self) -> int | None:
        return self._applied_soft_limit_bytes

    @property
    def applied_hard_limit_bytes(self) -> int | None:
        return self._applied_hard_limit_bytes

    def apply_address_space_limit(self) -> tuple[int, int]:
        """Lower the soft RLIMIT_AS cap to at most the SF-1A address-space limit."""

        try:
            soft, hard = self._rlimit_getter(resource.RLIMIT_AS)
        except Exception as exc:
            raise prep.PreparationError(
                ADDRESS_SPACE_LIMIT_UNAVAILABLE, f"cannot read RLIMIT_AS: {exc}"
            ) from exc
        if not isinstance(soft, int) or not isinstance(hard, int):
            raise prep.PreparationError(
                ADDRESS_SPACE_LIMIT_UNAVAILABLE,
                "RLIMIT_AS getter returned non-integer limits",
            )
        desired = self.address_space_limit_bytes
        new_soft = desired if soft == resource.RLIM_INFINITY else min(soft, desired)
        if hard != resource.RLIM_INFINITY:
            new_soft = min(new_soft, hard)
        if new_soft != soft:
            setter = self._rlimit_setter or resource.setrlimit
            try:
                setter(resource.RLIMIT_AS, (new_soft, hard))
            except Exception as exc:
                raise prep.PreparationError(
                    ADDRESS_SPACE_LIMIT_UNAVAILABLE,
                    f"cannot apply RLIMIT_AS: {exc}",
                ) from exc
            if not self._limit_modified:
                self._original_rlimit = (soft, hard)
            self._limit_modified = True
        # Record the limits that are actually in force (RLIMIT_AS, not RSS).
        self._applied_soft_limit_bytes = new_soft
        self._applied_hard_limit_bytes = hard
        self._address_space_limit_enforced = True
        return (new_soft, hard)

    def restore_address_space_limit(self) -> None:
        """Restore the RLIMIT_AS values observed before this helper applied it."""

        if not self._limit_modified:
            return
        original = self._original_rlimit
        if original is None:
            return
        setter = self._rlimit_setter or resource.setrlimit
        try:
            setter(resource.RLIMIT_AS, original)
        except Exception as exc:
            raise prep.PreparationError(
                ADDRESS_SPACE_LIMIT_UNAVAILABLE,
                f"cannot restore RLIMIT_AS: {exc}",
            ) from exc
        self._limit_modified = False
        self._original_rlimit = None

    def __del__(self) -> None:
        # Best effort: never leave a lowered RLIMIT_AS behind in an in-process
        # caller (the supervised CLI runs in a child that exits anyway).
        try:
            self.restore_address_space_limit()
        except Exception:
            pass


def _pocket_diagnostics(pocket_molecule: Any) -> dict[str, Any]:
    """Read-only diagnostics for Mol1; never used as a ligand or modified."""

    Chem = prep._rdkit_chem()
    if not isinstance(pocket_molecule, Chem.Mol):
        raise prep.PreparationError(
            POCKET_ROLE_INVALID, "Mol1 pocket molecule is not an RDKit Mol"
        )
    atom_count = pocket_molecule.GetNumAtoms()
    if atom_count < 1:
        raise prep.PreparationError(POCKET_ROLE_INVALID, "Mol1 pocket has no atoms")
    order = _element_order(pocket_molecule)
    diagnostics: dict[str, Any] = {
        "role": "pocket_diagnostics_only",
        "atom_count": atom_count,
        "hydrogen_count": sum(
            1 for atom in pocket_molecule.GetAtoms() if atom.GetAtomicNum() == 1
        ),
        "element_counts": [
            [element, count] for element, count in _element_counts(order)
        ],
        "atom_order_sha256": _canonical_sha256({"atom_order": list(order)}),
    }
    if pocket_molecule.GetNumConformers() > 0:
        positions = _positions(pocket_molecule)
        diagnostics["coordinate_sha256"] = prep._coordinates_digest(positions)
        diagnostics["raw_coordinates"] = _coordinates_payload(positions)
    else:
        diagnostics["coordinate_sha256"] = None
    return diagnostics


def _verify_ligand_role(molecule: Any, *, candidate_id: str, policy: str) -> None:
    """Verify Mol0 is the ligand (and policy-compatible source form)."""

    Chem = prep._rdkit_chem()
    if not isinstance(molecule, Chem.Mol):
        raise prep.PreparationError(
            LIGAND_ROLE_INVALID,
            "Mol0 ligand is not an RDKit Mol",
            candidate_id=candidate_id,
        )
    atom_count = molecule.GetNumAtoms()
    if atom_count < 1:
        raise prep.PreparationError(
            LIGAND_ROLE_INVALID, "Mol0 ligand has no atoms", candidate_id=candidate_id
        )
    order = _element_order(molecule)
    heavy = _heavy_indices(molecule, candidate_id=candidate_id)
    hydrogen_count = atom_count - len(heavy)
    heavy_order = tuple(order[index] for index in heavy)
    if len(heavy) != prep.EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT:
        raise prep.PreparationError(
            LIGAND_ROLE_INVALID,
            f"Mol0 ligand must have {prep.EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT} heavy atoms",
            candidate_id=candidate_id,
        )
    if policy == prep.PRESERVE_EXPLICIT_H:
        if atom_count != prep.EXPECTED_CANDIDATE_ATOM_COUNT or hydrogen_count != (
            prep.EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT
        ):
            raise prep.PreparationError(
                LIGAND_ROLE_INVALID,
                "Mol0 ligand under PRESERVE_EXPLICIT_H must contain 37 atoms / 19 H",
                candidate_id=candidate_id,
            )
        if _element_counts(order) != prep.EXPECTED_CANDIDATE_ELEMENT_COUNTS:
            raise prep.PreparationError(
                LIGAND_ROLE_INVALID,
                "Mol0 ligand elemental composition differs from C15H19N2O",
                candidate_id=candidate_id,
            )
    else:
        if atom_count not in (
            prep.EXPECTED_CANDIDATE_ATOM_COUNT,
            prep.EXPECTED_CANDIDATE_HEAVY_ATOM_COUNT,
        ):
            raise prep.PreparationError(
                LIGAND_ROLE_INVALID,
                "Mol0 ligand must be 37-atom explicit-H or 18-atom heavy-only for rebuild",
                candidate_id=candidate_id,
            )
        if hydrogen_count not in (
            prep.EXPECTED_CANDIDATE_HYDROGEN_ATOM_COUNT,
            0,
        ):
            raise prep.PreparationError(
                LIGAND_ROLE_INVALID,
                "Mol0 ligand hydrogen count is incompatible with the source form",
                candidate_id=candidate_id,
            )
        heavy_counts = _element_counts(heavy_order)
        expected_heavy_counts = tuple(
            (element, count)
            for element, count in prep.EXPECTED_CANDIDATE_ELEMENT_COUNTS
            if element != "H"
        )
        if heavy_counts != expected_heavy_counts:
            raise prep.PreparationError(
                LIGAND_ROLE_INVALID,
                "Mol0 ligand heavy-element composition differs from C15N2O",
                candidate_id=candidate_id,
            )
    formal_charge = sum(atom.GetFormalCharge() for atom in molecule.GetAtoms())
    if formal_charge != prep.EXPECTED_NET_CHARGE:
        raise prep.PreparationError(
            LIGAND_ROLE_INVALID,
            f"Mol0 ligand net formal charge is {formal_charge}, expected +1",
            candidate_id=candidate_id,
        )
    positions = _positions(molecule, candidate_id=candidate_id)
    if len(positions) != atom_count:
        raise prep.PreparationError(
            LIGAND_ROLE_INVALID,
            "Mol0 ligand coordinates are incomplete",
            candidate_id=candidate_id,
        )
    sanitized = prep._sanitization_copy(molecule, candidate_id=candidate_id)
    if sanitized.GetNumAtoms() != atom_count:
        raise prep.PreparationError(
            LIGAND_ROLE_INVALID,
            "Mol0 ligand sanitization changed the atom count",
            candidate_id=candidate_id,
        )
    if len(Chem.GetMolFrags(sanitized)) != 1:
        raise prep.PreparationError(
            LIGAND_ROLE_INVALID,
            "Mol0 ligand must be a single connected molecule",
            candidate_id=candidate_id,
        )


def _verify_pocket_distinct(ligand_molecule: Any, pocket_molecule: Any) -> None:
    Chem = prep._rdkit_chem()
    if not isinstance(pocket_molecule, Chem.Mol):
        raise prep.PreparationError(
            POCKET_ROLE_INVALID, "Mol1 pocket is not an RDKit Mol"
        )
    if pocket_molecule is ligand_molecule:
        raise prep.PreparationError(
            POCKET_ROLE_INVALID, "Mol1 pocket must not be the ligand object"
        )


def _verify_candidate_artifact(
    path: Path,
    *,
    candidate_id: str,
    expected_prepared: Any,
    expected_raw_coordinates: tuple[tuple[float, float, float], ...],
    expected_raw_order: tuple[str, ...],
    prepared_sha: str,
) -> tuple[
    tuple[tuple[float, float, float], ...], tuple[tuple[float, float, float], ...], Any
]:
    """Reload an evidence file and verify SHA + atom mapping end-to-end."""

    payload = _read_json(path)
    required = {
        "contract",
        "kind",
        "candidate_id",
        "preparation_policy",
        "casf_file_sha256",
        "rev7_mapping_sha256",
        "raw_coordinates",
        "prepared_coordinates",
        "raw_coordinate_sha256",
        "prepared_coordinate_sha256",
        "raw_atom_order",
        "prepared_atom_order",
        "heavy_atom_indices",
        "hydrogen_parent_map",
        "hydrogen_parent_map_sha256",
        "prepared_ligand_sha256",
        "prepared_record",
        "evidence_sha256",
    }
    if not isinstance(payload, dict) or set(payload) != required:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "candidate evidence payload shape changed",
            candidate_id=candidate_id,
        )
    evidence_sha = _canonical_sha256(
        {key: value for key, value in payload.items() if key != "evidence_sha256"}
    )
    if evidence_sha != payload["evidence_sha256"]:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "candidate evidence SHA mismatch after reload",
            candidate_id=candidate_id,
        )
    if (
        payload["candidate_id"] != candidate_id
        or payload["contract"] != RUNNER_CONTRACT
    ):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "candidate evidence identity mismatch",
            candidate_id=candidate_id,
        )
    raw_positions = _coordinates_from_payload(
        payload["raw_coordinates"], "raw_coordinates"
    )
    prepared_positions = _coordinates_from_payload(
        payload["prepared_coordinates"], "prepared_coordinates"
    )
    if prep._coordinates_digest(raw_positions) != payload["raw_coordinate_sha256"]:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "raw coordinate SHA mismatch after reload",
            candidate_id=candidate_id,
        )
    if (
        prep._coordinates_digest(prepared_positions)
        != payload["prepared_coordinate_sha256"]
    ):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "prepared coordinate SHA mismatch after reload",
            candidate_id=candidate_id,
        )
    if payload["raw_coordinate_sha256"] != prep._coordinates_digest(
        expected_raw_coordinates
    ):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "raw coordinates differ from the in-memory source",
            candidate_id=candidate_id,
        )
    raw_order = tuple(payload["raw_atom_order"])
    prepared_order = tuple(payload["prepared_atom_order"])
    if raw_order != expected_raw_order:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "raw atom order mismatch after reload",
            candidate_id=candidate_id,
        )
    if prepared_order != expected_prepared.atom_order:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "prepared atom order mismatch after reload",
            candidate_id=candidate_id,
        )
    parent_pairs = payload["hydrogen_parent_map"]
    if not isinstance(parent_pairs, list):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "hydrogen parent map missing after reload",
            candidate_id=candidate_id,
        )
    parent_map = tuple(
        (int(pair[0]), int(pair[1]))
        for pair in parent_pairs
        if isinstance(pair, list) and len(pair) == 2
    )
    if (
        len(parent_map) != len(parent_pairs)
        or parent_map != expected_prepared.hydrogen_parent_map
    ):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "hydrogen parent mapping mismatch after reload",
            candidate_id=candidate_id,
        )
    if (
        prep._hydrogen_parent_map_sha256(parent_map)
        != payload["hydrogen_parent_map_sha256"]
    ):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "hydrogen parent map SHA mismatch after reload",
            candidate_id=candidate_id,
        )
    if tuple(payload["heavy_atom_indices"]) != expected_prepared.heavy_atom_indices:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "heavy atom index mapping mismatch after reload",
            candidate_id=candidate_id,
        )
    record_payload = payload["prepared_record"]
    if not isinstance(record_payload, dict):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "prepared record payload missing after reload",
            candidate_id=candidate_id,
        )
    if prep._canonical_sha256(record_payload) != payload["prepared_ligand_sha256"]:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "prepared ligand SHA mismatch after reload",
            candidate_id=candidate_id,
        )
    if payload["prepared_ligand_sha256"] != prepared_sha:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "prepared ligand SHA differs from the in-memory record",
            candidate_id=candidate_id,
        )
    if (
        payload["prepared_coordinate_sha256"]
        != expected_prepared.prepared_coordinate_sha256
        or payload["raw_coordinate_sha256"]
        != expected_prepared.source_coordinate_sha256
    ):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "prepared record coordinate digests differ after reload",
            candidate_id=candidate_id,
        )
    if payload["preparation_policy"] != expected_prepared.preparation_policy:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "preparation policy mismatch after reload",
            candidate_id=candidate_id,
        )
    return raw_positions, prepared_positions, payload


def _reload_verify_result_file(
    path: Path, *, expected_result: PreparationRunResult | None = None
) -> dict[str, Any]:
    """Reload result.json and verify JSON SHA plus every coordinate array SHA."""

    payload = _read_json(path)
    if not isinstance(payload, dict):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED, "result evidence is not a JSON object"
        )
    if payload.get("kind") != "preparation-run-result":
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED, "result evidence kind mismatch"
        )
    result_payload = payload.get("result")
    if not isinstance(result_payload, dict):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED, "result evidence body missing"
        )
    if _canonical_sha256(result_payload) != payload.get("result_sha256"):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED, "result evidence SHA mismatch after reload"
        )
    if expected_result is not None and result_payload != expected_result.to_dict():
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "reloaded result differs from in-memory result",
        )
    candidates = result_payload.get("candidates")
    if not isinstance(candidates, list):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED, "result candidates are missing after reload"
        )
    candidate_ids: list[str] = []
    counts = {"COMPLETED": 0, "FAILED": 0, "NOT_RUN": 0}
    for row in candidates:
        if not isinstance(row, dict):
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED, "candidate row is not an object"
            )
        candidate_ids.append(row.get("candidate_id"))
        status = row.get("status")
        if status not in counts:
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED,
                f"unknown candidate status after reload: {status!r}",
            )
        counts[status] += 1
        if row.get("contract") != RUNNER_CONTRACT:
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED, "candidate contract mismatch after reload"
            )
        for coords_key, sha_key in (
            ("raw_coordinates", "raw_coordinate_sha256"),
            ("prepared_coordinates", "prepared_coordinate_sha256"),
        ):
            coords = row.get(coords_key)
            sha = row.get(sha_key)
            if coords is None:
                if sha is not None:
                    raise prep.PreparationError(
                        RELOAD_VERIFICATION_FAILED,
                        f"{sha_key} present without coordinates after reload",
                    )
                continue
            positions = _coordinates_from_payload(coords, coords_key)
            if prep._coordinates_digest(positions) != sha:
                raise prep.PreparationError(
                    RELOAD_VERIFICATION_FAILED,
                    f"{coords_key} array SHA mismatch after reload",
                )
            atom_order = row.get(
                "raw_atom_order"
                if coords_key == "raw_coordinates"
                else "prepared_atom_order"
            )
            if not isinstance(atom_order, list) or len(atom_order) != len(positions):
                raise prep.PreparationError(
                    RELOAD_VERIFICATION_FAILED,
                    f"{coords_key} atom order length mismatch after reload",
                )
    if expected_result is not None:
        expected_ids = [row.candidate_id for row in expected_result.candidates]
        if candidate_ids != expected_ids:
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED, "candidate row order changed after reload"
            )
    if len(set(candidate_ids)) != len(candidate_ids):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED, "duplicate candidate rows after reload"
        )
    if (
        counts["COMPLETED"] != result_payload.get("completed_count")
        or counts["FAILED"] != result_payload.get("failed_count")
        or counts["NOT_RUN"] != result_payload.get("not_run_count")
        or len(candidates) != result_payload.get("candidate_count")
        or result_payload.get("attempted_count")
        != counts["COMPLETED"] + counts["FAILED"]
    ):
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "candidate count accounting mismatch after reload",
        )
    expected_binding = (
        compute_preparation_binding_sha256(
            approval_id=result_payload.get("approval_id", ""),
            preparation_policy=result_payload.get("preparation_policy", ""),
            receptor_system_sha256=result_payload.get("receptor_system_sha256", ""),
            receptor_coordinates_sha256=result_payload.get(
                "receptor_coordinates_sha256", ""
            ),
            reference_coordinates_sha256=result_payload.get(
                "reference_coordinates_sha256", ""
            ),
            reference_mapping_sha256=result_payload.get("reference_mapping_sha256", ""),
            candidates=candidates,
        )
        if result_payload.get("status") == "COMPLETED"
        else None
    )
    if result_payload.get("preparation_binding_sha256") != expected_binding:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "preparation binding SHA mismatch after reload",
        )
    if payload.get("preparation_binding_sha256") != expected_binding:
        raise prep.PreparationError(
            RELOAD_VERIFICATION_FAILED,
            "result preparation binding SHA mismatch after reload",
        )
    return payload


def verify_result_evidence_file(
    path: Path, *, expected_result: PreparationRunResult | None = None
) -> dict[str, Any]:
    """Structural reload verification usable by a supervising parent process."""

    return _reload_verify_result_file(path, expected_result=expected_result)


class SF1APreparationRunner:
    """SF-1A preparation runner with approval, binding and limit gating."""

    def __init__(
        self,
        approval: SF1AApprovalArtifact | None,
        *,
        binding_inputs: SF1ABindingInputs | None = None,
        claim_path: str | os.PathLike[str] | None = None,
        output_dir: str | os.PathLike[str] | None = None,
        policy: str = prep.PRESERVE_EXPLICIT_H,
        approval_sha256: str | None = None,
        resource_limit: SF1AResourceLimit | None = None,
        clock: Callable[[], float] | None = None,
        memory_reader: Callable[[], int] | None = None,
        enforce_address_space_limit: bool = False,
        synthetic_qa: bool = False,
        source_paths: Mapping[str, str | os.PathLike[str]] | None = None,
        pre_candidate_hook: Callable[[], None] | None = None,
    ) -> None:
        if approval_sha256 is not None:
            _require_approval_sha256(approval_sha256, "approval_sha256")
        self.approval = approval
        self.binding_inputs = binding_inputs
        self.claim_path = claim_path
        self.output_dir = output_dir
        self.policy = policy
        self.approval_sha256 = approval_sha256
        self.resource_limit = resource_limit
        self.clock = clock
        self.memory_reader = memory_reader
        self.enforce_address_space_limit = enforce_address_space_limit
        self.synthetic_qa = bool(synthetic_qa)
        self.source_paths = source_paths
        self.pre_candidate_hook = pre_candidate_hook
        self._applied_resource_limit: SF1AResourceLimit | None = None

    def preflight(self) -> PreflightResult:
        return preflight_runner(
            self.approval,
            binding_inputs=self.binding_inputs,
            claim_path=self.claim_path,
            output_dir=self.output_dir,
            policy=self.policy,
            synthetic_qa=self.synthetic_qa,
            source_paths=self.source_paths,
        )

    def _make_record(
        self,
        *,
        candidate_id: str,
        status: str,
        status_detail: str,
        casf_sha: str,
        mapping_sha: str,
        policy: str,
        raw_coordinates: tuple[tuple[float, float, float], ...] | None,
        prepared_coordinates: tuple[tuple[float, float, float], ...] | None,
        raw_order: tuple[str, ...] | None,
        prepared_order: tuple[str, ...] | None,
        hydrogen_parent_map: tuple[tuple[int, int], ...] | None,
        prepared_ligand_sha256: str | None,
        receptor_sha: str,
        reference_sha: str,
        reference_mapping_sha: str,
        reload_verified: bool,
        failure: CandidateFailure | None,
        pocket_diagnostics: dict[str, Any] | None,
        resource: SF1AResourceLimit,
        hydrogen_geometry: dict[str, Any] | None = None,
    ) -> CandidateExecutionRecord:
        return CandidateExecutionRecord(
            candidate_id=candidate_id,
            status=status,
            status_detail=status_detail,
            casf_file_sha256=casf_sha,
            rev7_mapping_sha256=mapping_sha,
            preparation_policy=policy,
            raw_coordinates=raw_coordinates,
            prepared_coordinates=prepared_coordinates,
            raw_coordinate_sha256=(
                prep._coordinates_digest(raw_coordinates)
                if raw_coordinates is not None
                else None
            ),
            prepared_coordinate_sha256=(
                prep._coordinates_digest(prepared_coordinates)
                if prepared_coordinates is not None
                else None
            ),
            raw_atom_order=raw_order,
            prepared_atom_order=prepared_order,
            hydrogen_parent_map=hydrogen_parent_map,
            prepared_ligand_sha256=prepared_ligand_sha256,
            receptor_coordinates_sha256=receptor_sha,
            reference_coordinates_sha256=reference_sha,
            reference_mapping_sha256=reference_mapping_sha,
            wall_elapsed_seconds=resource.elapsed(),
            peak_rss_bytes=resource.peak_rss_bytes(),
            reload_verified=reload_verified,
            failure=failure,
            pocket_diagnostics=pocket_diagnostics,
            hydrogen_geometry=hydrogen_geometry,
        )

    def run(self) -> PreparationRunResult:
        gate = self.preflight()
        if not gate.ready:
            code = gate.refusals[0].split(":", 1)[0]
            raise prep.PreparationError(code, "; ".join(gate.refusals))
        approval = self.approval
        assert isinstance(approval, SF1AApprovalArtifact)
        assert isinstance(self.binding_inputs, SF1ABindingInputs)
        assert self.claim_path is not None and self.output_dir is not None
        try:
            with _synthetic_anchor_scope(approval, enabled=self.synthetic_qa):
                return self._run_preflighted()
        finally:
            applied = self._applied_resource_limit
            self._applied_resource_limit = None
            if applied is not None:
                applied.restore_address_space_limit()

    def _run_preflighted(self) -> PreparationRunResult:
        approval = self.approval
        assert isinstance(approval, SF1AApprovalArtifact)
        binding_inputs = self.binding_inputs
        assert isinstance(binding_inputs, SF1ABindingInputs)
        assert self.claim_path is not None and self.output_dir is not None

        if self.resource_limit is not None:
            resource = self.resource_limit
        else:
            resource = SF1AResourceLimit(
                wall_time_limit_seconds=approval.wall_time_limit_seconds,
                address_space_limit_bytes=approval.address_space_limit_bytes,
                clock=self.clock,
                memory_reader=self.memory_reader,
            )
        resource.start()
        if self.enforce_address_space_limit:
            # Fail closed before the claim is consumed or any input is loaded.
            resource.apply_address_space_limit()
            self._applied_resource_limit = resource

        approval_digest = (
            self.approval_sha256
            if self.approval_sha256 is not None
            else _canonical_sha256(approval.to_dict())
        )
        claim_receipt = claim_single_use(
            self.claim_path,
            approval.approval_id,
            approval_sha256=approval_digest,
            approval_nonce=approval.approval_nonce,
        )
        output_dir = Path(os.fspath(self.output_dir))
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise prep.PreparationError(
                PERSISTENCE_FAILED, f"cannot create output directory: {exc}"
            ) from exc
        if not output_dir.is_dir():
            raise prep.PreparationError(
                PERSISTENCE_FAILED, "output path is not a directory"
            )
        approval_path = output_dir / "approval.json"
        _write_json(approval_path, approval.to_dict())
        if _read_json(approval_path) != approval.to_dict():
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED, "approval artifact reload mismatch"
            )
        candidate_dir = output_dir / "candidate_arrays"
        candidate_ids = list(approval.candidate_ids)

        def write_progress(
            phase: str,
            *,
            rows: Sequence[CandidateExecutionRecord] = (),
            attempted_count: int = 0,
            completed_count: int = 0,
            failed_count: int = 0,
            abort_code: str | None = None,
            abort_message: str | None = None,
            failures_seq: Sequence[CandidateFailure] = (),
            receptor_system_sha256: str | None = None,
            receptor_coordinates_sha256: str | None = None,
            reference_coordinates_sha256: str | None = None,
        ) -> None:
            metrics = resource.metrics()
            # Every progress checkpoint records the full candidate set.  A
            # supervisor kill can land at any instant, so any candidate that
            # has neither completed nor failed yet is explicitly NOT_RUN.
            progress_rows: list[CandidateExecutionRecord] = list(rows)
            seen_ids = {row.candidate_id for row in progress_rows}
            for remaining_id in candidate_ids:
                if remaining_id in seen_ids:
                    continue
                progress_rows.append(
                    self._make_record(
                        candidate_id=remaining_id,
                        status="NOT_RUN",
                        status_detail="NOT_RUN: not processed before run ended",
                        casf_sha=approval.casf_file_sha256_by_candidate.get(
                            remaining_id, ""
                        ),
                        mapping_sha=approval.rev7_mapping_sha256_by_candidate.get(
                            remaining_id, ""
                        ),
                        policy=self.policy,
                        raw_coordinates=None,
                        prepared_coordinates=None,
                        raw_order=None,
                        prepared_order=None,
                        hydrogen_parent_map=None,
                        prepared_ligand_sha256=None,
                        receptor_sha=receptor_coordinates_sha256 or "",
                        reference_sha=reference_coordinates_sha256 or "",
                        reference_mapping_sha=approval.reference_mapping_sha256,
                        reload_verified=False,
                        failure=None,
                        pocket_diagnostics=None,
                        resource=resource,
                    )
                )
            progress: dict[str, Any] = {
                "contract": RUNNER_CONTRACT,
                "kind": "preparation-run-progress",
                "approval_id": approval.approval_id,
                "preparation_policy": self.policy,
                "candidate_ids": list(candidate_ids),
                "candidate_count": len(candidate_ids),
                "phase": phase,
                "status": "RUNNING",
                "attempted_count": attempted_count,
                "completed_count": completed_count,
                "failed_count": failed_count,
                "not_run_count": sum(
                    1 for row in progress_rows if row.status == "NOT_RUN"
                ),
                "candidates": [row.to_dict() for row in progress_rows],
                "failures": [failure.to_dict() for failure in failures_seq],
                "abort_code": abort_code,
                "abort_message": abort_message,
                "receptor_system_sha256": receptor_system_sha256,
                "receptor_coordinates_sha256": receptor_coordinates_sha256,
                "reference_coordinates_sha256": reference_coordinates_sha256,
                "reference_mapping_sha256": approval.reference_mapping_sha256,
                "claim_receipt": claim_receipt.to_dict(),
                "resource_metrics": metrics,
                "wall_time_limit_seconds": approval.wall_time_limit_seconds,
                "peak_rss_bytes": metrics["peak_rss_bytes"],
                "address_space_limit_bytes": approval.address_space_limit_bytes,
                "address_space_limit_kind": ADDRESS_SPACE_LIMIT_KIND,
                "observed_memory_kind": OBSERVED_MEMORY_KIND,
                "address_space_limit_enforced": metrics["address_space_limit_enforced"],
                "applied_soft_limit_bytes": metrics["applied_soft_limit_bytes"],
                "applied_hard_limit_bytes": metrics["applied_hard_limit_bytes"],
                "output_dir": str(output_dir),
                "hydrogen_geometry": hydrogen_geometry_entries(progress_rows),
                "hydrogen_geometry_status": summarize_hydrogen_geometry(progress_rows),
                "sf1b_called": False,
                "sf1c_called": False,
                "sf1b_calls": 0,
                "sf1c_calls": 0,
                "native_scorer_calls": 0,
            }
            progress["progress_sha256"] = _canonical_sha256(progress)
            _write_json_replace(output_dir / "progress.json", progress)

        # Incremental claim checkpoint: survives an external wall-time kill.
        write_progress("claimed")

        # Frozen complex -> common receptor (Mol1 pocket diagnostics only).
        try:
            complex_input = binding_inputs.complex_provider.load()
        except prep.PreparationError:
            raise
        except Exception as exc:
            raise prep.PreparationError(
                REAL_CASF_LOADING_BLOCKED,
                f"frozen complex provider failed: {exc}",
            ) from exc
        if not isinstance(complex_input, FrozenComplexInput):
            raise prep.PreparationError(
                CASF_TUPLE_INVALID, "complex provider did not return FrozenComplexInput"
            )
        if complex_input.complex_file_sha256 != approval.frame_complex_sha256:
            raise prep.PreparationError(
                FRAME_COMPLEX_SHA_MISMATCH,
                "frozen complex SHA differs from approval/frozen anchor",
            )
        if complex_input.frame_freeze_sha256 != approval.frame_freeze_sha256:
            raise prep.PreparationError(
                FRAME_FREEZE_SHA_MISMATCH,
                "frame freeze SHA differs from approval/frozen anchor",
            )
        if complex_input.reference_mapping_sha256 != approval.reference_mapping_sha256:
            raise prep.PreparationError(
                REFERENCE_MAPPING_SHA_MISMATCH,
                "reference mapping SHA differs from approval/frozen anchor",
            )
        # Re-verify runtime/source pins immediately before any candidate work.
        verify_source_bindings(approval, source_paths=self.source_paths)

        receptor_raw_positions = _positions(complex_input.receptor_molecule)
        pocket_indices = prep._validate_pocket_indices(
            complex_input.pocket_atom_indices,
            complex_input.receptor_molecule.GetNumAtoms(),
        )
        receptor_record = prep.prepare_common_receptor(
            prep.ReceptorInput(
                target_id=prep.TARGET_ID,
                molecule=complex_input.receptor_molecule,
                pocket_atom_indices=pocket_indices,
            )
        )
        receptor_positions = _positions(receptor_record.molecule)
        receptor_coordinate_sha = prep._coordinates_digest(receptor_positions)
        if receptor_coordinate_sha != receptor_record.receptor_coordinates_sha256:
            raise prep.PreparationError(
                prep.HEAVY_ATOM_COORDINATE_CHANGED,
                "prepared receptor coordinates changed during preparation",
            )
        reference_positions = _positions(
            complex_input.reference_molecule,
            candidate_id=prep.REFERENCE_LIGAND_KEY,
        )
        reference_order = _element_order(complex_input.reference_molecule)
        reference_heavy = _heavy_indices(
            complex_input.reference_molecule, candidate_id=prep.REFERENCE_LIGAND_KEY
        )
        reference_hydrogens = complex_input.reference_molecule.GetNumAtoms() - len(
            reference_heavy
        )
        if (
            len(reference_heavy) != prep.REFERENCE_LIGAND_ATOM_COUNT
            or reference_hydrogens != 0
        ):
            raise prep.PreparationError(
                prep.ATOM_COUNT_MISMATCH,
                "frozen reference ligand must be an 18-heavy-atom explicit-H-free molecule",
            )
        reference_heavy_order = tuple(
            reference_order[index] for index in reference_heavy
        )
        if _element_counts(reference_heavy_order) != (
            ("C", 15),
            ("N", 2),
            ("O", 1),
        ):
            raise prep.PreparationError(
                prep.ELEMENT_COMPOSITION_MISMATCH,
                "frozen reference ligand heavy composition differs from C15N2O",
            )
        reference_sha = prep._coordinates_digest(reference_positions)
        reference_record = prep.default_1gpk_reference()
        receptor_artifact = artifact_store.write_receptor_artifact_with_record(
            output_dir / "receptor", receptor_record
        )
        reference_artifact = artifact_store.write_reference_artifact(
            output_dir / "reference",
            complex_input.reference_molecule,
            reference_record,
        )

        try:
            candidate_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise prep.PreparationError(
                PERSISTENCE_FAILED, f"cannot create candidate directory: {exc}"
            ) from exc

        def pending_rows(
            prefix_rows: Sequence[CandidateExecutionRecord],
        ) -> list[CandidateExecutionRecord]:
            """Processed rows plus explicit NOT_RUN placeholders for the rest."""

            rows = list(prefix_rows)
            for remaining_id in candidate_ids[len(rows) :]:
                rows.append(
                    self._make_record(
                        candidate_id=remaining_id,
                        status="NOT_RUN",
                        status_detail=("NOT_RUN: pending at checkpoint; not processed"),
                        casf_sha=approval.casf_file_sha256_by_candidate.get(
                            remaining_id, ""
                        ),
                        mapping_sha=approval.rev7_mapping_sha256_by_candidate.get(
                            remaining_id, ""
                        ),
                        policy=self.policy,
                        raw_coordinates=None,
                        prepared_coordinates=None,
                        raw_order=None,
                        prepared_order=None,
                        hydrogen_parent_map=None,
                        prepared_ligand_sha256=None,
                        receptor_sha=receptor_coordinate_sha,
                        reference_sha=reference_sha,
                        reference_mapping_sha=approval.reference_mapping_sha256,
                        reload_verified=False,
                        failure=None,
                        pocket_diagnostics=None,
                        resource=resource,
                    )
                )
            return rows

        write_progress(
            "receptor_reference_prepared",
            rows=pending_rows(()),
            receptor_system_sha256=receptor_record.receptor_system_sha256,
            receptor_coordinates_sha256=receptor_coordinate_sha,
            reference_coordinates_sha256=reference_sha,
        )

        if self.pre_candidate_hook is not None and self.synthetic_qa:
            # Synthetic-QA-only seam (e.g. the SF1A_SYNTHETIC_DELAY_SECONDS
            # supervisor-timeout test). Never honored in the non-synthetic path.
            self.pre_candidate_hook()

        attempted = 0
        completed = 0
        failed = 0
        candidates: list[CandidateExecutionRecord] = []
        failures: list[CandidateFailure] = []
        prepared_candidates: list[Any] = []
        ligand_artifacts: dict[str, dict[str, Any]] = {}
        abort_code: str | None = None
        abort_message: str | None = None

        for position, candidate_id in enumerate(candidate_ids):
            attempted += 1
            pin = binding_inputs.candidate_set.pin_for(candidate_id)
            expected_casf = approval.casf_file_sha256_by_candidate[candidate_id]
            expected_mapping = approval.rev7_mapping_sha256_by_candidate[candidate_id]
            try:
                if pin.casf_file_sha256 != expected_casf:
                    raise prep.PreparationError(
                        prep.CASF_FILE_SHA_MISMATCH,
                        f"candidate set CASF pin for {candidate_id} differs from approval",
                        candidate_id=candidate_id,
                    )
                if pin.rev7_mapping_sha256 != expected_mapping:
                    raise prep.PreparationError(
                        prep.REV7_MAPPING_SHA_MISMATCH,
                        f"candidate set mapping pin for {candidate_id} differs from approval",
                        candidate_id=candidate_id,
                    )
                resource.check("before_candidate", candidate_id=candidate_id)
                try:
                    casf_tuple = binding_inputs.casf_loader.load(
                        candidate_id=candidate_id, expected_sha256=expected_casf
                    )
                except prep.PreparationError:
                    raise
                except Exception as exc:
                    raise prep.PreparationError(
                        REAL_CASF_LOADING_BLOCKED,
                        f"CASF loader seam failed for {candidate_id}: {exc}",
                        candidate_id=candidate_id,
                    ) from exc
                if not isinstance(casf_tuple, CASFTwoMolTuple):
                    raise prep.PreparationError(
                        CASF_TUPLE_INVALID,
                        "CASF loader did not return a CASFTwoMolTuple",
                        candidate_id=candidate_id,
                    )
                if casf_tuple.candidate_id != candidate_id:
                    raise prep.PreparationError(
                        CASF_TUPLE_INVALID,
                        f"CASF tuple candidate id {casf_tuple.candidate_id!r} does not match {candidate_id}",
                        candidate_id=candidate_id,
                    )
                if casf_tuple.file_sha256 != expected_casf:
                    raise prep.PreparationError(
                        prep.CASF_FILE_SHA_MISMATCH,
                        f"CASF tuple file SHA for {candidate_id} differs from frozen anchor",
                        candidate_id=candidate_id,
                    )
                # Mol0 must be the ligand; Mol1 is diagnostics only.
                if casf_tuple.ligand_molecule is None:
                    raise prep.PreparationError(
                        LIGAND_ROLE_INVALID,
                        "Mol0 ligand is missing",
                        candidate_id=candidate_id,
                    )
                _verify_pocket_distinct(
                    casf_tuple.ligand_molecule, casf_tuple.pocket_molecule
                )
                _verify_ligand_role(
                    casf_tuple.ligand_molecule,
                    candidate_id=candidate_id,
                    policy=self.policy,
                )
                pocket_diagnostics = _pocket_diagnostics(casf_tuple.pocket_molecule)

                raw_positions = _positions(
                    casf_tuple.ligand_molecule, candidate_id=candidate_id
                )
                raw_order = _element_order(casf_tuple.ligand_molecule)
                heavy_order = tuple(
                    raw_order[index]
                    for index in _heavy_indices(
                        casf_tuple.ligand_molecule, candidate_id=candidate_id
                    )
                )
                expectations = prep.expected_1gpk_candidate_expectations(candidate_id)
                record = prep.CASFCandidateRecord(
                    candidate_id=candidate_id,
                    target_id=prep.TARGET_ID,
                    molecule=casf_tuple.ligand_molecule,
                    rev7_mapping_sha256=pin.rev7_mapping_sha256,
                    expected_heavy_atom_count=expectations["expected_heavy_atom_count"],
                    expected_heavy_atom_order=heavy_order,
                    expected_element_counts=expectations["expected_element_counts"],
                    expected_net_charge=expectations["expected_net_charge"],
                    casf_file_sha256=expected_casf,
                    expected_hydrogen_atom_count=expectations[
                        "expected_hydrogen_atom_count"
                    ],
                    expected_total_atom_count=expectations["expected_total_atom_count"],
                    rev7_proposal_sha256=None,
                )
                prepared = prep.prepare_ligand(record, policy=self.policy)
                prepared_sha = prep.prepared_ligand_sha256(prepared)
                prepared_positions = _positions(
                    prepared.molecule, candidate_id=candidate_id
                )
                artifact_payload: dict[str, Any] = {
                    "contract": RUNNER_CONTRACT,
                    "kind": "candidate-coordinate-evidence",
                    "candidate_id": candidate_id,
                    "preparation_policy": prepared.preparation_policy,
                    "casf_file_sha256": expected_casf,
                    "rev7_mapping_sha256": expected_mapping,
                    "raw_coordinates": _coordinates_payload(raw_positions),
                    "prepared_coordinates": _coordinates_payload(prepared_positions),
                    "raw_coordinate_sha256": prep._coordinates_digest(raw_positions),
                    "prepared_coordinate_sha256": prep._coordinates_digest(
                        prepared_positions
                    ),
                    "raw_atom_order": list(raw_order),
                    "prepared_atom_order": list(prepared.atom_order),
                    "heavy_atom_indices": list(prepared.heavy_atom_indices),
                    "hydrogen_parent_map": [
                        [int(h), int(p)] for h, p in prepared.hydrogen_parent_map
                    ],
                    "hydrogen_parent_map_sha256": prepared.hydrogen_parent_map_sha256,
                    "prepared_ligand_sha256": prepared_sha,
                    "prepared_record": prepared.to_dict(),
                }
                artifact_payload["evidence_sha256"] = _canonical_sha256(
                    artifact_payload
                )
                artifact_path = candidate_dir / f"{candidate_id}.json"
                try:
                    _write_json(artifact_path, artifact_payload)
                except prep.PreparationError as exc:
                    if exc.code == PERSISTENCE_FAILED:
                        raise prep.PreparationError(
                            CANDIDATE_ARTIFACT_PERSISTENCE_FAILED,
                            f"candidate coordinate evidence save failed: {exc}",
                            candidate_id=candidate_id,
                        ) from exc
                    raise
                reloaded_raw, reloaded_prepared, _ = _verify_candidate_artifact(
                    artifact_path,
                    candidate_id=candidate_id,
                    expected_prepared=prepared,
                    expected_raw_coordinates=raw_positions,
                    expected_raw_order=raw_order,
                    prepared_sha=prepared_sha,
                )
                if reloaded_prepared != prepared_positions:
                    raise prep.PreparationError(
                        RELOAD_VERIFICATION_FAILED,
                        "reloaded prepared coordinates differ from in-memory coordinates",
                        candidate_id=candidate_id,
                    )
                if reloaded_raw != raw_positions:
                    raise prep.PreparationError(
                        RELOAD_VERIFICATION_FAILED,
                        "reloaded raw coordinates differ from in-memory source",
                        candidate_id=candidate_id,
                    )
                try:
                    candidate_ligand_artifact = (
                        artifact_store.write_ligand_artifact_with_record(
                            output_dir / "ligands" / candidate_id, prepared
                        )
                    )
                except prep.PreparationError as exc:
                    if exc.code == artifact_store.ARTIFACT_STORE_FAILED:
                        raise prep.PreparationError(
                            CANDIDATE_ARTIFACT_PERSISTENCE_FAILED,
                            f"candidate ligand artifact save failed: {exc}",
                            candidate_id=candidate_id,
                        ) from exc
                    raise
                resource.check("after_candidate", candidate_id=candidate_id)
                prepared_candidates.append(prepared)
                ligand_artifacts[candidate_id] = candidate_ligand_artifact
                completed += 1
                candidates.append(
                    self._make_record(
                        candidate_id=candidate_id,
                        status="COMPLETED",
                        status_detail="completed",
                        casf_sha=expected_casf,
                        mapping_sha=expected_mapping,
                        policy=prepared.preparation_policy,
                        raw_coordinates=raw_positions,
                        prepared_coordinates=prepared_positions,
                        raw_order=raw_order,
                        prepared_order=prepared.atom_order,
                        hydrogen_parent_map=prepared.hydrogen_parent_map,
                        prepared_ligand_sha256=prepared_sha,
                        receptor_sha=receptor_coordinate_sha,
                        reference_sha=reference_sha,
                        reference_mapping_sha=approval.reference_mapping_sha256,
                        reload_verified=True,
                        failure=None,
                        pocket_diagnostics=pocket_diagnostics,
                        resource=resource,
                        hydrogen_geometry=prepared.hydrogen_geometry,
                    )
                )
            except prep.PreparationError as exc:
                if exc.code in PERSISTENCE_ABORT_CODES:
                    raise
                failed += 1
                failure = CandidateFailure(
                    candidate_id=candidate_id,
                    error_code=exc.code,
                    message=str(exc),
                    stage="preparation",
                )
                failures.append(failure)
                candidates.append(
                    self._make_record(
                        candidate_id=candidate_id,
                        status="FAILED",
                        status_detail=exc.code,
                        casf_sha=expected_casf,
                        mapping_sha=expected_mapping,
                        policy=self.policy,
                        raw_coordinates=None,
                        prepared_coordinates=None,
                        raw_order=None,
                        prepared_order=None,
                        hydrogen_parent_map=None,
                        prepared_ligand_sha256=None,
                        receptor_sha=receptor_coordinate_sha,
                        reference_sha=reference_sha,
                        reference_mapping_sha=approval.reference_mapping_sha256,
                        reload_verified=False,
                        failure=failure,
                        pocket_diagnostics=None,
                        resource=resource,
                        hydrogen_geometry=exc.hydrogen_geometry,
                    )
                )
                if exc.code in RUN_ABORT_CODES:
                    abort_code = exc.code
                    abort_message = str(exc)
                    for remaining_id in candidate_ids[position + 1 :]:
                        remaining_casf = approval.casf_file_sha256_by_candidate.get(
                            remaining_id, ""
                        )
                        remaining_mapping = (
                            approval.rev7_mapping_sha256_by_candidate.get(
                                remaining_id, ""
                            )
                        )
                        candidates.append(
                            self._make_record(
                                candidate_id=remaining_id,
                                status="NOT_RUN",
                                status_detail=(f"NOT_RUN: run aborted by {abort_code}"),
                                casf_sha=remaining_casf,
                                mapping_sha=remaining_mapping,
                                policy=self.policy,
                                raw_coordinates=None,
                                prepared_coordinates=None,
                                raw_order=None,
                                prepared_order=None,
                                hydrogen_parent_map=None,
                                prepared_ligand_sha256=None,
                                receptor_sha=receptor_coordinate_sha,
                                reference_sha=reference_sha,
                                reference_mapping_sha=approval.reference_mapping_sha256,
                                reload_verified=False,
                                failure=None,
                                pocket_diagnostics=None,
                                resource=resource,
                            )
                        )
                    break

            # Candidate-boundary checkpoint: completed/failed rows are already
            # durable; every unprocessed candidate is explicitly NOT_RUN.
            write_progress(
                f"after_candidate_{position + 1}",
                rows=pending_rows(candidates),
                attempted_count=attempted,
                completed_count=completed,
                failed_count=failed,
                abort_code=abort_code,
                abort_message=abort_message,
                failures_seq=failures,
                receptor_system_sha256=receptor_record.receptor_system_sha256,
                receptor_coordinates_sha256=receptor_coordinate_sha,
                reference_coordinates_sha256=reference_sha,
            )

        write_progress(
            "candidates_finished",
            rows=pending_rows(candidates),
            attempted_count=attempted,
            completed_count=completed,
            failed_count=failed,
            abort_code=abort_code,
            abort_message=abort_message,
            failures_seq=failures,
            receptor_system_sha256=receptor_record.receptor_system_sha256,
            receptor_coordinates_sha256=receptor_coordinate_sha,
            reference_coordinates_sha256=reference_sha,
        )

        not_run = sum(1 for row in candidates if row.status == "NOT_RUN")
        if abort_code is None:
            try:
                resource.check("final")
            except prep.PreparationError as exc:
                if exc.code in PERSISTENCE_ABORT_CODES:
                    raise
                abort_code = exc.code
                abort_message = str(exc)

        if abort_code is not None:
            status = "ABORTED"
        elif failed == 0:
            status = "COMPLETED"
        elif completed > 0:
            status = "PARTIAL"
        else:
            status = "FAILED"

        # Fail closed: a partial/failed/aborted run must not publish an SF-1A
        # preparation binding that downstream could mistake for a complete set.
        preparation_binding_sha = (
            compute_preparation_binding_sha256(
                approval_id=approval.approval_id,
                preparation_policy=self.policy,
                receptor_system_sha256=receptor_record.receptor_system_sha256,
                receptor_coordinates_sha256=receptor_coordinate_sha,
                reference_coordinates_sha256=reference_sha,
                reference_mapping_sha256=approval.reference_mapping_sha256,
                candidates=candidates,
            )
            if status == "COMPLETED"
            else None
        )

        write_progress(
            "finalizing",
            rows=pending_rows(candidates),
            attempted_count=attempted,
            completed_count=completed,
            failed_count=failed,
            abort_code=abort_code,
            abort_message=abort_message,
            failures_seq=failures,
            receptor_system_sha256=receptor_record.receptor_system_sha256,
            receptor_coordinates_sha256=receptor_coordinate_sha,
            reference_coordinates_sha256=reference_sha,
        )

        # Receptor/reference evidence with reload verification.
        receptor_payload = {
            "contract": RUNNER_CONTRACT,
            "kind": "receptor-reference-coordinate-evidence",
            "candidate_id": None,
            "receptor_atom_count": receptor_record.receptor_atom_count,
            "receptor_atom_order": list(receptor_record.receptor_atom_order),
            "raw_coordinates": _coordinates_payload(receptor_raw_positions),
            "prepared_coordinates": _coordinates_payload(receptor_positions),
            "raw_coordinate_sha256": prep._coordinates_digest(receptor_raw_positions),
            "prepared_coordinate_sha256": receptor_coordinate_sha,
            "receptor_system_sha256": receptor_record.receptor_system_sha256,
            "pocket_atom_indices": list(receptor_record.pocket_atom_indices),
            "pocket_definition_sha256": receptor_record.pocket_definition_sha256,
            "reference_atom_count": prep.REFERENCE_LIGAND_ATOM_COUNT,
            "reference_atom_order": list(reference_order),
            "reference_coordinates": _coordinates_payload(reference_positions),
            "reference_coordinate_sha256": reference_sha,
            "reference_mapping_sha256": approval.reference_mapping_sha256,
        }
        receptor_payload["evidence_sha256"] = _canonical_sha256(receptor_payload)
        receptor_evidence_path = output_dir / "receptor_reference.json"
        _write_json(receptor_evidence_path, receptor_payload)
        reloaded_receptor = _read_json(receptor_evidence_path)
        if not isinstance(reloaded_receptor, dict):
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED, "receptor evidence reload failed"
            )
        receptor_reload_sha = _canonical_sha256(
            {
                key: value
                for key, value in reloaded_receptor.items()
                if key != "evidence_sha256"
            }
        )
        if receptor_reload_sha != reloaded_receptor.get("evidence_sha256"):
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED, "receptor evidence SHA mismatch"
            )
        if (
            prep._coordinates_digest(
                _coordinates_from_payload(
                    reloaded_receptor["raw_coordinates"], "raw_coordinates"
                )
            )
            != prep._coordinates_digest(receptor_raw_positions)
            or prep._coordinates_digest(
                _coordinates_from_payload(
                    reloaded_receptor["prepared_coordinates"], "prepared_coordinates"
                )
            )
            != receptor_coordinate_sha
            or _coordinates_from_payload(
                reloaded_receptor["reference_coordinates"],
                "reference_coordinates",
            )
            != reference_positions
        ):
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED, "receptor/reference reload SHA mismatch"
            )

        metrics = resource.metrics()
        geometry_entries = hydrogen_geometry_entries(candidates)
        geometry_status = summarize_hydrogen_geometry(candidates)
        result = PreparationRunResult(
            contract=RUNNER_CONTRACT,
            approval_id=approval.approval_id,
            status=status,
            preparation_policy=self.policy,
            attempted_count=attempted,
            completed_count=completed,
            failed_count=failed,
            not_run_count=not_run,
            candidate_count=len(candidate_ids),
            candidates=tuple(candidates),
            failures=tuple(failures),
            receptor_system_sha256=receptor_record.receptor_system_sha256,
            receptor_coordinates_sha256=receptor_coordinate_sha,
            reference_coordinates_sha256=reference_sha,
            reference_mapping_sha256=approval.reference_mapping_sha256,
            preparation_binding_sha256=preparation_binding_sha,
            claim_receipt=claim_receipt,
            abort_code=abort_code,
            abort_message=abort_message,
            wall_elapsed_seconds=metrics["wall_elapsed_seconds"],
            wall_time_limit_seconds=metrics["wall_time_limit_seconds"],
            peak_rss_bytes=metrics["peak_rss_bytes"],
            address_space_limit_bytes=metrics["address_space_limit_bytes"],
            scorer_called=False,
            scorer_status=RUNNER_SCORER_STATUS,
            evaluator_calls_before=EVALUATOR_CALLS_AT_WAVE7_AUTHORING,
            evaluator_calls_after=EVALUATOR_CALLS_AT_WAVE7_AUTHORING,
            output_dir=str(output_dir),
            address_space_limit_enforced=metrics["address_space_limit_enforced"],
            applied_soft_limit_bytes=metrics["applied_soft_limit_bytes"],
            applied_hard_limit_bytes=metrics["applied_hard_limit_bytes"],
            hydrogen_geometry=tuple(geometry_entries),
            hydrogen_geometry_status=geometry_status,
            sf1b_called=False,
            sf1c_called=False,
            sf1b_calls=0,
            sf1c_calls=0,
            native_scorer_calls=0,
        )
        failure_ledger: dict[str, Any] = {
            "contract": RUNNER_CONTRACT,
            "kind": "failure-accounting",
            "approval_id": approval.approval_id,
            "attempted_count": attempted,
            "completed_count": completed,
            "failed_count": failed,
            "not_run_count": not_run,
            "candidate_count": len(candidate_ids),
            "abort_code": abort_code,
            "abort_message": abort_message,
            "wall_elapsed_seconds": metrics["wall_elapsed_seconds"],
            "wall_time_limit_seconds": metrics["wall_time_limit_seconds"],
            "peak_rss_bytes": metrics["peak_rss_bytes"],
            "address_space_limit_bytes": metrics["address_space_limit_bytes"],
            "address_space_limit_kind": ADDRESS_SPACE_LIMIT_KIND,
            "observed_memory_kind": OBSERVED_MEMORY_KIND,
            "address_space_limit_enforced": metrics["address_space_limit_enforced"],
            "applied_soft_limit_bytes": metrics["applied_soft_limit_bytes"],
            "applied_hard_limit_bytes": metrics["applied_hard_limit_bytes"],
            "failures": [failure.to_dict() for failure in failures],
            "candidate_statuses": [
                {
                    "candidate_id": row.candidate_id,
                    "status": row.status,
                    "status_detail": row.status_detail,
                    "failure": row.failure.to_dict() if row.failure else None,
                }
                for row in candidates
            ],
            "no_automatic_regeneration": True,
        }
        failure_ledger["ledger_sha256"] = _canonical_sha256(failure_ledger)
        ledger_path = output_dir / "failure_ledger.json"
        _write_json(ledger_path, failure_ledger)
        reloaded_ledger = _read_json(ledger_path)
        if (
            not isinstance(reloaded_ledger, dict)
            or _canonical_sha256(
                {
                    key: value
                    for key, value in reloaded_ledger.items()
                    if key != "ledger_sha256"
                }
            )
            != reloaded_ledger.get("ledger_sha256")
            or reloaded_ledger != failure_ledger
        ):
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED, "failure ledger reload SHA mismatch"
            )

        claim_path_file = output_dir / "claim_receipt.json"
        claim_payload = claim_receipt.to_dict()
        _write_json(claim_path_file, claim_payload)
        reloaded_claim = _read_json(claim_path_file)
        if not isinstance(reloaded_claim, dict) or reloaded_claim != claim_payload:
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED, "claim receipt reload mismatch"
            )
        claim_body = {
            "contract": RUNNER_CONTRACT,
            "kind": "single-use-claim",
            "approval_id": reloaded_claim.get("approval_id"),
            "approval_sha256": reloaded_claim.get("approval_sha256"),
            "approval_nonce": reloaded_claim.get("approval_nonce"),
            "consumed": True,
        }
        if _canonical_sha256(claim_body) != reloaded_claim.get("claim_sha256"):
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED, "claim receipt SHA mismatch after reload"
            )
        on_disk_claim = _read_json(Path(os.fspath(self.claim_path)))
        if (
            not isinstance(on_disk_claim, dict)
            or on_disk_claim.get("claim_sha256") != reloaded_claim.get("claim_sha256")
            or on_disk_claim.get("approval_id") != reloaded_claim.get("approval_id")
            or on_disk_claim.get("approval_sha256")
            != reloaded_claim.get("approval_sha256")
            or on_disk_claim.get("approval_nonce")
            != reloaded_claim.get("approval_nonce")
        ):
            raise prep.PreparationError(
                RELOAD_VERIFICATION_FAILED,
                "claim receipt does not match the consumed claim file",
            )

        candidate_row_payloads = [row.to_dict() for row in candidates]
        failure_payloads = [failure.to_dict() for failure in failures]
        artifacts_block = artifact_store.build_result_artifact_reference(
            status=status,
            required_candidate_ids=approval.candidate_ids,
            candidate_entries=candidate_row_payloads,
            failures=failure_payloads,
            ligand_artifacts=ligand_artifacts,
            receptor_artifact=receptor_artifact,
            receptor_target_id=receptor_record.target_id,
            reference_artifact=reference_artifact,
            reference_record=reference_record,
        )
        result_payload = {
            "contract": RUNNER_CONTRACT,
            "kind": "preparation-run-result",
            "result": result.to_dict(),
            "scorer_status": result.scorer_status,
            "preparation_binding_sha256": preparation_binding_sha,
            "result_sha256": _canonical_sha256(result.to_dict()),
            "artifacts": artifacts_block,
        }
        result_path = output_dir / "result.json"
        _write_json(result_path, result_payload)
        _reload_verify_result_file(result_path, expected_result=result)
        artifact_store.write_artifact_manifest(
            output_dir,
            approval=approval,
            claim_receipt=claim_receipt,
            status=status,
            candidate_entries=candidate_row_payloads,
            failures=failure_payloads,
            ligand_artifacts=ligand_artifacts,
            receptor_artifact=receptor_artifact,
            receptor_target_id=receptor_record.target_id,
            reference_artifact=reference_artifact,
            reference_record=reference_record,
        )
        return result
