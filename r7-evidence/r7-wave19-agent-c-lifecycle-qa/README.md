# Wave 19 Agent C — Lifecycle Independent QA (Phase 1 + Phase 2 final rerun)

## 상태

- **Phase 1 완료**: Wave18 request lifecycle 소스·테스트·문서와 Wave14–18 증거를 읽기 전용으로 검사하고, 기존 도구에 대한 합성 반례 C1–C8을 `initial-counterexamples.md`에 기록했다.
- **Phase 2 초기 테스트 작성/실행 완료**: 신규 `tests/unit/test_r7_wave19_lifecycle_independent_qa.py`의 독립 테스트 15개를 작성·실행했다.
- **MAIN 수정 후 최종 재실행 완료**: MAIN이 초기 반례 4개를 수정한 뒤(수정 도구 `tools/r7/sf1c_wave19_request_lifecycle.py`, sha256 `646cf362de9d0dfecbd775354868896bce9840588ec1cbd4f000697457ad3934`, 106,115 bytes), 다음 결과를 얻었다.
  - 독립 QA 테스트: **15 passed in 2.69s** (exit 0)
  - MAIN lifecycle suite + 독립 QA: **36 passed in 3.17s** (exit 0)
  - 이전 실패 4개는 모두 통과로 전환됐고, 초기 실패 증거는 `initial-independent-test-run.log`에 보존했다.
- **소유권 준수**: 수정·생성한 파일은 `tests/unit/test_r7_wave19_lifecycle_independent_qa.py`(초기 작성 후 변경 없음)와 `r7-evidence/r7-wave19-agent-c-lifecycle-qa/` 내부 파일뿐이다. 공유 소스/테스트/도구와 Wave14–18 증거는 수정하지 않았다.
- **실행 없음**: 실제 scorer, native extension, worker, CASF, docking, 분자/RDKit 계산, 실제 승인/ledger/factory/monitor는 수행하지 않았다. 테스트는 `tmp_path` 합성 픽스처만 사용했다. 누적 evaluator 호출 수는 104회 그대로다.

## 기준 스냅샷 및 무결성

- Phase 1 역사 증거 스냅샷: `r7-evidence/*` 중 `wave14`..`wave18` 디렉터리 30개 / 파일 178개 / 5,145,194 bytes.
- 전체 manifest SHA-256: `44214f366e51f4b205fb880ce70102e66d24b13317beeb838b152e562a8fad37`.
- 최종 수정 후에도 아래 명령으로 30개 디렉터리/178개 파일이 Phase 1 스냅샷과 동일함을 확인했다(출력 원문: `historical-snapshot-check.txt`).
  ```bash
  python3 r7-evidence/r7-wave19-agent-c-lifecycle-qa/snapshot_wave14_18_evidence.py --check
  ```
  결과: `{"directories": 30, "files": 178, "ok": true, "overall_manifest_sha256": "44214f366e51f4b205fb880ce70102e66d24b13317beeb838b152e562a8fad37", "expected_overall_manifest_sha256": "44214f366e51f4b205fb880ce70102e66d24b13317beeb838b152e562a8fad37"}`
- 현재 소스/테스트/참조 증거 관찰 해시는 `source-snapshot.tsv`에 기록했다(최종 도구 해시 포함).

## Phase 2 최종 실행 결과

- 테스트 파일: `tests/unit/test_r7_wave19_lifecycle_independent_qa.py` (15 tests, synthetic/static only)
  - sha256 `91a4c10ae7ec63df1ff2437e0e7fab3572fe7bc48544ba50b051717870eb9706` (26,846 bytes; 초기 작성 후 미변경)
- 최종 대상 Wave19 도구: `tools/r7/sf1c_wave19_request_lifecycle.py`
  - sha256 `646cf362de9d0dfecbd775354868896bce9840588ec1cbd4f000697457ad3934` (106,115 bytes)
