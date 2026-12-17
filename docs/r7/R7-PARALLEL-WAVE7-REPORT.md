# R7 Wave 7 Parallel Development — Final Integration Report

Scope: input preparation compatibility (`PRESERVE_EXPLICIT_H`), isolated 1gpk preparation runner,
real native scorer worker boundary, independent QA, and R7-1C search → scoring handoff.

Approval boundary respected: no CASF molecule loaded, no `NativeScorerV1` call, no minimization,
no docking, no production default activation, no commit/merge/push. Cumulative evaluator: **104**.

## 1. Deliverables

### Agent A — 1gpk preparation (explicit-H compatible) and runner

- `r7_1gpk_preparation.py` (contract `r7-sf1a-input-preparation/2.0.0`)
  - default `PRESERVE_EXPLICIT_H`: 37 atoms / 18 heavy / 19 H / C15H19N2O / formal charge +1,
    coordinates and atom order preserved, H→heavy-parent mapping, hydrogen-geometry checks,
    auto-rebuild never happens on geometry failure (fails closed).
  - opt-in `REBUILD_H_FROM_HEAVY` kept as a separate comparison policy.
  - REV7 proposal SHA precondition removed. Binding chain is now:
    frozen CASF SHA → REV7 candidate ID + mapping SHA → SF-1A preparation →
    prepared ligand/receptor SHA → SF-1B context → `DockingProposal` fingerprint → SF-1C scoring.
- `r7_1gpk_preparation_runner.py` (contracts `r7-sf1a-preparation-runner/1.0.0`,
  `r7-sf1a-execution-approval/1.0.0`): isolated 2-Mol tuple loader seam, Mol0 ligand role check,
  Mol1 pocket retained for diagnostics, per-candidate failure accounting, single-use claim,
  raw/prepared coordinate arrays and reload/SHA/atom-mapping verification; scorer calls blocked.
- Tests: **40 passed** (preparation 33 + runner 7); `ruff` clean.
- Docs: `R7-1GPK-PREPARATION-CONTRACT.md`, `R7-SF-1A-INPUT-PREPARATION-REQUEST.md` (REV2).
- Evidence: `r7-evidence/r7-1gpk-prep-w7/` (8 files).

### Agent B — native scorer worker boundary and accounting/provenance fixes

- New `external_real_scorer_worker.py` (contracts `r7-sf1-native-scorer-worker-request/1.0.0`,
  `r7-sf1-native-scorer-worker-response/1.0.0`): approved worker seam is exactly
  `betelgeuze_engine_v2.docking.external_real_scorer_worker:score_pose`; shared context
  reconstruction, scorer authority validation, terms/receipt/proposal identity checks.
- `external_real_scorer_adapter.py`: worker allowlist with exact module+attribute pin;
  mock/synthetic/fake/stub/test-double names and arbitrary seams rejected with
  `SCORER_WORKER_NOT_APPROVED`; strict worker-response verification.
- `external_real_scorer_entry.py`: RLIMIT_AS virtual address-space cap vs observed RSS separated
  (`SF1_MAX_ADDRESS_SPACE_BYTES`, `SF1_MAX_OBSERVED_RSS_BYTES`, `max_address_space_bytes`,
  `max_observed_rss_bytes`; legacy keys retained but not treated as peak-RSS evidence).
- Tests: **31 passed** in Wave 7 worker suite; all `tests/unit/test_r7_sf_*.py` **282 passed**;
  `ruff` clean.
- Docs: `R7-SF-1-NATIVE-WORKER.md` plus adapter/contract addenda.
- Evidence: `r7-evidence/r7-sf-wave7/` (11 files).

### Agent C — independent QA and supervisor accounting contract

- `scorer_resource_supervisor.py`: compatible `SUPERVISOR_CONTRACT=r7-wave6-scorer-resource-supervisor/1.0.0`,
  added `address_space_limit_bytes`, `memory_limit_kind=RLIMIT_AS`, `peak_rss_bytes`,
  `ADDRESS_SPACE_ACCOUNTING_CONTRACT=r7-wave7-rlimit-as-accounting/1.0.0`.
- Independent tests: **125 passed** (supervisor 24, explicit-H 12, tamper 12, worker 44,
  candidates 33); Wave 5/6 limits+mixing regressions **39 passed**; `ruff` clean.
- Audit tool `tools/r7/audit_wave7_input_worker.py`: **35/35 checks PASS**.
- Doc: `R7-INDEPENDENT-QA-WAVE7.md`; evidence: `r7-evidence/independent-review/wave7/` (26 files).
- Reported to MAIN (not edited by C): Wave 6 independent tests required seam fixture updates
  for the new approved worker seam; MAIN updated them with a `HISTORICAL_SOURCE_DRIFT` note
  (Wave 6 independent suite now **126 passed**).

### MAIN — search → scoring handoff, receptor policy, approval draft, integration

