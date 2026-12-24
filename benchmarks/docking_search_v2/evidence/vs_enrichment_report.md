# Step 7 Track A — Bounded LIT-PCBA VS Enrichment Diagnostic

- **claim_safe / calibrated / scientifically_validated**: False / False / False
- **protocol**: `step7-track-a-lit-pcba-bounded-vs/1.0.0`; selected compounds: 816 (actives 316, decoys 500)
- **selection**: all detected actives retained; deterministic first 100 decoys per target in provided ligands.tsv order

> Bounded subset warning: decoy cap inflates prevalence versus full LIT-PCBA; metrics are conditional on this subset and the reduced fast budget, and are not comparable to sealed e16/p32 or full-library LIT-PCBA results.

## Engine protocol

- Betelgeuze: `{"ils_exhaustiveness": 4, "ils_grid_spacing": 0.3, "ils_mc_steps": 0, "ils_n_polish": 8, "ils_thread_count": 1, "max_conformers": 1, "refine": false, "rescorer_r2_enabled": true, "rescorer_r2_model": "default", "rescorer_r3_model": "r35", "scorer_version": "v2", "search_engine": "ils", "top_k": 1}`; score = top-1 `rescorer_r3_score` (lower better).
- smina: `smina.static -r receptor.pdb -l prepared.sdf --center_x/y/z pocket.center --size_x/y/z pocket.size --scoring vina --exhaustiveness 4 --num_modes 1 --seed 7 --cpu 4 -o out.sdf`; score = top-1 Vina affinity (lower better).

## Per-target enrichment

| Target | Actives/Decoys | Engine | EF1% | EF5% | BEDROC(80.5) | ROC-AUC | PR-AUC | mean s/ligand | ok/failed |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| ESR1_ago | 13/100 | betelgeuze | 4.346 | 1.449 | 0.250 | 0.454 | 0.149 | 1.817 | 113/0 |
| ESR1_ago | 13/100 | smina | 0.000 | 0.000 | 0.000 | 0.435 | 0.116 | 3.435 | 113/0 |
| ESR1_ant | 100/100 | betelgeuze | 1.000 | 0.800 | 0.465 | 0.592 | 0.567 | 1.963 | 200/0 |
| ESR1_ant | 100/100 | smina | 2.000 | 1.400 | 0.854 | 0.613 | 0.624 | 4.060 | 200/0 |
| MTORC1 | 97/100 | betelgeuze | 1.015 | 1.422 | 0.594 | 0.560 | 0.564 | 3.188 | 197/0 |
| MTORC1 | 97/100 | smina | 0.000 | 0.812 | 0.245 | 0.435 | 0.456 | 7.857 | 197/0 |
| PPARG | 27/100 | betelgeuze | 4.704 | 4.032 | 0.983 | 0.781 | 0.559 | 2.043 | 127/0 |
| PPARG | 27/100 | smina | 0.000 | 0.672 | 0.074 | 0.708 | 0.325 | 5.730 | 127/0 |
| TP53 | 79/100 | betelgeuze | 0.000 | 1.259 | 0.362 | 0.544 | 0.486 | 1.309 | 179/0 |
| TP53 | 79/100 | smina | 2.266 | 1.762 | 0.888 | 0.604 | 0.581 | 4.222 | 179/0 |

## Pooled (raw-score concatenation; diagnostic only)

| Engine | N | Actives/Decoys | EF1% | EF5% | BEDROC(80.5) | ROC-AUC | PR-AUC | mean s/ligand | ok/failed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| betelgeuze | 816 | 316/500 | 1.435 | 1.512 | 0.600 | 0.603 | 0.492 | 2.107 | 816/0 |
| smina | 816 | 316/500 | 1.722 | 1.134 | 0.489 | 0.596 | 0.457 | 5.186 | 816/0 |

## Honest limitations

- Bounded subset only: decoys are deterministically capped on the coordinator-provided subset_400 files; all detected actives retained; prevalence is inflated relative to full LIT-PCBA, so absolute EF values are conditional and not comparable to full-library LIT-PCBA results.
- Fast screening budget for both engines: Betelgeuze uses e=4/p=8, refine=False, top_k=1, max_conformers=1, single thread per worker, R2/R3 enabled; smina uses exhaustiveness=4/num_modes=1/seed=7/cpu=4. These are not the sealed e16/p32 or smina exh8/modes9 configurations used in published redocking tables.
- Only 5 deterministic targets (ESR1_ago, ESR1_ant, MTORC1, PPARG, TP53) from the bounded local subset; not the full LIT-PCBA 15-target benchmark.
- Identical prepared SDFs (same pH 7.4 heuristic, deterministic ETKDGv3/MMFF94s) and identical receptor/pocket boxes are used by both engines; preparation failures (if any) count as unscored ranked-last rows.
- Pooled metrics concatenate raw top-1 scores across targets; raw scores may not be calibrated across targets, so per-target tables are the primary diagnostic. Uncalibrated research prototype; claim_safe/calibrated/scientifically_validated all false.
- PR-AUC is reported as average precision (step integral); ties are broken deterministically by ligand_id; EF uses ceil(N*1%)/ceil(N*5%) with a minimum of one compound.
