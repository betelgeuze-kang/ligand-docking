"""Step 7 Track C tests and harness: real ROCm gfx1030 HIP provider parity/throughput.

Run as a script to regenerate the checked-in evidence report:

    RAYON_NUM_THREADS=4 BETELGEUZE_HIP_PROVIDER_LIBRARY=/path/to/libbetelgeuze_hip_provider.so \
      python3 tests/unit/test_step7_hip_rocm.py --report \
      benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json

This module never imports PyTorch and keeps every scientific claim flag false.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import numpy as np
import pytest

from betelgeuze_engine_v2.docking import hip_affinity_provider as hip_provider

os.environ.setdefault("RAYON_NUM_THREADS", "4")

ROOT = Path(__file__).resolve().parents[2]
REPORT_PATH = ROOT / "benchmarks" / "docking_search_v2" / "evidence" / "wave4_hip_rocm_report.json"
PROVIDER_LIBRARY_ENV = "BETELGEUZE_HIP_PROVIDER_LIBRARY"
PROVIDER_LIBRARY_ENV_VARS = (
    "BETELGEUZE_NATIVE_ENGINE_LIBRARY",
    "BETELGEUZE_HIP_PROVIDER_LIBRARY",
    "BG_HIP_PROVIDER_LIBRARY",
    "BETELGEUZE_ENGINE_NATIVE_LIBRARY",
)
BUILT_PROVIDER_LIBRARY = Path("/tmp/w3-hip-build/native/libbetelgeuze_hip_provider.so")
DEVICE_LIB_PATH = Path(
    "/tmp/rocm-device-libs-6.0.2/extracted/opt/rocm-6.0.2/lib/llvm/lib/clang/"
    "17.0.0/lib/amdgcn/bitcode"
)
EXPECTED_DEVICE_DEB_SHA256 = (
    "02feb9e107c7b3c567e73bab6671c3c67c94376cb1e93dd598f069e961f6ea81"
)
PARITY_TOLERANCE = 1.0e-12
THROUGHPUT_SIZES = (10, 50, 200)
TERM_NAMES = tuple(hip_provider.HIP_SCORER_V2_TERM_NAMES)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_head() -> str | None:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except OSError:
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip() or None


def _discover_provider_library() -> Path | None:
    configured = os.environ.get(PROVIDER_LIBRARY_ENV, "").strip()
    if configured and Path(configured).is_file():
        return Path(configured)
    if BUILT_PROVIDER_LIBRARY.is_file():
        return BUILT_PROVIDER_LIBRARY
    return None


def _make_system(
    atoms_spec: list[tuple[str, str, tuple[float, float, float], float]],
    bonds_spec: list[tuple[int, int, float]],
    *,
    res_name: str,
    system_id: str,
):
    from betelgeuze_engine_v2._numpy_molecular import (
        AllAtomSystem,
        Atom,
        Bond,
        Chain,
        Residue,
        StructureProvenance,
        atomic_number_for_element,
    )

    atoms = []
    coords = []
    for index, (name, element, xyz, charge) in enumerate(atoms_spec):
        atoms.append(
            Atom(
                index=index,
                name=name,
                element=element,
                atomic_number=atomic_number_for_element(element),
                residue_index=0,
                partial_charge_e=float(charge),
            )
        )
        coords.append(xyz)
    bonds = [
        Bond(
            index=index,
            atom_i=min(a, b),
            atom_j=max(a, b),
            order=order,
        )
        for index, (a, b, order) in enumerate(bonds_spec)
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


def _payload_for_coords(session, coords: np.ndarray) -> dict:
    """Build the hip_affinity_provider query payload from ScorerV2 typing."""
    coordinates = np.asarray(coords, dtype=np.float64)
    if coordinates.ndim == 2:
        coordinates = coordinates[None, :, :]
    assert coordinates.ndim == 3 and coordinates.shape[2] == 3
    typing = session.typing
    config = session.config
    heavy_indices = [int(index) for index in typing.lig_heavy_indices]
    heavy_lookup = {full: local for local, full in enumerate(heavy_indices)}
    receptor_indices = [int(index) for index in typing.rec_heavy_indices]
    receptor_coords = np.asarray(typing.rec_heavy_coords, dtype=np.float64)
    receptor_charges = [
        float(typing.rec_all_charges[index])
        for index in receptor_indices
    ]
    receptor_payload = {
        "positions": receptor_coords.tolist(),
        "radius": [float(value) for value in typing.rec_heavy_radii],
        "vdw": [float(value) for value in typing.rec_heavy_vdw],
        "charge": receptor_charges,
        "hydrophobic": [bool(value) for value in typing.rec_heavy_hyd],
        "donor": [bool(value) for value in typing.rec_heavy_donor],
        "acceptor": [bool(value) for value in typing.rec_heavy_acceptor],
        "metal": [bool(value) for value in typing.rec_heavy_metal],
    }
    internal_pairs = [[int(i), int(j)] for i, j in typing.internal_pairs]
    rep_only_pairs = []
    for i, j, r_core in typing.internal_rep_only_pairs:
        if int(i) not in heavy_lookup or int(j) not in heavy_lookup:
            raise AssertionError(
                "parity fixture contains a rep-only pair involving an atom outside "
                "the heavy-atom query ABI"
            )
        rep_only_pairs.append(
            [heavy_lookup[int(i)], heavy_lookup[int(j)], float(r_core)]
        )
    base_ligand = {
        "radius": [float(value) for value in typing.lig_heavy_radii],
        "vdw": [float(value) for value in typing.lig_heavy_vdw],
        "charge": [float(typing.lig_charges[index]) for index in heavy_indices],
        "hydrophobic": [bool(value) for value in typing.lig_heavy_hyd],
        "donor": [bool(value) for value in typing.lig_heavy_donor],
        "acceptor": [bool(value) for value in typing.lig_heavy_acceptor],
        "internal_pairs": internal_pairs,
        "internal_rep_only_pairs": rep_only_pairs,
    }
    ligands = []
    for pose in coordinates:
        ligand = dict(base_ligand)
        ligand["positions"] = pose[heavy_indices].tolist()
        ligands.append(ligand)
    scorer = {
        "r_on": float(config.r_on),
        "r_cut": float(config.r_cut),
        "w_g1": float(config.w_g1),
        "w_g2": float(config.w_g2),
        "w_rep": float(config.w_rep),
        "w_hyd": float(config.w_hyd),
        "w_hb": float(config.w_hb),
        "w_elec": float(config.w_elec),
        "w_box": float(config.w_box),
        "w_core": float(config.w_core),
        "core_vdw_ratio": float(config.core_vdw_ratio),
        "soft_rep_scale": float(config.soft_rep_scale),
        "grid_spacing": 0.30,
        "grid_margin": 3.0,
    }
    return {
        "receptor": receptor_payload,
        "ligands": ligands,
        "box": {
            "center": [float(value) for value in session.box_center],
            "half": [float(value) for value in session.box_half],
        },
        "scorer": scorer,
    }


def _chain_case():
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
    from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds

    ligand = _make_system(
        [
            ("C1", "C", (-2.6, 0.0, 0.0), 0.0),
            ("C2", "C", (-1.3, 0.0, 0.0), 0.0),
            ("C3", "C", (0.0, 0.0, 0.0), 0.0),
            ("C4", "C", (1.3, 1.0, 0.0), 0.0),
            ("C5", "C", (2.6, 1.0, 0.5), 0.0),
        ],
        [(0, 1, 1.0), (1, 2, 1.0), (2, 3, 1.0), (3, 4, 1.0)],
        res_name="LIG",
        system_id="step7_chain_ligand",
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
                0.0,
            )
            for i in range(12)
        ],
        [],
        res_name="ALA",
        system_id="step7_chain_receptor",
    )
    topology = detect_nested_rotatable_bonds(ligand)
    config = ScorerV2Config(w_box=1.0)
    session = ScorerV2Session(
        receptor,
        ligand,
        (0.0, 0.0, 0.0),
        (12.0, 12.0, 12.0),
        rotors=topology.as_p0_rotors_for_rigid_groups(),
        config=config,
    )
    coords = np.ascontiguousarray(ligand.coordinates[0], dtype=np.float64)
    return session, coords


def _real_fixture_case():
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
    from betelgeuze_engine_v2.io import parse_pdb, parse_sdf_v2000

    ligand = parse_sdf_v2000(
        (ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "ethanol_explicit.sdf").read_text(
            encoding="utf-8"
        ),
        backend="numpy",
    )
    receptor = parse_pdb(
        (ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb").read_text(
            encoding="utf-8"
        ),
        backend="numpy",
    )
    session = ScorerV2Session(
        receptor,
        ligand,
        (0.0, 0.0, 0.0),
        (40.0, 40.0, 40.0),
        config=ScorerV2Config(),
        rotors=(),
    )
    coords = np.ascontiguousarray(ligand.coordinates[0], dtype=np.float64)
    return session, coords


def _charged_box_case():
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session

    receptor = _make_system(
        [
            ("C1", "C", (0.0, 0.0, 0.0), 0.25),
            ("O1", "O", (3.2, 0.0, 0.0), -0.45),
            ("N1", "N", (0.0, 3.0, 0.4), 0.20),
        ],
        [],
        res_name="ALA",
        system_id="step7_charged_receptor",
    )
    ligand = _make_system(
        [
            ("C1", "C", (-2.0, 0.0, 0.0), 0.15),
            ("O1", "O", (-0.6, 0.4, 0.2), -0.35),
            ("N1", "N", (1.0, 0.6, -0.2), 0.20),
            ("C2", "C", (2.2, 0.3, 0.5), 0.10),
        ],
        [(0, 1, 1.0), (1, 2, 1.0), (2, 3, 1.0)],
        res_name="LIG",
        system_id="step7_charged_ligand",
    )
    config = ScorerV2Config(w_elec=0.05, w_box=1.0)
    session = ScorerV2Session(
        receptor,
        ligand,
        (0.0, 0.0, 0.0),
        (3.0, 3.0, 3.0),
        config=config,
        rotors=(),
    )
    coords = np.ascontiguousarray(ligand.coordinates[0], dtype=np.float64)
    return session, coords


def _throughput_case(receptor_atoms: int = 256, ligand_atoms: int = 12):
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session

    receptor_spec = []
    for index in range(receptor_atoms):
        u = (index + 0.5) / receptor_atoms
        phi = 2.0 * math.pi * index * 0.61803398875
        z = 1.0 - 2.0 * u
        r = math.sqrt(max(0.0, 1.0 - z * z))
        radius = 8.0 + 3.0 * ((index % 7) / 7.0)
        element = ["C", "C", "C", "N", "O"][index % 5]
        receptor_spec.append(
            (
                f"{element}{index + 1}",
                element,
                (
                    radius * r * math.cos(phi),
                    radius * r * math.sin(phi),
                    radius * z,
                ),
                0.0,
            )
        )
    ligand_spec = []
    for index in range(ligand_atoms):
        element = ["C", "C", "N", "O"][index % 4]
        ligand_spec.append(
            (
                f"{element}{index + 1}",
                element,
                (
                    -2.0 + 0.45 * index,
                    0.6 * math.sin(index),
                    0.4 * math.cos(2.0 * index),
                ),
                0.0,
            )
        )
    receptor = _make_system(
        receptor_spec, [], res_name="ALA", system_id="step7_throughput_receptor"
    )
    ligand = _make_system(
        ligand_spec,
        [(index, index + 1, 1.0) for index in range(ligand_atoms - 1)],
        res_name="LIG",
        system_id="step7_throughput_ligand",
    )
    config = ScorerV2Config()
    session = ScorerV2Session(
        receptor,
        ligand,
        (0.0, 0.0, 0.0),
        (30.0, 30.0, 30.0),
        config=config,
        rotors=(),
    )
    return session, np.ascontiguousarray(ligand.coordinates[0], dtype=np.float64)


def _batch_coords(base_coords: np.ndarray, count: int) -> np.ndarray:
    center = base_coords.mean(axis=0)
    centered = base_coords - center
    poses = []
    for index in range(count):
        angle = 2.0 * math.pi * index / max(count, 1)
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        rotation = np.asarray(
            [[cos_a, -sin_a, 0.0], [sin_a, cos_a, 0.0], [0.0, 0.0, 1.0]],
            dtype=np.float64,
        )
        shift = np.asarray(
            [
                0.5 * math.sin(index * 0.7),
                0.5 * math.cos(index * 0.3),
                0.2 * math.sin(index * 1.1),
            ],
            dtype=np.float64,
        )
        poses.append(centered @ rotation.T + center + shift)
    return np.ascontiguousarray(np.asarray(poses, dtype=np.float64))


def _evaluate_parity_case(name: str, session, coords: np.ndarray) -> dict:
    payload = _payload_for_coords(session, coords)
    reference = session.score_terms(np.ascontiguousarray(coords), soft_core=False)
    reference_terms = {term: float(reference[term]) for term in TERM_NAMES}
    reference_total = float(reference["total_score"])
    lanes = {}
    for lane in ("hip_safe", "hip_fast"):
        provider = hip_provider.HipScorerV2AffinityGridBatchProvider(lane)
        first = provider.score_batch(payload)
        second = provider.score_batch(payload)
        row = first[0]
        diffs = {
            term: abs(float(row["score_terms"][term]) - reference_terms[term])
            for term in TERM_NAMES
        }
        diffs["total_score"] = abs(float(row["total_score"]) - reference_total)
        rel_diffs = {
            term: value / max(abs(reference_terms[term]), 1.0e-15)
            for term, value in diffs.items()
            if term != "total_score"
        }
        rel_diffs["total_score"] = diffs["total_score"] / max(
            abs(reference_total), 1.0e-15
        )
        lanes[lane] = {
            "status": int(row["status"]),
            "total_score": float(row["total_score"]),
            "score_terms": {
                term: float(row["score_terms"][term]) for term in TERM_NAMES
            },
            "term_abs_diff": diffs,
            "term_rel_diff": rel_diffs,
            "max_abs_diff": max(diffs.values()),
            "max_rel_diff": max(rel_diffs.values()),
            "deterministic_repeat_exact": first == second,
        }
    return {
        "name": name,
        "reference_total_score": reference_total,
        "reference_score_terms": reference_terms,
        "lanes": lanes,
    }


def _batch_parity_for_case(session, coords: np.ndarray, count: int = 8) -> dict:
    coords_batch = _batch_coords(coords, count)
    payload = _payload_for_coords(session, coords_batch)
    reference = np.asarray(session.score_batch(coords_batch, soft_core=False), dtype=np.float64)
    lanes = {}
    for lane in ("hip_safe", "hip_fast"):
        rows = hip_provider.HipScorerV2AffinityGridBatchProvider(lane).score_batch(payload)
        scores = np.asarray([row["total_score"] for row in rows], dtype=np.float64)
        diffs = np.abs(scores - reference)
        lanes[lane] = {
            "batch_size": count,
            "max_abs_diff": float(diffs.max()),
            "total_max_abs_diff": float(diffs.max()),
            "max_rel_diff": float(
                np.max(diffs / np.maximum(np.abs(reference), 1.0e-15))
            ),
            "statuses": [int(row["status"]) for row in rows],
        }
    return {"count": count, "lanes": lanes}


def run_parity_measurements() -> dict:
    cases = []
    for name, builder in (
        ("chain_heavy_internal_core", _chain_case),
        ("real_fixture_hbond", _real_fixture_case),
        ("charged_box_wall", _charged_box_case),
    ):
        session, coords = builder()
        cases.append(_evaluate_parity_case(name, session, coords))
    chain_session, chain_coords = _chain_case()
    batch_parity = _batch_parity_for_case(chain_session, chain_coords, count=8)
    all_diffs = [
        lane["max_abs_diff"]
        for case in cases
        for lane in case["lanes"].values()
    ] + [
        lane["max_abs_diff"]
        for lane in batch_parity["lanes"].values()
    ]
    all_rel = [
        lane["max_rel_diff"]
        for case in cases
        for lane in case["lanes"].values()
    ] + [
        lane["max_rel_diff"]
        for lane in batch_parity["lanes"].values()
    ]
    deterministic = all(
        lane["deterministic_repeat_exact"]
        for case in cases
        for lane in case["lanes"].values()
    )
    max_abs = max(all_diffs)
    max_rel = max(all_rel)
    coverage = sorted(
        {
            term
            for case in cases
            for term, value in case["reference_score_terms"].items()
            if abs(value) > 0.0
        }
    )
    return {
        "tolerance_abs": PARITY_TOLERANCE,
        "tolerance_rel": PARITY_TOLERANCE,
        "cases": cases,
        "batch_parity": batch_parity,
        "max_abs_diff": max_abs,
        "max_rel_diff": max_rel,
        "all_terms_reference_coverage": coverage,
        "deterministic_repeat_exact": deterministic,
        "parity_pass": bool(max_abs <= PARITY_TOLERANCE and max_rel <= PARITY_TOLERANCE and deterministic),
    }


def _vram_snapshot() -> dict:
    command = ["rocm-smi", "--showmeminfo", "vram"]
    completed = subprocess.run(
        command, capture_output=True, text=True, check=False, timeout=60
    )
    output = completed.stdout + "\n" + completed.stderr
    total = re.search(r"VRAM Total Memory \(B\):\s*(\d+)", output)
    used = re.search(r"VRAM Total Used Memory \(B\):\s*(\d+)", output)
    return {
        "command": " ".join(command),
        "returncode": completed.returncode,
        "vram_total_bytes": int(total.group(1)) if total else None,
        "vram_used_bytes": int(used.group(1)) if used else None,
        "raw_excerpt": "\n".join(output.strip().splitlines()[:12]),
    }


def run_throughput_measurements() -> tuple[dict, dict]:
    session, base_coords = _throughput_case()
    vram_before = _vram_snapshot()
    provider = hip_provider.HipScorerV2AffinityGridBatchProvider("hip_fast")
    batches = {}
    for count in THROUGHPUT_SIZES:
        coords_batch = _batch_coords(base_coords, count)
        payload = _payload_for_coords(session, coords_batch)
        for _ in range(2):
            hip_rows = provider.score_batch(payload)
            cpu_scores = session.score_batch(coords_batch, soft_core=False)
        iterations = 12 if count <= 50 else 6
        hip_ms = []
        cpu_ms = []
        for _ in range(iterations):
            start = time.perf_counter()
            hip_rows = provider.score_batch(payload)
            hip_ms.append((time.perf_counter() - start) * 1000.0)
            start = time.perf_counter()
            cpu_scores = session.score_batch(coords_batch, soft_core=False)
            cpu_ms.append((time.perf_counter() - start) * 1000.0)
        hip_scores = np.asarray([row["total_score"] for row in hip_rows], dtype=np.float64)
        cpu_scores = np.asarray(cpu_scores, dtype=np.float64)
        diff = np.abs(hip_scores - cpu_scores)
        hip_median = float(np.median(hip_ms))
        cpu_median = float(np.median(cpu_ms))
        batches[str(count)] = {
            "ligand_count": count,
            "iterations": iterations,
            "hip_fast_median_ms": hip_median,
            "hip_fast_min_ms": float(np.min(hip_ms)),
            "hip_fast_max_ms": float(np.max(hip_ms)),
            "cpu_rust_scorer_v2_4thread_median_ms": cpu_median,
            "cpu_rust_scorer_v2_4thread_min_ms": float(np.min(cpu_ms)),
            "cpu_rust_scorer_v2_4thread_max_ms": float(np.max(cpu_ms)),
            "hip_ligands_per_second": count / (hip_median / 1000.0),
            "cpu_ligands_per_second": count / (cpu_median / 1000.0),
            "speed_ratio_cpu_over_hip": cpu_median / hip_median,
            "hip_speedup_vs_cpu_if_gt_1": hip_median / cpu_median,
            "max_score_abs_diff_vs_cpu": float(diff.max()),
            "parity_pass": bool(diff.max() <= PARITY_TOLERANCE),
            "hip_statuses": [int(row["status"]) for row in hip_rows],
        }
    vram_after = _vram_snapshot()
    throughput = {
        "fixture": {
            "receptor_atoms": len(session.typing.rec_heavy_indices),
            "ligand_heavy_atoms": len(session.typing.lig_heavy_indices),
            "sizes": list(THROUGHPUT_SIZES),
        },
        "cpu_reference": "Rust scorer_v2 score_batch (NativeScorerV2Context, rayon pool)",
        "cpu_threads": 4,
        "rayon_num_threads_env": os.environ.get("RAYON_NUM_THREADS", ""),
        "batches": batches,
        "vram_before": vram_before,
        "vram_after": vram_after,
        "vram_delta_bytes": (
            vram_after["vram_used_bytes"] - vram_before["vram_used_bytes"]
            if vram_after["vram_used_bytes"] is not None
            and vram_before["vram_used_bytes"] is not None
            else None
        ),
        "note": (
            "Measured on the synthetic gfx1030 fixture with explicit per-call "
            "device transfers and kernel synchronization; CPU is a highly "
            "optimized Rust binary64 scorer. The naive HIP batch lane is "
            "slower than Rust CPU on this small workload; the honest measured "
            "ratio is reported without retuning or claiming a speedup."
        ),
    }
    return throughput, vram_before


def _run_json_subprocess(
    command: list[str], env: dict[str, str], timeout: int = 120
) -> dict:
    completed = subprocess.run(
        command,
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    if completed.returncode != 0:
        return {
            "returncode": completed.returncode,
            "stderr": completed.stderr[-2000:],
            "stdout": completed.stdout[-2000:],
        }
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    try:
        return {
            "returncode": 0,
            "payload": json.loads("\n".join(lines)),
        }
    except json.JSONDecodeError:
        return {
            "returncode": completed.returncode,
            "stderr": completed.stderr[-2000:],
            "stdout": completed.stdout[-2000:],
        }


def _doctor_feature_checks(provider_library: Path | None) -> dict:
    base_env = dict(os.environ)
    for variable in PROVIDER_LIBRARY_ENV_VARS:
        base_env.pop(variable, None)
    base_env["PYTHONPATH"] = str(ROOT)
    base_env["PYTHONDONTWRITEBYTECODE"] = "1"
    cpu_result = _run_json_subprocess(
        [sys.executable, "-B", "-m", "betelgeuze_app.cli", "doctor", "--json"],
        base_env,
    )
    cpu_payload = cpu_result.get("payload", {})
    cpu_feature = (cpu_payload.get("features") or {}).get("hip_batch", {})
    result = {
        "cpu_only_default": {
            "returncode": cpu_result.get("returncode"),
            "release_label": cpu_payload.get("release_label"),
            "claim_safe": cpu_payload.get("claim_safe"),
            "hip_batch_available": cpu_feature.get("available"),
            "hip_batch_fail_closed": cpu_feature.get("fail_closed"),
            "hip_batch_backend_status": cpu_feature.get("backend_status"),
            "hip_batch_provider_available": (
                (cpu_feature.get("provider_status") or {}).get("available")
            ),
        },
        "with_provider_library": None,
    }
    if provider_library is not None and provider_library.is_file():
        env = dict(base_env)
        env[PROVIDER_LIBRARY_ENV] = str(provider_library)
        available_result = _run_json_subprocess(
            [sys.executable, "-B", "-m", "betelgeuze_app.cli", "doctor", "--json"],
            env,
        )
        available_payload = available_result.get("payload", {})
        available_feature = (available_payload.get("features") or {}).get(
            "hip_batch", {}
        )
        result["with_provider_library"] = {
            "returncode": available_result.get("returncode"),
            "provider_library": str(provider_library),
            "release_label": available_payload.get("release_label"),
            "claim_safe": available_payload.get("claim_safe"),
            "hip_batch_available": available_feature.get("available"),
            "hip_batch_fail_closed": available_feature.get("fail_closed"),
            "hip_batch_backend_status": available_feature.get("backend_status"),
            "provider_status": available_feature.get("provider_status"),
        }
    return result


def _cpu_only_provider_status() -> dict:
    env = dict(os.environ)
    for variable in PROVIDER_LIBRARY_ENV_VARS:
        env.pop(variable, None)
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    code = (
        "import json, sys\n"
        "sys.modules['torch'] = None\n"
        "from betelgeuze_engine_v2.docking import hip_affinity_provider as h\n"
        "status = h.hip_provider_status(0)\n"
        "provider = h.HipScorerV2AffinityGridBatchProvider('hip_safe')\n"
        "raised = False\n"
        "try:\n"
        "    provider.score_batch({'receptor': {}, 'ligands': []})\n"
        "except h.HipBackendUnavailableError as exc:\n"
        "    raised = True\n"
        "print(json.dumps({\n"
        "  'available': status['available'],\n"
        "  'hip_safe_available': status['hip_safe_available'],\n"
        "  'hip_fast_available': status['hip_fast_available'],\n"
        "  'backend_status': status['backend_status'],\n"
        "  'fail_closed': status['fail_closed'],\n"
        "  'fallback_to_cpu': status['fallback_to_cpu'],\n"
        "  'error_code': status['error_code'],\n"
        "  'score_batch_fail_closed_raised': raised,\n"
        "  'torch_absent': 'torch' not in sys.modules or sys.modules.get('torch') is None,\n"
        "}, sort_keys=True))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if completed.returncode != 0:
        return {"error": completed.stderr[-2000:], "returncode": completed.returncode}
    output = json.loads(completed.stdout.strip().splitlines()[-1])
    output["returncode"] = 0
    return output


def _hardware_info() -> dict:
    rocminfo = subprocess.run(
        ["rocminfo"], capture_output=True, text=True, check=False, timeout=120
    )
    rocminfo_text = rocminfo.stdout
    gfx_targets = sorted(set(re.findall(r"\b(gfx[0-9A-Za-z_]+)\b", rocminfo_text)))
    gpu_names = sorted(
        set(re.findall(r"Marketing Name:\s+(.+)", rocminfo_text))
    )
    rocm_smi = _vram_snapshot()
    hipcc_version = subprocess.run(
        ["/opt/rocm-6.0.2/bin/hipcc", "--version"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    version_file = Path("/opt/rocm-6.0.2/.info/version")
    device_lib_files = {}
    for filename in ("ocml.bc", "ockl.bc"):
        path = DEVICE_LIB_PATH / filename
        device_lib_files[filename] = {
            "path": str(path),
            "exists": path.is_file(),
            "size_bytes": path.stat().st_size if path.is_file() else None,
            "sha256": _sha256(path) if path.is_file() else None,
        }
    provider_library = _discover_provider_library()
    build_files = {
        "native/src/hip/provider.h": ROOT / "native" / "src" / "hip" / "provider.h",
        "native/src/hip/docking_scorer_v2_affinity.hip": ROOT / "native" / "src" / "hip" / "docking_scorer_v2_affinity.hip",
        "native/src/hip/provider.hip": ROOT / "native" / "src" / "hip" / "provider.hip",
        "native/src/hip/backend.hip": ROOT / "native" / "src" / "hip" / "backend.hip",
        "native/src/hip/scorer_v2_affinity_stub.cpp": ROOT / "native" / "src" / "hip" / "scorer_v2_affinity_stub.cpp",
        "native/src/hip/scorer_v2_affinity_fast_provider.hip": ROOT / "native" / "src" / "hip" / "scorer_v2_affinity_fast_provider.hip",
        "native/CMakeLists.txt": ROOT / "native" / "CMakeLists.txt",
    }
    return {
        "host": {
            "rocminfo_returncode": rocminfo.returncode,
            "gfx_targets": gfx_targets,
            "marketing_names": gpu_names,
            "has_gfx1030": "gfx1030" in gfx_targets,
            "has_rx_6900_xt": any("RX 6900 XT" in name for name in gpu_names),
            "rocm_smi_vram": rocm_smi,
        },
        "rocm": {
            "rocm_root": "/opt/rocm-6.0.2",
            "release_file_version": version_file.read_text(encoding="utf-8").strip()
            if version_file.is_file()
            else None,
            "hipcc_version_output": hipcc_version.stdout.strip(),
            "hipcc_returncode": hipcc_version.returncode,
        },
        "device_libraries": {
            "path": str(DEVICE_LIB_PATH),
            "files": device_lib_files,
            "expected_deb_sha256": EXPECTED_DEVICE_DEB_SHA256,
            "matching_rocm_release": "6.0.2-115",
        },
        "build": {
            "configure_command": (
                "PATH=/opt/rocm-6.0.2/bin:$PATH cmake -S . -B /tmp/w3-hip-build "
                "-DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON -DBG_ENABLE_HIP=ON "
                "-DBG_ENABLE_HIP_SAFE=ON -DCMAKE_HIP_COMPILER=/opt/rocm-6.0.2/llvm/bin/clang++ "
                "-DCMAKE_HIP_ARCHITECTURES=gfx1030 -DBG_HIP_SAFE_ARCHITECTURES=gfx1030 "
                f"-DBG_HIP_DEVICE_LIB_PATH={DEVICE_LIB_PATH}"
            ),
            "build_command": (
                "PATH=/opt/rocm-6.0.2/bin:$PATH cmake --build /tmp/w3-hip-build "
                "--target betelgeuze_engine betelgeuze_hip_provider_build -j24"
            ),
            "provider_library": str(provider_library) if provider_library else None,
            "provider_library_sha256": _sha256(provider_library)
            if provider_library is not None and provider_library.is_file()
            else None,
            "engine_library": "/tmp/w3-hip-build/native/libbetelgeuze_engine.so",
            "engine_library_sha256": _sha256(
                Path("/tmp/w3-hip-build/native/libbetelgeuze_engine.so")
            )
            if Path("/tmp/w3-hip-build/native/libbetelgeuze_engine.so").is_file()
            else None,
            "source_sha256": {
                name: _sha256(path) if path.is_file() else None
                for name, path in build_files.items()
            },
            "code_commit": _git_head(),
            "base_git_commit": "594872c21403900a6b495eaa99309e22751ef597",
        },
    }


def collect_report(provider_library: Path | None = None) -> dict:
    discovered = provider_library or _discover_provider_library()
    if discovered is None:
        raise RuntimeError(
            "real HIP provider library is required to generate the ROCm report"
        )
    if not discovered.is_file():
        raise RuntimeError(f"provider library does not exist: {discovered}")
    os.environ[PROVIDER_LIBRARY_ENV] = str(discovered)
    vram_initial = _vram_snapshot()
    status = hip_provider.hip_provider_status(0)
    provider = hip_provider.HipScorerV2AffinityGridBatchProvider("hip_fast")
    provider_status = provider.status()
    hardware = _hardware_info()
    parity = run_parity_measurements()
    throughput, _vram_before = run_throughput_measurements()
    vram_final = _vram_snapshot()
    doctor = _doctor_feature_checks(discovered)
    cpu_only = _cpu_only_provider_status()
    report = {
        "schema_id": "betelgeuze.engine_v2.wave4_hip_rocm_report/1.0.0",
        "report_file": "benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json",
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "hardware": hardware["host"],
        "rocm": hardware["rocm"],
        "device_libraries": hardware["device_libraries"],
        "build": hardware["build"],
        "provider_status": status,
        "provider_status_hip_fast": provider_status,
        "parity": parity,
        "throughput": throughput,
        "vram_usage": {
            "initial_before_hip_workload": vram_initial,
            "final_after_hip_workload": vram_final,
            "delta_used_bytes": (
                vram_final["vram_used_bytes"] - vram_initial["vram_used_bytes"]
                if vram_final["vram_used_bytes"] is not None
                and vram_initial["vram_used_bytes"] is not None
                else None
            ),
            "source": "rocm-smi --showmeminfo vram (host-wide, shared GPU)",
        },
        "doctor": doctor,
        "cpu_only_fail_closed": cpu_only,
        "environment": {
            "RAYON_NUM_THREADS": os.environ.get("RAYON_NUM_THREADS", ""),
            "BETELGEUZE_HIP_PROVIDER_LIBRARY": str(discovered),
        },
        "pass_flags": {
            "hip_available": bool(status.get("available")),
            "hip_safe_available": bool(status.get("hip_safe_available")),
            "hip_fast_available": bool(status.get("hip_fast_available")),
            "parity_pass": bool(parity.get("parity_pass")),
            "deterministic_repeat_exact": bool(parity.get("deterministic_repeat_exact")),
            "throughput_measured": all(
                key in throughput["batches"] for key in ("10", "50", "200")
            ),
            "cpu_only_fail_closed": bool(
                cpu_only.get("available") is False
                and cpu_only.get("backend_status") == "fail_closed_stub"
                and cpu_only.get("fallback_to_cpu") is False
                and cpu_only.get("score_batch_fail_closed_raised") is True
            ),
            "doctor_reports_hip_available_with_library": bool(
                (doctor.get("with_provider_library") or {}).get("hip_batch_available")
                is True
            ),
            "doctor_reports_fail_closed_without_library": bool(
                doctor.get("cpu_only_default", {}).get("hip_batch_available") is False
                and doctor.get("cpu_only_default", {}).get("hip_batch_fail_closed")
                is True
            ),
        },
    }
    return report


def test_cpu_only_default_provider_is_fail_closed(monkeypatch):
    for variable in PROVIDER_LIBRARY_ENV_VARS:
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(hip_provider, "_candidate_native_libraries", lambda: [])
    status = hip_provider.hip_provider_status(0)
    assert status["available"] is False
    assert status["hip_safe_available"] is False
    assert status["hip_fast_available"] is False
    assert status["backend_status"] == "fail_closed_stub"
    assert status["fail_closed"] is True
    assert status["fallback_to_cpu"] is False
    assert status["error_code"] == hip_provider.HIP_PROVIDER_FAIL_CLOSED_CODE
    assert status["claim_safe"] is False
    assert status["calibrated"] is False
    assert status["scientifically_validated"] is False
    assert hip_provider.hip_batch_available(0) is False
    provider = hip_provider.HipScorerV2AffinityGridBatchProvider("hip_fast")
    assert provider.status()["available"] is False
    with pytest.raises(hip_provider.HipBackendUnavailableError):
        provider.score_batch({"receptor": {}, "ligands": []})


def test_rocm_gfx1030_hardware_is_visible():
    if not shutil.which("rocminfo"):
        pytest.skip("rocminfo is not available")
    completed = subprocess.run(
        ["rocminfo"], capture_output=True, text=True, check=False, timeout=120
    )
    assert completed.returncode == 0
    if "gfx1030" not in completed.stdout:
        pytest.skip("gfx1030 HIP device is not visible on this host")
    assert "gfx1030" in completed.stdout
    assert "RX 6900 XT" in completed.stdout
    assert Path("/dev/kfd").exists()
    assert Path("/dev/dri/renderD128").exists()


def test_real_hip_provider_parity_determinism_and_doctor(monkeypatch):
    library = _discover_provider_library()
    if library is None:
        pytest.skip("real HIP provider library not built/configured on this host")
    for variable in PROVIDER_LIBRARY_ENV_VARS:
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv(PROVIDER_LIBRARY_ENV, str(library))
    status = hip_provider.hip_provider_status(0)
    assert status["available"] is True
    assert status["hip_safe_available"] is True
    assert status["hip_fast_available"] is True
    assert status["backend_status"] == "available"
    assert status["fail_closed"] is False
    assert status["fallback_to_cpu"] is False
    assert status["claim_safe"] is False
    assert status["calibrated"] is False
    assert status["scientifically_validated"] is False

    parity = run_parity_measurements()
    assert parity["parity_pass"] is True, json.dumps(parity, indent=2)
    assert parity["max_abs_diff"] <= PARITY_TOLERANCE
    assert parity["max_rel_diff"] <= PARITY_TOLERANCE
    assert parity["deterministic_repeat_exact"] is True
    assert set(parity["all_terms_reference_coverage"]) == set(TERM_NAMES)

    doctor = _doctor_feature_checks(library)
    with_lib = doctor["with_provider_library"]
    assert with_lib is not None
    assert with_lib["returncode"] == 0
    assert with_lib["claim_safe"] is False
    assert with_lib["hip_batch_available"] is True
    assert with_lib["hip_batch_fail_closed"] is False
    assert with_lib["hip_batch_backend_status"] == "available"
    provider_status = with_lib["provider_status"]
    assert provider_status["hip_safe_available"] is True
    assert provider_status["hip_fast_available"] is True
    default = doctor["cpu_only_default"]
    assert default["returncode"] == 0
    assert default["hip_batch_available"] is False
    assert default["hip_batch_fail_closed"] is True
    assert default["hip_batch_backend_status"] == "fail_closed_stub"


def test_exact_score_batch_supports_200_ligands(monkeypatch):
    library = _discover_provider_library()
    if library is None:
        pytest.skip("real HIP provider library not built/configured on this host")
    monkeypatch.setenv(PROVIDER_LIBRARY_ENV, str(library))
    session, base_coords = _throughput_case()
    large_batch = _batch_coords(base_coords, 200)
    payload = _payload_for_coords(session, large_batch)
    provider = hip_provider.HipScorerV2AffinityGridBatchProvider("hip_fast")
    rows = provider.score_batch(payload)
    assert len(rows) == 200
    assert all(row["status"] == 0 for row in rows)
    reference = np.asarray(session.score_batch(large_batch, soft_core=False), dtype=np.float64)
    scores = np.asarray([row["total_score"] for row in rows], dtype=np.float64)
    assert float(np.max(np.abs(scores - reference))) <= PARITY_TOLERANCE


def test_checked_in_rocm_report_is_honest_and_complete():
    assert REPORT_PATH.is_file(), f"missing ROCm report: {REPORT_PATH}"
    report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    assert report["claim_safe"] is False
    assert report["calibrated"] is False
    assert report["scientifically_validated"] is False
    assert report["scientific_validity_green"] is False
    hardware = report["hardware"]
    assert hardware["has_gfx1030"] is True
    assert hardware["has_rx_6900_xt"] is True
    assert "6.0.2" in str(report["rocm"]["release_file_version"])
    assert "6.0.32831" in report["rocm"]["hipcc_version_output"]
    assert "gfx1030" in report["build"]["configure_command"]
    assert "BG_ENABLE_HIP=ON" in report["build"]["configure_command"]
    device_files = report["device_libraries"]["files"]
    assert device_files["ocml.bc"]["exists"] is True
    assert device_files["ockl.bc"]["exists"] is True
    assert device_files["ocml.bc"]["sha256"]
    assert device_files["ockl.bc"]["sha256"]
    parity = report["parity"]
    assert parity["parity_pass"] is True
    assert parity["deterministic_repeat_exact"] is True
    assert parity["max_abs_diff"] <= PARITY_TOLERANCE
    assert parity["max_rel_diff"] <= PARITY_TOLERANCE
    assert set(parity["all_terms_reference_coverage"]) == set(TERM_NAMES)
    for case in parity["cases"]:
        assert set(case["lanes"]) == {"hip_safe", "hip_fast"}
        for lane in case["lanes"].values():
            assert lane["status"] == 0
            assert set(lane["score_terms"]) == set(TERM_NAMES)
            assert lane["max_abs_diff"] <= PARITY_TOLERANCE
            assert lane["deterministic_repeat_exact"] is True
    throughput = report["throughput"]
    assert throughput["cpu_threads"] == 4
    assert throughput["rayon_num_threads_env"] == "4"
    for size in ("10", "50", "200"):
        batch = throughput["batches"][size]
        assert batch["ligand_count"] == int(size)
        assert batch["hip_fast_median_ms"] > 0.0
        assert batch["cpu_rust_scorer_v2_4thread_median_ms"] > 0.0
        assert batch["speed_ratio_cpu_over_hip"] > 0.0
        assert math.isfinite(batch["speed_ratio_cpu_over_hip"])
        assert batch["max_score_abs_diff_vs_cpu"] <= PARITY_TOLERANCE
        assert batch["parity_pass"] is True
    assert throughput["vram_after"]["vram_total_bytes"] > 0
    assert throughput["vram_after"]["vram_used_bytes"] > 0
    vram_usage = report["vram_usage"]
    assert vram_usage["initial_before_hip_workload"]["vram_total_bytes"] > 0
    assert vram_usage["final_after_hip_workload"]["vram_used_bytes"] > 0
    cpu_only = report["cpu_only_fail_closed"]
    assert cpu_only["available"] is False
    assert cpu_only["backend_status"] == "fail_closed_stub"
    assert cpu_only["fail_closed"] is True
    assert cpu_only["fallback_to_cpu"] is False
    assert cpu_only["error_code"] == hip_provider.HIP_PROVIDER_FAIL_CLOSED_CODE
    assert cpu_only["score_batch_fail_closed_raised"] is True
    flags = report["pass_flags"]
    assert all(
        flags[key] is True
        for key in (
            "hip_available",
            "hip_safe_available",
            "hip_fast_available",
            "parity_pass",
            "deterministic_repeat_exact",
            "throughput_measured",
            "cpu_only_fail_closed",
            "doctor_reports_hip_available_with_library",
            "doctor_reports_fail_closed_without_library",
        )
    )


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", default=str(REPORT_PATH))
    parser.add_argument("--provider-library", default=None)
    args = parser.parse_args(argv)
    library = Path(args.provider_library) if args.provider_library else _discover_provider_library()
    report = collect_report(library)
    target = Path(args.report)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "report": str(target),
                "parity_pass": report["parity"]["parity_pass"],
                "max_abs_diff": report["parity"]["max_abs_diff"],
                "max_rel_diff": report["parity"]["max_rel_diff"],
                "throughput": {
                    size: {
                        "hip_ms": batch["hip_fast_median_ms"],
                        "cpu4_ms": batch["cpu_rust_scorer_v2_4thread_median_ms"],
                        "speed_ratio_cpu_over_hip": batch["speed_ratio_cpu_over_hip"],
                    }
                    for size, batch in report["throughput"]["batches"].items()
                },
                "pass_flags": report["pass_flags"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
