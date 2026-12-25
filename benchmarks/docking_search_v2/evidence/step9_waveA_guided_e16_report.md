# Step 9 Wave A — Flagship e=16/p=32 `guided_seeds` A/B Report

- **claim_safe / calibrated / scientifically_validated**: `False / False / False`
- **protocol**: `step9-waveA-guided-seeds-flagship-e16-p32-ab/1.0.0` | budget: `frozen_flagship_e16_p32_thread4`
- **git HEAD**: `f7c2ca0d34b2cc4d3b432e7c067242c4923a76b1` | generated UTC: `2026-12-25T04:38:12Z`
- **coverage**: `185/185` completed, `0` missing/failed
- **eval_config**: `{"ils_exhaustiveness": 16, "ils_grid_spacing": 0.3, "ils_mc_steps": 0, "ils_n_polish": 32, "ils_thread_count": 4, "refine": true, "rescorer_r2_enabled": true, "rescorer_r2_model": "default", "rescorer_r3_model": "r35", "scorer_version": "v2", "search_engine": "ils", "top_k": 5}`
- **parallel workers**: `3` workers x `4` ILS threads (`12` threads nominal)

## 1. Success Rates (PB-Valid & RMSD <= 2.0 A, and RMSD <= 2.0 A)

| Cohort | Config | Top-1 PB-Valid & <=2A | Top-3 PB-Valid & <=2A | Top-5 PB-Valid & <=2A | Top-1 <=2A | Top-3 <=2A | Top-5 <=2A | PB Chem-Valid Top-1 | Top-1 RMSD med / mean (A) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| CASF-85 | `A0` | 45/85 (52.9%) | 56/85 (65.9%) | 62/85 (72.9%) | 45/85 (52.9%) | 56/85 (65.9%) | 62/85 (72.9%) | 85/85 (100.0%) | 1.943 / 2.873 |
| CASF-85 | `A1` | 45/85 (52.9%) | 56/85 (65.9%) | 62/85 (72.9%) | 45/85 (52.9%) | 56/85 (65.9%) | 62/85 (72.9%) | 85/85 (100.0%) | 1.943 / 2.796 |
| CASF-85 | `smina (cached)` | 47/85 (55.3%) | n/a | n/a | n/a | n/a | n/a | 85/85 (100.0%) | 1.807 / 3.010 |
| PB-Unseen-100 | `A0` | 55/100 (55.0%) | 65/100 (65.0%) | 68/100 (68.0%) | 55/100 (55.0%) | 65/100 (65.0%) | 68/100 (68.0%) | 100/100 (100.0%) | 1.806 / 2.816 |
| PB-Unseen-100 | `A1` | 55/100 (55.0%) | 64/100 (64.0%) | 67/100 (67.0%) | 55/100 (55.0%) | 64/100 (64.0%) | 67/100 (67.0%) | 100/100 (100.0%) | 1.806 / 2.781 |
| PB-Unseen-100 | `smina (cached)` | 46/100 (46.0%) | n/a | n/a | n/a | n/a | n/a | 93/100 (93.0%) | 2.100 / 3.291 |
| Pooled-185 | `A0` | 100/185 (54.1%) | 121/185 (65.4%) | 130/185 (70.3%) | 100/185 (54.1%) | 121/185 (65.4%) | 130/185 (70.3%) | 185/185 (100.0%) | 1.809 / 2.842 |
| Pooled-185 | `A1` | 100/185 (54.1%) | 120/185 (64.9%) | 129/185 (69.7%) | 100/185 (54.1%) | 120/185 (64.9%) | 129/185 (69.7%) | 185/185 (100.0%) | 1.814 / 2.788 |
| Pooled-185 | `smina (cached)` | 93/185 (50.3%) | n/a | n/a | n/a | n/a | n/a | 178/185 (96.2%) | 1.982 / 3.162 |

## 2. Exact Two-Sided McNemar Tests (Top-1 PB-Valid & RMSD <= 2.0 A)

| Cohort | Comparison | First-only wins | Second-only wins | Exact two-sided p-value |
|---|---|---:|---:|---:|
| CASF-85 | `A1_vs_A0` | 2 | 2 | 1 |
| CASF-85 | `A1_vs_smina` | 10 | 12 | 0.831812 |
| CASF-85 | `A0_vs_smina` | 10 | 12 | 0.831812 |
| PB-Unseen-100 | `A1_vs_A0` | 2 | 2 | 1 |
| PB-Unseen-100 | `A1_vs_smina` | 19 | 10 | 0.136046 |
| PB-Unseen-100 | `A0_vs_smina` | 19 | 10 | 0.136046 |
| Pooled-185 | `A1_vs_A0` | 4 | 4 | 1 |
| Pooled-185 | `A1_vs_smina` | 29 | 22 | 0.401062 |
| Pooled-185 | `A0_vs_smina` | 29 | 22 | 0.401062 |

