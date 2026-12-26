# Step 11 Stage 1.3 — G6 Separate-Protocol v2 Feasibility Audit (Priority 313)

- **Label:** `PROPOSED_V2_FEASIBILITY_ONLY`
- **applied_to_stage1=false**; **applied_to_stage1_evidence=false**; **locked_v1_exists=false**; **vault_sealed=false**
- **docking_runs_executed=0**; **model_inferences_executed=0**; **rmsd_evaluations_executed=0**
- **schema:** `betelgeuze.step11_stage1_3_w3_g6_313_feasibility/1.0.0`; **stage:** `STEP11_STAGE1_3_RESEARCH_DISCOVERY`
- **base_commit:** `f4b84b921b06f3055a52f00f2e69fcf03e220ed2`; **branch:** `w3/step11-stage1-3-g6-313`; **worker_code_commit_sha:** `d225591e83e5b3228efede6e699509161648dd2f`; **generated_at_utc:** `2026-12-26T19:05:00Z`
- **claim_flags:** `{"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false}`
- **overall verdict:** `DOES_NOT_CLOSE_150_INDEPENDENT_CLUSTER_GAP_UNDER_ANY_BASELINE`
- **delivered total clusters vs 150 target:** `{"default_47": 16, "global_pairwise_82": 42, "seq_id_mode_89": 45, "span_sensitivity_A_120": 60, "span_sensitivity_B_118": 62}`; **exact deficits:** `{"default_47": 134, "global_pairwise_82": 108, "seq_id_mode_89": 105, "span_sensitivity_A_120": 90, "span_sensitivity_B_118": 88}`

## Exact scope reconstruction (229 + 84 = 313, zero overlap)

- symmetric-with-other-nonpoly 529 buckets: `{"no_other_nonpoly_within_5A": 229, "only_non_solvent_other_within_5A": 148, "only_solvent_or_buffer_within_5A": 84, "solvent_or_buffer_and_other_within_5A": 68}`
- priority strata counts: `{"stratum_229_no_other_pooled": 229, "stratum_84_solvent_only_pooled": 84}`; total `313`; zero overlap: **True**; verified: **True**
- Stage-1.2.1 evidence match: **True**; excluded 529 buckets: `{"only_non_solvent_other_within_5A": 148, "solvent_or_buffer_and_other_within_5A": 68}`
- missing CIFs in pooled scope: 0

