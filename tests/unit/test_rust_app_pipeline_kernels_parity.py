"""Synthetic parity tests for 13-13-W2 app docking pipeline/scoring kernels."""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import numpy as np
import pytest

from betelgeuze_app import docking_pipeline as dp
from betelgeuze_app import docking_scoring as ds

ROOT = Path(__file__).resolve().parents[2]
ENV_APP = "BETELGEUZE_DISABLE_RUST_APP_PIPELINE"
ENV_VARS = (
    ENV_APP,
    "BETELGEUZE_DISABLE_RUST_APP",
    "BETELGEUZE_DISABLE_RUST",
)


@pytest.fixture(autouse=True)
def _restore_env():
    saved = {name: os.environ.get(name) for name in ENV_VARS}
    for name in ENV_VARS:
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
    module = dp._rust_app_pipeline_module(function_name)
    if module is None:
        pytest.skip(f"native kernel {function_name} unavailable")
    return module


def _python_dedup(poses, rmsd_threshold, centroid_threshold, max_count):
    centroids = [pose.mean(axis=0) for pose in poses]
    selected = []
    for index, pose in enumerate(poses):
        if len(selected) >= max_count:
            break
        accepted = True
        for other in selected:
            value = float(
                np.sqrt(np.mean(np.sum((pose - poses[other]) ** 2, axis=1)))
            )
            if value < rmsd_threshold:
                accepted = False
                break
            distance = float(
                np.linalg.norm(centroids[index] - centroids[other])
            )
            if centroid_threshold != float("inf") and distance < centroid_threshold:
                accepted = False
                break
        if accepted:
            selected.append(index)
    return selected


def _python_centroid_filter(centroids, threshold, max_count):
    selected = []
    for index, row in enumerate(centroids):
        if len(selected) >= max_count:
            break
        if all(
            float(np.linalg.norm(row - centroids[other])) >= threshold
            for other in selected
        ):
            selected.append(index)
    return selected


def _python_residue_filter(coords, center, atom_indices, offsets, residue_ids, crop_radius):
    distances = np.linalg.norm(coords - center, axis=1)
    selected = []
    minimums = []
    best = None
    for residue_pos, residue_id in enumerate(residue_ids):
        start = offsets[residue_pos]
        stop = offsets[residue_pos + 1]
        if stop <= start:
            minimums.append(float("inf"))
            continue
        minimum = min(float(distances[atom_indices[pos]]) for pos in range(start, stop))
        minimums.append(minimum)
        if minimum <= crop_radius + 1.0e-12:
            selected.append(int(residue_id))
        candidate = (minimum, int(residue_id))
        if best is None or candidate < best:
            best = candidate
    if not selected:
        selected = [best[1]]
    return selected, minimums


def _python_nonbonded_mask(atom_count, excluded_pairs):
    mask = np.zeros((atom_count, atom_count), dtype=np.float64)
    excluded = {tuple(sorted((int(a), int(b)))) for a, b in excluded_pairs}
    for first in range(atom_count):
        for second in range(first + 1, atom_count):
            if (first, second) not in excluded:
                mask[first, second] = 1.0
    return mask


def test_native_toggle_and_missing_symbol_fallback(monkeypatch) -> None:
    monkeypatch.setenv(ENV_APP, "1")
    assert dp._rust_app_pipeline_module("app_rank_evaluated") is None
    assert ds._rust_app_pipeline_module("app_nonbonded_mask") is None
    monkeypatch.delenv(ENV_APP, raising=False)
    monkeypatch.setattr(
        ds.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError(name)),
    )
    assert ds._rust_app_pipeline_module("app_nonbonded_mask") is None


