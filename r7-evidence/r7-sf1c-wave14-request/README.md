# SF-1C Wave 14 실행 요청서 초안 (DRAFT_BLOCKED)

이 디렉터리는 **실행 승인서가 아니라 바인딩 초안**이다. 현재
`status=DRAFT_BLOCKED`, `executable=false`, `ready_for_approval=false`이며
SF-1C 실제 채점은 `NOT_AUTHORIZED`이다. evaluator 누적은 104회를 유지하고,
이 초안은 어떤 scorer/worker/docking 호출도 수행하지 않는다.

## 고정된 결속

- 대상: `1gpk`, 후보 4개 `1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`.
- selection: `r7-evidence/r7-sf-1-selection/selection.json`
  (`selection_sha256=cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd`,
  `candidate_set_sha256=948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489`).
- SF-1A manifest: `r7-evidence/r7-sf1a-1gpk-001/sf1a-run/artifact_manifest.json`
  (4 candidates completed; 4,162-atom receptor; 37-atom ligands with 19 explicit H).
- SF-1B reentry: `r7-evidence/r7-sf1b-1gpk-001/reentry.json` (provenance-only;
  `PREPARED_CONTEXT_ONLY`, evaluator 0, scorer false).
- Runtime static pins: adapter expects extension
  `c914ca62…`, Cargo.lock `2b8cfac4…`, scorer `2aec6085…`; all match current files.
- Budget: max 4 calls, evaluator 104 -> 108 if ever explicitly approved, retry 0,
  backfill 0; entry wall limit 300 s, per-call 60 s, 4 GiB address space; stop
  codes: `hash_or_contract_mismatch`, `denominator_mismatch`, `approval_scope_exceeded`, `unexpected_scorer_call`, `timeout_900s`, `single_use_ledger_violation`, `eligible_zero_or_negative`, `record_save_failure`.
- Contract IDs are imported from the live source modules at build time (single
  source used by `request-draft.json`), not copied by hand.
