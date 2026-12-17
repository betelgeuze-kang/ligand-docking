"""Score carrier for a successor pose; it never inherits an original score.

A successor is scored only after its own geometry is adapted into its own proposal
and passed through the sealed scorer seam.  This record deliberately has no field
that can hold a parent/original score: independence is structural, not a boolean flag
that a caller could flip.  Until the scorer returns, the record is explicitly
``NOT_SCORED``; a score failure is recorded without a score value.

The record combines:

* source identity — search receipt digest and coordinate-evidence digest;
* duplicate status — whether the pose/coordinate set duplicates another candidate;
* verification status — whether the source identity was independently verified;
* provenance — search, adapter, scorer, duplicate, and verification receipts;
* score and scorer receipt — only for a score produced by this record's own seam call.
"""

from __future__ import annotations

import hashlib
import json
import math
import numbers
import re
import struct
from collections.abc import Sequence
from dataclasses import dataclass

from .external_pose_adapter import ORIGINAL_POSE, SUCCESSOR
from .external_scoring_batch import ExternalScoringRow, SCORE_FAILED, SCORED

__all__ = [
    "BYTE_DUPLICATE",
    "COPY_SET_MEMBER",
    "MAPPING_DUPLICATE",
    "NOT_DUPLICATE",
    "NOT_ELIGIBLE",
    "NOT_SCORED",
    "SCORED",
    "SCORE_FAILED",
    "SUCCESSOR_SCORE_RECORD_CONTRACT",
    "UNVERIFIED_DUPLICATE",
    "VERIFIED",
    "VERIFICATION_REJECTED",
    "UNVERIFIED",
    "SuccessorScoreFailure",
    "SuccessorScoreProvenance",
    "SuccessorScoreRecord",
    "SuccessorScoreRecordError",
]

SUCCESSOR_SCORE_RECORD_CONTRACT = "r7-sf-successor-score-record/1.0.0"

NOT_SCORED = "NOT_SCORED"
NOT_ELIGIBLE = "NOT_ELIGIBLE"
SCORE_STATUSES = frozenset({NOT_SCORED, SCORE_FAILED, SCORED, NOT_ELIGIBLE})

NOT_DUPLICATE = "NOT_DUPLICATE"
BYTE_DUPLICATE = "BYTE_DUPLICATE"
MAPPING_DUPLICATE = "MAPPING_DUPLICATE"
COPY_SET_MEMBER = "COPY_SET_MEMBER"
UNVERIFIED_DUPLICATE = "UNVERIFIED_DUPLICATE"
DUPLICATE_STATUSES = frozenset(
    {
        NOT_DUPLICATE,
        BYTE_DUPLICATE,
        MAPPING_DUPLICATE,
        COPY_SET_MEMBER,
        UNVERIFIED_DUPLICATE,
    }
)

UNVERIFIED = "UNVERIFIED"
VERIFIED = "VERIFIED"
VERIFICATION_REJECTED = "REJECTED"
VERIFICATION_STATUSES = frozenset(
    {UNVERIFIED, VERIFIED, VERIFICATION_REJECTED}
)

PREP = "PREP"
SCORE = "SCORE"
ELIGIBILITY = "ELIGIBILITY"
SOURCE = "SOURCE"
VERIFICATION = "VERIFICATION"
FAILURE_STAGES = frozenset({PREP, SCORE, ELIGIBILITY, SOURCE, VERIFICATION})

SEARCH = "search"
ADAPTER = "adapter"
SCORER = "scorer"
DUPLICATE = "duplicate"
VERIFICATION_SOURCE = "verification"
BATCH = "batch"
PROVENANCE_SOURCES = frozenset(
    {SEARCH, ADAPTER, SCORER, DUPLICATE, VERIFICATION_SOURCE, BATCH}
)

_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_TARGET_RE = re.compile(r"[0-9][0-9a-z]{3}\Z")


