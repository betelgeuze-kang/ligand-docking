import json
import pytest
from betelgeuze_engine_v2.docking.pose_geometry import (
    GeometryRow,
    PoseGeometryError,
    SnapshotIdentityV3,
    assemble_v3_snapshot,
    geometry_manifest_sha256,
    load_geometry_export,
    pose_offsets,
)


def _row(oi=0, ci=0, key="0:0:-1:-1"):
    return {
        "orientation_index": oi,
        "combination_index": ci,
        "candidate_key": key,
        "heavy_centroid": [1.0, 2.0, 3.0],
        "coordinates_angstrom": [[1.0, 2.0, 3.0], [2.0, 2.0, 3.0], [3.0, 2.0, 3.0]],
        "geometry_sha256": "a" * 64,
        "atom_count": 3,
    }


def test_load_and_offsets_use_native_centroid_only():
    rows = load_geometry_export([json.dumps(_row())])
    offsets = pose_offsets(rows[0], [0, 1])
    assert offsets == ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0))


def test_rejects_duplicate_and_atom_count_mismatch():
    with pytest.raises(PoseGeometryError):
        load_geometry_export([json.dumps(_row()), json.dumps(_row())])
    bad = _row(); bad["atom_count"] = 4
    with pytest.raises(PoseGeometryError):
        load_geometry_export([json.dumps(bad)])
    bad = _row(); bad["coordinates_angstrom"][0][0] = float("nan")
    with pytest.raises(PoseGeometryError):
        load_geometry_export([json.dumps(bad)])


def test_assemble_v3_snapshot_is_deterministic_and_manifest_bound():
    rows = load_geometry_export([json.dumps(_row())])
    identity = SnapshotIdentityV3(
        input_sha256="1" * 64,
        config_sha256="2" * 64,
        universe_sha256="3" * 64,
        centroid_sha256="4" * 64,
        constraintspace_sha256="5" * 64,
        geometry_manifest_sha256=geometry_manifest_sha256(rows),
    )
    text = assemble_v3_snapshot(identity, rows, {(0, 0): 0})
    assert text == assemble_v3_snapshot(identity, rows, {(0, 0): 0})
    assert "snapshot_version 3\n" in text
    assert "geometry_manifest_sha256 " + identity.geometry_manifest_sha256 in text
    assert "0 0 0 -1 1.000000000000 2.000000000000 3.000000000000 0:0:-1:-1 " + "a" * 64 in text


def test_assemble_rejects_wrong_manifest_and_missing_status():
    rows = load_geometry_export([json.dumps(_row())])
    identity = SnapshotIdentityV3("1"*64, "2"*64, "3"*64, "4"*64, "5"*64, "b"*64)
    with pytest.raises(PoseGeometryError):
        assemble_v3_snapshot(identity, rows, {(0, 0): 0})
    good = SnapshotIdentityV3("1"*64, "2"*64, "3"*64, "4"*64, "5"*64, geometry_manifest_sha256(rows))
    with pytest.raises(PoseGeometryError):
        assemble_v3_snapshot(good, rows, {})


def test_freeze_cs_identity_is_canonical_and_detects_tamper():
    from betelgeuze_engine_v2.docking.pose_geometry import freeze_cs_identity, require_frozen_cs_identity
    args = dict(
        input_identity="1"*64, receptor_coordinates_sha256="2"*64,
        receptor_atom_order_sha256="3"*64, receptor_active_mask_sha256="4"*64,
        receptor_sigma_sha256="5"*64, ligand_atom_order_sha256="6"*64,
        ligand_heavy_mask_sha256="7"*64, ligand_sigma_sha256="8"*64,
        pocket_region_sha256="9"*64, provider_source_sha256="a"*64,
        provider_config_sha256="b"*64,
    )
    frozen = freeze_cs_identity(**args)
    require_frozen_cs_identity(frozen, frozen["identity_sha256"])
    tampered = dict(frozen); tampered["constraints"] = {"F1": {"threshold": 0.9}}
    with pytest.raises(PoseGeometryError):
        require_frozen_cs_identity(tampered, frozen["identity_sha256"])
