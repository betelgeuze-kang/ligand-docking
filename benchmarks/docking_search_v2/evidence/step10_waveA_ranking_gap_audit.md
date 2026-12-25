# Step 10 Wave 10A — 20%p Pose Ranking Gap Audit

- **claim_safe / calibrated / scientifically_validated**: `False / False / False`
- **schema**: `betelgeuze.step10_waveA_ranking_gap_audit/1.0.0`; generated UTC `2026-12-25T15:48:45Z`
- **Scope**: existing local per-case results only; no new docking/model fitting; no claim promotion.

## Sources and definitions

- gate1a1b shard `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1a1b_shard0.json` sha256 `afcc67fa7e921b4c6d27fb2ae9d943960d3207742e1952f223bd42c4b9d5d497` (229 rows)
- gate1a1b shard `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1a1b_shard1.json` sha256 `7ea5ff31893813468ad061ed57538f8d85c823afe387341806fb816dec64e8d6` (228 rows)
- gate1a1b shard `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1a1b_shard2.json` sha256 `9476425e79aac7ee0c98364bb727b8ee8497d2c8865681c435e4139970e70d9d` (228 rows)
- step4_r35 `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_casf85.json` sha256 `08f7f438f452843eab0632ea2e4ca25a9e6ba15ec57e715fa811929fbfc134fe` (85 rows)
- step4_r35 `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_posebusters120.json` sha256 `852092392d804ea323813a130e7a79e5984754dbac92dfc47126adf9a989a465` (120 rows)
- step4_r35 `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_pb_unseen.json` sha256 `ce2746485fd563317312fdbc9aaf2aa6e6f3e357cfb609ef6d5b66dd61c9c1f8` (100 rows)
- step4_r35 `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_sealed_r3.json` sha256 `688186efff03190cc15d8afcfb0d1fe437ec2f345c669e9cb3769527dd6097e1` (180 rows)
- Ranking-gap failure: `best_polished_rmsd_valid <= 2.0 A AND R3.5-MC-B0 Top-1 not (pb_valid_and_le2) (or pb_chem_valid & top1_rmsd<=2 fallback)`
- Clash-boundary proxy: `PoseBusters minimum-distance ratio field pb_min_ratio from gate1a1b R3.5 config; boundary category is [0.75, 0.80) as requested; called r2_skip clash boundary proxy because the R3.5 model has an r2_skip residual path while the local per-case evidence exposes pb_min_ratio rather than raw R2 skip activations.`
- Feature availability: structural categories (metal, polar/water, hydrophobic/aromatic) are computed only where sealed_r3 case files exist locally; unavailable values are None and excluded from defined denominators (never imputed).

## Cohort summary

| Cohort | N | Best-Pol <=2 A | R3.5 Top-1 success | Ranking-gap failures | % of all | % of Best-Pol<=2 | Structural feature coverage |
|---|---:|---:|---:|---:|---:|---:|---:|
| Drug-like-398 | 398 | 334 | 253 / 398 (63.6%) | 81 | 20.4% | 24.3% | 93/398 |
| CASF-85 | 85 | 70 | 45 / 85 (52.9%) | 25 | 29.4% | 35.7% | 0/85 |
| Source C-87 | 87 | 54 | 20 / 87 (23.0%) | 34 | 39.1% | 63.0% | 87/87 |

## Failure categories (counts among ranking-gap failures; top1/best-pol rates when defined)

