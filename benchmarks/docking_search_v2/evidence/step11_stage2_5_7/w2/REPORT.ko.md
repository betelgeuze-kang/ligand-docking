# Stage 2.5.7 W2 · M56 원장·판정 규칙·라벨 전수 감사

- 패널 ID: `stage2_5_6_w2_independent_ambiguity_cross_target_v1` / 감사 ID: `stage2_5_7_w2_m56_rule_label_audit_v1`
- 동결 upstream 제출 커밋: `fa609dae888336e0934662c78157ac05c1221c32`
- 동결 사전등록 커밋: `4da9645015788d526658416db2e7c92f1bfa4626`
- upstream `pre_registration.json` SHA-256: `f39f96e3f4d1469cdadef1972dfb40cd3348682799bf554bae1f1b82a15e10c0`
- upstream `sha256_manifest.json` SHA-256: `963a75570c15f68be7b9e17ac58bccea7aa227287c18ed0dd9548e9709765c81`
- 감사 범위: 입력 파일은 읽기 전용이며, 동결된 8쌍/88위치 원장과 판정·게이트·라벨 일치 지표를 재계산하고 변조 반례·이전 자료 재사용·감사 한계를 기록한다.

## 1. 핵심 결과

- **8/8쌍 · 88/88위치 재검산 일치**: `recompute_and_validate`가 8쌍, 88위치, 88개 전체 원장 행, 5개 그룹 행을 동결 TSV와 일치시켰다.
- **동결 입력 무결성**: 커밋된 동결 입력 16/16 검증; 외부 이전 참조 FASTA는 `deferred_external_roles=['frozen_prior_reference_fasta']`로 분리했다.
- **동결 결과 보존**: M56 보고 기준 게이트 통과 6/8, 라벨 일치 4/8을 변경하지 않았다.
- **엄격 지표 동시 보고**: 게이트 통과 6/8 (0.750), 라벨 일치 4/8 (0.500), 게이트 통과∩라벨 일치 4/8 (0.500).
- **변조 반례**: 13/13 탐지 (`ALL_TAMPER_COUNTEREXAMPLES_REJECTED`).

## 2. 8쌍 재검산 결과

| pair | group | PDB pair | expected | observed | gate | label | joint | failure/abstention | outcome |
|---|---|---|---|---|---|---|---|---|---|
| M56_A01 | ambiguous_multi_position | 9OJE--9OHA | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | True | True | True | selected_primary_pass | expected_ambiguity_abstained |
| M56_A02 | ambiguous_multi_position | 33GZ--33HA | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | SUPPORTED_DOMAIN_POCKET_OVERLAP | False | False | False | selected_position_pair_gate_failure | expected_ambiguity_collapsed |
| M56_A03 | ambiguous_multi_position | 30TX--30TY | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | True | True | True | selected_primary_pass | expected_ambiguity_abstained |
| M56_P01 | multiposition_positive_site_matched | 30QJ--30QL | SUPPORTED_DOMAIN_POCKET_OVERLAP | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | True | False | False | selected_primary_pass | positive_abstained_under_success_rule |
| M56_P02 | multiposition_positive_site_matched | 7M93--7M95 | SUPPORTED_DOMAIN_POCKET_OVERLAP | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | True | False | False | selected_primary_pass | positive_abstained_under_success_rule |
| M56_P03 | single_position_positive | 9OD1--9OJ7 | SUPPORTED_DOMAIN_POCKET_OVERLAP | SUPPORTED_DOMAIN_POCKET_OVERLAP | True | True | True | selected_primary_pass | positive_exact_supported |
| M56_N01 | domain_matched_pocket_discordant_negative | 36EO--12FO | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | PARTIAL_DOMAIN_POCKET_OVERLAP | False | False | False | selected_position_pair_gate_failure | negative_pocket_limit_overlap |
| M56_N02 | nonhomolog_negative | 7V3B--21JK | NO_DOMAIN_HIT | NO_DOMAIN_HIT | True | True | True | selected_primary_pass | negative_exact |

게이트 통과와 라벨 일치는 서로 다른 지표다. `multiposition_positive_support` 규칙은 위치 다수결이 SUPPORTED와 UNKNOWN으로 갈릴 때 게이트를 통과시키지만, 사전등록 기대 라벨은 SUPPORTED이므로 P01·P02는 게이트 통과·라벨 불일치로 남는다. 이 감사는 어떤 라벨이나 임계값도 변경하지 않는다.

## 3. 엄격 지표와 그룹별 집계

| group | pairs | gate pass | label match | joint | gate_pass & !label | gate fail | label mismatch |
|---|---|---|---|---|---|---|---|
| ambiguous_multi_position | 3 | 2/3 | 2/3 | 2/3 |  | M56_A02 | M56_A02 |
| domain_matched_pocket_discordant_negative | 1 | 0/1 | 0/1 | 0/1 |  | M56_N01 | M56_N01 |
| multiposition_positive_site_matched | 2 | 2/2 | 0/2 | 0/2 | M56_P01;M56_P02 |  | M56_P01;M56_P02 |
| nonhomolog_negative | 1 | 1/1 | 1/1 | 1/1 |  |  |  |
| single_position_positive | 1 | 1/1 | 1/1 | 1/1 |  |  |  |

