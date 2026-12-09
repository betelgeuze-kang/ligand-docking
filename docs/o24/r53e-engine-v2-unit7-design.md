# Engine V2 이식 — 단위 07 최종 설계: 실행 트랜잭션 경계 (v5)

STATUS: DESIGN_CANDIDATE_FOR_REVIEW · 2026-12-09 · v5
SCOPE: 설계 문서만. 코드 구현은 별도 승인 전까지 금지.
BASIS: main `8d13dde6e` (단위 06 APPROVED). 계약: `selection_admission`, `selection_evidence`, `selection_external_log`, addendum `61646d290`.
REVISION NOTE: v5는 GPT 검토 회신의 요구 P1–P7을 반영했다. 각 항목은 §11–§15에 계약 문장으로 명시했고, 해석이 확실하지 않은 지점은 §17에서 재확인을 요청한다.

## 1. 목표

`search`/`search_short_range` 실행 경로를 **실행 권위 → 커밋 권위 → 투영 권위**의 단방향 트랜잭션으로 감싼다. 실행해도 되는가, 결과가 유효하게 커밋됐는가, 커밋된 결과가 외부에 올바르게 반영됐는가를 분리하고, 한 단계의 실패가 다음 단계의 판정을 오염시키지 않게 한다.

## 2. 권위 분리

| 권위 | 소유 데이터 | 판정 | 금지 |
|---|---|---|---|
| Execution | Envelope·Approval·Admission·RunIdentity·RunLease | 엔진 실행 허가 | 커밋 성공 대신 판정 |
| Commit | TokenClaim·receipt/ledger·canonical marker·저장 상태 | 결과 커밋 유효성 | 유효 실행 승인 발급 |
| Projection | 검증된 커밋 읽기·external log·중복 방지·reconcile | 외부 반영 정합성 | 커밋 생성·수정·무효화 |

- 의존 방향은 단방향이다. 투영은 커밋을 만들지 못하고, 외부 로그는 실행·커밋 상태의 원본 증거가 아니다.
- 최적화기·평가기·CLI/Python 확장도 같은 경계를 지킨다.

## 3. 용어·식별자

| 이름 | 정의 |
|---|---|
| `AdmissionToken` | 32바이트, 기존 타입 |
| `RunEnvelope` | schema `o24.engine_v2.selection_run_envelope/1.0.0`, canonical JSON |
| `SelectionApproval` | schema `o24.engine_v2.selection_approval/1.0.0`, canonical JSON |
| `envelope_sha256` | `H(domain ‖ 0x00 ‖ u64_be(len) ‖ envelope_bytes)` |
| `approval_sha256` | `H(domain ‖ 0x00 ‖ u64_be(len) ‖ approval_bytes)` |
| `RunIdentity` | `{ token, run_identity_sha256 }`, `run_identity_sha256 = H(domain ‖ token ‖ envelope_sha256 ‖ approval_sha256)` |
| `RunLease` | token lock + 소비된 admission + RunIdentity. 살아있는 동안만 엔진 실행 허가 |

`RunEnvelope` 필드(순서 고정): `schema_id, run_id`(`[A-Za-z0-9._-]{1,64}`, `'/'`·`".."` 금지), `token`(64 hex), `input_sha256`, `config_sha256`, `evaluator_id`, `evaluator_config_sha256`, `envelope_created_at`(RFC3339).

`SelectionApproval` 필드: `schema_id, envelope_file_sha256(64 hex), envelope_sha256(64 hex), approval_id, approved_at, authority`. **P4(파일 digest 결속)**: `envelope_file_sha256`는 승인자가 실제로 읽은 envelope **파일 바이트**의 digest다. 실행 시 (1) 제공된 envelope 파일 바이트 digest == `envelope_file_sha256`, (2) 그 바이트의 canonical 파싱 결과 `envelope_sha256` == `envelope_sha256` — 둘 다 일치해야 승인 유효. 파일이 바뀌면 승인이 무효화된다.

## 4. 진입 파이프라인 (고정 순서)

