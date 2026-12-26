# Step 11 Stage 1.5 — R3.5-train-4269 Purge Viability + Unified G6 Cluster Audit

- **schema:** `betelgeuze.step11_stage1_5_w3_train_purge_g6_union/1.0.0`; **stage:** `STEP11_STAGE1_5_R35_OVERLAP_AND_PURGE_AUDIT`
- **base_commit:** `2b09102eb7584894a54944a5f566873284a1dcc7`; **branch:** `w3/step11-stage1-5-train-purge-g6-union`; **worker_code_commit_sha:** `b1fb9c6b0d94f26663a40ae3f38dda4284f4996e`
- **version:** `v0.13.0-beta`; **label:** `RESEARCH_DISCOVERY_ONLY_NOT_APPLIED`
- `applied_to_stage1=false`; `applied_to_stage1_evidence=false`; `locked_v1_exists=false`; `vault_sealed=false`; `stage2_training_authorized=false`; `G4_STATUS=BLOCKED`; `G6_STATUS=BLOCKED`
- `docking_runs_executed=0`; `model_inferences_executed=0`; `rmsd_evaluations_executed=0`; zero-run verified: **True**; GPU jobs 0; Torch imported false
- **claim_flags:** `{"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false}`

## PART A — R3.5-train-4269 purged training corpus viability

- manifest: 4269 cases, 4269 unique PDB IDs, sha256 `e746a783d1057752640fb6170bc0355f19bf23495dc55c9a41cd83ff2b301219`; sequence mapping: 4269/4269 covered, 2932 unique hashes, missing 0
- RR7 pair mapping: 597 pairs = 570 B-B + 12 known non-B-B + 15 unknown-chain-role (partition invariant True); failed/unclassified RR7 structures 17; separate training sequence-hash mapping: 525/525 span train PDBs mapped, unmapped train sequence hashes 0
- eval cohort union: 815 PDBs; exact train∩eval overlap **0**
- pair pools: B-B 570; maxdir site>=0.40 519; strict bidir 460; ligand similar 54 (train PDBs via sequence hash 126, best-pair direct 51)
- monotonicity: `{"P1_EXACT_PDB": 4269, "P2_BB_OVERLAP": 3758, "P3_BB_SITE_LIGAND_MAXDIR": 3782, "P3_BB_SITE_LIGAND_STRICTBIDIR": 3812, "P3_LIGAND_SIMILAR_ONLY": 4143, "P4_FULL_POLYMER_597": 3744}`; P4<=P2<=P1<=4269 **True**; P3 nesting **True**

### Purge policy metrics

| policy | removed | survivors | % retained | seq hashes | MMseqs span clusters | InChIKeys | Murcko scaffolds | manifest clusters |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `P1_EXACT_PDB` | 0 | 4269 | 100.00% | 2932 | 1603 | 2751 | 1560 | 2188 |
| `P2_BB_OVERLAP` | 511 | 3758 | 88.03% | 2629 | 1516 | 2357 | 1310 | 2012 |
| `P3_BB_SITE_LIGAND_MAXDIR` | 487 | 3782 | 88.59% | 2645 | 1517 | 2369 | 1318 | 2022 |
| `P3_BB_SITE_LIGAND_STRICTBIDIR` | 457 | 3812 | 89.29% | 2671 | 1524 | 2389 | 1329 | 2037 |
| `P3_LIGAND_SIMILAR_ONLY` | 126 | 4143 | 97.05% | 2878 | 1586 | 2656 | 1506 | 2135 |
| `P4_FULL_POLYMER_597` | 525 | 3744 | 87.70% | 2615 | 1509 | 2356 | 1310 | 2005 |