위치 수준 라벨은 동결 규칙으로 분류했으며 `primary_pocket_overlap`을 사용했다. `legacy_pocket_overlap`은 별도 보존 필드로만 남긴다.

## 4. P01·P02·A02·N01 위치별 근거 추적

집중 4쌍(34위치)의 각 위치에 대해 접촉 잔기 수, 겹침, 정렬 잔기 비율, CA RMSD, 5 Å 이내 비율, domain 지원 여부와 분류를 원장에서 추적했다. 아래 값은 동결 근거 컬럼과 재계산 분류가 일치함을 확인한 요약이다.

| pair | expected | observed | gate | label | position calls |
|---|---|---|---|---|---|
| M56_P01 | SUPPORTED_DOMAIN_POCKET_OVERLAP | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | True | False | INDETERMINATE_WEAK_DOMAIN_POCKET=3;SUPPORTED_DOMAIN_POCKET_OVERLAP=6 |
| M56_P02 | SUPPORTED_DOMAIN_POCKET_OVERLAP | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | True | False | INDETERMINATE_WEAK_DOMAIN_POCKET=5;SUPPORTED_DOMAIN_POCKET_OVERLAP=3 |
| M56_A02 | UNKNOWN_AMBIGUOUS_LIGAND_POSITION | SUPPORTED_DOMAIN_POCKET_OVERLAP | False | False | SUPPORTED_DOMAIN_POCKET_OVERLAP=16 |
| M56_N01 | DOMAIN_ALIGNED_NO_POCKET_OVERLAP | PARTIAL_DOMAIN_POCKET_OVERLAP | False | False | PARTIAL_DOMAIN_POCKET_OVERLAP=1 |

### M56_P01 (30QJ--30QL, multiposition_positive_site_matched)

- expected=SUPPORTED_DOMAIN_POCKET_OVERLAP; observed=UNKNOWN_AMBIGUOUS_LIGAND_POSITION; gate=True; label_match=False; counts={"INDETERMINATE_WEAK_DOMAIN_POCKET": 3, "SUPPORTED_DOMAIN_POCKET_OVERLAP": 6}
- 결정 근거: `{"expected_primary_call":"SUPPORTED_DOMAIN_POCKET_OVERLAP","failed_domain_threshold_positions":[{"alignment_fraction_resolved":0.981651376146789,"ca_rmsd_angstrom":7.256437990835311,"call":"INDETERMINATE_WEAK_DOMAIN_POCKET","decision_text":"domain_supported=False (domain_supported=False: ca_rmsd=7.256438>4.0; within5=0.361371<0.60); overlap=0.986577 -> INDETERMINATE_WEAK_DOMAIN_POCKET.","failed_checks":["ca_rmsd_le_4_0","fraction_ca_within_5A_ge_0_60"],"fraction_ca_within_5A":0.3613707165109034,"n_resolved_ca_pairs":321,"pair_position_id":"M56_P01:Q1xR3","primary_pocket_overlap":0.9865771812080537},{"alignment_fraction_resolved":0.981651376146789,"ca_rmsd_angstrom":5.957372736622911,"call":"INDETERMINATE_WEAK_DOMAIN_POCKET","decision_text":"domain_supported=False (domain_supported=False: ca_rmsd=5.957373>4.0; within5=0.470405<0.60); overlap=0.979866 -> INDETERMINATE_WEAK_DOMAIN_POCKET.","failed_checks":["ca_rmsd_le_4_0","fraction_ca_within_5A_ge_0_60"],"fraction_ca_within_5A":0.470404984423676,"n_resolved_ca_pairs":321,"pair_position_id":"M56_P01:Q2xR3","primary_pocket_overlap":0.9798657718120806},{"alignment_fraction_resolved":0.981651376146789,"ca_rmsd_angstrom":5.956028974391939,"call":"INDETERMINATE_WEAK_DOMAIN_POCKET","decision_text":"domain_supported=False (domain_supported=False: ca_rmsd=5.956029>4.0; within5=0.482866<0.60); overlap=0.986577 -> INDETERMINATE_WEAK_DOMAIN_POCKET.","failed_checks":["ca_rmsd_le_4_0","fraction_ca_within_5A_ge_0_60"],"fraction_ca_within_5A":0.48286604361370716,"n_resolved_ca_pairs":321,"pair_position_id":"M56_P01:Q3xR3","primary_pocket_overlap":0.9865771812080537}],"gate_pass_recomputed":true,"gate_rule_evaluation":{"conditions":{"all_selected_calls_supported":false,"all_site_combinations_present":true,"at_least_one_supported":true,"pair_status_unknown_ambiguous":true,"selected_for_primary_count_equals_total":true},"expected_primary_call":"SUPPORTED_DOMAIN_POCKET_OVERLAP","observed_primary_label":"UNKNOWN_AMBIGUOUS_LIGAND_POSITION","rule":"multiposition_positive_support"},"label_match_recomputed":false,"observed_primary_label_recomputed":"UNKNOWN_AMBIGUOUS_LIGAND_POSITION","position_call_counts":{"INDETERMINATE_WEAK_DOMAIN_POCKET":3,"SUPPORTED_DOMAIN_POCKET_OVERLAP":6},"strict_joint_success":false,"success_rule_id":"multiposition_positive_support","summary_text":"gate PASS via multiposition_positive_support but label MISMATCH (observed UNKNOWN_AMBIGUOUS_LIGAND_POSITION != expected SUPPORTED_DOMAIN_POCKET_OVERLAP); gate pass is not label agreement."}`

