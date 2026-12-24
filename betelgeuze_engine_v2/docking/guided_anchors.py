"""Pure-NumPy deterministic pharmacophore anchors and guided SE(3) seeds.

This module implements the Python side of the frozen Wave 3 native seed
contract.  It intentionally avoids importing torch or the torch-backed guided
placement module so it can be imported and executed with
``sys.modules["torch"] = None``.

A seed is ``[tx, ty, tz, qw, qx, qy, qz]`` with a unit w-first quaternion.  For
ligand atom coordinates ``x`` and the ligand heavy-atom centroid ``c`` the
world coordinate is ``R(q) @ (x - c) + t``.  All outputs remain explicitly
uncalibrated and claim-blocked: ``claim_safe=False``, ``calibrated=False`` and
``scientifically_validated=False``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json
import math
from typing import Any

import numpy as np

from betelgeuze_engine_v2._array_backend import to_numpy
from betelgeuze_engine_v2._numpy_molecular import (
    AllAtomSystem,
    canonical_system_sha256,
)


GUIDED_ANCHORS_SCHEMA_ID = "betelgeuze.engine_v2_guided_anchors/1.0.0"
GUIDED_ANCHOR_POLICY_ID = (
    "betelgeuze.engine_v2_numpy_pharmacophore_seed_anchors/1.0.0"
)
GUIDED_ANCHOR_MODES = (
    "donor_acceptor_hotspot",
    "charge_anchor",
    "hydrophobic_patch",
    "aromatic_plane",
    "shape_complementarity",
)
MULTI_ANCHOR_MODE = "multi_anchor_hotspot"
POCKET_CENTER_FALLBACK_MODE = "pocket_center_fallback"

DONOR_ACCEPTOR_DISTANCE_ANGSTROM = 2.9
CHARGE_ANCHOR_DISTANCE_ANGSTROM = 3.5
HYDROPHOBIC_DISTANCE_ANGSTROM = 3.8
AROMATIC_PLANE_DISTANCE_ANGSTROM = 3.6

MAX_GUIDED_FEATURE_ATOMS = 2_048
MAX_GROUPS_PER_KIND = 32
MAX_MATCHES_PER_MODE = 512
MAX_SEEDS_LIMIT = 64
MAX_ANCHORS_LIMIT = 32

_MODE_WEIGHTS = {
    "donor_acceptor_hotspot": 1.0,
    "charge_anchor": 0.95,
    "hydrophobic_patch": 0.80,
    "aromatic_plane": 0.70,
}
_MODE_IDEAL_DISTANCES = {
    "donor_acceptor_hotspot": DONOR_ACCEPTOR_DISTANCE_ANGSTROM,
    "charge_anchor": CHARGE_ANCHOR_DISTANCE_ANGSTROM,
    "hydrophobic_patch": HYDROPHOBIC_DISTANCE_ANGSTROM,
    "aromatic_plane": AROMATIC_PLANE_DISTANCE_ANGSTROM,
}
_HYDROPHOBIC_ELEMENTS = frozenset({"C", "S", "F", "CL", "BR", "I"})
_POLAR_ELEMENTS = frozenset({"N", "O", "S"})


@dataclass(frozen=True)
class GuidedAnchor:
    """One deterministic ligand-to-receptor anchor match."""

    kind: str
    ligand_atom_indices: tuple[int, ...]
    receptor_atom_indices: tuple[int, ...]
    score: float
    distance: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": str(self.kind),
            "ligand_atom_indices": [
                int(value) for value in self.ligand_atom_indices
            ],
            "receptor_atom_indices": [
                int(value) for value in self.receptor_atom_indices
            ],
            "score": float(self.score),
            "distance": float(self.distance),
        }


@dataclass(frozen=True)
class _FeatureGroup:
    kind: str
    atom_indices: tuple[int, ...]
    centroid: np.ndarray


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("ascii")


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _safe_system_sha256(system: AllAtomSystem, coordinates: np.ndarray) -> str:
    try:
        return str(canonical_system_sha256(system))
    except Exception:
        digest = hashlib.sha256()
        digest.update(
            _canonical_bytes(
                [
                    str(getattr(atom, "element", ""))
                    for atom in system.atoms
                ]
            )
        )
        digest.update(np.ascontiguousarray(coordinates, dtype=np.float64).tobytes())
        return digest.hexdigest()


def _system_coordinates(
    system: AllAtomSystem,
    coordinates: Any | None,
    *,
    name: str,
) -> np.ndarray:
    if coordinates is None:
        raw = getattr(system, "coordinates", None)
    else:
        raw = coordinates
    array = to_numpy(raw, dtype=np.float64)
    if array.ndim == 3:
        if array.shape[0] != 1:
            raise ValueError(f"{name} coordinates must contain one model")
        array = array[0]
    if array.ndim != 2 or array.shape[1] != 3:
        raise ValueError(f"{name} coordinates must have shape [N, 3]")
    if int(array.shape[0]) != int(system.atom_count):
        raise ValueError(
            f"{name} coordinates contain {array.shape[0]} atoms but system has "
            f"{system.atom_count}"
        )
    if not bool(np.isfinite(array).all()):
        raise ValueError(f"{name} coordinates must be finite")
    return np.ascontiguousarray(array, dtype=np.float64)


def _adjacency(system: AllAtomSystem) -> tuple[dict[int, tuple[int, ...]], dict[tuple[int, int], Any]]:
    atom_count = int(system.atom_count)
    rows: dict[int, set[int]] = {index: set() for index in range(atom_count)}
    bonds_by_pair: dict[tuple[int, int], Any] = {}
    for bond in system.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if not (0 <= first < atom_count and 0 <= second < atom_count):
            continue
        if first == second:
            continue
        rows[first].add(second)
        rows[second].add(first)
        bonds_by_pair[tuple(sorted((first, second)))] = bond
    return (
        {index: tuple(sorted(values)) for index, values in rows.items()},
        bonds_by_pair,
    )


def _is_amide_or_sulfonamide_nitrogen(
    system: AllAtomSystem,
    atom_index: int,
    adjacency: Mapping[int, tuple[int, ...]],
    bonds_by_pair: Mapping[tuple[int, int], Any],
) -> bool:
    if str(system.atoms[atom_index].element).upper() != "N":
        return False
    for neighbor in adjacency[atom_index]:
        neighbor_atom = system.atoms[neighbor]
        center_element = str(neighbor_atom.element).upper()
        oxygen_equivalents = 0
        for other in adjacency[neighbor]:
            if other == atom_index:
                continue
            other_atom = system.atoms[other]
            if str(other_atom.element).upper() != "O":
                continue
            bond = bonds_by_pair.get(tuple(sorted((neighbor, other))))
            if bond is None:
                continue
            order = float(getattr(bond, "order", 1.0))
            if math.isclose(order, 2.0, abs_tol=1.0e-6) or (
                center_element == "S"
                and int(getattr(neighbor_atom, "formal_charge", 0)) > 0
                and int(getattr(other_atom, "formal_charge", 0)) < 0
            ):
                oxygen_equivalents += 1
        if center_element == "C" and oxygen_equivalents >= 1:
            return True
        if center_element == "S" and oxygen_equivalents >= 2:
            return True
    return False


def _feature_atom_sets(
    system: AllAtomSystem,
) -> tuple[dict[str, list[int]], dict[str, list[tuple[int, ...]]], dict[int, Any]]:
    adjacency, bonds_by_pair = _adjacency(system)
    atom_count = int(system.atom_count)
    aromatic_atoms: set[int] = set()
    for atom in system.atoms:
        if bool(getattr(atom, "aromatic", False)):
            aromatic_atoms.add(int(atom.index))
    for bond in system.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if not (0 <= first < atom_count and 0 <= second < atom_count):
            continue
        order = float(getattr(bond, "order", 1.0))
        if bool(getattr(bond, "aromatic", False)) or math.isclose(
            order, 1.5, abs_tol=1.0e-6
        ):
            aromatic_atoms.add(first)
            aromatic_atoms.add(second)

    donors: list[int] = []
    acceptors: list[int] = []
    positive: list[int] = []
    negative: list[int] = []
    hydrophobic: list[int] = []
    for atom in system.atoms:
        index = int(atom.index)
        element = str(atom.element).upper()
        charge = int(getattr(atom, "formal_charge", 0))
        attached_hydrogen = any(
            str(system.atoms[neighbor].element).upper() == "H"
            for neighbor in adjacency.get(index, ())
        )
        if element in _POLAR_ELEMENTS and attached_hydrogen:
            donors.append(index)
        if (
            element in _POLAR_ELEMENTS
            and charge <= 0
            and not (
                element == "N"
                and index in aromatic_atoms
                and attached_hydrogen
            )
            and not _is_amide_or_sulfonamide_nitrogen(
                system, index, adjacency, bonds_by_pair
            )
        ):
            acceptors.append(index)
        if charge > 0:
            positive.append(index)
        elif charge < 0:
            negative.append(index)
        if charge == 0 and element in _HYDROPHOBIC_ELEMENTS:
            hydrophobic.append(index)

    def cap(indices: list[int]) -> tuple[int, ...]:
        ordered = sorted(set(int(value) for value in indices))
        return tuple(ordered[:MAX_GUIDED_FEATURE_ATOMS])

    atoms_by_kind = {
        "donor": list(cap(donors)),
        "acceptor": list(cap(acceptors)),
        "positive": list(cap(positive)),
        "negative": list(cap(negative)),
        "hydrophobic": list(cap(hydrophobic)),
        "aromatic": list(cap(sorted(aromatic_atoms))),
    }

    def components(
        allowed: set[int],
        *,
        use_aromatic_bonds_only: bool,
    ) -> list[tuple[int, ...]]:
        remaining = set(allowed)
        result: list[tuple[int, ...]] = []
        while remaining:
            root = min(remaining)
            component = {root}
            frontier = [root]
            while frontier:
                node = frontier.pop()
                neighbors = []
                if use_aromatic_bonds_only:
                    for bond in system.bonds:
                        first = int(bond.atom_i)
                        second = int(bond.atom_j)
                        if first == node:
                            neighbor = second
                        elif second == node:
                            neighbor = first
                        else:
                            continue
                        if neighbor not in remaining:
                            continue
                        if bool(getattr(bond, "aromatic", False)) or math.isclose(
                            float(getattr(bond, "order", 1.0)),
                            1.5,
                            abs_tol=1.0e-6,
                        ):
                            neighbors.append(neighbor)
                else:
                    neighbors = [
                        neighbor
                        for neighbor in adjacency.get(node, ())
                        if neighbor in remaining
                    ]
                for neighbor in sorted(set(neighbors)):
                    if neighbor not in component:
                        component.add(neighbor)
                        frontier.append(neighbor)
            remaining -= component
            result.append(tuple(sorted(component)))
        result.sort(key=lambda group: tuple(group))
        return result

    hydrophobic_groups = components(set(hydrophobic), use_aromatic_bonds_only=False)
    aromatic_systems = [
        group
        for group in components(aromatic_atoms, use_aromatic_bonds_only=True)
        if len(group) >= 3
    ]
    groups_by_kind: dict[str, list[tuple[int, ...]]] = {
        "donor": [(index,) for index in atoms_by_kind["donor"]],
        "acceptor": [(index,) for index in atoms_by_kind["acceptor"]],
        "positive": [(index,) for index in atoms_by_kind["positive"]],
        "negative": [(index,) for index in atoms_by_kind["negative"]],
        "hydrophobic": hydrophobic_groups,
        "aromatic": aromatic_systems,
    }
    return atoms_by_kind, groups_by_kind, adjacency


def _build_feature_groups(
    system: AllAtomSystem,
    coordinates: np.ndarray,
    *,
    pocket_center: np.ndarray | None,
    is_receptor: bool,
) -> dict[str, list[_FeatureGroup]]:
    _, groups_by_kind, _ = _feature_atom_sets(system)
    result: dict[str, list[_FeatureGroup]] = {}
    for kind, groups in groups_by_kind.items():
        feature_groups: list[_FeatureGroup] = []
        for group in groups:
            if not group:
                continue
            centroid = coordinates[list(group)].mean(axis=0)
            if not bool(np.isfinite(centroid).all()):
                continue
            feature_groups.append(
                _FeatureGroup(
                    kind=kind,
                    atom_indices=tuple(int(value) for value in group),
                    centroid=np.asarray(centroid, dtype=np.float64),
                )
            )
        if is_receptor:
            center = (
                pocket_center
                if pocket_center is not None
                else coordinates.mean(axis=0)
            )
            feature_groups.sort(
                key=lambda item: (
                    float(np.linalg.norm(item.centroid - center)),
                    item.atom_indices,
                )
            )
        else:
            feature_groups.sort(key=lambda item: item.atom_indices)
        result[kind] = feature_groups[:MAX_GROUPS_PER_KIND]
    return result


def _rotation_between_vectors(
    source: Any, target: Any
) -> np.ndarray:
    first = np.asarray(source, dtype=np.float64)
    second = np.asarray(target, dtype=np.float64)
    norm_first = float(np.linalg.norm(first))
    norm_second = float(np.linalg.norm(second))
    identity = np.eye(3, dtype=np.float64)
    if (
        not math.isfinite(norm_first)
        or not math.isfinite(norm_second)
        or norm_first <= 1.0e-12
        or norm_second <= 1.0e-12
    ):
        return identity
    a = first / norm_first
    b = second / norm_second
    cross = np.cross(a, b)
    sine = float(np.linalg.norm(cross))
    cosine = float(np.dot(a, b))
    if sine <= 1.0e-12:
        if cosine > 0.0:
            return identity
        basis = np.array([1.0, 0.0, 0.0], dtype=np.float64)
        if abs(float(a[0])) > 0.8:
            basis = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        axis = np.cross(a, basis)
        axis_norm = float(np.linalg.norm(axis))
        if axis_norm <= 1.0e-12:
            return identity
        axis = axis / axis_norm
        return 2.0 * np.outer(axis, axis) - identity
    axis = cross / sine
    skew = np.array(
        [
            [0.0, -axis[2], axis[1]],
            [axis[2], 0.0, -axis[0]],
            [-axis[1], axis[0], 0.0],
        ],
        dtype=np.float64,
    )
    rotation = identity + sine * skew + (1.0 - cosine) * (skew @ skew)
    rotation = np.asarray(rotation, dtype=np.float64)
    if not bool(np.isfinite(rotation).all()):
        return identity
    if float(np.linalg.det(rotation)) < 0.0:
        return identity
    return rotation


def _kabsch_rotation(
    source_points: np.ndarray, target_points: np.ndarray
) -> np.ndarray | None:
    if (
        source_points.shape != target_points.shape
        or source_points.ndim != 2
        or source_points.shape[1] != 3
        or source_points.shape[0] < 3
    ):
        return None
    source_centered = source_points - source_points.mean(axis=0)
    target_centered = target_points - target_points.mean(axis=0)
    covariance = source_centered.T @ target_centered
    try:
        u, singular_values, vh = np.linalg.svd(covariance)
    except np.linalg.LinAlgError:
        return None
    if len(singular_values) < 2 or float(singular_values[1]) <= 1.0e-10:
        return None
    correction = np.eye(3, dtype=np.float64)
    if float(np.linalg.det(vh.T @ u.T)) < 0.0:
        correction[2, 2] = -1.0
    rotation = vh.T @ correction @ u.T
    rotation = np.asarray(rotation, dtype=np.float64)
    if not bool(np.isfinite(rotation).all()):
        return None
    if float(np.linalg.det(rotation)) <= 0.0:
        return None
    return rotation


def _quaternion_to_matrix(quaternion: Sequence[float]) -> np.ndarray:
    w, x, y, z = (float(value) for value in quaternion)
    return np.array(
        [
            [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)],
            [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)],
            [2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)],
        ],
        dtype=np.float64,
    )


def _matrix_to_quaternion(rotation: np.ndarray) -> tuple[float, float, float, float]:
    matrix = np.asarray(rotation, dtype=np.float64)
    trace = float(matrix[0, 0] + matrix[1, 1] + matrix[2, 2])
    if trace > 0.0:
        scale = math.sqrt(trace + 1.0) * 2.0
        w = 0.25 * scale
        x = (matrix[2, 1] - matrix[1, 2]) / scale
        y = (matrix[0, 2] - matrix[2, 0]) / scale
        z = (matrix[1, 0] - matrix[0, 1]) / scale
    elif matrix[0, 0] > matrix[1, 1] and matrix[0, 0] > matrix[2, 2]:
        scale = math.sqrt(
            max(0.0, 1.0 + matrix[0, 0] - matrix[1, 1] - matrix[2, 2])
        ) * 2.0
        w = (matrix[2, 1] - matrix[1, 2]) / scale
        x = 0.25 * scale
        y = (matrix[0, 1] + matrix[1, 0]) / scale
        z = (matrix[0, 2] + matrix[2, 0]) / scale
    elif matrix[1, 1] > matrix[2, 2]:
        scale = math.sqrt(
            max(0.0, 1.0 + matrix[1, 1] - matrix[0, 0] - matrix[2, 2])
        ) * 2.0
        w = (matrix[0, 2] - matrix[2, 0]) / scale
        x = (matrix[0, 1] + matrix[1, 0]) / scale
        y = 0.25 * scale
        z = (matrix[1, 2] + matrix[2, 1]) / scale
    else:
        scale = math.sqrt(
            max(0.0, 1.0 + matrix[2, 2] - matrix[0, 0] - matrix[1, 1])
        ) * 2.0
        w = (matrix[1, 0] - matrix[0, 1]) / scale
        x = (matrix[0, 2] + matrix[2, 0]) / scale
        y = (matrix[1, 2] + matrix[2, 1]) / scale
        z = 0.25 * scale
    values = [float(w), float(x), float(y), float(z)]
    norm = math.sqrt(sum(value * value for value in values))
    if not math.isfinite(norm) or norm <= 1.0e-12:
        return (1.0, 0.0, 0.0, 0.0)
    values = [value / norm for value in values]
    if values[0] < 0.0 or (
        abs(values[0]) <= 1.0e-15
        and next((value for value in values[1:] if abs(value) > 1.0e-15), 0.0) < 0.0
    ):
        values = [-value for value in values]
    return (values[0], values[1], values[2], values[3])


def _seed_from_rotation_translation(
    rotation: np.ndarray, translation: np.ndarray
) -> list[float]:
    quaternion = _matrix_to_quaternion(rotation)
    seed = [
        float(translation[0]),
        float(translation[1]),
        float(translation[2]),
        float(quaternion[0]),
        float(quaternion[1]),
        float(quaternion[2]),
        float(quaternion[3]),
    ]
    if not all(math.isfinite(value) for value in seed):
        return [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    return seed


def _pocket_center_array(
    pocket_center: Any | None,
    *,
    default: np.ndarray,
) -> np.ndarray:
    if pocket_center is None:
        return np.asarray(default, dtype=np.float64)
    try:
        array = to_numpy(pocket_center, dtype=np.float64).reshape(-1)
    except Exception as exc:
        raise ValueError("pocket_center must contain three finite numbers") from exc
    if array.shape != (3,) or not bool(np.isfinite(array).all()):
        raise ValueError("pocket_center must contain three finite numbers")
    return np.ascontiguousarray(array, dtype=np.float64)


def _max_positive_int(value: Any, *, name: str, limit: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return min(int(value), int(limit))


def extract_guided_anchors(
    ligand: AllAtomSystem,
    receptor: AllAtomSystem,
    *,
    ligand_coordinates: Any | None = None,
    receptor_coordinates: Any | None = None,
    pocket_center: Any | None = None,
    pocket_size: Any | None = None,
    max_seeds: int = 4,
    max_anchors: int = 3,
) -> dict[str, Any]:
    """Extract deterministic pharmacophore anchors and bounded SE(3) seeds.

    Anchors are matched between ligand and receptor chemistry/shape features
    (donor/acceptor, formal-charge, hydrophobic patch, aromatic ring system)
    and ranked deterministically by receptor pocket proximity and consistency.
    Seeds apply a proper rotation to ``(ligand_coordinates - ligand_heavy_centroid)``
    and translate the matched anchor centroid into the receptor frame.  When no
    pharmacophore match exists, a pocket-centered identity-orientation fallback
    seed is returned so callers never receive an empty seed list.
    """

    if not hasattr(ligand, "atoms") or not hasattr(receptor, "atoms"):
        raise TypeError("ligand and receptor must be AllAtomSystem values")
    if int(getattr(ligand, "atom_count", 0)) < 1 or int(
        getattr(receptor, "atom_count", 0)
    ) < 1:
        raise ValueError("ligand and receptor must contain at least one atom")
    bounded_max_seeds = _max_positive_int(
        max_seeds, name="max_seeds", limit=MAX_SEEDS_LIMIT
    )
    bounded_max_anchors = _max_positive_int(
        max_anchors, name="max_anchors", limit=MAX_ANCHORS_LIMIT
    )
    ligand_coords = _system_coordinates(
        ligand, ligand_coordinates, name="ligand"
    )
    receptor_coords = _system_coordinates(
        receptor, receptor_coordinates, name="receptor"
    )
    if pocket_size is not None:
        try:
            size_array = to_numpy(pocket_size, dtype=np.float64).reshape(-1)
        except Exception as exc:
            raise ValueError("pocket_size must contain three positive numbers") from exc
        if (
            size_array.shape != (3,)
            or not bool(np.isfinite(size_array).all())
            or bool((size_array <= 0.0).any())
        ):
            raise ValueError("pocket_size must contain three positive numbers")

    ligand_heavy = [
        int(atom.index)
        for atom in ligand.atoms
        if str(atom.element).upper() != "H"
    ]
    if not ligand_heavy:
        ligand_heavy = [int(atom.index) for atom in ligand.atoms]
    ligand_heavy_centroid = np.asarray(
        ligand_coords[ligand_heavy].mean(axis=0), dtype=np.float64
    )
    receptor_heavy = [
        int(atom.index)
        for atom in receptor.atoms
        if str(atom.element).upper() != "H"
    ]
    if not receptor_heavy:
        receptor_heavy = [int(atom.index) for atom in receptor.atoms]
    pocket_center_array = _pocket_center_array(
        pocket_center,
        default=receptor_coords[receptor_heavy].mean(axis=0),
    )

    ligand_groups = _build_feature_groups(
        ligand,
        ligand_coords,
        pocket_center=None,
        is_receptor=False,
    )
    receptor_groups = _build_feature_groups(
        receptor,
        receptor_coords,
        pocket_center=pocket_center_array,
        is_receptor=True,
    )
    available_modes: list[str] = []
    if (
        ligand_groups.get("donor")
        and receptor_groups.get("acceptor")
    ) or (
        ligand_groups.get("acceptor")
        and receptor_groups.get("donor")
    ):
        available_modes.append("donor_acceptor_hotspot")
    if (
        ligand_groups.get("positive")
        and receptor_groups.get("negative")
    ) or (
        ligand_groups.get("negative")
        and receptor_groups.get("positive")
    ):
        available_modes.append("charge_anchor")
    if ligand_groups.get("hydrophobic") and receptor_groups.get("hydrophobic"):
        available_modes.append("hydrophobic_patch")
    if ligand_groups.get("aromatic") and receptor_groups.get("aromatic"):
        available_modes.append("aromatic_plane")

    mode_pairs = (
        ("donor_acceptor_hotspot", "donor", "acceptor"),
        ("donor_acceptor_hotspot", "acceptor", "donor"),
        ("charge_anchor", "positive", "negative"),
        ("charge_anchor", "negative", "positive"),
        ("hydrophobic_patch", "hydrophobic", "hydrophobic"),
        ("aromatic_plane", "aromatic", "aromatic"),
    )
    candidates: list[tuple[int, GuidedAnchor]] = []
    for lane_index, (mode, ligand_kind, receptor_kind) in enumerate(mode_pairs):
        ligand_matches = ligand_groups.get(ligand_kind, [])
        receptor_matches = receptor_groups.get(receptor_kind, [])
        if not ligand_matches or not receptor_matches:
            continue
        lane_candidates: list[GuidedAnchor] = []
        for ligand_group in ligand_matches:
            for receptor_group in receptor_matches:
                observed_distance = float(
                    np.linalg.norm(ligand_group.centroid - receptor_group.centroid)
                )
                pocket_distance = float(
                    np.linalg.norm(receptor_group.centroid - pocket_center_array)
                )
                size_penalty = 0.002 * (
                    len(ligand_group.atom_indices)
                    + len(receptor_group.atom_indices)
                    - 2
                )
                score = (
                    _MODE_WEIGHTS[mode] / (1.0 + 0.1 * pocket_distance)
                    + 1.0 / (10.0 + observed_distance)
                    - size_penalty
                )
                if not math.isfinite(score):
                    continue
                anchor = GuidedAnchor(
                    kind=mode,
                    ligand_atom_indices=tuple(ligand_group.atom_indices),
                    receptor_atom_indices=tuple(receptor_group.atom_indices),
                    score=float(max(1.0e-6, score)),
                    distance=float(max(0.0, observed_distance)),
                )
                lane_candidates.append(anchor)
        lane_candidates.sort(
            key=lambda item: (
                -item.score,
                item.ligand_atom_indices,
                item.receptor_atom_indices,
            )
        )
        for anchor in lane_candidates[:MAX_MATCHES_PER_MODE]:
            candidates.append((lane_index, anchor))
    candidates.sort(
        key=lambda item: (
            -item[1].score,
            item[0],
            item[1].ligand_atom_indices,
            item[1].receptor_atom_indices,
        )
    )

    selected_anchors: list[GuidedAnchor] = []
    seen_anchor_keys: set[tuple[Any, ...]] = set()
    used_ligand_atoms: set[int] = set()
    for _, anchor in candidates:
        if len(selected_anchors) >= bounded_max_anchors:
            break
        identity = (
            anchor.kind,
            anchor.ligand_atom_indices,
            anchor.receptor_atom_indices,
        )
        if identity in seen_anchor_keys:
            continue
        if any(
            int(index) in used_ligand_atoms
            for index in anchor.ligand_atom_indices
        ):
            continue
        seen_anchor_keys.add(identity)
        selected_anchors.append(anchor)
        used_ligand_atoms.update(int(index) for index in anchor.ligand_atom_indices)
    if len(selected_anchors) < bounded_max_anchors:
        for _, anchor in candidates:
            if len(selected_anchors) >= bounded_max_anchors:
                break
            identity = (
                anchor.kind,
                anchor.ligand_atom_indices,
                anchor.receptor_atom_indices,
            )
            if identity in seen_anchor_keys:
                continue
            seen_anchor_keys.add(identity)
            selected_anchors.append(anchor)

    fallback_used = False
    if selected_anchors:
        mode = MULTI_ANCHOR_MODE
    else:
        fallback_used = True
        mode = POCKET_CENTER_FALLBACK_MODE
        receptor_order = sorted(
            receptor_heavy,
            key=lambda index: (
                float(np.linalg.norm(receptor_coords[index] - pocket_center_array)),
                index,
            ),
        )
        fallback_ligand_indices = tuple(
            ligand_heavy[: min(len(ligand_heavy), 64)]
        )
        fallback_receptor_indices = tuple(
            sorted(receptor_order[: min(len(receptor_order), 8)])
        )
        fallback_distance = float(
            np.linalg.norm(ligand_heavy_centroid - pocket_center_array)
        )
        selected_anchors = [
            GuidedAnchor(
                kind="shape_complementarity",
                ligand_atom_indices=fallback_ligand_indices,
                receptor_atom_indices=fallback_receptor_indices,
                score=0.1,
                distance=float(max(0.0, fallback_distance)),
            )
        ]

    seeds: list[list[float]] = []

    def add_seed(rotation: np.ndarray, translation: np.ndarray) -> None:
        if len(seeds) >= bounded_max_seeds:
            return
        seed = _seed_from_rotation_translation(rotation, translation)
        if seed not in seeds:
            seeds.append(seed)

    if not fallback_used:
        identity = np.eye(3, dtype=np.float64)
        anchor_centroids: list[tuple[np.ndarray, np.ndarray]] = []
        for anchor in selected_anchors:
            ligand_points = ligand_coords[list(anchor.ligand_atom_indices)]
            receptor_points = receptor_coords[list(anchor.receptor_atom_indices)]
            ligand_centroid = ligand_points.mean(axis=0)
            receptor_centroid = receptor_points.mean(axis=0)
            anchor_centroids.append((ligand_centroid, receptor_centroid))
        for ligand_centroid, receptor_centroid in anchor_centroids:
            if len(seeds) >= bounded_max_seeds:
                break
            rotation = _rotation_between_vectors(
                ligand_centroid - ligand_heavy_centroid,
                receptor_centroid - pocket_center_array,
            )
            if rotation is None:
                rotation = identity
            translation = receptor_centroid - rotation @ (
                ligand_centroid - ligand_heavy_centroid
            )
            add_seed(rotation, translation)

        for first, second in (
            (0, 1),
            (0, 2),
            (1, 2),
        ):
            if len(seeds) >= bounded_max_seeds:
                break
            if second >= len(anchor_centroids):
                continue
            ligand_centroid_a, receptor_centroid_a = anchor_centroids[first]
            ligand_centroid_b, receptor_centroid_b = anchor_centroids[second]
            rotation = _rotation_between_vectors(
                ligand_centroid_b - ligand_centroid_a,
                receptor_centroid_b - receptor_centroid_a,
            )
            ligand_midpoint = 0.5 * (ligand_centroid_a + ligand_centroid_b)
            receptor_midpoint = 0.5 * (receptor_centroid_a + receptor_centroid_b)
            translation = receptor_midpoint - rotation @ (
                ligand_midpoint - ligand_heavy_centroid
            )
            add_seed(rotation, translation)

        if len(anchor_centroids) >= 3 and len(seeds) < bounded_max_seeds:
            ligand_points = np.asarray(
                [item[0] for item in anchor_centroids[:3]], dtype=np.float64
            )
            receptor_points = np.asarray(
                [item[1] for item in anchor_centroids[:3]], dtype=np.float64
            )
            rotation = _kabsch_rotation(ligand_points, receptor_points)
            if rotation is not None:
                ligand_center = ligand_points.mean(axis=0)
                receptor_center = receptor_points.mean(axis=0)
                translation = receptor_center - rotation @ (
                    ligand_center - ligand_heavy_centroid
                )
                add_seed(rotation, translation)
        if not seeds:
            add_seed(identity, pocket_center_array)
    else:
        add_seed(np.eye(3, dtype=np.float64), pocket_center_array)
    if not seeds:
        seeds.append(
            [
                float(pocket_center_array[0]),
                float(pocket_center_array[1]),
                float(pocket_center_array[2]),
                1.0,
                0.0,
                0.0,
                0.0,
            ]
        )
    seeds = seeds[:bounded_max_seeds]
    selected_anchors = selected_anchors[:bounded_max_anchors]

    anchors_payload = [anchor.to_dict() for anchor in selected_anchors]
    ligand_sha = _safe_system_sha256(ligand, ligand_coords)
    receptor_sha = _safe_system_sha256(receptor, receptor_coords)
    payload: dict[str, Any] = {
        "schema_id": GUIDED_ANCHORS_SCHEMA_ID,
        "policy_id": GUIDED_ANCHOR_POLICY_ID,
        "mode": mode,
        "fallback_used": bool(fallback_used),
        "available_modes": available_modes
        or ["shape_complementarity"],
        "max_seeds": int(bounded_max_seeds),
        "max_anchors": int(bounded_max_anchors),
        "seed_count": len(seeds),
        "seeds": [
            [float(value) for value in seed]
            for seed in seeds
        ],
        "anchor_count": len(anchors_payload),
        "anchors": anchors_payload,
        "ligand_atom_count": int(ligand.atom_count),
        "receptor_atom_count": int(receptor.atom_count),
        "ligand_heavy_atom_count": len(ligand_heavy),
        "ligand_heavy_centroid": [
            float(value) for value in ligand_heavy_centroid
        ],
        "pocket_center": [float(value) for value in pocket_center_array],
        "pocket_size": (
            None
            if pocket_size is None
            else [float(value) for value in size_array]
        ),
        "ligand_system_sha256": ligand_sha,
        "receptor_system_sha256": receptor_sha,
        "anchor_fingerprint_sha256": _sha256(anchors_payload),
        "seed_fingerprint_sha256": _sha256(
            [[float(value) for value in seed] for seed in seeds]
        ),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }
    payload["fingerprint_sha256"] = _sha256(payload)
    return payload


def build_guided_seed_payload(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Alias helper building the frozen guided-seed payload."""

    return extract_guided_anchors(*args, **kwargs)


