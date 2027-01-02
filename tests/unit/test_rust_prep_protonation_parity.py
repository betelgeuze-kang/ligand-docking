"""Prep/protonation parity tests ported from 20d772b69 (W2-owned subset only).

The original 13-14 file mixed W1 validity-batch tests with W2 prep tests; this
merge preparation keeps only the W2 prep/protonation tests until the W1
validity modules are merged.
"""
from __future__ import annotations

import math
import os

import numpy as np
import pytest

from betelgeuze_app import docking_protonation as dp
from betelgeuze_engine_v2.io import smiles_prep as sp

ENV_PREP = "BETELGEUZE_DISABLE_RUST_PREP_PROTONATION"


@pytest.fixture(autouse=True)
def _restore_env():
    names = (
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
    _native("prep_pairwise_distance_matrix")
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
    pytest.importorskip("rdkit")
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
