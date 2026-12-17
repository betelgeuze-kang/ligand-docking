# R7-SF-1 Scoring Execution Request (Wave 5 — SF1_EXECUTABLE_READY_FOR_REVIEW — PENDING APPROVAL / HOLD)

**Status: `SF1_EXECUTABLE_READY_FOR_REVIEW` / PENDING APPROVAL / REAL-SCORER CALL HOLD.**
This document is an execution request, not an approval artifact and not an
authorization to score.  Wave 5 adds the approval-gated execution entry point
(`docs/r7/R7-SF-1-EXECUTION-ENTRY.md`) and synthetic 1gpk shared-context
preparation using source, synthetic, mock, and dry-run evidence only.  The
actual `ChemistryPoseScorerV1` / native scorer call count in Wave 5 is **0**.
No real CASF input is loaded and no minimization or docking is run.

This request may be considered only after ALL of the following exist:

1. Agent A's real candidate population has been produced and independently
   confirmed, including a population artifact with a recorded full SHA-256.
2. The deterministic target/candidate selection below has been executed by a
   recorded, reproducible script and its selection record has been frozen.
3. MAIN has issued a complete `ScoringRunApproval` artifact and every placeholder
   in section 6 has been replaced by a full, non-zero SHA-256 or concrete value.
4. A separate change has added an approval-gated real-call entry point.  Wave 5
   provides that entry point (`run_approved_sf1_scoring`), but execution still
   requires a complete MAIN-issued `Sf1ExecutionApproval` artifact; this
   document does not issue it or enable a real call.  Publication of the Wave 5
   entry point is recorded as `SF1_EXECUTABLE_READY_FOR_REVIEW`.

Until then, the only permitted outcome is a dry-run / blocked call boundary with
`call_attempted=0` and `real_scorer_called=0`.

## 1. Preregistered selection rule (frozen before the population exists)

This rule is fixed by this document revision and must not be changed in response
to the observed population, scores, poses, RMSD, or expected ranking.  The
population is still **provisional** until Agent A's real population exists and
its schema/eligibility fields are confirmed; if Agent A's artifact cannot supply
the fields below, selection stops rather than being improvised.

Input: Agent A's population artifact at
`r7-evidence/r7-1a3b-rev7/selection/eligibility.rows.tsv` with full SHA-256
`21cde3350d29b6dff4b69cf6a27a2b45fb7fd6560d0d0242dda7e1b5947e9a18`.  The artifact must expose, for every row, at least:
`target_id`, `candidate_id`, `role` / `source_kind`, an explicit `PRIMARY`
eligibility marker, and enough evidence to decide eligibility without scoring.

Eligible pool (no exceptions unless a new protocol revision is approved before
the population exists):

- rows whose population status/eligibility is exactly `PRIMARY` and whose
  eligibility check passes as recorded by Agent A;
- only rows with unique `(target_id, candidate_id)` identifiers;
- no RMSD, coordinate-deviation, expected-score, mock-score, ranking, or
  convenience filter is applied.

Selection:

1. Sort every eligible row by the bytewise lexicographic tuple
   `(target_id, candidate_id)` ascending.
2. Select the `target_id` of the first sorted row.  This is the one eligible
   target for the SF-1 smoke request.
3. Within that target, sort eligible rows by `candidate_id` ascending using the
   same bytewise ordering and select the first four rows.
4. The request must contain exactly four candidates.  If the selected target has
   fewer than four eligible rows, STOP and request a protocol revision; do NOT
   pick another target or backfill from another target.  If it has more than
   four, the first four are selected and no replacement is permitted.

The selection script must write a record containing at least: population artifact
path and SHA-256, this rule identifier
`r7-sf1-preregistered-primary-candidate-id-v1`, sorted eligible rows, the chosen
target, the four selected candidate ids, the computed candidate-set digest
(`candidate_set_sha256`), and the record's own SHA-256.  Changing the rule or
population after seeing outcomes is a protocol violation and requires a new
request document and a new approval.

