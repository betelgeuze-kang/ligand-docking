"""Synthetic parity tests for 13-12-W2 native post_relax/interaction kernels.

Native kernels must match the Python reference within atol=1e-12 (or exact
integer/boolean/verdict equality) and always fall back losslessly when the
extension is absent or disabled via BETELGEUZE_DISABLE_RUST_<MODULE>=1.
"""

from __future__ import annotations

import copy
import math
import os
from pathlib import Path
import sys
import types

import numpy as np
import pytest

from betelgeuze_engine_v2.docking import interaction_refinement, post_relax as pr

ROOT = Path(__file__).resolve().parents[2]
NATIVE_ENV_POST = "BETELGEUZE_DISABLE_RUST_POST_RELAX"
NATIVE_ENV_INTERACTION = "BETELGEUZE_DISABLE_RUST_INTERACTION_REFINEMENT"


@pytest.fixture(autouse=True)
def _restore_native_env():
    saved = {
        name: os.environ.get(name)
        for name in (
            NATIVE_ENV_POST,
            NATIVE_ENV_INTERACTION,
            "BETELGEUZE_DISABLE_RUST",
            "BETELGEUZE_DISABLE_RUST_POST_RELAX_INTERACTION",
            "BETELGEUZE_DISABLE_RUST_INTERACTION",
        )
    }
    for name in saved:
        os.environ.pop(name, None)
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _set_mode(*, disable_post: bool, disable_interaction: bool = True) -> None:
    if disable_post:
        os.environ[NATIVE_ENV_POST] = "1"
    else:
        os.environ.pop(NATIVE_ENV_POST, None)
    if disable_interaction:
        os.environ[NATIVE_ENV_INTERACTION] = "1"
    else:
        os.environ.pop(NATIVE_ENV_INTERACTION, None)


def _native_post_available() -> bool:
    return (
        pr._rust_post_relax_module(
            "post_relax_nonbonded_pair_template",
            "post_relax_geometry_arrays",
            "post_relax_strict_gate",
            "post_relax_contact_vdw_proxy",
            "post_relax_gb_energy_gradient",
            "post_relax_apply_internal_step",
        )
        is not None
    )


def _native_interaction_available() -> bool:
    return (
        interaction_refinement._rust_interaction_module(
            "interaction_penalty_direction",
            "interaction_max_penetration_direction",
            "interaction_rotation_torque",
            "interaction_rotate_about_centroid",
        )
        is not None
    )


def _chain_case(atom_count: int = 6):
    elements = ["C"] * atom_count
    coordinates = np.asarray(
        [
            [
                1.5 * index,
                0.8 * (index % 2),
                0.25 * (index % 3),
            ]
            for index in range(atom_count)
        ],
        dtype=np.float64,
    )
    bonds = [
        {
            "atom_i": index,
            "atom_j": index + 1,
            "order": 1.0,
            "aromatic": False,
        }
        for index in range(atom_count - 1)
    ]
    formal_charges = [0] * atom_count
    topology = pr.normalize_ligand_topology(
        atom_count,
        elements,
        ligand_bonds=bonds,
        ligand_formal_charges=formal_charges,
    )
    assert topology is not None
    return coordinates, elements, bonds, formal_charges, topology


def _clash_case():
    coordinates = np.asarray(
        [
            [0.0, 0.0, 0.0],
            [1.5, 0.0, 0.0],
            [10.0, 0.0, 0.0],
            [11.5, 0.0, 0.0],
        ],
        dtype=np.float64,
    )
    elements = ["C", "C", "C", "C"]
    bonds = [
        {"atom_i": 0, "atom_j": 1, "order": 1.0, "aromatic": False},
        {"atom_i": 2, "atom_j": 3, "order": 1.0, "aromatic": False},
    ]
    topology = pr.normalize_ligand_topology(
        4,
        elements,
        ligand_bonds=bonds,
        ligand_formal_charges=[0, 0, 0, 0],
    )
    assert topology is not None
    return coordinates, elements, bonds, topology


def _tetrahedral_case():
    center = np.zeros(3, dtype=np.float64)
    raw = np.asarray(
        [
            [1.0, 1.0, 1.0],
            [1.0, -1.0, -1.0],
            [-1.0, 1.0, -1.0],
            [-1.0, -1.0, 1.0],
        ],
        dtype=np.float64,
    )
    coordinates = np.vstack(
        [center[None, :], raw * (1.5 / math.sqrt(3.0))]
    )
    elements = ["C", "H", "H", "H", "H"]
    bonds = [
        {"atom_i": 0, "atom_j": idx, "order": 1.0, "aromatic": False}
        for idx in range(1, 5)
    ]
    topology = pr.normalize_ligand_topology(
        5,
        elements,
        ligand_bonds=bonds,
        ligand_formal_charges=[0] * 5,
    )
    assert topology is not None
    return coordinates, elements, bonds, topology


