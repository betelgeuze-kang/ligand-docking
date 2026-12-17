# R7-SF External Scorer Interface (Wave 2, synthetic + dry-run only)

- Status: implementation contract and interface review for the R7-SF Wave 2
  external scoring bridge.
- Contract versions:
  - `r7-sf-external-candidate-ingestion/1.0.0`
  - `r7-sf-external-scorer-connector/1.0.0`
  - `r7-sf-external-scorer-dry-run/1.0.0`
  - `r7-sf-chemistry-pose-scorer-v1-interface-facts/1.0.0`
  - plus the Wave 1 contracts archived in
    [R7-SF-EXTERNAL-SCORING-CONTRACT.md](R7-SF-EXTERNAL-SCORING-CONTRACT.md).
- Scope: (1) bridge source-bound decoded candidates into the Wave 1 adapter input,
  (2) define a shared-context factory/registry, (3) connect the shared context to
  the real `ChemistryPoseScorerV1` **interface** without calling it, (4) carry
  backend/config/failure identities into score records, (5) provide mismatch
  helpers and an end-to-end dry-run.
- **Safety boundary:** this wave performs no scoring. No `NativeScorerV1` and no
  `ChemistryPoseScorerV1` instance is constructed or invoked. No real CASF input
  is read. The dry-run is not an approval for real scorer calls, production
  activation, docking, or minimization.

## 1. Wave 2 additions and the frozen scorer interface

The connector wraps the class-level interface currently present in
`betelgeuze_engine_v2/docking/scorer_v1.py`:

- class `ChemistryPoseScorerV1` (scorer id
  `betelgeuze.engine_v2_chemistry_pose_scorer`, version `1.0.0`);
- `score(self, proposal)` — no `context` parameter;
- class flag `validated_for_docking_ranking = False`;
- `_assert_proposal_identity` and `_assert_bound_state` present.

The real constructor needs an `AuthenticatedDockingProblem`, a validated
`ElementAwarePoseValidityContext`, and receptor/ligand all-atom systems. Those
authorities are deliberately not constructed here. Lazy introspection imports the
class and reads its signature/attributes; it never instantiates it and never calls
`score`. A real call remains blocked; see §4.

## 2. Candidate ingestion bridge — `external_candidate_ingestion.py`

The pre-existing `external_candidate_contract.py` remains the frozen file-level
provenance contract and is not modified.

Public API:

- `DecodedExternalCandidate`: frozen synthetic decoder output with `candidate_id`,
  `target_id`, `coordinates`, `elements`, optional `source_sha256`,
  `topology_sha256`, `partial_charges_sha256`, `reference_sha256`,
  `context_fingerprint_sha256`, `coordinate_frame_id`, `atom_mapping`, `units`
  (default `"angstrom"`), and optional `source_file_name`. This is the boundary
  shape for a future reviewed decoder; **no real decoder is implemented here**.
- `decode_external_candidate(source, decoder)`: calls the injected callable, checks
  that the result is a `DecodedExternalCandidate`, that its source digest matches
  the frozen `ExternalCandidateSource.sha256`, and that an optional file name
  matches. Decoder exceptions and bad payloads are typed errors.
- `bridge_decoded_candidate(source, decoded, *, source_kind, context,
  search_receipt_sha256=None, proposal_index=0)` -> `ExternalPoseInput`.
- `ingest_external_candidate(source, *, decoder, source_kind, context, ...)`: the
  decode + bridge composition.
- `ExternalCandidateIngestionError(code, message, source_sha256=...,
  candidate_id=...)`; closed code set in `INGESTION_ERROR_CODES`:
  `DECODER_RAISED`, `DECODER_CONTRACT_VIOLATION`, `SOURCE_SUPPORT_INVALID`,
  `IDENTITY_MISSING`, `TOPOLOGY_MISSING`, `COORDINATES_MISSING`,
  `REFERENCE_MISSING`, `SOURCE_MISMATCH`, `PAYLOAD_DIGEST_MISMATCH`,
  `BINDING_MISMATCH`, `RECEIPT_POLICY`, `POSE_INPUT_INVALID`.

