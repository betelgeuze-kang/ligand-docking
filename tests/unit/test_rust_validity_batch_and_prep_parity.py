"""Synthetic parity tests for 13-14-W2 validity batch and prep kernels."""

from __future__ import annotations

import math
import os
from pathlib import Path
import sys

import numpy as np
import pytest

from betelgeuze_engine_v2.docking.p0_validity import diagnostics as dg
from betelgeuze_engine_v2.docking.p0_validity import (
    diagnose_pose,
    diagnose_pose_batch,
)
from betelgeuze_engine_v2.docking.p0_validity.diagnostics import (
    ValidityDiagnosticConfig,
)
from betelgeuze_app import docking_protonation as dp
from betelgeuze_engine_v2.io import smiles_prep as sp

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "unit"))
import test_rust_validity_diagnostics_parity as fixture  # noqa: E402

ENV_VALIDITY = "BETELGEUZE_DISABLE_RUST_P0_VALIDITY"
ENV_PREP = "BETELGEUZE_DISABLE_RUST_PREP_PROTONATION"


@pytest.fixture(autouse=True)
def _restore_env():
    names = (
        ENV_VALIDITY,
        "BETELGEUZE_DISABLE_RUST_VALIDITY_DIAGNOSTICS",
        ENV_PREP,
        "BETELGEUZE_DISABLE_RUST_PREP",
        "BETELGEUZE_DISABLE_RUST",
    )
    saved = {name: os.environ.get(name) for name in names}
    for name in names:
        os.environ.pop(name, None)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _native(function_name: str):
    try:
        import betelgeuze_engine_v2_native as native
    except Exception:
        pytest.skip("native extension unavailable")
    function = getattr(native, function_name, None)
    if not callable(function):
        pytest.skip(f"native function {function_name} unavailable")
    return native


def _batch_parity(disable: bool, batch: np.ndarray, kwargs: dict) -> list[dict]:
    if disable:
        os.environ[ENV_VALIDITY] = "1"
    else:
        os.environ.pop(ENV_VALIDITY, None)
    fixture._clear_caches()
    results = diagnose_pose_batch(batch, **kwargs)
    return [
        result.to_dict() if hasattr(result, "to_dict") else result
        for result in results
    ]


def test_batch_validity_parity_normal_clash_boundary_single_empty() -> None:
    _native("p0_validity_batch_sparse")
    base = fixture._synthetic_complex()
    ligand = base["ligand_coordinates"]
    kwargs = {
        "ligand_elements": base["ligand_elements"],
        "ligand_roles": base["ligand_roles"],
        "receptor_coordinates": base["receptor_coordinates"],
        "receptor_elements": base["receptor_elements"],
        "receptor_roles": base["receptor_roles"],
        "bond_pairs": base["bond_pairs"],
    }
    # Normal, shifted, boundary-like, and exact duplicate poses.
    batch = np.asarray(
        [
            ligand,
            ligand + np.asarray([0.5, 0.2, 0.1]),
            ligand + np.asarray([0.0, 0.0, 0.0]),
            ligand + np.asarray([1.0, 0.0, 0.0]),
        ],
        dtype=np.float64,
    )
    disabled = _batch_parity(True, batch, kwargs)
    enabled = _batch_parity(False, batch, kwargs)
    assert len(disabled) == len(enabled) == 4
    for index, (left, right) in enumerate(zip(disabled, enabled)):
        fixture._assert_numeric_parity(left, right, f"pose[{index}]")
    # Single pose batch.
    single_disabled = _batch_parity(True, batch[:1], kwargs)
    single_enabled = _batch_parity(False, batch[:1], kwargs)
    fixture._assert_numeric_parity(
        single_disabled[0], single_enabled[0], "single"
    )
    # Empty batch.
    empty = np.zeros((0, ligand.shape[0], 3), dtype=np.float64)
    assert diagnose_pose_batch(empty, **kwargs) == []
    # Per-pose reference equivalence for the normal pose.
    reference = diagnose_pose(
        batch[0],
        kwargs["ligand_elements"],
        kwargs["receptor_coordinates"],
        kwargs["receptor_elements"],
        ligand_roles=kwargs["ligand_roles"],
        receptor_roles=kwargs["receptor_roles"],
        bond_pairs=kwargs["bond_pairs"],
    ).to_dict()
    fixture._assert_numeric_parity(reference, enabled[0], "normal_reference")


