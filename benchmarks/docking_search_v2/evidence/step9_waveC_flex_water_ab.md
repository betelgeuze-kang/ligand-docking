# Step 9 Wave C — Water v2 Regression Fix + Selective Flexible Sidechains

- **claim_safe / calibrated / scientifically_validated**: `False / False / False`
- **git HEAD**: `879a198a03a80b92d8d76aa5a1f6e2bec54abec6` | generated UTC: `2026-12-25T10:43:30Z`
- **native**: `/tmp/step9_waveC_w1_site_portable/betelgeuze_engine_v2_native/__init__.py` sha256 `a94a9820cc540dbce4f563c16089e96538ac23e223ac81e55a99659cf9f09712`
- **default-off gate (1gpk/1h23/3ag9 vs 879a198a0 baseline)**: status `ok`, max|delta| `0.0`, pass `True`

## 1. Water v2 A/B — 12-case CASF wave subset (flagship e=16/p=32/thread4)

- Subset: `12` cases (`1a30,3ag9,3bv9,3up2,3uri,3utu,3uuo,3wtj,3wz8,3zdg,3zso,3zsx`), completed `12`, failures `0`.
- v2 filter: max 3 waters (hard cap 4); H-bond <=3.2 A to >=2 distinct protein residues; burial >=8 protein heavy atoms within 6.0 A; deterministic proximity-first ranking; per-water bridge cap 0.5 kcal/mol (tanh), finite displacement cap 3.0 kcal/mol (tanh).

| Arm | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (A) | Wall mean/med (s) | new-term nonzero | water_bridge / displacement top5 sum |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `water_off` | 7/12 (58.3%) | 8/12 (66.7%) | 8/12 (66.7%) | 12/12 (100.0%) | 60/60 (100.0%) | 1.925 / 4.107 | 8.751 / 4.244 | 0/12 | 0.000 / 0.0000 |
| `water_on_v2` | 6/12 (50.0%) | 8/12 (66.7%) | 8/12 (66.7%) | 12/12 (100.0%) | 60/60 (100.0%) | 2.098 / 2.992 | 8.910 / 5.211 | 9/12 | -19.165 / 0.0082 |

- Paired Top-1 delta (on - off): `-1`; improvements `1`, regressions `2`, exact McNemar p=`1`
- Paired Top-1 RMSD delta (on - off) mean/median `-1.1141` / `-0.2627 A`
- PB Chem-Valid top-1 regressions: `0` (gate 0 regressions `PASS`)
- Top-1 water metrics (on arm): preserved binding waters per-case median `3.00` (total `36`, range `3-3`); bridge-contact cases `8/12` (total top-1 contacts `15`, mean `1.25`); displaced-water cases `0/12` (total displaced `0`, mean `0.00`); min water-ligand distance median `3.049 A`
- **Wave B comparison**: Wave B `water_on` Top-1 `5`, median RMSD `3.650 A`, water_bridge top5 sum `-426.662`; Wave C v2 on Top-1 `6/12`, median RMSD `2.098 A`, bridge sum `-19.165`.
- **Water verdict**: recommendation `keep_default_off_opt_in_experimental`; honest Top-1 success `7 -> 6`, RMSD change is reported without tuning to outcomes; default remains off.

## 2. Metal Proximal (<=4.0 A crystal metal-ligand) Stratification (Wave B 22-case metal subset)

- Threshold `4.0 A`; total `22`; proximal `3` (`['4gr0', '4tmn', '5tmn']`), remote `19` (`['3uuo', '4abg', '4agn', '4agp', '4agq', '4ea2', '4f9w', '4gkm', '4ih7', '4j21', '4j3l', '4jsz', '4kzq', '4kzu', '4owm', '5a7b', '5aba', '5c28', '5c2h']`).

| Stratum | N | Arm | Top-1 | Top-1 RMSD med/mean (A) | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Metal-ligand crystal min dist median (A) | Top-1 metal-coord min dist median (A) | in 1.8-2.6 fraction |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| `proximal` | 3 | `metal_off` | 0/3 (0.0%) | 3.652 / 4.109 | 3/3 (100.0%) | 15/15 (100.0%) | 2.078 | 2.163 | 1.000 |
| `proximal` | 3 | `metal_on` | 2/3 (66.7%) | 1.570 / 1.758 | 3/3 (100.0%) | 15/15 (100.0%) | 2.078 | 2.305 | 1.000 |
| `remote` | 19 | `metal_off` | 13/19 (68.4%) | 1.284 / 1.713 | 19/19 (100.0%) | 95/95 (100.0%) | 17.244 | 19.669 | 0.000 |
| `remote` | 19 | `metal_on` | 12/19 (63.2%) | 1.395 / 2.131 | 19/19 (100.0%) | 95/95 (100.0%) | 17.244 | 19.669 | 0.083 |

## 3. Flexible Sidechain A/B (rigid vs flex_residues, flagship e=16/p=32/thread4)