Placeholders (to be filled only by executing the frozen rule):

- selected `target_id`: `1gpk`
- selected candidates (deterministic, four): `1gpk_159`,
  `1gpk_182`, `1gpk_194`, `1gpk_231`
- candidate-set SHA-256: `948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489`
- selection record SHA-256: `5b282ffcd1163cdfd0c93076b8ba1b6b13374f3ab3a1415fecfa99bf3553d996` (`r7-evidence/r7-sf-1-selection/selection.json`)
- selection JSON internal `selection_sha256` field (used by the execution entry
  approval): `cc8ccbd44f54cbd53fd0d700b8383e10123978b61909bc74e6360863f7d870fd`

The four candidates are independent geometry+identity records (original and
successor as supplied by the population).  A successor input carries its own
search receipt and is never given an original's score; no inherited score is
accepted.  All four use one shared per-target receptor/pocket/reference/charge
context and one validated real-scorer identity binding.

## 2. Scope and budget caps

- Scope: `SF-1`, one target, exactly four candidates.
- `max_calls = 4` in the approval artifact.  One approval claim only.
- At most one scorer call per candidate, no retries, no additional calls after
  any failure.  Every reserved call consumes one unit of the cap whether it
  completes, fails, or is interrupted.
- Wave 5 calls: **0**.  Wave 5 adds the blocked-by-default entry point and
  synthetic verification only; it does not invoke a real scorer.
- Physical resource budget (wall-clock / memory): the Wave 6 entry point
  enforces a **60 s per-call hard cap** inside a **300 s hard total wall-clock
  limit** and a **4 GiB resident-memory hard limit**, via
  `wall_seconds = min(60.0, remaining_total_budget)`,
  `SF1_MAX_WALL_SECONDS = 300.0` and
  `SF1_MAX_RSS_BYTES = 4 * 1024 ** 3`.  Breach stops the run immediately with
  `Sf1ResourceLimitError` (`WALL_CLOCK_LIMIT` / `RSS_LIMIT`), preserving partial
  rows and the `started` ledger record; no retry is permitted.  The earlier
  "reference" wording for the per-call value is corrected: it is a hard cap,
  never a soft or advisory budget.
- No minimization, docking, network access, or production pipeline activation is
  in scope.  No production defaults are changed.

## 3. Input and identity preparation required before a call

The approved run must use the Wave 4 input path rather than ad-hoc preparation:

- Acquire the one shared target context through
  `external_target_context_contract.build_shared_target_context` (registry
  reuse; a different context for the same target fails closed).  The context
  binds receptor, pocket, reference, ligand topology, partial charges, charge
  model, and scorer identity/config.
- Verify ligand atom mapping, topology, partial charges, reference, units, and
  geometry through `external_pose_adapter.adapt_external_pose` (no duplicate
  scoring logic in the request path).
- Execute only through the Wave 5
  `betelgeuze_engine_v2.docking.external_real_scorer_entry.run_approved_sf1_scoring`
  entry point, which verifies the complete `Sf1ExecutionApproval` (including the
  selection SHA, ordered candidate ids, entry-module code SHA, scorer identity
  SHA, and static identity pins) before creating a ledger root, resolving a
  scorer factory, or touching the scorer seam.  The default factory remains the
  blocked guard and never imports the native extension at module import time.
- Verify a static `ScorerIdentityPin`:
  - scorer source path and SHA-256;
  - native extension path and SHA-256, `Cargo.lock` path and SHA-256;
  - backend `rust_cpu_required`, backend version, rustc version, target triple,
    and build flags;
  - backend receipt binding (the receipt SHA must match the connector's
    `backend_receipt_sha256` and the scorer_v1-compatible projection);
  - scorer id/version/config matching the shared context.
