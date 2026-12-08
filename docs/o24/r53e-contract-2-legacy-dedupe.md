# O24 R53E — 후속 계약 ② 세대 간 terminal 중복 제거 (구현)

- 브랜치: `integration/o24-r53e-docking-search`
- 성격: 제품 소스 변경(`src/search.rs` 외부 로그 판정) + 테스트. 병합·푸시는 HOLD.
- 근거: `O24-R53E-CONTRACT-2-LEGACY-DEDUPE-DESIGN.md`(설계 + GPT 조건) · 사용자 승인 2026-12-08.

## 동작

`append_external_event_once`가 로그를 스캔한 뒤, 같은 admission token의 기존 terminal 기록과 **세대 독립 동일성**을 비교한다. `event_id`는 marker digest를 포함하므로 세대가 바뀌면 달라지지만, 사건 자체는 동일할 수 있다.

| 비교 항목 | 규칙 |
|---|---|
| token | 같은 token의 기록만 비교 |
| terminal_status | 다르면 **Conflict** |
| receipt_sha256 | 양쪽 digest가 다르거나 한쪽만 null이면 **Conflict** |
| ledger | 1.1의 `ledger_document_sha256` 우선, 없으면 1.0의 `ledger_sha256` |
| 참조 부재 | 필드 자체가 없으면 **Indeterminate** (비교 불가) |
| 필드 파싱 | `Missing`/`Null`/`Value` 3상태로 구분 — null과 부재는 다른 의미 |

- 판정 우선순위: **Conflict > Indeterminate > Equivalent > Absent**.
- 결과 처리:
  - `Equivalent` → `AlreadyPresent`, **아무것도 쓰지 않음**(로그 1줄 유지).
  - `Conflict` → `Deferred` + `COMMIT_STATE_UNKNOWN`, detail에 충돌 필드와 기존 event_id, "existing record is preserved".
  - `Indeterminate` → `Deferred` + `COMMIT_STATE_UNKNOWN`, detail에 비교 불가 사유.
  - `Absent` → 기존과 동일하게 append.
- 기존 id 중복·torn tail·malformed 검사는 그대로 선행한다. 로그는 절대 재작성/절단하지 않고, legacy id/digest도 재생성하지 않는다.
- envelope digest는 동일성에 포함하지 않는다(설계대로 참조 무결성만 유지).

## 테스트

| 테스트 | 검증 |
|---|---|
| `external_identity_tests::cross_generation_equivalent_terminal_is_not_appended_twice` | 1.0(`ledger_sha256`) ↔ 1.1(`ledger_document_sha256`) 같은 사건 → AlreadyPresent, 로그 바이트 불변 |
| `conflicting_receipt_is_reported_and_preserved` | receipt 충돌 → Deferred + detail, 로그 불변 |
| `missing_reference_is_indeterminate_and_preserved` | ledger 필드 부재 → Deferred + "cannot be determined" |
| `conflict_outranks_equivalent_and_indeterminate` | 우선순위 표 + same-id는 판정 제외 + 빈 목록 Absent |
| `same_id_does_not_hide_a_conflict_on_another_record` | 같은 id 행이 있어도 다른 행의 Conflict가 우선(early return 금지) |
| `explicit_null_is_not_a_missing_ledger_field` | `ledger_document_sha256:null`은 fallback하지 않고 Conflict |
| `concurrent_equivalent_terminal_appends_once` | barrier + 실제 파일/락: 두 세대 동시 진입 → append 1회, 로그 1줄 |
| `concurrent_conflicting_terminal_appends_once_and_defers_the_other` | 상충 terminal 동시 진입 → append 1회, Deferred 1 |
| `crash_boundaries_replay_idempotently_and_never_truncate` | append 전/후, torn tail Deferred, 중간 손상은 error(절단 없음) |

기존 통합 테스트 `acd2_legacy_terminal_marker_without_event_payload_is_accepted`의 기대값을 계약 ②에 맞게 갱신했다.

- 이전: 첫 reconcile `(1,0,0)` → 로그 3줄(STARTED + 원래 1.1 terminal + legacy 재투영).
- 지금: 첫 reconcile `(0,1,0)` → 로그 2줄. 이 테스트가 "별도 cross-version 계약"으로 미뤄 두었던 바로 그 사례를 ②가 처리한다.
- 그리고 두 번째 reconcile도 `(0,1,0)`, legacy marker 바이트·payload 부재 유지.

## 검증