- 실행 명령:
  ```bash
  python3 -m pytest tests/unit/test_r7_wave19_lifecycle_independent_qa.py -q
  python3 -m pytest tests/unit/test_r7_wave19_request_lifecycle.py tests/unit/test_r7_wave19_lifecycle_independent_qa.py -q
  ```
- 최종 로그: `test-run.log` (15 passed; 36 passed; exit 0 둘 다 기록).
- 초기 이력:
  - 작성 직후 첫 실행: `12 failed, 3 passed` — 대부분 하네스 가정 오류(없는 report 키, manifest 파일 수, 예외 클래스, 정렬 순서, tuple 위치). 원문 `initial-test-run.log`.
  - 하네스 수정 후: `4 failed, 11 passed` — 제품 반례 4개. 원문 `initial-independent-test-run.log`.
  - MAIN 수정 후 최종: `15 passed`, 합계 `36 passed`. 현재 `test-run.log`.

### 초기 실행에서 발견된 반례 4개 (최종 수정에서 해소됨)

초기 도구 `396e21926319f11253931f021d68f713b8a2b062f9047d038033505972d172df`에서 확인한 fail-open 반례다. 재현 방식은 합성 픽스처에서 `generate_request_package(synthetic_fixture=True)`로 생성한 `request-package.json`을 변조하고 `FILE-SHA.tsv`를 재서명한 뒤 `build_lifecycle_report(..., request_package_dir=package_dir)`가 예외 없이 수용하는지 확인하는 것이었다. 수정 도구 `646cf362...`에서는 네 테스트 모두 케이스를 거절해 PASS로 전환됐다.

1. **W19-P2-1 — generation condition ID 완전성/유일성/알려진 ID 미검증 (초기 FAIL → 최종 PASS)**
   - 테스트: `test_generation_condition_ids_must_be_complete_unique_and_known`
   - 초기 수용 변조: `generation_conditions[1].id`를 `generation_conditions[0].id`와 동일하게(중복), `generation_conditions[2].id="G9_UNKNOWN_CONDITION"`(미지원), `generation_conditions[3]`에서 `id` 키 삭제(누락). 초기 report는 `READY_FOR_APPROVAL`.
   - 기대: 정확한 G1–G6 ID 집합, 중복/누락/미지원 ID 거절. 최종 도구에서 세 변조 모두 거절 확인.

2. **W19-P2-2 — condition evidence metadata/status/detail 미결속 (초기 FAIL → 최종 PASS)**
   - 테스트: `test_generation_condition_metadata_and_boolean_are_bound`
   - 초기 수용 변조: `evidence_sha256="0"*64`, `evidence_path="r7-evidence/evil.json"`, `status="FABRICATED_STATUS"`, `detail="fabricated"`. 초기에도 `met="true"`, `met=1`, `met` 누락은 정상 거절됐다.
   - 기대: generation condition evidence path/sha256/status/detail을 실제 검증 결과와 결속. 최종 도구에서 네 변조 모두 거절 확인.

3. **W19-P2-3 — request_contract/no-execution/provenance 필드 미검증 (초기 FAIL → 최종 PASS)**
   - 테스트: `test_request_contract_provenance_and_no_execution_statement_are_bound`
   - 초기 수용 변조: `request_contract.execution_authorized=true`, `approval_issued=true`, `single_use=false`, `schema="evil"`, `no_execution_statement="Execution is authorized now."`, `generated_by="untrusted-tool"`, `generation_report_schema="untrusted-schema"`. 초기 report는 `READY_FOR_APPROVAL`.
   - 기대: `request_contract`와 provenance/no-execution/schema 필드를 생성 계약과 정확히 결속. 최종 도구에서 모든 변조 거절 확인.

4. **W19-P2-4 — Wave14 independence 추가 claim 미검증 (초기 FAIL → 최종 PASS)**
   - 테스트: `test_wave14_independence_extra_claim_is_not_allowed_to_weaken`
   - 초기 수용 변조: `wave14_independence.wave14_package_after_generation_verified=false` 또는 해당 키 삭제.
   - 기대: 생성된 claim을 검증하거나 파생 claim을 제거/고정. 최종 도구에서 두 변조 모두 거절 확인.

