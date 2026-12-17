# R7 Wave 6 — Independent QA Evidence (Agent C)

Worktree: `.worktrees/r6`. All execution evidence in this bundle is synthetic:
no real scorer call, no native extension call, no CASF loading, no molecule
operation, no minimization or docking was performed. **evaluator=104**, no real
calls were made. C did not modify Agent A/B product files, production defaults,
or approved Wave 5 evidence, and did not commit, merge, or push.

## Product freeze

Agent B's FINAL message (2026-12-15 12:39:50 KST) froze the product files at
the hashes below. All independent suites, ruff, and the audit were rerun after
that freeze; B's own bundle lives under `r7-evidence/r7-sf-wave6/**` and was
not touched by C.

| File | Bytes | SHA-256 |
| --- | --- | --- |
| `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` | 85793 | `1ec1771d7f6df42da07ee5bd5dafbe2c6719d59614a2ff40f6615ce879904104` |
| `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py` | 31769 | `d603a60111fe5742fff19953be4a44bcbfb6bb8bf7c8c32ff6a8deedd750f071` |
| `betelgeuze_engine_v2/docking/external_scoring_runner.py` | 136689 | `a80b5863720e7736c0d115dfab4cc4c6fe8e9c02b09050f8a72a83f1f2d75fbb` |
| `betelgeuze_engine_v2/docking/scorer_resource_supervisor.py` | 40246 | `cd85fe19477afc655e028bfd634e4dcf7ae9d64d87483d0f13408b9687f0f5c6` |
| `docs/r7/R7-SF-1-SCORING-EXECUTION-REQUEST.md` | 15973 | `50183ca8926126eb68020dcc25e0ac6c0f5967cb6893bf76304c9286c0204c61` |
| `docs/r7/R7-INDEPENDENT-QA-WAVE6.md` | 20215 | `a1d2bf5cb548149892778ae936f014a72399ddfcb72b4f3db0cec02396b64d3e` |

## Final verification

| Check | Result | Evidence |
| --- | --- | --- |
| Wave 6 independent tests | **126 passed** in 6.64 s | `pytest-wave6.log` |
| Updated Wave 5 independent tests | **39 passed** in 3.73 s (23 limits + 16 mixing) | `pytest-wave5-updated.log` |
| ruff check (9 files) | All checks passed | `ruff-wave6.log` |
| ruff format --check (9 files) | 9 files already formatted | `ruff-wave6.log` |
| Static audit | **33/33 PASS**, 0 failed, `evaluator=104` | `audit-wave6.json` |

Wave 6 test breakdown: supervisor 52, accounting 6, contract 18, adapter 23,
integration 27 (= 126). Supervisor tests use synthetic subprocess workers in
temporary directories with 0.4–2 s wall timeouts and 96–512 MB memory limits.
No real scorer/native import or call is performed.

## Commands

```bash
python3 -m pytest -q tests/unit/test_r7_independent_wave6_*.py
python3 -m pytest -q tests/unit/test_r7_independent_wave5_limits.py tests/unit/test_r7_independent_wave5_mixing.py
ruff check betelgeuze_engine_v2/docking/scorer_resource_supervisor.py \
  tests/unit/test_r7_independent_wave6_*.py \
  tests/unit/test_r7_independent_wave5_limits.py tests/unit/test_r7_independent_wave5_mixing.py \
  tools/r7/audit_wave6_scoring_readiness.py
ruff format --check <same 9 files>
python3 tools/r7/audit_wave6_scoring_readiness.py \
  --json-out r7-evidence/independent-review/wave6/audit-wave6.json
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/independent-review/wave6/FILE-SHA.tsv
```

## 60 s per-call decision

The old request wording that called 60 s/call a "reference" value is superseded:
**60 s per candidate call is a hard cap**, enforced as
`wall_seconds = min(60.0, remaining_total_budget)` inside a **300 s hard total
wall budget**, with a **4 GiB memory hard limit** enforced by `RLIMIT_AS` in
the worker child. Termination is final; there is no retry. Non-POSIX/limits
unavailable platforms are refused before the worker starts. The request doc
(`docs/r7/R7-SF-1-SCORING-EXECUTION-REQUEST.md`, hash above) states the same
hard-cap decision and explicitly corrects the earlier reference wording.

## HISTORICAL_SOURCE_DRIFT

