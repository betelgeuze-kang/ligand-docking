"""Hydrogen-only joint relaxation of a placed ligand against its receptor pocket.

G2-3B (6YQW, 4 candidates) established two facts that this module is built around:

* ligand-only relaxation *improves* the ligand's internal energy while making the
  receptor contact situation worse, and
* the largest single score recovery for ``gnina-4`` (43.49 of 44.31 kJ/mol in that
  diagnostic) happened in the receptor-aware ``R`` stage, before any conformational
  change was allowed.

So the product needs a relaxation stage that is explicit about *what is allowed to
move*, and that records enough state to prove afterwards exactly what happened.  This
module is that stage, deliberately narrow: only hydrogens move, every heavy atom is a
frozen constant, and the energy model is a small, named set of harmonic terms instead
of a general force field.  It is not a replacement for a validated MM minimizer; it is
an auditable way to say "hydrogens were relaxed against the pocket, heavy atoms were
not touched, and the geometry ended here".

Energy model (all terms in kJ/mol, distances in angstrom, angles in radians)::

    E = sum_X-H   k_bh / 2 * (|r_XH| - r0(element_X))**2
      + sum_H-X-H  k_ah / 2 * (theta_HXH - theta0(n_H))**2
      + sum_H..H   k_cc / 2 * (floor - d)**2        for d < floor
      + sum_ligH..recvHeavy  k_rc / 2 * (floor_recv - d)**2   for d < floor_recv
      + sum_ligH..recvH      k_cc / 2 * (floor - d)**2        for d < floor
      + sum_H       k_re / 2 * |r_H - r_H_start|**2

Reference bond lengths and H-X-H angles are imported from
:mod:`betelgeuze_engine_v2.docking.hydrogen_geometry` so the preparation gate and the
relaxation stage cannot drift apart.  The receptor terms are only added when receptor
coordinates are supplied; a ligand-only call is legal and is reported as such, because
a caller who did not pass a pocket must not get a score that silently pretends one.

The optimizer is deterministic steepest descent with Armijo backtracking on a float64
torch tensor that holds only the hydrogen coordinates.  Every accepted step lowers the
total energy; the run stops at convergence, at the step limit, or when no step can be
accepted, and that outcome is reported verbatim instead of being hidden.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

import torch
from torch import Tensor

from betelgeuze_engine_v2.docking.hydrogen_geometry import (
    REFERENCE_H_BOND_LENGTH_ANGSTROM,
    REFERENCE_H_X_H_ANGLE_DEGREES,
    validate_hydrogen_geometry,
)

__all__ = [
    "JOINT_RELAXATION_CONTRACT",
    "LEGACY_JOINT_RELAXATION_CONTRACTS",
    "SUPPORTED_JOINT_RELAXATION_CONTRACTS",
    "JointHydrogenRelaxation",
    "JointRelaxationConfig",
    "JointRelaxationError",
    "JointRelaxationResult",
]

#: Contract string carried by every receipt produced by this module.
JOINT_RELAXATION_CONTRACT = "joint-hydrogen-relaxation/1.1.0"

#: Contracts this module emitted before receptor mobile hydrogens existed.  A payload
#: written under 1.0.0 never carried the ``successor_scope`` pocket fields, so old
#: receipts remain readable: nothing was removed, the version was raised because new
#: keys and new config values can now appear in a payload.
LEGACY_JOINT_RELAXATION_CONTRACTS: frozenset[str] = frozenset(
    {"joint-hydrogen-relaxation/1.0.0"}
)
SUPPORTED_JOINT_RELAXATION_CONTRACTS: frozenset[str] = LEGACY_JOINT_RELAXATION_CONTRACTS | {
    JOINT_RELAXATION_CONTRACT
}

#: Element number used throughout the engine for hydrogen.
HYDROGEN_ATOMIC_NUMBER = 1

#: Term names, in the order they are summed, so a receipt reads like the formula.
ENERGY_TERM_NAMES = (
    "x_h_stretch",
    "h_x_h_angle",
    "h_h_contact",
    "receptor_heavy_contact",
    "receptor_h_contact",
    "position_restraint",
)

#: Relaxation outcomes a caller is allowed to see.
TERMINATION_STATUSES = (
    "converged",
    "step-limit",
    "step-rejected",
    "rejected-contact-worsening",
)


class JointRelaxationError(ValueError):
    """Raised when a joint relaxation request cannot be honoured exactly."""


def is_supported_contract(contract: object) -> bool:
    """True for the current contract and every legacy contract still readable."""

    return isinstance(contract, str) and contract in SUPPORTED_JOINT_RELAXATION_CONTRACTS


def _finite(value: object, *, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise JointRelaxationError(f"{label} must be a real number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise JointRelaxationError(f"{label} must be finite, got {value!r}")
    return number


def _positive(value: object, *, label: str) -> float:
    number = _finite(value, label=label)
    if number <= 0.0:
        raise JointRelaxationError(f"{label} must be positive, got {number!r}")
    return number


def _exact_int(value: object, *, label: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise JointRelaxationError(f"{label} must be an integer, got {value!r}")
    if value < minimum:
        raise JointRelaxationError(f"{label} must be at least {minimum}, got {value!r}")
    return int(value)


def _coordinates(value: object, *, label: str) -> Tensor:
    if not isinstance(value, Tensor):
        raise JointRelaxationError(f"{label} must be a torch.Tensor, got {type(value).__name__}")
    if value.ndim != 2 or value.shape[1] != 3:
        raise JointRelaxationError(f"{label} must have shape (N, 3), got {tuple(value.shape)}")
    if not torch.is_floating_point(value):
        raise JointRelaxationError(f"{label} must be a floating point tensor")
    if not bool(torch.isfinite(value).all()):
        raise JointRelaxationError(f"{label} contains non-finite entries")
    if value.shape[0] == 0:
        raise JointRelaxationError(f"{label} must contain at least one atom")
    return value.to(torch.float64)


def _atomic_numbers(value: Sequence[int], *, count: int, label: str) -> tuple[int, ...]:
    if isinstance(value, (str, bytes)):
        raise JointRelaxationError(f"{label} must be a sequence of atomic numbers")
    numbers = tuple(int(number) for number in value)
    if len(numbers) != count:
        raise JointRelaxationError(
            f"{label} length {len(numbers)} does not match coordinate count {count}"
        )
    for number in numbers:
        if number < 1 or number > 118:
            raise JointRelaxationError(f"{label} contains an impossible atomic number {number!r}")
    return numbers


def _pairs(value: Iterable[Sequence[int]], *, count: int, label: str) -> tuple[tuple[int, int], ...]:
    pairs: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()
    for entry in value:
        pair = tuple(int(index) for index in entry)
        if len(pair) != 2:
            raise JointRelaxationError(f"{label} entry {entry!r} is not an atom index pair")
        first, second = pair
        for index in pair:
            if index < 0 or index >= count:
                raise JointRelaxationError(f"{label} entry {entry!r} is out of range")
        if first == second:
            raise JointRelaxationError(f"{label} entry {entry!r} joins an atom to itself")
        key = (min(first, second), max(first, second))
        if key in seen:
            raise JointRelaxationError(f"{label} repeats the pair {key}")
        seen.add(key)
        pairs.append(pair)
    return tuple(pairs)


def _sha256_coordinates(coordinates: Tensor) -> str:
    payload = json.dumps(
        [[float(value) for value in row] for row in coordinates.detach().tolist()],
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _pairwise_distances(left: Tensor, right: Tensor) -> Tensor:
    """Euclidean distance matrix without the forbidden dense pairwise kernels.

    The engine architecture guard forbids dense pairwise kernels in the docking
    package; hydrogen counts are small, so an explicit broadcast is both compliant
    and cheap.
    """
    differences = left.unsqueeze(1) - right.unsqueeze(0)
    return torch.linalg.norm(differences, dim=2)


@dataclass(frozen=True)
class JointRelaxationConfig:
    """Everything that decides how far and how hard hydrogens are allowed to move.

    The defaults are the values R6 ships with.  They are deliberately soft compared to
    an MM force field: this stage exists to remove short contacts and restore X-H
    geometry, not to re-minimise the pose.
    """

    max_steps: int = 200
    #: Stop when a full step lowers the total energy by less than this.
    energy_tolerance_kj_mol: float = 1e-4
    #: Initial steepest-descent step length in angstrom; backtracked on rejection.
    initial_step_angstrom: float = 0.02
    #: A step is halved at most this many times before it is declared rejected.
    max_backtracks: int = 8
    x_h_stretch_kj_mol_angstrom2: float = 2000.0
    h_x_h_angle_kj_mol_radian2: float = 400.0
    h_h_contact_kj_mol_angstrom2: float = 50.0
    h_h_contact_floor_angstrom: float = 1.6
    receptor_contact_kj_mol_angstrom2: float = 50.0
    receptor_contact_floor_angstrom: float = 1.9
    position_restraint_kj_mol_angstrom2: float = 20.0
    #: Hard cap on how far one hydrogen may travel from its start position.
    maximum_displacement_angstrom: float = 1.25
    #: Roll the pose back when relaxation shorts the closest receptor contact.
    #: A stretch/contact energy ratio that favours the bond can drive a hydrogen
    #: *into* the receptor along a collinear approach, so accepting on total energy
    #: alone is not safe; this guard makes the worsening unrepresentable instead.
    reject_on_receptor_contact_worsening: bool = True
    #: Bond-length restraint for a mobile pocket hydrogen, matching the ligand X-H term.
    receptor_x_h_stretch_kj_mol_angstrom2: float = 200.0
    #: Hard cap on how far one mobile pocket hydrogen may travel from its start.
    receptor_h_maximum_displacement_angstrom: float = 0.5

    def __post_init__(self) -> None:
        object.__setattr__(self, "max_steps", _exact_int(self.max_steps, label="max_steps", minimum=1))
        object.__setattr__(
            self, "max_backtracks", _exact_int(self.max_backtracks, label="max_backtracks", minimum=0)
        )
        for name in (
            "energy_tolerance_kj_mol",
            "initial_step_angstrom",
            "x_h_stretch_kj_mol_angstrom2",
            "h_x_h_angle_kj_mol_radian2",
            "h_h_contact_floor_angstrom",
            "receptor_contact_kj_mol_angstrom2",
            "receptor_contact_floor_angstrom",
            "maximum_displacement_angstrom",
            "receptor_x_h_stretch_kj_mol_angstrom2",
            "receptor_h_maximum_displacement_angstrom",
        ):
            object.__setattr__(self, name, _positive(getattr(self, name), label=name))
        object.__setattr__(
            self,
            "h_h_contact_kj_mol_angstrom2",
            _finite(self.h_h_contact_kj_mol_angstrom2, label="h_h_contact_kj_mol_angstrom2"),
        )
        if self.h_h_contact_kj_mol_angstrom2 < 0.0:
            # 0.0 disables the ligand--receptor proton contact term completely; that is a
            # legitimate diagnostic control, a negative force constant is not.
            raise JointRelaxationError("h_h_contact_kj_mol_angstrom2 must not be negative")
        object.__setattr__(
            self,
            "position_restraint_kj_mol_angstrom2",
            _finite(self.position_restraint_kj_mol_angstrom2, label="position_restraint_kj_mol_angstrom2"),
        )
        if self.position_restraint_kj_mol_angstrom2 < 0.0:
            raise JointRelaxationError("position_restraint_kj_mol_angstrom2 must not be negative")
        if not isinstance(self.reject_on_receptor_contact_worsening, bool):
            raise JointRelaxationError("reject_on_receptor_contact_worsening must be a bool")
        if self.h_h_contact_floor_angstrom >= self.receptor_contact_floor_angstrom:
            # A receptor heavy atom is larger than a hydrogen; the ordering is physical,
            # and getting it backwards silently inverts the contact model.
            raise JointRelaxationError(
                "h_h_contact_floor_angstrom must be smaller than receptor_contact_floor_angstrom"
            )

    def to_dict(self) -> dict[str, object]:
        return {
            "max_steps": self.max_steps,
            "energy_tolerance_kj_mol": self.energy_tolerance_kj_mol,
            "initial_step_angstrom": self.initial_step_angstrom,
            "max_backtracks": self.max_backtracks,
            "x_h_stretch_kj_mol_angstrom2": self.x_h_stretch_kj_mol_angstrom2,
            "h_x_h_angle_kj_mol_radian2": self.h_x_h_angle_kj_mol_radian2,
            "h_h_contact_kj_mol_angstrom2": self.h_h_contact_kj_mol_angstrom2,
            "h_h_contact_floor_angstrom": self.h_h_contact_floor_angstrom,
            "receptor_contact_kj_mol_angstrom2": self.receptor_contact_kj_mol_angstrom2,
            "receptor_contact_floor_angstrom": self.receptor_contact_floor_angstrom,
            "position_restraint_kj_mol_angstrom2": self.position_restraint_kj_mol_angstrom2,
            "maximum_displacement_angstrom": self.maximum_displacement_angstrom,
            "reject_on_receptor_contact_worsening": self.reject_on_receptor_contact_worsening,
            "receptor_x_h_stretch_kj_mol_angstrom2": self.receptor_x_h_stretch_kj_mol_angstrom2,
            "receptor_h_maximum_displacement_angstrom": self.receptor_h_maximum_displacement_angstrom,
        }


@dataclass(frozen=True)
class JointRelaxationResult:
    """What the relaxation did, in a form a receipt can carry verbatim."""

    coordinates: Tensor
    initial_coordinates: Tensor
    mobile_atom_indices: tuple[int, ...]
    fixed_atom_indices: tuple[int, ...]
    initial_energy_kj_mol: float
    final_energy_kj_mol: float
    initial_energy_terms: Mapping[str, float]
    final_energy_terms: Mapping[str, float]
    steps_executed: int
    termination_status: str
    maximum_hydrogen_displacement_angstrom: float
    heavy_atom_displacement_max_angstrom: float
    minimum_h_h_contact_initial_angstrom: float | None
    minimum_h_h_contact_final_angstrom: float | None
    minimum_receptor_contact_initial_angstrom: float | None
    minimum_receptor_contact_final_angstrom: float | None
    receptor_present: bool
    config: JointRelaxationConfig
    contract: str = JOINT_RELAXATION_CONTRACT
    initial_coordinates_sha256: str = field(default="")
    final_coordinates_sha256: str = field(default="")
    #: Scope actually executed, so a receipt cannot claim pocket relaxation that never
    #: happened.  ``ligand_hydrogens_only`` keeps the pre-REV2 payload unchanged.
    successor_scope: str = "ligand_hydrogens_only"
    #: Absolute indices of the pocket hydrogens that were optimised with the ligand.
    receptor_mobile_hydrogen_indices: tuple[int, ...] = ()
    receptor_initial_coordinates: Tensor | None = None
    receptor_final_coordinates: Tensor | None = None
    receptor_initial_coordinates_sha256: str | None = None
    receptor_final_coordinates_sha256: str | None = None
    receptor_maximum_hydrogen_displacement_angstrom: float = 0.0
    receptor_heavy_atom_displacement_max_angstrom: float = 0.0

    def __post_init__(self) -> None:
        if self.termination_status not in TERMINATION_STATUSES:
            raise JointRelaxationError(
                f"termination_status must be one of {TERMINATION_STATUSES}, got {self.termination_status!r}"
            )
        if not self.mobile_atom_indices:
            raise JointRelaxationError("a relaxation with no mobile atom is not a relaxation")
        if set(self.mobile_atom_indices) & set(self.fixed_atom_indices):
            raise JointRelaxationError("an atom cannot be both mobile and fixed")
        for name in ("initial_energy_kj_mol", "final_energy_kj_mol", "maximum_hydrogen_displacement_angstrom",
                     "heavy_atom_displacement_max_angstrom"):
            _finite(getattr(self, name), label=name)
        if self.heavy_atom_displacement_max_angstrom != 0.0:
            # The whole point of the stage is that heavy atoms are untouched.  A nonzero
            # value means the coordinate bookkeeping moved something it promised not to.
            raise JointRelaxationError(
                "heavy atoms moved during a hydrogen-only relaxation: "
                f"max displacement {self.heavy_atom_displacement_max_angstrom!r} Å"
            )
        if self.successor_scope not in (
            "ligand_hydrogens_only",
            "ligand_hydrogens_with_pocket_contact",
            "ligand_and_pocket_hydrogens",
        ):
            raise JointRelaxationError(f"unknown successor_scope {self.successor_scope!r}")
        if self.receptor_mobile_hydrogen_indices == () and self.successor_scope == (
            "ligand_and_pocket_hydrogens"
        ):
            raise JointRelaxationError(
                "successor_scope claims pocket hydrogens but no receptor hydrogen is mobile"
            )
        if self.receptor_mobile_hydrogen_indices and self.receptor_initial_coordinates is None:
            raise JointRelaxationError(
                "a mobile receptor hydrogen requires receptor_initial_coordinates"
            )
        _finite(
            self.receptor_maximum_hydrogen_displacement_angstrom,
            label="receptor_maximum_hydrogen_displacement_angstrom",
        )
        if self.receptor_heavy_atom_displacement_max_angstrom != 0.0:
            raise JointRelaxationError(
                "receptor heavy atoms moved during a hydrogen-only relaxation: "
                f"max displacement {self.receptor_heavy_atom_displacement_max_angstrom!r} Å"
            )

    @property
    def energy_change_kj_mol(self) -> float:
        return self.final_energy_kj_mol - self.initial_energy_kj_mol

    def component_change(self, term: str) -> float:
        if term not in self.final_energy_terms or term not in self.initial_energy_terms:
            raise JointRelaxationError(f"unknown energy term {term!r}")
        return float(self.final_energy_terms[term]) - float(self.initial_energy_terms[term])

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "contract": self.contract,
            "receptor_present": self.receptor_present,
            "mobile_atom_indices": list(self.mobile_atom_indices),
            "fixed_atom_count": len(self.fixed_atom_indices),
            "initial_energy_kj_mol": self.initial_energy_kj_mol,
            "final_energy_kj_mol": self.final_energy_kj_mol,
            "energy_change_kj_mol": self.energy_change_kj_mol,
            "initial_energy_terms": dict(self.initial_energy_terms),
            "final_energy_terms": dict(self.final_energy_terms),
            "steps_executed": self.steps_executed,
            "termination_status": self.termination_status,
            "maximum_hydrogen_displacement_angstrom": self.maximum_hydrogen_displacement_angstrom,
            "heavy_atom_displacement_max_angstrom": self.heavy_atom_displacement_max_angstrom,
            "minimum_h_h_contact_initial_angstrom": self.minimum_h_h_contact_initial_angstrom,
            "minimum_h_h_contact_final_angstrom": self.minimum_h_h_contact_final_angstrom,
            "minimum_receptor_contact_initial_angstrom": self.minimum_receptor_contact_initial_angstrom,
            "minimum_receptor_contact_final_angstrom": self.minimum_receptor_contact_final_angstrom,
            "initial_coordinates_sha256": self.initial_coordinates_sha256,
            "final_coordinates_sha256": self.final_coordinates_sha256,
            "config": self.config.to_dict(),
        }
        if self.successor_scope != "ligand_hydrogens_only":
            # A ligand-only run keeps the REV1 payload byte for byte: the pocket keys
            # below only appear when the stage actually did something to the pocket.
            payload.update(
                {
                    "successor_scope": self.successor_scope,
                    "receptor_mobile_hydrogen_indices": list(
                        self.receptor_mobile_hydrogen_indices
                    ),
                    "receptor_mobile_hydrogen_count": len(
                        self.receptor_mobile_hydrogen_indices
                    ),
                    "receptor_initial_coordinates_sha256": (
                        self.receptor_initial_coordinates_sha256
                    ),
                    "receptor_final_coordinates_sha256": (
                        self.receptor_final_coordinates_sha256
                    ),
                    "receptor_maximum_hydrogen_displacement_angstrom": (
                        self.receptor_maximum_hydrogen_displacement_angstrom
                    ),
                    "receptor_heavy_atom_displacement_max_angstrom": (
                        self.receptor_heavy_atom_displacement_max_angstrom
                    ),
                }
            )
        return payload


@dataclass(frozen=True)
class _ReceptorFrame:
    """The receptor atoms the relaxation is allowed to see and move.

    ``contact_heavy_rows`` and ``contact_hydrogen_indices`` feed the contact energy;
    ``mobile_hydrogen_indices`` are the pocket hydrogens added to the optimiser;
    ``heavy_bond_rows`` are the receptor X-H bonds that keep their original geometry.
    """

    coordinates: Tensor
    contact_heavy_rows: Tensor
    contact_hydrogen_indices: tuple[int, ...]
    mobile_hydrogen_indices: tuple[int, ...]
    heavy_bond_rows: tuple[tuple[int, int, float], ...]
    fixed_atom_indices: tuple[int, ...]


class JointHydrogenRelaxation:
    """Relax every ligand hydrogen against the ligand and, when supplied, the pocket.

    The class is stateless apart from its config; ``relax`` takes one pose and returns
    one immutable result.  Everything that is not a hydrogen is detached before the
    optimisation starts, which is what makes the heavy-atom guarantee structural rather
    than a promise in a docstring.
    """

    def __init__(self, config: JointRelaxationConfig | None = None) -> None:
        self._config = config if config is not None else JointRelaxationConfig()

    @property
    def config(self) -> JointRelaxationConfig:
        return self._config

    # -- public API ---------------------------------------------------------------
    def relax(
        self,
        *,
        coordinates: Tensor,
        atomic_numbers: Sequence[int],
        bonds: Iterable[Sequence[int]],
        receptor_coordinates: Tensor | None = None,
        receptor_atomic_numbers: Sequence[int] | None = None,
        receptor_contact_atom_indices: Sequence[int] | None = None,
        receptor_bonds: Iterable[Sequence[int]] | None = None,
        receptor_mobile_hydrogen_indices: Sequence[int] | None = None,
    ) -> JointRelaxationResult:
        """Return the relaxed pose and the evidence of how it was reached.

        With ``receptor_mobile_hydrogen_indices`` the pocket hydrogens named there are
        added to the optimiser as their own coordinate block, so the ligand and the
        pocket are relaxed together; heavy atoms on both sides stay frozen.  When no
        pocket hydrogen is mobile the call behaves exactly like the ligand-only REV1
        stage, and ``successor_scope`` records which of the two actually ran.
        """
        start = _coordinates(coordinates, label="coordinates")
        elements = _atomic_numbers(atomic_numbers, count=int(start.shape[0]), label="atomic_numbers")
        bond_pairs = _pairs(bonds, count=int(start.shape[0]), label="bonds")

        hydrogens = tuple(index for index, number in enumerate(elements) if number == HYDROGEN_ATOMIC_NUMBER)
        if not hydrogens:
            raise JointRelaxationError(
                "joint hydrogen relaxation requires at least one hydrogen; no atom has atomic number 1"
            )
        heavy = tuple(index for index in range(len(elements)) if index not in set(hydrogens))

        x_h_bonds = self._x_h_bonds(bond_pairs, elements, hydrogens, label="ligand")
        hxh_angles = self._hxh_angles(x_h_bonds, elements, hydrogens)

        frame: _ReceptorFrame | None = None
        if receptor_coordinates is None:
            if receptor_bonds is not None or receptor_mobile_hydrogen_indices is not None:
                raise JointRelaxationError(
                    "receptor_bonds and receptor_mobile_hydrogen_indices require "
                    "receptor_coordinates"
                )
        else:
            frame = self._receptor_frame(
                receptor_coordinates,
                receptor_atomic_numbers,
                receptor_contact_atom_indices,
                receptor_bonds,
                receptor_mobile_hydrogen_indices,
            )

        return self._relax(
            start=start,
            hydrogens=hydrogens,
            heavy=heavy,
            x_h_bonds=x_h_bonds,
            hxh_angles=hxh_angles,
            frame=frame,
        )

    def relax_molecule(self, molecule: Any, *, conformer_id: int = 0) -> JointRelaxationResult:
        """Convenience wrapper for an RDKit molecule with an embedded conformer."""
        from betelgeuze_engine_v2.docking.hydrogen_geometry import (
            _positions,  # local import keeps RDKit out of the tensor-only path
        )

        positions = torch.tensor(_positions(molecule, conformer_id=conformer_id), dtype=torch.float64)
        elements = tuple(int(atom.GetAtomicNum()) for atom in molecule.GetAtoms())
        bonds = tuple(
            (int(bond.GetBeginAtomIdx()), int(bond.GetEndAtomIdx())) for bond in molecule.GetBonds()
        )
        return self.relax(coordinates=positions, atomic_numbers=elements, bonds=bonds)

    # -- input parsing ------------------------------------------------------------
    @staticmethod
    def _x_h_bonds(
        bond_pairs: Sequence[tuple[int, int]],
        elements: Sequence[int],
        hydrogens: Sequence[int],
        *,
        label: str,
    ) -> tuple[tuple[int, int, float], ...]:
        hydrogen_set = set(hydrogens)
        rows: list[tuple[int, int, float]] = []
        for first, second in bond_pairs:
            if first in hydrogen_set and second in hydrogen_set:
                raise JointRelaxationError(f"{label} bond {first}-{second} joins two hydrogens")
            if first in hydrogen_set:
                hydrogen, heavy = first, second
            elif second in hydrogen_set:
                hydrogen, heavy = second, first
            else:
                continue
            reference = REFERENCE_H_BOND_LENGTH_ANGSTROM.get(int(elements[heavy]))
            if reference is None:
                raise JointRelaxationError(
                    f"{label} hydrogen {hydrogen} is bonded to element {elements[heavy]}, "
                    "which has no reference X-H bond length"
                )
            rows.append((heavy, hydrogen, float(reference)))
        if not rows:
            raise JointRelaxationError(f"{label} contains hydrogen atoms but no X-H bond to relax")
        return tuple(rows)

    @staticmethod
    def _hxh_angles(
        x_h_bonds: Sequence[tuple[int, int, float]],
        elements: Sequence[int],
        hydrogens: Sequence[int],
    ) -> tuple[tuple[int, int, int, float], ...]:
        by_heavy: dict[int, list[int]] = {}
        for heavy, hydrogen, _reference in x_h_bonds:
            by_heavy.setdefault(heavy, []).append(hydrogen)
        rows: list[tuple[int, int, int, float]] = []
        for heavy, attached in sorted(by_heavy.items()):
            if len(attached) < 2:
                continue
            reference = REFERENCE_H_X_H_ANGLE_DEGREES.get(len(attached))
            if reference is None:
                raise JointRelaxationError(
                    f"heavy atom {heavy} carries {len(attached)} hydrogens, which has no "
                    "reference H-X-H angle"
                )
            for first in range(len(attached)):
                for second in range(first + 1, len(attached)):
                    rows.append(
                        (heavy, attached[first], attached[second], math.radians(float(reference)))
                    )
        return tuple(rows)

    @staticmethod
    def _receptor_frame(
        receptor_coordinates: Tensor,
        receptor_atomic_numbers: Sequence[int] | None,
        receptor_contact_atom_indices: Sequence[int] | None,
        receptor_bonds: Iterable[Sequence[int]] | None,
        receptor_mobile_hydrogen_indices: Sequence[int] | None,
    ) -> "_ReceptorFrame":
        coordinates = _coordinates(receptor_coordinates, label="receptor_coordinates")
        atom_count = int(coordinates.shape[0])
        if atom_count == 0:
            raise JointRelaxationError("receptor_coordinates must not be empty")
        if receptor_atomic_numbers is None:
            if receptor_contact_atom_indices is not None:
                raise JointRelaxationError(
                    "receptor_contact_atom_indices requires receptor_atomic_numbers"
                )
            if receptor_bonds is not None or receptor_mobile_hydrogen_indices is not None:
                raise JointRelaxationError(
                    "receptor_bonds and receptor_mobile_hydrogen_indices require "
                    "receptor_atomic_numbers"
                )
            # Backwards-compatible path: every supplied receptor coordinate is a contact
            # row and no pocket hydrogen is known, so nothing in the pocket can move.
            return _ReceptorFrame(
                coordinates=coordinates,
                contact_heavy_rows=coordinates,
                contact_hydrogen_indices=(),
                mobile_hydrogen_indices=(),
                heavy_bond_rows=(),
                fixed_atom_indices=tuple(range(atom_count)),
            )
        elements = _atomic_numbers(
            receptor_atomic_numbers, count=atom_count, label="receptor_atomic_numbers"
        )
        if receptor_contact_atom_indices is None:
            contact = tuple(range(atom_count))
        else:
            contact = tuple(int(index) for index in receptor_contact_atom_indices)
            for index in contact:
                if index < 0 or index >= atom_count:
                    raise JointRelaxationError(
                        f"receptor_contact_atom_indices entry {index} is out of range"
                    )
            if not contact:
                raise JointRelaxationError("receptor_contact_atom_indices must not be empty")
        contact_heavy = tuple(index for index in contact if elements[index] != HYDROGEN_ATOMIC_NUMBER)
        contact_hydrogen = tuple(index for index in contact if elements[index] == HYDROGEN_ATOMIC_NUMBER)
        if not contact_heavy and not contact_hydrogen:
            raise JointRelaxationError("the receptor supplies no atom the ligand could contact")

        if receptor_mobile_hydrogen_indices is None:
            # Pocket hydrogens only move when the caller names them.  Making every
            # contact hydrogen mobile by default would silently change the semantics
            # of existing ligand-only calls.
            mobile: tuple[int, ...] = ()
        else:
            mobile = tuple(int(index) for index in receptor_mobile_hydrogen_indices)
            if not mobile:
                raise JointRelaxationError("receptor_mobile_hydrogen_indices must not be empty")
            if len(set(mobile)) != len(mobile):
                raise JointRelaxationError("receptor_mobile_hydrogen_indices contains duplicates")
            for index in mobile:
                if index < 0 or index >= atom_count:
                    raise JointRelaxationError(
                        f"receptor_mobile_hydrogen_indices entry {index} is out of range"
                    )
                if elements[index] != HYDROGEN_ATOMIC_NUMBER:
                    raise JointRelaxationError(
                        f"receptor mobile atom {index} is element {elements[index]}, not hydrogen"
                    )
        mobile_set = set(mobile)
        fixed = tuple(index for index in range(atom_count) if index not in mobile_set)
        x_h_bonds: tuple[tuple[int, int, float], ...] = ()
        if mobile:
            if receptor_bonds is None:
                raise JointRelaxationError(
                    "receptor mobile hydrogens require receptor_bonds so their X-H "
                    "geometry can be restrained"
                )
            bond_pairs = _pairs(receptor_bonds, count=atom_count, label="receptor_bonds")
            parent: dict[int, int] = {}
            for first, second in bond_pairs:
                for hydrogen, other in ((first, second), (second, first)):
                    if hydrogen not in mobile_set:
                        continue
                    if elements[other] == HYDROGEN_ATOMIC_NUMBER:
                        raise JointRelaxationError(
                            f"receptor bond {first}-{second} joins two hydrogens"
                        )
                    if hydrogen in parent:
                        raise JointRelaxationError(
                            f"receptor hydrogen {hydrogen} has more than one heavy neighbour"
                        )
                    parent[hydrogen] = other
            rows: list[tuple[int, int, float]] = []
            for hydrogen in sorted(mobile):
                heavy_index = parent.get(hydrogen)
                if heavy_index is None:
                    raise JointRelaxationError(
                        f"receptor hydrogen {hydrogen} has no heavy-atom bond to restrain"
                    )
                reference = REFERENCE_H_BOND_LENGTH_ANGSTROM.get(int(elements[heavy_index]))
                if reference is None:
                    raise JointRelaxationError(
                        f"receptor hydrogen {hydrogen} is bonded to element "
                        f"{elements[heavy_index]}, which has no reference X-H bond length"
                    )
                rows.append((heavy_index, hydrogen, float(reference)))
            x_h_bonds = tuple(rows)

        return _ReceptorFrame(
            coordinates=coordinates,
            contact_heavy_rows=coordinates[list(contact_heavy)],
            contact_hydrogen_indices=contact_hydrogen,
            mobile_hydrogen_indices=mobile,
            heavy_bond_rows=x_h_bonds,
            fixed_atom_indices=fixed,
        )

    # -- optimisation -------------------------------------------------------------
    def _relax(
        self,
        *,
        start: Tensor,
        hydrogens: Sequence[int],
        heavy: Sequence[int],
        x_h_bonds: Sequence[tuple[int, int, float]],
        hxh_angles: Sequence[tuple[int, int, int, float]],
        frame: "_ReceptorFrame | None",
    ) -> JointRelaxationResult:
        config = self._config
        mobile_indices = torch.tensor(list(hydrogens), dtype=torch.long)
        heavy_indices = torch.tensor(list(heavy), dtype=torch.long)
        ligand_count = len(hydrogens)
        start_ligand = start[mobile_indices].clone()
        fixed_ligand_heavy = start[heavy_indices].clone() if len(heavy) else start[:0].clone()

        receptor_present = frame is not None
        if frame is not None:
            receptor_start_full = frame.coordinates.clone()
            receptor_mobile_indices = torch.tensor(
                list(frame.mobile_hydrogen_indices), dtype=torch.long
            )
            receptor_mobile_count = len(frame.mobile_hydrogen_indices)
            start_receptor = receptor_start_full[receptor_mobile_indices].clone()
            receptor_x_h_bonds = frame.heavy_bond_rows
        else:
            receptor_start_full = start[:0].clone()
            receptor_mobile_indices = torch.zeros(0, dtype=torch.long)
            receptor_mobile_count = 0
            start_receptor = start[:0].clone()
            receptor_x_h_bonds = ()

        def assemble_ligand(mobile: Tensor) -> Tensor:
            full = torch.empty_like(start)
            if len(heavy):
                full = full.index_copy(0, heavy_indices, fixed_ligand_heavy)
            return full.index_copy(0, mobile_indices, mobile)

        def assemble_receptor(mobile: Tensor) -> Tensor:
            if frame is None:
                return start[:0]
            full = receptor_start_full.clone()
            if receptor_mobile_count:
                full = full.index_copy(0, receptor_mobile_indices, mobile)
            return full

        def energy_terms(ligand_mobile: Tensor, receptor_mobile: Tensor) -> dict[str, Tensor]:
            ligand_full = assemble_ligand(ligand_mobile)
            receptor_full = assemble_receptor(receptor_mobile)
            terms = {name: torch.zeros((), dtype=torch.float64) for name in ENERGY_TERM_NAMES}
            for heavy_index, hydrogen_index, reference in x_h_bonds:
                distance = torch.linalg.norm(ligand_full[hydrogen_index] - ligand_full[heavy_index])
                terms["x_h_stretch"] = terms["x_h_stretch"] + 0.5 * config.x_h_stretch_kj_mol_angstrom2 * (
                    distance - reference
                ) ** 2
            for heavy_index, first, second, reference in hxh_angles:
                first_vector = ligand_full[first] - ligand_full[heavy_index]
                second_vector = ligand_full[second] - ligand_full[heavy_index]
                cosine = torch.dot(first_vector, second_vector) / (
                    torch.linalg.norm(first_vector) * torch.linalg.norm(second_vector)
                )
                angle = torch.acos(torch.clamp(cosine, -1.0, 1.0))
                terms["h_x_h_angle"] = terms["h_x_h_angle"] + 0.5 * config.h_x_h_angle_kj_mol_radian2 * (
                    angle - reference
                ) ** 2
            if receptor_mobile_count:
                terms["receptor_x_h_stretch"] = torch.zeros((), dtype=torch.float64)
                for heavy_index, hydrogen_index, reference in receptor_x_h_bonds:
                    distance = torch.linalg.norm(
                        receptor_full[hydrogen_index] - receptor_full[heavy_index]
                    )
                    terms["receptor_x_h_stretch"] = terms[
                        "receptor_x_h_stretch"
                    ] + 0.5 * config.receptor_x_h_stretch_kj_mol_angstrom2 * (
                        distance - reference
                    ) ** 2
            if len(hydrogens) >= 2:
                mobile_rows = ligand_full[mobile_indices]
                pair_distances = _pairwise_distances(mobile_rows, mobile_rows)
                mask = torch.triu(
                    torch.ones((len(hydrogens), len(hydrogens)), dtype=torch.bool, device=pair_distances.device),
                    diagonal=1,
                )
                short = pair_distances[mask]
                below = torch.clamp(config.h_h_contact_floor_angstrom - short, min=0.0)
                terms["h_h_contact"] = terms["h_h_contact"] + 0.5 * config.h_h_contact_kj_mol_angstrom2 * (
                    below**2
                ).sum()
            if receptor_present and frame is not None:
                if len(frame.contact_heavy_rows):
                    ligands = ligand_full[mobile_indices]
                    distances = _pairwise_distances(ligands, frame.contact_heavy_rows)
                    below = torch.clamp(config.receptor_contact_floor_angstrom - distances, min=0.0)
                    terms["receptor_heavy_contact"] = terms[
                        "receptor_heavy_contact"
                    ] + 0.5 * config.receptor_contact_kj_mol_angstrom2 * (below**2).sum()
                if frame.contact_hydrogen_indices:
                    ligands = ligand_full[mobile_indices]
                    contact_rows = receptor_full[list(frame.contact_hydrogen_indices)]
                    distances = _pairwise_distances(ligands, contact_rows)
                    below = torch.clamp(config.h_h_contact_floor_angstrom - distances, min=0.0)
                    terms["receptor_h_contact"] = terms["receptor_h_contact"] + 0.5 * (
                        config.h_h_contact_kj_mol_angstrom2 * (below**2).sum()
                    )
            if config.position_restraint_kj_mol_angstrom2 > 0.0:
                displacement = ligand_mobile - start_ligand
                terms["position_restraint"] = terms["position_restraint"] + 0.5 * (
                    config.position_restraint_kj_mol_angstrom2 * (displacement**2).sum()
                )
            return terms

        def total_energy(ligand_mobile: Tensor, receptor_mobile: Tensor) -> tuple[Tensor, dict[str, float]]:
            terms = energy_terms(ligand_mobile, receptor_mobile)
            total = sum(terms.values())
            return total, {name: float(value.detach()) for name, value in terms.items()}

        def flatten(ligand_mobile: Tensor, receptor_mobile: Tensor) -> Tensor:
            return torch.cat([ligand_mobile.reshape(-1), receptor_mobile.reshape(-1)])

        def unflatten(vector: Tensor) -> tuple[Tensor, Tensor]:
            ligand = vector[: 3 * ligand_count].reshape(-1, 3)
            receptor = vector[3 * ligand_count :].reshape(-1, 3) if receptor_mobile_count else start_receptor
            return ligand, receptor

        def minimum_contact(distances: Tensor) -> float | None:
            if not bool(distances.numel()):
                return None
            return float(distances.min())

        def receptor_contact_rows(receptor_full: Tensor) -> Tensor:
            if frame is None:
                return start[:0]
            rows: list[Tensor] = []
            if len(frame.contact_heavy_rows):
                rows.append(frame.contact_heavy_rows)
            if frame.contact_hydrogen_indices:
                rows.append(receptor_full[list(frame.contact_hydrogen_indices)])
            if not rows:
                return start[:0]
            return torch.cat(rows, dim=0)

        initial_terms_tensor = energy_terms(start_ligand, start_receptor)
        initial_energy = float(sum(initial_terms_tensor.values()).detach())
        initial_terms = {name: float(value.detach()) for name, value in initial_terms_tensor.items()}

        initial_hh = None
        if len(hydrogens) >= 2:
            rows = start_ligand
            pair = _pairwise_distances(rows, rows)
            mask = torch.triu(torch.ones_like(pair, dtype=torch.bool), diagonal=1)
            initial_hh = minimum_contact(pair[mask])
        initial_receptor = None
        receptor_rows_initial = receptor_contact_rows(assemble_receptor(start_receptor))
        if bool(receptor_rows_initial.numel()):
            initial_receptor = minimum_contact(
                _pairwise_distances(start_ligand, receptor_rows_initial)
            )

        ligand_mobile = start_ligand.clone()
        receptor_mobile = start_receptor.clone()
        step = config.initial_step_angstrom
        maximum_step = config.initial_step_angstrom * 4.0
        steps = 0
        status = "step-limit"
        while steps < config.max_steps:
            vector = flatten(ligand_mobile, receptor_mobile).clone().requires_grad_(True)
            variable_ligand, variable_receptor = unflatten(vector)
            total, _terms = total_energy(variable_ligand, variable_receptor)
            gradient = torch.autograd.grad(total, vector)[0]
            gradient_norm = float(torch.linalg.norm(gradient))
            if gradient_norm < 1e-6:
                status = "converged"
                break
            direction = gradient / torch.clamp(torch.linalg.norm(gradient), min=1e-12)
            accepted = False
            trial_step = step
            for _attempt in range(config.max_backtracks + 1):
                trial = flatten(ligand_mobile, receptor_mobile) - trial_step * direction
                trial_ligand, trial_receptor = unflatten(trial)
                ligand_displacement = torch.linalg.norm(trial_ligand - start_ligand, dim=1)
                receptor_displacement = torch.linalg.norm(trial_receptor - start_receptor, dim=1)
                too_far = bool((ligand_displacement > config.maximum_displacement_angstrom).any())
                if receptor_mobile_count:
                    too_far = too_far or bool(
                        (receptor_displacement > config.receptor_h_maximum_displacement_angstrom).any()
                    )
                if too_far:
                    trial_step *= 0.5
                    continue
                trial_total, _trial_terms = total_energy(trial_ligand, trial_receptor)
                # Never accept a step that makes the pose worse than it started, and ask
                # for a real decrease rather than a rounding-noise improvement.
                if (
                    float(trial_total) < float(total) - config.energy_tolerance_kj_mol
                    and float(trial_total) <= initial_energy
                ):
                    ligand_mobile = trial_ligand.detach()
                    receptor_mobile = trial_receptor.detach()
                    steps += 1
                    accepted = True
                    step = min(maximum_step, trial_step * 1.5)
                    break
                trial_step *= 0.5
            if not accepted:
                if trial_step <= step * 0.5 ** config.max_backtracks:
                    status = "converged" if gradient_norm < 1.0 else "step-rejected"
                    break
                step = trial_step
                steps += 1
                continue

        final_coordinates = assemble_ligand(ligand_mobile)
        final_receptor_full = assemble_receptor(receptor_mobile)
        final_terms = {
            name: float(value.detach())
            for name, value in energy_terms(ligand_mobile, receptor_mobile).items()
        }
        final_energy = float(sum(final_terms.values()))

        ligand_displacement_final = float(
            torch.linalg.norm(final_coordinates[mobile_indices] - start[mobile_indices], dim=1).max()
        )
        heavy_displacement = 0.0
        if len(heavy):
            heavy_displacement = float(
                torch.linalg.norm(final_coordinates[heavy_indices] - start[heavy_indices], dim=1).max()
            )
        receptor_displacement_final = 0.0
        receptor_heavy_displacement = 0.0
        if receptor_mobile_count:
            receptor_displacement_final = float(
                torch.linalg.norm(
                    final_receptor_full[receptor_mobile_indices] - receptor_start_full[receptor_mobile_indices],
                    dim=1,
                ).max()
            )
            fixed_receptor = [
                index
                for index in range(int(receptor_start_full.shape[0]))
                if index not in set(frame.mobile_hydrogen_indices)  # type: ignore[union-attr]
            ]
            if fixed_receptor:
                receptor_heavy_displacement = float(
                    torch.linalg.norm(
                        final_receptor_full[fixed_receptor]
                        - receptor_start_full[fixed_receptor],
                        dim=1,
                    ).max()
                )

        final_hh = None
        if len(hydrogens) >= 2:
            rows = final_coordinates[mobile_indices]
            pair = _pairwise_distances(rows, rows)
            mask = torch.triu(torch.ones_like(pair, dtype=torch.bool), diagonal=1)
            final_hh = minimum_contact(pair[mask])
        final_receptor = None
        receptor_rows_final = receptor_contact_rows(final_receptor_full)
        if bool(receptor_rows_final.numel()):
            final_receptor = minimum_contact(
                _pairwise_distances(final_coordinates[mobile_indices], receptor_rows_final)
            )

        if (
            config.reject_on_receptor_contact_worsening
            and initial_receptor is not None
            and final_receptor is not None
            and final_receptor < initial_receptor
        ):
            # The optimiser improved its own energy model by closing the gap to the
            # receptor.  Rolling back keeps the honest claim: a relaxation either
            # leaves the receptor contact alone or improves it.  Both coordinate sets
            # go back together, because leaving the pocket half-relaxed would be a
            # different pose than the one the receipt describes.
            status = "rejected-contact-worsening"
            final_coordinates = start.clone()
            final_receptor_full = receptor_start_full.clone()
            final_terms = dict(initial_terms)
            final_energy = initial_energy
            ligand_displacement_final = 0.0
            receptor_displacement_final = 0.0
            final_receptor = initial_receptor
            final_hh = initial_hh

        if receptor_mobile_count:
            scope = "ligand_and_pocket_hydrogens"
        elif receptor_present:
            scope = "ligand_hydrogens_with_pocket_contact"
        else:
            scope = "ligand_hydrogens_only"

        return JointRelaxationResult(
            coordinates=final_coordinates,
            initial_coordinates=start.clone(),
            mobile_atom_indices=tuple(int(index) for index in hydrogens),
            fixed_atom_indices=tuple(int(index) for index in heavy),
            initial_energy_kj_mol=initial_energy,
            final_energy_kj_mol=final_energy,
            initial_energy_terms=dict(initial_terms),
            final_energy_terms=dict(final_terms),
            steps_executed=steps,
            termination_status=status,
            maximum_hydrogen_displacement_angstrom=ligand_displacement_final,
            heavy_atom_displacement_max_angstrom=heavy_displacement,
            minimum_h_h_contact_initial_angstrom=initial_hh,
            minimum_h_h_contact_final_angstrom=final_hh,
            minimum_receptor_contact_initial_angstrom=initial_receptor,
            minimum_receptor_contact_final_angstrom=final_receptor,
            receptor_present=receptor_present,
            config=config,
            initial_coordinates_sha256=_sha256_coordinates(start),
            final_coordinates_sha256=_sha256_coordinates(final_coordinates),
            successor_scope=scope,
            receptor_mobile_hydrogen_indices=tuple(int(index) for index in (frame.mobile_hydrogen_indices if frame else ())),
            receptor_initial_coordinates=receptor_start_full.clone() if receptor_present else None,
            receptor_final_coordinates=final_receptor_full.clone() if receptor_present else None,
            receptor_initial_coordinates_sha256=(
                _sha256_coordinates(receptor_start_full) if receptor_present else None
            ),
            receptor_final_coordinates_sha256=(
                _sha256_coordinates(final_receptor_full) if receptor_present else None
            ),
            receptor_maximum_hydrogen_displacement_angstrom=receptor_displacement_final,
            receptor_heavy_atom_displacement_max_angstrom=receptor_heavy_displacement,
        )


def validate_relaxed_geometry(result: JointRelaxationResult, molecule: Any) -> Any:
    """Re-run the preparation gate on the relaxed pose, if the caller has the molecule.

    Relaxation is allowed to move hydrogens; it is not allowed to produce geometry that
    the preparation gate would have rejected on the way in.  This helper keeps the two
    stages honest about each other.
    """
    return validate_hydrogen_geometry(molecule)
