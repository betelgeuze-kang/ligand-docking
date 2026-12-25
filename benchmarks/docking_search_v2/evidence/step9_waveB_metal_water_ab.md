# Step 9 Wave B — Metal Coordination & Binding-Water Flagship A/B (CASF-85)

- **claim_safe / calibrated / scientifically_validated**: `False / False / False`
- **protocol**: `step9-waveB-metal-coordination-and-binding-water-flagship-e16-p32-ab/1.0.0` | budget: `frozen_flagship_e16_p32_thread4`
- **git HEAD**: `caacfdd20a7c044748a8c0fd36124663d6de80b3` | generated UTC: `2026-12-25T07:58:50Z`
- **inputs**: selected `33`, completed `33`, failures `0`
- **native**: `/tmp/step9_waveB_w1_site_portable/betelgeuze_engine_v2_native/__init__.py` sha256 `7e345a1326b64143095230f13512fc18d1a3f0c76449360a69e8afc6e099c2a9` build `{"arch_profile": "portable", "avx2": "false", "backend_id": "rust_cpu_required", "backend_version": "0.2.0-rc.6", "build_debug": "false", "build_flags": "profile=release,opt-level=3,debug=false,release-profile=unattested,rustflags-sha256=e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", "build_opt_level": "3", "build_panic": "unattested", "build_profile": "release", "build_script_cfg_panic": "unwind", "build_script_sha256": "0442f3a362e9187f477c0b9d2dc0df339e6f64b3f3e86241dbed9bad66b75162", "build_wrapper_control": "direct_cargo_unattested", "cargo_lock_sha256": "a2e829876b2c23fb3b4ae454f5abaf5247d92a2560f75242bdf3d73c43c89ae2", "cargo_manifest_sha256": "7babe881df4d0fc7fe3c49b63a5ddc08a0b4b07735ad747d3a7e0f157a67cf29", "crate_name": "betelgeuze-engine-v2-native", "fma": "false", "geometric_admission_metrics_kernel_id": "betelgeuze.engine_v2_native_geometric_admission_metrics_one/1.0.0", "geometric_admission_pair_traversal_order": "full_cartesian_ligand_index_major_receptor_index_minor", "host_triple": "x86_64-unknown-linux-gnu", "implicit_fallback_allowed": "false", "native_build_wrapper_sha256": "3d3692aa6866c3742ee3e8187a29179fc4698b008ce3d0204c452d17c0da2438", "native_pyproject_sha256": "8498bb2eb04a89678450e1383c0596bb7ca42ed177e5fd891419cbd5d88cb4bd", "release_codegen_units": "unattested", "release_debug_assertions": "unattested", "release_incremental": "unattested", "release_lto": "unattested", "release_overflow_checks": "unattested", "release_panic": "unattested", "release_strip": "unattested", "rust_lib_sha256": "c8877fc332a558bbba551722934caec259f3ffc4e9f8215725a2226dca326d78", "rustc_executable_sha256": "d32249a7c3bfcfc67b471460386e46323accae7125e344567a12d5664d99bb57", "rustc_verbose_sha256": "a8d93365194b081bd07ccb5c7db5c4dfc843a7f04b9b5895779a90bdb3880604", "rustc_version": "rustc 1.93.0 (254b59607 2026-01-19)", "rustflags_count": "0", "rustflags_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", "target_arch": "x86_64", "target_env": "gnu", "target_features": "fxsr,sse,sse2", "target_os": "linux", "target_triple": "x86_64-unknown-linux-gnu"}`
- **default-off regression gate (1gpk/1h23/3ag9)**: status `ok`, max|Δscore| `0.0`, pass `True`

## 1. Subsets and Selection Rules

