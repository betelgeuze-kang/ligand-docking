# R6-7 — 제품 연결 종결 (최종 통합 검증)

작성 2026-12-14 · 범위: 소스·synthetic 회귀 · 상태: **종결 근거 제출 (검토 대기)**
`pipeline.py` SHA `91f0cc3f2207f36521e6bc858709ed48ae4bab49cd3227056d7eefb10d27e117`
(변경 금지 유지). sealed result schema 변경·생산 기본 활성화·실제 분자 실행 없음.
누적 NativeScorerV1 호출 104 유지(이번 라운드 0회).

## 1. P0 — 실제 생산 타입 검증

- `search_coordinate_evidence.sealed_result_receipt(result)`:
  `isinstance(result, DockingPipelineResultV1)`를 요구하고, 생성 증명이 통과한
  `receipt_sha256`만 읽는다. 속성만 같은 stand-in 객체는
  `SearchCoordinateUnavailable`로 거절한다.
- 생산 진입점 `apply_joint_hydrogen_post_search()`는 항상 sealed 경로를 사용한다.
- synthetic 테스트용 경로는 `apply_joint_hydrogen_post_search_unsealed()`로 분리했고,
  `verify_search_coordinates_unsealed()`와 함께 **테스트 내부 전용**임을 docstring에 명시했다.
  stand-in에 `request`가 있으면 identity 검증은 동일하게 수행한다.

## 2. P0 — 정상 좌표 보존 → successor 생성

`test_engine_v2_standalone_pipeline_core.py::test_post_search_binds_real_refined_coordinates`:

- 실제 `DockingPipeline().run()`을 수행하면서 refiner를 recording subclass로 바꿔
  proposal fingerprint별 post-refinement 좌표를 보존한다.
- 보존 좌표로 `SearchCoordinateEvidenceV1`을 만들면 실제 receipt(64-hex) 경계를 통과하고,
  `verify_search_coordinates`가 refinement receipt의 `post_coordinates_sha256`과 일치함을
  확인한다(정상 경로 PASS).
- 같은 요청으로 `apply_joint_hydrogen_post_search`가 실제 successor를 생성한다
  (`NOT_SCORED`, 검증된 receipt 전달).

**정직한 한계**: 이 테스트는 "caller가 보존한 좌표를 받으면 계약이 성립한다"를 증명한다.
**엔진이 생산 경로에서 post-refinement 좌표를 스스로 보존·제공한다는 것은 아직 증명되지
않았다** — sealed result에는 digest만 남는다. R7-1 착수 전 P0 선행 작업으로
"엔진 내 coordinate carrier(읽기 전용) 또는 refinement 시점 export"를 요구한다.

## 3. P1 — receptor·topology 원본 결속

`verify_prepared_identity()`가 `result.request`의 prepared 시스템과 대조한다:

- receptor 좌표: shape + `torch.equal`(float64) 일치
- receptor 원자번호·bond pairs: prepared receptor와 일치
- ligand 원자번호·bond pairs: prepared ligand와 일치

거절 테스트(실제 run 기반):

| 주입 | 결과 |
| --- | --- |
| receptor 좌표 0.01 Å 이동 | `SearchCoordinateBindingError` (receptor coordinates) |
| receptor bond 1개 제거 | `SearchCoordinateBindingError` (receptor bonds) |
| ligand 원자번호 1개 교체 | `SearchCoordinateBindingError` (ligand topology) |
| 동일 크기 ligand bond 교체 | `SearchCoordinateBindingError` (ligand bonds) |
| sealed 타입 stand-in | `SearchCoordinateUnavailable` (actual sealed type) |

## 4. P1 — 회귀 목록 복원

- **실행한 테스트 파일 19개**: 이전 17개 + `test_engine_v2_scoring_diagnostics.py` +
  `test_engine_v2_rev3_contrast_contracts.py`.
- 결과: **208 passed, 0 failed** (`r6-evidence/r6-7/regression.log`). 이번 심의는 재실행 없이
  저장 로그를 확인했다.
- ruff: 변경 파일 clean(레거시 physics 파일은 미접촉).
- **`FILE-SHA.tsv` 구성 35개**(변경 파일 기준 매니페스트, 실행 파일 수와 다름):
  - 제품 코드 14개
  - 테스트 17개 (실행한 19개와 별개 — 매니페스트는 변경된 테스트 파일만 포함)
  - 증거 파일 3개
  - 설계 문서 1개
  - 합계 35개. 이전 판의 "32 files" 표기는 오기였으며 본 항목으로 정정한다.

## 5. R7-0 준비 문서

`docs/r6/R7-0-MULTI-TARGET-VALIDATION-PLAN.md`에 추가:

- 기존 엔진(disabled) vs opt-in joint 비교 행렬
- `docking_rmsd`, `failure_rate`, `candidate_retention`, `native_like_recall@k`,
  `ranking_inversion_rate`, `wall_time_s`, `peak_rss_mb`, `scorer_calls` 정의
- 표적당 예산(후보 ≤ 64, wall ≤ 15분)과 중단 조건(digest 불일치, 검증 위반, scorer > 0,
  실패율 +10%p)
- 실패 attempt 보존·분모 불일치 시 전체 실행 무효화

## 6. 남은 한계 (명시)

- post-refinement 좌표는 caller가 실행 중 보존해야 한다(sealed result에는 digest만 남는다).
- identity 결속은 `result.request`의 prepared 시스템에 의존한다. request가 없는 결과는
  생산 경로에서 `SearchCoordinateUnavailable`로 거절한다.
- 실패율·retention·RMSD 실측은 R7-1 승인 이후에만 수행한다(이번 라운드 실행 없음).
- **successor 계보 경계**: receptor deformation(탄성 relaxation)으로 좌표가 바뀌는 경로는
  현재 contract가 거절한다. 이는 결함이 아니라 범위 선언이며, receptor-deformed successor는
  별도 lineage로 R8 scoring 심의에서 정의한다. R6-7은 이 경계를 확장하지 않는다.

## 7. 판정 요청

- R6-7 종결 여부: 소스·synthetic 범위 충족.
- R7-1(실제 다중 표적 실행)·R8·생산 기본 활성화·커밋: HOLD 유지.
