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
import json
import math
from typing import Any, Mapping, Sequence

import torch

from betelgeuze_engine_v2.molecular.models import AllAtomSystem, Atom, Bond, Residue
from betelgeuze_engine_v2.molecular.validation import require_valid_all_atom_system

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
    if isinstance(value, torch.Tensor):
        flat = value.detach().to(device="cpu", dtype=torch.float64).reshape(-1)
        if flat.numel() != 3:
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
    if not isinstance(system.coordinates, torch.Tensor):
        raise TypeError("system coordinates must be a torch.Tensor")
    if system.coordinates.ndim != 3 or system.coordinates.shape[-1] != 3:
        raise ValueError("system coordinates must have shape [M, N, 3]")
    if int(system.coordinates.shape[1]) != system.atom_count:
        raise ValueError("system coordinate atom count does not match topology")
    rows = (
        system.coordinates[0]
        .detach()
        .to(device="cpu", dtype=torch.float64)
        .tolist()
    )
    result: list[tuple[float, float, float]] = []
    for row in rows:
        values = (float(row[0]), float(row[1]), float(row[2]))
        if not all(math.isfinite(item) for item in values):
            raise ValueError("system coordinates must be finite")
        result.append(values)
    return result


def _coordinates_with_appended(
    system: AllAtomSystem,
    new_xyz: Sequence[tuple[float, float, float]],
) -> torch.Tensor:
    old = (
        system.coordinates.detach()
        .to(device="cpu", dtype=torch.float64)
        .clone()
    )
    if not new_xyz:
        return old.contiguous()
    added = torch.tensor(new_xyz, dtype=torch.float64)
    if not bool(torch.isfinite(added).all().item()):
        raise ValueError("new atom coordinates must be finite")
    expanded = added.unsqueeze(0).expand(old.shape[0], -1, -1)
    return torch.cat((old, expanded), dim=1).contiguous()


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
            distance = _distance(coordinates[index], coordinates[other_index])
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
    coordinates: torch.Tensor | None = None,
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
            system.coordinates.detach().clone().contiguous()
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
        renumbered.append(replace(bond, index=index))
    return renumbered


def _new_h_bond(
    *,
    index: int,
    donor_index: int,
    hydrogen_index: int,
    source: str,
    method_id: str,
) -> Bond:
    first, second = sorted((int(donor_index), int(hydrogen_index)))
    return Bond(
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
) -> Atom:
    return Atom(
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
) -> list[int]:
    donor_atom = system.atoms[atom_index]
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
        distance = _distance(coordinates[atom_index], coordinates[other_index])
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
        distance = _distance(nitrogen_position, coordinates[carbon])
        if distance <= 2.0:
            return carbon
    return None


def add_receptor_polar_hydrogens(
    receptor: AllAtomSystem,
    *,
    pocket_center: Sequence[float] | torch.Tensor | None = None,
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
        pairs = _collect_donor_h_pairs(receptor, coordinates)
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
            )
        )
    residues: list[Residue] = []
    for residue in receptor.residues:
        added_indices = residue_new_indices.get(int(residue.index))
        if added_indices:
            residues.append(
                replace(
                    residue,
                    atom_indices=tuple(residue.atom_indices)
                    + tuple(added_indices),
                )
            )
        else:
            residues.append(residue)
    updated_coordinates = _coordinates_with_appended(receptor, new_xyz)
    intermediate = replace(
        receptor,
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

    atoms = tuple(ligand.atoms) + tuple(new_atoms)
    bonds = _renumbered_bonds(ligand.bonds)
    for donor_index, hydrogen_index in new_pairs:
        bonds.append(
            _new_h_bond(
                index=len(bonds),
                donor_index=donor_index,
                hydrogen_index=hydrogen_index,
                source="protonation_polar_valence_fallback",
                method_id=LIGAND_FALLBACK_H_METHOD_ID,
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
            ligand, Chem, coordinates, sanitize=True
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
        return _ligand_fallback_hydrogens(
            ligand,
            coordinates,
            reason=fallback_reason,
        )

    existing_names_by_residue: dict[int, set[str]] = {
        int(residue.index): {
            ligand.atoms[int(atom_index)].name
            for atom_index in residue.atom_indices
        }
        for residue in ligand.residues
    }
    new_atoms: list[Atom] = []
    new_pairs: list[tuple[int, int]] = []
    residue_new_indices: dict[int, list[int]] = {}
    for offset, xyz in enumerate(new_xyz):
        hydrogen_index = original_atom_count + offset
        parent_index = int(parent_by_new_index[hydrogen_index])
        parent_atom = ligand.atoms[parent_index]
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
            )
        )
        new_pairs.append((parent_index, hydrogen_index))
        residue_new_indices.setdefault(residue_index, []).append(
            hydrogen_index
        )

    atoms = tuple(ligand.atoms) + tuple(new_atoms)
    bonds = _renumbered_bonds(ligand.bonds)
    for parent_index, hydrogen_index in new_pairs:
        bonds.append(
            _new_h_bond(
                index=len(bonds),
                donor_index=parent_index,
                hydrogen_index=hydrogen_index,
                source="protonation_rdkit_addhs",
                method_id=method_id,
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
        "used_rdkit": True,
        "rdkit_version": rdkit_version,
        "method_id": method_id,
        "protonation_method_id": method_id,
        "fallback_reason": "",
        "chemically_validated": False,
        "scientifically_validated": False,
        "claim_safe": False,
        "description": (
            "unvalidated RDKit AddHs explicit hydrogens appended after "
            "original atoms; original heavy coordinates preserved exactly"
        ),
    }
    updated = _derive_system(
        ligand,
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
    atoms: list[Atom] = []
    for atom, charge in zip(system.atoms, charges, strict=True):
        atom_metadata = {
            **dict(atom.metadata),
            "partial_charge_method_id": method_id,
            "partial_charge_assignment_sha256": assignment_sha256,
            "partial_charge_scientifically_validated": False,
            "chemically_validated": False,
            "scientifically_validated": False,
            "claim_safe": False,
        }
        atoms.append(
            replace(
                atom,
                partial_charge_e=float(charge),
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
        coordinates=system.coordinates.detach().clone().contiguous(),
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
    pocket_center: Sequence[float] | torch.Tensor | None = None,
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
    "protonate_docking_systems",
]
