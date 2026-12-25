#!/usr/bin/env python3
"""Step 9 Wave C GPU-resident ILS speed matrix + VRAM probe (ROCm gfx1030).

Control = Wave C isolated rebuilt Optimized-AVX2 x86-64-v3 native module (same run_rust_ils_docking path), 4 threads, f32 grid.
GPU = Wave C follow-up ROCm gfx1030 provider (hip grid build + wave-split ILS batch +
D2H final basins + CPU exact f64 rust-native ScorerV2 polish).

Speedup convention (never inverted): speedup = cpu_avx2_ms / gpu_e2e_ms,
where gpu_e2e_ms = H2D + hip_grid_build + hip_ils_search_batch + D2H +
CPU exact f64 polish.  All claim flags remain False.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys
import threading
import time
import traceback

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1]
for p in (str(SCRIPT_DIR), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import wave9_cpu_kernel_bench as waveA  # noqa: E402  # read-only benchmark helpers (zero torch)

SCHEMA_ID = "betelgeuze.step9_waveC_gpu_ils_benchmark/1.0.0"
PROTOCOL_ID = "step9-waveC-gpu-ils-speed-matrix-rocm-gfx1030/1.0.0"
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
FLAGSHIP = {
    "master_seed": 7,
    "exhaustiveness": 16,
    "mc_steps": 0,
    "grid_spacing": 0.30,
    "grid_margin": 3.0,
    "n_polish": 32,
    "cluster_rmsd": 1.0,
    "thread_count": 4,
    "mc_bfgs_iters": 30,
    "polish_bfgs_iters": 120,
}
HIGH_E64 = dict(FLAGSHIP, exhaustiveness=64)
FAST_E4_P8 = dict(FLAGSHIP, exhaustiveness=4, n_polish=8)
COHORT_10 = ["1gpk", "1h23", "1a30", "3ag9", "3bv9", "4cr9", "4ivd", "4k18", "4m0z", "3wz8"]
GPU_CU_COUNT = 80
VRAM_LIMIT_BYTES = int(12.8 * (1024 ** 3))


class VramMonitor:
    def __init__(self, interval_s: float = 0.15) -> None:
        self.interval_s = interval_s
        self.baseline = 0
        self.peak = 0
        self.samples = 0
        self._stop = threading.Event()
        self._thread = None
        self.error = None

    @staticmethod
    def read_used() -> int:
        out = subprocess.check_output(["rocm-smi", "--showmeminfo", "vram"], text=True, stderr=subprocess.DEVNULL)
        m = re.search(r"VRAM Total Used Memory \(B\):\s*(\d+)", out)
        if not m:
            raise RuntimeError("rocm-smi VRAM used memory not found")
        return int(m.group(1))

    @staticmethod
    def read_total() -> int:
        out = subprocess.check_output(["rocm-smi", "--showmeminfo", "vram"], text=True, stderr=subprocess.DEVNULL)
        m = re.search(r"VRAM Total Memory \(B\):\s*(\d+)", out)
        if not m:
            raise RuntimeError("rocm-smi VRAM total memory not found")
        return int(m.group(1))

    def start(self) -> None:
        self.baseline = self.read_used()
        self.peak = self.baseline
        self.samples = 0
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                used = self.read_used()
                self.peak = max(self.peak, used)
                self.samples += 1
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"
            self._stop.wait(self.interval_s)

    def stop(self) -> dict:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        try:
            final = self.read_used()
            self.peak = max(self.peak, final)
        except Exception:
            final = self.peak
        total = 0
        try:
            total = self.read_total()
        except Exception:
            pass
        delta = max(0, self.peak - self.baseline)
        return {
            "rocm_smi_total_bytes": int(total),
            "baseline_used_bytes": int(self.baseline),
            "peak_used_bytes": int(self.peak),
            "final_used_bytes": int(final),
            "delta_bytes": int(delta),
            "delta_gib": float(delta / (1024 ** 3)),
            "peak_gib": float(self.peak / (1024 ** 3)),
            "limit_gib": 12.8,
            "limit_bytes": VRAM_LIMIT_BYTES,
            "gate_le_12_8_gib": bool(self.peak <= VRAM_LIMIT_BYTES),
            "samples": int(self.samples),
            "error": self.error,
        }


def _sha(arr) -> str:
    a = np.ascontiguousarray(np.asarray(arr, dtype="<f8"))
    return hashlib.sha256(a.tobytes()).hexdigest()


def _cpu_single(native, data, settings, *, prebuild_palette: bool):
    # warmup same as Wave A: tiny run with cache excluded from timing
    small = dict(settings, exhaustiveness=2, mc_steps=2, n_polish=1)
    try:
        cache_w = native.NativeReceptorGridCache(
            data["sess"]._native,
            spacing=small["grid_spacing"], margin=small["grid_margin"],
            grid_precision="f32", thread_count=small["thread_count"],
            prebuild_palette=prebuild_palette,
        )
        native.run_rust_ils_docking(
            data["sess"]._native, data["ref_coords"], data["heavy_mask"],
            data["bonds"], data["rotatable_bonds"], grid_precision="f32",
            receptor_grid_cache=cache_w, **small,
        )
    except Exception:
        pass
    t0 = time.perf_counter()
    cache_init_ms = 0.0
    cache = None
    if prebuild_palette:
        tc = time.perf_counter()
        cache = native.NativeReceptorGridCache(
            data["sess"]._native,
            spacing=settings["grid_spacing"], margin=settings["grid_margin"],
            grid_precision="f32", thread_count=settings["thread_count"],
            prebuild_palette=prebuild_palette,
        )
        cache_init_ms = (time.perf_counter() - tc) * 1000.0
    kwargs = {k: v for k, v in settings.items() if k not in ("grid_precision",)}
    res = native.run_rust_ils_docking(
        data["sess"]._native, data["ref_coords"], data["heavy_mask"],
        data["bonds"], data["rotatable_bonds"], grid_precision="f32",
        receptor_grid_cache=cache, **kwargs,
    )
    wall_ms = (time.perf_counter() - t0) * 1000.0
    top = res["poses"][0]
    grid_ms = float(res.get("grid_build_ms", 0.0)) + float(cache_init_ms)
    ils_ms = float(res.get("ils_mc_bfgs_ms", 0.0))
    polish_ms = float(res.get("exact_polish_ms", 0.0))
    return {
        "wall_ms": float(wall_ms),
        "grid_build_ms": grid_ms,
        "native_grid_build_ms": float(res.get("grid_build_ms", 0.0)),
        "cache_init_ms": float(cache_init_ms),
        "ils_ms": ils_ms,
        "polish_ms": polish_ms,
        "overhead_ms": float(wall_ms - grid_ms - ils_ms - polish_ms),
        "top1_score": float(top["total_score"]),
        "top1_grid_energy": float(top["grid_energy"]),
        "top1_coords_sha256": _sha(top["coordinates"]),
        "effective_exhaustiveness": int(res.get("exhaustiveness", 0)),
        "effective_mc_steps": int(res.get("mc_steps_per_worker", 0)),
        "total_mc_evals": int(res.get("total_mc_evals", 0)),
        "grid_n_lig_types": int(res.get("grid_n_lig_types", 0)),
        "grid_dims": list(res.get("grid_dims", [])),
        "grid_cache_hit": bool(res.get("grid_cache_hit", False)),
        "n_poses": len(res["poses"]),
    }


def _cpu_batch(native, data_list, settings):
    small = dict(settings, exhaustiveness=2, mc_steps=2, n_polish=1)
    try:
        cache_w = native.NativeReceptorGridCache(
            data_list[0]["sess"]._native,
            spacing=small["grid_spacing"], margin=small["grid_margin"],
            grid_precision="f32", thread_count=small["thread_count"],
            prebuild_palette=True,
        )
        native.run_rust_ils_docking(
            data_list[0]["sess"]._native, data_list[0]["ref_coords"],
            data_list[0]["heavy_mask"], data_list[0]["bonds"],
            data_list[0]["rotatable_bonds"], grid_precision="f32",
            receptor_grid_cache=cache_w, **small,
        )
    except Exception:
        pass
    t0 = time.perf_counter()
    tc = time.perf_counter()
    cache = native.NativeReceptorGridCache(
        data_list[0]["sess"]._native,
        spacing=settings["grid_spacing"], margin=settings["grid_margin"],
        grid_precision="f32", thread_count=settings["thread_count"],
        prebuild_palette=True,
    )
    cache_init_ms = (time.perf_counter() - tc) * 1000.0
    grid_ms = 0.0
    ils_ms = 0.0
    polish_ms = 0.0
    cache_hits = 0
    top_scores = []
    top_hashes = []
    total_evals = 0
    per_ligand = []
    kwargs = {k: v for k, v in settings.items() if k != "grid_precision"}
    for data in data_list:
        tl0 = time.perf_counter()
        res = native.run_rust_ils_docking(
            data["sess"]._native, data["ref_coords"], data["heavy_mask"],
            data["bonds"], data["rotatable_bonds"], grid_precision="f32",
            receptor_grid_cache=cache, **kwargs,
        )
        lig_wall = (time.perf_counter() - tl0) * 1000.0
        top = res["poses"][0]
        g = float(res.get("grid_build_ms", 0.0))
        i = float(res.get("ils_mc_bfgs_ms", 0.0))
        p = float(res.get("exact_polish_ms", 0.0))
        grid_ms += g
        ils_ms += i
        polish_ms += p
        cache_hit = bool(res.get("grid_cache_hit", False))
        cache_hits += int(cache_hit)
        total_evals += int(res.get("total_mc_evals", 0))
        top_scores.append(float(top["total_score"]))
        top_hashes.append(_sha(top["coordinates"]))
        per_ligand.append({
            "case_id": data["case_id"], "wall_ms": float(lig_wall),
            "grid_ms": g, "ils_ms": i, "polish_ms": p,
            "effective_exhaustiveness": int(res.get("exhaustiveness", 0)),
            "effective_mc_steps": int(res.get("mc_steps_per_worker", 0)),
        })
    wall_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "wall_ms": float(wall_ms),
        "grid_build_ms": float(cache_init_ms + grid_ms),
        "cache_init_ms": float(cache_init_ms),
        "native_grid_build_ms": float(grid_ms),
        "ils_ms": float(ils_ms),
        "polish_ms": float(polish_ms),
        "overhead_ms": float(wall_ms - cache_init_ms - grid_ms - ils_ms - polish_ms),
        "cache_hits": int(cache_hits),
        "cache_hit_rate": float(cache_hits / len(data_list)) if data_list else 0.0,
        "total_mc_evals": int(total_evals),
        "n_ligands": len(data_list),
        "top1_scores_median": float(statistics.median(top_scores)) if top_scores else None,
        "top1_coords_sha256_first": top_hashes[0] if top_hashes else None,
        "top1_coords_sha256_last": top_hashes[-1] if top_hashes else None,
        "per_ligand": per_ligand,
    }


def _warm_gpu(provider, data):
    from betelgeuze_engine_v2.docking import hip_ils_provider as prov
    case = {
        "case_id": data["case_id"], "scorer_v2_session": data["sess"],
        "ref_coords": data["ref_coords"], "heavy_mask": data["heavy_mask"],
        "bonds": data["bonds"], "rotatable_bonds": data["rotatable_bonds"],
    }
    pb = provider.prepare_hip_ils_batch([case], exhaustiveness=1, mc_steps=1, n_polish=1)
    prov.execute_prepared_hip_ils(pb, grid=None, use_grid_cache=False, polish=True)
    prov.clear_grid_cache()


def _gpu_single(prepared, provider):
    t0 = time.perf_counter()
    out = provider.execute_prepared_hip_ils(prepared, grid=None, use_grid_cache=False, polish=True)
    wall_ms = (time.perf_counter() - t0) * 1000.0
    summary = out["summary"]
    res = out["results"][0]
    top = res["poses"][0]
    return {
        "wall_ms": float(wall_ms),
        "grid_build_ms": float(summary["grid_build_ms"]),
        "h2d_ms": float(summary["h2d_ms"]),
        "search_kernel_ms": float(summary["search_kernel_ms"]),
        "merge_ms": float(summary["merge_ms"]),
        "d2h_ms": float(summary["d2h_ms"]),
        "host_compaction_ms": float(summary["host_compaction_ms"]),
        "search_batch_call_ms": float(summary["search_batch_call_ms"]),
        "cpu_polish_ms": float(summary["total_cpu_polish_ms"]),
        "gpu_e2e_ms": float(summary["grid_build_ms"] + summary["search_batch_call_ms"] + summary["total_cpu_polish_ms"]),
        "top1_score": float(top["total_score"]),
        "top1_grid_energy": float(top["grid_energy"]),
        "top1_coords_sha256": _sha(top["coordinates"]),
        "effective_exhaustiveness": int(res["exhaustiveness"]),
        "effective_mc_steps": int(res["mc_steps_per_worker"]),
        "total_mc_evals": int(summary["total_mc_evals"]),
        "grid_n_lig_types": int(summary["grid_n_lig_types"]),
        "grid_dims": list(summary["grid_dims"]),
        "total_workgroups": int(summary["total_workgroups"]),
        "launch_count": int(summary["launch_count"]),
        "pack_factor": int(summary.get("pack_factor", 1)),
        "packed_blocks": int(summary.get("packed_blocks", 0)),
        "single_blocks": int(summary.get("single_blocks", 0)),
        "launch_blocks": int(summary.get("launch_blocks", 0)),
        "raw_num_basins_total": int(summary["raw_num_basins_total"]),
        "n_poses": len(res["poses"]),
        "grid_bytes": int(summary["grid_bytes"]),
    }


def _gpu_batch(prepared, provider):
    t0 = time.perf_counter()
    out = provider.execute_prepared_hip_ils(prepared, grid=None, use_grid_cache=False, polish=True)
    wall_ms = (time.perf_counter() - t0) * 1000.0
    summary = out["summary"]
    results = out["results"]
    return {
        "wall_ms": float(wall_ms),
        "grid_build_ms": float(summary["grid_build_ms"]),
        "h2d_ms": float(summary["h2d_ms"]),
        "search_kernel_ms": float(summary["search_kernel_ms"]),
        "merge_ms": float(summary["merge_ms"]),
        "d2h_ms": float(summary["d2h_ms"]),
        "host_compaction_ms": float(summary["host_compaction_ms"]),
        "search_batch_call_ms": float(summary["search_batch_call_ms"]),
        "cpu_polish_ms": float(summary["total_cpu_polish_ms"]),
        "gpu_e2e_ms": float(summary["grid_build_ms"] + summary["search_batch_call_ms"] + summary["total_cpu_polish_ms"]),
        "n_ligands": len(results),
        "total_mc_evals": int(summary["total_mc_evals"]),
        "total_workgroups": int(summary["total_workgroups"]),
        "launch_count": int(summary["launch_count"]),
        "pack_factor": int(summary.get("pack_factor", 1)),
        "packed_blocks": int(summary.get("packed_blocks", 0)),
        "single_blocks": int(summary.get("single_blocks", 0)),
        "launch_blocks": int(summary.get("launch_blocks", 0)),
        "grid_n_lig_types": int(summary["grid_n_lig_types"]),
        "grid_dims": list(summary["grid_dims"]),
        "grid_bytes": int(summary["grid_bytes"]),
        "raw_num_basins_total": int(summary["raw_num_basins_total"]),
        "top1_scores": [float(r["poses"][0]["total_score"]) for r in results],
        "top1_coords_sha256_first": _sha(results[0]["poses"][0]["coordinates"]),
        "top1_coords_sha256_last": _sha(results[-1]["poses"][0]["coordinates"]),
        "n_poses_total": int(sum(len(r["poses"]) for r in results)),
    }


def _speedup(cpu_ms: float, gpu_ms: float) -> float:
    """Speedup = CPU AVX2 / GPU E2E; never inverted."""
    if gpu_ms <= 0.0:
        return float("inf")
    return float(cpu_ms / gpu_ms)


def _breakeven(grid_overhead_ms: float, cpu_per_lig_ms: float, gpu_per_lig_ms: float):
    if cpu_per_lig_ms <= gpu_per_lig_ms:
        return None
    if grid_overhead_ms <= 0.0:
        return 1.0
    return float(grid_overhead_ms / (cpu_per_lig_ms - gpu_per_lig_ms))


def _load_10_cases():
    out = []
    for cid in COHORT_10:
        t0 = time.perf_counter()
        data = waveA.load_case(cid)
        data["_prep_ms"] = (time.perf_counter() - t0) * 1000.0
        out.append(data)
    return out


def _load_batch_dataset(name: str, limit: int):
    if name == "ESR1_ago":
        base = Path("/tmp/lit_pcba_subset_400/ESR1_ago")
        prep = Path("/tmp/lit_pcba_subset_400/_prepared/ESR1_ago")
    elif name == "ESR1_ant":
        base = Path("/tmp/lit_pcba_subset_400/ESR1_ant")
        prep = Path("/tmp/lit_pcba_subset_400/_prepared/ESR1_ant")
    else:
        raise ValueError(name)
    paths = sorted(prep.glob("*.sdf"))[:limit]
    if len(paths) < limit:
        raise RuntimeError(f"{name}: requested {limit} prepared SDFs, found {len(paths)}")
    pocket = json.loads((base / "pocket.json").read_text())
    from betelgeuze_app import docking_pipeline as dp
    receptor = dp._load_structure(
        base / "receptor.pdb", "receptor", backend="numpy",
        altloc_policy="reject", connectivity_policy="reject_unrepresented",
    )
    out = []
    t0 = time.perf_counter()
    for path in paths:
        out.append(waveA.load_esr1_case(path, receptor, pocket))
    prep_ms = (time.perf_counter() - t0) * 1000.0
    return out, {
        "dataset": name,
        "ligand_dir": str(base),
        "prepared_sdf_dir": str(prep),
        "available_prepared_sdfs": len(sorted(prep.glob("*.sdf"))),
        "n_ligands": len(out),
        "receptor_pdb": str(base / "receptor.pdb"),
        "receptor_pdb_sha256": waveA.sha256_file(base / "receptor.pdb"),
        "pocket": pocket,
        "prep_wall_ms": prep_ms,
    }


def _run_single_10(args, native, provider):
    data_list = _load_10_cases()
    settings = HIGH_E64
    # warm GPU runtime once (excluded from timed samples)
    _warm_gpu(provider, data_list[0])
    rows = []
    for data in data_list:
        cpu = _cpu_single(native, data, settings, prebuild_palette=False)
        case = {
            "case_id": data["case_id"], "scorer_v2_session": data["sess"],
            "ref_coords": data["ref_coords"], "heavy_mask": data["heavy_mask"],
            "bonds": data["bonds"], "rotatable_bonds": data["rotatable_bonds"],
        }
        pb = provider.prepare_hip_ils_batch(
            [case], master_seed=settings["master_seed"],
            exhaustiveness=settings["exhaustiveness"], mc_steps=settings["mc_steps"],
            n_polish=settings["n_polish"], cluster_rmsd=settings["cluster_rmsd"],
            thread_count=settings["thread_count"], mc_bfgs_iters=settings["mc_bfgs_iters"],
            polish_bfgs_iters=settings["polish_bfgs_iters"],
            grid_spacing=settings["grid_spacing"], grid_margin=settings["grid_margin"],
            grid_precision="f32",
        )
        gpu = _gpu_single(pb, provider)
        speed = _speedup(cpu["wall_ms"], gpu["gpu_e2e_ms"])
        rows.append({
            "case_id": data["case_id"], "n_rot": int(data["n_rot"]),
            "lig_n_atoms": int(data["lig_n_atoms"]), "rec_n_atoms": int(data["rec_n_atoms"]),
            "cpu_avx2_ms": cpu["wall_ms"], "gpu_e2e_ms": gpu["gpu_e2e_ms"],
            "speedup_cpu_over_gpu": speed, "cpu": cpu, "gpu": gpu,
        })
    cpu_total = float(sum(r["cpu_avx2_ms"] for r in rows))
    gpu_total = float(sum(r["gpu_e2e_ms"] for r in rows))
    return {
        "workload": "single_high_exhaustiveness_e64_p32_10_case",
        "description": "flagship_e16_p32 base budget raised to exhaustiveness=64 single-ligand high-exhaustiveness workload on Wave A 10-case cohort",
        "settings": settings,
        "cohort_case_ids": COHORT_10,
        "note": "exhaustiveness=64; mc_steps=0 (native auto heuristic); n_polish=32; 1 timed sample per case after tiny warmup; CPU cache per distinct receptor created inside timed wall (Wave A optimized protocol); GPU E2E includes cold grid build, H2D, search, D2H, CPU exact polish; prepare excluded on both arms",
        "cases": rows,
        "aggregate": {
            "cpu_avx2_ms_total": cpu_total,
            "gpu_e2e_ms_total": gpu_total,
            "speedup_total_cpu_over_gpu": _speedup(cpu_total, gpu_total),
            "median_case_speedup": float(statistics.median([r["speedup_cpu_over_gpu"] for r in rows])),
            "cpu_grid_build_ms_total": float(sum(r["cpu"]["grid_build_ms"] for r in rows)),
            "cpu_ils_ms_total": float(sum(r["cpu"]["ils_ms"] for r in rows)),
            "cpu_polish_ms_total": float(sum(r["cpu"]["polish_ms"] for r in rows)),
            "gpu_grid_build_ms_total": float(sum(r["gpu"]["grid_build_ms"] for r in rows)),
            "gpu_search_kernel_ms_total": float(sum(r["gpu"]["search_kernel_ms"] for r in rows)),
            "gpu_merge_ms_total": float(sum(r["gpu"]["merge_ms"] for r in rows)),
            "gpu_h2d_ms_total": float(sum(r["gpu"]["h2d_ms"] for r in rows)),
            "gpu_d2h_ms_total": float(sum(r["gpu"]["d2h_ms"] for r in rows)),
            "gpu_cpu_polish_ms_total": float(sum(r["gpu"]["cpu_polish_ms"] for r in rows)),
            "gpu_total_workgroups_total": int(sum(r["gpu"]["total_workgroups"] for r in rows)),
            "gpu_launch_count_total": int(sum(r["gpu"]["launch_count"] for r in rows)),
        },
    }


def _run_batch_workload(args, native, provider, *, label: str, settings, dataset_50, data50, dataset_200, data200):
    results = {}
    for n_label, dataset_meta, data_list in (
        ("N50", dataset_50, data50),
        ("N200", dataset_200, data200),
    ):
        if len(data_list) < (50 if n_label == "N50" else 200):
            raise RuntimeError("insufficient ligand data")
        cpu = _cpu_batch(native, data_list, settings)
        cases = [
            {
                "case_id": d["case_id"], "scorer_v2_session": d["sess"],
                "ref_coords": d["ref_coords"], "heavy_mask": d["heavy_mask"],
                "bonds": d["bonds"], "rotatable_bonds": d["rotatable_bonds"],
            }
            for d in data_list
        ]
        pb = provider.prepare_hip_ils_batch(
            cases, master_seed=settings["master_seed"],
            exhaustiveness=settings["exhaustiveness"], mc_steps=settings["mc_steps"],
            n_polish=settings["n_polish"], cluster_rmsd=settings["cluster_rmsd"],
            thread_count=settings["thread_count"], mc_bfgs_iters=settings["mc_bfgs_iters"],
            polish_bfgs_iters=settings["polish_bfgs_iters"],
            grid_spacing=settings["grid_spacing"], grid_margin=settings["grid_margin"],
            grid_precision="f32",
        )
        gpu = _gpu_batch(pb, provider)
        # VRAM probe is measured in a separate call so rocm-smi polling cannot perturb
        # the timed GPU execution (rocm-smi subprocess polling slows ROCm kernels).
        monkey = VramMonitor()
        monkey.start()
        _ = _gpu_batch(pb, provider)
        vram = monkey.stop()
        speed = _speedup(cpu["wall_ms"], gpu["gpu_e2e_ms"])
        n_lig = len(data_list)
        cpu_per_lig = cpu["wall_ms"] / n_lig
        gpu_per_lig = gpu["gpu_e2e_ms"] / n_lig
        gpu_fixed = gpu["grid_build_ms"] + gpu["merge_ms"] + gpu["host_compaction_ms"]
        breakeven = _breakeven(gpu_fixed, cpu_per_lig, gpu_per_lig)
        results[n_label] = {
            "dataset": dataset_meta,
            "n_ligands": n_lig,
            "cpu_avx2_ms": cpu["wall_ms"],
            "gpu_e2e_ms": gpu["gpu_e2e_ms"],
            "speedup_cpu_over_gpu": speed,
            "cpu": {k: v for k, v in cpu.items() if k != "per_ligand"},
            "cpu_per_ligand_ms": cpu["per_ligand"],
            "gpu": gpu,
            "per_ligand_breakdown": {
                "cpu_ms_per_ligand": cpu_per_lig,
                "gpu_e2e_ms_per_ligand": gpu_per_lig,
                "gpu_fixed_grid_build_merge_ms": gpu_fixed,
                "gpu_grid_build_ms_per_ligand": gpu["grid_build_ms"] / n_lig,
                "gpu_search_kernel_ms_per_ligand": gpu["search_kernel_ms"] / n_lig,
                "gpu_cpu_polish_ms_per_ligand": gpu["cpu_polish_ms"] / n_lig,
                "n_breakeven_estimate": breakeven,
            },
            "occupancy": {
                "cu_count": GPU_CU_COUNT,
                "block_dim_x": 64,
                "total_workgroups": gpu["total_workgroups"],
                "launch_count": gpu["launch_count"],
                "workgroups_per_cu_total": gpu["total_workgroups"] / GPU_CU_COUNT,
                "workgroups_per_cu_per_launch": gpu["total_workgroups"] / max(1, gpu["launch_count"]) / GPU_CU_COUNT,
                "max_batch_workgroups_abi": 4096,
                "waves_due_to_4096_cap": gpu["launch_count"],
                "pack_factor": gpu.get("pack_factor", 1),
                "packed_blocks": gpu.get("packed_blocks", 0),
                "single_blocks": gpu.get("single_blocks", 0),
                "launch_blocks": gpu.get("launch_blocks", 0),
                "active_walkers_per_cu": gpu["total_workgroups"] / GPU_CU_COUNT,
            },
            "vram": vram,
        }
    return {
        "workload": label,
        "settings": settings,
        "description": (
            f"{label}: exhaustiveness={settings['exhaustiveness']}, mc_steps={settings['mc_steps']} (native auto heuristic), "
            f"timed calls have NO rocm-smi polling (separate VRAM probe call); "
            f"n_polish={settings['n_polish']}, thread_count=4, grid f32; same-receptor batch; 1 timed sample after tiny warmup"
        ),
        "datasets": {
            "N50": dataset_50,
            "N200": dataset_200,
            "dataset_note": (
                "ESR1_ago prepared SDF directory contains only 113 SDFs; N=50 uses first 50 sorted ESR1_ago SDFs. "
                "For N=200 the available local same-receptor prepared set ESR1_ant (200 SDFs, /tmp/lit_pcba_subset_400/_prepared/ESR1_ant) "
                "is used and documented as the alternative same-receptor dataset fallback."
            ),
        },
        "load_groups": results,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/step9_waveC_speed.json")
    ap.add_argument("--matrices", default="matrix1,matrix2,matrix3")
    ap.add_argument("--skip-vram-check", action="store_true")
    args = ap.parse_args()
    from betelgeuze_engine_v2.docking import hip_ils_provider as provider
    import betelgeuze_engine_v2_native as native
    probe = provider.probe()
    if not probe.get("available", False):
        report = {"schema_id": SCHEMA_ID, "verdict": "fail_closed_unavailable", "probe": probe,
                  "failures": ["provider_unavailable"], **CLAIM_FLAGS}
        Path(args.out).write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
        return 2
    build_info = {}
    try:
        bi = native.build_info()
        build_info = {k: bi.get(k) for k in ("arch_profile", "target_features", "backend_version", "build_id")}
    except Exception as exc:
        build_info = {"error": str(exc)}
    req = {x.strip() for x in args.matrices.split(",") if x.strip()}
    report = {
        "schema_id": SCHEMA_ID,
        "protocol_id": PROTOCOL_ID,
        "generated_at_unix": time.time(),
        "speedup_definition": "speedup = cpu_avx2_ms / gpu_e2e_ms (never inverted); gpu_e2e_ms = H2D + hip_grid_build + hip_ils_search_batch + D2H + CPU exact f64 polish",
        "control": {
            "backend": "Wave C follow-up merged-main x86-64-v3 native module (isolated rebuild; same run_rust_ils_docking path)",
            "native_module": getattr(native, "__file__", None),
            "build_info": build_info,
            "thread_count": 4,
            "grid_precision": "f32",
        },
        "gpu_provider": probe,
        "workloads": {},
        "failures": [],
        **CLAIM_FLAGS,
    }
    try:
        if "matrix1" in req:
            report["workloads"]["matrix1_single_high_e64_10case"] = _run_single_10(args, native, provider)
        if "matrix2" in req or "matrix3" in req:
            data50, meta50 = _load_batch_dataset("ESR1_ago", 50)
            data200, meta200 = _load_batch_dataset("ESR1_ant", 200)
            if "matrix2" in req:
                report["workloads"]["matrix2_flagship_e16_p32_batch"] = _run_batch_workload(
                    args, native, provider, label="flagship_e16_p32",
                    settings=FLAGSHIP, dataset_50=meta50, data50=data50,
                    dataset_200=meta200, data200=data200,
                )
            if "matrix3" in req:
                report["workloads"]["matrix3_fast_screening_e4_p8_batch"] = _run_batch_workload(
                    args, native, provider, label="fast_screening_e4_p8",
                    settings=FAST_E4_P8, dataset_50=meta50, data50=data50,
                    dataset_200=meta200, data200=data200,
                )
        vram_gate = True
        for wl in report["workloads"].values():
            for grp in wl.get("load_groups", {}).values():
                vram_gate = vram_gate and bool(grp["vram"]["gate_le_12_8_gib"])
        report["gates"] = {
            "no_failures": bool(len(report["failures"]) == 0),
            "speedup_arithmetic_invariant": bool(all(
                abs(grp["speedup_cpu_over_gpu"] - (grp["cpu_avx2_ms"] / grp["gpu_e2e_ms"])) < 1e-9
                for wl in report["workloads"].values()
                for grp in wl.get("load_groups", {}).values()
            ) and all(
                abs(case["speedup_cpu_over_gpu"] - (case["cpu_avx2_ms"] / case["gpu_e2e_ms"])) < 1e-9
                for case in report["workloads"].get("matrix1_single_high_e64_10case", {}).get("cases", [])
            )),
            "vram_le_12_8_gib": bool(vram_gate),
        }
        report["verdict"] = "completed"
    except Exception as exc:
        report["failures"].append({"error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()})
        report["verdict"] = "error"
        report["gates"] = {"no_failures": False}
    Path(args.out).write_text(json.dumps(report, indent=2, allow_nan=False))
    print(json.dumps({
        "out": args.out,
        "verdict": report.get("verdict"),
        "gates": report.get("gates"),
        "failures": len(report.get("failures", [])),
        "workloads": {
            k: {
                "aggregate": v.get("aggregate", {}),
                "groups": {
                    gk: {
                        "dataset": gv["dataset"]["dataset"],
                        "n": gv["n_ligands"],
                        "cpu_ms": round(gv["cpu_avx2_ms"], 2),
                        "gpu_ms": round(gv["gpu_e2e_ms"], 2),
                        "speedup": round(gv["speedup_cpu_over_gpu"], 4),
                        "vram_delta_gib": round(gv["vram"]["delta_gib"], 3),
                        "breakeven_N": gv["per_ligand_breakdown"]["n_breakeven_estimate"],
                    }
                    for gk, gv in v.get("load_groups", {}).items()
                },
            }
            for k, v in report.get("workloads", {}).items()
        },
    }, indent=2))
    return 0 if report.get("verdict") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
