# Engine V2 이식 — 단위 07 최종 설계: 실행 트랜잭션 경계 (v6)

STATUS: DESIGN_REVISION_FOR_FINAL_APPROVAL · 2026-12-09 · v6
SCOPE: 설계 문서만. Rust/Python 구현·기본 제품 경로 변경·과학 실행·실제 evaluator 호출 금지.
BASIS: main `8d13dde6e` (단위 06 APPROVED), v5 `2fd6cac61`, GPT v5 검토 (DESIGN HOLD / ARCHITECTURE APPROVED).
REVISION NOTE: v6는 검토 결정 §17-1..7과 P0-A..P0-F, 작업 지시 1–17을 반영한다. 코드 변경 0, evaluator 호출 0.
FINAL NOTE: v6.1은 GPT 최종 판정(DESIGN_V6.1_WITH_DECISIONS = APPROVED, DESIGN_REVIEW = CLOSED, REMAINING_DESIGN_DECISIONS = 0)로 승인됐다. 헌장 정규화 §26을 반영했다.
V6.1 NOTE: GPT v6 판정(DESIGN_V6 HOLD, REQUIRED_REVISION=V6.1_CONTRACT_CORRECTION, REMAINING_DESIGN_P0=G,H,I)에 따라 §3.1·§5.1·§9·§10·§6·§8을 정정했다(§23·§24).

## 1. 목표

`search`/`search_short_range` 실행을 실행 권위 → 커밋 권위 → 투영 권위의 단방향 트랜잭션으로 감싼다. 실행 허가, 커밋 유효성, 외부 반영 정합성을 분리하고, 한 단계의 실패가 다음 단계의 판정을 오염시키지 않게 한다.

## 2. 권위 분리

| 권위 | 소유 데이터 | 판정 | 금지 |
|---|---|---|---|
| Execution | Envelope·Approval·Admission·RunIdentity·RunLease | 엔진 실행 허가 | 커밋 성공 대신 판정 |
| Commit | TokenClaim·receipt/ledger·marker·저장 상태 | 커밋 유효성 | 유효 실행 승인 발급 |
| Projection | 검증된 커밋 읽기·external log·중복 방지 | 외부 반영 정합성 | 커밋 생성·수정·무효화 |

- 투영은 커밋을 만들지 못한다. 외부 로그는 실행·커밋 판정의 원본이 아니다.
- 최적화기·평가기·CLI/Python 확장도 같은 경계를 지킨다.

## 3. 식별자·결속

| 이름 | 정의 |
|---|---|
| `envelope_sha256` | `H(domain ‖ 0x00 ‖ u64_be(len) ‖ envelope_bytes)` |
| `envelope_file_sha256` | 제공된 envelope **파일 바이트**의 `H`(파일 digest) |
| `approval_sha256` | `H(domain ‖ 0x00 ‖ u64_be(len) ‖ approval_bytes)` |
| `RunIdentity` | `{ token, run_identity_sha256 = H(domain ‖ token ‖ envelope_sha256 ‖ approval_sha256) }` |

`RunEnvelope`: `schema_id, run_id([A-Za-z0-9._-]{1,64}, '/'·'..' 금지), token(64 hex), input_sha256, config_sha256, evaluator_id, evaluator_config_sha256, envelope_created_at(RFC3339)`.
`SelectionApproval`: `schema_id, envelope_file_sha256, envelope_sha256, approval_id, approved_at, authority`.

**P0-F(승인 신뢰 모델)**
- envelope은 **한 번 읽은 동일 바이트**로 `envelope_file_sha256`과 canonical `envelope_sha256`을 모두 검증한다.
- 엔진이 사용하는 입력·설정은 digest를 계산했던 **동일 데이터 객체**여야 한다(재읽기·재파싱 금지).
- `authority` 문자열은 승인 권한의 증명이 아니다. v6의 신뢰 모델은 **신뢰된 로컬 호출자(trusted local caller)**이며, 서명·인증 서버는 이번 단위 범위가 아니다. 이 한계를 문서와 결과 레코드에 명시한다.
- **RunIdentity 결속**: claim에는 저장하지 않는다(스키마 1.0 고정). receipt/ledger/marker는 `RunIdentity`를 직접 저장하지 않고, marker의 receipt/ledger digest + claim의 `approval_sha256`을 통해 전이 검증한다(replay·recovery 시 동일 절차).
- **엔진 receipt identity와 저장 파일 digest 분리**(지시 14): `SearchReceipt`의 digest(engine identity)와 저장된 `receipt.json` 바이트 digest는 별개 필드로 기록한다. marker는 저장 파일 digest를 결속한다.

