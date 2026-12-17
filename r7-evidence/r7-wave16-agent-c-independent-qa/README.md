# Wave 16 Agent C — Independent QA evidence

## Scope and ownership

Agent C independently tested the three new P0 SF-1C review findings at
`/home/betelgeuze/분자동역학/.worktrees/r6`, read-only for product source and
all pre-existing tests/fixtures/evidence.

New files owned and produced by Agent C:

- `tests/unit/test_r7_wave16_independent_qa.py` — 16 independent tests.
- `r7-evidence/r7-wave16-agent-c-independent-qa/**` — this evidence directory.

No shared product source, fixture, Wave 14/15 evidence, or baseline was edited
by Agent C. Wave 14/15 control test files were executed without Agent C edits.

## FINAL verified snapshot

- UTC: `2026-12-15T22:39:35Z` (local `2026-12-16T07:39:35+0900`, KST).
- Git HEAD: `b1ed53c56fc07d6239695eb5b3e4c942a3f07d07`.
- Source hashes:
  - `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`:
    `55bb11cd94bc6104592882aab9671c712dc31b00bdc4f448d1aac3d159d821d1`
  - `betelgeuze_engine_v2/docking/external_scoring_runner.py`:
    `3ae917e8fc42f72c5c4643c328fa2c7b322bb1260a5d5efe57be02b6a6632ee5`
- New independent QA suite: **16 passed, 0 failed in 2.48s**.
  - P0-1: **7/7 PASS**.
  - P0-2: **4/4 PASS**.
  - P0-3: **5/5 PASS**.
- Wave 14/15 unmodified control regression: **83 passed, 0 failed in 6.62s**.
- **Remaining counterexamples: none.**

Command output, exact commands, timestamp, start/end source hashes, and the
superseded initial run are in `test-run.log`.

### Iteration history

| Snapshot | Entry hash | Own tests | P0-1 | P0-2 | P0-3 | Wave 14/15 controls |
| --- | --- | --- | --- | --- | --- | --- |
| Initial (07:30 KST, in progress) | `eff2ef72…` | 5 failed, 11 passed | 2 pass / 5 fail | 4 pass | 5 pass | 82 pass, 1 fail (hash pin) |
| Final (07:39 KST, implementation ready) | `55bb11cd…` | **16 passed** | **7 pass** | **4 pass** | **5 pass** | **83 passed** |

The five initial P0-1 failures were real counterexamples in that snapshot: on
missing `ledger_root_sha256` and on changed/removed binding store or env
override, execution entered the scorer path instead of failing closed, with
`monitor.started=1`, `factory_calls=1`, `counter_calls=3`, and
`ledger_exists=True`. The final source rejects those conditions before any
monitor, scorer-factory, counter, or ledger side effect, and all 16 tests pass.

The single initial Wave 14/15 regression failure was the committed Wave 15
data-contract report pinning the pre-Wave-16 entry/runner hashes
(`dfa86619…`/`49f48bfe…`). MAIN added only a declared Wave 16 source-drift
allowance to `tests/unit/test_r7_wave15_data_contract.py`; past evidence was
not modified. Wave 15 data-contract and all other controls now pass.

## Test design

- Real assertions only; no `xfail`, no `skip`, no weakened assertions.
- Synthetic Python fakes only: sentinel scorer factories, deterministic mock
  scorer, synthetic resource monitor that can escalate only at a chosen
  snapshot, synthetic production-seam scorer returning internally consistent
  ScoreResults, synthetic evaluator counters, and synthetic approvals/ledgers
  created under `tmp_path`.
- Autouse fixture isolates `BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY`,
  `XDG_STATE_HOME`, and `HOME` under each test's `tmp_path`.
- No real scorer, native extension, CASF input, docking, scoring, or molecular
  computation was executed. See `no-execution-statement.md`.
- Tests express required external behavior and documented ledger/review
  contracts, not a particular fix shape. Review evidence is located under
  `ledger_root/review/**` and checked for a
  `CONTRACT_VIOLATION`/`REVIEW_REQUIRED` status plus preservation of the
  unverified payload and one of its digest forms.
- P0-1 side-effect probes assert zero monitor start/snapshot/stop, zero scorer
  factory calls, zero native-counter queries, and no ledger root creation for
  fail-closed rejections.

## P0-1 tests (7, all PASS at final snapshot)

Required: real execution approval must carry `ledger_root_sha256`; the approval
must be bound to a durable approval binding-store identity; changing/removing
the binding store or the registry env override after approval, changing the
ledger root, or reusing an unbound approval across rotated store/root must fail
closed before monitor/factory/scorer/ledger side effects; synthetic and
production binding stores must be separated.

1. `test_p0_1_real_execution_requires_ledger_root_sha256_before_side_effects`
   — **PASS**
2. `test_p0_1_env_override_change_after_approval_rejected_before_side_effects`
   — **PASS**
3. `test_p0_1_binding_store_removal_after_approval_rejected_before_side_effects`
   — **PASS**
4. `test_p0_1_env_override_removal_after_approval_rejected_before_side_effects`
   — **PASS**
