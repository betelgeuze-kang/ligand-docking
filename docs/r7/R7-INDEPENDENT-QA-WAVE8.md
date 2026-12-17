# R7 Wave 8 — Independent QA: SF-1A executable path through the CLI

- Date: 2026-12-15 (KST)
- Worktree: `/home/betelgeuze/분자동역학/.worktrees/r6`
- Role: Agent C (Independent QA), Wave 8
- Scope: synthetic/static-only verification of the SF-1A preparation CLI
  (`tools/r7/run_sf1a_preparation.py`) through Agent A's real loader/provider
  interfaces and Agent B's runner/CLI. No real CASF input was read, no
  `NativeScorerV1`/scorer was called, no minimization/docking was run, no
  production default was activated, and no commit/merge/push was performed.
- Evaluator call count: 104 before and after; SF-1A allows 0 calls.

## Product freeze inspected

| file | bytes | SHA-256 |
| --- | ---: | --- |
| `betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py` | 24317 | `8b048f9914225e321d14b39797934627b30aa2ddf421a00b47170878cfb7e9ef` |
| `betelgeuze_engine_v2/docking/r7_1gpk_complex_provider.py` | 30609 | `0ceb5f6ffa31720d9204117ff07738d1fea2456247c81abe02138a7526d6d47b` |
| `betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py` | 113647 | `83866a33c30c481feda1fb8f0bc158a0980e26ae4225f848ea9f17dfdc11b87a` |
| `betelgeuze_engine_v2/docking/r7_1gpk_preparation.py` | 128618 | `1f8c4e28300f461e96f0d6395b2ffcd35af2a361aa8f59653c8d8c0e9f1cf2be` |
| `tools/r7/run_sf1a_preparation.py` | 15976 | `602c3360619f91fde74499ccf9e569ac92a2f34bbe1c956eac8524b53d81918d` |
| `docs/r7/R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md` | 6115 | `c631a03cdc46f6f419f3e62ee8194a7eda3140fd25426d7451af74f1b0212119` |

Agent B confirmed the runner/CLI were frozen at the above SHAs before the
final Wave 8 suite run. The loader/provider/preparation module were unchanged
during QA.

## Verification results

| check | result |
| --- | --- |
| Wave 8 independent suite (`test_r7_independent_wave8_sf1a_cli.py` 28 + `test_r7_independent_wave8_boundaries.py` 4) | **32 passed** |
| Wave 7 / 1gpk regression (§9) | **222 passed** |
| Combined Wave 8 + Wave 7/1gpk relevant suite | **254 passed** |
| Static/contract audit (`tools/r7/audit_wave8_sf1a_execution.py`) | **PASS 30/30**, exit 0 |
| Ruff check + `ruff format --check` on QA files | clean |
| Manifest validation (`validate_r7_evidence.py --manifest .../wave8/FILE-SHA.tsv`) | PASS (see evidence README) |

The 222-test regression run contains:
`test_r7_independent_wave7_candidates.py` (33),
`test_r7_independent_wave7_{explicit_h,supervisor,tamper,worker}.py` (92),
`test_r7_1gpk_preparation.py`, `test_r7_1gpk_preparation_runner.py`,
`test_r7_1gpk_casf_loader.py`, `test_r7_1gpk_complex_provider.py`, and
`test_r7_1gpk_runner_w8.py`.

## Required scenario coverage

1. **Full synthetic success via subprocess CLI** — 4 candidates
   (`1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`), 37 atoms/18 heavy/19 H,
   C15H19N2O, charge +1, Mol0 ligand + Mol1 pocket; synthetic complex PDB
   (receptor ATOMs + HUP:A:1540 reference), frame freeze, reference mapping,
   approval with every frozen SHA pin, source pins (loader/provider/runner/
   policy doc), nonce/claim path/timestamps. Exit 0, `COMPLETED` for all four,
   `preparation_binding_sha256` 64-hex, four `candidate_arrays/*.json` and
   `result.json`, claim consumed, independent canonical result-SHA check.
2. **Approval gates** — absent approval, file-SHA mismatch, `PENDING`/`REJECTED`,
   empty nonce, empty message id, future `issued_at`, expired `expires_at`,
   approval/claim path mismatch, and pre-existing claim are all refused by the
   CLI before any loader/provider call or output creation.
3. **Single-use claim** — second run with the same approval and same/different
   output path is rejected (`CLAIM_ALREADY_CONSUMED`); a different claim path
   is rejected by approval binding; the first claim receipt and claim bytes are
   unchanged by the second attempt.
4. **Tamper / swap** — CASF pickle byte change aborts with
   `CASF_FILE_SHA_MISMATCH` (earlier candidate `COMPLETED`, failing candidate
   `FAILED`, remaining `NOT_RUN`); candidate order/list/duplicate manipulation
   is rejected (`APPROVAL_INVALID` at CLI, specific `CANDIDATE_*` codes in the
   runner); extra-H and implicit-H fixtures are rejected as candidate failures;
   complex PDB swap (`FRAME_COMPLEX_SHA_MISMATCH`) and frame/reference-mapping
   byte tamper (`FRAME_FREEZE_SHA_MISMATCH` / `REFERENCE_MAPPING_SHA_MISMATCH`)
   are rejected with no `result.json`.
