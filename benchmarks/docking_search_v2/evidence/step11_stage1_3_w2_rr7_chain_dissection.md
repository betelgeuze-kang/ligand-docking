# Step 11 Stage 1.3 W2 — RR7 597 Span-Verified Pairs Root-Cause Dissection

- **Schema:** `betelgeuze.step11_stage1_3_w2_rr7_chain_dissection/1.0.0`
- **Stage:** `STEP11_STAGE1_3_RESEARCH_DISCOVERY`
- **Branch:** `w2/step11-stage1-3-rr7-chains`
- **Base commit (Stage 1.2.2):** `f4b84b921b06f3055a52f00f2e69fcf03e220ed2`
- **Worker code SHA:** `4f6ee6959b1ac7f531cf65376f6dce22a531d23e`
- **Raw m8:** `/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/mmseqs/rr7_train_vs_eval/search.m8`
  - SHA-256 actual `dba117995f14ff01e8828dbd0009297e31987867a0d45346ef13845913fa5ecd` matches expected `dba117995f14ff01e8828dbd0009297e31987867a0d45346ef13845913fa5ecd`: `True`; unchanged read-only parse `True`
- **Claim flags:** all five strictly `false` {'claim_safe': False, 'calibrated': False, 'scientifically_validated': False, 'scientific_validity_green': False, 'product_qualified': False}

## 1. Exact RR7 counts

- Total hits 73041; local fident>=0.30 54559
- Span full-chain (span>=0.80 both sides, fident>=0.30): **597**
- Legacy alnlen full-chain diagnostic: **611**; legacy-full-not-span 14
- Identical sequence-hash hits 31; gap-inflated total 274 (local 70, legacy 63, span 63)
- Unique span query/target sequences: 309 / 185
- Cohort mapping: train `R3.5-train-4269` 2853 sequences; eval union 632 sequences; query/target FASTA sets equal: True/True

## 2. Local 3D chain-role classification (local cache only; never guessed)

- Rule: Any local 3D chain observation with ligand contact <=5.0 A => LIGAND_BINDING_CHAIN; else if any local 3D chain observation exists => AUXILIARY_NON_BINDING_CHAIN; else UNKNOWN_STRUCTURE_MISSING (missing 3D/ligand/chain mapping is never guessed).
- Local chain observations: {'total': 1431, 'contacting': 1106, 'non_contacting': 325, 'unique_local_pdbs': 755, 'unique_local_pdb_chain_observations': 1431, 'by_source': {'candidate_cif': 918, 'sealed_r3_local': 337, 'sealed_r4_local': 176}, 'by_source_contacting': {'candidate_cif': 755, 'sealed_r3_local': 213, 'sealed_r4_local': 138}, 'by_source_non_contacting': {'candidate_cif': 163, 'sealed_r3_local': 124, 'sealed_r4_local': 38}}
- Local structures: {'total_local_structures': 758, 'structures_with_at_least_one_mapped_chain': 757, 'by_source': {'candidate_cif': 458, 'sealed_r3_local': 180, 'sealed_r4_local': 120}, 'structures_with_ligand_descriptor_missing': 0, 'ligand_descriptor_missing_count': 0}
- Unmatched local polymer chains: 1; unclassified local structures: 1
- Role counts (all prior cohort sequences): {'AUXILIARY_NON_BINDING_CHAIN': 14, 'LIGAND_BINDING_CHAIN': 252, 'UNKNOWN_STRUCTURE_MISSING': 3188}; mixed binding+auxiliary sequences: 69
- Role counts (span query unique): {'LIGAND_BINDING_CHAIN': 8, 'UNKNOWN_STRUCTURE_MISSING': 301}; mixed: 0
- Role counts (span target unique): {'LIGAND_BINDING_CHAIN': 57, 'UNKNOWN_STRUCTURE_MISSING': 128}; mixed: 12

## 3. Exact 3x3 pair-role matrix over all 597 span pairs (and legacy 611)

Rows = train/query side role; columns = eval/target side role. Cells sum EXACTLY to 597 (asserted).

| Train \\ Eval | LIGAND_BINDING_CHAIN | AUXILIARY_NON_BINDING_CHAIN | UNKNOWN_STRUCTURE_MISSING |
|---|---:|---:|---:|
| LIGAND_BINDING_CHAIN | 16 | 0 | 3 |
| AUXILIARY_NON_BINDING_CHAIN | 0 | 0 | 0 |
| UNKNOWN_STRUCTURE_MISSING | 188 | 0 | 390 |