- baseline: 4269 complexes, 2932 hashes, 1603 MMseqs span clusters, 2751 InChIKeys, 1560 Murcko scaffolds; ligand parse/InChIKey/scaffold failures: `{"empty_acyclic_murcko_scaffold_count": 783, "inchikey": 0, "murcko": 0, "parse": 0}`
- **viability verdict:** `CONDITIONAL_VIABILITY_FOR_CLEAN_R41_POSE_RANKER_RETRAINING_ONLY_WITH_P4_STRICTEST_PURGE` — P4 removes 525 train complexes (12.30%) and retains 3744/4269 (87.70%) with 1509 MMseqs2 30%-id/80%-span clusters (94.1% of the 1603 baseline clusters), 2615 sequence hashes, 2356 unique InChIKeys, and 1310 Murcko scaffolds; volume and diversity are sufficient for a clean R4.1 pose-ranker re-training corpus only after applying P4 (strictest), resolving the 15 chain-role-unknown span pairs (17 failed/unclassified RR7 structures) and all non-span leak channels, and obtaining explicit training authorization. Training-data sequence-hash mapping is complete (525/525 span train PDBs mapped; 0 unmapped train sequence hashes), and is separate from the chain-role observation gap. RR7 span pairs partition: 570 B-B + 12 known non-B-B + 15 unknown-chain-role = 597. P1/P2/P3 leave B-B/site/ligand overlap and are insufficient for a clean corpus. No training was executed.

### Per-eval-cohort purge attribution (non-exclusive counts; overlap-aware)

- `P1_EXACT_PDB`: removed 0, attributed union 0, unattributed 0, multi-cohort 0, sum(non-exclusive) 0
  - PB-120: pairs 0, train lost attributed 0 (exclusive 0)
  - PB-Unseen-100: pairs 0, train lost attributed 0 (exclusive 0)
  - Sealed-R4-Drug: pairs 0, train lost attributed 0 (exclusive 0)
  - CASF-2016: pairs 0, train lost attributed 0 (exclusive 0)
  - CASF-85: pairs 0, train lost attributed 0 (exclusive 0)
  - Sealed-R3: pairs 0, train lost attributed 0 (exclusive 0)
  - LIT-PCBA: pairs 0, train lost attributed 0 (exclusive 0)
- `P2_BB_OVERLAP`: removed 511, attributed union 511, unattributed 0, multi-cohort 96, sum(non-exclusive) 665
  - PB-120: pairs 164, train lost attributed 284 (exclusive 222)
  - PB-Unseen-100: pairs 148, train lost attributed 166 (exclusive 102)
  - Sealed-R4-Drug: pairs 145, train lost attributed 116 (exclusive 69)
  - CASF-2016: pairs 66, train lost attributed 23 (exclusive 1)
  - CASF-85: pairs 28, train lost attributed 16 (exclusive 0)
  - Sealed-R3: pairs 47, train lost attributed 44 (exclusive 20)
  - LIT-PCBA: pairs 4, train lost attributed 16 (exclusive 1)
- `P3_BB_SITE_LIGAND_MAXDIR`: removed 487, attributed union 487, unattributed 0, multi-cohort 81, sum(non-exclusive) 616
  - PB-120: pairs 155, train lost attributed 274 (exclusive 222)
  - PB-Unseen-100: pairs 135, train lost attributed 153 (exclusive 96)
  - Sealed-R4-Drug: pairs 131, train lost attributed 105 (exclusive 71)
  - CASF-2016: pairs 61, train lost attributed 22 (exclusive 1)
  - CASF-85: pairs 26, train lost attributed 15 (exclusive 0)
  - Sealed-R3: pairs 37, train lost attributed 31 (exclusive 15)
  - LIT-PCBA: pairs 4, train lost attributed 16 (exclusive 1)
- `P3_BB_SITE_LIGAND_STRICTBIDIR`: removed 457, attributed union 457, unattributed 0, multi-cohort 76, sum(non-exclusive) 577
  - PB-120: pairs 148, train lost attributed 266 (exclusive 218)
  - PB-Unseen-100: pairs 119, train lost attributed 139 (exclusive 88)
  - Sealed-R4-Drug: pairs 120, train lost attributed 96 (exclusive 64)
  - CASF-2016: pairs 43, train lost attributed 22 (exclusive 1)
  - CASF-85: pairs 23, train lost attributed 15 (exclusive 0)
  - Sealed-R3: pairs 30, train lost attributed 23 (exclusive 9)
  - LIT-PCBA: pairs 4, train lost attributed 16 (exclusive 1)