```
cargo test -p betelgeuze-docking-search --features research-instrumentation --no-fail-fast
```

- lib **210 passed / 0 failed / 5 ignored** (기존 206 + 계약 ② 4)
- gate_a 1, instrumentation 7, r2_selection_api **52**, search_contract 21, short_range 6, trajectory_abi_mock 6, doc 0
- rustfmt 화이트스페이스 변경 없음(직접 작성, tree clean)

## 검토 반영 (GPT 1차)

| 지적 | 반영 |
|---|---|
| same-id 조기 반환이 다른 행의 Conflict를 가릴 수 있음 | 판정 순서를 **same-id payload 충돌 → identity 판정 → same-id 동일 → append**로 재배열, 회귀 테스트 추가 |
| Null과 Missing 혼동 | `external_field` 3상태 유지 확인 + `explicit_null_is_not_a_missing_ledger_field` |
| lock 범위 | 스캔·판정·append가 모두 같은 log lock 임계 구역 안에 있음(lock 해제 없음) |
| T2-4 동시성 | barrier 기반 스레드 테스트 2건(동일 사건/상충 사건). 다중 프로세스는 미검증 |
| T2-5 crash 경계 | append 전/반환 전 재진입/부분 기록/중간 손상 4경계를 실제 파일로 검증 |
| legacy 테스트 | 줄 수뿐 아니라 **로그 전체 바이트 불변**까지 검증 |
| 실제 legacy 산출물 | 작업 공간에 실제 1.0 산출물이 없음 → **NOT_VERIFIED**로 기록(합성 fixture만) |
| 다중 프로세스 경합 | `cross_process_equivalent_race_appends_once`, `cross_process_conflict_race_appends_once_and_defers_the_other` — 자식 프로세스 2개가 각자 lock fd를 열고 gate 후 경합, append 1회·로그 1줄·패배 payload 미기록, 경합 후 직접 호출로 Conflict 판정 확인 후 통과 |

## legacy 근거 조사 (P0-5)

| 조사 | 결과 |
|---|---|
| Git 이력의 1.0 writer/schema | 통합 브랜치 커밋(`ba4cf7a09`) 외에는 `1.0.0-a2-merged` 문자열이 등장하지 않음 |
| 보관된 과거 소스 | `artifacts/prep/.../p0/acd2/round48g/source/betelgeuze-docking-search/src/search.rs`에 **reader**의 1.0 세대 정의(9필드, payload 미바인딩)가 존재. 단 이 소스의 writer는 1.1만 씀 |
| 실제 1.0 산출물 | 작업 공간에 `terminal-commit.json`/`event-payload.json`/`failure-events.jsonl` 없음(find 전체 스캔) |
| 재현 실행 | 1.0 writer 소스가 보관되어 있지 않아 재현 실행 불가(이유 기록) |
| 결론 | schema 독립 근거는 있으나 **운영 산출물 호환성은 NOT_VERIFIED 유지**. 합성 fixture만으로 확정하지 않음(GPT 조건 준수) |

## 미검증 상태 분리

| 검증 대상 | 상태 | 근거 |
|---|---|---|
| 보존된 1.0 reader 계약 기반 호환성 | **PASS (합성)** | T2-1/T2-2/T2-3 + legacy 통합 테스트 |
| 역사적 1.0 writer 재현 | **NOT_REPRODUCIBLE** | git 이력·보관 소스에 writer 없음(round48g는 reader만) |
| 실제 운영 1.0 산출물 호환성 | **NOT_VERIFIED** | 작업 공간 전체에 실제 산출물 부재 |
| 다중 프로세스 상호배제 범위 | **로컬 fs · 협조적 프로세스 한정** | 아래 "안전성 범위" |
| power-loss 내구성 | 미주장 | 별도 내구성 계약 |

합성 fixture는 역사적 산출물과 구분해 관리한다. 실제 운영에서 1.0 산출물 지원이 배포
계약이라면 그 증거는 이 계약 밖에서 별도로 확보한다.

## 안전성 범위

주장한다: 같은 로컬 파일시스템에서 동일 lock 규약을 따르는 협조적 프로세스 사이의
상호배제와 terminal 중복 방지 — 조회·판정·append가 같은 배타적 lock 안에서 수행된다.

주장하지 않는다: NFS 등 네트워크 파일시스템, 협조하지 않는 writer, 프로세스 강제 종료 후
복구, power-loss 내구성.

## Lock 범위와 Deferred 의미

