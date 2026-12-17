# R7-SF External Scoring Runner (Wave 3 — approval-gated, synthetic + mock + dry-run only)

Wave 3 adds a separate, approval-gated scoring runner on top of the Wave 2
external-candidate ingestion and scorer connector.  It is the executable entry
point that validates an explicit approval artifact, binds the per-target shared
context and scorer identity, and accounts for every candidate in a run.

**This document and the code it describes do NOT approve real scoring.**  The real
`ChemistryPoseScorerV1` is never constructed, imported for a call path, or called.
SF-0 executes a synthetic mock scorer; SF-1 stops at a blocked call guard with
`call_attempted=0`.  Any real invocation requires a separate, later approval and a
separate implementation change.

New modules:

- `betelgeuze_engine_v2/docking/external_scoring_runner.py` — approval artifact,
  runner, single-use call ledger, per-candidate receipts, blocked real-call
  guard.
- `betelgeuze_engine_v2/docking/external_target_context_contract.py` — per-target
  receptor/ligand/reference/scorer context creation contract, aligned with the
  Wave 2 context factory and registry.

There is no CLI, network entry point, subprocess path, or background worker in
Wave 3.  Entry is the programmatic `ExternalScoringRunner` API described below.

## 1. Entry points

```python
from betelgeuze_engine_v2.docking.external_scoring_runner import (
    ExternalScoringRunner,
    ScoringRunApproval,
    attempt_real_scorer_call,
    binding_identity_sha256,
    candidate_set_sha256,
    verify_scoring_run_approval,
)

runner = ExternalScoringRunner(
    context=shared_context,       # ExternalScoringContext (one per target)
    binding=candidate_binding,    # CandidateScorerBinding (one scorer identity)
    facts=interface_facts,        # optional ChemistryPoseScorerV1InterfaceFacts
    ledger=ScoringCallLedger(),   # optional; runner creates a private ledger
    scorer=mock_scorer,           # optional default for SF-0
)

# SF-0: approval-gated synthetic/mock execution, 0 real calls
result = runner.run_sf0(approval, batch, scorer=mock_scorer, now=utc_now)

# SF-1: preparation/dry-run only; validates up to the call boundary
result = runner.prepare_sf1(approval, batch, now=utc_now)

# The blocked boundary: always raises RealScorerCallBlockedError
attempt_real_scorer_call(result.planned_requests[0])
```

`ExternalScoringRunner` is constructed with a validated context/binding pair.
With `facts` supplied it immediately runs `verify_real_scorer_binding`; without
it, SF-1 preparation introspects the reviewed interface in order to verify the
binding without instantiating the scorer.  SF-0 requires a seam-compatible mock
scorer (from the constructor, or passed to `run_sf0`) and never introspects the
real scorer for a call.

There is no CLI or convenience wrapper beyond these methods; callers construct
the runner directly.  All methods return immutable reports.

## 2. Approval artifact — `ScoringRunApproval`

`ScoringRunApproval` is a frozen dataclass with these fields:

| Field | Meaning |
| --- | --- |
| `approval_id` | Caller-supplied non-empty token; an identity label, not a secret. |
| `contract` | `r7-sf-external-scoring-run-approval/1.0.0`. |
| `scope` | `SF-0` (synthetic/mock execution) or `SF-1` (preparation only). |
| `target_id` | PDB-style target id bound to the shared context. |
| `candidate_set_sha256` | Digest of the exact ordered batch candidates. |
| `context_fingerprint_sha256` | Shared target-context fingerprint. |
| `binding_sha256` | Scorer-binding identity digest. |
| `backend_id` | Backend id from the binding. |
| `implementation_source_sha256` | Reviewed extension/module SHA from the binding. |
| `scorer_config_fingerprint_sha256` | Scorer config fingerprint from the binding. |
| `max_calls` | Positive call cap; at most 64, and at most 4 for SF-1. |
| `issued_at_utc`, `expires_at_utc` | Canonical UTC ISO-8601 window. |
| `approval_digest_sha256` | Integrity digest over the payload; computed when omitted and rejected if supplied with the wrong value. |

