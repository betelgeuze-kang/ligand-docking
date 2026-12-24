"""Deterministic, bounded rigid-body and torsion numerical refinement.

This module is an independent P0 research core.  It deliberately has no
dependency on W1/W2 modules, the docking pipeline, a scorer, or a real
molecular force field.  Callers inject a synthetic objective over Cartesian
coordinates.  The core is fail-closed: any run that does not converge returns
the exact starting coordinates and records its attempted steps.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from numbers import Real
import operator
import struct
from typing import Any, Callable

import torch


P0_REFINEMENT_ALGORITHM_ID = (
    "betelgeuze.engine_v2_p0_refinement_rigid_torsion_lbfgs/1.0.0"
)
P0_REFINEMENT_CONFIG_SCHEMA_ID = (
    "betelgeuze.engine_v2_p0_refinement_rigid_torsion_config/1.0.0"
)
P0_REFINEMENT_RESULT_SCHEMA_ID = (
    "betelgeuze.engine_v2_p0_refinement_rigid_torsion_result/1.0.0"
)

MAX_P0_REFINEMENT_ATOMS = 2_048
MAX_P0_REFINEMENT_ROTORS = 256
MAX_P0_REFINEMENT_ITERATIONS = 1_000
MAX_P0_REFINEMENT_LBFGS_MEMORY = 32
MAX_P0_REFINEMENT_BACKTRACKS = 64
MAX_P0_REFINEMENT_EVALUATIONS = 100_000
ROTATION_CHART_SINGULARITY_SINE_TOLERANCE = 1.0e-9

P0_REFINEMENT_SCIENTIFIC_BLOCKERS = (
    "p0_numerical_core_not_scientifically_validated",
    "synthetic_fixture_only",
    "no_real_molecule_docking_or_scorer_integration",
    "no_molecular_dynamics_or_free_energy_claim",
    "independent_rotors_only_nested_torsions_not_implemented",
    "hold_all_arms_remains_in_force",
    "production_activation_prohibited",
)


class P0RefinementError(ValueError):
    """Typed failure for an invalid P0 refinement request or objective."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class P0RefinementConfigError(P0RefinementError):
    """The bounded numerical configuration is invalid."""


class P0RefinementInputError(P0RefinementError):
    """The model, state, or injected objective contract is invalid."""


