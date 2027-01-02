from __future__ import annotations

import math
import sys
import types

import numpy as np
import pandas as pd
import pytest

_native_module = pytest.importorskip("betelgeuze_engine_v2_native")
_REQUIRED_NATIVE_FUNCTIONS = (
    "backmapping_frame_proxy_batch",
    "backmapping_closest_distance_pair",
    "htvs_filter_rank_aggregate",
    "backmapping_clash_relief_batch",
    "backmapping_frame_proxy_batch_general",
)
if not all(
    callable(getattr(_native_module, name, None))
    for name in _REQUIRED_NATIVE_FUNCTIONS
):
    pytest.skip(
        "full backmapping/htvs native kernel set unavailable",
        allow_module_level=True,
    )

from betelgeuze_engine.product.runners import backmapping_scoring as bm  # noqa: E402
from betelgeuze_engine.product.runners import htvs_pipeline as hp  # noqa: E402

ATOL = 1.0e-12


def _set_backmapping_disabled(disabled: bool) -> None:
    for name in bm._RUST_BACKMAPPING_ENV_VARS:
        if disabled:
            bm.os.environ[name] = "1"
        else:
            bm.os.environ.pop(name, None)


def _set_htvs_disabled(disabled: bool) -> None:
    for name in hp._RUST_HTVS_ENV_VARS:
        if disabled:
            hp.os.environ[name] = "1"
        else:
            hp.os.environ.pop(name, None)


@pytest.fixture(autouse=True)
def _restore_toggles():
    yield
    _set_backmapping_disabled(False)
    _set_htvs_disabled(False)


def _assert_arrays_close(
    native: dict[str, np.ndarray],
    python: dict[str, np.ndarray],
    keys: tuple[str, ...],
) -> None:
    assert set(native) == set(python)
    for key in keys:
        left = np.asarray(native[key], dtype=np.float64)
        right = np.asarray(python[key], dtype=np.float64)
        assert left.shape == right.shape, key
        assert np.allclose(left, right, atol=ATOL, rtol=0.0, equal_nan=True), (
            key,
            float(np.nanmax(np.abs(left - right))) if left.size else 0.0,
        )


BATCH_KEYS = (
    "min_distance_A",
    "contact_fraction",
    "contact_count",
    "close_contact_count",
    "clash_count",
    "deltaG_mmpbsa_proxy_kcal_mol",
    "e_vdw",
    "e_polar",
    "e_nonpolar",
    "e_solvation",
)


@pytest.mark.parametrize(
    "protein_atoms,frame_count,ligand_atoms,cutoff",
    [
        (32, 4, 5, 4.2),
        (64, 8, 3, 3.6),
        (16, 1, 2, 4.0),
        (1, 2, 1, 5.0),
    ],
)
def test_backmapping_frame_proxy_batch_native_vs_python(
    monkeypatch: pytest.MonkeyPatch,
    protein_atoms: int,
    frame_count: int,
    ligand_atoms: int,
    cutoff: float,
) -> None:
    rng = np.random.default_rng(20270113 + protein_atoms + frame_count)
    protein = rng.normal(size=(protein_atoms, 3)).astype(np.float32)
    frames = rng.normal(size=(frame_count, ligand_atoms, 3)).astype(np.float32)
    props = {
        "affinity_hint": 0.63,
        "polar_norm": 0.41,
        "logp_norm": 0.27,
        "onsps_norm": 0.12,
    }
    calls = {"count": 0}
    original = bm._native_backmapping_function

    def counting(name: str):
        function = original(name)
        if function is None:
            return None

        def wrapped(*args, **kwargs):
            calls["count"] += 1
            return function(*args, **kwargs)

        return wrapped

    monkeypatch.setattr(bm, "_native_backmapping_function", counting)
    _set_backmapping_disabled(False)
    native = bm._frame_mmpbsa_proxy_batch(
        protein,
        frames,
        props,
        cutoff,
        ligand_model="2bead",
        hbond_onsps_weight=1.0,
    )
    _set_backmapping_disabled(True)
    python = bm._frame_mmpbsa_proxy_batch(
        protein,
        frames,
        props,
        cutoff,
        ligand_model="2bead",
        hbond_onsps_weight=1.0,
    )
    assert calls["count"] >= 1
    _assert_arrays_close(native, python, BATCH_KEYS)
    monkeypatch.setattr(bm, "_native_backmapping_function", original)


