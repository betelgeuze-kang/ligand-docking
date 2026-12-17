# Wave 15 Agent A — SF-1B → SF-1C Data Contract

- Agent: Wave 15 Agent A (Data Contract)
- Contract: `r7-sf1c-data-contract-wave15/1.0.0`
- Scope: conservative field-by-field contract audit; synthetic checks only
- Status: **no findings closed, no real execution, SF-1C not authorized**

## Result

Wave 14 left 9 blockers and 1 gap. Wave 15 adds a 116-row provenance matrix
and 13 synthetic checks; **0** findings are resolved. The remaining set is
unchanged: 10 findings (9 blockers + `PRODUCT-INTEGRATION-001` gap). Wave 14's
5 resolved findings remain resolved and are preserved unchanged.

Matrix row status counts:

| Status | Rows |
| --- | ---: |
| `synthetic verified` | 43 |
| `source-implemented but not materialized` | 49 |
| `requires caller or scientific authority` | 23 |
| `unresolved` | 1 |
| **Total** | **116** |

All 116 rows have `product_value_materialized=false` and
`scientifically_validated=false`. Every row carries an explicit
`must_not_invent` list and closure gate.

## Deliverables

- `README.md` — this file
- `audit-report.json` — full machine-readable report, checks, matrix, hashes
- `provenance-matrix.tsv` — 116-row field-by-field matrix
- `docs/r7/R7-SF1C-DATA-CONTRACT-WAVE15.md` — narrative contract document
- `tools/r7/audit_sf1b_sf1c_data_contract_wave15.py` — read-only audit tool
- `tests/unit/test_r7_wave15_data_contract.py` — 15 contract tests

`FILE-SHA.tsv` lists SHA-256 hashes of the delivered files (it excludes
itself).

## Commands and results

```bash
python3 tools/r7/audit_sf1b_sf1c_data_contract_wave15.py
# rows=116 checks=13/13 resolved_in_wave15=0 remaining=10

python3 -m pytest -q tests/unit/test_r7_wave15_data_contract.py
# 15 passed

python3 -m pytest -q tests/unit/test_r7_sf1b_sf1c_product_bridge.py
# 3 passed
```

No real scoring, SP-1C execution, docking, CASF, native-extension execution,
molecular computation, network operation, or worker invocation was run.

## Wave 14 immutability

The Wave 14 evidence directory was verified unchanged:

| File | SHA-256 |
| --- | --- |
| `README.md` | `f16886db996b386063e971dc64b44d10eca676fddf3ce7d2ca0ce16134d5689e` |
| `audit-report.json` | `50c8043bf8f7fb1a1274c5092e2f7e0d9da5d4d8dc529d724a33f41702209f9d` |
| `FILE-SHA.tsv` | `8807dcb2ed809e50b4dfb270be330073b926c95a57248f26c2b51dc4014cadbc` |

The regenerated Wave 14 report still has the same classification summary and
remaining-gap definitions. During Wave 15, unrelated files
`external_real_scorer_entry.py` and `external_scoring_runner.py` changed in
other lanes; those drifts are recorded in `audit-report.json` under
`wave14_report_regeneration.changed_source_files_vs_wave14`. Core data-contract
source hashes checked by the tool are unchanged.

## Current shared source and test pins

The Wave 15 report records hashes for the current execution-control sources and
Wave 15 test files, in addition to the data-contract sources. These are
observation pins only; they neither approve nor re-baseline the execution-control
changes or authorize SF-1C.

| File | SHA-256 |
| --- | --- |
| `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` | `dfa8661956ddde6b59a278e484216f6cdbbfe744fc3d54946efe0f5f1000ad3a` |
| `betelgeuze_engine_v2/docking/external_scoring_runner.py` | `49f48bfea6ef176a868290aa546a0820fba9d7b20f36d5f21aabadc5016517a0` |
| `betelgeuze_engine_v2/docking/external_real_scorer_adapter.py` | `9c9fa62cd0dcae113a3a4ef7c4fff717c2943ef7072ba1d82d1013d94dfb98e9` |
| `tests/unit/test_r7_wave15_execution_controls.py` | `a48070ec0e29a6325b65fff9f0184cff0c702f5303afb61d94015b1f377165cd` |
| `tests/unit/test_r7_wave15_independent_qa.py` | `9a5faaf54149b717a5852798d82dc0fca0439cd3d6c9a6476430e1dc827e5a55` |
| `tests/unit/test_r7_wave15_data_contract.py` | `dc3102a7fed4311fd5c0cc24688547c60914e706213744480d8de56f8d0a57de` |

The Wave 15 contract test verifies that the committed report equals a fresh
report generation and that every recorded source hash matches the file on disk.
Updating a pinned file requires regenerating the report and this manifest; the
Wave 14 evidence is never rewritten.

## Key evidence boundaries

- Stored SF1B re-entry SHA-256:
  `ea5ffcbbfd80d858d0208006751f871911210dbd38e0953ca70d12ff11aec70d`.
- The re-entry contains no product top-level keys/objects. Its dry-run receipt
  has 6 keys, `evaluator_calls=0`, `scorer_called=false`; it is not a product
  worker request.
- The product worker request contract current in source is
  `r7-sf1-native-scorer-worker-request/1.0.0`; the stored SF1B dry-run contract
  is `r7-sf1b-worker-serialization-dry-run/1.0.0`.
- The bridge requires caller-supplied authority, scorer pin/config/backend
  receipt/options, target and pocket. It never synthesizes them.
- Real pocket geometry, scorer/native identity, Gasteiger partial charges, and
  product integration are not materialized or scientifically validated.

## Residual risks / items for MAIN

1. All 9 blockers + 1 integration gap remain open; no product object or body
   is stored.
2. A real execution/authorization lane is required for scorer pin, native
   identity, pocket, charge model/partial charges, and product integration.
3. Scientific limits remain: Gasteiger is a heuristic; no charge model or
   scientific validation is established.
4. Documentation discrepancy reported, not edited:
   `docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md` lines 13 and 67 say
   "46-character" for the SF1B proposal identity, while source and stored
   evidence use 64-hex SHA-256. Minimal proposed change: correct those two
   documentation lines only. No shared product source change is required.

## No-real-execution statement

Wave 15 Agent A performed no real scoring, no SP-1C execution, no docking, no
CASF evaluation, no native-extension or molecular computation, no
contribution-interface network operation, and no worker invocation. No real
product bridge object was built. This work does not approve SF-1C; SF-1B
approval status remains HOLD.
