"""Bounded deterministic zero-torch post-docking relaxation (GBSA proxy).

This optional post-processing pass works on the original ligand coordinates of
ranked poses.  It evaluates an explicitly uncalibrated proxy objective:

    E_proxy = (scorer_v2 or smooth contact/vdW proxy)
              + gb_weight * E_fixed_born_polar_GB

where the fixed-radius polar Generalized Born term is evaluated with the
NumPy implementation in ``betelgeuze_engine_v2/physics/gb_numpy.py`` using
deterministic element-based effective radii and ligand partial/formal charges.
The proxy is a relaxation surrogate only; it is not a calibrated binding free
energy, and all outputs remain claim-blocked: ``claim_safe=False``,
``calibrated=False``, ``scientifically_validated=False``.

The bounded damped step is available through an optional ctypes C ABI loader
for the native ``bg_post_relax_damped_step_v1`` helper when a built shared
library is present, with a mathematically equivalent deterministic NumPy step
fallback otherwise.  A missing library never fails this module.
"""

from __future__ import annotations

from dataclasses import dataclass
import ctypes
import importlib.util
import math
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable, Mapping, Sequence

import numpy as np


POST_RELAX_SCHEMA_ID = "betelgeuze.engine_v2_post_docking_gbsa_proxy_relax/1.0.0"
POST_RELAX_GB_MODEL_ID = (
    "still_fixed_effective_born_radius_polar_transfer_numpy_element_radii_v1"
)
POST_RELAX_PROXY_POLICY_ID = (
    "betelgeuze.engine_v2_uncalibrated_scorer_v2_or_contact_vdw_plus_gb_proxy/1.0.0"
)
DEFAULT_GB_WEIGHT = 0.05
DEFAULT_ITERATIONS_BUDGET = 8
DEFAULT_MAX_DISPLACEMENT_ANGSTROM = 0.5
DEFAULT_INITIAL_STEP_SIZE = 0.05
DEFAULT_MAX_COORDINATE_BOUND_ANGSTROM = 10000.0
MAX_POST_RELAX_LIGAND_ATOMS = 512
MAX_POST_RELAX_RECEPTOR_ATOMS = 512
MAX_POST_RELAX_CONTACT_PAIRS = 200000

# Deterministic element-based effective Born radii (Angstrom).  These are
# simple element-table radii, not an independently reviewed solvation model.
EFFECTIVE_BORN_RADII_ANGSTROM: dict[str, float] = {
    "H": 1.20,
    "D": 1.20,
    "B": 1.92,
    "C": 1.70,
    "N": 1.55,
    "O": 1.50,
    "F": 1.47,
    "SI": 2.10,
    "P": 1.80,
    "S": 1.80,
    "CL": 1.75,
    "SE": 1.90,
    "BR": 1.85,
    "I": 1.98,
    "NA": 1.20,
    "MG": 1.20,
    "K": 1.20,
    "CA": 1.20,
    "FE": 1.20,
    "CO": 1.20,
    "NI": 1.20,
    "CU": 1.20,
    "ZN": 1.20,
    "MN": 1.20,
    "CD": 1.20,
    "HG": 1.20,
}
DEFAULT_EFFECTIVE_BORN_RADIUS_ANGSTROM = 1.70


class PostRelaxError(ValueError):
    """Invalid configuration, coordinates, gradients or proxy inputs."""


_GB_NUMPY_MODULE: Any = None


def _load_gb_numpy_module() -> Any:
    """Load gb_numpy without executing the torch-backed physics package init."""

    global _GB_NUMPY_MODULE
    canonical = "betelgeuze_engine_v2.physics.gb_numpy"
    existing = sys.modules.get(canonical)
    if existing is not None:
        return existing
    if _GB_NUMPY_MODULE is not None:
        return _GB_NUMPY_MODULE
    module_name = "betelgeuze_engine_v2._gb_numpy_zerot"
    gb_path = (
        Path(__file__).resolve().parents[1] / "physics" / "gb_numpy.py"
    )
    spec = importlib.util.spec_from_file_location(module_name, gb_path)
    if spec is None or spec.loader is None:
        raise PostRelaxError("unable to load gb_numpy implementation")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    _GB_NUMPY_MODULE = module
    return module


def effective_born_radii_angstrom(elements: Sequence[str]) -> np.ndarray:
    radii = []
    for element in elements:
        symbol = str(element or "").strip().upper()
        radii.append(
            float(
                EFFECTIVE_BORN_RADII_ANGSTROM.get(
                    symbol, DEFAULT_EFFECTIVE_BORN_RADIUS_ANGSTROM
                )
            )
        )
    return np.asarray(radii, dtype=np.float64)


def _validate_finite_array(
    value: Any,
    *,
    name: str,
    shape: tuple[int, int] | None = None,
) -> np.ndarray:
    try:
        array = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise PostRelaxError(f"{name} must be a finite numeric array") from exc
    if shape is not None and array.shape != shape:
        raise PostRelaxError(f"{name} must have shape {shape}")
    if array.ndim not in (1, 2):
        if shape is None:
            pass
        else:
            raise PostRelaxError(f"{name} must have shape {shape}")
    if not bool(np.isfinite(array).all()):
        raise PostRelaxError(f"{name} must be finite")
    return np.ascontiguousarray(array, dtype=np.float64)