Strata IDs:
- `stratum_229_no_other_pooled` (229): `10OQ, 12AL, 12AX, 12AY, 13AH, 13DF, 13LZ, 13SH, 13SK, 13SL, 13SO, 14CK, 14CM, 14CN, 14CQ, 14VQ, 14XX, 23ES, 23FW, 29OI, 30EH, 30EJ, 30HG, 30NQ, 30OB, 30ZO, 30ZQ, 31UH, 31UL, 31UQ, 31UX, 32QY, 32SA, 32SH, 34JY, 35UA, 37BG, 37EU, 38GO, 38YE, 38YL, 45NZ, 46BV, 7HKA, 7HQT, 7HQZ, 7HR0, 7HR1, 7HRJ, 7HS9, 7HSB, 7HSG, 7HSL, 7HSY, 7HSZ, 7HT1, 7HT2, 7HT5, 7HTG, 7HTP, 7HTX, 7HU1, 7I14, 8QM5, 8QS3, 8QSC, 8QSD, 8QSE, 8QSF, 8QSH, 8S18, 8S60, 8S6Y, 8S77, 8S88, 8TT8, 8Y2B, 8ZWP, 8ZWR, 8ZWW, 8ZWY, 8ZX3, 9BAI, 9BAJ, 9BG8, 9BQ7, 9BQ9, 9BQB, 9BR3, 9CMK, 9D04, 9D12, 9DLT, 9DRO, 9E3T, 9E42, 9EGA, 9EW5, 9F8N, 9F9V, 9FNU, 9FNV, 9FW1, 9GKG, 9GR3, 9GS1, 9H2W, 9H7B, 9H7C, 9H7I, 9H7J, 9H7K, 9H7M, 9H7N, 9H7O, 9H7P, 9H9D, 9HI1, 9HLY, 9HMC, 9HMR, 9HT8, 9HYH, 9HYT, 9HZH, 9I1S, 9I51, 9I53, 9I76, 9ID4, 9IDO, 9IE1, 9IE9, 9IEQ, 9IET, 9IFI, 9IFL, 9IGE, 9J2Y, 9JIS, 9KKI, 9LGL, 9LGN, 9LGV, 9LID, 9LIO, 9M6D, 9MAH, 9MB3, 9MPY, 9MS5, 9MY6, 9N06, 9NHG, 9NHR, 9NHT, 9NIC, 9NTG, 9NWU, 9O06, 9O07, 9O08, 9OXR, 9OXT, 9P0T, 9PUY, 9Q45, 9Q5S, 9Q5X, 9Q5Y, 9QAC, 9QAD, 9QB5, 9QKQ, 9QMR, 9QNS, 9QOC, 9QOI, 9QOK, 9QPB, 9QPL, 9QS5, 9R2J, 9R3H, 9R3J, 9R3K, 9R3M, 9R3O, 9R9K, 9RDF, 9RHT, 9RHX, 9RI5, 9RJ4, 9RJ7, 9RJR, 9RLO, 9RM2, 9RSB, 9RXL, 9S0O, 9S2L, 9S2M, 9S2N, 9S2O, 9S9L, 9SIV, 9SIX, 9SIY, 9SIZ, 9SJ1, 9SJP, 9SZZ, 9U7G, 9U7S, 9UAY, 9VEQ, 9VS9, 9VSB, 9W1A, 9W2L, 9WB2, 9YDM, 9YSI, 9YSP, 9YYF, 9Z0D, 9ZB2, 9ZU3`
- `stratum_84_solvent_only_pooled` (84): `10OO, 10OU, 13CV, 14CO, 14CP, 14CS, 22WM, 28OD, 29OK, 34CJ, 46BX, 7HRM, 7HRT, 7HRW, 7HS2, 7HS3, 7HS5, 7HSX, 7HT7, 7HTO, 7HTR, 7HU7, 8RIB, 8S16, 8S17, 8W11, 8Y27, 9D11, 9F8H, 9F8I, 9F8J, 9F8L, 9F8M, 9F8O, 9F8P, 9F8Q, 9F8R, 9F8S, 9G0G, 9G45, 9GC5, 9GNF, 9H2T, 9HI0, 9HPH, 9IA6, 9IFG, 9M0B, 9MHS, 9MVQ, 9NBX, 9NTE, 9NTF, 9NTH, 9OPK, 9OWB, 9Q64, 9Q66, 9Q6I, 9QKB, 9QKJ, 9R6N, 9RI0, 9RI3, 9RIY, 9RTL, 9S02, 9S04, 9S64, 9SE8, 9SIW, 9SJ0, 9SQS, 9SVW, 9SW1, 9SX4, 9SZM, 9UHC, 9UHI, 9UO8, 9VLJ, 9VMB, 9WLV, 9XVS`

## Per-pocket <=5.0 A audit (non-pooled)

- entries checked: 313; missing CIFs: 0; total copies audited: 761; cleaner-than-pooled candidates: **32**
- canonical selection rule: min over copies of (bucket_rank [no_other_nonpoly=0, only_solvent_or_buffer=1, any_non_solvent_other=2], n_nonsolvent_contact_residues, n_nonsolvent_contact_ccds, n_contact_residues, n_contact_ccds, chain_name, seqid_num, seqid_icode, copy_index); ties broken deterministically by chain/residue order

Pooled-vs-per-pocket crosstab:
```json
{
  "no_other_nonpoly_within_5A": {
    "no_other_nonpoly_within_5A": 229,
    "only_solvent_or_buffer_within_5A": 0,
    "solvent_or_buffer_and_other_within_5A": 0,
    "only_non_solvent_other_within_5A": 0
  },
  "only_solvent_or_buffer_within_5A": {
    "no_other_nonpoly_within_5A": 32,
    "only_solvent_or_buffer_within_5A": 52,
    "solvent_or_buffer_and_other_within_5A": 0,
    "only_non_solvent_other_within_5A": 0
  },
  "solvent_or_buffer_and_other_within_5A": {
    "no_other_nonpoly_within_5A": 0,
    "only_solvent_or_buffer_within_5A": 0,
    "solvent_or_buffer_and_other_within_5A": 0,
    "only_non_solvent_other_within_5A": 0
  },
  "only_non_solvent_other_within_5A": {
    "no_other_nonpoly_within_5A": 0,
    "only_solvent_or_buffer_within_5A": 0,
    "solvent_or_buffer_and_other_within_5A": 0,
    "only_non_solvent_other_within_5A": 0
  }
}
```

