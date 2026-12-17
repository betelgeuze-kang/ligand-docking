# R7-1A-2 REV4 결과 — 배치 제어·metadata 보존 보정 (synthetic only)

상태: **BATCH_CONTROL_CORRECTED → 실제 실행 완료(`R7-1A-2-EXECUTION-RESULT.md`)**
대응 심의: REV3 `EXECUTION_APPROVAL_HOLD` (P0-1 metadata 유실, P0-2 tuple 오류 분류 단절,
P0-3 전체 중단 미집행, P0-4 시간 제한·부분 결과 유실).

## 1. P0-1 — metadata 저장·명시적 호환성 판정

| 항목 | 조치 |
| --- | --- |
| loader 반환값 | 버리지 않고 `metadata_json` 컬럼으로 **행마다 저장** |
| 저장 내용 | 두 Mol 각각 atoms·heavy_atoms·bonds·conformers·elements·has_hydrogens·all_conformers_3d·coords_finite·coords_shape_ok·conformer bbox, `roles`, runtime identity |
| 저장 금지 | Mol 객체·좌표 배열 자체는 저장하지 않음 |
| 판정 | `validate_metadata()`가 shape=mol_pair, elements 2개, atoms>0, conformers≥1, all_conformers_3d, coords_finite, coords_shape_ok, roles=[UNVERIFIED,UNVERIFIED]를 명시적으로 검사 — 하나라도 어긋나면 FAILED 행 |
| 테스트 | `test_pass_path_persists_verified_metadata_for_every_row` — 결과 파일에서 다시 읽어 두 객체 metadata 검증 |

## 2. P0-2 — 실제 격리 경로의 오류 분류 계약

문제: 자식 inspector의 `TypeError` → 부모 `IsolatedPickleError` → 일반 FAILED.

보정: 자식이 tuple 계약 위반을 `{"format_mismatch": ...}`로 **분류해 보고**하고, 부모는
`PayloadFormatMismatchError`로 승격한다. 실행기는 이 예외를 해당 표적 중단으로 처리한다.

- loader 테스트: `test_tuple_contract_violation_is_classified_through_the_real_child` (3-tuple, 실제 bwrap 자식)
- 실행기 테스트: `test_real_runner_turns_a_real_tuple_violation_into_a_target_stop` — 실제 `load_frozen_candidate` 경로로 3-tuple을 넣어 `FORMAT_MISMATCH` 확인

## 3. P0-3 — 전역 중단 집행

| 오류 | 처리 |
| --- | --- |
| `PayloadDigestMismatchError` | ABORTED_INTEGRITY, 남은 행 NOT_RUN |
| `LoaderIdentityError`(preflight 중) | ABORTED_PREFLIGHT, 로드 0 |
| `IsolationUnavailableError`(preflight 중) | ABORTED_PREFLIGHT, 로드 0 |
| 실행 중 `PayloadDigestMismatchError`·`LoaderIdentityError`·`IsolationUnavailableError`·입력 파일 부재 | ABORTED_INTEGRITY, 남은 행 NOT_RUN |
| `PayloadFormatMismatchError` | 해당 표적 중단 |
| metadata 검증 실패 | FAILED 행 보존 |

## 4. P0-4 — 시간 제한과 부분 결과

- 각 행 시작 전 `remaining = budget - elapsed`, 파일 timeout = `min(remaining, 30 s)`
- 남은 시간이 timeout이 되므로 마지막 파일이 600초를 넘길 수 없음
- timeout 발생 시 남은 시간이 per-file 상한보다 작으면 **예산 중단**(ABORTED_BUDGET)
- `run-<id>.rows.tsv`는 헤더 즉시 기록 후 **행마다 flush+fsync**
- `run-<id>.json`은 temp+`os.replace`로 원자적 갱신, 매 행 후 갱신
- 모든 경로(preflight 실패 포함)에서 `elapsed_seconds` 기록
- 정상이나 FAILED/FORMAT_MISMATCH가 있으면 `COMPLETED_WITH_FAILURES` + 종료코드 2

## 5. 증거

| 항목 | 결과 |
| --- | --- |
| Loader (tuple·격리·identity·오류 분류) | **23 passed** — `loader-tests.log` |
| Batch control (metadata·중단·시간) | **14 passed** — `harness-tests.log` |
| R6/R7 합집합 회귀 | **35개 파일 376 passed** — `union-r6-r7.log` |
| 무관 기존 실패 | `unrelated-preexisting-failure.log` 보존 |
| ruff | 변경 파일 전체 통과 |
| 실행기 smoke(입력 경로 오류) | ABORTED_INTEGRITY, started=1/failed=1/not_run=369, exit 2 — 결함 입력이 370행을 계속 소모하지 않음 |
| SHA 매니페스트 | `r7-evidence/r7-1a2/FILE-SHA.tsv` **67/67**, SHA `301e3a689ea242cc02269ad89e72ed0f95ce63c3a50b631fbfc00cac6485c218` (실행 전 스냅샷). 실행 후 매니페스트는 71개·`246e0818…` — `R7-1A-2-EXECUTION-RESULT.md` 참조 |

## 6. 실제 실행 요청 (승인 대기)

```
python3 tools/r7/run_compatibility_batch.py \
  --manifest docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv \
  --data-dir <CASF data_5_sdf> \
  --user-site ~/.local/lib/python3.10/site-packages \
  --out-dir r7-evidence/r7-1a2/run \
  --run-id r7-1a2-compat-001 \
  --budget-seconds 600
```
- 기대: total_rows=370, completed=370, FAILED/FORMAT_MISMATCH 0
- 실제 CASF 역직렬화는 **승인 후 1회**, 재실행은 run id claim으로 거절
- 채점·최소화·도킹·production HOLD, 누적 evaluator 104 유지
