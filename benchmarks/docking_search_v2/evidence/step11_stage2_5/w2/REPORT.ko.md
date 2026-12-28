# Stage 2.5 W2 — 97개 경계 사례 독립 도메인·포켓 감사 보고서

- schema: `betelgeuze.step11_stage2_5_w2_pocket_audit_summary/1.0.0`
- 실행 상태: `COMPLETE`
- 비봉인 감사: `true` (학습·봉인·도킹·추론·네트워크 변경 없음)
- pre-registration SHA-256: `1bb2522cb31b19c8dfcb88a3fd22c00af16019f645a9003442cd77d4418b1824`
- amendment 1 SHA-256: `b42f5be169ae4392926aa78bcdc0847c89869f9c129de7b34b664250eb597c53`
- protocol v2.2 SHA-256: `2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3`
- summary SHA-256: `e808be561bbc96f6391fa0c36a3f002cde679fdc8d51523ff98d2437ffc813f6`

## 1. 범위와 정직한 주장 경계

이 감사는 Stage 2.4 `domain_review_97.tsv`의 97개 경계 PDB 구조를 대상으로 한다. 이는 573개 전체 재생 사례나 전체 all-pairs 글로벌 상동성 완전성 주장이 아니며, frozen W3 `global_span_search.tsv`의 312개 `domain30` hit row(65 unique query hash, 266 reference sequence) 밖의 참조 서열을 새로 탐색하지 않았다. 97개는 모집단 무작위 표본이 아니므로 전역 FDR을 추정하지 않는다.

각 사례는 사전등록된 실제 좌표 기반 규칙으로 평가했다: 후보(CIF)와 prior(CIF) 양쪽에서 실제 리간드/체인을 식별하고, a) 정렬 도메인 구조 지지(`Kabsch`, 40개 이상 resolved CA, alignment fraction>=0.50, CA RMSD<=4.0 A, 5 A 내 비율>=0.60), b) 5 A 접촉 잔기 지표, c) 3.0 A 포켓 중첩(`min(q->r, r->q)` heavy-atom fraction; >=0.50 supported, 0.20-<0.50 partial)을 서로 분리해 보고한다. 충분한 실제 증거가 없으면 `UNRESOLVED_DATA`/`UNKNOWN`으로 남기며 서열 대체나 좌표 추론으로 채우지 않았다.

명시적 claim labels:
- `conditional_on_frozen_W3_domain30_hits`
- `conditional_on_preregistered_actual_coordinate_structural_pocket_rules`
- `not_all_pairs_global_pairwise_search_completeness`
- `not_biological_nonhomology_certification`
- `not_denominator_wide_fdr_or_docking_prediction`
- `research_audit_only_non_sealing_stage2_training_unauthorized`

## 2. 데이터·검증 불변량

- review cases: 97 (expected 97)
- frozen domain30 hit rows: 312 (expected 312)
- unique query hashes: 65 (expected 65)
- unique reference sequences: 266 (expected 266)
- reference target universe: 4775 (expected 4775)
- affected primary clusters: 53 (expected 53)
- primary clusters losing all members: 49 (expected 49)
- case×owned-query hit instances: 431 (expected 431); frozen row coverage 312/312; cases covered 97/97
- MMseqs2 binary: `/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs` (SHA-256 `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`, threads=2)
- MMseqs2 rerun: query_count=65, target_count=266, frozen_pair_count=312, matched=312, missing=0, mismatch=0

## 3. 1차 결과 — hit row 및 97 사례

사전등록한 1차 판정 규칙(임계값 변경·조정 없음)으로 계산한 결과다. 아래 비율의 괄호는 two-sided 95% Clopper-Pearson exact 구간이다.

### 3.1 Hit-instance 수준 (분모 = 431)

| Call | Count / denominator |
|---|---|
| `UNRESOLVED_DATA` | 210/431 (48.7%, 95% CP 43.9-53.6%) |
| `NONCONTACT_CANDIDATE_CHAIN` | 1/431 (0.2%, 95% CP 0.0-1.3%) |
| `SUPPORTED_DOMAIN_POCKET_OVERLAP` | 16/431 (3.7%, 95% CP 2.1-6.0%) |
| `PARTIAL_DOMAIN_POCKET_OVERLAP` | 9/431 (2.1%, 95% CP 1.0-3.9%) |
| `DOMAIN_ALIGNED_NO_POCKET_OVERLAP` | 38/431 (8.8%, 95% CP 6.3-11.9%) |
| `INDETERMINATE_WEAK_DOMAIN_POCKET` | 2/431 (0.5%, 95% CP 0.1-1.7%) |
| `WEAK_DOMAIN_NO_POCKET_SUPPORT` | 155/431 (36.0%, 95% CP 31.4-40.7%) |
| `NO_DOMAIN_HIT` | 0/431 (0.0%, 95% CP 0.0-0.9%) |