- Symmetric orientation totals (597): {'BINDING_BINDING': 16, 'BINDING_AUXILIARY_OR_AUXILIARY_BINDING': 0, 'BINDING_UNKNOWN_OR_UNKNOWN_BINDING': 191, 'AUXILIARY_AUXILIARY': 0, 'AUXILIARY_UNKNOWN_OR_UNKNOWN_AUXILIARY': 0, 'UNKNOWN_UNKNOWN': 390}
- Legacy 611 matrix: `{'LIGAND_BINDING_CHAIN': {'LIGAND_BINDING_CHAIN': 16, 'AUXILIARY_NON_BINDING_CHAIN': 0, 'UNKNOWN_STRUCTURE_MISSING': 3}, 'AUXILIARY_NON_BINDING_CHAIN': {'LIGAND_BINDING_CHAIN': 0, 'AUXILIARY_NON_BINDING_CHAIN': 0, 'UNKNOWN_STRUCTURE_MISSING': 0}, 'UNKNOWN_STRUCTURE_MISSING': {'LIGAND_BINDING_CHAIN': 190, 'AUXILIARY_NON_BINDING_CHAIN': 0, 'UNKNOWN_STRUCTURE_MISSING': 402}}`; symmetric `{'BINDING_BINDING': 16, 'BINDING_AUXILIARY_OR_AUXILIARY_BINDING': 0, 'BINDING_UNKNOWN_OR_UNKNOWN_BINDING': 193, 'AUXILIARY_AUXILIARY': 0, 'AUXILIARY_UNKNOWN_OR_UNKNOWN_AUXILIARY': 0, 'UNKNOWN_UNKNOWN': 402}`

### Expansion per cell (metadata occurrences + local 3D)

| Cell (train__eval) | Pairs | Expanded metadata occ pairs | Unique metadata train/eval PDBs | Expanded local 3D obs pairs | Unique local 3D train/eval PDBs |
|---|---:|---:|---:|---:|---:|
| LIGAND_BINDING_CHAIN__LIGAND_BINDING_CHAIN | 16 | 36 | 11/16 | 32 | 10/16 |
| LIGAND_BINDING_CHAIN__AUXILIARY_NON_BINDING_CHAIN | 0 | 0 | 0/0 | 0 | 0/0 |
| LIGAND_BINDING_CHAIN__UNKNOWN_STRUCTURE_MISSING | 3 | 7 | 4/3 | 0 | 4/0 |
| AUXILIARY_NON_BINDING_CHAIN__LIGAND_BINDING_CHAIN | 0 | 0 | 0/0 | 0 | 0/0 |
| AUXILIARY_NON_BINDING_CHAIN__AUXILIARY_NON_BINDING_CHAIN | 0 | 0 | 0/0 | 0 | 0/0 |
| AUXILIARY_NON_BINDING_CHAIN__UNKNOWN_STRUCTURE_MISSING | 0 | 0 | 0/0 | 0 | 0/0 |
| UNKNOWN_STRUCTURE_MISSING__LIGAND_BINDING_CHAIN | 188 | 609 | 145/63 | 0 | 0/76 |
| UNKNOWN_STRUCTURE_MISSING__AUXILIARY_NON_BINDING_CHAIN | 0 | 0 | 0/0 | 0 | 0/0 |
| UNKNOWN_STRUCTURE_MISSING__UNKNOWN_STRUCTURE_MISSING | 390 | 4152 | 418/141 | 0 | 0/0 |

Top PDB IDs and synthetic sequence-cluster labels per cell are in JSON `chain_role_matrix_597.cells` (no invented family names).
- Full per-pair detail cache: `/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/cache/step11_stage1_3/w2_rr7_chain_dissection_detail.json` SHA-256 `fa719e0ef3b445f7c9423e71d9333240ebc7822f1a64706f923bc395dcc64b1b` bytes `4234545`

## 4. Day-0 multi-modal audit (both-side local 3D only)

