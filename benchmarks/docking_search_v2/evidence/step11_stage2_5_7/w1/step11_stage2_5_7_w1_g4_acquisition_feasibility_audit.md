# Stage 2.5.7 W1 Task 5 — G4 Sample-Acquisition Feasibility & Final-15 ChEMBL Reconciliation

- Schema: `betelgeuze.stage11_stage2_5_7_w1_g4_acquisition_feasibility_audit/1.0.0`
- Stage/task: `2.5.7` — Task 5: G4 sample-acquisition feasibility decision table; reconcile final 15 ChEMBL groups and distinguish current-contract unexamined routes from contract-change-only routes, separating actual verified increment from unsupported estimates.
- Scope: reading frozen evidence only; no network calls, no downloads, no model training/docking/inference, no contract/license changes.
- G4/G6/R4.1 status: `BLOCKED` / `BLOCKED` / `BLOCKED`; locked_v1 absent; all claim flags false.
- Official measured totals: **Ki 2/200, Kd 0/200** (shortfalls **198** Ki / **200** Kd); actual verified new eligible samples = **0**.

## Executive decision

- The frozen ChEMBL funnel is fully reconciled: **2,064 activities → 406 accepted direct numeric Kd → 37 strict-3D-valid records → 18 dedup groups → 15 kept / 3 conflict-dropped → 0 leakage-clean → 0 contract/license-eligible**.
- All 15 kept groups are ineligible under the current contract: all 15 are **CC BY-SA 3.0 (rejected)** and all 15 have **binding-site identity ≥0.40**; 1 also has ligand exact-SMILES/InChIKey/Tanimoto overlap; 2 have PDB exposure overlap (1LQD, 2BSM). The archived Stage 2.5.1 LIT-PCBA-unknown flag is resolved by the completed Stage 2.5.2 scan (15 ligands / 20 files / 1,565,523 ligands; 0 exact and 0 Tanimoto≥0.85 hits), and is no longer a blocker.
- **Zero unexamined existing-data rows remain** in the frozen snapshot. Current-contract routes that remain (BindingDB prospective new release, dev-only 2 rows after new primary evidence + owner decision, BindingDB conflict resolution after new primary verification) require new data/access and produce **0 counted gain**. Everything else needs an owner **license/protocol/leakage-rule amendment**, which was not performed.
- **Report honestly:** the 198/200 Ki and 200/200 Kd shortfall cannot be closed from the frozen whitelist snapshot. Even hypothetical S2 (all known conflicts + dev rows, ignoring ChEMBL license) reaches only **22/200 Ki and 4/200 Kd** (178/196 short). All S1-S4 and sensitivity figures are **NOT COUNTED**.

## Input evidence verified by SHA-256

- Verified frozen inputs: **19** files; all SHA-256 and byte checks passed.

