# Wave 18 Agent A — SF-1B → SF-1C product data contract

This directory is the read-only Wave 18 data-contract audit evidence for the
eight remaining blockers and one remaining gap from the frozen Wave 17 report.
It preserves the 15 findings and the 116-row provenance matrix, reclassifies
each open finding and row, and re-verifies only the source-converter facts that
are supported by the pinned SF-1A/SF-1B inputs.

## Result summary

- Remaining before Wave 18: **8 blockers + 1 gap**.
- Remaining after Wave 18: **8 blockers + 1 gap** (no new closure is justified).
- Primary classifications of the nine open findings:
  - `AUTHORITY_REQUIRED`: 5 (`CTX-SCHEMA-001`, `CANDIDATE-INGESTION-001`,
    `SCORER-IDENTITY-001`, `WORKER-REQUEST-001`, `PRODUCT-INTEGRATION-001`)
  - `RUNTIME_REQUIRED`: 3 (`PROPOSAL-IDENTITY-001`, `LIGAND-TOPOLOGY-001`,
    `CANDIDATE-POSE-001`)
  - `SCIENTIFIC_REQUIRED`: 1 (`LIGAND-CHARGE-001`)
  - `SOURCE_CONVERTER_VERIFIED`: **0 new open-finding closures**
- Rows: 58 `SOURCE_CONVERTER_VERIFIED`, 33 `RUNTIME_REQUIRED`, 21
  `AUTHORITY_REQUIRED`, and 4 `SCIENTIFIC_REQUIRED`. Row 114 (the stored SF1B
  worker dry-run receipt) is `AUTHORITY_REQUIRED` and carries the flag
  `wave18_row_stored_evidence_only=true`; it is not a fifth class and is not a
  product closure.
- Wave 14's five resolutions and Wave 17's `LIGAND-REFERENCE-001`
  source-converter closure are preserved unchanged. No Wave 18 finding is
  closed.

## Files

- `audit-report.json` — machine-readable audit report (findings, rows,
  classification, source checks, hashes, baseline and immutability checks).
- `provenance-matrix.tsv` — 116 rows with Wave 18 class/treatment and evidence
  references.
- `finding-status.tsv` — 15 findings with Wave 18 status, primary class,
  required classes and closure flags.
- `request-blocker-status.tsv` — 16 request-level rows carried forward with
  Wave 18 classification fields.
- `no-execution-statement.md` — scope and no-execution statement.
- `test-log.txt` — test commands and captured results.
- `FILE-SHA.tsv` — SHA-256 manifest for every file in this directory except
  `FILE-SHA.tsv` itself.

## Reproduction

```bash
python3 tools/r7/audit_sf1b_sf1c_data_contract_wave18.py
python3 -m pytest -q tests/unit/test_r7_wave18_data_contract.py
```

The audit is read-only unless `--write-evidence` is explicitly supplied. It
does not import RDKit, run the scorer, run a worker, run a native extension,
run CASF, run docking, or call a real evaluator. All values persisted here are
hashes, schema/contract strings, counts, field names or validation booleans.
No full product or authority object shape is written to this directory; the
report is self-scanned for the frozen Wave 16 signatures.

## Constraints and inputs

- Wave 18 baseline: `r7-evidence/r7-wave18-baseline/FILE-SHA.tsv` (503 entries,
  SHA-256 `8cda0e599099ec907c472508cae301c64d71a1cab640b5694776841cd7910600`).
- Wave 17 report: `r7-evidence/r7-wave17-agent-a-data-contract/audit-report.json`
  (frozen; never modified by this wave).
- Pinned SF-1A run: `r7-evidence/r7-sf1a-1gpk-001/sf1a-run`.
- Pinned SF-1B reentry: `r7-evidence/r7-sf1b-1gpk-001/reentry.json`.
- Only new Wave 18 files were created. Wave 14-17 evidence, baselines, shared
  product modules, B/MAIN-owned files and existing tests were not modified.
