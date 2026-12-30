"""Step 12 Track 1 W3 quality tests for Rust ILS search and affinity grid build.

All fixtures are synthetic and offline: adaptive MC schedule, low-rotor
concerted/fine-local moves, SplitMix64 determinism, and <=1e-12 f64 grid
accuracy against exact scorer_v2 on aligned grid-node poses.
"""
from __future__ import annotations

import math
from pathlib import Path
import sys

import numpy as np
import pytest
import torch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import betelgeuze_engine_v2_native as native  # noqa: E402
from betelgeuze_engine_v2.docking.scorer_v2 import (  # noqa: E402
    ScorerV2Config,
    ScorerV2Session,
)
from betelgeuze_engine_v2.docking.torsion_tree import (  # noqa: E402
    detect_nested_rotatable_bonds,
)
from betelgeuze_engine_v2.molecular.models import (  # noqa: E402
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    atomic_number_for_element,
)


def _atom(index: int, element: str) -> Atom:
    return Atom(
        index=index,
        name=f"{element}{index}",
        element=element,
        atomic_number=atomic_number_for_element(element),
        residue_index=0,
        partial_charge_e=0.0,
    )


def _all_atom_system(
    system_id: str,
    coordinates: np.ndarray,
    elements: list[str],
    bonds: list[tuple[int, int]],
    *,
    residue_name: str,
    entity_type: str,
    hetero: bool,
) -> AllAtomSystem:
    coords = np.asarray(coordinates, dtype=np.float64)
    atoms = tuple(_atom(index, element) for index, element in enumerate(elements))
    bond_records = tuple(
        Bond(index=index, atom_i=min(a, b), atom_j=max(a, b), order=1.0)
        for index, (a, b) in enumerate(bonds)
    )
    residue = Residue(
        index=0,
        name=residue_name,
        chain_index=0,
        sequence_number=1,
        atom_indices=tuple(range(len(atoms))),
        entity_type=entity_type,
        hetero=hetero,
    )
    chain = Chain(index=0, chain_id="A", residue_indices=(0,))
    return AllAtomSystem(
        system_id=system_id,
        atoms=atoms,
        bonds=bond_records,
        residues=(residue,),
        chains=(chain,),
        coordinates=torch.as_tensor(np.expand_dims(coords, axis=0), dtype=torch.float64),
        provenance=StructureProvenance(
            source_format="synthetic", source_id=system_id
        ),
    )


def _single_atom_system(coord: tuple[float, float, float], element: str, name: str) -> AllAtomSystem:
    return _all_atom_system(
        name,
        np.asarray([coord], dtype=np.float64),
        [element],
        [],
        residue_name="LIG" if name == "lig" else "ALA",
        entity_type="ligand" if name == "lig" else "polymer",
        hetero=name == "lig",
    )


def _chain_ligand_system(n_heavy: int) -> AllAtomSystem:
    coords = np.asarray(
        [
            [
                1.25 * index,
                0.55 * math.sin(1.1 * index),
                0.35 * math.cos(0.7 * index),
            ]
            for index in range(n_heavy)
        ],
        dtype=np.float64,
    )
    bonds = [(index, index + 1) for index in range(n_heavy - 1)]
    return _all_atom_system(
        f"synth_lig_{n_heavy}",
        coords,
        ["C"] * n_heavy,
        bonds,
        residue_name="LIG",
        entity_type="ligand",
        hetero=True,
    )


def _pocket_receptor(ligand_coords: np.ndarray, *, seed: int = 123, n_atoms: int = 14) -> AllAtomSystem:
    rng = np.random.default_rng(seed)
    elements_cycle = ["C", "C", "N", "O", "C", "S"]
    center = ligand_coords.mean(axis=0)
    receptor_coords = []
    elements = []
    for index in range(n_atoms):
        anchor = ligand_coords[index % len(ligand_coords)]
        for _ in range(80):
            direction = rng.normal(size=3)
            direction /= np.linalg.norm(direction)
            position = center + rng.uniform(4.0, 5.5) * direction
            if float(np.min(np.linalg.norm(ligand_coords - position[None, :], axis=1))) >= 3.0:
                break
        else:
            position = anchor + np.asarray([4.0, 0.0, 0.0])
        receptor_coords.append(position)
        elements.append(elements_cycle[index % len(elements_cycle)])
    return _all_atom_system(
        f"synth_rec_{seed}",
        np.asarray(receptor_coords, dtype=np.float64),
        elements,
        [],
        residue_name="ALA",
        entity_type="polymer",
        hetero=False,
    )


