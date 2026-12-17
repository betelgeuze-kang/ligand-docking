# R7-1B REV7 — pinned loader, freeze, real-population eligibility and execution-control contract

Status: **static source correction + synthetic tests only; no real input run**
Contracts:
- correspondence calculation: `r7-1b7-correspondence/1.0.0`
- reference frame evidence: `r7-1b6-frame-evidence/1.0.0` (unchanged)
- selection rules: `r7-1b7-selection-rules/1.0.0`
- runner: `r7-1b7-run/3.1.0`
- verification: `r7-1b7-verification/1.0.0`
- execution-control verification: `r7-1b7-execution-control-verification/1.0.0`
- input freeze (unchanged): `r7-1a3b-correspondence/1.0.0`

Built on REV6; supersedes its correspondence/selection/runner contract IDs. Three
P0 defects from the REV6 review are fixed: the coordinate inspector was not
pinned by the loader identity, the complex freeze file had no concrete
population pin, and REV6 frame-evidence/strict-eligibility rules were not
enforced on real rows (only on synthetic fixtures). REV6's frame-evidence
columns, F1 pocket gate and enumeration rules are preserved unchanged. Runner
3.1.0 adds the execution-control corrections: single-use artifact protection
(including preflight sidecars that are never overwritten), a 900 s default
budget, full-contract failure rows with strict TSV escaping, selection
denominator accounting, and `derive_selection_rules.py` modes that recompute
with the approved pins and compare against the runner output.

## 1. P0-1 — the coordinate inspector actually executed is pinned

`betelgeuze_engine_v2/docking/loader_identity.py`:

- `COORDINATE_INSPECTOR_PATH` resolves to `tools/r7/coordinate_inspector.py`;
  `COORDINATE_INSPECTOR_PINNED` pins its path and SHA-256
  (`d3df496836a54474223335d3517bc5e174361db0307b9c37f5e6088b756651e8`).
- `coordinate_inspector_identity(path=None)` returns the resolved path + SHA of
  the file that will be executed.
- `verify_coordinate_inspector_pin(path=None)` re-hashes the live file and
  rejects a changed path or SHA with `LoaderIdentityError`.
- `validate_coordinate_inspector_runtime(reported, *, disk_path=None)` requires
  the child's reported `inspector_path`/`inspector_sha256` to equal the pin
  **and** re-hashes the file on disk; the report is never trusted on its own.
  Missing, partial, swapped path, swapped SHA or changed disk file all fail
  closed.

`betelgeuze_engine_v2/docking/isolated_pickle_loader.py`:

- The isolated child records `meta["inspector_path"]` and
  `meta["inspector_sha256"]` for the file it actually loaded and executed, in
  addition to the existing RDKit runtime report. Existing fields are unchanged.

`tools/r7/run_coordinate_correspondence.py`:

- `load_coordinate_metadata()` verifies `verify_coordinate_inspector_pin()` and
  the metadata loader identity/runtime before spawning the child, passes the
  pinned inspector path to `load_pickle_metadata`, then validates the child
  runtime report with `validate_coordinate_inspector_runtime(meta, disk_path=INSPECTOR_PATH)`
  (which re-hashes the disk file after the child) and the RDKit runtime fields
  against the pinned identity. A changed pin before or after the child, or a
  child that executed/reported another inspector, raises `LoaderIdentityError`
  and the row/batch fails closed (no `PASS`/`PRIMARY`).

The metadata inspector (`DEFAULT_INSPECTOR_PATH`, rdkit_object_inspector.py) and
the coordinate inspector are distinct files and carry independent pins. The
preflight identity block now includes `coordinate_inspector_path` and
`coordinate_inspector_sha256`.

## 2. P0-2 — one concrete freeze pin, exact five targets, validated before claim

`tools/r7/run_coordinate_correspondence.py` adds one shared validator used by
both `--preflight-only` and real execution:

