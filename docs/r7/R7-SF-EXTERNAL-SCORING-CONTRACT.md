# R7-SF External Candidate Scoring Contract (synthetic + mock only)

- Status: implementation contract for the R7-SF external scoring path.
- Contract version: `r7-sf-external-pose-adapter/1.0.0`,
  `r7-sf-external-scoring-context/1.0.0`,
  `r7-sf-external-scoring-batch/1.0.0`,
  `r7-sf-successor-score-record/1.0.0`.
- Scope: external candidate -> `DockingProposal` conversion, one shared per-target
  scoring context, independent original/successor batch inputs, a sealed mock
  scorer seam, deterministic failure accounting/cost proxy, and a successor score
  carrier that never inherits an original score.
- **Safety boundary:** no `NativeScorerV1` call and no real CASF input was used in
  implementation or tests. This document does **not** approve real-scorer scoring,
  production activation, minimization, or docking.

## 1. Existing scorer API constraints this path satisfies

The adapter targets the real `DockingProposal` type and its integrity rules rather
than a look-alike test object. In the checked-out scorer:

- `NativeScorerV1` requires a `DockingProposal`, asserts proposal integrity, checks
  that the atom count equals the search-space atom count, that `torsion_angles.ravel()`
  has the search-space shape, and that the proposal's problem and search-space
  fingerprints equal the scorer's own. The guard lives in `scorer_v1.py`
  (`_assert_proposal_identity`, around line 1301).
- The proposal fingerprint is recomputed and validated by `DockingProposal`; the
  engine candidate id is recomputed by the stack hardening helper. A proposal
  cannot be fabricated by supplying arbitrary digest strings. The adapter therefore
  imports `DockingProposal`, `_proposal_fingerprint`, and `_stable_candidate_id`
  from the existing modules and lets their constructors/guard perform the final
  consistency check. These are private helpers; see §7 for the coupling risk.
- The native scorer's score entry point accepts only the proposal itself. There is
  no existing `score(proposal, *, context=...)` method, so a production scorer
  object cannot accidentally satisfy this seam merely by having a `score` method
  (the seam identity/version/config fields are also required).
- The feasibility audit established that the current native scorer computes terms
  from proposal coordinates; the identity transform/torsion vector below are
  explicit external-pose metadata and are not a claim that a real scorer consumes
  torsion state. No real-scorer physics was exercised here.

The pre-existing `external_candidate_contract.py` remains the file-level provenance
contract for frozen CASF posed candidates: it records the candidate file name/size/
digest, forbids an engine search receipt, and does not unpickle or score. This
scoring path is downstream of that layer and does not modify it. An ingestion bridge
(not part of this implementation) must turn an `ExternalCandidateSource` into an
`ExternalPoseInput` by adding decoded coordinates, topology, and mapping; an
ORIGINAL_POSE input from that source must leave `source_receipt_sha256` unset.

The shared context's receptor/pocket/reference/charge/scorer fields are the single
context for a target group. A candidate with a different receptor, pocket,
reference, charge model, topology digest, or scorer identity is rejected rather than
silently scored as if comparable. Candidate-specific receptor/pocket results are a
separate diagnostic group and are not mixed into this target comparison by this API.

## 2. `external_pose_adapter.py`

Public API (`__all__`):

- `ExternalPoseInput`: frozen-like input record with `candidate_id`, `target_id`
  (four-character PDB id), `source_kind` (`ORIGINAL_POSE` or `SUCCESSOR`),
  `coordinates` (n x 3 Å), `elements`, `topology_sha256`,
  `partial_charges_sha256`, `reference_sha256`, `context_fingerprint_sha256`,
  `coordinate_frame_id`, `units` (must be `"angstrom"`), optional `atom_mapping`,
  optional `source_receipt_sha256`, and `proposal_index`.
  There is **no score field**.
