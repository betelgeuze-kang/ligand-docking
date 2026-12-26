# Step 10 Wave 10B — R4-PoseVS dual-head / archive / N25 diagnosis / CASF-2016 / LIT-PCBA

- **claim_safe / calibrated / scientifically_validated / scientific_validity_green / product_qualified**: all `False`.
- **Model**: `betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.py` sha256 `0923dff03ef2cd301d8d17aa5be08c694797360dd66b202e23772a37a40c73aa` + `rescorer_r4_pose_vs.json` sha256 `0bb93e0512fcd0fa8f0b8f0457a65452902f913b48ecdf3f20977dc7621dabc8` (schema `betelgeuze.rescorer_r4_pose_vs/1.0.0`, 35D features, 3-member pose head + 3-member VS/affinity head, pure NumPy zero-Torch).
- **Schema alignment fix (integration)**: per-member `pkd_scale`/`pkd_bias` now inside every `vs_affinity_head.members[i]` (`[[1.0, 0.0], [1.0, 0.0], [1.0, 0.0]]`); top-level `pkd_scale`/`pkd_bias` removed (`present=[]`); old/new JSON sha `70523f21...` -> `0bb93e0512fcd0fa8f0b8f0457a65452902f913b48ecdf3f20977dc7621dabc8`, runtime module sha `55bbbaed...` -> `0923dff03ef2cd301d8d17aa5be08c694797360dd66b202e23772a37a40c73aa`; predictions bit-identical on fixed 64x35 matrix (max abs diff 0.0), all metrics unchanged; w3 native schema/parity alignment now receives per-member fields.
- **Persistent archive**: CASF-2016 downloaded `260` RCSB PDBs, coverage `285`/285, missing `0`; LIT materialized `10` targets (`5` core5 + `5` extra), persistent total `0.180` GiB (cap 3 GiB); disk free `131.1` GiB.
- **Training/anti-leakage**: train split `3713` cases (step4_r3 train only), val `511` (cluster_val); excluded overlap cases removed `5`, excluded union ids `23585`, train overlap after filter `[]`; Sealed-R4/R5 read/used `False`.

## N=25 controlled gap diagnosis

| Setting | N | B0 top1/top5 | R3.5 top1/top5 | PB top1 | R3.5 median/mean RMSD | wall mean |
|---|---:|---:|---:|---:|---:|---:|
| pipeline e4/p8 | 25 | 11/12 | 11/12 | 24 | 2.59/3.32 | 2.81 |
| pipeline e16/p32 | 25 | 15/18 | 14/18 | 25 | 1.00/2.73 | 3.83 |
| smina (exhaustiveness 4) | 25 | - | top1 20/top5 22 | 24 | 0.38/1.45 | 3.13 |

Same 25 local CASF-2016 cases, identical prepared inputs/pockets/PB audit: e4/p8 R3.5 top1 11/25 (top5 12/25), e16/p32 R3.5 top1 14/25 (top5 18/25), B0 e16 15/25 (top5 18/25), smina 20/25 (top5 22/25). At e16/p32, 11 R3.5 failures decompose into 7 search-pool failures (no valid<=2 pose among returned top5) and 4 ranking failures (valid<=2 pose in top5 but R3.5 top1 wrong), with 0 PB-invalid top1. At e4/p8, 14 R3.5 failures = 13 search-pool + 1 ranking (+1 PB-invalid top1). Thus budget/search-planner candidate-pool deficit is the dominant cause of low pipeline top1 vs smina (search/prep difference; smina top5 success 22/25 vs e16/p32 18/25), while R3.5 re-ranking accounts for ~4 cases at e16/p32; e4/e16 pools are non-monotonic per-case due different search trajectories (e.g., 1gpk, 3n86). B0 top1 15 vs R3.5 14 at e16/p32 indicates R3.5 residual also slightly degrades top1 in this fast-budget diagnostic.

## R4 training (host torch, exported JSON)

- Train cases `3713` / poses `107,683 valid train poses`; features 35D; hidden `24->16`; seeds [7, 17, 29]; tanh bounded residual alpha=3.0; feat includes `baseline_r35_delta` and clash guard.
- Validation cluster_val (511 cases): B0 top1 `0.3405`, R3.5 top1 `0.3836`, R4 pose ensemble top1 `0.3855` (median RMSD 2.735); VS surrogate val MSE `0.703`, Pearson r `0.971` (surrogate -e_v040, not experimental pKd).
- Model JSON keys/layer shapes validated by tests; pure-NumPy forward matches independent reference <=1e-12; zero-Torch runtime import with `sys.modules['torch']=None` passes; OOD/confidence paths tested.

