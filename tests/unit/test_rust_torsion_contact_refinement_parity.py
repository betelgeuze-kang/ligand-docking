"""Python vs Rust parity tests for torsion-contact refinement kernels.

Synthetic ligand/receptor systems only: no real evaluation data, vault,
tokens, network, freeze, or actual evaluation are used.
"""

from __future__ import annotations

import math
import os
from dataclasses import replace

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from betelgeuze_engine_v2 import (  # noqa: E402
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
)
from betelgeuze_engine_v2.docking import (  # noqa: E402
    DockingScope,
    PocketDefinition,
    build_element_aware_authenticated_known_pocket_docking_problem,
)
from betelgeuze_engine_v2.docking.proposals import (  # noqa: E402
    bind_docking_proposal_state,
)
from betelgeuze_engine_v2.docking.torsion_contact_refinement import (  # noqa: E402
    InteractionAwareTorsionContactConfigV7,
    InteractionAwareTorsionContactEnsembleRefinerV7,
    _receptor_clearance_statistics,
)
from betelgeuze_engine_v2.docking import torsion_contact_refinement as tcr  # noqa: E402

NATIVE_FUNCTIONS = (
    "p0_torsion_rotated_subtree",
    "p0_torsion_receptor_penalty_by_atom",
    "p0_torsion_internal_pair_penalties",
    "p0_torsion_receptor_clearance",
    "p0_torsion_contact_batch_refine",
)


def _native_has_kernels() -> bool:
    try:
        import betelgeuze_engine_v2_native as native
    except Exception:
        return False
    return all(callable(getattr(native, name, None)) for name in NATIVE_FUNCTIONS)


pytestmark = pytest.mark.skipif(
    not _native_has_kernels(),
    reason="rebuilt betelgeuze_engine_v2_native with torsion-contact kernels is not on PYTHONPATH",
)

ENVS = (
    "BETELGEUZE_DISABLE_RUST_TORSION_CONTACT",
    "BETELGEUZE_DISABLE_RUST_TORSION_CONTACT_REFINEMENT",
)


def _prov(name: str, digest: str) -> StructureProvenance:
    return StructureProvenance(
        source_format="unit",
        source_id=name,
        source_sha256=digest,
        parser_name="torsion-contact-fixture",
        parser_version="1.0.0",
    )


def _ligand6() -> AllAtomSystem:
    coords = [
        [0.0, 0.0, 0.0],
        [1.5, 0.0, 0.0],
        [2.8, 0.6, 0.1],
        [4.2, 0.3, -0.1],
        [5.4, 1.0, 0.2],
        [6.6, 0.6, 0.4],
    ]
    elements = ["C", "C", "N", "C", "O", "C"]
    numbers = {"C": 6, "N": 7, "O": 8}
    atoms = tuple(
        Atom(
            index=index,
            name=f"L{index}",
            element=element,
            atomic_number=numbers[element],
            residue_index=0,
        )
        for index, element in enumerate(elements)
    )
    bonds = tuple(
        Bond(index=index, atom_i=index, atom_j=index + 1, order=1.0)
        for index in range(5)
    )
    return AllAtomSystem(
        system_id="synthetic-torsion-ligand6",
        atoms=atoms,
        bonds=bonds,
        residues=(
            Residue(
                index=0,
                name="LIG",
                chain_index=0,
                sequence_number=1,
                atom_indices=tuple(range(6)),
            ),
        ),
        chains=(Chain(index=0, chain_id="L", residue_indices=(0,)),),
        coordinates=torch.tensor([coords], dtype=torch.float64),
        provenance=_prov("torsion-lig6", "a" * 64),
    )