| Input key | Relative path | Bytes | SHA-256 (prefix) |
|---|---|---:|---|
| `stage25_baseline_json` | `benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.json` | 224262 | `8e2923cee8e20251…` |
| `stage11_g4_g6_contract_json` | `benchmarks/docking_search_v2/evidence/step11_stage1_g4_g6_contract.json` | 5354 | `249b3d789d93075b…` |
| `stage25_1_chembl_json` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_g4_audit.json` | 372399 | `35fc008929bdca90…` |
| `stage25_1_screening_2064_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_activity_screening_2064.csv` | 456644 | `92291bd84043469f…` |
| `stage25_1_screening_406_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_screening_406.csv` | 61764 | `fb6ac47f06665329…` |
| `stage25_1_strict_valid_records_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_strict_valid_records.csv` | 12136 | `b4c7920286434e4c…` |
| `stage25_1_dedup_groups_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_dedup_groups.csv` | 5062 | `fb3e9ff12afaedf9…` |
| `stage25_1_exposure_artifacts_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_exposure_artifacts.csv` | 48554 | `f518f151af6b10dd…` |
| `stage25_2_recovery_json` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/step11_stage2_5_2_w1_g4_recovery_audit.json` | 214440 | `ca62461fb6d06040…` |
| `stage25_3_p0_p1_json` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1/step11_stage2_5_3_w1_p0_p1_audit.json` | 171415 | `2b1c3dc643875cb8…` |
| `stage25_4_source_verification_json` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_4/w1/step11_stage2_5_4_w1_p1_source_verification_audit.json` | 177991 | `497fd96da074ffc1…` |
| `stage25_5_p0_p1_json` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_5/w1/step11_stage2_5_5_w1_p0_p1_followup_audit.json` | 67114 | `52c4e66b90a24c39…` |
| `stage25_6_strategy_json` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/step11_stage2_5_6_w1_g4_sample_acquisition_strategy.json` | 99994 | `da9fd92462976378…` |
| `stage25_6_public_source_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/public_source_verification_and_reacquisition.csv` | 17298 | `289c83918d6cc999…` |
| `stage25_6_exclusion_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/chembl_2064_exclusion_and_disposition.csv` | 3695 | `7f501c972f435c73…` |
| `stage25_6_disposition_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/accepted_406_downstream_disposition.csv` | 1576 | `f5ddfab4279f2eb9…` |
| `stage25_6_candidate_ledger_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/candidate_ledger_reacquisition_summary.csv` | 2980 | `d6b0b90d37552ccb…` |
| `stage25_6_scenarios_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/increment_scenarios_and_stop_criteria.csv` | 5360 | `7da99f333872c4e4…` |
| `stage25_6_access_log_csv` | `benchmarks/docking_search_v2/evidence/step11_stage2_5_6/w1/source_access_verification_log_20261228.csv` | 8316 | `42a1c0d69c514a4d…` |

## 1. Funnel reconciliation (2064 → 406 → 37 → 18 → 15 → 0)

| Step | Description | Count | Expected | Identity check |
|---|---|---:|---:|---|
| F01 | frozen ChEMBL_37 activity screening rows | 2064 | 2064 | screening_2064 CSV row count == 2064 |
| F02 | excluded by strict numeric filter | 1658 | 1658 | 2064 - 406 == 1658; bucket sum == 1658 |
| F02a | excluded_ic50 (IC50/EC50 substitution prohibited) | 660 | 660 | exclusive bucket 4 |
| F02b | excluded_kinetic_rate (kon/koff/kinetics) | 907 | 907 | exclusive bucket 2 |
| F02c | excluded_thermodynamic | 84 | 84 | exclusive bucket 5 |
| F02d | excluded_kd_non_strict_relation | 4 | 4 | exclusive bucket 3 |
| F02e | excluded_uppercase_KD_missing_unit | 3 | 3 | exclusive bucket 6 |
| F03 | accepted direct numeric Kd (= nM) | 406 | 406 | screening_406 rows == 406; pass IDs == screening_2064 pass IDs |
| F04 | strict-3D-valid ChEMBL records | 37 | 37 | screening_406 strict_3d_valid=true IDs == strict_valid_records IDs (37) |
| F05 | strict-3D-invalid ChEMBL records | 369 | 369 | 406 - 37 == 369; invalid partition exclusive |
| F06 | unique dedup groups from 37 valid records | 18 | 18 | 37 record-group memberships -> 18 unique keys; 15 kept + 3 conflict_dropped |
| F07 | kept dedup groups (all leakage/license-ineligible) | 15 | 15 | 18 - 3 == 15; kept IDs == leakage ledger group IDs |
| F08 | conflict groups dropped at log10_nM_std > 0.5 | 3 | 3 | 18 - 15 == 3; statuses conflict_dropped |
| F09 | leakage-clean ChEMBL groups | 0 | 0 | all 15 kept groups flagged; clean_group_ids == [] |
| F10 | contract-license-eligible ChEMBL groups | 0 | 0 | ChEMBL CC BY-SA 3.0 not in frozen whitelist |
| F11 | contract Tier-A-eligible new ChEMBL groups | 0 | 0 | license + leakage blockers remain |

Reconciled identities: `2064 = 406 + 1658`; `1658 = 660 + 907 + 84 + 4 + 3`; `406 = 37 + 369`; `37 valid records → 18 groups → 15 kept + 3 conflict_dropped`; `15 → 0 leakage-clean → 0 contract-eligible`.