| # | 단계 | 실패 시 |
|---|---|---|
| 1 | envelope 파싱·버전·canonical 검증 | `ApprovalRejected`, 엔진 0, 미소비 |
| 2 | approval 파싱·파일 digest·envelope digest 결속 검증 | `ApprovalRejected`, 엔진 0, 미소비 |
| 3 | 입력·설정·evaluator digest 재계산 비교 | `ApprovalRejected`, 엔진 0, 미소비 |
| 4 | `RunIdentity` 확정 | `ApprovalRejected` |
| 5 | 레거시 V7 실행 아님 확인(§12) | `LegacyExecutionRefused`, 엔진 0, 미소비 |
| 6 | `EvidenceRoot::try_lock(token)` | `Blocked`, 엔진 0, 미소비 |
| 7 | `read_stored_evidence` + `admission_decision` | `AlreadyCommitted`/`RecoveredIncomplete`/`RecoveryRequired`/`CommitStateUnknown`/`ApprovalRequired` |
| 8 | claim 게시(create-new, `approval_sha256` 결속) + `admission.consume()` | `CommitStateUnknown`, 엔진 0 |
| 9 | `RunLease` 생성 후 엔진 실행(러너 주입) | `EngineFailed`/`EngineFixed64InvariantsViolated` |
| 10 | receipt → ledger → marker(SUCCESS) | `CommitStateUnknown`(커밋 실패) |
| 11 | token lock 해제(해제 실패는 커밋을 취소하지 않음) | 결과 유지 + 정리 오류 보고 |
| 12 | `project_verified_commit(token)` | 결과 유지 + `Deferred` 보고 |

8→9는 원자적이지 않다. claim 게시 후 엔진 호출 전 종료는 재시작 시 “소비됨, 증거 없음”으로 남고, 재실행 허가가 아니라 `RecoveredIncomplete`/수리 대상이다.

## 5. Admission 소비 계약

- 소비 기록은 **claim 게시**다. `TokenClaim::new(token, Some(approval_sha256))`를 `write_claim`(create-new)으로 게시한 뒤 `SelectionAdmission::consume()`을 호출한다.
- 이미 claim이 존재하면 새 실행을 시작하지 않는다. 판정의 단일 진실 공급원은 `read_stored_evidence`다.
- claim에는 run identity를 저장하지 않는다(스키마 1.0 고정). run identity는 approval digest를 통해 전이 결속된다: approval → envelope → input/config/evaluator.

## 6. RunLease

```rust
pub struct RunLease<'a> {
    root: &'a EvidenceRoot,
    token: AdmissionToken,
    identity: RunIdentity,
    admission: &'a SelectionAdmission, // consume 완료
    _lock: EvidenceLock,
}

impl RunLease<'_> {
    pub fn identity(&self) -> RunIdentity;
    pub fn engine_attempt(&self) -> EngineAttempt<'_>; // 유일한 엔진 진입 입구
}
```

- lease는 엔진 호출 동안만 살아있고, drop 시 lock이 풀린다. **commit은 lock 해제 뒤에도 유지된다.**
- 투영은 lease 해제 후 호출한다. lease 보유 중 투영은 같은 token lock 재획득으로 self-deferred가 되므로 금지한다(코드 구조로 강제: `run_selection_once`가 lease drop 후 투영).
- 러너 주입: `run_selection_once(request, |attempt| search_short_range(...))`. 테스트는 mock 러너 사용(evaluator 0콜). 기본 제품 경로는 여전히 `search_short_range`를 쓰며 단위 07은 **opt-in**이다.

## 7. 커밋 계약

- 성공: `receipt.json`(SearchReceipt canonical text) → `ledger.json`(row/pose digest·counts 요약) → `terminal-commit.json`(SUCCESS, `evidence_complete:true`, receipt/ledger digest 결속).
- 실패: `failure-ledger.jsonl` + `FAILED`/`ABORTED` marker(`evidence_complete` 정확히 기록). 실패 marker를 성공처럼 기록하지 않는다.
- 모든 문서는 create-new. 기존 파일 절대 덮어쓰기 금지.
- marker 게시 실패: claim은 남고 marker 없음 → 재시작 시 `RecoveredIncomplete`(게시 재시도만 허용). 손상 marker가 있으면 `CommitStateUnknown`.
- lock 해제 실패는 커밋 결과를 뒤집지 않는다(`Committed` + cleanup error).

## 8. 투영 계약

- 공개 API는 `project_verified_commit`(커밋된 증거만 투영)이다. raw append는 비공개.
- 존재하는 행과 같으면 `AlreadyPresent`, 다르면 `Deferred`(log 불변), torn tail이면 `Deferred`.
- 외부 로그는 실행·커밋 판정에 사용하지 않는다.

## 9. 재시작 상태 판정