`ScoringRunApproval.create(...)` builds an artifact with the digest filled in.
The digest is a deterministic SHA-256 of a canonical JSON payload, **not** a
cryptographic signature and **not** an external trust root.  Verification checks
the digest, contract, scope, exact target, exact candidate-set digest, context
fingerprint, binding digest, backend id, implementation-source SHA, scorer-config
fingerprint, cap, and time window.  A missing/non-approval object raises
`APPROVAL_REQUIRED` or `APPROVAL_INVALID`; wrong scope raises
`APPROVAL_SCOPE_MISMATCH`.

Approval verification is deterministic given `(approval, batch, context, binding,
expected_scope, now)`.  `now` defaults to the current UTC time, but tests and the
evidence script pass it explicitly.  Verification happens before approval
consumption: a rejected run (`expired`, wrong batch, wrong context, wrong binding,
wrong backend/config/source, etc.) does not consume the approval.

Single-use is enforced by the runner's `ScoringCallLedger`: the first successful
verification claims the approval digest before any candidate loop work; a second
use raises `APPROVAL_REUSED` even if the first run was a dry-run or all candidates
failed.  This is important: **an SF-1 dry-run consumes the approval**.  A caller
that wants another dry-run must issue a new approval artifact.

## 3. Per-target common context creation contract

`external_target_context_contract.py` defines the contract for building the one
shared receptor/pocket/ligand-reference/charge/scorer context of a target.  It
does not load a receptor or ligand; the only injection seam is a caller-supplied
`loader: Callable[[str], TargetContextInputs]`.

Identity records:

- `ReceptorContextIdentity` — `target_id`, `receptor_system_sha256`,
  `receptor_atom_count`, `pocket_definition_sha256`.
- `LigandReferenceIdentity` — `target_id`, `ligand_topology`
  (`ExternalLigandTopology`), `ligand_partial_charges_sha256`, `charge_model`,
  `reference` (`ExternalReferenceBinding`).
- `ScorerContextIdentity` — `scorer_id`, `scorer_version`,
  `scorer_config_sha256`, `problem_fingerprint_sha256`,
  `search_space_fingerprint_sha256`.
- `TargetContextInputs` — target id plus one of each identity record; rejects
  mismatched child target ids.  Its canonical `identity_sha256` is the digest of
  this complete input bundle.
- `TargetContextBuildResult` — the acquired `ExternalScoringContext`, `reused`,
  `loader_called`, and `inputs_sha256`.

Entry functions:

- `create_target_scoring_context(inputs)` — calls the existing Wave 2
  `create_external_scoring_context` factory and wraps factory errors as
  `TargetContextContractError(TARGET_CONTEXT_INVALID)`.
- `register_target_scoring_context(inputs, registry=...)` — explicitly constructs
  and registers a context; a different existing context for the target is refused
  with `TARGET_CONTEXT_MIXING`.
- `build_shared_target_context(target_id, loader=..., registry=...)` — returns the
  registry's existing context without calling the loader again, otherwise calls
  the loader once, validates that it returns `TargetContextInputs` for the same
  target, creates and registers the context.  Loader exceptions become
  `TARGET_CONTEXT_LOADER_RAISED`; wrong loader return type becomes
  `TARGET_CONTEXT_LOADER_CONTRACT`; a target mismatch becomes
  `TARGET_CONTEXT_IDENTITY_MISMATCH`.
- `assert_context_matches_inputs(context, inputs)` — deterministically rebuilds
  the expected context from inputs and fails closed if the registered context
  differs.

Reuse rules: one target has one shared context.  Reuse returns the exact same
context object; a second identity bundle for the same target cannot be mixed into
the registry.  This contract is injection-only: no receptor/ligand file is parsed
by this module.

## 4. SF-0 flow (synthetic/mock execution)

