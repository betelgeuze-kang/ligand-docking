# Engine V2 이식 — 단위 06 완료 증거

STATUS: MERGED · main `1edf40087` · 2026-12-09

이 문서는 단위 01–06의 병합 완료 상태, P0 3건의 폐쇄 증거, 최종 main 회귀,
CI 상태, 문서 계약, 미검증 항목을 한 곳에 고정한다. 코드 변경은 없다.

## 1. 병합 체인

| 항목 | 값 |
|---|---|
| PR | #640 `Engine V2 port: evidence transaction boundary` |
| base | `main` `271a78618` (단위 05 병합 상태) |
| PR head | `bb99e4ae4` |
| merge commit | `1edf40087` (squash, 2026-12-09 09:35:32Z) |
| main head | `1edf40087` |

포함 커밋(요지):

| 커밋 | 내용 |
|---|---|
| `8b96a5e57` | U1 T1 typed error kind (`SearchErrorKind`) |
| `56ada6110` | U2 64-slot 구조 검증 + 순수 admission |
| `62480eb83` | U3 64-slot 의미 대응 계약 |
| `264352070` | U3 문서·#632 분리 계획 |
| `e831cebd1` | U5 evidence lock·claim·marker (초기 lock 경화 포함) |
| `1e4a79bfe` | P0 lock 경화 1차 (stale 회수 경쟁 대응) |
| `e89697791` | 테스트를 `search_contract` 타깃으로 통합(cargo target inventory 보존) |
| `b50cff736` | Codex P2 3건 수정 (canonical row, run-dir 결속, release 오류 전파) |
| `1db7ccafd` / `0735a2a01` | 통합 stored-evidence reader + 문서 |
| `040cbd488` | strict external record + 회수 격리 |
| `6a722ccd5` | **P0-1** 커널 `flock` 전환 (user-space 회수 제거) |
| `6f8287bb3` | **P0-2** 절단 claim 회귀 테스트 |
| `5c1f8399c` | 미커밋 토큰 투영 거부 테스트 |
| `ba098dd55` | `rust_engine_v2/Cargo.lock` 갱신 (rustix 반영) |
| `bb99e4ae4` | **P0-3** raw append 경계 폐쇄 + 투영 단일 임계구역 + 문서 정정 |

## 2. P0 3건 폐쇄

| P0 | 계약 | 증거 |
|---|---|---|
| P0-1 lock 회수 TOCTOU | 고정 경로 커널 advisory lock, 파일 rename/unlink 금지, 회수 알고리즘 제거, pid/nonce는 진단 breadcrumb | `6a722ccd5`; `a_held_kernel_lock_is_exclusive_until_released`, `a_crashed_holder_is_released_by_the_kernel_and_two_contenders_never_both_hold_it` |
| P0-2 claim 판독 분열 | 단일 strict `parse_token_claim`(schema/token/approval/null/레이아웃/정확 바이트/round-trip), `matches`·`records_token` 동일 파서 | `6f8287bb3`; `a_truncated_claim_is_unknown_for_admission_and_projection` |
| P0-3 공개 raw append | `EvidenceRoot::append_external` 제거(compile-fail doctest로 고정), 쓰기는 `selection_external_log` private, 공개 경로는 `project_verified_commit`/`reconcile_external_log`만. 투영은 token lock → 검증 → log lock → append 단일 임계구역 | `bb99e4ae4`; doctest 1건 |

## 3. 최종 main 회귀 (`1edf40087`)

| 검사 | 결과 |
|---|---|
| `cargo fmt --all -- --check` | PASS |
| `cargo clippy -p betelgeuze-docking-search --all-targets -- -D warnings` | PASS |
| crate 테스트 | **182 passed / 0 failed** (181 + doctest 1) |
| `rust_engine_v2` PyO3 `cargo check --offline --locked` | PASS |

타깃별: lib 75 · search_contract 49 · fixed64_allocation 10 · geometric 5 ·
placement 14 · producer 7 · scorer_v1 15 · short_range 6 · doctest 1.

## 4. CI 상태

- 필수 21 context: PR head `bb99e4ae4`에서 전부 SUCCESS, 그 상태로 squash merge.
- `mergeStateStatus`는 병합 시점 UNSTABLE — 필수 실패가 아니라 비필수 workflow 실패 때문.
- 비필수 실패/변동:
  - `native-cpu-wheel (3.12)`는 `rust_engine_v2/Cargo.lock`이 `--locked`와 불일치해 첫 실행 실패 → `ba098dd55`에서 lock 갱신 후 통과.
  - `macos-export-boundary`는 rollup에 실행 취소(cancelled) attempt와 재실행 pass가 함께 남아 있다. 필수 아님.
- PR 1건이 트리거하는 workflow는 63개(매트릭스 포함), 필수 체크 21개.

## 5. 문서 계약

| 문서 | 상태 |
|---|---|
| `docs/o24/r53e-engine-v2-unit6a-external-log.md` | 병합됨 |
| `docs/o24/r53e-engine-v2-unit6b-boundary.md` | 병합됨 — 커널 flock 계약, 181 tests, "제거된 구현 이력" 명시 |
| `docs/o24/r53e-engine-v2-unit7-addendum.md` | 별도 브랜치 `agent/o24-07-design` `61646d290` — marker 게시 실패 판정을 관측 상태 기준으로 분리 |
| `docs/o24/r53e-engine-v2-canonical-check.md`, `r53e-engine-v2-port-mapping.md`, `r53e-pr-632-unit-split.md` | 병합됨 |

## 6. 미검증·한계 (정직한 범위)

- legacy 1.0 운영 호환: **NOT_VERIFIED** — 저장소에 1.0 writer/실물 증거가 없음. reader는 1.1 canonical만 수용하고 1.0·손상은 fail-closed.
- V1/V2 저장 경로 공유 여부: **미확인** — 단위 07 착수 시 확인 항목.
- 내구성: 파일 `sync_all`은 하되 디렉터리 fsync는 하지 않는다. 프로세스 종료·강제 kill은 지원, 전원 장애 시 디렉터리 엔트리 내구성은 미보장.
- `#[ignore]` 테스트 0건.

## 7. 범위

최적화기·평가기·스코어링·과학 실험 변경 0. 이 단위는 Engine V2 정본 코어의
evidence transaction 경계(lock·claim·marker·receipt/ledger·external projection)를
닫는 것이며, 실제 run 경로 연결(단위 07)은 별도 설계 승인 후 진행한다.
