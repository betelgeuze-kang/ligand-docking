# O24 ↔ Engine V2 64-slot 의미 대응 설계 (DESIGN_ONLY)

기준: main `6d7e3b700` 파악 + O24 후보 `b1ed53c56`. 코드 변경 없음.

## 1. 양쪽 모델

| | O24 (candidate) | Engine V2 (main) |
|---|---|---|
| 상수 | `SELECTION_SLOT_COUNT = 64` | `FIXED64_CANDIDATE_COUNT = 64` |
| 슬롯 | AUTHORED slot 0..63 (선택 결과) | `Fixed64Slot` 0..63 (lane 배정) |
| 인덱스 | `CandidateIndex`(압축 후 후보 순번) | `RETAINED_SOURCE_INDICES`(소스 인덱스 보존) |
| 순위 | `SelectionRank` | `TRUE_CONFORMER_SLOT_RANKS` |
| 출력 | `SnapshotRow`(slot 순서) | `fixed64` 행/lane 산출 |
| 구조 | `selection_slots(candidates, indices, label)` → 64개 완전 순열 강제 | `fixed64_pipeline`이 lane 범위를 배정 |

## 2. 대응 가설

- allocation slot(i) ↔ selection slot(i) — 둘 다 "제품이 쓰는 64개 저해상도 슬롯".
- source index ↔ candidate index — 단, O24는 압축 후 순번, Engine V2는 원본 인덱스 보존 → **동치 아님**. 매핑 시 원본→압축 매핑표 필요.
- lane 범위(`FIXED64_LANE_RANGES`)는 O24의 coarse/detailed 할당과 대응 예상.

## 3. 이식 전에 고정할 불변조건

1. **완전성**: 64 슬롯·64 인덱스, 0..63 순열.
2. **전단사**: slot ↔ candidate index (중복·누락 0).
3. **순서 규약**: SnapshotRow는 slot 순서(Engine V2 lane 순서와의 관계 명시).
4. **결정성**: 동일 입력 → 동일 슬롯.
5. **라벨**: 오류 메시지 라벨 규약 유지("coarse").
6. **순위 재정의**: `TRUE_CONFORMER_SLOT_RANKS`와 `SelectionRank`가 같은 순위 계약인지 확정.

## 4. 배치와 인터페이스(초안)

- 신규 모듈 `fixed64_selection_mapping` 또는 `selection_api` 내부 헬퍼:
  `fn selection_slots_from_fixed64(allocation: &Fixed64Allocation) -> Result<[usize; 64], SearchError>`
- 기존 `fixed64`/`sampling_pool` 확장 우선(병렬 엔진 금지), 순수 함수로 유지.

## 5. 검증 계획 (0 evaluator call)

- fixed64 fixture(`tests/fixed64_allocation.rs` 등)의 64-슬롯 산출을 입력으로 O24 불변조건 C17–C21 상당 테스트 작성.
- 경계 테스트: 중복 인덱스, 범위 밖, 누락 슬롯, 길이 오류.
- 엔진 상태 전이·제품 인터페이스는 다음 단위에서.

## 6. 미해결 질문

- lane 배정이 이미 선택 결과인지(O24 selection과 동일 역할)? → fixture 출력 대조로 판정.
- RETAINED_SOURCE_INDICES vs CandidateIndex 변환 위치(parser 단계 vs mapping 단계).
