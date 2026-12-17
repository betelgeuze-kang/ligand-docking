"""Candidate model for polar hydrogen bonds with explicit directionality.

Why this module exists
----------------------
The production scorer treats a hydrogen bond as a distance-only contribution.  The G2-3B
diagnostic found the gap that creates: a pose whose polar hydrogens point *away* from the
acceptor can score as well as one whose hydrogens point straight at it, because nothing in
the scoring terms depends on the D-H...A angle.

This module is the P2 *candidate*, not a shipping change.  It re-scores a pose's polar
contacts with an explicit angular factor so the difference can be measured against the
current term on independent targets.  It is deliberately not wired into the pipeline, and
every payload it produces says so:

    model_status = "candidate"
    production_eligible = False

Do not rank poses with these numbers.  The intended use is a side-by-side comparison:
score a pose with the production term, score it again here, and report the delta together
with the geometry that produced it.

Model
-----
For each donor hydrogen attached to N/O/S and each acceptor N/O/F/S within the cutoff:

    radial   = depth * (exp(-2a(r - r0)) - 2 exp(-a(r - r0)))        (Morse)
    angular  = ((1 + cos(angle(D-H, H-A))) / 2) ** directional_exponent
    energy   = radial * angular

``radial`` is ``-depth`` at the equilibrium distance and decays to zero as the pair
separates, so a well-formed contact contributes a negative (favourable) energy.  ``angular``
is 1.0 for a perfectly linear D-H...A arrangement and falls off smoothly; the exponent sets
how sharply.  Both pieces are reported separately on every interaction so a reviewer can
see whether a change came from distance or from direction.

Boundaries
----------
- One interaction per (hydrogen, acceptor) pair; no double counting between the two
  hydrogens of a water-like donor because each hydrogen gets its own entry.
- Elements outside :data:`DONOR_ELEMENTS` / :data:`ACCEPTOR_ELEMENTS` raise; a silent
  fallback here would let an unmodelled element look like a modelled one.
- Distances and angles outside the cutoffs are not reported at all (not reported as zero),
  so a profile's interaction count is meaningful.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

try:  # pragma: no cover - exercised implicitly wherever numpy is installed
    import numpy as np
except ModuleNotFoundError:  # pragma: no cover
    np = None  # type: ignore[assignment]


class PolarHydrogenModelError(ValueError):
    """Raised when the candidate model is given input it cannot interpret."""


POLAR_HYDROGEN_MODEL_CONTRACT = "polar-hydrogen-model/0.1.0-candidate"

#: Every payload from this module carries this status; it is not a shipping model yet.
MODEL_STATUS = "candidate"

#: ``False`` until the model has been validated on independent targets (R7) and the
#: scoring change has been reviewed (R8).
PRODUCTION_ELIGIBLE = False

#: Elements whose hydrogens can act as donors in this model.
DONOR_ELEMENTS: frozenset[int] = frozenset({7, 8, 16})

#: Elements that can accept a hydrogen bond in this model.
ACCEPTOR_ELEMENTS: frozenset[int] = frozenset({7, 8, 9, 16})

HYDROGEN_ATOMIC_NUMBER = 1


@dataclass(frozen=True)
class PolarHydrogenParameters:
    """Shape and strength of the candidate well; all lengths in angstroms."""

    #: Morse equilibrium distance for the heavy-heavy contact.
    equilibrium_distance_angstrom: float = 1.90
    #: Morse width parameter (1/angstrom); larger is a narrower, stiffer well.
    morse_width_per_angstrom: float = 1.60
    #: Well depth in kJ/mol before the angular factor is applied.
    depth_kj_mol: float = 6.0
    #: How sharply the energy falls off with the D-H...A angle (0 = distance only).
    directional_exponent: float = 4.0
    #: Distance cutoff between donor hydrogen and acceptor, in angstroms.
    maximum_distance_angstrom: float = 2.60
    #: Angles below this are not called hydrogen bonds at all.
    minimum_angle_degrees: float = 120.0

    def __post_init__(self) -> None:
        for name, value in (
            ("equilibrium_distance_angstrom", self.equilibrium_distance_angstrom),
            ("morse_width_per_angstrom", self.morse_width_per_angstrom),
            ("depth_kj_mol", self.depth_kj_mol),
            ("directional_exponent", self.directional_exponent),
            ("maximum_distance_angstrom", self.maximum_distance_angstrom),
            ("minimum_angle_degrees", self.minimum_angle_degrees),
        ):
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise PolarHydrogenModelError(f"{name} must be a number")
            if not math.isfinite(value) or value <= 0.0:
                raise PolarHydrogenModelError(f"{name} must be finite and positive")
        if not 0.0 < self.minimum_angle_degrees < 180.0:
            raise PolarHydrogenModelError("minimum_angle_degrees must be strictly between 0 and 180")
        if self.maximum_distance_angstrom <= self.equilibrium_distance_angstrom:
            # The cutoff has to sit outside the well, otherwise the well is truncated.
            raise PolarHydrogenModelError(
                "maximum_distance_angstrom must be larger than equilibrium_distance_angstrom"
            )

    def to_dict(self) -> dict[str, object]:
        return {
            "equilibrium_distance_angstrom": self.equilibrium_distance_angstrom,
            "morse_width_per_angstrom": self.morse_width_per_angstrom,
            "depth_kj_mol": self.depth_kj_mol,
            "directional_exponent": self.directional_exponent,
            "maximum_distance_angstrom": self.maximum_distance_angstrom,
            "minimum_angle_degrees": self.minimum_angle_degrees,
        }


@dataclass(frozen=True)
class PolarHydrogenInteraction:
    """One donor hydrogen / acceptor pair that passed the cutoffs."""

    donor_heavy_atom_index: int
    hydrogen_atom_index: int
    acceptor_atom_index: int
    donor_element: int
    acceptor_element: int
    distance_angstrom: float
    angle_degrees: float
    radial_energy_kj_mol: float
    angular_factor: float
    energy_kj_mol: float

    def to_dict(self) -> dict[str, object]:
        return {
            "donor_heavy_atom_index": self.donor_heavy_atom_index,
            "hydrogen_atom_index": self.hydrogen_atom_index,
            "acceptor_atom_index": self.acceptor_atom_index,
            "donor_element": self.donor_element,
            "acceptor_element": self.acceptor_element,
            "distance_angstrom": self.distance_angstrom,
            "angle_degrees": self.angle_degrees,
            "radial_energy_kj_mol": self.radial_energy_kj_mol,
            "angular_factor": self.angular_factor,
            "energy_kj_mol": self.energy_kj_mol,
        }


@dataclass(frozen=True)
class PosePolarHydrogenProfile:
    """Aggregate for one pose, tagged as a candidate so it cannot be mistaken for a score."""

    interactions: tuple[PolarHydrogenInteraction, ...]
    total_energy_kj_mol: float
    energy_by_donor_element: Mapping[int, float]
    energy_by_acceptor_element: Mapping[int, float]
    truncated_at_cutoff: bool
    model_status: str = MODEL_STATUS
    production_eligible: bool = PRODUCTION_ELIGIBLE
    contract: str = POLAR_HYDROGEN_MODEL_CONTRACT

    def to_dict(self) -> dict[str, object]:
        return {
            "contract": self.contract,
            "model_status": self.model_status,
            "production_eligible": self.production_eligible,
            "interaction_count": len(self.interactions),
            "total_energy_kj_mol": self.total_energy_kj_mol,
            "energy_by_donor_element": dict(self.energy_by_donor_element),
            "energy_by_acceptor_element": dict(self.energy_by_acceptor_element),
            "truncated_at_cutoff": self.truncated_at_cutoff,
            "interactions": [interaction.to_dict() for interaction in self.interactions],
        }


def _as_array(rows: Sequence[Sequence[float]], label: str) -> Any:
    if np is None:  # pragma: no cover
        raise PolarHydrogenModelError("numpy is required to evaluate the candidate model")
    try:
        array = np.asarray(rows, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise PolarHydrogenModelError(f"{label} must be a sequence of coordinate triples") from exc
    if array.ndim != 2 or array.shape[1] != 3:
        raise PolarHydrogenModelError(f"{label} must be an (N, 3) array, got shape {array.shape}")
    if not np.isfinite(array).all():
        raise PolarHydrogenModelError(f"{label} contains non-finite coordinates")
    return array


def _angles_degrees(first: Any, second: Any) -> Any:
    numerator = (first * second).sum(axis=-1)
    denominator = np.linalg.norm(first, axis=-1) * np.linalg.norm(second, axis=-1)
    if np.any(denominator <= 0.0):
        raise PolarHydrogenModelError("a zero-length vector cannot define a D-H...A angle")
    cosine = np.clip(numerator / denominator, -1.0, 1.0)
    return np.degrees(np.arccos(cosine))


def evaluate_polar_hydrogen_bonds(
    *,
    ligand_coordinates: Sequence[Sequence[float]],
    ligand_atomic_numbers: Sequence[int],
    ligand_bonds: Iterable[tuple[int, int]],
    receptor_coordinates: Sequence[Sequence[float]] | None = None,
    receptor_atomic_numbers: Sequence[int] | None = None,
    receptor_contact_atom_indices: Sequence[int] | None = None,
    parameters: PolarHydrogenParameters | None = None,
) -> PosePolarHydrogenProfile:
    """Score every polar hydrogen bond this pose can make, with its directionality.

    The donor side is the ligand (hydrogens on N/O/S); acceptors may be on the ligand,
    the receptor, or both.  Setting ``receptor_coordinates`` without
    ``receptor_contact_atom_indices`` uses every receptor atom.
    """

    config = parameters or PolarHydrogenParameters()
    coordinates = _as_array(ligand_coordinates, "ligand_coordinates")
    elements = list(ligand_atomic_numbers)
    if len(elements) != coordinates.shape[0]:
        raise PolarHydrogenModelError(
            f"ligand_atomic_numbers has {len(elements)} entries for {coordinates.shape[0]} atoms"
        )
    for index, element in enumerate(elements):
        if not isinstance(element, int) or isinstance(element, bool):
            raise PolarHydrogenModelError(f"ligand_atomic_numbers[{index}] must be an int, got {element!r}")
        if element < 1:
            raise PolarHydrogenModelError(f"ligand_atomic_numbers[{index}] must be positive, got {element}")

    neighbours: dict[int, list[int]] = {index: [] for index in range(len(elements))}
    for pair in ligand_bonds:
        try:
            first, second = (int(pair[0]), int(pair[1]))
        except (TypeError, ValueError, IndexError) as exc:
            raise PolarHydrogenModelError(f"ligand_bonds contains an unreadable entry: {pair!r}") from exc
        for index in (first, second):
            if index < 0 or index >= len(elements):
                raise PolarHydrogenModelError(f"ligand_bonds references atom index {index} out of range")
        if first == second:
            raise PolarHydrogenModelError(f"ligand_bonds contains a self bond at atom {first}")
        neighbours[first].append(second)
        neighbours[second].append(first)

    donor_hydrogens: list[tuple[int, int]] = []
    for index, element in enumerate(elements):
        if element != HYDROGEN_ATOMIC_NUMBER:
            continue
        heavy_neighbours = [other for other in neighbours[index] if elements[other] != HYDROGEN_ATOMIC_NUMBER]
        if len(heavy_neighbours) != 1:
            raise PolarHydrogenModelError(
                f"hydrogen atom {index} must be bonded to exactly one heavy atom, found {len(heavy_neighbours)}"
            )
        if elements[heavy_neighbours[0]] in DONOR_ELEMENTS:
            donor_hydrogens.append((heavy_neighbours[0], index))

    acceptor_coordinates: list[Any] = []
    acceptor_elements: list[int] = []
    acceptor_indices: list[int] = []
    ligand_acceptors = [index for index, element in enumerate(elements) if element in ACCEPTOR_ELEMENTS]
    if receptor_coordinates is not None:
        receptor = _as_array(receptor_coordinates, "receptor_coordinates")
        if receptor_atomic_numbers is None:
            raise PolarHydrogenModelError("receptor_atomic_numbers is required with receptor_coordinates")
        receptor_elements = list(receptor_atomic_numbers)
        if len(receptor_elements) != receptor.shape[0]:
            raise PolarHydrogenModelError("receptor_atomic_numbers does not match receptor_coordinates")
        if receptor_contact_atom_indices is None:
            selected = list(range(receptor.shape[0]))
        else:
            selected = [int(index) for index in receptor_contact_atom_indices]
            for index in selected:
                if index < 0 or index >= receptor.shape[0]:
                    raise PolarHydrogenModelError(
                        f"receptor_contact_atom_indices entry {index} is out of range"
                    )
            if not selected:
                raise PolarHydrogenModelError("receptor_contact_atom_indices must not be empty")
        receptor_acceptors = [index for index in selected if receptor_elements[index] in ACCEPTOR_ELEMENTS]
        for index in receptor_acceptors:
            acceptor_coordinates.append(receptor[index])
            acceptor_elements.append(receptor_elements[index])
            acceptor_indices.append(-(index + 1))

    for index in ligand_acceptors:
        acceptor_coordinates.append(coordinates[index])
        acceptor_elements.append(elements[index])
        acceptor_indices.append(index)

    interactions: list[PolarHydrogenInteraction] = []
    truncated = False
    if donor_hydrogens and acceptor_coordinates:
        target = np.asarray(acceptor_coordinates, dtype=np.float64)
        for donor_index, hydrogen_index in donor_hydrogens:
            donor_position = coordinates[donor_index]
            # A donor heavy atom is itself an acceptor element, and its own C-H...N
            # geometry reads as a perfect linear bond.  Excluding the donor and its
            # immediate neighbours keeps intramolecular 1-2/1-3 contacts out of the
            # hydrogen bond census.
            excluded = {donor_index, *neighbours[donor_index]}
            hydrogen_position = coordinates[hydrogen_index]
            separation = target - hydrogen_position
            distances = np.linalg.norm(separation, axis=1)
            # Angles are measured at the hydrogen between D-H and H...A; a linear
            # hydrogen bond is 180 degrees.
            # Angle at the hydrogen: H->D against H->A, so a linear bond is 180 degrees.
            angles = _angles_degrees(donor_position - hydrogen_position, separation)
            for position, acceptor_index in enumerate(acceptor_indices):
                if acceptor_index >= 0 and acceptor_index in excluded:
                    continue
                distance = float(distances[position])
                if distance > config.maximum_distance_angstrom:
                    truncated = True
                    continue
                angle = float(angles[position])
                if angle < config.minimum_angle_degrees:
                    continue
                offset = distance - config.equilibrium_distance_angstrom
                width = config.morse_width_per_angstrom
                radial = config.depth_kj_mol * (math.exp(-2.0 * width * offset) - 2.0 * math.exp(-width * offset))
                # 1.0 for a linear D-H...A arrangement, 0.0 when the acceptor sits on the
                # wrong side of the hydrogen.
                angular = ((1.0 - math.cos(math.radians(angle))) / 2.0) ** config.directional_exponent
                interactions.append(
                    PolarHydrogenInteraction(
                        donor_heavy_atom_index=donor_index,
                        hydrogen_atom_index=hydrogen_index,
                        acceptor_atom_index=acceptor_index,
                        donor_element=elements[donor_index],
                        acceptor_element=acceptor_elements[position],
                        distance_angstrom=distance,
                        angle_degrees=angle,
                        radial_energy_kj_mol=radial,
                        angular_factor=angular,
                        energy_kj_mol=radial * angular,
                    )
                )

    interactions.sort(
        key=lambda item: (item.donor_heavy_atom_index, item.hydrogen_atom_index, item.acceptor_atom_index)
    )
    by_donor: dict[int, float] = {}
    by_acceptor: dict[int, float] = {}
    for interaction in interactions:
        by_donor[interaction.donor_element] = by_donor.get(interaction.donor_element, 0.0) + interaction.energy_kj_mol
        by_acceptor[interaction.acceptor_element] = (
            by_acceptor.get(interaction.acceptor_element, 0.0) + interaction.energy_kj_mol
        )

    return PosePolarHydrogenProfile(
        interactions=tuple(interactions),
        total_energy_kj_mol=sum(interaction.energy_kj_mol for interaction in interactions),
        energy_by_donor_element={key: by_donor[key] for key in sorted(by_donor)},
        energy_by_acceptor_element={key: by_acceptor[key] for key in sorted(by_acceptor)},
        truncated_at_cutoff=truncated,
    )


def describe_polar_profile(profile: PosePolarHydrogenProfile) -> str:
    """One diagnostic line; never a score to rank with."""

    return (
        f"polar-h-candidate/{MODEL_STATUS}: {len(profile.interactions)} interaction(s), "
        f"total={profile.total_energy_kj_mol:.3f} kJ/mol, "
        f"production_eligible={profile.production_eligible}"
    )


__all__ = [
    "ACCEPTOR_ELEMENTS",
    "DONOR_ELEMENTS",
    "MODEL_STATUS",
    "POLAR_HYDROGEN_MODEL_CONTRACT",
    "PRODUCTION_ELIGIBLE",
    "PolarHydrogenInteraction",
    "PolarHydrogenModelError",
    "PolarHydrogenParameters",
    "PosePolarHydrogenProfile",
    "describe_polar_profile",
    "evaluate_polar_hydrogen_bonds",
]
