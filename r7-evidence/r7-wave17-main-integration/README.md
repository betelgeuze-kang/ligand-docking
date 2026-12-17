# Wave 17 통합 개발 및 증거 감사

이 디렉터리는 Wave 17의 MAIN 통합 결과를 고정한 증거입니다. 범위는 실행 통제 잔여 P0-1 보정 통합, 제품 데이터 계약 잔여 항목 정리, 독립 QA, 요청서 의존성·생성 조건 감사, 전체 R7 회귀입니다.

## 1. 결과 요약

- **Wave 17 P0-1 보정 완료(최종 심의 대기)**: 실제 실행 모드(`scorer_factory is None`)는 `production` binding store를 강제하고, `synthetic` store는 claim 전에 거절합니다. 승인서에 `approval_binding_store_kind`가 결속되고 store metadata·ledger root·durable binding이 함께 검증됩니다. Agent B의 7개 회귀 테스트와 Agent C의 14개 P0-1 독립 테스트가 통과했습니다.
- **P0-2/P0-3 회귀 유지**: 결과 검증 후 게시, 부분 종료 counter snapshot·미확인 상태 보존이 유지됩니다. Agent C 3개(P0-2) + 4개(P0-3) 테스트 PASS.
- **제품 데이터 계약**: Agent A가 `LIGAND-REFERENCE-001`을 source-converter 범위에서 1건 해소했습니다. 남은 항목은 **8 blocker + 1 gap**이며, 116행 provenance matrix·15 findings·분류(A=1/B=58/C=33/D=24)를 유지했습니다. 승인되지 않은 권위값·과학적 값을 생성하지 않았습니다.
- **요청서 의존성**: 16개 request row, 35개 edge, cycle 0. 소프트웨어 구현 필요 10, 외부 authority 11, 명시적 승인 16, authorized materialization 12, 과학적 결정 2로 분리했습니다. 신규 SF-1C 요청서는 **미생성**, 상태는 `REQUEST_GENERATION_BLOCKED`입니다. Wave 14 요청서는 manifest 6/6 일치로 동결·STALE·비실행 상태를 유지합니다.
- **전체 R7 회귀**: `2091 passed, 1 skipped, 2 warnings in 135.53s`, exit 0. 로그 SHA-256은 `69a912ef1c0e0c87a6bcda5c8fa9b68e77041b6c7cf654da7e6d672bd279ed96`입니다.
- **실행 없음**: 실제 scorer, native extension, worker, CASF, docking, 분자 계산을 수행하지 않았습니다. 누적 evaluator는 **104회**로 변하지 않았습니다.

## 2. 통합으로 해결한 호환성

- Agent B 보고서에는 MAIN 통합 전 기준의 과거 Wave5–7 테스트 39건 실패가 이력으로 남아 있습니다. 원인은 default production 경계에서 `tmp_path` synthetic ledger를 사용하던 오래된 테스트 setup이었습니다.
- MAIN은 기존 테스트 본문을 수정하지 않고 `tests/unit/conftest.py`에서 `tmp_path` ledger를 production binding store로 분류하는 fallback을 제공했습니다. 4개 과거 테스트 파일은 baseline과 byte-identical입니다(106 passed).
- Wave 15 data-contract 테스트의 선언된 Wave 17 drift를 명시적으로 갱신해 `test_r7_wave15_data_contract.py` 15개가 통과하도록 했습니다. 테스트 약화·skip/xfail은 없습니다.
- Agent B의 원 증거는 재작성하지 않았습니다. 최종 현재 상태는 Agent C 독립 QA(106 + 21 + 이전 83/85 등)와 MAIN full regression으로 검증합니다.

## 3. 테스트 요약

