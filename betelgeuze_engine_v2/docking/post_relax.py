"""Bounded deterministic zero-torch post-docking relaxation (GBSA proxy).

This optional, opt-in post-processing pass works on the original ligand
coordinates of ranked poses.  It evaluates an explicitly uncalibrated proxy
objective:

    E_proxy = (scorer_v2 or smooth contact/vdW proxy)
              + gb_weight * E_fixed_born_polar_GB

where the fixed-radius polar Generalized Born term is evaluated with the
NumPy implementation in ``betelgeuze_engine_v2/physics/gb_numpy.py`` using
deterministic element-based effective radii and ligand partial/formal charges.
The proxy is a relaxation surrogate only; it is not a calibrated binding free
energy, and all outputs remain claim-blocked: ``claim_safe=False``,
``calibrated=False``, ``scientifically_validated=False``.

The relaxation search is performed in **internal coordinates**: rigid-body
translation (3 DOF), rigid-body rotation (3 DOF) and torsion rotations about
acyclic heavy-atom single rotatable bonds (N_rot DOF).  Covalent bond lengths,
bond angles, rings and chirality are preserved *structurally* by construction
(every internal move is a composition of proper rigid rotations of bond
subtrees and a global rigid-body transform), and the strict chemistry gate is
still applied as a final verify-or-rollback guard.  The Cartesian gradient of
the proxy objective is projected onto the internal-coordinate tangent space;
a normalized projected direction with deterministic backtracking line search
and the bounded ``max_displacement_angstrom`` trust region drives the updates.

The legacy Cartesian damped step remains available through
``numpy_damped_step`` and the optional ctypes C ABI loader
``bg_post_relax_damped_step_v1`` for backwards compatibility, but it is not
used by ``run_post_relax_top_k``.  A missing native library never fails this
module.  ``--post-relax`` / ``post_relax=True`` remains opt-in (default off)
and is documented as ``experimental_deprecated``: the internal-coordinate
implementation genuinely moves coordinates, preserves chemistry/validity and
meets the timing budget, but on the 30-case CASF-85 diagnostic it produced no
meaningful Top-1 success or RMSD gain over the default off path.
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


_RUST_POST_RELAX_ENV_VARS = (
    "BETELGEUZE_DISABLE_RUST_POST_RELAX",
    "BETELGEUZE_DISABLE_RUST_POST_RELAX_INTERACTION",
    "BETELGEUZE_DISABLE_RUST",
)
_RUST_POST_RELAX_KERNEL_ID = "betelgeuze.engine_v2_post_relax_interaction/1.0.0"


def _rust_post_relax_module(*function_names: str) -> Any | None:
    """Return the optional native post_relax module, respecting env toggles.

    Missing native symbols or an import failure always fall back to the
    lossless Python reference path.
    """
    for env_name in _RUST_POST_RELAX_ENV_VARS:
        value = str(os.environ.get(env_name, "")).strip().lower()
        if value in {"1", "true", "yes", "on"}:
            return None
    try:
        package = importlib.import_module("betelgeuze_engine_v2_native")
    except Exception:
        return None
    module = getattr(package, "betelgeuze_engine_v2_native", package)
    for candidate in (module, package):
        if all(callable(getattr(candidate, name, None)) for name in function_names):
            return candidate
    return None


_RUST_POST_RELAX_BATCH_ENV_VARS = (
    "BETELGEUZE_DISABLE_RUST_POST_RELAX_BATCH",
    "BETELGEUZE_DISABLE_RUST_POST_RELAX_OUTER_BATCH",
)


def _rust_post_relax_batch_module(*function_names: str) -> Any | None:
    for env_name in _RUST_POST_RELAX_BATCH_ENV_VARS:
        value = str(os.environ.get(env_name, "")).strip().lower()
        if value in {"1", "true", "yes", "on"}:
            return None
    return _rust_post_relax_module(*function_names)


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
POST_RELAX_FEATURE_STATUS = "experimental_deprecated"
POST_RELAX_DEFAULT_ENABLED = False
INTERNAL_COORDINATE_REPRESENTATION_ID = (
    "betelgeuze.engine_v2_post_relax_internal_coordinates_rigid6_torsions/1.0.0"
)
POST_RELAX_CHEMISTRY_GATE_SCHEMA_ID = (
    "betelgeuze.engine_v2_post_relax_chemistry_gate/1.0.0"
)
DEFAULT_BOND_RESTRAINT_K = 2000.0
DEFAULT_ANGLE_RESTRAINT_K = 1000.0
DEFAULT_BOND_LENGTH_TOLERANCE_ANGSTROM = 0.02
DEFAULT_BOND_ANGLE_TOLERANCE_DEGREES = 1.0
DEFAULT_STERIC_CLASH_VDW_SCALE = 0.65
DEFAULT_CHIRAL_VOLUME_MIN_ANGSTROM3 = 0.05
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
VDW_RADII_ANGSTROM: dict[str, float] = {
    "H": 1.20,
    "D": 1.20,
    "B": 1.92,
    "C": 1.70,
    "N": 1.55,
    "O": 1.52,
    "F": 1.47,
    "SI": 2.10,
    "P": 1.80,
    "S": 1.80,
    "CL": 1.75,
    "SE": 1.90,
    "BR": 1.85,
    "I": 1.98,
    "NA": 2.27,
    "MG": 1.73,
    "K": 2.75,
    "CA": 2.31,
    "FE": 2.00,
    "ZN": 1.39,
}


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


def _contact_vdw_proxy_python(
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


def _contact_vdw_proxy(
    coordinates: np.ndarray,
    *,
    ligand_radii: np.ndarray,
    receptor_coordinates: np.ndarray,
    receptor_radii: np.ndarray,
) -> tuple[float, np.ndarray]:
    native = _rust_post_relax_module("post_relax_contact_vdw_proxy")
    if native is not None:
        try:
            coords_array = np.asarray(coordinates, dtype=np.float64)
            ligand_radii_array = np.asarray(
                ligand_radii, dtype=np.float64
            )
            receptor_array = np.asarray(
                receptor_coordinates, dtype=np.float64
            )
            receptor_radii_array = np.asarray(
                receptor_radii, dtype=np.float64
            )
            energy, gradient = native.post_relax_contact_vdw_proxy(
                coords_array,
                ligand_radii_array,
                receptor_array,
                receptor_radii_array,
            )
            return float(energy), np.ascontiguousarray(
                gradient, dtype=np.float64
            )
        except Exception:
            pass
    return _contact_vdw_proxy_python(
        coordinates,
        ligand_radii=ligand_radii,
        receptor_coordinates=receptor_coordinates,
        receptor_radii=receptor_radii,
    )


def _gb_term_python(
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


def _gb_term(
    coordinates: np.ndarray,
    charges: np.ndarray,
    radii: np.ndarray,
) -> tuple[float, np.ndarray]:
    coords_array = np.asarray(coordinates, dtype=np.float64)
    if (
        coords_array.ndim == 2
        and coords_array.shape[1] == 3
        and 1 <= coords_array.shape[0] <= MAX_POST_RELAX_LIGAND_ATOMS
    ):
        native = _rust_post_relax_module(
            "post_relax_gb_energy_gradient"
        )
        if native is not None:
            try:
                energy, gradient = native.post_relax_gb_energy_gradient(
                    coords_array,
                    np.asarray(charges, dtype=np.float64),
                    np.asarray(radii, dtype=np.float64),
                    1.0,
                    78.5,
                    0.35,
                )
                if math.isfinite(float(energy)) and bool(
                    np.isfinite(gradient).all()
                ):
                    return float(energy), np.ascontiguousarray(
                        gradient, dtype=np.float64
                    )
            except Exception:
                pass
    return _gb_term_python(coordinates, charges, radii)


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
    if weight > 0.0:
        gb_energy, gb_gradient = _gb_term(coords, charges, radii)
    else:
        gb_energy = 0.0
        gb_gradient = np.zeros_like(coords, dtype=np.float64)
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


def normalize_ligand_topology(
    ligand_atom_count: int,
    ligand_elements: Sequence[str],
    *,
    ligand_bonds: Sequence[Any] | None = None,
    ligand_bond_pairs: Sequence[Sequence[int]] | None = None,
    ligand_topology: Mapping[str, Any] | None = None,
    ligand_formal_charges: Sequence[int] | None = None,
) -> dict[str, Any] | None:
    """Normalize optional ligand bond/topology metadata (backward compatible)."""

    if len(ligand_elements) != ligand_atom_count:
        raise PostRelaxError("ligand_elements must align with ligand_atom_count")
    raw_bonds = ligand_bonds
    raw_charges = ligand_formal_charges
    if isinstance(ligand_topology, Mapping):
        if raw_bonds is None:
            raw_bonds = ligand_topology.get("bonds")
        if raw_bonds is None:
            raw_bonds = ligand_topology.get("bond_pairs")
        if raw_charges is None:
            raw_charges = ligand_topology.get("formal_charges")
    if raw_bonds is None:
        raw_bonds = ligand_bond_pairs
    if raw_bonds is None:
        return None
    if isinstance(raw_bonds, (str, bytes)) or not isinstance(
        raw_bonds, Sequence
    ):
        raise PostRelaxError("ligand_bonds must be a sequence")
    if not raw_bonds:
        return None
    bonds: list[dict[str, Any]] = []
    seen_pairs: set[tuple[int, int]] = set()
    for entry in raw_bonds:
        if isinstance(entry, Mapping):
            raw_i = entry.get("atom_i", entry.get("i", entry.get("a")))
            raw_j = entry.get("atom_j", entry.get("j", entry.get("b")))
            raw_order = entry.get("order", 1.0)
            aromatic = bool(
                entry.get("aromatic", entry.get("is_aromatic", False))
            )
        elif hasattr(entry, "atom_i") and hasattr(entry, "atom_j"):
            raw_i = getattr(entry, "atom_i")
            raw_j = getattr(entry, "atom_j")
            raw_order = getattr(entry, "order", 1.0)
            aromatic = bool(getattr(entry, "aromatic", False))
        elif isinstance(entry, Sequence) and not isinstance(entry, (str, bytes)):
            if len(entry) < 2:
                raise PostRelaxError("bond entry must contain two atom indices")
            raw_i, raw_j = entry[0], entry[1]
            raw_order = 1.0
            aromatic = False
            if len(entry) >= 3:
                if isinstance(entry[2], bool):
                    aromatic = bool(entry[2])
                    raw_order = 1.5 if aromatic else 1.0
                else:
                    raw_order = float(entry[2])
            if len(entry) >= 4:
                aromatic = bool(entry[3])
        else:
            raise PostRelaxError("invalid bond topology entry")
        if (
            not isinstance(raw_i, (int, np.integer))
            or isinstance(raw_i, bool)
            or not isinstance(raw_j, (int, np.integer))
            or isinstance(raw_j, bool)
        ):
            raise PostRelaxError("bond atom indices must be integers")
        i = int(raw_i)
        j = int(raw_j)
        if i == j or not (0 <= i < ligand_atom_count) or not (0 <= j < ligand_atom_count):
            raise PostRelaxError("bond atom index out of range")
        if i > j:
            i, j = j, i
        if (i, j) in seen_pairs:
            raise PostRelaxError("duplicate bond endpoints")
        seen_pairs.add((i, j))
        order = float(raw_order)
        if not math.isfinite(order) or order <= 0.0:
            raise PostRelaxError("bond order must be finite and positive")
        if aromatic and abs(order - 1.0) < 1.0e-9:
            order = 1.5
        bonds.append(
            {
                "atom_i": i,
                "atom_j": j,
                "order": order,
                "aromatic": bool(aromatic or abs(order - 1.5) < 1.0e-9),
            }
        )
    charges: list[int] = []
    if raw_charges is not None:
        if isinstance(raw_charges, (str, bytes)) or not isinstance(
            raw_charges, Sequence
        ):
            raise PostRelaxError("ligand_formal_charges must be a sequence")
        if len(raw_charges) != ligand_atom_count:
            raise PostRelaxError(
                "ligand_formal_charges must align with ligand_atom_count"
            )
        for value in raw_charges:
            if isinstance(value, bool):
                raise PostRelaxError("formal charges must be integers")
            try:
                charge = int(value)
            except (TypeError, ValueError) as exc:
                raise PostRelaxError("formal charges must be integers") from exc
            if float(charge) != float(value):
                raise PostRelaxError("formal charges must be integers")
            charges.append(charge)
    else:
        charges = [0] * ligand_atom_count
    adjacency: list[list[int]] = [[] for _ in range(ligand_atom_count)]
    bond_map: dict[tuple[int, int], dict[str, Any]] = {}
    for bond in bonds:
        i = int(bond["atom_i"])
        j = int(bond["atom_j"])
        adjacency[i].append(j)
        adjacency[j].append(i)
        bond_map[(i, j)] = bond
    for neighbors in adjacency:
        neighbors.sort()
    return {
        "schema_id": "betelgeuze.engine_v2_post_relax_topology/1.0.0",
        "atom_count": int(ligand_atom_count),
        "elements": [str(element) for element in ligand_elements],
        "bonds": bonds,
        "bond_map": bond_map,
        "adjacency": adjacency,
        "formal_charges": charges,
    }


def _reference_bond_angles(
    coordinates: np.ndarray,
    topology: Mapping[str, Any],
) -> list[tuple[int, int, int, float]]:
    adjacency = topology["adjacency"]
    angles = []
    for center, neighbors in enumerate(adjacency):
        for first_pos in range(len(neighbors)):
            for second_pos in range(first_pos + 1, len(neighbors)):
                first = int(neighbors[first_pos])
                second = int(neighbors[second_pos])
                vec_a = coordinates[first] - coordinates[center]
                vec_b = coordinates[second] - coordinates[center]
                norm_a = float(np.linalg.norm(vec_a))
                norm_b = float(np.linalg.norm(vec_b))
                if norm_a <= 1.0e-12 or norm_b <= 1.0e-12:
                    continue
                cosine = float(np.dot(vec_a, vec_b) / (norm_a * norm_b))
                cosine = max(-1.0, min(1.0, cosine))
                angles.append(
                    (
                        first,
                        center,
                        second,
                        float(math.acos(cosine)),
                    )
                )
    return angles


def _build_nonbonded_pair_template_python(
    topology: Mapping[str, Any],
    elements: Sequence[str],
) -> dict[str, Any]:
    """Topology-only nonbonded pair indices/radii sums (pose-independent)."""

    atom_count = int(topology["atom_count"])
    adjacency = topology["adjacency"]
    angle_pairs: set[tuple[int, int]] = set()
    for neighbors in adjacency:
        for first_pos in range(len(neighbors)):
            for second_pos in range(first_pos + 1, len(neighbors)):
                angle_pairs.add(
                    tuple(
                        sorted((neighbors[first_pos], neighbors[second_pos]))
                    )
                )
    blocked = set(topology["bond_map"].keys()) | angle_pairs
    if atom_count > 0:
        pair_i, pair_j = np.triu_indices(atom_count, k=1)
        if blocked:
            blocked_matrix = np.zeros((atom_count, atom_count), dtype=bool)
            for pair in blocked:
                first, second = int(pair[0]), int(pair[1])
                blocked_matrix[first, second] = True
                blocked_matrix[second, first] = True
            keep = ~blocked_matrix[pair_i, pair_j]
            pair_i = pair_i[keep]
            pair_j = pair_j[keep]
        radii = np.asarray(
            [
                float(
                    VDW_RADII_ANGSTROM.get(
                        str(element).upper(),
                        DEFAULT_EFFECTIVE_BORN_RADIUS_ANGSTROM,
                    )
                )
                for element in elements
            ],
            dtype=np.float64,
        )
        vdw_sum = radii[pair_i] + radii[pair_j]
    else:
        pair_i = np.zeros(0, dtype=np.int64)
        pair_j = np.zeros(0, dtype=np.int64)
        vdw_sum = np.zeros(0, dtype=np.float64)
    return {
        "atom_i": np.asarray(pair_i, dtype=np.int64),
        "atom_j": np.asarray(pair_j, dtype=np.int64),
        "vdw_sum": np.asarray(vdw_sum, dtype=np.float64),
    }


def _build_nonbonded_pair_template(
    topology: Mapping[str, Any],
    elements: Sequence[str],
) -> dict[str, Any]:
    """Topology-only nonbonded pair indices/radii sums (native when enabled)."""

    native = _rust_post_relax_module("post_relax_nonbonded_pair_template")
    if native is not None:
        try:
            atom_count = int(topology["atom_count"])
            adjacency = topology["adjacency"]
            angle_pairs: set[tuple[int, int]] = set()
            for neighbors in adjacency:
                for first_pos in range(len(neighbors)):
                    for second_pos in range(first_pos + 1, len(neighbors)):
                        angle_pairs.add(
                            tuple(
                                sorted(
                                    (
                                        neighbors[first_pos],
                                        neighbors[second_pos],
                                    )
                                )
                            )
                        )
            blocked = set(topology["bond_map"].keys()) | angle_pairs
            radii = np.asarray(
                [
                    float(
                        VDW_RADII_ANGSTROM.get(
                            str(element).upper(),
                            DEFAULT_EFFECTIVE_BORN_RADIUS_ANGSTROM,
                        )
                    )
                    for element in elements
                ],
                dtype=np.float64,
            )
            if len(radii) != atom_count:
                raise ValueError("radii length mismatch")
            if blocked:
                blocked_pairs = sorted(
                    (int(pair[0]), int(pair[1])) for pair in blocked
                )
                blocked_i = np.asarray(
                    [pair[0] for pair in blocked_pairs], dtype=np.int64
                )
                blocked_j = np.asarray(
                    [pair[1] for pair in blocked_pairs], dtype=np.int64
                )
            else:
                blocked_i = np.zeros(0, dtype=np.int64)
                blocked_j = np.zeros(0, dtype=np.int64)
            pair_i, pair_j, vdw_sum = (
                native.post_relax_nonbonded_pair_template(
                    atom_count,
                    blocked_i,
                    blocked_j,
                    radii,
                )
            )
            return {
                "atom_i": np.asarray(pair_i, dtype=np.int64),
                "atom_j": np.asarray(pair_j, dtype=np.int64),
                "vdw_sum": np.asarray(vdw_sum, dtype=np.float64),
            }
        except Exception:
            pass
    return _build_nonbonded_pair_template_python(topology, elements)


def _build_geometry_reference_python(
    coordinates: np.ndarray,
    elements: Sequence[str],
    topology: Mapping[str, Any] | None,
    *,
    check_rdkit: bool = True,
    nonbonded_template: Mapping[str, Any] | None = None,
    materialize_nonbonded_list: bool = True,
) -> dict[str, Any] | None:
    if topology is None:
        return None
    adjacency = topology["adjacency"]
    bond_entries = []
    bond_lengths: list[float] = []
    for bond in topology["bonds"]:
        i = int(bond["atom_i"])
        j = int(bond["atom_j"])
        length = float(np.linalg.norm(coordinates[i] - coordinates[j]))
        bond_lengths.append(length)
        bond_entries.append(
            {
                "atom_i": i,
                "atom_j": j,
                "order": float(bond["order"]),
                "aromatic": bool(bond["aromatic"]),
                "length": length,
            }
        )
    angle_entries = []
    for first, center, second, theta in _reference_bond_angles(
        coordinates, topology
    ):
        angle_entries.append(
            {
                "atom_i": first,
                "atom_j": center,
                "atom_k": second,
                "theta": theta,
            }
        )
    chiral_centers = []
    planar_centers = []
    atom_count = int(coordinates.shape[0])
    for center in range(atom_count):
        neighbors = adjacency[center]
        if len(neighbors) >= 4:
            n0, n1, n2 = (int(v) for v in neighbors[:3])
            matrix = np.vstack(
                (
                    coordinates[n0] - coordinates[center],
                    coordinates[n1] - coordinates[center],
                    coordinates[n2] - coordinates[center],
                )
            )
            volume = float(np.linalg.det(matrix))
            if abs(volume) > DEFAULT_CHIRAL_VOLUME_MIN_ANGSTROM3:
                chiral_centers.append(
                    {
                        "center": center,
                        "neighbors": [n0, n1, n2],
                        "sign": 1 if volume > 0 else -1,
                        "abs_volume": abs(volume),
                    }
                )
        elif len(neighbors) == 3:
            n0, n1, n2 = (int(v) for v in neighbors)
            matrix = np.vstack(
                (
                    coordinates[n0] - coordinates[center],
                    coordinates[n1] - coordinates[center],
                    coordinates[n2] - coordinates[center],
                )
            )
            volume = abs(float(np.linalg.det(matrix)))
            if volume <= 0.05:
                planar_centers.append(
                    {
                        "center": center,
                        "neighbors": [n0, n1, n2],
                        "abs_volume": volume,
                    }
                )
    # Vectorized nonbonded reference construction (bonded and 1-3 angle
    # pairs excluded) keeping the same deterministic pair ordering as the
    # original i<j nested loops.  Pair topology can be reused across poses.
    template = (
        nonbonded_template
        if isinstance(nonbonded_template, Mapping)
        else _build_nonbonded_pair_template(topology, elements)
    )
    pair_i = np.asarray(template["atom_i"], dtype=np.int64)
    pair_j = np.asarray(template["atom_j"], dtype=np.int64)
    if pair_i.size:
        nonbonded_distance = np.sqrt(
            np.sum(
                (coordinates[pair_i] - coordinates[pair_j]) ** 2,
                axis=1,
            )
        )
    else:
        nonbonded_distance = np.zeros(0, dtype=np.float64)
    nonbonded_vdw_sum = np.asarray(template["vdw_sum"], dtype=np.float64)
    if materialize_nonbonded_list:
        nonbonded = [
            {
                "atom_i": int(i),
                "atom_j": int(j),
                "distance": float(distance),
                "vdw_sum": float(vdw_sum),
            }
            for i, j, distance, vdw_sum in zip(
                pair_i,
                pair_j,
                nonbonded_distance,
                nonbonded_vdw_sum,
            )
        ]
    else:
        nonbonded = []
    nonbonded_arrays = {
        "atom_i": pair_i,
        "atom_j": pair_j,
        "distance": np.asarray(nonbonded_distance, dtype=np.float64),
        "vdw_sum": nonbonded_vdw_sum,
    }
    reference = {
        "bonds": bond_entries,
        "angles": angle_entries,
        "chiral_centers": chiral_centers,
        "planar_centers": planar_centers,
        "nonbonded": nonbonded,
        "nonbonded_arrays": nonbonded_arrays,
        "elements": [str(element) for element in elements],
        "formal_charges": list(topology["formal_charges"]),
        "topology": topology,
        "rdkit_available": False,
        "rdkit_reference_smiles": None,
    }
    if check_rdkit:
        rdkit_check = _rdkit_reference_smiles(
            coordinates, elements, topology
        )
        reference["rdkit_available"] = bool(rdkit_check["available"])
        reference["rdkit_reference_smiles"] = rdkit_check["smiles"]
        reference["rdkit_reference_error"] = rdkit_check.get("error")
    return reference


def _build_geometry_reference(
    coordinates: np.ndarray,
    elements: Sequence[str],
    topology: Mapping[str, Any] | None,
    *,
    check_rdkit: bool = True,
    nonbonded_template: Mapping[str, Any] | None = None,
    materialize_nonbonded_list: bool = True,
) -> dict[str, Any] | None:
    if topology is None:
        return None
    native = _rust_post_relax_module("post_relax_geometry_arrays")
    if native is not None:
        try:
            coords = np.asarray(coordinates, dtype=np.float64)
            if (
                coords.ndim != 2
                or coords.shape[1] != 3
                or not bool(np.isfinite(coords).all())
            ):
                raise ValueError("unsupported coordinates")
            atom_count = int(coords.shape[0])
            adjacency = topology["adjacency"]
            bonds = topology["bonds"]
            bond_i = np.asarray(
                [int(bond["atom_i"]) for bond in bonds], dtype=np.int64
            )
            bond_j = np.asarray(
                [int(bond["atom_j"]) for bond in bonds], dtype=np.int64
            )
            angle_i_list: list[int] = []
            angle_center_list: list[int] = []
            angle_k_list: list[int] = []
            for center, neighbors in enumerate(adjacency):
                for first_pos in range(len(neighbors)):
                    for second_pos in range(
                        first_pos + 1, len(neighbors)
                    ):
                        angle_i_list.append(
                            int(neighbors[first_pos])
                        )
                        angle_center_list.append(int(center))
                        angle_k_list.append(
                            int(neighbors[second_pos])
                        )
            angle_i = np.asarray(angle_i_list, dtype=np.int64)
            angle_center = np.asarray(
                angle_center_list, dtype=np.int64
            )
            angle_k = np.asarray(angle_k_list, dtype=np.int64)
            chiral_center_list: list[int] = []
            chiral_n0_list: list[int] = []
            chiral_n1_list: list[int] = []
            chiral_n2_list: list[int] = []
            planar_center_list: list[int] = []
            planar_n0_list: list[int] = []
            planar_n1_list: list[int] = []
            planar_n2_list: list[int] = []
            for center in range(atom_count):
                neighbors = adjacency[center]
                if len(neighbors) >= 4:
                    n0, n1, n2 = (int(v) for v in neighbors[:3])
                    chiral_center_list.append(center)
                    chiral_n0_list.append(n0)
                    chiral_n1_list.append(n1)
                    chiral_n2_list.append(n2)
                elif len(neighbors) == 3:
                    n0, n1, n2 = (int(v) for v in neighbors)
                    planar_center_list.append(center)
                    planar_n0_list.append(n0)
                    planar_n1_list.append(n1)
                    planar_n2_list.append(n2)
            template = (
                nonbonded_template
                if isinstance(nonbonded_template, Mapping)
                else _build_nonbonded_pair_template(
                    topology, elements
                )
            )
            nb_i = np.asarray(template["atom_i"], dtype=np.int64)
            nb_j = np.asarray(template["atom_j"], dtype=np.int64)
            nb_vdw_sum = np.asarray(
                template["vdw_sum"], dtype=np.float64
            )
            (
                bond_lengths,
                angle_thetas,
                chiral_volumes,
                planar_volumes,
                nonbonded_distance,
            ) = native.post_relax_geometry_arrays(
                coords,
                bond_i,
                bond_j,
                angle_i,
                angle_center,
                angle_k,
                np.asarray(chiral_center_list, dtype=np.int64),
                np.asarray(chiral_n0_list, dtype=np.int64),
                np.asarray(chiral_n1_list, dtype=np.int64),
                np.asarray(chiral_n2_list, dtype=np.int64),
                np.asarray(planar_center_list, dtype=np.int64),
                np.asarray(planar_n0_list, dtype=np.int64),
                np.asarray(planar_n1_list, dtype=np.int64),
                np.asarray(planar_n2_list, dtype=np.int64),
                nb_i,
                nb_j,
            )
            bond_lengths = np.asarray(
                bond_lengths, dtype=np.float64
            )
            angle_thetas = np.asarray(
                angle_thetas, dtype=np.float64
            )
            chiral_volumes = np.asarray(
                chiral_volumes, dtype=np.float64
            )
            planar_volumes = np.asarray(
                planar_volumes, dtype=np.float64
            )
            nonbonded_distance = np.asarray(
                nonbonded_distance, dtype=np.float64
            )
            bond_entries = []
            for index, bond in enumerate(bonds):
                bond_entries.append(
                    {
                        "atom_i": int(bond["atom_i"]),
                        "atom_j": int(bond["atom_j"]),
                        "order": float(bond["order"]),
                        "aromatic": bool(bond["aromatic"]),
                        "length": float(bond_lengths[index]),
                    }
                )
            angle_entries = []
            for index in range(len(angle_i_list)):
                theta = float(angle_thetas[index])
                if not math.isfinite(theta):
                    continue
                angle_entries.append(
                    {
                        "atom_i": angle_i_list[index],
                        "atom_j": angle_center_list[index],
                        "atom_k": angle_k_list[index],
                        "theta": theta,
                    }
                )
            chiral_centers = []
            for index in range(len(chiral_center_list)):
                volume = float(chiral_volumes[index])
                if abs(volume) > DEFAULT_CHIRAL_VOLUME_MIN_ANGSTROM3:
                    chiral_centers.append(
                        {
                            "center": chiral_center_list[index],
                            "neighbors": [
                                chiral_n0_list[index],
                                chiral_n1_list[index],
                                chiral_n2_list[index],
                            ],
                            "sign": 1 if volume > 0 else -1,
                            "abs_volume": abs(volume),
                        }
                    )
            planar_centers = []
            for index in range(len(planar_center_list)):
                volume = abs(float(planar_volumes[index]))
                if volume <= 0.05:
                    planar_centers.append(
                        {
                            "center": planar_center_list[index],
                            "neighbors": [
                                planar_n0_list[index],
                                planar_n1_list[index],
                                planar_n2_list[index],
                            ],
                            "abs_volume": volume,
                        }
                    )
            if materialize_nonbonded_list:
                nonbonded = [
                    {
                        "atom_i": int(i),
                        "atom_j": int(j),
                        "distance": float(distance),
                        "vdw_sum": float(vdw_sum),
                    }
                    for i, j, distance, vdw_sum in zip(
                        nb_i,
                        nb_j,
                        nonbonded_distance,
                        nb_vdw_sum,
                    )
                ]
            else:
                nonbonded = []
            nonbonded_arrays = {
                "atom_i": nb_i,
                "atom_j": nb_j,
                "distance": nonbonded_distance,
                "vdw_sum": nb_vdw_sum,
            }
            reference = {
                "bonds": bond_entries,
                "angles": angle_entries,
                "chiral_centers": chiral_centers,
                "planar_centers": planar_centers,
                "nonbonded": nonbonded,
                "nonbonded_arrays": nonbonded_arrays,
                "elements": [str(element) for element in elements],
                "formal_charges": list(topology["formal_charges"]),
                "topology": topology,
                "rdkit_available": False,
                "rdkit_reference_smiles": None,
            }
            if check_rdkit:
                rdkit_check = _rdkit_reference_smiles(
                    coords, elements, topology
                )
                reference["rdkit_available"] = bool(
                    rdkit_check["available"]
                )
                reference["rdkit_reference_smiles"] = rdkit_check[
                    "smiles"
                ]
                reference["rdkit_reference_error"] = rdkit_check.get(
                    "error"
                )
            return reference
        except Exception:
            pass
    return _build_geometry_reference_python(
        coordinates,
        elements,
        topology,
        check_rdkit=check_rdkit,
        nonbonded_template=nonbonded_template,
        materialize_nonbonded_list=materialize_nonbonded_list,
    )


def _build_rdkit_mol(
    coordinates: np.ndarray,
    elements: Sequence[str],
    topology: Mapping[str, Any],
) -> Any:
    from rdkit import Chem

    editable = Chem.RWMol()
    conformer = Chem.Conformer(int(coordinates.shape[0]))
    for index, element in enumerate(elements):
        atomic_symbol = str(element).strip()
        if not atomic_symbol:
            raise ValueError(f"empty element at atom {index}")
        atomic_symbol = atomic_symbol[0].upper() + atomic_symbol[1:].lower()
        atom = Chem.Atom(atomic_symbol)
        atom.SetFormalCharge(
            int(topology["formal_charges"][index])
        )
        editable.AddAtom(atom)
        conformer.SetAtomPosition(
            index,
            (
                float(coordinates[index, 0]),
                float(coordinates[index, 1]),
                float(coordinates[index, 2]),
            ),
        )
    editable.AddConformer(conformer, assignId=True)
    for bond in topology["bonds"]:
        i = int(bond["atom_i"])
        j = int(bond["atom_j"])
        order = float(bond["order"])
        aromatic = bool(bond["aromatic"])
        if aromatic or abs(order - 1.5) < 1.0e-6:
            bond_type = Chem.BondType.AROMATIC
        elif abs(order - 1.0) < 1.0e-6:
            bond_type = Chem.BondType.SINGLE
        elif abs(order - 2.0) < 1.0e-6:
            bond_type = Chem.BondType.DOUBLE
        elif abs(order - 3.0) < 1.0e-6:
            bond_type = Chem.BondType.TRIPLE
        else:
            raise ValueError(f"unsupported bond order {order}")
        editable.AddBond(i, j, bond_type)
        if bond_type == Chem.BondType.AROMATIC:
            editable.GetAtomWithIdx(i).SetIsAromatic(True)
            editable.GetAtomWithIdx(j).SetIsAromatic(True)
    mol = editable.GetMol()
    Chem.SanitizeMol(mol)
    return mol


def _rdkit_reference_smiles(
    coordinates: np.ndarray,
    elements: Sequence[str],
    topology: Mapping[str, Any],
) -> dict[str, Any]:
    try:
        from rdkit import Chem
    except Exception as exc:
        return {
            "available": False,
            "smiles": None,
            "error": f"rdkit_unavailable: {type(exc).__name__}",
        }
    try:
        mol = _build_rdkit_mol(coordinates, elements, topology)
        Chem.AssignStereochemistryFrom3D(mol)
        smiles = Chem.MolToSmiles(mol, isomericSmiles=True, canonical=True)
        return {"available": True, "smiles": smiles, "error": None}
    except Exception as exc:
        return {
            "available": False,
            "smiles": None,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _covalent_restraint_energy_gradient(
    coordinates: np.ndarray,
    reference: Mapping[str, Any] | None,
    *,
    bond_k: float = DEFAULT_BOND_RESTRAINT_K,
    angle_k: float = DEFAULT_ANGLE_RESTRAINT_K,
) -> tuple[float, np.ndarray]:
    gradient = np.zeros_like(coordinates, dtype=np.float64)
    if reference is None:
        return 0.0, gradient
    energy = 0.0
    for bond in reference["bonds"]:
        i = int(bond["atom_i"])
        j = int(bond["atom_j"])
        delta = coordinates[i] - coordinates[j]
        distance = float(np.linalg.norm(delta))
        if distance <= 1.0e-12:
            continue
        deviation = distance - float(bond["length"])
        energy += 0.5 * bond_k * deviation * deviation
        coefficient = bond_k * deviation / distance
        gradient[i] += coefficient * delta
        gradient[j] -= coefficient * delta
    for angle in reference["angles"]:
        i = int(angle["atom_i"])
        center = int(angle["atom_j"])
        k = int(angle["atom_k"])
        vec_a = coordinates[i] - coordinates[center]
        vec_b = coordinates[k] - coordinates[center]
        norm_a = float(np.linalg.norm(vec_a))
        norm_b = float(np.linalg.norm(vec_b))
        if norm_a <= 1.0e-12 or norm_b <= 1.0e-12:
            continue
        unit_a = vec_a / norm_a
        unit_b = vec_b / norm_b
        cosine = float(np.dot(unit_a, unit_b))
        cosine = max(-1.0, min(1.0, cosine))
        theta = float(math.acos(cosine))
        sin_theta = float(math.sin(theta))
        if sin_theta <= 1.0e-8:
            continue
        deviation = theta - float(angle["theta"])
        energy += 0.5 * angle_k * deviation * deviation
        d_theta_d_a = -(unit_b - cosine * unit_a) / (
            norm_a * sin_theta
        )
        d_theta_d_b = -(unit_a - cosine * unit_b) / (
            norm_b * sin_theta
        )
        derivative = angle_k * deviation
        gradient[i] += derivative * d_theta_d_a
        gradient[k] += derivative * d_theta_d_b
        gradient[center] -= derivative * (d_theta_d_a + d_theta_d_b)
    if not math.isfinite(energy) or not bool(np.isfinite(gradient).all()):
        raise PostRelaxError("non-finite covalent restraint energy or gradient")
    return float(energy), gradient


def _strict_chemistry_gate_python(
    original_coordinates: Any,
    candidate_coordinates: Any,
    *,
    ligand_elements: Sequence[str],
    ligand_atom_count: int | None = None,
    ligand_bonds: Sequence[Any] | None = None,
    ligand_bond_pairs: Sequence[Sequence[int]] | None = None,
    ligand_topology: Mapping[str, Any] | None = None,
    ligand_formal_charges: Sequence[int] | None = None,
    bond_length_tolerance_angstrom: float = DEFAULT_BOND_LENGTH_TOLERANCE_ANGSTROM,
    bond_angle_tolerance_degrees: float = DEFAULT_BOND_ANGLE_TOLERANCE_DEGREES,
    steric_clash_vdw_scale: float = DEFAULT_STERIC_CLASH_VDW_SCALE,
    check_rdkit: bool = True,
    reference: Mapping[str, Any] | None = None,
    bond_pairs: Sequence[Any] | None = None,
    bonds: Sequence[Any] | None = None,
    topology: Mapping[str, Any] | None = None,
    formal_charges: Sequence[int] | None = None,
) -> dict[str, Any]:
    """Strict covalent geometry/chirality/steric chemistry gate.

    Compares a candidate pose to the original pose and optional bond topology.
    Pure NumPy guards enforce bond lengths, bond angles, tetrahedral chirality
    and planarity, and nonbonded steric clashes; when RDKit is importable a
    topology/sanitization/isomeric-SMILES stereochemistry check is also run.
    """

    original = np.asarray(original_coordinates, dtype=np.float64)
    candidate = np.asarray(candidate_coordinates, dtype=np.float64)
    if original.ndim == 3 and original.shape[0] == 1:
        original = original[0]
    if candidate.ndim == 3 and candidate.shape[0] == 1:
        candidate = candidate[0]
    if original.ndim != 2 or original.shape[1] != 3:
        return {
            "ok": False,
            "reason": "invalid_original_shape",
            "rdkit_checked": False,
        }
    if candidate.shape != original.shape:
        return {
            "ok": False,
            "reason": "candidate_shape_mismatch",
            "rdkit_checked": False,
        }
    if not bool(np.isfinite(original).all()) or not bool(
        np.isfinite(candidate).all()
    ):
        return {
            "ok": False,
            "reason": "non_finite_coordinates",
            "rdkit_checked": False,
        }
    atom_count = (
        int(ligand_atom_count)
        if ligand_atom_count is not None
        else int(original.shape[0])
    )
    if atom_count != int(original.shape[0]) or len(ligand_elements) != atom_count:
        return {
            "ok": False,
            "reason": "topology_atom_count_mismatch",
            "rdkit_checked": False,
        }
    if reference is None:
        if ligand_bonds is None and bonds is not None:
            ligand_bonds = bonds
        if ligand_bond_pairs is None and bond_pairs is not None:
            ligand_bond_pairs = bond_pairs
        if ligand_topology is None and topology is not None:
            ligand_topology = topology
        if ligand_formal_charges is None and formal_charges is not None:
            ligand_formal_charges = formal_charges
        topology = normalize_ligand_topology(
            atom_count,
            ligand_elements,
            ligand_bonds=ligand_bonds,
            ligand_bond_pairs=ligand_bond_pairs,
            ligand_topology=ligand_topology,
            ligand_formal_charges=ligand_formal_charges,
        )
        if topology is None:
            return {
                "ok": True,
                "reason": "no_topology_provided",
                "topology_available": False,
                "rdkit_checked": False,
            }
        reference = _build_geometry_reference(
            original,
            ligand_elements,
            topology,
            check_rdkit=bool(check_rdkit),
        )
    if reference is None:
        return {
            "ok": True,
            "reason": "no_topology_provided",
            "topology_available": False,
            "rdkit_checked": False,
        }
    max_bond_deviation = 0.0
    for bond in reference["bonds"]:
        i = int(bond["atom_i"])
        j = int(bond["atom_j"])
        distance = float(np.linalg.norm(candidate[i] - candidate[j]))
        deviation = abs(distance - float(bond["length"]))
        max_bond_deviation = max(max_bond_deviation, deviation)
        allowed = max(
            float(bond_length_tolerance_angstrom),
            0.01 * float(bond["length"]),
        )
        if deviation > allowed:
            return {
                "ok": False,
                "reason": "bond_length_violation",
                "max_bond_deviation_angstrom": float(max_bond_deviation),
                "max_bond_angle_deviation_degrees": None,
                "rdkit_checked": False,
            }
    angle_tolerance_rad = math.radians(float(bond_angle_tolerance_degrees))
    max_angle_deviation_degrees = 0.0
    for angle in reference["angles"]:
        i = int(angle["atom_i"])
        center = int(angle["atom_j"])
        k = int(angle["atom_k"])
        vec_a = candidate[i] - candidate[center]
        vec_b = candidate[k] - candidate[center]
        norm_a = float(np.linalg.norm(vec_a))
        norm_b = float(np.linalg.norm(vec_b))
        if norm_a <= 1.0e-12 or norm_b <= 1.0e-12:
            return {
                "ok": False,
                "reason": "degenerate_bond_angle",
                "max_bond_deviation_angstrom": float(max_bond_deviation),
                "max_bond_angle_deviation_degrees": None,
                "rdkit_checked": False,
            }
        cosine = float(
            np.dot(vec_a, vec_b) / (norm_a * norm_b)
        )
        cosine = max(-1.0, min(1.0, cosine))
        theta = float(math.acos(cosine))
        deviation = abs(theta - float(angle["theta"]))
        max_angle_deviation_degrees = max(
            max_angle_deviation_degrees, math.degrees(deviation)
        )
        allowed = max(angle_tolerance_rad, 0.01 * float(angle["theta"]))
        if deviation > allowed:
            return {
                "ok": False,
                "reason": "bond_angle_violation",
                "max_bond_deviation_angstrom": float(max_bond_deviation),
                "max_bond_angle_deviation_degrees": float(
                    max_angle_deviation_degrees
                ),
                "rdkit_checked": False,
            }
    for center in reference["chiral_centers"]:
        center_index = int(center["center"])
        n0, n1, n2 = (int(v) for v in center["neighbors"])
        matrix = np.vstack(
            (
                candidate[n0] - candidate[center_index],
                candidate[n1] - candidate[center_index],
                candidate[n2] - candidate[center_index],
            )
        )
        volume = float(np.linalg.det(matrix))
        sign = 1 if volume > 0 else (-1 if volume < 0 else 0)
        if (
            sign != int(center["sign"])
            or abs(volume)
            < 0.25 * float(center["abs_volume"])
        ):
            return {
                "ok": False,
                "reason": "chirality_violation",
                "max_bond_deviation_angstrom": float(max_bond_deviation),
                "max_bond_angle_deviation_degrees": float(
                    max_angle_deviation_degrees
                ),
                "rdkit_checked": False,
            }
    for center in reference["planar_centers"]:
        center_index = int(center["center"])
        n0, n1, n2 = (int(v) for v in center["neighbors"])
        matrix = np.vstack(
            (
                candidate[n0] - candidate[center_index],
                candidate[n1] - candidate[center_index],
                candidate[n2] - candidate[center_index],
            )
        )
        volume = abs(float(np.linalg.det(matrix)))
        allowed_volume = max(
            0.20, 2.0 * float(center["abs_volume"]) + 0.05
        )
        if volume > allowed_volume:
            return {
                "ok": False,
                "reason": "planarity_violation",
                "max_bond_deviation_angstrom": float(max_bond_deviation),
                "max_bond_angle_deviation_degrees": float(
                    max_angle_deviation_degrees
                ),
                "rdkit_checked": False,
            }
    # Steric-clash check: reject new violations and meaningful worsening of
    # pre-existing sub-threshold contacts.  Poses that already contain a
    # borderline contact (common for H-H 1-4 pairs) must not make the gate
    # reject an identical or geometry-preserving coordinate set; a small
    # relative tolerance (5% of vdw_sum) is allowed for pre-existing contacts,
    # while any pair that was above threshold is held to the strict threshold.
    nonbonded_arrays = reference.get("nonbonded_arrays")
    scale = float(steric_clash_vdw_scale)
    if isinstance(nonbonded_arrays, Mapping):
        pair_i = np.asarray(nonbonded_arrays["atom_i"], dtype=np.int64)
        pair_j = np.asarray(nonbonded_arrays["atom_j"], dtype=np.int64)
        original_distance = np.asarray(
            nonbonded_arrays["distance"], dtype=np.float64
        )
        vdw_sum = np.asarray(nonbonded_arrays["vdw_sum"], dtype=np.float64)
        if pair_i.size:
            ci = candidate[pair_i]
            cj = candidate[pair_j]
            distance = np.sqrt(
                np.sum((ci - cj) * (ci - cj), axis=1)
            )
            threshold = scale * vdw_sum
            relative_floor = original_distance - 0.05 * vdw_sum
            floor = np.where(
                original_distance >= threshold,
                threshold,
                np.minimum(threshold, relative_floor),
            )
            if bool(np.any(distance < floor)):
                return {
                    "ok": False,
                    "reason": "steric_clash_violation",
                    "max_bond_deviation_angstrom": float(
                        max_bond_deviation
                    ),
                    "max_bond_angle_deviation_degrees": float(
                        max_angle_deviation_degrees
                    ),
                    "rdkit_checked": False,
                }
    else:
        for pair in reference["nonbonded"]:
            i = int(pair["atom_i"])
            j = int(pair["atom_j"])
            distance = float(np.linalg.norm(candidate[i] - candidate[j]))
            vdw_sum_value = float(pair["vdw_sum"])
            threshold = scale * vdw_sum_value
            original_distance_value = float(
                pair.get("distance", threshold + 1.0)
            )
            if original_distance_value >= threshold:
                floor = threshold
            else:
                floor = min(
                    threshold,
                    original_distance_value - 0.05 * vdw_sum_value,
                )
            if distance < floor:
                return {
                    "ok": False,
                    "reason": "steric_clash_violation",
                    "max_bond_deviation_angstrom": float(
                        max_bond_deviation
                    ),
                    "max_bond_angle_deviation_degrees": float(
                        max_angle_deviation_degrees
                    ),
                    "rdkit_checked": False,
                }
    rdkit_checked = False
    if check_rdkit and reference.get("rdkit_available"):
        rdkit_checked = True
        candidate_rdkit = _rdkit_reference_smiles(
            candidate, ligand_elements, reference["topology"]
        )
        if not candidate_rdkit["available"]:
            return {
                "ok": False,
                "reason": "rdkit_candidate_sanitization_failed",
                "rdkit_error": candidate_rdkit.get("error"),
                "max_bond_deviation_angstrom": float(max_bond_deviation),
                "max_bond_angle_deviation_degrees": float(
                    max_angle_deviation_degrees
                ),
                "rdkit_checked": True,
            }
        if candidate_rdkit["smiles"] != reference["rdkit_reference_smiles"]:
            return {
                "ok": False,
                "reason": "rdkit_stereochemistry_or_topology_changed",
                "max_bond_deviation_angstrom": float(max_bond_deviation),
                "max_bond_angle_deviation_degrees": float(
                    max_angle_deviation_degrees
                ),
                "rdkit_checked": True,
            }
    return {
        "ok": True,
        "reason": None,
        "topology_available": True,
        "max_bond_deviation_angstrom": float(max_bond_deviation),
        "max_bond_angle_deviation_degrees": float(
            max_angle_deviation_degrees
        ),
        "rdkit_checked": bool(rdkit_checked),
        "schema_id": POST_RELAX_CHEMISTRY_GATE_SCHEMA_ID,
    }


def _gate_arrays_from_reference(
    reference: Mapping[str, Any],
) -> tuple[np.ndarray, ...]:
    bonds = list(reference.get("bonds") or [])
    angles = list(reference.get("angles") or [])
    chiral = list(reference.get("chiral_centers") or [])
    planar = list(reference.get("planar_centers") or [])
    nonbonded = reference.get("nonbonded_arrays")
    if not isinstance(nonbonded, Mapping):
        raise ValueError("nonbonded arrays unavailable")
    return (
        np.asarray([int(b["atom_i"]) for b in bonds], dtype=np.int64),
        np.asarray([int(b["atom_j"]) for b in bonds], dtype=np.int64),
        np.asarray(
            [float(b["length"]) for b in bonds], dtype=np.float64
        ),
        np.asarray([int(a["atom_i"]) for a in angles], dtype=np.int64),
        np.asarray([int(a["atom_j"]) for a in angles], dtype=np.int64),
        np.asarray([int(a["atom_k"]) for a in angles], dtype=np.int64),
        np.asarray([float(a["theta"]) for a in angles], dtype=np.float64),
        np.asarray(
            [int(c["center"]) for c in chiral], dtype=np.int64
        ),
        np.asarray(
            [int(c["neighbors"][0]) for c in chiral],
            dtype=np.int64,
        ),
        np.asarray(
            [int(c["neighbors"][1]) for c in chiral],
            dtype=np.int64,
        ),
        np.asarray(
            [int(c["neighbors"][2]) for c in chiral],
            dtype=np.int64,
        ),
        np.asarray(
            [int(c["sign"]) for c in chiral], dtype=np.int64
        ),
        np.asarray(
            [float(c["abs_volume"]) for c in chiral],
            dtype=np.float64,
        ),
        np.asarray(
            [int(c["center"]) for c in planar], dtype=np.int64
        ),
        np.asarray(
            [int(c["neighbors"][0]) for c in planar],
            dtype=np.int64,
        ),
        np.asarray(
            [int(c["neighbors"][1]) for c in planar],
            dtype=np.int64,
        ),
        np.asarray(
            [int(c["neighbors"][2]) for c in planar],
            dtype=np.int64,
        ),
        np.asarray(
            [float(c["abs_volume"]) for c in planar],
            dtype=np.float64,
        ),
        np.asarray(nonbonded["atom_i"], dtype=np.int64),
        np.asarray(nonbonded["atom_j"], dtype=np.int64),
        np.asarray(nonbonded["distance"], dtype=np.float64),
        np.asarray(nonbonded["vdw_sum"], dtype=np.float64),
    )


def _strict_chemistry_gate_native(
    native: Any,
    original_coordinates: Any,
    candidate_coordinates: Any,
    *,
    ligand_elements: Sequence[str],
    ligand_atom_count: int | None = None,
    ligand_bonds: Sequence[Any] | None = None,
    ligand_bond_pairs: Sequence[Sequence[int]] | None = None,
    ligand_topology: Mapping[str, Any] | None = None,
    ligand_formal_charges: Sequence[int] | None = None,
    bond_length_tolerance_angstrom: float = DEFAULT_BOND_LENGTH_TOLERANCE_ANGSTROM,
    bond_angle_tolerance_degrees: float = DEFAULT_BOND_ANGLE_TOLERANCE_DEGREES,
    steric_clash_vdw_scale: float = DEFAULT_STERIC_CLASH_VDW_SCALE,
    check_rdkit: bool = True,
    reference: Mapping[str, Any] | None = None,
    bond_pairs: Sequence[Any] | None = None,
    bonds: Sequence[Any] | None = None,
    topology: Mapping[str, Any] | None = None,
    formal_charges: Sequence[int] | None = None,
) -> dict[str, Any]:
    original = np.asarray(original_coordinates, dtype=np.float64)
    candidate = np.asarray(candidate_coordinates, dtype=np.float64)
    if original.ndim == 3 and original.shape[0] == 1:
        original = original[0]
    if candidate.ndim == 3 and candidate.shape[0] == 1:
        candidate = candidate[0]
    if original.ndim != 2 or original.shape[1] != 3:
        return {
            "ok": False,
            "reason": "invalid_original_shape",
            "rdkit_checked": False,
        }
    if candidate.shape != original.shape:
        return {
            "ok": False,
            "reason": "candidate_shape_mismatch",
            "rdkit_checked": False,
        }
    if not bool(np.isfinite(original).all()) or not bool(
        np.isfinite(candidate).all()
    ):
        return {
            "ok": False,
            "reason": "non_finite_coordinates",
            "rdkit_checked": False,
        }
    atom_count = (
        int(ligand_atom_count)
        if ligand_atom_count is not None
        else int(original.shape[0])
    )
    if atom_count != int(original.shape[0]) or len(ligand_elements) != atom_count:
        return {
            "ok": False,
            "reason": "topology_atom_count_mismatch",
            "rdkit_checked": False,
        }
    if reference is None:
        if ligand_bonds is None and bonds is not None:
            ligand_bonds = bonds
        if ligand_bond_pairs is None and bond_pairs is not None:
            ligand_bond_pairs = bond_pairs
        if ligand_topology is None and topology is not None:
            ligand_topology = topology
        if ligand_formal_charges is None and formal_charges is not None:
            ligand_formal_charges = formal_charges
        topology = normalize_ligand_topology(
            atom_count,
            ligand_elements,
            ligand_bonds=ligand_bonds,
            ligand_bond_pairs=ligand_bond_pairs,
            ligand_topology=ligand_topology,
            ligand_formal_charges=ligand_formal_charges,
        )
        if topology is None:
            return {
                "ok": True,
                "reason": "no_topology_provided",
                "topology_available": False,
                "rdkit_checked": False,
            }
        reference = _build_geometry_reference(
            original,
            ligand_elements,
            topology,
            check_rdkit=bool(check_rdkit),
        )
    if reference is None:
        return {
            "ok": True,
            "reason": "no_topology_provided",
            "topology_available": False,
            "rdkit_checked": False,
        }
    arrays = _gate_arrays_from_reference(reference)
    (
        code,
        max_bond_deviation,
        max_angle_deviation_degrees,
    ) = native.post_relax_strict_gate(
        candidate,
        *arrays,
        float(bond_length_tolerance_angstrom),
        float(bond_angle_tolerance_degrees),
        float(steric_clash_vdw_scale),
    )
    if code != "ok":
        return {
            "ok": False,
            "reason": str(code),
            "max_bond_deviation_angstrom": float(
                max_bond_deviation
            ),
            "max_bond_angle_deviation_degrees": (
                None
                if not math.isfinite(float(max_angle_deviation_degrees))
                else float(max_angle_deviation_degrees)
            ),
            "rdkit_checked": False,
        }
    rdkit_checked = False
    if check_rdkit and reference.get("rdkit_available"):
        rdkit_checked = True
        candidate_rdkit = _rdkit_reference_smiles(
            candidate, ligand_elements, reference["topology"]
        )
        if not candidate_rdkit["available"]:
            return {
                "ok": False,
                "reason": "rdkit_candidate_sanitization_failed",
                "rdkit_error": candidate_rdkit.get("error"),
                "max_bond_deviation_angstrom": float(
                    max_bond_deviation
                ),
                "max_bond_angle_deviation_degrees": float(
                    max_angle_deviation_degrees
                ),
                "rdkit_checked": True,
            }
        if (
            candidate_rdkit["smiles"]
            != reference["rdkit_reference_smiles"]
        ):
            return {
                "ok": False,
                "reason": "rdkit_stereochemistry_or_topology_changed",
                "max_bond_deviation_angstrom": float(
                    max_bond_deviation
                ),
                "max_bond_angle_deviation_degrees": float(
                    max_angle_deviation_degrees
                ),
                "rdkit_checked": True,
            }
    return {
        "ok": True,
        "reason": None,
        "topology_available": True,
        "max_bond_deviation_angstrom": float(max_bond_deviation),
        "max_bond_angle_deviation_degrees": float(
            max_angle_deviation_degrees
        ),
        "rdkit_checked": bool(rdkit_checked),
        "schema_id": POST_RELAX_CHEMISTRY_GATE_SCHEMA_ID,
    }


def strict_chemistry_gate(
    original_coordinates: Any,
    candidate_coordinates: Any,
    *,
    ligand_elements: Sequence[str],
    ligand_atom_count: int | None = None,
    ligand_bonds: Sequence[Any] | None = None,
    ligand_bond_pairs: Sequence[Sequence[int]] | None = None,
    ligand_topology: Mapping[str, Any] | None = None,
    ligand_formal_charges: Sequence[int] | None = None,
    bond_length_tolerance_angstrom: float = DEFAULT_BOND_LENGTH_TOLERANCE_ANGSTROM,
    bond_angle_tolerance_degrees: float = DEFAULT_BOND_ANGLE_TOLERANCE_DEGREES,
    steric_clash_vdw_scale: float = DEFAULT_STERIC_CLASH_VDW_SCALE,
    check_rdkit: bool = True,
    reference: Mapping[str, Any] | None = None,
    bond_pairs: Sequence[Any] | None = None,
    bonds: Sequence[Any] | None = None,
    topology: Mapping[str, Any] | None = None,
    formal_charges: Sequence[int] | None = None,
) -> dict[str, Any]:
    native = _rust_post_relax_module("post_relax_strict_gate")
    if native is not None:
        try:
            return _strict_chemistry_gate_native(
                native,
                original_coordinates,
                candidate_coordinates,
                ligand_elements=ligand_elements,
                ligand_atom_count=ligand_atom_count,
                ligand_bonds=ligand_bonds,
                ligand_bond_pairs=ligand_bond_pairs,
                ligand_topology=ligand_topology,
                ligand_formal_charges=ligand_formal_charges,
                bond_length_tolerance_angstrom=(
                    bond_length_tolerance_angstrom
                ),
                bond_angle_tolerance_degrees=(
                    bond_angle_tolerance_degrees
                ),
                steric_clash_vdw_scale=steric_clash_vdw_scale,
                check_rdkit=check_rdkit,
                reference=reference,
                bond_pairs=bond_pairs,
                bonds=bonds,
                topology=topology,
                formal_charges=formal_charges,
            )
        except Exception:
            pass
    return _strict_chemistry_gate_python(
        original_coordinates,
        candidate_coordinates,
        ligand_elements=ligand_elements,
        ligand_atom_count=ligand_atom_count,
        ligand_bonds=ligand_bonds,
        ligand_bond_pairs=ligand_bond_pairs,
        ligand_topology=ligand_topology,
        ligand_formal_charges=ligand_formal_charges,
        bond_length_tolerance_angstrom=bond_length_tolerance_angstrom,
        bond_angle_tolerance_degrees=bond_angle_tolerance_degrees,
        steric_clash_vdw_scale=steric_clash_vdw_scale,
        check_rdkit=check_rdkit,
        reference=reference,
        bond_pairs=bond_pairs,
        bonds=bonds,
        topology=topology,
        formal_charges=formal_charges,
    )


# Compatibility/explicit alias.
validate_chemistry_preserved = strict_chemistry_gate


def _evaluate_pose_objective(
    coordinates: np.ndarray,
    *,
    reference_geometry: Mapping[str, Any] | None,
    charge_array: np.ndarray,
    ligand_radii: np.ndarray,
    receptor_coords: np.ndarray | None,
    receptor_radii: np.ndarray | None,
    scorer_and_grad: Callable[[np.ndarray], tuple[float, np.ndarray]] | None,
    gb_weight: float,
    bond_restraint_k: float,
    angle_restraint_k: float,
) -> dict[str, Any]:
    proxy = evaluate_post_relax_proxy(
        coordinates,
        ligand_charges=charge_array,
        ligand_radii=ligand_radii,
        receptor_coordinates=receptor_coords,
        receptor_radii=receptor_radii,
        scorer_and_grad=scorer_and_grad,
        gb_weight=gb_weight,
    )
    if reference_geometry is None:
        return proxy
    restraint_energy, restraint_gradient = (
        _covalent_restraint_energy_gradient(
            coordinates,
            reference_geometry,
            bond_k=bond_restraint_k,
            angle_k=angle_restraint_k,
        )
    )
    total_gradient = np.ascontiguousarray(
        np.asarray(proxy["gradient"], dtype=np.float64) + restraint_gradient,
        dtype=np.float64,
    )
    total_energy = float(proxy["energy"]) + float(restraint_energy)
    if not math.isfinite(total_energy) or not bool(
        np.isfinite(total_gradient).all()
    ):
        raise PostRelaxError("non-finite restrained proxy energy or gradient")
    return {
        **proxy,
        "energy": total_energy,
        "gradient": total_gradient,
        "proxy_energy": float(proxy["energy"]),
        "restraint_energy": float(restraint_energy),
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


def _edge_in_cycle(adjacency: Sequence[Sequence[int]], i: int, j: int) -> bool:
    """Return True when undirected edge (i, j) lies on at least one cycle."""

    visited = {int(i)}
    stack = [int(nb) for nb in adjacency[i] if int(nb) != int(j)]
    while stack:
        node = stack.pop()
        if node == int(j):
            return True
        if node in visited:
            continue
        visited.add(node)
        for nb in adjacency[node]:
            nb_int = int(nb)
            if (node == int(i) and nb_int == int(j)) or (
                node == int(j) and nb_int == int(i)
            ):
                continue
            if nb_int not in visited:
                stack.append(nb_int)
    return False


def _component_without_edge(
    adjacency: Sequence[Sequence[int]],
    root: int,
    blocked_i: int,
    blocked_j: int,
) -> list[int]:
    seen = {int(root)}
    stack = [int(root)]
    while stack:
        node = stack.pop()
        for nb in adjacency[node]:
            nb_int = int(nb)
            if (node == blocked_i and nb_int == blocked_j) or (
                node == blocked_j and nb_int == blocked_i
            ):
                continue
            if nb_int not in seen:
                seen.add(nb_int)
                stack.append(nb_int)
    return sorted(seen)


def detect_rotatable_bonds_for_relaxation(
    topology: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """Perceive acyclic heavy-atom rotatable single bonds from normalized topology.

    Follows the flagship torsion-tree rules: excludes ring/cycle bonds,
    non-single/aromatic bonds, terminal bonds where either endpoint has fewer
    than two heavy neighbours, linear sp bonds adjacent to triple bonds, and
    planar resonant amide/thioamide/urea/carbamate C(=O/S)-N bonds.  Each
    returned entry also carries the deterministic moving-side atom list used
    for rigid-subtree torsion rotation.
    """

    if not isinstance(topology, Mapping):
        return []
    atom_count = int(topology.get("atom_count", 0))
    elements = [str(element).strip().upper() for element in topology.get("elements", [])]
    if atom_count <= 0 or len(elements) != atom_count:
        return []
    heavy = [symbol not in {"H", "D", ""} for symbol in elements]
    adjacency = [
        [int(nb) for nb in neighbors]
        for neighbors in topology.get("adjacency", [])
    ]
    if len(adjacency) != atom_count:
        return []
    bond_map: dict[tuple[int, int], dict[str, Any]] = {}
    raw_bonds: list[tuple[int, int]] = []
    for bond in topology.get("bonds", []):
        i = int(bond["atom_i"])
        j = int(bond["atom_j"])
        key = (min(i, j), max(i, j))
        bond_map[key] = bond
        raw_bonds.append(key)
    heavy_degree = [
        sum(1 for nb in adjacency[i] if heavy[nb]) for i in range(atom_count)
    ]

    def bond_order(u: int, v: int) -> float:
        entry = bond_map.get((min(u, v), max(u, v)))
        if entry is None:
            return 0.0
        return float(entry.get("order", 0.0))

    def is_linear_sp_bond(a: int, b: int) -> bool:
        for endpoint in (a, b):
            for nb in adjacency[endpoint]:
                if bond_order(endpoint, nb) >= 2.5:
                    return True
        return False

    def is_planar_amide_like(a: int, b: int) -> bool:
        symbols = {elements[a], elements[b]}
        if symbols != {"C", "N"}:
            return False
        carbon = a if elements[a] == "C" else b
        nitrogen = b if carbon == a else a
        if len(adjacency[nitrogen]) >= 4:
            return False
        for nb in adjacency[carbon]:
            if nb == nitrogen:
                continue
            if elements[nb] in {"O", "S"} and bond_order(carbon, nb) >= 1.5:
                return True
        return False

    rotatable: list[dict[str, Any]] = []
    for key in sorted(set(raw_bonds)):
        i, j = key
        entry = bond_map[key]
        if _edge_in_cycle(adjacency, i, j):
            continue
        if bool(entry.get("aromatic", False)):
            continue
        if not math.isclose(
            float(entry.get("order", 0.0)),
            1.0,
            rel_tol=0.0,
            abs_tol=1.0e-6,
        ):
            continue
        if not heavy[i] or not heavy[j]:
            continue
        if heavy_degree[i] < 2 or heavy_degree[j] < 2:
            continue
        if is_linear_sp_bond(i, j):
            continue
        if is_planar_amide_like(i, j):
            continue
        component_j = _component_without_edge(adjacency, j, i, j)
        component_i = _component_without_edge(adjacency, i, i, j)
        if len(component_j) <= len(component_i):
            moving = component_j
        else:
            moving = component_i
        moving_atoms = tuple(
            sorted(atom for atom in moving if atom not in {i, j})
        )
        if not moving_atoms:
            continue
        rotatable.append(
            {
                "atom_i": int(i),
                "atom_j": int(j),
                "moving_atoms": moving_atoms,
                "moving_atom_count": len(moving_atoms),
            }
        )
    return rotatable


def _rotation_matrix_axis_angle(
    axis: Sequence[float], angle: float
) -> np.ndarray:
    if abs(float(angle)) <= 1.0e-15:
        return np.eye(3, dtype=np.float64)
    cosine = math.cos(angle)
    sine = math.sin(angle)
    one_minus = 1.0 - cosine
    x, y, z = float(axis[0]), float(axis[1]), float(axis[2])
    return np.array(
        [
            [
                cosine + one_minus * x * x,
                one_minus * x * y - sine * z,
                one_minus * x * z + sine * y,
            ],
            [
                one_minus * x * y + sine * z,
                cosine + one_minus * y * y,
                one_minus * y * z - sine * x,
            ],
            [
                one_minus * x * z - sine * y,
                one_minus * y * z + sine * x,
                cosine + one_minus * z * z,
            ],
        ],
        dtype=np.float64,
    )


def _rotation_matrix_from_vector(vector: Sequence[float]) -> np.ndarray:
    omega = np.asarray(vector, dtype=np.float64)
    angle = float(np.sqrt(np.sum(omega * omega)))
    if angle <= 1.0e-15:
        return np.eye(3, dtype=np.float64)
    return _rotation_matrix_axis_angle(omega / angle, angle)


def _rotate_points_about_axis(
    points: np.ndarray,
    origin: np.ndarray,
    axis: np.ndarray,
    angle: float,
) -> np.ndarray:
    """Rotate row vectors ``points`` about a unit axis through ``origin``."""

    relative = points - origin
    cosine = math.cos(angle)
    sine = math.sin(angle)
    return (
        origin
        + relative * cosine
        + np.cross(axis, relative) * sine
        + np.outer(relative @ axis, axis) * (1.0 - cosine)
    )


def _moving_indices(spec: Mapping[str, Any]) -> np.ndarray:
    cached = spec.get("moving_indices")
    if isinstance(cached, np.ndarray):
        return cached
    return np.asarray(spec["moving_atoms"], dtype=np.intp)


def _build_torsion_batch(
    rotatable_specs: Sequence[Mapping[str, Any]],
    atom_count: int,
) -> dict[str, Any] | None:
    if not rotatable_specs:
        return None
    max_moving = max(
        int(len(spec["moving_atoms"])) for spec in rotatable_specs
    )
    if max_moving <= 0:
        return None
    count = len(rotatable_specs)
    moving_indices = np.full(
        (count, max_moving), int(atom_count), dtype=np.intp
    )
    moving_mask = np.zeros((count, max_moving), dtype=np.float64)
    atom_i = np.empty(count, dtype=np.intp)
    atom_j = np.empty(count, dtype=np.intp)
    for index, spec in enumerate(rotatable_specs):
        moving = _moving_indices(spec)
        length = int(moving.size)
        moving_indices[index, :length] = moving
        moving_mask[index, :length] = 1.0
        atom_i[index] = int(spec["atom_i"])
        atom_j[index] = int(spec["atom_j"])
    return {
        "moving_indices": moving_indices,
        "moving_mask": moving_mask,
        "atom_i": atom_i,
        "atom_j": atom_j,
    }


def _project_gradient_to_internal_coordinates(
    coordinates: np.ndarray,
    gradient: np.ndarray,
    rotatable_specs: Sequence[Mapping[str, Any]],
    *,
    torsion_batch: Mapping[str, Any] | None = None,
) -> tuple[np.ndarray, np.ndarray, float, list[float]]:
    """Project a Cartesian energy gradient onto rigid-body + torsion DOFs.

    Returns ``(q_gradient, pivot, rotation_lever_scale, torsion_lever_scales)``
    where all generalized steps are expressed in Angstrom-equivalent units so
    that translation, rotation and torsion components can be combined and
    normalized deterministically.
    """

    atom_count = int(coordinates.shape[0])
    if atom_count == 0:
        return (
            np.zeros(6 + len(rotatable_specs), dtype=np.float64),
            np.zeros(3, dtype=np.float64),
            1.0,
            [1.0] * len(rotatable_specs),
        )
    pivot = coordinates.mean(axis=0)
    relative = coordinates - pivot
    g_translation = gradient.sum(axis=0)
    g_rotation = np.sum(np.cross(relative, gradient), axis=0)
    rot_rms = float(np.sqrt(np.mean(np.sum(relative * relative, axis=1))))
    rotation_lever = max(rot_rms, 0.5)
    parts: list[np.ndarray] = [
        np.asarray(g_translation, dtype=np.float64),
        np.asarray(g_rotation, dtype=np.float64) / rotation_lever,
    ]
    if torsion_batch is not None and rotatable_specs:
        moving_indices = torsion_batch["moving_indices"]
        moving_mask = torsion_batch["moving_mask"]
        atom_i_array = torsion_batch["atom_i"]
        atom_j_array = torsion_batch["atom_j"]
        extended_coordinates = np.empty(
            (atom_count + 1, 3), dtype=np.float64
        )
        extended_coordinates[:atom_count] = coordinates
        extended_coordinates[atom_count] = 0.0
        extended_gradient = np.empty((atom_count + 1, 3), dtype=np.float64)
        extended_gradient[:atom_count] = gradient
        extended_gradient[atom_count] = 0.0
        axis_vectors = (
            coordinates[atom_j_array] - coordinates[atom_i_array]
        )
        axis_norms = np.sqrt(np.sum(axis_vectors * axis_vectors, axis=1))
        safe_norms = np.where(axis_norms > 1.0e-12, axis_norms, 1.0)
        axes = axis_vectors / safe_norms[:, None]
        relative = (
            extended_coordinates[moving_indices]
            - coordinates[atom_i_array][:, None, :]
        )
        relative = relative * moving_mask[:, :, None]
        along = np.sum(relative * axes[:, None, :], axis=2)
        perpendicular = (
            relative - along[:, :, None] * axes[:, None, :]
        )
        squared_perpendicular = np.sum(
            perpendicular * perpendicular, axis=2
        )
        counts = moving_mask.sum(axis=1)
        valid = (axis_norms > 1.0e-12) & (counts > 0.0)
        levers = np.sqrt(
            np.sum(squared_perpendicular, axis=1)
            / np.maximum(counts, 1.0)
        )
        levers = np.where(valid, np.maximum(levers, 0.5), 1.0)
        velocity = np.cross(axes[:, None, :], relative)
        g_torsions = np.sum(
            extended_gradient[moving_indices]
            * velocity
            * moving_mask[:, :, None],
            axis=(1, 2),
        )
        g_torsions = np.where(valid, g_torsions / levers, 0.0)
        torsion_levers = [float(value) for value in levers]
        parts.append(np.asarray(g_torsions, dtype=np.float64))
    else:
        torsion_levers = []
        for spec in rotatable_specs:
            atom_i = int(spec["atom_i"])
            atom_j = int(spec["atom_j"])
            moving = _moving_indices(spec)
            axis_vector = coordinates[atom_j] - coordinates[atom_i]
            axis_norm = float(np.linalg.norm(axis_vector))
            if axis_norm <= 1.0e-12 or moving.size == 0:
                torsion_levers.append(1.0)
                parts.append(np.zeros(1, dtype=np.float64))
                continue
            axis = axis_vector / axis_norm
            relative_moving = coordinates[moving] - coordinates[atom_i]
            perpendicular = relative_moving - np.outer(
                relative_moving @ axis, axis
            )
            lever = float(
                np.sqrt(
                    np.mean(np.sum(perpendicular * perpendicular, axis=1))
                )
            )
            lever = max(lever, 0.5)
            torsion_levers.append(lever)
            velocity = np.cross(axis, relative_moving)
            g_torsion = float(np.sum(gradient[moving] * velocity))
            parts.append(np.array([g_torsion / lever], dtype=np.float64))
    projected = np.concatenate(parts).astype(np.float64, copy=False)
    return projected, pivot, rotation_lever, torsion_levers


def _apply_internal_coordinate_step_python(
    coordinates: np.ndarray,
    direction: np.ndarray,
    step_scale: float,
    *,
    pivot: np.ndarray,
    rotation_lever: float,
    torsion_levers: Sequence[float],
    rotatable_specs: Sequence[Mapping[str, Any]],
) -> np.ndarray:
    """Apply one rigid-body + torsion update preserving covalent geometry."""

    q_step = np.asarray(direction, dtype=np.float64) * float(step_scale)
    translation = q_step[:3]
    rotation_vector = q_step[3:6] / max(float(rotation_lever), 1.0e-12)
    if float(np.sqrt(np.sum(rotation_vector * rotation_vector))) > 1.0e-15:
        rotation_matrix = _rotation_matrix_from_vector(rotation_vector)
        updated = (coordinates - pivot) @ rotation_matrix.T + pivot
    else:
        updated = coordinates.copy()
    if bool((translation != 0.0).any()):
        updated = updated + translation
    for index, spec in enumerate(rotatable_specs):
        angle = float(q_step[6 + index]) / max(
            float(torsion_levers[index]), 1.0e-12
        )
        if abs(angle) <= 1.0e-15:
            continue
        atom_i = int(spec["atom_i"])
        atom_j = int(spec["atom_j"])
        moving = _moving_indices(spec)
        if moving.size == 0:
            continue
        axis_vector = updated[atom_j] - updated[atom_i]
        axis_norm = float(np.linalg.norm(axis_vector))
        if axis_norm <= 1.0e-12:
            continue
        axis = axis_vector / axis_norm
        torsion_matrix = _rotation_matrix_axis_angle(axis, angle)
        relative_moving = updated[moving] - updated[atom_i]
        updated[moving] = (
            relative_moving @ torsion_matrix.T + updated[atom_i]
        )
    return updated


def _apply_internal_coordinate_step(
    coordinates: np.ndarray,
    direction: np.ndarray,
    step_scale: float,
    *,
    pivot: np.ndarray,
    rotation_lever: float,
    torsion_levers: Sequence[float],
    rotatable_specs: Sequence[Mapping[str, Any]],
    torsion_batch: Mapping[str, Any] | None = None,
) -> np.ndarray:
    native = _rust_post_relax_module(
        "post_relax_apply_internal_step"
    )
    if native is not None:
        try:
            coords_array = np.asarray(coordinates, dtype=np.float64)
            if coords_array.ndim != 2 or coords_array.shape[1] != 3:
                raise ValueError("unsupported coordinates")
            batch = (
                torsion_batch
                if isinstance(torsion_batch, Mapping)
                else (
                    _build_torsion_batch(
                        rotatable_specs, coords_array.shape[0]
                    )
                    if rotatable_specs
                    else None
                )
            )
            if batch is None:
                moving_indices = np.zeros((0, 0), dtype=np.int64)
                moving_mask = np.zeros((0, 0), dtype=np.float64)
                atom_i = np.zeros(0, dtype=np.int64)
                atom_j = np.zeros(0, dtype=np.int64)
            else:
                moving_indices = np.asarray(
                    batch["moving_indices"], dtype=np.int64
                )
                moving_mask = np.asarray(
                    batch["moving_mask"], dtype=np.float64
                )
                atom_i = np.asarray(batch["atom_i"], dtype=np.int64)
                atom_j = np.asarray(batch["atom_j"], dtype=np.int64)
            updated = native.post_relax_apply_internal_step(
                coords_array,
                np.asarray(direction, dtype=np.float64),
                float(step_scale),
                np.asarray(pivot, dtype=np.float64),
                float(rotation_lever),
                np.asarray(torsion_levers, dtype=np.float64),
                moving_indices,
                moving_mask,
                atom_i,
                atom_j,
            )
            return np.asarray(updated, dtype=np.float64)
        except Exception:
            pass
    return _apply_internal_coordinate_step_python(
        coordinates,
        direction,
        step_scale,
        pivot=pivot,
        rotation_lever=rotation_lever,
        torsion_levers=torsion_levers,
        rotatable_specs=rotatable_specs,
    )


def _lbfgs_direction(
    gradient: np.ndarray,
    s_history: Sequence[np.ndarray],
    y_history: Sequence[np.ndarray],
) -> np.ndarray:
    """Deterministic two-loop L-BFGS direction for internal coordinates."""

    q = np.asarray(gradient, dtype=np.float64)
    if not s_history or not y_history:
        return -q
    valid: list[tuple[np.ndarray, np.ndarray, float, float]] = []
    for s_vec, y_vec in zip(reversed(s_history), reversed(y_history)):
        sy = float(np.dot(y_vec, s_vec))
        if sy <= 1.0e-12:
            continue
        rho = 1.0 / sy
        alpha = rho * float(np.dot(s_vec, q))
        q = q - alpha * y_vec
        valid.append((s_vec, y_vec, rho, alpha))
    if not valid:
        return -q
    s_last, y_last, _, _ = valid[0]
    sy_last = float(np.dot(y_last, s_last))
    yy_last = float(np.dot(y_last, y_last))
    if sy_last > 1.0e-12 and yy_last > 1.0e-12:
        gamma = sy_last / yy_last
    else:
        gamma = 1.0
    r = q * gamma
    for s_vec, y_vec, rho, alpha in reversed(valid):
        beta = rho * float(np.dot(y_vec, r))
        r = r + s_vec * (alpha - beta)
    return -r


def _post_relax_result_document(
    *,
    items: Sequence[dict[str, Any]],
    accepted_count: int,
    rejected_count: int,
    rejected_chemistry_count: int,
    weight: float,
    backend_name: str,
    degrees_of_freedom: int,
    rotatable_specs: Sequence[Mapping[str, Any]],
    topology: Mapping[str, Any] | None,
    iterations_budget: int,
    max_displacement_limit: float,
    pose_results: list[dict[str, Any]],
    started: float,
) -> dict[str, Any]:
    return {
        "schema_id": POST_RELAX_SCHEMA_ID,
        "policy_id": POST_RELAX_PROXY_POLICY_ID,
        "feature_status": POST_RELAX_FEATURE_STATUS,
        "default_enabled": bool(POST_RELAX_DEFAULT_ENABLED),
        "enabled": True,
        "top_k": len(items),
        "relaxed_count": len(items),
        "accepted_count": int(accepted_count),
        "rejected_count": int(rejected_count),
        "gb_weight": float(weight),
        "backend": backend_name,
        "backend_role": "legacy_c_abi_probe_compatibility_only",
        "optimizer": "projected_gradient_internal_coordinates",
        "relaxation_space": "internal_coordinates:rigid_body_6dof+torsions",
        "internal_coordinate_representation": (
            INTERNAL_COORDINATE_REPRESENTATION_ID
        ),
        "degrees_of_freedom": int(degrees_of_freedom),
        "rotatable_bond_count": len(rotatable_specs),
        "rotatable_bonds": [
            {
                "atom_i": int(spec["atom_i"]),
                "atom_j": int(spec["atom_j"]),
                "moving_atom_count": int(spec["moving_atom_count"]),
            }
            for spec in rotatable_specs
        ],
        "gb_model": POST_RELAX_GB_MODEL_ID,
        "iterations_budget": int(iterations_budget),
        "max_displacement_angstrom": float(max_displacement_limit),
        "chemistry_gate_enabled": bool(topology is not None),
        "chemistry_gate_schema_id": (
            POST_RELAX_CHEMISTRY_GATE_SCHEMA_ID
            if topology is not None
            else None
        ),
        "rejected_chemistry_count": int(rejected_chemistry_count),
        "poses": pose_results,
        "timings_sec": float(time.perf_counter() - started),
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
    }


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
    ligand_bonds: Sequence[Any] | None = None,
    ligand_bond_pairs: Sequence[Sequence[int]] | None = None,
    ligand_topology: Mapping[str, Any] | None = None,
    ligand_formal_charges: Sequence[int] | None = None,
    bond_restraint_k: float = DEFAULT_BOND_RESTRAINT_K,
    angle_restraint_k: float = DEFAULT_ANGLE_RESTRAINT_K,
    bond_length_tolerance_angstrom: float = DEFAULT_BOND_LENGTH_TOLERANCE_ANGSTROM,
    bond_angle_tolerance_degrees: float = DEFAULT_BOND_ANGLE_TOLERANCE_DEGREES,
    steric_clash_vdw_scale: float = DEFAULT_STERIC_CLASH_VDW_SCALE,
    chemistry_gate_enabled: bool = True,
    bonds: Sequence[Any] | None = None,
    bond_pairs: Sequence[Sequence[int]] | None = None,
    topology: Mapping[str, Any] | None = None,
    formal_charges: Sequence[int] | None = None,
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
    if ligand_bonds is None and bonds is not None:
        ligand_bonds = bonds
    if ligand_bond_pairs is None and bond_pairs is not None:
        ligand_bond_pairs = bond_pairs
    if ligand_topology is None and topology is not None:
        ligand_topology = topology
    if ligand_formal_charges is None and formal_charges is not None:
        ligand_formal_charges = formal_charges
    for name, value in (
        ("bond_restraint_k", bond_restraint_k),
        ("angle_restraint_k", angle_restraint_k),
        (
            "bond_length_tolerance_angstrom",
            bond_length_tolerance_angstrom,
        ),
        (
            "bond_angle_tolerance_degrees",
            bond_angle_tolerance_degrees,
        ),
        ("steric_clash_vdw_scale", steric_clash_vdw_scale),
    ):
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(float(value))
            or float(value) < 0.0
        ):
            raise PostRelaxError(f"{name} must be a finite non-negative number")
    if not isinstance(chemistry_gate_enabled, bool):
        raise PostRelaxError("chemistry_gate_enabled must be a bool")
    topology = normalize_ligand_topology(
        ligand_atom_count,
        ligand_elements,
        ligand_bonds=ligand_bonds,
        ligand_bond_pairs=ligand_bond_pairs,
        ligand_topology=ligand_topology,
        ligand_formal_charges=ligand_formal_charges,
    )
    if not chemistry_gate_enabled:
        topology = None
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
    backend_name = "native_c_abi" if backend.name == "native_c_abi" else "numpy_fallback"
    rotatable_specs = (
        detect_rotatable_bonds_for_relaxation(topology)
        if topology is not None
        else []
    )
    prepared_specs = []
    for spec in rotatable_specs:
        prepared = dict(spec)
        prepared["moving_indices"] = np.asarray(
            spec["moving_atoms"], dtype=np.intp
        )
        prepared_specs.append(prepared)
    torsion_batch = _build_torsion_batch(prepared_specs, ligand_atom_count)
    nonbonded_template = (
        _build_nonbonded_pair_template(topology, ligand_elements)
        if topology is not None
        else None
    )
    degrees_of_freedom = 6 + len(rotatable_specs)
    pose_results: list[dict[str, Any]] = []
    accepted_count = 0
    rejected_count = 0
    rejected_chemistry_count = 0
    native_batch = _rust_post_relax_batch_module("post_relax_batch_optimize")
    if (
        native_batch is not None
        and validity_evaluator is None
        and scorer_and_grad is None
        and len(items) > 0
    ):
        pose_coordinates: list[np.ndarray] = []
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
                raise PostRelaxError(
                    f"pose rank {rank} coordinates must be finite"
                )
            pose_coordinates.append(original_coordinates)
        if torsion_batch is None:
            moving_indices = np.zeros((0, 0), dtype=np.int64)
            moving_mask = np.zeros((0, 0), dtype=np.float64)
            atom_i_array = np.zeros(0, dtype=np.int64)
            atom_j_array = np.zeros(0, dtype=np.int64)
        else:
            moving_indices = np.asarray(torsion_batch["moving_indices"], dtype=np.int64)
            moving_mask = np.asarray(torsion_batch["moving_mask"], dtype=np.float64)
            atom_i_array = np.asarray(torsion_batch["atom_i"], dtype=np.int64)
            atom_j_array = np.asarray(torsion_batch["atom_j"], dtype=np.int64)
        receptor_batch = (
            receptor_coords
            if receptor_coords is not None
            else np.zeros((0, 3), dtype=np.float64)
        )
        receptor_radii_batch = (
            receptor_radii
            if receptor_radii is not None
            else np.zeros(0, dtype=np.float64)
        )
        raw_batch = native_batch.post_relax_batch_optimize(
            np.ascontiguousarray(np.stack(pose_coordinates), dtype=np.float64),
            np.ascontiguousarray(charge_array, dtype=np.float64),
            np.ascontiguousarray(ligand_radii, dtype=np.float64),
            np.ascontiguousarray(receptor_batch, dtype=np.float64),
            np.ascontiguousarray(receptor_radii_batch, dtype=np.float64),
            float(weight),
            int(iterations_budget),
            float(max_displacement_limit),
            float(max_coordinate_bound_angstrom),
            moving_indices,
            moving_mask,
            atom_i_array,
            atom_j_array,
        )
        batch_coordinates = np.asarray(raw_batch["coordinates"], dtype=np.float64)
        batch_stats = list(raw_batch["stats"])
        pose_results: list[dict[str, Any]] = []
        accepted_count = 0
        rejected_count = 0
        rejected_chemistry_count = 0
        for rank, (item, original_coordinates, stats) in enumerate(
            zip(items, pose_coordinates, batch_stats), start=1
        ):
            original_validity = item.get("validity")
            before_validity = (
                dict(original_validity)
                if isinstance(original_validity, Mapping)
                else {}
            )
            pb_valid_before = bool(before_validity.get("valid") is True)
            reference_geometry = (
                _build_geometry_reference(
                    original_coordinates,
                    ligand_elements,
                    topology,
                    check_rdkit=True,
                    nonbonded_template=nonbonded_template,
                    materialize_nonbonded_list=False,
                )
                if topology is not None
                else None
            )
            reject_reason: str | None = None
            accepted = False
            iterations = 0
            pose_max_displacement = 0.0
            pose_rms_displacement = 0.0
            energy_before = float(stats["energy_before"])
            energy_after = energy_before
            gb_before = float(stats["gb_before"])
            gb_after = gb_before
            pb_valid_after = pb_valid_before
            if bool(stats["accepted_numeric"]):
                final_coordinates = np.asarray(
                    batch_coordinates[rank - 1], dtype=np.float64
                )
                final_energy = float(stats["energy_after"])
                final_gb = float(stats["gb_after"])
                final_displacement = float(stats["max_displacement"])
                final_rms_displacement = float(stats["rms_displacement"])
                final_validity = dict(before_validity)
                valid_ok = True
                if reference_geometry is not None:
                    final_gate = strict_chemistry_gate(
                        original_coordinates,
                        final_coordinates,
                        ligand_elements=ligand_elements,
                        ligand_atom_count=ligand_atom_count,
                        reference=reference_geometry,
                        bond_length_tolerance_angstrom=float(
                            bond_length_tolerance_angstrom
                        ),
                        bond_angle_tolerance_degrees=float(
                            bond_angle_tolerance_degrees
                        ),
                        steric_clash_vdw_scale=float(steric_clash_vdw_scale),
                        check_rdkit=True,
                    )
                    if not final_gate.get("ok"):
                        valid_ok = False
                        reject_reason = str(
                            final_gate.get("reason")
                            or "chemistry_gate_final_rejected"
                        )
                    else:
                        reject_reason = None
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
                    pb_valid_after = bool(final_validity.get("valid") is True)
                    pose_max_displacement = final_displacement
                    pose_rms_displacement = final_rms_displacement
                    iterations = int(stats["iterations"])
                else:
                    accepted = False
                    if reject_reason is None:
                        reject_reason = "energy_or_coordinate_gate_rejected"
            else:
                accepted = False
                reject_reason = stats.get("reject_reason") or "no_accepted_step"
            if accepted:
                accepted_count += 1
            else:
                rejected_count += 1
                if reject_reason is not None and (
                    "bond" in reject_reason
                    or "angle" in reject_reason
                    or "chir" in reject_reason
                    or "planar" in reject_reason
                    or "clash" in reject_reason
                    or "rdkit" in reject_reason
                    or "geometry" in reject_reason
                ):
                    rejected_chemistry_count += 1
                energy_after = energy_before
                gb_after = gb_before
                pb_valid_after = pb_valid_before
                iterations = 0
                pose_max_displacement = 0.0
                pose_rms_displacement = 0.0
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
                    "rms_displacement": float(pose_rms_displacement),
                    "reject_reason": None if accepted else reject_reason,
                    "chemistry_gate_enabled": bool(topology is not None),
                    "relaxation_space": "internal_coordinates",
                    "internal_coordinate_representation": (
                        INTERNAL_COORDINATE_REPRESENTATION_ID
                    ),
                }
            )
        return _post_relax_result_document(
            items=items,
            accepted_count=accepted_count,
            rejected_count=rejected_count,
            rejected_chemistry_count=rejected_chemistry_count,
            weight=weight,
            backend_name=backend_name,
            degrees_of_freedom=degrees_of_freedom,
            rotatable_specs=rotatable_specs,
            topology=topology,
            iterations_budget=iterations_budget,
            max_displacement_limit=max_displacement_limit,
            pose_results=pose_results,
            started=started,
        )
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
        reference_geometry = (
            _build_geometry_reference(
                original_coordinates,
                ligand_elements,
                topology,
                check_rdkit=True,
                nonbonded_template=nonbonded_template,
                materialize_nonbonded_list=False,
            )
            if topology is not None
            else None
        )
        reject_reason: str | None = None
        accepted = False
        iterations = 0
        pose_max_displacement = 0.0
        pose_rms_displacement = 0.0
        energy_before = 0.0
        energy_after = 0.0
        gb_before = 0.0
        gb_after = 0.0
        pb_valid_after = pb_valid_before
        try:
            def _proxy_eval(point: np.ndarray) -> dict[str, Any]:
                return evaluate_post_relax_proxy(
                    point,
                    ligand_charges=charge_array,
                    ligand_radii=ligand_radii,
                    receptor_coordinates=receptor_coords,
                    receptor_radii=receptor_radii,
                    scorer_and_grad=scorer_and_grad,
                    gb_weight=weight,
                )

            initial_eval = _proxy_eval(original_coordinates)
            energy_before = float(initial_eval["energy"])
            gb_before = float(initial_eval["gb_energy"])
            if not math.isfinite(energy_before) or not math.isfinite(gb_before):
                raise PostRelaxError("non-finite initial proxy energy")
            if bool(
                (np.abs(original_coordinates) > max_coordinate_bound_angstrom).any()
            ):
                raise PostRelaxError("initial pose exceeds coordinate bound")
            current_coordinates = original_coordinates.copy()
            current_eval = initial_eval
            current_energy = energy_before
            current_gb = gb_before
            accepted_steps = 0
            s_history: list[np.ndarray] = []
            y_history: list[np.ndarray] = []
            pending_s: np.ndarray | None = None
            previous_projected: np.ndarray | None = None
            for _iteration in range(iterations_budget):
                gradient = np.asarray(
                    current_eval["gradient"], dtype=np.float64
                )
                if gradient.shape != current_coordinates.shape or not bool(
                    np.isfinite(gradient).all()
                ):
                    raise PostRelaxError(
                        "non-finite internal-coordinate gradient"
                    )
                (
                    projected_gradient,
                    pivot,
                    rotation_lever,
                    torsion_levers,
                ) = _project_gradient_to_internal_coordinates(
                    current_coordinates,
                    gradient,
                    prepared_specs,
                    torsion_batch=torsion_batch,
                )
                if pending_s is not None and previous_projected is not None:
                    y_vec = projected_gradient - previous_projected
                    sy = float(np.dot(pending_s, y_vec))
                    if sy > 1.0e-12:
                        s_history.append(pending_s)
                        y_history.append(y_vec)
                        if len(s_history) > 8:
                            s_history.pop(0)
                            y_history.pop(0)
                pending_s = None
                previous_projected = projected_gradient.copy()
                gradient_norm = float(np.linalg.norm(projected_gradient))
                if not math.isfinite(gradient_norm):
                    raise PostRelaxError(
                        "non-finite internal-coordinate gradient norm"
                    )
                if gradient_norm <= 1.0e-12:
                    break
                # projected_gradient is dE/dq; use deterministic L-BFGS.
                direction = _lbfgs_direction(
                    projected_gradient, s_history, y_history
                )
                direction_norm = float(np.linalg.norm(direction))
                if not math.isfinite(direction_norm) or direction_norm <= 1.0e-12:
                    s_history.clear()
                    y_history.clear()
                    direction = -projected_gradient
                    direction_norm = gradient_norm
                slope = float(np.dot(projected_gradient, direction))
                if not math.isfinite(slope) or slope >= 0.0:
                    s_history.clear()
                    y_history.clear()
                    direction = -projected_gradient
                    slope = -gradient_norm * gradient_norm
                if direction_norm > 4.0:
                    direction = direction * (4.0 / direction_norm)
                    direction_norm = 4.0
                    slope = float(np.dot(projected_gradient, direction))
                current_displacement = _max_displacement_between(
                    current_coordinates, original_coordinates
                )
                remaining = max_displacement_limit - current_displacement
                if remaining <= 1.0e-9:
                    break
                trial_scale = 1.0
                step_accepted = False
                for _backtrack in range(28):
                    if trial_scale <= 1.0e-10:
                        break
                    try:
                        candidate = _apply_internal_coordinate_step(
                            current_coordinates,
                            direction,
                            trial_scale,
                            pivot=pivot,
                            rotation_lever=rotation_lever,
                            torsion_levers=torsion_levers,
                            rotatable_specs=prepared_specs,
                            torsion_batch=torsion_batch,
                        )
                    except Exception:
                        trial_scale *= 0.5
                        continue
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
                        trial_scale *= 0.5
                        continue
                    candidate_displacement = _max_displacement_between(
                        candidate, original_coordinates
                    )
                    if (
                        not math.isfinite(candidate_displacement)
                        or candidate_displacement
                        > max_displacement_limit + 1.0e-9
                    ):
                        if (
                            math.isfinite(candidate_displacement)
                            and candidate_displacement > 0.0
                        ):
                            ratio = (
                                max_displacement_limit
                                / candidate_displacement
                            )
                            trial_scale = min(
                                trial_scale * 0.5,
                                trial_scale * ratio * 0.98,
                            )
                        else:
                            trial_scale *= 0.5
                        continue
                    try:
                        candidate_eval = _proxy_eval(candidate)
                    except Exception:
                        trial_scale *= 0.5
                        continue
                    candidate_energy = float(candidate_eval["energy"])
                    if not math.isfinite(candidate_energy):
                        trial_scale *= 0.5
                        continue
                    armijo_bound = current_energy + 1.0e-4 * trial_scale * slope
                    if (
                        candidate_energy > armijo_bound
                        or candidate_energy >= current_energy - 1.0e-12
                    ):
                        trial_scale *= 0.5
                        continue
                    # Commit this bounded internal-coordinate step.
                    pending_s = direction * trial_scale
                    current_coordinates = candidate
                    current_eval = candidate_eval
                    current_energy = candidate_energy
                    current_gb = float(candidate_eval["gb_energy"])
                    if not math.isfinite(current_gb):
                        raise PostRelaxError("non-finite GB proxy energy")
                    accepted_steps += 1
                    iterations += 1
                    pose_max_displacement = candidate_displacement
                    step_accepted = True
                    break
                if not step_accepted:
                    break
            if accepted_steps > 0:
                final_coordinates = np.asarray(
                    current_coordinates, dtype=np.float64
                )
                final_energy = float(current_energy)
                final_gb = float(current_gb)
                final_displacement = _max_displacement_between(
                    final_coordinates, original_coordinates
                )
                final_rms_displacement = (
                    float(
                        np.sqrt(
                            np.mean(
                                np.sum(
                                    (final_coordinates - original_coordinates)
                                    ** 2,
                                    axis=1,
                                )
                            )
                        )
                    )
                    if ligand_atom_count > 0
                    else 0.0
                )
                final_validity = dict(before_validity)
                valid_ok = True
                if validity_evaluator is not None:
                    try:
                        recomputed = validity_evaluator(final_coordinates)
                    except Exception:
                        valid_ok = False
                        reject_reason = "validity_evaluation_failed"
                    else:
                        if not isinstance(
                            recomputed, Mapping
                        ) or not _validity_preserved(
                            before_validity, recomputed
                        ):
                            valid_ok = False
                            reject_reason = "validity_not_preserved"
                        else:
                            final_validity = dict(recomputed)
                if valid_ok and reference_geometry is not None:
                    final_gate = strict_chemistry_gate(
                        original_coordinates,
                        final_coordinates,
                        ligand_elements=ligand_elements,
                        ligand_atom_count=ligand_atom_count,
                        reference=reference_geometry,
                        bond_length_tolerance_angstrom=float(
                            bond_length_tolerance_angstrom
                        ),
                        bond_angle_tolerance_degrees=float(
                            bond_angle_tolerance_degrees
                        ),
                        steric_clash_vdw_scale=float(
                            steric_clash_vdw_scale
                        ),
                        check_rdkit=True,
                    )
                    if not final_gate.get("ok"):
                        valid_ok = False
                        reject_reason = str(
                            final_gate.get("reason")
                            or "chemistry_gate_final_rejected"
                        )
                    else:
                        reject_reason = None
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
                    pose_rms_displacement = final_rms_displacement
                else:
                    accepted = False
                    if reject_reason is None:
                        reject_reason = "energy_or_coordinate_gate_rejected"
            else:
                accepted = False
                if reject_reason is None:
                    reject_reason = "no_accepted_step"
        except Exception:
            accepted = False
            if reject_reason is None:
                reject_reason = "postprocessing_exception"
        if accepted:
            accepted_count += 1
        else:
            rejected_count += 1
            if reject_reason is not None and (
                "bond" in reject_reason
                or "angle" in reject_reason
                or "chir" in reject_reason
                or "planar" in reject_reason
                or "clash" in reject_reason
                or "rdkit" in reject_reason
                or "geometry" in reject_reason
            ):
                rejected_chemistry_count += 1
            energy_after = energy_before
            gb_after = gb_before
            pb_valid_after = pb_valid_before
            iterations = 0
            pose_max_displacement = 0.0
            pose_rms_displacement = 0.0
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
                "rms_displacement": float(pose_rms_displacement),
                "reject_reason": None if accepted else reject_reason,
                "chemistry_gate_enabled": bool(topology is not None),
                "relaxation_space": "internal_coordinates",
                "internal_coordinate_representation": (
                    INTERNAL_COORDINATE_REPRESENTATION_ID
                ),
            }
        )
    return _post_relax_result_document(
        items=items,
        accepted_count=accepted_count,
        rejected_count=rejected_count,
        rejected_chemistry_count=rejected_chemistry_count,
        weight=weight,
        backend_name=backend_name,
        degrees_of_freedom=degrees_of_freedom,
        rotatable_specs=rotatable_specs,
        topology=topology,
        iterations_budget=iterations_budget,
        max_displacement_limit=max_displacement_limit,
        pose_results=pose_results,
        started=started,
    )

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
    "DEFAULT_ANGLE_RESTRAINT_K",
    "DEFAULT_BOND_ANGLE_TOLERANCE_DEGREES",
    "DEFAULT_BOND_LENGTH_TOLERANCE_ANGSTROM",
    "DEFAULT_BOND_RESTRAINT_K",
    "DEFAULT_CHIRAL_VOLUME_MIN_ANGSTROM3",
    "DEFAULT_EFFECTIVE_BORN_RADIUS_ANGSTROM",
    "DEFAULT_GB_WEIGHT",
    "DEFAULT_INITIAL_STEP_SIZE",
    "DEFAULT_ITERATIONS_BUDGET",
    "DEFAULT_MAX_COORDINATE_BOUND_ANGSTROM",
    "DEFAULT_MAX_DISPLACEMENT_ANGSTROM",
    "DEFAULT_STERIC_CLASH_VDW_SCALE",
    "EFFECTIVE_BORN_RADII_ANGSTROM",
    "INTERNAL_COORDINATE_REPRESENTATION_ID",
    "MAX_POST_RELAX_CONTACT_PAIRS",
    "MAX_POST_RELAX_LIGAND_ATOMS",
    "MAX_POST_RELAX_RECEPTOR_ATOMS",
    "POST_RELAX_DEFAULT_ENABLED",
    "POST_RELAX_FEATURE_STATUS",
    "POST_RELAX_GB_MODEL_ID",
    "POST_RELAX_CHEMISTRY_GATE_SCHEMA_ID",
    "POST_RELAX_PROXY_POLICY_ID",
    "POST_RELAX_SCHEMA_ID",
    "PostRelaxError",
    "PostRelaxStepBackend",
    "apply_post_relax_top_k",
    "damped_step_numpy",
    "detect_rotatable_bonds_for_relaxation",
    "effective_born_radii_angstrom",
    "evaluate_post_relax_proxy",
    "normalize_ligand_topology",
    "numpy_damped_step",
    "post_relax_top_k",
    "relax_post_docking_poses",
    "run_post_relax_top_k",
    "select_post_relax_backend",
    "strict_chemistry_gate",
    "validate_chemistry_preserved",
]
