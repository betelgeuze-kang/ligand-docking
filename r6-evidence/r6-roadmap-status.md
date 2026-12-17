# R6 로드맵 상태 — P0/P1/P2 납품 매핑

기준 위치: `.worktrees/r6` (브랜치 워크트리). production 경로·기본 profile·기존 receipt 미변경.

## P0

| 과제 | 산출물 | 증거 |
|---|---|---|
| Hydrogen preparation | `betelgeuze_engine_v2/docking/hydrogen_geometry.py` — sanitization(원자번호·결합 길이·charge), hybridization 판정, `prepare_mobile_hydrogens`, 발산 시 사유 보고 | `tests/unit/test_engine_v2_hydrogen_geometry.py`, P0-R6-1-REPORT |
| Docking RMSD | `docking/pose_metrics.py` — receptor 좌표계 고정, heavy graph symmetry mapping, `docking_rmsd_to_*`/`relaxation_displacement_rmsd`(aligned와 분리) | `tests/unit/test_docking_pose_metrics.py`, `r6-evidence/r6-scores/…pose_metrics.json` |
| Reference 분리 | `docking/constraint_geometry.py`, conformer profile의 source-pose 고정(`fixed_source_bound_conformer_profile`), proposal/receptor identity 분리 | R6-2 reports, `tests/unit/test_engine_v2_fixed_source_bound_conformer_profile.py` |

## P1

| 과제 | 산출물 | 증거 |
|---|---|---|
| Joint H relaxation | `docking/joint_hydrogen_relaxation.py` — ligand/pocket H 공동 최적화, receptor H frame 활성화(LJ C10 + bonded), mobile/fixed 마스크 | `tests/unit/test_engine_v2_joint_hydrogen_relaxation.py` |
| Relaxation 검증 | `docking/joint_relaxation_stage.py` — staged 검증, 계약 1.1.0, 분모 정확 등식, 실패 행 보존 | `test_engine_v2_joint_relaxation_stage.py`, rev3 contrast |
| Scoring diagnostics | `docking/scoring_diagnostics.py` — pair-level vdW/H-bond/internal strain 추적 | `test_engine_v2_scoring_diagnostics.py` |
| Pipeline 배선(opt-in) | `docking/pipeline_joint_hydrogen.py` — disabled 기본, selector·successor(NOT_SCORED)·guard·refined-search 결속 | `test_engine_v2_r6_4_pipeline_adapter.py` |

## P2 — 상태: **PARTIAL_DELIVERED**

| 과제 | 산출물 | 판정 |
|---|---|---|
| Polar-H 모델 | `docking/polar_hydrogen_model.py` — opt-in 후보(고정 파라미터·cutoff), 생산 scorer 미연결 | DELIVERED (후보 모델이지만 생산 미연결) |
| Scoring 개선 | 설계·진단만 — receptor deformation 모델은 R8 승인 필요 | **NOT_DELIVERED — R8로 이관** (P2 "완료"로 보고하지 않는다) |

P2 격차 기록: R6 기간에 실제로 구현된 것은 polar-H **후보 모델**과 pair-level **진단**이며,
scoring 함수 자체의 개선(vdW/H-bond 균형, receptor deformation 상대에너지)은 구현·검증되지
않았다. 이 격차는 R8 심의 전까지 열린 항목으로 유지한다.

## 검증 요약 (R6 union)

- 161 passed (기존 105 + polar 14 + scoring 14 + rev2 9 + rev3 7 + r6-4 12)
- packaging guards 3 passed, ruff clean
- SHA manifest: `r6-evidence/r6-3-rev3/FILE-SHA.tsv` (18파일)

## 미승인/미착수 (사용자 게이트 명시)

- R7 다중 표적 검증 — NOT_AUTHORIZED
- R8 scoring 모델 변경 — NOT_AUTHORIZED
- 생산 pipeline 기본 경로 승격 — HOLD
- 신규 evaluator 호출 — 미승인
- GPT bridge 검토 — 사용자가 생략 지시(2026-12-14)
