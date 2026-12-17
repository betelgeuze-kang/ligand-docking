# Wave 21 pre-approval runtime-stage contract (Agent B)

Status: **IMPLEMENTED_STATIC_STAGE_CONTRACT_SYNTHETIC_VALIDATED**.

This document defines the read-only, side-effect-free stage contract
implemented in `tools/r7/sf1c_wave21_runtime_stage_contract.py`. The module
imports only the Python standard library and never imports or executes the
product scorer, native extension, worker, bridge, CASF, docking, or molecular
modules. It reads JSON/bytes, checks SHA-256 links, and validates field
semantics only. Schema and hash checks do **not** establish issuer authority
authenticity and do not grant any approval or execution authority.

## Default paths and frozen historical input

- Historical Wave 19 readiness report (read-only, pinned):
  `r7-evidence/r7-wave19-agent-b-runtime-readiness/runtime-readiness.json`
  SHA-256
  `c64465bf47d6f5d641153ab4fdd065adbb7f8b961e99ba48575ea5d8c1ef9de4`
  (21 rows, evaluator cumulative calls 104).
- Future Wave 21 verification report (must be supplied by the evidence
  producer; Agent B did not create it):
  `r7-evidence/r7-sf1c-wave21-runtime-stages/runtime-stage-verification.json`
- Future Wave 21 pre-approval closure mapping (must be supplied by the
  evidence producer; Agent B did not create it):
  `r7-evidence/r7-sf1c-wave21-runtime-stages/pre-approval-closure-mapping.json`

The Wave 21 follow-up directory and default files remain absent. With no
follow-up files, the real-repository result is `met=false`,
`status="MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE"`, `hash_verified=false`,
`semantic_verified=false`, with all 9 historical item IDs preserved. The
frozen Wave 19 report is never rewritten.

## Historical Wave 19 inventory (exact order, preserved exactly once)

- `UNCONFIRMED_ITEM` (4): `UNCONFIRMED-RUNTIME-IDENTITY`,
  `UNCONFIRMED-SCORER-IDENTITY`, `UNCONFIRMED-WORKER`,
  `UNCONFIRMED-PRODUCT-CONTEXT`.
- `BLOCKING_ITEM` (5): `BLOCKER-01`, `BLOCKER-02`, `BLOCKER-03`,
  `BLOCKER-04`, `BLOCKER-05`.

The four unconfirmed items are classified individually by component. The five
blocking items are split by stage. All 9 IDs remain visible in verification,
mapping, and verification results; none is deleted or marked
`historical_status=PASS`. Follow-up files do not need to carry the historical
`unconfirmed_items`/`blocking_items` lists; if present, those lists are ignored
by the Wave 21 verifier (empty lists are not required).

## Stage model

Stages and exact allowed dependencies:

| stage | allowed dependencies |
| --- | --- |
| `PRE_APPROVAL` | none |
| `REQUEST_GENERATION` | `PRE_APPROVAL` |
| `POST_REQUEST_APPROVAL` | `REQUEST_GENERATION` |
| `POST_EXECUTION` | `POST_REQUEST_APPROVAL` |

`PRE_APPROVAL` must not depend on request generation, approval, or execution.
A circular or changed dependency graph is rejected and fails closed.

Deferred statuses (never `PASS`, `CLOSED`, `CLOSED_PASS`, or `VERIFIED`):

- `REQUEST_GENERATION` component: `DEFERRED_TO_REQUEST_GENERATION`
- `POST_REQUEST_APPROVAL` component: `DEFERRED_TO_APPROVAL`
- `POST_EXECUTION` component: `DEFERRED_TO_POST_EXECUTION`

### Required `PRE_APPROVAL` components (13)

These are the only components required for the Wave 21 pre-approval closure
evaluation (G6). They must all have documented status `PASS` in verification,
with a nonempty `evidence_ref`; a deferred status or any non-`PASS` status is
rejected and cannot produce `met=true`.