def _canonical_json_bytes(value: object) -> bytes:
    try:
        return json.dumps(
            value,
            allow_nan=False,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise P0RefinementError(
            "noncanonical_json", "payload is not canonical finite JSON"
        ) from exc


def _sha256_json(value: object) -> str:
    return hashlib.sha256(_canonical_json_bytes(value)).hexdigest()


def _coordinate_bytes(coordinates: torch.Tensor) -> bytes:
    values = (
        coordinates.detach()
        .to(device="cpu", dtype=torch.float64)
        .contiguous()
        .view(-1)
        .tolist()
    )
    return struct.pack(f"<{len(values)}d", *values)


def _coordinate_sha256(coordinates: torch.Tensor) -> str:
    return hashlib.sha256(_coordinate_bytes(coordinates)).hexdigest()


def _exact_int(
    value: object,
    *,
    name: str,
    minimum: int,
    maximum: int,
    error_type: type[P0RefinementError],
) -> int:
    if isinstance(value, bool):
        raise error_type("invalid_integer", f"{name} must be an integer")
    try:
        result = int(operator.index(value))
    except TypeError:
        raise error_type("invalid_integer", f"{name} must be an integer") from None
    if result < minimum or result > maximum:
        raise error_type(
            "integer_out_of_range",
            f"{name} must be in [{minimum},{maximum}]",
        )
    return result


def _finite_float(
    value: object,
    *,
    name: str,
    error_type: type[P0RefinementError],
    minimum: float | None = None,
    maximum: float | None = None,
    minimum_inclusive: bool = True,
    maximum_inclusive: bool = True,
) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise error_type("invalid_number", f"{name} must be a finite real number")
    result = float(value)
    if not math.isfinite(result):
        raise error_type("nonfinite_number", f"{name} must be finite")
    if minimum is not None:
        invalid = result < minimum if minimum_inclusive else result <= minimum
        if invalid:
            relation = ">=" if minimum_inclusive else ">"
            raise error_type(
                "number_out_of_range",
                f"{name} must be {relation} {minimum}",
            )
    if maximum is not None:
        invalid = result > maximum if maximum_inclusive else result >= maximum
        if invalid:
            relation = "<=" if maximum_inclusive else "<"
            raise error_type(
                "number_out_of_range",
                f"{name} must be {relation} {maximum}",
            )
    return result


def _float_tensor(
    value: object,
    *,
    name: str,
    shape: tuple[int, ...] | None = None,
    error_type: type[P0RefinementError] = P0RefinementInputError,
) -> torch.Tensor:
    try:
        tensor = torch.as_tensor(value, dtype=torch.float64, device="cpu")
    except (TypeError, ValueError, RuntimeError) as exc:
        raise error_type("invalid_tensor", f"{name} must be a real tensor") from exc
    if tensor.is_complex():
        raise error_type("invalid_tensor", f"{name} must be real")
    tensor = tensor.detach().clone()
    if shape is not None and tuple(tensor.shape) != shape:
        raise error_type(
            "invalid_shape",
            f"{name} must have shape {shape}, got {tuple(tensor.shape)}",
        )
    if not bool(torch.isfinite(tensor).all()):
        raise error_type("nonfinite_tensor", f"{name} must contain only finite values")
    return tensor


@dataclass(frozen=True, slots=True)
class P0RefinementConfig:
    """Bounded deterministic L-BFGS + monotone backtracking configuration."""

    max_iterations: int = 100
    lbfgs_memory_size: int = 8
    max_backtracks: int = 16
    backtrack_factor: float = 0.5
    armijo_constant: float = 1.0e-4
    gradient_tolerance: float = 1.0e-6
    max_translation_step_angstrom: float = 0.5
    max_rotation_step_radians: float = 0.25
    max_torsion_step_radians: float = 0.25
    max_evaluations: int = 10_000
    schema_id: str = P0_REFINEMENT_CONFIG_SCHEMA_ID

    def __post_init__(self) -> None:
        if self.schema_id != P0_REFINEMENT_CONFIG_SCHEMA_ID:
            raise P0RefinementConfigError(
                "unsupported_schema", "unsupported P0 refinement config schema"
            )
        object.__setattr__(
            self,
            "max_iterations",
            _exact_int(
                self.max_iterations,
                name="max_iterations",
                minimum=1,
                maximum=MAX_P0_REFINEMENT_ITERATIONS,
                error_type=P0RefinementConfigError,
            ),
        )
        object.__setattr__(
            self,
            "lbfgs_memory_size",
            _exact_int(
                self.lbfgs_memory_size,
                name="lbfgs_memory_size",
                minimum=0,
                maximum=MAX_P0_REFINEMENT_LBFGS_MEMORY,
                error_type=P0RefinementConfigError,
            ),
        )
        object.__setattr__(
            self,
            "max_backtracks",
            _exact_int(
                self.max_backtracks,
                name="max_backtracks",
                minimum=1,
                maximum=MAX_P0_REFINEMENT_BACKTRACKS,
                error_type=P0RefinementConfigError,
            ),
        )
        object.__setattr__(
            self,
            "max_evaluations",
            _exact_int(
                self.max_evaluations,
                name="max_evaluations",
                minimum=1,
                maximum=MAX_P0_REFINEMENT_EVALUATIONS,
                error_type=P0RefinementConfigError,
            ),
        )
        object.__setattr__(
            self,
            "backtrack_factor",
            _finite_float(
                self.backtrack_factor,
                name="backtrack_factor",
                error_type=P0RefinementConfigError,
                minimum=0.0,
                maximum=1.0,
                minimum_inclusive=False,
                maximum_inclusive=False,
            ),
        )
        object.__setattr__(
            self,
            "armijo_constant",
            _finite_float(
                self.armijo_constant,
                name="armijo_constant",
                error_type=P0RefinementConfigError,
                minimum=0.0,
                maximum=1.0,
                minimum_inclusive=True,
                maximum_inclusive=False,
            ),
        )
        object.__setattr__(
            self,
            "gradient_tolerance",
            _finite_float(
                self.gradient_tolerance,
                name="gradient_tolerance",
                error_type=P0RefinementConfigError,
                minimum=0.0,
                maximum=1.0e3,
                minimum_inclusive=False,
                maximum_inclusive=True,
            ),
        )
        object.__setattr__(
            self,
            "max_translation_step_angstrom",
            _finite_float(
                self.max_translation_step_angstrom,
                name="max_translation_step_angstrom",
                error_type=P0RefinementConfigError,
                minimum=0.0,
                maximum=10.0,
                minimum_inclusive=False,
                maximum_inclusive=True,
            ),
        )
        object.__setattr__(
            self,
            "max_rotation_step_radians",
            _finite_float(
                self.max_rotation_step_radians,
                name="max_rotation_step_radians",
                error_type=P0RefinementConfigError,
                minimum=0.0,
                maximum=math.pi,
                minimum_inclusive=False,
                maximum_inclusive=True,
            ),
        )
        object.__setattr__(
            self,
            "max_torsion_step_radians",
            _finite_float(
                self.max_torsion_step_radians,
                name="max_torsion_step_radians",
                error_type=P0RefinementConfigError,
                minimum=0.0,
                maximum=math.pi,
                minimum_inclusive=False,
                maximum_inclusive=True,
            ),
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_id": self.schema_id,
            "max_iterations": self.max_iterations,
            "lbfgs_memory_size": self.lbfgs_memory_size,
            "max_backtracks": self.max_backtracks,
            "backtrack_factor": self.backtrack_factor,
            "armijo_constant": self.armijo_constant,
            "gradient_tolerance": self.gradient_tolerance,
            "max_translation_step_angstrom": self.max_translation_step_angstrom,
            "max_rotation_step_radians": self.max_rotation_step_radians,
            "max_torsion_step_radians": self.max_torsion_step_radians,
            "max_evaluations": self.max_evaluations,
        }

    @property
    def fingerprint_sha256(self) -> str:
        return _sha256_json(self.to_dict())


@dataclass(frozen=True, slots=True)
class P0TorsionRotor:
    """One independent rotor about the base-frame bond ``axis_atom_a -> axis_atom_b``.

    The positive angle follows the right-hand rule around
    ``base[axis_atom_b] - base[axis_atom_a]`` with the pivot at
    ``base[axis_atom_b]``.  ``moving_atoms`` must be disjoint for all rotors
    and must not contain any axis atom; this bounded core intentionally does
    not implement nested torques.
    """

    axis_atom_a: int
    axis_atom_b: int
    moving_atoms: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class P0RigidTorsionModel:
    """Base Cartesian coordinates plus optional independent torsions."""

    base_coordinates: torch.Tensor
    rotors: tuple[P0TorsionRotor, ...] = ()
    rotation_pivot: torch.Tensor | None = None
    _axes: torch.Tensor = field(init=False, repr=False, compare=False)
    _origins: torch.Tensor = field(init=False, repr=False, compare=False)
    _groups: tuple[torch.Tensor, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        base = _float_tensor(
            self.base_coordinates, name="base_coordinates"
        )
        if base.ndim != 2 or base.shape[1] != 3:
            raise P0RefinementInputError(
                "invalid_shape",
                f"base_coordinates must have shape (N,3), got {tuple(base.shape)}",
            )
        if base.shape[0] == 0:
            raise P0RefinementInputError(
                "empty_coordinates", "base_coordinates must contain at least one atom"
            )
        if base.shape[0] > MAX_P0_REFINEMENT_ATOMS:
            raise P0RefinementInputError(
                "too_many_atoms",
                f"base_coordinates exceeds the {MAX_P0_REFINEMENT_ATOMS}-atom cap",
            )
        if not isinstance(self.rotors, tuple):
            raise P0RefinementInputError(
                "invalid_rotors", "rotors must be a tuple of P0TorsionRotor"
            )
        if len(self.rotors) > MAX_P0_REFINEMENT_ROTORS:
            raise P0RefinementInputError(
                "too_many_rotors",
                f"rotors exceeds the {MAX_P0_REFINEMENT_ROTORS}-rotor cap",
            )
        normalized_rotors: list[P0TorsionRotor] = []
        moving_union: set[int] = set()
        axis_union: set[int] = set()
        for rotor_index, rotor in enumerate(self.rotors):
            if not isinstance(rotor, P0TorsionRotor):
                raise P0RefinementInputError(
                    "invalid_rotors",
                    f"rotors[{rotor_index}] must be P0TorsionRotor",
                )
            a = _exact_int(
                rotor.axis_atom_a,
                name=f"rotors[{rotor_index}].axis_atom_a",
                minimum=0,
                maximum=int(base.shape[0]) - 1,
                error_type=P0RefinementInputError,
            )
            b = _exact_int(
                rotor.axis_atom_b,
                name=f"rotors[{rotor_index}].axis_atom_b",
                minimum=0,
                maximum=int(base.shape[0]) - 1,
                error_type=P0RefinementInputError,
            )
            if a == b:
                raise P0RefinementInputError(
                    "degenerate_rotor_axis",
                    f"rotors[{rotor_index}] axis atoms must differ",
                )
            if not isinstance(rotor.moving_atoms, tuple):
                raise P0RefinementInputError(
                    "invalid_rotors",
                    f"rotors[{rotor_index}].moving_atoms must be a tuple",
                )
            if not rotor.moving_atoms:
                raise P0RefinementInputError(
                    "empty_rotor_moving_atoms",
                    f"rotors[{rotor_index}].moving_atoms must not be empty",
                )
            moving_list = [
                _exact_int(
                    index,
                    name=f"rotors[{rotor_index}].moving_atoms",
                    minimum=0,
                    maximum=int(base.shape[0]) - 1,
                    error_type=P0RefinementInputError,
                )
                for index in rotor.moving_atoms
            ]
            if len(set(moving_list)) != len(moving_list):
                raise P0RefinementInputError(
                    "duplicate_moving_atom",
                    f"rotors[{rotor_index}].moving_atoms contains duplicates",
                )
            moving_set = set(moving_list)
            if moving_set & moving_union:
                raise P0RefinementInputError(
                    "overlapping_rotors",
                    "independent rotor moving atom sets must be disjoint",
                )
            if a in moving_union or b in moving_union or moving_set & axis_union:
                raise P0RefinementInputError(
                    "nested_rotor_not_supported",
                    "an axis atom cannot be moved by another independent rotor",
                )
            if a in moving_set or b in moving_set:
                raise P0RefinementInputError(
                    "axis_atom_moved",
                    f"rotors[{rotor_index}] axis atoms cannot be in its moving group",
                )
            moving_union.update(moving_set)
            axis_union.update((a, b))
            normalized_rotors.append(
                P0TorsionRotor(a, b, tuple(sorted(moving_set)))
            )
        if self.rotation_pivot is None:
            pivot = base.mean(dim=0)
        else:
            pivot = _float_tensor(
                self.rotation_pivot, name="rotation_pivot", shape=(3,)
            )
        if not bool(torch.isfinite(pivot).all()):
            raise P0RefinementInputError(
                "nonfinite_rotation_pivot",
                "rotation_pivot must remain finite for the supplied base coordinates",
            )
        axes = torch.empty((len(normalized_rotors), 3), dtype=torch.float64)
        origins = torch.empty((len(normalized_rotors), 3), dtype=torch.float64)
        groups: list[torch.Tensor] = []
        for rotor_index, rotor in enumerate(normalized_rotors):
            a, b = rotor.axis_atom_a, rotor.axis_atom_b
            axis = base[b] - base[a]
            if not bool(torch.isfinite(axis).all()):
                raise P0RefinementInputError(
                    "nonfinite_rotor_axis",
                    f"rotors[{rotor_index}] axis is not finite",
                )
            norm = float(torch.linalg.vector_norm(axis).item())
            if not math.isfinite(norm):
                raise P0RefinementInputError(
                    "nonfinite_rotor_axis",
                    f"rotors[{rotor_index}] axis norm is not finite",
                )
            if norm <= 1.0e-15:
                raise P0RefinementInputError(
                    "degenerate_rotor_axis",
                    f"rotors[{rotor_index}] has zero-length bond axis",
                )
            axes[rotor_index] = axis / norm
            origins[rotor_index] = base[b]
            groups.append(torch.tensor(rotor.moving_atoms, dtype=torch.long))
        object.__setattr__(self, "base_coordinates", base)
        object.__setattr__(self, "rotors", tuple(normalized_rotors))
        object.__setattr__(self, "rotation_pivot", pivot)
        object.__setattr__(self, "_axes", axes)
        object.__setattr__(self, "_origins", origins)
        object.__setattr__(self, "_groups", tuple(groups))

    @property
    def atom_count(self) -> int:
        return int(self.base_coordinates.shape[0])

    @property
    def rotor_count(self) -> int:
        return len(self.rotors)

    @property
    def fingerprint_sha256(self) -> str:
        payload = {
            "schema": "betelgeuze.engine_v2_p0_refinement_model/1.0.0",
            "atom_count": self.atom_count,
            "base_coordinates_sha256": _coordinate_sha256(self.base_coordinates),
            "rotation_pivot": [float(value) for value in self.rotation_pivot.tolist()],
            "rotors": [
                {
                    "axis_atom_a": rotor.axis_atom_a,
                    "axis_atom_b": rotor.axis_atom_b,
                    "moving_atoms": list(rotor.moving_atoms),
                }
                for rotor in self.rotors
            ],
        }
        return _sha256_json(payload)


@dataclass(frozen=True, slots=True)
class P0ReducedState:
    """Reduced coordinates: translation, rotation vector, unwrapped torsions."""

    translation: torch.Tensor
    rotation_vector: torch.Tensor
    torsion_angles: torch.Tensor


@dataclass(frozen=True, slots=True)
class P0ObjectiveSample:
    """Injected objective value and its Cartesian gradient."""

    value: float
    gradient: Any


@dataclass(frozen=True, slots=True)
class P0ReducedEvaluation:
    """Objective, reduced gradient, and coordinates at one reduced state."""

    objective: float
    reduced_gradient: torch.Tensor
    coordinates: torch.Tensor
    coordinate_sha256: str

    def to_dict(self) -> dict[str, object]:
        return {
            "objective": self.objective,
            "reduced_gradient": [
                float(value) for value in self.reduced_gradient.tolist()
            ],
            "coordinates": [
                [float(component) for component in row]
                for row in self.coordinates.tolist()
            ],
            "coordinate_sha256": self.coordinate_sha256,
        }


@dataclass(frozen=True, slots=True)
class P0LineSearchTrial:
    """One backtracking trial."""

    trial_index: int
    step_scale: float
    objective: float | None
    gradient_norm: float | None
    translation_step_norm: float
    rotation_vector_step_norm: float
    torsion_step_norm: float
    total_step_norm: float
    maximum_atom_displacement_angstrom: float
    accepted: bool
    coordinate_sha256: str
    termination_reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            "trial_index": self.trial_index,
            "step_scale": self.step_scale,
            "objective": self.objective,
            "gradient_norm": self.gradient_norm,
            "translation_step_norm": self.translation_step_norm,
            "rotation_vector_step_norm": self.rotation_vector_step_norm,
            "torsion_step_norm": self.torsion_step_norm,
            "total_step_norm": self.total_step_norm,
            "maximum_atom_displacement_angstrom": (
                self.maximum_atom_displacement_angstrom
            ),
            "accepted": self.accepted,
            "coordinate_sha256": self.coordinate_sha256,
            "termination_reason": self.termination_reason,
        }


@dataclass(frozen=True, slots=True)
class P0IterationRecord:
    """Stage-level objective, gradient, movement, and termination record."""

    iteration: int
    start_objective: float
    start_gradient_norm: float
    direction_norm: float
    gradient_dot_direction: float
    trust_capped: bool
    start_coordinate_sha256: str
    trials: tuple[P0LineSearchTrial, ...]
    accepted: bool
    end_objective: float
    end_gradient_norm: float
    accepted_step_norm: float | None
    accepted_maximum_atom_displacement_angstrom: float | None
    end_coordinate_sha256: str
    termination_reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            "iteration": self.iteration,
            "start_objective": self.start_objective,
            "start_gradient_norm": self.start_gradient_norm,
            "direction_norm": self.direction_norm,
            "gradient_dot_direction": self.gradient_dot_direction,
            "trust_capped": self.trust_capped,
            "start_coordinate_sha256": self.start_coordinate_sha256,
            "trials": [trial.to_dict() for trial in self.trials],
            "accepted": self.accepted,
            "end_objective": self.end_objective,
            "end_gradient_norm": self.end_gradient_norm,
            "accepted_step_norm": self.accepted_step_norm,
            "accepted_maximum_atom_displacement_angstrom": (
                self.accepted_maximum_atom_displacement_angstrom
            ),
            "end_coordinate_sha256": self.end_coordinate_sha256,
            "termination_reason": self.termination_reason,
        }