def _assert_dict_close(left, right, atol=1.0e-12):
    assert set(left) == set(right)
    for key in left:
        a = left[key]
        b = right[key]
        if isinstance(a, bool) or isinstance(b, bool):
            assert a is b, key
        elif isinstance(a, (int, np.integer)) and isinstance(
            b, (int, np.integer)
        ):
            assert int(a) == int(b), key
        elif isinstance(a, (float, np.floating)) and isinstance(
            b, (float, np.floating)
        ):
            assert abs(float(a) - float(b)) <= atol, (key, a, b)
        elif isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
            np.testing.assert_allclose(
                np.asarray(a), np.asarray(b), atol=atol, rtol=0.0
            )
        elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            assert len(a) == len(b), key
            for x, y in zip(a, b):
                if isinstance(x, (float, np.floating)):
                    assert abs(float(x) - float(y)) <= atol, key
                else:
                    assert x == y, key
        else:
            assert a == b, key


def test_native_toggle_and_missing_symbol_fallback(monkeypatch) -> None:
    monkeypatch.setenv(NATIVE_ENV_POST, "1")
    assert pr._rust_post_relax_module("post_relax_contact_vdw_proxy") is None
    monkeypatch.setenv(NATIVE_ENV_INTERACTION, "1")
    assert (
        interaction_refinement._rust_interaction_module(
            "interaction_penalty_direction"
        )
        is None
    )
    monkeypatch.setattr(
        interaction_refinement.importlib,
        "import_module",
        lambda name: (_ for _ in ()).throw(ImportError(name)),
    )
    monkeypatch.delenv(NATIVE_ENV_INTERACTION, raising=False)
    assert (
        interaction_refinement._rust_interaction_module(
            "interaction_penalty_direction"
        )
        is None
    )


def test_post_relax_pair_template_geometry_and_proxy_parity() -> None:
    if not _native_post_available():
        pytest.skip("native post_relax kernels unavailable")
    coordinates, elements, bonds, _, topology = _chain_case(6)
    rotated = coordinates @ np.asarray(
        [
            [0.0, -1.0, 0.0],
            [1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0],
        ]
    ).T + np.asarray([3.0, -2.0, 1.0])
    receptor = np.asarray(
        [
            [1.0, 0.0, 0.0],
            [4.0, 1.0, 0.5],
            [0.0, 3.0, 1.0],
            [-2.0, 0.0, 2.0],
        ],
        dtype=np.float64,
    )
    ligand_radii = np.asarray([1.7] * 6)
    receptor_radii = np.asarray([1.7] * 4)
    charges = np.asarray([0.1, -0.2, 0.15, 0.0, 0.05, -0.1])
    radii = np.asarray([1.7, 1.7, 1.55, 1.5, 1.7, 1.8])
    outputs = {}
    for disabled in (True, False):
        _set_mode(disable_post=disabled)
        template = pr._build_nonbonded_pair_template(topology, elements)
        reference = pr._build_geometry_reference(
            coordinates,
            elements,
            topology,
            check_rdkit=False,
        )
        reference_rotated = pr._build_geometry_reference(
            rotated,
            elements,
            topology,
            check_rdkit=False,
        )
        contact_energy, contact_gradient = pr._contact_vdw_proxy(
            coordinates,
            ligand_radii=ligand_radii,
            receptor_coordinates=receptor,
            receptor_radii=receptor_radii,
        )
        gb_energy, gb_gradient = pr._gb_term(
            coordinates, charges, radii
        )
        outputs[disabled] = {
            "template": template,
            "reference": reference,
            "reference_rotated": reference_rotated,
            "contact_energy": contact_energy,
            "contact_gradient": contact_gradient,
            "gb_energy": gb_energy,
            "gb_gradient": gb_gradient,
        }
    native = outputs[False]
    python = outputs[True]
    for key in ("atom_i", "atom_j", "vdw_sum"):
        np.testing.assert_array_equal(
            native["template"][key], python["template"][key]
        )
    for label in ("reference", "reference_rotated"):
        left = native[label]
        right = python[label]
        assert len(left["bonds"]) == len(right["bonds"])
        assert len(left["angles"]) == len(right["angles"])
        np.testing.assert_allclose(
            [b["length"] for b in left["bonds"]],
            [b["length"] for b in right["bonds"]],
            atol=1e-12,
            rtol=0.0,
        )
        np.testing.assert_allclose(
            [a["theta"] for a in left["angles"]],
            [a["theta"] for a in right["angles"]],
            atol=1e-12,
            rtol=0.0,
        )
        np.testing.assert_allclose(
            left["nonbonded_arrays"]["distance"],
            right["nonbonded_arrays"]["distance"],
            atol=1e-12,
            rtol=0.0,
        )
        assert left["chiral_centers"] == right["chiral_centers"]
        assert left["planar_centers"] == right["planar_centers"]
        assert len(left["nonbonded"]) == len(right["nonbonded"])
    assert abs(native["contact_energy"] - python["contact_energy"]) <= 1e-12
    np.testing.assert_allclose(
        native["contact_gradient"],
        python["contact_gradient"],
        atol=1e-12,
        rtol=0.0,
    )
    assert abs(native["gb_energy"] - python["gb_energy"]) <= 1e-12
    np.testing.assert_allclose(
        native["gb_gradient"],
        python["gb_gradient"],
        atol=1e-12,
        rtol=0.0,
    )