def test_pairwise_rmsd_and_centroid_filter_parity() -> None:
    native = _native("app_pairwise_rmsd_centroid_filter")
    rng = np.random.default_rng(20270103)
    base = rng.normal(size=(6, 3))
    poses = np.asarray(
        [
            base,
            base + 0.05,
            base + np.asarray([2.0, 0.0, 0.0]),
            base + np.asarray([0.04, 0.0, 0.0]),
            base + np.asarray([0.0, 2.5, 0.0]),
            base + np.asarray([2.0, 0.0, 0.0]),
        ],
        dtype=np.float64,
    )
    for rmsd_threshold, centroid_threshold, max_count in (
        (0.75, float("inf"), 10),
        (0.75, 1.0, 10),
        (0.0, float("inf"), 10),
        (0.75, float("inf"), 1),
        (0.75, float("inf"), 0),
    ):
        observed = [
            int(value)
            for value in np.asarray(
                native.app_pairwise_rmsd_centroid_filter(
                    poses, rmsd_threshold, centroid_threshold, max_count
                )
            ).tolist()
        ]
        expected = _python_dedup(
            poses, rmsd_threshold, centroid_threshold, max_count
        )
        assert observed == expected, (
            rmsd_threshold,
            centroid_threshold,
            max_count,
            observed,
            expected,
        )
    # Boundary: identical RMSD exactly at threshold accepts (>=).
    boundary = np.asarray(
        [base, base + np.asarray([0.75, 0.0, 0.0])], dtype=np.float64
    )
    observed = [
        int(value)
        for value in np.asarray(
            native.app_pairwise_rmsd_centroid_filter(
                boundary, 0.75, float("inf"), 10
            )
        ).tolist()
    ]
    assert observed == _python_dedup(boundary, 0.75, float("inf"), 10)
    # Single and empty inputs.
    single = np.asarray([base], dtype=np.float64)
    assert [
        int(value)
        for value in np.asarray(
            native.app_pairwise_rmsd_centroid_filter(
                single, 0.75, float("inf"), 10
            )
        ).tolist()
    ] == [0]
    empty = np.zeros((0, 6, 3), dtype=np.float64)
    assert (
        np.asarray(
            native.app_pairwise_rmsd_centroid_filter(
                empty, 0.75, float("inf"), 10
            )
        ).tolist()
        == []
    )
    # Centroid-only filter parity.
    centroids = np.asarray(
        [[0, 0, 0], [0.1, 0, 0], [1.0, 0, 0], [1.1, 0, 0], [5.0, 0, 0]],
        dtype=np.float64,
    )
    for threshold, max_count in ((0.5, 10), (0.0, 10), (2.0, 2)):
        observed = [
            int(value)
            for value in np.asarray(
                native.app_pairwise_centroid_filter(
                    centroids, threshold, max_count
                )
            ).tolist()
        ]
        assert observed == _python_centroid_filter(
            centroids, threshold, max_count
        )


def test_ranking_kernels_and_pipeline_helper_parity() -> None:
    native = _native("app_rank_evaluated")
    items = [
        {"validity": {"valid": True}, "score": 1.0, "candidate_id": "b"},
        {"validity": {"valid": True}, "score": 1.0, "candidate_id": "a"},
        {"validity": {"valid": False}, "score": 0.0, "candidate_id": "c"},
        {"validity": {"valid": True}, "score": 2.0, "candidate_id": "d"},
        {"validity": {"valid": True}, "score": float("inf"), "candidate_id": "e"},
        {"validity": {"valid": False}, "score": 0.0, "candidate_id": "a"},
    ]
    valid_flags = np.asarray(
        [1 if item["validity"]["valid"] else 0 for item in items],
        dtype=np.uint8,
    )
    scores = np.asarray([item["score"] for item in items], dtype=np.float64)
    candidate_ids = [item["candidate_id"] for item in items]
    observed = [
        int(value)
        for value in np.asarray(
            native.app_rank_evaluated(valid_flags, scores, candidate_ids)
        ).tolist()
    ]
    expected = sorted(
        range(len(items)),
        key=lambda index: (
            0 if items[index]["validity"]["valid"] else 1,
            items[index]["score"],
            items[index]["candidate_id"],
        ),
    )
    assert observed == expected
    # Pipeline helper native vs forced Python fallback.
    native_items = [dict(item) for item in items]
    dp._sort_poses_native(native_items)
    os.environ[ENV_APP] = "1"
    python_items = [dict(item) for item in items]
    dp._sort_poses_native(python_items)
    os.environ.pop(ENV_APP, None)
    assert [item["candidate_id"] for item in native_items] == [
        item["candidate_id"] for item in python_items
    ]
    # Stereoisomer ranking with ties on validity/score and isomer index.
    stereoisomer = _native("app_rank_stereoisomer")
    ranking_scores = np.asarray([1.0, 1.0, 1.0, 0.5], dtype=np.float64)
    isomers = np.asarray([1, 0, 0, 0], dtype=np.int64)
    ids = ["a", "b", "c", "d"]
    flags = np.asarray([1, 1, 1, 1], dtype=np.uint8)
    observed = [
        int(value)
        for value in np.asarray(
            stereoisomer.app_rank_stereoisomer(
                flags, ranking_scores, isomers, ids
            )
        ).tolist()
    ]
    expected = sorted(
        range(4),
        key=lambda index: (
            0,
            float(ranking_scores[index]),
            int(isomers[index]),
            ids[index],
        ),
    )
    assert observed == expected
    # Empty ranking.
    assert (
        np.asarray(
            native.app_rank_evaluated(
                np.zeros(0, dtype=np.uint8),
                np.zeros(0, dtype=np.float64),
                [],
            )
        ).tolist()
        == []
    )


