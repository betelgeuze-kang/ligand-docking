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
