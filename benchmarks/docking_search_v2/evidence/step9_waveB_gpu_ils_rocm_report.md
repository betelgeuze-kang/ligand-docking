# Step 9 Wave B — ROCm gfx1030 GPU-Resident ILS Report

- schema: `betelgeuze.step9_waveB_gpu_ils_rocm_report/1.0.0`
- protocol: `step9-waveB-gpu-ils-rocm/1.0.0`
- generated_at_utc: `2026-12-25T08:40:28.381793+00:00`
- verdict: **pass**
- claim flags: **ALL FALSE** (`claim_safe=False`, `calibrated=False`, `scientifically_validated=False`, `scientific_validity_green=False`, `product_qualified=False`)

## Gates

| Gate | Result |
|---|---|
| `parity_grid_smooth_le_1e_4` | PASS |
| `parity_synthetic_rec_flags_le_1e_4` | PASS |
| `parity_fixed_pose_energy_le_1e_3` | PASS |
| `parity_fixed_pose_deterministic` | PASS |
| `parity_wrapper_bit_identical` | PASS |
| `parity_search_deterministic` | PASS |
| `parity_zero_torch` | PASS |
| `parity_verdict_pass` | PASS |
| `accuracy_top1_success_non_regression` | PASS |
| `accuracy_median_rmsd_non_regression` | PASS |
| `accuracy_posebusters_chem_valid_30_of_30` | PASS |
| `accuracy_posebusters_zero_regressions` | PASS |
| `accuracy_no_case_failures` | PASS |
| `accuracy_no_failures` | PASS |
| `speed_no_failures` | PASS |
| `speed_speedup_arithmetic_invariant` | PASS |
| `speed_vram_le_12_8_gib` | PASS |
| `speed_completed` | PASS |
| `claim_flags_all_false` | PASS |

## Provenance / Build

- GPU provider library: `/tmp/step9_waveB_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so`
  - sha256 `248ddb4bdc27c35dd7e4679877870d7cd8644bc9f1cd1796f1db20ba3491c7c7`
- fail-closed stub library: `/tmp/step9_waveB_w3_cmake_build/native/libbetelgeuze_hip_ils_provider_stub.so`
  - sha256 `19c05ff9efdc64a63a8eeba44060cae75b55f1ea0414d2d0830afc716fec9161`
- CPU AVX2 native module sha256: `c7f85b7e2275c79da9df816f1c14a1b7403f4acd2fc0faebe96c5a5e3c3edaf9`
- CPU AVX2 wheel sha256: `74abd1156b5a718bb7f8d669783ef329de48ebd2d799a4335dc18e7bdd853452`
- Python provider sha256: `762dfabc0937ac84b796ae6d043aef97e8b58174974779cc04e157d1a52a609f`
- HIP source sha256: `cf97bbd9133511120e89257c71805f8407fcce83ae36e03c4c3616c98f662fd6`
- ROCm 6.0.2-115; hipcc: `HIP version: 6.0.32831-204d35d16`
- device: `AMD Radeon RX 6900 XT` / `gfx1030`
- device libs: ocml.bc `49bb4f7279b0f8ae0b6a9d15093c390c4cf046048806541ca7b5edd46ef52982`, ockl.bc `2f04f03d135619e1ff97b69d0808d705e2d24ea7cd8dbb5f098b76639466ac57`
- RUNPATH/NEEDED: `Dynamic section at offset 0x3daf8 contains 29 entries: |   Tag        Type                         Name/Value |  0x000000000000001d (RUNPATH)            Library runpath: [/opt/rocm-6.0.2/lib:/opt/rocm-6.0.2/lib] |  0x0000000000000001 (NEEDED)             Shared library: [libamdhip64.so.6] |  0x0000000000000001 (NEEDED)             Shared library: [libstdc++.so.6] |  0x0000000000000001 (NEEDED)             Shared library: [libm.so.6] |  0x0000000000000001 (NEEDED)             Shared library: [lib`

## Parity (oracle: Rust f32 grid evaluator)

| Check | Result |
|---|---|
| Grid smooth parity (real 1a30, 240 pts) | max abs ΔE = `5.722e-06` kcal/mol (gate <=1e-4) |
| Synthetic #5A rec_flags bit3 metal/bit4 water (200 pts) | max abs ΔE = `9.537e-07`, flags roundtrip exact = `True` |
| Fixed-pose GPU energy vs Rust f32 oracle (2 states) | max abs ΔE same-state = `3.984e-05`, at GPU-FK coords = `5.150e-05` (gate <=1e-3) |
| Fixed-pose FK max coord diff | `9.094e-07` Å |
| Fixed-pose deterministic repeat | `True` |
| Batch vs single ABI wrapper bit-identical | `True` |
| Search repeated runs bit-identical | `True` |
| Zero-torch provider import/probe | `True` |

