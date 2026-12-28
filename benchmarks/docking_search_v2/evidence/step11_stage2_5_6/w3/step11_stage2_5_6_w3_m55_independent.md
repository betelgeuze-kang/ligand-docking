# Stage 2.5.6 W3 — M55 Independent Recomputation (Integrity Verified, Scientific Approval Blocked)

- Status: `INTEGRITY_VERIFIED_PRODUCTION_APPROVAL_BLOCKED`
- Integrity: `PASS_INDEPENDENT_RECOMPUTATION`
- Scientific approval: `BLOCKED` (production approval emitted: `False`)
- Panel: `stage2_5_5_w2_independent_multiposition_v1` (M55 independent panel, reported separately from old 48-pair panel)
- Generated (UTC): `2026-12-28T03:25:30.223006+00:00`

## Pinned W2 contract
- W2 pre-registration commit: `0f0bd68e70b773014c40ff54db65a6381bfcd534`
- W2 submission commit: `b88c064406327c8b1d4f8b048be3d5b64ab664b9`
- W2 pre-registration SHA-256: `0e5daf5238b325b59cf54f610d47606be7395f7ea1591aace096a5614880726a`
- W2 column comparison: 17 pair rows/799 fields; 134 position rows/5896 fields; max diff 0.0

## Independently recomputed M55 denominators
- Pairs: 17; PDBs: 21; unique unordered structure pairs: 13
- Site combinations total: 134; selected: 104
- Rule/gate pass: 15; expected-label match: 13
- Actual failures: M55_N03, M55_U01
- M05: 2/12 supported/selected; M06: 1/6 supported/selected
- Ambiguity controls: M55_A01, M55_A02 reuse one 4LUF-4LUH structure pair with distinct target ligands LMR, MLI; prior reference records: 4775; exact matches: 0; ambiguity controls do not replace the old panel's 0/2.

## Separation from old panel and preserved invariants
- Old 48-pair panel: 40/48 pass; old31 failures: N_10, N_15, P_02, P_03; prior17 failures: A_01, A_02, N_03, S_03; old evidence SHA: `4d8c6a09b938677a0556587baf48f96d24ad76298450058b4b5366de3ccfee01`
- M55 pair ledger uses composite key `(panel_id, pair_id)` and position ledger uses `(panel_id, pair_id, pair_position_id)`; rows are never merged into the old 48-pair ledger.
- Preserved invariants: official K=101, roster 293, corrected clear 198, structural/PB pass 82, clear+PB 37, 4HP7 UNKNOWN kept.
- G4_STATUS=BLOCKED, G6_STATUS=BLOCKED, R4.1 entry/new criterion application unauthorized; sealing/training/inference/docking remain False.

## Synthetic isolation and approval gate
- Synthetic positive fixture: `PASS_SYNTHETIC_REVIEW_ONLY`; isolated: `True`; production evidence: `False`
- Production/scientific approval: `BLOCKED` (no authorized external scientific acceptance record for a real panel; W3 independent recomputation is integrity evidence, not scientific approval; G4_STATUS=BLOCKED and G6_STATUS=BLOCKED; R4.1 entry and new criterion application remain unauthorized)

## Evidence files
- JSON: `step11_stage2_5_6_w3_m55_independent.json`
- Position ledger TSV (134 rows): `step11_stage2_5_6_w3_m55_position_ledger.tsv`; canonical SHA-256: `28940b436d06923fe4fe516e8dd5f139411288a615e108a2229299dc965c0e07`
- Pair ledger TSV (17 rows): `step11_stage2_5_6_w3_m55_pair_ledger.tsv`; canonical SHA-256: `97f95b94a3d92b053131083604a3d3ea929a9ee360bd5d7b6976eda297168d45`
- Manifest: `step11_stage2_5_6_w3_m55_manifest.json`
- Local large-data root: `~/.betelgeuze/benchmarks/step11_stage2_5_6/w3` (relative alignment files and local manifest; no absolute host paths in committed evidence).

## Verification commands
- `python3 benchmarks/docking_search_v2/step11_stage2_5_6_w3_m55_independent.py --check`
- `python3 -m pytest -q tests/unit/test_step11_stage2_5_6_w3_m55_independent.py`

## Integrity vs scientific acceptance
Integrity verification success (independent raw recomputation, W2 column agreement, pinned provenance, manifest and tamper resistance) is deliberately separated from scientific approval. Scientific approval remains BLOCKED.