- Agent A 데이터 계약 감사(`r7-evidence/r7-wave14-agent-a-data-contract/audit-report.json`):
  총 15개 중 5개 해소, 10개 잔여(blocker 9 + gap 1, 보수적 "materialized
  execution evidence" 기준). 잔여 항목은 아래 blocker 표에 포함되며,
  실제 산출물로 닫히기 전에는 SF-1C를 실행하지 않는다.
- Agent C 실행 통제 독립 QA(`tests/unit/test_r7_sf1c_execution_controls.py`, 감사 도구
  `tools/r7/audit_wave14_execution_controls.py`, 보고서 `r7-evidence/r7-wave14-agent-c-controls/verification-report.json`):
  최종 판정 **FAIL**(통제 C1–C6), 30개 중 22개 통과, **8개 의도적 DEFECT
  실패**를 그대로 보존했다. 이 테스트들은 결함을 숨기기 위해 통과시키지
  않으며, 실행 승인 전에 모두 해소되어야 한다.

## 현재 차단 사유

| Blocker | 상태 | 내용 |
| --- | --- | --- |
| `PIN-RUNTIME-IDENTITY` | OPEN | No reviewed real NativeScorerV1 runtime identity pin exists in the evidence tree. Wave4 verification values are synthetic; the current native extension metadata was observed read-only but has not been ratified as an approval artifact. |
| `PIN-SCORER-IDENTITY` | OPEN | No reviewed SF-1C ScorerIdentityPin + ScorerV1Config + ScorerBackendOptions + ScorerBackendReceipt artifact exists. |
| `POCKET-AUTHORITY-001` | OPEN | No approved product PocketDefinition exists. SF-1A receptor metadata contains all 4,162 receptor atoms as pocket_atom_indices but no product center/radius/method; the product bridge requires a caller-approved pocket bound to the product coordinate frame. |
| `SF1C-REQUEST-001` | OPEN | The executable Sf1ScoringRequest has not been built: product context, prepared_target identity, product proposals, and per-candidate prepared inputs are absent from this draft. |
| `SF1C-APPROVAL-001` | OPEN | No SF-1C ScoringRunApproval or Sf1ExecutionApproval exists. The Wave13 approval request is SF-1B only and its status remains PENDING_APPROVAL as a historical record. |
| `PRODUCT-INTEGRATION-001` | OPEN | No stored product-bridge output exists: Agent A records 0 product context/proposal/pose/prepared/worker-request objects. B's synthetic fixture shares poses and does not establish real runtime readiness. |
| `RUNTIME-METADATA-REVIEW` | OPEN | The observed build_info metadata matches the installed extension file hash, but it is not yet linked to a reviewed runtime pin artifact or approval. |
| `CTX-SCHEMA-001` | OPEN_NOT_MATERIALIZED | bridge constructs product context from loaded SF1A via TargetContextInputs/create target context; tested synthetically. |
| `PROPOSAL-IDENTITY-001` | OPEN_NOT_MATERIALIZED | bridge consumes SF1B identities as provenance-only and recomputes product proposal fingerprints; synthetic test asserts inequality. |
| `LIGAND-TOPOLOGY-001` | OPEN_NOT_MATERIALIZED | bridge builds ExternalLigandTopology from charged all-atom systems; not persisted in stored artifacts. |
| `LIGAND-CHARGE-001` | OPEN_NOT_MATERIALIZED | bridge computes RDKit Gasteiger partial charges and exposes ChargeModelEvidence; scientifically_validated=false. |
| `LIGAND-REFERENCE-001` | OPEN_NOT_MATERIALIZED | bridge derives product reference binding from loaded SF1A records using its own reference scheme. |
| `CANDIDATE-POSE-001` | OPEN_NOT_MATERIALIZED | bridge adapts SF1A candidate arrays into ExternalPoseInput/ExternalProposal; not stored. |
| `CANDIDATE-INGESTION-001` | OPEN_NOT_MATERIALIZED | bridge calls prepare_candidate_scoring_inputs and builds PreparedTargetScoringInputs; not stored. |
| `SCORER-IDENTITY-001` | OPEN_NOT_MATERIALIZED | bridge wires scorer pin/config/backend/authority as required caller inputs; no stored values exist. |
| `WORKER-REQUEST-001` | OPEN_NOT_MATERIALIZED | bridge builds product worker payloads via build_worker_payload per candidate; no real persisted product request exists. |
| `SF1C-C1-COMMAND-UNBOUND` | OPEN_DEFECT | Sf1ExecutionApproval has no command binding, and the execution command/ledger root are not part of the approved artifact. |
| `SF1C-C2-LEDGER-UNBOUND` | OPEN_DEFECT | One consumed SF-1C approval ran a second full execution under a fresh ledger root; the approval is not bound to one ledger root. |
| `SF1C-C3-PRECALL-NO-ROW` | OPEN_DEFECT | A pre-call scorer-factory refusal consumed the approval and reserved a call but published no result or call_attempted=false row. |
| `SF1C-C3-CANCEL-MISCLASSIFIED` | OPEN_DEFECT | ScoringCallCancelled was recorded as FAILED/SCORER_RAISED/FAILED_CALL instead of CANCELLED/CALL_CANCELLED. |
| `SF1C-C3-RESOURCE-NO-RESULT` | OPEN_DEFECT | A resource limit after a completed call was finalized SUCCEEDED but no partial result was published; publication then failed with FAILED_PERSISTENCE. |
| `SF1C-C4-NATIVE-COUNTER-UNCHECKED` | OPEN_DEFECT | The result verifier accepted real_scorer_calls=4 with a zero native evaluator-counter delta; no cross-check binds the evaluator counter to the reported real-call count. |
| `SF1C-C5-ORDER-UNCHECKED` | OPEN_DEFECT | The persistent ledger accepted publish_result while the reserved call was still ATTEMPTED; no ordering guard exists. |
| `SF1C-C6-REQUEST-UNBOUND` | OPEN_DEFECT | Approval/claim/call ledger records contain no binding to the SF-1C request package, command, or evaluator budget. |

## 해결된 항목

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| `WORKER-STRICT-JSON-FIX` | RESOLVED | canonical_system_document now returns canonical_json_value(payload); strict JSON serialization and worker reconstruction pass. |
| `SCORER-SOURCE-PIN-TYPO-FIX` | RESOLVED | EXPECTED_SCORER_SOURCE_SHA256 corrected from a 63-char typo to the reviewed 64-char digest in adapter, audit tool, tests, and docs. |

## 승인 전에 필요한 것

- SF-1C product pocket definition (approved geometry/policy)
- reviewed real NativeScorerV1 runtime identity and scorer identity/config/backend receipt
- SF-1C product bridge execution (product context + 4 poses)
- SF-1C ScoringRunApproval and Sf1ExecutionApproval
- SF-1C execution-control defect remediation (C1-C6, 8 documented failures)
- explicit user approval for SF-1C execution scope (1gpk, candidates 159/182/194/231, max 4 calls)

## 파일

- `request-draft.json`: 기계 판독 가능한 비실행 요청 초안과 모든 결속 해시.
- `artifact-pins.json`: selection/SF-1A/SF-1B/SF-1C 산출물 파일 SHA.
- `source-pins.json`: 현재 실행 소스 closure와 Wave14 변경 파일 SHA.
- `runtime-pins.json`: 현재 native/scorer 파일 SHA와 관찰된 build metadata
  (`OBSERVED_NOT_APPROVED`; 검토된 런타임 pin은 아직 없음).
- `budget-and-stop-conditions.json`: 호출 예산, evaluator 회계, 중단 조건 원문.
- `FILE-SHA.tsv`: 이 디렉터리의 파일 SHA 매니페스트.

생성기: `tools/r7/build_sf1c_wave14_request.py` (분자 payload를 열지 않음).
SF-1A/1B/Wave12/13 증거는 수정하지 않았다.
