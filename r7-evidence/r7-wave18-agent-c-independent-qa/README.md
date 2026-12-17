# Wave 18 Agent C — Independent QA (production factory policy + P1 fixture audit)

## Purpose and ownership

Independent, read-only QA for the Wave 18 findings in the SF-1C production
approval boundary. Agent C owned only:

- `tests/unit/test_r7_wave18_independent_qa.py` (new synthetic test file)
- `r7-evidence/r7-wave18-agent-c-independent-qa/**` (this evidence package)

Agent C did **not** edit product source, shared fixtures, Wave 14–17 tests or
evidence, the Wave 18 baseline, or any Agent A/B/MAIN artifact. The final
source/test pin updates and Wave16/17 control migrations were performed by
MAIN, as recorded in `source-snapshot.tsv` and `test-run.log`. See
`no-execution-statement.md` for the synthetic-only declaration.

Baseline read before work:
`r7-evidence/r7-wave18-baseline/FILE-SHA.tsv`
sha256 `8cda0e599099ec907c472508cae301c64d71a1cab640b5694776841cd7910600`
(unchanged; not re-pinned).

## Final implementation-ready snapshot

The implementation-ready signal was received with the shared source/controls
frozen for Wave 18. Final shared-source hashes:

- `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`
  `85eca59c04c7b130c2dd4d925d572f8c7fedb455df86067734be863d7ec34e9d`
- `betelgeuze_engine_v2/docking/external_scoring_runner.py`
  `ed3e6bfa0a8fbb1471e5d50b619231f2bcbe218a1150a50be8ccecca27435e1f`
- `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py`
  `9c9fa62cd0dcae113a3a4ef7c4fff717c2943ef7072ba1d82d1013d94dfb98e9`
- `tests/unit/conftest.py`
  `d8e35ac2591db97db69ab00a6c23ae5edc608ba245f16ba93b92f5ff2feff8b7`
  (legacy four-file autouse scope unchanged)

