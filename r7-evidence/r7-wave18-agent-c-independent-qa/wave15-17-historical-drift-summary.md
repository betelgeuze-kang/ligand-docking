# Wave 15/16/17 historical drift classification (Wave 18 Agent C)

This is a read-only classification of the Wave 15, Wave 16 and Wave 17
`FILE-SHA.tsv` recordings against the final Wave 18 worktree. Historical
manifests are frozen recording-time pins. **No historical manifest, evidence
file, or recorded hash was edited or re-pinned.** The machine-readable records
are in `wave15-17-historical-drift.json` / `.tsv` and
`wave15-17-evidence-preservation.tsv`; the analyzer is
`wave15_17_historical_drift_analyzer.py`.

## Totals

- Manifest files inspected: **18** (Wave15/16/17 agents, MAIN, baselines, and
  the related request revalidation/dependency evidence).
- Manifest entries: **1581**.
- Historical evidence entries: **88**, all **88** `EVIDENCE_PRESERVED`; zero
  modified or missing.
- Non-evidence entries: **1493** — **1454** `CURRENT_SOURCE_MATCH`, **39**
  `HISTORICAL_SOURCE_DRIFT`, zero `MISSING`.
- Unique drifted historical source/test/tool/doc paths: **15**.
- Historical evidence files modified or removed after recording: **0**.

| Wave | Manifests | Evidence entries | Evidence preserved | Current source matches | Historical drift entries |
| --- | ---: | ---: | ---: | ---: | ---: |
| Wave 15 | 6 | 21 | 21 | 477 | 18 |
| Wave 16 | 6 | 23 | 23 | 483 | 13 |
| Wave 17 | 6 | 44 | 44 | 494 | 8 |
| **Total** | **18** | **88** | **88** | **1454** | **39** |

## Unique historically drifted paths

These paths differ from at least one historical manifest recording. This is
historical observation only; the old manifests still record their original
hashes and are not changed.

- `betelgeuze_engine_v2/docking/external_real_scorer_entry.py`
- `betelgeuze_engine_v2/docking/external_scoring_runner.py`
- `tests/unit/r7_sf_wave5_fixtures.py`
- `tests/unit/test_r7_independent_wave5_approval.py`
- `tests/unit/test_r7_independent_wave6_contract.py`
- `tests/unit/test_r7_independent_wave6_integration.py`
- `tests/unit/test_r7_sf1b_sf1c_data_contract.py`
- `tests/unit/test_r7_sf_wave4_ledger.py`
- `tests/unit/test_r7_sf_wave5_entry.py`
- `tests/unit/test_r7_sf_wave6_provenance.py`
- `tests/unit/test_r7_sf_wave7_worker.py`
- `tests/unit/test_r7_wave15_data_contract.py`
- `tests/unit/test_r7_wave15_execution_controls.py`
- `tests/unit/test_r7_wave16_independent_qa.py`
- `tests/unit/test_r7_wave17_independent_qa.py`

## Recording-preserved observation

Three files are present in historical evidence directories but not listed in
their historical manifest (pre-existing unlisted files, not created or
modified by Agent C during Wave 18):

- `r7-evidence/r7-wave15-baseline/README.md`
- `r7-evidence/r7-wave15-baseline/regression-main-first.log`
- `r7-evidence/r7-wave17-agent-c-independent-qa/wave15-request-revalidation-reproduction/FILE-SHA.tsv`

All files that are listed in historical manifests are preserved as recorded
unless they are non-evidence product/test/tool/doc paths, which are classified
above as current-match or historical-drift. No historical evidence entry is
missing or modified.
