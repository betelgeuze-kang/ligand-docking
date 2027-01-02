"""Deterministic, explicitly unvalidated docking protonation helpers.

The functions in this module add explicit polar hydrogens and assign complete
partial charges for receptor/ligand systems used by the docking preparation
pipeline.  Every operation is deterministic and pure (inputs are never
mutated), but none of it is a chemistry validation claim:

* receptor polar-H geometry is an unvalidated geometric proxy;
* ligand hydrogens prefer optional RDKit ``AddHs`` and otherwise use a
  conservative polar valence-deficit fallback;
* partial charges are either an unvalidated amino-acid polar table, optional
  RDKit Gasteiger charges, or an unvalidated polar-proxy fallback.

All returned metadata keeps ``chemically_validated=False``,
``scientifically_validated=False`` and ``claim_safe=False``.
"""

from __future__ import annotations

from dataclasses import replace
import hashlib
import importlib
import json
import math
import os
from typing import Any, Mapping, Sequence

import numpy as np

from betelgeuze_engine_v2._numpy_molecular import (
    AllAtomSystem,
    Atom,
    Bond,
    Residue,
    molecular_types_for,
    require_valid_all_atom_system,
)
from betelgeuze_engine_v2._array_backend import (
    array_like,
    clone_like,
    is_torch_tensor,
    to_numpy,
)

RECEPTOR_H_METHOD_ID = "unvalidated_protonation_receptor_polar_h/1.0.0"
LIGAND_RDKIT_ADD_H_METHOD_BASE_ID = "rdkit_addhs_explicit_h"
LIGAND_FALLBACK_H_METHOD_ID = "polar_valence_fallback_h/1.0.0"
EXISTING_H_METHOD_ID = "existing_explicit_h_preserved"
RECEPTOR_CHARGE_METHOD_ID = "unvalidated_amino_acid_polar_table/1.0.0"
LIGAND_RDKIT_GASTEIGER_METHOD_BASE_ID = "rdkit_gasteiger_12_iter_conserved"
LIGAND_FALLBACK_CHARGE_METHOD_ID = "unvalidated_polar_proxy_charges/1.0.0"
RDKIT_GASTEIGER_ITERATIONS = 12

_NON_VALIDATION_FLAGS = {
    "chemically_validated": False,
    "scientifically_validated": False,
    "claim_safe": False,
}

_STANDARD_AMINO_ACIDS = frozenset(
    {
        "ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS",
        "ILE", "LEU", "LYS", "MET", "PHE", "PRO", "SER", "THR", "TRP",
        "TYR", "VAL",
        # Common protonation / disulfide residue aliases.
        "HID", "HIE", "HIP", "CYX", "CYM", "ASH", "GLH", "LYN",
    }
)
_HISTIDINE_VARIANTS = frozenset({"HIS", "HID", "HIE", "HIP"})
_POLAR_DONOR_ELEMENTS = frozenset({"N", "O", "S"})
_HYDROGEN_ELEMENTS = frozenset({"H", "D"})
_COVALENT_RADII_ANGSTROM = {
    "H": 0.31,
    "B": 0.84,
    "C": 0.76,
    "N": 0.71,
    "O": 0.66,
    "F": 0.57,
    "P": 1.07,
    "S": 1.05,
    "Cl": 1.02,
    "Se": 1.20,
    "Br": 1.20,
    "I": 1.39,
}
_DEFAULT_COVALENT_RADIUS = 1.50

# Conventional sidechain polar sites: residue -> (atom name, H count, base names).
_SIDECHAIN_POLAR_SITES: dict[str, tuple[tuple[str, int, tuple[str, ...]], ...]] = {
    "SER": (("OG", 1, ("HG",)),),
    "THR": (("OG1", 1, ("HG1",)),),
    "TYR": (("OH", 1, ("HH",)),),
    "TRP": (("NE1", 1, ("HE1",)),),
    "ASN": (("ND2", 2, ("HD21", "HD22")),),
    "GLN": (("NE2", 2, ("HE21", "HE22")),),
    "LYS": (("NZ", 3, ("HZ1", "HZ2", "HZ3")),),
    "ARG": (
        ("NE", 1, ("HE",)),
        ("NH1", 2, ("HH11", "HH12")),
        ("NH2", 2, ("HH21", "HH22")),
    ),
    "CYS": (("SG", 1, ("HG",)),),
    "ASH": (("OD2", 1, ("HD2",)),),
    "GLH": (("OE2", 1, ("HE2",)),),
}

_BACKBONE_CHARGES = {
    "N": -0.42,
    "H": 0.27,
    "HN": 0.27,
    "C": 0.60,
    "O": -0.57,
    "OXT": -0.57,
}
_SIDECHAIN_CHARGES: dict[str, dict[str, float]] = {
    "SER": {"OG": -0.40, "HG": 0.30},
    "THR": {"OG1": -0.40, "HG1": 0.30},
    "TYR": {"OH": -0.40, "HH": 0.30},
    "TRP": {"NE1": -0.25, "HE1": 0.30},
    "ASN": {"OD1": -0.50, "ND2": -0.30, "HD21": 0.30, "HD22": 0.30},
    "GLN": {"OE1": -0.50, "NE2": -0.30, "HE21": 0.30, "HE22": 0.30},
    "LYS": {"NZ": 0.80, "HZ1": 0.30, "HZ2": 0.30, "HZ3": 0.30},
    "ARG": {
        "NE": 0.20,
        "HE": 0.30,
        "NH1": 0.40,
        "NH2": 0.40,
        "HH11": 0.30,
        "HH12": 0.30,
        "HH21": 0.30,
        "HH22": 0.30,
    },
    "ASP": {"OD1": -0.60, "OD2": -0.60},
    "GLU": {"OE1": -0.60, "OE2": -0.60},
    "CYS": {"SG": -0.25, "HG": 0.30},
    "CYX": {"SG": -0.15},
    "CYM": {"SG": -0.50},
    "HIS": {"ND1": -0.30, "NE2": -0.35, "HD1": 0.30},
    "HID": {"ND1": -0.30, "NE2": -0.35, "HD1": 0.30},
    "HIE": {"ND1": -0.35, "NE2": -0.30, "HE2": 0.30},
    "HIP": {"ND1": -0.20, "NE2": -0.20, "HD1": 0.30, "HE2": 0.30},
    "ASH": {"OD1": -0.50, "OD2": -0.40, "HD2": 0.30},
    "GLH": {"OE1": -0.50, "OE2": -0.40, "HE2": 0.30},
}
_RECEPTOR_FALLBACK_BASE_CHARGE = {
    "C": 0.0,
    "N": -0.10,
    "O": -0.20,
    "S": -0.04,
    "P": 0.10,
    "F": -0.05,
    "Cl": -0.05,
    "Br": -0.05,
    "I": -0.05,
}
_LIGAND_FALLBACK_BASE_CHARGE = {
    "C": 0.0,
    "N": -0.45,
    "O": -0.50,
    "S": -0.20,
    "P": 0.10,
    "F": -0.05,
    "Cl": -0.05,
    "Br": -0.05,
    "I": -0.05,
}


def _canonical_sha256(value: object) -> str:
    encoded = json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def _as_vector3(value: Any, *, label: str) -> tuple[float, float, float]:
    if is_torch_tensor(value):
        flat = to_numpy(value, dtype=np.float64).reshape(-1)
        if flat.size != 3:
            raise ValueError(f"{label} must contain exactly three coordinates")
        values = tuple(float(item) for item in flat.tolist())
    else:
        if isinstance(value, (str, bytes)):
            raise TypeError(f"{label} must be a sequence of three numbers")
        try:
            items = list(value)
        except TypeError as exc:
            raise TypeError(f"{label} must be a sequence of three numbers") from exc
        if len(items) != 3:
            raise ValueError(f"{label} must contain exactly three coordinates")
        values = tuple(float(item) for item in items)
    if not all(math.isfinite(item) for item in values):
        raise ValueError(f"{label} coordinates must be finite")
    return values  # type: ignore[return-value]


def _coordinates_array(system: AllAtomSystem) -> list[tuple[float, float, float]]:
    if int(system.coordinates.ndim) != 3 or tuple(system.coordinates.shape)[-1] != 3:
        raise ValueError("system coordinates must have shape [M, N, 3]")
    if int(system.coordinates.shape[1]) != system.atom_count:
        raise ValueError("system coordinate atom count does not match topology")
    coords0 = to_numpy(system.coordinates[0], dtype=np.float64)
    if not bool(np.isfinite(coords0).all()):
        raise ValueError("system coordinates must be finite")
    return [tuple(row) for row in coords0.tolist()]


def _coordinates_with_appended(
    system: AllAtomSystem,
    new_xyz: Sequence[tuple[float, float, float]],
) -> Any:
    old = to_numpy(system.coordinates, dtype=np.float64).copy(order="C")
    if not new_xyz:
        return array_like(old, system.coordinates)
    added = np.asarray(new_xyz, dtype=np.float64)
    if not bool(np.isfinite(added).all()):
        raise ValueError("new atom coordinates must be finite")
    expanded = np.broadcast_to(added[None, :, :], (old.shape[0], added.shape[0], 3))
    return array_like(np.concatenate((old, expanded), axis=1), system.coordinates)



_PREP_ENV_VARS = (
    "BETELGEUZE_DISABLE_RUST_PREP_PROTONATION",
    "BETELGEUZE_DISABLE_RUST_PREP",
    "BETELGEUZE_DISABLE_RUST",
)
_PAIRWISE_DISTANCE_NATIVE_MAX_ATOMS = 2048


def _prep_native_module(*function_names: str) -> Any | None:
    for env_name in _PREP_ENV_VARS:
        value = str(os.environ.get(env_name, "")).strip().lower()
        if value in {"1", "true", "yes", "on"}:
            return None
    try:
        package = importlib.import_module("betelgeuze_engine_v2_native")
    except Exception:
        return None
    module = getattr(package, "betelgeuze_engine_v2_native", package)
    for candidate in (module, package):
        if all(callable(getattr(candidate, name, None)) for name in function_names):
            return candidate
    return None


def _pairwise_distance_matrix(coordinates: Sequence[Any]) -> np.ndarray | None:
    native = _prep_native_module("prep_pairwise_distance_matrix")
    if native is None:
        return None
    try:
        values = np.ascontiguousarray(
            np.asarray(coordinates, dtype=np.float64)
        )
        if values.ndim != 2 or values.shape[1] != 3:
            return None
        if int(values.shape[0]) > _PAIRWISE_DISTANCE_NATIVE_MAX_ATOMS:
            # Avoid an all-atom N x N allocation for large receptors; callers
            # fall back to their local distance paths when no matrix is given.
            return None
        return np.asarray(
            native.prep_pairwise_distance_matrix(values),
            dtype=np.float64,
        )
    except Exception:
        return None


def _sub(
    first: tuple[float, float, float],
    second: tuple[float, float, float],
) -> tuple[float, float, float]:
    return (
        first[0] - second[0],
        first[1] - second[1],
        first[2] - second[2],
    )


def _add_scaled(
    origin: tuple[float, float, float],
    direction: tuple[float, float, float],
    scale: float,
) -> tuple[float, float, float]:
    return (
        origin[0] + direction[0] * scale,
        origin[1] + direction[1] * scale,
        origin[2] + direction[2] * scale,
    )


def _distance(
    first: tuple[float, float, float],
    second: tuple[float, float, float],
) -> float:
    return math.dist(first, second)


def _normalize(
    vector: tuple[float, float, float],
) -> tuple[float, float, float] | None:
    length = math.sqrt(vector[0] ** 2 + vector[1] ** 2 + vector[2] ** 2)
    if length <= 1.0e-12 or not math.isfinite(length):
        return None
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _cross(
    first: tuple[float, float, float],
    second: tuple[float, float, float],
) -> tuple[float, float, float]:
    return (
        first[1] * second[2] - first[2] * second[1],
        first[2] * second[0] - first[0] * second[2],
        first[0] * second[1] - first[1] * second[0],
    )


def _orthogonal_unit(
    unit: tuple[float, float, float],
) -> tuple[float, float, float]:
    axis_index = min(range(3), key=lambda index: (abs(unit[index]), index))
    reference = tuple(
        1.0 if index == axis_index else 0.0 for index in range(3)
    )
    perpendicular = _normalize(_cross(unit, reference))
    if perpendicular is not None:
        return perpendicular
    fallback = _normalize(_cross(unit, (0.0, 1.0, 0.0)))
    if fallback is not None:
        return fallback
    return (1.0, 0.0, 0.0)


def _placement_directions(
    donor_position: tuple[float, float, float],
    neighbor_positions: Sequence[tuple[float, float, float]],
    count: int,
) -> list[tuple[float, float, float]]:
    """Return deterministic unit H directions around a donor heavy atom."""

    if count <= 0:
        return []
    sum_vector = (0.0, 0.0, 0.0)
    for neighbor in neighbor_positions:
        unit = _normalize(_sub(neighbor, donor_position))
        if unit is None:
            continue
        sum_vector = (
            sum_vector[0] + unit[0],
            sum_vector[1] + unit[1],
            sum_vector[2] + unit[2],
        )
    base = _normalize(
        (-sum_vector[0], -sum_vector[1], -sum_vector[2])
    )
    if base is None:
        # Degenerate / no-neighbor fallback: deterministic axis.
        if neighbor_positions:
            first = _normalize(
                _sub(neighbor_positions[0], donor_position)
            )
            if first is not None:
                base = (-first[0], -first[1], -first[2])
        if base is None:
            base = (0.0, 0.0, 1.0)
    if count == 1:
        return [base]

    perp_one = _orthogonal_unit(base)
    perp_two = _normalize(_cross(base, perp_one))
    if perp_two is None:
        perp_two = (0.0, 1.0, 0.0)
    # count == 2 is trigonal planar (120 deg H-H / heavy-H); count == 3 is
    # tetrahedral around the opposite-neighbor axis.  Larger counts reuse the
    # tetrahedral cone for determinism.
    theta = math.radians(60.0 if count == 2 else 70.5287793655)
    cos_theta = math.cos(theta)
    sin_theta = math.sin(theta)
    directions: list[tuple[float, float, float]] = []
    for index in range(count):
        azimuth = 2.0 * math.pi * index / count
        if count == 2:
            azimuth = math.pi * index
        cos_az = math.cos(azimuth)
        sin_az = math.sin(azimuth)
        direction = _normalize(
            (
                base[0] * cos_theta
                + perp_one[0] * sin_theta * cos_az
                + perp_two[0] * sin_theta * sin_az,
                base[1] * cos_theta
                + perp_one[1] * sin_theta * cos_az
                + perp_two[1] * sin_theta * sin_az,
                base[2] * cos_theta
                + perp_one[2] * sin_theta * cos_az
                + perp_two[2] * sin_theta * sin_az,
            )
        )
        if direction is None:
            direction = base
        directions.append(direction)
    return directions