def _receptor_shell(*, count: int = 120, clash: bool = False) -> AllAtomSystem:
    coords: list[list[float]] = []
    for index in range(count):
        if clash and index < 6:
            coords.append([0.5 + 0.3 * index, 0.2, 0.1])
            continue
        u = (index + 0.5) / count
        phi = math.acos(1.0 - 2.0 * u)
        theta = index * 2.399963229728653
        radius = 5.5 + (index % 7) * 0.5
        coords.append(
            [
                radius * math.sin(phi) * math.cos(theta),
                radius * math.sin(phi) * math.sin(theta),
                radius * math.cos(phi),
            ]
        )
    elements = ["C", "N", "O", "S"]
    numbers = {"C": 6, "N": 7, "O": 8, "S": 16}
    atoms = tuple(
        Atom(
            index=index,
            name=f"R{index}",
            element=elements[index % 4],
            atomic_number=numbers[elements[index % 4]],
            residue_index=0,
        )
        for index in range(count)
    )
    return AllAtomSystem(
        system_id="synthetic-torsion-receptor",
        atoms=atoms,
        bonds=(),
        residues=(
            Residue(
                index=0,
                name="REC",
                chain_index=0,
                sequence_number=1,
                atom_indices=tuple(range(count)),
            ),
        ),
        chains=(Chain(index=0, chain_id="A", residue_indices=(0,)),),
        coordinates=torch.tensor([coords], dtype=torch.float64),
        provenance=_prov("torsion-receptor", "b" * 64),
    )


def _pocket() -> PocketDefinition:
    return PocketDefinition(
        scope=DockingScope.KNOWN_POCKET,
        method_id="synthetic-torsion-pocket",
        method_version="1.0.0",
        coordinate_frame_id="prepared-receptor-frame-v1",
        center=torch.tensor([0.0, 0.0, 0.0], dtype=torch.float64),
        radius_angstrom=25.0,
        source_artifact_sha256="c" * 64,
        implementation_source_sha256="d" * 64,
    )


def _folded4() -> tuple[AllAtomSystem, AllAtomSystem]:
    # Reuse the same synthetic 4-atom folded geometry as existing tests.
    from tests.unit.test_engine_v2_element_contact_round8 import _ligand, _receptor

    ligand = replace(
        _ligand(),
        coordinates=torch.tensor(
            [
                [
                    [0.0, 1.0, 0.0],
                    [0.0, 0.0, 0.0],
                    [1.4, 0.0, 0.0],
                    [1.4, 1.0, 0.0],
                ]
            ],
            dtype=torch.float64,
        ),
    )
    return ligand, _receptor(overlapping=True)


def _build_refiner(
    *,
    ligand: AllAtomSystem,
    receptor: AllAtomSystem,
    max_receptor_penalty: float = 100.0,
):
    authority = build_element_aware_authenticated_known_pocket_docking_problem(
        receptor,
        ligand,
        _pocket(),
    )
    source = bind_docking_proposal_state(
        coordinates=ligand.coordinates[0],
        torsion_angles=torch.zeros(ligand.atom_count, dtype=torch.float64),
        rotation=torch.eye(3, dtype=torch.float64),
        translation=torch.zeros(3, dtype=torch.float64),
        proposal_index=0,
        seed=11,
        problem_fingerprint_sha256=authority.problem.fingerprint_sha256,
        search_space_fingerprint_sha256=authority.search_space.fingerprint_sha256,
    )
    config = InteractionAwareTorsionContactConfigV7(
        minimum_selected_final_receptor_penalty=0.0,
        maximum_selected_final_receptor_penalty=max_receptor_penalty,
    )
    refiner = InteractionAwareTorsionContactEnsembleRefinerV7(
        authority,
        receptor,
        ligand,
        implementation_source_sha256="b" * 64,
        v3_proposal_indices=(0,),
        torsion_config=config,
    )
    return refiner, source


