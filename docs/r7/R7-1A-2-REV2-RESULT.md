# R7-1A-2 REV2 결과 — tuple 입력 호환·격리·identity 결속

상태: **PREPARATION_COMPLETE / 실제 CASF 역직렬화 HOLD**
대응 심의: R7-1A-2 `REQUIRED_REVISION` (370파일 전체가 2-Mol tuple 구조).

## 1. Tuple 구조 확인 (정적 opcode)

`tools/r7/scan_pickle_structure.py`(pickletools, 역직렬화 없음) → `r7-evidence/r7-1a2/structure-scan.json`.

| 검사 | 결과 |
| --- | --- |
| 파일 수 | 370 |
| `REDUCE` 2회 | 370/370 |
| 마지막 opcode 열 | `MEMOIZE REDUCE MEMOIZE TUPLE2 MEMOIZE STOP` (370/370) |
| STOP 이후 잔여 바이트 | 0 (370/370) |

## 2. Inspector 계약 (tuple 대응)

| 입력 | 처리 |
| --- | --- |
| `Mol` 1개 | `shape=single_mol`, `roles=["UNVERIFIED"]` |
| `(Mol, Mol)` | `shape=mol_pair`, 두 원소를 독립 기록, 두 역할 모두 `UNVERIFIED` |
| tuple 길이≠2 / 비-Mol 원소 | `TypeError` (원소 타입 목록) — 두 번째 객체 임의 폐기 없음 |

Mol별 기록: `atoms`, `heavy_atoms`, `bonds`, `conformers`, `elements`(원소 histogram), `has_hydrogens`,
`all_conformers_3d`, `coords_finite`, `coords_shape_ok`, `conformer_meta[]`(is_3d · shape · shape_ok ·
finite · bbox{min,max}). 요청서 2.2 선언 항목과 구현이 일치한다.

## 3. 격리·identity (fail-closed)

| 요소 | 구현 |
| --- | --- |
| OS 네트워크 격리 | `bwrap --unshare-net --die-with-parent --ro-bind / / --proc /proc --dev /dev` |
| 읽기 전용 입력·런타임 | 동일 `--ro-bind / /` (probe로 쓰기 `denied` 확인) |
| 자식 가드(심층 방어) | socket 차단, write-mode open 차단, `RLIMIT_AS` 2 GiB, `RLIMIT_CPU` 120 s, `RLIMIT_NOFILE` 64 |
| 바이트 결속 | 부모 SHA 검증 → stdin → 자식이 소비 바이트 SHA 재검증 |
| identity pin | inspector `33b1a08e…`, rdkit `__init__.py` `e987eae7…`, `rdchem.so` `9727242a…` |
| 검증 시점 | payload 바이트를 읽기 **전** — 불일치 시 `LoaderIdentityError`, OS 격리 구성 실패 시 `IsolationUnavailableError` |
| allowlist 단일 출처 | `REAL_INPUT_ALLOWLIST = {builtins, "rdkit.Chem.rdchem": ("Mol",)}` (실행·테스트 동일 상수) |
| 실제 입력 진입점 | `load_frozen_candidate(...)` — bwrap·REAL allowlist·inspector·identity 강제, synthetic과 API 분리 |

identity pin은 inspector를 수정하면 반드시 재조회·갱신해야 하며, 갱신 없이는 로더가 fail-closed로 거절한다
(테스트 `test_identity_pins_match_the_audited_runtime`).

## 4. 실행 계약·실패 회계

| 상황 | 처리 |
| --- | --- |
| 동결 SHA·runtime·격리 불일치 | 전체 즉시 중단(파일 처리 전) |
| 개별 입력 형식 불일치 | 해당 표적 중단 + 실패 행 기록 |
| 메타데이터 검증 실패(비유한 좌표, shape 불일치) | 실패 행 보존 |
| 미실행 파일 | `NOT_RUN` |
| 10분 예산 초과 | 즉시 중단 |
| 자동 retry | 금지 |

## 5. 검증 결과

| 항목 | 결과 |
| --- | --- |
| 로더/계약/verifier 단위 테스트 | **17 + 9 + 19 passed** |
| R6/R7 합집합 회귀 | REV2 제출 시 34개 파일 356 passed (**REPORTED / LOG_NOT_VERIFIED**) — 실행 로그 미보존. REV3에서 재실행해 `union-r6-r7.log`로 보존: 35개 파일 **369 passed** (REV3 결과 문서) |
| 관련 없는 기존 실패 | `test_build_wetlab_selected_allatom_repair_packet.py::test_repair_packet_materializes_claim_handoff_from_existing_artifacts` — 단독 실행에서도 실패(`unrelated-preexisting-failure.log`), 우리 변경과 무관(wetlab 변경 0) |
| ruff | 변경 파일 전체 통과 |
| REV2 SHA 매니페스트 | 제출 시 **74/74 PASS**, SHA `aaae042a2ad0d806f640a9de572f83fbaed337755549359ed911a438d82640f1` (REV3에서 문서 제외·산출물 추가 후 재생성, REV3 결과 문서 참조) |

## 6. 미완·HOLD

- 실제 370파일 역직렬화(**승인 요청**), 역할(ligand/receptor) 확정은 R7-1A-3 승인 후
- 채점·최소화·도킹·엔진 검색 HOLD, production 기본 활성화 HOLD
- 누적 NativeScorerV1 104회 유지
