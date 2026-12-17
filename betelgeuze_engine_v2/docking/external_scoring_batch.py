"""Independent original/successor external scoring inputs, solver DI, and accounting.

This module is the R7-SF batch layer.  It never searches, minimises, or scores with a
real scorer.  The scoring dependency is injected through a strict seam; the only
scorer shipped here is a deterministic synthetic mock used by tests and evidence.

Invariants (see docs/r7/R7-SF-EXTERNAL-SCORING-CONTRACT.md):

* a batch belongs to exactly one :class:`ExternalScoringContext`; a candidate bound
  to a different context is rejected before any proposal exists;
* original and successor inputs are built only from geometry and identity, never
  from a parent score;
* every requested candidate occupies exactly one row, so the denominator is always
  ``pass + failed + not_run``;
* at most :data:`MAX_EXTERNAL_SCORE_CALLS_PER_TARGET` scorer calls are attempted, one
  per candidate, with no retry;
* a failed candidate never removes itself from the denominator.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import numbers
import struct
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from .external_pose_adapter import (
    ANGSTROM,
    IDENTITY_MISMATCH,
    INVALID_CANDIDATE,
    ORIGINAL_POSE,
    POCKET_CONTEXT_MISMATCH,
    SCORE_FAILED_PROPOSAL_VALIDATION,
    SOURCE_KINDS,
    SUCCESSOR,
    ExternalPoseAdapterError,
    ExternalPoseInput,
    adapt_external_pose,
)
from .external_scoring_context import (
    ExternalScoringContext,
    ExternalScoringContextMismatch,
    ExternalScoringContextError,
)

__all__ = [
    "BATCH_CONTRACT",
    "CALL_CAP_EXCEEDED",
    "COST_MODEL_ID",
    "EXTERNAL_SCORER_SEAM",
    "FAILED",
    "MAX_EXTERNAL_SCORE_CALLS_PER_TARGET",
    "NON_FINITE_SCORE",
    "NOT_RUN",
    "NOT_SCORED",
    "PASS",
    "SCORE_CONTRACT_VIOLATION",
    "SCORING_ERROR_CODES",
    "SCORED",
    "SCORE_FAILED",
    "SCORER_RAISED",
    "SEAM_CONTRACT",
    "ExternalScoringBatchError",
    "ExternalScoringBatchInput",
    "ExternalScoringBatchResult",
    "ExternalScoringCostEstimate",
    "ExternalScoringRow",
    "ExternalScorerSeamError",
    "ExternalScorerSeamReceipt",
    "MockExternalScorer",
    "build_external_scoring_batch",
    "estimate_external_scoring_cost",
    "make_external_pose_input",
    "score_external_batch",
    "validate_external_scorer",
]

BATCH_CONTRACT = "r7-sf-external-scoring-batch/1.0.0"
SEAM_CONTRACT = "r7-sf-external-scorer-seam/1.0.0"
EXTERNAL_SCORER_SEAM = SEAM_CONTRACT
COST_MODEL_ID = "r7-sf-external-score-cost/1.0.0"

#: One scorer instantiation and at most this many one-call candidates per target.
MAX_EXTERNAL_SCORE_CALLS_PER_TARGET = 64

PASS = "PASS"
FAILED = "FAILED"
NOT_RUN = "NOT_RUN"
ROW_STATUSES = frozenset({PASS, FAILED, NOT_RUN})

SCORED = "SCORED"
SCORE_FAILED = "SCORE_FAILED"
NOT_SCORED = "NOT_SCORED"
SCORE_STATUSES = frozenset({SCORED, SCORE_FAILED, NOT_SCORED})

PREP = "PREP"
SCORE = "SCORE"
CAP = "CAP"
NONE = "NONE"
STAGES = frozenset({PREP, SCORE, CAP, NONE})

CALL_CAP_EXCEEDED = "CALL_CAP_EXCEEDED"
SCORER_RAISED = "SCORER_RAISED"
SCORER_CONTRACT_VIOLATION = "SCORER_CONTRACT_VIOLATION"
NON_FINITE_SCORE = "NON_FINITE_SCORE"
SCORE_CONTRACT_VIOLATION = "SCORE_CONTRACT_VIOLATION"

SCORING_ERROR_CODES = frozenset(
    {
        SCORER_RAISED,
        SCORER_CONTRACT_VIOLATION,
        NON_FINITE_SCORE,
        SCORE_CONTRACT_VIOLATION,
        SCORE_FAILED_PROPOSAL_VALIDATION,
        CALL_CAP_EXCEEDED,
    }
)


def _digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _score_hex(score: float) -> str:
    return struct.pack(">d", float(score)).hex()


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _is_token(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and not any(character.isspace() for character in value)
    )


class ExternalScoringBatchError(ValueError):
    """The batch input violates the R7-SF shared-context batch contract."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class ExternalScorerSeamError(ValueError):
    """A scorer object is not a valid injected external-scorer dependency."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ExternalScorerSeamReceipt:
    """Identity of the injected scorer validated against one scoring context."""

    scorer_id: str
    scorer_version: str
    config_fingerprint_sha256: str
    receipt_sha256: str
    seam_contract: str = SEAM_CONTRACT
    backend_id: str | None = None

    def __post_init__(self) -> None:
        if self.seam_contract != SEAM_CONTRACT:
            raise ExternalScorerSeamError(
                SCORER_CONTRACT_VIOLATION, "scorer seam contract is unknown"
            )
        if not _is_token(self.scorer_id) or not _is_token(self.scorer_version):
            raise ExternalScorerSeamError(
                SCORER_CONTRACT_VIOLATION,
                "scorer identity must be non-empty whitespace-free tokens",
            )
        for name, value in (
            ("config_fingerprint_sha256", self.config_fingerprint_sha256),
            ("receipt_sha256", self.receipt_sha256),
        ):
            if not _is_sha256(value):
                raise ExternalScorerSeamError(
                    SCORER_CONTRACT_VIOLATION,
                    f"scorer {name} must be lowercase sha256 hex",
                )
        backend_id = self.backend_id if self.backend_id is not None else self.scorer_id
        if not _is_token(backend_id):
            raise ExternalScorerSeamError(
                SCORER_CONTRACT_VIOLATION,
                "scorer backend_id must be a non-empty token",
            )
        object.__setattr__(self, "backend_id", backend_id)

    @property
    def resolved_backend_id(self) -> str:
        return self.backend_id or self.scorer_id

    def to_dict(self) -> dict[str, str]:
        return {
            "seam_contract": self.seam_contract,
            "scorer_id": self.scorer_id,
            "scorer_version": self.scorer_version,
            "config_fingerprint_sha256": self.config_fingerprint_sha256,
            "receipt_sha256": self.receipt_sha256,
            "backend_id": self.resolved_backend_id,
        }


def validate_external_scorer(
    scorer: object,
    context: ExternalScoringContext,
) -> ExternalScorerSeamReceipt:
    """Strict dependency-injection gate, run once before any candidate is touched.

    A production scorer adapter must declare :data:`SEAM_CONTRACT`, expose its
    identity, and implement ``score(proposal, *, context=...)``.  The real
    ``ChemistryPoseScorerV1`` lacks this marker and is rejected without its module
    being called.
    """

    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if getattr(scorer, "external_scorer_seam", None) != SEAM_CONTRACT:
        raise ExternalScorerSeamError(
            SCORER_CONTRACT_VIOLATION,
            "scorer does not declare the external-scorer seam contract",
        )
    score_method = getattr(scorer, "score", None)
    if not callable(score_method):
        raise ExternalScorerSeamError(
            SCORER_CONTRACT_VIOLATION, "scorer.score is not callable"
        )
    try:
        signature = inspect.signature(score_method)
    except (TypeError, ValueError) as exc:
        raise ExternalScorerSeamError(
            SCORER_CONTRACT_VIOLATION,
            "scorer.score signature cannot be inspected",
        ) from exc
    parameters = signature.parameters
    if "proposal" not in parameters or "context" not in parameters:
        raise ExternalScorerSeamError(
            SCORER_CONTRACT_VIOLATION,
            "scorer.score must accept proposal and context keyword arguments",
        )
    context_parameter = parameters["context"]
    if context_parameter.kind not in (
        inspect.Parameter.KEYWORD_ONLY,
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
    ):
        raise ExternalScorerSeamError(
            SCORER_CONTRACT_VIOLATION,
            "scorer.score context must be a named keyword argument",
        )
    scorer_id = getattr(scorer, "scorer_id", None)
    scorer_version = getattr(scorer, "scorer_version", None)
    config_sha = getattr(scorer, "config_fingerprint_sha256", None)
    receipt_sha = getattr(scorer, "receipt_sha256", None)
    backend_id = getattr(scorer, "backend_id", None)
    if backend_id is None:
        backend_id = scorer_id
    receipt = ExternalScorerSeamReceipt(
        scorer_id=scorer_id,  # type: ignore[arg-type]
        scorer_version=scorer_version,  # type: ignore[arg-type]
        config_fingerprint_sha256=config_sha,  # type: ignore[arg-type]
        receipt_sha256=receipt_sha,  # type: ignore[arg-type]
        backend_id=backend_id,  # type: ignore[arg-type]
    )
    if scorer_id != context.scorer_id or scorer_version != context.scorer_version:
        raise ExternalScorerSeamError(
            SCORER_CONTRACT_VIOLATION,
            "scorer identity does not match the shared scoring context",
        )
    if config_sha != context.scorer_config_sha256:
        raise ExternalScorerSeamError(
            SCORER_CONTRACT_VIOLATION,
            "scorer config digest does not match the shared scoring context",
        )
    return receipt


class MockExternalScorer:
    """Deterministic synthetic scorer for tests; it has no physical meaning.

    The score is a stable hash-derived number in ``[-100, 0)`` computed only from the
    context fingerprint, the proposal fingerprint, the coordinate fingerprint, and
    the proposal identity.  It is deliberately not a docking score and never touches
    receptors, charges, or a real scorer.
    """

    external_scorer_seam = SEAM_CONTRACT

    def __init__(
        self,
        *,
        scorer_id: str,
        scorer_version: str = "1.0.0",
        config_fingerprint_sha256: str,
        receipt_sha256: str | None = None,
        backend_id: str | None = None,
        fail_proposal_indices: frozenset[int] = frozenset(),
        nonfinite_proposal_indices: frozenset[int] = frozenset(),
        violation_proposal_indices: frozenset[int] = frozenset(),
    ) -> None:
        self.scorer_id = scorer_id
        self.scorer_version = scorer_version
        self.config_fingerprint_sha256 = config_fingerprint_sha256
        self.backend_id = backend_id or scorer_id
        self.receipt_sha256 = receipt_sha256 or _digest(
            {
                "schema_id": "betelgeuze.r7_sf_mock_scorer_receipt/1.0.0",
                "scorer_id": scorer_id,
                "scorer_version": scorer_version,
                "config_fingerprint_sha256": config_fingerprint_sha256,
            }
        )
        self.fail_proposal_indices = frozenset(fail_proposal_indices)
        self.nonfinite_proposal_indices = frozenset(nonfinite_proposal_indices)
        self.violation_proposal_indices = frozenset(violation_proposal_indices)
        self._calls: list[dict[str, Any]] = []

    @property
    def calls(self) -> tuple[dict[str, Any], ...]:
        return tuple(self._calls)

    @property
    def call_count(self) -> int:
        return len(self._calls)

    def score(self, proposal: object, *, context: ExternalScoringContext) -> float:
        if not isinstance(context, ExternalScoringContext):
            raise TypeError("context must be ExternalScoringContext")
        proposal_index = getattr(proposal, "proposal_index", None)
        proposal_fingerprint = getattr(proposal, "fingerprint_sha256", None)
        coordinate_fingerprint = getattr(
            proposal, "coordinate_fingerprint_sha256", None
        )
        self._calls.append(
            {
                "proposal_index": proposal_index,
                "proposal_fingerprint_sha256": proposal_fingerprint,
                "coordinate_fingerprint_sha256": coordinate_fingerprint,
                "context_fingerprint_sha256": context.fingerprint_sha256,
            }
        )
        if proposal_index in self.fail_proposal_indices:
            raise RuntimeError("mock scorer failure requested by test")
        if proposal_index in self.nonfinite_proposal_indices:
            return float("nan")
        if proposal_index in self.violation_proposal_indices:
            return "not-a-number"  # type: ignore[return-value]
        payload = {
            "schema_id": "betelgeuze.r7_sf_mock_external_score/1.0.0",
            "context_fingerprint_sha256": context.fingerprint_sha256,
            "proposal_fingerprint_sha256": proposal_fingerprint,
            "coordinate_fingerprint_sha256": coordinate_fingerprint,
            "proposal_index": proposal_index,
        }
        digest = hashlib.sha256(
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        ).digest()
        fraction = int.from_bytes(digest[:8], "big") / float(1 << 64)
        return -100.0 + 100.0 * fraction


def make_external_pose_input(
    *,
    context: ExternalScoringContext,
    candidate_id: str,
    coordinates: object,
    elements: object,
    source_kind: str = ORIGINAL_POSE,
    source_receipt_sha256: str | None = None,
    atom_mapping: object = None,
    coordinate_frame_id: str | None = None,
    proposal_index: int = 0,
    units: str = ANGSTROM,
) -> ExternalPoseInput:
    """Build a pose input with topology/charge/reference identity taken from context.

    This is the only convenience constructor in the R7-SF path.  It performs no
    scoring and accepts no score argument: original and successor inputs are always
    independent geometry+identity records.  A successor must supply its search
    receipt; an original must leave it ``None``.
    """

    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    frame = (
        context.reference.coordinate_frame_id
        if coordinate_frame_id is None
        else coordinate_frame_id
    )
    if frame != context.reference.coordinate_frame_id:
        raise ExternalPoseAdapterError(
            IDENTITY_MISMATCH,
            "pose input coordinate frame is not the shared context frame",
            candidate_id=str(candidate_id),
        )
    try:
        return ExternalPoseInput(
            candidate_id=str(candidate_id),
            target_id=context.target_id,
            source_kind=source_kind,
            coordinates=coordinates,  # type: ignore[arg-type]
            elements=elements,  # type: ignore[arg-type]
            topology_sha256=context.ligand_topology.system_sha256,
            partial_charges_sha256=context.ligand_partial_charges_sha256,
            reference_sha256=context.reference.fingerprint_sha256,
            context_fingerprint_sha256=context.fingerprint_sha256,
            coordinate_frame_id=frame,
            units=units,
            atom_mapping=atom_mapping,  # type: ignore[arg-type]
            source_receipt_sha256=source_receipt_sha256,
            proposal_index=proposal_index,
        )
    except ExternalPoseAdapterError:
        raise
    except (TypeError, ValueError) as exc:
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE, f"invalid external pose input: {exc}"
        ) from exc


@dataclass(frozen=True)
class ExternalScoringBatchInput:
    """Requested candidates for one target; one shared context, no score fields."""

    target_id: str
    context: ExternalScoringContext
    candidates: tuple[ExternalPoseInput, ...]
    contract: str = BATCH_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != BATCH_CONTRACT:
            raise ExternalScoringBatchError(
                IDENTITY_MISMATCH, "external scoring batch contract is unknown"
            )
        if not isinstance(self.context, ExternalScoringContext):
            raise ExternalScoringBatchError(
                POCKET_CONTEXT_MISMATCH,
                "batch context must be ExternalScoringContext",
            )
        if self.target_id != self.context.target_id:
            raise ExternalScoringBatchError(
                IDENTITY_MISMATCH,
                "batch target_id does not match the shared context",
            )
        if not isinstance(self.candidates, tuple) or not self.candidates:
            raise ExternalScoringBatchError(
                INVALID_CANDIDATE, "a scoring batch needs at least one candidate"
            )
        seen_candidate_ids: set[str] = set()
        seen_proposal_indices: set[int] = set()
        for candidate in self.candidates:
            if not isinstance(candidate, ExternalPoseInput):
                raise ExternalScoringBatchError(
                    INVALID_CANDIDATE,
                    "batch candidates must be ExternalPoseInput records",
                )
            if candidate.target_id != self.context.target_id:
                raise ExternalScoringBatchError(
                    IDENTITY_MISMATCH,
                    "candidate target_id is not this batch context",
                )
            try:
                self.context.require_context_fingerprint(
                    candidate.context_fingerprint_sha256
                )
            except (ExternalScoringContextMismatch, ExternalScoringContextError) as exc:
                raise ExternalScoringBatchError(
                    POCKET_CONTEXT_MISMATCH,
                    "candidate is bound to a different scoring context",
                ) from exc
            if candidate.candidate_id in seen_candidate_ids:
                raise ExternalScoringBatchError(
                    INVALID_CANDIDATE,
                    "candidate ids must be unique within a target batch",
                )
            seen_candidate_ids.add(candidate.candidate_id)
            if candidate.proposal_index in seen_proposal_indices:
                raise ExternalScoringBatchError(
                    INVALID_CANDIDATE,
                    "proposal indices must be unique within a target batch",
                )
            seen_proposal_indices.add(candidate.proposal_index)

    @property
    def requested_count(self) -> int:
        return len(self.candidates)

    @property
    def context_fingerprint_sha256(self) -> str:
        return self.context.fingerprint_sha256

    @property
    def batch_identity_sha256(self) -> str:
        return _digest(
            {
                "schema_id": "betelgeuze.r7_sf_external_scoring_batch_input/1.0.0",
                "target_id": self.target_id,
                "context_fingerprint_sha256": self.context.fingerprint_sha256,
                "candidates": [
                    {
                        "candidate_id": candidate.candidate_id,
                        "candidate_identity_sha256": (
                            candidate.candidate_identity_sha256
                        ),
                        "source_kind": candidate.source_kind,
                        "proposal_index": candidate.proposal_index,
                    }
                    for candidate in self.candidates
                ],
            }
        )

    def estimate_cost(self) -> "ExternalScoringCostEstimate":
        return estimate_external_scoring_cost(
            self.context, candidate_count=self.requested_count
        )


def build_external_scoring_batch(
    context: ExternalScoringContext,
    candidates: Sequence[ExternalPoseInput],
) -> ExternalScoringBatchInput:
    """Order the inputs and give each one a unique, deterministic proposal index.

    The builder never carries a parent score.  It reuses the candidate's geometry and
    identity fields, replacing only ``proposal_index`` with the candidate's position
    in the requested order, so proposal candidate ids cannot collide inside a batch.
    """

    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if isinstance(candidates, (str, bytes)) or not isinstance(candidates, Sequence):
        raise TypeError("candidates must be a sequence of ExternalPoseInput")
    ordered = tuple(candidates)
    if not ordered:
        raise ExternalScoringBatchError(
            INVALID_CANDIDATE, "a scoring batch needs at least one candidate"
        )
    for candidate in ordered:
        if not isinstance(candidate, ExternalPoseInput):
            raise TypeError("candidates must be ExternalPoseInput records")
    indexed = tuple(
        replace(candidate, proposal_index=position)
        for position, candidate in enumerate(ordered)
    )
    return ExternalScoringBatchInput(
        target_id=context.target_id, context=context, candidates=indexed
    )


@dataclass(frozen=True)
class ExternalScoringRow:
    """One requested candidate's full accounting row."""

    candidate_id: str
    source_kind: str
    source_receipt_sha256: str | None
    proposal_index: int
    row_status: str
    score_status: str
    stage: str
    error_code: str | None
    error_message: str | None
    call_attempted: bool
    context_fingerprint_sha256: str
    candidate_identity_sha256: str
    proposal_fingerprint_sha256: str | None = None
    coordinate_evidence_sha256: str | None = None
    topology_structure_sha256: str | None = None
    reference_fingerprint_sha256: str | None = None
    mapping_sha256: str | None = None
    scorer_receipt_sha256: str | None = None
    score: float | None = None
    score_binary64_hex: str | None = None
    backend_id: str | None = None
    scorer_config_fingerprint_sha256: str | None = None

    def __post_init__(self) -> None:
        if self.source_kind not in SOURCE_KINDS:
            raise ValueError("row source_kind is unknown")
        if self.source_kind == ORIGINAL_POSE and self.source_receipt_sha256 is not None:
            raise ValueError("an original row must not carry a search receipt")
        if self.source_kind == SUCCESSOR and self.source_receipt_sha256 is None:
            raise ValueError("a successor row must carry its search receipt")
        if self.row_status not in ROW_STATUSES:
            raise ValueError("row status is unknown")
        if self.score_status not in SCORE_STATUSES:
            raise ValueError("row score status is unknown")
        if self.stage not in STAGES:
            raise ValueError("row stage is unknown")
        for name in (
            "context_fingerprint_sha256",
            "candidate_identity_sha256",
        ):
            if not _is_sha256(getattr(self, name)):
                raise ValueError(f"row {name} must be lowercase sha256 hex")
        for name in (
            "proposal_fingerprint_sha256",
            "coordinate_evidence_sha256",
            "topology_structure_sha256",
            "reference_fingerprint_sha256",
            "mapping_sha256",
            "scorer_receipt_sha256",
        ):
            value = getattr(self, name)
            if value is not None and not _is_sha256(value):
                raise ValueError(f"row {name} must be lowercase sha256 hex or None")
        if self.error_code is not None and not self.error_code:
            raise ValueError("row error_code must be None or non-empty")
        if self.backend_id is not None and not _is_token(self.backend_id):
            raise ValueError("row backend_id must be a non-empty token or None")
        if self.scorer_config_fingerprint_sha256 is not None and not _is_sha256(
            self.scorer_config_fingerprint_sha256
        ):
            raise ValueError(
                "row scorer_config_fingerprint_sha256 must be lowercase sha256 hex or None"
            )
        if self.stage == SCORE and (
            self.backend_id is None
            or self.scorer_config_fingerprint_sha256 is None
        ):
            raise ValueError(
                "scoring rows must carry backend_id and scorer_config_fingerprint_sha256"
            )
        if self.row_status == PASS:
            if self.score_status != SCORED or self.stage != SCORE:
                raise ValueError("a PASS row must be SCORED at the SCORE stage")
            if self.score is None or self.score_binary64_hex is None:
                raise ValueError("a PASS row must carry a score")
            if not self.call_attempted:
                raise ValueError("a PASS row must record one scorer call")
            if self.error_code is not None or self.error_message is not None:
                raise ValueError("a PASS row must not carry an error")
        elif self.score_status == SCORED:
            raise ValueError("SCORED rows must be PASS")
        if self.score is not None:
            if isinstance(self.score, bool) or not isinstance(self.score, numbers.Real):
                raise ValueError("row score must be a real number")
            if not math.isfinite(float(self.score)):
                raise ValueError("row score must be finite")
            if self.score_binary64_hex != _score_hex(float(self.score)):
                raise ValueError("row score_binary64_hex does not match the score")
        elif self.score_binary64_hex is not None:
            raise ValueError("a row without a score cannot carry score_binary64_hex")
        if self.row_status in (FAILED, NOT_RUN):
            if not self.error_code or not self.error_message:
                raise ValueError("failed/not-run rows need an error code and message")
        if self.row_status == NOT_RUN:
            if (
                self.score_status != NOT_SCORED
                or self.stage != CAP
                or self.call_attempted
            ):
                raise ValueError("a NOT_RUN row must be uncalled and cap-staged")
        if self.score_status == SCORE_FAILED:
            if self.row_status != FAILED or self.stage != SCORE:
                raise ValueError("SCORE_FAILED rows must be FAILED at the SCORE stage")
            if not self.call_attempted or self.scorer_receipt_sha256 is None:
                raise ValueError("SCORE_FAILED rows must record an attempted call")
        if self.row_status == FAILED and self.stage == PREP:
            if self.call_attempted or self.scorer_receipt_sha256 is not None:
                raise ValueError("prep failures must not record a scorer call")
        if self.row_status == FAILED and self.stage not in (PREP, SCORE):
            raise ValueError("FAILED rows are either prep or score stage")

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "source_kind": self.source_kind,
            "source_receipt_sha256": self.source_receipt_sha256,
            "proposal_index": self.proposal_index,
            "row_status": self.row_status,
            "score_status": self.score_status,
            "stage": self.stage,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "call_attempted": self.call_attempted,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "candidate_identity_sha256": self.candidate_identity_sha256,
            "proposal_fingerprint_sha256": self.proposal_fingerprint_sha256,
            "coordinate_evidence_sha256": self.coordinate_evidence_sha256,
            "topology_structure_sha256": self.topology_structure_sha256,
            "reference_fingerprint_sha256": self.reference_fingerprint_sha256,
            "mapping_sha256": self.mapping_sha256,
            "scorer_receipt_sha256": self.scorer_receipt_sha256,
            "score": self.score,
            "score_binary64_hex": self.score_binary64_hex,
            "backend_id": self.backend_id,
            "scorer_config_fingerprint_sha256": self.scorer_config_fingerprint_sha256,
        }


