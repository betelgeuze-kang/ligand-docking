# Wave 14 MAIN 통합 증거

- 상태: **COMPLETED_WITH_OPEN_EXECUTION_CONTROLS**
- SF-1B: **ACCEPTED_DIAGNOSTIC / COMPLETED** — 추가 재진입 금지
- SF-1C 실행 요청서: **DRAFT_BLOCKED** — 24 blockers, `ready_for_approval=false`
- SF-1C 실행 통제: **DEFECTS_OPEN** — Agent C 6개 통제 범주 FAIL, 의도적 8 tests 실패
- SF-1C 실제 채점: **NOT_AUTHORIZED** — evaluator 104회 유지, 이번 Wave evaluator 호출 0
- R7-1C 실제 도킹 / R8 scoring / Production: **HOLD**

이 디렉터리의 파일은 Wave 14 개발·연결 검증 증거일 뿐, SF-1C 실행 승인서가 아니다.

## 1. 에이전트 산출물

| 담당 | 결과 | 증거 |
| --- | --- | --- |
| Agent A | 계약 감사 15개 중 5개 해소, 10개 잔여(9 blocker + 1 gap); 실제 입력 4,162-atom receptor, 37-atom ligand(19 H) 확인 | `r7-evidence/r7-wave14-agent-a-data-contract/audit-report.json` (`50c8043b…`) |
| Agent B | product bridge 구조 PASS, mock integration PASS, worker strict JSON PASS, runtime readiness BLOCKED; 6 tests 통과, native 실행 0 | `r7-evidence/r7-wave14-agent-b-product-connection/verification-report.json` (`d9d42acc…`) |
| Agent C | 실행 통제 독립 QA FAIL — C1–C6, 30개 중 22 통과/8 의도적 DEFECT 실패, native 실행 0 | `r7-evidence/r7-wave14-agent-c-controls/verification-report.json` (`21dd47b6…`) |
| MAIN | 63-hex scorer pin 교정, strict-JSON worker serialization 수정, Wave13 QA closure, SF-1C 요청 초안, 통합 회귀 | 이 디렉터리 |

## 2. SF-1C 요청서 초안

`r7-evidence/r7-sf1c-wave14-request/request-draft.json`

- `status=DRAFT_BLOCKED`, `executable=false`, `ready_for_approval=false`, `authorization.granted=false`
- 대상 `1gpk`, 후보 `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`; selection SHA `cc8ccbd4…`, candidate set SHA `948fd8fb…`
- 차단 항목 **24개**: 요청/런타임/포켓/제품 통합 blocker 7개 + Agent A 잔여 9개 + Agent C 실행 통제 결함 8개
- 주요 차단: 실제 `NativeScorerV1` runtime identity·scorer pin 없음, 승인된 제품 `PocketDefinition` 없음, product context/pose/prepared inputs 미물질화, `Sf1ExecutionApproval`·`ScoringRunApproval` 없음, SF-1C 실행 통제 결함 C1–C6
- 검증: `python3 -m tools.r7.build_sf1c_wave14_request --verify-only r7-evidence/r7-sf1c-wave14-request` → `OK`
- evaluator 예산: 현재 104, 승인 시 최대 4회(104→108), retry/backfill 0; per-call 60초, entry 300초, address space 4 GiB

## 3. MAIN 수정 및 확인

- **Scorer source pin**: `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py`의 `EXPECTED_SCORER_SOURCE_SHA256`을 63-hex typo에서 64-hex `2aec6085…bd81`로 교정. 실제 `scorer_v1.py`와 일치. Wave4/12/13 동결 증거의 과거 malformed pin 4곳은 수정하지 않았다.
- **Worker serialization**: `betelgeuze_engine_v2/molecular/serialization.py`의 `canonical_system_document()`가 strict-JSON 값을 반환하도록 수정. B의 worker reconstruction test 포함 6 tests 통과.
- **Wave13 QA**: `tests/unit/test_r7_wave13_independent_qa.py`가 Wave13 baseline snapshot + 현재 동일 hash 파일로 source closure를 재구성하도록 보완. 30 tests 통과. 과거 증거 디렉터리는 수정하지 않았다.
- **Runtime 관측**: native extension 파일 hash `c914ca62…`, Cargo.lock hash `2b8cfac4…`, `build_info` backend version `0.2.0-rc.6`, rustc `1.93.0`, target `x86_64-unknown-linux-gnu`를 읽기 전용으로 관측. 승인된 runtime pin은 아직 없고 native scorer는 실행하지 않았다.
- **SF-1B 경계**: `r7-evidence/r7-sf1b-1gpk-001/reentry.json` (`ea5ffcbb…`)은 provenance-only이며 product bridge에 직접 입력되지 않는다. 추가 SF-1B 재진입도 0회.

## 4. 회귀 결과

명령: `python3 -m pytest tests/unit/test_r7_*.py tests/integration/test_r7_*.py -q`

- **8 failed, 1950 passed, 1 skipped, 2 warnings in 127.11s (0:02:07)**
- 8개 실패는 모두 `tests/unit/test_r7_sf1c_execution_controls.py`의 **의도적 DEFECT 테스트**이며 unexpected failure는 0이다.
- 세부: request package 3 passed, product bridge 6 passed, Wave13 QA 30 passed, runtime identity 2 passed, Agent C controls 22 passed / 8 intentional failures.
- 전체 로그: `pytest-union.log`

## 5. 해석과 한계

Wave14에서 확인한 것은 제품 bridge의 구조와 synthetic/mock 경로, strict-JSON worker 요청 직렬화, 그리고 실행 통제의 실제 결함이다. 실제 native scorer 채점, product pocket, 제품 context 물질화, SF-1C 승인은 수행되지 않았다.

특히 다음은 모두 별도 조치가 필요하다.

- Agent C 통제 결함 C1–C6 (승인 command/ledger root 결속, 중복 실행 차단, 실패 회계, native evaluator counter 교차검증, ledger 순서 강제, request package 결속)
- 승인된 제품 pocket 정의와 실제 runtime/scorer identity pin
- 저장 SF-1A 입력에 대한 product bridge 물질화(별도 승인 범위)
- 모든 blocker 해소 후 SF-1C 4회 호출에 대한 명시적 승인

따라서 이 요약의 상태는 **완료된 개발·검증 증거**이지 SF-1C 실행 준비 완료가 아니다.
