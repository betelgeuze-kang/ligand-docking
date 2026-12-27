# Stage 2.5.1 W1 — ChEMBL Public G4 Affinity Audit

- **Audit status:** `READY_FOR_CENTRAL_REVIEW`
- **G4 status:** `BLOCKED` / `G4_TIER_A_STRICT_PASS=False`
- **Generated:** `2026-12-27T15:44:05Z`
- **Base commit:** `e93e1b2a2` on `codex/step11-s25-w1-g4`

## Bottom line

- Existing contract-eligible Tier-A independent eval count: **Ki=2, Kd=0** (max 2/200; deficit 198).
- New contract-eligible Tier-A groups from ChEMBL: **0** (ChEMBL is CC BY-SA 3.0, rejected by the frozen license whitelist).
- Combined contract-eligible eval counts: Kd=0, Ki=2; **G4 remains BLOCKED** with deficit 198.
- No promotion, sealing, training, docking, model inference, GPU use, or network calls were performed; all claim flags remain false.

## ChEMBL source and extraction

- ChEMBL version `ChEMBL_37` (release 2026-05-01).
- License: **CC BY-SA 3.0** — contract whitelisted: **False**.
- Raw list/source: 51 assays (48 binding B, 3 F excluded), 2,064 activities; accepted strict numeric nM Kd `=` records: **406** ({'Kd': 406}); Ki available: **0**; IC50 rows excluded: **660**.
- Targets: 7; unique ligands: 207; unique assays: 27; documents: 1 (K4DD, DOI `10.6019/CHEMBL3885741`).
- Conditions range (accepted): pH 7.2–7.8, temperature 5.0–35.0 C (all within contract bounds).

## Additional public source admission audit

- Frozen G4 license whitelist allows: BindingDB_direct, RCSB_PDB.
- BindingDB_direct: contract-eligible and already audited in Stage 2.5 baseline (18 clean groups; Tier-A eval Ki=2/Kd=0).
- RCSB_PDB: contract-eligible CC0 3D structures only; provides no affinity values.
- ChEMBL: digest-verified and audited here, but CC BY-SA 3.0 is explicitly rejected by the frozen whitelist, so diagnostic only.
- Verdict: `NO_ADDITIONAL_CONTRACT_ELIGIBLE_PUBLIC_AFFINITY_SOURCE_AVAILABLE_UNDER_FROZEN_WHITELIST`. Any further source requires an explicit contract whitelist amendment.

## Strict ligand + target-chain 3D verification

- Input mapped records: 160/406; mapped ligand InChIKeys: 65; required PDBs: 174 (audited 174, parse errors 0; CIF manifest statuses {'ok': 174}).
- **Valid records: 37**; valid PDB structures: **18**; valid ligand InChIKeys: **18**; invalid records: 369.
- Valid PDB IDs: 1F0R, 1F0S, 1LQD, 1NFY, 2BSM, 2UWD, 5J27, 5J64, 5J82, 5J86, 5J9X, 6ELN, 6ELO, 6ELP, 6EY8, 6EY9, 6EYA, 6EYB.
- Record reason counts: `{'ligand_element_composition_mismatch': 10, 'no_ligand_contacting_chain_sequence_match': 4, 'no_ligand_pdb_mapping': 246, 'no_target_sequence_match_in_cif': 907, 'valid': 37}`.

## Deduplication / conflicts (diagnostic only)

- Input strict-valid records 37 → 18 groups (15 kept, 3 conflict-dropped at log10 nM std > 0.5).
- Conflict groups: CHEMBL-G4GROUP:0174f4242cf603c7, CHEMBL-G4GROUP:9938f9c58d1cc97b, CHEMBL-G4GROUP:b0258cb9e5eae5c7.

## Leakage audit (all kept ChEMBL groups flagged)

- Group count 15; clean groups **0**; flag counts: `{'binding_site_sequence_identity_ge_0.40': 15, 'ligand_ecfp4_tanimoto_ge_0.85_with_prior_cohort': 1, 'ligand_exact_canonical_smiles_match_prior_cohort': 1, 'ligand_exact_inchikey_match_prior_cohort': 1, 'lit_pcba_ligand_scan_not_executed_for_new_chembl_ligand': 15}`.
- Every kept group has binding-site sequence identity >= 0.40 against prior cohorts (query/target contact alignment; contact identity approximately 1.0).
- LIT-PCBA ligand scan status for new ChEMBL ligands is UNKNOWN (not scanned); fail-closed flag present on every group.

