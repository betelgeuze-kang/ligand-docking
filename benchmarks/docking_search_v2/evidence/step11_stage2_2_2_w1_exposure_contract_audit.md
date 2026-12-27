# Step 11 Stage 2.2.2 · W1 Protocol v2.1 Contract Binding & P1-08 Exposure-History Audit

- **Schema:** `betelgeuze.step11_stage2_2_2_w1_exposure_contract_audit/1.0.0`
- **Stage:** `STEP11_STAGE2_2_2_W1_PROTOCOL_V2_1_BINDING_AND_P1_08_EXPOSURE_AUDIT`
- **Generated (UTC):** `2026-12-27T07:49:08Z`
- **Base commit / branch:** `6d52776d884b91d8237614a467182ded1644a40f` / `feat/step11-s222-w1-v21-exposure`
- **Status:** `COMPLETED_NON_SEALING_EXPOSURE_DETECTED_FAIL_CLOSED`
- **Guards:** `locked_v1_exists=False`, `vault_sealed=False`, `STAGE2_TRAINING_AUTHORIZED=False`, `G4_STATUS=BLOCKED`, `G6_STATUS=BLOCKED`, `lock1_sealing_allowed=False`
- **Claim flags:** all five `False`.
- **Zero-run / zero-Torch runtime:** `True`; network calls = `0`, mmCIF downloads = `0`, docking = `0`, model inference = `0`, RMSD = `0`, GPU jobs = `0`.

## 1. Protocol v2.1 Contract Lineage & Lock-1 Binding (P1-05)

| Role | Path | File SHA-256 | Contract digest | Validator valid / digest verified |
|---|---|---|---|---|
| Parent Protocol v2 contract | `benchmarks/docking_search_v2/evidence/step11_stage2_sealed_r5_protocol_v2_contract.json` | `c4f2dcdaf1b5fbdc0047ee4be624cd62121a7e58667de84307f2cb0384c0ea54` | `protocol_sha256 = fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1` | `True` / `True` |
| Protocol v2.1 amendment | `benchmarks/docking_search_v2/evidence/step11_stage2_2_w1_protocol_v2_1_contract.json` | `e51a4273d185cf09808f13142a5e903a7ce5b96552d0f443c4504e3f034a2dcc` | `protocol_v2_1_sha256 = 0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8` | `True` / `True` |

- **Binding valid (fail-closed):** `True`; failed checks: `[]`.
- **Preserved digests in binding record:** `protocol_v2_1_sha256 = 0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8`, `parent_protocol_v2_sha256 = fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1`.
- **Lineage:** v2.1 `parent_protocol_v2_sha256` == parent `protocol_sha256`; v2.1 `parent_protocol_v2_contract_file_sha256` = `c4f2dcdaf1b5fbdc0047ee4be624cd62121a7e58667de84307f2cb0384c0ea54`; parent source SHA-256 = `dcb47d54135551a009fd68afab423f098a1aed38bbb6e76ec63fb8b583e65305`.
- **v2.1 draft status:** `DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL` (owner approval required = `True`).

### 1.1 2015-2026 evaluation window authorization

- Parent v2 window start is `2021-01-01T00:00:00Z` with allowed windows `['2025-01-01', '2024-01-01', '2023-01-01', '2022-01-01', '2021-01-01']`; it does **not** authorize the `2015-01-01..2026-12-23` window (`parent_v2_authorizes_requested_window = False`).
- Protocol v2.1 defines `2015-01-01T00:00:00Z` through `2026-12-23T00:00:00Z` (`amendment_scope = TEMPORAL_LOWER_BOUND_EXTENSION_ONLY_2015_01_01`) and is the ONLY contract digest under which that window is authorized (`protocol_v2_1_authorizes_requested_window_under_digest = True`).
- The v2.1 amendment is still `DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL`: `owner_approved = False`, `effective_for_lock1_sealing = False`, `lock1_sealing_allowed = False`.

### 1.2 Contract-bound Lock-1 3-state classification