`run_sf0(approval, batch, *, scorer=None, now=None)` performs these steps:

1. Validate the batch type and resolve the mock scorer: explicit `scorer` argument
   or the runner's configured `scorer`; neither is `RUNNER_SCORER_REQUIRED`.
2. Validate the injection seam with `validate_external_scorer` (seam marker,
   callable `score(proposal, *, context=...)`, id/version/config matching the
   shared context) and enforce the seam receipt's backend id against the binding.
3. Verify the approval for scope `SF-0` and this batch/context/binding.
4. Claim the approval digest in the ledger (single use).
5. For each candidate, adapt it to a `DockingProposal`, verify proposal/context
   binding, detect duplicates, enforce the approval cap, reserve a ledger entry,
   and call the mock scorer through the seam.
6. Finalize each ledger entry as `SUCCEEDED`, `FAILED`, or `CANCELLED`; any
   exception is caught per candidate and preserved as a failed receipt.
7. Return an immutable `ScoringRunResult` with full-denominator rows, call
   entries, `authorization_status="APPROVED_FOR_SYNTHETIC_MOCK_ONLY"`, and
   `real_scorer_call_approved=False`.

SF-0 mock scorers declare the Wave 2 seam contract and have identity/id/version/
config matching the shared context.  They have no physical meaning: the Wave 2
`MockExternalScorer` score is a deterministic hash-derived value for synthetic
tests only.  No real scorer is constructed or invoked in SF-0.

## 5. SF-1 preparation flow (real calls blocked)

`prepare_sf1(approval, batch, *, now=None)` performs:

1. Verify the approval for scope `SF-1`; SF-1 approvals reject `max_calls > 4`.
2. Verify the real scorer binding against reviewed interface facts (passed facts
   or lazy class introspection of `ChemistryPoseScorerV1`; no instantiation).
3. Enforce the approval backend id against the binding.
4. Claim the approval digest in the ledger.
5. For each candidate, adapt to `DockingProposal`, detect duplicates, enforce the
   `max_calls` cap, build the reviewed `ExternalScorerCallPlan` with the connector,
   verify the proposal fingerprint, and construct a `RealScorerInvocationRequest`.
6. Do not reserve a call-ledger entry and do not call any scorer.  No candidate
   reaches the real call boundary; rows are `NOT_RUN` with `score_status
   NOT_SCORED`, stage `PLAN`, and `call_attempted=False`.
7. Return an immutable `ScoringRunResult` with planned requests,
   `authorization_status="PREPARATION_ONLY"`, `real_scorer_call_count=0`, and
   `real_scorer_call_approved=False`.

The request is a validated, non-callable carrier.  Its `authorization_status` is
always `NOT_APPROVED_FOR_REAL_CALL`; `call_attempted`, `real_scorer_called`, and
`real_scorer_call_approved` are always `False`.  `attempt_real_scorer_call(request)`
unconditionally raises `RealScorerCallBlockedError` with the request's
`call_plan_sha256`; it never imports or invokes the real scorer.  A future
approval-gated integration would have to replace that boundary explicitly after a
separate review.

## 6. Call ledger and failure accounting

`ScoringCallLedger` tracks:

- approval claims (`used_approvals`), one per successful approval verification;
- per-call entries reserved with candidate/proposal/context/backend identity;
- final statuses `SUCCEEDED`, `FAILED`, or `CANCELLED` (entries begin as
  `ATTEMPTED` when reserved).

Only SF-0 mock calls create call entries.  SF-1 dry-run creates no entries and
records `call_attempted=0`; the claimed approval is still consumed.  Caps are
enforced before reserving an entry: candidates beyond `max_calls` are `NOT_RUN`
rows with stage `CAP` and error `CALL_CAP_EXCEEDED`, not silent drops.  A mock
scorer may raise `ScoringCallCancelled` to produce a `CANCELLED` ledger entry and
a failed receipt (`CALL_CANCELLED`); ordinary exceptions become `FAILED` with
error `SCORER_RAISED`.  Non-finite results, non-real results, and overflow are
failed receipts with explicit error codes.

