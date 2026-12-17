# Wave 16 MAIN 통합 증거

- 상태: **WAVE16_SYNTHETIC_VERIFIED_PENDING_FINAL_REVIEW**
- 실행 통제 P0-1·P0-2·P0-3: **synthetic 검증 완료 / 최종 심의 대기**
- 데이터 계약: **9 blocker + 1 gap 유지 (Wave 16 신규 closure 0)**
- SF-1C 실제 채점: **NOT_AUTHORIZED** — 누적 evaluator 104회, 이번 Wave evaluator 호출 0
- Wave 14 요청서: **STALE / 실행 금지**
- SF-1B 추가 재진입: **금지**, R7-1C 실제 도킹 / R8 scoring / Production: **HOLD**

이 디렉터리는 Wave 16 개발·검증 증거이며 SF-1C 실행 승인서가 아니다.

## 1. 에이전트 산출물

| 담당 | 결과 | 증거 |
| --- | --- | --- |
| Agent A | 데이터 계약 재감사, 116행 matrix, 16 request rows, 9 blocker + 1 gap 유지, 신규 closure 0 | `r7-evidence/r7-wave16-agent-a-data-contract/audit-report.json` (`d5a3a8b6f5ca…`), 17-test suite 포함 42 passed |
| Agent B | P0-1 ledger binding store identity, synthetic/production 분리, metadata 기반 fail-closed | `r7-evidence/r7-wave16-agent-b-ledger-binding/README.md`, 11 new tests 포함 92 passed |
| Agent C | 독립 QA 16/16 PASS (P0-1 7, P0-2 4, P0-3 5), Wave14/15 통제 83/83 PASS, 남은 반례 0 | `r7-evidence/r7-wave16-agent-c-independent-qa/verification-report.json` |
| MAIN | P0-1 entry 결속, P0-2 검증 선행 게시, P0-3 모든 종료 경로 counter snapshot, 통합 회귀 | 이 디렉터리 |

## 2. MAIN 변경 요약

- **P0-1**: 실제 실행 승인에 `ledger_root_sha256`과 `approval_binding_store_sha256`을 결속하고, production 검증에서 둘 모두 필수화했다. binding store identity는 durable `store.json`의 canonical digest이며 synthetic/production 저장소를 분리하고 변경·유실 시 fail-closed로 거절한다.
- **P0-2**: 정상/부분 결과 모두 회계 확정 → 결과 구성 → 계약·분모·counter 검증 → 결과 영속화 순서로 변경했다. 게시 전 검증 실패는 결과를 정상 경로에 저장하지 않고 별도 `review/` 증거와 `REVIEW_REQUIRED`/`CONTRACT_VIOLATION`으로 보존한다. 게시 후 reload/digest 검증 실패도 별도 review evidence를 남기고 fail-closed로 종료한다.
- **P0-3**: 초기·정상·실패·취소·자원초과·부분 게시 경로 모두에서 evaluator counter를 새로 읽어 accounting에 반영한다. 실제 모드에서 counter가 없거나 조회 실패하면 `REAL_COUNTER_UNAVAILABLE`로 정상 완료를 금지하고, synthetic/test-double 모드는 별도 상태로 드러낸다.
- **호환성**: P0-1로 승인이 ledger root에 결속됨에 따라 기존 production-path 테스트 fixture의 승인만 실제 ledger root로 갱신했다. assertion 약화·skip·xfail은 없다.

## 3. 회귀 결과

명령: `python3 -m pytest tests/unit/test_r7_*.py tests/integration/test_r7_*.py -q --tb=short`

- **2050 passed, 1 skipped, 2 warnings in 133.51s (0:02:13)**
- 전체 로그: `pytest-full.log` (`88dbd18c66d8cba4a07adf00b2c1cb8cd6eb4cd3dd8413882f5242aff2d8e4e3`)
- 집중 결과: Wave16 데이터 계약 42 passed, Wave16 독립 QA 16 passed, Wave14/15 통제 83 passed, Agent B runner binding 92 passed.
- 대규모 회귀에서 실패 0. 기존 P0-1 production fixture 승인 누락으로 인한 실패는 승인을 실제 ledger root에 결속해 해소했다.

## 4. 불변성·변경 범위

- Wave16 baseline manifest 490개 항목 해시 유지: `cd90d7d751acd319b1f8296e6aa03c6378c0bf9c73661edab673fedb8768b7e6`.
- Wave16 baseline 대비 변경 **11개**, 추가 **5개** (아래 `changed-files.tsv`).
- Wave14/15 evidence 재검증: 모두 일치, Wave15 감사 보고서 `7bc10a9132ef…` 미변경. 과거 evidence는 수정하지 않았다.
- 공유 소스 변경은 `external_scoring_runner.py`와 `external_real_scorer_entry.py` 해시 기준으로 고정; 문서·테스트·도구는 `FILE-SHA.tsv`에 기록.

## 5. Wave 14 요청서

- `revalidate_sf1c_wave14_request.py` 결과: `WAVE14_REQUEST_STALE_REVALIDATED`, package manifest 6/6, 기존 resolved controls 8건, remaining rows 16건.
- 현재 소스 기준 entry/runner/verification-tool source pin이 달라 기존 `--verify-only`는 의도적으로 실패한다. Wave 14 요청서는 동결 상태이며 실행 금지다.
- 새 SF-1C 요청서는 데이터 계약 9 blocker + 1 gap 등 남은 항목을 닫은 뒤 별도로 생성해야 한다.

## 6. 해석과 한계

P0-1·P0-2·P0-3는 synthetic/mock counterexample과 전체 R7 회귀에서 검증됐지만, 실제 외부 후보 native scoring과 실제 native runtime identity는 여전히 검증되지 않았다. 남은 데이터 계약 9 blocker와 1 gap은 source-only 작업이나 synthetic test로 닫을 수 없고, 실제 product PocketDefinition·scorer identity/config/backend receipt·product context/pose 물질화가 필요하다. 따라서 이 결과는 SF-1C 실행 승인이 아니며 실제 채점은 계속 NOT_AUTHORIZED다.

누적 evaluator는 104회로 유지된다.