- `P4_FULL_POLYMER_597`: removed 525, attributed union 525, unattributed 0, multi-cohort 102, sum(non-exclusive) 691
  - PB-120: pairs 176, train lost attributed 295 (exclusive 227)
  - PB-Unseen-100: pairs 151, train lost attributed 169 (exclusive 100)
  - Sealed-R4-Drug: pairs 146, train lost attributed 117 (exclusive 69)
  - CASF-2016: pairs 72, train lost attributed 28 (exclusive 6)
  - CASF-85: pairs 29, train lost attributed 17 (exclusive 0)
  - Sealed-R3: pairs 47, train lost attributed 44 (exclusive 20)
  - LIT-PCBA: pairs 9, train lost attributed 21 (exclusive 1)

## PART B — Single unified G6 cluster count (772 ∪ priority-313 ∪ undownloaded-366)

- Stage 1.3 actual file: `step11_stage1_3_w3_g6_313_feasibility.json`; user-mentioned `step11_stage1_3_w3_g6_priority313_audit.json` exists: **False**; git-show match: **True**
- diagnosis: `DIFFERENT_CANDIDATE_POOLS_SHARING_BASELINE_47_NOT_SAME_POOL_CONTRADICTION` — Not a same-pool contradiction: both reports share the frozen Span-B baseline of 47 clusters (original 772 cohort, 118 clean candidates). Stage 1.3 added the priority-313 rescue pool (232 PB-pass, 44 Span-B clean candidates, 15 new independent clusters) -> 47+15=62. Stage 1.4 audited the separate undownloaded-366 cluster-first pool (39 reps, 10 PB-pass, 5 Span-B clean candidates, 4 new independent clusters) -> 47+4=51. The pools are PDB-disjoint (priority313 vs Stage1.4 reps overlap=0, PB-pass overlap=0), so their clean clusters do not overlap; pooling all three pools yields 47+15+4=66 Span-B clusters (verified dynamically in the unified induced-cluster audit).
- Stage 1.3: priority313 pool 313, PB-pass 232, Span-B clean 44, new clusters 15 -> 47+15=62; clean counts by baseline `{"default_47": 22, "global_pairwise_82": 36, "seq_id_mode_89": 37, "span_sensitivity_A_120": 43, "span_sensitivity_B_118": 44}`
- Stage 1.4: selected reps 39, PB-pass 10, Span-B clean 5, new clusters 4 -> 47+4=51; clean counts by baseline `{"default_47": 1, "global_pairwise_82": 3, "seq_id_mode_89": 2, "span_sensitivity_A_120": 5, "span_sensitivity_B_118": 5}`
- pool overlaps: priority313∩Stage1.4 reps = 0; PB-pass overlap = 0

### Unified pool / Venn / dedup

- PB-pass: 772 + 232 + 10 = **1014**; after PDB dedup **1014** (duplicates 0); pair/triple overlaps all zero: **True**
- existing frozen clean counts by baseline: `{"default_47": 70, "global_pairwise_82": 121, "seq_id_mode_89": 128, "span_sensitivity_A_120": 168, "span_sensitivity_B_118": 167}` (pools PDB-disjoint; clean overlaps zero); unified clean counts and clusters below.

### G4 scopes