## Accuracy (CASF-85 first 30 sorted case_id, flagship e=16/p=32 + CPU exact f64 polish)

| Metric | CPU AVX2 4-thread control | GPU-ILS (ROCm gfx1030) |
|---|---|---|
| Top-1 success (RMSD <= 2.0 Å) | 18/30 (60.0%) | 18/30 (60.0%) |
| Median symmetry-corrected heavy RMSD (Å) | 1.7295 | 1.7243 |
| Mean RMSD (Å) | 3.0108 | 3.1562 |
| PoseBusters 0.3.1 Chem-Valid | 30/30 | 30/30 |
| Success regressions | — | `[]` |
| PoseBusters Chem-Valid regressions | — | `[]` |

Gates: `{'top1_success_non_regression': True, 'median_rmsd_non_regression': True, 'posebusters_chem_valid_30_of_30': True, 'posebusters_zero_regressions': True, 'no_case_failures': True}`

Provider polish note: GPU merge returns up to `candidate_n_polish = min(256, max(n_polish, min(64, 2*n_polish)))` distinct basins per ligand; the provider evaluates the authoritative exact ScorerV2 single-point total_score on those candidates, selects the top `n_polish` deterministically, and runs exact f64 BFGS polish on `n_polish` basins (returned pose count <= n_polish). Prescreen time is included in reported CPU polish time.

## Speed Matrix ( `speedup = cpu_avx2_ms / gpu_e2e_ms`, never inverted )

`gpu_e2e_ms = H2D + hip_grid_build + hip_ils_search_batch + D2H + CPU exact f64 polish`; CPU control = Wave A Optimized-AVX2 x86-64-v3, 4 threads, f32 grid, per-case `NativeReceptorGridCache` (single) or one shared cache (batch); prepare/typing excluded on both arms; tiny kernel warmup excluded; 1 timed sample per workload/case.

### matrix1_single_high_e64_10case

- settings: `{"cluster_rmsd": 1.0, "exhaustiveness": 64, "grid_margin": 3.0, "grid_spacing": 0.3, "master_seed": 7, "mc_bfgs_iters": 30, "mc_steps": 0, "n_polish": 32, "polish_bfgs_iters": 120, "thread_count": 4}`
- aggregate: CPU total `86061.4` ms, GPU E2E total `52941.8` ms, speedup total `1.626x`, median per-case speedup `1.321x`

| Case | n_rot | CPU ms | GPU E2E ms | Speedup | GPU grid ms | GPU search ms | GPU polish ms | CPU ils ms |
|---|---|---|---|---|---|---|---|---|
| 1gpk | 0 | 388.6 | 578.9 | 0.671x | 19.6 | 331.6 | 108.0 | 276.2 |
| 1h23 | 15 | 11084.5 | 7398.9 | 1.498x | 1.3 | 7108.0 | 265.9 | 11033.3 |
| 1a30 | 12 | 7641.4 | 6129.3 | 1.247x | 11.0 | 5826.0 | 245.1 | 7530.3 |
| 3ag9 | 34 | 36684.0 | 21146.9 | 1.735x | 47.1 | 19793.0 | 1270.5 | 36160.1 |
| 3bv9 | 13 | 16757.0 | 7848.9 | 2.135x | 17.3 | 7253.3 | 435.9 | 16572.0 |
| 4cr9 | 0 | 246.7 | 538.6 | 0.458x | 8.8 | 273.9 | 64.7 | 193.2 |
| 4ivd | 4 | 1786.5 | 1709.1 | 1.045x | 13.5 | 1351.2 | 153.8 | 1683.0 |
| 4k18 | 4 | 2328.3 | 1667.7 | 1.396x | 19.7 | 1193.9 | 177.7 | 2182.0 |
| 4m0z | 4 | 1773.2 | 1636.9 | 1.083x | 13.6 | 1312.7 | 185.6 | 1667.8 |
| 3wz8 | 9 | 7371.3 | 4286.6 | 1.720x | 19.6 | 3904.0 | 260.5 | 7213.5 |

- CPU phase totals: grid `872.2` ms, ILS `84511.5` ms, polish `663.6` ms
- GPU phase totals: grid `171.5` ms, search `48347.6` ms, merge `1252.3` ms, H2D `1.1` ms, D2H `0.4` ms, CPU polish `3167.8` ms

### matrix2_flagship_e16_p32_batch

- settings: `{"cluster_rmsd": 1.0, "exhaustiveness": 16, "grid_margin": 3.0, "grid_spacing": 0.3, "master_seed": 7, "mc_bfgs_iters": 30, "mc_steps": 0, "n_polish": 32, "polish_bfgs_iters": 120, "thread_count": 4}`

