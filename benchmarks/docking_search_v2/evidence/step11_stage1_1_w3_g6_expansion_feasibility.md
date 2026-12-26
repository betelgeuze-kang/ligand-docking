# Step 11 Stage 1.1 — G6 Candidate-Expansion Feasibility (P2, Hypothesis Only)

- **schema:** `betelgeuze.step11_stage1_1_w3_g6_expansion_feasibility/1.0.0`
- **stage:** `STEP11_STAGE1_1_REMEDIATION_ONLY`; **status:** `HYPOTHESIS_SENSITIVITY_ONLY_NOT_APPLIED_TO_STAGE1`
- **stage1_status (frozen, unchanged):** `BLOCKED` (best clean count `89`)
- **worker_commit_sha:** `4cd04bf8b66a0afb26530d90a6a6c50b6974634f`; **generated_at_utc:** `2026-12-26T06:34:38Z`
- **vault:** `locked_v1_exists=False`, `lock_state=LOCK1_NOT_SEALED_BLOCKED`, `sealed_r5_manifest_sha256=None`
- **runs (action-audit derived):** `{"docking_runs_executed": 0, "model_inferences_executed": 0, "rmsd_evaluations_executed": 0}`; claim flags: `{"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false}`
- **no downloads, no docking/inference/RMSD, no vault sealing, NOT applied to Stage 1.**

## ligand_instance_not_one subtype classification (cached mmCIFs, gemmi/CPU)

- entries classified: **1012**; sum matches input: **True**
- output cache: `/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/lini_classification.json` sha256 `7affdde492783e383fb6973c5b13ea3b989296027dcfd660cc50af1bd114360e`

| subtype | count | pct | examples |
|---|---:|---:|---|
| `symmetric_homomultimer` | 128 | 12.648% | 10DJ, 12AV, 27SH, 27SI, 28NK, 30HP, 30HQ, 30HT |
| `same_chain_or_asymmetric_pockets` | 61 | 6.028% | 11ZU, 13CU, 21ER, 26IY, 27WI, 36JV, 39NT, 7H9U |
| `multi_ligand_heterogeneous_nonpolymer` | 823 | 81.324% | 10AH, 10AI, 10BT, 10OO, 10OQ, 10OU, 11LI, 12AL |
| `other_or_unparseable` | 0 | 0.0% |  |

```json
{
  "priority_order": [
    "symmetric_homomultimer",
    "same_chain_or_asymmetric_pockets",
    "multi_ligand_heterogeneous_nonpolymer",
    "other_or_unparseable"
  ],
  "water_ccds_excluded": [
    "DOD",
    "H2O",
    "HOH",
    "WAT"
  ],
  "nonwater_other_nonpoly_definition": "any non-polymer residue name different from the chosen CCD and not water (HOH/WAT/DOD/H2O); includes ions, solvents, buffer components and other ligands",
  "symmetric_homomultimer_criteria": ">=2 chosen CCD copies; exactly one copy per ligand-bearing chain; all ligand-bearing chains have identical non-empty entity_poly.pdbx_seq_one_letter_code_can sequence; pairwise contact signature Jaccard >= 0.80; contact signature is the set of (label_seq, residue_name) polymer residues with any heavy atom within <=5.0 A of a chosen ligand heavy atom",
  "contact_jaccard_min": 0.8,
  "contact_cutoff_angstrom": 5.0,
  "altloc_handling": "all heavy atoms considered; no altloc filtering",
  "caveat": "Jaccard clipping at the threshold and inclusion of all non-water nonpolymer components (including ions/solvents) are deterministic documented choices; ambiguity is limited to borderline contact differences near 5.0 A."
}
```

## Remaining undownloaded prefilter entries (metadata-only, no downloads)