- `r7_search_scoring_handoff.py` (contract `r7-1c-search-scoring-handoff/1.0.0`):
  ORIGINAL_POSE/SUCCESSOR rules, denominator preservation, fail-closed identity binding.
- Docs: `R7-1C-SEARCH-SCORING-HANDOFF.md`, `R7-SEARCH-SCORING-COST-MODEL.md`,
  `R7-SF-1A-RECEPTOR-PREPARATION-POLICY.md` (fixed protonation/water/non-standard residue
  policy before any run), `R7-SF-1A-EXECUTION-APPROVAL-DRAFT.md` (HOLD draft only),
  `R7-SF-1-EXECUTION-BUDGET-W7-ERRATA.md` (supersedes peak-RSS wording; original frozen doc untouched).
- Tests: handoff 14 passed within total **47**.
- Evidence: `r7-evidence/r7-1c-search-handoff/` (12 files),
  `r7-evidence/r7-parallel-integration-w7/` (union log, verifier, integration JSON,
  evidence-policy audit JSON, manifest).

## 2. Verification (MAIN integration)

| Check | Result |
| --- | --- |
| `tests/unit/test_r7*.py` union | **1552 passed, 1 skipped** in 40.53 s (1 skip = pre-existing F10) |
| Wave 7 manifests | `r7-1gpk-prep-w7` 8/8, `r7-sf-wave7` 11/11, `independent-review/wave7` 26/26, `r7-1c-search-handoff` 12/12 — all PASS |
| Integration bundle manifest | `r7-evidence/r7-parallel-integration-w7/FILE-SHA.tsv` 4/4 PASS |
| `verify_wave7_integration.py` | ok=true, failures=[] (contracts, limits, union log, manifests) |
| `audit_r7_evidence_policy.py` (wave7 current dirs) | audit_ok=true |
| Archive policy | wave6-era bundles unchanged and reclassified `HISTORICAL_SOURCE_DRIFT` where source moved on; not re-pinned |

Contracts confirmed: preparation `2.0.0`; runner `1.0.0`; approval `1.0.0`;
worker request/response `1.0.0`; handoff `1.0.0`; supervisor `r7-wave6-…/1.0.0`;
address-space accounting `r7-wave7-rlimit-as-accounting/1.0.0`;
`SF1_MAX_ADDRESS_SPACE_BYTES = SF1_MAX_OBSERVED_RSS_BYTES = 4294967296`;
`SF1_MAX_CALL_WALL_SECONDS = 60.0`; `SF1_MAX_CALLS = 4`.

## 3. Decisions fixed in Wave 7

- SF-1A default policy is `PRESERVE_EXPLICIT_H` (37 atoms preserved); `REBUILD_H_FROM_HEAVY` is
  an explicit separate comparison, never automatic on failure.
- No backfill of non-existent REV7 proposal fields; binding order follows evidence chronology.
- Only the approved worker seam can execute a real scorer call; all mock/synthetic worker seams
  are rejected in production paths.
- RLIMIT_AS (address-space cap) and observed peak RSS are separate metrics and labels.
- Production defaults unchanged; all new gates are opt-in or dry-run/blocked.

## 4. Open issues / limits

1. Real native scorer call path and approval artifact issuance remain intentionally blocked.
2. SF-1 request documents keep target/candidate/population SHA and resource-budget placeholders
   until Agent A's real population and MAIN approval are issued.
3. Actual child-loaded native extension identity and rustc/build-flag labels cannot be proven
   without an approved real call; static pins only.
4. `betelgeuze_engine_v2.docking.__init__` transitively imports `scorer_v1` (no instantiation
   or call); recorded transparently in evidence.
5. Real OS fault paths (actual OOM kill, timeout at process level) are not exercised without
   actual calls; exercised only via deterministic fakes.
6. Wave 6 bundles that share modified sources are kept as historical evidence with drift noted.

## 5. Next approval items

1. **SF-1A** actual 1gpk input preparation for 4 candidates (0 evaluator): approve after
   `R7-SF-1A-EXECUTION-APPROVAL-DRAFT.md` is finalized.
2. **R7-1B REV7** actual 370-row coordinate correspondence run (approval request prepared).
3. **SF-1B** common context freeze (0 evaluator) — requires SF-1A outputs.
4. **SF-1C** actual scoring for 4 candidates (4 evaluator) — requires SF-1A/SF-1B.
5. R7-1C real search, docking/minimization, production activation, commit/merge/push: **HOLD**.

## 6. Evidence index

- `r7-evidence/r7-1gpk-prep-w7/` — Agent A manifest, pytest/ruff logs
- `r7-evidence/r7-sf-wave7/` — Agent B manifest, pytest/ruff logs, NOTES
- `r7-evidence/independent-review/wave7/` — Agent C manifest, audit JSON, pytest/ruff logs
- `r7-evidence/r7-1c-search-handoff/` — MAIN handoff verification
- `r7-evidence/r7-parallel-integration-w7/` — union log, verifier, integration JSON,
  evidence-policy audit JSON, manifest