def _unique_atom_name(existing: set[str], base: str) -> str:
    if base not in existing:
        existing.add(base)
        return base
    suffix = 1
    while f"{base}{suffix}" in existing:
        suffix += 1
    name = f"{base}{suffix}"
    existing.add(name)
    return name


def _covalent_threshold(first_element: str, second_element: str) -> float:
    first_radius = _COVALENT_RADII_ANGSTROM.get(
        first_element, _DEFAULT_COVALENT_RADIUS
    )
    second_radius = _COVALENT_RADII_ANGSTROM.get(
        second_element, _DEFAULT_COVALENT_RADIUS
    )
    return min(
        2.60,
        max(0.40, 1.25 * (first_radius + second_radius)),
    )


def _bond_adjacency(system: AllAtomSystem) -> list[set[int]]:
    adjacency: list[set[int]] = [set() for _ in range(system.atom_count)]
    for bond in system.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if not (
            0 <= first < system.atom_count
            and 0 <= second < system.atom_count
        ):
            raise ValueError("bond references an unknown atom")
        if first == second:
            raise ValueError("bond connects an atom to itself")
        adjacency[first].add(second)
        adjacency[second].add(first)
    return adjacency


def _collect_donor_h_pairs(
    system: AllAtomSystem,
    coordinates: Sequence[tuple[float, float, float]],
    extra_pairs: Sequence[tuple[int, int]] = (),
    distance_matrix: np.ndarray | None = None,
) -> list[list[int]]:
    """Collect (polar heavy, H) pairs from bonds plus short-distance fallback."""

    pairs: set[tuple[int, int]] = set()
    bonded_hydrogens: set[int] = set()
    adjacency = _bond_adjacency(system)
    for index, atom in enumerate(system.atoms):
        if atom.element not in _HYDROGEN_ELEMENTS:
            continue
        for neighbor in adjacency[index]:
            if system.atoms[neighbor].element in _POLAR_DONOR_ELEMENTS:
                pair = (neighbor, index)
                pairs.add(pair)
                bonded_hydrogens.add(index)
                break
    for donor, hydrogen in extra_pairs:
        donor_index = int(donor)
        hydrogen_index = int(hydrogen)
        if (
            0 <= donor_index < system.atom_count
            and 0 <= hydrogen_index < system.atom_count
            and system.atoms[donor_index].element in _POLAR_DONOR_ELEMENTS
            and system.atoms[hydrogen_index].element in _HYDROGEN_ELEMENTS
        ):
            pairs.add((donor_index, hydrogen_index))
            bonded_hydrogens.add(hydrogen_index)

    # Existing explicit-H structures sometimes have no CONECT records.  Use
    # a local nearest-heavy distance rule in the same residue to recover them.
    if distance_matrix is None:
        distance_matrix = _pairwise_distance_matrix(coordinates)
    for index, atom in enumerate(system.atoms):
        if atom.element not in _HYDROGEN_ELEMENTS or index in bonded_hydrogens:
            continue
        residue = system.residues[int(atom.residue_index)]
        best: tuple[float, int] | None = None
        for other in residue.atom_indices:
            other_index = int(other)
            if other_index == index:
                continue
            other_atom = system.atoms[other_index]
            if other_atom.element in _HYDROGEN_ELEMENTS:
                continue
            distance = (
                float(distance_matrix[index, other_index])
                if distance_matrix is not None
                else _distance(
                    coordinates[index], coordinates[other_index]
                )
            )
            if distance <= 1.45 and (best is None or distance < best[0]):
                best = (distance, other_index)
        if best is not None and system.atoms[best[1]].element in _POLAR_DONOR_ELEMENTS:
            pairs.add((best[1], index))
    return [[donor, hydrogen] for donor, hydrogen in sorted(pairs)]


def _derive_system(
    system: AllAtomSystem,
    *,
    atoms: Sequence[Atom] | None = None,
    bonds: Sequence[Bond] | None = None,
    residues: Sequence[Residue] | None = None,
    coordinates: Any | None = None,
    updates: Mapping[str, Any],
    operation: str,
) -> AllAtomSystem:
    metadata = {**dict(system.metadata), **dict(updates)}
    provenance_metadata = {
        **dict(system.provenance.metadata),
        **dict(updates),
    }
    updated = replace(
        system,
        atoms=system.atoms if atoms is None else tuple(atoms),
        bonds=system.bonds if bonds is None else tuple(bonds),
        residues=(
            system.residues if residues is None else tuple(residues)
        ),
        chains=system.chains,
        coordinates=(
            clone_like(system.coordinates)
            if coordinates is None
            else coordinates
        ),
        provenance=replace(
            system.provenance,
            operations=(*system.provenance.operations, operation),
            transformation_chain_verified=False,
            chemistry_validated=False,
            scientifically_validated=False,
            product_qualified=False,
            metadata=provenance_metadata,
        ),
        metadata=metadata,
    )
    require_valid_all_atom_system(updated)
    return updated


def _renumbered_bonds(bonds: Sequence[Bond]) -> list[Bond]:
    renumbered: list[Bond] = []
    for index, bond in enumerate(bonds):
        if (
            int(bond.atom_i) >= int(bond.atom_j)
            or int(bond.atom_i) < 0
        ):
            raise ValueError("bond endpoints must satisfy atom_i < atom_j")
        if bond.index == index:
            renumbered.append(bond)
        else:
            renumbered.append(
                type(bond)(
                    index=index,
                    atom_i=bond.atom_i,
                    atom_j=bond.atom_j,
                    order=bond.order,
                    aromatic=bond.aromatic,
                    stereo=bond.stereo,
                    source=bond.source,
                    metadata=bond.metadata,
                )
            )
    return renumbered


def _new_h_bond(
    *,
    index: int,
    donor_index: int,
    hydrogen_index: int,
    source: str,
    method_id: str,
    bond_cls: Any = Bond,
) -> Bond:
    first, second = sorted((int(donor_index), int(hydrogen_index)))
    return bond_cls(
        index=index,
        atom_i=first,
        atom_j=second,
        order=1.0,
        aromatic=False,
        stereo="none",
        source=source,
        metadata={
            "protonation_method_id": method_id,
            "scientifically_validated": False,
            "chemically_validated": False,
            "claim_safe": False,
        },
    )


def _new_h_atom(
    *,
    index: int,
    name: str,
    residue_index: int,
    parent_index: int,
    source: str,
    method_id: str,
    atom_cls: Any = Atom,
) -> Atom:
    return atom_cls(
        index=index,
        name=name,
        element="H",
        atomic_number=1,
        residue_index=int(residue_index),
        formal_charge=0,
        partial_charge_e=None,
        metadata={
            "source": source,
            "protonation_method_id": method_id,
            "parent_atom_index": int(parent_index),
            "scientifically_validated": False,
            "chemically_validated": False,
            "claim_safe": False,
        },
    )


def _residue_name_map(
    system: AllAtomSystem,
    residue: Residue,
) -> dict[str, int]:
    names: dict[str, int] = {}
    for atom_index in residue.atom_indices:
        atom = system.atoms[int(atom_index)]
        names.setdefault(atom.name, int(atom_index))
    return names


def _residue_cached_name_maps(
    system: AllAtomSystem,
) -> list[dict[str, int]]:
    maps: list[dict[str, int]] = []
    for residue in system.residues:
        maps.append(_residue_name_map(system, residue))
    return maps


def _receptor_heavy_neighbors(
    system: AllAtomSystem,
    coordinates: Sequence[tuple[float, float, float]],
    adjacency: Sequence[set[int]],
    residue: Residue,
    atom_index: int,
    distance_matrix: np.ndarray | None = None,
) -> list[int]:
    donor_atom = system.atoms[atom_index]
    if distance_matrix is None:
        distance_matrix = _pairwise_distance_matrix(coordinates)
    neighbors: set[int] = set()
    for neighbor in adjacency[atom_index]:
        if system.atoms[neighbor].element not in _HYDROGEN_ELEMENTS:
            neighbors.add(neighbor)
    for other in residue.atom_indices:
        other_index = int(other)
        if other_index == atom_index:
            continue
        other_atom = system.atoms[other_index]
        if other_atom.element in _HYDROGEN_ELEMENTS:
            continue
        distance = (
            float(distance_matrix[atom_index, other_index])
            if distance_matrix is not None
            else _distance(
                coordinates[atom_index], coordinates[other_index]
            )
        )
        if distance <= _covalent_threshold(
            donor_atom.element, other_atom.element
        ):
            neighbors.add(other_index)
    return sorted(neighbors)


def _find_previous_peptide_carbon(
    system: AllAtomSystem,
    coordinates: Sequence[tuple[float, float, float]],
    residue: Residue,
    name_maps: Sequence[Mapping[str, int]],
    chain_positions: Mapping[int, tuple[Sequence[int], int]],
    distance_matrix: np.ndarray | None = None,
) -> int | None:
    chain_info = chain_positions.get(int(residue.index))
    if chain_info is None:
        return None
    chain_residues, position = chain_info
    nitrogen = name_maps[int(residue.index)].get("N")
    if nitrogen is None:
        return None
    nitrogen_position = coordinates[nitrogen]
    for previous_position in range(position - 1, -1, -1):
        previous_index = int(chain_residues[previous_position])
        carbon = name_maps[previous_index].get("C")
        if carbon is None:
            continue
        distance = (
            float(distance_matrix[nitrogen, carbon])
            if distance_matrix is not None
            else _distance(nitrogen_position, coordinates[carbon])
        )
        if distance <= 2.0:
            return carbon
    return None