```json
{
  "prefilter_total_entries_from_raw_funnel": 14146,
  "prefilter_entries_with_passing_ligand": 3166,
  "selection_requested": 2800,
  "selection_matches_sorted_top_by_resolution_rfree_pdb_id": true,
  "remaining_undownloaded_count": 366,
  "remaining_percentage_of_prefiltered_entries": 11.56,
  "remaining_resolution_stats": {
    "n": 366,
    "min": 2.252,
    "median": 2.37,
    "max": 2.5,
    "mean": 2.3714207650273247
  },
  "remaining_r_free_stats": {
    "n": 366,
    "min": 0.1958,
    "median": 0.2448,
    "max": 0.28,
    "mean": 0.24455215846994532
  },
  "remaining_pdb_overlap": {
    "with_all_prior_cohorts_including_g4": 20,
    "with_non_g4_prior_cohorts": 11,
    "with_g4_pool": 9
  },
  "remaining_ligand_overlap_with_ref_ligands": {
    "exact_canonical_smiles_or_inchikey_count": 73,
    "tanimoto_ge_0.85_count": 75,
    "max_tanimoto_overall": 1.0
  },
  "remaining_metadata_clean_subset": {
    "count_no_prior_pdb_overlap_no_exact_no_tanimoto": 287,
    "example_pdb_ids": [
      "10AJ",
      "11LJ",
      "11UE",
      "11YC",
      "12GR",
      "13CW",
      "13IR",
      "13MK",
      "13MO",
      "13MP",
      "13MV",
      "13NA",
      "13NM",
      "13NQ",
      "13OB",
      "13OF",
      "13OJ",
      "13OQ",
      "13PC",
      "13PE"
    ],
    "note": "metadata-only prefilter; binding-site sequence and structure checks cannot be evaluated without downloading"
  },
  "remaining_g4_scope_metadata_overlap": {
    "full_raw_g4_pool": {
      "pdb_id_overlap_count": 9,
      "ligand_exact_overlap_count": 9,
      "ligand_tanimoto_ge_0.85_overlap_count": 12
    },
    "verified_455_pdb_ids": {
      "pdb_id_overlap_count": 0,
      "ligand_exact_overlap_count": 3,
      "ligand_tanimoto_ge_0.85_overlap_count": 5
    },
    "clean_71_groups": {
      "pdb_id_overlap_count": 0,
      "ligand_exact_overlap_count": 0,
      "ligand_tanimoto_ge_0.85_overlap_count": 0
    }
  },
  "audited_funnel_rates": {
    "structural_pass_rate": 0.29892857142857143,
    "posebusters_pass_given_structural": 0.9223416965352449,
    "clean_rate_given_pb_pass_by_mode": {
      "default_fident_strict_stage1_artifact": 0.06088082901554404,
      "default_fident_strict_mm_site_literal": 0.05958549222797927,
      "seq_id_mode_short": 0.11528497409326424,
      "global_pairwise_verified": 0.10621761658031088
    },
    "n_structural_entries": 2800,
    "n_structural_pass": 837,
    "n_pb_entries": 837,
    "n_pb_pass": 772,
    "n_query_candidates": 772
  },
  "survivor_estimates_by_mode": {
    "default_fident_strict_stage1_artifact": {
      "audited_structural_pass_rate": 0.29892857142857143,
      "audited_posebusters_pass_given_structural": 0.9223416965352449,
      "audited_clean_rate_given_pb_pass": 0.06088082901554404,
      "combined_clean_rate": 0.016785714285714286,
      "expected_clean_candidates_from_remaining_metadata_entries": 6.143571428571429,
      "note": "ILLUSTRATIVE METADATA RATE ESTIMATE ONLY, NOT MEASURED: assumes the audited top-downloaded funnel rates apply unchanged to the remaining undownloaded metadata entries; no structures were downloaded or scored.",
      "metadata_clean_subset_count_no_pdb_exact_or_tanimoto_ref_overlap": 287,
      "expected_clean_from_metadata_clean_subset_conditional_estimate": 4.8175
    },
    "default_fident_strict_mm_site_literal": {
      "audited_structural_pass_rate": 0.29892857142857143,
      "audited_posebusters_pass_given_structural": 0.9223416965352449,
      "audited_clean_rate_given_pb_pass": 0.05958549222797927,
      "combined_clean_rate": 0.016428571428571428,
      "expected_clean_candidates_from_remaining_metadata_entries": 6.0128571428571425,
      "note": "ILLUSTRATIVE METADATA RATE ESTIMATE ONLY, NOT MEASURED: assumes the audited top-downloaded funnel rates apply unchanged to the remaining undownloaded metadata entries; no structures were downloaded or scored.",
      "metadata_clean_subset_count_no_pdb_exact_or_tanimoto_ref_overlap": 287,
      "expected_clean_from_metadata_clean_subset_conditional_estimate": 4.715
    },
    "seq_id_mode_short": {
      "audited_structural_pass_rate": 0.29892857142857143,
      "audited_posebusters_pass_given_structural": 0.9223416965352449,
      "audited_clean_rate_given_pb_pass": 0.11528497409326424,
      "combined_clean_rate": 0.03178571428571428,
      "expected_clean_candidates_from_remaining_metadata_entries": 11.633571428571425,
      "note": "ILLUSTRATIVE METADATA RATE ESTIMATE ONLY, NOT MEASURED: assumes the audited top-downloaded funnel rates apply unchanged to the remaining undownloaded metadata entries; no structures were downloaded or scored.",
      "metadata_clean_subset_count_no_pdb_exact_or_tanimoto_ref_overlap": 287,
      "expected_clean_from_metadata_clean_subset_conditional_estimate": 9.122499999999999
    },
    "global_pairwise_verified": {
      "audited_structural_pass_rate": 0.29892857142857143,
      "audited_posebusters_pass_given_structural": 0.9223416965352449,
      "audited_clean_rate_given_pb_pass": 0.10621761658031088,
      "combined_clean_rate": 0.029285714285714283,
      "expected_clean_candidates_from_remaining_metadata_entries": 10.718571428571428,
      "note": "ILLUSTRATIVE METADATA RATE ESTIMATE ONLY, NOT MEASURED: assumes the audited top-downloaded funnel rates apply unchanged to the remaining undownloaded metadata entries; no structures were downloaded or scored.",
      "metadata_clean_subset_count_no_pdb_exact_or_tanimoto_ref_overlap": 287,
      "expected_clean_from_metadata_clean_subset_conditional_estimate": 8.405
    }
  },
  "estimate_label": "METADATA_RATE_ESTIMATE_ONLY_NOT_EXACT: no additional mmCIF downloads or structural/PoseBusters/leakage measurements were performed on the remaining undownloaded entries"
}
```

## Symmetric-homomultimer rescue feasibility (hypothesis only)

- subtype candidates: **128**; structural pass: **88**; PoseBusters pass: **83** (version `0.3.1`; docking_or_inference_used=`False`)
- structural rejects: `{"covalent_struct_conn": 12, "occupancy_not_one": 28}`
- PoseBusters status counts: `{"pass": 83, "reject": 5}`

### Leakage against cached prior/G4 references

```json
{
  "pdb_id_overlap_with_prior_all_including_g4": 3,
  "exact_ligand_overlap": 10,
  "ligand_tanimoto_ge_0.85": 10,
  "binding_site_default_ge_0.40": 31,
  "binding_site_short_ge_0.40": 33
}
```

| mode | frozen clean | rescue pre-LIT | rescue post-LIT | net gain | union after rescue | hard-min met after |
|---|---:|---:|---:|---:|---:|---|
| `default_fident_strict_stage1_artifact` | 47 | 0 | 0 | 0 | 47 | False |
| `default_fident_strict_mm_site_literal` | 46 | 0 | 0 | 0 | 46 | False |
| `seq_id_mode_short` | 89 | 2 | 2 | 2 | 91 | False |
| `global_pairwise_verified` | 82 | 1 | 1 | 1 | 83 | False |