| position | query site | ref site | q contacts | r contacts | both | overlap | aln frac | RMSD | within5A | domain | call |
|---|---|---|---|---|---|---|---|---|---|---|---|
| M56_P01:Q1xR1 | 30QJ\|0\|A\|I\|A1J7D\|406\|\|blank | 30QL\|0\|A\|G\|A1J7E\|404\|\|blank | 15 | 16 | 15 | 0.9799 | 0.994 | 0.122 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_P01:Q1xR2 | 30QJ\|0\|A\|I\|A1J7D\|406\|\|blank | 30QL\|0\|B\|L\|A1J7E\|405\|\|blank | 15 | 16 | 15 | 0.9799 | 0.994 | 0.122 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_P01:Q1xR3 | 30QJ\|0\|A\|I\|A1J7D\|406\|\|blank | 30QL\|0\|C\|Q\|A1J7E\|405\|\|blank | 15 | 16 | 4 | 0.9866 | 0.982 | 7.256 | 0.361 | False | INDETERMINATE_WEAK_DOMAIN_POCKET |
| M56_P01:Q2xR1 | 30QJ\|0\|B\|N\|A1J7D\|405\|\|blank | 30QL\|0\|A\|G\|A1J7E\|404\|\|blank | 15 | 16 | 7 | 0.9799 | 0.991 | 3.089 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_P01:Q2xR2 | 30QJ\|0\|B\|N\|A1J7D\|405\|\|blank | 30QL\|0\|B\|L\|A1J7E\|405\|\|blank | 15 | 16 | 7 | 0.9799 | 0.991 | 3.088 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_P01:Q2xR3 | 30QJ\|0\|B\|N\|A1J7D\|405\|\|blank | 30QL\|0\|C\|Q\|A1J7E\|405\|\|blank | 15 | 16 | 2 | 0.9799 | 0.982 | 5.957 | 0.470 | False | INDETERMINATE_WEAK_DOMAIN_POCKET |
| M56_P01:Q3xR1 | 30QJ\|0\|C\|S\|A1J7D\|405\|\|blank | 30QL\|0\|A\|G\|A1J7E\|404\|\|blank | 15 | 16 | 7 | 0.9799 | 0.991 | 3.105 | 0.997 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_P01:Q3xR2 | 30QJ\|0\|C\|S\|A1J7D\|405\|\|blank | 30QL\|0\|B\|L\|A1J7E\|405\|\|blank | 15 | 16 | 7 | 0.9799 | 0.991 | 3.104 | 0.997 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_P01:Q3xR3 | 30QJ\|0\|C\|S\|A1J7D\|405\|\|blank | 30QL\|0\|C\|Q\|A1J7E\|405\|\|blank | 15 | 16 | 2 | 0.9866 | 0.982 | 5.956 | 0.483 | False | INDETERMINATE_WEAK_DOMAIN_POCKET |

### M56_P02 (7M93--7M95, multiposition_positive_site_matched)

