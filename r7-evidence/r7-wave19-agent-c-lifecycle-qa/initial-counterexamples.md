# Wave 19 Phase 1 독립 반례 목록 (read-only, synthetic)

- 작성: 2026-12-16, Agent C (Wave 19 Phase 1)
- 성격: 최종 테스트 작성 전 정적 검토 + 합성 JSON/임시 경로 probing 결과. 실제 scorer/native/worker/CASF/docking/분자 계산/요청서 생성은 수행하지 않음.
- 기준 소스: `tools/r7/sf1c_request_lifecycle.py` sha256 `bef039309e6783aba5ec1de18a890b7e544574a9b7f4d76957b837632461be93` (관찰 baseline; Wave 19 MAIN 변경 전).
- 관련 기준: Wave 18 lifecycle 테스트 `9b42df77...` (212줄), Wave 17 dependency 도구 `74c15ac6...`, Wave 17 dependency report `f083cea9...`, Wave 18 lifecycle report `05edf799...`. 전체 관찰 해시는 `observed-source-baseline.tsv` 참조.
- 소유/제약: 기존 소스·테스트·Wave14–18 증거는 수정하지 않음. 최종 테스트 파일 `tests/unit/test_r7_wave19_lifecycle_independent_qa.py`는 아직 생성하지 않음(MAIN API signal 대기, m02142).

## 요약

| ID | 영역 | 현재 관찰된 반례 | 요구되는 fail-closed 기준 | Wave19 계획 테스트 |
|---|---|---|---|---|
| W19-C1 | 조건 boolean 엄격성 | `met="false"`가 truthy로 처리되어 모든 생성 조건 met=True, ready=True | `met`은 실제 JSON boolean만 허용; 문자열/숫자/컨테이너/null/missing은 오류 | T1 |
| W19-C2 | 조건 식별자·스키마 | 중복 ID last-wins, 알 수 없는 ID 무시, `.../evil` suffix schema 허용, status/description 강제 문자열 변환 | 중복/누락/미지원 ID와 잘못된 타입을 오류로 거절; schema는 정확히 일치 | T2, T3 |
| W19-C3 | 생성 준비와 요청/승인 분리 | 모든 G 조건 true여도 `DRAFT_BLOCKED`, request/approval 미생성(정상 분리이나 Boolean-only 승격 위험) | Boolean readiness가 request package/approval을 암묵 생성하지 않음; 상태 분리 명시 | T4 |
| W19-C4 | 승인 전이 | `READY_FOR_APPROVAL -> APPROVED`가 boolean 8개만으로 성공; request package/digest/명령/ledger/store/budget/실제 사용자 승인 증거 없음 | 실제 승인 산출물과 결속된 경우에만 전이; 필수 증거 비-boolean/누락 시 거절 | T5, T6 |
| W19-C5 | provenance | custom report path를 줘도 `inputs.wave17_dependency_report.path`가 고정 Wave17 경로로 기록되고 sha256은 custom 파일 해시 | path와 sha256이 동일 report를 가리켜야 함 | T7 |
| W19-C6 | 역사 증거 overwrite | `write_evidence` 기본 출력이 기존 Wave18 lifecycle 증거 경로이며 무조건 덮어씀 | Wave19 도구는 역사 경로 기본 쓰기를 거부하거나 명시적 새 out-dir만 허용 | T8 |
| W19-C7 | generator status | 정확한 `READY_FOR_APPROVAL`만 허용; `READY`/`APPROVED`/`"true"`/`1` 거절 | 정상 동작으로 lock하고 회귀 방지 | T9 |
| W19-C8 | 역사 증거 내부 해시 | (읽기 전용 관찰) Wave18 lifecycle README가 report 해시 `72248c...`를 pin하지만 실제 파일과 FILE-SHA는 `05edf799...` | 수정하지 말고 MAIN에 별도 보고; Wave19 산출물은 실제 파일 해시와 일치해야 함 | Phase1 기록 |

## 상세 반례

### W19-C1. `met`의 Python truthiness 강제 변환

- 위치: `tools/r7/sf1c_request_lifecycle.py:262` (`"met": bool(source.get("met", False))`).
- 합성 입력 관찰:
  - `met="false"` -> 6개 G 조건 모두 met=True, `ready_to_generate=true`, `unmet=[]`.
  - `met="0"` -> True.
  - `met=1` -> True, `met=0` -> False.
  - `met=[]` -> False, `met={"x": 1}` -> True.
  - `met` 누락 -> False (타입/스키마 오류 없이 조용히 미충족).
  - `met=None` -> False.
