# R7-1A-2 실제 실행 결과 — 370파일 호환성 배치 (승인 1회)

상태: **EXECUTED / R7-1A-2 종결 후보**
승인: 사용자 승인(2026-12-14, "승인") — 1회 실행, run id `r7-1a2-compat-001`
범위: 실제 370파일 역직렬화 + metadata 수집만. 채점·최소화·도킹·변환 없음. evaluator 104 유지.

## 1. 실행 결과

| 항목 | 값 |
| --- | --- |
| status | **COMPLETED** |
| total_rows / started / completed | 370 / 370 / **370** |
| failed / format_mismatch / not_run | **0 / 0 / 0** |
| elapsed | **58.742 s** (예산 600 s) |
| targets | 5 |
| exit code | 0 |
| run record | `r7-evidence/r7-1a2/run/run-r7-1a2-compat-001.json` |
| rows | `r7-evidence/r7-1a2/run/run-r7-1a2-compat-001.rows.tsv` (370 PASS) |
| claim | `run-r7-1a2-compat-001.claim` (재실행 거절) |

## 2. 수집된 metadata (전 370쌍 × 2 Mol)

| 필드 | 결과 |
| --- | --- |
| shape | 370/370 `mol_pair` |
| 두 Mol 원소 | 740개 객체 모두 기록 |
| atoms | 25 – 199 (중앙값 59.5) |
| heavy_atoms | 16 – 199 |
| bonds | 26 – 193 |
| conformers | 전부 1 |
| all_conformers_3d | **740/740 true** |
| coords_finite / coords_shape_ok | **740/740 true** |
| has_hydrogens | 각 쌍에서 1개 true / 1개 false (370 : 370) |
| roles | 전부 `UNVERIFIED` (역할 미확정) |
| identity·runtime 블록 | 370/370 기록 |

## 3. 해석

- 370쌍 모두 "수소 포함 mol 1개 + 수소 미포함 mol 1개" 구조다.
  - 이는 ligand(수소 포함) / receptor(수소 미포함) 가설과 일치하지만, **역할은 아직 확정하지 않는다**(UNVERIFIED 유지, R7-1A-3 승인 후 판정).
- conformer는 전부 1개, 좌표는 전부 3D·유한·shape 정상이다.
- 원자 수 범위(25–199)는 CASF pose 파일이 단일 리간드 + 수용체 페어를 담는 규모와 모순되지 않는다. 다만 이는 구조적 관찰일 뿐 좌표 품질 검증이 아니다.

## 4. 이번 실행이 증명한 것 / 증명하지 않는 것

증명:

- 동결 매니페스트 370행 전부가 고정 SHA로 정확히 소비됐다(부모 해시 → stdin → 자식 재검증).
- bwrap 격리·REAL allowlist·tuple 계약·inspector·runtime identity가 **실제 CASF 입력**에서 작동한다.
- 실패 0, 누락 0, 600초 예산 준수(58.7초).
- 재실행 불가(claim) — 동일 실행 기록의 재사용 차단.

증명하지 않음:

- ligand/receptor 역할, 결합 부위, 좌표 RMSD·결합 길이·충돌 등 구조 품질.
- 채점·최소화·도킹 성능.
- 다른 데이터셋으로의 일반화.

## 4-1. 증거 매니페스트

`r7-evidence/r7-1a2/FILE-SHA.tsv` — **71/71 PASS**, 매니페스트 SHA
`246e081875c523609ecde20596f8c597cb1fabf795c07625488ed2e344b11ddb`
(코드·테스트·로그·실행 산출물 포함, 문서는 제외).

## 5. 다음 단계 제안 (승인 요청)

R7-1A-3 구조 검증:

1. 역할 판정 규칙 고정(수소 유무 + 원자 수 + 중원자 조성 기준) 및 370쌍 재분류 — metadata만 사용, 좌표 재로드 없음
2. 금속·비표준 원소, 다중 fragment, 0-heavy mol 등 거부 규칙
3. 대표 표본의 좌표 기하 검사(결합 길이 분포, 수소–중원자 거리) — 좌표 재역직렬화 1회 추가 승인 필요
4. R7-1B/C(채점·도킹)는 별도 심의

누적 evaluator 104회, production HOLD 유지.

## 부기 — 승인 이력

- 실행 직전 세션 사용자 메시지에 "승인"이 기록되어 있다(2026-12-14).
- 다만 `R7-1A-2 실행 심의`(ACCEPTED_DIAGNOSTIC)는 이 승인 원문과의 독립적 결속을 확인하지 못했으며,
  이 문서는 승인 이력을 **NOT_INDEPENDENTLY_VERIFIED**로 구분한다. 실행 결과 자체는 보존한다.
