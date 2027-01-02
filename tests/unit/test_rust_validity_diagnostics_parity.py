"""Python vs Rust parity tests for P0 validity diagnostics native kernels.

All inputs are synthetic ligand/receptor coordinates, elements, roles, and
bond lists.  No real evaluation data, vault, tokens, or network are used.
"""

from __future__ import annotations

import math
import os
from typing import Any

import numpy as np
import pytest

from betelgeuze_engine_v2.docking.p0_validity import diagnostics as dg
from betelgeuze_engine_v2.docking.p0_validity import diagnose_pose
from betelgeuze_engine_v2.docking.p0_validity.diagnostics import (
    ValidityDiagnosticConfig,
    ValidityDiagnosticError,
)

NATIVE_FUNCTIONS = (
    "p0_validity_internal_sparse",
    "p0_validity_internal_bruteforce",
    "p0_validity_cross_sparse",
    "p0_validity_cross_bruteforce",
    "p0_validity_posebusters_minimum_distance",
    "p0_validity_dg_steric_clash",
    "p0_validity_dg_topology",
)


def _native_module_has_kernels() -> bool:
    try:
        import betelgeuze_engine_v2_native as native
    except Exception:
        return False
    return all(callable(getattr(native, name, None)) for name in NATIVE_FUNCTIONS)


pytestmark = pytest.mark.skipif(
    not _native_module_has_kernels(),
    reason="rebuilt betelgeuze_engine_v2_native with P0 validity kernels is not on PYTHONPATH",
)


def _clear_caches() -> None:
    for name in (
        "_RECEPTOR_PREP_CACHE",
        "_RECEPTOR_CELL_CACHE",
        "_RECEPTOR_CELL_KEYS_CACHE",
        "_RECEPTOR_NEIGHBOR_CACHE",
        "_POSEBUSTERS_RECEPTOR_CACHE",
        "_INTERNAL_DG_TOPOLOGY_CACHE",
        "_COORDINATE_DIGEST_CACHE",
    ):
        cache = getattr(dg, name, None)
        if cache is not None:
            cache.clear()


def _run(
    *,
    disable_rust: bool,
    callable_fn,
) -> tuple[str, Any]:
    previous = {
        name: os.environ.get(name)
        for name in (
            "BETELGEUZE_DISABLE_RUST_P0_VALIDITY",
            "BETELGEUZE_DISABLE_RUST_VALIDITY_DIAGNOSTICS",
        )
    }
    try:
        for name in previous:
            os.environ.pop(name, None)
        if disable_rust:
            os.environ["BETELGEUZE_DISABLE_RUST_P0_VALIDITY"] = "1"
        _clear_caches()
        try:
            result = callable_fn()
            if hasattr(result, "to_dict"):
                result = result.to_dict()
            return "ok", result
        except Exception as exc:  # noqa: BLE001 - parity compares typed errors
            return "error", (type(exc).__name__, getattr(exc, "code", None), str(exc))
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _assert_numeric_parity(left: Any, right: Any, path: str = "result") -> None:
    if isinstance(left, bool) or isinstance(right, bool):
        assert left is right, f"{path}: bool mismatch {left!r} != {right!r}"
        return
    if isinstance(left, (int, np.integer)) and isinstance(right, (int, np.integer)):
        assert int(left) == int(right), f"{path}: int mismatch {left!r} != {right!r}"
        return
    if (
        isinstance(left, (float, np.floating))
        or isinstance(right, (float, np.floating))
        or left is None
        or right is None
    ):
        if left is None or right is None:
            assert left is None and right is None, f"{path}: None mismatch {left!r} != {right!r}"
            return
        assert abs(float(left) - float(right)) <= 1.0e-12, (
            f"{path}: float mismatch {left!r} != {right!r}"
        )
        return
    if isinstance(left, dict) and isinstance(right, dict):
        assert set(left) == set(right), f"{path}: key mismatch {sorted(left)} != {sorted(right)}"
        for key in sorted(left):
            _assert_numeric_parity(left[key], right[key], f"{path}.{key}")
        return
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        assert len(left) == len(right), f"{path}: length mismatch {len(left)} != {len(right)}"
        for index, (one, two) in enumerate(zip(left, right)):
            _assert_numeric_parity(one, two, f"{path}[{index}]")
        return
    assert left == right, f"{path}: value mismatch {left!r} != {right!r}"


