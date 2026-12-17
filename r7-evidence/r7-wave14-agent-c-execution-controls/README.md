# Wave 14 Agent C — SF-1C 실행 통제 독립 QA 증거

## 범위와 안전 선언

- 작업 디렉터리: `/home/betelgeuze/분자동역학/.worktrees/r6`
- 대상: SF-1C 승인 검증, 영속 ledger, 실패 회계, 호출 상한, 상태 전이 순서, SF-1C 요청서 결속.
- **실제 native scorer 호출·scoring·도킹·CASF 로드 없음.** 모든 승인·scorer·identity·monitor는
  `wave14-agent-c-synthetic-fixture`로 표시한 합성 fixture이며, entry 테스트는 plain mock
  callable과 가짜 ledger root만 사용한다.
- 기존 제품/증거 파일 수정 없음. 신규 산출물은 다음 5개뿐이다.
  - `tools/r7/audit_wave14_execution_controls.py`
  - `tests/unit/test_r7_sf1c_execution_controls.py`
  - `r7-evidence/r7-wave14-agent-c-execution-controls/README.md`
  - `r7-evidence/r7-wave14-agent-c-execution-controls/audit-report.json`
  - `r7-evidence/r7-wave14-agent-c-execution-controls/FILE-SHA.tsv`

## 실행한 명령

```bash
python3 -m pytest tests/unit/test_r7_sf1c_execution_controls.py -q --tb=line
# 30 collected, 22 passed, 8 failed (8개 모두 의도된 DEFECT 재현 테스트)

python3 tools/r7/audit_wave14_execution_controls.py
# audit-report.json, FILE-SHA.tsv 생성, exit 0
```

실패 테스트는 결함을 약화시켜 통과시키지 않았고, `DEFECT ...` 메시지로 남겨 두었다.
`audit-report.json`에는 JUnit 기반 테스트 결과, 각 결함의 재현 명령·관찰 메시지·영향·source
anchor, controls별 PASS/FAIL, source hashes, pin 전체 출현 목록이 들어 있다.

## 통제별 결과

| 통제 | 결과 | 요지 |
| --- | --- | --- |
| C1 승인 검증 | **FAIL** | 누락·만료·target/context/scope/max_calls/candidate_set/selection/code/scorer identity/digest 불일치는 scorer 호출 전에 차단(PASS). 그러나 승인 artifact에 실행 command/ledger root 바인딩 필드가 없어 command 불일치를 표현·거부할 수 없음. identity `UNAVAILABLE`은 숨기지 않고 기록하지만 실행은 계속됨(위험 관찰). |
| C2 중복 실행 차단 | **FAIL** | 같은 ledger root에서 새 인스턴스로 재로드해도 `APPROVAL_REUSED`로 차단(PASS). 그러나 **새 ledger root에서는 소비된 승인 1건이 동일 4-call 실행을 다시 수행**함. 승인이 ledger root에 결속되지 않음. |
| C3 실패 회계 | **FAIL** | scorer 실패는 `FAILED/SCORER_RAISED/FAILED_CALL`로 부분 결과 게시되고 재시도 차단(PASS). pre-call factory 실패는 승인 소비 및 ledger 기록(PASS). 그러나 최초 pre-call 실패는 문서화된 `call_attempted=false` 행/결과를 게시하지 않음; `ScoringCallCancelled`는 `CANCELLED`가 아니라 `FAILED/SCORER_RAISED`로 오분류; 성공 후 자원 한도 초과는 `SUCCEEDED` call 뒤 결과를 게시하지 않음. `prepare_sf1`의 prep_failed 경로는 정적 검토만 수행. |
| C4 4회 상한/평가자 회계 | **FAIL** | 정확히 4회 실행, 5번째 reserve 차단, `max_calls=5` artifact 차단, plain mock과 real hook 혼용 차단(PASS). plain mock 결과는 `real_scorer_calls=0`, native before/after=`None`으로 정직하게 기록. 그러나 `verify_sf1_result_payload`는 `real_scorer_calls=4`와 native counter 104→104(델타 0)를 모순 없이 수락함. |
| C5 순서/손상/락 | **FAIL** | 손상된 claim/call JSON 및 사용 불가능한 lock 경로는 `FAILED_PERSISTENCE`로 fail-closed; finalize-before-reserve 거부; 게시된 결과 불변(PASS). 그러나 **finalize 전(ATTEMPTED 상태)에 publish_result가 임의 payload로 수락**됨. claim→reserve→finalize→publish 순서가 강제되지 않음. |
| C6 요청서 결속 | **FAIL** | claim의 최소 필드(approval_id/digest, run_id, scope, target_id, max_calls, consumed_at)와 call entry 필드는 존재(PASS). 그러나 request_package_sha256, command_sha256, evaluator_calls_before/after, full binding/selection/scorer/config/validity 필드가 claim/ledger에 없음. |