def test_backmapping_batch_empty_and_missing_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    props = {
        "affinity_hint": 0.5,
        "polar_norm": 0.0,
        "logp_norm": 0.0,
        "onsps_norm": 0.0,
    }
    empty_protein = np.zeros((0, 3), dtype=np.float32)
    frames = np.zeros((2, 3, 3), dtype=np.float32)
    _set_backmapping_disabled(False)
    native = bm._frame_mmpbsa_proxy_batch(
        empty_protein, frames, props, 4.0, ligand_model="2bead"
    )
    _set_backmapping_disabled(True)
    python = bm._frame_mmpbsa_proxy_batch(
        empty_protein, frames, props, 4.0, ligand_model="2bead"
    )
    _assert_arrays_close(native, python, BATCH_KEYS)
    for key in BATCH_KEYS:
        assert native[key].size == 0

    # Empty ligand frames and missing native symbols must also match.
    empty_frames = np.zeros((0, 3, 3), dtype=np.float32)
    protein = np.ones((3, 3), dtype=np.float32)
    native_empty = bm._frame_mmpbsa_proxy_batch(
        protein, empty_frames, props, 4.0, ligand_model="2bead"
    )
    monkeypatch.setattr(
        bm, "_native_backmapping_function", lambda name: None
    )
    _set_backmapping_disabled(False)
    fallback = bm._frame_mmpbsa_proxy_batch(
        protein, empty_frames, props, 4.0, ligand_model="2bead"
    )
    _assert_arrays_close(native_empty, fallback, BATCH_KEYS)


@pytest.mark.parametrize(
    "protein_atoms,ligand_atoms",
    [(64, 5), (10, 1), (1, 10), (4, 4)],
)
def test_backmapping_closest_distance_pair_parity(
    protein_atoms: int,
    ligand_atoms: int,
) -> None:
    rng = np.random.default_rng(77 + protein_atoms + ligand_atoms)
    protein = rng.normal(size=(protein_atoms, 3)).astype(np.float32)
    ligand = rng.normal(size=(ligand_atoms, 3)).astype(np.float32)
    if protein_atoms == ligand_atoms == 4:
        # Force ties in flattened protein-major/ligand-minor order.
        protein[1] = protein[0]
        ligand[2] = ligand[1]
    _set_backmapping_disabled(False)
    native = bm._closest_distance_pair(protein, ligand)
    _set_backmapping_disabled(True)
    python = bm._closest_distance_pair(protein, ligand)
    assert abs(float(native[0]) - float(python[0])) <= ATOL
    assert np.allclose(native[1], python[1], atol=ATOL, rtol=0.0)
    assert np.allclose(native[2], python[2], atol=ATOL, rtol=0.0)
    empty = bm._closest_distance_pair(
        np.zeros((0, 3), dtype=np.float32), ligand
    )
    assert float(empty[0]) == 999.0
    assert np.array_equal(empty[1], np.zeros(3, dtype=np.float32))


def test_backmapping_clash_relief_parity() -> None:
    rng = np.random.default_rng(1234)
    protein = rng.normal(size=(40, 3)).astype(np.float32)
    ligand = (rng.normal(size=(4, 3)) * 0.5 + protein[0]).astype(np.float32)
    _set_backmapping_disabled(False)
    native_ligand, native_meta = bm._relieve_ligand_clashes(
        protein,
        ligand,
        ligand_model="2bead",
        target_min_distance_A=2.5,
        max_translation_A=1.0,
        max_steps=6,
    )
    _set_backmapping_disabled(True)
    python_ligand, python_meta = bm._relieve_ligand_clashes(
        protein,
        ligand,
        ligand_model="2bead",
        target_min_distance_A=2.5,
        max_translation_A=1.0,
        max_steps=6,
    )
    assert np.allclose(native_ligand, python_ligand, atol=ATOL, rtol=0.0)
    for key in (
        "applied",
        "initial_min_distance_A",
        "repaired_min_distance_A",
        "translation_norm_A",
        "step_count",
    ):
        if isinstance(python_meta[key], bool):
            assert bool(native_meta[key]) == bool(python_meta[key])
        elif isinstance(python_meta[key], int):
            assert int(native_meta[key]) == int(python_meta[key])
        else:
            assert abs(float(native_meta[key]) - float(python_meta[key])) <= ATOL


