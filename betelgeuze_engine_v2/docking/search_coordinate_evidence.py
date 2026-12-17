"""Bind caller-supplied search coordinates to one sealed docking result (R6-6 REV2).

The sealed ``DockingPipelineResultV1`` exposes candidate *evidence* (ids, proposal
fingerprints, the search row hash, the scored binary64 value and the refinement receipt)
but never the coordinates themselves.  The R6-6 post-search connection therefore needs a
carrier object that travels alongside the result and proves which search produced the
coordinates it carries.

``SearchCoordinateEvidenceV1`` is that carrier.  Verification is split in two kinds of
failure, because the audit asked for distinct outcomes:

* ``SearchCoordinateUnavailable`` — the material needed to prove binding is absent or
  comes from a different run (unknown candidate, foreign receipt, no refinement digest).
  Nothing is guessed.
* ``SearchCoordinateBindingError`` — the carrier contradicts the sealed evidence
  (candidate id / proposal index / search row / fingerprints / score / coordinate digest)
  or is malformed (bad digest length, uppercase hex, unknown prefix).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import torch

from ..molecular.models import atomic_number_for_element
from .coordinate_digest import normalize_sha256
from .identity import coordinate_fingerprint
from .pipeline import DockingPipelineError, DockingPipelineResultV1

__all__ = [
    "SEARCH_COORDINATE_BINDING_CONTRACT",
    "SearchCoordinateBindingError",
    "SearchCoordinateEvidenceV1",
    "SearchCoordinateUnavailable",
    "VerifiedSearchCoordinateV1",
    "verify_search_coordinates",
]

#: Contract name for the search-coordinate carriage introduced with R6-6 REV2.
SEARCH_COORDINATE_BINDING_CONTRACT = "search-coordinate-binding/1.0.0"


class SearchCoordinateError(ValueError):
    """Base class for search-coordinate binding failures."""


class SearchCoordinateBindingError(SearchCoordinateError):
    """The carrier contradicts the sealed search evidence."""


class SearchCoordinateUnavailable(SearchCoordinateError):
    """The sealed result cannot prove which search produced the coordinates."""


def _coordinates_tensor(
    coordinates: Sequence[Sequence[float]],
    *,
    name: str,
) -> torch.Tensor:
    tensor = torch.as_tensor(coordinates, dtype=torch.float64)
    if tensor.ndim != 2 or tensor.shape[1] != 3 or tensor.shape[0] < 1:
        raise SearchCoordinateBindingError(
            f"{name} must be a non-empty sequence of (x, y, z) triples"
        )
    if not bool(torch.isfinite(tensor).all().item()):
        raise SearchCoordinateBindingError(f"{name} must be finite")
    return tensor.contiguous()


@dataclass(frozen=True, slots=True)
class SearchCoordinateEvidenceV1:
    """Caller-owned coordinates bound to one candidate of one sealed search result."""

    result_receipt_sha256: str
    candidate_id: str
    proposal_index: int
    search_row_sha256: str
    source_proposal_fingerprint_sha256: str
    result_proposal_fingerprint_sha256: str
    coordinates: Sequence[Sequence[float]]
    score: float

    def __post_init__(self) -> None:
        if not isinstance(self.candidate_id, str) or not self.candidate_id.strip():
            raise SearchCoordinateBindingError("candidate_id must be a non-empty string")
        if isinstance(self.proposal_index, bool) or not isinstance(
            self.proposal_index, int
        ):
            raise SearchCoordinateBindingError("proposal_index must be an int")
        if self.proposal_index < 0:
            raise SearchCoordinateBindingError("proposal_index must be non-negative")
        if isinstance(self.score, bool) or not isinstance(self.score, (int, float)):
            raise SearchCoordinateBindingError("score must be a real number")
        if not torch.isfinite(torch.tensor(float(self.score), dtype=torch.float64)):
            raise SearchCoordinateBindingError("score must be finite")
        for name in (
            "result_receipt_sha256",
            "search_row_sha256",
            "source_proposal_fingerprint_sha256",
            "result_proposal_fingerprint_sha256",
        ):
            try:
                object.__setattr__(
                    self,
                    name,
                    normalize_sha256(getattr(self, name), name=name),
                )
            except ValueError as exc:
                raise SearchCoordinateBindingError(str(exc)) from exc
        object.__setattr__(
            self,
            "coordinates",
            _coordinates_tensor(self.coordinates, name="search coordinates"),
        )
        object.__setattr__(self, "score", float(self.score))


@dataclass(frozen=True, slots=True)
class VerifiedSearchCoordinateV1:
    """One search candidate whose coordinates were bound to the sealed evidence."""

    candidate_id: str
    proposal_index: int
    result_receipt_sha256: str
    search_row_sha256: str
    source_proposal_fingerprint_sha256: str
    result_proposal_fingerprint_sha256: str
    refinement_receipt_sha256: str
    coordinates: torch.Tensor
    score: float

    def to_dict(self) -> dict[str, object]:
        return {
            "candidate_id": self.candidate_id,
            "proposal_index": int(self.proposal_index),
            "result_receipt_sha256": self.result_receipt_sha256,
            "search_row_sha256": self.search_row_sha256,
            "source_proposal_fingerprint_sha256": (
                self.source_proposal_fingerprint_sha256
            ),
            "result_proposal_fingerprint_sha256": (
                self.result_proposal_fingerprint_sha256
            ),
            "refinement_receipt_sha256": self.refinement_receipt_sha256,
        }


def _result_receipt_sha256(result: object) -> str:
    raw = getattr(result, "receipt_sha256", None)
    if raw is None:
        raise SearchCoordinateUnavailable(
            "sealed search result must expose its receipt_sha256"
        )
    try:
        return normalize_sha256(raw, name="sealed result receipt_sha256")
    except ValueError as exc:
        raise SearchCoordinateBindingError(str(exc)) from exc


def _candidate_map(result: object) -> Mapping[str, Any]:
    candidates = getattr(result, "candidates", None)
    if not candidates:
        raise SearchCoordinateUnavailable(
            "sealed result exposes no candidate evidence to bind coordinates to"
        )
    mapping: dict[str, Any] = {}
    for candidate in candidates:
        candidate_id = getattr(candidate, "candidate_id", None)
        if not isinstance(candidate_id, str) or not candidate_id:
            raise SearchCoordinateUnavailable(
                "sealed result carries a candidate without a candidate_id"
            )
        if candidate_id in mapping:
            raise SearchCoordinateBindingError(
                f"sealed result carries duplicate candidate id {candidate_id!r}"
            )
        mapping[candidate_id] = candidate
    return mapping


def _evidence_hex(value: object, *, name: str) -> str:
    if not isinstance(value, str):
        raise SearchCoordinateUnavailable(f"candidate evidence lacks {name}")
    try:
        return normalize_sha256(value, name=name)
    except ValueError as exc:
        raise SearchCoordinateBindingError(str(exc)) from exc


def _verify_one(
    carrier: SearchCoordinateEvidenceV1,
    evidence: Any,
    sealed_receipt: str,
) -> VerifiedSearchCoordinateV1:
    if carrier.result_receipt_sha256 != sealed_receipt:
        raise SearchCoordinateUnavailable(
            "search coordinates were carried from a different sealed result run"
        )
    if getattr(evidence, "status", None) != "success":
        raise SearchCoordinateUnavailable(
            f"candidate {carrier.candidate_id!r} is not a successful search row"
        )
    if getattr(evidence, "selection_eligible", None) is not True:
        raise SearchCoordinateUnavailable(
            f"candidate {carrier.candidate_id!r} is not selection eligible"
        )
    if int(getattr(evidence, "proposal_index", -1)) != carrier.proposal_index:
        raise SearchCoordinateBindingError(
            f"candidate {carrier.candidate_id!r} proposal index does not match the search"
        )
    if (
        _evidence_hex(evidence.search_row_sha256, name="search_row_sha256")
        != carrier.search_row_sha256
    ):
        raise SearchCoordinateBindingError(
            f"candidate {carrier.candidate_id!r} search row does not match the carrier"
        )
    if (
        _evidence_hex(
            evidence.source_proposal_fingerprint_sha256,
            name="source_proposal_fingerprint_sha256",
        )
        != carrier.source_proposal_fingerprint_sha256
    ):
        raise SearchCoordinateBindingError(
            f"candidate {carrier.candidate_id!r} source proposal does not match"
        )
    if (
        _evidence_hex(
            evidence.result_proposal_fingerprint_sha256,
            name="result_proposal_fingerprint_sha256",
        )
        != carrier.result_proposal_fingerprint_sha256
    ):
        raise SearchCoordinateBindingError(
            f"candidate {carrier.candidate_id!r} result proposal does not match"
        )
    evidence_score_hex = getattr(evidence, "score_binary64_hex", None)
    if not isinstance(evidence_score_hex, str):
        raise SearchCoordinateUnavailable(
            f"candidate {carrier.candidate_id!r} carries no scored value"
        )
    if float.fromhex(evidence_score_hex).hex() != carrier.score.hex():
        raise SearchCoordinateBindingError(
            f"candidate {carrier.candidate_id!r} score does not match the sealed search"
        )
    refinement = getattr(evidence, "refinement_receipt", None)
    if not isinstance(refinement, Mapping):
        raise SearchCoordinateUnavailable(
            f"candidate {carrier.candidate_id!r} carries no refinement receipt"
        )
    post_digest = refinement.get("post_coordinates_sha256")
    if not isinstance(post_digest, str):
        raise SearchCoordinateUnavailable(
            f"candidate {carrier.candidate_id!r} refinement receipt lacks its post digest"
        )
    observed = coordinate_fingerprint(carrier.coordinates)
    if observed != post_digest:
        raise SearchCoordinateBindingError(
            f"carried coordinates do not belong to candidate {carrier.candidate_id!r}"
        )
    return VerifiedSearchCoordinateV1(
        candidate_id=carrier.candidate_id,
        proposal_index=carrier.proposal_index,
        result_receipt_sha256=sealed_receipt,
        search_row_sha256=carrier.search_row_sha256,
        source_proposal_fingerprint_sha256=(
            carrier.source_proposal_fingerprint_sha256
        ),
        result_proposal_fingerprint_sha256=(
            carrier.result_proposal_fingerprint_sha256
        ),
        refinement_receipt_sha256=_evidence_hex(
            refinement.get("receipt_sha256", ""),
            name="refinement receipt digest",
        ),
        coordinates=carrier.coordinates.clone(),
        score=carrier.score,
    )


def sealed_result_receipt(result: object) -> str:
    """Return the receipt of an actual sealed pipeline result.

    Production entries accept only :class:`DockingPipelineResultV1`; an attribute-compatible
    stand-in object is not a sealed run.  Reading the receipt re-checks the result's
    process-local construction proof, so a tampered object fails instead of passing on
    shape alone.
    """

    if not isinstance(result, DockingPipelineResultV1):
        raise SearchCoordinateUnavailable(
            "verification needs an actual sealed DockingPipelineResultV1; "
            "attribute-compatible stand-ins are only for the test-internal path"
        )
    try:
        return _result_receipt_sha256(result)
    except DockingPipelineError as exc:
        raise SearchCoordinateBindingError(
            "sealed result failed its construction proof"
        ) from exc


def _verify_carriers(
    result: object,
    carriers: Sequence[SearchCoordinateEvidenceV1],
    sealed_receipt: str,
) -> tuple[VerifiedSearchCoordinateV1, ...]:
    if not carriers:
        raise SearchCoordinateUnavailable(
            "post-search joint hydrogen needs at least one carried search coordinate"
        )
    candidates = _candidate_map(result)
    seen: set[str] = set()
    verified: list[VerifiedSearchCoordinateV1] = []
    for carrier in carriers:
        if not isinstance(carrier, SearchCoordinateEvidenceV1):
            raise SearchCoordinateBindingError(
                "carried search coordinates must be SearchCoordinateEvidenceV1"
            )
        if carrier.candidate_id in seen:
            raise SearchCoordinateBindingError(
                f"duplicate carried candidate {carrier.candidate_id!r}"
            )
        seen.add(carrier.candidate_id)
        evidence = candidates.get(carrier.candidate_id)
        if evidence is None:
            raise SearchCoordinateUnavailable(
                f"sealed result has no candidate {carrier.candidate_id!r}"
            )
        verified.append(_verify_one(carrier, evidence, sealed_receipt))
    return tuple(verified)


def verify_search_coordinates(
    result: object,
    carriers: Sequence[SearchCoordinateEvidenceV1],
) -> tuple[VerifiedSearchCoordinateV1, ...]:
    """Verify every carrier against the sealed result, or refuse the whole set.

    Production entry point: ``result`` must be a real sealed
    :class:`DockingPipelineResultV1`.  Synthetic fixtures use
    :func:`verify_search_coordinates_unsealed` instead.
    """

    return _verify_carriers(result, carriers, sealed_result_receipt(result))


def verify_search_coordinates_unsealed(
    result: object,
    carriers: Sequence[SearchCoordinateEvidenceV1],
) -> tuple[VerifiedSearchCoordinateV1, ...]:
    """Test-internal variant for synthetic results; never call from production code."""

    return _verify_carriers(result, carriers, _result_receipt_sha256(result))


def _element_numbers(system: object) -> tuple[int, ...]:
    atoms = getattr(system, "atoms", None)
    if not atoms:
        raise SearchCoordinateUnavailable(
            "sealed result request carries no receptor/ligand systems"
        )
    return tuple(
        atomic_number_for_element(getattr(atom, "element", "")) for atom in atoms
    )


def _bond_pairs(system: object) -> tuple[tuple[int, int], ...]:
    bonds = getattr(system, "bonds", None) or ()
    return tuple(
        sorted(
            (min(int(bond.atom_i), int(bond.atom_j)), max(int(bond.atom_i), int(bond.atom_j)))
            for bond in bonds
        )
    )


def verify_prepared_identity(
    result: object,
    *,
    receptor_coordinates: Any = None,
    receptor_atomic_numbers: Sequence[int],
    receptor_bonds: Sequence[Sequence[int]],
    ligand_atomic_numbers: Sequence[int],
    ligand_bonds: Sequence[Sequence[int]],
) -> None:
    """Bind receptor coordinates and ligand topology to the sealed run's own request.

    The caller's receptor coordinates and ligand topology are not taken on trust: they
    are compared with ``result.request`` (the prepared systems the sealed run actually
    consumed).  A different receptor or a same-size topology is refused.
    """

    request = getattr(result, "request", None)
    receptor_system = getattr(request, "receptor_system", None)
    ligand_system = getattr(request, "ligand_system", None)
    if receptor_system is None or ligand_system is None:
        raise SearchCoordinateUnavailable(
            "sealed result exposes no prepared receptor/ligand systems to bind"
        )
    if receptor_coordinates is not None:
        supplied = torch.as_tensor(receptor_coordinates, dtype=torch.float64)
        seeded = torch.as_tensor(receptor_system.coordinates, dtype=torch.float64)
        if seeded.ndim == 3:
            seeded = seeded[0]
        if tuple(supplied.shape) != tuple(seeded.shape) or not torch.equal(
            supplied, seeded
        ):
            raise SearchCoordinateBindingError(
                "receptor coordinates do not match the sealed run's prepared receptor"
            )
    if tuple(int(number) for number in receptor_atomic_numbers) != _element_numbers(
        receptor_system
    ):
        raise SearchCoordinateBindingError(
            "receptor topology does not match the sealed run's prepared receptor"
        )
    if tuple(
        (min(int(bond[0]), int(bond[1])), max(int(bond[0]), int(bond[1])))
        for bond in receptor_bonds
    ) != _bond_pairs(receptor_system):
        raise SearchCoordinateBindingError(
            "receptor bonds do not match the sealed run's prepared receptor"
        )
    if tuple(int(number) for number in ligand_atomic_numbers) != _element_numbers(
        ligand_system
    ):
        raise SearchCoordinateBindingError(
            "ligand topology does not match the sealed run's prepared ligand"
        )
    if tuple(
        (min(int(bond[0]), int(bond[1])), max(int(bond[0]), int(bond[1])))
        for bond in ligand_bonds
    ) != _bond_pairs(ligand_system):
        raise SearchCoordinateBindingError(
            "ligand bonds do not match the sealed run's prepared ligand"
        )
