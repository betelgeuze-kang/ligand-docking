# R7 Wave 12 병렬 개발 통합 보고서

작성: MAIN, 2026-12-15. 범위: Wave 12 정적 구현·synthetic 검증·증거 복구·승인 패키지 준비. 실제 CASF 로드·분자 준비·채점·최소화·도킹·production 활성화·커밋/병합/푸시 없음. 누적 evaluator 104 유지 (신규 호출 0).

## 1. 판정 요약

| 영역 | 결과 |
| --- | --- |
| Wave 11 증거 파일 24개 손상 복구 | 24/24 golden SHA 일치, 불일치 0 |
| Agent A — SF-1A H geometry 증거 영속화 | 4 신규 테스트 + targeted 104 + CLI 25 PASS, ruff PASS |
| Agent B — SF-1B→SF-1C 정적 호환성 검토 | **BLOCKED** (11 BLOCKER / 4 GAP / 2 PASS), scorer 0, import 0 |
| Agent C — 독립 QA + H geometry amendment | SF-1B audit PASS(경고 1), amendment PASS, 16 tests PASS |
| MAIN — SF-1B 실행 통제·승인 패키지 | PENDING_APPROVAL, READY, evaluator 104 |
| 통합 회귀 | 1855 passed, 1 skipped (R7 union) |
| production | HOLD |

## 2. 사고 및 복구 (Wave 11 증거)

- 19:40:10경 Wave 11 파일 24개가 `"2 2\n"`으로 덮였고, 19:39 baseline 스냅샷 + 대화 로그·세션 저장소에서 정본을 복구했다. 원인은 미확정.
- Wave 11 `FILE-SHA.tsv` 재구성 결과 24/24 golden 일치 (`6bbd78ff...`), `archive-status.json` golden `eff7179...` 복원.
- 상세: `docs/r7/R7-WAVE11-EVIDENCE-RECOVERY-INCIDENT.md`.
- 원본 Wave 11 FAIL(H geometry 증거 미영속화)은 그대로 유지되며, 사후 검산은 Agent C의 별도 amendment로 분리했다 (`docs/r7/R7-W11-HGEOMETRY-EVIDENCE-AMENDMENT.md`).

## 3. 담당별 결과

### Agent A — H geometry 영속화
- 수정: `docking/r7_1gpk_preparation.py`, `r7_1gpk_preparation_runner.py`, `r7_1gpk_preparation_worker.py`, `r7_sf1a_artifact_store.py`.
- 신규: `HYDROGEN_GEOMETRY_CONTRACT="hydrogen-geometry/1.0.0"`, `PreparedLigandRecord.hydrogen_geometry`, `PreparationError.hydrogen_geometry`, `CandidateExecutionRecord.hydrogen_geometry`, `progress.json`의 `hydrogen_geometry`/`hydrogen_geometry_status`, `sf1b_called/sf1c_called=false`, explicit counters 0.
- 기존 계약 버전/기존 SF-1A 산출물 불변. 증거: `r7-evidence/r7-sf1a-hgeometry-w12/` (13/13 PASS).

### Agent B — SF-1B→SF-1C 정적 호환성
- `tools/r7/audit_sf1b_sf1c_compatibility.py`, `docs/r7/R7-SF-1B-SF1C-COMPATIBILITY-REVIEW.md`, `tests/unit/test_r7_sf1b_sf1c_compat_w12.py` (17 passed).
- BLOCKER 핵심: `CTX-SCHEMA-001` SF-1B `AuthenticatedContext`가 제품 `ExternalScoringContext` 필드 11개 누락(10개 SF-1B 전용 키), `PROPOSAL-IDENTITY-001` 9키 vs 13키 fingerprint 불일치, `CANDIDATE-POSE-001` 전달 변환기 부재, `WORKER-REQUEST-001` worker request 계약 불일치, `PRODUCT-WORKER-BUG-001` `external_real_scorer_worker.py:1304` `context.ligand_system_sha256` 참조 오류(미실행).
- 따라서 SF-1B 저장 산출물은 제품 scorer에 직접 투입 불가. SF-1C 채점은 추가 제품 adapter/contract 작업 전까지 HOLD.
- 증거: `r7-evidence/r7-sf1b-sf1c-compat-w12/` (7/7 PASS).

### Agent C — 독립 QA
- `tools/r7/audit_sf1b_reentry_w12.py`, `tools/r7/audit_w11_hgeometry_amendment.py`, 테스트 16 passed (SF-1B 12 + amendment 4), ruff PASS.
- SF-1B 저장 입력 재구성 audit PASS (경고 `SF1BC_NO_EXPLICIT_COUNTERS`: Wave 11 산출물에 명시적 sf1b/sf1c 카운터 필드 없음 — 향후 실행부터 저장).
- H geometry amendment: 기존 manifest `2156edc7...` 28/28 유지, 기존 H-geometry 증거 5곳 부재 확인, 사후 재계산 4/4 PASS (H=19, heavy=18, max bond deviation 0.02003 Å, min H-H 1.564–1.682 Å). 기존 FAIL은 원본 그대로 유지.
- 변조 반례 9종(좌표 1비트, 결합차수, 전하, H-parent, 동종 원자수 교체, receptor 교체, reference 좌표, 부분 산출물, 교차 후보 혼입) 거절 PASS.
- 증거: `r7-evidence/independent-review/wave12/` (13/13 PASS, amendment 4/4 PASS).