def _prep_failure(
    candidate: ExternalPoseInput,
    *,
    error_code: str,
    error_message: str,
    backend_id: str | None = None,
    scorer_config_fingerprint_sha256: str | None = None,
) -> ExternalScoringRow:
    return ExternalScoringRow(
        candidate_id=candidate.candidate_id,
        source_kind=candidate.source_kind,
        source_receipt_sha256=candidate.source_receipt_sha256,
        proposal_index=candidate.proposal_index,
        row_status=FAILED,
        score_status=NOT_SCORED,
        stage=PREP,
        error_code=error_code,
        error_message=error_message,
        call_attempted=False,
        context_fingerprint_sha256=candidate.context_fingerprint_sha256,
        candidate_identity_sha256=candidate.candidate_identity_sha256,
        backend_id=backend_id,
        scorer_config_fingerprint_sha256=scorer_config_fingerprint_sha256,
    )


def _row_from_scoring(
    candidate: ExternalPoseInput,
    *,
    context: ExternalScoringContext,
    proposal_fingerprint_sha256: str,
    coordinate_evidence_sha256: str,
    topology_structure_sha256: str,
    reference_fingerprint_sha256: str,
    mapping_sha256: str,
    scorer_receipt_sha256: str,
    score: float | None,
    error_code: str | None,
    error_message: str | None,
    backend_id: str,
    scorer_config_fingerprint_sha256: str,
) -> ExternalScoringRow:
    if error_code is None:
        assert score is not None
        return ExternalScoringRow(
            candidate_id=candidate.candidate_id,
            source_kind=candidate.source_kind,
            source_receipt_sha256=candidate.source_receipt_sha256,
            proposal_index=candidate.proposal_index,
            row_status=PASS,
            score_status=SCORED,
            stage=SCORE,
            error_code=None,
            error_message=None,
            call_attempted=True,
            context_fingerprint_sha256=context.fingerprint_sha256,
            candidate_identity_sha256=candidate.candidate_identity_sha256,
            proposal_fingerprint_sha256=proposal_fingerprint_sha256,
            coordinate_evidence_sha256=coordinate_evidence_sha256,
            topology_structure_sha256=topology_structure_sha256,
            reference_fingerprint_sha256=reference_fingerprint_sha256,
            mapping_sha256=mapping_sha256,
            scorer_receipt_sha256=scorer_receipt_sha256,
            score=score,
            score_binary64_hex=_score_hex(score),
            backend_id=backend_id,
            scorer_config_fingerprint_sha256=scorer_config_fingerprint_sha256,
        )
    return ExternalScoringRow(
        candidate_id=candidate.candidate_id,
        source_kind=candidate.source_kind,
        source_receipt_sha256=candidate.source_receipt_sha256,
        proposal_index=candidate.proposal_index,
        row_status=FAILED,
        score_status=SCORE_FAILED,
        stage=SCORE,
        error_code=error_code,
        error_message=error_message,
        call_attempted=True,
        context_fingerprint_sha256=context.fingerprint_sha256,
        candidate_identity_sha256=candidate.candidate_identity_sha256,
        proposal_fingerprint_sha256=proposal_fingerprint_sha256,
        coordinate_evidence_sha256=coordinate_evidence_sha256,
        topology_structure_sha256=topology_structure_sha256,
        reference_fingerprint_sha256=reference_fingerprint_sha256,
        mapping_sha256=mapping_sha256,
        scorer_receipt_sha256=scorer_receipt_sha256,
        score=None,
        score_binary64_hex=None,
        backend_id=backend_id,
        scorer_config_fingerprint_sha256=scorer_config_fingerprint_sha256,
    )


