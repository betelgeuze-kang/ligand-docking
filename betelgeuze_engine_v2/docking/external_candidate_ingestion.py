"""CASF external-candidate ingestion bridge for R7-SF (synthetic/interface only).

This module is the *interface* between the frozen external candidate identity
contract (:mod:`external_candidate_contract`) and the pose adapter
(:mod:`external_pose_adapter`).  It never opens, unpickles, or otherwise reads a
real CASF file.  Deserialization is an injected callable: production wiring must
provide a reviewed, sandboxed decoder later; tests inject synthetic decoders.

The bridge fails closed on missing candidate/source identity, missing topology or
reference digests, missing coordinates, source/payload digest disagreement, and
receipt-policy violation (an original pose must have no engine search receipt; a
successor must carry one).  It returns only an :class:`ExternalPoseInput`; scoring
and proposal conversion remain the adapter's and scorer seam's responsibility.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .external_candidate_contract import ExternalCandidateSource
from .external_pose_adapter import (
    ANGSTROM,
    ORIGINAL_POSE,
    SUCCESSOR,
    ExternalPoseAdapterError,
    ExternalPoseInput,
)
from .external_scoring_context import ExternalScoringContext

__all__ = [
    "DECODER_CONTRACT_VIOLATION",
    "DECODER_RAISED",
    "IDENTITY_MISSING",
    "INGESTION_CONTRACT",
    "INGESTION_ERROR_CODES",
    "PAYLOAD_DIGEST_MISMATCH",
    "REFERENCE_MISSING",
    "TOPOLOGY_MISSING",
    "COORDINATES_MISSING",
    "SOURCE_MISMATCH",
    "SOURCE_SUPPORT_INVALID",
    "BINDING_MISMATCH",
    "RECEIPT_POLICY",
    "POSE_INPUT_INVALID",
    "DecodedExternalCandidate",
    "ExternalCandidateIngestionError",
    "bridge_decoded_candidate",
    "decode_external_candidate",
    "ingest_external_candidate",
]

INGESTION_CONTRACT = "r7-sf-external-candidate-ingestion/1.0.0"

DECODER_RAISED = "DECODER_RAISED"
DECODER_CONTRACT_VIOLATION = "DECODER_CONTRACT_VIOLATION"
SOURCE_SUPPORT_INVALID = "SOURCE_SUPPORT_INVALID"
IDENTITY_MISSING = "IDENTITY_MISSING"
TOPOLOGY_MISSING = "TOPOLOGY_MISSING"
COORDINATES_MISSING = "COORDINATES_MISSING"
REFERENCE_MISSING = "REFERENCE_MISSING"
SOURCE_MISMATCH = "SOURCE_MISMATCH"
PAYLOAD_DIGEST_MISMATCH = "PAYLOAD_DIGEST_MISMATCH"
BINDING_MISMATCH = "BINDING_MISMATCH"
RECEIPT_POLICY = "RECEIPT_POLICY"
POSE_INPUT_INVALID = "POSE_INPUT_INVALID"

INGESTION_ERROR_CODES = frozenset(
    {
        DECODER_RAISED,
        DECODER_CONTRACT_VIOLATION,
        SOURCE_SUPPORT_INVALID,
        IDENTITY_MISSING,
        TOPOLOGY_MISSING,
        COORDINATES_MISSING,
        REFERENCE_MISSING,
        SOURCE_MISMATCH,
        PAYLOAD_DIGEST_MISMATCH,
        BINDING_MISMATCH,
        RECEIPT_POLICY,
        POSE_INPUT_INVALID,
    }
)

_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_TARGET_RE = re.compile(r"[0-9][0-9a-z]{3}\Z")


class ExternalCandidateIngestionError(ValueError):
    """A decoded external candidate cannot be bridged fail-closed."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        source_sha256: str | None = None,
        candidate_id: str | None = None,
    ) -> None:
        if code not in INGESTION_ERROR_CODES:
            raise ValueError(f"unknown ingestion error code: {code!r}")
        super().__init__(message)
        self.code = code
        self.source_sha256 = source_sha256
        self.candidate_id = candidate_id


