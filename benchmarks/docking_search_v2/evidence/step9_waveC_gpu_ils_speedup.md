# Step 9 Wave C GPU-resident ILS evidence (ROCm gfx1030)

- verdict: `pass`
- claim_safe/calibrated/scientifically_validated/scientific_validity_green/product_qualified: `False` / `False` / `False` / `False` / `False`
- library sha256: `982efc02069fae25d0b860d22925538ef4500a47c0ef769abac01622323e0f79`
- native module sha256: `493ee4028da0117d76fdcd1186e377309fced2d665db29be121dc02e2bce61f9`

## Gates

- `parity_grid_smooth_le_1e_4`: `True`
- `parity_synthetic_rec_flags_le_1e_4`: `True`
- `parity_fixed_pose_energy_le_1e_3`: `True`
- `parity_fixed_pose_deterministic`: `True`
- `parity_wrapper_bit_identical`: `True`
- `parity_search_deterministic`: `True`
- `parity_zero_torch`: `True`
- `parity_packed_search_deterministic`: `True`
- `parity_parallel_polish_deterministic`: `True`
- `accuracy_top1_success_non_regression`: `True`
- `accuracy_median_rmsd_non_regression`: `True`
- `accuracy_posebusters_chem_valid_30_of_30`: `True`
- `accuracy_posebusters_zero_regressions`: `True`
- `accuracy_no_case_failures`: `True`
- `accuracy_no_failures`: `True`
- `speed_no_failures`: `True`
- `speed_speedup_arithmetic_invariant`: `True`
- `speed_vram_le_12_8_gib`: `True`
- `speed_completed`: `True`
- `claim_flags_all_false`: `True`

## Parity

- grid smooth 1a30 max |dE| = 5.722e-06 kcal/mol (<=1e-4)
- synthetic rec_flags bit3/bit4 max |dE| = 9.537e-07, roundtrip exact=True
- fixed pose max |dE| same-state=3.984e-05, at GPU FK coords=5.150e-05, FK coord diff=9.094e-07 A
- wrapper bit-identical=True, repeat bit-identical=True
- Wave C packed search repeat bit-identical=True, parallel polish repeat bit-identical=True

## Accuracy (CASF-85 deterministic first 30 sorted case_id, flagship e16/p32)

- CPU AVX2: 18/30 Top-1 success, median RMSD 1.7295 A, PoseBusters Chem-Valid 30/30
- GPU-ILS: 18/30 Top-1 success, median RMSD 1.7243 A, PoseBusters Chem-Valid 30/30

## Speed matrix (speedup = cpu_avx2_ms / gpu_e2e_ms; never inverted)

### matrix1
- aggregate: `{'cpu_avx2_ms_total': 85563.38143101311, 'gpu_e2e_ms_total': 50269.62069747283, 'speedup_total_cpu_over_gpu': 1.702089258758115, 'median_case_speedup': 1.3916016428762061, 'cpu_grid_build_ms_total': 860.5847449999999, 'cpu_ils_ms_total': 83998.432384, 'cpu_polish_ms_total': 690.027062, 'gpu_grid_build_ms_total': 172.74935948848724, 'gpu_search_kernel_ms_total': 48107.49337768555, 'gpu_merge_ms_total': 1253.7719402313232, 'gpu_h2d_ms_total': 1.1523769944906235, 'gpu_d2h_ms_total': 0.38417403399944305, 'gpu_cpu_polish_ms_total': 733.0728689848911, 'gpu_total_workgroups_total': 640, 'gpu_launch_count_total': 10}`
  - 1gpk: cpu=386.70775599894114 ms gpu=494.527164662024 ms speedup=0.7819747500892693
  - 1h23: cpu=11032.132360007381 ms gpu=7153.99943798536 ms speedup=1.5420929866768545
  - 1a30: cpu=7610.245900999871 ms gpu=5913.9640509443125 ms speedup=1.2868265406152926
  - 3ag9: cpu=36574.0867429995 ms gpu=20138.584228212596 ms speedup=1.8161200573256802
  - 3bv9: cpu=16591.624288004823 ms gpu=7422.764294745168 ms speedup=2.2352352343655326
  - 4cr9: cpu=240.8519970049383 ms gpu=487.4771321619628 ms speedup=0.4940785548990962
  - 4ivd: cpu=1804.1092330095125 ms gpu=1595.7012668943498 ms speedup=1.1306058787060933
  - 4k18: cpu=2303.9159900072264 ms gpu=1539.6630544376094 ms speedup=1.49637674513712
  - 4m0z: cpu=1759.218825987773 ms gpu=1490.7631333388854 ms speedup=1.1800793745466613
  - 3wz8: cpu=7260.488336993149 ms gpu=4032.1769340905594 ms speedup=1.8006373370197162