- expected=SUPPORTED_DOMAIN_POCKET_OVERLAP; observed=UNKNOWN_AMBIGUOUS_LIGAND_POSITION; gate=True; label_match=False; counts={"INDETERMINATE_WEAK_DOMAIN_POCKET": 5, "SUPPORTED_DOMAIN_POCKET_OVERLAP": 3}
- 결정 근거: `{"expected_primary_call":"SUPPORTED_DOMAIN_POCKET_OVERLAP","failed_domain_threshold_positions":[{"alignment_fraction_resolved":1.0,"ca_rmsd_angstrom":6.172393128437082,"call":"INDETERMINATE_WEAK_DOMAIN_POCKET","decision_text":"domain_supported=False (domain_supported=False: ca_rmsd=6.172393>4.0; within5=0.225610<0.60); overlap=0.796407 -> INDETERMINATE_WEAK_DOMAIN_POCKET.","failed_checks":["ca_rmsd_le_4_0","fraction_ca_within_5A_ge_0_60"],"fraction_ca_within_5A":0.22560975609756098,"n_resolved_ca_pairs":164,"pair_position_id":"M56_P02:Q1xR2","primary_pocket_overlap":0.7964071856287425},{"alignment_fraction_resolved":1.0,"ca_rmsd_angstrom":5.660016491624324,"call":"INDETERMINATE_WEAK_DOMAIN_POCKET","decision_text":"domain_supported=False (domain_supported=False: ca_rmsd=5.660016>4.0; within5=0.140244<0.60); overlap=0.791411 -> INDETERMINATE_WEAK_DOMAIN_POCKET.","failed_checks":["ca_rmsd_le_4_0","fraction_ca_within_5A_ge_0_60"],"fraction_ca_within_5A":0.1402439024390244,"n_resolved_ca_pairs":164,"pair_position_id":"M56_P02:Q2xR2","primary_pocket_overlap":0.7914110429447853},{"alignment_fraction_resolved":0.9634146341463414,"ca_rmsd_angstrom":5.4256739665013605,"call":"INDETERMINATE_WEAK_DOMAIN_POCKET","decision_text":"domain_supported=False (domain_supported=False: ca_rmsd=5.425674>4.0); overlap=0.779661 -> INDETERMINATE_WEAK_DOMAIN_POCKET.","failed_checks":["ca_rmsd_le_4_0"],"fraction_ca_within_5A":0.6392405063291139,"n_resolved_ca_pairs":158,"pair_position_id":"M56_P02:Q3xR1","primary_pocket_overlap":0.7796610169491526},{"alignment_fraction_resolved":0.9634146341463414,"ca_rmsd_angstrom":8.693761536171266,"call":"INDETERMINATE_WEAK_DOMAIN_POCKET","decision_text":"domain_supported=False (domain_supported=False: ca_rmsd=8.693762>4.0; within5=0.025316<0.60); overlap=0.760736 -> INDETERMINATE_WEAK_DOMAIN_POCKET.","failed_checks":["ca_rmsd_le_4_0","fraction_ca_within_5A_ge_0_60"],"fraction_ca_within_5A":0.02531645569620253,"n_resolved_ca_pairs":158,"pair_position_id":"M56_P02:Q3xR2","primary_pocket_overlap":0.7607361963190185},{"alignment_fraction_resolved":0.9878048780487805,"ca_rmsd_angstrom":7.270782191929659,"call":"INDETERMINATE_WEAK_DOMAIN_POCKET","decision_text":"domain_supported=False (domain_supported=False: ca_rmsd=7.270782>4.0; within5=0.037037<0.60); overlap=0.822086 -> INDETERMINATE_WEAK_DOMAIN_POCKET.","failed_checks":["ca_rmsd_le_4_0","fraction_ca_within_5A_ge_0_60"],"fraction_ca_within_5A":0.037037037037037035,"n_resolved_ca_pairs":162,"pair_position_id":"M56_P02:Q4xR2","primary_pocket_overlap":0.8220858895705522}],"gate_pass_recomputed":true,"gate_rule_evaluation":{"conditions":{"all_selected_calls_supported":false,"all_site_combinations_present":true,"at_least_one_supported":true,"pair_status_unknown_ambiguous":true,"selected_for_primary_count_equals_total":true},"expected_primary_call":"SUPPORTED_DOMAIN_POCKET_OVERLAP","observed_primary_label":"UNKNOWN_AMBIGUOUS_LIGAND_POSITION","rule":"multiposition_positive_support"},"label_match_recomputed":false,"observed_primary_label_recomputed":"UNKNOWN_AMBIGUOUS_LIGAND_POSITION","position_call_counts":{"INDETERMINATE_WEAK_DOMAIN_POCKET":5,"SUPPORTED_DOMAIN_POCKET_OVERLAP":3},"strict_joint_success":false,"success_rule_id":"multiposition_positive_support","summary_text":"gate PASS via multiposition_positive_support but label MISMATCH (observed UNKNOWN_AMBIGUOUS_LIGAND_POSITION != expected SUPPORTED_DOMAIN_POCKET_OVERLAP); gate pass is not label agreement."}`

