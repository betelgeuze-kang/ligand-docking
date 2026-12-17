# R7 SF-1C 승인 요청서 수명주기와 승인 분리 (Wave 18)

## 1. 해소할 문제

Wave 17 요청서 의존성 감사는 신규 요청서 생성 조건 `C8`을 "C1–C7을 모두
통과한 뒤에만 생성"으로 정의했고, `C7`은 "명시적 SF-1C 실행 승인"이었다.
그 결과 사용자가 검토할 요청서가 있는 상태에서 승인을 내려야 하는데,
요청서를 만들기 위해 먼저 승인을 내려야 하는 순환이 생겼다.

Wave 18 MAIN은 요청서 **생성**과 실행 **승인**을 별도 단계로 분리한다.
요청서 생성기는 승인서를 발급하지 않으며, 사용자 명시 승인 전에는 생성된
요청서가 `READY_FOR_APPROVAL`을 넘어갈 수 없다.

## 2. 수명주기

```
DRAFT_BLOCKED
    │  generation conditions + request package
    ▼
READY_FOR_APPROVAL
    │  explicit user approval bound to request/command/ledger/store/budget
    ▼
APPROVED
    │  single-use claim
    ▼
CONSUMED
    ├── scorer_result_verified + result_digest_preserved ──► COMPLETED
    └── review_evidence_preserved ─────────────────────────► REVIEW_REQUIRED
```

`COMPLETED`와 `REVIEW_REQUIRED`는 terminal 상태이다. `APPROVED`에서
`CONSUMED`로만 진행하며, 어떤 상태에서도 `READY_FOR_APPROVAL`로 되돌아가
승인을 다시 발급하지 않는다.

| 전이 | 필수 증거 |
|---|---|
| DRAFT_BLOCKED → READY_FOR_APPROVAL | generation_conditions_met, request_package_created |
| READY_FOR_APPROVAL → APPROVED | explicit_user_approval_present, approval_binds_request_package_digest, approval_binds_command, approval_binds_ledger_root, approval_binds_production_store_identity, approval_binds_evaluator_budget, static_preflight_passed, independent_review_passed |
| APPROVED → CONSUMED | single_use_claim_issued |
| CONSUMED → COMPLETED | scorer_result_verified, result_digest_preserved |
| CONSUMED → REVIEW_REQUIRED | review_evidence_preserved |

## 3. 생성 단계 — 비승인 조건

Wave 17의 `C1`–`C6`은 승인 없이 검증 가능한 생성 전제조건으로 재매핑한다.
사용자 실행 승인은 생성 조건에서 제거한다.

| Wave 18 생성 조건 | Wave 17 원조건 | 현재 Wave 17 감사의 met |
|---|---|---|
| G1_FROZEN_WAVE14_REQUEST_PRESERVED | C1_FROZEN_WAVE14_REQUEST_PRESERVED | true |
| G2_FROZEN_WAVE14_REQUEST_STALE_NOT_EXECUTABLE | C2_FROZEN_WAVE14_REQUEST_MARKED_STALE_NOT_EXECUTABLE | true |
| G3_EXECUTION_CONTROL_CONTRACT_FINALIZED | C3_WAVE17_PRODUCTION_STORE_KIND_CORRECTION_FINALIZED | false (EVIDENCE_PRESENT_FINAL_REVIEW_PENDING) |
| G4_DATA_CONTRACT_CLASSIFICATION_COMPLETE | C4_DATA_CONTRACT_CLASSIFICATION_COMPLETE | true |
| G5_SOFTWARE_IMPLEMENTABLE_DATA_BLOCKERS_CLOSED | C5_ALL_SOFTWARE_IMPLEMENTABLE_BLOCKERS_CLOSED | false (8 blockers 잔여) |
| G6_REQUIRED_AUTHORITY_AND_RUNTIME_INPUTS_PRESENT | C6_EXTERNAL_AUTHORITY_ARTIFACTS_PRESENT | false |

`C7_EXPLICIT_SF1C_EXECUTION_APPROVAL_PRESENT`는 승인 단계의
`A1_EXPLICIT_USER_APPROVAL_PRESENT`로 재분류한다. `C8_NEW_REQUEST_GENERATOR_BINDS_LIVE_CONTRACTS_AND_PINS`는 생성 전제조건에서
제거하고, 생성된 요청서가 지켜야 할 결과 속성(생성기는 `READY_FOR_APPROVAL`만
출력)으로 옮긴다.

## 4. 승인 단계 — 별도 조건

| 조건 | 내용 |
|---|---|
| A1_EXPLICIT_USER_APPROVAL_PRESENT | 생성기가 추론하지 않은 명시적 사용자 SF-1C 실행 승인 |
| A2_APPROVAL_BINDS_REQUEST_PACKAGE_DIGEST_AND_COMMAND | 요청서 digest와 정확한 실행 명령 digest 결속 |
| A3_APPROVAL_BINDS_LEDGER_ROOT_AND_PRODUCTION_STORE_IDENTITY | 단일 ledger root와 production binding-store identity 결속 |
| A4_APPROVAL_BINDS_EVALUATOR_BUDGET_AND_CANDIDATE_SCOPE | 1gpk 후보 159/182/194/231 및 최대 4회 예산 결속 |
| A5_STATIC_PREFLIGHT_AND_INDEPENDENT_REVIEW_PASSED | 정적 preflight와 독립 심의 통과 기록 |

현재 신규 요청서가 없으므로 승인 조건은 평가되지 않는다(`NOT_EVALUATED_NO_REQUEST`).
실제 SF-1C 채점은 계속 `NOT_AUTHORIZED`, 누적 evaluator 호출은 104회다.

## 5. 생성기 설계 계약

`tools/r7/sf1c_request_lifecycle.py`의 `GENERATOR_DESIGN`은 아직 구현되지
않은 생성기의 경계를 기록한다.

- 출력 상태: `READY_FOR_APPROVAL`만 허용. `APPROVED`, `CONSUMED`, `COMPLETED`,
  `REVIEW_REQUIRED` 출력 금지.
- 필수 입력: 단일 출처 live contract 상수, 현재 source pins, 검토된 runtime·
  scorer·pocket·selection·SF-1A/SF-1B artifact pins, 예상 command/ledger root/
  production binding store/budget.
- 필수 결속: `request_package_sha256`, `command_sha256`, `ledger_root_sha256`,
  `approval_binding_store_sha256`, production store kind, evaluator budget,
  candidate scope.
- 금지 행위: 승인 발급, scorer/worker/native/CASF/도킹/분자 실행, Wave 14
  요청서 덮어쓰기·재결속, authority 값 임의 생성, 생성 전 사용자 실행 승인 요구.

생성기는 generation gate가 모두 충족되고 request package가 만들어져 정적
preflight 및 독립 심의를 통과한 뒤에만 `READY_FOR_APPROVAL`을 출력할 수 있다.
현재는 `DRAFT_BLOCKED`이며 신규 요청서를 생성하지 않는다.

## 6. 현재 상태

- 생성 조건 미충족: `G3`, `G5`, `G6`.
- `current_state = DRAFT_BLOCKED`.
- `request_package_created = false`, `execution_authorized = false`,
  `approval_issued = false`.
- Wave 14 동결 요청서는 수정하지 않는다. Wave 14–17 증거도 재핀하지 않는다.
- 실행 도구: `tools/r7/sf1c_request_lifecycle.py`
- 테스트: `tests/unit/test_r7_wave18_request_lifecycle.py`
- 감사 증거: `r7-evidence/r7-sf1c-wave18-request-lifecycle/`
