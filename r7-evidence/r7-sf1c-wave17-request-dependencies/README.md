# Wave 17 SF-1C 요청 의존성·생성 조건 감사

이 디렉터리는 Wave 17에서 요구된 16개 request-row 의존 관계, 소프트웨어 구현과 외부 승인 의존성의 분리, 실행 계약·데이터 계약 교차 검증, Wave 14 동결 요청서 보존, 신규 요청서 생성 조건을 정리한 읽기 전용 감사 증거입니다.

## 결과 요약

- 상태: **REQUEST_GENERATION_BLOCKED** (`ready=false`, 신규 SF-1C request package 미생성)
- 16개 request-row와 35개 의존 edge를 기록했고 cycle은 없습니다.
- 소프트웨어 구현 필요 10행, 외부 authority 필요 11행, 명시적 승인 필요 16행, authorized materialization 필요 12행, 과학적 결정 필요 2행(`POCKET-AUTHORITY-001`, `LIGAND-CHARGE-001`)으로 분리했습니다.
- Agent A 데이터 계약: **8 blocker + 1 gap** (Wave 17에서 `LIGAND-REFERENCE-001`이 source-converter scope로 1건 해소, Wave 16의 9+1에서 감소). 116행 provenance matrix와 15개 finding은 유지됩니다.
- Wave 14 요청서: manifest 6/6 일치, **동결 유지 / STALE / 실행 금지**.
- 실행 계약 교차 검증: Wave14 request는 현재 production store kind·ledger binding 요구사항을 충족하지 못하며, 과거 패키지를 편집해 재사용할 수 없습니다.
- Wave 17 P0-1(production 저장소 종류 강제)은 B 구현·C 독립 QA 증거가 제출됐으나 최종 사용자 심의 전이므로 C3는 `EVIDENCE_PRESENT_FINAL_REVIEW_PENDING`으로 둡니다.
- 실제 scorer/native/CASF/docking/분자 계산 없음. 누적 evaluator 104회 유지. SF-1C 실제 채점은 `NOT_AUTHORIZED`.

## 신규 승인 요청서 생성 조건

`generation-conditions.tsv`에 8개 조건을 기록했습니다.

| 조건 | 상태 |
|---|---|
| C1 Wave14 동결·manifest 무결성 | PASS (6/6) |
| C2 Wave14 STALE/비실행 표시 | PASS |
| C3 Wave17 production store kind 보정 최종 심의 | EVIDENCE_PRESENT_FINAL_REVIEW_PENDING |
| C4 데이터 계약 116행·15 finding 분류 | PASS |
| C5 소프트웨어 구현 가능 blocker 전부 closure | UNMET (8개 blocker 잔여) |
| C6 외부 authority artifact 존재 | UNMET |
| C7 신규 SF-1C 실행 명시 승인 | UNMET (NOT_AUTHORIZED) |
| C8 신규 요청서의 live contract/pin 결속 | UNMET_NOT_GENERATED |

신규 요청서는 **C1–C7이 모두 충족된 후** 별도 versioned package로만 생성해야 하며, 생성 시 live contract 상수와 source/artifact/runtime/store pin, 요청서 digest, command, production store kind, evaluator 예산을 결속해야 합니다. 이번 Wave에서는 조건 정의만 수행했고 신규 요청서 생성기는 만들지 않았습니다. Wave 14 디렉터리는 어떤 경우에도 덮어쓰지 않습니다.

## 행동 분류

- `software_implementation_required`: 변환기·bridge·serializer 등 코드로 준비 가능한 항목. 단, finding closure는 synthetic test만으로 성립하지 않고 승인된 materialization/store 증거가 필요합니다.
- `external_authority_required`: runtime identity, scorer identity/config/backend receipt, pocket definition, charge model acceptance 등 caller/과학 authority가 필요한 항목.
- `explicit_approval_required`: SF-1C 실행 자체에 대한 명시적 승인 및 request/approval 결속.
- `authorized_materialization_required`: 승인된 SF-1C bridge/실행에서 product object를 실제로 저장해야 닫히는 항목.
- `scientific_decision_required`: 과학적 방법·정책 결정이 필요한 항목.

## 교차 검증 사실

- Agent A 최종 report SHA-256: `1266af7b566e35930135b98f2e118133b46331fbf5e00dbc89884fc930835e4b`; 8 blocker + 1 gap, A=1/B=58/C=33/D=24.
- Agent A는 full product/authority object shape를 persisted JSON에 두지 않았고, reference binding은 pinned SF1A에서 메모리로만 변환한 뒤 hash·fingerprint·facts만 기록했습니다. Wave 16 frozen data-contract test 17/17 PASS.
- 현재 공유 소스 pin: entry `1fdc461372cbbd707082e517c231e8b0866cf714504127a2641634fafabfc34c`, runner `ed3e6bfa0a8fbb1471e5d50b619231f2bcbe218a1150a50be8ccecca27435e1f`.
- Wave 17 baseline 대비 기존 파일 drift는 정확히 4개(entry, runner, `tests/unit/test_r7_wave15_data_contract.py`, `tests/unit/test_r7_wave15_execution_controls.py`)이며, 네 개 Wave5–7 테스트 파일은 baseline과 byte-identical입니다.

## 파일

- `dependency-report.json` — 전체 의존성 graph, 분류, 교차 검증, 8개 생성 조건.
- `request-dependencies.tsv` — 16행 요약.
- `generation-conditions.tsv` — 조건별 충족 여부·증거.
- `no-execution-statement.md` — 실행 없음 선언.
- `FILE-SHA.tsv` — 이 디렉터리 파일 manifest.

생성기: `tools/r7/audit_sf1c_wave17_request_dependencies.py`  
관련 테스트: `tests/unit/test_r7_wave17_request_dependencies.py` (4 passed)
