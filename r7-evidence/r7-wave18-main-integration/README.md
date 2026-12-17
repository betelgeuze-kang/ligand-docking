# Wave 18 통합 개발 및 증거 감사

이 디렉터리는 Wave 18의 MAIN 통합 결과입니다. 범위는 잔여 실행 통제 P0(production factory 저장소 검사 예외) 종결, 요청서 생성 순환 의존성 제거, 데이터 계약 잔여 항목 분류 검증, 전체 R7 회귀입니다.

## 1. 결과 요약

- **잔여 실행 통제 P0 구현 완료(최종 심의 대기)**: production factory를 명시적으로 주입해도 production binding store를 강제하고 synthetic store는 승인 검증·claim·공장 호출 전에 거절합니다. `is_production_seam=True`만으로는 synthetic 예외가 부여되지 않으며, 명시적 test-double harness와 production factory는 marker로 분리되고 혼합 시 `MOCK_REAL_MIXING`으로 닫힙니다.
- **독립 QA**: Agent C의 Wave18 QA 11건과 21파일 통합 통제 실행 **278 passed / 0 failed**가 통과했고, 초기 13건 반례(production-seam용 synthetic ledger 12건 + Wave15 stale pin 1건)는 MAIN 호환성 보정 후 모두 해소되었습니다.
- **P1 fixture 감사**: `tests/unit/conftest.py`의 autouse fixture 범위는 역사적 4개 파일로 유지했습니다. 12개 Wave16/17 production 경로 테스트와 4개 Wave6 provenance 테스트는 개별 로컬 production-classified ledger fixture로 이전했습니다. 기존 4개 파일의 106건은 해당 fixture가 적용된 환경에서 통과합니다(무변경 환경과 동일 조건으로 해석하지 않음).
- **요청서 생성 순환 의존성 제거**: lifecycle 도구가 생성 조건 G1~G6(C1~C6)과 승인 단계 A1~A5를 분리했습니다. 현재 상태는 `DRAFT_BLOCKED`이며 미충족 G3(최종 심의 대기), G5(software blocker 8개), G6(runtime/authority 입력)입니다. 신규 요청서는 생성되지 않았고 Wave14 요청서는 동결·STALE·비실행 상태를 유지합니다.
- **제품 데이터 계약**: Agent A가 8 blocker + 1 gap을 유지하고 116행을 `SOURCE_CONVERTER_VERIFIED` 58 / `RUNTIME_REQUIRED` 33 / `AUTHORITY_REQUIRED` 21 / `SCIENTIFIC_REQUIRED` 4로 분류했습니다. Wave18 신규 closure나 제품/권위 객체 저장은 없습니다. Agent C가 독립 도구로 36/36 검증했습니다.
- **전체 R7 회귀**: `2126 passed, 1 skipped, 2 warnings in 137.75s`, exit 0. 로그 SHA-256은 `c7587d4fb4b8d08439f54a2e1c0e6d5495cd1e48862592e2a25a3e2b14a37b12`입니다.
- **실행 없음**: 실제 scorer, native extension, worker, CASF, docking, RDKit, 분자 계산을 수행하지 않았습니다. 누적 evaluator는 104회 유지입니다.

## 2. 실행 통제 변경

- 대상 소스: `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` (SHA-256 `85eca59c04c7b130c2dd4d925d572f8c7fedb455df86067734be863d7ec34e9d`). 기본 production 경로와 주입 production factory 경로 모두 `production_mode=True`, `strict_production_binding=True`입니다.
- 승인 생성·검증·ledger claim이 동일한 production store kind 정책을 적용합니다. synthetic store는 side effect 없이 `APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED` 등으로 거절됩니다. store identity 변조는 claim 전에 거절됩니다.
- `external_real_scorer_adapter.py`의 product/test-double factory 생성자는 변경하지 않았습니다(불변 SHA-256 `9c9fa62cd0dcae113a3a4ef7c4fff717c2943ef7072ba1d82d1013d94dfb98e9`).
- 회귀 대리지표가 아니라 실제 제품 factory 생성기(`build_production_scorer_factory`)를 사용하는 무호출 거절 테스트를 Agent B 8건, Agent C 11건에 포함했습니다.

## 3. 테스트 요약

| 실행 | 결과 |
|---|---|
| 전체 R7 회귀 | **2126 passed / 1 skipped / 2 warnings** |
| Agent A Wave18 data-contract | 9 passed |
| Agent B Wave18 ledger-binding | 8 passed |
| Agent C Wave18 independent QA | 11 passed |
| MAIN lifecycle 계약 | 7 passed |
| Wave6 provenance (로컬 production fixture) | 4 passed |
| Agent C 21파일 통합 통제 | 278 passed |
| 역사적 4파일 fixture 환경 | 106 passed |

## 4. 요청서 lifecycle

