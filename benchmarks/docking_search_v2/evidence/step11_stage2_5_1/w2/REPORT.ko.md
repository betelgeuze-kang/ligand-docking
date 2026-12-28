# Stage 2.5.1 W2 후속 감사 보고서 — 대체 prior 전체 평가, 신규 대조군, P_02/P_03 진단

상태: 사전등록 `pre_registration.json`의 SHA-256 `e64afc52ad014388fc36f6aec3d406e924c11466ddb31c4cdf4d2e8ee4ac98d1`를 검증한 뒤 실행하였다. 기존 Stage 2.5 W2 97건/431인스턴스 및 기존 13쌍 대조군 결과는 **변경하지 않았고** 원본 바이트 SHA-256도 재현·검증하였다.

## 1. 한 줄 결론
- 기존 미해결 210개 hit 인스턴스 중 191개에 대체 prior PDB가 있었고(대체 PDB 2179개, ref×alt 3529쌍, hit×alt 7233쌍), 전수를 엄격 규칙으로 평가하되 표현형 대표 시나리오에서 23/210 hit가 UNRESOLVED를 벗어났다.
- 대표 시나리오 기준 case 호출: SUPPORTED_OVERLAP=7, INDETERMINATE_OVERLAP=10, UNRESOLVED=47, EVALUATED_NO_SUPPORTED_OVERLAP=33, NONCONTACT_CHAIN_ONLY=0 (baseline: SUPPORTED=7, INDETERMINATE=5, UNRESOLVED=53, EVALUATED_NO_SUPPORTED=32).
- 사전등록 신규 대조군 게이트: **FAIL** (8/9쌍 통과; 95% CP [0.5175, 0.9972]). 기존 13쌍은 11/13로 종전과 동일하게 FAIL 상태를 보존했다. 합산 19/22는 설명용이며 사전등록 게이트를 대체하지 않는다.
- 신규 대조군 실패: `N_10` (domain_matched_pocket_discordant_negative): 관측 `WEAK_DOMAIN_NO_POCKET_SUPPORT`, 기대 `DOMAIN_ALIGNED_NO_POCKET_OVERLAP`.
- P_02/P_03는 기존 수치를 정확히 재현했으며, 두 경우 모두 리간드 선택/역할 차이 또는 경계 조건에 대한 진단만 수행하고 기존 호출을 재분류하지 않았다.

## 2. 기준선 보존 및 재현
- 기존 `pocket_hits.tsv`, `pocket_cases.tsv`, `pocket_clusters.tsv`, `pocket_controls.tsv` 전체 행이 정확히 재현되었다: `True`, `True`, `True`, `True`.
- 기준선 hit 인스턴스 431개, case 97개, 영향 primary cluster 53개(전체 소실 49개), 기존 대조군 11/13 통과.
- 기준선 hit 호출 분포: UNRESOLVED_DATA=210, NONCONTACT_CANDIDATE_CHAIN=1, SUPPORTED_DOMAIN_POCKET_OVERLAP=16, PARTIAL_DOMAIN_POCKET_OVERLAP=9, DOMAIN_ALIGNED_NO_POCKET_OVERLAP=38, INDETERMINATE_WEAK_DOMAIN_POCKET=2, WEAK_DOMAIN_NO_POCKET_SUPPORT=155; case 호출 분포: SUPPORTED_OVERLAP=7, INDETERMINATE_OVERLAP=5, UNRESOLVED=53, EVALUATED_NO_SUPPORTED_OVERLAP=32.

