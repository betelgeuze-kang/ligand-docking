"""Synthetic parity tests for 13-15-W2 search/proposal batch kernels."""

from __future__ import annotations

import math
import os
from pathlib import Path
import sys

import numpy as np
import pytest
import torch

from betelgeuze_app import docking_search as ds
from betelgeuze_engine_v2.docking import mixed64_proposal_producer_v3 as mp

ROOT = Path(__file__).resolve().parents[2]
ENV_SEARCH = "BETELGEUZE_DISABLE_RUST_SEARCH_PROPOSAL"


@pytest.fixture(autouse=True)
def _restore_env():
    names = (
        ENV_SEARCH,
        "BETELGEUZE_DISABLE_RUST_SEARCH",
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


def _python_rmsd_matrix(poses: np.ndarray, heavy: np.ndarray) -> np.ndarray:
    heavy_poses = poses[:, heavy, :]
    count = heavy_poses.shape[0]
    out = np.zeros((count, count), dtype=np.float64)
    for i in range(count):
        for j in range(count):
            out[i, j] = math.sqrt(
                float(np.mean(np.sum((heavy_poses[i] - heavy_poses[j]) ** 2, axis=1)))
            )
    return out


def _python_greedy(order, poses, heavy, threshold, count):
    selected = []
    for index in order:
        if len(selected) >= count:
            break
        accepted = True
        for other in selected:
            value = math.sqrt(
                float(
                    np.mean(
                        np.sum(
                            (poses[index][heavy] - poses[other][heavy]) ** 2,
                            axis=1,
                        )
                    )
                )
            )
            if value < threshold - 1.0e-12:
                accepted = False
                break
        if accepted:
            selected.append(int(index))
    return selected


def _python_relation(value: float, center: np.ndarray, cutoff: float) -> tuple[float, int]:
    return value, int(value < cutoff)


def _python_contact(poses, receptor, ligand_radii, receptor_radii, cutoff):
    mins = []
    clashes = []
    for pose in poses:
        best = float("inf")
        clash_count = 0
        for i in range(pose.shape[0]):
            for j in range(receptor.shape[0]):
                distance = float(np.linalg.norm(pose[i] - receptor[j]))
                if distance < best:
                    best = distance
                if distance < cutoff * (ligand_radii[i] + receptor_radii[j]):
                    clash_count += 1
        mins.append(best)
        clashes.append(clash_count)
    return np.asarray(mins), np.asarray(clashes)


def test_native_toggle_and_missing_fallback(monkeypatch) -> None:
    monkeypatch.setenv(ENV_SEARCH, "1")
    assert ds._search_proposal_native_module("search_proposal_rank_top_k") is None
    assert mp._search_proposal_native_module("search_proposal_rank_top_k") is None
    monkeypatch.delenv(ENV_SEARCH, raising=False)
    monkeypatch.setattr(
        ds.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError(name)),
    )
    assert ds._search_proposal_native_module("search_proposal_rank_top_k") is None


