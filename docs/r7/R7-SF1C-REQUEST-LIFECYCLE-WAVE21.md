# R7 SF-1C Request Lifecycle — Wave 21

## Scope

Wave 21 implements the Wave 20 review corrections as static, synthetic-only software:

1. Removes the remaining runtime-closure approval cycle by preserving all nine historical
   Wave 19 readiness items while separating pre-approval components from request-generation,
   post-request-approval, and post-execution components.
2. Classifies the nine open data-contract findings into pre-approval and deferred evidence
   stages. Pre-approval G6 requires exactly seven findings / twelve evidence records; the
   two deferred findings (`WORKER-REQUEST-001`, `PRODUCT-INTEGRATION-001`) are never
   PASS/CLOSED before their required stage and are not accepted in the pre-approval
   external-evidence manifest.
3. Generates a `READY_FOR_APPROVAL` request package from complete pre-approval evidence
   without requiring an SF-1C request, execution approval, or execution result. The
   generator never emits `APPROVED`; approval remains a separate explicit process with
   its own evidence, and execution remains `NOT_AUTHORIZED`.

No real external evidence, approval, native/scorer/worker call, docking, molecular
calculation, or evaluator call was performed. Cumulative evaluator calls remain 104.

## Source and evidence

- `tools/r7/sf1c_wave21_evidence_stage_contract.py`: Agent A stage-classification and
  external-evidence verification contract (7 pre-approval findings / 12 records; 2 deferred
  findings; preserves Wave 20 record/manifest schema).
- `tools/r7/sf1c_wave21_runtime_stage_contract.py`: Agent B pre-approval runtime-closure
  contract (9 preserved historical items; 13 PRE_APPROVAL components; 9 preserved
  deferred components; historical readiness pinned read-only at
  `c64465bf47d6f5d641153ab4fdd065adbb7f8b961e99ba48575ea5d8c1ef9de4`).
- `tools/r7/sf1c_wave21_request_lifecycle.py`: Main lifecycle integration, review-intake
  binding, G6 assembly, request-package generation and evidence writer.
- `wave20-final-review-intake.json` under
  `r7-evidence/r7-sf1c-wave21-request-lifecycle/`: read-only intake of the Wave 20 final
  independent review with the four supporting Wave 20 evidence hashes.

## Lifecycle model

Wallet states remain `DRAFT_BLOCKED -> READY_FOR_APPROVAL -> APPROVED -> CONSUMED ->
COMPLETED | REVIEW_REQUIRED`. Generation conditions G1–G3 bind the frozen Wave 14 request,
Wave 16 stale revalidation, and the Wave 20 review intake; G4/G5 bind the latest Wave 18
data-contract classification and Wave 19 closure criteria; G6 requires pre-approval
external evidence and pre-approval runtime closure only.

Approval conditions A1–A5 are separate and are never evaluated or granted by the static
lifecycle tool. A generated request package is `READY_FOR_APPROVAL` with
`approval_issued=false` and `execution_authorized=false`; `READY_FOR_APPROVAL -> APPROVED`
requires explicit approval evidence and is not implemented as an automatic transition.

## Current real-repository state

- State: `DRAFT_BLOCKED`.
- G1–G5: met. G6: blocked (`BLOCKED_EXTERNAL_EVIDENCE_NOT_VALID`).
- External evidence: `MISSING_REAL_EXTERNAL_EVIDENCE`.
- Runtime closure: `MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE`.
- Request package: not generated. Approval issued: false. Execution authorized: false.
- SF-1C real scoring and execution approval: `NOT_AUTHORIZED`. SF-1B additional
  reentry: `PROHIBITED`. R7-1C / R8 / Production: `HOLD`.
- Cumulative evaluator calls: 104.

## Verification boundary

Wave 21 verifies recorded-contract integrity (`HASH_VERIFIED` / `SEMANTIC_VERIFIED` in
the Wave 20 review vocabulary), not the authority of an issuer or scientific validity.
No credentials, approval artifacts, or scientific inputs are fabricated. Real external
evidence must be supplied separately; the nine open items remain open until their
item-specific closure criteria are met. Both generation and validation reject request
packages placed inside historical Wave 14–20 evidence directories; runtime verification
and mapping documents require an explicit integer `wave: 21`.

## Commands

```bash
python3 tools/r7/sf1c_wave21_request_lifecycle.py --summary
python3 tools/r7/sf1c_wave21_request_lifecycle.py --write-evidence
python3 -m pytest tests/unit/test_r7_wave21_request_lifecycle.py \
  tests/unit/test_r7_wave21_evidence_stage_contract.py \
  tests/unit/test_r7_wave21_runtime_stage_contract.py -q
```