- Method: binding-site contact-residue identity Global PairwiseAligner alignment of the two local binding chain sequences (match=2, mismatch=-1, gap_open=-10, gap_extend=-0.5; same scoring as legacy R3). Contact residues are polymer residues with any heavy atom <=5.0 A from bound-ligand heavy atoms; contact columns are the union of alignment columns touching a contact residue on either chain; identity = identical non-gap/non-X residue pairs / union contact columns; threshold >=0.40 from core.BINDING_SITE_MIN_IDENTITY.
- Ligands: Bound-ligand descriptors canonicalized with RDKit (isomeric canonical SMILES, InChIKey, Morgan ECFP4 radius 2 nBits 2048); candidate CIF ligands are verified BindingDB/RCSB comp_ids and Sealed-R3/R4 ligands are local crystal SDFs (manifest smiles fallback). Exact InChIKey, exact canonical SMILES and ECFP4 Tanimoto >=0.85 are reported. Common solvent/cofactor caveat: local bound ligand sets may contain common metabolites/cofactors and overlaps are not automatically active drug-like leakage.
- Denominators: {'span_pairs_total': 597, 'sequence_pairs_both_sides_local_3d_any_observation_with_ligand_coords': 16, 'sequence_pairs_both_sides_local_binding_chain_3d_auditable': 16, 'sequence_pairs_missing_or_unknown_for_audit': 581, 'missing_or_unknown_breakdown': {'both_sides_unknown': 390, 'one_side_unknown': 191}, 'expanded_local_binding_chain_structure_pairs_audited': 30, 'expanded_local_binding_chain_structure_pairs_with_binding_site_identity_auditable': 30, 'expanded_local_binding_chain_structure_pairs_with_ligand_descriptor_pair': 30, 'expanded_local_binding_chain_structure_pairs_with_ecfp4_descriptors': 30}
- Sequence-pair counts: {'auditable_sequence_pairs': 16, 'binding_site_contact_identity_ge_0_40': 14, 'exact_inchikey': 7, 'exact_canonical_smiles': 7, 'ecfp4_tanimoto_ge_0_85': 7}
- Expanded local structure-pair counts: {'expanded_local_binding_chain_pairs_audited': 30, 'binding_site_contact_identity_ge_0_40': 30, 'exact_inchikey': 12, 'exact_canonical_smiles': 12, 'ecfp4_tanimoto_ge_0_85': 12}
- Max binding-site contact identity: 1.0; max ECFP4 Tanimoto: 1.0
- Ligand CCD counts in audited pairs: {'11D': 4, '3ZI': 1, '6IC': 6, 'CRZ': 4, 'OFU': 2, 'OMP': 3, 'RAL': 8, 'SIM': 3, 'TOP': 6, 'UEP': 5, 'VU6': 8, 'WYU': 8, 'XM9': 2}

## 5. Legacy 0.299401 reconciliation

