# R7-SF-1 Real-Scorer Execution Entry (Wave 5 — SF1_EXECUTABLE_READY_FOR_REVIEW)

- **Status: `SF1_EXECUTABLE_READY_FOR_REVIEW` — PENDING APPROVAL / HOLD.**
- This document describes the reviewed, approval-gated entry point added in Wave 5.
  It is not an approval artifact and does not authorize a real scorer call.
- Wave 5 real `ChemistryPoseScorerV1` / native scorer calls: **0**.  No real CASF
  input was loaded, no minimization or docking was run, and no production path
  was activated.
- Entry module: `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`
  (`r7-sf1-real-scorer-entry/1.0.0`).  Shared 1gpk synthetic context:
  `betelgeuze_engine_v2/docking/external_synthetic_target_context.py`
  (`r7-sf1-synthetic-shared-context/1.0.0`).

## 1. Entry function

```python
run_approved_sf1_scoring(
    request, approval, *, ledger_root,
    scorer_factory=None, clock=None, resource_monitor=None,
) -> Sf1ScoringRunResult
```

Order of operations (all fail-closed):

1. `request` must be an `Sf1ScoringRequest`: prepared 1gpk target, exactly the
   four selected `ExternalPoseInput` candidates, `selection_sha256`,
   `selection_candidate_ids` (unique, matching the request candidate set).
2. `verify_execution_approval(approval, request, clock=clock)` completely checks
   the execution approval (section 2), the underlying `ScoringRunApproval`
   (scope, target, candidate-set SHA, context fingerprint, binding SHA, backend
   id, implementation source SHA, scorer config SHA, `max_calls == 4`, issue /
   expiry window, deterministic approval digest), the selection SHA and ordered
   candidate ids, code SHA, scorer identity SHA, and the static scorer identity
   verification.  **Any failure raises before a ledger root is created, before
   `scorer_factory` is invoked, and before any scorer seam is touched.**
3. Only then is `ledger_root` validated and the wall-clock/observed-RSS monitor
   started (the monitor observes parent peak RSS; it does not enforce the child
   RLIMIT_AS address-space cap).
4. The single-use `PersistentScoringCallLedger` claims the approval, reserves a
   durable call per candidate immediately before the seam, and publishes rows
   atomically.
5. The default `scorer_factory` is the blocked factory: it raises
   `RealScorerCallBlockedError` without importing or calling the native
   extension.  The native extension is never imported at module import time; the
   blocked default factory imports lazily and still raises.

Scorer seam contract: `scorer(pose, context) -> ScoreResult`.  `pose` is the
adapted `ExternalProposal` from the Wave 4 input path, `context` is the immutable
shared target context.  `ScoreResult` is
`betelgeuze_engine_v2.docking.external_real_scorer_entry.ScoreResult(score=...)`.
A non-`ScoreResult` return is a `FAILED_CALL` for that candidate.  The real
`ChemistryPoseScorerV1` adapter (when separately approved) is supplied only
through `scorer_factory`; no real adapter ships in Wave 5.

## 2. Approval artifact

Two nested contracts are required:

- `run_approval`: the existing `ScoringRunApproval`
  (`r7-sf-external-scoring-run-approval/1.0.0`), with
  `scope="SF-1"`, `target_id="1gpk"`, `max_calls=4`, full SHA-256 values for
  `candidate_set_sha256`, `context_fingerprint_sha256`, `binding_sha256`,
  `implementation_source_sha256`, `scorer_config_fingerprint_sha256`, backend id,
  valid UTC `issued_at_utc`/`expires_at_utc`, and its computed
  `approval_digest_sha256`.
- `identity`: the nested artifact is
  `Sf1ExecutionApproval` (`r7-sf1-execution-approval/1.0.0`) with:
  - `run_approval` (above),
  - `selection_sha256`: the `selection_sha256` field recorded inside
    `r7-evidence/r7-sf-1-selection/selection.json` (`cc8ccbd4…`; the SHA-256 of
    the selection JSON bytes themselves is `5b282ffc…`, both are pinned),
  - `selection_candidate_ids`: ordered four ids
    `["1gpk_159", "1gpk_182", "1gpk_194", "1gpk_231"]`,
  - `code_sha256`: `entry_module_source_sha256()` (SHA-256 of
    `external_real_scorer_entry.py` bytes),
  - `scorer_identity_sha256`: `request.prepared_target.scorer_pin.identity_sha256`
    (static `ScorerIdentityPin` identity),
  - `approval_digest_sha256`: deterministic digest over the full payload
    (domain `betelgeuze.r7_sf1_execution_approval/1.0.0`; computed and checked by
    the class; unknown or missing fields are rejected).

