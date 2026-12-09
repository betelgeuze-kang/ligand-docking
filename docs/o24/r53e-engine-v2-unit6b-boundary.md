# Engine V2 이식 — 단위 06b: publish→marker 경계와 06 체크리스트

STATUS: IMPLEMENTED_AND_UNIT_VERIFIED · P0-3 경계 폐쇄 반영 · 2026-12-09
BASIS: main `271a78618` → 06a `a3ab73d4f` 위에 적층. 단위 06 GPT HOLD 체크리스트 8항 대응.

## 8항 체크리스트 대응

| # | 항목 | 증거 |
|---|---|---|
| 1 | compile + 대상 테스트 PASS | crate **181 passed / 0 failed**(lib 75, search_contract 49, fixed64 45, short_range 6), fmt·clippy `-D warnings` PASS, compile-fail doctest 1건 포함 |
| 2 | 단일 소유권 | 커널 `flock`(rustix, non-blocking exclusive) 기반. 고정 경로 `<token>.flock`·`runs/locks/log.lock`, lock 파일은 rename/unlink 하지 않음, 회수 알고리즘 없음. 소유자 pid/nonce는 진단용 breadcrumb일 뿐 권위가 아님. 4-프로세스 경쟁·강제 종료 후 커널 해제 테스트 포함 |
| 3 | publish→marker INCOMPLETE + token burned | `published_evidence_without_marker_is_recoverable_and_never_republished` — claim+receipt/ledger, marker 없음 → `RecoveredIncomplete`, admission 미소비, 재발행 거부, marker 기록 후 `AlreadyCommitted` |
| 4 | commit→external log DEFERRED | `a_torn_log_defers_projection_but_never_touches_the_marker` — 로그 손상 시 `deferred=1`, marker 바이트 불변. 서로 다른 token 동시 append는 `log.lock` 직렬화(4-thread 테스트) |
| 5 | reconcile 멱등 | `reconcile_projects_a_committed_marker_once_and_leaves_it_alone` — 1회차 append 1, 2회차 already_present 1, marker 불변 |
| 6 | 1.0 호환 + 손상 marker 거부 | strict canonical parser가 1.1만 수용, 1.0/알 수 없는 버전·절단·추가 바이트는 fail-closed(`CommitStateUnknown`). Engine V2에는 1.0 writer 이력이 없으므로 legacy read path는 **의도적 미구현**. V1/V2 저장 경로 공유 여부는 미확인(후속 확인 항목) |
| 7 | Engine V2 회귀 | `rust_engine_v2` pyo3 crate `cargo check --offline` PASS(26.04s), crate 전체 테스트 PASS |
| 8 | 최종 SHA 증거 | 본 커밋 해시는 PR #639/#640 본문에 기록 |

## 병합한 단위 06 내용

- `agent/o24-port-u6`의 통합 7건을 06a 위로 병합했다. 당시의 user-space lock 경화(owner 파일 `hard_link` 게시, nonce 기반 해제, stale `rename` 회수, quarantine)는 P0-1 재설계(`6a722ccd5`)에서 **제거**되었고, 현재 계약은 커널 `flock`이다. 아래 "제거된 구현 이력" 참조.
- strict marker parser는 단일 구현(`parse_terminal_marker`)으로 통합하고 `persisted_decision`이 이를 사용.
- 충돌 해소: `src/lib.rs`(모듈·재수출 병합), `src/selection_evidence.rs`(u6 판본 채택 후 06a 접근자·snapshot·publish/verify 부착).

## GPT P0 재확인 (2026-12-09)

| P0 항목 | 증거 |
|---|---|
| stale owner 재개 시 동시 커밋 | 회수 알고리즘 자체를 제거: 커널 flock은 소유 프로세스 종료 시 자동 해제되고, lock 파일을 rename/unlink하지 않으므로 후계자 lock을 지울 경로가 없음(`a_crashed_holder_is_released_by_the_kernel_and_two_contenders_never_both_hold_it`) |
| lock 회수 경쟁 | 사용자 공간 회수 없음. `flock` 배타성 + 고정 파일. 회수 TOCTOU 클래스가 구조적으로 부재 |
| 서로 다른 token 동시 external log | 전용 `log.lock` 직렬화, 4-thread append 후 4행 무손상 검증 |
| receipt/ledger 누락·변조·교차 대체 | digest 결속 + 교차 대체 테스트(`cross_token_substitution_is_rejected`) |

