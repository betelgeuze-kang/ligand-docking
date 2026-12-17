"""R7-1C search generation -> R7-SF external scoring handoff (Wave 7 MAIN).

This module is the product boundary that turns one R7-1C search generation
(``baseline`` or ``relaxed``) into an independent external-scoring batch.  It
does not re-score or inherit search-reported scores: every eligible pose is
carried purely as coordinates plus identity, and an original (``baseline``)
pose is tagged ``ORIGINAL_POSE`` while a ``relaxed`` pose is tagged
``SUCCESSOR`` and must carry its search-receipt digest.

The module is pure: it never executes the search engine, builds contexts, or
calls a scorer.  The evidence resolver is an injected seam so the caller (or
the SF-1A/SF-1B preparation pipeline) can supply validated coordinate arrays
that were already bound to the target contract.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .external_pose_adapter import (
    ANGSTROM,
    ORIGINAL_POSE,
    SUCCESSOR,
    ExternalPoseAdapterError,
    ExternalPoseInput,
)
from .external_scoring_batch import (
    ExternalScoringBatchError,
    ExternalScoringBatchInput,
)
from .external_scoring_context import ExternalScoringContext
from .r7_docking_search_stage import SearchGeneration, SearchPoseRecord

HANDOFF_CONTRACT = "r7-1c-search-scoring-handoff/1.0.0"

INVALID_ARGUMENT = "INVALID_ARGUMENT"
REQUEST_MISMATCH = "REQUEST_MISMATCH"
ENGINE_MISMATCH = "ENGINE_MISMATCH"
TARGET_MISMATCH = "TARGET_MISMATCH"
NO_ELIGIBLE_CANDIDATES = "NO_ELIGIBLE_CANDIDATES"
DUPLICATE_RANK_TIE = "DUPLICATE_RANK_TIE"
SUCCESSOR_RECEIPT_REQUIRED = "SUCCESSOR_RECEIPT_REQUIRED"
ORIGINAL_RECEIPT_FORBIDDEN = "ORIGINAL_RECEIPT_FORBIDDEN"
EVIDENCE_INVALID = "EVIDENCE_INVALID"
RESOLVER_REQUIRED = "RESOLVER_REQUIRED"
ACCOUNTING_VIOLATION = "ACCOUNTING_VIOLATION"

SEARCH_FAILED = "SEARCH_FAILED"
NOT_PRIMARY_POSE = "NOT_PRIMARY_POSE"

SOURCE_KIND_BY_GENERATION = {
    "baseline": ORIGINAL_POSE,
    "relaxed": SUCCESSOR,
}


class SearchScoringHandoffError(ValueError):
    """The search generation cannot be turned into a scoring batch."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _sha64(value: object, *, name: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise SearchScoringHandoffError(INVALID_ARGUMENT, f"{name} must be 64-hex sha256")
    return value


@dataclass(frozen=True, slots=True)
class SearchPoseCoordinateEvidence:
    """Validated coordinate evidence for one selected search pose.

    ``target_id`` binds the evidence to the target contract so evidence from
    another target cannot be substituted.  ``source_receipt_sha256`` is the
    search receipt for a successor pose and must be ``None`` for an original
    pose.  No score field is accepted here.
    """

    target_id: str
    coordinates: tuple[tuple[float, float, float], ...]
    elements: tuple[str, ...]
    topology_sha256: str
    partial_charges_sha256: str
    reference_sha256: str
    coordinate_frame_id: str
    atom_mapping: tuple[int, ...] | None = None
    units: str = ANGSTROM
    source_receipt_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class ExcludedSearchRow:
    """One search row that did not enter the scoring batch (denominator kept)."""

    candidate_id: str
    seed: int
    rank: int
    search_status: str
    refinement_status: str
    score_status: str
    reason: str

    def payload(self) -> dict[str, object]:
        return {
            "candidate_id": self.candidate_id,
            "seed": self.seed,
            "rank": self.rank,
            "search_status": self.search_status,
            "refinement_status": self.refinement_status,
            "score_status": self.score_status,
            "reason": self.reason,
        }


EvidenceResolver = Callable[[SearchPoseRecord], SearchPoseCoordinateEvidence]


