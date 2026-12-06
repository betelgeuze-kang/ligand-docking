"""Native pose-geometry consumer and v3 snapshot assembler.

Placement Core (Rust) is the sole source of transforms, centroids and pose
digests. This module never recomputes a rigid transform: it only consumes the
native export rows and assembles the CS-facing offsets and v3 snapshot text.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_ID = "betelgeuze.refinement_trajectory/1.0.0"
SNAPSHOT_VERSION = 3
GEOMETRY_SCHEMA = "pose-geometry-manifest-v1"


class PoseGeometryError(ValueError):
    """Raised when a native geometry export or snapshot identity is invalid."""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class GeometryRow:
    orientation_index: int
    combination_index: int
    candidate_key: str
    heavy_centroid: tuple[float, float, float]
    coordinates_angstrom: tuple[tuple[float, float, float], ...]
    geometry_sha256: str
    atom_count: int


def load_geometry_export(lines: Iterable[str]) -> list[GeometryRow]:
    rows: list[GeometryRow] = []
    seen: set[tuple[int, int, str]] = set()
    for line_number, line in enumerate(lines, 1):
        text = line.strip()
        if not text:
            continue
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as error:
            raise PoseGeometryError(f"line {line_number}: invalid JSON: {error}") from error
        required = {
            "orientation_index",
            "combination_index",
            "candidate_key",
            "heavy_centroid",
            "coordinates_angstrom",
            "geometry_sha256",
            "atom_count",
        }
        if set(raw) != required:
            raise PoseGeometryError(f"line {line_number}: unexpected keys {sorted(set(raw) ^ required)}")
        oi = raw["orientation_index"]
        ci = raw["combination_index"]
        key = raw["candidate_key"]
        digest = raw["geometry_sha256"]
        coords = raw["coordinates_angstrom"]
        if not isinstance(oi, int) or oi < 0 or not isinstance(ci, int) or ci < 0:
            raise PoseGeometryError(f"line {line_number}: invalid indices")
        if not isinstance(key, str) or not key:
            raise PoseGeometryError(f"line {line_number}: invalid candidate_key")
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest.lower()):
            raise PoseGeometryError(f"line {line_number}: invalid geometry_sha256")
        if not isinstance(coords, list) or not coords:
            raise PoseGeometryError(f"line {line_number}: coordinates must be a non-empty list")
        if raw["atom_count"] != len(coords):
            raise PoseGeometryError(f"line {line_number}: atom_count mismatch")
        points: list[tuple[float, float, float]] = []
        for point in coords:
            if not isinstance(point, list) or len(point) != 3:
                raise PoseGeometryError(f"line {line_number}: coordinate must be [x,y,z]")
            values = tuple(float(v) for v in point)
            if not all(math.isfinite(v) for v in values):
                raise PoseGeometryError(f"line {line_number}: non-finite coordinate")
            points.append(values)  # type: ignore[arg-type]
        centroid = tuple(float(v) for v in raw["heavy_centroid"])
        if len(centroid) != 3 or not all(math.isfinite(v) for v in centroid):
            raise PoseGeometryError(f"line {line_number}: invalid heavy centroid")
        identity = (oi, ci, key)
        if identity in seen:
            raise PoseGeometryError(f"line {line_number}: duplicate candidate row")
        seen.add(identity)
        rows.append(
            GeometryRow(
                orientation_index=oi,
                combination_index=ci,
                candidate_key=key,
                heavy_centroid=centroid,  # type: ignore[arg-type]
                coordinates_angstrom=tuple(points),
                geometry_sha256=digest.lower(),
                atom_count=len(points),
            )
        )
    if not rows:
        raise PoseGeometryError("geometry export is empty")
    return rows


def pose_offsets(row: GeometryRow, heavy_indices: Sequence[int]) -> tuple[tuple[float, float, float], ...]:
    """Return CS offsets relative to the native heavy centroid.

    The native export already contains the fully placed coordinates, so this is
    a subtraction only. No rotation is applied here.
    """
    if not heavy_indices:
        raise PoseGeometryError("heavy_indices must be non-empty")
    count = len(row.coordinates_angstrom)
    if any(index < 0 or index >= count for index in heavy_indices):
        raise PoseGeometryError("heavy index out of range")
    cx, cy, cz = row.heavy_centroid
    return tuple(
        (
            row.coordinates_angstrom[index][0] - cx,
            row.coordinates_angstrom[index][1] - cy,
            row.coordinates_angstrom[index][2] - cz,
        )
        for index in heavy_indices
    )


@dataclass(frozen=True)
class SnapshotIdentityV3:
    input_sha256: str
    config_sha256: str
    universe_sha256: str
    centroid_sha256: str
    constraintspace_sha256: str
    geometry_manifest_sha256: str

    def headers(self) -> str:
        return (
            f"identity_input {self.input_sha256}\n"
            f"identity_config {self.config_sha256}\n"
            f"identity_universe {self.universe_sha256}\n"
            f"identity_centroid {self.centroid_sha256}\n"
            f"identity_constraintspace {self.constraintspace_sha256}\n"
            f"geometry_manifest_sha256 {self.geometry_manifest_sha256}"
        )


def geometry_manifest_sha256(rows: Sequence[GeometryRow]) -> str:
    body = "\n".join(
        f"{row.orientation_index} {row.combination_index} {row.candidate_key} {row.geometry_sha256}"
        for row in rows
    )
    return _sha256_text(f"{GEOMETRY_SCHEMA}\n{body}")


def assemble_v3_snapshot(
    identity: SnapshotIdentityV3,
    rows: Sequence[GeometryRow],
    statuses: Mapping[tuple[int, int], int],
    region_ids: Mapping[tuple[int, int], int] | None = None,
) -> str:
    """Assemble a deterministic v3 snapshot from native geometry + CS statuses.

    The caller must have produced ``statuses`` by classifying exactly the
    geometry in ``rows``. This function performs no classification.
    """
    if not rows:
        raise PoseGeometryError("cannot assemble an empty snapshot")
    if geometry_manifest_sha256(rows) != identity.geometry_manifest_sha256:
        raise PoseGeometryError("geometry manifest digest does not match the rows")
    payload_rows: list[str] = []
    for row in rows:
        key = (row.orientation_index, row.combination_index)
        if key not in statuses:
            raise PoseGeometryError(f"missing status for {key}")
        status = int(statuses[key])
        if status not in (0, 1, 2, 3):
            raise PoseGeometryError(f"invalid status for {key}")
        region = (region_ids or {}).get(key, -1)
        payload_rows.append(
            f"{row.orientation_index} {row.combination_index} {status} {region} "
            f"{row.heavy_centroid[0]:.12f} {row.heavy_centroid[1]:.12f} {row.heavy_centroid[2]:.12f} "
            f"{row.candidate_key} {row.geometry_sha256}"
        )
    payload = "\n".join(payload_rows)
    digest = _sha256_text(payload)
    return (
        f"snapshot_version {SNAPSHOT_VERSION}\n"
        f"{identity.headers()}\n"
        f"digest {digest}\n"
        f"{payload}\n"
    )


def freeze_cs_identity(
    *,
    input_identity: str,
    receptor_coordinates_sha256: str,
    receptor_atom_order_sha256: str,
    receptor_active_mask_sha256: str,
    receptor_sigma_sha256: str,
    ligand_atom_order_sha256: str,
    ligand_heavy_mask_sha256: str,
    ligand_sigma_sha256: str,
    pocket_region_sha256: str,
    provider_source_sha256: str,
    provider_config_sha256: str,
    f0_threshold_angstrom: float = 0.35,
    f1_threshold: float = 0.8,
    f1_nearest_k: int = 8,
    pocket_spacing_angstrom: float = 0.5,
    pocket_tau: float = 0.0,
) -> dict[str, Any]:
    """Freeze the CS identity before classification.

    The returned manifest is canonical and self-digested. Callers must persist
    it before running the classifier and must pass the same digest to the
    snapshot assembler/consumer.
    """
    manifest = {
        "schema": "pose-aware-cs-config-v1",
        "input_identity": input_identity,
        "receptor": {
            "coordinates_sha256": receptor_coordinates_sha256,
            "atom_order_sha256": receptor_atom_order_sha256,
            "active_mask_sha256": receptor_active_mask_sha256,
            "sigma_sha256": receptor_sigma_sha256,
        },
        "ligand": {
            "atom_order_sha256": ligand_atom_order_sha256,
            "heavy_mask_sha256": ligand_heavy_mask_sha256,
            "sigma_sha256": ligand_sigma_sha256,
        },
        "pocket": {"region_sha256": pocket_region_sha256, "spacing_angstrom": pocket_spacing_angstrom},
        "constraints": {
            "F0": {"atom_scope": "ALL_ATOMS", "threshold_angstrom": f0_threshold_angstrom},
            "F1": {"atom_scope": "HEAVY_ATOMS", "threshold": f1_threshold, "nearest_k": f1_nearest_k},
            "F2": {"representation": "BOX_UNION", "tau": pocket_tau},
        },
        "provider": {
            "source_sha256": provider_source_sha256,
            "configuration_sha256": provider_config_sha256,
        },
    }
    manifest["identity_sha256"] = _sha256_text(_canonical(manifest))
    return manifest


def require_frozen_cs_identity(manifest: Mapping[str, Any], expected_sha256: str) -> None:
    if manifest.get("identity_sha256") != expected_sha256:
        raise PoseGeometryError("frozen CS identity digest mismatch")
    body = {key: value for key, value in manifest.items() if key != "identity_sha256"}
    if _sha256_text(_canonical(body)) != expected_sha256:
        raise PoseGeometryError("frozen CS identity payload digest mismatch")