def test_post_relax_strict_gate_synthetic_parity() -> None:
    if not _native_post_available():
        pytest.skip("native post_relax kernels unavailable")
    cases = []
    coordinates, elements, bonds, _, _ = _chain_case(6)
    cases.append(("normal", coordinates, coordinates + np.asarray([0.01, -0.02, 0.03]), elements, bonds))
    cases.append(("translated", coordinates, coordinates + np.asarray([1.0, 2.0, -0.5]), elements, bonds))
    stretched = coordinates.copy()
    direction = stretched[0] - stretched[1]
    direction = direction / np.linalg.norm(direction)
    stretched[0] = stretched[0] + 0.2 * direction
    cases.append(("bond", coordinates, stretched, elements, bonds))
    tetra_coords, tetra_elements, tetra_bonds, _ = _tetrahedral_case()
    swapped = tetra_coords.copy()
    swapped[[1, 4]] = swapped[[4, 1]]
    cases.append(("chirality", tetra_coords, swapped, tetra_elements, tetra_bonds))
    planar = np.asarray(
        [
            [0.0, 0.0, 0.0],
            [1.5, 0.0, 0.0],
            [-0.75, 1.3, 0.0],
            [-0.75, -1.3, 0.0],
        ],
        dtype=np.float64,
    )
    planar_bonds = [
        {"atom_i": 0, "atom_j": idx, "order": 1.0, "aromatic": False}
        for idx in (1, 2, 3)
    ]
    bent = planar.copy()
    bent[1, 2] = 0.4
    cases.append(("planarity", planar, bent, ["C"] * 4, planar_bonds))
    clash_coords, clash_elements, clash_bonds, _ = _clash_case()
    moved = clash_coords.copy()
    moved[[2, 3]] -= np.asarray([9.2, 0.0, 0.0])
    cases.append(("clash", clash_coords, moved, clash_elements, clash_bonds))
    # Boundary: bond deviation just inside/outside tolerance.
    boundary = coordinates.copy()
    boundary[0] = coordinates[0] + np.asarray([0.01, 0.0, 0.0])
    cases.append(("boundary", coordinates, boundary, elements, bonds))
    for name, original, candidate, elems, bond_defs in cases:
        results = {}
        for disabled in (True, False):
            _set_mode(disable_post=disabled)
            results[disabled] = pr.strict_chemistry_gate(
                original,
                candidate,
                ligand_elements=elems,
                ligand_bonds=bond_defs,
                check_rdkit=False,
            )
        _assert_dict_close(results[False], results[True], atol=1e-12)