@dataclass(frozen=True)
class ExternalScoringBatchResult:
    """Immutable accounting result; every requested candidate has exactly one row."""

    target_id: str
    context_fingerprint_sha256: str
    scorer_receipt: ExternalScorerSeamReceipt
    rows: tuple[ExternalScoringRow, ...]
    contract: str = BATCH_CONTRACT

    def __post_init__(self) -> None:
        if self.contract != BATCH_CONTRACT:
            raise ValueError("external scoring batch result contract is unknown")
        if not self.rows:
            raise ValueError("a scoring result must account for at least one row")
        for row in self.rows:
            if not isinstance(row, ExternalScoringRow):
                raise TypeError("result rows must be ExternalScoringRow records")
            if row.context_fingerprint_sha256 != self.context_fingerprint_sha256:
                raise ValueError("result row belongs to a different context")
        self.assert_denominator()

    @property
    def requested_count(self) -> int:
        return len(self.rows)

    @property
    def pass_count(self) -> int:
        return sum(row.row_status == PASS for row in self.rows)

    @property
    def failed_count(self) -> int:
        return sum(row.row_status == FAILED for row in self.rows)

    @property
    def not_run_count(self) -> int:
        return sum(row.row_status == NOT_RUN for row in self.rows)

    @property
    def scored_count(self) -> int:
        return sum(row.score_status == SCORED for row in self.rows)

    @property
    def score_failed_count(self) -> int:
        return sum(row.score_status == SCORE_FAILED for row in self.rows)

    @property
    def prep_failed_count(self) -> int:
        return sum(
            row.row_status == FAILED and row.stage == PREP for row in self.rows
        )

    @property
    def cap_not_run_count(self) -> int:
        return sum(row.row_status == NOT_RUN for row in self.rows)

    @property
    def call_attempted_count(self) -> int:
        return sum(row.call_attempted for row in self.rows)

    @property
    def eligible_count(self) -> int:
        return min(self.requested_count, MAX_EXTERNAL_SCORE_CALLS_PER_TARGET)

    def assert_denominator(self) -> None:
        if (
            self.pass_count + self.failed_count + self.not_run_count
            != self.requested_count
        ):
            raise ValueError("scoring rows do not preserve the denominator")
        if self.score_failed_count > self.failed_count:
            raise ValueError("score-failed rows exceed failed rows")
        if self.prep_failed_count + self.score_failed_count != self.failed_count:
            raise ValueError("failed rows are not fully attributed")
        if (
            self.call_attempted_count
            + self.prep_failed_count
            + self.not_run_count
            != self.requested_count
        ):
            raise ValueError("call accounting does not cover the denominator")
        if self.not_run_count and self.not_run_count != max(
            0, self.requested_count - MAX_EXTERNAL_SCORE_CALLS_PER_TARGET
        ):
            raise ValueError("not-run rows do not match the call cap")

    def summary(self) -> dict[str, Any]:
        failure_reasons: dict[str, int] = {}
        for row in self.rows:
            if row.row_status == PASS:
                continue
            label = f"{row.row_status}:{row.error_code}"
            failure_reasons[label] = failure_reasons.get(label, 0) + 1
        return {
            "schema_id": "betelgeuze.r7_sf_external_scoring_summary/1.0.0",
            "requested_count": self.requested_count,
            "eligible_count": self.eligible_count,
            "call_attempted_count": self.call_attempted_count,
            "pass_count": self.pass_count,
            "failed_count": self.failed_count,
            "not_run_count": self.not_run_count,
            "scored_count": self.scored_count,
            "score_failed_count": self.score_failed_count,
            "prep_failed_count": self.prep_failed_count,
            "cap_not_run_count": self.cap_not_run_count,
            "denominator_preserved": (
                self.pass_count + self.failed_count + self.not_run_count
                == self.requested_count
            ),
            "failure_reasons": dict(sorted(failure_reasons.items())),
        }

    @property
    def result_sha256(self) -> str:
        return _digest(
            {
                "schema_id": "betelgeuze.r7_sf_external_scoring_batch_result/1.0.0",
                "target_id": self.target_id,
                "context_fingerprint_sha256": self.context_fingerprint_sha256,
                "scorer_receipt": self.scorer_receipt.to_dict(),
                "rows": [row.to_dict() for row in self.rows],
            }
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_id": "betelgeuze.r7_sf_external_scoring_batch_result/1.0.0",
            "contract": self.contract,
            "target_id": self.target_id,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "scorer_receipt": self.scorer_receipt.to_dict(),
            "summary": self.summary(),
            "rows": [row.to_dict() for row in self.rows],
            "result_sha256": self.result_sha256,
        }


