from __future__ import annotations

import math
import sys
import types

import pytest

torch = pytest.importorskip("torch")
native = pytest.importorskip("betelgeuze_engine_v2_native")
_REQUIRED_NATIVE_FUNCTIONS = (
    "guided_multi_anchor_transform",
    "guided_anchor_distance_scores",
    "conformer_kabsch_rmsd",
    "conformer_kabsch_align",
    "conformer_rmsd_matrix",
    "conformer_pairwise_rmsd_and_select",
    "conformer_internal_clash_filter",
)
if not all(
    callable(getattr(native, name, None))
    for name in _REQUIRED_NATIVE_FUNCTIONS
):
    pytest.skip(
        "full guided/conformer native kernel set unavailable",
        allow_module_level=True,
    )

from betelgeuze_engine_v2.docking import conformers as conformers_module  # noqa: E402
from betelgeuze_engine_v2.docking import guided_placement as guided_module  # noqa: E402
from betelgeuze_engine_v2.docking.conformers import (  # noqa: E402
    ConformerPreparationConfig,
    prepare_deterministic_conformer_ensemble,
)
from betelgeuze_engine_v2.docking.guided_placement import (  # noqa: E402
    GuidedPlacementContext,
    GuidedPlacementPolicy,
    _GuidanceUnavailable,
    _multi_anchor_transform,
)

ATOL = 1.0e-12


def _patch_conformer_kernel_counter(
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, int]:
    calls: dict[str, int] = {}
    original = conformers_module._native_conformers_kernel

    def counting(name: str):
        kernel = original(name)
        if kernel is None:
            return None

        def wrapped(*args, **kwargs):
            calls[name] = calls.get(name, 0) + 1
            return kernel(*args, **kwargs)

        return wrapped

    monkeypatch.setattr(
        conformers_module, "_native_conformers_kernel", counting
    )
    return calls


def _assert_float_close(actual: float, expected: float, label: str) -> None:
    if math.isnan(float(actual)) and math.isnan(float(expected)):
        return
    if math.isinf(float(actual)) and math.isinf(float(expected)):
        assert float(actual) == float(expected), label
        return
    assert abs(float(actual) - float(expected)) <= ATOL, (
        f"{label}: actual={actual} expected={expected}"
    )


def _assert_tensor_close(actual: torch.Tensor, expected: torch.Tensor, label: str) -> None:
    assert tuple(actual.shape) == tuple(expected.shape), label
    assert torch.allclose(actual, expected, atol=ATOL, rtol=0.0, equal_nan=True), (
        f"{label}: max_abs={float(torch.max(torch.abs(actual - expected)).item())}"
    )


def _assert_guided_equal(
    native_result: tuple,
    python_result: tuple,
) -> None:
    assert len(native_result) == len(python_result) == 7
    _assert_tensor_close(native_result[0], python_result[0], "coordinates")
    _assert_tensor_close(native_result[1], python_result[1], "rotation")
    _assert_tensor_close(native_result[2], python_result[2], "translation")
    assert tuple(native_result[3]) == tuple(python_result[3])
    assert tuple(native_result[4]) == tuple(python_result[4])
    _assert_float_close(native_result[5], python_result[5], "mean_requested")
    _assert_float_close(native_result[6], python_result[6], "mean_observed")


