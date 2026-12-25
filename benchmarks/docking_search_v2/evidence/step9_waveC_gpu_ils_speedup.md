# Step 9 Wave C GPU-resident ILS evidence (ROCm gfx1030)

- verdict: `pass`
- claim_safe/calibrated/scientifically_validated/scientific_validity_green/product_qualified: `False` / `False` / `False` / `False` / `False`
- library sha256: `515d54b0706306b8b901be6f387abc9548ee4cb475b7056d463f77eba2f4c7c1`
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
- aggregate: `{'cpu_avx2_ms_total': 85877.50671201502, 'gpu_e2e_ms_total': 23356.12223720213, 'speedup_total_cpu_over_gpu': 3.6768734912350944, 'median_case_speedup': 2.659360282986652, 'cpu_grid_build_ms_total': 827.705294, 'cpu_ils_ms_total': 84321.635527, 'cpu_polish_ms_total': 713.966, 'gpu_grid_build_ms_total': 46.96681821346283, 'gpu_search_kernel_ms_total': 21334.30191040039, 'gpu_merge_ms_total': 1250.757734298706, 'gpu_h2d_ms_total': 0.8471739739179611, 'gpu_d2h_ms_total': 0.37543298304080963, 'gpu_cpu_polish_ms_total': 721.8868430063594, 'gpu_total_workgroups_total': 640, 'gpu_launch_count_total': 10}`
  - 1gpk: cpu=388.65147800242994 ms gpu=292.2298268037848 ms speedup=1.3299514366936493
  - 1h23: cpu=11149.997362008435 ms gpu=3270.137153033633 ms speedup=3.409642115978173
  - 1a30: cpu=7598.0389549949905 ms gpu=2685.9334357475163 ms speedup=2.8288262299696183
  - 3ag9: cpu=36819.30285700946 ms gpu=8602.58778992435 ms speedup=4.2800264009085165
  - 3bv9: cpu=16528.103695003665 ms gpu=3520.3130740398774 ms speedup=4.695066418066099
  - 4cr9: cpu=246.19444999552798 ms gpu=327.82176488789264 ms speedup=0.7510009290558262
  - 4ivd: cpu=1810.5697709979722 ms gpu=898.6150450559799 ms speedup=2.014844711269197
  - 4k18: cpu=2286.626981003792 ms gpu=918.3630598051241 ms speedup=2.4898943360036854
  - 4m0z: cpu=1789.4724979996681 ms gpu=820.2140948990127 ms speedup=2.181713907537755
  - 3wz8: cpu=7260.548664999078 ms gpu=2019.906993004959 ms speedup=3.594496523920521

### matrix2_flagship_e16_p32_batch
- N50: cpu=27409.08 ms, gpu_e2e=4459.56 ms, speedup=6.1461x; grid=11.05 ms, search=3036.12 ms, polish=1330.62 ms, merge=77.01 ms, workgroups=904, pack_factor=1, packed_blocks=0, launch_blocks=904, evals=35149400
  - occupancy: CU=80, walkers/CU=11.3, pack_factor=1, launch_blocks=904
  - VRAM: delta=0.02685546875 GiB, peak=1.4225082397460938 GiB, gate=True
- N200: cpu=117725.26 ms, gpu_e2e=16328.28 ms, speedup=7.2099x; grid=16.29 ms, search=11292.28 ms, polish=4842.60 ms, merge=141.50 ms, workgroups=3640, pack_factor=1, packed_blocks=0, launch_blocks=3640, evals=153684114
  - occupancy: CU=80, walkers/CU=45.5, pack_factor=1, launch_blocks=3640
  - VRAM: delta=0.07433319091796875 GiB, peak=1.8392257690429688 GiB, gate=True

### matrix3_fast_screening_e4_p8_batch
- N50: cpu=5458.49 ms, gpu_e2e=2719.98 ms, speedup=2.0068x; grid=11.13 ms, search=2369.59 ms, polish=334.74 ms, merge=2.64 ms, workgroups=200, pack_factor=1, packed_blocks=0, launch_blocks=200, evals=6933962
  - occupancy: CU=80, walkers/CU=2.5, pack_factor=1, launch_blocks=200
  - VRAM: delta=0.025390625 GiB, peak=1.7903251647949219 GiB, gate=True
- N200: cpu=23292.26 ms, gpu_e2e=5436.31 ms, speedup=4.2846x; grid=15.93 ms, search=4001.68 ms, polish=1399.58 ms, merge=5.73 ms, workgroups=800, pack_factor=1, packed_blocks=0, launch_blocks=800, evals=30308752
  - occupancy: CU=80, walkers/CU=10.0, pack_factor=1, launch_blocks=800
  - VRAM: delta=0.044921875 GiB, peak=1.8098640441894531 GiB, gate=True

## Wave B vs Wave C comparison (1:1)

