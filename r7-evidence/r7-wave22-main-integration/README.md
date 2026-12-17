# Wave 22 MAIN integration evidence

작성 시각(UTC): 2026-12-16T09:16:46+00:00

## 범위

Wave 22의 worker request 생성 시점 정렬, Agent A 외부 evidence ↔ Agent B runtime component 교차 대응, 독립 QA, Wave 22 lifecycle, 전체 R7 회귀를 통합한 증거입니다. 정적 분석과 synthetic 검증만 수행했으며 실제 SF-1C 채점·native/worker/CASF/docking/분자 계산은 없습니다. 누적 evaluator 호출은 **104회** 그대로입니다.

## 1. Worker request 단계 계약 정렬

| 계약 | 값 |
|---|---|
| `WORKER_REQUEST_MATERIALIZATION` phase | `REQUEST_GENERATION` |
| `required_for_pre_approval` | `false` |
| `used_as_pre_approval_gate` | `false` |
| `WORKER_REQUEST_SCOPE_PRE_APPROVAL` | `PRE_APPROVAL` (schema/input-scope review only) |
| `WORKER_RUNTIME_IDENTITY_REVIEW` | `PRE_APPROVAL` |
| Worker request 승인 결속 | `POST_REQUEST_APPROVAL` (deferred) |

- A: `WORKER-REQUEST-001::RUNTIME_REQUIRED` = `REQUEST_GENERATION`, `AUTHORITY_REQUIRED` = `POST_REQUEST_APPROVAL`.
- B: historical 9 items preserved; 22 components = **12 pre-approval required + 10 deferred**. Phase `REQUEST_GENERATION`로 이동한 `WORKER_REQUEST_MATERIALIZATION`은 요청 본문 생성 단계이며 실행 권한이 아닙니다.
- MAIN: lifecycle phase boundary 및 worker spec이 B 상수와 일치.
- A의 엄격 cross-stage mapping: direct pair 6 (evidence 3, component 6), direct stage conflict **0**, mapping conflict **0**; 직접 대응 없는 항목은 `no_direct_component`/`related`로 기록(closure/PASS로 계산 안 함).

## 2. 현재 lifecycle 상태

- 실제 저장소 report: **`DRAFT_BLOCKED`**.
- G6: **blocked** — `MISSING_REAL_EXTERNAL_EVIDENCE`, `MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE`.
- 사전 승인 요구: 외부 evidence **7 findings / 12 records**, runtime **12 pre-approval components (historical 9 items)**.
- 사후/요청 단계: deferred finding 2 (`WORKER-REQUEST-001`, `PRODUCT-INTEGRATION-001`), deferred runtime component 10.
- 요청서 생성: `IMPLEMENTED_BLOCKED_BY_GENERATION_CONDITIONS`; request package/approval/execution 없음.
- 승인 및 실행 gate: `NOT_AUTHORIZED`; 누적 evaluator 104.

## 3. Baseline 및 불변성

- Wave 22 baseline: **511/511** 일치, SHA-256 `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`.
- Wave 14–21 + baseline snapshot: **49 dirs / 321 files / 6,656,077 bytes**, digest `56ebff732f9a1dafb5049818b21116ea35781b5d5aa3a1f715d071360d8232f1`.
- Wave 21 기존 snapshot 일치: `d9209c0c120a2ed0558beb565b2ea393339e3c06a17ded5bbaa1594f225b28e1`.
- Wave 14–21 기존 source/test/evidence 재핀·수정 없음.

## 4. 회귀 및 테스트

- 명령: `python3 -m pytest tests/unit/test_r7*.py tests/integration/test_r7*.py -q --tb=short`
- 결과: **2617 passed, 1 skipped, 2 warnings** in 151.91s, exit code `0`.
- 로그: `pytest-union.log` (SHA-256 `090979f9cfc0aa096f21344a17325d20f9f967cf75110c2eed75f4f9c32b72b0`).
- Wave 22 targeted: Agent B 48, MAIN 11, Agent C 11 = **70 passed**; Agent A mapping script **16/16 checks**; Wave 21 A stage-contract regression 15 passed.
- Agent C: 최초 Phase 1 읽기 전용 감사 + Phase 2 독립 테스트 11 passed.

