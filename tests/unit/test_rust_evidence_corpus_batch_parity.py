"""Synthetic parity tests for 13-16-W2 evidence/corpus batch kernels."""

from __future__ import annotations

import math
import os

import numpy as np
import pytest

from betelgeuze_engine_v2.docking import pipeline_candidate_evidence_v2 as ev
from betelgeuze_engine_v2.molecular import mmcif_nonpoly_preparation_corpus as mc

ENV = "BETELGEUZE_DISABLE_RUST_EVIDENCE_CORPUS"


@pytest.fixture(autouse=True)
def _restore_env():
    names = (ENV, "BETELGEUZE_DISABLE_RUST_EVIDENCE", "BETELGEUZE_DISABLE_RUST")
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


def test_toggle_and_missing_fallback(monkeypatch) -> None:
    monkeypatch.setenv(ENV, "1")
    assert ev._evidence_corpus_native_module("evidence_rank_order") is None
    assert mc._evidence_corpus_native_module("evidence_label_counts") is None
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.setattr(
        mc.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError(name)),
    )
    assert mc._evidence_corpus_native_module("evidence_label_counts") is None


def test_evidence_rank_order_parity() -> None:
    _native("evidence_rank_order")
    rng = np.random.default_rng(20270116)
    scores = rng.integers(-4, 5, size=64).astype(np.float64) * 0.25
    slot_indices = np.arange(64, dtype=np.int64)
    hashes = [f"{index:064x}" for index in rng.permutation(64)]
    eligible = (rng.random(64) > 0.15).astype(np.uint8)
    valid = (rng.random(64) > 0.4).astype(np.uint8)
    os.environ.pop(ENV, None)
    primary, valid_order = ev._native_rank_orders(
        scores, slot_indices, hashes, eligible, valid
    )
    os.environ[ENV] = "1"
    assert ev._native_rank_orders(scores, slot_indices, hashes, eligible, valid) is None
    os.environ.pop(ENV, None)
    expected_primary = sorted(
        (index for index in range(64) if eligible[index]),
        key=lambda index: (float(scores[index]), int(slot_indices[index]), hashes[index]),
    )
    expected_valid = [index for index in expected_primary if valid[index]]
    assert primary == expected_primary
    assert valid_order == expected_valid
    # Empty eligibility.
    empty = ev._native_rank_orders(
        scores,
        slot_indices,
        hashes,
        np.zeros(64, dtype=np.uint8),
        valid,
    )
    assert empty == ([], [])


def test_label_counts_and_dedupe_parity() -> None:
    _native("evidence_label_counts")
    _native("corpus_dedupe_strings_preserve_order")
    labels = ["b", "a", "b", "c", "a", "b"]
    expected = {"a": 2, "b": 3, "c": 1}
    os.environ.pop(ENV, None)
    native_counts = mc._native_label_counts(labels)
    os.environ[ENV] = "1"
    assert mc._native_label_counts(labels) is None
    os.environ.pop(ENV, None)
    assert native_counts == expected
    assert mc._native_label_counts([]) == {}
    values = ["x", "y", "x", "z", "y", "x"]
    os.environ.pop(ENV, None)
    native_dedupe = mc._dedupe_strings_preserve_order(values)
    os.environ[ENV] = "1"
    python_dedupe = mc._dedupe_strings_preserve_order(values)
    os.environ.pop(ENV, None)
    assert native_dedupe == ["x", "y", "z"] == python_dedupe
    assert mc._dedupe_strings_preserve_order([]) == []


def _python_distance_matrix(coords):
    n = coords.shape[0]
    out = np.zeros((n, n), dtype=np.float64)
    for i in range(n):
        for j in range(n):
            out[i, j] = math.dist(coords[i], coords[j])
    return out


def _python_contact(poses, receptor, ligand_radii, receptor_radii, cutoff):
    mins = []
    clashes = []
    for pose in poses:
        best = float("inf")
        count = 0
        for i in range(pose.shape[0]):
            for j in range(receptor.shape[0]):
                distance = math.dist(pose[i], receptor[j])
                if distance < best:
                    best = distance
                if distance < cutoff * (ligand_radii[i] + receptor_radii[j]):
                    count += 1
        mins.append(best)
        clashes.append(count)
    return np.asarray(mins), np.asarray(clashes)


def test_geometry_kernels_parity() -> None:
    _native("evidence_corpus_pairwise_distance_matrix")
    _native("evidence_corpus_contact_clash_filter")
    _native("evidence_corpus_component_cluster_select")
    rng = np.random.default_rng(20270117)
    coords = rng.normal(scale=4.0, size=(32, 3))
    os.environ.pop(ENV, None)
    native_matrix = mc.corpus_atom_distance_matrix(coords)
    os.environ[ENV] = "1"
    python_matrix = mc.corpus_atom_distance_matrix(coords)
    os.environ.pop(ENV, None)
    np.testing.assert_allclose(
        native_matrix, _python_distance_matrix(coords), atol=1e-12, rtol=0.0
    )
    np.testing.assert_allclose(native_matrix, python_matrix, atol=1e-12, rtol=0.0)
    poses = rng.normal(scale=3.0, size=(12, 8, 3))
    receptor = rng.normal(scale=4.0, size=(14, 3))
    ligand_radii = np.full(8, 1.7)
    receptor_radii = np.full(14, 1.7)
    os.environ.pop(ENV, None)
    native_mins, native_clashes = mc.corpus_atom_contact_filter(
        poses, receptor, ligand_radii, receptor_radii, cutoff=0.75
    )
    os.environ[ENV] = "1"
    python_mins, python_clashes = mc.corpus_atom_contact_filter(
        poses, receptor, ligand_radii, receptor_radii, cutoff=0.75
    )
    os.environ.pop(ENV, None)
    expected_mins, expected_clashes = _python_contact(
        poses, receptor, ligand_radii, receptor_radii, 0.75
    )
    np.testing.assert_allclose(native_mins, expected_mins, atol=1e-12, rtol=0.0)
    np.testing.assert_array_equal(native_clashes, expected_clashes)
    np.testing.assert_allclose(python_mins, expected_mins, atol=1e-12, rtol=0.0)
    np.testing.assert_array_equal(python_clashes, expected_clashes)
    # Component cluster greedy selection with boundary, single and empty inputs.
    for threshold, max_count in ((1.0, 5), (0.0, 10), (100.0, 3), (1.0, 0)):
        os.environ.pop(ENV, None)
        native_selected = mc.corpus_atom_component_cluster_select(
            coords, threshold=threshold, max_count=max_count
        )
        os.environ[ENV] = "1"
        python_selected = mc.corpus_atom_component_cluster_select(
            coords, threshold=threshold, max_count=max_count
        )
        os.environ.pop(ENV, None)
        expected = []
        for index in range(coords.shape[0]):
            if len(expected) >= max_count:
                break
            if all(
                math.dist(coords[index], coords[other]) >= threshold
                for other in expected
            ):
                expected.append(index)
        assert native_selected == expected == python_selected
    empty_coords = np.zeros((0, 3), dtype=np.float64)
    assert mc.corpus_atom_component_cluster_select(
        empty_coords, threshold=1.0, max_count=5
    ) == []
    single = mc.corpus_atom_component_cluster_select(
        coords[:1], threshold=1.0, max_count=5
    )
    assert single == [0]