def _run_mode(disable_rust: bool, fn):
    previous = {name: os.environ.get(name) for name in ENVS}
    try:
        for name in ENVS:
            os.environ.pop(name, None)
        if disable_rust:
            os.environ["BETELGEUZE_DISABLE_RUST_TORSION_CONTACT"] = "1"
        return fn()
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _assert_numeric_parity(left, right, path: str = "result") -> None:
    if isinstance(left, bool) or isinstance(right, bool):
        assert left is right, f"{path}: bool mismatch {left!r} != {right!r}"
        return
    if isinstance(left, (int, np.integer)) and isinstance(right, (int, np.integer)):
        assert int(left) == int(right), f"{path}: int mismatch {left!r} != {right!r}"
        return
    if isinstance(left, torch.Tensor) or isinstance(right, torch.Tensor):
        left_t = torch.as_tensor(left, dtype=torch.float64)
        right_t = torch.as_tensor(right, dtype=torch.float64)
        assert left_t.shape == right_t.shape, f"{path}: tensor shape mismatch"
        assert float((left_t - right_t).abs().max().item()) <= 1.0e-12, f"{path}: tensor mismatch"
        return
    if (
        isinstance(left, (float, np.floating))
        or isinstance(right, (float, np.floating))
        or left is None
        or right is None
    ):
        if left is None or right is None:
            assert left is None and right is None, f"{path}: None mismatch"
            return
        assert abs(float(left) - float(right)) <= 1.0e-12, (
            f"{path}: float mismatch {left!r} != {right!r}"
        )
        return
    if isinstance(left, dict) and isinstance(right, dict):
        assert set(left) == set(right), f"{path}: key mismatch"
        for key in sorted(left):
            _assert_numeric_parity(left[key], right[key], f"{path}.{key}")
        return
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        assert len(left) == len(right), f"{path}: length mismatch"
        for index, (one, two) in enumerate(zip(left, right)):
            _assert_numeric_parity(one, two, f"{path}[{index}]")
        return
    assert left == right, f"{path}: value mismatch {left!r} != {right!r}"


def _compare_receipts(left: dict, right: dict) -> None:
    decision_keys = (
        "torsion_evaluated",
        "torsion_variant_available",
        "torsion_selected",
        "lane",
        "selection_reason",
        "torsion_evaluation_skip_reason",
        "accepted_steps",
        "evaluated_torsion_steps",
        "accepted_torsion_steps",
        "torsion_step_budget",
        "torsion_trial_objective_evaluation_count",
        "objective_evaluation_count",
        "evaluation_stopped_after_selection_window_became_unreachable",
        "rotatable_child_atom_indices",
    )
    for key in decision_keys:
        assert left[key] == right[key], f"receipt decision mismatch: {key}"
    for move_key in ("evaluated_torsion_moves", "accepted_torsion_moves"):
        left_moves = left[move_key]
        right_moves = right[move_key]
        assert len(left_moves) == len(right_moves), f"move count mismatch: {move_key}"
        for left_move, right_move in zip(left_moves, right_moves):
            assert (
                left_move["rotatable_child_atom_index"]
                == right_move["rotatable_child_atom_index"]
            )
            assert (
                left_move["delta_radians_binary64_hex"]
                == right_move["delta_radians_binary64_hex"]
            )
            for numeric_key in (
                "receptor_penalty_binary64_hex",
                "internal_penalty_binary64_hex",
                "combined_penalty_binary64_hex",
            ):
                assert abs(
                    float.fromhex(left_move[numeric_key])
                    - float.fromhex(right_move[numeric_key])
                ) <= 1.0e-12, f"move numeric mismatch: {move_key}.{numeric_key}"
    for key in (
        "baseline_v6_receptor_penalty_binary64_hex",
        "optimized_receptor_penalty_binary64_hex",
        "baseline_v6_internal_penalty_binary64_hex",
        "optimized_internal_penalty_binary64_hex",
        "baseline_v6_combined_penalty_binary64_hex",
        "optimized_combined_penalty_binary64_hex",
        "final_combined_penalty_binary64_hex",
        "evaluated_total_torsion_path_radians_binary64_hex",
    ):
        assert abs(float.fromhex(left[key]) - float.fromhex(right[key])) <= 1.0e-12, (
            f"receipt numeric mismatch: {key}"
        )


def test_native_toggle_and_missing_function_fallback(monkeypatch) -> None:
    assert tcr._native_torsion_function("p0_torsion_rotated_subtree") is not None
    monkeypatch.setenv("BETELGEUZE_DISABLE_RUST_TORSION_CONTACT", "1")
    assert tcr._native_torsion_function("p0_torsion_rotated_subtree") is None
    monkeypatch.setenv("BETELGEUZE_DISABLE_RUST_TORSION_CONTACT_REFINEMENT", "1")
    monkeypatch.delenv("BETELGEUZE_DISABLE_RUST_TORSION_CONTACT", raising=False)
    assert tcr._native_torsion_function("p0_torsion_receptor_penalty_by_atom") is None
    monkeypatch.delenv("BETELGEUZE_DISABLE_RUST_TORSION_CONTACT_REFINEMENT", raising=False)

    ligand = _ligand6()
    receptor = _receptor_shell(count=32)
    monkeypatch.setattr(tcr, "_native_torsion_function", lambda name: None)
    refiner, source = _build_refiner(ligand=ligand, receptor=receptor)
    out = refiner.refine(source, max_steps=20)
    receipt = refiner.receipts[source.fingerprint_sha256]
    assert out.coordinates.shape == ligand.coordinates[0].shape
    assert receipt["accepted_torsion_steps"] >= 0


