# Step 10 Wave 10A — Flex-in-ILS, GPU VS Batch Streamer, N=200 Polish Profile

- **claim_safe / calibrated / scientifically_validated**: `False / False / False`
- **git HEAD**: `da5b000be5628084701745d8fca34e1f955544dc` | generated UTC: `2026-12-25T16:02:46Z`
- **early artifacts**: HIP lib `515d54b0706306b8b901be6f387abc9548ee4cb475b7056d463f77eba2f4c7c1`, wheel `e5d7829f77500573e237dd419b8683fbaab87fcb335742cf4a4264c9a514e04d`
- **final artifacts**: `{'built_at_utc': '2026-12-25T16:02:32Z', 'hip_ils_provider_library': {'path': '/tmp/step10_wave10A/w3_cmake_build/native/libbetelgeuze_hip_ils_provider.so', 'sha256': '515d54b0706306b8b901be6f387abc9548ee4cb475b7056d463f77eba2f4c7c1', 'runpath': '/opt/rocm-6.0.2/lib:/opt/rocm-6.0.2/lib', 'ldd_note': 'env -u LD_LIBRARY_PATH resolves /opt/rocm-6.0.2/lib/libamdhip64.so.6', 'unchanged_from_base': True}, 'hip_ils_provider_stub': {'path': '/tmp/step10_wave10A/w3_cmake_build/native/libbetelgeuze_hip_ils_provider_stub.so', 'sha256': '32a132f043352cc19616998403eff6288e8c20536455d73830db4d9530be6f75'}, 'native_wheel': {'path': '/tmp/step10_wave10A/w3_final_wheels/betelgeuze_engine_v2_native-0.2.0rc6-cp310-cp310-manylinux_2_35_x86_64.whl', 'sha256': 'd83f867c14db4983e085fb53955df4e2a22a12e81f03360328a78fb9346d057e', 'site': '/tmp/step10_wave10A/w3_final_site', 'module_so': '/tmp/step10_wave10A/w3_final_site/betelgeuze_engine_v2_native/betelgeuze_engine_v2_native.cpython-310-x86_64-linux-gnu.so', 'module_so_sha256': 'c09d9f0e385dd829244d393f2123cf1e58d1341a03abbfe209b201de66be463f', 'arch': 'x86-64-v3'}, 'streamer_module': {'path': 'betelgeuze_engine_v2/docking/vs_batch_streamer.py', 'sha256': 'eca40606a04c1a616074ab400686f3566133fa4909f878d92c4e8ad982bcfb3f', 'api': 'stream_vs_batch / run_streaming_vs'}, 'provider_python': {'path': 'betelgeuze_engine_v2/docking/hip_ils_provider.py', 'sha256': '841f149f0ddb2b75bcdb79ae10affb69ca19350373e8a5d1cc14d3db0bd01568'}, 'flex_sidechains_python': {'path': 'betelgeuze_engine_v2/docking/flex_sidechains.py', 'sha256': 'c781db8c807cd972d8476780cd864fdcc748ce3d2936361df171dda4aab4db25'}, 'tests': {'new_tests_passed': 9, 'existing_wave_tests': '25 passed, 5 failed only due wiped /tmp/betelgeuze_casf85/manifest.json (pre-existing Wave B/C test fixture dependency)', 'cargo': '37 passed, 0 failed'}}`

## 1. Compact rotamer library (Rust, zero external files)

- library_id `betelgeuze.compact_rotamer_library/1.0.0`, provenance: compact deterministic table constructed from published canonical chi rotamer definitions + 12x12 (30 deg) phi/psi backbone bins; approximate, NOT exact Dunbrack 2010 database
- approximate=`True` exact_dunbrack_2010=`False` bins=`12`×30°, residue_types=`17` excluded=GLY/ALA/PRO, table_sha256=`957dfda8ea7952b931fe50169bf94c3bed4172baf8c799fdb80f37d1efd8007b`

## 2. Flex-in-ILS 10-case A/B (rigid vs Wave C wrapper vs Flex-in-ILS)

### Raw Flex-in-ILS (primary)

