# R7-1A-2 REV3 결과 — 실행 하네스·runtime identity 결속 (synthetic only)

상태: **PREPARATION_COMPLETE / 실제 370파일 역직렬화 HOLD**
대응 심의: R7-1A-2 REV2 `CONDITIONAL_ACCEPTANCE` (P0-1 실제 진입점 통과 테스트, P0-2 runtime identity
동일성, P0-3 실행 제어, 증거 기록 정정).

## 1. P0-1 — 실제 입력 진입점 synthetic 통합 테스트

`load_frozen_candidate()`(bwrap + identity 강제)를 실제로 통과시키는 테스트 4건 추가:

| 테스트 | 확인 내용 |
| --- | --- |
| `test_real_entry_point_loads_a_two_mol_tuple` | 2-Mol tuple → 실제 bwrap 경로 통과, `shape=mol_pair`, 두 원소 metadata, `roles=[UNVERIFIED,UNVERIFIED]`, identity·runtime 블록 기록 |
| `test_real_entry_point_rejects_a_tampered_payload` | 변조 바이트 → `PayloadDigestMismatchError` |
| `test_real_entry_point_rejects_a_wrong_runtime_identity` | runtime identity 불일치 → 입력을 열기 전 `LoaderIdentityError` |
| `test_pinned_runtime_files_exist_and_match_pins` | 승인 runtime 파일 SHA == pin |

- 실제 환경 테스트는 skip하지 않는다: 격리 불가 시 `pytest.skip` 대신 **AssertionError로 실패**시켜
  승인 게이트가 조용히 통과하지 못하게 한다.
- 로더 테스트 전체 **21 passed** → `r7-evidence/r7-1a2/loader-tests.log`

## 2. P0-2 — 실제 import runtime의 동일성

기존: 고정 경로 파일만 검사. 보정:

| 단계 | 조치 |
| --- | --- |
| 읽기 전 | `assert_runtime_matches(user_site)` — `user_site/rdkit/__init__.py`·`rdkit/Chem/rdchem.so`의 SHA를 pin과 대조, 불일치·부재 시 `LoaderIdentityError` |
| 자식 실행 | 자식이 실제 import한 `rdkit.__file__`·`rdkit.Chem.rdchem.__file__`의 **SHA와 경로를 보고**(`report_runtime`) |
| 부모 대조 | 자식 보고 SHA == pin, 경로가 `user_site` 하위인지 확인 — 다르면 `LoaderIdentityError` |
| 기록 | 성공 metadata에 `identity` 블록(interpreter, inspector SHA, rdkit init/rdchem SHA, 경로) 보존 |
| 배치 기록 | run record의 `identity` 블록에 manifest SHA·inspector SHA·rdkit pin·Python 버전·interpreter 경로 보존 |

즉 "검증한 파일 = 자식이 실제 로드한 파일"이 코드로 보증된다.

## 3. P0-3 — 실행 하네스 (`tools/r7/run_compatibility_batch.py`)

| 조건 | 집행 |
| --- | --- |
| 재실행 | `run-<id>.claim`을 `O_EXCL`로 생성, 존재 시 `ClaimError` / 종료코드 3 (기록 덮어쓰기 없음) |
| manifest SHA 불일치 | preflight에서 `ABORTED_PREFLIGHT`, 로드 0회, 전 행 `NOT_RUN` |
| inspector 수정·RDKit runtime 불일치 | 동일(로드 전 중단) |
| OS 격리 구성 불가 | 동일(로드 전 중단) |
| tuple 계약 위반(`TypeError`) | 해당 행 `FORMAT_MISMATCH`, **해당 표적 중단**, 이후 행 `NOT_RUN` |
| 그 외 로드·metadata 실패 | `FAILED` 행 보존, 배치 계속 |
| 600초 예산 초과 | `ABORTED_BUDGET`, 남은 행 `NOT_RUN` |
| 미실행 | `NOT_RUN` 명시 |
| 분모 | `total_rows`·`started`·`completed`·`failed`·`format_mismatch`·`not_run` + 표적별 계정 |

산출물: `run-<id>.json`(record)·`run-<id>.rows.tsv`(행별 상태)·`run-<id>.claim`.
하네스 테스트 **9 passed** (정상 계정, 재실행 거절, 예산 초과, 표적 중단, 실패 행 보존, 전역 중단,
manifest SHA 거절, 격리 불가 거절, 종료코드 3) → `r7-evidence/r7-1a2/harness-tests.log`

## 4. 증거 정정

| 항목 | 정정 |
| --- | --- |
| 매니페스트 | REV2 제출 시 74/74, SHA `aaae042a…` — 문서에 73/73으로 남아 있던 것을 수정 |
| 356 passed | **REPORTED / LOG_NOT_VERIFIED**로 낮춰 표기(로그 미보존). REV3에서 재실행: 35개 파일 **369 passed**, `union-r6-r7.log` |
| 무관 기존 실패 | wetlab 테스트 1건 — `unrelated-preexisting-failure.log`로 별도 보존(wetlab 변경 0) |

## 5. 최종 검증

| 항목 | 결과 |
| --- | --- |
| 로더·계약·verifier·하네스 단위 | 21 + 9 + 19 + 9 passed |
| R6/R7 합집합 | **35개 파일 369 passed** (`union-r6-r7.log`) |
| ruff | 변경 파일 전체 통과 |
| SHA 매니페스트 | `r7-evidence/r7-1a2/FILE-SHA.tsv` **67/67 PASS**, 매니페스트 SHA `4654a9bd182ed53ae013129c848810bfc32ad643bdebf6d5a2c3dbc02e4755c7` (문서 제외: 코드·테스트·증거만 대상) |

## 6. 실제 실행 요청 (승인 대기)

```
tools/r7/run_compatibility_batch.py \
  --manifest docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv \
  --data-dir <CASF data_5_sdf> \
  --user-site ~/.local/lib/python3.10/site-packages \
  --out-dir r7-evidence/r7-1a2/run \
  --run-id r7-1a2-compat-001 \
  --budget-seconds 600
```
- 종료코드: 0 정상 / 2 중단(전역·예산) / 3 재실행 거절
- 실제 역직렬화는 **승인 후** 실행, 이번 심의 산출물에는 실제 CASF 로드가 없다
- 채점·최소화·도킹·엔진 검색 HOLD, production HOLD, evaluator 104