- `ExternalProposal`: scorer-ready wrapper carrying the real
  `DockingProposal` (`proposal`), canonical coordinates, atom mapping and its
  digest, coordinate evidence digest, topology structure digest, reference
  fingerprint, source receipt, candidate identity digest, and the explicit
  `transform_kind = "external-pose-identity-transform/1.0.0"`.
  `engine_candidate_id` is the engine-derived proposal id; the external
  `candidate_id` remains on the wrapper.
- `adapt_external_pose(candidate, context)` -> `ExternalProposal`.
- `ExternalPoseAdapterError(code, message)`; `message` and `code` are part of the
  failure accounting contract.

Validation performed before a proposal exists:

1. Strings/tokens, PDB-id shape, SHA-256 lowercase hex shape, non-negative integer
   `proposal_index`, non-empty unique candidate id (batch uniqueness is checked by
   the batch input).
2. Coordinates: exactly `(x, y, z)` finite real triples; no NaN/inf, no bools.
3. Units: only the explicit string `"angstrom"`. Coordinates are never scaled,
   rounded, or coerced.
4. Atom count and order: `len(elements) == len(coordinates)`; elements are
   canonicalized through the context's element vocabulary and must match the
   context topology in canonical order after applying the mapping.
5. Mapping: a bijection over `0..n-1`. If omitted, identity is used. The stored
   map has candidate atom index as its key and topology atom index as its value;
   duplicate, out-of-range, or non-integer entries fail.
6. Identity binding: candidate target/context fingerprint/topology digest/partial
   charge digest/reference digest/frame must equal the supplied shared context.
   `ExternalPoseInput.topology_sha256` is the prepared ligand-system digest and must
   equal `context.ligand_topology.system_sha256`; the coordinate-independent
   structure digest (`structure_sha256`) is carried separately as proposal evidence.
   Context mismatch codes are `IDENTITY_MISMATCH` or `POCKET_CONTEXT_MISMATCH`
   where applicable.
7. Source semantics: an `ORIGINAL_POSE` must not carry an engine search receipt;
   a `SUCCESSOR` must carry one. A successor input is built from geometry and
   identity only and carries no inherited score.
8. Geometry gates (documented validation gates, not scoring parameters):
   every bonded pair distance must lie in `[0.55, 1.35] * (r_i + r_j)` using the
   small covalent-radius table in the module; every nonbonded pair must be at
   least `0.45 Å` apart; every absolute coordinate must be at most `10_000 Å`.
   A multi-atom ligand topology must contain at least one bond. These gates reject
   nanometre-scale arrays, atom-order swaps, and collapsed poses.

Conversion details:

- The adapter constructs a real `DockingProposal` with the canonicalized
  coordinates cast to `float64`, identity rotation, zero translation, a zero torsion
  vector of length `n`, seed `0`, and a deterministic engine candidate id derived
  from `proposal_index/seed/problem/search-space` via the existing helper.
- The wrapper records `coordinate_evidence_sha256` from the existing coordinate
  fingerprint of the exact tensor, plus `proposal_fingerprint_sha256`.
- `ExternalProposal.assert_binding()` rechecks proposal integrity, coordinate shape,
  tensor equality with canonical coordinates, and coordinate evidence before any
  scorer call. A failure is `SCORE_FAILED_PROPOSAL_VALIDATION`.

Rejection codes (closed set): `INVALID_CANDIDATE`, `IDENTITY_MISMATCH`,
`POCKET_CONTEXT_MISMATCH`, `PROPOSAL_CONTRACT_UNSUPPORTED`,
`SCORE_FAILED_PROPOSAL_VALIDATION`, `NOT_ATTEMPTED`.

## 3. `external_scoring_context.py`

Immutable per-target context:

- `ExternalLigandTopology(elements, bonds, formal_charges, system_sha256)`:
  canonical element tuple, sorted unique undirected bonds with no self-bonds,
  integer formal charges, and the prepared ligand-system digest. Its
  `structure_sha256` is over the structure graph only; the system digest is bound
  separately, so the same topology can be shared across systems while different
  systems still produce different context fingerprints.