- LIT-PCBA rescue scan status: `COMPLETED`; summary: `{"elapsed_sec": 112.65, "invalid_smiles": 0, "max_tanimoto": 1.0, "n_exact_overlap": 4, "n_lit_rows_scanned": 1565523, "n_queries": 83, "n_tanimoto_ge_0.85": 4}`
- overlap with existing PB-pass/clean sets:
```json
{
  "existing_772_pb_pass_pdb_ids_count": 772,
  "existing_772_pb_pass_pdb_ids_intersection_with_rescue_pb_pass": 0,
  "existing_772_pb_pass_pdb_ids_intersection_with_rescue_pre_clean_by_mode": {
    "default_fident_strict_stage1_artifact": 0,
    "default_fident_strict_mm_site_literal": 0,
    "seq_id_mode_short": 0,
    "global_pairwise_verified": 0
  },
  "rescue_pb_pass_pdb_ids": [
    "10DJ",
    "28NK",
    "30HT",
    "34EE",
    "34XV",
    "38KF",
    "44AD",
    "44ID",
    "8S1A",
    "8YEV",
    "8ZIA",
    "9B2E",
    "9C92",
    "9CML",
    "9F78",
    "9GFU",
    "9GVP",
    "9GW3",
    "9GW4",
    "9GW8",
    "9GWB",
    "9GWE",
    "9GWH",
    "9GWI",
    "9GWL",
    "9GWQ",
    "9GWR",
    "9GWS",
    "9GWX",
    "9GX0",
    "9GX1",
    "9GX6",
    "9GX7",
    "9GXD",
    "9GZ7",
    "9GZA",
    "9GZB",
    "9GZE",
    "9I3Q",
    "9I6E",
    "9IGC",
    "9IGG",
    "9IWW",
    "9IWX",
    "9IWZ",
    "9IX0",
    "9IX3",
    "9JEM",
    "9JVK",
    "9JVL",
    "9MBV",
    "9N4U",
    "9NCT",
    "9P5I",
    "9QFZ",
    "9QG0",
    "9QG2",
    "9QG4",
    "9QOS",
    "9R9G",
    "9RHS",
    "9RJ8",
    "9RTM",
    "9T5S",
    "9T5Y",
    "9T60",
    "9TDQ",
    "9TFD",
    "9TFE",
    "9TFF",
    "9TFG",
    "9TFH",
    "9TFI",
    "9TFJ",
    "9TNH",
    "9TNI",
    "9U5V",
    "9WMG",
    "9WZK",
    "9WZL",
    "9XRJ",
    "9Z6D",
    "9ZB3"
  ],
  "exact_ligand_overlap_with_existing_772_pb_pass_count": 3,
  "exact_ligand_overlap_with_existing_772_pb_pass_pdb_ids": [
    "9QOS",
    "9WZK",
    "9WZL"
  ],
  "tanimoto_ge_0.85_with_existing_772_pb_pass_count": 4,
  "tanimoto_ge_0.85_with_existing_772_pb_pass_pdb_ids": [
    "9GWL",
    "9QOS",
    "9WZK",
    "9WZL"
  ],
  "max_cross_tanimoto_with_existing_772_pb_pass": 1.0,
  "local_full_chain_sequence_overlap_with_existing_772_pb_pass_count": 70,
  "local_full_chain_sequence_overlap_with_existing_772_pb_pass_pdb_ids": [
    "10DJ",
    "30HT",
    "34EE",
    "34XV",
    "44AD",
    "44ID",
    "8S1A",
    "8YEV",
    "8ZIA",
    "9C92",
    "9F78",
    "9GFU",
    "9GVP",
    "9GW3",
    "9GW4",
    "9GW8",
    "9GWB",
    "9GWE",
    "9GWH",
    "9GWI",
    "9GWL",
    "9GWQ",
    "9GWR",
    "9GWS",
    "9GWX",
    "9GX0",
    "9GX1",
    "9GX6",
    "9GX7",
    "9GXD",
    "9GZ7",
    "9GZA",
    "9GZB",
    "9GZE",
    "9I3Q",
    "9I6E",
    "9IGC",
    "9IGG",
    "9IWW",
    "9IWX",
    "9IWZ",
    "9IX0",
    "9IX3",
    "9JEM",
    "9JVK",
    "9JVL",
    "9MBV",
    "9N4U",
    "9NCT",
    "9QFZ",
    "9QG0",
    "9QG2",
    "9QG4",
    "9QOS",
    "9R9G",
    "9RHS",
    "9RJ8",
    "9RTM",
    "9T5S",
    "9TDQ",
    "9TFD",
    "9TFE",
    "9TFF",
    "9TFG",
    "9TFH",
    "9TFI",
    "9TFJ",
    "9WMG",
    "9Z6D",
    "9ZB3"
  ],
  "definition": "PB-pass PDB-ID intersection is expected zero because the rescue cohort and existing PB-pass cohort are disjoint structural-filter partitions of the same selected entries; ligand cross-overlap and local sequence overlap quantify shared chemical/sequence space; clean intersections are reported dynamically per mode."
}
```

## Unified span-coverage clustering/sequence sensitivity (contract-change only)

### Self clustering

| definition | clusters | largest | unique edges | qualifying rows |
|---|---:|---:|---:|---:|
| `A_local_fident_ge_0.30_unconstrained_coverage` | 58 | 603 | 7165 | 13664 |
| `B_unified_full_chain_span_coverage_ge_0.80_fident_ge_0.30` | 225 | 68 | 4240 | 8709 |
| `B_legacy_alnlen_ratio_diagnostic_only` | 223 | 68 | 4266 | 8767 |

- note: The local fident>=0.30 unconstrained-coverage clustering merges on local sequence identity without a full-chain span requirement. Short-domain hits and gap-inflated alignments can chain candidates together; the largest local component is therefore not evidence of a single series deposition or a single full-chain homolog. The unified definition requires fident>=0.30 AND query/target aligned-span coverage >=0.80 computed from alignment coordinates by the shared core; its exact cluster count/largest size are reported dynamically in the table.

