"""R7-1B REV2 correspondence metrics (static contract)

Corrects two defects found in the R7-1A-3B correspondence step:

1. The earlier ``frame_rmsd`` was an *aligned-conformer* RMSD: it rigidly
   superposed the candidate on the residue, so a decoy displaced or rotated in
   the binding site could still score near zero. This module reports the three
   quantities separately and never lets the aligned value decide eligibility:

   * ``aligned_conformer_rmsd`` — shape similarity after optimal superposition.
   * ``docking_rmsd_to_reference`` — displacement in the input coordinate frame
     (no superposition), the quantity a docking evaluation cares about.
   * ``reference_frame_status`` — whether both coordinate sets are documented to
     share a frame; without that evidence the docking value is reported but its
     interpretation is ``UNVERIFIED``.

2. The earlier "second best" only looked for single swaps that *improved* the
   current assignment, so any alternative assignment that was slightly worse
   (the usual definition of a second-best candidate) was discarded and
   uniqueness was never established. This module enumerates alternatives by
   forbidding one optimal pair at a time and re-solving the assignment, which
   also reaches alternatives that differ by several atom pairs, and it compares
   alternatives by aligned RMSD with an explicit non-negative gap.

No molecule I/O, descriptor, or scoring is performed here.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np
from scipy.optimize import linear_sum_assignment

CONTRACT_ID = "r7-1b2-correspondence/1.0.0"

#: A mapping is unique when the next-best aligned RMSD is at least this much
#: worse than the best one (units: Angstrom).
UNIQUE_MAPPING_GAP_ANGSTROM = 0.25

#: Upper bound for exhaustive alternative enumeration (small-molecule sizes).
_MAX_EXHAUSTIVE_ATOMS = 8

UNIQUE = "UNIQUE_MAPPING"
AMBIGUOUS = "AMBIGUOUS_MAPPING"


@dataclass(frozen=True)
class FrameEvidence:
    """Reported frame quantities; none of them excludes a row by itself."""

    aligned_conformer_rmsd: float
    docking_rmsd_to_reference: float
    centroid_offset: float
    reference_frame_status: str
    reason: str = ""


@dataclass(frozen=True)
class CorrespondenceScore:
    """Best assignment plus its uniqueness verdict."""

    contract: str
    atoms: int
    best: FrameEvidence
    second_aligned_rmsd: float
    gap_angstrom: float
    uniqueness: str
    mapping: tuple[int, ...] = ()
    alternatives_examined: int = 0
    exhaustive: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)


def _canon(element: str) -> str:
    text = str(element).strip().upper()
    return text[:1] + text[1:].lower() if len(text) > 1 else text


def aligned_conformer_rmsd(pose_xyz, ref_xyz) -> float:
    """Kabsch/superposition RMSD: shape similarity only (never a pose metric)."""
    a = np.asarray(pose_xyz, dtype=float).reshape(-1, 3)
    b = np.asarray(ref_xyz, dtype=float).reshape(-1, 3)
    if a.shape != b.shape or a.shape[0] < 3:
        raise ValueError("aligned RMSD needs two equally sized atom sets (>=3 atoms)")
    a_centered = a - a.mean(axis=0)
    b_centered = b - b.mean(axis=0)
    u, _s, vt = np.linalg.svd(a_centered.T @ b_centered)
    sign = np.sign(np.linalg.det(vt.T @ u.T))
    rotation = vt.T @ np.diag([1.0, 1.0, sign]) @ u.T
    aligned = a_centered @ rotation.T
    return float(np.sqrt(((aligned - b_centered) ** 2).sum(axis=1).mean()))


def docking_rmsd(pose_xyz, ref_xyz, mapping: Sequence[int]) -> float:
    """Raw RMSD in the supplied frame (``mapping[i]`` is ref index for pose i)."""
    a = np.asarray(pose_xyz, dtype=float).reshape(-1, 3)
    b = np.asarray(ref_xyz, dtype=float).reshape(-1, 3)
    mobile = a[np.arange(len(a))]
    stationary = b[np.asarray(mapping, dtype=int)]
    if mobile.shape != stationary.shape:
        raise ValueError("mapping length must equal atom count")
    return float(np.sqrt(((mobile - stationary) ** 2).sum(axis=1).mean()))


def centroid_offset(pose_xyz, ref_xyz, mapping: Sequence[int]) -> float:
    a = np.asarray(pose_xyz, dtype=float).reshape(-1, 3)
    b = np.asarray(ref_xyz, dtype=float).reshape(-1, 3)[np.asarray(mapping, dtype=int)]
    return float(np.linalg.norm(a.mean(axis=0) - b.mean(axis=0)))


def _groups(elements: tuple[str, ...]) -> dict[str, list[int]]:
    result: dict[str, list[int]] = {}
    for index, element in enumerate(elements):
        result.setdefault(_canon(element), []).append(index)
    return result


def _solve_assignment(
    elements: tuple[str, ...],
    pose: np.ndarray,
    ref: np.ndarray,
    forbidden: tuple[int, int] | None = None,
) -> tuple[int, ...] | None:
    mapping: dict[int, int] = {}
    pose_groups = _groups(elements)
    ref_groups = _groups(elements)
    if set(pose_groups) != set(ref_groups):
        return None
    for element, pose_indices in pose_groups.items():
        ref_indices = ref_groups[element]
        if len(pose_indices) != len(ref_indices):
            return None
        cost = np.linalg.norm(
            pose[pose_indices][:, None, :] - ref[ref_indices][None, :, :], axis=2
        )
        if forbidden is not None and forbidden[0] in pose_indices:
            col = (
                ref_indices.index(forbidden[1]) if forbidden[1] in ref_indices else None
            )
            if col is not None:
                row = pose_indices.index(forbidden[0])
                cost[row, col] = np.inf
        if not np.all(np.isfinite(cost).any(axis=1)):
            return None
        rows, cols = linear_sum_assignment(cost)
        for row, col in zip(rows, cols):
            mapping[pose_indices[row]] = ref_indices[col]
    return tuple(mapping[i] for i in range(len(elements)))


def _aligned_rmsd_for(
    mapping: tuple[int, ...], pose: np.ndarray, ref: np.ndarray
) -> float:
    return aligned_conformer_rmsd(pose, ref[np.asarray(mapping, dtype=int)])


def _all_permutations_within_groups(
    elements: tuple[str, ...], pose: np.ndarray, ref: np.ndarray, max_atoms: int
) -> list[tuple[int, ...]]:
    groups = _groups(elements)
    size = sum(len(v) for v in groups.values())
    if size > max_atoms:
        return []
    orders: list[int] = []
    for element, indices in groups.items():
        orders.extend(indices)
    permutations: list[tuple[int, ...]] = []
    per_group = []
    for element, indices in groups.items():
        ref_indices = _groups(elements)[element]
        per_group.append(list(itertools.permutations(ref_indices)))
    for combo in itertools.product(*per_group):
        mapping = [0] * size
        for element, (pose_indices, ref_tuple) in zip(
            groups, zip(_groups(elements).values(), combo)
        ):
            for pose_index, ref_index in zip(pose_indices, ref_tuple):
                mapping[pose_index] = ref_index
        permutations.append(tuple(mapping))
    return permutations


def best_correspondence(
    pose_elements: Sequence[str],
    pose_xyz,
    ref_elements: Sequence[str],
    ref_xyz,
    *,
    reference_frame_status: str = "UNVERIFIED",
    frame_reason: str = "no shared-frame evidence supplied",
    max_exhaustive_atoms: int = _MAX_EXHAUSTIVE_ATOMS,
) -> CorrespondenceScore:
    """Best assignment, second-best gap, and the three separated frame metrics."""
    elements = tuple(pose_elements)
    if len(elements) != len(ref_elements) or not elements:
        raise ValueError("element lists must be non-empty and equally sized")
    pose = np.asarray(pose_xyz, dtype=float).reshape(-1, 3)
    ref = np.asarray(ref_xyz, dtype=float).reshape(-1, 3)
    if pose.shape[0] != len(elements) or ref.shape[0] != len(elements):
        raise ValueError("coordinate counts must match element counts")

    primary = _solve_assignment(elements, pose, ref)
    if primary is None:
        raise ValueError("elements cannot be matched one-to-one")

    candidates: dict[tuple[int, ...], float] = {
        primary: _aligned_rmsd_for(primary, pose, ref)
    }
    exhaustive = len(elements) <= max_exhaustive_atoms
    for atom in range(len(elements)):
        candidate = _solve_assignment(
            elements, pose, ref, forbidden=(atom, primary[atom])
        )
        if candidate is not None and candidate not in candidates:
            candidates[candidate] = _aligned_rmsd_for(candidate, pose, ref)
    if exhaustive:
        for candidate in _all_permutations_within_groups(
            elements, pose, ref, max_exhaustive_atoms
        ):
            if candidate not in candidates:
                candidates[candidate] = _aligned_rmsd_for(candidate, pose, ref)

    ordered = sorted(
        ((value, mapping) for mapping, value in candidates.items()),
        key=lambda item: (item[0], item[1]),
    )
    best_rmsd, best_mapping = ordered[0]
    second = math.inf
    for value, mapping in ordered[1:]:
        if mapping != best_mapping:
            second = value
            break
    gap = second - best_rmsd if math.isfinite(second) else math.inf
    uniqueness = (
        AMBIGUOUS
        if math.isfinite(gap) and gap < UNIQUE_MAPPING_GAP_ANGSTROM
        else UNIQUE
    )
    evidence = FrameEvidence(
        aligned_conformer_rmsd=best_rmsd,
        docking_rmsd_to_reference=docking_rmsd(pose, ref, best_mapping),
        centroid_offset=centroid_offset(pose, ref, best_mapping),
        reference_frame_status=reference_frame_status,
        reason=frame_reason,
    )
    notes: list[str] = []
    if not exhaustive:
        notes.append(
            "atom count exceeds exhaustive bound; alternatives come from "
            "forbidden-pair assignments only"
        )
    return CorrespondenceScore(
        contract=CONTRACT_ID,
        atoms=len(elements),
        best=evidence,
        second_aligned_rmsd=second,
        gap_angstrom=gap,
        uniqueness=uniqueness,
        mapping=best_mapping,
        alternatives_examined=len(candidates) - 1,
        exhaustive=exhaustive,
        notes=tuple(notes),
    )