- **K_realized = 101** (hard min `100`, target `150`) -> **`HARD_MIN_MET_TARGET_NOT_MET`**
- Preserves both digests: `protocol_v2_1_sha256 = 0909eda3c2e355ecdbbcc3acd0fbb89a2b146e79a6bf43f00d0ad3d31a2863d8`, `parent_protocol_v2_sha256 = fd2f031a92cf2ecc38cd26022fcc8a6f0dc2454a1c68c5c59537167b8a3098d1`.
- `lock1_sealing_allowed = False`, `contract_status = DRAFT_AMENDMENT_PENDING_OWNER_APPROVAL`, `requires_protocol_amendment_with_new_digest = True`.
- Policy-sensitivity classification at excluded-external K=96: `BLOCKED_HARD_MIN_NOT_MET` (`lock1_sealing_allowed = False`).

## 2. P1-08 Machine-Verifiable Exposure-History Audit

- **Claim under audit:** external non-1801 existing772/priority313 PDBs have 0 training, 0 docking, and 0 evaluation exposure
- **Prior W3 prose note zero-exposure claim supported:** `False`; **refuted for full external pool:** `True`.
- **Zero-exposure claim verdict:** **`ZERO_EXPOSURE_CLAIM_REFUTED_FOR_FULL_EXTERNAL_POOL_FAIL_CLOSED`**; `exposure_detected = True`, `fail_closed_gate_triggered = True`.

### 2.1 Exact audited sets

| Audited set | Count | Sorted-newline SHA-256 |
|---|---:|---|
| `external_existing772_non1801` | 625 | `7c27179461672dda4be18a04e4625fe1bde5c9f5ce997d1c90dda8ba28c701ec` |
| `external_priority313_non1801` | 250 | `7aa404e7fe9ef053d0cea031bcc4dae837011236b2d429c7331b20b6d5a4ddeb` |
| `external_non1801_union` | 875 | `81d9a0616888556d820f1fcd36c57c2785e79ace574814fa59328803f3223e99` |
| `affected_87_pb_pass_candidates` | 87 | `f93e35564a561c94d035e3d4276e32f9128cfa2c762cb3b7ff7c5890fb7f8d1b` |
| `affected_87_external_targets` | 21 | `a780f86862582f9641977aa52177b4c268bdf76c400a90ac187b4003e63ad084` |

- Existing772: all `772`, 1,801 overlap `147`, non-1801 **`625`**. Priority313: all `313`, 1,801 overlap `63`, non-1801 **`250`**; disjoint = `True`; union = **`875`**.
- Affected 87 PB-passing candidates: all in 1,801 = `True`, all in W2 PB-pass = `True`; external targets = **`21`** (subset of the non-1801 union = `True`).
- External target mapping reconstructed independently and matches W3's 87-candidate set exactly: `True`; W3 sample hits verified `15/15`.

### 2.2 Exposure overlap matrix (exact machine counts)

| Audited set | vs training 4,269 | vs eval canonical 900 | vs strict prior_g4 21,548 | vs docking/RMSD outcome metrics | vs locked_v1 sealed runs |
|---|---:|---:|---:|---:|---:|
| `external_existing772_non1801` (625) | 4 | 12 | 46 | 12 | 0 |
| `external_priority313_non1801` (250) | 4 | 4 | 22 | 4 | 0 |
| `external_non1801_union` (875) | 8 | 16 | 68 | 16 | 0 |
| `affected_87_pb_pass_candidates` (87) | 0 | 0 | 0 | 0 | 0 |
| `affected_87_external_targets` (21) | 0 | 0 | 7 | 0 | 0 |

**Honest correction of the brief's expected zero counts:** the requested zeros (`0` training, `0` eval canonical, `0` strict prior_g4, `0` locked_v1) **do hold for the 87 affected candidates** (`True` and for the 21 external targets except 7 strict prior_g4 overlaps), but they **DO NOT hold for the full 625+250 non-1801 external pool** (`requested_zero_counts_hold_for_full_external_pool = False`). The audit therefore reports the exact nonzero counts rather than fabricating zeros, and fails closed.

### 2.3 Nonzero overlap detail

