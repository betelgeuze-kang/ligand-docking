# R7-1C 제품 검색 연결 계약 (Wave 6 MAIN)

Status: `DRY_RUN_READY_SOURCE` — 실제 search 실행은 별도 승인 전까지 HOLD.
Worktree: `.worktrees/r6`. Evaluator calls: 0 (누적 104회 유지).

## 1. 목적

기존 `DockingPipeline`의 search 결과를 R7-1C search-stage 계약으로 연결하는
제품 연결 경계를 구현한다. 검색·정제·채점 알고리즘을 재구현하지 않으며,
search callable을 주입받아 승인 없는 실행을 거절하고, 반환 행이 승인된
`candidate_ids × seeds` 분모를 벗어나거나 누락하면 실행을 거절한다.

## 2. 모듈

- `betelgeuze_engine_v2/docking/r7_docking_search_connection.py`
  - 계약: `r7-1c-product-search-connection/1.0.0`,
    dry-run: `r7-1c-product-search-dry-run/1.0.0`
- `r7_docking_search_stage.py` 계약 1.1.0 갱신: `not_applied`+`scored` 허용
  (정제를 건너뛴 성공 행의 자체 보고 점수 보존), `refinement_failed`+`scored`
  금지 유지, 실패 행은 `pre_coordinates_sha256=None` 허용.
  비교 계약 `r7-1c-baseline-successor-comparison/1.0.0` 불변.

## 3. API 요약

| 함수/객체 | 동작 | 호출 금지 보증 |
|---|---|---|
| `ProductSearchPlan` | target/generation/request/engine/candidate/seed/max_attempts 검증, planned_attempts 계산 | 순수 |
| `dry_run_product_search` | plan·runner seam·engine identity pin·approval 정합성 사전 점검 | runner 미호출, `evaluator_calls=0` |
| `execute_product_search` | approval 필수; request·attempt 예산 대조; 반환 행 검증; 누락/초과 key 거절 | approval 없으면 runner 미호출 |
| `ProductSearchConnection` | plan+runner+identity pin 묶음, `dry_run()`/`execute(approval)` | 동일 |
| `generation_from_pipeline_result` | 기존 guided-search 결과 shape → `SearchGeneration` | 순수 |
| `selected_successors` | 선택 행을 coordinate carrier로 추출 (score 필드 없음) | 순수 |
| `internal_evaluator_upper_bound` | planned_attempts × scorer_calls_per_attempt 상한 | 순수 |

## 4. 행 매핑 계약

| 기존 search row | R7-1C record |
|---|---|
| 성공 + 미정제 | `success` / `not_applied` / `scored`, pre=proposal coordinate digest, post=None |
| 성공 + 정제 | `success` / `applied` / `scored`, pre=resolver 또는 행의 pre digest 필수, post=proposal digest |
| 실패 | `search_failed` / `not_applied` / `not_scored`, pre=post=None |
| 다중 seed의 실패 행 | seed 귀속 불가 시 거절 (fail-closed) |

- 점수는 기존 row가 보고한 값만 사용한다(재채점 없음).
- 실패 행은 0.0 placeholder + `score_status=not_scored`로 분모 보존.
- 기존 결과 타입 확장 없음(별도 전달·매핑 계약 유지).

## 5. 비용 상한

`internal_evaluator_upper_bound(plan, scorer_calls_per_attempt)` =
`planned_attempts × scorer_calls_per_attempt` (기본 1). dry-run은 실제 평가를
수행하지 않으며 반환된 `evaluator_calls`는 항상 0이다. 실제 search 시 내부
evaluator 호출이 이 상한을 넘지 않는지는 runner/승인 요청서에서 별도로
검증한다.

## 6. 남은 HOLD 항목

- 실제 `DockingPipeline` 실행/제품 search API 연결 실행 (별도 승인)
- 실제 검색 비용 실측으로 `SearchCostEstimate` p50 산정
- 정제 실패 사유 세분화는 runner가 제공하는 경우에만 확장 (현재 `refined` 불리언 기반)