`Sf1ExecutionApproval.create(...)`, `.to_json()`, `.from_json()`,
`.from_dict()` and the `r7-sf-external-scoring-run-approval/1.0.0` nested
`ScoringRunApproval` round-trip.  SHA fields must be 64 lowercase hex; all-zero
placeholders are rejected.  The artifact is integrity-only (deterministic
digest), not a signature.

Refusal semantics:

- Missing / `None` approval: `ApprovalMissingError`.
- Malformed JSON, unknown contract, missing/unknown field, bad digest, invalid
  SHA, expired or not-yet-valid window: `ApprovalInvalidError` /
  `ApprovalMismatchError` with the specific code (for example
  `APPROVAL_DIGEST_MISMATCH`, `APPROVAL_REUSED`, `APPROVAL_EXPIRED`,
  `SELECTION_SHA_MISMATCH`, `SELECTION_IDS_MISMATCH`, `CODE_SHA_MISMATCH`,
  `SCORER_IDENTITY_MISMATCH`).
- Missing/mismatched candidate, reordered selection, candidate swap, mixed
  target/context: `Sf1ContextError` before any ledger claim.
- Ledger approval errors preserve the underlying code (F5 fix): a replay is
  `APPROVAL_REUSED`; a broken claims path is `LedgerStorageError`
  (`FAILED_PERSISTENCE`), never `APPROVAL_REUSED` (F1 fix).
- All refusal paths guarantee `scorer_factory` was not called and the mock/real
  scorer seam was not invoked; tests assert exact call counts.

## 3. 1gpk shared context (synthetic only)

`build_synthetic_shared_context("1gpk")` constructs one deterministic,
immutable `Sf1SyntheticSharedContext` with:

- receptor atom order (chain, residue, atom name, element, coordinates),
- ligand topology and atom order (elements, bonds, atom mapping),
- partial-charge / protonation policy (charge model id, net charge, per-atom
  charges matching the topology),
- ligand reference (reference fingerprint and identity),
- pocket / receptor subset (selection rule, selected receptor atom subset),
- candidate proposal fingerprint basis (ordered four candidate inputs),
- unit and chemistry parity checks (`units == "angstrom"`, element set,
  charge sum, topology digest, reference digest).

Each context has a canonical digest and identity SHA; candidates reference the
context fingerprint.  `Sf1SyntheticContextRegistry` reuses the context for a
target and rejects a second context for the same target.  Mixing targets,
contexts, candidate ordering, duplicates, candidate swaps, or unknown/extra
candidates raises `Sf1ContextError` (fail-closed) rather than scoring.  The
context is synthetic evidence for the 1gpk shape; it is not derived from a real
CASF input.

## 4. Resource and call-cap enforcement

- `max_calls = 4` fixed in `run_approval` (a different value fails approval
  verification); at most one scorer call per candidate, no retries.  Every
  reserved call consumes one unit whether it completes or fails.
- Wall clock: 300 s total (`SF1_MAX_WALL_SECONDS = 300.0`).
- Observed RSS limit: 4 GiB (`SF1_MAX_OBSERVED_RSS_BYTES = 4 * 1024 ** 3`,
  with legacy alias `SF1_MAX_RSS_BYTES`). This is distinct from the per-call
  virtual address-space cap (`SF1_MAX_ADDRESS_SPACE_BYTES`, child `RLIMIT_AS`)
  enforced by the supervisor; the two limits are not the same metric even
  though both use 4 GiB here.
