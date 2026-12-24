# Step 7 Wave 4 empirical A/B ablation (A0–A3)

- **claim_safe / calibrated / scientifically_validated**: False / False / False
- **protocol**: `step7-wave4-ablation-4way/1.0.0`; base commit `594872c21403900a6b495eaa99309e22751ef597`
- **case coverage**: completed 272/272 cases; missing 0; volatile /tmp inputs: True

## 1. Protocol and configurations

Exact pipeline evaluation config: `{"ils_exhaustiveness": 4, "ils_grid_spacing": 0.3, "ils_mc_steps": 0, "ils_n_polish": 8, "ils_thread_count": 4, "refine": true, "rescorer_r2_enabled": true, "rescorer_r2_model": "default", "rescorer_r3_model": "r35", "scorer_version": "v2", "search_engine": "ils", "top_k": 5}`.

- **budget**: `fast_e4_p8_diagnostic`; fast reduced budget: True (not comparable to sealed e16/p32 tables: True)
- **cohorts evaluated**: `CASF-85` (85), `PB-Unseen-100` (100), `Source C-87` (87)
- **cohorts not evaluated**: `PB-120` (selected 0/120), `Sealed-R3` (selected 87/180), `Drug-like-398` (selected 185/398), `All-485` (selected 272/485)

| Config | Description |
|---|---|
| `A0` | default flagship v2+ils+r35 |
| `A1` | guided_seeds=True |
| `A2` | post_relax=True (coordinate-only, product scores/ranking kept) |
| `A3` | guided_seeds=True + post_relax=True |

Primary metric: product top-1 `PB-Valid & symmetry-corrected heavy-atom RMSD <= 2.0 A` (PoseBusters 0.3.1 redock full report; RDKit `CalcRMS` on heavy atoms). Top-3/top-5 are any-of-N within the product top-k poses. ITT denominator includes failures.

Offline GB-polar fixed-radius proxy rerank (`gb_weight=0.05`, same element radii and ligand charges as `post_relax`) is a **post-hoc diagnostic only**; it never changes product scores or rankings.

## 2. Success rates by cohort

| Cohort | Config | Top-1 PB-Valid & <=2A | Top-3 | Top-5 | PB Chem-Valid top-1 |
|---|---|---:|---:|---:|---:|
| CASF-85 | `A0` | 33/85 (38.8%) | 40/85 (47.1%) | 48/85 (56.5%) | 85/85 (100.0%) |
| CASF-85 | `A1` | 39/85 (45.9%) | 53/85 (62.4%) | 56/85 (65.9%) | 85/85 (100.0%) |
| CASF-85 | `A2` | 28/85 (32.9%) | 36/85 (42.4%) | 44/85 (51.8%) | 64/85 (75.3%) |
| CASF-85 | `A3` | 33/85 (38.8%) | 47/85 (55.3%) | 51/85 (60.0%) | 64/85 (75.3%) |
| CASF-85 | `smina (cached)` | 47/85 (55.3%) | n/a | n/a | 85/85 (100.0%) |
| PB-Unseen-100 | `A0` | 49/100 (49.0%) | 55/100 (55.0%) | 58/100 (58.0%) | 100/100 (100.0%) |
| PB-Unseen-100 | `A1` | 49/100 (49.0%) | 57/100 (57.0%) | 60/100 (60.0%) | 100/100 (100.0%) |
| PB-Unseen-100 | `A2` | 38/100 (38.0%) | 47/100 (47.0%) | 51/100 (51.0%) | 74/100 (74.0%) |
| PB-Unseen-100 | `A3` | 37/100 (37.0%) | 47/100 (47.0%) | 51/100 (51.0%) | 74/100 (74.0%) |
| PB-Unseen-100 | `smina (cached)` | 46/100 (46.0%) | n/a | n/a | 93/100 (93.0%) |
| Source C-87 | `A0` | 25/87 (28.7%) | 32/87 (36.8%) | 37/87 (42.5%) | 87/87 (100.0%) |
| Source C-87 | `A1` | 20/87 (23.0%) | 30/87 (34.5%) | 34/87 (39.1%) | 87/87 (100.0%) |
| Source C-87 | `A2` | 21/87 (24.1%) | 29/87 (33.3%) | 34/87 (39.1%) | 82/87 (94.3%) |
| Source C-87 | `A3` | 18/87 (20.7%) | 28/87 (32.2%) | 33/87 (37.9%) | 80/87 (92.0%) |
| Source C-87 | `smina (cached)` | 19/87 (21.8%) | n/a | n/a | 87/87 (100.0%) |

## 3. Exact two-sided McNemar tests (top-1 success)

