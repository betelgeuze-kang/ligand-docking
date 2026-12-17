# R7 SF-1C Request Lifecycle — Wave 22

## Scope

Wave 22 closes the Wave 21 review correction with minimal, static, synthetic-only changes:

1. Aligns worker-request materialization across the external-evidence contract, the
   runtime-closure contract, and the integrated lifecycle. The complete worker request
   body is a `REQUEST_GENERATION` artifact (deferred, not required for pre-approval
   evidence); only the pre-approval worker-request schema/input-scope review remains
   `PRE_APPROVAL`. The generated request is not an execution authorization.
2. Preserves all nine historical Wave 19 runtime-readiness items and all 22 runtime
   components (12 required pre-approval, 10 deferred). No historical item is deleted,
   promoted to PASS, or dropped from the mapping.
3. Retains the Wave 20/21 split between pre-approval evidence, request generation,
   post-request approval, post-execution evidence, and separate execution authority.
4. Generates a `READY_FOR_APPROVAL` request package only when G1–G6 are met, never
   `APPROVED`, and records a fail-closed `DRAFT_BLOCKED` state while real external
   evidence is absent.

No real external evidence, approval, native/scorer/worker call, docking, molecular
calculation, or evaluator call was performed. Cumulative evaluator calls remain 104.
Wave 14–21 evidence and source remain unchanged.

## Source and evidence

- `tools/r7/sf1c_wave21_evidence_stage_contract.py`: existing external-evidence stage
  validator (7 pre-approval findings / 12 evidence records; defers
  `WORKER-REQUEST-001` and `PRODUCT-INTEGRATION-001`).
- `tools/r7/sf1c_wave22_runtime_stage_contract.py`: Wave 22 runtime-closure contract
  (historical 9 items; 22 components = 12 pre-approval required + 10 deferred;
  `WORKER_REQUEST_MATERIALIZATION` is `REQUEST_GENERATION`,
  `required_for_pre_approval=false`, status `DEFERRED_TO_REQUEST_GENERATION`).
- `tools/r7/sf1c_wave22_request_lifecycle.py`: integrated Wave 22 lifecycle, review-intake
  binding, G6 assembly, request generation, and evidence writer.
- `r7-evidence/r7-sf1c-wave22-request-lifecycle/wave21-final-review-intake.json`: read-only
  intake of the Wave 21 final independent review including four Wave 21 supporting evidence
  hashes.
- `tools/r7/sf1c_wave22_evidence_runtime_mapping.py` and
  `r7-evidence/r7-wave22-agent-a-stage-mapping/`: Agent A evidence↔runtime stage mapping
  verification (written to a separate evidence directory).

## Lifecycle model

States remain `DRAFT_BLOCKED -> READY_FOR_APPROVAL -> APPROVED -> CONSUMED ->
COMPLETED | REVIEW_REQUIRED`. Generation conditions G1–G5 bind the frozen Wave 14 request,
Wave 16 revalidation, the Wave 21 final review intake, the latest Wave 18 data-contract
classification, and Wave 19 closure criteria. G6 requires only pre-approval external
evidence (7 findings / 12 records) and pre-approval runtime closure (9 preserved historical
items, 12 required components), without requiring worker request body materialization or
any SF-1C request, execution approval, or execution result.

Approval conditions are separate and are never evaluated or granted by this static tool.
A generated package is `READY_FOR_APPROVAL` with `approval_issued=false` and
`execution_authorized=false`; `READY_FOR_APPROVAL -> APPROVED` requires explicit approval
evidence and remains unimplemented as an automatic transition.

## Stage alignment (Wave 21 P0 correction)

| Contract area | Worker request body creation | Worker request approval/execution |
|---|---|---|
| Agent A external-evidence stage contract | `REQUEST_GENERATION` (deferred) | `POST_REQUEST_APPROVAL` / `POST_EXECUTION` as recorded |
| Agent B runtime component `WORKER_REQUEST_MATERIALIZATION` | `REQUEST_GENERATION`, `required_for_pre_approval=false` | not required before approval |
| MAIN integrated lifecycle | `REQUEST_GENERATION` in phase boundaries | generated request is not approval/execution authority |