- Legacy audit pop: {'leakage_audit_r3_path': '/home/betelgeuze/.gemini/antigravity/brain/63d92dbc-5e79-4265-a0ff-8aa3535e2815/scratch/step4_r3/leakage_audit_r3.json', 'leakage_audit_r3_sha256': '20b90e9fed28689ae59e0d573331a0589b04dff73163e98f0f9bf94d4ee5d7f7', 'eval_union_pdb_count': 685, 'eval_union_ref_sequence_count': 304, 'max_eval_seq_identity': 0.299401, 'max_eval_tanimoto': 0.84, 'sequence_identity_threshold': '<0.30', 'cluster_definition': {'cap_cluster': 'deterministic leader 30% sequence clusters (CD-HIT style)', 'split': '30% identity connected components kept whole per split', 'cross_split_30pct_edges': 0}}
- Reconstructed 304 ref sequences: 304 = CASF285 unique 184 + Sealed-R3 new 120; matches 304: True
- Legacy loader note: Legacy loader checked str(sequence_cache_key).upper() in PB120/PB-Unseen PDB-ID keys; posebusters308_sequences keys are '<PDB>_<LIG>' (all 308 contain '_', 0 equal a bare PDB ID), so zero PB sequences were added to the legacy 304-sequence list. The 304 list is 184 unique CASF-285 sequences + 120 additional Sealed-R3 metadata sequences. Sealed-R4 and LIT-PCBA were not present in the legacy audit.
- Manifest max identity 0.299401; top-case checks [{'pdb_id': '5I5P', 'manifest_max_eval_seq_identity': 0.299401, 'best_eval_seq_match': {'candidate_len': 341, 'ref_len': 167, 'ref_index': 262}, 'reconstructed_ref_index_valid': True, 'reconstructed_ref_len': 167, 'manifest_ref_len': 167, 'recomputed_identity': 0.299401, 'reconstructed_ref_sequence_sha256': '0fe4129888da11743e866b8861af5a49b3e3a529a437d7e54abcac235c545d72', 'matches_manifest_rounded': True}, {'pdb_id': '5IGA', 'manifest_max_eval_seq_identity': 0.299401, 'best_eval_seq_match': {'candidate_len': 341, 'ref_len': 167, 'ref_index': 262}, 'reconstructed_ref_index_valid': True, 'reconstructed_ref_len': 167, 'manifest_ref_len': 167, 'recomputed_identity': 0.299401, 'reconstructed_ref_sequence_sha256': '0fe4129888da11743e866b8861af5a49b3e3a529a437d7e54abcac235c545d72', 'matches_manifest_rounded': True}, {'pdb_id': '5IZZ', 'manifest_max_eval_seq_identity': 0.299401, 'best_eval_seq_match': {'candidate_len': 341, 'ref_len': 167, 'ref_index': 262}, 'reconstructed_ref_index_valid': True, 'reconstructed_ref_len': 167, 'manifest_ref_len': 167, 'recomputed_identity': 0.299401, 'reconstructed_ref_sequence_sha256': '0fe4129888da11743e866b8861af5a49b3e3a529a437d7e54abcac235c545d72', 'matches_manifest_rounded': True}, {'pdb_id': '6S00', 'manifest_max_eval_seq_identity': 0.299401, 'best_eval_seq_match': {'candidate_len': 511, 'ref_len': 167, 'ref_index': 240}, 'reconstructed_ref_index_valid': True, 'reconstructed_ref_len': 167, 'manifest_ref_len': 167, 'recomputed_identity': 0.299401, 'reconstructed_ref_sequence_sha256': 'dce80539eefdc69d09232b0faef0a5aa82f31999a1b22eb91f8d72e072624317', 'matches_manifest_rounded': True}]
- 3akm/1tow prefilter finding: {'query_seq_sha256': '2acfb1c5e7598b2e1ef93846ba86dff9e22352b317d8dd8a25614ecb262ab128', 'target_seq_sha256': '6ad60b5a0d9d4c9e643c71b896c56a6459efe081dcb9ba829dd38c01fa06a7e3', 'query_pdb_id': '3akm', 'target_pdb_id': '1tow', 'rr7_fident': 0.33, 'query_len': 131, 'target_len': 131, 'shared_exact_4mers': 0, 'global_pairwise_identity_identities_over_min_len': 0.328244, 'legacy_ref_set_contains_target': True, 'legacy_manifest_3akm_max_eval_seq_identity': 0.267176, 'legacy_manifest_3akm_best_eval_seq_match': {'candidate_len': 131, 'ref_len': 298, 'ref_index': 149}, 'note': 'Factual metric/prefilter difference: zero shared exact 4-mers caused the legacy 4-mer prefilter to skip this global alignment (identity 0.328244 > 0.30); this does not claim legacy arithmetic was wrong.'}
- RR7 vs legacy overlap: {'rr7_span_unique_target_sequences': 185, 'rr7_span_unique_query_sequences': 309, 'span_target_sequences_in_legacy_304_ref_set': 43, 'span_query_sequences_in_legacy_304_ref_set': 0, 'span_pairs_total': 597, 'span_pairs_target_in_legacy_304_ref_set': 115, 'span_pairs_target_not_in_legacy_304_ref_set': 482, 'per_eval_cohort_span_pairs': {'CASF-2016-285': {'unique_target_sequences': 171, 'span_pairs': 72, 'span_pairs_target_in_legacy_304_ref_set': 72, 'span_pairs_target_not_in_legacy_304_ref_set': 0}, 'PoseBusters-120': {'unique_target_sequences': 129, 'span_pairs': 176, 'span_pairs_target_in_legacy_304_ref_set': 0, 'span_pairs_target_not_in_legacy_304_ref_set': 176}, 'PB-Unseen-100': {'unique_target_sequences': 110, 'span_pairs': 151, 'span_pairs_target_in_legacy_304_ref_set': 0, 'span_pairs_target_not_in_legacy_304_ref_set': 151}, 'Sealed-R3-180': {'unique_target_sequences': 123, 'span_pairs': 47, 'span_pairs_target_in_legacy_304_ref_set': 47, 'span_pairs_target_not_in_legacy_304_ref_set': 0}, 'Sealed-R4-Drug-120': {'unique_target_sequences': 105, 'span_pairs': 146, 'span_pairs_target_in_legacy_304_ref_set': 0, 'span_pairs_target_not_in_legacy_304_ref_set': 146}, 'LIT-PCBA-10': {'unique_target_sequences': 12, 'span_pairs': 9, 'span_pairs_target_in_legacy_304_ref_set': 0, 'span_pairs_target_not_in_legacy_304_ref_set': 9}}, 'rr7_eval_union_sequence_count_632': 632, 'legacy_eval_union_ref_sequence_count_304': 304, 'rr7_eval_union_pdb_count': 815, 'rr7_train_cohort_pdb_count': 4269}
- Conclusion: Legacy 0.299401 is reproducible and consistent with its exact 304-sequence reference population and algorithm (top manifest cases 5I5P/5IGA/5IZZ/6S00 vs ref_index 262 reproduce 0.299401197... -> 0.299401). RR7 uses a different, larger 632-sequence eval target union across all six cohorts (including PB-120/PB-Unseen/Sealed-R4/LIT) and MMseqs2 local fident rather than legacy global identities/min(len) with a 4-mer prefilter; 115/597 span pairs have target sequence in the legacy 304 set and 482/597 do not. This does not claim the legacy value was arithmetically wrong and does not invalidate R3.5.