def _validate_step_parameters(
    coordinates: Any,
    gradient: Any,
    *,
    step_size: float,
    max_displacement_angstrom: float,
    max_iterations: int,
    gradient_tolerance: float,
) -> tuple[np.ndarray, np.ndarray, float, float, int, float]:
    coords = _validate_finite_array(coordinates, name="coordinates")
    grad = _validate_finite_array(gradient, name="gradient")
    if coords.ndim == 3 and coords.shape[0] == 1:
        coords = coords[0]
    if grad.ndim == 3 and grad.shape[0] == 1:
        grad = grad[0]
    if coords.ndim != 2 or coords.shape[1] != 3:
        raise PostRelaxError("coordinates must have shape [N,3] or [1,N,3]")
    if grad.shape != coords.shape:
        raise PostRelaxError("gradient must have the same shape as coordinates")
    atom_count = int(coords.shape[0])
    if atom_count > 4096:
        raise PostRelaxError("atom_count exceeds native step capacity 4096")
    if bool((np.abs(coords) > 100000.0).any()):
        raise PostRelaxError("coordinates exceed bounded step range")
    if not isinstance(step_size, (int, float)) or isinstance(step_size, bool):
        raise PostRelaxError("step_size must be a finite positive number")
    step = float(step_size)
    if not math.isfinite(step) or step <= 0.0:
        raise PostRelaxError("step_size must be a finite positive number")
    if not isinstance(max_displacement_angstrom, (int, float)) or isinstance(
        max_displacement_angstrom, bool
    ):
        raise PostRelaxError(
            "max_displacement_angstrom must be a finite non-negative number"
        )
    max_disp = float(max_displacement_angstrom)
    if not math.isfinite(max_disp) or max_disp < 0.0:
        raise PostRelaxError(
            "max_displacement_angstrom must be a finite non-negative number"
        )
    if not isinstance(gradient_tolerance, (int, float)) or isinstance(
        gradient_tolerance, bool
    ):
        raise PostRelaxError(
            "gradient_tolerance must be a finite non-negative number"
        )
    tolerance = float(gradient_tolerance)
    if not math.isfinite(tolerance) or tolerance < 0.0:
        raise PostRelaxError(
            "gradient_tolerance must be a finite non-negative number"
        )
    if (
        not isinstance(max_iterations, int)
        or isinstance(max_iterations, bool)
        or max_iterations < 1
        or max_iterations > 4096
    ):
        raise PostRelaxError("max_iterations must be an integer in [1,4096]")
    return coords, grad, step, max_disp, int(max_iterations), tolerance


def numpy_damped_step(
    coordinates: Any,
    gradient: Any,
    *,
    step_size: float,
    max_displacement_angstrom: float,
    max_iterations: int = 1,
    gradient_tolerance: float = 0.0,
) -> dict[str, Any]:
    """Deterministic NumPy equivalent of ``bg_post_relax_damped_step_v1``."""

    coords, grad, step, max_disp, iterations_limit, tolerance = (
        _validate_step_parameters(
            coordinates,
            gradient,
            step_size=step_size,
            max_displacement_angstrom=max_displacement_angstrom,
            max_iterations=max_iterations,
            gradient_tolerance=gradient_tolerance,
        )
    )
    original = coords.copy()
    current = coords.copy()
    flat_original = original.reshape(-1)
    flat_grad = grad.reshape(-1)
    initial_coord_norm = float(np.sqrt(np.sum(flat_original * flat_original)))
    initial_grad_norm = float(np.sqrt(np.sum(flat_grad * flat_grad)))
    if not math.isfinite(initial_coord_norm) or not math.isfinite(initial_grad_norm):
        raise PostRelaxError("non-finite coordinate or gradient norm")
    iterations = 0
    last_step_size = 0.0
    final_gradient_norm = initial_grad_norm
    converged = False
    atom_count = int(original.shape[0])
    if (
        atom_count == 0
        or initial_grad_norm <= tolerance
        or max_disp <= 0.0
    ):
        converged = True
    else:
        for iteration in range(iterations_limit):
            alpha = step / (1.0 + float(iteration))
            if not math.isfinite(alpha) or alpha <= 0.0:
                raise PostRelaxError("non-finite damped step size")
            proposed = current - alpha * grad
            displacement = proposed - original
            norms = np.sqrt(np.sum(displacement * displacement, axis=1))
            if not bool(np.isfinite(norms).all()):
                raise PostRelaxError("non-finite step displacement")
            over = norms > max_disp
            if bool(over.any()):
                scales = max_disp / norms[over]
                proposed[over] = (
                    original[over] + displacement[over] * scales[:, None]
                )
            if not bool(np.isfinite(proposed).all()):
                raise PostRelaxError("non-finite projected coordinates")
            if bool((np.abs(proposed) > 100000.0).any()):
                raise PostRelaxError("projected coordinates exceed bounded range")
            changed = bool(
                (np.abs(proposed - current) > 1.0e-15).any()
            )
            current = proposed
            last_step_size = alpha
            final_gradient_norm = alpha * initial_grad_norm
            iterations = iteration + 1
            if not changed:
                converged = True
                break
        if not converged and atom_count > 0:
            final_displacements = current - original
            final_norms = np.sqrt(
                np.sum(final_displacements * final_displacements, axis=1)
            )
            if bool((final_norms + 1.0e-12 >= max_disp).all()):
                converged = True
    final_coord_norm = float(
        np.sqrt(np.sum(current.reshape(-1) * current.reshape(-1)))
    )
    if not math.isfinite(final_coord_norm):
        raise PostRelaxError("non-finite final coordinate norm")
    displacements = current - original
    atom_displacements = np.sqrt(np.sum(displacements * displacements, axis=1))
    max_atom_displacement = (
        float(atom_displacements.max()) if atom_count > 0 else 0.0
    )
    if not math.isfinite(max_atom_displacement):
        raise PostRelaxError("non-finite max displacement")
    return {
        "coordinates": current,
        "initial_coordinate_norm": float(initial_coord_norm),
        "final_coordinate_norm": float(final_coord_norm),
        "initial_gradient_norm": float(initial_grad_norm),
        "final_gradient_norm": float(final_gradient_norm),
        "max_atom_displacement_angstrom": float(max_atom_displacement),
        "last_step_size": float(last_step_size),
        "iterations": int(iterations),
        "converged": bool(converged),
        "status": 0,
        "backend_used": "numpy_fallback",
    }