### 3.1 구조적 결속 vs 의미적 결속 (P0-G)

v6 §7의 `evidence_persisted` 정의는 **기존 reader가 의미적 결속까지 검증한다고 가정한 오류**가 있었다. 기준 main의 `marker_bound_to_evidence`(`src/selection_evidence.rs:507-519`)는 receipt/ledger **저장 바이트**가 marker digest와 일치하는지만 본다.

| 검증 | 담당 | 내용 |
|---|---|---|
| 구조적 결속 | 기존 reader(단일 진실 공급원) | claim–approval digest, marker schema, marker–token, 저장 파일 digest |
| 의미적 결속 | 신규 codec(`selection_evidence_codec`) | canonical decoding, receipt/ledger 의미 검증, RunIdentity·실행 결과 대응 |
| 판정 | `selection_run` | 두 검증 **모두** 성공해야 `evidence_persisted=true` |

- 기존 reader는 변경·완화하지 않는다. claim 1.0·marker 1.1 스키마 변경도 요구하지 않는다.
- RunIdentity 결속은 기존 필드 조합으로 증명 가능한지 먼저 확인하고, 불가능하면 **구현 승인 전 별도 판단**한다(추측 상수·임의 필드 추가 금지).
- codec의 필드 배치·직렬화 세부는 구현 승인 라운드에서 확정하되, **책임 분리는 지금 확정**한다.

## 4. 진입 파이프라인 (고정 순서)

| # | 단계 | 실패 시 |
|---|---|---|
| 1 | envelope 1회 읽기·파일 digest·canonical digest 검증 | `ApprovalRejected`, 엔진 0, 미소비 |
| 2 | approval 파싱·이중 digest 결속 검증 | `ApprovalRejected`, 엔진 0, 미소비 |
| 3 | 입력·설정·evaluator digest 재계산 비교 | `ApprovalRejected`, 엔진 0, 미소비 |
| 4 | evaluator identity 확정 확인(§12.2) | `NotAttempted(IdentityUnconfirmed)` |
| 5 | `RunIdentity` 확정 | `ApprovalRejected` |
| 6 | V7 실행 계약 가드(§12.1) | `LegacyExecutionRefused`, 엔진 0, 미소비 |
| 7 | `EvidenceRoot::try_lock(token)` | `Blocked`, 엔진 0, 미소비 |
| 8 | `read_stored_evidence` + admission 결정표 | 상태별 결과(§9) |
| 9 | claim 게시(§10) + 소비 판정 | `CommitStateUnknown`, 엔진 0 |
| 10 | `RunLease` 생성 → `EngineAttempt` 1회 엔진 실행 | `EngineFailed`/`EngineFixed64InvariantsViolated` |
| 11 | receipt → ledger → marker(1.1.0 SUCCESS) | `CommitStateUnknown`(커밋 실패) |
| 12 | marker 재검증·증거 재검증 완료 후 token lock 해제 | 커밋 유지 + cleanup 오류 보고 |
| 13 | `project_verified_commit(token)` | 커밋 유지 + `Deferred` |

**P0-A(lock 수명)**: token lock은 8~12 전체(상태 판정 → claim → 엔진 실행 → 커밋 검증)를 소유한다. 엔진 실행 종료만으로 해제하지 않는다. 해제는 marker 게시 및 저장 증거 재검증 **완료 후**다. 투영은 해제 후.

9→10은 원자적이지 않다. claim 게시 후 엔진 호출 전 종료는 재시작 시 “소비됨, 증거 없음”이며 재실행 허가가 아니다.

## 5. Admission 소비 계약

