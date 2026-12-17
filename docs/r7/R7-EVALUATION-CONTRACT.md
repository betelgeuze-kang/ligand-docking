# R7 평가 계약·모집단·예산 (병렬 개발 통합 기준)

작성: MAIN. 기존 `R7-0-EVALUATION-BUDGET.md`를 대체하지 않으며, R7 병렬 개발 이후의
평가 계약 기준을 문서화한다. 실제 분자 실행은 별도 승인 전까지 HOLD.

## 1. 모집단과 분모

- 동결 입력: `docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv`
  SHA `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c`, 370행(5표적).
- 370행은 파일·역할 단위이며 평가 후보 분모는 자격 판정 후 확정한다.
  기존 REV5 저장 행 재판정 결과: PRIMARY 0, LEGACY_DIAGNOSTIC 289, `COPY_EQUIVALENCE_UNVERIFIED` 71
  (4ivc), `EXCLUDED_REFERENCE_ALIAS` 10. 이 값은 계약 전환 전 행에 대한 진단이며 성능 결과가 아니다.
- 실패 attempt·제외 사유는 삭제하지 않고 분모와 함께 기록한다.
- 평가 분모는 `evaluated_denominator = 검증 통과 후보 수`로만 결정하며, 점수·native RMSD 기반
  사후 제거를 금지한다.
- 4ivc 복사본 등가성은 별도 계약 전까지 `COPY_EQUIVALENCE_UNVERIFIED`로 유지, PRIMARY 자동 편입 금지.

## 2. 지표 (제품 성능 지표, 진단 수치와 분리)

| 지표 | 정의 | 비고 |
| --- | --- | --- |
| Top-1 / Top-5 | scorer 정렬 상위 1/5 후보 중 native RMSD ≤ 2.0 Å 후보 존재 여부(표적별) | 정렬 tie-break는 `proposal_index`·`candidate_id`만 사용 |
| docking RMSD | receptor 좌표계 고정, symmetry mapping, 원본 native 기준 | conformer-only RMSD(Kabsch)는 진단 |
| inversion rate | 동일 후보 집합에서 원본 대비 successor 순위·선택이 악화된 비율 | 동일 context·동일 분모 필수 |
| evaluated_denominator | 평가된 후보 수(실패·제외 사유 포함 기록) | 실패 후보 누락 금지 |
| cost | scorer 호출 수, wall-clock, 후보당 비용 | NativeScorerV1 누적과 별도 회계 |

- 동일 표적 비교는 공통 receptor·pocket·reference·charge·scorer context에서만 한다.
  후보별 pocket/receptor로 만든 결과는 별도 진단군으로만 보고한다.
- successor 점수는 상속 금지, 미채점 상태는 `NOT_SCORED`로 명시한다.

## 3. 예산 및 중단 조건

- R7-1A/B(저장 CASF 후보): 실제 실행 승인 전까지 scorer 호출 0회. 승인 시 R7-0 예산표 상한을 따른다.
- R7-SF(외부 후보 scoring 경로): synthetic fixture + mock scorer만 사용, NativeScorerV1 0회.
- 예산 초과, 분모 불일치, 해시/계약 불일치 1건이라도 발생 → 해당 표적 또는 라운드 중단·기록.
- 누적 evaluator 회계는 104회에서 시작하며 승인 없는 호출은 즉시 위반으로 기록한다.

## 4. 단계 상태

| 단계 | 상태 |
| --- | --- |
| R7-0/1A/1B 정적·저장 증거 | 기존 심의 기준 유지 (R7-1B REV6 진행 중) |
| R7-1B REV6 | ACCEPTED_STATIC (Wave 1) |
| R7-1B REV7 | Agent A Wave 2 — inspector identity, freeze SHA pin, unified preflight/run, frame evidence external cross-check |
| R7-SF 외부 후보 scoring 경로 | Wave 1 mock scope 수용; Wave 2 — scorer interface 연결(호출 차단)·dry-run |
| R7-SF ingestion/scorer interface | Agent B Wave 2 구현 (실제 채점 미승인) |
| R7-1A-3B REV6 실행 | HOLD (REV7 정적 완료 후 실행 심의) |
| R7-1B 실제 재역직렬화·재판정 | HOLD |
| R7-1C 검색 경로 | HOLD (정적 조사 완료: docs/r7/R7-1C-SEARCH-PATH-SURVEY.md) |
| R8 실험 설계 | static design 완료: docs/r7/R8-EXPERIMENT-DESIGN.md (구현·실험 미승인) |
| R7-1C 검색 경로 | HOLD |
| R7-1B 실제 재채점 | HOLD |
| R8 scoring 변경 | HOLD |