# Compatibility aliases used by callers/tests.
damped_step_numpy = numpy_damped_step


class _CStepRequest(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("coordinates", ctypes.POINTER(ctypes.c_double)),
        ("gradient", ctypes.POINTER(ctypes.c_double)),
        ("out_coordinates", ctypes.POINTER(ctypes.c_double)),
        ("atom_count", ctypes.c_uint64),
        ("step_size", ctypes.c_double),
        ("max_displacement_angstrom", ctypes.c_double),
        ("gradient_tolerance", ctypes.c_double),
        ("max_iterations", ctypes.c_uint32),
        ("reserved0", ctypes.c_uint32),
        ("reserved", ctypes.c_uint64 * 2),
    ]


class _CStepResult(ctypes.Structure):
    _fields_ = [
        ("struct_size", ctypes.c_uint32),
        ("abi_version", ctypes.c_uint32),
        ("initial_coordinate_norm", ctypes.c_double),
        ("final_coordinate_norm", ctypes.c_double),
        ("initial_gradient_norm", ctypes.c_double),
        ("final_gradient_norm", ctypes.c_double),
        ("max_atom_displacement_angstrom", ctypes.c_double),
        ("last_step_size", ctypes.c_double),
        ("iterations", ctypes.c_uint64),
        ("converged", ctypes.c_uint32),
        ("reserved0", ctypes.c_uint32),
        ("reserved", ctypes.c_uint64 * 2),
    ]


def _candidate_library_paths() -> list[Path]:
    candidates: list[Path] = []
    for variable in (
        "BETELGEUZE_ENGINE_LIBRARY",
        "BETELGEUZE_POST_RELAX_LIBRARY",
    ):
        raw = os.environ.get(variable, "").strip()
        if not raw:
            continue
        path = Path(raw).expanduser()
        if path.is_dir():
            for pattern in (
                "libbetelgeuze_engine.so*",
                "libbetelgeuze_post_relax*.so*",
            ):
                candidates.extend(sorted(path.glob(pattern)))
        else:
            candidates.append(path)
    repo_root = Path(__file__).resolve().parents[2]
    for relative in (
        "native/build/libbetelgeuze_engine.so",
        "native/build/libbetelgeuze_engine.so.1",
        "build/libbetelgeuze_engine.so",
        "build/libbetelgeuze_engine.so.1",
        "libbetelgeuze_engine.so",
        "native/build/libbetelgeuze_post_relax.so",
    ):
        candidates.append(repo_root / relative)
    seen: set[str] = set()
    unique: list[Path] = []
    for candidate in candidates:
        key = str(candidate)
        if key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique


@dataclass
class PostRelaxStepBackend:
    name: str
    library_path: str | None = None
    _library: Any = None
    _step_function: Any = None

    def step(
        self,
        coordinates: Any,
        gradient: Any,
        *,
        step_size: float,
        max_displacement_angstrom: float,
        max_iterations: int = 1,
        gradient_tolerance: float = 0.0,
    ) -> dict[str, Any]:
        if self.name == "native_c_abi" and self._library is not None:
            (
                coords,
                grad,
                step,
                max_disp,
                iterations_limit,
                tolerance,
            ) = _validate_step_parameters(
                coordinates,
                gradient,
                step_size=step_size,
                max_displacement_angstrom=max_displacement_angstrom,
                max_iterations=max_iterations,
                gradient_tolerance=gradient_tolerance,
            )
            atom_count = int(coords.shape[0])
            flat_coords = np.ascontiguousarray(coords, dtype=np.float64)
            flat_grad = np.ascontiguousarray(grad, dtype=np.float64)
            out = np.zeros_like(flat_coords)
            if atom_count > 0:
                coords_ptr = flat_coords.ctypes.data_as(
                    ctypes.POINTER(ctypes.c_double)
                )
                grad_ptr = flat_grad.ctypes.data_as(
                    ctypes.POINTER(ctypes.c_double)
                )
                out_ptr = out.ctypes.data_as(
                    ctypes.POINTER(ctypes.c_double)
                )
            else:
                coords_ptr = ctypes.POINTER(ctypes.c_double)()
                grad_ptr = ctypes.POINTER(ctypes.c_double)()
                out_ptr = ctypes.POINTER(ctypes.c_double)()
            request = _CStepRequest()
            result = _CStepResult()
            init_request = self._library.bg_post_relax_step_request_v1_init
            init_request.argtypes = [
                ctypes.POINTER(_CStepRequest),
                ctypes.c_size_t,
                ctypes.c_uint32,
            ]
            init_request.restype = ctypes.c_int32
            init_result = self._library.bg_post_relax_step_result_v1_init
            init_result.argtypes = [
                ctypes.POINTER(_CStepResult),
                ctypes.c_size_t,
                ctypes.c_uint32,
            ]
            init_result.restype = ctypes.c_int32
            status = int(
                init_request(
                    ctypes.byref(request),
                    ctypes.sizeof(_CStepRequest),
                    ctypes.c_uint32(1),
                )
            )
            if status != 0:
                raise PostRelaxError(
                    f"native post_relax request init failed with status {status}"
                )
            status = int(
                init_result(
                    ctypes.byref(result),
                    ctypes.sizeof(_CStepResult),
                    ctypes.c_uint32(1),
                )
            )
            if status != 0:
                raise PostRelaxError(
                    f"native post_relax result init failed with status {status}"
                )
            request.coordinates = coords_ptr
            request.gradient = grad_ptr
            request.out_coordinates = out_ptr
            request.atom_count = atom_count
            request.step_size = float(step)
            request.max_displacement_angstrom = float(max_disp)
            request.gradient_tolerance = float(tolerance)
            request.max_iterations = int(iterations_limit)
            step_function = self._library.bg_post_relax_damped_step_v1
            step_function.argtypes = [
                ctypes.POINTER(_CStepRequest),
                ctypes.POINTER(_CStepResult),
            ]
            step_function.restype = ctypes.c_int32
            status = int(
                step_function(ctypes.byref(request), ctypes.byref(result))
            )
            if status != 0:
                raise PostRelaxError(
                    f"native post_relax damped step failed with status {status}"
                )
            return {
                "coordinates": np.ascontiguousarray(out, dtype=np.float64),
                "initial_coordinate_norm": float(result.initial_coordinate_norm),
                "final_coordinate_norm": float(result.final_coordinate_norm),
                "initial_gradient_norm": float(result.initial_gradient_norm),
                "final_gradient_norm": float(result.final_gradient_norm),
                "max_atom_displacement_angstrom": float(
                    result.max_atom_displacement_angstrom
                ),
                "last_step_size": float(result.last_step_size),
                "iterations": int(result.iterations),
                "converged": bool(result.converged),
                "status": int(status),
                "backend_used": "native_c_abi",
            }
        return numpy_damped_step(
            coordinates,
            gradient,
            step_size=step_size,
            max_displacement_angstrom=max_displacement_angstrom,
            max_iterations=max_iterations,
            gradient_tolerance=gradient_tolerance,
        )


def _try_load_native_backend(path: Path) -> PostRelaxStepBackend | None:
    if not path.is_file():
        return None
    try:
        library = ctypes.CDLL(str(path))
        version_function = library.bg_post_relax_abi_version
        version_function.argtypes = []
        version_function.restype = ctypes.c_uint32
        if int(version_function()) != 1:
            return None
        step_function = library.bg_post_relax_damped_step_v1
        return PostRelaxStepBackend(
            name="native_c_abi",
            library_path=str(path),
            _library=library,
            _step_function=step_function,
        )
    except Exception:
        return None


def select_post_relax_backend(
    library_path: str | Path | None = None,
) -> PostRelaxStepBackend:
    """Load optional native C ABI helper or return the NumPy fallback."""

    candidates: list[Path] = []
    if library_path is not None:
        candidates.append(Path(library_path))
    candidates.extend(_candidate_library_paths())
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        backend = _try_load_native_backend(candidate)
        if backend is not None:
            return backend
    return PostRelaxStepBackend(name="numpy_fallback")


