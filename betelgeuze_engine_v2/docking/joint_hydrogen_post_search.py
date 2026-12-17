"""R6-6 opt-in joint-hydrogen post-search connection (default disabled).

The production docking pipeline seals its result and receipt; R6-6 forbids changing
either, and forbids overwriting ranking or scores.  This module adds a *separate* opt-in
entry point that runs only after a sealed search result exists and keeps every successor
outside it.

Binding contract (R6-6 REV2):

* ``config.policy == "disabled"`` (the default) returns ``None`` and touches nothing.
* Enabled runs require a sealed ``DockingPipelineResultV1`` plus caller-carried search
  coordinates (:class:`SearchCoordinateEvidenceV1`).  Every carrier is verified against
  the result's candidate evidence — candidate id, proposal index, search row hash,
  source/result proposal fingerprints, binary64 score and the refinement receipt's
  post-refinement coordinate digest.  Missing proof refuses with
  ``SearchCoordinateUnavailable``; contradictory proof refuses with
  ``SearchCoordinateBindingError``.  Nothing is guessed.
* The verified receipt is recorded on every successor (``source_receipt_sha256``);
  coordinates from one run can never be attached to another run's receipt.
* No scorer or solver is called; successors are ``NOT_SCORED``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import torch

from .joint_relaxation_stage import StagePose
from .pipeline_joint_hydrogen import (
    JointHydrogenAdapterConfig,
    JointHydrogenAdapterError,
    JointHydrogenAdapterOutcome,
    SourcePoseScore,
    apply_joint_hydrogen_policy,
    coordinates_sha256,
)
from .search_coordinate_evidence import (
    SearchCoordinateEvidenceV1,
    verify_prepared_identity,
    verify_search_coordinates,
    verify_search_coordinates_unsealed,
)

__all__ = [
    "JOINT_HYDROGEN_POST_SEARCH_CONTRACT",
    "JointHydrogenPostSearchError",
    "JointHydrogenPostSearchRequest",
    "JointHydrogenPostSearchUnavailable",
    "apply_joint_hydrogen_post_search",
    "apply_joint_hydrogen_post_search_unsealed",
]

JOINT_HYDROGEN_POST_SEARCH_CONTRACT = "joint-hydrogen-post-search/2.0.0"


class JointHydrogenPostSearchError(ValueError):
    """Invalid post-search joint-hydrogen request."""


class JointHydrogenPostSearchUnavailable(JointHydrogenPostSearchError):
    """The sealed result cannot be bound to coordinates without fabricating them."""


@dataclass(frozen=True, slots=True)
class JointHydrogenPostSearchRequest:
    """Opt-in joint stage bound to one sealed search result."""

    search_result: object = field(repr=False, compare=False)
    candidates: Sequence[SearchCoordinateEvidenceV1] = field(
        repr=False, compare=False
    )
    ligand_atomic_numbers: Sequence[int]
    ligand_bonds: Sequence[Sequence[int]]
    receptor_coordinates: Any = field(repr=False, compare=False)
    receptor_atomic_numbers: Sequence[int]
    receptor_contact_atom_indices: Sequence[int]
    receptor_bonds: Sequence[Sequence[int]]
    receptor_system_indices: Sequence[int] | None = None
    config: JointHydrogenAdapterConfig = field(default_factory=JointHydrogenAdapterConfig)

    def __post_init__(self) -> None:
        if self.config.policy == "disabled":
            return
        if not self.candidates:
            raise JointHydrogenPostSearchUnavailable(
                "enabled post-search joint hydrogen needs carried search coordinates"
            )
        ligand_numbers = tuple(int(number) for number in self.ligand_atomic_numbers)
        if not ligand_numbers:
            raise JointHydrogenPostSearchError(
                "enabled post-search joint hydrogen needs ligand atomic numbers"
            )
        expected_atoms = int(self.candidates[0].coordinates.shape[0])
        if expected_atoms != len(ligand_numbers):
            raise JointHydrogenPostSearchError(
                "carried coordinates disagree with the ligand topology"
            )
        for carrier in self.candidates[1:]:
            if int(carrier.coordinates.shape[0]) != expected_atoms:
                raise JointHydrogenPostSearchError(
                    "carried candidates disagree on the ligand atom count"
                )
        if self.receptor_coordinates is None:
            raise JointHydrogenPostSearchUnavailable(
                "enabled post-search joint hydrogen needs receptor coordinates"
            )
        torch.as_tensor(self.receptor_coordinates, dtype=torch.float64)

    @property
    def contract(self) -> str:
        return JOINT_HYDROGEN_POST_SEARCH_CONTRACT


def apply_joint_hydrogen_post_search(
    request: JointHydrogenPostSearchRequest,
) -> JointHydrogenAdapterOutcome | None:
    """Run the opt-in joint policy after a sealed search result.

    Returns ``None`` when disabled (the production default).  The returned outcome holds
    the only successor coordinates and is ``NOT_SCORED``; the sealed result is never
    mutated and its ranking/scores are never rewritten.

    This production entry point requires an actual :class:`DockingPipelineResultV1`
    whose construction proof accepts: a stand-in object with the same attributes is not
    accepted here (see :func:`apply_joint_hydrogen_post_search_unsealed` for the
    test-internal path).  Every carrier and the receptor/ligand identity must bind to
    that exact sealed run, or the whole request is refused.
    """

    return _apply_post_search(request, require_sealed=True)


def apply_joint_hydrogen_post_search_unsealed(
    request: JointHydrogenPostSearchRequest,
) -> JointHydrogenAdapterOutcome | None:
    """Test-internal variant: same binding checks without the sealed-type requirement.

    Synthetic fixtures use this so the binding logic can be exercised without building a
    real pipeline run.  When the stand-in result exposes a ``request`` with prepared
    systems, the receptor/ligand identity is checked exactly as in production.
    """

    return _apply_post_search(request, require_sealed=False)


def _apply_post_search(
    request: JointHydrogenPostSearchRequest,
    *,
    require_sealed: bool,
) -> JointHydrogenAdapterOutcome | None:
    if request.config.policy == "disabled":
        return None
    verify = (
        verify_search_coordinates if require_sealed else verify_search_coordinates_unsealed
    )
    verified = verify(request.search_result, request.candidates)
    if require_sealed or getattr(request.search_result, "request", None) is not None:
        verify_prepared_identity(
            request.search_result,
            receptor_coordinates=request.receptor_coordinates,
            receptor_atomic_numbers=request.receptor_atomic_numbers,
            receptor_bonds=request.receptor_bonds,
            ligand_atomic_numbers=request.ligand_atomic_numbers,
            ligand_bonds=request.ligand_bonds,
        )
    ligand_numbers = tuple(int(number) for number in request.ligand_atomic_numbers)
    ligand_bonds = tuple(
        (int(bond[0]), int(bond[1])) for bond in request.ligand_bonds
    )
    poses = tuple(
        StagePose(
            pose_id=item.candidate_id,
            coordinates=item.coordinates,
            atomic_numbers=ligand_numbers,
            bonds=ligand_bonds,
        )
        for item in verified
    )
    scores = tuple(
        SourcePoseScore(
            pose_id=item.candidate_id,
            coordinates_sha256=coordinates_sha256(item.coordinates),
            score=item.score,
        )
        for item in verified
    )
    outcome = apply_joint_hydrogen_policy(
        poses,
        scores,
        receptor_coordinates=torch.as_tensor(
            request.receptor_coordinates, dtype=torch.float64
        ),
        receptor_atomic_numbers=request.receptor_atomic_numbers,
        receptor_contact_atom_indices=request.receptor_contact_atom_indices,
        receptor_bonds=request.receptor_bonds,
        receptor_system_indices=request.receptor_system_indices,
        config=request.config,
        source_receipt_sha256=verified[0].result_receipt_sha256,
    )
    if outcome.policy != request.config.policy:
        raise JointHydrogenAdapterError("post-search joint policy changed mid-run")
    for successor in outcome.successors:
        if successor.source_receipt_sha256 != verified[0].result_receipt_sha256:
            raise JointHydrogenAdapterError(
                "successor does not carry the verified search receipt"
            )
    return outcome
