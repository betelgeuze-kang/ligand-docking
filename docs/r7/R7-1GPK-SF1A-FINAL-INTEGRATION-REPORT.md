# R7-1GPK SF-1A 최종 통합 보고 (Wave 9)

작성: MAIN · 2026-12-15 · 범위: 소스·synthetic·정적 검증만 수행.
실제 CASF 입력 로드/분자 준비, NativeScorerV1 호출, 최소화·도킹, production 활성화,
커밋·병합·푸시는 수행하지 않았다. 누적 evaluator 104회 유지.

## 1. 심의 반영 상태

| Wave 8 심의 P0 | 처리 | 증거 |
|---|---|---|
| P0-1 확장자 없는 동결 파일명 | `FROZEN_CANDIDATE_FILENAMES`에 무확장자 4개 고정, loader/provider/runner 전 경로가 `file` 값을 사용, `.pickle` 경로 제거 | `r7-evidence/r7-1gpk-loader-w9/`, 84 + 34 테스트 |
| P0-2 reference mapping SHA 의미 분리 | `reference_mapping_sha256`(REV7 digest `5ccb0142…`) 와 `reference_mapping_artifact_sha256`(JSON bytes `e7fc564e…`) 를 승인 artifact·provider·CLI·worker에서 별도 검증. artifact 생성기 `tools/r7/build_sf1a_reference_mapping_artifact.py`, 좌표 필드는 승인 후 결속 | `tests/unit/test_r7_1gpk_reference_identity_w9.py`, provider 테스트 |
| P0-3 실제 경로 bwrap 격리 | `RealCASFLoader`가 isolation=`bwrap` 강제, bwrap 불가 시 입력 읽기 전 중단, RDKit runtime/rdchem identity 자식 반환·대조 | `tests/unit/test_r7_1gpk_casf_loader.py`, Agent C 47 테스트 |
| P0-4 300초·4 GiB 자원 제한 | CLI가 부모 감독 프로세스로 OS timeout+프로세스 그룹 SIGKILL 집행, `RLIMIT_AS=4 GiB`는 감독 자식에서만 적용·soft/hard 기록(`peak_rss`와 분리). `--wall-seconds` 0<x<=300, 적용 불가 시 exit 8로 입력 전 거절 | `r7-evidence/r7-1gpk-runner-w9/`, 46 테스트 |

## 2. 에이전트별 납품

- **Agent A** — 확장자 없는 동결 파일명, 복합체 provider에서 REV7 mapping digest와
  reference-mapping artifact JSON byte SHA 분리, reference-mapping artifact 생성,
  후보 4개 사전 검증 계약. 테스트 84 passed, evidence
  `r7-evidence/r7-1gpk-loader-w9/` (11/11 PASS).
- **Agent B** — 실제 CLI 감독 프로세스 경로, supervised child, worker checkpoints
  (`progress.json`), RLIMIT_AS/peak RSS 분리 기록, timeout·memory·crash 시 partial
  ledger 보존·자동 재시도 없음. `r7-evidence/r7-1gpk-runner-w9/` (7/7 PASS).
- **Agent C** — 독립 E2E·경계·보존 테스트 47개 + Wave 8 fixture 마이그레이션 28개 =
  75 passed, audit 19/19 PASS, evidence `r7-evidence/independent-review/wave9/`
  (34/34 PASS). `.pickle`만 존재하는 synthetic 입력은 load 단계에서
  `CASF_TUPLE_INVALID`/`ABORTED`로 거절(Wave 8 중단 정책), 비어 있지 않은 output-dir는
  claim 전 `OUTPUT_DIR_NOT_EMPTY`(exit 4)로 거절.
- **MAIN** — SF-1A→SF-1B 필드 커버리지 감사(`docs/r7/R7-SF1A-SF1B-FIELD-AUDIT.md`,
  `tools/r7/audit_sf1a_sf1b_field_coverage.py`, 6 테스트), 승인 pin 번들
  (`tools/r7/freeze_sf1a_wave9_pins.py`, `approval-pins.json`, 3 테스트), 승인서
  초안 REV2(`docs/r7/R7-SF-1A-EXECUTION-APPROVAL-DRAFT.md`, PENDING/HOLD).

## 3. 통합 검증

- 전체 R7 union: `python3 -m pytest -q tests/unit/test_r7*.py` →
  **1728 passed, 1 skipped** (86.94s).
  `r7-evidence/r7-parallel-integration-w9/pytest-union-wave9.log`.
- 통합 확인 스크립트: `r7-evidence/r7-parallel-integration-w9/verify_wave9_integration.py`
  → `integration.json` `ok=true`.
- 매니페스트 검증: loader-w9 11/11, runner-w9 7/7, independent-review/wave9 34/34.
- `approval-pins.json` `complete=true`, reference-mapping artifact SHA 일치.
- 증거 정책 감사: `tools/r7/audit_r7_evidence_policy.py` →
  `r7-evidence/r7-parallel-integration-w9/evidence-policy-audit.json` `audit_ok=true`.
- 회귀 테스트 마이그레이션 1건: `tests/unit/test_r7_independent_wave8_boundaries.py`의
  resource-limit 테스트가 Wave 9 checkpoint로 늘어난 clock 호출 수에 의존해 실패 →
  고정 tick 대신 관측 가능한 loader 진행에 연동하도록 fixture만 수정(모든 assertion
  유지, `attempted=2/completed=1/failed=1/not_run=2` 및 loader 2회 호출 그대로 검증).
  이 파일은 Wave 8 independent manifest에 포함되므로 해당 번들은
  `HISTORICAL_SOURCE_DRIFT`로 분류(과거 매니페스트 재고정 없음).

## 4. 승인 전 남은 조건

1. **SF-1A → SF-1B 필드 누락** (`docs/r7/R7-SF1A-SF1B-FIELD-AUDIT.md`): SF-1A
   산출물은 `PreparedLigandRecord.molecule` / `ReceptorRecord`의 topology·pocket·
   sanitization·target 필드를 포함하지 않는다. 실제 SF-1B 실행 전 별도 보정이
   필요하다.
2. **실제 실행 승인**: SF-1A 실행 승인서는 초안 상태(`PENDING_APPROVAL / HOLD`).
   승인 후에도 `NativeScorerV1`(SF-1C), 도킹 검색(R7-1C), production 활성화는
   각각 별도 승인이다.
3. 실제 입력 분자 로드·준비, scoring, 도킹·최소화는 미승인으로 HOLD.

## 5. 다음 심의 요청

- Wave 9 산출물 검토 후 **SF-1A 실제 준비 실행**(1gpk 4 후보, `--synthetic-qa` 미사용
  경로) 승인 여부 판단.
- SF-1A→SF-1B 필드 보정을 다음 개발 단계로 승인할지 결정.
