# Step 11 Stage 1 G6 — Sealed-R5 Lock-1 (BLOCKED)

- status: **BLOCKED** — FEWER_THAN_HARD_MIN_100_CLEAN_CANDIDATES_AFTER_ALL_FROZEN_FILTERS_NO_WEAKENING; locked_v1 absent; sealed manifest null.
- base_sha `275e69427abb6fb401c1e25d3d39376db6dab5ec`; worker_commit_sha `cde39579bb93e22ac2f6a8d663d58045c74a75e7` (evidence committed separately).
- all claim flags False; docking_runs_executed=0, model_inferences_executed=0, rmsd_evaluations_executed=0; Stage 2 not started.

## Frozen temporal cutoff / RCSB query
- X-RAY DIFFRACTION, resolution <=2.5A, R_free <=0.28, nonpolymer>=1, release >=2025-01-01T00:00:00Z; RCSB PDB CC0 1.0; 14,146 total entries, GraphQL metadata returned 14,146.

## Funnel (exact counts)
```json
{
  "rcsb_search_total_entries": 14146,
  "graphql_metadata_returned": 14146,
  "graphql_metadata_missing": 0,
  "prefilter": {
    "total_entries": 14146,
    "rfree_and_res_pass": 13326,
    "ccd_excl_id": 23396,
    "entry_no_passing_ligand": 10160,
    "ligand_pass": 3333,
    "tetra_unspecified": 3992,
    "name_excluded": 1426,
    "rfree_fail": 820,
    "heavy_atoms": 2015,
    "mw": 403,
    "double_unspecified": 289,
    "rdkit_invalid": 135,
    "rotors": 173,
    "element": 82,
    "no_smiles": 5
  },
  "prefilter_entries_with_passing_ligand": 3166,
  "candidate_selection": {
    "downloaded_requested": 2800,
    "downloaded_ok": 2800,
    "prefilter_entries_not_downloaded": 366
  },
  "structural_filter": {
    "candidate_entries": 2800,
    "ligand_instance_not_one": 1012,
    "occupancy_not_one": 830,
    "struct_pass": 837,
    "covalent_struct_conn": 118,
    "altloc_present": 1,
    "heavy_atom_count_struct": 2
  },
  "posebusters_crystal_self_check": {
    "pass": 772,
    "": 772,
    "reject": 65,
    "rdkit_sanitize_failed": 25,
    "template_atom_mismatch": 10,
    "pb_failed": 30
  }
}
```

## PoseBusters 0.3.1 crystal self-check
- 837 structural passes -> 772 pass both dock+redock 100% boolean PASS; no docking/inference; rejects: PB failed 30, RDKit sanitize 25, template mismatch 10.

## Leakage audit (MMseqs2 15-6f452, ECFP4, exact ligand, PDB IDs, LIT scan)
```json
{
  "prior_cohorts_audited": {
    "R3.5-train-4269": {
      "count": 4269,
      "ids_checksum_sha256_newline": "0fd396695efafa3d74d15e77fbd61245bdd95d3efaa3ebc57042bb4b1620dbbe"
    },
    "Sealed-R3-180": {
      "count": 180,
      "ids_checksum_sha256_newline": "5adf5147d74292008131e564923f398990eaa79b7c510df03b6f2bccb9477fcc"
    },
    "Sealed-R4-Drug-120": {
      "count": 120,
      "ids_checksum_sha256_newline": "3ad8697adb4b29107fb2a69c3cf9bcd2b56a4246f2df147ff7838b1faaec4d4d"
    },
    "CASF-85": {
      "count": 85,
      "ids_checksum_sha256_newline": "244a5c8d3bc2a7c6e69de57b6c8a568fd43f5b6c1773ef6e05b44c5e2919103f"
    },
    "CASF-2016-285": {
      "count": 285,
      "ids_checksum_sha256_newline": "57dd9906a036a72e8c51e6adcd4061516f81ab1851c85ea4a6b398f68905362c"
    },
    "PoseBusters-120": {
      "count": 120,
      "ids_checksum_sha256_newline": "b0c860537fefcc2f7c7b83d2b51bf817609740b66fd1d4eb9889850b03475324"
    },
    "PB-Unseen-100": {
      "count": 100,
      "ids_checksum_sha256_newline": "51d9c2d6ee7f7cb60cfd159b8ccdccf79589c991185b7a3f6a5e9dd505c1f5d3"
    },
    "LIT-PCBA-10": {
      "count": 10,
      "ids_checksum_sha256_newline": "7034266ca34ff3b7919dec61f5b867a0a08c34de31315eed8eed94cbee37f8fe"
    },
    "G4-BindingDB-pool": {
      "count": 17075,
      "ids_checksum_sha256_newline": "659b7c21487b3f31fbf388dba7783809e6cdb2d7b9c935e7bbfcdc171a63aa2e"
    }
  },
  "cluster_val_note": "Cluster-Val-534 is a subset of R3.5-train-4269 (534 val IDs); both are excluded by the union train manifest and listed separately below.",
  "prior_cohort_manifest_counts": {
    "R3.5-train-4269": 4269,
    "Sealed-R3-180": 180,
    "Sealed-R4-Drug-120": 120,
    "CASF-85": 85,
    "CASF-2016-285": 285,
    "PoseBusters-120": 120,
    "PB-Unseen-100": 100,
    "LIT-PCBA-10": 10,
    "G4-BindingDB-pool": 17075,
    "Cluster-Val-534": 534
  },
  "g4_exclusion_pool": {
    "path": "/tmp/step11_stage1/g4_exclusion_pool.json",
    "sha256": "292f687313e73f5f58c7caea83897fe47df3b2e69b24173629d7fa0a64e60604",
    "pdb_id_count": 17075,
    "ligand_inchikey_count": 1810,
    "chain_sequence_count": 1263,
    "qualified_verified_pdb_ids": 455
  },
  "unique_prior_pdb_ids_including_g4": 21548,
  "unique_prior_g4_full_sequences": 4775,
  "unique_prior_g4_ligands_canonical_smiles": 7050,
  "mmseqs2": {
    "release": "15-6f452",
    "binary_path": "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs",
    "binary_sha256": "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7",
    "full_chain_threshold_exclusive": 0.3,
    "binding_site_threshold_exclusive": 0.4,
    "binding_site_cutoff_angstrom": 5.0,
    "true_crystal_site_reference_sequences": 308,
    "site_reference_full_chain_fallback_sequences": 4775,
    "true_site_reference_cohorts": [
      "Sealed-R3-180",
      "Sealed-R4-Drug-120"
    ],
    "full_chain_default_fident_ge_0.30_queries": 702,
    "full_chain_global_verified_ge_0.30_queries": 361,
    "binding_site_ge_0.40_queries": 151
  },
  "ligand": {
    "morgan_radius": 2,
    "morgan_nbits": 2048,
    "tanimoto_threshold_exclusive": 0.85,
    "exact_inchikey_or_canonical_smiles_overlap": "zero_allowed",
    "exact_overlap_queries": 138,
    "tanimoto_ge_0.85_queries": 142,
    "lit_pcba_scan": {
      "n_lit_rows_scanned": 1565523,
      "invalid_smiles": 0,
      "n_exact_overlap": 61,
      "n_tanimoto_ge_0.85": 107,
      "max_tanimoto": 1.0,
      "elapsed_sec": 167.1
    },
    "lit_pcba_scan_queries_union": 107
  },
  "pdb_id_overlap_with_prior_all_and_g4_pool_count": 46,
  "n_pb_pass_audited": 772,
  "self_mmseqs2_clusters_fident_ge_0.30": 58,
  "largest_cluster": 603,
  "clusters_ge_150_available": false,
  "clean_global_clusters": 16,
  "clean_prior_pdb_id_overlap": 0,
  "clean_overlap_by_cohort": {
    "R3.5-train-4269": 0,
    "Sealed-R3-180": 0,
    "Sealed-R4-Drug-120": 0,
    "CASF-85": 0,
    "CASF-2016-285": 0,
    "PoseBusters-120": 0,
    "PB-Unseen-100": 0,
    "LIT-PCBA-10": 0,
    "G4-BindingDB-pool": 0,
    "Cluster-Val-534": 0
  },
  "clean_candidates_zero_leakage_assertion": true
}
```

