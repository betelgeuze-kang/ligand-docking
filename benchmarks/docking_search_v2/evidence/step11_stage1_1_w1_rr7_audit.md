# Step 11 Stage 1.1 — W1 RR7 Re-Audit (honest FAIL / INCOMPLETE)

- **Stage**: `STEP11_STAGE1_1_REMEDIATION_ONLY`; base `5c5f2cd2886a65daba54ff5ed491f090d33a4410`; day0 `e60d50720085af3383709285f4a5e9303fa88fa1`; worker `6571bc9d4a50cb72af168fe82676b5ac68b37f4b`
- **RR7 verdict**: **`FAIL`**; `rr7_audit_complete=False`
- **Claim flags**: all `False` `{"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false}`
- **Raw m8**: `/home/betelgeuze/.betelgeuze/benchmarks/g4_bindingdb_ccby/mmseqs/rr7_train_vs_eval/search.m8`
  - SHA-256 actual `dba117995f14ff01e8828dbd0009297e31987867a0d45346ef13845913fa5ecd` vs meta `dba117995f14ff01e8828dbd0009297e31987867a0d45346ef13845913fa5ecd` (matches=`True`); frozen expected match=`True`

## Span-based vs legacy aggregation

- Total hits `73041`; local fident>=0.30 `54559`
- Span `is_full_chain_hit(0.30,0.80)` count **`597`**
- Legacy `is_legacy_alnlen_full_chain_hit(0.30,0.80)` diagnostic count **`611`** (difference `14`; all due span coverage <0.80 for at least one side despite gap-inflated alnlen ratio)
- Exact identical sequence-hash pairs `31`; max fident observed `1.0`; unique train/eval sequences with span full-chain hits `309` / `185`
- Gap-inflated pairs (`alnlen>qlen or alnlen>tlen`): total `274`, fident>=0.30 `70`, legacy-full `63`, span-full `63`

## Chain-role separation (local 3D only)

- Prior metadata sequences reconstructed `3454` (matches prior_cohorts=`3454`; reproducible=`True`)
- Local 3D observations: chains `1431`, contacting `1106`, non-contact `325`; mixed-role prior sequences `69`
- Prior sequence roles (all 3454): `{"ACTUAL_LIGAND_CONTACTING_TARGET_CHAIN": 252, "NON_CONTACT_OR_AUXILIARY_CO_COMPLEX_CHAIN": 14, "UNKNOWN_NO_3D_LOCAL": 3188}`
- Span full-chain 597-pair role breakdown: any unknown `581`, both unknown `390`, both actual contacting `16`, at least one actual contacting `207`
- **Not all 597/611 span/legacy full-chain pairs are confirmed ligand-binding target leaks**; 3D verification is incomplete (only local CIFs + 300 Sealed-R3/R4 cases; prior-side 3D contact extraction not executed).

## Ligand-level RR7 audit

- Train/eval ligand InChIKey overlap `170`; exact canonical SMILES overlap `170`; ECFP4 Tanimoto>=0.85 pairs `453` (max `1.0`; same-IK `170`, non-identical-IK `283`)
- Missing descriptor counts (UNKNOWN) `{"eval_union": 0, "train": 0}`; LIT full library `UNKNOWN_NOT_RE_EXECUTED_IN_RR7` (not re-scanned; do not overclaim)
- Common-ligand caveat: Cohort ligand sets include all RCSB nonpolymer chem_comp descriptors (common solvents/buffers/ions/metabolites/cofactors) plus locally present manifest ligand SMILES; overlaps include common RCSB nonpolymer components and therefore are not all evidence of active drug-like ligand leakage. Exact overlap details with formulas/names are listed for characterization.

## Funnel 2,616 -> 577 sequence-matching diagnostic

- Exact: records with ligand match `2616` -> verified `577`; no verifying sequence match `2039`; verified exact-any `205`, containment-only `372`
- Mismatch occurrence categories exact `{"not_exact_or_containment_both_ge_20aa": 64397, "pdb_polymer_entities_all_lt_20aa": 274}`
- Approximate sample `200` records: categories `{"near_ge_0.9_5mer_containment": 34, "related_0.6_0.9_5mer_containment": 10, "unrelated_lt_0.3_5mer_containment": 150, "weak_related_0.3_0.6_5mer_containment": 6}`

## Verdict basis / unknowns

- Conditions: `{"all_span_full_chain_pairs_have_known_3d_chain_role": false, "binding_site_3d_coverage_verified_complete": false, "ligand_descriptor_coverage_complete": true, "lit_full_library_re_scanned": false, "locked_audit_population_reconciled": false, "no_span_full_chain_pairs_ge_0.30_cov_0.80": false}`
- Resolution: Real MMseqs2 over all-chain RCSB metadata finds span-based full-chain pairs >=0.30 (597) vs legacy alnlen 611, identical sequence-hash pairs 31, and gap-inflated pairs 63 (all gap-inflated span-full); the earlier locked audit used a restricted reference sequence population and its max 0.299401 cannot be directly reconciled without its exact population/definition; this audit does not claim all 597/611 are confirmed ligand-binding target leaks, does not claim the earlier locked audit was arithmetically wrong, and does not invalidate R3.5; RR7 verdict is FAIL/INCOMPLETE because full-chain similarity >=0.30 pairs exist and 3D chain-role/prior-side 3D/LIT full-library coverage remains incomplete/unknown.
- Unknown: Span/legacy full-chain role status for pairs with UNKNOWN_NO_3D_LOCAL sequences; only local 3D structures were inspected (prior-side 3D contact extraction not executed).
- Unknown: Prior locked audit sequence population/definition is not present in this worktree; exact reconciliation of 0.299401 with 597/611 is UNKNOWN.
- Unknown: LIT-PCBA full 1,565,523-row ligand library was NOT re-scanned in RR7; only cached cohort ligand sets were audited.
- Unknown: Common RCSB nonpolymer chem_comp ligands (solvents/buffers/ions/metabolites/cofactors) inflate ligand overlap counts; ligand-level overlaps are not all evidence of active drug-like leakage.
- Unknown: Funnel 2,616 -> 577 mismatch sample near-match rates are approximate sample estimates, not exact all-record rates.
