# Wave 15 Agent C — Independent QA evidence

## Scope and ownership

Agent C independently tested the Wave 15 requirements at
`/home/betelgeuze/분자동역학/.worktrees/r6` without editing product source,
existing tests, fixtures, or Wave 14 evidence.

New files owned and produced:

- `tests/unit/test_r7_wave15_independent_qa.py` — 21 independent tests.
- `r7-evidence/r7-wave15-agent-c-independent-qa/**` — this evidence directory.
- `r7-evidence/r7-wave15-agent-c-independent-qa/verification-report.json` — machine-readable verdict, counts, and hashes.

The eight pre-existing Wave 14 control tests were treated as immutable defect
assertions. Their source file hash is unchanged from both the Wave 14 manifest
and the Wave 15 baseline manifest:

`c8fb3ac6dbe46904155c09d834b1777703c84169ffb468a4b15539e3340c2a2e`
`tests/unit/test_r7_sf1c_execution_controls.py`

## Test design

- Real assertions only; no `xfail`, no `skip`, no weakened assertions.
- Synthetic Python fakes only: sentinel scorer factories, a deterministic mock
  scorer, a synthetic resource monitor, a forged `Sf1ScoringRunResult` for the
  C4 evaluator-delta check, and a synthetic runtime-identity seam.
- Isolated `tmp_path` per test. No global binding registry or ledger state is
  shared between tests; an autouse fixture removes
  `BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY` so durable bindings stay under
  each test's temporary directory.
- No real scorer, native extension, CASF, docking, scoring, or molecular
  computation was executed. See `no-execution-statement.md`.
- The new tests express required external behavior and documented ledger/result
  contracts rather than private implementation details of a fix.

## Latest test results

Command and full output are in `test-run.log`.

- New independent QA tests:
  `pytest -q tests/unit/test_r7_wave15_independent_qa.py --tb=short`
  → **21 passed in 3.66s**.
- Wave 15 execution-control suite:
  `pytest -q tests/unit/test_r7_wave15_execution_controls.py --tb=short`
  → **9 passed in 1.71s**.
- Wave 14 execution-control suite:
  `pytest -q tests/unit/test_r7_sf1c_execution_controls.py --tb=short`
  → **30 passed in 2.68s**.
- Wave 15 data-contract suite:
  `pytest -q tests/unit/test_r7_wave15_data_contract.py --tb=short`
  → **13 passed in 2.17s**.
- Required nine-file execution-control regression set → **134 passed in 8.56s**.
- Legacy Wave 4/6/7 execution-control regression set → **165 passed in 5.13s**.
- The Wave 14 control file contains the same 8 defect tests that failed in the
  Wave 14 baseline (`audit-report.json`: 8 failed, 22 passed). At this snapshot
  all 8 pass because MAIN/Agent B have applied the Wave 15 fixes; no test was
  modified, relaxed, relabelled, or xfailed. Exact original failing test names:
  1. `test_control1_approval_binds_execution_command`
  2. `test_control2_approval_is_bound_to_one_ledger_root`
  3. `test_control3_pre_call_failure_publishes_documented_row`
  4. `test_control3_cancellation_accounted_as_cancelled`
  5. `test_control3_resource_limit_after_success_publishes_partial_evidence`
  6. `test_control4_real_call_claim_requires_matching_evaluator_counter_delta`
  7. `test_control5_publish_before_finalize_fails_closed`
  8. `test_control6_claim_binds_sf1c_request_package_and_evaluator_budget`
- Current failures in the targeted scope and the new independent suite: **0**
  at the 01:48 snapshot.
- Scenarios failing in Agent C's independent scope: **none**.
- Note: shared Wave 15 data-contract files were updated concurrently after this
  snapshot; see "Concurrent snapshot note" below.

The tests were run against git HEAD
`b1ed53c56fc07d6239695eb5b3e4c942a3f07d07` in the repository worktree.
No full molecular/native suite was run.

### Reproducibility observation (resolved)

An initial combined nine-file run failed one shared test,
`tests/unit/test_r7_sf1b_sf1c_data_contract.py::test_committed_report_is_reproducible`
(line 225), because it compared a freshly built report with the immutable
Wave 14 report after the declared Wave 15 source changes. Agent C reported the
failure to MAIN. MAIN updated only that shared test to allow exactly the two
declared Wave 15 source changes and to compare the remainder; the final rerun
passed 134/134. Wave 14 evidence remained unchanged (25 manifest entries
rechecked, 0 mismatches).