def test_batch_validity_bruteforce_and_toggle_fallback() -> None:
    _native("p0_validity_batch_sparse")
    base = fixture._synthetic_complex()
    ligand = base["ligand_coordinates"]
    batch = np.asarray([ligand, ligand + 0.1], dtype=np.float64)
    kwargs = {
        "ligand_elements": base["ligand_elements"],
        "ligand_roles": base["ligand_roles"],
        "receptor_coordinates": base["receptor_coordinates"],
        "receptor_elements": base["receptor_elements"],
        "receptor_roles": base["receptor_roles"],
        "bond_pairs": base["bond_pairs"],
    }
    # Brute-force algorithm uses per-pose fallback and must match its
    # native-enabled counterpart.
    brute_kwargs = {**kwargs, "algorithm": "brute_force"}
    brute_disabled = _batch_parity(True, batch, brute_kwargs)
    brute_enabled = _batch_parity(False, batch, brute_kwargs)
    for left, right in zip(brute_disabled, brute_enabled):
        fixture._assert_numeric_parity(left, right, "brute_toggle")
    # Forced toggle returns the same results as native.
    os.environ[ENV_VALIDITY] = "1"
    disabled = diagnose_pose_batch(batch, **kwargs)
    os.environ.pop(ENV_VALIDITY, None)
    enabled = diagnose_pose_batch(batch, **kwargs)
    for left, right in zip(disabled, enabled):
        fixture._assert_numeric_parity(
            left.to_dict() if hasattr(left, "to_dict") else left,
            right.to_dict() if hasattr(right, "to_dict") else right,
            "toggle",
        )


def test_prep_distance_kernels_parity() -> None:
    native = _native("prep_pairwise_distance_matrix")
    rng = np.random.default_rng(20270114)
    coords = rng.normal(scale=4.0, size=(17, 3))
    matrix = np.asarray(native.prep_pairwise_distance_matrix(coords))
    expected = np.asarray(
        [
            [math.dist(coords[i], coords[j]) for j in range(len(coords))]
            for i in range(len(coords))
        ],
        dtype=np.float64,
    )
    np.testing.assert_allclose(matrix, expected, atol=1e-12, rtol=0.0)
    first = np.asarray([0, 1, 2, 3, 4, 5], dtype=np.int64)
    second = np.asarray([6, 7, 8, 9, 10, 11], dtype=np.int64)
    bond = np.asarray(native.prep_bond_distances(coords, first, second))
    expected_bond = np.asarray(
        [math.dist(coords[i], coords[j]) for i, j in zip(first, second)],
        dtype=np.float64,
    )
    np.testing.assert_allclose(bond, expected_bond, atol=1e-12, rtol=0.0)
    # Empty bond set.
    empty = np.asarray(
        native.prep_bond_distances(
            coords, np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
        )
    )
    assert empty.shape == (0,)


def _python_graph_within(adjacency: np.ndarray, source: int, target: int, max_bonds: int) -> bool:
    if source == target:
        return True
    visited = {source}
    frontier = {source}
    for _ in range(max_bonds):
        next_frontier: set[int] = set()
        for current in frontier:
            for nxt in np.flatnonzero(adjacency[current]):
                nxt_int = int(nxt)
                if nxt_int == target:
                    return True
                if nxt_int not in visited:
                    visited.add(nxt_int)
                    next_frontier.add(nxt_int)
        if not next_frontier:
            break
        frontier = next_frontier
    return False