| claim | marker | evidence | 판정 | 행동 |
|---|---|---|---|---|
| 없음 | 없음 | 없음 | `Pristine` → `Ready`(approval 있을 때) | 실행 |
| 없음 | 완전 | — | `Inconsistent` | `CommitStateUnknown` |
| 정상 | 없음 | receipt/ledger 존재 | `Incomplete` | `RecoveredIncomplete`(재실행 금지, marker 게시만) |
| 정상 | 없음 | 증거 없음 | `Incomplete` | `RecoveredIncomplete` |
| 정상 | 완전·결속 | 일치 | `Committed` | `AlreadyCommitted` |
| 정상 | 완전·불일치 | — | `Inconsistent` | `CommitStateUnknown` |
| 정상 | 손상/1.0 | — | `Unreadable` | `CommitStateUnknown` |
| 손상 | — | — | `Unreadable` | `CommitStateUnknown` |

## 10. 실패 주입 지점

| # | 시점 | 엔진 호출 | admission | 저장 흔적 | 재시작 판정 |
|---|---|---|---|---|---|
| 1 | approval 실패 | 0 | 미소비 | 없음 | 재시도 가능 |
| 2 | 입력 digest 불일치 | 0 | 미소비 | 없음 | 거부 유지 |
| 3 | 레거시 V7 감지 | 0 | 미소비 | 없음 | 거부 |
| 4 | lock 경합 | 0 | 미소비 | 없음 | `Blocked` |
| 5 | claim 게시 직후 종료 | 0 | 소비 기록 | claim만 | `RecoveredIncomplete` |
| 6 | 엔진 실행 중 kill -9 | 진행 | 소비 | claim만 | `RecoveredIncomplete`, 재실행 금지 |
| 7 | receipt 게시 후 종료 | 완료 | 소비 | claim+receipt | `RecoveredIncomplete` |
| 8 | marker 게시 전 종료 | 완료 | 소비 | claim+receipt+ledger | `RecoveredIncomplete` |
| 9 | 커밋 후 투영 실패 | 완료 | 소비 | 전부+marker | `AlreadyCommitted` + `Deferred` |
| 10 | 동시 2프로세스 | 1회 | 1회 | 단일 claim | 승자 `Committed`, 패자 `AlreadyCommitted` |

## 11. 거래 결과 모델 (P3·P5·P6)

```rust
pub enum TransactionOutcome {
    EngineCommitted { receipt_path, ledger_path, marker_path, receipt_sha256, ledger_sha256, record: JudgedTransactionRecord },
    EngineFixed64InvariantsViolated { rollback: RollbackReport, record: JudgedTransactionRecord }, // P6
    EngineAborted { record: JudgedTransactionRecord, reason: String },                            // P3: terminal_status 아님
    NotAttempted { reason: NotAttemptedReason, record: JudgedTransactionRecord },
}
```

- `JudgedTransactionRecord`: `{ token, outcome_class, admission_consumed: bool, evidence_persisted: bool, engine_calls: u64, terminal_status: Option<String>, receipt/ledger/marker digest, failure: Option<TransactionFailure> }`.
- **P3**: `aborted`는 `terminal_status`로 기록하지 않는다. `EngineAborted`는 `terminal_status=None`, `outcome_class="ABORTED"`, `evidence_persisted=false`이며, 성공 커밋으로 승격되지 않는다.
- **P5**: `evidence_persisted=false`는 성공이 아니다. `EngineCommitted`는 `evidence_persisted=true` + marker digest 존재가 모두 참일 때만 생성된다.
- **P6**: `engine_fixed64_invariants_violated`는 독립 종료 상태다. 엔진 실행 중 fixed64 불변식 위반이 탐지되면 success receipt를 만들지 않고, `CommitStateUnknown` + claim 소비 유지 + 증거 보존으로 종료한다. 이 상태를 `EngineFailed`로 축약하지 않는다.

## 12. 레거시 V7 실행 가드 (P1)

- 단위 07 트랜잭션은 Engine V2 경로(`search`/`search_short_range` + V2 evaluator)에만 적용한다.
- 다음 중 하나라도 참이면 실행 전에 `LegacyExecutionRefused`로 끝난다: (a) evaluator id/버전이 V7 계약을 가리킴, (b) 입력/설정에 V7 전용 필드가 존재, (c) envelope가 legacy layout을 선언. 판정은 fail-closed이며 엔진 0콜, admission 미소비.
- 근거: V7은 별도 실행 계약(`fixed64_*`)과 결속되어 있어, 같은 트랜잭션 안에 섞이면 커밋 권위가 두 계보로 갈라진다.

## 13. 구현 단위 계획 (P2, P0–P2)