- `strict_current_g4_scope` (governing): full raw G4 {'pdb_ids': 17075, 'ligand_canonical_smiles': 1810, 'ligand_inchikeys': 1810, 'target_sequence_hashes': 1263} + non-G4 prior {'pdb_ids': 4473, 'ligand_canonical_smiles': 5478, 'ligand_inchikeys': 5758} -> {'pdb_ids': 21548, 'ligand_canonical_smiles': 7050, 'ligand_inchikeys': 7312, 'full_target_sequence_rows': 4775, 'site_target_sequence_rows': 5083}
- `verified_g4_scope` (contract-change sensitivity, NOT applied): verified455 {'pdb_ids': 455, 'ligand_canonical_smiles': 280, 'ligand_inchikeys': 349, 'target_sequence_hashes': 448}, clean71 {'group_count': 71, 'pdb_ids': 79, 'ligand_canonical_smiles': 57, 'ligand_inchikeys': 57, 'target_sequence_hashes': 33}, union {'pdb_ids': 455, 'ligand_canonical_smiles': 297, 'ligand_inchikeys': 349, 'target_sequence_hashes': 481, 'clean_71_pdbs_subset_of_verified_455': True, 'clean_71_seq_hashes_overlap_verified_455': 0}; combined with non-G4 prior -> {'pdb_ids': 4928, 'ligand_canonical_smiles': 5727, 'ligand_inchikeys': 6048, 'full_target_sequence_rows': 3590, 'site_target_sequence_rows': 3898}

### Unified clean candidate counts and independent clusters (span vs local)

| scope | rule | mode | clean candidates | independent clusters | deficit to 150 | base-containing comps | new independent clusters |
|---|---|---|---:|---:|---:|---:|---:|
| `strict_current_g4_scope` | `span` | `default_47` | 70 | 17 | 133 | 15 | 2 |
| `strict_current_g4_scope` | `span` | `seq_id_mode_89` | 128 | 47 | 103 | 35 | 12 |
| `strict_current_g4_scope` | `span` | `global_pairwise_82` | 120 | 44 | 106 | 33 | 11 |
| `strict_current_g4_scope` | `span` | `span_sensitivity_A_120` | 168 | 64 | 86 | 46 | 18 |
| `strict_current_g4_scope` | `span` | `span_sensitivity_B_118` | 167 | 66 | 84 | 47 | 19 |
| `strict_current_g4_scope` | `span` | `union_all_clean_modes` | 173 | 68 | 82 | — | — |
| `strict_current_g4_scope` | `local` | `default_47` | 70 | 17 | 133 | 15 | 2 |
| `strict_current_g4_scope` | `local` | `seq_id_mode_89` | 128 | 38 | 112 | 30 | 8 |
| `strict_current_g4_scope` | `local` | `global_pairwise_82` | 120 | 37 | 113 | 29 | 8 |
| `strict_current_g4_scope` | `local` | `span_sensitivity_A_120` | 168 | 50 | 100 | 37 | 13 |
| `strict_current_g4_scope` | `local` | `span_sensitivity_B_118` | 167 | 51 | 99 | 38 | 13 |
| `strict_current_g4_scope` | `local` | `union_all_clean_modes` | 173 | 52 | 98 | — | — |
| `verified_g4_scope` | `span` | `default_47` | 90 | 27 | 123 | 15 | 12 |
| `verified_g4_scope` | `span` | `seq_id_mode_89` | 160 | 58 | 92 | 35 | 23 |
| `verified_g4_scope` | `span` | `global_pairwise_82` | 158 | 57 | 93 | 33 | 24 |
| `verified_g4_scope` | `span` | `span_sensitivity_A_120` | 186 | 71 | 79 | 46 | 25 |
| `verified_g4_scope` | `span` | `span_sensitivity_B_118` | 187 | 72 | 78 | 47 | 25 |
| `verified_g4_scope` | `span` | `union_all_clean_modes` | 191 | 74 | 76 | — | — |
| `verified_g4_scope` | `local` | `default_47` | 90 | 25 | 125 | 15 | 10 |
| `verified_g4_scope` | `local` | `seq_id_mode_89` | 160 | 47 | 103 | 30 | 17 |
| `verified_g4_scope` | `local` | `global_pairwise_82` | 158 | 49 | 101 | 29 | 20 |
| `verified_g4_scope` | `local` | `span_sensitivity_A_120` | 186 | 53 | 97 | 36 | 17 |
| `verified_g4_scope` | `local` | `span_sensitivity_B_118` | 187 | 54 | 96 | 37 | 17 |
| `verified_g4_scope` | `local` | `union_all_clean_modes` | 191 | 55 | 95 | — | — |