- `ExternalReferenceBinding(reference_ligand_sha256, reference_residue_sha256,
  mapping_sha256, coordinate_frame_id)`: reference ligand/residue digests, mapping
  digest, and coordinate-frame token; has a `fingerprint_sha256`.
- `ExternalScoringContext` fields: `target_id`, `receptor_system_sha256`,
  `receptor_atom_count`, `ligand_topology`, `ligand_partial_charges_sha256`,
  `charge_model`, `reference` (the binding above), `pocket_definition_sha256`,
  `scorer_id`, `scorer_version`, `scorer_config_sha256`,
  `problem_fingerprint_sha256`, `search_space_fingerprint_sha256`, and contract.
  `fingerprint_sha256` is the canonical-JSON SHA-256 of the complete state.
- `assert_same_context(other)` checks field equality and fingerprint equality;
  `require_same_context(context, expected)` returns the first context only when
  both agree; `require_context_fingerprint(value)` rejects a different digest.
- `assert_scorer_identity(...)` binds scorer id/version/config to the context.
- The module imports no scorer and cannot score.

Default construction uses explicit synthetic digests and a documented charge model
identifier; nothing here reads a real receptor, pocket file, or CASF fixture.
Candidates of one target must share the identical context object state; mixing a
context built with a different receptor/pocket/reference/charge/scorer is rejected
(a separate diagnostic group requires a new context and is not stitched into the
same batch).

## 4. `external_scoring_batch.py`

### 4.1 Inputs and independence

- `ExternalPoseInput` records are the batch unit. `build_external_scoring_batch`
  orders the sequence, reindexes `proposal_index` to position, and returns an
  `ExternalScoringBatchInput` with the shared context and candidate-id/index
  uniqueness checks. It never accepts or copies a score.
- `make_external_pose_input(...)` is the convenience constructor. It takes
  topology/charge/reference/frame identity from the shared context; the caller
  supplies only geometry, element list, source kind, optional mapping, and (for a
  successor) its search receipt. Original and successor are separate records, and
  there is no parent-score argument.
- Batch validation rejects a different target, a different context fingerprint,
  duplicate candidate ids, duplicate proposal indices, empty batches, and
  non-`ExternalPoseInput` records.

### 4.2 Scorer seam (dependency injection)

A scorer supplied to `score_external_batch` must expose:

- `external_scorer_seam = "r7-sf-external-scorer-seam/1.0.0"`;
- callable `score(proposal, *, context)` accepting the proposal positionally and
  the context as a named `context` keyword;
- `scorer_id`, `scorer_version`, `config_fingerprint_sha256`;
- a lowercase SHA-256 `receipt_sha256` identifying the scorer/run receipt. The
  successor carrier's provenance check separately rejects a scorer receipt that
  aliases the search receipt.

`validate_external_scorer(scorer, context)` enforces these fields and returns a
frozen `ExternalScorerSeamReceipt`. A seam failure raises
`ExternalScorerSeamError` before any candidate is converted; it is a configuration
failure, not a candidate row.

`MockExternalScorer` is test-only. Its score is a deterministic hash-derived value
in `[-100, 0)` computed from the context, proposal, coordinate fingerprint, and
proposal identity. It has no physical meaning, never reads receptor/charge data, and
can simulate a scorer exception, a non-finite score, or a contract violation for
specific proposal indices. It records each actual call.

### 4.3 Row/result accounting and full denominator

Rows are `PASS`, `FAILED`, or `NOT_RUN`; score statuses are `SCORED`,
`SCORE_FAILED`, or `NOT_SCORED`; stages are `PREP`, `SCORE`, `CAP`, or `NONE`.
Every requested candidate gets exactly one row, preserving the candidate id,
source kind/receipt, original proposal index, context fingerprint, and the identity
digests needed to audit the row.