def test_backmapping_clash_relief_batch_parity_and_empty() -> None:
    rng = np.random.default_rng(4321)
    for frame_count, protein_atoms, ligand_atoms, model_atoms in (
        (0, 8, 4, 4),
        (1, 12, 4, 5),
        (5, 24, 5, 6),
        (12, 40, 6, 6),
    ):
        protein_frames = rng.normal(
            size=(frame_count, protein_atoms, 3)
        ).astype(np.float32)
        ligand_frames = rng.normal(
            size=(frame_count, ligand_atoms, 3)
        ).astype(np.float32)
        model_frames = rng.normal(
            size=(frame_count, model_atoms, 3)
        ).astype(np.float32)
        if frame_count:
            # Put a contact close to the protein to exercise relief steps.
            model_frames[0, 0] = protein_frames[0, 0] + np.asarray(
                [0.15, 0.0, 0.0], dtype=np.float32
            )
        _set_backmapping_disabled(False)
        native = bm._relieve_ligand_clashes_batch(
            protein_frames,
            ligand_frames,
            model_frames,
            target_min_distance_A=2.5,
            max_translation_A=1.0,
            max_steps=6,
        )
        _set_backmapping_disabled(True)
        python = bm._relieve_ligand_clashes_batch(
            protein_frames,
            ligand_frames,
            model_frames,
            target_min_distance_A=2.5,
            max_translation_A=1.0,
            max_steps=6,
        )
        _set_backmapping_disabled(False)
        assert native[0].shape == python[0].shape == (
            frame_count,
            ligand_atoms,
            3,
        )
        assert native[1].shape == python[1].shape == (
            frame_count,
            model_atoms,
            3,
        )
        np.testing.assert_allclose(
            native[0], python[0], atol=ATOL, rtol=0.0
        )
        np.testing.assert_allclose(
            native[1], python[1], atol=ATOL, rtol=0.0
        )
        assert len(native[2]) == len(python[2]) == frame_count
        for left, right in zip(native[2], python[2], strict=True):
            assert bool(left["applied"]) == bool(right["applied"])
            assert int(left["step_count"]) == int(right["step_count"])
            for key in (
                "initial_min_distance_A",
                "repaired_min_distance_A",
                "translation_norm_A",
            ):
                assert abs(float(left[key]) - float(right[key])) <= ATOL
    # Boundary: zero translation / zero steps / target 0.
    protein = np.zeros((2, 4, 3), dtype=np.float32)
    ligand = np.ones((2, 2, 3), dtype=np.float32)
    model = np.ones((2, 2, 3), dtype=np.float32)
    for target, max_translation, max_steps in (
        (0.0, 1.0, 4),
        (2.0, 0.0, 4),
        (2.0, 1.0, 0),
    ):
        _set_backmapping_disabled(False)
        native = bm._relieve_ligand_clashes_batch(
            protein,
            ligand,
            model,
            target_min_distance_A=target,
            max_translation_A=max_translation,
            max_steps=max_steps,
        )
        _set_backmapping_disabled(True)
        python = bm._relieve_ligand_clashes_batch(
            protein,
            ligand,
            model,
            target_min_distance_A=target,
            max_translation_A=max_translation,
            max_steps=max_steps,
        )
        _set_backmapping_disabled(False)
        np.testing.assert_allclose(native[0], python[0], atol=ATOL, rtol=0.0)
        np.testing.assert_allclose(native[1], python[1], atol=ATOL, rtol=0.0)
        assert native[2] == python[2]


@pytest.mark.parametrize(
    "ligand_model,bead_count,ligand_atoms,frame_count",
    [
        ("3bead_implicit_hbond", 3, 5, 4),
        ("3bead_implicit_hbond", 3, 2, 1),
        ("4bead_onsps_hbond", 4, 3, 4),
        ("4bead_onsps_hbond", 4, 2, 1),
    ],
)
def test_backmapping_model_frame_proxy_batch_parity(
    ligand_model: str,
    bead_count: int,
    ligand_atoms: int,
    frame_count: int,
) -> None:
    rng = np.random.default_rng(9001 + ligand_atoms + frame_count)
    protein = rng.normal(size=(20, 3)).astype(np.float32)
    frames = rng.normal(size=(frame_count, ligand_atoms, 3)).astype(np.float32)
    props = {
        "affinity_hint": 0.61,
        "polar_norm": 0.37,
        "logp_norm": 0.22,
        "onsps_norm": 0.14,
    }
    _set_backmapping_disabled(False)
    native = bm._frame_mmpbsa_proxy_batch(
        protein,
        frames,
        props,
        4.2,
        ligand_model=ligand_model,
        hbond_onsps_weight=0.8,
        smiles="CCO",
    )
    _set_backmapping_disabled(True)
    python = bm._frame_mmpbsa_proxy_batch(
        protein,
        frames,
        props,
        4.2,
        ligand_model=ligand_model,
        hbond_onsps_weight=0.8,
        smiles="CCO",
    )
    _set_backmapping_disabled(False)
    _assert_arrays_close(native, python, BATCH_KEYS)
    # Empty frames remain empty arrays for both model families.
    empty_frames = np.zeros((0, bead_count, 3), dtype=np.float32)
    _set_backmapping_disabled(False)
    native_empty = bm._frame_mmpbsa_proxy_batch(
        protein,
        empty_frames,
        props,
        4.2,
        ligand_model=ligand_model,
        hbond_onsps_weight=0.8,
        smiles="CCO",
    )
    _set_backmapping_disabled(True)
    python_empty = bm._frame_mmpbsa_proxy_batch(
        protein,
        empty_frames,
        props,
        4.2,
        ligand_model=ligand_model,
        hbond_onsps_weight=0.8,
        smiles="CCO",
    )
    _set_backmapping_disabled(False)
    _assert_arrays_close(native_empty, python_empty, BATCH_KEYS)
    for key in BATCH_KEYS:
        assert native_empty[key].size == 0