@dataclass(frozen=True, slots=True)
class SearchScoringHandoff:
    """One generation handed to external scoring, with full row accounting.

    ``total_rows`` always equals ``len(candidates) + len(excluded)`` so a
    failed or non-primary row is never silently dropped from the denominator.
    """

    contract: str
    target_id: str
    generation: str
    source_kind: str
    request_sha256: str
    engine_identity_sha256: str
    context: ExternalScoringContext
    candidates: tuple[ExternalPoseInput, ...]
    excluded: tuple[ExcludedSearchRow, ...]
    total_rows: int

    def __post_init__(self) -> None:
        if self.contract != HANDOFF_CONTRACT:
            raise SearchScoringHandoffError(
                INVALID_ARGUMENT, "unknown search scoring handoff contract"
            )
        if self.generation not in SOURCE_KIND_BY_GENERATION:
            raise SearchScoringHandoffError(
                INVALID_ARGUMENT, "generation must be baseline or relaxed"
            )
        if self.source_kind != SOURCE_KIND_BY_GENERATION[self.generation]:
            raise SearchScoringHandoffError(
                INVALID_ARGUMENT, "source_kind does not match generation"
            )
        _sha64(self.request_sha256, name="request_sha256")
        _sha64(self.engine_identity_sha256, name="engine_identity_sha256")
        if self.total_rows != len(self.candidates) + len(self.excluded):
            raise SearchScoringHandoffError(
                ACCOUNTING_VIOLATION,
                "total_rows must equal eligible candidates plus excluded rows",
            )
        if self.context.target_id != self.target_id:
            raise SearchScoringHandoffError(
                TARGET_MISMATCH, "context target_id does not match handoff target_id"
            )
        for candidate in self.candidates:
            if not isinstance(candidate, ExternalPoseInput):
                raise SearchScoringHandoffError(
                    INVALID_ARGUMENT, "candidates must be ExternalPoseInput records"
                )
            if candidate.target_id != self.target_id:
                raise SearchScoringHandoffError(
                    TARGET_MISMATCH, "candidate target_id does not match handoff"
                )
            if candidate.source_kind != self.source_kind:
                raise SearchScoringHandoffError(
                    INVALID_ARGUMENT, "candidate source_kind does not match generation"
                )
            if candidate.context_fingerprint_sha256 != self.context.fingerprint_sha256:
                raise SearchScoringHandoffError(
                    INVALID_ARGUMENT,
                    "candidate context fingerprint does not match the shared context",
                )

    @property
    def eligible_rows(self) -> int:
        return len(self.candidates)

    @property
    def excluded_rows(self) -> int:
        return len(self.excluded)

    def accounting(self) -> dict[str, object]:
        by_reason: dict[str, int] = {}
        for row in self.excluded:
            by_reason[row.reason] = by_reason.get(row.reason, 0) + 1
        return {
            "contract": self.contract,
            "target_id": self.target_id,
            "generation": self.generation,
            "source_kind": self.source_kind,
            "request_sha256": self.request_sha256,
            "engine_identity_sha256": self.engine_identity_sha256,
            "context_fingerprint_sha256": self.context.fingerprint_sha256,
            "total_rows": self.total_rows,
            "eligible_rows": self.eligible_rows,
            "excluded_rows": self.excluded_rows,
            "excluded_by_reason": dict(sorted(by_reason.items())),
            "candidate_ids": [c.candidate_id for c in self.candidates],
            "excluded": [row.payload() for row in self.excluded],
        }

    def to_batch(self) -> ExternalScoringBatchInput:
        """Build the external scoring batch; empty eligibility fails closed."""

        if not self.candidates:
            raise SearchScoringHandoffError(
                NO_ELIGIBLE_CANDIDATES,
                "no eligible search pose; denominator is preserved in accounting()",
            )
        try:
            return ExternalScoringBatchInput(
                target_id=self.target_id,
                context=self.context,
                candidates=self.candidates,
            )
        except ExternalScoringBatchError as exc:
            raise SearchScoringHandoffError(EVIDENCE_INVALID, str(exc)) from exc