- **Training manifest (8 overlaps, all train split = `True`):** `10QF`, `14CN`, `14CP`, `14CQ`, `24ZP`, `24ZQ`, `37EU`, `8ZIO`; per-PDB split: `{'10QF': ['train'], '14CN': ['train'], '14CP': ['train'], '14CQ': ['train'], '24ZP': ['train'], '24ZQ': ['train'], '37EU': ['train'], '8ZIO': ['train']}`.
- **Eval canonical 900 (16 overlaps; with raw metrics = `16`, with RMSD raw metrics = `16`):** `45NZ`, `8VNX`, `8VUB`, `8VUM`, `9BO0`, `9BO2`, `9D04`, `9F8H`, `9FSJ`, `9HK5`, `9HYH`, `9MSV`, `9OO9`, `9Q9B`, `9R25`, `9S18`; by cohort: `{'45NZ': ['Sealed-R3'], '8VNX': ['Sealed-R4-Drug'], '8VUB': ['Sealed-R4-Drug'], '8VUM': ['Sealed-R4-Drug'], '9BO0': ['Sealed-R4-Drug'], '9BO2': ['Sealed-R4-Drug'], '9D04': ['Sealed-R4-Drug'], '9F8H': ['Sealed-R4-Drug'], '9FSJ': ['Sealed-R4-Drug'], '9HK5': ['Sealed-R4-Drug'], '9HYH': ['Sealed-R4-Drug'], '9MSV': ['Sealed-R4-Drug'], '9OO9': ['Sealed-R4-Drug'], '9Q9B': ['Sealed-R4-Drug'], '9R25': ['Sealed-R4-Drug'], '9S18': ['Sealed-R4-Drug']}`.
- **Strict prior_g4 21,548 (68 overlaps; G4-BindingDB-pool = `48`, R3.5-train = `8`, sealed eval cohorts = `16`):**

  `10OO`, `10OQ`, `10OU`, `10QF`, `14CN`, `14CP`, `14CQ`, `24ZP`, `24ZQ`, `37EU`, `45NZ`, `8S17`, `8S88`, `8VNX`, `8VQ5`, `8VTC`, `8VUB`, `8VUM`, `8ZIO`, `9BO0`, `9BO1`, `9BO2`, `9BQ7`, `9BQA`, `9D04`, `9D5E`, `9D5F`, `9D5H`, `9D5P`, `9F8H`, `9FSJ`, `9FWM`, `9G14`, `9G63`, `9HH5`, `9HK5`, `9HYH`, `9HZH`, `9I1S`, `9IWM`, `9IWO`, `9KJN`, `9KW5`, `9LOT`, `9LPD`, `9MSV`, `9N06`, `9OB8`, `9OO9`, `9PD9`, `9Q9B`, `9QCH`, `9R25`, `9R3H`, `9R3M`, `9R3O`, `9RDF`, `9S18`, `9SJP`, `9T2V`, `9T3Q`, `9VCE`, `9VCI`, `9VFA`, `9X43`, `9XUA`, `9Y6K`, `9Y6L`

