# R7-1A-3B 좌표 대응 실행 결과 (단일 사용, 370파일 1회)

상태: **COMPLETED_WITH_FAILURES** — 실행·회계·증거는 완료. 잔여 FAILED/AMBIGUOUS는
데이터 자체의 대응 증거 부족이며 새 실행으로 재시도하지 않는다.

## 1. 권한과 계약

| 항목 | 값 |
| --- | --- |
| 실행 승인 | 사용자 "승인" (R7-1A-3A 심의 권고 절차에 따름) |
| 승인 범위 | 파일당 역직렬화 1회, ligand-residue 대응, frame 검사, pocket subset, 예산 내 실행, 실패 회계 |
| 승인 밖 | 준비·최소화·도킹·채점·재실행·기본 경로 활성화·커밋/병합/푸시 |
| 입력 매니페스트 | `docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv` (SHA `182f37cc…bb47c`, 370행) |
| complex 동결 | `r7-evidence/r7-1a3b/complex-freeze.json` (계약 `r7-1a3b-correspondence/1.0.0`) |
| 대응 계약 | `r7-1a3b-correspondence/1.0.0` |
| 실행 계약 | `r7-1a3b-run/1.0.0` |
| 로더 핀 | inspector `33b1a08e…`, rdkit `e987eae7…`, `rdchem.so` `9727242a…`, python3.10 실행
| 격리 | bubblewrap(`--unshare-all` 등), REAL allowlist(rdkit.Chem.rdchem만), 크기/시간 제한 |
| 예산 | 전체 600 s, 파일당 30 s(남은 예산 초과 시 NOT_RUN) |

## 2. 실행

| 항목 | 값 |
| --- | --- |
| run id | `r7-1a3b-frame-001` |
| 실행 명령 | `tools/r7/run_coordinate_correspondence.py --data-dir …/data_5_sdf --out-dir r7-evidence/r7-1a3b/run` |
| 시작 → 종료 | 22:02:14 → 22:06:06 (elapsed 231.958 s) |
| 종료 상태 | `COMPLETED_WITH_FAILURES` |
| claim | `r7-evidence/r7-1a3b/run/run-r7-1a3b-frame-001.claim`(단일 사용) |
| 산출물 | `run-r7-1a3b-frame-001.json`, `.rows.tsv`(370행 + 헤더), `run.log` |

### 실패 회계 (합 = 370)

| PASS | AMBIGUOUS | FAILED | FORMAT_MISMATCH | NOT_RUN | 합 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 251 | 73 | 46 | 0 | 0 | **370** |

## 3. 결과

### 표적별

| target | rows | PASS | AMBIGUOUS | FAILED | 해석 |
| --- | ---: | ---: | ---: | ---: | --- |
| 1gpk | 66 | 66 | 0 | 0 | HUP 단일 잔기, 전 후보 frame/pocket 일치 |
| 2xb8 | 71 | 61 | 0 | 10 | 10건 MAPPING_AMBIGUOUS(2위 대응과 0.25 Å 이내) |
| 3b27 | 73 | 71 | 0 | 2 | 2건 MAPPING_AMBIGUOUS |
| 3uo4 | 87 | 53 | 0 | 34 | 22건 FRAME_INCONSISTENT(≥3 Å), 12건 MAPPING_AMBIGUOUS |
| 4ivc | 73 | 0 | 73 | 0 | HETATM 두 복사본(A1201/B1201) 동시 일치 — 미해결 |

### 역할별

| role | rows | PASS | AMBIGUOUS | FAILED |
| --- | ---: | ---: | ---: | ---: |
| ligand_alias | 10 | 8 | 2 | 0 |
| numbered_candidate | 360 | 243 | 71 | 46 |

### 범주 분포

- ligand_status: `MATCHED_UNIQUE 297`, `AMBIGUOUS 73`(전부 4ivc)
- frame_status: `FRAME_CONSISTENT 128`, `FRAME_MARGINAL 123`, `FRAME_INCONSISTENT 22`,
  `MAPPING_AMBIGUOUS 24`, `AMBIGUOUS 73`
- frame RMSD(Å): min 0.0000, median 1.0909, max 3.3926
- pocket: `SUBSET_VERIFIED 300`, `PARTIAL_SUBSET 70`(2xb8의 SO4·TRS 등 부속 분자 포함),
  fraction min 0.7467 / median 1.0 / max 1.0
