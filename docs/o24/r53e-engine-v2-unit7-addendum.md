> SUPERSEDED: 이 addendum의 계약 중 본 문서 `r53e-engine-v2-unit7-design.md` v6.1과 충돌하는 항목은 v6.1이 우선한다.

# Unit 07 설계 보강 — 도메인 경계, 호출 계약, 재시작 우선순위

> 상태: **DESIGN_ONLY_NOT_IMPLEMENTED** (병렬 작업 C — 설계 보강)
> 기준: `origin/main` `271a78618` (단위 1–5). 단위 06(PR #640)은 아직 main에 미병합.
> 원문: `O24-R53E-UNIT7-ENGINE-RUN-DESIGN.md` (round53e). 이 문서는 §3–§6을 보강하고, §7의 테스트 인벤토리를 추가한다.
> 범위: 설계·계약·인벤토리만. 코드·테스트·CI·제품 경로 변경 없음.

## 1. 도메인 경계 — selection-run evidence vs release attestation

두 계약은 같은 "evidence"라는 단어를 쓰지만 수명주기·소유자·저장 위치·권위가 모두 다르다. 단위 07 착수 전에 다음을 계약으로 고정한다.

| 항목 | selection-run evidence (단위 04–06) | release/review attestation (`evidence_contracts*.py`) |
|---|---|---|
| 대상 | 실행 1회의 admission·receipt·ledger·marker | PR·릴리스에 대한 GitHub review 증거 |
| 권위 | terminal marker가 유일한 커밋 권위 | GitHub API 응답 + 서명/정책 계층 |
| 저장 | `runs/<token>/…`, `runs/locks/…`, `failure-events.jsonl` | 별도 경로(스크립트가 관리) |
| 수명 | 실행 단위, 재시작·복구 대상 | 검토·릴리스 단위, 재생성 가능 |
| 소비자 | transaction layer, 재시작 경로 | release CI·심의 문서 |

규칙:

1. **타입·스키마 공유 금지** — selection evidence 타입을 attestation 스키마로 재사용하지 않고, 그 반대도 금지한다.
2. **교차 판독 금지** — transaction layer는 attestation 저장소를 읽지 않는다. 예외가 필요하면 별도 계약으로 승인받는다.
3. **digest는 불투명 입력** — 상위 계층이 selection evidence의 digest를 attestation에 인용할 수는 있지만, 그 역방향 조회로 커밋 여부를 판정하지 않는다.
4. **버전 관리 분리** — 두 계약은 각자의 schema id·버전·마이그레이션 정책을 갖는다. 하나의 "증거 계약 vN"으로 통합하지 않는다.

이 경계를 어기면 실패 처리·복구·스키마 버전 관리가 서로 종속되므로, 단위 07 구현은 이 표를 전제 조건으로 둔다.

## 2. 호출 계약 (begin → run → complete)

### 2.1 순서 불변조건

1. envelope·approval 검증 (엔진 호출 0회, lock 외 파일 0)
2. lock 획득 (`EvidenceRoot::try_lock`, 커널 advisory lock·고정 경로 — 회수 과정에서 파일 rename/unlink 금지) — 실패 시 `Busy`, 다른 파일 미변경
3. claim 확인 (`read_claim`) — 비정상 claim은 `CommitStateUnknown`
4. admission 결정 (`persisted_decision`) — Ready가 아니면 종료
5. claim 게시 (create-new) → admission consume (1회)
6. 계산 시작 (evaluator 호출은 이 시점 이후에만)
7. receipt 게시 → ledger 게시 → terminal marker 게시 (`complete`)
8. external log 투영 (`project_verified_commit`, 커밋된 증거만 — 저수준 append는 비공개) — 실패해도 커밋 결과 불변

### 2.2 단계별 실패 의미

| 단계 실패 | 결과 | 파일 상태 |
|---|---|---|
| envelope/approval | 엔진 0회, `EnvelopeInvalid`/`ApprovalRequired` | lock 외 0 |
| lock | `Busy` | 0 |
| claim 판독 | `CommitStateUnknown` | 0 |
| claim 게시 | create-new 충돌 → 재판독 후 결정 | 기존 claim 보존 |
| consume 이후 계산 실패 | marker 없음, `RecoveredIncomplete` (재시작) | evidence 정책에 따름 |
| publish 일부 실패 | 이전 publish 파일 삭제 금지, marker 미게시 | 부분 evidence |
| marker 게시 실패 — claim 정상·marker 없음 | 커밋 없음 → 재시작 시 `RecoveredIncomplete` | claim 유지 |
| marker 게시 실패 — 손상 marker 존재 | 커밋 없음 → 재시작 시 `CommitStateUnknown` | 변경 없음 |
| log 투영 실패 | 커밋 유효, `DEFERRED` 보고 | marker 불변 |
| commit 후 lock release 실패 | **커밋 유효**, cleanup 오류 전파 | marker 불변 (되돌리지 않음) |

### 2.3 API 계약 (초안 유지)

- `begin(envelope) -> BeginOutcome` — Ready 외 반환은 모두 "변경 없음"이어야 한다.
- `RunLease::complete(receipt, ledger, status) -> CompletionOutcome` — 내부 순서 고정, 실패 시 부분 파일 보존.
- `RunLease`는 `Drop`으로 lock만 해제하며 marker/claim을 건드리지 않는다.
- consume은 claim 게시 직후, 계산 시작 전에 1회만.

## 3. 재시작 우선순위 (a–j)

재시작·재실행 시 판정 순서를 고정한다. 위에서 먼저 일치하는 행이 결정이며, 아래 행은 평가하지 않는다.

| # | 관측 | 결정 | 부수 효과 |
|---|---|---|---|
| a | marker 완전(1.1) + claim 일치 + receipt/ledger digest 결속 | `AlreadyCommitted` | 변경 없음 |
| b | marker 완전(1.1) + claim 부재 | `CommitStateUnknown` | 변경 없음 (marker만으로 재실행을 허가하지 않는다) |
| c | marker 완전(1.1) + claim 승인 불일치 | `CommitStateUnknown` | 변경 없음 |
| d | marker 손상·1.0(9필드)·절단 | `CommitStateUnknown` | 변경 없음 |
| e | marker 없음 + claim 정상 | `RecoveredIncomplete` (burn) | 변경 없음 — 유효한 terminal evidence 없이 INCOMPLETE marker를 자동 생성하지 않는다(수리는 운영자 승인 경로) |
| f | marker 없음 + claim 손상 | `CommitStateUnknown` | 변경 없음 |
| g | marker·claim 없음 + evidence 조각 존재 | `CommitStateUnknown` | 변경 없음 |
| h | marker·claim·evidence 없음 | `Ready` (approval 있으면) / `ApprovalRequired` | 없음 |
| i | approval 불일치(claim 존재) | `CommitStateUnknown` | 변경 없음 |
| j | marker 완전 + external log 절단 | `AlreadyCommitted` + 투영 `Deferred` | log append 시도만, marker 불변 (저장 상태와 투영 상태는 별도 축) |

재시작 판정은 실패 원인이 아니라 **관측된 저장 상태**로 결정한다. claim이 정상이고 marker만 없는 경우(게시 실패·중단)는 `RecoveredIncomplete`이고, 손상 marker·claim 부재·불일치는 `CommitStateUnknown`이다.

주의: (b)는 GPT 재검토 판정(2026-12-09)에 따라 **CommitStateUnknown**으로 확정한다 — marker 완전 + claim 부재는 자동 실행 허가가 아니라 수리·판정 대상이다. 현재 단위 06 구현이 이미 이 계약을 따른다(`read_stored_evidence` → `Inconsistent` → `Unreadable`). (b)와 (a)를 구분하는 계약 테스트를 고정한다.

### 3.1 상태 판정은 두 축으로 분리한다

재시작 판정은 transaction 상태를 20여 개 열거형으로 늘리지 않고, **저장 증거 상태**와 **투영 상태**를 직교 축으로 관리한다. `persisted_decision()`과 `reconcile_external_log()`는 같은 공용 판독기(`read_stored_evidence`)의 결과를 각자의 도메인에서 해석한다 — 동일 파일을 서로 다른 규칙으로 읽는 중복 검증기는 허용하지 않는다.

| 축 | 값 |
|---|---|
| `StoredEvidenceState` | `Pristine`, `Incomplete`, `Committed`, `Inconsistent`, `Unreadable` |
| `ProjectionState` | `NotAttempted`, `Pending`, `Present`, `Deferred` |

- `Pristine` = claim·marker·evidence 모두 없음 → 승인이 있으면 `Ready`.
- `Incomplete` = claim 정상 + marker 없음 → `RecoveredIncomplete`.
- `Committed` = marker 정상 + claim·evidence 결속(claim이 token을 기록하고 receipt/ledger가 marker digest와 일치) → `AlreadyCommitted` (+ 투영 축 판정).
- `Inconsistent` = marker만 있음, claim만 손상, evidence 조각만 있음, 다른 token의 marker → `CommitStateUnknown`.
- `Unreadable` = 비정상 바이트·1.0·절단 → `CommitStateUnknown`.
- 투영 축은 커밋 결과를 바꾸지 않는다: `NotAttempted`(신규), `Pending`/`Deferred`(재시도), `Present`(이미 투영).

## 4. 엄격 판독 요구 (stored evidence)

- claim·marker·receipt·ledger는 **바이트로 읽고** canonical 형식과 정확히 일치할 때만 인정한다.
- claim은 단일 파서(`parse_token_claim`)로만 판독한다 — `matches`(approval 결속 비교)와 `records_token`(token 증명)이 같은 파서를 통과하고, 승인 정책만 호출자에 남는다.
- 허용: UTF-8 canonical 문서 + 정확히 1개의 말미 개행. 그 외 바이트(추가 개행, CRLF, 후행 쓰레기, 절단)는 `CommitStateUnknown`.
- 1.0(9필드) marker는 **읽지 않고** `CommitStateUnknown`으로 판정한다(마이그레이션 도구로만 변환).
- 0바이트 marker, schema id만 있는 marker, 다른 token의 marker는 모두 손상으로 취급한다.
- external log의 torn tail은 예외다 — 판정을 바꾸지 않고 `DEFERRED`로 보고하고 재투영한다.

## 4.1 Durability 지원 범위

| 장애 유형 | 지원 판정 |
|---|---|
| 정상 프로세스 종료 | 지원 (단위 06 실증: 179 테스트·강제 종료 child) |
| 프로세스 crash/kill | 지원 (커널이 lock을 해제 — 강제 종료 후 회수·publish→marker 복구 실증) |
| 동시 프로세스 접근 | 지원 (4프로세스 claim 경쟁, 이중 contender, 서로 다른 token append 실증) |
| OS crash | **보장하지 않음** (디렉터리 fsync 부재) |
| 전원 손실 | **보장하지 않음** |
| 분산·네트워크 파일시스템 | **별도 검증 전 지원하지 않음** |

`File::sync_all()`만으로 전원 손실 이후 디렉터리 엔트리 복구를 주장하지 않는다.

## 5. 테스트 인벤토리 (병렬 작업 A)

| 계약 | 현재 증거 | 상태 |
|---|---|---|
| lock 1개 보장 | `tests/selection_evidence_support/selection_evidence_integration.rs` (동시 4프로세스) | 존재 |
| claim-create-new | 동일 파일 `a_process_that_dies_after_the_claim…` | 존재 |
| marker INCOMPLETE | `selection_evidence_lifecycle.rs` | 존재 |
| publish 후 marker 이전 종료 | `selection_evidence_lifecycle.rs` | 존재 |
| log 투영 멱등 | `selection_external_log_integration.rs` | 존재 |
| 손상 marker | 동일 파일 | 존재 |
| marker 완전 + claim 부재 → Unknown | `selection_evidence_lifecycle.rs` `a_marker_without_a_claim_is_unknown_and_not_projected`, `evidence_without_claim_or_marker_is_unknown` | 존재 (단위 06) |
| 손상 evidence → Unknown | 동일 파일 `tampered_evidence_is_unknown_and_never_projected` | 존재 (단위 06) |
| event id 재계산·status/hex 거부 | `selection_external_log_integration.rs` `a_forged_event_id_is_rejected` | 존재 (단위 06) |
| payload 필드 충돌 | 동일 파일 `same_event_id_with_a_different_receipt_defers_on_append`, `duplicate_event_with_different_digest_defers` | 존재 (단위 06) |
| 강제 종료 후 lock 회수 | `selection_evidence_integration.rs` `a_crashed_holder_is_released_by_the_kernel_and_two_contenders_never_both_hold_it` | 존재 (단위 06) |
| 이중 contender 경쟁 | 동일 파일 `a_crashed_holder_is_released_by_the_kernel_and_two_contenders_never_both_hold_it`, 단위 `a_held_kernel_lock_is_exclusive_until_released` | 존재 (단위 06) |
| 로그 잔여물 무해성 | `selection_evidence.rs` 단위 `a_leftover_lock_file_holds_no_kernel_lock` | 존재 (단위 06) |
| claim 단일 엄격 파서 | `selection_evidence.rs` 단위 `claims_are_parsed_strictly_and_the_approval_policy_stays_with_the_caller` | 존재 (단위 06 P0-2) |
| **재시작 우선순위 전이표 전체** | 부분 (a·b·d·e·j 실증, c·f·g·h·i 미실증) | **일부 부재 (단위 07)** |
| **strict 바이트(추가 개행/CRLF/1.0)** | 부분(marker) | **보강 필요** |
| marker 없는 claim+evidence (g) | 부분 | 보강 필요 |

## 6. 장애 매트릭스 정합

기존 §6의 9개 주입 지점을 재시작 우선순위에 매핑한다.

- 승인 실패 → (i)/(0회)
- 승인 후 입력 변조 → envelope 검증(0회)
- 계산 중 종료 → (e)
- publish 이전 종료 → (g)
- publish 후 marker 이전 종료 → (e)
- marker 후 log 이전 종료 → (j)
- 완료 후 동일 요청 → (a)/(b)
- 동시 2프로세스 → lock 1개
- evidence 변조 후 재시작 → (c)/(d)/(f)

## 7. 남은 결정 사항

1. ~~(b) marker만 존재하는 경우를 AlreadyCommitted로 확정할지~~ → **확정: CommitStateUnknown** (GPT 재검토, 2026-12-09).
2. strict 판독을 claim에도 적용할지(현재 claim `matches`가 canonical 전체 일치를 요구하는지 확인 필요).
3. 재시작 우선순위 테스트를 단위 테스트로 둘지, 2프로세스 통합으로 둘지 — a~d, f는 단위로 충분, g는 통합 권장.