- 소비 기록은 claim 게시다. `TokenClaim::new(token, Some(approval_sha256))` 게시 후 `SelectionAdmission::consume()`.
- claim이 이미 있으면 새 실행 없음. 판정 단일 진실 공급원은 `read_stored_evidence`.
- **P0-E(claim 게시 실패)**: `write_new`는 `create_new → write_all → sync_all`이라 `Err`가 “claim 없음”을 뜻하지 않는다. 게시 결과를 `Written / AlreadyExists / IoError / Unverifiable`로 구분한다.
  | 결과 | 행동 |
  |---|---|
  | Written | 소비 확정 후 진행 |
  | AlreadyExists | 엔진 진입 금지, 저장 상태 재판정 |
  | IoError | 엔진 진입 금지, lock 내부에서 증거 재검사 |
  | Unverifiable | `CommitStateUnknown`, fail-closed |
- 소비 여부를 확정할 수 없으면 `false`로 강제 기록하지 않고 `Consumed / NotConsumed / Unknown` 내부 판정을 쓴다.

### 5.1 DurableClaimState (P0-H)

```rust
pub enum DurableClaimState { Present, Absent, Unknown }
```

- `Present` = 지원 장애 모델 내에서 **유효한** claim(파싱·내용 검증 통과)이 저장돼 있음. 손상된 claim 파일의 존재는 `Present`가 아니다.
- `Absent` = 유효 claim 부재를 확인.
- `Unknown` = I/O 오류·게시 흔적 불확정 등으로 존재/부재를 단정할 수 없음. `false`로 기록 금지.

| 상황 | DurableClaimState | 근거 |
|---|---|---|
| 읽지 않았음(승인 거부로 상태 미조회) | `Unknown` | 조회 전 단정 금지 |
| claim 파일 없음 확인 | `Absent` | 존재 확인 |
| 정상 claim 파싱·내용 검증 통과 | `Present` | 유효 소비 기록 |
| claim 파일 존재하나 파싱·검증 실패 | `Unknown` | 손상 파일 ≠ 유효 소비 |
| claim 읽기 I/O 오류 | `Unknown` | I/O 오류 |
| claim token·approval 불일치 | `Unknown` | 불일치 ≠ 부재 |

## 6. RunLease / EngineAttempt (P0-B)

```rust
pub struct RunLease<'a> { /* lock + identity + admission */ }

impl<'a> RunLease<'a> {
    pub fn identity(&self) -> RunIdentity;
    pub fn engine_attempt(&mut self) -> EngineAttempt<'a>; // 1회 소비, 재발급 불가
}

pub struct EngineAttempt<'a> { /* !Clone, !Copy */ }
```

- lease는 **커밋 검증 완료까지** lock을 보유한다. EngineAttempt만 엔진 실행 권한을 가지며 `&mut self`로 1회 소비된다.
- EngineAttempt는 `Clone`/`Copy` 없음. **발급과 실제 엔진 실행 권한 모두 1회 소비**된다. 오류 반환 후 재발급 없음.
- 살아 있는 EngineAttempt는 lease(=token lock) 유효 수명 밖에서 엔진을 실행할 수 없다(타입·구조로 강제).
- 실제 제품 실행 호출은 crate 내부가 제어하고, mock 주입은 내부 테스트 경계로 제한한다. generic `run_selection_once(request, runner)` 공개 API는 두지 않는다.
- 기존 비트랜잭션 `search` API는 유지한다. “RunLease 유일 진입점” 보장은 **단위 07 opt-in 트랜잭션 내부에 한정**하며, 전체 Engine V2 실행을 통제한다고 기록하지 않는다.

## 7. 커밋 계약

- 성공: `receipt.json` → `ledger.json` → `terminal-commit.json`(1.1.0, SUCCESS, `evidence_complete:true`, receipt/ledger digest 결속).
- **marker schema 1.1.0만 사용**하고 완화하지 않는다. **불완전 evidence에 대한 marker 게시는 이번 단위에서 금지**(자동 복구 커밋 금지). 실패·abort 증거의 정식 커밋도 별도 계약 전까지 비활성.
- `evidence_persisted=true`는 파일 존재가 아니라 **구조적 검증(기존 reader) AND 의미적 검증(codec) 동시 성공**을 의미한다(§3.1, §26-1).
- 모든 문서 create-new. 덮어쓰기 금지. lock 해제 실패는 커밋을 뒤집지 않는다.

