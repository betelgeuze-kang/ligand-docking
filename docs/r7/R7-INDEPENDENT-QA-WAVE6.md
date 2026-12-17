# R7 Wave 6 independent QA — OS resource supervisor and scoring readiness (Agent C)

Worktree: `.worktrees/r6`. Scope: P0-4 implementation plus independent QA for
Wave 6. All tests, audit checks, and evidence in this wave are synthetic and
static: **no real scorer call, no native extension call, no CASF loading, no
molecule operation, no minimization or docking was executed**. The evaluator
counter remains **evaluator=104** (no real calls were made). Independent QA
tests use fake scorer objects and synthetic subprocess workers in temporary
directories.

## 1. Decision: per-candidate 60 s is a hard cap

The old request wording described `60 s/call` as a "reference" value. That
wording is superseded and corrected by this wave:

* **60 s per candidate call is a hard cap**, enforced for every real scorer
  call as `wall_seconds = min(60.0, remaining_total_budget)`.
* **300 s is a hard total wall budget** for the approved run; the per-call cap is
  always clamped by the remaining total budget. The supervisor kills the worker
  process group at the enforced deadline. There is no extension, no grace
  period, and **no retry** after a timeout, crash, memory kill, or any other
  non-`ok` supervisor outcome.
* **4 GiB is the per-call memory budget**, enforced in the child with
  `RLIMIT_AS` before the worker module is imported; if the platform cannot
  provide POSIX `RLIMIT_AS`/process-group kill (e.g. Windows), execution is
  refused **before** the worker starts (`limits_unavailable`).
* `docs/r7/R7-SF-1-SCORING-EXECUTION-REQUEST.md` states the same decision:
  a **60 s per-call hard cap** inside a **300 s hard total wall-clock limit**
  and a **4 GiB resident-memory hard limit**; the earlier "reference" wording
  is explicitly corrected to "hard cap".

## 2. Supervisor module

`betelgeuze_engine_v2/docking/scorer_resource_supervisor.py` is standalone and
uses only the standard library. Importing the module file does not import
`torch`, RDKit, NumPy, the native extension, or any `betelgeuze_engine_v2`
submodule. The worker child loads the supervisor module by file path, so it does
not execute the docking package `__init__` either. (Importing the module through
the `betelgeuze_engine_v2.docking` package would execute that pre-existing
package `__init__` first; the worker path avoids that.)

Public interface (for Agent B / MAIN):

```python
result = run_supervised_call(
    worker_module,              # importable dotted module name (str)
    worker_attr,                # callable attribute in that module (str)
    payload,                    # JSON-object mapping
    wall_seconds=min(60.0, remaining_total_seconds),
    memory_bytes=4 * 1024**3,
    python_executable=None,     # default sys.executable
    env=None,                   # default os.environ copy
    pythonpath=(),              # optional child sys.path prefix
    limits_available=None,      # injectable capability flag for tests
)
```

`worker_module:worker_attr` is imported in the child and called as
`worker(payload: dict) -> dict`. The worker must return a non-empty, strictly
JSON-serializable mapping (no NaN/Infinity). Request and response travel
through explicit temporary JSON files named on the child command line; the
child is never given a shell string and `shell=False` is always used.

`SupervisedCallResult` fields: `status`, `wall_seconds`, `wall_limit_seconds`,
`memory_bytes`, `worker_module`, `worker_attr`, `worker_pid`, `exit_code`,
`signal`, `signal_name`, `payload`, `error`, `error_type`, `started`,
`killed`, `limits_enforced`, `effective_memory_limit_bytes`, `attempts`,
`retry_allowed`, `stderr_excerpt`, `request_sha256`, `response_sha256`,
`contract`. Statuses: `ok`, `timeout`, `memory_exceeded`, `crashed`,
`protocol_error`, `limits_unavailable`. Every non-`ok` result is terminal for
the caller: the entry records a failed call and must not retry. `attempts` is 1
for a started worker and `retry_allowed` is always `False`.

### Classification policy

* `timeout`: parent deadline passed; the whole process group receives `SIGKILL`
  (a worker that ignores `SIGTERM` and grandchildren are covered by the group).