- **External target strict overlap (7/21):** `9BQ7`, `9BQA`, `9D5E`, `9D5F`, `9D5H`, `9D5P`, `9KJN`; external targets in training = `0`, in eval = `0`.
- **Affected candidates matching a strict-prior_g4 target:** `15`/87: `9BQC`, `9BQD`, `9D5G`, `9KJG`, `9KJH`, `9KJI`, `9KJK`, `9KJL`, `9KJM`, `9KJO`, `9KJP`, `9KJQ`, `9KJS`, `9TP9`, `9TPD`.
- **Historical docking/RMSD evidence artifacts (repo role `historical_docking_rmsd_or_model_evidence`):** raw-token overlap per set = `{'affected_87_external_targets': {'count': 0, 'pdb_ids': []}, 'affected_87_pb_pass_candidates': {'count': 0, 'pdb_ids': []}, 'external_existing772_non1801': {'count': 4, 'pdb_ids': ['10QF', '24ZP', '24ZQ', '8ZIO']}, 'external_non1801_union': {'count': 9, 'pdb_ids': ['10QF', '14CN', '14CP', '14CQ', '24ZP', '24ZQ', '37EU', '45NZ', '8ZIO']}, 'external_priority313_non1801': {'count': 5, 'pdb_ids': ['14CN', '14CP', '14CQ', '37EU', '45NZ']}}`.
- **Stage 1.5 evaluation-outcome audit artifact (`r35_stratification`):** raw-token overlap per set = `{'affected_87_external_targets': {'count': 0, 'pdb_ids': []}, 'affected_87_pb_pass_candidates': {'count': 0, 'pdb_ids': []}, 'external_existing772_non1801': {'count': 13, 'pdb_ids': ['8VNX', '8VQ5', '8VUB', '8VUM', '9BO0', '9BO2', '9FSJ', '9HK5', '9MSV', '9OO9', '9Q9B', '9R25', '9S18']}, 'external_non1801_union': {'count': 20, 'pdb_ids': ['14CN', '14CP', '14CQ', '45NZ', '8VNX', '8VQ5', '8VUB', '8VUM', '9BO0', '9BO2', '9D04', '9F8H', '9FSJ', '9HK5', '9HYH', '9MSV', '9OO9', '9Q9B', '9R25', '9S18']}, 'external_priority313_non1801': {'count': 7, 'pdb_ids': ['14CN', '14CP', '14CQ', '45NZ', '9D04', '9F8H', '9HYH']}}`.
- **Eval canonical overlaps with RMSD raw metrics (16):** `45NZ`, `8VNX`, `8VUB`, `8VUM`, `9BO0`, `9BO2`, `9D04`, `9F8H`, `9FSJ`, `9HK5`, `9HYH`, `9MSV`, `9OO9`, `9Q9B`, `9R25`, `9S18`.

### 2.4 Audited source artifacts (path + SHA-256)

| Source | Path | SHA-256 | Records |
|---|---|---|---:|
| Training manifest | `/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/train_r3_manifest.json` | `e746a783d1057752640fb6170bc0355f19bf23495dc55c9a41cd83ff2b301219` | 4269 unique PDBs / 4269 cases |
| Eval canonical 900 cases | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/canonical_r35_rr7_cases.json` | `3aacd27129819ea58f6c0634223ef0e193b8b7964da38d7be1cf3996402fc4f7` | 900 cases / 815 unique PDBs |
| Strict prior_g4 scope sets | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/analysis/part_b_g4_scope_sets.json` | `56518e823b975c0fbad6cb5de73f7aa4a436829f5295c7da8c57aac29658dd3a` | 21548 PDBs |
| Prior cohorts breakdown | `/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/prior_cohorts.json` | `bf23cca4f0ee23aeb238b0530066954ab653256f0b63e45ce7da1bd88d4b0cd5` | 21548 union PDBs |
| Protected external reference sequences | `/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity/analysis/protected_reference_sequences.json` | `dc7c5590f38d83a29b99465729b6dce3d8ecbd238f0f21a4e92ee89fcfb1e8c2` | 772 existing772 / 313 priority313 |
| Wave 4 ablation outcomes | `benchmarks/docking_search_v2/evidence/wave4_ablation_outcomes.json` | `7eba0a77376261a263c3479739cadfa65be4d20c95d2f0acd1bbbc915ac74a97` | 272 case IDs / 272 with RMSD |
| Sealed-R5 `locked_v1` | `/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1` | n/a | exists = `False` (absent = `True`) |

