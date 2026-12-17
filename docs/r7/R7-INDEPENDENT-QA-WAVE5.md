# R7 Wave 5 independent QA (Agent C)

Date: 2026-12-15 (revised after Agent B's F6/F7/F8 fixes). Worktree: `.worktrees/r6`. Scope: SF-1 real-scorer entry
(Agent B, `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`) and the
R7 correspondence enumeration contract / REV7 rows (Agent A).

## Constraints respected

- No product source (`betelgeuze_engine_v2/**`), `tools/**` existing files, or
  existing evidence was modified. Only new test files, the new audit tool, this
  document, and `r7-evidence/independent-review/wave5/` were created.
- No real scorer/native call, no CASF loading, no molecule preparation or
  docking. All approval, context, ledger, and result fixtures are synthetic
  methanol fixtures with temporary ledger roots.
- No git operation, commit, merge, or push.

## Deliverables

| Path | Purpose |
| --- | --- |
| `tests/unit/test_r7_independent_wave5_approval.py` | 31 approval artifact / binding / zero-call refusal tests |
| `tests/unit/test_r7_independent_wave5_context.py` | 24 shared-context mixing, determinism, proposal-binding tests |
| `tests/unit/test_r7_independent_wave5_limits.py` | 23 call-cap, resource-cap, accounting, persistence, replay tests |
| `tests/unit/test_r7_independent_wave5_mixing.py` | 16 import-isolation and real/synthetic result-mixing tests |
| `tests/unit/test_r7_independent_wave5_population.py` | 12 README/contract + stored-REV7 accounting invariant tests (read-only) |
| `tools/r7/audit_wave5_scoring_readiness.py` | static AST/hash readiness audit of Agent B's entry module |
| `r7-evidence/independent-review/wave5/` | `audit-wave5.json`, `pytest-wave5.log`, tool copy, `FILE-SHA.tsv` |

## Test results

Command: `python3 -m pytest -q tests/unit/test_r7_independent_wave5_*.py`

```
105 passed, 1 skipped in 4.43s
```

Log: `r7-evidence/independent-review/wave5/pytest-wave5.log`.

| File | Collected | Result |
| --- | --- | --- |
| `test_r7_independent_wave5_approval.py` | 31 | 31 passed |
| `test_r7_independent_wave5_context.py` | 24 | 24 passed |
| `test_r7_independent_wave5_limits.py` | 23 | 23 passed |
| `test_r7_independent_wave5_mixing.py` | 16 | 16 passed |
| `test_r7_independent_wave5_population.py` | 12 | 11 passed, 1 skipped |

All 105 tests pass; no xfail remains. The six strict xfails that encoded F6
(4), F7, and F8 were promoted by the QA owner to explicit regression
assertions after Agent B's fixes landed: F6 tests now assert
`verify_sf1_result_payload` refuses re-signed payloads that mix row
status/score, set per-row `real_scorer_called=true`, or repeat a
`candidate_id`; F7 asserts one 500-char truncation rule for both result rows
and persistent ledger entries; F8 asserts result rows carry `call_ledger_id`
and that ledger accounting links them (FAILED_CALL=1, failed=1, completed=3
for a 3-scored/1-failed run). The skip is
`stored REV7 rows file is legacy 35-column format`
(`tests/unit/test_r7_independent_wave5_population.py:210`): the stored
`r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv` still has the 35-column
legacy header and no `r7-correspondence` counter columns, so the schematic
invariants (`visited = valid + rejected`, exhaustive semantics, eligibility
sum, FAILED breakdown) are verified on synthetic rows and on the legacy columns,
not on a regenerated stored artifact.

## Integration regression update (contract 35 -> 40 columns)

After Agent A expanded the writer contract (`ROW_COLUMNS` 35 -> 40, adding the
five `r7-correspondence` counter columns), two of Agent C's earlier Wave 3
tests failed only because they hard-coded the legacy width:

- `tests/unit/test_r7_independent_wave3_execution.py::test_370_row_eligibility_trace_preserves_denominator_and_reports_rates`
  (lines 339-340): now asserts `report["row_column_count"] == len(runner.ROW_COLUMNS)`
  and `len(report["row_columns"]) == len(runner.ROW_COLUMNS)`.
- `tests/unit/test_r7_independent_wave3_execution.py::test_runner_tsv_escape_and_failure_row_contract_completion`
  (lines 606-607): now asserts `len(header) == len(runner.ROW_COLUMNS)` and every
  row `len(line) == len(runner.ROW_COLUMNS)`.
- The runner's separate compatibility path for reading legacy 35-column files is
  unchanged; new writer output is the 40-column contract. No product code or
  other owners' tests were modified.
- Rerun: `python3 -m pytest -q tests/unit/test_r7_independent_wave3_execution.py`
  -> 8 passed (8.36s); Wave 5 suite remains 105 passed, 1 skipped. Evidence log
  appended with both runs.

## Static audit result

Command:
`python3 tools/r7/audit_wave5_scoring_readiness.py --json-out r7-evidence/independent-review/wave5/audit-wave5.json`

- Verdict: **PASS**, exit 0, 10/10 checks passed, 0 failed, 0 NOT_YET_PRESENT.
- Entry sha256 audited:
  `fdf79bdfd4111ed9e1bf39d2224e1ce8b88ce76569aa665bd77198989b0b72a9`.
- Checks: module present/parses; `SF1_MAX_CALLS=4`; `SF1_MAX_WALL_SECONDS=300.0`
  and `SF1_MAX_RSS_BYTES=4 GiB` declared with `ResourceSnapshot` fields and
  `ResourceMonitor.{start,snapshot,stop}`; fail-closed default
  (`scorer_factory=None` falls back to `_default_scorer_factory`, which raises
  `RealScorerCallBlockedError`); no module-level native import (the only native
  reference is inside that factory); no approval bypass (single public scoring
  entry, `verify_execution_approval` runs before default factory and ledger
  creation, binding tokens present); result digest verification present;
  scored-row schema present.
- Re-runnable behavior: when the entry module is absent, every check is
  reported `NOT_YET_PRESENT`, verdict `NOT_READY`, exit 0 (probed with a
  non-existent `--entry` path).

## Abuse matrix

| # | Attempted abuse | Expected | Observed |
| --- | --- | --- | --- |
| 1 | Forged approval digest / field | refuse before scorer | refused, factory/scorer calls 0 |
| 2 | Missing approval (None) | refuse | refused, 0 calls |
| 3 | Reused approval in same ledger | refuse `APPROVAL_REUSED` | refused, 0 calls |
| 4 | Approval reused after process restart (new harness, same temp ledger root) | refuse | `ApprovalMismatchError`, code `APPROVAL_REUSED`, 0 calls |
| 5 | Selection SHA mismatch | refuse | refused, 0 calls |
| 6 | Candidate set changed / reordered | refuse | refused `CANDIDATE_SET_MISMATCH`, 0 calls |
| 7 | Code SHA mismatch | refuse | refused, 0 calls |
| 8 | Call entry with mock scorer (bypass) | refusal with mock scorer call count 0 | all refusal paths assert factory/scorer calls == 0 |
| 9 | 5 candidates (>4) | refuse | `CANDIDATE_SET_MISMATCH` "exactly 4" |
| 10 | Approval `max_calls=5` | refuse | refused, no ledger created |
| 11 | Direct ledger fifth reservation | `CALL_CAP_EXCEEDED` | raised, 4 entries retained |
| 12 | Wall-clock > 300 s before run | `Sf1ResourceLimitError` WALL_CLOCK_LIMIT | raised, no ledger/scorer |
| 13 | RSS > 4 GiB before run | RSS_LIMIT | raised, no ledger/scorer |
| 14 | Exact 300 s / 4 GiB boundary | allowed | completed 4/4, resource recorded |
| 15 | Mid-run wall/RSS breach | stop, preserve completed rows | 1 completed row preserved, no result published |
| 16 | Scorer exception | accounted failure, denominator preserved | 3 scored / 1 failed / 4 attempted / not_run 0 |
| 17 | Non-`ScoreResult` / NaN / inf | failure, no score leak | `SCORE_CONTRACT_VIOLATION` / `SCORER_RAISED`, score None |
| 18 | `RealScorerCallBlockedError` | propagate, ledger FAILED_PRE_CALL | 1 entry `REAL_SCORER_CALL_BLOCKED`, no result |
| 19 | Duplicate pose move (same coordinates) | refuse | `DUPLICATE_POSE` before factory, 0 calls |
| 20 | Ledger root is a regular file | persistence error | `FAILED_PERSISTENCE` (Sf1LedgerError), 0 calls |
| 21 | `ledger_root=None` | persistence error | `FAILED_PERSISTENCE`, 0 calls |
| 22 | `claims` path is a regular file | fail closed (Wave 4 F1 was `APPROVAL_REUSED`) | now `FAILED_PERSISTENCE` "ledger claims path is not a directory", 0 calls |
| 23 | Crash (KeyboardInterrupt) inside scorer, then replay | no partial result; replay refused | 1 entry state `started`, no result; replay refused `APPROVAL_REUSED`, 0 calls |
| 24 | Wrong target / wrong context digest / modified receptor atoms / changed ligand topology or order / charge mismatch / reference ligand mismatch | context mixing rejected | all rejected in `test_r7_independent_wave5_context.py`; two context builds identical; candidate proposal binding enforced |
| 25 | Import packages without native side effect | no native import | clean subprocess: `betelgeuze_engine_v2_native`, rdkit, openmm, MDAnalysis absent from `sys.modules`; torch is loaded by the package chain (F9) |
| 26 | Tampered result digest / dropped rows / undercount / forged denominator / summary `real_scorer_called=1` | refused | verifier rejects all |
| 27 | Re-signed result rows mixing statuses, flags, or duplicate candidates | refused | verifier re-validates rows (`Sf1ScoredRow`), per-row `real_scorer_called=False`, `call_ledger_id` present, unique `candidate_id` — **F6 fixed, regression tests pass** |
| 28 | Successor candidate fails | no inherited predecessor score | successor rows `NOT_SCORED`, score None, error `SCORER_RAISED` |

## Findings

| ID | Severity | Status | Evidence and required return |
| --- | --- | --- | --- |
| F1 (Wave 4) | Medium | Fixed by B during Wave 5 | `claims` regular file now `FAILED_PERSISTENCE`, `test_claims_path_collision_is_refused_before_any_scorer_call` |
| F2 | High | Fixed by B (10:21) | publish used claim digest; `publish_result` now uses `run_approval.approval_digest_sha256` |
| F3 | Medium | Fixed by B (10:21) | HOLD rows now all `real_scorer_called=False`; verifier accepts mock-score path |
| F4 | High | Fixed by B (10:27) | `_scoring_approval_from_dict` no longer passes `contract=`; roundtrip passes, tamper raises `APPROVAL_DIGEST_MISMATCH` |
| F5 | Medium | Fixed by B (10:27) | `_ledger_approval_error` re-raises with `code=exc.code`; `APPROVAL_REUSED` preserved |
| F6 | Medium/High | **Fixed by Agent B (10:37), QA verified** | `verify_sf1_result_payload` now re-validates every row via `Sf1ScoredRow`, requires per-row `real_scorer_called=False` and `call_ledger_id` non-null, and rejects duplicate `candidate_id`s. The 4 former strict xfails in `test_r7_independent_wave5_mixing.py` now pass as explicit regression assertions. |
| F7 | Low | **Fixed by Agent B (10:37), QA verified** | `_bounded_error_message` applies the 500-char bound to both result rows and persistent ledger entries; regression test asserts equality and `len == 500` for a 2000-char RuntimeError. |
| F8 | Medium | **Fixed by Agent B (10:37), QA verified** | SF-1 result rows now carry `call_ledger_id` (entry ledger id); `PersistentScoringCallLedger` accounting links rows and entries. Regression tests assert `FAILED_CALL=1`, `failed=1`, `completed=3`, 4 unique ledger ids, and row/entry order equality; the 4-scored run reports exactly 4 completed / 0 failed linked rows. |
| F9 | Low (observation) | Informational | Importing the docking scoring modules pulls in `torch` via the package import chain (heavy startup); the native extension is not loaded and no scorer is called. |
| F10 | Medium (open, Agent A) | **Return to Agent A — still open** | Stored `run-r7-1a3b-rev7-001.rows.tsv` is legacy 35-column format without `r7-correspondence` counters; regeneration is needed before `visited = valid + rejected` / exhaustive semantics can be checked on the stored artifact (currently synthetic + legacy-column checks only, 1 skip). |

## Stored REV7 population (read-only, legacy columns)

Verified from `r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv`:
370 rows; eligibility PRIMARY 135 + SENS 126 + COPY 71 + UNIQUENESS 28 + ALIAS
10 = 370; targets 1gpk 66 (PRIMARY 64), 2xb8 71, 3b27 73 (PRIMARY 71), 3uo4 87,
4ivc 73 (sum 370); status PASS 227 / AMBIGUOUS 73 / FAILED 70; FAILED = SENS 47
+ UNVER 21 + ALIAS 2 = 70; legacy exhaustive=true on 231 rows with
`visited != total`, `visited == total` on 139 rows, all PRIMARY rows
`visited == total > 0`. These are descriptive counts of the stored table only.

## 통계적 한계

- **135 PRIMARY candidates across only 2 eligible targets are NOT 135
  independent target validations.** The candidates are poses/correspondence
  hypotheses nested within targets (1gpk, 3b27), not independent biological
  replicates. Any per-candidate pass rate inherits shared receptor, ligand,
  protocol, and correspondence-enumeration variance and overstates the
  effective sample size.
- **No target-level inference is justified** from this population (n = 2
  eligible targets): confidence intervals, hypothesis tests, generalization
  claims, and "success rate on new targets" statements are not supported.
- **Report per-target denominators**: 1gpk = 64 PRIMARY candidates, 3b27 = 71
  PRIMARY candidates. Do not collapse them into a single 135-candidate rate as
  if it were a target-level denominator.
- **Treat any aggregate metric as descriptive only.** The only defensible
  statements are counts and deterministic per-row contract facts; no
  inferential statistic (proportion CI, p-value, ranking, effect size) may be
  computed or claimed as evidence of generalization.

## Reproduction

```
python3 -m pytest -q tests/unit/test_r7_independent_wave5_*.py
python3 tools/r7/audit_wave5_scoring_readiness.py --json-out r7-evidence/independent-review/wave5/audit-wave5.json
python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/independent-review/wave5/FILE-SHA.tsv
```
