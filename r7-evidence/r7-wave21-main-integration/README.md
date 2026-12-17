# Wave 21 MAIN integration evidence

작성 시각(UTC): 2026-12-16T08:26:54+00:00

## 범위

Wave 21의 요청서 생성/lifecycle(G1~G5 유지, G6 분리), 사전 승인(pre-approval) 외부 증거 계약, runtime closure 단계 계약, 독립 QA, R7 회귀를 통합한 증거입니다. 정적 분석과 synthetic 검증만 수행했으며 실제 SF-1C 채점·native/worker/CASF/docking/분자 계산은 없습니다. 누적 evaluator 호출은 **104회** 그대로입니다.

## 1. 승인 의존성 최종 상태

- 실제 저장소 lifecycle report: `DRAFT_BLOCKED`, G6 미충족 (`MISSING_REAL_EXTERNAL_EVIDENCE`, `MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE`).
- 생성 조건 G1~G5 충족. SF-1C 실행 승인 없이 요청서를 READY_FOR_APPROVAL까지 생성할 수 있고, APPROVED는 명시적 승인 evidence 없이는 진입하지 않습니다.
- 사전 승인 증거 범위: 7 findings / 12 evidence records + runtime pre-approval 13 components (historical 9 items preserved).
- 사후/요청 단계 항목: 2 findings (`WORKER-REQUEST-001`, `PRODUCT-INTEGRATION-001`) 및 runtime 9 components → DEFERRED_TO_*로 보존하며 PASS로 계산하지 않습니다.
- 실제 승인 문서, 실제 외부 증거 manifest, 실제 실행은 생성되지 않았습니다.

## 2. 최종 회귀

- 명령: `python3 -m pytest tests/unit/test_r7*.py tests/integration/test_r7*.py -q --tb=short`
- 결과: **2547 passed, 1 skipped, 2 warnings** in 148.57s, exit code `0`.
- 로그: `pytest-union.log` (SHA-256 `e7af54604a8a246b8afa21498af9945689251363d344b3f876a25d385420a5eb`).
- 개별: Agent A 15, Agent B 47, MAIN 10, Agent C independent 10 (합계 82); Wave 19/20 339; Wave 19–21 combined 421.
- 참고: 잘못된 `pytest tests/unit` 전체 실행(비-R7 테스트 포함)은 중지했으며 Wave 21 결과로 사용하지 않습니다.

## 3. Baseline 및 불변성

- Wave 21 baseline: 511개 항목 전부 일치, SHA-256 `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`.
- Wave 14–19 snapshot: 43 dirs / 275 files / 6,091,662 bytes, digest `d9209c0c120a2ed0558beb565b2ea393339e3c06a17ded5bbaa1594f225b28e1`, 경고 없음 (Agent C snapshot).
- 기존 Wave 14–20 증거 재핀/수정 없음. 누적 evaluator 104회 유지, 실제 실행 없음.

## 4. Wave 21에서 닫은 독립 QA 결함

- **W21C-DEF-001** (Agent B 수정, `654c234a3da1…`): 누락/문자열 변환 `wave`를 `met=true`로 수용하던 문제 → `wave`는 정수 21만 허용.
- **W21C-DEF-002** (MAIN 수정, `ac21777a7c1c…`): 유효 요청서를 역사적 Wave 19 증거 디렉터리로 이동해도 수용하던 문제 → 역사적 Wave 14–20 디렉터리 내 출력 거절.
- Agent C 최종: 10 passed (초기 2 failed / 8 passed), 10개 defect 모두 재현·수정 검증.

## 5. 주요 산출물 SHA-256

| 항목 | 경로 | SHA-256 |
|---|---|---|
| MAIN lifecycle 도구 | `tools/r7/sf1c_wave21_request_lifecycle.py` | `ac21777a7c1c148a903f17384d44ec22c2b89db06ab352e1e95dc9c26edfb580` |
| Agent A 계약 모듈 | `tools/r7/sf1c_wave21_evidence_stage_contract.py` | `92706653c263de7d0a49d2e63e832b2eb54f95298fc39b29855d886f8ff8a499` |
| Agent B 계약 모듈 | `tools/r7/sf1c_wave21_runtime_stage_contract.py` | `654c234a3da1c474a12e86bb0f7f0e2d98b1569e553039627f2e2a6711eb1822` |
| MAIN test | `tests/unit/test_r7_wave21_request_lifecycle.py` | `3e8506bdc686a2f6e2a0aa860ee3c8e735e095d8feacfa3a389fecf5f98dd21e` |
| Agent A test | `tests/unit/test_r7_wave21_evidence_stage_contract.py` | `3a6a2fde13dc7a8d852b858163c953243ffe2a7f4f00003df743c942495a7358` |
| Agent B test | `tests/unit/test_r7_wave21_runtime_stage_contract.py` | `0c90166d95b290e2b62aa1bd20564e827b74d3d14f963025fb3391ac1b7e7da4` |
| Agent C test | `tests/unit/test_r7_wave21_independent_qa.py` | `2cc02f79997c41742ee807fb9c9188328114d77e4c4506595e882db7997f893f` |
| 문서 | `docs/r7/R7-SF1C-REQUEST-LIFECYCLE-WAVE21.md` | `c7235f267922da33716293850a7b73f716a165e1440c47b3a8d9376338e6a643` |

## 6. 매니페스트

| 범위 | 경로 | 항목 | SHA-256 |
|---|---|---|---|
| baseline | `r7-evidence/r7-wave21-baseline/FILE-SHA.tsv` | 511 | `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd` |
| Agent A | `r7-evidence/r7-wave21-agent-a-evidence-stages/FILE-SHA.tsv` | 9 | `960a51b88fc0061a60160fb4327630354cb2fa66663087ae47c8374b15e90972` |
| Agent B | `r7-evidence/r7-wave21-agent-b-runtime-stages/FILE-SHA.tsv` | 7 | `87872822549f0990ff7e3215fc294fed75dde4b90cf8b9fb8fbb3c708624e452` |
| Agent C | `r7-evidence/r7-wave21-agent-c-approval-dependency-qa/FILE-SHA.tsv` | 14 | `befa23194852bceed5c296cd755fff937cf1d2b43a0690278d8e89c19b5eb25e` |
| lifecycle | `r7-evidence/r7-sf1c-wave21-request-lifecycle/FILE-SHA.tsv` | 9 | `850866c0c281399ad8566a8d8a8201173715479fe6c7cabe37e11087fe34f05b` |
| MAIN integration | `r7-evidence/r7-wave21-main-integration/FILE-SHA.tsv` | 6 | (자기 제외, 별도 확인) |

## 7. 파일

- `verification-report.json` — 전체 검증 JSON
- `changed-files.tsv` — 13개 신규 고정 경로 및 SHA
- `evidence-manifest-check.tsv` — baseline + 각 evidence manifest 재해시 결과
- `pytest-union.log` — 최종 R7 회귀 로그
- `no-execution-statement.md` — 무실행/무권한 주장
- `README.md` — 본 문서
- `FILE-SHA.tsv` — 위 통합 파일 6개 manifest (자기 제외)

## 8. 한계

실제 승인 발급 주체/권한과 과학적 유효성은 검증하지 않았습니다. 실제 SF-1C 채점, SF-1B 추가 재진입, R7-1C/R8/Production은 각각 NOT_AUTHORIZED / PROHIBITED / HOLD이며 누적 evaluator는 104회입니다.