def test_rigid_transform_batch_parity(monkeypatch: pytest.MonkeyPatch) -> None:
    _native("search_proposal_rigid_transform_batch")
    rng = np.random.default_rng(20270115)
    default_threshold = ds._RIGID_TRANSFORM_NATIVE_MIN_WORK
    for batch, atoms in ((7, 5), (1, 3), (0, 4)):
        centered = rng.normal(size=(batch, atoms, 3))
        # Arbitrary orthogonal rotations via QR.
        rotations = []
        for _ in range(batch):
            q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
            if np.linalg.det(q) < 0:
                q[:, 0] *= -1
            rotations.append(q)
        rotations = np.asarray(rotations, dtype=np.float64).reshape(batch, 3, 3)
        translations = rng.normal(size=(batch, 3))
        centered_t = torch.tensor(centered, dtype=torch.float64)
        rot_t = torch.tensor(rotations, dtype=torch.float64)
        trans_t = torch.tensor(translations, dtype=torch.float64)
        # Default cross-threshold guard: small batches stay on the torch path.
        monkeypatch.setattr(
            ds, "_RIGID_TRANSFORM_NATIVE_MIN_WORK", default_threshold
        )
        os.environ.pop(ENV_SEARCH, None)
        assert ds._rigid_transform_batch(centered_t, rot_t, trans_t) is None
        monkeypatch.setattr(ds, "_RIGID_TRANSFORM_NATIVE_MIN_WORK", 0)
        os.environ.pop(ENV_SEARCH, None)
        native = ds._rigid_transform_batch(centered_t, rot_t, trans_t)
        os.environ[ENV_SEARCH] = "1"
        fallback = ds._rigid_transform_batch(centered_t, rot_t, trans_t)
        os.environ.pop(ENV_SEARCH, None)
        assert native is not None
        assert fallback is None
        expected = np.einsum("bij,bnj->bni", rotations, centered) + translations[:, None, :]
        np.testing.assert_allclose(
            native.numpy(), expected, atol=1e-12, rtol=0.0
        )
    # Threshold boundary: work == threshold uses native, threshold-1 falls back.
    batch, atoms = 8, 16
    work = batch * atoms
    centered = rng.normal(size=(batch, atoms, 3))
    rotations = np.tile(np.eye(3), (batch, 1, 1))
    translations = rng.normal(size=(batch, 3))
    centered_t = torch.tensor(centered, dtype=torch.float64)
    rot_t = torch.tensor(rotations, dtype=torch.float64)
    trans_t = torch.tensor(translations, dtype=torch.float64)
    os.environ.pop(ENV_SEARCH, None)
    monkeypatch.setattr(
        ds, "_RIGID_TRANSFORM_NATIVE_MIN_WORK", max(0, work - 1)
    )
    assert ds._rigid_transform_batch(centered_t, rot_t, trans_t) is not None
    monkeypatch.setattr(ds, "_RIGID_TRANSFORM_NATIVE_MIN_WORK", work + 1)
    assert ds._rigid_transform_batch(centered_t, rot_t, trans_t) is None


def test_heavy_rmsd_and_greedy_selection_parity() -> None:
    _native("search_proposal_heavy_rmsd_matrix")
    _native("search_proposal_greedy_diverse_selection")
    rng = np.random.default_rng(20270116)
    poses = rng.normal(size=(24, 6, 3))
    heavy = np.asarray([0, 1, 3], dtype=np.int64)
    coords_t = torch.tensor(poses, dtype=torch.float64)
    os.environ.pop(ENV_SEARCH, None)
    native_matrix = ds._heavy_rmsd_matrix(coords_t, heavy)
    expected_matrix = _python_rmsd_matrix(poses, heavy)
    np.testing.assert_allclose(
        native_matrix.numpy(), expected_matrix, atol=1e-12, rtol=0.0
    )
    # Single and empty batches.
    single = rng.normal(size=(1, 6, 3))
    np.testing.assert_allclose(
        ds._heavy_rmsd_matrix(
            torch.tensor(single, dtype=torch.float64), heavy
        ).numpy(),
        _python_rmsd_matrix(single, heavy),
        atol=1e-12,
        rtol=0.0,
    )
    empty = np.zeros((0, 6, 3), dtype=np.float64)
    empty_matrix = ds._heavy_rmsd_matrix(
        torch.tensor(empty, dtype=torch.float64), heavy
    )
    assert tuple(empty_matrix.shape) == (0, 0)
    order = [int(value) for value in rng.permutation(24)]
    for threshold, count in (
        (0.5, 5),
        (0.0, 8),
        (1.0e9, 3),
        (0.5, 0),
        (0.5, 100),
    ):
        os.environ.pop(ENV_SEARCH, None)
        native_selected = ds._greedy_diverse_selection(
            order, coords_t, heavy, threshold=threshold, count=count
        )
        os.environ[ENV_SEARCH] = "1"
        python_selected = _python_greedy(
            order, poses, heavy, threshold, count
        )
        os.environ.pop(ENV_SEARCH, None)
        assert native_selected == python_selected
    assert ds._greedy_diverse_selection([], coords_t, heavy, threshold=0.5, count=5) == []


def test_rank_top_k_and_fallback_parity() -> None:
    _native("search_proposal_rank_top_k")
    scores = torch.tensor(
        [3.0, 1.0, 1.0, 2.0, -1.5, 1.0], dtype=torch.float64
    )
    expected_full = sorted(
        range(len(scores)),
        key=lambda index: (float(scores[index].item()), index),
    )
    for top_k in (0, 1, 3, len(scores), len(scores) + 5):
        os.environ.pop(ENV_SEARCH, None)
        native_order = ds._rank_top_k_indices(scores, top_k)
        os.environ[ENV_SEARCH] = "1"
        fallback_order = ds._rank_top_k_indices(scores, top_k)
        os.environ.pop(ENV_SEARCH, None)
        assert native_order == expected_full[:top_k]
        assert fallback_order is None
    # NaN scores fall back safely.
    nan_scores = torch.tensor([1.0, float("nan"), 0.0], dtype=torch.float64)
    os.environ.pop(ENV_SEARCH, None)
    assert ds._rank_top_k_indices(nan_scores, 3) is None
    # Empty scores.
    empty_scores = torch.zeros(0, dtype=torch.float64)
    assert ds._rank_top_k_indices(empty_scores, 3) == []


