"""Coarse-to-fine deterministic global search and soft-core refinement helpers.

This module is an accuracy-oriented *engineering* extension for the research
prototype docking pipeline.  It makes no scientific validity or production
claim: ``claim_safe`` remains ``False`` and all scores remain uncalibrated
pose-ordering heuristics.

The search stage is deterministic (Halton / radical-inverse low-discrepancy
sequences with seed-derived shifts, no unseeded randomness):

1. sample a large coarse pose pool over translation x SO(3) x detected ligand
   torsions inside the pocket box (a stratified prior-conformer fraction plus
   a low-discrepancy full-torsion fraction);
2. crop receptor atoms near the pocket and evaluate every pose with a
   vectorized PyTorch soft-chemistry coarse score;
3. keep the best coarse pool and apply a deterministic greedy in-place
   heavy-atom RMSD diversity filter to select 64 fine candidates.

The soft-core objective is only a differentiable refinement guide used before
the real ``scorer_v1`` hard-core refinement; final ranking always uses the real
``ChemistryPoseScorerV1.score_terms``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
import hashlib
import importlib
import json
import math
import os
import time
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import torch

from betelgeuze_engine_v2.docking.contact_validity import (
    ElementAwarePoseValidityContext,
)
from betelgeuze_engine_v2.docking.p0_refinement import (
    P0ObjectiveSample,
    P0TorsionRotor,
)
from betelgeuze_engine_v2.docking.p0_validity import DEFAULT_RADII_ANGSTROM

from betelgeuze_app.docking_scoring import DockingScoringSession

SEARCH_SEED = 7
COARSE_CANDIDATE_COUNT = 2048
COARSE_BUDGET = COARSE_CANDIDATE_COUNT
COARSE_TOP_POOL_SIZE = 512
FINE_CANDIDATE_COUNT = 64
DIVERSITY_RMSD_ANGSTROM = 1.0
DIVERSITY_FALLBACK_THRESHOLDS = (0.75, 0.5, 0.25, 0.0)
SEARCH_BACKEND_ID = "p0_search.coarse_to_fine_low_discrepancy_v1"
COARSE_BACKEND_ID = "torch_cpu.vectorized_soft_chemistry_coarse_v1"
COARSE_RECEPTOR_CROP_MARGIN_ANGSTROM = 9.0
MAX_COARSE_RECEPTOR_ATOMS = 768
COARSE_CHUNK_SIZE = 128
COARSE_VDW_CUTOFF_ANGSTROM = 7.5
COARSE_SOFT_RATIO_CAP = 1.6
COARSE_PENETRATION_WEIGHT = 4.0
COARSE_ELECTROSTATICS_WEIGHT = 0.35
COARSE_DIELECTRIC = 4.0
COARSE_HYDROPHOBIC_WEIGHT = 0.6
COARSE_POLAR_WEIGHT = 0.35
COARSE_POCKET_PRIOR_WEIGHT = 0.05
COARSE_TRANSLATION_STRATA = ((0.35, 0.25), (0.70, 0.25), (1.00, 0.50))
PRIOR_CONFORMER_TORSION_STRATUM_MODULUS = 4
MULTI_CONFORMER_COARSE_CANDIDATE_MIN = 2048
MULTI_CONFORMER_COARSE_CANDIDATE_MAX = 4096
MULTI_CONFORMER_FINE_CANDIDATE_MIN = 96
MULTI_CONFORMER_FINE_CANDIDATE_MAX = 128
MAX_MULTI_CONFORMERS = 8

_HYDROPHOBIC_ELEMENTS = frozenset({"C", "S", "F", "CL", "BR", "I"})
_POLAR_ELEMENTS = frozenset({"N", "O", "S"})
_ATOM_TYPE_EPSILON = {
    "H": 0.02,
    "C": 0.12,
    "N": 0.17,
    "O": 0.20,
    "F": 0.06,
    "P": 0.20,
    "S": 0.25,
    "CL": 0.15,
    "BR": 0.18,
    "I": 0.22,
    "NA": 0.03,
    "MG": 0.06,
    "CA": 0.08,
    "CO": 0.15,
    "ZN": 0.12,
    "FE": 0.15,
}
_COARSE_ELEMENT_CHARGES = {
    "C": 0.0,
    "N": -0.10,
    "O": -0.20,
    "S": -0.04,
    "P": 0.10,
    "F": -0.05,
    "CL": -0.05,
    "BR": -0.05,
    "I": -0.05,
}
_DEFAULT_RADIUS_ANGSTROM = 1.70
_TWO_PI = 2.0 * math.pi



_SEARCH_PROPOSAL_ENV_VARS = (
    "BETELGEUZE_DISABLE_RUST_SEARCH_PROPOSAL",
    "BETELGEUZE_DISABLE_RUST_SEARCH",
    "BETELGEUZE_DISABLE_RUST",
)
_RIGID_TRANSFORM_NATIVE_MIN_WORK = 2_000_000
_RIGID_TRANSFORM_BMM_MAX_WORK = 131_072


def _search_proposal_native_module(*function_names: str) -> Any | None:
    for env_name in _SEARCH_PROPOSAL_ENV_VARS:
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


def _rigid_transform_batch(
    centered_batch: torch.Tensor,
    rotation_tensor: torch.Tensor,
    translation_tensor: torch.Tensor,
) -> torch.Tensor | None:
    if centered_batch.ndim < 2:
        return None
    batch_elements = int(centered_batch.shape[0]) * int(centered_batch.shape[1])
    if batch_elements < int(_RIGID_TRANSFORM_NATIVE_MIN_WORK):
        return None
    native = _search_proposal_native_module(
        "search_proposal_rigid_transform_batch"
    )
    if native is None:
        return None
    try:
        coords = np.ascontiguousarray(
            centered_batch.detach().cpu().numpy(), dtype=np.float64
        )
        rotations = np.ascontiguousarray(
            rotation_tensor.detach().cpu().numpy(), dtype=np.float64
        )
        translations = np.ascontiguousarray(
            translation_tensor.detach().cpu().numpy(), dtype=np.float64
        )
        result = native.search_proposal_rigid_transform_batch(
            coords, rotations, translations
        )
        return torch.from_numpy(
            np.ascontiguousarray(np.asarray(result, dtype=np.float64))
        )
    except Exception:
        return None


def _rigid_transform_python_fallback(
    centered_batch: torch.Tensor,
    rotation_tensor: torch.Tensor,
    translation_tensor: torch.Tensor,
) -> torch.Tensor:
    work_elements = int(centered_batch.shape[0]) * int(centered_batch.shape[1])
    if work_elements <= int(_RIGID_TRANSFORM_BMM_MAX_WORK):
        return (
            torch.bmm(centered_batch, rotation_tensor.transpose(1, 2))
            + translation_tensor.unsqueeze(1)
        )
    return (
        torch.einsum("bij,bnj->bni", rotation_tensor, centered_batch)
        + translation_tensor.unsqueeze(1)
    )


def _rank_top_k_indices(scores: torch.Tensor, top_k: int) -> list[int] | None:
    native = _search_proposal_native_module("search_proposal_rank_top_k")
    if native is None:
        return None
    try:
        values = np.ascontiguousarray(
            scores.detach().cpu().numpy(), dtype=np.float64
        )
        if bool(np.isnan(values).any()):
            return None
        result = native.search_proposal_rank_top_k(values, int(top_k))
        return [int(value) for value in np.asarray(result).tolist()]
    except Exception:
        return None


@dataclass(frozen=True, slots=True)
class CoarseCandidate:
    """One selected fine candidate from the deterministic coarse search."""

    candidate_id: str
    proposal_index: int
    coordinates: torch.Tensor
    rotation: torch.Tensor
    translation: torch.Tensor
    quaternion: tuple[float, float, float, float]
    torsion_angles: torch.Tensor
    coarse_score: float
    coarse_energy: float
    coarse_terms: Mapping[str, float] = field(default_factory=dict)
    conformer_index: int = 0


@dataclass(frozen=True, slots=True)
class CoarseSearchResult:
    """Counts, fingerprint, timings and selected candidates of coarse search."""

    backend: str
    coarse_backend: str
    seed: int
    coarse_candidate_count: int
    coarse_budget: int
    coarse_scored_count: int
    coarse_failure_count: int
    top_pool_size: int
    fine_candidate_count: int
    diverse_candidate_count: int
    diversity_rmsd_angstrom: float
    diversity_threshold_applied: float
    diversity_fallback_used: bool
    diversity_pool_expanded: bool
    diversity_fallback_steps: tuple[Mapping[str, Any], ...]
    coarse_elapsed_sec: float
    timings_sec: Mapping[str, float]
    scene_fingerprint_sha256: str
    receptor_atom_count: int
    coarse_receptor_atom_count: int
    coarse_score_min: float
    coarse_score_max: float
    coarse_score_median: float
    candidates: tuple[CoarseCandidate, ...]
    conformer_count: int = 1
    conformer_indices: tuple[int, ...] = (0,)
    conformers_used: int = 1

    def __getitem__(self, key: str) -> Any:
        if not hasattr(self, key):
            raise KeyError(key)
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def keys(self) -> tuple[str, ...]:
        return tuple(self.__dataclass_fields__)

    @property
    def selected_candidates(self) -> tuple[CoarseCandidate, ...]:
        return self.candidates

    @property
    def fine_candidates(self) -> tuple[CoarseCandidate, ...]:
        return self.candidates

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "coarse_backend": self.coarse_backend,
            "seed": self.seed,
            "coarse_candidate_count": self.coarse_candidate_count,
            "coarse_budget": self.coarse_budget,
            "coarse_scored_count": self.coarse_scored_count,
            "coarse_failure_count": self.coarse_failure_count,
            "top_pool_size": self.top_pool_size,
            "fine_candidate_count": self.fine_candidate_count,
            "diverse_candidate_count": self.diverse_candidate_count,
            "diversity_rmsd_angstrom": self.diversity_rmsd_angstrom,
            "diversity_threshold_applied": self.diversity_threshold_applied,
            "diversity_fallback_used": self.diversity_fallback_used,
            "diversity_pool_expanded": self.diversity_pool_expanded,
            "diversity_fallback_steps": [
                dict(step) for step in self.diversity_fallback_steps
            ],
            "coarse_elapsed_sec": self.coarse_elapsed_sec,
            "timings_sec": dict(self.timings_sec),
            "scene_fingerprint_sha256": self.scene_fingerprint_sha256,
            "receptor_atom_count": self.receptor_atom_count,
            "coarse_receptor_atom_count": self.coarse_receptor_atom_count,
            "coarse_score_min": self.coarse_score_min,
            "coarse_score_max": self.coarse_score_max,
            "coarse_score_median": self.coarse_score_median,
            "candidate_count": len(self.candidates),
            "candidate_ids": [item.candidate_id for item in self.candidates],
            "conformer_count": self.conformer_count,
            "conformer_indices": list(self.conformer_indices),
            "conformers_used": self.conformers_used,
            "candidate_conformer_indices": [
                item.conformer_index for item in self.candidates
            ],
        }


@dataclass
class BestEvaluatedTracker:
    """Wrap a P0 objective and remember the best finite evaluated coordinates."""

    objective: Callable[[torch.Tensor], P0ObjectiveSample]
    best_value: float | None = None
    best_coordinates: torch.Tensor | None = None
    evaluation_count: int = 0

    def __call__(self, coordinates: torch.Tensor) -> P0ObjectiveSample:
        sample = self.objective(coordinates)
        self.evaluation_count += 1
        value = float(sample.value)
        if math.isfinite(value) and (
            self.best_value is None or value < self.best_value
        ):
            self.best_value = value
            self.best_coordinates = (
                coordinates.detach()
                .to(dtype=torch.float64, device="cpu")
                .clone()
            )
        return sample


def _normalize_element(value: object) -> str:
    return str(value or "").strip().upper()


def _element_radius(element: str) -> float:
    return float(
        DEFAULT_RADII_ANGSTROM.get(
            _normalize_element(element), _DEFAULT_RADIUS_ANGSTROM
        )
    )


def _element_epsilon(element: str) -> float:
    return float(_ATOM_TYPE_EPSILON.get(_normalize_element(element), 0.12))


def _atom_type_epsilon(atom_type: str) -> float:
    element, geometry, charge_class = str(atom_type).split(":")
    base = _element_epsilon(element)
    geometry_scale = 1.05 if geometry == "aromatic" else 1.0
    charge_scale = 0.9 if charge_class != "neutral" else 1.0
    return base * geometry_scale * charge_scale


def _as_coordinates(value: torch.Tensor | Sequence[Sequence[float]], name: str) -> torch.Tensor:
    if not isinstance(value, torch.Tensor):
        try:
            tensor = torch.as_tensor(value, dtype=torch.float64)
        except (TypeError, ValueError) as exc:
            raise TypeError(f"{name} must be a coordinate tensor") from exc
    else:
        tensor = value.detach().to(dtype=torch.float64, device="cpu").clone()
    if tensor.ndim != 2 or tensor.shape[1] != 3:
        raise ValueError(f"{name} must have shape (N,3), got {tuple(tensor.shape)}")
    if tensor.shape[0] < 1:
        raise ValueError(f"{name} must contain at least one atom")
    if not bool(torch.isfinite(tensor).all().item()):
        raise ValueError(f"{name} must be finite")
    return tensor.contiguous()


def _elements_list(elements: Sequence[str], count: int, name: str) -> tuple[str, ...]:
    values = tuple(_normalize_element(value) for value in elements)
    if len(values) != count:
        raise ValueError(f"{name} length {len(values)} does not match atom count {count}")
    return values


def _pocket_center_size_half(pocket: Mapping[str, Any]) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    if not isinstance(pocket, Mapping):
        raise TypeError("pocket must be a mapping with center and size")
    if "center" not in pocket or "size" not in pocket:
        raise ValueError("pocket requires 'center' and 'size'")
    center_raw = pocket["center"]
    size_raw = pocket["size"]
    if not isinstance(center_raw, (list, tuple)) or not isinstance(size_raw, (list, tuple)):
        raise ValueError("pocket center and size must each contain 3 numbers")
    if len(center_raw) != 3 or len(size_raw) != 3:
        raise ValueError("pocket center and size must each contain 3 numbers")
    try:
        center_values = [float(value) for value in center_raw]
        size_values = [float(value) for value in size_raw]
    except (TypeError, ValueError) as exc:
        raise ValueError("pocket center and size must contain numbers") from exc
    if not all(math.isfinite(value) for value in center_values + size_values):
        raise ValueError("pocket center and size must be finite")
    if any(value <= 0.0 for value in size_values):
        raise ValueError("pocket size must be strictly positive on every axis")
    center = torch.tensor(center_values, dtype=torch.float64)
    size = torch.tensor(size_values, dtype=torch.float64)
    return center, size, 0.5 * size


@lru_cache(maxsize=32)
def _primes_after(count: int, start: int = 13) -> tuple[int, ...]:
    primes: list[int] = []
    candidate = max(2, int(start) + 1)
    while len(primes) < count:
        limit = int(math.isqrt(candidate))
        is_prime = all(
            candidate % divisor != 0 for divisor in range(2, limit + 1)
        )
        if is_prime:
            primes.append(candidate)
        candidate += 1
    return tuple(primes)


def _radical_inverse(index: int, base: int) -> float:
    if index < 0:
        raise ValueError("Halton index must be >= 0")
    value = 0.0
    fraction = 1.0 / base
    current = int(index)
    while current:
        current, digit = divmod(current, base)
        value += digit * fraction
        fraction /= base
    return value


@lru_cache(maxsize=8192)
def _seed_uniform(seed: int, domain: str, draw: int) -> float:
    material = (
        f"betelgeuze.docking_search.app_a1/1.0.0|{int(seed)}|{domain}|{int(draw)}"
    ).encode("utf-8")
    digest = hashlib.sha256(material).digest()
    return (int.from_bytes(digest[:8], "big") + 0.5) / 18_446_744_073_709_551_616.0


def _halton_value(index: int, base: int, seed: int, domain: str) -> float:
    shift = _seed_uniform(seed, f"shift:{domain}:{base}", 0)
    return (_radical_inverse(index, base) + shift) % 1.0


def _quaternion_from_uniforms(
    u1: float, u2: float, u3: float
) -> tuple[float, float, float, float]:
    sqrt_u1 = math.sqrt(max(0.0, 1.0 - u1))
    sqrt_u2 = math.sqrt(max(0.0, u1))
    qx = sqrt_u1 * math.sin(_TWO_PI * u2)
    qy = sqrt_u1 * math.cos(_TWO_PI * u2)
    qz = sqrt_u2 * math.sin(_TWO_PI * u3)
    qw = sqrt_u2 * math.cos(_TWO_PI * u3)
    norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if not math.isfinite(norm) or norm <= 1.0e-15:
        return (1.0, 0.0, 0.0, 0.0)
    qw, qx, qy, qz = qw / norm, qx / norm, qy / norm, qz / norm
    if qw < 0.0:
        qw, qx, qy, qz = -qw, -qx, -qy, -qz
    return (qw + 0.0, qx + 0.0, qy + 0.0, qz + 0.0)


def _quaternion_to_matrix_batch(
    quaternions: torch.Tensor,
) -> torch.Tensor:
    q = quaternions.to(dtype=torch.float64)
    w, x, y, z = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    matrices = torch.empty((q.shape[0], 3, 3), dtype=torch.float64)
    matrices[:, 0, 0] = 1.0 - 2.0 * (yy + zz)
    matrices[:, 0, 1] = 2.0 * (xy - wz)
    matrices[:, 0, 2] = 2.0 * (xz + wy)
    matrices[:, 1, 0] = 2.0 * (xy + wz)
    matrices[:, 1, 1] = 1.0 - 2.0 * (xx + zz)
    matrices[:, 1, 2] = 2.0 * (yz - wx)
    matrices[:, 2, 0] = 2.0 * (xz - wy)
    matrices[:, 2, 1] = 2.0 * (yz + wx)
    matrices[:, 2, 2] = 1.0 - 2.0 * (xx + yy)
    return matrices


def _apply_torsions_batch(
    centered_ligand: torch.Tensor,
    original_ligand: torch.Tensor,
    rotors: Sequence[P0TorsionRotor],
    torsion_angles: torch.Tensor,
) -> torch.Tensor:
    batch = torsion_angles.shape[0]
    coordinates = centered_ligand.unsqueeze(0).expand(batch, -1, -1).clone()
    if not rotors:
        return coordinates
    for rotor_index, rotor in enumerate(rotors):
        atom_a, atom_b = int(rotor.axis_atom_a), int(rotor.axis_atom_b)
        if not (0 <= atom_a < original_ligand.shape[0] and 0 <= atom_b < original_ligand.shape[0]):
            raise ValueError(f"rotor axis atoms out of range: {atom_a}, {atom_b}")
        axis = original_ligand[atom_b] - original_ligand[atom_a]
        norm = float(torch.linalg.vector_norm(axis).item())
        if not math.isfinite(norm) or norm <= 1.0e-12:
            raise ValueError("rotor axis is degenerate")
        axis = axis / norm
        origin = original_ligand[atom_b] - original_ligand.mean(dim=0)
        moving = torch.tensor(
            [int(index) for index in rotor.moving_atoms], dtype=torch.long
        )
        if moving.numel() == 0:
            continue
        angles = torsion_angles[:, rotor_index]
        sine = torch.sin(angles).to(dtype=torch.float64).view(batch, 1, 1)
        cosine = torch.cos(angles).to(dtype=torch.float64).view(batch, 1, 1)
        relative = coordinates[:, moving, :] - origin.view(1, 1, 3)
        axis_broadcast = axis.view(1, 1, 3).expand_as(relative)
        cross = torch.cross(axis_broadcast, relative, dim=-1)
        projection = (relative * axis_broadcast).sum(dim=-1, keepdim=True)
        rotated = (
            relative * cosine
            + cross * sine
            + axis_broadcast * projection * (1.0 - cosine)
        )
        coordinates[:, moving, :] = rotated + origin.view(1, 1, 3)
    return coordinates


def _crop_receptor_atoms(
    receptor_coordinates: torch.Tensor,
    receptor_elements: Sequence[str],
    pocket: Mapping[str, Any],
    *,
    margin_angstrom: float = COARSE_RECEPTOR_CROP_MARGIN_ANGSTROM,
    max_atoms: int = MAX_COARSE_RECEPTOR_ATOMS,
) -> tuple[torch.Tensor, tuple[str, ...]]:
    center, size, half = _pocket_center_size_half(pocket)
    low = center - half - float(margin_angstrom)
    high = center + half + float(margin_angstrom)
    mask = (
        (receptor_coordinates >= low) & (receptor_coordinates <= high)
    ).all(dim=1)
    indices = torch.nonzero(mask, as_tuple=False).flatten()
    if indices.numel() > int(max_atoms):
        selected = receptor_coordinates[indices]
        inside_low = torch.clamp(center - half - selected, min=0.0)
        inside_high = torch.clamp(selected - (center + half), min=0.0)
        offset = inside_low + inside_high
        box_distance_sq = (offset * offset).sum(dim=1)
        center_distance_sq = ((selected - center) ** 2).sum(dim=1)
        order = torch.argsort(
            box_distance_sq + 1.0e-6 * center_distance_sq, stable=True
        )
        indices = torch.sort(indices[order[: int(max_atoms)]]).values
    if indices.numel() == 0:
        distances = ((receptor_coordinates - center) ** 2).sum(dim=1)
        order = torch.argsort(distances, stable=True)[: int(max_atoms)]
        indices = torch.sort(order).values
    cropped = receptor_coordinates[indices].clone()
    cropped_elements = tuple(receptor_elements[int(i)] for i in indices.tolist())
    return cropped, cropped_elements


def _coarse_indices_for_translation(
    count: int,
) -> tuple[list[int], list[float]]:
    sequence_indices: list[int] = []
    scales: list[float] = []
    cursor = 0
    allocated = 0
    for stratum_index, (scale, fraction) in enumerate(COARSE_TRANSLATION_STRATA):
        if stratum_index + 1 == len(COARSE_TRANSLATION_STRATA):
            stratum_count = count - allocated
        else:
            stratum_count = int(round(count * fraction))
        stratum_count = max(0, min(stratum_count, count - allocated))
        for local in range(stratum_count):
            sequence_indices.append(local + 1)
            scales.append(float(scale))
        allocated += stratum_count
        cursor += stratum_count
    while len(sequence_indices) < count:
        sequence_indices.append(len(sequence_indices) + 1)
        scales.append(1.0)
    return sequence_indices, scales


def _tensor_sha256(tensor: torch.Tensor) -> str:
    array = (
        tensor.detach()
        .to(device="cpu", dtype=torch.float64)
        .contiguous()
        .numpy()
    )
    digest = hashlib.sha256()
    digest.update(str(tuple(array.shape)).encode("ascii"))
    digest.update(array.tobytes())
    return digest.hexdigest()


def _scene_fingerprint_sha256(
    *,
    seed: int,
    coarse_candidate_count: int,
    fine_candidate_count: int,
    diversity_rmsd_angstrom: float,
    pocket: Mapping[str, Any],
    receptor_coordinates: torch.Tensor,
    receptor_elements: Sequence[str],
    ligand_coordinates: torch.Tensor,
    ligand_elements: Sequence[str],
    rotors: Sequence[P0TorsionRotor],
    conformer_coordinates: Sequence[torch.Tensor] | None = None,
) -> str:
    center, size, _ = _pocket_center_size_half(pocket)
    payload = {
        "schema": "betelgeuze.docking_search.coarse_to_fine/1.0.0",
        "backend": SEARCH_BACKEND_ID,
        "coarse_backend": COARSE_BACKEND_ID,
        "seed": int(seed),
        "coarse_candidate_count": int(coarse_candidate_count),
        "fine_candidate_count": int(fine_candidate_count),
        "diversity_rmsd_angstrom_hex": float(diversity_rmsd_angstrom).hex(),
        "pocket_center_hex": [float(value).hex() for value in center.tolist()],
        "pocket_size_hex": [float(value).hex() for value in size.tolist()],
        "receptor_coordinates_sha256": _tensor_sha256(receptor_coordinates),
        "ligand_coordinates_sha256": _tensor_sha256(ligand_coordinates),
        "receptor_elements": list(receptor_elements),
        "ligand_elements": list(ligand_elements),
        "rotors": [
            {
                "axis_atom_a": int(rotor.axis_atom_a),
                "axis_atom_b": int(rotor.axis_atom_b),
                "moving_atoms": [int(index) for index in rotor.moving_atoms],
            }
            for rotor in rotors
        ],
    }
    if conformer_coordinates is not None:
        payload["conformer_count"] = int(len(conformer_coordinates))
        payload["conformer_coordinates_sha256"] = [
            _tensor_sha256(coordinate) for coordinate in conformer_coordinates
        ]
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def score_coarse_poses(
    coordinates: torch.Tensor,
    receptor_coordinates: torch.Tensor,
    receptor_elements: Sequence[str],
    ligand_elements: Sequence[str],
    pocket: Mapping[str, Any],
    *,
    ligand_charges: torch.Tensor | None = None,
    receptor_charges: torch.Tensor | None = None,
    chunk_size: int | None = None,
) -> dict[str, torch.Tensor]:
    """Vectorized soft-chemistry coarse score for a batch of ligand poses.

    Lower total score is better.  Distances are computed with a dense
    floating-point matmul in bounded pose chunks after receptor cropping.
    """

    if coordinates.ndim != 3 or coordinates.shape[2] != 3:
        raise ValueError(
            f"coordinates must have shape (B,N,3), got {tuple(coordinates.shape)}"
        )
    ligand_elements_norm = _elements_list(
        ligand_elements, int(coordinates.shape[1]), "ligand_elements"
    )
    receptor_elements_norm = _elements_list(
        receptor_elements, int(receptor_coordinates.shape[0]), "receptor_elements"
    )
    if receptor_coordinates.shape[0] < 1:
        raise ValueError("coarse scoring requires at least one receptor atom")
    center, size, _ = _pocket_center_size_half(pocket)
    pocket_radius = max(1.0e-6, 0.5 * float(torch.linalg.vector_norm(size).item()))

    ligand_radii = torch.tensor(
        [_element_radius(element) for element in ligand_elements_norm],
        dtype=torch.float32,
    )
    receptor_radii = torch.tensor(
        [_element_radius(element) for element in receptor_elements_norm],
        dtype=torch.float32,
    )
    ligand_eps = torch.tensor(
        [_element_epsilon(element) for element in ligand_elements_norm],
        dtype=torch.float32,
    )
    receptor_eps = torch.tensor(
        [_element_epsilon(element) for element in receptor_elements_norm],
        dtype=torch.float32,
    )
    sigma = ligand_radii[:, None] + receptor_radii[None, :]
    eps_mix = torch.sqrt(ligand_eps[:, None] * receptor_eps[None, :])
    ligand_hydrophobic = torch.tensor(
        [element in _HYDROPHOBIC_ELEMENTS for element in ligand_elements_norm],
        dtype=torch.bool,
    )
    receptor_hydrophobic = torch.tensor(
        [element in _HYDROPHOBIC_ELEMENTS for element in receptor_elements_norm],
        dtype=torch.bool,
    )
    hydrophobic_pair = (
        ligand_hydrophobic[:, None] & receptor_hydrophobic[None, :]
    ).to(dtype=torch.float32)
    ligand_polar = torch.tensor(
        [element in _POLAR_ELEMENTS for element in ligand_elements_norm],
        dtype=torch.bool,
    )
    receptor_polar = torch.tensor(
        [element in _POLAR_ELEMENTS for element in receptor_elements_norm],
        dtype=torch.bool,
    )
    polar_pair = (ligand_polar[:, None] & receptor_polar[None, :]).to(
        dtype=torch.float32
    )

    if ligand_charges is None:
        ligand_charge_tensor = torch.tensor(
            [
                float(_COARSE_ELEMENT_CHARGES.get(element, 0.0))
                for element in ligand_elements_norm
            ],
            dtype=torch.float32,
        )
    else:
        ligand_charge_tensor = torch.as_tensor(
            ligand_charges, dtype=torch.float32
        ).detach()
        if tuple(ligand_charge_tensor.shape) != (coordinates.shape[1],):
            raise ValueError("ligand_charges shape does not match ligand atoms")
    if receptor_charges is None:
        receptor_charge_tensor = torch.tensor(
            [
                float(_COARSE_ELEMENT_CHARGES.get(element, 0.0))
                for element in receptor_elements_norm
            ],
            dtype=torch.float32,
        )
    else:
        receptor_charge_tensor = torch.as_tensor(
            receptor_charges, dtype=torch.float32
        ).detach()
        if tuple(receptor_charge_tensor.shape) != (receptor_coordinates.shape[0],):
            raise ValueError("receptor_charges shape does not match receptor atoms")
    charge_pair = ligand_charge_tensor[:, None] * receptor_charge_tensor[None, :]

    receptacle = (
        receptor_coordinates.detach()
        .to(dtype=torch.float32, device="cpu")
        .contiguous()
    )
    receptacle_sq = (receptacle * receptacle).sum(dim=1)
    pocket_center = center.to(dtype=torch.float32)
    cutoff = float(COARSE_VDW_CUTOFF_ANGSTROM)
    outer_start = 0.75 * cutoff
    cutoff_span = max(1.0e-6, cutoff - outer_start)

    batch_count = int(coordinates.shape[0])
    ligand_count = int(coordinates.shape[1])
    receptor_count = int(receptacle.shape[0])
    if chunk_size is None:
        pair_budget = 1_500_000
        chunk_size = max(
            8, min(COARSE_CHUNK_SIZE, pair_budget // max(1, ligand_count * receptor_count))
        )
    chunk_size = max(1, int(chunk_size))

    total_scores: list[torch.Tensor] = []
    term_rows: dict[str, list[torch.Tensor]] = {
        "vdw": [],
        "electrostatics": [],
        "hydrophobic": [],
        "polar": [],
        "pocket_prior": [],
    }
    for start in range(0, batch_count, chunk_size):
        end = min(batch_count, start + chunk_size)
        pose = (
            coordinates[start:end]
            .detach()
            .to(dtype=torch.float32, device="cpu")
        )
        chunk_count = int(pose.shape[0])
        flat = pose.reshape(chunk_count * ligand_count, 3)
        distance_sq = (
            (flat * flat).sum(dim=1).view(chunk_count, ligand_count, 1)
            + receptacle_sq.view(1, 1, receptor_count)
            - 2.0
            * torch.matmul(flat, receptacle.transpose(0, 1)).view(
                chunk_count, ligand_count, receptor_count
            )
        ).clamp(min=1.0e-6)
        distance = torch.sqrt(distance_sq)
        scaled = torch.clamp(
            (distance - outer_start) / cutoff_span, min=0.0, max=1.0
        )
        window = 0.5 * (1.0 + torch.cos(math.pi * scaled))

        ratio = torch.clamp(
            sigma.unsqueeze(0) / distance, max=COARSE_SOFT_RATIO_CAP
        )
        ratio_sixth = ratio.pow(6)
        lj = eps_mix.unsqueeze(0) * (ratio_sixth * ratio_sixth - 2.0 * ratio_sixth)
        penetration = torch.clamp(
            0.90 * sigma.unsqueeze(0) - distance, min=0.0
        )
        soft_penetration = (
            COARSE_PENETRATION_WEIGHT
            * penetration
            * penetration
            / (1.0 + penetration)
        )
        vdw_term = ((lj + soft_penetration) * window).sum(dim=(1, 2))

        electrostatics_term = COARSE_ELECTROSTATICS_WEIGHT * (
            (
                charge_pair.unsqueeze(0)
                / (COARSE_DIELECTRIC * torch.clamp(distance, min=0.5))
            )
            * window
        ).sum(dim=(1, 2))

        hydrophobic_contact = torch.clamp(
            1.0 - distance / (1.25 * sigma.unsqueeze(0)), min=0.0, max=1.0
        )
        hydrophobic_term = -COARSE_HYDROPHOBIC_WEIGHT * (
            hydrophobic_pair.unsqueeze(0) * hydrophobic_contact * window
        ).sum(dim=(1, 2))

        polar_contact = torch.clamp(
            1.0 - distance / (1.35 * sigma.unsqueeze(0)), min=0.0, max=1.0
        )
        polar_term = -COARSE_POLAR_WEIGHT * (
            polar_pair.unsqueeze(0) * polar_contact * window
        ).sum(dim=(1, 2))

        centroid = pose.mean(dim=1)
        pocket_distance_sq = ((centroid - pocket_center) ** 2).sum(dim=1)
        pocket_term = COARSE_POCKET_PRIOR_WEIGHT * (
            pocket_distance_sq / (pocket_radius * pocket_radius)
        )

        total = (
            vdw_term
            + electrostatics_term
            + hydrophobic_term
            + polar_term
            + pocket_term
        )
        total_scores.append(total.to(dtype=torch.float64))
        term_rows["vdw"].append(vdw_term.to(dtype=torch.float64))
        term_rows["electrostatics"].append(
            electrostatics_term.to(dtype=torch.float64)
        )
        term_rows["hydrophobic"].append(hydrophobic_term.to(dtype=torch.float64))
        term_rows["polar"].append(polar_term.to(dtype=torch.float64))
        term_rows["pocket_prior"].append(pocket_term.to(dtype=torch.float64))

    result = {"total_score": torch.cat(total_scores, dim=0)}
    for name, rows in term_rows.items():
        result[name] = torch.cat(rows, dim=0)
    if not bool(torch.isfinite(result["total_score"]).all().item()):
        raise ValueError("coarse scoring produced a non-finite score")
    return result


def _heavy_rmsd_matrix(
    coordinates: torch.Tensor, heavy_indices: Sequence[int]
) -> torch.Tensor:
    native = _search_proposal_native_module(
        "search_proposal_heavy_rmsd_matrix"
    )
    if native is not None:
        try:
            coords = np.ascontiguousarray(
                coordinates.detach().cpu().numpy(), dtype=np.float64
            )
            heavy = np.asarray([int(index) for index in heavy_indices], dtype=np.int64)
            result = native.search_proposal_heavy_rmsd_matrix(coords, heavy)
            return torch.from_numpy(
                np.ascontiguousarray(np.asarray(result, dtype=np.float64))
            )
        except Exception:
            pass
    heavy = coordinates[:, list(heavy_indices), :]
    return torch.sqrt(
        torch.mean(
            ((heavy[:, None, :, :] - heavy[None, :, :, :]) ** 2).sum(dim=-1),
            dim=-1,
        )
    )


def _greedy_diverse_selection(
    order: Sequence[int],
    coordinates: torch.Tensor,
    heavy_indices: Sequence[int],
    *,
    threshold: float,
    count: int,
) -> list[int]:
    native = _search_proposal_native_module(
        "search_proposal_greedy_diverse_selection"
    )
    if native is not None:
        try:
            order_values = np.asarray([int(value) for value in order], dtype=np.int64)
            coords = np.ascontiguousarray(
                coordinates.detach().cpu().numpy(), dtype=np.float64
            )
            heavy = np.asarray([int(index) for index in heavy_indices], dtype=np.int64)
            result = native.search_proposal_greedy_diverse_selection(
                order_values, coords, heavy, float(threshold), int(count)
            )
            return [int(value) for value in np.asarray(result).tolist()]
        except Exception:
            pass
    selected: list[int] = []
    selected_coordinates: list[torch.Tensor] = []
    for index in order:
        if len(selected) >= count:
            break
        candidate_heavy = coordinates[index, list(heavy_indices), :]
        if selected_coordinates:
            stack = torch.stack(selected_coordinates, dim=0)
            rmsd = torch.sqrt(
                torch.mean(
                    ((stack - candidate_heavy.unsqueeze(0)) ** 2).sum(dim=-1),
                    dim=-1,
                )
            )
            if not bool((rmsd >= threshold - 1.0e-12).all().item()):
                continue
        selected.append(int(index))
        selected_coordinates.append(candidate_heavy)
    return selected


def _validate_conformer_coordinates(
    conformer_coordinates: Sequence[torch.Tensor] | None,
    ligand_atom_count: int,
) -> tuple[torch.Tensor, ...] | None:
    if conformer_coordinates is None:
        return None
    if isinstance(conformer_coordinates, torch.Tensor):
        if conformer_coordinates.ndim == 2:
            raw_items: Sequence[Any] = [conformer_coordinates]
        elif conformer_coordinates.ndim == 3:
            raw_items = [
                conformer_coordinates[index]
                for index in range(int(conformer_coordinates.shape[0]))
            ]
        else:
            raise ValueError(
                "conformer_coordinates tensor must have shape (N,3) or (C,N,3)"
            )
    else:
        try:
            raw_items = list(conformer_coordinates)
        except TypeError as exc:
            raise TypeError(
                "conformer_coordinates must be a sequence of (N,3) tensors"
            ) from exc
    if not raw_items:
        raise ValueError("conformer_coordinates must contain at least one conformer")
    tensors: list[torch.Tensor] = []
    for index, item in enumerate(raw_items):
        tensor = _as_coordinates(item, f"conformer_coordinates[{index}]")
        if int(tensor.shape[0]) != int(ligand_atom_count):
            raise ValueError(
                f"conformer_coordinates[{index}] atom count "
                f"{int(tensor.shape[0])} does not match ligand atom count "
                f"{int(ligand_atom_count)}"
            )
        tensors.append(tensor)
    return tuple(tensors)


def _multi_conformer_effective_counts(
    coarse_candidate_count: int,
    fine_candidate_count: int,
) -> tuple[int, int]:
    coarse_total = max(
        MULTI_CONFORMER_COARSE_CANDIDATE_MIN,
        min(int(coarse_candidate_count), MULTI_CONFORMER_COARSE_CANDIDATE_MAX),
    )
    fine_total = max(
        MULTI_CONFORMER_FINE_CANDIDATE_MIN,
        min(int(fine_candidate_count), MULTI_CONFORMER_FINE_CANDIDATE_MAX),
    )
    return int(coarse_total), int(fine_total)


def _generate_multi_conformer_search(
    *,
    started: float,
    receptor: torch.Tensor,
    receptor_elements_norm: tuple[str, ...],
    ligand: torch.Tensor,
    ligand_elements_norm: tuple[str, ...],
    pocket: Mapping[str, Any],
    rotor_tuple: tuple[P0TorsionRotor, ...],
    seed: int,
    conformer_tensors: tuple[torch.Tensor, ...],
    coarse_candidate_count: int,
    fine_candidate_count: int,
    top_pool_size: int,
    diversity_rmsd_angstrom: float,
    max_receptor_atoms: int,
    receptor_crop_margin_angstrom: float,
    coarse_scorer_fn: Any | None = None,
) -> CoarseSearchResult:
    used_conformers = conformer_tensors[:MAX_MULTI_CONFORMERS]
    conformer_count = len(used_conformers)
    if conformer_count < 2:
        raise ValueError("multi-conformer search requires at least two conformers")
    center, size, half = _pocket_center_size_half(pocket)
    fingerprint = _scene_fingerprint_sha256(
        seed=seed,
        coarse_candidate_count=int(coarse_candidate_count),
        fine_candidate_count=int(fine_candidate_count),
        diversity_rmsd_angstrom=float(diversity_rmsd_angstrom),
        pocket=pocket,
        receptor_coordinates=receptor,
        receptor_elements=receptor_elements_norm,
        ligand_coordinates=ligand,
        ligand_elements=ligand_elements_norm,
        rotors=rotor_tuple,
        conformer_coordinates=conformer_tensors,
    )

    generation_start = time.perf_counter()
    cropped_receptor, cropped_elements = _crop_receptor_atoms(
        receptor,
        receptor_elements_norm,
        pocket,
        margin_angstrom=float(receptor_crop_margin_angstrom),
        max_atoms=int(max_receptor_atoms),
    )
    centered_conformers: list[torch.Tensor] = []
    max_ligand_radius = 0.0
    for conformer in used_conformers:
        conformer_center = conformer.mean(dim=0)
        centered = conformer - conformer_center
        centered_conformers.append(centered)
        radius = float(
            torch.linalg.vector_norm(centered, dim=1).max().item()
        )
        max_ligand_radius = max(max_ligand_radius, radius)
    safe_half = torch.clamp(
        half
        - torch.clamp(
            torch.tensor(max_ligand_radius, dtype=torch.float64),
            max=0.5 * half,
        ),
        min=0.15 * half,
    )

    base_count, remainder = divmod(
        int(coarse_candidate_count), int(conformer_count)
    )
    per_conformer_counts = [
        base_count + (1 if index < remainder else 0)
        for index in range(conformer_count)
    ]
    translation_base_values = [2, 3, 5]
    rotation_base_values = [7, 11, 13]
    quaternions_python: list[tuple[float, float, float, float]] = []
    translations_python: list[list[float]] = []
    assignments_python: list[int] = []
    for conformer_index, local_count in enumerate(per_conformer_counts):
        translation_sequence_indices, translation_scales = (
            _coarse_indices_for_translation(int(local_count))
        )
        for local_index in range(int(local_count)):
            trans_sequence = translation_sequence_indices[local_index]
            trans_scale = translation_scales[local_index]
            translation_values = []
            for axis_index, base in enumerate(translation_base_values):
                u = _halton_value(
                    trans_sequence,
                    base,
                    seed,
                    f"conformer_{conformer_index}:translation_axis_{axis_index}",
                )
                position = (
                    float(center[axis_index].item())
                    + (2.0 * u - 1.0)
                    * float(safe_half[axis_index].item())
                    * trans_scale
                )
                translation_values.append(position)
            translations_python.append(translation_values)
            rotation_uniforms = [
                _halton_value(
                    local_index + 1,
                    base,
                    seed,
                    f"conformer_{conformer_index}:rotation_axis_{axis_index}",
                )
                for axis_index, base in enumerate(rotation_base_values)
            ]
            quaternions_python.append(
                _quaternion_from_uniforms(
                    rotation_uniforms[0],
                    rotation_uniforms[1],
                    rotation_uniforms[2],
                )
            )
            assignments_python.append(conformer_index)

    quaternion_tensor = torch.tensor(quaternions_python, dtype=torch.float64)
    rotation_tensor = _quaternion_to_matrix_batch(quaternion_tensor)
    translation_tensor = torch.tensor(translations_python, dtype=torch.float64)
    assignment_tensor = torch.tensor(assignments_python, dtype=torch.long)
    if rotor_tuple:
        torsion_tensor = torch.zeros(
            (int(coarse_candidate_count), len(rotor_tuple)),
            dtype=torch.float64,
        )
    else:
        torsion_tensor = torch.empty(
            (int(coarse_candidate_count), 0), dtype=torch.float64
        )
    centered_stack = torch.stack(centered_conformers, dim=0)
    centered_batch = centered_stack[assignment_tensor]
    rigid_coordinates = _rigid_transform_batch(
        centered_batch, rotation_tensor, translation_tensor
    )
    if rigid_coordinates is None:
        rigid_coordinates = _rigid_transform_python_fallback(
            centered_batch,
            rotation_tensor,
            translation_tensor,
        )
    generation_elapsed = time.perf_counter() - generation_start

    scoring_start = time.perf_counter()
    try:
        if coarse_scorer_fn is not None:
            raw_scores = coarse_scorer_fn(rigid_coordinates)
            scores_t = (
                raw_scores.detach().to(dtype=torch.float64, device="cpu")
                if isinstance(raw_scores, torch.Tensor)
                else torch.as_tensor(raw_scores, dtype=torch.float64)
            )
            zeros = torch.zeros_like(scores_t)
            coarse_terms = {
                "vdw": zeros,
                "electrostatics": zeros,
                "hydrophobic": zeros,
                "polar": zeros,
                "pocket_prior": zeros,
                "total_score": scores_t,
            }
        else:
            coarse_terms = score_coarse_poses(
                rigid_coordinates,
                cropped_receptor,
                cropped_elements,
                ligand_elements_norm,
                pocket,
            )
    except Exception as exc:
        raise ValueError(f"coarse scoring failed: {exc}") from exc
    scoring_elapsed = time.perf_counter() - scoring_start
    scores = coarse_terms["total_score"]
    if not bool(torch.isfinite(scores).all().item()):
        raise ValueError("coarse scoring returned non-finite scores")
    coarse_scored_count = int(scores.shape[0])
    coarse_failure_count = int(int(coarse_candidate_count) - coarse_scored_count)

    diversity_start = time.perf_counter()
    heavy_indices = [
        index
        for index, element in enumerate(ligand_elements_norm)
        if element not in {"H", "D"}
    ]
    if not heavy_indices:
        heavy_indices = list(range(len(ligand_elements_norm)))
    order = _rank_top_k_indices(scores, coarse_scored_count)
    if order is None:
        order = sorted(
            range(coarse_scored_count),
            key=lambda index: (float(scores[index].item()), index),
        )
    pool_limit = min(
        max(int(top_pool_size), int(fine_candidate_count)), coarse_scored_count
    )
    pool_order = order[:pool_limit]
    target_count = min(int(fine_candidate_count), coarse_scored_count)
    selected: list[int] = []
    threshold_applied = float(diversity_rmsd_angstrom)
    fallback_used = False
    pool_expanded = False
    fallback_steps: list[dict[str, Any]] = []
    attempts: list[tuple[str, Sequence[int], float]] = [
        ("top_pool", pool_order, float(diversity_rmsd_angstrom)),
        ("expanded_full_pool", order, float(diversity_rmsd_angstrom)),
    ]
    for threshold in DIVERSITY_FALLBACK_THRESHOLDS:
        attempts.append((f"relaxed_{threshold:.2f}", order, float(threshold)))
    for stage_name, candidate_order, threshold in attempts:
        selected = _greedy_diverse_selection(
            candidate_order,
            rigid_coordinates,
            heavy_indices,
            threshold=threshold,
            count=target_count,
        )
        if stage_name == "expanded_full_pool" and len(selected) < target_count:
            pool_expanded = True
        if len(selected) >= target_count:
            threshold_applied = threshold
            if stage_name not in {"top_pool"}:
                fallback_used = True
                pool_expanded = True
            break
        fallback_steps.append(
            {
                "stage": stage_name,
                "threshold_angstrom": threshold,
                "selected_count": len(selected),
            }
        )
    if len(selected) < target_count:
        selected = list(order[:target_count])
        threshold_applied = 0.0
        fallback_used = True
        pool_expanded = True
        fallback_steps.append(
            {
                "stage": "fallback_truncate",
                "threshold_angstrom": 0.0,
                "selected_count": len(selected),
            }
        )
    diversity_elapsed = time.perf_counter() - diversity_start

    candidates: list[CoarseCandidate] = []
    term_names = ("vdw", "electrostatics", "hydrophobic", "polar", "pocket_prior")
    for index in selected:
        conformer_index = int(assignment_tensor[index].item())
        quaternion = tuple(
            float(value) for value in quaternion_tensor[index].tolist()
        )
        candidate_id_material = (
            f"{fingerprint}|{int(index)}|conformer_{conformer_index}|"
            + "|".join(f"{float(value).hex()}" for value in quaternion)
        ).encode("utf-8")
        candidate_id = "p0ctf-" + hashlib.sha256(candidate_id_material).hexdigest()[:20]
        score_value = float(scores[index].item())
        terms_for_candidate = {
            name: float(coarse_terms[name][index].item()) for name in term_names
        }
        candidates.append(
            CoarseCandidate(
                candidate_id=candidate_id,
                proposal_index=int(index),
                coordinates=rigid_coordinates[index].detach().clone(),
                rotation=rotation_tensor[index].detach().clone(),
                translation=translation_tensor[index].detach().clone(),
                quaternion=quaternion,
                torsion_angles=torsion_tensor[index].detach().clone(),
                coarse_score=score_value,
                coarse_energy=score_value,
                coarse_terms=terms_for_candidate,
                conformer_index=conformer_index,
            )
        )

    sorted_scores = torch.sort(scores).values
    elapsed_total = time.perf_counter() - started
    timings = {
        "coarse_generation": float(generation_elapsed),
        "coarse_scoring": float(scoring_elapsed),
        "diversity_filter": float(diversity_elapsed),
        "coarse_total": float(elapsed_total),
    }
    return CoarseSearchResult(
        backend=SEARCH_BACKEND_ID,
        coarse_backend=COARSE_BACKEND_ID,
        seed=int(seed),
        coarse_candidate_count=int(coarse_candidate_count),
        coarse_budget=int(coarse_candidate_count),
        coarse_scored_count=coarse_scored_count,
        coarse_failure_count=coarse_failure_count,
        top_pool_size=int(pool_limit),
        fine_candidate_count=int(len(candidates)),
        diverse_candidate_count=int(len(candidates)),
        diversity_rmsd_angstrom=float(diversity_rmsd_angstrom),
        diversity_threshold_applied=float(threshold_applied),
        diversity_fallback_used=bool(fallback_used),
        diversity_pool_expanded=bool(pool_expanded),
        diversity_fallback_steps=tuple(fallback_steps),
        coarse_elapsed_sec=float(elapsed_total),
        timings_sec=timings,
        scene_fingerprint_sha256=fingerprint,
        receptor_atom_count=int(receptor.shape[0]),
        coarse_receptor_atom_count=int(cropped_receptor.shape[0]),
        coarse_score_min=float(sorted_scores[0].item()),
        coarse_score_max=float(sorted_scores[-1].item()),
        coarse_score_median=float(torch.median(sorted_scores).item()),
        candidates=tuple(candidates),
        conformer_count=int(conformer_count),
        conformer_indices=tuple(range(conformer_count)),
        conformers_used=int(conformer_count),
    )


def generate_coarse_to_fine_candidates(
    receptor_coordinates: torch.Tensor | Sequence[Sequence[float]],
    receptor_elements: Sequence[str],
    ligand_coordinates: torch.Tensor | Sequence[Sequence[float]],
    ligand_elements: Sequence[str],
    pocket: Mapping[str, Any],
    *,
    rotors: Sequence[P0TorsionRotor] = (),
    seed: int = SEARCH_SEED,
    coarse_candidate_count: int = COARSE_CANDIDATE_COUNT,
    top_pool_size: int = COARSE_TOP_POOL_SIZE,
    fine_candidate_count: int = FINE_CANDIDATE_COUNT,
    diversity_rmsd_angstrom: float = DIVERSITY_RMSD_ANGSTROM,
    max_receptor_atoms: int = MAX_COARSE_RECEPTOR_ATOMS,
    receptor_crop_margin_angstrom: float = COARSE_RECEPTOR_CROP_MARGIN_ANGSTROM,
    conformer_coordinates: Sequence[torch.Tensor] | None = None,
    coarse_scorer_fn: Any | None = None,
) -> CoarseSearchResult:
    """Generate deterministic coarse poses, coarse-score, and diversify.

    Returns 64 diverse fine candidates by default from a 2,048-pose coarse
    pool.  Deterministic both in sequence generation and filtering.
    """

    started = time.perf_counter()
    if (
        not isinstance(coarse_candidate_count, int)
        or isinstance(coarse_candidate_count, bool)
        or coarse_candidate_count < 1
    ):
        raise ValueError("coarse_candidate_count must be a positive integer")
    if (
        not isinstance(fine_candidate_count, int)
        or isinstance(fine_candidate_count, bool)
        or fine_candidate_count < 1
    ):
        raise ValueError("fine_candidate_count must be a positive integer")
    if (
        not isinstance(top_pool_size, int)
        or isinstance(top_pool_size, bool)
        or top_pool_size < 1
    ):
        raise ValueError("top_pool_size must be a positive integer")
    if not math.isfinite(float(diversity_rmsd_angstrom)) or diversity_rmsd_angstrom < 0.0:
        raise ValueError("diversity_rmsd_angstrom must be finite and non-negative")
    receptor = _as_coordinates(receptor_coordinates, "receptor_coordinates")
    ligand = _as_coordinates(ligand_coordinates, "ligand_coordinates")
    receptor_elements_norm = _elements_list(
        receptor_elements, int(receptor.shape[0]), "receptor_elements"
    )
    ligand_elements_norm = _elements_list(
        ligand_elements, int(ligand.shape[0]), "ligand_elements"
    )
    center, size, half = _pocket_center_size_half(pocket)
    rotor_tuple = tuple(rotors)
    for index, rotor in enumerate(rotor_tuple):
        if not isinstance(rotor, P0TorsionRotor):
            raise TypeError(f"rotors[{index}] must be P0TorsionRotor")
    conformer_tensors = _validate_conformer_coordinates(
        conformer_coordinates, int(ligand.shape[0])
    )
    multi_conformer = (
        conformer_tensors is not None and len(conformer_tensors) > 1
    )
    if multi_conformer:
        effective_coarse_count, effective_fine_count = (
            _multi_conformer_effective_counts(
                coarse_candidate_count, fine_candidate_count
            )
        )
        return _generate_multi_conformer_search(
            started=started,
            receptor=receptor,
            receptor_elements_norm=receptor_elements_norm,
            ligand=ligand,
            ligand_elements_norm=ligand_elements_norm,
            pocket=pocket,
            rotor_tuple=rotor_tuple,
            seed=seed,
            conformer_tensors=conformer_tensors,
            coarse_candidate_count=effective_coarse_count,
            fine_candidate_count=effective_fine_count,
            top_pool_size=int(top_pool_size),
            diversity_rmsd_angstrom=float(diversity_rmsd_angstrom),
            max_receptor_atoms=int(max_receptor_atoms),
            receptor_crop_margin_angstrom=float(receptor_crop_margin_angstrom),
            coarse_scorer_fn=coarse_scorer_fn,
        )
    if conformer_tensors is not None:
        # A single supplied conformer follows the exact single-conformer path.
        ligand = conformer_tensors[0]

    fingerprint = _scene_fingerprint_sha256(
        seed=seed,
        coarse_candidate_count=coarse_candidate_count,
        fine_candidate_count=fine_candidate_count,
        diversity_rmsd_angstrom=float(diversity_rmsd_angstrom),
        pocket=pocket,
        receptor_coordinates=receptor,
        receptor_elements=receptor_elements_norm,
        ligand_coordinates=ligand,
        ligand_elements=ligand_elements_norm,
        rotors=rotor_tuple,
    )

    generation_start = time.perf_counter()
    cropped_receptor, cropped_elements = _crop_receptor_atoms(
        receptor,
        receptor_elements_norm,
        pocket,
        margin_angstrom=float(receptor_crop_margin_angstrom),
        max_atoms=int(max_receptor_atoms),
    )

    ligand_mean = ligand.mean(dim=0)
    centered_ligand = ligand - ligand_mean
    max_ligand_radius = float(
        torch.linalg.vector_norm(centered_ligand, dim=1).max().item()
    )
    safe_half = torch.clamp(
        half - torch.clamp(
            torch.tensor(max_ligand_radius, dtype=torch.float64),
            max=0.5 * half,
        ),
        min=0.15 * half,
    )
    translation_sequence_indices, translation_scales = (
        _coarse_indices_for_translation(coarse_candidate_count)
    )

    translation_base_values = [2, 3, 5]
    rotation_base_values = [7, 11, 13]
    torsion_bases = _primes_after(len(rotor_tuple), start=13)

    quaternions_python: list[tuple[float, float, float, float]] = []
    translations_python: list[list[float]] = []
    torsion_values_python: list[list[float]] = []
    for proposal_index in range(coarse_candidate_count):
        global_sequence = proposal_index + 1
        trans_sequence = translation_sequence_indices[proposal_index]
        trans_scale = translation_scales[proposal_index]
        translation_values = []
        for axis_index, base in enumerate(translation_base_values):
            u = _halton_value(
                trans_sequence, base, seed, f"translation_axis_{axis_index}"
            )
            position = (
                float(center[axis_index].item())
                + (2.0 * u - 1.0) * float(safe_half[axis_index].item()) * trans_scale
            )
            translation_values.append(position)
        translations_python.append(translation_values)
        rotation_uniforms = [
            _halton_value(
                global_sequence, base, seed, f"rotation_axis_{axis_index}"
            )
            for axis_index, base in enumerate(rotation_base_values)
        ]
        quaternions_python.append(
            _quaternion_from_uniforms(
                rotation_uniforms[0], rotation_uniforms[1], rotation_uniforms[2]
            )
        )
        torsion_row = []
        for rotor_index, base in enumerate(torsion_bases):
            if (
                proposal_index % PRIOR_CONFORMER_TORSION_STRATUM_MODULUS
                != PRIOR_CONFORMER_TORSION_STRATUM_MODULUS - 1
            ):
                # Stratified prior-conformer half: the supplied ligand
                # conformer is one valid conformer prior (important for
                # redocking/pose-refinement scenarios).
                torsion_row.append(0.0)
            else:
                u = _halton_value(
                    global_sequence, base, seed, f"torsion_{rotor_index}"
                )
                torsion_row.append(_TWO_PI * u)
        torsion_values_python.append(torsion_row)

    quaternion_tensor = torch.tensor(quaternions_python, dtype=torch.float64)
    rotation_tensor = _quaternion_to_matrix_batch(quaternion_tensor)
    translation_tensor = torch.tensor(translations_python, dtype=torch.float64)
    if rotor_tuple:
        torsion_tensor = torch.tensor(torsion_values_python, dtype=torch.float64)
    else:
        torsion_tensor = torch.empty(
            (coarse_candidate_count, 0), dtype=torch.float64
        )

    torsioned = _apply_torsions_batch(
        centered_ligand, ligand, rotor_tuple, torsion_tensor
    )
    rigid_coordinates = _rigid_transform_batch(
        torsioned, rotation_tensor, translation_tensor
    )
    if rigid_coordinates is None:
        rigid_coordinates = _rigid_transform_python_fallback(
            torsioned,
            rotation_tensor,
            translation_tensor,
        )
    generation_elapsed = time.perf_counter() - generation_start

    scoring_start = time.perf_counter()
    try:
        if coarse_scorer_fn is not None:
            raw_scores = coarse_scorer_fn(rigid_coordinates)
            scores_t = (
                raw_scores.detach().to(dtype=torch.float64, device="cpu")
                if isinstance(raw_scores, torch.Tensor)
                else torch.as_tensor(raw_scores, dtype=torch.float64)
            )
            zeros = torch.zeros_like(scores_t)
            coarse_terms = {
                "vdw": zeros,
                "electrostatics": zeros,
                "hydrophobic": zeros,
                "polar": zeros,
                "pocket_prior": zeros,
                "total_score": scores_t,
            }
        else:
            coarse_terms = score_coarse_poses(
                rigid_coordinates,
                cropped_receptor,
                cropped_elements,
                ligand_elements_norm,
                pocket,
            )
    except Exception as exc:
        raise ValueError(f"coarse scoring failed: {exc}") from exc
    scoring_elapsed = time.perf_counter() - scoring_start
    scores = coarse_terms["total_score"]
    if not bool(torch.isfinite(scores).all().item()):
        raise ValueError("coarse scoring returned non-finite scores")
    coarse_scored_count = int(scores.shape[0])
    coarse_failure_count = int(coarse_candidate_count - coarse_scored_count)

    diversity_start = time.perf_counter()
    heavy_indices = [
        index
        for index, element in enumerate(ligand_elements_norm)
        if element not in {"H", "D"}
    ]
    if not heavy_indices:
        heavy_indices = list(range(len(ligand_elements_norm)))
    order = _rank_top_k_indices(scores, coarse_scored_count)
    if order is None:
        order = sorted(
            range(coarse_scored_count),
            key=lambda index: (float(scores[index].item()), index),
        )
    pool_limit = min(max(int(top_pool_size), int(fine_candidate_count)), coarse_scored_count)
    pool_order = order[:pool_limit]
    target_count = min(int(fine_candidate_count), coarse_scored_count)
    selected: list[int] = []
    threshold_applied = float(diversity_rmsd_angstrom)
    fallback_used = False
    pool_expanded = False
    fallback_steps: list[dict[str, Any]] = []
    attempts: list[tuple[str, Sequence[int], float]] = [
        ("top_pool", pool_order, float(diversity_rmsd_angstrom)),
        ("expanded_full_pool", order, float(diversity_rmsd_angstrom)),
    ]
    for threshold in DIVERSITY_FALLBACK_THRESHOLDS:
        attempts.append((f"relaxed_{threshold:.2f}", order, float(threshold)))
    for stage_name, candidate_order, threshold in attempts:
        selected = _greedy_diverse_selection(
            candidate_order,
            rigid_coordinates,
            heavy_indices,
            threshold=threshold,
            count=target_count,
        )
        if stage_name == "expanded_full_pool" and len(selected) < target_count:
            pool_expanded = True
        if len(selected) >= target_count:
            threshold_applied = threshold
            if stage_name not in {"top_pool"}:
                fallback_used = True
                if stage_name == "expanded_full_pool":
                    pool_expanded = True
                else:
                    pool_expanded = True
            break
        fallback_steps.append(
            {
                "stage": stage_name,
                "threshold_angstrom": threshold,
                "selected_count": len(selected),
            }
        )
    if len(selected) < target_count:
        # Should be unreachable because threshold 0.0 accepts every pose.
        selected = list(order[:target_count])
        threshold_applied = 0.0
        fallback_used = True
        pool_expanded = True
        fallback_steps.append(
            {
                "stage": "fallback_truncate",
                "threshold_angstrom": 0.0,
                "selected_count": len(selected),
            }
        )
    diversity_elapsed = time.perf_counter() - diversity_start

    selected_sorted = list(selected)
    candidates: list[CoarseCandidate] = []
    term_names = ("vdw", "electrostatics", "hydrophobic", "polar", "pocket_prior")
    for index in selected_sorted:
        quaternion = tuple(float(value) for value in quaternion_tensor[index].tolist())
        candidate_id_material = (
            f"{fingerprint}|{int(index)}|"
            + "|".join(f"{float(value).hex()}" for value in quaternion)
        ).encode("utf-8")
        candidate_id = "p0ctf-" + hashlib.sha256(candidate_id_material).hexdigest()[:20]
        score_value = float(scores[index].item())
        terms_for_candidate = {
            name: float(coarse_terms[name][index].item()) for name in term_names
        }
        candidates.append(
            CoarseCandidate(
                candidate_id=candidate_id,
                proposal_index=int(index),
                coordinates=rigid_coordinates[index].detach().clone(),
                rotation=rotation_tensor[index].detach().clone(),
                translation=translation_tensor[index].detach().clone(),
                quaternion=quaternion,
                torsion_angles=torsion_tensor[index].detach().clone(),
                coarse_score=score_value,
                coarse_energy=score_value,
                coarse_terms=terms_for_candidate,
                conformer_index=0,
            )
        )

    sorted_scores = torch.sort(scores).values
    elapsed_total = time.perf_counter() - started
    timings = {
        "coarse_generation": float(generation_elapsed),
        "coarse_scoring": float(scoring_elapsed),
        "diversity_filter": float(diversity_elapsed),
        "coarse_total": float(elapsed_total),
    }
    return CoarseSearchResult(
        backend=SEARCH_BACKEND_ID,
        coarse_backend=COARSE_BACKEND_ID,
        seed=int(seed),
        coarse_candidate_count=int(coarse_candidate_count),
        coarse_budget=int(coarse_candidate_count),
        coarse_scored_count=coarse_scored_count,
        coarse_failure_count=coarse_failure_count,
        top_pool_size=int(pool_limit),
        fine_candidate_count=int(len(candidates)),
        diverse_candidate_count=int(len(candidates)),
        diversity_rmsd_angstrom=float(diversity_rmsd_angstrom),
        diversity_threshold_applied=float(threshold_applied),
        diversity_fallback_used=bool(fallback_used),
        diversity_pool_expanded=bool(pool_expanded),
        diversity_fallback_steps=tuple(fallback_steps),
        coarse_elapsed_sec=float(elapsed_total),
        timings_sec=timings,
        scene_fingerprint_sha256=fingerprint,
        receptor_atom_count=int(receptor.shape[0]),
        coarse_receptor_atom_count=int(cropped_receptor.shape[0]),
        coarse_score_min=float(sorted_scores[0].item()),
        coarse_score_max=float(sorted_scores[-1].item()),
        coarse_score_median=float(
            torch.median(sorted_scores).item()
        ),
        candidates=tuple(candidates),
        conformer_count=1,
        conformer_indices=(0,),
        conformers_used=1,
    )


generate_coarse_candidates = generate_coarse_to_fine_candidates


def _feature_tensor(
    rows: Sequence[Sequence[int]], *, width: int
) -> tuple[torch.Tensor, ...]:
    if not rows:
        return tuple(torch.empty((0,), dtype=torch.long) for _ in range(width))
    return tuple(
        torch.tensor([int(row[column]) for row in rows], dtype=torch.long)
        for column in range(width)
    )


def build_soft_core_chemistry_objective(
    session: DockingScoringSession,
    *,
    soft_steric_weight: float = 40.0,
    soft_steric_scale: float = 0.95,
    soft_steric_gradient_saturation: float = 1.0,
    vdw_attraction_weight: float = 1.0,
) -> Callable[[torch.Tensor], P0ObjectiveSample]:
    """Return a smooth soft-core differentiable chemistry refinement guide.

    The steric term replaces the hard LJ/penetration wall with a bounded-
    gradient soft repulsion plus dispersion attraction, while retaining the
    scorer-v1 feature context (electrostatics, directional H-bonds, polar and
    hydrophobic contacts, internal ligand strain and weak pocket prior).  This
    objective is a refinement guide only; final scoring uses the real
    ``ChemistryPoseScorerV1.score_terms`` and final hard-core refinement uses
    ``docking_scoring.build_chemistry_objective``.
    """

    if not isinstance(session, DockingScoringSession):
        raise TypeError("session must be DockingScoringSession")
    if not math.isfinite(float(soft_steric_weight)) or soft_steric_weight < 0.0:
        raise ValueError("soft_steric_weight must be finite and non-negative")
    if not math.isfinite(float(soft_steric_scale)) or soft_steric_scale <= 0.0:
        raise ValueError("soft_steric_scale must be finite and positive")
    if (
        not math.isfinite(float(soft_steric_gradient_saturation))
        or soft_steric_gradient_saturation <= 0.0
    ):
        raise ValueError("soft_steric_gradient_saturation must be positive")
    if not math.isfinite(float(vdw_attraction_weight)) or vdw_attraction_weight < 0.0:
        raise ValueError("vdw_attraction_weight must be finite and non-negative")

    validity = session.authority.validity_context
    if not isinstance(validity, ElementAwarePoseValidityContext):
        raise TypeError("scoring session requires element-aware validity context")
    context = session.context
    config = session.scorer.config
    receptor_coordinates = (
        validity.receptor_coordinates.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    receptor_count = int(receptor_coordinates.shape[0])
    ligand_count = session.ligand_system.atom_count
    if len(context.receptor_atom_types) != receptor_count:
        raise ValueError("scorer receptor context dimensions do not match validity")
    if len(context.ligand_atom_types) != ligand_count:
        raise ValueError("scorer ligand context dimensions do not match ligand")
    ligand_elements = tuple(str(value).upper() for value in validity.ligand_elements)
    receptor_elements = tuple(
        str(value).upper() for value in validity.receptor_elements
    )
    policy = validity.contact_policy
    ligand_radii = torch.tensor(
        [float(policy.radius(element)) for element in validity.ligand_elements],
        dtype=torch.float64,
    )
    receptor_radii = torch.tensor(
        [float(policy.radius(element)) for element in validity.receptor_elements],
        dtype=torch.float64,
    )
    ligand_eps = torch.tensor(
        [_atom_type_epsilon(value) for value in context.ligand_atom_types],
        dtype=torch.float64,
    )
    receptor_eps = torch.tensor(
        [_atom_type_epsilon(value) for value in context.receptor_atom_types],
        dtype=torch.float64,
    )
    ligand_charges = torch.tensor(
        [float(value) for value in context.ligand_partial_charges_e],
        dtype=torch.float64,
    )
    receptor_charges = torch.tensor(
        [float(value) for value in context.receptor_partial_charges_e],
        dtype=torch.float64,
    )
    sigma = ligand_radii[:, None] + receptor_radii[None, :]
    eps_mix = torch.sqrt(ligand_eps[:, None] * receptor_eps[None, :])

    ligand_hydrophobic = torch.zeros(ligand_count, dtype=torch.float64)
    if context.ligand_hydrophobic:
        ligand_hydrophobic[list(context.ligand_hydrophobic)] = 1.0
    receptor_hydrophobic = torch.zeros(receptor_count, dtype=torch.float64)
    if context.receptor_hydrophobic:
        receptor_hydrophobic[list(context.receptor_hydrophobic)] = 1.0
    hydrophobic_mask = ligand_hydrophobic[:, None] * receptor_hydrophobic[None, :]

    ligand_polar = torch.tensor(
        [1.0 if element in _POLAR_ELEMENTS else 0.0 for element in ligand_elements],
        dtype=torch.float64,
    )
    receptor_polar = torch.tensor(
        [
            1.0 if element in _POLAR_ELEMENTS else 0.0
            for element in receptor_elements
        ],
        dtype=torch.float64,
    )
    polar_mask = ligand_polar[:, None] * receptor_polar[None, :]

    ligand_donor_heavy, ligand_donor_hydrogen = _feature_tensor(
        context.ligand_donors, width=2
    )
    receptor_donor_heavy, receptor_donor_hydrogen = _feature_tensor(
        context.receptor_donors, width=2
    )
    receptor_acceptors = torch.tensor(
        [int(value) for value in context.receptor_acceptors], dtype=torch.long
    )
    ligand_acceptors = torch.tensor(
        [int(value) for value in context.ligand_acceptors], dtype=torch.long
    )
    excluded_pairs = {
        tuple(sorted((int(first), int(second))))
        for first, second in validity.excluded_nonbonded_pairs
    }
    nonbonded_mask = torch.zeros((ligand_count, ligand_count), dtype=torch.float64)
    for first in range(ligand_count):
        for second in range(first + 1, ligand_count):
            if (first, second) not in excluded_pairs:
                nonbonded_mask[first, second] = 1.0
                nonbonded_mask[second, first] = 1.0
    ligand_sigma = ligand_radii[:, None] + ligand_radii[None, :]
    ligand_eps_mix = torch.sqrt(ligand_eps[:, None] * ligand_eps[None, :])

    cutoff = float(config.pair_cutoff_angstrom)
    hbond_max = float(config.hbond_distance_max_angstrom)
    hbond_pull_cutoff = min(cutoff, hbond_max + 1.5)
    dielectric = float(config.electrostatic_dielectric)
    pocket_center = (
        session.authority.pocket.center.detach()
        .to(dtype=torch.float64, device="cpu")
        .clone()
        .contiguous()
    )
    pocket_radius = float(session.authority.pocket.radius_angstrom)

    def smooth_window(distance: torch.Tensor) -> torch.Tensor:
        outer_start = 0.6 * cutoff
        scaled = torch.clamp(
            (distance - outer_start) / (cutoff - outer_start), 0.0, 1.0
        )
        return 0.5 * (1.0 + torch.cos(math.pi * scaled))

    def directional_hbond_rewards(
        coordinates: torch.Tensor,
        donor_heavy: torch.Tensor,
        donor_hydrogen: torch.Tensor,
        acceptors: torch.Tensor,
        receptor_side: bool,
    ) -> torch.Tensor:
        if (
            donor_heavy.numel() == 0
            or donor_hydrogen.numel() == 0
            or acceptors.numel() == 0
        ):
            return torch.zeros((), dtype=torch.float64)
        if receptor_side:
            hydrogen = receptor_coordinates[donor_hydrogen]
            donor = receptor_coordinates[donor_heavy]
            acceptor = coordinates[acceptors]
        else:
            hydrogen = coordinates[donor_hydrogen]
            donor = coordinates[donor_heavy]
            acceptor = receptor_coordinates[acceptors]
        vector = acceptor[None, :, :] - hydrogen[:, None, :]
        distance = torch.sqrt((vector * vector).sum(dim=-1) + 1.0e-12)
        first = donor - hydrogen
        first_norm = torch.sqrt((first * first).sum(dim=-1) + 1.0e-12)
        denominator = first_norm[:, None] * distance + 1.0e-12
        cosine = (vector * first[:, None, :]).sum(dim=-1) / denominator
        angular = torch.clamp((-cosine - 0.5) / 0.5, min=0.0, max=1.0)
        radial = torch.clamp(1.0 - distance / hbond_max, min=0.0, max=1.0)
        return (angular * radial).sum()

    def directional_hbond_pull(
        coordinates: torch.Tensor,
        donor_heavy: torch.Tensor,
        donor_hydrogen: torch.Tensor,
        acceptors: torch.Tensor,
        receptor_side: bool,
    ) -> torch.Tensor:
        if (
            donor_heavy.numel() == 0
            or donor_hydrogen.numel() == 0
            or acceptors.numel() == 0
        ):
            return torch.zeros((), dtype=torch.float64)
        if receptor_side:
            hydrogen = receptor_coordinates[donor_hydrogen]
            donor = receptor_coordinates[donor_heavy]
            acceptor = coordinates[acceptors]
        else:
            hydrogen = coordinates[donor_hydrogen]
            donor = coordinates[donor_heavy]
            acceptor = receptor_coordinates[acceptors]
        vector = acceptor[None, :, :] - hydrogen[:, None, :]
        distance = torch.sqrt((vector * vector).sum(dim=-1) + 1.0e-12)
        first = donor - hydrogen
        first_norm = torch.sqrt((first * first).sum(dim=-1) + 1.0e-12)
        denominator = first_norm[:, None] * distance + 1.0e-12
        cosine = (vector * first[:, None, :]).sum(dim=-1) / denominator
        alignment = torch.clamp((1.0 - cosine) * 0.5, min=0.0, max=1.0)
        scaled = torch.clamp(distance / hbond_pull_cutoff, min=0.0, max=1.0)
        radial = 0.5 * (1.0 + torch.cos(math.pi * scaled))
        return (alignment * radial).sum()

    def objective(coordinates: torch.Tensor) -> P0ObjectiveSample:
        if not isinstance(coordinates, torch.Tensor):
            raise TypeError("objective coordinates must be a torch.Tensor")
        if tuple(coordinates.shape) != (ligand_count, 3):
            raise ValueError(
                f"objective coordinates must have shape ({ligand_count},3)"
            )
        working = (
            coordinates.detach()
            .to(dtype=torch.float64, device="cpu")
            .requires_grad_(True)
        )
        # Select the finite receptor-ligand pair list without autograd; pairs
        # beyond the scorer cutoff have exactly zero windowed value and zero
        # gradient, so restricting the differentiable graph to pairs within
        # cutoff preserves objective values/gradients while avoiding dense
        # receptor x ligand reverse-mode work on every refinement step.
        with torch.no_grad():
            query_coordinates = working.detach()
            query_distance_squared = (
                (query_coordinates * query_coordinates).sum(dim=1)[:, None]
                + (receptor_coordinates * receptor_coordinates).sum(dim=1)[None, :]
                - 2.0 * query_coordinates.matmul(receptor_coordinates.transpose(0, 1))
            )
            pair_ligand, pair_receptor = torch.nonzero(
                query_distance_squared <= cutoff * cutoff,
                as_tuple=True,
            )
        delta = working[pair_ligand] - receptor_coordinates[pair_receptor]
        distance_squared = (delta * delta).sum(dim=-1)
        distance = torch.sqrt(distance_squared + 1.0e-12)
        window = smooth_window(distance)
        pair_sigma = ligand_radii[pair_ligand] + receptor_radii[pair_receptor]
        pair_eps = torch.sqrt(ligand_eps[pair_ligand] * receptor_eps[pair_receptor])

        overlap = torch.clamp(soft_steric_scale * pair_sigma - distance, min=0.0)
        repulsion_shape = (overlap * overlap) / (
            soft_steric_gradient_saturation + overlap
        )
        attraction_ratio = torch.clamp(pair_sigma / distance, max=1.0)
        attraction_ratio6 = attraction_ratio**6
        soft_vdw_pair = pair_eps * (
            soft_steric_weight * repulsion_shape
            - vdw_attraction_weight * attraction_ratio6
        )
        vdw_term = float(config.typed_vdw_weight) * (
            soft_vdw_pair * window
        ).sum()

        electrostatic_distance = torch.sqrt(distance_squared + 0.25)
        electrostatic_raw = (
            ligand_charges[pair_ligand] * receptor_charges[pair_receptor]
        ) / (dielectric * electrostatic_distance)
        electrostatic_term = float(config.electrostatics_weight) * (
            electrostatic_raw * window
        ).sum()

        hydrophobic_contact = torch.clamp(
            1.0 - distance / (1.25 * pair_sigma), min=0.0, max=1.0
        )
        pair_hydrophobic = (
            ligand_hydrophobic[pair_ligand] * receptor_hydrophobic[pair_receptor]
        )
        hydrophobic_term = -float(config.hydrophobic_contact_weight) * (
            pair_hydrophobic * hydrophobic_contact * window
        ).sum()

        polar_contact = torch.clamp(
            1.0 - distance / (1.35 * pair_sigma), min=0.0, max=1.0
        )
        pair_polar = ligand_polar[pair_ligand] * receptor_polar[pair_receptor]
        polar_term = -0.25 * float(config.directional_hbond_weight) * (
            pair_polar * polar_contact * window
        ).sum()

        hbond_reward = directional_hbond_rewards(
            working,
            ligand_donor_heavy,
            ligand_donor_hydrogen,
            receptor_acceptors,
            receptor_side=False,
        ) + directional_hbond_rewards(
            working,
            receptor_donor_heavy,
            receptor_donor_hydrogen,
            ligand_acceptors,
            receptor_side=True,
        )
        hbond_term = -float(config.directional_hbond_weight) * hbond_reward
        hbond_pull_reward = directional_hbond_pull(
            working,
            ligand_donor_heavy,
            ligand_donor_hydrogen,
            receptor_acceptors,
            receptor_side=False,
        ) + directional_hbond_pull(
            working,
            receptor_donor_heavy,
            receptor_donor_hydrogen,
            ligand_acceptors,
            receptor_side=True,
        )
        hbond_pull_term = (
            -0.35 * float(config.directional_hbond_weight) * hbond_pull_reward
        )

        ligand_delta = working[:, None, :] - working[None, :, :]
        ligand_distance_squared = (ligand_delta * ligand_delta).sum(dim=-1)
        ligand_distance = torch.sqrt(ligand_distance_squared + 1.0e-12)
        ligand_overlap = torch.clamp(
            soft_steric_scale * ligand_sigma - ligand_distance, min=0.0
        )
        ligand_repulsion_shape = (ligand_overlap * ligand_overlap) / (
            soft_steric_gradient_saturation + ligand_overlap
        )
        ligand_attraction_ratio = torch.clamp(
            ligand_sigma / ligand_distance, max=1.0
        )
        ligand_soft_pair = ligand_eps_mix * (
            0.5 * soft_steric_weight * ligand_repulsion_shape
            - vdw_attraction_weight * ligand_attraction_ratio**6
        )
        ligand_strain_term = float(config.ligand_strain_weight) * (
            ligand_soft_pair * nonbonded_mask
        ).sum()

        centroid = working.mean(dim=0)
        centroid_distance = torch.sqrt(
            ((centroid - pocket_center) ** 2).sum() + 1.0e-12
        )
        pocket_term = float(config.weak_pocket_prior_weight) * (
            centroid_distance / pocket_radius
        ) ** 2

        energy = (
            vdw_term
            + electrostatic_term
            + hydrophobic_term
            + polar_term
            + hbond_term
            + hbond_pull_term
            + ligand_strain_term
            + pocket_term
        )
        if not bool(torch.isfinite(energy).detach().all().item()):
            raise ValueError("soft-core chemistry refinement objective is not finite")
        (gradient,) = torch.autograd.grad(energy, working)
        if not bool(torch.isfinite(gradient).detach().all().item()):
            raise ValueError(
                "soft-core chemistry refinement gradient is not finite"
            )
        return P0ObjectiveSample(
            value=float(energy.detach().item()),
            gradient=gradient.detach().to(dtype=torch.float64, device="cpu"),
        )

    return objective


__all__ = [
    "BestEvaluatedTracker",
    "COARSE_BACKEND_ID",
    "COARSE_BUDGET",
    "COARSE_CANDIDATE_COUNT",
    "COARSE_TOP_POOL_SIZE",
    "CoarseCandidate",
    "CoarseSearchResult",
    "DIVERSITY_FALLBACK_THRESHOLDS",
    "DIVERSITY_RMSD_ANGSTROM",
    "FINE_CANDIDATE_COUNT",
    "MAX_MULTI_CONFORMERS",
    "MULTI_CONFORMER_COARSE_CANDIDATE_MIN",
    "MULTI_CONFORMER_COARSE_CANDIDATE_MAX",
    "MULTI_CONFORMER_FINE_CANDIDATE_MIN",
    "MULTI_CONFORMER_FINE_CANDIDATE_MAX",
    "SEARCH_BACKEND_ID",
    "SEARCH_SEED",
    "build_soft_core_chemistry_objective",
    "generate_coarse_candidates",
    "generate_coarse_to_fine_candidates",
    "score_coarse_poses",
]
