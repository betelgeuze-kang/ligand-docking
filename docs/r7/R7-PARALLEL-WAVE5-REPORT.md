# R7 Wave 5 병렬 개발 통합 보고 (MAIN)

Date: 2026-12-15. Worktree: `.worktrees/r6`. Scope:
`APPROVED_FOR_R7_WAVE5_PARALLEL_PRODUCT_DEVELOPMENT_ONLY`.
Real scorer/native call 0, real CASF load 0, molecule preparation/minimization/
docking 0. Evaluator 누적 104회 유지. Production·commit/merge/push HOLD.

## 1. 에이전트별 결과

| 담당 | 결과 | 테스트 |
|---|---|---|
| Agent A (REV8) | 열거 카운터 분리(`enumeration_total/visited`, `graph_valid_count`, `graph_rejected_count`, `rmsd_evaluated_count`, `exhaustive`, 불변식 강제), `ROW_COLUMNS` 35→40(legacy 35 헤더 읽기 호환), 선택 규칙 불변식 소비, 2xb8 pocket·3uo4 대칭·4ivc copy 분석 | 신규 36 + 계약/제어 252 passed, ruff OK, manifest 12/12 |
| Agent B (SF-1) | `external_real_scorer_entry.py`(승인 결박·fail-closed, 4-call/300s/4GiB 집행, ledger, `call_ledger_id`), `external_synthetic_target_context.py`(1gpk 합성 공유 context), F1/F6/F7/F8 수정 | Wave5 60 + `test_r7_sf_*` 216 passed, ruff OK, manifest 17/17 |
| Agent C (QA) | 승인/context/한도/혼입/인구 독립 테스트, `audit_wave5_scoring_readiness.py`, abuse matrix·통계적 한계 문서 | 105 passed, 1 skipped(F10), audit PASS 10/10, manifest 12/12 |
| MAIN | R7-1C `r7_docking_search_stage.py`(승인 필수 search seam, pre/post 좌표 digest, baseline-successor pairing·분모, 비용 모델), SF-1 예산·중단조건 문서 | 8 passed, ruff OK, manifest 5/5 |

## 2. 계약

- `r7-1b7-correspondence/1.0.0` 유지, 신규 `r7-1b8-enumeration-counters/1.0.0`
  (`COUNTER_CONTRACT`); `r7-1b7-selection-rules/1.0.0` 유지(자격표 불변)
- `r7-sf1-real-scorer-entry/1.0.0`, `r7-sf1-execution-approval/1.0.0`,
  `r7-sf1-scoring-request/1.0.0`, `r7-sf1-score-result/1.0.0`,
  `r7-sf1-scoring-run-result/1.0.0`
- `r7-1c-docking-search-stage/1.0.0`,
  `r7-1c-baseline-successor-comparison/1.0.0`

## 3. 통합 회귀

`python3 -m pytest -q tests/unit/test_r7_*.py tests/integration/test_r7_*.py tests/unit/test_engine_v2_r7_*.py`
→ **1214 passed, 1 skipped, 0 failed (32.30 s)**. skip 1건은 F10(legacy 35컬럼
REV7 rows; 실제 재실행 HOLD로 실물 카운터 검증 불가).

Manifest: r7-1b8 12/12, r7-sf-wave5 17/17, independent-review/wave5 12/12,
r7-1c 5/5, r7-1a3b-rev7 20/20(무수정), integration-w5 57/57 PASS.
Policy audit `audit_ok=true` (violations 0).

## 4. Findings

- F1–F8 해소(회귀 테스트 포함): claims 파일 오분류, publish claim digest,
  HOLD 행 flag, 승인 JSON roundtrip, APPROVAL_REUSED 보존, 결과 payload 재검증,
  error_message 500자 통일, ledger 중복 계상(call_ledger_id).
- **F10 잔존**: 저장 REV7 rows는 legacy 35컬럼이라 `visited=valid+rejected`·`exhaustive`
  의미를 실물에서 검증 불가. REV7 증거는 보존했고 재실행·재집계는 승인 대상.
- F9 관찰: dock 패키지 import 시 torch 로드(weight), native extension은 미로드.

## 5. 미해결·다음 승인

1. **SF-1 실제 4회 채점(HOLD)**: `Sf1ExecutionApproval` 발급 필요(selection SHA·4후보,
   candidate-set, target/context, code SHA, scorer identity SHA·pins, 발급/만료,
   max_calls=4, 300s/4GiB). 실제 1gpk context fingerprint·scorer_factory 어댑터와
   ledger_root 필요. 승인 전 `PENDING APPROVAL / HOLD` 유지.
2. **REV8 실제 재실행(HOLD)**: 2xb8 21행·3uo4 7행 자격 재판정 가능성과 70행
   `PARTIAL_SUBSET`(pocket_overlap universe=ATOM vs HETATM) 확인은 새 승인 필요.
3. **R7-1C 실제 도킹(HOLD)**: 실제 search callable 어댑터, attempt 비용 실측,
   실행 예산 확정 필요.
4. production 기본 활성화·커밋/병합/푸시 HOLD 유지.
