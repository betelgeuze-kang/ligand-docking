"""Fail-closed conversion of one external pose into a scorer-ready proposal (R7-SF).

The conversion keeps every identity the scorer checks:

* the target-level ligand topology (atom count, element order, bond graph);
* the target-level partial charges and reference binding;
* the target-level problem and torsion-search-space fingerprints;
* a deterministic proposal fingerprint over the *converted* coordinates.

An external candidate is never searched, minimised, or re-scored here.  The pose is
re-ordered into ligand-topology atom order with an explicit bijection, verified for
finite angstrom-scale geometry, and turned into a real
:class:`betelgeuze_engine_v2.docking.proposals.DockingProposal`.  Any mismatch raises
an :class:`ExternalPoseAdapterError` with a closed-set code; nothing is coerced.

The proposal carries an identity rigid transform and a zero torsion vector because an
external pose has no engine search state.  The scorer's energy uses
``proposal.coordinates`` only; this module never claims the carrier is a search result.
Real-scorer physics remains unverified (see docs/r7/R7-SF-EXTERNAL-SCORING-CONTRACT.md).
"""

from __future__ import annotations

import hashlib
import json
import math
import numbers
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import torch

from ..stack_round1_hardening import _stable_candidate_id
from .external_scoring_context import (
    ExternalLigandTopology,
    ExternalScoringContext,
    ExternalScoringContextMismatch,
    canonical_element,
)
from .identity import coordinate_fingerprint
from .proposals import (
    DockingProposal,
    DockingProposalError,
    _proposal_fingerprint,
)

__all__ = [
    "ADAPTER_CONTRACT",
    "ANGSTROM",
    "IDENTITY_MISMATCH",
    "INVALID_CANDIDATE",
    "NOT_ATTEMPTED",
    "ORIGINAL_POSE",
    "POCKET_CONTEXT_MISMATCH",
    "PROPOSAL_CONTRACT_UNSUPPORTED",
    "SCORE_FAILED_PROPOSAL_VALIDATION",
    "SUCCESSOR",
    "ExternalPoseAdapterError",
    "ExternalPoseInput",
    "ExternalProposal",
    "adapt_external_pose",
]

ADAPTER_CONTRACT = "r7-sf-external-pose-adapter/1.0.0"

ORIGINAL_POSE = "ORIGINAL_POSE"
SUCCESSOR = "SUCCESSOR"
SOURCE_KINDS = frozenset({ORIGINAL_POSE, SUCCESSOR})

#: Closed rejection-code set from the R7-SF feasibility contract.
INVALID_CANDIDATE = "INVALID_CANDIDATE"
IDENTITY_MISMATCH = "IDENTITY_MISMATCH"
POCKET_CONTEXT_MISMATCH = "POCKET_CONTEXT_MISMATCH"
PROPOSAL_CONTRACT_UNSUPPORTED = "PROPOSAL_CONTRACT_UNSUPPORTED"
SCORE_FAILED_PROPOSAL_VALIDATION = "SCORE_FAILED_PROPOSAL_VALIDATION"
NOT_ATTEMPTED = "NOT_ATTEMPTED"

REJECTION_CODES = frozenset(
    {
        INVALID_CANDIDATE,
        IDENTITY_MISMATCH,
        POCKET_CONTEXT_MISMATCH,
        PROPOSAL_CONTRACT_UNSUPPORTED,
        SCORE_FAILED_PROPOSAL_VALIDATION,
        NOT_ATTEMPTED,
    }
)

#: The only coordinate unit this contract accepts.  The string is explicit so a
#: nanometre-scale array cannot slip through as an unlabelled float array.
ANGSTROM = "angstrom"

#: An external proposal has no engine search transform.  This marker is carried on the
#: binding receipt so a later real-scorer integration never treats it as search state.
EXTERNAL_POSE_TRANSFORM = "external-pose-identity-transform/1.0.0"

_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_TARGET_RE = re.compile(r"[0-9][0-9a-z]{3}\Z")

#: Fail-closed unit/geometry bounds.  Bond lengths are compared with the sum of
#: covalent radii; the window admits real single/double/aromatic bonds but rejects
#: atom-order swaps and nanometre-scale poses.  These are validation gates, not
#: physics or scoring parameters.
_BOND_LENGTH_LOWER_RATIO = 0.55
_BOND_LENGTH_UPPER_RATIO = 1.35
_MIN_NONBONDED_DISTANCE_ANGSTROM = 0.45
_MAX_ABSOLUTE_COORDINATE_ANGSTROM = 10_000.0

