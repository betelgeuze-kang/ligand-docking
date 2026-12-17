"""Stage wrapper that runs joint hydrogen relaxation over a set of poses.

The relaxation module works on one pose.  A pipeline stage needs slightly more: it needs
every pose in a set to be prepared the same way, it needs to survive a single bad pose
without losing the rest, and it needs one receipt that says exactly what happened to each
pose.  That is this module.

Two properties matter more than anything else here:

* a pose that was rolled back by the receptor-contact guard is reported as rejected and
  its *original* coordinates are handed back -- the stage never returns a pose whose
  geometry is worse than the one it was given;
* the aggregate is a receipt, not a ranking.  ``total_energy_kj_mol`` sums energies that
  were computed on different poses, which is useful for regression snapshots and
  meaningless as a comparison between poses, and the payload says so.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Iterable, Sequence

try:  # pragma: no cover
    import numpy as np
except ModuleNotFoundError:  # pragma: no cover
    np = None  # type: ignore[assignment]

import torch

from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import (
    JointHydrogenRelaxation,
    JointRelaxationConfig,
    JointRelaxationError,
    JointRelaxationResult,
)


class JointRelaxationStageError(ValueError):
    """Raised when a relaxation stage request cannot be interpreted."""


JOINT_RELAXATION_STAGE_CONTRACT = "joint-hydrogen-relaxation-stage/1.1.0"

#: Stage receipts emitted before the per-pose failure receipts existed.  They are still
#: readable: the new keys only ever *add* coverage information, and an old receipt is a
#: valid subset of the current one.
LEGACY_JOINT_RELAXATION_STAGE_CONTRACTS: frozenset[str] = frozenset(
    {"joint-hydrogen-relaxation-stage/1.0.0"}
)
SUPPORTED_JOINT_RELAXATION_STAGE_CONTRACTS: frozenset[str] = (
    LEGACY_JOINT_RELAXATION_STAGE_CONTRACTS | {JOINT_RELAXATION_STAGE_CONTRACT}
)


def is_supported_contract(contract: object) -> bool:
    """True for the current stage contract and every legacy contract still readable."""

    return isinstance(contract, str) and contract in SUPPORTED_JOINT_RELAXATION_STAGE_CONTRACTS

#: Statuses that mean "the pose went back unchanged".
REJECTED_STATUSES: frozenset[str] = frozenset({"rejected-contact-worsening"})


@dataclass(frozen=True)
class StagePose:
    """One pose handed to the stage; ``pose_id`` is carried into the receipt."""

    pose_id: str
    coordinates: Sequence[Sequence[float]]
    atomic_numbers: Sequence[int]
    bonds: Iterable[tuple[int, int]]

    def __post_init__(self) -> None:
        if not isinstance(self.pose_id, str) or not self.pose_id:
            raise JointRelaxationStageError("pose_id must be a non-empty string")


@dataclass(frozen=True)
class RelaxedStagePose:
    pose_id: str
    accepted: bool
    result: JointRelaxationResult

    def to_dict(self) -> dict[str, object]:
        return {
            "pose_id": self.pose_id,
            "accepted": self.accepted,
            "result": self.result.to_dict(),
        }


@dataclass(frozen=True)
class JointRelaxationStageReceipt:
    poses: tuple[RelaxedStagePose, ...]
    config: JointRelaxationConfig
    receptor_pose_count: int
    total_energy_kj_mol: float
    #: Poses handed in.  ``accepted + rejected + failed`` must equal this exactly; a
    #: denominator that silently shrinks is how a stage reports full coverage it does
    #: not have.
    input_pose_count: int = 0
    failed_pose_ids: tuple[str, ...] = ()
    failure_reasons: dict[str, str] = field(default_factory=dict)
    contract: str = JOINT_RELAXATION_STAGE_CONTRACT

    def __post_init__(self) -> None:
        if not isinstance(self.input_pose_count, int) or self.input_pose_count < 0:
            raise JointRelaxationStageError("input_pose_count must be a non-negative int")
        accounted = self.accepted_pose_ids + self.rejected_pose_ids + self.failed_pose_ids
        if len(set(accounted)) != len(accounted):
            # A pose id twice in the accounting means one input was counted twice; a
            # receipt that double-counts a pose can reach the right total while covering
            # the wrong rows.
            raise JointRelaxationStageError(
                "a pose_id may appear at most once across accepted, rejected and failed"
            )
        for label, ids in (
            ("pose", tuple(pose.pose_id for pose in self.poses)),
            ("failed_pose_ids", self.failed_pose_ids),
        ):
            if len(set(ids)) != len(ids):
                raise JointRelaxationStageError(f"duplicate pose_id in {label}")
        if self.input_pose_count != len(accounted):
            # ``<`` would accept a receipt claiming 10 inputs that accounts for 4 rows.
            # Exact equality is the only relation that cannot silently shrink coverage.
            raise JointRelaxationStageError(
                "input_pose_count must equal accepted + rejected + failed exactly "
                f"(got {self.input_pose_count}, accounted {len(accounted)})"
            )
        if set(self.failed_pose_ids) & set(self.accepted_pose_ids) or set(
            self.failed_pose_ids
        ) & set(self.rejected_pose_ids):
            raise JointRelaxationStageError("a failed pose cannot also be accepted or rejected")
        if set(self.failure_reasons) != set(self.failed_pose_ids):
            raise JointRelaxationStageError(
                "failure_reasons must cover exactly the failed_pose_ids"
            )

    @property
    def accepted_pose_ids(self) -> tuple[str, ...]:
        return tuple(pose.pose_id for pose in self.poses if pose.accepted)

    @property
    def rejected_pose_ids(self) -> tuple[str, ...]:
        return tuple(pose.pose_id for pose in self.poses if not pose.accepted)

    @property
    def successor_scope(self) -> str:
        """Scope the poses actually reached, not the scope the caller wished for."""

        scopes = {pose.result.successor_scope for pose in self.poses}
        if not scopes:
            # Every input failed: nothing was relaxed, so claiming any relaxation scope
            # would describe work that did not happen.
            return "none"
        if len(scopes) == 1:
            return scopes.pop()
        return "mixed"

    @property
    def maximum_hydrogen_displacement_angstrom(self) -> float:
        return max((pose.result.maximum_hydrogen_displacement_angstrom for pose in self.poses), default=0.0)

    def payload_sha256(self) -> str:
        # Deterministic by construction: every field below is either sorted or a scalar.
        encoded = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, object]:
        return {
            "contract": self.contract,
            "config": self.config.to_dict(),
            "input_pose_count": self.input_pose_count,
            "pose_count": len(self.poses),
            "accepted_pose_ids": list(self.accepted_pose_ids),
            "rejected_pose_ids": list(self.rejected_pose_ids),
            "failed_pose_ids": list(self.failed_pose_ids),
            "failure_reasons": dict(sorted(self.failure_reasons.items())),
            "receptor_pose_count": self.receptor_pose_count,
            # Sum over *different* poses: a regression snapshot, never a ranking score.
            "total_energy_kj_mol": self.total_energy_kj_mol,
            "maximum_hydrogen_displacement_angstrom": self.maximum_hydrogen_displacement_angstrom,
            "successor_scope": self.successor_scope,
            "poses": [pose.to_dict() for pose in self.poses],
        }


def _stage_coordinates(value: object) -> torch.Tensor:
    """Copy input coordinates into a fresh float64 tensor, tensor or nested sequence."""

    if isinstance(value, torch.Tensor):
        return value.detach().to(dtype=torch.float64, device="cpu").clone()
    return torch.tensor(value, dtype=torch.float64)

def run_joint_relaxation_stage(
    poses: Sequence[StagePose],
    *,
    config: JointRelaxationConfig | None = None,
    receptor_coordinates: Sequence[Sequence[float]] | None = None,
    receptor_atomic_numbers: Sequence[int] | None = None,
    receptor_contact_atom_indices: Sequence[int] | None = None,
    receptor_bonds: Sequence[Sequence[int]] | None = None,
    receptor_mobile_hydrogen_indices: Sequence[int] | None = None,
    fail_on_pose_error: bool = True,
) -> JointRelaxationStageReceipt:
    """Relax every pose, collecting one receipt.

    ``fail_on_pose_error=True`` (the default) propagates a malformed pose instead of
    skipping it: a stage that silently drops poses produces a tidy receipt that lies about
    coverage.  Set it to ``False`` only when the caller records the skipped ids itself.
    """

    if not poses:
        raise JointRelaxationStageError("the stage needs at least one pose")
    seen: set[str] = set()
    for pose in poses:
        if not isinstance(pose, StagePose):
            raise JointRelaxationStageError(f"expected StagePose entries, got {type(pose).__name__}")
        if pose.pose_id in seen:
            raise JointRelaxationStageError(f"duplicate pose_id {pose.pose_id!r}")
        seen.add(pose.pose_id)

    if (receptor_coordinates is None) != (receptor_atomic_numbers is None):
        raise JointRelaxationStageError(
            "receptor_coordinates and receptor_atomic_numbers must be supplied together"
        )
    if receptor_coordinates is not None and receptor_contact_atom_indices is not None:
        if np is not None and len(receptor_contact_atom_indices) == 0:
            raise JointRelaxationStageError("receptor_contact_atom_indices must not be empty")
    if receptor_coordinates is None and receptor_bonds is not None:
        raise JointRelaxationStageError("receptor_bonds requires receptor_coordinates")
    if receptor_coordinates is None and receptor_mobile_hydrogen_indices is not None:
        raise JointRelaxationStageError(
            "receptor_mobile_hydrogen_indices requires receptor_coordinates"
        )

    relaxation = JointHydrogenRelaxation(config)
    receptor_tensor = None
    if receptor_coordinates is not None:
        receptor_tensor = (
            receptor_coordinates.detach().to(dtype=torch.float64, device="cpu").clone()
            if isinstance(receptor_coordinates, torch.Tensor)
            else torch.tensor(receptor_coordinates, dtype=torch.float64)
        )
        if receptor_tensor.ndim != 2 or receptor_tensor.shape[1] != 3:
            raise JointRelaxationStageError("receptor_coordinates must be a sequence of coordinate triples")
    relaxed: list[RelaxedStagePose] = []
    failed_pose_ids: list[str] = []
    failure_reasons: dict[str, str] = {}
    for pose in poses:
        try:
            result = relaxation.relax(
                coordinates=_stage_coordinates(pose.coordinates),
                atomic_numbers=pose.atomic_numbers,
                bonds=pose.bonds,
                receptor_coordinates=receptor_tensor,
                receptor_atomic_numbers=receptor_atomic_numbers,
                receptor_contact_atom_indices=receptor_contact_atom_indices,
                receptor_bonds=receptor_bonds,
                receptor_mobile_hydrogen_indices=receptor_mobile_hydrogen_indices,
            )
        except JointRelaxationError as exc:
            if fail_on_pose_error:
                raise JointRelaxationStageError(f"pose {pose.pose_id!r} could not be relaxed: {exc}") from exc
            failed_pose_ids.append(pose.pose_id)
            failure_reasons[pose.pose_id] = str(exc)
            continue
        relaxed.append(
            RelaxedStagePose(
                pose_id=pose.pose_id,
                accepted=result.termination_status not in REJECTED_STATUSES,
                result=result,
            )
        )

    if not relaxed:
        if fail_on_pose_error or not failed_pose_ids:
            raise JointRelaxationStageError("no pose survived relaxation")
        # fail_on_pose_error=False: an all-failed input is a legitimate stage outcome.  The
        # receipt must still name every failed pose and why, otherwise a caller that asked
        # for resilience gets an exception and loses the per-pose diagnoses.
        return JointRelaxationStageReceipt(
            poses=(),
            config=relaxation.config,
            receptor_pose_count=0,
            total_energy_kj_mol=0.0,
            input_pose_count=len(poses),
            failed_pose_ids=tuple(failed_pose_ids),
            failure_reasons=failure_reasons,
        )
    return JointRelaxationStageReceipt(
        poses=tuple(relaxed),
        config=relaxation.config,
        receptor_pose_count=len(relaxed) if receptor_coordinates is not None else 0,
        total_energy_kj_mol=sum(pose.result.final_energy_kj_mol for pose in relaxed),
        input_pose_count=len(poses),
        failed_pose_ids=tuple(failed_pose_ids),
        failure_reasons=failure_reasons,
    )


__all__ = [
    "JOINT_RELAXATION_STAGE_CONTRACT",
    "LEGACY_JOINT_RELAXATION_STAGE_CONTRACTS",
    "SUPPORTED_JOINT_RELAXATION_STAGE_CONTRACTS",
    "is_supported_contract",
    "JointRelaxationStageError",
    "JointRelaxationStageReceipt",
    "REJECTED_STATUSES",
    "RelaxedStagePose",
    "StagePose",
    "run_joint_relaxation_stage",
]
