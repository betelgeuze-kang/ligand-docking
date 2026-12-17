"""Pair-level diagnostics for a placed pose: clashes, contacts and hydrogen bonds.

R6-P2 does not change how a pose is scored.  It makes the score *explainable*: for one
pose, which ligand atom overlaps which receptor atom by how much, which donor points at
which acceptor with which D-H...A angle, and how much harmonic strain the ligand's own
hydrogens carry.  Those are exactly the quantities G2-3B had to reconstruct by hand after
the fact, and having them as first-class rows means the next diagnostic round starts from
evidence instead of from a script.

The module is deliberately conservative:

* radii and floors are named constants in one place, not scattered magic numbers;
* every row carries the geometry that produced it, so a reader can recompute the decision;
* the hydrogen-bond model is reported as a *directional* weight and never folded into a
  production score.  R6's scoring change is explicitly out of scope until an independent
  multi-target validation (R7) exists;
* the internal-strain terms reuse :class:`JointRelaxationConfig` constants so the
  diagnostics and the relaxation stage cannot disagree about what "strain" means.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from betelgeuze_engine_v2.docking.hydrogen_geometry import (
    REFERENCE_H_BOND_LENGTH_ANGSTROM,
    REFERENCE_H_X_H_ANGLE_DEGREES,
)
from betelgeuze_engine_v2.docking.joint_hydrogen_relaxation import (
    ENERGY_TERM_NAMES,
    HYDROGEN_ATOMIC_NUMBER,
    JointRelaxationConfig,
)

__all__ = [
    "PAIR_DIAGNOSTIC_CONTRACT",
    "PairDiagnosticConfig",
    "PairDiagnosticError",
    "PairInteraction",
    "PosePairDiagnostics",
    "decompose_pose_interactions",
    "summarise_diagnostics",
]

#: Contract string carried by every diagnostics payload produced here.
PAIR_DIAGNOSTIC_CONTRACT = "pose-pair-diagnostics/1.0.0"

#: Van der Waals radii in angstrom, keyed by atomic number.  Only elements that actually
#: appear in docked ligands and protein pockets are listed; anything else is an error,
#: because a silent fallback radius would make every overlap number untrustworthy.
VDW_RADII_ANGSTROM: dict[int, float] = {
    1: 1.20,
    6: 1.70,
    7: 1.55,
    8: 1.52,
    9: 1.47,
    15: 1.80,
    16: 1.80,
    17: 1.75,
    35: 1.85,
    53: 1.98,
}

#: Donors in the ligand and acceptors in the receptor for this diagnostic (O/N/F/S).
HYDROGEN_BOND_DONOR_ELEMENTS = frozenset({7, 8, 16})
HYDROGEN_BOND_ACCEPTOR_ELEMENTS = frozenset({7, 8, 9, 16})

PAIR_CLASSES = ("vdw_clash", "vdw_contact", "hydrogen_bond")


class PairDiagnosticError(ValueError):
    """Raised when a pose cannot be decomposed without guessing."""


def _finite(value: object, *, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PairDiagnosticError(f"{label} must be a real number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise PairDiagnosticError(f"{label} must be finite, got {value!r}")
    return number


def _positive(value: object, *, label: str) -> float:
    number = _finite(value, label=label)
    if number <= 0.0:
        raise PairDiagnosticError(f"{label} must be positive, got {number!r}")
    return number


def _elements(value: Sequence[int], *, label: str) -> tuple[int, ...]:
    numbers = tuple(int(number) for number in value)
    for number in numbers:
        if number not in VDW_RADII_ANGSTROM:
            raise PairDiagnosticError(
                f"{label} contains element {number} which has no tabulated van der Waals radius"
            )
    return numbers


def _points(value: Sequence[Sequence[float]], *, count: int, label: str) -> tuple[tuple[float, float, float], ...]:
    rows = tuple(tuple(_finite(axis, label=f"{label}[{index}]") for axis in row) for index, row in enumerate(value))
    if len(rows) != count:
        raise PairDiagnosticError(f"{label} has {len(rows)} rows for {count} atoms")
    for row in rows:
        if len(row) != 3:
            raise PairDiagnosticError(f"{label} rows must be 3-dimensional, got {len(row)}")
    return rows


def _bonds(value: Iterable[Sequence[int]], *, count: int, label: str) -> tuple[tuple[int, int], ...]:
    rows: list[tuple[int, int]] = []
    for entry in value:
        pair = tuple(int(index) for index in entry)
        if len(pair) != 2 or pair[0] == pair[1]:
            raise PairDiagnosticError(f"{label} entry {entry!r} is not a distinct atom pair")
        for index in pair:
            if index < 0 or index >= count:
                raise PairDiagnosticError(f"{label} entry {entry!r} is out of range")
        rows.append(pair)
    return tuple(rows)


def _distance(first: Sequence[float], second: Sequence[float]) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(first, second)))


def _angle_degrees(first: Sequence[float], vertex: Sequence[float], second: Sequence[float]) -> float:
    first_vector = [a - v for a, v in zip(first, vertex)]
    second_vector = [a - v for a, v in zip(second, vertex)]
    first_norm = math.sqrt(sum(value * value for value in first_vector))
    second_norm = math.sqrt(sum(value * value for value in second_vector))
    if first_norm <= 0.0 or second_norm <= 0.0:
        raise PairDiagnosticError("cannot measure an angle between coincident atoms")
    cosine = sum(a * b for a, b in zip(first_vector, second_vector)) / (first_norm * second_norm)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


@dataclass(frozen=True)
class PairDiagnosticConfig:
    """Cutoffs that decide which rows exist.  Radii live in :data:`VDW_RADII_ANGSTROM`."""

    vdw_cutoff_angstrom: float = 4.5
    clash_overlap_angstrom: float = 0.4
    hydrogen_bond_max_distance_angstrom: float = 2.5
    hydrogen_bond_min_angle_degrees: float = 120.0
    h_h_floor_angstrom: float = 1.6
    #: Weight applied to a hydrogen bond that passes the distance and angle gates.  The
    #: weight is reported per row; nothing here re-ranks or re-scores a pose.
    hydrogen_bond_weight: float = 1.0

    def __post_init__(self) -> None:
        for name in (
            "vdw_cutoff_angstrom",
            "clash_overlap_angstrom",
            "hydrogen_bond_max_distance_angstrom",
            "hydrogen_bond_min_angle_degrees",
            "h_h_floor_angstrom",
        ):
            object.__setattr__(self, name, _positive(getattr(self, name), label=name))
        weight = _finite(self.hydrogen_bond_weight, label="hydrogen_bond_weight")
        if weight < 0.0:
            raise PairDiagnosticError("hydrogen_bond_weight must not be negative")
        object.__setattr__(self, "hydrogen_bond_weight", weight)

    def to_dict(self) -> dict[str, float]:
        return {
            "vdw_cutoff_angstrom": self.vdw_cutoff_angstrom,
            "clash_overlap_angstrom": self.clash_overlap_angstrom,
            "hydrogen_bond_max_distance_angstrom": self.hydrogen_bond_max_distance_angstrom,
            "hydrogen_bond_min_angle_degrees": self.hydrogen_bond_min_angle_degrees,
            "h_h_floor_angstrom": self.h_h_floor_angstrom,
            "hydrogen_bond_weight": self.hydrogen_bond_weight,
        }


@dataclass(frozen=True)
class PairInteraction:
    """One ligand-atom / receptor-atom row, with the geometry that produced it."""

    pair_class: str
    ligand_atom: int
    receptor_atom: int
    ligand_element: int
    receptor_element: int
    distance_angstrom: float
    overlap_angstrom: float | None = None
    angle_degrees: float | None = None
    directional_weight: float = 1.0

    def __post_init__(self) -> None:
        if self.pair_class not in PAIR_CLASSES:
            raise PairDiagnosticError(f"pair_class must be one of {PAIR_CLASSES}, got {self.pair_class!r}")
        for name in ("ligand_atom", "receptor_atom", "ligand_element", "receptor_element"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise PairDiagnosticError(f"{name} must be a nonnegative integer, got {value!r}")
        _positive(self.distance_angstrom, label="distance_angstrom")
        if self.overlap_angstrom is not None:
            _finite(self.overlap_angstrom, label="overlap_angstrom")
        if self.angle_degrees is not None:
            angle = _finite(self.angle_degrees, label="angle_degrees")
            if angle < 0.0 or angle > 180.0:
                raise PairDiagnosticError(f"angle_degrees must be within [0, 180], got {angle!r}")
        if _finite(self.directional_weight, label="directional_weight") < 0.0:
            raise PairDiagnosticError("directional_weight must not be negative")

    def to_dict(self) -> dict[str, object]:
        return {
            "pair_class": self.pair_class,
            "ligand_atom": self.ligand_atom,
            "receptor_atom": self.receptor_atom,
            "ligand_element": self.ligand_element,
            "receptor_element": self.receptor_element,
            "distance_angstrom": self.distance_angstrom,
            "overlap_angstrom": self.overlap_angstrom,
            "angle_degrees": self.angle_degrees,
            "directional_weight": self.directional_weight,
        }


@dataclass(frozen=True)
class PosePairDiagnostics:
    """The whole decomposition of one pose."""

    interactions: tuple[PairInteraction, ...]
    counts: Mapping[str, int]
    internal_strain_terms: Mapping[str, float]
    ligand_atom_count: int
    receptor_atom_count: int
    config: PairDiagnosticConfig
    contract: str = PAIR_DIAGNOSTIC_CONTRACT

    def __post_init__(self) -> None:
        for name in ("ligand_atom_count", "receptor_atom_count"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise PairDiagnosticError(f"{name} must be a nonnegative integer")
        for name in PAIR_CLASSES:
            if name not in self.counts:
                raise PairDiagnosticError(f"counts is missing the {name!r} class")
        for name in ENERGY_TERM_NAMES:
            if name not in self.internal_strain_terms:
                raise PairDiagnosticError(f"internal_strain_terms is missing {name!r}")

    @property
    def total_internal_strain_kj_mol(self) -> float:
        return float(sum(self.internal_strain_terms.values()))

    def interactions_of(self, pair_class: str) -> tuple[PairInteraction, ...]:
        if pair_class not in PAIR_CLASSES:
            raise PairDiagnosticError(f"unknown pair class {pair_class!r}")
        return tuple(row for row in self.interactions if row.pair_class == pair_class)

    def to_dict(self) -> dict[str, object]:
        return {
            "contract": self.contract,
            "counts": dict(self.counts),
            "ligand_atom_count": self.ligand_atom_count,
            "receptor_atom_count": self.receptor_atom_count,
            "total_internal_strain_kj_mol": self.total_internal_strain_kj_mol,
            "internal_strain_terms": dict(self.internal_strain_terms),
            "interactions": [row.to_dict() for row in self.interactions],
            "config": self.config.to_dict(),
        }


def decompose_pose_interactions(
    *,
    ligand_coordinates: Sequence[Sequence[float]],
    ligand_atomic_numbers: Sequence[int],
    ligand_bonds: Iterable[Sequence[int]],
    receptor_coordinates: Sequence[Sequence[float]],
    receptor_atomic_numbers: Sequence[int],
    config: PairDiagnosticConfig | None = None,
) -> PosePairDiagnostics:
    """Decompose one pose into clash, contact and hydrogen-bond rows."""
    settings = config if config is not None else PairDiagnosticConfig()
    ligand_elements = _elements(ligand_atomic_numbers, label="ligand_atomic_numbers")
    receptor_elements = _elements(receptor_atomic_numbers, label="receptor_atomic_numbers")
    ligand_points = _points(ligand_coordinates, count=len(ligand_elements), label="ligand_coordinates")
    receptor_points = _points(
        receptor_coordinates, count=len(receptor_elements), label="receptor_coordinates"
    )
    bonds = _bonds(ligand_bonds, count=len(ligand_elements), label="ligand_bonds")

    parents: dict[int, int] = {}
    for first, second in bonds:
        for hydrogen, heavy in ((first, second), (second, first)):
            if ligand_elements[hydrogen] == HYDROGEN_ATOMIC_NUMBER and ligand_elements[heavy] != HYDROGEN_ATOMIC_NUMBER:
                if hydrogen in parents and parents[hydrogen] != heavy:
                    raise PairDiagnosticError(f"ligand hydrogen {hydrogen} is bonded to two heavy atoms")
                parents[hydrogen] = heavy
    donors = {
        hydrogen: heavy
        for hydrogen, heavy in parents.items()
        if ligand_elements[heavy] in HYDROGEN_BOND_DONOR_ELEMENTS
    }

    interactions: list[PairInteraction] = []
    counts = {name: 0 for name in PAIR_CLASSES}
    for ligand_index, ligand_point in enumerate(ligand_points):
        ligand_radius = VDW_RADII_ANGSTROM[ligand_elements[ligand_index]]
        for receptor_index, receptor_point in enumerate(receptor_points):
            distance = _distance(ligand_point, receptor_point)
            if distance > settings.vdw_cutoff_angstrom:
                continue
            partner_radius = VDW_RADII_ANGSTROM[receptor_elements[receptor_index]]
            overlap = ligand_radius + partner_radius - distance
            # A donor hydrogen sitting close to an acceptor is the hydrogen bond itself, not
            # a clash: its van der Waals radii overlap by construction.  The polar pair is
            # therefore classified first, and only a pair that fails the directionality gate
            # falls back to the steric classification.
            if (
                ligand_index in donors
                and receptor_elements[receptor_index] in HYDROGEN_BOND_ACCEPTOR_ELEMENTS
                and distance <= settings.hydrogen_bond_max_distance_angstrom
            ):
                heavy = donors[ligand_index]
                angle = _angle_degrees(
                    ligand_points[heavy], ligand_points[ligand_index], receptor_point
                )
                if angle >= settings.hydrogen_bond_min_angle_degrees:
                    interactions.append(
                        PairInteraction(
                            pair_class="hydrogen_bond",
                            ligand_atom=ligand_index,
                            receptor_atom=receptor_index,
                            ligand_element=ligand_elements[ligand_index],
                            receptor_element=receptor_elements[receptor_index],
                            distance_angstrom=distance,
                            angle_degrees=angle,
                            directional_weight=settings.hydrogen_bond_weight * math.sin(math.radians(angle)),
                        )
                    )
                    counts["hydrogen_bond"] += 1
                    continue
            if overlap > settings.clash_overlap_angstrom:
                interactions.append(
                    PairInteraction(
                        pair_class="vdw_clash",
                        ligand_atom=ligand_index,
                        receptor_atom=receptor_index,
                        ligand_element=ligand_elements[ligand_index],
                        receptor_element=receptor_elements[receptor_index],
                        distance_angstrom=distance,
                        overlap_angstrom=overlap,
                    )
                )
                counts["vdw_clash"] += 1
                continue
            interactions.append(
                PairInteraction(
                    pair_class="vdw_contact",
                    ligand_atom=ligand_index,
                    receptor_atom=receptor_index,
                    ligand_element=ligand_elements[ligand_index],
                    receptor_element=receptor_elements[receptor_index],
                    distance_angstrom=distance,
                    overlap_angstrom=overlap,
                )
            )
            counts["vdw_contact"] += 1

    strain = _internal_strain(ligand_points, ligand_elements, bonds, parents, settings)
    return PosePairDiagnostics(
        interactions=tuple(interactions),
        counts=dict(counts),
        internal_strain_terms=strain,
        ligand_atom_count=len(ligand_elements),
        receptor_atom_count=len(receptor_elements),
        config=settings,
    )


def _internal_strain(
    points: Sequence[Sequence[float]],
    elements: Sequence[int],
    bonds: Sequence[tuple[int, int]],
    parents: Mapping[int, int],
    config: PairDiagnosticConfig,
) -> dict[str, float]:
    """Same harmonic constants the relaxation stage uses, so the two cannot disagree."""
    defaults = JointRelaxationConfig()
    terms = {name: 0.0 for name in ENERGY_TERM_NAMES}
    for hydrogen, heavy in parents.items():
        reference = REFERENCE_H_BOND_LENGTH_ANGSTROM.get(int(elements[heavy]))
        if reference is None:
            raise PairDiagnosticError(
                f"ligand hydrogen {hydrogen} is bonded to element {elements[heavy]}, "
                "which has no reference X-H bond length"
            )
        term = 0.5 * defaults.x_h_stretch_kj_mol_angstrom2 * (
            _distance(points[hydrogen], points[heavy]) - reference
        ) ** 2
        terms["x_h_stretch"] += term
    by_heavy: dict[int, list[int]] = {}
    for hydrogen, heavy in parents.items():
        by_heavy.setdefault(heavy, []).append(hydrogen)
    for heavy, attached in by_heavy.items():
        if len(attached) < 2:
            continue
        reference_degrees = REFERENCE_H_X_H_ANGLE_DEGREES.get(len(attached))
        if reference_degrees is None:
            continue
        reference = math.radians(reference_degrees)
        for first in range(len(attached)):
            for second in range(first + 1, len(attached)):
                angle = math.radians(
                    _angle_degrees(points[attached[first]], points[heavy], points[attached[second]])
                )
                terms["h_x_h_angle"] += 0.5 * defaults.h_x_h_angle_kj_mol_radian2 * (angle - reference) ** 2
    hydrogen_indices = sorted(parents)
    for first in range(len(hydrogen_indices)):
        for second in range(first + 1, len(hydrogen_indices)):
            distance = _distance(points[hydrogen_indices[first]], points[hydrogen_indices[second]])
            if distance < config.h_h_floor_angstrom:
                terms["h_h_contact"] += 0.5 * defaults.h_h_contact_kj_mol_angstrom2 * (
                    config.h_h_floor_angstrom - distance
                ) ** 2
    return terms


def summarise_diagnostics(payload: PosePairDiagnostics) -> str:
    """One-line human summary, useful in logs and handoff notes."""
    return (
        f"{PAIR_DIAGNOSTIC_CONTRACT}: "
        f"clash={payload.counts['vdw_clash']} "
        f"contact={payload.counts['vdw_contact']} "
        f"h_bond={payload.counts['hydrogen_bond']} "
        f"internal_strain={payload.total_internal_strain_kj_mol:.2f} kJ/mol"
    )