The baseline entry was `1fdc4613...`. The entry changed at 2026-12-16
10:37:58 to `08ad4b06...` (before Agent C's first run), and then at 10:45:47
to the final frozen `85eca59c...`. The initial-run snapshot therefore
described a moving source; the final rerun used the final frozen source above.
This timing caveat is recorded in `source-snapshot.tsv` and
`initial-run-history.log`; no shared file was edited by Agent C to produce it.

## Final test result

Recorded 2026-12-16T11:24+09:00 on worktree HEAD
`b1ed53c56fc07d6239695eb5b3e4c942a3f07d07` (see `test-run.log`):

- Agent C suite:
  `python3 -m pytest -q tests/unit/test_r7_wave18_independent_qa.py`
  -> **11 passed**.
- Final combined controls run (21 files requested by lead):
  **278 passed in 12.87s**, 0 failed/skipped/xfailed. The exact command,
  per-file counts, and hashes are in `test-run.log`.
- It covers Agent C AA, Wave18 ledger/lifecycle, Wave16/17 ledger controls,
  Wave15 data/execution/independent QA, Wave15 main-integration/request
  revalidation, Wave16/17/18 data contracts, Wave16/17/18 independent QA,
  Wave17 request dependencies, Wave18 request lifecycle, Wave6 provenance,
  and the four legacy Wave 5–7 files.

The initial combined snapshot (kept for history in `test-run.log`) was
**13 failed, 254 passed**: 12 Wave16/17 production-seam positive controls
rejected with `APPROVAL_PRODUCTION_BINDING_STORE_REQUIRED`, plus the Wave15
data-contract committed pin. MAIN resolved them before the final run: the 12
controls were migrated to production-classified ledgers and the Wave15
declared entry pin was updated to the final source. MAIN also fixed the
Wave6 provenance tests (observed separately with a local production-ledger
fixture). The four-file legacy conftest scope was not widened. No initial
counterexample remains failing.

## Independent test suite

File: `tests/unit/test_r7_wave18_independent_qa.py` — **11 tests**, all
synthetic, no skip/xfail.

- **P0-1 production-factory policy (6 tests):**
  - the actual product factory (`build_production_scorer_factory`, carrying
    `is_production_seam=True`) with a synthetic store is rejected before
    product factory call, loader, supervisor, ledger/claims, monitor, and
    native counter side effects;
  - a bare `is_production_seam=True` marker without the product-factory
    constructor or explicit test-double markers is **not** an exemption;
  - an explicit synthetic test-double harness (with
    `is_test_double_seam`/`is_test_double_factory`) remains allowed with a
    synthetic store;
  - the product factory path is accepted with a production-classified store
    and production-bound approval; the sentinel loader is reached and the
    resource monitor starts;
  - `Sf1ExecutionApproval.create`, `verify_execution_approval`, and direct
    `PersistentScoringCallLedger.claim_approval(..., require_production_binding_store=True)`
    consistently reject a synthetic store before ledger/claim writes;
  - the same create/verify/claim path accepts a production store and
    production binding identity.
- **P1 fixture-scope audit (5 tests):**
  - `tests/unit/conftest.py` autouse scope is exactly the historical four
    Wave 5–7 files;
  - the fixture hook is a no-op for Wave 15/16/17/18 production-boundary
    files (no `tmp_path` request, no temp or registry environment change);
  - legacy files still receive the temp-boundary and binding-registry
    redirect;
  - no other `tests/**/conftest.py` changes `tempfile.gettempdir` or
    `BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY`;
  - the unit conftest has exactly one guarded autouse fixture.
  Details: `fixture-scope-audit.md`.

Test-side isolation: an autouse fixture points the binding registry,
`XDG_STATE_HOME`, and `HOME` into each test's `tmp_path`; tests that need a
production-classified ledger use a production-classified synthetic directory
under `tmp_path`. No ambient `/tmp` registry, real production ledger, or
real scorer is touched.

## Agent A closure verification

Agent A final evidence:

- manifest `r7-evidence/r7-wave18-agent-a-data-contract/FILE-SHA.tsv`
  sha256 `703b7a036d6caf7c83bfe3f39b0bcb0e6e8c0ef021a563bf9ac68b97c2405608`
- report `r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json`
  sha256 `28a0a1b12c49128d724a6b6c466749ca6fddb8dc68919576d0bd108eba92a1c6`

Independent verification, written without importing Agent A's tool:

- `verify_agent_a_closure_wave18.py`: **36/36 checks pass**. Manifest entries
  current; baseline and five declared drift paths match; report/finding-status
  and request-blocker rows match; 15 findings remain **9 open = 8 blockers +
  1 gap**, 6 closed, with no new closure; `LIGAND-REFERENCE-001` remains
  `RESOLVED_WAVE17_SOURCE_CONVERTER_PRESERVED`; matrix 116 rows with classes
  **58 SOURCE_CONVERTER_VERIFIED / 33 RUNTIME_REQUIRED / 21 AUTHORITY_REQUIRED
  / 4 SCIENTIFIC_REQUIRED**, no product-value or scientific-validation true,
  no Wave17 historical row invented/re-pinned. Independent raw-file
  reconstruction of source-converter topology/context facts matches A's
  report. Report self-scan 277 nodes, hits `[]`; no full product/authority
  object shapes. The Wave16 frozen scanner test is clean.
- `verify_reference_binding_wave18.py`: confirmed Agent A's copied
  reference-binding facts and Wave17 stored facts against pinned SF1A/SF1B
  evidence without RDKit or molecular execution. All stored/report checks
  are true; ligand `7711b1fc...`, residue `fcf8bf42...`, mapping `5ccb0142...`,
  frame `r7-sf1c-frame-v1-74ea9e778b518b9c7c1782544c9802ad`, fingerprint
  `cde54602...`.

These checks confirm A's remaining 8 blockers + 1 gap and its Wave17
source-converter closure; they do **not** claim any product value or runtime
authority.

## Historical drift classification (Wave 15/16/17)

`wave15_17_historical_drift_analyzer.py` read the frozen historical manifests
without re-pinning or editing them. Results are in
`wave15-17-historical-drift.json` / `.tsv`,
`wave15-17-evidence-preservation.tsv`, and
`wave15-17-historical-drift-summary.md`:

- **18** manifests, **1581** entries; **88/88** historical evidence entries
  preserved; **0** missing/modified evidence.
- **1454** non-evidence current-source matches; **39** historical drift
  entries across **15** unique current-vs-historical paths; **0** missing.
- Three pre-existing files in historical directories are unlisted by their
  historical manifest (Wave15 baseline README/regression log and a Wave17 C
  reproduction manifest); they were not created or modified by Agent C.
- Per wave: Wave15 21/21 evidence preserved, 18 drift entries; Wave16 23/23,
  13 drift entries; Wave17 44/44, 8 drift entries.

## Limits

- No real scorer, native extension, CASF input, docking, or molecular
  computation was executed by Agent C.
- The Wave 18 baseline and Wave 14–17 evidence were not modified or re-pinned.
- The historical Wave15/16/17 drift report is observation of changed current
  source/tests, not authorization to alter their manifests.

## Evidence inventory

- `README.md` — this report.
- `test-run.log` — initial and final authoritative commands, hashes, exact
  278-passed per-file counts, and initial counterexample history.
- `initial-run-history.log` — harness-development runs and first combined
  regression snapshot.
- `defect-to-test.tsv` — Wave18 requirement-to-test map with final results.
- `fixture-scope-audit.md` — P1 audit evidence.
- `source-snapshot.tsv` — baseline vs initial and final source hashes.
- `no-execution-statement.md` — synthetic-only declaration.
- `verify_agent_a_closure_wave18.py` / `agent-a-closure-verification.json` —
  independent Agent A closure verification.
- `verify_reference_binding_wave18.py` /
  `agent-a-reference-independent-check.json` — independent reference-binding
  value check.
- `wave15_17_historical_drift_analyzer.py` /
  `wave15-17-historical-drift.json` / `.tsv` /
  `wave15-17-evidence-preservation.tsv` /
  `wave15-17-historical-drift-summary.md` — Wave15/16/17 historical drift
  classification without re-pinning.
- `FILE-SHA.tsv` — final tab-separated manifest (excludes itself), regenerated
  after the final rerun.