- `FAILED` + `PREP` + `NOT_SCORED`: adapter/validation failure; `call_attempted`
  is `False`; no scorer receipt.
- `FAILED` + `SCORE` + `SCORE_FAILED`: the call was attempted and the scorer raised,
  returned a non-real/non-finite value, returned a value that cannot be converted
  to finite float, or post-conversion validation failed. The row records the error
  code/message and the scorer receipt, never a score.
- `NOT_RUN` + `CAP` + `NOT_SCORED`: beyond the per-target cap; no call attempted.
- `PASS` + `SCORE` + `SCORED`: finite float score plus the binary64 hex rendering;
  every identity/evidence digest is non-null.

`ExternalScoringBatchResult` exposes exact counts (`pass_count`, `failed_count`,
`not_run_count`, `prep_failed_count`, `score_failed_count`, `cap_not_run_count`,
`call_attempted_count`) and `assert_denominator()` enforces:

```
pass + failed + not_run == requested
failed == prep_failed + score_failed
call_attempted + prep_failed + not_run == requested
not_run == max(0, requested - 64)
```

`summary()` is deterministic and includes the denominator, status/stage counts,
and a failure reason histogram keyed as `STATUS:CODE`. No failure is dropped and no
candidate is retried.

Error codes: `CALL_CAP_EXCEEDED`, `SCORER_RAISED`, `SCORER_CONTRACT_VIOLATION`,
`NON_FINITE_SCORE`, `SCORE_CONTRACT_VIOLATION`, plus adapter codes such as
`INVALID_CANDIDATE` and `SCORE_FAILED_PROPOSAL_VALIDATION`. The call cap is
`MAX_EXTERNAL_SCORE_CALLS_PER_TARGET = 64`.

### 4.4 Deterministic cost proxy

`estimate_external_scoring_cost(context, candidate_count=...)` and
`ExternalScoringBatchInput.estimate_cost()` implement cost model
`r7-sf-external-score-cost/1.0.0`. All values are non-negative integers; there is
no wall-clock, FLOP, or hardware claim (`timing_claim = false`).

Let `N` be ligand atom count, `B` the number of bonds, and
`P = N*(N-1)/2 - B` the nonbonded pair count. Then:

- `coordinate_values_per_candidate = 3*N`
- `per_candidate_units = 1 + N + 3*N + P`
  (one sealed scorer call, one charge/identity lookup per atom, the 3N coordinate
  values, and the pair checks)
- `target_context_units = receptor_atom_count` (once per target)
- `eligible_score_call_count = min(candidate_count, 64)`
- `coordinate_values_total = 3*N * eligible_score_call_count`
- `proposed_cost_units = target_context_units
  + eligible_score_call_count * per_candidate_units`

Candidates beyond the cap are accounted in `requested_candidate_count` but are not
included in the proposed call work. The estimate is a deterministic work proxy for
comparisons and planning, not a calibration of `NativeScorerV1` runtime.

## 5. `successor_score_record.py`

`SuccessorScoreRecord` is the score/result carrier for exactly one successor pose.
It holds target id, candidate id, source search receipt, source coordinate evidence
digest, context fingerprint, scorer receipt/proposal fingerprint when applicable,
score, failure record, duplicate fields, verification fields, and proof-carrying
provenance.

- `source_kind` must be `SUCCESSOR`. Passing `ORIGINAL_POSE` raises
  `ORIGINAL_SCORE_INHERITANCE`; the record has no original-score field and
  `original_score_inherited` is always `False`.
- Status values: `NOT_SCORED`, `SCORE_FAILED`, `SCORED`, `NOT_ELIGIBLE`.
  - `NOT_SCORED` has no score and no `SCORE`-stage failure.
  - `SCORED` requires finite score, proposal fingerprint, and scorer receipt.
  - `SCORE_FAILED` requires a failure with stage `SCORE`, no score, and a scorer
    receipt.
  - `NOT_ELIGIBLE` requires a failure and no score/scorer receipt.