- `ProcessResourceMonitor` (production default) measures wall time from
  `time.monotonic()` and observed peak RSS of the entry/parent process from
  `resource.getrusage(resource.RUSAGE_SELF).ru_maxrss` (not `/proc/self/statm`,
  and not the child worker's RSS). Both are sampled before the claim, before
  each reservation, and after each row. A breach raises `Sf1ResourceLimitError`
  with code `WALL_CLOCK_LIMIT` or legacy code `RSS_LIMIT`; the run stops
  immediately, partial rows and the `started` ledger record are preserved,
  and no retry occurs.  The monitor is injectable (`clock` and
  `resource_monitor` parameters) for deterministic synthetic tests; tests use a
  fake monitor, not real resource pressure.

## 5. Ledger semantics and failure accounting

- `PersistentScoringCallLedger` exclusive-creates the approval claim; replay
  after restart is rejected from disk; each call is `started` before the seam
  and finalized `completed`/`failed`; rows and results are published atomically
  (temp file + `os.replace`) and reload-verified.
- F1: a regular file at `<ledger-root>/claims` (or `calls`, `results`, or a
  digest directory) is a storage error: `LedgerStorageError` with
  `code == FAILED_PERSISTENCE`.  It is never reported as `APPROVAL_REUSED`.  A
  genuine duplicate claim remains `APPROVAL_REUSED` and is not a
  `LedgerStorageError`.  Repairing the path and retrying a fresh claim is
  possible only because the failed claim wrote nothing.
- Per candidate row: `score_status` is `SCORED` (with explicit score and no
  inherited score field) or `NOT_SCORED`.  Original and successor inputs are
  independent; no successor ever inherits an original score.
- Denominators are preserved: `requested == 4`,
  `scored + failed + not_run == requested`, and every candidate appears exactly
  once.  A failure is never dropped and never becomes a numeric score.
  Failure classes: `FAILED_PRE_CALL`, `FAILED_CALL`, `FAILED_PERSISTENCE`.
  Failed candidates remain in `attempted`.
- Every attempted row carries `call_ledger_id`, the id of its persistent
  ledger entry (`call-000001`, ...).  Ledger accounting counts each linked
  entry exactly once; published rows are not counted again as unlinked
  failures (F8 fix).
- Scorer error messages use one truncation rule in both result rows and ledger
  entries: `SF1_ERROR_MESSAGE_MAX_LENGTH = 500` (F7 fix).  The row and its
  entry always carry the same bounded text.
- `verify_sf1_result_payload` re-validates every row through the
  `Sf1ScoredRow` contract (mixed status/score, score presence, closed sets),
  rejects a per-row `real_scorer_called=true` flag, rejects duplicate
  `candidate_id` rows, and requires `call_ledger_id` even for re-signed
  payloads (F6 fix).

## 6. Static scorer identity verification

`verify_scorer_identity(pin)` returns `ScorerIdentityVerification` with status
`VERIFIED`, `MISMATCH`, or `UNAVAILABLE` (with `detail`, `pin_identity_sha256`, and per-pin `checks`).  It hashes source / extension / Cargo.lock bytes when present and
compares them to the static pins and receipt binding; it never imports,
instantiates, or executes the scorer or native extension.  `UNAVAILABLE` is
allowed only when the pinned files are absent from the static review environment
and no hash comparison contradicts the pins; an incorrect hash is `MISMATCH` and
blocks the entry point.

## 7. Evidence and remaining steps for the actual 4-call run

- Wave 5 evidence: `r7-evidence/r7-sf-wave5/` (`verify_wave5.py`,
  `wave5-verification.json`, `FILE-SHA.tsv`, pytest/ruff logs); validated with
  `python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/r7-sf-wave5/FILE-SHA.tsv`.
- Tests are synthetic/mock only:
  `tests/unit/test_r7_sf_wave5_entry.py`,
  `tests/unit/test_r7_sf_wave5_context.py`,
  `tests/unit/test_r7_sf_wave5_ledger_f1.py`.
- Still needed before the actual 4-call run (not part of Wave 5): MAIN-issued
  `Sf1ExecutionApproval` artifact containing the fully populated nested
  `ScoringRunApproval` (all real SHA-256 values above), full pin values
  (`scorer_identity_pin_sha256`, `native_extension_sha256`, `cargo_lock_sha256`,
  `scorer_source_sha256`, `backend_receipt_sha256`), a real review-approved
  `scorer_factory` adapter for `ChemistryPoseScorerV1`, the real 1gpk preparation
  inputs (synthetic context is not a substitute for the approved real input
  path), and a fresh `ledger_root`.  Until then the entry point remains
  **PENDING APPROVAL / HOLD** and the real call count is 0.

## 8. Wave 6 addendum — execution entry changes (P0-1, P0-2, P0-3, P0-5)

This addendum supersedes Wave 5 statements where they differ.  Wave 6 remains
**PENDING APPROVAL / HOLD**; no real scorer call was made.

- **Factory separation and fail-closed default.**  The default scorer factory no
  longer silently returns a mock or blocks after a native import.  A real run
  must receive `supervisor` (Agent C's OS-supervisor hook) and `scorer_loader`
  (a trusted loader returning the already-loaded `ChemistryPoseScorerV1`
  session); otherwise the reservation is refused as a pre-call block.  A plain
  mock factory cannot be mixed with real hooks (`MOCK_REAL_MIXING`).  The
  adapter contract, runtime extension/Cargo.lock/source SHA-256 verification,
  common-context authority check, and `score_terms()` binding are specified in
  `docs/r7/R7-SF-1-REAL-SCORER-ADAPTER.md`.
- **Honest call accounting.**  Result payloads and ledger snapshots now include
  `call_accounting` (`r7-sf1-call-accounting/1.0.0`): reserved/started/completed/
  failed/not-run/budget-consumed, `real_scorer_calls`, native evaluator counters
  before/after, `calls_pre_call_blocked`, and `calls_contract_violations`.
  `calls_started` counts started attempts (finished or failed); a started
  exception is never reported as completed, and a reservation that never started
  consumes no budget.  See `docs/r7/R7-SF-1-CALL-ACCOUNTING.md` for the table and
  invariants.  `real_scorer_calls` counts completed real rows only; the entry's
  successful real call count therefore remains 0 in this wave.
- **Stop on first failure.**  The runner stops at the first scorer exception or
  return-contract violation, finalizes that call `FAILED`, persists the partial
  result, and raises.  The required matrix (started/completed/failed/not_run) is:
  normal `4/4/0/0`, first-call exception `1/0/1/3`, second-call return-contract
  violation `2/1/1/2`, third-call exception `3/2/1/1`.  Tests assert no retry and
  no later candidate is attempted.
- **Provenance.**  `ScoreResult` keeps `score` and adds the complete
  `scoring_terms` mapping plus proposal/context/config/backend bindings,
  config-fingerprint source, backend receipt, scorer kind, `native_called`,
  return-value digest, and `native_effective_config_status` /
  `native_effective_config_readback` fixed at `NOT_VERIFIED`.  Failed rows carry
  only known provenance and no fabricated score/terms.
- **Supervisor boundary.**  OS limits are delegated to the injected supervisor;
  this entry does not impose rlimits itself.  The expected minimal interface is
  `supervisor(worker_module, worker_attr, payload, *, wall_seconds,
  memory_bytes) -> outcome(status, started, payload, error)`; the adapter clamps
  wall time to 60 s per call and the remaining total budget, and treats
  `started=False`/`limits_unavailable` as pre-call refusal.  The real provider is
  `betelgeuze_engine_v2/docking/scorer_resource_supervisor.py` (Agent C), wired
  by MAIN.
- **Wave 6 evidence.**  See `r7-evidence/r7-sf-wave6/` (pytest/ruff logs, manifest
  and FILE-SHA.tsv) and the new unit tests
  `tests/unit/test_r7_sf_wave6_accounting.py`,
  `tests/unit/test_r7_sf_wave6_adapter.py`,
  `tests/unit/test_r7_sf_wave6_provenance.py`.

## Addendum — Wave 7 terminology and worker seam (2026-12-15)

- The 4 GiB tree contains two independent limits, kept separate here:
  `SF1_MAX_ADDRESS_SPACE_BYTES` for the per-call child `RLIMIT_AS` virtual
  address-space cap (passed to the supervisor as legacy `memory_bytes`), and
  `SF1_MAX_OBSERVED_RSS_BYTES` / legacy `SF1_MAX_RSS_BYTES` for the entry
  monitor's observed parent peak RSS. The result `resource` object keeps legacy
  `max_rss_bytes` (observed-RSS monitor limit) and adds
  `max_observed_rss_bytes` and `max_address_space_bytes`.
- The Wave 7 production worker seam is documented in
  `docs/r7/R7-SF-1-NATIVE-WORKER.md`: approved `worker_module`/`worker_attr`,
  mock/fake/synthetic/stub/dummy rejection, strict worker-response validation,
  and the distinct `build_test_double_scorer_factory` test seam. Wave 7 adds no
  new entry contract version; previous contracts remain intact.
