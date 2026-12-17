# R7-1A-3B REV7 — execution request (pending approval)

Request: re-run the frozen-input coordinate correspondence over the 370 frozen
CASF rows with `r7-1b7-correspondence/1.0.0` and
`r7-1b7-selection-rules/1.0.0` under runner `r7-1b7-run/3.1.0`, producing
35-column rows whose pinned eligibility is derivable from the validated
frame-evidence block and approved real-population pins, with single-use run-id
artifact protection and a checked `derive_selection_rules --mode real` path.

## Why REV7

REV6's strict frame-evidence and enumeration rules were only exercised with
synthetic fixture evidence, and its loader identity pinned the metadata
inspector but not the coordinate inspector; the complex freeze file was not
pinned to one concrete SHA and target set. REV7:

- pins the coordinate inspector path + SHA-256 and makes the child report the
  inspector it actually executed; the parent verifies the report and re-hashes
  the disk file before and after the child;
- pins the complex freeze to one concrete SHA-256
  (`a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30`), to
  exactly five targets with approved per-target PDB SHA-256 values, and
  validates manifest + freeze + loader + isolation in one shared function
  **before** any claim is created (same code for `--preflight-only` and run);
- enforces the strict REV6 decision on real rows through `decide_with_pins()`
  with approved target/freeze pins and frozen-kind requirement, writes the
  resulting `eligibility` column (35 columns), and rejects synthetic,
  missing, cross-target, tampered or legacy evidence as `PRIMARY`.

REV6 rows without the pinned evidence are not reusable as new-contract rows.

Execution-control corrections in runner 3.1.0:

- run ids are single-use over `.claim`, `.json`, `.rows.tsv`, `.preflight.json`
  and `.preflight-failure.json`; any existing artifact refuses reuse before
  validation or loader calls and files are never overwritten;
- a failed preflight writes only `run-<id>.preflight-failure.json`; a successful
  preflight writes `run-<id>.preflight.json` before `claim_run()`; an aborted
  run id cannot be reused after the input is fixed;
- every failure row carries all 35 columns, `metric_contract` and the pinned
  `eligibility`; TSV cells escape tabs/newlines/CR/backslash so one row is one
  physical line;
- default budget is 900 s (`DEFAULT_BUDGET_SECONDS = 900.0`, 30 s per-file cap);
  budget exhaustion and remaining-time timeout mark remaining rows `NOT_RUN`;
  a `KeyboardInterrupt` leaves claim + partial rows and refuses reuse;
- batch record and selection summary expose exact denominator accounting
  (`eligibility_denominator`; unknown/negative/short counts fail);
- `tools/r7/derive_selection_rules.py --mode real` recomputes with the approved
  frozen pins (default `rules.APPROVED_FRAME_PINS`), compares recorded
  eligibility/metric_contract/correspondence_status/frame_evidence_contract and
  result-JSON summary, and writes no population outputs on mismatch (exit 4,
  only `mismatch.json`). `legacy`/`synthetic` modes are separate and unpinned.

## Inputs (frozen, unchanged)

- manifest: `docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv`
  (expected SHA `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c`;
  strict parser must yield exactly 370 rows)
- complex freeze: `r7-evidence/r7-1a3b/complex-freeze.json`
  (`r7-1a3b-correspondence/1.0.0`, 5 PDBs, file SHA
  `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30`)
- approved complex PDB SHA-256:
  - 1gpk `e4efd937f39279557144d91ea773da1b695c02611d6bc955e6ab6160ee575d08`
  - 2xb8 `72cf49407f23d6649d7f67c505cc0a5f6ea774a059b9265a8faba331bbb8d652`
  - 3b27 `27c68d5b56c8dc62c91dd057b8c4bff3cb405aac35a9165caada7b1ff1324361`
  - 3uo4 `c3d819db7b24e3be4306cec4ce15b2765c9eaad350fdd6b7f14ccb29f693d372`
  - 4ivc `c1a395e4f3d53078b1ac56dd93fd09dd83db35f9a18637e05717a918e60a8d6f`
