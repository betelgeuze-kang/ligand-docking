# R7 Wave 18 Agent B — production factory / binding-store contract

Scope: close the remaining execution-control P0 in Wave 18 without executing
real scorer, native, CASF, docking, or molecular code. Only
`betelgeuze_engine_v2/docking/external_real_scorer_entry.py`, the new test file
`tests/unit/test_r7_wave18_ledger_binding.py`, and this new evidence directory
were changed. `external_real_scorer_adapter.py` was inspected but not edited;
`external_scoring_runner.py` was not changed in this wave.

## Policy change

- Removed the `strict_production_binding = scorer_factory is None` exception in
  `run_approved_sf1_scoring`. The policy boundary is now:

  ```python
  production_mode = scorer_factory is None or is_production_factory
  strict_production_binding = production_mode
  test_double_mode = is_explicit_test_double
  real_entry_mode = production_mode or test_double_mode
  ```

  where `is_production_factory` is the `is_production_seam` marker. A production
  seam — default (`scorer_factory is None`) **or** injected product factory —
  requires a production binding store kind at approval verification, at
  approval creation when `require_production_binding=True`, and at ledger
  claim. A synthetic store is rejected before monitor start, factory call,
  counter read, claim write, or ledger directory creation with
  `APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED` (or the existing store-kind/
  identity mismatch codes).
- `is_production_seam=True` by itself no longer grants any synthetic-store
  exception. An explicitly reviewed synthetic harness is recognized only by the
  test-double contract markers (`is_test_double_seam` and/or
  `is_test_double_factory`). Mixing production and test-double markers now
  fails closed before side effects with `Sf1ContextError("MOCK_REAL_MIXING")`.
- The adapter contract is already disjoint: `build_production_scorer_factory`
  returns a factory with `is_production_seam=True` only, while
  `build_test_double_scorer_factory` returns `is_test_double_seam=True`,
  `is_test_double_factory=True`, and no production marker. The entry now
  enforces that disjointness on the caller-supplied factory.
- Explicit test-double executions may observe a synthetic counter. They now
  record `evaluator_counter_mode = "TEST_DOUBLE_COUNTER_OBSERVED"` and are
  exempt only from the production counter-delta equality; they must still
  report zero `real_scorer_calls`. Production executions retain strict
  `REAL_NATIVE_COUNTER` delta validation and `REAL_COUNTER_UNAVAILABLE`
  rejection.
- Approval creation, approval verification, and ledger claim all apply the same
  production store-kind policy; no new runner API or error code was added in
  this wave.

## Compatibility and existing-suite impact

- `tests/unit/test_r7_wave18_ledger_binding.py` (new, 8 tests): default
  production + synthetic store rejection, injected product factory + synthetic
  store rejection, bare production-marker rejection, injected product factory +
  production store procedure pass, explicit test-double harness + synthetic
  store allowed, production/test-double marker conflict rejection, consistent
  create/verify/claim policy, and store identity tamper rejection before claim
  and factory.
- Wave 18 targeted suites: **26 passed** (`test_r7_wave18_independent_qa.py`,
  `test_r7_wave18_request_lifecycle.py`, and the new test file).
- Wave 6/7 seam and product-connection regression suites: **127 passed**.
- Pre-Wave-18 Wave 15-18 combined run: **99 passed, 12 failed**. All 12 failures
  are existing Wave 16/17 tests that inject production-marked factories
  (`_ProductionHarness` / `is_production_seam=True`) with a synthetic temporary
  ledger and relied on the removed `scorer_factory is None` exception. They now
  fail closed with `APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED` (or downstream
  assertions because the run is refused earlier). Per ownership constraints
  these tests were not edited; MAIN must migrate their fixtures to production-
  classified ledgers or use the explicit test-double contract where appropriate.
- The 12 failing node IDs are recorded in `test-run.log`:
  - Wave 16: `test_p0_2_counter_invalid_final_result_not_published`,
    `test_p0_3_normal_real_completion_records_fresh_counter_snapshot`,
    `test_p0_3_counter_lookup_failure_on_normal_completion_is_explicit`,
    `test_p0_3_resource_limit_partial_after_success_records_fresh_counter`,
    `test_p0_3_counter_lookup_failure_on_partial_path_is_explicit`.
  - Wave 17: `test_p0_2_verify_runs_before_publish_on_normal_success`,
    `test_p0_2_verify_failure_prevents_publish_and_preserves_evidence`,
    `test_p0_2_partial_verify_failure_prevents_publish_and_preserves_evidence`,
    `test_p0_3_normal_success_counter_delta_matches_real_calls`,
    `test_p0_3_resource_limit_partial_after_success_uses_fresh_counter`,
    `test_p0_3_normal_counter_query_failure_is_explicit_not_normal`,
    `test_p0_3_partial_counter_query_failure_is_explicit_not_normal`.

## Remaining caveats

- Production policy is fail-closed for approval artifacts that only bind a
  synthetic store; such approvals cannot be used with a production seam.
- Wave 16/17 test fixtures still need MAIN migration as described above.
- This wave does not change adapter source ownership; the disjoint factory
  constructors remain in `external_real_scorer_adapter.py`, and the entry
  enforces their markers at runtime.
