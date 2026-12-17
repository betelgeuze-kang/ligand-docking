# R7-1B REV6 — fail-closed reference frame, selection and enumeration contract

Status: **static source correction + synthetic tests only; no real input re-run**
Contracts:
- correspondence calculation: `r7-1b6-correspondence/1.0.0`
- reference frame evidence: `r7-1b6-frame-evidence/1.0.0`
- selection rules: `r7-1b6-selection-rules/1.0.0`
- runner: `r7-1b6-run/3.0.0`
- input freeze (unchanged): `r7-1a3b-correspondence/1.0.0`

Built on REV5; supersedes its contract IDs. The three P0 defects below were
found by review of REV5. Integration-round finding F1 (partial receptor pocket
subset could reach `PASS`/`PRIMARY`) is also fixed inside the same contracts.

## 1. P0-1 — correspondence success no longer implies a shared frame

REV5 set `reference_frame_status = SHARED_COMPLEX_FRAME` whenever a
correspondence `resolved` existed. Atom correspondence proves which atoms
match, not that ligand and reference share one coordinate system.

REV6 separates the two:

- `r7_correspondence_contract.py` adds an explicit evidence block
  (`FRAME_EVIDENCE_CONTRACT = "r7-1b6-frame-evidence/1.0.0"`):
  `make_frame_evidence(...)`, `validate_frame_evidence(row, ...)` and the
  `FrameEvidence` result. Row columns (`FRAME_EVIDENCE_COLUMNS`, written after
  `reference_frame_status` in `ROW_COLUMNS`):

  ```
  frame_source, frame_evidence_contract, frame_evidence_kind,
  frame_coordinate_frame, frame_complex_sha256, frame_freeze_sha256,
  frame_fixture_id, frame_evidence_sha256
  ```

  Two declared kinds are accepted:
  - `FROZEN_COMPLEX_FREEZE` / `FROZEN_COMPLEX_PDB` / `CARTESIAN_FROZEN_COMPLEX`
    — a real run must carry the frozen complex SHA-256 and the freeze SHA-256;
    they are compared with the expected values from the complex freeze
    (`expected_complex_sha256`, `expected_freeze_sha256`). A row without
    provenance, with a blank hash, or with a hash that does not match the
    freeze is rejected (`FRAME_EVIDENCE_MISSING` / `FRAME_EVIDENCE_MISMATCH`).
  - `SYNTHETIC_FIXTURE` / `SYNTHETIC_FIXTURE` — synthetic rows only; requires a
    non-empty `fixture_id`.

  `frame_evidence_sha256` is a canonical digest over kind, source, coordinate
  frame, complex SHA, freeze SHA and fixture id. Any edit to those fields
  without recomputing the digest is `FRAME_EVIDENCE_CONTRADICTORY`. Unknown
  kind/source, contradictory kind/source pair, unknown status constant,
  `ASSUMED_SHARED` and empty evidence are all rejected. `validate_frame_evidence`
  returns `SHARED_COMPLEX_FRAME` only when every required field is present,
  well-formed, mutually consistent and (for frozen rows) matches the expected
  freeze provenance.

- `evaluate_row` validates the complex row's `frame_evidence` and writes
  `reference_frame_status = validate_frame_evidence(...).status` plus the
  evidence columns. The status it writes is fail-closed: absent, blank,
  contradictory, tampered or mismatched evidence can never produce
  `SHARED_COMPLEX_FRAME`; correspondence success itself never contributes to
  the frame status.

## 2. P0-2 — PRIMARY requires the full conjunction

`r7_selection_rules.decide()` now gates `PRIMARY` on **all** of:

1. row role is `numbered_candidate` and row `status == "PASS"`;
2. `metric_contract == CORRESPONDENCE_CONTRACT` (imported from
   `r7_correspondence_contract`, never duplicated), exact equality;
3. `correspondence_status` is exactly one of the shared status constants
   (`UNIQUE_MAPPING`, `SENSITIVITY_AMBIGUOUS`, ...; `SHARED_REFERENCE_FRAME` is
   aliased to `correspondence.SHARED_COMPLEX_FRAME`);
4. `reference_frame_status` plus the frame-evidence columns pass
   `validate_frame_evidence` and equal `SHARED_COMPLEX_FRAME` — the row's
   claimed status is re-derived from the evidence columns, so a row that only
   *claims* `SHARED_COMPLEX_FRAME` without valid evidence is rejected;