### MAIN — 실행 통제·승인 패키지
- `docs/r7/R7-SF-1B-WAVE12-EXECUTION-CONTROL.md`, `r7-evidence/r7-sf1b-wave12-approval/` (`approval-request.json` PENDING_APPROVAL, `source-pins.json`, `artifact-pins.json`, `readiness.json`, FILE-SHA 5/5 PASS).
- SF-1B 재진입 1회·표적 1gpk·후보 4개 고정·출력 `r7-evidence/r7-sf1b-1gpk-001/reentry.json`(부재 확인)·CASF/scorer/minimization/docking 0·evaluator 0/104. readiness=READY.
- W12 소스 SHA 11파일 및 W11 baseline(`e76d48e6...`) 대조 기록. Agent A 변경 4파일 표시.
- SF-1B 재진입은 **사용자 명시 승인 전 미실행**. SF-1C는 호환성 BLOCKED로 본 승인 범위 밖.

## 4. 통합 검증

- R7 union `python3 -m pytest tests/unit/test_r7_*.py tests/integration/test_r7_*.py -q` → **1855 passed, 1 skipped, 2 warnings in 120.75s** (`r7-evidence/r7-parallel-integration-w12/pytest-union-wave12.log`).
- 검증 스크립트: `r7-evidence/r7-parallel-integration-w12/verify_wave12_integration.py` → audit_ok true (`integration.json`): 6개 매니페스트 PASS, approval PENDING, SF-1B 미실행, readiness READY, SF-1A manifest 불변, W11 tuple 복원, compat BLOCKED·scorer 0.
- archive-status에 W12 번들 6개 CURRENT_VERIFIED 등록, W12 소스 변경으로 드리프트된 이전 번들(W11 integration, independent-review/wave10, artifact-store-w10, loader-w9)을 HISTORICAL_SOURCE_DRIFT로 분류(노트 기록, 과거 증거 미수정).
- 정책 감사: `r7-evidence/r7-parallel-integration-w12/evidence-policy-audit.json`.

## 5. 미해결 / 다음 단계

1. SF-1B 재진입 실제 실행: **별도 승인 대기** (승인 패키지 PENDING_APPROVAL).
2. SF-1B→SF-1C 호환 BLOCKER 11건 해소(제품 `ExternalScoringContext`/proposal/pose adapter/worker request 계약 연결) 및 `PRODUCT-WORKER-BUG-001` 수정 — 승인 전 개발 범위.
3. H-geometry 명시적 호출 카운터는 향후 준비 실행에서 저장 예정.
4. SF-1C 실제 채점·docking·R8 scoring 변경·production 활성화·커밋/병합/푸시: HOLD.

## 6. 파일 요약

- 수정/추가 소스: `betelgeuze_engine_v2/docking/r7_1gpk_preparation.py`, `r7_1gpk_preparation_runner.py`, `r7_1gpk_preparation_worker.py`, `r7_sf1a_artifact_store.py`; 도구 `tools/r7/build_sf1b_wave12_package.py`, `audit_sf1b_sf1c_compatibility.py`, `audit_sf1b_reentry_w12.py`, `audit_w11_hgeometry_amendment.py`.
- 신규 테스트: `tests/unit/test_r7_sf1a_hgeometry_w12.py`, `test_r7_sf1b_sf1c_compat_w12.py`, `test_r7_independent_wave12_sf1b.py`, `test_r7_independent_wave12_hgeometry_amendment.py`.
- 신규 문서: `docs/r7/R7-SF-1A-HGEOMETRY-PERSISTENCE-W12.md`, `R7-SF-1B-SF1C-COMPATIBILITY-REVIEW.md`, `R7-W11-HGEOMETRY-EVIDENCE-AMENDMENT.md`, `R7-SF-1B-WAVE12-EXECUTION-CONTROL.md`, `R7-WAVE11-EVIDENCE-RECOVERY-INCIDENT.md`, 본 문서.
- 증거 번들: `r7-evidence/r7-sf1a-hgeometry-w12/`, `r7-evidence/r7-sf1b-sf1c-compat-w12/`, `r7-evidence/independent-review/wave12/`, `r7-evidence/r7-sf1b-wave12-approval/`, `r7-evidence/r7-sf1b-wave12-baseline/`, `r7-evidence/r7-parallel-integration-w12/`.