## CASF-2016 scoring & ranking power (locally obtained receptors, N=283/285 ok)

| Method | N | Pearson r (binding strength=-score) | Spearman rho | Kendall tau-b | RMSE (pKd/pKi) | SD (pKd/pKi) |
|---|---:|---:|---:|---:|---:|---:|
| `B0` | 283 | 0.5059 | 0.5622 | 0.4054 | 1.8747 | 1.8780 |
| `R3.5-MC-B0` | 283 | 0.5708 | 0.6114 | 0.4438 | 1.7845 | 1.7877 |
| `R4-PoseVS` | 283 | 0.5712 | 0.6122 | 0.4441 | 1.7838 | 1.7870 |
| `smina` | 283 | 0.5293 | 0.5646 | 0.4057 | 1.8439 | 1.8472 |

- Failed cases: `['3kwa', '4ea2']` (3kwa, 4ea2 RDKit/native valence segfaults); 1a30/3bv9/3uri receptor cleaning removed coincident ligand atoms before scoring. Ranking groups: 59 groups (sizes [5, 5, 5, 5, 5, 5, 5, 5, 5, 5]..., >=2 58, >=5 53); mean/median Spearman: B0 0.572/0.700, R3.5 0.557/0.700, R4 0.559/0.700, smina 0.483/0.600.

## R4 pose gate (locally reconstructible cohorts, fast e4/p8/top_k16 offline rescore)

| Cohort | Expected | Ok | B0 top1% | R3.5 top1% | R4 top1% | R4 PB top1% | R4 vs R3.5 delta | R4-only/R35-only |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| CASF-85 | 85 | 82 | 41.5 (34/82) | 41.5 (34/82) | 43.9 (36/82) | 100.0 (82/82) | +2 | 4/2 |
| Source C-87 | 87 | 87 | 19.5 (17/87) | 19.5 (17/87) | 26.4 (23/87) | 100.0 (87/87) | +6 | 10/4 |
| Sealed-R3-nonC-93 | 93 | 93 | 50.5 (47/93) | 50.5 (47/93) | 51.6 (48/93) | 100.0 (93/93) | +1 | 6/5 |
| Drug-like-partial-178 | 178 | 175 | 46.3 (81/175) | 46.3 (81/175) | 48.0 (84/175) | 100.0 (175/175) | +3 | 10/7 |
| All-local-265 | 265 | 262 | 37.4 (98/262) | 37.4 (98/262) | 40.8 (107/262) | 100.0 (262/262) | +9 | 20/11 |

- Failures: `[{"case_id": "casf85_4ea2", "cohort": "CASF-85", "error": "BrokenProcessPool: A process in the process pool was terminated abruptly while the future was running or pending."}, {"case_id": "casf85_4llx", "cohort": "CASF-85", "error": "ValidityDiagnosticError: unsupported_element: receptor atom 2722 has unsupported element 'NI'"}, {"case_id": "casf85_4twp", "cohort": "CASF-85", "error": "ValidityDiagnosticError: unsupported_element: receptor atom 2664 has unsupported element 'NI'"}]`.
- **Targets NOT met**: Drug-like-398 target >63.6% cannot be evaluated on 220 missing PB-120/PB-Unseen cases; local partial 178 (175 ok) gives R4 48.0% vs R3.5 46.3% (+3 cases), CASF-85 R4 36/82 (43.9%) vs R3.5 34/82, Source C-87 R4 23/87 (26.4%) vs 17/87, non-C 93 R4 48/93 vs 47/93. PB Chem-Valid top1 100% on all 262 local ok. Clash-guard wall positive monotonic unit-tested. No claim promotion.

## LIT-PCBA R4 VS evaluation

- **ESR1_ant full uncapped** (N=4980, scored 4979, failed 1, prevalence 0.02008):

| Method | EF1% | EF5% | BEDROC(80.5) | ROC-AUC | PR-AUC | Top1 binder |
|---|---:|---:|---:|---:|---:|---|
| `B0` | 2.988 | 1.000 | 0.047 | 0.600 | 0.029 | False |
| `R3.5-MC-B0` | 2.988 | 1.200 | 0.048 | 0.612 | 0.032 | False |
| `R4_PoseVS_pose_score` | 2.988 | 1.200 | 0.054 | 0.611 | 0.032 | False |
| `R4_VS_rank_score` | 2.988 | 1.400 | 0.048 | 0.609 | 0.030 | False |

- **Paired smina comparison** on Wave10A ESR1_ant subset (100 actives+100 decoys, prevalence 0.50; smina source sha `eddc5721874c7faa2e279bcdc117768514be569a707a64a428d69628b0054dd6`): smina EF1 2.000, EF5 1.600, BEDROC 0.877, ROC 0.661, PR 0.662; R4_VS on same subset EF1 2.000, BEDROC 0.786, ROC 0.656, PR 0.629; R3.5 EF1 2.000, BEDROC 0.749.