5. enumeration evidence passes section 3;
6. `pocket_status == "SUBSET_VERIFIED"` (the F1 gate below).

Any failure above yields `EXCLUDED_REFERENCE_FRAME_EVIDENCE` (with flag
`REFERENCE_FRAME_EVIDENCE_MISSING`) or `UNIQUENESS_UNVERIFIED` and never
`PRIMARY`. Missing, blank, contradictory, tampered or mismatched rows are
rejected; statuses like `UNIQUE`, `unique_mapping`, `RESOLVED`,
`ASSUMED_SHARED` are not accepted as status constants. Contract IDs are
compared by exact equality only.

`SelectionSummary` gained `frame_evidence_contract`.

### F1 — receptor-pocket evidence is required for PASS / PRIMARY

An independent integration finding showed a partial receptor pocket
(`pocket_status == "PARTIAL_SUBSET"`) still reached `PASS` and `PRIMARY`:

- `tools/r7/run_coordinate_correspondence.py` now fails every pocket status
  other than `SUBSET_VERIFIED` (`PARTIAL_SUBSET`, `NOT_SUBSET`, and any
  blank/unknown/corrupt value from a tampered `pocket_overlap` result):
  `status = "FAILED"` and `detail = "pocket <status> (<fraction>% matched)"`.
  Only `SUBSET_VERIFIED` keeps `status = "PASS"`.
- `r7_selection_rules.decide()` requires `pocket_status == "SUBSET_VERIFIED"`
  (constant `POCKET_SUBSET_VERIFIED`) before `PRIMARY`; a missing, blank,
  unknown, wrong-case, `PARTIAL_SUBSET` or `NOT_SUBSET` value returns
  `EXCLUDED_POCKET_EVIDENCE` with flag `POCKET_EVIDENCE_INVALID`. This holds
  even for a tampered row that claims `status == "PASS"`.

Contract IDs remain `r7-1b6-*` (the gate is part of the REV6 fail-closed
correction).

## 3. P0-3 — enumeration evidence is literal and numeric-strict

REV5 only blocked `exhaustive == "false"`. REV6:

- `UNIQUE_MAPPING` is allowed only when `exhaustive` is exactly the literal
  `"true"`; `""`, `"TRUE"`, `"True"`, `"yes"`, `"1"`, `" true"`, `"true "`
  and a missing column all yield `UNIQUENESS_UNVERIFIED`
  (flag `UNIQUENESS_EVIDENCE_INVALID`).
- `visited` and `total` must be bare non-negative decimal integers (a
  `_strict_int`; `"abc"`, `"-1"`, `"1.0"`, `""` are rejected). Both must be
  positive (zero fails closed with a "zero candidates" reason) and a complete
  enumeration must have examined exactly the total: `visited == total`.
  A row with `visited != total` fails closed to `UNIQUENESS_UNVERIFIED`
  (reason `visited (x) != total (y)`) even when `exhaustive == "true"`.
- `best` is required, finite (`_strict_float`) and non-negative. `second` and
  `gap` may be blank (documented meaning: infinity / no second candidate);
  blank is the only accepted non-numeric value. Non-blank values must be
  finite, non-negative and `second >= best` (within 1e-9).
- The runner's TSV formatter now writes `""` for non-finite `second`/`gap`
  instead of `"inf"`, so a legitimate `PRIMARY` row can round-trip and be read
  by `decide()` without being rejected.

### Count semantics reconciliation (important)

The correspondence contract reports `row["visited"] = candidates_examined` =
the number of **chemically admissible** views (graph-automorphism preserving),
while `total` is the raw permutation count (product of element-class
factorials). Pinned by
`tests/unit/test_r7_independent_correspondence_contract.py:285` and `:170`
(benzene: 12 examined of 720 total). Consequences:

- 16-atom asymmetric carboxylate: `visited=2, total=2, exhaustive="true"` →
  accepted as `PRIMARY` (`synthetic-carboxylate-16-asymmetric`).
- 29-atom asymmetric carboxylate: `visited=2, total=12, exhaustive="true"`,
  `UNIQUE_MAPPING` → the selection contract fails closed to
  `UNIQUENESS_UNVERIFIED` (the 2/12 decision and its reason are verified in
  `r7-evidence/r7-1b6/verification.json`). Symmetric 16/29-atom cases are
  `AMBIGUOUS_MAPPING` → `SENSITIVITY_MAPPING_AMBIGUOUS`.