def test_rotated_subtree_kernel_parity_and_degenerate_error() -> None:
    import betelgeuze_engine_v2_native as native

    rng = np.random.default_rng(1301)
    coords = torch.from_numpy(rng.normal(size=(18, 3)) * 2.0).to(torch.float64)
    parent, rotor = 1, 2
    indices = torch.tensor([2, 3, 4, 5, 9, 10, 11], dtype=torch.long)
    origin = coords[parent]
    axis = coords[rotor] - origin
    axis = axis / torch.linalg.vector_norm(axis)
    vectors = coords[indices] - origin
    cross = torch.cross(axis.expand_as(vectors), vectors, dim=1)
    projection = (vectors * axis).sum(dim=1, keepdim=True) * axis
    for delta in (-math.pi / 8.0, 0.0, math.pi / 32.0, 1.23456789, math.pi / 2.0):
        cosine, sine = math.cos(delta), math.sin(delta)
        rotated = vectors * cosine + cross * sine + projection * (1.0 - cosine)
        expected = coords.clone()
        expected[indices] = origin + rotated
        raw = native.p0_torsion_rotated_subtree(
            coords.numpy(), parent, rotor, indices.numpy(), delta
        )
        observed = torch.from_numpy(np.asarray(raw, dtype=np.float64))
        _assert_numeric_parity(expected, observed)
        # Deterministic repeat.
        raw2 = native.p0_torsion_rotated_subtree(
            coords.numpy(), parent, rotor, indices.numpy(), delta
        )
        assert np.array_equal(raw, raw2)

    # Degenerate central bond must fail closed.
    degenerate = coords.clone()
    degenerate[rotor] = degenerate[parent]
    with pytest.raises(ValueError, match="degenerate"):
        native.p0_torsion_rotated_subtree(
            degenerate.numpy(), parent, rotor, indices.numpy(), 0.3
        )


