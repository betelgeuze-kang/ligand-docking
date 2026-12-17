# R7 Wave 6 Parallel Development — Final Integration Report

Status: **WAVE6_COMPLETE — SF-1A/1B/1C and R7-1C real execution HOLD pending separate approval**
Date: 2026-12-15 (Asia/Seoul)
Agent model: MAIN + Agent A (docking/preparation) + Agent B (scoring engine) + Agent C (independent QA/supervisor)

No real CASF files were loaded, no NativeScorerV1/native extension was called, no molecule
preparation/minimization/docking was executed, no production defaults were changed, and no
commit/merge/push was performed. Cumulative evaluator calls: **104**.

---

## 1. Deliverables

### Agent A — 1gpk input preparation contract (implementation only, not executed)

- `betelgeuze_engine_v2/docking/r7_1gpk_preparation.py`
  - `PREPARATION_CONTRACT = "r7-sf1a-input-preparation/1.0.0"`, request/selection/candidate-set,
    common-target, bound-set, proposal-pin, receptor-fingerprint, pocket and topology contracts.
  - Fixed four 1gpk primary candidates (`1gpk_159`, `1gpk_182`, `1gpk_194`, `1gpk_231`).
  - Common receptor/pocket/context built once per target and bound by SHA; candidate heavy
    coordinates preserved bit-identically; hydrogen geometry produced through
    `hydrogen_geometry.validate_hydrogen_geometry` (no duplicate H placement paths).
  - 6YQW methyl-H placement regression covered (2 tests).
  - Without recorded REV7 proposal pins the preflight returns
    `REV7_PROPOSAL_SHA_NOT_PINNED:<candidate_id>` — no guessing.
- Tests: `tests/unit/test_r7_1gpk_preparation.py` — **24 passed**.
- Docs: `docs/r7/R7-1GPK-PREPARATION-CONTRACT.md`,
  `docs/r7/R7-SF-1A-INPUT-PREPARATION-REQUEST.md` (PENDING_APPROVAL / HOLD).
- Evidence: `r7-evidence/r7-1gpk-prep/` — manifest **6/6 PASS**.

### Agent B — real scorer adapter, call accounting, provenance

- `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py` (new)
  - Real scorer factory bound by scorer source SHA, native extension SHA and `Cargo.lock` SHA;
    common context/authority match; `score_terms()` binding to proposal/context/config/backend.
  - The real path requires the supervised seam; mock/test-double paths remain explicitly
    separate. Approval-free entry still raises `RealScorerCallBlockedError`-family block.
  - `real_scorer_calls` counts completed real rows; contract violations increment
    `calls_contract_violations`.
- `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` (updated)
  - Contract versions: entry `r7-sf1-real-scorer-entry/1.0.0`, score result
    `r7-sf1-score-result/1.1.0`, run result `r7-sf1-scoring-run-result/1.1.0`, call accounting
    `r7-sf1-call-accounting/1.0.0`.
  - Accounting keys (11): `calls_reserved`, `calls_started`, `calls_completed`, `calls_failed`,
    `calls_not_run`, `calls_budget_consumed`, `real_scorer_calls`,
    `native_evaluator_calls_before`, `native_evaluator_calls_after`, `calls_pre_call_blocked`,
    `calls_contract_violations`.
  - Stop-on-first-failure: an exception or contract violation after a started call persists the
    partial result, records failed/not-run and re-raises; remaining candidates are never scored.
  - Pre-call blocks (limits unavailable, native identity mismatch, blocked real path) consume
    no budget: `reserved=1, started=0, failed=0, pre_call_blocked=1, not_run=3,
    budget_consumed=0, real_scorer_calls=0`.
  - Full provenance in score results: total and scoring terms, proposal/context/config
    fingerprints with source, backend receipt, scorer kind, `native_called`, return-value digest.
  - `external_scoring_runner.py`: atomic publish with overwrite guard (existing published result
    is never replaced).
- Tests: `tests/unit/test_r7_sf_wave6_accounting.py`, `test_r7_sf_wave6_adapter.py` —
  **61 passed** including the Wave 5 entry tests.
