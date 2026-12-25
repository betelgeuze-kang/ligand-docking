# Step 10 Wave 10A — CASF-2016 Local Baseline (scoring / ranking / docking power)

- **claim_safe / calibrated / scientifically_validated**: `False / False / False`
- **dataset coverage**: `25` / `285` CASF-2016 core complexes have local receptor/complex PDB coordinates (missing `260` receptor PDBs); ligand reference pickles `285`; affinity labels `285`.
- **affinity units**: pKd/pKi (negative log10 molar affinity as provided by PDBbind/CASF-2016 source file; source does not separate Kd vs Ki); affinity file SHA-256 `caa5306b6ada7f8e93d23bb4b525886820163a49ec810f00466cbac4f97e3ac8`.
- **local structure set**: N=`25`; every number below is for this local subset only, NOT sealed-CASF-85 comparable.
- **docking budget**: reduced fast screening `e=4, n_polish=8, refine=False, top_k=5, thread=4, spacing=0.30` (pipeline B0 and pipeline R3.5-MC-B0) and smina `--scoring vina --exhaustiveness 4 --num_modes 5 --seed 7 --cpu 4`; clearly reduced vs sealed e16/p32, not sealed-comparable.

## Dataset provenance / gaps

- Dataset root: `/mnt/193005ba-8531-4d0b-87c2-43c01ee2ce25/capacity-offload/2026-08-29/data/molecular-dynamics/data/public_benchmarks/pdbbind_casf_pose_affinity`; receptor gap: Local permanent archive provides 285 CASF-2016 affinity labels and 285 ligand reference pickles + 22,777 docking decoy pickles, but only 25 per-PDB receptor/complex PDB structures are locally present (in data/public_benchmarks/pdbbind_casf_pose_affinity). All structure-dependent baselines below are therefore reported on the exact locally obtainable N=25 subset; the 260 missing receptor coordinates are an explicit coverage gap, not imputed.
- Affinity source: `/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity/pdb_to_affinity.txt.original` (sha256 `caa5306b6ada7f8e93d23bb4b525886820163a49ec810f00466cbac4f97e3ac8`); ligand list `/home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity/data_5_sdf.list` (sha256 `3ebb291126a5e594741831b24d622855970de4d30f47ff6753dd16b95d516497`).

## Scoring Power (crystal poses vs experimental affinity)

| Method | N | Pearson r (binding strength=-score vs affinity) | Pearson r (raw score vs affinity) | RMSE (pKd/pKi, OLS) | SD (pKd/pKi, OLS) | target SD | OLS slope / intercept |
|---|---:|---:|---:|---:|---:|---:|---:|
| `B0` | 25 | 0.5596 | -0.5596 | 1.5169 | 1.5482 | 1.8681 | 0.4756 / 2.4644 |
| `R3.5-MC-B0` | 25 | 0.4624 | -0.4624 | 1.6229 | 1.6564 | 1.8681 | 0.3779 / 3.1955 |
| `smina` | 25 | 0.4556 | -0.4556 | 1.6293 | 1.6629 | 1.8681 | 0.4457 / 2.5298 |

## Ranking Power (natural local receptor sequence-identity groups >=0.85)

- Sequence identity grouping threshold `0.85`; local N=25 yields 17 groups; eligible >=2-ligand groups `4`, >=3-ligand groups `3` (not full 5-ligand CASF target groups because only 25/285 receptor structures are local).

| Group | Members | B0 Spearman/Kendall | R3.5 Spearman/Kendall | smina Spearman/Kendall |
|---|---|---:|---:|---:|
| G1 | 4e5w, 4ivb, 4ivc, 4k77 | 0.400 / 0.333 | 0.200 / 0.000 | 0.400 / 0.333 |
| G2 | 1r5y, 1s38, 3rr4 | -0.500 / -0.333 | 0.500 / 0.333 | -0.500 / -0.333 |
| G3 | 2xb8, 3n7a, 3n86 | 0.500 / 0.333 | 0.500 / 0.333 | 0.500 / 0.333 |
| G4 | 2cbv, 2j7h | -1.000 / -1.000 | 1.000 / 1.000 | -1.000 / -1.000 |

## Docking Power (Top-1/3/5 PB Chem-Valid & symmetry-corrected RMSD <=2.0 A)

| Method | N | Top-1 | Top-3 | Top-5 | Top-1 PB Chem-Valid | All-pose PB Chem-Valid | Top-1 RMSD med/mean (A) | Wall mean/med (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0` | 25 | 11/25 (44.0%) | 12/25 | 12/25 | 24/25 | 122/125 | 2.591 / 3.739 | 1.183 / 1.055 |
| `R3.5-MC-B0` | 25 | 11/25 (44.0%) | 12/25 | 12/25 | 24/25 | 122/125 | 2.591 / 3.323 | 1.261 / 1.028 |
| `smina` | 25 | 20/25 (80.0%) | 22/25 | 22/25 | 24/25 | 98/104 | 0.379 / 1.448 | 3.287 / 2.840 |

## Sealed reference numbers (existing sealed evidence, cited not recomputed, not conflated with local N=25)

- `step9_waveA_guided_e16_report.json` sha256 `2bd50562efe130551474b6afe35a6458a6d6421009e413da742608f5fcfcfa1c` CASF-85 A0 (flagship e16/p32): Top-1 45 (52.9%), Top-3 56, Top-5 62, Top-1 RMSD mean/median 2.873/1.943 A, PB Chem-Valid top1 85/85.
- Those sealed numbers belong to a different cohort (CASF-85, flagship e16/p32, prior environment) and must not be compared numerically to this local N=25 reduced-budget diagnostic.

## Honest gaps and limitations

- Only 25 of 285 CASF-2016 receptor/complex PDB structures are locally present; scoring/ranking/docking numbers cover N=25 and the 260 missing receptor structures are reported, not fabricated or downloaded.
- Budget is reduced (e4/p8/refine=False, smina exhaustiveness 4) and not sealed-comparable; R3.5-MC-B0 crystal-pose scoring uses single-pose R2 feature normalization and `B0 + R3.5_delta`.
- Ranking groups are derived by local receptor sequence identity >=0.85 because the original 57-target CASF grouping metadata is not present locally; only 4 multi-ligand groups (sizes 4,3,3,2) and 13 singletons are available.
- All claim flags are False; uncalibrated research diagnostic only.