Bridge invariants (all fail closed; no coercion):

1. `source` must be an `ExternalCandidateSource`; `decoded` must be a
   `DecodedExternalCandidate`. No file is opened, unpickled, or decoded by this
   module.
2. Identity and topology/charge/reference fields must be present, correctly
   typed, and bound to the shared context. In particular,
   `decoded.topology_sha256` must equal `context.ligand_topology.system_sha256`
   (the prepared ligand-system digest used by the adapter), not merely some
   structure digest. `partial_charges_sha256`, `reference_sha256`,
   `context_fingerprint_sha256`, and `coordinate_frame_id` must also equal the
   context's values. A mismatch is `BINDING_MISMATCH`.
3. Target id must be a PDB id and equal both the source and context target;
   candidate id must be a non-empty token without whitespace.
4. Receipt policy: `ORIGINAL_POSE` must have no engine search receipt;
   `SUCCESSOR` must have a valid non-zero digest. A successor's receipt is part of
   its own provenance and never implies an inherited score.
5. Coordinates/element shapes, mapping uniqueness, units, and finite coordinate
   values are validated by the `ExternalPoseInput` constructor; failures are
   wrapped as `POSE_INPUT_INVALID` with the original adapter code in the message.
6. The bridge returns only an independent `ExternalPoseInput`; it does not adapt
   to a proposal, does not call a scorer, and has no score field.

The shared context is the authority for topology/charge/reference/frame/target.
This prevents a decoded payload that merely carries "some" digest from being
mixed into another target or preparation.

## 3. Shared context factory and registry — `external_scoring_context.py`

Wave 1 context construction remains; Wave 2 adds:

- `create_external_scoring_context(*, target_id, receptor_system_sha256,
  receptor_atom_count, ligand_topology, ligand_partial_charges_sha256,
  charge_model, reference, pocket_definition_sha256, scorer_id, scorer_version,
  scorer_config_sha256, problem_fingerprint_sha256,
  search_space_fingerprint_sha256, contract=...)` -> `ExternalScoringContext`.
  It is a thin explicit constructor; every input is a caller-supplied identity
  digest/binding. It performs no receptor/ligand I/O and never contacts a scorer.
- `SharedExternalScoringContextRegistry`: thread-safe per-target context reuse.
  `acquire(context)` stores the first context for a `target_id` and returns the
  same object for identical subsequent contexts; a different context for an
  occupied target raises `ExternalScoringContextMixError` (subclass of
  `ExternalScoringContextMismatch`, code `CONTEXT_MIXING`) instead of replacing
  the shared context. It tracks `created_count`/`reused_count` and exposes
  `get()`, `target_ids`.
- Existing `require_same_context(first, second)` returns the first context after
  equality verification; `assert_same_context` / `assert_context_fingerprint`
  remain the context comparison primitives.

The context fingerprint is deterministic and covers the complete shared context
(receptor, pocket, topology, charges, reference, scorer identity/config, problem
and search-space fingerprints); identical inputs produce the identical digest.

## 4. Real scorer interface connector — `external_scorer_connector.py`

### 4.1 Reviewed interface facts

`introspect_chemistry_pose_scorer_v1()` lazily imports the class and returns
`ChemistryPoseScorerV1InterfaceFacts` (module, qualname, scorer id/version,
`validated_for_docking_ranking`, `score_parameters`, `score_accepts_context`,
guard presence). The connector rejects the binding when:

- the class is not the reviewed `ChemistryPoseScorerV1`;
- scorer id/version differs from the context/binding;
- `score` is not `("self", "proposal")`;
- `score` unexpectedly accepts a `context` keyword (the external context is not a
  `ScorerV1Context`);
- `_assert_proposal_identity` / `_assert_bound_state` are absent;
- `validated_for_docking_ranking` is true. Such a change requires a new review.

### 4.2 Binding

`CandidateScorerBinding` is an immutable identity record:

