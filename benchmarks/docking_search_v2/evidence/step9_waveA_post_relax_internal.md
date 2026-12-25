# Step 9 Wave A — Internal-Coordinate `post_relax` Empirical Gates (30 CASF-85)

- **claim_safe / calibrated / scientifically_validated**: `False / False / False`
- **protocol**: `step9-waveA-post-relax-internal-coordinate-casf85-30/1.0.0` | budget: `frozen_flagship_e16_p32_thread4`
- **git HEAD**: `f7c2ca0d34b2cc4d3b432e7c067242c4923a76b1` | generated UTC: `2026-12-25T04:54:54Z`
- **coverage**: `30/30` cases completed; `0` failed/missing
- **sample**: deterministic first 30 CASF-85 cases sorted by `case_id` (sha256 `fc543423aa371e9169d61709e75eec43447541c34e11aa5446f323705afd7411`)
- **feature status documented**: `experimental_deprecated`; **default enabled**: `false`
- **eval_config**: `{"ils_exhaustiveness": 16, "ils_grid_spacing": 0.3, "ils_mc_steps": 0, "ils_n_polish": 32, "ils_thread_count": 4, "refine": true, "rescorer_r2_enabled": true, "rescorer_r2_model": "default", "rescorer_r3_model": "r35", "scorer_version": "v2", "search_engine": "ils", "top_k": 5}`
- **parallel execution**: `3` workers x `4` ILS threads

## 1. Empirical Gate Verdicts

| Gate | PASS/FAIL | Measured evidence |
|---|---|---|
| 1. Non-No-Op median displacement >= 0.05 Å | **PASS** | best median metric `0.1028 Å`; `{"median_direct_accepted_pose_max_atom_displacement_angstrom": 0.05642822033178653, "median_direct_all_poses_max_atom_displacement_angstrom": 0.1028313146215015, "median_top1_abs_rmsd_delta_angstrom": 0.004103948423380577, "median_top1_max_atom_displacement_angstrom": 0.05778856512611661, "median_top1_rms_atom_displacement_angstrom": 0.025751357021937503}` |
| 2. External PB Chem-Valid 30/30, zero regression | **PASS** | baseline top-1 `30/30 (100.0%)`; after top-1 `30/30 (100.0%)`; regressions `0`; all-poses after `150/150 (100.0%)` |
| 3. post_relax overhead <= 250 ms/ligand | **PASS** | mean/median/p95/max `82.9` / `68.7` / `202.6` / `239.7` ms |
| 4. Measured Top-1 success and RMSD before/after | **PASS** | baseline top-1 `15/30 (50.0%)`, median RMSD `1.987 Å`; after top-1 `15/30 (50.0%)`, median RMSD `1.983 Å` |

## 2. Top-1 Success, External PoseBusters and RMSD Before/After

| Arm | Top-1 PB-Valid & RMSD<=2.0 Å | Top-1 PB Chem-Valid | Top-1 RMSD<=2.0 Å | Top-1 RMSD median / mean (Å) | Wall mean / median (s) |
|---|---:|---:|---:|---:|---:|
| `baseline` (post_relax=False) | 15/30 (50.0%) | 30/30 (100.0%) | 15/30 (50.0%) | 1.987 / 3.421 | 4.190 / 2.470 |
| `after` (post_relax=True) | 15/30 (50.0%) | 30/30 (100.0%) | 15/30 (50.0%) | 1.983 / 3.418 | 4.241 / 2.500 |

- Paired Top-1 success delta: `+0` cases (`0.0 %p`); improvements `0`, regressions `0`; exact two-sided McNemar p=`1`
- Paired Top-1 RMSD delta (after - before) median/mean: `0.0007` / `-0.0025 Å`; median |ΔRMSD| `0.0041 Å`; improvements >0.001 Å `9`, regressions >0.001 Å `14`
- Outcome label: **`top1_flat_rmsd_mixed_no_measurable_gain`**

## 3. Non-No-Op Coordinate Displacement and post_relax Internals

