# Step 10 Wave 10A — Uncapped LIT-PCBA ESR1_ant VS (R3.5-MC-B0 vs smina paired subset)

- **claim_safe / calibrated / scientifically_validated**: `False / False / False`
- **target**: `ESR1_ant` (full labeled N=4980: 100 actives / 4880 decoys; prevalence 0.02008)
- **coverage gap**: only ESR1_ant has a locally obtainable receptor (`1XP1.pdb` cache) + exact Step-7 pocket; other 14 targets lack local receptor/pocket (explicit gaps, no fabrication).
- **prepared ligands**: 4979/4980 ok, 1 failed.
- **budget**: R3.5 screen `{"ils_exhaustiveness": 4, "ils_grid_spacing": 0.3, "ils_mc_steps": 0, "ils_n_polish": 8, "ils_thread_count": 1, "max_conformers": 1, "refine": false, "rescorer_r2_enabled": true, "rescorer_r2_model": "default", "rescorer_r3_model": "r35", "scorer_version": "v2", "search_engine": "ils", "top_k": 1}`; smina `{"cpu": 4, "exhaustiveness": 4, "num_modes": 1, "scoring": "vina", "seed": 7}` (not sealed e16/p32 comparable).

## Metrics (higher EF/BEDROC/ROC/PR better; lower docking score better)

| Arm | Prevalence | N | Actives/Decoys | EF1% | EF5% | BEDROC(80.5) | ROC-AUC | PR-AUC | Top1 binder? | Mean wall (s) | Scored/failed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|
| R3.5-MC-B0 full-decoy uncapped | 0.02008 | 4980 | 100/4880 | 2.988 | 1.200 | 0.048 | 0.612 | 0.032 | False | 0.678 | 4979/1 |
| smina paired subset | 0.50000 | 200 | 100/100 | 2.000 | 1.600 | 0.877 | 0.661 | 0.662 | True | 2.990 | 200/0 |
| R3.5-MC-B0 on same smina subset | 0.50000 | 200 | 100/100 | 2.000 | 1.000 | 0.749 | 0.637 | 0.617 | True | 0.764 | 200/0 |

## Exact gap / bounded-vs-uncapped warning

- Full-decoy ESR1_ant prevalence is ~0.0201 (100/4980); the smina paired subset has prevalence 0.50 by design (all 100 actives + first 100 decoys). Bounded and uncapped metrics are reported in separate rows and MUST NOT be treated as directly comparable.
- Other 14 LIT-PCBA targets completed: none (missing local receptor/pocket structures). Non-runnable list: `['ADRB2', 'ALDH1', 'ESR1_ago', 'FEN1', 'GBA', 'IDH1', 'KAT2A', 'MAPK1', 'MTORC1', 'OPRK1', 'PKM2', 'PPARG', 'TP53', 'VDR']`. Local cache PDBs available: `['1XP1', '1XQC', '1PME', '2OJG', '3SA0', '2I4J']`; only ESR1_ant has an unambiguous validated pocket (Local raw cache contains 1XP1/1XQC (ESR1_ant), 1PME/2OJG/3SA0 (MAPK1), and 2I4J (PPARG), but only ESR1_ant has an exact validated Step-7 pocket definition (1XP1 + pocket hetatm:AIH:A:600 restored from vs_enrichment_report.json). The other 14 LIT-PCBA targets lack unambiguous local receptor+pocket+prep inputs and are reported as gaps.).
- R3.5 grid cache/precision: `f64 (pipeline default)` / `per-worker in-memory ReceptorGridCacheRegistry reused across ligands`; R3.5 backend `cpu_avx2_fallback_bg_e4_p8`.

## TP53 EF1=0.0 root-cause diagnosis (from existing Step-7 bounded evidence)

- Bounded Step-7 numbers: `{"bedroc_80_5": 0.36194014352388515, "ef1": 0.0, "ef5": 1.258790436005626, "failures_count": 0, "n_active": 79, "n_failed_or_unscored": 0, "n_inactive": 100, "n_scored": 179, "n_total": 179, "pr_auc": 0.48623231836318104, "roc_auc": 0.5439240506329114, "top1_is_binder": false, "top1_ligand_id": "144205427", "top1_score": -9.351382667279868}`.
- Diagnosis: TP53 bounded Step-7 run had 79 actives/100 decoys, 179/179 scored ok and zero pipeline failures, yet EF1=0.000 because the top ceil(179*1%)=2 ranked compounds contained zero actives (top1 was non-binder 144205427, score -9.351 vs active scores apparently above/near threshold); ROC-AUC 0.544 / PR-AUC 0.486 show only chance-level separation, consistent with score-distribution overlap/false-positive decoys outranking actives rather than run failures. Per-ligand TP53 score rows are not in committed local evidence and the local TP53 receptor structure is missing, so active-score distribution cannot be re-inspected without re-docking; exact gap reported.
- Gaps: ['TP53 receptor/receptor pocket files absent locally after reboot; no full re-run possible.', 'Per-ligand TP53 Step-7 rows were not committed; only aggregate metrics/top1 are locally available.']

## Limitations

- Only ESR1_ant of 15 LIT-PCBA targets locally obtainable with receptor+pocket; other 14 explicitly missing.
- Uncapped full-decoy R3.5 vs bounded smina paired subset have different prevalences and cannot be compared as if equal; paired R3.5-on-smina-subset metrics are provided separately.
- Fast screening budget e4/p8/refine=False is not sealed/comparable to e16/p32.
- TP53 root-cause limited by missing per-ligand rows and receptor structure; exact gap reported.
- All claim flags False; no claim promotion.
- GPU provider/vs_batch_streamer path was NOT used because the GPU slot1 marker was absent while w3 held the GPU (explicitly notified by w3); full-decoy ESR1_ant was therefore run with the zero-torch CPU AVX2 fallback using the same fast screening e4/p8/refine=False pipeline config. This is not a GPU-ILS timing and is not sealed-comparable.
- All claim flags False; no scientific validation or claim promotion.