def test_internal_step_and_batch_relax_parity() -> None:
    if not _native_post_available():
        pytest.skip("native post_relax kernels unavailable")
    coordinates, elements, bonds, formal_charges, topology = _chain_case(6)
    specs = pr.detect_rotatable_bonds_for_relaxation(topology)
    assert specs
    for spec in specs:
        spec["moving_indices"] = np.asarray(
            spec["moving_atoms"], dtype=np.intp
        )
    batch = pr._build_torsion_batch(specs, len(elements))
    direction = np.asarray(
        [0.03, -0.02, 0.01, 0.02, -0.01, 0.015]
        + [0.004] * len(specs),
        dtype=np.float64,
    )
    pivot = coordinates.mean(axis=0)
    step_results = {}
    for disabled in (True, False):
        _set_mode(disable_post=disabled)
        step_results[disabled] = pr._apply_internal_coordinate_step(
            coordinates,
            direction,
            0.5,
            pivot=pivot,
            rotation_lever=1.0,
            torsion_levers=[1.0] * len(specs),
            rotatable_specs=specs,
            torsion_batch=batch,
        )
    np.testing.assert_allclose(
        step_results[False],
        step_results[True],
        atol=1e-12,
        rtol=0.0,
    )
    receptor = np.asarray(
        [
            [1.0, 0.0, 0.0],
            [4.0, 1.0, 0.5],
            [0.0, 3.0, 1.0],
            [-2.0, 0.0, 2.0],
        ],
        dtype=np.float64,
    )

    def run_relax(disabled: bool):
        _set_mode(disable_post=disabled)
        items = [
            {
                "rank": 1,
                "coordinates": coordinates.tolist(),
                "validity": {"valid": True, "complete": True},
                "score": -1.0,
            }
        ]
        result = pr.run_post_relax_top_k(
            items,
            ligand_atom_count=len(elements),
            ligand_elements=elements,
            ligand_charges=[0.0] * len(elements),
            receptor_coordinates=receptor,
            receptor_elements=["C"] * len(receptor),
            validity_evaluator=lambda point: {
                "valid": True,
                "complete": True,
            },
            scorer_and_grad=None,
            gb_weight=0.05,
            iterations_budget=4,
            max_displacement_angstrom=0.5,
            initial_step_size=0.05,
            ligand_bonds=bonds,
            ligand_formal_charges=formal_charges,
        )
        return result, items

    native_result, native_items = run_relax(False)
    python_result, python_items = run_relax(True)
    pose_native = native_result["poses"][0]
    pose_python = python_result["poses"][0]
    assert (
        native_result["accepted_count"],
        native_result["rejected_count"],
        pose_native["accepted"],
        pose_native["reject_reason"],
    ) == (
        python_result["accepted_count"],
        python_result["rejected_count"],
        pose_python["accepted"],
        pose_python["reject_reason"],
    )
    for key in (
        "energy_before",
        "energy_after",
        "gb_energy_before",
        "gb_energy_after",
        "max_displacement",
        "rms_displacement",
    ):
        assert abs(
            float(pose_native[key]) - float(pose_python[key])
        ) <= 1e-12, key
    np.testing.assert_allclose(
        np.asarray(native_items[0]["coordinates"]),
        np.asarray(python_items[0]["coordinates"]),
        atol=1e-12,
        rtol=0.0,
    )


def test_contact_proxy_collision_rotated_and_empty_boundary() -> None:
    if not _native_post_available():
        pytest.skip("native post_relax kernels unavailable")
    coordinates, elements, _, _, topology = _chain_case(5)
    ligand_radii = np.asarray([1.7] * 5)
    receptor_cases = [
        ("empty", np.zeros((0, 3)), np.zeros(0)),
        ("collision", np.asarray([[0.2, 0.1, 0.0], [1.0, 0.2, 0.1]]), np.asarray([1.7, 1.7])),
        ("rotated", np.asarray([[2.5, -1.0, 0.5], [5.0, 2.0, -1.0], [0.0, 4.0, 1.0]]), np.asarray([1.7, 1.7, 1.7])),
    ]
    charges = np.asarray([0.2, -0.1, 0.0, 0.05, -0.15])
    radii = np.asarray([1.7, 1.7, 1.55, 1.5, 1.7])
    for name, receptor, receptor_radii in receptor_cases:
        outputs = {}
        for disabled in (True, False):
            _set_mode(disable_post=disabled)
            outputs[disabled] = {
                "contact": pr._contact_vdw_proxy(
                    coordinates,
                    ligand_radii=ligand_radii,
                    receptor_coordinates=receptor,
                    receptor_radii=receptor_radii,
                ),
                "gb": pr._gb_term(coordinates, charges, radii),
                "template": pr._build_nonbonded_pair_template(
                    topology, elements
                ),
            }
        native = outputs[False]
        python = outputs[True]
        assert abs(native["contact"][0] - python["contact"][0]) <= 1e-12
        np.testing.assert_allclose(
            native["contact"][1],
            python["contact"][1],
            atol=1e-12,
            rtol=0.0,
        )
        assert abs(native["gb"][0] - python["gb"][0]) <= 1e-12
        np.testing.assert_allclose(
            native["gb"][1], python["gb"][1], atol=1e-12, rtol=0.0
        )
        for key in ("atom_i", "atom_j", "vdw_sum"):
            np.testing.assert_array_equal(
                native["template"][key], python["template"][key]
            )