- loader identity pins (`betelgeuze_engine_v2/docking/loader_identity.py`):
  - metadata inspector SHA `33b1a08e0551abd2a7f3c53864782d72df2ce598980165495f6676c9a8bf11a3`
  - coordinate inspector SHA `d3df496836a54474223335d3517bc5e174361db0307b9c37f5e6088b756651e8`
  - RDKit init SHA `e987eae7024995c10c605b3f101e7e5b49423280578cca2ce703487c4c5bbb82`
  - RDKit rdchem.so SHA `9727242a39db4bf5d4b4a89d262e2847a509ba8b091bcd5a25321faaf2828cc1`
- data directory: frozen CASF inputs (no new downloads)

## Contracts involved

| role | contract |
| --- | --- |
| input freeze | `r7-1a3b-correspondence/1.0.0` |
| correspondence calculation | `r7-1b7-correspondence/1.0.0` |
| reference frame evidence | `r7-1b6-frame-evidence/1.0.0` |
| selection rules | `r7-1b7-selection-rules/1.0.0` |
| runner | `r7-1b7-run/3.1.0` |
| verification | `r7-1b7-verification/1.0.0` |
| execution-control verification | `r7-1b7-execution-control-verification/1.0.0` |

## Preflight (static, no claim)

```
python3 tools/r7/run_coordinate_correspondence.py \
  --manifest docs/r7/R7-0-INPUT-MANIFEST-FROZEN.tsv \
  --data-dir <frozen casf data> \
  --complex-freeze r7-evidence/r7-1a3b/complex-freeze.json \
  --out-dir r7-evidence/r7-1a3b-rev7 \
  --user-site <bwrap venv user-site> \
  --preflight-only
```

`--preflight-only` validates the frozen manifest SHA + 370 rows + exact target
set, the complex freeze file's own SHA + contract + exact five-target set +
every PDB SHA, the pinned metadata/coordinate inspector identities, the pinned
RDKit runtime and OS isolation, writes **no** claim and prints JSON (exit 0)
with:

```
{"status":"PREFLIGHT_OK","contracts":{
  "run":"r7-1b7-run/3.1.0",
  "correspondence":"r7-1b7-correspondence/1.0.0",
  "selection":"r7-1b7-selection-rules/1.0.0",
  "complex_freeze":"r7-1a3b-correspondence/1.0.0",
  "frame_evidence":"r7-1b6-frame-evidence/1.0.0"}}
```

(plus the validated block: `identity` with coordinate inspector path/SHA,
`complexes=5`, `complex_freeze_sha256`, `approved_freeze_sha256`,
`approved_targets`, `frame_evidence_contract`). Any mismatch aborts with
`{"status":"ABORTED_PREFLIGHT","reason":...}` and exit 2 before a claim file is
created. In preflight, a missing/extra target, freeze SHA mismatch, manifest
SHA mismatch, inspector pin mismatch or isolation failure all stop here.

## Post-run derivation check (static, no new inputs)

```
python3 tools/r7/derive_selection_rules.py \
  --rows r7-evidence/r7-1a3b-rev7/run-<id>.rows.tsv \
  --out-dir r7-evidence/r7-1a3b-rev7/selection \
  --mode real \
  --result-json r7-evidence/r7-1a3b-rev7/run-<id>.json
```

`--mode real` defaults to the approved frozen pins (no `--approved-pins` on the
execution path). It recomputes every row and refuses any recorded eligibility,
metric/element/contract column or result-JSON summary that disagrees with the
recomputation: exit `4` writes **only** `mismatch.json`; no
`eligibility.rows.tsv`, no `summary.json`. Exit `0` writes the derived
population into `eligibility.rows.tsv` and `summary.json` (mode, pinned
`eligibility_counts`, `denominator.ok`, `runner_record.ok`). Empty rows exit 2.
`--mode legacy` / `--mode synthetic` are diagnostic only, unpinned, and never
used for the approved population.

## Run (only after approval)