- 해석 가능한 overlap 보유 hit: 220/431 (range 0.000 .. 0.952)
- 도메인 구조 지지 hit: 63; transform 보유: 221; 비접촉 후보 체인 hit: 1; 미해결 hit: 210
- 미해결 사유 분포: `prior_selection_failed:no_eligible_prior_ligand_in_structure`=12; `prior_selection_failed:no_prior_chain_matches_reference_full_sequence`=198

### 3.2 97 사례 수준 (사전등록 우선순위 규칙)

| Case call | Count / denominator |
|---|---|
| `SUPPORTED_OVERLAP` | 7/97 (7.2%, 95% CP 3.0-14.3%) |
| `INDETERMINATE_OVERLAP` | 5/97 (5.2%, 95% CP 1.7-11.6%) |
| `UNRESOLVED` | 53/97 (54.6%, 95% CP 44.2-64.8%) |
| `NONCONTACT_CHAIN_ONLY` | 0/97 (0.0%, 95% CP 0.0-3.7%) |
| `EVALUATED_NO_SUPPORTED_OVERLAP` | 32/97 (33.0%, 95% CP 23.8-43.3%) |
| `RESOLVED_NO_SUPPORTED_DERIVED` | 32/97 (95% CP 23.8-43.3%) |

- `UNRESOLVED` 사례 수: 53/97; `INDETERMINATE_OVERLAP` 사례 수: 5/97
- 사례별 모든 구성요소·최선/최악 포켓 중첩·접촉 회수·클러스터 흔적은 `pocket_cases.tsv`에 보존했다.

## 4. 클러스터 영향 및 기술적 bootstrap

- 영향받는 primary cluster: 53 (그중 전 구성원 소실: 49)
- cluster 단위에서 supported 사례 보유 cluster: 4; no-supported-resolved만 있는 cluster: 16
- seed=20261227, replicates=10000, resampling unit=97 사례가 속한 53개 primary cluster (cluster bootstrap, 기술적 구간).

| Cluster bootstrap category | 관찰 count/비율 | 비율 2.5–97.5 percentile |
|---|---|---|
| `SUPPORTED_OVERLAP` | 7/97 (7.2%) | 1.0–15.4% |
| `INDETERMINATE_OVERLAP` | 5/97 (5.2%) | 1.1–9.9% |
| `UNRESOLVED` | 53/97 (54.6%) | 38.7–69.8% |
| `NONCONTACT_CHAIN_ONLY` | 0/97 (0.0%) | 0.0–0.0% |
| `EVALUATED_NO_SUPPORTED_OVERLAP` | 32/97 (33.0%) | 20.0–47.6% |
| `RESOLVED_NO_SUPPORTED_DERIVED` | 32/97 (33.0%) | 20.0–47.6% |

bootstrap 구간은 사전등록된 97 경계 사례·53 cluster의 기술적 불확실성만 나타내며, 인과 효과나 모집단 FDR이 아니다.

## 5. 사전등록 실제 통제 패널 (97 사례와 분리)

- 통제 pair: 13개; 통제 PDB: 24개; 97 사례·mapped prior ID와 disjoint 사전등록: disjoint_from_97=True, disjoint_from_mapped_prior_ids=True
- gate 통과: 11/13; panel gate pass = `False`

- `positive_homolog`: gate pass 4/6 (95% CP 22.3-95.7%); expected exact match 4/6; observed calls=SUPPORTED_DOMAIN_POCKET_OVERLAP=4, PARTIAL_DOMAIN_POCKET_OVERLAP=1, INDETERMINATE_WEAK_DOMAIN_POCKET=1
- `nonhomolog_negative`: gate pass 6/6 (95% CP 54.1-100.0%); expected exact match 6/6; observed calls=NO_DOMAIN_HIT=6
- `domain_matched_pocket_discordant_negative`: gate pass 1/1 (95% CP 2.5-100.0%); expected exact match 1/1; observed calls=DOMAIN_ALIGNED_NO_POCKET_OVERLAP=1

