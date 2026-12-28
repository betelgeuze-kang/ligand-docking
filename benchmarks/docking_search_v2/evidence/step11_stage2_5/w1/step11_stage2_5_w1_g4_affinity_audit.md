# Step11 Stage 2.5 W1 — G4 Affinity Provenance, 3D Match & Exposure Audit

이 문서는 `benchmarks/docking_search_v2/step11_stage2_5_w1_g4_affinity_audit.py`가 생성한 비봉인(non-sealing) 재현 감사 보고서다. G4는 공식 기준을 충족하지 못해 계속 `BLOCKED`이며, 학습·추론·도킹·봉인·승격을 승인하지 않는다.

| 항목 | 값 |
| --- | --- |
| schema_id | betelgeuze.step11_stage2_5_w1_g4_affinity_audit/1.0.0 |
| stage | STEP11_STAGE2_5_W1_G4_AFFINITY_AUDIT |
| base_commit | e93e1b2a263e342514c62dccf08ebf418db9c873 |
| branch | codex/step11-s25-w1-g4 |
| generated_at_utc | 2026-12-27T13:53:17Z |
| elapsed_sec | 24.047 |
| audit_status | READY_FOR_CENTRAL_REVIEW |
| gate_checks_passed | True |
| G4_STATUS | BLOCKED |
| G4_TIER_A_STRICT_PASS | False |
| STAGE2_TRAINING_AUTHORIZED | False |
| sealed / vault_sealed / locked_v1 | False / False / absent |
| claim_flags | {"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false} |

## 1. 결론 요약

| 지표 | 값 |
| --- | --- |
| 기존 Stage 1.4 공식 Tier-A eval | 2 / 200 (max_tier_a_eval_count=2) |
| 공식 Tier-A eval assay별 (Kd / Ki) | 0 / 2 |
| 독립 재검증 Tier-A eval assay별 (Kd / Ki) | 0 / 2 |
| 공식 최소 eval floor | 200 |
| 최대 assay 부족분 (정원 200 기준) | 198 |
| assay별 부족분 (Kd / Ki) | {"Kd": 200, "Ki": 198} |
| 신규 적격 Tier-A eval group 수 | 0 |
| Tier-A Strict clean group 수 | 3 |
| 전체 clean group 수 (독립 재검증) | 18 |
| 차단 사유 | tier_a_eval_min_n_not_met: max valid Kd/Ki Tier-A independent_eval count=2 < official floor 200; deficit=198 |
| 승격/봉인/학습 허용 | False / False / False |

- Raw BindingDB archive re-scan reproduces all 2,628 Stage 1.4 affinity endpoint records (2,625 numeric Kd/Ki rows; 3 rows contribute both Kd and Ki) with zero field mismatches; 3,247,008 total archive rows and 93,088 BindingDB-curated direct rows were scanned.
- IC50/EC50-only direct rows (3,732) and other non-numeric/censored direct affinity rows (448) were excluded; no IC50/EC50 substitution or censored inequality promotion was performed.
- Strict ligand-contacting-chain 3D audit of all 1,180 confirmed hits plus 1 unconfirmed Stage 1.4 verified hit found 1,165 valid hits; 15 confirmed hits failed because the target sequence match came from a short/non-ligand-contacting entity rather than the ligand-contacting chain (e.g. 1gja/1gjd/1c5y uPA, 1j3i/1j3k, 5gsa/5wuk), and 5 failed ligand heavy-atom/contact checks (including 2v6n/XP1). All 18 baseline clean groups retain valid 3D ligand-contacting chain evidence.
- Independent dedup over the 577 verified records yields 329 kept groups vs 328 baseline; all 328 baseline group IDs are reproduced and the sole extra group is the unconfirmed 2v6n/XP1 record, which fails strict 3D and is not clean.
- Independent leakage-flag recomputation matches all 328 baseline group flags with 0 differences and reproduces the exact same 18 clean group IDs; independent split recomputation matches the baseline projection exactly (9 components, 18 clean groups, Tier-A eval Kd=0/Ki=2).
- Existing Tier-A strict evidence remains 3 clean groups (2 independent_eval groups, both Ki; 0 Kd) and 2/200 evaluation records, max=2, deficit=198 to the 200 floor (Kd deficit 200; Ki deficit 198); newly eligible Tier-A eval groups = 0.
- All clean 18 groups and all 3 Tier-A clean groups have zero overlap with training manifest 4,269 PDBs, canonical eval 900 cases, historical docking/model artifacts, and locked_v1 sealed runs (locked_v1 absent); strict prior_g4 scope membership of G4 source PDBs is definitional self-scope, not historical exposure.
- External non-1801 pools still show non-zero training/eval/historical docking overlaps and strict-scope overlap, preserving the documented P1-08 policy dependency; Stage 2.5 does not alter K=101 vs K=96 owner decision requirement.

## 2. 데이터 출처·라이선스·감사 원본

| 항목 | 값 |
| --- | --- |
| BindingDB archive URL | https://www.bindingdb.org/rwd/bind/downloads/BindingDB_All_202612_tsv.zip |
| 보관 경로 | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/BindingDB_All_202612_tsv.zip |
| release / TSV member | BindingDB_All_202612 / BindingDB_All_202612.tsv |
| archive bytes | 594896669 |
| archive sha256 | 35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c |
| download_meta archive sha256 | 35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c |
| download_meta md5 | e7742cf2bb73e7febe4430f7bc2f2d3e |
| md5 sidecar 일치 | True |
| archive sha256 == download_meta | True |
| 다운로드 시각 (UTC) | 2026-12-26T10:27:36Z |
| catalog HTML sha256 | addc9fa1c1d98fa5d104f88febbfe7abcf5ea382f83d67f83ebc92d6380bbaab |
| catalog HTML 내 CC BY 문자열 | False |
| 총 archive row 수 | 3247008 |
| BindingDB-curated direct row 수 | 93088 |
| 직접 추출 endpoint 수 (Kd / Ki) | {"Kd": 445, "Ki": 2183} |
| 수치 endpoint row 수 | 2625 |
| IC50/EC50-only 제외 row 수 | 3732 |
| 기타 비수치/부등호 제외 row 수 | 448 |
| IC50/EC50 대체 수행 | False |
| 부등호 승격 수행 | False |

### 2.1 Raw source label별 row 수

| Curation/DataSource raw label | rows |
| --- | --- |
| ChEMBL | 1658234 |
| US Patent | 1351383 |
| PubChem | 102553 |
| Curated from the literature by BindingDB | 93088 |
| PDSP Ki | 27715 |
| WIPO | 9953 |
| D3R | 2990 |
| CSAR | 818 |
| Taylor Research Group, UCSD | 274 |

- BindingDB direct source label: `Curated from the literature by BindingDB`
- 라이선스 근거: 
- Attribution: BindingDB (https://www.bindingdb.org), BindingDB_All_202612 downloaded 2026-12-26, CC BY 4.0
- 라이선스 한계: catalog HTML에는 CC BY 문자열이 없어, 라이선스는 동결된 Stage 1 G4/G6 계약 whitelist(`BindingDB_direct = CC BY 4.0`)와 archive source label로 결속했다. Stage 2.5에서 네트워크로 라이선스를 재조회하지 않았다.

### 2.2 전체 입력 provenance (path / sha256)

| key | path | exists | bytes | sha256 |
| --- | --- | --- | --- | --- |
| bindingdb_catalog_html | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/catalog_download.jsp.html | True | 33352 | addc9fa1c1d98fa5d104f88febbfe7abcf5ea382f83d67f83ebc92d6380bbaab |
| bindingdb_download_meta | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/download_meta.json | True | 1615 | 4d8e92fbc869fe6a6090d5d95a732634f37e0988b1a7d66f88313248cb9d6229 |
| bindingdb_md5_sidecar | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/BindingDB_All_202612_tsv.md5 | True | 32 | a52f2439b62494d28ab58b13d73f39701f239554e60093e2f5557c996b49b0f8 |
| bindingdb_raw_archive | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/BindingDB_All_202612_tsv.zip | True | 594896669 | 35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c |
| eval_canonical_cases | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/canonical_r35_rr7_cases.json | True | 4051594 | 3aacd27129819ea58f6c0634223ef0e193b8b7964da38d7be1cf3996402fc4f7 |
| frozen_1801_manifest | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/frozen_population_1801_manifest.json | True | 1670324 | a751eb77d771a46519249684dedb253e3cf51018b27d7e542b3a39bf8718267b |
| lit_ligand_leakage_cache | /home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/lit_ligand_leakage.json | True | 265071 | ce9c32a3df74bc4767ad2378eae4d52b689a80ac51071181c986009c3e759550 |
| mmseqs_full_vs_prior | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/mmseqs_full_vs_prior_qaln_v1/search.m8 | True | 2022320 | 97b33b71e280628cf26bcab11cedc95b12c01f9117b754e80454fd0693fb5f76 |
| mmseqs_self_align | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/mmseqs_full_clean_self_align_qaln_v1/search.m8 | True | 34498 | 329034d330c935738bcc27c3ace436631b47aeb2a5cb905883b0d66c55626dc6 |
| mmseqs_self_components | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/mmseqs_full_clean_self_components_qaln_v1/search.m8 | True | 26307 | 0bcc2733864254cf15dd96342f4f813a53046816f7a00fcd67a983c462883e9d |
| option_a_fasta | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_protocol_v2/option_a/fasta/all_years_prefilter_unique_sequences.fasta | True | 1749907 | d08fcb62acf5c509a429a497c153edf676c09d81fc8407d8d5bd183e8356d4c9 |
| part_b_g4_scope_sets | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/analysis/part_b_g4_scope_sets.json | True | 1851640 | 56518e823b975c0fbad6cb5de73f7aa4a436829f5295c7da8c57aac29658dd3a |
| prior_cohort_sequences_fasta | /home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/prior_cohort_sequences.fasta | True | 1551726 | fcbc887d2ddccb86303c27013ff68509474600958ea8d08371ba180e545b12d1 |
| prior_cohorts | /home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/prior_cohorts.json | True | 913240 | bb8e24c84a2e432563d179722aaeca985e44c0f96a472ae5bc74630ae6022c0c |
| prior_ligand_rdkit | /home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/prior_ligand_rdkit.json | True | 5437575 | c70c25ec7b14180b7b134e1a061f4335d97d04a5720f5dc19cfd4ce52e94a199 |
| protected_full_targets_fasta | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity/analysis/protected_full_targets.fasta | True | 2133911 | 9f6c929fd56ac2968b96f5ba7339c799a07ce6549266872a38b0de46658f88d0 |
| protected_reference_sequences | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/g6_diversity/analysis/protected_reference_sequences.json | True | 2228527 | dc7c5590f38d83a29b99465729b6dce3d8ecbd238f0f21a4e92ee89fcfb1e8c2 |
| stage1_3_legacy_dedup | /home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/candidate_deduped.json | True | 1058785 | 9fd67a861d5a5a2e4dff5d8512e05a1014d5b5cdec5ce1a92af2e276582ac448 |
| stage1_4_audit_evidence | /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_4_w1_g4_full_ccby_audit.json | True | 375884 | 3e049b3c5cbe33a460b2d3ff558730d8cbe6dbd95ff06494d432a3aa64297d82 |
| stage1_4_binding_sites_full | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/candidate_binding_sites_full_ccby.json | True | 233148 | b1297f5b2a00fd1510bc3cfb1cf0ff109f71f1a8f54145f0d943bc8eb29cee45 |
| stage1_4_confirmed_full | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/candidate_mmcif_confirmed_full_ccby.json | True | 1159963 | 22f337351386761cf03c780052e4c5dff6b9bc889b48032d5447fb13c1836077 |
| stage1_4_dedup_full | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/candidate_deduped_full_ccby.json | True | 1160060 | 2e4c8ef19c0031b187cdf34f36f57f390340d16f3c650d4b2f78d7f822431bb1 |
| stage1_4_direct_extract_summary | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/direct_funnel_extract_summary.json | True | 2797 | a1b6f02243941cfa8e34d4ee06b3d4ba037ff89bbd1d5b8a39aaa2028b634657 |
| stage1_4_endpoints_full | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/candidate_endpoints_full_ccby.json | True | 6108418 | ac38126659171ba85a2647a3052be1dd80bb5ef27133a72a553c97c0e23bfaa8 |
| stage1_4_funnel_expanded | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/full_funnel_expanded.json | True | 886798 | 3f63e004f748223051ea38d0d0ecab383a6fac7046f7964104605b77b03d78af |
| stage1_4_raw_scan_summary | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/raw_scan_summary.json | True | 5255 | c112911e0541491ccf2c8146580fcf1af46d85d41be0f19e9e3e4718183ece02 |
| stage1_4_target_sequences_full | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/target_sequences_full_ccby.json | True | 1558497 | cdf3f31b4543a762272ab840b939a2585b5c1a9e30f4af3bbbbb5fb3f9c38110 |
| stage1_4_verified_full | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full/candidate_verified_full_ccby.json | True | 722681 | 798987600c4bc6109bbd4d96156675c471e4d7aba43ad09a0612a6d9cb49934b |
| stage1_g4_g6_contract | /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_g4_g6_contract.json | True | 5354 | 249b3d789d93075ba91353660fc173097c333a3622a5cc3e46968ca19564e87f |
| stage2_2_2_prior_exposure_audit | /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_2_2_w1_exposure_contract_audit.json | True | 350311 | 27fe3b5e9a6b68598dafe9833cbbb767eaa535ff9a95810b885170c76b0ac9b8 |
| stage2_2_w3_leakage_attribution | /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_2_w3_leakage_and_attribution.json | True | 795882 | 4c03f1bac247244d98cdd6ade4186697a59d8aa9146ac271fb23f062c27290e1 |
| train_manifest | /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/train_r3_manifest.json | True | 8573744 | e746a783d1057752640fb6170bc0355f19bf23495dc55c9a41cd83ff2b301219 |
| w2_structural_pb_detail | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w2_structural_pb_1801_detail.json | True | 5918192 | 36fc6c11586f8509097ce6bf56e04f65568b64961aa3c855d6433d49d655de93 |
| w3_global_span_tsv | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_2/w3_leakage/mmseqs/global_span_search.tsv | True | 4131096 | fa0c8c0d2ebd4e32aee398afa3b641a46f71adfca7638c4b8071e9b264083f93 |

## 3. 원본 아카이브 독립 재스캔 및 Stage 1.4 대조

| 항목 | 값 |
| --- | --- |
| rescan mode | verified_cached_rescan |
| total_rows | 3247008 |
| malformed_width_rows | 0 |
| raw_candidate_records | 2628 |
| expected_endpoint_records | 2628 |
| reconciliation_fields_compared |  |
| reconciliation_mismatch_count | 0 |
| reconciliation_all_fields_match | True |
| pdbs_with_3_plus_chains_count |  |
| raw-only provenance nonempty |  |
| RDKit unavailable | False |

## 4. Tier-A Strict 기존 2/200 및 신규 적격·부족분

아래 표는 독립 재검증을 통과한 Tier-A Strict clean group의 raw affinity cell, 단위, 부등호 여부, 조건, DOI/PMID, 3D 리간드-접촉 사슬 증거를 원문 단위로 제시한다. 공식 판정 기준은 Kd/Ki별 독립 eval 200개이며, 기존 2/200은 변경되지 않는다.

| group_id | split | Tier-A eval | record_id | raw row | assay | raw value cell | value_nm | unit | 부등호 | pH raw | temp raw | target name | target len | ligand name | ligand InChIKey (RDKit) | ligand formula | raw PDB IDs | 3D valid PDBs | 3D valid comp IDs | DOI | PMID | 노출 0 | 신규 적격 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| G4GROUP:8272606133aa90d90d7d | train | N | BDB:48497:Ki | 48497 | Ki |  10 | 10.0 | nM | False | 7.5000 | 22.00 C | Disintegrin and metalloproteinase domain-containing protein 17 [215-477,S266A,N452Q] | 263 | 3-{[4-(but-2-yn-1-yloxy)benzene]sulfonyl}propane-1-thiol::CHEMBL402747::thiol-aryl sulfone, 8b | CARKQNSZFCLNKM-UHFFFAOYSA-N | C13H16O3S2 | 3B92 | 3b92 | 440 | 10.1016/j.bmcl.2007.11.014 | 18054488 | Y | N |
| G4GROUP:c1803404626272c0ea89 | independent_eval | Y | BDB:42188:Ki | 42188 | Ki |  2.1 | 2.1 | nM | False | 7.5000 | 4.00 C | Sphingosine 1-phosphate receptor 1 | 382 | CHEMBL366208::[(2S)-2-amino-3-hydroxy-2-[2-(4-octylphenyl)ethyl]propoxy]phosphonic acid::FTY720-phosphate, (S)-2 | LRFKWQGGENFBFO-IBGZPJMESA-N | C19H34NO5P | 7EO2,7YUD,7EW2,7VIF | 7vif | J89 | 10.1016/j.bmc.2004.10.008 | 15598563 | Y | N |
| G4GROUP:cad266a28196c0d70821 | independent_eval | Y | BDB:42196:Ki | 42196 | Ki |  5.9 | 5.9 | nM | False | 7.5000 | 4.00 C | Sphingosine 1-phosphate receptor 3 | 378 | CHEMBL366208::[(2S)-2-amino-3-hydroxy-2-[2-(4-octylphenyl)ethyl]propoxy]phosphonic acid::FTY720-phosphate, (S)-2 | LRFKWQGGENFBFO-IBGZPJMESA-N | C19H34NO5P | 7EO2,7YUD,7EW2,7VIF | 7ew2 | J89 | 10.1016/j.bmc.2004.10.008 | 15598563 | Y | N |

| Tier-A raw provenance check | 값 |
| --- | --- |
| record_count | 3 |
| all_value_matches_raw_cell | True |
| no_inequality_operator_in_raw_cells | True |
| all_source_curated_from_literature_by_bindingdb | True |
| all_ph_valid_tier_a | True |
| all_temp_valid_tier_a | True |
| all_3d_valid_hits | True |
| all_clean_3d_verified | True |

## 5. 독립 3D·중복·누출·분할 재검증

### 5.1 리간드-접촉 사슬 3D 검증

| 항목 | 값 |
| --- | --- |
| verified records (입력) | 577 |
| confirmed records (Stage 1.4) | 576 |
| audited PDBs | 458 |
| hits total | 1185 |
| valid hits | 1165 |
| invalid hits | 20 |
| valid unique PDBs | 448 |
| records with any valid hit | 569 |
| records with all hits invalid | BDB:1073760:Ki, BDB:25521:Ki, BDB:25525:Ki, BDB:25716:Ki, BDB:25718:Ki, BDB:26433:Ki, BDB:33478:Ki, BDB:393707:Kd |
| CIF parse errors | {} |
| reason_counts | {"ligand_instance_heavy_atom_count_or_contact_mismatch": 5, "no_ligand_contacting_chain_sequence_match": 15, "valid": 1165} |
| contact sets 비교 | {"baseline_only_targets": [], "baseline_target_count": 116, "baseline_total_contact_set_entries": 429, "common_target_count": 116, "equal_target_count": 113, "mismatch_count": 3, "mismatches": [{"baseline_only": [], "strict_only": [135], "target_seq_sha256": "5862305c8302b2d7dd9de31f34102a1220d9099d9f6f7b961610ed4337934880"}, {"baseline_only": [], "strict_only": [112, 113, 469, 479], "target_seq_sha256": "b5e7ca71ef5af9ce9e3ffc10eebc77b2bb95d592400670484ee596f06be68e78"}, {"baseline_only": [], "strict_only": [2, 178, 180, 181], "target_seq_sha256": "e6a24c903c1ef211037c64a6835a8a484f48b17be1cae50d6998913f21acf7d4"}], "strict_only_targets": ["422f5a848c7a8657ed4f760e0a90f7d6e281f147823890b5a30d3caa7189fc72", "b670d96ac031d642bcd46a7d3df563138ff90dbe4e385dcc2b475467300706ea"], "strict_target_count": 118, "strict_total_contact_set_entries": 571} |

#### 3D 엄격 기준에서 탈락한 hit 목록 (신규 승격 금지)

| PDB | record_id | comp_id | reason |
| --- | --- | --- | --- |
| 2v6n | BDB:1073760:Ki | XP1 | ligand_instance_heavy_atom_count_or_contact_mismatch |
| 6q3o | BDB:18479:Ki | 4SO | ligand_instance_heavy_atom_count_or_contact_mismatch |
| 6q3o | BDB:18846:Ki | 4SO | ligand_instance_heavy_atom_count_or_contact_mismatch |
| 6q3o | BDB:21915:Ki | 4SO | ligand_instance_heavy_atom_count_or_contact_mismatch |
| 1gja | BDB:25521:Ki | 135 | no_ligand_contacting_chain_sequence_match |
| 1gjd | BDB:25525:Ki | 136 | no_ligand_contacting_chain_sequence_match |
| 1c5w | BDB:25716:Ki | ESI | no_ligand_contacting_chain_sequence_match |
| 1c5x | BDB:25716:Ki | ESI | no_ligand_contacting_chain_sequence_match |
| 1o5b | BDB:25716:Ki | ESI | no_ligand_contacting_chain_sequence_match |
| 1c5y | BDB:25718:Ki | ESP | no_ligand_contacting_chain_sequence_match |
| 1c5w | BDB:26433:Ki | ESI | no_ligand_contacting_chain_sequence_match |
| 1c5x | BDB:26433:Ki | ESI | no_ligand_contacting_chain_sequence_match |
| 1o5b | BDB:26433:Ki | ESI | no_ligand_contacting_chain_sequence_match |
| 1j3k | BDB:33475:Ki | WRA | no_ligand_contacting_chain_sequence_match |
| 1j3i | BDB:33478:Ki | WRA | no_ligand_contacting_chain_sequence_match |
| 1j3k | BDB:33478:Ki | WRA | no_ligand_contacting_chain_sequence_match |
| 1j3i | BDB:33481:Ki | WRA | no_ligand_contacting_chain_sequence_match |
| 5gsa | BDB:393707:Kd | 73K | no_ligand_contacting_chain_sequence_match |
| 5wuk | BDB:393707:Kd | 73K | no_ligand_contacting_chain_sequence_match |
| 3psu | BDB:58200:Ki | LJG | ligand_instance_heavy_atom_count_or_contact_mismatch |

### 5.2 Dedup / leakage / split / LIT 재검증

| 항목 | 값 |
| --- | --- |
| Stage 1.4 baseline groups | 328 |
| 독립 재구성 kept groups | 329 |
| 공유 baseline groups | 328 |
| 독립 conflict groups | 16 |
| extra independent groups | G4GROUP:ef1fe289efc575d3da63 |
| clean group 일치 | True |
| shared group flag diff 수 | 0 |
| 독립 clean group 수 | 18 |
| split 비교 mismatch 수 | 0 |
| split baseline 일치 | True |
| split tier counts | {"Tier-A_Strict": 3, "Tier-B_Relaxed-Conditions": 15} |
| split actual counts | {"calibration": 0, "dev": 3, "independent_eval": 6, "train": 9} |
| split component sizes | 4, 3, 3, 2, 2, 1, 1, 1, 1 |
| split edge counts | {"binding_site": 6, "ligand_ecfp4_tanimoto": 6, "ligand_exact_inchikey": 6, "ligand_exact_smiles": 6, "pdb_id_shared_constraint": 1, "sequence_full_chain": 12} |
| LIT cache validation passed | True |
| LIT candidate unique ligands | 271 |
| LIT exact hit rows | 348 |
| LIT tanimoto hit rows | 484 |
| LIT rows scanned | 1565523 |
| LIT full rescan executed | False |

#### Baseline에 없던 독립 그룹

| group_id | record_ids | tier | assay | ligand IK | strict 3D valid | disposition |
| --- | --- | --- | --- | --- | --- | --- |
| G4GROUP:ef1fe289efc575d3da63 | BDB:1073760:Ki | Tier-B_Relaxed-Conditions | Ki | YDIYEOMDOWUDTJ-UHFFFAOYSA-N | False | REJECTED_STRICT_3D: only Stage 1.4 unconfirmed hit 2v6n/XP1 fails ligand heavy-atom/contact verification |

### 5.3 Prior cohort provenance 재검증

| prior provenance check | 값 |
| --- | --- |
| all_nine_pdb_sha256_match | True |
| union_pdb_count_expected | 5084 |
| union_pdb_count_computed | 5084 |
| union_pdb_count_matches | True |
| ligand_cache_sha256_matches | True |
| prior_fasta_sha256_matches | True |
| prior_fasta_sequence_count | 3454 |
| prior_fasta_count_matches | True |
| prior_rdkit_entry_count | 6695 |
| prior_rdkit_unique_inchikey_count | 5229 |
| prior_ligand_descriptor_missing_for_cohort_ik |  |
| prior_hits_valid_rows | 3369 |

## 6. 학습·평가·도킹·봉인 노출 감사

| 감사 결과 | 값 |
| --- | --- |
| clean 18 fail-closed zero | True |
| Tier-A 3 fail-closed zero | True |
| locked_v1 exists | False |
| vault_sealed | False |
| historical structured PDB union 수 | 5119 |
| training manifest PDB 수 | 4269 |
| eval canonical cases 수 | 900 |
| eval canonical unique PDB 수 | 815 |
| eval cohort별 unique PDB | {"CASF-2016": 285, "CASF-85": 85, "LIT-PCBA": 10, "PB-120": 120, "PB-Unseen-100": 100, "Sealed-R3": 180, "Sealed-R4-Drug": 120} |
| strict prior_g4 scope PDB 수 | 21548 |

| 대상 | set | candidate PDB 수 | training overlap | eval canonical overlap | historical docking overlap | strict prior_g4 scope overlap | locked_v1 overlap | fail_closed | overlap IDs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| g4 | clean_18_all_referenced_pdbs | 27 | 0 | 0 | 0 | 27 | 0 | False | {"eval_canonical_900_unique_pdb": [], "historical_docking_rmsd_models_union": [], "locked_v1_sealed_runs": [], "strict_prior_g4_scope_21548": ["3B92", "3G3E", "3WF0", "3WF4", "4HCY", "4MES", "4MHW", "4N4D", "4POP", "4POV", "5KRD", "6F7G", "6KQI", "7EO2", "7EW2", "7FEE", "7V3Z", "7VIF", "7WV9", "7YFD", "7YUD", "8A4D", "8GUR", "8HOC", "8YN6", "8YNA", "8YUV"], "training_manifest_4269": []} |
| g4 | clean_18_verified_pdbs | 18 | 0 | 0 | 0 | 18 | 0 | False | {"eval_canonical_900_unique_pdb": [], "historical_docking_rmsd_models_union": [], "locked_v1_sealed_runs": [], "strict_prior_g4_scope_21548": ["3B92", "3G3E", "3WF0", "3WF4", "4MES", "4MHW", "4N4D", "4POP", "4POV", "5KRD", "6F7G", "7EW2", "7VIF", "7WV9", "7YFD", "8GUR", "8YN6", "8YUV"], "training_manifest_4269": []} |
| g4 | tier_a_3_all_referenced_pdbs | 5 | 0 | 0 | 0 | 5 | 0 | False | {"eval_canonical_900_unique_pdb": [], "historical_docking_rmsd_models_union": [], "locked_v1_sealed_runs": [], "strict_prior_g4_scope_21548": ["3B92", "7EO2", "7EW2", "7VIF", "7YUD"], "training_manifest_4269": []} |
| g4 | tier_a_3_verified_pdbs | 3 | 0 | 0 | 0 | 3 | 0 | False | {"eval_canonical_900_unique_pdb": [], "historical_docking_rmsd_models_union": [], "locked_v1_sealed_runs": [], "strict_prior_g4_scope_21548": ["3B92", "7EW2", "7VIF"], "training_manifest_4269": []} |
| external | affected_87_external_targets | 21 | 0 | 0 | 0 | 7 | 0 | True | {"eval_canonical_900_unique_pdb": [], "historical_docking_rmsd_models_union": [], "locked_v1_sealed_runs": [], "strict_prior_g4_scope_21548": ["9BQ7", "9BQA", "9D5E", "9D5F", "9D5H", "9D5P", "9KJN"], "training_manifest_4269": []} |
| external | affected_87_pb_pass_candidates | 87 | 0 | 0 | 0 | 0 | 0 | False | {"eval_canonical_900_unique_pdb": [], "historical_docking_rmsd_models_union": [], "locked_v1_sealed_runs": [], "strict_prior_g4_scope_21548": [], "training_manifest_4269": []} |
| external | external_existing772_non1801 | 625 | 4 | 12 | 16 | 46 | 0 | True | {"eval_canonical_900_unique_pdb": ["8VNX", "8VUB", "8VUM", "9BO0", "9BO2", "9FSJ", "9HK5", "9MSV", "9OO9", "9Q9B", "9R25", "9S18"], "historical_docking_rmsd_models_union": ["10QF", "24ZP", "24ZQ", "8VNX", "8VUB", "8VUM", "8ZIO", "9BO0", "9BO2", "9FSJ", "9HK5", "9MSV", "9OO9", "9Q9B", "9R25", "9S18"], "locked_v1_sealed_runs": [], "strict_prior_g4_scope_21548": ["10QF", "24ZP", "24ZQ", "8VNX", "8VQ5", "8VTC", "8VUB", "8VUM", "8ZIO", "9BO0", "9BO1", "9BO2", "9BQA", "9D5E", "9D5F", "9D5H", "9D5P", "9FSJ", "9FWM", "9G14", "9G63", "9HH5", "9HK5", "9IWM", "9IWO", "9KJN", "9KW5", "9LOT", "9LPD", "9MSV", "9OB8", "9OO9", "9PD9", "9Q9B", "9QCH", "9R25", "9S18", "9T2V", "9T3Q", "9VCE", "9VCI", "9VFA", "9X43", "9XUA", "9Y6K", "9Y6L"], "training_manifest_4269": ["10QF", "24ZP", "24ZQ", "8ZIO"]} |
| external | external_non1801_union | 875 | 8 | 16 | 24 | 68 | 0 | True | {"eval_canonical_900_unique_pdb": ["45NZ", "8VNX", "8VUB", "8VUM", "9BO0", "9BO2", "9D04", "9F8H", "9FSJ", "9HK5", "9HYH", "9MSV", "9OO9", "9Q9B", "9R25", "9S18"], "historical_docking_rmsd_models_union": ["10QF", "14CN", "14CP", "14CQ", "24ZP", "24ZQ", "37EU", "45NZ", "8VNX", "8VUB", "8VUM", "8ZIO", "9BO0", "9BO2", "9D04", "9F8H", "9FSJ", "9HK5", "9HYH", "9MSV", "9OO9", "9Q9B", "9R25", "9S18"], "locked_v1_sealed_runs": [], "strict_prior_g4_scope_21548": ["10OO", "10OQ", "10OU", "10QF", "14CN", "14CP", "14CQ", "24ZP", "24ZQ", "37EU", "45NZ", "8S17", "8S88", "8VNX", "8VQ5", "8VTC", "8VUB", "8VUM", "8ZIO", "9BO0", "9BO1", "9BO2", "9BQ7", "9BQA", "9D04", "9D5E", "9D5F", "9D5H", "9D5P", "9F8H", "9FSJ", "9FWM", "9G14", "9G63", "9HH5", "9HK5", "9HYH", "9HZH", "9I1S", "9IWM", "9IWO", "9KJN", "9KW5", "9LOT", "9LPD", "9MSV", "9N06", "9OB8", "9OO9", "9PD9", "9Q9B", "9QCH", "9R25", "9R3H", "9R3M", "9R3O", "9RDF", "9S18", "9SJP", "9T2V", "9T3Q", "9VCE", "9VCI", "9VFA", "9X43", "9XUA", "9Y6K", "9Y6L"], "training_manifest_4269": ["10QF", "14CN", "14CP", "14CQ", "24ZP", "24ZQ", "37EU", "8ZIO"]} |
| external | external_priority313_non1801 | 250 | 4 | 4 | 8 | 22 | 0 | True | {"eval_canonical_900_unique_pdb": ["45NZ", "9D04", "9F8H", "9HYH"], "historical_docking_rmsd_models_union": ["14CN", "14CP", "14CQ", "37EU", "45NZ", "9D04", "9F8H", "9HYH"], "locked_v1_sealed_runs": [], "strict_prior_g4_scope_21548": ["10OO", "10OQ", "10OU", "14CN", "14CP", "14CQ", "37EU", "45NZ", "8S17", "8S88", "9BQ7", "9D04", "9F8H", "9HYH", "9HZH", "9I1S", "9N06", "9R3H", "9R3M", "9R3O", "9RDF", "9SJP"], "training_manifest_4269": ["14CN", "14CP", "14CQ", "37EU"]} |

### 6.1 외부 non-1801 풀 및 P1-08 정책 의존성

| 항목 | 값 |
| --- | --- |
| existing772 전체 / non-1801 | 772 / 625 |
| priority313 전체 / non-1801 | 313 / 250 |
| external non-1801 union | 875 |
| affected PB-passing 87 | 87 |
| affected 87 external targets | 21 |
| strict verbatim Protocol v2 K | 101 |
| non-1801 discovery pool 제외 시 K | 96 |
| 필요 조치 | Explicit owner decision on Protocol v2 §5.1 protected union treatment of unsealed external non-1801 discovery pools (existing772/priority313) is REQUIRED before any Lock-1 sealing; Stage 2.5 does not resolve it. |
| Stage 2.5 영향 | The affected 87 PB-passing candidates and external target PDBs are audited here for exposure; they are not promoted into the G4 affinity eligible set by this audit. |

### 6.2 감사한 모든 로컬 historical 노출 원본

| role | files | existing | files_with_overlap |
| --- | --- | --- | --- |
| eval_canonical_primary | 1 | 1 | 1 |
| historical_docking_r35_eval_or_model | 9 | 9 | 2 |
| historical_docking_r3_eval | 4 | 4 | 1 |
| historical_docking_r3_pool | 4 | 4 | 4 |
| historical_docking_r3_smina | 4 | 4 | 1 |
| historical_docking_r3_summary | 1 | 1 | 0 |
| historical_docking_r4_gate | 24 | 24 | 8 |
| historical_eval_or_docking_metrics_evidence | 29 | 29 | 5 |
| other_repo_evidence | 3 | 3 | 0 |
| stage11_audit_evidence | 40 | 40 | 21 |
| stage11_stage2_4_pb_replay | 4 | 4 | 2 |
| strict_prior_g4_scope_primary | 1 | 1 | 1 |
| training_manifest_primary | 1 | 1 | 1 |

| path | role | exists | bytes | sha256 | row_count | structured IDs | raw tokens | overlap |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/train_r3_manifest.json | training_manifest_primary | True | 8573744 | e746a783d1057752640fb6170bc0355f19bf23495dc55c9a41cd83ff2b301219 | 1 | 4269 | 13521 | True |
| /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/canonical_r35_rr7_cases.json | eval_canonical_primary | True | 4051594 | 3aacd27129819ea58f6c0634223ef0e193b8b7964da38d7be1cf3996402fc4f7 | 1 | 1340 | 1363 | True |
| /home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_5/analysis/part_b_g4_scope_sets.json | strict_prior_g4_scope_primary | True | 1851640 | 56518e823b975c0fbad6cb5de73f7aa4a436829f5295c7da8c57aac29658dd3a | 1 | 21548 | 21593 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/development-evidence.json | historical_eval_or_docking_metrics_evidence | True | 9929 | 57155a0712a6338958702dee231294bc8a5c369f6b59f01d376243312a4d9803 | 1 | 9 | 21 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/development-result.json | historical_eval_or_docking_metrics_evidence | True | 7633847 | 5dfaac7b5d0979053211f2241288287d8a54aadd64faced974c3d0b53c77dd4b | 1 | 9 | 262 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveA_flex_ils_and_streamer.json | historical_eval_or_docking_metrics_evidence | True | 84219 | 761dc6e4b7794e574969bab2fef90f7f387d37a432feefa646b7a67ee61916b9 | 1 | 10 | 25 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveA_lit_pcba_uncapped.json | historical_eval_or_docking_metrics_evidence | True | 15295 | a1ede286b6995664a33392317d51137b045b185340c078104876223a93561267 | 1 | 6 | 30 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveA_metal_proximal_30.json | historical_eval_or_docking_metrics_evidence | True | 67029 | 605d9ac24083a836a72b12ecc22d2ec73566f4a40a58490be209f4a89ce27261 | 1 | 32 | 35 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveA_ops_rocm_ci.json | historical_eval_or_docking_metrics_evidence | True | 74773 | 370448495fbbb64e00a95231576913b2c9cb697cd367f8e9cf9131f3a3179125 | 1 | 0 | 18 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveA_ranking_gap_audit.json | historical_eval_or_docking_metrics_evidence | True | 59128 | b64e2e903e8cb40736732eea8d00a44a9d0c548343c804c81572932b5f11d4e4 | 1 | 50 | 82 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveA_vs_casf2016_baseline.json | historical_eval_or_docking_metrics_evidence | True | 176530 | bd6385c6b01b0bbdcf70b3bc77f32c650dfaf147459e98ed617c82e3f08cd1e0 | 1 | 25 | 37 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveB_api_ci_docker.json | historical_eval_or_docking_metrics_evidence | True | 57688 | 04b78cce14496f9f13736767e4952c79f2470a6a801ef335f1a5224aeb049caa | 1 | 0 | 8 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveB_metal_v2_ab.json | historical_eval_or_docking_metrics_evidence | True | 65622 | 1ed132e44a77ae5dabad5720ea0947c65cc4693bc5121649039a89809df1af93 | 1 | 35 | 37 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveB_native_flex_speed.json | historical_eval_or_docking_metrics_evidence | True | 27858 | 88cbe5326824a21c4471b536372965899257645ae2cd3384ba2f3751e252cb5a | 1 | 2 | 58 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveB_r4_pose_vs_report.json | historical_eval_or_docking_metrics_evidence | True | 87418 | 6c4374a6bdb285b5ad9ed144531206c46bebd23080ceaf6dc257552985d03e0f | 1 | 10 | 130 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveC_checkpoint_v2_contract.json | historical_eval_or_docking_metrics_evidence | True | 6181 | faeed545fc54d6af93d69ec4b083f50bfe05367aa87d644d7ab0e1154922d700 | 1 | 0 | 3 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveC_integrated_phaseA_scorecard.json | historical_eval_or_docking_metrics_evidence | True | 17249 | f7cc089eef97363fc0c10e9cc2c68636a698754d58e5ca45dbc6bc7350fa0757 | 1 | 0 | 12 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveC_w1_data_qualification.json | historical_eval_or_docking_metrics_evidence | True | 145392 | 0f91157c11040b7d412eb9b5308cc65a228d60d704a72d6af572f0375782df0a | 1 | 15 | 4573 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveC_w1_eval_audit.json | historical_eval_or_docking_metrics_evidence | True | 60794 | f3566beee0ae57d95e29e80573941428e4b99cb6d128b74c1763c982bde9fa02 | 1 | 0 | 30 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveC_w2_ci_baseline.json | historical_eval_or_docking_metrics_evidence | True | 10299 | 6d9017f14960351da07ee8478fe841e2d83f9f74a4362b8c15538a6d5b3b7e2b | 1 | 0 | 4 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveC_w2_ops_recovery_ci.json | historical_eval_or_docking_metrics_evidence | True | 19750 | bacf16662c31c9a0d8cc8750b15061323249f8d90b771bb3ff43de2ad7d8398e | 1 | 0 | 4 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step10_waveC_w3_checkpoint_native.json | historical_eval_or_docking_metrics_evidence | True | 9825 | 01436a3659a53b793c21a7d0bb7d9f4fb36cc1c408941571127ad361c202c575 | 1 | 0 | 10 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_1_contract.json | stage11_audit_evidence | True | 28937 | 431a62647869a6e2cbf4bc4cc883c37106296cd14e437047a122246fdd56ef3a | 1 | 0 | 7 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_1_g4_g6_scorecard.json | stage11_audit_evidence | True | 35856 | e8cf677f0b2980081d663d00c7c9f87f535465472ec939a76724e4b8a91cedce | 1 | 1 | 29 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_qualification.json | stage11_audit_evidence | True | 99511 | c6bc75767d029cc95dd982625ec45278e8f7d191562c4bddb6b97127e2b76b52 | 1 | 25 | 186 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_unified_splits_v2.json | stage11_audit_evidence | True | 315489 | afb2d75d5d7216d194c74ad944f164005fda57c416ea8ca2d6693ed67dab1957 | 1 | 79 | 91 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_rr7_audit.json | stage11_audit_evidence | True | 1296198 | 77a5277ebc85a93e6866c9e5b044683d59116a07dfc094938254816852af188b | 1 | 771 | 930 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_1_w2_governance.json | stage11_audit_evidence | True | 26291 | aed53aadc0a88c76cd858282e3c19bc274c0b4c8f7f17e16fff04cdaafb7ab97 | 1 | 1 | 4 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_1_w3_g6_expansion_feasibility.json | stage11_audit_evidence | True | 120607 | 97d5cd2eb1e8e2489f68809234f50b488736bdfefd604c8752c033fe8a56f965 | 1 | 316 | 400 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_1_w3_g6_repro_audit.json | stage11_audit_evidence | True | 82875 | 957bb798c0614bf30d94644983e3ec19484a57d76568133bf9016c5f0b48bfc4 | 1 | 717 | 749 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_2_g4_g6_scorecard.json | stage11_audit_evidence | True | 9775 | f56a86468c7ca5c08ecf41dc90f5f4b31d0f05258227ad41789d355480e41981 | 1 | 0 | 3 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_2_g4_prior_span_reaudit.json | stage11_audit_evidence | True | 1011 | 14ab64b9d2d665093abdfeb0ccdb651a6be708bd6e2e8dcf4cba9abcd0bf1ce7 | 1 | 0 | 1 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_2_g6_orthogonal_lini_audit.json | stage11_audit_evidence | True | 3658 | 1d57306e2860d868effde222fe4262263dd20d1358edf1e50707efa1d4541bca | 1 | 0 | 1 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_3_discovery_summary.json | stage11_audit_evidence | True | 38232 | 1c7e9691989afd9cb9a5c0632436aa13c2ae7a683be397ee6d093e9e0c8401d7 | 1 | 0 | 28 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_3_w1_g4_funnel_audit.json | stage11_audit_evidence | True | 100537 | a53ee875c9356b7e741bc5a81016bcd3bb375937d8655aa4198dc180fc56534a | 1 | 12 | 35 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_3_w2_rr7_chain_dissection.json | stage11_audit_evidence | True | 1025039 | 9c9fd8d9d65405f39f5bf03d119acb20e564371832d927afa00e2c70e5c43bac | 1 | 39 | 59 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_3_w3_g6_313_feasibility.json | stage11_audit_evidence | True | 204772 | 614465e005908362776eb5ea8f08119d9d611f3206735a90f4348965760a1817 | 1 | 437 | 691 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_4_discovery_summary.json | stage11_audit_evidence | True | 42279 | 8bb8c4c033b5d5c24126b5ed75b71c98d474e3a2a2abe9cbe120be97aff3b4e2 | 1 | 17 | 52 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_4_w1_g4_full_ccby_audit.json | stage11_audit_evidence | True | 375884 | 3e049b3c5cbe33a460b2d3ff558730d8cbe6dbd95ff06494d432a3aa64297d82 | 1 | 11727 | 11773 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_4_w2_rr7_full_3d_audit.json | stage11_audit_evidence | True | 1717249 | d5f69e7e47a842cdba656150a187b1bf1e5b3df0654ebd7d9601e4f774abe394 | 1 | 740 | 782 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_4_w3_g6_diversity_audit.json | stage11_audit_evidence | True | 723221 | ac19b830974d33e403624d8f5927fbf8876c2ec05aa2fe2f4e33de2f3162c64a | 1 | 378 | 8253 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_5_r35_overlap_summary.json | stage11_audit_evidence | True | 154372 | f59c9c6e8be21ac776a4ba4dbf3b675bb228003e37559cc7da9a8c77d91b86bf | 1 | 7 | 112 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_5_w1_r35_raw_map.json | stage11_audit_evidence | True | 85261 | 00ce416e38c95987fb327dc3ec0c7ec2d452b60b6215987665f0fbf3ae88ccec | 1 | 319 | 377 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_5_w2_r35_stratification.json | historical_eval_or_docking_metrics_evidence | True | 2036162 | 828349ef4dc1b2096577e143a5235f3ba01e9a65064f7bce08acd23e9f0f6e7d | 1 | 645 | 684 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_5_w3_train_purge_g6_union.json | stage11_audit_evidence | True | 370281 | 7c85fa00d0de7c0f49745b11e0655cdf97095958d2d617199786d4cbc28e6c46 | 1 | 595 | 715 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_g4_g6_contract.json | stage11_audit_evidence | True | 5354 | 249b3d789d93075ba91353660fc173097c333a3622a5cc3e46968ca19564e87f | 1 | 0 | 6 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_g4_g6_scorecard.json | stage11_audit_evidence | True | 11842 | c9dea04356ea460539fc5ccd61c1975a7b7d45ea532a527542c5e9cc086ac6ec | 1 | 0 | 4 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_w1_g4_qualification.json | stage11_audit_evidence | True | 65237 | 43b61f09c62a84036820d1adb3b90421bf753cb736451542f5920397cec310c5 | 1 | 0 | 43 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_w1_g4_splits_manifest.json | stage11_audit_evidence | True | 45403 | bcc12c23c836ab4ef35de197969048504c12ee8a9e59b291e66298b4dfd0aa25 | 1 | 79 | 85 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_w2_governance.json | stage11_audit_evidence | True | 13708 | 4670110ed2f746091346be769e434752a91dad0df2d020fafb9ab610ab946e18 | 1 | 0 | 1 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_w3_g6_sealed_r5_lock1.json | stage11_audit_evidence | True | 14681 | 90343416761db801cf725d28bfdb7e1b0824eaee0fcd6d846e7d4c13d587c82d | 1 | 82 | 101 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_1_option_a.json | stage11_audit_evidence | True | 111824 | 7e15a836a578f81274c5a5f3562974053c5a41d75aa7b732da30373ee954a2e3 | 1 | 0 | 77 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_2_2_w1_exposure_contract_audit.json | stage11_audit_evidence | True | 350311 | 27fe3b5e9a6b68598dafe9833cbbb767eaa535ff9a95810b885170c76b0ac9b8 | 1 | 962 | 999 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_2_2_w2_global_pairwise_audit.json | stage11_audit_evidence | True | 1404675 | f0e17502bd995756d1cc83fd69617ea125ef1039119b6c7a88687a16381bc792 | 1 | 277 | 500 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_2_eligibility_summary.json | stage11_audit_evidence | True | 24709 | 9a827a44bb17d87d75569ee82da04e7da1d0bcc6baa92dc5341a089170c5d222 | 1 | 0 | 12 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_2_w1_population_freeze.json | stage11_audit_evidence | True | 53670 | cebea7df141bdf49ab50efc3c87c4f1b73994325b17e3bd2985a373f33a61131 | 1 | 0 | 1817 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_2_w1_protocol_v2_1_contract.json | stage11_audit_evidence | True | 58332 | e51a4273d185cf09808f13142a5e903a7ce5b96552d0f443c4504e3f034a2dcc | 1 | 0 | 30 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_2_w2_structural_pb_audit.json | stage11_audit_evidence | True | 1186004 | a5f138bdab860cf3ea5218a5e39ecb82eda6bb6e91467a66ef4640d7b37b5bde | 1 | 1801 | 1819 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_2_w3_leakage_and_attribution.json | stage11_audit_evidence | True | 795882 | 4c03f1bac247244d98cdd6ade4186697a59d8aa9146ac271fb23f062c27290e1 | 1 | 1811 | 2142 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_protocol_v2_summary.json | stage11_audit_evidence | True | 6092 | 4b8424b58c79201269161e141dc9cd5dca89c7a42013c31ce72fe3dfe03be453 | 1 | 0 | 19 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_sealed_r5_protocol_v2_contract.json | stage11_audit_evidence | True | 54230 | c4f2dcdaf1b5fbdc0047ee4be624cd62121a7e58667de84307f2cb0384c0ea54 | 1 | 0 | 41 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_w1_protocol_v2_feasibility.json | stage11_audit_evidence | True | 1265108 | ae8a49caf3c2df647e47ba04d605bcbe54fbc0cd72f6bfb0699dd189e405bc01 | 1 | 0 | 1440 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_w3_p4_corpus_audit.json | stage11_audit_evidence | True | 175741 | 422e943d66e5e1b8e5346ed7a19e47088e15247e6cbed3c02114ca486346f6ed | 1 | 87 | 2433 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step8_p1_post_relax_pb_regression.json | other_repo_evidence | True | 14487 | ee62b11666884bb39b844593a6de16f2cb6ad12b089662cc1d3a558dec33c1ee | 1 | 0 | 66 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step9_waveA_cpu_kernel_speedup.json | historical_eval_or_docking_metrics_evidence | True | 1366114 | 5d7bdfed5dc0fe8d79be2a482eeeb4384f47da355d207057e38a9a317b00fd16 | 1 | 11 | 253 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step9_waveA_guided_e16_report.json | historical_eval_or_docking_metrics_evidence | True | 96558 | 2bd50562efe130551474b6afe35a6458a6d6421009e413da742608f5fcfcfa1c | 1 | 0 | 17 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step9_waveA_post_relax_internal.json | historical_eval_or_docking_metrics_evidence | True | 280394 | 03d019192f8d49ceb6ec4dd393f7a60ec5a1b1eea6005a533ea9472f0fa10d61 | 1 | 30 | 34 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step9_waveB_gpu_ils_rocm_report.json | historical_eval_or_docking_metrics_evidence | True | 348940 | afbd4ce0ed09c3736991893f4afede7ddcfd4789b9b6bcff5816b128b3d1d80b | 1 | 37 | 392 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step9_waveB_metal_water_ab.json | historical_eval_or_docking_metrics_evidence | True | 87710 | b3e05205d820ff9354f214e354a0808d60dea1a27a379b03cf0f0c3fcad876fb | 1 | 33 | 70 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step9_waveC_flex_water_ab.json | historical_eval_or_docking_metrics_evidence | True | 225890 | 158c9d28074d5a0994e48d5dc5de32092c12d395738ce828a870ae76713492c2 | 1 | 33 | 100 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step9_waveC_gpu_ils_speedup.json | historical_eval_or_docking_metrics_evidence | True | 150476 | 7939b258a88429a074c66c64c4daa4035723e295ded67044757a7b9648a2215a | 1 | 35 | 208 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/vs_enrichment_report.json | other_repo_evidence | True | 21526 | 5c53104c791f6bd9af71249e42de6c069ddcd938a4e3686925cc688ba87a811b | 1 | 5 | 43 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/wave4_ablation_outcomes.json | historical_eval_or_docking_metrics_evidence | True | 1918719 | 7eba0a77376261a263c3479739cadfa65be4d20c95d2f0acd1bbbc915ac74a97 | 1 | 272 | 275 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/wave4_ablation_report.json | historical_eval_or_docking_metrics_evidence | True | 97518 | 77ca47c273f4a2ee56af1f9934c19a311f313af8b193e6610be20d7bcb8827b1 | 1 | 0 | 22 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/wave4_hip_rocm_report.json | other_repo_evidence | True | 28870 | 727871a15054dcb9618afabd582c319f7d11ed0c95f8d182ac2abfcadc9e5c09 | 1 | 0 | 5 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_4/all_573.tsv | stage11_stage2_4_pb_replay | True | 43543 | e1fe64876f949bbfefa3587b4467bd4a85591da06336ad73818ae73d16fec6e2 | 573 | 573 | 592 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_4/strict_277.tsv | stage11_stage2_4_pb_replay | True | 5808 | 68378ef59cebe74c8d942c31426181c9bade5bf98926dfb0202cef298b98399c | 277 | 277 | 295 | True |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_4/controls.tsv | stage11_stage2_4_pb_replay | True | 46044 | f5a7fe72660cc5949a1d8feb2570eb90e99a8341812a4d99bf7e00764c0b1785 | 307 | 0 | 117 | False |
| /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_4/domain_review_97.tsv | stage11_stage2_4_pb_replay | True | 3115 | 26293d471595d83f667fc3b3f234c6e5f8fec9ff948bb9fe8c05fa8ff6814499 | 97 | 97 | 100 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/docked_r3_w0.jsonl | historical_docking_r3_pool | True | 23320881 | a2656606c2ee17d5d83b3ca16f135eed7662df46cad2f77839a1cc5d38b4d6bc | 1068 | 1068 | 1664 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/docked_r3_w1.jsonl | historical_docking_r3_pool | True | 23375081 | 653ff15b0c5e5610dda92455d593fecd43b6adab10c3248580ac4453c39e40de | 1067 | 1067 | 1635 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/docked_r3_w2.jsonl | historical_docking_r3_pool | True | 23354851 | d3509006857f58e95bc580e7add59e18b14246052577bdf4f9303344f0183cfa | 1067 | 1067 | 1659 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/docked_r3_w3.jsonl | historical_docking_r3_pool | True | 23463297 | d0b06a8163c3dff9bcc87b19afb7180450394812d6316ee678e0061e4f41c637 | 1067 | 1067 | 1664 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_casf85_eval.json | historical_docking_r3_eval | True | 279904 | f423bbfa007486ab685903062f9478deee1ba35c8932f60167d7594502d480bb | 1 | 85 | 86 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_pb_unseen_eval.json | historical_docking_r3_eval | True | 330044 | 84db53f8d7c73c7d5323d1709484e1dbdaeea131b85237f0291d6d24d96b8653 | 1 | 100 | 101 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_posebusters120_eval.json | historical_docking_r3_eval | True | 396356 | 926a62c69d523121741cd72a585a651f8b235f3f6f98c68892af739cd3e5a2a5 | 1 | 120 | 121 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_sealed_r3_eval.json | historical_docking_r3_eval | True | 593352 | e24032e8101a9f80e6547acbc631250396bc6dd8766b4b9762113f013e24fab7 | 1 | 180 | 183 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_casf85_smina.json | historical_docking_r3_smina | True | 29813 | a129e157fb5593567fa038832ec17a9e3e2d58e3a7a6c4ac8151dfb91d393cc3 | 1 | 85 | 87 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_pb_unseen_smina.json | historical_docking_r3_smina | True | 35743 | b535ac7ee6365061248b7c304b18190f4fa04629157b25327c3b458e034219c8 | 1 | 100 | 103 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_posebusters120_smina.json | historical_docking_r3_smina | True | 42541 | b535d985da4747bea8080fb1560977dc094ff434a517d6a179354c7e456ce573 | 1 | 120 | 122 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_sealed_r3_smina.json | historical_docking_r3_smina | True | 62947 | 492335d849e374f92974fa62792681b45950fe25b181d0a5bc9d4d81159fbc93 | 1 | 180 | 183 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/step4_r3_summary.json | historical_docking_r3_summary | True | 47444 | 2c27297addea41a77c229192ddb17fbf341538dba4b4570ca51731105cc95127 | 1 | 0 | 30 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_casf85.json | historical_docking_r35_eval_or_model | True | 111437 | 08f7f438f452843eab0632ea2e4ca25a9e6ba15ec57e715fa811929fbfc134fe | 1 | 85 | 87 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_pb_unseen.json | historical_docking_r35_eval_or_model | True | 131322 | ce2746485fd563317312fdbc9aaf2aa6e6f3e357cfb609ef6d5b66dd61c9c1f8 | 1 | 100 | 102 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_posebusters120.json | historical_docking_r35_eval_or_model | True | 158176 | 852092392d804ea323813a130e7a79e5984754dbac92dfc47126adf9a989a465 | 1 | 120 | 122 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/r35_mc_b0_sealed_r3.json | historical_docking_r35_eval_or_model | True | 241855 | 688186efff03190cc15d8afcfb0d1fe437ec2f345c669e9cb3769527dd6097e1 | 1 | 180 | 184 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/rescorer_r35_mc_b0.json | historical_docking_r35_eval_or_model | True | 837689 | bb8a89bd3c580e795e23b869862bb2840689cc8c84fe98f6eee3dcece4cab8b3 | 1 | 0 | 0 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/unscrambled_casf85.json | historical_docking_r35_eval_or_model | True | 280707 | 4635737e785a5bebbe4d82a14eb6eba9cf893355eb155fad904354245d5a2c58 | 1 | 85 | 87 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/unscrambled_pb_unseen.json | historical_docking_r35_eval_or_model | True | 330770 | 625011f58b4ab1b23404cfe99ca02233f16dacf77c341f57539ba47ed8c3fb23 | 1 | 100 | 102 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/unscrambled_posebusters120.json | historical_docking_r35_eval_or_model | True | 397235 | e3cfdab09a0540fea5ce8d4c95a8185e7a1455957e588e3a10791f99dbfbe06b | 1 | 120 | 122 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r35/unscrambled_sealed_r3.json | historical_docking_r35_eval_or_model | True | 599752 | 8106c6aded17482287ad4630e153af637c1cc661c2e591e00e646dcd3ffe2661 | 1 | 180 | 183 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1_aggregated.json | historical_docking_r4_gate | True | 19767 | 952f73bd0326719bf2751619843ee1c8efd909db786d921c1de5c1783cf8a3af | 1 | 0 | 37 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1a1b_jobs.json | historical_docking_r4_gate | True | 783388 | c2a23d29f4362c88c5d7a958ca8237f3e818f1c067d6d58cb6da915e3d1bcd8d | 1 | 685 | 4057 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1a1b_shard0.json | historical_docking_r4_gate | True | 538727 | afcc67fa7e921b4c6d27fb2ae9d943960d3207742e1952f223bd42c4b9d5d497 | 1 | 229 | 231 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1a1b_shard1.json | historical_docking_r4_gate | True | 536467 | 7ea5ff31893813468ad061ed57538f8d85c823afe387341806fb816dec64e8d6 | 1 | 228 | 230 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1a1b_shard2.json | historical_docking_r4_gate | True | 536788 | 9476425e79aac7ee0c98364bb727b8ee8497d2c8865681c435e4139970e70d9d | 1 | 228 | 230 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1c_bg_eval.invalid_first_attempt.json | historical_docking_r4_gate | True | 21827 | af46c48afa668ecc3ade0694159aa3664b43667f82b1aa232b23aaa4f9eb11f9 | 1 | 120 | 123 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1c_bg_eval.json | historical_docking_r4_gate | True | 338671 | 942d3c2c67b78fe4f3b156cfc3bb4ecb8d2d0d004091110b5ef9a430d91abea6 | 1 | 120 | 124 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1c_smina_eval.json | historical_docking_r4_gate | True | 42383 | 12e69dcafd58feae4f165c98bcf5c5d9967360ee20f904192c129209c25e28ae | 1 | 120 | 123 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/gate1c_summary.json | historical_docking_r4_gate | True | 3015 | de6ddf3860d2dc5dadb6c0e88f2fe5ca0880e39bfaadeecc70434524e68c6fca | 1 | 0 | 41 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/parity_alpha_1gpk.json | historical_docking_r4_gate | True | 19787 | 981462411b6b3d7cb40878ec45fd2b61c3698f43976a8e794b00bbf634b1253e | 1 | 1 | 1 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/parity_alpha_1h23.json | historical_docking_r4_gate | True | 41750 | af303aea550951f2b5e05cd9775a8dae241e314e007048a1d20fba2795a5ead4 | 1 | 1 | 1 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/parity_alpha_3ag9.json | historical_docking_r4_gate | True | 68660 | 5eb9441562fe30c94949fb19da17c14c208833498a9746727c0e456dcf1b1c66 | 1 | 1 | 1 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/parity_new_1gpk.json | historical_docking_r4_gate | True | 19788 | 43a0d6b8aa23ac0d400c662086cf8b456c36307d9a4038daa7e098827e5dddf3 | 1 | 1 | 1 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/parity_new_1h23.json | historical_docking_r4_gate | True | 41750 | 40a269de7cd68c6f3802a514d096be9dd7b0a8c4db25051ab6157ae626fc5db5 | 1 | 1 | 1 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/parity_new_3ag9.json | historical_docking_r4_gate | True | 68660 | 444c7b2361cfd3e02b8fcac6d0792da2663e5070b9b01c0e89ff8516de063100 | 1 | 1 | 1 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/sealed_r4_case_rebuild_audit.json | historical_docking_r4_gate | True | 1087 | 5967da35237cea71e55005ba9c25b5be5576c9189ddfbba65ac943ebd9ee523f | 1 | 0 | 3 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/sealed_r4_drug_build_audit.json | historical_docking_r4_gate | True | 4374 | f3123cfc790c369196a3e7befea1ac4de01925962bd29d6464f1da73b04791c5 | 1 | 120 | 129 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/sealed_r4_drug_manifest.json | historical_docking_r4_gate | True | 440606 | 1c3d0d0aba1d4ee17c22118e53091277b4419e9a43998f2865efa85654d6aab9 | 1 | 120 | 1023 | True |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/smoke_gate1c_manifest.json | historical_docking_r4_gate | True | 1030 | e7ea028100609f8aa33b01d9cf0e5370b81cf464a1b8a5e57ba4d9e7c464cbf8 | 1 | 2 | 10 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/smoke_gate1c_out.json | historical_docking_r4_gate | True | 3413 | ef31bd47cf62262847eb211c47607dd25212bb76ab94c2e162cc3ef3e451160c | 1 | 1 | 4 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/smoke_job.json | historical_docking_r4_gate | True | 984 | 95744614852236f5c0986c59bd688229d47d03310abc0dfacf978036cb2d10c7 | 1 | 1 | 11 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/smoke_out.json | historical_docking_r4_gate | True | 2698 | 9b6ed5f0ba5e4262b73f3d34b1aebf3d38883bdb14f20145aa634abd155c03e5 | 1 | 1 | 2 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/step5_cold_start_results.json | historical_docking_r4_gate | True | 2409 | 4d86e42530381a5fbc21b6c46f0b7ce545ed211064809afccc6cfccdc7ec902d | 1 | 0 | 30 | False |
| /home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r4_gate/step5_parity_final.json | historical_docking_r4_gate | True | 2539 | bdfd7c0080e940404fd5bd158ad7570f22cd83f1f939af60a5b718cb20bba216 | 1 | 0 | 3 | False |

## 7. 보존 파일 및 재현 명령

| 산출물 | path |
| --- | --- |
| main JSON | /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.json |
| main markdown | benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.md |
| Tier-A evidence CSV | /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/tier_a_evidence.csv |
| clean groups CSV | /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/clean_groups_18.csv |
| conflict groups CSV | /home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/conflict_groups_16.csv |

| 대용량 작업 산출물 | path | bytes | sha256 |
| --- | --- | --- | --- |
| bindingdb_raw_rescan_cache | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w1/bindingdb_raw_rescan.json.gz | 1464335 | f5795bde58dcb1aa41e148ad481ae8bd2c9cd85ececbecc24b6a77c77f381318 |
| exposure_scan_full | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w1/stage11_stage2_5_w1_exposure_scan_full.json | 533182 | 9b164f4d3c5691ae036d761e29c2628513f43c1eb786d2de6f1c998f15f0b3ff |
| leakage_flags_full | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w1/stage11_stage2_5_w1_leakage_flags_329groups.json | 133704 | a90b511577f7cde4e5d53086410a6edf0309e5e2f57bbecf18de33385a4e3186 |
| strict_3d_hits_full | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w1/stage11_stage2_5_w1_strict_3d_hits.json | 4066671 | 05b4a6271a23c4e12dc7e520ce015a9fbbbe853138e9d5890759db98f9582c8a |
| tier_a_raw_provenance_full | /home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5/w1/stage11_stage2_5_w1_tier_a_raw_provenance.json | 22001 | 28527a163272990f35067e67c7fa6a8501dc73e4c2f0a56b0f757c6ae1263b7a |

재현: `python3 benchmarks/docking_search_v2/step11_stage2_5_w1_g4_affinity_audit.py` (선택: `--force-rescan`으로 3.25M raw archive row 전체 재스캔, `--max-workers 4`). 큰 산출물은 `~/.betelgeuze/benchmarks/step11_stage2_5/w1/`에만 저장되며 공유 원본은 읽기 전용으로만 사용한다. 커밋 JSON은 2 MiB 미만이다.

## 8. 한계·정책 결정·비승인 선언

- BindingDB license is verified from the frozen Stage 1 G4/G6 contract whitelist and archive source label; the archived catalog HTML did not carry a CC BY text string and no network license retrieval was done in this audit.
- LIT-PCBA leakage cache was validated by SHA-256 provenance, per-file row counts, candidate universe and recomputation of every cached exact/Tanimoto hit (not a full 1.56M-row external re-scan; optional full rescan mode remains available in the audit library).
- Historical docking/eval exposure was scanned from locally available Scratch Stage 4 R3/R3.5/R4 artifacts and repository evidence JSON/TSV files, plus structured PDB identifiers; it does not claim access to remote or unarchived runs.
- The Stage 2.4 PB replay (573 re-evaluated structures) is a structural PB replay, not new affinity outcome data, and is not used to promote G4 affinity counts.
- External non-1801 policy interpretation remains an owner decision; G4 remains BLOCKED and no sealing, training, docking, inference, or promotion is authorized.

**판정:** G4_TIER_A_STRICT는 계속 `BLOCKED`다. 기존 Tier-A 2/200 수치와 부족분 198은 유지되며, 신규 적격 Tier-A eval group은 0개다. 외부 non-1801 풀의 §5.1 정책 해석(K=101 vs K=96)은 소유자 결정이 필요하며, 이 감사는 봉인·학습·추론·도킹·승격을 승인하지 않는다.