def score_external_batch(
    batch: ExternalScoringBatchInput,
    *,
    scorer: object,
) -> ExternalScoringBatchResult:
    """Adapt and score every candidate in one shared target context.

    The scorer seam is validated before any candidate conversion.  A seam error
    raises; it is a configuration failure, not a candidate failure.  Candidate
    adapt/prep failures become FAILED/PREP rows, scorer exceptions and invalid
    returns become FAILED/SCORE rows, and candidates beyond the call cap become
    NOT_RUN/CAP rows.  No call is retried and no failure is dropped.
    """

    if not isinstance(batch, ExternalScoringBatchInput):
        raise TypeError("batch must be ExternalScoringBatchInput")
    receipt = validate_external_scorer(scorer, batch.context)
    rows: list[ExternalScoringRow] = []
    for position, candidate in enumerate(batch.candidates):
        if position >= MAX_EXTERNAL_SCORE_CALLS_PER_TARGET:
            rows.append(
                ExternalScoringRow(
                    candidate_id=candidate.candidate_id,
                    source_kind=candidate.source_kind,
                    source_receipt_sha256=candidate.source_receipt_sha256,
                    proposal_index=candidate.proposal_index,
                    row_status=NOT_RUN,
                    score_status=NOT_SCORED,
                    stage=CAP,
                    error_code=CALL_CAP_EXCEEDED,
                    error_message=(
                        "candidate is beyond the per-target scorer call cap"
                    ),
                    call_attempted=False,
                    context_fingerprint_sha256=batch.context.fingerprint_sha256,
                    candidate_identity_sha256=candidate.candidate_identity_sha256,
                    backend_id=receipt.resolved_backend_id,
                    scorer_config_fingerprint_sha256=batch.context.scorer_config_sha256,
                )
            )
            continue
        try:
            binding = adapt_external_pose(candidate, batch.context)
        except ExternalPoseAdapterError as exc:
            rows.append(
                _prep_failure(
                    candidate,
                    error_code=exc.code,
                    error_message=exc.message,
                    backend_id=receipt.resolved_backend_id,
                    scorer_config_fingerprint_sha256=batch.context.scorer_config_sha256,
                )
            )
            continue
        except Exception as exc:  # defensive: conversion must never crash the batch
            rows.append(
                _prep_failure(
                    candidate,
                    error_code=SCORE_CONTRACT_VIOLATION,
                    error_message=(
                        "unexpected adapter failure: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                    backend_id=receipt.resolved_backend_id,
                    scorer_config_fingerprint_sha256=batch.context.scorer_config_sha256,
                )
            )
            continue
        try:
            returned = scorer.score(binding.proposal, context=batch.context)
        except Exception as exc:
            rows.append(
                _row_from_scoring(
                    candidate,
                    context=batch.context,
                    proposal_fingerprint_sha256=(
                        binding.proposal_fingerprint_sha256
                    ),
                    coordinate_evidence_sha256=(
                        binding.coordinate_evidence_sha256
                    ),
                    topology_structure_sha256=(
                        binding.topology_structure_sha256
                    ),
                    reference_fingerprint_sha256=(
                        binding.reference_fingerprint_sha256
                    ),
                    mapping_sha256=binding.mapping_sha256,
                    scorer_receipt_sha256=receipt.receipt_sha256,
                    backend_id=receipt.resolved_backend_id,
                    scorer_config_fingerprint_sha256=batch.context.scorer_config_sha256,
                    score=None,
                    error_code=SCORER_RAISED,
                    error_message=f"{type(exc).__name__}: {exc}",
                )
            )
            continue
        if isinstance(returned, bool) or not isinstance(returned, numbers.Real):
            rows.append(
                _row_from_scoring(
                    candidate,
                    context=batch.context,
                    proposal_fingerprint_sha256=(
                        binding.proposal_fingerprint_sha256
                    ),
                    coordinate_evidence_sha256=(
                        binding.coordinate_evidence_sha256
                    ),
                    topology_structure_sha256=(
                        binding.topology_structure_sha256
                    ),
                    reference_fingerprint_sha256=(
                        binding.reference_fingerprint_sha256
                    ),
                    mapping_sha256=binding.mapping_sha256,
                    scorer_receipt_sha256=receipt.receipt_sha256,
                    backend_id=receipt.resolved_backend_id,
                    scorer_config_fingerprint_sha256=batch.context.scorer_config_sha256,
                    score=None,
                    error_code=SCORER_CONTRACT_VIOLATION,
                    error_message=(
                        "scorer returned a non-real value: "
                        f"{type(returned).__name__}"
                    ),
                )
            )
            continue
        try:
            score = float(returned)
        except (OverflowError, ValueError) as exc:
            rows.append(
                _row_from_scoring(
                    candidate,
                    context=batch.context,
                    proposal_fingerprint_sha256=(
                        binding.proposal_fingerprint_sha256
                    ),
                    coordinate_evidence_sha256=(
                        binding.coordinate_evidence_sha256
                    ),
                    topology_structure_sha256=(
                        binding.topology_structure_sha256
                    ),
                    reference_fingerprint_sha256=(
                        binding.reference_fingerprint_sha256
                    ),
                    mapping_sha256=binding.mapping_sha256,
                    scorer_receipt_sha256=receipt.receipt_sha256,
                    backend_id=receipt.resolved_backend_id,
                    scorer_config_fingerprint_sha256=batch.context.scorer_config_sha256,
                    score=None,
                    error_code=SCORE_CONTRACT_VIOLATION,
                    error_message=(
                        "scorer value cannot be represented as float: "
                        f"{type(exc).__name__}"
                    ),
                )
            )
            continue
        if not math.isfinite(score):
            rows.append(
                _row_from_scoring(
                    candidate,
                    context=batch.context,
                    proposal_fingerprint_sha256=(
                        binding.proposal_fingerprint_sha256
                    ),
                    coordinate_evidence_sha256=(
                        binding.coordinate_evidence_sha256
                    ),
                    topology_structure_sha256=(
                        binding.topology_structure_sha256
                    ),
                    reference_fingerprint_sha256=(
                        binding.reference_fingerprint_sha256
                    ),
                    mapping_sha256=binding.mapping_sha256,
                    scorer_receipt_sha256=receipt.receipt_sha256,
                    backend_id=receipt.resolved_backend_id,
                    scorer_config_fingerprint_sha256=batch.context.scorer_config_sha256,
                    score=None,
                    error_code=NON_FINITE_SCORE,
                    error_message="scorer returned a non-finite score",
                )
            )
            continue
        rows.append(
            _row_from_scoring(
                candidate,
                context=batch.context,
                proposal_fingerprint_sha256=binding.proposal_fingerprint_sha256,
                coordinate_evidence_sha256=binding.coordinate_evidence_sha256,
                topology_structure_sha256=binding.topology_structure_sha256,
                reference_fingerprint_sha256=(
                    binding.reference_fingerprint_sha256
                ),
                mapping_sha256=binding.mapping_sha256,
                scorer_receipt_sha256=receipt.receipt_sha256,
                backend_id=receipt.resolved_backend_id,
                scorer_config_fingerprint_sha256=batch.context.scorer_config_sha256,
                score=score,
                error_code=None,
                error_message=None,
            )
        )
    return ExternalScoringBatchResult(
        target_id=batch.target_id,
        context_fingerprint_sha256=batch.context.fingerprint_sha256,
        scorer_receipt=receipt,
        rows=tuple(rows),
    )


@dataclass(frozen=True)
class ExternalScoringCostEstimate:
    """Deterministic work proxy; not a timing, FLOP, or hardware measurement."""

    model_id: str
    ligand_atom_count: int
    ligand_bond_count: int
    ligand_pair_count: int
    per_candidate_units: int
    target_context_units: int
    requested_candidate_count: int
    eligible_score_call_count: int
    coordinate_values_per_candidate: int
    coordinate_values_total: int
    proposed_cost_units: int

    def __post_init__(self) -> None:
        if self.model_id != COST_MODEL_ID:
            raise ValueError("cost model id is unknown")
        for name in (
            "ligand_atom_count",
            "ligand_bond_count",
            "ligand_pair_count",
            "per_candidate_units",
            "target_context_units",
            "requested_candidate_count",
            "eligible_score_call_count",
            "coordinate_values_per_candidate",
            "coordinate_values_total",
            "proposed_cost_units",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"cost estimate {name} must be a non-negative int")

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "ligand_atom_count": self.ligand_atom_count,
            "ligand_bond_count": self.ligand_bond_count,
            "ligand_pair_count": self.ligand_pair_count,
            "per_candidate_units": self.per_candidate_units,
            "target_context_units": self.target_context_units,
            "requested_candidate_count": self.requested_candidate_count,
            "eligible_score_call_count": self.eligible_score_call_count,
            "coordinate_values_per_candidate": (
                self.coordinate_values_per_candidate
            ),
            "coordinate_values_total": self.coordinate_values_total,
            "proposed_cost_units": self.proposed_cost_units,
            "timing_claim": False,
        }


