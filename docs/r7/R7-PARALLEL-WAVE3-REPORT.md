# R7 병렬 개발 Wave 3 통합 보고서 (MAIN)

작성: MAIN. 승인 범위: 정적 보정·synthetic/mock/dry-run·독립 QA·문서·R8 사전등록 설계.
실제 CASF 재역직렬화, 370행 실행, NativeScorerV1 호출, 최소화·도킹, production 활성화,
커밋·병합·푸시는 수행하지 않았다. 누적 evaluator 104회 유지.

## 1. Agent A — R7-1B REV7 실행 제어 보정 (P0/P1)

- P0-1: run-id 산출물 5종(`.claim`, `.json`, `.rows.tsv`, `.preflight.json`, `.preflight-failure.json`)을
  실행 전 검사(`ensure_run_id_unused`), preflight 실패는 전용 sidecar(exclusive `open("x")`)에만 기록,
  공식 결과/claim/rows를 만들거나 덮어쓰지 않음. 성공 preflight sidecar도 claim 전에 기록.
- P0-2: `derive_selection_rules.py`는 `--mode real|legacy|synthetic` 필수. real은 `APPROVED_FRAME_PINS`
  (또는 명시 pins)로 전 행 재계산·runner 기록(`eligibility`, `metric_contract`, `correspondence_status`,
  `frame_evidence_contract` 등) 대조, 불일치 시 `mismatch.json`만 쓰고 exit 4(모집단 확정 파일 없음).
- P1: 모든 실패/미실행 행이 35열 `ROW_COLUMNS`·`metric_contract`·명시 `eligibility`
  (`EXCLUDED_NOT_RUN`/`EXCLUDED_RUN_FAILED`) 보유, 미계산 RMSD/frame 공란, TSV 탭/개행/백슬래시
  이스케이프 왕복, timeout 900초 통일, 분모 정수 검증 강화.
- 산출: runner contract `r7-1b7-run/3.1.0`, `verify_rev7_control.py` 26/26 VERIFIED,
  `test_r7_1b7_control.py` 31 passed, r7-1b 계열 229 passed, broad R7 876 passed(당시),
  증거 `r7-evidence/r7-1b7-exec/`(15개 파일 매니페스트).

## 2. Agent B — R7-SF 외부 scorer 실행기 준비 (SF-0/SF-1, 실제 호출 차단)

- 신규 `external_scoring_runner.py`(`ScoringRunApproval`, 검증, `run_sf0`, `prepare_sf1`,
  `RealScorerInvocationRequest`(non-callable), `attempt_real_scorer_call` 차단, ledger, receipt, summary),
  `external_target_context_contract.py`(표적 공통 context 생성/재사용/혼입 검사).
- Wave 2 모듈 재사용(중복 구현 없음): identity binding, call plan, request builder.
- 단일 사용 ledger(승인 토큰 1회), cap 초과·중복 pose·cancel 모두 `NOT_RUN`/`NOT_SCORED`로 분모 보존.
- Dry-run: SF-1 requested 4 / planned 4 / not_run 4 / call_attempted 0 / real_scorer_called 0,
  guard `REAL_SCORER_CALL_BLOCKED`. SF-0 mock 4/4 성공, real 0회.
- 테스트: wave3 23 passed, R7-SF 전체 132 passed. 증거 `r7-evidence/r7-sf-wave3/`(11개).
- 미해결: 실제 physics 미검증, approval digest 무결성 전용(서명 아님), guard in-process,
  ledger replay 보호 메모리 한정, context loader 주입 seam.

## 3. Agent C — 독립 QA·감사 도구

- 신규/수정: `test_r7_independent_wave3_{scoring_runner,runner_audit,target_context,execution,performance}.py`,
  `audit_r7_wave3_runner.py`, `audit_r7_wave3_execution.py`, `audit_r7_performance.py` 보강,
  policy audit `--current-wave-dir` override.
- 독립 suite 452 passed. SF-0 pass/cap/cancel/SF-1 plan 감사 audit_ok true, 변조 음성 통제
  (`NON_SCORED_ROW_WITH_SCORE`) 정상 거절.
- 증거 `r7-evidence/independent-review/wave3/`(25개).
- 발견: 공유 `archive-status.json`의 Wave 2 번들 CURRENT_VERIFIED가 Wave 3 소스 변경 후
  manifest drift 상태 → MAIN이 HISTORICAL_SOURCE_DRIFT로 재분류·Wave 3 번들 등록 후 재감사 통과.

## 4. MAIN — 통합·예산·연결점·R8 사전등록

- 신규 도구 `tools/r7/estimate_r7_budget.py`(`r7-budget-estimate/1.0.0`): SF 사다리(SF-0 0, SF-1 4,
  SF-2 8, SF-3 미산정/별도 승인), 중단 조건 8종. 예: 360+360 후보 → 720 호출, 표적 상한 144
  (target_count=5), `approved_for_execution=false`.
- 문서: `R7-ACTUAL-EXECUTION-BUDGET-AND-STOP-CONDITIONS.md`, `R7-1C-SCORING-CONNECTION-POINT.md`,
  `R7-PERFORMANCE-IMPROVEMENT-CRITERIA.md`, `R8-POLAR-H-PREREGISTRATION.md`,
  `R7-EVALUATION-CONTRACT.md` §6 addendum.
- 통합 검증: 번들 15/15·11/11·25/25 PASS, R7 union 887 passed(0 failed),
  archive-status 갱신 후 policy audit `audit_ok=true`(violations 없음).
- lint: Wave 3 파일 ruff 7건 수정(미사용 import/변수), 잔여 5건은 이전 Wave 파일의 기존 항목.
- 증거: `r7-evidence/r7-parallel-integration-w3/{tests.log,integration.json,FILE-SHA.tsv}`.

## 5. Wave 2 번들 상태 변경

- `r7-evidence/r7-1b7`, `r7-evidence/r7-parallel-integration-w2`: `HISTORICAL_SOURCE_DRIFT`
  (Wave 3 소스 변경으로 manifest drift; 과거 증거 재-pin 금지).
- `r7-evidence/r7-1b6`: 기존 `CURRENT_VERIFIED_PRE_WAVE2` 유지.
- Wave 3 번들 3개 `CURRENT_VERIFIED` 등록.

## 6. 다음 승인 요청

1. Agent A 필수 보정 실행 심의 → 실제 370행 좌표 대응 실행(별도 승인).
2. SF-1 실제 scoring 4회(별도 승인, 적격 표적 확정 후 후보 사전 지정).
3. R7-1C 검색 경로 착수는 위 실행 결과와 별도 승인.
4. R8 구현·실험은 R7 다중 표적 판정 후 별도 승인.
5. production 기본 활성화·커밋/병합/푸시: 계속 HOLD.
