"""Deterministic ligand torsion perception for P0 refinement.

The detector is intentionally conservative and purely graph-based:

* only single, non-aromatic, non-stereo-constrained bridge bonds qualify;
* both endpoints must be non-hydrogen atoms with at least two heavy-atom
  neighbours (so terminal bonds are excluded);
* the moving group is the smaller side of the bridge (ties broken by the
  lexicographically smaller sorted atom-index tuple), excluding the pivot
  endpoint on that side.

Greedy selection skips candidates that would overlap or nest under
``P0RigidTorsionModel`` constraints (disjoint moving sets, no axis atom moved
by another rotor, bounded rotor count).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable

from betelgeuze_engine_v2.docking.p0_refinement import (
    MAX_P0_REFINEMENT_ROTORS,
    P0TorsionRotor,
)
from betelgeuze_engine_v2.molecular import AllAtomSystem


_UNDECLARED_BOND_STEREO = frozenset({"", "none", "unspecified", "unknown"})


@dataclass(frozen=True, slots=True)
class _RotorCandidate:
    bond_index: int
    axis_atom_a: int
    axis_atom_b: int
    moving_atoms: tuple[int, ...]


def _adjacency(system: AllAtomSystem) -> tuple[tuple[int, ...], ...]:
    rows: list[set[int]] = [set() for _ in range(system.atom_count)]
    for bond in system.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if not (0 <= first < system.atom_count and 0 <= second < system.atom_count):
            raise ValueError("ligand bond references an unknown atom")
        rows[first].add(second)
        rows[second].add(first)
    return tuple(tuple(sorted(row)) for row in rows)


def _path_exists_without_edge(
    adjacency: tuple[tuple[int, ...], ...],
    first: int,
    second: int,
) -> bool:
    if first == second:
        return True
    visited = {first}
    stack = [first]
    while stack:
        node = stack.pop()
        for neighbour in adjacency[node]:
            if (node == first and neighbour == second) or (
                node == second and neighbour == first
            ):
                continue
            if neighbour == second:
                return True
            if neighbour not in visited:
                visited.add(neighbour)
                stack.append(neighbour)
    return False


def _component_without_edge(
    adjacency: tuple[tuple[int, ...], ...],
    start: int,
    first: int,
    second: int,
) -> frozenset[int]:
    visited = {start}
    stack = [start]
    while stack:
        node = stack.pop()
        for neighbour in adjacency[node]:
            if (node == first and neighbour == second) or (
                node == second and neighbour == first
            ):
                continue
            if neighbour not in visited:
                visited.add(neighbour)
                stack.append(neighbour)
    return frozenset(visited)


def ring_bond_pairs(
    ligand: AllAtomSystem,
) -> tuple[tuple[int, int], ...]:
    """Return bonded atom pairs that lie in at least one cycle."""

    adjacency = _adjacency(ligand)
    pairs: list[tuple[int, int]] = []
    for bond in sorted(
        ligand.bonds,
        key=lambda item: (int(item.index), int(item.atom_i), int(item.atom_j)),
    ):
        first, second = int(bond.atom_i), int(bond.atom_j)
        if _path_exists_without_edge(adjacency, first, second):
            pairs.append(tuple(sorted((first, second))))
    return tuple(sorted(set(pairs)))


def _build_candidate(
    ligand: AllAtomSystem,
    adjacency: tuple[tuple[int, ...], ...],
    bond: object,
    heavy_degrees: tuple[int, ...],
) -> _RotorCandidate | None:
    first = int(getattr(bond, "atom_i"))
    second = int(getattr(bond, "atom_j"))
    if first == second:
        return None
    stereo = str(getattr(bond, "stereo", "none") or "").strip().lower()
    if stereo not in _UNDECLARED_BOND_STEREO:
        return None
    if bool(getattr(bond, "aromatic", False)):
        return None
    if not math.isclose(
        float(getattr(bond, "order", 0.0)),
        1.0,
        rel_tol=0.0,
        abs_tol=1.0e-6,
    ):
        return None
    first_atom = ligand.atoms[first]
    second_atom = ligand.atoms[second]
    if first_atom.element.upper() == "H" or second_atom.element.upper() == "H":
        return None
    if heavy_degrees[first] < 2 or heavy_degrees[second] < 2:
        return None
    if _path_exists_without_edge(adjacency, first, second):
        # The bond is part of a ring cycle.
        return None
    first_side = _component_without_edge(adjacency, first, first, second)
    second_side = _component_without_edge(adjacency, second, first, second)
    if len(first_side) < len(second_side):
        moving_side, pivot_endpoint, other_endpoint = first_side, first, second
    elif len(second_side) < len(first_side):
        moving_side, pivot_endpoint, other_endpoint = second_side, second, first
    else:
        first_key = tuple(sorted(first_side))
        second_key = tuple(sorted(second_side))
        if first_key <= second_key:
            moving_side, pivot_endpoint, other_endpoint = first_side, first, second
        else:
            moving_side, pivot_endpoint, other_endpoint = second_side, second, first
    moving_atoms = tuple(
        sorted(index for index in moving_side if index != pivot_endpoint)
    )
    if not moving_atoms:
        return None
    if pivot_endpoint in moving_atoms or other_endpoint in moving_atoms:
        return None
    return _RotorCandidate(
        bond_index=int(getattr(bond, "index")),
        axis_atom_a=int(other_endpoint),
        axis_atom_b=int(pivot_endpoint),
        moving_atoms=moving_atoms,
    )


def detect_ligand_rotors(
    ligand: AllAtomSystem,
) -> tuple[P0TorsionRotor, ...]:
    """Detect deterministic, non-conflicting rotatable bonds as P0 rotors.

    The result is always safe to pass to ``P0RigidTorsionModel``: moving sets
    are non-empty, pairwise disjoint, exclude their own axis atoms, and no
    rotor axis is moved by another rotor.  At most
    ``MAX_P0_REFINEMENT_ROTORS`` rotors are returned.
    """

    if not isinstance(ligand, AllAtomSystem):
        raise TypeError("ligand must be an AllAtomSystem")
    adjacency = _adjacency(ligand)
    heavy_degrees = tuple(
        sum(
            ligand.atoms[neighbour].element.upper() != "H"
            for neighbour in adjacency[index]
        )
        for index in range(ligand.atom_count)
    )
    candidates: list[_RotorCandidate] = []
    for bond in sorted(
        ligand.bonds,
        key=lambda item: (int(item.index), int(item.atom_i), int(item.atom_j)),
    ):
        candidate = _build_candidate(ligand, adjacency, bond, heavy_degrees)
        if candidate is not None:
            candidates.append(candidate)

    selected: list[P0TorsionRotor] = []
    moving_union: set[int] = set()
    axis_union: set[int] = set()
    for candidate in candidates:
        if len(selected) >= MAX_P0_REFINEMENT_ROTORS:
            break
        moving_set = set(candidate.moving_atoms)
        if not moving_set:
            continue
        if moving_set & moving_union:
            continue
        if (
            candidate.axis_atom_a in moving_union
            or candidate.axis_atom_b in moving_union
        ):
            continue
        if moving_set & axis_union:
            continue
        if (
            candidate.axis_atom_a in moving_set
            or candidate.axis_atom_b in moving_set
        ):
            continue
        selected.append(
            P0TorsionRotor(
                axis_atom_a=candidate.axis_atom_a,
                axis_atom_b=candidate.axis_atom_b,
                moving_atoms=candidate.moving_atoms,
            )
        )
        moving_union.update(moving_set)
        axis_union.update((candidate.axis_atom_a, candidate.axis_atom_b))
    return tuple(selected)


def rotors_to_dicts(rotors: Iterable[P0TorsionRotor]) -> list[dict[str, object]]:
    """Serialize detected rotors for pipeline summaries."""

    return [
        {
            "axis_atom_a": int(rotor.axis_atom_a),
            "axis_atom_b": int(rotor.axis_atom_b),
            "moving_atoms": [int(index) for index in rotor.moving_atoms],
        }
        for rotor in rotors
    ]


__all__ = [
    "detect_ligand_rotors",
    "ring_bond_pairs",
    "rotors_to_dicts",
]