## 6. Root-cause verdict

- **RR7_ROOT_CAUSE_STATUS:** **`UNRESOLVED_MISSING_3D`**
- Exact support: {'span_pairs_total': 597, 'binding_binding_pairs': 16, 'binding_auxiliary_or_auxiliary_binding_pairs': 0, 'auxiliary_auxiliary_pairs': 0, 'binding_unknown_or_unknown_binding_pairs': 191, 'auxiliary_unknown_or_unknown_auxiliary_pairs': 0, 'unknown_unknown_pairs': 390, 'pairs_with_any_unknown_3d_side': 581, 'pairs_with_auxiliary_confound_cell': 0, 'pairs_fully_classified_both_sides_binding': 16, 'fraction_pairs_with_any_unknown_3d_side': 0.973199, 'fraction_binding_binding': 0.026801, 'fraction_auxiliary_confound': 0.0}
- Strict interpretation: No extrapolation: 16/597 (2.68%) span pairs are locally confirmed BINDING-BINDING; 191/597 (31.99%) have one locally confirmed BINDING side and one missing/UNKNOWN side; 390/597 (65.33%) are UNKNOWN-UNKNOWN; 0 pairs have an AUXILIARY cell. The dominant limitation is missing local 3D structures, so the root-cause status is UNRESOLVED_MISSING_3D rather than a binding-binding or auxiliary-confound dominant claim.

## 7. Limitations / unknowns

- Only local cached 3D structures are used (459 G4 candidate CIF files; 458 classifiable, 5UPJ unclassified; 180 Sealed-R3 local cases with 179 mapped structures/1 unmatched 8aau chain; 120 Sealed-R4 local cases; train R3.5 manifest has 0 local receptor/SDF files).
- 581/597 span pairs have at least one UNKNOWN_STRUCTURE_MISSING side (390 both UNKNOWN); Day-0 multi-modal audit covers only both-side local binding-chain pairs and does NOT extrapolate to missing structures.
- Local cached RCSB metadata has no protein family names; top sequence clusters use synthetic seqcluster:<comp_id> labels from RR7 local fident>=0.90 connected components, not invented family labels.
- Candidate local complex ligand descriptors use verified BindingDB/RCSB comp_ids; Sealed-R3/R4 use local crystal SDFs; common solvent/cofactor caveat applies to overlap interpretation.
- Legacy 0.299401 is consistent with its reconstructed 304-sequence population and algorithm; no arithmetic-error or R3.5-invalidation claim is made.
- LIT-PCBA full 1,565,523-row library was not re-scanned for this dissection; only cached cohort metadata/sequences and local 3D structures were audited.

All claim flags remain False; no GPU/Torch/docking/scoring/RMSD/training/network runs; raw m8 unchanged; locked_v1 absent.