## 8. 투영 계약

- 공개 API는 `project_verified_commit`만. raw append 비공개.
- 같으면 `AlreadyPresent`, 다르면 `Deferred`(log 불변), torn tail이면 `Deferred`.
- 외부 로그는 판정에 사용하지 않는다.
- 투영 진입은 단위 07의 의미적 검증(P0-G codec 검증 포함)을 우회하지 못한다. 구조 검증만 통과한 행을 외부에 반영하지 않는다.

## 9. 재시작 상태 판정 (P0-C)

| claim | receipt/ledger | marker | 판정 | 허용 행동 |
|---|---|---|---|---|
| 없음 | 없음 | 없음 | `Ready`(approval 있을 때) | 실행 |
| 없음 | receipt/ledger 존재 | 없음/완전 | `Inconsistent` | `CommitStateUnknown`(자동 실행·자동 커밋 금지) |
| 없음 | — | 완전 | `Inconsistent` | `CommitStateUnknown` |
| 있음 | 없음 | 없음 | `Incomplete` | **실행 금지, 증거 보존** |
| 있음 | receipt만 | 없음 | `Incomplete` | 실행 금지, 수리 대상(자동 게시 없음) |
| 있음 | receipt+ledger | 없음 | `Incomplete` | 실행 금지, 완전성·정체성 검증 대상 |
| 있음 | 완전 | 정상·결속 | `Committed` | 저장 결과 재사용(`AlreadyCommitted`) |
| 있음 | — | 손상/1.0 | `Unreadable` | `CommitStateUnknown` |

`RecoveredIncomplete`는 복구 완료·재실행 허가를 의미하지 않는다. 자동 marker 재게시는 이번 단위 기본 범위에서 제외한다.

## 10. 거래 결과 모델 (P0-D)

```rust
pub enum TransactionOutcome {
    EngineCommitted        { record: JudgedTransactionRecord, /* digests */ },
    AlreadyCommitted       { record: JudgedTransactionRecord, /* 기존 커밋 */ },
    EngineFailed           { record: JudgedTransactionRecord, failure: TransactionFailure },
    EngineAborted          { record: JudgedTransactionRecord, reason: String },
    EngineFixed64InvariantsViolated { record: JudgedTransactionRecord, rollback: RollbackReport },
    CommitStateUnknown     { record: JudgedTransactionRecord, failure: TransactionFailure },
    NotAttempted           { record: JudgedTransactionRecord, reason: NotAttemptedReason },
}
pub enum NotAttemptedReason { ApprovalRejected, IdentityUnconfirmed, LegacyExecutionRefused, Blocked, StateUnknown, PreconditionFailed }
```

| 상황 | outcome_class | terminal_status | evidence_persisted |
|---|---|---|---|
| 정상 성공 커밋 | SUCCESS | SUCCESS | true |
| 미커밋 abort(P3) | ABORTED | None | false |
| 완전한 실패 증거 커밋(차기) | FAILED | FAILURE | true |
| fixed64 불변식 위반(P6) | CONTRACT_VIOLATION | None | false |
| 커밋 판정 불능 | UNKNOWN | None | false |
| 엔진 미실행 | NotAttempted | None | false |

`JudgedTransactionRecord`(P0-D·H·I): `admission_consumed_this_call: Consumed/NotConsumed/Unknown`, `durable_claim: DurableClaimState`, `engine_attempts_this_call: u8`(0/1), `evaluator_calls: u64`, `evidence_persisted: bool`, `terminal_status: Option<String>`, digest 필드.

**P0-I (replay 고정)**: 독립 `AlreadyCommitted` 변형을 채택한다.

| 필드 | 신규 성공 | 성공 커밋 replay |
|---|---|---|
| Outcome | `EngineCommitted` | `AlreadyCommitted` |
| 이번 호출 소비 | Consumed | NotConsumed |
| 저장 claim | Present | Present |
| 엔진 실행 횟수 | 1 | 0 |
| Evaluator 호출 | 실제 횟수 | 0 |
| evidence_persisted | true | true |
| terminal_status | SUCCESS | SUCCESS |

미커밋 `EngineFailed`는 `FAILED / terminal_status=None / evidence_persisted=false`로 매핑한다.