def _contact_vdw_proxy(
    coordinates: np.ndarray,
    *,
    ligand_radii: np.ndarray,
    receptor_coordinates: np.ndarray,
    receptor_radii: np.ndarray,
) -> tuple[float, np.ndarray]:
    """Smooth bounded soft-core repulsion + weak Gaussian contact attraction."""

    ligand_atom_count = int(coordinates.shape[0])
    receptor_atom_count = int(receptor_coordinates.shape[0])
    gradient = np.zeros_like(coordinates, dtype=np.float64)
    if ligand_atom_count == 0 or receptor_atom_count == 0:
        return 0.0, gradient
    if ligand_atom_count * receptor_atom_count > MAX_POST_RELAX_CONTACT_PAIRS:
        cap = max(1, MAX_POST_RELAX_CONTACT_PAIRS // max(1, ligand_atom_count))
        ligand_centroid = coordinates.mean(axis=0)
        distances = np.sum(
            (receptor_coordinates - ligand_centroid) ** 2, axis=1
        )
        selected = np.argsort(distances, kind="stable")[:cap]
        receptor_coordinates = receptor_coordinates[selected]
        receptor_radii = receptor_radii[selected]
        receptor_atom_count = int(receptor_coordinates.shape[0])
    sigma = (
        ligand_radii[:, None] + receptor_radii[None, :]
    )  # (Nl, Nr)
    delta = (
        coordinates[:, None, :] - receptor_coordinates[None, :, :]
    )  # (Nl, Nr, 3)
    distance_squared = np.sum(delta * delta, axis=2)
    soft_r2 = distance_squared + 0.25 * 0.25
    soft_r = np.sqrt(soft_r2)
    overlap = np.maximum(0.0, sigma - soft_r)
    repulsion_energy = 0.5 * float(np.sum(overlap * overlap))
    repulsion_coeff = np.where(
        overlap > 0.0, -overlap / np.maximum(soft_r, 1.0e-12), 0.0
    )
    # dE/dx_i = -overlap * delta / soft_r (because d(overlap^2/2)/dx)
    gradient += np.sum(
        repulsion_coeff[:, :, None] * delta, axis=1
    )
    receptor_weight = 0.5  # 0.5 * overlap^2 derivative magnitude
    # Gradient on receptor is opposite of ligand; we only need ligand gradient.
    _ = receptor_weight
    attraction_scale = 0.85 * sigma
    attention_scale_squared = attraction_scale * attraction_scale
    attraction_exponent = np.exp(
        -distance_squared / (2.0 * np.maximum(attention_scale_squared, 1.0e-6))
    )
    attraction_energy = -0.01 * float(np.sum(attraction_exponent))
    attraction_coeff = (
        0.01
        * attraction_exponent
        / np.maximum(attention_scale_squared, 1.0e-6)
    )
    gradient += np.sum(attraction_coeff[:, :, None] * delta, axis=1)
    energy = repulsion_energy + attraction_energy
    if not math.isfinite(energy) or not bool(np.isfinite(gradient).all()):
        raise PostRelaxError("non-finite contact/vdw proxy energy or gradient")
    return float(energy), np.ascontiguousarray(gradient, dtype=np.float64)


def _gb_term(
    coordinates: np.ndarray,
    charges: np.ndarray,
    radii: np.ndarray,
) -> tuple[float, np.ndarray]:
    if coordinates.shape[0] == 0:
        return 0.0, np.zeros_like(coordinates, dtype=np.float64)
    if coordinates.shape[0] > MAX_POST_RELAX_LIGAND_ATOMS:
        return 0.0, np.zeros_like(coordinates, dtype=np.float64)
    gb_module = _load_gb_numpy_module()
    evaluated = gb_module.evaluate_fixed_born_polar_solvation_numpy(
        coordinates,
        charges,
        radii,
        solute_dielectric=1.0,
        solvent_dielectric=78.5,
        minimum_pair_distance_angstrom=0.35,
        max_atoms=MAX_POST_RELAX_LIGAND_ATOMS,
    )
    energy = float(evaluated["energy"])
    # gb_numpy returns forces = -dE/dx; the optimizer consumes dE/dx.
    gradient = -np.asarray(evaluated["forces"], dtype=np.float64)
    if not math.isfinite(energy) or not bool(np.isfinite(gradient).all()):
        raise PostRelaxError("non-finite GB proxy energy or gradient")
    return energy, np.ascontiguousarray(gradient, dtype=np.float64)


def evaluate_post_relax_proxy(
    coordinates: Any,
    *,
    ligand_charges: Sequence[float],
    ligand_radii: Sequence[float],
    receptor_coordinates: Any | None = None,
    receptor_radii: Sequence[float] | None = None,
    scorer_and_grad: Callable[[np.ndarray], tuple[float, np.ndarray]] | None = None,
    gb_weight: float = DEFAULT_GB_WEIGHT,
) -> dict[str, Any]:
    """Evaluate the uncalibrated scorer/contact + GB relaxation proxy."""

    coords = _validate_finite_array(coordinates, name="coordinates")
    if coords.ndim == 3 and coords.shape[0] == 1:
        coords = coords[0]
    if coords.ndim != 2 or coords.shape[1] != 3:
        raise PostRelaxError("coordinates must have shape [N,3] or [1,N,3]")
    atom_count = int(coords.shape[0])
    charges = _validate_finite_array(
        ligand_charges, name="ligand_charges"
    )
    if charges.shape != (atom_count,):
        raise PostRelaxError("ligand_charges must have shape [N]")
    radii = _validate_finite_array(ligand_radii, name="ligand_radii")
    if radii.shape != (atom_count,):
        raise PostRelaxError("ligand_radii must have shape [N]")
    if bool((radii <= 0.0).any()):
        raise PostRelaxError("ligand_radii must be strictly positive")
    weight = float(gb_weight)
    if not math.isfinite(weight) or weight < 0.0:
        raise PostRelaxError("gb_weight must be finite and non-negative")
    proxy_energy = 0.0
    proxy_gradient = np.zeros_like(coords, dtype=np.float64)
    proxy_source = "contact_vdw"
    if scorer_and_grad is not None:
        try:
            value, gradient = scorer_and_grad(coords)
            value_float = float(value)
            gradient_array = np.asarray(gradient, dtype=np.float64)
            if (
                math.isfinite(value_float)
                and gradient_array.shape == coords.shape
                and bool(np.isfinite(gradient_array).all())
            ):
                proxy_energy = value_float
                proxy_gradient = np.ascontiguousarray(gradient_array)
                proxy_source = "scorer_v2"
            else:
                raise PostRelaxError("invalid scorer proxy result")
        except Exception:
            # Fall back to the deterministic contact/vdw proxy when the
            # scorer term is not feasible for this coordinate set.
            scorer_and_grad = None
    if scorer_and_grad is None:
        if receptor_coordinates is None or receptor_radii is None:
            proxy_energy = 0.0
            proxy_gradient = np.zeros_like(coords, dtype=np.float64)
            proxy_source = "unavailable"
        else:
            receptor_coords = _validate_finite_array(
                receptor_coordinates, name="receptor_coordinates"
            )
            if receptor_coords.ndim == 3 and receptor_coords.shape[0] == 1:
                receptor_coords = receptor_coords[0]
            if receptor_coords.ndim != 2 or receptor_coords.shape[1] != 3:
                raise PostRelaxError("receptor_coordinates must have shape [Nr,3]")
            receptor_radii_array = _validate_finite_array(
                receptor_radii, name="receptor_radii"
            )
            if receptor_radii_array.shape != (receptor_coords.shape[0],):
                raise PostRelaxError("receptor_radii must align with receptor")
            proxy_energy, proxy_gradient = _contact_vdw_proxy(
                coords,
                ligand_radii=radii,
                receptor_coordinates=receptor_coords,
                receptor_radii=receptor_radii_array,
            )
            proxy_source = "contact_vdw"
    gb_energy, gb_gradient = _gb_term(coords, charges, radii)
    total_energy = float(proxy_energy + weight * gb_energy)
    total_gradient = np.ascontiguousarray(
        proxy_gradient + weight * gb_gradient, dtype=np.float64
    )
    if not math.isfinite(total_energy) or not bool(
        np.isfinite(total_gradient).all()
    ):
        raise PostRelaxError("non-finite total proxy energy or gradient")
    return {
        "energy": total_energy,
        "gradient": total_gradient,
        "proxy_energy": float(proxy_energy),
        "gb_energy": float(gb_energy),
        "proxy_source": proxy_source,
    }


def _validity_preserved(
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
) -> bool:
    before_valid = bool(isinstance(before, Mapping) and before.get("valid") is True)
    after_valid = bool(isinstance(after, Mapping) and after.get("valid") is True)
    if before_valid != after_valid:
        return False
    if before_valid:
        if not isinstance(after, Mapping):
            return False
        if after.get("complete") is not True:
            return False
    return True


def run_post_relax_top_k(
    items: Sequence[dict[str, Any]],
    *,
    ligand_atom_count: int,
    ligand_elements: Sequence[str],
    ligand_charges: Sequence[float] | None = None,
    receptor_coordinates: Any | None = None,
    receptor_elements: Sequence[str] | None = None,
    validity_evaluator: Callable[[np.ndarray], Mapping[str, Any]] | None = None,
    scorer_and_grad: Callable[[np.ndarray], tuple[float, np.ndarray]] | None = None,
    gb_weight: float = DEFAULT_GB_WEIGHT,
    iterations_budget: int = DEFAULT_ITERATIONS_BUDGET,
    max_displacement_angstrom: float = DEFAULT_MAX_DISPLACEMENT_ANGSTROM,
    initial_step_size: float = DEFAULT_INITIAL_STEP_SIZE,
    max_coordinate_bound_angstrom: float = DEFAULT_MAX_COORDINATE_BOUND_ANGSTROM,
    step_backend: PostRelaxStepBackend | None = None,
) -> dict[str, Any]:
    """Deterministically relax ranked top-K poses with rollback on rejection."""

    started = time.perf_counter()
    if (
        not isinstance(iterations_budget, int)
        or isinstance(iterations_budget, bool)
        or iterations_budget < 1
        or iterations_budget > 64
    ):
        raise PostRelaxError("iterations_budget must be an integer in [1,64]")
    if (
        not isinstance(ligand_atom_count, int)
        or isinstance(ligand_atom_count, bool)
        or ligand_atom_count < 1
        or ligand_atom_count > MAX_POST_RELAX_LIGAND_ATOMS
    ):
        raise PostRelaxError(
            "ligand_atom_count must be in [1,512]"
        )
    if not isinstance(gb_weight, (int, float)) or isinstance(gb_weight, bool):
        raise PostRelaxError("gb_weight must be a finite non-negative number")
    weight = float(gb_weight)
    if not math.isfinite(weight) or weight < 0.0:
        raise PostRelaxError("gb_weight must be a finite non-negative number")
    if not isinstance(max_displacement_angstrom, (int, float)) or isinstance(
        max_displacement_angstrom, bool
    ):
        raise PostRelaxError(
            "max_displacement_angstrom must be a finite positive number"
        )
    max_displacement_limit = float(max_displacement_angstrom)
    if not math.isfinite(max_displacement_limit) or max_displacement_limit <= 0.0:
        raise PostRelaxError(
            "max_displacement_angstrom must be a finite positive number"
        )
    if not isinstance(initial_step_size, (int, float)) or isinstance(
        initial_step_size, bool
    ):
        raise PostRelaxError("initial_step_size must be a finite positive number")
    initial_step = float(initial_step_size)
    if not math.isfinite(initial_step) or initial_step <= 0.0:
        raise PostRelaxError("initial_step_size must be a finite positive number")
    if len(ligand_elements) != ligand_atom_count:
        raise PostRelaxError("ligand_elements must align with ligand_atom_count")
    if ligand_charges is None:
        charge_array = np.zeros(ligand_atom_count, dtype=np.float64)
    else:
        charge_array = _validate_finite_array(
            ligand_charges, name="ligand_charges"
        )
        if charge_array.shape != (ligand_atom_count,):
            raise PostRelaxError("ligand_charges must align with ligand_atom_count")
    ligand_radii = effective_born_radii_angstrom(ligand_elements)
    receptor_coords = None
    receptor_radii = None
    if receptor_coordinates is not None:
        receptor_coords = _validate_finite_array(
            receptor_coordinates, name="receptor_coordinates"
        )
        if receptor_coords.ndim == 3 and receptor_coords.shape[0] == 1:
            receptor_coords = receptor_coords[0]
        if receptor_coords.ndim != 2 or receptor_coords.shape[1] != 3:
            raise PostRelaxError("receptor_coordinates must have shape [Nr,3]")
        if receptor_elements is not None:
            if len(receptor_elements) != receptor_coords.shape[0]:
                raise PostRelaxError(
                    "receptor_elements must align with receptor_coordinates"
                )
        else:
            receptor_elements = ["C"] * int(receptor_coords.shape[0])
        receptor_radii = effective_born_radii_angstrom(receptor_elements)
    backend = step_backend or select_post_relax_backend()
    pose_results: list[dict[str, Any]] = []
    accepted_count = 0
    rejected_count = 0
    backends_used: set[str] = set()
    for rank, item in enumerate(items, start=1):
        original_coordinates = np.asarray(
            item.get("coordinates"), dtype=np.float64
        )
        if original_coordinates.shape != (ligand_atom_count, 3):
            raise PostRelaxError(
                f"pose rank {rank} coordinates must have shape "
                f"[{ligand_atom_count},3]"
            )
        if not bool(np.isfinite(original_coordinates).all()):
            raise PostRelaxError(f"pose rank {rank} coordinates must be finite")
        original_validity = item.get("validity")
        before_validity = (
            dict(original_validity)
            if isinstance(original_validity, Mapping)
            else {}
        )
        pb_valid_before = bool(before_validity.get("valid") is True)
        try:
            initial_eval = evaluate_post_relax_proxy(
                original_coordinates,
                ligand_charges=charge_array,
                ligand_radii=ligand_radii,
                receptor_coordinates=receptor_coords,
                receptor_radii=receptor_radii,
                scorer_and_grad=scorer_and_grad,
                gb_weight=weight,
            )
            energy_before = float(initial_eval["energy"])
            gb_before = float(initial_eval["gb_energy"])
        except Exception:
            energy_before = 0.0
            gb_before = 0.0
        current_coordinates = original_coordinates.copy()
        current_validity = dict(before_validity)
        current_eval: dict[str, Any] | None = None
        accepted_position = False
        iterations = 0
        pose_max_displacement = 0.0
        accepted = False
        try:
            if not math.isfinite(energy_before):
                raise PostRelaxError("non-finite initial proxy energy")
            if bool(
                (np.abs(original_coordinates) > max_coordinate_bound_angstrom).any()
            ):
                raise PostRelaxError("initial pose exceeds coordinate bound")
            current_eval = evaluate_post_relax_proxy(
                current_coordinates,
                ligand_charges=charge_array,
                ligand_radii=ligand_radii,
                receptor_coordinates=receptor_coords,
                receptor_radii=receptor_radii,
                scorer_and_grad=scorer_and_grad,
                gb_weight=weight,
            )
            current_energy = float(current_eval["energy"])
            current_gb = float(current_eval["gb_energy"])
            step_size = initial_step
            for _iteration in range(iterations_budget):
                if iterations >= iterations_budget:
                    break
                current_gradient = np.asarray(
                    current_eval["gradient"], dtype=np.float64
                )
                remaining = max_displacement_limit - _max_displacement_between(
                    current_coordinates, original_coordinates
                )
                if remaining <= 0.0:
                    break
                step_accepted = False
                for _backtrack in range(16):
                    if step_size <= 1.0e-8:
                        break
                    try:
                        step_result = backend.step(
                            current_coordinates,
                            current_gradient,
                            step_size=step_size,
                            max_displacement_angstrom=remaining,
                            max_iterations=1,
                            gradient_tolerance=0.0,
                        )
                    except Exception:
                        # A native call failure falls back to the equivalent
                        # NumPy step and records the fallback backend.
                        step_result = numpy_damped_step(
                            current_coordinates,
                            current_gradient,
                            step_size=step_size,
                            max_displacement_angstrom=remaining,
                            max_iterations=1,
                            gradient_tolerance=0.0,
                        )
                    backend_used = str(
                        step_result.get(
                            "backend_used",
                            "native_c_abi"
                            if backend.name == "native_c_abi"
                            else "numpy_fallback",
                        )
                    )
                    backends_used.add(backend_used)
                    candidate = np.asarray(
                        step_result["coordinates"], dtype=np.float64
                    )
                    if (
                        candidate.shape != original_coordinates.shape
                        or not bool(np.isfinite(candidate).all())
                        or bool(
                            (
                                np.abs(candidate)
                                > max_coordinate_bound_angstrom
                            ).any()
                        )
                    ):
                        step_size *= 0.5
                        continue
                    total_displacement = float(
                        np.max(
                            np.sqrt(
                                np.sum(
                                    (candidate - original_coordinates) ** 2,
                                    axis=1,
                                )
                            )
                        )
                    )
                    if total_displacement > max_displacement_limit + 1.0e-9:
                        step_size *= 0.5
                        continue
                    try:
                        candidate_eval = evaluate_post_relax_proxy(
                            candidate,
                            ligand_charges=charge_array,
                            ligand_radii=ligand_radii,
                            receptor_coordinates=receptor_coords,
                            receptor_radii=receptor_radii,
                            scorer_and_grad=scorer_and_grad,
                            gb_weight=weight,
                        )
                    except Exception:
                        step_size *= 0.5
                        continue
                    candidate_energy = float(candidate_eval["energy"])
                    if not math.isfinite(candidate_energy):
                        step_size *= 0.5
                        continue
                    if not candidate_energy < current_energy:
                        step_size *= 0.5
                        continue
                    candidate_validity = current_validity
                    if validity_evaluator is not None:
                        try:
                            evaluated_validity = validity_evaluator(candidate)
                        except Exception:
                            step_size *= 0.5
                            continue
                        if not isinstance(evaluated_validity, Mapping):
                            step_size *= 0.5
                            continue
                        candidate_validity = dict(evaluated_validity)
                        if not _validity_preserved(
                            before_validity, candidate_validity
                        ):
                            step_size *= 0.5
                            continue
                    # Commit this bounded accepted step.
                    current_coordinates = candidate
                    current_eval = candidate_eval
                    current_energy = candidate_energy
                    current_gb = float(candidate_eval["gb_energy"])
                    current_validity = dict(candidate_validity)
                    iterations += 1
                    accepted_position = True
                    step_accepted = True
                    pose_max_displacement = max(
                        pose_max_displacement, total_displacement
                    )
                    break
                if not step_accepted:
                    break
            if accepted_position and isinstance(current_eval, dict):
                final_coordinates = np.asarray(
                    current_coordinates, dtype=np.float64
                )
                final_energy = float(current_eval["energy"])
                final_gb = float(current_eval["gb_energy"])
                final_validity = dict(current_validity)
                final_displacement = float(
                    np.max(
                        np.sqrt(
                            np.sum(
                                (final_coordinates - original_coordinates) ** 2,
                                axis=1,
                            )
                        )
                    )
                )
                valid_ok = True
                if validity_evaluator is not None:
                    try:
                        recomputed = validity_evaluator(final_coordinates)
                        if not isinstance(recomputed, Mapping) or not _validity_preserved(
                            before_validity, recomputed
                        ):
                            valid_ok = False
                        else:
                            final_validity = dict(recomputed)
                    except Exception:
                        valid_ok = False
                if (
                    valid_ok
                    and math.isfinite(final_energy)
                    and final_energy <= energy_before
                    and final_displacement <= max_displacement_limit + 1.0e-9
                    and bool(np.isfinite(final_coordinates).all())
                ):
                    item["coordinates"] = [
                        [float(value) for value in row]
                        for row in final_coordinates.tolist()
                    ]
                    item["validity"] = final_validity
                    accepted = True
                    energy_after = final_energy
                    gb_after = final_gb
                    pb_valid_after = bool(
                        final_validity.get("valid") is True
                    )
                    pose_max_displacement = final_displacement
                else:
                    accepted = False
            else:
                accepted = False
        except Exception:
            accepted = False
        if accepted:
            accepted_count += 1
        else:
            rejected_count += 1
            energy_after = energy_before
            gb_after = gb_before
            pb_valid_after = pb_valid_before
            iterations = 0
            pose_max_displacement = 0.0
        if not all(
            math.isfinite(float(value))
            for value in (
                energy_before,
                energy_after,
                gb_before,
                gb_after,
            )
        ):
            energy_before = 0.0
            energy_after = 0.0
            gb_before = 0.0
            gb_after = 0.0
        pose_results.append(
            {
                "rank": int(rank),
                "accepted": bool(accepted),
                "energy_before": float(energy_before),
                "energy_after": float(energy_after),
                "energy_delta": float(energy_after - energy_before),
                "gb_energy_before": float(gb_before),
                "gb_energy_after": float(gb_after),
                "pb_valid_before": bool(pb_valid_before),
                "pb_valid_after": bool(pb_valid_after),
                "iterations": int(iterations),
                "max_displacement": float(pose_max_displacement),
            }
        )
    if backends_used == {"native_c_abi"}:
        backend_name = "native_c_abi"
    elif not backends_used and backend.name == "native_c_abi":
        backend_name = "native_c_abi"
    else:
        backend_name = "numpy_fallback"
    return {
        "schema_id": POST_RELAX_SCHEMA_ID,
        "policy_id": POST_RELAX_PROXY_POLICY_ID,
        "enabled": True,
        "top_k": len(items),
        "relaxed_count": len(items),
        "accepted_count": int(accepted_count),
        "rejected_count": int(rejected_count),
        "gb_weight": float(weight),
        "backend": backend_name,
        "gb_model": POST_RELAX_GB_MODEL_ID,
        "iterations_budget": int(iterations_budget),
        "max_displacement_angstrom": float(max_displacement_limit),
        "poses": pose_results,
        "timings_sec": float(time.perf_counter() - started),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }


def _max_displacement_between(
    coordinates: np.ndarray, origin: np.ndarray
) -> float:
    if coordinates.size == 0:
        return 0.0
    displacements = np.sqrt(
        np.sum((coordinates - origin) ** 2, axis=1)
    )
    return float(displacements.max())


# Compatibility aliases.
relax_post_docking_poses = run_post_relax_top_k
post_relax_top_k = run_post_relax_top_k
apply_post_relax_top_k = run_post_relax_top_k


__all__ = [
    "DEFAULT_EFFECTIVE_BORN_RADIUS_ANGSTROM",
    "DEFAULT_GB_WEIGHT",
    "DEFAULT_INITIAL_STEP_SIZE",
    "DEFAULT_ITERATIONS_BUDGET",
    "DEFAULT_MAX_COORDINATE_BOUND_ANGSTROM",
    "DEFAULT_MAX_DISPLACEMENT_ANGSTROM",
    "EFFECTIVE_BORN_RADII_ANGSTROM",
    "MAX_POST_RELAX_CONTACT_PAIRS",
    "MAX_POST_RELAX_LIGAND_ATOMS",
    "MAX_POST_RELAX_RECEPTOR_ATOMS",
    "POST_RELAX_GB_MODEL_ID",
    "POST_RELAX_PROXY_POLICY_ID",
    "POST_RELAX_SCHEMA_ID",
    "PostRelaxError",
    "PostRelaxStepBackend",
    "apply_post_relax_top_k",
    "damped_step_numpy",
    "effective_born_radii_angstrom",
    "evaluate_post_relax_proxy",
    "numpy_damped_step",
    "post_relax_top_k",
    "relax_post_docking_poses",
    "run_post_relax_top_k",
    "select_post_relax_backend",
]
