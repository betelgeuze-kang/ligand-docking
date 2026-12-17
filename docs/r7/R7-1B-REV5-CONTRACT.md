# R7-1B REV5 — static correction of the runner/eligibility contract

Status: **static source correction + synthetic tests only; no real input re-run**
Contracts:
- correspondence calculation: `r7-1b5-correspondence/1.0.0`
- selection rules: `r7-1b5-selection-rules/1.4.0`
- runner: `r7-1b5-run/3.0.0`
- input freeze (unchanged): `r7-1a3b-correspondence/1.0.0`

## 1. P0-1 — input freeze and calculation contracts separated

`tools/r7/run_coordinate_correspondence.py` now keeps
`COMPLEX_FREEZE_CONTRACT = "r7-1a3b-correspondence/1.0.0"` for the frozen
complex inputs and `COMPLEX_CONTRACT = r7_correspondence_contract.CONTRACT_ID`
(`r7-1b5-correspondence/1.0.0`) for the new calculation. Preflight validates the
freeze with the freeze contract only; original freeze files and SHAs are not
modified.

`--preflight-only` runs manifest, freeze, loader-identity and isolation checks
without claiming a run id, and prints the three contracts
(`run`, `correspondence`, `complex_freeze`) as JSON.

## 2. P0-2 — row schema carries the metric contract

`ROW_COLUMNS` now stores, per row:

```
target, file, role, status, detail, ligand_status, ligand_key,
metric_contract, aligned_conformer_rmsd, docking_rmsd_to_reference,
reference_frame_status, best, second, gap, visited, total, exhaustive,
candidates, pocket_status, pocket_fraction, unit_status, mapping_sha256,
atoms, correspondence_status, graph_scope, copy_status
```

`evaluate_row` writes `metric_contract = r7-1b5-correspondence/1.0.0` for every
computed row. `derive_selection_rules.py` therefore classifies new rows as new
contract rows instead of `LEGACY_DIAGNOSTIC`.

`r7_selection_rules.decide()` reads the new fields
(`docking_rmsd_to_reference`, `reference_frame_status`, `gap`) with fallback to
the previous `docking_rmsd_angstrom`/`mapping_gap_angstrom` names.
`r7_selection_rules.CORRESPONDENCE_CONTRACT` is imported from the calculation
module, so the two modules can no longer drift apart.

## 3. P0-3 — frame gate and copy selection removed

- No 3 Å eligibility gate: the aligned conformer RMSD (Kabsch, `best`) and the
  docking RMSD to the reference frame (`docking_rmsd_to_reference`) are stored
  separately. A far pose is a valid evaluation candidate; a docking offset above
  1 Å only sets `FRAME_OFFSET_DIAGNOSTIC`.
- `reference_frame_status` is `SHARED_COMPLEX_FRAME` because both ligand and
  reference residue are expressed in the one frozen complex coordinate system;
  any other value sets `REFERENCE_FRAME_EVIDENCE_MISSING` and fails closed.
- Multi-copy ligand ambiguities are no longer resolved by coordinates: the row
  gets `status=AMBIGUOUS`, `ligand_status=AMBIGUOUS`, `copy_status=AMBIGUOUS`,
  `ligand_key=''`; the rules classify it as `COPY_EQUIVALENCE_UNVERIFIED`.
  The 4ivc numbered candidates (71 rows) stay `COPY_EQUIVALENCE_UNVERIFIED`.

## 4. Exhaustive semantics

`summarize_samples` raises `ValueError("visited exceeds total candidate
assignments")` when `visited > total`, and sets `exhaustive = (visited == total)`.
A partial enumeration yields `UNIQUENESS_UNVERIFIED`; a row that claims
`UNIQUE_MAPPING` with `exhaustive == "false"` is also downgraded to
`UNIQUENESS_UNVERIFIED` by the rules (fail-closed).

## 5. Verification (synthetic only)

`r7-evidence/r7-1b5/`:
- `verification.json` / `verification.md` — 16/29-atom symmetric/asymmetric,
  budget exhaustion, element-only, atom-type pollution, invalid inputs.
- `eligibility.rows.tsv`, `summary.json`, `summary.md`, `legacy-audit.json` —
  re-derived from the stored legacy 370 rows (contract change only, no new run):
  primary 0, legacy 289, copy 71, alias 10.
- `tests.log` — R7 regression union.

New tests (in `tests/unit/test_r7_1b4_runner_contract.py`):
TSV writer → re-read → `decide()` PRIMARY round trip; far pose at 5 Å passes and
is flagged; multi-copy ligand is never resolved by coordinates; element-only
result stays sensitivity; freeze/calculation contracts differ; `visited > total`
raises; `--preflight-only` reports the three contracts and aborts without claim.

## 6. Not changed / HOLD

No real CASF re-deserialisation, coordinate recomputation, NativeScorerV1 call,
minimisation, docking, production activation, commit or push. Legacy evidence
(REV2–REV4) is kept unchanged. Cumulative evaluator calls: 104.