def estimate_external_scoring_cost(
    context: ExternalScoringContext,
    *,
    candidate_count: int,
) -> ExternalScoringCostEstimate:
    """Estimate work units for one target batch under the documented model.

    ``COST_MODEL_ID`` defines (all integers, no wall-clock claims):

    * ``per_candidate_units = 1 + N + 3*N + pair_checks``
      where 1 is the sealed scorer call, N is one charge/identity lookup per atom,
      3*N is the coordinate value count, and
      ``pair_checks = N*(N-1)//2 - len(bonds)`` is the nonbonded pair count.
    * ``target_context_units = receptor_atom_count`` once per target.
    * ``eligible_score_call_count = min(candidate_count, 64)``.
    * ``proposed_cost_units = target_context_units
      + eligible_score_call_count * per_candidate_units``.
    """

    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if type(candidate_count) is not int or candidate_count < 0:
        raise ValueError("candidate_count must be a non-negative integer")
    atom_count = context.ligand_topology.atom_count
    bond_count = len(context.ligand_topology.bonds)
    pair_count = atom_count * (atom_count - 1) // 2 - bond_count
    if pair_count < 0:
        raise ValueError("ligand topology has more bonds than atom pairs")
    coordinate_values = 3 * atom_count
    per_candidate = 1 + atom_count + coordinate_values + pair_count
    eligible = min(candidate_count, MAX_EXTERNAL_SCORE_CALLS_PER_TARGET)
    target_units = context.receptor_atom_count
    return ExternalScoringCostEstimate(
        model_id=COST_MODEL_ID,
        ligand_atom_count=atom_count,
        ligand_bond_count=bond_count,
        ligand_pair_count=pair_count,
        per_candidate_units=per_candidate,
        target_context_units=target_units,
        requested_candidate_count=candidate_count,
        eligible_score_call_count=eligible,
        coordinate_values_per_candidate=coordinate_values,
        coordinate_values_total=coordinate_values * eligible,
        proposed_cost_units=target_units + eligible * per_candidate,
    )
