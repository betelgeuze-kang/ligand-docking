"""Zero-Torch NumPy fixed-effective-radius polar Generalized Born term.

This module is the float64 NumPy counterpart of the bounded nonperiodic
fixed-effective-radius polar GB term in ``reference_solvation.py`` without
importing that torch-dependent module.  It evaluates:

    coefficient = -0.5 * k_coulomb * (1/eps_solute - 1/eps_solvent)
    E_self = coefficient * sum_i q_i^2 / R_i
    E_pair = coefficient * sum_{i<j} 2 q_i q_j / sqrt(
        r_ij^2 + R_i R_j exp(-r_ij^2 / (4 R_i R_j))
    )

and returns analytic forces ``-dE/dx``.  The calculation is uncalibrated and
claim-blocked: ``claim_safe=False``, ``calibrated=False`` and
``scientifically_validated=False``.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

import numpy as np

from betelgeuze_engine_v2._array_backend import to_numpy


GB_NUMPY_SCHEMA_ID = "betelgeuze.engine_v2_fixed_born_polar_solvation_numpy/1.0.0"
GB_NUMPY_ALGORITHM_ID = "still_fixed_effective_born_radius_polar_transfer_numpy/1.0.0"
COULOMB_KCAL_ANGSTROM_PER_MOL_E2 = 332.063713299
MAX_GB_NUMPY_ATOMS = 512
MAX_GB_NUMPY_PAIRS = MAX_GB_NUMPY_ATOMS * (MAX_GB_NUMPY_ATOMS - 1) // 2


class GBNumpyError(ValueError):
    """Invalid coordinates, charges, radii, dielectric or bounds input."""


# Intuitive compatibility alias used by callers/tests.
FixedBornPolarSolvationNumpyError = GBNumpyError


def _array_sha256(values: Any) -> str:
    array = np.ascontiguousarray(np.asarray(values, dtype="<f8"))
    return hashlib.sha256(array.tobytes()).hexdigest()


def _canonical_sha256(value: Any) -> str:
    payload = json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def _validate_dielectric(value: Any, *, name: str) -> float:
    if isinstance(value, bool):
        raise GBNumpyError(f"{name} must be a finite positive real number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise GBNumpyError(f"{name} must be a finite positive real number") from exc
    if not math.isfinite(number) or number <= 0.0:
        raise GBNumpyError(f"{name} must be a finite positive real number")
    return number


def _normalize_coordinates(coordinates: Any) -> np.ndarray:
    try:
        array = to_numpy(coordinates, dtype=np.float64)
    except Exception as exc:
        raise GBNumpyError("coordinates must be a numeric array of shape [N,3]") from exc
    if array.ndim == 3:
        if array.shape[0] != 1:
            raise GBNumpyError("coordinates must contain exactly one model")
        array = array[0]
    if array.ndim != 2 or array.shape[1] != 3:
        raise GBNumpyError("coordinates must have shape [N, 3] or [1, N, 3]")
    if not bool(np.isfinite(array).all()):
        raise GBNumpyError("coordinates must be finite")
    return np.ascontiguousarray(array, dtype=np.float64)


def _normalize_vector(values: Any, *, name: str, atom_count: int) -> np.ndarray:
    try:
        array = to_numpy(values, dtype=np.float64)
    except Exception as exc:
        raise GBNumpyError(f"{name} must be a numeric vector of length {atom_count}") from exc
    if array.ndim == 2 and array.shape == (1, atom_count):
        array = array[0]
    if array.ndim != 1 or int(array.shape[0]) != int(atom_count):
        raise GBNumpyError(f"{name} must have shape [{atom_count}]")
    if not bool(np.isfinite(array).all()):
        raise GBNumpyError(f"{name} must be finite")
    return np.ascontiguousarray(array, dtype=np.float64)


def evaluate_fixed_born_polar_solvation_numpy(
    coordinates: Any,
    charges: Any,
    radii: Any,
    *,
    solute_dielectric: float = 1.0,
    solvent_dielectric: float = 78.5,
    minimum_pair_distance_angstrom: float = 0.35,
    max_atoms: int = MAX_GB_NUMPY_ATOMS,
) -> dict[str, Any]:
    """Evaluate fixed-radius polar GB energy and exact analytic forces."""

    if (
        not isinstance(max_atoms, int)
        or isinstance(max_atoms, bool)
        or max_atoms < 1
        or max_atoms > MAX_GB_NUMPY_ATOMS
    ):
        raise GBNumpyError(
            f"max_atoms must be an integer in [1,{MAX_GB_NUMPY_ATOMS}]"
        )
    solute_eps = _validate_dielectric(
        solute_dielectric, name="solute_dielectric"
    )
    solvent_eps = _validate_dielectric(
        solvent_dielectric, name="solvent_dielectric"
    )
    if isinstance(minimum_pair_distance_angstrom, bool):
        raise GBNumpyError(
            "minimum_pair_distance_angstrom must be a finite positive number"
        )
    try:
        minimum_distance = float(minimum_pair_distance_angstrom)
    except (TypeError, ValueError) as exc:
        raise GBNumpyError(
            "minimum_pair_distance_angstrom must be a finite positive number"
        ) from exc
    if not math.isfinite(minimum_distance) or minimum_distance <= 0.0:
        raise GBNumpyError(
            "minimum_pair_distance_angstrom must be a finite positive number"
        )

    positions = _normalize_coordinates(coordinates)
    atom_count = int(positions.shape[0])
    if atom_count > max_atoms:
        raise GBNumpyError(
            f"atom count {atom_count} exceeds bounded max_atoms={max_atoms}"
        )
    pair_total = atom_count * (atom_count - 1) // 2
    if pair_total > MAX_GB_NUMPY_PAIRS:
        raise GBNumpyError(
            f"pair count {pair_total} exceeds bounded cap {MAX_GB_NUMPY_PAIRS}"
        )
    charge_array = _normalize_vector(charges, name="charges", atom_count=atom_count)
    radius_array = _normalize_vector(radii, name="radii", atom_count=atom_count)
    if bool((radius_array <= 0.0).any()):
        raise GBNumpyError("radii must be strictly positive")
    if bool((radius_array > 100.0).any()):
        raise GBNumpyError("radii must be <= 100 angstrom")

    dielectric_factor = (1.0 / solute_eps) - (1.0 / solvent_eps)
    coefficient = (
        -0.5 * COULOMB_KCAL_ANGSTROM_PER_MOL_E2 * dielectric_factor
    )
    self_energy = float(
        coefficient * np.sum((charge_array * charge_array) / radius_array)
    )
    pair_energy = 0.0
    forces = np.zeros((atom_count, 3), dtype=np.float64)
    if atom_count >= 2:
        atom_i, atom_j = np.triu_indices(atom_count, k=1)
        delta = positions[atom_i] - positions[atom_j]
        distance_squared = np.einsum("ij,ij->i", delta, delta)
        if bool((distance_squared < minimum_distance * minimum_distance).any()):
            raise GBNumpyError(
                "pair distance is below minimum_pair_distance_angstrom"
            )
        radius_product = radius_array[atom_i] * radius_array[atom_j]
        exp_term = np.exp(-distance_squared / (4.0 * radius_product))
        pair_function_squared = distance_squared + radius_product * exp_term
        if bool((pair_function_squared <= 0.0).any()):
            raise GBNumpyError("degenerate GB pair function")
        pair_function = np.sqrt(pair_function_squared)
        charge_product = charge_array[atom_i] * charge_array[atom_j]
        pair_values = 2.0 * charge_product / pair_function
        pair_energy = float(coefficient * np.sum(pair_values))
        pair_force_factor = (
            coefficient
            * 2.0
            * charge_product
            * (1.0 - 0.25 * exp_term)
            / (pair_function_squared * pair_function)
        )
        pair_forces = pair_force_factor[:, None] * delta
        np.add.at(forces, atom_i, pair_forces)
        np.add.at(forces, atom_j, -pair_forces)

    energy = float(self_energy + pair_energy)
    if not math.isfinite(energy) or not bool(np.isfinite(forces).all()):
        raise GBNumpyError("non-finite GB energy or forces")
    payload = {
        "schema_id": GB_NUMPY_SCHEMA_ID,
        "algorithm_id": GB_NUMPY_ALGORITHM_ID,
        "atom_count": atom_count,
        "pair_count": int(pair_total),
        "energy": energy,
        "total_energy": energy,
        "self": float(self_energy),
        "pair": float(pair_energy),
        "self_energy": float(self_energy),
        "pair_energy": float(pair_energy),
        "forces": forces,
        "coefficient": float(coefficient),
        "dielectric_factor": float(dielectric_factor),
        "solute_dielectric": float(solute_eps),
        "solvent_dielectric": float(solvent_eps),
        "minimum_pair_distance_angstrom": float(minimum_distance),
        "max_atoms": int(max_atoms),
        "coordinates_sha256": _array_sha256(positions),
        "charges_sha256": _array_sha256(charge_array),
        "radii_sha256": _array_sha256(radius_array),
        "energy_f64_sha256": _array_sha256(np.asarray([energy], dtype=np.float64)),
        "forces_f64_sha256": _array_sha256(forces),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }
    payload["fingerprint_sha256"] = _canonical_sha256(
        {
            "schema_id": payload["schema_id"],
            "algorithm_id": payload["algorithm_id"],
            "atom_count": atom_count,
            "pair_count": int(pair_total),
            "coordinates_sha256": payload["coordinates_sha256"],
            "charges_sha256": payload["charges_sha256"],
            "radii_sha256": payload["radii_sha256"],
            "solute_dielectric": payload["solute_dielectric"],
            "solvent_dielectric": payload["solvent_dielectric"],
            "minimum_pair_distance_angstrom": payload[
                "minimum_pair_distance_angstrom"
            ],
        }
    )
    return payload


# Short convenience alias.
fixed_born_polar_solvation_numpy = evaluate_fixed_born_polar_solvation_numpy


__all__ = [
    "COULOMB_KCAL_ANGSTROM_PER_MOL_E2",
    "FixedBornPolarSolvationNumpyError",
    "GB_NUMPY_ALGORITHM_ID",
    "GB_NUMPY_SCHEMA_ID",
    "GBNumpyError",
    "MAX_GB_NUMPY_ATOMS",
    "MAX_GB_NUMPY_PAIRS",
    "evaluate_fixed_born_polar_solvation_numpy",
    "fixed_born_polar_solvation_numpy",
]