## Defect coverage

`defect-coverage.tsv` maps every C1–C7 and concurrency requirement to its test
name and latest result. Coverage summary:

| Requirement | Tests | Result |
| --- | --- | --- |
| C1 command binding/tamper before side effects | 2 | PASS |
| C2 fixed-root single success, replay/restart/different-root rejection | 3 | PASS |
| C6 request-package/command/evaluator binding; no fabricated mock counts | 1 | PASS |
| C3 pre-call `call_attempted=false` row | 1 | PASS |
| C3 cancellation `CANCELLED`/`CALL_CANCELLED` | 1 | PASS |
| C3 resource limit after success → partial result attempted=1/completed=1 | 1 | PASS |
| C4 real-call native-counter delta mismatch rejection (+ positive control) | 2 | PASS |
| C5 publish-before-finalize, finalize-before-reserve, corrupt JSON/lock | 3 | PASS |
| C7 real UNAVAILABLE/UNKNOWN/MISMATCH refusal; mock UNAVAILABLE visible | 4 | PASS |
| Concurrency: same root, different roots, independent ledger objects | 3 | PASS |

## Wave 14 evidence immutability check

Read-only SHA-256 audit of every entry in the `FILE-SHA.tsv` manifests of these
key Wave 14 directories:

- `r7-evidence/r7-wave14-agent-a-data-contract`
- `r7-evidence/r7-wave14-agent-b-product-connection`
- `r7-evidence/r7-wave14-agent-c-controls`
- `r7-evidence/r7-wave14-agent-c-execution-controls`
- `r7-evidence/r7-wave14-main-integration`
- `r7-evidence/r7-sf1c-wave14-request`

`wave14-evidence-check-before.tsv` (before this QA work) and
`wave14-evidence-check-after.tsv` (after) both record every entry as `OK`.
After-check summary:
`entries=25 missing=0 unexpected=0`, `RESULT PASS`.

Excluding the timestamp line and the after-only summary, the before and after
files are identical (`before_after_identical_except_timestamp_and_summary=true`).
Manifest hashes are recorded in both files. No Wave 14 evidence file was
modified. A final read-only recheck at 2026-12-16T01:48:26+09:00 found 25/25
manifest entries still matching, with 0 missing and 0 mismatches.

## Evidence files

- `README.md` — this summary.
- `verification-report.json` — machine-readable verdict, per-control results,
  exact test counts, resolved-observation record, and test/tool/source hashes.
- `test-run.log` — exact targeted test commands, outputs, counts, and hash diff.
- `defect-coverage.tsv` — C1–C7/concurrency → test-name mapping.
- `no-execution-statement.md` — synthetic-only confirmation.
- `wave14-evidence-check-before.tsv` — pre-QA Wave 14 manifest-entry hashes.
- `wave14-evidence-check-after.tsv` — post-QA Wave 14 manifest-entry hashes.
- `FILE-SHA.tsv` — SHA-256 of the new test file, key execution-control
  test/tool baseline files, and all evidence deliverables in this directory
  (excluding `FILE-SHA.tsv` itself).

## Concurrent snapshot note (2026-12-16T01:57+09:00)

While Agent C was finalizing this evidence, MAIN and Agent A updated shared
files in the same worktree:

- `betelgeuze_engine_v2/docking/external_scoring_runner.py` was updated at
  01:52:05 KST and stabilized at SHA-256
  `49f48bfea6ef176a868290aa546a0820fba9d7b20f36d5f21aabadc5016517a0`.
- Agent A's Wave 15 data-contract tool, report, test, and bridge-amendment doc
  were still being regenerated between 01:55 and 01:57 KST.

Agent C reran its own suites at 01:55 KST against the updated runner:
independent QA **21 passed**, Wave 15 execution controls **9 passed**,
Wave 14 execution controls **30 passed**, nine-file regression **134 passed**,
legacy Wave 4/6/7 regression **165 passed**. The shared Wave 15 data-contract
suite produced transient pin-mismatch failures while Agent A's files were
being rewritten (for example
`test_committed_report_binds_current_shared_source_and_test_pins` and
`test_declared_amendment_correction_is_pinned_without_classification_drift`);
those failures are outside Agent C's independent suite and are not control
failures. Agent C did not edit any of those shared files. The later snapshot
results and observed hashes are recorded in `verification-report.json` and the
addendum in `test-run.log`. Wave 14 evidence remains unchanged (25 entries,
0 mismatches).