### Unified span full-chain sequence rejection + clean sensitivity

- unified span rejected queries: **581**; local fident rejected: **702**; legacy alnlen diagnostic rejected: **586**

| base reason set | local pre-LIT | local post-LIT | span pre-LIT | span post-LIT | delta post-LIT |
|---|---:|---:|---:|---:|---:|
| `short_mode_site_base` | 56 | 47 | 143 | 120 | 73 |
| `default_strict_mm_site_base` | 55 | 46 | 141 | 118 | 72 |

## G4 exclusion-pool scope sensitivity (contract-change only, NOT applied)

- other-prior ligand universe check:
```json
{
  "n_canonical_smiles": 5478,
  "n_inchikeys": 5758,
  "n_fingerprints": 5478,
  "plus_full_g4_scope_matches_raw_ref_ligands_smiles": true,
  "plus_full_g4_scope_matches_raw_ref_ligands_inchikeys": true,
  "raw_ref_ligands_smiles_count": 7050,
  "raw_ref_ligands_inchikeys_count": 7312,
  "combined_smiles_count": 7050,
  "combined_inchikeys_count": 7312
}
```

| scope | PDB IDs | canonical SMILES | InChIKeys | seq hashes | default clean | net gain default | short clean | net gain short | global clean | net gain global |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `full_raw_g4_pool` | 17075 | 1810 | 1810 | 1263 | 47 | 0 | 89 | 0 | 82 | 0 |
| `verified_455_pdb_ids` | 455 | 280 | 349 | 448 | 58 | 11 | 115 | 26 | 122 | 40 |
| `clean_71_groups` | 79 | 57 | 57 | 33 | 58 | 11 | 116 | 27 | 114 | 32 |

