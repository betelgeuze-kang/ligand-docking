# Stage 2.5.8 W2 P0-3 · 위치 의존성·기권 감사 사전 분석 기록

- 상태: `FROZEN_BEFORE_DERIVED_ANALYSIS`
- 작성 시각: 2026-12-28T06:06:00Z
- 성격: **사후 분석(post-hoc)**. M56 동결 결과와 Stage 2.5.7 중앙 검토는 작성 시점에 이미 공개되어 있었다. 이 문서는 P0-3 파생 분석을 실행하기 전에 비교 규칙과 분모를 고정하기 위한 것이며, M56의 새 사전등록이나 새로운 공식 기준이 아니다.
- 금지: 임계값 맞춤, 위치/조합 재선택, 기존 공식 결과 변경, 실패·기권 사례 제외, 표본 수 사후 조정.

## 고정 입력과 분모

- M56: 8쌍, 16 PDB, 15개 고유 서열(9OD1/9OJ7 동일 서열), `position_results.tsv` 88행 전부 `selected_for_primary=True`. P01 3×3=9, P02 4×2=8.
  - 기대 라벨: `SUPPORTED` 3, `UNKNOWN` 3, `DOMAIN_ALIGNED_NO_POCKET` 1, `NO_DOMAIN_HIT` 1.
  - 규칙: `multiposition_positive_support` 2쌍(P01/P02), `exact_expected_call` 6쌍.
- M55: 17쌍(고유 PDB쌍 13), `position_results.tsv` 134행 중 `selected_for_primary=True` 104행, 비선택 30행은 감사 원장에 보존하되 support 분모에서 제외.
  - 기대 라벨: `SUPPORTED` 10, `UNKNOWN` 2, `DOMAIN_ALIGNED_NO_POCKET` 3, `NO_DOMAIN_HIT` 2.
  - 규칙: `multiposition_positive_support` 8쌍, `exact_expected_call` 9쌍.
- 통합 기존 대조군: 25쌍, 기대 양성 13, 기대 비양성 12(기대 기권 5, 기대 확정 음성 7), 선택 위치행 192.
- 원장 SHA256은 `p0_3_preanalysis_protocol.json`의 `frozen_inputs`에 기록한다. M56 P01/P02의 원 정렬 `query.fasta`, `reference.fasta`, `original.tsv`, `extended.tsv` 해시도 고정한다.

## 규칙과 지표 정의

- **쌍 수준 독립 단위**: 구조쌍/표적군. 게이트 통과율, 라벨 일치율, 동시 성공률의 분모는 항상 쌍이다. 88개 또는 104개 위치 조합은 독립 반복이 아니다.
- **위치 지지**: 선택 위치의 `primary_call == SUPPORTED_DOMAIN_POCKET_OVERLAP`. 위치 지지율 분모는 선택 행 수(P01 9, P02 8, 전체 M56 88, M55 104).
- **위치 불확실성**: `PARTIAL_DOMAIN_POCKET_OVERLAP`, `INDETERMINATE_WEAK_DOMAIN_POCKET`, `WEAK_DOMAIN_NO_POCKET_SUPPORT`, `UNRESOLVED_DATA`를 포함한다. 확정 음성 호출은 별도로 `DOMAIN_ALIGNED_NO_POCKET_OVERLAP`, `NO_DOMAIN_HIT`, `NONCONTACT_CANDIDATE_CHAIN`이다.
- **쌍 기권**: 관찰 라벨이 `UNKNOWN_`으로 시작하거나 관찰 상태가 `UNKNOWN_`으로 시작하거나 `observed_call == UNRESOLVED_DATA`.
- **성공·실패·기권 분모**: 게이트=`pair_results.gate_pass`, 라벨 일치=`observed_primary_label == expected_primary_call`, 동시 성공=둘 다 참. 기권은 삭제하지 않고 별도 층으로 보고하며, 기대 양성/기대 비양성 및 기대 기권/기대 확정 음성으로 나눈다.
- **조합 의존성**:
  - `q_sites`, `r_sites`, `q*r` 조합; 각 query site는 r회, 각 reference site는 q회 재사용.
  - 비재사용 1:1 site-pair 상한 `min(q,r)`; 쌍 수준 독립 단위 상한 1.
  - query/reference site별 지지 주변분포, 지지 집중도(최대 site share).
  - leave-one-query-site-out, leave-one-reference-site-out, leave-one-cell-out: 남은 셀의 호출, 지지율, 합의 라벨, 동결 라벨 전환 여부. 합의 라벨은 남은 호출이 모두 같으면 그 호출, 섞이면 `UNKNOWN_AMBIGUOUS_LIGAND_POSITION`, 비면 `UNRESOLVED_DATA`.
  - 균일 호출로 만들기 위한 최소 삭제 셀 수(`n - max call count`), 전부 지지로 만들기 위한 비지지 셀 수.