- **Core-5 paired bounded subsets** (all actives + first 20 id-sorted decoys; prevalence varies per target and is never pooled with uncapped):

| Target | Prevalence | Method | EF1% | EF5% | BEDROC | ROC-AUC | PR-AUC | Top1 binder |
|---|---:|---|---:|---:|---:|---:|---:|---|
| ESR1_ago | 0.394 | `B0` | 0.000 | 1.269 | 0.080 | 0.642 | 0.540 | False |
| ESR1_ago | 0.394 | `R3.5-MC-B0` | 2.538 | 1.269 | 0.920 | 0.619 | 0.549 | True |
| ESR1_ago | 0.394 | `R4_PoseVS_pose_score` | 0.000 | 1.269 | 0.087 | 0.623 | 0.509 | False |
| ESR1_ago | 0.394 | `R4_VS_rank_score` | 0.000 | 1.269 | 0.087 | 0.665 | 0.573 | False |
| ESR1_ant | 0.833 | `B0` | 1.200 | 1.000 | 0.966 | 0.628 | 0.883 | True |
| ESR1_ant | 0.833 | `R3.5-MC-B0` | 1.200 | 1.000 | 0.966 | 0.618 | 0.884 | True |
| ESR1_ant | 0.833 | `R4_PoseVS_pose_score` | 1.200 | 1.000 | 0.962 | 0.639 | 0.882 | True |
| ESR1_ant | 0.833 | `R4_VS_rank_score` | 1.200 | 1.000 | 0.966 | 0.615 | 0.877 | True |
| MTORC1 | 0.829 | `B0` | 1.206 | 1.005 | 0.968 | 0.729 | 0.914 | True |
| MTORC1 | 0.829 | `R3.5-MC-B0` | 1.206 | 1.206 | 1.000 | 0.697 | 0.914 | True |
| MTORC1 | 0.829 | `R4_PoseVS_pose_score` | 1.206 | 1.206 | 0.999 | 0.680 | 0.908 | True |
| MTORC1 | 0.829 | `R4_VS_rank_score` | 1.206 | 1.005 | 0.968 | 0.736 | 0.915 | True |
| PPARG | 0.574 | `B0` | 1.741 | 1.741 | 1.000 | 0.693 | 0.789 | True |
| PPARG | 0.574 | `R3.5-MC-B0` | 1.741 | 1.741 | 1.000 | 0.756 | 0.831 | True |
| PPARG | 0.574 | `R4_PoseVS_pose_score` | 1.741 | 1.741 | 1.000 | 0.715 | 0.807 | True |
| PPARG | 0.574 | `R4_VS_rank_score` | 1.741 | 1.741 | 1.000 | 0.665 | 0.769 | True |
| TP53 | 0.798 | `B0` | 1.253 | 1.253 | 0.999 | 0.477 | 0.807 | True |
| TP53 | 0.798 | `R3.5-MC-B0` | 1.253 | 1.253 | 0.990 | 0.508 | 0.832 | True |
| TP53 | 0.798 | `R4_PoseVS_pose_score` | 1.253 | 1.003 | 0.753 | 0.522 | 0.825 | True |
| TP53 | 0.798 | `R4_VS_rank_score` | 1.253 | 1.253 | 0.999 | 0.463 | 0.802 | True |

- Scope gaps: `["Only ESR1_ant has full uncapped decoy screening (4,980 labeled); other 9 materialized targets are bounded paired subsets (all actives + first 20 id-sorted decoys), remaining decoys unscored.", "Smina paired subset comparison only available for ESR1_ant 200-ligand subset (Wave 10A); other targets lack smina runs in this wave.", "No GPU-ILS streamer timing/result generated; CPU fallback documented."]`

## Metal_coordination v2 N=31 summary (details in step10_waveB_metal_v2_ab.{json,md})

- N paired `31`; top1 metal_off `{'n': 31, 'pct': 29.032258064516128, 'rate': 0.2903225806451613, 'success': 9}`, metal_on_v2 `{'n': 31, 'pct': 25.806451612903224, 'rate': 0.25806451612903225, 'success': 8}`; PB Chem-Valid top1 regressions `3` -> zero-regressions gate `False` (FAIL); metal distance 1.8-2.6A fraction `0.7741935483870968` -> `0.9354838709677419`; capped term sum `-42.29380132925204`; default-off parity max|d| `0.0`. Recommendation: KEEP OPT-IN (default-off); do NOT promote to default because PB Chem-Valid top-1 regression gate FAILED