`WORKER_REQUEST_SCOPE_PRE_APPROVAL` remains a `PRE_APPROVAL` required component, limited to
worker request schema and input-scope review. `WORKER_RUNTIME_IDENTITY_REVIEW` also remains
`PRE_APPROVAL` required. The materialization component is never used as a pre-approval gate
and is never claimed as PASS before its stage.

## Current real-repository state

- State: `DRAFT_BLOCKED`; request package: absent; approval issued: false; execution
  authorized: false.
- G1–G5 met. G6 blocked: `BLOCKED_EXTERNAL_EVIDENCE_NOT_VALID`.
- External evidence: `MISSING_REAL_EXTERNAL_EVIDENCE` (7 findings / 12 records required).
- Runtime closure: `MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE` (9 historical items, 12 required
  pre-approval components, 10 deferred components).
- Request generator: `IMPLEMENTED_BLOCKED_BY_GENERATION_CONDITIONS`.
- Phase boundaries: `circular_dependency_introduced=false`,
  `historical_items_preserved=true`, `historical_deferred_never_pass=true`,
  `worker_request_materialization.phase=REQUEST_GENERATION`,
  `required_for_pre_approval=false`, `used_as_pre_approval_gate=false`.
- Gates: `sf1c_real_scoring=NOT_AUTHORIZED`, `sf1c_execution_approval=NOT_AUTHORIZED`,
  `sf1b_additional_reentry=PROHIBITED`, `production=HOLD`, `r7_1c_docking=HOLD`,
  `r8_scoring=HOLD`, cumulative evaluator calls 104.

## Verification boundary

Wave 22 verifies record/contract integrity (`HASH_VERIFIED` / `SEMANTIC_VERIFIED` in the
Wave 20 vocabulary), not issuer authority or scientific validity. No real evidence or
approval artifact is fabricated. Source and test bytes are pinned by SHA-256 after final
edits; the pinned Wave 19 historical readiness remains read-only. The Wave 22 baseline is
unchanged at 511/511 entries with manifest SHA-256
`14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`.

## Commands

```bash
python3 tools/r7/sf1c_wave22_request_lifecycle.py --summary
python3 tools/r7/sf1c_wave22_request_lifecycle.py --write-evidence
python3 -m pytest tests/unit/test_r7_wave22_request_lifecycle.py \
  tests/unit/test_r7_wave22_runtime_stage_contract.py \
  tests/unit/test_r7_wave21_evidence_stage_contract.py -q
```

## Source and test pins (Wave 22 final bytes)

- `tools/r7/sf1c_wave21_evidence_stage_contract.py`: `92706653c263de7d0a49d2e63e832b2eb54f95298fc39b29855d886f8ff8a499`
- `tools/r7/sf1c_wave22_evidence_runtime_mapping.py`: `d57ebba1c11fa1484239129e438d1d89e72adaa05d2b8069e49d0677afbabdea`
- `tools/r7/sf1c_wave22_runtime_stage_contract.py`: `032935d2c21e2c090ecd084f57243edc399d9f37c0b831a45ca474b7b4484f8f`
- `tools/r7/sf1c_wave22_request_lifecycle.py`: `03593a7513d9a49b22efdf9756b560c0d5178bc99edfb17ec461c4852250ea6d`
- `tests/unit/test_r7_wave22_runtime_stage_contract.py`: `064e03173c0404a9cf6f0db63ed4a8939b2e0ae0e0cfa8b092a7809fd3e83abf`
- `tests/unit/test_r7_wave22_request_lifecycle.py`: `9073f0658f5c21852c591ab7dbde569e1952351ba88f48be8ce48e6e11820ca2`
- `tests/unit/test_r7_wave22_cross_stage_qa.py`: `0f336c7f9942c72c024772a96d06de5757f53423759f0e7eb78cd8645e4cbf4c`