- The scorer identity pin verification reads files and hashes bytes.  It must
  not import or instantiate `ChemistryPoseScorerV1` or the native extension to
  obtain identity.
- Prepare original and successor inputs independently; assert no score,
  parent-score, or inherited score field is present.
- The existing blocked entry point must remain blocked.  No enable switch is
  permitted.  A future real-call entry point is out of scope for Wave 4 and must
  validate a complete approval artifact before doing anything.

## 4. Denominator and failure accounting

For the SF-1 request the denominator is fixed at `requested = 4` and must always
satisfy:

`pass + failed + not_run == requested`

and every candidate appears exactly once.  Score status is `SCORED` or
`NOT_SCORED`; a failure never becomes a silent drop and never produces a numeric
score.

The persistent ledger owns durable states `started`, `completed`, `failed`, and
`not_run`:

- `started`: a call was durably reserved immediately before the scorer seam.
  The reservation survives a process crash; it is never silently released.
  A started entry interrupted by a crash counts against the approval's call
  budget and is not retried.
- `completed`: the call returned a valid result and the row/ledger were
  finalized.
- `failed`: the call was finalized as failed/cancelled, or a pre-call failure was
  recorded against the run.
- `not_run`: no call was reserved for that row (for example duplicate pose, cap,
  or an explicitly planned row).  `not_run` is an accounting state, not a
  reserved call record.

Failure classes are closed and must be reported separately:

- `FAILED_PRE_CALL`: candidate/preparation/identity/duplicate/cap failure before
  any call reservation; the native scorer was not called.
- `FAILED_CALL`: a durable `started` reservation existed and the scorer call or
  result validation failed/cancelled; the attempt consumes budget and is not
  retried.
- `FAILED_PERSISTENCE`: claim, reservation, finalization, result publication, or
  reload verification failed (including atomic-replace/reload failure).  The run
  stops immediately, the partial durable ledger is preserved, and no retry or
  cleanup deletion is allowed without investigation and a new approval.

The persistent ledger must:

- exclusive-create the approval claim (`open("x")` or equivalent), never
  overwrite an existing claim;
- reject a replay after process restart by reloading claims from disk;
- reserve the call durably immediately before the scorer call;
- finalize and publish results atomically (same-directory temporary file +
  `os.replace`) and reload-verify the published bytes;
- preserve partial results and never overwrite or delete old evidence/ledger
  records.

## 5. Approval artifact fields (placeholders — not issued)

The approval contract is
`r7-sf-external-scoring-run-approval/1.0.0`.  Fill every field with the real
value before issuing; all-zero or placeholder SHAs are rejected by the
connector/runner.  SHA cells below record a short prefix for review only; the
artifact itself must contain the full 64-hex digest.

| field | value |
| --- | --- |
| `contract` | `r7-sf-external-scoring-run-approval/1.0.0` |
| `approval_id` | `<APPROVAL_ID_ASSIGNED_BY_MAIN>` |
| `scope` | `SF-1` |
| `target_id` | `1gpk` |
| `candidate_set_sha256` | `948fd8fb…` (`948fd8fbeceb568c57accd4842939cfe101ac01dd159d3be4823c2bc1339c489`; full value in artifact) |
| `context_fingerprint_sha256` | `<sha256: pending; prefix ____; full value in artifact>` |
| `binding_sha256` | `<sha256: pending; prefix ____; full value in artifact>` |
| `backend_id` | `<APPROVED_BACKEND_ID>` |
| `implementation_source_sha256` | `<sha256: pending; prefix ____; full value in artifact>` |
| `scorer_config_fingerprint_sha256` | `<sha256: pending; prefix ____; full value in artifact>` |
| `max_calls` | `4` |
| `issued_at_utc` | `<YYYY-MM-DDTHH:MM:SSZ>` |
| `expires_at_utc` | `<YYYY-MM-DDTHH:MM:SSZ>` (must be after issue and before window end) |
| `approval_digest_sha256` | `<sha256: computed from the full payload>` |