Every candidate in the input batch produces exactly one `RunnerScoreReceipt` row.
`ScoringRunResult.summary()` reports requested/pass/failed/not_run counts,
scored/not_scored counts, duplicate/cap/prep failure counts, `call_attempted`,
`real_scorer_called`, `failure_reasons`, and
`denominator_preserved = (pass + failed + not_run == requested)`.  A candidate
adapter failure is a `FAILED`/`NOT_SCORED` row at stage `PREP`; a duplicate is a
`NOT_RUN`/`NOT_SCORED` row at stage `DUPLICATE` with error `DUPLICATE_POSE`.

## 7. Duplicate policy

Duplicate detection uses the adapted proposal's canonical
`coordinate_evidence_sha256` within the one shared target context.  The first
candidate in requested order with that digest is the one scored/planned; every
later candidate with the same digest is recorded as `NOT_RUN`, `NOT_SCORED`,
stage `DUPLICATE`, error `DUPLICATE_POSE`, with a message naming the first
candidate id.  Duplicates do not consume call-ledger entries or call-cap budget.
Rows are never dropped and the requested count remains the denominator.

## 8. Per-candidate receipt schema

`RunnerScoreReceipt` is a frozen record with the runner identity fields:

- `run_id`, `approval_digest_sha256`, `target_id`, `candidate_id`, `source_kind`,
  `source_receipt_sha256`, `proposal_index`;
- `candidate_identity_sha256`, `context_fingerprint_sha256`, `scorer_id`,
  `scorer_version`, `scorer_config_fingerprint_sha256`, `backend_id`;
- `proposal_fingerprint_sha256`, `coordinate_evidence_sha256`, `row_status`,
  `score_status`, `stage`;
- `error_code`/`error_message`, `score`/`score_binary64_hex`;
- `call_ledger_id`, `call_attempted`, `call_plan_sha256`,
  `scorer_receipt_sha256`, and the receipt contract id.

There is deliberately **no original-score field**.  A successor receipt can only
be `SCORED` through an independent scoring call under this run's approval and
ledger, or be explicitly `NOT_SCORED`/`SCORE_FAILED`.  A missing original value
cannot be inherited: the schema has nowhere to carry one.  Identity checks enforce
original candidates have no search receipt and successors carry a search receipt.

## 9. Backend/extension/config identity binding at the boundary

The runner verifies, in order and fail-closed:

- context/binding consistency at construction (`CONTEXT_MISMATCH`,
  `SCORER_IDENTITY_MISMATCH`, `SCORER_CONFIG_MISMATCH`);
- the injected scorer seam's identity, config, and backend id against the shared
  context and binding for SF-0;
- reviewed interface facts (module/qualname, scorer id/version, score parameters,
  absence of a context parameter, identity/bound-state assertions) for SF-1;
- approval digest and every approval field against the exact batch, context,
  binding, backend, source SHA, scorer config, cap, and window;
- at each candidate: proposal/context/binding fingerprints and shapes before a
  call or plan; the call plan's proposal fingerprint; request consistency with the
  plan; the blocked guard before any real call.

For SF-0, the binding's implementation-source SHA is the reviewed stand-in digest
recorded in the receipt/result; the mock seam exposes no module code to hash.  For
SF-1, the reviewed interface facts identify the real class but the class is only
inspected, never constructed.

## 10. SF-1 dry-run scenario and blocked boundary

The canonical synthetic SF-1 dry-run uses one eligible target and four candidates
(two original poses, two successor poses, all distinct in the fixture), an SF-1
approval with `max_calls=4`, a validated real-scorer binding, and synthetic
interface facts (or lazy interface introspection).  It produces:

- four planned `RealScorerInvocationRequest` objects with call plans and proposal
  fingerprints;
- a result summary with `requested=4`, `planned=4`, `not_run=4`,
  `not_scored=4`, `call_attempted=0`, `real_scorer_called=0`;
