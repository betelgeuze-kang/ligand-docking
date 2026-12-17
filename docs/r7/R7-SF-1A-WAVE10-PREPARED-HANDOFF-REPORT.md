# R7-SF-1A Wave 10 — prepared-artifact handoff report (MAIN)

Status: `COMPLETE_SYNTHETIC` (actual CASF load / molecule preparation / native
scoring / docking / minimization remain HOLD; evaluator calls 0, cumulative 104).

## Scope

Wave 10 goal (per review m07119): deliver SF-1A-prepared molecules to SF-1B
without reopening original input files, using saved serialized artifacts only.

## Agent A — molecule serialization

- `betelgeuze_engine_v2/docking/r7_sf1a_molecule_artifact.py`,
  contract `r7-sf1a-molecule-artifact/1.0.0`:
  `topology.json` + `coordinates.npy` (float64 C-order, Å) + `record.json`;
  explicit H, H-parent map, bond order, formal charge, aromaticity,
  hybridization, chirality, receptor residue identity; strict digest checks,
  no pickle.
- 19 synthetic unit tests pass; evidence
  `r7-evidence/r7-1gpk-molecule-serialization-w10/` (manifest 8/8 PASS).
- Doc: `docs/r7/R7-SF-1A-MOLECULE-SERIALIZATION.md`.

## Agent B — artifact store and reconstruction

- `betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py`:
  complete `sf1a-run/` layout, deterministic `artifact_manifest.json`,
  atomic writes with overwrite refusal, per-candidate statuses, failure ledger,
  `load_sf1a_run()` reconstructing receptor/reference/ligand records and
  `molecule` objects from artifacts only; incomplete/tampered manifests rejected
  (`ARTIFACT_MANIFEST_INCOMPLETE` / `ARTIFACT_MANIFEST_INVALID`).
- Runner addendum (`r7_1gpk_preparation_runner.py`, section 11) records the
  artifact manifest and marks partial runs incomplete.
- 45 related tests pass; evidence `r7-evidence/r7-1gpk-artifact-store-w10/`
  (manifest 10/10 PASS).
- Doc: `docs/r7/R7-SF-1A-ARTIFACT-STORE.md` (+ runner doc addendum).

## MAIN — SF-1B reentry and context binding

- `tools/r7/run_sf1b_prepared_reentry.py`: consumes `sf1a-run/` only, never
  opens CASF/PDB/SDF; verifies manifest + molecule artifacts; rebuilds
  `AllAtomSystem`s; calls `build_prepared_run_context`; writes contract
  `r7-sf1b-reentry/1.0.0` output (`PREPARED_CONTEXT_ONLY`, `scorer_called=false`,
  `evaluator_calls=0`), exit 2 on validation failure, never overwrites `--out`.
- `r7_sf1b_prepared_context.py`: identity verification for receptor/reference/
  ligand (coordinates float64 digest, topology digest, formal charges, atom
  order, provenance, PDB residue identity); PDB residue name is preserved when
  present; same-atom-count ligand/receptor/reference swaps rejected.
- `r7_sf1b_prepared_run.py`: `build_prepared_run_context` → 4 proposal
  identities + native worker serialization dry-run.
- 4 MAIN tests pass (`tests/unit/test_r7_sf1b_prepared_reentry.py`).
- Approval draft REV3 + pins bundle
  `r7-evidence/r7-parallel-integration-w10/approval-pins.json`
  (generator `tools/r7/freeze_sf1a_wave10_pins.py`, contract
  `r7-sf1a-approval-pins-w10/1.0.0`).

## Agent C — independent QA

- Final-CLI matrix 11/11 PASS and identity suite 12/12 PASS (23 independent
  tests); static/contract audit 16/16 PASS; evidence
  `r7-evidence/independent-review/wave10/` (28 files PASS).
- Required matrix covered: new-process reconstruction after source removal;
  coordinate 1-bit, bond-order, formal-charge, H-parent tampering; equal-atom
  ligand/receptor swap; reference coordinate change; partial/incomplete
  manifest rejection; native scorer calls 0.
- QA found and MAIN fixed four product defects: manifest target lookup,
  `BoundPreparationSet.candidate_ids`, `SF1BContextError.message`, and PDB
  residue-name override (`REC`). All re-verified PASS.
- Doc: `docs/r7/R7-INDEPENDENT-QA-WAVE10.md`.

## Integration verification

- Union regression: `python3 -m pytest -q tests/unit/test_r7*.py` →
  **1782 passed, 1 skipped** (111.35s).
- Agent manifests validated via `tools/r7/validate_r7_evidence.py`
  (A 8/8, B 10/10, C 28/28; MAIN manifest below).
- Approval pins: complete=true, missing_files=[].
- No real CASF/PDB/SDF opened; no native scorer called; no docking or
  minimization; production defaults unchanged; no commit/merge/push.

## Remaining / next

- Actual SF-1A execution approval (REV3 approval draft remains
  `PENDING_APPROVAL / HOLD`).
- SF-1B actual context run and SF-1C native scoring remain separately
  authorized steps.