def _assert_modes_parity(callable_fn) -> dict[str, Any]:
    disabled = _run(disable_rust=True, callable_fn=callable_fn)
    enabled = _run(disable_rust=False, callable_fn=callable_fn)
    assert disabled[0] == enabled[0], (disabled, enabled)
    if disabled[0] == "error":
        assert disabled[1] == enabled[1]
    else:
        _assert_numeric_parity(disabled[1], enabled[1])
    return enabled[1] if enabled[0] == "ok" else {}


def _rotation_matrix(axis: np.ndarray, angle: float) -> np.ndarray:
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


def _synthetic_complex(seed: int = 1701) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    receptor_count = 48
    receptor_coordinates = []
    receptor_elements = []
    receptor_roles = []
    elements_cycle = ("C", "N", "O", "S")
    roles_cycle = ("receptor", "receptor", "water", "cofactor")
    for index in range(receptor_count):
        # Shell-like synthetic protein pocket with a few boundary atoms.
        theta = index * 2.399963229728653
        radius = 5.5 + (index % 7) * 0.75
        receptor_coordinates.append(
            [radius * math.cos(theta), radius * math.sin(theta), (index % 5 - 2) * 2.2]
        )
        receptor_elements.append(elements_cycle[index % len(elements_cycle)])
        receptor_roles.append(roles_cycle[index % len(roles_cycle)])
    ligand_coordinates = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.4, 0.1, 0.0],
            [2.3, 1.1, 0.2],
            [3.5, 1.0, -0.1],
            [4.3, 2.0, 0.3],
            [2.9, -0.3, 0.5],
            [0.8, 1.3, 0.1],
            [1.8, 2.2, -0.2],
            [3.0, 2.6, 0.4],
            [4.4, 3.0, -0.4],
        ],
        dtype=np.float64,
    )
    ligand_elements = ["C", "C", "N", "C", "O", "C", "C", "N", "C", "S"]
    ligand_roles = ["ligand", "linker", "ligand", "warhead", "ligand", "ligand", "linker", "ligand", "warhead", "ligand"]
    bond_pairs = tuple((index, index + 1) for index in range(8)) + ((2, 6), (4, 8))
    return {
        "ligand_coordinates": ligand_coordinates,
        "ligand_elements": ligand_elements,
        "ligand_roles": ligand_roles,
        "receptor_coordinates": np.asarray(receptor_coordinates, dtype=np.float64),
        "receptor_elements": receptor_elements,
        "receptor_roles": receptor_roles,
        "bond_pairs": bond_pairs,
    }


def test_constants_native_toggle_and_missing_fallback(monkeypatch) -> None:
    assert dg._native_validity_function("p0_validity_cross_sparse") is not None
    monkeypatch.setenv("BETELGEUZE_DISABLE_RUST_P0_VALIDITY", "1")
    assert dg._native_validity_function("p0_validity_cross_sparse") is None
    monkeypatch.setenv("BETELGEUZE_DISABLE_RUST_VALIDITY_DIAGNOSTICS", "1")
    monkeypatch.delenv("BETELGEUZE_DISABLE_RUST_P0_VALIDITY", raising=False)
    assert dg._native_validity_function("p0_validity_internal_sparse") is None
    monkeypatch.delenv("BETELGEUZE_DISABLE_RUST_VALIDITY_DIAGNOSTICS", raising=False)

    complex_data = _synthetic_complex(seed=5)
    monkeypatch.setattr(dg, "_native_validity_function", lambda name: None)
    # Missing native functions must fall back losslessly to Python.
    result = diagnose_pose(
        complex_data["ligand_coordinates"],
        complex_data["ligand_elements"],
        complex_data["receptor_coordinates"],
        complex_data["receptor_elements"],
        ligand_roles=complex_data["ligand_roles"],
        receptor_roles=complex_data["receptor_roles"],
        bond_pairs=complex_data["bond_pairs"],
    )
    assert result.claim_safe is False
    assert result.posebusters_minimum_distance_checked is True