- Direct before/after Top-1 max-atom displacement median / mean: `0.0578` / `0.1259 Å` (min `0.0000`, max `0.4995`)
- Direct before/after Top-1 RMS-atom displacement median / mean: `0.0258` / `0.0476 Å`
- Direct all-top-k-pose max-atom displacement median / mean: `0.1028` / `0.1828 Å`
- Accepted-pose direct max-atom displacement median / mean (N=147): `0.0564` / `0.1136 Å`
- Prior Cartesian k=2000 spring No-Op baseline: max |ΔRMSD| ~`3.9e-5 Å` (documented in Step 8 evidence/request); threshold for this gate: median >= `0.05 Å`.
- Acceptance: `147` accepted / `3` rejected across `150` top-k poses; rejected chemistry `0`; top-1 accepted cases `29` / rolled back `1`
- Top-1 reject reasons: `{"no_accepted_step": 1}`; all reject reasons: `{"no_accepted_step": 3}`
- Internal-coordinate representation: `['betelgeuze.engine_v2_post_relax_internal_coordinates_rigid6_torsions/1.0.0']`; optimizer: `['projected_gradient_internal_coordinates']`; DOF median/min/max `12.0` / `6` / `40` (rigid-body 6 + rotatable torsions); rotatable bonds median/min/max `6.0` / `0` / `34`
- Ranking preservation: Top-1 candidate unchanged `30/30`; full candidate order unchanged `30/30`; zero-torch cases `30/30`
- Accepted-pose energy delta (proxy, uncalibrated) median/mean `-0.002639` / `-0.018870`; all accepted poses non-increasing: `147`

## 4. Overhead Timing

| Metric | Mean | Median | p95 | Max |
|---|---:|---:|---:|---:|
| `timings_sec['post_relax']` per ligand (ms) | 82.93 | 68.70 | 202.60 | 239.72 |
| Pipeline wall overhead after-baseline (s) | 0.0511 | 0.0439 | 0.8312 | 0.9311 |
| External PB audit per case both arms (s) | 5.858 | 2.589 | 10.973 | 75.263 |

## 5. Documentation / Recommendation & Limits

- **Documentation decision**: `--post-relax` / `post_relax=True` is documented as **`experimental_deprecated`**, default **off** (`default_enabled=false`).
- **Recommendation**: `document_experimental_deprecated_keep_default_off`
- **Why**: outcome label `top1_flat_rmsd_mixed_no_measurable_gain`; Top-1 success delta `+0` (McNemar p=`1`); aggregate median Top-1 RMSD change `0.0036 Å` improvement (baseline `1.9869` -> after `1.9833` Å); paired median delta `0.0007 Å`, mean `-0.0025 Å` (threshold for a meaningful RMSD gain `0.01 Å`). Internal-coordinate relaxation genuinely moves coordinates (non-No-Op) but does not demonstrate a meaningful Top-1/RMSD gain (Top-1 success is flat and RMSD changes are mixed/tiny or regress); therefore `experimental_deprecated` and default off are documented honestly.
- Chemical preservation is structural by construction (rigid-body 6-DOF + rigid bond-subtree torsion rotations preserve covalent bond lengths, angles, rings, and chirality up to floating-point roundoff) and is additionally verified by the strict geometry/RDKit gate with rollback on rejection.
- External PoseBusters 0.3.1 redock is evaluated on all available top-5 poses per arm; the gate is defined on Top-1 PB Chem-Valid 30/30 with zero regression, and all-pose PB results are reported above.
- This is a 30-case deterministic CASF-85 diagnostic on the flagship e16/p32/thread4 budget, not a sealed table update and not a prospective affinity/therapeutic validation.
- All claim flags remain `False` (`claim_safe=False`, `calibrated=False`, `scientifically_validated=False`); no torch is imported.
- Worktree import check: `True`; module files: `{"betelgeuze_app.docking_pipeline": "/home/betelgeuze/\ubd84\uc790\ub3d9\uc5ed\ud559/.worktrees/step6-wave1-w1/betelgeuze_app/docking_pipeline.py", "betelgeuze_engine_v2": "/home/betelgeuze/\ubd84\uc790\ub3d9\uc5ed\ud559/.worktrees/step6-wave1-w1/betelgeuze_engine_v2/__init__.py", "betelgeuze_engine_v2.docking.post_relax": "/home/betelgeuze/\ubd84\uc790\ub3d9\uc5ed\ud559/.worktrees/step6-wave1-w1/betelgeuze_engine_v2/docking/post_relax.py"}`.