- 문제: JSON boolean 계약이 깨져 문자열 `"false"`가 승인 가능한 생성 조건으로 승격된다.
- 기대: `isinstance(met, bool)`만 허용하고, 누락/비-boolean은 명시적 검증 오류로 기록(조용한 false도 금지).

### W19-C2. 조건 ID·스키마·필드 타입 검증 부재

- 위치: `tools/r7/sf1c_request_lifecycle.py:231` 이하 `_condition_map`, `:240` `_mapped_generation_conditions`, `:263-265`의 `str(...)` 변환, report schema 검사(`:333` 부근).
- 합성 입력 관찰:
  - 같은 조건 ID가 두 번 나오면 오류 없이 마지막 항목이 이전 값을 덮어씀.
  - 알 수 없는 추가 조건 ID가 오류 없이 무시됨.
  - schema가 `r7-sf1c-wave17-request-dependency-audit/evil`여도 prefix 검사(`startswith`)를 통과.
  - `status=123` -> `"123"`으로, `description={"k": 1}` -> `"{'k': 1}"`으로 강제 변환됨.
  - `new_request_generation`가 list이면 `AttributeError: 'list' object has no attribute 'get'`; `conditions`가 문자열이면 누락 메시지 ValueError; `bridge.remaining_ids="abc"`도 타입 검사 없이 통과.
- 기대: 정확한 schema 문자열/필드 타입 검증; 중복·미지원/누락 ID와 잘못된 타입은 구조화된 검증 오류. 예상치 못한 Python 예외(`AttributeError` 등)로 새지 않게 함.

### W19-C3. Boolean readiness와 요청/승인 상태의 분리

- 위치: `:360` `request_package_exists = False` 하드코딩, `:368` bridge, `:359` generation ready 계산, `:363` current 상태 계산.
- 합성 입력 관찰: 모든 G 조건이 true이면 report의 `ready_to_generate=true`지만 `current_state=DRAFT_BLOCKED`, `request_package_created=false`, `approval_evaluated=false`로 유지됨.
- 해석: 요청서/승인을 자동 생성하지 않는 분리 자체는 Wave18 설계 의도일 수 있으나, Boolean readiness만으로 승인 상태로 승격되지 않음을 Wave19에서도 명시적으로 검증해야 한다. 실제 package/승인 없이 DRAFT_BLOCKED를 유지하거나, 생성 시 별도 artifact 결속을 요구해야 한다.

### W19-C4. 승인 전이가 실제 승인 증거 없이 통과

- 위치: `:289` 이하 `validate_transition`, `:271` `_approval_conditions`.
- 합성 입력 관찰: `validate_transition("READY_FOR_APPROVAL", "APPROVED", {8개 required boolean 모두 True})`가 성공하여 `to=APPROVED`를 반환. request package/digest/command/ledger/store/budget/실제 사용자 승인 객체는 입력/검증되지 않음. 알 수 없는 추가 evidence key도 허용.
- 역으로 required evidence에 문자열 `"true"`를 넣으면 `LifecycleTransitionError: transition READY_FOR_APPROVAL -> APPROVED missing required evidence: [...]`로 거절됨. evidence가 list이면 `.get` AttributeError. `DRAFT_BLOCKED -> APPROVED`는 forbidden으로 거절됨.
- 기대: APPROVED 전이는 boolean flags가 아니라 검증된 request package/approval artifact(식별자, digest, 승인 경계)에 결속되어야 하며, 누락/타입 오류는 명시적 오류로 거절.

### W19-C5. Custom report path provenance 불일치

- 위치: `:401` 부근 `inputs.wave17_dependency_report.path`가 `DEPENDENCY_REPORT_REL` 상수를 그대로 기록.
- 합성 입력 관찰: custom dependency report 파일(all-true synthetic report, sha256 `5c03e0ec...`)을 인자로 주면 report의 sha256/actual_sha는 그 custom 파일을 가리키지만, `inputs.wave17_dependency_report.path`는 고정 `r7-evidence/r7-sf1c-wave17-request-dependencies/dependency-report.json`로 남아 path와 hash가 다른 파일을 가리킴.
- 기대: provenance의 path와 sha256/actual_sha가 반드시 같은 입력 파일을 가리키고, custom path 사용 시 고정 역사 경로를 주장하지 않아야 함.