| position | query site | ref site | q contacts | r contacts | both | overlap | aln frac | RMSD | within5A | domain | call |
|---|---|---|---|---|---|---|---|---|---|---|---|
| M56_P02:Q1xR1 | 7M93\|0\|A\|E\|YT1\|201\|\|blank | 7M95\|0\|A\|C\|ZNC\|201\|\|blank | 18 | 19 | 15 | 0.8079 | 1.000 | 0.679 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_P02:Q1xR2 | 7M93\|0\|A\|E\|YT1\|201\|\|blank | 7M95\|0\|B\|K\|ZNC\|201\|\|blank | 18 | 18 | 5 | 0.7964 | 1.000 | 6.172 | 0.226 | False | INDETERMINATE_WEAK_DOMAIN_POCKET |
| M56_P02:Q2xR1 | 7M93\|0\|B\|L\|YT1\|201\|\|blank | 7M95\|0\|A\|C\|ZNC\|201\|\|blank | 17 | 19 | 3 | 0.7514 | 1.000 | 3.802 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_P02:Q2xR2 | 7M93\|0\|B\|L\|YT1\|201\|\|blank | 7M95\|0\|B\|K\|ZNC\|201\|\|blank | 17 | 18 | 0 | 0.7914 | 1.000 | 5.660 | 0.140 | False | INDETERMINATE_WEAK_DOMAIN_POCKET |
| M56_P02:Q3xR1 | 7M93\|0\|C\|O\|YT1\|201\|\|blank | 7M95\|0\|A\|C\|ZNC\|201\|\|blank | 16 | 19 | 4 | 0.7797 | 0.963 | 5.426 | 0.639 | False | INDETERMINATE_WEAK_DOMAIN_POCKET |
| M56_P02:Q3xR2 | 7M93\|0\|C\|O\|YT1\|201\|\|blank | 7M95\|0\|B\|K\|ZNC\|201\|\|blank | 16 | 18 | 6 | 0.7607 | 0.963 | 8.694 | 0.025 | False | INDETERMINATE_WEAK_DOMAIN_POCKET |
| M56_P02:Q4xR1 | 7M93\|0\|D\|T\|YT1\|201\|\|blank | 7M95\|0\|A\|C\|ZNC\|201\|\|blank | 17 | 19 | 5 | 0.7853 | 0.988 | 3.867 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_P02:Q4xR2 | 7M93\|0\|D\|T\|YT1\|201\|\|blank | 7M95\|0\|B\|K\|ZNC\|201\|\|blank | 17 | 18 | 7 | 0.8221 | 0.988 | 7.271 | 0.037 | False | INDETERMINATE_WEAK_DOMAIN_POCKET |

### M56_A02 (33GZ--33HA, ambiguous_multi_position)

- expected=UNKNOWN_AMBIGUOUS_LIGAND_POSITION; observed=SUPPORTED_DOMAIN_POCKET_OVERLAP; gate=False; label_match=False; counts={"SUPPORTED_DOMAIN_POCKET_OVERLAP": 16}
- 결정 근거: `{"expected_primary_call":"UNKNOWN_AMBIGUOUS_LIGAND_POSITION","failed_domain_threshold_positions":[],"gate_pass_recomputed":false,"gate_rule_evaluation":{"conditions":{"observed_primary_label_equals_expected":false},"expected_primary_call":"UNKNOWN_AMBIGUOUS_LIGAND_POSITION","observed_primary_label":"SUPPORTED_DOMAIN_POCKET_OVERLAP","rule":"exact_expected_call"},"label_match_recomputed":false,"observed_primary_label_recomputed":"SUPPORTED_DOMAIN_POCKET_OVERLAP","position_call_counts":{"SUPPORTED_DOMAIN_POCKET_OVERLAP":16},"strict_joint_success":false,"success_rule_id":"exact_expected_call","summary_text":"gate FAIL and label MISMATCH (observed SUPPORTED_DOMAIN_POCKET_OVERLAP != expected UNKNOWN_AMBIGUOUS_LIGAND_POSITION)."}`