```
shared_context_fingerprint_sha256
backend_id
scorer_id, scorer_version
implementation_source_sha256
backend                       # one of python_reference, rust_cpu_required, cpp_hip_required
backend_version
backend_options_fingerprint_sha256
backend_receipt_sha256
scorer_config_fingerprint_sha256
scorer_context_fingerprint_sha256
problem_fingerprint_sha256
search_space_fingerprint_sha256
contract = r7-sf-external-scorer-connector/1.0.0
```

`create_candidate_scorer_binding(context=..., backend_id=...,
implementation_source_sha256=..., backend_options_fingerprint_sha256=...,
backend_receipt_sha256=..., scorer_context_fingerprint_sha256=...,
backend=..., backend_version=...)` copies scorer id/version, config, problem, and
search-space identities from the context. It does not verify the source/options/
receipt/context digest claims against a real scorer; they are caller-supplied
provenance identities. The binding has no score, authority object, or approval
flag.

### 4.3 Verification helpers and error codes

- `verify_real_scorer_binding(context, binding, *, facts=None)` checks the binding
  against the shared context and interface facts. Missing facts are lazily
  introspected. It returns the checked facts.
- `verify_proposal_for_real_scorer(proposal, *, context, binding,
  expected_proposal_fingerprint_sha256=None)` requires a real `DockingProposal`,
  its integrity check, matching problem/search-space fingerprints, coordinate shape
  `(atom_count, 3)`, torsion shape `(atom_count,)`, a lowercase sha256 proposal
  fingerprint, and an optional expected proposal fingerprint. It returns the
  proposal fingerprint. It does **not** adapt the proposal and does not call the
  scorer.
- `verify_connector_backend_identity(binding, *, expected_backend_id)` checks the
  binding's backend id and raises `SCORER_BACKEND_MISMATCH` on mismatch.

Closed connector error codes (`ERROR_CODES`): `SCORER_BACKEND_MISMATCH`,
`SCORER_CONFIG_MISMATCH`, `SCORER_CONTEXT_MISMATCH`, `SCORER_IDENTITY_MISMATCH`,
`FINGERPRINT_MISMATCH`, `PROPOSAL_MISMATCH`, `REAL_SCORER_INTERFACE_MISMATCH`,
`REAL_SCORER_CALL_BLOCKED`, `CALL_PLAN_FAILED`. `ExternalScorerConnectorError`
carries `code` and optional `field_name`.

### 4.4 Call plan and blocked call guard

`build_real_scorer_call_plan(candidate, *, context, binding, facts=None)` checks
the candidate's context/target, verifies the binding/facts, adapts the candidate
through the Wave 1 adapter (`adapt_external_pose`), and verifies the resulting
proposal. It returns an immutable `ExternalScorerCallPlan` with all identity
digests, proposal/coordinate evidence, interface facts, and the constant
properties:

```
real_scorer_call_approved == False
authorization_status == "NOT_APPROVED"
real_scorer_called == False
call_attempted == False
```

The plan's `invocation_target` is the textual string
`"ChemistryPoseScorerV1.score(proposal)"` only; it is never resolved to an
instance. `call_plan_sha256` is a deterministic digest of the plan payload.

`request_real_scorer_call(candidate, *, context, binding, facts=None)` is the
only call-attempt entry point. It builds the plan, then **unconditionally** raises
`RealScorerCallBlockedError` with code `REAL_SCORER_CALL_BLOCKED` and message
`"blocked: real scorer call not approved"` (plus the call-plan digest when
available). The error records `call_plan_sha256`, `real_scorer_called = False`,
and `call_attempted = False`. There is no flag or environment variable that turns
this into a real call.

A call plan does not import or instantiate a scorer except for lazy class
introspection when `facts` is omitted. Passing pre-inspected `facts` avoids even
that import.

### 4.5 Dry-run

`dry_run_external_scorer_batch(batch, *, binding, facts=None)`:

1. validates the batch context/binding/facts once (batch-level mismatch raises and
   produces no partial row set);