- `validate_complex_freeze(freeze_path, *, approved_freeze_sha=None, approved_complex_sha256=None)`:
  - the freeze file itself must hash to the pinned digest
    `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30`;
  - contract must be `r7-1a3b-correspondence/1.0.0` and `artifacts` non-empty;
  - each artifact key is mapped to a target by the file-stem prefix before `_`;
    two PDBs for one target is rejected;
  - the target set must equal the approved five exactly:
    `1gpk, 2xb8, 3b27, 3uo4, 4ivc` (missing **or extra** rejected);
  - every entry's `sha256` must equal the approved per-target complex SHA;
  - every PDB must exist and its actual SHA-256 must equal that pin.
  The five approved PDB SHA-256 values are listed in `APPROVED_COMPLEX_SHA256`
  (also in `r7_selection_rules.APPROVED_COMPLEX_SHA256`).
- `validate_inputs(manifest_path, complex_freeze_path, user_site, *, expected_manifest_sha=FROZEN_MANIFEST_SHA256)`:
  - manifest exists, SHA-256 equals the pinned digest
    (`182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c`),
    strict parser yields exactly 370 rows, and its target set equals the
    approved five;
  - calls `validate_complex_freeze(complex_freeze_path)` **with the default
    pins** — callers can pass synthetic pins only inside tests, never through
    the CLI;
  - verifies pinned metadata inspector identity, pinned coordinate inspector
    path/SHA, pinned RDKit runtime and OS isolation (`bwrap`);
  - returns `{rows, block, complex_by_target}`. `preflight()` is a thin wrapper
    returning `block`.

`run_coordinate_batch()` calls `validate_inputs()` **before** `claim_run()`;
any failure returns `status = "ABORTED_PREFLIGHT"` with the reason and writes
only `run-<id>.preflight-failure.json` (no official JSON, no claim, no rows
file), and the row loader is never called. A claim is only created after every
manifest/freeze/target/identity/isolation check passes and the
`run-<id>.preflight.json` (`PREFLIGHT_OK`) sidecar exists. Both `--preflight-only` and real execution therefore use the same
validation code, with no preflight/execution divergence.

## 3. P0-3 — real rows must satisfy the strict REV6 rules

The REV6 selection gate was previously only exercised with synthetic fixture
evidence; real rows carried `FROZEN_COMPLEX_FREEZE` provenance and passed
unpinned. REV7 adds the approved real-population pins and makes the strict
decision the default on the real row path.

`betelgeuze_engine_v2/docking/r7_selection_rules.py`:

- Pins (mirrors of the frozen evidence):
  `APPROVED_COMPLEX_SHA256` (five target → complex SHA-256),
  `APPROVED_FREEZE_SHA256`, `APPROVED_TARGETS`, and
  `APPROVED_FRAME_PINS = {complex_sha256_by_target, freeze_sha256,
  frame_evidence_contract, required_kind}`.
- `_pinned_frame_check(row, pins)`:
  - validates the pins object shape itself (non-empty target table, non-empty
    freeze SHA, approved contract/required kind); malformed or mismatched pins
    fail closed;
  - the row must carry a `target` present in the approved table;
  - calls `correspondence.validate_frame_evidence(row, expected_complex_sha256=pin[target],
    expected_freeze_sha256=APPROVED_FREEZE_SHA256, require_kind="FROZEN_COMPLEX_FREEZE")`
    so all REV6 P0-2/P0-3 checks apply (REV6 frame requirement, contract ID
    equality, exact shared status constants, literal `exhaustive == "true"`,
    valid `visited == total`, `PASS` role, `SUBSET_VERIFIED` pocket);
  - evidence validation runs before the contract check, so missing rows report
    `FRAME_EVIDENCE_MISSING` and tampered digests report
    `FRAME_EVIDENCE_CONTRADICTORY`;
  - synthetic fixture evidence (`SYNTHETIC_FIXTURE`) is rejected on the pinned
    path; a wrong target, wrong freeze SHA, wrong complex SHA or tampered
    evidence all return `EXCLUDED_REFERENCE_FRAME_EVIDENCE` with flag
    `REFERENCE_FRAME_EVIDENCE_MISSING` (never `PRIMARY`).
- `decide(row, *, approved_pins=None)` keeps the unpinned mode for isolated
  synthetic tests and legacy diagnostics (REV6 compatibility), and applies
  `_pinned_frame_check` whenever `approved_pins` is passed.
- `decide_with_pins(row)` is `decide(row, approved_pins=APPROVED_FRAME_PINS)`;
  `evaluate_rows(rows, *, approved_pins=None)` returns `(outcomes, summary)`
  and forwards the pins.
