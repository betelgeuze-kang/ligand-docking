"""Step 6 Wave 3 tests: Rust ILS guided-seed initialization contract.

These tests use only NumPy and the native extension (no PyTorch import) to
exercise the optional keyword-only ``guided_seeds`` argument on
``run_rust_ils_docking``.
"""

from __future__ import annotations

import math
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

import betelgeuze_engine_v2_native as native
from betelgeuze_engine_v2._numpy_molecular import (
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
    atomic_number_for_element,
)
from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

TIMING_KEYS = frozenset({"grid_build_ms", "ils_mc_bfgs_ms", "exact_polish_ms"})
BASE_KWARGS = {
    "master_seed": 7,
    "exhaustiveness": 2,
    "mc_steps": 8,
    "grid_spacing": 0.8,
    "grid_margin": 2.0,
    "n_polish": 2,
    "cluster_rmsd": 1.0,
    "thread_count": 2,
    "mc_bfgs_iters": 8,
    "polish_bfgs_iters": 12,
}

SEED_A = [12.0, -9.0, 6.0, 1.0, 0.0, 0.0, 0.0]
SEED_B = [-12.0, 9.0, -6.0, 0.7071067811865476, 0.0, 0.0, 0.7071067811865476]
SEED_C = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
SEED_D = [3.0, 4.0, -2.0, 0.5, 0.5, 0.5, 0.5]


def _make_system(
    atoms_spec: list[tuple[str, str, tuple[float, float, float]]],
    bonds_spec: list[tuple[int, int, float]],
    *,
    res_name: str,
    system_id: str,
) -> AllAtomSystem:
    atoms = []
    coords = []
    for index, (name, element, xyz) in enumerate(atoms_spec):
        atoms.append(
            Atom(
                index=index,
                name=name,
                element=element,
                atomic_number=atomic_number_for_element(element),
                residue_index=0,
                partial_charge_e=0.0,
            )
        )
        coords.append(xyz)
    bonds = [
        Bond(index=index, atom_i=min(i, j), atom_j=max(i, j), order=order)
        for index, (i, j, order) in enumerate(bonds_spec)
    ]
    residue = Residue(
        index=0,
        name=res_name,
        chain_index=0,
        sequence_number=1,
        atom_indices=tuple(range(len(atoms))),
        entity_type="non_polymer" if res_name == "LIG" else "polymer",
        hetero=res_name == "LIG",
    )
    chain = Chain(index=0, chain_id="A", residue_indices=(0,))
    return AllAtomSystem(
        system_id=system_id,
        atoms=tuple(atoms),
        bonds=tuple(bonds),
        residues=(residue,),
        chains=(chain,),
        coordinates=np.asarray([coords], dtype=np.float64),
        provenance=StructureProvenance(source_format="synthetic", source_id=system_id),
    )


def _build_fixture():
    ligand = _make_system(
        [
            ("C1", "C", (-2.6, 0.0, 0.0)),
            ("C2", "C", (-1.3, 0.0, 0.0)),
            ("C3", "C", (0.0, 0.0, 0.0)),
            ("C4", "C", (1.3, 1.0, 0.0)),
            ("C5", "C", (2.6, 1.0, 0.5)),
        ],
        [(0, 1, 1.0), (1, 2, 1.0), (2, 3, 1.0), (3, 4, 1.0)],
        res_name="LIG",
        system_id="w3_guided_ligand",
    )
    receptor = _make_system(
        [
            (
                f"C{i + 1}",
                "C",
                (
                    5.0 * math.cos(2.0 * math.pi * i / 12.0),
                    5.0 * math.sin(2.0 * math.pi * i / 12.0),
                    1.2 if i % 2 else -1.2,
                ),
            )
            for i in range(12)
        ],
        [],
        res_name="ALA",
        system_id="w3_guided_receptor",
    )
    topology = detect_nested_rotatable_bonds(ligand)
    assert topology.n_rot == 2
    session = ScorerV2Session(
        receptor,
        ligand,
        (0.0, 0.0, 0.0),
        (12.0, 12.0, 12.0),
        rotors=topology.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(w_box=1.0),
    )
    ref_coords = np.ascontiguousarray(ligand.coordinates[0], dtype=np.float64)
    return {
        "session": session,
        "ref_coords": ref_coords,
        "heavy_mask": list(topology.heavy_mask),
        "bonds": list(topology.bonds),
        "rotatable_bonds": list(topology.rotatable_bonds),
    }


