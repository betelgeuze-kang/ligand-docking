# R7-1A-3B REV5 — execution request (pending approval)

Request: re-run the frozen-input coordinate correspondence over the 370 frozen
CASF rows with `r7-1b5-correspondence/1.0.0` and
`r7-1b5-selection-rules/1.4.0`, producing new rows that the eligibility rules can
consume as new-contract rows.

## Inputs (frozen, unchanged)

- manifest: `docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv`
  (expected SHA `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c`)
- complex freeze: `r7-evidence/r7-1a3b/complex-freeze.json`
  (`r7-1a3b-correspondence/1.0.0`, 5 PDBs)
- loader identity pin: `betelgeuze_engine_v2/docking/loader_identity.py`
- data directory: frozen CASF inputs (no new downloads)

## Contracts involved

| role | contract |
| --- | --- |
| input freeze | `r7-1a3b-correspondence/1.0.0` |
| correspondence calculation | `r7-1b5-correspondence/1.0.0` |
| selection rules | `r7-1b5-selection-rules/1.4.0` |
| runner | `r7-1b5-run/3.0.0` |

## Preflight (static, no claim)

```
python tools/r7/run_coordinate_correspondence.py \
  --manifest docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv \
  --data-dir <frozen casf data> \
  --complex-freeze r7-evidence/r7-1a3b/complex-freeze.json \
  --out-dir r7-evidence/r7-1a3b-rev5 \
  --user-site <bwrap venv user-site> \
  --preflight-only
```

Expected JSON: `status=PREFLIGHT_OK` with `contracts.run=r7-1b5-run/3.0.0`,
`contracts.correspondence=r7-1b5-correspondence/1.0.0`,
`contracts.complex_freeze=r7-1a3b-correspondence/1.0.0`.

## Run (only after approval)

Same arguments, plus `--run-id r7-1a3b-rev5-<n>` and `--budget-seconds 900`.
Expected rows: 370 with the new `ROW_COLUMNS`. Stop/account rules unchanged:
claim before run, per-row `PASS`/`AMBIGUOUS`/`FAILED`/`NOT_RUN` rows, budget
abort keeps remaining rows as `NOT_RUN`, failures preserve the denominator.

Post-run checks:
1. 370 rows written, `metric_contract` = `r7-1b5-correspondence/1.0.0` on every
   computed row;
2. `derive_selection_rules.py` classifies the new rows (no `LEGACY_DIAGNOSTIC`
   for new rows);
3. 4ivc numbered rows = 71 `COPY_EQUIVALENCE_UNVERIFIED`, never auto-selected;
4. summary shows aligned RMSD and docking RMSD as separate fields;
5. no NativeScorerV1 / docking / minimisation call.

## Blocks held

Real re-deserialisation of CASF inputs, coordinate recomputation, NativeScorerV1,
minimisation, docking, 4ivc copy equivalence, production default activation,
commit/merge/push. Cumulative NativeScorerV1 calls: 104.
