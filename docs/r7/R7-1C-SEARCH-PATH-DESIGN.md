# R7-1C Docking Search Path — Source Design (Wave 5, MAIN)

Status: `SOURCE_DEVELOPED / ACTUAL DOCKING HOLD`
Contract: `r7-1c-docking-search-stage/1.0.0`, `r7-1c-baseline-successor-comparison/1.0.0`
Module: `betelgeuze_engine_v2/docking/r7_docking_search_stage.py`

이 문서는 실제 도킹 실행 전 **소스 계약**만 정의한다. 실제 도킹·최소화·엔진
evaluator 호출은 별도 승인 대상이며(HOLD), 본 라운드에서는 synthetic fixture만
사용했다.

## 1. 진입점 연결 설계

```
SearchApproval(approval_sha256, request_sha256,
               max_attempts, wall_clock_limit_s)
        │  필수 (없으면 R7SearchNotApprovedError, search 호출 0회)
        ▼
run_search_stage(search_callable, generation="baseline"|"relaxed",
                 request_sha256, engine_identity_sha256, approval)
        │  search_callable(generation, approval) -> Sequence[SearchPoseRecord]
        │  반환 수 > max_attempts  → R7DockingSearchError (호출 전 차단은 아님;
        │  실행 후 초과분 거절, 회계에는 남는다)
        ▼
SearchGeneration(generation, request_sha256, engine_identity_sha256,
                 rows=(SearchPoseRecord, ...))
```

- 실제 검색 엔진은 `search_callable` seam으로만 들어온다. 이 모듈은 엔진
  모듈을 import하지 않는다(실제 연결 코드는 R7-1C 승인 시 별도 어댑터로 추가).
- `approval`이 없으면 callable을 **한 번도 호출하지 않고** 거절한다.
- generation은 `baseline` / `relaxed`, request/engine identity SHA로 고정된다.

## 2. 좌표 carrier 재사용 및 보존

- 기존 `SuccessorSearchCoordinates` 계약(post-search 좌표 carrier, R6 계열)을
  재사용하기 위한 식별자만 기록한다:
  - `pre_coordinates_sha256` — 검색 원본(receptor-frame) 좌표 identity
  - `post_coordinates_sha256` — refinement 적용 후 좌표 identity
- 좌표 바이트 자체는 이 모듈이 만들지 않고, 외부 carrier/adapter가 제공한
  digest를 결속한다. 좌표·topology·receptor identity의 생성·검증은 R6/R7-1B
  계약(`joint_hydrogen_post_search`, `search_coordinate_evidence`)이 담당한다.
- 불변식:
  - `refinement_status == "applied"`이면 `post_coordinates_sha256` 필수
  - `not_applied`/`refinement_failed`이면 post 좌표 금지, `score_status != "scored"`
  - `search_failed`이면 score_status는 `not_scored`만 허용

## 3. 검색 전후 score identity 보존

- `score`는 해당 generation이 **보고한 값만** 기록한다. baseline 점수를
  successor에 복사하지 않으며, score가 없는 행은 `score_status="not_scored"`다.
- 비교 단계는 점수를 재계산하거나 채워 넣지 않고 `payload_sha256`만 결속한다.
- `paired_scored` 분모는 양쪽 모두 `score_status="scored"`이고 검색·refinement
  실패가 없는 쌍만 센다.

## 4. 후보 분모와 refinement 실패 보존

`build_baseline_successor_comparison(baseline, relaxed)`는
`(candidate_id, seed, rank)` 키로만 쌍을 만든다.

| 상태 | 의미 |
|---|---|
| `paired` | 양쪽 generation 모두 존재하고 검색 성공 |
| `baseline_only` | baseline에만 존재 |
| `relaxed_only` | relaxed에만 존재 |
| `search_failed` | 어느 쪽이든 search_failed |

- 행이 한쪽에 없거나 실패해도 **삭제하지 않고** status로 남긴다.
- `counts.total = paired + baseline_only + relaxed_only + search_failed` (전체 분모 보존)
- `counts.refinement_failed`는 refinement_failed 행을 포함하는 쌍 수로 별도 보고
- 중복 `(candidate_id, seed, rank)` 키는 각 generation에서 즉시 거절
- 분모·payload는 canonical JSON SHA-256으로 고정되어 비교 재현성을 보장한다.

## 5. Baseline vs successor 비교 구조

```
BaselineSuccessorComparison(
    baseline_sha256, relaxed_sha256,
    pairs=(PairedSearchCandidate(candidate_id, seed, rank,
                                 baseline, relaxed, status), ...),
    pairing_contract="r7-1c-baseline-successor-comparison/1.0.0")
```

- `payload()`에는 contract, 양 generation SHA, counts, 각 pair의 status와
  baseline/relaxed record payload SHA만 담는다.
- 실패 후보는 비교표에서 누락되지 않으며, 후속 지표(Top-K, RMSD, inversion
  rate)는 이 `counts`를 분모로 사용해야 한다.

## 6. 실제 검색 비용 산정

`SearchCostEstimate(measured_attempt_seconds, planned_attempts, overhead_seconds)`

- 측정된 attempt 시간의 **p50 × planned_attempts + overhead**로 추정한다.
- 입력: 음수/비유한 값 거절, 빈 측정값 거절, planned_attempts > 0.
- 실제 실행 전 필요한 측정: 1회당 search call 시간(표적별), refinement 호출
  오버헤드, 병렬도. 실제 실행 예산은 이 추정으로 상한을 정하고 승인서에 고정한다.
- 본 라운드에서는 실제 측정치가 없으므로 synthetic 테스트로 모델만 검증했다.

## 7. Synthetic end-to-end 검증

`tests/unit/test_r7_docking_search_stage.py` 8 tests — approval 부재 시 호출 0회,
max_attempts 초과 거절, generation payload 결정성, 5행 분모 보존(paired 2,
search_failed 1, baseline_only 1, relaxed_only 1, refinement_failed 1,
paired_scored 1), generation 순서 위반 거절, 중복/failed-score 불변식, successor
score 미상속, 비용 모델.

## 8. 남은 작업 (별도 승인 대상)

1. 실제 docking search callable 어댑터(엔진 evaluator 연결) — HOLD
2. 실제 검색 비용 측정(표적별 attempt 시간, refinement 오버헤드) — HOLD
3. R7-1C 실제 실행 요청서/예산 확정과 승인 artifact 발급 — HOLD
