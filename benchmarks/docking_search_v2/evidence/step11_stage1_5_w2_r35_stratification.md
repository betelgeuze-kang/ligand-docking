# Step 11 Stage 1.5 W2 — Overlap-Stratified R3.5 vs smina Re-Aggregation

- **Schema:** `betelgeuze.step11_stage1_5_w2_r35_stratification/1.0.0`
- **Stage:** `STEP11_STAGE1_5_R35_OVERLAP_AND_PURGE_AUDIT`; branch `w2/step11-stage1-5-r35-stratification`
- **Base commit:** `2b09102eb7584894a54944a5f566873284a1dcc7`; worker code SHA: `f9b41d0711c37c062392167b41dae1946e67f77d`
- **Version:** `v0.13.0-beta`; worker `w2-api-ops`
- **Claim flags:** all five strictly false `{'claim_safe': False, 'calibrated': False, 'scientifically_validated': False, 'scientific_validity_green': False, 'product_qualified': False}`
- **Hard boundaries:** zero new docking/smina/GPU/training/retraining/Sealed-R5 vault/eval/network; locked_v1 exists=`False`; G4/G6=`BLOCKED/BLOCKED`; STAGE2_TRAINING_AUTHORIZED=`False`
- **Stratum scope guarantees:** `{"full_binding_site_independence_proven": false, "full_chemical_scaffold_independence_proven": false, "full_protein_family_independence_proven": false, "model_selection_independence_proven": false, "rr7_bb_span_overlap_not_detected": true, "unknown_cases_separated": true}` (official BB clean stratum name: `BB_OVERLAP_NOT_DETECTED` = `결합 체인 중복 미검출군`; legacy JSON key alias retained)
- **Test roles:** primary `10` sealed ALL_ORIGINAL headline tests; exploratory `6` post-hoc stratified/multiplicity/cluster test families

## 1. Coverage, raw provenance, and missing-raw declarations

Available raw per-case cohorts: CASF-85, PB-120, PB-Unseen-100, Sealed-R3 (A/B/C source splits), Sealed-R4-Drug; pooled sets: `DRUG_LIKE_SEALED_398`, `DRUG_LIKE_4COHORT_425`, `ALL4_SEALED_485`.

- `DRUG_LIKE_SEALED_398`: CASF-85 (85) + PB-120 (120) + PB-Unseen-100 (100) + Sealed-R3 Sources A+B (41+52=93; Source C 87 excluded) = 398; exact BENCHMARK_CARD Drug-like pooled (Source C excluded)
- `DRUG_LIKE_4COHORT_425`: CASF-85 (85) + PB-120 (120) + PB-Unseen-100 (100) + Sealed-R4-Drug (120) = 425; NOT the same as DRUG_LIKE_SEALED_398 (which excludes Source C but uses Sealed-R3 Sources A+B, not Sealed-R4-Drug)
- `ALL4_SEALED_485`: Sealed-R3 overall (180) + CASF-85 (85) + PB-120 (120) + PB-Unseen-100 (100) = 485; exact BENCHMARK_CARD All 4 cohorts pooled

### Missing-raw declarations (fail-closed; no fabrication/interpolation/new docking)

- **CASF-2016-285: `RAW_PREDICTIONS_MISSING`** — required: raw per-case R3.5-MC-B0 and smina predictions for all 285 CASF-2016 cases to include the 285 cohort
  - Git history search: searched git log --all --name-only for casf2016: only step10_waveA_vs_casf2016_baseline.{json,md} and step10_waveA_casf2016_baseline.py (N=25 reduced-budget diagnostic), no N=285 per-case prediction rows
  - path: /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/step10_waveA_vs_casf2016_baseline.json
  - sha256: bd6385c6b01b0bbdcf70b3bc77f32c650dfaf147459e98ed617c82e3f08cd1e0
  - docking_outcomes_n: 25
  - dataset_available_receptor_complex_pdb_count: 25
  - protocol_budget_label: reduced_fast_screening_not_sealed_comparable
  - usable_as_sealed_285: False
  - reason: Only 25/285 structures have local receptor coordinates; reduced fast budget (e4/p8/refine=False; smina exhaustiveness 4), not sealed-e16/p32 and not the N=285 per-case raw prediction population; cannot be included or extrapolated to N=285.
  - searched paths:
    - `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35` exists=`True` — R3.5 raw rows directory (only casf85/pb120/pb_unseen/sealed_r3 files)
    - `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3` exists=`True` — Step 4 R3 eval/smina raw rows directory (only casf85/pb120/pb_unseen/sealed_r3)
    - `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate` exists=`True` — Sealed-R4 gate raw rows directory (no CASF-2016)
    - `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_results` exists=`True` — Step4 results directory (CASF-85 only; no CASF-2016-285)
    - `/tmp/step10_waveA/w1/casf2016` exists=`False` — Step10 WaveA CASF-2016 run directory referenced by local evidence (absent)
    - `/tmp/step10_waveA` exists=`False` — Step10 WaveA temp root (absent)
    - `/home/betelgeuze/.betelgeuze/benchmarks/casf2016_rcsb` exists=`True` — CASF-2016 local RCSB receptor cache (261 PDB structures only, no model predictions)
    - `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/step10_waveA_vs_casf2016_baseline.json` exists=`True` — Local CASF-2016 baseline evidence: N=25 reduced e4/p8 diagnostic, not sealed e16/p32 and not N=285
    - `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/step10_waveA_vs_casf2016_baseline.md` exists=`True` — Local CASF-2016 baseline markdown: same N=25 reduced-budget diagnostic
    - `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/step10_waveC_w1_eval_audit.json` exists=`True` — Wave10C evaluation audit (evaluation protocol audit, not N=285 raw predictions)
    - `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/step11_stage1_4_w2_rr7_full_3d_audit.json` exists=`True` — Stage 1.4 RR7 overlap evidence (no CASF-2016 docking/prediction rows)
    - `/mnt/193005ba-8531-4d0b-87c2-43c01ee2ce25/capacity-offload/2026-08-29/data/molecular-dynamics/data/public_benchmarks/pdbbind_casf_pose_affinity` exists=`True` — CASF-2016 public benchmark archive referenced by Wave10A baseline (affinity labels/ligand reference pickles/22,777 decoy pickles; no R3.5/smina per-case raw prediction rows)
    - `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4` exists=`True` — Stage 1.4 persistent work root (RR7 metadata/mmCIF, no CASF-2016 predictions)