## 내구성 계약

- fsync 범위: claim, marker, receipt/ledger, external log 파일은 `sync_all` 후 게시한다.
- 디렉터리 fsync는 하지 않는다. 디렉터리 엔트리 내구성(전원 장애 시 rename/link 유실)은 미보장이며, 이 한계를 명시한다.
- 프로세스 종료(비정상 포함)와 시스템 전원 장애는 구분한다. 후자는 위 fsync 한계로 보장하지 않는다.

## 경계

- receipt/ledger는 opaque 바이트 + digest 결속만 담당한다. 문서 내부 스키마 검증은 후속 evidence 단위.
- external log는 파생 투영이며 복구·재작성 API를 제공하지 않는다.
- 1.0 legacy reader는 Engine V2에 필드 산출물이 없어 미구현(fail-closed)임을 06 완료 판정 시 명시한다.

## Unified stored-evidence judgement (P0)

`selection_evidence::read_stored_evidence(root, token, approval)` is the single
reader for durable evidence; `persisted_decision` and `reconcile_external_log`
both interpret its `StoredEvidenceState` (`Pristine`, `Incomplete`, `Committed`,
`Inconsistent`, `Unreadable`) instead of keeping parallel parsers.

Contract changes this round:

- A marker without a claim is `Inconsistent` (`CommitStateUnknown`): the token is
  neither re-runnable nor authenticated, and the reconciler reports it as
  deferred without writing an event.
- A committed marker must bind the published `receipt.json` and `ledger.json`
  digests; a missing, substituted, or tampered document fails closed.
- Published evidence with neither claim nor marker is a trace, not an empty
  store (`CommitStateUnknown`).
- A claim that does not record the token (wrong token or approval) is
  `Inconsistent`.
- Projection happens only for `Committed`; every rejected marker counts as
  `deferred` and its bytes stay untouched.

Tests: `search_contract` carries the new `a_marker_without_a_claim_is_unknown_and_not_projected`,
`tampered_evidence_is_unknown_and_never_projected`, and
`evidence_without_claim_or_marker_is_unknown` cases.

## Strict external records and lock hardening (P0)

- The scanner validates every stored row field by field: canonical lowercase
  hex for the event id, token, terminal/receipt/ledger digests, a known
  terminal status, and an event id that recomputes from the row's own
  token/status/terminal digest. Forged ids or uppercase hex fail closed.
- Scan keeps the full record per event id, so re-appending the same id with the
  same terminal digest but a different receipt/ledger is a payload conflict,
  never `AlreadyPresent`; identical rows dedupe silently.
- The lock is a kernel advisory lock (`flock`, non-blocking exclusive) on a
  fixed path; the file is never renamed or unlinked, and there is no user-space
  reclaim. A process that exits without running destructors releases the lock
  in the kernel, and the next contender acquires it
  (`exit-after-lock` child test).
- Raw external-log appends are crate-private: `EvidenceRoot` no longer exposes
  `append_external`, and the only public projection entry point is
  `project_verified_commit` / `reconcile_external_log`. A compile-fail doctest
  pins the boundary.
- Projection validates evidence and appends inside one token lock, then the log
  lock (fixed order), so unit 07 can hold the token lock without self-deferral.

## 제거된 구현 이력

P0-1 재설계 이전에는 owner 파일을 `hard_link`로 원자 게시하고, nonce로 해제
소유권을 확인하고, stale owner를 `<name>.stale.<pid>.<sequence>`로 rename해
회수했다. 이 구현은 회수 재검증 부재(TOCTOU)로 두 프로세스가 동시에 lock을
보유할 수 있어 **커밋 `6a722ccd5`에서 제거**되었고, 관련 테스트
(`a_stale_guard_never_releases_its_successor`,
`explicit_release_removes_the_owner_file`)도 함께 제거·대체되었다. 이 문서의
과거 판본(166 tests 기준)은 이력으로만 남긴다.