- Both JSON scans exclude this audit and its downstream eligibility summary to avoid circular hashes.
- **Repo evidence JSON scan:** `70` files under `benchmarks/docking_search_v2/evidence`; role counts = `{'historical_docking_rmsd_or_model_evidence': 31, 'stage11_evaluation_overlap_or_outcome_audit': 6, 'stage11_structural_pb_leakage_or_contract_evidence': 33}`; files with any overlap = `21`.
- **Repo-wide JSON scan:** `508` JSON files scanned (`438` outside evidence); outside-evidence JSON hits = `0`.
- **Historical docking-role artifacts audited:** `development-evidence.json`, `development-result.json`, `step10_waveA_flex_ils_and_streamer.json`, `step10_waveA_lit_pcba_uncapped.json`, `step10_waveA_metal_proximal_30.json`, `step10_waveA_ops_rocm_ci.json`, `step10_waveA_ranking_gap_audit.json`, `step10_waveA_vs_casf2016_baseline.json`, `step10_waveB_api_ci_docker.json`, `step10_waveB_metal_v2_ab.json`, `step10_waveB_native_flex_speed.json`, `step10_waveB_r4_pose_vs_report.json`, `step10_waveC_checkpoint_v2_contract.json`, `step10_waveC_integrated_phaseA_scorecard.json`, `step10_waveC_w1_data_qualification.json`, `step10_waveC_w1_eval_audit.json`, `step10_waveC_w2_ci_baseline.json`, `step10_waveC_w2_ops_recovery_ci.json`, `step10_waveC_w3_checkpoint_native.json`, `step8_p1_post_relax_pb_regression.json`, `step9_waveA_cpu_kernel_speedup.json`, `step9_waveA_guided_e16_report.json`, `step9_waveA_post_relax_internal.json`, `step9_waveB_gpu_ils_rocm_report.json`, `step9_waveB_metal_water_ab.json`, `step9_waveC_flex_water_ab.json`, `step9_waveC_gpu_ils_speedup.json`, `vs_enrichment_report.json`, `wave4_ablation_outcomes.json`, `wave4_ablation_report.json`, `wave4_hip_rocm_report.json`.

#### Repo evidence JSON files containing audited PDB IDs