- all PB-pass unfiltered (NOT clean): span 286, local 79
- Stage 1.3/1.4 validation (span induced clusters): `{"default_47": {"matches_stage1_3_stage1_4_span_counts": true, "pool1_baseline_clusters": 15, "pool1_plus_pool2_clusters": 16, "pool1_plus_pool3_clusters": 16}, "global_pairwise_82": {"matches_stage1_3_stage1_4_span_counts": true, "pool1_baseline_clusters": 33, "pool1_plus_pool2_clusters": 42, "pool1_plus_pool3_clusters": 36}, "seq_id_mode_89": {"matches_stage1_3_stage1_4_span_counts": true, "pool1_baseline_clusters": 35, "pool1_plus_pool2_clusters": 45, "pool1_plus_pool3_clusters": 37}, "span_sensitivity_A_120": {"matches_stage1_3_stage1_4_span_counts": true, "pool1_baseline_clusters": 46, "pool1_plus_pool2_clusters": 60, "pool1_plus_pool3_clusters": 50}, "span_sensitivity_B_118": {"matches_stage1_3_stage1_4_span_counts": true, "pool1_baseline_clusters": 47, "pool1_plus_pool2_clusters": 62, "pool1_plus_pool3_clusters": 51}}`
- unified Span-B strict: clusters **66** = baseline 47 + priority313 15 + undownloaded366 4; matches expected: **True**; new independent cluster details included in JSON.
- fresh strict vs existing frozen clean: `{"default_47": {"exact_match": true, "existing_frozen_union_clean_count": 70, "extra_vs_existing": [], "fresh_strict_clean_count": 70, "missing_vs_existing": []}, "global_pairwise_82": {"exact_match": false, "existing_frozen_union_clean_count": 121, "extra_vs_existing": [], "fresh_strict_clean_count": 120, "missing_vs_existing": ["9O26"]}, "seq_id_mode_89": {"exact_match": true, "existing_frozen_union_clean_count": 128, "extra_vs_existing": [], "fresh_strict_clean_count": 128, "missing_vs_existing": []}, "span_sensitivity_A_120": {"exact_match": true, "existing_frozen_union_clean_count": 168, "extra_vs_existing": [], "fresh_strict_clean_count": 168, "missing_vs_existing": []}, "span_sensitivity_B_118": {"exact_match": true, "existing_frozen_union_clean_count": 167, "extra_vs_existing": [], "fresh_strict_clean_count": 167, "missing_vs_existing": []}}`
- **G6 count separation:** single-policy maximum independent span clusters = **66** (Span B); union across the 5 evaluated selection policies = **68** (173 clean candidates; local union = 52); official Sealed-R5 locked complexes = **0**. The 68-cluster union is an evaluated-policy union, not a single official protocol count.
- **G6 집계 구분:** 단일 방식 최대 독립 클러스터 66개(Span B), 조사된 5개 방식 합집합 68개, 공식 Sealed-R5 봉인 0건
- **audited-pool scope:** Only 39 representative structures of the 366 undownloaded-366 candidate pool were downloaded and structurally audited; 327 candidate structures remain without structural-level audit. The below-150 verdict is limited to the currently audited structure pool and the five evaluated selection policies, not a proof of complete structural coverage of all post-2025 structures.
- **2024 required net pass rates (metadata/sequence-only candidates, NOT applied):** fractions `{"span_sensitivity_A_120": "86/197", "span_sensitivity_B_118": "84/197", "union_all_evaluated_policies": "82/197"}`; percent `{"span_sensitivity_A_120": 43.65, "span_sensitivity_B_118": 42.64, "union_all_evaluated_policies": 41.62}`; the 197 candidates are metadata/sequence-level candidates only, so actual achievement of 150 clean independent clusters remains unverified.
- **verdict:** `PROTOCOL_V1_AUDITED_POOL_AND_EVALUATED_POLICIES_BELOW_150_REQUIRES_PROTOCOL_V2_OR_NEW_SOURCE` — Strict current G4 scope: the single-policy maximum is 66 independent span clusters (Span B), while the union across the 5 evaluated selection policies is 68 independent span clusters (173 clean candidates; local union 52; deficit 82); the union is an evaluated-policy union, not a single official protocol count. Official Sealed-R5 locked complexes = 0. Every single clean mode is also <150 (max local 51). Even the contract-change verified G4 sensitivity gives at most 74 span / 55 local clean clusters. The unfiltered PB-pass pool has 286 span clusters (local 79) but includes prior-leakage-rejected candidates and is NOT clean; it cannot be counted without weakening frozen leakage rules. Scope-limited below-150 result: the currently audited structure pool and evaluated selection policies remain below the 150 target; only 39 of 366 undownloaded-366 candidate structures were structurally audited, leaving 327 candidates without structural-level audit, so complete structural coverage of all post-2025 structures is not asserted.
- 2024 temporal sensitivity (separate, NOT applied): `{"actual_150_achievement_unverified": true, "applied_to_stage1": false, "entries_2024": 6426, "label": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY", "metadata_and_sequence_only": true, "metadata_sequence_candidate_count_2024": 197, "mmcif_downloads": 0, "note": "Reference sensitivity only; not applied; frozen 2025 cutoff unchanged. The 197 candidates are metadata/sequence-level candidates only; actual achievement of 150 clean independent clusters remains unverified.", "novel_2024_clusters": 1852, "novel_2024_clusters_with_prefilter_passing_entries": 197, "posebusters_or_leakage_asserted": false, "prefilter_passing_entries_2024": 1513, "required_net_pass_rate_fraction": {"span_sensitivity_A_120": "86/197", "span_sensitivity_B_118": "84/197", "union_all_evaluated_policies": "82/197"}, "required_net_pass_rate_percent": {"span_sensitivity_A_120": 43.65, "span_sensitivity_B_118": 42.64, "union_all_evaluated_policies": 41.62}, "required_new_clusters_for_150": {"span_sensitivity_A_120": 86, "span_sensitivity_B_118": 84, "union_all_evaluated_policies": 82}}`