## 기존 대조군 비교 정책

공식 기준은 R0/R1뿐이며 R2–R5는 사후 진단용으로만 계산하고 새 공식 기준으로 채택하지 않는다.

- `R0_frozen_gate_pass`: M56 동결 `gate_pass`.
- `R1_frozen_label_supported`: 동결 관찰 라벨이 `SUPPORTED_DOMAIN_POCKET_OVERLAP`.
- `R2_unanimous_selected_supported`: 선택 위치 호출 전부 지지.
- `R3_any_selected_supported`: 선택 위치 중 하나 이상 지지.
- `R4_strict_majority_selected_supported`: 지지 호출이 과반(`2*supported > n_selected`, 동률은 양성 아님).
- `R5_frozen_gate_and_label_supported`: R0 그리고 R1.

평가 분모: M56 8쌍, M55 17쌍, 통합 25쌍. 기대 양성 13, 기대 비양성 12. 규칙별 `sensitivity`, `false_positive_rate`, 기대 기권/확정 음성별 오분류, 기대 양성의 기권 비용을 보고한다. 분모 0은 0으로 대체하지 않고 `null`과 `denominator_zero`로 표시한다.

## 독립 검증 표본 조건 제안

Clopper-Pearson 무실패 조건 기준으로 계산했으며 제안일 뿐 새 공식 기준이 아니다.

| 목표 | 단측 95% 최소 N | 양측 95% 최소 N |
|---|---:|---:|
| 민감도 하한 ≥0.90 | 29 | 36 |
| 민감도 하한 ≥0.95 | 59 | 72 |
| 오양성률 상한 ≤0.10 | 29 | 36 |
| 오양성률 상한 ≤0.05 | 59 | 72 |

- 최소 36개 독립 기대 양성 구조쌍(2측 95%, 무실패, ≥0.90) 및 36개 독립 기대 비양성 구조쌍(2측 95%, 무실패, ≤0.10)을 요구한다.
- 기대 기권은 확정 음성과 분리해 최소 36개 독립 구조쌍을 별도 stratum으로 요구한다.
- 각 관찰 단위는 서로 다른 구조쌍과 표적군이어야 하며, 위치 조합 수는 독립 표본 수로 인정하지 않는다. 결과 보기 전 기대 라벨과 결정 규칙을 사전등록한다.

## 중단·기권·보존

- 동결 입력 SHA256 불일치, 누락·중복·미분류 행, 분모 불일치, 위치 선택 수와 쌍 카운트 불일치, 합의 라벨/게이트 불일치 발생 시 fail-closed로 중단한다.
- 로컬 원 정렬 캐시가 없으면 부재를 기록하고 hash를 꾸며내지 않는다. 로컬 캐시가 있으면 해시를 검증한다.
- 기권·불확실성은 그대로 보존하며 양성/음성으로 변환하지 않는다. 실패·오분류는 고정 분모에서 삭제하지 않는다.
