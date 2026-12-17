# R7 병렬 개발 Wave 1 통합 보고서 (MAIN)

작성: 2026-12-15. 상태: 정적 소스·synthetic 테스트·mock scorer만 수행.
실제 CASF 재역직렬화·좌표 재계산·NativeScorerV1 호출·최소화·도킹·production 활성화·커밋/병합/푸시 없음. 누적 evaluator 104회.

## 1. 에이전트별 결과

| 에이전트 | 담당 | 결과 | 테스트 |
| --- | --- | --- | --- |
| Agent A | R7-1B REV6 대응 계약·실행기 | P0 3건 수정 + QA F1 수정, 계약 `r7-1b6-*` | 자체 55, R7 union 129 |
| Agent B | R7-SF 외부 후보 scoring 경로 | 신규 모듈 4개 + tests + 계약 문서 | 79 |
| Agent C | 독립 QA | 독립 반례 테스트·감사 도구·증거 검증 | 독립 295 (unit 289 + integration 6) |
| MAIN | 인터페이스 동결·통합 검증 | 소유권/평가/R8 문서, 통합 회귀, lint 정리 | 통합 507 |

## 2. Agent A — R7-1B REV6

- 계약: correspondence `r7-1b6-correspondence/1.0.0`, selection `r7-1b6-selection-rules/1.0.0`, run `r7-1b6-run/3.0.0`, frame evidence `r7-1b6-frame-evidence/1.0.0`.
- P0-1: 대응 성공(`resolved`)과 좌표계 증거 분리. `validate_frame_evidence()`가 증거 컬럼(출처·계약·종류·좌표계·complex/freeze SHA·fixture·digest)을 검증한 경우에만 `SHARED_COMPLEX_FRAME`; 누락/모순/변조는 `FRAME_EVIDENCE_MISSING` 등으로 배제(`r7_correspondence_contract.py:199-346`, `run_coordinate_correspondence.py:376-390`).
- P0-2: PRIMARY 필수 조건 강화 — `PASS` + numbered candidate + correspondence 계약 일치 + 검증된 frame evidence + pocket evidence + enumeration evidence의 conjunction (`r7_selection_rules.py:334-368`).
- P0-3: `exhaustive`는 문자열 리터럴 `"true"`만 허용, visited/total 엄격 정수·`visited == total`, best/second/gap 유한 검증, 위반 시 `UNIQUENESS_UNVERIFIED` (`r7_selection_rules.py:145-215`).
- QA F1 수정: pocket status가 `SUBSET_VERIFIED`가 아니면 runner는 `FAILED`, selection은 `EXCLUDED_POCKET_EVIDENCE` + flag (`run_coordinate_correspondence.py:369-373`, `r7_selection_rules.py:359-377`).
- 산출물: `tools/r7/verify_rev6_contract.py`(43/43 VERIFIED, 4 PRIMARY / 29 fail-closed / 10 pocket), `tests/unit/test_r7_1b6_contract.py` 55, `docs/r7/R7-1B-REV6-CONTRACT.md`, `docs/r7/R7-1A3B-REV6-EXECUTION-REQUEST.md`, `r7-evidence/r7-1b6/`.

## 3. Agent B — R7-SF 외부 후보 scoring 경로

신규 모듈(기존 production 파일 무수정):
- `external_pose_adapter.py` — `ExternalPoseInput` → `DockingProposal` 변환, shape/topology/charge/reference/mapping/digest 검증, 실패 코드.
- `external_scoring_context.py` — 표적별 공통 receptor·pocket·reference·charge·scorer context, 결정적 fingerprint, context 혼합 거절.
- `external_scoring_batch.py` — original/successor 독립 입력, mock scorer seam(DI), per-candidate 실패 회계(요청=통과+실패+미실행), 결정적 비용 proxy, batch summary.
- `successor_score_record.py` — successor score carrier(`NOT_SCORED` 명시, 원점수 상속 불가), provenance/duplicate/verification 기록.
- 계약: `r7-sf-external-pose-adapter/1.0.0` 등 4종. 테스트 79(SF 전용), `r7-evidence/r7-sf-impl/`.
- 미해결: 실제 physics 미검증(mock만), production context-aware scorer seam 없음, placeholder proposal semantics, chemistry digest-only, private helper 의존, source receipt 신뢰, CASF ingestion bridge 미구현, 비용 proxy 미보정.

## 4. Agent C — 독립 검증

- 독립 테스트 8개 unit 파일 + 1개 integration 파일(295 passed), 도구 `tools/r7/audit_r7_metrics.py`(Top-1/Top-5, RMSD, pairwise inversion rate, 분모 집계), `audit_r7_rows.py`, `validate_r7_evidence.py`, 증거 `r7-evidence/independent-review/`(manifest 44/44 PASS).
- 발견:
  - F1 (High) — PARTIAL_SUBSET이 PASS/PRIMARY로 통과 → Agent A 수정 완료, 독립 테스트로 고정(8+1개).
  - F2 (Medium) — 과거 증거 manifest가 후속 계약 변경으로 HEAD와 불일치. 과거 번들은 역사적 증거로 보존(덮어쓰기 금지). 현재 라운드 `r7-1b6` manifest는 재고정 완료(14/14), `independent-review` 44/44.
  - F3 (Medium) — 과거 저장 summary가 현재 계약 기준 재현과 불일치(보고서에 MISMATCH로 표기, 역사적 유효성은 유지).
  - F4 (Low) — `r7-1b-rev2` eligibility 행이 이전 schema로 strict row audit 불가.
  - F5 (Info) — QA 도구 inversion 정의 자체 수정(제품 결함 아님).
  - F6 — batch seam 결함 없음(14개 신규 테스트).

## 5. MAIN 통합

- 공통 인터페이스·소유권 동결: `docs/r7/R7-INTERFACE-OWNERSHIP.md`; 공통 어휘·경계·기존 증거 보존 규칙.
- 평가 계약·예산: `docs/r7/R7-EVALUATION-CONTRACT.md`; R8 요구사항 초안: `docs/r7/R8-DEVELOPMENT-REQUIREMENTS.md`.
- 통합 lint 정리: 무사용 import 제거, 중복 상수 redefinition 제거(`successor_score_record.py`는 `external_scoring_batch` 상수를 재사용), 테스트 루프 변수 shadowing 제거(`test_r7_1b_selection_rules.py`). 동작 변경 없음, 전체 테스트 재통과.
- 통합 회귀: `tests/unit/test_r7_*.py` + `tests/integration/test_r7_*.py` → **507 passed** (`r7-evidence/r7-parallel-integration/tests.log`).
- 통합 manifest: `r7-evidence/r7-parallel-integration/FILE-SHA.tsv`(65+ 파일, 이번 라운드 변경·추가분, MAIN 작성).
- ruff: 대상 파일 전체 All checks passed.
- `r7-1b6/FILE-SHA.tsv` 재고정(테스트 파일 lint 편집 반영 후 14/14 PASS).

## 6. 남은 승인 항목 / HOLD

- R7-1A-3B REV6 실제 370행 실행 (요청서 준비 완료, 승인 대기)
- R7-SF 실제 scorer 연결·채점 (현재 mock seam만, 실제 physics 미검증)
- R7-1B 실제 재채점, R7-1C 검색 경로, R8 scoring 모델 변경
- production 기본 활성화, 커밋/병합/푸시
- 과거 증거 번들 재-pin 여부(현재는 역사적 증거로 보존, HEAD 재현 불가 문서화)
- 누적 evaluator 104회 유지.