@dataclass(frozen=True, slots=True)
class P0RefinementResult:
    """Fail-closed result of one bounded refinement run."""

    status: str
    termination_reason: str
    converged: bool
    coordinates: torch.Tensor
    initial_objective: float | None
    final_objective: float | None
    initial_gradient_norm: float | None
    final_gradient_norm: float | None
    initial_coordinate_sha256: str
    final_coordinate_sha256: str
    accepted_iterations: int
    objective_evaluation_count: int
    iterations: tuple[P0IterationRecord, ...]
    config_fingerprint_sha256: str
    model_fingerprint_sha256: str
    rollback_applied: bool
    scientific_blockers: tuple[str, ...] = P0_REFINEMENT_SCIENTIFIC_BLOCKERS

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_id": P0_REFINEMENT_RESULT_SCHEMA_ID,
            "algorithm_id": P0_REFINEMENT_ALGORITHM_ID,
            "status": self.status,
            "termination_reason": self.termination_reason,
            "converged": self.converged,
            "coordinates": [
                [float(component) for component in row]
                for row in self.coordinates.tolist()
            ],
            "initial_objective": self.initial_objective,
            "final_objective": self.final_objective,
            "initial_gradient_norm": self.initial_gradient_norm,
            "final_gradient_norm": self.final_gradient_norm,
            "initial_coordinate_sha256": self.initial_coordinate_sha256,
            "final_coordinate_sha256": self.final_coordinate_sha256,
            "accepted_iterations": self.accepted_iterations,
            "objective_evaluation_count": self.objective_evaluation_count,
            "iterations": [record.to_dict() for record in self.iterations],
            "config_fingerprint_sha256": self.config_fingerprint_sha256,
            "model_fingerprint_sha256": self.model_fingerprint_sha256,
            "rollback_applied": self.rollback_applied,
            "scientific_blockers": list(self.scientific_blockers),
        }