def test_contact_metrics_parity() -> None:
    _native("search_proposal_contact_metrics")
    rng = np.random.default_rng(20270117)
    poses = rng.normal(scale=3.0, size=(9, 7, 3))
    receptor = rng.normal(scale=4.0, size=(11, 3))
    ligand_radii = np.full(7, 1.7)
    receptor_radii = np.full(11, 1.7)
    cutoff = 0.75
    native = _native("search_proposal_contact_metrics")
    mins, clashes = native.search_proposal_contact_metrics(
        poses, receptor, ligand_radii, receptor_radii, cutoff
    )
    expected_mins, expected_clashes = _python_contact(
        poses, receptor, ligand_radii, receptor_radii, cutoff
    )
    np.testing.assert_allclose(
        np.asarray(mins), expected_mins, atol=1e-12, rtol=0.0
    )
    np.testing.assert_array_equal(np.asarray(clashes), expected_clashes)


def test_producer_slot_order_and_docking_search_integration_toggle() -> None:
    _native("search_proposal_rank_top_k")
    # Producer helper falls back to identity when the toggle is set.
    class _Slot:
        def __init__(self, index):
            self.slot_index = index

    class _Allocation:
        def __init__(self):
            self.slots = [_Slot(index) for index in (0, 1, 2, 3)]

    allocation = _Allocation()
    os.environ.pop(ENV_SEARCH, None)
    assert mp._slot_order(allocation) == [0, 1, 2, 3]
    os.environ[ENV_SEARCH] = "1"
    assert mp._slot_order(allocation) == [0, 1, 2, 3]
    os.environ.pop(ENV_SEARCH, None)
    # Docking search helpers expose native vs fallback behavior.
    coords = torch.tensor(
        np.random.default_rng(20270118).normal(size=(8, 5, 3)),
        dtype=torch.float64,
    )
    heavy = [0, 1, 2]
    os.environ.pop(ENV_SEARCH, None)
    native_rmsd = ds._heavy_rmsd_matrix(coords, heavy)
    os.environ[ENV_SEARCH] = "1"
    python_rmsd = ds._heavy_rmsd_matrix(coords, heavy)
    os.environ.pop(ENV_SEARCH, None)
    np.testing.assert_allclose(
        native_rmsd.numpy(), python_rmsd.numpy(), atol=1e-12, rtol=0.0
    )