### Single high-e64 10-case cohort
- Wave B: cpu_total=86061.40367801709 ms, gpu_e2e_total=52941.78826825216 ms, speedup=1.6255855061402584x, median=1.3213999031191324x, search_total=48347.61392211914 ms, polish_total=3167.7835959853837 ms
- Wave C: cpu_total=85877.50671201502 ms, gpu_e2e_total=23356.12223720213 ms, speedup=3.6768734912350944x, median=2.659360282986652x, search_total=21334.30191040039 ms, polish_total=721.8868430063594 ms

### Flagship e16/p32 batch
- N50 Wave B: cpu=27374.503528000787 ms gpu=18516.164616816444 ms speedup=1.4784111123714665x grid=144.71189880371094 ms search=11730.2509765625 ms polish=6456.6677560069365 ms
- N50 Wave C clean: cpu=27409.08398600004 ms gpu=4459.55554156634 ms speedup=6.146147016339903x grid=11.048901557922363 ms search=3036.122314453125 ms polish=1330.6243490078487 ms merge=77.00736236572266 ms pack_factor=1 workgroups=904
- N50 Wave C monitor-on protocol reference (summary): cpu=27491.77 ms gpu=6927.34 ms speedup=3.9686x
- N200 Wave B: cpu=117961.14999400743 ms gpu=67728.10737763136 ms speedup=1.7416867909255442x grid=184.86553955078125 ms search=43017.78515625 ms polish=24241.09004708589 ms
- N200 Wave C clean: cpu=117725.25522299111 ms gpu=16328.276878258097 ms speedup=7.209900720127307x grid=16.291126251220703 ms search=11292.283203125 ms polish=4842.59602399834 ms merge=141.50418090820312 ms pack_factor=1 workgroups=3640
- N200 Wave C monitor-on protocol reference (summary): cpu=117649.65 ms gpu=26833.45 ms speedup=4.3844x

### Fast screening e4/p8 batch
- N50 Wave B: cpu=5505.170447999262 ms gpu=11692.181308521423 ms speedup=0.4708420356077628x grid=139.55126953125 ms search=9954.2490234375 ms polish=1593.7574900017353 ms
- N50 Wave C clean: cpu=5458.487251002225 ms gpu=2719.9792416103883 ms speedup=2.006812098966784x grid=11.132233619689941 ms search=2369.587158203125 ms polish=334.7416509932373 ms merge=2.642167091369629 ms pack_factor=1 workgroups=200
- N50 Wave C monitor-on protocol reference (summary): cpu=5503.48 ms gpu=4877.89 ms speedup=1.1282x
- N200 Wave B: cpu=23422.20194399124 ms gpu=21316.300099405926 ms speedup=1.098793028563339x grid=84.04781341552734 ms search=15127.099609375 ms polish=6085.215269980836 ms
- N200 Wave C clean: cpu=23292.25785699964 ms gpu=5436.309517385205 ms speedup=4.2845716901349125x grid=15.933292388916016 ms search=4001.677978515625 ms polish=1399.5794490037952 ms merge=5.726696014404297 ms pack_factor=1 workgroups=800
- N200 Wave C monitor-on protocol reference (summary): cpu=23203.69 ms gpu=8482.69 ms speedup=2.7354x


## Follow-up optimizations (Wave C performance pass)

- `packed_subwarp_disabled`: True
- `pack_factor`: 1
- `grid_fill`: multi-ligand-type register-tiled (8 lt/chunk) fill kernel; exact double dz/dy/dzy2 + f32 table math; inverse host neighbor build
- `pauli`: fine-cell (1.5 A) conservative neighbor CSR radius 3.2 A, float4 contiguous, unrolled x4, fallback old grid for large r_core
- `search_metadata`: shared node/level/atom-node/projection metadata; packed incidence entries; parallel FK heavy atoms; per-node projection with fused torque; parallel BFGS rows with fewer barriers; unrolled reductions
- `polish`: single-call GIL-released Rayon batch exact f64 prescreen+BFGS, min_len=1, provider fast path

## Honest limitations / target status

