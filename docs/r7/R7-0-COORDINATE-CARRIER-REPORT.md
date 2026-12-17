# R7-0 Coordinate Carrier — 구현·검증 보고

작성 2026-12-14 · 상태: **SOURCE·SYNTHETIC 검증 완료 / 심의 요청** · 생산 기본 비활성 · 채점 0회

## 1. 목적

sealed `DockingPipelineResultV1`은 좌표 대신 digest만 보관한다. R7-1A가 successor를 만들려면
post-refinement 좌표가 필요하므로, **sealed receipt를 바꾸지 않는 opt-in 좌표 보존 경로**를
추가했다. 이 경로는 생산 기본(`run`)에서 절대 활성화되지 않는다.

## 2. 변경 파일

| 파일 | SHA256 | 내용 |
| --- | --- | --- |
| `betelgeuze_engine_v2/docking/refinement_coordinate_carrier.py` (신규) | `5a22557ec36ca52b9cc80d0e14edc59f20a2339fbe515b57fdc624339a334c1b` | snapshot·carrier·오류 계약 |
| `betelgeuze_engine_v2/docking/pipeline.py` | `b72cec282397d0b8c3c812e3cf794e7531176efd687f4499c61c78a88d903254` | opt-in 진입점, `_record` 선택 인자(기본 None), bind 호출 |
| `betelgeuze_engine_v2/docking/__init__.py` | (manifest) | `RefinementCoordinateCarrier` export |
| `tests/unit/test_engine_v2_r6_7_coordinate_carrier.py` (신규) | `6272ffcffd46559f15ab9c5969ea10499889aadefa6385f4cf2c7aedcf64b49a` | 5 tests |

`pipeline.py`의 변경은 **추가 경로만** 포함한다: `run()`은 `_run(..., coordinate_carrier=None)`을
호출하고, `_record`의 새 인자는 기본 `None`이다. 기존 `run` 동작·receipt 계산 로직은 바뀌지
않았다. (이전 심의 기준 SHA `91f0cc3f…`는 carrier 추가 전 상태이며, 본 라운드에서 갱신됨.)

## 3. 결속 계약 (snapshot)

각 snapshot은 다음을 고정한다:

- `candidate_id`, `proposal_index`
- `source_proposal_fingerprint_sha256`, `result_proposal_fingerprint_sha256`
- `search_row_sha256`
- `refinement_post_coordinates_sha256` — **refinement receipt의 post digest와 정확히 일치해야 함**
- `coordinates` — float64, [N,3], finite, `requires_grad=False` 클론
- `ligand_atomic_numbers` — 원자 순서·개수 결속

불일치(좌표 변조, digest 불일치, 원자 수 불일치, 후보 중복)는 `RefinementCoordinateCarrierError`로
거절한다. carrier는 결과 sealing 후 `bind_result(receipt_sha256)`로 동결되며 이후 record를 거절한다.

## 4. 진입점

```python
carrier = RefinementCoordinateCarrier(ligand_atomic_numbers=(6, 7, 1, 8, 1))
result = DockingPipeline().run_with_coordinate_carrier(request, carrier)
carrier.result_receipt_sha256 == result.receipt_sha256
```

- `run()`(생산 기본): carrier 없음 → 좌표 보존 없음.
- `run_with_coordinate_carrier()`: exact `RefinementCoordinateCarrier`만 수용(서브클래스 거절).

## 5. 검증 결과

- `tests/unit/test_engine_v2_r6_7_coordinate_carrier.py` **5 passed**
  - 실제 `DockingPipeline` 2회 실행(`run` vs carrier) → **receipt SHA 동일**
  - 성공 후보 snapshot 기록·정렬·digest·원자 수 확인
  - 변조 digest·중복·bind 후 기록 거절, 서브클래스 거절
- carrier 포함 union **20파일 213 passed** (`r6-evidence/r6-7/regression.carrier.log`).
- ruff clean.

## 6. 알려진 한계 (명시)

- carrier는 **성공 후보만** 기록한다(실패 행은 기존 receipt에 이미 보존됨).
- carrier 자체는 receptor 좌표·prepared request identity를 보증하지 않는다. 그 결속은
  기존 `verify_search_coordinates`/`verify_prepared_identity`가 담당한다(가짜 carrier로
  검증을 우회할 수 없음).
- 좌표 보존은 **그 실행의 in-process 순간**에만 가능하다. 파일 export·재로딩은 이번 범위 밖.
- 생산 기본 활성화·실제 분자 실행·채점은 여전히 미승인(HOLD).

## 7. R7-0 REV2 보정 (2026-12-14)

심의 P0-1/P0-2에 따라 다음을 추가했다.

- **원자 순서 결속**: `_run`이 request ligand 원자번호와 carrier `ligand_atomic_numbers`를
  비교해 동일 개수의 교체(swap)도 거절.
- **snapshot 불변성**: 반환 시 독립 복사 + 좌표 fingerprint 재검증, `assert_unused()`로
  다른 실행 carrier의 혼입 사전 거절.
- 테스트 8개(신규 3), union 20파일 **216 passed**.
- 갱신 SHA: carrier `615607e4…`, pipeline `e6ea694e…`.