@dataclass(frozen=True)
class DecodedExternalCandidate:
    """Synthetic decoder output: pose geometry plus ligand/source identity.

    A real decoder (not implemented here) would produce this record from a
    reviewed, sandboxed parse of one CASF posed candidate.  Digests are the
    identities the adapter verifies against the shared target context; the bridge
    never trusts a digest without checking it against the source and context.
    ``topology_sha256`` is the decoded ligand-topology structure digest,
    ``partial_charges_sha256`` the charge-model digest, and ``reference_sha256``
    the reference ligand/residue binding digest.
    """

    candidate_id: str
    target_id: str
    coordinates: tuple[tuple[float, float, float], ...] | None
    elements: tuple[str, ...] | None
    source_sha256: str | None = None
    topology_sha256: str | None = None
    partial_charges_sha256: str | None = None
    reference_sha256: str | None = None
    context_fingerprint_sha256: str | None = None
    coordinate_frame_id: str | None = None
    atom_mapping: tuple[int, ...] | None = None
    units: str = ANGSTROM
    source_file_name: str | None = None


def _require_sha256(value: Any, *, code: str, name: str) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise ExternalCandidateIngestionError(
            code, f"{name} must be a lowercase 64-hex sha256 digest"
        )
    if value == "0" * 64:
        raise ExternalCandidateIngestionError(
            code, f"{name} must not be the all-zero placeholder digest"
        )
    return value


def _is_token(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and not any(character.isspace() for character in value)
    )


def decode_external_candidate(
    source: ExternalCandidateSource,
    decoder: Callable[[ExternalCandidateSource], DecodedExternalCandidate],
) -> DecodedExternalCandidate:
    """Invoke the injected decoder and require a source-bound decoded record.

    No file is opened here.  A decoder that raises is wrapped in a typed
    ``DECODER_RAISED`` error (the original exception is chained); a decoder that
    returns the wrong type or a record for a different source digest is rejected
    with ``DECODER_CONTRACT_VIOLATION`` / ``PAYLOAD_DIGEST_MISMATCH``.
    """

    if not isinstance(source, ExternalCandidateSource):
        raise ExternalCandidateIngestionError(
            SOURCE_SUPPORT_INVALID,
            "source must be an ExternalCandidateSource",
        )
    if not callable(decoder):
        raise TypeError("decoder must be callable")
    try:
        decoded = decoder(source)
    except Exception as exc:  # decoder is untrusted input boundary
        raise ExternalCandidateIngestionError(
            DECODER_RAISED,
            f"injected external-candidate decoder raised "
            f"{type(exc).__name__}: {exc}",
            source_sha256=source.sha256,
        ) from exc
    if not isinstance(decoded, DecodedExternalCandidate):
        raise ExternalCandidateIngestionError(
            DECODER_CONTRACT_VIOLATION,
            "injected decoder must return DecodedExternalCandidate",
            source_sha256=source.sha256,
        )
    if not isinstance(decoded.source_sha256, str) or (
        decoded.source_sha256 != source.sha256
    ):
        raise ExternalCandidateIngestionError(
            PAYLOAD_DIGEST_MISMATCH,
            "decoded payload source digest does not match the external candidate",
            source_sha256=source.sha256,
        )
    if decoded.source_file_name is not None and (
        decoded.source_file_name != source.file_name
    ):
        raise ExternalCandidateIngestionError(
            SOURCE_MISMATCH,
            "decoded payload source file name does not match the source",
            source_sha256=source.sha256,
        )
    return decoded