- `append_external_event_once`는 lock 획득 → 스캔 → 판정 → append를 하나의 임계 구역에서
  수행하며 중간 unlock이 없다. 각 프로세스는 같은 lock inode를 독립 fd로 연다.
- 경합의 패자는 lock 대기로 **Deferred(BLOCKED_ACTIVE_OWNER)**를 먼저 반환할 수 있다.
  이는 기존 lock 경합 계약이며 결함이 아니다. 재시도 시 Equivalent는 **AlreadyPresent**,
  Conflict는 **Deferred + "conflicting identity"**로 판정된다(테스트로 고정).

## 보고 표면 카운터 (옵션 B)

현재 Equivalent는 `AlreadyPresent`, Conflict/Indeterminate는 `Deferred` + detail로 구분된다.
전용 카운터 필드는 리포트 스키마 변경이라 병합 심의로 미룬다.

## 승인 범위와 제한사항 (GPT 최종 판정)

판정: **CONTRACT_2_APPROVED / SOURCE_MERGE_CONDITIONAL / LEGACY_ARTIFACT_NOT_VERIFIED / DOMESTIC_RELEASE_HOLD**

영구 기록할 제한사항:

1. **국내 배포 계약**: 이 소스 병합은 국내 배포 승인이나 제품 배포 적격성 인증이 아니다.
2. **Legacy 호환성**: 실제 역사적 산출물 미검증 상태는 `NOT_VERIFIED`로 유지한다. 합성 fixture 검증과 실제 호환성 검증을 구분한다.
3. **원자성**: 검증된 동시성·프로세스 실패 모델까지만 보장한다. 전원 차단과 파일시스템 장애 내구성은 주장하지 않는다.
4. **Ignored 테스트**: 기존 5건의 제외 사유와 기준선 대비 변화 없음을 기록한다.
5. **옵션 B 카운터**: 후속 개선 과제로 분리하며 병합 필수 조건이 아니다.
6. **과학적 적격성**: 이 병합으로 도킹 정확도·탐색 성능·제품 수준 적격성이 승인되지 않는다.
7. **승인 범위 격리**: 이 승인을 다른 R53E 미해결 계약의 포괄 승인으로 확대하지 않는다.

병합 실행 전 확인: 최종 통합 SHA = P0-5 검증 SHA(`09d1fd373`), 회귀 로그 동일 트리, 위 제한사항 문서 반영, 병합 후 smoke test.

## T1 옵션 B — 판정별 계수 (2026-12-08)

요청: "실패 보고서 상세 문자열에 의존하지 않고, 계수는 판정 타입에서 읽는다." 구현은
`ExternalProjectionJudgement` → `SelectionExternalLogReconcileReport::record` 단일 지점이다.

| judgement | counter | 비고 |
|---|---|---|
| `Appended` | `appended` | 실제 append 1회 |
| `SameIdDuplicate` | `already_present` | 같은 id·같은 payload의 중복 호출 |
| `CrossGenerationEquivalent` | `equivalent` | 다른 marker 세대의 동일 terminal, append 없음 |
| `Conflict` | `conflict` | 다른 receipt/ledger, 기존 행 보존 |
| `Indeterminate` | `indeterminate` | 참조 불충분, 기존 행 보존 |
| `Blocked` / `TornTail` / `ConflictingDuplicate` | `deferred` | 판정 불가, 기존 계약대로 Deferred |

- `deferred == 0` 이면 `is_complete()`; `deferred > 0` 이면 계수는 모두 "측정된 값"이 아니라
  "이번 reconcile에서 확정되지 않은 값"이다. 측정된 0과 미측정을 같은 필드로 표현하지
  않는다는 요구는 이 구분으로 충족한다.
- `examined`는 reconcile 루프가 올린다(`record`는 judgement만 센다). 테스트
  `each_judgement_maps_to_its_own_counter`가 이 경계를 고정한다.
- 계수는 스키마/문서에 쓰지 않는다. `SelectionEvidence`/`SelectionFailure`의
  `external_log_status`도 그대로다. Rust API 추가 필드이므로 소스 호환은 additive지만,
  `Copy` 구조체 리터럴을 밖에서 만들던 코드는 7필드가 되었다(워크스페이스 내 사용처 0).
- 테스트: `search::selection_api::external_counters_tests` 4개(above), 기존
  reconcile 통합 테스트의 tuple 단언은 `equivalent`를 포함하도록 확장
  (`acd2_legacy_terminal_marker_without_event_payload_is_accepted`).