| Pair | Group | query -> reference | expected | observed | expected_match | gate_pass | query chain/lig | ref chain/lig | contacts q/r | CA RMSD | overlap |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `P_01` | `positive_homolog` | 3PTB -> 1A0J | `SUPPORTED_DOMAIN_POCKET_OVERLAP` | `SUPPORTED_DOMAIN_POCKET_OVERLAP` | True | True | A/BEN:A/C:1 | A/BEN:A/H:246 | 17/18 | 0.942 | 0.932 |
| `P_02` | `positive_homolog` | 4DFR -> 1RX2 | `SUPPORTED_DOMAIN_POCKET_OVERLAP` | `PARTIAL_DOMAIN_POCKET_OVERLAP` | False | False | A/MTX:A/D:161 | A/NAP:A/E:164 | 20/34 | 0.946 | 0.266 |
| `P_03` | `positive_homolog` | 1M17 -> 4HJO | `SUPPORTED_DOMAIN_POCKET_OVERLAP` | `INDETERMINATE_WEAK_DOMAIN_POCKET` | False | False | A/AQ4:A/B:999 | A/AQ4:A/B:1001 | 20/20 | 4.085 | 0.885 |
| `P_04` | `positive_homolog` | 1HSG -> 4PHV | `SUPPORTED_DOMAIN_POCKET_OVERLAP` | `SUPPORTED_DOMAIN_POCKET_OVERLAP` | True | True | B/MK1:B/C:902 | A/VAC:B/C:100 | 17/17 | 0.342 | 1.000 |
| `P_05` | `positive_homolog` | 3PTB -> 1DWB | `SUPPORTED_DOMAIN_POCKET_OVERLAP` | `SUPPORTED_DOMAIN_POCKET_OVERLAP` | True | True | A/BEN:A/C:1 | H/BEN:H/D:1 | 17/15 | 2.626 | 0.923 |
| `P_06` | `positive_homolog` | 1DWB -> 1F0R | `SUPPORTED_DOMAIN_POCKET_OVERLAP` | `SUPPORTED_DOMAIN_POCKET_OVERLAP` | True | True | H/BEN:H/D:1 | A/815:A/D:401 | 15/18 | 2.130 | 0.645 |
| `N_01` | `nonhomolog_negative` | 1STP -> 1MBN | `NO_DOMAIN_HIT` | `NO_DOMAIN_HIT` | True | True | None/None:None/None:None | None/None:None/None:None | 0/0 | NA | NA |
| `N_02` | `nonhomolog_negative` | 1FKB -> 7TIM | `NO_DOMAIN_HIT` | `NO_DOMAIN_HIT` | True | True | None/None:None/None:None | None/None:None/None:None | 0/0 | NA | NA |
| `N_03` | `nonhomolog_negative` | 1RBP -> 1CYO | `NO_DOMAIN_HIT` | `NO_DOMAIN_HIT` | True | True | None/None:None/None:None | None/None:None/None:None | 0/0 | NA | NA |
| `N_04` | `nonhomolog_negative` | 1GKY -> 1BLS | `NO_DOMAIN_HIT` | `NO_DOMAIN_HIT` | True | True | None/None:None/None:None | None/None:None/None:None | 0/0 | NA | NA |
| `N_05` | `nonhomolog_negative` | 1K3U -> 1AKE | `NO_DOMAIN_HIT` | `NO_DOMAIN_HIT` | True | True | None/None:None/None:None | None/None:None/None:None | 0/0 | NA | NA |
| `N_06` | `nonhomolog_negative` | 4MDH -> 1KZN | `NO_DOMAIN_HIT` | `NO_DOMAIN_HIT` | True | True | None/None:None/None:None | None/None:None/None:None | 0/0 | NA | NA |
| `N_07` | `domain_matched_pocket_discordant_negative` | 2BXD -> 2BXG | `DOMAIN_ALIGNED_NO_POCKET_OVERLAP` | `DOMAIN_ALIGNED_NO_POCKET_OVERLAP` | True | True | A/RWF:A/C:2001 | A/IBP:A/C:2001 | 19/18 | 0.544 | 0.000 |