## 3. Wall-Time & Overhead (`A1` vs `A0`)

| Cohort | A0 wall mean / med (s) | A1 wall mean / med (s) | Overhead mean / med (A1 - A0, s) | Ratio mean / med (A1 / A0) | `guided_seeds` mean / med (ms) | PB eval mean / med (s) | Total (pipeline+PB) mean / med (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| CASF-85 | 3.473 / 1.654 | 3.543 / 1.854 | 0.071 / 0.037 | 1.020x / 1.121x | 60.3 / 58.2 | 2.481 / 1.247 | 6.355/6.024 / 4.575/4.087 |
| PB-Unseen-100 | 3.456 / 2.479 | 3.540 / 2.657 | 0.084 / 0.040 | 1.024x / 1.072x | 74.2 / 68.2 | 2.038 / 1.377 | 5.810/5.578 / 4.747/4.296 |
| Pooled-185 | 3.464 / 2.286 | 3.542 / 2.301 | 0.078 / 0.039 | 1.023x / 1.007x | 67.8 / 63.2 | 2.242 / 1.316 | 6.061/5.783 / 4.623/4.288 |

### 3a. Pipeline Timing Breakdown (mean seconds; paired delta mean / median A1 - A0)

| Phase | CASF-85 A0 | CASF-85 A1 | CASF-85 delta | PB-Unseen-100 A0 | PB-Unseen-100 A1 | PB-Unseen-100 delta | Pooled-185 A0 | Pooled-185 A1 | Pooled-185 delta |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `load` | 0.0802 | 0.0746 | -0.0056 / -0.0033 | 0.0770 | 0.0705 | -0.0065 / -0.0037 | 0.0785 | 0.0724 | -0.0061 / -0.0034 |
| `prepare` | 0.1494 | 0.1448 | -0.0046 / -0.0025 | 0.1460 | 0.1424 | -0.0036 / -0.0026 | 0.1476 | 0.1435 | -0.0041 / -0.0026 |
| `conformers` | 0.1401 | 0.1441 | 0.0040 / -0.0008 | 0.1341 | 0.1324 | -0.0017 / -0.0008 | 0.1368 | 0.1377 | 0.0009 / -0.0008 |
| `guided_seeds` | 0.0000 | 0.0603 | 0.0603 / 0.0582 | 0.0000 | 0.0742 | 0.0742 / 0.0682 | 0.0000 | 0.0678 | 0.0678 / 0.0632 |
| `search` | 2.7014 | 2.7248 | 0.0235 / -0.0038 | 2.6917 | 2.7265 | 0.0348 / -0.0018 | 2.6961 | 2.7257 | 0.0296 / -0.0030 |
| `grid_build` | 0.1877 | 0.1878 | 0.0001 / -0.0025 | 0.2724 | 0.2777 | 0.0053 / 0.0008 | 0.2335 | 0.2364 | 0.0029 / -0.0009 |
| `ils_mc_bfgs` | 2.4364 | 2.4574 | 0.0211 / -0.0007 | 2.3151 | 2.3453 | 0.0303 / -0.0029 | 2.3708 | 2.3968 | 0.0260 / -0.0019 |
| `exact_polish` | 0.0737 | 0.0760 | 0.0023 / 0.0002 | 0.0992 | 0.0988 | -0.0004 / -0.0002 | 0.0875 | 0.0883 | 0.0009 / 0.0000 |
| `p0_validity` | 0.1220 | 0.1117 | -0.0103 / -0.0106 | 0.1319 | 0.1153 | -0.0166 / -0.0132 | 0.1274 | 0.1136 | -0.0137 / -0.0122 |
| `rescorer_r2` | 0.0493 | 0.0477 | -0.0016 / 0.0004 | 0.0482 | 0.0490 | 0.0008 / 0.0000 | 0.0487 | 0.0484 | -0.0003 / 0.0001 |
| `rescorer_r3_context` | 0.0098 | 0.0097 | -0.0002 / 0.0001 | 0.0103 | 0.0095 | -0.0008 / 0.0000 | 0.0101 | 0.0096 | -0.0005 / 0.0001 |
| `rescorer_r3_extract` | 0.0107 | 0.0111 | 0.0004 / 0.0001 | 0.0119 | 0.0120 | 0.0001 / -0.0001 | 0.0114 | 0.0116 | 0.0002 / -0.0000 |
| `rescorer_r3_infer` | 0.0278 | 0.0283 | 0.0004 / 0.0000 | 0.0281 | 0.0290 | 0.0009 / 0.0005 | 0.0280 | 0.0286 | 0.0007 / 0.0002 |
| `rescorer_r3_pair_nn` | 0.0484 | 0.0490 | 0.0007 / 0.0005 | 0.0503 | 0.0505 | 0.0002 / 0.0004 | 0.0494 | 0.0498 | 0.0004 / 0.0004 |
| `rescorer_total` | 0.0977 | 0.0968 | -0.0009 / 0.0014 | 0.0985 | 0.0995 | 0.0010 / 0.0004 | 0.0981 | 0.0983 | 0.0001 / 0.0007 |
| `post_relax` | 0.0000 | 0.0000 | n/a / n/a | 0.0000 | 0.0000 | n/a / n/a | 0.0000 | 0.0000 | n/a / n/a |
| `write` | 0.1339 | 0.1396 | 0.0056 / 0.0022 | 0.1258 | 0.1261 | 0.0002 / -0.0005 | 0.1296 | 0.1323 | 0.0027 / -0.0001 |

Paired totals (mean / median seconds):

| Cohort | A0 wall | A1 wall | Overhead wall (mean / med) | PB eval delta (mean) | Total (pipeline+PB) delta (mean) |
|---|---:|---:|---:|---:|---:|
| CASF-85 | 3.473 / 1.654 | 3.543 / 1.854 | 0.0707 / 0.0373 | -0.4017 | -0.3311 |
| PB-Unseen-100 | 3.456 / 2.479 | 3.540 / 2.657 | 0.0843 / 0.0403 | -0.3163 | -0.2320 |
| Pooled-185 | 3.464 / 2.286 | 3.542 / 2.301 | 0.0780 / 0.0387 | -0.3555 | -0.2775 |

## 4. Zero-Spin Judgment (Gap Closure & Default Promotion)

- **CASF-85 `A0` vs `smina` gap**: `-2.4%p`
- **CASF-85 `A1` vs `smina` gap**: `-2.4%p`
- **CASF-85 `A1 - A0` delta**: `+0.0%p` (A1-only wins: 2, A0-only wins: 2, McNemar p=1)
- **PB-Unseen-100 `A1 - A0` delta**: `+0.0%p` (A1-only wins: 2, A0-only wins: 2, McNemar p=1)
- **Pooled-185 `A1 - A0` delta**: `+0.0%p` (McNemar p=1)
- **CASF-85 `-2.4%p` gap closed?**: `NO` (A1 `45/85` vs smina `47/85`; A1 vs smina exact McNemar p=0.831812)
- **Pre-declared promotion criteria**: `{"casf85_gap_closed_A1_ge_smina": false, "mcnemar_A1_vs_A0_p_lt_0.05_casf_or_pooled": false, "pb_unseen_no_regression_A1_ge_A0": true, "pooled_185_A1_gt_A0": false}`
- **Promote `guided_seeds=True` to default supported?**: `NO` (failed criteria: casf85_gap_closed_A1_ge_smina, pooled_185_A1_gt_A0, mcnemar_A1_vs_A0_p_lt_0.05_casf_or_pooled)
- **Promotion recommendation**: **`keep_opt_in`**

### Discordant Top-1 Cases (`A1` vs `A0`)
- CASF-85 A1-only wins (2): `['3wz8', '3zt2']`
- CASF-85 A0-only wins (2): `['4j3l', '4w9h']`
- PB-Unseen-100 A1-only wins (2): `['7OMX_CNA', '7UYB_OK0']`
- PB-Unseen-100 A0-only wins (2): `['7UJ4_OQ4', '7UJF_R3V']`

## 5. Honesty & Limitations

- Public redocking benchmark only (not prospective affinity or therapeutic validation).
- All claim flags remain `False` (`claim_safe=False`, `calibrated=False`, `scientifically_validated=False`).
- Zero `torch` imports verified across worker executions (`torch_imported_cases` A0/A1/Pooled: `0` / `0`).
- Coverage: `185/185` cases completed for both arms; `0` failures; all smina rows matched: `True`.
- Worktree import check: main environment `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1`; worker module imports all inside worktree: `True`; module files: `{"betelgeuze_app.docking_pipeline": "/home/betelgeuze/\ubd84\uc790\ub3d9\uc5ed\ud559/.worktrees/step6-wave1-w1/betelgeuze_app/docking_pipeline.py", "betelgeuze_engine_v2": "/home/betelgeuze/\ubd84\uc790\ub3d9\uc5ed\ud559/.worktrees/step6-wave1-w1/betelgeuze_engine_v2/__init__.py", "betelgeuze_engine_v2.docking.post_relax": "/home/betelgeuze/\ubd84\uc790\ub3d9\uc5ed\ud559/.worktrees/step6-wave1-w1/betelgeuze_engine_v2/docking/post_relax.py"}`.
- Timing: `wall_sec` is measured around `run_docking_pipeline`; external PoseBusters audit (`eval_sec`) is reported separately and included in `total_sec`.
- The promotion decision rule was fixed in the protocol before seeing outcomes; no ceiling/floor clip, no winsorization, no outcome-based exclusions.