def _synthetic_session(n_heavy: int, *, seed: int = 123):
    ligand = _chain_ligand_system(n_heavy)
    coords = np.asarray(ligand.coordinates[0].numpy(), dtype=np.float64)
    receptor = _pocket_receptor(coords, seed=seed)
    topo = detect_nested_rotatable_bonds(ligand)
    center = [float(v) for v in coords.mean(axis=0)]
    size = [18.0, 18.0, 18.0]
    session = ScorerV2Session(
        receptor,
        ligand,
        center,
        size,
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )
    ref = np.ascontiguousarray(coords, dtype=np.float64)
    return ligand, topo, session, ref


def _run_ils(session, topo, ref, **overrides):
    kwargs = dict(
        master_seed=7,
        exhaustiveness=1,
        mc_steps=0,
        grid_spacing=0.5,
        grid_margin=2.0,
        n_polish=1,
        cluster_rmsd=1.0,
        thread_count=1,
        mc_bfgs_iters=2,
        polish_bfgs_iters=2,
    )
    kwargs.update(overrides)
    return native.run_rust_ils_docking(
        session._native,
        ref,
        list(topo.heavy_mask),
        list(topo.bonds),
        list(topo.rotatable_bonds),
        **kwargs,
    )


def test_affinity_grid_build_matches_exact_scorer_v2_within_1e_12():
    lig = _single_atom_system((0.0, 0.0, 0.0), "C", "lig")
    coords = np.asarray([[0.0, 0.0, 0.0]], dtype=np.float64)
    for receptor_x in (3.5, 3.7, 4.0, 4.15, 5.0):
        rec = _single_atom_system((receptor_x, 0.0, 0.0), "C", "rec")
        session = ScorerV2Session(
            rec, lig, [0.0, 0.0, 0.0], [12.0, 12.0, 12.0], rotors=[], config=ScorerV2Config()
        )
        grid = native.NativeAffinityGrid(
            session._native, spacing=0.30, margin=3.0, grid_precision="f64"
        )
        grid_energy, grid_grad = grid.eval_total_and_grad(session._native, coords)
        exact_energy = float(session.score_terms(coords, soft_core=False)["total_score"])
        assert abs(float(grid_energy) - exact_energy) <= 1.0e-12, (
            receptor_x,
            grid_energy,
            exact_energy,
        )
        assert np.all(np.isfinite(np.asarray(grid_grad, dtype=np.float64)))
        # Deterministic rebuild must reproduce the same grid value.
        grid_again = native.NativeAffinityGrid(
            session._native, spacing=0.30, margin=3.0, grid_precision="f64"
        )
        energy_again, _ = grid_again.eval_total_and_grad(session._native, coords)
        assert float(energy_again) == float(grid_energy)


def test_adaptive_mc_schedule_and_exhaustiveness_boost_rules():
    cases = [
        (3, 0, 432),   # n_rot <= 2: (420 + 0 + 4*3)
        (6, 3, 725),   # n_rot <= 5: (500 + 65*3 + 5*6)
        (9, 6, 1175),  # n_rot >= 6: (560 + 95*6 + 5*9)
    ]
    for n_heavy, expected_rot, expected_steps in cases:
        _, topo, session, ref = _synthetic_session(n_heavy)
        assert topo.n_rot == expected_rot
        result = _run_ils(
            session,
            topo,
            ref,
            exhaustiveness=1,
            mc_steps=0,
            n_polish=1,
        )
        assert int(result["n_rot"]) == expected_rot
        assert int(result["exhaustiveness"]) == 1
        assert int(result["mc_steps_per_worker"]) == expected_steps
        assert len(result["poses"]) >= 1
    # Low-rotor (n_rot=0) default e16/mc0 now auto-bumps to 24 workers.
    _, topo, session, ref = _synthetic_session(3)
    assert topo.n_rot == 0
    auto = _run_ils(
        session,
        topo,
        ref,
        exhaustiveness=12,
        mc_steps=0,
        n_polish=1,
        thread_count=2,
    )
    assert int(auto["exhaustiveness"]) == 24
    assert int(auto["mc_steps_per_worker"]) == 432
    # Explicit mc_steps > 0 keeps exhaustiveness and exact explicit step count.
    explicit = _run_ils(
        session,
        topo,
        ref,
        exhaustiveness=16,
        mc_steps=5,
        n_polish=1,
        thread_count=2,
    )
    assert int(explicit["exhaustiveness"]) == 16
    assert int(explicit["mc_steps_per_worker"]) == 5


