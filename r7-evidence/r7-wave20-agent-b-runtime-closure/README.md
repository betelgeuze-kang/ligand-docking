# Wave 20 Agent B — runtime-closure contract evidence

Status: **IMPLEMENTED_STATIC_CONTRACT_SYNTHETIC_VALIDATED**.

## Scope

Agent B implemented the Wave 20 P0-2 runtime-closure contract as a read-only,
side-effect-free validator. It preserves the frozen Wave 19 runtime-blocked
report and requires a separate Wave 20 verification report plus closure mapping
to close all 9 historical open items. It does not execute a scorer, native
extension, worker, bridge, CASF, docking, molecular computation, or evaluator
path, and it did not create any default real follow-up evidence.

Owned files (only these were created/edited):

- `tools/r7/sf1c_wave20_runtime_closure_contract.py`
- `tests/unit/test_r7_wave20_runtime_closure_contract.py`
- `r7-evidence/r7-wave20-agent-b-runtime-closure/**`

Wave 19 evidence, Wave 14–19 evidence, existing source, existing tests, and
baselines were not modified. The default real follow-up paths
`r7-evidence/r7-sf1c-wave20-runtime-closure/runtime-verification.json`,
`r7-evidence/r7-sf1c-wave20-runtime-closure/closure-mapping.json`, and their
directory were intentionally not created.

## Result summary

- `tests/unit/test_r7_wave20_runtime_closure_contract.py`: **42 passed**, 0
  failed, 0 skipped (see `test-run.log`).
- Frozen Wave 19 readiness report:
  `sha256=c64465bf47d6f5d641153ab4fdd065adbb7f8b961e99ba48575ea5d8c1ef9de4`,
  validation `ok=true`, `status=HISTORICAL_RUNTIME_BLOCKED_STATE_PRESERVED`,
  21 rows, evaluator cumulative calls 104, exact 9-item inventory
  (4 unconfirmed + 5 blocking).
- Wave 20 baseline manifest: 511/511 entries match (0 mismatches), manifest
  SHA-256
  `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`.
- Real repository default follow-up result: `met=false`,
  `status=MISSING_RUNTIME_CLOSURE_EVIDENCE`, `hash_verified=false`,
  `semantic_verified=false`, all 9 historical items unclosed, no exception.
- Synthetic fixture (temporary directory only): `met=true`,
  `status=RUNTIME_CLOSURE_VERIFIED`, `hash_verified=true`,
  `semantic_verified=true`, all 9 items closed, no errors. This is synthetic
  contract validation only, not real runtime closure evidence.

## Contract summary for MAIN integration

Exact API and schema details are in `runtime-closure-contract.md`.

- `verify_runtime_closure(evidence_root, *, readiness_path=None,
  verification_path=None, mapping_path=None, expected_scope, expected_binding,
  now_utc=None)` is the MAIN entry point.
- Scope constants: `REAL_EVIDENCE_SCOPE = "REAL_EXTERNAL_EVIDENCE_ONLY"` and
  `SYNTHETIC_EVIDENCE_SCOPE = "SYNTHETIC_TEST_FIXTURE"`. Origin values are
  `"REAL_EXTERNAL"` for real scope and `"SYNTHETIC_TEST_FIXTURE"` for synthetic
  scope. Synthetic evidence never satisfies `expected_scope=REAL_EVIDENCE_SCOPE`.
- `expected_binding` must contain `target_id`, ordered `candidate_ids`, and
  `input_identity`; every verification item and receipt `target_binding` is
  compared by exact canonical equality.
- Result keys: `met`, `status`, `historical_readiness_sha256`, `hash_verified`,
  `semantic_verified`, `items`, `missing_items`, `errors`, `checks`,
  `closed_item_ids`, `unclosed_item_ids`.
- Missing follow-up files return `met=false`/`status=MISSING_RUNTIME_CLOSURE_EVIDENCE`
  without raising, with `errors=[]`, all 9 items unclosed, and all 9
  `missing_items` entries.
- `hash_verified` and `semantic_verified` are tracked separately. A receipt
  byte hash mismatch fails hash verification without making otherwise-valid
  receipt semantics false; a matching resealed hash with an invalid receipt
  fails semantics without making hash verification false.

## Evidence files

- `runtime-closure-contract.md` — normative schema/contract documentation
- `validation-report.json` — real-repository blocked result, synthetic
  positive validation, baseline/historical hashes, test summary
- `test-run.log` — exact targeted pytest run output
- `no-execution-statement.md` — execution boundary statement
- `FILE-SHA.tsv` — tab-separated manifest (header plus data rows) covering the
  tool, tests, and evidence files listed here (manifest excludes itself)

## Reproduction

```bash
python3 -m pytest -q tests/unit/test_r7_wave20_runtime_closure_contract.py
python3 -c 'import sys; sys.path.insert(0, "tools/r7"); import sf1c_wave20_runtime_closure_contract as c; print(c.verify_historical_runtime_readiness("."))'
```

No Wave 20 real follow-up artifact was generated; a real closure remains
blocked pending approved external evidence and MAIN integration. Independent QA
and Wave 20 lifecycle integration remain separate workstreams.