Fourteen Wave 5 independent test cases were updated in place for MAIN's Wave 6
contract (stop on first failure, partial publish + re-raise, intentional
pre-call accounting; no assertions weakened). The approved Wave 5 evidence
bundle was **not** modified and was **not** re-pinned. Its historical manifest
therefore still pins the pre-Wave-6 hashes:

| File | Wave 5 manifest (historical) | Wave 6 manifest (current) |
| --- | --- | --- |
| `tests/unit/test_r7_independent_wave5_limits.py` | `9b8f1c7ba1ce4c6d30b6decbd524412c7c19e037ea09b7c6dc8781ba3423d181` | `a0dc215407cb73334d1f6a6362b261dc640a618f8060c44e891f46af68764f06` |
| `tests/unit/test_r7_independent_wave5_mixing.py` | `d9ccc1fe381a64014b0607098f55c2a65e9b31b438bf8d815d8de22d280395ff` | `ff39c88f12f989e114468401819c43554720699ece460d82139830b7f90b933b` |

Updated Wave 5 cases (14):

* `test_r7_independent_wave5_limits.py`: `test_scorer_exception_is_accounted_without_losing_denominator`,
  `test_scorer_exception_message_is_bounded`, `test_non_score_result_is_a_contract_violation`,
  `test_real_scorer_blocked_error_records_pre_call_failure`,
  `test_published_result_matches_ledger_reload_and_verifier`,
  `test_ledger_accounting_links_published_sf1_rows`,
  `test_ledger_persists_bounded_scorer_error_message`.
* `test_r7_independent_wave5_mixing.py`: `test_entry_has_no_module_level_native_import_or_bypass`,
  `test_successor_failure_does_not_inherit_a_score`,
  `test_successor_row_is_not_scored_and_run_stops_on_first_successor_failure`,
  `test_non_finite_score_is_accounted_as_failure` (3 parameter cases),
  `test_boolean_or_numeric_contract_score_is_rejected`.

## Findings and residual limits

* **W6-F1 (pre-call accounting) fixed and verified.** A production
  `limits_unavailable` supervisor outcome (and factory/loader gate blocks) now
  consumes no budget: `calls_reserved=1, calls_started=0, calls_failed=0,
  calls_pre_call_blocked=1, calls_not_run=3, calls_budget_consumed=0,
  real_scorer_calls=0`; row `call_attempted=False`, `real_scorer_called=False`,
  `native_called=False`; ledger FAILED/FAILED_PRE_CALL. Started-then-exception
  keeps `started=1, failed=1, budget_consumed=1`; partial result is preserved
  and the exception propagates with no retry. Detail and abuse matrix are in
  `docs/r7/R7-INDEPENDENT-QA-WAVE6.md`.
* Run-id mismatch (approval artifact digest vs run_approval digest) fixed;
  published-result overwrite refusal added; per-call 60 s clamp by remaining
  300 s total budget added; default native path is fail-closed and mock/real
  mixing is rejected before any ledger claim. B's final note: post-worker
  adapter contract violations increment `calls_contract_violations`;
  production `real_scorer_calls` counts only completed real rows.
* Supervisor memory classification is policy-based (RLIMIT_AS + child
  `MemoryError` + memory-ish exit/signal; a response-less `SIGKILL` is
  conservatively `memory_exceeded`), not cgroup/RSS proof. The worker API is
  module:attr + JSON payload; closures/fork workers are not supported.
* All evidence is synthetic; no claim of full native/live scoring readiness.
  A live real-scorer call requires separate approval.
* `tools/r7/build_manifest.py` is absent from this worktree. `FILE-SHA.tsv`
  was built manually with `sha256sum` (`sha256<TAB>files` header,
  repository-relative paths) and validated with
  `tools/r7/validate_r7_evidence.py --manifest`.

## Bundle contents

`README.md`, `FILE-SHA.tsv`, `pytest-wave6.log`,
`pytest-wave5-updated.log`, `ruff-wave6.log`, `audit-wave6.json`,
`audit_wave6_scoring_readiness.py` (copy of the audit tool). `FILE-SHA.tsv`
pins these evidence files plus the C deliverables (supervisor module, five
Wave 6 tests, updated two Wave 5 tests, audit tool, QA doc) and the frozen
product/request-doc hashes above.