@pytest.mark.parametrize("lower_better", [True, False])
@pytest.mark.parametrize("top_k", [0, 1, 3, 100])
def test_htvs_filter_rank_aggregate_parity(
    lower_better: bool, top_k: int
) -> None:
    rng = np.random.default_rng(11 + int(lower_better) + top_k)
    scores = rng.normal(size=25).tolist()
    distances = rng.uniform(1.0, 8.0, size=25).tolist()
    mask = [1 if index % 4 != 0 else 0 for index in range(25)]
    _set_htvs_disabled(False)
    native = hp._htvs_filter_rank_aggregate(
        scores,
        distances,
        mask,
        lower_better=lower_better,
        top_k=top_k,
    )
    _set_htvs_disabled(True)
    python = hp._htvs_filter_rank_aggregate(
        scores,
        distances,
        mask,
        lower_better=lower_better,
        top_k=top_k,
    )
    assert native[0] == python[0]
    assert native[1:3] == python[1:3]
    for left, right in zip(native[3:], python[3:]):
        if math.isnan(float(right)):
            assert math.isnan(float(left))
        else:
            assert abs(float(left) - float(right)) <= ATOL


def test_htvs_filter_rank_empty_and_invalid_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_htvs_disabled(False)
    native = hp._htvs_filter_rank_aggregate(
        [], [], [], lower_better=True, top_k=5
    )
    _set_htvs_disabled(True)
    python = hp._htvs_filter_rank_aggregate(
        [], [], [], lower_better=True, top_k=5
    )
    assert native[0] == python[0] == []
    assert native[1:3] == python[1:3] == (0, 0)
    for value in native[3:]:
        assert math.isnan(float(value))

    # Missing native symbol falls back to the Python reference.
    monkeypatch.setattr(hp, "_native_htvs_function", lambda name: None)
    _set_htvs_disabled(False)
    fallback = hp._htvs_filter_rank_aggregate(
        [0.5, 0.1], [2.0, 1.0], [1, 1], lower_better=True, top_k=1
    )
    assert fallback[0] == [1, 0]
    assert fallback[2] == 1
    assert abs(float(fallback[3]) - 1.0) <= ATOL

    for disabled in (False, True):
        _set_htvs_disabled(disabled)
        with pytest.raises(ValueError, match="finite"):
            hp._htvs_filter_rank_aggregate(
                [float("nan"), 0.1],
                [2.0, 1.0],
                [1, 1],
                lower_better=True,
                top_k=1,
            )


def test_htvs_gate_distance_topk_native_and_fallback() -> None:
    frame = pd.DataFrame(
        {
            "score": [0.5, -0.2, 0.7, 0.1, 0.9],
            "mean_min_distance_A": [3.0, 2.0, 4.0, 1.5, 2.5],
        }
    )
    _set_htvs_disabled(False)
    native = hp._gate_distance_topk_native(
        frame, "score", lower_better=True, top_k=3
    )
    assert native is not None
    expected = hp._htvs_filter_rank_aggregate_python(
        frame["score"].to_numpy(dtype=np.float64),
        frame["mean_min_distance_A"].to_numpy(dtype=np.float64),
        np.ones(len(frame), dtype=np.uint8),
        lower_better=True,
        top_k=3,
    )
    assert native[0] == expected[2]
    assert abs(native[1] - expected[3]) <= ATOL
    assert abs(native[2] - expected[4]) <= ATOL
    assert abs(native[3] - expected[5]) <= ATOL
    _set_htvs_disabled(True)
    assert (
        hp._gate_distance_topk_native(
            frame, "score", lower_better=True, top_k=3
        )
        is None
    )
    _set_htvs_disabled(False)
    tied = pd.DataFrame(
        {
            "score": [0.5, 0.5, 0.1],
            "mean_min_distance_A": [1.0, 2.0, 3.0],
        }
    )
    assert (
        hp._gate_distance_topk_native(
            tied, "score", lower_better=True, top_k=2
        )
        is None
    )


def test_native_toggle_and_missing_module_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_backmapping_disabled(True)
    assert bm._native_backmapping_function("backmapping_frame_proxy_batch") is None
    _set_htvs_disabled(True)
    assert hp._native_htvs_function("htvs_filter_rank_aggregate") is None
    _set_backmapping_disabled(False)
    _set_htvs_disabled(False)
    monkeypatch.setitem(
        sys.modules, "betelgeuze_engine_v2_native", types.SimpleNamespace()
    )
    assert bm._native_backmapping_function("backmapping_frame_proxy_batch") is None
    assert hp._native_htvs_function("htvs_filter_rank_aggregate") is None