_FIXTURE = None


def _fixture():
    global _FIXTURE
    if _FIXTURE is None:
        _FIXTURE = _build_fixture()
    return _FIXTURE


_SENTINEL = object()


def _run(guided_seeds=_SENTINEL, **overrides):
    fixture = _fixture()
    kwargs = dict(BASE_KWARGS)
    kwargs.update(overrides)
    if guided_seeds is not _SENTINEL:
        kwargs["guided_seeds"] = guided_seeds
    return native.run_rust_ils_docking(
        fixture["session"]._native,
        fixture["ref_coords"],
        fixture["heavy_mask"],
        fixture["bonds"],
        fixture["rotatable_bonds"],
        **kwargs,
    )


def _assert_same_result(actual, expected, ignore_keys=()):
    assert set(actual) == set(expected)
    for key in sorted(actual):
        if key in TIMING_KEYS:
            assert isinstance(actual[key], float) and np.isfinite(actual[key])
            continue
        if key in ignore_keys:
            continue
        if key == "poses":
            assert len(actual[key]) == len(expected[key])
            for pose_a, pose_b in zip(actual[key], expected[key]):
                assert set(pose_a) == set(pose_b)
                for pose_key in sorted(pose_a):
                    if pose_key == "coordinates":
                        assert np.array_equal(pose_a[pose_key], pose_b[pose_key])
                    elif pose_key == "score_terms":
                        assert pose_a[pose_key] == pose_b[pose_key]
                    else:
                        assert pose_a[pose_key] == pose_b[pose_key], (pose_key, pose_a[pose_key], pose_b[pose_key])
            continue
        assert actual[key] == expected[key], key


def test_default_none_and_empty_guided_seeds_keep_default_contract():
    res_omitted = _run()
    res_none = _run(guided_seeds=None)
    res_empty = _run(guided_seeds=[])
    for result in (res_omitted, res_none, res_empty):
        assert "guided_seed_count" not in result
        assert "guided_seed_worker_ids" not in result
        assert result["n_rot"] == 2
        assert result["exhaustiveness"] == BASE_KWARGS["exhaustiveness"]
        assert len(result["poses"]) >= 1
    _assert_same_result(res_none, res_omitted)
    _assert_same_result(res_empty, res_omitted)
    _assert_same_result(_run(guided_seeds=[]), res_omitted)
    # Empty sequence tuple is also default behavior without seeded keys.
    res_empty_tuple = _run(guided_seeds=())
    assert "guided_seed_count" not in res_empty_tuple
    _assert_same_result(res_empty_tuple, res_omitted)


def test_seeded_run_reports_metadata_and_is_deterministic():
    seeds = [SEED_A, SEED_B]
    first = _run(guided_seeds=seeds)
    second = _run(guided_seeds=seeds)
    assert first["guided_seed_count"] == 2
    assert first["guided_seed_worker_ids"] == [0, 1]
    _assert_same_result(first, second)
    # More seeds than workers are bounded to exhaustiveness; validated extras are ignored.
    bounded = _run(guided_seeds=[SEED_A, SEED_B, SEED_C, SEED_D], exhaustiveness=2, thread_count=2)
    assert bounded["guided_seed_count"] == 2
    assert bounded["guided_seed_worker_ids"] == [0, 1]
    # Different input containers (lists vs tuples) behave identically.
    tuple_seeds = tuple(tuple(seed) for seed in seeds[:1])
    list_seeds = [list(seeds[0])]
    _assert_same_result(_run(guided_seeds=list_seeds), _run(guided_seeds=tuple_seeds))
    # Non-unit quaternion is normalized to the same deterministic seed.
    normalized = _run(guided_seeds=[[SEED_A[0], SEED_A[1], SEED_A[2], 2.0, 0.0, 0.0, 0.0]])
    _assert_same_result(_run(guided_seeds=[SEED_A]), normalized)