- Search-kernel target (43.0 s -> 8-12 s at N=200) status: clean (no rocm-smi polling) Wave C N=200 search 11292.28 ms (<=12 s target met) and N=50 3036.12 ms. Same-protocol (rocm-smi polling active during timing, matching Wave B evidence) Wave C N=200 total speedup 4.3844x vs Wave B 1.7416867909255442x; N=50 3.9686x vs Wave B 1.4784111123714665x. The slow 4x16-lane packed kernel is disabled (pack_factor=1, one 64-lane walker per WG); single-ligand/high-e64 uses the same fallback. Optimizations: fine-cell Pauli neighbor CSR (cell 1.5 A, radius 3.2 A, float4, unrolled), shared ligand/node/level metadata and packed incidence, parallel FK heavy-atom transforms and per-node projection with fused torques, parallel BFGS row updates with reduced barriers, unrolled incidence/Pauli/energy reductions, multi-ligand-type register-tiled grid fill, inverse host neighbor build, and Rayon min_len=1. Target is reported honestly based on the measured values above.
- Grid-build target (185 ms -> <=15 ms) status: clean warm Wave C flagship grid_build_ms N50=11.05 ms (<=15 ms met), N200=16.29 ms (N200 slightly above 15 ms; larger 17-type 90x74x105 grid; first-call cold runtime/kernel load excluded by benchmark warmup). Grid parity restored exactly (1a30 max|dE| 5.72e-6; synthetic rec_flags bit3/bit4 parity + exact roundtrip).
- Parallel exact polish: Wave C N200=4842.60 ms vs Wave B 24241.09 ms; N50=1330.62 ms vs Wave B 6456.67 ms; fast N200=1399.58 ms vs Wave B 6085.22 ms. Single-call GIL-released Rust Rayon batch exact f64 ScorerV2 prescreen+BFGS with min_len=1 and reduced Python post-processing; if still above the 4 s target, the remaining cost is exact ScorerV2/FK evaluation on 4 threads and is reported honestly without approximation.
- fast_screening_e4_p8 uses exhaustiveness=4, n_polish=8, mc_steps=0 native auto heuristic; Wave C N=50 speedup 2.006812098966784 vs Wave B 0.4708420356077628; N=200 speedup 4.2845716901349125 vs Wave B 1.098793028563339. N=50 uses first 50 sorted ESR1_ago SDFs (prepared set has 113); N=200 uses same-receptor local ESR1_ant (200 SDFs) fallback.
- rocm-smi polling inside timed sections slows ROCm kernels by ~1.7x (measured: direct N=50 search 3.07 s vs 5.28 s with VramMonitor polling); primary Wave C speed matrix uses clean timings and a separate VRAM probe call, while the monitor-on Wave C reference is included for 1:1 comparison against the Wave B evidence (which used VramMonitor during timed GPU calls). Wave B clean timings were not re-measured; do not compare clean Wave C against monitor-on Wave B as if same protocol.
- VRAM sampled via rocm-smi polling (~150 ms); static workspace/output caches persist between calls in the provider process; peak observed below the 12.8 GiB budget.
- Provider rejects metal_coordination, keep_binding_waters, and flex_residues fail-closed (hip_ils_unsupported_physics); probe advertises flex_residues_supported=False. Viewer physics metadata visualization is badge/panel/PDB parsing driven with graceful absence; no claim of validated physics.
- Rust changes compile against merged main using existing pub(crate) scorer APIs only; no scorer_v2/affinity_grid/flex_sidechains edits. cargo test --release --offline --no-default-features: 35 passed, 0 failed.

## Build / commands

- library: `/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so` sha256 `515d54b0706306b8b901be6f387abc9548ee4cb475b7056d463f77eba2f4c7c1`
- stub: `/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider_stub.so` sha256 `32a132f043352cc19616998403eff6288e8c20536455d73830db4d9530be6f75`
- readelf/ldd: see JSON `build` section (RUNPATH `/opt/rocm-6.0.2/lib`; env -u LD_LIBRARY_PATH resolves libamdhip64.so.6).
- `env -u LD_LIBRARY_PATH ROCM_PATH=/opt/rocm-6.0.2 cmake -S . -B /tmp/step9_waveC_w3_cmake_build -DCMAKE_BUILD_TYPE=Release -DBG_ENABLE_HIP=OFF -DBG_ENABLE_HIP_SAFE=ON -DBG_HIP_SAFE_ARCHITECTURES=gfx1030 -DBG_HIP_DEVICE_LIB_PATH=/tmp/rocm-device-libs-6.0.2/extracted/opt/rocm-6.0.2/lib/llvm/lib/clang/17.0.0/lib/amdgcn/bitcode`
- `env -u LD_LIBRARY_PATH cmake --build /tmp/step9_waveC_w3_cmake_build --target betelgeuze_hip_ils_provider_build betelgeuze_hip_ils_provider_stub -j 8`
- `bash scripts/build_native_wheel.sh --out-dir /tmp/step9_waveC_w3_wheels --arch x86-64-v3 --interpreter python3`
- `BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so PYTHONPATH=/tmp/step9_waveC_w3_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveC_gpu_ils_parity.py --out /tmp/step9_waveC_parity.json`
- `BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so PYTHONPATH=/tmp/step9_waveC_w3_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveC_gpu_ils_accuracy.py --out /tmp/step9_waveC_accuracy_final.json --workers 4`
- `BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=/tmp/step9_waveC_w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so PYTHONPATH=/tmp/step9_waveC_w3_site_avx2:$PWD python3 benchmarks/docking_search_v2/wave9_waveC_gpu_ils_benchmark.py --out /tmp/step9_waveC_speed.json`
