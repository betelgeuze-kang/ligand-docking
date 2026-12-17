# R7-1A-2 REV4 실제 입력 호환성 실행 요청서 (최종)

상태: **실행 하네스 준비 완료 / 실제 CASF 역직렬화 승인 대기**

## 1. 실제 입력 구조 (정적 확인)

370개 파일 전체가 `(Mol, Mol)` 2-tuple이다(opcode: `REDUCE`×2 → `TUPLE2` → `STOP`, 잔여 0).
근거: `r7-evidence/r7-1a2/structure-scan.json` (pickletools, 역직렬화 없음).

## 2. 감독 경로

```
tools/r7/run_compatibility_batch.py
  ├─ claim: run-<id>.claim (O_EXCL, 재실행 시 종료코드 3)
  ├─ preflight (로드 전): manifest SHA · inspector pin · RDKit runtime pin · bwrap
  ├─ per row: load_frozen_candidate()  → bwrap + REAL allowlist + inspector + identity
  └─ record: run-<id>.json · rows.tsv
```

`load_frozen_candidate`는 다음을 강제한다.

- bwrap: `--unshare-net --die-with-parent --ro-bind / /`
- 동결 SHA256 바이트 결속(부모 검증 → stdin → 자식 재검증)
- `REAL_INPUT_ALLOWLIST` = `{builtins, rdkit.Chem.rdchem: [Mol]}`
- identity pin: inspector SHA, RDKit `__init__.py` SHA, `rdchem.so` SHA
- 자식이 실제 로드한 `rdkit.__file__`·`rdchem.__file__` SHA를 보고하고 부모가 pin과 대조

## 3. 실패 회계

| 상황 | 처리 |
| --- | --- |
| manifest SHA 불일치(preflight) | 전체 중단(로드 0), 전 행 NOT_RUN, 종료코드 2 |
| inspector·RDKit runtime·bwrap 불일치(preflight) | 전체 중단, 로드 0 |
| 실행 중 SHA 불일치·identity 불일치·격리 소실·입력 파일 부재 | **즉시 전체 중단**(ABORTED_INTEGRITY), 남은 행 NOT_RUN |
| tuple 계약 위반(자식 inspector) | 자식이 `format_mismatch`로 분류 → 부모 `PayloadFormatMismatchError` → 해당 표적 중단, 이후 행 NOT_RUN |
| metadata 검증 실패(atoms/conformer/3D/finite/shape/roles) | FAILED 행 보존, metadata_json 저장, 배치 계속 |
| 600초 초과 | ABORTED_BUDGET, 남은 행 NOT_RUN |
| 남은 시간 < 파일 timeout | 남은 시간을 timeout으로 사용, 초과 시 예산 중단 |
| 미실행 | NOT_RUN |
| 재실행 | ClaimError, 종료코드 3 (기존 기록 불변) |
| 정상이나 FAILED/FORMAT_MISMATCH 존재 | COMPLETED_WITH_FAILURES, 종료코드 2 |

## 3-1. 결과 파일

- `run-<id>.rows.tsv`: `target / file / status / detail / metadata_json` — 행 단위로 즉시 flush
- `metadata_json`: 검증된 두 Mol의 atoms·heavy_atoms·bonds·conformers·elements·has_hydrogens·all_conformers_3d·coords_finite·coords_shape_ok·conformer bbox·roles·runtime identity (분자 객체·좌표 자체는 저장하지 않음)
- `run-<id>.json`: 원자적 replace(부분 결과 유지), `elapsed_seconds` 항상 기록

## 4. 실행 명령 (승인 시)

```
python3 tools/r7/run_compatibility_batch.py \
  --manifest docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv \
  --data-dir /home/betelgeuze/분자동역학/data/public_benchmarks/pdbbind_casf_pose_affinity/data_5_sdf \
  --user-site ~/.local/lib/python3.10/site-packages \
  --out-dir r7-evidence/r7-1a2/run \
  --run-id r7-1a2-compat-001 \
  --budget-seconds 600
```

예상: total_rows=370, 정상 구성에서는 completed=370. 실제 역직렬화만 수행하며 좌표 변환·전처리·채점·도킹은 하지 않는다.

## 5. 승인 요청

| 작업 | 상태 |
| --- | --- |
| 실제 370파일 역직렬화(감독 경로, tuple 계약, identity pin, 600초) | **승인 요청** |
| 메타데이터 수집(both Mol, 모든 conformer, bbox·원소·수소·3D) | **승인 요청** |
| 채점·최소화·도킹·엔진 검색 | HOLD |
| 역할(ligand/receptor) 확정 | R7-1A-3 승인 후 |
| production 기본 활성화 | HOLD |

## 6. 가드레일

- 원본·동결 매니페스트 불변, 좌표·결과 객체 저장 금지(metadata만)
- 단일 사용 run id, 재실행 거절, 예산 초과 시 즉시 중단
- 누적 NativeScorerV1 104회 유지
