#!/usr/bin/env python3
"""Merge Step 9 Wave C parity / accuracy / speed evidence + Wave B comparison.

All claim flags remain False; no claim inflation. Speedup convention is always
cpu_avx2_ms / gpu_e2e_ms (never inverted).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = ROOT / "benchmarks" / "docking_search_v2" / "evidence"
WAVE_B_REPORT = EVIDENCE_DIR / "step9_waveB_gpu_ils_rocm_report.json"
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
SOURCE_FILES = [
    "rust_engine_v2/src/ils_search.rs",
    "native/src/hip/hip_ils_provider.h",
    "native/src/hip/hip_ils_provider.hip",
    "native/src/hip/hip_ils_provider_stub.cpp",
    "native/CMakeLists.txt",
    "betelgeuze_engine_v2/docking/hip_ils_provider.py",
    "viewer/app.js",
    "viewer/commercial_bridge.js",
    "viewer/index.html",
    "viewer/style.css",
    "benchmarks/docking_search_v2/wave9_waveC_gpu_ils_parity.py",
    "benchmarks/docking_search_v2/wave9_waveC_gpu_ils_accuracy.py",
    "benchmarks/docking_search_v2/wave9_waveC_gpu_ils_benchmark.py",
    "benchmarks/docking_search_v2/wave9_waveC_gpu_ils_evidence.py",
]


def _sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source_hashes() -> dict[str, str | None]:
    return {rel: _sha256(ROOT / rel) for rel in SOURCE_FILES}


def _cmd(args: list[str]) -> str:
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()
    except Exception as exc:
        return f"ERROR: {type(exc).__name__}: {exc}"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _extract_wave_b_metrics(wave_b: dict) -> dict:
    out: dict = {}
    workloads = wave_b.get("speed", {}).get("workloads", {})
    m1 = workloads.get("matrix1_single_high_e64_10case", {})
    if m1:
        out["matrix1"] = {
            "keys": sorted(m1.keys()),
            "total_cpu_ms": m1.get("total_cpu_ms") or m1.get("cpu_total_ms"),
            "total_gpu_e2e_ms": m1.get("total_gpu_e2e_ms") or m1.get("gpu_e2e_total_ms"),
            "speedup": m1.get("total_speedup") or m1.get("speedup_cpu_over_gpu"),
            "median_speedup": m1.get("median_case_speedup") or m1.get("median_speedup"),
        }
    for key, wkey in (
        ("matrix2_N50", ("matrix2_flagship_e16_p32_batch", "N50")),
        ("matrix2_N200", ("matrix2_flagship_e16_p32_batch", "N200")),
        ("matrix3_N50", ("matrix3_fast_screening_e4_p8_batch", "N50")),
        ("matrix3_N200", ("matrix3_fast_screening_e4_p8_batch", "N200")),
    ):
        w = workloads.get(wkey[0], {})
        group = w.get("load_groups", {}).get(wkey[1], {})
        if group:
            gpu = group.get("gpu", {})
            out[key] = {
                "cpu_avx2_ms": group.get("cpu_avx2_ms"),
                "gpu_e2e_ms": group.get("gpu_e2e_ms"),
                "speedup_cpu_over_gpu": group.get("speedup_cpu_over_gpu"),
                "gpu_grid_build_ms": gpu.get("grid_build_ms"),
                "gpu_search_kernel_ms": gpu.get("search_kernel_ms"),
                "gpu_cpu_polish_ms": gpu.get("cpu_polish_ms"),
                "gpu_merge_ms": gpu.get("merge_ms"),
                "total_mc_evals": gpu.get("total_mc_evals"),
                "total_workgroups": gpu.get("total_workgroups"),
            }
    return out


def _extract_wave_c_speed(speed: dict) -> dict:
    out: dict = {"failures": speed.get("failures", []), "workloads": {}}
    workloads = speed.get("workloads", {})
    m1 = workloads.get("matrix1_single_high_e64_10case", {})
    if m1:
        out["workloads"]["matrix1"] = {
            "keys": sorted(m1.keys()),
            "aggregate": m1.get("aggregate"),
            "cases": m1.get("cases"),
        }
    for wkey in (
        "matrix2_flagship_e16_p32_batch",
        "matrix3_fast_screening_e4_p8_batch",
    ):
        w = workloads.get(wkey, {})
        if not w:
            continue
        entry = {"settings": w.get("settings"), "load_groups": {}}
        for gname, group in w.get("load_groups", {}).items():
            gpu = group.get("gpu", {})
            entry["load_groups"][gname] = {
                "cpu_avx2_ms": group.get("cpu_avx2_ms"),
                "gpu_e2e_ms": group.get("gpu_e2e_ms"),
                "speedup_cpu_over_gpu": group.get("speedup_cpu_over_gpu"),
                "gpu": {
                    "grid_build_ms": gpu.get("grid_build_ms"),
                    "h2d_ms": gpu.get("h2d_ms"),
                    "search_kernel_ms": gpu.get("search_kernel_ms"),
                    "merge_ms": gpu.get("merge_ms"),
                    "d2h_ms": gpu.get("d2h_ms"),
                    "cpu_polish_ms": gpu.get("cpu_polish_ms"),
                    "gpu_e2e_ms": gpu.get("gpu_e2e_ms"),
                    "total_mc_evals": gpu.get("total_mc_evals"),
                    "total_workgroups": gpu.get("total_workgroups"),
                    "launch_count": gpu.get("launch_count"),
                    "pack_factor": gpu.get("pack_factor", 1),
                    "packed_blocks": gpu.get("packed_blocks", 0),
                    "single_blocks": gpu.get("single_blocks", 0),
                    "launch_blocks": gpu.get("launch_blocks", 0),
                },
                "occupancy": group.get("occupancy"),
                "vram": group.get("vram"),
                "per_ligand_breakdown": group.get("per_ligand_breakdown"),
            }
        out["workloads"][wkey] = entry
    return out


def _speed_arithmetic_invariant(speed: dict) -> bool:
    def check(entry: dict) -> bool:
        cpu = entry.get("cpu_avx2_ms")
        gpu = entry.get("gpu_e2e_ms")
        sp = entry.get("speedup_cpu_over_gpu")
        if cpu is None or gpu is None or sp is None or gpu <= 0:
            return False
        return abs(float(sp) - (float(cpu) / float(gpu))) <= 1e-6

    ok = True
    for w in speed.get("workloads", {}).values():
        if "load_groups" in w:
            for group in w["load_groups"].values():
                ok = ok and check(group)
        for c in w.get("cases", []) or []:
            if "speedup_cpu_over_gpu" in c or "speedup" in c:
                cpu = c.get("cpu_avx2_ms") or c.get("cpu_wall_ms")
                gpu = c.get("gpu_e2e_ms")
                sp = c.get("speedup_cpu_over_gpu") or c.get("speedup")
                if cpu is not None and gpu is not None and sp is not None:
                    ok = ok and abs(float(sp) - (float(cpu) / float(gpu))) <= 1e-6
        agg = w.get("aggregate") or {}
        if agg and agg.get("cpu_total_ms") and agg.get("gpu_e2e_total_ms"):
            sp = agg.get("speedup_cpu_over_gpu") or agg.get("total_speedup")
            if sp is not None:
                ok = ok and abs(float(sp) - float(agg["cpu_total_ms"]) / float(agg["gpu_e2e_total_ms"])) <= 1e-6
    return bool(ok)


def _speed_vram_gate(speed: dict) -> bool:
    for w in speed.get("workloads", {}).values():
        for group in w.get("load_groups", {}).values():
            vram = group.get("vram") or {}
            if vram and not vram.get("gate_le_12_8_gib", False):
                return False
    return True


def _speed_no_failures(speed: dict) -> bool:
    if speed.get("failures"):
        return False
    for w in speed.get("workloads", {}).values():
        for c in w.get("cases", []) or []:
            if c.get("error") or c.get("failed"):
                return False
    return True


def build_report(parity: dict, accuracy: dict, speed: dict, wave_b: dict) -> dict:
    gates = {}
    for k, v in (parity.get("gates") or {}).items():
        gates[f"parity_{k}"] = bool(v)
    for k, v in (accuracy.get("gates") or {}).items():
        gates[f"accuracy_{k}"] = bool(v)
    gates["accuracy_no_failures"] = bool(not accuracy.get("failures"))
    gates["speed_no_failures"] = _speed_no_failures(speed)
    gates["speed_speedup_arithmetic_invariant"] = _speed_arithmetic_invariant(speed)
    gates["speed_vram_le_12_8_gib"] = _speed_vram_gate(speed)
    gates["speed_completed"] = bool(speed.get("workloads") and not speed.get("error"))
    gates["claim_flags_all_false"] = all(v is False for v in CLAIM_FLAGS.values())
    verdict = "pass" if all(gates.values()) else "gate_failure"
    library_path = Path("/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so")
    stub_path = Path("/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider_stub.so")
    return {
        "schema_id": "betelgeuze.step9_waveC_gpu_ils_evidence/1.0.0",
        "protocol_id": "step9-waveC-gpu-ils-rocm-gfx1030/1.0.0",
        "verdict": verdict,
        "gates": gates,
        "claim_flags": CLAIM_FLAGS,
        **CLAIM_FLAGS,
        "build": {
            "library_path": str(library_path),
            "library_sha256": _sha256(library_path),
            "stub_library_path": str(stub_path),
            "stub_library_sha256": _sha256(stub_path),
            "readelf_runpath_needed": _cmd(["readelf", "-d", str(library_path)]),
            "ldd_env_u_ld_library_path": _cmd(
                ["env", "-u", "LD_LIBRARY_PATH", "ldd", str(library_path)]
            ),
            "source_sha256": _source_hashes(),
            "native_wheel": sorted(p.name for p in Path("/tmp/step9_waveC_w3_wheels").glob("*.whl")),
            "native_module_sha256": _sha256(
                Path("/tmp/step9_waveC_w3_site_avx2/betelgeuze_engine_v2_native/betelgeuze_engine_v2_native.cpython-310-x86_64-linux-gnu.so")
            ),
        },
        "parity": parity,
        "accuracy": {
            "gates": accuracy.get("gates"),
            "summary": accuracy.get("summary"),
            "failures": accuracy.get("failures"),
            "cases": accuracy.get("cases"),
            "cohort": accuracy.get("cohort"),
            "flagship_protocol": accuracy.get("flagship_protocol"),
        },
        "speed": _extract_wave_c_speed(speed),
        "speed_raw_gates": speed.get("gates"),
        "wave_b_comparison": _extract_wave_b_metrics(wave_b),
        "wave_b_gates": wave_b.get("gates"),
        "limitations": [
            "Search-kernel target (43.0 s -> 8-12 s at N=200) is NOT met: the Wave C 4x16-lane sub-warp packed kernel is enabled only for large batches (>=256 walkers); measured search is N=50 24.84 s vs Wave B 11.73 s and N=200 73.78 s vs Wave B 43.02 s. Packed occupancy is 2 packed blocks/CU = 8 walkers/CU (vs 6 single-walker blocks/CU), but 16-lane per-walker work, register/shared footprint (199 VGPR/thread, ~22.8 KB packed LDS/block) and cross-walker divergence in a wavefront outweigh 4x leader SIMD; single-ligand/64-walker cases use the 1-walker-per-WG fallback and preserve Wave B speed (matrix1 48.11 s vs 48.35 s). The packed kernel is deterministic and bit-reproducible; target missed honestly.",
            "Grid-build target (185 ms -> <=15 ms) is NOT met after restoring exact double-precision dzy2 parity: measured warm 17-type ESR1 grid build is ~42.5 ms in the flagship N=50 run and ~31.8 ms isolated (~4-6x faster than Wave B 184.9 ms, exact Wave B/Rust f32 parity max |dE| 5.72e-6); cold first-call (kernel/runtime load) is ~140 ms in the N=200 run. An f32-bounds variant reached 8.2 ms but changed search trajectories enough to lose one CASF Top-1 case (3bv9, RMSD 2.071 vs 1.947 A), so exact-parity double dzy2 was retained.",
            "Polish target (24.2 s -> <=4 s at N=200) is narrowly missed: native single-call parallel exact polish measured 5.02 s at N=200 (~4.8x faster than Wave B 24.24 s) and 1.35 s at N=50 (vs 6.46 s); fast screening N=200 polish 1.25 s (vs Wave B 6.09 s), N=50 0.33 s (vs Wave B 1.59 s). The remaining gap is exact ScorerV2 BFGS cost on 4 threads; no approximation was added. Per-ligand exact_polish_ms is the amortized mean share of the single parallel batch wall time so summing per-ligand values equals total_cpu_polish_ms.",
            "N=50 uses first 50 sorted ESR1_ago SDFs (prepared set has 113); N=200 uses same-receptor local ESR1_ant (200 SDFs) fallback. Fast_screening_e4_p8 uses exhaustiveness=4, n_polish=8, mc_steps=0 native auto heuristic; GPU is still slower than CPU at N=50 for fast screening.",
            "VRAM sampled via rocm-smi polling (~150 ms); static workspace/output caches persist between calls in the provider process; peak observed below the 12.8 GiB budget.",
            "Provider rejects metal_coordination, keep_binding_waters, and flex_residues fail-closed (hip_ils_unsupported_physics); probe advertises flex_residues_supported=False. Viewer physics metadata visualization is metadata/overlay-badge/toggle driven with graceful absence; no claim of validated physics.",
            "Rust changes compile against base 879a198a0 using existing pub(crate) scorer APIs only; no scorer_v2/affinity_grid edits. cargo test --release --offline --no-default-features: 35 passed, 0 failed (extension-module test build requires --no-default-features to link libpython).",
        ],
        "commands": [
            "env -u LD_LIBRARY_PATH ROCM_PATH=/opt/rocm-6.0.2 cmake -S . -B /tmp/step9_waveC_w3_cmake_build -DCMAKE_BUILD_TYPE=Release -DBG_ENABLE_HIP=OFF -DBG_ENABLE_HIP_SAFE=ON -DBG_HIP_SAFE_ARCHITECTURES=gfx1030 -DBG_HIP_DEVICE_LIB_PATH=/tmp/rocm-device-libs-6.0.2/extracted/opt/rocm-6.0.2/lib/llvm/lib/clang/17.0.0/lib/amdgcn/bitcode",
            "env -u LD_LIBRARY_PATH cmake --build /tmp/step9_waveC_w3_cmake_build --target betelgeuze_hip_ils_provider_build betelgeuze_hip_ils_provider_stub -j 8",
            "bash scripts/build_native_wheel.sh --out-dir /tmp/step9_waveC_w3_wheels --arch x86-64-v3 --interpreter python3",
            "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so PYTHONPATH=/tmp/step9_waveC_w3_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveC_gpu_ils_parity.py --out /tmp/step9_waveC_parity.json",
            "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so PYTHONPATH=/tmp/step9_waveC_w3_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveC_gpu_ils_accuracy.py --out /tmp/step9_waveC_accuracy_final.json --workers 4",
            "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so PYTHONPATH=/tmp/step9_waveC_w3_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveC_gpu_ils_benchmark.py --out /tmp/step9_waveC_speed.json",
        ],
    }


def render_markdown(report: dict) -> str:
    lines = []
    lines.append("# Step 9 Wave C GPU-resident ILS evidence (ROCm gfx1030)")
    lines.append("")
    lines.append(f"- verdict: `{report['verdict']}`")
    lines.append(f"- claim_safe/calibrated/scientifically_validated/scientific_validity_green/product_qualified: "
                 f"`{report['claim_safe']}` / `{report['calibrated']}` / `{report['scientifically_validated']}` / "
                 f"`{report['scientific_validity_green']}` / `{report['product_qualified']}`")
    lines.append(f"- library sha256: `{report['build']['library_sha256']}`")
    lines.append(f"- native module sha256: `{report['build']['native_module_sha256']}`")
    lines.append("")
    lines.append("## Gates")
    lines.append("")
    for key, value in report["gates"].items():
        lines.append(f"- `{key}`: `{value}`")
    lines.append("")
    lines.append("## Parity")
    lines.append("")
    p = report["parity"]
    if "grid_smooth_parity_real_1a30" in p:
        lines.append(f"- grid smooth 1a30 max |dE| = {p['grid_smooth_parity_real_1a30']['max_abs_delta_e']:.3e} kcal/mol (<=1e-4)")
    if "grid_synthetic_rec_flags_5A" in p:
        s = p["grid_synthetic_rec_flags_5A"]
        lines.append(f"- synthetic rec_flags bit3/bit4 max |dE| = {s['max_abs_delta_e']:.3e}, roundtrip exact={s['rec_flags_roundtrip_exact']}")
    if "fixed_pose_parity_1a30" in p:
        f = p["fixed_pose_parity_1a30"]
        lines.append(f"- fixed pose max |dE| same-state={f['max_abs_delta_e_same_state']:.3e}, at GPU FK coords={f['max_abs_delta_e_at_gpu_fk_coords']:.3e}, FK coord diff={f['max_fk_coord_diff']:.3e} A")
    if "abi_determinism_and_wrapper" in p:
        a = p["abi_determinism_and_wrapper"]
        lines.append(f"- wrapper bit-identical={a['batch_vs_single_wrapper_bit_identical']}, repeat bit-identical={a['repeat_deterministic_bit_identical']}")
    if "wave_c_packed_and_polish_determinism" in p:
        w = p["wave_c_packed_and_polish_determinism"]
        lines.append(f"- Wave C packed search repeat bit-identical={w['packed_search_repeat_bit_identical']}, parallel polish repeat bit-identical={w['parallel_polish_repeat_bit_identical']}")
    lines.append("")
    lines.append("## Accuracy (CASF-85 deterministic first 30 sorted case_id, flagship e16/p32)")
    lines.append("")
    acc = report["accuracy"]["summary"]
    lines.append(f"- CPU AVX2: {acc['cpu']['success_count']}/{acc['cpu']['n']} Top-1 success, median RMSD {acc['cpu']['rmsd_median']:.4f} A, PoseBusters Chem-Valid {acc['cpu']['pb_chem_valid_count']}/{acc['cpu']['n']}")
    lines.append(f"- GPU-ILS: {acc['gpu']['success_count']}/{acc['gpu']['n']} Top-1 success, median RMSD {acc['gpu']['rmsd_median']:.4f} A, PoseBusters Chem-Valid {acc['gpu']['pb_chem_valid_count']}/{acc['gpu']['n']}")
    lines.append("")
    lines.append("## Speed matrix (speedup = cpu_avx2_ms / gpu_e2e_ms; never inverted)")
    lines.append("")
    sp = report["speed"]["workloads"]
    for wname, w in sp.items():
        lines.append(f"### {wname}")
        if wname == "matrix1":
            agg = w.get("aggregate") or {}
            lines.append(f"- aggregate: `{agg}`")
            for c in w.get("cases") or []:
                lines.append(f"  - {c.get('case_id')}: cpu={c.get('cpu_avx2_ms')} ms gpu={c.get('gpu_e2e_ms')} ms speedup={c.get('speedup_cpu_over_gpu')}")
        else:
            for gname, g in w.get("load_groups", {}).items():
                gpu = g["gpu"]
                lines.append(
                    f"- {gname}: cpu={g['cpu_avx2_ms']:.2f} ms, gpu_e2e={g['gpu_e2e_ms']:.2f} ms, "
                    f"speedup={g['speedup_cpu_over_gpu']:.4f}x; grid={gpu['grid_build_ms']:.2f} ms, "
                    f"search={gpu['search_kernel_ms']:.2f} ms, polish={gpu['cpu_polish_ms']:.2f} ms, "
                    f"merge={gpu['merge_ms']:.2f} ms, workgroups={gpu['total_workgroups']}, "
                    f"pack_factor={gpu['pack_factor']}, packed_blocks={gpu['packed_blocks']}, launch_blocks={gpu['launch_blocks']}, "
                    f"evals={gpu['total_mc_evals']}"
                )
                occ = g.get("occupancy") or {}
                if occ:
                    lines.append(f"  - occupancy: CU={occ.get('cu_count')}, walkers/CU={occ.get('active_walkers_per_cu')}, pack_factor={occ.get('pack_factor')}, launch_blocks={occ.get('launch_blocks')}")
                vram = g.get("vram") or {}
                if vram:
                    lines.append(f"  - VRAM: delta={vram.get('delta_gib')} GiB, peak={vram.get('peak_gib')} GiB, gate={vram.get('gate_le_12_8_gib')}")
        lines.append("")
    lines.append("## Wave B vs Wave C comparison")
    lines.append("")
    wb = report["wave_b_comparison"]
    for key in ("matrix2_N50", "matrix2_N200", "matrix3_N50", "matrix3_N200"):
        if key in wb:
            lines.append(f"- Wave B {key}: `{wb[key]}`")
    wc_m2 = sp.get("matrix2_flagship_e16_p32_batch", {}).get("load_groups", {})
    for key, gname in (("matrix2_N50", "N50"), ("matrix2_N200", "N200")):
        if gname in wc_m2:
            g = wc_m2[gname]
            gpu = g["gpu"]
            lines.append(f"- Wave C {key}: cpu={g['cpu_avx2_ms']:.2f} ms gpu_e2e={g['gpu_e2e_ms']:.2f} ms speedup={g['speedup_cpu_over_gpu']:.4f}x grid={gpu['grid_build_ms']:.2f} ms search={gpu['search_kernel_ms']:.2f} ms polish={gpu['cpu_polish_ms']:.2f} ms")
    lines.append("")
    lines.append("## Honest limitations / target status")
    lines.append("")
    for lim in report["limitations"]:
        lines.append(f"- {lim}")
    lines.append("")
    lines.append("## Build / commands")
    lines.append("")
    lines.append(f"- library: `{report['build']['library_path']}` sha256 `{report['build']['library_sha256']}`")
    lines.append(f"- stub: `{report['build']['stub_library_path']}` sha256 `{report['build']['stub_library_sha256']}`")
    lines.append("- readelf/ldd: see JSON `build` section (RUNPATH `/opt/rocm-6.0.2/lib`; env -u LD_LIBRARY_PATH resolves libamdhip64.so.6).")
    for c in report["commands"]:
        lines.append(f"- `{c}`")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parity", default="/tmp/step9_waveC_parity.json")
    ap.add_argument("--accuracy", default="/tmp/step9_waveC_accuracy_final.json")
    ap.add_argument("--speed", default="/tmp/step9_waveC_speed.json")
    ap.add_argument("--wave-b-report", default=str(WAVE_B_REPORT))
    ap.add_argument("--out-json", default=str(EVIDENCE_DIR / "step9_waveC_gpu_ils_speedup.json"))
    ap.add_argument("--out-md", default=str(EVIDENCE_DIR / "step9_waveC_gpu_ils_speedup.md"))
    args = ap.parse_args()
    parity = _load(Path(args.parity))
    accuracy = _load(Path(args.accuracy))
    speed = _load(Path(args.speed))
    wave_b_path = Path(args.wave_b_report)
    wave_b = _load(wave_b_path) if wave_b_path.is_file() else {}
    report = build_report(parity, accuracy, speed, wave_b)
    out_json = Path(args.out_json)
    out_md = Path(args.out_md)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    out_md.write_text(render_markdown(report), encoding="utf-8")
    print(json.dumps({"verdict": report["verdict"], "gates": report["gates"],
                      "json": str(out_json), "md": str(out_md)}, indent=2))
    return 0 if report["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