## 3. 대체 prior 전체 평가 (엄격 규칙)
- 범위: old unresolved 210hit (chain 사유 198, ligand 사유 12); 대체 PDB가 있는 row 191, 없는 row 19; 대체 PDB 2179개, ref-alt 3529쌍, hit-alt 7233쌍. 구조 파싱/해시 실패는 0건이다.
- 엄격 체인 매핑+리간드 선택 성공 쌍 64/7233; tolerant 매핑 선택 성공 200; tolerant-only ref-alt 쌍 107.
- 대체 쌍의 엄격 호출 분포: UNRESOLVED_DATA=7170, SUPPORTED_DOMAIN_POCKET_OVERLAP=12, PARTIAL_DOMAIN_POCKET_OVERLAP=42, DOMAIN_ALIGNED_NO_POCKET_OVERLAP=1, INDETERMINATE_WEAK_DOMAIN_POCKET=5, WEAK_DOMAIN_NO_POCKET_SUPPORT=3.
- 대체 쌍의 tolerant 호출 분포(민감도 전용): UNRESOLVED_DATA=7034, NONCONTACT_CANDIDATE_CHAIN=1, SUPPORTED_DOMAIN_POCKET_OVERLAP=43, PARTIAL_DOMAIN_POCKET_OVERLAP=76, DOMAIN_ALIGNED_NO_POCKET_OVERLAP=1, INDETERMINATE_WEAK_DOMAIN_POCKET=70, WEAK_DOMAIN_NO_POCKET_SUPPORT=8.
- 보조 리간드 민감도: 50쌍 평가, 호출 변경 20건.
- 대표(selection-success lexicographic first): 기존 UNRESOLVED 중 해소 hit 23/210, 해소 case 6/53; hit 분포 UNRESOLVED_DATA=187, NONCONTACT_CANDIDATE_CHAIN=1, SUPPORTED_DOMAIN_POCKET_OVERLAP=21, PARTIAL_DOMAIN_POCKET_OVERLAP=23, DOMAIN_ALIGNED_NO_POCKET_OVERLAP=38, INDETERMINATE_WEAK_DOMAIN_POCKET=4, WEAK_DOMAIN_NO_POCKET_SUPPORT=157; case 분포 SUPPORTED_OVERLAP=7, INDETERMINATE_OVERLAP=10, UNRESOLVED=47, EVALUATED_NO_SUPPORTED_OVERLAP=33.
- 최선 증거(민감도): 기존 UNRESOLVED 중 해소 hit 23/210, 해소 case 6/53; hit 분포 UNRESOLVED_DATA=187, NONCONTACT_CANDIDATE_CHAIN=1, SUPPORTED_DOMAIN_POCKET_OVERLAP=22, PARTIAL_DOMAIN_POCKET_OVERLAP=22, DOMAIN_ALIGNED_NO_POCKET_OVERLAP=38, INDETERMINATE_WEAK_DOMAIN_POCKET=4, WEAK_DOMAIN_NO_POCKET_SUPPORT=157; case 분포 SUPPORTED_OVERLAP=8, INDETERMINATE_OVERLAP=9, UNRESOLVED=47, EVALUATED_NO_SUPPORTED_OVERLAP=33.
- 최악 증거(민감도): 기존 UNRESOLVED 중 해소 hit 0/210, 해소 case 0/53; hit 분포 UNRESOLVED_DATA=210, NONCONTACT_CANDIDATE_CHAIN=1, SUPPORTED_DOMAIN_POCKET_OVERLAP=16, PARTIAL_DOMAIN_POCKET_OVERLAP=9, DOMAIN_ALIGNED_NO_POCKET_OVERLAP=38, INDETERMINATE_WEAK_DOMAIN_POCKET=2, WEAK_DOMAIN_NO_POCKET_SUPPORT=155; case 분포 SUPPORTED_OVERLAP=7, INDETERMINATE_OVERLAP=5, UNRESOLVED=53, EVALUATED_NO_SUPPORTED_OVERLAP=32.
- tolerant 최선 증거(민감도): 기존 UNRESOLVED 중 해소 hit 68/210, 해소 case 10/53; hit 분포 UNRESOLVED_DATA=142, NONCONTACT_CANDIDATE_CHAIN=2, SUPPORTED_DOMAIN_POCKET_OVERLAP=35, PARTIAL_DOMAIN_POCKET_OVERLAP=22, DOMAIN_ALIGNED_NO_POCKET_OVERLAP=38, INDETERMINATE_WEAK_DOMAIN_POCKET=31, WEAK_DOMAIN_NO_POCKET_SUPPORT=161; case 분포 SUPPORTED_OVERLAP=9, INDETERMINATE_OVERLAP=9, UNRESOLVED=43, NONCONTACT_CHAIN_ONLY=1, EVALUATED_NO_SUPPORTED_OVERLAP=35.
- 기준선 대비 case 호출 변화(대표 시나리오): 6건 (6FKD, 6KGO, 6KGP, 6KGQ, 6KGR, 9O26).
- 클러스터 영향(대표 시나리오): 영향 primary cluster 53개 중 SUPPORTED 포함 4개, UNRESOLVED 포함 27개, resolved-no-supported 17개 (기준선 SUPPORTED 포함 4개).
- 리간드 역할별 엄격 호출 분포는 `followup_summary.json`의 `strict_pair_call_distribution_by_selected_ligand_role`에 기록했다.

