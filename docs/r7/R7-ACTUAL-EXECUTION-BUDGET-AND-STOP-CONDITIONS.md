# R7 실제 실행 예산 및 중단 조건 (Wave 3, MAIN)

작성: MAIN. 계산기: `tools/r7/estimate_r7_budget.py` (contract `r7-budget-estimate/1.0.0`).
실제 호출·분자 실행은 별도 승인 전까지 HOLD. 누적 NativeScorerV1 = 104회 (이번 라운드 추가 0회).

## 1. 호출 사다리 (별도 승인 단위)

| 단계 | 범위 | 상한 호출 | 상태 |
| --- | --- | --- | --- |
| SF-0 | synthetic / mock | 0 | 승인 (Wave 2/3) |
| SF-1 | 적격 표적 1개, 후보 4개 (점수 확인 전 확정) | 4 | 준비만 (실행 코드 dry-run) |
| SF-2 | 동일 표적 original/successor 비교 | 8 | 별도 승인 |
| SF-3 | 다중 표적 전체 비교 | 모집단 확정 후 산정 | 별도 승인 |

- SF-1 후보는 점수 확인 전에 결정하며 해당 표적의 적격성 확정이 선행한다.
- `sf_plan()`은 적격 dict가 있을 때만 SF-3 호출 상한을 계산한다. 없으면 `None`(미산정).
- 표적별 공통 receptor/context/reference를 확보하지 못한 표적은 SF 호출 0회, 사유 기록.

## 2. 모집단 예산

`population_budget(original_candidates, successor_candidates, target_count, calls_per_candidate=1, wall_seconds_per_call=0.0)`
- 반환: `max_scorer_calls = (원본 + successor) × calls_per_candidate`, `per_target_ceiling`, `wall_seconds_estimate`, `approved_for_execution=False`.
- R7-0 입력 370행 기준 후보 분모는 자격 확정 후; Wave 2 Agent C 비용 분석에서 360 후보 320 호출 cap → 64 상한 초과 40건 (2xb8/3b27/3uo4/4ivc)이 보고됨. 상한 확대는 별도 승인 없이 자동 적용 불가.

## 3. 중단 조건 (하나라도 발생하면 해당 표적/라운드 중단·기록)

| 코드 | 조건 |
| --- | --- |
| `hash_or_contract_mismatch` | 입력/행/계약/동결 SHA 불일치 1건 |
| `denominator_mismatch` | 평가 분모 등식 불일치 |
| `approval_scope_exceeded` | 승인 artifact 범위(표적/후보 수/호출 수) 초과 |
| `unexpected_scorer_call` | 승인되지 않은 scorer 호출 시도 |
| `timeout_900s` | 실행기 제한 900초 초과 |
| `single_use_ledger_violation` | 동일 승인 토큰 재사용 |
| `eligible_zero_or_negative` | 적격 후보 0/음수 — 결과로 기록, 우회 금지 |
| `record_save_failure` | 결과 저장 실패 (부분 결과도 보존) |

## 4. 승인 경계 (Wave 3)

| 작업 | 결정 |
| --- | --- |
| 정적 보정·synthetic/mock/dry-run·문서 | 승인 |
| 실제 370행 좌표 대응 | 별도 승인 |
| NativeScorerV1 실제 호출 | 별도 승인 |
| 최소화·도킹·production 기본 활성화 | HOLD |
| 커밋·병합·푸시 | HOLD |

## 5. 적격성 확인 후 확정 순서

1. Wave 3 보정 수용 → 2. 실제 370행 실행 → 3. 모집단/적격성 확정 → 4. SF-1 4회 → 5. SF-2 → 6. 다중 표적 R7 검증 → 7. R8.
