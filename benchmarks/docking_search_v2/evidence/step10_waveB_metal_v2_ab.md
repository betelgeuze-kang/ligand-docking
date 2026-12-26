# Step 10 Wave 10B — metal_coordination v2 N=31 paired A/B (w3 early AVX2 wheel)

- **claim_safe / calibrated / scientifically_validated**: `False / False / False` (plus green/product flags False in JSON)
- **native module**: `/tmp/step10_wave10B/w3_early_site/betelgeuze_engine_v2_native/__init__.py` sha256 `b7d8ef30afc3ad77f45551842393922aa107e618f85f2e5a6521665de95eea3f` (expected early metal-v2 sha `b7d8ef30afc3ad77f45551842393922aa107e618f85f2e5a6521665de95eea3f`)
- **w3 artifacts**: `/tmp/step10_wave10B/w3_artifacts.json` sha256 `eca5352a629b1721f20f82d522db2e6a9a69e25a3e5f431c1e1f1ce80cba6deb`; early wheel `/tmp/step10_wave10B/w3_early_wheels/betelgeuze_engine_v2_native-0.2.0rc6-cp310-cp310-manylinux_2_35_x86_64.whl` sha `179877837fb8a7f3aa57675a2c7c3bc353c05a5c204b0fdf47c22a9a663096fb`
- **cohort**: selected `32`, completed `32`, paired `31`; unpaired `['rcsb_cache_2FOY']`; arm failures `2` (2FOY CU ligand expected)
- **budget**: `{"ils_exhaustiveness": 4, "ils_grid_spacing": 0.3, "ils_mc_steps": 0, "ils_n_polish": 8, "ils_thread_count": 4, "refine": false, "rescorer_r2_enabled": false, "rescorer_r2_model": "default", "rescorer_r3_model": null, "scorer_version": "v2", "search_engine": "ils", "top_k": 5}` (same as Wave 10A; CPU-only; R2/R3 disabled; no GPU used)

| Arm | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (A) | Wall mean/med (s) | metal dist median | 1.8-2.6 frac | metal term sum | nonzero cases |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `metal_off` | 9/31 (29.0%) | 15/31 | 16/31 | 24/31 | 116/155 | 2.800 / 3.768 | 1.945 / 1.836 | 2.384 | 0.774 | 0.000 | 0/31 |
| `metal_on_v2` | 8/31 (25.8%) | 15/31 | 19/31 | 23/31 | 116/155 | 3.514 / 3.809 | 2.001 / 1.870 | 2.473 | 0.935 | -42.294 | 30/31 |

- Paired Top-1 delta: `-1` (`-3.2` pp); improvements `1`, regressions `2`, exact McNemar p=`1`.
- PB Chem-Valid top-1 regressions: `3` `['rcsb_cache_1BNN', 'rcsb_cache_1CAQ', 'rcsb_cache_1D8M']`; **zero-regressions gate = `False`**.
- PoseBusters failure reasons by arm: `{"metal_off": {"internal_energy": 10, "tetrahedral_chirality": 29}, "metal_on_v2": {"internal_energy": 9, "tetrahedral_chirality": 30}}`.
- Recommendation: KEEP OPT-IN (default-off); do NOT promote to default because PB Chem-Valid top-1 regression gate FAILED.
- No GPU/ROCm command executed; all claim flags False.

## Default-off bit-exact parity (w3 requirement)

- Cases `1gpk/1h23/3ag9`, `metal_coordination=False`: baseline `/tmp/step9_waveC_w1_site_portable` vs early metal-v2 `/tmp/step10_wave10B/w3_early_site`. **max |d total_score| = 0.000e+00**, max |d term| = 0.000e+00 (gate `True`).
- Also note: GPU slot1 was still held by w3 throughout; no GPU/ROCm command was executed by w1 for this CPU A/B. w3 later reported `gpu_slot1_done`; all w1 work uses CPU only.