- The independent selection tests (`tests/unit/test_r7_independent_selection_rules.py:161-168`)
  pin the `visited (2) != total (3)` message; REV6 follows that rule exactly.
  Real runs will therefore report any graph-filtered `UNIQUE_MAPPING` row as
  `UNIQUENESS_UNVERIFIED`; this is deliberate fail-closed behaviour, not a
  silent pass. No real CASF row was re-run in REV6.

## 4. Runner / round-trip contract

`ROW_COLUMNS` is 34 columns:

```
target, file, role, status, detail, ligand_status, ligand_key,
metric_contract, aligned_conformer_rmsd, docking_rmsd_to_reference,
reference_frame_status,
frame_source, frame_evidence_contract, frame_evidence_kind,
frame_coordinate_frame, frame_complex_sha256, frame_freeze_sha256,
frame_fixture_id, frame_evidence_sha256,
best, second, gap, visited, total, exhaustive, candidates, pocket_status,
pocket_fraction, unit_status, mapping_sha256, atoms, correspondence_status,
graph_scope, copy_status
```

The TSV writer → reader → `decide()` round-trip is verified with and without
frame evidence (`r7-evidence/r7-1b6/verification.json`, `tsv_roundtrip`):
34-column header contains all frame columns, the with-evidence row re-reads as
`reference_frame_status=SHARED_COMPLEX_FRAME` and `PRIMARY`, the
without-evidence row re-reads as `EXCLUDED_REFERENCE_FRAME_EVIDENCE`.

`--preflight-only` still runs manifest/freeze/loader/isolation checks without a
claim and prints:

```json
{"status":"PREFLIGHT_OK","contracts":{
  "run":"r7-1b6-run/3.0.0",
  "correspondence":"r7-1b6-correspondence/1.0.0",
  "complex_freeze":"r7-1a3b-correspondence/1.0.0",
  "frame_evidence":"r7-1b6-frame-evidence/1.0.0"}}
```

## 5. Verification (synthetic only)

`r7-evidence/r7-1b6/`:
- `verification.json` / `verification.md` — 43 synthetic cases, verdict
  VERIFIED (43/43; 4 PRIMARY, 29 fail-closed): 16/29-atom symmetric/asymmetric
  carboxylates, atom-order permutation, rigid translation/rotation (37°,
  (11,-7.5,3.25)), budget exhaustion (`max_candidates=1`), element-only
  perfection, valid/missing/blank/contradictory/tampered/assumed/frozen-without
  provenance frame evidence, malformed exhaustive strings (empty, "false",
  "TRUE", "yes", trailing space, missing), non-numeric/negative/decimal/zero
  visited and total, `visited < total` (1/5 and 2/12) and `visited > total`
  (13/12), non-numeric/negative best/second/gap, and the F1 pocket-evidence
  gate (`SUBSET_VERIFIED` control, `PARTIAL_SUBSET`, `NOT_SUBSET`, blank,
  unknown, wrong-case and absent `pocket_status`).
- `verification.rows.tsv` — the evaluated synthetic rows.
- `FILE-SHA.tsv`, `tests.log` — hashes and the R7 regression log.

New tests: `tests/unit/test_r7_1b6_contract.py` (55 tests) covering P0-1/P0-2/
P0-3, F1 pocket evidence (runner partial/corrupt pocket → not `PASS`, selection
gate on forbidden/missing `pocket_status`), the TSV round-trip with frame
columns, `--preflight-only` contract report, and the static verification tool.
Existing R7 tests were updated only for the new contract IDs/frame/pocket
evidence: `tests/unit/test_r7_1b_selection_rules.py`,
`tests/unit/test_r7_1b3_correspondence_contract.py`,
`tests/unit/test_r7_1b4_runner_contract.py`. Agent C's independent files were
not edited.

Test result: `python3 -m pytest tests/unit/test_r7_1b*.py
tests/unit/test_r7_1a3b*.py tests/unit/test_r7_1b2*.py -q` → **129 passed**;
`tests/unit/test_r7_independent_*.py` → **275 passed** (0 failed; Agent C's
files were not edited).

## 6. Not changed / HOLD

No real CASF input loaded or deserialised, no coordinate recomputation, no
NativeScorerV1 call, no minimisation/docking/scoring, no production activation,
no commit/merge/push. REV2–REV5 evidence is kept unchanged. Cumulative
NativeScorerV1 calls: 104. Legacy rows (370) are not re-derived in REV6.