| Cohort | Category | Definition | Defined cases | Gap failures | % of all gap failures | % of defined gap failures | Top1 success (defined) | Best-Pol<=2 (defined) | Examples |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| Drug-like-398 | `category_fragment_small` | heavy_atoms <= 15 | 398 | 23 | 28.4% | 28.4% | 253/398 | 334/398 | 3zdg, 4jsz, 4kz6, 4lzs, 4owm |
| Drug-like-398 | `category_metal_pocket` | structure_available and min heavy ligand-metal distance <=4.0 A | 93 | 0 | 0.0% | 0.0% | 67/93 | 82/93 |  |
| Drug-like-398 | `category_polar_or_water_pocket` | structure_available and (water O within 4.0 A of ligand heavy OR >=10 receptor polar heavy atoms (N/O/S/F) within 4.5 A of ligand heavy) | 93 | 13 | 16.0% | 86.7% | 67/93 | 82/93 | 1L2S, 1MMV, 1Q1G, 1Q41, 1XM6 |
| Drug-like-398 | `category_high_rotors` | rotatable_bonds >= 8 | 398 | 14 | 17.3% | 17.3% | 253/398 | 334/398 | 3wz8, 4cig, 4crc, 4ea2, 6XCT_478 |
| Drug-like-398 | `category_r2_skip_clash_boundary` | R3.5 top1 PoseBusters minimum-distance ratio pb_min_ratio in [0.75, 0.8) (clash boundary proxy) | 398 | 3 | 3.7% | 3.7% | 253/398 | 334/398 | 7P4C_5OV, 7PIH_7QW, 7Z7F |
| Drug-like-398 | `category_hydrophobic_aromatic` | structure_available and ligand hydrophobic/aromatic heavy fraction >=0.50 and receptor-contact carbon fraction >=0.50 | 93 | 14 | 17.3% | 93.3% | 67/93 | 82/93 | 1L2S, 1MMV, 1Q1G, 1Q41, 1W1P |
| CASF-85 | `category_fragment_small` | heavy_atoms <= 15 | 85 | 7 | 28.0% | 28.0% | 45/85 | 70/85 | 3zdg, 4jsz, 4kz6, 4lzs, 4owm |
| CASF-85 | `category_metal_pocket` | structure_available and min heavy ligand-metal distance <=4.0 A | 0 | 0 | n/a | n/a | 0/0 | 0/0 |  |
| CASF-85 | `category_polar_or_water_pocket` | structure_available and (water O within 4.0 A of ligand heavy OR >=10 receptor polar heavy atoms (N/O/S/F) within 4.5 A of ligand heavy) | 0 | 0 | n/a | n/a | 0/0 | 0/0 |  |
| CASF-85 | `category_high_rotors` | rotatable_bonds >= 8 | 85 | 4 | 16.0% | 16.0% | 45/85 | 70/85 | 3wz8, 4cig, 4crc, 4ea2 |
| CASF-85 | `category_r2_skip_clash_boundary` | R3.5 top1 PoseBusters minimum-distance ratio pb_min_ratio in [0.75, 0.8) (clash boundary proxy) | 85 | 0 | 0.0% | 0.0% | 45/85 | 70/85 |  |
| CASF-85 | `category_hydrophobic_aromatic` | structure_available and ligand hydrophobic/aromatic heavy fraction >=0.50 and receptor-contact carbon fraction >=0.50 | 0 | 0 | n/a | n/a | 0/0 | 0/0 |  |
| Source C-87 | `category_fragment_small` | heavy_atoms <= 15 | 87 | 24 | 70.6% | 70.6% | 20/87 | 54/87 | 23SI, 32TC, 7GAF, 7GRK, 7H3B |
| Source C-87 | `category_metal_pocket` | structure_available and min heavy ligand-metal distance <=4.0 A | 87 | 0 | 0.0% | 0.0% | 20/87 | 54/87 |  |
| Source C-87 | `category_polar_or_water_pocket` | structure_available and (water O within 4.0 A of ligand heavy OR >=10 receptor polar heavy atoms (N/O/S/F) within 4.5 A of ligand heavy) | 87 | 20 | 58.8% | 58.8% | 20/87 | 54/87 | 15MP, 23SI, 32TC, 45NZ, 7FU4 |
| Source C-87 | `category_high_rotors` | rotatable_bonds >= 8 | 87 | 0 | 0.0% | 0.0% | 20/87 | 54/87 |  |
| Source C-87 | `category_r2_skip_clash_boundary` | R3.5 top1 PoseBusters minimum-distance ratio pb_min_ratio in [0.75, 0.8) (clash boundary proxy) | 87 | 0 | 0.0% | 0.0% | 20/87 | 54/87 |  |
| Source C-87 | `category_hydrophobic_aromatic` | structure_available and ligand hydrophobic/aromatic heavy fraction >=0.50 and receptor-contact carbon fraction >=0.50 | 87 | 33 | 97.1% | 97.1% | 20/87 | 54/87 | 15MP, 23SI, 29LV, 45NZ, 7FU4 |