def _synthetic_context(
    *,
    receptor_offset: float = 0.0,
    pocket_at_receptor: bool = False,
    sparse: bool = False,
) -> GuidedPlacementContext:
    digest = "a" * 64
    ligand_features = {
        "donor": () if sparse else (0, 3),
        "acceptor": () if sparse else (1, 4),
        "positive": () if sparse else (2,),
        "negative": () if sparse else (5,),
        "hydrophobic": () if sparse else (6, 7, 8),
        "aromatic": () if sparse else (9, 10, 11),
    }
    receptor_coords: dict[int, tuple[float, float, float]] = {}
    for index in range(14):
        if pocket_at_receptor and index == 0:
            receptor_coords[index] = (0.75, -0.25, 1.0)
        else:
            receptor_coords[index] = (
                float(index) * 0.6 + receptor_offset - 2.0,
                float((index % 5) - 2) * 0.45 + receptor_offset,
                float((index % 3) - 1) * 0.7 - receptor_offset,
            )
    rows = {
        "donor": () if sparse else ((0, receptor_coords[0], 0), (5, receptor_coords[5], 0)),
        "acceptor": () if sparse else ((1, receptor_coords[1], 0), (6, receptor_coords[6], 0)),
        "positive": () if sparse else ((2, receptor_coords[2], 1),),
        "negative": () if sparse else ((7, receptor_coords[7], -1),),
        "hydrophobic": (
            ()
            if sparse
            else (
                (8, receptor_coords[8], 0),
                (9, receptor_coords[9], 0),
                (10, receptor_coords[10], 0),
            )
        ),
        "aromatic": (
            ()
            if sparse
            else (
                (11, receptor_coords[11], 0),
                (12, receptor_coords[12], 0),
                (13, receptor_coords[13], 0),
            )
        ),
    }
    receptor_atom_indices = tuple(sorted(receptor_coords))
    return GuidedPlacementContext(
        authority_input_receipt_sha256=digest,
        receptor_system_sha256=digest,
        ligand_system_sha256=digest,
        ligand_features=ligand_features,
        receptor_feature_rows=rows,
        receptor_atom_indices=receptor_atom_indices,
        ligand_hydrophobic_patches=() if sparse else ((6, 7),),
        receptor_hydrophobic_patches=(
            () if sparse else (((8, 9), receptor_coords[8]),)
        ),
        ligand_aromatic_systems=(),
        receptor_aromatic_planes=(),
        receptor_shape_axes=(),
        ligand_shape_frame_available=False,
        ligand_shape_atom_count=12,
        receptor_shape_atom_count=len(receptor_atom_indices),
    )


def _synthetic_conformer(seed: int = 11) -> torch.Tensor:
    generator = torch.Generator().manual_seed(seed)
    coords = torch.randn((12, 3), generator=generator, dtype=torch.float64)
    # Enforce a symmetric anchor-friendly shape with non-degenerate covariance.
    coords[0] = torch.tensor([1.4, 0.0, 0.0], dtype=torch.float64)
    coords[1] = torch.tensor([-1.4, 0.0, 0.0], dtype=torch.float64)
    coords[2] = torch.tensor([0.0, 1.2, 0.3], dtype=torch.float64)
    coords[3] = torch.tensor([0.0, -1.2, 0.3], dtype=torch.float64)
    return coords


def _run_guided_with_native(
    monkeypatch: pytest.MonkeyPatch,
    *,
    context: GuidedPlacementContext,
    policy: GuidedPlacementPolicy,
    conformer: torch.Tensor,
    base_rotation: torch.Tensor,
    pocket_center: torch.Tensor,
    translation_radius_angstrom: float,
    seed: int,
    proposal_index: int,
    expect_native_call: bool = True,
):
    monkeypatch.delenv(
        guided_module._RUST_GUIDED_PLACEMENT_DISABLE_ENV, raising=False
    )
    calls = {"count": 0}
    original = guided_module._native_multi_anchor_kernel

    def counting():
        kernel = original()
        if kernel is None:
            return None

        def wrapped(*args, **kwargs):
            calls["count"] += 1
            return kernel(*args, **kwargs)

        return wrapped

    monkeypatch.setattr(guided_module, "_native_multi_anchor_kernel", counting)
    result = _multi_anchor_transform(
        context=context,
        policy=policy,
        conformer=conformer,
        base_rotation=base_rotation,
        pocket_center=pocket_center,
        translation_radius_angstrom=translation_radius_angstrom,
        seed=seed,
        proposal_index=proposal_index,
    )
    monkeypatch.setattr(
        guided_module, "_native_multi_anchor_kernel", original
    )
    if expect_native_call:
        assert calls["count"] >= 1
    return result


def _run_guided_python(
    monkeypatch: pytest.MonkeyPatch,
    *,
    context: GuidedPlacementContext,
    policy: GuidedPlacementPolicy,
    conformer: torch.Tensor,
    base_rotation: torch.Tensor,
    pocket_center: torch.Tensor,
    translation_radius_angstrom: float,
    seed: int,
    proposal_index: int,
):
    monkeypatch.setenv(
        guided_module._RUST_GUIDED_PLACEMENT_DISABLE_ENV, "1"
    )
    try:
        return _multi_anchor_transform(
            context=context,
            policy=policy,
            conformer=conformer,
            base_rotation=base_rotation,
            pocket_center=pocket_center,
            translation_radius_angstrom=translation_radius_angstrom,
            seed=seed,
            proposal_index=proposal_index,
        )
    finally:
        monkeypatch.delenv(
            guided_module._RUST_GUIDED_PLACEMENT_DISABLE_ENV,
            raising=False,
        )