def test_receptor_internal_and_clearance_kernels_parity() -> None:
    import betelgeuze_engine_v2_native as native

    rng = np.random.default_rng(1302)
    ligand = torch.from_numpy(rng.normal(size=(12, 3)) * 3.0).to(torch.float64)
    receptor = torch.from_numpy(rng.normal(size=(300, 3)) * 6.0).to(torch.float64)
    ligand_radii = torch.from_numpy(rng.uniform(1.2, 2.2, size=12)).to(torch.float64)
    receptor_radii = torch.from_numpy(rng.uniform(1.2, 2.2, size=300)).to(torch.float64)
    epsilon = 1.0e-9
    receptor_scale = 0.72
    internal_scale = 0.80

    # Receptor penalty parity (normal and dense-clash).
    for offset in (0.0, -4.0):
        shifted = ligand + offset
        expected = torch.zeros(len(shifted), dtype=torch.float64)
        for start in range(0, len(receptor), 4096):
            stop = min(start + 4096, len(receptor))
            rec = receptor[start:stop]
            radii = receptor_radii[start:stop]
            delta = shifted[:, None, :] - rec[None, :, :]
            distance = torch.linalg.vector_norm(delta, dim=-1).clamp_min(epsilon)
            cutoff = receptor_scale * (ligand_radii[:, None] + radii[None, :])
            overlap = (cutoff - distance).clamp_min(0.0)
            expected += (overlap * overlap * overlap * overlap).sum(dim=1)
        raw = native.p0_torsion_receptor_penalty_by_atom(
            shifted.numpy(),
            ligand_radii.numpy(),
            receptor.numpy(),
            receptor_radii.numpy(),
            epsilon,
            receptor_scale,
        )
        _assert_numeric_parity(expected, raw)

    first = torch.tensor([0, 1, 2, 3, 4, 5], dtype=torch.long)
    second = torch.tensor([3, 4, 5, 6, 7, 8], dtype=torch.long)
    delta = ligand[first] - ligand[second]
    distance = torch.linalg.vector_norm(delta, dim=-1).clamp_min(epsilon)
    cutoff = internal_scale * (ligand_radii[first] + ligand_radii[second])
    overlap = (cutoff - distance).clamp_min(0.0)
    expected_internal = overlap * overlap * overlap * overlap
    raw_internal = native.p0_torsion_internal_pair_penalties(
        ligand.numpy(),
        first.numpy(),
        second.numpy(),
        ligand_radii.numpy(),
        epsilon,
        internal_scale,
    )
    _assert_numeric_parity(expected_internal, raw_internal)
    # Empty internal pair set is a meaningful boundary case.
    empty = native.p0_torsion_internal_pair_penalties(
        ligand.numpy(),
        np.zeros(0, dtype=np.int64),
        np.zeros(0, dtype=np.int64),
        ligand_radii.numpy(),
        epsilon,
        internal_scale,
    )
    assert len(empty) == 0

    # Clearance statistics parity using the public Python path with toggle A/B.
    if hasattr(native, "p0_torsion_receptor_clearance"):
        indices = tuple(range(len(receptor)))
        a = _run_mode(
            True,
            lambda: _receptor_clearance_statistics(
                ligand,
                receptor_coordinates=receptor,
                ligand_radii=ligand_radii,
                receptor_radii=receptor_radii,
                receptor_atom_indices=indices,
            ),
        )
        b = _run_mode(
            False,
            lambda: _receptor_clearance_statistics(
                ligand,
                receptor_coordinates=receptor,
                ligand_radii=ligand_radii,
                receptor_radii=receptor_radii,
                receptor_atom_indices=indices,
            ),
        )
        _assert_numeric_parity(a.to_dict(), b.to_dict())


@pytest.mark.parametrize("clash", [False, True])
def test_full_multi_rotor_refine_python_rust_ab_parity(clash: bool) -> None:
    def run(disable_rust: bool):
        def fn():
            ligand = _ligand6()
            receptor = _receptor_shell(count=120, clash=clash)
            refiner, source = _build_refiner(ligand=ligand, receptor=receptor)
            if disable_rust:
                # Toggle is set by _run_mode before fn executes.
                pass
            refined = refiner.refine(source, max_steps=30)
            receipt = dict(refiner.receipts[source.fingerprint_sha256])
            return refined, receipt, refiner

        return _run_mode(disable_rust, fn)

    left, left_receipt, left_refiner = run(True)
    right, right_receipt, right_refiner = run(False)

    assert len(left_refiner._rotor_indices) >= 3
    assert left_refiner._rotor_indices == right_refiner._rotor_indices
    _assert_numeric_parity(left.coordinates, right.coordinates)
    _assert_numeric_parity(left.torsion_angles, right.torsion_angles)
    _compare_receipts(left_receipt, right_receipt)
    # At least one torsion trial must have run so the native path is exercised.
    assert left_receipt["torsion_trial_objective_evaluation_count"] > 0
    assert right_receipt["torsion_trial_objective_evaluation_count"] > 0
    assert left_receipt["torsion_selected"] is True
    assert right_receipt["torsion_selected"] is True


def test_folded_four_atom_boundary_refine_parity() -> None:
    ligand, receptor = _folded4()

    def run(disable_rust: bool):
        def fn():
            refiner, source = _build_refiner(
                ligand=ligand, receptor=receptor, max_receptor_penalty=4.0
            )
            refined = refiner.refine(source, max_steps=50)
            return refined, dict(refiner.receipts[source.fingerprint_sha256])

        return _run_mode(disable_rust, fn)

    left, left_receipt = run(True)
    right, right_receipt = run(False)
    _assert_numeric_parity(left.coordinates, right.coordinates)
    _compare_receipts(left_receipt, right_receipt)
    assert left_receipt["accepted_torsion_steps"] > 0
    assert right_receipt["accepted_torsion_steps"] > 0