**비성공 marker replay 매핑(§26-2)**: 기존 커밋된 비성공 marker를 재진입한 경우 `AlreadyCommitted`로 반환하고, `terminal_status`는 저장 marker 값을 그대로 보고한다. 성공으로 승격하지 않는다.

| 저장 marker | replay outcome | terminal_status | 이번 호출 소비 | 엔진 횟수 | evidence_persisted |
|---|---|---|---|---|---|
| SUCCESS 1.1 | `AlreadyCommitted` | SUCCESS | NotConsumed | 0 | true |
| FAILED 1.1 | `AlreadyCommitted` | FAILURE | NotConsumed | 0 | true |
| ABORTED 1.1 | `AlreadyCommitted` | ABORTED | NotConsumed | 0 | true |

FAILED/ABORTED replay는 “실패 결과의 저장 증거를 확인했다”는 의미이며 성공 실행이 아니다. 엔진이 이미 호출된 상태를 `NotAttempted`로 반환하지 않는다.

## 11. 실패 주입 지점

| # | 시점 | 엔진 호출 | admission | 저장 흔적 | 재시작 판정 |
|---|---|---|---|---|---|
| 1 | approval 실패 | 0 | 미소비 | 없음 | 재시도 가능 |
| 2 | digest 불일치 | 0 | 미소비 | 없음 | 거부 유지 |
| 3 | V7 계약 감지 | 0 | 미소비 | 없음 | 거부 |
| 4 | lock 경합 | 0 | 미소비 | 없음 | `Blocked` |
| 5 | claim 게시 중 I/O 실패 | 0 | 불확정 | claim 조각 가능 | lock 내 재검사, `CommitStateUnknown` |
| 6 | claim 직후 종료 | 0 | 소비(또는 불확정) | claim만 | `Incomplete`, 실행 금지 |
| 7 | 엔진 실행 중 kill -9 | 진행 | 소비 | claim만 | `Incomplete`, 재실행 금지 |
| 8 | receipt 게시 후 종료 | 완료 | 소비 | claim+receipt | `Incomplete`, 수리 대상 |
| 9 | marker 게시 전 종료 | 완료 | 소비 | claim+receipt+ledger | `Incomplete`, 검증 대상 |
| 10 | 커밋 후 투영 실패 | 완료 | 소비 | 전부+marker | `Committed` + `Deferred` |
| 11 | 동시 2프로세스 | 1회 | 1회 | 단일 claim | 승자 `EngineCommitted`, 패자 `Blocked` **또는** `AlreadyCommitted`(시점에 따라 결정적 보고) |

## 12. V7/V2 경계

### 12.1 실행 계약 가드 (P1 확정)
a/b/c 모두 검사하되 **문자열 검색 금지**, 실행 계약 기준으로 판정한다.

| 판정 신호 | 처리 |
|---|---|
| 명시적 V7 evaluator 실행 계약 | 거부 |
| V7 전용 실행 설정·입력 schema | 거부 |
| V7 legacy envelope layout | 거부 |
| V2 내부 `V7Control` 후보 출처 | 허용 |
| V2 fixed64 allocation 사용 | 허용 |
| 알 수 없는 실행 schema·evaluator 계약 | 거부(fail-closed) |

### 12.2 generic evaluator identity (지시 3)
`search(input, config, evaluator)`는 `CUSTOM_EVALUATOR_ID`와 `[0;32]` config digest를 쓴다(출처: `src/search.rs:28-34`). 즉 generic evaluator의 identity가 확정되지 않는다. 제품 트랜잭션은 identity 미확정 시 `NotAttempted(IdentityUnconfirmed)`로 거부하며, evaluator digest를 위조·대체하지 않는다.

## 13. 64-slot 검증 재사용 (P7 확정)

| 검증 대상 | 책임 모듈 |
|---|---|
| allocation 구조 정합성 | `selection_slots`(`selection_slots_from_fixed64`) |
| 후보 출처 의미 대응 | `selection_correspondence` |
| 실제 실행 실패·결과 판정 | 실행 엔진 + 트랜잭션 경계 |