def _torch_reference(ligand, ligand_radii, receptor, receptor_radii, config):
    import torch

    lc = torch.tensor(ligand, dtype=torch.float64)
    rc = torch.tensor(receptor, dtype=torch.float64)
    lr = torch.tensor(ligand_radii, dtype=torch.float64)
    rr = torch.tensor(receptor_radii, dtype=torch.float64)
    penalty = 0.0
    direction = torch.zeros(3, dtype=torch.float64)
    for start in range(0, len(receptor), 4096):
        stop = min(start + 4096, len(receptor))
        rec = rc[start:stop]
        rec_r = rr[start:stop]
        delta = lc[:, None, :] - rec[None, :, :]
        distance = torch.linalg.vector_norm(delta, dim=-1).clamp_min(
            config.epsilon_angstrom
        )
        cutoff = config.overlap_scale * (lr[:, None] + rec_r[None, :])
        penetration = torch.clamp(cutoff - distance, min=0.0)
        penalty += float(torch.sum(penetration**4).item())
        direction += torch.sum(
            penetration[..., None] ** 3 * delta / distance[..., None],
            dim=(0, 1),
        )
    return penalty, direction.numpy()


def test_interaction_kernel_and_method_parity() -> None:
    if not _native_interaction_available():
        pytest.skip("native interaction kernels unavailable")
    rng = np.random.default_rng(20270102)
    for receptor_count in (5, 80):
        ligand_count = 4
        ligand = rng.normal(scale=3.0, size=(ligand_count, 3))
        receptor = rng.normal(scale=5.0, size=(receptor_count, 3))
        ligand_radii = np.full(ligand_count, 1.7)
        receptor_radii = np.full(receptor_count, 1.7)
        config = types.SimpleNamespace(
            overlap_scale=0.75, epsilon_angstrom=1.0e-9
        )
        native = interaction_refinement._rust_interaction_module(
            "interaction_penalty_direction",
            "interaction_max_penetration_direction",
            "interaction_rotation_torque",
            "interaction_rotate_about_centroid",
        )
        assert native is not None
        ref_penalty, ref_direction = _torch_reference(
            ligand,
            ligand_radii,
            receptor,
            receptor_radii,
            config,
        )
        penalty_np, direction_np = native.interaction_penalty_direction(
            ligand,
            ligand_radii,
            receptor,
            receptor_radii,
            config.overlap_scale,
            config.epsilon_angstrom,
        )
        assert abs(float(penalty_np) - ref_penalty) <= 1e-12
        np.testing.assert_allclose(
            direction_np, ref_direction, atol=1e-12, rtol=0.0
        )
        # Wrapper A/B through a lightweight refiner instance.
        refiner = object.__new__(
            interaction_refinement.InteractionAwareRigidRefinerV3
        )
        refiner._config = config
        import torch

        refiner._receptor_coordinates = torch.tensor(
            receptor, dtype=torch.float64
        )
        refiner._receptor_radii = torch.tensor(
            receptor_radii, dtype=torch.float64
        )
        refiner._ligand_radii = torch.tensor(
            ligand_radii, dtype=torch.float64
        )
        refiner._receptor_coordinates_np = np.ascontiguousarray(receptor)
        refiner._receptor_radii_np = np.ascontiguousarray(receptor_radii)
        refiner._rust_receptor_coordinates_np = refiner._receptor_coordinates_np
        refiner._rust_receptor_radii_np = refiner._receptor_radii_np
        refiner._rust_ligand_radii_np = np.ascontiguousarray(
            ligand_radii
        )

        coords_t = torch.tensor(ligand, dtype=torch.float64)
        outputs = {}
        for disabled in (True, False):
            _set_mode(disable_post=True, disable_interaction=disabled)
            penalty, direction = refiner._penalty_and_direction(
                coords_t
            )
            fallback_direction = (
                refiner._maximum_penetration_direction(coords_t)
            )
            torque = refiner._rotation_torque(coords_t)
            rotation_vector = torch.tensor(
                [0.12, -0.07, 0.05], dtype=torch.float64
            )
            rotated = refiner._rotate_about_centroid(
                coords_t, rotation_vector
            )
            outputs[disabled] = {
                "penalty": penalty,
                "direction": np.asarray(direction.numpy()),
                "fallback_direction": np.asarray(
                    fallback_direction.numpy()
                ),
                "torque": np.asarray(torque.numpy()),
                "rotated": np.asarray(rotated.numpy()),
            }
        native_out = outputs[False]
        python_out = outputs[True]
        assert (
            abs(native_out["penalty"] - python_out["penalty"]) <= 1e-12
        )
        for key in (
            "direction",
            "fallback_direction",
            "torque",
            "rotated",
        ):
            np.testing.assert_allclose(
                native_out[key],
                python_out[key],
                atol=1e-12,
                rtol=0.0,
            )