class SuccessorScoreRecordError(ValueError):
    """A successor score record violates independence or status invariants."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and _SHA256_RE.fullmatch(value) is not None


def _require_sha256(value: object, *, name: str) -> str:
    if not _is_sha256(value):
        raise SuccessorScoreRecordError(
            "IDENTITY_MISMATCH", f"{name} must be lowercase sha256 hex"
        )
    return value


def _require_token(value: object, *, name: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or any(character.isspace() for character in value)
    ):
        raise SuccessorScoreRecordError(
            "INVALID_RECORD", f"{name} must be a non-empty token"
        )
    return value


def _score_hex(score: float) -> str:
    return struct.pack(">d", float(score)).hex()


def _base_provenance(
    *,
    source_search_receipt_sha256: str,
    source_coordinate_evidence_sha256: str,
    scorer_receipt_sha256: str | None,
    duplicate_status: str,
    duplicate_group_sha256: str | None,
    verification_receipt_sha256: str | None,
    extras: Sequence["SuccessorScoreProvenance"],
) -> tuple["SuccessorScoreProvenance", ...]:
    entries: list[SuccessorScoreProvenance] = [
        SuccessorScoreProvenance(
            source=SEARCH, receipt_sha256=source_search_receipt_sha256
        ),
        SuccessorScoreProvenance(
            source=ADAPTER,
            receipt_sha256=source_coordinate_evidence_sha256,
        ),
    ]
    if scorer_receipt_sha256 is not None:
        entries.append(
            SuccessorScoreProvenance(
                source=SCORER, receipt_sha256=scorer_receipt_sha256
            )
        )
    entries.extend(extras)
    if duplicate_status != NOT_DUPLICATE:
        if duplicate_group_sha256 is None:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "a duplicate needs a duplicate group digest"
            )
        entries.append(
            SuccessorScoreProvenance(
                source=DUPLICATE, receipt_sha256=duplicate_group_sha256
            )
        )
    if verification_receipt_sha256 is not None:
        entries.append(
            SuccessorScoreProvenance(
                source=VERIFICATION_SOURCE,
                receipt_sha256=verification_receipt_sha256,
            )
        )
    return tuple(entries)


@dataclass(frozen=True)
class SuccessorScoreFailure:
    """Why a successor has no score; records never disappear into a log only."""

    stage: str
    code: str
    message: str

    def __post_init__(self) -> None:
        if self.stage not in FAILURE_STAGES:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "failure stage is unknown"
            )
        _require_token(self.code, name="failure code")
        if not isinstance(self.message, str) or not self.message.strip():
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "failure message must be non-empty"
            )
        if "\n" in self.message or "\r" in self.message or len(self.message) > 500:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD",
                "failure message must be one short deterministic line",
            )

    def to_dict(self) -> dict[str, str]:
        return {"stage": self.stage, "code": self.code, "message": self.message}


@dataclass(frozen=True)
class SuccessorScoreProvenance:
    """One source receipt in the chain that produced (or failed to produce) a score."""

    source: str
    receipt_sha256: str | None
    detail: str = ""

    def __post_init__(self) -> None:
        if self.source not in PROVENANCE_SOURCES:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "provenance source is unknown"
            )
        if self.receipt_sha256 is not None:
            _require_sha256(self.receipt_sha256, name="provenance receipt_sha256")
        if not isinstance(self.detail, str):
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "provenance detail must be a string"
            )
        if "\n" in self.detail or "\r" in self.detail or len(self.detail) > 200:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "provenance detail must be one short line"
            )

    def to_dict(self) -> dict[str, object]:
        return {
            "source": self.source,
            "receipt_sha256": self.receipt_sha256,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class SuccessorScoreRecord:
    """Independent score result for exactly one successor pose."""

    target_id: str
    candidate_id: str
    source_search_receipt_sha256: str
    source_coordinate_evidence_sha256: str
    context_fingerprint_sha256: str
    score_status: str
    scorer_receipt_sha256: str | None
    proposal_fingerprint_sha256: str | None
    score: float | None
    failure: SuccessorScoreFailure | None
    duplicate_status: str
    duplicate_group_sha256: str | None
    duplicate_of_candidate_id: str | None
    verification_status: str
    verification_receipt_sha256: str | None
    provenance: tuple[SuccessorScoreProvenance, ...]
    source_kind: str = SUCCESSOR
    contract: str = SUCCESSOR_SCORE_RECORD_CONTRACT
    backend_id: str | None = None
    scorer_config_fingerprint_sha256: str | None = None

    def __post_init__(self) -> None:
        if self.contract != SUCCESSOR_SCORE_RECORD_CONTRACT:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "successor score record contract is unknown"
            )
        if self.backend_id is not None:
            _require_token(self.backend_id, name="backend_id")
        if self.scorer_config_fingerprint_sha256 is not None:
            _require_sha256(
                self.scorer_config_fingerprint_sha256,
                name="scorer_config_fingerprint_sha256",
            )
        if self.source_kind != SUCCESSOR:
            if self.source_kind == ORIGINAL_POSE:
                raise SuccessorScoreRecordError(
                    "ORIGINAL_SCORE_INHERITANCE",
                    "an original pose cannot carry a successor score record",
                )
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "score record source kind is unknown"
            )
        if not isinstance(self.target_id, str) or _TARGET_RE.fullmatch(
            self.target_id
        ) is None:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "target_id must be a pdb id"
            )
        _require_token(self.candidate_id, name="candidate_id")
        _require_sha256(
            self.source_search_receipt_sha256,
            name="source_search_receipt_sha256",
        )
        _require_sha256(
            self.source_coordinate_evidence_sha256,
            name="source_coordinate_evidence_sha256",
        )
        _require_sha256(
            self.context_fingerprint_sha256,
            name="context_fingerprint_sha256",
        )
        if self.score_status not in SCORE_STATUSES:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "score_status is unknown"
            )
        if self.duplicate_status not in DUPLICATE_STATUSES:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "duplicate_status is unknown"
            )
        if self.verification_status not in VERIFICATION_STATUSES:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "verification_status is unknown"
            )
        if self.scorer_receipt_sha256 is not None:
            _require_sha256(
                self.scorer_receipt_sha256, name="scorer_receipt_sha256"
            )
        if self.proposal_fingerprint_sha256 is not None:
            _require_sha256(
                self.proposal_fingerprint_sha256,
                name="proposal_fingerprint_sha256",
            )
        if self.duplicate_group_sha256 is not None:
            _require_sha256(
                self.duplicate_group_sha256, name="duplicate_group_sha256"
            )
        if self.verification_receipt_sha256 is not None:
            _require_sha256(
                self.verification_receipt_sha256,
                name="verification_receipt_sha256",
            )
        if self.score is not None:
            if isinstance(self.score, bool) or not isinstance(
                self.score, numbers.Real
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD", "score must be a real number"
                )
            score = float(self.score)
            if not math.isfinite(score):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD", "score must be finite"
                )
            object.__setattr__(self, "score", score)
        self._validate_score_status()
        self._validate_duplicate_status()
        self._validate_verification_status()
        self._validate_independence()
        canonical_provenance = self._canonical_provenance()
        object.__setattr__(self, "provenance", canonical_provenance)
        self._validate_required_provenance(canonical_provenance)

    def _validate_score_status(self) -> None:
        if self.score_status == SCORED:
            if self.score is None:
                raise SuccessorScoreRecordError(
                    "SCORE_NOT_INDEPENDENT",
                    "a SCORED successor must carry its own score",
                )
            if self.failure is not None:
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD", "a SCORED successor cannot carry a failure"
                )
            if (
                self.scorer_receipt_sha256 is None
                or self.proposal_fingerprint_sha256 is None
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "a SCORED successor needs its own scorer and proposal receipts",
                )
            if (
                self.backend_id is None
                or self.scorer_config_fingerprint_sha256 is None
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "a SCORED successor needs backend_id and config fingerprint",
                )
        elif self.score_status == SCORE_FAILED:
            if self.score is not None:
                raise SuccessorScoreRecordError(
                    "SCORE_NOT_INDEPENDENT",
                    "a score failure must not carry any score value",
                )
            if self.failure is None or self.failure.stage != SCORE:
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "SCORE_FAILED needs a SCORE-stage failure record",
                )
            if (
                self.scorer_receipt_sha256 is None
                or self.proposal_fingerprint_sha256 is None
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "SCORE_FAILED needs the attempted scorer and proposal receipts",
                )
            if (
                self.backend_id is None
                or self.scorer_config_fingerprint_sha256 is None
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "SCORE_FAILED needs backend_id and config fingerprint",
                )
        elif self.score_status == NOT_SCORED:
            if self.score is not None:
                raise SuccessorScoreRecordError(
                    "SCORE_NOT_INDEPENDENT",
                    "a NOT_SCORED successor cannot carry a score",
                )
            if self.failure is not None and self.failure.stage == SCORE:
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "a NOT_SCORED successor cannot carry a SCORE-stage failure",
                )
        elif self.score_status == NOT_ELIGIBLE:
            if self.score is not None:
                raise SuccessorScoreRecordError(
                    "SCORE_NOT_INDEPENDENT",
                    "a NOT_ELIGIBLE successor cannot carry a score",
                )
            if self.failure is None:
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD", "NOT_ELIGIBLE needs a failure record"
                )
            if self.scorer_receipt_sha256 is not None:
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "NOT_ELIGIBLE must not record a scorer call",
                )

    def _validate_duplicate_status(self) -> None:
        if self.duplicate_status == NOT_DUPLICATE:
            if (
                self.duplicate_group_sha256 is not None
                or self.duplicate_of_candidate_id is not None
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "NOT_DUPLICATE cannot carry duplicate group/peer fields",
                )
            return
        if self.duplicate_group_sha256 is None:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "a duplicate needs a duplicate group digest"
            )
        if self.duplicate_of_candidate_id is not None:
            _require_token(
                self.duplicate_of_candidate_id,
                name="duplicate_of_candidate_id",
            )
            if self.duplicate_of_candidate_id == self.candidate_id:
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD", "a candidate cannot duplicate itself"
                )

    def _validate_verification_status(self) -> None:
        if self.verification_status == UNVERIFIED:
            if self.verification_receipt_sha256 is not None:
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "UNVERIFIED cannot carry a verification receipt",
                )
        elif (
            self.verification_status == VERIFIED
            and self.verification_receipt_sha256 is None
        ):
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "VERIFIED needs a verification receipt"
            )
        elif (
            self.verification_status == VERIFICATION_REJECTED
            and self.verification_receipt_sha256 is None
        ):
            raise SuccessorScoreRecordError(
                "INVALID_RECORD",
                "REJECTED verification needs a verification receipt",
            )

    def _validate_independence(self) -> None:
        if (
            self.scorer_receipt_sha256 is not None
            and self.scorer_receipt_sha256 == self.source_search_receipt_sha256
        ):
            raise SuccessorScoreRecordError(
                "SCORE_NOT_INDEPENDENT",
                "the scorer receipt aliases the search receipt",
            )
        if self.score_status in (SCORED, SCORE_FAILED) and (
            self.scorer_receipt_sha256 == self.source_search_receipt_sha256
        ):
            raise SuccessorScoreRecordError(
                "SCORE_NOT_INDEPENDENT",
                "successor scoring must use its own scorer receipt",
            )

    @property
    def original_score_inherited(self) -> bool:
        """Structural constant: this record has no path to a parent score."""

        return False

    @property
    def failure_code(self) -> str | None:
        """The closed failure code, if this record carries a failure."""

        return None if self.failure is None else self.failure.code

    @property
    def score_binary64_hex(self) -> str | None:
        if self.score is None:
            return None
        return _score_hex(self.score)

    def _canonical_provenance(self) -> tuple[SuccessorScoreProvenance, ...]:
        for entry in self.provenance:
            if not isinstance(entry, SuccessorScoreProvenance):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "provenance entries must be SuccessorScoreProvenance",
                )
        ordered = tuple(
            sorted(
                self.provenance,
                key=lambda entry: (
                    entry.source,
                    entry.receipt_sha256 or "",
                    entry.detail,
                ),
            )
        )
        if len(set(ordered)) != len(ordered):
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "duplicate provenance entries are not allowed"
            )
        if not ordered:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "a successor score record needs provenance"
            )
        return ordered

    def _validate_required_provenance(
        self, provenance: tuple[SuccessorScoreProvenance, ...]
    ) -> None:
        search_entries = [entry for entry in provenance if entry.source == SEARCH]
        if not search_entries or any(
            entry.receipt_sha256 != self.source_search_receipt_sha256
            for entry in search_entries
        ):
            raise SuccessorScoreRecordError(
                "INVALID_RECORD",
                "provenance must bind the source search receipt",
            )
        if self.score_status in (SCORED, SCORE_FAILED):
            adapter_entries = [
                entry for entry in provenance if entry.source == ADAPTER
            ]
            if not adapter_entries or all(
                entry.receipt_sha256 != self.source_coordinate_evidence_sha256
                for entry in adapter_entries
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "scored/failed provenance must bind coordinate evidence",
                )
            scorer_entries = [
                entry for entry in provenance if entry.source == SCORER
            ]
            if not scorer_entries or all(
                entry.receipt_sha256 != self.scorer_receipt_sha256
                for entry in scorer_entries
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "scored/failed provenance must bind the scorer receipt",
                )
        if self.duplicate_status != NOT_DUPLICATE:
            duplicate_entries = [
                entry for entry in provenance if entry.source == DUPLICATE
            ]
            if not duplicate_entries or all(
                entry.receipt_sha256 != self.duplicate_group_sha256
                for entry in duplicate_entries
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "duplicate provenance must bind the duplicate group digest",
                )
        if self.verification_receipt_sha256 is not None:
            verification_entries = [
                entry
                for entry in provenance
                if entry.source == VERIFICATION_SOURCE
            ]
            if not verification_entries or all(
                entry.receipt_sha256 != self.verification_receipt_sha256
                for entry in verification_entries
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD",
                    "verification provenance must bind the verification receipt",
                )

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "schema_id": "betelgeuze.r7_sf_successor_score_record/1.0.0",
            "contract": self.contract,
            "target_id": self.target_id,
            "candidate_id": self.candidate_id,
            "source_kind": self.source_kind,
            "source_search_receipt_sha256": self.source_search_receipt_sha256,
            "source_coordinate_evidence_sha256": (
                self.source_coordinate_evidence_sha256
            ),
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "score_status": self.score_status,
            "scorer_receipt_sha256": self.scorer_receipt_sha256,
            "proposal_fingerprint_sha256": self.proposal_fingerprint_sha256,
            "score": self.score,
            "score_binary64_hex": self.score_binary64_hex,
            "original_score_inherited": self.original_score_inherited,
            "backend_id": self.backend_id,
            "scorer_config_fingerprint_sha256": self.scorer_config_fingerprint_sha256,
            "failure": None if self.failure is None else self.failure.to_dict(),
            "failure_code": self.failure_code,
            "duplicate_status": self.duplicate_status,
            "duplicate_group_sha256": self.duplicate_group_sha256,
            "duplicate_of_candidate_id": self.duplicate_of_candidate_id,
            "verification_status": self.verification_status,
            "verification_receipt_sha256": self.verification_receipt_sha256,
            "provenance": [entry.to_dict() for entry in self.provenance],
        }
        payload["record_sha256"] = _digest(payload)
        return payload

    @property
    def record_sha256(self) -> str:
        payload = self.to_dict()
        payload.pop("record_sha256")
        return _digest(payload)

    @classmethod
    def not_scored(
        cls,
        *,
        target_id: str,
        candidate_id: str,
        source_search_receipt_sha256: str,
        source_coordinate_evidence_sha256: str,
        context_fingerprint_sha256: str,
        proposal_fingerprint_sha256: str | None = None,
        failure: SuccessorScoreFailure | None = None,
        duplicate_status: str = NOT_DUPLICATE,
        duplicate_group_sha256: str | None = None,
        duplicate_of_candidate_id: str | None = None,
        verification_status: str = UNVERIFIED,
        verification_receipt_sha256: str | None = None,
        provenance: Sequence[SuccessorScoreProvenance] = (),
        backend_id: str | None = None,
        scorer_config_fingerprint_sha256: str | None = None,
    ) -> "SuccessorScoreRecord":
        return cls(
            target_id=target_id,
            candidate_id=candidate_id,
            source_search_receipt_sha256=source_search_receipt_sha256,
            source_coordinate_evidence_sha256=source_coordinate_evidence_sha256,
            context_fingerprint_sha256=context_fingerprint_sha256,
            score_status=NOT_SCORED,
            scorer_receipt_sha256=None,
            proposal_fingerprint_sha256=proposal_fingerprint_sha256,
            score=None,
            failure=failure,
            backend_id=backend_id,
            scorer_config_fingerprint_sha256=scorer_config_fingerprint_sha256,
            duplicate_status=duplicate_status,
            duplicate_group_sha256=duplicate_group_sha256,
            duplicate_of_candidate_id=duplicate_of_candidate_id,
            verification_status=verification_status,
            verification_receipt_sha256=verification_receipt_sha256,
            provenance=_base_provenance(
                source_search_receipt_sha256=source_search_receipt_sha256,
                source_coordinate_evidence_sha256=(
                    source_coordinate_evidence_sha256
                ),
                scorer_receipt_sha256=None,
                duplicate_status=duplicate_status,
                duplicate_group_sha256=duplicate_group_sha256,
                verification_receipt_sha256=verification_receipt_sha256,
                extras=provenance,
            ),
        )

    @classmethod
    def scored(
        cls,
        *,
        target_id: str,
        candidate_id: str,
        source_search_receipt_sha256: str,
        source_coordinate_evidence_sha256: str,
        context_fingerprint_sha256: str,
        proposal_fingerprint_sha256: str,
        scorer_receipt_sha256: str,
        score: float,
        duplicate_status: str = NOT_DUPLICATE,
        duplicate_group_sha256: str | None = None,
        duplicate_of_candidate_id: str | None = None,
        verification_status: str = UNVERIFIED,
        verification_receipt_sha256: str | None = None,
        provenance: Sequence[SuccessorScoreProvenance] = (),
        backend_id: str | None = None,
        scorer_config_fingerprint_sha256: str | None = None,
    ) -> "SuccessorScoreRecord":
        return cls(
            target_id=target_id,
            candidate_id=candidate_id,
            source_search_receipt_sha256=source_search_receipt_sha256,
            source_coordinate_evidence_sha256=source_coordinate_evidence_sha256,
            context_fingerprint_sha256=context_fingerprint_sha256,
            score_status=SCORED,
            scorer_receipt_sha256=scorer_receipt_sha256,
            proposal_fingerprint_sha256=proposal_fingerprint_sha256,
            score=score,
            failure=None,
            backend_id=backend_id,
            scorer_config_fingerprint_sha256=scorer_config_fingerprint_sha256,
            duplicate_status=duplicate_status,
            duplicate_group_sha256=duplicate_group_sha256,
            duplicate_of_candidate_id=duplicate_of_candidate_id,
            verification_status=verification_status,
            verification_receipt_sha256=verification_receipt_sha256,
            provenance=_base_provenance(
                source_search_receipt_sha256=source_search_receipt_sha256,
                source_coordinate_evidence_sha256=(
                    source_coordinate_evidence_sha256
                ),
                scorer_receipt_sha256=scorer_receipt_sha256,
                duplicate_status=duplicate_status,
                duplicate_group_sha256=duplicate_group_sha256,
                verification_receipt_sha256=verification_receipt_sha256,
                extras=provenance,
            ),
        )

    @classmethod
    def score_failed(
        cls,
        *,
        target_id: str,
        candidate_id: str,
        source_search_receipt_sha256: str,
        source_coordinate_evidence_sha256: str,
        context_fingerprint_sha256: str,
        proposal_fingerprint_sha256: str,
        scorer_receipt_sha256: str,
        failure: SuccessorScoreFailure,
        duplicate_status: str = NOT_DUPLICATE,
        duplicate_group_sha256: str | None = None,
        duplicate_of_candidate_id: str | None = None,
        verification_status: str = UNVERIFIED,
        verification_receipt_sha256: str | None = None,
        provenance: Sequence[SuccessorScoreProvenance] = (),
        backend_id: str | None = None,
        scorer_config_fingerprint_sha256: str | None = None,
    ) -> "SuccessorScoreRecord":
        return cls(
            target_id=target_id,
            candidate_id=candidate_id,
            source_search_receipt_sha256=source_search_receipt_sha256,
            source_coordinate_evidence_sha256=source_coordinate_evidence_sha256,
            context_fingerprint_sha256=context_fingerprint_sha256,
            score_status=SCORE_FAILED,
            scorer_receipt_sha256=scorer_receipt_sha256,
            proposal_fingerprint_sha256=proposal_fingerprint_sha256,
            score=None,
            failure=failure,
            backend_id=backend_id,
            scorer_config_fingerprint_sha256=scorer_config_fingerprint_sha256,
            duplicate_status=duplicate_status,
            duplicate_group_sha256=duplicate_group_sha256,
            duplicate_of_candidate_id=duplicate_of_candidate_id,
            verification_status=verification_status,
            verification_receipt_sha256=verification_receipt_sha256,
            provenance=_base_provenance(
                source_search_receipt_sha256=source_search_receipt_sha256,
                source_coordinate_evidence_sha256=(
                    source_coordinate_evidence_sha256
                ),
                scorer_receipt_sha256=scorer_receipt_sha256,
                duplicate_status=duplicate_status,
                duplicate_group_sha256=duplicate_group_sha256,
                verification_receipt_sha256=verification_receipt_sha256,
                extras=provenance,
            ),
        )

    @classmethod
    def from_scoring_row(
        cls,
        row: ExternalScoringRow,
        *,
        target_id: str,
        duplicate_status: str = NOT_DUPLICATE,
        duplicate_group_sha256: str | None = None,
        duplicate_of_candidate_id: str | None = None,
        verification_status: str = UNVERIFIED,
        verification_receipt_sha256: str | None = None,
        provenance: Sequence[SuccessorScoreProvenance] = (),
    ) -> "SuccessorScoreRecord":
        """Convert a scored/failed successor row; cap and prep rows stay in accounting.

        A not-run cap row was never adapted, and a prep failure has no scorer-valid
        coordinate evidence.  Both must remain visible in the batch row accounting;
        inventing a coordinate digest for them here would misstate the source.
        """

        if not isinstance(row, ExternalScoringRow):
            raise TypeError("row must be ExternalScoringRow")
        if row.source_kind != SUCCESSOR:
            raise SuccessorScoreRecordError(
                "ORIGINAL_SCORE_INHERITANCE",
                "scoring rows for an original pose are not successor scores",
            )
        if row.source_receipt_sha256 is None:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD", "successor row has no search receipt"
            )
        if row.coordinate_evidence_sha256 is None:
            raise SuccessorScoreRecordError(
                "INVALID_RECORD",
                "row has no coordinate evidence; keep it in batch accounting",
            )
        common = {
            "target_id": target_id,
            "candidate_id": row.candidate_id,
            "source_search_receipt_sha256": row.source_receipt_sha256,
            "source_coordinate_evidence_sha256": row.coordinate_evidence_sha256,
            "context_fingerprint_sha256": row.context_fingerprint_sha256,
            "duplicate_status": duplicate_status,
            "duplicate_group_sha256": duplicate_group_sha256,
            "duplicate_of_candidate_id": duplicate_of_candidate_id,
            "verification_status": verification_status,
            "verification_receipt_sha256": verification_receipt_sha256,
            "provenance": provenance,
            "backend_id": row.backend_id,
            "scorer_config_fingerprint_sha256": (
                row.scorer_config_fingerprint_sha256
            ),
        }
        if row.score_status == SCORED:
            if row.score is None or row.proposal_fingerprint_sha256 is None:
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD", "scored row lacks its proposal/score"
                )
            if row.scorer_receipt_sha256 is None:
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD", "scored row lacks its scorer receipt"
                )
            return cls.scored(
                **common,
                proposal_fingerprint_sha256=row.proposal_fingerprint_sha256,
                scorer_receipt_sha256=row.scorer_receipt_sha256,
                score=row.score,
            )
        if row.score_status == SCORE_FAILED:
            if row.error_code is None or row.error_message is None:
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD", "failed row lacks its failure record"
                )
            if (
                row.proposal_fingerprint_sha256 is None
                or row.scorer_receipt_sha256 is None
            ):
                raise SuccessorScoreRecordError(
                    "INVALID_RECORD", "failed row lacks its receipts"
                )
            return cls.score_failed(
                **common,
                proposal_fingerprint_sha256=row.proposal_fingerprint_sha256,
                scorer_receipt_sha256=row.scorer_receipt_sha256,
                failure=SuccessorScoreFailure(
                    stage=SCORE,
                    code=row.error_code,
                    message=row.error_message,
                ),
            )
        raise SuccessorScoreRecordError(
            "INVALID_RECORD",
            "only SCORED/SCORE_FAILED rows carry successor score records",
        )