def guided_seed_tuples(
    payload_or_seeds: Mapping[str, Any] | Sequence[Sequence[Any]],
) -> list[tuple[float, float, float, float, float, float, float]]:
    """Validate and return seeds as seven-float tuples (unit quaternion)."""

    if isinstance(payload_or_seeds, Mapping):
        seeds = payload_or_seeds.get("seeds")
    else:
        seeds = payload_or_seeds
    if not isinstance(seeds, Sequence) or isinstance(seeds, (str, bytes)):
        raise ValueError("guided seed payload must contain a seeds sequence")
    result: list[tuple[float, float, float, float, float, float, float]] = []
    for seed in seeds:
        if not isinstance(seed, Sequence) or isinstance(seed, (str, bytes)):
            raise ValueError("each guided seed must be a seven-value sequence")
        if len(seed) != 7:
            raise ValueError("each guided seed must contain 7 values")
        try:
            values = tuple(float(value) for value in seed)
        except (TypeError, ValueError) as exc:
            raise ValueError("guided seed values must be numeric") from exc
        if not all(math.isfinite(value) for value in values):
            raise ValueError("guided seed values must be finite")
        quaternion_norm = math.sqrt(
            sum(value * value for value in values[3:])
        )
        if not math.isclose(quaternion_norm, 1.0, rel_tol=0.0, abs_tol=1.0e-6):
            raise ValueError("guided seed quaternion must be unit length")
        result.append(values)
    return result


__all__ = [
    "AROMATIC_PLANE_DISTANCE_ANGSTROM",
    "CHARGE_ANCHOR_DISTANCE_ANGSTROM",
    "DONOR_ACCEPTOR_DISTANCE_ANGSTROM",
    "GUIDED_ANCHOR_MODES",
    "GUIDED_ANCHORS_SCHEMA_ID",
    "GUIDED_ANCHOR_POLICY_ID",
    "GuidedAnchor",
    "HYDROPHOBIC_DISTANCE_ANGSTROM",
    "MAX_ANCHORS_LIMIT",
    "MAX_SEEDS_LIMIT",
    "MULTI_ANCHOR_MODE",
    "POCKET_CENTER_FALLBACK_MODE",
    "build_guided_seed_payload",
    "extract_guided_anchors",
    "guided_seed_tuples",
]
