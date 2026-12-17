"""Opt-in composition of the sealed energy-refined search with R6 joint relaxation.

The production search contract stays untouched: this module does not edit
``run_authenticated_energy_refined_scorer_v1_guided_search``, does not rewrite the
sealed receipts, and declares the scope upgrade explicitly so that a downstream
reader can always tell a ligand-only refinement (``ligand_internal_coordinates_only``)
from a refinement that also relaxed pocket hydrogens
(``ligand_and_pocket_hydrogens``).

Nothing here runs by default.  A caller opts in by calling
:func:`relax_refined_poses_with_pocket_hydrogens` after a search completes.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
from typing import Sequence

import torch

from .coordinate_digest import normalize_sha256
from .joint_hydrogen_relaxation import JointRelaxationConfig
from .joint_relaxation_stage import (
    JointRelaxationStageReceipt,
    StagePose,
    run_joint_relaxation_stage,
)

JOINT_HYDROGEN_REFINED_SEARCH_CONTRACT = "joint-hydrogen-refined-search/1.1.0"

#: Search payloads emitted before per-pose failure accounting existed.  Only additions
#: were made, so a 1.0.0 payload is still a valid (smaller) current payload.
LEGACY_JOINT_HYDROGEN_REFINED_SEARCH_CONTRACTS: frozenset[str] = frozenset(
    {"joint-hydrogen-refined-search/1.0.0"}
)
SUPPORTED_JOINT_HYDROGEN_REFINED_SEARCH_CONTRACTS: frozenset[str] = (
    LEGACY_JOINT_HYDROGEN_REFINED_SEARCH_CONTRACTS | {JOINT_HYDROGEN_REFINED_SEARCH_CONTRACT}
)
SOURCE_SCOPE = "ligand_internal_coordinates_only"

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_SEARCH_STATUSES = frozenset({"success", "failure"})


class JointHydrogenRefinedSearchError(ValueError):
    """Invalid input to the opt-in joint-relaxation composition."""


@dataclass(frozen=True, slots=True)
class JointHydrogenRefinedSearchOutcome:
    """Joint relaxation result bound to the exact energy-refined search it consumed."""

    energy_refined_result: object
    source_receipt_sha256: str
    stage_receipt: JointRelaxationStageReceipt
    joint_config: JointRelaxationConfig
    failed_search_pose_count: int
    explicit_mobile_hydrogen_indices: tuple[int, ...] | None = None
    #: The digest of the receipt of an actual selector run, when one happened.  Left
    #: ``None`` when the stage chose its own mobiles: provenance is then honestly
    #: ``unverified_mobile_indices`` rather than a fabricated selector identity.
    selector_receipt_sha256: str | None = None

    def __post_init__(self) -> None:
        digest = str(self.source_receipt_sha256 or "").strip()
        if not _SHA256_PATTERN.match(digest):
            raise JointHydrogenRefinedSearchError(
                "source_receipt_sha256 must be a lowercase SHA-256"
            )
        if not isinstance(self.stage_receipt, JointRelaxationStageReceipt):
            raise TypeError("stage_receipt must be JointRelaxationStageReceipt")
        if not isinstance(self.joint_config, JointRelaxationConfig):
            raise TypeError("joint_config must be JointRelaxationConfig")
        if (
            isinstance(self.failed_search_pose_count, bool)
            or not isinstance(self.failed_search_pose_count, int)
            or self.failed_search_pose_count < 0
        ):
            raise JointHydrogenRefinedSearchError(
                "failed_search_pose_count must be a non-negative int"
            )
        object.__setattr__(self, "source_receipt_sha256", digest)
        selector_receipt = self.selector_receipt_sha256
        if selector_receipt is not None:
            try:
                object.__setattr__(
                    self,
                    "selector_receipt_sha256",
                    normalize_sha256(
                        selector_receipt,
                        name="selector_receipt_sha256",
                    ),
                )
            except ValueError as exc:
                raise JointHydrogenRefinedSearchError(str(exc)) from exc
        indices = self.explicit_mobile_hydrogen_indices
        if indices is not None:
            if isinstance(indices, bool) or not hasattr(indices, "__len__"):
                raise JointHydrogenRefinedSearchError(
                    "explicit_mobile_hydrogen_indices must be a sequence of int or None"
                )
            frozen = tuple(indices)
            if any(
                isinstance(index, bool) or not isinstance(index, int) or index < 0
                for index in frozen
            ):
                raise JointHydrogenRefinedSearchError(
                    "explicit_mobile_hydrogen_indices must be non-negative ints"
                )
            if len(set(frozen)) != len(frozen):
                raise JointHydrogenRefinedSearchError(
                    "explicit_mobile_hydrogen_indices must be unique"
                )
            object.__setattr__(self, "explicit_mobile_hydrogen_indices", frozen)

    @property
    def contract(self) -> str:
        return JOINT_HYDROGEN_REFINED_SEARCH_CONTRACT

    @property
    def source_scope(self) -> str:
        """What the sealed search actually relaxed."""

        return SOURCE_SCOPE

    @property
    def successor_scope(self) -> str:
        """What the returned poses actually contain, read from the stage receipt."""

        return self.stage_receipt.successor_scope

    @property
    def production_default(self) -> bool:
        """Always ``False``: this composition is opt-in, never the default path."""

        return False

    def payload(self) -> dict[str, object]:
        return {
            "contract": self.contract,
            "source_receipt_sha256": self.source_receipt_sha256,
            "source_scope": self.source_scope,
            "successor_scope": self.successor_scope,
            "production_default": self.production_default,
            "failed_search_pose_count": self.failed_search_pose_count,
            "joint_config": self.joint_config.to_dict(),
            "stage_receipt_sha256": self.stage_receipt.payload_sha256(),
            "accepted_pose_ids": list(self.stage_receipt.accepted_pose_ids),
            "rejected_pose_ids": list(self.stage_receipt.rejected_pose_ids),
            "input_pose_count": self.stage_receipt.input_pose_count,
            "failed_pose_ids": list(self.stage_receipt.failed_pose_ids),
        }

    def payload_sha256(self) -> str:
        encoded = json.dumps(self.payload(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _decode_coordinates(
    rows: object,
    *,
    name: str,
) -> torch.Tensor:
    """Decode the ``float.hex()`` triples stored on a refinement attempt."""

    if isinstance(rows, (str, bytes)) or rows is None:
        raise JointHydrogenRefinedSearchError(f"{name} coordinates are invalid")
    try:
        normalized = tuple(tuple(str(component) for component in row) for row in rows)
    except TypeError as exc:  # pragma: no cover - defensive
        raise JointHydrogenRefinedSearchError(
            f"{name} coordinates are invalid"
        ) from exc
    if not normalized or any(len(row) != 3 for row in normalized):
        raise JointHydrogenRefinedSearchError(f"{name} coordinates are invalid")
    try:
        coordinates = torch.tensor(
            [[float.fromhex(component) for component in row] for row in normalized],
            dtype=torch.float64,
        )
    except (TypeError, ValueError, OverflowError) as exc:
        raise JointHydrogenRefinedSearchError(
            f"{name} coordinates are invalid"
        ) from exc
    if not bool(torch.isfinite(coordinates).all().item()):
        raise JointHydrogenRefinedSearchError(f"{name} coordinates are invalid")
    return coordinates


def _receipt_digest(result: object) -> str:
    digest = getattr(result, "receipt_sha256", None)
    if not isinstance(digest, str) or not _SHA256_PATTERN.match(digest):
        raise JointHydrogenRefinedSearchError(
            "energy-refined result lacks a receipt digest"
        )
    return digest


def refined_rows_to_stage_poses(
    result: object,
    *,
    ligand_atomic_numbers: Sequence[int],
    ligand_bonds: Sequence[Sequence[int]],
) -> tuple[tuple[StagePose, ...], int]:
    """Collect the refined poses of a search result as stage inputs.

    Failed search rows carry no refined coordinates by contract, so they are
    counted (never silently dropped) and excluded from the stage.
    """

    rows = getattr(result, "rows", None)
    if not isinstance(rows, (tuple, list)) or not rows:
        raise JointHydrogenRefinedSearchError(
            "energy-refined result must expose a non-empty rows sequence"
        )
    atomic_numbers = tuple(ligand_atomic_numbers)
    bonds = [list(bond) for bond in ligand_bonds]
    poses: list[StagePose] = []
    failed = 0
    for row in rows:
        status = getattr(row, "search_status", None)
        if status not in _SEARCH_STATUSES:
            raise JointHydrogenRefinedSearchError(
                "energy-refined search row status is invalid"
            )
        if status != "success":
            failed += 1
            continue
        attempt = getattr(row, "attempt", None)
        hex_rows = getattr(attempt, "post_coordinates_binary64_hex", None)
        pose_id = getattr(row, "candidate_id", None)
        if not isinstance(pose_id, str) or not pose_id.strip():
            raise JointHydrogenRefinedSearchError(
                "energy-refined search row lacks a candidate ID"
            )
        coordinates = _decode_coordinates(
            hex_rows, name=f"{pose_id} post-coordinates"
        )
        if coordinates.shape[0] != len(atomic_numbers):
            raise JointHydrogenRefinedSearchError(
                f"{pose_id} coordinates do not match the ligand atom count"
            )
        poses.append(
            StagePose(
                pose_id=pose_id,
                coordinates=coordinates,
                atomic_numbers=atomic_numbers,
                bonds=bonds,
            )
        )
    if not poses:
        raise JointHydrogenRefinedSearchError(
            "energy-refined result contains no successful refined pose"
        )
    return tuple(poses), failed


def relax_refined_poses_with_pocket_hydrogens(
    result: object,
    *,
    ligand_atomic_numbers: Sequence[int],
    ligand_bonds: Sequence[Sequence[int]],
    receptor_coordinates=None,
    receptor_atomic_numbers=None,
    config: JointRelaxationConfig | None = None,
    receptor_contact_atom_indices: Sequence[int] | None = None,
    receptor_bonds: Sequence[Sequence[int]] | None = None,
    receptor_mobile_hydrogen_indices: Sequence[int] | None = None,
    fail_on_pose_error: bool = True,
) -> JointHydrogenRefinedSearchOutcome:
    """Run the R6 joint stage over the successful rows of an energy-refined search."""

    poses, failed = refined_rows_to_stage_poses(
        result,
        ligand_atomic_numbers=ligand_atomic_numbers,
        ligand_bonds=ligand_bonds,
    )
    joint_config = JointRelaxationConfig() if config is None else config
    stage_receipt = run_joint_relaxation_stage(
        poses,
        config=joint_config,
        receptor_coordinates=receptor_coordinates,
        receptor_atomic_numbers=receptor_atomic_numbers,
        receptor_contact_atom_indices=receptor_contact_atom_indices,
        receptor_bonds=receptor_bonds,
        receptor_mobile_hydrogen_indices=receptor_mobile_hydrogen_indices,
        fail_on_pose_error=fail_on_pose_error,
    )
    return JointHydrogenRefinedSearchOutcome(
        energy_refined_result=result,
        source_receipt_sha256=_receipt_digest(result),
        stage_receipt=stage_receipt,
        joint_config=joint_config,
        failed_search_pose_count=failed,
        explicit_mobile_hydrogen_indices=None
        if receptor_mobile_hydrogen_indices is None
        else tuple(receptor_mobile_hydrogen_indices),
    )