## Honest gaps / limitations

- CASF-2016: 283/285 scored; 3kwa and 4ea2 failed due RDKit/native explicit-H valence segfaults (no fabricated scores).
- R4 pose gate locally evaluates only CASF-85 (82/85 ok; failures 4ea2 segfault, 4llx/4twp unsupported Ni receptor) and Sealed-R3 allowed cases (180/180 ok: Source C-87 + non-C 93); PB-120 and PB-Unseen-100 input structures (220 cases) and 2 CASF-85 failures are unscored gaps. Drug-like-398 target >63.6% is NOT met on the locally evaluable 178-case partial (R4 48.0% vs R3.5 46.3%, N=175 ok; +3 cases); PB Chem-Valid top1 100% on local ok cases.
- R4 pose gate used fast e4/p8/top_k=16 offline rescoring, not the original sealed e32/refinement candidate pools; absolute rates are not comparable to sealed 63.6% headline and claims remain False.
- R4 validation split top1 38.55% (197/511) vs B0 34.05%, R3.5 38.36%; improvement is marginal/flat, not a validated breakthrough.
- LIT-PCBA: full uncapped R4 screening only ESR1_ant (4,979/4,980 prepared; 1 prep failure); other 9 materialized targets only paired bounded subsets (all actives + first 20 id-sorted decoys, prevalence 0.39-0.83). Smina paired comparison only ESR1_ant 200-ligand subset (prevalence 0.50).
- GPU streamer not used: w3 slot1_done marker appeared at 02:55 UTC during Wave10B after the CPU fallback workflow was selected, and w3 streamer compact output lacks top-pose coordinates needed by R4 features. No GPU/ROCm command was run by w1; CPU AVX2 fallback with per-worker grid cache used; timings not GPU-ILS.
- VS/affinity surrogate head: no non-CASF experimental pKd labels locally; trained on step4_r3 train-split -e_v040 physical energy and near-native/decoy contrast; predicted_pKd is uncalibrated surrogate (pearson_r ~0.97 on val surrogate energy, not experimental affinity).
- Metal v2: N=31 paired gate FAILED 0 PB Chem-Valid regressions (3 regressions: 1BNN,1CAQ,1D8M); top1 9->8, metal distance in 1.8-2.6A 0.774->0.935, capped/directional term sum -42.29 (max per-pose -2.54); keep opt-in/default-off. Default-off bit-exact parity 0.0 passed.
- All claim flags False; no scientific/product claim.

## Runtime API for w2/w3

- `module`: betelgeuze_engine_v2.docking.rescorer_r4_pose_vs
- `weights`: betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.json
- `load`: load_r4_rescorer(path: str|Path|None = None) -> R4PoseVSRescorer (default sibling JSON; FileNotFoundError if missing)
- `predict`: R4PoseVSRescorer.predict_from_feature_vectors(pose_features: np.ndarray[N,35], vs_features: np.ndarray[N,35]) -> list[dict] with exact keys pose_score, predicted_pKd, vs_rank_score, confidence_tier, applicability_warning
- `score_pose`: R4PoseVSRescorer.score_pose(r2_ctx, coords, score_terms: Mapping[str,float], *, base_score: float|None = None) -> dict (same exact 5 keys)
- `score_poses_batch`: R4PoseVSRescorer.score_poses_batch(r2_ctx, coords_list, score_terms_list, base_scores=None) -> list[dict]
- `forward_equations`: z=(x-feature_mean)/max(feature_std,1e-6); h1=tanh(z@w1+b1); h2=tanh(h1@w2+b2); y=(h2@w3+b3)+z@linear_w+linear_b per member; pose_score=anchor_base_score + alpha_max*tanh(mean_m y_pose_m/alpha_max) + clash_wall(clash_min_ratio); clash_wall=wall_weight*clip((ratio_high-ratio)/(ratio_high-ratio_low),0,1) if ratio<ratio_high else 0; member_pkd_m=pkd_scale_m*y_vs_m+pkd_bias_m; predicted_pKd=mean_m member_pkd_m; vs_rank_score=-predicted_pKd; confidence_tier by max(pose_member_std, std(member_pkd_m)) <=0.5 high / <=1.2 medium / else low; applicability_warning non-null for heavy<8 or >80, rotors>30, clash_ratio<0.80, std>1.2, or non-finite features.
- `parity_note`: w3 Rust native score_r4_pose_vs_batch can parity-test against runtime forward from feature vectors; feature_names first 16 pair channels then clash/surface/elec/dir/count/domain/hydrophobic/anchor/baseline_r35_delta (35D).