* `memory_exceeded`: child `RLIMIT_AS` hit / `MemoryError` (exit 86), or a
  memory-ish exit/signal (including a response-less `SIGKILL`). This is a
  conservative terminal policy, not proof that the kernel OOM killer fired.
* `crashed`: worker raises, exits non-zero, or dies from a non-memory signal
  (for example `os.abort()`).
* `protocol_error`: worker returns `None`, empty/non-object data, non-strict
  JSON, or a malformed/missing response file; import failure or non-callable
  target is also a protocol/configuration failure.
* `limits_unavailable`: platform lacks POSIX limits/process-group kill, or the
  injectable capability flag says unavailable. The worker is never started
  (`started=False`, `attempts=0`); this is a pre-run refusal.

## 3. Abuse / fault-injection matrix (supervisor)

Independent tests: `tests/unit/test_r7_independent_wave6_supervisor.py`
(52 tests). Workers are synthetic modules in temporary directories; no real
scorer is imported. Wall limits are 0.4–2 s and memory limits 96–512 MB so the
suite stays fast (total suite about 6.6 s).

| Fault / abuse | Injected worker / condition | Required supervisor result | Verified |
| --- | --- | --- | --- |
| Happy path | echo JSON object | `ok`, payload round-trips | yes |
| Slow worker | `time.sleep(60)` with 0.4 s wall | `timeout`, process group killed, `attempts=1`, `retry_allowed=False` | yes |
| Worker ignores SIGTERM | installs `SIG_IGN`, sleeps | still killed by group `SIGKILL` at deadline | yes |
| Grandchild process | worker spawns sleeping child | whole process group gone after timeout | yes |
| Memory hog | allocates beyond small limit | `memory_exceeded` (exit 86 / `MemoryError`) | yes |
| Explicit `MemoryError` | raises `MemoryError` | `memory_exceeded` | yes |
| Crash / non-zero exit | raises exception / `sys.exit(7)` | `crashed` | yes |
| Fatal signal | `os.abort()` | `crashed` (signal reported) | yes |
| Null / empty / non-object result | returns `None`, `{}`, list, scalar | `protocol_error` | yes |
| Non-strict JSON | returns NaN/Infinity | `protocol_error` | yes |
| Missing worker module / attr / non-callable | bad import target | `protocol_error`, no worker call | yes |
| Malformed response file | simulated / protocol violation | `protocol_error` | yes |
| Limits unavailable | injected `limits_available=False` (platform simulation) | `limits_unavailable`, `started=False`, `attempts=0`, worker never imported | yes |
| Platform check | `os.name`/`platform_limits_available` | Windows/non-POSIX refused pre-run | yes (unit check) |
| Shell metacharacters in payload/module | quotes, `;`, `$(...)` | no shell interpretation; literal values only | yes |
| Retry after termination | none exists in module | single `Popen`, no loop; `attempts=1`, `retry_allowed=False` | yes |
| Invalid arguments | bad wall/memory/module/attr/env | `ValueError` before any child | yes |

Limits of the evidence: `memory_exceeded` detection is the documented policy
above (RLIMIT_AS, child `MemoryError`, memory-ish exit codes/signals). A worker
that intentionally self-kills with `SIGKILL` is therefore classified
`memory_exceeded`; this is a conservative terminal classification, not a claim
that the kernel OOM killer proved an out-of-memory event. A worker that exits
without writing a response is classified from the parent-observed exit status
and response file; the tests prove the supervisor's classification and kill
behavior, not real native-scorer memory behavior.

## 4. Independent accounting / approval / contract tests

Wave 6 independent suite: **126 tests** (all passed):

| File | Tests | Focus |
| --- | --- | --- |
| `tests/unit/test_r7_independent_wave6_supervisor.py` | 52 | fault injection, kill, no retry, limits refusal |
| `tests/unit/test_r7_independent_wave6_accounting.py` | 6 | approval reuse, existing-result immutability, started-not-completed ledger, no retry, provenance |
| `tests/unit/test_r7_independent_wave6_contract.py` | 18 | 1.1.0 constants/contracts, mock/real mixing, call_accounting fields and tamper cases |
| `tests/unit/test_r7_independent_wave6_adapter.py` | 23 | blocked error, production/test-double factories, expected pins, supervisor invocation, no native import |
| `tests/unit/test_r7_independent_wave6_integration.py` | 27 | end-to-end entry matrix: success, failures, pre-call blocks, clamp, real supervisor protocol, limits unavailable, overwrite guard |