## 5. Wave 2 평가 지표 정의 보강 (Agent C 도구 기준)

- Top-1 / Top-5: 표적별 후보 집합에서 scorer 정렬 상위 k 내(RMSD ≤ 2.0 Å & selection 아님 — 평가 모집단 정의는 R7-1B 결과 확정 후) 존재 여부. micro(후보 가중)와 macro(표적 평균)를 분리 보고.
- RMSD 분포: 평가 모집단별 n, min/median/max, p25/p75, 성공률(≤2.0 Å); conformer-only RMSD는 진단 필드로만 사용.
- inversion rate: 동일 context·동일 분모의 후보 쌍(pairwise)에서 원본 순위 대비 successor 순위가 악화된 비율; tie는 `proposal_index`·`candidate_id`로만 결정적 정렬, native RMSD는 tie-break 금지.
- 실패·부재 처리: 전건 실패 표적은 `all_fail`, 유효 후보 0건은 `no_valid_candidates`로 별도 보고하고 분모에서 제외하지 않는다.
- 비용: `tools/r7/estimate_r7_cost.py`(r7-cost-estimate/1.0.0)로 모집단 확정 전후 scenario를 정적 계산하며 실행 승인과 무관하다.
- 모두 synthetic 점수표로 검증하며 실제 점수가 아닌 도구·계약 검증이다.

## 6. Wave 3 예산·판정 기준 연결 (MAIN)

- 계산기: `tools/r7/estimate_r7_budget.py` (contract `r7-budget-estimate/1.0.0`), SF-0/1/2/3 상한과 중단 조건 코드.
- 상세: `docs/r7/R7-ACTUAL-EXECUTION-BUDGET-AND-STOP-CONDITIONS.md`, `docs/r7/R7-PERFORMANCE-IMPROVEMENT-CRITERIA.md`.
- 사전등록: `docs/r7/R8-POLAR-H-PREREGISTRATION.md` (R8은 R7 판정 완료 후 별도 승인).
- 검색-scoring 연결점: `docs/r7/R7-1C-SCORING-CONNECTION-POINT.md`.
- 예산 계산 예: 360+360 후보 → max_scorer_calls 720, per_target_ceiling 144 (target_count=5), approved_for_execution=false.

## 7. Wave 4 — REV7 실제 모집단 확정

- 승인 실행 `r7-1a3b-rev7-001` 1회: exit 2 `COMPLETED_WITH_FAILURES` (예상된 4ivc AMBIGUOUS 73,
  2xb8 FAILED 70), 370행, elapsed 62.708s. `derive_selection_rules --mode real` exit 0,
  `denominator.ok=true`, `runner_record.ok=true`.
- 확정 eligibility: PRIMARY 135, SENSITIVITY_MAPPING_AMBIGUOUS 126,
  UNIQUENESS_UNVERIFIED 28, COPY_EQUIVALENCE_UNVERIFIED 71, EXCLUDED_REFERENCE_ALIAS 10.
- 표적별 PRIMARY: 1gpk 64, 3b27 71, 2xb8 0, 3uo4 0, 4ivc 0. PRIMARY 0 원인은
  2xb8 pocket PARTIAL_SUBSET(70 FAILED), 3uo4 mapping ambiguity/sensitivity, 4ivc copy 미검증.
- 사후 기준 완화·재판정 없음. `visited==total`(139/370)과 `exhaustive=true`(370/370)의
  의미 차이는 계약 이슈로 기록하고 REV8 보정 후보로 둔다(재실행 미승인).
- SF-1 사전등록: 표적 1gpk(승인 순서상 PRIMARY ≥4 첫 표적), 후보는 PRIMARY 행의 `file`
  바이트 오름차순 상위 4개(1gpk_159, 1gpk_182, 1gpk_194, 1gpk_231). 채점 전 고정,
  RMSD/점수 사용 금지. SF-1 ≤4회, 실제 호출 HOLD.
- 상세: `docs/r7/R7-WAVE4-POPULATION-DECISION.md`, 결과: `docs/r7/R7-1A3B-REV7-RESULT.md`.