- **N50** dataset `ESR1_ago` (50 ligands); CPU `27374.5` ms vs GPU E2E `18516.2` ms → speedup **1.478x**
  - per-ligand breakdown: CPU ms/lig `547.49`, GPU E2E ms/lig `370.32`, GPU fixed grid+merge `324.14` ms, GPU search kernel ms/lig `234.61`, GPU CPU-polish ms/lig `129.13`, N_breakeven estimate `1.8295984162023538`
  - GPU breakdown: grid `144.7` ms, H2D `2.72` ms, search `11730.3` ms, merge `179.1` ms, D2H `1.60` ms, host compaction `0.345` ms, CPU polish `6456.7` ms; total workgroups `904`, launches `1`, grid types `17`
  - CPU breakdown: grid `256.2` ms (cache init `212.20`), ILS `25857.9` ms, polish `1233.0` ms, cache hit rate `0.980`
  - Occupancy: `904` WGs / `80` CUs = `11.30` WG/CU total (`11.30`/launch); blockDim=64
  - VRAM (rocm-smi): baseline `1.136` GiB, peak `1.373` GiB, delta `0.238` GiB, gate <=12.8 GiB = `True`

- **N200** dataset `ESR1_ant` (200 ligands); CPU `117961.1` ms vs GPU E2E `67728.1` ms → speedup **1.742x**
  - per-ligand breakdown: CPU ms/lig `589.81`, GPU E2E ms/lig `338.64`, GPU fixed grid+merge `434.52` ms, GPU search kernel ms/lig `215.09`, GPU CPU-polish ms/lig `121.21`, N_breakeven estimate `1.7300187079139546`
  - GPU breakdown: grid `184.9` ms, H2D `10.84` ms, search `43017.8` ms, merge `246.1` ms, D2H `15.57` ms, host compaction `3.526` ms, CPU polish `24241.1` ms; total workgroups `3640`, launches `1`, grid types `17`
  - CPU breakdown: grid `371.9` ms (cache init `308.76`), ILS `113000.9` ms, polish `4475.8` ms, cache hit rate `0.995`
  - Occupancy: `3640` WGs / `80` CUs = `45.50` WG/CU total (`45.50`/launch); blockDim=64
  - VRAM (rocm-smi): baseline `1.348` GiB, peak `1.839` GiB, delta `0.491` GiB, gate <=12.8 GiB = `True`

### matrix3_fast_screening_e4_p8_batch

- settings: `{"cluster_rmsd": 1.0, "exhaustiveness": 4, "grid_margin": 3.0, "grid_spacing": 0.3, "master_seed": 7, "mc_bfgs_iters": 30, "mc_steps": 0, "n_polish": 8, "polish_bfgs_iters": 120, "thread_count": 4}`

- **N50** dataset `ESR1_ago` (50 ligands); CPU `5505.2` ms vs GPU E2E `11692.2` ms → speedup **0.471x**
  - per-ligand breakdown: CPU ms/lig `110.10`, GPU E2E ms/lig `233.84`, GPU fixed grid+merge `142.41` ms, GPU search kernel ms/lig `199.08`, GPU CPU-polish ms/lig `31.88`, N_breakeven estimate `None`
  - GPU breakdown: grid `139.6` ms, H2D `0.86` ms, search `9954.2` ms, merge `2.8` ms, D2H `0.19` ms, host compaction `0.098` ms, CPU polish `1593.8` ms; total workgroups `200`, launches `1`, grid types `17`
  - CPU breakdown: grid `255.7` ms (cache init `211.11`), ILS `4913.2` ms, polish `323.1` ms, cache hit rate `0.980`
  - Occupancy: `200` WGs / `80` CUs = `2.50` WG/CU total (`2.50`/launch); blockDim=64
  - VRAM (rocm-smi): baseline `1.794` GiB, peak `1.819` GiB, delta `0.025` GiB, gate <=12.8 GiB = `True`

- **N200** dataset `ESR1_ant` (200 ligands); CPU `23422.2` ms vs GPU E2E `21316.3` ms → speedup **1.099x**
  - per-ligand breakdown: CPU ms/lig `117.11`, GPU E2E ms/lig `106.58`, GPU fixed grid+merge `90.28` ms, GPU search kernel ms/lig `75.64`, GPU CPU-polish ms/lig `30.43`, N_breakeven estimate `8.574304111893994`
  - GPU breakdown: grid `84.0` ms, H2D `9.93` ms, search `15127.1` ms, merge `5.8` ms, D2H `0.93` ms, host compaction `0.430` ms, CPU polish `6085.2` ms; total workgroups `800`, launches `1`, grid types `17`
  - CPU breakdown: grid `369.0` ms (cache init `305.49`), ILS `21819.7` ms, polish `1178.2` ms, cache hit rate `0.995`
  - Occupancy: `800` WGs / `80` CUs = `10.00` WG/CU total (`10.00`/launch); blockDim=64
  - VRAM (rocm-smi): baseline `1.794` GiB, peak `1.839` GiB, delta `0.045` GiB, gate <=12.8 GiB = `True`