## Final clean counts (hard min 100, target 150)
```json
{
  "mmseqs2_default_fident_strict_after_LIT": 47,
  "mmseqs2_seq_id_mode_shorter_after_LIT": 89,
  "global_pairwise_verified_after_LIT": 82,
  "hard_min_required": 100,
  "target_n": 150,
  "blocked_hard_min_not_met": true
}
```
- **BLOCKED**; filters not weakened; Lock-1 not sealed; `locked_v1` does not exist; candidate inventory (772 PB passes) persistent compact manifest sha256 `b6d35a19d7aa22ff80bc4563e9fe0bcfd5a8c70e6b698c2e15f4295d33ac6e85`.

## Vault / resource accounting
```json
{
  "vault": {
    "path": "/home/betelgeuze/.betelgeuze/sealed_r5_vault",
    "candidates_dir": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/candidates",
    "locked_v1_path": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1",
    "locked_v1_exists": false,
    "read_only_lock_created": false,
    "raw_data_in_git": false,
    "vault_size_bytes": 731736239,
    "candidate_files_cached": 2947
  },
  "resources": {
    "budget_estimate": {
      "cpu_threads_cap": 8,
      "ram_cap_gib": 10.0,
      "disk_root_free_min_gib": 25.0,
      "gpu_jobs": 0,
      "estimated_cpu_workers": 4
    },
    "actual": {
      "max_worker_processes": 4,
      "root_free_gib_before": 120,
      "root_free_gib_after": 121,
      "disk_growth_gib": -1,
      "vault_size_mib": 697.8,
      "within_budget": true
    }
  }
}
```

## Honest limitations

- BLOCKED: fewer than hard-min 100 clean candidates under all strict full-chain/ligand/site criteria (47 default MMseqs2 fident, 89 shorter-length normalized, 82 global-pairwise verified after LIT scan). No filters weakened; Lock-1 not sealed; locked_v1 absent; sealed manifest null.
- 366 prefilter-qualified entries (of 3166) were not downloaded; 2800 top by resolution/Rfree were downloaded and fully audited.
- Binding-site reference sequences are true crystal <=5A sequences for Sealed-R3/R4 (308 unique); for other prior cohorts and G4 pool only sequences without persistent coords were available, so full-chain sequences were used as a conservative binding-site fallback reference (4775 unique).
- LIT-PCBA ligand library scan used canonical SMILES exact overlap and ECFP4 Tanimoto (1,565,523 rows); exact InChIKey matching for LIT library not computed (w1 litscan likewise reports canonical SMILES + Tanimoto).
- No docking/rescoring/model inference/RMSD evaluation was run on Sealed-R5; only experimental crystal structure quality self-checks (gemmi/RDKit/PoseBusters 0.3.1) were performed.
- Target N>=150 not reached; hard minimum 100 also not reached; replenishing candidates requires a new owner-approved Stage 1 rerun/preregistration without relaxing frozen thresholds.