- Docs: `docs/r7/R7-SF-1-REAL-SCORER-ADAPTER.md`, `docs/r7/R7-SF-1-CALL-ACCOUNTING.md`,
  updated `R7-SF-1-SCORING-EXECUTION-REQUEST.md` (per-call 60 s is a hard cap clamped by
  `min(60.0, 300.0 - elapsed_total)` inside the 300 s hard total budget and 4 GiB hard memory
  limit).
- Evidence: `r7-evidence/r7-sf-wave6/` — manifest **14/14 PASS**
  (`4922dea1b13143956a0bdc2fd66a7eb5b088989e8f6ef0c28d8770e9eac1ab0e`).

### Agent C — OS resource supervisor + independent QA

- `betelgeuze_engine_v2/docking/scorer_resource_supervisor.py`
  - stdlib-only; `run_supervised_call(worker_module, worker_attr, payload, *, wall_seconds,
    memory_bytes, python_executable=None, env=None, pythonpath=(), limits_available=None)`.
  - Worker runs in a separate process (`shell=False`, `start_new_session=True`, process-group
    kill, `RLIMIT_AS`), JSON payload/response via explicit temp files; statuses
    `ok|timeout|memory_exceeded|crashed|protocol_error|limits_unavailable`;
    `retry_allowed=False`; supports only importable `module:attr` workers.
  - `SUPERVISOR_CONTRACT = "r7-wave6-scorer-resource-supervisor/1.0.0"`.
- Tests: 126 independent tests across supervisor (52), accounting (6), contract (18),
  adapter (23), integration (27); 14 pre-contract Wave 5 independent cases updated to the Wave 6
  contract (Wave 5 evidence bundle left immutable as historical, see §4).
- Static audit: `tools/r7/audit_wave6_scoring_readiness.py` — **33/33 PASS**, evaluator=104.
- Docs: `docs/r7/R7-INDEPENDENT-QA-WAVE6.md`.
- Evidence: `r7-evidence/independent-review/wave6/` — manifest **20/20 PASS**
  (`4fab0cfdfb754f807b4a2da8fb0dc777a0fde9690f1c3c5f2171ebe8057bd982`).

### MAIN — R7-1C product search connection + integration

- `betelgeuze_engine_v2/docking/r7_docking_search_connection.py` (new)
  - `CONNECTION_CONTRACT = "r7-1c-product-search-connection/1.0.0"`,
    `DRY_RUN_CONTRACT = "r7-1c-product-search-dry-run/1.0.0"`.
  - Planned attempts = candidates × seeds; `dry_run_product_search()` validates everything and
    invokes the runner seam with a recorder only (never the evaluator; `evaluator_calls=0`).
  - `execute_product_search()` requires an explicit approval record and refuses otherwise.
  - `generation_from_pipeline_result()` maps real `DockingPipelineResultV1` rows into
    generation records with success/refinement states, preserves failed rows, and refuses
    contradictory combinations (e.g. refinement_failed + scored).
  - `selected_successors()` builds NOT_SCORED coordinate carriers without inheriting scores;
    `internal_evaluator_upper_bound()` computes the internal search evaluator cost cap.
- `betelgeuze_engine_v2/docking/r7_docking_search_stage.py` — contract bumped to
  `r7-1c-docking-search-stage/1.1.0`; rules: not-applied may be scored, refinement-failed may
  not be scored, pre-sha None only when search failed.
- Tests: `tests/unit/test_r7_docking_search_connection.py` (+ updated
  `test_r7_docking_search_stage.py`) — **33 passed**.
- Docs: `docs/r7/R7-1C-PRODUCT-SEARCH-CONNECTION.md`,
  `docs/r7/R7-1C-PRODUCT-SEARCH-EXECUTION-REQUEST.md` (HOLD — no real search).
- Evidence: `r7-evidence/r7-1c-wave6/` — manifest **7/7 PASS**.

---

## 2. Verification (MAIN integration)

| Check | Result |
| --- | --- |
| `tests/unit/test_r7*.py` union | **1366 passed, 1 skipped** in 39.18 s (1 skip = pre-existing F10, out of scope) |
| `r7-evidence/r7-1gpk-prep` | 6/6 PASS |
| `r7-evidence/r7-sf-wave6` | 14/14 PASS |
| `r7-evidence/independent-review/wave6` | 20/20 PASS |
| `r7-evidence/r7-1c-wave6` | 7/7 PASS |
| `verify_wave6_integration.py` | ok=true, failures=[] (contracts + union log + all manifests) |
| Evidence policy audit | see `r7-evidence/r7-parallel-integration-w6/archive-policy.json` |