### matrix2_flagship_e16_p32_batch
- N50: cpu=27382.66 ms, gpu_e2e=26419.16 ms, speedup=1.0365x; grid=42.51 ms, search=24843.41 ms, polish=1348.42 ms, merge=179.66 ms, workgroups=904, pack_factor=4, packed_blocks=226, launch_blocks=226, evals=35149400
  - occupancy: CU=80, walkers/CU=11.3, pack_factor=4, launch_blocks=226
  - VRAM: delta=0.07425308227539062 GiB, peak=1.3050384521484375 GiB, gate=True
- N200: cpu=117967.78 ms, gpu_e2e=79225.41 ms, speedup=1.4890x; grid=139.91 ms, search=73783.77 ms, polish=5016.62 ms, merge=247.10 ms, workgroups=3640, pack_factor=4, packed_blocks=910, launch_blocks=910, evals=153684114
  - occupancy: CU=80, walkers/CU=45.5, pack_factor=4, launch_blocks=910
  - VRAM: delta=0.25395965576171875 GiB, peak=1.5296897888183594 GiB, gate=True

### matrix3_fast_screening_e4_p8_batch
- N50: cpu=5505.31 ms, gpu_e2e=10188.15 ms, speedup=0.5404x; grid=51.42 ms, search=9799.10 ms, polish=331.07 ms, merge=2.75 ms, workgroups=200, pack_factor=1, packed_blocks=0, launch_blocks=200, evals=6933962
  - occupancy: CU=80, walkers/CU=2.5, pack_factor=1, launch_blocks=200
  - VRAM: delta=0.025360107421875 GiB, peak=1.5101280212402344 GiB, gate=True
- N200: cpu=23356.44 ms, gpu_e2e=28892.18 ms, speedup=0.8084x; grid=159.47 ms, search=27463.54 ms, polish=1249.04 ms, merge=5.61 ms, workgroups=800, pack_factor=4, packed_blocks=200, launch_blocks=200, evals=30308752
  - occupancy: CU=80, walkers/CU=10.0, pack_factor=4, launch_blocks=200
  - VRAM: delta=0.044956207275390625 GiB, peak=1.529693603515625 GiB, gate=True

## Wave B vs Wave C comparison

- Wave B matrix2_N50: `{'cpu_avx2_ms': 27374.503528000787, 'gpu_e2e_ms': 18516.164616816444, 'speedup_cpu_over_gpu': 1.4784111123714665, 'gpu_grid_build_ms': 144.71189880371094, 'gpu_search_kernel_ms': 11730.2509765625, 'gpu_cpu_polish_ms': 6456.6677560069365, 'gpu_merge_ms': 179.0873260498047, 'total_mc_evals': 35149400, 'total_workgroups': 904}`
- Wave B matrix2_N200: `{'cpu_avx2_ms': 117961.14999400743, 'gpu_e2e_ms': 67728.10737763136, 'speedup_cpu_over_gpu': 1.7416867909255442, 'gpu_grid_build_ms': 184.86553955078125, 'gpu_search_kernel_ms': 43017.78515625, 'gpu_cpu_polish_ms': 24241.09004708589, 'gpu_merge_ms': 246.12864685058594, 'total_mc_evals': 153684114, 'total_workgroups': 3640}`
- Wave B matrix3_N50: `{'cpu_avx2_ms': 5505.170447999262, 'gpu_e2e_ms': 11692.181308521423, 'speedup_cpu_over_gpu': 0.4708420356077628, 'gpu_grid_build_ms': 139.55126953125, 'gpu_search_kernel_ms': 9954.2490234375, 'gpu_cpu_polish_ms': 1593.7574900017353, 'gpu_merge_ms': 2.759437084197998, 'total_mc_evals': 6933962, 'total_workgroups': 200}`
- Wave B matrix3_N200: `{'cpu_avx2_ms': 23422.20194399124, 'gpu_e2e_ms': 21316.300099405926, 'speedup_cpu_over_gpu': 1.098793028563339, 'gpu_grid_build_ms': 84.04781341552734, 'gpu_search_kernel_ms': 15127.099609375, 'gpu_cpu_polish_ms': 6085.215269980836, 'gpu_merge_ms': 5.8051958084106445, 'total_mc_evals': 30308752, 'total_workgroups': 800}`
- Wave C matrix2_N50: cpu=27382.66 ms gpu_e2e=26419.16 ms speedup=1.0365x grid=42.51 ms search=24843.41 ms polish=1348.42 ms
- Wave C matrix2_N200: cpu=117967.78 ms gpu_e2e=79225.41 ms speedup=1.4890x grid=139.91 ms search=73783.77 ms polish=5016.62 ms

## Honest limitations / target status