- per-pocket cleanest counts: `{"no_other_nonpoly_within_5A": 261, "only_non_solvent_other_within_5A": 0, "only_solvent_or_buffer_within_5A": 52, "solvent_or_buffer_and_other_within_5A": 0}`
- canonical copy stats: chains `{"A": 264, "AAA": 4, "AaA": 2, "B": 35, "BBB": 1, "C": 3, "D": 2, "E": 1, "J": 1}`; heavy atoms `{"max": 68.0, "mean": 22.38658146964856, "median": 20.0, "min": 10.0, "n": 313}`

## PoseBusters 0.3.1 crystal self-check (all 313 canonical copies)

- version: `0.3.1`; configs: `['dock', 'redock']`; checked: 313; **pass: 232**, **reject: 81**
- status counts: `{"pass": 232, "reject": 81}`; reason counts: `{"pb_failed": 32, "rdkit_sanitize_failed": 2, "template_atom_mismatch": 47}`
- by stratum: `{"stratum_229_no_other_pooled": {"pass": 169, "reject": 60}, "stratum_84_solvent_only_pooled": {"pass": 63, "reject": 21}}`
- per-check failure breakdown: `{"double_bond_flatness": 4, "internal_energy": 2, "minimum_distance_to_protein": 62, "volume_overlap_with_protein": 4}`
- docking_or_inference_used: `False`; crystal_protein_ligand_only: `True`

## MMseqs2 leakage audit + LIT-PCBA scan

- new PB-pass queries: `232`; stratum counts `{"stratum_229_no_other_pooled": 169, "stratum_84_solvent_only_pooled": 63}`
- PDB ID overlap: 15; exact ligand overlap: 49; Tanimoto>=0.85: 49
- full-chain local/short rejects: 192/163; span-full-chain rejects: 148; global pairwise rejects: 95
- binding-site status: `PARTIAL_3D_SITE_UNVERIFIED` (true crystal `308` vs fallback `4775`, fallback status `UNKNOWN`)
- LIT-PCBA scan rows: 1565523 (declared total 1565523); exact hits: 22; Tanimoto>=0.85 hits: 32

## Net independent-cluster increment vs all five frozen Stage-1.1 baselines

| baseline | baseline clean | rescued clean (229/84) | new independent clusters | total clusters after union | delta vs baseline | merged baseline clusters | delivered clean | deficit to 150 clusters | verdict |
|---|---:|---|---:|---:|---:|---:|---:|---:|---|
| `Default 47` | 47 | 22 (14/8) | 1 | 16 | 1 | 0 | 69 | 134 | `DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS` |
| `Seq-id-mode 89` | 89 | 37 (24/13) | 10 | 45 | 10 | 0 | 126 | 105 | `DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS` |
| `Global-pairwise 82` | 82 | 36 (24/12) | 9 | 42 | 9 | 0 | 118 | 108 | `DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS` |
| `Span-sensitivity-A 120` | 120 | 43 (29/14) | 14 | 60 | 14 | 0 | 163 | 90 | `DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS` |
| `Span-sensitivity-B 118` | 118 | 44 (29/15) | 15 | 62 | 15 | 0 | 162 | 88 | `DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS` |

- overall verdict: **`DOES_NOT_CLOSE_150_INDEPENDENT_CLUSTER_GAP_UNDER_ANY_BASELINE`**; delivered total clusters range `{"max": 62, "min": 16}` vs target 150
- Stage-1.1 existing-772 cluster regression: `{"canonical_unified_span_ge_0.80_fident_ge_0.30": {"computed_cluster_count": 225, "computed_largest_cluster": 68, "matches_stage1_1_reference": true, "stage1_1_reference_cluster_count": 225, "stage1_1_reference_largest_cluster": 68}, "legacy_alnlen_ge_0.80_diagnostic_only": {"computed_cluster_count": 223, "computed_largest_cluster": 68, "matches_stage1_1_reference": true, "stage1_1_reference_cluster_count": 223, "stage1_1_reference_largest_cluster": 68}, "local_fident_ge_0.30_unconstrained": {"computed_cluster_count": 58, "computed_largest_cluster": 603, "matches_stage1_1_reference": true, "stage1_1_reference_cluster_count": 58, "stage1_1_reference_largest_cluster": 603}}`
- canonical rule: core.is_full_chain_hit(fident>=0.30, query_span_coverage>=0.80, target_span_coverage>=0.80) on span-bearing full-chain sequences; undirected connected components via shared core

