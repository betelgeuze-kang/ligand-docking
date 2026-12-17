# R7 Wave 9 independent QA

Agent C (Independent QA), 2026-12-15, worktree
`/home/betelgeuze/분자동역학/.worktrees/r6`.

All work is synthetic/static-only: no real CASF data was read, no
`NativeScorerV1` or other scorer was called, no minimization/docking was run,
no product code or production default was changed, and no commit/merge/push was
performed. Evaluator calls stayed at 104.

## Scope covered

| review counterexample | independent evidence | result |
| --- | --- | --- |
| 1. extensionless frozen filenames accepted; `.pickle`-only rejected | `test_r7_independent_wave9_loader.py`, `test_r7_independent_wave9_cli_e2e.py` | PASS |
| 2. REV7 digest and JSON artifact byte SHA kept distinct; swaps rejected | `test_r7_independent_wave9_mapping.py`, `test_r7_independent_wave9_nonqa_boundaries.py` | PASS |
| 3. different RDKit runtime identity rejected before read | `test_r7_independent_wave9_loader.py` (monkeypatched identity fixture) | PASS |
| 4. bwrap unavailable rejected before input read | `test_r7_independent_wave9_loader.py` (probe/PATH simulation) | PASS |
| 5. RLIMIT_AS application failure refused before input load | `test_r7_independent_wave9_cli_e2e.py::test_address_space_limit_application_failure_refuses_before_input_load` | PASS |
| 6. reduced wall limit kills child group, preserves partial ledger, NOT_RUN, no retry | `test_r7_independent_wave9_cli_e2e.py::test_wall_limit_kills_process_group_and_preserves_partial_evidence` | PASS |
| 7. approval/claim reuse rejected | `test_r7_independent_wave9_cli_e2e.py::test_claim_reuse_refused_without_overwriting_first_run` | PASS |
| 8. 37-atom explicit-H coordinates/atom order bit-identical | `test_r7_independent_wave9_preservation.py` | PASS |
| 9. SF-1B/SF-1C/proposal/scorer entry points never called | runtime lazy spy in `test_r7_independent_wave9_cli_e2e.py::test_successful_preparation_has_zero_sf1b_sf1c_or_scorer_calls`; static audit check | PASS |
| 10. non-QA CLI boundary refusals without `--synthetic-qa` | `test_r7_independent_wave9_nonqa_boundaries.py` (17 tests) | PASS |
| 11. claim reuse, overwrite refusal, failure denominators, evidence integrity | tests above; static audit checks; manifest validator | PASS |

## Tests added or migrated

| file | collected tests | result |
| --- | ---: | --- |
| `tests/unit/test_r7_independent_wave9_fixtures.py` | helper module | n/a |
| `tests/unit/test_r7_independent_wave9_loader.py` | 6 | 6 passed |
| `tests/unit/test_r7_independent_wave9_mapping.py` | 7 | 7 passed |
| `tests/unit/test_r7_independent_wave9_nonqa_boundaries.py` | 17 | 17 passed |
| `tests/unit/test_r7_independent_wave9_cli_e2e.py` | 14 | 14 passed |
| `tests/unit/test_r7_independent_wave9_preservation.py` | 3 | 3 passed |
| `tests/unit/test_r7_independent_wave8_sf1a_cli.py` (migrated test-side only) | 28 | 28 passed |

Exact runs:

- Wave 9 independent suite (loader, mapping, non-QA boundaries, CLI e2e,
  preservation): **47 passed**.
- Migrated Wave 8 independent CLI suite: **28 passed**.
- Combined independent Wave 9 + migrated Wave 8 suite: **75 passed**.

## Tagged-Wave 8 test migration (test-side only)

`test_full_synthetic_cli_success_path` in the Wave 8 independent CLI suite
needed its synthetic fixture migrated from the old
`r7-sf1a-reference-mapping/1.0.0` object to the Wave 9
`r7-sf1a-reference-mapping-artifact/1.0.0` metadata artifact with both
identities (`rev7_reference_mapping_sha256` and the distinct artifact byte
SHA), plus extensionless candidate filenames. The zero-call test's spy was
made lazy: it now installs an import hook that wraps SF-1B/SF-1C/proposal/
scorer targets only if imported, instead of eagerly importing `proposals` and
`scorer_v1` under the 4 GiB `RLIMIT_AS`. No assertions were weakened; all 28
tests pass.

## Static audit

`tools/r7/audit_wave9_independent_qa.py` reads sources as text/AST only. It
verifies presence of all Wave 9 files, extensionless frozen filenames, the two
distinct mapping identities, approval/provider identity-reuse rejection, bwrap
isolation before first read, supervised process-group kill, CLI wall flags and
the 300 s ceiling, 4 GiB `RLIMIT_AS` and its failure mapping, synthetic-only
delay hook, absence of scoring/minimization identifiers in SF-1A product ASTs,
evaluator budget 104/0/0, failure accounting denominators
(PRIMARY 135 / SENSITIVITY_MAPPING_AMBIGUOUS 126 / UNIQUENESS_UNVERIFIED 28 /
COPY_EQUIVALENCE_UNVERIFIED 71 / EXCLUDED_REFERENCE_ALIAS 10), claim-reuse and
overwrite-refusal presence, and the QA counterexample terms.

Result: **19/19 PASS**.

## Findings and residual risks

- No independent-test product defect was found in Wave 9.
- Behavior note: a `.pickle`-only candidate set is rejected at the candidate
  binding/load boundary (`CASF_TUPLE_INVALID`; `prevalidate_candidate_file_binding`
  reports the extensionless frozen-name requirement), yielding an ABORTED run
  with exit 0 and remaining candidates `NOT_RUN` per the existing Wave 8
  stop-policy convention. It is not a pre-execution CLI refusal.
- A non-empty output directory is refused before claim creation with
  `OUTPUT_DIR_NOT_EMPTY` (exit 4); the existing sentinel is untouched.
- Tests are synthetic/static only and do not certify real CASF fidelity,
  production hardware limits, or any scoring outcome. Whole-union runs are
  intentionally left to the parent agent.
- Evidence manifest validation: see `r7-evidence/independent-review/wave9/README.md`
  and `FILE-SHA.tsv`.
