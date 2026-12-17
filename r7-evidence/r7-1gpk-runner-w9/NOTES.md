# r7-1gpk-runner-w9 (Agent B, Wave 9 — supervised runner/CLI)

Synthetic/static-only development. No real CASF data read, no NativeScorerV1 or
real scorer worker called, no minimization/docking, no production defaults
activated, no commit/merge/push. Cumulative evaluator count: 104 (SF-1A calls: 0).

## Delivered

- `betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py`
  - `enforce_address_space_limit=True` applies `RLIMIT_AS=4 GiB` BEFORE claim
    consumption and input loading; failure raises `ADDRESS_SPACE_LIMIT_UNAVAILABLE`.
  - Records the ACTUAL in-force limits (`applied_soft_limit_bytes`,
    `applied_hard_limit_bytes`; `-1` = `RLIM_INFINITY`) and
    `address_space_limit_enforced` in result, progress and ledger; distinct from
    `peak_rss_bytes` / `observed_memory_kind="peak_rss"`.
  - `SF1AResourceLimit.restore_address_space_limit()` restores the pre-run limit
    (used by in-process callers; the supervised child dies after the run).
  - Incremental atomic `progress.json` checkpoints at `claimed`,
    `receptor_reference_prepared`, each candidate boundary (`after_candidate_N`),
    `candidates_finished` and `finalizing`; every checkpoint contains the full
    candidate set with unprocessed rows explicitly `NOT_RUN` (no retry).
  - `reference_mapping_sha256` (REV7 digest) vs
    `reference_mapping_artifact_sha256` (JSON byte SHA) kept distinct end-to-end.
  - `pre_candidate_hook` synthetic-only seam retained.
- `betelgeuze_engine_v2/docking/r7_1gpk_preparation_worker.py` (new)
  - JSON-protocol worker `run_preparation_worker(payload)` for
    `scorer_resource_supervisor.run_supervised_call`.
  - Forces `enforce_address_space_limit=True` for the real supervised child.
  - `SF1A_SYNTHETIC_DELAY_SECONDS` honored only with `--synthetic-qa`
    (sleep occurs at the provider seam after claim persistence; never honored on
    non-synthetic path).
  - Parent-side `persist_supervisor_failure` writes `supervisor_failure.json`
    and a failure ledger (`terminated_by_supervisor`, `supervisor_status`,
    `no_automatic_regeneration=true`, `no_automatic_retry=true`) preserving
    partial `progress.json`; never overwrites an existing result/claim.
  - Exit codes: 0 success, 2 usage/wall-seconds parse, 3 approval/claim/preflight,
    4 run/dependency/verification or unexpected supervisor failure, 5 missing
    Agent A seam module (legacy), 6 wall timeout, 7 child memory_exceeded,
    8 RLIMIT_AS limits unavailable.
- `tools/r7/run_sf1a_preparation.py`
  - Preserves all Wave 8 flags; adds `--wall-seconds` (float, default 300.0,
    `0 < value <= 300`, else exit 2 before claim/input).
  - Supervises child via `run_supervised_call(..., address_space_limit_bytes=4GiB)`;
    parent enforces whole-run wall budget with OS timeout + process-group SIGKILL.
  - `limits_unavailable` refused before spawning/loading input.
  - Loads SF-1A pure-Python modules via namespace package stubs so the 4 GiB
    child limit is not defeated by eager heavy docking-package imports.
  - In-process `execute_cli` helper is QA-only and deliberately does not lower
    parent `RLIMIT_AS`; the real CLI path always forces it in the child.
- Tests:
  - `tests/unit/test_r7_1gpk_runner_w9.py` (new, 7 tests): split mapping pins,
    CLI help/wall-seconds validation, approval pin refusal, in-process split-pin
    propagation without parent RLIMIT_AS, supervised timeout partial evidence
    (progress/metrics/ledger/claim), synthetic delay ignored without
    `--synthetic-qa`, candidate-boundary checkpoint.
  - Existing `test_r7_1gpk_preparation_runner.py` + `test_r7_1gpk_runner_w8.py`
    remain green.
- Docs: `docs/r7/R7-SF-1A-PREPARATION-RUNNER.md` updated for Wave 9 supervisor,
  child-only RLIMIT_AS, actual limit recording, exit codes and progress evidence.

## Verification

- `python3 -m pytest -q tests/unit/test_r7_1gpk_preparation_runner.py
  tests/unit/test_r7_1gpk_runner_w8.py tests/unit/test_r7_1gpk_runner_w9.py
  tests/unit/test_r7_independent_wave9_cli_e2e.py`: **46 passed** (13.08 s);
  see `pytest.log`.
- `ruff check` + `ruff format --check` on owned files: clean; see `ruff.log`.
- Manifest validation: `python3 tools/r7/validate_r7_evidence.py --manifest
  r7-evidence/r7-1gpk-runner-w9/FILE-SHA.tsv`: PASS (see
  `manifest-validation.log`).

## Unresolved / integration notes

- `tests/unit/test_r7_independent_wave8_sf1a_cli.py::test_full_synthetic_cli_success_path`
  still fails at the Agent A reference-mapping gate (`contract must be
  r7-sf1a-reference-mapping-artifact/1.0.0`); it uses the pre-Wave-9
  `r7-sf1a-reference-mapping/1.0.0` fixture and does not supply the distinct
  `reference_mapping_artifact_sha256` pin. This is outside Agent B ownership and
  is expected to be migrated by Agent A/MAIN. The Wave 9 independent e2e suite
  (`test_r7_independent_wave9_cli_e2e.py`) is green.
