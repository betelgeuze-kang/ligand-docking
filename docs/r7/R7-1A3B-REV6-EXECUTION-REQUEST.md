# R7-1A-3B REV6 — execution request (pending approval)

Request: re-run the frozen-input coordinate correspondence over the 370 frozen
CASF rows with `r7-1b6-correspondence/1.0.0` and
`r7-1b6-selection-rules/1.0.0`, producing new rows carrying validated
reference-frame evidence that the eligibility rules can consume as new-contract
rows.

## Why REV6

REV5 granted `SHARED_COMPLEX_FRAME` from correspondence success alone and let
malformed `exhaustive`/numeric evidence through. REV6 requires explicit,
digest-protected frame provenance (frozen complex SHA-256 + freeze SHA-256 for
real rows) and literal/structural enumeration evidence; any missing,
contradictory, tampered or mismatched row fails closed. The real run must
satisfy the REV6 preflight and produce the 34-column REV6 rows; REV5 rows are
not reusable as frame-evidence-bearing rows.

## Inputs (frozen, unchanged)

- manifest: `docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv`
  (expected SHA `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c`)
- complex freeze: `r7-evidence/r7-1a3b/complex-freeze.json`
  (`r7-1a3b-correspondence/1.0.0`, 5 PDBs; supplies the frozen complex SHA-256
  and freeze SHA-256 that every `FROZEN_COMPLEX_FREEZE` row must match)
- loader identity pin: `betelgeuze_engine_v2/docking/loader_identity.py`
- data directory: frozen CASF inputs (no new downloads)

## Contracts involved

| role | contract |
| --- | --- |
| input freeze | `r7-1a3b-correspondence/1.0.0` |
| correspondence calculation | `r7-1b6-correspondence/1.0.0` |
| reference frame evidence | `r7-1b6-frame-evidence/1.0.0` |
| selection rules | `r7-1b6-selection-rules/1.0.0` |
| runner | `r7-1b6-run/3.0.0` |

## Preflight (static, no claim)

```
python tools/r7/run_coordinate_correspondence.py \
  --manifest docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv \
  --data-dir <frozen casf data> \
  --complex-freeze r7-evidence/r7-1a3b/complex-freeze.json \
  --out-dir r7-evidence/r7-1a3b-rev6 \
  --user-site <bwrap venv user-site> \
  --preflight-only
```

`--preflight-only` validates the manifest (frozen SHA), the complex freeze,
loader identity and isolation, writes **no** claim and prints JSON:

```
{"status":"PREFLIGHT_OK","contracts":{
  "run":"r7-1b6-run/3.0.0",
  "correspondence":"r7-1b6-correspondence/1.0.0",
  "complex_freeze":"r7-1a3b-correspondence/1.0.0",
  "frame_evidence":"r7-1b6-frame-evidence/1.0.0"}}
```

Any contract mismatch, manifest SHA mismatch, missing/extra freeze entry,
loader mismatch or isolation failure aborts with a non-zero exit before a claim
file is created.

## Run (only after approval)

Same arguments, plus `--run-id r7-1a3b-rev6-<n>` and `--budget-seconds 900`.
Expected rows: 370 with the 34-column `ROW_COLUMNS`. Stop/accounting rules
unchanged: claim before run; per-row `PASS`/`AMBIGUOUS`/`FAILED`/`NOT_RUN`
rows; budget abort keeps remaining rows as `NOT_RUN`; failures preserve the
denominator.

Post-run checks:
1. 370 rows written, `metric_contract` = `r7-1b6-correspondence/1.0.0` on every
   computed row, `ROW_COLUMNS` = 34 including the 8 frame-evidence columns;
2. every `PASS` row has a validated frame-evidence block and
   `reference_frame_status` re-derivable from it; no row has
   `reference_frame_status` without matching evidence; every `PASS` row has
   `pocket_status == "SUBSET_VERIFIED"`, and `PARTIAL_SUBSET`/`NOT_SUBSET`
   rows are `FAILED`;
3. `derive_selection_rules.py` classifies the new rows (no `LEGACY_DIAGNOSTIC`
   for new rows); every `PRIMARY` row satisfies the section-2 conjunction,
   literal `exhaustive="true"` with valid `visited`/`total`, and
   `pocket_status == "SUBSET_VERIFIED"`;
4. 4ivc numbered rows = 71 `COPY_EQUIVALENCE_UNVERIFIED`, never auto-selected;
5. summary shows aligned RMSD and docking RMSD as separate fields;
6. no NativeScorerV1 / docking / minimisation call.

## Blocks held (HOLD)

Real re-deserialisation of CASF inputs, coordinate recomputation,
NativeScorerV1, minimisation, docking, 4ivc copy equivalence, production
default activation, commit/merge/push. Cumulative NativeScorerV1 calls: 104.
REV6 itself was verified with synthetic in-memory fixtures only
(`r7-evidence/r7-1b6/`, 43/43 VERIFIED).