- 도구: `tools/r7/sf1c_request_lifecycle.py`; 문서: `docs/r7/R7-SF1C-REQUEST-LIFECYCLE-WAVE18.md`.
- 상태 전이: `DRAFT_BLOCKED` (`G1~G6` 미충족), `READY_FOR_APPROVAL`(생성조건 + 요청서 생성), `APPROVED`(A1~A5 및 사용자 명시 승인), `CONSUMED`, `COMPLETED/REVIEW_REQUIRED`.
- 생성 조건: G1 Wave14 동결 무결성 PASS, G2 STALE/비실행 PASS, G3 최종 심의 대기, G4 데이터 분류 PASS, G5 software blocker 8개 UNMET, G6 authority/runtime 입력 UNMET.
- 승인 조건 A1~A5는 요청서가 없어 `NOT_EVALUATED_NO_REQUEST`입니다. 생성 단계는 사용자 실행 승인을 요구하지 않으며, 실행 승인 전에 요청서·정적 preflight·독립 심의가 먼저 완성됩니다.
- Wave14 요청서 manifest 6/6 일치는 유지했고 어떤 파일도 재핀·수정하지 않았습니다. 신규 SF-1C 요청서는 미생성입니다.

## 5. 데이터 계약

- Agent A 최종 보고서 SHA-256 `28a0a1b12c49128d724a6b6c466749ca6fddb8dc68919576d0bd108eba92a1c6`; manifest `703b7a036d6caf7c83bfe3f39b0bcb0e6e8c0ef021a563bf9ac68b97c2405608`.
- 15 findings 중 9 open(8 blocker + 1 gap), 6 closed. `LIGAND-REFERENCE-001`은 Wave17의 source-converter 범위 종결을 유지했습니다.
- Agent C 독립 검증: 36/36 checks, 15 findings = 9 open + 6 closed, 116행 분류 58/33/21/4, 제품/권위 객체 형태 0, 보고서 self-scan 277 노드/hit 0, Wave16 scanner clean. 참조 결합 facts는 RDKit·분자 실행 없이 pinned SF1A/SF1B 증거와 대조했습니다.

## 6. 증거 무결성

| check | 결과 |
|---|---|
| Wave18 baseline 503 entries | 5개 의도된 drift, 498/503 일치 |
| Agent A manifest | 10/10 PASS (`703b7a03…`) |
| Agent B manifest | 7/7 PASS (`6a3a02e2…`) |
| Agent C manifest | 17/17 PASS (`279246ba…`) |
| Wave18 lifecycle manifest | 7/7 PASS (`99bb1ef2…`) |
| Wave14 요청서 manifest | 6/6 유지 |
| Wave15~17 역사 증거 | 수정·재핀 없음; C 분석 18 manifests/1581 entries, 88/88 evidence 보존, 39 historical drift entries |

Wave18 baseline은 `r7-evidence/r7-wave18-baseline/FILE-SHA.tsv` (503 entries, SHA-256 `8cda0e599099ec907c472508cae301c64d71a1cab640b5694776841cd7910600`)입니다. baseline drift 5개는 `external_real_scorer_entry.py`, `test_r7_sf_wave6_provenance.py`, `test_r7_wave15_data_contract.py`, `test_r7_wave16_independent_qa.py`, `test_r7_wave17_independent_qa.py`이며 모두 명시된 Wave18 호환성 변경입니다. 과거 증거 디렉터리는 재핀하지 않았습니다.

## 7. 변경 범위

기존 baseline 파일 변경 5개:

1. `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` — production factory 경로 production-store 강제, test-double 계약 분리
2. `tests/unit/test_r7_sf_wave6_provenance.py` — provenance 테스트 로컬 production ledger fixture
3. `tests/unit/test_r7_wave15_data_contract.py` — Wave18 declared drift pin 갱신
4. `tests/unit/test_r7_wave16_independent_qa.py` — production-classified ledger로 테스트 fixture 이전
5. `tests/unit/test_r7_wave17_independent_qa.py` — production-classified ledger로 테스트 fixture 이전

신규 소스/도구/테스트/문서 8개와 Wave18 A/B/C/lifecycle/통합 증거 디렉터리가 추가되었습니다. 상세 소스 변경은 `changed-files.tsv`, 디렉터리 manifest는 각 `FILE-SHA.tsv`에 있습니다.

## 8. 판정

| Gate | 상태 |
|---|---|
| Wave 18 통합 개발·증거 | 제출 완료 (독립 심의 대기) |
| 잔여 P0 production factory 예외 | 구현·독립 QA 완료, 최종 심의 대기 |
| P0-2/P0-3 | PASS 유지 |
| 요청서 생성 순환 의존성 | 수정 완료 (`DRAFT_BLOCKED`, 신규 요청서 미생성) |
| 데이터 계약 | 8 blocker + 1 gap 잔여 |
| SF-1C 실제 채점 | **NOT_AUTHORIZED** |
| SF-1B 추가 재진입 | **PROHIBITED** |
| R7-1C / R8 / Production | **HOLD** |
| 누적 evaluator | **104** |

Wave 18의 핵심 완료 지표는 통제 예외 경로 종결과 요청서 생성 절차 정상화이며, 실제 채점이나 제품 성능 입증이 아닙니다.
