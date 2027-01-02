#!/usr/bin/env python3
"""Synthetic 128/256/512-pose benchmark for 13-16 P0 validity full batch.

Only synthetic coordinates/elements/bonds are created in-process; no real
evaluation data, vault, network, tokens, freeze, or actual evaluation is used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import statistics
import subprocess
import sys
import time

import numpy as np


def _sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _compare_numeric(left, right, path: str = "result", *, atol: float = 1.0e-12) -> list[str]:
    mismatches: list[str] = []
    if isinstance(left, bool) or isinstance(right, bool):
        if left is not right:
            mismatches.append(path)
        return mismatches
    if isinstance(left, (int, np.integer)) and isinstance(right, (int, np.integer)):
        if int(left) != int(right):
            mismatches.append(path)
        return mismatches
    if (
        isinstance(left, (float, np.floating))
        or isinstance(right, (float, np.floating))
        or left is None
        or right is None
    ):
        if left is None or right is None:
            if left is not None or right is not None:
                mismatches.append(path)
            return mismatches
        if abs(float(left) - float(right)) > atol:
            mismatches.append(path)
        return mismatches
    if isinstance(left, dict) and isinstance(right, dict):
        if set(left) != set(right):
            mismatches.append(f"{path}.keys")
            return mismatches
        for key in sorted(left):
            mismatches.extend(_compare_numeric(left[key], right[key], f"{path}.{key}", atol=atol))
        return mismatches
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        if len(left) != len(right):
            mismatches.append(f"{path}.len")
            return mismatches
        for index, (one, two) in enumerate(zip(left, right)):
            mismatches.extend(
                _compare_numeric(one, two, f"{path}[{index}]", atol=atol)
            )
        return mismatches
    if left != right:
        mismatches.append(path)
    return mismatches


def _build_fixture():
    root = pathlib.Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "tests" / "unit"))
    import test_rust_validity_diagnostics_parity as fixture

    return fixture


def _batch_and_kwargs(fixture, pose_count: int):
    base = fixture._synthetic_complex()
    ligand = base["ligand_coordinates"]
    rng = np.random.default_rng(20270116)
    batch = np.stack(
        [
            ligand + rng.normal(scale=0.035, size=ligand.shape)
            for _ in range(pose_count)
        ]
    )
    kwargs = {
        "ligand_elements": base["ligand_elements"],
        "ligand_roles": base["ligand_roles"],
        "receptor_coordinates": base["receptor_coordinates"],
        "receptor_elements": base["receptor_elements"],
        "receptor_roles": base["receptor_roles"],
        "bond_pairs": base["bond_pairs"],
    }
    return batch, kwargs


def _run_mode(
    fixture,
    batch: np.ndarray,
    kwargs: dict,
    *,
    mode: str,
    collect: bool,
):
    from betelgeuze_engine_v2.docking.p0_validity import diagnose_pose_batch

    env_names = (
        "BETELGEUZE_DISABLE_RUST_P0_VALIDITY",
        "BETELGEUZE_DISABLE_RUST_VALIDITY_DIAGNOSTICS",
        "BETELGEUZE_DISABLE_RUST_P0_VALIDITY_BATCH",
        "BETELGEUZE_DISABLE_RUST_VALIDITY_BATCH",
        "BETELGEUZE_DISABLE_RUST_P0_VALIDITY_OUTER_BATCH",
    )
    previous = {name: os.environ.get(name) for name in env_names}
    try:
        for name in env_names:
            os.environ.pop(name, None)
        if mode == "python_reference":
            os.environ["BETELGEUZE_DISABLE_RUST_P0_VALIDITY"] = "1"
        elif mode == "legacy_13_15_single_kernels":
            os.environ["BETELGEUZE_DISABLE_RUST_P0_VALIDITY_BATCH"] = "1"
        elif mode != "new_13_16_full_batch":
            raise ValueError(f"unknown mode {mode}")
        fixture._clear_caches()
        t0 = time.perf_counter()
        results = diagnose_pose_batch(batch, **kwargs)
        batch_ms = (time.perf_counter() - t0) * 1000.0
        t0 = time.perf_counter()
        all_dicts = [result.to_dict() for result in results]
        to_dict_ms = (time.perf_counter() - t0) * 1000.0
        dicts = all_dicts if collect else None
        return batch_ms, to_dict_ms, dicts, len(results)
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--poses", default="128,256,512")
    parser.add_argument("--iterations", type=int, default=3)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    pose_sizes = [int(part) for part in args.poses.split(",") if part.strip()]

    fixture = _build_fixture()
    from betelgeuze_engine_v2.docking.p0_validity import diagnostics as dg

    if dg._native_validity_batch_function("p0_validity_batch_full") is None:
        raise SystemExit("native full validity batch kernel is not available on PYTHONPATH")

    worktree = pathlib.Path(__file__).resolve().parents[1]
    rust_source = worktree / "rust_engine_v2/src/validity_diagnostics.rs"
    python_module = worktree / "betelgeuze_engine_v2/docking/p0_validity/diagnostics.py"
    test_files = [
        worktree / "tests/unit/test_rust_validity_diagnostics_parity.py",
        worktree / "tests/unit/test_rust_validity_batch_and_prep_parity.py",
    ]
    rustc_version = subprocess.run(
        ["rustc", "--version"], capture_output=True, text=True, check=True
    ).stdout.strip()
    git_head = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()

    results = []
    for pose_count in pose_sizes:
        batch, kwargs = _batch_and_kwargs(fixture, pose_count)
        per_mode: dict[str, dict] = {}
        for mode in (
            "python_reference",
            "legacy_13_15_single_kernels",
            "new_13_16_full_batch",
        ):
            batch_runs: list[float] = []
            dict_runs: list[float] = []
            reference_dicts = None
            for iteration in range(args.iterations):
                collect = iteration == 0
                batch_ms, dict_ms, dicts, count = _run_mode(
                    fixture,
                    batch,
                    kwargs,
                    mode=mode,
                    collect=collect,
                )
                if count != pose_count:
                    raise SystemExit("result count mismatch")
                batch_runs.append(batch_ms)
                dict_runs.append(dict_ms)
                if collect:
                    reference_dicts = dicts
            per_mode[mode] = {
                "batch_ms": round(statistics.median(batch_runs), 3),
                "to_dict_ms": round(statistics.median(dict_runs), 3) if dict_runs and dict_runs[0] > 0 else 0.0,
                "batch_ms_runs": [round(v, 3) for v in batch_runs],
                "to_dict_ms_runs": [round(v, 3) for v in dict_runs],
                "dicts": reference_dicts,
            }
        python_ref = per_mode["python_reference"]
        legacy = per_mode["legacy_13_15_single_kernels"]
        new = per_mode["new_13_16_full_batch"]
        parity_python_vs_new: list[str] = []
        parity_legacy_vs_new: list[str] = []
        for left, right in zip(python_ref["dicts"], new["dicts"]):
            parity_python_vs_new.extend(_compare_numeric(left, right))
        for left, right in zip(legacy["dicts"], new["dicts"]):
            parity_legacy_vs_new.extend(_compare_numeric(left, right))
        results.append(
            {
                "poses": pose_count,
                "python_reference": {
                    k: v for k, v in python_ref.items() if k != "dicts"
                },
                "legacy_13_15_single_kernels": {
                    k: v for k, v in legacy.items() if k != "dicts"
                },
                "new_13_16_full_batch": {
                    k: v for k, v in new.items() if k != "dicts"
                },
                "speedup_python_vs_new_batch": round(
                    python_ref["batch_ms"] / new["batch_ms"], 3
                )
                if new["batch_ms"] > 0
                else 0.0,
                "speedup_legacy_vs_new_batch": round(
                    legacy["batch_ms"] / new["batch_ms"], 3
                )
                if new["batch_ms"] > 0
                else 0.0,
                "speedup_python_vs_new_total": round(
                    (python_ref["batch_ms"] + python_ref["to_dict_ms"])
                    / (new["batch_ms"] + new["to_dict_ms"]),
                    3,
                )
                if (new["batch_ms"] + new["to_dict_ms"]) > 0
                else 0.0,
                "speedup_legacy_vs_new_total": round(
                    (legacy["batch_ms"] + legacy["to_dict_ms"])
                    / (new["batch_ms"] + new["to_dict_ms"]),
                    3,
                )
                if (new["batch_ms"] + new["to_dict_ms"]) > 0
                else 0.0,
                "parity_python_vs_new": {
                    "mismatch_count": len(parity_python_vs_new),
                    "first_mismatches": parity_python_vs_new[:10],
                    "pass": not parity_python_vs_new,
                },
                "parity_legacy_vs_new": {
                    "mismatch_count": len(parity_legacy_vs_new),
                    "first_mismatches": parity_legacy_vs_new[:10],
                    "pass": not parity_legacy_vs_new,
                },
            }
        )

    primary = results[-1]
    report = {
        "schema_id": "dsh.step13_16.w1.validity_batch_rust_benchmark/1.0.0",
        "instruction": "DOC-INST-20270102-16",
        "role": "DSH-W1",
        "revision": "r10",
        "synthetic_only": True,
        "evaluation_allowed": False,
        "real_evaluation": "BLOCKED",
        "actual_collection_download_performed": False,
        "network_used": False,
        "git_head": git_head,
        "rustc_version": rustc_version,
        "cargo_build_command": (
            "CARGO_NET_OFFLINE=true CARGO_TARGET_DIR=/tmp/cargo-target-step13-16-DSH-W1 "
            "cargo build --release --offline"
        ),
        "native_kernel_id": getattr(
            __import__("betelgeuze_engine_v2_native"),
            "P0_VALIDITY_RUST_KERNEL_ID",
            "UNKNOWN",
        ),
        "source_hashes": {
            "rust/validity_diagnostics.rs": _sha256_file(rust_source),
            "python/diagnostics.py": _sha256_file(python_module),
            "tests/test_rust_validity_diagnostics_parity.py": _sha256_file(test_files[0]),
            "tests/test_rust_validity_batch_and_prep_parity.py": _sha256_file(test_files[1]),
        },
        "synthetic_workload": {
            "ligand_atoms": 10,
            "receptor_atoms": 48,
            "pose_sizes": pose_sizes,
            "iterations": args.iterations,
            "modes": {
                "python_reference": "all P0 validity native kernels disabled (pure Python)",
                "legacy_13_15_single_kernels": "single scope/PB/DG kernels enabled, full 13-16 batch disabled",
                "new_13_16_full_batch": "single p0_validity_batch_full call + batch coordinate identity hashes",
            },
        },
        "benchmarks": results,
        "primary_poses": primary["poses"],
        "python_reference_batch_ms": primary["python_reference"]["batch_ms"],
        "legacy_13_15_batch_ms": primary["legacy_13_15_single_kernels"]["batch_ms"],
        "new_13_16_batch_ms": primary["new_13_16_full_batch"]["batch_ms"],
        "python_reference_total_ms": round(
            primary["python_reference"]["batch_ms"]
            + primary["python_reference"]["to_dict_ms"],
            3,
        ),
        "legacy_13_15_total_ms": round(
            primary["legacy_13_15_single_kernels"]["batch_ms"]
            + primary["legacy_13_15_single_kernels"]["to_dict_ms"],
            3,
        ),
        "new_13_16_total_ms": round(
            primary["new_13_16_full_batch"]["batch_ms"]
            + primary["new_13_16_full_batch"]["to_dict_ms"],
            3,
        ),
        "speedup_python_vs_new": primary["speedup_python_vs_new_batch"],
        "speedup_legacy_vs_new": primary["speedup_legacy_vs_new_batch"],
        "parity": {
            "python_vs_new_all_sizes_pass": all(
                row["parity_python_vs_new"]["pass"] for row in results
            ),
            "legacy_vs_new_all_sizes_pass": all(
                row["parity_legacy_vs_new"]["pass"] for row in results
            ),
            "atol_float": 1.0e-12,
            "exact_int_bool_order": True,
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
        f"VALIDITY_BATCH_BENCHMARK_OK poses={pose_sizes} "
        f"python_batch_ms={report['python_reference_batch_ms']} "
        f"legacy_batch_ms={report['legacy_13_15_batch_ms']} "
        f"new_batch_ms={report['new_13_16_batch_ms']} "
        f"speedup_python={report['speedup_python_vs_new']} "
        f"speedup_legacy={report['speedup_legacy_vs_new']} "
        f"parity={report['parity']['python_vs_new_all_sizes_pass'] and report['parity']['legacy_vs_new_all_sizes_pass']} "
        f"sha256={_sha256_file(output_path)}"
    )
    for row in results:
        print(
            f"SIZE poses={row['poses']} python_ms={row['python_reference']['batch_ms']} "
            f"legacy_ms={row['legacy_13_15_single_kernels']['batch_ms']} "
            f"new_ms={row['new_13_16_full_batch']['batch_ms']} "
            f"new_to_dict_ms={row['new_13_16_full_batch']['to_dict_ms']} "
            f"sp_py={row['speedup_python_vs_new_batch']} sp_legacy={row['speedup_legacy_vs_new_batch']} "
            f"parity_py={row['parity_python_vs_new']['pass']} parity_legacy={row['parity_legacy_vs_new']['pass']}"
        )
    return 0 if (
        report["parity"]["python_vs_new_all_sizes_pass"]
        and report["parity"]["legacy_vs_new_all_sizes_pass"]
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