@pytest.mark.parametrize(
    "seed,proposal_index,max_points,radius",
    [
        (7, 3, 3, 0.5),
        (3, 0, 2, 10.0),
        (11, 5, 3, 1.0),
        (5, 2, 3, 0.0),
        (17, 1, 2, 0.0),
    ],
)
def test_guided_multi_anchor_transform_python_rust_parity(
    monkeypatch: pytest.MonkeyPatch,
    seed: int,
    proposal_index: int,
    max_points: int,
    radius: float,
) -> None:
    context = _synthetic_context()
    policy = GuidedPlacementPolicy(multi_anchor_max_points=max_points)
    conformer = _synthetic_conformer()
    angle = 0.73
    base_rotation = torch.tensor(
        [
            [math.cos(angle), -math.sin(angle), 0.0],
            [math.sin(angle), math.cos(angle), 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=torch.float64,
    )
    pocket_center = torch.tensor([0.75, -0.25, 1.0], dtype=torch.float64)
    native_result = _run_guided_with_native(
        monkeypatch,
        context=context,
        policy=policy,
        conformer=conformer,
        base_rotation=base_rotation,
        pocket_center=pocket_center,
        translation_radius_angstrom=radius,
        seed=seed,
        proposal_index=proposal_index,
    )
    python_result = _run_guided_python(
        monkeypatch,
        context=context,
        policy=policy,
        conformer=conformer,
        base_rotation=base_rotation,
        pocket_center=pocket_center,
        translation_radius_angstrom=radius,
        seed=seed,
        proposal_index=proposal_index,
    )
    _assert_guided_equal(native_result, python_result)
    assert torch.allclose(
        native_result[1].T @ native_result[1],
        torch.eye(3, dtype=torch.float64),
        atol=1e-10,
        rtol=0.0,
    )
    assert float(torch.linalg.det(native_result[1]).item()) == pytest.approx(1.0)


def test_guided_multi_anchor_symmetric_and_degenerate_direction_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conformer = _synthetic_conformer()
    angle = 0.0
    base_rotation = torch.eye(3, dtype=torch.float64)
    pocket_center = torch.tensor([0.75, -0.25, 1.0], dtype=torch.float64)
    for context in (
        _synthetic_context(pocket_at_receptor=True),
        _synthetic_context(receptor_offset=0.125),
    ):
        policy = GuidedPlacementPolicy(multi_anchor_max_points=3)
        native_result = _run_guided_with_native(
            monkeypatch,
            context=context,
            policy=policy,
            conformer=conformer,
            base_rotation=base_rotation,
            pocket_center=pocket_center,
            translation_radius_angstrom=0.25,
            seed=19,
            proposal_index=4,
        )
        python_result = _run_guided_python(
            monkeypatch,
            context=context,
            policy=policy,
            conformer=conformer,
            base_rotation=base_rotation,
            pocket_center=pocket_center,
            translation_radius_angstrom=0.25,
            seed=19,
            proposal_index=4,
        )
        _assert_guided_equal(native_result, python_result)


def test_guided_multi_anchor_single_empty_anchor_errors_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conformer = _synthetic_conformer()
    base_rotation = torch.eye(3, dtype=torch.float64)
    pocket_center = torch.zeros(3, dtype=torch.float64)
    policy = GuidedPlacementPolicy(multi_anchor_max_points=3)
    for context in (
        _synthetic_context(sparse=True),
        _synthetic_context(receptor_offset=0.0),
    ):
        kwargs = dict(
            context=context,
            policy=policy,
            conformer=conformer,
            base_rotation=base_rotation,
            pocket_center=pocket_center,
            translation_radius_angstrom=1.0,
            seed=7,
            proposal_index=3,
        )
        if context.ligand_features["donor"]:
            # valid case control
            native_result = _run_guided_with_native(monkeypatch, **kwargs)
            python_result = _run_guided_python(monkeypatch, **kwargs)
            _assert_guided_equal(native_result, python_result)
            continue
        with pytest.raises(_GuidanceUnavailable) as py_error:
            _run_guided_python(monkeypatch, **kwargs)
        with pytest.raises(_GuidanceUnavailable) as rs_error:
            _run_guided_with_native(monkeypatch, **kwargs)
        assert type(py_error.value) is type(rs_error.value)
        assert str(py_error.value) == str(rs_error.value)


def test_guided_distance_scoring_and_missing_native_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conformer = _synthetic_conformer()
    angle = 0.4
    rotation = torch.tensor(
        [
            [math.cos(angle), -math.sin(angle), 0.0],
            [math.sin(angle), math.cos(angle), 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=torch.float64,
    )
    translation = torch.tensor([0.2, -0.3, 0.5], dtype=torch.float64)
    ligand_indices = (0, 1, 2, 3)
    transformed = conformer @ rotation.T + translation
    receptor_coords = [
        tuple((transformed[index] + torch.tensor([0.2, 0.0, 0.0], dtype=torch.float64)).tolist())
        for index in ligand_indices
    ]
    receptor_coords[1] = tuple(
        (transformed[1] + torch.tensor([0.0, 0.4, 0.1], dtype=torch.float64)).tolist()
    )
    requested = [2.9, 3.5, 2.9, 3.8]
    monkeypatch.delenv(
        guided_module._RUST_GUIDED_PLACEMENT_DISABLE_ENV, raising=False
    )
    distance_calls = {"count": 0}
    original_distance_kernel = guided_module._native_anchor_distance_kernel

    def counting_distance_kernel():
        kernel = original_distance_kernel()
        if kernel is None:
            return None

        def wrapped(*args, **kwargs):
            distance_calls["count"] += 1
            return kernel(*args, **kwargs)

        return wrapped

    monkeypatch.setattr(
        guided_module,
        "_native_anchor_distance_kernel",
        counting_distance_kernel,
    )
    native_result = guided_module._multi_anchor_distance_scores(
        conformer=conformer,
        rotation=rotation,
        translation=translation,
        ligand_indices=ligand_indices,
        receptor_coords=receptor_coords,
        requested_distances=requested,
    )
    monkeypatch.setenv(
        guided_module._RUST_GUIDED_PLACEMENT_DISABLE_ENV, "1"
    )
    python_result = guided_module._multi_anchor_distance_scores(
        conformer=conformer,
        rotation=rotation,
        translation=translation,
        ligand_indices=ligand_indices,
        receptor_coords=receptor_coords,
        requested_distances=requested,
    )
    monkeypatch.delenv(
        guided_module._RUST_GUIDED_PLACEMENT_DISABLE_ENV, raising=False
    )
    assert distance_calls["count"] >= 1
    monkeypatch.setattr(
        guided_module,
        "_native_anchor_distance_kernel",
        original_distance_kernel,
    )
    _assert_tensor_close(native_result[0], python_result[0], "observed")
    for index, label in ((1, "mean_requested"), (2, "mean_observed"), (3, "max_error")):
        _assert_float_close(native_result[index], python_result[index], label)
    # Fallback when import is unavailable: same Python result.
    monkeypatch.setitem(sys.modules, "betelgeuze_engine_v2_native", None)
    fallback_result = guided_module._multi_anchor_distance_scores(
        conformer=conformer,
        rotation=rotation,
        translation=translation,
        ligand_indices=ligand_indices,
        receptor_coords=receptor_coords,
        requested_distances=requested,
    )
    _assert_tensor_close(fallback_result[0], python_result[0], "fallback")


def _synthetic_conformer_ensemble() -> tuple[torch.Tensor, tuple[int, ...]]:
    generator = torch.Generator().manual_seed(2027)
    base = torch.randn((10, 3), generator=generator, dtype=torch.float64)
    # Include symmetry, rotation/translation, reflection, duplicate and boundary cases.
    angle = 0.55
    rotation = torch.tensor(
        [
            [math.cos(angle), -math.sin(angle), 0.0],
            [math.sin(angle), math.cos(angle), 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=torch.float64,
    )
    conformers = [
        base,
        base @ rotation + torch.tensor([1.0, -2.0, 0.5], dtype=torch.float64),
        base.clone(),
        base * torch.tensor([1.0, 1.0, -1.0], dtype=torch.float64),
        torch.roll(base, shifts=1, dims=0),
        base + 0.35,
        base @ rotation.T,
        base + torch.tensor([0.0, 0.0, 0.9], dtype=torch.float64),
    ]
    heavy = (0, 1, 2, 3, 4, 5, 6, 7)
    return torch.stack(conformers), heavy


def test_conformer_kabsch_rmsd_and_matrix_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coords, heavy = _synthetic_conformer_ensemble()
    calls = _patch_conformer_kernel_counter(monkeypatch)
    monkeypatch.delenv(
        conformers_module._RUST_CONFORMERS_DISABLE_ENV, raising=False
    )
    native_matrix = conformers_module._heavy_atom_rmsd_matrix(
        coords, heavy
    )
    monkeypatch.setenv(conformers_module._RUST_CONFORMERS_DISABLE_ENV, "1")
    python_matrix = conformers_module._heavy_atom_rmsd_matrix(
        coords, heavy
    )
    pair_python = conformers_module._heavy_atom_rmsd(
        coords[1], coords[0], heavy
    )
    monkeypatch.delenv(
        conformers_module._RUST_CONFORMERS_DISABLE_ENV, raising=False
    )
    pair_native = conformers_module._heavy_atom_rmsd(
        coords[1], coords[0], heavy
    )
    assert calls.get("conformer_rmsd_matrix", 0) >= 1
    assert calls.get("conformer_kabsch_rmsd", 0) >= 1
    _assert_tensor_close(native_matrix, python_matrix, "rmsd_matrix")
    _assert_float_close(pair_native, pair_python, "pair_rmsd")
    _assert_float_close(
        float(native_matrix[0, 0].item()), 0.0, "diagonal_zero"
    )
    assert torch.equal(native_matrix, native_matrix.T)
    # symmetric exact rotated/translated copy is zero within tolerance
    assert float(native_matrix[0, 1].item()) <= ATOL
    # boundary single and empty conformer ensembles
    single = coords[:1]
    single_matrix = conformers_module._heavy_atom_rmsd_matrix(
        single, heavy
    )
    assert tuple(single_matrix.shape) == (1, 1)
    assert float(single_matrix[0, 0].item()) == 0.0
    empty = torch.zeros((0, 10, 3), dtype=torch.float64)
    empty_matrix = conformers_module._heavy_atom_rmsd_matrix(
        empty, heavy
    )
    assert tuple(empty_matrix.shape) == (0, 0)
    direct_empty = native.conformer_rmsd_matrix(
        empty.numpy(), __import__("numpy").asarray(heavy, dtype="int64")
    )
    assert tuple(direct_empty.shape) == (0, 0)


@pytest.mark.parametrize(
    "threshold,selected_count",
    [(0.0, 8), (0.5, 4), (1.0, 3), (2.0, 100), (0.5, 1)],
)
def test_conformer_pairwise_rmsd_and_greedy_selection_parity(
    monkeypatch: pytest.MonkeyPatch,
    threshold: float,
    selected_count: int,
) -> None:
    coords, heavy = _synthetic_conformer_ensemble()
    calls = _patch_conformer_kernel_counter(monkeypatch)
    monkeypatch.delenv(
        conformers_module._RUST_CONFORMERS_DISABLE_ENV, raising=False
    )
    native_matrix, native_selected, native_min = (
        conformers_module._conformer_rmsd_and_diversity_select(
            coords,
            heavy,
            diversity_rmsd_angstrom=threshold,
            selected_count=selected_count,
        )
    )
    monkeypatch.setenv(conformers_module._RUST_CONFORMERS_DISABLE_ENV, "1")
    python_matrix, python_selected, python_min = (
        conformers_module._conformer_rmsd_and_diversity_select(
            coords,
            heavy,
            diversity_rmsd_angstrom=threshold,
            selected_count=selected_count,
        )
    )
    monkeypatch.delenv(
        conformers_module._RUST_CONFORMERS_DISABLE_ENV, raising=False
    )
    assert calls.get("conformer_pairwise_rmsd_and_select", 0) >= 1
    _assert_tensor_close(native_matrix, python_matrix, "matrix")
    assert native_selected == python_selected
    assert len(native_min) == len(native_selected)
    for native_value, python_value in zip(native_min, python_min):
        if python_value is None:
            assert native_value is None
        else:
            assert native_value is not None
            _assert_float_close(native_value, python_value, "minimum_rmsd")
    # empty/single selection boundaries
    empty = torch.zeros((0, 10, 3), dtype=torch.float64)
    _, empty_selected, empty_min = (
        conformers_module._conformer_rmsd_and_diversity_select(
            empty,
            heavy,
            diversity_rmsd_angstrom=threshold,
            selected_count=selected_count,
        )
    )
    assert empty_selected == ()
    assert empty_min == ()
    single = coords[:1]
    _, single_selected, single_min = (
        conformers_module._conformer_rmsd_and_diversity_select(
            single,
            heavy,
            diversity_rmsd_angstrom=threshold,
            selected_count=selected_count,
        )
    )
    assert single_selected == (0,)
    assert single_min == (None,)


def test_conformer_alignment_parity_and_collinear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coords, heavy = _synthetic_conformer_ensemble()
    moving = coords[2]
    reference = coords[0]
    calls = _patch_conformer_kernel_counter(monkeypatch)
    monkeypatch.delenv(
        conformers_module._RUST_CONFORMERS_DISABLE_ENV, raising=False
    )
    native_aligned, native_rotation, native_translation = (
        conformers_module._aligned_to_reference(
            moving, reference, heavy
        )
    )
    monkeypatch.setenv(conformers_module._RUST_CONFORMERS_DISABLE_ENV, "1")
    python_aligned, python_rotation, python_translation = (
        conformers_module._aligned_to_reference(
            moving, reference, heavy
        )
    )
    assert calls.get("conformer_kabsch_align", 0) >= 1
    _assert_tensor_close(native_aligned, python_aligned, "aligned")
    _assert_tensor_close(native_rotation, python_rotation, "rotation")
    _assert_tensor_close(
        native_translation, python_translation, "translation"
    )
    assert float(torch.linalg.det(native_rotation).item()) == pytest.approx(1.0)
    collinear = torch.tensor(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 0.0, 0.0]],
        dtype=torch.float64,
    )
    valid_target = torch.tensor(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]],
        dtype=torch.float64,
    )
    for disable in (False, True):
        if disable:
            monkeypatch.setenv(
                conformers_module._RUST_CONFORMERS_DISABLE_ENV, "1"
            )
        else:
            monkeypatch.delenv(
                conformers_module._RUST_CONFORMERS_DISABLE_ENV,
                raising=False,
            )
        with pytest.raises(
            conformers_module.ConformerPreparationError,
            match="non-collinear",
        ):
            conformers_module._aligned_to_reference(
                collinear, valid_target, (0, 1, 2)
            )


def test_conformer_internal_clash_filter_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generator = torch.Generator().manual_seed(99)
    coords = torch.randn((4, 8, 3), generator=generator, dtype=torch.float64)
    coords[1, 0] = coords[1, 1] + torch.tensor(
        [0.2, 0.0, 0.0], dtype=torch.float64
    )
    coords[2, 3] = coords[2, 4] + torch.tensor(
        [0.05, 0.0, 0.0], dtype=torch.float64
    )
    atom_indices = (0, 1, 2, 3, 4, 5)
    radii = (1.7, 1.7, 1.5, 1.5, 1.6, 1.6)
    excluded = ((0, 1), (1, 2))
    calls = _patch_conformer_kernel_counter(monkeypatch)
    monkeypatch.delenv(
        conformers_module._RUST_CONFORMERS_DISABLE_ENV, raising=False
    )
    native_safe, native_ratio, native_count = (
        conformers_module._internal_clash_filter(
            coords,
            atom_indices,
            radii,
            excluded,
            overlap_scale=0.75,
        )
    )
    monkeypatch.setenv(conformers_module._RUST_CONFORMERS_DISABLE_ENV, "1")
    python_safe, python_ratio, python_count = (
        conformers_module._internal_clash_filter(
            coords,
            atom_indices,
            radii,
            excluded,
            overlap_scale=0.75,
        )
    )
    assert calls.get("conformer_internal_clash_filter", 0) >= 1
    assert torch.equal(native_safe, python_safe)
    assert torch.equal(native_count, python_count)
    assert torch.allclose(
        native_ratio, python_ratio, atol=ATOL, rtol=0.0, equal_nan=True
    )
    assert conformers_module.internal_clash_filter is (
        conformers_module._internal_clash_filter
    )
    # empty ensemble and no non-excluded pairs boundaries (native enabled)
    monkeypatch.delenv(
        conformers_module._RUST_CONFORMERS_DISABLE_ENV, raising=False
    )
    empty = torch.zeros((0, 8, 3), dtype=torch.float64)
    empty_safe, empty_ratio, empty_count = (
        conformers_module._internal_clash_filter(
            empty,
            atom_indices,
            radii,
            excluded,
            overlap_scale=0.75,
        )
    )
    assert tuple(empty_safe.shape) == (0,)
    assert tuple(empty_ratio.shape) == (0,)
    assert tuple(empty_count.shape) == (0,)
    single = coords[:1]
    safe_one, ratio_one, count_one = (
        conformers_module._internal_clash_filter(
            single,
            (0, 1),
            (1.7, 1.7),
            ((0, 1),),
            overlap_scale=0.75,
        )
    )
    assert bool(safe_one[0].item()) is True
    assert math.isinf(float(ratio_one[0].item()))
    assert int(count_one[0].item()) == 0


def test_deterministic_conformer_ensemble_native_vs_python_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("rdkit")
    config = ConformerPreparationConfig(
        candidate_count=4,
        selected_count=2,
        random_seed=12345,
        max_optimization_iterations=50,
        energy_window_kcal_mol=20.0,
        diversity_rmsd_angstrom=0.25,
    )
    monkeypatch.delenv(
        conformers_module._RUST_CONFORMERS_DISABLE_ENV, raising=False
    )
    native_ensemble = prepare_deterministic_conformer_ensemble(
        "CCCC", config=config
    )
    monkeypatch.setenv(conformers_module._RUST_CONFORMERS_DISABLE_ENV, "1")
    python_ensemble = prepare_deterministic_conformer_ensemble(
        "CCCC", config=config
    )
    monkeypatch.delenv(
        conformers_module._RUST_CONFORMERS_DISABLE_ENV, raising=False
    )
    assert len(native_ensemble.records) == len(python_ensemble.records)
    assert [row.source_conformer_index for row in native_ensemble.records] == [
        row.source_conformer_index for row in python_ensemble.records
    ]
    assert [row.conformer_id for row in native_ensemble.records] == [
        row.conformer_id for row in python_ensemble.records
    ]
    _assert_tensor_close(
        native_ensemble.system.coordinates,
        python_ensemble.system.coordinates,
        "ensemble_coordinates",
    )
    for native_row, python_row in zip(
        native_ensemble.records, python_ensemble.records
    ):
        if python_row.minimum_selected_rmsd_angstrom is None:
            assert native_row.minimum_selected_rmsd_angstrom is None
        else:
            assert native_row.minimum_selected_rmsd_angstrom is not None
            _assert_float_close(
                native_row.minimum_selected_rmsd_angstrom,
                python_row.minimum_selected_rmsd_angstrom,
                "minimum_selected_rmsd",
            )

def test_missing_native_module_or_function_falls_back_losslessly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = _synthetic_context()
    policy = GuidedPlacementPolicy(multi_anchor_max_points=3)
    conformer = _synthetic_conformer()
    base_rotation = torch.eye(3, dtype=torch.float64)
    pocket_center = torch.tensor([0.75, -0.25, 1.0], dtype=torch.float64)
    kwargs = dict(
        context=context,
        policy=policy,
        conformer=conformer,
        base_rotation=base_rotation,
        pocket_center=pocket_center,
        translation_radius_angstrom=0.5,
        seed=7,
        proposal_index=3,
    )
    python_guided = _run_guided_python(monkeypatch, **kwargs)
    coords, heavy = _synthetic_conformer_ensemble()
    monkeypatch.setenv(conformers_module._RUST_CONFORMERS_DISABLE_ENV, "1")
    python_rmsd = conformers_module._heavy_atom_rmsd(
        coords[1], coords[0], heavy
    )
    monkeypatch.delenv(
        conformers_module._RUST_CONFORMERS_DISABLE_ENV, raising=False
    )
    # Simulate an older native extension that lacks the new functions.
    monkeypatch.setitem(
        sys.modules, "betelgeuze_engine_v2_native", types.SimpleNamespace()
    )
    assert guided_module._native_multi_anchor_kernel() is None
    assert (
        conformers_module._native_conformers_kernel(
            "conformer_kabsch_rmsd"
        )
        is None
    )
    monkeypatch.delenv(
        guided_module._RUST_GUIDED_PLACEMENT_DISABLE_ENV, raising=False
    )
    fallback_guided = _multi_anchor_transform(**kwargs)
    fallback_rmsd = conformers_module._heavy_atom_rmsd(
        coords[1], coords[0], heavy
    )
    _assert_guided_equal(fallback_guided, python_guided)
    _assert_float_close(fallback_rmsd, python_rmsd, "fallback_rmsd")
