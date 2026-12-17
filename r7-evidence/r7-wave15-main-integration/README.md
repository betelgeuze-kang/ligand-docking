# Wave 15 MAIN 통합 증거

- 상태: **WAVE15_SYNTHETIC_VERIFIED_PENDING_FINAL_REVIEW**
- SF-1C 실행 통제: **C1–C6 수정, synthetic 검증 완료 / 최종 심의 대기**
- SF-1C 요청서: **Wave 14 초안 동결·stale 재검증 완료 (`WAVE14_REQUEST_STALE_REVALIDATED`)**
- SF-1C 실제 채점: **NOT_AUTHORIZED** — evaluator 104회 유지, 이번 Wave evaluator 호출 0
- SF-1B 추가 재진입: **금지**, R7-1C 실제 도킹 / R8 scoring / Production: **HOLD**

이 디렉터리는 Wave 15 개발·검증 증거이며 SF-1C 실행 승인서가 아니다.

## 1. 에이전트 산출물

| 담당 | 결과 | 증거 |
| --- | --- | --- |
| Agent A | 데이터 계약 감사 13/13 synthetic checks, 116행 matrix, 0 findings 추가 해소; 9 blocker + 1 gap 잔여 | `r7-evidence/r7-wave15-agent-a-data-contract/audit-report.json` (`7bc10a9132ef…`) |
| Agent B | C1·C2·C6 및 P0-7 runtime identity 정책 수정; P0-7 9 tests PASS | `r7-evidence/r7-wave15-agent-b-execution-control/README.md` (`4d1b20ef5098…`) |
| Agent C | 독립 QA 21/21 PASS, C1–C7·동시성 counterexample 0, Wave14 controls 30/30 PASS | `r7-evidence/r7-wave15-agent-c-independent-qa/verification-report.json` (`86ab1a7b2390…`) |
| MAIN | C3 실패 회계·취소·자원초과, C4 evaluator counter 교차검증, C5 publish 순서 강제, C2 cross-parent ledger 결속, 요청서 재검증 | 이 디렉터리 |

## 2. 실행 통제 수정

- **C1**: `Sf1ExecutionApproval`이 command/request-package digest를 결속하고, 승인 command/claim/argument 불일치를 실행 전 거절.
- **C2**: approval digest를 ledger root에 영속 결속. system temp ledger는 `/tmp/betelgeuze-sf1c-approval-ledger-bindings`, 일반 경로는 `${XDG_STATE_HOME:-~/.local/state}/betelgeuze/sf1c-approval-ledger-bindings`에 기록. Agent C의 같은 부모 경로 반례와 MAIN의 서로 다른 부모 경로 반례 모두 호출 전 거절.
- **C3**: pre-call factory 실패는 `call_attempted=false` 행과 결과를 보존; `ScoringCallCancelled`는 `CANCELLED` 상태/CALL_CANCELLED 오류 코드로 회계; 성공 후 자원초과는 앞선 완료 호출·부분 결과를 보존한 채 publish.
- **C4**: 실제 호출이 있으면 native evaluator before/after가 모두 정수이며 `after - before == real_scorer_calls`여야 통과.
- **C5**: `publish_result`는 모든 예약 호출이 finalize되기 전에는 거절.
- **C6**: claim/call/approval에 request package, command, evaluator budget digest를 기록하고 mock 모드에서는 `MOCK_NOT_APPLICABLE`로 허위 값을 금지.
- **P0-7**: 실제 실행 모드에서는 `VERIFIED`만 허용, `MISMATCH`/`UNAVAILABLE`/`UNKNOWN`은 부작용 전 거절; synthetic/mock 모드의 `UNAVAILABLE`는 가시적으로 유지.

## 3. Wave 14 요청서 재검증

`python3 tools/r7/revalidate_sf1c_wave14_request.py` 결과:

- Wave 14 package 자체 manifest 6/6 일치, 원본은 수정하지 않고 동결.
- 현재 소스와의 pin drift: `external_real_scorer_entry.py`, `external_scoring_runner.py` (2건), verification-tool pin 1건.
- 따라서 기존 `build_sf1c_wave14_request.py --verify-only`는 의도대로 실패하며, **Wave 14 초안은 실행 금지**.
- 재검증 보고서: `r7-evidence/r7-sf1c-wave15-request-revalidation/revalidation-report.json` (`329958497ddb…`), 상태 `WAVE14_REQUEST_STALE_REVALIDATED`.
- 실행 통제 결함 8건은 해소되어 요청서 blocker 24건 중 16건이 남는다: 데이터 계약 9 blocker + 1 integration gap + 기타 top-level blocker 6건. 새 SF-1C 요청서는 남은 blocker 해소 후 별도로 생성해야 한다.

## 4. 회귀 결과

명령: `python3 -m pytest tests/unit/test_r7_*.py tests/integration/test_r7_*.py -q`

- **2006 passed, 1 skipped, 2 warnings in 131.39s (0:02:11)**
- 전체 로그: `pytest-full.log` (`2c36f510b1674c9130359f135a5232dc9d5a36ca382eb2fa7e171a3c3094e6dd`)
- 집중 통제 세트 63 passed: Wave14 controls 30, Wave15 controls 9, independent QA 21, MAIN integration 1, request revalidation 2.
- 데이터 계약 집중 세트 28 passed: 기존 data contract + Wave15 data contract + product bridge.
- 기존 Wave14의 8개 의도적 실패 테스트는 assertion 약화·skip 없이 모두 통과하며 소스 hash `c8fb3ac6…`가 유지된다.

## 5. 불변성 및 변경 범위

- Wave14 evidence manifest 25개 항목 재검증: **25/25 PASS, mismatch 0** (`wave14-evidence-check.tsv`).
- Wave15 baseline (481 files) 대비 변경 6개, 추가 8개 source/test/doc/tool 파일 (`changed-files.tsv`).
- 변경된 공유 소스: `external_real_scorer_entry.py` (`dfa86619…`), `external_scoring_runner.py` (`49f48bfe…`).
- 변경된 테스트: Wave6 integration, Wave4 ledger, Wave7 worker, Wave14 data contract; 추가 테스트 5개.
- Wave14 요청서·증거 디렉터리, SF-1B reentry, 과거 Wave 문서의 증거 해시는 수정하지 않았다.
- 문서 불일치 1건(`R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md`의 46-character 표기)은 감사 pin 보존을 위해 수정하지 않고 잔여 위험으로 기록했다.

## 6. 해석과 한계

실행 통제 8건과 P0-7은 synthetic/mock 검증을 통과했지만, 데이터 계약 9 blocker와 제품 통합 gap 1건은 여전히 열려 있다. 실제 product PocketDefinition, NativeScorerV1 runtime identity, 승인된 scorer identity/config/backend receipt, product context/pose 물질화는 아직 없다. 따라서 실제 SF-1C 채점은 승인 대상이 아니며, 전체 회귀 통과만으로 자동 승인되지 않는다.

누적 evaluator는 104회로 유지된다.