2. for each requested candidate builds a call plan; adapter/connector failures are
   captured as failed rows with their closed error code/message;
3. returns `ExternalScorerDryRunResult` with one row per requested candidate, full
   denominator accounting, and the deterministic cost estimate.

`ExternalScorerDryRunRow` has `row_status` `PLANNED` or `FAILED`, error fields,
context/candidate identities, and for planned rows proposal/coordinate/call-plan
digests plus `backend_id` and scorer config digest. `call_attempted` and
`real_scorer_called` are always false. `ExternalScorerDryRunResult` checks that
the cost estimate's `requested_candidate_count` equals `len(rows)`, that every
row belongs to the result context, and that planned-row backends match the
binding; it exposes `summary()` and a deterministic `result_sha256`. It never
scores. The build/planning code never imports the mock or real scorer.

## 5. Score records — `successor_score_record.py` and `external_scoring_batch.py`

Wave 2 extends the Wave 1 result carrier without changing its score statuses:

- `ExternalScoringRow` (scoring path) and `SuccessorScoreRecord` now carry
  `backend_id` and `scorer_config_fingerprint_sha256`.
- A row that attempted scoring must carry both identities; a `SCORED` record or
  a `SCORE_FAILED` record must carry both. A `NOT_SCORED` record must not carry a
  score value or a SCORE-stage failure; it may carry the backend/config identity
  for provenance.
- The strict scorer seam resolves `backend_id` from the injected scorer object
  (`scorer.backend_id` if present, otherwise `scorer_id`). The seam receipt
  records the resolved backend id, and scoring rows copy it from the receipt.
- Successor records are still created only for eligible source rows, never copy an
  original score, remain explicitly `NOT_SCORED` until independently scored, and
  preserve source receipt, coordinate evidence, duplicate/verification fields,
  provenance, and failure records. Original and successor inputs are independent
  records with no parent-score field.
- Failure accounting remains full-denominator: each requested candidate appears
  once as `PASS`, `FAILED`, or `NOT_RUN` (or dry-run `PLANNED`/`FAILED`),
  with no retries and no silent drops.

## 6. Cost estimate

`estimate_external_scoring_cost(context, *, candidate_count)` is unchanged,
deterministic, and documented in the Wave 1 contract (§4.4). Wave 2 surfaces the
same `ExternalScoringCostEstimate` in each dry-run result. For target ligand atom
count `N`, bond count `B`, and nonbonded pair count
`P = N*(N-1)//2 - B`:

```
coordinate_values_per_candidate = 3*N
per_candidate_units = 1 + N + 3*N + P
target_context_units = receptor_atom_count
eligible_score_call_count = min(candidate_count, 64)
coordinate_values_total = 3*N * eligible_score_call_count
proposed_cost_units = target_context_units
                      + eligible_score_call_count * per_candidate_units
```

`ligand_pair_count` in the estimate is `P` (nonbonded pairs). `model_id` is
`r7-sf-external-score-cost/1.0.0`. These are work proxies, not timing, FLOP, or
hardware measurements; `timing_claim` is always false. The one-score-call-per-
candidate cap is 64 per target.

## 7. Fail-closed rules (summary)

1. A source/decoded mismatch, missing identity/topology/coordinates/reference,
   invalid receipt policy, or wrong target/context binding yields a typed
   ingestion error and never an adapter input.
2. A candidate context/target mismatch, wrong binding field, changed real scorer
   interface, missing guard, changed scoring flag, or wrong proposal identity
   yields a typed connector error and never a plan.
3. Context mixing within a target is rejected by the registry and by batch
   validation; candidate-specific receptor/pocket results remain a separate
   diagnostic group.
4. Dry-run and call-plan objects have constant `real_scorer_call_approved=False`,
   `real_scorer_called=False`, and `call_attempted=False`; the call guard always
   raises before invocation.
5. Every requested candidate has one accounting row; the cost denominator equals
   the row count. Scoring failures are recorded with no score; a successor never
   inherits an original score.
