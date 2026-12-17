# R7-1A-3B 좌표 대응 검증 — 설계 및 실행 요청서

상태: **DESIGN_ONLY / 실제 CASF 재역직렬화 실행 전 승인 요청**
계약: `r7-1a3b-correspondence/1.0.0`
모듈: `betelgeuze_engine_v2/docking/ligand_residue_correspondence.py`
테스트: `tests/unit/test_r7_1a3b_correspondence.py` **8 passed**
증거: `r7-evidence/r7-1a3b/complex-freeze.json`, `ligand-correspondence-static.json`
(evaluator 104 유지, 채점·최소화·도킹 없음)

- 상태: **실행 완료(단일 사용)** — 결과는 `docs/r7/R7-1A-3B-RESULT.md`(run `r7-1a3b-frame-001`)에 기록.

## 1. 사전 동결 — complex.pdb SHA 및 잔기 구성 (정적, 승인 범위)

| 표적 | SHA256 (앞 16) | bytes | HETATM 잔기 | pose ligand 후보 |
| --- | --- | --- | --- | --- |
| 1gpk | `e4efd937f3927955` | 448,983 | NAG×4, HUP | HUP A1540 |
| 2xb8 | `72cf49407f23d664` | 157,464 | XNW, SO4×7, TRS | XNW A1144 |
| 3b27 | `27c68d5b56c8dc62` | 194,157 | B2T | B2T A1 |
| 3uo4 | `c3d819db7b24e3be` | 224,208 | 0C0, EDO×3 | 0C0 A1 |
| 4ivc | `c1a395e4f3d53078` | 830,979 | PTR×4, 1J6×2 | 1J6 A1201 / B1201 |

정적 대응 결과(중원자 조성만 사용, 좌표 미사용):

| 표적 | Mol0 heavy 조성 | 판정 |
| --- | --- | --- |
| 1gpk | C15 N2 O1 | MATCHED_UNIQUE HUP:A:1540 |
| 2xb8 | C15 O7 | MATCHED_UNIQUE XNW:A:1144 |
| 3b27 | C10 CL1 N4 S1 | MATCHED_UNIQUE B2T:A:1 |
| 3uo4 | C23 N4 O2 | MATCHED_UNIQUE 0C0:A:1 |
| 4ivc | C18 N5 O1 | **AMBIGUOUS** 1J6:A:1201, 1J6:B:1201 |

원소 기호 정규화: PDB `CL` ↔ RDKit `Cl` (대소문자 무시, `_canon`).

## 2. 판정 계약

**C1 — ligand 대응 (Mol0 ↔ PDB 잔기)**
- 조건: 중원자 원소 multiset 완전 일치. waters(`HOH`) 제외, 첨가제(`SO4/TRS/EDO/PEG/...`)는 제외 옵션.
- 1개 → `MATCHED_UNIQUE`; 0개 → `NO_MATCH`; 2개 이상 → **`AMBIGUOUS` (선택 금지)**.
- 4ivc: A/B 두 후보를 모두 보존하고 좌표 증거로만 해소 여부를 판정한다.
  사후에 유리한 체인을 고르는 행위는 금지한다.

**C2 — 원자 순서 계약**
- pose heavy 원소 서열 vs PDB ligand 원소 서열: `ORDER_EQUAL` / `PERMUTATION_REQUIRED` / `ORDER_MISMATCH`.
- `PERMUTATION_REQUIRED`이면 실행 단계에서 원자 대응표(`atom_mapping.json`)를 만들고,
  대응이 유일하지 않으면 `AMBIGUOUS_MAPPING`으로 남긴다.

**C3 — pocket 부분집합 계약 (Mol1 ↔ 공통 receptor)**
- metadata: Mol1 원소 multiset ⊆ receptor 원소 multiset (`SUBSET_CONSISTENT`/`NOT_SUBSET`).
- 좌표: 동일 좌표계 확인 후 atom-level subset만 `SUBSET_VERIFIED`; 좌표 없으면 `REQUIRES_COORDINATES`.