def test_low_rotor_concerted_and_fine_local_moves_deterministic():
    for n_heavy, expected_rot in ((3, 0), (6, 3)):
        _, topo, session, ref = _synthetic_session(n_heavy)
        assert topo.n_rot == expected_rot
        kwargs = dict(
            master_seed=11,
            exhaustiveness=1,
            mc_steps=240,
            grid_spacing=0.5,
            grid_margin=2.0,
            n_polish=1,
            thread_count=1,
            mc_bfgs_iters=1,
            polish_bfgs_iters=1,
            trace=True,
            trace_max_events=2000,
        )
        first = native.run_rust_ils_docking(
            session._native,
            ref,
            list(topo.heavy_mask),
            list(topo.bonds),
            list(topo.rotatable_bonds),
            **kwargs,
        )
        trace_mc = [
            event for event in first["trace"] if event["stage"] == "search_mc"
        ]
        move_types = [event["move_type"] for event in trace_mc]
        assert len(move_types) == 240
        assert set(move_types) == {"concerted", "fine_local", "single_group"}
        concerted = move_types.count("concerted")
        fine_local = move_types.count("fine_local")
        single = move_types.count("single_group")
        assert 40 <= concerted <= 90, (n_heavy, concerted)
        assert 22 <= fine_local <= 55, (n_heavy, fine_local)
        assert concerted + fine_local + single == 240
        # Bit-exact repeat of the same deterministic SplitMix64 trajectory.
        second = native.run_rust_ils_docking(
            session._native,
            ref,
            list(topo.heavy_mask),
            list(topo.bonds),
            list(topo.rotatable_bonds),
            **kwargs,
        )
        second_moves = [
            event["move_type"] for event in second["trace"] if event["stage"] == "search_mc"
        ]
        assert second_moves == move_types
        p1, p2 = first["poses"][0], second["poses"][0]
        assert float(p1["total_score"]) == float(p2["total_score"])
        assert np.array_equal(
            np.asarray(p1["coordinates"], dtype=np.float64),
            np.asarray(p2["coordinates"], dtype=np.float64),
        )


def test_adaptive_search_is_bit_exact_across_thread_counts():
    _, topo, session, ref = _synthetic_session(4, seed=321)
    common = dict(
        master_seed=19,
        exhaustiveness=2,
        mc_steps=0,
        grid_spacing=0.5,
        grid_margin=2.0,
        n_polish=2,
        thread_count=1,
        mc_bfgs_iters=2,
        polish_bfgs_iters=2,
    )
    run_t1 = native.run_rust_ils_docking(
        session._native,
        ref,
        list(topo.heavy_mask),
        list(topo.bonds),
        list(topo.rotatable_bonds),
        **common,
    )
    run_t2 = native.run_rust_ils_docking(
        session._native,
        ref,
        list(topo.heavy_mask),
        list(topo.bonds),
        list(topo.rotatable_bonds),
        **{**common, "thread_count": 2},
    )
    assert int(run_t1["exhaustiveness"]) == 2
    assert int(run_t1["mc_steps_per_worker"]) == run_t2["mc_steps_per_worker"]
    assert int(run_t1["mc_steps_per_worker"]) == 481  # n_rot=1, n_heavy=4: 420+45+16
    assert len(run_t1["poses"]) == len(run_t2["poses"]) >= 1
    for pose_a, pose_b in zip(run_t1["poses"], run_t2["poses"]):
        assert float(pose_a["total_score"]) == float(pose_b["total_score"])
        assert np.array_equal(
            np.asarray(pose_a["coordinates"], dtype=np.float64),
            np.asarray(pose_b["coordinates"], dtype=np.float64),
        )
        assert np.array_equal(
            np.asarray(pose_a["translation"], dtype=np.float64),
            np.asarray(pose_b["translation"], dtype=np.float64),
        )
        assert np.array_equal(
            np.asarray(pose_a["quaternion"], dtype=np.float64),
            np.asarray(pose_b["quaternion"], dtype=np.float64),
        )
        assert np.array_equal(
            np.asarray(pose_a["torsions"], dtype=np.float64),
            np.asarray(pose_b["torsions"], dtype=np.float64),
        )