def test_interaction_refine_full_parity_with_existing_fixture() -> None:
    if not _native_interaction_available():
        pytest.skip("native interaction kernels unavailable")
    sys.path.insert(0, str(ROOT / "tests" / "unit"))
    import test_engine_v2_element_contact_round8 as fixture

    from dataclasses import replace
    import torch

    receptor = replace(
        fixture._receptor(),
        coordinates=torch.tensor(
            [[[-2.4, 0.0, 0.0], [8.0, 8.0, 8.0]]],
            dtype=torch.float64,
        ),
    )
    results = {}
    for disabled in (True, False):
        _set_mode(disable_post=True, disable_interaction=disabled)
        ligand = fixture._ligand()
        authority = (
            fixture.build_element_aware_authenticated_known_pocket_docking_problem(
                receptor, ligand, fixture._pocket()
            )
        )
        proposal = fixture._baseline(authority)
        refiner = interaction_refinement.InteractionAwareRigidRefinerV2(
            authority,
            receptor,
            ligand,
            implementation_source_sha256="f" * 64,
        )
        refined = refiner.refine(proposal, max_steps=10)
        results[disabled] = (
            refined,
            refiner.receipts[proposal.fingerprint_sha256],
        )
    native_refined, native_receipt = results[False]
    python_refined, python_receipt = results[True]
    np.testing.assert_allclose(
        native_refined.coordinates.numpy(),
        python_refined.coordinates.numpy(),
        atol=1e-12,
        rtol=0.0,
    )
    for key in (
        "accepted_steps",
        "line_search_evaluation_count",
        "fallback_direction_step_count",
        "original_pose_valid",
        "schema_id",
        "ranking_score_reused_as_physical_energy",
    ):
        assert native_receipt[key] == python_receipt[key], key
    for key in (
        "initial_penalty_binary64_hex",
        "final_penalty_binary64_hex",
    ):
        assert abs(
            float.fromhex(str(native_receipt[key]))
            - float.fromhex(str(python_receipt[key]))
        ) <= 1e-12, key
    for key in (
        "total_translation_binary64_hex",
    ):
        assert all(
            abs(float.fromhex(a) - float.fromhex(b)) <= 1e-12
            for a, b in zip(native_receipt[key], python_receipt[key])
        )


# ---------------------------------------------------------------------------
# Step 13-15: multi-pose outer-loop batch parity tests.
# ---------------------------------------------------------------------------

_POST_BATCH_ENVS = (
    "BETELGEUZE_DISABLE_RUST_POST_RELAX_BATCH",
    "BETELGEUZE_DISABLE_RUST_POST_RELAX_OUTER_BATCH",
)
_INTERACTION_BATCH_ENVS = (
    "BETELGEUZE_DISABLE_RUST_INTERACTION_BATCH",
    "BETELGEUZE_DISABLE_RUST_INTERACTION_OUTER_BATCH",
)


def _with_env(env_names, set_names):
    class _Ctx:
        def __enter__(self):
            self.previous = {name: os.environ.get(name) for name in env_names}
            for name in env_names:
                os.environ.pop(name, None)
            for name in set_names:
                os.environ[name] = "1"
            return self

        def __exit__(self, *exc):
            for name, value in self.previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    return _Ctx()


def _batch_chain_case(atom_count: int = 8, receptor_count: int = 96):
    elements = ["C", "C", "N", "C", "C", "O", "C", "C"][:atom_count]
    coords = np.asarray(
        [
            [
                1.45 * index,
                0.65 * math.sin(index * 1.1),
                0.35 * math.cos(index * 0.7),
            ]
            for index in range(atom_count)
        ],
        dtype=np.float64,
    )
    bonds = [
        {"atom_i": index, "atom_j": index + 1, "order": 1.0, "aromatic": False}
        for index in range(atom_count - 1)
    ]
    formal = [0] * atom_count
    receptor = np.asarray(
        [
            [
                (7.0 + (index % 7) * 0.4) * math.sin(index * 2.399963229728653),
                (7.0 + (index % 7) * 0.4) * math.cos(index * 2.399963229728653),
                (index % 5 - 2) * 1.1,
            ]
            for index in range(receptor_count)
        ],
        dtype=np.float64,
    )
    return coords, elements, bonds, formal, receptor