- no call-ledger entries for the run;
- a deterministic guard error from `attempt_real_scorer_call(...)`:
  `RealScorerCallBlockedError` carrying the call-plan SHA and
  `call_attempted=False`, `real_scorer_called=False`.

The synthetic-interface evidence also verifies SF-0 mock scoring and a real
interface-facts SF-1 dry-run without instantiating `ChemistryPoseScorerV1`.  No
real CASF file is opened, no receptor/ligand coordinates are loaded, and no
scoring physics are evaluated.

## 11. Not verified / open gaps before any real-scoring approval

- **No real scorer call and no physics.**  SF-0 mock values are synthetic; SF-1
  only validates structure and the blocked guard.  Real docking scores, physics,
  and ranking behavior are unverified.
- **The approval digest is integrity-only.**  It is not a signature, keyed MAC, or
  external authorization record.  Protection against a caller who can construct
  arbitrary approval objects is out of scope for this in-process model.
- **The call guard is an in-process boundary.**  A future implementation that
  unlocks real calls must replace `attempt_real_scorer_call` and add its own
  separate approval/audit mechanism; no such switch exists here.
- **Per-target context inputs are caller-authenticated.**  The loader seam trusts
  the identity bundle supplied by the caller; this wave does not load or validate
  real receptor, ligand, pocket, charge, or reference files.
- **No production activation.**  No pipeline, `__init__.py`, production scorer, or
  CASF input was changed; no real scoring has been approved or executed.
- **Cost estimate is unchanged.**  Wave 3 does not add a new scoring-cost model;
  the deterministic Wave 1/2 batch cost estimate remains a proxy, not timing.

## 12. Tests and evidence

Unit tests:

```
python3 -m pytest \
  tests/unit/test_r7_sf_wave3_context_contract.py \
  tests/unit/test_r7_sf_wave3_runner.py -q
```

Wave 1 and Wave 2 regression suites remain runnable with
`tests/unit/test_r7_sf_*.py`.  Wave 3 evidence is under
`r7-evidence/r7-sf-wave3/` (verification script, JSON, tests log, file manifest).
Wave 2 evidence remains untouched under `r7-evidence/r7-sf-wave2/`.

## 13. Wave 4 addendum — persistent ledger and real-scorer input path

Wave 4 keeps the Wave 3 approval-gated/mock/dry-run behavior and blocked real-call
guard, and adds the two prerequisites needed before any future real scoring
request can be considered, still with **zero real scorer calls** and **no real
CASF inputs**.

### 13.1 Persistent call ledger

`ScoringCallLedger` remains the in-memory ledger used by existing Wave 3 calls
(default behavior is unchanged).  Wave 4 adds
`PersistentScoringCallLedger(path, ledger_id=...)`, which is passed explicitly as
`ExternalScoringRunner(..., ledger=...)` and implements the same
claim/reserve/finalize surface against a directory on disk.

Contract strings:

- `PERSISTENT_LEDGER_CONTRACT = "r7-sf-external-scoring-persistent-ledger/1.0.0"`
- persistent call records: `PERSISTENT_CALL_RECORD_CONTRACT =
  "r7-sf-external-scoring-persistent-call/1.0.0"`
- legacy status vocabulary remains `ATTEMPTED`/`SUCCEEDED`/`FAILED`/`CANCELLED`;
  each persistent record also exposes `state` in
  `started`/`completed`/`failed` and a `failure_class` in
  `FAILED_PRE_CALL`/`FAILED_CALL`/`FAILED_PERSISTENCE`.
- `not_run` is an accounting state derived from published result rows, not a
  reserved call record.

Durability and replay protection:

- `claim_approval` creates `claims/<approval_digest>.json` exclusively
  (`open(path, "x")`), never overwriting or deleting an existing claim.  A
  restart re-reads claims from disk, so replaying a claim is rejected with
  `APPROVAL_REUSED`.
