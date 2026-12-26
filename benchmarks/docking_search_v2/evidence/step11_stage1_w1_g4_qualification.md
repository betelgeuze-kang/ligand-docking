# Step 11 Stage 1 — G4 BindingDB CC BY 4.0 Qualification / G6 Unblock Evidence

- **Stage**: STAGE_1_ONLY; base `275e69427abb6fb401c1e25d3d39376db6dab5ec` / worker `1493f4b3814cded33366a5d9590f5af2dc5586d9`
- **Claim flags**: all `False` ({"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false})
- **G4_TIER_A_STRICT**: **`BLOCKED`** (pass=False); independent_eval counts `{"Kd": 2, "Ki": 14}` vs required >=200 for Kd or Ki
- **G4_TIER_B_RELAXED**: `DIAGNOSTIC_ONLY_NOT_QUALIFIED` (promoted=False); independent_eval `{"Kd": 2, "Ki": 4}`; diagnostic only
- **Zero-torch / GPU**: torch=False, GPU jobs=0; no training/weight/Rust/native/frozen-physics/workflow edits; no sealed-R5 runs

## MMseqs2 + provenance

- MMseqs2 `6f45232ac8daca14e354ae320a4359056ec524c2` binary sha `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`, tarball sha `8dc61321ebe00cfdce2773b63bce9d6a226bc2a9520ca6fee30957915eadd0a6`
- BindingDB archive: `https://www.bindingdb.org/rwd/bind/downloads/BindingDB_BindingDB_Articles_202612_tsv.zip` sha256 `46d8c7b8f576399a8279f54d9b69f11a2eb2be774ceb2a855189ac6eeb400669` bytes `18273207` downloaded `2026-12-26T04:02:48Z`..`2026-12-26T04:02:52Z`
- License whitelist: BindingDB direct rows CC BY 4.0; raw source counts `{"ChEMBL": 426, "Curated from the literature by BindingDB": 93023, "Taylor Research Group, UCSD": 260}`; reject counts `{"rejected_license_source:ChEMBL": 426, "rejected_non_whitelisted_source:Taylor Research Group UCSD": 260}`

## Ordered funnel

| Stage | Count |
|---|---:|
| rows_total | 93709 |
| after_license_direct_bindingdb | 93023 |
| after_required_valid_pdb_id | 6749 |
| after_numeric_uncensored_kd_or_ki_endpoint | 2627 |
| after_rdkit_valid_smiles_endpoint | 2627 |
| after_rcsb_ligand_chem_comp_match_endpoint_records | 2616 |
| after_rcsb_ligand_plus_sequence_metadata_endpoint_records | 577 |
| after_rcsb_mmcif_structural_confirmation_endpoint_records | 576 |
| after_rcsb_mmcif_structural_confirmation_unique_pdbs | 455 |
| after_dedup_kept_groups | 328 |
| after_dedup_conflict_groups_dropped | 16 |
| after_leakage_clean_groups | 71 |
| after_leakage_flagged_groups_removed | 257 |

- Endpoint status: `{"Kd": {"censored": 1, "missing": 6302, "numeric": 446}, "Ki": {"censored": 354, "missing": 4214, "numeric": 2181}}`
- IC50/EC50 counts: `{"ec50_only_rows": 261, "ec50_present_rows": 337, "ic50_and_ec50_only_rows": 53, "ic50_only_rows": 3420, "ic50_present_rows": 3562}`
- Exact dedup: `{"conflict_groups": 16, "conflict_records": 139, "duplicate_extra_records_collapsed": 109, "duplicate_groups": 67, "input_records": 576, "kept_groups": 328, "std_threshold_log10": 0.5, "unique_groups": 344}`
- Tier/assay groups: `{"Tier-A_Strict|Kd": 47, "Tier-A_Strict|Ki": 121, "Tier-B_Relaxed-Conditions|Kd": 52, "Tier-B_Relaxed-Conditions|Ki": 108}`

## Tier-A Strict / Tier-B Relaxed splits (per Kd/Ki)

| Tier | Assay | N | train | dev | calibration | independent_eval | component indivisible |
|---|---|---:|---:|---:|---:|---:|---:|
| Tier-A_Strict | Kd | 5 | 3 | 0 | 0 | 2 | True |
| Tier-A_Strict | Ki | 33 | 16 | 2 | 1 | 14 | True |
| Tier-B_Relaxed-Conditions | Kd | 10 | 8 | 0 | 0 | 2 | True |
| Tier-B_Relaxed-Conditions | Ki | 23 | 13 | 5 | 1 | 4 | True |

- Components: 328 candidate groups; 257 leakage-flagged removed; 71 clean groups split
- Leakage flag reasons: `{"binding_site_contact_set_missing_for_some_target_seq": 8, "binding_site_identity_ge_0.40": 152, "full_chain_identity_ge_0.30": 218, "ligand_exact_inchikey_overlap": 57, "ligand_tanimoto_ge_0.85": 63, "lit_pcba_ligand_exact_canonical_smiles_overlap": 67, "lit_pcba_ligand_tanimoto_ge_0.85": 76, "pdb_id_overlap_raw_cell": 60, "pdb_id_overlap_verified": 22}`

## Leakage audit highlights

- Full-chain / binding-site / ligand pre-LIT: `{"clean_group_count": 88, "flag_reason_counts": {"binding_site_contact_set_missing_for_some_target_seq": 8, "binding_site_identity_ge_0.40": 152, "full_chain_identity_ge_0.30": 218, "ligand_exact_inchikey_overlap": 57, "ligand_tanimoto_ge_0.85": 63, "pdb_id_overlap_raw_cell": 60, "pdb_id_overlap_verified": 22}, "flagged_group_count": 240, "max_binding_site_hit": {"alnlen": 488, "contact_identity": 1.0, "fident": 1.0, "query_seq_sha256": "955979c609c58538ca00aee39b91bfe3f7988d4c5d7ac63d68ced1c874449011", "target_cohorts": ["Sealed-R3-180"], "target_seq_sha256": "0ce1c8676718fb9a0c3a5062b2c10225a4ea5939e9100569dc126a77c1a44cf9"}, "max_fullchain_hit": {"alnlen": 488, "fident": 1.0, "qlen": 488, "query_coverage": 1.0, "query_seq_sha256": "955979c609c58538ca00aee39b91bfe3f7988d4c5d7ac63d68ced1c874449011", "target_cohorts": ["Sealed-R3-180"], "target_coverage": 0.9799, "target_seq_sha256": "0ce1c8676718fb9a0c3a5062b2c10225a4ea5939e9100569dc126a77c1a44cf9", "tlen": 498}, "prior_ligand_descriptor_count": 5230, "prior_ligand_inchikey_union_count": 5230, "prior_ligand_missing_descriptor_count": 0, "search_hits_binding_site_identity_ge_0.40": 84, "search_hits_fullchain_fident_ge_0.30_cov80": 531, "search_hits_local_fident_ge_0.30": 1470, "search_hits_total": 3369}`
- LIT-PCBA full ligand scan: scanned `1565523` ligands / `20` files; all accounted `True`; exact SMILES hits `348`, Tanimoto>=0.85 hits `484`, max Tanimoto `1.0`
- RR7 R3.5 train-vs-eval real MMseqs2: full-chain cov>=0.80 pairs>=0.30 `611`, local>=0.30 alignments `54559`, max fident `1.0`; earlier locked audit max 0.299401 referenced; resolution recorded in JSON
- Binding-site contact extraction: `{"contact_sets_extracted": 755, "sequence_mapping_failed": 29}`; target sequences with contacts `116/123`

## G6 unblock handoff / persistent data

- Exclusion pool: `/tmp/step11_stage1/g4_exclusion_pool.json` sha256 `292f687313e73f5f58c7caea83897fe47df3b2e69b24173629d7fa0a64e60604` PDB IDs `17075` ligand InChIKeys `1810` sequences `1263`; zero Sealed-R5 runs
- Persistent CIFs: 458 files / 324421021 bytes; persistent total `0.432` GiB; disk free `120.332` GiB
- Splits manifest: `/home/betelgeuze/분자동역학/.worktrees/step6-wave1-w1/benchmarks/docking_search_v2/evidence/step11_stage1_w1_g4_splits_manifest.json` sha `bcc12c23c836ab4ef35de197969048504c12ee8a9e59b291e66298b4dfd0aa25` bytes `45403` compact no raw sequences/structures
- Resource budget estimate before run `{"cif_download_workers": 6, "cpu_threads_max": 8, "cpu_threads_system_cap": 8, "disk_free_gib_at_start": 120.0, "disk_free_gib_required_min": 25.0, "estimated_disk_growth_gib_max": 2.0, "estimated_wall_minutes_max": 30.0, "gpu_jobs": 0, "lit_scan_workers": 8, "mmseqs_threads": 8, "ram_gib_estimated_peak": 2.0, "ram_gib_max": 12.0, "source": "Stage 1 execution plan / frozen contract limits recorded before stage execution"}`; actual `{"cpu_threads_max_used": 8, "disk_free_gib_end": 120.332, "gpu_commands": 0, "gpu_jobs": 0, "lit_ligand_scan_sec": 152.765, "mmseqs_stage_wall_sec": {"g4_clean_components": 1.023, "g4_vs_prior": 1.219, "rr7": 8.4625}, "parse_sec": 3.972, "persistent_total_gib": 0.432, "within_caps": true}`

## Honest gaps

- G4 Tier-A Strict BLOCKED: independent_eval N<200 for both Tier-A assays (Kd=2, Ki=14 after dedup/leakage; raw Tier-A dedup groups Kd=47, Ki=121 <200). Tier-B Relaxed-Conditions diagnostic only (not promoted).
- BindingDB archive direct curation raw value is 'Curated from the literature by BindingDB' (not literal 'BindingDB'); mapped fail-closed to canonical BindingDB direct CC BY 4.0; all other raw sources rejected.
- R3.5 existing train-vs-eval RR7 real MMseqs2 audit over all RCSB polymer chains finds full-chain coverage>=0.80 pairs>=0.30 (611 pair hits; max fident 1.0) and 54,559 local>=0.30 alignments; this includes common/multi-chain PDB entities and contradicts the earlier locked audit max 0.299401 computed on restricted reference sequences. Reported honestly; does not certify R3.5 prefix/gate.
- G4 candidate binding-site leakage screen uses candidate <=5.0 A heavy-atom contact residues (116/123 target sequences covered; 7 with missing contact sets flagged fail-closed) against prior sequences via MMseqs2 alignment; prior 3D ligand-contact residues were not fetched for all prior PDBs, so it is a conservative sequence-position screen rather than exact prior-side 3D contact residue identity.
- G4 candidate ligand LIT-PCBA scan covers all 1,565,523 local LIT ligands via canonical isomeric SMILES equality and Morgan ECFP4 Tanimoto (no LIT InChIKey computed for every LIT ligand); all rows accounted, 0 invalid SMILES.
- RCSB metadata lookup: 8 candidate PDB IDs missing out of 11,981 (26 row-PDB occurrences); candidate mmCIF download 458 files (324,421,021 bytes) and 576/577 sequence-metadata verified records confirmed (5 unconfirmed hits fail-closed). Some targets in BindingDB PDB list were sequence-mismatched and excluded (64,671 occurrences).
- Prior 3D structures/coordinates not all locally present; full-chain/ligand leakage audited via RCSB metadata all-polymer sequences + RCSB nonpolymer chem_comp descriptors plus local manifest SMILES; no sealed cohort scoring/evaluation performed.
- G4 exclusion pool is based on all direct-BindingDB valid-PDB candidate IDs (17,075) plus verified candidate PDB IDs (455) and 1,810 RDKit-valid ligand InChIKeys + 1,263 target sequences; RDKit-invalid SMILES and malformed raw values are tracked and excluded.
- No GPU used; all CPU <=8 threads; zero-Torch.