### Accounting matrix verified

* Top-level `call_accounting` (contract
  `r7-sf1-call-accounting/1.0.0`) carries 11 counters:
  `calls_reserved`, `calls_started`, `calls_completed`, `calls_failed`,
  `calls_not_run`, `calls_budget_consumed`, `real_scorer_calls`,
  `native_evaluator_calls_before`, `native_evaluator_calls_after`,
  `calls_pre_call_blocked`, `calls_contract_violations`. Existing top-level
  `real_scorer_calls` is kept equal to the accounting value.
* Validator invariants: `started == completed + failed`;
  `started + pre_call_blocked <= reserved`;
  `budget_consumed == started`;
  `not_run == requested - started - pre_call_blocked`;
  rows with `call_attempted=True` <= `started`; `summary.attempted` counts
  emitted rows (including a pre-call failed row), so `summary.not_run` matches
  accounting. Version 1.0.0 payloads remain accepted by the verifier with
  `real_scorer_called=False`/`summary.real_scorer_called=0`; 1.1.0 payloads
  require the internal accounting consistency above.
* **Pre-call refusal / `limits_unavailable`** (production, supervisor result
  `worker_started=False`): `reserved=1, started=0, completed=0, failed=0,
  pre_call_blocked=1, not_run=3, budget_consumed=0, real_scorer_calls=0,
  contract_violations=0`; row is FAILED/NOT_SCORED with
  `call_attempted=False`, `error_code=REAL_SCORER_CALL_BLOCKED`,
  `real_scorer_called=False`, `native_called=False`,
  `scorer_kind=ChemistryPoseScorerV1`; ledger entry is
  FAILED/FAILED_PRE_CALL. Factory/gate pre-call blocks (missing supervisor,
  loader, or native counter) also consume no budget and emit a ledger
  FAILED/FAILED_PRE_CALL entry without publishing a partial result; the
  original exception propagates. The `limits_unavailable` production path
  publishes the partial result with the pre-call row and re-raises
  `RealScorerSupervisorError(status="limits_unavailable")`.
* **Started-then-exception** (production): `started=1, completed=0, failed=1,
  budget_consumed=1`, pre-call block counter unchanged, `real_scorer_calls=0`
  (it counts only completed production real rows); row
  `call_attempted=True`, `real_scorer_called=False`, `native_called=False`
  (native_called is true only on successful real scoring rows); exception
  propagates, no retry, partial result preserved with remaining candidates
  counted `not_run`.
* **Success** (production): `reserved=started=completed=4`,
  `real_scorer_calls=4`, `native_called=True` and `real_scorer_called=True` on
  real rows, `calls_not_run=0`; row provenance includes `scoring_terms`,
  config/context/authority/backend-receipt fingerprints,
  `config_fingerprint_source`, `scorer_kind`, `return_value_digest`, and
  `native_effective_config_readback="NOT_VERIFIED"`.
* **Mock / test-double seam**: mock rows stay `scorer_kind="mock"` with
  `real_scorer_called=False`; passing a plain mock factory together with
  supervisor/loader/native-counter hooks raises `Sf1ContextError` code
  `MOCK_REAL_MIXING` before any ledger claim or call. The explicitly named
  test-double factory (`is_test_double_seam=True`) skips only native pin/class
  checks and still requires a supervisor and the authority/context checks.
