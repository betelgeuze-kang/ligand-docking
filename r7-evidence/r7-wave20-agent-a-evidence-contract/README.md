# Wave 20 Agent A — G6 external-evidence schema & finding-specific verification contract

## 목적
Wave 19에서 확정된 9개 미종결 항목(8 blocker + 1 gap)에 대해 **G6 pre-approval external-evidence
manifest/record schema**와 **finding-specific verifier**를 정의하고, 순수 synthetic fixture로 계약을 검증한다.
이 산출물은 **계약·검증기·합성 테스트 only**이며 실제 외부 증거를 수집·생성하거나 어떤 finding도 종결하지 않는다.

## 결과 요약
- Wave 20 baseline: `r7-evidence/r7-wave20-baseline/FILE-SHA.tsv` (511 entries,
  SHA-256 `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`) — 변경 없음.
- 실제 외부 증거 경로 `r7-evidence/r7-sf1c-wave20-external-evidence/manifest.json`: **존재하지 않음**.
  검증기는 missing manifest에 대해 예외 없이 구조화된 `MISSING_REAL_EXTERNAL_EVIDENCE` 결과를 반환한다.
- Synthetic fixture: manifest 1개, 9 findings, 16 evidence records(각 finding의 required classes exact set),
  모든 semantic/hash 검증 통과.
- Optional pre/post-approval separation: keyword-only `deferred_finding_ids: Sequence[str] = ()`를
  `verify_external_evidence`에 추가했다. 기본 `()`은 기존 9 findings 동작을 유지한다.
  `PRODUCT-INTEGRATION-001`의 closure criteria가 authorized execution run과 ProductBridgeResult를
  요구하므로, 이 항목을 PRE_APPROVAL G6 증거에서 defer하면 8 findings / 14 evidence records가
  필요하다(전체 9 findings는 16 required class entries이며, deferral은 `PRODUCT-INTEGRATION-001`의
  `RUNTIME_REQUIRED`·`AUTHORITY_REQUIRED` 2개를 제외한다). 결과는 `required_finding_ids`,
  `deferred_finding_ids`, `deferred_items`를 노출하고, deferred evidence가 포함된 manifest는
  pre-approval extra/not-pre-approval evidence로 거부한다. Unknown/duplicate/non-string deferred ID는
  fail closed다. Deferral은 finding closure나 실행/승인 grant가 아니다.
- Wave 18/19 기준 미종결 9개(8 blocker + 1 gap)의 상태·분류·개수는 변경하지 않는다.
- G6 계약이 요구하는 것은 **caller/authority/runtime/scientific owner가 실제로 수집·서명한 external evidence**이며,
  verifier 자체나 synthetic fixture는 승인·권위·과학적 사실을 만들지 않는다.

## 미종결 9개 항목과 finding-specific required classes
| finding_id | kind | required evidence classes |
|---|---|---|
| CTX-SCHEMA-001 | BLOCKER | RUNTIME_REQUIRED, AUTHORITY_REQUIRED, SCIENTIFIC_REQUIRED |
| PROPOSAL-IDENTITY-001 | BLOCKER | RUNTIME_REQUIRED |
| LIGAND-TOPOLOGY-001 | BLOCKER | RUNTIME_REQUIRED |
| LIGAND-CHARGE-001 | BLOCKER | RUNTIME_REQUIRED, SCIENTIFIC_REQUIRED |
| CANDIDATE-POSE-001 | BLOCKER | RUNTIME_REQUIRED |
| CANDIDATE-INGESTION-001 | BLOCKER | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |
| SCORER-IDENTITY-001 | BLOCKER | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |
| WORKER-REQUEST-001 | BLOCKER | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |
| PRODUCT-INTEGRATION-001 | GAP | RUNTIME_REQUIRED, AUTHORITY_REQUIRED |

`approval_scopes`는 Wave 19 closure criteria의 finding별 `required_approval_scope_set`와 정확한 set(중복 없음)으로
일치해야 한다. Evidence class는 exact per-finding required set이어야 하며, 누락·추가·중복 class는 거부된다.

## 산출물
- `G6-EVIDENCE-CONTRACT.md`: manifest/record schema, 검증 규칙, 상태·오류 코드, 승인 경계.
- `validation-report.json`: `tools/r7/sf1c_wave20_g6_evidence_contract.py`가 생성한 synthetic-only 검증 요약
  (`pre_post_approval_separation`에 deferral 시 8 findings/14 evidence entries, 전체 9 findings 16 entries,
  deferred item의 reason/basis 존재 여부를 기록).
- `test-log.txt`: `tests/unit/test_r7_wave20_g6_evidence_contract.py` 실행 로그(정적/합성 테스트 only).
- `no-execution-statement.md`: 무실행·무권위 생성 진술.
- `FILE-SHA.tsv`: header `sha256\tbytes\tpath`; 이 디렉터리 산출물과 Wave 20 도구·테스트·계약 문서의 hash/size.

## 검증
```bash
python3 tools/r7/sf1c_wave20_g6_evidence_contract.py
python3 tools/r7/sf1c_wave20_g6_evidence_contract.py --write-report
python3 -m pytest -q tests/unit/test_r7_wave20_g6_evidence_contract.py
```

## 불변성·금지 사항
- Wave 14–19 evidence/tool/test/baseline과 shared source는 읽기 전용; 이 Wave에서 수정하지 않았다.
- 실제 scorer/native/CASF/docking/worker/molecular computation/evaluator 호출 없음(누적 evaluator 104 유지).
- 승인되지 않은 pocket geometry, charge model, runtime identity, hash, authority, scientific value를 생성하지 않는다.
- 실제 제품/authority object shape를 evidence JSON에 필드로 저장하지 않는다.
