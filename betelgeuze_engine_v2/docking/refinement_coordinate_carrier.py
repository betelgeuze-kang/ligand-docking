"""Opt-in carrier for the coordinates the sealed pipeline refuses to store.

A sealed :class:`~betelgeuze_engine_v2.docking.pipeline.DockingPipelineResultV1`
keeps only digests of each candidate's refined coordinates.  Downstream opt-in
consumers (for example the joint hydrogen post-search) need the actual coordinates,
but the sealed receipt must stay byte-identical.  This carrier is the explicit,
read-only bridge: the pipeline records each successful candidate's post-refinement
coordinates into a caller-supplied carrier while building the sealed result.

Properties:

* The production default (``DockingPipeline.run``) never touches a carrier; only
  ``run_with_coordinate_carrier`` records anything.
* Every snapshot binds candidate id, proposal fingerprints, the search row digest,
  the refinement receipt digest and the exact coordinates; a mismatch is refused.
* The carrier is bound to the sealed result receipt after sealing, and refuses any
  further mutation from that point.
* ``snapshot``/``snapshots`` hand out independent copies and re-verify the stored
  coordinate fingerprint, so a consumer cannot mutate the carrier's sealed copy.

Nothing here runs a scorer, mutation or docking: it only copies coordinates that the
same pipeline run already computed.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Sequence

import torch

from .identity import coordinate_fingerprint

_SHA256_HEX_LENGTH = 64


class RefinementCoordinateCarrierError(ValueError):
    """The opt-in refinement coordinate carrier cannot keep its binding contract."""


def _require_hex(value: object, *, name: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != _SHA256_HEX_LENGTH
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise RefinementCoordinateCarrierError(f"{name} must be lowercase sha256 hex")
    return value


def _frozen_coordinates(value: object) -> torch.Tensor:
    tensor = torch.as_tensor(value, dtype=torch.float64).detach().clone()
    if tensor.ndim != 2 or tensor.shape[1] != 3:
        raise RefinementCoordinateCarrierError(
            "carrier coordinates must have shape [N,3]"
        )
    if not bool(torch.isfinite(tensor).all().item()):
        raise RefinementCoordinateCarrierError("carrier coordinates must be finite")
    tensor.requires_grad_(False)
    return tensor


def _snapshot_copy(snapshot: "RefinementCoordinateSnapshot") -> "RefinementCoordinateSnapshot":
    """Return an independent copy and re-verify the recorded coordinate fingerprint."""

    coordinates = snapshot.coordinates.clone()
    if coordinate_fingerprint(coordinates) != snapshot.refinement_post_coordinates_sha256:
        raise RefinementCoordinateCarrierError(
            "carrier coordinates were mutated after recording"
        )
    return replace(snapshot, coordinates=coordinates)


@dataclass(frozen=True)
class RefinementCoordinateSnapshot:
    """One sealed-run candidate's post-refinement coordinates and identity."""

    candidate_id: str
    proposal_index: int
    source_proposal_fingerprint_sha256: str
    result_proposal_fingerprint_sha256: str
    search_row_sha256: str
    refinement_post_coordinates_sha256: str
    coordinates: torch.Tensor = field(repr=False, compare=False)
    ligand_atomic_numbers: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if (
            not isinstance(self.candidate_id, str)
            or not self.candidate_id
            or self.candidate_id != self.candidate_id.strip()
        ):
            raise RefinementCoordinateCarrierError("carrier candidate_id is invalid")
        if type(self.proposal_index) is not int or self.proposal_index < 0:
            raise RefinementCoordinateCarrierError("carrier proposal_index is invalid")
        _require_hex(
            self.source_proposal_fingerprint_sha256,
            name="carrier source_proposal_fingerprint_sha256",
        )
        _require_hex(
            self.result_proposal_fingerprint_sha256,
            name="carrier result_proposal_fingerprint_sha256",
        )
        _require_hex(self.search_row_sha256, name="carrier search_row_sha256")
        _require_hex(
            self.refinement_post_coordinates_sha256,
            name="carrier refinement_post_coordinates_sha256",
        )
        numbers = tuple(int(number) for number in self.ligand_atomic_numbers)
        if not numbers or any(number < 1 for number in numbers):
            raise RefinementCoordinateCarrierError(
                "carrier ligand_atomic_numbers must be positive integers"
            )
        frozen = _frozen_coordinates(self.coordinates)
        if int(frozen.shape[0]) != len(numbers):
            raise RefinementCoordinateCarrierError(
                "carrier coordinates do not match the ligand atom count"
            )
        if coordinate_fingerprint(frozen) != self.refinement_post_coordinates_sha256:
            raise RefinementCoordinateCarrierError(
                "carrier coordinates do not match the refinement receipt digest"
            )
        object.__setattr__(self, "coordinates", frozen)
        object.__setattr__(self, "ligand_atomic_numbers", numbers)


