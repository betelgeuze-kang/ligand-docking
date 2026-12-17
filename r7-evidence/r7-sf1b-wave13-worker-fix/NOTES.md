# r7-sf1b-wave13-worker-fix

Wave 13 MAIN — resolution evidence for `PRODUCT-WORKER-BUG-001`. This is a
product-code bug fix and a synthetic unit regression test only. No scorer,
native worker, docking, minimization, or evaluation was executed.

## Bug

`external_real_scorer_worker.py` compared
`canonical_system_sha256(ligand)` with `context.ligand_system_sha256`.
Product `ExternalScoringContext` does not define that attribute; it defines
`ligand_topology` (with `system_sha256`) and
`ligand_partial_charges_sha256`. Any worker request reaching the check raised
`AttributeError` before scoring.

## Fix

- Added `_validate_context_ligand_identity(ligand, context)` at
  `betelgeuze_engine_v2/docking/external_real_scorer_worker.py:340`.
- The check now compares `canonical_system_sha256(ligand)` with
  `context.ligand_topology.system_sha256` and fails closed with
  `WORKER_CONTEXT_MISMATCH` (`:350`).
- The call site at `:1321` uses the helper. The separate authority check at
  `:678` is unchanged.
- Added regression test
  `test_ligand_context_identity_uses_product_topology_digest` at
  `tests/unit/test_r7_independent_wave7_worker.py:789`. It also supplies a decoy
  `ligand_system_sha256` attribute to prove the worker no longer reads it.

## Verification

- Source SHA-256: `247c076f4359cdd7b3837d5bed031d2a99a0e5e319c38d4270b78019c4a75779`
- Test SHA-256: `f016d1fa582bcb00e0b082f76aa0dbc78c9a6b62d4c128e8a0ecfba35854e080`
- Command: `python3 -m pytest tests/unit/test_r7_independent_wave7_worker.py -q`
- Result: **45 passed** (log: `pytest.log`).

Scorer calls: 0. Worker invocations: 0. Evaluator calls: 0 added (cumulative
104 unchanged). SF-1B reentry remains HOLD; SF-1C scoring remains
NOT_AUTHORIZED.
