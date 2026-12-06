"""Pose-aware ConstraintSpace geometry contract (C1-G/C1-I).

Placement Core is the only producer of atom coordinates.  This module projects an
actual placed pose into the immutable geometry that the ConstraintSpace adapter
must evaluate.  It deliberately performs no rotation, translation or placement of
its own: offsets are always ``x_i - centroid(heavy)`` and a geometry digest binds
the full placed pose, atom order, mask and candidate identity.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Iterable, Sequence

import numpy as np

SCHEMA_ID = "betelgeuze.pose_geometry/1.0.0"
SNAPSHOT_SCHEMA_ID = "betelgeuze.constraint_snapshot/3.0.0"
SNAPSHOT_SCHEMA_V2 = "betelgeuze.constraint_snapshot/2.0.0"
TOLERANCE_ANGSTROM = 1.0e-6

class PoseGeometryError(ValueError):
    """Raised when a pose geometry violates the C1-G contract."""


def _canonical_float(value: float) -> str:
    value = float(value)
    if not np.isfinite(value):
        raise PoseGeometryError("pose geometry contains a non-finite coordinate")
    return format(value, ".12f")


def _sha256(value: object) -> str:
    body = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return sha256(body.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class PoseGeometry:
    """Immutable, orientation-bound geometry for one candidate pose."""

    candidate_key: str
    orientation_index: int
    combination_index: int
    conformer_id: str
    atom_coordinates_angstrom: tuple[tuple[float, float, float], ...]
    atomic_numbers: tuple[int, ...]
    heavy_indices: tuple[int, ...]
    heavy_centroid_angstrom: tuple[float, float, float]
    atom_offsets_angstrom: tuple[tuple[float, float, float], ...]
    geometry_sha256: str
    schema_id: str = SCHEMA_ID

    def to_dict(self) -> dict:
        return {
            "schema_id": self.schema_id,
            "candidate_key": self.candidate_key,
            "orientation_index": self.orientation_index,
            "combination_index": self.combination_index,
            "conformer_id": self.conformer_id,
            "atom_coordinates_angstrom": [list(row) for row in self.atom_coordinates_angstrom],
            "atomic_numbers": list(self.atomic_numbers),
            "heavy_indices": list(self.heavy_indices),
            "heavy_centroid_angstrom": list(self.heavy_centroid_angstrom),
            "atom_offsets_angstrom": [list(row) for row in self.atom_offsets_angstrom],
            "geometry_sha256": self.geometry_sha256,
        }

    def dedup_identity(self) -> str:
        """Geometry identity used for cache/snapshot deduplication."""
        return _sha256(
            {
                "schema_id": self.schema_id,
                "candidate_key": self.candidate_key,
                "conformer_id": self.conformer_id,
                "orientation_index": self.orientation_index,
                "combination_index": self.combination_index,
                "atomic_numbers": list(self.atomic_numbers),
                "heavy_indices": list(self.heavy_indices),
                "geometry_sha256": self.geometry_sha256,
            }
        )


def build_pose_geometry(
    *,
    candidate_key: str,
    orientation_index: int,
    combination_index: int,
    coordinates_angstrom: Sequence[Sequence[float]],
    atomic_numbers: Sequence[int],
    heavy_indices: Sequence[int],
    conformer_id: str = "default",
) -> PoseGeometry:
    """Project an already-placed pose; never computes a transform itself."""
    if not candidate_key or not isinstance(candidate_key, str):
        raise PoseGeometryError("candidate_key must be a non-empty string")
    if orientation_index < 0 or combination_index < 0:
        raise PoseGeometryError("orientation/combination indices must be non-negative")
    coords = np.asarray(coordinates_angstrom, dtype=float)
    if coords.ndim != 2 or coords.shape[1] != 3 or coords.shape[0] == 0:
        raise PoseGeometryError("coordinates must be a non-empty (N,3) array")
    if not np.isfinite(coords).all():
        raise PoseGeometryError("coordinates must be finite")
    numbers = tuple(int(value) for value in atomic_numbers)
    if len(numbers) != coords.shape[0]:
        raise PoseGeometryError("atomic_numbers length must equal atom count")
    if any(value < 1 or value > 118 for value in numbers):
        raise PoseGeometryError("atomic_numbers must be in 1..=118")
    heavy = tuple(int(value) for value in heavy_indices)
    if not heavy:
        raise PoseGeometryError("heavy_indices must be non-empty")
    if any(value < 0 or value >= coords.shape[0] for value in heavy):
        raise PoseGeometryError("heavy_indices out of range")
    if list(heavy) != sorted(set(heavy)):
        raise PoseGeometryError("heavy_indices must be strictly increasing")
    expected_heavy = tuple(index for index, number in enumerate(numbers) if number > 1)
    if heavy != expected_heavy:
        raise PoseGeometryError("heavy_indices must equal the atomic-number heavy set")
    centroid = coords[list(heavy)].mean(axis=0)
    offsets = coords - centroid
    body = {
        "schema_id": SCHEMA_ID,
        "candidate_key": candidate_key,
        "orientation_index": int(orientation_index),
        "combination_index": int(combination_index),
        "conformer_id": conformer_id,
        "atoms": [
            [_canonical_float(value) for value in row] for row in coords.tolist()
        ],
        "atomic_numbers": list(numbers),
        "heavy_indices": list(heavy),
        "heavy_centroid": [_canonical_float(value) for value in centroid.tolist()],
    }
    digest = _sha256(body)
    return PoseGeometry(
        candidate_key=candidate_key,
        orientation_index=int(orientation_index),
        combination_index=int(combination_index),
        conformer_id=conformer_id,
        atom_coordinates_angstrom=tuple(tuple(float(v) for v in row) for row in coords.tolist()),
        atomic_numbers=numbers,
        heavy_indices=heavy,
        heavy_centroid_angstrom=tuple(float(v) for v in centroid.tolist()),
        atom_offsets_angstrom=tuple(tuple(float(v) for v in row) for row in offsets.tolist()),
        geometry_sha256=digest,
    )


def assert_pose_geometry_matches(
    geometry: PoseGeometry,
    *,
    coordinates_angstrom: Sequence[Sequence[float]],
    tolerance_angstrom: float = TOLERANCE_ANGSTROM,
) -> None:
    """Independent per-atom parity check against a materialized placement pose."""
    actual = np.asarray(coordinates_angstrom, dtype=float)
    recorded = np.asarray(geometry.atom_coordinates_angstrom, dtype=float)
    if actual.shape != recorded.shape or not np.isfinite(actual).all():
        raise PoseGeometryError("pose parity shape/finite mismatch")
    error = float(np.linalg.norm(actual - recorded, axis=1).max())
    if error > tolerance_angstrom:
        raise PoseGeometryError(f"pose atom parity error {error} > {tolerance_angstrom}")


def require_snapshot_identity_v3(identity: dict) -> None:
    """Reject centroid-only or otherwise incomplete snapshot identities."""
    schema = identity.get("schema_id")
    if schema == SNAPSHOT_SCHEMA_V2 or schema != SNAPSHOT_SCHEMA_ID:
        raise PoseGeometryError(
            f"snapshot identity must be {SNAPSHOT_SCHEMA_ID}; got {schema!r}"
        )
    required = {
        "candidate_key",
        "conformer_id",
        "geometry_sha256",
        "dedup_identity",
        "sigma_descriptor_sha256",
        "pocket_region_sha256",
        "provider_config_sha256",
        "geometry_manifest_sha256",
    }
    missing = sorted(required - set(identity))
    if missing:
        raise PoseGeometryError(f"snapshot identity missing fields: {missing}")


def sigma_descriptor_sha256(
    atomic_numbers: Sequence[int], sigma_angstrom: Sequence[float]
) -> str:
    """Bind sigma values to the same atom ordering used by PoseGeometry."""
    numbers = tuple(int(value) for value in atomic_numbers)
    sigma = np.asarray(sigma_angstrom, dtype=float)
    if sigma.ndim != 1 or len(sigma) != len(numbers):
        raise PoseGeometryError("sigma length must equal atom count")
    if not np.isfinite(sigma).all() or (sigma <= 0.0).any():
        raise PoseGeometryError("sigma values must be finite and positive")
    return _sha256(
        {
            "schema_id": "betelgeuze.sigma_descriptor/1.0.0",
            "atomic_numbers": list(numbers),
            "sigma_angstrom": [_canonical_float(value) for value in sigma.tolist()],
        }
    )


def snapshot_identity_v3(
    geometry: PoseGeometry,
    *,
    sigma_descriptor_sha256: str,
    pocket_region_sha256: str,
    provider_config_sha256: str,
    geometry_manifest_sha256: str,
) -> dict:
    for value in (
        sigma_descriptor_sha256,
        pocket_region_sha256,
        provider_config_sha256,
        geometry_manifest_sha256,
    ):
        if not isinstance(value, str) or len(value) != 64:
            raise PoseGeometryError("snapshot identity hashes must be 64-char hex")
    identity = {
        "schema_id": SNAPSHOT_SCHEMA_ID,
        "candidate_key": geometry.candidate_key,
        "conformer_id": geometry.conformer_id,
        "orientation_index": geometry.orientation_index,
        "combination_index": geometry.combination_index,
        "heavy_centroid_angstrom": list(geometry.heavy_centroid_angstrom),
        "geometry_sha256": geometry.geometry_sha256,
        "dedup_identity": geometry.dedup_identity(),
        "sigma_descriptor_sha256": sigma_descriptor_sha256,
        "pocket_region_sha256": pocket_region_sha256,
        "provider_config_sha256": provider_config_sha256,
        "geometry_manifest_sha256": geometry_manifest_sha256,
    }
    require_snapshot_identity_v3(identity)
    return identity