Same arguments, plus `--run-id r7-1a3b-rev7-<n>` and `--budget-seconds 900`
(the default is now 900 s). Expected rows: 370 with the 35-column `ROW_COLUMNS`
(REV6's 34 columns plus `eligibility`). Validation runs once in
`validate_inputs()` before `claim_run()`; the same checks and stop/accounting
rules apply:

1. An existing artifact (`.claim`, `.json`, `.rows.tsv`, `.preflight.json`,
   `.preflight-failure.json`) for the run id refuses reuse before validation and
   before any loader call, with no writes. After validation, a successful
   preflight writes `run-<id>.preflight.json` (`PREFLIGHT_OK`); only then is
   `claim_run()` created. Abort → `ABORTED_PREFLIGHT`, writing only
   `run-<id>.preflight-failure.json` (no official JSON, no claim, no rows file);
   the loader is never called; the aborted run id stays refused even after the
   input is fixed.
2. Per-row statuses: `PASS`, `AMBIGUOUS`, `FAILED`, `FORMAT_MISMATCH`,
   `NOT_RUN`; `FORMAT_MISMATCH` halts the target's remaining rows; budget abort
   (including remaining-time timeout) marks the remaining rows `NOT_RUN`;
   integrity abort marks the remaining rows `NOT_RUN`; failures preserve the
   denominator (370 rows written). Every failure/NOT_RUN row is written through
   `make_failure_row()` with all 35 columns, `metric_contract` and the pinned
   `eligibility`, and is counted once in `record.eligibility`/`denominator`.
3. Every row has `metric_contract = r7-1b7-correspondence/1.0.0`,
   `reference_frame_status` re-derived from the frame-evidence columns, and
   `eligibility` from `decide_with_pins` (the pinned selection decision).
4. Frame evidence on a real row must be `FROZEN_COMPLEX_FREEZE` /
   `FROZEN_COMPLEX_PDB` / `CARTESIAN_FROZEN_COMPLEX` with the target's approved
   complex SHA-256 and the approved freeze SHA-256; synthetic fixture evidence
   is rejected (`FRAME_EVIDENCE_INVALID`), and missing/cross-target/tampered
   evidence is excluded. Only a validated `SHARED_COMPLEX_FRAME` may back a
   `PRIMARY` row.

## Post-run checks

1. 370 rows written, 35-column header including the 8 frame-evidence columns
   and `eligibility`; `metric_contract` = `r7-1b7-correspondence/1.0.0` on
   every computed row;
2. every `PASS` row has validated pinned frame evidence and
   `pocket_status == "SUBSET_VERIFIED"`; `PARTIAL_SUBSET`/`NOT_SUBSET` rows are
   `FAILED`;
3. no `PRIMARY` row unless the pinned conjunction holds (exact shared status,
   approved contract ID, literal `exhaustive="true"`, valid `visited == total`,
   `PASS` role, `SUBSET_VERIFIED`, target/freeze pins matching); no
   `LEGACY_DIAGNOSTIC` for new rows;
4. 4ivc numbered rows = 71 `COPY_EQUIVALENCE_UNVERIFIED`, never auto-selected;
5. summary shows aligned RMSD and docking RMSD as separate fields;
6. no NativeScorerV1 / docking / minimisation call; no frame offset override of
   frame evidence;
7. preflight sidecars: `run-<id>.preflight.json` with `status = PREFLIGHT_OK`
   and `contracts.run = r7-1b7-run/3.1.0`; a failed run has only
   `run-<id>.preflight-failure.json`; no pre-existing artifact was overwritten;
8. `run-<id>.rows.tsv` has exactly 371 physical lines (one header + 370 rows,
   each with 35 tab-separated fields; tabs/newlines/backslashes inside cells are
   escaped by `escape_tsv_cell`); `load_rows_tsv()` reproduces all 370 rows;
9. the result JSON shows `total_rows = 370`, `eligibility` counts that sum to
   370 and `denominator.ok = true`; `derive_selection_rules --mode real`
   returns exit 0, writes `summary.json` with `denominator.ok = true` and
   `runner_record.ok = true`, and leaves no `mismatch.json`/`legacy-audit.json`
   for the real population.

## Blocks held (HOLD)

Real re-deserialisation of CASF inputs, coordinate recomputation, NativeScorerV1,
minimisation, docking, 4ivc copy equivalence, production default activation,
commit/merge/push. Cumulative NativeScorerV1 calls: 104. Legacy rows (370) are
not migrated in REV7. REV7 itself was verified with synthetic in-memory
fixtures only (`r7-evidence/r7-1b7/`, 52/52 VERIFIED; `r7-evidence/r7-1b7-exec/`,
26/26 VERIFIED; 100 new tests, 229 R7 union tests, 441 independent tests
passed).