LIT-PCBA recheck context: archived unknown flags=15, completed=True, scanned ligands=1,565,523, max Tanimoto=0.7727272727272727, exact/tanimoto≥0.85 hits=0/0.

## 2. Final 15 kept ChEMBL groups (direct ledger reconciliation)

| Group | Target | Ligand InChIKey | n rec | Median nM | PDBs | Current blockers / status |
|---|---|---|---:|---:|---|---|
| `CHEMBL-G4GROUP:1729f9ab7e9e68d1` | CHEMBL3880 Heat shock protein HSP 90-alpha | `GSBFARPNIZUMHA-UHFFFAOYSA-N` | 1 | 901.8 | 6ELN | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:23b80e052d417619` | CHEMBL3880 Heat shock protein HSP 90-alpha | `XBGRZWVCOXMUCW-UHFFFAOYSA-N` | 1 | 4223 | 6EYB | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:26cb0e423242df38` | CHEMBL244 Coagulation factor X | `NVKDOURNRJCKJE-INIZCTEOSA-N` | 2 | 95.46 | 1F0R | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:4a3d6352cf734cde` | CHEMBL3880 Heat shock protein HSP 90-alpha | `YXZVBNOPBJFEOP-UHFFFAOYSA-N` | 2 | 10.41 | 6EYA | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:4c3c45098671e860` | CHEMBL3880 Heat shock protein HSP 90-alpha | `NSUUJCLUFLXEHL-UHFFFAOYSA-N` | 4 | 37.94 | 5J27 | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:5b2215d41d66b1c0` | CHEMBL244 Coagulation factor X | `JSQZLEYFOOSZPU-UHFFFAOYSA-N` | 2 | 52.67 | 1LQD | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40; exposure:pdb_strict_prior_g4_scope_overlap; exposure:pdb_repo_structured_mention |
| `CHEMBL-G4GROUP:5e1516a6be012f51` | CHEMBL3880 Heat shock protein HSP 90-alpha | `CTHMRJYHFQZMQB-UHFFFAOYSA-N` | 3 | 434.1 | 5J82 | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:60123e81d8627b64` | CHEMBL3880 Heat shock protein HSP 90-alpha | `CMOWBCZHKWQARR-UHFFFAOYSA-N` | 3 | 143.2 | 5J64 | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:632369caf84848a7` | CHEMBL3880 Heat shock protein HSP 90-alpha | `XKWFQNKDUUWEFR-UHFFFAOYSA-N` | 1 | 236 | 6ELP | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:b65fd52a5de05dbf` | CHEMBL3880 Heat shock protein HSP 90-alpha | `JXPCDMPJCKNLBY-UHFFFAOYSA-N` | 1 | 3.46 | 2UWD | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:c26ea9bad06667d9` | CHEMBL3880 Heat shock protein HSP 90-alpha | `CPMQCYVAAOTGPW-UHFFFAOYSA-N` | 1 | 1548 | 6EY8 | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:ca07ec868c50847c` | CHEMBL3880 Heat shock protein HSP 90-alpha | `UBRJYXJWUMYXSG-UHFFFAOYSA-N` | 1 | 1239 | 6EY9 | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:cef556cb530b7cf8` | CHEMBL3880 Heat shock protein HSP 90-alpha | `VAHNSEIURMSJCK-UHFFFAOYSA-N` | 4 | 5.86 | 5J86 | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |
| `CHEMBL-G4GROUP:d35449e79249c609` | CHEMBL3880 Heat shock protein HSP 90-alpha | `HUNAOTXNHVALTN-UHFFFAOYSA-N` | 1 | 10.7 | 2BSM | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40; leakage:ligand_ecfp4_tanimoto_ge_0.85_with_prior_cohort; leakage:ligand_exact_canonical_smiles_match_prior_cohort; leakage:ligand_exact_inchikey_match_prior_cohort; exposure:pdb_eval_canonical_overlap; exposure:pdb_historical_scratch_overlap; exposure:pdb_strict_prior_g4_scope_overlap; exposure:pdb_repo_structured_mention |
| `CHEMBL-G4GROUP:e367c9ddc8216d4e` | CHEMBL3880 Heat shock protein HSP 90-alpha | `LRPFOJAUXAMOQR-UHFFFAOYSA-N` | 4 | 13.79 | 5J9X | license:chembl_cc_by_sa_3_0_rejected_by_frozen_contract; leakage:binding_site_sequence_identity_ge_0.40 |

### Blocker / improvement summary

- Final 15: binding-site flagged **15/15**, ligand overlap flagged **1** (`CHEMBL-G4GROUP:d35449e79249c609`, 2BSM), PDB exposure overlap flagged **2** (1LQD, 2BSM), archived LIT-PCBA-unknown **15** resolved to zero hits by Stage 2.5.2.
- License blocker: **15/15** (CC BY-SA 3.0 rejected; frozen contract allows only `BindingDB_direct` CC BY 4.0 and `RCSB_PDB` CC0 1.0).
- Exposure details: [{"group_id":"CHEMBL-G4GROUP:5b2215d41d66b1c0","overlaps":{"repo_evidence_structured_mention_pdbs":["1LQD"],"strict_prior_g4_scope_overlap_pdbs":["1LQD"]}},{"group_id":"CHEMBL-G4GROUP:d35449e79249c609","overlaps":{"eval_canonical_overlap_pdbs":["2BSM"],"historical_scratch_overlap_pdbs":["2BSM"],"repo_evidence_structured_mention_pdbs":["2BSM"],"strict_prior_g4_scope_overlap_pdbs":["2BSM"]}}]
- Improvement conditions within current contract: **none remaining** for these 15 groups; the only resolved condition was the archived LIT-PCBA unknown (0 hits). Binding-site, ligand-overlap, PDB-exposure, and license barriers cannot be repaired by re-analysis or dedup alone.
- Same-target/duplication checks: 13 HSP90-alpha (CHEMBL3880) + 2 factor X (CHEMBL244) groups; no shared ligand or PDB among final 15. Within-final15 duplicate exact key/ligand/PDB counts = 0/0/0. Cross-ledger overlaps: ChEMBL PDB overlap baseline-clean18=0, recovery-clean6=0; exact ligand/assay overlap baseline=[], recovery=[].

### ChEMBL-15 hypothetical condition sensitivity (not contract changes; NOT COUNTED)

| Sensitivity | Assumption | Hypothetical unblocked groups | Hypothetical valid records | Official counted gain |
|---|---|---:|---:|---:|
| `SENS-00_current_contract` | No contract or protocol change; current frozen contract. | 0 | 0 | 0 |
| `SENS-01_license_change_only` | Hypothetical ChEMBL license whitelist change only; leakage rules unchanged. | 0 | 0 | 0 |
| `SENS-02_binding_site_change_only` | Hypothetical binding-site leakage rule change only; license unchanged. | 0 | 0 | 0 |
| `SENS-03_license_plus_binding_site_change` | Hypothetical ChEMBL license + binding-site leakage rule changes; ligand/PDB exposure rules unchanged. | 13 | 28 | 0 |
| `SENS-04_all_listed_leakage_rules_plus_license` | Hypothetical license + all listed leakage/exposure rules relaxed | 15 | 31 | 0 |
| `SENS-05_all_leakage_without_license` | Hypothetical all listed leakage/exposure rules relaxed without license change. | 0 | 0 | 0 |

License-only or binding-site-only changes clear 0 groups; license+binding-site changes clear 13 groups/28 records hypothetically; license+all listed leakage rules clear 15 groups/31 records hypothetically. No rule was changed; all are excluded from official counts and would still leave Kd far below 200.

### ChEMBL 3 conflict-dropped groups (not part of final 15; closed cost ledger)

| Group | Ligand | n | log10 std | Conflicting values (nM) | Reason |
|---|---|---:|---:|---|---|
| `CHEMBL-G4GROUP:0174f4242cf603c7` | `LSNAMSAWSQUHGB-UHFFFAOYSA-N` | 2 | 0.6474 | 26.06, 513.83 | log10_nM_std_gt_0.5 |
| `CHEMBL-G4GROUP:9938f9c58d1cc97b` | `PLXOQMHGHDZMSX-AWEZNQCLSA-N` | 2 | 0.6130 | 83.1, 4.938 | log10_nM_std_gt_0.5 |
| `CHEMBL-G4GROUP:b0258cb9e5eae5c7` | `VXONTEUOQXFJJS-UHFFFAOYSA-N` | 2 | 1.0326 | 265.0, 2.281 | log10_nM_std_gt_0.5 |

BindingDB conflict union supporting S2: baseline 16 + recovery 14 - overlap 11 = 19 groups ({'Kd': 1, 'Ki': 18}). All resolutions require new primary verification and are excluded from official gain.

## 3. Route decision table — current contract vs contract-change required

- Total route rows: **21** (13 archived public source routes from Stage 2.5.6 + 3 task-current routes + 5 contract-change task rows).
- Unexamined existing-data rows remaining under current contract: **0**.
- Current-contract routes requiring new data/access/owner decision (not counted): `PUB-01, CC-01, CC-02, CC-03`.
- Contract-change-only routes: **16** rows; no contract change applied.

| Route | Group | Source | Current possible | Contract change | Requires new data/access | Actual counted Ki/Kd | Decision |
|---|---|---|---|---|---|---|---|
| `PUB-01` | CURRENT_CONTRACT_EXISTING_DATA_EXHAUSTED | BindingDB_direct | true | false | true | 0 / 0 | KEEP_FROZEN_SNAPSHOT_EXHAUSTED; PROSPECTIVE_NEW_RELEASE_NOT_ACQUIRED |
| `PUB-02` | CURRENT_CONTRACT_STRUCTURE_SUPPORT_ONLY | RCSB_PDB | true | false | false | 0 / 0 | KEEP_AS_STRUCTURE_ONLY_REFERENCE |
| `PUB-03` | CONTRACT_CHANGE_REQUIRED | ChEMBL_37 | false | true | false | 0 / 0 | REJECT_UNDER_FROZEN_CONTRACT_AND_EXCLUDE_FROM_GAIN |
| `PUB-04` | CONTRACT_CHANGE_REQUIRED_REFERENCE_ONLY | LIT-PCBA | false | true | false | 0 / 0 | KEEP_AS_LEAKAGE_REFERENCE_ONLY |
| `PUB-05` | CONTRACT_CHANGE_REQUIRED_AUXILIARY_ONLY | PubChem | false | true | false | 0 / 0 | AUXILIARY_ONLY_NO_AFFINITY_GAIN |
| `PUB-06` | CONTRACT_CHANGE_REQUIRED_NOT_WHITELISTED_OR_ACCESS_GATED | Guide_to_Pharmacology_GtoPdb | false | true | false | 0 / 0 | STOP_WITHOUT_OWNER_REGISTRATION_LICENSE_CHANGE; do not register or use credentials |
| `PUB-07` | CONTRACT_CHANGE_REQUIRED_NOT_WHITELISTED_OR_ACCESS_GATED | PDBbind_plus | false | true | false | 0 / 0 | STOP_PAID_SUBSCRIPTION_OUTSIDE_WHITELIST; do not pay/register |
| `PUB-08` | CONTRACT_CHANGE_REQUIRED_NOT_WHITELISTED_OR_ACCESS_GATED | PDBbind_legacy | false | true | false | 0 / 0 | STOP_BLOCKED_403; no retry/bypass |
| `PUB-09` | CONTRACT_CHANGE_REQUIRED_NOT_WHITELISTED_OR_ACCESS_GATED | DrugBank | false | true | false | 0 / 0 | STOP_LOGIN_NONCOMMERCIAL_OUTSIDE_WHITELIST; no credentials |
| `PUB-10` | CONTRACT_CHANGE_REQUIRED_NOT_WHITELISTED_OR_ACCESS_GATED | BioLiP | false | true | false | 0 / 0 | STOP_NONCOMMERCIAL_SECONDARY_AGGREGATOR; no bulk download |
| `PUB-11` | CONTRACT_CHANGE_REQUIRED_NOT_WHITELISTED_OR_ACCESS_GATED | HiQBind | false | true | false | 0 / 0 | STOP_UNREACHABLE_404; do not guess URLs |
| `PUB-12` | CONTRACT_CHANGE_REQUIRED_NOT_WHITELISTED_OR_ACCESS_GATED | PDSP | false | true | false | 0 / 0 | STOP_UNAVAILABLE; revisit only if owner supplies reachable official URL |
| `PUB-13` | CONTRACT_CHANGE_REQUIRED_NOT_WHITELISTED_OR_ACCESS_GATED | Binding_MOAD | false | true | false | 0 / 0 | STOP_UNAVAILABLE; revisit only if owner supplies reachable official URL |
| `CC-01` | CURRENT_CONTRACT_ELIGIBLE_REQUIRES_NEW_PRIMARY_DATA_AND_OWNER_DECISION | BindingDB_direct | true | false | true | 0 / 0 | DO_NOT_PROMOTE_WITHOUT_NEW_PRIMARY_EVIDENCE_AND_OWNER_APPROVAL |
| `CC-02` | CURRENT_CONTRACT_ELIGIBLE_REQUIRES_NEW_PRIMARY_DATA_VERIFICATION | BindingDB_direct | true | false | true | 0 / 0 | STOP_AS_COMPLETION_ROUTE_REQUIRES_PRIMARY_RECORDS_AND_REAUDIT |
| `CC-03` | CURRENT_CONTRACT_ELIGIBLE_PROSPECTIVE_FUTURE_DATA_NOT_ACQUIRED | BindingDB_direct | true | false | true | 0 / 0 | OWNER_DECISION_REQUIRED_ON_FUTURE_BOUNDED_ACQUISITION_AND_BUDGET |
| `CR-01` | CONTRACT_CHANGE_REQUIRED | ChEMBL_37 | false | true | false | 0 / 0 | REJECT_UNDER_CURRENT_CONTRACT; OWNER_MUST_DECIDE_ANY_LICENSE/PROTOCOL_AMENDMENT |
| `CR-02` | CONTRACT_CHANGE_REQUIRED | ChEMBL_37 | false | true | true | 0 / 0 | KEEP_DROPPED_CONFLICT; DO_NOT_PROMOTE |
| `CR-03` | CONTRACT_CHANGE_REQUIRED_PROHIBITED_ENDPOINT_CONVERSION | ChEMBL_37 | false | true | true | 0 / 0 | REJECT_ENDPOINT_SUBSTITUTION; STOP_UNDER_FROZEN_CONTRACT |
| `CR-04` | CONTRACT_CHANGE_REQUIRED_NEW_LICENSED_SOURCES | multiple_outside_whitelist | false | true | true | 0 / 0 | OWNER_LICENSE/PROTOCOL_DECISION_BEFORE_ANY_BOUNDED_PILOT |
| `CR-05` | CONTRACT_CHANGE_REQUIRED_PROTOCOL_RELAXATION_PROHIBITED | policy_change | false | true | false | 0 / 0 | NOT_AUTHORIZED_AND_NOT_PERFORMED |

Route notes (key W1-only distinction):
- `BindingDB_direct`/`RCSB_PDB` are frozen-whitelist sources: snapshot audited/exhausted (BindingDB) or structure-only (RCSB); **prospective BindingDB release** (`CC-03`) or **new primary evidence** (`CC-01`, `CC-02`) requires data/access not available in the frozen snapshot, yields 0 counted increase, and needs owner decision.
- ChEMBL 15 groups (`CR-01`) and ChEMBL conflicts/1,658 excluded (`CR-02`/`CR-03`) require contract-license and/or leakage/protocol change; nothing was relaxed. Outside-whitelist sources (`CR-04`, `PUB-06`..`PUB-13`) remain registration/subscription/license-gated or unavailable.
- `CR-05`: no leakage threshold, endpoint filter, dedup rule, or dev-row promotion rule was relaxed.

## 4. Scenario table — actual vs hypothetical and shortfall accounting

| Scenario | Classification | Counted? | Added formal Ki/Kd (counted) | Hypothetical unblocked (groups/records) | Official Ki/200, Kd/200 | Shortfall Ki/Kd |
|---|---|---|---|---|---|---|
| `S0_actual_verified_2026_12_28` | MEASURED_ACTUAL | true | 0/0 | 0/0 | 2/0 | 198/200 |
| `S1_hypothetical_promote_two_dev_only_rows` | HYPOTHETICAL_NOT_COUNTED | false | 0/0 | 2/2 | 2/0 | 198/200 |
| `S2_hypothetical_resolve_all_known_conflicts_and_dev_rows` | HYPOTHETICAL_NOT_COUNTED | false | 0/0 | 24/not_applicable_upper_bound_20Ki_4Kd | 2/0 | 198/200 |
| `S3_hypothetical_reacquire_chembl_excluded_1658_under_contract_change` | HYPOTHETICAL_NOT_COUNTED | false | 0/0 | not_applicable/not_applicable | 2/0 | 198/200 |
| `S4_hypothetical_license_gtopdb_pdbbindplus_or_noncommercial_sources` | HYPOTHETICAL_NOT_COUNTED | false | 0/0 | unknown_no_data_acquired/unknown_no_data_acquired | 2/0 | 198/200 |
| `SENS-01_license_change_only` | HYPOTHETICAL_CONDITION_SENSITIVITY_NOT_COUNTED | false | 0/0 | 0/0 | 2/0 | 198/200 |
| `SENS-02_binding_site_change_only` | HYPOTHETICAL_CONDITION_SENSITIVITY_NOT_COUNTED | false | 0/0 | 0/0 | 2/0 | 198/200 |
| `SENS-03_license_plus_binding_site_change` | HYPOTHETICAL_CONDITION_SENSITIVITY_NOT_COUNTED | false | 0/0 | 13/28 | 2/0 | 198/200 |
| `SENS-04_all_listed_leakage_rules_plus_license` | HYPOTHETICAL_CONDITION_SENSITIVITY_NOT_COUNTED | false | 0/0 | 15/31 | 2/0 | 198/200 |
| `SENS-05_all_leakage_without_license` | HYPOTHETICAL_CONDITION_SENSITIVITY_NOT_COUNTED | false | 0/0 | 0/0 | 2/0 | 198/200 |

- **Measured actual S0 only is counted**: 0/0 new → official 2/200 Ki, 0/200 Kd, shortfall 198/200.
- **S1** (+2 Ki max) → 4/200 Ki, 0/200 Kd (196/200 short) **if** unresolved stereo/labels were proven and owner promoted both DEV_ONLY rows; not counted.
- **S2** (+20 Ki/+4 Kd max) → 22/200 Ki, 4/200 Kd (178/196 short) even if all BindingDB/ChEMBL conflicts resolve and ChEMBL license is ignored; not counted.
- **S3** (1,658 excluded) and **S4** (new licensed sources) are unquantified/unknown and not counted; no IC50/kinetics/thermodynamics substitution or unverified estimates are allowed.
- **Sensitivity**: all condition-change rows are hypothetical and preserve official Ki 2/200, Kd 0/200; even the all-leakage+license maximum 15 groups would be only 15 Kd at most (185 short of 200) and requires contract amendment.

## 5. Guardrails, limitations, and unresolved owner decisions

- Zero-torch/zero-network generation: only stdlib parsing of pinned local evidence; no model inference, docking, RMSD, training, GPU, vault sealing, or new public source access in this task.
- Locked vault `~/.betelgeuze/sealed_r5_vault/locked_v1` observed absent: true; no sealed evaluation exposure.
- Claim flags: {"calibrated":false,"claim_safe":false,"product_qualified":false,"scientific_validity_green":false,"scientifically_validated":false}.
- Opening decision item: current frozen license whitelist (`BindingDB_direct` CC BY 4.0 + `RCSB_PDB` CC0 1.0) cannot close the G4 floor. Owner must decide whether to (a) keep contract and accept G4 blocked, (b) authorize a bounded prospective BindingDB acquisition/primary-data effort, or (c) amend license/protocol rules for ChEMBL/outside sources; no amendment or promotion is performed here.
- Distinction: ChEMBL screening CSV has 46 distinct assay IDs vs frozen 48 raw assays; 2,064 rows are the frozen denominator and the distinction is preserved.
- Output JSON self-hash is not embedded; all CSV/MD hashes are in `output_files_sha256` in the JSON (and MD is generated before JSON manifest finalization).
