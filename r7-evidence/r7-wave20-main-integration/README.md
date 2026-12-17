# Wave 20 MAIN 통합 결과 — G6 증거 의미 검증과 승인 전후 분리

이 디렉터리는 Wave 20 MAIN 작업의 정적 통합 증거입니다. 실제 승인·실행·채점·분자 계산은 없습니다.

## 결과 요약

- **G6 외부 증거 계약 (Agent A)**: 스키마·버전, finding별 정확한 증거 class/승인 범위, `APPROVED`·`PRE_APPROVAL`·`PASS` 상태, target/candidate/input identity, origin, 유효기간·철회 여부, receipt/file hash를 hash 일치와 별개로 검증한다. 기본 계약은 9 findings/16 evidence records이며, MAIN은 `PRODUCT-INTEGRATION-001`을 승인 후(post-execution) 검증으로 분리해 **8 findings/14 evidence records**만 승인 전 G6에 요구한다. 증거 파일 hash가 맞아도 의미 계약이 틀리면 거절한다.
- **Runtime closure 연결 (Agent B)**: Wave 19 readiness 보고서(21 rows: unconfirmed 4, blocking 5)를 해시 `c64465bf...`로 동결·검증하고, 별도 후속 verification receipt/closure mapping으로 9개 역사 항목의 종결을 검증한다. 실제 후속 증거는 없으므로 실제 G6 runtime 상태는 `MISSING_RUNTIME_CLOSURE_EVIDENCE`다.
- **승인 전후 분리 (MAIN)**: `PRODUCT-INTEGRATION-001`은 승인된 실행과 `ProductBridgeResult`가 있어야 종결되므로 승인 전 G6에서 제외하고 `POST_EXECUTION_DEFERRED`로 표시한다. 이는 finding 종결이나 실행 승인이 아니며, 승인 전 evidence가 실행 권한을 부여하지 않는다. 순환 의존성은 없다.
- **실제 저장소 상태**: `DRAFT_BLOCKED`, 유일한 미충족 생성 조건은 G6다. 신규 요청서 없음, 승인 없음, 실행 권한 없음. Wave 14 요청서는 여전히 stale/non-executable이다. 새 출력이 Wave 14–19 역사 증거 디렉터리 하위에 생성되지 않도록 `HISTORICAL_EVIDENCE_ISOLATION`으로 거절한다.
- **요청서 생성기**: 합성 fixture에서 8 pre-approval findings + 9 runtime closures가 유효할 때만 `READY_FOR_APPROVAL` 요청서를 생성하며 `approval_issued=false`, `execution_authorized=false`, `single_use=true`를 유지한다. 역사 경로 출력과 기존 출력 덮어쓰기를 거절한다.
- **데이터 계약**: 9 open (8 blocker + 1 gap), 6 closed, 116 provenance rows (58/33/21/4). Wave 20 신규 closure 0건, 실제 제품/권위 객체 생성 0건.

## 독립 검증

- Wave 20 신규 테스트: **282 passed** — MAIN 13, Agent A 82, Agent B 42, Agent C 145 (31 test functions, no skip/xfail).
- Wave 19+20 targeted 8 files: **339 passed** in 9.68 s, exit 0.
- Full R7 union (`tests/unit/test_r7*.py` + `tests/integration/test_r7*.py`): **2465 passed, 1 skipped, 2 warnings** in 146.54 s, exit 0 (`pytest-union.log`).
- Agent C 역사 증거 스냅샷: 36 dirs / 220 files / 5,667,780 bytes, `ok=true`, Wave 14–18는 Wave 19 스냅샷과 일치, manifest `ccd46498...`.
- Wave 20 baseline: 511/511 일치, 변경 0건 (`14b09892...`). 기존 Wave 14–19 증거·공유 소스·테스트는 수정하지 않았다.
- Agent C 최종 재인증: baseline/A/B/lifecycle/C manifest 5개·557행 0 불일치. 최종 C manifest `a1b0e04cf8612750f2fc39bfda50238d05140e9daaf0235c9dd73fdfa46a7960` (23 entries). Agent C는 MAIN integration manifest를 인증 대상에서 제외(순환 provenance 방지); MAIN integration manifest는 이 디렉터리 자체 manifest와 독립 심의에서 검증한다.

## 입력과 해시

| 입력 | SHA-256 |
|---|---|
| Wave 20 baseline `FILE-SHA.tsv` | `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd` |
| Agent A evidence manifest | `e7e1cfd4a9982f6157cc23af14fd1b7d14e74199cca9ee17ce16433cfd4fc757` |
| Agent B evidence manifest | `57079508f09b6ff073ca487016f33a34b89dd07f0bd3fb1fbb22d5a2e591a635` |
| Agent C evidence manifest (final) | `a1b0e04cf8612750f2fc39bfda50238d05140e9daaf0235c9dd73fdfa46a7960` |
| MAIN lifecycle evidence manifest | `f23a4d74ecf363545be1f084ca03aa0656911149aa8007be5a25ff837620cceb` |
| MAIN lifecycle tool | `938dea4ba8e866d0dbe2139dbee03fd095a949d8f59add9a75a1598774048d7a` |
| Agent A tool / test | `654aff32...` / `51574aaa...` |
| Agent B tool / test | `e16d1f86...` / `4f9ce53b...` |
| Agent C test | `9a798f67...` |
| MAIN test | `0097f877...` |

## 파일

- `verification-report.json` — 통합 검증 상세와 해시
- `evidence-manifest-check.tsv` — Wave 20 manifest 행별 일치 검사
- `changed-files.tsv` — Wave 20 신규 소스/테스트/문서 및 manifest 목록
- `pytest-union.log` — 전체 R7 회귀 로그
- `no-execution-statement.md` — 실행 없음 선언
- `FILE-SHA.tsv` — 이 디렉터리 산출물 manifest

## 게이트

| Gate | 상태 |
|---|---|
| Wave 19 independent review | ACCEPTED_FOR_SYNTHETIC_SCOPE |
| Wave 20 development | SUBMITTED_FOR_INDEPENDENT_REVIEW |
| G6 external evidence | BLOCKED_EXTERNAL_EVIDENCE_NOT_VALID |
| G6 runtime closure | MISSING_RUNTIME_CLOSURE_EVIDENCE |
| 요청서 lifecycle | DRAFT_BLOCKED (G6 미충족) |
| 요청서 생성기 | 구현 완료 — 합성 검증만 |
| SF-1C 실행 승인 / 실제 채점 | NOT_AUTHORIZED |
| SF-1B 추가 재진입 | PROHIBITED |
| R7-1C / R8 / Production | HOLD |
| 누적 evaluator | 104회 유지 |
