# Stage 2.5.6 W3 M56 Independent Verification

- Schema: `step11_stage2_5_7_w3_m56_independent_v1`
- Panel: `stage2_5_6_w2_independent_ambiguity_cross_target_v1`
- Status: `INTEGRITY_VERIFIED_PRODUCTION_APPROVAL_BLOCKED`
- Integrity verification: `PASS_INDEPENDENT_RECOMPUTATION`
- Scientific approval status: `BLOCKED` (production approval remains BLOCKED)

## Recomputed M56 counts

- Pairs: 8 (expected 8)
- PDBs: 16 (expected 16)
- Unique unordered structure pairs: 8
- Site combinations total/selected: 88/88
- Rule/gate pass: 6; expected-label match: 4
- Failures: M56_A02, M56_N01
- UNKNOWN_AMBIGUOUS pairs: M56_A01, M56_A03, M56_P01, M56_P02
- Unique sequences: 15 / 15; duplicate groups: [['9OD1', '9OJ7']]

## Pinned W2 prerequisite and column agreement

- W2 pre-registration commit: `4da9645015788d526658416db2e7c92f1bfa4626`
- W2 submission commit: `fa609dae888336e0934662c78157ac05c1221c32`
- Fixed W1 commit: `e13237da390345bd036bb4d7e83cf05d351318ce`
- Fixed W2 final commit: `fa609dae888336e0934662c78157ac05c1221c32`
- Fixed W3 base commit: `3fb440b00be186bf7fe8e6db7f6cd8e641b1cac2`
- W2 pre-registration SHA-256: `f39f96e3f4d1469cdadef1972dfb40cd3348682799bf554bae1f1b82a15e10c0`
- W2 protocol SHA-256: `8a79c70ce845d87fe9b14ee8e7daa4d51a04ccaed8aa2d9be3e8876bf1bb198e`
- W2 pair rows compared: 8 (fields 376)
- W2 position rows compared: 88 (fields 3872)
- Max absolute numeric difference: 0.0
- Production/scientific approval: `BLOCKED`

## Frozen baselines preserved separately

- Old 48-pair panel independently re-verified: True (40 pass / 8 fail, unchanged)
- M55 panel preserved: True (17 pairs / 21 PDBs / 134 combinations, unchanged)
- M56 shares no PDB, sequence, or unordered structure pair with old48/M55; all M56 reuse flags false.

## Synthetic positive fixture isolation

- Synthetic positive gate passed: True; synthetic only: True
- Production approval gate remains BLOCKED; synthetic rows are absent from production ledgers.

## Verification commands

- `python3 benchmarks/docking_search_v2/step11_stage2_5_7_w3_m56_independent.py`
- `python3 benchmarks/docking_search_v2/step11_stage2_5_7_w3_m56_independent.py --check`
- `python3 -m pytest -q tests/unit/test_step11_stage2_5_7_w3_m56_independent.py`
- `python3 -m ruff check benchmarks/docking_search_v2/step11_stage2_5_7_w3_m56_independent.py tests/unit/test_step11_stage2_5_7_w3_m56_independent.py`

## Evidence artifacts

- `step11_stage2_5_7_w3_m56_independent.json`
- `step11_stage2_5_7_w3_m56_independent.md`
- `step11_stage2_5_7_w3_m56_position_ledger.tsv`
- `step11_stage2_5_7_w3_m56_pair_ledger.tsv`
- `step11_stage2_5_7_w3_m56_manifest.json`
