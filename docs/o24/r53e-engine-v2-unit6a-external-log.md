# Engine V2 이식 — 단위 06a: external log + receipt 결속

STATUS: IMPLEMENTED_AND_UNIT_VERIFIED · 2026-12-09
BASIS: main `271a78618`, 단위 06 GPT 검토(HOLD)의 체크리스트 중
`commit 후 external log DEFERRED`·`receipt·ledger·envelope 무결성` 항목.

## 계약

| 항목 | 구현 |
|---|---|
| 권위 | terminal marker = 유일한 완료 권위. external log는 파생 투영 |
| 행 형식 | `failure-events.jsonl`, `schema_id=o24.engine_v2.external_event/1.0.0` |
| event_id | `sha256(domain ‖ len(u64 BE)‖token ‖ len‖terminal_sha256_hex ‖ len‖terminal_status)` — 필드 경계 고정 |
| 직렬화 | append는 `runs/locks/log.lock` 전용 lock으로 직렬화(다른 token 동시 append도 행 손상 없음) |
| 중복 | 동일 event_id + 동일 terminal digest → `ALREADY_PRESENT` |
| 충돌 | 동일 event_id + 다른 digest → `DEFERRED` (rewrite 금지) |
| torn tail | `DEFERRED`, 로그 절대 재작성·절단 금지 |
| reconcile | 변형된 marker만 투영, 완료 marker 없으면 skip, 재실행 멱등 |
| receipt/ledger 결속 | marker가 문서 digest를 보유, `evidence_matches_marker`로 대조 |
| 발행 | `publish_evidence_document` — create-new, 기존 문서 덮어쓰기 금지 |

## 검증 (단위)

- `cargo test -p betelgeuze-docking-search --all-targets --offline` → **152 passed / 0 failed**
- 신규 통합 테스트 6: receipt 결속(변조·삭제 탐지), 발행 1회성, reconcile 멱등, torn tail DEFERRED, 중복 충돌 DEFERRED, 비정규 marker 거부
- fmt / clippy `-D warnings` PASS

## 경계·미구현

- legacy 1.0 reader는 Engine V2에 존재하지 않는다(1.0 writer 이력 없음). 알 수 없는 버전·비정규 marker는 fail-closed로 거부하며, 이 결정은 단위 06 문서에 명시한다.
- external log는 권위가 아니므로 재작성·복구 API를 제공하지 않는다.
- envelope 결속은 후속 단위(evidence I/O)에서 다룬다.