| Arm | Top-1 | Top-3 | Top-5 | Top-1 PB | All PB | Top-1 RMSD med / mean (A) | Wall mean (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `rigid` | 0/10 | 0/10 | 0/10 | 9/10 | 45/50 | 7.516 / 7.220 | 8.25 |
| `flex` | 0/10 | 0/10 | 0/10 | 9/10 | 45/50 | 7.573 / 7.217 | 12.92 |
| `flex_ils` | 0/10 | 0/10 | 0/10 | 1/10 | 10/50 | 5.971 / 6.174 | 1.69 |

- Raw geometry invariants max: bond `2.154e-14 A`, angle `1.080e-12 deg`, chirality `2.220e-15 A^3`, |chi| `178.50 deg`.

### Restrained-MMFF cleanup variant

| Arm | Top-1 | Top-3 | Top-5 | Top-1 PB | All PB | Top-1 RMSD med / mean (A) | Wall mean (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `rigid` | 0/10 | 0/10 | 0/10 | 9/10 | 45/50 | 7.516 / 7.220 | 8.25 |
| `flex` | 0/10 | 0/10 | 0/10 | 9/10 | 45/50 | 7.573 / 7.217 | 12.92 |
| `flex_ils` | 0/10 | 0/10 | 0/10 | 8/10 | 28/50 | 7.942 / 7.873 | 1.64 |

- Honest outcome: Flex-in-ILS raw improves paired Top-1 RMSD median from 7.516 A (rigid) / 7.573 A (wrapper) to 5.971 A (mean 7.220/7.217 -> 6.174 A) while preserving geometry invariants at machine precision; Top-1 success remains 0/10 (severe double-rotamer perturbation; no RMSD<=2 A find). External PB Chem-Valid target 10/10 top-1 and 50/50 poses was NOT met by raw Flex-in-ILS (1/10 top-1, 10/50 poses; failures internal_steric_clash/internal_energy plus reconstruction 3bv9 chirality identity artifact); restrained-MMFF cleanup variant raises top-1 PB to 8/10 and 28/50 poses but worsens RMSD (median 7.942) and still misses 10/10 & 50/50. Reported honestly; default pipeline remains flex-off; hip_ils+flex stays fail-closed.

## 3. Default-off bit-exact gate (1gpk / 1h23 / 3ag9)

- pass_bit_exact=`True`; max|delta score|=`0.0`, max|delta grad|=`0.0`, max|delta ILS score|=`0.0` vs base `da5b000be` early wheel/site.

## 4. GPU VS batch streamer (10,000 cases, checkpoint/resume)

- Full uninterrupted: completed=`True`, wall `209.62 s`, batch exec `57310.4 ms`, batches=`40`, eff batch=`256`, evals=`1280000`, max WG=`256`, max VRAM `0.948 GiB`, results_sha256=`c43ab055a639ff87a98f6bbcfbf1ec749fea85f3b32a18d90e82e1fbe9e8b327`
- Partial run: completed `2560/10000` in `52.96 s`; torn checkpoint line appended; resumed wall `150.62 s`; resume hash==full `True`; output bytes equal `True`; second resume wall `0.370 s` recomputed nothing.

API: `stream_vs_batch(cases, *, batch_size=128, exhaustiveness=4, mc_steps=0, n_polish=8, cluster_rmsd=1.0, master_seed=7, grid_spacing=0.30, grid_margin=3.0, grid_precision="f32", thread_count=4, checkpoint_path=None, resume=True, max_workgroups_per_wave=4096, vram_cap_gib=12.8, vram_probe_hook=None, progress_callback=None, result_callback=None, output_jsonl=None, max_new_batches=None, store_top_k=1)` plus alias `run_streaming_vs`.

## 5. N=200 exact polish phase profile & optimization PoC

- Wave C N=200 polish baseline `4843.0 ms`; optimized reconstructed N=200 profile: `{"exact_eval_phases": {"fk_ms_per_eval": 0.0002478049999999999, "fk_total_ms": 0.04956099999999999, "n_candidates": 64, "project_ms_per_eval": 0.00010666999999999975, "project_total_ms": 0.02133399999999995, "sample_energy": -8.724045783189858, "samples": 200, "scorer_ms_per_eval": 0.07082439499999993, "scorer_total_ms": 14.164878999999985, "total_ms_per_eval": 0.07117886999999992}, "n_ligands": 200, "native_call_ms": 4641.9528549999995, "native_diag": {"bfgs_evals_sum": 328794, "bfgs_ms": 4434.8747570000005, "bfgs_tasks": 6400, "n_ligands": 200, "output_build_ms": 20.648952, "parse_ms": 4.80985, "prescreen_evals": 12800, "prescreen_ms": 173.913377, "select_ms": 5.089311, "sort_ms": 0.216349, "thread_count": 4, "total_native_ms": 4639.552596}, "payload_build_ms": 19.212497999888, "provider_total_ms": 4675.516182000138, "python_tail_ms": 14.350829000250087}`
- Wave C N=200 polish 4.843 s -> optimized 4.676 s on reconstructed N=200 (-3.5%; different dataset documented); reconstructed same-dataset pre-optimization baseline not separately measured due GPU slot budget (honest limitation). Phase profile: scorer eval 99.5% of exact eval, FK/projection <0.5%, BFGS 95.6% of native, prescreen 3.7%, payload marshal 19.2 ms, output build 20.6 ms; 328,794 BFGS exact evals across 6,400 basins (~51.4/basin).
- Wave 10B roadmap: exact f64 ScorerV2 eval is 99.5% of exact phase (0.0708 ms/eval): vectorize/fuse scorer pair loop (AVX2 f64) and reuse pair lists/neighbor topology in scorer_v2 (w1 ownership; not edited in Wave 10A); reduce BFGS exact eval count via stronger initial Hessian/quasi-Newton reuse across 32 basins and stricter line-search acceptance without changing converged topology (exact parity tests required); optional prescreen pruning by grid energy + exact rerank top subset (current prescreen 174 ms/3.7%; only ~170 ms upside, must preserve accuracy); overlap GPU search of next batch with CPU polish of current batch for E2E N=200 (streamer batching/async pipeline) to move toward 10x vs CPU AVX2 (current clean 7.21x: 11.29 s search + 4.84 s polish)

## 6. Honest limitations

- Flex-in-ILS A/B uses reconstructed Wave C 10-case perturbations on locally reconstructed CASF receptor/init SDFs (exact flex residue keys/perturbations match Wave C evidence); 3bv9 crystal PDBbind coords carry an InChI stereo mismatch vs SMILES/init (PDB 3BV9 CAVEAT), handled explicitly in audit notes.
- Flex-in-ILS Top-1 success remains 0/10 on severe double-rotamer perturbations; RMSD improved substantially (median 7.516->5.971 A raw) but the strict PB Chem-Valid 10/10 top-1 and 50/50 all-pose target was NOT met (raw 10/50; restrained-MMFF cleanup 28/50, top1 8/10) - reported honestly, no claim promotion.
- Streamer 10,000-case GPU test uses 10,000 unique case_ids over one documented real CASF 3zdg receptor/ligand complex repeated for index/checkpoint/resume/GPU-scale purposes (not a 10k-unique-chemistry library benchmark); w1 LIT-PCBA uses its own prepared cases and same API.
- N=200 polish baseline Wave C 4.843 s was measured on the original ESR1_ant batch (wiped /tmp); optimized 4.676 s and phase breakdown are on the reconstructed real LIT-PCBA ESR1_ago/1a30 alternative; same-dataset pre-optimization run was not separately measured.
- All claim flags False; no scientific validation or product qualification claimed.

## 7. Verification

- `new_tests`: tests/unit/test_step10_waveA_w3_{rotamer_flex,default_off,streamer}.py: 9 passed including real GPU streamer resume test
- `existing_wave_tests`: 25 passed, 5 failed solely because pre-existing tests hardcode wiped /tmp/betelgeuze_casf85/manifest.json (FileNotFoundError; unrelated to Wave 10A)
- `cargo`: CARGO_TARGET_DIR=/tmp/step10_wave10A/w3_cargo_test cargo test --manifest-path rust_engine_v2/Cargo.toml --release --offline --no-default-features: 37 passed, 0 failed
- `ruff`: ~/.local/bin/ruff check new/modified Python: All checks passed
- `git_diff_check`: clean
- `gpu_slot1_marker`: /tmp/step10_wave10A/gpu_slot1_done touched after all w3 GPU work
- `final_artifacts_json`: /tmp/step10_wave10A/w3_final_artifacts.json; updated /tmp/step10_wave10A/w3_artifacts.json
