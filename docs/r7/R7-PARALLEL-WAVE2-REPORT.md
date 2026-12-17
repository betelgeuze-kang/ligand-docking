# R7 Wave 2 병렬 개발 통합 보고서

계약: `r7-wave2-integration/1.0.0` (2026-12-15)
범위: R7-1B REV7 정적 보정, R7-SF 외부 후보→실제 scorer 인터페이스 연결(호출 차단·dry-run), 독립 QA·평가 지표. 실제 분자 실행·채점·최소화·도킹·production 활성화·커밋·병합·푸시는 HOLD.

## 1. 에이전트별 산출물

### Agent A — R7-1B REV7 (실행 신뢰성)
계약: correspondence `r7-1b7-correspondence/1.0.0`, selection `r7-1b7-selection-rules/1.0.0`, run `r7-1b7-run/3.0.0`, frame evidence `r7-1b6-frame-evidence/1.0.0`.
- P0-1: `loader_identity.py:30-39` coordinate inspector pin 추가, `:117-185` pin/런타임/disk 재해시 검증; `isolated_pickle_loader.py:115-117` 자식이 실제 실행 inspector path/sha 보고; `run_coordinate_correspondence.py:303,327` 검증. (MAIN이 자식 메타 편집 승인)
- P0-2: `run_coordinate_correspondence.py:155-212` `validate_complex_freeze`(승인 freeze SHA `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30`, 정확 5표적 {1gpk,2xb8,3b27,3uo4,4ivc}); `:215-272` `validate_inputs`(manifest `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c`, 370행); `:274-288` preflight 공용; `:613-670` claim 전 실행.
- P0-3: `r7_selection_rules.py:114-130` 승인 pins, `:259-294` `_pinned_frame_check`(kind/freeze/target complex/교차표적·synthetic 거절), `:488-495` `decide_with_pins`, `:535+` `evaluate_rows`; runner `:524-536,571-576` pinned 판정. 35컬럼 TSV 왕복.
- 증거: `tools/r7/verify_rev7_contract.py` 52/52 VERIFIED → `r7-evidence/r7-1b7/`; `test_r7_1b7_contract.py` 69 passed.
- 미해결: unpinned `decide(row)`는 합성/레거시 호환 유지(실 모집단은 runner 경로에서 pinned 강제). verification 도구는 rows.tsv 미생성.

### Agent B — R7-SF 통합 2단계 (scorer interface, 호출 차단)
- 신규 `external_candidate_ingestion.py`: 주입 decoder seam(`:159`), `ExternalCandidateSource`→`ExternalPoseInput`(`:332`), topology/charge/reference 결속(`:424`), ORIGINAL_POSE receipt 금지/SUCCESSOR 필수.
- 신규 `external_scorer_connector.py`: `ChemistryPoseScorerV1` lazy interface introspection(`:234`), context/config/proposal fingerprint 검증(`:283,:347,:495,:510`), call plan(`:761`), 무조건 차단 가드(`:838`, `REAL_SCORER_CALL_BLOCKED`), synthetic dry-run(`:1049`).
- 수정 `external_scoring_context.py`(공유 context 팩토리 `:469`, thread-safe registry `:511,:546`), `external_scoring_batch.py`(row backend/config provenance `:602-603`, SCORE provenance `:650`, cost model `:1165,:1218`), `successor_score_record.py`(backend/config/context provenance `:277-278`, SCORED/SCORE_FAILED 요구 `:391,:423`).
- Dry-run: `r7-evidence/r7-sf-wave2/dry-run-verification.json` requested 3, planned 2, failed 1(`INVALID_CANDIDATE`), call_attempted 0, real_scorer_called 0, guard `REAL_SCORER_CALL_BLOCKED`, cost 205 units. tests 30 Wave2 / 109 R7-SF.
- 미해결: 실제 physics 미검증, identity caller-supplied, private adapter helper 의존, registry caller 관리, prep-failure row semantics.

### Agent C — 독립 QA·평가 지표
- 14 테스트 파일(independent `*.py`), 5 도구(`audit_r7_metrics.py`, `audit_r7_performance.py`, `audit_r7_rows.py`, `validate_r7_evidence.py`, `audit_r7_evidence_policy.py`), suite 404 passed.
- 성능 지표: Top-1/Top-5 macro & slot micro, candidate micro, RMSD 분포, pairwise inversion rate, tie-break `(rank, proposal_index, candidate_id)`(native RMSD 금지), all-fail/0-valid 분모 보존; synthetic 입력 `r7-evidence/independent-review/wave2/performance-synthetic.json`, `population-cost.json`.
- 파생: `evidence-policy.json` 4 current-wave 번들 확인.

### MAIN — 통합
- 소유권·기준 문서: `R7-INTERFACE-OWNERSHIP.md` §5, `R7-EVALUATION-CONTRACT.md` §5, `R7-EVIDENCE-ARCHIVE-POLICY.md`, `r7-evidence/archive-status.json`(과거 번들 재-pin 없음; HISTORICAL_SOURCE_DRIFT).
- 정적 설계·조사: `R7-1C-SEARCH-PATH-SURVEY.md`, `R8-EXPERIMENT-DESIGN.md`.
- 비용: `tools/r7/estimate_r7_cost.py`(r7-cost-estimate/1.0.0), `tests/unit/test_r7_cost_estimator.py` 9 passed.
- Lint 정리(MAIN): unused import 제거, `run_coordinate_correspondence.py`의 `APPROVED_FRAME_PINS` 재export 보존(`# noqa: F401`, 테스트 patching용), `audit_r7_evidence_policy.py` E402 noqa, 무사용 locals 제거. 남은 ruff 3건은 Wave 무관 기존 파일(`constraint_geometry.py`, `trajectory_codec.py`).

## 2. 최종 회귀 결과 (MAIN, 통합 시점 1회)

- `python3 -m pytest tests/unit/test_r7_*.py tests/integration/test_r7_*.py -q` → **724 passed** (unit 717 + integration 7; 13.27s/13.10s+1.60s). 로그 `r7-evidence/r7-parallel-integration-w2/tests.log`.
- 독립 QA suite 재실행: 404 passed.
- REV7 verification: `verify_rev7_contract.py` 52/52 VERIFIED.
- 매니페스트: r7-1b7 16/16, r7-sf-wave2 4/4, independent-review/wave2 24/24, Wave 1 independent-review 44/44 PASS. r7-1b5/r7-1b6은 HISTORICAL_SOURCE_DRIFT(정책상 재-pin 안 함).
- evaluator 누적 104회 유지(신규 호출 0).

## 3. 미해결·승인 대기

- R7-1B REV7 실제 370행 재역직렬화·대응 재판정: HOLD(승인 필요).
- NativeScorerV1/ChemistryPoseScorerV1 실제 호출, 최소화·도킹, R7-1C 검색 경로 실행, R8 구현: HOLD.
- production 기본 활성화, 커밋·병합·푸시: HOLD.
- 과거 번들 `r7-1b5` 계약 필드 3건 재현 불일치·r7-1b6 manifest drift: 정책상 기록만 유지.