**C4 — 좌표계·단위 계약**
- 단위: nearest-neighbour 중앙값 0.9–2.2 Å → `PLAUSIBLE_ANGSTROM`; 0.09–0.22 → `NANOMETER_SUSPECT`; 그 외 `OUT_OF_RANGE`.
- 좌표계: pose heavy 원자를 PDB ligand heavy 원자에 assignment 후 Kabsch RMSD.
  - RMSD ≤ 1.0 Å → `FRAME_CONSISTENT`
  - 1.0 < RMSD ≤ 3.0 Å → `FRAME_MARGINAL`
  - > 3.0 Å → `FRAME_INCONSISTENT`
  - 2위 assignment와 RMSD 차이 < 0.25 Å → `MAPPING_AMBIGUOUS`

**C5 — 4ivc 다중 대응**
- 두 chain 모두 평가하고 per-row에 `candidates=[A,B]`와 각 RMSD를 기록한다.
- 해소 조건: 한 chain만 `FRAME_CONSISTENT`이고 다른 쪽이 `FRAME_MARGINAL` 미만 차이로 앞서지 않을 때만
  `RESOLVED_BY_COORDINATES`. 그 외 `AMBIGUOUS` 유지.

## 3. 실행 요청 (승인 시)

**입력**
- 동결 매니페스트 `docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv` (370행, SHA 고정)
- complex.pdb 5개 — `r7-evidence/r7-1a3b/complex-freeze.json`의 SHA로 재검증
- 데이터 경로 `data/public_benchmarks/pdbbind_casf_pose_affinity/data_5_sdf/`

**호출 회계**
- pickle 역직렬화: **파일당 1회, 총 370회** (재사용 금지)
- ligand frame check: 최대 370회 (파일당 1회)
- pocket subset check: 최대 370회
- 채점·최소화·도킹: **0회**

**격리·정체성**
- R7-1A-2와 동일: bwrap 격리, REAL allowlist, runtime identity 핀 유지
  (python/rdkit 2022.09.5 / 입력 SHA / 실행 옵션)
- 2-tuple 계약 유지, inspector 메타데이터 계약 유지

**예산·중단**
- 전체 **600 s** (R7-1A-2 로드 실측 58.742 s, frame check 포함 추정 ≤ 180 s)
- 파일당 30 s
- 무결성 불일치(입력 SHA/identity/isolation) → 전체 중단(`ABORTED_INTEGRITY`)
- 예산 초과 → `ABORTED_BUDGET`, 미처리 행은 `NOT_RUN`
- 재실행 방지: claim 파일

**실패 회계**
- 행 상태: `PASS` / `FAILED` / `FORMAT_MISMATCH` / `AMBIGUOUS` / `NOT_RUN`
- 합계 = total_rows(370) 강제, 누락 행 없음
- exit 0은 `COMPLETED`만

**산출물**
- `rows.tsv` (파일별: ligand_status, mapping_method, frame_rmsd, frame_status, pocket_status, candidates)
- `summary.json` (표적별 대응 표, AMBIGUOUS 목록, 4ivc 처리 결과)
- `atom_mapping/<target>_<file>.json` (대응표 + digest)
- `run.log`, `claim`

## 4. 수용 기준

1. 370행 전부 행 상태 기록, 합계 370.
2. `MATCHED_UNIQUE` 5표적 중 4표적, 4ivc는 `AMBIGUOUS` 유지 또는 `RESOLVED_BY_COORDINATES` 근거 제시.
3. `ORDER_MISMATCH` 0건 또는 원인 보고.
4. frame RMSD 분포 및 unit 판정 보고.
5. pocket subset 판정: `SUBSET_VERIFIED` / `REQUIRES_COORDINATES` / `NOT_SUBSET` 집계.
6. 무결성 중단 0, 예산 내 완료, 재실행 차단.

## 5. 승인 요청 범위

- 위 설계대로 **실제 370파일 1회 역직렬화 + 좌표 대응 계산 1회** 실행 승인
- 승인 시점에 run id 고정(`r7-1a3b-frame-001`), 예산 600 s 고정
- 수소 추가·최소화·채점·도킹은 계속 HOLD

누적 evaluator 104회, production HOLD.
