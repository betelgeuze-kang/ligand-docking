"""Independent P0 rigid/torsion numerical refinement core (lazy torch exports)."""

from __future__ import annotations

from .types import (
    MAX_P0_REFINEMENT_ATOMS,
    MAX_P0_REFINEMENT_BACKTRACKS,
    MAX_P0_REFINEMENT_EVALUATIONS,
    MAX_P0_REFINEMENT_ITERATIONS,
    MAX_P0_REFINEMENT_LBFGS_MEMORY,
    MAX_P0_REFINEMENT_ROTORS,
    P0_REFINEMENT_ALGORITHM_ID,
    P0_REFINEMENT_CONFIG_SCHEMA_ID,
    P0_REFINEMENT_RESULT_SCHEMA_ID,
    P0_REFINEMENT_SCIENTIFIC_BLOCKERS,
    P0ObjectiveSample,
    P0RefinementConfig,
    P0RefinementConfigError,
    P0RefinementError,
    P0RefinementInputError,
    P0TorsionRotor,
)

_NUMERICAL_CORE_EXPORTS = {
    "P0RigidTorsionModel",
    "P0ReducedState",
    "P0ReducedEvaluation",
    "P0LineSearchTrial",
    "P0IterationRecord",
    "P0RefinementResult",
    "evaluate_reduced_state",
    "minimize_rigid_torsion",
}

__all__ = [
    "MAX_P0_REFINEMENT_ATOMS",
    "MAX_P0_REFINEMENT_BACKTRACKS",
    "MAX_P0_REFINEMENT_EVALUATIONS",
    "MAX_P0_REFINEMENT_ITERATIONS",
    "MAX_P0_REFINEMENT_LBFGS_MEMORY",
    "MAX_P0_REFINEMENT_ROTORS",
    "P0_REFINEMENT_ALGORITHM_ID",
    "P0_REFINEMENT_CONFIG_SCHEMA_ID",
    "P0_REFINEMENT_RESULT_SCHEMA_ID",
    "P0_REFINEMENT_SCIENTIFIC_BLOCKERS",
    "P0IterationRecord",
    "P0LineSearchTrial",
    "P0ObjectiveSample",
    "P0ReducedEvaluation",
    "P0ReducedState",
    "P0RefinementConfig",
    "P0RefinementConfigError",
    "P0RefinementError",
    "P0RefinementInputError",
    "P0RefinementResult",
    "P0RigidTorsionModel",
    "P0TorsionRotor",
    "evaluate_reduced_state",
    "minimize_rigid_torsion",
]


def __getattr__(name: str):
    if name in _NUMERICAL_CORE_EXPORTS:
        from . import numerical_core
        value = getattr(numerical_core, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
