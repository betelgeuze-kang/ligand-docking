# Step 10 Wave 10C Phase A — Evaluation Evidence & Cohort Reclassification Audit (G4/G6)

- **Claim flags**: all `False` ({"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false})
- **Phase**: Phase A only — read-only audit; NO training, NO model/weight edits, NO sealed/new model evaluation
- **Base SHA / worker SHA**: `cb5696f42f94fa0f7bfac2c88fac033a999ac710` / `eed7a283e04fa0e0f19de6365dbed535c9ce8747`
- **G6 independent generalization verdict**: **`BLOCKED / NOT_RUN`** (no untouched locked local cohort; Sealed-R4-Drug disqualified as historical; Sealed-R5 not locally accessible)
- **G4 status reminder**: G4 BLOCKED (see step10_waveC_w1_data_qualification.json); no affinity qualification possible
- **Resources**: estimate CPU<=1T, RAM<=1.0 GiB, GPU jobs=0; disk free 120.405 GiB
- **Zero-Torch**: torch_imported_in_process=False

## Cohort reclassification & allowed/disallowed use matrix

| Cohort | N | Status | Training | Model selection | Calibration | Reporting | Independent validation |
|---|---:|---|---:|---:|---:|---:|---:|
| Cluster-Val | 534 | development_model_selection | False | True | False | True | False |
| CASF-85 | 85 | regression_evaluation | False | False | False | True | False |
| Sealed-R3 | 180 | regression_evaluation | False | False | False | True | False |
| Sealed-R4-Drug | 120 | historical_holdout_reassessment | False | False | False | True | False |
| CASF-2016 | 285 | public_benchmark | False | False | False | True | False |
| Sealed-R5 | None | independent_validation_blocked | False | False | False | False | False |
| R3.5-training-history | 4229 | training_history_indirect_exposure | True | False | False | True | False |
| R4-training-split | 3713 | training_history_surrogate | True | False | False | True | False |
| R4-local-pose-gate-partial | 265 | local_diagnostic_partial | False | False | False | True | False |
| PB-120/PB-Unseen-100 | 220 | regression_evaluation | False | False | False | True | False |
| N25-diagnostic-subset | 25 | local_diagnostic_partial | False | False | False | True | False |
| Metal30-diagnostic-subset | 31 | local_diagnostic_partial | False | False | False | True | False |
| LIT-PCBA-10targets | 10 | vs_benchmark_partial | False | False | False | True | False |
| Sealed-R3-SourceC-87 | 87 | regression_evaluation | False | False | False | True | False |
| Sealed-R3-nonC-93 | 93 | regression_evaluation | False | False | False | True | False |

- **Cluster-Val** = development/model selection (534 manifest / 511 pair-cache).
- **CASF-85 & Sealed-R3** = regression evaluation only (previously observed).
- **Sealed-R4-Drug (N=120)** = **historical_holdout_reassessment**, explicitly NOT untouched independent validation: R3.5 `62/120 (51.67%)` vs smina `47/120 (39.17%)`, exact two-sided McNemar `p=0.00813` already observed (`BENCHMARK_CARD.md:205`, `gate1c_summary.json`).
- **CASF-2016 (285)** = public benchmark (Wave10B scored 283/285; failures 3kwa/4ea2); public reporting only.
- **Sealed-R5** = absent locally; no truly untouched independent cohort -> **G6 BLOCKED / NOT_RUN**.

## Four-axis decoupled Phase B qualification criteria

### Pose
- Endpoint: PB Chem-Valid AND symmetry-corrected heavy-atom RMSD <= 2.0 A (ITT; failures count as non-success)
- Non-inferiority vs R3.5: margin **-3.0 pp**, lower bound of 95% Newcombe paired score CI for Delta = p_R4_1 - p_R3_5 >= -0.030; enumerate every R3.5-success/R4.1-fail discordant case ID; automatically fail on any PB Chem-Valid regression; require regression rate <= 5.0% of paired N and full cause classification
- Superiority vs smina: one-sided exact paired McNemar binomial test on ITT paired outcomes, alpha=0.05
- PoseBusters: PB Chem-Valid top-1 rate >= 0.99 on every reported cohort (ITT); chirality failures=0; validity regressions=0
- Independent generalization: N>=100, locked never-evaluated cohort; otherwise BLOCKED/NOT_RUN

### Affinity calibration
- RMSE baseline: `RMSE_const = sqrt(mean_{i in eval} (y_i - mean_{j in train_cal} y_j)^2) where mean is over the frozen training/calibration split, never eval`
- Improvement criterion: RMSE_eval <= RMSE_const - 0.10 log10 units on each assay type with n >= 200
- Local reference only: Wave 10B CASF-2016 public benchmark (283/285 scored) R4-PoseVS RMSE=1.7838 vs R3.5=1.7845; this is a public-benchmark reference, NOT an independent calibration pass; local CASF-2016 label population SD (all 285 labels) = 2.170392 (mean=6.486479), not a split baseline
- ECE: 10 bins over [0,14] pKd, `ECE = sum_{b=0}^{9} (n_b / N_scored) * |mean_pred_b - mean_true_b|; empty bins contribute 0`, threshold `ECE <= 0.50 pKd units on the independent evaluation split, separately for Kd and Ki; N >= 200 per assay type`
- 90% PI: `mu +/- 1.6448536269514722 * sigma where mu=predicted_pKd ensemble mean and sigma=population std of member_pkd`, tolerance `coverage in [0.85, 0.95] (nominal 0.90 +/- 0.05), minimum N >= 200; calibration/conformal scaling fit only on calibration split and frozen before evaluation`
- Failure handling: `{"failure_rate_threshold": "<= 0.01 per assay type; no silent exclusion; failed PI counts as uncovered", "itt_failure_error": 5.0, "rmse_itt": "failed/non-finite prediction gets absolute error 5.0 pKd units in ITT RMSE denominator; report n_total, n_scored, n_failed, failure_rate"}`
- Split independence: calibration split disjoint from train/eval/holdout under SPLIT_POLICY thresholds (full-chain <0.30, binding-site <0.40, ligand Tanimoto <0.85, no PDB ID or UniProt overlap); evaluation labels never used for calibration/threshold selection

### LIT-PCBA VS (strictly separated tables)
- **Table A Full 10/10 Uncapped**: current targets completed **1/10** (only ESR1_ant 4,980 labels / 4,979 scored / 1 failed; prevalence 0.02008); 9 targets missing; status **INCOMPLETE_BLOCKED**; pooled median **null**.
- **Table B Bounded Subset**: core5 paired all-actives + first 20 decoys (N=33/120/117/47/99; full denominators listed in JSON); diagnostic only; no mixed median.
- **Table C Paired smina Subset**: ESR1_ant paired 100 actives + 100 decoys (N=200, prevalence 0.50); smina EF1 2.000/EF5 1.600/BEDROC 0.877 vs R4_VS EF1 2.000/EF5 1.200/BEDROC 0.786; separate table only.
- Forbidden: mixing full/bounded/paired rows or omitting total denominator/failure rate/active prevalence.

### Independent generalization
- requires a truly untouched, locally locked independent cohort; Sealed-R4-Drug is historical_holdout_reassessment (not independent); Sealed-R5 not locally present -> G6 BLOCKED/NOT_RUN

## Unmet / untestable criteria (honest)

- **pose / non-inferiority vs R3.5 with discordant regression audit** — `UNTESTABLE_FOR_PHASE_B_QUALIFICATION`: R4 fast local gate is partial (262/265 ok) and fast e4/p8 budget, not pre-registered independent non-inferiority trial; drug-like partial 84/175 (48.0%) misses >63.6% target; no independent cohort.
- **pose / superiority vs smina** — `NOT_MET / UNTESTABLE`: CASF-85 R3.5 45/85 vs smina 47/85 (p=0.831812; inferior by -2.4pp); R4 local fast gate partial not smina-superior; no independent superiority test.
- **pose / PoseBusters chemical validity + independent generalization** — `PARTIAL / BLOCKED`: R4 local ok PB top1 262/262 (100%) but CASF-85 82/85, 4llx/4twp/4ea2 failures, PB-120/PB-Unseen 220/398 input gap; no untouched independent cohort (Sealed-R5 absent; Sealed-R4 historical).
- **affinity_calibration / licensed experimental Kd/Ki dataset with assay-separated calibration split** — `BLOCKED`: No commercial-clean non-CASF experimental affinity dataset locally; CASF 285 labels untyped and missing conditions; LIT binary only; step4_r3 surrogate only; G4 BLOCKED.
- **affinity_calibration / RMSE baseline/ECE/PI calibration with independent eval** — `NOT_RUN / UNTESTABLE`: No independent calibration/eval split exists; R4 predicted_pKd is uncalibrated surrogate; public CASF-2016 Wave10B R4 RMSE 1.7838 vs R3.5 1.7845 is public benchmark reference only; ECE/PI coverage not measured on independent data.
- **lit_pcba_vs / full 10/10 uncapped tables with full denominators/failure rates** — `BLOCKED`: Only ESR1_ant full uncapped (4,980/4,979 scored/1 failed); 9/10 full uncapped missing; core5 bounded subsets (first 20 decoys) and paired smina subset (ESR1_ant N=200) cannot be mixed or used to qualify full benchmark.
- **independent_generalization / truly untouched locked independent cohort (Sealed-R5 or equivalent)** — `BLOCKED / NOT_RUN`: No Sealed-R5/local untouched independent manifest accessible; Sealed-R4-Drug is historical_holdout_reassessment because 62/120, p=0.00813 already observed; G6 BLOCKED/NOT_RUN.

## No model/weight edits proof

- rescorer JSON sha base/worker = `0bb93e0512fcd0fa8f0b8f0457a65452902f913b48ecdf3f20977dc7621dabc8` / `0bb93e0512fcd0fa8f0b8f0457a65452902f913b48ecdf3f20977dc7621dabc8` unchanged=True
- rescorer Python sha base/worker = `0923dff03ef2cd301d8d17aa5be08c694797360dd66b202e23772a37a40c73aa` / `0923dff03ef2cd301d8d17aa5be08c694797360dd66b202e23772a37a40c73aa` unchanged=True
- git diff names base..worker for rescorer files: `[]`