### New independent clusters by baseline (canonical unified span rule)
```json
{
  "default_47": {
    "new_independent_clusters_by_stratum_type": {
      "stratum_229_only": 0,
      "stratum_84_only": 0,
      "mixed_strata": 1
    },
    "new_clean_rescued_attached_to_baseline_clusters_count": 0,
    "new_independent_cluster_members": [
      {
        "rescued_pdb_ids": [
          "7HQT",
          "7HRM",
          "7HRW",
          "7HS2",
          "7HS3",
          "7HS5",
          "7HS9",
          "7HSB",
          "7HSG",
          "7HSL",
          "7HSY",
          "7HT1",
          "7HT2",
          "7HTG",
          "7HTO",
          "7HTP",
          "7HTR",
          "7HTX",
          "7HU1",
          "7HU7",
          "9GS1",
          "9HLY"
        ],
        "rescued_count": 22,
        "cluster_size": 22,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 14,
          "stratum_84_solvent_only_pooled": 8
        },
        "stratum_type": "mixed_strata"
      }
    ],
    "sensitivity_cluster_counts_by_rule": {
      "canonical_unified_span_ge_0.80_fident_ge_0.30": {
        "baseline_clusters": 15,
        "baseline_largest_cluster": 20,
        "union_clusters": 16,
        "union_largest_cluster": 22,
        "new_independent_clusters": 1,
        "total_clusters_after_union_minus_baseline": 1,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 134,
        "cluster_target_met": false
      },
      "local_fident_ge_0.30_unconstrained": {
        "baseline_clusters": 15,
        "baseline_largest_cluster": 20,
        "union_clusters": 16,
        "union_largest_cluster": 22,
        "new_independent_clusters": 1,
        "total_clusters_after_union_minus_baseline": 1,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 134,
        "cluster_target_met": false
      },
      "legacy_alnlen_ge_0.80_diagnostic_only": {
        "baseline_clusters": 15,
        "baseline_largest_cluster": 20,
        "union_clusters": 16,
        "union_largest_cluster": 22,
        "new_independent_clusters": 1,
        "total_clusters_after_union_minus_baseline": 1,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 134,
        "cluster_target_met": false
      }
    }
  },
  "seq_id_mode_89": {
    "new_independent_clusters_by_stratum_type": {
      "stratum_229_only": 6,
      "stratum_84_only": 3,
      "mixed_strata": 1
    },
    "new_clean_rescued_attached_to_baseline_clusters_count": 0,
    "new_independent_cluster_members": [
      {
        "rescued_pdb_ids": [
          "13LZ"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "29OI"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "38GO"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "7HQT",
          "7HRM",
          "7HRW",
          "7HS2",
          "7HS3",
          "7HS5",
          "7HS9",
          "7HSB",
          "7HSG",
          "7HSL",
          "7HSY",
          "7HT1",
          "7HT2",
          "7HTG",
          "7HTO",
          "7HTP",
          "7HTR",
          "7HTX",
          "7HU1",
          "7HU7",
          "9GS1",
          "9HLY"
        ],
        "rescued_count": 22,
        "cluster_size": 22,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 14,
          "stratum_84_solvent_only_pooled": 8
        },
        "stratum_type": "mixed_strata"
      },
      {
        "rescued_pdb_ids": [
          "8RIB"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 1
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9G0G"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 1
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9QMR",
          "9QOC",
          "9QOI",
          "9QOK",
          "9QPB"
        ],
        "rescued_count": 5,
        "cluster_size": 5,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 5,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9SVW",
          "9SW1",
          "9SZM"
        ],
        "rescued_count": 3,
        "cluster_size": 3,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 3
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9YYF"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9ZB2"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      }
    ],
    "sensitivity_cluster_counts_by_rule": {
      "canonical_unified_span_ge_0.80_fident_ge_0.30": {
        "baseline_clusters": 35,
        "baseline_largest_cluster": 20,
        "union_clusters": 45,
        "union_largest_cluster": 22,
        "new_independent_clusters": 10,
        "total_clusters_after_union_minus_baseline": 10,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 105,
        "cluster_target_met": false
      },
      "local_fident_ge_0.30_unconstrained": {
        "baseline_clusters": 30,
        "baseline_largest_cluster": 20,
        "union_clusters": 36,
        "union_largest_cluster": 22,
        "new_independent_clusters": 6,
        "total_clusters_after_union_minus_baseline": 6,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 114,
        "cluster_target_met": false
      },
      "legacy_alnlen_ge_0.80_diagnostic_only": {
        "baseline_clusters": 35,
        "baseline_largest_cluster": 20,
        "union_clusters": 45,
        "union_largest_cluster": 22,
        "new_independent_clusters": 10,
        "total_clusters_after_union_minus_baseline": 10,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 105,
        "cluster_target_met": false
      }
    }
  },
  "global_pairwise_82": {
    "new_independent_clusters_by_stratum_type": {
      "stratum_229_only": 6,
      "stratum_84_only": 2,
      "mixed_strata": 1
    },
    "new_clean_rescued_attached_to_baseline_clusters_count": 0,
    "new_independent_cluster_members": [
      {
        "rescued_pdb_ids": [
          "13LZ"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "29OI"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "38GO"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "7HQT",
          "7HRM",
          "7HRW",
          "7HS2",
          "7HS3",
          "7HS5",
          "7HS9",
          "7HSB",
          "7HSG",
          "7HSL",
          "7HSY",
          "7HT1",
          "7HT2",
          "7HTG",
          "7HTO",
          "7HTP",
          "7HTR",
          "7HTX",
          "7HU1",
          "7HU7",
          "9GS1",
          "9HLY"
        ],
        "rescued_count": 22,
        "cluster_size": 22,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 14,
          "stratum_84_solvent_only_pooled": 8
        },
        "stratum_type": "mixed_strata"
      },
      {
        "rescued_pdb_ids": [
          "9G0G"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 1
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9QMR",
          "9QOC",
          "9QOI",
          "9QOK",
          "9QPB"
        ],
        "rescued_count": 5,
        "cluster_size": 5,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 5,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9SVW",
          "9SW1",
          "9SZM"
        ],
        "rescued_count": 3,
        "cluster_size": 3,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 3
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9YYF"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9ZB2"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      }
    ],
    "sensitivity_cluster_counts_by_rule": {
      "canonical_unified_span_ge_0.80_fident_ge_0.30": {
        "baseline_clusters": 33,
        "baseline_largest_cluster": 20,
        "union_clusters": 42,
        "union_largest_cluster": 22,
        "new_independent_clusters": 9,
        "total_clusters_after_union_minus_baseline": 9,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 108,
        "cluster_target_met": false
      },
      "local_fident_ge_0.30_unconstrained": {
        "baseline_clusters": 28,
        "baseline_largest_cluster": 20,
        "union_clusters": 34,
        "union_largest_cluster": 22,
        "new_independent_clusters": 6,
        "total_clusters_after_union_minus_baseline": 6,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 116,
        "cluster_target_met": false
      },
      "legacy_alnlen_ge_0.80_diagnostic_only": {
        "baseline_clusters": 33,
        "baseline_largest_cluster": 20,
        "union_clusters": 42,
        "union_largest_cluster": 22,
        "new_independent_clusters": 9,
        "total_clusters_after_union_minus_baseline": 9,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 108,
        "cluster_target_met": false
      }
    }
  },
  "span_sensitivity_A_120": {
    "new_independent_clusters_by_stratum_type": {
      "stratum_229_only": 9,
      "stratum_84_only": 4,
      "mixed_strata": 1
    },
    "new_clean_rescued_attached_to_baseline_clusters_count": 2,
    "new_independent_cluster_members": [
      {
        "rescued_pdb_ids": [
          "13LZ"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "29OI"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "38GO"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "7HQT",
          "7HRM",
          "7HRW",
          "7HS2",
          "7HS3",
          "7HS5",
          "7HS9",
          "7HSB",
          "7HSG",
          "7HSL",
          "7HSY",
          "7HT1",
          "7HT2",
          "7HTG",
          "7HTO",
          "7HTP",
          "7HTR",
          "7HTX",
          "7HU1",
          "7HU7",
          "9GS1",
          "9HLY"
        ],
        "rescued_count": 22,
        "cluster_size": 22,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 14,
          "stratum_84_solvent_only_pooled": 8
        },
        "stratum_type": "mixed_strata"
      },
      {
        "rescued_pdb_ids": [
          "8RIB"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 1
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9CMK"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9G0G"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 1
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9QMR",
          "9QOC",
          "9QOI",
          "9QOK",
          "9QPB"
        ],
        "rescued_count": 5,
        "cluster_size": 5,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 5,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9S02"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 1
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9SVW",
          "9SW1",
          "9SZM"
        ],
        "rescued_count": 3,
        "cluster_size": 3,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 3
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9YDM"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9YSP"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9YYF"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9ZB2"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      }
    ],
    "sensitivity_cluster_counts_by_rule": {
      "canonical_unified_span_ge_0.80_fident_ge_0.30": {
        "baseline_clusters": 46,
        "baseline_largest_cluster": 20,
        "union_clusters": 60,
        "union_largest_cluster": 22,
        "new_independent_clusters": 14,
        "total_clusters_after_union_minus_baseline": 14,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 90,
        "cluster_target_met": false
      },
      "local_fident_ge_0.30_unconstrained": {
        "baseline_clusters": 36,
        "baseline_largest_cluster": 20,
        "union_clusters": 44,
        "union_largest_cluster": 22,
        "new_independent_clusters": 9,
        "total_clusters_after_union_minus_baseline": 8,
        "baseline_components_merged_by_rescued": 1,
        "cluster_deficit_to_150": 106,
        "cluster_target_met": false
      },
      "legacy_alnlen_ge_0.80_diagnostic_only": {
        "baseline_clusters": 46,
        "baseline_largest_cluster": 20,
        "union_clusters": 60,
        "union_largest_cluster": 22,
        "new_independent_clusters": 14,
        "total_clusters_after_union_minus_baseline": 14,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 90,
        "cluster_target_met": false
      }
    }
  },
  "span_sensitivity_B_118": {
    "new_independent_clusters_by_stratum_type": {
      "stratum_229_only": 9,
      "stratum_84_only": 5,
      "mixed_strata": 1
    },
    "new_clean_rescued_attached_to_baseline_clusters_count": 2,
    "new_independent_cluster_members": [
      {
        "rescued_pdb_ids": [
          "13LZ"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "29OI"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "38GO"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "7HQT",
          "7HRM",
          "7HRW",
          "7HS2",
          "7HS3",
          "7HS5",
          "7HS9",
          "7HSB",
          "7HSG",
          "7HSL",
          "7HSY",
          "7HT1",
          "7HT2",
          "7HTG",
          "7HTO",
          "7HTP",
          "7HTR",
          "7HTX",
          "7HU1",
          "7HU7",
          "9GS1",
          "9HLY"
        ],
        "rescued_count": 22,
        "cluster_size": 22,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 14,
          "stratum_84_solvent_only_pooled": 8
        },
        "stratum_type": "mixed_strata"
      },
      {
        "rescued_pdb_ids": [
          "8RIB"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 1
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9CMK"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9G0G"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 1
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9NBX"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 1
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9QMR",
          "9QOC",
          "9QOI",
          "9QOK",
          "9QPB"
        ],
        "rescued_count": 5,
        "cluster_size": 5,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 5,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9S02"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 1
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9SVW",
          "9SW1",
          "9SZM"
        ],
        "rescued_count": 3,
        "cluster_size": 3,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 0,
          "stratum_84_solvent_only_pooled": 3
        },
        "stratum_type": "stratum_84_only"
      },
      {
        "rescued_pdb_ids": [
          "9YDM"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9YSP"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9YYF"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      },
      {
        "rescued_pdb_ids": [
          "9ZB2"
        ],
        "rescued_count": 1,
        "cluster_size": 1,
        "stratum_counts": {
          "stratum_229_no_other_pooled": 1,
          "stratum_84_solvent_only_pooled": 0
        },
        "stratum_type": "stratum_229_only"
      }
    ],
    "sensitivity_cluster_counts_by_rule": {
      "canonical_unified_span_ge_0.80_fident_ge_0.30": {
        "baseline_clusters": 47,
        "baseline_largest_cluster": 20,
        "union_clusters": 62,
        "union_largest_cluster": 22,
        "new_independent_clusters": 15,
        "total_clusters_after_union_minus_baseline": 15,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 88,
        "cluster_target_met": false
      },
      "local_fident_ge_0.30_unconstrained": {
        "baseline_clusters": 37,
        "baseline_largest_cluster": 20,
        "union_clusters": 45,
        "union_largest_cluster": 22,
        "new_independent_clusters": 9,
        "total_clusters_after_union_minus_baseline": 8,
        "baseline_components_merged_by_rescued": 1,
        "cluster_deficit_to_150": 105,
        "cluster_target_met": false
      },
      "legacy_alnlen_ge_0.80_diagnostic_only": {
        "baseline_clusters": 47,
        "baseline_largest_cluster": 20,
        "union_clusters": 62,
        "union_largest_cluster": 22,
        "new_independent_clusters": 15,
        "total_clusters_after_union_minus_baseline": 15,
        "baseline_components_merged_by_rescued": 0,
        "cluster_deficit_to_150": 88,
        "cluster_target_met": false
      }
    }
  }
}
```