| historical item | component | stage |
| --- | --- | --- |
| `UNCONFIRMED-RUNTIME-IDENTITY` | `RUNTIME_IDENTITY_PIN_REVIEW` | `PRE_APPROVAL` |
| `UNCONFIRMED-SCORER-IDENTITY` | `SCORER_IDENTITY_CONFIG_CONTEXT_REVIEW` | `PRE_APPROVAL` |
| `UNCONFIRMED-SCORER-IDENTITY` | `SCORER_BACKEND_RECEIPT_REVIEW` | `PRE_APPROVAL` |
| `UNCONFIRMED-WORKER` | `WORKER_REQUEST_MATERIALIZATION` | `PRE_APPROVAL` |
| `UNCONFIRMED-WORKER` | `WORKER_RUNTIME_IDENTITY_REVIEW` | `PRE_APPROVAL` |
| `UNCONFIRMED-PRODUCT-CONTEXT` | `POCKET_AUTHORITY_REVIEW` | `PRE_APPROVAL` |
| `UNCONFIRMED-PRODUCT-CONTEXT` | `PRODUCT_BRIDGE_AUTHORITY_REVIEW` | `PRE_APPROVAL` |
| `UNCONFIRMED-PRODUCT-CONTEXT` | `PRODUCT_CONTEXT_INPUTS_REVIEW` | `PRE_APPROVAL` |
| `BLOCKER-02` | `RUNTIME_IDENTITY_PRE_APPROVAL` | `PRE_APPROVAL` |
| `BLOCKER-03` | `SCORER_CONFIG_BACKEND_PRE_APPROVAL` | `PRE_APPROVAL` |
| `BLOCKER-03` | `WORKER_REQUEST_SCOPE_PRE_APPROVAL` | `PRE_APPROVAL` |
| `BLOCKER-04` | `PRODUCT_BRIDGE_AUTHORITY_PRE_APPROVAL` | `PRE_APPROVAL` |
| `BLOCKER-05` | `PRODUCTION_BINDING_STORE_IDENTITY` | `PRE_APPROVAL` |

### Deferred components (9, preserved, never pre-approval PASS)

These components are pre-approval-impossible or belong to later stages. They
remain visible in the verification report and mapping with their required
deferred status. They are not preconditions for `met=true`.

| historical item | component | stage | required deferred status |
| --- | --- | --- | --- |
| `UNCONFIRMED-RUNTIME-IDENTITY` | `RUNTIME_SESSION_RECEIPT` | `POST_EXECUTION` | `DEFERRED_TO_POST_EXECUTION` |
| `UNCONFIRMED-SCORER-IDENTITY` | `SCORER_EXECUTION_RECEIPT` | `POST_EXECUTION` | `DEFERRED_TO_POST_EXECUTION` |
| `UNCONFIRMED-WORKER` | `WORKER_EXECUTION_RECEIPT` | `POST_EXECUTION` | `DEFERRED_TO_POST_EXECUTION` |
| `UNCONFIRMED-PRODUCT-CONTEXT` | `PRODUCT_CONTEXT_OUTPUTS` | `POST_EXECUTION` | `DEFERRED_TO_POST_EXECUTION` |
| `BLOCKER-01` | `REQUEST_GENERATION` | `REQUEST_GENERATION` | `DEFERRED_TO_REQUEST_GENERATION` |
| `BLOCKER-01` | `POST_REQUEST_APPROVAL` | `POST_REQUEST_APPROVAL` | `DEFERRED_TO_APPROVAL` |
| `BLOCKER-02` | `REAL_RUNTIME_SESSION_BINDING` | `POST_EXECUTION` | `DEFERRED_TO_POST_EXECUTION` |
| `BLOCKER-04` | `PRODUCT_CONTEXT_MATERIALIZATION_RESULT` | `POST_EXECUTION` | `DEFERRED_TO_POST_EXECUTION` |
| `BLOCKER-05` | `APPROVAL_STORE_BINDING` | `POST_REQUEST_APPROVAL` | `DEFERRED_TO_APPROVAL` |