주의: 사전등록 통제 패널이 일부 실패했다. 사전등록 실패 정책에 따라 실패를 그대로 보고하며, 임계값을 튜닝해 통과시키지 않았다. 따라서 1차 판정의 해석에는 명시적 자격 제한이 붙는다.

## 6. 사전등록 민감도 분석 (2차 진단, 1차 판정 대체 없음)

모든 민감도 결과는 2차 진단이며 Stage 2.4 분할·1차 판정을 대체하지 않는다. 세부 수치는 `pocket_audit_summary.json`의 `sensitivity_analysis`에 보존했다.

| Analysis key | changed hit calls / changed case calls |
|---|---|
| `radius_2.5` | 4 / 0 |
| `radius_3.0` | 0 / 0 |
| `radius_3.5` | 6 / 4 |
| `overlap_threshold_0.30` | 4 / 4 |
| `overlap_threshold_0.50` | 0 / 0 |
| `overlap_threshold_0.70` | 10 / 3 |
| `contact_cutoff_4.0` | 1 / 0 |
| `contact_cutoff_5.0` | 0 / 0 |
| `contact_cutoff_6.0` | 13 / 7 |
| `ca_rmsd_3.0` | 27 / 2 |
| `ca_rmsd_4.0` | 0 / 0 |
| `ca_rmsd_5.0` | 10 / 3 |
| `domain_min_pairs_30_min_fraction_0.50` | 4 / 1 |
| `domain_min_pairs_30_min_fraction_0.70` | 6 / 1 |
| `domain_min_pairs_40_min_fraction_0.50` | 0 / 0 |
| `domain_min_pairs_40_min_fraction_0.70` | 2 / 0 |
| `domain_min_pairs_50_min_fraction_0.50` | 8 / 1 |
| `domain_min_pairs_50_min_fraction_0.70` | 10 / 1 |
| `secondary_ligand_prior_hits` | 25 / NA |
| `secondary_ligand_controls` | 1 / NA |

## 7. 미해결·한계·재현 정보

도메인 정렬 hit은 312개 frozen row에서 모두 재실행 검증되었지만, 이는 frozen W3 검색 결과에 조건부이며 전체 possible query-target 쌍에 대한 all-pairs completeness 보장이 아니다. 실제 좌표/체인/리간드가 부족하거나 사전등록 선택·정렬 검증에 실패한 경우에는 `UNRESOLVED_DATA`/`UNKNOWN`으로 남겼다. `NO_SUPPORTED`는 생물학적 비상동성, 모든 가능한 결합 방식의 부재, 도킹 성공/실패, 또는 denominator 전체 확정을 의미하지 않는다.

- 출력 파일:
  - `pocket_hits.tsv` SHA-256 `332b401f443ddb0746432ab11471206c201dce5596f104fcdad705c680600b8d`
  - `pocket_cases.tsv` SHA-256 `e6a193cdb84198ef85a922b1f5c2af37bc56f62525125ab5266e7e55e7f94e9d`
  - `pocket_controls.tsv` SHA-256 `edf250ea4f4a8d9d1b9fdfc9a6ffbbc58cdf8788366896df52ac4ff026851fbd`
  - `pocket_clusters.tsv` SHA-256 `de42396b83798ebb88eca8afd257ace6130a9ab97f4e010a930000df87a8046d`
  - `pocket_audit_summary.json` SHA-256 `e808be561bbc96f6391fa0c36a3f002cde679fdc8d51523ff98d2437ffc813f6`
- 재현 명령: `python3 benchmarks/docking_search_v2/step11_stage2_5_w2_pocket_audit.py`
- pre-registration SHA-256: `1bb2522cb31b19c8dfcb88a3fd22c00af16019f645a9003442cd77d4418b1824`
- pre-registration amendment 1 SHA-256: `b42f5be169ae4392926aa78bcdc0847c89869f9c129de7b34b664250eb597c53`
- protocol SHA-256: `2af45af5fc5e18be81229c8b41536f91001cdf5a2ce684d9184b4f1b7bd4f0d3`
- 비봉인 guard: vault_sealed=False, STAGE2_TRAINING_AUTHORIZED=False, G4_STATUS=BLOCKED, G6_STATUS=BLOCKED, locked_v1_exists=False, claim_flags_all_false=True