def _coerce_state(
    model: P0RigidTorsionModel, state: P0ReducedState | None
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    if state is None:
        return (
            torch.zeros(3, dtype=torch.float64),
            torch.zeros(3, dtype=torch.float64),
            torch.zeros(model.rotor_count, dtype=torch.float64),
        )
    if not isinstance(state, P0ReducedState):
        raise P0RefinementInputError(
            "invalid_state", "initial_state must be P0ReducedState or None"
        )
    translation = _float_tensor(
        state.translation, name="initial_state.translation", shape=(3,)
    )
    rotation = _float_tensor(
        state.rotation_vector, name="initial_state.rotation_vector", shape=(3,)
    )
    torsions = _float_tensor(
        state.torsion_angles,
        name="initial_state.torsion_angles",
        shape=(model.rotor_count,),
    )
    return translation, rotation, torsions


def _vector_from_state(
    translation: torch.Tensor,
    rotation: torch.Tensor,
    torsions: torch.Tensor,
) -> torch.Tensor:
    return torch.cat((translation, rotation, torsions), dim=0)


def _state_from_vector(
    model: P0RigidTorsionModel, vector: torch.Tensor
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    return (
        vector[0:3].clone(),
        vector[3:6].clone(),
        vector[6 : 6 + model.rotor_count].clone(),
    )


def _skew(vector: torch.Tensor) -> torch.Tensor:
    x, y, z = vector[0], vector[1], vector[2]
    zero = torch.zeros((), dtype=torch.float64)
    return torch.stack(
        (
            torch.stack((zero, -z, y)),
            torch.stack((z, zero, -x)),
            torch.stack((-y, x, zero)),
        ),
        dim=0,
    )


def _rotation_matrix(rotation_vector: torch.Tensor) -> torch.Tensor:
    theta_squared = torch.dot(rotation_vector, rotation_vector)
    skew = _skew(rotation_vector)
    skew_squared = skew @ skew
    identity = torch.eye(3, dtype=torch.float64)
    if float(theta_squared.item()) < 1.0e-8:
        theta_fourth = theta_squared * theta_squared
        sin_over_theta = 1.0 - theta_squared / 6.0 + theta_fourth / 120.0
        one_minus_cos_over_theta2 = (
            0.5 - theta_squared / 24.0 + theta_fourth / 720.0
        )
    else:
        theta = torch.sqrt(theta_squared)
        sin_over_theta = torch.sin(theta) / theta
        one_minus_cos_over_theta2 = (1.0 - torch.cos(theta)) / theta_squared
    return identity + sin_over_theta * skew + one_minus_cos_over_theta2 * skew_squared


def _left_jacobian_transpose(
    rotation_vector: torch.Tensor, vector: torch.Tensor
) -> torch.Tensor:
    theta_squared = torch.dot(rotation_vector, rotation_vector)
    if float(theta_squared.item()) < 1.0e-8:
        theta_fourth = theta_squared * theta_squared
        coefficient_one = 0.5 - theta_squared / 24.0 + theta_fourth / 720.0
        coefficient_two = 1.0 / 6.0 - theta_squared / 120.0 + theta_fourth / 5040.0
    else:
        theta = torch.sqrt(theta_squared)
        coefficient_one = (1.0 - torch.cos(theta)) / theta_squared
        coefficient_two = (theta - torch.sin(theta)) / (
            theta_squared * theta
        )
    cross_once = torch.cross(rotation_vector, vector, dim=-1)
    cross_twice = torch.cross(rotation_vector, cross_once, dim=-1)
    return vector - coefficient_one * cross_once + coefficient_two * cross_twice


def _is_near_singular_rotation_chart(rotation_vector: torch.Tensor) -> bool:
    """Detect the non-invertible 2*pi*k chart points of the left Jacobian.

    The rotation vector chart has a rank-deficient left Jacobian at
    ``theta = 2*pi*k`` for ``k >= 1``.  At those points a reduced gradient can
    be zero for a state that is not an optimum of the injected objective.
    The tolerance is a conditioning guard for the solver, not a coordinate
    conversion or wrapping rule; callers should still provide a principal
    rotation chart.
    """

    theta_squared = float(
        torch.dot(rotation_vector, rotation_vector).item()
    )
    if not math.isfinite(theta_squared) or theta_squared <= math.pi * math.pi:
        return False
    theta = math.sqrt(theta_squared)
    return abs(math.sin(0.5 * theta)) <= ROTATION_CHART_SINGULARITY_SINE_TOLERANCE


def _rotate_vectors(
    vectors: torch.Tensor, axis: torch.Tensor, angle: torch.Tensor
) -> torch.Tensor:
    cosine = torch.cos(angle)
    sine = torch.sin(angle)
    one_minus_cosine = 1.0 - cosine
    axis_expanded = axis.unsqueeze(0).expand_as(vectors)
    cross = torch.cross(axis_expanded, vectors, dim=-1)
    projection = (vectors * axis_expanded).sum(dim=-1, keepdim=True) * axis_expanded
    return cosine * vectors + sine * cross + one_minus_cosine * projection


def _local_coordinates(
    model: P0RigidTorsionModel, torsion_angles: torch.Tensor
) -> torch.Tensor:
    local = model.base_coordinates.clone()
    for rotor_index, group in enumerate(model._groups):
        if float(torsion_angles[rotor_index].item()) == 0.0:
            continue
        origin = model._origins[rotor_index]
        relative = local[group] - origin
        rotated = _rotate_vectors(
            relative,
            model._axes[rotor_index],
            torsion_angles[rotor_index],
        )
        local[group] = origin + rotated
    return local


def _coordinates_from_state(
    model: P0RigidTorsionModel,
    translation: torch.Tensor,
    rotation_vector: torch.Tensor,
    torsion_angles: torch.Tensor,
) -> torch.Tensor:
    local = _local_coordinates(model, torsion_angles)
    if bool((rotation_vector == 0.0).all()):
        if bool((translation == 0.0).all()):
            return local
        return local + translation.unsqueeze(0)
    rotation = _rotation_matrix(rotation_vector)
    pivot = model.rotation_pivot
    rotated = (local - pivot) @ rotation.T + pivot
    return rotated + translation.unsqueeze(0)


def _reduced_gradient(
    model: P0RigidTorsionModel,
    rotation_vector: torch.Tensor,
    local_coordinates: torch.Tensor,
    cartesian_gradient: torch.Tensor,
) -> torch.Tensor:
    rotation = _rotation_matrix(rotation_vector)
    translation_gradient = cartesian_gradient.sum(dim=0)
    rotated_relative = (local_coordinates - model.rotation_pivot) @ rotation.T
    torque = torch.cross(rotated_relative, cartesian_gradient, dim=-1).sum(dim=0)
    rotation_gradient = _left_jacobian_transpose(rotation_vector, torque)
    local_gradient = cartesian_gradient @ rotation
    torsion_gradients: list[torch.Tensor] = []
    for rotor_index, group in enumerate(model._groups):
        relative = local_coordinates[group] - model._origins[rotor_index]
        derivative = torch.cross(
            model._axes[rotor_index].unsqueeze(0).expand_as(relative),
            relative,
            dim=-1,
        )
        torsion_gradients.append(
            (local_gradient[group] * derivative).sum()
        )
    if torsion_gradients:
        torsion_gradient = torch.stack(torsion_gradients)
    else:
        torsion_gradient = torch.zeros(0, dtype=torch.float64)
    return torch.cat(
        (translation_gradient, rotation_gradient, torsion_gradient), dim=0
    )


@dataclass(frozen=True, slots=True)
class _EvaluatedState:
    status: str
    objective: float | None
    reduced_gradient: torch.Tensor | None
    gradient_norm: float | None
    coordinates: torch.Tensor
    coordinate_sha256: str


def _coerce_objective_result(
    value: object, *, atom_count: int
) -> tuple[float, torch.Tensor] | str:
    if isinstance(value, P0ObjectiveSample):
        raw_value = value.value
        raw_gradient = value.gradient
    elif isinstance(value, tuple) and len(value) == 2:
        raw_value, raw_gradient = value
    else:
        return "objective_contract_error"
    if isinstance(raw_value, bool):
        return "objective_contract_error"
    if not isinstance(raw_value, Real):
        try:
            raw_value = float(raw_value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return "objective_contract_error"
    try:
        objective = float(raw_value)
    except (TypeError, ValueError):
        return "objective_contract_error"
    if not math.isfinite(objective):
        return "nonfinite_objective"
    try:
        gradient = torch.as_tensor(
            raw_gradient, dtype=torch.float64, device="cpu"
        ).detach()
    except (TypeError, ValueError, RuntimeError):
        return "objective_contract_error"
    if gradient.is_complex() or tuple(gradient.shape) != (atom_count, 3):
        return "objective_contract_error"
    if not bool(torch.isfinite(gradient).all()):
        return "nonfinite_gradient"
    return objective, gradient.reshape(atom_count, 3).clone()


def _evaluate_state(
    model: P0RigidTorsionModel,
    state: tuple[torch.Tensor, torch.Tensor, torch.Tensor],
    objective: Callable[[torch.Tensor], Any],
    *,
    reject_singular_rotation_chart: bool = False,
) -> _EvaluatedState:
    translation, rotation_vector, torsion_angles = state
    local = _local_coordinates(model, torsion_angles)
    coordinates = _coordinates_from_state(
        model, translation, rotation_vector, torsion_angles
    )
    digest = _coordinate_sha256(coordinates)
    if not bool(torch.isfinite(coordinates).all()):
        return _EvaluatedState(
            status="nonfinite_coordinates",
            objective=None,
            reduced_gradient=None,
            gradient_norm=None,
            coordinates=coordinates,
            coordinate_sha256=digest,
        )
    if (
        reject_singular_rotation_chart
        and _is_near_singular_rotation_chart(rotation_vector)
    ):
        return _EvaluatedState(
            status="singular_rotation_chart",
            objective=None,
            reduced_gradient=None,
            gradient_norm=None,
            coordinates=coordinates,
            coordinate_sha256=digest,
        )
    raw = objective(coordinates.detach().clone())
    coerced = _coerce_objective_result(raw, atom_count=model.atom_count)
    if isinstance(coerced, str):
        return _EvaluatedState(
            status=coerced,
            objective=None,
            reduced_gradient=None,
            gradient_norm=None,
            coordinates=coordinates,
            coordinate_sha256=digest,
        )
    objective_value, cartesian_gradient = coerced
    reduced_gradient = _reduced_gradient(
        model, rotation_vector, local, cartesian_gradient
    )
    if not bool(torch.isfinite(reduced_gradient).all()):
        return _EvaluatedState(
            status="nonfinite_gradient",
            objective=objective_value,
            reduced_gradient=None,
            gradient_norm=None,
            coordinates=coordinates,
            coordinate_sha256=digest,
        )
    gradient_norm = float(torch.linalg.vector_norm(reduced_gradient).item())
    if not math.isfinite(gradient_norm):
        return _EvaluatedState(
            status="nonfinite_gradient",
            objective=objective_value,
            reduced_gradient=None,
            gradient_norm=None,
            coordinates=coordinates,
            coordinate_sha256=digest,
        )
    return _EvaluatedState(
        status="ok",
        objective=objective_value,
        reduced_gradient=reduced_gradient,
        gradient_norm=gradient_norm,
        coordinates=coordinates,
        coordinate_sha256=digest,
    )


def evaluate_reduced_state(
    model: P0RigidTorsionModel,
    state: P0ReducedState | None,
    objective: Callable[[torch.Tensor], Any],
) -> P0ReducedEvaluation:
    """Evaluate an injected objective and its reduced gradient at one state."""

    if not isinstance(model, P0RigidTorsionModel):
        raise P0RefinementInputError(
            "invalid_model", "model must be P0RigidTorsionModel"
        )
    if not callable(objective):
        raise P0RefinementInputError("invalid_objective", "objective must be callable")
    coerced_state = _coerce_state(model, state)
    evaluated = _evaluate_state(model, coerced_state, objective)
    if evaluated.status != "ok":
        if evaluated.status == "nonfinite_coordinates":
            raise P0RefinementInputError(
                "nonfinite_coordinates",
                "reduced state produces nonfinite Cartesian coordinates",
            )
        raise P0RefinementError(
            evaluated.status,
            f"objective evaluation failed at the requested state ({evaluated.status})",
        )
    assert evaluated.objective is not None
    assert evaluated.reduced_gradient is not None
    return P0ReducedEvaluation(
        objective=evaluated.objective,
        reduced_gradient=evaluated.reduced_gradient,
        coordinates=evaluated.coordinates,
        coordinate_sha256=evaluated.coordinate_sha256,
    )


def _lbfgs_direction(
    gradient: torch.Tensor,
    history: list[tuple[torch.Tensor, torch.Tensor, float]],
) -> torch.Tensor:
    if not history:
        return -gradient
    q = gradient.clone()
    alphas: list[float] = []
    for s, y, rho in reversed(history):
        alpha = rho * float(torch.dot(s, q).item())
        q = q - alpha * y
        alphas.append(alpha)
    last_s, last_y, _ = history[-1]
    yy = float(torch.dot(last_y, last_y).item())
    if yy <= 0.0:
        return -gradient
    gamma = float(torch.dot(last_s, last_y).item()) / yy
    if not math.isfinite(gamma) or gamma <= 0.0:
        return -gradient
    result = gamma * q
    for (s, y, rho), alpha in zip(history, reversed(alphas)):
        beta = rho * float(torch.dot(y, result).item())
        result = result + s * (alpha - beta)
    direction = -result
    if not bool(torch.isfinite(direction).all()):
        return -gradient
    if float(torch.dot(direction, gradient).item()) >= 0.0:
        return -gradient
    return direction


def _cap_direction(
    direction: torch.Tensor,
    model: P0RigidTorsionModel,
    config: P0RefinementConfig,
) -> tuple[torch.Tensor, bool]:
    rotor_count = model.rotor_count
    translation = direction[0:3]
    rotation = direction[3:6]
    torsion = direction[6 : 6 + rotor_count]
    factors = [1.0]
    translation_norm = float(torch.linalg.vector_norm(translation).item())
    rotation_norm = float(torch.linalg.vector_norm(rotation).item())
    torsion_norm = float(torch.linalg.vector_norm(torsion).item())
    if translation_norm > 0.0:
        factors.append(config.max_translation_step_angstrom / translation_norm)
    if rotation_norm > 0.0:
        factors.append(config.max_rotation_step_radians / rotation_norm)
    if torsion_norm > 0.0:
        factors.append(config.max_torsion_step_radians / torsion_norm)
    factor = min(factors)
    capped = factor < 1.0
    if capped:
        direction = direction * factor
    return direction, capped


def _make_trial(
    model: P0RigidTorsionModel,
    current_state: tuple[torch.Tensor, torch.Tensor, torch.Tensor],
    current_coordinates: torch.Tensor,
    candidate_state: tuple[torch.Tensor, torch.Tensor, torch.Tensor],
    candidate_evaluation: _EvaluatedState,
    *,
    trial_index: int,
    step_scale: float,
    accepted: bool,
    termination_reason: str,
) -> P0LineSearchTrial:
    translation, rotation, torsion = candidate_state
    current_translation, current_rotation, current_torsion = current_state
    translation_step_norm = float(
        torch.linalg.vector_norm(translation - current_translation).item()
    )
    rotation_step_norm = float(
        torch.linalg.vector_norm(rotation - current_rotation).item()
    )
    torsion_step_norm = float(
        torch.linalg.vector_norm(torsion - current_torsion).item()
    )
    total_step_norm = math.sqrt(
        translation_step_norm**2 + rotation_step_norm**2 + torsion_step_norm**2
    )
    displacement = torch.linalg.vector_norm(
        candidate_evaluation.coordinates - current_coordinates, dim=-1
    )
    maximum_displacement = float(displacement.max().item())
    return P0LineSearchTrial(
        trial_index=trial_index,
        step_scale=step_scale,
        objective=candidate_evaluation.objective,
        gradient_norm=candidate_evaluation.gradient_norm,
        translation_step_norm=translation_step_norm,
        rotation_vector_step_norm=rotation_step_norm,
        torsion_step_norm=torsion_step_norm,
        total_step_norm=total_step_norm,
        maximum_atom_displacement_angstrom=maximum_displacement,
        accepted=accepted,
        coordinate_sha256=candidate_evaluation.coordinate_sha256,
        termination_reason=termination_reason,
    )


def _result(
    *,
    status: str,
    termination_reason: str,
    coordinates: torch.Tensor,
    initial_objective: float | None,
    final_objective: float | None,
    initial_gradient_norm: float | None,
    final_gradient_norm: float | None,
    initial_coordinate_sha256: str,
    final_coordinate_sha256: str,
    accepted_iterations: int,
    objective_evaluation_count: int,
    iterations: list[P0IterationRecord],
    config: P0RefinementConfig,
    model: P0RigidTorsionModel,
    rollback_applied: bool,
) -> P0RefinementResult:
    return P0RefinementResult(
        status=status,
        termination_reason=termination_reason,
        converged=status == "converged",
        coordinates=coordinates.detach().clone(),
        initial_objective=initial_objective,
        final_objective=final_objective,
        initial_gradient_norm=initial_gradient_norm,
        final_gradient_norm=final_gradient_norm,
        initial_coordinate_sha256=initial_coordinate_sha256,
        final_coordinate_sha256=final_coordinate_sha256,
        accepted_iterations=accepted_iterations,
        objective_evaluation_count=objective_evaluation_count,
        iterations=tuple(iterations),
        config_fingerprint_sha256=config.fingerprint_sha256,
        model_fingerprint_sha256=model.fingerprint_sha256,
        rollback_applied=rollback_applied,
    )


def minimize_rigid_torsion(
    model: P0RigidTorsionModel,
    objective: Callable[[torch.Tensor], Any],
    config: P0RefinementConfig | None = None,
    initial_state: P0ReducedState | None = None,
) -> P0RefinementResult:
    """Run bounded deterministic L-BFGS with monotone Armijo backtracking.

    The objective is injected and must return either ``(value, gradient)`` or
    ``P0ObjectiveSample`` where ``gradient`` has shape ``(N, 3)``.  The input
    coordinates are never mutated.  A run that ends without convergence
    returns the exact starting coordinates and marks ``rollback_applied`` if
    any trial steps had been accepted before the failure.
    """

    if not isinstance(model, P0RigidTorsionModel):
        raise P0RefinementInputError(
            "invalid_model", "model must be P0RigidTorsionModel"
        )
    if not callable(objective):
        raise P0RefinementInputError("invalid_objective", "objective must be callable")
    if config is None:
        config = P0RefinementConfig()
    if not isinstance(config, P0RefinementConfig):
        raise P0RefinementConfigError(
            "invalid_config", "config must be P0RefinementConfig or None"
        )
    initial_state_vectors = _coerce_state(model, initial_state)
    initial_coordinates = _coordinates_from_state(model, *initial_state_vectors)
    if not bool(torch.isfinite(initial_coordinates).all()):
        raise P0RefinementInputError(
            "nonfinite_coordinates",
            "initial_state produces nonfinite Cartesian coordinates",
        )
    if _is_near_singular_rotation_chart(initial_state_vectors[1]):
        raise P0RefinementInputError(
            "singular_rotation_chart",
            "initial rotation_vector is at or too close to a 2*pi chart singularity",
        )
    initial_sha = _coordinate_sha256(initial_coordinates)
    evaluation_count = 0

    def evaluate(
        state_vectors: tuple[torch.Tensor, torch.Tensor, torch.Tensor]
    ) -> _EvaluatedState:
        nonlocal evaluation_count
        evaluation_count += 1
        return _evaluate_state(
            model,
            state_vectors,
            objective,
            reject_singular_rotation_chart=True,
        )

    initial_evaluation = evaluate(initial_state_vectors)
    if initial_evaluation.status != "ok":
        return _result(
            status=initial_evaluation.status,
            termination_reason=initial_evaluation.status,
            coordinates=initial_coordinates,
            initial_objective=initial_evaluation.objective,
            final_objective=initial_evaluation.objective,
            initial_gradient_norm=initial_evaluation.gradient_norm,
            final_gradient_norm=initial_evaluation.gradient_norm,
            initial_coordinate_sha256=initial_sha,
            final_coordinate_sha256=initial_sha,
            accepted_iterations=0,
            objective_evaluation_count=evaluation_count,
            iterations=[],
            config=config,
            model=model,
            rollback_applied=False,
        )
    assert initial_evaluation.objective is not None
    assert initial_evaluation.reduced_gradient is not None
    assert initial_evaluation.gradient_norm is not None

    current_state = initial_state_vectors
    current_evaluation = initial_evaluation
    iterations: list[P0IterationRecord] = []
    accepted_iterations = 0
    history: list[tuple[torch.Tensor, torch.Tensor, float]] = []
    status = "converged"
    termination_reason = "gradient_converged"
    if current_evaluation.gradient_norm <= config.gradient_tolerance:
        return _result(
            status=status,
            termination_reason=termination_reason,
            coordinates=initial_coordinates,
            initial_objective=initial_evaluation.objective,
            final_objective=initial_evaluation.objective,
            initial_gradient_norm=initial_evaluation.gradient_norm,
            final_gradient_norm=initial_evaluation.gradient_norm,
            initial_coordinate_sha256=initial_sha,
            final_coordinate_sha256=initial_sha,
            accepted_iterations=0,
            objective_evaluation_count=evaluation_count,
            iterations=iterations,
            config=config,
            model=model,
            rollback_applied=False,
        )

    failed = False
    for iteration_index in range(config.max_iterations):
        if not bool(torch.isfinite(current_evaluation.reduced_gradient).all()):
            status = "nonfinite_gradient"
            termination_reason = status
            failed = True
            break
        direction = _lbfgs_direction(
            current_evaluation.reduced_gradient, history
        )
        direction, trust_capped = _cap_direction(direction, model, config)
        direction_norm = float(torch.linalg.vector_norm(direction).item())
        if not math.isfinite(direction_norm) or direction_norm <= 0.0:
            status = "nonfinite_gradient"
            termination_reason = status
            failed = True
            break
        slope = float(
            torch.dot(current_evaluation.reduced_gradient, direction).item()
        )
        if not math.isfinite(slope) or slope >= 0.0:
            status = "line_search_failed"
            termination_reason = "non_descent_direction"
            failed = True
            break
        trials: list[P0LineSearchTrial] = []
        accepted_state: tuple[torch.Tensor, torch.Tensor, torch.Tensor] | None = None
        accepted_evaluation: _EvaluatedState | None = None
        accepted_step_norm: float | None = None
        accepted_max_displacement: float | None = None
        step_scale = 1.0
        last_line_search_status = "line_search_failed"
        trial_index = 0
        while trial_index < config.max_backtracks:
            if evaluation_count >= config.max_evaluations:
                last_line_search_status = "evaluation_budget_exhausted"
                break
            candidate_vector = (
                _vector_from_state(*current_state)
                + step_scale * direction
            )
            candidate_state = _state_from_vector(model, candidate_vector)
            candidate_evaluation = evaluate(candidate_state)
            if candidate_evaluation.status == "objective_contract_error":
                trials.append(
                    _make_trial(
                        model,
                        current_state,
                        current_evaluation.coordinates,
                        candidate_state,
                        candidate_evaluation,
                        trial_index=trial_index,
                        step_scale=step_scale,
                        accepted=False,
                        termination_reason=candidate_evaluation.status,
                    )
                )
                last_line_search_status = candidate_evaluation.status
                break
            if candidate_evaluation.status == "nonfinite_coordinates":
                last_line_search_status = candidate_evaluation.status
                break
            if candidate_evaluation.status != "ok":
                trials.append(
                    _make_trial(
                        model,
                        current_state,
                        current_evaluation.coordinates,
                        candidate_state,
                        candidate_evaluation,
                        trial_index=trial_index,
                        step_scale=step_scale,
                        accepted=False,
                        termination_reason=candidate_evaluation.status,
                    )
                )
                last_line_search_status = candidate_evaluation.status
                trial_index += 1
                step_scale *= config.backtrack_factor
                continue
            assert candidate_evaluation.objective is not None
            assert candidate_evaluation.reduced_gradient is not None
            assert candidate_evaluation.gradient_norm is not None
            armijo_right = (
                current_evaluation.objective
                + config.armijo_constant * step_scale * slope
            )
            accepted = candidate_evaluation.objective <= armijo_right
            trials.append(
                _make_trial(
                    model,
                    current_state,
                    current_evaluation.coordinates,
                    candidate_state,
                    candidate_evaluation,
                    trial_index=trial_index,
                    step_scale=step_scale,
                    accepted=accepted,
                    termination_reason=(
                        "armijo_accepted" if accepted else "armijo_rejected"
                    ),
                )
            )
            if accepted:
                accepted_state = candidate_state
                accepted_evaluation = candidate_evaluation
                assert candidate_evaluation.objective is not None
                accepted_step_norm = trials[-1].total_step_norm
                accepted_max_displacement = (
                    trials[-1].maximum_atom_displacement_angstrom
                )
                last_line_search_status = "accepted"
                break
            last_line_search_status = "line_search_failed"
            trial_index += 1
            step_scale *= config.backtrack_factor

        if accepted_state is None or accepted_evaluation is None:
            iteration_reason = last_line_search_status
            iterations.append(
                P0IterationRecord(
                    iteration=iteration_index,
                    start_objective=current_evaluation.objective,
                    start_gradient_norm=current_evaluation.gradient_norm,
                    direction_norm=direction_norm,
                    gradient_dot_direction=slope,
                    trust_capped=trust_capped,
                    start_coordinate_sha256=current_evaluation.coordinate_sha256,
                    trials=tuple(trials),
                    accepted=False,
                    end_objective=current_evaluation.objective,
                    end_gradient_norm=current_evaluation.gradient_norm,
                    accepted_step_norm=None,
                    accepted_maximum_atom_displacement_angstrom=None,
                    end_coordinate_sha256=current_evaluation.coordinate_sha256,
                    termination_reason=iteration_reason,
                )
            )
            status = iteration_reason
            termination_reason = iteration_reason
            failed = True
            break

        previous_state = current_state
        previous_evaluation = current_evaluation
        previous_gradient = current_evaluation.reduced_gradient
        accepted_iterations += 1
        current_state = accepted_state
        current_evaluation = accepted_evaluation
        assert current_evaluation.objective is not None
        assert current_evaluation.reduced_gradient is not None
        assert current_evaluation.gradient_norm is not None

        if config.lbfgs_memory_size > 0:
            step_vector = (
                _vector_from_state(*current_state)
                - _vector_from_state(*previous_state)
            )
            gradient_delta = (
                current_evaluation.reduced_gradient - previous_gradient
            )
            curvature = float(torch.dot(step_vector, gradient_delta).item())
            scale = float(
                torch.linalg.vector_norm(step_vector).item()
                * torch.linalg.vector_norm(gradient_delta).item()
            )
            if (
                math.isfinite(curvature)
                and curvature > 1.0e-12 * max(scale, 1.0)
            ):
                history.append(
                    (step_vector, gradient_delta, 1.0 / curvature)
                )
                if len(history) > config.lbfgs_memory_size:
                    del history[0]

        converged_now = (
            current_evaluation.gradient_norm <= config.gradient_tolerance
        )
        if converged_now:
            iteration_termination = "gradient_converged"
            status = "converged"
            termination_reason = "gradient_converged"
        elif iteration_index + 1 >= config.max_iterations:
            iteration_termination = "max_iterations"
            status = "max_iterations"
            termination_reason = "max_iterations"
            failed = True
        else:
            iteration_termination = "continue"
            status = "running"
            termination_reason = "continue"
        iterations.append(
            P0IterationRecord(
                iteration=iteration_index,
                start_objective=previous_evaluation.objective,
                start_gradient_norm=previous_evaluation.gradient_norm,
                direction_norm=direction_norm,
                gradient_dot_direction=slope,
                trust_capped=trust_capped,
                start_coordinate_sha256=previous_evaluation.coordinate_sha256,
                trials=tuple(trials),
                accepted=True,
                end_objective=current_evaluation.objective,
                end_gradient_norm=current_evaluation.gradient_norm,
                accepted_step_norm=accepted_step_norm,
                accepted_maximum_atom_displacement_angstrom=accepted_max_displacement,
                end_coordinate_sha256=current_evaluation.coordinate_sha256,
                termination_reason=iteration_termination,
            )
        )
        if converged_now:
            break
        if failed:
            break

    if not failed and status == "running":
        status = "max_iterations"
        termination_reason = "max_iterations"
        failed = True

    if failed:
        return _result(
            status=status,
            termination_reason=termination_reason,
            coordinates=initial_coordinates,
            initial_objective=initial_evaluation.objective,
            final_objective=initial_evaluation.objective,
            initial_gradient_norm=initial_evaluation.gradient_norm,
            final_gradient_norm=initial_evaluation.gradient_norm,
            initial_coordinate_sha256=initial_sha,
            final_coordinate_sha256=initial_sha,
            accepted_iterations=accepted_iterations,
            objective_evaluation_count=evaluation_count,
            iterations=iterations,
            config=config,
            model=model,
            rollback_applied=accepted_iterations > 0,
        )
    return _result(
        status="converged",
        termination_reason="gradient_converged",
        coordinates=current_evaluation.coordinates,
        initial_objective=initial_evaluation.objective,
        final_objective=current_evaluation.objective,
        initial_gradient_norm=initial_evaluation.gradient_norm,
        final_gradient_norm=current_evaluation.gradient_norm,
        initial_coordinate_sha256=initial_sha,
        final_coordinate_sha256=current_evaluation.coordinate_sha256,
        accepted_iterations=accepted_iterations,
        objective_evaluation_count=evaluation_count,
        iterations=iterations,
        config=config,
        model=model,
        rollback_applied=False,
    )


# Keep legacy callers that import P0RigidTorsionModel/P0RefinementConfig through
# this module compatible with the torch-free shared types in ``types.py``.
from .types import (  # noqa: E402
    MAX_P0_REFINEMENT_ATOMS as MAX_P0_REFINEMENT_ATOMS,
    MAX_P0_REFINEMENT_BACKTRACKS as MAX_P0_REFINEMENT_BACKTRACKS,
    MAX_P0_REFINEMENT_EVALUATIONS as MAX_P0_REFINEMENT_EVALUATIONS,
    MAX_P0_REFINEMENT_ITERATIONS as MAX_P0_REFINEMENT_ITERATIONS,
    MAX_P0_REFINEMENT_LBFGS_MEMORY as MAX_P0_REFINEMENT_LBFGS_MEMORY,
    MAX_P0_REFINEMENT_ROTORS as MAX_P0_REFINEMENT_ROTORS,
    P0_REFINEMENT_ALGORITHM_ID as P0_REFINEMENT_ALGORITHM_ID,
    P0_REFINEMENT_CONFIG_SCHEMA_ID as P0_REFINEMENT_CONFIG_SCHEMA_ID,
    P0_REFINEMENT_RESULT_SCHEMA_ID as P0_REFINEMENT_RESULT_SCHEMA_ID,
    P0_REFINEMENT_SCIENTIFIC_BLOCKERS as P0_REFINEMENT_SCIENTIFIC_BLOCKERS,
    P0ObjectiveSample as P0ObjectiveSample,
    P0RefinementConfig as P0RefinementConfig,
    P0RefinementConfigError as P0RefinementConfigError,
    P0RefinementError as P0RefinementError,
    P0RefinementInputError as P0RefinementInputError,
    P0TorsionRotor as P0TorsionRotor,
)