## 4. 신규 독립 대조군 (사전등록)
- 신규 9쌍(양성 5, 비상동 음성 2, 도메인 일치 포켓 불일치 음성 2), 통과 8/9.
  - positive_homolog: 5/5 (95% CP [0.4782, 1.0000], 호출 SUPPORTED_DOMAIN_POCKET_OVERLAP=5).
  - nonhomolog_negative: 2/2 (95% CP [0.1581, 1.0000], 호출 NO_DOMAIN_HIT=2).
  - domain_matched_pocket_discordant_negative: 1/2 (95% CP [0.0126, 0.9874], 호출 DOMAIN_ALIGNED_NO_POCKET_OVERLAP=1, WEAK_DOMAIN_NO_POCKET_SUPPORT=1).
- 기존 13쌍 보존: 11/13 (0.5455–0.9808); 합산 설명용 19/22.
- 기존 대조군 실패 보존: `P_02` (positive_homolog): 관측 `PARTIAL_DOMAIN_POCKET_OVERLAP`, 기대 `SUPPORTED_DOMAIN_POCKET_OVERLAP`.
- 기존 대조군 실패 보존: `P_03` (positive_homolog): 관측 `INDETERMINATE_WEAK_DOMAIN_POCKET`, 기대 `SUPPORTED_DOMAIN_POCKET_OVERLAP`.
- 모든 대조군 리간드 위치/역할은 `control_ligand_positions.tsv`에 기록했고, 결합·비결합 행은 `new_control_results.tsv`에 있다.

## 5. P_02 / P_03 진단
- P_02 (4DFR vs 1RX2): 기존 지표 재현 `True`, 기존 관측 호출 `PARTIAL_DOMAIN_POCKET_OVERLAP`. 전체 리간드 조합 2건과 경계 격자 0건(구조적 지지 0건)을 `p02_p03_diagnostics.tsv`/`.json`에 기록했다.
- P_03 (1M17 vs 4HJO): 기존 지표 재현 `True`, 기존 관측 호출 `INDETERMINATE_WEAK_DOMAIN_POCKET`. 전체 리간드 조합 1건과 경계 격자 18건(구조적 지지 6건)을 `p02_p03_diagnostics.tsv`/`.json`에 기록했다.
- 두 진단은 **재분류가 아니라 원인 설명**이며, 기존 대조군 호출과 97건 결과는 바꾸지 않는다.

## 6. 한계와 주장 경계
- 대체 prior 평가는 사전등록된 매핑 계획의 2,179개 대체 PDB ID에 대한 전수 평가이지, 전체 prior 단백질 우주나 모든 대체 결합 방식에 대한 증명이 아니다.
- 리간드가 없는 구조, 체인·리간드 매핑 실패, 좌표 부재는 UNRESOLVED/UNKNOWN으로 남기며 서열 대체나 추정 좌표로 채우지 않는다.
- 신규 대조군은 9쌍의 작은 사전등록 패널이며 95% Clopper–Pearson 구간만 제시한다. 게이트 실패는 재조정 없이 그대로 보고한다.
- 이 후속 감사는 non-sealing 상태를 변경하지 않는다: `locked_v1/` 부재, `vault_sealed=false`, `STAGE2_TRAINING_AUTHORIZED=false`, `G4/G6=BLOCKED`, 모든 claim flag false.

## 7. 재현 명령 및 산출물
- 실행: `python3 benchmarks/docking_search_v2/step11_stage2_5_1_w2_followup.py`
- 사전등록: `benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w2/pre_registration.json` (SHA-256 `e64afc52ad014388fc36f6aec3d406e924c11466ddb31c4cdf4d2e8ee4ac98d1`)
- 산출물: `followup_summary.json`, `alternative_hit_results.tsv`, `alternative_reference_alt_results.tsv`, `updated_hit_calls.tsv`, `updated_case_results.tsv`, `updated_cluster_results.tsv`, `new_control_results.tsv`, `control_ligand_positions.tsv`, `p02_p03_diagnostics.tsv`, `p02_p03_diagnostics.json`, `REPORT.ko.md`.
- 중앙 인계 호환을 위해 사전등록 산출물 `followup_summary.json`과 바이트가 동일한 보충 별칭 `pocket_audit_summary.json`을 추가로 저장했다(사전등록 규칙 변경 없음).
