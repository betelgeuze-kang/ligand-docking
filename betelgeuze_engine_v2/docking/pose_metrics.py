"""Docking pose metrics with an explicit frame, reference and atom-subset contract.

Why this module exists
----------------------
`betelgeuze_engine_v2.docking.metrics` already carries the right primitives, and the
evaluation path already calls them with ``align=False``.  What it does not carry is a
result that says *which reference* and *which frame* a number was measured in.  A
diagnostic that re-implements the calculation (for example with RDKit
``GetBestRMS``, which superposes the ligand onto the reference and therefore removes
placement error) can then publish a number that looks like a docking RMSD and is
not one, and nothing in the payload contradicts it.

The R6-0 correction of the 6YQW G2-3B diagnostic measured exactly that failure: four
poses that appeared to sit within 0.5 A of the native ligand were in fact 0.37 A,
0.41 A, 3.50 A and 2.84 A away once the receptor frame was held fixed.

The contract here is deliberately narrow:

* ``docking_rmsd_angstrom`` is measured with the receptor frame held fixed.  The probe
  is never superposed, so placement and orientation error survive.
* ``aligned_conformer_rmsd_angstrom`` removes superposition on purpose.  It answers a
  different question ("is this the same conformer?") and must never be reported as a
  docking RMSD.
* ``relaxation_displacement_angstrom`` measures how far a pose moved while it was
  relaxed.  It is neither of the above and is recorded separately.

Every result carries a `ReferenceIdentity`, so ``docking_rmsd_to_original_native`` and
``docking_rmsd_to_relaxed_native`` cannot be confused in a payload again.

This module is additive: nothing in `metrics.py` changes, and the existing
``diversity_metric`` string contract keeps working.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Sequence

import torch

from .metrics import PoseMetricError, RMSDResult, symmetry_aware_rmsd

__all__ = [
    "CONTRACT_VERSION",
    "DOCKING_RMSD_CONTRACT",
    "DockingPoseMetrics",
    "ReferenceIdentity",
    "REFERENCE_KINDS",
    "descriptor_digest",
    "docking_pose_metrics",
    "relaxation_displacement",
]

#: Bumped whenever the interpretation of a field below changes meaning.
CONTRACT_VERSION = "docking-pose-metrics/1.0.0"

#: The metric a docking ranking must be judged on.
DOCKING_RMSD_CONTRACT = "frame_frozen_symmetry_aware_heavy_atom_rmsd"

REFERENCE_KINDS = (
    "original_native",
    "relaxed_native",
    "proposal",
    "candidate",
)

_SHA256_HEX_LENGTH = 64


def descriptor_digest(parts: Sequence[Any]) -> str:
    """Digest a short descriptor so a reference can be named without a payload."""

    hasher = __import__("hashlib").sha256()
    for part in parts:
        hasher.update(repr(part).encode("utf-8"))
        hasher.update(b"\x00")
    return hasher.hexdigest()


def _require_sha256(value: str, *, label: str, allow_empty: bool) -> str:
    text = str(value or "")
    if not text:
        if allow_empty:
            return ""
        raise PoseMetricError(f"{label} must be a sha256 hex digest")
    if len(text) != _SHA256_HEX_LENGTH:
        raise PoseMetricError(f"{label} must be a 64 character sha256 hex digest")
    try:
        int(text, 16)
    except ValueError as exc:  # pragma: no cover - defensive
        raise PoseMetricError(f"{label} must be hexadecimal") from exc
    return text.lower()


@dataclass(frozen=True)
class ReferenceIdentity:
    """Which coordinates a pose was measured against, and in which frame.

    ``topology_sha256`` identifies the atom order the coordinates were expressed in.
    Without it a RMSD across a re-ordered topology is meaningless even when both
    numbers are individually correct.
    """

    kind: str
    frame_id: str
    topology_sha256: str = ""
    coordinates_sha256: str = ""
    relaxation_receipt_sha256: str = ""
    note: str = ""

    def __post_init__(self) -> None:
        kind = str(self.kind or "")
        if kind not in REFERENCE_KINDS:
            raise PoseMetricError(
                f"reference kind must be one of {REFERENCE_KINDS}, got {kind!r}"
            )
        frame = str(self.frame_id or "").strip()
        if not frame:
            raise PoseMetricError("reference frame_id must be a non-empty label")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "frame_id", frame)
        object.__setattr__(
            self,
            "topology_sha256",
            _require_sha256(self.topology_sha256, label="topology_sha256", allow_empty=True),
        )
        object.__setattr__(
            self,
            "coordinates_sha256",
            _require_sha256(self.coordinates_sha256, label="coordinates_sha256", allow_empty=True),
        )
        object.__setattr__(
            self,
            "relaxation_receipt_sha256",
            _require_sha256(
                self.relaxation_receipt_sha256,
                label="relaxation_receipt_sha256",
                allow_empty=True,
            ),
        )
        object.__setattr__(self, "note", str(self.note or ""))

    def to_dict(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "frame_id": self.frame_id,
            "topology_sha256": self.topology_sha256,
            "coordinates_sha256": self.coordinates_sha256,
            "relaxation_receipt_sha256": self.relaxation_receipt_sha256,
            "note": self.note,
        }

    def identity_key(self) -> str:
        """Stable key for grouping results measured against the same reference."""

        return descriptor_digest(
            [
                self.kind,
                self.frame_id,
                self.topology_sha256,
                self.coordinates_sha256,
            ]
        )


def _coordinates(value: torch.Tensor, *, name: str) -> torch.Tensor:
    if not isinstance(value, torch.Tensor) or value.ndim != 2 or value.shape[-1] != 3:
        raise PoseMetricError(f"{name} must have shape [N,3]")
    if value.shape[0] < 1 or not value.is_floating_point():
        raise PoseMetricError(f"{name} must contain at least one floating atom")
    if not bool(torch.isfinite(value).all().item()):
        raise PoseMetricError(f"{name} must be finite")
    return value


def _atom_index_tensor(atom_indices: Sequence[int], *, atom_count: int, device: torch.device) -> torch.Tensor:
    values = tuple(int(value) for value in atom_indices)
    if not values:
        raise PoseMetricError("atom_indices must select at least one atom")
    if len(set(values)) != len(values):
        raise PoseMetricError("atom_indices must not repeat an index")
    for value in values:
        if value < 0 or value >= atom_count:
            raise PoseMetricError("atom_indices must address atoms inside the pose")
    return torch.tensor(values, dtype=torch.long, device=device)


def _finite_non_negative(value: float | None, *, label: str) -> float | None:
    if value is None:
        return None
    number = float(value)
    if not math.isfinite(number) or number < 0.0:
        raise PoseMetricError(f"{label} must be finite and non-negative")
    return number


@dataclass(frozen=True)
class DockingPoseMetrics:
    """One pose's distance from one named reference, in one frame.

    ``symmetry_slot`` indexes the permutation that produced
    ``docking_rmsd_angstrom``; ``per_atom_displacement`` is expressed in that same
    correspondence, so the two cannot drift apart.
    """

    docking_rmsd_angstrom: float
    aligned_conformer_rmsd_angstrom: float
    reference_identity: ReferenceIdentity
    atom_subset: str
    atom_count: int
    symmetry_slot: int
    permutation: tuple[int, ...]
    per_atom_displacement: tuple[float, ...]
    relaxation_displacement_angstrom: float | None = None
    max_atom_displacement_angstrom: float | None = None
    contract: str = CONTRACT_VERSION

    def __post_init__(self) -> None:
        docking = _finite_non_negative(self.docking_rmsd_angstrom, label="docking_rmsd_angstrom")
        aligned = _finite_non_negative(
            self.aligned_conformer_rmsd_angstrom, label="aligned_conformer_rmsd_angstrom"
        )
        object.__setattr__(self, "docking_rmsd_angstrom", float(docking))  # type: ignore[arg-type]
        object.__setattr__(self, "aligned_conformer_rmsd_angstrom", float(aligned))  # type: ignore[arg-type]
        object.__setattr__(
            self,
            "relaxation_displacement_angstrom",
            _finite_non_negative(
                self.relaxation_displacement_angstrom,
                label="relaxation_displacement_angstrom",
            ),
        )
        object.__setattr__(
            self,
            "max_atom_displacement_angstrom",
            _finite_non_negative(
                self.max_atom_displacement_angstrom,
                label="max_atom_displacement_angstrom",
            ),
        )
        if not isinstance(self.reference_identity, ReferenceIdentity):
            raise PoseMetricError("reference_identity must be a ReferenceIdentity")
        subset = str(self.atom_subset or "").strip()
        if not subset:
            raise PoseMetricError("atom_subset must be a non-empty label")
        object.__setattr__(self, "atom_subset", subset)
        count = int(self.atom_count)
        if count < 1:
            raise PoseMetricError("atom_count must be positive")
        object.__setattr__(self, "atom_count", count)
        slot = int(self.symmetry_slot)
        if slot < 0:
            raise PoseMetricError("symmetry_slot must be a non-negative index")
        object.__setattr__(self, "symmetry_slot", slot)
        permutation = tuple(int(value) for value in self.permutation)
        if len(permutation) != count:
            raise PoseMetricError("permutation must address every selected atom")
        if sorted(permutation) != list(range(count)):
            raise PoseMetricError("permutation must be a bijection over selected atoms")
        object.__setattr__(self, "permutation", permutation)
        displacement = tuple(float(value) for value in self.per_atom_displacement)
        if len(displacement) != count:
            raise PoseMetricError("per_atom_displacement must cover every selected atom")
        for value in displacement:
            if not math.isfinite(value) or value < 0.0:
                raise PoseMetricError("per_atom_displacement must be finite and non-negative")
        object.__setattr__(self, "per_atom_displacement", displacement)
        object.__setattr__(self, "contract", str(self.contract or CONTRACT_VERSION))

    # -- reporting -------------------------------------------------------
    def is_native_like(self, threshold_angstrom: float = 2.0) -> bool:
        """Whether the *docking* RMSD - never the aligned one - clears a threshold."""

        return self.docking_rmsd_angstrom <= float(threshold_angstrom)

    def aligned_understates_docking(self, *, factor: float = 2.0) -> bool:
        """True when superposition hides a placement error worth flagging."""

        aligned = self.aligned_conformer_rmsd_angstrom
        if aligned <= 0.0:
            return self.docking_rmsd_angstrom > 0.0
        return self.docking_rmsd_angstrom > aligned * float(factor)

    def to_dict(self) -> dict[str, object]:
        return {
            "contract": self.contract,
            "docking_rmsd_angstrom": self.docking_rmsd_angstrom,
            "aligned_conformer_rmsd_angstrom": self.aligned_conformer_rmsd_angstrom,
            "relaxation_displacement_angstrom": self.relaxation_displacement_angstrom,
            "max_atom_displacement_angstrom": self.max_atom_displacement_angstrom,
            "reference_identity": self.reference_identity.to_dict(),
            "atom_subset": self.atom_subset,
            "atom_count": self.atom_count,
            "symmetry_slot": self.symmetry_slot,
            "permutation": list(self.permutation),
            "per_atom_displacement": list(self.per_atom_displacement),
        }

    def describe(self) -> str:
        """One line a report can quote without inviting the wrong reading."""

        return (
            f"{self.docking_rmsd_angstrom:.4f} A docking RMSD to "
            f"{self.reference_identity.kind} in frame {self.reference_identity.frame_id} "
            f"({self.atom_subset}, n={self.atom_count}); aligned conformer RMSD "
            f"{self.aligned_conformer_rmsd_angstrom:.4f} A is a different question"
        )


def _selected(
    value: torch.Tensor,
    *,
    atom_indices: Sequence[int] | None,
    name: str,
) -> tuple[torch.Tensor, tuple[int, ...]]:
    coordinates = _coordinates(value, name=name)
    if atom_indices is None:
        return coordinates, tuple(range(int(coordinates.shape[0])))
    index = _atom_index_tensor(
        atom_indices,
        atom_count=int(coordinates.shape[0]),
        device=coordinates.device,
    )
    return coordinates.index_select(0, index), tuple(int(v) for v in atom_indices)


def relaxation_displacement(
    before: torch.Tensor,
    after: torch.Tensor,
    *,
    atom_indices: Sequence[int] | None = None,
) -> dict[str, object]:
    """How far each atom moved while a pose was relaxed, in a fixed frame.

    ``either`` argument is *not* superposed: a rigid-body drift of the whole ligand
    during relaxation is displacement too, and hiding it is how a 0.37 A native drift
    goes unreported.
    """

    first, selected = _selected(before, atom_indices=atom_indices, name="before")
    second, selected_after = _selected(after, atom_indices=atom_indices, name="after")
    if selected != selected_after:
        raise PoseMetricError("before/after atom selection differ")
    if first.shape != second.shape:
        raise PoseMetricError("pose coordinate shapes differ")
    delta = (first.to(dtype=torch.float64) - second.to(dtype=torch.float64)).norm(dim=-1)
    magnitudes = tuple(float(value) for value in delta.tolist())
    rmsd = float(torch.sqrt(delta.square().mean()).item())
    return {
        "relaxation_displacement_angstrom": rmsd,
        "max_atom_displacement_angstrom": max(magnitudes),
        "per_atom_displacement": magnitudes,
        "atom_indices": list(selected),
    }


def docking_pose_metrics(
    reference: torch.Tensor,
    candidate: torch.Tensor,
    *,
    reference_identity: ReferenceIdentity,
    permutations: Sequence[Sequence[int] | torch.Tensor] | None = None,
    atom_indices: Sequence[int] | None = None,
    atom_subset: str | None = None,
    pre_relaxation: torch.Tensor | None = None,
) -> DockingPoseMetrics:
    """Measure one pose against one named reference, in the receptor frame.

    ``reference`` and ``candidate`` must already be expressed in the same frame.  Both
    are restricted to ``atom_indices`` before anything else happens, so the atom
    subset cannot change between the docking and the aligned number.
    """

    if not isinstance(reference_identity, ReferenceIdentity):
        raise PoseMetricError("reference_identity must be a ReferenceIdentity")
    first, selected = _selected(reference, atom_indices=atom_indices, name="reference")
    second, selected_candidate = _selected(candidate, atom_indices=atom_indices, name="candidate")
    if selected != selected_candidate:
        raise PoseMetricError("reference/candidate atom selection differ")
    if first.shape != second.shape:
        raise PoseMetricError("pose coordinate shapes differ")
    label = atom_subset if atom_subset is not None else (
        "all" if atom_indices is None else "selected"
    )
    ordered: tuple[Sequence[int] | torch.Tensor, ...] = (
        (tuple(range(int(first.shape[0]))),) if permutations is None else tuple(permutations)
    )
    docking: RMSDResult = symmetry_aware_rmsd(
        first, second, permutations=ordered, align=False
    )
    aligned: RMSDResult = symmetry_aware_rmsd(
        first, second, permutations=ordered, align=True
    )
    slot = int(docking.symmetry_permutation_index)
    if slot < 0 or slot >= len(ordered):
        raise PoseMetricError("docking result did not select a supplied permutation")
    # ``symmetry_aware_rmsd`` canonicalises permutations in input order, so the slot
    # indexes the sequence handed in above.  A test pins that ordering.
    chosen = tuple(int(value) for value in torch.as_tensor(ordered[slot]).tolist())
    mapping = torch.tensor(chosen, dtype=torch.long, device=second.device)
    permuted = second.index_select(0, mapping)
    per_atom = (first.to(dtype=torch.float64) - permuted.to(dtype=torch.float64)).norm(dim=-1)
    magnitudes = tuple(float(value) for value in per_atom.tolist())
    displacement: dict[str, object] | None = None
    if pre_relaxation is not None:
        displacement = relaxation_displacement(
            pre_relaxation, candidate, atom_indices=atom_indices
        )
    return DockingPoseMetrics(
        docking_rmsd_angstrom=float(docking.rmsd_angstrom),
        aligned_conformer_rmsd_angstrom=float(aligned.rmsd_angstrom),
        reference_identity=reference_identity,
        atom_subset=str(label),
        atom_count=int(first.shape[0]),
        symmetry_slot=slot,
        permutation=chosen,
        per_atom_displacement=magnitudes,
        relaxation_displacement_angstrom=(
            None if displacement is None else float(displacement["relaxation_displacement_angstrom"])
        ),
        max_atom_displacement_angstrom=(
            None if displacement is None else float(displacement["max_atom_displacement_angstrom"])
        ),
    )
