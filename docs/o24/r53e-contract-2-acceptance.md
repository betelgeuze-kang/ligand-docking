# O24 R53E 계약 ② — 마무리(수용) 기록

상태: ACCEPTED_LOCAL. 병합·푸시는 사용자 HOLD 유지.

## 무엇이 확정되었나

| 항목 | 상태 | 근거 |
|---|---|---|
| 교차 세대 동일 terminal 미중복 기록 | 구현·검증 | `src/search.rs` `append_external_event_once` 정체성 판정 |
| 정체성 = token + terminal status + receipt + ledger | 구현·검증 | envelope 제외(교차 세대에서 변경 가능) |
| 판정 우선순위 Conflict > Indeterminate > Equivalent > Absent | 구현·검증 | `external_identity_judgement` |
| 로그 불변(덮어쓰기·재작성 없음) | 구현·검증 | Conflict/Indeterminate는 기존 행 보존 후 Deferred |
| legacy event_id/digest 재생성 없음 | 구현·검증 | id는 marker digest 기반 그대로 |
| 보고 카운터 option B | 구현·검증 | `examined/appended/already_present/equivalent/conflict/indeterminate/deferred` |
| 동일 프로세스 경합 1회만 기록 | 검증 | `concurrent_equivalent_terminal_appends_once` |
| 교차 프로세스 동등/충돌 경합 | 검증 | `cross_process_*` (실제 child process, stdio 배리어) |
| legacy 1.0 실산출물 호환 | **NOT_VERIFIED** | 실측 아티팩트 부재(합성 fixture만 존재) |

## 코드·커밋

- 구현: `efb3b5b48` (교차 세대 정체성), `88d63f66c` (심의 P0 후속: 우선순위, Null≠Missing, 락 범위, 테스트)
- 카운터(T1 option B): `bf8c77971`
- 병합: `b461fc82a` (integration/o24-r53e-docking-search) — 이후 `5dfe87749`까지 푸시됨
- 푸시: 2026-12-08 `5dfe87749..56cfd3c9e` (f2b5fc042, bf8c77971, 56cfd3c9e) → `origin/agent/docking-search-v2`

## 테스트

`src/search.rs` 단위: `external_identity_tests` 12건(교차 세대 동등/충돌/미판정/우선순위/동일 id 다중 레코드/Null vs Missing/동시성 2건/크래시 경계/교차 프로세스 2건), `external_counters_tests` 4건.
통합: `acd2_legacy_terminal_marker_without_event_payload_is_accepted`(재조정 2회, 로그 바이트 불변, `(0,0,0,1)`).

최종 스위트(동일 리비전): lib **221 통과 / 0 실패 / 5 ignored**, r2_selection_api **52/52**, gate_a 1, instrumentation 7, search_contract 21, short_range 6, trajectory 6, doc 0.

## 남은 것

- legacy 1.0 실산출물 확보 시 재검증(현재는 합성 fixture만).
- 병합 재심의: 사용자 HOLD. 미푸시 커밋 2건의 푸시 승인 필요.

## 산출물

- 설계: `artifacts/prep/r2-selection-api-a2-evidence/p0/acd2/round53e/O24-R53E-CONTRACT-2-LEGACY-DEDUPE-DESIGN.md`
- 구현 노트: `docs/o24/r53e-contract-2-legacy-dedupe.md`
- 다표적 진단(P1): `artifacts/ranking/p1_multi_target/O24-P1-MULTI-TARGET.md`