### 최종 통과 통제 테스트 (11개)

- 실제 저장소 report는 `DRAFT_BLOCKED`, G6만 unmet(5/6 met), 승인/실행 없음; 실제 저장소 요청 생성은 G6 blocked로 거절되고 request package를 만들지 않음.
- 합성 픽스처는 `READY_FOR_APPROVAL`까지만 가고 APPROVED/실행되지 않음; evaluator 예산 104/108, single-use/approval scope 확인; `synthetic_fixture`와 fixture boolean은 엄격한 JSON boolean만 허용하고 누락 외부 evidence에서 fail-closed.
- 외부 evidence/closure criteria의 finding ID는 중복/미지원/누락을 거절.
- Request package bindings(입력 경로·sha, bound values, approval condition ID/approver, budget, top-level status)와 source pin 변조 거절.
- 생성 후 Wave14 draft/package 변조 시 `RequestIndependenceError`, Wave14 경로 겹침/nonempty output 거절.
- 잘못된 request parameter(단일 사용 문자열, budget/scope/ledger/store)는 generator blocked/오류로 처리.
- `write_evidence`는 evidence root 밖으로 쓰지 않고 생성 파일 manifest를 검증함.
- Agent A Wave19 closure criteria는 Wave18 open 항목을 유지하고 새 closure를 만들지 않음(9 open = 8 blocker + 1 gap).
- Wave14–18 역사 증거 30개 디렉터리/178개 파일이 Phase 1 스냅샷과 일치.

상세 매핑(초기 상태/최종 상태 포함)은 `defect-to-test.tsv` 참조.

## 파일

| 파일 | 설명 |
|---|---|
| `README.md` | 이 문서 (Phase 1 + Phase 2 초기/최종 결과와 반례 이력) |
| `initial-counterexamples.md` | Phase 1 읽기 전용 분석 및 기존 도구 합성 probing 반례 C1–C8, 계획 T1–T10 |
| `defect-to-test.tsv` | Wave19 반례/요구사항 → 독립 테스트 매핑 (초기 FAIL → 최종 PASS 포함) |
| `test-run.log` | MAIN 수정 후 최종 실행 명령/전체 pytest 출력/exit code (15 passed; 36 passed) |
| `initial-independent-test-run.log` | 하네스 수정 후 MAIN 수정 전 실행 원문 (4 failed, 11 passed; 실제 제품 반례 4개) |
| `initial-test-run.log` | 테스트 작성 직후 하네스 오류 포함 첫 실행 원문 (12 failed, 3 passed) |
| `historical-snapshot-check.txt` | 최종 수정 후 Wave14–18 증거 스냅샷 재검증 출력 |
| `evidence-integrity-snapshot.json` | Wave14–18 증거 30개 디렉터리/178개 파일 기준 스냅샷 |
| `snapshot_wave14_18_evidence.py` | 스냅샷 생성/`--check` 재검증 스크립트(읽기 전용) |
| `observed-source-baseline.tsv` | Phase 1 관찰 기준 해시 |
| `source-snapshot.tsv` | Phase 2 최종 시점 테스트/도구/참조 증거 해시 |
| `no-execution-statement.md` | Phase 1+2 실행 없음 및 경계 진술 |
| `FILE-SHA.tsv` | 이 디렉터리 산출물 무결성 manifest |

## 다음 단계

- 이번 Wave19 Agent C 작업은 최종 재실행과 증거 갱신까지 완료됐다.
- MAIN/lead가 이후 도구를 추가 변경하면 같은 테스트 파일과 명령을 재실행하고, `test-run.log`·`source-snapshot.tsv`·README·`FILE-SHA.tsv`를 갱신하면 된다.
- 테스트 파일은 `tmp_path` 격리와 합성 JSON만 사용하므로 재실행 하네스로 그대로 사용할 수 있다.