- unit: `PLAUSIBLE_ANGSTROM 370/370`
- 고유 mapping SHA: 353 (중복 좌표 17건은 동일 pose의 별칭/복사본)

> **정정(R7-1B REV2)**: 이 실행의 `frame_rmsd`는 최적 중첩 후 RMSD(Kabsch)였다. 동일 좌표계 docking RMSD가 아니며, 22개 FRAME_INCONSISTENT 행은 제외가 아니라 재검토 대상이다. 또한 PRIMARY 243행은 고유 mapping SHA 232개(중복 11행), PARTIAL_SUBSET 59행이다. 본 실행 증거는 `LEGACY_DIAGNOSTIC`으로 보존한다. 정정: `docs/r7/R7-1B-REV2-CONTRACT.md`.

## 4. 판정과 해석

1. **좌표·정체성 검증은 유효하다.** 370/370 파생이 핀된 identity로 수행되었고,
   파일당 1회 역직렬화·1회 대응이며 준비·최소화·도킹·채점은 0회다. 모든 원소 좌표는
   Å 단위로 타당하고, Mol1은 pocket subset(300 완전, 70 부분)으로 확인됐다.
2. **4ivc는 해결되지 않았다.** 두 HETATM 복사본이 모두 frame-consistent(0.0000 Å)라
   설계한 `RESOLVED_BY_COORDINATES` 규칙이 발동하지 않았다. 사후 체인 선택은 금지되어
   있으므로 4ivc 73건은 `AMBIGUOUS`로 남는다. 정적 분석 단계의 "좌표로 해소 가능"
   가정은 **기각**한다.
3. **3uo4의 34 FAILED는 데이터 쪽 대응 부재다.** 22건은 결정 잔기까지 3 Å 이상 떨어진
   후보(FRAME_INCONSISTENT), 12건은 두 번째 원자 대응이 0.25 Å 이내로 붙는 경우
   (MAPPING_AMBIGUOUS)다. 즉 이 후보들은 "결정 구조의 해당 잔기와 동일 포즈"라는
   가정을 좌표만으로는 지지할 수 없다.
4. **2xb8/3b27의 소수 FAILED도 MAPPING_AMBIGUOUS**로, symmetry/원소 대응이 유일하지
   않다. 통과 후보는 frame-marginal 이내다.
5. **이 결과는 도킹 성능·채점 정확도·최소화 개선의 증거가 아니다.** 좌표 대응 계약의
   실행 증거일 뿐이며, R7-1A-2 호환성(370/370)과 함께 R7-1B(판정 규칙) 입력이 된다.

## 5. 실행 후 정정

- `pocket_overlap`을 벡터화했다(실행 후, 의미 동일). 재계산 대조:
  `r7-evidence/r7-1a3b/pocket-parity.json` — 5개 표본 `all_same=true`.
  실행 기록은 패치 전 코드로 생성됐고, 대응 계약 문자열은 바뀌지 않았다.
- 실패 행은 재시도하지 않는다(단일 사용 계약). 재실행이 필요하면 새 승인·새 run id가
  필요하다.

## 6. 증거 파일

| 파일 | 내용 |
| --- | --- |
| `r7-evidence/r7-1a3b/run/run-r7-1a3b-frame-001.json` | 실행 기록·회계·identity·경과 |
| `r7-evidence/r7-1a3b/run/run-r7-1a3b-frame-001.rows.tsv` | 370행 상태·frame·pocket·mapping SHA |
| `r7-evidence/r7-1a3b/run/run-r7-1a3b-frame-001.claim` | 단일 사용 잠금 |
| `r7-evidence/r7-1a3b/coordinate-summary.json` / `.md` | 표적·역할·범주 집계 |
| `r7-evidence/r7-1a3b/pocket-parity.json` | 실행 후 벡터화 의미 동일 대조 |
| `r7-evidence/r7-1a3b/complex-freeze.json` | 5 complex PDB SHA 동결 |
| `tools/r7/run_coordinate_correspondence.py` | 실행 하네스(회계·claim·예산) |
| `tools/r7/coordinate_inspector.py` | 좌표 inspector(격리 자식) |
| `tools/r7/summarize_coordinate_correspondence.py` | 집계 도구 |
| `tests/unit/test_r7_1a3b_correspondence.py` | 계약 테스트(13 passed) |
| `tests/unit/test_r7_1a3b_summary.py` | 집계 테스트(3 passed) |