* **Approval/ledger safety**: missing approval refuses before ledger/scorer;
  one approval claim only (reuse raises `ApprovalMismatchError` code
  `APPROVAL_REUSED` with zero additional supervisor calls); an existing
  published result is immutable (`ScoringRunnerError` FAILED_PERSISTENCE "result
  already exists; published results are immutable and cannot be overwritten");
  a started-but-unfinalized call is accounted as started, not completed, and
  cannot be retried/finalized twice; a failed finalization counts once.

### Findings and resolutions during Wave 6

* **W6-F1 (pre-call accounting) — fixed by B and independently verified.**
  Before the fix, a `limits_unavailable` supervisor result was counted as
  started/failed and budget-consumed; now it is pre-call with the matrix above.
  The C test
  `tests/unit/test_r7_independent_wave6_integration.py::test_production_limits_unavailable_should_be_pre_call_blocked`
  changed from `xfail` to a strict pass with the full accounting, row, and
  ledger assertions.
* **Run-id mismatch in Wave 5 tests — fixed.** The entry uses the approval
  artifact digest (`sf1-run-<artifact digest prefix>`); the old independent
  tests looked up `run_approval` digest. The ledger claim/result now use the
  artifact digest consistently and the tests pass.
* **Published-result overwrite guard — added.** `publish_result` refuses to
  overwrite an existing result; C's regression test verifies both the refusal
  and byte-for-byte unchanged first result.
* **Per-call 60 s clamp — added.** The entry exposes the remaining total wall
  budget to the adapter, which passes `min(60, 300 - elapsed)` to the
  supervisor. A synthetic `WallMonitor` test (`switch_at=3`, wall 280 s)
  verifies the supervisor receives 20.0 s for the fourth call.
* **Default native bypass / mock-real mixing — closed.** Entry's default
  factory is fail-closed; production identity/pins live in the adapter; the
  Wave 5 static tests were updated to the Wave 6 contract (see section 6).
* C did not modify Agent A/B product files, production defaults, or existing
  approved Wave 5 evidence.

## 5. Independent static readiness audit

`tools/r7/audit_wave6_scoring_readiness.py` is a read-only static audit of the
supervisor, entry, adapter, persistent ledger, and documents. It never imports
product modules or executes a worker. Output JSON records file SHA-256 hashes,
per-check PASS/FAIL, failed check ids, verdict, and `evaluator=104`.

Result at final verification: **33/33 checks passed, verdict PASS, 0 failed**.
Checks cover supervisor (stdlib-only, public API, six statuses, RLIMIT_AS,
process-group kill/no shell, limits refusal, no retry path), entry (contracts,
entry API, mock/real mixing rejection, call accounting fields, provenance
fields, approval-first, approval missing refusal, real path requires
supervisor, no native import, 60 s hard cap, supervisor statuses), adapter
(blocked error, factories, supervisor invocation/worker contract, expected
pins, no native import, explicit test double), runner (result immutability,
ledger snapshot accounting, failure classes, approval single use, no ledger
retry), and docs (60 s hard-cap wording, QA report).

Audited product files **frozen at Agent B's FINAL message (2026-12-15 12:39:50
KST)**; full hashes are in the evidence JSON:

| File | Bytes | SHA-256 |
| --- | --- | --- |
| `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py` | 31769 | `d603a60111fe5742fff19953be4a44bcbfb6bb8bf7c8c32ff6a8deedd750f071` |
| `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` | 85793 | `1ec1771d7f6df42da07ee5bd5dafbe2c6719d59614a2ff40f6615ce879904104` |
| `betelgeuze_engine_v2/docking/external_scoring_runner.py` | 136689 | `a80b5863720e7736c0d115dfab4cc4c6fe8e9c02b09050f8a72a83f1f2d75fbb` |
| `betelgeuze_engine_v2/docking/scorer_resource_supervisor.py` | 40246 | `cd85fe19477afc655e028bfd634e4dcf7ae9d64d87483d0f13408b9687f0f5c6` |
| `docs/r7/R7-SF-1-SCORING-EXECUTION-REQUEST.md` | 15973 | `50183ca8926126eb68020dcc25e0ac6c0f5967cb6893bf76304c9286c0204c61` |

## 6. Updated Wave 5 independent tests and historical source drift

MAIN's Wave 6 decision (lead message 2026-12-15) changed the entry contract to
stop on the first failed scorer call, publish a partial result, and re-raise,
and made pre-call accounting intentional. Fourteen Wave 5 independent test
cases whose expectations predated that contract were updated in place (C-owned
test files only; no weakening of assertions, no product-file edits):

