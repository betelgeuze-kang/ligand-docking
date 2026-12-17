# R7-1C 제품 검색 실행 요청서 (Wave 6 MAIN) — `HOLD / NOT_RUN`

상태: 실행 승인 없음. 실제 `DockingPipeline` search 실행, CASF 입력 로드,
molecule preparation, evaluator 호출, docking은 수행하지 않는다.

## 1. 실행 후보

| 항목 | 값 |
|---|---|
| 계약 | `r7-1c-product-search-connection/1.0.0` |
| 예정 표적 | `1gpk` (Agent A SF-1A preparation 승인 후 2차 게이트) |
| generation | `baseline`, `relaxed` |
| request SHA | `PENDING_APPROVAL_ARTIFACT` |
| engine identity SHA | `PENDING_APPROVAL_ARTIFACT` |
| 검색 runner | 실제 `DockingPipeline` guided search callable (연결 지점: 이 모듈 runner 인자) |

## 2. 실행 전 검증 (dry-run)

`dry_run_product_search(plan, runner=<product runner>, expected_engine_identity_sha256=<pin>,
approval=<approved artifact>)`가 `DRY_RUN_READY`를 반환해야 한다.

- runner는 dry-run에서 호출되지 않는다 (`evaluator_calls=0`).
- plan·approval·engine pin이 하나라도 불일치하면 `DRY_RUN_BLOCKED`이며 실행하지 않는다.

## 3. 승인 후 실행 시 requirements

1. 승인 artifact 없이는 `execute_product_search`가 `R7SearchNotApprovedError`를 발생시키고 runner를 호출하지 않는다.
2. 승인된 `candidate_ids × seeds` 분모 전체가 반환되어야 한다. 누락·초과·중복 key는 거절한다.
3. 반환 `SearchGeneration`의 각 row에 `pre/post_coordinates_sha256` 결속이 있어야 하며, 정제된 행은 pre-refinement digest resolver 또는 원본 row digest가 필수다.
4. 실패 행은 제거하지 않는다 (`search_failed`, `score_status=not_scored`).
5. 실제 검색 호출의 내부 evaluator 수는 승인 전에
   `internal_evaluator_upper_bound(plan, scorer_calls_per_attempt)`로 상한을 산출하여
   요청서에 명시해야 한다 (실측 p50은 실제 승인 전까지 placeholder).

## 4. 비용

| 구분 | 값 |
|---|---|
| evaluator calls (cap) | `planned_attempts × scorer_calls_per_attempt` (기본 1) |
| wall clock / RSS | 별도 승인 요청서에서 확정 (본 단계 300s / 4GiB 동일 정책 예정) |
| 실제 측정 | NOT_RUN |

## 5. 현재 상태

- 코드: `betelgeuze_engine_v2/docking/r7_docking_search_connection.py`
- 테스트: `tests/unit/test_r7_docking_search_connection.py` (25) + stage (8) = 33 passed
- 증거: `r7-evidence/r7-1c-wave6/`
- 누적 NativeScorerV1 호출: 104회 (변화 없음)