def _post_relax_batch_run(
    *,
    disable_batch: bool,
    pose_count: int,
    chemistry_gate: bool,
    clash: bool = False,
):
    coords, elements, bonds, formal, receptor = _batch_chain_case()
    if clash:
        receptor = np.asarray(
            [[0.4, 0.2, 0.1], [1.8, 0.2, 0.0], [8.0, 8.0, 8.0]], dtype=np.float64
        )
    rng = np.random.default_rng(1500 + pose_count + int(clash))
    poses = []
    for _ in range(pose_count):
        pose = coords + rng.normal(size=coords.shape) * 0.12
        poses.append(pose.tolist())

    def _run():
        items = [
            {
                "rank": index + 1,
                "coordinates": list(pose),
                "validity": {"valid": True, "complete": True},
                "score": -float(index),
            }
            for index, pose in enumerate(poses)
        ]
        result = pr.run_post_relax_top_k(
            items,
            ligand_atom_count=len(elements),
            ligand_elements=elements,
            ligand_charges=[0.0] * len(elements),
            receptor_coordinates=receptor,
            receptor_elements=["C"] * len(receptor),
            gb_weight=0.05,
            iterations_budget=6,
            max_displacement_angstrom=0.5,
            initial_step_size=0.05,
            ligand_bonds=bonds if chemistry_gate else None,
            ligand_formal_charges=formal,
            chemistry_gate_enabled=chemistry_gate,
        )
        return result, items

    with _with_env(
        _POST_BATCH_ENVS + ("BETELGEUZE_DISABLE_RUST_POST_RELAX",),
        _POST_BATCH_ENVS if disable_batch else (),
    ):
        return _run()


def _assert_post_relax_batch_parity(
    pose_count: int, *, chemistry_gate: bool, clash: bool = False
) -> None:
    native_result, native_items = _post_relax_batch_run(
        disable_batch=False,
        pose_count=pose_count,
        chemistry_gate=chemistry_gate,
        clash=clash,
    )
    python_result, python_items = _post_relax_batch_run(
        disable_batch=True,
        pose_count=pose_count,
        chemistry_gate=chemistry_gate,
        clash=clash,
    )
    assert native_result["accepted_count"] == python_result["accepted_count"]
    assert native_result["rejected_count"] == python_result["rejected_count"]
    assert (
        native_result["rejected_chemistry_count"]
        == python_result["rejected_chemistry_count"]
    )
    for native_pose, python_pose in zip(
        native_result["poses"], python_result["poses"]
    ):
        for key in ("accepted", "iterations", "reject_reason"):
            assert native_pose[key] == python_pose[key], key
        for key in (
            "energy_before",
            "energy_after",
            "gb_energy_before",
            "gb_energy_after",
            "max_displacement",
            "rms_displacement",
        ):
            assert abs(float(native_pose[key]) - float(python_pose[key])) <= 1.0e-12, key
    np.testing.assert_allclose(
        np.asarray([item["coordinates"] for item in native_items]),
        np.asarray([item["coordinates"] for item in python_items]),
        atol=1.0e-12,
        rtol=0.0,
    )


@pytest.mark.parametrize("pose_count", [8, 16, 32, 64])
def test_post_relax_batch_outer_loop_parity_8_16_32_64(pose_count: int) -> None:
    if pr._rust_post_relax_batch_module("post_relax_batch_optimize") is None:
        pytest.skip("native post_relax batch kernel unavailable")
    _assert_post_relax_batch_parity(pose_count, chemistry_gate=False)


@pytest.mark.parametrize("chemistry_gate", [False, True])
@pytest.mark.parametrize("clash", [False, True])
def test_post_relax_batch_collision_boundary_and_chemistry_gate_parity(
    chemistry_gate: bool, clash: bool
) -> None:
    if pr._rust_post_relax_batch_module("post_relax_batch_optimize") is None:
        pytest.skip("native post_relax batch kernel unavailable")
    _assert_post_relax_batch_parity(
        8, chemistry_gate=chemistry_gate, clash=clash
    )