def test_multi_pose_synthetic_batch_sparse_and_bruteforce_parity() -> None:
    data = _synthetic_complex(seed=11)
    base = data["ligand_coordinates"]
    reference = data["receptor_coordinates"]
    rng = np.random.default_rng(1702)

    poses = []
    # 1) normal separated poses with rigid rotations/translations
    poses.append(base + np.array([9.0, 9.0, 9.0]))
    poses.append((base @ _rotation_matrix(np.array([1.0, 2.0, 3.0]), 0.7)) + np.array([-8.0, 7.0, 3.0]))
    # 2) boundary pose: translate ligand so one atom sits at ratio ~0.75 from receptor C
    boundary = base + np.array([7.0, 0.0, 0.0])
    poses.append(boundary)
    # 3) clash and ultraclose poses near the first receptor atom
    poses.append(base + (reference[0] - base[3]) + np.array([0.2, 0.0, 0.0]))
    poses.append(base + (reference[1] - base[2]) + np.array([0.02, 0.0, 0.0]))
    # 4) audited role mix / truncated report with dense overlap
    poses.append(base + (reference[2] - base[0]) + np.array([0.05, 0.05, 0.0]))
    poses.append(base + (reference[3] - base[4]) + np.array([0.1, 0.1, 0.1]) + rng.normal(scale=0.02, size=base.shape))

    config_truncated = ValidityDiagnosticConfig(max_reported_pairs=2)
    for index, coordinates in enumerate(poses):
        for algorithm in ("sparse", "brute_force"):
            for config in (None, config_truncated):
                _assert_modes_parity(
                    lambda coordinates=coordinates, algorithm=algorithm, config=config: diagnose_pose(
                        coordinates,
                        data["ligand_elements"],
                        reference,
                        data["receptor_elements"],
                        ligand_roles=data["ligand_roles"],
                        receptor_roles=data["receptor_roles"],
                        bond_pairs=data["bond_pairs"],
                        config=config,
                        algorithm=algorithm,
                    )
                )


def test_synthetic_posebusters_minimum_distance_boundary_and_clash() -> None:
    # C-C vdW sum 3.40, redock cutoff 0.75 -> distance 2.55 is exact boundary.
    ligand = np.array([[0.0, 0.0, 0.0], [1.5, 0.0, 0.0], [2.5, 1.2, 0.0]])
    for distance, expect_pass in ((2.54, False), (2.55, True), (2.56, True), (0.2, False)):
        receptor = np.array([[2.5 + distance, 1.2, 0.0]], dtype=np.float64)
        result = _assert_modes_parity(
            lambda distance=distance: diagnose_pose(
                ligand,
                ["C", "C", "C"],
                np.array([[2.5 + distance, 1.2, 0.0]], dtype=np.float64),
                ["C"],
                bond_pairs=((0, 1), (1, 2)),
            )
        )
        assert result["posebusters_minimum_distance_checked"] is True
        assert result["posebusters_minimum_distance_passed"] is expect_pass
        assert result["posebusters_minimum_distance_ratio"] == pytest.approx(
            distance / 3.4, abs=1.0e-12
        )
        # Unknown element still fails closed before the native kernel.
        with pytest.raises(ValueError, match="unsupported element"):
            diagnose_pose(
                ligand,
                ["C", "C", "C"],
                receptor,
                ["XX"],
                bond_pairs=((0, 1), (1, 2)),
            )


