# Step 11 Stage 1.1 — W1 G4 Qualification Evidence (Remediation Only)

- **Stage**: `STEP11_STAGE1_1_REMEDIATION_ONLY`; base `5c5f2cd2886a65daba54ff5ed491f090d33a4410`; day0 `e60d50720085af3383709285f4a5e9303fa88fa1`; worker/code commit `6571bc9d4a50cb72af168fe82676b5ac68b37f4b`
- **Claim flags**: all `False` `{"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false}`
- **G4_TIER_A_STRICT**: **`BLOCKED`** (pass=`False`); failed checks `['binding_site_coverage_not_verified_3d_complete', 'tier_a_eval_min_n_not_met']`
- **Tier-A independent_eval counts**: `{"Kd": 1, "Ki": 4}` (max `4`, required >= `200`)
- **Binding-site 3D coverage status**: `PARTIAL_3D_SITE_UNVERIFIED`
- **G4_TIER_B_RELAXED**: diagnostic only; promoted=`False`; eval counts `{"Kd": 1, "Ki": 6}`
- **Zero-torch / GPU**: torch imported=`False`, GPU jobs=`0`; no training/R4/Sealed-R5 runs/surrogate/version bump/push

## Dynamic G4 verdict (no hardcoded True)

- Checks: `{"binding_site_coverage_verified_3d_complete": false, "leakage_audit_executed": true, "license_cleared": true, "license_rejected_leaked_zero": true, "mmseqs_attestation_ok": true, "retained_leakage_zero": true, "tier_a_eval_min_n_met": false, "unified_split_audit_pass": true, "unified_split_violations_zero": true}`
- Failed checks: `['binding_site_coverage_not_verified_3d_complete', 'tier_a_eval_min_n_not_met']`
- Blocking reasons: `["Binding-site 3D coverage status is 'PARTIAL_3D_SITE_UNVERIFIED', not 'VERIFIED_3D_COMPLETE'.", "Tier-A independent_eval counts {'Kd': 1, 'Ki': 4} do not satisfy max >= 200 (max=4)."]`
- License cleared: `True`; real MMseqs2 leakage audit executed: `True`; retained leakage zero: `True`; binding site status: `PARTIAL_3D_SITE_UNVERIFIED`

## License raw audit

- BindingDB archive `/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/BindingDB_BindingDB_Articles_202612_tsv.zip` sha256 `46d8c7b8f576399a8279f54d9b69f11a2eb2be774ceb2a855189ac6eeb400669` bytes `18273207` sidecar match `True`
- Raw rows `93709`: allowed `93023`, rejected `686`, raw source counts `{"ChEMBL": 426, "Curated from the literature by BindingDB": 93023, "Taylor Research Group, UCSD": 260}`
- Retained checks: endpoint records `2627` non-whitelisted `0`; clean groups `71` backed records `83` non-whitelisted `0`; cleared=`True` rejected_leaked=`0`

## MMseqs2 attestation

- ok=`True`; ready marker `/tmp/step11_stage1/mmseqs_ready.json` present=`True`; binary `/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs` sha `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7` matches receipt=`True`; release `15-6f452`=`True`
- Stages: `{"g4_clean_seq_self_align_v2": {"ok": true, "output_sha256": "b6dca6ab3c8a17ef1521e1cc1297b2894f1daa056ecf7b4c53cd975acbe9a45a", "query_count": 33, "target_count": 33}, "g4_clean_seq_self_components": {"ok": true, "output_sha256": "fc32ed5decf7745368ffa5bf2623ea9fbf74409c3454e9927ac2240bd20ee04f", "query_count": 33, "target_count": 33}, "g4_vs_prior_align_e10": {"ok": true, "output_sha256": "cf87c9d54652f102e39b5030f2e1df580e23106724f4add777cebe24db87508a", "query_count": 123, "target_count": 3454}, "rr7_train_vs_eval": {"ok": true, "output_sha256": "dba117995f14ff01e8828dbd0009297e31987867a0d45346ef13845913fa5ecd", "query_count": 2853, "target_count": 632}}`

## Unified single-pass multi-modal splits v2

- Manifest: `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_g4_unified_splits_v2.json` sha256 `afb2d75d5d7216d194c74ad944f164005fda57c416ea8ca2d6693ed67dab1957` bytes `315489`
- Clean groups `71`; unique sequences `33`; modal components `20`; unified components `19`; typed edge counts `{"binding_site": 49, "ligand_ecfp4_tanimoto": 15, "ligand_exact_inchikey": 15, "ligand_exact_smiles": 15, "sequence_full_chain": 243}`; PDB-overlap unification constraint edges `4`
- Split counts `{"calibration": 5, "dev": 12, "independent_eval": 12, "train": 42}`; audit pass=`True`; violations total=`0`; split pairs checked=`6`
- Cross-split audit counts: `{"binding_site_overlap": 0, "group_id_split_conflict": 0, "ligand_ecfp4_tanimoto_overlap": 0, "ligand_exact_canonical_smiles_overlap": 0, "ligand_exact_inchikey_overlap": 0, "pdb_id_overlap": 0, "record_schema_violation": 0, "sequence_component_overlap": 0, "unresolved_edge_violation": 0}`
- 3UFU/4CX3 same split=`True`; 3UFV/4CX4 same split=`True`
- Old Stage 1 manifest sha256 `bcc12c23c836ab4ef35de197969048504c12ee8a9e59b291e66298b4dfd0aa25` (unchanged from expected=`True`)

