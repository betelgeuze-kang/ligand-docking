"""Opt-in pipeline adapter for joint ligand/receptor hydrogen relaxation (R6-4).

The relaxation module works on coordinates, the stage module works on a pose set, and the
pipeline needs a policy: by default it must do nothing at all and return the original
result untouched.  This adapter is that policy layer, plus the two things a docking tool
must have before it can ever ship this feature:

* a :class:`PocketHydrogenSelector` that decides which receptor hydrogens are worth
  optimising, deterministically and with explicit settings;
* a :class:`SuccessorPoseScoringInput` that refuses to hand a successor pose off with the
  original pose's score.  Relaxed coordinates are *new* coordinates; a stale score on top
  of them is a fabricated measurement.

``policy="disabled"`` is the default and executes nothing.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from typing import Mapping, Sequence

import torch

from betelgeuze_engine_v2.docking.coordinate_digest import (
    COORDINATE_DIGEST_CONTRACT,
    canonical_coordinate_sha256,
    canonical_topology_sha256,
    coordinate_sha256_for_contract,
    normalize_sha256,
)
from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import (
    HYDROGEN_ATOMIC_NUMBER,
    JOINT_RELAXATION_CONTRACT,
    JointRelaxationConfig,
)
from betelgeuze_engine_v2.docking.joint_relaxation_stage import (
    JointRelaxationStageError,
    JointRelaxationStageReceipt,
    StagePose,
    run_joint_relaxation_stage,
)

PIPELINE_JOINT_HYDROGEN_ADAPTER_CONTRACT = "pipeline-joint-hydrogen-adapter/1.0.0"

POLICY_DISABLED = "disabled"
POLICY_JOINT_HYDROGEN = "joint_hydrogen"
POLICIES: frozenset[str] = frozenset({POLICY_DISABLED, POLICY_JOINT_HYDROGEN})

SCORE_STATUS_NOT_SCORED = "NOT_SCORED"
SCORE_STATUS_SCORED = "SCORED"

#: A successor pose is never accepted if a clash appears that was not there before.
MINIMUM_RECEPTOR_HH_CONTACT_ANGSTROM = 1.6
MINIMUM_MOBILE_H_LIGAND_HEAVY_CONTACT_ANGSTROM = 1.9


class JointHydrogenAdapterError(ValueError):
    """Raised when an adapter request cannot be honoured exactly."""


def coordinates_sha256(coordinates: torch.Tensor) -> str:
    """Canonical digest; public so callers can bind a source score themselves.

    Delegates to :func:`coordinate_digest.canonical_coordinate_sha256` (float64,
    C-contiguous, little endian, caller atom order).  The R6-4 REV2 receipts use this
    encoding; 1.0.0/1.1.0 relaxation receipts keep their JSON encoding and are read back
    through ``coordinate_sha256_for_contract``.
    """

    return canonical_coordinate_sha256(coordinates)


def _coordinates(value: object, *, label: str) -> torch.Tensor:
    if not isinstance(value, torch.Tensor):
        raise JointHydrogenAdapterError(f"{label} must be a torch.Tensor")
    tensor = value.detach().to(dtype=torch.float64, device="cpu").clone()
    if tensor.ndim != 2 or tensor.shape[1] != 3:
        raise JointHydrogenAdapterError(f"{label} must be a sequence of coordinate triples")
    return tensor


def _atomic_numbers(value: object, *, count: int, label: str) -> tuple[int, ...]:
    numbers = tuple(int(number) for number in value)  # type: ignore[arg-type]
    if len(numbers) != count:
        raise JointHydrogenAdapterError(f"{label} must have one entry per atom")
    return numbers


def _pairs(value: object, *, count: int, label: str) -> tuple[tuple[int, int], ...]:
    pairs: list[tuple[int, int]] = []
    for pair in value:  # type: ignore[union-attr]
        try:
            first, second = (int(index) for index in pair)
        except (TypeError, ValueError) as exc:
            raise JointHydrogenAdapterError(f"{label} must contain integer pairs") from exc
        if not 0 <= first < count or not 0 <= second < count or first == second:
            raise JointHydrogenAdapterError(f"{label} contains an invalid atom pair")
        pairs.append((min(first, second), max(first, second)))
    return tuple(pairs)


# ---------------------------------------------------------------------------
# Pocket hydrogen selection
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PocketHydrogenSelectionSettings:
    """How the mobile pocket hydrogens are chosen.

    ``explicit_context_indices`` is the escape hatch for a caller that has already decided
    (a hand-curated pocket, a scoring-diagnostic sweep).  The default is a physical rule:
    a pocket hydrogen is worth optimising when its parent heavy atom is within
    ``contact_cutoff_angstrom`` of any ligand heavy atom.
    """

    mode: str = "ligand_contact_cutoff"
    contact_cutoff_angstrom: float = 4.0
    explicit_context_indices: tuple[int, ...] = ()
    empty_selection: str = "skip"

    def __post_init__(self) -> None:
        if self.mode not in ("ligand_contact_cutoff", "explicit_context_indices"):
            raise JointHydrogenAdapterError(
                "mode must be 'ligand_contact_cutoff' or 'explicit_context_indices'"
            )
        if not isinstance(self.contact_cutoff_angstrom, (int, float)) or not math.isfinite(
            self.contact_cutoff_angstrom
        ):
            raise JointHydrogenAdapterError("contact_cutoff_angstrom must be finite")
        if self.contact_cutoff_angstrom <= 0.0:
            raise JointHydrogenAdapterError("contact_cutoff_angstrom must be positive")
        if self.empty_selection not in ("skip", "error"):
            raise JointHydrogenAdapterError("empty_selection must be 'skip' or 'error'")
        if self.mode == "explicit_context_indices" and not self.explicit_context_indices:
            raise JointHydrogenAdapterError(
                "explicit_context_indices mode needs at least one index"
            )
        if self.mode == "ligand_contact_cutoff" and self.explicit_context_indices:
            raise JointHydrogenAdapterError(
                "explicit_context_indices is only meaningful in explicit_context_indices mode"
            )


@dataclass(frozen=True)
class PocketHydrogenSelection:
    """Deterministic selection result, with the identity needed to defend it later."""

    context_indices: tuple[int, ...]
    system_indices: tuple[int, ...]
    parent_heavy_atom_indices: tuple[int, ...]
    mode: str
    contact_cutoff_angstrom: float
    selection_sha256: str
    excluded_hydrogen_count: int = 0

    def __post_init__(self) -> None:
        if not (len(self.context_indices) == len(self.system_indices) == len(self.parent_heavy_atom_indices)):
            raise JointHydrogenAdapterError("selection index arrays must be aligned")
        if list(self.context_indices) != sorted(self.context_indices):
            raise JointHydrogenAdapterError("context_indices must be sorted deterministically")
        if len(set(self.context_indices)) != len(self.context_indices):
            raise JointHydrogenAdapterError("context_indices must not repeat")

    def payload(self) -> dict[str, object]:
        return {
            "mode": self.mode,
            "contact_cutoff_angstrom": self.contact_cutoff_angstrom,
            "context_indices": list(self.context_indices),
            "system_indices": list(self.system_indices),
            "parent_heavy_atom_indices": list(self.parent_heavy_atom_indices),
            "excluded_hydrogen_count": self.excluded_hydrogen_count,
            "selection_sha256": self.selection_sha256,
        }


def select_pocket_hydrogens(
    *,
    ligand_heavy_coordinates: torch.Tensor,
    receptor_coordinates: torch.Tensor,
    receptor_atomic_numbers: Sequence[int],
    receptor_bonds: Sequence[Sequence[int]],
    receptor_system_indices: Sequence[int] | None = None,
    settings: PocketHydrogenSelectionSettings | None = None,
) -> PocketHydrogenSelection:
    """Pick the receptor hydrogens whose parent heavy atom is near the ligand.

    Only a hydrogen with exactly one heavy-atom neighbour is selectable: an ``H`` with no
    parent or with two heavy neighbours is not a hydrogen whose X-H geometry this model can
    restrain, so it is excluded and counted rather than guessed at.
    """

    settings = settings or PocketHydrogenSelectionSettings()
    receptor = _coordinates(receptor_coordinates, label="receptor_coordinates")
    ligand = _coordinates(ligand_heavy_coordinates, label="ligand_heavy_coordinates")
    numbers = _atomic_numbers(
        receptor_atomic_numbers, count=receptor.shape[0], label="receptor_atomic_numbers"
    )
    bonds = _pairs(receptor_bonds, count=receptor.shape[0], label="receptor_bonds")
    if ligand.shape[0] == 0:
        raise JointHydrogenAdapterError("ligand_heavy_coordinates must not be empty")

    heavy_neighbours: dict[int, set[int]] = {}
    for first, second in bonds:
        for hydrogen, other in ((first, second), (second, first)):
            if numbers[hydrogen] == HYDROGEN_ATOMIC_NUMBER and numbers[other] != HYDROGEN_ATOMIC_NUMBER:
                heavy_neighbours.setdefault(hydrogen, set()).add(other)

    if receptor_system_indices is None:
        system = tuple(range(receptor.shape[0]))
    else:
        system = tuple(int(index) for index in receptor_system_indices)
        if len(system) != receptor.shape[0] or len(set(system)) != len(system):
            raise JointHydrogenAdapterError(
                "receptor_system_indices must map every receptor atom to a distinct system index"
            )

    hydrogens = [index for index, number in enumerate(numbers) if number == HYDROGEN_ATOMIC_NUMBER]
    if settings.mode == "explicit_context_indices":
        for index in settings.explicit_context_indices:
            if not 0 <= index < receptor.shape[0] or numbers[index] != HYDROGEN_ATOMIC_NUMBER:
                raise JointHydrogenAdapterError(
                    f"explicit index {index} is not a receptor hydrogen"
                )
            if len(heavy_neighbours.get(index, ())) != 1:
                raise JointHydrogenAdapterError(
                    f"explicit hydrogen {index} must have exactly one heavy-atom parent"
                )
        selected = sorted(set(int(index) for index in settings.explicit_context_indices))
    else:
        heavy_atoms = [index for index, number in enumerate(numbers) if number != HYDROGEN_ATOMIC_NUMBER]
        distances = _pairwise_distances(receptor[heavy_atoms], ligand)
        near = set()
        for row, heavy in enumerate(heavy_atoms):
            if float(distances[row].min()) <= settings.contact_cutoff_angstrom:
                near.add(heavy)
        selected = sorted(
            index
            for index in hydrogens
            if len(heavy_neighbours.get(index, ())) == 1
            and next(iter(heavy_neighbours[index])) in near
        )

    parents = tuple(next(iter(heavy_neighbours[index])) for index in selected)
    excluded = sum(1 for index in hydrogens if len(heavy_neighbours.get(index, ())) != 1)
    encoded = json.dumps(
        {
            "context_indices": selected,
            "system_indices": [system[index] for index in selected],
            "parent_heavy_atom_indices": list(parents),
            "mode": settings.mode,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    if not selected and settings.empty_selection == "error":
        raise JointHydrogenAdapterError(
            "no pocket hydrogen matched the selection settings; empty_selection='error'"
        )

    return PocketHydrogenSelection(
        context_indices=tuple(selected),
        system_indices=tuple(system[index] for index in selected),
        parent_heavy_atom_indices=parents,
        mode=settings.mode,
        contact_cutoff_angstrom=settings.contact_cutoff_angstrom,
        selection_sha256=digest,
        excluded_hydrogen_count=excluded,
    )


# ---------------------------------------------------------------------------
# Successor scoring interface
# ---------------------------------------------------------------------------


#: The identity keys every successor must carry, exactly — no more, no fewer.
SUCCESSOR_IDENTITY_KEYS: frozenset[str] = frozenset(
    {
        "source_receptor_coordinates_sha256",
        "successor_receptor_coordinates_sha256",
        "successor_ligand_coordinates_sha256",
        "selection_sha256",
        "stage_receipt_sha256",
        "relaxation_contract",
        "receptor_atom_count",
        "successor_scope",
    }
)

SELECTOR_RECEIPT = "selector_receipt"
EXPLICIT_MOBILE_INDICES = "explicit_mobile_indices"
#: No selector receipt and no explicit indices: the adapter must not claim either.
UNVERIFIED_MOBILE_INDICES = "unverified_mobile_indices"
SELECTION_PROVENANCES: frozenset[str] = frozenset(
    {SELECTOR_RECEIPT, EXPLICIT_MOBILE_INDICES, UNVERIFIED_MOBILE_INDICES}
)

_HEX_SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")


@dataclass(frozen=True)
class SuccessorPoseScoringInput:
    """Hand-off from relaxation to scoring.

    It carries the original pose's *identity* and its original score, and it marks the
    successor coordinates ``NOT_SCORED``.  Inheriting ``original_score`` onto relaxed
    coordinates is precisely the bug this container exists to make unrepresentable.

    The successor digests are canonical ``<f8`` digests recomputed from the coordinates
    stored here; the relaxation receipt keeps its own legacy digest and is bound through
    ``relaxation_receipt_sha256`` instead.  Construction re-derives every digest, so a
    tampered coordinate or a mismatched identity is refused rather than propagated.
    """

    source_pose_id: str
    original_coordinates_sha256: str
    original_score: float | None
    original_score_status: str
    successor_coordinates: torch.Tensor
    successor_receptor_coordinates: torch.Tensor
    successor_coordinates_sha256: str
    successor_receptor_sha256: str
    successor_context_identity: Mapping[str, object]
    selection_provenance: str
    selection_sha256: str | None
    selection_context_indices: tuple[int, ...]
    selection_system_indices: tuple[int, ...]
    selection_parent_heavy_atom_indices: tuple[int, ...]
    relaxation_receipt_sha256: str
    source_receipt_sha256: str | None
    ligand_topology_sha256: str
    receptor_topology_sha256: str
    ligand_atom_count: int
    receptor_atom_count: int
    coordinate_digest_contract: str = COORDINATE_DIGEST_CONTRACT
    score_status: str = SCORE_STATUS_NOT_SCORED
    inherited_score: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.source_pose_id, str) or not self.source_pose_id:
            raise JointHydrogenAdapterError("source_pose_id must be a non-empty string")
        if self.original_score_status not in (SCORE_STATUS_SCORED, SCORE_STATUS_NOT_SCORED):
            raise JointHydrogenAdapterError("original_score_status must be SCORED or NOT_SCORED")
        if self.original_score is None and self.original_score_status == SCORE_STATUS_SCORED:
            raise JointHydrogenAdapterError("a SCORED original pose needs an original_score")
        if self.score_status != SCORE_STATUS_NOT_SCORED:
            raise JointHydrogenAdapterError(
                "a successor pose starts NOT_SCORED; scoring it is a separate, later step"
            )
        if self.inherited_score:
            raise JointHydrogenAdapterError(
                "a successor must not inherit the original score: coordinates changed"
            )
        if self.coordinate_digest_contract != COORDINATE_DIGEST_CONTRACT:
            raise JointHydrogenAdapterError(
                f"successor digest contract must be {COORDINATE_DIGEST_CONTRACT!r}"
            )
        for label, digest in (
            ("original_coordinates_sha256", self.original_coordinates_sha256),
            ("successor_coordinates_sha256", self.successor_coordinates_sha256),
            ("successor_receptor_sha256", self.successor_receptor_sha256),
        ):
            if not isinstance(digest, str) or not _HEX_SHA256.match(digest):
                raise JointHydrogenAdapterError(f"{label} must be a sha256: digest")
        for label, digest in (
            ("relaxation_receipt_sha256", self.relaxation_receipt_sha256),
            ("ligand_topology_sha256", self.ligand_topology_sha256),
            ("receptor_topology_sha256", self.receptor_topology_sha256),
        ):
            if not isinstance(digest, str) or not _HEX_SHA256.match(digest):
                raise JointHydrogenAdapterError(f"{label} must be a sha256: digest")
        if self.source_receipt_sha256 is not None:
            try:
                object.__setattr__(
                    self,
                    "source_receipt_sha256",
                    normalize_sha256(
                        self.source_receipt_sha256,
                        name="source_receipt_sha256",
                    ),
                )
            except ValueError as exc:
                raise JointHydrogenAdapterError(str(exc)) from exc

        ligand_coordinates = self.successor_coordinates
        receptor_coordinates = self.successor_receptor_coordinates
        for label, tensor in (
            ("successor_coordinates", ligand_coordinates),
            ("successor_receptor_coordinates", receptor_coordinates),
        ):
            if not isinstance(tensor, torch.Tensor) or tensor.ndim != 2 or tensor.shape[1] != 3:
                raise JointHydrogenAdapterError(f"{label} must be an (N, 3) tensor")
            if tensor.numel() and not bool(torch.isfinite(tensor).all().item()):
                raise JointHydrogenAdapterError(f"{label} contains non-finite coordinates")
        if int(ligand_coordinates.shape[0]) != int(self.ligand_atom_count):
            raise JointHydrogenAdapterError("ligand_atom_count does not match the coordinates")
        if int(receptor_coordinates.shape[0]) != int(self.receptor_atom_count):
            raise JointHydrogenAdapterError("receptor_atom_count does not match the coordinates")
        if canonical_coordinate_sha256(ligand_coordinates) != self.successor_coordinates_sha256:
            raise JointHydrogenAdapterError(
                "successor coordinates do not match the recorded ligand digest"
            )
        if canonical_coordinate_sha256(receptor_coordinates) != self.successor_receptor_sha256:
            raise JointHydrogenAdapterError(
                "successor receptor coordinates do not match the recorded digest"
            )

        identity = self.successor_context_identity
        if not isinstance(identity, Mapping):
            raise JointHydrogenAdapterError("successor_context_identity must be a mapping")
        if set(identity) != SUCCESSOR_IDENTITY_KEYS:
            missing = sorted(SUCCESSOR_IDENTITY_KEYS - set(identity))
            extra = sorted(set(identity) - SUCCESSOR_IDENTITY_KEYS)
            raise JointHydrogenAdapterError(
                f"successor identity keys differ (missing={missing}, extra={extra})"
            )
        expected_identity = {
            "successor_ligand_coordinates_sha256": self.successor_coordinates_sha256,
            "successor_receptor_coordinates_sha256": self.successor_receptor_sha256,
            "stage_receipt_sha256": self.relaxation_receipt_sha256,
            "selection_sha256": self.selection_sha256,
            "receptor_atom_count": self.receptor_atom_count,
        }
        for key, value in expected_identity.items():
            if identity[key] != value:
                raise JointHydrogenAdapterError(
                    f"successor identity {key} disagrees with the bound coordinates"
                )

        if self.selection_provenance not in SELECTION_PROVENANCES:
            raise JointHydrogenAdapterError(
                f"selection_provenance must be one of {sorted(SELECTION_PROVENANCES)}"
            )
        if self.selection_provenance == SELECTOR_RECEIPT:
            if not isinstance(self.selection_sha256, str) or not _HEX_SHA256.match(
                self.selection_sha256
            ):
                raise JointHydrogenAdapterError(
                    "selector_receipt successors need the selector's sha256 digest"
                )
        elif self.selection_provenance == UNVERIFIED_MOBILE_INDICES:
            if self.selection_sha256 is not None:
                raise JointHydrogenAdapterError(
                    "unverified selection must not claim a selector digest"
                )
        else:
            if self.selection_sha256 is not None:
                raise JointHydrogenAdapterError(
                    "explicit_mobile_indices successors must not claim a selector digest"
                )
        context_indices = tuple(int(index) for index in self.selection_context_indices)
        parent_indices = tuple(int(index) for index in self.selection_parent_heavy_atom_indices)
        if not context_indices:
            raise JointHydrogenAdapterError("a successor needs at least one mobile hydrogen")
        if list(context_indices) != sorted(context_indices) or len(set(context_indices)) != len(
            context_indices
        ):
            raise JointHydrogenAdapterError("selection context indices must be sorted and unique")
        if len(context_indices) != len(parent_indices):
            raise JointHydrogenAdapterError("selection parent indices must align with context")
        if any(index < 0 or index >= self.receptor_atom_count for index in context_indices):
            raise JointHydrogenAdapterError("selection context indices leave the receptor")
        if any(index < 0 or index >= self.receptor_atom_count for index in parent_indices):
            raise JointHydrogenAdapterError("selection parent indices leave the receptor")
        system_indices = tuple(int(index) for index in self.selection_system_indices)
        if system_indices and len(system_indices) != len(context_indices):
            raise JointHydrogenAdapterError("selection system indices must align with context")

    @property
    def relaxation_contract(self) -> str:
        return str(self.successor_context_identity["relaxation_contract"])

    @property
    def successor_scope(self) -> str:
        return str(self.successor_context_identity["successor_scope"])

    def payload(self) -> dict[str, object]:
        return {
            "source_pose_id": self.source_pose_id,
            "original_coordinates_sha256": self.original_coordinates_sha256,
            "original_score": self.original_score,
            "original_score_status": self.original_score_status,
            "successor_coordinates_sha256": self.successor_coordinates_sha256,
            "successor_receptor_sha256": self.successor_receptor_sha256,
            "successor_context_identity": dict(sorted(self.successor_context_identity.items())),
            "selection_provenance": self.selection_provenance,
            "selection_sha256": self.selection_sha256,
            "selection_context_indices": list(self.selection_context_indices),
            "selection_system_indices": list(self.selection_system_indices),
            "selection_parent_heavy_atom_indices": list(self.selection_parent_heavy_atom_indices),
            "relaxation_receipt_sha256": self.relaxation_receipt_sha256,
            "source_receipt_sha256": self.source_receipt_sha256,
            "ligand_topology_sha256": self.ligand_topology_sha256,
            "receptor_topology_sha256": self.receptor_topology_sha256,
            "coordinate_digest_contract": self.coordinate_digest_contract,
            "score_status": self.score_status,
            "inherited_score": self.inherited_score,
        }


# ---------------------------------------------------------------------------
# Defensive geometry checks
# ---------------------------------------------------------------------------


def _pairwise_distances(left: torch.Tensor, right: torch.Tensor) -> torch.Tensor:
    """Euclidean distances without ``torch.cdist`` (the engine forbids dense kernels)."""

    squared = (left[:, None, :] - right[None, :, :]).pow(2).sum(dim=-1)
    return torch.sqrt(torch.clamp(squared, min=0.0))


def _minimum_pairwise_distance(points: torch.Tensor) -> float | None:
    if points.shape[0] < 2:
        return None
    distances = _pairwise_distances(points, points)
    distances.fill_diagonal_(float("inf"))
    return float(distances.min())


def _new_clash_pairs(
    *,
    label: str,
    left_before: torch.Tensor,
    right_before: torch.Tensor,
    left_after: torch.Tensor,
    right_after: torch.Tensor,
    left_indices: Sequence[int],
    right_indices: Sequence[int],
    threshold_angstrom: float,
    limit: int = 5,
    symmetric: bool = False,
) -> tuple[tuple[str, tuple[tuple[int, int, float, float], ...]], ...]:
    """Pair-level clash growth; a masked global minimum is not good enough.

    A new pair can cross the threshold while the overall minimum stays pinned by an older
    clash, so every pair is compared with itself:
    ``after < threshold and after < before``.
    """

    if left_before.shape[0] == 0 or right_before.shape[0] == 0:
        return ()
    before = _pairwise_distances(left_before, right_before)
    after = _pairwise_distances(left_after, right_after)
    grown = (after < threshold_angstrom) & (after < before - 1e-12)
    pairs = [
        (
            int(pair[0]),
            int(pair[1]),
            float(before[pair[0], pair[1]]),
            float(after[pair[0], pair[1]]),
        )
        for pair in grown.nonzero(as_tuple=False).tolist()
        if not symmetric or int(pair[0]) < int(pair[1])
    ]
    if not pairs:
        return ()
    pairs.sort(key=lambda item: (item[3], item[0], item[1]))
    worst = tuple(
        (left_indices[pair[0]], right_indices[pair[1]], pair[2], pair[3])
        for pair in pairs[:limit]
    )
    return ((label, worst),)


def _format_clashes(
    group: tuple[tuple[str, tuple[tuple[int, int, float, float], ...]], ...],
) -> tuple[str, ...]:
    reasons: list[str] = []
    for label, pairs in group:
        summary = "; ".join(
            f"{first}-{second}: {before:.3f} -> {after:.3f} A"
            for first, second, before, after in pairs
        )
        reasons.append(f"new {label} clash (distance grew closer than before): {summary}")
    return tuple(reasons)


def validate_successor_geometry(
    *,
    ligand_initial: torch.Tensor,
    ligand_final: torch.Tensor,
    receptor_initial: torch.Tensor,
    receptor_final: torch.Tensor,
    receptor_atomic_numbers: Sequence[int],
    ligand_atomic_numbers: Sequence[int],
    mobile_receptor_hydrogen_indices: Sequence[int],
    maximum_hydrogen_displacement_angstrom: float,
    receptor_hydrogen_displacement_cap_angstrom: float,
    final_energy_kj_mol: float,
) -> tuple[str, ...]:
    """Return the reasons the successor must be refused; empty means it passed.

    These checks are deliberately independent of the relaxation energy: the energy can be
    finite and low while the geometry is still unusable (a capped hydrogen can end up
    inside a heavy atom it never approached in the objective).
    """

    reasons: list[str] = []
    for label, tensor in (
        ("ligand_initial", ligand_initial),
        ("ligand_final", ligand_final),
        ("receptor_initial", receptor_initial),
        ("receptor_final", receptor_final),
    ):
        if not torch.isfinite(tensor).all():
            reasons.append(f"{label} contains a non-finite coordinate")
    if not math.isfinite(final_energy_kj_mol):
        reasons.append("final_energy_kj_mol is not finite")
    if reasons:
        return tuple(reasons)

    numbers = tuple(int(number) for number in receptor_atomic_numbers)
    if len(numbers) != receptor_final.shape[0]:
        raise JointHydrogenAdapterError("receptor_atomic_numbers does not match the receptor coordinates")

    ligand_numbers = tuple(int(number) for number in ligand_atomic_numbers)
    ligand_heavy_mask = torch.tensor(
        [number != HYDROGEN_ATOMIC_NUMBER for number in ligand_numbers], dtype=torch.bool
    )
    if bool(ligand_heavy_mask.any()):
        ligand_heavy_initial = ligand_initial[ligand_heavy_mask]
        ligand_heavy_final = ligand_final[ligand_heavy_mask]
    else:
        ligand_heavy_initial = ligand_initial
        ligand_heavy_final = ligand_final

    receptor_hydrogen_mask = torch.tensor(
        [number == HYDROGEN_ATOMIC_NUMBER for number in numbers], dtype=torch.bool
    )
    receptor_heavy_mask = ~receptor_hydrogen_mask
    receptor_hydrogen_indices = [
        index for index, number in enumerate(numbers) if number == HYDROGEN_ATOMIC_NUMBER
    ]
    if len(receptor_hydrogen_indices) >= 2:
        group = _new_clash_pairs(
            label="receptor H-H",
            left_before=receptor_initial[receptor_hydrogen_mask],
            right_before=receptor_initial[receptor_hydrogen_mask],
            left_after=receptor_final[receptor_hydrogen_mask],
            right_after=receptor_final[receptor_hydrogen_mask],
            left_indices=receptor_hydrogen_indices,
            right_indices=receptor_hydrogen_indices,
            threshold_angstrom=MINIMUM_RECEPTOR_HH_CONTACT_ANGSTROM,
            symmetric=True,
        )
        reasons.extend(_format_clashes(group))

    mobile = tuple(int(index) for index in mobile_receptor_hydrogen_indices)
    if mobile:
        for index in mobile:
            if not 0 <= index < receptor_final.shape[0] or not bool(receptor_hydrogen_mask[index]):
                raise JointHydrogenAdapterError(f"mobile index {index} is not a receptor hydrogen")
        displacement = float(
            (receptor_final[list(mobile)] - receptor_initial[list(mobile)]).norm(dim=1).max()
        )
        if displacement > receptor_hydrogen_displacement_cap_angstrom + 1e-9:
            reasons.append(
                f"mobile receptor hydrogen moved {displacement:.3f} A, over its cap"
            )
        ligand_heavy_indices = [
            index for index, number in enumerate(ligand_numbers) if number != HYDROGEN_ATOMIC_NUMBER
        ]
        group = _new_clash_pairs(
            label="mobile receptor H-ligand heavy",
            left_before=receptor_initial[list(mobile)],
            right_before=ligand_heavy_initial,
            left_after=receptor_final[list(mobile)],
            right_after=ligand_heavy_final,
            left_indices=list(mobile),
            right_indices=ligand_heavy_indices,
            threshold_angstrom=MINIMUM_MOBILE_H_LIGAND_HEAVY_CONTACT_ANGSTROM,
            limit=5,
        )
        reasons.extend(_format_clashes(group))

    if bool(receptor_heavy_mask.any()):
        heavy_before = receptor_initial[receptor_heavy_mask]
        heavy_after = receptor_final[receptor_heavy_mask]
        heavy_shift = float((heavy_after - heavy_before).norm(dim=1).max())
        if heavy_shift > 1e-9:
            reasons.append(f"a receptor heavy atom moved {heavy_shift:.3f} A")

    ligand_shift = float((ligand_final - ligand_initial).norm(dim=1).max())
    if ligand_shift > maximum_hydrogen_displacement_angstrom + 1e-6:
        reasons.append(f"a ligand atom moved {ligand_shift:.3f} A, over its cap")

    return tuple(reasons)


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class JointHydrogenAdapterConfig:
    policy: str = POLICY_DISABLED
    relaxation: JointRelaxationConfig = field(default_factory=JointRelaxationConfig)
    selection: PocketHydrogenSelectionSettings = field(
        default_factory=PocketHydrogenSelectionSettings
    )

    def __post_init__(self) -> None:
        if self.policy not in POLICIES:
            raise JointHydrogenAdapterError(f"policy must be one of {sorted(POLICIES)}")

    def to_dict(self) -> dict[str, object]:
        return {
            "policy": self.policy,
            "relaxation": self.relaxation.to_dict(),
            "selection": {
                "mode": self.selection.mode,
                "contact_cutoff_angstrom": self.selection.contact_cutoff_angstrom,
                "explicit_context_indices": list(self.selection.explicit_context_indices),
                "empty_selection": self.selection.empty_selection,
            },
        }


@dataclass(frozen=True)
class SourcePoseScore:
    pose_id: str
    coordinates_sha256: str
    score: float | None
    score_status: str = SCORE_STATUS_SCORED

    def __post_init__(self) -> None:
        if not isinstance(self.coordinates_sha256, str) or not self.coordinates_sha256.startswith("sha256:"):
            raise JointHydrogenAdapterError("coordinates_sha256 must be a sha256: digest")
        if self.score_status not in (SCORE_STATUS_SCORED, SCORE_STATUS_NOT_SCORED):
            raise JointHydrogenAdapterError("score_status must be SCORED or NOT_SCORED")
        if self.score is not None and self.score_status != SCORE_STATUS_SCORED:
            raise JointHydrogenAdapterError("a NOT_SCORED source pose cannot carry a score")


@dataclass(frozen=True)
class JointHydrogenAdapterOutcome:
    policy: str
    unchanged: bool
    selection: PocketHydrogenSelection | None
    stage_receipt: JointRelaxationStageReceipt | None
    successors: tuple[SuccessorPoseScoringInput, ...]
    rejection_reasons: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    skip_reason: str | None = None
    contract: str = PIPELINE_JOINT_HYDROGEN_ADAPTER_CONTRACT

    @property
    def successor_pose_ids(self) -> tuple[str, ...]:
        return tuple(successor.source_pose_id for successor in self.successors)

    @property
    def adapter_rejected_pose_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self.rejection_reasons))

    def payload(self) -> dict[str, object]:
        accounting = None
        if self.stage_receipt is not None:
            accounted = (
                len(self.successors)
                + len(self.rejection_reasons)
                + len(self.stage_receipt.failed_pose_ids)
            )
            if accounted != self.stage_receipt.input_pose_count:
                # The adapter adds a second rejection layer on top of the stage; this is
                # the same denominator rule one level up, and it must not drift either.
                raise JointHydrogenAdapterError(
                    "adapter accounting does not match the stage input count "
                    f"({accounted} != {self.stage_receipt.input_pose_count})"
                )
            accounting = {
                "input_pose_count": self.stage_receipt.input_pose_count,
                "successor_count": len(self.successors),
                "adapter_rejected_count": len(self.rejection_reasons),
                "stage_failed_count": len(self.stage_receipt.failed_pose_ids),
            }
        return {
            "contract": self.contract,
            "policy": self.policy,
            "unchanged": self.unchanged,
            "selection": None if self.selection is None else self.selection.payload(),
            "stage_receipt": None if self.stage_receipt is None else self.stage_receipt.to_dict(),
            "successor_pose_ids": list(self.successor_pose_ids),
            "adapter_rejected_pose_ids": list(self.adapter_rejected_pose_ids),
            "accounting": accounting,
            "skip_reason": self.skip_reason,
            "successors": [successor.payload() for successor in self.successors],
            "rejection_reasons": {key: list(value) for key, value in sorted(self.rejection_reasons.items())},
        }


def apply_joint_hydrogen_policy(
    poses: Sequence[StagePose],
    source_scores: Sequence[SourcePoseScore],
    *,
    receptor_coordinates: torch.Tensor,
    receptor_atomic_numbers: Sequence[int],
    receptor_contact_atom_indices: Sequence[int],
    receptor_bonds: Sequence[Sequence[int]],
    receptor_system_indices: Sequence[int] | None = None,
    config: JointHydrogenAdapterConfig | None = None,
    source_receipt_sha256: str | None = None,
) -> JointHydrogenAdapterOutcome:
    """Run the joint policy over a pose set, or return the inputs untouched.

    ``policy="disabled"`` (the default) returns a receipt-less outcome whose
    ``unchanged`` is ``True``: no coordinates are touched, no stage runs, no successor is
    fabricated.  That is the behaviour every existing caller keeps.
    """

    config = config or JointHydrogenAdapterConfig()
    if source_receipt_sha256 is not None:
        try:
            source_receipt_sha256 = normalize_sha256(
                source_receipt_sha256,
                name="source_receipt_sha256",
            )
        except ValueError as exc:
            raise JointHydrogenAdapterError(str(exc)) from exc
    if config.policy == POLICY_DISABLED:
        return JointHydrogenAdapterOutcome(
            policy=config.policy,
            unchanged=True,
            selection=None,
            stage_receipt=None,
            successors=(),
        )

    if len(source_scores) != len(poses):
        raise JointHydrogenAdapterError("source_scores must have one entry per pose")
    score_by_id = {entry.pose_id: entry for entry in source_scores}
    if len(score_by_id) != len(source_scores):
        raise JointHydrogenAdapterError("source_scores contains duplicate pose ids")
    for pose in poses:
        entry = score_by_id.get(pose.pose_id)
        if entry is None:
            raise JointHydrogenAdapterError(f"no source score record for pose {pose.pose_id!r}")
        if entry.coordinates_sha256 != coordinates_sha256(
            _coordinates(pose.coordinates, label="pose.coordinates")
        ):
            raise JointHydrogenAdapterError(
                f"source score record for {pose.pose_id!r} is bound to different coordinates"
            )

    receptor = _coordinates(receptor_coordinates, label="receptor_coordinates")
    ligand_heavy = torch.cat(
        [
            _coordinates(pose.coordinates, label="pose.coordinates")[
                torch.tensor(
                    [int(number) != HYDROGEN_ATOMIC_NUMBER for number in pose.atomic_numbers],
                    dtype=torch.bool,
                )
            ]
            for pose in poses
        ],
        dim=0,
    )

    selection = select_pocket_hydrogens(
        ligand_heavy_coordinates=ligand_heavy,
        receptor_coordinates=receptor,
        receptor_atomic_numbers=receptor_atomic_numbers,
        receptor_bonds=receptor_bonds,
        receptor_system_indices=receptor_system_indices,
        settings=config.selection,
    )
    if not selection.context_indices:
        if config.selection.empty_selection == "skip":
            return JointHydrogenAdapterOutcome(
                policy=config.policy,
                unchanged=True,
                selection=selection,
                stage_receipt=None,
                successors=(),
                skip_reason="empty_pocket_selection",
            )
        raise JointHydrogenAdapterError(
            "joint_hydrogen policy selected no pocket hydrogen; empty_selection='error' "
            "refuses the result instead of pretending a successor exists"
        )

    try:
        receipt = run_joint_relaxation_stage(
            poses,
            config=config.relaxation,
            receptor_coordinates=receptor,
            receptor_atomic_numbers=receptor_atomic_numbers,
            receptor_contact_atom_indices=receptor_contact_atom_indices,
            receptor_bonds=receptor_bonds,
            receptor_mobile_hydrogen_indices=selection.context_indices,
            fail_on_pose_error=False,
        )
    except JointRelaxationStageError as exc:
        raise JointHydrogenAdapterError(f"joint relaxation stage failed: {exc}") from exc

    numbers = tuple(int(number) for number in receptor_atomic_numbers)
    source_receptor_sha256 = coordinates_sha256(receptor)
    stage_receipt_sha256 = "sha256:" + receipt.payload_sha256()
    successors: list[SuccessorPoseScoringInput] = []
    rejections: dict[str, tuple[str, ...]] = {}
    for relaxed in receipt.poses:
        result = relaxed.result
        if not relaxed.accepted:
            rejections[relaxed.pose_id] = (
                f"relaxation reported {result.termination_status}",
            )
            continue
        reasons = validate_successor_geometry(
            ligand_initial=result.initial_coordinates,
            ligand_final=result.coordinates,
            receptor_initial=result.receptor_initial_coordinates
            if result.receptor_initial_coordinates is not None
            else receptor,
            receptor_final=result.receptor_final_coordinates
            if result.receptor_final_coordinates is not None
            else receptor,
            receptor_atomic_numbers=numbers,
            ligand_atomic_numbers=next(
                pose.atomic_numbers for pose in poses if pose.pose_id == relaxed.pose_id
            ),
            mobile_receptor_hydrogen_indices=result.receptor_mobile_hydrogen_indices,
            maximum_hydrogen_displacement_angstrom=config.relaxation.maximum_displacement_angstrom,
            receptor_hydrogen_displacement_cap_angstrom=config.relaxation.receptor_h_maximum_displacement_angstrom,
            final_energy_kj_mol=result.final_energy_kj_mol,
        )
        if reasons:
            rejections[relaxed.pose_id] = reasons
            continue
        source = score_by_id[relaxed.pose_id]
        source_pose = next(pose for pose in poses if pose.pose_id == relaxed.pose_id)
        successor_receptor = (
            result.receptor_final_coordinates
            if result.receptor_final_coordinates is not None
            else receptor
        )
        # The relaxation receipt keeps its legacy digest; the successor carries canonical
        # digests recomputed from the coordinates stored on the successor itself.
        successor_ligand_sha256 = canonical_coordinate_sha256(result.coordinates)
        successor_receptor_sha256 = canonical_coordinate_sha256(successor_receptor)
        context_identity = {
            "source_receptor_coordinates_sha256": source_receptor_sha256,
            "successor_receptor_coordinates_sha256": successor_receptor_sha256,
            "successor_ligand_coordinates_sha256": successor_ligand_sha256,
            "selection_sha256": selection.selection_sha256,
            "stage_receipt_sha256": stage_receipt_sha256,
            "relaxation_contract": receipt.contract,
            "receptor_atom_count": int(successor_receptor.shape[0]),
            "successor_scope": receipt.successor_scope,
        }
        successors.append(
            SuccessorPoseScoringInput(
                source_pose_id=relaxed.pose_id,
                original_coordinates_sha256=source.coordinates_sha256,
                original_score=source.score,
                original_score_status=source.score_status,
                successor_coordinates=result.coordinates.clone(),
                successor_receptor_coordinates=successor_receptor.clone(),
                successor_coordinates_sha256=successor_ligand_sha256,
                successor_receptor_sha256=successor_receptor_sha256,
                successor_context_identity=context_identity,
                selection_provenance=SELECTOR_RECEIPT,
                selection_sha256=selection.selection_sha256,
                selection_context_indices=selection.context_indices,
                selection_system_indices=selection.system_indices,
                selection_parent_heavy_atom_indices=selection.parent_heavy_atom_indices,
                relaxation_receipt_sha256=stage_receipt_sha256,
                source_receipt_sha256=source_receipt_sha256,
                ligand_topology_sha256=canonical_topology_sha256(
                    source_pose.atomic_numbers, source_pose.bonds
                ),
                receptor_topology_sha256=canonical_topology_sha256(
                    numbers, receptor_bonds
                ),
                ligand_atom_count=int(result.coordinates.shape[0]),
                receptor_atom_count=int(successor_receptor.shape[0]),
            )
        )

    return JointHydrogenAdapterOutcome(
        policy=config.policy,
        unchanged=False,
        selection=selection,
        stage_receipt=receipt,
        successors=tuple(successors),
        rejection_reasons=rejections,
    )




def _parents_for_hydrogens(
    *,
    receptor_bonds: Sequence[Sequence[int]],
    receptor_atomic_numbers: Sequence[int],
    hydrogen_indices: Sequence[int],
) -> tuple[int, ...]:
    """Return the single heavy-atom parent of every selected mobile hydrogen."""

    parents: list[int] = []
    for hydrogen in hydrogen_indices:
        neighbours = {
            int(b) if int(a) == int(hydrogen) else int(a)
            for a, b in (tuple(int(item) for item in bond) for bond in receptor_bonds)
            if int(hydrogen) in (int(a), int(b))
        }
        heavy = sorted(
            index
            for index in neighbours
            if 0 <= index < len(receptor_atomic_numbers)
            and int(receptor_atomic_numbers[index]) != HYDROGEN_ATOMIC_NUMBER
        )
        if len(heavy) != 1:
            raise JointHydrogenAdapterError(
                f"receptor hydrogen {hydrogen} needs exactly one heavy-atom parent "
                f"(found {len(heavy)}); pass receptor_bonds so the selection can be bound"
            )
        parents.append(heavy[0])
    return tuple(parents)


def _coerce_bonds(bonds: Sequence[Sequence[int]] | None) -> tuple[tuple[int, int], ...]:
    if not bonds:
        return ()
    return tuple((int(bond[0]), int(bond[1])) for bond in bonds)


def selection_provenance_for(
    explicit_mobile_hydrogen_indices: object,
    selector_receipt_sha256: object,
) -> str:
    """Name the strongest provenance the refined-search outcome actually proves.

    Explicit caller indices win: they are the caller's own selection.  Otherwise an
    actual selector receipt may stand for the selection.  When neither exists the stage
    chose its own mobiles, so claiming a selector ran would fabricate provenance; the
    honest state is ``unverified_mobile_indices``.
    """

    if explicit_mobile_hydrogen_indices is not None:
        return EXPLICIT_MOBILE_INDICES
    if selector_receipt_sha256 is not None:
        return SELECTOR_RECEIPT
    return UNVERIFIED_MOBILE_INDICES


def _resolve_source_receipt(
    outcome_receipt: object,
    requested_receipt: str | None,
) -> str:
    """Return the one authenticated search receipt both sources agree on."""

    try:
        resolved_outcome = (
            None
            if outcome_receipt is None
            else normalize_sha256(outcome_receipt, name="outcome source_receipt_sha256")
        )
        resolved_request = (
            None
            if requested_receipt is None
            else normalize_sha256(requested_receipt, name="source_receipt_sha256")
        )
    except ValueError as exc:
        raise JointHydrogenAdapterError(str(exc)) from exc
    if resolved_outcome is not None and resolved_request is not None:
        if resolved_outcome != resolved_request:
            raise JointHydrogenAdapterError(
                "requested source receipt disagrees with the refined-search outcome"
            )
    resolved = resolved_outcome or resolved_request
    if resolved is None:
        raise JointHydrogenAdapterError(
            "refined-search successors need the authenticated search receipt"
        )
    return resolved


def successors_from_refined_search(
    outcome: object,
    source_scores: Sequence[SourcePoseScore],
    *,
    ligand_atomic_numbers: Sequence[int],
    receptor_atomic_numbers: Sequence[int],
    ligand_bonds: Sequence[Sequence[int]] | None = None,
    receptor_bonds: Sequence[Sequence[int]] | None = None,
    receptor_system_indices: Sequence[int] | None = None,
    source_receipt_sha256: str | None = None,
    config: JointRelaxationConfig | None = None,
) -> JointHydrogenAdapterOutcome:
    """Bind an actual ``JointHydrogenRefinedSearchOutcome`` to the successor contract.

    This is the R6-4 connection to the real result object rather than a synthetic pose
    list: the outcome's stage receipt already holds the relaxed coordinates, the receptor
    they were relaxed against, and the per-pose failure rows.  The adapter re-validates the
    geometry and emits ``NOT_SCORED`` successors; it never re-attaches the search score to
    moved coordinates.
    """

    resolved_source_receipt = _resolve_source_receipt(
        getattr(outcome, "source_receipt_sha256", None),
        source_receipt_sha256,
    )
    receipt = getattr(outcome, "stage_receipt", None)
    if not isinstance(receipt, JointRelaxationStageReceipt):
        raise JointHydrogenAdapterError("outcome must expose a JointRelaxationStageReceipt")
    joint_config = getattr(outcome, "joint_config", None)
    if not isinstance(joint_config, JointRelaxationConfig):
        raise JointHydrogenAdapterError("outcome must expose a JointRelaxationConfig")
    config = joint_config if config is None else config
    score_by_id = {entry.pose_id: entry for entry in source_scores}
    if len(score_by_id) != len(source_scores):
        raise JointHydrogenAdapterError("source_scores contains duplicate pose ids")

    receptor_numbers = tuple(int(number) for number in receptor_atomic_numbers)
    ligand_numbers = tuple(int(number) for number in ligand_atomic_numbers)
    ligand_bonds = _coerce_bonds(ligand_bonds)
    receptor_bonds = _coerce_bonds(receptor_bonds)
    if not receptor_bonds:
        raise JointHydrogenAdapterError(
            "refined-search successors need receptor_bonds to bind the mobile hydrogens"
        )
    explicit_mobile = getattr(outcome, "explicit_mobile_hydrogen_indices", None)
    outcome_selector_receipt = getattr(outcome, "selector_receipt_sha256", None)
    selection_provenance = selection_provenance_for(
        explicit_mobile, outcome_selector_receipt
    )
    system_map = (
        tuple(int(index) for index in receptor_system_indices)
        if receptor_system_indices is not None
        else ()
    )
    if system_map and len(system_map) != len(receptor_numbers):
        raise JointHydrogenAdapterError(
            "receptor_system_indices must map every receptor atom"
        )
    successors: list[SuccessorPoseScoringInput] = []
    rejections: dict[str, tuple[str, ...]] = {}
    for relaxed in receipt.poses:
        result = relaxed.result
        source = score_by_id.get(relaxed.pose_id)
        if source is None:
            raise JointHydrogenAdapterError(
                f"no source score record for residual pose {relaxed.pose_id!r}"
            )
        # The relaxation receipt recorded the digest of the coordinates it actually
        # consumed, in the encoding of its own contract; the caller's score record must
        # name that same digest, otherwise the successor would be bound to a different
        # starting pose than the one relaxed.
        digest_contract = str(getattr(result, "contract", JOINT_RELAXATION_CONTRACT))
        expected_initial_sha256 = coordinate_sha256_for_contract(
            result.initial_coordinates, digest_contract
        )
        if source.coordinates_sha256 != expected_initial_sha256:
            raise JointHydrogenAdapterError(
                f"source score record for {relaxed.pose_id!r} is bound to different coordinates"
            )
        if not relaxed.accepted:
            rejections[relaxed.pose_id] = (f"relaxation reported {result.termination_status}",)
            continue
        receptor_initial = (
            result.receptor_initial_coordinates
            if result.receptor_initial_coordinates is not None
            else None
        )
        receptor_final = (
            result.receptor_final_coordinates
            if result.receptor_final_coordinates is not None
            else None
        )
        if receptor_initial is None or receptor_final is None:
            raise JointHydrogenAdapterError(
                "a successor pose needs the receptor coordinates it was relaxed against"
            )
        context_indices = tuple(
            int(index) for index in result.receptor_mobile_hydrogen_indices
        )
        parent_indices = _parents_for_hydrogens(
            receptor_bonds=receptor_bonds,
            receptor_atomic_numbers=receptor_numbers,
            hydrogen_indices=context_indices,
        )
        system_indices = tuple(system_map[index] for index in context_indices) if system_map else ()
        stage_receipt_sha256 = "sha256:" + receipt.payload_sha256()
        if selection_provenance == SELECTOR_RECEIPT:
            selection_sha256 = normalize_sha256(
                outcome_selector_receipt,
                name="outcome selector_receipt_sha256",
            )
        else:
            selection_sha256 = None
        reasons = validate_successor_geometry(
            ligand_initial=result.initial_coordinates,
            ligand_final=result.coordinates,
            receptor_initial=receptor_initial,
            receptor_final=receptor_final,
            receptor_atomic_numbers=receptor_numbers,
            ligand_atomic_numbers=ligand_numbers,
            mobile_receptor_hydrogen_indices=result.receptor_mobile_hydrogen_indices,
            maximum_hydrogen_displacement_angstrom=config.maximum_displacement_angstrom,
            receptor_hydrogen_displacement_cap_angstrom=config.receptor_h_maximum_displacement_angstrom,
            final_energy_kj_mol=result.final_energy_kj_mol,
        )
        if reasons:
            rejections[relaxed.pose_id] = reasons
            continue
        successor_ligand_sha256 = canonical_coordinate_sha256(result.coordinates)
        successor_receptor_sha256 = canonical_coordinate_sha256(receptor_final)
        successor_context_identity = {
            "source_receptor_coordinates_sha256": canonical_coordinate_sha256(receptor_initial),
            "successor_receptor_coordinates_sha256": successor_receptor_sha256,
            "successor_ligand_coordinates_sha256": successor_ligand_sha256,
            "selection_sha256": selection_sha256,
            "stage_receipt_sha256": stage_receipt_sha256,
            "relaxation_contract": receipt.contract,
            "receptor_atom_count": int(receptor_final.shape[0]),
            "successor_scope": receipt.successor_scope,
        }
        successors.append(
            SuccessorPoseScoringInput(
                source_pose_id=relaxed.pose_id,
                original_coordinates_sha256=source.coordinates_sha256,
                original_score=source.score,
                original_score_status=source.score_status,
                successor_coordinates=result.coordinates.clone(),
                successor_receptor_coordinates=receptor_final.clone(),
                successor_coordinates_sha256=successor_ligand_sha256,
                successor_receptor_sha256=successor_receptor_sha256,
                successor_context_identity=successor_context_identity,
                selection_provenance=selection_provenance,
                selection_sha256=selection_sha256,
                selection_context_indices=context_indices,
                selection_system_indices=system_indices,
                selection_parent_heavy_atom_indices=parent_indices,
                relaxation_receipt_sha256=stage_receipt_sha256,
                source_receipt_sha256=resolved_source_receipt,
                ligand_topology_sha256=canonical_topology_sha256(ligand_numbers, ligand_bonds),
                receptor_topology_sha256=canonical_topology_sha256(
                    receptor_numbers, receptor_bonds
                ),
                ligand_atom_count=int(result.coordinates.shape[0]),
                receptor_atom_count=int(receptor_final.shape[0]),
            )
        )

    return JointHydrogenAdapterOutcome(
        policy=POLICY_JOINT_HYDROGEN,
        unchanged=False,
        selection=None,
        stage_receipt=receipt,
        successors=tuple(successors),
        rejection_reasons=rejections,
    )



__all__ = [
    "JointHydrogenAdapterConfig",
    "JointHydrogenAdapterError",
    "JointHydrogenAdapterOutcome",
    "PIPELINE_JOINT_HYDROGEN_ADAPTER_CONTRACT",
    "POLICIES",
    "POLICY_DISABLED",
    "POLICY_JOINT_HYDROGEN",
    "PocketHydrogenSelection",
    "PocketHydrogenSelectionSettings",
    "SCORE_STATUS_NOT_SCORED",
    "SCORE_STATUS_SCORED",
    "SourcePoseScore",
    "UNVERIFIED_MOBILE_INDICES",
    "canonical_coordinate_sha256",
    "coordinate_sha256_for_contract",
    "SuccessorPoseScoringInput",
    "apply_joint_hydrogen_policy",
    "coordinates_sha256",
    "select_pocket_hydrogens",
    "successors_from_refined_search",
    "validate_successor_geometry",
]
