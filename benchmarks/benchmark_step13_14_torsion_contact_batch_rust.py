#!/usr/bin/env python3
"""Synthetic 8/16/32-pose benchmark for full V6/V7 torsion-contact batch.

Only synthetic coordinates/elements/bonds are created in-process; no real
evaluation data, vault, network, tokens, freeze, or actual evaluation is used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import pathlib
import statistics
import subprocess
import time

import numpy as np
import torch

from betelgeuze_engine_v2 import AllAtomSystem, Atom, Bond, Chain, Residue, StructureProvenance
from betelgeuze_engine_v2.docking import (
    DockingScope,
    PocketDefinition,
    build_element_aware_authenticated_known_pocket_docking_problem,
)
from betelgeuze_engine_v2.docking import torsion_contact_refinement as tcr
from betelgeuze_engine_v2.docking.proposals import bind_docking_proposal_state
from betelgeuze_engine_v2.docking.torsion_contact_refinement import (
    InteractionAwareTorsionContactConfigV7,
    InteractionAwareTorsionContactEnsembleRefinerV7,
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
        parser_name="synthetic-batch-benchmark",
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
        Atom(index=i, name=f"L{i}", element=e, atomic_number=numbers[e], residue_index=0)
        for i, e in enumerate(elements)
    )
    bonds = tuple(Bond(index=i, atom_i=i, atom_j=i + 1, order=1.0) for i in range(5))
    return AllAtomSystem(
        system_id="synthetic-batch-ligand",
        atoms=atoms,
        bonds=bonds,
        residues=(Residue(index=0, name="LIG", chain_index=0, sequence_number=1, atom_indices=tuple(range(6))),),
        chains=(Chain(index=0, chain_id="L", residue_indices=(0,)),),
        coordinates=torch.tensor([coords], dtype=torch.float64),
        provenance=_prov("batch-lig6", "a" * 64),
    )


def _receptor_shell(count: int) -> AllAtomSystem:
    coords: list[list[float]] = []
    for index in range(count):
        u = (index + 0.5) / count
        phi = math.acos(1.0 - 2.0 * u)
        theta = index * 2.399963229728653
        radius = 5.5 + (index % 11) * 0.35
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
            index=i,
            name=f"R{i}",
            element=elements[i % 4],
            atomic_number=numbers[elements[i % 4]],
            residue_index=0,
        )
        for i in range(count)
    )
    return AllAtomSystem(
        system_id="synthetic-batch-receptor",
        atoms=atoms,
        bonds=(),
        residues=(Residue(index=0, name="REC", chain_index=0, sequence_number=1, atom_indices=tuple(range(count))),),
        chains=(Chain(index=0, chain_id="A", residue_indices=(0,)),),
        coordinates=torch.tensor([coords], dtype=torch.float64),
        provenance=_prov("batch-receptor", "b" * 64),
    )


def _pocket() -> PocketDefinition:
    return PocketDefinition(
        scope=DockingScope.KNOWN_POCKET,
        method_id="synthetic-batch-bench",
        method_version="1.0.0",
        coordinate_frame_id="prepared-receptor-frame-v1",
        center=torch.tensor([0.0, 0.0, 0.0], dtype=torch.float64),
        radius_angstrom=25.0,
        source_artifact_sha256="c" * 64,
        implementation_source_sha256="d" * 64,
    )


def _rotation(axis: np.ndarray, angle: float) -> np.ndarray:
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


def build_case(pose_count: int, receptor_atoms: int) -> dict:
    rng = np.random.default_rng(20270114)
    ligand = _ligand6()
    receptor = _receptor_shell(receptor_atoms)
    authority = build_element_aware_authenticated_known_pocket_docking_problem(
        receptor, ligand, _pocket()
    )
    base = ligand.coordinates[0].numpy()
    proposals = []
    for index in range(pose_count):
        rotation = _rotation(rng.normal(size=3), float(rng.uniform(-math.pi, math.pi)))
        translation = rng.normal(size=3) * 0.45
        coords = base @ rotation.T + translation
        proposals.append(
            bind_docking_proposal_state(
                coordinates=torch.from_numpy(coords),
                torsion_angles=torch.zeros(ligand.atom_count, dtype=torch.float64),
                rotation=torch.from_numpy(rotation),
                translation=torch.from_numpy(translation),
                proposal_index=index,
                seed=200 + index,
                problem_fingerprint_sha256=authority.problem.fingerprint_sha256,
                search_space_fingerprint_sha256=authority.search_space.fingerprint_sha256,
            )
        )
    return {
        "ligand": ligand,
        "receptor": receptor,
        "authority": authority,
        "proposals": proposals,
    }


def _with_toggle(disable_rust: bool):
    class _Ctx:
        def __enter__(self):
            self.previous = {name: os.environ.get(name) for name in ENVS}
            for name in ENVS:
                os.environ.pop(name, None)
            if disable_rust:
                os.environ["BETELGEUZE_DISABLE_RUST_TORSION_CONTACT"] = "1"
            return self

        def __exit__(self, *exc):
            for name, value in self.previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    return _Ctx()


def _make_refiner(case: dict, pose_count: int):
    config = InteractionAwareTorsionContactConfigV7(
        minimum_selected_final_receptor_penalty=0.0,
        maximum_selected_final_receptor_penalty=100.0,
    )
    return InteractionAwareTorsionContactEnsembleRefinerV7(
        case["authority"],
        case["receptor"],
        case["ligand"],
        implementation_source_sha256="b" * 64,
        v3_proposal_indices=tuple(range(pose_count)),
        torsion_config=config,
    )


def _run_batch(case: dict, disable_rust: bool, *, max_steps: int, collect: bool):
    proposals = case["proposals"]
    with _with_toggle(disable_rust):
        refiner = _make_refiner(case, len(proposals))
        signatures = []
        t0 = time.perf_counter()
        refined = refiner.refine_batch(proposals, max_steps=max_steps)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if collect:
            for proposal, output in zip(proposals, refined):
                receipt = refiner.receipts[proposal.fingerprint_sha256]
                signatures.append(
                    {
                        "coordinates": output.coordinates.to(torch.float64).numpy(),
                        "torsion_angles": output.torsion_angles.to(torch.float64).numpy(),
                        "torsion_evaluated": bool(receipt["torsion_evaluated"]),
                        "torsion_variant_available": bool(
                            receipt["torsion_variant_available"]
                        ),
                        "torsion_selected": bool(receipt["torsion_selected"]),
                        "accepted_torsion_steps": int(
                            receipt["accepted_torsion_steps"]
                        ),
                        "evaluated_torsion_steps": int(
                            receipt["evaluated_torsion_steps"]
                        ),
                        "torsion_trial_count": int(
                            receipt["torsion_trial_objective_evaluation_count"]
                        ),
                        "objective_evaluation_count": int(
                            receipt["objective_evaluation_count"]
                        ),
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
                )
    return elapsed_ms, signatures, len(refined) == len(proposals)


def _signature_diff(left: list[dict], right: list[dict]) -> dict:
    if len(left) != len(right):
        return {
            "pose_count_equal": False,
            "decision_mismatch_count": len(left) + len(right),
            "max_abs_coordinate_delta": None,
            "max_abs_torsion_angle_delta": None,
            "max_abs_penalty_delta": None,
        }
    decisions = [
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
    ]
    penalty_keys = ("optimized_receptor", "optimized_internal", "final_combined")
    decision_mismatches = 0
    max_coord = 0.0
    max_angle = 0.0
    max_penalty = 0.0
    for a, b in zip(left, right):
        for key in decisions:
            if a[key] != b[key]:
                decision_mismatches += 1
        for key in penalty_keys:
            max_penalty = max(max_penalty, abs(a[key] - b[key]))
        max_coord = max(
            max_coord,
            float(np.max(np.abs(a["coordinates"] - b["coordinates"]))),
        )
        max_angle = max(
            max_angle,
            float(np.max(np.abs(a["torsion_angles"] - b["torsion_angles"]))),
        )
    return {
        "pose_count_equal": True,
        "decision_mismatch_count": decision_mismatches,
        "max_abs_coordinate_delta": max_coord,
        "max_abs_torsion_angle_delta": max_angle,
        "max_abs_penalty_delta": max_penalty,
    }


def sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--poses", default="8,16,32")
    parser.add_argument("--receptor-atoms", type=int, default=1100)
    parser.add_argument("--iterations", type=int, default=3)
    parser.add_argument("--max-steps", type=int, default=30)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    pose_sizes = [int(part) for part in args.poses.split(",") if part.strip()]

    if tcr._native_torsion_function("p0_torsion_contact_batch_refine") is None:
        raise SystemExit("native torsion-contact batch kernel is not available on PYTHONPATH")

    worktree = pathlib.Path(__file__).resolve().parents[1]
    rust_source = worktree / "rust_engine_v2/src/torsion_contact_refinement.rs"
    python_module = worktree / "betelgeuze_engine_v2/docking/torsion_contact_refinement.py"
    test_file = worktree / "tests/unit/test_rust_torsion_contact_refinement_parity.py"
    rustc_version = subprocess.run(
        ["rustc", "--version"], capture_output=True, text=True, check=True
    ).stdout.strip()
    git_head = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()

    size_results = []
    for pose_count in pose_sizes:
        case = build_case(pose_count, args.receptor_atoms)
        py_runs: list[float] = []
        rs_runs: list[float] = []
        py_sig: list[dict] = []
        rs_sig: list[dict] = []
        for iteration in range(args.iterations):
            collect = iteration == 0
            if iteration % 2 == 0:
                py_ms, py_cur, py_ok = _run_batch(
                    case, True, max_steps=args.max_steps, collect=collect
                )
                rs_ms, rs_cur, rs_ok = _run_batch(
                    case, False, max_steps=args.max_steps, collect=collect
                )
            else:
                rs_ms, rs_cur, rs_ok = _run_batch(
                    case, False, max_steps=args.max_steps, collect=collect
                )
                py_ms, py_cur, py_ok = _run_batch(
                    case, True, max_steps=args.max_steps, collect=collect
                )
            if not (py_ok and rs_ok):
                raise SystemExit("batch result count mismatch")
            py_runs.append(py_ms)
            rs_runs.append(rs_ms)
            if collect:
                py_sig, rs_sig = py_cur, rs_cur
        diff = _signature_diff(py_sig, rs_sig)
        py_median = round(statistics.median(py_runs), 3)
        rs_median = round(statistics.median(rs_runs), 3)
        size_results.append(
            {
                "poses": pose_count,
                "iterations": args.iterations,
                "python_ms": py_median,
                "rust_ms": rs_median,
                "speedup": round(py_median / rs_median, 3) if rs_median > 0 else 0.0,
                "python_ms_runs": [round(v, 3) for v in py_runs],
                "rust_ms_runs": [round(v, 3) for v in rs_runs],
                "parity": diff,
                "parity_pass": (
                    diff["pose_count_equal"]
                    and diff["decision_mismatch_count"] == 0
                    and diff["max_abs_coordinate_delta"] is not None
                    and diff["max_abs_coordinate_delta"] <= 1.0e-12
                    and diff["max_abs_torsion_angle_delta"] is not None
                    and diff["max_abs_torsion_angle_delta"] <= 1.0e-12
                    and diff["max_abs_penalty_delta"] is not None
                    and diff["max_abs_penalty_delta"] <= 1.0e-12
                ),
            }
        )

    primary = size_results[-1]
    report = {
        "schema_id": "dsh.step13_14.w1.torsion_contact_batch_rust_benchmark/1.0.0",
        "instruction": "DOC-INST-20270102-14",
        "role": "DSH-W1",
        "revision": "r08",
        "synthetic_only": True,
        "evaluation_allowed": False,
        "real_evaluation": "BLOCKED",
        "actual_collection_download_performed": False,
        "network_used": False,
        "git_head": git_head,
        "rustc_version": rustc_version,
        "cargo_build_command": (
            "CARGO_NET_OFFLINE=true CARGO_TARGET_DIR=/tmp/cargo-target-step13-14-DSH-W1 "
            "cargo build --release --offline"
        ),
        "native_kernel_id": getattr(
            __import__("betelgeuze_engine_v2_native"),
            "TORSION_CONTACT_RUST_KERNEL_ID",
            "UNKNOWN",
        ),
        "source_hashes": {
            "rust/torsion_contact_refinement.rs": sha256_file(rust_source),
            "rust/lib.rs": sha256_file(worktree / "rust_engine_v2/src/lib.rs"),
            "python/torsion_contact_refinement.py": sha256_file(python_module),
            "tests/test_rust_torsion_contact_refinement_parity.py": sha256_file(test_file),
        },
        "synthetic_workload": {
            "ligand_atoms": 6,
            "receptor_atoms": args.receptor_atoms,
            "pose_sizes": pose_sizes,
            "max_steps": args.max_steps,
            "iterations": args.iterations,
            "note": "Single Rust/Rayon batch call performs the full V6/V7 external refinement loop per pose; Python mode falls back to per-pose Python refine loops.",
        },
        "benchmarks": size_results,
        "python_ms": primary["python_ms"],
        "rust_ms": primary["rust_ms"],
        "speedup": primary["speedup"],
        "primary_poses": primary["poses"],
        "parity": {
            "full_batch_all_sizes_pass": all(row["parity_pass"] for row in size_results),
            "atol_float": 1.0e-12,
            "exact_int_bool": True,
        },
        "guards": {
            "synthetic_only": True,
            "real_data_opened": False,
            "network_used": False,
            "actual_evaluation": False,
            "actual_collection_download_performed": False,
        },
    }
    output_path = pathlib.Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"TORSION_BATCH_BENCHMARK_OK poses={pose_sizes} receptor_atoms={args.receptor_atoms} "
        f"python_ms={primary['python_ms']} rust_ms={primary['rust_ms']} "
        f"speedup={primary['speedup']} parity={report['parity']['full_batch_all_sizes_pass']} "
        f"sha256={sha256_file(output_path)}"
    )
    for row in size_results:
        print(
            f"SIZE poses={row['poses']} python_ms={row['python_ms']} "
            f"rust_ms={row['rust_ms']} speedup={row['speedup']} "
            f"parity={row['parity_pass']} max_coord_delta={row['parity']['max_abs_coordinate_delta']} "
            f"decision_mismatches={row['parity']['decision_mismatch_count']}"
        )
    return 0 if report["parity"]["full_batch_all_sizes_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