## Exposure audit

- Training manifest PDBs: 4269; canonical eval unique PDBs: 815; strict prior G4 scope PDBs: 21548; prior cohort union PDBs: 5084.
- locked_v1 present: **False** (NONE_LOCKED_V1_ABSENT).
- Valid 3D PDBs (18): training 0, eval canonical 1 (2BSM), strict scope 3 (1LQD, 1NFY, 2BSM), historical scratch 1 (2BSM), repo evidence structured mentions 3.
- All mapped PDBs (174): training 0, eval canonical 6 (2BSM, 2V7A, 2WTV, 3E5A, 9TM5, 9TN5), strict scope 49, historical scratch 6, locked_v1 0.
- Audited scratch artifacts: 131; repo evidence artifacts: 72 (paths + SHA-256 in evidence CSV/JSON).

## Contract / gate and critical checks

- Contract SHA-256: `249b3d789d93075ba91353660fc173097c333a3622a5cc3e46968ca19564e87f`.
- Old baseline evidence SHA-256: `8e2923cee8e202514e5e1cbf03ce2b197b0ea76d201d6955932044f9c5c7f58e`.
- Critical checks passed: **True**; errors: `[]`.

## Limitations

- ChEMBL license is the decisive blocker; the frozen G4 whitelist contains only BindingDB_direct and RCSB_PDB, and no additional whitelisted public affinity data source exists without a contract amendment.
- LIT-PCBA raw ligands were not rescanned for new ChEMBL ligands; status is UNKNOWN, fail-closed.
- Only 18 of 65 mapped ligand structures pass strict ligand+target-chain 3D checks; 5 of 7 ChEMBL targets lack any strict-valid record.
- Public ChEMBL affinity data and RCSB PDB structures are not secret held-out evaluation data, even if a source were license-eligible.

## Critical findings

- ChEMBL 37 contains 48 binding assays (51 listed, 3 non-binding excluded) with 2,064 raw activities; strict numeric nM Kd '=' selection yields 406 records across 207 ligands/7 targets/27 assays/1 K4DD document; no Ki rows and 660 IC50 rows are explicitly excluded (no IC50 substitution).
- Strict 3D ligand+target-chain verification (5.0 A contacts, exact ligand formula/heavy atoms, mapped target-chain sequence match) retains 37 records, 18 PDB structures and 18 ligand InChIKeys; 369 records fail closed (246 unmapped, 10 element/formula mismatches, 907 no-sequence-match hit evaluations, 4 no contacting-chain match, plus other-hit counts).
- Dedup gives 18 groups (7 singletons, 6 pairs, 2 triples, 3 quadruples) with 15 kept groups and 3 conflict groups dropped at log10 std > 0.5.
- All 15 kept ChEMBL groups carry binding-site sequence-identity >= 0.40 (contact identity 1.0) against prior cohort constructs, and the 2BSM ligand HUNAOTXNHVALTN is exact in prior Sealed-R3; no ChEMBL group is clean. LIT-PCBA ligand exposure for new ChEMBL ligands is UNKNOWN/not scanned.
- All valid ChEMBL PDBs/records are contract-ineligible: ChEMBL is CC BY-SA 3.0, explicitly rejected by the frozen G4 license whitelist. RCSB PDB 3D evidence is CC0, but affinity provenance fails the whitelist.
- The qualifying contract-eligible Tier-A count remains unchanged at Ki=2 / Kd=0 (max 2 < 200, deficit 198); new contract-eligible count is 0. G4 stays BLOCKED, no promotion/sealing/training is authorized.
- Additional-admitted-source audit: the frozen G4 whitelist allows only BindingDB_direct and RCSB_PDB; BindingDB was already audited in Stage 2.5, RCSB_PDB provides CC0 structures without affinity values, and ChEMBL is explicitly rejected. No additional whitelisted public affinity source was added, so no new contract-eligible eval group can be claimed without an explicit contract amendment.

## Evidence outputs

- `step11_stage2_5_1_w1_chembl_g4_audit.json`
- `step11_stage2_5_1_w1_chembl_g4_audit.md`
- `step11_stage2_5_1_w1_chembl_strict_valid_records.csv`
- `step11_stage2_5_1_w1_chembl_dedup_groups.csv`
- `step11_stage2_5_1_w1_chembl_screening_406.csv`
- `step11_stage2_5_1_w1_chembl_activity_screening_2064.csv`
- `step11_stage2_5_1_w1_chembl_exposure_artifacts.csv`