def build_search_scoring_handoff(
    generation: SearchGeneration,
    *,
    context: ExternalScoringContext,
    evidence_resolver: EvidenceResolver,
    request_sha256: str,
    engine_identity_sha256: str,
) -> SearchScoringHandoff:
    """Map one R7-1C search generation to a scoring handoff.

    Rows with ``search_status != "success"`` are excluded as ``SEARCH_FAILED``
    and counted.  Among successful rows for one ``candidate_id`` across seeds,
    the lowest ``(rank, seed)`` row is selected; a tie at the best rank across
    seeds fails closed with ``DUPLICATE_RANK_TIE``; other rows are excluded as
    ``NOT_PRIMARY_POSE``.  Search-reported scores are never read into any
    candidate field.
    """

    if not isinstance(generation, SearchGeneration):
        raise SearchScoringHandoffError(
            INVALID_ARGUMENT, "generation must be a SearchGeneration"
        )
    if not isinstance(context, ExternalScoringContext):
        raise SearchScoringHandoffError(
            INVALID_ARGUMENT, "context must be an ExternalScoringContext"
        )
    if not callable(evidence_resolver):
        raise SearchScoringHandoffError(
            RESOLVER_REQUIRED, "evidence_resolver must be callable"
        )
    request = _sha64(request_sha256, name="request_sha256")
    engine = _sha64(engine_identity_sha256, name="engine_identity_sha256")
    if generation.request_sha256 != request:
        raise SearchScoringHandoffError(
            REQUEST_MISMATCH, "generation request_sha256 does not match the handoff"
        )
    if generation.engine_identity_sha256 != engine:
        raise SearchScoringHandoffError(
            ENGINE_MISMATCH, "generation engine_identity_sha256 does not match the handoff"
        )

    source_kind = SOURCE_KIND_BY_GENERATION[generation.generation]
    rows = tuple(generation.rows)

    primary: dict[str, SearchPoseRecord] = {}
    non_primary_keys: set[tuple[str, int, int]] = set()
    by_candidate: dict[str, list[SearchPoseRecord]] = {}
    for row in rows:
        if row.search_status == "success":
            by_candidate.setdefault(row.candidate_id, []).append(row)
    for candidate_id, candidate_rows in by_candidate.items():
        ordered = sorted(candidate_rows, key=lambda row: (row.rank, row.seed))
        best_rank = ordered[0].rank
        best = [row for row in ordered if row.rank == best_rank]
        if len(best) > 1:
            raise SearchScoringHandoffError(
                DUPLICATE_RANK_TIE,
                f"candidate {candidate_id} has a tied best rank across seeds",
            )
        primary[candidate_id] = best[0]
        for row in ordered[1:]:
            non_primary_keys.add((row.candidate_id, row.seed, row.rank))

    selected_rows: list[SearchPoseRecord] = []
    excluded: list[ExcludedSearchRow] = []
    for row in rows:
        if row.search_status != "success":
            excluded.append(
                ExcludedSearchRow(
                    candidate_id=row.candidate_id,
                    seed=row.seed,
                    rank=row.rank,
                    search_status=row.search_status,
                    refinement_status=row.refinement_status,
                    score_status=row.score_status,
                    reason=SEARCH_FAILED,
                )
            )
            continue
        chosen = primary.get(row.candidate_id)
        if chosen is None or chosen is not row:
            excluded.append(
                ExcludedSearchRow(
                    candidate_id=row.candidate_id,
                    seed=row.seed,
                    rank=row.rank,
                    search_status=row.search_status,
                    refinement_status=row.refinement_status,
                    score_status=row.score_status,
                    reason=NOT_PRIMARY_POSE,
                )
            )
            continue
        selected_rows.append(row)

    selected_rows.sort(key=lambda row: (row.candidate_id, row.seed, row.rank))
    candidates: list[ExternalPoseInput] = []
    for proposal_index, row in enumerate(selected_rows):
        evidence = evidence_resolver(row)
        if not isinstance(evidence, SearchPoseCoordinateEvidence):
            raise SearchScoringHandoffError(
                EVIDENCE_INVALID,
                "evidence_resolver must return SearchPoseCoordinateEvidence",
            )
        if evidence.target_id != context.target_id:
            raise SearchScoringHandoffError(
                TARGET_MISMATCH,
                f"evidence for {row.candidate_id} belongs to a different target",
            )
        if source_kind == ORIGINAL_POSE and evidence.source_receipt_sha256 is not None:
            raise SearchScoringHandoffError(
                ORIGINAL_RECEIPT_FORBIDDEN,
                f"original pose {row.candidate_id} must not carry a search receipt",
            )
        if source_kind == SUCCESSOR and evidence.source_receipt_sha256 is None:
            raise SearchScoringHandoffError(
                SUCCESSOR_RECEIPT_REQUIRED,
                f"successor pose {row.candidate_id} must carry its search receipt",
            )
        try:
            candidate = ExternalPoseInput(
                candidate_id=row.candidate_id,
                target_id=context.target_id,
                source_kind=source_kind,
                coordinates=evidence.coordinates,
                elements=evidence.elements,
                topology_sha256=evidence.topology_sha256,
                partial_charges_sha256=evidence.partial_charges_sha256,
                reference_sha256=evidence.reference_sha256,
                context_fingerprint_sha256=context.fingerprint_sha256,
                coordinate_frame_id=evidence.coordinate_frame_id,
                units=evidence.units,
                atom_mapping=evidence.atom_mapping,
                source_receipt_sha256=evidence.source_receipt_sha256,
                proposal_index=proposal_index,
            )
        except ExternalPoseAdapterError as exc:
            raise SearchScoringHandoffError(
                EVIDENCE_INVALID,
                f"invalid evidence for {row.candidate_id}: {exc}",
            ) from exc
        candidates.append(candidate)

    return SearchScoringHandoff(
        contract=HANDOFF_CONTRACT,
        target_id=context.target_id,
        generation=generation.generation,
        source_kind=source_kind,
        request_sha256=request,
        engine_identity_sha256=engine,
        context=context,
        candidates=tuple(candidates),
        excluded=tuple(excluded),
        total_rows=len(rows),
    )


__all__ = [
    "ACCOUNTING_VIOLATION",
    "DUPLICATE_RANK_TIE",
    "EVIDENCE_INVALID",
    "ENGINE_MISMATCH",
    "ExcludedSearchRow",
    "HANDOFF_CONTRACT",
    "INVALID_ARGUMENT",
    "NO_ELIGIBLE_CANDIDATES",
    "NOT_PRIMARY_POSE",
    "ORIGINAL_RECEIPT_FORBIDDEN",
    "REQUEST_MISMATCH",
    "RESOLVER_REQUIRED",
    "SEARCH_FAILED",
    "SOURCE_KIND_BY_GENERATION",
    "SUCCESSOR_RECEIPT_REQUIRED",
    "SearchPoseCoordinateEvidence",
    "SearchScoringHandoff",
    "SearchScoringHandoffError",
    "TARGET_MISMATCH",
    "build_search_scoring_handoff",
]