Required pre-call binding evidence (recorded in the approval package and
verified before any call; these values are committed transitively by
`binding_sha256` / `backend_receipt_sha256` as described in section 3):

| evidence field | value |
| --- | --- |
| `scorer_identity_pin_sha256` | `<sha256: pending>` |
| `native_extension_sha256` | `<sha256: pending>` |
| `cargo_lock_sha256` | `<sha256: pending>` |
| `scorer_source_sha256` | `<sha256: pending>` |
| `backend_receipt_sha256` | `<sha256: pending>` |

Wave 5 wraps this run approval in `Sf1ExecutionApproval`
(`r7-sf1-execution-approval/1.0.0`), which is the artifact passed to
`run_approved_sf1_scoring`:

| field | value |
| --- | --- |
| `contract` | `r7-sf1-execution-approval/1.0.0` |
| `run_approval` | the complete `ScoringRunApproval` table above |
| `selection_sha256` | `cc8ccbd4…` (`selection.json` internal `selection_sha256`) |
| `selection_candidate_ids` | `["1gpk_159","1gpk_182","1gpk_194","1gpk_231"]` |
| `code_sha256` | `<sha256 of external_real_scorer_entry.py bytes; pending review>` |
| `scorer_identity_sha256` | `<sha256 of prepared ScorerIdentityPin; pending>` |
| `approval_digest_sha256` | `<sha256: computed from the full execution approval payload>` |

The approval is integrity-only (deterministic digest), not a signature or
external keyed authorization.  It must be verified by the existing approval
verification path against the exact batch, shared context, and candidate scorer
binding; target, candidate set, context, binding, backend, implementation
source, config, scope, expiry, and digest mismatches all stop the request before
a call.

## 6. Stop conditions

Stop immediately (no retry, no cleanup deletion, record ledger snapshot and
evidence) if any of the following occurs:

- Agent A's real population is absent, provisional, schema-incompatible, has
  duplicate identifiers, or the eligible pool cannot execute the frozen
  selection rule (including fewer than four eligible rows in the selected
  target);
- any selection was influenced by RMSD, expected score, ranking, or any other
  post-hoc signal, or the selection record SHA does not match the frozen record;
- approval artifact is missing, expired, malformed, digest-invalid, or any
  target/candidate-set/context/binding/backend/source/config check fails;
- the persistent ledger path is not fresh, the approval was already claimed, a
  duplicate candidate/call is detected, or `max_calls=4` would be exceeded;
- any input, pin, receipt, topology, charge, reference, mapping, or geometry
  validation fails before a call;
- a real scorer call is requested without a complete valid approval, any
  unapproved backend/fallback is proposed, or any code attempt is made to enable
  an unapproved call path;
- any persistence error (`FAILED_PERSISTENCE`), atomic publish/reload failure,
  unexpected state inconsistency, process restart during a run, or resource cap
  breach occurs;
- any real CASF input outside the approved population scope, minimization,
  docking, network access, or production-default change is proposed.

If a call has already been reserved and any stop condition occurs, preserve the
`started`/`failed` ledger record, preserve any partial result, do not retry, and
require a new approval before any further call.

## 7. Explicit HOLD

**Actual scoring is on HOLD.**  Wave 5 status is
`SF1_EXECUTABLE_READY_FOR_REVIEW`: the approval-gated entry point and synthetic
1gpk shared-context preparation exist and are covered by synthetic/mock tests,
but this document does not issue an approval, does not authorize or perform a
real scorer call, does not add an enable switch, and does not load real CASF
inputs.  The reviewed scorer call count for Wave 5 is 0.  Issuing the
`Sf1ExecutionApproval` artifact, supplying the real `scorer_factory` adapter,
loading the approved real 1gpk inputs, and authorizing the actual 4-call run
remain separate, explicit, later actions requiring MAIN approval.
