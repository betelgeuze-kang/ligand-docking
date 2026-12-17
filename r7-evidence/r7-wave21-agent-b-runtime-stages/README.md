# Wave 21 Agent B — pre-approval runtime-stage contract evidence

Status: **IMPLEMENTED_STATIC_STAGE_CONTRACT_SYNTHETIC_VALIDATED**.

## Scope

Agent B implemented the Wave 21 pre-approval runtime-stage contract as a
read-only, side-effect-free verifier. It preserves the frozen Wave 19
runtime-readiness report and classifies all 9 historical unresolved items
into component phases: only components obtainable before SF-1C request approval
are required for pre-approval (G6); request-generation, approval, and execution
components remain explicitly deferred. It does not execute a scorer, native
extension, worker, bridge, CASF, docking, molecular computation, or evaluator
path, and it did not create any default real Wave 21 follow-up evidence.

Owned files (only these were created/edited):

- `tools/r7/sf1c_wave21_runtime_stage_contract.py`
- `tests/unit/test_r7_wave21_runtime_stage_contract.py`
- `r7-evidence/r7-wave21-agent-b-runtime-stages/**`

Frozen Wave 14–20 evidence, the Wave 19 readiness report, existing source, and
existing tests were not modified. The default real Wave 21 follow-up paths
`r7-evidence/r7-sf1c-wave21-runtime-stages/runtime-stage-verification.json`,
`r7-evidence/r7-sf1c-wave21-runtime-stages/pre-approval-closure-mapping.json`,
and their parent directory were intentionally not created.

## Result summary

- `tests/unit/test_r7_wave21_runtime_stage_contract.py`: **47 passed**, 0
  failed, 0 skipped (see `test-run.log`).
- Frozen Wave 19 readiness report:
  `sha256=c64465bf47d6f5d641153ab4fdd065adbb7f8b961e99ba48575ea5d8c1ef9de4`,
  `valid=true`, `hash_matches_pinned=true`, evaluator cumulative calls 104,
  21 rows, exact 9-item historical inventory (4 unconfirmed + 5 blocking).
- Wave 21 baseline manifest: **511/511** entries match (0 mismatches),
  manifest SHA-256
  `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`.
- Real repository default follow-up result: `met=false`,
  `status=MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE`, `hash_verified=false`,
  `semantic_verified=false`, all 9 historical items preserved, 13 required
  pre-approval components reported `MISSING`, 9 deferred components preserved
  with deferred statuses, no exception, `errors=[]`.
- Synthetic fixture (temporary directory only): `met=true`,
  `status=PRE_APPROVAL_RUNTIME_VERIFIED`, `hash_verified=true`,
  `semantic_verified=true`, `binding_verified=true`, all 9 historical IDs
  preserved, all 13 required pre-approval components `PASS`, all 9 deferred
  components with their required deferred statuses, no errors. This is
  synthetic contract validation only, not real Wave 21 closure evidence.

## Stage and classification summary

Exact tables are in `runtime-stage-contract.md`; the normative constants are
exported by the tool.

- Preserved historical IDs: `UNCONFIRMED-RUNTIME-IDENTITY`,
  `UNCONFIRMED-SCORER-IDENTITY`, `UNCONFIRMED-WORKER`,
  `UNCONFIRMED-PRODUCT-CONTEXT`, `BLOCKER-01`, `BLOCKER-02`, `BLOCKER-03`,
  `BLOCKER-04`, `BLOCKER-05` (each exactly once, never marked `PASS`).
- `BLOCKER-01` splits into `REQUEST_GENERATION` (`DEFERRED_TO_REQUEST_GENERATION`;
  not a G6 precondition) and `POST_REQUEST_APPROVAL` (`DEFERRED_TO_APPROVAL`).
- `BLOCKER-05` splits into `PRODUCTION_BINDING_STORE_IDENTITY` (pre-approval)
  and `APPROVAL_STORE_BINDING` (`DEFERRED_TO_APPROVAL`).