def test_synthetic_dg_internal_clash_parity_without_and_with_reference() -> None:
    ligand = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.5, 0.0, 0.0],
            [2.9, 0.2, 0.0],
            [4.0, 1.2, 0.1],
            [2.0, 2.0, 0.0],
            [3.2, 3.0, 0.2],
        ],
        dtype=np.float64,
    )
    elements = ["C", "C", "O", "C", "N", "C"]
    bonds = ((0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (0, 4))
    receptor = np.array([[20.0, 20.0, 20.0], [25.0, 20.0, 20.0]], dtype=np.float64)
    # Distort a 1-4-like nonbonded pair to force an internal DG clash.
    close_ligand = ligand.copy()
    close_ligand[5] = close_ligand[1] + np.array([0.9, 0.0, 0.0])

    for coordinates in (ligand, close_ligand):
        result = _assert_modes_parity(
            lambda coordinates=coordinates: diagnose_pose(
                coordinates,
                elements,
                receptor,
                ["C", "C"],
                bond_pairs=bonds,
                algorithm="sparse",
            )
        )
        assert result["internal_dg_clash_checked"] is True

    # RDKit reference ligand system path (synthetic SDF).
    from betelgeuze_engine_v2.io import parse_sdf_v2000
    import torch

    sdf = "\n".join(
        [
            "synth",
            "  test",
            "",
            "  4  3  0  0  0  0            999 V2000",
            "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "    1.5000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "    2.9000    0.2000    0.0000 O   0  0  0  0  0  0  0  0  0  0  0  0",
            "    4.0000    1.2000    0.1000 C   0  0  0  0  0  0  0  0  0  0  0  0",
            "  1  2  1  0",
            "  2  3  1  0",
            "  3  4  1  0",
            "M  END",
            "$$$$",
            "",
        ]
    )
    reference = parse_sdf_v2000(sdf, source_id="synth")
    ref_coords = reference.coordinates[0].to(torch.float64)
    ref_result = _assert_modes_parity(
        lambda: diagnose_pose(
            ref_coords,
            [atom.element for atom in reference.atoms],
            receptor,
            ["C", "C"],
            bond_pairs=tuple((b.atom_i, b.atom_j) for b in reference.bonds),
            reference_ligand_system=reference,
            reference_ligand_coordinates=ref_coords,
        )
    )
    assert ref_result["internal_dg_clash_checked"] is True


def test_synthetic_empty_boundary_inputs_errors_and_caps_parity() -> None:
    # Empty ligand coordinates / empty receptor coordinates fail identically.
    _assert_modes_parity(
        lambda: diagnose_pose(np.zeros((0, 3), dtype=np.float64), [], None, None)
    )
    _assert_modes_parity(
        lambda: diagnose_pose(
            np.array([[0.0, 0.0, 0.0]]),
            ["C"],
            np.zeros((0, 3), dtype=np.float64),
            [],
        )
    )
    # Single atom has zero internal pairs and no receptor.
    single = _assert_modes_parity(
        lambda: diagnose_pose(
            np.array([[1.0, 2.0, 3.0]]),
            ["C"],
            None,
            None,
        )
    )
    assert single["ligand_ligand_evaluated_pair_count"] == 0
    assert single["receptor_ligand_evaluated_candidate_pair_count"] == 0

    # All nonbonded pairs excluded -> no internal evaluated pairs.
    excluded = _assert_modes_parity(
        lambda: diagnose_pose(
            np.array([[0.0, 0.0, 0.0], [1.5, 0.0, 0.0]]),
            ["C", "C"],
            np.array([[5.0, 0.0, 0.0]]),
            ["C"],
            excluded_nonbonded_pairs=((0, 1),),
        )
    )
    assert excluded["ligand_ligand_evaluated_pair_count"] == 0

    # Capacity errors are identical with native on/off.
    _assert_modes_parity(
        lambda: diagnose_pose(
            np.arange(18, dtype=np.float64).reshape(6, 3),
            ["C"] * 6,
            None,
            None,
            config=ValidityDiagnosticConfig(max_ligand_pair_checks=5),
        )
    )
    _assert_modes_parity(
        lambda: diagnose_pose(
            np.array([[0.0, 0.0, 0.0], [3.0, 0.0, 0.0], [6.0, 0.0, 0.0]]),
            ["C"] * 3,
            np.array(
                [[0.0, 1.0, 0.0], [3.0, 1.0, 0.0], [6.0, 1.0, 0.0], [9.0, 1.0, 0.0]]
            ),
            ["C"] * 4,
            config=ValidityDiagnosticConfig(max_receptor_candidate_pairs=1),
        )
    )

    # Unsupported / empty inputs still raise the same diagnostic error class.
    with pytest.raises(ValidityDiagnosticError):
        diagnose_pose(np.zeros((0, 3)), [], None, None)


def test_native_direct_kernels_internal_consistency() -> None:
    import betelgeuze_engine_v2_native as native

    assert getattr(native, "P0_VALIDITY_RUST_KERNEL_ID", "").startswith(
        "betelgeuze.engine_v2_native.p0_validity.rust"
    )
    # Direct call smoke: posebusters kernel returns finite metrics.
    raw = native.p0_validity_posebusters_minimum_distance(
        np.array([[0.0, 0.0, 0.0], [1.5, 0.0, 0.0]], dtype=np.float64),
        np.array([1.70, 1.70], dtype=np.float64),
        np.array([[5.0, 0.0, 0.0]], dtype=np.float64),
        np.array([1.70], dtype=np.float64),
        0.75,
    )
    assert raw["min_distance_angstrom"] == pytest.approx(3.5, abs=1.0e-12)
    assert raw["min_ratio"] == pytest.approx(3.5 / 3.4, abs=1.0e-12)
    assert raw["clash_pair_count"] == 0