| File | Role | Nonzero overlap counts by set |
|---|---|---|
| `step10_waveA_ranking_gap_audit.json` | `historical_docking_rmsd_or_model_evidence` | `{'external_non1801_union': {'raw': 1, 'structured': 1}, 'external_priority313_non1801': {'raw': 1, 'structured': 1}}` |
| `step10_waveB_r4_pose_vs_report.json` | `historical_docking_rmsd_or_model_evidence` | `{'external_existing772_non1801': {'raw': 1, 'structured': 1}, 'external_non1801_union': {'raw': 1, 'structured': 1}}` |
| `step10_waveC_w1_data_qualification.json` | `historical_docking_rmsd_or_model_evidence` | `{'external_existing772_non1801': {'raw': 4, 'structured': 1}, 'external_non1801_union': {'raw': 9, 'structured': 1}, 'external_priority313_non1801': {'raw': 5, 'structured': 0}}` |
| `step11_stage1_1_w1_rr7_audit.json` | `stage11_evaluation_overlap_or_outcome_audit` | `{'external_existing772_non1801': {'raw': 13, 'structured': 13}, 'external_non1801_union': {'raw': 17, 'structured': 17}, 'external_priority313_non1801': {'raw': 4, 'structured': 4}}` |
| `step11_stage1_1_w3_g6_expansion_feasibility.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_external_targets': {'raw': 2, 'structured': 2}, 'affected_87_pb_pass_candidates': {'raw': 46, 'structured': 46}, 'external_existing772_non1801': {'raw': 46, 'structured': 46}, 'external_non1801_union': {'raw': 57, 'structured': 51}, 'external_priority313_non1801': {'raw': 11, 'structured': 5}}` |
| `step11_stage1_1_w3_g6_repro_audit.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_pb_pass_candidates': {'raw': 46, 'structured': 46}, 'external_existing772_non1801': {'raw': 38, 'structured': 38}, 'external_non1801_union': {'raw': 38, 'structured': 38}}` |
| `step11_stage1_3_w2_rr7_chain_dissection.json` | `stage11_evaluation_overlap_or_outcome_audit` | `{'external_non1801_union': {'raw': 1, 'structured': 1}, 'external_priority313_non1801': {'raw': 1, 'structured': 1}}` |
| `step11_stage1_3_w3_g6_313_feasibility.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_external_targets': {'raw': 5, 'structured': 5}, 'affected_87_pb_pass_candidates': {'raw': 35, 'structured': 35}, 'external_existing772_non1801': {'raw': 2, 'structured': 2}, 'external_non1801_union': {'raw': 252, 'structured': 252}, 'external_priority313_non1801': {'raw': 250, 'structured': 250}}` |
| `step11_stage1_4_w1_g4_full_ccby_audit.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_external_targets': {'raw': 5, 'structured': 5}, 'external_existing772_non1801': {'raw': 22, 'structured': 22}, 'external_non1801_union': {'raw': 32, 'structured': 32}, 'external_priority313_non1801': {'raw': 10, 'structured': 10}}` |
| `step11_stage1_4_w2_rr7_full_3d_audit.json` | `stage11_evaluation_overlap_or_outcome_audit` | `{'external_existing772_non1801': {'raw': 2, 'structured': 2}, 'external_non1801_union': {'raw': 6, 'structured': 6}, 'external_priority313_non1801': {'raw': 4, 'structured': 4}}` |
| `step11_stage1_4_w3_g6_diversity_audit.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_pb_pass_candidates': {'raw': 2, 'structured': 2}}` |
| `step11_stage1_5_w2_r35_stratification.json` | `stage11_evaluation_overlap_or_outcome_audit` | `{'external_existing772_non1801': {'raw': 12, 'structured': 12}, 'external_non1801_union': {'raw': 16, 'structured': 16}, 'external_priority313_non1801': {'raw': 4, 'structured': 4}}` |
| `step11_stage1_5_w3_train_purge_g6_union.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_external_targets': {'raw': 17, 'structured': 17}, 'affected_87_pb_pass_candidates': {'raw': 46, 'structured': 46}, 'external_existing772_non1801': {'raw': 178, 'structured': 178}, 'external_non1801_union': {'raw': 355, 'structured': 355}, 'external_priority313_non1801': {'raw': 177, 'structured': 177}}` |
| `step11_stage1_w3_g6_sealed_r5_lock1.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_pb_pass_candidates': {'raw': 23, 'structured': 23}, 'external_existing772_non1801': {'raw': 1, 'structured': 1}, 'external_non1801_union': {'raw': 1, 'structured': 1}}` |
| `step11_stage2_2_2_w2_global_pairwise_audit.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_pb_pass_candidates': {'raw': 52, 'structured': 52}}` |
| `step11_stage2_2_w1_population_freeze.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_pb_pass_candidates': {'raw': 87, 'structured': 87}}` |
| `step11_stage2_2_w2_structural_pb_audit.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_pb_pass_candidates': {'raw': 87, 'structured': 87}}` |
| `step11_stage2_2_w3_leakage_and_attribution.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_external_targets': {'raw': 10, 'structured': 10}, 'affected_87_pb_pass_candidates': {'raw': 87, 'structured': 87}, 'external_existing772_non1801': {'raw': 7, 'structured': 7}, 'external_non1801_union': {'raw': 11, 'structured': 11}, 'external_priority313_non1801': {'raw': 4, 'structured': 4}}` |
| `step11_stage2_w1_protocol_v2_feasibility.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'affected_87_external_targets': {'raw': 1, 'structured': 0}, 'affected_87_pb_pass_candidates': {'raw': 28, 'structured': 0}, 'external_existing772_non1801': {'raw': 6, 'structured': 0}, 'external_non1801_union': {'raw': 6, 'structured': 0}}` |
| `step11_stage2_w3_p4_corpus_audit.json` | `stage11_structural_pb_leakage_or_contract_evidence` | `{'external_existing772_non1801': {'raw': 2, 'structured': 2}, 'external_non1801_union': {'raw': 2, 'structured': 2}}` |
| `wave4_ablation_outcomes.json` | `historical_docking_rmsd_or_model_evidence` | `{'external_non1801_union': {'raw': 1, 'structured': 1}, 'external_priority313_non1801': {'raw': 1, 'structured': 1}}` |

### 2.5 What WAS done on `existing772` / `priority313`