class RefinementCoordinateCarrier:
    """Mutable during one run, sealed to the result receipt afterwards."""

    def __init__(self, *, ligand_atomic_numbers: Sequence[int]) -> None:
        numbers = tuple(int(number) for number in ligand_atomic_numbers)
        if not numbers or any(number < 1 for number in numbers):
            raise RefinementCoordinateCarrierError(
                "ligand_atomic_numbers must be positive integers"
            )
        self._ligand_atomic_numbers = numbers
        self._snapshots: dict[str, RefinementCoordinateSnapshot] = {}
        self._receipt_sha256: str | None = None

    @property
    def ligand_atomic_numbers(self) -> tuple[int, ...]:
        return self._ligand_atomic_numbers

    @property
    def result_receipt_sha256(self) -> str | None:
        return self._receipt_sha256

    def record(
        self,
        *,
        candidate_id: str,
        proposal_index: int,
        source_proposal_fingerprint_sha256: str,
        result_proposal_fingerprint_sha256: str,
        search_row_sha256: str,
        refinement_post_coordinates_sha256: str,
        coordinates: object,
    ) -> None:
        if self._receipt_sha256 is not None:
            raise RefinementCoordinateCarrierError(
                "carrier is already bound to a sealed result"
            )
        if candidate_id in self._snapshots:
            raise RefinementCoordinateCarrierError(
                f"candidate {candidate_id!r} was recorded twice"
            )
        self._snapshots[candidate_id] = RefinementCoordinateSnapshot(
            candidate_id=candidate_id,
            proposal_index=proposal_index,
            source_proposal_fingerprint_sha256=source_proposal_fingerprint_sha256,
            result_proposal_fingerprint_sha256=result_proposal_fingerprint_sha256,
            search_row_sha256=search_row_sha256,
            refinement_post_coordinates_sha256=refinement_post_coordinates_sha256,
            coordinates=coordinates,
            ligand_atomic_numbers=self._ligand_atomic_numbers,
        )

    def bind_result(self, receipt_sha256: object) -> None:
        if self._receipt_sha256 is not None:
            raise RefinementCoordinateCarrierError("carrier was already bound")
        self._receipt_sha256 = _require_hex(receipt_sha256, name="carrier result receipt")

    def assert_unused(self) -> None:
        """Refuse a carrier that already belongs to another pipeline run."""

        if self._snapshots or self._receipt_sha256 is not None:
            raise RefinementCoordinateCarrierError(
                "carrier was already used by another pipeline run"
            )

    def snapshot(self, candidate_id: str) -> RefinementCoordinateSnapshot:
        try:
            stored = self._snapshots[candidate_id]
        except KeyError:
            raise RefinementCoordinateCarrierError(
                f"carrier holds no coordinates for candidate {candidate_id!r}"
            ) from None
        return _snapshot_copy(stored)

    def snapshots(self) -> tuple[RefinementCoordinateSnapshot, ...]:
        return tuple(
            _snapshot_copy(self._snapshots[key])
            for key in sorted(self._snapshots, key=lambda item: self._snapshots[item].proposal_index)
        )

    def __len__(self) -> int:
        return len(self._snapshots)


__all__ = [
    "RefinementCoordinateCarrier",
    "RefinementCoordinateCarrierError",
    "RefinementCoordinateSnapshot",
]