| # | 단위 | 우선 | 내용 | 완료 조건 |
|---|---|---|---|---|
| 01 | 진입 계약 | P0 | envelope/approval 파서, 파일 digest 결속, RunIdentity | 단위 테스트 전부, 0콜 |
| 02 | 잠금·상태 | P0 | token lock + read_stored_evidence + admission 결정표 | 9임계 장애 중 1–4 통과 |
| 03 | claim·lease | P0 | claim 게시 + consume + RunLease + 러너 주입 | 강제 종료 5–8 재현 |
| 04 | 커밋 | P0 | receipt/ledger/marker + 결속 검증 | 결속 위반 거부, 손상 marker 시나리오 |
| 05 | 거래 결과 | P1 | TransactionOutcome/JudgedTransactionRecord | P3/P5/P6 케이스 |
| 06 | 투영·경계 | P1 | project_verified_commit 경유, lease 해제 후 투영 | 로그 lock/동시성 회귀 |
| 07 | pyo3 연결 | P2 | 명시 opt-in 함수 1개, 기본 경로 불변 | 기본 회귀 무변경 증거 |

각 단위는 독립 커밋/PR, main 기준 rebase, 이전 단위 완료 후 다음 착수. 대규모 리팩터·기본 경로 변경·과학 변경 금지.

## 14. 테스트 계획 (T07)

T07-1 approval 실패 → 0콜·미소비·파일 0. T07-2 정상 커밋 → receipt/ledger/marker 결속·log 1행·소비. T07-3 claim 직후 kill → `RecoveredIncomplete`·재실행 금지. T07-4 marker 전 kill → `RecoveredIncomplete`·게시만. T07-5 손상 marker → `CommitStateUnknown`. T07-6 동시 2프로세스 → 승자/패자. T07-7 로그 lock 점유 → `Committed` + `Deferred`. T07-8 V1/V7 흔적 root → fail-closed. T07-9 lock 해제 실패 → 커밋 유지. T07-10 기본 경로 회귀(opt-in 미사용). T07-11 `EngineAborted`가 성공으로 승격되지 않음. T07-12 fixed64 불변식 위반 → `EngineFixed64InvariantsViolated`·success receipt 0.

## 15. V1/V2 저장 경계

- evidence root는 `runs/<hex>/…`, `runs/locks/…`만 사용한다.
- root에 V1 레이아웃 흔적(V1 marker 파일명/비-1.1 receipt 형식)이 있으면 **fail-closed**로 `CommitStateUnknown`. 판정 규칙은 별도 상수·테스트로 고정한다.
- 디렉터리 fsync는 하지 않는다. 지원 범위는 “프로세스 장애 복구 트랜잭션”이며 전원 장애 내구성은 별도 설계다.

## 16. 모듈 경계

- 신규 모듈 `selection_run`: envelope/approval·`run_selection_once`·`RunLease`·`TransactionOutcome`·오류 매핑.
- 기존 `selection_evidence`/`selection_external_log`는 변경 없이 재사용. 공개 raw append 부재 유지.
- pyo3(`rust_engine_v2`) 연결은 별도 슬라이스(단위 07-07): 새 함수 1개(명시 opt-in), 기본 `docking_search_v2` 무변경.

## 17. 검토 요청 (P1–P7 해석 확인)

1. P1: V7 가드 판정 신호를 (a) evaluator id, (b) V7 전용 입력 필드, (c) envelope layout 중 어디까지로 볼지.
2. P3: `aborted`를 `outcome_class="ABORTED"`로 두고 `terminal_status=None`으로 기록하는 해석이 맞는지.
3. P5: `evidence_persisted=true` 판정 기준을 marker 게시 성공 + create-new receipt/ledger 존재까지로 볼지.
4. P6: fixed64 불변식 위반 시 `CommitStateUnknown` + claim 소비 유지가 맞는지(재실행 금지).
5. P7(단위 03/64-slot 연계): `selection_slots_from_fixed64`의 allocation 검증이 단위 07 진입 시 재사용되어야 하는 범위(`no_associated_simulation_failure`와의 관계)를 확인 요청.
6. receipt/ledger canonical text 생성 위치: crate 내 canonical writer(설계 선호) vs pyo3 JSON 재사용.
7. V1/V7 공유 판정 기준 파일명·검사 시점.

## 18. 승인 조건

- 본 설계 승인 후 §17 미결 항목을 확정한 개정판을 제출한다.
- 구현은 별도 승인 라운드에서만 착수한다. 기본 제품 경로(pyo3 `docking_search_v2`)는 이번 단위에서 변경하지 않는다.
