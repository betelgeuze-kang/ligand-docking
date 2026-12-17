# Wave 14 Agent C — SF-1C 실행 통제 독립 QA 검증 보고

- 상태: **완료**, 최종 판정: **FAIL** (통제 6개 범주 모두 FAIL)
- 작업 디렉터리: `/home/betelgeuze/분자동역학/.worktrees/r6`
- 승인/실행 범위: 합성 test fixture와 순수 JSON/ledger 테스트만 수행. 실제 native scorer/scoring/도킹/CASF 로드 없음. 기존 파일 수정 없음.
- 테스트: `python3 -m pytest tests/unit/test_r7_sf1c_execution_controls.py -q --tb=line` → 30 collected, **22 passed, 8 failed(의도된 DEFECT 재현), 0 skipped**
- 실패 테스트는 약화하지 않고 `DEFECT SF1C-*` 식별자와 함께 그대로 두었음.

## 통제별 판정

| 통제 | 판정 | 결함 | 대표 재현 테스트 |
| --- | --- | --- | --- |
| C1 승인 검증 | FAIL | `SF1C-C1-COMMAND-UNBOUND` (HIGH): command/ledger-root 바인딩 없음 | `test_control1_approval_binds_execution_command` |
| C2 중복 실행 차단 | FAIL | `SF1C-C2-LEDGER-UNBOUND` (HIGH): 새 ledger root에서 승인 재사용 | `test_control2_approval_is_bound_to_one_ledger_root` |
| C3 실패 회계 | FAIL | `SF1C-C3-PRECALL-NO-ROW`(MED), `SF1C-C3-CANCEL-MISCLASSIFIED`(MED), `SF1C-C3-RESOURCE-NO-RESULT`(HIGH) | `test_control3_pre_call_failure_publishes_documented_row`, `test_control3_cancellation_accounted_as_cancelled`, `test_control3_resource_limit_after_success_publishes_partial_evidence` |
| C4 호출 상한/evaluator 회계 | FAIL | `SF1C-C4-NATIVE-COUNTER-UNCHECKED` (HIGH): 4 real calls vs native counter 104→104 수락 | `test_control4_real_call_claim_requires_matching_evaluator_counter_delta` |
| C5 순서/손상/락 | FAIL | `SF1C-C5-ORDER-UNCHECKED` (HIGH): ATTEMPTED 상태에서 publish_result 수락 | `test_control5_publish_before_finalize_fails_closed` |
| C6 요청서 결속 | FAIL | `SF1C-C6-REQUEST-UNBOUND` (MED): request/command/evaluator budget 결속 필드 없음 | `test_control6_claim_binds_sf1c_request_package_and_evaluator_budget` |

개별 재현: `python3 -m pytest tests/unit/test_r7_sf1c_execution_controls.py::<test_name> -q --tb=short`

## 해시

- `tests/unit/test_r7_sf1c_execution_controls.py`: `c8fb3ac6dbe46904155c09d834b1777703c84169ffb468a4b15539e3340c2a2e`
- `tools/r7/audit_wave14_execution_controls.py`: `71a50fd12b07a4af8255894734f532163ac0ebb8d735eb62dfe0ed6c4cac7d77`
- `r7-evidence/r7-wave14-agent-c-execution-controls/audit-report.json`: `b903074f47710d7b069de44b8836ad3bc83b54e1d2ae520a571cca95f13af3e4`
- `r7-evidence/r7-wave14-agent-c-execution-controls/README.md`: `0d6799fd976146c36091a05717d51f1ae145cd7a77f236d9c7b71ed4a4561858`

Source hashes(entry/runner/adapter/worker/connector/batch/scorer)와 필수 ledger 결속 필드 목록, 수정 우선순위는 `verification-report.json`에 기록하였다.

## Runtime identity pin 확인

- Active `external_real_scorer_adapter.py`의 `EXPECTED_SCORER_SOURCE_SHA256`은 64-hex이며 실제 `scorer_v1.py` SHA `2aec60852e4d2ef3f4f0a852181efdec648f8a4abeb8adcdb82d35f61799bd81`와 일치함(PASS).
- 과거 63-hex active pin이었다면 `SCORER_IDENTITY_MISMATCH`로 fail-closed였음. Frozen evidence 사본 4곳의 잘못된 값은 수정하지 않고 현재 소스와의 mismatch로 노출함.

## 산출물

- `verification-report.json` — 6개 통제 결함, 8개 실패 테스트, 필수 바인딩, source/artifact hashes, 실행 명령.
- `README.md` — 이 요약.
- `FILE-SHA.tsv` — 이 디렉터리 산출물 및 참조 테스트/도구/이전 증거의 SHA-256 manifest.

SF-1C 승인 전에는 위 6개 통제 결함 수정 후 8개 DEFECT 테스트가 모두 통과해야 함.
