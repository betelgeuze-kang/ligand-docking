# r7-1gpk-runner-w8 (Agent B, Wave 8 — SF-1A execution control + CLI)

Synthetic/static-only development. No real CASF files read, no NativeScorerV1 or
scorer call, no minimization/docking, no production defaults activated, no
commit/merge/push. Cumulative evaluator count: 104 (SF-1A calls: 0).

## Delivered

- `betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py`:
  - P0-2: `SF1AApprovalArtifact.status` defaults to `PENDING`; requires explicit
    `approval_message_id`, single-use `approval_nonce`, `claim_path`,
    timezone-aware/epoch `issued_at`/`expires_at` (issued < expires; rejects
    not-yet-valid and expired), status gate before load. Approval file bytes SHA
    gate. Single-use `FileSingleUseClaim` records approval SHA + nonce and is
    approval-claim-path bound; reuse across output dirs fails
    `CLAIM_ALREADY_CONSUMED`.
  - P0-2: approval pins loader/provider/runner source SHAs and policy document
    SHA (`verify_source_bindings`, fail-closed `SOURCE_FILE_MISSING` /
    `SOURCE_SHA_MISMATCH`); CLI validates approval file SHA first, then
    status/nonce/expiry/claim binding, claim creation, preflight, run.
  - P0-3: SF-1A path no longer calls `build_common_target`, `bind_candidates`, or
    `docking_proposal_fingerprint`; result has no fingerprint field and publishes
    SF-1A-only `preparation_binding_sha256` (`r7-sf1a-preparation-binding/1.0.0`)
    covering prepared ligand, receptor/reference digests and binding pins. Binding
    is published only for `COMPLETED` runs; `PARTIAL`/`FAILED`/`ABORTED` emit
    `null` (fail-closed). Scorer seam remains blocked (`assert_scorer_blocked`,
    `SCORER_CALL_BLOCKED`).
  - P0-4: `SF1AResourceLimit` enforces wall 300 s and 4 GiB address-space cap
    (`RLIMIT_AS`; observed peak RSS separate metric), injectable clock/memory
    reader. Stop policy: input SHA/runtime-isolation/persistence failures abort
    the whole run (remaining `NOT_RUN`), individual candidate geometry failures
    continue with no retry, resource excess aborts with remaining `NOT_RUN`.
  - Per-candidate original/prepared coordinate arrays and SHAs persisted under
    `candidate_arrays/<id>.json`; result JSON + reload verification (JSON SHA,
    coordinate array SHAs) fails closed (`RELOAD_VERIFICATION_FAILED`).
  - Synthetic-QA candidate-set revalidation is wrapped in
    `_synthetic_anchor_scope` (fixes CLI `--synthetic-qa` success path).
- `tools/r7/run_sf1a_preparation.py` (new CLI):
  flags `--approval --approval-sha256 --claim-path --output-dir
  --candidate-input-dir --complex-pdb --frame-freeze --reference-mapping
  [--json] [--synthetic-qa]`; lazy Agent A imports (`RealCASFLoader`,
  `FrozenPDBComplexProvider`) with exact constructor signatures; exit codes
  0 success, 2 usage/parse, 3 approval/claim/preflight gate, 4 dependency/run/
  verification failure; existing output is never overwritten; CLI summary has
  `candidate_statuses`, `preparation_binding_sha256`, counts and `result_sha256`.
  No scorer/SF-1B call path.
- Tests:
  - updated `tests/unit/test_r7_1gpk_preparation_runner.py` (explicit approval
    fields, null partial binding)
  - new `tests/unit/test_r7_1gpk_runner_w8.py` (20 tests): PENDING default,
    nonce/message/timestamps, approval file SHA, claim path/reuse across output
    dirs, source-SHA pins, geometry-continue, input-SHA/runtime abort with
    `NOT_RUN`, resource limits tiny synthetic clock/memory, persistence/reload
    tamper, binding stability/absence of SF-1B fingerprints, coordinate schema,
    CLI parsing/gate/seams/end-to-end fake-loader/provider, no scorer call.
  - Agent C independent suites (owned by Agent C) are green after contract
    migration: `test_r7_independent_wave7_candidates.py` (33 passed) and
    `test_r7_independent_wave8_sf1a_cli.py` (32 passed at last QA report; full
    run below includes current counts).
- Docs:
  - `docs/r7/R7-SF-1A-PREPARATION-RUNNER.md` (new): approval fields, claim flow,
    CLI, limits, stop policy, result schema.
  - `docs/r7/R7-SF-1A-EXECUTION-APPROVAL-DRAFT.md` (refresh): HOLD draft,
    `status=PENDING`, placeholders only; no approval granted.
  - `docs/r7/R7-1GPK-PREPARATION-CONTRACT.md`: §7 runner contract updated.

## Verification

- `python3 -m pytest -q tests/unit/test_r7*.py tests/unit/test_r7_sf_*.py`:
  **1651 passed, 1 skipped** (105.84 s); see `pytest.log`.
- Targeted `tests/unit/test_r7_1gpk_preparation.py
  tests/unit/test_r7_1gpk_preparation_runner.py
  tests/unit/test_r7_1gpk_runner_w8.py`: 60 passed.
- `ruff check` + `ruff format --check` on owned files: clean; see `ruff.log`.
- Manifest validation: `python3 tools/r7/validate_r7_evidence.py --manifest
  r7-evidence/r7-1gpk-runner-w8/FILE-SHA.tsv` (see `manifest-validation.log`).

## Interface notes for Agent A / MAIN

- CLI imports lazily:
  `RealCASFLoader(candidate_input_dir, expected_sha256_by_candidate=...)` and
  `FrozenPDBComplexProvider(complex_pdb_path, expected_complex_sha256=...,
  frame_freeze_path=..., expected_frame_freeze_sha256=...,
  reference_mapping_path=..., expected_reference_mapping_sha256=...)`.
- Loader `.load(candidate_id=..., expected_sha256=...)` returns
  `CASFTwoMolTuple(candidate_id, file_sha256, ligand_molecule, pocket_molecule)`.
  Provider `.load()` returns `FrozenComplexInput` with complex/freeze/reference
  SHAs and receptor molecule/pocket indices.
- Approval pins loader/provider/runner/policy-document SHAs, so after any edit
  to those files the approval JSON (and its external `--approval-sha256`) must
  be regenerated by MAIN; never reuse an old approval.
- `--synthetic-qa` is QA-only and relaxes frozen candidate/complex/freeze/
  reference anchors only; all approval/claim/source/limits/stop gates stay on.