## 주요 결함 요약 (상세 재현은 `audit-report.json`)

1. **HIGH — approval ↔ ledger root 미결속**: 동일 승인을 fresh ledger root에서 재사용해 4회를 다시 실행.
2. **HIGH — command/ledger root 미바인딩**: `Sf1ExecutionApproval`에 command digest/ledger identity 필드 없음.
3. **HIGH — evaluator counter 미검증**: `real_scorer_calls=4`와 native counter 델타 0을 verifier가 수락.
4. **HIGH — ledger 상태 순서 미강제**: finalize 전 publish, 임의 payload 수락.
5. **HIGH — 성공 후 자원 한도 초과 시 결과 미게시**: call은 SUCCEEDED인데 partial result 없음, 승인은 소비됨.
6. **MEDIUM — pre-call 실패 시 결과/행 미게시**: 문서의 `call_attempted=false` 행과 불일치.
7. **MEDIUM — 취소 오분류**: `ScoringCallCancelled`가 `FAILED/SCORER_RAISED`로 기록됨.
8. **MEDIUM — SF-1C 요청서/평가자 예산 미결속**: claim/ledger만으로 요청 패키지·command·예산을 감사할 수 없음.

## Runtime identity pin P0 독립 확인

- `betelgeuze_engine_v2/docking/scorer_v1.py`의 실제 SHA-256은
  `2aec60852e4d2ef3f4f0a852181efdec648f8a4abeb8adcdb82d35f61799bd81` (64 hex)이다.
- MAIN이 지적한 63-hex pin P0는 이전 active adapter에 존재했으나, **현재 active source**
  `external_real_scorer_adapter.py:90-91`은 64 hex이며 실제 SHA와 일치한다
  (독립 테스트 `test_wave14_runtime_identity_pin_is_full_sha256_and_matches_source` PASS).
  수정 전에는 production SF-1C가 `SCORER_IDENTITY_MISMATCH`로 fail-closed 될 상태였다.
- 다만 아래 frozen evidence 사본에는 잘못된 63-hex literal이 남아 있다(수정하지 않음):
  - `r7-evidence/r7-sf1b-wave13-baseline/source/betelgeuze_engine_v2/docking/external_real_scorer_adapter.py`
  - `r7-evidence/r7-sf1b-wave12-baseline/source/betelgeuze_engine_v2/docking/external_real_scorer_adapter.py`
  - `r7-evidence/r7-sf-wave7/NOTES.md`
  - `r7-evidence/r7-sf-wave6/NOTES.md`
- 요청서/제품 연결은 이 불일치를 **조용히 보정하지 말고** readiness/audit report에 mismatch로 계속
  노출해야 한다. active pin은 정확히 고정하고 CI에서 `sha256(scorer_v1.py)`와 길이 64를 검증하라.

## SF-1C 승인 전 반드시 고칠 항목

1. `Sf1ExecutionApproval`의 hashed payload에 `request_package_sha256`, `command_sha256`,
   `ledger_root_id`/`execution_id`, evaluator budget을 추가하고 `verify_execution_approval`에서
   불일치 시 claim/factory 이전에 거부. approval을 고정 ledger identity에 결속.
2. `PersistentScoringCallLedger`에 상태 기계 강제(`claim→reserve→finalize→publish`), 미종결 호출이
   있을 때 `publish_result` 거부, 게시 후 reserve/finalize 거부, payload contract 검증 추가.
3. `verify_sf1_result_payload`에서 native evaluator counter before/after와 `real_scorer_calls`를
   교차 검증(델타 0은 명시적 test-double/mock 결과에서만 허용).
4. pre-call 실패·취소·성공 후 자원 한도 초과 모든 경로에서 행/부분 결과를 게시하고 정확한
   failure class/error code로 회계.
5. claim/call entry에 요청서·command·scorer/config/selection·approval validity·evaluator budget
   필드를 결속하고, active pin 정확성을 CI로 고정.
6. 위 수정 후 `tests/unit/test_r7_sf1c_execution_controls.py`의 8개 DEFECT 테스트가 모두 통과하도록
   재검증(현재 상태로는 통과시키지 말 것).

## 커버리지 한계

- 실행 테스트는 entry/ledger/adapter 상수 수준에 집중했다. `ExternalScoringRunner.prepare_sf1`의
  전체 prep_failed 경로와 connector/batch/worker의 전체 생성 경로는 정적 검토만 했다.
- 실제 native scorer, CASF, docking 실행은 지시대로 수행하지 않았다.