_COVALENT_RADIUS_ANGSTROM = {
    "H": 0.31,
    "B": 0.84,
    "C": 0.76,
    "N": 0.71,
    "O": 0.66,
    "F": 0.57,
    "Si": 1.11,
    "P": 1.07,
    "S": 1.05,
    "Cl": 1.02,
    "Se": 1.20,
    "Br": 1.20,
    "I": 1.39,
}


class ExternalPoseAdapterError(ValueError):
    """An external pose cannot be converted into a scorer-valid proposal."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        candidate_id: str = "",
    ) -> None:
        if code not in REJECTION_CODES:
            raise ValueError("external pose adapter rejection code is not closed")
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.candidate_id = candidate_id


def _require_sha256(value: object, *, name: str) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE, f"{name} must be lowercase sha256 hex"
        )
    return value


def _coordinate_rows(value: object) -> tuple[tuple[float, float, float], ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE,
            "coordinates must be a sequence of (x, y, z) triples",
        )
    rows: list[tuple[float, float, float]] = []
    for row in value:
        if (
            isinstance(row, (str, bytes))
            or not isinstance(row, Sequence)
            or len(row) != 3
        ):
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE, "coordinates must be (x, y, z) triples"
            )
        triple: list[float] = []
        for item in row:
            if isinstance(item, bool) or not isinstance(item, numbers.Real):
                raise ExternalPoseAdapterError(
                    INVALID_CANDIDATE, "coordinate values must be real numbers"
                )
            try:
                number = float(item)
            except (OverflowError, ValueError) as exc:
                raise ExternalPoseAdapterError(
                    INVALID_CANDIDATE, "coordinate value is not convertible to float"
                ) from exc
            if not math.isfinite(number):
                raise ExternalPoseAdapterError(
                    INVALID_CANDIDATE, "coordinates must be finite"
                )
            triple.append(number)
        rows.append((triple[0], triple[1], triple[2]))
    if not rows:
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE, "coordinates must contain at least one atom"
        )
    return tuple(rows)


def _element_sequence(value: object) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE, "elements must be a sequence of element symbols"
        )
    return tuple(
        canonical_element(element, name="candidate element") for element in value
    )


def _atom_mapping(
    value: object,
    *,
    atom_count: int,
) -> tuple[int, ...] | None:
    if value is None:
        return None
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE, "atom_mapping must be a sequence of atom indices"
        )
    if len(value) != atom_count:
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE,
            "atom_mapping must have one target index per candidate atom",
        )
    mapping: list[int] = []
    for item in value:
        if type(item) is not int:
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE, "atom_mapping entries must be integers"
            )
        if not 0 <= item < atom_count:
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE, "atom_mapping entry is out of range"
            )
        mapping.append(item)
    if len(set(mapping)) != atom_count:
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE, "atom_mapping must be a bijection"
        )
    return tuple(mapping)


@dataclass(frozen=True)
class ExternalPoseInput:
    """One independent external pose input (original or successor).

    There is deliberately no score, score receipt, or parent-score field: original
    and successor scoring inputs are built only from pose geometry and identity.  A
    successor must carry its search receipt; an original external pose must not.
    """

    candidate_id: str
    target_id: str
    source_kind: str
    coordinates: tuple[tuple[float, float, float], ...]
    elements: tuple[str, ...]
    topology_sha256: str
    partial_charges_sha256: str
    reference_sha256: str
    context_fingerprint_sha256: str
    coordinate_frame_id: str
    units: str = ANGSTROM
    atom_mapping: tuple[int, ...] | None = None
    source_receipt_sha256: str | None = None
    proposal_index: int = 0

    def __post_init__(self) -> None:
        candidate_id = str(self.candidate_id or "")
        if (
            not candidate_id
            or candidate_id != candidate_id.strip()
            or any(character.isspace() for character in candidate_id)
        ):
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE,
                "candidate_id must be a non-empty token without whitespace",
            )
        if not isinstance(self.target_id, str) or _TARGET_RE.fullmatch(
            self.target_id
        ) is None:
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE, "target_id must be a pdb id"
            )
        if self.source_kind not in SOURCE_KINDS:
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE, "source_kind is not ORIGINAL_POSE/SUCCESSOR"
            )
        coordinates = _coordinate_rows(self.coordinates)
        elements = _element_sequence(self.elements)
        if len(elements) != len(coordinates):
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE,
                "elements and coordinates disagree on the atom count",
            )
        mapping = _atom_mapping(self.atom_mapping, atom_count=len(elements))
        topology_sha256 = _require_sha256(
            self.topology_sha256, name="topology_sha256"
        )
        partial_charges_sha256 = _require_sha256(
            self.partial_charges_sha256, name="partial_charges_sha256"
        )
        reference_sha256 = _require_sha256(
            self.reference_sha256, name="reference_sha256"
        )
        context_fingerprint_sha256 = _require_sha256(
            self.context_fingerprint_sha256,
            name="context_fingerprint_sha256",
        )
        coordinate_frame_id = str(self.coordinate_frame_id or "")
        if (
            not coordinate_frame_id
            or coordinate_frame_id != coordinate_frame_id.strip()
            or any(character.isspace() for character in coordinate_frame_id)
        ):
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE,
                "coordinate_frame_id must be a non-empty token without whitespace",
            )
        if self.units != ANGSTROM:
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE, "external pose units must be 'angstrom'"
            )
        if type(self.proposal_index) is not int or self.proposal_index < 0:
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE, "proposal_index must be a non-negative integer"
            )
        if self.source_receipt_sha256 is not None:
            _require_sha256(
                self.source_receipt_sha256, name="source_receipt_sha256"
            )
        if self.source_kind == ORIGINAL_POSE and self.source_receipt_sha256 is not None:
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE,
                "an external original pose must not carry an engine search receipt",
            )
        if self.source_kind == SUCCESSOR and self.source_receipt_sha256 is None:
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE,
                "a successor pose must carry its search receipt digest",
            )
        object.__setattr__(self, "candidate_id", candidate_id)
        object.__setattr__(self, "coordinates", coordinates)
        object.__setattr__(self, "elements", elements)
        object.__setattr__(self, "atom_mapping", mapping)
        object.__setattr__(self, "topology_sha256", topology_sha256)
        object.__setattr__(
            self, "partial_charges_sha256", partial_charges_sha256
        )
        object.__setattr__(self, "reference_sha256", reference_sha256)
        object.__setattr__(
            self,
            "context_fingerprint_sha256",
            context_fingerprint_sha256,
        )
        object.__setattr__(self, "coordinate_frame_id", coordinate_frame_id)
        object.__setattr__(self, "proposal_index", self.proposal_index)

    @property
    def atom_count(self) -> int:
        return len(self.coordinates)

    @property
    def resolved_atom_mapping(self) -> tuple[int, ...]:
        """Candidate atom index -> ligand-topology atom index (identity by default)."""

        if self.atom_mapping is None:
            return tuple(range(self.atom_count))
        return self.atom_mapping

    @property
    def mapping_sha256(self) -> str:
        payload = {
            "schema_id": "betelgeuze.r7_sf_external_atom_mapping/1.0.0",
            "atom_mapping": list(self.resolved_atom_mapping),
        }
        return _digest(payload)

    def identity_payload(self) -> dict[str, Any]:
        return {
            "schema_id": "betelgeuze.r7_sf_external_pose_input/1.0.0",
            "candidate_id": self.candidate_id,
            "target_id": self.target_id,
            "source_kind": self.source_kind,
            "coordinates": [list(row) for row in self.coordinates],
            "elements": list(self.elements),
            "atom_mapping": list(self.resolved_atom_mapping),
            "topology_sha256": self.topology_sha256,
            "partial_charges_sha256": self.partial_charges_sha256,
            "reference_sha256": self.reference_sha256,
            "context_fingerprint_sha256": self.context_fingerprint_sha256,
            "coordinate_frame_id": self.coordinate_frame_id,
            "units": self.units,
            "source_receipt_sha256": self.source_receipt_sha256,
            "proposal_index": self.proposal_index,
        }

    @property
    def candidate_identity_sha256(self) -> str:
        return _digest(self.identity_payload())


@dataclass(frozen=True)
class ExternalProposal:
    """A scorer-ready external proposal plus its conversion binding receipt."""

    candidate_id: str
    target_id: str
    source_kind: str
    context_fingerprint_sha256: str
    proposal: DockingProposal = field(repr=False, compare=False)
    canonical_coordinates: tuple[tuple[float, float, float], ...]
    atom_mapping: tuple[int, ...]
    mapping_sha256: str
    coordinate_evidence_sha256: str
    topology_structure_sha256: str
    reference_fingerprint_sha256: str
    source_receipt_sha256: str | None
    candidate_identity_sha256: str
    transform_kind: str = EXTERNAL_POSE_TRANSFORM
    contract: str = ADAPTER_CONTRACT

    def __post_init__(self) -> None:
        if not isinstance(self.proposal, DockingProposal):
            raise TypeError("external proposal must wrap a DockingProposal")
        if self.contract != ADAPTER_CONTRACT:
            raise ExternalPoseAdapterError(
                PROPOSAL_CONTRACT_UNSUPPORTED,
                "external proposal adapter contract is unknown",
            )
        if self.transform_kind != EXTERNAL_POSE_TRANSFORM:
            raise ExternalPoseAdapterError(
                PROPOSAL_CONTRACT_UNSUPPORTED,
                "external proposal transform marker is unknown",
            )
        _require_sha256(
            self.context_fingerprint_sha256,
            name="external proposal context fingerprint",
        )
        _require_sha256(
            self.mapping_sha256, name="external proposal mapping digest"
        )
        _require_sha256(
            self.coordinate_evidence_sha256,
            name="external proposal coordinate evidence digest",
        )
        _require_sha256(
            self.candidate_identity_sha256,
            name="external proposal candidate identity digest",
        )
        expected_engine_id = _stable_candidate_id(
            proposal_index=self.proposal.proposal_index,
            seed=self.proposal.seed,
            problem_fingerprint_sha256=(
                self.proposal.problem_fingerprint_sha256
            ),
            search_space_fingerprint_sha256=(
                self.proposal.search_space_fingerprint_sha256
            ),
        )
        if self.proposal.candidate_id != expected_engine_id:
            raise ExternalPoseAdapterError(
                SCORE_FAILED_PROPOSAL_VALIDATION,
                "wrapped proposal candidate identity is cross-wired",
            )
        if self.proposal.coordinate_fingerprint_sha256 != (
            self.coordinate_evidence_sha256
        ):
            raise ExternalPoseAdapterError(
                SCORE_FAILED_PROPOSAL_VALIDATION,
                "wrapped proposal coordinate digest is cross-wired",
            )

    @property
    def engine_candidate_id(self) -> str:
        """Engine-derived proposal id; the external identity stays ``candidate_id``."""

        return self.proposal.candidate_id

    @property
    def proposal_fingerprint_sha256(self) -> str:
        return self.proposal.fingerprint_sha256

    @property
    def atom_count(self) -> int:
        return int(self.proposal.coordinates.shape[0])

    def assert_binding(self) -> None:
        """Re-check the proposal and the conversion receipt before any scorer call."""

        try:
            self.proposal.assert_integrity()
        except DockingProposalError as exc:
            raise ExternalPoseAdapterError(
                SCORE_FAILED_PROPOSAL_VALIDATION,
                f"external proposal integrity failed: {exc}",
            ) from exc
        if self.proposal.coordinates.shape != (len(self.canonical_coordinates), 3):
            raise ExternalPoseAdapterError(
                SCORE_FAILED_PROPOSAL_VALIDATION,
                "external proposal atom count changed after conversion",
            )
        expected = torch.tensor(
            self.canonical_coordinates, dtype=torch.float64
        )
        if not bool(torch.equal(self.proposal.coordinates, expected)):
            raise ExternalPoseAdapterError(
                SCORE_FAILED_PROPOSAL_VALIDATION,
                "external proposal coordinates changed after conversion",
            )
        if coordinate_fingerprint(expected) != self.coordinate_evidence_sha256:
            raise ExternalPoseAdapterError(
                SCORE_FAILED_PROPOSAL_VALIDATION,
                "external proposal coordinate evidence changed after conversion",
            )


def _digest(payload: object) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _distance(
    first: tuple[float, float, float],
    second: tuple[float, float, float],
) -> float:
    return math.sqrt(
        (first[0] - second[0]) ** 2
        + (first[1] - second[1]) ** 2
        + (first[2] - second[2]) ** 2
    )


def _validate_pose_geometry(
    coordinates: tuple[tuple[float, float, float], ...],
    topology: ExternalLigandTopology,
) -> None:
    """Fail closed on atom-order swaps, overlaps, and non-angstrom scale.

    The pose must be in ligand-topology atom order when this runs.  Bond lengths are
    compared with covalent-radius sums; nonbonded atoms may not overlap.  The check
    is deliberately a plausibility gate, not a force-field or minimisation step.
    """

    if not topology.bonds:
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE,
            "external scoring requires at least one ligand bond to verify angstrom scale",
        )
    for coordinate in coordinates:
        for value in coordinate:
            if abs(value) > _MAX_ABSOLUTE_COORDINATE_ANGSTROM:
                raise ExternalPoseAdapterError(
                    INVALID_CANDIDATE,
                    "coordinate magnitude exceeds the supported angstrom envelope",
                )
    for first, second in topology.bonds:
        radius_first = _COVALENT_RADIUS_ANGSTROM.get(topology.elements[first])
        radius_second = _COVALENT_RADIUS_ANGSTROM.get(topology.elements[second])
        if radius_first is None or radius_second is None:
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE,
                "bonded element lacks a covalent radius; geometry cannot be verified",
            )
        length = _distance(coordinates[first], coordinates[second])
        expected = radius_first + radius_second
        if not (
            _BOND_LENGTH_LOWER_RATIO * expected
            <= length
            <= _BOND_LENGTH_UPPER_RATIO * expected
        ):
            raise ExternalPoseAdapterError(
                INVALID_CANDIDATE,
                "bond length is inconsistent with the declared ligand topology",
            )
    bonded = set(topology.bonds)
    atom_count = len(coordinates)
    for first in range(atom_count):
        for second in range(first + 1, atom_count):
            if (first, second) in bonded:
                continue
            if _distance(coordinates[first], coordinates[second]) < (
                _MIN_NONBONDED_DISTANCE_ANGSTROM
            ):
                raise ExternalPoseAdapterError(
                    INVALID_CANDIDATE,
                    "nonbonded atoms overlap; pose geometry is not physical",
                )


def adapt_external_pose(
    candidate: ExternalPoseInput,
    context: ExternalScoringContext,
) -> ExternalProposal:
    """Convert one external pose into a real ``DockingProposal`` for one target context.

    All identity checks happen before proposal construction.  The returned object is
    a conversion receipt; callers pass ``result.proposal`` to the scorer seam exactly
    once.  This function never calls a scorer.
    """

    if not isinstance(candidate, ExternalPoseInput):
        raise TypeError("candidate must be ExternalPoseInput")
    if not isinstance(context, ExternalScoringContext):
        raise TypeError("context must be ExternalScoringContext")
    if candidate.target_id != context.target_id:
        raise ExternalPoseAdapterError(
            IDENTITY_MISMATCH,
            "candidate target_id is not this scoring context",
            candidate_id=candidate.candidate_id,
        )
    try:
        context.require_context_fingerprint(candidate.context_fingerprint_sha256)
    except ExternalScoringContextMismatch as exc:
        raise ExternalPoseAdapterError(
            POCKET_CONTEXT_MISMATCH, str(exc), candidate_id=candidate.candidate_id
        ) from exc
    topology = context.ligand_topology
    if candidate.topology_sha256 != topology.system_sha256:
        raise ExternalPoseAdapterError(
            IDENTITY_MISMATCH,
            "candidate ligand topology digest does not match the shared context",
            candidate_id=candidate.candidate_id,
        )
    if candidate.partial_charges_sha256 != context.ligand_partial_charges_sha256:
        raise ExternalPoseAdapterError(
            IDENTITY_MISMATCH,
            "candidate partial charges do not match the shared context",
            candidate_id=candidate.candidate_id,
        )
    if candidate.reference_sha256 != context.reference.fingerprint_sha256:
        raise ExternalPoseAdapterError(
            IDENTITY_MISMATCH,
            "candidate reference binding does not match the shared context",
            candidate_id=candidate.candidate_id,
        )
    if candidate.coordinate_frame_id != context.reference.coordinate_frame_id:
        raise ExternalPoseAdapterError(
            IDENTITY_MISMATCH,
            "candidate coordinate frame does not match the shared context",
            candidate_id=candidate.candidate_id,
        )
    if candidate.atom_count != topology.atom_count:
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE,
            "candidate atom count does not match the ligand topology",
            candidate_id=candidate.candidate_id,
        )
    mapping = candidate.resolved_atom_mapping
    for candidate_index, topology_index in enumerate(mapping):
        if candidate.elements[candidate_index] != topology.elements[topology_index]:
            raise ExternalPoseAdapterError(
                IDENTITY_MISMATCH,
                "candidate element order is incompatible with the ligand topology",
                candidate_id=candidate.candidate_id,
            )

    canonical_rows: list[tuple[float, float, float] | None] = [
        None
    ] * topology.atom_count
    for candidate_index, topology_index in enumerate(mapping):
        canonical_rows[topology_index] = candidate.coordinates[candidate_index]
    if any(row is None for row in canonical_rows):
        raise ExternalPoseAdapterError(
            INVALID_CANDIDATE,
            "atom mapping does not cover the ligand topology",
            candidate_id=candidate.candidate_id,
        )
    canonical = tuple(row for row in canonical_rows if row is not None)
    _validate_pose_geometry(canonical, topology)

    coordinates = torch.tensor(canonical, dtype=torch.float64)
    coordinate_digest = coordinate_fingerprint(coordinates)
    atom_count = topology.atom_count
    torsion_angles = torch.zeros(atom_count, dtype=torch.float64)
    rotation = torch.eye(3, dtype=torch.float64)
    translation = torch.zeros(3, dtype=torch.float64)
    # `_proposal_fingerprint` is the exact value DockingProposal recomputes in
    # __post_init__, so the carrier is self-consistent without a placeholder
    # round-trip.  It is package-private but this adapter is in the same package;
    # any schema change fails closed through DockingProposalError below.
    proposal_fingerprint = _proposal_fingerprint(
        proposal_index=candidate.proposal_index,
        seed=0,
        torsion_angles=torsion_angles,
        rotation=rotation,
        translation=translation,
        problem_fingerprint_sha256=context.problem_fingerprint_sha256,
        search_space_fingerprint_sha256=(
            context.search_space_fingerprint_sha256
        ),
        coordinate_fingerprint_sha256=coordinate_digest,
    )
    # The hardened production proposal API derives candidate_id from the immutable
    # proposal identity (proposal_index/seed/problem/search) and overwrites any other
    # value.  The external candidate identity is therefore kept on the wrapper and
    # never passed to DockingProposal.
    engine_candidate_id = _stable_candidate_id(
        proposal_index=candidate.proposal_index,
        seed=0,
        problem_fingerprint_sha256=context.problem_fingerprint_sha256,
        search_space_fingerprint_sha256=(
            context.search_space_fingerprint_sha256
        ),
    )
    try:
        proposal = DockingProposal(
            candidate_id=engine_candidate_id,
            coordinates=coordinates,
            torsion_angles=torsion_angles,
            rotation=rotation,
            translation=translation,
            proposal_index=candidate.proposal_index,
            seed=0,
            fingerprint_sha256=proposal_fingerprint,
            problem_fingerprint_sha256=context.problem_fingerprint_sha256,
            search_space_fingerprint_sha256=(
                context.search_space_fingerprint_sha256
            ),
            coordinate_fingerprint_sha256=coordinate_digest,
        )
    except DockingProposalError as exc:
        raise ExternalPoseAdapterError(
            PROPOSAL_CONTRACT_UNSUPPORTED,
            f"external pose cannot be represented as a DockingProposal: {exc}",
            candidate_id=candidate.candidate_id,
        ) from exc
    except (TypeError, ValueError) as exc:
        raise ExternalPoseAdapterError(
            PROPOSAL_CONTRACT_UNSUPPORTED,
            f"external pose cannot be represented as a DockingProposal: {exc}",
            candidate_id=candidate.candidate_id,
        ) from exc

    binding = ExternalProposal(
        candidate_id=candidate.candidate_id,
        target_id=candidate.target_id,
        source_kind=candidate.source_kind,
        context_fingerprint_sha256=context.fingerprint_sha256,
        proposal=proposal,
        canonical_coordinates=canonical,
        atom_mapping=mapping,
        mapping_sha256=candidate.mapping_sha256,
        coordinate_evidence_sha256=coordinate_digest,
        topology_structure_sha256=topology.structure_sha256,
        reference_fingerprint_sha256=context.reference.fingerprint_sha256,
        source_receipt_sha256=candidate.source_receipt_sha256,
        candidate_identity_sha256=candidate.candidate_identity_sha256,
    )
    binding.assert_binding()
    if proposal.problem_fingerprint_sha256 != context.problem_fingerprint_sha256:
        raise ExternalPoseAdapterError(
            SCORE_FAILED_PROPOSAL_VALIDATION,
            "external proposal problem fingerprint is cross-wired",
            candidate_id=candidate.candidate_id,
        )
    if proposal.search_space_fingerprint_sha256 != (
        context.search_space_fingerprint_sha256
    ):
        raise ExternalPoseAdapterError(
            SCORE_FAILED_PROPOSAL_VALIDATION,
            "external proposal search-space fingerprint is cross-wired",
            candidate_id=candidate.candidate_id,
        )
    return binding