def test_combine_scores_and_rescore_helper_parity() -> None:
    native = _native("app_combine_scores")
    base = np.asarray([1.0, 2.0, -3.5, 0.0, 1.0e12], dtype=np.float64)
    delta = np.asarray([0.5, -0.25, 1.0, 0.0, -1.0e12], dtype=np.float64)
    observed = np.asarray(native.app_combine_scores(base, delta))
    np.testing.assert_allclose(observed, base + delta, atol=1e-12, rtol=0.0)
    items = [{"score": float(value)} for value in base]
    combined = dp._combined_rescore_scores(items, delta)
    assert combined is not None
    np.testing.assert_allclose(combined, base + delta, atol=1e-12, rtol=0.0)
    os.environ[ENV_APP] = "1"
    assert dp._combined_rescore_scores(items, delta) is None
    os.environ.pop(ENV_APP, None)


def test_residue_distance_filter_parity() -> None:
    native = _native("app_residue_distance_filter")
    coords = np.asarray(
        [
            [0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0],
            [5.0, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [10.5, 0.0, 0.0],
            [20.0, 0.0, 0.0],
        ],
        dtype=np.float64,
    )
    center = np.asarray([0.0, 0.0, 0.0], dtype=np.float64)
    atom_indices = np.asarray([0, 1, 2, 3, 4, 5], dtype=np.int64)
    offsets = np.asarray([0, 2, 3, 5, 6], dtype=np.int64)
    residue_ids = np.asarray([10, 11, 12, 13], dtype=np.int64)
    for crop_radius in (4.0, 11.0, 1.0):
        selected_ids, minimums = native.app_residue_distance_filter(
            coords, center, atom_indices, offsets, residue_ids, crop_radius
        )
        observed_ids = [int(v) for v in np.asarray(selected_ids).tolist()]
        observed_min = [float(v) for v in np.asarray(minimums).tolist()]
        expected_ids, expected_min = _python_residue_filter(
            coords, center, atom_indices, offsets, residue_ids, crop_radius
        )
        assert observed_ids == expected_ids
        assert len(observed_min) == len(expected_min)
        for left, right in zip(observed_min, expected_min):
            if math.isinf(right):
                assert math.isinf(left)
            else:
                assert abs(left - right) <= 1e-12
    # Empty residue range handling.
    offsets_with_empty = np.asarray([0, 2, 2, 3, 5, 6], dtype=np.int64)
    residue_ids_with_empty = np.asarray([10, 99, 11, 12, 13], dtype=np.int64)
    selected_ids, minimums = native.app_residue_distance_filter(
        coords,
        center,
        atom_indices,
        offsets_with_empty,
        residue_ids_with_empty,
        4.0,
    )
    expected_ids, expected_min = _python_residue_filter(
        coords,
        center,
        atom_indices,
        offsets_with_empty,
        residue_ids_with_empty,
        4.0,
    )
    assert [int(v) for v in np.asarray(selected_ids).tolist()] == expected_ids
    for left, right in zip(np.asarray(minimums).tolist(), expected_min):
        if math.isinf(right):
            assert math.isinf(left)
        else:
            assert abs(float(left) - right) <= 1e-12


def test_nonbonded_mask_parity() -> None:
    native = _native("app_nonbonded_mask")
    for atom_count, excluded in (
        (5, [(0, 1), (1, 2), (2, 3), (3, 4)]),
        (4, []),
        (6, [(0, 5), (1, 4), (2, 3)]),
        (0, []),
    ):
        excluded_i = np.asarray([pair[0] for pair in excluded], dtype=np.int64)
        excluded_j = np.asarray([pair[1] for pair in excluded], dtype=np.int64)
        observed = np.asarray(
            native.app_nonbonded_mask(atom_count, excluded_i, excluded_j)
        )
        expected = _python_nonbonded_mask(atom_count, excluded)
        np.testing.assert_array_equal(observed, expected)
        assert observed.shape == (atom_count, atom_count)