## RR7 re-audit (honest FAIL / INCOMPLETE)

- Audit file: `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_1_w1_rr7_audit.json` sha256 `77a5277ebc85a93e6866c9e5b044683d59116a07dfc094938254816852af188b` bytes `1296198`; verdict **`FAIL`** complete=`False`
- Span full-chain `597` vs legacy alnlen `611`; identical sequence-hash pairs `31`; gap-inflated `{"definition": "alnlen > qlen or alnlen > tlen", "fident_ge_0_30": 70, "legacy_full": 63, "legacy_full_and_span_full": 63, "span_full": 63, "total": 274}`; total hits `73041`; local fident>=0.30 `54559`
- Chain-role breakdown 597 pairs: `{"pairs_at_least_one_side_actual_contacting": 207, "pairs_both_non_contact_or_auxiliary": 0, "pairs_both_roles_actual_contacting": 16, "pairs_both_unknown_role": 390, "pairs_total": 597, "pairs_with_any_mixed_role_sequence": 42, "pairs_with_any_unknown_role": 581, "query_role_target_role_matrix": {"ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN|ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN": 16, "ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN|UNKNOWN_NO_3D_LOCAL": 3, "UNKNOWN_NO_3D_LOCAL|ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN": 188, "UNKNOWN_NO_3D_LOCAL|UNKNOWN_NO_3D_LOCAL": 390}, "unique_query_sequence_role_counts": {"ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN": 8, "UNKNOWN_NO_3D_LOCAL": 301}, "unique_query_sequences": 309, "unique_target_sequence_role_counts": {"ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN": 57, "UNKNOWN_NO_3D_LOCAL": 128}, "unique_target_sequences": 185}`
- Ligand audit: exact IK overlap `170`; exact canonical SMILES overlap `170`; ECFP4 >=0.85 pairs `453`; max Tanimoto `1.0`; LIT full library `UNKNOWN_NOT_RE_EXECUTED_IN_RR7`

## Funnel 2,616 -> 577 sequence-matching diagnostic

- Exact: records with ligand match `2616`; without ligand match `11`; verified after sequence check `577`; no verifying match `2039`
- Verified exact-any `205`; containment-only `372`; mismatch occurrence categories `{"not_exact_or_containment_both_ge_20aa": 64397, "pdb_polymer_entities_all_lt_20aa": 274}`
- Approximate sample size `200` categories `{"near_ge_0.9_5mer_containment": 34, "related_0.6_0.9_5mer_containment": 10, "unrelated_lt_0.3_5mer_containment": 150, "weak_related_0.3_0.6_5mer_containment": 6}` (clearly approximate, not exact)

## Honest gaps

- G4_TIER_A_STRICT stays BLOCKED dynamically: binding_site_3d_coverage_status='PARTIAL_3D_SITE_UNVERIFIED' (116/123 candidate target sequences covered; prior-side 3D contact reference sets 0/5084 extracted) and max Tier-A independent_eval count is below 200.
- Unified v2 components include a transparent PDB-ID-overlap unification constraint (shared verified PDB ID 3h0a between two groups) because PDB-ID overlap is not one of the five frozen typed edge labels; final split audit has 0 PDB/IK/SMILES/ECFP4/sequence/site overlaps across all 6 split pairs.
- RR7 verdict FAIL/INCOMPLETE: span full-chain >=0.30 pairs 597 (legacy 611), identical sequence-hash pairs 31, gap-inflated 63 (all span-full); earlier locked audit max 0.299401 uses a restricted reference population and cannot be reconciled without its exact definition; R3.5 not invalidated.
- RR7 chain-role separation is limited to locally present 3D structures (459 candidate CIFs + 300 Sealed-R3/R4 local cases; train R3.5 0 local); 581/597 span pairs include at least one UNKNOWN_NO_3D_LOCAL sequence. Not all 597/611 pairs are confirmed ligand-binding target leaks.
- RR7 ligand-level audit covers cached cohort ligand InChIKeys/RCSB nonpolymer descriptors (including common solvents/buffers/ions/metabolites/cofactors); LIT-PCBA full 1,565,523-row library was NOT re-scanned in RR7 and remains UNKNOWN.
- Funnel 2,616 -> 577: 2,039 records fail strict sequence verification; exact mismatch occurrence categories and an approximate 200-record near-match sample are reported (near-match sample suggests false-rejection risk from construct/isoform/mutation differences; sample estimates are approximate).
- Bindingsite 3D coverage remains PARTIAL_3D_SITE_UNVERIFIED; 7 candidate target sequences lack contact sets and are fail-closed flagged in Stage 1 leakage flagging.
- No new downloads, no GPU, no Torch, no training, no Sealed-R5 docking/inference/RMSD, no surrogate -e_v040, no version bump, no push/PR/tag; original Stage 1 manifest/evidence untouched (sha256 recorded).