- Protocol: `10` rotamer-perturbed holo cases; rigid arm `flex_residues=None`; flex arm uses selected perturbed residues in pipeline + deterministic joint ligand/sidechain refinement wrapper; external PB audit on rigid perturbed receptor / per-pose refined receptor.
- Completed `10/10`, failures `0`.
- Selection: `1a30` ['A:30', 'B:8'] (chi1 perturbation [120.0, -120.0]); `3ag9` ['B:168', 'B:49'] (chi1 perturbation [120.0, -120.0]); `3bv9` ['B:215'] (chi1 perturbation [120.0]); `3up2` ['A:220', 'A:274'] (chi1 perturbation [180.0, 120.0]); `3uri` ['A:15', 'A:80'] (chi1 perturbation [-120.0, -120.0]); `3utu` ['H:215', 'H:217'] (chi1 perturbation [120.0, 180.0]); `3uuo` ['A:729'] (chi1 perturbation [120.0]); `3wtj` ['B:114', 'A:144'] (chi1 perturbation [-120.0, 180.0]); `3wz8` ['A:81', 'A:79'] (chi1 perturbation [-120.0, -120.0]); `3zdg` ['L:104', 'L:114'] (chi1 perturbation [120.0, -120.0])

| Arm | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (A) | Pipeline wall mean (s) | Joint refine mean (s) | Max bond dev (A) | Max angle dev (deg) | Max chirality vol dev (A^3) | Chi |delta| max (deg) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `rigid` | 0/10 (0.0%) | 0/10 (0.0%) | 0/10 (0.0%) | 10/10 (100.0%) | 50/50 (100.0%) | 7.516 / 7.085 | 10.018 | 0.000 | 0.000e+00 | 0.000e+00 | 0.000e+00 | 0.000 |
| `flex` | 0/10 (0.0%) | 0/10 (0.0%) | 0/10 (0.0%) | 10/10 (100.0%) | 50/50 (100.0%) | 7.569 / 7.240 | 12.887 | 0.145 | 5.973e-14 | 3.894e-12 | 0.000e+00 | 60.479 |

- Paired Top-1 success delta (flex - rigid): `+0`; improvements `0`, regressions `0`, exact McNemar p=`1`
- Paired Top-1 RMSD delta (flex - rigid) mean/median `0.1549` / `-0.0200 A`
- PB Chem-Valid top-1 regressions: `0` (regression cases `[]`; improvements `0`)
- Geometry/chirality preservation: max bond deviation `5.973e-14 A`, max angle `3.894e-12 deg`, max chirality volume `0.000e+00 A^3`.
- Honest outcome: both arms were 0/10 Top-1 success on these severe rotamer-perturbed cases; flex wrapper preserved 100% PB Chem-Valid (zero regressions) and machine-precision ligand/sidechain geometry/chirality while changing chi torsions (max 60.5 deg); no Top-1 gain observed, so default remains off and w2 final pipeline integration is required.
- **Flex verdict**: recommendation `keep_default_off_opt_in_experimental`; default `flex_residues=None` unchanged; w2 can wire joint_refine_poses after ILS/exact polish for final pipeline integration.

## 4. Default-Off Regression Gate & Limitations

- Default-off `flex_residues=None`, `metal_coordination=False`, `keep_binding_waters=False` vs 879a198a0 baseline (`/tmp/step9_waveC_w1_baseline_879_portable`): status `ok`, max|delta| `0.0`; per-case `{"1gpk": {"max_abs_diff": 0.0, "max_abs_grad_diff": 0.0, "max_abs_grid_f64_f32_diff": 0.0, "max_abs_ils_f64_f32_diff": 0.0, "max_abs_term_diff": 0.0, "n_ils_poses": 4, "pass_bit_exact": true}, "1h23": {"max_abs_diff": 0.0, "max_abs_grad_diff": 0.0, "max_abs_grid_f64_f32_diff": 0.0, "max_abs_ils_f64_f32_diff": 0.0, "max_abs_term_diff": 0.0, "n_ils_poses": 4, "pass_bit_exact": true}, "3ag9": {"max_abs_diff": 0.0, "max_abs_grad_diff": 0.0, "max_abs_grid_f64_f32_diff": 0.0, "max_abs_ils_f64_f32_diff": 0.0, "max_abs_term_diff": 0.0, "n_ils_poses": 4, "pass_bit_exact": true}}`
- Water v2 structural criteria and bounded potentials are uncalibrated geometric diagnostics; default remains opt-in off; water A/B was predeclared same 12 cases/protocol as Wave B.
- Metal proximal stratification uses actual raw RCSB metal coordinates and crystal-ligand heavy atoms; per-case outcomes are Wave B evidence (metal implementation unchanged); some metals are remote/cropped (reported separately).
- Flex A/B uses a transparent wrapper: real flagship pipeline runs with flex_residues, then `flex_sidechains.joint_refine_poses` jointly refines ligand 6-DOF/torsions and sidechain chi torsions; w2 pipeline hook is required for a single native end-to-end pipeline refinement stage.
- External PoseBusters audit uses Wave A convention (crystal ligand SDF, perturbed/refined receptor PDB); flex pipeline itself uses the perturbed receptor PDB.
- All claim flags are False; no scientific validation or claim promotion is made.
