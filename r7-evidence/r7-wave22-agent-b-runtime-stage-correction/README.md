# Wave 22 Agent B — runtime-stage contract correction evidence

Status: **IMPLEMENTED_STATIC_STAGE_CORRECTION_SYNTHETIC_VALIDATED**.

## Scope

Wave 22 applies the minimal correction to the Wave 21 pre-approval runtime-stage
contract. `WORKER_REQUEST_MATERIALIZATION` is moved from `PRE_APPROVAL`
(`required_for_pre_approval=true`) to `REQUEST_GENERATION`
(`required_for_pre_approval=false`), removing the circular requirement to store
a complete worker request body before request approval. It is a
request-generation artifact and does not grant execution authority.

`WORKER_REQUEST_SCOPE_PRE_APPROVAL` remains a required `PRE_APPROVAL`
component and is limited to worker request schema and input-scope review.
Worker runtime identity review remains `PRE_APPROVAL` required as well.

The stage model now has 22 components: 12 pre-approval-required components and
10 deferred components. All 9 historical Wave 19 item IDs are preserved
exactly once; no historical item is deleted or promoted to `PASS`.

Frozen Wave 21 source, tests, and evidence, Wave 14–21 evidence, the Wave 19
readiness report, and the Wave 22 baseline manifest were read only and were
not modified.

## Owned files

- `tools/r7/sf1c_wave22_runtime_stage_contract.py`
- `tests/unit/test_r7_wave22_runtime_stage_contract.py`
- `r7-evidence/r7-wave22-agent-b-runtime-stage-correction/**`

## Wave 22 contract for MAIN integration

Public callable and exported constants (all module-level):

- `verify_pre_approval_runtime_closure(evidence_root, *, readiness_path=None, verification_path=None, mapping_path=None, expected_scope=REAL_EVIDENCE_SCOPE, expected_binding=None, now_utc=None)`
- `verify_historical_runtime_readiness(readiness_path)`
- `stage_component_specs()`
- `REQUIRED_PRE_APPROVAL_COMPONENT_IDS` — 12 component IDs
- `DEFERRED_COMPONENT_IDS` — 10 component IDs
- `STAGE_COMPONENT_SPECS`, `COMPONENT_SPEC_BY_ID`, `EXPECTED_COMPONENT_IDS_BY_ITEM`
- `HISTORICAL_ITEM_IDS` — all 9 historical items
- `HISTORICAL_READINESS_SHA256` — pinned Wave 19 readiness digest
- `VERIFICATION_SCHEMA`, `VERIFICATION_CONTRACT`
- `MAPPING_SCHEMA`, `MAPPING_CONTRACT`
- `RESULT_SCHEMA`, `RESULT_CONTRACT`
- `DEFAULT_VERIFICATION_REL`, `DEFAULT_MAPPING_REL`

Wave 22 identifiers:

- verification schema: `r7-sf1c-wave22-runtime-stage-verification/1.0.0`
- verification contract: `r7-sf1c-wave22-runtime-stage-verification-record/1.0.0`
- mapping schema: `r7-sf1c-wave22-pre-approval-closure-mapping/1.0.0`
- mapping contract: `r7-sf1c-wave22-pre-approval-closure-mapping-record/1.0.0`
- result schema: `r7-sf1c-wave22-pre-approval-runtime-verification/1.0.0`
- result contract: `r7-sf1c-wave22-pre-approval-runtime-verification-record/1.0.0`

Default output paths:

- `r7-evidence/r7-sf1c-wave22-runtime-stages/runtime-stage-verification.json`
- `r7-evidence/r7-sf1c-wave22-runtime-stages/pre-approval-closure-mapping.json`

The existing fail-closed checks and binding schema contract are preserved:
schema/contract/version strict `wave` integer 22, expected scope and binding,
stage dependency chain, component phase/required/status consistency, deferred
components cannot claim `PASS`/`CLOSED`, pre-approval components cannot be
deferred, mapping/verification digest binding, historical report pin, and
structured missing-evidence results without exceptions or side effects.
`hash_verified`, `semantic_verified`, and `binding_verified` remain separate,
and schema checks do not establish issuer authority authenticity.

## Validation summary

- Test command: `python3 -m pytest -q tests/unit/test_r7_wave22_runtime_stage_contract.py`
- Test result: **48 passed**, 0 failed, 0 skipped (`test-run.log`).
- Historical Wave 19 readiness report:
  `sha256=c64465bf47d6f5d641153ab4fdd065adbb7f8b961e99ba48575ea5d8c1ef9de4`,
  valid, pinned hash match.
- Wave 22 baseline manifest:
  `sha256=14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`,
  511 entries, 0 mismatches.
- Real repository default follow-up: `met=false`,
  `status=MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE`, all 9 historical items
  preserved, 12 required pre-approval components `MISSING`, 10 deferred
  components preserved with deferred statuses, `errors=[]`.
- Synthetic temporary fixture validation: `met=true`,
  `status=PRE_APPROVAL_RUNTIME_VERIFIED`, `hash_verified=true`,
  `semantic_verified=true`, `binding_verified=true`, `errors=[]`,
  `WORKER_REQUEST_MATERIALIZATION` status `DEFERRED_TO_REQUEST_GENERATION`.
  The fixture was created only in a temporary directory and was deleted after
  validation; no real Wave 22 evidence package or default output directory was
  created.

See `validation-report.json` for the machine-readable synthetic validation
report and `test-run.log` for the test output. No scorer, native extension,
worker, bridge, CASF, docking, molecular, or evaluator path was executed;
evaluator cumulative calls remain 104.
