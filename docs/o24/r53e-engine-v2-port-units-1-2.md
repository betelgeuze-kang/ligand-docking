# O24 → Engine V2 이식 단위 1·2 기록

기준: main `6d7e3b700`, branch `agent/o24-engine-v2-port`.

## 단위 1: 64-slot 선택 슬롯 검증 (구현)

`src/selection_slots.rs` — fixed64 allocation을 O24의 64-slot 계약 관점으로 읽는 **구조 검증** 계층.

- `selection_slots_from_fixed64(&Fixed64Allocation) -> Result<SelectionSlotTable, SearchError>`
- 검증(실패 시 `InternalInvariant`, fail-closed):
  1. slot_index가 0..63의 **완전 순열**(중복·누락 거부)
  2. slot이 자기 lane 범위 안에 있음 + `lane_offset == index - lane_start`
  3. lane 클래스별 소스 결속이 정확히 하나
- `SelectionSlotSource`: `V7Control(u32)` | `So3{sequence_index, true_conformer_rank}` | `Retained(u32)` | `FeaturePair`

| lane 클래스 | 슬롯 수 | 결속 |
|---|---|---|
| PocketCentered+UniformSource | 24 | `V7Control` |
| Deterministic+TrueConformer So3 | 20 | `So3` |
| LigandDonor~PrincipalAxis feature | 16 | `FeaturePair` |
| PairedRetainedControls(60–63) | 4 | `Retained` |

테스트(`tests/fixed64_allocation.rs`): `selection_slots_mirror_the_allocation_and_bind_one_source_each`, `selection_slots_are_deterministic_for_equal_inventories`. evaluator 호출 0.

> 이 단위는 **대응 검증**이지 O24 `CandidateIndex`↔V2 source index의 의미 등치는 아직 아님(설계 문서 §6 미해결 질문).

## 단위 2: admission 수명주기 계약 (구현)

`src/selection_admission.rs` — O24 admission/evidence 진입 계약의 **순수 계산 슬라이스**.

- `SelectionAdmission`: token, approval digest, consume/is_consumed (재소비 no-op)
- `StoredTokenEvidence { Absent, Committed, Incomplete{claim_verified}, Unreadable }`
- `admission_decision(...)`:
  - Committed → **AlreadyCommitted**(이번 admission 미소비)
  - Unreadable → **CommitStateUnknown**
  - Incomplete+claim verified+approval → **RecoveredIncomplete**
  - Incomplete+claim verified+no approval → **RecoveryRequired**
  - Incomplete+claim unverified → **CommitStateUnknown**
  - Absent+approval → **Ready**(소비) / Absent-no approval → **ApprovalRequired**
- 테스트 6건: Ready 소비 1회성, replay 미소비, recovery 3분기, fail-closed, approval 보존.

## 검증

| 명령 | 결과 |
|---|---|
| `cargo fmt --all -- --check` | PASS |
| `cargo clippy -p betelgeuze-docking-search --all-targets --locked -- -D warnings` | PASS |
| `cargo test -p betelgeuze-docking-search --all-targets --locked` | **129 passed / 0 failed** (직전 121 + 신규 8) |

## 상태 갱신 (O24-R53E-PORT-MAPPING)

| 단위 | 이전 | 현재 |
|---|---|---|
| T1 typed error | PARTIAL | **DONE** (PR 커밋 8b96a5e57) |
| 64-slot 매핑 | PARTIAL | **PARTIAL(구조 검증 완료)** — 후보 인덱스 의미 대응 남음 |
| admission 수명주기 | ABSENT | **PARTIAL(계약 슬라이스 완료)** — evidence I/O 결선 남음 |
