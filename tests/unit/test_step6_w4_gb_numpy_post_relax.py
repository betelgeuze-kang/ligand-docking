"""Step 6 Wave 4 tests: zero-torch GB NumPy, native C ABI, and post-relax."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap

import numpy as np
import pytest
from rdkit import Chem

import betelgeuze_app.docking_pipeline as docking_pipeline
from betelgeuze_engine_v2.docking import post_relax
from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
RECEPTOR_PDB = FIXTURES / "prepared_peptide_v1" / "asg_heavy.pdb"
ETHANOL_SDF = FIXTURES / "prepared_peptide_v1" / "ethanol_explicit.sdf"
NATIVE_SOURCE = ROOT / "native" / "src" / "dynamics" / "post_relax.cpp"
NATIVE_HEADER = ROOT / "native" / "src" / "dynamics" / "post_relax.h"

FAST_FLAGSHIP_KWARGS = {
    "top_k": 2,
    "refine": True,
    "scorer_version": "v2",
    "search_engine": "ils",
    "ils_exhaustiveness": 4,
    "ils_mc_steps": 0,
    "ils_n_polish": 8,
    "ils_thread_count": 4,
    "ils_grid_spacing": 0.40,
    "rescorer_r2_enabled": True,
    "rescorer_r2_model": "default",
    "rescorer_r3_model": "r35",
}
PROBE_ENV = {
    **os.environ,
    "OMP_NUM_THREADS": "4",
    "OPENBLAS_NUM_THREADS": "4",
    "MKL_NUM_THREADS": "4",
    "RAYON_NUM_THREADS": "4",
    "PYTHONDONTWRITEBYTECODE": "1",
}


def _gb_module():
    return post_relax._load_gb_numpy_module()


def _reference_gb_energy_forces(
    coordinates: np.ndarray,
    charges: np.ndarray,
    radii: np.ndarray,
    *,
    solute_dielectric: float = 1.0,
    solvent_dielectric: float = 78.5,
) -> tuple[float, np.ndarray]:
    coefficient = (
        -0.5
        * 332.063713299
        * (1.0 / solute_dielectric - 1.0 / solvent_dielectric)
    )
    self_energy = coefficient * float(np.sum(charges * charges / radii))
    pair_energy = 0.0
    forces = np.zeros_like(coordinates, dtype=np.float64)
    atom_count = int(coordinates.shape[0])
    for first in range(atom_count):
        for second in range(first + 1, atom_count):
            delta = coordinates[first] - coordinates[second]
            distance_squared = float(np.dot(delta, delta))
            radius_product = float(radii[first] * radii[second])
            exponential = math.exp(-distance_squared / (4.0 * radius_product))
            pair_function = math.sqrt(
                distance_squared + radius_product * exponential
            )
            pair_energy += coefficient * (
                2.0 * charges[first] * charges[second] / pair_function
            )
            factor = (
                coefficient
                * 2.0
                * charges[first]
                * charges[second]
                * (1.0 - 0.25 * exponential)
                / (pair_function**3)
            )
            forces[first] += factor * delta
            forces[second] -= factor * delta
    return self_energy + pair_energy, forces


def test_gb_numpy_import_and_formula_forces_under_blocked_torch() -> None:
    probe = textwrap.dedent(
        """
        import json, math, sys
        import numpy as np
        sys.modules["torch"] = None
        from betelgeuze_engine_v2.physics.gb_numpy import (
            evaluate_fixed_born_polar_solvation_numpy,
        )
        coordinates = np.array([
            [0.0, 0.0, 0.0],
            [1.5, 0.2, -0.1],
            [-0.4, 1.8, 0.3],
        ])
        charges = np.array([0.5, -0.4, 0.25])
        radii = np.array([1.7, 1.55, 1.8])
        result = evaluate_fixed_born_polar_solvation_numpy(
            coordinates, charges, radii
        )
        assert sys.modules.get("torch") is None
        assert result["claim_safe"] is False
        assert result["calibrated"] is False
        assert result["scientifically_validated"] is False
        assert result["pair_count"] == 3
        assert result["forces"].shape == (3, 3)
        assert math.isfinite(result["energy"])
        print(json.dumps({
            "energy": result["energy"],
            "pair_count": result["pair_count"],
            "torch_entry": sys.modules.get("torch"),
        }))
        """
    )
    proc = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        env=PROBE_ENV,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["torch_entry"] is None
    assert info["pair_count"] == 3
    assert math.isfinite(info["energy"])


def test_gb_numpy_formula_finite_difference_and_invalid_inputs() -> None:
    gb = _gb_module()
    evaluate = gb.evaluate_fixed_born_polar_solvation_numpy
    coordinates = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.5, 0.2, -0.1],
            [-0.4, 1.8, 0.3],
            [2.2, 1.1, 0.9],
        ],
        dtype=np.float64,
    )
    charges = np.array([0.5, -0.4, 0.25, -0.35], dtype=np.float64)
    radii = np.array([1.7, 1.55, 1.8, 1.6], dtype=np.float64)
    result = evaluate(coordinates, charges, radii)
    assert result["atom_count"] == 4
    assert result["pair_count"] == 6
    assert result["claim_safe"] is False
    assert result["calibrated"] is False
    assert result["scientifically_validated"] is False
    for key in (
        "coordinates_sha256",
        "charges_sha256",
        "radii_sha256",
        "energy_f64_sha256",
        "forces_f64_sha256",
        "fingerprint_sha256",
    ):
        assert len(result[key]) == 64
    reference_energy, reference_forces = _reference_gb_energy_forces(
        coordinates, charges, radii
    )
    assert result["energy"] == pytest.approx(reference_energy, rel=1e-13, abs=1e-13)
    np.testing.assert_allclose(
        result["forces"], reference_forces, rtol=1e-12, atol=1e-12
    )
    # forces = -dE/dx: central finite difference of energy confirms sign.
    delta = 1.0e-6
    finite_difference_forces = np.zeros_like(coordinates)
    for atom in range(coordinates.shape[0]):
        for axis in range(3):
            plus = coordinates.copy()
            minus = coordinates.copy()
            plus[atom, axis] += delta
            minus[atom, axis] -= delta
            energy_plus = evaluate(plus, charges, radii)["energy"]
            energy_minus = evaluate(minus, charges, radii)["energy"]
            finite_difference_forces[atom, axis] = -(
                energy_plus - energy_minus
            ) / (2.0 * delta)
    np.testing.assert_allclose(
        result["forces"], finite_difference_forces, rtol=1e-7, atol=1e-8
    )
    # accept shape [1,N,3] and N=0 / N=1 edge cases.
    batched = evaluate(coordinates[None, :, :], charges, radii)
    assert batched["energy"] == result["energy"]
    empty = evaluate(np.zeros((0, 3)), np.zeros(0), np.zeros(0))
    assert empty["energy"] == 0.0
    assert empty["pair_count"] == 0
    assert empty["forces"].shape == (0, 3)
    single = evaluate([[0.0, 0.0, 0.0]], [1.0], [1.7])
    assert single["pair_count"] == 0
    assert single["forces"].shape == (1, 3)
    assert np.all(single["forces"] == 0.0)
    assert single["energy"] < 0.0

    with pytest.raises(ValueError):
        evaluate(coordinates, charges, np.array([1.7, 0.0, 1.8, 1.6]))
    with pytest.raises(ValueError):
        evaluate(
            coordinates,
            charges,
            np.array([1.7, -1.5, 1.8, 1.6]),
        )
    with pytest.raises(ValueError):
        evaluate(
            np.array([[float("nan"), 0.0, 0.0], [1.0, 0.0, 0.0]]),
            [1.0, -1.0],
            [1.7, 1.6],
        )
    with pytest.raises(ValueError):
        evaluate(np.zeros((2, 3)), [1.0], [1.7, 1.6])
    with pytest.raises(ValueError):
        evaluate([[0.0, 0.0, 0.0], [0.1, 0.0, 0.0]], [1.0, -1.0], [1.7, 1.6])
    with pytest.raises(ValueError):
        evaluate(coordinates, charges, radii, solute_dielectric=0.0)
    with pytest.raises(ValueError):
        evaluate(coordinates, charges, radii, minimum_pair_distance_angstrom=0.0)
    too_many = np.arange(513 * 3, dtype=np.float64).reshape(513, 3) * 0.001
    with pytest.raises(ValueError):
        evaluate(
            too_many,
            np.zeros(513),
            np.ones(513),
        )


@pytest.fixture(scope="module")
def compiled_post_relax_library(tmp_path_factory) -> Path:
    compiler = shutil.which("g++") or shutil.which("c++")
    if compiler is None or not NATIVE_SOURCE.is_file():
        pytest.skip("C++ compiler or native post_relax source unavailable")
    output = tmp_path_factory.mktemp("native_post_relax") / "libpost_relax.so"
    proc = subprocess.run(
        [
            compiler,
            "-std=c++17",
            "-shared",
            "-fPIC",
            "-O2",
            f"-I{ROOT / 'include'}",
            f"-I{ROOT / 'native' / 'src'}",
            str(NATIVE_SOURCE),
            "-o",
            str(output),
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        pytest.skip(f"native post_relax compile failed: {proc.stderr[-500:]}")
    return output


def test_native_post_relax_c_abi_compiles_and_matches_numpy(
    compiled_post_relax_library: Path,
) -> None:
    compiler = shutil.which("g++") or shutil.which("c++")
    assert compiler is not None
    assert NATIVE_HEADER.is_file()
    syntax = subprocess.run(
        [
            compiler,
            "-std=c++17",
            "-fsyntax-only",
            f"-I{ROOT / 'include'}",
            f"-I{ROOT / 'native' / 'src'}",
            str(NATIVE_SOURCE),
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert syntax.returncode == 0, syntax.stderr
    backend = post_relax.select_post_relax_backend(
        library_path=compiled_post_relax_library
    )
    assert backend.name == "native_c_abi"
    assert backend.library_path == str(compiled_post_relax_library)
    coordinates = np.array(
        [
            [0.0, 0.0, 0.0],
            [1.5, 0.2, -0.1],
            [-0.4, 1.8, 0.3],
        ],
        dtype=np.float64,
    )
    gradient = np.array(
        [
            [1.0, 2.0, -1.0],
            [-2.0, 0.5, 0.3],
            [0.4, -1.2, 2.0],
        ],
        dtype=np.float64,
    )
    for max_iterations, max_displacement, tolerance in (
        (1, 0.5, 0.0),
        (3, 0.25, 0.0),
        (2, 10.0, 0.0),
        (2, 0.5, 100.0),
        (2, 0.0, 0.0),
    ):
        native_result = backend.step(
            coordinates,
            gradient,
            step_size=0.1,
            max_displacement_angstrom=max_displacement,
            max_iterations=max_iterations,
            gradient_tolerance=tolerance,
        )
        numpy_result = post_relax.numpy_damped_step(
            coordinates,
            gradient,
            step_size=0.1,
            max_displacement_angstrom=max_displacement,
            max_iterations=max_iterations,
            gradient_tolerance=tolerance,
        )
        assert native_result["backend_used"] == "native_c_abi"
        assert numpy_result["backend_used"] == "numpy_fallback"
        np.testing.assert_allclose(
            native_result["coordinates"],
            numpy_result["coordinates"],
            rtol=0.0,
            atol=1e-12,
        )
        for key in (
            "initial_coordinate_norm",
            "final_coordinate_norm",
            "initial_gradient_norm",
            "final_gradient_norm",
            "max_atom_displacement_angstrom",
            "last_step_size",
        ):
            assert native_result[key] == pytest.approx(
                numpy_result[key], abs=1e-12
            )
        assert native_result["iterations"] == numpy_result["iterations"]
        assert native_result["converged"] == numpy_result["converged"]
        assert (
            native_result["max_atom_displacement_angstrom"]
            <= max_displacement + 1e-9
        )
    # Missing/invalid library never fails: NumPy fallback is selected.
    fallback = post_relax.select_post_relax_backend(
        library_path=ROOT / "does-not-exist" / "libmissing.so"
    )
    assert fallback.name == "numpy_fallback"
    with pytest.raises(ValueError):
        post_relax.numpy_damped_step(
            coordinates,
            gradient,
            step_size=0.0,
            max_displacement_angstrom=0.5,
        )
    with pytest.raises(ValueError):
        post_relax.numpy_damped_step(
            coordinates,
            gradient,
            step_size=0.1,
            max_displacement_angstrom=0.5,
            max_iterations=0,
        )


def test_post_relax_unit_accept_rollback_validity_and_determinism() -> None:
    coordinates = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]]
    target = np.array([[0.0, 0.0, 0.0], [1.2, 0.1, 0.0]])

    def harmonic_scorer(coords: np.ndarray) -> tuple[float, np.ndarray]:
        delta = coords - target
        energy = 0.5 * float(np.sum(delta * delta))
        return energy, delta

    def valid_true(coords: np.ndarray) -> dict:
        return {"valid": True, "complete": True, "claim_safe": False}

    items = [
        {
            "rank": 1,
            "coordinates": [list(row) for row in coordinates],
            "validity": {"valid": True, "complete": True, "claim_safe": False},
            "score": -1.0,
            "score_terms": {"total_score": -1.0},
        }
    ]
    before = json.loads(json.dumps(items))
    result = post_relax.run_post_relax_top_k(
        items,
        ligand_atom_count=2,
        ligand_elements=["C", "C"],
        ligand_charges=[0.0, 0.0],
        validity_evaluator=valid_true,
        scorer_and_grad=harmonic_scorer,
        gb_weight=0.0,
        iterations_budget=4,
        max_displacement_angstrom=0.5,
        initial_step_size=0.1,
    )
    assert result["enabled"] is True
    assert result["accepted_count"] == 1
    assert result["rejected_count"] == 0
    assert result["relaxed_count"] == 1
    assert result["claim_safe"] is False
    assert result["calibrated"] is False
    assert result["scientifically_validated"] is False
    pose = result["poses"][0]
    assert pose["accepted"] is True
    assert pose["energy_after"] <= pose["energy_before"]
    assert pose["energy_delta"] == pytest.approx(
        pose["energy_after"] - pose["energy_before"]
    )
    assert pose["pb_valid_before"] is True
    assert pose["pb_valid_after"] is True
    assert 1 <= pose["iterations"] <= 4
    assert 0.0 < pose["max_displacement"] <= 0.5 + 1e-9
    assert items[0]["score"] == before[0]["score"]
    assert items[0]["score_terms"] == before[0]["score_terms"]
    assert items[0]["coordinates"] != before[0]["coordinates"]
    assert items[0]["validity"] == {"valid": True, "complete": True, "claim_safe": False}
    # Deterministic repeat.
    repeated_items = [json.loads(json.dumps(before[0]))]
    repeated = post_relax.run_post_relax_top_k(
        repeated_items,
        ligand_atom_count=2,
        ligand_elements=["C", "C"],
        ligand_charges=[0.0, 0.0],
        validity_evaluator=valid_true,
        scorer_and_grad=harmonic_scorer,
        gb_weight=0.0,
        iterations_budget=4,
        max_displacement_angstrom=0.5,
        initial_step_size=0.1,
    )
    first_cmp = {k: v for k, v in result.items() if k != "timings_sec"}
    second_cmp = {k: v for k, v in repeated.items() if k != "timings_sec"}
    assert first_cmp == second_cmp
    assert repeated_items == items

    # Validity regression (valid -> invalid, or missing complete) rolls back.
    for invalid_after in (
        {"valid": False, "complete": True, "claim_safe": False},
        {"valid": True, "complete": False, "claim_safe": False},
    ):
        rollback_items = [json.loads(json.dumps(before[0]))]
        calls = {"count": 0}

        def invalid_validity(coords: np.ndarray, _after=invalid_after, _calls=calls):
            _calls["count"] += 1
            # Initial pose check is not requested by optimizer; every candidate
            # check sees the regressed validity.
            return dict(_after)

        rejected = post_relax.run_post_relax_top_k(
            rollback_items,
            ligand_atom_count=2,
            ligand_elements=["C", "C"],
            ligand_charges=[0.0, 0.0],
            validity_evaluator=invalid_validity,
            scorer_and_grad=harmonic_scorer,
            gb_weight=0.0,
            iterations_budget=4,
            max_displacement_angstrom=0.5,
            initial_step_size=0.1,
        )
        assert rejected["accepted_count"] == 0
        assert rejected["rejected_count"] == 1
        pose = rejected["poses"][0]
        assert pose["accepted"] is False
        assert pose["energy_after"] == pose["energy_before"]
        assert pose["energy_delta"] == 0.0
        assert pose["pb_valid_before"] is True
        assert pose["pb_valid_after"] is True
        assert rollback_items == [before[0]]

    # Constant energy / non-decreasing objective also rolls back.
    flat_items = [json.loads(json.dumps(before[0]))]
    flat = post_relax.run_post_relax_top_k(
        flat_items,
        ligand_atom_count=2,
        ligand_elements=["C", "C"],
        ligand_charges=[0.0, 0.0],
        validity_evaluator=valid_true,
        scorer_and_grad=lambda coords: (0.0, np.zeros_like(coords)),
        gb_weight=0.0,
        iterations_budget=2,
        max_displacement_angstrom=0.5,
    )
    assert flat["accepted_count"] == 0
    assert flat["rejected_count"] == 1
    assert flat_items == [before[0]]

    # Bad config fails clearly.
    with pytest.raises(ValueError):
        post_relax.run_post_relax_top_k(
            flat_items,
            ligand_atom_count=2,
            ligand_elements=["C"],
            ligand_charges=[0.0, 0.0],
        )


def _aligned_summary_payload(path: Path) -> dict:
    timing_keys = {
        "run_id",
        "elapsed_sec",
        "timings_sec",
        "overhead_sec",
    }

    def scrub(value):
        if isinstance(value, dict):
            return {
                key: scrub(item)
                for key, item in value.items()
                if key not in timing_keys
            }
        if isinstance(value, list):
            return [scrub(item) for item in value]
        return value

    return scrub(json.loads(path.read_text(encoding="utf-8")))


def _sdf_tag_blocks(sdf_text: str) -> list[dict[str, str]]:
    blocks = []
    for record in sdf_text.split("$$$$\n"):
        if not record.strip():
            continue
        start = record.find("M  END\n")
        assert start >= 0
        tail = record[start + len("M  END\n") :]
        lines = tail.splitlines()
        tags: dict[str, str] = {}
        index = 0
        while index < len(lines):
            line = lines[index]
            if line.startswith(">  <") and line.endswith(">"):
                tag = line[4:-1]
                value = lines[index + 1] if index + 1 < len(lines) else ""
                tags[tag] = value
                index += 3
            else:
                index += 1
        blocks.append(tags)
    return blocks


def test_pipeline_post_relax_off_is_wave3_baseline(tmp_path: Path) -> None:
    first_out = tmp_path / "off_default"
    second_out = tmp_path / "off_explicit"
    first = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB, ETHANOL_SDF, first_out, **FAST_FLAGSHIP_KWARGS
    )
    second = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        second_out,
        **FAST_FLAGSHIP_KWARGS,
        post_relax=False,
    )
    assert first["status"] == "ok", first.get("error")
    assert second["status"] == "ok", second.get("error")
    for result in (first, second):
        assert result["claim_safe"] is False
        assert "post_relax" not in result
        assert "post_relax" not in result["timings_sec"]
        assert "post_relax" not in result["search"]
    assert first["ranking"] == second["ranking"]
    for name in ("top_poses.pdb", "top_poses.sdf"):
        assert (first_out / name).read_bytes() == (second_out / name).read_bytes()
    first_poses = json.loads(
        (first_out / "top_poses.json").read_text(encoding="utf-8")
    )
    second_poses = json.loads(
        (second_out / "top_poses.json").read_text(encoding="utf-8")
    )
    first_poses.pop("run_id")
    second_poses.pop("run_id")
    assert first_poses == second_poses
    first_summary = _aligned_summary_payload(first_out / "summary.json")
    second_summary = _aligned_summary_payload(second_out / "summary.json")
    assert first_summary == second_summary
    first_receipt = json.loads(
        (first_out / "receipt.json").read_text(encoding="utf-8")
    )
    second_receipt = json.loads(
        (second_out / "receipt.json").read_text(encoding="utf-8")
    )
    assert first_receipt["outputs"] == second_receipt["outputs"]


def test_pipeline_post_relax_on_e2e_determinism_metrics_and_sdf(
    tmp_path: Path,
) -> None:
    off_out = tmp_path / "off"
    on_first_out = tmp_path / "on_first"
    on_second_out = tmp_path / "on_second"
    off = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB, ETHANOL_SDF, off_out, **FAST_FLAGSHIP_KWARGS
    )
    on_first = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        on_first_out,
        **FAST_FLAGSHIP_KWARGS,
        post_relax=True,
    )
    on_second = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        on_second_out,
        **FAST_FLAGSHIP_KWARGS,
        post_relax=True,
    )
    for result in (off, on_first, on_second):
        assert result["status"] == "ok", result.get("error")
        assert result["claim_safe"] is False
    assert "post_relax" not in off
    metadata = on_first["post_relax"]
    required_keys = {
        "enabled",
        "top_k",
        "relaxed_count",
        "accepted_count",
        "rejected_count",
        "gb_weight",
        "backend",
        "gb_model",
        "iterations_budget",
        "max_displacement_angstrom",
        "poses",
        "timings_sec",
        "claim_safe",
        "calibrated",
        "scientifically_validated",
    }
    assert required_keys.issubset(metadata)
    assert metadata["enabled"] is True
    assert metadata["top_k"] == 2
    assert metadata["relaxed_count"] == 2
    assert metadata["accepted_count"] + metadata["rejected_count"] == 2
    assert metadata["accepted_count"] >= 1
    assert metadata["gb_weight"] > 0.0
    assert metadata["backend"] in {"numpy_fallback", "native_c_abi"}
    assert isinstance(metadata["gb_model"], str) and metadata["gb_model"]
    assert metadata["iterations_budget"] > 0
    assert metadata["max_displacement_angstrom"] > 0.0
    assert metadata["timings_sec"] >= 0.0
    assert metadata["claim_safe"] is False
    assert metadata["calibrated"] is False
    assert metadata["scientifically_validated"] is False
    assert len(metadata["poses"]) == 2
    for pose in metadata["poses"]:
        assert {
            "rank",
            "accepted",
            "energy_before",
            "energy_after",
            "energy_delta",
            "gb_energy_before",
            "gb_energy_after",
            "pb_valid_before",
            "pb_valid_after",
            "iterations",
            "max_displacement",
        }.issubset(pose)
        assert all(
            math.isfinite(float(pose[key]))
            for key in (
                "energy_before",
                "energy_after",
                "energy_delta",
                "gb_energy_before",
                "gb_energy_after",
                "max_displacement",
            )
        )
        assert pose["energy_delta"] == pytest.approx(
            pose["energy_after"] - pose["energy_before"]
        )
        assert pose["max_displacement"] <= metadata["max_displacement_angstrom"] + 1e-9
        assert pose["iterations"] <= metadata["iterations_budget"]
        if pose["accepted"]:
            assert pose["energy_after"] <= pose["energy_before"]
            if pose["pb_valid_before"]:
                assert pose["pb_valid_after"] is True
        else:
            assert pose["energy_after"] == pose["energy_before"]
            assert pose["energy_delta"] == 0.0
            assert pose["iterations"] == 0
            assert pose["max_displacement"] == 0.0
    # Scores and rescoring fields remain bit-identical to OFF.
    assert len(on_first["ranking"]) == len(off["ranking"])
    for on_entry, off_entry in zip(on_first["ranking"], off["ranking"]):
        assert on_entry["candidate_id"] == off_entry["candidate_id"]
        assert on_entry["rank"] == off_entry["rank"]
        assert on_entry["score"] == off_entry["score"]
        assert on_entry["score_terms"] == off_entry["score_terms"]
        if "rescore_score" in off_entry:
            assert on_entry["rescore_score"] == off_entry["rescore_score"]
            assert on_entry["rescore_delta"] == off_entry["rescore_delta"]
        if "rescorer_r3_score" in off_entry:
            assert on_entry["rescorer_r3_score"] == off_entry["rescorer_r3_score"]
            assert on_entry["rescorer_r3_delta"] == off_entry["rescorer_r3_delta"]
        assert on_entry["validity"]["valid"] == off_entry["validity"]["valid"]
    # Disk artifacts and metadata are consistent and serializable.
    summary = json.loads(
        (on_first_out / "summary.json").read_text(encoding="utf-8")
    )
    receipt = json.loads(
        (on_first_out / "receipt.json").read_text(encoding="utf-8")
    )
    poses_payload = json.loads(
        (on_first_out / "top_poses.json").read_text(encoding="utf-8")
    )
    assert summary["post_relax"] == metadata
    assert summary["claim_safe"] is False
    assert poses_payload["claim_safe"] is False
    assert set(receipt) == {
        "run_id",
        "status",
        "inputs_sha256",
        "outputs",
        "elapsed_sec",
        "error",
    }
    assert "post_relax" not in receipt["outputs"]
    for relative in receipt["outputs"].values():
        assert (on_first_out / relative).is_file()
    off_poses = json.loads(
        (off_out / "top_poses.json").read_text(encoding="utf-8")
    )
    for on_pose, off_pose, meta_pose in zip(
        poses_payload["poses"], off_poses["poses"], metadata["poses"]
    ):
        if meta_pose["accepted"]:
            assert on_pose["coordinates"] != off_pose["coordinates"]
            assert on_pose["validity"]["valid"] is True
            assert on_pose["validity"].get("complete") is True
        else:
            assert on_pose["coordinates"] == off_pose["coordinates"]
        assert on_pose["score"] == off_pose["score"]
    sdf_text = (on_first_out / "top_poses.sdf").read_text(encoding="utf-8")
    blocks = _sdf_tag_blocks(sdf_text)
    assert len(blocks) == 2
    required_tags = {
        "BETELGEUZE_RANK",
        "BETELGEUZE_CANDIDATE_ID",
        "BETELGEUZE_SCORE_V2",
        "BETELGEUZE_RESCORE_R2",
        "BETELGEUZE_RESCORE_R35",
        "BETELGEUZE_PB_VALID",
        "BETELGEUZE_ENGINE_VERSION",
        "BETELGEUZE_CLAIM_SAFE",
    }
    for tags, pose in zip(blocks, poses_payload["poses"]):
        assert set(tags) == required_tags
        assert tags["BETELGEUZE_CLAIM_SAFE"] == "false"
        assert float(tags["BETELGEUZE_SCORE_V2"]) == float(pose["score"])
        assert tags["BETELGEUZE_PB_VALID"] == (
            "true" if pose["validity"]["valid"] is True else "false"
        )
    molecules = list(
        Chem.SDMolSupplier(str(on_first_out / "top_poses.sdf"), removeHs=False)
    )
    assert len(molecules) == 2
    for molecule, pose in zip(molecules, poses_payload["poses"]):
        assert molecule is not None
        conformer = molecule.GetConformer()
        observed = np.asarray(
            [
                list(conformer.GetAtomPosition(index))
                for index in range(molecule.GetNumAtoms())
            ],
            dtype=np.float64,
        )
        expected = np.asarray(pose["coordinates"], dtype=np.float64)
        assert float(np.max(np.abs(observed - expected))) < 1.0e-3
    # Deterministic repeated ON run.
    first_cmp = {
        key: value
        for key, value in on_first["post_relax"].items()
        if key != "timings_sec"
    }
    second_cmp = {
        key: value
        for key, value in on_second["post_relax"].items()
        if key != "timings_sec"
    }
    assert first_cmp == second_cmp
    assert on_first["ranking"] == on_second["ranking"]
    for name in ("top_poses.pdb", "top_poses.sdf"):
        assert (on_first_out / name).read_bytes() == (
            on_second_out / name
        ).read_bytes()
    first_poses_disk = json.loads(
        (on_first_out / "top_poses.json").read_text(encoding="utf-8")
    )
    second_poses_disk = json.loads(
        (on_second_out / "top_poses.json").read_text(encoding="utf-8")
    )
    first_poses_disk.pop("run_id")
    second_poses_disk.pop("run_id")
    assert first_poses_disk == second_poses_disk
    print(
        "POST_RELAX_METRICS "
        + json.dumps(
            {
                "accepted_count": metadata["accepted_count"],
                "rejected_count": metadata["rejected_count"],
                "backend": metadata["backend"],
                "poses": metadata["poses"],
                "timings_sec": metadata["timings_sec"],
                "deterministic_repeat": True,
                "claim_safe": False,
            },
            sort_keys=True,
        )
    )


def test_pipeline_post_relax_zero_torch_legacy_and_guided_regression(
    tmp_path: Path,
) -> None:
    probe = textwrap.dedent(
        """
        import json, sys
        from pathlib import Path
        sys.modules["torch"] = None
        from betelgeuze_app.docking_pipeline import run_docking_pipeline
        receptor, ligand, out_dir = map(Path, sys.argv[1:4])
        result = run_docking_pipeline(
            receptor, ligand, out_dir,
            top_k=2, refine=True, scorer_version="v2", search_engine="ils",
            ils_exhaustiveness=4, ils_mc_steps=0, ils_n_polish=8,
            ils_thread_count=4, ils_grid_spacing=0.40,
            post_relax=True,
        )
        assert sys.modules.get("torch") is None, "torch imported on post_relax"
        assert result["status"] == "ok", result.get("error")
        assert result["claim_safe"] is False
        metadata = result["post_relax"]
        assert metadata["enabled"] is True
        assert metadata["accepted_count"] >= 1
        assert metadata["claim_safe"] is False
        assert metadata["calibrated"] is False
        assert metadata["scientifically_validated"] is False
        for pose in metadata["poses"]:
            if pose["accepted"] and pose["pb_valid_before"]:
                assert pose["pb_valid_after"] is True
            if pose["accepted"]:
                assert pose["energy_after"] <= pose["energy_before"]
        assert (out_dir / "top_poses.sdf").is_file()
        print(json.dumps({
            "status": result["status"],
            "accepted_count": metadata["accepted_count"],
            "backend": metadata["backend"],
            "torch_entry": sys.modules.get("torch"),
        }))
        """
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            probe,
            str(RECEPTOR_PDB),
            str(ETHANOL_SDF),
            str(tmp_path / "zero_torch_on"),
        ],
        cwd=str(ROOT),
        env=PROBE_ENV,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    info = json.loads(proc.stdout.strip().splitlines()[-1])
    assert info["status"] == "ok"
    assert info["torch_entry"] is None
    assert info["accepted_count"] >= 1

    # Non-flagship / legacy paths fail closed when post_relax is requested.
    legacy = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        tmp_path / "legacy_fail",
        top_k=1,
        refine=False,
        scorer_version="v1",
        post_relax=True,
    )
    assert legacy["status"] == "failed"
    assert "post_relax" in legacy["error"]
    assert "Rust ILS" in legacy["error"]
    bad_flag = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        tmp_path / "bad_post_relax_flag",
        post_relax="yes",  # type: ignore[arg-type]
    )
    assert bad_flag["status"] == "failed"
    assert "post_relax" in bad_flag["error"]

    # Guided seeds OFF/ON still work and compose with post_relax.
    guided = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        tmp_path / "guided_only",
        **FAST_FLAGSHIP_KWARGS,
        guided_seeds=True,
    )
    assert guided["status"] == "ok", guided.get("error")
    assert guided["guided_seeds"]["enabled"] is True
    assert "post_relax" not in guided
    both = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        tmp_path / "guided_and_post_relax",
        **FAST_FLAGSHIP_KWARGS,
        guided_seeds=True,
        post_relax=True,
    )
    assert both["status"] == "ok", both.get("error")
    assert both["guided_seeds"]["enabled"] is True
    assert both["post_relax"]["enabled"] is True
    assert both["claim_safe"] is False


def test_pipeline_post_relax_native_backend_when_library_present(
    compiled_post_relax_library: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "BETELGEUZE_ENGINE_LIBRARY", str(compiled_post_relax_library)
    )
    backend = post_relax.select_post_relax_backend()
    assert backend.name == "native_c_abi"
    result = docking_pipeline.run_docking_pipeline(
        RECEPTOR_PDB,
        ETHANOL_SDF,
        tmp_path / "native_backend_on",
        **FAST_FLAGSHIP_KWARGS,
        post_relax=True,
    )
    assert result["status"] == "ok", result.get("error")
    assert result["post_relax"]["backend"] == "native_c_abi"
    assert result["post_relax"]["accepted_count"] >= 1
    assert result["claim_safe"] is False