단위 07은 64-slot 검증을 **중복 구현하지 않는다**. `no_associated_simulation_failure`의 원본 정의는 현재 저장소에서 확인되지 않는다(grep 0). v6는 이를 **NOT_VERIFIED**로 표시하고, legacy 계약 저장소에서 원문 확인 후 v7 또는 구현 승인 시 반영한다.

## 14. 저장 경계 (V1/V7)

| 검사 | 시점 | 소유 |
|---|---|---|
| 실행 schema·V7 계약 | claim·token lock 이전 | `selection_run` |
| evidence root 형식(V1 layout) | 승인 후 root 초기화 | `selection_evidence` |
| token별 저장 상태 | token lock 획득 후 | 기존 `read_stored_evidence` |
| receipt/ledger/marker schema | 커밋 전후 | evidence codec + 기존 reader |

- V1 저장 레이아웃과 V7 실행 판정은 **별도로** 판정한다. 정확한 근거 상수·fixture는 저장소에서 미확인 → **NOT_VERIFIED**, 구현 전 확정한다.
- 디렉터리 fsync는 하지 않는다. 지원 범위는 프로세스 장애 복구 트랜잭션이다(전원 장애 내구성 제외).

## 15. 모듈·canonical writer

| 모듈 | 책임 |
|---|---|
| `receipt.rs` | SearchReceipt 의미·기존 검증 |
| `identity.rs` | 기존 canonical binary digest |
| 신규 `selection_evidence_codec` | 저장용 receipt/ledger canonical encoding (**Rust crate 소유, pyo3 의존 금지**) |
| `selection_evidence.rs` | 게시·저장 상태·marker 결속 |
| 신규 `selection_run.rs` | 트랜잭션 오케스트레이션 |
| `rust_engine_v2` | Python 입력·결과 변환(opt-in 함수 1개) |

## 16. 구현 단위 계획 (개정)

| 단위 | 우선 | 확정 범위 |
|---|---|---|
| 07-01 | P0 | 진입 계약, canonical digest, RunIdentity, **거래 결과 타입 고정** |
| 07-02 | P0 | root 경계, token lock(커밋 검증까지 유지), 저장 상태 판정 재사용 |
| 07-03 | P0 | claim 소비, 단일 실행 권한, 실행 횟수 검증 |
| 07-04 | P0 | Rust canonical writer, immutable evidence, marker 재검증 |
| 07-05 | P1 | 전체 결과 매핑(aborted·fixed64·커밋 오류) 완성 |
| 07-06 | P1 | lock 해제·투영·reconcile·동시성 회귀 |
| 07-07 | P2 | pyo3 명시적 opt-in 연결, 기본 경로 회귀 |

## 17. 테스트 계획

기존 T07-1..12에 추가:

| ID | 검증 | 기대 |
|---|---|---|
| T07-13 | 동일 lease 실행 권한 재발급 | 불가능 |
| T07-14 | claim 생성 후 쓰기 실패 | 엔진 0회, 재실행 차단 |
| T07-15 | 동일 token, 다른 approval | 기존 결과 오인 반환 금지 |
| T07-16 | receipt/ledger 존재·결속 불일치 | marker 생성 금지 |
| T07-17 | 엔진 반환 후 커밋 전 lock 경합 | 두 번째 실행 차단 |
| T07-18 | 정상 V2 내부 V7Control 출처 | 잘못된 V7 거부 없음 |
| T07-19 | 파일 digest 동일·실제 입력 변경 | 승인 입력 외 실행 금지 |
| T07-20 | generic evaluator identity 미확정 | 제품 실행 거부 |
| T07-21 | 엔진 오류 후 결과 모델 | `NotAttempted` 오분류 없음 |
| T07-22 | 기존 성공 커밋 replay | 신규 엔진 호출 0회 |
| T07-23 | 실패·abort marker schema | 성공으로 오분류 없음 |
| T07-24 | 기존 FAILED marker replay | `AlreadyCommitted`·terminal FAILURE·성공 승격 없음 |
| T07-25 | 손상 claim 파일 | `DurableClaimState=Unknown`, `Present` 아님, `CommitStateUnknown` |
| T07-26 | claim 읽기 I/O 오류 | `Unknown` 기록, false 금지 |
| T07-27 | 기존 ABORTED marker replay | `AlreadyCommitted`·terminal ABORTED·성공 승격 없음 |
| T07-28 | 구조 검증만 통과한 receipt/ledger(의미 불일치) | `evidence_persisted=false`, 투영 거부 |
| T07-29 | 동시 실행 패자 | `Blocked`/`AlreadyCommitted` 중 하나로 결정적 보고 |
| T07-30 | V1 흔적 root fixture(미확보 시 NOT_VERIFIED 명시) | fail-closed `CommitStateUnknown` |

