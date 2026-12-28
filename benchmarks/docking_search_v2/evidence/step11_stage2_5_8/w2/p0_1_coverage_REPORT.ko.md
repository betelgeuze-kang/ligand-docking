# Stage 2.5.8 W2 · P0-1 원장 동적 재집계 및 A03 전용 열 보완

- 기준 커밋: `8313b42173444d5d37fd662f85c8a3e2d6c8f4cd` (Stage 2.5.7 동결 제출)

## 1. 보존 범위와 방법
- Stage 2.5.7 원장을 수정하지 않고 읽기 전용 입력으로 사용했다: `recomputed_position_ledger.tsv` (88행), `recomputed_pair_results.tsv` (8행).
- 원장 SHA-256: `137ffc9ea96f7a50ff0c477d726429eb8e6911d9cb4795ce755f5b7bd2bb66a7`
- 쌍 결과 SHA-256: `478c27cedd70a57d6caf23c3c9a47c251e84cc86c4a1a7732998817ddc71bd27`
- 개선된 코드는 88개 위치 원장 행에서 쌍별·전역 소계를 매번 동적으로 계산한다. 중앙 `coverage.csv`는 계산 입력으로 사용하지 않고 교차검증에만 사용했다.

## 2. 쌍별 동적 재집계

| pair_id | total | SUPPORTED | PARTIAL | ALIGNED_NO_POCKET | INDETERMINATE | WEAK | NO_DOMAIN_HIT | named | unrepresented | gate | label_match | joint |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| M56_A01 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 2 | 0 | True | True | True |
| M56_A02 | 16 | 16 | 0 | 0 | 0 | 0 | 0 | 16 | 0 | False | False | False |
| M56_A03 | 50 | 0 | 12 | 20 | 0 | 18 | 0 | 50 | 0 | True | True | True |
| M56_P01 | 9 | 6 | 0 | 0 | 3 | 0 | 0 | 9 | 0 | True | False | False |
| M56_P02 | 8 | 3 | 0 | 0 | 5 | 0 | 0 | 8 | 0 | True | False | False |
| M56_P03 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | True | True | True |
| M56_N01 | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 1 | 0 | False | False | False |
| M56_N02 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | True | True | True |

- 전용 열 `WEAK_DOMAIN_NO_POCKET_SUPPORT` 추가: M56_A03 20 + 12 + 18 = 50, 전체 WEAK=18건.
- 전체 범주 합계: 88/88 (누락 0, 중복 0, 신규 미분류 0, 분모 불일치 0).
- 기존 규칙 보존: gate pass 6/8, label match 4/8, 동시 만족 4/8.
- 실패 쌍: gate `M56_A02, M56_N01`; label mismatch `M56_A02, M56_N01, M56_P01, M56_P02`.

## 3. Fail-closed 무결성 가드
- 누락 행/쌍, 중복 `pair_position_id`·사이트 조합, 미분류 신규 호출값, 알려졌지만 미표현된 호출값, 쌍별·전역 분모 불일치, pair gate와 원장 gate 불일치를 `CoverageAggregationError`로 차단한다.
- 기존 2.5.7 판정·기대 라벨·규칙 ID·기준값은 변경하지 않았으며, A03 32/50 집계 누락만 전용 열로 복원했다.

## 4. 중앙 coverage.csv 교차검증
- 논리 출처: `followup-s257/review-8OoEQQ0f/coverage.csv`, SHA-256 `ec06aaa88b60a58e251183820a40b925b1c8990f10b607dbb7753d4761144002`; 계산 입력으로 사용하지 않음 (`used_as_aggregation_source=false`).
- 중앙 8쌍의 전체·범주·gate·match·복원된 WEAK 수가 본 동적 재집계와 모두 일치했다.

## 5. 범위와 미해결
- 이 산출물은 원장 보존·재집계 정합성 보완이며, 규칙 재판정·구조 좌표 재계산·A02/N01 기대 라벨 변경을 수행하지 않는다. M56의 기존 과학적 결론과 미해결 쟁점을 그대로 보존한다.
- 중앙 수용은 별도이며, 공식 K=101 및 G4·G6·R4.1 차단 상태는 변경하지 않는다.

## 6. 재현 명령
```bash
python3 benchmarks/docking_search_v2/step11_stage2_5_8_w2_p0_1_coverage_aggregation.py audit
python3 benchmarks/docking_search_v2/step11_stage2_5_8_w2_p0_1_coverage_aggregation.py verify
```
