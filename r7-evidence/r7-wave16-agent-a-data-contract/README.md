# Wave 16 Agent A — SF-1B → SF-1C data contract

Read-only audit of the SF-1B → SF-1C product data contract for Wave 16. No source
improvement, real scoring, CASF, docking, native execution, or molecular
computation is claimed or performed.

## Result

| Item | Before Wave 16 | After Wave 16 | Change |
| --- | ---: | ---: | ---: |
| Findings recorded | 15 | 15 | 0 |
| Resolved (preserved from Wave 14) | 5 | 5 | 0 |
| Remaining blockers | 9 | 9 | 0 |
| Remaining gaps | 1 | 1 | 0 |
| Product values materialized | 0 | 0 | 0 |
| Scientifically validated rows | 0 | 0 | 0 |
| Provenance matrix rows | 116 | 116 | 0 |
| Request-level blocker rows | 16 | 16 | 0 |

**Wave 16 closes zero findings and partially closes zero findings.** The five
Wave 14 resolutions (CONTRACT-CONFLICT-001, PRODUCT-WORKER-BUG-001,
DOC-CONTRACT-001, RECEPTOR-DIGEST-001, CANDIDATE-SCOPE-001) are preserved with
their original evidence. The 9 blockers and 1 gap (PRODUCT-INTEGRATION-001)
remaining are unchanged. All ten remaining items require either
caller/scientific authority or an authorized SF1C run that stores real product
objects; none can be closed by source-only work or synthetic tests. See
`audit-report.json` → `findings`, `request_blockers`, and `provenance_matrix` for
the per-field record.

## Evidence files

- `audit-report.json` — machine-readable audit report: classification, all 15
  findings with input source / required field / identity transformation /
  missing-or-unverified items / closure gate, 16 request-blocker rows, 116-row
  provenance matrix, hashes, integrity checks, drift, authority scan, bridge
  source audit, and 9 residual risks.
- `provenance-matrix.tsv` — 116 rows, one per product field/object provenance
  item. Columns include `input_source`, `required_field`,
  `identity_transformation`, `missing_or_unverified`, `closure_gate`,
  `wave15_verification_status`, `product_value_materialized`,
  `scientifically_validated`, `wave16_status`, and `wave16_evidence`.
- `finding-status.tsv` — 15-row finding status table.
- `request-blocker-status.tsv` — 16-row request-blocker table (6 request-only
  rows, 9 data-contract blockers, and the shared PRODUCT-INTEGRATION-001 gap;
  7 rows are request-level including the shared gap).
- `no-execution-statement.md` — explicit no-execution scope.
- `verification-report.json` — concise machine-readable verification summary
  (classification counts, synthetic checks, immutability, declared drift, test
  plan, and artifact hashes).
- `test-log.txt` — final test run log (Agent A tests plus targeted existing
  data-contract tests; 42 passed).
- `FILE-SHA.tsv` — SHA-256 manifest for the Wave 16 tool, doc, test, and evidence
  files (excluding itself). It includes current Wave 15-pinned source hashes
  through the report; see `audit-report.json` → `source_hashes`.

## Integrity and declared drift

- Wave 14 evidence files match their recorded SHA-256 digests
  (README `f16886db…`, report `50c8043b…`, FILE-SHA `8807dcb2…`).
- Wave 15 evidence files and the 6-entry Wave 15 `FILE-SHA.tsv`
  (`3803d2a2…`) are unchanged; the committed Wave 15 report
  (`7bc10a91…`) was not rewritten.
- Wave 16 baseline manifest is unchanged:
  `cd90d7d751acd319b1f8296e6aa03c6378c0bf9c73661edab673fedb8768b7e6`
  (490 entries).
- Exactly four Wave 15-pinned paths drifted in Wave 16, as declared by MAIN:
  `external_real_scorer_entry.py` (MAIN), `external_scoring_runner.py`
  (Agent B), `tests/unit/test_r7_wave15_data_contract.py` (MAIN), and
  `tests/unit/test_r7_wave15_execution_controls.py` (MAIN). Old and current
  hashes are recorded in `audit-report.json` → `source_drift`. Additional drift
  is zero; the nine key contract sources (bridge, context, pose adapter, worker
  inputs/worker, proposals, prepared context/run, amendment doc) are unchanged.
- Wave 15 report regeneration in memory preserves its classification, findings
  summary, and provenance matrix. Its source-hash map differs only on the four
  declared paths.

## Stored input facts (read-only recheck)

- SF-1A: 4 candidates (`1gpk_159/182/194/231`), each 37 atoms / 39 bonds
  (18 heavy, 19 H), formal charges only (`formal-charge/1.0.0`,
  `r7-sf1a-formal-charge-only/1.0.0`). No partial-charge or Gasteiger values.
- SF-1B: `reentry.json` context has 14 SF-1B keys and zero product-context keys;
  `worker_dry_run` is a serialization receipt with no request body
  (`evaluator_calls=0`, `scorer_called=false`).
- `receptor_reference.json` contains `pocket_atom_indices` and
  `pocket_definition_sha256` only; it has no pocket geometry (center/radius) or
  authority/implementation pin. No product `ExternalReferenceBinding` is stored.
- No stored product object or scorer/authority document matches the scanned
  signatures; scan covered the non-Wave-16 `r7-evidence` JSON files
  (210 files, 0 hits, 0 parse errors).

## Authority blockers that cannot close now

The open findings that require caller or scientific authority are:
`CTX-SCHEMA-001` (context requires caller scorer authority),
`LIGAND-CHARGE-001` (Gasteiger charge model is not scientifically validated and
no partial charges are stored), `CANDIDATE-INGESTION-001` (prepared inputs need
scorer binding), `SCORER-IDENTITY-001` (no scorer identity/config/backend/
authority receipt exists), `WORKER-REQUEST-001` (no product worker request
body), and `PRODUCT-INTEGRATION-001` (requires authorized SF1C execution and
stored product outputs). All ten remaining findings also require real stored
product materialization; a synthetic test is never closure evidence.

## Reproduction

From the Wave 16 worktree root:

```bash
python3 tools/r7/audit_sf1b_sf1c_data_contract_wave16.py --summary
python3 tools/r7/audit_sf1b_sf1c_data_contract_wave16.py --write-evidence --summary
pytest -q tests/unit/test_r7_wave16_data_contract.py tests/unit/test_r7_wave15_data_contract.py tests/unit/test_r7_sf1b_sf1c_data_contract.py
```

The audit tool is read-only unless `--write-evidence` is passed; it imports no
scorer/native stack and never invokes scoring or molecular computation. Agent A
did not edit Wave 14/15 evidence, the shared product modules, the Wave 15 test,
the fixtures, or the Wave 16 baseline manifest. Source changes that would be
needed to materialize real products are reported to MAIN in
`audit-report.json` → `reported_to_main`, not implemented here.
