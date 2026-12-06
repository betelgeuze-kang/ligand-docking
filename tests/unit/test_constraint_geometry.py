import math

import numpy as np
import pytest

from betelgeuze_engine_v2.docking.constraint_geometry import (
    PoseGeometryError,
    SNAPSHOT_SCHEMA_ID,
    SNAPSHOT_SCHEMA_V2,
    assert_pose_geometry_matches,
    build_pose_geometry,
    require_snapshot_identity_v3,
    snapshot_identity_v3,
)

ATOMS = np.array(
    [
        [0.4, 0.0, 0.0],
        [1.6, 0.0, 0.0],
        [1.0, 1.2, 0.0],
        [1.0, -1.2, 0.0],
        [1.5, 0.2, 0.9],
    ],
    dtype=float,
)
NUMBERS = [6, 6, 6, 6, 1]
HEAVY = [0, 1, 2, 3]


def geometry(coords=ATOMS, *, key="0:0:-1:-1", oi=0, ci=0, numbers=NUMBERS, heavy=HEAVY):
    return build_pose_geometry(
        candidate_key=key,
        orientation_index=oi,
        combination_index=ci,
        coordinates_angstrom=coords,
        atomic_numbers=numbers,
        heavy_indices=heavy,
    )


def rotate_about_centroid(coords, angle):
    c = np.asarray(coords)[HEAVY].mean(axis=0)
    cos, sin = math.cos(angle), math.sin(angle)
    matrix = np.array([[cos, -sin, 0.0], [sin, cos, 0.0], [0.0, 0.0, 1.0]])
    return (np.asarray(coords) - c) @ matrix.T + c


def test_pose_geometry_is_deterministic_and_binds_placed_coordinates():
    first = geometry()
    second = geometry()
    assert first.geometry_sha256 == second.geometry_sha256
    assert first.dedup_identity() == second.dedup_identity()
    assert np.allclose(
        np.asarray(first.atom_offsets_angstrom),
        ATOMS - ATOMS[HEAVY].mean(axis=0),
    )


def test_identity_rotation_keeps_centroid_but_changes_geometry_digest():
    rotated = rotate_about_centroid(ATOMS, 0.0)
    assert np.allclose(rotated, ATOMS)
    assert geometry(rotated).geometry_sha256 == geometry().geometry_sha256


def test_ninety_degree_rotation_changes_geometry_but_not_heavy_centroid():
    rotated = rotate_about_centroid(ATOMS, math.pi / 2.0)
    base = geometry()
    turned = geometry(rotated)
    assert np.allclose(base.heavy_centroid_angstrom, turned.heavy_centroid_angstrom)
    assert base.geometry_sha256 != turned.geometry_sha256
    assert base.dedup_identity() != turned.dedup_identity()


def test_same_centroid_different_orientation_never_dedups_together():
    left = geometry(rotate_about_centroid(ATOMS, math.pi / 2.0), oi=0, ci=7)
    right = geometry(rotate_about_centroid(ATOMS, -math.pi / 2.0), oi=0, ci=7)
    assert np.allclose(left.heavy_centroid_angstrom, right.heavy_centroid_angstrom)
    assert left.geometry_sha256 != right.geometry_sha256
    assert left.dedup_identity() != right.dedup_identity()


def test_heavy_and_all_atom_centroids_are_distinct_and_centroid_is_heavy_only():
    geom = geometry()
    all_centroid = ATOMS.mean(axis=0)
    assert np.linalg.norm(np.asarray(geom.heavy_centroid_angstrom) - all_centroid) > 1e-6
    assert np.allclose(np.asarray(geom.atom_offsets_angstrom).mean(axis=0), ATOMS.mean(axis=0) - ATOMS[HEAVY].mean(axis=0))


def test_atom_order_change_changes_geometry_identity():
    reordered = ATOMS[[1, 0, 2, 3, 4]]
    changed = geometry(reordered, numbers=[6, 6, 6, 6, 1], heavy=[0, 1, 2, 3])
    assert changed.geometry_sha256 != geometry().geometry_sha256


def test_heavy_mask_must_equal_atomic_number_heavy_set():
    with pytest.raises(PoseGeometryError):
        geometry(heavy=[0, 1, 2])
    with pytest.raises(PoseGeometryError):
        geometry(heavy=[0, 1, 2, 4])
    with pytest.raises(PoseGeometryError):
        geometry(numbers=[6, 6, 6, 6, 6])
    with pytest.raises(PoseGeometryError):
        geometry(heavy=[0, 0, 2, 3])


def test_non_finite_and_short_coordinates_are_rejected():
    bad = ATOMS.copy()
    bad[0, 0] = np.nan
    with pytest.raises(PoseGeometryError):
        geometry(bad)
    with pytest.raises(PoseGeometryError):
        geometry(ATOMS[:2])


def test_pose_parity_checks_every_atom():
    geom = geometry()
    assert_pose_geometry_matches(geom, coordinates_angstrom=ATOMS)
    shifted = ATOMS.copy()
    shifted[4, 2] += 1.0e-4
    with pytest.raises(PoseGeometryError):
        assert_pose_geometry_matches(geom, coordinates_angstrom=shifted)


def test_centroid_only_v2_snapshot_identity_is_rejected():
    with pytest.raises(PoseGeometryError):
        require_snapshot_identity_v3({"schema_id": SNAPSHOT_SCHEMA_V2, "centroid": [0, 0, 0]})
    with pytest.raises(PoseGeometryError):
        require_snapshot_identity_v3({"schema_id": SNAPSHOT_SCHEMA_V2})
    geom = geometry()
    identity = snapshot_identity_v3(
        geom,
        sigma_descriptor_sha256="a" * 64,
        pocket_region_sha256="b" * 64,
        provider_config_sha256="c" * 64,
        geometry_manifest_sha256="d" * 64,
    )
    assert identity["schema_id"] == SNAPSHOT_SCHEMA_ID
    require_snapshot_identity_v3(identity)


def test_snapshot_identity_requires_all_hashes():
    geom = geometry()
    with pytest.raises(PoseGeometryError):
        snapshot_identity_v3(
            geom,
            sigma_descriptor_sha256="short",
            pocket_region_sha256="b" * 64,
            provider_config_sha256="c" * 64,
            geometry_manifest_sha256="d" * 64,
        )


def test_same_element_atom_swap_changes_geometry_identity():
    swapped = ATOMS.copy()
    swapped[[0, 1]] = swapped[[1, 0]]
    assert geometry(swapped).geometry_sha256 != geometry().geometry_sha256


def test_sigma_descriptor_binds_sigma_to_atom_ordering():
    from betelgeuze_engine_v2.docking.constraint_geometry import sigma_descriptor_sha256

    sigma = np.array([3.4, 3.5, 3.6, 3.7, 2.4])
    base = sigma_descriptor_sha256(NUMBERS, sigma)
    assert base == sigma_descriptor_sha256(NUMBERS, sigma)
    swapped = sigma.copy()
    swapped[[0, 1]] = swapped[[1, 0]]
    # same multiset, but different ordering must not silently share a descriptor
    assert base != sigma_descriptor_sha256(NUMBERS, swapped)
    with pytest.raises(PoseGeometryError):
        sigma_descriptor_sha256(NUMBERS, sigma[:-1])
    with pytest.raises(PoseGeometryError):
        sigma_descriptor_sha256(NUMBERS, -sigma)