`BLOCKER-01` is split into request-generation absence and post-request-approval
execution-approval absence, so neither absence is a G6 precondition.
`BLOCKER-05` is split into the pre-approval production binding-store identity
and the post-request-approval approval-store binding.

## Public API

### `verify_pre_approval_runtime_closure(evidence_root, *, readiness_path=None, verification_path=None, mapping_path=None, expected_scope=REAL_EVIDENCE_SCOPE, expected_binding=None, now_utc=None) -> dict[str, Any]`

- `evidence_root`: repository root or fixture root. Explicit file paths may be
  absolute or relative to `evidence_root`; defaults are the paths above.
- `expected_scope`: `REAL_EVIDENCE_SCOPE =
  "REAL_EXTERNAL_EVIDENCE_ONLY"` or `SYNTHETIC_EVIDENCE_SCOPE =
  "SYNTHETIC_TEST_FIXTURE"`. Synthetic evidence is rejected when the expected
  scope is real; every document's `evidence_scope` must equal `expected_scope`
  and its `verification_origin` must match the corresponding origin
  (`REAL_EXTERNAL` or `SYNTHETIC_TEST_FIXTURE`).
- `expected_binding`: mapping with `target_id` (nonempty string),
  `candidate_ids` (list of strings), and `input_identity` (object). It is
  compared with each document's `target_binding` by exact canonical JSON
  equality (sorted object keys, list order preserved, booleans distinguished
  from integers); extra keys are part of the comparison.
- `now_utc`: timezone-aware `datetime` or ISO-8601 string; `None` uses current
  UTC. An invalid/naive timestamp is a semantic error, never an exception.
- The function never raises for missing, malformed, or tampered evidence. It
  returns a structured fail-closed result and does not read/create any real
  approval artifact.

Also public: `stage_component_specs()`, `verify_historical_runtime_readiness(readiness_path)`,
all schema/contract/stage/status/scope constants, and the
`STAGE_COMPONENT_SPECS`/`REQUIRED_PRE_APPROVAL_COMPONENT_IDS`/
`DEFERRED_COMPONENT_IDS`/`HISTORICAL_ITEM_IDS` tables.

## Follow-up file schema

Verification report required header fields:

- `schema`: `r7-sf1c-wave21-runtime-stage-verification/1.0.0`
- `contract`: `r7-sf1c-wave21-runtime-stage-verification-record/1.0.0`
- `schema_version` (preferred) or `version`: `1.0.0`
- `wave`: required; must be the strict integer `21` (missing, boolean, the string `"21"`, and any other value are rejected)
- `evidence_scope`: exactly `expected_scope`
- `verification_origin`: `REAL_EXTERNAL` for real scope,
  `SYNTHETIC_TEST_FIXTURE` for synthetic scope
- `generated_by`: nonempty string
- `no_execution_statement`: nonempty string
- `evaluator_cumulative_calls`: integer `104` (booleans rejected)
- `historical_readiness_sha256`: the frozen Wave 19 SHA-256
- `target_binding`: exact expected binding object
- `stage_dependencies`: exact four-stage dependency object described above
- `items`: all 9 historical items exactly once, in the documented inventory,
  each with `item_id`, `item_kind`, `historical_status`, and `components`.
  Each component has `component_id`, `phase`, `required_for_pre_approval`
  (strict boolean matching the stage specification), `status`, and
  `evidence_ref` (nonempty when verification status is `PASS`).

Mapping required header fields are the same, except:

- `schema`: `r7-sf1c-wave21-pre-approval-closure-mapping/1.0.0`
- `contract`: `r7-sf1c-wave21-pre-approval-closure-mapping-record/1.0.0`
- `verification_sha256`: 64-hex SHA-256 of the actual verification report bytes.

Mapping item/component `phase`, `required_for_pre_approval`, and `status` must
equal the corresponding verification values. All 9 IDs and all 22 components
must be present exactly once in each document; duplicates and unknown/missing
IDs fail closed.

## Verification result contract

`met=true` only when all of the following hold:

- the frozen Wave 19 report is valid and its hash matches the pin;
- verification and mapping files exist, parse as JSON objects, and all hash
  links are valid (`hash_verified`);