## Zero-run / non-sealing guard / provenance

- `locked_v1_exists=False`; `vault_sealed=False`; `docking_runs_executed=0`; `model_inferences_executed=0`; `rmsd_evaluations_executed=0`
- action audit verified: `True`; audited actions: 9; gpu_jobs: 0; forbidden records: 0
- raw inputs unchanged during run: `True`; candidate mmCIFs unchanged: `True`

## Limitations / unknowns

- PROPOSED_V2_FEASIBILITY_ONLY: proposed separate-protocol v2 analysis only; NOT applied to Stage 1 or Stage-1.1 evidence; no docking/rescoring/model inference/RMSD, no network/downloads, no GPU, no vault sealing, locked_v1 absent.
- Priority scope: 313 unique symmetric candidates = 229 no-other-nonpoly + 84 solvent-only pooled-proximity strata with zero overlap; the remaining 216 529-symmetric entries (68 solvent+other, 148 only non-solvent) are outside this priority scope and remain UNKNOWN_SEPARATE_SCOPE.
- Per-pocket <=5.0 A audit evaluated each chosen copy separately; missing CIFs=0, copies cleaner than pooled classification=32; canonical copy selection rule is deterministic and documented; pooled no-contact does not certify absence of allosteric/electrostatic interference.
- PoseBusters 0.3.1 crystal self-check only (dock+redock boolean all-true, crystal protein+ligand coordinates, full_report=False); pass=232/313 overall by stratum: {'stratum_229_no_other_pooled': {'pass': 169, 'reject': 60}, 'stratum_84_solvent_only_pooled': {'pass': 63, 'reject': 21}}. This is not docking/pose prediction/RMSD evaluation.
- Binding-site reference status remains PARTIAL_3D_SITE_UNVERIFIED: true crystal 3D references=308 vs full-chain fallback references=4775 (fallback status UNKNOWN); no certified 3D-binding-site zero-leakage claim is made for the fallback portion.
- G4 exclusion-pool file availability: The optional /tmp g4_exclusion_pool.json file is absent at audit time; G4 exclusion is still enforced through the cached raw prior_cohorts.json G4-BindingDB-pool cohort plus ref_full_map/ref_ligands entries built from that pool (counts verified above). (G4 PDB IDs=17075, ligands=1810).
- MMseqs2 leakage thresholds are frozen (fident>=0.30 / span coverage>=0.80 both sides unified; binding site >=0.40; ECFP4 Tanimoto >=0.85; exact InChIKey/SMILES; PDB ID exclusion; full LIT-PCBA scan 1565523 rows verified against declared row total); no filters weakened.
- Canonical independent clustering uses full-chain span>=0.80 & fident>=0.30 via shared core; delivered total independent clusters by baseline={'default_47': 16, 'seq_id_mode_89': 45, 'global_pairwise_82': 42, 'span_sensitivity_A_120': 60, 'span_sensitivity_B_118': 62}; exact deficits to 150={'default_47': 134, 'seq_id_mode_89': 105, 'global_pairwise_82': 108, 'span_sensitivity_A_120': 90, 'span_sensitivity_B_118': 88}; overall verdict=DOES_NOT_CLOSE_150_INDEPENDENT_CLUSTER_GAP_UNDER_ANY_BASELINE.
