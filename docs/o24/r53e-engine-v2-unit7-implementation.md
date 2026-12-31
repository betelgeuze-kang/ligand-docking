# O24 Engine V2 단위 07 — 구현 기록 (초기 슬라이스)

상태: `IMPLEMENTED_LOCAL_VERIFIED` (PR CI 대기)
기준 main: `8d13dde6e698512fda1cd6508a90ec121004e392`

## 범위

구현: `selection_evidence_codec`(B1–B9) + `selection_run`(opt-in 트랜잭션, 진입 파이프라인 12단계).
미구현(설계상 P1/P2, 다음 슬라이스): `EngineAborted`·`EngineFixed64InvariantsViolated` outcome 발행(07-05), pyo3 opt-in 연결(07-07, GPT 보류), 실패/abort 증거 커밋 계약.

## 진입 파이프라인 (구현된 고정 순서)

| # | 단계 | 실패 결과 |
|---|---|---|
| 1 | envelope 파일 digest + canonical parse + approval 이중 digest | `NotAttempted(ApprovalRejected)`, 엔진 0, 미소비 |
| 2 | 입력·설정 digest를 **동일 데이터 객체**에서 재계산 비교 | `NotAttempted(ApprovalRejected)` |
| 3 | evaluator identity / V7 계약 가드 | `IdentityUnconfirmed` / `LegacyExecutionRefused` |
| 4 | `RunIdentity` 확정 | `NotAttempted(ApprovalRejected)` |
| 5 | token lock (커밋 검증까지 보유) | `Blocked` / `CommitStateUnknown` |
| 6 | 저장 상태 판정 (`read_stored_evidence`) | `Incomplete`→`StateUnknown`, `Inconsistent|Unreadable`→`CommitStateUnknown` |
| 7 | claim 게시(create-new) + admission `consume()` | AlreadyExists/IO → 엔진 0, 재판정·fail-closed |
| 8 | 1회 엔진 실행 | `EngineFailed` (claim 유지, marker 없음) |
| 9 | receipt → ledger → marker(1.1.0 SUCCESS, create-new) | `CommitStateUnknown` |
| 10 | lock 보유 상태에서 구조(reader)+의미(codec) 재검증 | `CommitStateUnknown` |
| 11 | lock 해제 | 커밋 유지 |
| 12 | `project_verified_commit` | 커밋 유지 + `Deferred` |

## 저장 문서 (codec 소유)

- `receipt.json`: schema, `evaluator_id`, `evaluator_config_sha256`, `input_sha256`, `config_sha256` — codec가 의미 결속(B8)을 검증하는 최소 정본.
- `ledger.json`: schema, `receipt_file_sha256`, `search_receipt_sha256`(엔진 receipt digest), `evaluator_call_count` — marker가 ledger 파일 digest를 결속.
- `terminal-commit.json`: 기존 1.1.0 marker 그대로(변경 없음).
- claim 1.0 스키마 변경 없음: `approval_sha256`이 `RunIdentity` 결속의 단일 저장 앵커.

## 검증

- codec 단위 테스트 14: canonical 거부(CRLF·uppercase·trailing), B1–B9 각 불일치, identity 결정성.
- `selection_run` 단위 테스트 15: approval·digest·identity·legacy 거부, lock 차단, claim-only `StateUnknown`, 손상 marker `CommitStateUnknown`, 정상 커밋+투영 1회, replay `AlreadyCommitted`(엔진 0), 엔진 실패 후 재실행 차단, claim 게시 실패, 투영 Deferred(커밋 유지), receipt 교체 replay 차단, identity 기록.
- crate 전체: **211 passed / 0 failed** (lib 104), fmt·clippy(`-D warnings`) PASS.
- evaluator 호출 0(제품 경로 미연결, fake engine은 단위 테스트 내부).

## 경계·한계

- 공개 API `run_selection_once`는 존재하지만 기본 제품 경로·PyO3에서 호출하지 않는다(0곳).
- 침묵 재시도 없음: `EngineAttempt`는 1회용 함수 인자로 모델링.
- 프로세스 장애 복구만 지원(전원 장애 내구성 제외, 디렉터리 fsync 없음).
- `EngineAborted`/`EngineFixed64InvariantsViolated`는 outcome enum에만 존재하고 아직 발행되지 않음(07-05).