def test_single_atom_empty_inputs_and_capacity_errors() -> None:
    import betelgeuze_engine_v2_native as native

    # Single atom: no pairs, receptor penalty zero away from receptor.
    single = np.array([[0.0, 0.0, 0.0]], dtype=np.float64)
    raw = native.p0_torsion_internal_pair_penalties(
        single,
        np.zeros(0, dtype=np.int64),
        np.zeros(0, dtype=np.int64),
        np.array([1.7], dtype=np.float64),
        1.0e-9,
        0.8,
    )
    assert len(raw) == 0

    penalty = native.p0_torsion_receptor_penalty_by_atom(
        single,
        np.array([1.7], dtype=np.float64),
        np.array([[10.0, 0.0, 0.0]], dtype=np.float64),
        np.array([1.7], dtype=np.float64),
        1.0e-9,
        0.72,
    )
    assert penalty[0] == 0.0

    # Shape and index errors fail closed with ValueError.
    with pytest.raises(ValueError):
        native.p0_torsion_rotated_subtree(
            single, 0, 1, np.array([0], dtype=np.int64), 0.1
        )
    with pytest.raises(ValueError):
        native.p0_torsion_receptor_penalty_by_atom(
            single,
            np.array([1.7, 1.7], dtype=np.float64),
            np.array([[10.0, 0.0, 0.0]], dtype=np.float64),
            np.array([1.7], dtype=np.float64),
            1.0e-9,
            0.72,
        )
    with pytest.raises(ValueError):
        native.p0_torsion_receptor_clearance(
            np.zeros((0, 3), dtype=np.float64),
            np.array([], dtype=np.float64),
            np.array([[1.0, 1.0, 1.0]], dtype=np.float64),
            np.array([1.7], dtype=np.float64),
            [0],
        )
    with pytest.raises(ValueError):
        native.p0_torsion_internal_pair_penalties(
            single,
            np.array([0], dtype=np.int64),
            np.array([5], dtype=np.int64),
            np.array([1.7], dtype=np.float64),
            1.0e-9,
            0.8,
        )


def test_native_direct_smoke_kernel_id_and_determinism() -> None:
    import betelgeuze_engine_v2_native as native

    assert getattr(native, "TORSION_CONTACT_RUST_KERNEL_ID", "").startswith(
        "betelgeuze.engine_v2_native.torsion_contact_refinement.rust"
    )
    coords = np.array([[0.0, 0.0, 0.0], [1.5, 0.0, 0.0]], dtype=np.float64)
    spectra = [
        native.p0_torsion_receptor_clearance(
            coords,
            np.array([1.7, 1.7], dtype=np.float64),
            np.array([[6.0, 0.0, 0.0], [9.0, 0.0, 0.0]], dtype=np.float64),
            np.array([1.7, 1.7], dtype=np.float64),
            [10, 20],
        ),
        native.p0_torsion_receptor_clearance(
            coords,
            np.array([1.7, 1.7], dtype=np.float64),
            np.array([[6.0, 0.0, 0.0], [9.0, 0.0, 0.0]], dtype=np.float64),
            np.array([1.7, 1.7], dtype=np.float64),
            [10, 20],
        ),
    ]
    assert spectra[0] == spectra[1]
    assert spectra[0]["minimum_distance_angstrom"] == pytest.approx(4.5, abs=1.0e-12)
    assert spectra[0]["minimum_distance_receptor_atom_index"] == 10


# ---------------------------------------------------------------------------
# Step 13-14: full V6/V7 external-loop Rust batch parity tests.
# ---------------------------------------------------------------------------

from betelgeuze_engine_v2.docking.proposals import (  # noqa: E402
    bind_docking_proposal_state as _batch_bind_proposal_state,
)


