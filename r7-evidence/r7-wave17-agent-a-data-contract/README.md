# R7 Wave17 Agent A — SF-1B→SF-1C Data Contract

Wave17 classifies all 116 Wave16 provenance rows into A/B/C/D, records the classification, and materializes only deterministic source conversions from pinned stored evidence.

## Result
- Rows: A=1, B=58, C=33, D=24 (116 total).
- Findings: 15 total; Wave14 resolutions preserved; `LIGAND-REFERENCE-001` closed at source-converter scope.
- Remaining after Wave17: **8 blockers + 1 gap** (was 9 blockers + 1 gap).
- No product execution or molecular calculation was run.

## Files
- `tools/r7/audit_sf1b_sf1c_data_contract_wave17.py` — read-only audit/converter tool.
- `docs/r7/R7-SF1C-DATA-CONTRACT-WAVE17.md` — contract report.
- `tests/unit/test_r7_wave17_data_contract.py` — synthetic tests.
- `audit-report.json` — machine-readable report (116 rows + per-finding status).
- `provenance-matrix.tsv` — 116-row Wave17 provenance matrix.
- `finding-status.tsv`, `request-blocker-status.tsv` — status extracts.
- No full product/authority object shapes are persisted. The JSON report stores only hashes, fingerprints, schema-id strings, counts, booleans, field lists, and validation facts. Conversion remains in tool memory and synthetic tests.
- `no-execution-statement.md`, `test-log.txt`, `FILE-SHA.tsv`.

Compatibility: Wave16 frozen tests pass 17/17; Wave17 tests 9/9.

Baseline: `r7-evidence/r7-wave17-baseline/FILE-SHA.tsv` (495 files, `2f7dfb6f...`).
Current baseline drift recomputed at report generation: 4 files (`external_real_scorer_entry.py`, `external_scoring_runner.py`, `test_r7_wave15_data_contract.py`, `test_r7_wave15_execution_controls.py`). The four legacy Wave5–7 test files are byte-identical to baseline again. `tests/unit/conftest.py` is a new shared test file outside the baseline. Agent A edited none of these shared files.