5. `test_p0_1_synthetic_and_production_binding_stores_are_separated` — **PASS**
6. `test_p0_1_unbound_approval_reuse_across_rotated_store_and_root_rejected`
   — **PASS**
7. `test_p0_1_bound_approval_reuse_at_different_ledger_root_rejected` — **PASS**

The five tests that failed on the initial entry snapshot now receive
`Sf1EntryError` with zero side effects.

## P0-2 tests (4, all PASS at final snapshot)

Required: final and partial results must be verified before `publish_result`;
verification failure must not publish an unverified result and must preserve
separate review evidence with `CONTRACT_VIOLATION` or `REVIEW_REQUIRED`;
counter-invalid results must not publish; post-publish reload/digest mismatch
must not be treated as normal completion.

- `test_p0_2_final_verify_failure_prevents_publish_and_preserves_evidence`
  — **PASS**
- `test_p0_2_partial_verify_failure_prevents_publish_and_preserves_evidence`
  — **PASS**
- `test_p0_2_counter_invalid_final_result_not_published` — **PASS**
- `test_p0_2_post_publish_reload_mismatch_is_not_normal_return` — **PASS**

Observed evidence: no result file exists in `results/`; review evidence exists
under `ledger_root/review/<execution_approval_digest_sha256>/` with status
`CONTRACT_VIOLATION`/`REVIEW_REQUIRED`, the unverified payload, and matching
payload digest.

## P0-3 tests (5, all PASS at final snapshot)

Required: every normal and partial termination path takes a fresh evaluator
counter snapshot; a successful call followed by resource-limit partial publish
must reflect the actual counter (not stale/`None`); simulated counter lookup
failure must be explicit and cannot be treated as normal completion; compare
delta against real calls; mock-mode semantics unchanged.

- `test_p0_3_normal_real_completion_records_fresh_counter_snapshot` — **PASS**
  (before=100, after=104 for 4 real calls, delta=4).
- `test_p0_3_counter_lookup_failure_on_normal_completion_is_explicit` — **PASS**
  (after=None, mode `REAL_COUNTER_UNAVAILABLE`, explicit lookup error, not
  published, review evidence present).
- `test_p0_3_resource_limit_partial_after_success_records_fresh_counter`
  — **PASS** (partial publish after one successful call has before=100,
  after=101, delta=1 equals real_scorer_calls, mode `REAL_NATIVE_COUNTER`;
  published payload verifies).
- `test_p0_3_counter_lookup_failure_on_partial_path_is_explicit` — **PASS**
  (after=None, mode `REAL_COUNTER_UNAVAILABLE`, explicit lookup error, not
  published, review evidence present).
- `test_p0_3_mock_mode_counter_semantics_unchanged` — **PASS**
  (real_scorer_calls=0, before/after None).

Harness note (not a product defect): the ledger keys results/claims by
`approval.run_approval.approval_digest_sha256` (the run approval digest), while
the result payload also records the outer execution-approval digest. The test
helper was corrected to use the run-approval digest for ledger lookup. An
earlier local run with the wrong key produced a false "published result was not
found"; the recorded final run is from after that harness correction.

## Wave 14/15 control regression

Command and output are in section B of `test-run.log`.

Final result: **83 passed, 0 failed in 6.62s**.

Tests executed (without Agent C edits):

- `tests/unit/test_r7_sf1c_execution_controls.py`
- `tests/unit/test_r7_wave15_execution_controls.py`
- `tests/unit/test_r7_wave15_data_contract.py`
- `tests/unit/test_r7_wave15_request_revalidation.py`
- `tests/unit/test_r7_wave14_request_package.py`
- `tests/unit/test_r7_wave14_runtime_identity.py`
- `tests/unit/test_r7_wave15_independent_qa.py`
- `tests/unit/test_r7_wave15_main_integration.py`

## Reproduction

```bash
cd /home/betelgeuze/분자동역학/.worktrees/r6
python3 -m pytest -q tests/unit/test_r7_wave16_independent_qa.py --tb=short
python3 -m pytest -q \
  tests/unit/test_r7_sf1c_execution_controls.py \
  tests/unit/test_r7_wave15_execution_controls.py \
  tests/unit/test_r7_wave15_data_contract.py \
  tests/unit/test_r7_wave15_request_revalidation.py \
  tests/unit/test_r7_wave14_request_package.py \
  tests/unit/test_r7_wave14_runtime_identity.py \
  tests/unit/test_r7_wave15_independent_qa.py \
  tests/unit/test_r7_wave15_main_integration.py \
  --tb=short
```

## Files in this directory

- `README.md` — this report.
- `test-run.log` — final run output with exact command, timestamp, source
  hashes, and the superseded initial run summary.
- `defect-coverage.tsv` — P0-1/P0-2/P0-3 defect-to-test mapping, initial and
  final status.
- `no-execution-statement.md` — no molecular/native execution statement.
- `verification-report.json` — machine-readable counts, final snapshot hashes,
  initial history, and pass/fail lists.
- `FILE-SHA.tsv` — SHA-256 manifest for this evidence directory and the new
  independent test file.

`FILE-SHA.tsv` cannot include its own hash; all other files listed are covered.