6. No real scorer class is instantiated, and no real scorer `score` is called, by
   this wave's modules, tests, or evidence script.

## 8. Not verified / open gaps before any real-scoring approval

- **Real scorer physics is unverified.** No scoring run was made, including with
  the mock scorer outside Wave 1 tests. Everything here is interface/identity
  plumbing and synthetic dry-run accounting.
- **No real authority.** Constructing `ChemistryPoseScorerV1` requires an
  `AuthenticatedDockingProblem`, a validated `ElementAwarePoseValidityContext`,
  and receptor/ligand systems. R7-SF does not build or authenticate these, so no
  real instance can be created from this path. A separate approval and integration
  are required.
- **Real scorer call semantics.** `ChemistryPoseScorerV1.score(self, proposal)`
  accepts no external context. The external context is not a `ScorerV1Context`.
  The connector refuses interface drift; it does not create a bridge to the real
  scorer's private bound-state guards or backend. How a future approved path binds
  the shared context to a real scorer context and backend remains a design task.
- **Caller-supplied digests.** `implementation_source_sha256`,
  `backend_options_fingerprint_sha256`, `backend_receipt_sha256`,
  `scorer_context_fingerprint_sha256`, and the backend label are format/label
  validated but not resolved or checked against a running scorer. The real scorer
  context fingerprint and backend receipt must be compared during approved
  integration.
- **Proposal identity is not full context identity.** A `DockingProposal` carries
  problem/search-space fingerprints, coordinates, and torsion shape, not receptor,
  pocket, reference, or charge identities. Proposal verification checks the
  proposal/context/binding problem and search-space fingerprints; it cannot detect
  a receptor-only change that leaves those fingerprints unchanged. The shared
  context/candidate fingerprint check before adaptation and the batch/registry
  context checks are the authority for those fields.
- **No real decoder.** The ingestion bridge consumes a synthetic
  `DecodedExternalCandidate`; no reviewed safe parser/unpickler, chemistry
  validation, element typing, bond-order checking, or real CASF file access exists
  here.
- **Topology/charge/reference remain digest bindings**, not a validated
  force-field chemistry model.
- **Private coupling remains:** the Wave 1 adapter imports
  `_proposal_fingerprint` and `_stable_candidate_id`; interface facts depend on
  class/private-method names. Future changes must fail closed and bump contracts.
- **No production activation.** No production scorer, pipeline, `__init__.py`,
  loader, existing callable, or CASF input was changed. No docking/minimization/
  scoring was run, and no code was committed by this wave.

## 9. Tests and evidence

Tests (synthetic fixtures only; no CASF inputs):

```
python3 -m pytest \
  tests/unit/test_r7_sf_adapter.py \
  tests/unit/test_r7_sf_context.py \
  tests/unit/test_r7_sf_batch.py \
  tests/unit/test_r7_sf_successor_record.py \
  tests/unit/test_r7_sf_wave2_ingestion.py \
  tests/unit/test_r7_sf_wave2_context_batch.py \
  tests/unit/test_r7_sf_wave2_connector.py -q
```

Wave 2 evidence is under `r7-evidence/r7-sf-wave2/`:
`pytest-wave2.log`, `pytest-all-r7sf.log`, `verify_wave2.py`, and the generated
`dry-run-verification.json`. The evidence script uses the synthetic fixtures,
performs ingestion (original, successor, malformed geometry), a binding/facts
verification, a full dry-run with denominator/cost accounting, and the blocked-call
guard; it never constructs or calls a real scorer. Wave 1 evidence remains under
`r7-evidence/r7-sf-impl/` and was not modified.

## 10. Cross-reference

Wave 1's adapter, context, batch seam, success record, and cost definition remain
documented in
[R7-SF-EXTERNAL-SCORING-CONTRACT.md](R7-SF-EXTERNAL-SCORING-CONTRACT.md). This
addendum does not replace or weaken that contract; it adds the ingestion,
interface-connection, context-factory, and dry-run layers described above.