| Cohort | Comparison | Discordant cfg1-only | Discordant baseline-only | p-value |
|---|---|---:|---:|---:|
| CASF-85 | `A1_vs_A0` | 11 | 5 | 0.210114 |
| CASF-85 | `A2_vs_A0` | 0 | 5 | 0.0625 |
| CASF-85 | `A3_vs_A0` | 8 | 8 | 1 |
| CASF-85 | `A0_vs_smina` | 7 | 21 | 0.012541 |
| CASF-85 | `A1_vs_smina` | 6 | 14 | 0.115318 |
| CASF-85 | `A2_vs_smina` | 6 | 25 | 0.00087791 |
| CASF-85 | `A3_vs_smina` | 5 | 19 | 0.00661075 |
| PB-Unseen-100 | `A1_vs_A0` | 10 | 10 | 1 |
| PB-Unseen-100 | `A2_vs_A0` | 0 | 11 | 0.000976562 |
| PB-Unseen-100 | `A3_vs_A0` | 5 | 17 | 0.0169005 |
| PB-Unseen-100 | `A0_vs_smina` | 17 | 14 | 0.7201 |
| PB-Unseen-100 | `A1_vs_smina` | 18 | 15 | 0.728332 |
| PB-Unseen-100 | `A2_vs_smina` | 14 | 22 | 0.242985 |
| PB-Unseen-100 | `A3_vs_smina` | 16 | 25 | 0.211024 |
| Source C-87 | `A1_vs_A0` | 2 | 7 | 0.179688 |
| Source C-87 | `A2_vs_A0` | 0 | 4 | 0.125 |
| Source C-87 | `A3_vs_A0` | 2 | 9 | 0.0654297 |
| Source C-87 | `A0_vs_smina` | 8 | 2 | 0.109375 |
| Source C-87 | `A1_vs_smina` | 6 | 5 | 1 |
| Source C-87 | `A2_vs_smina` | 7 | 5 | 0.774414 |
| Source C-87 | `A3_vs_smina` | 6 | 7 | 1 |

## 4. Timing, post-relax and offline GBSA-proxy diagnostics

| Cohort | Config | wall mean / median (s) | guided ms mean | post_relax ms mean | post_relax accepted/rejected | post-relax energy delta mean | PB validity preserved | GBSA-rerank top-1 (diagnostic) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| CASF-85 | `A0` | 2.952 / 2.148 | 0.000 | 0.000 | 0/0 | n/a | 0/0 | 21/85 (24.7%) |
| CASF-85 | `A1` | 2.997 / 2.204 | 114.021 | 0.000 | 0/0 | n/a | 0/0 | 26/85 (30.6%) |
| CASF-85 | `A2` | 3.065 / 2.277 | 0.000 | 286.899 | 425/0 | -1.694 | 85/85 | 14/85 (16.5%) |
| CASF-85 | `A3` | 3.086 / 2.323 | 101.131 | 284.526 | 425/0 | -1.708 | 85/85 | 16/85 (18.8%) |
| PB-Unseen-100 | `A0` | 3.934 / 2.584 | 0.000 | 0.000 | 0/0 | n/a | 0/0 | 33/100 (33.0%) |
| PB-Unseen-100 | `A1` | 4.100 / 2.763 | 150.345 | 0.000 | 0/0 | n/a | 0/0 | 37/100 (37.0%) |
| PB-Unseen-100 | `A2` | 4.294 / 2.892 | 0.000 | 346.337 | 500/0 | -1.730 | 100/100 | 31/100 (31.0%) |
| PB-Unseen-100 | `A3` | 4.341 / 2.813 | 144.113 | 330.077 | 500/0 | -1.789 | 100/100 | 25/100 (25.0%) |
| Source C-87 | `A0` | 0.998 / 0.699 | 0.000 | 0.000 | 0/0 | n/a | 0/0 | 25/87 (28.7%) |
| Source C-87 | `A1` | 1.013 / 0.714 | 61.056 | 0.000 | 0/0 | n/a | 0/0 | 20/87 (23.0%) |
| Source C-87 | `A2` | 1.101 / 0.819 | 0.000 | 164.825 | 435/0 | -0.752 | 87/87 | 15/87 (17.2%) |
| Source C-87 | `A3` | 1.124 / 0.854 | 58.039 | 164.878 | 435/0 | -0.727 | 87/87 | 11/87 (12.6%) |

## 5. Failed / missing cases

- No per-config worker failures recorded.

## 6. Limitations and honest boundary

- The four-way ablation is a fixed, pre-declared opt-in comparison; results are reported as-is without cherry-picking or retuning.
- This is an empirical redocking benchmark (public curated cohorts), not a prospective therapeutic or affinity prediction validation.
- Absolute wall-times are measured under parallel worker load (6 workers x 4 threads nominal) and are not directly comparable to sequential published timings; guided_seeds and post_relax phases are measured by the pipeline timers.
- The offline GBSA-proxy rerank is a post-hoc diagnostic over the product top-5 poses; it does not modify product scores/rankings and is not a validated energetic ranking.
- PoseBusters chemical validity and redocking RMSD are geometric / chemistry diagnostics, not proof of binding affinity or claim-safe scientific validity. All claim flags remain false.