## 18. §17 확정표 (v5 질문 → v6 결정)

| 항목 | 결정 |
|---|---|
| P1 V7 가드 | a/b/c 모두, 실행 계약 기준, 문자열 검색 금지 |
| P3 aborted | 미커밋 abort: outcome ABORTED, `terminal_status=None`, `evidence_persisted=false`; 완전 abort 증거 커밋은 별도 계약 전 비활성 |
| P5 evidence_persisted | 파일 존재 아님 — 기존 reader 결속 검증 완료 |
| P6 fixed64 위반 | claim 소비 유지, 성공 커밋 금지, 재실행 금지 |
| P7 64-slot | 구조 검증·의미 대응 재사용, 실행 실패 판정은 분리 |
| Canonical writer | Rust crate 내부 |
| V1/V7 공유 | 저장 레이아웃과 실행 계약 별도 판정 |

## 19. v5 → v6 변경표

| # | v5 | v6 | 사유 |
|---|---|---|---|
| 1 | lease가 엔진 호출 동안만 | 커밋 검증 완료까지 | P0-A |
| 2 | `engine_attempt(&self)` | `&mut self`·1회 소비, `!Clone/Copy` | P0-B |
| 3 | RunLease 공개 runner 주입 | 크레이트 내부 제어, mock 내부 한정 | P0-B |
| 4 | Incomplete에서 marker 게시만 허용 | 자동 게시 금지·수리 대상 | P0-C/지시 6-8 |
| 5 | Outcome 4변형 | 6변형 + Consumed/NotConsumed/Unknown | P0-D |
| 6 | claim 게시 실패 = Err | Written/AlreadyExists/IoError/Unverifiable | P0-E |
| 7 | 파일 digest 이중 검증만 | 신뢰 모델·RunIdentity 전이 결속 명시 | P0-F |
| 8 | generic evaluator 허용 | identity 미확정 시 거부 | 지시 3 |
| 9 | receipt identity 단일 | engine identity vs 저장 파일 digest 분리 | 지시 14 |
| 10 | 07-01..07-07 개략 | 결과 타입 07-01 고정, 매핑 07-05 완성 | 지시 17 |

## 20. main 기존 계약 ↔ 신규 계약 대응

| 기존(main `8d13dde6e`) | 신규(단위 07) |
|---|---|
| `search`/`search_short_range` (비트랜잭션) | 유지, opt-in 트랜잭션에서만 감쌈 |
| `SelectionAdmission::consume` | claim 게시 성공 시 소비 확정 |
| `read_stored_evidence`·`admission_decision` | 재사용, 재시작 판정 입력 |
| `write_claim` create-new | 게시 결과 4분류로 확장(계약) |
| `publish_evidence_document`·marker 1.1.0 | 재사용, 결속 검증 강화 |
| `project_verified_commit` | 유일 투영 API |
| `selection_slots_from_fixed64`·correspondence | 재사용(중복 금지) |
| `SearchReceipt` digests | engine identity로 유지, 저장 digest 별도 |

## 21. P0 해소 근거

| P0 | 해소 위치 | 근거 |
|---|---|---|
| P0-A lock 수명 | §4 8–12, §6 | lock이 commit 검증까지 유지 |
| P0-B 1회 실행 | §6, T07-13 | `&mut self`·!Clone·재발급 금지 |
| P0-C 복구 권한 | §9, 지시 6–8 | 자동 marker 게시 금지, RecoveredIncomplete ≠ 허가 |
| P0-D 결과 표현 | §10, T07-21 | 6변형 + 필드 의미 분리 |
| P0-E claim 게시 | §5, T07-14 | `write_new`(create_new/write_all/sync_all, `src/selection_evidence.rs:629-637`) 결과 4분류 |
| P0-F 승인 결속 | §3, T07-19 | 1회 읽기·동일 바이트·동일 데이터·신뢰 모델 명시 |