5. **Geometry-invalid candidate** — stretched H bond yields `PARTIAL`: one
   candidate `FAILED` with a hydrogen-geometry code, the other three
   `COMPLETED`, `not_run_count=0`. Input-SHA/runtime failures abort and mark the
   remainder `NOT_RUN`.
6. **Persistence / resource limits** — read-only output directory produces
   exit 4 `PERSISTENCE_FAILED`, no `result.json`, claim still consumed; the
   in-process resource guard with a scripted clock aborts on
   `RESOURCE_LIMIT_EXCEEDED` with one `COMPLETED`, one `FAILED`, two
   `NOT_RUN`, no binding, and no automatic retry.
7. **No SF-1B/C scoring or proposal calls** — static AST checks on runner, CLI,
   loader and provider find no scorer import/call, no `score_pose`, and no
   `docking_proposal_fingerprint`; a runtime spy injected through
   `sitecustomize.py` wraps `ChemistryPoseScorerV1.score/score_batch/
   score_terms/score_terms_batch`, `run_authenticated_scorer_v1_guided_search`
   and `proposals.generate_bounded_docking_proposals`, and records no call
   during the full CLI success path. `scorer_called=False`, evaluator
   104→104, and `preparation_binding_sha256` is the only binding published.
8. **Audit tool** — `audit_wave8_sf1a_execution.py` checks approval defaults
   (PENDING, not APPROVED), nonce/message/claim/timestamp validation, claim
   binding, `preparation_binding_sha256`, no scoring import/call in the SF-1A
   path, CLI flags, source-SHA pin verification, no real-load bypass, and
   synthetic-only seams. Output JSON has checks/passed/total/verdict.
9. **Wave 7 regression** — see above. The Wave 7 independent candidate file
   required a test-contract migration (details below).

## Findings and cross-agent notes

- **Found and fixed during QA (runner):** with `--synthetic-qa`, CLI-built
  candidate sets failed preflight with `REV7_MAPPING_SHA_MISMATCH` because
  `ApprovedCandidateSet.__post_init__` re-ran outside `_synthetic_anchor_scope`.
  Agent B fixed it by wrapping the revalidation in
  `_synthetic_anchor_scope(approval, enabled=True)`
  (`r7_1gpk_preparation_runner.py:1118`); `test_full_synthetic_cli_success_path`
  is green.
- **CLI normalization (runner/CLI):** candidate list/order/duplicate/not-approved
  errors are normalized by the CLI to `APPROVAL_INVALID` (runner
  `verify_frozen_bindings` keeps the specific `CANDIDATE_*` codes). This matches
  the tests and was confirmed by Agent B.
- **Wave 7 test migration (QA-owned file):** Wave 8 P0 made `status` default
  `PENDING` and made nonce/message/claim path/timestamps/source SHA pins
  mandatory. The Wave 7 independent candidate harness was updated to build a
  fully valid approval, rebind its claim path to the harness temp path, and use
  Wave 8 result fields/stop-policy accounting (no `bound_set_digest_sha256` /
  `docking_proposal_fingerprint_sha256`; runtime/input aborts use
  `attempted/completed/failed/not_run` and `ABORTED`). No product file was
  edited by QA. Before migration the file had 24 stale failures and 9 passes.
- **Actual CLI interface:** flags are `--approval`, `--approval-sha256`,
  `--claim-path`, `--output-dir`, `--candidate-input-dir`, `--complex-pdb`,
  `--frame-freeze`, `--reference-mapping`, plus `--json` and the QA-only
  `--synthetic-qa` seam. Exit codes: 0 success, 2 usage/CLI, 3 approval/claim/
  preflight gate, 4 runner/verification/persistence failure. Output uses
  `candidate_arrays/<candidate_id>.json` and `result.json` with
  `preparation_binding_sha256`, `candidate_statuses`,
  `completed_count`/`failed_count`/`not_run_count`, and `no_retry`.
- **Residual risk:** `--synthetic-qa` explicitly relaxes only frozen
  candidate/complex/freeze/reference SHA pins to allow synthetic fixtures; it is
  QA-only and must not be used with production inputs. The default path retains
  all frozen anchors. Approval authenticity ultimately depends on an external
  approved approval file whose SHA-256 is supplied out-of-band; the CLI itself
  cannot verify who approved it.
- **Static-only limits:** runtime spy covers known scorer/proposal entry points
  but cannot prove the absence of arbitrary dynamic imports or subprocess
  calls; no real-input, OS-kill/process-abort, or true timeout-elapse CLI test
  was run. Resource-limit behavior was verified with injected clock ticks and
  the persistence failure with a read-only directory.

## Evidence

All logs and hashes are under `r7-evidence/independent-review/wave8/`:
`FILE-SHA.tsv`, `README.md`, `audit-wave8.json`, `audit-wave8.stdout.txt`,
`pytest-wave8.txt`, `pytest-wave7-regression.txt`, `pytest-combined.txt`,
`ruff.txt`.