| position | query site | ref site | q contacts | r contacts | both | overlap | aln frac | RMSD | within5A | domain | call |
|---|---|---|---|---|---|---|---|---|---|---|---|
| M56_A02:Q1xR1 | 33GZ\|0\|A\|O\|A1KNR\|1311\|\|blank | 33HA\|0\|A\|P\|A1KNS\|1312\|\|blank | 23 | 23 | 23 | 0.9899 | 1.000 | 0.274 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q1xR2 | 33GZ\|0\|A\|O\|A1KNR\|1311\|\|blank | 33HA\|0\|B\|AA\|A1KNS\|1307\|\|blank | 23 | 23 | 23 | 0.9947 | 1.000 | 0.422 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q1xR3 | 33GZ\|0\|A\|O\|A1KNR\|1311\|\|blank | 33HA\|0\|C\|LA\|A1KNS\|1308\|\|blank | 23 | 23 | 23 | 0.9848 | 1.000 | 0.499 | 0.998 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q1xR4 | 33GZ\|0\|A\|O\|A1KNR\|1311\|\|blank | 33HA\|0\|D\|WA\|A1KNS\|2609\|\|blank | 23 | 22 | 22 | 0.9626 | 1.000 | 0.586 | 0.998 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q2xR1 | 33GZ\|0\|B\|EA\|A1KNR\|1310\|\|blank | 33HA\|0\|A\|P\|A1KNS\|1312\|\|blank | 23 | 23 | 23 | 0.9848 | 1.000 | 0.336 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q2xR2 | 33GZ\|0\|B\|EA\|A1KNR\|1310\|\|blank | 33HA\|0\|B\|AA\|A1KNS\|1307\|\|blank | 23 | 23 | 23 | 0.9947 | 1.000 | 0.299 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q2xR3 | 33GZ\|0\|B\|EA\|A1KNR\|1310\|\|blank | 33HA\|0\|C\|LA\|A1KNS\|1308\|\|blank | 23 | 23 | 23 | 0.9848 | 1.000 | 0.480 | 0.998 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q2xR4 | 33GZ\|0\|B\|EA\|A1KNR\|1310\|\|blank | 33HA\|0\|D\|WA\|A1KNS\|2609\|\|blank | 23 | 22 | 22 | 0.9728 | 1.000 | 0.626 | 0.998 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q3xR1 | 33GZ\|0\|C\|UA\|A1KNR\|2011\|\|blank | 33HA\|0\|A\|P\|A1KNS\|1312\|\|blank | 23 | 23 | 23 | 0.9848 | 1.000 | 0.357 | 0.998 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q3xR2 | 33GZ\|0\|C\|UA\|A1KNR\|2011\|\|blank | 33HA\|0\|B\|AA\|A1KNS\|1307\|\|blank | 23 | 23 | 23 | 0.9893 | 1.000 | 0.411 | 0.998 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q3xR3 | 33GZ\|0\|C\|UA\|A1KNR\|2011\|\|blank | 33HA\|0\|C\|LA\|A1KNS\|1308\|\|blank | 23 | 23 | 23 | 0.9798 | 1.000 | 0.198 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q3xR4 | 33GZ\|0\|C\|UA\|A1KNR\|2011\|\|blank | 33HA\|0\|D\|WA\|A1KNS\|2609\|\|blank | 23 | 22 | 22 | 0.9572 | 1.000 | 0.352 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q4xR1 | 33GZ\|0\|D\|HB\|A1KNR\|1311\|\|blank | 33HA\|0\|A\|P\|A1KNS\|1312\|\|blank | 23 | 23 | 23 | 0.9848 | 0.998 | 0.488 | 0.998 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q4xR2 | 33GZ\|0\|D\|HB\|A1KNR\|1311\|\|blank | 33HA\|0\|B\|AA\|A1KNS\|1307\|\|blank | 23 | 23 | 23 | 0.9947 | 0.998 | 0.595 | 0.998 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q4xR3 | 33GZ\|0\|D\|HB\|A1KNR\|1311\|\|blank | 33HA\|0\|C\|LA\|A1KNS\|1308\|\|blank | 23 | 23 | 23 | 0.9848 | 0.998 | 0.378 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |
| M56_A02:Q4xR4 | 33GZ\|0\|D\|HB\|A1KNR\|1311\|\|blank | 33HA\|0\|D\|WA\|A1KNS\|2609\|\|blank | 23 | 22 | 22 | 0.9728 | 0.998 | 0.212 | 1.000 | True | SUPPORTED_DOMAIN_POCKET_OVERLAP |

### M56_N01 (36EO--12FO, domain_matched_pocket_discordant_negative)

- expected=DOMAIN_ALIGNED_NO_POCKET_OVERLAP; observed=PARTIAL_DOMAIN_POCKET_OVERLAP; gate=False; label_match=False; counts={"PARTIAL_DOMAIN_POCKET_OVERLAP": 1}
- 결정 근거: `{"expected_primary_call":"DOMAIN_ALIGNED_NO_POCKET_OVERLAP","failed_domain_threshold_positions":[],"gate_pass_recomputed":false,"gate_rule_evaluation":{"conditions":{"observed_primary_label_equals_expected":false},"expected_primary_call":"DOMAIN_ALIGNED_NO_POCKET_OVERLAP","observed_primary_label":"PARTIAL_DOMAIN_POCKET_OVERLAP","rule":"exact_expected_call"},"label_match_recomputed":false,"observed_primary_label_recomputed":"PARTIAL_DOMAIN_POCKET_OVERLAP","position_call_counts":{"PARTIAL_DOMAIN_POCKET_OVERLAP":1},"strict_joint_success":false,"success_rule_id":"exact_expected_call","summary_text":"gate FAIL and label MISMATCH (observed PARTIAL_DOMAIN_POCKET_OVERLAP != expected DOMAIN_ALIGNED_NO_POCKET_OVERLAP)."}`

| position | query site | ref site | q contacts | r contacts | both | overlap | aln frac | RMSD | within5A | domain | call |
|---|---|---|---|---|---|---|---|---|---|---|---|
| M56_N01:Q1xR1 | 36EO\|0\|A\|K\|A1DNN\|210\|\|blank | 12FO\|0\|A\|C\|GCP\|302\|\|blank | 25 | 27 | 6 | 0.2342 | 1.000 | 0.620 | 1.000 | True | PARTIAL_DOMAIN_POCKET_OVERLAP |