def add_receptor_polar_hydrogens(
    receptor: AllAtomSystem,
    *,
    pocket_center: Sequence[float] | Any | None = None,
    pocket_radius_angstrom: float = 15.0,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    """Add deterministic explicit polar hydrogens to a heavy-atom receptor."""

    if not isinstance(receptor, AllAtomSystem):
        raise TypeError("receptor must be an AllAtomSystem")
    if receptor.atom_count < 1:
        raise ValueError("receptor system must contain at least one atom")
    center = (
        None
        if pocket_center is None
        else _as_vector3(pocket_center, label="pocket_center")
    )
    radius = float(pocket_radius_angstrom)
    if not math.isfinite(radius) or radius <= 0.0:
        raise ValueError("pocket_radius_angstrom must be finite and positive")
    coordinates = _coordinates_array(receptor)
    distance_matrix = _pairwise_distance_matrix(coordinates)
    original_atom_count = receptor.atom_count
    existing_h = sum(
        1 for atom in receptor.atoms if atom.element in _HYDROGEN_ELEMENTS
    )
    metadata: dict[str, Any] = {
        "receptor_orig_atom_count": original_atom_count,
        "pocket_restricted": center is not None,
        "pocket_center": None if center is None else list(center),
        "pocket_radius_angstrom": radius,
        **_NON_VALIDATION_FLAGS,
    }
    if existing_h > 0:
        pairs = _collect_donor_h_pairs(receptor, coordinates, distance_matrix=distance_matrix)
        method_id = EXISTING_H_METHOD_ID
        metadata = {
            **metadata,
            "receptor_added_h": 0,
            "receptor_total_h": int(existing_h),
            "receptor_donors": len(pairs),
            "receptor_donor_h_pairs": pairs,
            "method_id": method_id,
            "protonation_method_id": method_id,
            "description": (
                "existing receptor explicit hydrogens preserved unchanged; "
                "no protonation applied"
            ),
        }
        updated = _derive_system(
            receptor,
            coordinates=_coordinates_with_appended(receptor, []),
            updates=metadata,
            operation=method_id,
        )
        return updated, metadata

    def _residue_selected(residue_index: int) -> bool:
        if center is None:
            return True
        residue = receptor.residues[residue_index]
        for atom_index in residue.atom_indices:
            position = coordinates[int(atom_index)]
            dx = position[0] - center[0]
            dy = position[1] - center[1]
            dz = position[2] - center[2]
            if dx * dx + dy * dy + dz * dz <= radius * radius + 1.0e-12:
                return True
        return False

    selected_residues = {
        int(residue.index)
        for residue in receptor.residues
        if _residue_selected(int(residue.index))
    }
    chain_positions: dict[int, tuple[Sequence[int], int]] = {}
    for chain in receptor.chains:
        residues_in_chain = tuple(int(value) for value in chain.residue_indices)
        for position, residue_index in enumerate(residues_in_chain):
            chain_positions[residue_index] = (residues_in_chain, position)

    name_maps = _residue_cached_name_maps(receptor)
    adjacency = _bond_adjacency(receptor)
    new_atoms: list[Atom] = []
    new_xyz: list[tuple[float, float, float]] = []
    new_pairs: list[tuple[int, int]] = []
    existing_names_by_residue: dict[int, set[str]] = {}
    for residue in receptor.residues:
        existing_names_by_residue[int(residue.index)] = {
            receptor.atoms[int(atom_index)].name
            for atom_index in residue.atom_indices
        }
    residue_new_indices: dict[int, list[int]] = {}

    for residue in receptor.residues:
        residue_index = int(residue.index)
        if residue_index not in selected_residues:
            continue
        if not (
            residue.name in _STANDARD_AMINO_ACIDS
            and not residue.hetero
            and residue.entity_type == "polymer"
        ):
            continue
        names = name_maps[residue_index]
        existing_names = existing_names_by_residue[residue_index]

        def _append_h(
            donor_index: int,
            base_name: str,
            bond_length: float,
            direction: tuple[float, float, float],
        ) -> None:
            hydrogen_index = original_atom_count + len(new_atoms)
            name = _unique_atom_name(existing_names, base_name)
            new_atoms.append(
                _new_h_atom(
                    index=hydrogen_index,
                    name=name,
                    residue_index=residue_index,
                    parent_index=donor_index,
                    source="protonation_polar_h",
                    method_id=RECEPTOR_H_METHOD_ID,
                    atom_cls=molecular_types_for(receptor).Atom,
                )
            )
            new_xyz.append(
                _add_scaled(coordinates[donor_index], direction, bond_length)
            )
            new_pairs.append((donor_index, hydrogen_index))
            residue_new_indices.setdefault(residue_index, []).append(
                hydrogen_index
            )

        # Backbone amide N-H for non-PRO residues with a peptide predecessor.
        if residue.name != "PRO" and "N" in names and "CA" in names:
            nitrogen_index = names["N"]
            ca_index = names["CA"]
            previous_carbon = _find_previous_peptide_carbon(
                receptor,
                coordinates,
                residue,
                name_maps,
                chain_positions,
                distance_matrix=distance_matrix,
            )
            if previous_carbon is not None:
                nitrogen_position = coordinates[nitrogen_index]
                ca_unit = _normalize(
                    _sub(coordinates[ca_index], nitrogen_position)
                )
                carbon_unit = _normalize(
                    _sub(
                        coordinates[previous_carbon],
                        nitrogen_position,
                    )
                )
                direction: tuple[float, float, float] | None = None
                if ca_unit is not None and carbon_unit is not None:
                    bisector = _normalize(
                        (
                            ca_unit[0] + carbon_unit[0],
                            ca_unit[1] + carbon_unit[1],
                            ca_unit[2] + carbon_unit[2],
                        )
                    )
                    if bisector is not None:
                        direction = (
                            -bisector[0],
                            -bisector[1],
                            -bisector[2],
                        )
                if direction is None and ca_unit is not None:
                    direction = (-ca_unit[0], -ca_unit[1], -ca_unit[2])
                if direction is None and carbon_unit is not None:
                    direction = (
                        -carbon_unit[0],
                        -carbon_unit[1],
                        -carbon_unit[2],
                    )
                if direction is None:
                    direction = (0.0, 0.0, 1.0)
                _append_h(nitrogen_index, "H", 1.01, direction)

        # Histidine tautomer / protonation rule.
        if residue.name in _HISTIDINE_VARIANTS:
            if residue.name == "HIP":
                histidine_sites = (
                    ("ND1", 1, ("HD1",)),
                    ("NE2", 1, ("HE2",)),
                )
            elif residue.name == "HID":
                histidine_sites = (("ND1", 1, ("HD1",)),)
            elif residue.name == "HIE":
                histidine_sites = (("NE2", 1, ("HE2",)),)
            else:
                histidine_sites = (
                    ("ND1", 1, ("HD1",)),
                ) if "ND1" in names else (("NE2", 1, ("HE2",)),)
        else:
            histidine_sites = ()

        sidechain_sites = (
            _SIDECHAIN_POLAR_SITES.get(residue.name, ()) + histidine_sites
        )
        for atom_name, count, base_names in sidechain_sites:
            donor_index = names.get(atom_name)
            if donor_index is None:
                continue
            donor_atom = receptor.atoms[donor_index]
            if donor_atom.element not in _POLAR_DONOR_ELEMENTS:
                continue
            neighbors = _receptor_heavy_neighbors(
                receptor,
                coordinates,
                adjacency,
                residue,
                donor_index,
                distance_matrix=distance_matrix,
            )
            neighbor_positions = [
                coordinates[neighbor] for neighbor in neighbors
            ]
            directions = _placement_directions(
                coordinates[donor_index], neighbor_positions, count
            )
            bond_length = 0.97 if donor_atom.element == "O" else 1.01
            for offset, direction in enumerate(directions):
                base_name = (
                    base_names[offset]
                    if offset < len(base_names)
                    else base_names[-1]
                )
                _append_h(donor_index, base_name, bond_length, direction)

    atoms = tuple(receptor.atoms) + tuple(new_atoms)
    bonds = _renumbered_bonds(receptor.bonds)
    for donor_index, hydrogen_index in new_pairs:
        bonds.append(
            _new_h_bond(
                index=len(bonds),
                donor_index=donor_index,
                hydrogen_index=hydrogen_index,
                source="protonation_polar_h",
                method_id=RECEPTOR_H_METHOD_ID,
                bond_cls=molecular_types_for(receptor).Bond,
            )
        )
    residues: list[Residue] = []
    for residue in receptor.residues:
        added_indices = residue_new_indices.get(int(residue.index))
        if added_indices:
            residues.append(
                type(residue)(
                    index=residue.index,
                    name=residue.name,
                    chain_index=residue.chain_index,
                    sequence_number=residue.sequence_number,
                    atom_indices=tuple(residue.atom_indices)
                    + tuple(added_indices),
                    insertion_code=residue.insertion_code,
                    entity_type=residue.entity_type,
                    hetero=residue.hetero,
                    metadata=residue.metadata,
                )
            )
        else:
            residues.append(residue)
    from types import SimpleNamespace

    updated_coordinates = _coordinates_with_appended(receptor, new_xyz)
    bonds_tuple = tuple(bonds)
    residues_tuple = tuple(residues)
    updated_coords_list = [
        tuple(row)
        for row in to_numpy(updated_coordinates, dtype=np.float64)[0].tolist()
    ]
    pseudo_system = SimpleNamespace(
        atoms=atoms,
        bonds=bonds_tuple,
        residues=residues_tuple,
        atom_count=len(atoms),
    )
    pairs = _collect_donor_h_pairs(pseudo_system, updated_coords_list)  # type: ignore[arg-type]
    total_h = sum(
        1
        for atom in atoms
        if atom.element in _HYDROGEN_ELEMENTS
    )
    metadata = {
        "receptor_added_h": len(new_atoms),
        "receptor_total_h": int(total_h),
        "receptor_orig_atom_count": original_atom_count,
        "receptor_donors": len(pairs),
        "receptor_donor_h_pairs": pairs,
        "method_id": RECEPTOR_H_METHOD_ID,
        "protonation_method_id": RECEPTOR_H_METHOD_ID,
        "pocket_restricted": center is not None,
        "pocket_center": None if center is None else list(center),
        "pocket_radius_angstrom": radius,
        "pocket_restricted_residue_count": len(selected_residues),
        "receptor_residue_count": len(receptor.residues),
        "chemically_validated": False,
        "scientifically_validated": False,
        "claim_safe": False,
        "description": (
            "unvalidated deterministic receptor polar hydrogen geometry; "
            "not a chemistry or scientific validation claim"
        ),
    }
    updated = _derive_system(
        receptor,
        atoms=atoms,
        bonds=bonds,
        residues=residues,
        coordinates=updated_coordinates,
        updates=metadata,
        operation=RECEPTOR_H_METHOD_ID,
    )
    return updated, metadata


def _load_rdkit() -> tuple[Any, Any, str]:
    from rdkit import Chem, rdBase  # type: ignore[import-not-found]
    from rdkit.Chem import AllChem  # type: ignore[import-not-found]

    return Chem, AllChem, str(getattr(rdBase, "rdkitVersion", "") or "")


BOND_ORDER_PERCEIVED_RDKIT_METHOD = "rdkit_determine_bond_orders"
BOND_ORDER_GEOMETRY_METHOD = "geometry_heuristic"
BOND_ORDER_PRESERVED_METHOD = "preserved_input"
BOND_ORDER_PRESERVED_FALLBACK_METHOD = "preserved_input_fallback"
BOND_ORDER_RING_EDGE_MAX_DISTANCE = 1.465
_BOND_ORDER_TARGET_VALENCE = {
    "B": 3,
    "C": 4,
    "N": 3,
    "O": 2,
    "F": 1,
    "Si": 4,
    "P": 3,
    "S": 2,
    "Cl": 1,
    "Se": 2,
    "Br": 1,
    "I": 1,
}
_BOND_ORDER_RING_ELEMENTS = frozenset({"C", "N", "O", "S"})


def _bond_order_target_valence(atom: Atom) -> int | None:
    element = atom.element
    base = _BOND_ORDER_TARGET_VALENCE.get(element)
    if base is None:
        return None
    charge = int(atom.formal_charge)
    if element == "N":
        return max(0, base + charge)
    if element == "O":
        return max(0, base + charge)
    if element == "C" and charge:
        return max(0, base - abs(charge))
    if element in {"S", "P"} and charge:
        return max(0, base + charge)
    return int(base)


def _bond_order_find_rings(
    ligand: AllAtomSystem,
) -> list[tuple[tuple[int, ...], frozenset[int]]]:
    """Find the smallest 5/6-membered rings deterministically."""

    atom_count = ligand.atom_count
    adjacency: list[list[int]] = [[] for _ in range(atom_count)]
    bond_by_pair: dict[tuple[int, int], int] = {}
    for bond in ligand.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        adjacency[first].append(second)
        adjacency[second].append(first)
        bond_by_pair[tuple(sorted((first, second)))] = int(bond.index)
    for neighbors in adjacency:
        neighbors.sort()
    rings_by_edges: dict[tuple[int, ...], tuple[int, ...]] = {}
    for bond in ligand.bonds:
        source = int(bond.atom_i)
        target = int(bond.atom_j)
        parent: dict[int, int | None] = {source: None}
        queue = [source]
        head = 0
        found = False
        while head < len(queue):
            current = queue[head]
            head += 1
            if current == target:
                found = True
                break
            for neighbor in adjacency[current]:
                if (current == source and neighbor == target) or (
                    current == target and neighbor == source
                ):
                    continue
                if neighbor not in parent:
                    parent[neighbor] = current
                    queue.append(neighbor)
        if not found:
            continue
        path = [target]
        cursor = parent[target]
        while cursor is not None:
            path.append(cursor)
            cursor = parent[cursor]
        path.reverse()
        if not (5 <= len(path) <= 6):
            continue
        edge_ids: set[int] = set()
        valid = True
        for first, second in zip(path, path[1:]):
            pair = tuple(sorted((first, second)))
            edge_id = bond_by_pair.get(pair)
            if edge_id is None:
                valid = False
                break
            edge_ids.add(edge_id)
        if valid:
            key = tuple(sorted(edge_ids))
            rings_by_edges.setdefault(key, tuple(path))
    rings = [
        (vertices, frozenset(edges))
        for edges, vertices in rings_by_edges.items()
    ]
    rings.sort(key=lambda item: (len(item[0]), tuple(sorted(item[0])), tuple(sorted(item[1]))))
    return rings


def _solve_ring_component(
    component_edges: Sequence[dict[str, Any]],
    component_rings: Sequence[dict[str, Any]],
) -> tuple[tuple[int, ...], ...]:
    """Choose a deterministic maximum-score ring double-bond matching."""

    ring_base = [
        int(ring["base_multiple_count"]) for ring in component_rings
    ]
    ring_target = [int(ring["target_doubles"]) for ring in component_rings]
    edge_ring_positions: list[tuple[int, ...]] = []
    for edge in component_edges:
        bond_index = int(edge["bond_index"])
        edge_ring_positions.append(
            tuple(
                position
                for position, ring in enumerate(component_rings)
                if bond_index in ring["edge_ids"]
            )
        )
    if len(component_edges) > 18:
        selected: list[int] = []
        used_atoms: set[int] = set()
        selected_counts = [0] * len(component_rings)
        for position in sorted(
            range(len(component_edges)),
            key=lambda index: (
                -float(component_edges[index]["weight"]),
                int(component_edges[index]["bond_index"]),
            ),
        ):
            edge = component_edges[position]
            first = int(edge["atom_i"])
            second = int(edge["atom_j"])
            if first in used_atoms or second in used_atoms:
                continue
            # Greedy fallback only accepts edges that improve the ring
            # conjugation score or are clearly short.
            used_atoms.update((first, second))
            selected.append(int(edge["bond_index"]))
            for ring_position in edge_ring_positions[position]:
                selected_counts[ring_position] += 1
        return (tuple(sorted(selected)),)

    best_selected: tuple[int, ...] = ()
    best_score = -1.0e18
    used_atoms: set[int] = set()
    selected_indices: list[int] = []
    selected_counts = [0] * len(component_rings)

    def evaluate(weight_sum: float) -> float:
        ring_fraction = 0.0
        for position, target in enumerate(ring_target):
            if target <= 0:
                continue
            count = min(
                ring_base[position] + selected_counts[position], target
            )
            ring_fraction += count / float(target)
        return weight_sum + 0.35 * ring_fraction

    def visit(position: int, weight_sum: float) -> None:
        nonlocal best_selected, best_score
        if position == len(component_edges):
            score = evaluate(weight_sum)
            candidate = tuple(sorted(selected_indices))
            if (
                score > best_score + 1.0e-12
                or (
                    abs(score - best_score) <= 1.0e-12
                    and (not best_selected or candidate < best_selected)
                )
            ):
                best_score = score
                best_selected = candidate
            return
        edge = component_edges[position]
        first = int(edge["atom_i"])
        second = int(edge["atom_j"])
        # Skip branch.
        visit(position + 1, weight_sum)
        if first in used_atoms or second in used_atoms:
            return
        used_atoms.add(first)
        used_atoms.add(second)
        selected_indices.append(int(edge["bond_index"]))
        for ring_position in edge_ring_positions[position]:
            selected_counts[ring_position] += 1
        visit(position + 1, weight_sum + float(edge["weight"]))
        for ring_position in edge_ring_positions[position]:
            selected_counts[ring_position] -= 1
        selected_indices.pop()
        used_atoms.remove(first)
        used_atoms.remove(second)

    visit(0, 0.0)
    return (best_selected,)


def _geometry_perceive_bond_orders(
    ligand: AllAtomSystem,
    coordinates: Sequence[tuple[float, float, float]],
) -> tuple[dict[int, float], dict[int, bool], set[int], str]:
    """Deterministic geometry heuristic for common ligand unsaturation."""

    atom_count = ligand.atom_count
    target_valences = [
        _bond_order_target_valence(atom) for atom in ligand.atoms
    ]
    adjacency: list[list[int]] = [[] for _ in range(atom_count)]
    bond_by_index: dict[int, Bond] = {}
    bond_by_pair: dict[tuple[int, int], int] = {}
    distances: dict[int, float] = {}
    degree = [0] * atom_count
    for bond in ligand.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if not (
            0 <= first < atom_count
            and 0 <= second < atom_count
            and first != second
        ):
            raise ValueError("bond endpoints are outside the ligand atoms")
        pair = tuple(sorted((first, second)))
        if pair in bond_by_pair:
            raise ValueError("ligand bonds must be unique")
        bond_index = int(bond.index)
        bond_by_index[bond_index] = bond
        bond_by_pair[pair] = bond_index
        adjacency[first].append(second)
        adjacency[second].append(first)
        degree[first] += 1
        degree[second] += 1
        distances[bond_index] = _distance(
            coordinates[first], coordinates[second]
        )
    for neighbors in adjacency:
        neighbors.sort()
    rings = _bond_order_find_rings(ligand)
    ring_edges: set[int] = set()
    for vertices, edges in rings:
        if all(
            ligand.atoms[index].element in _BOND_ORDER_RING_ELEMENTS
            for index in vertices
        ):
            ring_edges.update(edges)
    orders = {int(bond.index): 1.0 for bond in ligand.bonds}
    aromatic_bonds = {int(bond.index): False for bond in ligand.bonds}
    multiple_assignment: dict[int, float] = {}
    used_multiple = [False] * atom_count
    remaining = [
        (target - degree[index])
        if target is not None
        else -1
        for index, target in enumerate(target_valences)
    ]

    def try_apply(bond_index: int, order: float) -> bool:
        bond = bond_by_index[bond_index]
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        delta = order - 1.0
        if target_valences[first] is None or target_valences[second] is None:
            return False
        if used_multiple[first] or used_multiple[second]:
            return False
        if remaining[first] + 1.0e-9 < delta or remaining[second] + 1.0e-9 < delta:
            return False
        orders[bond_index] = float(order)
        multiple_assignment[bond_index] = float(order)
        used_multiple[first] = True
        used_multiple[second] = True
        remaining[first] -= delta
        remaining[second] -= delta
        return True

    fixed_candidates: list[tuple[int, float, int, float]] = []
    for bond in ligand.bonds:
        bond_index = int(bond.index)
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        first_atom = ligand.atoms[first]
        second_atom = ligand.atoms[second]
        first_element = first_atom.element
        second_element = second_atom.element
        pair = frozenset((first_element, second_element))
        distance = distances[bond_index]
        if pair == frozenset(("C", "N")) and distance <= 1.18:
            fixed_candidates.append((0, distance, bond_index, 3.0))
        elif pair == frozenset(("C", "C")) and distance <= 1.25:
            fixed_candidates.append((0, distance, bond_index, 3.0))
        elif pair == frozenset(("C", "O")):
            oxygen_index = first if first_element == "O" else second
            if degree[oxygen_index] == 1 and distance <= 1.36:
                fixed_candidates.append((1, distance, bond_index, 2.0))
        elif pair == frozenset(("C", "N")) and distance <= 1.35:
            nitrogen_index = first if first_element == "N" else second
            if degree[nitrogen_index] <= 2:
                fixed_candidates.append((2, distance, bond_index, 2.0))
        elif (
            pair == frozenset(("C", "C"))
            and distance <= 1.38
            and bond_index not in ring_edges
        ):
            fixed_candidates.append((3, distance, bond_index, 2.0))
    fixed_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    for _, _, bond_index, order in fixed_candidates:
        try_apply(bond_index, order)

    # Ring conjugation: globally choose non-adjacent double bonds per fused
    # ring system using shortest-bond weights plus a ring-conjugation reward.
    ring_infos: list[dict[str, Any]] = []
    for vertices, edges in rings:
        if not all(
            ligand.atoms[index].element in _BOND_ORDER_RING_ELEMENTS
            for index in vertices
        ):
            continue
        target_doubles = 3 if len(vertices) == 6 else 2
        base_multiple_count = sum(
            1
            for edge_id in edges
            if edge_id in multiple_assignment
            and multiple_assignment[edge_id] > 1.0
        )
        ring_infos.append(
            {
                "vertices": tuple(vertices),
                "edge_ids": frozenset(edges),
                "target_doubles": target_doubles,
                "base_multiple_count": base_multiple_count,
            }
        )
    ring_edge_union: set[int] = set()
    for info in ring_infos:
        ring_edge_union.update(info["edge_ids"])
    candidate_edges: list[dict[str, Any]] = []
    for bond in ligand.bonds:
        bond_index = int(bond.index)
        if bond_index in multiple_assignment:
            continue
        if bond_index not in ring_edge_union:
            continue
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        distance = distances[bond_index]
        if distance > BOND_ORDER_RING_EDGE_MAX_DISTANCE:
            continue
        if used_multiple[first] or used_multiple[second]:
            continue
        if remaining[first] < 1.0 - 1.0e-9 or remaining[second] < 1.0 - 1.0e-9:
            continue
        belongs_to_five_ring = any(
            bond_index in info["edge_ids"] and len(info["vertices"]) == 5
            for info in ring_infos
        )
        hetero_penalty = 1.0
        if belongs_to_five_ring:
            for endpoint in (first, second):
                atom = ligand.atoms[endpoint]
                if (
                    atom.element in {"N", "O", "S"}
                    and degree[endpoint] == 2
                ):
                    hetero_penalty = min(hetero_penalty, 0.25)
        weight = max(0.0, 1.5 - distance) * hetero_penalty
        candidate_edges.append(
            {
                "bond_index": bond_index,
                "atom_i": first,
                "atom_j": second,
                "weight": weight,
            }
        )
    if candidate_edges:
        candidate_edges.sort(key=lambda edge: edge["bond_index"])
        # Connected components over shared atoms.
        components: list[list[dict[str, Any]]] = []
        unassigned = list(range(len(candidate_edges)))
        while unassigned:
            start_index = unassigned.pop(0)
            component = [candidate_edges[start_index]]
            component_atoms = {
                int(candidate_edges[start_index]["atom_i"]),
                int(candidate_edges[start_index]["atom_j"]),
            }
            changed = True
            while changed:
                changed = False
                for position in list(unassigned):
                    edge = candidate_edges[position]
                    atoms = {int(edge["atom_i"]), int(edge["atom_j"])}
                    if atoms & component_atoms:
                        component.append(edge)
                        component_atoms.update(atoms)
                        unassigned.remove(position)
                        changed = True
            components.append(component)
        for component in components:
            component_edges = sorted(
                component, key=lambda edge: edge["bond_index"]
            )
            component_bond_ids = {
                int(edge["bond_index"]) for edge in component_edges
            }
            component_rings = [
                info
                for info in ring_infos
                if info["edge_ids"] & component_bond_ids
            ]
            solutions = _solve_ring_component(
                component_edges, component_rings
            )
            for selected in solutions:
                for bond_index in selected:
                    try_apply(int(bond_index), 2.0)

    # Residual non-ring short double bonds (conservative).
    residual_candidates: list[tuple[float, int, float]] = []
    for bond in ligand.bonds:
        bond_index = int(bond.index)
        if bond_index in multiple_assignment or bond_index in ring_edges:
            continue
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        pair = frozenset(
            (ligand.atoms[first].element, ligand.atoms[second].element)
        )
        if pair not in {
            frozenset(("C", "C")),
            frozenset(("C", "N")),
        }:
            continue
        distance = distances[bond_index]
        if distance <= 1.39:
            residual_candidates.append((distance, bond_index, 2.0))
    residual_candidates.sort()
    for _, bond_index, order in residual_candidates:
        try_apply(bond_index, order)

    changed_bonds = {
        bond_index
        for bond_index, order in orders.items()
        if not math.isclose(order, 1.0, rel_tol=0.0, abs_tol=1.0e-6)
        or aromatic_bonds.get(bond_index, False)
    }
    return orders, aromatic_bonds, changed_bonds, ""


def _rdkit_system_from_bond_orders(
    ligand: AllAtomSystem,
    coordinates: Sequence[tuple[float, float, float]],
    orders: Mapping[int, float],
    *,
    Chem: Any,
) -> tuple[
    dict[int, float],
    dict[int, bool],
    dict[int, bool],
    dict[int, int],
    dict[int, int],
    bool,
    str,
]:
    """Sanitize heuristic bond orders with RDKit to enrich aromaticity."""

    current_bonds: list[Bond] = []
    for bond in ligand.bonds:
        current_bonds.append(
            replace(
                bond,
                order=float(orders.get(int(bond.index), float(bond.order))),
                aromatic=False,
            )
        )
    temporary = replace(ligand, bonds=tuple(current_bonds))
    try:
        molecule = _rdkit_mol_from_system(
            temporary, Chem, coordinates, sanitize=True
        )
    except Exception as exc:
        return (
            {int(key): float(value) for key, value in orders.items()},
            {},
            {},
            {},
            {},
            False,
            f"{type(exc).__name__}: {exc}",
        )
    if molecule.GetNumAtoms() != ligand.atom_count:
        raise ValueError("RDKit sanitization changed the ligand atom count")
    new_orders = {
        int(key): float(value) for key, value in orders.items()
    }
    bond_aromatic = {
        int(bond.index): False for bond in ligand.bonds
    }
    atom_aromatic = {index: False for index in range(ligand.atom_count)}
    atom_charges = {
        index: int(atom.formal_charge)
        for index, atom in enumerate(ligand.atoms)
    }
    atom_explicit_h = {
        index: 0 for index in range(ligand.atom_count)
    }
    for rd_atom in molecule.GetAtoms():
        index = int(rd_atom.GetIdx())
        if int(rd_atom.GetAtomicNum()) != int(
            ligand.atoms[index].atomic_number
        ):
            raise ValueError("RDKit sanitization changed ligand atom identity")
        atom_aromatic[index] = bool(rd_atom.GetIsAromatic())
        atom_charges[index] = int(rd_atom.GetFormalCharge())
        atom_explicit_h[index] = int(rd_atom.GetNumExplicitHs())
    for bond in ligand.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        rd_bond = molecule.GetBondBetweenAtoms(first, second)
        if rd_bond is None:
            raise ValueError("RDKit sanitization changed the ligand bond graph")
        bond_type = rd_bond.GetBondType()
        if bond_type == Chem.BondType.SINGLE:
            order = 1.0
        elif bond_type == Chem.BondType.DOUBLE:
            order = 2.0
        elif bond_type == Chem.BondType.TRIPLE:
            order = 3.0
        elif bond_type == Chem.BondType.AROMATIC:
            order = 1.5
        else:
            order = float(rd_bond.GetBondTypeAsDouble())
            if not math.isfinite(order) or order <= 0.0:
                raise ValueError("RDKit produced an unsupported bond order")
        new_orders[int(bond.index)] = float(order)
        bond_aromatic[int(bond.index)] = bool(rd_bond.GetIsAromatic())
    return (
        new_orders,
        bond_aromatic,
        atom_aromatic,
        atom_charges,
        atom_explicit_h,
        True,
        "",
    )


def _bond_order_charge_candidates(input_formal_charge_total: int) -> list[int]:
    candidates = [int(input_formal_charge_total)]
    for candidate in (1, -1, 2, -2, 0):
        if candidate not in candidates:
            candidates.append(candidate)
    return candidates


def _try_rdkit_determine_bond_orders(
    ligand: AllAtomSystem,
    coordinates: Sequence[tuple[float, float, float]],
    *,
    input_formal_charge_total: int,
    distance_by_pair: Mapping[tuple[int, int], float],
    degrees: Sequence[int],
) -> tuple[Any | None, str, str, str]:
    """Attempt RDKit DetermineBondOrders; return mapped data or failure."""

    try:
        from rdkit import Chem, rdBase  # type: ignore[import-not-found]
        from rdkit.Chem import rdDetermineBonds  # type: ignore[import-not-found]
    except Exception as exc:
        return (
            None,
            "",
            "",
            f"rdkit_determine_bonds_import_failed: {type(exc).__name__}: {exc}",
        )
    rdkit_version = str(getattr(rdBase, "rdkitVersion", "") or "")
    candidates = _bond_order_charge_candidates(input_formal_charge_total)
    attempt_specs: list[tuple[str, int]] = [
        ("DetermineBondOrders", charge) for charge in candidates
    ]
    if ligand.atom_count <= 64 and hasattr(
        rdDetermineBonds, "DetermineBonds"
    ):
        for charge in candidates[:3]:
            attempt_specs.append(("DetermineBonds", charge))
    attempt_notes: list[str] = []
    attempted_charges: list[int] = []
    for variant, charge in attempt_specs:
        if charge not in attempted_charges:
            attempted_charges.append(int(charge))
        try:
            molecule = _rdkit_mol_from_system(
                ligand, Chem, coordinates, sanitize=True
            )
        except Exception as exc:
            attempt_notes.append(
                f"{variant}(q={charge}):prep_{type(exc).__name__}"
            )
            continue
        try:
            if variant == "DetermineBondOrders":
                rdDetermineBonds.DetermineBondOrders(
                    molecule,
                    charge=int(charge),
                    allowChargedFragments=True,
                    embedChiral=False,
                )
            else:
                rdDetermineBonds.DetermineBonds(
                    molecule,
                    charge=int(charge),
                    allowChargedFragments=True,
                    embedChiral=False,
                    useHueckel=False,
                )
        except Exception as exc:
            attempt_notes.append(
                f"{variant}(q={charge}):"
                f"{type(exc).__name__}:{str(exc)[:60]}"
            )
            continue
        try:
            sanitized = Chem.Mol(molecule)
            Chem.SanitizeMol(sanitized)
        except Exception as exc:
            attempt_notes.append(
                f"q={charge}:sanitize_{type(exc).__name__}"
            )
            continue
        if sanitized.GetNumAtoms() != ligand.atom_count:
            attempt_notes.append(f"q={charge}:atom_count_changed")
            continue
        if sanitized.GetNumBonds() != len(ligand.bonds):
            attempt_notes.append(f"q={charge}:bond_count_changed")
            continue
        formal_charges: list[int] = []
        aromatic_atoms: list[bool] = []
        explicit_hydrogens: list[int] = []
        for index, rd_atom in enumerate(sanitized.GetAtoms()):
            if int(rd_atom.GetIdx()) != index:
                attempt_notes.append(f"q={charge}:atom_order_changed")
                break
            if int(rd_atom.GetAtomicNum()) != int(
                ligand.atoms[index].atomic_number
            ):
                attempt_notes.append(f"q={charge}:atom_identity_changed")
                break
            formal_charges.append(int(rd_atom.GetFormalCharge()))
            aromatic_atoms.append(bool(rd_atom.GetIsAromatic()))
            explicit_hydrogens.append(int(rd_atom.GetNumExplicitHs()))
        else:
            total = int(sum(formal_charges))
            if int(charge) != int(input_formal_charge_total) or total != int(
                input_formal_charge_total
            ):
                attempt_notes.append(f"q={charge}:charge_mismatch")
                continue
            if any(abs(value) > 1 for value in formal_charges):
                attempt_notes.append(f"q={charge}:implausible_formal_charge")
                continue
            orders: dict[int, float] = {}
            bond_aromatic: dict[int, bool] = {}
            valid = True
            for bond in ligand.bonds:
                first = int(bond.atom_i)
                second = int(bond.atom_j)
                rd_bond = sanitized.GetBondBetweenAtoms(first, second)
                if rd_bond is None:
                    attempt_notes.append(f"q={charge}:bond_graph_changed")
                    valid = False
                    break
                bond_type = rd_bond.GetBondType()
                if bond_type == Chem.BondType.SINGLE:
                    order = 1.0
                elif bond_type == Chem.BondType.DOUBLE:
                    order = 2.0
                elif bond_type == Chem.BondType.TRIPLE:
                    order = 3.0
                elif bond_type == Chem.BondType.AROMATIC:
                    order = 1.5
                else:
                    order = float(rd_bond.GetBondTypeAsDouble())
                if not math.isfinite(order) or order <= 0.0:
                    attempt_notes.append(f"q={charge}:bad_order")
                    valid = False
                    break
                orders[int(bond.index)] = float(order)
                bond_aromatic[int(bond.index)] = bool(
                    rd_bond.GetIsAromatic()
                )
            if not valid:
                continue
            for bond in ligand.bonds:
                pair = tuple(sorted((int(bond.atom_i), int(bond.atom_j))))
                distance = float(distance_by_pair[pair])
                order = orders[int(bond.index)]
                elements = {
                    ligand.atoms[int(bond.atom_i)].element,
                    ligand.atoms[int(bond.atom_j)].element,
                }
                if order >= 2.5:
                    if elements <= {"C", "N"} and distance > 1.32:
                        attempt_notes.append(f"q={charge}:implausible_triple")
                        valid = False
                        break
                elif order >= 1.9:
                    if (
                        elements <= {"C", "N", "O"}
                        and distance > 1.55
                    ):
                        attempt_notes.append(f"q={charge}:implausible_double")
                        valid = False
                        break
                elif order <= 1.1:
                    if (
                        elements == {"C", "O"}
                        and distance <= 1.34
                    ):
                        attempt_notes.append(
                            f"q={charge}:unassigned_carbonyl"
                        )
                        valid = False
                        break
                    if (
                        elements <= {"C", "N"}
                        and distance <= 1.36
                    ):
                        attempt_notes.append(
                            f"q={charge}:unassigned_short_bond"
                        )
                        valid = False
                        break
            if not valid:
                continue
            return (
                {
                    "orders": orders,
                    "bond_aromatic": bond_aromatic,
                    "atom_aromatic": dict(enumerate(aromatic_atoms)),
                    "formal_charges": dict(enumerate(formal_charges)),
                    "atom_explicit_h": dict(enumerate(explicit_hydrogens)),
                    "charge_used": int(charge),
                    "charges_attempted": list(attempted_charges),
                },
                rdkit_version,
                f"q={charge}:accepted",
                "",
            )
    return (
        None,
        rdkit_version,
        "; ".join(attempt_notes) or "no_attempts",
        "rdkit_determine_bond_orders_failed: "
        + ("; ".join(attempt_notes) or "no_valid_bond_ordering"),
    )


def _derive_bond_order_system(
    ligand: AllAtomSystem,
    coordinates: Sequence[tuple[float, float, float]],
    *,
    orders: Mapping[int, float],
    bond_aromatic: Mapping[int, bool],
    atom_aromatic: Mapping[int, bool],
    formal_charges: Mapping[int, int],
    atom_explicit_h: Mapping[int, int] | None = None,
    info: dict[str, Any],
    operation: str,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    new_atoms: list[Atom] = []
    for index, atom in enumerate(ligand.atoms):
        metadata = dict(atom.metadata)
        metadata["bond_order_method"] = info.get(
            "bond_order_method", BOND_ORDER_PRESERVED_METHOD
        )
        if atom_explicit_h is not None:
            metadata.pop("rdkit_explicit_h_count", None)
            explicit_count = int(atom_explicit_h.get(index, 0) or 0)
            if explicit_count > 0:
                metadata["rdkit_explicit_h_count"] = explicit_count
        new_atoms.append(
            replace(
                atom,
                aromatic=bool(atom_aromatic.get(index, atom.aromatic)),
                formal_charge=int(formal_charges.get(index, atom.formal_charge)),
                metadata=metadata,
            )
        )
    new_bonds: list[Bond] = []
    for index, bond in enumerate(ligand.bonds):
        bond_index = int(bond.index)
        order = float(orders.get(bond_index, float(bond.order)))
        aromatic = bool(bond_aromatic.get(bond_index, False))
        metadata = dict(bond.metadata)
        metadata["bond_order_method"] = info.get(
            "bond_order_method", BOND_ORDER_PRESERVED_METHOD
        )
        new_bonds.append(
            replace(
                bond,
                index=index,
                order=order,
                aromatic=aromatic,
                metadata=metadata,
            )
        )
    updated_coordinates = _coordinates_with_appended(ligand, [])
    metadata = {
        **dict(ligand.metadata),
        **dict(info),
        **_NON_VALIDATION_FLAGS,
    }
    updated = _derive_system(
        ligand,
        atoms=new_atoms,
        bonds=new_bonds,
        residues=ligand.residues,
        coordinates=updated_coordinates,
        updates=metadata,
        operation=operation,
    )
    return updated, metadata


def perceive_ligand_bond_orders(
    ligand: AllAtomSystem,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    """Perceive ligand bond orders for heavy-atom PDB-style all-single inputs.

    RDKit ``DetermineBondOrders`` is attempted first with a deterministic
    charge sequence.  Because RDKit 2022.09.x needs explicit hydrogen counts
    to resolve heavy-atom-only heterocycles, a deterministic geometry
    heuristic handles common carbonyl/imine/aromatic motifs when RDKit fails.
    Existing explicit-H or already-unsaturated inputs are preserved exactly.
    """

    if not isinstance(ligand, AllAtomSystem):
        raise TypeError("ligand must be an AllAtomSystem")
    if ligand.atom_count < 1:
        raise ValueError("ligand system must contain at least one atom")
    coordinates = _coordinates_array(ligand)
    existing_h = sum(
        1
        for atom in ligand.atoms
        if atom.element in _HYDROGEN_ELEMENTS
    )
    has_non_single_bond = any(
        bool(bond.aromatic)
        or not math.isclose(float(bond.order), 1.0, rel_tol=0.0, abs_tol=1.0e-6)
        for bond in ligand.bonds
    )
    has_aromatic_atom = any(bool(atom.aromatic) for atom in ligand.atoms)
    if existing_h > 0 or has_non_single_bond or has_aromatic_atom:
        reason = (
            "existing_explicit_h"
            if existing_h > 0
            else "existing_bond_orders_present"
        )
        info = {
            "bond_order_method": BOND_ORDER_PRESERVED_METHOD,
            "fallback_reason": "",
            "bond_order_preservation_reason": reason,
            "rdkit_used": False,
            "bond_order_rdkit_used": False,
            "bond_order_charge_used": None,
            "rdkit_version": "",
            "bond_order_changed_bond_count": 0,
            "bond_order_changed_atom_count": 0,
            "bond_order_charges_attempted": [],
            "bond_order_rdkit_sanitized": False,
            "ligand_bond_order_method": BOND_ORDER_PRESERVED_METHOD,
            "description": (
                "existing ligand hydrogens/bond orders preserved unchanged; "
                "bond-order perception was not applied"
            ),
            **_NON_VALIDATION_FLAGS,
        }
        updated, metadata = _derive_bond_order_system(
            ligand,
            coordinates,
            orders={int(bond.index): float(bond.order) for bond in ligand.bonds},
            bond_aromatic={
                int(bond.index): bool(bond.aromatic)
                for bond in ligand.bonds
            },
            atom_aromatic={
                index: bool(atom.aromatic)
                for index, atom in enumerate(ligand.atoms)
            },
            formal_charges={
                index: int(atom.formal_charge)
                for index, atom in enumerate(ligand.atoms)
            },
            info=info,
            operation=f"perceive_ligand_bond_orders/{BOND_ORDER_PRESERVED_METHOD}",
        )
        return updated, metadata

    if not ligand.bonds:
        info = {
            "bond_order_method": BOND_ORDER_PRESERVED_METHOD,
            "fallback_reason": "ligand_has_no_bonds",
            "bond_order_preservation_reason": "no_bonds",
            "rdkit_used": False,
            "bond_order_rdkit_used": False,
            "bond_order_charge_used": None,
            "rdkit_version": "",
            "bond_order_changed_bond_count": 0,
            "bond_order_changed_atom_count": 0,
            "bond_order_charges_attempted": [],
            "bond_order_rdkit_sanitized": False,
            "ligand_bond_order_method": BOND_ORDER_PRESERVED_METHOD,
            "description": (
                "ligand has no bonded connectivity; bond-order perception "
                "was not applied"
            ),
            **_NON_VALIDATION_FLAGS,
        }
        updated, metadata = _derive_bond_order_system(
            ligand,
            coordinates,
            orders={int(bond.index): float(bond.order) for bond in ligand.bonds},
            bond_aromatic={
                int(bond.index): bool(bond.aromatic)
                for bond in ligand.bonds
            },
            atom_aromatic={
                index: bool(atom.aromatic)
                for index, atom in enumerate(ligand.atoms)
            },
            formal_charges={
                index: int(atom.formal_charge)
                for index, atom in enumerate(ligand.atoms)
            },
            info=info,
            operation=f"perceive_ligand_bond_orders/{BOND_ORDER_PRESERVED_METHOD}",
        )
        return updated, metadata

    input_formal_total = int(
        sum(int(atom.formal_charge) for atom in ligand.atoms)
    )
    degree = [0] * ligand.atom_count
    distance_by_pair: dict[tuple[int, int], float] = {}
    for bond in ligand.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        degree[first] += 1
        degree[second] += 1
        distance_by_pair[tuple(sorted((first, second)))] = _distance(
            coordinates[first], coordinates[second]
        )

    rdkit_result, rdkit_version, rdkit_status, rdkit_failure_reason = (
        _try_rdkit_determine_bond_orders(
            ligand,
            coordinates,
            input_formal_charge_total=input_formal_total,
            distance_by_pair=distance_by_pair,
            degrees=degree,
        )
    )
    if rdkit_result is not None:
        orders = rdkit_result["orders"]
        bond_aromatic = rdkit_result["bond_aromatic"]
        atom_aromatic = rdkit_result["atom_aromatic"]
        formal_charges = rdkit_result["formal_charges"]
        charge_used = rdkit_result["charge_used"]
        changed_bonds = sum(
            1
            for bond in ligand.bonds
            if not math.isclose(
                float(bond.order),
                float(orders[int(bond.index)]),
                rel_tol=0.0,
                abs_tol=1.0e-6,
            )
            or bool(bond.aromatic)
            != bool(bond_aromatic[int(bond.index)])
        )
        changed_atoms = sum(
            1
            for index, atom in enumerate(ligand.atoms)
            if bool(atom.aromatic) != bool(atom_aromatic.get(index, False))
            or int(atom.formal_charge)
            != int(formal_charges.get(index, atom.formal_charge))
        )
        info = {
            "bond_order_method": BOND_ORDER_PERCEIVED_RDKIT_METHOD,
            "fallback_reason": "",
            "rdkit_used": True,
            "bond_order_rdkit_used": True,
            "bond_order_charge_used": int(charge_used),
            "rdkit_version": rdkit_version,
            "bond_order_changed_bond_count": int(changed_bonds),
            "bond_order_changed_atom_count": int(changed_atoms),
            "bond_order_charges_attempted": list(
                rdkit_result.get("charges_attempted", [int(charge_used)])
            ),
            "bond_order_rdkit_status": rdkit_status,
            "bond_order_rdkit_sanitized": True,
            "ligand_bond_order_method": BOND_ORDER_PERCEIVED_RDKIT_METHOD,
            "description": (
                "RDKit DetermineBondOrders ligand bond orders on heavy-atom "
                "input; original atom order and coordinates preserved"
            ),
            **_NON_VALIDATION_FLAGS,
        }
        return _derive_bond_order_system(
            ligand,
            coordinates,
            orders=orders,
            bond_aromatic=bond_aromatic,
            atom_aromatic=atom_aromatic,
            formal_charges=formal_charges,
            atom_explicit_h=rdkit_result.get("atom_explicit_h"),
            info=info,
            operation=(
                "perceive_ligand_bond_orders/"
                f"{BOND_ORDER_PERCEIVED_RDKIT_METHOD}"
            ),
        )

    heuristic_orders, heuristic_bond_aromatic, changed_bond_ids, _ = (
        _geometry_perceive_bond_orders(ligand, coordinates)
    )
    rdkit_version_fallback = rdkit_version
    sanitized_orders = heuristic_orders
    sanitized_bond_aromatic = heuristic_bond_aromatic
    sanitized_atom_aromatic: dict[int, bool] = {
        index: False for index in range(ligand.atom_count)
    }
    sanitized_formal_charges = {
        index: int(atom.formal_charge)
        for index, atom in enumerate(ligand.atoms)
    }
    rdkit_sanitized = False
    sanitize_error = ""
    try:
        from rdkit import Chem as _ChemForBondOrders  # type: ignore[import-not-found]
    except Exception as exc:
        sanitize_error = f"rdkit_import_failed: {type(exc).__name__}: {exc}"
        _ChemForBondOrders = None
    sanitized_atom_explicit_h: dict[int, int] = {}
    if _ChemForBondOrders is not None:
        try:
            (
                sanitized_orders,
                sanitized_bond_aromatic,
                sanitized_atom_aromatic,
                sanitized_formal_charges,
                sanitized_atom_explicit_h,
                rdkit_sanitized,
                sanitize_error,
            ) = _rdkit_system_from_bond_orders(
                ligand,
                coordinates,
                heuristic_orders,
                Chem=_ChemForBondOrders,
            )
        except Exception as exc:
            sanitize_error = f"{type(exc).__name__}: {exc}"
            sanitized_orders = heuristic_orders
            sanitized_bond_aromatic = heuristic_bond_aromatic
            sanitized_atom_aromatic = {
                index: False for index in range(ligand.atom_count)
            }
            sanitized_formal_charges = {
                index: int(atom.formal_charge)
                for index, atom in enumerate(ligand.atoms)
            }
            sanitized_atom_explicit_h = {}
            rdkit_sanitized = False
    if not rdkit_version_fallback:
        try:
            from rdkit import rdBase as _rdBaseForBondOrders  # type: ignore[import-not-found]
            rdkit_version_fallback = str(
                getattr(_rdBaseForBondOrders, "rdkitVersion", "") or ""
            )
        except Exception:
            rdkit_version_fallback = ""
    changed_bonds = sum(
        1
        for bond in ligand.bonds
        if not math.isclose(
            float(bond.order),
            float(sanitized_orders.get(int(bond.index), float(bond.order))),
            rel_tol=0.0,
            abs_tol=1.0e-6,
        )
        or bool(bond.aromatic)
        != bool(sanitized_bond_aromatic.get(int(bond.index), False))
    )
    changed_atoms = sum(
        1
        for index, atom in enumerate(ligand.atoms)
        if bool(atom.aromatic)
        != bool(sanitized_atom_aromatic.get(index, False))
        or int(atom.formal_charge)
        != int(sanitized_formal_charges.get(index, atom.formal_charge))
    )
    method = (
        BOND_ORDER_GEOMETRY_METHOD
        if changed_bonds > 0 or changed_atoms > 0
        else BOND_ORDER_PRESERVED_FALLBACK_METHOD
    )
    fallback_reason = rdkit_failure_reason
    if sanitize_error:
        fallback_reason = (
            f"{fallback_reason}; rdkit_aromaticity_sanitize_{sanitize_error}"
            if fallback_reason
            else f"rdkit_aromaticity_sanitize_{sanitize_error}"
        )
    info = {
        "bond_order_method": method,
        "fallback_reason": fallback_reason,
        "rdkit_used": False,
        "bond_order_rdkit_used": False,
        "bond_order_charge_used": None,
        "rdkit_version": rdkit_version_fallback,
        "bond_order_changed_bond_count": int(changed_bonds),
        "bond_order_changed_atom_count": int(changed_atoms),
        "bond_order_charges_attempted": _bond_order_charge_candidates(
            input_formal_total
        ),
        "bond_order_rdkit_status": rdkit_status,
        "bond_order_rdkit_sanitized": bool(rdkit_sanitized),
        "ligand_bond_order_method": method,
        "description": (
            "unvalidated deterministic geometry bond-order heuristic "
            "(carbonyl/imine/aromatic ring motifs); RDKit "
            "DetermineBondOrders unavailable or failed for heavy-atom-only "
            "input"
        ),
        **_NON_VALIDATION_FLAGS,
    }
    return _derive_bond_order_system(
        ligand,
        coordinates,
        orders=sanitized_orders,
        bond_aromatic=sanitized_bond_aromatic,
        atom_aromatic=sanitized_atom_aromatic,
        formal_charges=sanitized_formal_charges,
        atom_explicit_h=sanitized_atom_explicit_h,
        info=info,
        operation=f"perceive_ligand_bond_orders/{method}",
    )


def _rdkit_bond_type(Chem: Any, bond: Bond) -> Any:
    if bool(bond.aromatic):
        return Chem.BondType.AROMATIC
    order = float(bond.order)
    if math.isclose(order, 1.0, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.SINGLE
    if math.isclose(order, 2.0, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.DOUBLE
    if math.isclose(order, 3.0, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.TRIPLE
    if math.isclose(order, 1.5, rel_tol=0.0, abs_tol=1.0e-6):
        return Chem.BondType.AROMATIC
    raise ValueError(f"unsupported bond order {bond.order!r} for RDKit")


def _rdkit_mol_from_system(
    system: AllAtomSystem,
    Chem: Any,
    coordinates: Sequence[tuple[float, float, float]],
    *,
    sanitize: bool = True,
) -> Any:
    molecule = Chem.RWMol()
    conformer = Chem.Conformer(system.atom_count)
    for index, atom in enumerate(system.atoms):
        rd_atom = Chem.Atom(int(atom.atomic_number))
        rd_atom.SetFormalCharge(int(atom.formal_charge))
        if bool(atom.aromatic):
            rd_atom.SetIsAromatic(True)
        explicit_h_count = int(
            atom.metadata.get("rdkit_explicit_h_count", 0) or 0
        )
        if explicit_h_count > 0:
            rd_atom.SetNumExplicitHs(explicit_h_count)
        molecule.AddAtom(rd_atom)
        conformer.SetAtomPosition(index, coordinates[index])
    molecule.AddConformer(conformer, assignId=True)
    seen_pairs: set[tuple[int, int]] = set()
    for bond in system.bonds:
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        if not (
            0 <= first < system.atom_count
            and 0 <= second < system.atom_count
            and first != second
        ):
            raise ValueError("RDKit molecule requires valid bond endpoints")
        pair = tuple(sorted((first, second)))
        if pair in seen_pairs:
            raise ValueError("RDKit molecule requires unique bonds")
        seen_pairs.add(pair)
        bond_type = _rdkit_bond_type(Chem, bond)
        molecule.AddBond(first, second, bond_type)
        rd_bond = molecule.GetBondBetweenAtoms(first, second)
        if rd_bond is not None and bool(bond.aromatic):
            rd_bond.SetIsAromatic(True)
    mol = molecule.GetMol()
    if sanitize:
        Chem.SanitizeMol(mol)
    if mol.GetNumAtoms() != system.atom_count:
        raise ValueError("RDKit changed the ligand atom count")
    return mol


def _ligand_fallback_hydrogens(
    ligand: AllAtomSystem,
    coordinates: Sequence[tuple[float, float, float]],
    *,
    reason: str,
    bond_order_info: Mapping[str, Any] | None = None,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    original_atom_count = ligand.atom_count
    adjacency = _bond_adjacency(ligand)
    bond_order_sums = [0.0] * original_atom_count
    for bond in ligand.bonds:
        order = float(bond.order)
        if not math.isfinite(order) or order <= 0.0:
            raise ValueError("bond order must be finite and positive")
        first = int(bond.atom_i)
        second = int(bond.atom_j)
        bond_order_sums[first] += order
        bond_order_sums[second] += order
    existing_names_by_residue: dict[int, set[str]] = {
        int(residue.index): {
            ligand.atoms[int(atom_index)].name
            for atom_index in residue.atom_indices
        }
        for residue in ligand.residues
    }
    new_atoms: list[Atom] = []
    new_xyz: list[tuple[float, float, float]] = []
    new_pairs: list[tuple[int, int]] = []
    residue_new_indices: dict[int, list[int]] = {}
    for atom_index, atom in enumerate(ligand.atoms):
        element = atom.element
        if element not in _POLAR_DONOR_ELEMENTS:
            continue
        formal = int(atom.formal_charge)
        if element == "N":
            target_valence = 4 if formal > 0 else (2 if formal < 0 else 3)
            max_add = 2
        elif element == "O":
            target_valence = 1 if formal < 0 else 2
            max_add = 1
        else:  # S
            target_valence = 1 if formal < 0 else 2
            max_add = 1
        deficit = target_valence - bond_order_sums[atom_index]
        count = int(math.floor(deficit + 1.0e-6))
        if count <= 0:
            continue
        count = min(count, max_add)
        neighbor_indices = sorted(
            neighbor
            for neighbor in adjacency[atom_index]
            if ligand.atoms[neighbor].element not in _HYDROGEN_ELEMENTS
        )
        directions = _placement_directions(
            coordinates[atom_index],
            [coordinates[neighbor] for neighbor in neighbor_indices],
            count,
        )
        bond_length = 0.97 if element == "O" else 1.01
        residue_index = int(atom.residue_index)
        existing_names = existing_names_by_residue.setdefault(
            residue_index, set()
        )
        for direction in directions:
            hydrogen_index = original_atom_count + len(new_atoms)
            name = _unique_atom_name(existing_names, "H")
            new_atoms.append(
                _new_h_atom(
                    index=hydrogen_index,
                    name=name,
                    residue_index=residue_index,
                    parent_index=atom_index,
                    source="protonation_polar_valence_fallback",
                    method_id=LIGAND_FALLBACK_H_METHOD_ID,
                    atom_cls=molecular_types_for(ligand).Atom,
                )
            )
            new_xyz.append(
                _add_scaled(
                    coordinates[atom_index], direction, bond_length
                )
            )
            new_pairs.append((atom_index, hydrogen_index))
            residue_new_indices.setdefault(residue_index, []).append(
                hydrogen_index
            )

    atoms = tuple(
        replace(
            atom,
            metadata={
                key: value
                for key, value in atom.metadata.items()
                if key != "rdkit_explicit_h_count"
            },
        )
        for atom in ligand.atoms
    ) + tuple(new_atoms)
    bonds = _renumbered_bonds(ligand.bonds)
    for donor_index, hydrogen_index in new_pairs:
        bonds.append(
            _new_h_bond(
                index=len(bonds),
                donor_index=donor_index,
                hydrogen_index=hydrogen_index,
                source="protonation_polar_valence_fallback",
                method_id=LIGAND_FALLBACK_H_METHOD_ID,
                bond_cls=molecular_types_for(ligand).Bond,
            )
        )
    residues: list[Residue] = []
    for residue in ligand.residues:
        added_indices = residue_new_indices.get(int(residue.index))
        if added_indices:
            residues.append(
                replace(
                    residue,
                    atom_indices=tuple(
                        sorted(
                            (*residue.atom_indices, *added_indices)
                        )
                    ),
                )
            )
        else:
            residues.append(residue)
    updated_coordinates = _coordinates_with_appended(ligand, new_xyz)
    intermediate = replace(
        ligand,
        atoms=atoms,
        bonds=tuple(bonds),
        residues=tuple(residues),
        coordinates=updated_coordinates,
    )
    pairs = _collect_donor_h_pairs(
        intermediate, _coordinates_array(intermediate)
    )
    total_h = sum(
        1
        for atom in intermediate.atoms
        if atom.element in _HYDROGEN_ELEMENTS
    )
    metadata = {
        "ligand_added_h": len(new_atoms),
        "orig_atom_count": original_atom_count,
        "ligand_total_atoms": intermediate.atom_count,
        "ligand_total_h": int(total_h),
        "ligand_donors": len(pairs),
        "ligand_donor_h_pairs": pairs,
        "used_rdkit": False,
        "rdkit_version": "",
        "method_id": LIGAND_FALLBACK_H_METHOD_ID,
        "protonation_method_id": LIGAND_FALLBACK_H_METHOD_ID,
        "fallback_reason": reason,
        "bond_order_method": str(
            (bond_order_info or {}).get(
                "bond_order_method", BOND_ORDER_PRESERVED_METHOD
            )
        ),
        "bond_order_charge_used": (bond_order_info or {}).get(
            "bond_order_charge_used"
        ),
        "bond_order_rdkit_used": bool(
            (bond_order_info or {}).get("rdkit_used", False)
        ),
        "bond_order_rdkit_version": str(
            (bond_order_info or {}).get("rdkit_version", "")
        ),
        "bond_order_fallback_reason": str(
            (bond_order_info or {}).get("fallback_reason", "")
        ),
        "bond_order_changed_bond_count": int(
            (bond_order_info or {}).get(
                "bond_order_changed_bond_count", 0
            )
        ),
        "bond_order_rdkit_sanitized": bool(
            (bond_order_info or {}).get(
                "bond_order_rdkit_sanitized", False
            )
        ),
        "rdkit_used": bool(
            (bond_order_info or {}).get("rdkit_used", False)
        ),
        "ligand_bond_order_method": str(
            (bond_order_info or {}).get(
                "bond_order_method", BOND_ORDER_PRESERVED_METHOD
            )
        ),
        "chemically_validated": False,
        "scientifically_validated": False,
        "claim_safe": False,
        "description": (
            "unvalidated pure-Python polar valence-deficit hydrogen "
            "placement; RDKit path unavailable or failed"
        ),
    }
    updated = _derive_system(
        ligand,
        atoms=atoms,
        bonds=bonds,
        residues=residues,
        coordinates=updated_coordinates,
        updates=metadata,
        operation=LIGAND_FALLBACK_H_METHOD_ID,
    )
    return updated, metadata


def add_ligand_hydrogens(
    ligand: AllAtomSystem,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    """Add explicit hydrogens to a ligand, preserving original atom order."""

    if not isinstance(ligand, AllAtomSystem):
        raise TypeError("ligand must be an AllAtomSystem")
    if ligand.atom_count < 1:
        raise ValueError("ligand system must contain at least one atom")
    coordinates = _coordinates_array(ligand)
    original_atom_count = ligand.atom_count
    existing_h = sum(
        1 for atom in ligand.atoms if atom.element in _HYDROGEN_ELEMENTS
    )
    if existing_h > 0:
        updated_coordinates = _coordinates_with_appended(ligand, [])
        method_id = EXISTING_H_METHOD_ID
        pairs = _collect_donor_h_pairs(ligand, coordinates)
        metadata = {
            "ligand_added_h": 0,
            "orig_atom_count": original_atom_count,
            "ligand_total_atoms": original_atom_count,
            "ligand_total_h": int(existing_h),
            "ligand_donors": len(pairs),
            "ligand_donor_h_pairs": pairs,
            "used_rdkit": False,
            "rdkit_version": "",
            "method_id": method_id,
            "protonation_method_id": method_id,
            "fallback_reason": "",
            "bond_order_method": BOND_ORDER_PRESERVED_METHOD,
            "bond_order_charge_used": None,
            "bond_order_rdkit_used": False,
            "bond_order_rdkit_version": "",
            "bond_order_fallback_reason": "",
            "bond_order_changed_bond_count": 0,
            "bond_order_rdkit_sanitized": False,
            "rdkit_used": False,
            "ligand_bond_order_method": BOND_ORDER_PRESERVED_METHOD,
            "chemically_validated": False,
            "scientifically_validated": False,
            "claim_safe": False,
            "description": (
                "existing ligand explicit hydrogens preserved unchanged; "
                "no hydrogen addition applied"
            ),
        }
        updated = _derive_system(
            ligand,
            coordinates=updated_coordinates,
            updates={
                **metadata,
                "method_id": method_id,
            },
            operation=method_id,
        )
        return updated, metadata

    working_ligand, bond_order_info = perceive_ligand_bond_orders(ligand)
    bond_order_method = str(
        bond_order_info.get("bond_order_method", BOND_ORDER_PRESERVED_METHOD)
    )
    bond_order_fallback_reason = str(
        bond_order_info.get("fallback_reason", "")
    )
    method_id = LIGAND_RDKIT_ADD_H_METHOD_BASE_ID
    rdkit_version = ""
    used_rdkit = False
    fallback_reason = ""
    new_xyz: list[tuple[float, float, float]] = []
    parent_by_new_index: dict[int, int] = {}
    try:
        Chem, AllChem, rdkit_version = _load_rdkit()
        del AllChem
        molecule = _rdkit_mol_from_system(
            working_ligand, Chem, coordinates, sanitize=True
        )
        molecule_h = Chem.AddHs(molecule, addCoords=True)
        total_atoms = int(molecule_h.GetNumAtoms())
        if total_atoms < original_atom_count:
            raise ValueError("RDKit AddHs removed original atoms")
        rdkit_atoms = list(molecule_h.GetAtoms())
        for index in range(original_atom_count):
            input_atom = ligand.atoms[index]
            rd_atom = rdkit_atoms[index]
            if int(rd_atom.GetAtomicNum()) != int(input_atom.atomic_number):
                raise ValueError("RDKit AddHs changed original atom order")
        conformer = molecule_h.GetConformer(0)
        for index in range(original_atom_count, total_atoms):
            position = conformer.GetAtomPosition(index)
            xyz = (float(position.x), float(position.y), float(position.z))
            if not all(math.isfinite(value) for value in xyz):
                raise ValueError("RDKit AddHs produced non-finite coordinates")
            new_xyz.append(xyz)
        for rd_bond in molecule_h.GetBonds():
            first = int(rd_bond.GetBeginAtomIdx())
            second = int(rd_bond.GetEndAtomIdx())
            if first >= original_atom_count and second >= original_atom_count:
                raise ValueError("RDKit AddHs produced a new H-H bond")
            if first >= original_atom_count:
                parent_by_new_index[first] = second
            elif second >= original_atom_count:
                parent_by_new_index[second] = first
        expected_new = set(range(original_atom_count, total_atoms))
        if set(parent_by_new_index) != expected_new:
            raise ValueError("RDKit AddHs did not bond every new hydrogen")
        method_id = f"{LIGAND_RDKIT_ADD_H_METHOD_BASE_ID}/{rdkit_version}"
        used_rdkit = True
    except Exception as exc:  # optional dependency fails closed to fallback
        fallback_reason = (
            f"rdkit_unavailable_or_failed: {type(exc).__name__}: {exc}"
        )
        if bond_order_fallback_reason:
            fallback_reason = (
                f"{fallback_reason}; bond_order_perception: "
                f"{bond_order_fallback_reason}"
            )
        return _ligand_fallback_hydrogens(
            working_ligand,
            coordinates,
            reason=fallback_reason,
            bond_order_info=bond_order_info,
        )

    existing_names_by_residue: dict[int, set[str]] = {
        int(residue.index): {
            working_ligand.atoms[int(atom_index)].name
            for atom_index in residue.atom_indices
        }
        for residue in working_ligand.residues
    }
    new_atoms: list[Atom] = []
    new_pairs: list[tuple[int, int]] = []
    residue_new_indices: dict[int, list[int]] = {}
    for offset, xyz in enumerate(new_xyz):
        hydrogen_index = original_atom_count + offset
        parent_index = int(parent_by_new_index[hydrogen_index])
        parent_atom = working_ligand.atoms[parent_index]
        residue_index = int(parent_atom.residue_index)
        existing_names = existing_names_by_residue.setdefault(
            residue_index, set()
        )
        name = _unique_atom_name(existing_names, "H")
        new_atoms.append(
            _new_h_atom(
                index=hydrogen_index,
                name=name,
                residue_index=residue_index,
                parent_index=parent_index,
                source="protonation_rdkit_addhs",
                method_id=method_id,
                atom_cls=molecular_types_for(working_ligand).Atom,
            )
        )
        new_pairs.append((parent_index, hydrogen_index))
        residue_new_indices.setdefault(residue_index, []).append(
            hydrogen_index
        )

    atoms = tuple(
        replace(
            atom,
            metadata={
                key: value
                for key, value in atom.metadata.items()
                if key != "rdkit_explicit_h_count"
            },
        )
        for atom in working_ligand.atoms
    ) + tuple(new_atoms)
    bonds = _renumbered_bonds(working_ligand.bonds)
    for parent_index, hydrogen_index in new_pairs:
        bonds.append(
            _new_h_bond(
                index=len(bonds),
                donor_index=parent_index,
                hydrogen_index=hydrogen_index,
                source="protonation_rdkit_addhs",
                method_id=method_id,
                bond_cls=molecular_types_for(working_ligand).Bond,
            )
        )
    residues: list[Residue] = []
    for residue in working_ligand.residues:
        added_indices = residue_new_indices.get(int(residue.index))
        if added_indices:
            residues.append(
                replace(
                    residue,
                    atom_indices=tuple(
                        sorted(
                            (*residue.atom_indices, *added_indices)
                        )
                    ),
                )
            )
        else:
            residues.append(residue)
    updated_coordinates = _coordinates_with_appended(ligand, new_xyz)
    intermediate = replace(
        ligand,
        atoms=atoms,
        bonds=tuple(bonds),
        residues=tuple(residues),
        coordinates=updated_coordinates,
    )
    pairs = _collect_donor_h_pairs(
        intermediate, _coordinates_array(intermediate)
    )
    total_h = sum(
        1
        for atom in intermediate.atoms
        if atom.element in _HYDROGEN_ELEMENTS
    )
    metadata = {
        "ligand_added_h": len(new_atoms),
        "orig_atom_count": original_atom_count,
        "ligand_total_atoms": intermediate.atom_count,
        "ligand_total_h": int(total_h),
        "ligand_donors": len(pairs),
        "ligand_donor_h_pairs": pairs,
        "used_rdkit": True,
        "rdkit_version": rdkit_version,
        "method_id": method_id,
        "protonation_method_id": method_id,
        "fallback_reason": bond_order_fallback_reason,
        "bond_order_method": bond_order_method,
        "bond_order_charge_used": bond_order_info.get(
            "bond_order_charge_used"
        ),
        "bond_order_rdkit_used": bool(
            bond_order_info.get("rdkit_used", False)
        ),
        "bond_order_rdkit_version": str(
            bond_order_info.get("rdkit_version", "")
        ),
        "bond_order_fallback_reason": bond_order_fallback_reason,
        "bond_order_changed_bond_count": int(
            bond_order_info.get("bond_order_changed_bond_count", 0)
        ),
        "bond_order_rdkit_sanitized": bool(
            bond_order_info.get("bond_order_rdkit_sanitized", False)
        ),
        "rdkit_used": bool(bond_order_info.get("rdkit_used", False)),
        "ligand_bond_order_method": bond_order_method,
        "chemically_validated": False,
        "scientifically_validated": False,
        "claim_safe": False,
        "description": (
            "unvalidated RDKit AddHs explicit hydrogens appended after "
            "original atoms; original heavy coordinates preserved exactly"
        ),
    }
    updated = _derive_system(
        working_ligand,
        atoms=atoms,
        bonds=bonds,
        residues=residues,
        coordinates=updated_coordinates,
        updates=metadata,
        operation=method_id,
    )
    return updated, metadata


def _conserve_charges_uniform(
    raw_charges: Sequence[float],
    formal_charges: Sequence[int],
    elements: Sequence[str],
) -> tuple[float, ...]:
    if len(raw_charges) != len(formal_charges) or not raw_charges:
        raise ValueError("partial charge values are incomplete")
    target = float(sum(int(value) for value in formal_charges))
    charges = [float(value) for value in raw_charges]
    if any(not math.isfinite(value) for value in charges):
        raise ValueError("partial charge assignment produced non-finite values")
    residual = target - math.fsum(charges)
    correction_indices = [
        index
        for index, element in enumerate(elements)
        if element not in _HYDROGEN_ELEMENTS
    ]
    if not correction_indices:
        correction_indices = list(range(len(charges)))
    delta = residual / len(correction_indices)
    for index in correction_indices:
        charges[index] += delta
    rounding = target - math.fsum(charges)
    correction_index = max(
        correction_indices,
        key=lambda index: (abs(charges[index]), -index),
    )
    charges[correction_index] += rounding
    if any(not math.isfinite(value) for value in charges):
        raise ValueError("partial charge assignment produced non-finite values")
    observed = math.fsum(charges)
    if not math.isclose(observed, target, rel_tol=0.0, abs_tol=1.0e-8):
        raise ValueError("partial charges do not conserve formal charge")
    return tuple(charges)


def _receptor_raw_charges(
    system: AllAtomSystem,
    adjacency: Sequence[set[int]],
) -> list[float]:
    raw: list[float] = []
    for index, atom in enumerate(system.atoms):
        residue = system.residues[int(atom.residue_index)]
        standard = bool(
            residue.name in _STANDARD_AMINO_ACIDS
            and not residue.hetero
            and residue.entity_type == "polymer"
        )
        charge: float | None = None
        if standard:
            sidechain_table = _SIDECHAIN_CHARGES.get(residue.name, {})
            if atom.name in sidechain_table:
                charge = float(sidechain_table[atom.name])
            elif atom.name in _BACKBONE_CHARGES:
                charge = float(_BACKBONE_CHARGES[atom.name])
            elif atom.element in _HYDROGEN_ELEMENTS:
                charge = 0.0
            else:
                charge = float(
                    _RECEPTOR_FALLBACK_BASE_CHARGE.get(atom.element, 0.0)
                )
        else:
            if atom.element in _HYDROGEN_ELEMENTS:
                charge = 0.0
            else:
                charge = float(
                    _RECEPTOR_FALLBACK_BASE_CHARGE.get(atom.element, 0.0)
                )
        if atom.element in _HYDROGEN_ELEMENTS:
            attached_polar = any(
                system.atoms[neighbor].element in _POLAR_DONOR_ELEMENTS
                for neighbor in adjacency[index]
            )
            if attached_polar and not (0.25 <= charge <= 0.35):
                charge = 0.30
        raw.append(float(charge))
    return raw


def _ligand_fallback_charges(
    system: AllAtomSystem,
    adjacency: Sequence[set[int]],
) -> list[float]:
    raw: list[float] = []
    for index, atom in enumerate(system.atoms):
        element = atom.element
        if element in _HYDROGEN_ELEMENTS:
            attached_polar = any(
                system.atoms[neighbor].element in _POLAR_DONOR_ELEMENTS
                for neighbor in adjacency[index]
            )
            raw.append(0.30 if attached_polar else 0.0)
        else:
            raw.append(
                float(_LIGAND_FALLBACK_BASE_CHARGE.get(element, 0.0))
            )
    return raw


def _build_charged_system(
    system: AllAtomSystem,
    *,
    charges: Sequence[float],
    method_id: str,
    role: str,
    extra_metadata: Mapping[str, Any],
) -> tuple[AllAtomSystem, str]:
    formal_charges = [int(atom.formal_charge) for atom in system.atoms]
    assignment_sha256 = _canonical_sha256(
        {
            "method_id": method_id,
            "role": role,
            "formal_charges": formal_charges,
            "partial_charge_binary64_hex": [
                float(value).hex() for value in charges
            ],
        }
    )
    from json.encoder import encode_basestring_ascii as _json_str
    from betelgeuze_engine_v2.stack_round3_list_compat import FrozenDict

    method_id_json = _json_str(method_id)
    sha_json = _json_str(assignment_sha256)
    _PDB_KEYS = frozenset(
        (
            "occupancy_original",
            "occupancy_policy_applied",
            "pdb_record",
            "source_atom_ordinal",
            "source_line",
        )
    )
    atoms: list[Atom] = []
    for atom, charge in zip(system.atoms, charges, strict=True):
        base_meta = atom.metadata
        if base_meta and getattr(base_meta, "_bgz_immut", False):
            fd = FrozenDict(
                {
                    **base_meta,
                    "partial_charge_method_id": method_id,
                    "partial_charge_assignment_sha256": assignment_sha256,
                    "partial_charge_scientifically_validated": False,
                    "chemically_validated": False,
                    "scientifically_validated": False,
                    "claim_safe": False,
                }
            )
            object.__setattr__(fd, "_bgz_immut", True)
            if len(base_meta) == 5 and base_meta.keys() == _PDB_KEYS:
                oo = base_meta["occupancy_original"]
                oo_j = "null" if oo is None else f'{{"$float_hex":"{oo.hex()}"}}'
                oo_i = "N" if oo is None else oo.hex()
                opa = base_meta["occupancy_policy_applied"]
                pr = base_meta["pdb_record"]
                sao = base_meta["source_atom_ordinal"]
                sl = base_meta["source_line"]
                object.__setattr__(
                    fd,
                    "_bgz_canon_json",
                    f'{{"chemically_validated":false,"claim_safe":false,'
                    f'"occupancy_original":{oo_j},"occupancy_policy_applied":"{opa}",'
                    f'"partial_charge_assignment_sha256":{sha_json},'
                    f'"partial_charge_method_id":{method_id_json},'
                    f'"partial_charge_scientifically_validated":false,'
                    f'"pdb_record":"{pr}","scientifically_validated":false,'
                    f'"source_atom_ordinal":{sao},"source_line":{sl}}}',
                )
                object.__setattr__(
                    fd,
                    "_bgz_int_tok",
                    f"chemically_validated=F|claim_safe=F|"
                    f"occupancy_original={oo_i}|occupancy_policy_applied={opa}|"
                    f"partial_charge_assignment_sha256={assignment_sha256}|"
                    f"partial_charge_method_id={method_id}|"
                    f"partial_charge_scientifically_validated=F|"
                    f"pdb_record={pr}|scientifically_validated=F|"
                    f"source_atom_ordinal={sao}|source_line={sl}",
                )
            atom_metadata: Any = fd
        else:
            atom_metadata = {
                **dict(base_meta),
                "partial_charge_method_id": method_id,
                "partial_charge_assignment_sha256": assignment_sha256,
                "partial_charge_scientifically_validated": False,
                "chemically_validated": False,
                "scientifically_validated": False,
                "claim_safe": False,
            }
        atoms.append(
            type(atom)(
                index=atom.index,
                name=atom.name,
                element=atom.element,
                atomic_number=atom.atomic_number,
                residue_index=atom.residue_index,
                formal_charge=atom.formal_charge,
                partial_charge_e=float(charge),
                mass_da=atom.mass_da,
                isotope_mass_number=atom.isotope_mass_number,
                serial=atom.serial,
                altloc=atom.altloc,
                occupancy=atom.occupancy,
                b_factor=atom.b_factor,
                aromatic=atom.aromatic,
                stereo=atom.stereo,
                metadata=atom_metadata,
            )
        )
    info = {
        "method_id": method_id,
        "partial_charge_method_id": method_id,
        "role": role,
        "atom_count": system.atom_count,
        "formal_charge_total": int(sum(formal_charges)),
        "partial_charge_sum": float(math.fsum(charges)),
        "partial_charge_assignment_sha256": assignment_sha256,
        **dict(extra_metadata),
        "chemically_validated": False,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    updated = _derive_system(
        system,
        atoms=atoms,
        coordinates=clone_like(system.coordinates),
        updates=info,
        operation=method_id,
    )
    return updated, assignment_sha256


def assign_protonated_polar_charges(
    system: AllAtomSystem,
    *,
    role: str,
    protonation_info: Mapping[str, Any] | None = None,
) -> tuple[AllAtomSystem, dict[str, Any]]:
    """Assign complete, finite, formal-charge-conserving partial charges."""

    if not isinstance(system, AllAtomSystem):
        raise TypeError("system must be an AllAtomSystem")
    if system.atom_count < 1:
        raise ValueError("system must contain at least one atom")
    normalized_role = str(role or "").strip().lower()
    if normalized_role not in {"receptor", "ligand"}:
        raise ValueError("role must be 'receptor' or 'ligand'")
    if protonation_info is not None and not isinstance(
        protonation_info, Mapping
    ):
        raise TypeError("protonation_info must be a mapping or None")
    formal_charges = [int(atom.formal_charge) for atom in system.atoms]
    elements = [atom.element for atom in system.atoms]
    adjacency = _bond_adjacency(system)
    charge_context = {
        "protonation_info_method_id": (
            ""
            if protonation_info is None
            else str(protonation_info.get("method_id", ""))
        ),
    }
    if normalized_role == "receptor":
        raw = _receptor_raw_charges(system, adjacency)
        charges = _conserve_charges_uniform(
            raw, formal_charges, elements
        )
        method_id = RECEPTOR_CHARGE_METHOD_ID
        extra_metadata = {
            **charge_context,
            "used_rdkit": False,
            "rdkit_version": "",
            "fallback_reason": "",
            "description": (
                "unvalidated standard amino-acid polar partial-charge table "
                "with deterministic formal-charge conservation; not a "
                "calibrated force field"
            ),
        }
        charged, _ = _build_charged_system(
            system,
            charges=charges,
            method_id=method_id,
            role=normalized_role,
            extra_metadata=extra_metadata,
        )
        info = {
            "method_id": method_id,
            "partial_charge_method_id": method_id,
            "role": normalized_role,
            "atom_count": system.atom_count,
            "formal_charge_total": int(sum(formal_charges)),
            "partial_charge_sum": float(math.fsum(charges)),
            "partial_charge_assignment_sha256": charged.metadata[
                "partial_charge_assignment_sha256"
            ],
            **extra_metadata,
            "chemically_validated": False,
            "scientifically_validated": False,
            "claim_safe": False,
        }
        return charged, info

    coordinates = _coordinates_array(system)
    method_id = LIGAND_RDKIT_GASTEIGER_METHOD_BASE_ID
    rdkit_version = ""
    used_rdkit = False
    fallback_reason = ""
    charges: tuple[float, ...] | None = None
    try:
        Chem, AllChem, rdkit_version = _load_rdkit()
        molecule = _rdkit_mol_from_system(
            system, Chem, coordinates, sanitize=True
        )
        AllChem.ComputeGasteigerCharges(
            molecule,
            nIter=RDKIT_GASTEIGER_ITERATIONS,
            throwOnParamFailure=True,
        )
        rdkit_atoms = list(molecule.GetAtoms())
        if len(rdkit_atoms) != system.atom_count:
            raise ValueError("RDKit Gasteiger changed the atom count")
        raw_charges: list[float] = []
        for index, rd_atom in enumerate(rdkit_atoms):
            if int(rd_atom.GetAtomicNum()) != int(
                system.atoms[index].atomic_number
            ):
                raise ValueError("RDKit Gasteiger changed atom order")
            if not rd_atom.HasProp("_GasteigerCharge"):
                raise ValueError("RDKit Gasteiger charge missing")
            value = float(rd_atom.GetProp("_GasteigerCharge"))
            if rd_atom.HasProp("_GasteigerHCharge"):
                value += float(rd_atom.GetProp("_GasteigerHCharge"))
            if not math.isfinite(value):
                raise ValueError(
                    "RDKit Gasteiger produced non-finite charges"
                )
            raw_charges.append(value)
        charges = _conserve_charges_uniform(
            raw_charges, formal_charges, elements
        )
        method_id = (
            f"{LIGAND_RDKIT_GASTEIGER_METHOD_BASE_ID}/{rdkit_version}"
        )
        used_rdkit = True
    except Exception as exc:  # optional dependency fails closed
        fallback_reason = (
            f"rdkit_unavailable_or_failed: {type(exc).__name__}: {exc}"
        )
        raw = _ligand_fallback_charges(system, adjacency)
        charges = _conserve_charges_uniform(
            raw, formal_charges, elements
        )
        method_id = LIGAND_FALLBACK_CHARGE_METHOD_ID
        used_rdkit = False
        rdkit_version = ""

    assert charges is not None
    extra_metadata = {
        **charge_context,
        "used_rdkit": used_rdkit,
        "rdkit_version": rdkit_version,
        "rdkit_gasteiger_iterations": RDKIT_GASTEIGER_ITERATIONS,
        "fallback_reason": fallback_reason,
        "description": (
            "unvalidated RDKit Gasteiger 12-iteration partial charges with "
            "formal-charge conservation"
            if used_rdkit
            else "unvalidated polar-proxy ligand partial charges with "
            "formal-charge conservation; RDKit path unavailable or failed"
        ),
    }
    charged, assignment_sha256 = _build_charged_system(
        system,
        charges=charges,
        method_id=method_id,
        role=normalized_role,
        extra_metadata=extra_metadata,
    )
    info = {
        "method_id": method_id,
        "partial_charge_method_id": method_id,
        "role": normalized_role,
        "atom_count": system.atom_count,
        "formal_charge_total": int(sum(formal_charges)),
        "partial_charge_sum": float(math.fsum(charges)),
        "partial_charge_assignment_sha256": assignment_sha256,
        **extra_metadata,
        "chemically_validated": False,
        "scientifically_validated": False,
        "claim_safe": False,
    }
    return charged, info


def protonate_docking_systems(
    receptor: AllAtomSystem,
    ligand: AllAtomSystem,
    *,
    pocket_center: Sequence[float] | Any | None = None,
    pocket_radius_angstrom: float = 15.0,
) -> tuple[AllAtomSystem, AllAtomSystem, dict[str, Any]]:
    """Compose receptor/ligand hydrogen addition and polar charges in order."""

    receptor_h, receptor_h_info = add_receptor_polar_hydrogens(
        receptor,
        pocket_center=pocket_center,
        pocket_radius_angstrom=pocket_radius_angstrom,
    )
    ligand_h, ligand_h_info = add_ligand_hydrogens(ligand)
    receptor_charged, receptor_charge_info = assign_protonated_polar_charges(
        receptor_h,
        role="receptor",
        protonation_info=receptor_h_info,
    )
    ligand_charged, ligand_charge_info = assign_protonated_polar_charges(
        ligand_h,
        role="ligand",
        protonation_info=ligand_h_info,
    )
    ligand_bond_order_method = str(
        ligand_h_info.get(
            "bond_order_method", BOND_ORDER_PRESERVED_METHOD
        )
    )
    metadata = {
        "receptor_protonation": receptor_h_info,
        "ligand_protonation": ligand_h_info,
        "receptor_charges": receptor_charge_info,
        "ligand_charges": ligand_charge_info,
        "receptor_added_h": receptor_h_info["receptor_added_h"],
        "ligand_added_h": ligand_h_info["ligand_added_h"],
        "receptor_donors": receptor_h_info["receptor_donors"],
        "ligand_donors": ligand_h_info["ligand_donors"],
        "receptor_method_id": receptor_charge_info["method_id"],
        "ligand_method_id": ligand_charge_info["method_id"],
        "ligand_bond_order_method": ligand_bond_order_method,
        "bond_order_method": ligand_bond_order_method,
        "bond_order_charge_used": ligand_h_info.get(
            "bond_order_charge_used"
        ),
        "bond_order_fallback_reason": ligand_h_info.get(
            "bond_order_fallback_reason",
            ligand_h_info.get("fallback_reason", ""),
        ),
        "method_id": (
            f"{receptor_charge_info['method_id']}+"
            f"{ligand_charge_info['method_id']}"
        ),
        **_NON_VALIDATION_FLAGS,
        "description": (
            "unvalidated deterministic docking protonation and polar-charge "
            "composition; not a chemistry or scientific validation claim"
        ),
    }
    return receptor_charged, ligand_charged, metadata


__all__ = [
    "BOND_ORDER_GEOMETRY_METHOD",
    "BOND_ORDER_PERCEIVED_RDKIT_METHOD",
    "BOND_ORDER_PRESERVED_FALLBACK_METHOD",
    "BOND_ORDER_PRESERVED_METHOD",
    "EXISTING_H_METHOD_ID",
    "LIGAND_FALLBACK_CHARGE_METHOD_ID",
    "LIGAND_FALLBACK_H_METHOD_ID",
    "LIGAND_RDKIT_ADD_H_METHOD_BASE_ID",
    "LIGAND_RDKIT_GASTEIGER_METHOD_BASE_ID",
    "RECEPTOR_CHARGE_METHOD_ID",
    "RECEPTOR_H_METHOD_ID",
    "add_ligand_hydrogens",
    "add_receptor_polar_hydrogens",
    "assign_protonated_polar_charges",
    "perceive_ligand_bond_orders",
    "protonate_docking_systems",
]
