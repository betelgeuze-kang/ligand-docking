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

## 미완 항목

- 보고 표면 카운터(옵션 B): 현재 Equivalent는 `AlreadyPresent`, Conflict/Indeterminate는 `Deferred` + detail로 구분된다. 전용 카운터 필드는 리포트 스키마 변경이라 병합 심의 항목으로 남긴다.
- 실제 과거 산출물 호환성: 현재는 synthetic fixture로만 검증. 실제 legacy 아티팩트 표본 확보 후 별도 증거로 기록.
