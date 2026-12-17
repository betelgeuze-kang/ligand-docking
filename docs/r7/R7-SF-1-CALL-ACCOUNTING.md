# R7-SF-1 Call Accounting (Wave 6 — P0-2)

- **Status: honest accounting implemented; scoring remains PENDING APPROVAL / HOLD.**
- Contract: `r7-sf1-call-accounting/1.0.0`, carried in result payloads and
  ledger snapshots as `call_accounting`.
- Real scorer calls in Wave 6 tests: **0**.  Tests use synthetic/mock scorers and
  a fake supervisor.

## 1. Counters (11 required fields plus contract marker)

| Counter | Meaning |
| --- | --- |
| `calls_reserved` | Durable ledger call entries reserved immediately before a candidate's seam. A reserved entry is written before the scorer is invoked. |
| `calls_started` | Calls whose scorer seam was actually entered (after factory/loader returned a callable). Includes calls that later fail or violate the return contract. |
| `calls_completed` | Started calls that returned a valid `ScoreResult` and were finalized `SUCCEEDED`. |
| `calls_failed` | Started calls that raised an exception or returned an invalid result. `calls_started == calls_completed + calls_failed`. |
| `calls_not_run` | Requested candidates never started and never blocked pre-call: `requested - calls_started - calls_pre_call_blocked`. |
| `calls_budget_consumed` | `calls_started`. A reservation alone consumes no budget; a started-and-failed call does. |
| `real_scorer_calls` | Successfully completed rows produced through the production seam (each has `native_called=true` and `real_scorer_called=true`). Mock/test-double rows never count here; failed real calls are not counted here (see note). |
| `native_evaluator_calls_before` | Injected native evaluator counter read once before any call (must be a non-negative integer; invalid counters fail closed). |
| `native_evaluator_calls_after` | Same counter read after the run or after the first failure (best effort; `None` if unavailable). |
| `calls_pre_call_blocked` | Reservations refused before a scorer started: approval-required gate, missing factory/loader/supervisor, loader/identity/authority refusal, or supervisor `started=False` / `limits_unavailable`. |
| `calls_contract_violations` | Started calls whose return was not a `ScoreResult` (counted in addition to `calls_failed`). |

Note on `real_scorer_calls`: it counts **completed real rows** only. Attempts
that started and then failed remain visible as `calls_started` / `calls_failed`
and as failed rows with `real_scorer_called=false`; this is what makes
`real_scorer_calls` agree with the verified result summary and prevents a failed
native call from being reported as a completed real score.  `calls_budget_consumed`
still charges every started call.

Invariants re-verified on every payload (including partial/persisted payloads):
`calls_started == calls_completed + calls_failed`;
`calls_started + calls_pre_call_blocked <= calls_reserved <= requested`;
`calls_budget_consumed == calls_started`;
`calls_not_run == requested - calls_started - calls_pre_call_blocked`;
`real_scorer_calls` equals the count of scored rows with `real_scorer_called`;
and `native_evaluator_calls_after` is `None` or `>= before`.

## 2. Stop-on-first-failure matrix (P0-3)

The runner stops immediately on the first scorer exception or return-contract
violation.  It does not retry and does not continue to later candidates.  The
required `(started, completed, failed, not_run)` tuples are:

| Scenario | Started | Completed | Failed | Not run |
| --- | ---: | ---: | ---: | ---: |
| Normal completion (4 calls) | 4 | 4 | 0 | 0 |
| First call raises | 1 | 0 | 1 | 3 |
| Second call returns a contract violation | 2 | 1 | 1 | 2 |
| Third call raises | 3 | 2 | 1 | 1 |

For each failure the durable ledger entry is finalized `FAILED`, the failed
row is appended (with its `call_sequence`, `call_ledger_id`, bounded error
message, and `call_attempted=true` for a started call), and the partial result
is published atomically and can be reloaded and verified.  The run then
re-raises; no later candidate is attempted.

## 3. Pre-call refusals and the supervisor boundary

- Missing approval/gate: the entry reserves the call, the factory refuses with
  `REAL_SCORER_CALL_BLOCKED`, accounting records `calls_pre_call_blocked=1`,
  `calls_started=0`, `calls_budget_consumed=0`, and the row has
  `call_attempted=false`.  A failure to start is never charged to the budget.
- Supervisor `started=False` (including `limits_unavailable`): same pre-call
  treatment; no worker ran.
- Supervisor timeout/memory/crash/protocol error (`started` true or unknown):
  the call was consumed: `calls_started=1`, `calls_failed=1`,
  `calls_budget_consumed=1`, row `call_attempted=true`, and no retry.
- A worker that starts and returns a malformed/misbound terms payload is a
  started failure (`calls_failed=1`, `calls_budget_consumed=1`); the error code
  is the adapter's return-contract/adapter code.
- A plain mock factory combined with any real hook is rejected **before** the
  ledger is touched with `Sf1ContextError("MOCK_REAL_MIXING")`.
- Reusing an approval that has a durable claim is rejected with
  `ApprovalMismatchError` / `APPROVAL_REUSED` and no new call is made.

## 4. Ledger and persistence

`PersistentScoringCallLedger.publish_result` refuses to overwrite an existing
persisted result for the same approval/run (`LedgerStorageError`,
`FAILED_PERSISTENCE`) before calling the atomic replace.  Snapshots expose
`entry_count`, `used_approval_count`, `state_counts`, and
`failure_class_counts`; each reserved call has exactly one entry and each entry
is linked by `call_ledger_id` from its row.

## Addendum — Wave 7 production worker accounting (2026-12-15)

- The production path now uses the approved native worker seam
  (`betelgeuze_engine_v2.docking.external_real_scorer_worker:score_pose`) and
  rejects mock/fake/synthetic/stub/dummy or unlisted worker targets with
  `SCORER_WORKER_NOT_APPROVED` before the supervisor starts. Factory/session
  refusals before any call are `FAILED_PRE_CALL` entries and consume no call
  budget (`calls_reserved` increments, `calls_budget_consumed` does not).
- A started supervisor call that ends in timeout, memory/crash/protocol error,
  or a rejected/tampered worker payload remains a started failure:
  `calls_started`/`calls_failed`/`calls_budget_consumed` count it exactly once,
  the ledger entry is `FAILED`, the failed row has `call_attempted=true`, and
  the partial result (when rows exist) is published without retry. Pre-start
  supervisor refusals (`started=false`/`limits_unavailable`) are reclassified
  pre-call: `calls_started=0`, `real_scorer_calls=0`, `calls_pre_call_blocked=1`,
  and legacy `calls_budget_consumed=0`.
- `real_scorer_calls` counts only completed rows from the production
  `ChemistryPoseScorerV1` seam; the explicit test-double seam
  (`build_test_double_scorer_factory`) and mock rows never increment it.
  `native_evaluator_calls_before/after` remain unchanged unless a real
  production evaluator counter is provided by the caller.
- Terminology for limits: the 4 GiB supervisor `memory_bytes` argument is the
  child `RLIMIT_AS` virtual address-space cap
  (`SF1_MAX_ADDRESS_SPACE_BYTES`), not observed RSS. The entry's legacy
  `RSS_LIMIT`/`max_rss_bytes` refer to the separate observed parent peak-RSS
  monitor limit (`SF1_MAX_OBSERVED_RSS_BYTES`); result `resource` also reports
  `max_observed_rss_bytes` and `max_address_space_bytes`. No Wave 7 contract
  version was renamed; previous contracts remain intact.
