# O24 R53E — 수용 정책 parity 검증 (P0)

- 브랜치: `integration/o24-r53e-docking-search`
- 성격: 테스트 전용. 제품 소스 변경 없음(`src/refine.rs`의 `#[cfg(all(test, feature = "research-instrumentation"))]` 모듈만 추가).
- 평가기 호출: **0회** (모의 평가기 사용).
- 배경: GPT 검토(2026-12-08)에서 기준기(`CommitUnconditional`)와 backtracking(`energy <= state.energy`)을 별도 수용 정책으로 규정하고 parity 테스트를 요구.

## 추가한 테스트 (`refine::acceptance_policy_parity`, 5건)

| 테스트 | 고정하는 계약 |
|---|---|
| `no_rejection_parity_evaluates_identical_poses` | 거절이 없는 경로에서 두 정책이 **같은 순서로 같은 pose를 평가**하고 호출 수·최종 좌표가 동일 |
| `rejection_keeps_committed_state_and_retries_from_the_same_base` | 최초 거절 이전 제안이 동일, 거절된 상승 후보는 커밋되지 않음, 재시도는 같은 기준 상태에서 α만 0.5로 변경 |
| `exhausted_retries_keep_the_state_and_report_trials_exhausted` | 재시도 소진 시 좌표 보존 + `TrialsExhausted` 명시 |
| `non_finite_energy_is_rejected_without_committing` | NaN 에너지는 수용되지 않고 α 축소 재시도로 진행 |
| `repeated_runs_are_bitwise_identical` | 동일 입력에서 좌표·호출 수 비트 단위 결정론 |

- 모의 퍼텐셜: 시작점에서 +x로 0.075 Å 떨어진 우물(`E = 3k(δ−d)²`, `k = 1000`). α=1 스텝(0.25 Å 클램프)은 우물을 지나쳐 에너지 상승, α=0.5(0.125 Å)는 하강 — 실제 1004 분기와 같은 구조.
- 무거절 대조는 이차 퍼텐셜(`E = Σ|x|²`).

## 실행

```
cargo test -p betelgeuze-docking-search --features research-instrumentation --lib acceptance_policy_parity
```

- 결과: **5 passed / 0 failed** (0.00s).
- 전체 스위트 회귀 없음: lib 206/0/5, gate_a 1, instrumentation 7, r2_selection_api 52, search_contract 21, short_range 6, trajectory_abi_mock 6, doc 0.

## P1 (최초 분기점 재현) 상태

- 실데이터 재현 증거는 R46 본 실행에 이미 있다: 983 step 2(α=1 6,466.0 거절 → α=0.5 728.9 수용), 1004 step 5(α=1 10,860.4 거절 → α=0.5 2,386.7 수용).
- 인과 효과는 위 `rejection_keeps_committed_state_and_retries_from_the_same_base`가 같은 구조로 고정한다.
- 별도 실평가기 재실행(P1)은 R46과 중복되므로 **추가 호출 없이** 수행하지 않았다. 필요 시 983/1004 각 arm의 분기점까지 재생(약 18회)으로 확장 가능.

## 남은 항목

- 계약 ②(legacy 1.0/1.1 세대 간 terminal 중복 제거) 구현 — 별도 변경 단위, 병합 HOLD 유지.