### W19-C6. 역사 증거 overwrite 위험

- 위치: `write_evidence`의 기본 output이 `r7-evidence/r7-sf1c-wave18-request-lifecycle`이며 기존 파일에 대해 무조건 `write_text` 수행(관찰 baseline).
- 위험: Wave19 도구가 기본값으로 실행되면 Wave18 역사 증거가 수정되어 read-only 증거 보존 요건을 위반할 수 있음.
- 기대: Wave19 실행은 명시적 새 out-dir만 허용하거나 역사 경로 쓰기를 거부하고, 쓰기 전 검증 실패 시 아무 파일도 기록하지 않아야 함. Phase1에서는 `evidence-integrity-snapshot.json`으로 30개 디렉터리 178개 파일 5,145,194 bytes 및 overall SHA-256 `44214f366e51f4b205fb880ce70102e66d24b13317beeb838b152e562a8fad37`을 기준선으로 고정함.

### W19-C7. Generator output status 정확 매칭

- 위치: `:324` 부근 `validate_generator_output_status`.
- 합성 입력 관찰: 정확히 `READY_FOR_APPROVAL`만 통과; `READY`, `APPROVED`, `"true"`, `1`은 `LifecycleTransitionError`. 이는 바람직한 strict 동작이므로 회귀 테스트로 고정한다.

### W19-C8. 읽기 전용 역사 증거 관찰

- `r7-evidence/r7-sf1c-wave18-request-lifecycle/README.md:100`은 `lifecycle-report.json` 해시를 `72248c082262b67b8f177225bac361b13004ea603b2ad44474e673f4a971c7ec`로 기재하지만, 실제 `lifecycle-report.json`과 동일 디렉터리 `FILE-SHA.tsv`의 해시는 `05edf799277d5769fd8aa9fd1e89429d0d69358e6f16acc23853fa1e6f009a9a`임.
- Agent C는 이 역사 파일들을 수정하지 않았고 수정하지 않는다. Phase1 보고에 기록하며, MAIN이 필요 시 별도 판단한다.

## Phase 2 최종 테스트 계획 (아직 파일 미생성)

MAIN API signal 후 `tests/unit/test_r7_wave19_lifecycle_independent_qa.py`에 다음을 합성 데이터와 `tmp_path`/`monkeypatch`만으로 구현한다. 실제 scorer/native/worker/CASF/docking/분자 실행 없이 수행하며, 공유 픽스처/역사 테스트는 수정하지 않는다.

- T1 `condition met` strict boolean: `"false"`, `"0"`, `1`, `0`, `[]`, `{}`, `None`, missing을 모두 거절(또는 계약된 명시적 오류)로 확인.
- T2 조건 ID/schema: duplicate ID, unknown ID, missing required ID, loose prefix schema, 잘못된 top-level shape를 거절.
- T3 필드 타입: status/description/evidence의 int/dict/list 입력이 조용히 `str()` 변환되지 않음을 확인.
- T4 readiness와 request/approval 분리: all-true 조건에서 ready=True이지만 request 생성/approval 평가가 없음을 확인.
- T5 transition: `READY_FOR_APPROVAL -> APPROVED`는 실제 package/approval artifact와 필수 증거가 있을 때만 허용됨을 확인.
- T6 transition negative: boolean-only, 누락, non-bool evidence, unknown key, forbidden source state를 fail-closed로 확인.
- T7 provenance: custom dependency report path가 report의 path와 hash 모두 일치함을 확인.
- T8 write_evidence: 역사 Wave18 경로 기본 쓰기를 거부하고, 명시적 temp out-dir에만 합성 report를 검증 후 기록함을 확인; 실패 시 미기록 확인.
- T9 generator output status: 정확한 값만 허용하고 변형 문자열/숫자를 거절함을 확인.
- T10 사이드 이펙트/경계: 합성 실행에서 제품/권위/scorer/승인 객체가 생성되지 않고 누적 evaluator가 변하지 않음을 확인.

테스트는 xfail/skip 없이 작성하며, 현재 미수정 소스에서 실패하는 것을 허용하되 Phase2 구현 후 모두 통과하도록 MAIN과 API를 확정한다.
