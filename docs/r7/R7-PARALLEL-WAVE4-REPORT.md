# R7 Wave 4 통합 보고 (MAIN)

승인: `APPROVED_FOR_R7_WAVE4_PARALLEL_DEVELOPMENT_AND_REV7_COORDINATE_RUN_ONLY`.
실제 분자 실행은 Agent A의 REV7 370행 좌표 대응 1회(`r7-1a3b-rev7-001`)뿐이며,
NativeScorerV1 호출 0회(evaluator 104회 유지), 최소화·도킹·production 활성화·커밋/병합/푸시 없음.

## 1. 에이전트별 납품

| 담당 | 결과 | 테스트/검증 |
|---|---|---|
| **Agent A** | REV7 실제 실행·재산출·모집단 확정. preflight exit0(1.76s), run 1회 exit2 `COMPLETED_WITH_FAILURES`(elapsed 62.708s, pass227/ambiguous73/failed70), `derive_selection_rules --mode real` exit0(denominator 370/370, runner_record ok, mismatch 없음, PRIMARY135) | control **100 passed**, manifest **20/20 PASS** |
| **Agent B** | B-1 영속 ledger(`PersistentScoringCallLedger`: 배타 claim, 재시작 replay 거부, 호출 전 `started` 예약, failure_class, atomic publish/reload, 부분 결과 보존), B-2 실제 scorer 입력 준비 경로(`external_real_scorer_inputs.py`), B-3 SF-1 요청서(HOLD) | Wave 4 **24 passed**, `test_r7_sf_*` **156 passed**, manifest **5/5 PASS**, ruff OK |
| **Agent C** | 독립 QA 3종(ledger 17, approval bypass 29, population audit 41) + 저장 결과만으로 실제 REV7 감사(14 체크 전부 true, findings 0, exit 0) | 신규 **87 passed**, 독립 전체 **539 passed**, manifest **7/7 PASS** |
| **MAIN** | R7 모집단 확정 문서, SF-1 사전등록·선택 기록·요청서 placeholder 채움, archive-status/정책 갱신, 통합 회귀·증거 번들 | **union 1005 passed**(26.97s, 0 failed) |

## 2. 실제 REV7 모집단 (승인 기준 불변, 사후 완화 없음)

| Target | Original(번호후보) | Unique | Primary | Sensitivity | Unverified | Excluded | Failed |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1gpk | 64 | 64 | 64 | 0 | 0 | 2 | 0 |
| 2xb8 | 69 | 69 | 0 | 48 | 21 | 2 | 70 |
| 3b27 | 71 | 71 | 71 | 0 | 0 | 2 | 0 |
| 3uo4 | 85 | 83 | 0 | 78 | 7 | 2 | 0 |
| 4ivc | 71 | 71 | 0 | 0 | 71 | 2 | 0 |
| **합계** | **360** | **358** | **135** | **126** | **99** | **10** | **70** |

- total 370행 = 번호후보 360 + reference alias 10. Excluded는 alias 기준. Failed 70은
  2xb8의 실행 상태(numbered 68 + alias 2)이며 자격 분류(48 sens + 21 unver)와 겹친다.

- PRIMARY 135/360 = 37.5%; PRIMARY 표적은 1gpk(64)·3b27(71)뿐.
- 2xb8 PRIMARY 0 원인: pocket `PARTIAL_SUBSET` 실패 70행(numbered 68 + alias 2; 참조 리간드 fraction 0.8681, 기존
  `pocket-parity.json`에 기록된 표적 결손) + sensitivity 48 + unverified 21. 유일한 PASS
  `2xb8_776`도 mapping gap 0.166352 Å로 sensitivity.
- 3uo4 PRIMARY 0: sensitivity 78 + unverified 7.
- 4ivc: 73행 전부 AMBIGUOUS, numbered 71 `COPY_EQUIVALENCE_UNVERIFIED` 보존, 자동 copy 선택 없음.
- `visited==total`은 139/370. `visited`는 graph-automorphism 통과 valid view 수, `total`은
  순열 후보 수이며 `exhaustive=true`는 예산 내 전수 열거 완료를 뜻한다. 선택 규칙이
  `visited==total`을 PRIMARY 조건으로 요구해 28행(2xb8 21, 3uo4 7)이 UNVERIFIED가 됐으나
  PRIMARY 135행은 모두 `visited==total>0`. 계약 이슈로만 기록하며 기준 변경·재판정 없음(REV8 후보).