- Search-kernel target (43.0 s -> 8-12 s at N=200) is NOT met: the Wave C 4x16-lane sub-warp packed kernel is enabled only for large batches (>=256 walkers); measured search is N=50 24.84 s vs Wave B 11.73 s and N=200 73.78 s vs Wave B 43.02 s. Packed occupancy is 2 packed blocks/CU = 8 walkers/CU (vs 6 single-walker blocks/CU), but 16-lane per-walker work, register/shared footprint (199 VGPR/thread, ~22.8 KB packed LDS/block) and cross-walker divergence in a wavefront outweigh 4x leader SIMD; single-ligand/64-walker cases use the 1-walker-per-WG fallback and preserve Wave B speed (matrix1 48.11 s vs 48.35 s). The packed kernel is deterministic and bit-reproducible; target missed honestly.
- Grid-build target (185 ms -> <=15 ms) is NOT met after restoring exact double-precision dzy2 parity: measured warm 17-type ESR1 grid build is ~42.5 ms in the flagship N=50 run and ~31.8 ms isolated (~4-6x faster than Wave B 184.9 ms, exact Wave B/Rust f32 parity max |dE| 5.72e-6); cold first-call (kernel/runtime load) is ~140 ms in the N=200 run. An f32-bounds variant reached 8.2 ms but changed search trajectories enough to lose one CASF Top-1 case (3bv9, RMSD 2.071 vs 1.947 A), so exact-parity double dzy2 was retained.
- Polish target (24.2 s -> <=4 s at N=200) is narrowly missed: native single-call parallel exact polish measured 5.02 s at N=200 (~4.8x faster than Wave B 24.24 s) and 1.35 s at N=50 (vs 6.46 s); fast screening N=200 polish 1.25 s (vs Wave B 6.09 s), N=50 0.33 s (vs Wave B 1.59 s). The remaining gap is exact ScorerV2 BFGS cost on 4 threads; no approximation was added. Per-ligand exact_polish_ms is the amortized mean share of the single parallel batch wall time so summing per-ligand values equals total_cpu_polish_ms.
- N=50 uses first 50 sorted ESR1_ago SDFs (prepared set has 113); N=200 uses same-receptor local ESR1_ant (200 SDFs) fallback. Fast_screening_e4_p8 uses exhaustiveness=4, n_polish=8, mc_steps=0 native auto heuristic; GPU is still slower than CPU at N=50 for fast screening.
- VRAM sampled via rocm-smi polling (~150 ms); static workspace/output caches persist between calls in the provider process; peak observed below the 12.8 GiB budget.
- Provider rejects metal_coordination, keep_binding_waters, and flex_residues fail-closed (hip_ils_unsupported_physics); probe advertises flex_residues_supported=False. Viewer physics metadata visualization is metadata/overlay-badge/toggle driven with graceful absence; no claim of validated physics.
- Rust changes compile against base 879a198a0 using existing pub(crate) scorer APIs only; no scorer_v2/affinity_grid edits. cargo test --release --offline --no-default-features: 35 passed, 0 failed (extension-module test build requires --no-default-features to link libpython).

## Build / commands

- library: `/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so` sha256 `982efc02069fae25d0b860d22925538ef4500a47c0ef769abac01622323e0f79`
- stub: `/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider_stub.so` sha256 `32a132f043352cc19616998403eff6288e8c20536455d73830db4d9530be6f75`
- readelf/ldd: see JSON `build` section (RUNPATH `/opt/rocm-6.0.2/lib`; env -u LD_LIBRARY_PATH resolves libamdhip64.so.6).
- `env -u LD_LIBRARY_PATH ROCM_PATH=/opt/rocm-6.0.2 cmake -S . -B /tmp/step9_waveC_w3_cmake_build -DCMAKE_BUILD_TYPE=Release -DBG_ENABLE_HIP=OFF -DBG_ENABLE_HIP_SAFE=ON -DBG_HIP_SAFE_ARCHITECTURES=gfx1030 -DBG_HIP_DEVICE_LIB_PATH=/tmp/rocm-device-libs-6.0.2/extracted/opt/rocm-6.0.2/lib/llvm/lib/clang/17.0.0/lib/amdgcn/bitcode`
- `env -u LD_LIBRARY_PATH cmake --build /tmp/step9_waveC_w3_cmake_build --target betelgeuze_hip_ils_provider_build betelgeuze_hip_ils_provider_stub -j 8`
- `bash scripts/build_native_wheel.sh --out-dir /tmp/step9_waveC_w3_wheels --arch x86-64-v3 --interpreter python3`
- `BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so PYTHONPATH=/tmp/step9_waveC_w3_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveC_gpu_ils_parity.py --out /tmp/step9_waveC_parity.json`
- `BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so PYTHONPATH=/tmp/step9_waveC_w3_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveC_gpu_ils_accuracy.py --out /tmp/step9_waveC_accuracy_final.json --workers 4`
- `BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so PYTHONPATH=/tmp/step9_waveC_w3_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveC_gpu_ils_benchmark.py --out /tmp/step9_waveC_speed.json`