## 5. 모호성 대조군의 독립성과 한계

- M56 모호성 3쌍(M56_A01, M56_A02, M56_A03)은 서로 다른 구조쌍 3개와 표적군 3개로 구성된다: `30TX--30TY, 33GZ--33HA, 9OHA--9OJE`.
- 3쌍 모두 기대 라벨은 UNKNOWN 기권이다. 실제 gate pass 2/3, label match 2/3, abstention match 2/3이며, M56_A02는 SUPPORTED로 기권에 실패했다.
- 과거 prior17 모호성은 2건, 게이트 통과 0건이고, M55 모호성은 2건으로 모두 `4LUF--4LUH` 한 구조쌍에 집중되어 있었다.
- M56의 독립 구조쌍·표적군 3건은 새 증거이지만 과거 0/2나 M55 17건의 분모·실패를 대체하지 않는다.
- 대체 입력 한계: `{"alternative_control_ccd":"ZNC","alternative_control_inputs_replayed":false,"evidence_digests_checked":false,"mmseqs_regression_checked":false,"reason_for_znc_not_replayed":"ZNC is an organic ligand in this panel, not a divalent zinc ion; the alternative-input rule evidence is not an alternative control input."}`
- 경계 문장: M56 results establish a separate independent panel result, not replacement of prior denominators or failure counts. No claim of exhaustive structural-space coverage, alternative-control-input audit completion, or MMseqs2 regression is made.

## 6. 이전 단계 조건 재사용·참조 교차감사

- ID 겹침 0: 선택 16개 PDB vs 핵심 과거 PDB 합집합 674개(선언 prior17 20, M55 21 등 재구성), 선택 PDB 겹침 `[]`. 별도 prior alt 고유 PDB 2179개(primary 51, replacement 2179; 선언 2179)와의 겹침도 0이다. 후보 풀(선택 전)에서 과거 로컬 CIF와 겹친 `['31XQ', '32CS', '7LML', '7LMW']`는 선택에서 제외됐다.
- 서열 완전 일치 0: 핵심 이전 참조 FASTA 2efa569bd908f328cb7cb595c5cc2d50c48bcc7872ec495236a63aae0e60ab34 4775개 서열 대 선택 16개 사슬의 정확 일치 0건.
- 4,775참조 FASTA의 헤더는 `seq_<sha256>`뿐이라 PDB ID·UniProt·표적군·리간드·문헌 식별키가 없으므로, 이 FASTA에서는 정확 서열 일치만 독립 재검증할 수 있다. ID·리간드·표적군·문헌 축은 별도의 이전 제어 TSV·CIF·사전등록 원장과 라이브 로컬 재계산으로 교차 확인했다.
- 표적군·리간드: 선택 표적 CCD 16개, 과거 제어 표적 리간드 합집합 94개, 겹침 `[]`. 과거 alt 리간드 40개와의 겹침도 없다. 후보 풀의 공유 보조인자 `36EO:MLI`, `7M95:CLR`은 선택 표적 리간드가 아닌 후보 수준 중첩으로 분리 기록했다.
- 문헌 교차키: 선택 문헌 키 33개 대 과거 문헌 키 1652개, 직접 겹침 0. 식별키가 있는 항목만 비교했으므로 키 없는 문헌까지 포함한 완전 서지 동일성은 주장하지 않는다.
- 핵심 감사 플래그: `{"baseline_preserved":true,"id_overlap_zero":true,"ligand_overlap_zero":true,"literature_declared_overlap_zero":true,"sequence_overlap_zero":true,"target_group_declared_overlap_zero":true}`; 기준선 보존: `{"m55_ambiguity_row_count":2,"m55_ambiguity_structural_pairs":["4LUF--4LUH"],"m55_ambiguity_text_matches_m56":true,"m55_failed_pair_ids":["M55_N03","M55_U01"],"m55_pair_result_count":17,"m55_unique_structural_pair_count":13,"old31_gate_failed_pair_ids":["P_02","P_03","N_10","N_15"],"old31_gate_pass_text_matches_m56":true,"old31_pair_result_count":31,"prior17_pair_result_count":17,"prior17_unique_structural_pair_count":16}`.
- 외부 참조 FASTA와 UniProt 캐시의 라이브 재검증은 별도 `local_source_recheck.json`에 기록했다.
- 참조 FASTA 라이브 확인: sha 일치 `True`, 서열 수 4775=4775 일치 `True`, 선택 정확 일치 0건.
- 과거 UniProt GraphQL 캐시(674 PDB) 라이브 확인: 캐시 유래 고유 accession 273개 대 M56 CIF 스캔 선언 274개(일치 `False`). 선택 10개 accession 겹침은 `0`건이다. 이 보조 GraphQL 캐시는 1개 적게 담고 있어 판정 근거로 사용하지 않으며, 아래 CIF 직접 스캔으로 274개 accession을 독립 재계산했다.
- 과거 CIF 메타데이터 직접 재계산: 필수 674 PDB CIF를 스캔해 UniProt accession 274개(선언 274개, 일치 `True`), 문헌 키 1652개(선언 1652개, 일치 `True`; old31/prior17/m55 342/63/90개)을 독립 재계산했다. 선택 표적 accession 겹침 0건, 선택 문헌 키 겹침 0건.