- Duplicate statuses: `NOT_DUPLICATE`, `BYTE_DUPLICATE`, `MAPPING_DUPLICATE`,
  `COPY_SET_MEMBER`, `UNVERIFIED_DUPLICATE`. A duplicate requires a duplicate
  group digest and a different peer candidate id (no self-peer).
- Verification statuses: `UNVERIFIED`, `VERIFIED`, `REJECTED`. Verified/rejected
  require a verification receipt; `UNVERIFIED` forbids one.
- Provenance is sorted/deduplicated by `(source, source_receipt_sha256, role)` and
  requires search, adapter, scorer, duplicate, and verification bindings according
  to status. Scorer provenance may not alias the search receipt.
- `record_sha256` is the canonical SHA-256 over the complete record.

Constructors:

- `SuccessorScoreRecord.not_scored(...)` -> explicitly `NOT_SCORED` (no inherited
  score, even when an original score exists elsewhere).
- `SuccessorScoreRecord.scored(...)` -> scored successor record.
- `SuccessorScoreRecord.score_failed(...)` -> scored-failure record.
- `SuccessorScoreRecord.from_scoring_row(row, ...)` -> carries a `SCORED` or
  `SCORE_FAILED` row into a successor record while rejecting original/prep/cap
  rows; it never copies an original score. Accounting rows that are not scoring
  results remain in the batch result and are not silently converted into
  successor score records.

Failure accounting in this carrier is explicit: failed status includes a
`SuccessorScoreFailure` with code/message/stage and optional scorer receipt; the
record cannot be in `SCORED` state without a finite score and all required
identity/provenance bindings.

## 6. Fail-closed invariants (summary)

1. A malformed pose, non-finite coordinate, wrong unit, wrong atom count/order,
   element/topology mismatch, invalid charge/reference/context binding, or bad
   mapping never reaches the scorer and never produces a numeric score.
2. A context difference (receptor, pocket, reference, charge model, topology,
   scorer identity/config) is rejected; candidates from different contexts are
   never combined into one target comparison.
3. No original score is accepted as input to, or inherited by, a successor record.
   Original and successor batch inputs are independent geometry+identity records.
4. The scorer seam is validated before candidate conversion; a wrong seam is a
   configuration error and cannot produce a misleading row.
5. Every requested candidate is represented in the denominator exactly once; a
   scorer call is at most one per candidate; no retries; failures retain codes.
6. The score recorded is either a finite float with binary64 evidence or none;
   NaN/inf/complex/overflow/string results are failures with no score.
7. Successor score records are only created for eligible source rows and must
   carry explicit status, source receipt, evidence digest, and provenance.

## 7. Not verified / open gaps before real scoring approval

- **Real scorer physics is entirely unverified.** No `NativeScorerV1` call was
  made. The mock scorer's hash-derived number says nothing about binding energy,
  ranking, convergence, or comparability with native scores.
- **Real scorer seam does not exist yet.** `NativeScorerV1` has `score(proposal)`
  with no context keyword; a production adapter that legitimately binds receptor,
  pocket, charge model, and scorer config must be designed and approved separately.
- **Coordinate semantics vs. real scorer.** The adapter uses a documented identity
  rotation/translation, zero torsion vector, and seed 0. The checked-out native
  scorer's guard was designed for engine search proposals; whether a real external
  scoring path should derive torsion state from coordinates, accept identity search
  state, or require a search receipt with engine lineage is unresolved.
- **Topology/charge/reference are digest bindings, not a validated chemistry
  model.** The context binds digests and a charge-model identifier; it does not
  prove that partial charges, atom types, bond orders, or reference ligand mapping
  are physically compatible with a real force-field/scorer. Real parameter and
  element-type validation is still required.
- **Private coupling.** The adapter imports `_proposal_fingerprint` and
  `_stable_candidate_id`. If either private helper changes, the adapter must fail
  closed and the contract version must be bumped; this has not been tested against
  a future scorer revision.