## Provenance / resources / limits

- read-only inputs unchanged/recorded-hash checks: `{"stage1_1": {"all_checked_match": true, "checked_files": 11, "matched_files": 11, "mismatched_files": []}, "stage1_4": {"all_checked_match": true, "checked_files": 10, "matched_files": 10, "mismatched_files": []}}`; missing inputs: []
- site gapped qaln/taln validation: `{"gapped_identity_definition": "exact identical non-gap columns in qaln/taln / alnlen (gapped alignment columns; qaln/taln length must equal MMseqs alnlen)", "max_abs_diff_mmseqs_fident_vs_gapped_identity": 0.0009523809523809268, "max_gapped_identity": 1.0, "min_gapped_identity": 0.2857142857142857, "parsed_rows": 1638, "qaln_taln_length_invariant_failures": 0, "rows_checked": 1638, "threshold_0.40_classification_flips": 0, "threshold_0.40_fident_positive_rows": 1593, "threshold_0.40_gapped_identity_positive_rows": 1593}`
- environment: `{"gpu_jobs": 0, "mmseqs_binary": "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs", "mmseqs_binary_sha256": "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7", "mmseqs_release": "15-6f452", "network_downloads": 0, "python": "3.10", "python_full": "3.10.12", "rdkit": "2022.9.5", "stage2_training_authorized": false, "torch_imported": false, "zero_torch_runtime": true}`
- resources: `{"cpu_threads_cap": 5, "disk_free_gib": 124.47, "mmseqs_threads_used": 4, "persistent_stage15_bytes": 54302345, "ram_note": "single CPU node; peak memory kept low; no GPU", "within_caps": true}`