def test_prep_graph_batch_parity() -> None:
    native = _native("prep_graph_within_bonds_batch")
    rng = np.random.default_rng(20270115)
    for size in (1, 5, 24):
        adjacency = np.zeros((size, size), dtype=np.uint8)
        for index in range(size - 1):
            if rng.random() < 0.7:
                adjacency[index, index + 1] = 1
                adjacency[index + 1, index] = 1
        for _ in range(size):
            first = int(rng.integers(0, size))
            second = int(rng.integers(0, size))
            if first != second:
                adjacency[first, second] = 1
                adjacency[second, first] = 1
        pairs = [
            (int(rng.integers(0, size)), int(rng.integers(0, size)))
            for _ in range(40)
        ]
        sources = np.asarray([pair[0] for pair in pairs], dtype=np.int64)
        targets = np.asarray([pair[1] for pair in pairs], dtype=np.int64)
        for max_bonds in (0, 1, 3):
            observed = np.asarray(
                native.prep_graph_within_bonds_batch(
                    adjacency, sources, targets, max_bonds
                )
            ).astype(bool)
            expected = np.asarray(
                [
                    _python_graph_within(
                        adjacency, pair[0], pair[1], max_bonds
                    )
                    for pair in pairs
                ]
            )
            np.testing.assert_array_equal(observed, expected)


def test_protonation_and_smiles_prep_integration_toggle() -> None:
    native = _native("prep_pairwise_distance_matrix")
    rng = np.random.default_rng(20270116)
    coords = rng.normal(scale=3.0, size=(12, 3)).tolist()
    os.environ.pop(ENV_PREP, None)
    enabled = dp._pairwise_distance_matrix(coords)
    os.environ[ENV_PREP] = "1"
    disabled = dp._pairwise_distance_matrix(coords)
    os.environ.pop(ENV_PREP, None)
    assert enabled is not None
    assert disabled is None
    expected = np.asarray(
        [
            [math.dist(coords[i], coords[j]) for j in range(len(coords))]
            for i in range(len(coords))
        ]
    )
    np.testing.assert_allclose(enabled, expected, atol=1e-12, rtol=0.0)
    # SMILES prep graph kernel is used when available and matches Python BFS.
    rdkit = pytest.importorskip("rdkit")
    from rdkit import Chem

    mol = Chem.MolFromSmiles("C[NH2+]CCN")
    assert mol is not None
    adjacency = sp._mol_adjacency_matrix(mol)
    assert adjacency.shape == (mol.GetNumAtoms(), mol.GetNumAtoms())
    native_graph = _native("prep_graph_within_bonds_batch")
    amine_indices = [
        int(atom.GetIdx())
        for atom in mol.GetAtoms()
        if int(atom.GetAtomicNum()) == 7
    ]
    assert len(amine_indices) >= 2
    os.environ.pop(ENV_PREP, None)
    enabled_flag = sp._has_proximal_protonated_aliphatic_amine(
        mol, amine_indices[0], amine_indices
    )
    os.environ[ENV_PREP] = "1"
    disabled_flag = sp._has_proximal_protonated_aliphatic_amine(
        mol, amine_indices[0], amine_indices
    )
    os.environ.pop(ENV_PREP, None)
    assert enabled_flag == disabled_flag
    # Direct kernel parity for the same adjacency.
    sources = np.full(len(amine_indices), amine_indices[0], dtype=np.int64)
    targets = np.asarray(amine_indices, dtype=np.int64)
    flags = np.asarray(
        native_graph.prep_graph_within_bonds_batch(
            adjacency, sources, targets, 3
        )
    ).astype(bool)
    expected_flags = np.asarray(
        [
            _python_graph_within(adjacency, amine_indices[0], target, 3)
            for target in amine_indices
        ]
    )
    np.testing.assert_array_equal(flags, expected_flags)


# ---------------------------------------------------------------------------
# Step 13-16: full validity batch parity (128/256/512, clash/boundary/empty).
# ---------------------------------------------------------------------------

ENV_VALIDITY_BATCH = "BETELGEUZE_DISABLE_RUST_P0_VALIDITY_BATCH"


def _validity_batch_payload(pose_count: int):
    base = fixture._synthetic_complex()
    ligand = base["ligand_coordinates"]
    rng = np.random.default_rng(20270116 + pose_count)
    batch = np.stack(
        [
            ligand + rng.normal(scale=0.035, size=ligand.shape)
            for _ in range(pose_count)
        ],
        dtype=np.float64,
    )
    kwargs = {
        "ligand_elements": base["ligand_elements"],
        "ligand_roles": base["ligand_roles"],
        "receptor_coordinates": base["receptor_coordinates"],
        "receptor_elements": base["receptor_elements"],
        "receptor_roles": base["receptor_roles"],
        "bond_pairs": base["bond_pairs"],
    }
    return base, batch, kwargs


