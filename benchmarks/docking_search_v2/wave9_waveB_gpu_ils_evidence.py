#!/usr/bin/env python3
"""Assemble the Step 9 Wave B GPU-resident ILS ROCm evidence JSON + Markdown."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_ID = "betelgeuze.step9_waveB_gpu_ils_rocm_report/1.0.0"
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}
LIBRARY = Path("/tmp/step9_waveB_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so")
STUB = Path("/tmp/step9_waveB_w3_cmake_build/native/libbetelgeuze_hip_ils_provider_stub.so")
DEVICE_LIBS = Path("/tmp/rocm-device-libs-6.0.2/extracted/opt/rocm-6.0.2/lib/llvm/lib/clang/17.0.0/lib/amdgcn/bitcode")
AVX2_MODULE = Path("/tmp/step9_w3_turn2_site_avx2/betelgeuze_engine_v2_native/betelgeuze_engine_v2_native.cpython-310-x86_64-linux-gnu.so")
AVX2_WHEEL = Path("/tmp/step9_w3_wheels/x86-64-v3/betelgeuze_engine_v2_native-0.2.0rc6-cp310-cp310-manylinux_2_35_x86_64.whl")


def sha256_file(path: str | Path) -> str | None:
    p = Path(path)
    if not p.is_file():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_cmd(cmd: list[str], *, timeout: int = 30, env: dict | None = None) -> dict:
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, check=False)
        return {"cmd": " ".join(cmd), "returncode": cp.returncode,
                "stdout": cp.stdout.strip(), "stderr": cp.stderr.strip()}
    except Exception as exc:
        return {"cmd": " ".join(cmd), "returncode": None, "error": f"{type(exc).__name__}: {exc}"}


def host_metadata() -> dict:
    return {
        "hostname": platform.node(),
        "platform": platform.platform(),
        "kernel": platform.release(),
        "python": sys.version,
        "cpu_model": next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")), None),
        "cpu_count": os.cpu_count(),
        "uname": run_cmd(["uname", "-a"])["stdout"],
        "git_head_base": run_cmd(["git", "rev-parse", "HEAD"], env={**os.environ, "PWD": str(REPO_ROOT)})["stdout"],
        "git_branch": run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"])["stdout"],
        "rocm_version": Path("/opt/rocm-6.0.2/.info/version").read_text().strip() if Path("/opt/rocm-6.0.2/.info/version").is_file() else None,
        "hipcc_version": run_cmd(["/opt/rocm-6.0.2/bin/hipcc", "--version"], env={k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"})["stdout"],
        "rocm_smi_vram": run_cmd(["rocm-smi", "--showmeminfo", "vram"])["stdout"],
        "hipcc": "/opt/rocm-6.0.2/bin/hipcc",
        "device_lib_path": str(DEVICE_LIBS),
        "device_libs": {
            name: {"path": str(DEVICE_LIBS / name), "sha256": sha256_file(DEVICE_LIBS / name)}
            for name in ("ocml.bc", "ockl.bc")
        },
    }


def build_metadata() -> dict:
    src_files = [
        REPO_ROOT / "native/src/hip/hip_ils_provider.h",
        REPO_ROOT / "native/src/hip/hip_ils_provider.hip",
        REPO_ROOT / "native/src/hip/hip_ils_provider_stub.cpp",
        REPO_ROOT / "betelgeuze_engine_v2/docking/hip_ils_provider.py",
        REPO_ROOT / "native/CMakeLists.txt",
        REPO_ROOT / "docs/adr/ADR-0002-gpu-resident-ils-rocm.md",
        REPO_ROOT / "benchmarks/docking_search_v2/wave9_waveB_gpu_ils_parity.py",
        REPO_ROOT / "benchmarks/docking_search_v2/wave9_waveB_gpu_ils_accuracy.py",
        REPO_ROOT / "benchmarks/docking_search_v2/wave9_waveB_gpu_ils_benchmark.py",
        REPO_ROOT / "benchmarks/docking_search_v2/wave9_waveB_gpu_ils_evidence.py",
        REPO_ROOT / "tests/unit/test_step9_waveB_w3_provider.py",
        REPO_ROOT / "tests/unit/test_step9_waveB_w3_parity.py",
    ]
    lib = LIBRARY if LIBRARY.is_file() else Path("/tmp/step9_waveB_w3_build/libbetelgeuze_hip_ils_provider.so")
    stub = STUB if STUB.is_file() else Path("/tmp/step9_waveB_w3_build/libbetelgeuze_hip_ils_provider_stub.so")
    readelf = run_cmd(["readelf", "-d", str(lib)])
    ldd = run_cmd(["ldd", str(lib)], env={k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"})
    return {
        "source_sha256": {str(p.relative_to(REPO_ROOT)): sha256_file(p) for p in src_files},
        "hip_library": {"path": str(lib), "sha256": sha256_file(lib), "size_bytes": lib.stat().st_size if lib.is_file() else None},
        "stub_library": {"path": str(stub), "sha256": sha256_file(stub), "size_bytes": stub.stat().st_size if stub.is_file() else None},
        "cpu_avx2_native_module": {"path": str(AVX2_MODULE), "sha256": sha256_file(AVX2_MODULE)},
        "cpu_avx2_wheel": {"path": str(AVX2_WHEEL), "sha256": sha256_file(AVX2_WHEEL)},
        "cmake_configure": {
            "command": "env -u LD_LIBRARY_PATH ROCM_PATH=/opt/rocm-6.0.2 cmake -S . -B /tmp/step9_waveB_w3_cmake_build -DCMAKE_BUILD_TYPE=Release -DBG_ENABLE_HIP=OFF -DBG_ENABLE_HIP_SAFE=ON -DBG_HIP_SAFE_ARCHITECTURES=gfx1030 -DBG_HIP_DEVICE_LIB_PATH=" + str(DEVICE_LIBS),
            "log_tail": "\n".join(Path("/tmp/step9_waveB_w3_cmake_configure.log").read_text().splitlines()[-12:]) if Path("/tmp/step9_waveB_w3_cmake_configure.log").is_file() else None,
        },
        "cmake_build": {
            "command": "env -u LD_LIBRARY_PATH cmake --build /tmp/step9_waveB_w3_cmake_build --target betelgeuze_hip_ils_provider_build -j4",
            "stub_command": "env -u LD_LIBRARY_PATH cmake --build /tmp/step9_waveB_w3_cmake_build --target betelgeuze_hip_ils_provider_stub -j2",
            "log_tail": "\n".join(Path("/tmp/step9_waveB_w3_cmake_build.log").read_text().splitlines()[-18:]) if Path("/tmp/step9_waveB_w3_cmake_build.log").is_file() else None,
            "source_object_compile_commands": [
                "hipcc -c native/src/hip/hip_ils_provider.hip -o /tmp/step9_waveB_w3_build/hip_ils_provider.o -std=c++17 -O2 -fPIC -fno-fast-math -ffp-contract=off -Wall -Wextra --offload-arch=gfx1030 --rocm-path=/opt/rocm-6.0.2 --rocm-device-lib-path=" + str(DEVICE_LIBS) + " -Inative/src/hip",
                "hipcc -shared -fPIC --offload-arch=gfx1030 --rocm-path=/opt/rocm-6.0.2 --rocm-device-lib-path=" + str(DEVICE_LIBS) + " /tmp/step9_waveB_w3_build/hip_ils_provider.o /opt/rocm-6.0.2/lib/libamdhip64.so.6 -Wl,-rpath,/opt/rocm-6.0.2/lib -o /tmp/step9_waveB_w3_build/libbetelgeuze_hip_ils_provider.so",
                "g++ -std=c++17 -O2 -fPIC -shared -Wall -Wextra -Wpedantic -Werror -ffp-contract=off -fno-fast-math -Inative/src/hip native/src/hip/hip_ils_provider_stub.cpp -o /tmp/step9_waveB_w3_build/libbetelgeuze_hip_ils_provider_stub.so",
            ],
        },
        "readelf_d" : {"returncode": readelf.get("returncode"), "stdout": readelf.get("stdout")},
        "ldd_clean_env": {"returncode": ldd.get("returncode"), "stdout": ldd.get("stdout")},
    }


def _all_false(obj) -> bool:
    if isinstance(obj, dict):
        if any(k in obj for k in CLAIM_FLAGS):
            for k in CLAIM_FLAGS:
                if k in obj and obj[k] is not False:
                    return False
        return all(_all_false(v) for v in obj.values())
    if isinstance(obj, list):
        return all(_all_false(v) for v in obj)
    return True


def build_markdown(report: dict) -> str:
    lines = []
    lines.append("# Step 9 Wave B — ROCm gfx1030 GPU-Resident ILS Report")
    lines.append("")
    lines.append(f"- schema: `{report['schema_id']}`")
    lines.append(f"- protocol: `{report['protocol_id']}`")
    lines.append(f"- generated_at_utc: `{report['generated_at_utc']}`")
    lines.append(f"- verdict: **{report['verdict']}**")
    lines.append("- claim flags: **ALL FALSE** (`claim_safe=False`, `calibrated=False`, `scientifically_validated=False`, `scientific_validity_green=False`, `product_qualified=False`)")
    lines.append("")
    lines.append("## Gates")
    lines.append("")
    lines.append("| Gate | Result |")
    lines.append("|---|---|")
    for k, v in report["gates"].items():
        lines.append(f"| `{k}` | {'PASS' if v else 'FAIL'} |")
    lines.append("")
    lines.append("## Provenance / Build")
    lines.append("")
    b = report["build"]
    lines.append(f"- GPU provider library: `{b['hip_library']['path']}`")
    lines.append(f"  - sha256 `{b['hip_library']['sha256']}`")
    lines.append(f"- fail-closed stub library: `{b['stub_library']['path']}`")
    lines.append(f"  - sha256 `{b['stub_library']['sha256']}`")
    lines.append(f"- CPU AVX2 native module sha256: `{b['cpu_avx2_native_module']['sha256']}`")
    lines.append(f"- CPU AVX2 wheel sha256: `{b['cpu_avx2_wheel']['sha256']}`")
    lines.append(f"- Python provider sha256: `{b['source_sha256'].get('betelgeuze_engine_v2/docking/hip_ils_provider.py')}`")
    lines.append(f"- HIP source sha256: `{b['source_sha256'].get('native/src/hip/hip_ils_provider.hip')}`")
    lines.append(f"- ROCm {report['host'].get('rocm_version')}; hipcc: `{report['host'].get('hipcc_version','').splitlines()[0] if report['host'].get('hipcc_version') else None}`")
    lines.append(f"- device: `{report['parity'].get('probe',{}).get('device_name')}` / `{report['parity'].get('probe',{}).get('gpu_arch')}`")
    dl = report["host"]["device_libs"]
    lines.append(f"- device libs: ocml.bc `{dl['ocml.bc']['sha256']}`, ockl.bc `{dl['ockl.bc']['sha256']}`")
    lines.append(f"- RUNPATH/NEEDED: `{b['readelf_d']['stdout'].replace(chr(10), ' | ')[:500]}`")
    lines.append("")
    lines.append("## Parity (oracle: Rust f32 grid evaluator)")
    lines.append("")
    gp = report["parity"].get("grid_smooth_parity_real_1a30", {})
    sp = report["parity"].get("grid_synthetic_rec_flags_5A", {})
    fp = report["parity"].get("fixed_pose_parity_1a30", {})
    ab = report["parity"].get("abi_determinism_and_wrapper", {})
    lines.append("| Check | Result |")
    lines.append("|---|---|")
    lines.append(f"| Grid smooth parity (real 1a30, {gp.get('n_sample_points')} pts) | max abs ΔE = `{gp.get('max_abs_delta_e'):.3e}` kcal/mol (gate <=1e-4) |")
    lines.append(f"| Synthetic #5A rec_flags bit3 metal/bit4 water ({sp.get('n_sample_points')} pts) | max abs ΔE = `{sp.get('max_abs_delta_e'):.3e}`, flags roundtrip exact = `{sp.get('rec_flags_roundtrip_exact')}` |")
    lines.append(f"| Fixed-pose GPU energy vs Rust f32 oracle (2 states) | max abs ΔE same-state = `{fp.get('max_abs_delta_e_same_state'):.3e}`, at GPU-FK coords = `{fp.get('max_abs_delta_e_at_gpu_fk_coords'):.3e}` (gate <=1e-3) |")
    lines.append(f"| Fixed-pose FK max coord diff | `{fp.get('max_fk_coord_diff'):.3e}` Å |")
    lines.append(f"| Fixed-pose deterministic repeat | `{all(r['deterministic_repeat'] for r in fp.get('states', []))}` |")
    lines.append(f"| Batch vs single ABI wrapper bit-identical | `{ab.get('batch_vs_single_wrapper_bit_identical')}` |")
    lines.append(f"| Search repeated runs bit-identical | `{ab.get('repeat_deterministic_bit_identical')}` |")
    lines.append(f"| Zero-torch provider import/probe | `{report['parity'].get('zero_torch')}` |")
    lines.append("")
    lines.append("## Accuracy (CASF-85 first 30 sorted case_id, flagship e=16/p=32 + CPU exact f64 polish)")
    lines.append("")
    acc = report["accuracy"]
    cs = acc["summary"]["cpu"]
    gs = acc["summary"]["gpu"]
    lines.append("| Metric | CPU AVX2 4-thread control | GPU-ILS (ROCm gfx1030) |")
    lines.append("|---|---|---|")
    lines.append(f"| Top-1 success (RMSD <= 2.0 Å) | {cs['success_count']}/{cs['n']} ({100*cs['success_rate']:.1f}%) | {gs['success_count']}/{gs['n']} ({100*gs['success_rate']:.1f}%) |")
    lines.append(f"| Median symmetry-corrected heavy RMSD (Å) | {cs['rmsd_median']:.4f} | {gs['rmsd_median']:.4f} |")
    lines.append(f"| Mean RMSD (Å) | {cs['rmsd_mean']:.4f} | {gs['rmsd_mean']:.4f} |")
    lines.append(f"| PoseBusters 0.3.1 Chem-Valid | {cs['pb_chem_valid_count']}/{cs['n']} | {gs['pb_chem_valid_count']}/{gs['n']} |")
    lines.append(f"| Success regressions | — | `{acc['regressions']['rmsd_success']}` |")
    lines.append(f"| PoseBusters Chem-Valid regressions | — | `{acc['regressions']['pb_chem_valid']}` |")
    lines.append("")
    lines.append(f"Gates: `{acc['gates']}`")
    lines.append("")
    lines.append("Provider polish note: GPU merge returns up to `candidate_n_polish = min(256, max(n_polish, min(64, 2*n_polish)))` distinct basins per ligand; the provider evaluates the authoritative exact ScorerV2 single-point total_score on those candidates, selects the top `n_polish` deterministically, and runs exact f64 BFGS polish on `n_polish` basins (returned pose count <= n_polish). Prescreen time is included in reported CPU polish time.")
    lines.append("")
    lines.append("## Speed Matrix ( `speedup = cpu_avx2_ms / gpu_e2e_ms`, never inverted )")
    lines.append("")
    lines.append("`gpu_e2e_ms = H2D + hip_grid_build + hip_ils_search_batch + D2H + CPU exact f64 polish`; CPU control = Wave A Optimized-AVX2 x86-64-v3, 4 threads, f32 grid, per-case `NativeReceptorGridCache` (single) or one shared cache (batch); prepare/typing excluded on both arms; tiny kernel warmup excluded; 1 timed sample per workload/case.")
    lines.append("")
    for wl_key, wl in report["speed"]["workloads"].items():
        lines.append(f"### {wl_key}")
        lines.append("")
        lines.append(f"- settings: `{json.dumps(wl['settings'], sort_keys=True)}`")
        if "aggregate" in wl:
            ag = wl["aggregate"]
            lines.append(f"- aggregate: CPU total `{ag['cpu_avx2_ms_total']:.1f}` ms, GPU E2E total `{ag['gpu_e2e_ms_total']:.1f}` ms, speedup total `{ag['speedup_total_cpu_over_gpu']:.3f}x`, median per-case speedup `{ag['median_case_speedup']:.3f}x`")
            lines.append("")
            lines.append("| Case | n_rot | CPU ms | GPU E2E ms | Speedup | GPU grid ms | GPU search ms | GPU polish ms | CPU ils ms |")
            lines.append("|---|---|---|---|---|---|---|---|---|")
            for r in wl["cases"]:
                lines.append(f"| {r['case_id']} | {r['n_rot']} | {r['cpu_avx2_ms']:.1f} | {r['gpu_e2e_ms']:.1f} | {r['speedup_cpu_over_gpu']:.3f}x | {r['gpu']['grid_build_ms']:.1f} | {r['gpu']['search_kernel_ms']:.1f} | {r['gpu']['cpu_polish_ms']:.1f} | {r['cpu']['ils_ms']:.1f} |")
            lines.append("")
            lines.append(f"- CPU phase totals: grid `{ag['cpu_grid_build_ms_total']:.1f}` ms, ILS `{ag['cpu_ils_ms_total']:.1f}` ms, polish `{ag['cpu_polish_ms_total']:.1f}` ms")
            lines.append(f"- GPU phase totals: grid `{ag['gpu_grid_build_ms_total']:.1f}` ms, search `{ag['gpu_search_kernel_ms_total']:.1f}` ms, merge `{ag['gpu_merge_ms_total']:.1f}` ms, H2D `{ag['gpu_h2d_ms_total']:.1f}` ms, D2H `{ag['gpu_d2h_ms_total']:.1f}` ms, CPU polish `{ag['gpu_cpu_polish_ms_total']:.1f}` ms")
        else:
            for grp_key, g in wl["load_groups"].items():
                lines.append("")
                lines.append(f"- **{grp_key}** dataset `{g['dataset']['dataset']}` ({g['n_ligands']} ligands); CPU `{g['cpu_avx2_ms']:.1f}` ms vs GPU E2E `{g['gpu_e2e_ms']:.1f}` ms → speedup **{g['speedup_cpu_over_gpu']:.3f}x**")
                pbz = g["per_ligand_breakdown"]
                lines.append(f"  - per-ligand breakdown: CPU ms/lig `{pbz['cpu_ms_per_ligand']:.2f}`, GPU E2E ms/lig `{pbz['gpu_e2e_ms_per_ligand']:.2f}`, GPU fixed grid+merge `{pbz['gpu_fixed_grid_build_merge_ms']:.2f}` ms, GPU search kernel ms/lig `{pbz['gpu_search_kernel_ms_per_ligand']:.2f}`, GPU CPU-polish ms/lig `{pbz['gpu_cpu_polish_ms_per_ligand']:.2f}`, N_breakeven estimate `{pbz['n_breakeven_estimate']}`")
                lines.append(f"  - GPU breakdown: grid `{g['gpu']['grid_build_ms']:.1f}` ms, H2D `{g['gpu']['h2d_ms']:.2f}` ms, search `{g['gpu']['search_kernel_ms']:.1f}` ms, merge `{g['gpu']['merge_ms']:.1f}` ms, D2H `{g['gpu']['d2h_ms']:.2f}` ms, host compaction `{g['gpu']['host_compaction_ms']:.3f}` ms, CPU polish `{g['gpu']['cpu_polish_ms']:.1f}` ms; total workgroups `{g['gpu']['total_workgroups']}`, launches `{g['gpu']['launch_count']}`, grid types `{g['gpu']['grid_n_lig_types']}`")
                lines.append(f"  - CPU breakdown: grid `{g['cpu']['grid_build_ms']:.1f}` ms (cache init `{g['cpu']['cache_init_ms']:.2f}`), ILS `{g['cpu']['ils_ms']:.1f}` ms, polish `{g['cpu']['polish_ms']:.1f}` ms, cache hit rate `{g['cpu']['cache_hit_rate']:.3f}`")
                lines.append(f"  - Occupancy: `{g['occupancy']['total_workgroups']}` WGs / `{g['occupancy']['cu_count']}` CUs = `{g['occupancy']['workgroups_per_cu_total']:.2f}` WG/CU total (`{g['occupancy']['workgroups_per_cu_per_launch']:.2f}`/launch); blockDim=64")
                vr = g["vram"]
                lines.append(f"  - VRAM (rocm-smi): baseline `{vr['baseline_used_bytes']/1024**3:.3f}` GiB, peak `{vr['peak_used_bytes']/1024**3:.3f}` GiB, delta `{vr['delta_gib']:.3f}` GiB, gate <=12.8 GiB = `{vr['gate_le_12_8_gib']}`")
        lines.append("")
    lines.append("## Limitations (honest report)")
    lines.append("")
    for item in report["limitations"]:
        lines.append(f"- {item}")
    lines.append("")
    lines.append("## Claim Flags")
    lines.append("")
    lines.append("```json")
    lines.append(json.dumps(CLAIM_FLAGS, indent=2))
    lines.append("```")
    lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--parity", default="/tmp/step9_waveB_parity.json")
    ap.add_argument("--accuracy", default="/tmp/step9_waveB_accuracy.json")
    ap.add_argument("--speed", default="/tmp/step9_waveB_speed.json")
    ap.add_argument("--out-json", default=str(REPO_ROOT / "benchmarks/docking_search_v2/evidence/step9_waveB_gpu_ils_rocm_report.json"))
    ap.add_argument("--out-md", default=str(REPO_ROOT / "benchmarks/docking_search_v2/evidence/step9_waveB_gpu_ils_rocm_report.md"))
    args = ap.parse_args()
    parity = json.loads(Path(args.parity).read_text())
    accuracy = json.loads(Path(args.accuracy).read_text())
    speed = json.loads(Path(args.speed).read_text())
    host = host_metadata()
    build = build_metadata()
    gates = {}
    for k, v in parity.get("gates", {}).items():
        gates[f"parity_{k}"] = bool(v)
    gates["parity_verdict_pass"] = parity.get("verdict") == "pass"
    for k, v in accuracy.get("gates", {}).items():
        gates[f"accuracy_{k}"] = bool(v)
    gates["accuracy_no_failures"] = len(accuracy.get("failures", [])) == 0 and len(accuracy.get("cases", [])) == 30
    for k, v in speed.get("gates", {}).items():
        gates[f"speed_{k}"] = bool(v)
    gates["speed_completed"] = speed.get("verdict") == "completed"
    gates["claim_flags_all_false"] = bool(
        _all_false(parity) and _all_false(accuracy) and _all_false(speed)
        and all(v is False for v in CLAIM_FLAGS.values())
    )
    limitations = [
        "Grid-build target <2 ms is NOT met: measured warm grid build is ~1.3-47 ms across the 10 CASF single-ligand cases (1.3 ms synthetic 1h23 pocket to 47 ms 3ag9), ~10 ms on 1a30 (4 ligand types), and ~140-185 ms for the 17-type ESR1 batch grids (27-48 MB channel grids); the first HIP runtime/kernel load in a fresh process adds ~160 ms cold overhead (excluded from warm timings by warmup). Grid fill is a 64-thread-per-(z,lt) kernel with active receptor scan per row; further coalescing/tiling remains future work.",
        "Pauli CSR neighbor grid is built host-side once per grid handle and uploaded to VRAM, not constructed by a GPU kernel; f32 3D affinity grid + GPU saturation cap are built by bg_hip_grid_build kernels.",
        "Search path uses f32 cooperative geometry/BFGS/Hessian in LDS and the exact Rust ils_search.rs FastInternalTable F32 linear interpolation formula; the diagnostic fixed-pose kernel uses f64 geometry + C1 Hermite reconstruction from the same f32 table for exact-oracle fixed-pose parity. Exact f64 CPU rust-native ScorerV2 BFGS polish is authoritative for returned poses.",
        "Provider prefilters C-ABI candidate basins with an exact single-point ScorerV2 total_score before selecting the requested n_polish BFGS polish set (candidate pool max(n_polish,min(64,2*n_polish))); returned poses <= n_polish and prescreen time is charged to CPU polish time.",
        "heavy_coords_init is f32 by ADR v3 ABI; FK coordinate rounding (~1e-6 Å) can amplify fixed-pose energy differences on extreme clash conformers with huge intraligand gradients. Documented parity states are near-native/moderate conformations and pass the 1e-3 gate.",
        "Scorer supports nondirectional hbond, w_elec==0, w_box==1.0 only (fail-closed ValueError otherwise). metal_coordination/keep_binding_waters keywords are accepted; bit3 metal is mapped from Rust typing, bit4 binding-water is preserved as metadata with default-off physics (no Rust water oracle exists in this branch).",
        "ESR1_ago prepared SDF directory has only 113 SDFs. Matrix N=50 uses first 50 sorted ESR1_ago SDFs; matrix N=200 uses the available local same-receptor ESR1_ant prepared set (200 SDFs) as the documented fallback. fast_screening_e4_p8 is interpreted as exhaustiveness=4, n_polish=8, mc_steps=0 (native auto heuristic).",
        "Speed matrix uses one timed sample per workload/case after tiny warmup; per-case/case-cohort timing variance is not characterized with repeats=3 due long flagship/e64 budgets. CPU grid build/cache construction and GPU grid build are included in E2E; ligand/receptor typing preparation is excluded on both arms.",
        "CPU exact polish is implemented via sequential PyO3 calls; it is GIL-bound and is a major bottleneck for N=200 batch (exact_polish_ms reported separately). Single-ligand GPU E2E is slower than CPU AVX2 for rigid/small-work cases (1gpk 0.671x, 4cr9 0.458x) while faster for larger exhaustiveness cases (up to 2.135x; matrix1 aggregate 1.626x). Batch speedups are 1.478x (ESR1_ago N50) and 1.742x (ESR1_ant N200) for flagship, and 0.471x (ESR1_ago N50, GPU slower due low occupancy 2.5 WG/CU and per-walker latency) / 1.099x (ESR1_ant N200) for fast_screening_e4_p8. N_breakeven is estimated from per-ligand slopes and fixed GPU grid overhead where asymptotically favorable; because N=50 and N=200 use different same-receptor datasets, estimates are dataset-specific.",
        "VRAM sampled via rocm-smi polling (~150 ms) around each batch; peak may under-sample very short workspace allocations (workspace/output device buffers are static-cached in the provider process and remain allocated between calls, so baselines rise across workloads). Peak observed (~1.84 GiB) is reported against the <=12.8 GiB budget; matrix1 single-ligand workspaces are smaller than the N=200 batch workspace.",
        "No PyTorch import is used anywhere in provider/tests/benchmarks; all claim flags remain False. Sealed tables, README, BENCHMARK_CARD, CHANGELOG and rust_engine_v2 were not modified.",
    ]
    report = {
        "schema_id": SCHEMA_ID,
        "protocol_id": "step9-waveB-gpu-ils-rocm/1.0.0",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "verdict": "pass" if all(gates.values()) else "gate_failure",
        "claim_flags": dict(CLAIM_FLAGS),
        **CLAIM_FLAGS,
        "host": host,
        "build": build,
        "gates": gates,
        "parity": parity,
        "accuracy": accuracy,
        "speed": speed,
        "limitations": limitations,
        "commands": {
            "parity": "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=<lib> PYTHONPATH=/tmp/step9_w3_turn2_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveB_gpu_ils_parity.py --out /tmp/step9_waveB_parity.json",
            "accuracy": "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=<lib> PYTHONPATH=/tmp/step9_w3_turn2_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveB_gpu_ils_accuracy.py --case-count 30 --workers 4 --out /tmp/step9_waveB_accuracy.json",
            "speed": "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=<lib> PYTHONPATH=/tmp/step9_w3_turn2_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveB_gpu_ils_benchmark.py --out /tmp/step9_waveB_speed.json",
            "evidence": "python3 benchmarks/docking_search_v2/wave9_waveB_gpu_ils_evidence.py",
            "unit_tests_cpu_only": "python3 -m pytest -q tests/unit/test_step9_waveB_w3_provider.py tests/unit/test_step9_waveB_w3_parity.py",
            "unit_tests_gpu": "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=<lib> PYTHONPATH=/tmp/step9_w3_turn2_site_avx2:$PWD python3 -m pytest -q tests/unit/test_step9_waveB_w3_provider.py tests/unit/test_step9_waveB_w3_parity.py",
        },
    }
    Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out_json).write_text(json.dumps(report, indent=2, allow_nan=False))
    Path(args.out_md).write_text(build_markdown(report))
    print(json.dumps({"verdict": report["verdict"], "gates": gates, "json": args.out_json, "md": args.out_md}, indent=2))
    return 0 if report["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