- **Receipt format is caller-supplied.** `source_receipt_sha256` is validated as a
  digest, not verified against a real search receipt or provenance store.
- **Duplicate/verification detection is a carrier contract, not an implementation.**
  No duplicate detector, copy-set verifier, or coordinate/reflection verifier is
  provided here; records only enforce internal consistency of supplied fields.
- **Cost proxy is not calibrated.** The deterministic units are not measured
  against real scorer cost; no timing claims are made.
- **No production activation.** No pipeline, `__init__.py`, scorer, CASF input, or
  existing production file was changed. Batch integration into the pipeline is
  intentionally out of scope for R7-SF.

## 8. Verification evidence

The synthetic unit suite is:

```
python3 -m pytest \
  tests/unit/test_r7_sf_adapter.py \
  tests/unit/test_r7_sf_context.py \
  tests/unit/test_r7_sf_batch.py \
  tests/unit/test_r7_sf_successor_record.py -q
```

Evidence is stored under `r7-evidence/r7-sf-impl/` (`tests.log`,
`verification.json`, and the small verification script). The fixtures are
synthetic methanol geometry and digest constants; no real CASF ligand/receptor files
are used and no real scorer is imported in the tests.


## 9. Wave 2 addendum

The Wave 2 ingestion bridge, shared-context factory/registry, reviewed
`ChemistryPoseScorerV1` interface connection, backend/config score-record fields,
and dry-run accounting are documented in
[R7-SF-EXTERNAL-SCORER-INTERFACE.md](R7-SF-EXTERNAL-SCORER-INTERFACE.md). That
addendum is dry-run/interface-only and does not approve real scoring. The Wave 1
content above is unchanged.

## 10. Wave 3 addendum

The approval-gated runner, per-target context creation contract, single-use call
ledger, runner receipts, SF-1 dry-run boundary, and blocked real-call guard are
documented in
[R7-SF-EXTERNAL-SCORING-RUNNER.md](R7-SF-EXTERNAL-SCORING-RUNNER.md).  Wave 3
remains synthetic/mock/dry-run only: no real `ChemistryPoseScorerV1` call, no
real CASF input, and no real-scoring approval.  The Wave 1 and Wave 2 content
above is unchanged.

## 11. Wave 4 addendum

Wave 4 adds two prerequisites that are still synthetic/mock/dry-run only:

- **Persistent single-use ledger** (`external_scoring_runner.py`,
  `PersistentScoringCallLedger`, contract
  `r7-sf-external-scoring-persistent-ledger/1.0.0`): exclusive approval-claim
  files (`open("x")`), reload-on-read replay rejection across process restarts,
  durable `started` call reservations before the scorer seam, atomic
  finalize/result publication (tmp + `os.replace`) with reload verification,
  preserved partial results, and accounting for `started`/`completed`/`failed`/
  `not_run` plus failure classes `FAILED_PRE_CALL`/`FAILED_CALL`/
  `FAILED_PERSISTENCE`.  The Wave 3 in-memory ledger and runner contract remain
  backward compatible.
- **Real-scorer input preparation path**
  (`external_real_scorer_inputs.py`, contracts
  `r7-sf-external-prepared-target-scoring-inputs/1.0.0` and
  `r7-sf-external-prepared-candidate-scoring-input/1.0.0`): shared per-target
  context acquired through the existing target-context contract, ligand atom
  mapping/topology/charge/reference verification through the existing pose
  adapter, static source/native-extension/Cargo.lock file identity pins
  (verified by hashing bytes; the preparation code neither resolves nor imports
  the scorer for execution and creates no scorer object),
  config/backend receipt binding, independent original/successor inputs with no
  inherited score, and the unchanged blocked real-call guard.  No approval-gated
  execution path or enable switch is added.

The formal SF-1 execution request is
[R7-SF-1-SCORING-EXECUTION-REQUEST.md](R7-SF-1-SCORING-EXECUTION-REQUEST.md),
which remains pending approval with an explicit HOLD.  Wave 4 has made zero real
scorer calls and loaded no real CASF input; Wave 1–3 content above is unchanged.

