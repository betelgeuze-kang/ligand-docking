# 단위 03 — 64-slot 의미 대응 계약

계약 ID: `o24.engine_v2_64slot.correspondence/1.0.0` (Engine V2 소스, 버전 지정)
구현: `rust/betelgeuze-docking-search/src/selection_correspondence.rs`

## 1. 실제 후보 생성 경로 근거

`src/fixed64.rs`의 동결된 레인 표(`FIXED64_LANE_RANGES`, `fixed64.rs:64-76`)와 `build_slot`(`fixed64.rs:653-800`)을 근거로 슬롯별 출처를 확정했다.

| 계열 | 슬롯 | 수 | 출처 식별자 |
|---|---|---|---|
| Control | 0–7 `PocketCenteredControls` | 8 | `v7_control_source_index = lane_offset` |
| Control | 8–23 `UniformSourceControls` | 16 | `v7_control_source_index = lane_offset + 8` |
| DeterministicSo3 | 24–35 | 12 | `so3_sequence_index = lane_offset` (0..11) |
| TrueConformer | 36–43 | 8 | `so3_sequence_index = lane_offset`, rank = `TRUE_CONFORMER_SLOT_RANKS[offset]` = [2,3,4,5,6,7,8,2] |
| FeaturePair | 44–47 / 48–51 / 52–55 / 56–57 / 58–59 | 16 | `pair_ordinal = lane_offset` (feature receipt 키가 lane_offset) |
| Retained | 60–63 | 4 | `retained_source_index = RETAINED_SOURCE_INDICES[offset]` = [36,45,54,63] |

계열 합계 24 + 12 + 8 + 16 + 4 = **64**.

## 2. 슬롯 ↔ 후보 대응 관계

| 관계 | 해당 슬롯 | 의미 |
|---|---|---|
| 1:1 | Control 24, DeterministicSo3 12, FeaturePair 16 | 슬롯 1개 = 출처 1개 |
| 1:N | TrueConformer rank 2 → 슬롯 **36, 43** | 동일 conformer가 2슬롯에 결속. 배치는 다르므로 후보 동일성 **미입증** |
| N:1 (선언 중복) | 60←36, 61←45, 62←54, 63←63 | exact passthrough. **새 후보 아님** |
| N:M (미해결) | FeaturePair 내 lane_offset 중복 가능성 | receipt 키가 offset이므로 슬롯별 receipt는 다르나, 좌표 동일성 미입증 |

`declared_duplicate_count() == 4`. 64슬롯이 64개 서로 다른 유효 후보라는 주장은 **하지 않는다**(retained 4 + conformer 공유 1쌍).

## 3. 식별자 불변조건

1. `SlotId` = 0..63 구조 위치. 후보 ordinal과 **동일시 금지**.
2. `SourceProvenance` = (계열, lane_offset 유래 ordinal). 동일 계열·동일 ordinal = 동일 출처(결정론).
3. `CandidateIdentity` = 출처 수용체(receipt)+배치. 슬롯 대응표는 identity를 확정하지 않고 **관계만** 기록한다.
4. `CandidateOrdinal` = 수용(selection) 이후 부여되는 순서. SlotId를 ordinal로 쓰지 않는다.
5. Retained 슬롯은 출처 ordinal을 보존하되 새 후보로 세지 않는다(회계 시 N:1 규칙 적용).
6. 동일 inventory → 동일 slot receipt(기존 `allocation_and_slot_receipts_are_repeat_stable` 검증). 대응표는 순서 무관(좌표계 회전·병렬 실행에 영향 없음 — 순수 함수).

## 4. 결정론적 테스트

| 테스트 | 위치 | 검증 |
|---|---|---|
| `origin_for_every_frozen_slot_is_total_and_classified` | `selection_correspondence.rs` | 64슬롯 전부 계열 분류·범위 |
| `conformer_ranks_repeat_exactly_for_the_frozen_table` | 동 | rank 2 → [36,43], 3..8 단일 |
| `retained_slots_pass_through_the_frozen_source_ordinals` | 동 | 60–63 → [36,45,54,63] |
| `lane_offsets_outside_the_lane_are_rejected` | 동 | 음성(범위 밖) |
| `selection_correspondence_separates_slots_from_candidate_ordinals` | `tests/fixed64_allocation.rs` | 계열 합계 (24,12,8,16,4), 공유·중복 관계 |

evaluator 호출 0. 엔진 rebuild 없음.

## 5. 대응 불가·미입증 사례 (그대로 남김)

- `UNPROVEN`: retained 60–63의 좌표가 원천 슬롯(36/45/54/63)과 **바이트 동일**한지 — passthrough 근거는 `generation_parent`와 ordinal 결속뿐.
- `UNPROVEN`: 슬롯 36과 43(같은 rank 2)의 좌표 동일성.
- `UNPROVEN`: FeaturePair 슬롯 간 좌표 중복 가능성.
- `UNPROVEN`: O24 `CandidateIndex` 순서와 이 대응표의 ordinal 순서 동치성 — O24는 수용 후 압축 순서를 쓰므로 별도 정의 필요.
- `NOT_APPLICABLE`: 64개 distinct 후보 회계 — retained 4개는 중복이며, O24 snapshot이 distinct 64를 요구하면 retained를 별도 처리해야 함.

## 6. 하지 않은 것

검색 정책·후보 생성 변경 0. evaluator/좌표 계산 0. 제품 run 경로 미연결(단위 07까지 기본 비활성).
