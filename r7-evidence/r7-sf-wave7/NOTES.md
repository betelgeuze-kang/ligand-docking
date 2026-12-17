# R7 Wave 7 SF-1 evidence (Agent B — Scoring Engine)

Deterministic/synthetic evidence for the Wave 7 production native-scorer worker
seam, mock refusal, worker-response validation, call accounting on timeout/crash,
and address-space vs observed-RSS terminology. No real scorer call, no NativeScorerV1
call, no native extension import/load, no CASF input load, no molecule operation,
minimization, or docking was performed while producing this bundle. Cumulative
evaluator count remains 104. Real scoring remains PENDING APPROVAL / HOLD.

## Commands (captured in this directory)

- `pytest.log`:
  - `python3 -m pytest tests/unit/test_r7_sf_wave7_worker.py -q --no-header`
    — **31 passed**.
  - `python3 -m pytest tests/unit/test_r7_sf_*.py -q --no-header`
    — **282 passed**.
- `ruff.log`:
  `python3 -m ruff check betelgeuze_engine_v2/docking/external_real_scorer_worker.py
  betelgeuze_engine_v2/docking/external_real_scorer_adapter.py
  betelgeuze_engine_v2/docking/external_real_scorer_entry.py
  tests/unit/test_r7_sf_wave7_worker.py` — **All checks passed!**

## Changed / created files in this wave

- `betelgeuze_engine_v2/docking/external_real_scorer_worker.py` (new): approved
  `score_pose` worker, lazy approved-path `ChemistryPoseScorerV1` import, pinned
  source/extension/Cargo.lock file hashing, shared target-context/authority/proposal
  reconstruction, strict worker protocol `r7-wave7-native-scorer-worker-request/1.0.0`
  and `r7-wave7-native-scorer-worker-response/1.0.0`, settled terms response.
- `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py`: approved worker
  allowlist (`verify_approved_worker_identity`, `APPROVED_WORKER_SEAMS`,
  `SCORER_WORKER_NOT_APPROVED`), strict worker-response validation
  (`_verify_worker_response`, `_validate_session`), `SF1_MAX_ADDRESS_SPACE_BYTES`
  naming with documented legacy `SF1_MAX_RSS_BYTES` alias. Existing seams/contracts
  preserved.
- `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`: observed-RSS vs
  RLIMIT_AS terminology corrected in module/ProcessResourceMonitor/check_resources;
  added `SF1_MAX_OBSERVED_RSS_BYTES` and `SF1_MAX_ADDRESS_SPACE_BYTES` exports and
  resource fields `max_observed_rss_bytes` / `max_address_space_bytes`; legacy
  `SF1_MAX_RSS_BYTES` / `RSS_LIMIT` / `max_rss_bytes` retained for compatibility.
  No contract version bump.
- `tests/unit/test_r7_sf_wave7_worker.py` (new, 31 tests): valid synthetic worker
  accepted through adapter/entry with exact accounting; mock/fake/synthetic/stub/
  dummy/unlisted worker and session rejection; source/extension/config/authority
  mismatch; tampered/missing terms, backend receipt, proposal/context fingerprint,
  digest rejected; timeout/crash and pre-start outcome accounting; runtime mock
  result refusal; explicit test-double seam accepted and marked non-real; worker
  identity mismatch; address-space/observed-RSS distinction.
- Docs: `docs/r7/R7-SF-1-NATIVE-WORKER.md` (new); Wave 7 addenda in
  `docs/r7/R7-SF-1-REAL-SCORER-ADAPTER.md` and
  `docs/r7/R7-SF-1-CALL-ACCOUNTING.md`; terminology correction + addendum in
  `docs/r7/R7-SF-1-EXECUTION-ENTRY.md`. Previous docs/evidence preserved.
  `R7-SF-1-EXECUTION-BUDGET.md` is MAIN-owned and still has "peak RSS" wording;
  reported as a follow-up, not edited.
- `external_scoring_runner.py` was not edited (no change required).

## Manifest construction note

`FILE-SHA.tsv` is built manually with sorted `sha256sum` output in the validator's
strict `sha256<TAB>files` format, repository-relative paths only (the helper
`tools/r7/build_manifest.py` is absent from this worktree). It lists the code,
tests, docs, and stored evidence logs/NOTES; manifest validation output is generated
after the manifest and therefore is not listed. `MANIFEST-DIGEST.txt` records the
SHA-256 of `FILE-SHA.tsv`.

## Validation

`python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/r7-sf-wave7/FILE-SHA.tsv`
(result in `manifest-validation.log` / `manifest-validation.json`).

## Pinned identity values (fail-closed; never imported/executed)

- native extension `c914ca62e3cbf9abc052462a386ad702025b2176c0dd3d726456ba1ca27eff3c`
- Cargo.lock `2b8cfac4162a1571c177ece26fe8e2b3ebea25306d87ce31f3243fe4e6e925d5`
- `scorer_v1.py` `2aec60852e4d2ef3f4f0a852181efdec648f8a4abebadcdb82d35f61799bd81`

Native effective-config readback remains **NOT_VERIFIED**. Contract versions:
worker request/response new `r7-wave7-native-scorer-worker-{request,response}/1.0.0`;
score-result/run-result and call-accounting contracts unchanged from Wave 6.