- **Stage 1.1/1.3/1.4/2.2 zero-run counters all zero:** `True`.
- **Performed on these pools within the audited pipeline:** structural crystallography checks (mmCIF crystal geometry); PoseBusters 0.3.1 crystal self-check (dock + redock); metadata / RCSB release-date screening; sequence/metadata/ligand leakage discovery (MMseqs2 local cache); representative selection and clustering audits.
- **NOT executed by the audited Stage 1.1/1.3/1.4/2.2 pipeline:** docking; model inference; model training / weight updates; RMSD or outcome evaluation; GPU jobs.
- **Important historical-exposure distinction:** these zero-run counters describe this pipeline's own runs only. Historical frozen artifacts already contain 8 external-pool PDB IDs in the 4,269-case R3 training manifest, 16 in the canonical 900-case evaluation set (all 16 with `raw_metrics` including R3.5 RMSD outcomes; plus `45NZ` in `wave4_ablation_outcomes`), and 68 in the strict prior_g4 PDB-ID scope.

## 3. Protocol v2 §5.1 Reconciliation & Owner Decision

- **Protected union (`strict_current_g4_scope`):** `21548` PDB IDs (17,075 G4-BindingDB-pool + prior cohorts; union 21,548).
- **Non-1801 external union overlap with controlled union:** `68` / `875` (`0.077714`).
- **Matched external targets:** 21 total; `7` inside strict prior_g4; 0 in training; 0 in eval canonical; `15`/87 affected candidates match a strict-prior_g4 target.
- **K under W3 strict verbatim = `101` (`HARD_MIN_MET_TARGET_NOT_MET`)**; if non-1801 external pools are excluded, **K = `96` (`BLOCKED_HARD_MIN_NOT_MET`)**.
- **Owner decision required before Lock-1:** `True`; **reconciliation verdict:** `OWNER_POLICY_DECISION_REQUIRED_LOCK1_NOT_SEALABLE`.
- **Reason:** Under strict verbatim Protocol v2 as implemented by W3, K=101 (HARD_MIN_MET_TARGET_NOT_MET) holds ONLY if the unsealed non-1801 existing772/priority313 discovery pools are not treated as leakage. Interpreting Protocol v2 §5.1's protected union strictly against those pools excludes the 87 affected candidates and drops K to 96 (BLOCKED_HARD_MIN_NOT_MET). In addition, the machine audit refutes zero historical exposure of the full external pool (8 training, 16 eval canonical with RMSD metrics, 68 strict prior_g4) and finds 7/21 matched external targets already inside strict_current_g4_scope. An explicit owner §5.1 policy decision and approval are required before any Lock-1 build or seal.

## 4. Non-Sealing Guard & Limitations

- `locked_v1/` is absent, `vault_sealed = False`, `STAGE2_TRAINING_AUTHORIZED = False`, `G4_STATUS = BLOCKED`, `G6_STATUS = BLOCKED`, and all five claim flags remain `False`.
- Zero Torch: the audit imports only Python stdlib + protocol contract modules; no model/docking dependency is imported.
- No network, mmCIF download, docking, model inference, training, RMSD evaluation, GPU job or vault write was executed.
- Read-only local audit: no network, mmCIF download, docking, model inference, training, RMSD evaluation, GPU job or vault write was performed; locked_v1 does not exist.
- The previous W3 prose note is preserved unedited in W3 evidence as the historical record; this Stage 2.2.2 audit machine-verifies it and refutes its zero-exposure claim for the full non-1801 external pool.
- K=101 and K=96 are read from W3 policy-graph rebuild evidence and contract-bound through classify_lock1_cluster_count_status_v2_1; this audit does not rerun MMseqs2 or rebuild clusters.
- Exposure is decided by case-insensitive PDB-ID membership in the listed frozen artifacts plus raw 4-character token presence in repository JSON evidence; exact overlapping IDs are listed.
- The 87 affected candidates have 0 overlap with training/eval/strict prior_g4/docking metrics, but 7 of their 21 external target PDBs are inside the strict G4-BindingDB pool and 15/87 candidates match those targets; therefore the K=101 eligibility is explicitly policy-dependent and not authorized for sealing.
- CI tests validate committed evidence without requiring local caches under /home/betelgeuze/.betelgeuze/ or /home/betelgeuze/.gemini/; full regeneration tests skip when those caches are absent.