- `LEGACY_CORRESPONDENCE_CONTRACTS` now also includes the REV6 correspondence
  and selection IDs (and the REV7 selection ID), so old rows remain
  `LEGACY_DIAGNOSTIC`, never `PRIMARY`, on the new contract.

`tools/r7/run_coordinate_correspondence.py`:

- `evaluate_row(meta, complex_data, *, target=None, role="numbered_candidate",
  file_name="")` takes the target/file/role from the real row, validates the
  complex cache's frame evidence **against the approved target SHA and freeze
  SHA with `require_kind=FRAME_KIND_FROZEN_COMPLEX`** (synthetic/missing/
  cross-target evidence can never become `SHARED_COMPLEX_FRAME`), and records
  the pinned selection decision in the new `eligibility` column.
- Real rows call `decide_with_pins(row)`; only synthetic/no-target fixture calls
  use the unpinned decision. `run_coordinate_batch()` passes `target`, `role`
  and `file_name` through.
- `ROW_COLUMNS` is now 35 columns (the 34 REV6 columns plus `eligibility`).

## 4. Runner / round-trip contract

`ROW_COLUMNS`:
```
target, file, role, status, detail, ligand_status, ligand_key,
metric_contract, aligned_conformer_rmsd, docking_rmsd_to_reference,
reference_frame_status,
frame_source, frame_evidence_contract, frame_evidence_kind,
frame_coordinate_frame, frame_complex_sha256, frame_freeze_sha256,
frame_fixture_id, frame_evidence_sha256,
best, second, gap, visited, total, exhaustive, candidates, pocket_status,
pocket_fraction, unit_status, mapping_sha256, atoms, correspondence_status,
graph_scope, copy_status, eligibility
```

The TSV writer → reader → pinned `decide()` round-trip is verified:
35-column header includes all frame columns and `eligibility`; the valid
pinned row re-reads as `SHARED_COMPLEX_FRAME` and `PRIMARY`; the row with
missing frame evidence re-reads as `EXCLUDED_REFERENCE_FRAME_EVIDENCE`.

`--preflight-only` runs manifest/freeze/target/loader/isolation checks without
a claim and prints JSON with the five contracts (three bumped contracts plus
the frozen-complex and frame-evidence contracts, alongside the validated block):

```json
{"status":"PREFLIGHT_OK","contracts":{
  "run":"r7-1b7-run/3.1.0",
  "correspondence":"r7-1b7-correspondence/1.0.0",
  "selection":"r7-1b7-selection-rules/1.0.0",
  "complex_freeze":"r7-1a3b-correspondence/1.0.0",
  "frame_evidence":"r7-1b6-frame-evidence/1.0.0"}}
```

Any failure prints `{"status":"ABORTED_PREFLIGHT","reason":...}` and exits 2
before a claim.

## 5. Execution-control corrections (runner 3.1.0)

`tools/r7/run_coordinate_correspondence.py`:

- Run ids are single-use over **all** artifacts: `.claim`, `.json`,
  `.rows.tsv`, `.preflight.json`, `.preflight-failure.json`. An existing file or
  symlink for `run-<id>` refuses reuse with `ClaimError` before any validation,
  loader call or write, and existing files are never overwritten (`open("x")`).
- Preflight sidecars:
  - success writes `run-<id>.preflight.json` (`status = PREFLIGHT_OK`, run id,
    contract IDs, manifest SHA, budget, validated block) before `claim_run()`;
  - failure writes only `run-<id>.preflight-failure.json` (`status =
    ABORTED_PREFLIGHT`, `stage = preflight`, reason, contract IDs, manifest SHA,
    budget, elapsed) and leaves no official result/claim/rows file; an aborted
    run id cannot be reused after the input is fixed.
  - `_write_preflight_result()` raises `ClaimError` on an existing file;
    `_write_preflight_failure()` never overwrites an existing failure sidecar.
- `DEFAULT_BUDGET_SECONDS = 900.0`, `PER_FILE_TIMEOUT_S = 30.0`. Budget
  exhaustion continues to mark remaining rows `NOT_RUN` (`"budget exhausted"`);
  a remaining-time child timeout marks the row `NOT_RUN`
  (`"budget exhausted (remaining-time timeout)"`) and aborts as
  `ABORTED_BUDGET`. A `KeyboardInterrupt` leaves the claim and flushed rows
  on disk (status `RUNNING`); a retry with the same run id is refused unchanged.