```json
{
  "full_raw_g4_pool": {
    "scope_counts": {
      "pdb_ids": 17075,
      "ligand_canonical_smiles": 1810,
      "ligand_inchikeys": 1810,
      "target_sequence_hashes": 1263,
      "ligand_fingerprints": 1810
    },
    "candidate_overlap_with_scope": {
      "pb_pass_772": {
        "candidate_count": 772,
        "pdb_id_overlap_count": 34,
        "ligand_exact_overlap_count": 28,
        "ligand_tanimoto_ge_0.85_overlap_count": 32,
        "full_chain_sequence_overlap_count": 613,
        "binding_site_overlap_count": 30
      },
      "default_fident_strict_clean": {
        "candidate_count": 47,
        "pdb_id_overlap_count": 0,
        "ligand_exact_overlap_count": 0,
        "ligand_tanimoto_ge_0.85_overlap_count": 0,
        "full_chain_sequence_overlap_count": 0,
        "binding_site_overlap_count": 1
      },
      "seq_id_mode_short_clean": {
        "candidate_count": 89,
        "pdb_id_overlap_count": 0,
        "ligand_exact_overlap_count": 0,
        "ligand_tanimoto_ge_0.85_overlap_count": 0,
        "full_chain_sequence_overlap_count": 34,
        "binding_site_overlap_count": 1
      },
      "global_pairwise_clean": {
        "candidate_count": 82,
        "pdb_id_overlap_count": 0,
        "ligand_exact_overlap_count": 0,
        "ligand_tanimoto_ge_0.85_overlap_count": 0,
        "full_chain_sequence_overlap_count": 31,
        "binding_site_overlap_count": 2
      }
    },
    "candidate_selection_2800_pdb_overlap_count": 99,
    "modified_leakage_recompute": {
      "base_reason_counts": {
        "pdb_id_overlap": 46,
        "exact_ligand_overlap": 138,
        "ligand_tanimoto_ge_0.85": 142,
        "binding_site_default_ge_0.40": 151,
        "binding_site_short_ge_0.40": 190
      },
      "full_chain_local_rejected_count": 702,
      "full_chain_short_rejected_count": 628,
      "global_pairwise_rejected_count": 361,
      "net_clean_gain_vs_frozen": {
        "default_fident_strict_stage1_artifact": {
          "frozen_post_lit_clean_count": 47,
          "narrowed_post_lit_clean_count": 47,
          "net_clean_gain_count": 0,
          "new_clean_pdb_ids": [],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 47,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        },
        "default_fident_strict_mm_site_literal": {
          "frozen_post_lit_clean_count": 46,
          "narrowed_post_lit_clean_count": 46,
          "net_clean_gain_count": 0,
          "new_clean_pdb_ids": [],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 46,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        },
        "seq_id_mode_short": {
          "frozen_post_lit_clean_count": 89,
          "narrowed_post_lit_clean_count": 89,
          "net_clean_gain_count": 0,
          "new_clean_pdb_ids": [],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 89,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        },
        "global_pairwise_verified": {
          "frozen_post_lit_clean_count": 82,
          "narrowed_post_lit_clean_count": 82,
          "net_clean_gain_count": 0,
          "new_clean_pdb_ids": [],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 82,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        }
      },
      "full_scope_reproduces_frozen_counts": {
        "default_fident_strict_stage1_artifact": true,
        "default_fident_strict_mm_site_literal": true,
        "seq_id_mode_short": true,
        "global_pairwise_verified": true
      }
    }
  },
  "verified_455_pdb_ids": {
    "scope_counts": {
      "pdb_ids": 455,
      "ligand_canonical_smiles": 280,
      "ligand_inchikeys": 349,
      "target_sequence_hashes": 448,
      "ligand_fingerprints": 280
    },
    "candidate_overlap_with_scope": {
      "pb_pass_772": {
        "candidate_count": 772,
        "pdb_id_overlap_count": 1,
        "ligand_exact_overlap_count": 6,
        "ligand_tanimoto_ge_0.85_overlap_count": 9,
        "full_chain_sequence_overlap_count": 39,
        "binding_site_overlap_count": 0
      },
      "default_fident_strict_clean": {
        "candidate_count": 47,
        "pdb_id_overlap_count": 0,
        "ligand_exact_overlap_count": 0,
        "ligand_tanimoto_ge_0.85_overlap_count": 0,
        "full_chain_sequence_overlap_count": 0,
        "binding_site_overlap_count": 0
      },
      "seq_id_mode_short_clean": {
        "candidate_count": 89,
        "pdb_id_overlap_count": 0,
        "ligand_exact_overlap_count": 0,
        "ligand_tanimoto_ge_0.85_overlap_count": 0,
        "full_chain_sequence_overlap_count": 0,
        "binding_site_overlap_count": 0
      },
      "global_pairwise_clean": {
        "candidate_count": 82,
        "pdb_id_overlap_count": 0,
        "ligand_exact_overlap_count": 0,
        "ligand_tanimoto_ge_0.85_overlap_count": 0,
        "full_chain_sequence_overlap_count": 0,
        "binding_site_overlap_count": 0
      }
    },
    "candidate_selection_2800_pdb_overlap_count": 2,
    "modified_leakage_recompute": {
      "base_reason_counts": {
        "pdb_id_overlap": 17,
        "exact_ligand_overlap": 124,
        "ligand_tanimoto_ge_0.85": 128,
        "binding_site_default_ge_0.40": 142,
        "binding_site_short_ge_0.40": 174
      },
      "full_chain_local_rejected_count": 691,
      "full_chain_short_rejected_count": 599,
      "global_pairwise_rejected_count": 348,
      "net_clean_gain_vs_frozen": {
        "default_fident_strict_stage1_artifact": {
          "frozen_post_lit_clean_count": 47,
          "narrowed_post_lit_clean_count": 58,
          "net_clean_gain_count": 11,
          "new_clean_pdb_ids": [
            "37MF",
            "44HW",
            "44IB",
            "44IC",
            "8Z3J",
            "9BQA",
            "9BQC",
            "9BQD",
            "9LZI",
            "9RM6",
            "9Z19"
          ],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 47,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        },
        "default_fident_strict_mm_site_literal": {
          "frozen_post_lit_clean_count": 46,
          "narrowed_post_lit_clean_count": 57,
          "net_clean_gain_count": 11,
          "new_clean_pdb_ids": [
            "37MF",
            "44HW",
            "44IB",
            "44IC",
            "9BQA",
            "9BQC",
            "9BQD",
            "9LZI",
            "9QMZ",
            "9RM6",
            "9Z19"
          ],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 46,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        },
        "seq_id_mode_short": {
          "frozen_post_lit_clean_count": 89,
          "narrowed_post_lit_clean_count": 115,
          "net_clean_gain_count": 26,
          "new_clean_pdb_ids": [
            "29QS",
            "37MF",
            "44HW",
            "44IB",
            "44IC",
            "7I9K",
            "7I9L",
            "7I9N",
            "7I9P",
            "7I9S",
            "7I9X",
            "7IA3",
            "7IA4",
            "7IA5",
            "7IAC",
            "7IAM",
            "8Z31",
            "8Z3J",
            "9BQA",
            "9BQC",
            "9BQD",
            "9KJN",
            "9RM6",
            "9ULH",
            "9WY0",
            "9WY5"
          ],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 89,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        },
        "global_pairwise_verified": {
          "frozen_post_lit_clean_count": 82,
          "narrowed_post_lit_clean_count": 122,
          "net_clean_gain_count": 40,
          "new_clean_pdb_ids": [
            "37MF",
            "44HW",
            "44IB",
            "44IC",
            "7I9K",
            "7I9L",
            "7I9N",
            "7I9P",
            "7I9S",
            "7I9X",
            "7IA3",
            "7IA4",
            "7IA5",
            "7IAC",
            "7IAM",
            "8Z31",
            "8Z3J",
            "9BQA",
            "9BQC",
            "9BQD",
            "9D5G",
            "9KJK",
            "9KJL",
            "9KJM",
            "9KJN",
            "9KJO",
            "9KJP",
            "9KJQ",
            "9KJS",
            "9RCT",
            "9RM6",
            "9TP9",
            "9TPD",
            "9ULH",
            "9WY0",
            "9WY5",
            "9YBT",
            "9YBV",
            "9YBW",
            "9YBX"
          ],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 82,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        }
      },
      "full_scope_reproduces_frozen_counts": null
    }
  },
  "clean_71_groups": {
    "scope_counts": {
      "pdb_ids": 79,
      "ligand_canonical_smiles": 57,
      "ligand_inchikeys": 57,
      "target_sequence_hashes": 33,
      "ligand_fingerprints": 57
    },
    "candidate_overlap_with_scope": {
      "pb_pass_772": {
        "candidate_count": 772,
        "pdb_id_overlap_count": 0,
        "ligand_exact_overlap_count": 0,
        "ligand_tanimoto_ge_0.85_overlap_count": 0,
        "full_chain_sequence_overlap_count": 202,
        "binding_site_overlap_count": 0
      },
      "default_fident_strict_clean": {
        "candidate_count": 47,
        "pdb_id_overlap_count": 0,
        "ligand_exact_overlap_count": 0,
        "ligand_tanimoto_ge_0.85_overlap_count": 0,
        "full_chain_sequence_overlap_count": 0,
        "binding_site_overlap_count": 0
      },
      "seq_id_mode_short_clean": {
        "candidate_count": 89,
        "pdb_id_overlap_count": 0,
        "ligand_exact_overlap_count": 0,
        "ligand_tanimoto_ge_0.85_overlap_count": 0,
        "full_chain_sequence_overlap_count": 8,
        "binding_site_overlap_count": 0
      },
      "global_pairwise_clean": {
        "candidate_count": 82,
        "pdb_id_overlap_count": 0,
        "ligand_exact_overlap_count": 0,
        "ligand_tanimoto_ge_0.85_overlap_count": 0,
        "full_chain_sequence_overlap_count": 0,
        "binding_site_overlap_count": 0
      }
    },
    "candidate_selection_2800_pdb_overlap_count": 0,
    "modified_leakage_recompute": {
      "base_reason_counts": {
        "pdb_id_overlap": 16,
        "exact_ligand_overlap": 123,
        "ligand_tanimoto_ge_0.85": 127,
        "binding_site_default_ge_0.40": 142,
        "binding_site_short_ge_0.40": 174
      },
      "full_chain_local_rejected_count": 691,
      "full_chain_short_rejected_count": 598,
      "global_pairwise_rejected_count": 361,
      "net_clean_gain_vs_frozen": {
        "default_fident_strict_stage1_artifact": {
          "frozen_post_lit_clean_count": 47,
          "narrowed_post_lit_clean_count": 58,
          "net_clean_gain_count": 11,
          "new_clean_pdb_ids": [
            "37MF",
            "44HW",
            "44IB",
            "44IC",
            "8Z3J",
            "9BQA",
            "9BQC",
            "9BQD",
            "9LZI",
            "9RM6",
            "9Z19"
          ],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 47,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        },
        "default_fident_strict_mm_site_literal": {
          "frozen_post_lit_clean_count": 46,
          "narrowed_post_lit_clean_count": 57,
          "net_clean_gain_count": 11,
          "new_clean_pdb_ids": [
            "37MF",
            "44HW",
            "44IB",
            "44IC",
            "9BQA",
            "9BQC",
            "9BQD",
            "9LZI",
            "9QMZ",
            "9RM6",
            "9Z19"
          ],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 46,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        },
        "seq_id_mode_short": {
          "frozen_post_lit_clean_count": 89,
          "narrowed_post_lit_clean_count": 116,
          "net_clean_gain_count": 27,
          "new_clean_pdb_ids": [
            "29QS",
            "37MF",
            "44HW",
            "44IB",
            "44IC",
            "7I9K",
            "7I9L",
            "7I9N",
            "7I9P",
            "7I9S",
            "7I9X",
            "7IA3",
            "7IA4",
            "7IA5",
            "7IAC",
            "7IAM",
            "8Z31",
            "8Z3J",
            "8Z5A",
            "9BQA",
            "9BQC",
            "9BQD",
            "9KJN",
            "9RM6",
            "9ULH",
            "9WY0",
            "9WY5"
          ],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 89,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        },
        "global_pairwise_verified": {
          "frozen_post_lit_clean_count": 82,
          "narrowed_post_lit_clean_count": 114,
          "net_clean_gain_count": 32,
          "new_clean_pdb_ids": [
            "37MF",
            "44HW",
            "44IB",
            "44IC",
            "7I9K",
            "7I9L",
            "7I9N",
            "7I9P",
            "7I9S",
            "7I9X",
            "7IA3",
            "7IA4",
            "7IA5",
            "7IAC",
            "7IAM",
            "8Z31",
            "8Z3J",
            "8Z5A",
            "9BQA",
            "9BQC",
            "9BQD",
            "9D5G",
            "9RM6",
            "9TP9",
            "9TPD",
            "9ULH",
            "9WY0",
            "9WY5",
            "9YBT",
            "9YBV",
            "9YBW",
            "9YBX"
          ],
          "lost_clean_pdb_ids": [],
          "clean_pdb_intersection_count": 82,
          "frozen_clean_count_plus_gain_equals_narrowed": true
        }
      },
      "full_scope_reproduces_frozen_counts": null
    }
  }
}
```

