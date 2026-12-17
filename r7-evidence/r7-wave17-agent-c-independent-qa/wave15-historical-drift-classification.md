# Wave 15 historical drift classification and reproduction (Wave 17 Agent C)

## Scope and read-only discipline

The six Wave 15 `FILE-SHA.tsv` manifests were read as frozen historical
evidence pins: the five work-product manifests (Agent A, Agent B, Agent C,
MAIN integration, and request revalidation) plus the Wave 15 baseline manifest.
No Wave 15/14 manifest, evidence file, test, or baseline was rewritten,
re-pinned, or edited by Agent C.  The analyzer and the reproduction commands
write only under `r7-evidence/r7-wave17-agent-c-independent-qa/`.

Wave15 baseline manifest sha256:
`15b42100d4ffb6da13118749989d38131e664bd9512c6f094ec00e0334ffb599`.

## Historical drift classification

Command:

    python3 r7-evidence/r7-wave17-agent-c-independent-qa/wave15_historical_drift_analyzer.py \
      --root . --out-dir r7-evidence/r7-wave17-agent-c-independent-qa

Outputs:

- `wave15-historical-drift.json`
- `wave15-historical-drift.tsv`
- `wave15-evidence-preservation.tsv`

Result at the final frozen source snapshot (generated 2026-12-16T00:18:27Z):

- 5 work-product manifests, 35 entries.
- 21 evidence entries: all `EVIDENCE_PRESERVED` (byte-identical).
- 7 entries: `CURRENT_SOURCE_MATCH`.
- 7 entries: `HISTORICAL_SOURCE_DRIFT`, covering exactly four unique paths.
- 0 `MISSING` entries.
- Wave 15 Agent A manifest is pinned externally by the Wave 16 Agent A audit
  report: `3803d2a286016b47403ee07d34f0a1d7a2cbd8d2db34a2ba8efb1e7d305f1698`
  and matches.

The four historical-drift paths (Wave 15 recorded hash -> final Wave 17
snapshot hash) are:

| path | Wave 15 pin | final Wave 17 source | why classified historical drift |
|---|---|---|---|
| `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` | `dfa8661956dd…` | `1fdc461372cb…` | Wave 16/17 P0 approval and ledger-binding controls |
| `betelgeuze_engine_v2/docking/external_scoring_runner.py` | `49f48bfea6ef…` | `ed3e6bfa0a8f…` | Wave 16/17 durable binding-store identity controls |
| `tests/unit/test_r7_wave15_data_contract.py` | `dc3102a7fed4…` | `a2188fbefc45…` | MAIN added declared Wave 16->17 drift allowance; not a Wave 15 evidence edit |
| `tests/unit/test_r7_wave15_execution_controls.py` | `a48070ec0e29…` | `4927759f6240…` | prior Wave 16 control-policy update; not a Wave 15 evidence edit |

Interpretation: the Wave 15 evidence files themselves are preserved; only
formerly-current product/test paths that Wave 15 pinned have moved, and the
move is fully explained by later waves' approved source changes.  The four
paths are the same four declared drift paths reported by Wave 16 Agent A.
No historical manifest was re-pinned to make this classification hold.

## Wave 15 reproducer reconciliation

Both Wave 15 read-only reproducers were rerun on the final frozen source and
compared semantically against the historical reports.  Comparison command:

    python3 r7-evidence/r7-wave17-agent-c-independent-qa/wave15_reproduction_compare.py

Outputs: `wave15-reproduction-comparison.json` and
`wave15-reproduction-comparison.tsv`.

### Data-contract audit reproduction

Command:

    python3 tools/r7/audit_sf1b_sf1c_data_contract_wave15.py \
      --out r7-evidence/r7-wave17-agent-c-independent-qa/wave15-data-contract-reproduction/audit-report.json \
      --no-matrix

Result: semantic result equal excluding SHA-256 reflection fields.

- provenance matrix rows: 116; findings: 12.
- synthetic contract checks: 13/13 passed.
- classification unchanged: no findings resolved in Wave 15; 9 blockers +
  1 gap remain; 0 product-value-materialized rows; 0 scientifically validated
  rows.
- 6 leaf differences, all classified
  `EXPECTED_HASH_REFLECTION_OF_HISTORICAL_DRIFT`; 0 unexpected differences.

### Wave 14 request revalidation reproduction

Command:

    python3 tools/r7/revalidate_sf1c_wave14_request.py \
      --out-dir r7-evidence/r7-wave17-agent-c-independent-qa/wave15-request-revalidation-reproduction

Result: semantic result equal excluding SHA-256 reflection fields.

- status `WAVE14_REQUEST_STALE_REVALIDATED`; executable=false;
  ready_for_approval=false; remaining rows: 10.
- frozen Wave 14 package manifest: 6/6 matching entries.
- all eight Wave 15 controls remain resolved.
- 6 leaf differences, all classified
  `EXPECTED_HASH_REFLECTION_OF_HISTORICAL_DRIFT`; 0 unexpected differences.

The reproduction reports are under
`wave15-data-contract-reproduction/` and
`wave15-request-revalidation-reproduction/`.  The historical Wave 15/14
reports were read only; no Wave 15/14 evidence file changed.