def test_search_v2_dual_anchor_cluster_and_ledger_kernel_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from betelgeuze_engine_v2.docking import search_v2 as sv2

    _native("search_proposal_dual_anchor_count")
    _native("search_proposal_cluster_size_aggregate")
    _native("search_proposal_ledger_category_counts")
    rng = np.random.default_rng(20270119)
    ligand = rng.normal(size=(6, 3))
    surface = rng.normal(size=(8, 3))
    # Make one zero-length anchor pair to exercise the <=1e-12 filter.
    ligand[3] = ligand[1]
    singles = [(ligand_index, surface_index) for ligand_index in range(6) for surface_index in range(8)]
    ligand_indices = np.asarray([pair[0] for pair in singles], dtype=np.int64)
    surface_indices = np.asarray([pair[1] for pair in singles], dtype=np.int64)
    native_dual = _native("search_proposal_dual_anchor_count")
    for tolerance in (0.0, 0.5, 3.0):
        single_count, dual_count = native_dual.search_proposal_dual_anchor_count(
            ligand,
            surface,
            ligand_indices,
            surface_indices,
            tolerance,
            1_000_000,
        )
        expected_dual = 0
        for left in range(len(singles)):
            left_lig, left_surf = singles[left]
            for right in range(left + 1, len(singles)):
                right_lig, right_surf = singles[right]
                if left_lig == right_lig or left_surf == right_surf:
                    continue
                sd = float(np.linalg.norm(ligand[left_lig] - ligand[right_lig]))
                td = float(np.linalg.norm(surface[left_surf] - surface[right_surf]))
                if sd <= 1.0e-12 or td <= 1.0e-12 or abs(sd - td) > tolerance:
                    continue
                expected_dual += 1
        assert int(single_count) == len(singles)
        assert int(dual_count) == expected_dual
    # Empty compatible list.
    assert native_dual.search_proposal_dual_anchor_count(
        ligand,
        surface,
        np.zeros(0, dtype=np.int64),
        np.zeros(0, dtype=np.int64),
        0.5,
        100,
    ) == (0, 0)
    # Capacity overflow fails closed.
    with pytest.raises(ValueError, match="composite hard cap"):
        native_dual.search_proposal_dual_anchor_count(
            ligand,
            surface,
            ligand_indices,
            surface_indices,
            1000.0,
            0,
        )

    # Cluster size aggregation native vs fallback helper.
    cluster_ids = np.asarray([-1, 1, 2, 1, 3, 1, 2, 3, 3], dtype=np.int64)
    top_ids = np.asarray([1, 2, 3, 4, -1], dtype=np.int64)
    native_cluster = _native("search_proposal_cluster_size_aggregate")
    observed = [
        int(value)
        for value in np.asarray(
            native_cluster.search_proposal_cluster_size_aggregate(
                cluster_ids, top_ids
            )
        ).tolist()
    ]
    assert observed == [3, 2, 3, 0, 0]
    rows = []
    for index, cluster_id in enumerate(cluster_ids.tolist()):
        rows.append(
            type(
                "Row",
                (),
                {"cluster_id": None if cluster_id < 0 else cluster_id},
            )()
        )
    for disabled in (False, True):
        if disabled:
            monkeypatch.setenv(ENV_SEARCH, "1")
        else:
            monkeypatch.delenv(ENV_SEARCH, raising=False)
        assert sv2._cluster_sizes_for_ids(
            rows, [1, 2, 3, 4, None]
        ) == observed
    monkeypatch.delenv(ENV_SEARCH, raising=False)
    # Ledger category counts native vs fallback.
    status_values = sorted(sv2._CORE_STATUS_VALUES)
    reason_values = sorted(sv2._CORE_REASON_VALUES)
    status_keys = [status_values[index % len(status_values)] for index in range(17)]
    reason_keys = [reason_values[index % len(reason_values)] for index in range(17)]
    ledger_rows = [
        type("LedgerRow", (), {"status": status, "reason": reason})()
        for status, reason in zip(status_keys, reason_keys, strict=True)
    ]
    native_ledger = _native("search_proposal_ledger_category_counts")
    expected_status = {
        value: sum(row.status == value for row in ledger_rows)
        for value in sv2._CORE_STATUS_VALUES
    }
    expected_reason = {
        value: sum(row.reason == value for row in ledger_rows)
        for value in sv2._CORE_REASON_VALUES
    }
    for disabled in (False, True):
        if disabled:
            monkeypatch.setenv(ENV_SEARCH, "1")
        else:
            monkeypatch.delenv(ENV_SEARCH, raising=False)
        observed_status, observed_reason = sv2._ledger_category_counts(ledger_rows)
        assert observed_status == expected_status
        assert observed_reason == expected_reason
    monkeypatch.delenv(ENV_SEARCH, raising=False)
    # Empty ledger.
    status_counts, reason_counts = native_ledger.search_proposal_ledger_category_counts(
        np.zeros(0, dtype=np.uint8),
        np.zeros(0, dtype=np.uint8),
        len(status_values),
        len(reason_values),
    )
    assert np.asarray(status_counts).sum() == 0
    assert np.asarray(reason_counts).sum() == 0


def test_docking_search_v2_toggle_and_missing_function_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from betelgeuze_engine_v2.docking import search_v2 as sv2

    for env_name in (
        ENV_SEARCH,
        "BETELGEUZE_DISABLE_RUST_SEARCH",
        "BETELGEUZE_DISABLE_RUST",
    ):
        monkeypatch.setenv(env_name, "1")
        assert sv2._native_search_proposal_function(
            "search_proposal_cluster_size_aggregate"
        ) is None
        monkeypatch.delenv(env_name, raising=False)
    monkeypatch.setattr(
        sv2,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError(name)),
    )
    assert sv2._native_search_proposal_function(
        "search_proposal_cluster_size_aggregate"
    ) is None