## 12. Wave 5 addendum

Wave 5 adds the reviewed execution entry point, still synthetic/mock only with
no real scorer call:

- **Approval-gated SF-1 entry point**
  (`external_real_scorer_entry.py`, contracts
  `r7-sf1-real-scorer-entry/1.0.0`, `r7-sf1-scoring-request/1.0.0`,
  `r7-sf1-execution-approval/1.0.0`, `r7-sf1-score-result/1.0.0`,
  `r7-sf1-scoring-run-result/1.0.0`): `run_approved_sf1_scoring` verifies the
  nested `Sf1ExecutionApproval` (run approval, selection SHA and ordered ids,
  entry-module code SHA, scorer identity SHA, static identity pins) completely
  before creating a ledger root, resolving `scorer_factory`, or touching the
  scorer seam.  The scorer seam is `scorer(pose, context) -> ScoreResult`; the
  default factory is the blocked guard and the native extension is imported (if
  at all) only lazily inside it, still raising `RealScorerCallBlockedError`.
  The entry enforces `max_calls = 4`, 300 s wall clock, 4 GiB RSS, durable
  single-use ledger claims/reservations, atomic publication, per-candidate
  `SCORED`/`NOT_SCORED` rows with no inherited score, and preserved
  denominators (`requested == scored + failed + not_run`).  Static
  `verify_scorer_identity` returns `VERIFIED`/`MISMATCH`/`UNAVAILABLE` by hashing
  files only.
- **1gpk shared synthetic context**
  (`external_synthetic_target_context.py`, contract
  `r7-sf1-synthetic-shared-context/1.0.0`): deterministic immutable per-target
  receptor atom order, ligand topology/atom order, charge/protonation policy,
  ligand reference, pocket subset, candidate proposal fingerprint basis, and
  unit/chemistry parity checks, with registry reuse and fail-closed rejection
  of mixed targets, contexts, reordered/short/duplicated/swapped candidates.
  Synthetic evidence only; not derived from real CASF input.
- **Persistent ledger F1 fix**
  (`external_scoring_runner.py`): a regular file where a ledger directory is
  expected (`claims`, `calls`, `results`, or a digest directory) raises
  `LedgerStorageError` / `FAILED_PERSISTENCE` instead of `APPROVAL_REUSED`; a
  genuine duplicate claim remains `APPROVAL_REUSED`.  Package `__init__` still
  imports `scorer_v1` (existing public export) but never the native extension;
  this is recorded as `scorer_v1_imported_by_package_init` evidence.
- **Result/ledger consistency fixes (F6/F7/F8)**: each SF-1 result row records
  its `call_ledger_id` and persistent ledger accounting links published rows to
  their call entries exactly once; scorer error messages are bounded to 500
  characters identically in rows and ledger entries
  (`SF1_ERROR_MESSAGE_MAX_LENGTH`); `verify_sf1_result_payload` re-validates
  the row contract on re-signed payloads, rejects per-row
  `real_scorer_called=true`, duplicate `candidate_id` rows, and missing ledger
  links.  Details in [R7-SF-1-EXECUTION-ENTRY.md](R7-SF-1-EXECUTION-ENTRY.md).

Status is `SF1_EXECUTABLE_READY_FOR_REVIEW` with **PENDING APPROVAL / HOLD**;
the actual 4-call run still requires the MAIN-issued approval artifact, a real
reviewed scorer factory, and real approved 1gpk inputs as described in
[R7-SF-1-EXECUTION-ENTRY.md](R7-SF-1-EXECUTION-ENTRY.md) and
[R7-SF-1-SCORING-EXECUTION-REQUEST.md](R7-SF-1-SCORING-EXECUTION-REQUEST.md).
Wave 5 real scorer call count is 0; Wave 1–4 content above is unchanged.