| 실행 | 결과 |
|---|---|
| C 독립 QA 21개 (`test_r7_wave17_independent_qa.py`) | 21 passed |
| B ledger/binding 7개 (`test_r7_wave17_ledger_binding.py`) | 7 passed |
| A+Wave16 data-contract (9+17) | 26 passed |
| C 조합 18개 파일 | 265 passed |
| 과거 Wave5–7 4개 파일 | 106 passed |
| 의존성 도구 테스트 | 4 passed |
| **전체 R7 회귀** | **2091 passed / 1 skipped / 2 warnings** |

## 4. 요청서 생성 조건

`r7-evidence/r7-sf1c-wave17-request-dependencies/generation-conditions.tsv` 기준:

- PASS: C1 Wave14 동결 무결성(6/6), C2 STALE/비실행 표시, C4 데이터 계약 분류 완료
- `EVIDENCE_PRESENT_FINAL_REVIEW_PENDING`: C3 Wave17 production store kind 보정 최종 심의
- UNMET: C5 소프트웨어 blocker closure(8개 잔여), C6 외부 authority artifact, C7 신규 SF-1C 실행 승인, C8 신규 request generator(미생성)

따라서 이번 Wave에서는 요청서 생성기를 만들지 않았고, Wave 14 디렉터리를 어떤 방식으로도 편집하지 않았습니다. 신규 요청서는 C1–C7 충족 후 별도 versioned package로만 생성해야 합니다.

## 5. 증거 무결성

- Wave17 baseline: 495 entries, SHA-256 `2f7dfb6f5c0b56cc036c5cfd2c6d96bb73f82c81c2f5a79950e33900f87f56ad`; 현재 기존 파일 중 4개만 의도된 drift(entry, runner, Wave15 data-contract test, Wave15 execution-controls test)이며 491/495 일치.
- Agent A manifest 10/10, Agent B manifest 7/7, Agent C manifest 24/24, 요청 의존성 manifest 5/5 일치.
- 과거 증거 파일은 수정하지 않았습니다. Wave14 25/25 유지. Wave15는 28/35 일치(7행→4개 shared source 파일)이며 과거 정책에 따라 `HISTORICAL_SOURCE_DRIFT`로 분류하고 재핀하지 않았습니다. Wave16 증거도 파일 보존 상태이며 현재 소스 pin drift는 과거 증거 손상이 아닙니다.
- `FILE-SHA.tsv`가 이 디렉터리의 최종 manifest입니다.

## 6. 변경 범위

baseline 대비 기존 파일 변경 4개:

1. `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` — P0-1/P0-2/P0-3 실행 경계
2. `betelgeuze_engine_v2/docking/external_scoring_runner.py` — production bound store / durable binding
3. `tests/unit/test_r7_wave15_data_contract.py` — Wave17 declared drift 갱신
4. `tests/unit/test_r7_wave15_execution_controls.py` — P0-7 테스트를 ledger-bound 승인으로 정합

신규 파일 8개(소스/도구/문서/테스트): `tests/unit/conftest.py`, Wave17 A/B/C/의존성 테스트 4개, 도구 2개, `docs/r7/R7-SF1C-DATA-CONTRACT-WAVE17.md`. 상세는 `changed-files.tsv`.

## 7. 판정

| Gate | 상태 |
|---|---|
| Wave 17 통합 개발·증거 | 제출 완료 (다음 심의 대기) |
| P0-1 production store kind | 구현·독립 QA 완료, 최종 심의 대기 |
| P0-2/P0-3 | PASS 유지 |
| 데이터 계약 | 8 blocker + 1 gap 잔여 |
| SF-1C 실제 채점 | **NOT_AUTHORIZED** |
| SF-1C 신규 요청서 | 미생성 / `REQUEST_GENERATION_BLOCKED` |
| SF-1B 추가 재진입 | **PROHIBITED** |
| R7-1C/R8/Production | **HOLD** |
| 누적 evaluator | **104** |

Wave 17의 성공 기준은 테스트 수 자체가 아니라 잔여 P0 종결과 데이터 계약 blocker 감소입니다. 실제 채점은 승인 경계 유지가 확인된 뒤 별도로 결정해야 합니다.