## Overlaps and multi-category gap failures

- **Drug-like-398**: multi-category histogram `{"0": 33, "1": 33, "2": 12, "3": 2, "4": 1}`; overlaps `{"category_fragment_small&category_hydrophobic_aromatic": 3, "category_fragment_small&category_polar_or_water_pocket": 2, "category_fragment_small&category_r2_skip_clash_boundary": 1, "category_high_rotors&category_hydrophobic_aromatic": 2, "category_polar_or_water_pocket&category_high_rotors": 2, "category_polar_or_water_pocket&category_hydrophobic_aromatic": 12, "category_polar_or_water_pocket&category_r2_skip_clash_boundary": 1, "category_r2_skip_clash_boundary&category_hydrophobic_aromatic": 1}`
- **CASF-85**: multi-category histogram `{"0": 14, "1": 11}`; overlaps `{}`
- **Source C-87**: multi-category histogram `{"1": 1, "2": 23, "3": 10}`; overlaps `{"category_fragment_small&category_hydrophobic_aromatic": 23, "category_fragment_small&category_polar_or_water_pocket": 11, "category_polar_or_water_pocket&category_hydrophobic_aromatic": 19}`

## Recommendations for Wave 10B R4-PoseVS

- **R4-PoseVS-clash-guard** (high): PoseBusters minimum-distance ratio near the 0.75-0.80 clash boundary is a measurable ranking-gap signature; repulsive/electrostatic features should include an explicit distance-ratio wall/calibration rather than relying on scalar Vina score. -> Add explicit atom-pair clash-ratio/priority features at 0.75-0.80 and a hard/smooth repulsive residual channel in R4-PoseVS, calibrated on held-out non-sealed diagnostics only.
- **R4-PoseVS-metal-water** (high): Metal-proximal and polar/water pockets concentrate ranking-gap failures where Vina-like isotropic potentials cannot orient chelation/H-bond networks. -> Provide explicit metal-coordination and retained-water/desolvation channels with capped energies, plus receptor-polarity/water-distance features; evaluate on metal-proximal and water-rich audit subsets before any claim.
- **R4-PoseVS-rotor-fragment** (medium): Small fragments and high-rotor ligands have lower Top-1 success; pose ranking must be conformer/torsion aware and avoid overfitting scalar penalties. -> Use separate rotor-stratified calibration and conformer-ensemble features; add fragment-size interactions rather than a single global linear residual.
- **R4-PoseVS-hydrophobic-aromatic** (medium): Hydrophobic/aromatic motifs can rank plausible but misoriented poses above the crystal pose. -> Add directional aromatic/hydrophobic contact geometry and pocket-shape complementarity features, with explicit orientation-loss targets; validate with symmetric-RMSD-aware PB-Valid metrics.

## Coverage gaps and limitations

- Outcome rows exist for all 398 Drug-like-398, 85 CASF-85, and 87 Source C-87 cases via merged gate1a1b shards + step4_r35 files.
- Metal/polar/water/hydrophobic structural features are only available for the 180 sealed_r3 cases (93 Drug-like sealed_r3 non-SourceC + 87 SourceC); CASF-85, PB-120, and PB-Unseen case structure files are not locally present after host/reboot pruning, so those three structural categories are reported as unavailable for those 303 cases.
- PoseBusters/node per-case fields (pb_min_ratio) are available for all 398+85+87 audited rows via gate1a1b configs.
- The 180 local sealed_r3 receptor PDBs are prepared cleaned receptors containing no metal HETATM; consequently metal_pocket observed count is 0 within those structure-available rows (0/93 Drug-like sealed_r3 and 0/87 Source C), which reflects prepared-receptor stripping and is not evidence of metal absence in original PDB entries.
- CASF-85/PB-120/PB-Unseen structural feature values are None/unavailable (0% structural coverage there); only heavy-atom/rotor/PoseBusters-ratio categories are defined for all audited cases.
- All claim flags are False; local audit only, no fabricated cases.
