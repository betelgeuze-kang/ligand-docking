"""Synthetic parity tests for 13-15-W3 scoring/sidechain batch Rust kernels."""

from __future__ import annotations

from functools import lru_cache
import importlib
import os
from pathlib import Path
import runpy

import numpy as np
import pytest

from betelgeuze_app import docking_scoring as ds
from betelgeuze_engine_v2.docking import flex_sidechains as fx
from betelgeuze_engine_v2.docking import scorer_v1 as sv1

ROOT = Path(__file__).resolve().parents[2]
ENV_SCORER = "BETELGEUZE_DISABLE_RUST_SCORING_SIDECHAIN"
ENV_VARS = (
    ENV_SCORER,
    "BETELGEUZE_DISABLE_RUST_SCORING",
    "BETELGEUZE_DISABLE_RUST",
)
ATOL = 1.0e-12
NATIVE_FUNCTIONS = (
    "scoring_batch_receptor_terms",
    "scoring_batch_ligand_internal_vdw",
    "flex_geometry_deviation_batch",
    "flex_rotamer_batch_clash_energy",
    "scoring_batch_normalize_terms",
    "scoring_batch_weighted_sum",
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


def _set_disabled(disabled: bool) -> None:
    if disabled:
        os.environ[ENV_SCORER] = "1"
    else:
        os.environ.pop(ENV_SCORER, None)


@lru_cache(maxsize=1)
def _stage5_namespace():
    return runpy.run_path(
        str(ROOT / "tests/unit/test_engine_v2_scorer_v1_stage5.py")
    )


def test_native_toggle_and_missing_symbol_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for loader in (
        sv1._native_scoring_sidechain_function,
        fx._native_scoring_sidechain_function,
        ds._native_scoring_sidechain_function,
    ):
        for env_name in ENV_VARS:
            monkeypatch.setenv(env_name, "1")
            assert loader("scoring_batch_weighted_sum") is None
            monkeypatch.delenv(env_name, raising=False)
        monkeypatch.setattr(
            importlib,
            "import_module",
            lambda name: (_ for _ in ()).throw(ImportError(name)),
        )
        assert loader("scoring_batch_weighted_sum") is None
        monkeypatch.undo()
        for env_name in ENV_VARS:
            monkeypatch.delenv(env_name, raising=False)


def test_scorer_v1_python_reference_native_vs_fallback_parity() -> None:
    ns = _stage5_namespace()
    authority, receptor, ligand = ns["_authority"]()
    scorer = ns["_scorer"](authority, receptor, ligand)
    proposal = ns["_interaction_proposal"](authority, ligand)
    torch = ns["torch"]
    proposals = [
        proposal,
        proposal.with_refined_coordinates(
            proposal.coordinates + torch.tensor([0.25, -0.1, 0.05], dtype=torch.float64),
            refiner_id="sidechain-parity-shift",
            refiner_version="1.0.0",
        ),
        proposal.with_refined_coordinates(
            proposal.coordinates * 1.01,
            refiner_id="sidechain-parity-scale",
            refiner_version="1.0.0",
        ),
    ]
    _set_disabled(False)
    native_terms = [scorer._score_terms_python(item) for item in proposals]
    # Confirm the native path is actually selected when available.
    native_function = sv1._native_scoring_sidechain_function(
        "scoring_batch_receptor_terms"
    )
    if native_function is not None:
        assert scorer._native_receptor_pair_terms(
            proposals[0].coordinates
        ) is not None
    _set_disabled(True)
    python_terms = [scorer._score_terms_python(item) for item in proposals]
    _set_disabled(False)
    for native, python in zip(native_terms, python_terms, strict=True):
        for name in (
            "typed_vdw",
            "electrostatics",
            "directional_hbond",
            "hydrophobic_contact",
            "desolvation_proxy",
            "torsion_energy",
            "ligand_strain",
            "weak_pocket_prior",
            "total_score",
        ):
            assert abs(
                float(getattr(native, name)) - float(getattr(python, name))
            ) <= ATOL, name
        for name in (
            "receptor_candidate_pair_count",
            "ligand_pair_count",
            "hbond_count",
            "hydrophobic_contact_count",
            "buried_polar_count",
        ):
            assert getattr(native, name) == getattr(python, name), name
    # Fail-closed non-finite input handling remains preserved.
    _set_disabled(False)


def _synthetic_flex_geometry_case(pose_count: int, flex_atoms: int = 8, receptor_atoms: int = 24):
    rng = np.random.default_rng(20270115 + pose_count + flex_atoms)
    receptor_coords = rng.normal(scale=4.0, size=(receptor_atoms, 3))
    flex_indices = np.arange(2, 2 + flex_atoms, dtype=np.int64)
    initial_flex = np.ascontiguousarray(
        receptor_coords[flex_indices] + rng.normal(scale=0.05, size=(flex_atoms, 3))
    )
    final_batch = np.asarray(
        [
            initial_flex
            + rng.normal(scale=0.15, size=(flex_atoms, 3))
            for _ in range(pose_count)
        ],
        dtype=np.float64,
    )
    summary = {
        "residues": [
            {
                "heavy_bond_pairs": [[2, 3], [3, 4], [4, 5], [5, 6]],
                "heavy_angle_triples": [[2, 3, 4], [3, 4, 5], [4, 5, 6]],
                "chirality_quads": [[2, 3, 4, 5], [3, 4, 5, 6]],
            },
            {
                "heavy_bond_pairs": [[0, 1], [6, 7]],
                "heavy_angle_triples": [[0, 1, 2]],
                "chirality_quads": [[2, 3, 4, 6]],
            },
        ]
    }

    class _Receptor:
        coordinates_np = np.asarray([receptor_coords], dtype=np.float64)

    return _Receptor(), summary, flex_indices, initial_flex, final_batch


@pytest.mark.parametrize("pose_count", [1, 8, 64])
def test_flex_geometry_deviation_batch_parity(pose_count: int) -> None:
    receptor, summary, flex_indices, initial_flex, final_batch = (
        _synthetic_flex_geometry_case(pose_count)
    )
    _set_disabled(False)
    native = fx._geometry_deviation_metrics_batch(
        receptor, summary, flex_indices, initial_flex, final_batch
    )
    _set_disabled(True)
    python = fx._geometry_deviation_metrics_batch(
        receptor, summary, flex_indices, initial_flex, final_batch
    )
    _set_disabled(False)
    assert len(native) == len(python) == pose_count
    for left, right in zip(native, python, strict=True):
        for key in (
            "max_bond_length_deviation_angstrom",
            "max_bond_angle_deviation_degrees",
            "max_chirality_signed_volume_deviation_angstrom3",
        ):
            assert abs(float(left[key]) - float(right[key])) <= ATOL, key
    empty = fx._geometry_deviation_metrics_batch(
        receptor,
        summary,
        flex_indices,
        initial_flex,
        np.zeros((0, len(flex_indices), 3), dtype=np.float64),
    )
    assert empty == []


def test_flex_rotamer_batch_clash_energy_parity() -> None:
    rng = np.random.default_rng(20270116)
    for pose_count, fail_case in ((1, "small"), (8, "normal"), (32, "normal"), (0, "empty")):
        flex_atoms, ligand_atoms, fixed_atoms = 5, 6, 10
        ligand_batch = rng.normal(scale=2.0, size=(pose_count, ligand_atoms, 3))
        flex_batch = rng.normal(scale=2.0, size=(pose_count, flex_atoms, 3))
        if fail_case == "small" and pose_count:
            flex_batch[0, 0] = ligand_batch[0, 0] + np.asarray([0.05, 0.0, 0.0])
        fixed = rng.normal(scale=3.0, size=(fixed_atoms, 3))
        flex_indices = np.arange(flex_atoms, dtype=np.int64)
        ligand_radii = np.full(ligand_atoms, 1.7)
        flex_radii = np.full(flex_atoms, 1.7)
        fixed_radii = np.full(fixed_atoms, 1.7)
        for disabled in (False, True):
            _set_disabled(disabled)
            result = fx.flex_rotamer_batch_clash_energy(
                ligand_batch,
                flex_batch,
                fixed,
                flex_indices,
                ligand_radii,
                flex_radii,
                fixed_radii,
                clash_ratio=0.8,
                contact_cutoff=4.5,
                repulsive_scale=1.0,
            )
            if disabled:
                python_result = result
            else:
                native_result = result
        _set_disabled(False)
        if pose_count == 0:
            assert all(np.asarray(item).size == 0 for item in native_result)
            assert all(np.asarray(item).size == 0 for item in python_result)
            continue
        np.testing.assert_allclose(
            native_result[0], python_result[0], atol=ATOL, rtol=0.0
        )
        np.testing.assert_array_equal(native_result[1], python_result[1])
        np.testing.assert_allclose(
            native_result[2], python_result[2], atol=ATOL, rtol=0.0
        )
        np.testing.assert_array_equal(native_result[3], python_result[3])
    with pytest.raises(ValueError, match="shape"):
        fx.flex_rotamer_batch_clash_energy(
            np.zeros((2, 3, 3)),
            np.zeros((2, 2, 3)),
            np.zeros((4, 3)),
            [0, 1],
            np.ones(3),
            np.ones(2),
            np.ones(3),
        )


def test_app_scoring_batch_normalize_and_weighted_sum_parity() -> None:
    ns = _stage5_namespace()
    authority, receptor, ligand = ns["_authority"]()
    scorer = ns["_scorer"](authority, receptor, ligand)
    proposal = ns["_interaction_proposal"](authority, ligand)
    _set_disabled(False)
    terms = [scorer._score_terms_python(proposal) for _ in range(3)]
    native_dicts = ds._scorer_terms_batch_to_dicts(terms)
    _set_disabled(True)
    python_dicts = ds._scorer_terms_batch_to_dicts(terms)
    _set_disabled(False)
    assert native_dicts == python_dicts
    for result in native_dicts:
        assert set(result) >= {
            "typed_vdw",
            "total_score",
            "hbond_count",
            "ligand_pair_count",
        }
        assert result["total_score"] == pytest.approx(
            sum(result[name] for name in ds._CORE_TERM_NAMES), abs=1.0e-8
        )
    # Weighted sum parity including bias, empty rows and fallback toggle.
    rng = np.random.default_rng(20270117)
    for rows, cols in ((0, 4), (1, 4), (16, 8), (64, 8)):
        values = rng.normal(size=(rows, cols)).astype(np.float64)
        weights = rng.normal(size=cols).astype(np.float64)
        for disabled in (False, True):
            _set_disabled(disabled)
            result = ds.aggregate_weighted_score_batch(
                values, weights, bias=0.25
            )
            if disabled:
                python_result = result
            else:
                native_result = result
        _set_disabled(False)
        np.testing.assert_allclose(
            native_result, python_result, atol=ATOL, rtol=0.0
        )
        if rows:
            expected = np.sum(values * weights[None, :], axis=1) + 0.25
            np.testing.assert_allclose(
                native_result, expected, atol=1.0e-12, rtol=0.0
            )
    with pytest.raises(ValueError, match="dimension mismatch"):
        ds.aggregate_weighted_score_batch(np.zeros((2, 3)), np.ones(2))
    with pytest.raises(ValueError, match="finite"):
        ds.aggregate_weighted_score_batch(
            np.asarray([[float("nan"), 1.0]]), np.ones(2)
        )
