#!/usr/bin/env python3
"""Synthetic multi-pose benchmark for 13-15 post_relax/interaction batch loops.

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
import sys
import time

import numpy as np
import torch

from betelgeuze_engine_v2 import (
    AllAtomSystem,
    Atom,
    Bond,
    Chain,
    Residue,
    StructureProvenance,
)
from betelgeuze_engine_v2.docking import (
    DockingBudget,
    DockingScope,
    PocketDefinition,
    build_element_aware_authenticated_known_pocket_docking_problem,
    generate_bounded_docking_proposals,
)
from betelgeuze_engine_v2.docking import interaction_refinement as ir
from betelgeuze_engine_v2.docking import post_relax as pr


def _prov(name: str, digest: str) -> StructureProvenance:
    return StructureProvenance(
        source_format="unit",
        source_id=name,
        source_sha256=digest,
        parser_name="synthetic-13-15-benchmark",
        parser_version="1.0.0",
    )


def _chain_ligand(element_count: int = 8) -> tuple[AllAtomSystem, list[dict]]:
    elements = ["C", "C", "N", "C", "C", "O", "C", "C"][:element_count]
    numbers = {"C": 6, "N": 7, "O": 8}
    coords = [
        [
            1.45 * index,
            0.65 * math.sin(index * 1.1),
            0.35 * math.cos(index * 0.7),
        ]
        for index in range(element_count)
    ]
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
        for index in range(element_count - 1)
    )
    system = AllAtomSystem(
        system_id="synthetic-13-15-ligand",
        atoms=atoms,
        bonds=bonds,
        residues=(
            Residue(
                index=0,
                name="LIG",
                chain_index=0,
                sequence_number=1,
                atom_indices=tuple(range(element_count)),
            ),
        ),
        chains=(Chain(index=0, chain_id="L", residue_indices=(0,)),),
        coordinates=torch.tensor([coords], dtype=torch.float64),
        provenance=_prov("bench-ligand", "a" * 64),
    )
    bond_defs = [
        {"atom_i": index, "atom_j": index + 1, "order": 1.0, "aromatic": False}
        for index in range(element_count - 1)
    ]
    return system, bond_defs


def _receptor_shell(count: int = 160) -> AllAtomSystem:
    coords = []
    for index in range(count):
        u = (index + 0.5) / count
        phi = math.acos(1.0 - 2.0 * u)
        theta = index * 2.399963229728653
        radius = 7.0 + (index % 11) * 0.4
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
        system_id="synthetic-13-15-receptor",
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
        provenance=_prov("bench-receptor", "b" * 64),
    )


def _pocket() -> PocketDefinition:
    return PocketDefinition(
        scope=DockingScope.KNOWN_POCKET,
        method_id="synthetic-13-15",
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


def build_post_relax_case(pose_count: int, receptor_atoms: int) -> dict:
    ligand, bond_defs = _chain_ligand(8)
    receptor = _receptor_shell(receptor_atoms)
    base = ligand.coordinates[0].numpy()
    rng = np.random.default_rng(20270115)
    poses = []
    for index in range(pose_count):
        rotation = _rotation(rng.normal(size=3), float(rng.uniform(-math.pi, math.pi)))
        translation = rng.normal(size=3) * 0.55
        poses.append((base @ rotation.T + translation).tolist())
    return {
        "ligand": ligand,
        "bond_defs": bond_defs,
        "receptor": receptor,
        "poses": poses,
    }


def _post_relax_with_toggle(
    disable_batch: bool,
    *,
    disable_post: bool = False,
    run_once: bool,
):
    env_names = (
        "BETELGEUZE_DISABLE_RUST_POST_RELAX_BATCH",
        "BETELGEUZE_DISABLE_RUST_POST_RELAX_OUTER_BATCH",
        "BETELGEUZE_DISABLE_RUST_POST_RELAX",
        "BETELGEUZE_DISABLE_RUST_POST_RELAX_INTERACTION",
    )
    previous = {name: os.environ.get(name) for name in env_names}
    try:
        for name in env_names:
            os.environ.pop(name, None)
        if disable_batch:
            os.environ["BETELGEUZE_DISABLE_RUST_POST_RELAX_BATCH"] = "1"
        if disable_post:
            os.environ["BETELGEUZE_DISABLE_RUST_POST_RELAX"] = "1"
        return run_once()
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def run_post_relax_mode(
    case: dict,
    disable_batch: bool,
    *,
    chemistry_gate: bool,
    iterations: int,
    collect: bool,
):
    ligand = case["ligand"]
    receptor = case["receptor"]
    elements = [atom.element for atom in ligand.atoms]
    formal = [0] * len(elements)

    def _run():
        items = [
            {
                "rank": index + 1,
                "coordinates": list(coords),
                "validity": {"valid": True, "complete": True},
                "score": -float(index),
            }
            for index, coords in enumerate(case["poses"])
        ]
        t0 = time.perf_counter()
        result = pr.run_post_relax_top_k(
            items,
            ligand_atom_count=len(elements),
            ligand_elements=elements,
            ligand_charges=[0.0] * len(elements),
            receptor_coordinates=receptor.coordinates[0].numpy(),
            receptor_elements=[atom.element for atom in receptor.atoms],
            gb_weight=0.05,
            iterations_budget=iterations,
            max_displacement_angstrom=0.5,
            initial_step_size=0.05,
            ligand_bonds=case["bond_defs"] if chemistry_gate else None,
            ligand_formal_charges=formal,
            chemistry_gate_enabled=chemistry_gate,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        signatures = None
        if collect:
            signatures = {
                "coordinates": np.asarray(
                    [item["coordinates"] for item in items], dtype=np.float64
                ),
                "accepted": [bool(p["accepted"]) for p in result["poses"]],
                "iterations": [int(p["iterations"]) for p in result["poses"]],
                "reject_reason": [
                    None if p["reject_reason"] is None else str(p["reject_reason"])
                    for p in result["poses"]
                ],
                "energy_before": [float(p["energy_before"]) for p in result["poses"]],
                "energy_after": [float(p["energy_after"]) for p in result["poses"]],
                "gb_after": [float(p["gb_energy_after"]) for p in result["poses"]],
                "max_displacement": [
                    float(p["max_displacement"]) for p in result["poses"]
                ],
                "rms_displacement": [
                    float(p["rms_displacement"]) for p in result["poses"]
                ],
                "accepted_count": int(result["accepted_count"]),
                "rejected_count": int(result["rejected_count"]),
                "rejected_chemistry_count": int(result["rejected_chemistry_count"]),
            }
        return elapsed_ms, signatures

    return _post_relax_with_toggle(disable_batch, run_once=_run)


def _compare_post_relax(left: dict, right: dict) -> dict:
    max_coord = float(
        np.max(np.abs(left["coordinates"] - right["coordinates"]))
    )
    max_energy = 0.0
    for key in ("energy_before", "energy_after", "gb_after"):
        for a, b in zip(left[key], right[key]):
            max_energy = max(max_energy, abs(a - b))
    max_disp = 0.0
    for key in ("max_displacement", "rms_displacement"):
        for a, b in zip(left[key], right[key]):
            max_disp = max(max_disp, abs(a - b))
    decision_mismatches = 0
    for key in ("accepted", "iterations", "reject_reason"):
        if left[key] != right[key]:
            decision_mismatches += 1
    if (
        left["accepted_count"] != right["accepted_count"]
        or left["rejected_count"] != right["rejected_count"]
        or left["rejected_chemistry_count"] != right["rejected_chemistry_count"]
    ):
        decision_mismatches += 1
    return {
        "decision_mismatches": decision_mismatches,
        "max_abs_coordinate_delta": max_coord,
        "max_abs_energy_delta": max_energy,
        "max_abs_displacement_delta": max_disp,
    }


def build_interaction_case(pose_count: int) -> dict:
    receptor, _ligand6, _bond_defs = _receptor_shell(160), None, None
    # Use the same synthetic 4-atom fixture topology as existing tests.
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tests" / "unit"))
    import test_engine_v2_element_contact_round8 as fixture
    from dataclasses import replace

    receptor = replace(
        fixture._receptor(),
        coordinates=torch.tensor([[[-2.4, 0.0, 0.0], [8.0, 8.0, 8.0]]], dtype=torch.float64),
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
    return {
        "receptor": receptor,
        "ligand": ligand,
        "authority": authority,
        "proposals": proposals,
    }


def run_interaction_mode(
    case: dict, disable_batch: bool, *, max_steps: int, collect: bool
):
    env_names = (
        "BETELGEUZE_DISABLE_RUST_INTERACTION_BATCH",
        "BETELGEUZE_DISABLE_RUST_INTERACTION_OUTER_BATCH",
        "BETELGEUZE_DISABLE_RUST_INTERACTION_REFINEMENT",
        "BETELGEUZE_DISABLE_RUST_INTERACTION",
    )
    previous = {name: os.environ.get(name) for name in env_names}
    try:
        for name in env_names:
            os.environ.pop(name, None)
        if disable_batch:
            os.environ["BETELGEUZE_DISABLE_RUST_INTERACTION_BATCH"] = "1"
        refiner = ir.InteractionAwareRigidHybridClearanceEnsembleRefinerV6(
            case["authority"],
            case["receptor"],
            case["ligand"],
            implementation_source_sha256="f" * 64,
            v3_proposal_indices=tuple(range(len(case["proposals"]))),
        )
        t0 = time.perf_counter()
        refined = refiner.refine_batch(case["proposals"], max_steps=max_steps)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        signatures = None
        if collect:
            signatures = []
            for proposal, output in zip(case["proposals"], refined):
                receipt = refiner.receipts[proposal.fingerprint_sha256]
                signatures.append(
                    {
                        "coordinates": output.coordinates.numpy(),
                        "lane": str(receipt["lane"]),
                        "selection_reason": str(receipt["selection_reason"]),
                        "accepted_steps": int(receipt["accepted_steps"]),
                        "clearance_selected": bool(receipt["clearance_selected"]),
                        "initial_penalty": float.fromhex(
                            receipt["initial_penalty_binary64_hex"]
                        ),
                        "final_penalty": float.fromhex(
                            receipt["final_penalty_binary64_hex"]
                        ),
                    }
                )
        return elapsed_ms, signatures
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _compare_interaction(left: list[dict], right: list[dict]) -> dict:
    max_coord = 0.0
    max_penalty = 0.0
    decision_mismatches = 0
    for a, b in zip(left, right):
        for key in ("lane", "selection_reason", "accepted_steps", "clearance_selected"):
            if a[key] != b[key]:
                decision_mismatches += 1
        for key in ("initial_penalty", "final_penalty"):
            max_penalty = max(max_penalty, abs(a[key] - b[key]))
        max_coord = max(
            max_coord, float(np.max(np.abs(a["coordinates"] - b["coordinates"])))
        )
    return {
        "decision_mismatches": decision_mismatches,
        "max_abs_coordinate_delta": max_coord,
        "max_abs_penalty_delta": max_penalty,
    }


def sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--poses", default="8,16,32,64")
    parser.add_argument("--receptor-atoms", type=int, default=160)
    parser.add_argument("--iterations", type=int, default=3)
    parser.add_argument("--post-relax-iterations", type=int, default=8)
    parser.add_argument("--interaction-max-steps", type=int, default=20)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    pose_sizes = [int(part) for part in args.poses.split(",") if part.strip()]

    if pr._rust_post_relax_batch_module("post_relax_batch_optimize") is None:
        raise SystemExit("native post_relax batch kernel is not available on PYTHONPATH")
    if ir._rust_interaction_batch_module("interaction_batch_refine") is None:
        raise SystemExit("native interaction batch kernel is not available on PYTHONPATH")

    worktree = pathlib.Path(__file__).resolve().parents[1]
    rust_source = worktree / "rust_engine_v2/src/post_relax_interaction.rs"
    python_modules = {
        "post_relax.py": worktree / "betelgeuze_engine_v2/docking/post_relax.py",
        "interaction_refinement.py": worktree / "betelgeuze_engine_v2/docking/interaction_refinement.py",
    }
    test_file = worktree / "tests/unit/test_rust_post_relax_interaction_parity.py"
    rustc_version = subprocess.run(
        ["rustc", "--version"], capture_output=True, text=True, check=True
    ).stdout.strip()
    git_head = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()

    post_results = []
    for pose_count in pose_sizes:
        case = build_post_relax_case(pose_count, args.receptor_atoms)
        py_runs: list[float] = []
        rs_runs: list[float] = []
        py_sig = rs_sig = None
        for iteration in range(args.iterations):
            collect = iteration == 0
            if iteration % 2 == 0:
                py_ms, py_cur = run_post_relax_mode(
                    case, True, chemistry_gate=False,
                    iterations=args.post_relax_iterations, collect=collect,
                )
                rs_ms, rs_cur = run_post_relax_mode(
                    case, False, chemistry_gate=False,
                    iterations=args.post_relax_iterations, collect=collect,
                )
            else:
                rs_ms, rs_cur = run_post_relax_mode(
                    case, False, chemistry_gate=False,
                    iterations=args.post_relax_iterations, collect=collect,
                )
                py_ms, py_cur = run_post_relax_mode(
                    case, True, chemistry_gate=False,
                    iterations=args.post_relax_iterations, collect=collect,
                )
            py_runs.append(py_ms)
            rs_runs.append(rs_ms)
            if collect:
                py_sig, rs_sig = py_cur, rs_cur
        diff = _compare_post_relax(py_sig, rs_sig)
        py_median = round(statistics.median(py_runs), 3)
        rs_median = round(statistics.median(rs_runs), 3)
        post_results.append(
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
                    diff["decision_mismatches"] == 0
                    and diff["max_abs_coordinate_delta"] <= 1.0e-12
                    and diff["max_abs_energy_delta"] <= 1.0e-12
                    and diff["max_abs_displacement_delta"] <= 1.0e-12
                ),
            }
        )

    interaction_results = []
    for pose_count in pose_sizes:
        case = build_interaction_case(pose_count)
        py_runs: list[float] = []
        rs_runs: list[float] = []
        py_sig = rs_sig = None
        for iteration in range(args.iterations):
            collect = iteration == 0
            if iteration % 2 == 0:
                py_ms, py_cur = run_interaction_mode(
                    case, True, max_steps=args.interaction_max_steps, collect=collect
                )
                rs_ms, rs_cur = run_interaction_mode(
                    case, False, max_steps=args.interaction_max_steps, collect=collect
                )
            else:
                rs_ms, rs_cur = run_interaction_mode(
                    case, False, max_steps=args.interaction_max_steps, collect=collect
                )
                py_ms, py_cur = run_interaction_mode(
                    case, True, max_steps=args.interaction_max_steps, collect=collect
                )
            py_runs.append(py_ms)
            rs_runs.append(rs_ms)
            if collect:
                py_sig, rs_sig = py_cur, rs_cur
        diff = _compare_interaction(py_sig, rs_sig)
        py_median = round(statistics.median(py_runs), 3)
        rs_median = round(statistics.median(rs_runs), 3)
        interaction_results.append(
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
                    diff["decision_mismatches"] == 0
                    and diff["max_abs_coordinate_delta"] <= 1.0e-12
                    and diff["max_abs_penalty_delta"] <= 1.0e-12
                ),
            }
        )

    post_primary = post_results[-1]
    interaction_primary = interaction_results[-1]
    report = {
        "schema_id": "dsh.step13_15.w1.post_relax_interaction_batch_rust_benchmark/1.0.0",
        "instruction": "DOC-INST-20270102-15",
        "role": "DSH-W1",
        "revision": "r09",
        "synthetic_only": True,
        "evaluation_allowed": False,
        "real_evaluation": "BLOCKED",
        "actual_collection_download_performed": False,
        "network_used": False,
        "git_head": git_head,
        "rustc_version": rustc_version,
        "cargo_build_command": (
            "CARGO_NET_OFFLINE=true CARGO_TARGET_DIR=/tmp/cargo-target-step13-15-DSH-W1 "
            "cargo build --release --offline"
        ),
        "native_kernel_id": getattr(
            __import__("betelgeuze_engine_v2_native"),
            "POST_RELAX_INTERACTION_KERNEL_ID",
            "UNKNOWN",
        ),
        "source_hashes": {
            "rust/post_relax_interaction.rs": sha256_file(rust_source),
            **{key: sha256_file(path) for key, path in python_modules.items()},
            "tests/test_rust_post_relax_interaction_parity.py": sha256_file(test_file),
        },
        "synthetic_workload": {
            "post_relax_ligand_atoms": 8,
            "post_relax_receptor_atoms": args.receptor_atoms,
            "post_relax_iterations_budget": args.post_relax_iterations,
            "post_relax_chemistry_gate": False,
            "interaction_ligand_atoms": 4,
            "interaction_max_steps": args.interaction_max_steps,
            "pose_sizes": pose_sizes,
            "iterations": args.iterations,
            "note": (
                "Python reference keeps 13-12/13-14 single kernels enabled and disables only the "
                "new 13-15 outer batch toggle; Rust mode enables the single Rayon batch call."
            ),
        },
        "benchmarks": post_results,
        "post_relax": {
            "primary_poses": post_primary["poses"],
            "python_ms": post_primary["python_ms"],
            "rust_ms": post_primary["rust_ms"],
            "speedup": post_primary["speedup"],
            "all_sizes_parity_pass": all(row["parity_pass"] for row in post_results),
        },
        "interaction_refinement": {
            "primary_poses": interaction_primary["poses"],
            "python_ms": interaction_primary["python_ms"],
            "rust_ms": interaction_primary["rust_ms"],
            "speedup": interaction_primary["speedup"],
            "all_sizes_parity_pass": all(
                row["parity_pass"] for row in interaction_results
            ),
            "benchmarks": interaction_results,
        },
        "python_ms": post_primary["python_ms"],
        "rust_ms": post_primary["rust_ms"],
        "speedup": post_primary["speedup"],
        "primary_poses": post_primary["poses"],
        "parity": {
            "post_relax_all_sizes_pass": all(
                row["parity_pass"] for row in post_results
            ),
            "interaction_all_sizes_pass": all(
                row["parity_pass"] for row in interaction_results
            ),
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
        f"POST_RELAX_INTERACTION_BENCHMARK_OK poses={pose_sizes} "
        f"post_python_ms={post_primary['python_ms']} post_rust_ms={post_primary['rust_ms']} "
        f"post_speedup={post_primary['speedup']} "
        f"interaction_python_ms={interaction_primary['python_ms']} "
        f"interaction_rust_ms={interaction_primary['rust_ms']} "
        f"interaction_speedup={interaction_primary['speedup']} "
        f"parity={report['parity']['post_relax_all_sizes_pass'] and report['parity']['interaction_all_sizes_pass']} "
        f"sha256={sha256_file(output_path)}"
    )
    for row in post_results:
        print(
            f"POST_SIZE poses={row['poses']} python_ms={row['python_ms']} rust_ms={row['rust_ms']} "
            f"speedup={row['speedup']} parity={row['parity_pass']} "
            f"max_coord_delta={row['parity']['max_abs_coordinate_delta']}"
        )
    for row in interaction_results:
        print(
            f"INT_SIZE poses={row['poses']} python_ms={row['python_ms']} rust_ms={row['rust_ms']} "
            f"speedup={row['speedup']} parity={row['parity_pass']} "
            f"max_coord_delta={row['parity']['max_abs_coordinate_delta']}"
        )
    return 0 if (
        report["parity"]["post_relax_all_sizes_pass"]
        and report["parity"]["interaction_all_sizes_pass"]
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
