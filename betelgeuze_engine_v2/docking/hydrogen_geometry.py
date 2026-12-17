"""Reject chemically impossible hydrogen geometry before a pose reaches scoring.

Why this module exists
----------------------
`docking.conformers` validates what it can see cheaply: element-aware valences,
stereochemistry, and heavy-atom geometry.  Hydrogens enter through one of two paths -
`chemistry.AddHs` in the deterministic path, or the source molfile in the source-bound
path - and after that point nothing checks a single C-H length, H-X-H angle or H...H
contact.  The 6YQW G2-3B diagnostic inherited a strained imidazole hydrogen (H17) from
its source ligand and carried it through preparation, relaxation and scoring; the strain
was visible only as an unexplained internal-energy outlier.

A hydrogen geometry gate is cheap and it is the only place that can fail *before* a bad
hydrogen is baked into a pose.  This module answers one question - is this molecule's
hydrogen geometry chemically possible? - and reports exactly what it found, so a
rejection can be audited rather than blocked.

Deliberately not here:
  * bond-length *idealisation* (geometry repair).  A bad bond length is a signal about
    the input; silently moving it would hide the signal.
  * heavy-atom checks - `docking.conformers` already owns those.
  * energy ranking.  Geometry feasibility is not a score.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Sequence
import hashlib
import math

__all__ = [
    "H_GEOMETRY_CONTRACT",
    "HydrogenGeometryError",
    "HydrogenGeometryReport",
    "MAX_REPORTED_VIOLATIONS",
    "REFERENCE_H_BOND_LENGTH_ANGSTROM",
    "REFERENCE_H_X_H_ANGLE_DEGREES",
    "preflight_hydrogen_geometry",
    "validate_hydrogen_geometry",
]

#: Bumped whenever a threshold or the meaning of a verdict changes.
H_GEOMETRY_CONTRACT = "hydrogen-geometry/1.0.0"

#: A rejection payload stays bounded so a pathological molecule cannot bloat evidence.
MAX_REPORTED_VIOLATIONS = 64

#: Standard X-H bond lengths in angstrom, keyed by the heavy atom's atomic number.
REFERENCE_H_BOND_LENGTH_ANGSTROM: dict[int, float] = {
    6: 1.09,   # C-H
    7: 1.01,   # N-H
    8: 0.96,   # O-H
    9: 0.92,   # F-H (unbound in practice; kept for completeness)
    15: 1.42,  # P-H
    16: 1.34,  # S-H
    17: 1.27,  # Cl-H
}

#: Tetrahedral, trigonal-planar and linear H-X-H angles in degrees.
_TETRAHEDRAL = 109.47
_TRIGONAL = 120.0
_LINEAR = 180.0

#: Ideal H-X-H angle by the number of hydrogens on the same heavy atom.
REFERENCE_H_X_H_ANGLE_DEGREES: dict[int, float] = {
    2: _TETRAHEDRAL,
    3: _TETRAHEDRAL,
    4: _TETRAHEDRAL,
}


def preflight_hydrogen_geometry(
    *,
    atomic_numbers: Sequence[int],
    coordinates: Sequence[Sequence[float]],
    bonds: Sequence[Sequence[int]],
    tolerance_angstrom: float = 0.25,
) -> tuple[str, ...]:
    """Array-level hydrogen sanity gate shared by the opt-in CLI and callers.

    This is deliberately a shallow preflight of the topology inputs (one heavy neighbour
    per hydrogen, X-H length near the reference, no H-H pair closer than 1.30 A); the
    full RDKit-backed :func:`validate_hydrogen_geometry` stays the authoritative check for
    prepared molecules.  Returning reasons instead of raising keeps the CLI able to report
    every rejected candidate in one pass.
    """

    numbers = tuple(int(number) for number in atomic_numbers)
    if len(coordinates) != len(numbers):
        return ("atomic_numbers and coordinates must have the same length",)
    xyz = [tuple(float(value) for value in row) for row in coordinates]
    if any(len(row) != 3 for row in xyz):
        return ("every coordinate must be a triple",)
    neighbours: dict[int, list[int]] = {index: [] for index in range(len(numbers))}
    for bond in bonds:
        left, right = int(bond[0]), int(bond[1])
        if not (0 <= left < len(numbers) and 0 <= right < len(numbers)):
            return (f"bond {left}-{right} is out of range",)
        neighbours[left].append(right)
        neighbours[right].append(left)

    reasons: list[str] = []
    hydrogens = [index for index, number in enumerate(numbers) if number == 1]
    for index in hydrogens:
        heavy = [other for other in neighbours[index] if numbers[other] != 1]
        if len(heavy) != 1:
            reasons.append(f"hydrogen {index} has {len(heavy)} heavy neighbours, expected 1")
            continue
        parent = heavy[0]
        reference = REFERENCE_H_BOND_LENGTH_ANGSTROM.get(numbers[parent])
        if reference is not None:
            length = math.dist(xyz[index], xyz[parent])
            if abs(length - reference) > tolerance_angstrom:
                reasons.append(
                    f"hydrogen {index} bond to {parent} is {length:.3f} A, "
                    f"reference {reference:.3f} A"
                )
    for left_at in range(len(hydrogens)):
        for right_at in range(left_at + 1, len(hydrogens)):
            first, second = hydrogens[left_at], hydrogens[right_at]
            distance = math.dist(xyz[first], xyz[second])
            if distance < 1.30:
                reasons.append(f"hydrogens {first} and {second} are {distance:.3f} A apart")
    return tuple(reasons)


class HydrogenGeometryError(ValueError):
    """Raised when a molecule carries hydrogen geometry that cannot exist."""


def _sha256(value: object) -> str:
    return hashlib.sha256(repr(value).encode("utf-8")).hexdigest()


def _finite(value: float, *, label: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise HydrogenGeometryError(f"{label} must be finite")
    return number


def _positions(molecule: Any, *, conformer_id: int = 0) -> list[tuple[float, float, float]]:
    if int(molecule.GetNumConformers()) == 0:
        raise HydrogenGeometryError(
            "molecule carries no conformer to validate; hydrogen geometry cannot "
            "be asserted for a topology-only molecule"
        )
    try:
        conformer = molecule.GetConformer(int(conformer_id))
    except (ValueError, RuntimeError) as error:  # pragma: no cover - rdkit wording
        raise HydrogenGeometryError(
            f"conformer id {conformer_id} is not present on this molecule"
        ) from error
    return [
        (float(p[0]), float(p[1]), float(p[2])) for p in conformer.GetPositions()
    ]


def _distance(a: Sequence[float], b: Sequence[float]) -> float:
    return math.sqrt(
        (float(a[0]) - float(b[0])) ** 2
        + (float(a[1]) - float(b[1])) ** 2
        + (float(a[2]) - float(b[2])) ** 2
    )


def _angle_degrees(
    a: Sequence[float], vertex: Sequence[float], b: Sequence[float]
) -> float:
    first = [float(a[i]) - float(vertex[i]) for i in range(3)]
    second = [float(b[i]) - float(vertex[i]) for i in range(3)]
    na = math.sqrt(sum(value * value for value in first))
    nb = math.sqrt(sum(value * value for value in second))
    if na <= 1.0e-9 or nb <= 1.0e-9:
        raise HydrogenGeometryError("coincident atoms leave an angle undefined")
    cosine = sum(first[i] * second[i] for i in range(3)) / (na * nb)
    cosine = max(-1.0, min(1.0, cosine))
    return math.degrees(math.acos(cosine))


@dataclass(frozen=True, slots=True)
class HydrogenGeometryReport:
    """What the gate found, in a form a receipt can carry verbatim.

    ``accepted`` is false when any hard violation exists.  ``offending_hydrogens`` names
    the atoms so a caller can point at them instead of re-running the check.
    """

    hydrogen_count: int
    heavy_atom_count: int
    bond_length_violations: tuple[dict[str, object], ...] = ()
    angle_violations: tuple[dict[str, object], ...] = ()
    contact_violations: tuple[dict[str, object], ...] = ()
    topology_violations: tuple[dict[str, object], ...] = ()
    maximum_bond_length_deviation_angstrom: float = 0.0
    minimum_hydrogen_contact_angstrom: float | None = None
    contract: str = H_GEOMETRY_CONTRACT
    truncated: bool = False

    def __post_init__(self) -> None:
        for name in ("hydrogen_count", "heavy_atom_count"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise HydrogenGeometryError(f"{name} must be a nonnegative integer")
        deviation = _finite(
            self.maximum_bond_length_deviation_angstrom,
            label="maximum_bond_length_deviation_angstrom",
        )
        if deviation < 0.0:
            raise HydrogenGeometryError(
                "maximum_bond_length_deviation_angstrom must be nonnegative"
            )
        object.__setattr__(self, "maximum_bond_length_deviation_angstrom", deviation)
        minimum = self.minimum_hydrogen_contact_angstrom
        if minimum is not None:
            minimum = _finite(minimum, label="minimum_hydrogen_contact_angstrom")
            if minimum < 0.0:
                raise HydrogenGeometryError(
                    "minimum_hydrogen_contact_angstrom must be nonnegative"
                )
            object.__setattr__(self, "minimum_hydrogen_contact_angstrom", minimum)
        for name in (
            "bond_length_violations",
            "angle_violations",
            "contact_violations",
            "topology_violations",
        ):
            values = tuple(getattr(self, name))
            for row in values:
                if not isinstance(row, dict):
                    raise HydrogenGeometryError(f"{name} rows must be mappings")
            object.__setattr__(self, name, values)
        object.__setattr__(self, "contract", str(self.contract or H_GEOMETRY_CONTRACT))

    @property
    def violation_count(self) -> int:
        return (
            len(self.bond_length_violations)
            + len(self.angle_violations)
            + len(self.contact_violations)
            + len(self.topology_violations)
        )

    @property
    def accepted(self) -> bool:
        return self.violation_count == 0

    def offending_hydrogens(self) -> tuple[int, ...]:
        """Hydrogen indices implicated by any violation, sorted and deduplicated."""

        found: set[int] = set()
        for collection in (
            self.bond_length_violations,
            self.angle_violations,
            self.contact_violations,
            self.topology_violations,
        ):
            for row in collection:
                index = row.get("hydrogen_index")
                if type(index) is int:
                    found.add(index)
                for extra in row.get("hydrogen_indices", ()):  # contact rows
                    if type(extra) is int:
                        found.add(extra)
        return tuple(sorted(found))

    def to_dict(self) -> dict[str, object]:
        return {
            "contract": self.contract,
            "accepted": self.accepted,
            "violation_count": self.violation_count,
            "hydrogen_count": self.hydrogen_count,
            "heavy_atom_count": self.heavy_atom_count,
            "maximum_bond_length_deviation_angstrom": (
                self.maximum_bond_length_deviation_angstrom
            ),
            "minimum_hydrogen_contact_angstrom": self.minimum_hydrogen_contact_angstrom,
            "bond_length_violations": [dict(row) for row in self.bond_length_violations],
            "angle_violations": [dict(row) for row in self.angle_violations],
            "contact_violations": [dict(row) for row in self.contact_violations],
            "topology_violations": [dict(row) for row in self.topology_violations],
            "offending_hydrogens": list(self.offending_hydrogens()),
            "truncated": self.truncated,
        }

    def digest(self) -> str:
        return _sha256(self.to_dict())

    def describe(self) -> str:
        if self.accepted:
            return (
                f"hydrogen geometry accepted ({self.hydrogen_count} H, "
                f"max bond deviation {self.maximum_bond_length_deviation_angstrom:.3f} A)"
            )
        return (
            f"hydrogen geometry rejected: {self.violation_count} violation(s) across "
            f"{len(self.offending_hydrogens())} hydrogen(s); max bond deviation "
            f"{self.maximum_bond_length_deviation_angstrom:.3f} A"
        )


def _append_bounded(
    target: list[dict[str, object]], row: dict[str, object], *, truncated: list[bool]
) -> None:
    if len(target) < MAX_REPORTED_VIOLATIONS:
        target.append(row)
    else:
        truncated[0] = True


def _hydrogen_neighbours(atom: Any) -> list[int]:
    return [int(n.GetIdx()) for n in atom.GetNeighbors()]


def validate_hydrogen_geometry(
    molecule: Any,
    *,
    conformer_id: int = 0,
    bond_length_tolerance_angstrom: float = 0.10,
    angle_tolerance_degrees: float = 12.0,
    minimum_hydrogen_contact_angstrom: float = 1.20,
    require_explicit_hydrogens: bool = True,
) -> HydrogenGeometryReport:
    """Check every hydrogen in one conformer against chemical possibility.

    The checks are intentionally independent of force-field parameters: a bond length
    that no minimiser would leave alone is a defect of the input, and reporting it as
    a *strain* number would let a preparation bug masquerade as a physical effect.

    Args:
        molecule: an RDKit molecule with at least one conformer.
        conformer_id: which conformer to validate.
        bond_length_tolerance_angstrom: allowed |observed - reference| per X-H bond.
        angle_tolerance_degrees: allowed deviation from the H-X-H reference angle.
        minimum_hydrogen_contact_angstrom: shortest non-bonded H...H distance allowed.
        require_explicit_hydrogens: when true (default), a molecule with no hydrogens
            is reported as a topology violation rather than silently accepted, because
            a screening path that forgot to add hydrogens must not look clean.
    """

    tolerance = _finite(bond_length_tolerance_angstrom, label="bond_length_tolerance")
    if tolerance <= 0.0:
        raise HydrogenGeometryError("bond_length_tolerance_angstrom must be positive")
    angle_tolerance = _finite(angle_tolerance_degrees, label="angle_tolerance_degrees")
    if angle_tolerance <= 0.0 or angle_tolerance >= 90.0:
        raise HydrogenGeometryError("angle_tolerance_degrees must lie in (0,90)")
    contact_floor = _finite(
        minimum_hydrogen_contact_angstrom, label="minimum_hydrogen_contact_angstrom"
    )
    if contact_floor <= 0.0:
        raise HydrogenGeometryError(
            "minimum_hydrogen_contact_angstrom must be positive"
        )

    atoms = list(molecule.GetAtoms())
    positions = _positions(molecule, conformer_id=conformer_id)
    if len(positions) != len(atoms):
        raise HydrogenGeometryError("conformer does not cover every atom")

    hydrogen_indices = [
        index for index, atom in enumerate(atoms) if int(atom.GetAtomicNum()) == 1
    ]
    heavy_count = len(atoms) - len(hydrogen_indices)

    bond_violations: list[dict[str, object]] = []
    angle_violations: list[dict[str, object]] = []
    contact_violations: list[dict[str, object]] = []
    topology_violations: list[dict[str, object]] = []
    truncated = [False]
    maximum_deviation = 0.0

    if not hydrogen_indices and require_explicit_hydrogens:
        topology_violations.append(
            {
                "kind": "missing-hydrogens",
                "detail": "molecule carries no explicit hydrogen atoms",
            }
        )

    # 1. Every hydrogen must be terminal: exactly one heavy neighbour.
    for index in hydrogen_indices:
        neighbours = _hydrogen_neighbours(atoms[index])
        heavy_neighbours = [
            other for other in neighbours if int(atoms[other].GetAtomicNum()) > 1
        ]
        if len(neighbours) != 1 or len(heavy_neighbours) != 1:
            _append_bounded(
                topology_violations,
                {
                    "kind": "non-terminal-hydrogen",
                    "hydrogen_index": index,
                    "neighbours": sorted(neighbours),
                },
                truncated=truncated,
            )
            continue

        # 2. X-H bond length against a reference that does not depend on the force field.
        heavy = heavy_neighbours[0]
        element = int(atoms[heavy].GetAtomicNum())
        reference = REFERENCE_H_BOND_LENGTH_ANGSTROM.get(element)
        if reference is None:
            continue
        observed = _distance(positions[index], positions[heavy])
        deviation = abs(observed - reference)
        maximum_deviation = max(maximum_deviation, deviation)
        if deviation > tolerance:
            _append_bounded(
                bond_violations,
                {
                    "kind": "x-h-bond-length",
                    "hydrogen_index": index,
                    "heavy_index": heavy,
                    "heavy_element": element,
                    "observed_angstrom": observed,
                    "reference_angstrom": reference,
                    "deviation_angstrom": deviation,
                },
                truncated=truncated,
            )

    # 3. H-X-H angles for heavy atoms carrying two or more hydrogens.
    hydrogens_by_heavy: dict[int, list[int]] = {}
    for index in hydrogen_indices:
        neighbours = _hydrogen_neighbours(atoms[index])
        heavy_neighbours = [
            other for other in neighbours if int(atoms[other].GetAtomicNum()) > 1
        ]
        if len(neighbours) == 1 and len(heavy_neighbours) == 1:
            hydrogens_by_heavy.setdefault(heavy_neighbours[0], []).append(index)
    for heavy, hydrogen_list in sorted(hydrogens_by_heavy.items()):
        if len(hydrogen_list) < 2:
            continue
        reference_angle = REFERENCE_H_X_H_ANGLE_DEGREES.get(len(hydrogen_list))
        if reference_angle is None:
            continue
        for first_position in range(len(hydrogen_list)):
            for second_position in range(first_position + 1, len(hydrogen_list)):
                first = hydrogen_list[first_position]
                second = hydrogen_list[second_position]
                observed = _angle_degrees(positions[first], positions[heavy], positions[second])
                deviation = abs(observed - reference_angle)
                if deviation > angle_tolerance:
                    _append_bounded(
                        angle_violations,
                        {
                            "kind": "h-x-h-angle",
                            "heavy_index": heavy,
                            "hydrogen_index": first,
                            "hydrogens": [first, second],
                            "observed_degrees": observed,
                            "reference_degrees": reference_angle,
                            "deviation_degrees": deviation,
                        },
                        truncated=truncated,
                    )

    # 4. Non-bonded hydrogen clashes.  Geminal hydrogens sit near 1.7-1.8 A at ideal
    #    geometry, so a 1.2 A floor never trips on a legitimate pair.
    bonded_pairs = {
        (min(index, other), max(index, other))
        for index in hydrogen_indices
        for other in _hydrogen_neighbours(atoms[index])
    }
    minimum_contact: float | None = None
    for first_position in range(len(hydrogen_indices)):
        for second_position in range(first_position + 1, len(hydrogen_indices)):
            first = hydrogen_indices[first_position]
            second = hydrogen_indices[second_position]
            if (min(first, second), max(first, second)) in bonded_pairs:
                continue
            distance = _distance(positions[first], positions[second])
            if minimum_contact is None or distance < minimum_contact:
                minimum_contact = distance
            if distance < contact_floor:
                _append_bounded(
                    contact_violations,
                    {
                        "kind": "h-h-contact",
                        "hydrogen_index": first,
                        "hydrogen_indices": [first, second],
                        "distance_angstrom": distance,
                        "floor_angstrom": contact_floor,
                    },
                    truncated=truncated,
                )

    return HydrogenGeometryReport(
        hydrogen_count=len(hydrogen_indices),
        heavy_atom_count=heavy_count,
        bond_length_violations=tuple(bond_violations),
        angle_violations=tuple(angle_violations),
        contact_violations=tuple(contact_violations),
        topology_violations=tuple(topology_violations),
        maximum_bond_length_deviation_angstrom=maximum_deviation,
        minimum_hydrogen_contact_angstrom=minimum_contact,
        truncated=bool(truncated[0]),
    )


def require_acceptable_hydrogen_geometry(
    report: HydrogenGeometryReport,
    *,
    context: str = "ligand",
) -> HydrogenGeometryReport:
    """Raise with the offending atoms named when a report is not acceptable."""

    if not isinstance(report, HydrogenGeometryReport):
        raise HydrogenGeometryError("report must be a HydrogenGeometryReport")
    if report.accepted:
        return report
    offending = report.offending_hydrogens()
    raise HydrogenGeometryError(
        f"{context} failed hydrogen geometry: {report.describe()} "
        f"(hydrogens {list(offending[:12])}{'...' if len(offending) > 12 else ''})"
    )


def hydrogen_indices_of(molecule: Any) -> tuple[int, ...]:
    """Expose the hydrogen indices so a caller can label an atom without RDKit."""

    return tuple(
        int(atom.GetIdx()) for atom in molecule.GetAtoms() if int(atom.GetAtomicNum()) == 1
    )


def _iter_hydrogens(atoms: Iterable[Any]) -> Iterable[int]:  # pragma: no cover - helper
    for atom in atoms:
        if int(atom.GetAtomicNum()) == 1:
            yield int(atom.GetIdx())