def _off_lattice_gradient_fixture():
    ligand = _all_atom_system(
        "grad_lig",
        np.asarray([[0.0, 0.0, 0.0], [1.5, 0.0, 0.0], [0.0, 1.5, 0.0]], dtype=np.float64),
        ["C", "C", "C"],
        [(0, 1), (1, 2)],
        residue_name="LIG",
        entity_type="ligand",
        hetero=True,
    )
    receptor_coords = [
        [sx * 4.0, sy * 4.0, sz * 4.0]
        for sx in (-1.0, 1.0)
        for sy in (-1.0, 1.0)
        for sz in (-1.0, 1.0)
    ]
    receptor = _all_atom_system(
        "grad_rec",
        np.asarray(receptor_coords, dtype=np.float64),
        ["C"] * len(receptor_coords),
        [],
        residue_name="ALA",
        entity_type="polymer",
        hetero=False,
    )
    session = ScorerV2Session(
        receptor,
        ligand,
        [0.0, 0.0, 0.0],
        [20.0, 20.0, 20.0],
        rotors=(),
        config=ScorerV2Config(),
    )
    return ligand, session


def test_off_lattice_multiatom_grid_gradient_matches_central_difference():
    ligand, session = _off_lattice_gradient_fixture()
    grid = native.NativeAffinityGrid(
        session._native, spacing=0.30, margin=3.0, grid_precision="f64"
    )
    base = np.asarray(ligand.coordinates[0].numpy(), dtype=np.float64)
    # Fractional grid-node offset ensures trilinear interpolation is active.
    coords = base + np.asarray([0.07, 0.11, 0.13], dtype=np.float64)
    energy, grad = grid.eval_total_and_grad(session._native, coords)
    grad = np.asarray(grad, dtype=np.float64)
    assert math.isfinite(float(energy))
    assert np.all(np.isfinite(grad))
    eps = 1.0e-5
    max_err = 0.0
    for atom_index in range(coords.shape[0]):
        for axis in range(3):
            plus = coords.copy()
            minus = coords.copy()
            plus[atom_index, axis] += eps
            minus[atom_index, axis] -= eps
            e_plus, _ = grid.eval_total_and_grad(session._native, plus)
            e_minus, _ = grid.eval_total_and_grad(session._native, minus)
            fd = (float(e_plus) - float(e_minus)) / (2.0 * eps)
            max_err = max(max_err, abs(fd - float(grad[atom_index, axis])))
    assert max_err < 1.0e-6, f"off-lattice grid gradient FD max error {max_err}"


def test_invalid_grid_spacing_and_huge_dimension_fail_closed():
    _, _, session, _ = _synthetic_session(3)
    for bad_spacing in (0.0, -0.30, 0.01, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            native.NativeAffinityGrid(
                session._native, spacing=bad_spacing, margin=3.0, grid_precision="f64"
            )
    for bad_margin in (float("nan"), -1.0, 1.0e12):
        with pytest.raises(ValueError):
            native.NativeAffinityGrid(
                session._native, spacing=0.30, margin=bad_margin, grid_precision="f64"
            )
    with pytest.raises(ValueError):
        native.NativeReceptorGridCache(
            session._native,
            spacing=0.30,
            margin=1.0e12,
            grid_precision="f64",
            thread_count=1,
            prebuild_palette=False,
        )