## Zero-run / provenance / environment / resources

```json
{
  "zero_run_audit": {
    "runs": {
      "docking_runs_executed": 0,
      "model_inferences_executed": 0,
      "rmsd_evaluations_executed": 0
    },
    "runs_verified": true,
    "gpu_jobs": 0,
    "audited_action_count": 15,
    "action_kind_counts": {
      "analyze_rescue_leakage": 1,
      "assemble_expansion_outputs": 1,
      "assemble_rescue_feasibility": 1,
      "build_g6_expansion_feasibility_start": 1,
      "classify_ligand_instance_not_one_mmcif": 1,
      "compute_g4_exclusion_scope_sensitivity": 1,
      "compute_undownloaded_metadata_analysis": 1,
      "extract_rescue_query_records": 1,
      "posebusters_crystal_self_check": 1,
      "raw_cache_hash_recheck": 1,
      "rescue_lit_scan_cache_reuse": 1,
      "run_rescue_leakage_searches": 1,
      "run_rescue_vs_existing_sequence_search": 1,
      "span_alignment_generation": 1,
      "symmetric_homomultimer_rescue_structural_replay": 1
    },
    "forbidden_action_records": [],
    "provenance": "Counters are emitted by audit_zero_run_counters() from the runtime action log of build_g6_evidence; the pipeline never invokes docking, rescoring, model inference, RMSD evaluation or GPU jobs on Sealed-R5 in Stage 1.1."
  },
  "environment": {
    "python": "3.10",
    "python_full": "3.10.12",
    "rdkit": "2022.9.5",
    "rdkit_core": "2022.09.5",
    "posebusters": "0.3.1",
    "gemmi": "0.7.5",
    "biopython": "1.81",
    "torch_imported_in_process": false,
    "torch_import_statements_in_g6_modules": 0,
    "zero_torch_import_verified": true
  },
  "resources": {
    "budget": {
      "cpu_threads_cap": 4,
      "ram_cap_gib": 10.0,
      "disk_root_free_min_gib": 25.0,
      "max_worker_processes": 4,
      "gpu_jobs_allowed": 0
    },
    "actual": {
      "disk_free_gib_after": 119.74,
      "vault_size_bytes": 742821827,
      "vault_size_mib": 708.4,
      "within_budget": true
    }
  },
  "raw_input_file_sha256": {
    "structural_filter_results.json": "065653c88e7d48c06c141515db380c9f2470b24b1d1c62e80e9010b2441ebaa1",
    "pb_results2.json": "7db0681d592ad1c508bf5039b49323c669556246f4dd8692ecdd454cd0eb1233",
    "query_candidates.json": "8b4b1290dd558d3644c6097ee80e5b4c25cb21b4355e53df6f87ee5f76d9e1a8",
    "ref_full_map.json": "d8467871ccec46361bfea4c6b227e5e34678d21774f18b43d4a72b76a0669190",
    "ref_site_map.json": "32f713446b244902297077421831b0c66f4c75e754d4e477a4d219622913a4df",
    "ref_ligands.json": "74fad8cc5c1854b10e8de2e79963d4a7b17b7e1951d28fd215f1a24e91e414f2",
    "prior_cohorts.json": "bf23cca4f0ee23aeb238b0530066954ab653256f0b63e45ce7da1bd88d4b0cd5",
    "prior_rcsb_metadata.json": "6027eaee402163b4402e8e831635046a860cf870d603fd7113a27d1a310d69d9",
    "lit_scan_results.json": "b9ca1c74828cec6f45f988de8ba4a44907adf417196e37a41a4ddd17779d5dbc",
    "prefilter_passing2.json": "6390a0a23ea1fce7d60d2ef69537327c4eddd4661140814f3b4b3f63a437bc1a",
    "candidates_selection_2800.json": "b35791289d5b316a88a904fcd2a0d058c9c646b706ca864d2cc12fc8224feed4",
    "download_results.json": "bab3bbf6642d71699e580c5d72a285b36d843ab3ee111401dab1fc3636f53385",
    "mm_full.tsv": "cc5cca26bc9d04d7a6632526a7bb815c9e8f33632254e3bee067aa24c2f3d41c",
    "mm_full_short.tsv": "65e789400946a3450e24d44da3ede4fbbd59c71e2e7f5e383b78975380ff80fd",
    "mm_site.tsv": "272c2e6e00a9a59db3381761751bd350dc7d64f0fd9e309c1d4f490833ff49d3",
    "mm_site_short.tsv": "f611b629ad31d60f2fdfef050c15fd7990b08137ea96ecb1b39a3792f506232f",
    "mm_self.tsv": "83dc188ea86fb299255d320cdfadb4b5a824fbe978b3777b440393022698fdbf",
    "query_full.fasta": "8881ea416d4168a87526d8b5c63609176b99c2bc099314185dd21aa695ccf63c",
    "ref_full.fasta": "c116310396247680d71b387358f4664b7485bb7854931dfa8536343dd078e9d6",
    "ref_site.fasta": "b3c7312e99961a86811b1de7ad2eb3f295bee640fae20ad116fed5ba5fb160ac"
  },
  "derived_new_cache_output_sha256": {
    "lini_classification.json": "7affdde492783e383fb6973c5b13ea3b989296027dcfd660cc50af1bd114360e",
    "symmetric_homomultimer_rescue.json": "1c2f475fb9e43864c7b1e857a53a5745d3eb14aa11b50b6dbaab4d984fd123bd",
    "rescue_query_candidates.json": "b433c709bee1db7572d605d0b1cd83c619068007aa5489121c470317479d0d0a",
    "rescue_query_full.fasta": "b4b557ba0f34189abe1106ab99a202a8cf868d297626c64d790570b66aa5d502",
    "rescue_query_site.fasta": "d47eea5d32eaf2ec88e168c1479bcf567bab40c1e666b350b937cac84f13d80b",
    "rescue_alignment_artifacts.json": "08b8125a1a4ffcba7d04769cbd6837756fae574e8afe11660540803e7649755a",
    "rescue_leakage_analysis.json": "0f0fba98caf2b12aaf2d72a684a2af59cf3ef5a2a1862cab5f1587ab611b4bf1",
    "rescue_vs_existing_artifacts.json": "57b8507a4073fa6606b02b536a19e343da30053218148c95ffdf102cfb576ccc",
    "rescue_lit_scan_results.json": "f9ebc82966d658bfa5c691d59ea70598322a2e8044f658f4a61667423736eb50",
    "span_alignment_artifacts.json": "1868769290925d61ce419b6c44e3e498b87ff1fbf10c723cb697152dfc9b90f6",
    "mm_full_span.tsv": "8ed278dedaa3776cb249433cb1ebacc2643c59e3f7ef93fd86f19e74ebe2e3b5",
    "mm_self_span.tsv": "95facfc3c9464e0d4029825fe3fbcddefbe4782a027ef85678078cdc8bcdcdc2"
  },
  "raw_inputs_unchanged_during_build": true
}
```