- `reserve_call` writes a `started` call record exclusively immediately before
  the runner invokes the scorer seam.  The reservation is persisted before the
  call and consumes the approval call budget; if the process dies mid-call the
  reservation remains and is never silently released or retried.
- `finalize_call` writes the final state (`completed` or `failed`/`cancelled`)
  via a same-directory temporary file plus `os.replace`, then reload-verifies.
- `publish_result`/`load_result` publish a complete or partial run result the
  same atomic way and reload-verify it.  Partial durable results and prior
  evidence are preserved; nothing is overwritten or deleted on failure.
- persistence failures are raised as `FAILED_PERSISTENCE`; the runner stops and
  the durable state remains for investigation.

Accounting exposes `state_counts()`, `failure_class_counts()`, and `snapshot()`
(including `snapshot_sha256`).  `not_run` rows count in the denominator with
`pass + failed + not_run == requested`; `started` reservations count as consumed
call attempts even if no result row was published before an interruption.
Backward compatibility: Wave 3 tests continue to use the default in-memory
ledger; the Wave 3 runner contract string is unchanged.

### 13.2 Real-scorer input preparation path

New module `betelgeuze_engine_v2/docking/external_real_scorer_inputs.py`
(preparation only; its code does not resolve, import, instantiate, or call a
scorer to build inputs):

- `PREPARED_TARGET_INPUT_CONTRACT =
  "r7-sf-external-prepared-target-scoring-inputs/1.0.0"`,
  `PREPARED_CANDIDATE_INPUT_CONTRACT =
  "r7-sf-external-prepared-candidate-scoring-input/1.0.0"`.
- `prepare_target_scoring_inputs(target_id, loader=..., registry=..., scorer_pin=...)`
  acquires the single shared target context via
  `external_target_context_contract.build_shared_target_context` (loader called
  at most once; a different context for the same target is rejected).  It binds
  the per-target receptor/pocket/reference/topology/charge/scorer identity and
  constructs a `CandidateScorerBinding` from the validated pin.
- `ScorerIdentityPin` statically pins the scorer source file SHA-256, the
  reviewed `ChemistryPoseScorerV1` module/qualname, native extension path/SHA-256
  and `Cargo.lock` path/SHA-256, `rust_cpu_required` backend/version, rustc
  version, target triple, build flags, config SHA-256, and backend receipt.
  `NativeExtensionIdentityPin.verify()` hashes file bytes and does not import
  the native module; `ScorerBackendReceiptBinding.receipt_sha256` mirrors the
  scorer_v1-compatible backend receipt projection so it can bind the connector's
  `backend_receipt_sha256`.  Implicit fallback is rejected.
- `prepare_candidate_scoring_input`/`prepare_candidate_scoring_inputs` reuse
  `external_pose_adapter.adapt_external_pose` for atom mapping, topology, charge,
  reference, units, and geometry verification (no duplicated scoring logic).
  Original and successor inputs are independent records; the prepared receipt
  carries no score, parent-score, or inherited-score field, and an original with
  a score-bearing receipt is rejected.
- The existing blocked entry point (`attempt_real_scorer_call`) is unchanged and
  still always raises `RealScorerCallBlockedError` with
  `call_attempted=False`/`real_scorer_called=False`.  No enable switch or
  approval-gated execution path was added by Wave 4.  The SF-1 request document
  is [R7-SF-1-SCORING-EXECUTION-REQUEST.md](R7-SF-1-SCORING-EXECUTION-REQUEST.md),
  and it remains **PENDING APPROVAL / HOLD**.

The real scorer call count for Wave 4 remains 0; no scorer is instantiated or
invoked, and no real receptor/ligand/CASF input is loaded.  As in earlier waves,
importing any `betelgeuze_engine_v2.docking` submodule executes the package
`__init__`, which already imports `scorer_v1`; this is a module import only and
creates no scorer object.  Wave 4 evidence is under
`r7-evidence/r7-sf-wave4/`.