- **LIT-PCBA: `RAW_PREDICTIONS_MISSING`** — required: raw per-target/per-ligand R3.5/smina score rows or per-case top1 predictions to stratify with/without the 2 B-B-overlapping targets
  - local evidence found but unusable: `step10_waveA_lit_pcba_uncapped` {"has_per_ligand_rows": false, "n_rows_aggregate": 4980, "note": "Aggregate metrics/top1 only; no per-ligand score rows committed locally.", "path": "/home/betelgeuze/\ubd84\uc790\ub3d9\uc5ed\ud559/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/step10_waveA_lit_pcba_uncapped.json", "target": "ESR1_ant"}
  - local evidence found but unusable: `vs_enrichment_report` {"path": "/home/betelgeuze/\ubd84\uc790\ub3d9\uc5ed\ud559/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/vs_enrichment_report.json", "pooled_schema_only": "aggregate metrics; per-ligand rows absent", "targets": ["ESR1_ago", "ESR1_ant", "MTORC1", "PPARG", "TP53"]}
  - local evidence found but unusable: `stage1_4_rr7_overlap_context` {"any_span_pdbs": {"detail_count": 3, "detail_minus_mapped": [], "mapped_count": 3, "mapped_minus_detail": [], "sets_equal": true}, "bb_overlap_pdbs": {"detail_count": 2, "detail_minus_mapped": [], "mapped_count": 2, "mapped_minus_detail": [], "sets_equal": true}, "ligand_similar_pdbs": {"detail_count": 1, "detail_minus_mapped": [], "mapped_count": 1, "mapped_minus_detail": [], "sets_equal": true}, "lit_pcba_target_pdbs": ["1fap", "1xp1", "2i4j", "2v3d", "2vuk", "4ivw", "4jpg", "5fv7", "5h84", "6b73"], "manifest_path": "/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/manifest.json", "manifest
  - searched paths:
    - `/tmp/step10_waveA` exists=`False` — LIT Wave10A temp root (absent)
    - `/tmp/step10_wave10A` exists=`False` — LIT SMILES provenance temp root (absent)
    - `/tmp/lit_pcba_subset_400` exists=`False` — Step7 subset temp root (absent)
    - `/tmp/lit_pcba_vs_enrichment` exists=`False` — Step7 VS enrichment temp root (absent)
    - `/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba` exists=`True` — LIT-PCBA persistent data root: 10 targets with actives/decoys TSV, metadata, pockets, receptors, prepared SDFs, manifest; no R3.5/smina per-ligand score rows
    - `/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/ESR1_ant/actives.tsv.gz` exists=`True` — ESR1_ant labels (100 actives; labels only, no predictions)
    - `/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/ESR1_ant/decoys.tsv.gz` exists=`True` — ESR1_ant labels (4,880 decoys; labels only, no predictions)
    - `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/step10_waveA_lit_pcba_uncapped.json` exists=`True` — ESR1_ant uncapped N=4,980 aggregate metrics/top1 only; per-ligand rows not committed (TP53 per-ligand rows explicitly not committed)
    - `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/vs_enrichment_report.json` exists=`True` — Bounded 5-target subset aggregate metrics only; no per-ligand rows
    - `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/step10_waveA_ranking_gap_audit.json` exists=`True` — Aggregate ranking-gap audit; no LIT per-ligand predictions
    - `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w2/benchmarks/docking_search_v2/evidence/step10_waveA_lit_pcba_uncapped.md` exists=`True` — LIT markdown aggregate report; no per-ligand rows
    - `/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/manifest.json` exists=`True` — LIT-PCBA 10-target manifest (target->PDB mapping only)

## 2. Stage 1.4 RR7 mapping verification

- Verified exact counts: span pairs `597`, B-B pairs `570`, max-dir >=0.40 `519`, strict-bidir >=0.40 `460`, ligand same/similar `54`, unknown-side pairs `15`, failed/unclassified PDBs `17`.
- Ligand-similar pool: 54 pairs / 54 pair rows; 42 PDBs pre-UNKNOWN priority; Stage 1.4 detail mapping match all categories=`True`; eval-cohort PDBs with unknown pair=`13` `['1a30', '1o0h', '1u1b', '1w4o', '3d6q', '3dxg', '6ysp', '7cl8', '7ed2', '7kb1', '7nlv', '7vq9', '9jkz']`.
- Partition assertions all cohorts/families passed: `True`.
- 815 unique eval PDB cross-check: `{"bb_overlap_and_unknown_cooccurrence_count": 5, "bb_overlap_and_unknown_cooccurrence_pdb_ids": ["6ysp", "7cl8", "7kb1", "7nlv", "9jkz"], "bb_overlap_count": 191, "bb_overlap_not_detected_count": 611, "matches_coordinator_target": true, "non_bb_only_overlap_in_bb_clean_count": 2, "non_bb_only_overlap_in_bb_clean_pdb_ids": ["6b73", "7n4n"], "stratum_scope_guarantees": {"full_binding_site_independence_proven": false, "full_chemical_scaffold_independence_proven": false, "full_protein_family_independence_proven": false, "model_selection_independence_proven": false, "rr7_bb_span_overlap_not_detected": true, "unknown_cases_separated": true}, "total_unique_eval_pdbs": 815, "truly_clean_no_known_overlap_count": 609, "unknown_separate_count": 13}`
- LIT-PCBA RR7 overlap context: {"any_span_pdbs": {"detail_count": 3, "detail_minus_mapped": [], "mapped_count": 3, "mapped_minus_detail": [], "sets_equal": true}, "bb_overlap_pdbs": {"detail_count": 2, "detail_minus_mapped": [], "mapped_count": 2, "mapped_minus_detail": [], "sets_equal": true}, "ligand_similar_pdbs": {"detail_count": 1, "detail_minus_mapped": [], "mapped_count": 1, "mapped_minus_detail": [], "sets_equal": true}, "lit_pcba_target_pdbs": ["1fap", "1xp1", "2i4j", "2v3d", "2vuk", "4ivw", "4jpg", "5fv7", "5h84", "6b73"], "manifest_path": "/home/betelgeuze/.betelgeuze/benchmarks/lit_pcba/manifest.json", "manifest_sha256": "f41a272636fb04e18e8b70ad0276a362dd452ec1c8c8ccf41b3bda2399092403", "note": "Exact Stage 1.4 LIT-PCBA-10 RR7 overlap context: any-span PDBs [1fap, 4jpg, 6b73]; true B-B overlapping targets [1fap, 4jpg] (the two overlapping targets); ligand-similar [1fap]. Raw per-ligand predictions are absent, so with/without-overlap stratification cannot be computed without fabricating rows.", "site_maxdir_pdbs": {"detail_count": 2, "detail_minus_mapped": [], "mapped_count": 2, "mapped_minus_detail": [], "sets_equal": true}}

## 3. Sealed headline verification (`ALL_ORIGINAL`)

| Cohort/pool | N obs/exp | BG k obs/exp | smina k obs/exp | BG PB-Valid obs/exp | Best-Pol obs/exp | McNemar p obs/exp | Match |
|---|---:|---:|---:|---:|---:|---:|---|
| CASF-85 | 85/85 | 45/45 | 47/47 | 85/85 | 70/70 | 0.831811904907/0.832 | PASS |
| PB-120 | 120/120 | 86/86 | 74/74 | 120/120 | 106/106 | 0.050102459732/0.050 | PASS |
| PB-Unseen-100 | 100/100 | 55/55 | 46/46 | 100/100 | 76/76 | 0.136045947671/0.136 | PASS |
| Sealed-R3 | 180/180 | 87/87 | 81/81 | 180/180 | 136/136 | 0.344928450882/0.345 | PASS |
| Sealed-R3-SourceA | 41/41 | 30/30 | 27/27 | 41/41 | 38/38 | 0.548828125/None | PASS |
| Sealed-R3-SourceB | 52/52 | 37/37 | 35/35 | 52/52 | 44/44 | 0.6875/None | PASS |
| Sealed-R3-SourceC | 87/87 | 20/20 | 19/19 | 87/87 | 54/54 | 1.0/None | PASS |
| Sealed-R4-Drug | 120/120 | 62/62 | 47/47 | 119/119 | None/None | 0.008130058646/0.00813 | PASS |
| DRUG_LIKE_SEALED_398 | 398/398 | 253/253 | 229/229 | 398/398 | 334/334 | 0.020978735678/0.0210 | PASS |
| ALL4_SEALED_485 | 485/485 | 273/273 | 248/248 | 485/485 | 388/388 | 0.022297954802/0.0223 | PASS |
| DRUG_LIKE_4COHORT_425 | 425/425 | 248/248 | 214/214 | 424/424 | None/None | 0.001694682255/None | PASS |

- Sealed headline verification all_match=`True`; discrepancies=`[]`.

## 4. Per-cohort/pool × stratum results

Column definitions: BG = Betelgeuze R3.5-MC-B0; sm = smina; k (%) [Wilson 95% CI in % points]; Δpp = BG - smina; b/c = BG-only wins / smina-only wins; McNemar p exact two-sided; RMSD median/mean in Å from top1_rmsd; Best-Pol = BG best_polished_rmsd_valid <=2.0 count; PB-Valid = BG/sm pb_chem_valid counts. Missing fields are NA + explicit missing_count in JSON.

| Cohort/pool | Stratum | N | BG k (%) [CI] | sm k (%) [CI] | Δpp | b/c | McNemar p | BG RMSD med/mean | sm RMSD med/mean | Best-Pol BG | PB-Valid BG/sm |
|---|---|---:|---|---|---:|---|---:|---|---|---:|---|
| CASF-85 | ALL_ORIGINAL | 85 | 45 (52.94%; [42.43,63.19]) | 47 (55.29%; [44.72,65.41]) | -2.352941 | 10/12 | 0.831811904907 | 1.9431/2.8727 | 1.8070/3.0101 | 70 | 85/85 |
| CASF-85 | BB_OVERLAP | 15 | 7 (46.67%; [24.81,69.88]) | 5 (33.33%; [15.18,58.29]) | 13.333333 | 3/1 | 0.625 | 2.3011/2.8141 | 3.1547/3.3346 | 13 | 15/15 |
| CASF-85 | BB_OVERLAP_NOT_DETECTED | 69 | 38 (55.07%; [43.38,66.23]) | 42 (60.87%; [49.07,71.52]) | -5.797101 | 7/11 | 0.480682373047 | 1.7895/2.8375 | 1.6494/2.9211 | 57 | 69/69 |
| CASF-85 | UNKNOWN_SEPARATE | 1 | 0 (0.00%; [0.00,79.35]) | 0 (0.00%; [0.00,79.35]) | 0.0 | 0/0 | 1.0 | 6.1759/6.1759 | 4.2897/4.2897 | 0 | 1/1 |
| CASF-85 | SITE_GE_040_MAXDIR | 12 | 6 (50.00%; [25.38,74.62]) | 4 (33.33%; [13.81,60.94]) | 16.666667 | 3/1 | 0.625 | 1.7866/2.4706 | 2.8090/3.4667 | 11 | 12/12 |
| CASF-85 | SITE_CLEAN_MAXDIR | 72 | 39 (54.17%; [42.74,65.17]) | 43 (59.72%; [48.18,70.28]) | -5.555556 | 7/11 | 0.480682373047 | 1.8663/2.8938 | 1.6793/2.9163 | 59 | 72/72 |
| CASF-85 | SITE_GE_040_BIDIR | 11 | 5 (45.45%; [21.27,71.99]) | 3 (27.27%; [9.75,56.56]) | 18.181818 | 3/1 | 0.625 | 2.3011/2.6135 | 3.1547/3.6560 | 10 | 11/11 |
| CASF-85 | SITE_CLEAN_BIDIR | 73 | 40 (54.79%; [43.42,65.69]) | 44 (60.27%; [48.81,70.71]) | -5.479452 | 7/11 | 0.480682373047 | 1.7895/2.8665 | 1.6494/2.8953 | 60 | 73/73 |
| CASF-85 | LIGAND_SIMILAR | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| CASF-85 | LIGAND_CLEAN | 84 | 45 (53.57%; [42.98,63.85]) | 47 (55.95%; [45.31,66.08]) | -2.380952 | 10/12 | 0.831811904907 | 1.8663/2.8334 | 1.7622/2.9949 | 70 | 84/84 |
| CASF-85 | ANY_KNOWN_OVERLAP | 15 | 7 (46.67%; [24.81,69.88]) | 5 (33.33%; [15.18,58.29]) | 13.333333 | 3/1 | 0.625 | 2.3011/2.8141 | 3.1547/3.3346 | 13 | 15/15 |
| CASF-85 | ANY_KNOWN_CLEAN | 69 | 38 (55.07%; [43.38,66.23]) | 42 (60.87%; [49.07,71.52]) | -5.797101 | 7/11 | 0.480682373047 | 1.7895/2.8375 | 1.6494/2.9211 | 57 | 69/69 |
| CASF-85 | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 15 | 7 (46.67%; [24.81,69.88]) | 5 (33.33%; [15.18,58.29]) | 13.333333 | 3/1 | 0.625 | 2.3011/2.8141 | 3.1547/3.3346 | 13 | 15/15 |
| CASF-85 | UNKNOWN_SEPARATE_NOT_BB | 1 | 0 (0.00%; [0.00,79.35]) | 0 (0.00%; [0.00,79.35]) | 0.0 | 0/0 | 1.0 | 6.1759/6.1759 | 4.2897/4.2897 | 0 | 1/1 |
| CASF-85 | NON_BB_ONLY_OVERLAP_KNOWN | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| CASF-85 | TRULY_CLEAN_KNOWN | 69 | 38 (55.07%; [43.38,66.23]) | 42 (60.87%; [49.07,71.52]) | -5.797101 | 7/11 | 0.480682373047 | 1.7895/2.8375 | 1.6494/2.9211 | 57 | 69/69 |
| PB-120 | ALL_ORIGINAL | 120 | 86 (71.67%; [63.03,78.96]) | 74 (61.67%; [52.73,69.88]) | 10.0 | 22/10 | 0.050102459732 | 1.2332/2.1193 | 1.4095/2.5196 | 106 | 120/118 |
| PB-120 | BB_OVERLAP | 48 | 34 (70.83%; [56.82,81.76]) | 29 (60.42%; [46.31,72.98]) | 10.416667 | 7/2 | 0.1796875 | 0.9526/2.0902 | 1.4482/2.6846 | 44 | 48/47 |
| PB-120 | BB_OVERLAP_NOT_DETECTED | 67 | 47 (70.15%; [58.34,79.77]) | 40 (59.70%; [47.74,70.61]) | 10.447761 | 15/8 | 0.210039615631 | 1.3490/2.2356 | 1.5000/2.5187 | 57 | 67/66 |
| PB-120 | UNKNOWN_SEPARATE | 5 | 5 (100.00%; [56.55,100.00]) | 5 (100.00%; [56.55,100.00]) | 0.0 | 0/0 | 1.0 | 0.7985/0.8404 | 1.2210/0.9480 | 5 | 5/5 |
| PB-120 | SITE_GE_040_MAXDIR | 48 | 34 (70.83%; [56.82,81.76]) | 29 (60.42%; [46.31,72.98]) | 10.416667 | 7/2 | 0.1796875 | 0.9526/2.0902 | 1.4482/2.6846 | 44 | 48/47 |
| PB-120 | SITE_CLEAN_MAXDIR | 67 | 47 (70.15%; [58.34,79.77]) | 40 (59.70%; [47.74,70.61]) | 10.447761 | 15/8 | 0.210039615631 | 1.3490/2.2356 | 1.5000/2.5187 | 57 | 67/66 |
| PB-120 | SITE_GE_040_BIDIR | 46 | 32 (69.57%; [55.19,80.92]) | 27 (58.70%; [44.34,71.71]) | 10.869565 | 7/2 | 0.1796875 | 0.9526/2.1376 | 1.4482/2.7533 | 42 | 46/45 |
| PB-120 | SITE_CLEAN_BIDIR | 69 | 49 (71.01%; [59.43,80.38]) | 42 (60.87%; [49.07,71.52]) | 10.144928 | 15/8 | 0.210039615631 | 1.3490/2.1998 | 1.5000/2.4777 | 59 | 69/68 |
| PB-120 | LIGAND_SIMILAR | 19 | 12 (63.16%; [41.04,80.85]) | 11 (57.89%; [36.28,76.86]) | 5.263158 | 3/2 | 1.0 | 1.5349/2.0131 | 1.4928/2.6433 | 17 | 19/19 |
| PB-120 | LIGAND_CLEAN | 96 | 69 (71.88%; [62.17,79.89]) | 58 (60.42%; [50.42,69.62]) | 11.458333 | 19/8 | 0.052238985896 | 1.2662/2.2069 | 1.4345/2.5770 | 84 | 96/94 |
| PB-120 | ANY_KNOWN_OVERLAP | 49 | 35 (71.43%; [57.59,82.15]) | 29 (59.18%; [45.25,71.78]) | 12.244898 | 8/2 | 0.109375 | 0.9557/2.0737 | 1.4731/2.7993 | 45 | 49/48 |
| PB-120 | ANY_KNOWN_CLEAN | 66 | 46 (69.70%; [57.78,79.45]) | 40 (60.61%; [48.55,71.50]) | 9.090909 | 14/8 | 0.28627872467 | 1.3607/2.2501 | 1.4479/2.4310 | 56 | 66/65 |
| PB-120 | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 52 | 38 (73.08%; [59.75,83.23]) | 33 (63.46%; [49.87,75.20]) | 9.615385 | 7/2 | 0.1796875 | 0.9180/1.9793 | 1.2799/2.5395 | 48 | 52/51 |
| PB-120 | UNKNOWN_SEPARATE_NOT_BB | 1 | 1 (100.00%; [20.65,100.00]) | 1 (100.00%; [20.65,100.00]) | 0.0 | 0/0 | 1.0 | 1.6067/1.6067 | 1.5462/1.5462 | 1 | 1/1 |
| PB-120 | NON_BB_ONLY_OVERLAP_KNOWN | 1 | 1 (100.00%; [20.65,100.00]) | 0 (0.00%; [0.00,79.35]) | 100.0 | 1/0 | 1.0 | 1.2803/1.2803 | 8.3075/8.3075 | 1 | 1/1 |
| PB-120 | TRULY_CLEAN_KNOWN | 66 | 46 (69.70%; [57.78,79.45]) | 40 (60.61%; [48.55,71.50]) | 9.090909 | 14/8 | 0.28627872467 | 1.3607/2.2501 | 1.4479/2.4310 | 56 | 66/65 |
| PB-Unseen-100 | ALL_ORIGINAL | 100 | 55 (55.00%; [45.24,64.39]) | 46 (46.00%; [36.56,55.74]) | 9.0 | 19/10 | 0.136045947671 | 1.8064/2.8157 | 2.0996/3.2914 | 76 | 100/93 |
| PB-Unseen-100 | BB_OVERLAP | 43 | 28 (65.12%; [50.17,77.58]) | 19 (44.19%; [30.43,58.89]) | 20.930233 | 11/2 | 0.0224609375 | 1.4590/2.2353 | 2.1895/3.2247 | 33 | 43/40 |
| PB-Unseen-100 | BB_OVERLAP_NOT_DETECTED | 56 | 27 (48.21%; [35.67,60.99]) | 27 (48.21%; [35.67,60.99]) | 0.0 | 8/8 | 1.0 | 2.1323/3.2160 | 2.0309/3.3061 | 43 | 56/52 |
| PB-Unseen-100 | UNKNOWN_SEPARATE | 1 | 0 (0.00%; [0.00,79.35]) | 0 (0.00%; [0.00,79.35]) | 0.0 | 0/0 | 1.0 | 5.3582/5.3582 | 5.3434/5.3434 | 0 | 1/1 |
| PB-Unseen-100 | SITE_GE_040_MAXDIR | 42 | 28 (66.67%; [51.55,78.99]) | 19 (45.24%; [31.22,60.05]) | 21.428571 | 11/2 | 0.0224609375 | 1.4514/2.1618 | 2.1557/3.2069 | 33 | 42/40 |
| PB-Unseen-100 | SITE_CLEAN_MAXDIR | 57 | 27 (47.37%; [34.99,60.08]) | 27 (47.37%; [34.99,60.08]) | 0.0 | 8/8 | 1.0 | 2.2191/3.2529 | 2.0352/3.3177 | 43 | 57/52 |
| PB-Unseen-100 | SITE_GE_040_BIDIR | 39 | 27 (69.23%; [53.58,81.43]) | 19 (48.72%; [33.87,63.80]) | 20.512821 | 10/2 | 0.03857421875 | 1.3199/2.1498 | 1.9868/3.1908 | 31 | 39/37 |
| PB-Unseen-100 | SITE_CLEAN_BIDIR | 60 | 28 (46.67%; [34.63,59.11]) | 27 (45.00%; [33.09,57.51]) | 1.666667 | 9/8 | 1.0 | 2.2716/3.2062 | 2.1507/3.3226 | 45 | 60/55 |
| PB-Unseen-100 | LIGAND_SIMILAR | 13 | 9 (69.23%; [42.37,87.32]) | 5 (38.46%; [17.71,64.48]) | 30.769231 | 4/0 | 0.125 | 1.7744/2.1517 | 2.3150/3.3929 | 9 | 13/12 |
| PB-Unseen-100 | LIGAND_CLEAN | 86 | 46 (53.49%; [43.02,63.65]) | 41 (47.67%; [37.45,58.10]) | 5.813953 | 15/10 | 0.424356222153 | 1.8069/2.8865 | 2.0309/3.2522 | 67 | 86/80 |
| PB-Unseen-100 | ANY_KNOWN_OVERLAP | 43 | 28 (65.12%; [50.17,77.58]) | 19 (44.19%; [30.43,58.89]) | 20.930233 | 11/2 | 0.0224609375 | 1.4590/2.2353 | 2.1895/3.2247 | 33 | 43/40 |
| PB-Unseen-100 | ANY_KNOWN_CLEAN | 56 | 27 (48.21%; [35.67,60.99]) | 27 (48.21%; [35.67,60.99]) | 0.0 | 8/8 | 1.0 | 2.1323/3.2160 | 2.0309/3.3061 | 43 | 56/52 |
| PB-Unseen-100 | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 43 | 28 (65.12%; [50.17,77.58]) | 19 (44.19%; [30.43,58.89]) | 20.930233 | 11/2 | 0.0224609375 | 1.4590/2.2353 | 2.1895/3.2247 | 33 | 43/40 |
| PB-Unseen-100 | UNKNOWN_SEPARATE_NOT_BB | 1 | 0 (0.00%; [0.00,79.35]) | 0 (0.00%; [0.00,79.35]) | 0.0 | 0/0 | 1.0 | 5.3582/5.3582 | 5.3434/5.3434 | 0 | 1/1 |
| PB-Unseen-100 | NON_BB_ONLY_OVERLAP_KNOWN | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| PB-Unseen-100 | TRULY_CLEAN_KNOWN | 56 | 27 (48.21%; [35.67,60.99]) | 27 (48.21%; [35.67,60.99]) | 0.0 | 8/8 | 1.0 | 2.1323/3.2160 | 2.0309/3.3061 | 43 | 56/52 |
| Sealed-R3 | ALL_ORIGINAL | 180 | 87 (48.33%; [41.14,55.59]) | 81 (45.00%; [37.91,52.30]) | 3.333333 | 17/11 | 0.344928450882 | 2.0900/2.8860 | 2.5255/3.1477 | 136 | 180/179 |
| Sealed-R3 | BB_OVERLAP | 16 | 13 (81.25%; [56.99,93.41]) | 13 (81.25%; [56.99,93.41]) | 0.0 | 2/2 | 1.0 | 0.8264/1.4072 | 1.3063/1.5068 | 14 | 16/16 |
| Sealed-R3 | BB_OVERLAP_NOT_DETECTED | 164 | 74 (45.12%; [37.70,52.76]) | 68 (41.46%; [34.20,49.11]) | 3.658537 | 15/9 | 0.307456254959 | 2.3005/3.0303 | 2.9102/3.3078 | 122 | 164/163 |
| Sealed-R3 | UNKNOWN_SEPARATE | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3 | SITE_GE_040_MAXDIR | 15 | 12 (80.00%; [54.81,92.95]) | 13 (86.67%; [62.12,96.26]) | -6.666667 | 1/2 | 1.0 | 0.8275/1.4612 | 1.2640/1.4340 | 13 | 15/15 |
| Sealed-R3 | SITE_CLEAN_MAXDIR | 165 | 75 (45.45%; [38.05,53.07]) | 68 (41.21%; [33.98,48.84]) | 4.242424 | 16/9 | 0.229522943497 | 2.2684/3.0156 | 2.8145/3.3035 | 123 | 165/164 |
| Sealed-R3 | SITE_GE_040_BIDIR | 10 | 7 (70.00%; [39.68,89.22]) | 9 (90.00%; [59.58,98.21]) | -20.0 | 0/2 | 0.5 | 0.8993/1.7796 | 1.5027/1.5300 | 8 | 10/10 |
| Sealed-R3 | SITE_CLEAN_BIDIR | 170 | 80 (47.06%; [39.70,54.54]) | 72 (42.35%; [35.17,49.87]) | 4.705882 | 17/9 | 0.168637543917 | 2.1634/2.9511 | 2.6985/3.2429 | 128 | 170/169 |
| Sealed-R3 | LIGAND_SIMILAR | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3 | LIGAND_CLEAN | 180 | 87 (48.33%; [41.14,55.59]) | 81 (45.00%; [37.91,52.30]) | 3.333333 | 17/11 | 0.344928450882 | 2.0900/2.8860 | 2.5255/3.1477 | 136 | 180/179 |
| Sealed-R3 | ANY_KNOWN_OVERLAP | 16 | 13 (81.25%; [56.99,93.41]) | 13 (81.25%; [56.99,93.41]) | 0.0 | 2/2 | 1.0 | 0.8264/1.4072 | 1.3063/1.5068 | 14 | 16/16 |
| Sealed-R3 | ANY_KNOWN_CLEAN | 164 | 74 (45.12%; [37.70,52.76]) | 68 (41.46%; [34.20,49.11]) | 3.658537 | 15/9 | 0.307456254959 | 2.3005/3.0303 | 2.9102/3.3078 | 122 | 164/163 |
| Sealed-R3 | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 16 | 13 (81.25%; [56.99,93.41]) | 13 (81.25%; [56.99,93.41]) | 0.0 | 2/2 | 1.0 | 0.8264/1.4072 | 1.3063/1.5068 | 14 | 16/16 |
| Sealed-R3 | UNKNOWN_SEPARATE_NOT_BB | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3 | NON_BB_ONLY_OVERLAP_KNOWN | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3 | TRULY_CLEAN_KNOWN | 164 | 74 (45.12%; [37.70,52.76]) | 68 (41.46%; [34.20,49.11]) | 3.658537 | 15/9 | 0.307456254959 | 2.3005/3.0303 | 2.9102/3.3078 | 122 | 164/163 |
| Sealed-R4-Drug | ALL_ORIGINAL | 120 | 62 (51.67%; [42.81,60.42]) | 47 (39.17%; [30.90,48.11]) | 12.5 | 22/7 | 0.008130058646 | 1.8329/3.2379 | 2.5619/3.7110 | None | 119/115 |
| Sealed-R4-Drug | BB_OVERLAP | 42 | 22 (52.38%; [37.72,66.64]) | 17 (40.48%; [27.04,55.51]) | 11.904762 | 9/4 | 0.266845703125 | 1.7416/3.5488 | 2.5077/4.0707 | None | 41/38 |
| Sealed-R4-Drug | BB_OVERLAP_NOT_DETECTED | 77 | 40 (51.95%; [40.96,62.75]) | 30 (38.96%; [28.84,50.13]) | 12.987013 | 13/3 | 0.021270751953 | 1.8569/3.0137 | 2.5638/3.4645 | None | 77/76 |
| Sealed-R4-Drug | UNKNOWN_SEPARATE | 1 | 0 (0.00%; [0.00,79.35]) | 0 (0.00%; [0.00,79.35]) | 0.0 | 0/0 | 1.0 | 7.4500/7.4500 | 7.5876/7.5876 | None | 1/1 |
| Sealed-R4-Drug | SITE_GE_040_MAXDIR | 40 | 22 (55.00%; [39.83,69.29]) | 17 (42.50%; [28.51,57.80]) | 12.5 | 9/4 | 0.266845703125 | 1.6057/3.3706 | 2.1965/3.9188 | None | 40/37 |
| Sealed-R4-Drug | SITE_CLEAN_MAXDIR | 79 | 40 (50.63%; [39.84,61.37]) | 30 (37.97%; [28.07,49.00]) | 12.658228 | 13/3 | 0.021270751953 | 1.8857/3.1175 | 2.5905/3.5567 | None | 78/77 |
| Sealed-R4-Drug | SITE_GE_040_BIDIR | 37 | 20 (54.05%; [38.38,68.96]) | 15 (40.54%; [26.35,56.51]) | 13.513514 | 9/4 | 0.266845703125 | 1.7034/3.3631 | 2.4554/3.9581 | None | 37/34 |
| Sealed-R4-Drug | SITE_CLEAN_BIDIR | 82 | 42 (51.22%; [40.59,61.74]) | 32 (39.02%; [29.18,49.85]) | 12.195122 | 13/3 | 0.021270751953 | 1.8713/3.1301 | 2.5771/3.5523 | None | 81/80 |
| Sealed-R4-Drug | LIGAND_SIMILAR | 7 | 4 (57.14%; [25.05,84.18]) | 3 (42.86%; [15.82,74.95]) | 14.285714 | 2/1 | 1.0 | 1.5079/3.6996 | 6.2216/4.9807 | None | 7/7 |
| Sealed-R4-Drug | LIGAND_CLEAN | 112 | 58 (51.79%; [42.63,60.83]) | 44 (39.29%; [30.74,48.54]) | 12.5 | 20/6 | 0.009355306625 | 1.8329/3.1715 | 2.5279/3.5970 | None | 111/107 |
| Sealed-R4-Drug | ANY_KNOWN_OVERLAP | 42 | 22 (52.38%; [37.72,66.64]) | 17 (40.48%; [27.04,55.51]) | 11.904762 | 9/4 | 0.266845703125 | 1.7416/3.5488 | 2.5077/4.0707 | None | 41/38 |
| Sealed-R4-Drug | ANY_KNOWN_CLEAN | 77 | 40 (51.95%; [40.96,62.75]) | 30 (38.96%; [28.84,50.13]) | 12.987013 | 13/3 | 0.021270751953 | 1.8569/3.0137 | 2.5638/3.4645 | None | 77/76 |
| Sealed-R4-Drug | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 43 | 22 (51.16%; [36.75,65.38]) | 17 (39.53%; [26.37,54.42]) | 11.627907 | 9/4 | 0.266845703125 | 1.7797/3.6395 | 2.5600/4.1525 | None | 42/39 |
| Sealed-R4-Drug | UNKNOWN_SEPARATE_NOT_BB | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R4-Drug | NON_BB_ONLY_OVERLAP_KNOWN | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R4-Drug | TRULY_CLEAN_KNOWN | 77 | 40 (51.95%; [40.96,62.75]) | 30 (38.96%; [28.84,50.13]) | 12.987013 | 13/3 | 0.021270751953 | 1.8569/3.0137 | 2.5638/3.4645 | None | 77/76 |
| Sealed-R3-SourceA | ALL_ORIGINAL | 41 | 30 (73.17%; [58.07,84.31]) | 27 (65.85%; [50.55,78.44]) | 7.317073 | 7/4 | 0.548828125 | 1.0269/1.6047 | 1.3186/2.0838 | 38 | 41/40 |
| Sealed-R3-SourceA | BB_OVERLAP | 8 | 6 (75.00%; [40.93,92.85]) | 6 (75.00%; [40.93,92.85]) | 0.0 | 2/2 | 1.0 | 0.7843/1.4186 | 1.6179/1.6782 | 7 | 8/8 |
| Sealed-R3-SourceA | BB_OVERLAP_NOT_DETECTED | 33 | 24 (72.73%; [55.78,84.93]) | 21 (63.64%; [46.62,77.81]) | 9.090909 | 5/2 | 0.453125 | 1.0332/1.6498 | 1.2831/2.1822 | 31 | 33/32 |
| Sealed-R3-SourceA | UNKNOWN_SEPARATE | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceA | SITE_GE_040_MAXDIR | 7 | 5 (71.43%; [35.89,91.78]) | 6 (85.71%; [48.69,97.43]) | -14.285714 | 1/2 | 1.0 | 0.9711/1.5359 | 1.3486/1.5468 | 6 | 7/7 |
| Sealed-R3-SourceA | SITE_CLEAN_MAXDIR | 34 | 25 (73.53%; [56.88,85.40]) | 21 (61.76%; [45.04,76.10]) | 11.764706 | 6/2 | 0.2890625 | 1.0300/1.6189 | 1.3008/2.1944 | 32 | 34/33 |
| Sealed-R3-SourceA | SITE_GE_040_BIDIR | 3 | 1 (33.33%; [6.15,79.23]) | 3 (100.00%; [43.85,100.00]) | -66.666667 | 0/2 | 0.5 | 2.2625/2.5365 | 1.8873/1.7234 | 2 | 3/3 |
| Sealed-R3-SourceA | SITE_CLEAN_BIDIR | 38 | 29 (76.32%; [60.79,87.01]) | 24 (63.16%; [47.28,76.62]) | 13.157895 | 7/2 | 0.1796875 | 1.0106/1.5311 | 1.2523/2.1123 | 36 | 38/37 |
| Sealed-R3-SourceA | LIGAND_SIMILAR | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceA | LIGAND_CLEAN | 41 | 30 (73.17%; [58.07,84.31]) | 27 (65.85%; [50.55,78.44]) | 7.317073 | 7/4 | 0.548828125 | 1.0269/1.6047 | 1.3186/2.0838 | 38 | 41/40 |
| Sealed-R3-SourceA | ANY_KNOWN_OVERLAP | 8 | 6 (75.00%; [40.93,92.85]) | 6 (75.00%; [40.93,92.85]) | 0.0 | 2/2 | 1.0 | 0.7843/1.4186 | 1.6179/1.6782 | 7 | 8/8 |
| Sealed-R3-SourceA | ANY_KNOWN_CLEAN | 33 | 24 (72.73%; [55.78,84.93]) | 21 (63.64%; [46.62,77.81]) | 9.090909 | 5/2 | 0.453125 | 1.0332/1.6498 | 1.2831/2.1822 | 31 | 33/32 |
| Sealed-R3-SourceA | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 8 | 6 (75.00%; [40.93,92.85]) | 6 (75.00%; [40.93,92.85]) | 0.0 | 2/2 | 1.0 | 0.7843/1.4186 | 1.6179/1.6782 | 7 | 8/8 |
| Sealed-R3-SourceA | UNKNOWN_SEPARATE_NOT_BB | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceA | NON_BB_ONLY_OVERLAP_KNOWN | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceA | TRULY_CLEAN_KNOWN | 33 | 24 (72.73%; [55.78,84.93]) | 21 (63.64%; [46.62,77.81]) | 9.090909 | 5/2 | 0.453125 | 1.0332/1.6498 | 1.2831/2.1822 | 31 | 33/32 |
| Sealed-R3-SourceB | ALL_ORIGINAL | 52 | 37 (71.15%; [57.73,81.67]) | 35 (67.31%; [53.76,78.48]) | 3.846154 | 4/2 | 0.6875 | 0.8643/1.7752 | 1.0414/2.0640 | 44 | 52/52 |
| Sealed-R3-SourceB | BB_OVERLAP | 8 | 7 (87.50%; [52.91,97.76]) | 7 (87.50%; [52.91,97.76]) | 0.0 | 0/0 | 1.0 | 0.8264/1.3958 | 1.0590/1.3354 | 7 | 8/8 |
| Sealed-R3-SourceB | BB_OVERLAP_NOT_DETECTED | 44 | 30 (68.18%; [53.44,80.00]) | 28 (63.64%; [48.87,76.22]) | 4.545455 | 4/2 | 0.6875 | 0.9403/1.8442 | 1.0414/2.1964 | 37 | 44/44 |
| Sealed-R3-SourceB | UNKNOWN_SEPARATE | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceB | SITE_GE_040_MAXDIR | 8 | 7 (87.50%; [52.91,97.76]) | 7 (87.50%; [52.91,97.76]) | 0.0 | 0/0 | 1.0 | 0.8264/1.3958 | 1.0590/1.3354 | 7 | 8/8 |
| Sealed-R3-SourceB | SITE_CLEAN_MAXDIR | 44 | 30 (68.18%; [53.44,80.00]) | 28 (63.64%; [48.87,76.22]) | 4.545455 | 4/2 | 0.6875 | 0.9403/1.8442 | 1.0414/2.1964 | 37 | 44/44 |
| Sealed-R3-SourceB | SITE_GE_040_BIDIR | 7 | 6 (85.71%; [48.69,97.43]) | 6 (85.71%; [48.69,97.43]) | 0.0 | 0/0 | 1.0 | 0.8252/1.4552 | 1.2640/1.4471 | 6 | 7/7 |
| Sealed-R3-SourceB | SITE_CLEAN_BIDIR | 45 | 31 (68.89%; [54.34,80.47]) | 29 (64.44%; [49.84,76.78]) | 4.444444 | 4/2 | 0.6875 | 0.9794/1.8250 | 1.0319/2.1599 | 38 | 45/45 |
| Sealed-R3-SourceB | LIGAND_SIMILAR | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceB | LIGAND_CLEAN | 52 | 37 (71.15%; [57.73,81.67]) | 35 (67.31%; [53.76,78.48]) | 3.846154 | 4/2 | 0.6875 | 0.8643/1.7752 | 1.0414/2.0640 | 44 | 52/52 |
| Sealed-R3-SourceB | ANY_KNOWN_OVERLAP | 8 | 7 (87.50%; [52.91,97.76]) | 7 (87.50%; [52.91,97.76]) | 0.0 | 0/0 | 1.0 | 0.8264/1.3958 | 1.0590/1.3354 | 7 | 8/8 |
| Sealed-R3-SourceB | ANY_KNOWN_CLEAN | 44 | 30 (68.18%; [53.44,80.00]) | 28 (63.64%; [48.87,76.22]) | 4.545455 | 4/2 | 0.6875 | 0.9403/1.8442 | 1.0414/2.1964 | 37 | 44/44 |
| Sealed-R3-SourceB | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 8 | 7 (87.50%; [52.91,97.76]) | 7 (87.50%; [52.91,97.76]) | 0.0 | 0/0 | 1.0 | 0.8264/1.3958 | 1.0590/1.3354 | 7 | 8/8 |
| Sealed-R3-SourceB | UNKNOWN_SEPARATE_NOT_BB | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceB | NON_BB_ONLY_OVERLAP_KNOWN | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceB | TRULY_CLEAN_KNOWN | 44 | 30 (68.18%; [53.44,80.00]) | 28 (63.64%; [48.87,76.22]) | 4.545455 | 4/2 | 0.6875 | 0.9403/1.8442 | 1.0414/2.1964 | 37 | 44/44 |
| Sealed-R3-SourceC | ALL_ORIGINAL | 87 | 20 (22.99%; [15.40,32.86]) | 19 (21.84%; [14.45,31.61]) | 1.149425 | 6/5 | 1.0 | 4.4065/4.1538 | 4.5861/4.2968 | 54 | 87/87 |
| Sealed-R3-SourceC | BB_OVERLAP | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceC | BB_OVERLAP_NOT_DETECTED | 87 | 20 (22.99%; [15.40,32.86]) | 19 (21.84%; [14.45,31.61]) | 1.149425 | 6/5 | 1.0 | 4.4065/4.1538 | 4.5861/4.2968 | 54 | 87/87 |
| Sealed-R3-SourceC | UNKNOWN_SEPARATE | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceC | SITE_GE_040_MAXDIR | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceC | SITE_CLEAN_MAXDIR | 87 | 20 (22.99%; [15.40,32.86]) | 19 (21.84%; [14.45,31.61]) | 1.149425 | 6/5 | 1.0 | 4.4065/4.1538 | 4.5861/4.2968 | 54 | 87/87 |
| Sealed-R3-SourceC | SITE_GE_040_BIDIR | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceC | SITE_CLEAN_BIDIR | 87 | 20 (22.99%; [15.40,32.86]) | 19 (21.84%; [14.45,31.61]) | 1.149425 | 6/5 | 1.0 | 4.4065/4.1538 | 4.5861/4.2968 | 54 | 87/87 |
| Sealed-R3-SourceC | LIGAND_SIMILAR | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceC | LIGAND_CLEAN | 87 | 20 (22.99%; [15.40,32.86]) | 19 (21.84%; [14.45,31.61]) | 1.149425 | 6/5 | 1.0 | 4.4065/4.1538 | 4.5861/4.2968 | 54 | 87/87 |
| Sealed-R3-SourceC | ANY_KNOWN_OVERLAP | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceC | ANY_KNOWN_CLEAN | 87 | 20 (22.99%; [15.40,32.86]) | 19 (21.84%; [14.45,31.61]) | 1.149425 | 6/5 | 1.0 | 4.4065/4.1538 | 4.5861/4.2968 | 54 | 87/87 |
| Sealed-R3-SourceC | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceC | UNKNOWN_SEPARATE_NOT_BB | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceC | NON_BB_ONLY_OVERLAP_KNOWN | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceC | TRULY_CLEAN_KNOWN | 87 | 20 (22.99%; [15.40,32.86]) | 19 (21.84%; [14.45,31.61]) | 1.149425 | 6/5 | 1.0 | 4.4065/4.1538 | 4.5861/4.2968 | 54 | 87/87 |
| Sealed-R3-SourceAB | ALL_ORIGINAL | 93 | 67 (72.04%; [62.19,80.15]) | 62 (66.67%; [56.59,75.42]) | 5.376344 | 11/6 | 0.332305908203 | 0.9794/1.7000 | 1.2640/2.0727 | 82 | 93/92 |
| Sealed-R3-SourceAB | BB_OVERLAP | 16 | 13 (81.25%; [56.99,93.41]) | 13 (81.25%; [56.99,93.41]) | 0.0 | 2/2 | 1.0 | 0.8264/1.4072 | 1.3063/1.5068 | 14 | 16/16 |
| Sealed-R3-SourceAB | BB_OVERLAP_NOT_DETECTED | 77 | 54 (70.13%; [59.15,79.20]) | 49 (63.64%; [52.48,73.49]) | 6.493506 | 9/4 | 0.266845703125 | 1.0205/1.7609 | 1.2215/2.1903 | 68 | 77/76 |
| Sealed-R3-SourceAB | UNKNOWN_SEPARATE | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceAB | SITE_GE_040_MAXDIR | 15 | 12 (80.00%; [54.81,92.95]) | 13 (86.67%; [62.12,96.26]) | -6.666667 | 1/2 | 1.0 | 0.8275/1.4612 | 1.2640/1.4340 | 13 | 15/15 |
| Sealed-R3-SourceAB | SITE_CLEAN_MAXDIR | 78 | 55 (70.51%; [59.62,79.48]) | 49 (62.82%; [51.73,72.71]) | 7.692308 | 10/4 | 0.179565429688 | 1.0175/1.7460 | 1.2523/2.1956 | 69 | 78/77 |
| Sealed-R3-SourceAB | SITE_GE_040_BIDIR | 10 | 7 (70.00%; [39.68,89.22]) | 9 (90.00%; [59.58,98.21]) | -20.0 | 0/2 | 0.5 | 0.8993/1.7796 | 1.5027/1.5300 | 8 | 10/10 |
| Sealed-R3-SourceAB | SITE_CLEAN_BIDIR | 83 | 60 (72.29%; [61.84,80.77]) | 53 (63.86%; [53.12,73.37]) | 8.433735 | 11/4 | 0.118469238281 | 0.9943/1.6904 | 1.1795/2.1381 | 74 | 83/82 |
| Sealed-R3-SourceAB | LIGAND_SIMILAR | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceAB | LIGAND_CLEAN | 93 | 67 (72.04%; [62.19,80.15]) | 62 (66.67%; [56.59,75.42]) | 5.376344 | 11/6 | 0.332305908203 | 0.9794/1.7000 | 1.2640/2.0727 | 82 | 93/92 |
| Sealed-R3-SourceAB | ANY_KNOWN_OVERLAP | 16 | 13 (81.25%; [56.99,93.41]) | 13 (81.25%; [56.99,93.41]) | 0.0 | 2/2 | 1.0 | 0.8264/1.4072 | 1.3063/1.5068 | 14 | 16/16 |
| Sealed-R3-SourceAB | ANY_KNOWN_CLEAN | 77 | 54 (70.13%; [59.15,79.20]) | 49 (63.64%; [52.48,73.49]) | 6.493506 | 9/4 | 0.266845703125 | 1.0205/1.7609 | 1.2215/2.1903 | 68 | 77/76 |
| Sealed-R3-SourceAB | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 16 | 13 (81.25%; [56.99,93.41]) | 13 (81.25%; [56.99,93.41]) | 0.0 | 2/2 | 1.0 | 0.8264/1.4072 | 1.3063/1.5068 | 14 | 16/16 |
| Sealed-R3-SourceAB | UNKNOWN_SEPARATE_NOT_BB | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceAB | NON_BB_ONLY_OVERLAP_KNOWN | 0 | 0 (NA) | 0 (NA) | None | 0/0 | 1.0 | NA | NA | None | None/None |
| Sealed-R3-SourceAB | TRULY_CLEAN_KNOWN | 77 | 54 (70.13%; [59.15,79.20]) | 49 (63.64%; [52.48,73.49]) | 6.493506 | 9/4 | 0.266845703125 | 1.0205/1.7609 | 1.2215/2.1903 | 68 | 77/76 |
| DRUG_LIKE_SEALED_398 | ALL_ORIGINAL | 398 | 253 (63.57%; [58.73,68.15]) | 229 (57.54%; [52.63,62.30]) | 6.030151 | 62/38 | 0.020978735678 | 1.3894/2.3572 | 1.6051/2.7139 | 334 | 398/388 |
| DRUG_LIKE_SEALED_398 | BB_OVERLAP | 122 | 82 (67.21%; [58.47,74.91]) | 66 (54.10%; [45.27,62.68]) | 13.114754 | 23/7 | 0.00522287935 | 1.2376/2.1408 | 1.8667/2.8004 | 104 | 122/118 |
| DRUG_LIKE_SEALED_398 | BB_OVERLAP_NOT_DETECTED | 269 | 166 (61.71%; [55.77,67.32]) | 158 (58.74%; [52.77,64.46]) | 2.973978 | 39/31 | 0.402963075046 | 1.4278/2.4582 | 1.5711/2.6918 | 225 | 269/263 |
| DRUG_LIKE_SEALED_398 | UNKNOWN_SEPARATE | 7 | 5 (71.43%; [35.89,91.78]) | 5 (71.43%; [35.89,91.78]) | 0.0 | 0/0 | 1.0 | 1.0333/2.2480 | 1.3388/2.0533 | 5 | 7/7 |
| DRUG_LIKE_SEALED_398 | SITE_GE_040_MAXDIR | 117 | 80 (68.38%; [59.48,76.10]) | 65 (55.56%; [46.52,64.24]) | 12.820513 | 22/7 | 0.008130058646 | 1.2363/2.0743 | 1.8048/2.7920 | 101 | 117/114 |
| DRUG_LIKE_SEALED_398 | SITE_CLEAN_MAXDIR | 274 | 168 (61.31%; [55.43,66.89]) | 159 (58.03%; [52.11,63.72]) | 3.284672 | 40/31 | 0.34247099842 | 1.4280/2.4808 | 1.5965/2.6974 | 228 | 274/267 |
| DRUG_LIKE_SEALED_398 | SITE_GE_040_BIDIR | 106 | 71 (66.98%; [57.57,75.20]) | 58 (54.72%; [45.24,63.86]) | 12.264151 | 20/7 | 0.019157290459 | 1.2376/2.1577 | 1.8316/2.8926 | 91 | 106/103 |
| DRUG_LIKE_SEALED_398 | SITE_CLEAN_BIDIR | 285 | 177 (62.11%; [56.35,67.54]) | 166 (58.25%; [52.45,63.82]) | 3.859649 | 42/31 | 0.241644723141 | 1.4278/2.4341 | 1.5941/2.6636 | 238 | 285/278 |
| DRUG_LIKE_SEALED_398 | LIGAND_SIMILAR | 32 | 21 (65.62%; [48.31,79.59]) | 16 (50.00%; [33.63,66.37]) | 15.625 | 7/2 | 0.1796875 | 1.5652/2.0694 | 2.0544/2.9478 | 26 | 32/31 |
| DRUG_LIKE_SEALED_398 | LIGAND_CLEAN | 359 | 227 (63.23%; [58.13,68.05]) | 208 (57.94%; [52.77,62.93]) | 5.292479 | 55/36 | 0.05857352841 | 1.3724/2.3850 | 1.6001/2.7059 | 303 | 359/350 |
| DRUG_LIKE_SEALED_398 | ANY_KNOWN_OVERLAP | 123 | 83 (67.48%; [58.78,75.12]) | 66 (53.66%; [44.87,62.23]) | 13.821138 | 24/7 | 0.003326892853 | 1.2389/2.1338 | 1.8749/2.8452 | 105 | 123/119 |
| DRUG_LIKE_SEALED_398 | ANY_KNOWN_CLEAN | 268 | 165 (61.57%; [55.62,67.19]) | 158 (58.96%; [52.98,64.68]) | 2.61194 | 38/31 | 0.470368531858 | 1.4280/2.4626 | 1.5645/2.6709 | 224 | 268/262 |
| DRUG_LIKE_SEALED_398 | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 126 | 86 (68.25%; [59.69,75.74]) | 70 (55.56%; [46.84,63.94]) | 12.698413 | 23/7 | 0.00522287935 | 1.1826/2.0934 | 1.7919/2.7368 | 108 | 126/122 |
| DRUG_LIKE_SEALED_398 | UNKNOWN_SEPARATE_NOT_BB | 3 | 1 (33.33%; [6.15,79.23]) | 1 (33.33%; [6.15,79.23]) | 0.0 | 0/0 | 1.0 | 5.3582/4.3803 | 4.2897/3.7264 | 1 | 3/3 |
| DRUG_LIKE_SEALED_398 | NON_BB_ONLY_OVERLAP_KNOWN | 1 | 1 (100.00%; [20.65,100.00]) | 0 (0.00%; [0.00,79.35]) | 100.0 | 1/0 | 1.0 | 1.2803/1.2803 | 8.3075/8.3075 | 1 | 1/1 |
| DRUG_LIKE_SEALED_398 | TRULY_CLEAN_KNOWN | 268 | 165 (61.57%; [55.62,67.19]) | 158 (58.96%; [52.98,64.68]) | 2.61194 | 38/31 | 0.470368531858 | 1.4280/2.4626 | 1.5645/2.6709 | 224 | 268/262 |
| DRUG_LIKE_4COHORT_425 | ALL_ORIGINAL | 425 | 248 (58.35%; [53.61,62.94]) | 214 (50.35%; [45.62,55.08]) | 8.0 | 73/39 | 0.001694682255 | 1.5916/2.7497 | 1.9163/3.1357 | None | 424/411 |
| DRUG_LIKE_4COHORT_425 | BB_OVERLAP | 148 | 91 (61.49%; [53.45,68.94]) | 70 (47.30%; [39.42,55.31]) | 14.189189 | 30/9 | 0.001065019635 | 1.4743/2.6196 | 2.0544/3.3007 | None | 147/140 |
| DRUG_LIKE_4COHORT_425 | BB_OVERLAP_NOT_DETECTED | 269 | 152 (56.51%; [50.53,62.30]) | 139 (51.67%; [45.72,57.58]) | 4.832714 | 43/30 | 0.159711683118 | 1.7378/2.8168 | 1.9103/3.0565 | None | 269/263 |
| DRUG_LIKE_4COHORT_425 | UNKNOWN_SEPARATE | 8 | 5 (62.50%; [30.57,86.32]) | 5 (62.50%; [30.57,86.32]) | 0.0 | 0/0 | 1.0 | 1.3200/2.8982 | 1.4425/2.7451 | None | 8/8 |
| DRUG_LIKE_4COHORT_425 | SITE_GE_040_MAXDIR | 142 | 90 (63.38%; [55.20,70.85]) | 69 (48.59%; [40.52,56.74]) | 14.788732 | 30/9 | 0.001065019635 | 1.4514/2.5042 | 1.9269/3.2528 | None | 142/136 |
| DRUG_LIKE_4COHORT_425 | SITE_CLEAN_MAXDIR | 275 | 153 (55.64%; [49.73,61.39]) | 140 (50.91%; [45.03,56.76]) | 4.727273 | 43/30 | 0.159711683118 | 1.8033/2.8721 | 1.9369/3.0866 | None | 274/267 |
| DRUG_LIKE_4COHORT_425 | SITE_GE_040_BIDIR | 133 | 84 (63.16%; [54.70,70.88]) | 64 (48.12%; [39.80,56.54]) | 15.037594 | 29/9 | 0.001658052526 | 1.4439/2.5215 | 1.9376/3.2914 | None | 133/127 |
| DRUG_LIKE_4COHORT_425 | SITE_CLEAN_BIDIR | 284 | 159 (55.99%; [50.17,61.64]) | 145 (51.06%; [45.27,56.82]) | 4.929577 | 44/30 | 0.130177680319 | 1.7636/2.8524 | 1.9266/3.0738 | None | 283/276 |
| DRUG_LIKE_4COHORT_425 | LIGAND_SIMILAR | 39 | 25 (64.10%; [48.42,77.26]) | 19 (48.72%; [33.87,63.80]) | 15.384615 | 9/3 | 0.14599609375 | 1.5349/2.3620 | 2.1220/3.3127 | None | 39/38 |
| DRUG_LIKE_4COHORT_425 | LIGAND_CLEAN | 378 | 218 (57.67%; [52.64,62.55]) | 190 (50.26%; [45.25,55.28]) | 7.407407 | 64/36 | 0.006637120516 | 1.6051/2.7865 | 1.9160/3.1257 | None | 377/365 |
| DRUG_LIKE_4COHORT_425 | ANY_KNOWN_OVERLAP | 149 | 92 (61.74%; [53.74,69.16]) | 70 (46.98%; [39.14,54.97]) | 14.765101 | 31/9 | 0.000679548255 | 1.4704/2.6107 | 2.1220/3.3343 | None | 148/141 |
| DRUG_LIKE_4COHORT_425 | ANY_KNOWN_CLEAN | 268 | 151 (56.34%; [50.36,62.15]) | 139 (51.87%; [45.90,57.78]) | 4.477612 | 42/30 | 0.194505165867 | 1.7636/2.8226 | 1.9033/3.0370 | None | 268/262 |
| DRUG_LIKE_4COHORT_425 | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 153 | 95 (62.09%; [54.20,69.39]) | 74 (48.37%; [40.59,56.23]) | 13.72549 | 30/9 | 0.001065019635 | 1.4590/2.5997 | 1.9376/3.2633 | None | 152/145 |
| DRUG_LIKE_4COHORT_425 | UNKNOWN_SEPARATE_NOT_BB | 3 | 1 (33.33%; [6.15,79.23]) | 1 (33.33%; [6.15,79.23]) | 0.0 | 0/0 | 1.0 | 5.3582/4.3803 | 4.2897/3.7264 | 1 | 3/3 |
| DRUG_LIKE_4COHORT_425 | NON_BB_ONLY_OVERLAP_KNOWN | 1 | 1 (100.00%; [20.65,100.00]) | 0 (0.00%; [0.00,79.35]) | 100.0 | 1/0 | 1.0 | 1.2803/1.2803 | 8.3075/8.3075 | 1 | 1/1 |
| DRUG_LIKE_4COHORT_425 | TRULY_CLEAN_KNOWN | 268 | 151 (56.34%; [50.36,62.15]) | 139 (51.87%; [45.90,57.78]) | 4.477612 | 42/30 | 0.194505165867 | 1.7636/2.8226 | 1.9033/3.0370 | None | 268/262 |
| ALL4_SEALED_485 | ALL_ORIGINAL | 485 | 273 (56.29%; [51.84,60.64]) | 248 (51.13%; [46.69,55.56]) | 5.154639 | 68/43 | 0.022297954802 | 1.6494/2.6795 | 1.9342/2.9978 | 388 | 485/475 |
| ALL4_SEALED_485 | BB_OVERLAP | 122 | 82 (67.21%; [58.47,74.91]) | 66 (54.10%; [45.27,62.68]) | 13.114754 | 23/7 | 0.00522287935 | 1.2376/2.1408 | 1.8667/2.8004 | 104 | 122/118 |
| ALL4_SEALED_485 | BB_OVERLAP_NOT_DETECTED | 356 | 186 (52.25%; [47.06,57.38]) | 177 (49.72%; [44.56,54.89]) | 2.52809 | 45/36 | 0.374174417605 | 1.9395/2.8726 | 2.0043/3.0841 | 279 | 356/350 |
| ALL4_SEALED_485 | UNKNOWN_SEPARATE | 7 | 5 (71.43%; [35.89,91.78]) | 5 (71.43%; [35.89,91.78]) | 0.0 | 0/0 | 1.0 | 1.0333/2.2480 | 1.3388/2.0533 | 5 | 7/7 |
| ALL4_SEALED_485 | SITE_GE_040_MAXDIR | 117 | 80 (68.38%; [59.48,76.10]) | 65 (55.56%; [46.52,64.24]) | 12.820513 | 22/7 | 0.008130058646 | 1.2363/2.0743 | 1.8048/2.7920 | 101 | 117/114 |
| ALL4_SEALED_485 | SITE_CLEAN_MAXDIR | 361 | 188 (52.08%; [46.93,57.18]) | 178 (49.31%; [44.18,54.44]) | 2.770083 | 46/36 | 0.320293363638 | 1.9406/2.8840 | 2.0352/3.0829 | 282 | 361/354 |
| ALL4_SEALED_485 | SITE_GE_040_BIDIR | 106 | 71 (66.98%; [57.57,75.20]) | 58 (54.72%; [45.24,63.86]) | 12.264151 | 20/7 | 0.019157290459 | 1.2376/2.1577 | 1.8316/2.8926 | 91 | 106/103 |
| ALL4_SEALED_485 | SITE_CLEAN_BIDIR | 372 | 197 (52.96%; [47.88,57.97]) | 185 (49.73%; [44.68,54.79]) | 3.225806 | 48/36 | 0.229864406969 | 1.8637/2.8363 | 2.0043/3.0456 | 292 | 372/365 |
| ALL4_SEALED_485 | LIGAND_SIMILAR | 32 | 21 (65.62%; [48.31,79.59]) | 16 (50.00%; [33.63,66.37]) | 15.625 | 7/2 | 0.1796875 | 1.5652/2.0694 | 2.0544/2.9478 | 26 | 32/31 |
| ALL4_SEALED_485 | LIGAND_CLEAN | 446 | 247 (55.38%; [50.74,59.93]) | 227 (50.90%; [46.27,55.51]) | 4.484305 | 61/41 | 0.059400536903 | 1.6722/2.7300 | 1.9355/3.0162 | 357 | 446/437 |
| ALL4_SEALED_485 | ANY_KNOWN_OVERLAP | 123 | 83 (67.48%; [58.78,75.12]) | 66 (53.66%; [44.87,62.23]) | 13.821138 | 24/7 | 0.003326892853 | 1.2389/2.1338 | 1.8749/2.8452 | 105 | 123/119 |
| ALL4_SEALED_485 | ANY_KNOWN_CLEAN | 355 | 185 (52.11%; [46.92,57.26]) | 177 (49.86%; [44.69,55.03]) | 2.253521 | 44/36 | 0.434042255345 | 1.9406/2.8771 | 1.9819/3.0693 | 278 | 355/349 |
| ALL4_SEALED_485 | BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE | 126 | 86 (68.25%; [59.69,75.74]) | 70 (55.56%; [46.84,63.94]) | 12.698413 | 23/7 | 0.00522287935 | 1.1826/2.0934 | 1.7919/2.7368 | 108 | 126/122 |
| ALL4_SEALED_485 | UNKNOWN_SEPARATE_NOT_BB | 3 | 1 (33.33%; [6.15,79.23]) | 1 (33.33%; [6.15,79.23]) | 0.0 | 0/0 | 1.0 | 5.3582/4.3803 | 4.2897/3.7264 | 1 | 3/3 |
| ALL4_SEALED_485 | NON_BB_ONLY_OVERLAP_KNOWN | 1 | 1 (100.00%; [20.65,100.00]) | 0 (0.00%; [0.00,79.35]) | 100.0 | 1/0 | 1.0 | 1.2803/1.2803 | 8.3075/8.3075 | 1 | 1/1 |
| ALL4_SEALED_485 | TRULY_CLEAN_KNOWN | 355 | 185 (52.11%; [46.92,57.26]) | 177 (49.86%; [44.69,55.03]) | 2.253521 | 44/36 | 0.434042255345 | 1.9406/2.8771 | 1.9819/3.0693 | 278 | 355/349 |

## 5. Leakage inflation & generalization tests

DiD = (BG - smina)_OVERLAP - (BG - smina)_BB_OVERLAP_NOT_DETECTED in percentage points; paired-case stratified bootstrap 95% CI (seed=20261226, B=10000, percentile). UNKNOWN_SEPARATE excluded from clean/overlap and reported separately.

| Cohort/pool | Family | BG overlap-clean Δpp | BG Fisher p | smina overlap-clean Δpp | smina Fisher p | DiD pp [95% CI] | non-BB-only cases |
|---|---|---:|---:|---:|---:|---|---:|
| CASF-85 | BB | -8.405797 | 0.58093804507 | -27.536232 | 0.083323194361 | 19.130435 [-8.985507, 47.826087] | 0 |
| CASF-85 | SITE_BIDIR | -9.339976 | 0.7475217325 | -33.001246 | 0.053124379116 | 23.66127 [-11.830635, 59.153176] |  |
| CASF-85 | SITE_MAXDIR | -4.166667 | 1.0 | -26.388889 | 0.11918788561 | 22.222222 [-11.111111, 55.555556] |  |
| PB-120 | BB | 0.684079 | 1.0 | 0.715174 | 1.0 | -0.031095 [-18.501244, 18.439055] | 1 |
| PB-120 | SITE_BIDIR | -1.449276 | 1.0 | -2.173913 | 0.847748350788 | 0.724638 [-17.391304, 19.565217] |  |
| PB-120 | SITE_MAXDIR | 0.684079 | 1.0 | 0.715174 | 1.0 | -0.031095 [-18.501244, 18.439055] |  |
| PB-Unseen-100 | BB | 16.901993 | 0.106479870106 | -4.028239 | 0.839080912281 | 20.930233 [0.373754, 41.486711] | 0 |
| PB-Unseen-100 | SITE_BIDIR | 22.564102 | 0.038255759446 | 3.717949 | 0.836975557075 | 18.846154 [-2.307692, 39.871795] |  |
| PB-Unseen-100 | SITE_MAXDIR | 19.298246 | 0.067434220563 | -2.130326 | 0.841736741186 | 21.428571 [1.246867, 42.105263] |  |
| Sealed-R3 | BB | 36.128049 | 0.007571321424 | 39.786585 | 0.002983142966 | -3.658537 [-28.658537, 21.95122] | 0 |
| Sealed-R3 | SITE_BIDIR | 22.941176 | 0.200923207796 | 47.647059 | 0.005674357693 | -24.705882 [-54.117647, -2.352941] |  |
| Sealed-R3 | SITE_MAXDIR | 34.545455 | 0.013769702998 | 45.454546 | 0.000785533753 | -10.909091 [-34.545455, 11.515152] |  |
| Sealed-R4-Drug | BB | 0.4329 | 1.0 | 1.515151 | 1.0 | -1.082251 [-20.34632, 17.965368] | 0 |
| Sealed-R4-Drug | SITE_BIDIR | 2.834542 | 0.844036330629 | 1.516151 | 1.0 | 1.318392 [-19.775873, 21.887772] |  |
| Sealed-R4-Drug | SITE_MAXDIR | 4.367089 | 0.700527564856 | 4.525316 | 0.693285798908 | -0.158228 [-20.189873, 19.841772] |  |
| Sealed-R3-SourceA | BB | 2.272727 | 1.0 | 11.363636 | 0.692451494007 | -9.090909 [-59.090909, 40.918561] | 0 |
| Sealed-R3-SourceA | SITE_BIDIR | -42.982456 | 0.170262664165 | 36.842105 | 0.539024390244 | -79.824561 [-123.684211, -15.789474] |  |
| Sealed-R3-SourceA | SITE_MAXDIR | -2.100841 | 1.0 | 23.94958 | 0.389081636193 | -26.05042 [-74.789916, 23.109244] |  |
| Sealed-R3-SourceB | BB | 19.318182 | 0.412075713371 | 23.863636 | 0.247724092127 | -4.545455 [-15.909091, 6.818182] | 0 |
| Sealed-R3-SourceB | SITE_BIDIR | 16.825397 | 0.657888884936 | 21.269842 | 0.403856827724 | -4.444444 [-15.555556, 6.666667] |  |
| Sealed-R3-SourceB | SITE_MAXDIR | 19.318182 | 0.412075713371 | 23.863636 | 0.247724092127 | -4.545455 [-15.909091, 6.818182] |  |
| Sealed-R3-SourceC | BB | None | None | None | None | NA | 0 |
| Sealed-R3-SourceC | SITE_BIDIR | None | None | None | None | NA |  |
| Sealed-R3-SourceC | SITE_MAXDIR | None | None | None | None | NA |  |
| Sealed-R3-SourceAB | BB | 11.12013 | 0.542594844717 | 17.613636 | 0.246772037604 | -6.493506 [-32.792208, 19.805195] | 0 |
| Sealed-R3-SourceAB | SITE_BIDIR | -2.289157 | 1.0 | 26.144578 | 0.156297873157 | -28.433735 [-57.228916, -4.819277] |  |
| Sealed-R3-SourceAB | SITE_MAXDIR | 9.487179 | 0.545227933604 | 23.846154 | 0.082405625952 | -14.358974 [-39.487179, 9.487179] |  |
| DRUG_LIKE_SEALED_398 | BB | 5.503078 | 0.309908260576 | -4.637698 | 0.440074455826 | 10.140776 [-0.296788, 20.424767] | 1 |
| DRUG_LIKE_SEALED_398 | SITE_BIDIR | 4.875869 | 0.409459704081 | -3.528633 | 0.566033820092 | 8.404502 [-2.65144, 19.569679] |  |
| DRUG_LIKE_SEALED_398 | SITE_MAXDIR | 7.062199 | 0.207773142721 | -2.473641 | 0.656898760535 | 9.535841 [-0.951401, 20.023083] |  |
| DRUG_LIKE_4COHORT_425 | BB | 4.98091 | 0.351046682606 | -4.375565 | 0.41398701024 | 9.356475 [-0.678187, 19.358485] | 1 |
| DRUG_LIKE_4COHORT_425 | SITE_BIDIR | 7.17198 | 0.200981423031 | -2.936037 | 0.600351768286 | 10.108017 [-0.53214, 20.348406] |  |
| DRUG_LIKE_4COHORT_425 | SITE_MAXDIR | 7.743918 | 0.142817321968 | -2.317542 | 0.680123436184 | 10.06146 [0.06402, 20.284251] |  |
| ALL4_SEALED_485 | BB | 14.965924 | 0.004314786279 | 4.37926 | 0.462758833034 | 10.586664 [0.750599, 20.749678] | 1 |
| ALL4_SEALED_485 | SITE_BIDIR | 14.024143 | 0.010813188144 | 4.985798 | 0.38017115808 | 9.038344 [-1.465941, 19.405559] |  |
| ALL4_SEALED_485 | SITE_MAXDIR | 16.298506 | 0.002600062106 | 6.248077 | 0.244251338218 | 10.05043 [-0.134953, 19.958804] |  |

## 6. BB_OVERLAP_NOT_DETECTED (결합 체인 중복 미검출군) and SITE_CLEAN_BIDIR generalization vs smina (question b)

| Cohort/pool | Clean stratum | N | BG k (%) [CI] | sm k (%) [CI] | Δpp | b/c | McNemar p | Fisher p | Significant (p<0.05, Δ>0) |
|---|---|---:|---|---|---:|---|---:|---:|---|
| CASF-85 | BB_OVERLAP_NOT_DETECTED | 69 | 38 (55.07%; [43.38,66.23]) | 42 (60.87%; [49.07,71.52]) | -5.797101 | 7/11 | 0.480682373047 | 0.605086833625 | False |
| CASF-85 | SITE_CLEAN_BIDIR | 73 | 40 (54.79%; [43.42,65.69]) | 44 (60.27%; [48.81,70.71]) | -5.479452 | 7/11 | 0.480682373047 | 0.615633379909 | False |
| PB-120 | BB_OVERLAP_NOT_DETECTED | 67 | 47 (70.15%; [58.34,79.77]) | 40 (59.70%; [47.74,70.61]) | 10.447761 | 15/8 | 0.210039615631 | 0.277354889941 | False |
| PB-120 | SITE_CLEAN_BIDIR | 69 | 49 (71.01%; [59.43,80.38]) | 42 (60.87%; [49.07,71.52]) | 10.144928 | 15/8 | 0.210039615631 | 0.281096351725 | False |
| PB-Unseen-100 | BB_OVERLAP_NOT_DETECTED | 56 | 27 (48.21%; [35.67,60.99]) | 27 (48.21%; [35.67,60.99]) | 0.0 | 8/8 | 1.0 | 1.0 | False |
| PB-Unseen-100 | SITE_CLEAN_BIDIR | 60 | 28 (46.67%; [34.63,59.11]) | 27 (45.00%; [33.09,57.51]) | 1.666667 | 9/8 | 1.0 | 1.0 | False |
| Sealed-R3 | BB_OVERLAP_NOT_DETECTED | 164 | 74 (45.12%; [37.70,52.76]) | 68 (41.46%; [34.20,49.11]) | 3.658537 | 15/9 | 0.307456254959 | 0.577468963651 | False |
| Sealed-R3 | SITE_CLEAN_BIDIR | 170 | 80 (47.06%; [39.70,54.54]) | 72 (42.35%; [35.17,49.87]) | 4.705882 | 17/9 | 0.168637543917 | 0.445187379471 | False |
| Sealed-R4-Drug | BB_OVERLAP_NOT_DETECTED | 77 | 40 (51.95%; [40.96,62.75]) | 30 (38.96%; [28.84,50.13]) | 12.987013 | 13/3 | 0.021270751953 | 0.145008084768 | True |
| Sealed-R4-Drug | SITE_CLEAN_BIDIR | 82 | 42 (51.22%; [40.59,61.74]) | 32 (39.02%; [29.18,49.85]) | 12.195122 | 13/3 | 0.021270751953 | 0.157651901904 | True |
| Sealed-R3-SourceA | BB_OVERLAP_NOT_DETECTED | 33 | 24 (72.73%; [55.78,84.93]) | 21 (63.64%; [46.62,77.81]) | 9.090909 | 5/2 | 0.453125 | 0.597743397686 | False |
| Sealed-R3-SourceA | SITE_CLEAN_BIDIR | 38 | 29 (76.32%; [60.79,87.01]) | 24 (63.16%; [47.28,76.62]) | 13.157895 | 7/2 | 0.1796875 | 0.318004070968 | False |
| Sealed-R3-SourceB | BB_OVERLAP_NOT_DETECTED | 44 | 30 (68.18%; [53.44,80.00]) | 28 (63.64%; [48.87,76.22]) | 4.545455 | 4/2 | 0.6875 | 0.822315223485 | False |
| Sealed-R3-SourceB | SITE_CLEAN_BIDIR | 45 | 31 (68.89%; [54.34,80.47]) | 29 (64.44%; [49.84,76.78]) | 4.444444 | 4/2 | 0.6875 | 0.823313452567 | False |
| Sealed-R3-SourceC | BB_OVERLAP_NOT_DETECTED | 87 | 20 (22.99%; [15.40,32.86]) | 19 (21.84%; [14.45,31.61]) | 1.149425 | 6/5 | 1.0 | 1.0 | False |
| Sealed-R3-SourceC | SITE_CLEAN_BIDIR | 87 | 20 (22.99%; [15.40,32.86]) | 19 (21.84%; [14.45,31.61]) | 1.149425 | 6/5 | 1.0 | 1.0 | False |
| Sealed-R3-SourceAB | BB_OVERLAP_NOT_DETECTED | 77 | 54 (70.13%; [59.15,79.20]) | 49 (63.64%; [52.48,73.49]) | 6.493506 | 9/4 | 0.266845703125 | 0.493623588788 | False |
| Sealed-R3-SourceAB | SITE_CLEAN_BIDIR | 83 | 60 (72.29%; [61.84,80.77]) | 53 (63.86%; [53.12,73.37]) | 8.433735 | 11/4 | 0.118469238281 | 0.317855121186 | False |
| DRUG_LIKE_SEALED_398 | BB_OVERLAP_NOT_DETECTED | 269 | 166 (61.71%; [55.77,67.32]) | 158 (58.74%; [52.77,64.46]) | 2.973978 | 39/31 | 0.402963075046 | 0.537539634869 | False |
| DRUG_LIKE_SEALED_398 | SITE_CLEAN_BIDIR | 285 | 177 (62.11%; [56.35,67.54]) | 166 (58.25%; [52.45,63.82]) | 3.859649 | 42/31 | 0.241644723141 | 0.392234621304 | False |
| DRUG_LIKE_4COHORT_425 | BB_OVERLAP_NOT_DETECTED | 269 | 152 (56.51%; [50.53,62.30]) | 139 (51.67%; [45.72,57.58]) | 4.832714 | 43/30 | 0.159711683118 | 0.299176026271 | False |
| DRUG_LIKE_4COHORT_425 | SITE_CLEAN_BIDIR | 284 | 159 (55.99%; [50.17,61.64]) | 145 (51.06%; [45.27,56.82]) | 4.929577 | 44/30 | 0.130177680319 | 0.274094892173 | False |
| ALL4_SEALED_485 | BB_OVERLAP_NOT_DETECTED | 356 | 186 (52.25%; [47.06,57.38]) | 177 (49.72%; [44.56,54.89]) | 2.52809 | 45/36 | 0.374174417605 | 0.548709155002 | False |
| ALL4_SEALED_485 | SITE_CLEAN_BIDIR | 372 | 197 (52.96%; [47.88,57.97]) | 185 (49.73%; [44.68,54.79]) | 3.225806 | 48/36 | 0.229864406969 | 0.419771245692 | False |

### 6.1 Multiplicity adjustments — 5-cohort BB_OVERLAP_NOT_DETECTED exact McNemar family

Exploratory post-hoc family: m=5, alpha=0.05, test_role=`exploratory`, Bonferroni and Holm-Bonferroni adjusted p-values computed in pure Python from discordant b/c counts.

| Cohort | N | Δpp | b/c | Nominal exact McNemar p | Bonferroni p | Holm-Bonferroni p | Reject at alpha=0.05 |
|---|---:|---:|---|---:|---:|---:|---|
| CASF-85 | 69 | -5.797101 | 7/11 | 0.480682373047 | 1.0 | 0.961364746094 | False |
| PB-120 | 67 | 10.447761 | 15/8 | 0.210039615631 | 1.0 | 0.840158462524 | False |
| PB-Unseen-100 | 56 | 0.0 | 8/8 | 1.0 | 1.0 | 1.0 | False |
| Sealed-R3 | 164 | 3.658537 | 15/9 | 0.307456254959 | 1.0 | 0.922368764877 | False |
| Sealed-R4-Drug | 77 | 12.987013 | 13/3 | 0.021270751953 | 0.106353759766 | 0.106353759766 | False |

- Family-level rejection: Bonferroni any=`False`, Holm any=`False` at alpha=0.05.
- Sealed-R4-Drug BB_OVERLAP_NOT_DETECTED: N=77, Δpp=12.987013, nominal exact McNemar p=0.021270751953, Bonferroni p=0.106353759766, Holm-Bonferroni p=0.106353759766, nominal p<0.05=`True`, significant after correction=`False`.
- **Corrected verdict (Sealed-R4-Drug):** 개별 정확 McNemar 검정 명목상 유의(p=0.0213)이나 사후 층화 및 다중 비교 한계가 있는 탐색적 긍정 결과이며, 신규 독립 코호트에서 사전등록된 주평가 지표로 재검증이 필요하다 (Nominally significant in the individual exact McNemar test (p=0.0213), but this is an exploratory positive result limited by post-hoc stratification and multiple comparisons; confirmation in a new independent cohort with a preregistered primary evaluation metric is required.)

### 6.2 Multiplicity adjustments — SITE_CLEAN_BIDIR 5-cohort exact McNemar family (distinct exploratory family; not combined with BB)

Exploratory post-hoc family distinct from the BB 5-cohort test set: m=5, alpha=0.05, test_role=`exploratory`, not_combined_with_bb_family=`True`. Bonferroni and Holm-Bonferroni adjusted p-values computed separately in pure Python from discordant b/c counts.

| Cohort | N | Δpp | b/c | Nominal exact McNemar p | Bonferroni p | Holm-Bonferroni p | Reject at alpha=0.05 |
|---|---:|---:|---|---:|---:|---:|---|
| CASF-85 | 73 | -5.479452 | 7/11 | 0.480682373047 | 1.0 | 0.961364746094 | False |
| PB-120 | 69 | 10.144928 | 15/8 | 0.210039615631 | 1.0 | 0.674550175667 | False |
| PB-Unseen-100 | 60 | 1.666667 | 9/8 | 1.0 | 1.0 | 1.0 | False |
| Sealed-R3 | 170 | 4.705882 | 17/9 | 0.168637543917 | 0.843187719584 | 0.674550175667 | False |
| Sealed-R4-Drug | 82 | 12.195122 | 13/3 | 0.021270751953 | 0.106353759766 | 0.106353759766 | False |

- SITE family-level rejection: Bonferroni any=`False`, Holm any=`False` at alpha=0.05; significant cohort count Bonferroni=0, Holm=0.
- Sealed-R4-Drug SITE_CLEAN_BIDIR: N=82, Δpp=12.195122, nominal exact McNemar p=0.021270751953, Bonferroni p=0.106353759766, Holm-Bonferroni p=0.106353759766, nominal p<0.05=`True`, significant after correction=`False`.
- **Unified corrected conclusion:** 풀링(Drug-like 398, All4 485) 및 다중비교 보정 기준에서 Betelgeuze의 smina 대비 통계적 우월성은 어느 코호트에서도 입증되지 않음(0개 코호트). Sealed-R4-Drug BB_OVERLAP_NOT_DETECTED(N=77, K=36 clusters)는 +12.99%p의 명목상 정확 McNemar p=0.0213을 보이나 BB 5개 코호트 가족 Bonferroni=0.10635, Holm=0.10635(>0.05)로 유의성이 유지되지 않으며, 클러스터 동일가중치(Macro) +9.10%p 95% CI [-4.86, +23.06]%p 및 클러스터 대표 1개 기준 p=0.6875로 비유의한 탐색적 신호이다. SITE_CLEAN_BIDIR(+12.20%p, 명목 p=0.0213)는 BB 5-코호트 검정 집합과 별도의 탐색적 검정 범위(distinct exploratory family)이며, 별도 SITE 5-코호트 Bonferroni/Holm 보정값도 0.10635(>0.05)이다. 두 계층을 합쳐 단정하지 않는다. (Under pooled strata (DRUG_LIKE_SEALED_398 N=398; ALL4_SEALED_485 N=485) and multiplicity-corrected criteria, statistical superiority of Betelgeuze over smina is not demonstrated in any cohort (0 cohorts). Sealed-R4-Drug BB_OVERLAP_NOT_DETECTED (N=77, K=36 clusters) shows a +12.99pp nominal exact McNemar p=0.0213, but in the BB 5-cohort family Bonferroni=0.10635 and Holm=0.10635 (>0.05), so significance is not maintained; the cluster equal-weight (macro) delta is +9.10pp 95% CI [-4.86, +23.06]pp and the 1-representative-per-cluster p=0.6875, so this is a non-significant exploratory signal. SITE_CLEAN_BIDIR (+12.20pp, nominal p=0.0213) is a distinct exploratory family from the BB 5-cohort test set; its separate SITE 5-cohort Bonferroni/Holm adjusted p-values are also 0.10635 (>0.05). The BB and SITE strata are not combined into a superiority claim.)

## 7. Target/sequence-cluster unit metrics (exploratory, P1-04)

- **Clustering:** `Deterministic connected components of cached eval target sequences linked by MMseqs2 15-6f452 easy-search self-hits passing canonical core.is_full_chain_hit(fident >= 0.30, query_span_coverage >= 0.80, target_span_coverage >= 0.80); span-based coverage only; synthetic sequence-cluster labels, not biological protein-family or target-independence proof`; min_seq_id=`0.3`, span coverage query/target >= `0.8`/`0.8`, n_sequences=`632`, n_clusters=`335`, unique_nonself_edges=`1303`, size_distribution=`{"1": 252, "12": 1, "16": 1, "18": 1, "2": 39, "3": 16, "34": 1, "4": 9, "43": 1, "5": 3, "6": 2, "7": 4, "8": 5}`, sequence_to_cluster_sha256=`96a33e309faa158303da84f4c048ba67dfcb535bf8926b56b316b702455948ff`.
- **Local self-search provenance:** binary=`/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs` sha256=`190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7` release=`15-6f452`, threads=`4`, input cached eval FASTA sha256=`7a164f73a03e2ec7511a35acdb6be80a31786dbbd21c7a6e7a14ad2a5c162a9a`, output rows=`17488`, cache_hit=`True`, network_used=`False`, docking_runs=`0`, gpu_jobs=`0`.
- **Case mapping verification:** cached eval target.fasta sha256=`7a164f73a03e2ec7511a35acdb6be80a31786dbbd21c7a6e7a14ad2a5c162a9a`, mapped cohort PDBs=`605`, Stage 1.4 observation hash sets all match=`True` (checked 177), cached per-cohort sequence sets all match=`True`.
- **Case-to-cluster assignment:** each PDB/case assigned to the MMseqs2 30%-id/80%-span sequence cluster of its lexicographically first cached eval target-sequence SHA-256 hash; outcome-blind fixed rule; multi-cluster PDBs recorded explicitly; assigned cases=`605`, multi-cluster cases=`42` `['1gm8', '1jla', '1k3u', '1m2z', '1unl', '3bv9', '3utu', '4bkt', '4eor', '4kzq', '4kzu', '4w9c', '4w9h', '4w9i', '4w9l', '6yqv', '7a1p', '7b2c', '7bmi', '7cns', '7l03', '7lev', '7mwn', '7n4n', '7pih', '7qhl', '7rni', '7scw', '7sza', '7t0d', '7wux', '7xrl', '7ztl', '8ay3', '8c5m', '8vub', '8vuf', '8vum', '9gla', '9l2n', '9tjv', '9v8h']`.
- **Metrics:** (a) sequence-cluster paired bootstrap (seed=20261226, B=10000) case-weighted and macro CIs; (b) equal-weight sequence-cluster macro-averaged accuracy; (c) one deterministic lexicographically-first representative PDB per cluster with exact McNemar p. (d) multi-cluster exclusion sensitivity (42 multi-cluster PDBs excluded; single-cluster-only cases). All are exploratory target-correlation-aware sensitivity metrics, not proof of independent targets.

| Cohort/pool | Scope | N | clusters | Cluster bootstrap Δpp [95% CI] (case-weighted; macro) | Macro BG% | Macro sm% | Macro Δpp | Rep N | Rep BG k (%) | Rep sm k (%) | Rep Δpp | Rep McNemar p |
|---|---|---:|---:|---|---:|---:|---:|---:|---|---|---:|---:|
| CASF-85 | BB_OVERLAP_NOT_DETECTED | 69 | 30 | -5.797101 [-16.438356, 4.347826]; -4.746032 [-17.111111, 7.555556] | 55.619048 | 60.365079 | -4.746032 | 30 | 18 (60.00%; [42.32,75.41]) | 18 (60.00%; [42.32,75.41]) | 0.0 | 1.0 |
| PB-120 | BB_OVERLAP_NOT_DETECTED | 67 | 60 | 10.447761 [-3.225806, 23.880597]; 9.444444 [-5.0, 23.333333] | 67.777778 | 58.333333 | 9.444444 | 60 | 41 (68.33%; [55.77,78.69]) | 36 (60.00%; [47.37,71.43]) | 8.333333 | 0.359283447266 |
| PB-Unseen-100 | BB_OVERLAP_NOT_DETECTED | 56 | 49 | 0.0 [-14.285714, 14.545455]; 0.0 [-16.326531, 16.326531] | 47.619048 | 47.619048 | 0.0 | 49 | 23 (46.94%; [33.70,60.62]) | 23 (46.94%; [33.70,60.62]) | 0.0 | 1.0 |
| Sealed-R3 | BB_OVERLAP_NOT_DETECTED | 164 | 85 | 3.658537 [-2.898761, 10.489618]; 3.309847 [-4.040169, 10.849149] | 58.782482 | 55.472635 | 3.309847 | 85 | 51 (60.00%; [49.37,69.76]) | 48 (56.47%; [45.88,66.50]) | 3.529412 | 0.548828125 |
| Sealed-R4-Drug | BB_OVERLAP_NOT_DETECTED | 77 | 36 | 12.987013 [1.5625, 23.470888]; 9.097222 [-4.861111, 23.055556] | 42.916667 | 33.819444 | 9.097222 | 36 | 15 (41.67%; [27.14,57.80]) | 13 (36.11%; [22.48,52.42]) | 5.555556 | 0.6875 |
| DRUG_LIKE_SEALED_398 | BB_OVERLAP_NOT_DETECTED | 269 | 168 | 2.973978 [-3.759398, 9.571267]; 2.11593 [-5.401219, 9.623087] | 59.925595 | 57.809666 | 2.11593 | 168 | 100 (59.52%; [51.97,66.65]) | 95 (56.55%; [48.99,63.81]) | 2.97619 | 0.542384011856 |
| DRUG_LIKE_SEALED_398 | ALL_ORIGINAL | 398 | 244 | 6.030151 [0.257715, 11.623267]; 4.049659 [-1.686764, 10.021468] | 61.490579 | 57.44092 | 4.049659 | 244 | 151 (61.89%; [55.65,67.75]) | 141 (57.79%; [51.52,63.82]) | 4.098361 | 0.228805541234 |
| ALL4_SEALED_485 | BB_OVERLAP_NOT_DETECTED | 356 | 186 | 2.52809 [-3.005516, 7.808564]; 1.882508 [-4.855575, 8.486973] | 56.706152 | 54.823644 | 1.882508 | 186 | 106 (56.99%; [49.80,63.89]) | 101 (54.30%; [47.13,61.30]) | 2.688172 | 0.542384011856 |
| ALL4_SEALED_485 | ALL_ORIGINAL | 485 | 262 | 5.154639 [0.0, 10.090131]; 3.751096 [-1.783379, 9.106263] | 59.097502 | 55.346406 | 3.751096 | 262 | 157 (59.92%; [53.89,65.67]) | 147 (56.11%; [50.05,61.98]) | 3.816794 | 0.228805541234 |

### 7.1 Multi-cluster exclusion sensitivity (P2-01; 42 multi-cluster PDBs excluded; exploratory)

- Excluded multi-cluster PDBs: `42` of 605 mapped cases (single-cluster-attributed cases only); bootstrap seed=`20261226`, B=`10000`.
- Methodological limitation: The primary multi-cluster PDB assignment takes the sequence cluster of the lexicographically first cached eval target-sequence SHA-256 hash. This rule is outcome-blind (labels/outcomes never used), but SHA-256 lexicographic selection does not guarantee biological binding-chain representativeness of the selected cluster or cluster representative for multi-cluster PDBs.
- Recommendation: For Sealed-R5 Protocol v2, pre-register and freeze a binding-chain-anchored (binding-chain-centered; 결합 체인 중심) cluster attribution rule before sealed evaluation, rather than relying on SHA-256 lexicographic ordering.

| Cohort/pool | Scope | Included N/K | Excluded multi-cluster | Single-cluster N/K | Macro Δpp [95% CI] | Case-weighted Δpp [95% CI] | Δ vs included (macro; case) | Direction maintained |
|---|---|---:|---:|---:|---|---|---|---|
| CASF-85 | BB_OVERLAP_NOT_DETECTED | 69/30 | 9 | 60/27 | -5.185185 [-18.645062, 8.765432] | -6.666667 [-18.367347, 5.263158] | -0.439153; -0.869566 | True |
| PB-120 | BB_OVERLAP_NOT_DETECTED | 67/60 | 9 | 58/52 | 7.051282 [-7.692308, 21.794872] | 8.62069 [-5.555556, 22.807018] | -2.393162; -1.827071 | True |
| PB-Unseen-100 | BB_OVERLAP_NOT_DETECTED | 56/49 | 4 | 52/45 | 2.222222 [-15.555556, 20.0] | 1.923077 [-12.962963, 16.666667] | 2.222222; 1.923077 | False |
| Sealed-R3 | BB_OVERLAP_NOT_DETECTED | 164/85 | 7 | 157/80 | 2.329212 [-5.377782, 10.000097] | 3.184713 [-3.703704, 10.191083] | -0.980635; -0.473824 | True |
| Sealed-R4-Drug | BB_OVERLAP_NOT_DETECTED | 77/36 | 6 | 71/31 | 10.564516 [-5.485887, 27.018145] | 14.084507 [1.818182, 25.675986] | 1.467294; 1.097494 | True |
| DRUG_LIKE_SEALED_398 | BB_OVERLAP_NOT_DETECTED | 269/168 | 29 | 240/150 | 1.673504 [-6.266667, 9.280833] | 2.5 [-4.602994, 9.195517] | -0.442426; -0.473978 | True |
| DRUG_LIKE_SEALED_398 | ALL_ORIGINAL | 398/244 | 35 | 363/223 | 3.76041 [-2.390722, 9.877322] | 5.785124 [-0.579752, 11.448916] | -0.289249; -0.245027 | True |
| ALL4_SEALED_485 | BB_OVERLAP_NOT_DETECTED | 356/186 | 29 | 327/168 | 1.462476 [-5.55591, 8.395114] | 2.140673 [-3.610217, 7.75419] | -0.420032; -0.387417 | True |
| ALL4_SEALED_485 | ALL_ORIGINAL | 485/262 | 35 | 450/241 | 3.457435 [-2.165437, 9.165842] | 4.888889 [-0.518135, 10.067193] | -0.293661; -0.26575 | True |

## 8. Honest answers and sensitivity

- **Question (a) overlap inflation:** Overlap inflation test: DiD = (Betelgeuze - smina) on overlap minus that on clean, paired-case stratified bootstrap 95% CI (seed=20261226, B=10000). Pooled results: DRUG_LIKE_SEALED_398 BB: BG overlap-clean=5.503078pp (Fisher p=0.309908260576), smina=-4.637698pp (p=0.440074455826), DiD=10.140776pp CI=[-0.296788, 20.424767] | DRUG_LIKE_SEALED_398 SITE_BIDIR: BG overlap-clean=4.875869pp (Fisher p=0.409459704081), smina=-3.528633pp (p=0.566033820092), DiD=8.404502pp CI=[-2.65144, 19.569679] | DRUG_LIKE_4COHORT_425 BB: BG overlap-clean=4.98091pp (Fisher p=0.351046682606), smina=-4.375565pp (p=0.41398701024), DiD=9.356475pp CI=[-0.678187, 19.358485] | DRUG_LIKE_4COHORT_425 SITE_BIDIR: BG overlap-clean=7.17198pp (Fisher p=0.200981423031), smina=-2.936037pp (p=0.600351768286), DiD=10.108017pp CI=[-0.53214, 20.348406] | ALL4_SEALED_485 BB: BG overlap-clean=14.965924pp (Fisher p=0.004314786279), smina=4.37926pp (p=0.462758833034), DiD=10.586664pp CI=[0.750599, 20.749678] | ALL4_SEALED_485 SITE_BIDIR: BG overlap-clean=14.024143pp (Fisher p=0.010813188144), smina=4.985798pp (p=0.38017115808), DiD=9.038344pp CI=[-1.465941, 19.405559]. Positive DiD with 95% CI excluding 0: BB cohorts ['PB-Unseen-100', 'ALL4_SEALED_485']; SITE_BIDIR cohorts []. Smina is the negative control (not trained on R3.5-train-4269): when smina also rises on overlap (e.g., Sealed-R3 BB smina overlap-clean +39.79pp, Fisher p=0.0030 vs BG +36.13pp, p=0.0076; SITE_BIDIR smina +47.65pp, p=0.0057), that is target-difficulty confounding rather than Betelgeuze-specific inflation; the DiD isolates the excess and can be zero or negative when smina benefits more on overlap. Honest read: nominal (unadjusted 95% CI) positive DiD signals exist for ALL4_SEALED_485 BB and PB-Unseen-100 BB, while pooled DRUG_LIKE_SEALED_398 BB and all pooled SITE_BIDIR DiD CIs include 0, so overlap inflation cannot be established uniformly at 0.05; clean-stratum comparisons answer (b).
- Positive DiD 95% CI cohorts (BB): `['PB-Unseen-100', 'ALL4_SEALED_485']`; (SITE_BIDIR): `[]`.
- **Question (b) BB_OVERLAP_NOT_DETECTED generalization:** BB_OVERLAP_NOT_DETECTED (결합 체인 중복 미검출군) and SITE_CLEAN_BIDIR generalization vs smina: DRUG_LIKE_SEALED_398 BB_OVERLAP_NOT_DETECTED: N=269, R3.5=166/269 (61.710037%) vs smina=158/269 (58.736059%), delta=2.973978pp, McNemar p=0.402963075046, Fisher p=0.537539634869 | DRUG_LIKE_SEALED_398 SITE_CLEAN_BIDIR: N=285, R3.5=177/285 (62.105263%) vs smina=166/285 (58.245614%), delta=3.859649pp, McNemar p=0.241644723141, Fisher p=0.392234621304 | DRUG_LIKE_4COHORT_425 BB_OVERLAP_NOT_DETECTED: N=269, R3.5=152/269 (56.505576%) vs smina=139/269 (51.672862%), delta=4.832714pp, McNemar p=0.159711683118, Fisher p=0.299176026271 | DRUG_LIKE_4COHORT_425 SITE_CLEAN_BIDIR: N=284, R3.5=159/284 (55.985915%) vs smina=145/284 (51.056338%), delta=4.929577pp, McNemar p=0.130177680319, Fisher p=0.274094892173 | ALL4_SEALED_485 BB_OVERLAP_NOT_DETECTED: N=356, R3.5=186/356 (52.247191%) vs smina=177/356 (49.719101%), delta=2.52809pp, McNemar p=0.374174417605, Fisher p=0.548709155002 | ALL4_SEALED_485 SITE_CLEAN_BIDIR: N=372, R3.5=197/372 (52.956989%) vs smina=185/372 (49.731183%), delta=3.225806pp, McNemar p=0.229864406969, Fisher p=0.419771245692. On pooled DRUG_LIKE_SEALED_398 and ALL4_SEALED_485 BB_OVERLAP_NOT_DETECTED strata the deltas are positive but NOT statistically significant (nominal McNemar p>0.05; Fisher p>0.05). Sealed-R4-Drug shows a nominal unadjusted exact McNemar p=0.0213 on BB_OVERLAP_NOT_DETECTED (delta +12.99pp, N=77, K=36 clusters) and a nominal p=0.0213 on SITE_CLEAN_BIDIR (delta +12.20pp), but in the BB 5-cohort BB_OVERLAP_NOT_DETECTED exploratory exact McNemar family the Bonferroni and Holm-Bonferroni adjusted p-values are both 0.10635 (> alpha=0.05), so significance is not maintained; cluster equal-weight (macro) delta is +9.10pp 95% CI [-4.86, +23.06]pp and the 1-representative-per-cluster p=0.6875, making this a non-significant exploratory signal. SITE_CLEAN_BIDIR is a distinct exploratory family from the BB 5-cohort test set; its separate SITE 5-cohort Bonferroni/Holm adjusted p-values are also 0.10635 (>0.05), and the BB and SITE strata are not combined into a superiority claim. Under pooled strata (DRUG_LIKE_SEALED_398 N=398; ALL4_SEALED_485 N=485) and multiplicity-corrected criteria, statistical superiority of Betelgeuze over smina is not demonstrated in any cohort (0 cohorts). CASF-85 BB_OVERLAP_NOT_DETECTED deltas are negative (-5.80pp/-5.48pp) and not significant. Unadjusted nominal p<0.05 cohorts (descriptive only): BB family ['Sealed-R4-Drug']; separate SITE family ['Sealed-R4-Drug']. After 5-cohort multiplicity correction, 0 cohorts remain significant in either family. Corrected verdict: 개별 정확 McNemar 검정 명목상 유의(p=0.0213)이나 사후 층화 및 다중 비교 한계가 있는 탐색적 긍정 결과이며, 신규 독립 코호트에서 사전등록된 주평가 지표로 재검증이 필요하다.
- Unadjusted nominal p<0.05 cohorts (descriptive only; not multiplicity-adjusted) on BB_OVERLAP_NOT_DETECTED: `['Sealed-R4-Drug']`; on the distinct SITE_CLEAN_BIDIR family: `['Sealed-R4-Drug']`; significant after 5-cohort multiplicity correction: `{'BB_OVERLAP_NOT_DETECTED': [], 'SITE_CLEAN_BIDIR': []}`.
- **Corrected verdict:** 개별 정확 McNemar 검정 명목상 유의(p=0.0213)이나 사후 층화 및 다중 비교 한계가 있는 탐색적 긍정 결과이며, 신규 독립 코호트에서 사전등록된 주평가 지표로 재검증이 필요하다
- **Unified superiority conclusion:** 풀링(Drug-like 398, All4 485) 및 다중비교 보정 기준에서 Betelgeuze의 smina 대비 통계적 우월성은 어느 코호트에서도 입증되지 않음(0개 코호트). Sealed-R4-Drug BB_OVERLAP_NOT_DETECTED(N=77, K=36 clusters)는 +12.99%p의 명목상 정확 McNemar p=0.0213을 보이나 BB 5개 코호트 가족 Bonferroni=0.10635, Holm=0.10635(>0.05)로 유의성이 유지되지 않으며, 클러스터 동일가중치(Macro) +9.10%p 95% CI [-4.86, +23.06]%p 및 클러스터 대표 1개 기준 p=0.6875로 비유의한 탐색적 신호이다. SITE_CLEAN_BIDIR(+12.20%p, 명목 p=0.0213)는 BB 5-코호트 검정 집합과 별도의 탐색적 검정 범위(distinct exploratory family)이며, 별도 SITE 5-코호트 Bonferroni/Holm 보정값도 0.10635(>0.05)이다. 두 계층을 합쳐 단정하지 않는다.

### Overlap-flag sensitivity (non-BB-only overlaps kept in BB_OVERLAP_NOT_DETECTED vs ANY_KNOWN_OVERLAP)

| Cohort/pool | BB_OVERLAP N | ANY_KNOWN_OVERLAP N | non-BB-only cases in BB_OVERLAP_NOT_DETECTED | ANY_KNOWN BG Δpp | ANY_KNOWN BG Fisher p | ANY_KNOWN smina Δpp | ANY_KNOWN smina Fisher p |
|---|---:|---:|---:|---:|---:|---:|---:|
| CASF-85 | 15 | 15 | 0 | -8.405797 | 0.58093804507 | -27.536232 | 0.083323194361 |
| PB-120 | 48 | 49 | 1 | 1.731601 | 1.0 | -1.422388 | 1.0 |
| PB-Unseen-100 | 43 | 43 | 0 | 16.901993 | 0.106479870106 | -4.028239 | 0.839080912281 |
| Sealed-R3 | 16 | 16 | 0 | 36.128049 | 0.007571321424 | 39.786585 | 0.002983142966 |
| Sealed-R4-Drug | 42 | 42 | 0 | 0.4329 | 1.0 | 1.515151 | 1.0 |
| Sealed-R3-SourceA | 8 | 8 | 0 | 2.272727 | 1.0 | 11.363636 | 0.692451494007 |
| Sealed-R3-SourceB | 8 | 8 | 0 | 19.318182 | 0.412075713371 | 23.863636 | 0.247724092127 |
| Sealed-R3-SourceC | 0 | 0 | 0 | None | None | None | None |
| Sealed-R3-SourceAB | 16 | 16 | 0 | 11.12013 | 0.542594844717 | 17.613636 | 0.246772037604 |
| DRUG_LIKE_SEALED_398 | 122 | 123 | 1 | 5.912511 | 0.308884639808 | -5.296687 | 0.3785247164 |
| DRUG_LIKE_4COHORT_425 | 148 | 149 | 1 | 5.401682 | 0.301321658843 | -4.885806 | 0.358779936597 |
| ALL4_SEALED_485 | 122 | 123 | 1 | 15.366999 | 0.003179149785 | 3.799382 | 0.530208513807 |

## 9. Limitations / unknowns

- CASF-2016 (N=285) raw per-case R3.5/smina predictions are not present locally: RAW_PREDICTIONS_MISSING with exact searched paths; the local N=25 CASF-2016 baseline is a reduced e4/p8 diagnostic and is not sealed-e16/p32 comparable, so it is not used or extrapolated.
- LIT-PCBA raw per-target/per-ligand score rows are not committed locally: RAW_PREDICTIONS_MISSING; only ESR1_ant N=4,980 aggregate metrics and bounded 5-target aggregate VS report exist; cannot stratify with/without the two B-B-overlapping targets (1fap, 4jpg) without fabricating rows.
- Stage 1.4 RR7 unknown-side pairs (15 pairs; 17 failed/unclassified PDBs; 13 of 815 unique eval PDBs have an unknown-side pair) are kept in UNKNOWN_SEPARATE with highest priority in every family and never merged into clean or overlap strata. Five eval PDBs (6ysp, 7cl8, 7kb1, 7nlv, 9jkz) have both a B-B pair and an unknown-side pair; they stay in UNKNOWN_SEPARATE in primary strata and are tested separately in BB_OVERLAP_INCLUDING_UNKNOWN_COOCCURRENCE sensitivity (196 overlap incl. unknown co-occurrence vs 191 primary BB_OVERLAP).
- BB_OVERLAP_NOT_DETECTED (결합 체인 중복 미검출군; legacy JSON alias key retained for backward compatibility in JSON only) includes non-BB-only overlaps (2 eval PDBs: 7n4n PB-120 and 6b73 LIT-PCBA; B-A/A-B/A-A known span pairs), leaving 609 with no known RR7 span overlap (not proven globally independent); exact non_bb_only counts/IDs, NON_BB_ONLY_OVERLAP_KNOWN and ANY_KNOWN_OVERLAP sensitivity are reported separately. This label certifies only that RR7 B-B span overlap was not detected; full protein-family, binding-site, chemical-scaffold and model-selection independence are NOT proven (stratum_scope_guarantees all four false).
- LIGAND_SIMILAR has a 54-pair/42-PDB pre-priority pool; two PDBs with both ligand-similar B-B pairs and an unknown-side pair (PB-120 6ysp and Sealed-R4-Drug 9jkz) move to UNKNOWN_SEPARATE under the highest-priority rule; raw available known LIGAND_SIMILAR cases = 39 (PB-120 19 + PB-Unseen-100 13 + Sealed-R4-Drug 7), plus LIT 1fap raw missing.
- best_pol_le_2A is absent for Sealed-R4-Drug raw rows and for all smina rows; fail-closed None + missing_count is reported and no imputation is performed.
- Bootstrap CIs are paired-case stratified percentiles (seed=20261226, B=10000); they quantify within-cohort/pool sampling variability only; smina is a negative-control baseline not trained on R3.5-train-4269, but target-difficulty confounding is addressed by the DiD rather than assumed absent.
- Pooled (DRUG_LIKE_SEALED_398 N=398, ALL4_SEALED_485 N=485) and multiplicity-corrected criteria: statistical superiority of Betelgeuze over smina is not demonstrated in any cohort (0 cohorts). Sealed-R4-Drug BB_OVERLAP_NOT_DETECTED (N=77, K=36 clusters) shows +12.99pp nominal exact McNemar p=0.0213, but BB 5-cohort family Bonferroni=0.10635 and Holm=0.10635 (>0.05), so significance is not maintained; cluster macro +9.10pp 95% CI [-4.86, +23.06]pp and 1-representative-per-cluster p=0.6875 confirm a non-significant exploratory signal. SITE_CLEAN_BIDIR (+12.20pp, nominal p=0.0213) is a distinct exploratory family from the BB 5-cohort test set and its separate SITE 5-cohort Bonferroni/Holm adjusted p-values are also 0.10635 (>0.05); the two strata are not combined into a claim.
- Target/sequence-cluster metrics are exploratory sensitivity analyses: sequence clusters are MMseqs2 30%-id/80%-span connected components of cached eval target sequences (not biological family or proven independent-target labels); 42 multi-chain PDBs span multiple clusters and are assigned deterministically to the cluster of their lexicographically first cached eval target hash (outcome-blind); one deterministic lexicographic-first representative PDB per cluster is selected for (c). Multi-cluster exclusion sensitivity removes the 42 multi-cluster PDBs and recomputes single-cluster-only metrics; SHA-256 lexicographic cluster selection is outcome-blind but does not guarantee biological binding-chain representativeness, so Sealed-R5 Protocol v2 should pre-register a binding-chain-anchored cluster attribution rule. Cluster-unit CIs, macro/representative metrics and exclusion sensitivity do not replace the case-level primary analysis.
- No new docking, GPU, training, Sealed-R5 vault/eval, network or docking/inference runs occurred; one local CPU MMseqs2 15-6f452 self-search over cached eval sequences only (4 threads, no network) was used for target sequence clustering; all claim flags remain false; G4/G6 remain BLOCKED; STAGE2_TRAINING_AUTHORIZED=false.
- Persistent detail cache: `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/w2_r35_stratification_detail.json` written=`True` sha256=`dc245e66c5a32842d8ce07c0d6489f76e422897d9be07c1c437d237c803f263a` bytes=`6851166`.
