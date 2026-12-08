# O24 R53E — T6 기준점 고정 (2026-12-08)

## 1. 소스 기준점

| 항목 | 값 |
|---|---|
| 브랜치 | `agent/docking-search-v2` |
| 로컬 HEAD | `5dfe87749` |
| 원격 HEAD | `origin/agent/docking-search-v2` = `5dfe8774970a78ebd79e7ecf61af64b39c3bd112` |
| 병합 커밋 | `b461fc82a` (부모 `8eef71017` + `7aadc6abc`) |
| P0 정합성 테스트 | `591ff544f` — 병합 트리에 포함(ancestry 확인) |
| `src/search.rs` | `8c365f9b8f705658…` |
| `tests/r2_selection_api.rs` | `a48245092911cfcd…` |

회귀 기준: lib 218 passed / 0 failed / 5 ignored, r2 52/52, 보존 5파일 통과, doc 0
(`integration/logs/merge-full-b461fc82a.log`).

## 2. 완료된 계약

| 계약 | 상태 | 증거 |
|---|---|---|
| ① 정상 admission 후 SnapshotAssembly 실패 보존 | 검증 완료 | `r53e_admitted_plan_reaches_snapshot_assembly`, lib unit `admitted_run_with_duplicate_refinement_slot_fails_at_snapshot_assembly` |
| ② 세대 간 terminal 중복 제거 | 승인·병합·푸시 | `docs/o24/r53e-contract-2-legacy-dedupe.md`, cross-process 2건 + 패자 재시도 |

## 3. 잔여 HOLD (명시적 분리)

| 항목 | 상태 | 비고 |
|---|---|---|
| 실제 운영 1.0 산출물 호환성 | NOT_VERIFIED | 배포 계약 존재 시에만 차단 |
| 역사적 1.0 writer 재현 | NOT_REPRODUCIBLE | reader만 보존 |
| power-loss 내구성 | 미주장 | 별도 내구성 계약 |
| 국내 배포 계약 승인 | HOLD | 소스 병합과 별개 |
| 옵션 B 전용 카운터 | 후속(T1) | 스키마 확장 |

## 4. R46·후속 재현 기준점

| 항목 | 값 |
|---|---|
| 입력 fixture | `6042cd23…` (114,638 B) |
| fingerprint | `45d73b31…` |
| evaluator | `05d40f75…` (1,212,704 B) |
| closure | `0637893d…` |
| 실험 대상 state | 983, 1004, 564(325), 834(6500) |
| R46 결과 | `artifacts/ranking/r46_backtracking/RESULT.json` `fb230185…` |
| 후속 결과 | `artifacts/ranking/r46_followup/FOLLOWUP.json` `f169ce7a…` |
| R41 스코어링 데이터 | `O24-R41-1P62-SCORING-REPS-TOP10.csv` (동결 참조) |

R46·후속 결과는 이 기준점의 커밋에서 재생성 가능하며, 새 실험은 이 기준점 대비 diff로 기록한다.

## 5. 로컬 정리

- 통합 worktree `docking-o24/integration/r53e-docking-search` 제거(clean 상태, HEAD `7aadc6abc`).
- 로컬 브랜치 `integration/o24-r53e-docking-search` 삭제 — HEAD에 병합됨을 `git branch --merged`로 확인.
- 원격에는 병합 결과만 존재하며, 통합 브랜치는 푸시된 적 없음.

## 6. 다음 단계 (GPT 판정 순서)

T1(옵션 B 카운터, 별도 커밋) → T3(P2 potential 재설계, 게이트 G0–G8 통과 후 최대 240콜).