def _validate_decoded_identity(
    source: ExternalCandidateSource, decoded: DecodedExternalCandidate
) -> tuple[str, str]:
    candidate_id = decoded.candidate_id
    if not _is_token(candidate_id):
        raise ExternalCandidateIngestionError(
            IDENTITY_MISSING,
            "decoded candidate_id must be a non-empty token without whitespace",
            source_sha256=source.sha256,
        )
    target_id = decoded.target_id
    if not isinstance(target_id, str) or _TARGET_RE.fullmatch(target_id) is None:
        raise ExternalCandidateIngestionError(
            IDENTITY_MISSING,
            "decoded target_id must be a pdb id",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    if target_id != source.target_id:
        raise ExternalCandidateIngestionError(
            SOURCE_MISMATCH,
            f"decoded target {target_id!r} does not match source target "
            f"{source.target_id!r}",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    return candidate_id, target_id


def _validate_decoded_payload(
    source: ExternalCandidateSource,
    decoded: DecodedExternalCandidate,
    candidate_id: str,
) -> None:
    if decoded.coordinates is None or len(decoded.coordinates) == 0:
        raise ExternalCandidateIngestionError(
            COORDINATES_MISSING,
            "decoded pose has no coordinates",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    if decoded.elements is None or len(decoded.elements) == 0:
        raise ExternalCandidateIngestionError(
            COORDINATES_MISSING,
            "decoded pose has no element sequence",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    if len(decoded.coordinates) != len(decoded.elements):
        raise ExternalCandidateIngestionError(
            COORDINATES_MISSING,
            "decoded elements and coordinates disagree on atom count",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    topology = decoded.topology_sha256
    if topology is None:
        raise ExternalCandidateIngestionError(
            TOPOLOGY_MISSING,
            "decoded pose has no ligand-topology digest",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    _require_sha256(
        topology,
        code=TOPOLOGY_MISSING,
        name="topology_sha256",
    )
    if decoded.partial_charges_sha256 is None:
        raise ExternalCandidateIngestionError(
            REFERENCE_MISSING,
            "decoded pose has no partial-charge digest",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    _require_sha256(
        decoded.partial_charges_sha256,
        code=REFERENCE_MISSING,
        name="partial_charges_sha256",
    )
    if decoded.reference_sha256 is None:
        raise ExternalCandidateIngestionError(
            REFERENCE_MISSING,
            "decoded pose has no reference binding digest",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    _require_sha256(
        decoded.reference_sha256,
        code=REFERENCE_MISSING,
        name="reference_sha256",
    )
    if decoded.context_fingerprint_sha256 is None:
        raise ExternalCandidateIngestionError(
            REFERENCE_MISSING,
            "decoded pose has no target context fingerprint",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    _require_sha256(
        decoded.context_fingerprint_sha256,
        code=REFERENCE_MISSING,
        name="context_fingerprint_sha256",
    )
    if not _is_token(decoded.coordinate_frame_id):
        raise ExternalCandidateIngestionError(
            REFERENCE_MISSING,
            "decoded pose has no coordinate_frame_id token",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    if decoded.units != ANGSTROM:
        raise ExternalCandidateIngestionError(
            POSE_INPUT_INVALID,
            "decoded pose units must be 'angstrom'",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )


def bridge_decoded_candidate(
    source: ExternalCandidateSource,
    decoded: DecodedExternalCandidate,
    *,
    source_kind: str,
    context: ExternalScoringContext,
    search_receipt_sha256: str | None = None,
    proposal_index: int = 0,
) -> ExternalPoseInput:
    """Bind a decoded payload into one independent :class:`ExternalPoseInput`.

    The shared target context is the authority for ligand topology, charge model,
    reference binding, coordinate frame, and target identity.  The decoded
    digests are required to equal that context before the pose input is created;
    a payload that merely has *some* topology digest cannot be mixed into another
    target's context.  ORIGINAL_POSE must have no search receipt; SUCCESSOR must
    have one.  This function performs no scoring and constructs no proposal.
    """

    if not isinstance(source, ExternalCandidateSource):
        raise ExternalCandidateIngestionError(
            SOURCE_SUPPORT_INVALID,
            "source must be an ExternalCandidateSource",
        )
    if not isinstance(decoded, DecodedExternalCandidate):
        raise ExternalCandidateIngestionError(
            DECODER_CONTRACT_VIOLATION,
            "decoded payload must be DecodedExternalCandidate",
        )
    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if source_kind not in (ORIGINAL_POSE, SUCCESSOR):
        raise ExternalCandidateIngestionError(
            POSE_INPUT_INVALID,
            "source_kind must be ORIGINAL_POSE or SUCCESSOR",
            source_sha256=source.sha256,
        )
    if source_kind == ORIGINAL_POSE and search_receipt_sha256 is not None:
        raise ExternalCandidateIngestionError(
            RECEIPT_POLICY,
            "an original external pose must not carry a search receipt",
            source_sha256=source.sha256,
        )
    if source_kind == SUCCESSOR and search_receipt_sha256 is None:
        raise ExternalCandidateIngestionError(
            RECEIPT_POLICY,
            "a successor pose must carry its search receipt digest",
            source_sha256=source.sha256,
        )
    if search_receipt_sha256 is not None:
        try:
            _require_sha256(
                search_receipt_sha256,
                code=RECEIPT_POLICY,
                name="search_receipt_sha256",
            )
        except ExternalCandidateIngestionError as exc:
            raise ExternalCandidateIngestionError(
                RECEIPT_POLICY,
                str(exc),
                source_sha256=source.sha256,
            ) from exc

    if decoded.source_sha256 != source.sha256:
        raise ExternalCandidateIngestionError(
            PAYLOAD_DIGEST_MISMATCH,
            "decoded payload source digest does not match the external candidate",
            source_sha256=source.sha256,
        )
    if decoded.source_file_name is not None and (
        decoded.source_file_name != source.file_name
    ):
        raise ExternalCandidateIngestionError(
            SOURCE_MISMATCH,
            "decoded payload source file name does not match the source",
            source_sha256=source.sha256,
        )
    candidate_id, target_id = _validate_decoded_identity(source, decoded)
    _validate_decoded_payload(source, decoded, candidate_id)

    if context.target_id != target_id:
        raise ExternalCandidateIngestionError(
            BINDING_MISMATCH,
            f"shared context target {context.target_id!r} does not match "
            f"candidate target {target_id!r}",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        )
    bindings = (
        (
            "topology_sha256",
            decoded.topology_sha256,
            context.ligand_topology.system_sha256,
        ),
        (
            "partial_charges_sha256",
            decoded.partial_charges_sha256,
            context.ligand_partial_charges_sha256,
        ),
        (
            "reference_sha256",
            decoded.reference_sha256,
            context.reference.fingerprint_sha256,
        ),
        (
            "context_fingerprint_sha256",
            decoded.context_fingerprint_sha256,
            context.fingerprint_sha256,
        ),
        (
            "coordinate_frame_id",
            decoded.coordinate_frame_id,
            context.reference.coordinate_frame_id,
        ),
    )
    for field_name, observed, expected in bindings:
        if observed != expected:
            raise ExternalCandidateIngestionError(
                BINDING_MISMATCH,
                f"decoded {field_name} is not the shared target context's binding",
                source_sha256=source.sha256,
                candidate_id=candidate_id,
            )

    try:
        return ExternalPoseInput(
            candidate_id=candidate_id,
            target_id=target_id,
            source_kind=source_kind,
            coordinates=decoded.coordinates,
            elements=decoded.elements,
            topology_sha256=decoded.topology_sha256,
            partial_charges_sha256=decoded.partial_charges_sha256,
            reference_sha256=decoded.reference_sha256,
            context_fingerprint_sha256=decoded.context_fingerprint_sha256,
            coordinate_frame_id=decoded.coordinate_frame_id,
            units=decoded.units,
            atom_mapping=decoded.atom_mapping,
            source_receipt_sha256=search_receipt_sha256,
            proposal_index=proposal_index,
        )
    except ExternalPoseAdapterError as exc:
        raise ExternalCandidateIngestionError(
            POSE_INPUT_INVALID,
            f"decoded pose is not a valid external pose input ({exc.code}): {exc}",
            source_sha256=source.sha256,
            candidate_id=candidate_id,
        ) from exc


def ingest_external_candidate(
    source: ExternalCandidateSource,
    *,
    decoder: Callable[[ExternalCandidateSource], DecodedExternalCandidate],
    source_kind: str,
    context: ExternalScoringContext,
    search_receipt_sha256: str | None = None,
    proposal_index: int = 0,
) -> ExternalPoseInput:
    """Decode and bridge one candidate in a single fail-closed call."""

    decoded = decode_external_candidate(source, decoder)
    return bridge_decoded_candidate(
        source,
        decoded,
        source_kind=source_kind,
        context=context,
        search_receipt_sha256=search_receipt_sha256,
        proposal_index=proposal_index,
    )