## 7. 변조 반례 검증

동결 입력을 변경하지 않고 메모리 내 재계산 사본만 변조한 13건 모두 탐지됐다(13/13).

| counterexample | detected | expected keyword | observed error |
|---|---|---|---|
| omit_pair_row | True | missing pair row | missing pair row for M56_P01 |
| duplicate_pair_row | True | duplicate pair row | duplicate pair row for M56_P01 |
| omit_position_row | True | missing selected site combination | missing selected site combination for pair M56_P01: query_site_key=30QJ\|0\|A\|I\|A1J7D\|406\|\|blank reference_site_key=30QL\|0\|A\|G\|A1J7E\|404\|\|blank |
| duplicate_position_row | True | duplicate position row | duplicate position row pair_position_id M56_P01:Q1xR1 |
| omit_ledger_row | True | missing ledger row | missing ledger row for pair_position_id M56_P01:Q1xR1 |
| duplicate_ledger_row | True | duplicate ledger row | duplicate ledger row for pair_position_id M56_P01:Q1xR1 |
| p01_abstention_rewritten_as_supported | True | classification mismatch | position M56_P01:Q1xR3 classification mismatch: primary_call='SUPPORTED_DOMAIN_POCKET_OVERLAP' recomputed='INDETERMINATE_WEAK_DOMAIN_POCKET' |
| p01_ledger_label_match_flipped | True | pair_label_match mismatch | ledger row M56_P01:Q1xR1 pair_label_match mismatch: frozen=True recomputed=False |
| a02_gate_pass_flipped | True | gate_pass mismatch | pair M56_A02 gate_pass mismatch: frozen=True recomputed=False |
| p01_domain_flag_flipped | True | domain_structurally_supported mismatch | position M56_P01:Q1xR3 domain_structurally_supported mismatch: frozen=True recomputed=False |
| n01_overlap_band_mutated | True | classification mismatch | position M56_N01:Q1xR1 classification mismatch: primary_call='PARTIAL_DOMAIN_POCKET_OVERLAP' recomputed='DOMAIN_ALIGNED_NO_POCKET_OVERLAP' |
| p01_contact_residue_dropped | True | contact residue | position M56_P01:Q1xR1 query_contact_residues contact residue count mismatch: string=14 count=15 |
| a03_reference_chain_emptied | True | reference_chain | position M56_A03:Q1xR1: reference_chain missing |

## 8. 증적 파일과 재현 CLI

동결 upstream 입력은 수정·재작성하지 않았다. 이 감사의 증적은 다음 파일에 분리 저장되며 `sha256_manifest.json`에 바이트 수와 해시가 기록된다:

- `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/audit_summary.json`
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/recomputed_pair_results.tsv`
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/recomputed_position_ledger.tsv`
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/focus_position_trace.json`
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/strict_metric_summary.json`
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/ambiguity_independence_limits.json`
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/prior_reuse_cross_audit.json`
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/local_source_recheck.json`
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/tamper_counterexamples.json`
- `benchmarks/docking_search_v2/evidence/step11_stage2_5_7/w2/REPORT.ko.md`

```bash
python3 benchmarks/docking_search_v2/step11_stage2_5_7_w2_m56_rule_label_audit.py audit
python3 benchmarks/docking_search_v2/step11_stage2_5_7_w2_m56_rule_label_audit.py verify
python3 -m pytest -q tests/unit/test_step11_stage2_5_7_w2_m56_rule_label_audit.py
```

## 9. 해석 한계와 금지 주장

- 88위치 전체는 동결 원장·사전등록 기대 라벨·동결 규칙 기준으로 재검산됐다. 구조 좌표에서부터 전 위치를 다시 정렬·측정한 독립 재평가는 아니며, 동결된 위치·접촉·겹침·정렬 지표의 일관성 및 분류·게이트 재계산 감사다.
- 새 좌표 선택이나 대체 구조 매핑은 재평가하지 않았다. ZNC를 포함한 대체 입력 감사는 이 감사의 범위 밖이며 한계 파일에 기록한다.
- MMseqs2 정렬 회귀나 전체 구조공간 포괄성 검증은 포함하지 않는다. 게이트 통과 6/8을 라벨 일치 4/8과 혼동하거나, M56 3개 모호성으로 과거 분모를 대체하지 않는다.
- 공식 K=101, G4·G6·R4.1 차단, 봉인 없음, 도킹·추론·재학습 없음. 이 증적은 중앙 수용이나 승인 발행이 아니다.