## Commands / provenance

```json
[
  {
    "provenance": "cached raw input parsing + shared core",
    "raw_cache_root": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work",
    "files": [
      "structural_filter_results.json",
      "pb_results2.json",
      "query_candidates.json",
      "ref_full_map.json",
      "ref_site_map.json",
      "ref_ligands.json",
      "prior_cohorts.json",
      "prior_rcsb_metadata.json",
      "lit_scan_results.json",
      "prefilter_passing2.json",
      "candidates_selection_2800.json",
      "download_results.json",
      "mm_full.tsv",
      "mm_full_short.tsv",
      "mm_site.tsv",
      "mm_site_short.tsv",
      "mm_self.tsv",
      "query_full.fasta",
      "ref_full.fasta",
      "ref_site.fasta"
    ]
  },
  {
    "provenance": "span-bearing alignment generation commands",
    "commands": [
      [
        "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs",
        "easy-search",
        "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/query_full.fasta",
        "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/query_full.fasta",
        "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_self_span.tsv",
        "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_self_span_tmp",
        "--min-seq-id",
        "0.25",
        "-c",
        "0.0",
        "--cov-mode",
        "0",
        "-s",
        "7.5",
        "--max-seqs",
        "5000",
        "-e",
        "10",
        "--format-output",
        "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits",
        "--add-self-matches",
        "1",
        "--threads",
        "4"
      ],
      [
        "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs",
        "easy-search",
        "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/query_full.fasta",
        "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/ref_full.fasta",
        "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_full_span.tsv",
        "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_full_span_tmp",
        "--min-seq-id",
        "0.25",
        "-c",
        "0.0",
        "--cov-mode",
        "0",
        "-s",
        "7.5",
        "--max-seqs",
        "5000",
        "-e",
        "10",
        "--format-output",
        "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits",
        "--threads",
        "4"
      ]
    ]
  },
  {
    "provenance": "rescue MMseqs2 verified searches",
    "searches": {
      "rescue_full_local": {
        "command": [
          "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs",
          "easy-search",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/rescue_query_full.fasta",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/ref_full.fasta",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_rescue_full.tsv",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_rescue_full_tmp",
          "--min-seq-id",
          "0.25",
          "-c",
          "0.0",
          "--cov-mode",
          "0",
          "-s",
          "7.5",
          "--max-seqs",
          "5000",
          "-e",
          "10",
          "--format-output",
          "query,target,fident,alnlen,qlen,tlen,evalue",
          "--threads",
          "4"
        ],
        "rows": 7825
      },
      "rescue_full_short": {
        "command": [
          "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs",
          "easy-search",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/rescue_query_full.fasta",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/ref_full.fasta",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_rescue_full_short.tsv",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_rescue_full_short_tmp",
          "--min-seq-id",
          "0.25",
          "-c",
          "0.0",
          "--cov-mode",
          "0",
          "-s",
          "7.5",
          "--max-seqs",
          "5000",
          "-e",
          "10",
          "--seq-id-mode",
          "1",
          "--format-output",
          "query,target,fident,alnlen,qlen,tlen,evalue",
          "--threads",
          "4"
        ],
        "rows": 3038
      },
      "rescue_site_local": {
        "command": [
          "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs",
          "easy-search",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/rescue_query_site.fasta",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/ref_site.fasta",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_rescue_site.tsv",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_rescue_site_tmp",
          "--min-seq-id",
          "0.25",
          "-c",
          "0.0",
          "--cov-mode",
          "0",
          "-s",
          "7.5",
          "--max-seqs",
          "5000",
          "-e",
          "10",
          "--format-output",
          "query,target,fident,alnlen,qlen,tlen,evalue",
          "--threads",
          "4"
        ],
        "rows": 370
      },
      "rescue_site_short": {
        "command": [
          "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs",
          "easy-search",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/rescue_query_site.fasta",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/ref_site.fasta",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_rescue_site_short.tsv",
          "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_rescue_site_short_tmp",
          "--min-seq-id",
          "0.25",
          "-c",
          "0.0",
          "--cov-mode",
          "0",
          "-s",
          "7.5",
          "--max-seqs",
          "5000",
          "-e",
          "10",
          "--seq-id-mode",
          "1",
          "--format-output",
          "query,target,fident,alnlen,qlen,tlen,evalue",
          "--threads",
          "4"
        ],
        "rows": 355
      }
    }
  },
  {
    "provenance": "PoseBusters crystal self-check rescue replay",
    "version": "0.3.1",
    "configs": [
      "dock",
      "redock"
    ],
    "crystal_protein_ligand_only": true,
    "docking_or_inference_used": false
  },
  {
    "provenance": "LIT-PCBA ligand library rescue scan",
    "lit_scan_summary": {
      "n_queries": 83,
      "n_lit_rows_scanned": 1565523,
      "invalid_smiles": 0,
      "n_exact_overlap": 4,
      "n_tanimoto_ge_0.85": 4,
      "max_tanimoto": 1.0,
      "elapsed_sec": 112.65
    },
    "lit_scan_manifest_sha256": "f41a272636fb04e18e8b70ad0276a362dd452ec1c8c8ccf41b3bda2399092403",
    "workers": 4
  },
  {
    "provenance": "G4 scope caches read-only",
    "g4_source_files": {
      "g4_exclusion_pool.json": "292f687313e73f5f58c7caea83897fe47df3b2e69b24173629d7fa0a64e60604",
      "candidate_deduped.json": "9fd67a861d5a5a2e4dff5d8512e05a1014d5b5cdec5ce1a92af2e276582ac448",
      "leakage_final.json": "257689993cfb532b41bc7319ba78ad5c35d92cece2ec812b7dc4c35af0958262",
      "candidate_mmcif_confirmed.json": "2dc42eff451bdc2f5194530b54761a55db7a58f13446262bfc83b7acdce807a2"
    }
  },
  {
    "provenance": "build_g6_expansion_feasibility invocation",
    "cache_root": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work",
    "vault_root": "/home/betelgeuze/.betelgeuze/sealed_r5_vault",
    "worker_commit_sha": "4cd04bf8b66a0afb26530d90a6a6c50b6974634f",
    "generated_at_utc": "2026-12-26T06:34:38Z"
  }
]
```

## Honest limitations

- All expansion results are hypothesis/contract-change sensitivities only; frozen Stage-1 evidence remains BLOCKED and unchanged; locked_v1 remains absent; no vault sealing, downloads, docking, rescoring, model inference or RMSD were executed.
- ligand_instance_not_one classification counts all non-water nonpolymer CCDs (including ions/solvents/cofactors) as heterogeneous multi-ligand components; symmetric homomultimer criterion uses identical entity sequences, one copy per chain and pairwise contact-signature Jaccard >= 0.80; borderline contact differences near 5.0 A are a documented ambiguity.
- Symmetric-homomultimer rescue uses one deterministic representative copy for the PoseBusters 0.3.1 crystal self-check and applies the frozen leakage thresholds against cached prior/G4 references; rescued clean counts are hypothetical and not merged into Stage 1. LIT-PCBA rescue scan status: COMPLETED.
- Undownloaded-entry survivor counts are metadata rate estimates only (no downloads/structures); clearly labeled estimates, not exact measurements.
- G4 exclusion scope narrowing and unified span-coverage definitions are contract-change sensitivities NOT applied to Stage 1; frozen Stage-1 counts and filters are untouched.
