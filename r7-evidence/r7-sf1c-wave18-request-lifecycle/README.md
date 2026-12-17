# Wave 18 SF-1C 요청서 수명주기·승인 분리 계약

이 디렉터리는 Wave 17에서 발견된 승인 요청서 생성 순환 의존성(C7/C8)을
제거한 Wave 18 MAIN 산출물이다. 읽기 전용 수명주기 계약만 기록하며, 신규
SF-1C 요청서 생성·실행 승인 발급·분자 계산은 수행하지 않는다.

## 현재 상태

- 수명주기 상태: **DRAFT_BLOCKED**
- 신규 request package 생성: **false**
- 사용자 실행 승인 발급: **false**
- 실행 권한: **false**
- 누적 evaluator 호출: **104회 유지**
- SF-1C 실제 채점: **NOT_AUTHORIZED**

현재 Wave 17 의존성 감사 기준으로 생성 조건 `G3`(실행 통제 최종 심의),
`G5`(소프트웨어 구현 가능 데이터 blocker 8건), `G6`(외부 authority/runtime
입력)이 미충족이다. 데이터 계약 내용은 Agent A 데이터 계약 변경 없이
`8 blocker + 1 gap`으로 기록한다.

## 순환 의존성 제거

Wave 17의 요청서 생성 조건은 다음과 같았다.

- C7: 명시적 SF-1C 실행 승인 필요
- C8: C1–C7 통과 후에만 신규 요청서 생성

Wave 18은 승인과 생성을 분리한다.

```
software contract / required input·runtime evidence
  → generate new versioned request package (READY_FOR_APPROVAL)
  → static preflight + independent review
  → explicit user approval (APPROVED)
  → single-use execution authorization (CONSUMED)
  → COMPLETED / REVIEW_REQUIRED
```

`C7`은 생성 조건에서 제거하고 승인 조건
`A1_EXPLICIT_USER_APPROVAL_PRESENT`로 재분류했다. `C8`은 생성 전제조건에서
제거하고 "생성기는 `READY_FOR_APPROVAL`만 출력하고 승인 상태를 만들지
않는다"는 생성 결과 속성으로 옮겼다.

## 생성 조건 (승인 없이 검증 가능)

| 조건 | 원조건 | met |
|---|---|---|
| G1_FROZEN_WAVE14_REQUEST_PRESERVED | C1 | true |
| G2_FROZEN_WAVE14_REQUEST_STALE_NOT_EXECUTABLE | C2 | true |
| G3_EXECUTION_CONTROL_CONTRACT_FINALIZED | C3 | false (FINAL_REVIEW_PENDING) |
| G4_DATA_CONTRACT_CLASSIFICATION_COMPLETE | C4 | true |
| G5_SOFTWARE_IMPLEMENTABLE_DATA_BLOCKERS_CLOSED | C5 | false (8개 잔여) |
| G6_REQUIRED_AUTHORITY_AND_RUNTIME_INPUTS_PRESENT | C6 | false |

## 승인 조건 (요청서·심의 이후)

| 조건 | 상태 |
|---|---|
| A1_EXPLICIT_USER_APPROVAL_PRESENT | NOT_EVALUATED_NO_REQUEST |
| A2_APPROVAL_BINDS_REQUEST_PACKAGE_DIGEST_AND_COMMAND | NOT_EVALUATED_NO_REQUEST |
| A3_APPROVAL_BINDS_LEDGER_ROOT_AND_PRODUCTION_STORE_IDENTITY | NOT_EVALUATED_NO_REQUEST |
| A4_APPROVAL_BINDS_EVALUATOR_BUDGET_AND_CANDIDATE_SCOPE | NOT_EVALUATED_NO_REQUEST |
| A5_STATIC_PREFLIGHT_AND_INDEPENDENT_REVIEW_PASSED | NOT_EVALUATED_NO_REQUEST |

## 수명주기 전이

| from | to | 필수 증거 |
|---|---|---|
| DRAFT_BLOCKED | READY_FOR_APPROVAL | generation_conditions_met, request_package_created |
| READY_FOR_APPROVAL | APPROVED | explicit_user_approval_present, approval_binds_request_package_digest, approval_binds_command, approval_binds_ledger_root, approval_binds_production_store_identity, approval_binds_evaluator_budget, static_preflight_passed, independent_review_passed |
| APPROVED | CONSUMED | single_use_claim_issued |
| CONSUMED | COMPLETED | scorer_result_verified, result_digest_preserved |
| CONSUMED | REVIEW_REQUIRED | review_evidence_preserved |

`COMPLETED`와 `REVIEW_REQUIRED`는 terminal이며, `APPROVED`는 single-use로만
`CONSUMED`로 전이한다.

## 생성기 설계 계약

`generator_design`은 아직 구현하지 않은 생성기의 경계를 기록한다.

- 출력 상태: `READY_FOR_APPROVAL`만 허용
- 금지 출력: `APPROVED`, `CONSUMED`, `COMPLETED`, `REVIEW_REQUIRED`
- 필수 입력: single-source live contract, current source pins, 검토된
  runtime/scorer/pocket/selection/SF-1A·SF-1B pins, planned command/ledger
  root/production store identity/evaluator budget
- 결속 대상: request package digest, command, ledger root, production store
  identity, evaluator budget, candidate scope
- 금지 행위: 승인 발급, scorer/worker/native/CASF/docking/molecular 실행,
  Wave 14 요청서 덮어쓰기·재결속, authority 값 임의 생성, 생성 전 사용자
  실행 승인 요구

## 산출물과 해시

| 파일 | SHA-256 |
|---|---|
| `tools/r7/sf1c_request_lifecycle.py` | `bef039309e6783aba5ec1de18a890b7e544574a9b7f4d76957b837632461be93` |
| `tests/unit/test_r7_wave18_request_lifecycle.py` | `9b42df77f7758070e8e93705fd841a7daec7480371fd1713c1b19d9c69217847` |
| `docs/r7/R7-SF1C-REQUEST-LIFECYCLE-WAVE18.md` | `9705e1b9e846b6e190c457546fde9bbfc7f8f6c9d8058d70a0a06b5b7e8337f3` |
| `lifecycle-report.json` | `72248c082262b67b8f177225bac361b13004ea603b2ad44474e673f4a971c7ec` |

테스트: `python3 -m pytest -q tests/unit/test_r7_wave17_request_dependencies.py
tests/unit/test_r7_wave18_request_lifecycle.py --tb=short` → **11 passed**.

Wave 14–17 기존 증거는 수정·재핀하지 않았다. Wave 14 동결 요청서는 계속
STALE/비실행 대상이며, 이 도구는 Wave 14–17 매니페스트를 변경하지 않는다.
