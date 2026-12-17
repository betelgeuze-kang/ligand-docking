# R7-1C 검색 결과 → SF 외부 채점 입력 연결 계약 (MAIN, Wave 7)

Status: `STATIC_DRY_RUN_READY` — 실제 search/scoring 실행·CASP 로드·scorer 호출은
별도 승인 전까지 HOLD. Evaluator 호출 0회(누적 104회 유지).

## 1. 모듈

- `betelgeuze_engine_v2/docking/r7_search_scoring_handoff.py`
  - 계약: `r7-1c-search-scoring-handoff/1.0.0`
  - 입력: `SearchGeneration`(`r7-1c-docking-search-stage/1.1.0`) + 공통
    `ExternalScoringContext`
  - 출력: `SearchScoringHandoff` (`candidates`, `excluded`, `total_rows`),
    `to_batch()` → `ExternalScoringBatchInput`
- 테스트: `tests/unit/test_r7_search_scoring_handoff.py` (14 passed)
- 증거: `r7-evidence/r7-1c-wave7/`

## 2. 연결 규칙

1. **원본/후속 구분**: `baseline` generation의 성공 pose는 `ORIGINAL_POSE`,
   `relaxed` generation의 성공 pose는 `SUCCESSOR`로만 변환한다.
   - `ORIGINAL_POSE`는 search receipt를 가질 수 없다(있으면 `ORIGINAL_RECEIPT_FORBIDDEN`).
   - `SUCCESSOR`는 search receipt digest가 필수다(없으면 `SUCCESSOR_RECEIPT_REQUIRED`).
2. **점수 비상속**: 검색 행의 `score`/`score_status`는 후보 identity에 절대 읽지
   않는다. 후보는 좌표·원소·topology·charge·reference·context·frame·mapping·
   proposal_index만 운반한다.
3. **동일 분모 보존**: `total_rows = len(candidates) + len(excluded)`.
   - `search_status != "success"` 행 → `SEARCH_FAILED`로 제외·계상.
   - 후보별로 성공 행이 여러 seed에 있으면 `(rank, seed)` 최소 행 하나만 선택하고
     나머지는 `NOT_PRIMARY_POSE`로 제외·계상.
   - 최소 rank가 seed 간 동률이면 `DUPLICATE_RANK_TIE`로 fail-closed.
   - 적격 후보가 0개면 `to_batch()`가 `NO_ELIGIBLE_CANDIDATES`로 거절하되
     `accounting()`은 전체 행과 제외 사유를 보존한다.
4. **결속 검증**: handoff의 `request_sha256`/`engine_identity_sha256`이 generation과
   다르면 `REQUEST_MISMATCH`/`ENGINE_MISMATCH`. 증거의 `target_id`가 context
   target과 다르면 `TARGET_MISMATCH`. 증거의 좌표/원소/mapping/topology/charge
   형식 오류는 `EVIDENCE_INVALID`.
5. **공통 context**: 모든 후보는 handoff의 `ExternalScoringContext` fingerprint에
   결속된다. `to_batch()`는 `ExternalScoringBatchInput`을 만들며 candidate
   `proposal_index`는 선택 행 정렬 순서로 0부터 부여된다(결정적).
6. **resolver 격리**: `evidence_resolver`는 선택된 행에만 호출된다. 제외된 행에
   대한 좌표 조회·재계산은 일어나지 않는다.

## 3. 테스트 커버리지 (14)

- baseline → ORIGINAL_POSE, 순서·identity payload에 score 필드 없음, batch 생성
- relaxed → SUCCESSOR, receipt 필수/원본 receipt 금지
- 실패 행 분모 보존·batch 제외, 전부 실패 시 accounting 보존 + batch 거절
- 교차 표적 증거 거절, request/engine mismatch 거절
- 다중 seed 최소 rank 선택/동률 fail-closed, 제외 행 resolver 미호출
- 검색 점수 변경이 후보 identity를 바꾸지 않음
- 잘못된 좌표 증거 거절, atom_mapping 전달·context 결속, 결정성

## 4. 남은 HOLD

- 실제 `DockingPipeline` search 실행 및 그 결과로의 실제 handoff 실행
- SF-1B 공통 context·proposal 동결 후 실제 후보 4개 handoff 결속
- 실제 SF-1C scoring 호출(별도 승인)
