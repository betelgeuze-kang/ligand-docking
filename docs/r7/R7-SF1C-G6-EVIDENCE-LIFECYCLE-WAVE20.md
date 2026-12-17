# Wave 20 SF-1C G6 Evidence and Request Lifecycle Contract

Wave 20 closes the two verifier gaps found in the Wave 19 independent review
without changing any Wave 14–19 evidence or creating real external evidence.

## Scope

- This is a static and synthetic software contract. It authorizes no SF-1C
  execution, real scoring, native call, worker call, docking, molecular
  calculation or evaluator call. Cumulative evaluator calls remain `104`.
- The Wave 19 runtime-readiness report stays a frozen blocked snapshot. Wave 20
  adds a separate, versioned follow-up verification and closure mapping.
- Real external evidence is absent. The real worktree remains `DRAFT_BLOCKED`
  with only G6 unmet; no Wave 20 request package exists and no execution
  approval has been issued.

## G6 is a composite gate

G6 requires both current contracts to pass:

1. **External evidence semantics**
   (`tools/r7/sf1c_wave20_g6_evidence_contract.py`, Agent A):
   - validates the required schema/version and the exact set of open finding
     IDs from the Wave 18 data contract (default: all nine; MAIN explicitly
     passes `deferred_finding_ids=("PRODUCT-INTEGRATION-001",)` so pre-approval
     G6 validates the remaining eight blockers / fourteen evidence records);
   - requires each pre-approval finding's exact evidence class set, exact
     approval scope set, explicit `APPROVED` status, `PRE_APPROVAL` phase,
     `PASS` verdict, target/candidate/input-identity binding, evidence origin
     matching the scope, and inclusive validity window with strict
     `revoked=False`;
   - validates receipts, manifest structure, file hashes, and semantic content
     separately, so a matching SHA never by itself establishes validity;
   - rejects synthetic-origin evidence when real scope is required, rejects
     post-execution evidence for pre-approval closure, and rejects a
     pre-approval manifest that includes evidence for the deferred
     `PRODUCT-INTEGRATION-001` finding;
2. **Runtime closure linkage**
   (`tools/r7/sf1c_wave20_runtime_closure_contract.py`, Agent B):
   - pins the historical Wave 19 readiness block and validates its 21-row
     inventory without mutating it;
   - requires separate follow-up verification records, receipts, and an
     explicit closure mapping that links every historical unconfirmed/blocking
     item to `PASS` evidence with matching target binding, scope, origin and
     validity;
   - keeps the historical Wave 19 readiness report frozen with its four
     unconfirmed and five blocking rows; a future closed state is represented
     only by the separately pinned follow-up verification and closure mapping,
     never by rewriting the historical report;
   - distinguishes hash failure from semantic failure and rejects incomplete,
     duplicated, unknown, unapproved or non-`PASS` closures.

MAIN (`tools/r7/sf1c_wave20_request_lifecycle.py`) binds the Wave 19 final
review intake, Wave 18 data contract, Wave 19 closure criteria and runtime
readiness, then requires both G6 components. Missing real evidence yields a
structured blocked result, never a pass. Hash mismatches and semantic failures
remain separately visible in the evidence output.

## Request generation and approval phase

Generation conditions G1–G6 are evaluated independently of approval conditions
A1–A5. A synthetic fixture may generate a `READY_FOR_APPROVAL` request package
only outside the real repository when all G1–G6 hold. The generated package
contains `approval_issued: false`, `execution_authorized: false`,
`single_use: true`, exact input hashes, live contract/source pins, the six
generation-condition records, and phase boundaries. Existing request output is
never overwritten. Real repository generation is refused while G6 is unmet.

Evidence required before approval is separated from evidence that can only be
produced after execution. `PRODUCT-INTEGRATION-001` closure criteria require
an authorized run and persisted `ProductBridgeResult`, so it is excluded from
pre-approval G6 (the verifier accepts an optional deferred-finding list while
preserving the default all-nine behavior), recorded as post-execution deferred
in every report, and cannot satisfy pre-approval G6. G6 therefore consists of
the eight remaining blockers' semantically valid external evidence plus
closure of the nine historical runtime inventory items. The data contract
continues to record 8 blockers + 1 gap; no finding is closed. The historical
Wave 14 request remains frozen, stale and non-executable.

## Verification

- Wave 20 real-worktree tool run: `DRAFT_BLOCKED`, G6 unmet
  (`BLOCKED_EXTERNAL_EVIDENCE_NOT_VALID`), no request package, no approval, no
  execution.
- Wave 20 test suites: MAIN `test_r7_wave20_request_lifecycle.py` 13 passed,
  Agent A `test_r7_wave20_g6_evidence_contract.py` 82 passed, Agent B
  `test_r7_wave20_runtime_closure_contract.py` 42 passed and Agent C
  `test_r7_wave20_independent_qa.py` 145 parametrized cases passed (31 test
  functions). Total Wave 20 new tests: 282 passed. Targeted Wave 19 + Wave 20
  suites (8 files): 339 passed in 9.60 s. Synthetic fixtures exercise eight
  pre-approval findings with `PRODUCT-INTEGRATION-001` deferred, nine
  historical runtime closures and fresh-output isolation from historical
  Wave 14–19 evidence directories.
- Full R7 regression (`tests/unit/test_r7*.py` + `tests/integration/test_r7*.py`):
  2465 passed, 1 skipped, 2 warnings in 146.54 s, exit 0.
- Wave 14–19 evidence is read-only. The Wave 20 baseline has 511 entries,
  sha256 `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`,
  and remains unchanged. New Wave 20 files are additive only.

## Files

- `tools/r7/sf1c_wave20_request_lifecycle.py`
- `tools/r7/sf1c_wave20_g6_evidence_contract.py`
- `tools/r7/sf1c_wave20_runtime_closure_contract.py`
- `tests/unit/test_r7_wave20_request_lifecycle.py`
- `tests/unit/test_r7_wave20_g6_evidence_contract.py`
- `tests/unit/test_r7_wave20_runtime_closure_contract.py`

Source SHA-256 pins at the time of this document:

| File | SHA-256 |
|---|---|
| `sf1c_wave20_request_lifecycle.py` | `938dea4ba8e866d0dbe2139dbee03fd095a949d8f59add9a75a1598774048d7a` |
| `sf1c_wave20_g6_evidence_contract.py` | `654aff32957fe088999f917e7d5fb2dd8476652e3378c2b8ad0ad1df6b06c29c` |
| `sf1c_wave20_runtime_closure_contract.py` | `e16d1f860aaf37136255dd9022112070d1c9857598e6a50dc93e3ddf88e6c16d` |
| `test_r7_wave20_request_lifecycle.py` | `0097f87730629c66efd933e4cd979ca22d4ad697221c760ecc667682f0e66c7e` |
| `test_r7_wave20_g6_evidence_contract.py` | `51574aaa3ecb652fde7d3a24a2f7e0cfc2e8c474b64cfb36c5a255d5c91e10b2` |
| `test_r7_wave20_runtime_closure_contract.py` | `4f9ce53b825a098b065c98e0582146ead6a7ce49cd4b3be7dc49a61c2480a94d` |
| `test_r7_wave20_independent_qa.py` | `9a798f679108cba960ca1ef978f566bc665b6f97e7b9561cf9c509e2d10c01cd` |
