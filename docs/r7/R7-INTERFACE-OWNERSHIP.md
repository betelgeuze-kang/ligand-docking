# R7 병렬 개발 — 공통 인터페이스 동결 및 파일 소유권 (MAIN)

작성: R7 병렬 개발 Wave 1 시작 시점. 이 문서는 MAIN이 소유하며, 예외는 사용자 승인으로만 변경한다.
실제 분자 입력·채점·최소화·도킹·production 활성화·커밋/병합/푸시는 HOLD.

## 1. 에이전트별 소유권

| 소유자 | 수정 가능 파일 | 신규 산출물 |
| --- | --- | --- |
| MAIN | 공통 계약 문서, `docs/r7/*`, `betelgeuze_engine_v2/docking/__init__.py`, 통합 보고서, `r7-evidence/r7-parallel-integration/` | 통합 회귀 로그, `FILE-SHA.tsv` |
| Agent A (Docking) | `betelgeuze_engine_v2/docking/r7_correspondence_contract.py`, `r7_selection_rules.py`, `ligand_reference_connectivity.py`, `tools/r7/run_coordinate_correspondence.py`, `tools/r7/verify_rev6_contract.py` | `tests/unit/test_r7_1b6_contract.py`, `docs/r7/R7-1B-REV6-CONTRACT.md`, `docs/r7/R7-1A3B-REV6-EXECUTION-REQUEST.md`, `r7-evidence/r7-1b6/` |
| Agent B (Scoring) | `external_pose_adapter.py`, `external_scoring_context.py`, `external_scoring_batch.py`, `successor_score_record.py` (신규) | `tests/unit/test_r7_sf_*.py`, `docs/r7/R7-SF-EXTERNAL-SCORING-CONTRACT.md`, `r7-evidence/r7-sf-impl/` |
| Agent C (QA) | 없음 (제품 코드 수정 금지) | `tests/unit/test_r7_independent_*.py`, `tests/integration/test_r7_independent_*.py`, `tools/r7/audit_r7_*.py`, `tools/r7/validate_r7_*.py`, `r7-evidence/independent-review/` |

기존 `docs/r7/R7-1B-REV5-CONTRACT.md`, `R7-1A3B-REV5-EXECUTION-REQUEST.md`, `r7-evidence/r7-1b5/`, `r7-evidence/r7-1a3b/` 등 기존 증거는 어떤 에이전트도 덮어쓰지 않는다.

## 2. 동결된 공통 어휘 (변경 금지)

- Correspondence: `UNIQUE_MAPPING`, `AMBIGUOUS_MAPPING`, `UNIQUENESS_UNVERIFIED`, `INVALID_MAPPING`.
- Selection: `PRIMARY`, `SENSITIVITY_ELEMENT_ONLY`, `SENSITIVITY_MAPPING_AMBIGUOUS`, `LEGACY_DIAGNOSTIC`, `COPY_EQUIVALENCE_UNVERIFIED`, `UNIQUENESS_UNVERIFIED`, `EXCLUDED_REFERENCE_ALIAS`.
- Frame evidence: `SHARED_COMPLEX_FRAME`(명시적 증거가 있는 경우에만), `FRAME_OFFSET_DIAGNOSTIC`, `REFERENCE_FRAME_EVIDENCE_MISSING`.
- PRIMARY는 `PASS` + correspondence 계약 일치 + 검증된 프레임 증거 + `exhaustive == "true"`(문자열 리터럴)일 때만 허용하고, 그 외는 fail-closed.
- `metric_contract`는 계산 행마다 기록되며 selection 계약은 동일 문자열을 import한다.

## 3. 동결된 경계

- `betelgeuze_engine_v2/docking/scorer_v1.py`, `pipeline.py`, `conformers.py` 및 production 기본 설정은 이번 라운드에서 변경 금지.
- `DockingPipelineResultV1` 스키마 확장 금지(정상 좌표는 별도 전달 객체로 보존).
- NativeScorerV1 실제 호출, 실제 CASF 역직렬화·좌표 재계산, 최소화, 도킹: 0회 유지.
- 누적 evaluator: 104회 유지.
- assertion 완화, 실패 사례 삭제, 기존 증거 덮어쓰기 금지.

## 4. 검증·통합 규칙

- 개별 구현 중: 담당 모듈 테스트만.
- 독립 검증: Agent C 반례 테스트.
- 통합 시점: MAIN이 R7 전체 회귀 1회 실행(`tests/unit/test_r7_*.py` + 신규 SF/independent 테스트) 후 통합 보고서 작성.
- 문서만 변경: 관련 증거 재검증만.
- 실패 발견: 담당 에이전트에게 직접 반환하여 수정, MAIN은 최종 diff·테스트 재확인.
- 최종 `FILE-SHA.tsv`는 MAIN만 작성한다.

## 5. Wave 2 파일 소유권 (2026-12-15)

| 담당 | 소유 파일 |
| --- | --- |
| Agent A | `r7_correspondence_contract.py`, `r7_selection_rules.py`, `loader_identity.py`(신규 위임), `tools/r7/run_coordinate_correspondence.py`, `tools/r7/verify_rev7_contract.py`, `tests/unit/test_r7_1b7_contract.py`, `docs/r7/R7-1B-REV7-CONTRACT.md`, `docs/r7/R7-1A3B-REV7-EXECUTION-REQUEST.md`, `r7-evidence/r7-1b7/` |
| Agent B | `external_candidate_ingestion.py`, `external_scorer_connector.py`, `external_pose_adapter.py`, `external_scoring_context.py`, `external_scoring_batch.py`, `successor_score_record.py`, `tests/unit/test_r7_sf_wave2_*.py`, `docs/r7/R7-SF-EXTERNAL-SCORER-INTERFACE.md`, `r7-evidence/r7-sf-wave2/` |
| Agent C | `tests/unit/test_r7_independent_*.py`, `tests/integration/test_r7_independent_*.py`, `tools/r7/audit_r7_*.py`, `tools/r7/validate_r7_*.py`, `r7-evidence/independent-review/wave2/` |
| MAIN | 공용 계약 문서, `tools/r7/estimate_r7_cost.py`, `tests/unit/test_r7_cost_estimator.py`, 통합 보고서·`FILE-SHA.tsv`, `r7-evidence/r7-parallel-integration-w2/` |

- 과거 증거 번들은 재-pin하지 않는다(`docs/r7/R7-EVIDENCE-ARCHIVE-POLICY.md`). `r7-evidence/r7-1a2`, `r7-1a3a`, `r7-1a3b`, `r7-1b`, `r7-1b-rev2`~`r7-1b6`은 HISTORICAL_SOURCE_DRIFT로 표기되며 원본 그대로 보존한다.
- Wave 2 산출물은 새 디렉터리에만 신규 매니페스트를 발행한다.
- 실제 CASF 재역직렬화, NativeScorerV1/ChemistryPoseScorerV1 호출, 최소화·도킹, production 활성화, 커밋·병합·푸시는 HOLD.