Contracts pinned by the integration verifier:

- R7-1C stage `r7-1c-docking-search-stage/1.1.0`; connection `r7-1c-product-search-connection/1.0.0`
- 1gpk preparation `r7-sf1a-input-preparation/1.0.0`
- SF-1 entry `r7-sf1-real-scorer-entry/1.0.0`, result `r7-sf1-scoring-run-result/1.1.0`,
  score result `r7-sf1-score-result/1.1.0`, accounting `r7-sf1-call-accounting/1.0.0`
- SF-1 max calls = 4, per-call hard cap = 60 s, accounting keys = 11
- Supervisor `r7-wave6-scorer-resource-supervisor/1.0.0`

---

## 3. Decisions fixed in Wave 6

1. **60 s is a hard per-candidate cap**, not a reference value: effective wall limit is
   `min(60.0, 300.0 - elapsed_total)`; the 300 s total and 4 GiB memory limits are hard too.
2. **Stop-on-first-failure** is the required contract: started-call exception/violation preserves
   partial results and re-raises; pre-call blocks consume no budget and are reported as
   `pre_call_blocked` with `call_attempted=False`.
3. **Provenance is part of the score result**: terms, proposal/context/config fingerprints with
   source, backend receipt, scorer kind, `native_called`, return digest. Unsupported native
   effective-config readback stays `NOT_VERIFIED`.
4. **Wave 5 evidence was not re-pinned**: 14 independent test expectations were updated to the
   new contract; the Wave 5 bundle is now `HISTORICAL_SOURCE_DRIFT` in
   `r7-evidence/archive-status.json`, Wave 6 bundles are `CURRENT_VERIFIED`.
5. **No compatibility weakening**: production defaults unchanged, real scorer entry still
   blocked without approval, mock paths never count as real scorer evidence.

---

## 4. Open issues / limits

- **SF-1A** (1gpk actual common preparation) requires separate approval: the contract and
  request are ready; REV7 proposal pins must be supplied in the approval artifact before the
  preflight can pass.
- **SF-1B/SF-1C** (context freeze + real NativeScorerV1 scoring) remain HOLD; 4 calls budgeted.
- **R7-1C** real docking search remains HOLD (approval artifact + budget not yet issued).
- Real scorer path is implemented but has never been exercised against the live native
  extension; the adapter validates identity/metadata statically and in mock/tests only.
- Supervisor residual limits: memory classification uses `RLIMIT_AS` + policy classification
  (not cgroup RSS proof); workers must be importable `module:attr` callables; a
  `SIGKILL` without a response is classified `memory_exceeded` by policy.
- `tests/unit/test_r7_sf_wave5_entry.py` cases were updated by Agent C? — no; 14 stale cases in
  the Wave 5 independent QA files were updated by Agent C; Wave 5 manifest kept immutable.
- Union skip (1) is the pre-existing `test_r7_1c_*` F10 skip from Wave 5, out of Wave 6 scope.

---

## 5. Next approval items

1. **SF-1A execution approval** — 1gpk common receptor/ligand preparation for the fixed 4
   candidates (evaluator calls 0).
2. After SF-1A evidence review: **SF-1C** real scoring of the 4 candidates (4 NativeScorerV1
   calls), then **SF-2** original/successor comparison (8 calls).
3. **R7-1C** actual docking search — separate approval; internal evaluator budget upper bound
   documented in `R7-1C-PRODUCT-SEARCH-EXECUTION-REQUEST.md`.
4. Further evidence-policy drift: Wave 2–5 bundles remain historical; no re-pinning performed.

---

## 6. Evidence index

- `r7-evidence/r7-1gpk-prep/` — A manifest, pytest/ruff logs
- `r7-evidence/r7-sf-wave6/` — B manifest, pytest/ruff logs
- `r7-evidence/independent-review/wave6/` — C manifest, audit JSON, pytest/ruff logs
- `r7-evidence/r7-1c-wave6/` — MAIN manifest, logs
- `r7-evidence/r7-parallel-integration-w6/` — union log, integration verifier + JSON,
  archive-policy audit, FILE-SHA.tsv
- `r7-evidence/archive-status.json` — updated status (wave 6 current; wave 2–5 historical)
