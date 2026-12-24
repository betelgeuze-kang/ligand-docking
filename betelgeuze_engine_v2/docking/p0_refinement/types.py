"""Torch-free configuration and data types for P0 numeric refinement."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from numbers import Real
import operator
from typing import Any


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
    """One independent rotor about the base-frame bond ``axis_atom_a -> axis_atom_b``."""

    axis_atom_a: int
    axis_atom_b: int
    moving_atoms: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class P0ObjectiveSample:
    """Injected objective value and its Cartesian gradient."""

    value: float
    gradient: Any