- **Metal subset**: N=`22` (exhaustive raw-cache Zn/Mg/Fe/Ca cases); rule: exhaustive CASF-85 cases whose raw RCSB cache receptor PDB contains >=1 ATOM/HETATM atom with element Zn/Mg/Fe/Ca in columns 77-78 (or atom-name fallback); case_id ascending.
  - case_ids: `['3uuo', '4abg', '4agn', '4agp', '4agq', '4ea2', '4f9w', '4gkm', '4gr0', '4ih7', '4j21', '4j3l', '4jsz', '4kzq', '4kzu', '4owm', '4tmn', '5a7b', '5aba', '5c28', '5c2h', '5tmn']`
  - raw metal element totals: `{"CA": 12, "FE": 0, "MG": 15, "ZN": 30}`; cases with cropped metal `16`, with ligand-coordinating atoms `21`
- **Water subset**: N=`12` of `85` qualifying raw-cache pocket-water cases; rule: deterministic first 12 CASF-85 cases (case_id ascending) whose raw RCSB cache receptor PDB contains >=1 HETATM HOH/WAT/DOD/H2O oxygen within the manifest pocket radius = 0.5 * ||pocket_size|| (distance <= radius + 1e-9 from pocket center).
  - case_ids: `['1a30', '3ag9', '3bv9', '3up2', '3uri', '3utu', '3uuo', '3wtj', '3wz8', '3zdg', '3zso', '3zsx']`; overlap with metal subset `['3uuo']`
  - raw pocket water counts: `{"1a30": 34, "3ag9": 47, "3bv9": 58, "3up2": 24, "3uri": 110, "3utu": 44, "3uuo": 19, "3wtj": 20, "3wz8": 65, "3zdg": 15, "3zso": 38, "3zsx": 20}`

## 2. Metal Coordination A/B (flagship e=16/p=32/thread4)

| Arm | Top-1 success | Top-3 success | Top-5 success | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (Å) | Wall mean/med (s) | new-term key cases | new-term nonzero cases | metal_coord top5 sum |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `metal_off` | 13/22 (59.1%) | 16/22 (72.7%) | 16/22 (72.7%) | 22/22 (100.0%) | 110/110 (100.0%) | 1.533 / 2.040 | 2.359 / 1.471 | 0/22 | 0/22 | 0.0000 |
| `metal_on` | 14/22 (63.6%) | 17/22 (77.3%) | 17/22 (77.3%) | 22/22 (100.0%) | 110/110 (100.0%) | 1.483 / 2.080 | 2.323 / 1.452 | 22/22 | 6/22 | -143.6378 |

- Paired top-1 success delta (on - off): `+1`; improvements `2`, regressions `1`, exact McNemar p=`1`
- Paired top-1 RMSD delta (on - off) mean/median `0.0403` / `0.0000 Å`
- PB Chem-Valid top-1 regressions: `0` (gate 0 regressions: `PASS`); all-pose PB Chem-Valid off `110/110 (100.0%)`, on `110/110 (100.0%)`
- Metal–coordinating-atom top-1 minimum distance (on arm, defined cases `15`): median `16.572 Å`, mean `13.264 Å`, min `2.277`, max `23.753`; fraction in 1.8–2.6 Å `0.267` (`4/15`)
- Option effect in pipeline output: off new-term keys present cases `0`; on `22`; on nonzero cases `6`
- **Metal verdict**: recommendation `keep_default_off_opt_in_experimental` — top-1 success `13 → 14` (delta `+1`), PB Chem-Valid regressions `0`. Uncalibrated opt-in feature; default remains off.

## 3. Binding-Site Water A/B (flagship e=16/p=32/thread4)

| Arm | Top-1 success | Top-3 success | Top-5 success | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (Å) | Wall mean/med (s) | new-term key cases | new-term nonzero cases | water_bridge top5 sum | water_disp top5 sum |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `water_off` | 7/12 (58.3%) | 8/12 (66.7%) | 8/12 (66.7%) | 12/12 (100.0%) | 60/60 (100.0%) | 1.925 / 4.107 | 8.408 / 4.341 | 0/12 | 0/12 | 0.0000 | 0.0000 |
| `water_on` | 5/12 (41.7%) | 6/12 (50.0%) | 6/12 (50.0%) | 12/12 (100.0%) | 60/60 (100.0%) | 3.650 / 4.566 | 7.900 / 4.742 | 12/12 | 11/12 | -426.6615 | 0.0645 |