@pytest.mark.parametrize("pose_count", [128, 256, 512])
def test_validity_batch_128_256_512_poses_parity(pose_count: int) -> None:
    _native("p0_validity_batch_full")
    _, batch, kwargs = _validity_batch_payload(pose_count)
    disabled = _batch_parity(True, batch, kwargs)
    enabled = _batch_parity(False, batch, kwargs)
    assert len(disabled) == len(enabled) == pose_count
    for index, (left, right) in enumerate(zip(disabled, enabled)):
        fixture._assert_numeric_parity(left, right, f"pose[{index}]")


def test_validity_batch_collision_invalid_boundary_empty_parity() -> None:
    _native("p0_validity_batch_full")
    base, _, kwargs = _validity_batch_payload(8)
    ligand = base["ligand_coordinates"]
    receptor = base["receptor_coordinates"]
    # Exact collision, near-collision, far/clash boundary, exact duplicate.
    near = ligand + (receptor[0] - ligand[3])
    poses = [
        ligand,
        ligand + 0.25,
        near,
        near + 0.02,
        ligand + (receptor[0] * 0.9 - ligand[0]),
        ligand + 20.0,
        ligand.copy(),
        ligand + np.asarray([1.0, 0.0, 0.0]),
    ]
    batch = np.asarray(poses, dtype=np.float64)
    disabled = _batch_parity(True, batch, kwargs)
    enabled = _batch_parity(False, batch, kwargs)
    for index, (left, right) in enumerate(zip(disabled, enabled)):
        fixture._assert_numeric_parity(left, right, f"edge[{index}]")
    # Empty batch is a no-op in both modes.
    empty = np.zeros((0, ligand.shape[0], 3), dtype=np.float64)
    os.environ[ENV_VALIDITY] = "1"
    assert diagnose_pose_batch(empty, **kwargs) == []
    os.environ.pop(ENV_VALIDITY, None)
    assert diagnose_pose_batch(empty, **kwargs) == []
    # Single pose batch.
    single_disabled = _batch_parity(True, batch[:1], kwargs)
    single_enabled = _batch_parity(False, batch[:1], kwargs)
    fixture._assert_numeric_parity(single_disabled[0], single_enabled[0], "single")


def test_validity_batch_only_toggle_matches_full_batch() -> None:
    _native("p0_validity_batch_full")
    _, batch, kwargs = _validity_batch_payload(16)
    fixture._clear_caches()
    os.environ.pop(ENV_VALIDITY, None)
    os.environ.pop(ENV_VALIDITY_BATCH, None)
    enabled = [r.to_dict() for r in diagnose_pose_batch(batch, **kwargs)]
    fixture._clear_caches()
    os.environ[ENV_VALIDITY_BATCH] = "1"
    try:
        legacy = [r.to_dict() for r in diagnose_pose_batch(batch, **kwargs)]
    finally:
        os.environ.pop(ENV_VALIDITY_BATCH, None)
    assert len(enabled) == len(legacy) == 16
    for index, (left, right) in enumerate(zip(legacy, enabled)):
        fixture._assert_numeric_parity(left, right, f"toggle_batch[{index}]")


def test_validity_batch_coordinate_identities_parity() -> None:
    native = _native("p0_validity_batch_coordinate_identities")
    _, batch, _ = _validity_batch_payload(128)
    identities = list(
        native.p0_validity_batch_coordinate_identities(
            batch, dg.P0_COORDINATE_IDENTITY_SCHEMA_ID
        )
    )
    expected = [
        dg.coordinate_identity_sha256(batch[index]) for index in range(len(batch))
    ]
    assert identities == expected
    # Zero / subnormal / signed-zero coverage on a dedicated boundary batch.
    boundary = np.asarray(
        [
            [[0.0, 0.0, 0.0], [-0.0, 0.0, 0.0]],
            [[5.0e-324, 1.0e-310, 1.7976931348623157e308], [-1.25, 0.5, 1.5]],
        ],
        dtype=np.float64,
    )
    assert list(
        native.p0_validity_batch_coordinate_identities(
            boundary, dg.P0_COORDINATE_IDENTITY_SCHEMA_ID
        )
    ) == [
        dg.coordinate_identity_sha256(boundary[index])
        for index in range(len(boundary))
    ]
