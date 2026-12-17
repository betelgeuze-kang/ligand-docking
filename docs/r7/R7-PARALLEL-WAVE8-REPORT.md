# R7 Parallel Wave 8 Report — SF-1A Executable Completion

Date: 2026-12-15
Scope approval: `APPROVED_FOR_R7_WAVE8_SF1A_EXECUTABLE_COMPLETION_ONLY`
Status: synthetic/static development only. No real CASF load, no real molecular
preparation, no NativeScorerV1 call, no minimization/docking, no production
default activation, no commit/merge/push. Cumulative evaluator calls: 104.

## 1. Wave 8 assignments and deliverables

| Owner | Work | Result |
|---|---|---|
| Agent A | Concrete real CASF loader + frozen complex provider | `betelgeuze_engine_v2/docking/r7_1gpk_casf_loader.py`, `r7_1gpk_complex_provider.py`; 37 tests; evidence `r7-evidence/r7-1gpk-loader-w8/` 5/5 PASS |
| Agent B | SF-1A runner/CLI approval, single-use claim, limits, SF-1A/SF-1B separation, persistence | `r7_1gpk_preparation_runner.py` updated, `tools/r7/run_sf1a_preparation.py`; 20 new tests; evidence `r7-evidence/r7-1gpk-runner-w8/` 7/7 PASS |
| Agent C | Independent QA of the real-path CLI and boundaries | `tests/unit/test_r7_independent_wave8_sf1a_cli.py` (28), `test_r7_independent_wave8_boundaries.py` (4), `tools/r7/audit_wave8_sf1a_execution.py` (30 checks PASS); evidence `r7-evidence/independent-review/wave8/` 20/20 PASS |
| MAIN | SF-1B prepared context, conversion, candidate proposal binding, worker serialization dry-run | `betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py`; 10 tests; evidence `r7-evidence/r7-sf1b-context-w8/` 4/4 PASS; docs `docs/r7/R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md`, `docs/r7/R7-SF-1B-EXECUTION-REQUEST.md` |

## 2. Wave 7 review corrections closed

- **P0-1 real loader/provider**: `RealCASFLoader` reuses `isolated_pickle_loader`, preserves Mol0 ligand / Mol1 diagnostics-only roles and atom order, verifies candidate SHA, rejects traversal/symlinks/role swaps; `FrozenPDBComplexProvider` verifies complex/freeze/reference-mapping SHAs, applies the frozen receptor policy, records excluded residues/atoms, extracts `HUP:A:1540`, and returns verified SHAs. Synthetic pickle and synthetic PDB paths are tested end-to-end.
- **P0-2 approval/single-use**: `SF1AApprovalArtifact.status` defaults to `PENDING`, executes only on explicit `APPROVED`; requires `approval_message_id`, single-use non-empty `approval_nonce`, `claim_path`, timezone-aware `issued_at`/`expires_at`; CLI verifies external `--approval-sha256`; `FileSingleUseClaim` uses `O_CREAT|O_EXCL` and rejects reuse including via a different output directory; loader/provider/runner/policy-document SHAs are pinned.
- **P0-3 SF-1A/SF-1B separation**: runner no longer calls `build_common_target`, `bind_candidates`, or `docking_proposal_fingerprint`; emits only `preparation_binding_sha256` (`r7-sf1a-preparation-binding/1.0.0`) on `COMPLETED`, otherwise null. SF-1B proposal identities live in MAIN's `r7_sf1b_prepared_context.py`.
- **P0-4 limits and stop policy**: `SF1AResourceLimit` wall 300s and `RLIMIT_AS` 4 GiB (address-space limit separate from observed peak RSS); input SHA/runtime-isolation/persistence failure aborts whole run with remaining `NOT_RUN`; per-candidate H-geometry rejection records `FAILED` and continues with no retry; resource exceed aborts. Candidate prepared coordinates, arrays, result, failure ledger, receptor/reference, claim receipt are persisted and reload-verified.

## 3. Verification

- Full R7 union suite: `python3 -m pytest -q tests/unit/test_r7*.py` → **1651 passed, 1 skipped** in 104.46s (log: `r7-evidence/r7-parallel-integration-w8/pytest-union-wave8.log`).
- Manifests validated by `tools/r7/validate_r7_evidence.py`: loader-w8 5/5, runner-w8 7/7, independent-review/wave8 20/20, r7-sf1b-context-w8 4/4, integration-w8 4/4 — all PASS.
- Agent C QA: Wave 8 32 passed; Wave 7 + 1gpk regression 222 passed; combined 254 passed; audit 30/30 PASS.
- Agent B: targeted 60 passed; ruff clean. Agent A: 37 passed; ruff clean.
- Archive policy audit PASS after refreshing archive status (see section 5).
- Evidence policy audit: `r7-evidence/r7-parallel-integration-w8/evidence-policy-audit.json` (ok, 5 current-wave bundles all valid).

## 4. Agent C findings incorporated

- Fixed `--synthetic-qa` preflight `REV7_MAPPING_SHA_MISMATCH` caused by `ApprovedCandidateSet` revalidation outside `_synthetic_anchor_scope` (`r7_1gpk_preparation_runner.py:1118`).
- CLI normalizes candidate list/order/duplicate/not-approved errors to `APPROVAL_INVALID`; runner keeps the finer `CANDIDATE_*` codes.
- `--synthetic-qa` relaxes frozen pins for synthetic fixtures only and must never be used with production inputs; default path retains all pins.
- Residual limits (static/synthetic only): no true OS process-abort/timeout CLI test (resource abort is tested in-process with injected clock; persistence failure via read-only directory); runtime spy covers known scorer/proposal entry points; no real CASF/scorer/minimization/docking executed.

## 5. Archive status and source drift

- Wave 7 bundles `independent-review/wave7`, `r7-1gpk-prep-w7`, `r7-1c-search-handoff` are marked `HISTORICAL_SOURCE_DRIFT` (runner, contract doc, QA candidate test, approval draft changed in Wave 8). Their manifests were not re-pinned; historical evidence remains immutable.
- Wave 8 bundles added as `CURRENT_VERIFIED`: `r7-evidence/r7-1gpk-loader-w8`, `r7-evidence/r7-1gpk-runner-w8`, `r7-evidence/independent-review/wave8`, `r7-evidence/r7-sf1b-context-w8`, `r7-evidence/r7-parallel-integration-w8`.
- `r7-evidence/archive-status.json` updated: `"updated": "2026-12-15 wave8"`.

## 6. Open items / approvals

- **SF-1A real execution**: approval artifact not issued; `tools/r7/run_sf1a_preparation.py` remains HOLD. Editing loader/provider/runner/policy doc invalidates approval source SHA pins and `--approval-sha256`; a fresh approval must be issued for the frozen source set.
- **SF-1B**: prepared-context module and approval request draft are ready; `SF1B_APPROVAL_STATUS = "HOLD"`.
- **SF-1C / SF-2 / SF-3 / R7-1C**: real scoring 4 / 8 / multi-target / docking search all HOLD; no real molecular execution approved.
- NativeScorerV1 calls remain 104 cumulatively; no new evaluator invocation in Wave 8.