- Paired top-1 success delta (on - off): `-2`; improvements `1`, regressions `3`, exact McNemar p=`0.625`
- Paired top-1 RMSD delta (on - off) mean/median `0.4593` / `0.2371 Å`
- PB Chem-Valid top-1 regressions: `0` (gate 0 regressions: `PASS`); all-pose PB Chem-Valid off `60/60 (100.0%)`, on `60/60 (100.0%)`
- Preserved binding waters (on arm, per case): median `14.00`, mean `20.92`, min/max `10/46`; total across cases `251`; off arm retained count `0.00` median
- Water bridge contacts (top-1, on arm): total cases with >=1 bridge contact `11/12`; per-case bridge contacts mean `5.333`, median `6.500`, max `10`
- Water displacement (top-1, on arm): cases with >=1 displaced water `2/12`; per-case displaced waters mean `0.167`, median `0.000`, max `1`; overlap penalty is finite (bounded at 12 kcal/mol per pair)
- Water min ligand distance (top-1, on arm): median `2.922 Å`, mean `3.063 Å`
- Option effect in pipeline output: off new-term keys present cases `0`; on `12`; on nonzero cases `11`
- **Water verdict**: recommendation `keep_default_off_opt_in_experimental` — top-1 success `7 → 5` (delta `-2`), PB Chem-Valid regressions `0`. Geometric water identification and bridge/displacement potentials are uncalibrated; default remains off.

## 4. Default-Off Regression Gate & Limits

- Default-off comparison on `1gpk`, `1h23`, `3ag9` vs Wave A baseline native (`/tmp/step9_waveB_w1_site_waveA_baseline`): status `ok`, max|Δscore| `0.0`; per-case: `{"1gpk": {"max_abs_diff": 0.0, "max_abs_grad_diff": 0.0, "max_abs_grid_f64_f32_diff": 0.0, "max_abs_ils_f64_f32_diff": 0.0, "max_abs_term_diff": 0.0, "n_ils_poses": 4, "pass_bit_exact": true}, "1h23": {"max_abs_diff": 0.0, "max_abs_grad_diff": 0.0, "max_abs_grid_f64_f32_diff": 0.0, "max_abs_ils_f64_f32_diff": 0.0, "max_abs_term_diff": 0.0, "n_ils_poses": 4, "pass_bit_exact": true}, "3ag9": {"max_abs_diff": 0.0, "max_abs_grad_diff": 0.0, "max_abs_grid_f64_f32_diff": 0.0, "max_abs_ils_f64_f32_diff": 0.0, "max_abs_term_diff": 0.0, "n_ils_poses": 4, "pass_bit_exact": true}}`
- Raw RCSB receptors cleaned to polymer ATOM records (excluding atoms within 0.5 Å of crystal-ligand heavy atoms) plus raw HETATM metal (Zn/Mg/Fe/Ca) and water (HOH/WAT/DOD/H2O) records; other organic HETATM ligand/cofactor records excluded; pipeline parsing uses `receptor_cleaning='rcsb_opt_in'`.
- External PoseBusters redock audit uses the standard manifest prepared receptor PDB (Wave A PB convention); pipeline docking itself uses the raw-derived receptor retaining metals/waters.
- All claim flags are `False`; this is a diagnostic empirical A/B, not a calibrated force field or scientific validation claim. Defaults remain off (`metal_coordination=False`, `keep_binding_waters=False`).
- Metal subset is exhaustive from raw-cache element presence; some metals are remote from the pocket and are cropped out by the standard receptor crop, so their top-1 metal distance is reported as undefined/remote and effects are concentrated on pocket-proximal metals.
- Water subset is deterministic first 12 qualifying cases sorted by case_id; selection was pre-declared before outcomes.