## 5. 주요 산출물

| 항목 | 경로 | SHA-256 |
|---|---|---|
| MAIN lifecycle tool | `tools/r7/sf1c_wave22_request_lifecycle.py` | `03593a7513d9a49b22efdf9756b560c0d5178bc99edfb17ec461c4852250ea6d` |
| Agent A mapping tool | `tools/r7/sf1c_wave22_evidence_runtime_mapping.py` | `d57ebba1c11fa1484239129e438d1d89e72adaa05d2b8069e49d0677afbabdea` |
| Agent B runtime tool | `tools/r7/sf1c_wave22_runtime_stage_contract.py` | `032935d2c21e2c090ecd084f57243edc399d9f37c0b831a45ca474b7b4484f8f` |
| MAIN test | `tests/unit/test_r7_wave22_request_lifecycle.py` | `9073f0658f5c21852c591ab7dbde569e1952351ba88f48be8ce48e6e11820ca2` |
| Agent B test | `tests/unit/test_r7_wave22_runtime_stage_contract.py` | `064e03173c0404a9cf6f0db63ed4a8939b2e0ae0e0cfa8b092a7809fd3e83abf` |
| Agent C test | `tests/unit/test_r7_wave22_cross_stage_qa.py` | `0f336c7f9942c72c024772a96d06de5757f53423759f0e7eb78cd8645e4cbf4c` |
| Doc | `docs/r7/R7-SF1C-REQUEST-LIFECYCLE-WAVE22.md` | `2507ed9ef6d90976509aa4829b9d6e4a1b2f33bf89f2f05732062adfb4cd6bc3` |
| Agent A manifest | `r7-evidence/r7-wave22-agent-a-stage-mapping/FILE-SHA.tsv` | `82accc45e6bdf14917bdd5fb4c08f952b021e72058c91800e16f183e0aadcac8` |
| Agent B manifest | `r7-evidence/r7-wave22-agent-b-runtime-stage-correction/FILE-SHA.tsv` | `e9966faf080c1ec32490cc80b5a118eac4b5386555e94192b7e890847a5f56cc` |
| Agent C manifest | `r7-evidence/r7-wave22-agent-c-cross-stage-qa/FILE-SHA.tsv` | `5cd99751dae1766e50ca57ad78efb135cfeeaccf25f832bc29b4a7ec33e7fdc7` |
| Lifecycle manifest | `r7-evidence/r7-sf1c-wave22-request-lifecycle/FILE-SHA.tsv` | `a58c75c190f7b9e394e95a1782e53115e32001bfae79b8ac4a327f6b3f5d502b` |

## 6. Gate

| Gate | 판정 |
|---|---|
| Wave 21 최종 심의 | `ACCEPTED_WITH_REQUIRED_CORRECTION` |
| Worker request 단계 정렬 | `IMPLEMENTED_PENDING_INDEPENDENT_REVIEW` |
| Wave 22 request lifecycle | `DRAFT_BLOCKED` |
| G6 external evidence | `BLOCKED_EXTERNAL_EVIDENCE_NOT_VALID` |
| Wave 22 source/synthetic | `IMPLEMENTED_PENDING_INDEPENDENT_REVIEW` |
| SF-1C 실제 채점 | `NOT_AUTHORIZED` |
| SF-1B 추가 재진입 | `PROHIBITED` |
| R7-1C / R8 / Production | `HOLD` |
| 누적 evaluator | 104 |

## 7. 한계

- Static/synthetic only. 실제 승인·외부 증거·runtime 검증은 수행되지 않았습니다.
- HASH_VERIFIED/SEMANTIC_VERIFIED는 AUTHORITY_VERIFIED 또는 SCIENTIFICALLY_VALIDATED가 아닙니다.
- 실제 제품 scorer 성능, 다중 표적 성능, 경쟁력, Production 적격성은 미확정입니다.