def _batch_rotation(axis: np.ndarray, angle: float) -> np.ndarray:
    axis = axis / np.linalg.norm(axis)
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    return np.array(
        [
            [c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
            [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
            [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)],
        ],
        dtype=np.float64,
    )


def _batch_case(
    pose_count: int,
    *,
    receptor_count: int = 120,
    clash: bool = False,
    v3_indices: tuple[int, ...] | None = None,
):
    ligand = _ligand6()
    receptor = _receptor_shell(count=receptor_count, clash=clash)
    authority = build_element_aware_authenticated_known_pocket_docking_problem(
        receptor, ligand, _pocket()
    )
    rng = np.random.default_rng(1400 + pose_count + int(clash))
    base = ligand.coordinates[0].numpy()
    proposals = []
    for index in range(pose_count):
        rotation = _batch_rotation(
            rng.normal(size=3), float(rng.uniform(-math.pi, math.pi))
        )
        translation = rng.normal(size=3) * 0.45
        coords = base @ rotation.T + translation
        proposals.append(
            _batch_bind_proposal_state(
                coordinates=torch.from_numpy(coords),
                torsion_angles=torch.zeros(ligand.atom_count, dtype=torch.float64),
                rotation=torch.from_numpy(rotation),
                translation=torch.from_numpy(translation),
                proposal_index=index,
                seed=300 + index,
                problem_fingerprint_sha256=authority.problem.fingerprint_sha256,
                search_space_fingerprint_sha256=authority.search_space.fingerprint_sha256,
            )
        )
    config = InteractionAwareTorsionContactConfigV7(
        minimum_selected_final_receptor_penalty=0.0,
        maximum_selected_final_receptor_penalty=100.0,
    )
    refiner = InteractionAwareTorsionContactEnsembleRefinerV7(
        authority,
        receptor,
        ligand,
        implementation_source_sha256="b" * 64,
        v3_proposal_indices=(
            tuple(range(pose_count)) if v3_indices is None else v3_indices
        ),
        torsion_config=config,
    )
    return refiner, proposals


def _batch_run(disable_rust: bool, pose_count: int, *, clash: bool = False):
    def fn():
        refiner, proposals = _batch_case(pose_count, clash=clash)
        outputs = refiner.refine_batch(proposals, max_steps=30)
        receipts = [
            dict(refiner.receipts[proposal.fingerprint_sha256])
            for proposal in proposals
        ]
        return outputs, receipts

    return _run_mode(disable_rust, fn)


def _batch_signature(receipt: dict, output) -> dict:
    return {
        "coordinates": output.coordinates.to(torch.float64).numpy(),
        "torsion_angles": output.torsion_angles.to(torch.float64).numpy(),
        "torsion_evaluated": bool(receipt["torsion_evaluated"]),
        "torsion_variant_available": bool(receipt["torsion_variant_available"]),
        "torsion_selected": bool(receipt["torsion_selected"]),
        "accepted_torsion_steps": int(receipt["accepted_torsion_steps"]),
        "evaluated_torsion_steps": int(receipt["evaluated_torsion_steps"]),
        "torsion_trial_count": int(
            receipt["torsion_trial_objective_evaluation_count"]
        ),
        "objective_evaluation_count": int(receipt["objective_evaluation_count"]),
        "accepted_steps": int(receipt["accepted_steps"]),
        "lane": str(receipt["lane"]),
        "selection_reason": str(receipt["selection_reason"]),
        "optimized_receptor": float.fromhex(
            receipt["optimized_receptor_penalty_binary64_hex"]
        ),
        "optimized_internal": float.fromhex(
            receipt["optimized_internal_penalty_binary64_hex"]
        ),
        "final_combined": float.fromhex(
            receipt["final_combined_penalty_binary64_hex"]
        ),
    }


def _assert_batch_parity(
    disable_left: bool,
    disable_right: bool,
    pose_count: int,
    *,
    clash: bool = False,
) -> None:
    left_outputs, left_receipts = _batch_run(
        disable_left, pose_count, clash=clash
    )
    right_outputs, right_receipts = _batch_run(
        disable_right, pose_count, clash=clash
    )
    assert len(left_outputs) == len(right_outputs) == pose_count
    for left_output, right_output, left_receipt, right_receipt in zip(
        left_outputs, right_outputs, left_receipts, right_receipts
    ):
        _assert_numeric_parity(left_output.coordinates, right_output.coordinates)
        _assert_numeric_parity(left_output.torsion_angles, right_output.torsion_angles)
        left_sig = _batch_signature(left_receipt, left_output)
        right_sig = _batch_signature(right_receipt, right_output)
        for key in (
            "torsion_evaluated",
            "torsion_variant_available",
            "torsion_selected",
            "accepted_torsion_steps",
            "evaluated_torsion_steps",
            "torsion_trial_count",
            "objective_evaluation_count",
            "accepted_steps",
            "lane",
            "selection_reason",
        ):
            assert left_sig[key] == right_sig[key], f"decision mismatch: {key}"
        for key in ("optimized_receptor", "optimized_internal", "final_combined"):
            assert abs(left_sig[key] - right_sig[key]) <= 1.0e-12, (
                f"penalty mismatch: {key}"
            )


@pytest.mark.parametrize("pose_count", [8, 16, 32])
def test_batch_full_v6_v7_loop_parity_8_16_32_poses(pose_count: int) -> None:
    import betelgeuze_engine_v2_native as native

    assert callable(getattr(native, "p0_torsion_contact_batch_refine", None))
    _assert_batch_parity(True, False, pose_count)


@pytest.mark.parametrize("clash", [False, True])
def test_batch_collision_and_boundary_parity(clash: bool) -> None:
    _assert_batch_parity(True, False, 8, clash=clash)


def test_batch_empty_inputs_and_toggle_fallback(monkeypatch) -> None:
    refiner, _proposals = _batch_case(1)
    assert refiner.refine_batch((), max_steps=30) == ()
    monkeypatch.setenv("BETELGEUZE_DISABLE_RUST_TORSION_CONTACT", "1")
    assert tcr._native_torsion_function("p0_torsion_contact_batch_refine") is None
    # Toggle fallback must equal the Python loop path.
    _assert_batch_parity(True, True, 2)
    monkeypatch.delenv("BETELGEUZE_DISABLE_RUST_TORSION_CONTACT", raising=False)

    # Duplicate proposals in a batch fall back and fail exactly like Python.
    refiner, proposals = _batch_case(2)
    with pytest.raises(Exception):
        refiner.refine_batch((proposals[0], proposals[0]), max_steps=30)
    # Already-refined proposal fails closed.
    refiner2, proposals2 = _batch_case(1)
    refiner2.refine(proposals2[0], max_steps=30)
    with pytest.raises(Exception):
        refiner2.refine_batch(proposals2, max_steps=30)


def test_batch_missing_batch_function_uses_python_fallback(monkeypatch) -> None:
    refiner, proposals = _batch_case(2)
    guard = {"value": True}

    original = tcr._native_torsion_function

    def fake_native(name: str):
        if name == "p0_torsion_contact_batch_refine":
            return None
        return original(name)

    monkeypatch.setattr(tcr, "_native_torsion_function", fake_native)
    outputs = refiner.refine_batch(proposals, max_steps=30)
    assert len(outputs) == 2
    for proposal in proposals:
        assert proposal.fingerprint_sha256 in refiner.receipts
        assert "baseline_v6_receipt_payload" in refiner.receipts[
            proposal.fingerprint_sha256
        ]


def test_batch_mixed_non_v3_and_v3_lane_parity() -> None:
    def run(disable_rust: bool):
        def fn():
            refiner, proposals = _batch_case(2, v3_indices=(1,))
            outputs = refiner.refine_batch(proposals, max_steps=12)
            receipts = [
                dict(refiner.receipts[proposal.fingerprint_sha256])
                for proposal in proposals
            ]
            return outputs, receipts

        return _run_mode(disable_rust, fn)

    left_outputs, left_receipts = run(True)
    right_outputs, right_receipts = run(False)
    for left_output, right_output, left_receipt, right_receipt in zip(
        left_outputs, right_outputs, left_receipts, right_receipts
    ):
        _assert_numeric_parity(left_output.coordinates, right_output.coordinates)
        assert left_receipt["torsion_evaluated"] == right_receipt["torsion_evaluated"]
        assert left_receipt["accepted_steps"] == right_receipt["accepted_steps"]
        assert left_receipt["lane"] == right_receipt["lane"]
        assert left_receipt["selection_reason"] == right_receipt["selection_reason"]
    # First proposal is not in the v3 set, second is; both lanes must run.
    assert left_receipts[0]["torsion_evaluated"] is False
    assert left_receipts[1]["torsion_evaluated"] is True