- 출처: `docs/r7/R7-WAVE4-POPULATION-DECISION.md`, `docs/r7/R7-1A3B-REV7-RESULT.md`,
  `r7-evidence/r7-1a3b-rev7/`, 독립 감사 `r7-evidence/independent-review/wave4/audit-actual-rev7.json`.

## 3. SF-1 사전등록 (채점 전 고정, HOLD)

- 규칙 `r7-sf1-preregistered-primary-candidate-id-v1`: frozen eligibility의 numbered `PRIMARY`
  행만, `(target, file)` 바이트 오름차순 → 첫 표적의 상위 4개. 부족 시 backfill 금지.
- 기록 `tools/r7/select_sf1_candidates.py` → `r7-evidence/r7-sf-1-selection/selection.json`
  (selection sha `5b282ffc…553d996`, population sha `21cde335…947e9a18`).
- 결과: 표적 **1gpk**, 후보 **[1gpk_159, 1gpk_182, 1gpk_194, 1gpk_231]**,
  `candidate_set_sha256 948fd8fb…39c489`. 물리 예산 300 s(호출당 60 s)·4 GiB.
- `docs/r7/R7-SF-1-SCORING-EXECUTION-REQUEST.md`의 선택 관련 placeholder를 위 값으로 채웠으며
  승인 artifact 필드(approval digest, context/binding/backend 등)는 `PENDING` 유지.
  **실제 scorer 호출은 아직 승인되지 않음.**

## 4. 통합 검증·증거 정책

- union: `pytest -q tests/unit/test_r7_*.py tests/integration/test_r7_*.py tests/unit/test_engine_v2_r7_*.py`
  → **1005 passed, 0 failed, 26.97s** (`r7-evidence/r7-parallel-integration-w4/tests.log`).
- 번들 manifest: r7-1a3b-rev7 20/20, r7-sf-wave4 5/5, independent-review/wave4 7/7,
  r7-sf-1-selection 4/4 PASS.
- archive-status: Wave 4 번들 5개 `CURRENT_VERIFIED` 등록; `r7-sf-wave3`·`r7-parallel-integration-w3`는
  Wave 4 소스 변경으로 `HISTORICAL_SOURCE_DRIFT` 재분류(과거 증거 재-pin 금지).
  정책 audit `audit_ok=true`, violations 없음.
- Wave 4 lint: 대상 파일 ruff `All checks passed`.

## 5. 미해결·주의 사항

- **B F1 (low, fail-closed):** `<ledger-root>/claims`가 일반 파일이면 `claim_approval`이
  `FAILED_PERSISTENCE` 대신 `APPROVAL_REUSED`를 raise(scorer 호출 0회, approval 미소비, 저장소
  장애를 replay로 오보고). 독립 테스트 `tests/unit/test_r7_independent_wave4_ledger.py:282`에
  재현 기록, 제품 코드는 미수정.
- 실제 scoring entry point/approval artifact 발급은 의도적으로 미구현(HOLD).
- native extension build receipt/config fingerprint는 승인 package에서 공급 필요.
- `betelgeuze_engine_v2.docking` package `__init__`이 `scorer_v1`을 transitive import(생성/호출 없음).

## 6. 다음 승인 요청

1. **SF-1 실제 scoring 4회** (1gpk, 사전등록 후보 4개, max_calls 4, 물리 예산 300 s/4 GiB).
2. REV8 선택 계약 보정(`visited`/`exhaustive` 의미) 결정 — 재실행은 별도 승인.
3. R7-1C 검색 경로 착수, R8 모델 변경은 R7 다중 표적 판정 후 별도 승인.
4. production 활성화·커밋/병합/푸시: HOLD 유지.