## Limitations (honest report)

- Grid-build target <2 ms is NOT met: measured warm grid build is ~1.3-47 ms across the 10 CASF single-ligand cases (1.3 ms synthetic 1h23 pocket to 47 ms 3ag9), ~10 ms on 1a30 (4 ligand types), and ~140-185 ms for the 17-type ESR1 batch grids (27-48 MB channel grids); the first HIP runtime/kernel load in a fresh process adds ~160 ms cold overhead (excluded from warm timings by warmup). Grid fill is a 64-thread-per-(z,lt) kernel with active receptor scan per row; further coalescing/tiling remains future work.
- Pauli CSR neighbor grid is built host-side once per grid handle and uploaded to VRAM, not constructed by a GPU kernel; f32 3D affinity grid + GPU saturation cap are built by bg_hip_grid_build kernels.
- Search path uses f32 cooperative geometry/BFGS/Hessian in LDS and the exact Rust ils_search.rs FastInternalTable F32 linear interpolation formula; the diagnostic fixed-pose kernel uses f64 geometry + C1 Hermite reconstruction from the same f32 table for exact-oracle fixed-pose parity. Exact f64 CPU rust-native ScorerV2 BFGS polish is authoritative for returned poses.
- Provider prefilters C-ABI candidate basins with an exact single-point ScorerV2 total_score before selecting the requested n_polish BFGS polish set (candidate pool max(n_polish,min(64,2*n_polish))); returned poses <= n_polish and prescreen time is charged to CPU polish time.
- heavy_coords_init is f32 by ADR v3 ABI; FK coordinate rounding (~1e-6 Å) can amplify fixed-pose energy differences on extreme clash conformers with huge intraligand gradients. Documented parity states are near-native/moderate conformations and pass the 1e-3 gate.
- Scorer supports nondirectional hbond, w_elec==0, w_box==1.0 only (fail-closed ValueError otherwise). metal_coordination/keep_binding_waters keywords are accepted; bit3 metal is mapped from Rust typing, bit4 binding-water is preserved as metadata with default-off physics (no Rust water oracle exists in this branch).
- ESR1_ago prepared SDF directory has only 113 SDFs. Matrix N=50 uses first 50 sorted ESR1_ago SDFs; matrix N=200 uses the available local same-receptor ESR1_ant prepared set (200 SDFs) as the documented fallback. fast_screening_e4_p8 is interpreted as exhaustiveness=4, n_polish=8, mc_steps=0 (native auto heuristic).
- Speed matrix uses one timed sample per workload/case after tiny warmup; per-case/case-cohort timing variance is not characterized with repeats=3 due long flagship/e64 budgets. CPU grid build/cache construction and GPU grid build are included in E2E; ligand/receptor typing preparation is excluded on both arms.
- CPU exact polish is implemented via sequential PyO3 calls; it is GIL-bound and is a major bottleneck for N=200 batch (exact_polish_ms reported separately). Single-ligand GPU E2E is slower than CPU AVX2 for rigid/small-work cases (1gpk 0.671x, 4cr9 0.458x) while faster for larger exhaustiveness cases (up to 2.135x; matrix1 aggregate 1.626x). Batch speedups are 1.478x (ESR1_ago N50) and 1.742x (ESR1_ant N200) for flagship, and 0.471x (ESR1_ago N50, GPU slower due low occupancy 2.5 WG/CU and per-walker latency) / 1.099x (ESR1_ant N200) for fast_screening_e4_p8. N_breakeven is estimated from per-ligand slopes and fixed GPU grid overhead where asymptotically favorable; because N=50 and N=200 use different same-receptor datasets, estimates are dataset-specific.
- VRAM sampled via rocm-smi polling (~150 ms) around each batch; peak may under-sample very short workspace allocations (workspace/output device buffers are static-cached in the provider process and remain allocated between calls, so baselines rise across workloads). Peak observed (~1.84 GiB) is reported against the <=12.8 GiB budget; matrix1 single-ligand workspaces are smaller than the N=200 batch workspace.
- No PyTorch import is used anywhere in provider/tests/benchmarks; all claim flags remain False. Sealed tables, README, BENCHMARK_CARD, CHANGELOG and rust_engine_v2 were not modified.

## Claim Flags

```json
{
  "claim_safe": false,
  "calibrated": false,
  "scientifically_validated": false,
  "scientific_validity_green": false,
  "product_qualified": false
}
```