def test_post_relax_batch_empty_and_toggle_fallback(monkeypatch) -> None:
    if pr._rust_post_relax_batch_module("post_relax_batch_optimize") is None:
        pytest.skip("native post_relax batch kernel unavailable")
    coords, elements, bonds, formal, receptor = _batch_chain_case(4, 16)
    empty_result = pr.run_post_relax_top_k(
        [],
        ligand_atom_count=len(elements),
        ligand_elements=elements,
        ligand_charges=[0.0] * len(elements),
        receptor_coordinates=receptor,
        receptor_elements=["C"] * len(receptor),
        ligand_bonds=bonds,
        ligand_formal_charges=formal,
    )
    assert empty_result["poses"] == []
    assert empty_result["accepted_count"] == 0
    monkeypatch.setenv("BETELGEUZE_DISABLE_RUST_POST_RELAX_BATCH", "1")
    assert pr._rust_post_relax_batch_module("post_relax_batch_optimize") is None
    _assert_post_relax_batch_parity(4, chemistry_gate=False)


def _interaction_v6_batch_run(disable_batch: bool, pose_count: int):
    sys.path.insert(0, str(ROOT / "tests" / "unit"))
    import test_engine_v2_element_contact_round8 as fixture
    from betelgeuze_engine_v2.docking import DockingBudget, generate_bounded_docking_proposals
    from dataclasses import replace
    import torch as _torch

    receptor = replace(
        fixture._receptor(),
        coordinates=_torch.tensor(
            [[[-2.4, 0.0, 0.0], [8.0, 8.0, 8.0]]], dtype=_torch.float64
        ),
    )
    ligand = fixture._ligand()
    authority = fixture.build_element_aware_authenticated_known_pocket_docking_problem(
        receptor, ligand, fixture._pocket()
    )
    proposals = generate_bounded_docking_proposals(
        authority.search_space,
        DockingBudget(
            candidate_count=pose_count,
            top_k=pose_count,
            max_torsions=1,
            translation_radius_angstrom=0.25,
            seed=97,
        ),
        problem=authority.problem,
    )
    with _with_env(
        _INTERACTION_BATCH_ENVS + ("BETELGEUZE_DISABLE_RUST_INTERACTION_REFINEMENT",),
        _INTERACTION_BATCH_ENVS if disable_batch else (),
    ):
        refiner = interaction_refinement.InteractionAwareRigidHybridClearanceEnsembleRefinerV6(
            authority,
            receptor,
            ligand,
            implementation_source_sha256="f" * 64,
            v3_proposal_indices=tuple(range(pose_count)),
        )
        refined = refiner.refine_batch(proposals, max_steps=12)
        receipts = [
            dict(refiner.receipts[proposal.fingerprint_sha256])
            for proposal in proposals
        ]
    return refined, receipts


@pytest.mark.parametrize("pose_count", [8, 16, 32, 64])
def test_interaction_v6_batch_outer_loop_parity_8_16_32_64(
    pose_count: int,
) -> None:
    if interaction_refinement._rust_interaction_batch_module(
        "interaction_batch_refine"
    ) is None:
        pytest.skip("native interaction batch kernel unavailable")
    native_refined, native_receipts = _interaction_v6_batch_run(False, pose_count)
    python_refined, python_receipts = _interaction_v6_batch_run(True, pose_count)
    assert len(native_refined) == len(python_refined) == pose_count
    for native_out, python_out, native_receipt, python_receipt in zip(
        native_refined, python_refined, native_receipts, python_receipts
    ):
        np.testing.assert_allclose(
            native_out.coordinates.numpy(),
            python_out.coordinates.numpy(),
            atol=1.0e-12,
            rtol=0.0,
        )
        for key in (
            "lane",
            "selection_reason",
            "accepted_steps",
            "clearance_selected",
        ):
            assert native_receipt[key] == python_receipt[key], key
        for key in ("initial_penalty_binary64_hex", "final_penalty_binary64_hex"):
            assert abs(
                float.fromhex(native_receipt[key])
                - float.fromhex(python_receipt[key])
            ) <= 1.0e-12, key


def test_interaction_v6_batch_empty_and_toggle_fallback(monkeypatch) -> None:
    if interaction_refinement._rust_interaction_batch_module(
        "interaction_batch_refine"
    ) is None:
        pytest.skip("native interaction batch kernel unavailable")
    # Toggle must disable the batch entrypoint and route to Python fallback.
    assert interaction_refinement._rust_interaction_batch_module(
        "interaction_batch_refine"
    ) is not None
    monkeypatch.setenv("BETELGEUZE_DISABLE_RUST_INTERACTION_BATCH", "1")
    assert interaction_refinement._rust_interaction_batch_module(
        "interaction_batch_refine"
    ) is None