- Every failure row is built by `make_failure_row(target, file_name, role,
  status, detail)`: all 35 columns are present, `metric_contract` is
  `r7-1b7-correspondence/1.0.0`, and `eligibility` is derived through the
  pinned rules (`FAILED → EXCLUDED_MISSING_CORRESPONDENCE_STATUS`,
  `FORMAT_MISMATCH → EXCLUDED_FORMAT_MISMATCH`, `NOT_RUN → EXCLUDED_NOT_RUN`,
  alias role → `EXCLUDED_REFERENCE_ALIAS`). Failure rows (including budget
  exhaustion/NOT_RUN) are counted exactly once in the record's `eligibility`
  and `denominator`.
- TSV escaping: `escape_tsv_cell()` escapes `\`, `\t`, `\r`, `\n`;
  `unescape_tsv_cell()` is strict (malformed escapes raise `ValueError`);
  `load_rows_tsv()` requires the exact 35-column header and field count per
  row. One row is always one physical line, even when `detail`/`ligand_key`
  contain tabs, CR/LF or backslashes.
- Batch record fields include `eligibility` (counts by eligibility) and
  `denominator`. Accounting uses `r7_selection_rules.eligibility_denominator()`
  and must have `ok == True` (unknown eligibility, negative count or
  `accounted_rows < total_rows` fails; a mismatch aborts as
  `ABORTED_ACCOUNTING`).

`betelgeuze_engine_v2/docking/r7_selection_rules.py`:

- `COUNTED_ELIGIBILITIES` / `EXCLUDED_ELIGIBILITIES` partition the eligibility
  vocabulary; `eligibility_denominator(counts, *,
  total_rows: int) -> dict` returns `{total_rows, accounted_rows,
  unaccounted_rows, unexpected_eligibilities, negative_counts, ok}` with
  `ok` only when every count is a non-negative int, every key is in the
  vocabulary and `accounted_rows == total_rows`.
- `SelectionSummary.eligibility_counts()` and
  `SelectionSummary.denominator()` expose the same accounting in selection
  outputs.

`tools/r7/derive_selection_rules.py` (rewritten):

- Modes are explicit and separate: `--mode real | legacy | synthetic`.
- `--mode real` recomputes every row with `rules.evaluate_rows(rows,
  approved_pins=pins)`, where pins default to `rules.APPROVED_FRAME_PINS`
  (never to an unpinned synthetic decision); `--approved-pins FILE` is a
  test-only explicit override validated for shape (non-empty target table of
  64-hex SHAs, 64-hex freeze SHA, frame-evidence contract ID, required
  `FROZEN_COMPLEX_FREEZE` kind).
- The runner output is unchecked input: recorded `eligibility` must be present
  and equal the recomputation; recorded `metric_contract` must equal
  `r7-1b7-correspondence/1.0.0` and the recomputed metric; recorded
  `correspondence_status` and `frame_evidence_contract` must equal recomputed
  values; duplicate file names are rejected; denominator must be ok.
  `--result-json FILE` additionally checks `total_rows`, the `eligibility`
  counts dict and `denominator.ok` in the runner record.
- Any mismatch returns `MISMATCH_EXIT = 4` after writing **only**
  `mismatch.json` (no `eligibility.rows.tsv`, no `summary.json`, no
  legacy-audit, no markdown) and printing `status = MISMATCH`.
- `legacy` and `synthetic` modes are diagnostic/isolated only, explicitly
  unpinned (`approved_pins.applied = false`), and never apply real pins.
- On success writes `eligibility.rows.tsv`, `summary.json` (mode,
  approved_pins applied/source, runner_record, eligibility_counts, denominator,
  eligible_population_contract), `legacy-audit.json` and `summary.md`.

## 6. Verification (synthetic only)

`r7-evidence/r7-1b7/`:
- `verification.json` / `verification.md` — 52 synthetic cases, verdict
  VERIFIED (52/52; failed 0), contract `r7-1b7-verification/1.0.0`, manifest
  SHA `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c`.
  Coverage:
  - P0-1 inspector pin: pin/disk match, runtime reports (valid, missing,
    empty, path swap, SHA swap, partial, other file, child source keys,
    runner before/after-child verification, pin format);
  - P0-2 freeze: complete five-target freeze, default-pin rejection of a
    synthetic freeze, freeze SHA mismatch, contract mismatch, missing/extra/
    duplicate target, entry SHA mismatch, PDB SHA mismatch, missing PDB,
    invalid JSON, missing file, unified validation defaults, shared
    preflight/run validation before claim, manifest SHA pin, freeze provenance;
  - P0-3 pinned selection: control, cross-target transplant, freeze-SHA
    mismatch, synthetic fixture, missing evidence, tampered digest, unknown
    target, malformed/incompatible pins, legacy correspondence, contract
    mismatch, non-numbered role, partial pocket, malformed exhaustive and
    numeric variants, `evaluate_rows` pinned flag, `decide(approved_pins=...)`
    equals `decide_with_pins`;
  - runner: target + frozen approved evidence → PRIMARY, fixture/cross-target/
    missing evidence excluded, no-target legacy fixture preserved, TSV
    round-trip pinned, invalid freeze aborts before claim, synthetic batch
    reaches pinned PRIMARY.
- `FILE-SHA.tsv`, `tests.log` — hashes and the REV7 regression log.

`r7-evidence/r7-1b7-exec/`:
- `verification.json` / `verification.md` — execution-control verification
  (`tools/r7/verify_rev7_control.py`), contract
  `r7-1b7-execution-control-verification/1.0.0`, verdict VERIFIED (26/26
  synthetic cases passed), manifest SHA
  `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c`.
  Coverage: preflight sidecars (success before claim, failure only, never
  overwritten), run-id reuse guard over all five artifacts (completed and
  failed-preflight runs), TSV escaping/reader/writer, full-contract failure
  rows, 370-row synthetic round-trip, budget exhaustion and remaining-time
  timeout, `KeyboardInterrupt` partial rows + refused retry, denominator
  identity (unknown/short/negative rejected), and `derive_selection_rules`
  `real` mode (match, default-pin rejection of synthetic rows, tampered
  eligibility/metric_contract, result-JSON mismatch, malformed pins) plus
  `legacy`/`synthetic` mode separation.
- `FILE-SHA.tsv`, `tests.log`.

New tests: `tests/unit/test_r7_1b7_contract.py` (69 tests) and
`tests/unit/test_r7_1b7_control.py` (31 tests) covering P0-1
(inspector pin, child report, before/after-child pin checks), P0-2 (freeze
validator, `validate_inputs`, validation-before-claim, successful pinned batch),
P0-3 (pinned selection variants, target-aware `evaluate_row`, TSV round-trip),
and the static verification tool; the control test file covers preflight
sidecars and artifact reuse refusal, TSV escaping, full-contract failure rows,
budget/timeout/interruption handling, the 370-row round-trip, denominator
accounting, and `derive_selection_rules --mode real` (match, default-pin
rejection, tampered columns, result-JSON mismatch, malformed pins) plus
legacy/synthetic separation. Old R7 tests were updated only for the new
contract IDs (`tests/unit/test_r7_1b_selection_rules.py`,
`test_r7_1b3_correspondence_contract.py`, `test_r7_1b4_runner_contract.py`,
`test_r7_1b6_contract.py`). Agent C's independent files were not edited.

Test result:
- `tests/unit/test_r7_1b7_contract.py` → **69 passed**
- `tests/unit/test_r7_1b7_control.py` → **31 passed**
- `python3 -m pytest tests/unit/test_r7_1b*.py tests/unit/test_r7_1a3b*.py
  tests/unit/test_r7_1b2*.py -q` → **229 passed**
- `tests/unit/test_r7_independent_*.py` → **441 passed** (0 failed)

## 7. Not changed / HOLD

No real CASF input loaded or deserialised, no coordinate recomputation, no
NativeScorerV1 call, no minimisation/docking/scoring, no production activation,
no commit/merge/push. REV2–REV6 evidence is kept unchanged. Cumulative
NativeScorerV1 calls: 104. Legacy rows (370) are not re-migrated in REV7.