- Pre-approval components (13): `RUNTIME_IDENTITY_PIN_REVIEW`,
  `SCORER_IDENTITY_CONFIG_CONTEXT_REVIEW`, `SCORER_BACKEND_RECEIPT_REVIEW`,
  `WORKER_REQUEST_MATERIALIZATION`, `WORKER_RUNTIME_IDENTITY_REVIEW`,
  `POCKET_AUTHORITY_REVIEW`, `PRODUCT_BRIDGE_AUTHORITY_REVIEW`,
  `PRODUCT_CONTEXT_INPUTS_REVIEW`, `RUNTIME_IDENTITY_PRE_APPROVAL`,
  `SCORER_CONFIG_BACKEND_PRE_APPROVAL`, `WORKER_REQUEST_SCOPE_PRE_APPROVAL`,
  `PRODUCT_BRIDGE_AUTHORITY_PRE_APPROVAL`, `PRODUCTION_BINDING_STORE_IDENTITY`.
- Deferred components (9): execution receipts/context outputs
  (`RUNTIME_SESSION_RECEIPT`, `SCORER_EXECUTION_RECEIPT`,
  `WORKER_EXECUTION_RECEIPT`, `PRODUCT_CONTEXT_OUTPUTS`,
  `REAL_RUNTIME_SESSION_BINDING`, `PRODUCT_CONTEXT_MATERIALIZATION_RESULT`)
  stay `DEFERRED_TO_POST_EXECUTION`; request generation stays
  `DEFERRED_TO_REQUEST_GENERATION`; post-request approval items
  (`POST_REQUEST_APPROVAL`, `APPROVAL_STORE_BINDING`) stay
  `DEFERRED_TO_APPROVAL`.

## Contract summary for MAIN integration

Exact API and schema details are in `runtime-stage-contract.md`.

- Entry point: `verify_pre_approval_runtime_closure(evidence_root, *,
  readiness_path=None, verification_path=None, mapping_path=None,
  expected_scope=REAL_EVIDENCE_SCOPE, expected_binding=None, now_utc=None)`.
  It returns a structured fail-closed result and never raises for missing,
  malformed, or tampered evidence.
- Scope constants: `REAL_EVIDENCE_SCOPE = "REAL_EXTERNAL_EVIDENCE_ONLY"`,
  `SYNTHETIC_EVIDENCE_SCOPE = "SYNTHETIC_TEST_FIXTURE"`; origin values are
  `REAL_EXTERNAL` and `SYNTHETIC_TEST_FIXTURE`. Synthetic evidence never
  satisfies the real expected scope.
- `expected_binding` requires `target_id` (nonempty string), `candidate_ids`
  (list of strings), and `input_identity` (object); it is compared by exact
  canonical JSON equality against both follow-up documents.
- Result keys include `met`, `status`, `hash_verified`, `semantic_verified`,
  `binding_verified`, `historical_item_ids`, `historical_items`,
  `required_pre_approval_components`, `deferred_components`,
  `deferred_component_statuses`, `missing_item_ids`, `missing_component_ids`,
  `errors`, `hash_errors`, `semantic_errors`, `stage_dependencies_valid`,
  `issuer_authority_verified=false` and related fields listed in the contract
  document.
- The pre-approval evaluation never requires an SF-1C request or execution
  approval. Request-generation and post-request-approval components are
  deferred and reported separately; no approval IDs are required or read.
- Missing default Wave 21 evidence returns `met=false`,
  `status=MISSING_PRE_APPROVAL_RUNTIME_EVIDENCE`, and `errors=[]`; tampered
  evidence returns `status=PRE_APPROVAL_RUNTIME_VERIFICATION_INVALID` with
  separate hash/semantic errors. A changed/missing frozen Wave 19 report
  returns `status=HISTORICAL_RUNTIME_READINESS_INVALID`.
- `hash_verified` and `semantic_verified` are separate: a mapping
  `verification_sha256` mismatch fails hashes without invalidating otherwise
  valid semantics; a resealed matching hash over invalid semantics fails
  semantics without falsely reporting a hash mismatch.
- Schema/hash checks do not establish issuer authority authenticity and grant
  no approval or execution authority.

## Evidence files

- `runtime-stage-contract.md` — normative stage/component and schema/API
  contract documentation
- `validation-report.json` — real-repository missing result, synthetic
  positive validation, frozen historical/baseline hashes and test summary
- `test-run.log` — exact targeted pytest run output
- `no-execution-statement.md` — execution boundary statement
- `FILE-SHA.tsv` — tab-separated manifest (header plus data rows, all fields
  tab-separated) covering the tool, tests, and evidence files listed here
  (manifest excludes itself)