## 07-05 엔진 정지 outcome (후속 슬라이스)

- `EngineStop { Failed(TransactionFailure), Aborted(String), Fixed64InvariantsViolated(RollbackReport) }` 도입.
- `TransactionOutcome`에 `EngineAborted`·`EngineFixed64InvariantsViolated` 발행: 엔진 1회 시도 후 claim 유지, marker/receipt/ledger **미기록**, `evidence_persisted=false`, `terminal_status=None`.
- shipped 경로는 `search_short_range` 오류를 `EngineStop::Failed`로 매핑(동작 불변). abort/fixed64 신호는 엔진 계약이 제공할 때만 발생.
- 테스트: abort → claim 유지·재시작 StateUnknown, fixed64 → 증거 미기록.

## 07-06 잔여 실패 경계

| 경계 | 테스트 | 결과 |
|---|---|---|
| #7 kill -9 (엔진 실행 중) | `a_killed_engine_holder_leaves_the_claim_and_blocks_restart` | claim 생존, kernel lock 자동 해제, 재시작 `StateUnknown`, 엔진 0 |
| #8 receipt 게시 후 종료 | `a_receipt_without_a_marker_after_a_crash_is_commit_state_unknown` | `StateUnknown`, receipt 보존, marker 없음 |
| #11 동시 2프로세스 | `two_processes_contend_for_one_token_and_only_one_engine_runs` | 정확히 1 프로세스 `EngineCommitted`, 패자 `Blocked`/`AlreadyCommitted` |
| #5 확장: commit 없는 evidence | `evidence_without_a_commit_blocks_execution` | 엔진 전 거부 |
| #9 marker 게시 중 종료 | `a_lost_ledger_after_commit_is_commit_state_unknown` 등 reader 테스트 | `CommitStateUnknown`, 엔진 0 |
| lock 해제 실패 | NOT_OBSERVABLE | `unlock` 실패를 강제할 수단 없음(close 시점 kernel 보장) — 문서화 |

- `selection_run` 테스트 **25**, crate 전체 **220 passed / 0 failed**, fmt·clippy PASS.

## 07-07 PyO3 opt-in 연결

- `rust_engine_v2/src/docking_v2.rs`에 `selection_transaction_run(...)` pyfunction 추가.
  - 인자: `docking_search_v2`와 같은 18개 배열 + `search_config`/`short_range_config` + `envelope_path`/`approval_path`/`evidence_root`.
  - `docking_search_v2`의 입력 조립부를 `build_selection_input(...)`으로 추출해 두 함수가 **같은 입력 계약**을 사용한다. 기존 함수의 조립→사전 검증 순서는 그대로다.
  - 요청 조립은 파일 바이트를 정본 코덱(`RunEnvelope::parse`, `SelectionApproval::parse`)으로만 해석하고, `RunRequest { envelope, envelope_file_bytes, approval, input, config }`를 만든 뒤 `py.allow_threads` 안에서 `run_selection_once`를 **1회** 호출한다.
  - 반환 dict: `outcome` + `record`(소비/claim/엔진 시도·콜수/evidence_persisted/terminal_status/run identity/receipt·ledger·marker digest/cleanup) + 실패 시 `failure_kind`/`failure_detail`, abort 시 `reason`, fixed64 시 `rollback_detail`.
  - **기본 경로 무변경**: `docking_search_v2`는 transaction을 호출하지 않는다. opt-in은 이 함수를 명시적으로 호출할 때만 발생하며, 판정·순서·lock·marker 로직은 전부 `selection_run`이 소유한다(PyO3는 얇은 어댑터).
- 검증: `rust_engine_v2` `cargo check --offline --locked` PASS, `cargo clippy -- -D warnings` PASS, `cargo fmt --check` PASS.
- 한계: 이 함수는 아직 배포/CI 제품 경로에 연결하지 않는다(07-07 범위 = opt-in 호출 표면). EngineAborted/Fixed64 outcome은 엔진 계약이 해당 신호를 제공할 때만 발생한다.