def test_guided_seed_changes_initialization_and_supports_one_to_four_seeds():
    base = _run(exhaustiveness=1, thread_count=1, mc_steps=2, mc_bfgs_iters=2, polish_bfgs_iters=2, n_polish=1)
    seeded_a = _run(guided_seeds=[SEED_A], exhaustiveness=1, thread_count=1, mc_steps=2, mc_bfgs_iters=2, polish_bfgs_iters=2, n_polish=1)
    seeded_b = _run(guided_seeds=[SEED_B], exhaustiveness=1, thread_count=1, mc_steps=2, mc_bfgs_iters=2, polish_bfgs_iters=2, n_polish=1)
    assert "guided_seed_count" not in base
    assert seeded_a["guided_seed_count"] == 1 and seeded_a["guided_seed_worker_ids"] == [0]
    assert seeded_b["guided_seed_count"] == 1
    pose_base = base["poses"][0]
    pose_a = seeded_a["poses"][0]
    pose_b = seeded_b["poses"][0]
    assert not np.array_equal(pose_base["coordinates"], pose_a["coordinates"])
    assert not np.array_equal(pose_base["coordinates"], pose_b["coordinates"])
    assert not np.array_equal(pose_a["coordinates"], pose_b["coordinates"])
    assert pose_base["translation"] != pose_a["translation"]
    assert pose_a["translation"] != pose_b["translation"]
    assert pose_a["total_score"] != pose_base["total_score"]

    all_seeds = [SEED_A, SEED_B, SEED_C, SEED_D]
    for count in (1, 2, 3, 4):
        result = _run(guided_seeds=all_seeds[:count], exhaustiveness=4, thread_count=2)
        assert result["guided_seed_count"] == count
        assert result["guided_seed_worker_ids"] == list(range(count))
        assert len(result["poses"]) >= 1


def test_invalid_guided_seeds_raise_value_error():
    invalid_cases = [
        [[float("nan"), 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]],
        [[0.0, float("inf"), 0.0, 1.0, 0.0, 0.0, 0.0]],
        [[0.0, 0.0, 0.0, 1.0, 0.0, 0.0]],
        [[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0]],
        [[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]],
        [[1.0e9, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]],
        [[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, "bad"]],
        [[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]] * 65,
        "not-a-seed-list",
        [1, 2, 3, 4, 5, 6, 7],
    ]
    for bad_seeds in invalid_cases:
        with pytest.raises(ValueError):
            _run(guided_seeds=bad_seeds)


def test_seeded_run_is_bit_deterministic_across_thread_counts():
    seeds = [SEED_A, SEED_B, SEED_C]
    common = {"exhaustiveness": 4, "mc_steps": 8, "n_polish": 2}
    res_t1_a = _run(guided_seeds=seeds, thread_count=1, **common)
    res_t1_b = _run(guided_seeds=seeds, thread_count=1, **common)
    res_t4_a = _run(guided_seeds=seeds, thread_count=4, **common)
    res_t4_b = _run(guided_seeds=seeds, thread_count=4, **common)
    for result in (res_t1_a, res_t4_a):
        assert result["guided_seed_count"] == 3
        assert result["guided_seed_worker_ids"] == [0, 1, 2]
    _assert_same_result(res_t1_a, res_t1_b)
    _assert_same_result(res_t4_a, res_t4_b)
    _assert_same_result(res_t1_a, res_t4_a, ignore_keys={"thread_count"})


def _no_torch_smoke() -> dict[str, object]:
    assert sys.modules.get("torch") is None, "torch import attempted"
    result = _run(guided_seeds=[SEED_A], exhaustiveness=1, thread_count=1, mc_steps=2, mc_bfgs_iters=2, polish_bfgs_iters=2, n_polish=1)
    assert sys.modules.get("torch") is None, "torch import attempted"
    assert result["guided_seed_count"] == 1
    assert result["guided_seed_worker_ids"] == [0]
    return {"torch_absent": True, "guided_seed_count": result["guided_seed_count"]}


def test_native_guided_seed_call_works_without_torch_import():
    probe = (
        "import importlib.util, sys\n"
        "sys.modules['torch'] = None\n"
        f"spec = importlib.util.spec_from_file_location('w3_guided_probe', {str(Path(__file__))!r})\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "info = module._no_torch_smoke()\n"
        "assert info['torch_absent'] is True\n"
        "print(info)\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert completed.returncode == 0, f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    assert "torch_absent" in completed.stdout