- all header, scope/origin, schema/contract/version, expected-binding, stage
  dependency, item/component coverage, status, and mapping-equality semantics
  pass (`semantic_verified`);
- the expected binding is valid and both documents match it
  (`binding_verified`);
- all 13 required `PRE_APPROVAL` components are `PASS` and every deferred
  component carries its required deferred status.

`status` is one of:

- `PRE_APPROVAL_RUNTIME_VERIFIED` (`met=true`);
- `MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE` (default real evidence absent);
- `HISTORICAL_RUNTIME_READINESS_INVALID` (frozen Wave 19 input missing/tampered);
- `PRE_APPROVAL_RUNTIME_VERIFICATION_INVALID` (follow-up package invalid/tampered).

`hash_verified`, `semantic_verified`, and `binding_verified` are separate
fields. A mapping `verification_sha256` mismatch fails hash verification
without invalidating otherwise-valid semantics; a matching/recomputed hash
over semantically invalid content fails semantics without falsely reporting it
as a hash failure. `hash_errors`, `semantic_errors`, and combined `errors` are
returned separately. `issuer_authority_verified` is always `false`, with an
explicit authenticity note.

Result keys include all lead-requested/alias fields: `met`, `status`,
`hash_verified`, `semantic_verified`, `binding_verified`,
`historical_readiness_sha256`, `historical_item_ids`, `historical_items`,
`historical_items_preserved_once`, `historical_closure_status`,
`required_pre_approval_component_ids`, `required_pre_approval_components`,
`deferred_component_ids`, `deferred_components` (with `expected_status`),
`deferred_component_statuses`, `missing_item_ids`, `missing_component_ids`,
`mapping_missing_item_ids`, `mapping_missing_component_ids`,
`missing_followup_files`, `pre_approval_components_met`,
`required_pre_approval_components_met`,
`failed_required_pre_approval_component_ids`, `errors`, `hash_errors`,
`semantic_errors`, `stage_dependencies`, `stage_dependencies_valid`,
`evaluator_cumulative_calls`, `now_utc`, `verification_sha256`,
`mapping_sha256`, and `execution_approval_required_for_pre_approval=false`,
`request_generation_required_for_pre_approval=false`.

Missing Wave 21 evidence returns `met=false`, `status` missing, the full 9-item
inventory, required components as `MISSING`, deferred components with expected
deferred statuses, and `errors=[]` (no fabricated expected-binding error).

## Fail-closed validation coverage (synthetic test evidence)

The targeted test suite covers: untouched frozen Wave 19 hash; missing and
duplicate historical IDs; missing/duplicate components; deferred component
claimed `PASS`/`CLOSED` in verification or mapping; post-approval component
moved into `PRE_APPROVAL`; circular and wrong stage dependencies; invalid
schema/contract/version/wave; wrong scope/origin; invalid/missing expected
binding; target-binding mismatch; mapping verification-hash mismatch
(hash-only); semantic tamper with recomputed hash (semantic-only); required
component non-`PASS` or deferred as pre-approval; invalid deferred status in
the wrong phase/wrong phase/required flag; invalid JSON; unreadable/invalid
metadata; timestamp/no-execution validation; one-of-two follow-up missing;
historical deferred items never silently closed; and empty historical lists in
follow-up files not required.

## Integration notes for MAIN

- Call `verify_pre_approval_runtime_closure` with the caller-owned
  `expected_scope` and `expected_binding`; use `SYNTHETIC_EVIDENCE_SCOPE` only
  for temporary contract fixtures and `REAL_EVIDENCE_SCOPE` only for real
  Wave 21 evidence that is produced separately under authority.
- No SF-1C request or execution approval is required for this pre-approval
  evaluation. Request-generation and post-request-approval components stay
  deferred and visible; the verifier never asks for approval IDs or an
  approval artifact.
- New files only: the tool, the targeted test, and the Wave 21 Agent B
  evidence directory. Frozen Wave 14–20 evidence, the Wave 19 readiness report,
  sources, and existing tests were read-only.