### Limitations / unknowns

- All 4,269 R3.5 train sequences are mapped from cached prior_rcsb_metadata polymer chains (2,932 unique hashes); these are all polymer chains per PDB, not exclusively the ligand-contacting binding chain; observation-level chain roles exist for 723 RR7 structures.
- P4 strictest purge removes 525 train PDBs (all 597 span-verified pairs = 570 B-B + 12 known non-B-B + 15 unknown-chain-role; 15 chain-role-unknown pairs; 17 failed/unclassified structures) and leaves 3744 complexes; P1 exact PDB overlap is 0; P2 removes 511; P3 maxdir removes 487 and strict-bidir removes 457. Training-data sequence-hash mapping is complete and separate from the chain-role observation gap: 525/525 span train PDBs mapped, 0 unmapped train sequence hashes. P4 remains conditional on resolving non-span leak channels and explicit training authorization; no training or model inference was run.
- RR7 54 ligand-similar pairs map to 126 train PDBs via shared sequence hashes and 51 train PDBs directly via best-pair IDs; the prompt-mentioned 42-PDB count was not reproduced by available mappings and is not fabricated; ligand pairs are a subset of both maxdir 519 and strict-bidir 460 site pairs so P3 maxdir/strict counts are unchanged.
- Stage 1.3 actual evidence filename is step11_stage1_3_w3_g6_313_feasibility.json; user-mentioned step11_stage1_3_w3_g6_priority313_audit.json does not exist. Stage 1.3 evidence verified byte-identical via git show research/step11-stage1-3-discovery.
- Fresh unified strict leakage reproduces frozen union clean IDs exactly for default/seq/spanA/spanB; global_pairwise fresh strict has 120 vs frozen union 121 because one additional globally-aligned target (R1371 for 9O26) is captured consistently; no rule weakened.
- verified_g4_scope is a hypothetical contract-change sensitivity (narrowing G4 pool to verified 455 PDBs / 71 clean groups) and is NOT applied; strict_current_g4_scope governs. Even verified scope remains below 150 clean clusters.
- Local clustering sensitivity uses fresh unified self MMseqs2 span-bearing output; Stage 1.3 legacy local hybrid counts differ slightly; canonical span clustering reproduces Stage 1.3/1.4 counts exactly.
- 2024 temporal sensitivity is metadata+sequence only (1852 novel 2024 clusters / 197 novel prefilter-passing 2024 candidates from Stage 1.4) and is not applied. Required net pass rates to reach 150 from the audited strict span clusters are Span A 86/197 = 43.65%, Span B 84/197 = 42.64%, union 82/197 = 41.62%. The 197 candidates are metadata/sequence-level candidates only, so actual achievement of 150 remains unverified; full 2024 mmCIF/PB/leakage audit remains unexecuted.
- Binding-site default uses gapped qaln/taln sequence identity validated on 1,638 site rows (0 length failures, 0.40 threshold classification flips vs MMseqs fident); no prior 3D contact-position maps exist for all G6 references, so RR7-style contact-level gapped metric is not claimed beyond sequence-level gapped identity.
- Unfiltered PB-pass span clusters = 286 (local 79) but include prior-leakage-rejected candidates; they are not clean and cannot be counted against the 150 clean independent-cluster target. Strict current G4 scope gives single-policy maximum 66 independent span clusters (Span B), union across the 5 evaluated selection policies 68 (173 clean candidates; local 52), and official Sealed-R5 locked complexes = 0. Audited-pool scope: only 39 of 366 undownloaded-366 candidate structures were structurally audited, leaving 327 candidates without structural-level audit. The below-150 result applies to the currently audited structure pool and evaluated selection policies; complete structural coverage of all post-2025 structures is not asserted, and Protocol v2 temporal relaxation or a new authorized source/protocol is required to pursue 150.
- locked_v1/ remains absent; G4/G6 remain BLOCKED; stage2_training_authorized=false; all five claim flags false; version v0.13.0-beta; no push/PR/tag.