`tests/unit/test_r7_independent_wave5_limits.py` (7):
`test_scorer_exception_is_accounted_without_losing_denominator`,
`test_scorer_exception_message_is_bounded`,
`test_non_score_result_is_a_contract_violation`,
`test_real_scorer_blocked_error_records_pre_call_failure` (import/matrix only),
`test_published_result_matches_ledger_reload_and_verifier`,
`test_ledger_accounting_links_published_sf1_rows`,
`test_ledger_persists_bounded_scorer_error_message`.

`tests/unit/test_r7_independent_wave5_mixing.py` (7):
`test_entry_has_no_module_level_native_import_or_bypass`,
`test_successor_failure_does_not_inherit_a_score`,
`test_successor_row_is_not_scored_and_run_stops_on_first_successor_failure`
(renamed from the prior "when all successors fail" name),
`test_non_finite_score_is_accounted_as_failure` (3 parameter cases),
`test_boolean_or_numeric_contract_score_is_rejected`.

The two updated files now pass **39 tests** (23 limits + 16 mixing). The
approved Wave 5 evidence bundle was
**not** modified and was **not** re-pinned. Its historical `FILE-SHA.tsv`
therefore still records the pre-Wave-6 hashes:

* `tests/unit/test_r7_independent_wave5_limits.py`:
  `9b8f1c7ba1ce4c6d30b6decbd524412c7c19e037ea09b7c6dc8781ba3423d181`
  → current `a0dc215407cb7333...` (full hash in the Wave 6 manifest).
* `tests/unit/test_r7_independent_wave5_mixing.py`:
  `d9ccc1fe381a64014b0607098f55c2a65e9b31b438bf8d815d8de22d280395ff`
  → current `ff39c88f12f989e1...` (full hash in the Wave 6 manifest).

This is recorded as **HISTORICAL_SOURCE_DRIFT** in
`r7-evidence/independent-review/wave6/README.md`; the updated tests are pinned
in the Wave 6 manifest (`r7-evidence/independent-review/wave6/FILE-SHA.tsv`).

## 7. Limits, open issues, and integration notes

* All execution evidence is synthetic. No real scorer/native call, CASF load,
  molecule operation, minimization, or docking was run; evaluator=104.
* The supervisor enforces process isolation, wall timeout, process-group kill,
  and RLIMIT_AS. It does not provide cgroup/RSS accounting, so memory detection
  relies on the documented RLIMIT_AS + exit-status policy; a non-memory crash
  that manifests as `SIGKILL` without a response is conservatively classified
  `memory_exceeded`.
* The supervisor worker API is module:attr + JSON payload (a closure cannot
  cross into a separate worker process; no fork-based supervisor is provided).
  The adapter's production/test-double paths call this API with the per-call
  clamp and 4 GiB memory budget; `limits_available=False`/non-POSIX platforms
  are refused before the worker starts.
* `tools/r7/build_manifest.py` is absent from this worktree. The Wave 6
  `FILE-SHA.tsv` was built manually via `sha256sum` (same `sha256<TAB>files`
  format) and validated with `tools/r7/validate_r7_evidence.py --manifest`.
* Full native/real scoring readiness beyond synthetic seams still requires a
  later live-call approval separate from this QA; this report makes no real-call
  readiness claim beyond the static audit and synthetic fault injection.
* Integration artifact (entry/adapter/runner/request doc hashes) is pinned in
  the audit JSON; if Agent B edits those files after the audit timestamp, the
  audit must be rerun before the hashes are considered final.

## 8. Evidence

`r7-evidence/independent-review/wave6/` contains:

* `README.md` — bundle summary, commands, counts, file hashes, source drift.
* `pytest-wave6.log` — `126 passed` Wave 6 independent suite.
* `pytest-wave5-updated.log` — `39 passed` updated Wave 5 independent files.
* `ruff-wave6.log` — ruff check and format-check logs.
* `audit-wave6.json` — 33/33 PASS static audit output with file hashes and
  `evaluator=104`.
* `audit_wave6_scoring_readiness.py` — copy of the audit tool used.
* `FILE-SHA.tsv` — manifest of this bundle plus the Wave 6 deliverables and
  updated Wave 5 tests, validated with `tools/r7/validate_r7_evidence.py`.
