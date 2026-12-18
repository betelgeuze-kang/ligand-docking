# 단위 04 초안 — 영속 상태·reconcile 계약 (DRAFT, 구현 전)

목적: admission 결정표의 **영속 입력과 권위 상태**를 확정한다. 파일 I/O 구현은 단위 05.

## 1. 권위 상태(단일)

| 상태 | 소유 | 다른 증거와의 관계 |
|---|---|---|
| `token claim` | runs/locks/<token>.claim.json | 소유권의 유일한 권위. receipt/log는 파생 |
| `terminal marker` | runs/<token>/terminal-commit.json | 완료의 권위. receipt·ledger·envelope·payload digest를 **참조** |
| `external log` | runs/failure-events.jsonl | 파생 투사(append-only). 정본 아님 |

규칙: 어느 하나도 독립 정본이 아니다 — claim이 권위, marker는 완료 시점, log는 재구성 가능한 투사. 서로 불일치하면 **자동 성공 금지**, Conflict/Indeterminate로 보고.

## 2. 상태 전이표 (초안)

| 현재 영속 상태 | 조건 | 결정 |
|---|---|---|
| claim 없음 | approval 유효 | Ready → claim 기록 후 실행 |
| claim 없음 | approval 없음 | ApprovalRequired |
| claim 존재·완료(marker) | status 일치 | AlreadyCommitted (이번 admission 미소비) |
| claim 존재·완료 | status 불일치/부분 | CommitStateUnknown |
| claim 존재·미완료 | claim 검증 + approval | RecoveredIncomplete |
| claim 존재·미완료 | claim 검증 + no approval | RecoveryRequired |
| claim 존재·미완료 | claim 검증 실패 | CommitStateUnknown |
| 읽기 불가 | — | CommitStateUnknown |

## 3. reconcile 계약 (초안)

- 판정 순서: **Conflict > Indeterminate > Equivalent > Absent**, 같은 token 스캔, 단일 lock 임계구역.
- identity I = (token, terminal_status, receipt_sha256, ledger_sha256). envelope는 integrity 참조만.
- Equivalent → append 0, CrossGenerationDuplicate 보고. Conflict → 기존 행 보존, 새 행 append 금지. Indeterminate → 기존 행 보존, 미결 보고. Absent → 1회 append.
- legacy marker(1.0)와 ACD2(1.1) 모두 읽되, **legacy event id/digest를 재생성하지 않는다**(기존 행 불변).
- report: `examined, appended, already_present, equivalent, conflict, indeterminate, deferred` (T1 option B 계약).

## 4. 미해결 (단위 04 구현 전 결의 필요)

- claim 파일 schema/버전과 내구성(fsync 범위).
- lock 임계구역과 claim 기록 순서(claim 기록 전 lock 해제 금지 여부).
- crash 복구 절차: claim만 있고 marker 없음 → RecoveredIncomplete의 정의(재계산 vs 재사용).
- approval digest 결속: approval YAML 항목과 claim 필드 매핑.
- 실제 run 연결 시 기본 비활성 플래그 이름/기본값.

## 5. 구현 상태 (2026-12-09, 단위 04 착수분)

구현: `rust/betelgeuze-docking-search/src/selection_evidence.rs`

| 슬라이스 | 상태 |
|---|---|
| evidence root 레이아웃(`runs/`, `runs/locks/`) + symlink/파일 거부 | **구현** |
| token claim: `runs/locks/<hex>.claim.json`, create-new only, 재기록 금지 | **구현** |
| terminal marker: `runs/<token>/terminal-commit.json`, schema `1.1.0`, create-new only | **구현** |
| `persisted_decision`: claim+marker → admission 결정표 | **구현**(순수, admission 미소비) |
| claim 결속 검증(토큰·approval 일치) | **구현**(렌더 바이트 일치, 불일치 → CommitStateUnknown) |
| marker 없음 + claim 일치 → RecoveredIncomplete / RecoveryRequired | **구현** |
| token lock(owner 파일 O_EXCL, stale 회수) | **구현**(단위 05) |
| external log · reconcile | **미구현**(단위 05) |
| crash 경계(claim-only 재시작, 손상 marker fail-closed) | **구현**(단위 05) |

결정론: claim/marker는 타임스탬프를 기록하지 않는다 — 동일 입력 → 동일 바이트. `created_at`이 필요하면 주입 가능한 clock으로 분리 후 별도 계약.

테스트 6건(`selection_evidence::tests`): 레이아웃, claim create-new/결정성, marker create-new/digest 안정, 결정표 전이(Ready→RecoveredIncomplete→AlreadyCommitted, admission 미소비), 불일치 fail-closed, approval 부재 분기. 전체 **140 passed / 0 failed**.


## 6. 단위 05 — 락·내구성·crash 경계 (2026-12-09)

| 슬라이스 | 구현 |
|---|---|
| token lock: `runs/locks/<hex>.lock` owner 파일을 `create_new` 로 생성 | ✅ |
| 동시 소유자: 살아 있는 pid면 `Ok(None)`(contended), 죽은 pid면 1회 회수 | ✅ |
| guard drop/`release()` = 파일 제거, 명시적 해제 | ✅ |
| claim/marker 파일 내구성: `write_all` + `sync_all` | ✅ |
| crash 창: claim 후 사망 → `RecoveredIncomplete` | ✅ |
| 손상 marker(스키마 불일치) → `CommitStateUnknown` (fail-closed) | ✅ |
| 락·claim 보유 후 완료(marker) → `AlreadyCommitted`, 재기록 `AlreadyExists` | ✅ |

MSRV(1.85) 제약으로 `File::try_lock`(1.89+)을 쓰지 않고, owner 파일 O_EXCL + `/proc/<pid>` 생존 확인으로 구현했다. 락 파일 자체는 증거 문서가 아니며(권위 상태는 claim → marker), 크래시로 남은 staleness 는 1회 회수 후 실패 시 명시적 I/O 오류로 돌린다.

테스트 6건 추가(락 배타, drop 해제, stale 회수, claim-only 재시작, 손상 marker, 완료 후 재기록 거부). crate 전체 **145 passed / 0 failed**.