## 22. 확인 사항

- 코드 변경 0, evaluator 호출 0, 과학 실행 0.
- 기존 단위 01–06 승인 상태 유지. Engine V2 구조 재설계 없음.
- 미확인(구현 승인 전 확정): `no_associated_simulation_failure` 원문 정의, V1 저장 레이아웃 근거 상수·fixture, receipt/ledger codec의 기존 reader 결속 세부.
- **단위 07은 v6 설계 최종 승인 이후 별도 라운드에서 구현 승인한다.**

## 23. v6 → v6.1 변경표

| # | v6 | v6.1 | 사유 |
|---|---|---|---|
| 1 | evidence_persisted = 기존 reader 검증 | 구조 결속(reader) + 의미 결속(codec) 동시 성공 | P0-G |
| 2 | `durable_claim_present: bool` | `DurableClaimState {Present,Absent,Unknown}` | P0-H |
| 3 | replay를 NotAttempted 사유 또는 독립 변형 | 독립 `AlreadyCommitted` 확정 | P0-I |
| 4 | claim 없음+증거만 존재 미명시 | §9에 `Inconsistent` 행 추가 | P1 |
| 5 | EngineAttempt 발급만 1회 | 실행 권한도 1회 소비, lock 수명 밖 실행 금지 | P1 |
| 6 | 투영 진입 조건 미명시 | 의미 검증 우회 금지 명시 | P1 |

## 24. P0-G/H/I 해소 근거

| P0 | 해소 위치 | 근거 |
|---|---|---|
| P0-G | §3.1, §8 | 기존 reader(`src/selection_evidence.rs:507-519`)는 구조 검증, codec은 의미 검증, `selection_run`이 둘 다 요구 |
| P0-H | §5.1, §10 | 3상태 enum, 손상 claim은 Present 아님, Unknown을 false로 기록 금지 |
| P0-I | §10 | 7변형 + 필드 고정표(신규 성공 vs replay) |

## 25. 확인 사항 (v6.1)

- 코드 변경 0, evaluator 호출 0, 과학 실행 0.
- 미확인 3건(`no_associated_simulation_failure` 원문, V1 layout 상수·fixture, codec 세부 결속)은 구현 승인 전 확정. 추측 상수·임의 호환 구현 금지.
- 동시 실행 패자는 실행 시점에 따라 `Blocked` 또는 `AlreadyCommitted` 모두 허용(테스트는 두 경우 수용).
- 실행 중복 방지 범위: 동일 evidence root + 동일 token + 협력적 호출자 범위로 명시한다.

## 26. 문서 정규화 (최종 판정 후)

| # | 항목 | 반영 |
|---|---|---|
| 1 | `evidence_persisted` 정의 통일 | §7, §3.1 — 구조 검증 AND 의미 검증 |
| 2 | 비성공 marker replay 매핑 | §10 표(SUCCESS/FAILED/ABORTED) |
| 3 | DurableClaimState 미조회·손상·I/O·불일치 | §5.1 표 |
| 4 | §11 동시 실행 패자 기대값 | `Blocked` 또는 `AlreadyCommitted` |
| 5 | T07-24..30 추가 | §17 |
| 6 | 헤더·버전 v6.1 통일, 충돌 문서 SUPERSEDED | 이 문서 + addendum 헤더 |
| 7 | 미확인 3건 원본 근거·대응표 | **확정** — `O24-R53E-UNIT7-UNVERIFIED-GROUNDS.md`(sha `c3122ef1…`): G1 NOT_FOUND(가정 제거), G2 FOUND(fail-closed 유지), G3 B1–B9 결속표 |
| 8 | main(승인 기준) ↔ 설계 브랜치 분기 정리 | 확인: 설계 브랜치 merge-base = main `8d13dde6e`(분기 없음), 구현 기준 main 고정 |
| 9 | 구현 승인 요청 별도 라운드 | 대기 |

- addendum `61646d290`의 충돌 계약은 본 문서 v6.1을 우선하며, addendum 헤더에 SUPERSEDED를 표시했다.
- DESIGN_REVIEW = CLOSED. 남은 설계 결정 0.
