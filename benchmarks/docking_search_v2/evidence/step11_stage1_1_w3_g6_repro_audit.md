# Step 11 Stage 1.1 — G6 Sealed-R5 Reproduction Audit (Stage 1.1 Remediation)

- **schema:** `betelgeuze.step11_stage1_1_w3_g6_repro_audit/1.0.0`
- **contract:** `betelgeuze.step11_stage1_1_contract/1.0.0` — stage `STEP11_STAGE1_1_REMEDIATION_ONLY`
- **worker_commit_sha:** `4cd04bf8b66a0afb26530d90a6a6c50b6974634f`
- **generated_at_utc:** `2026-12-26T06:34:37Z`
- **status:** **BLOCKED** — `FEWER_THAN_HARD_MIN_CLEAN_CANDIDATES_AFTER_ALL_FROZEN_FILTERS_NO_WEAKENING`
- **lock_state:** `LOCK1_NOT_SEALED_BLOCKED`; `locked_v1_exists=False`; `sealed_r5_manifest_sha256=None`
- **runs:** `{"docking_runs_executed": 0, "model_inferences_executed": 0, "rmsd_evaluations_executed": 0}` (derived by action audit, see below)
- **claim flags (all False):** `{"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false}`

## Out-of-git script -> version-controlled pipeline function map

```json
{
  "pb_filter.py": [
    "posebusters_check_one_candidate",
    "run_posebusters_crystal_self_check",
    "summarize_posebusters_from_raw"
  ],
  "analyze_leakage2.py": [
    "compute_leakage_components",
    "compute_leakage_modes",
    "analyze_leakage_modes_from_cache"
  ],
  "global_verify.py": [
    "verify_global_pairwise",
    "compute_global_pairwise_rejections"
  ],
  "build_evidence.py": [
    "build_g6_evidence",
    "write_g6_evidence",
    "render_g6_evidence_markdown",
    "summarize_g6_counts_from_raw"
  ]
}
```

## Frozen thresholds / protocol constants

- temporal cutoff: `2025-01-01T00:00:00Z`
- full-chain fident >= `0.3`, span coverage >= `0.8` (shared core predicate); template/local fident >= `0.3`
- binding-site identity >= `0.4`, cutoff `5.0` A; ECFP4 Morgan r=`2` bits=`2048` Tanimoto >= `0.85`
- hard minimum N=`100`, target N=`150`

## Dynamic funnel (raw cached inputs)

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
    "prefilter_entries_not_downloaded": 366,
    "download_status_counts": {
      "cached": 1793,
      "ok": 1007
    }
  },
  "structural_filter": {
    "candidate_entries": 2800,
    "struct_pass": 837,
    "combined_status_reason_counts": {
      "altloc_present": 1,
      "covalent_struct_conn": 118,
      "heavy_atom_count_struct": 2,
      "ligand_instance_not_one": 1012,
      "occupancy_not_one": 830,
      "pass": 837,
      "reject": 1963
    },
    "altloc_present": 1,
    "covalent_struct_conn": 118,
    "heavy_atom_count_struct": 2,
    "ligand_instance_not_one": 1012,
    "occupancy_not_one": 830
  },
  "posebusters_crystal_self_check": {
    "pass": 772,
    "reject": 65,
    "reject_reasons": {
      "pb_failed": 30,
      "rdkit_sanitize_failed": 25,
      "template_atom_mismatch": 10
    },
    "entries": 837
  }
}
```

## P1-02 binding-site 3D verification status

- top-level `binding_site_3d_verification_status = "PARTIAL_3D_SITE_UNVERIFIED"`
- true crystal 3D reference sequences: **308** (cohorts: ['Sealed-R3-180', 'Sealed-R4-Drug-120'])
- full-chain fallback reference sequences: **4775** (status: `UNKNOWN`; cohorts: ['CASF-2016-285', 'CASF-85', 'G4-BindingDB-pool', 'LIT-PCBA-10', 'PB-Unseen-100', 'PoseBusters-120', 'R3.5-train-4269', 'Sealed-R3-180', 'Sealed-R4-Drug-120'])
- certified 3D-binding-site zero-leakage: **False**
- caveat: Conservative full-chain fallback binding-site references are unverified for 3D binding-site geometry; global binding_site_3d_verification_status is PARTIAL_3D_SITE_UNVERIFIED and no certified 3D-binding-site zero-leakage claim is made for the fallback portion.

## Leakage audit (dynamically recomputed from raw caches)

- PB-pass audited: **772**
- PDB ID overlap (all prior + G4 pool): **46**
- exact ligand overlap: **138**; ECFP4 Tanimoto >= 0.85: **142**
- binding-site >= 0.40 (default strict): **151**; (short mode): **190**
- full-chain default local fident >= 0.30: **702**; global pairwise verified rejected: **361**
- LIT-PCBA ligand scan union: **107** queries (1565523 library rows scanned)
- clean prior PDB overlap: **0**; zero-leakage assertion: **True**

## Clean modes and Stage-1 regression counts

```json
{
  "clean_counts": {
    "mmseqs2_default_fident_strict_after_LIT": 47,
    "mmseqs2_seq_id_mode_shorter_after_LIT": 89,
    "global_pairwise_verified_after_LIT": 82,
    "hard_min_required": 100,
    "target_n": 150,
    "blocked_hard_min_not_met": true,
    "best_mode_clean_count": 89,
    "target_n_met": false,
    "pre_lit_clean_counts_by_mode": {
      "default_fident_strict_stage1_artifact": 56,
      "default_fident_strict_mm_site_literal": 55,
      "seq_id_mode_short": 107,
      "global_pairwise_verified": 99
    },
    "default_fident_mm_site_literal_variant": {
      "pre_lit_clean_count": 55,
      "post_lit_clean_count": 46
    },
    "default_fident_stage1_artifact_variant": {
      "pre_lit_clean_count": 56,
      "post_lit_clean_count": 47
    },
    "stage1_old_evidence_match_note": "Old Stage-1 evidence clean count 47 matches the dynamically recomputed Stage-1 artifact mode; the literal strict mm_site.tsv base variant yields the transparently reported distinct counts (pre-LIT 55, post-LIT 46)."
  },
  "clean_modes": {
    "default_fident_strict_stage1_artifact": {
      "definition": "mm_full.tsv core.is_local_hit fident>=0.30 (any coverage) with short-mode base PDB/exact/tanimoto/site rejections (mm_site_short.tsv fident>=0.40 any coverage), then LIT exact/maxsim>=0.85 rejection; reproduces old Stage-1 default-fident clean IDs",
      "n_candidates": 772,
      "base_rejected_count": 312,
      "full_chain_rejected_count": 702,
      "pre_lit_clean_count": 56,
      "post_lit_clean_count": 47,
      "lit_rejected_from_pre_clean_count": 9,
      "pre_lit_clean_pdb_ids": [
        "13SF",
        "13TC",
        "13TD",
        "13TF",
        "13TM",
        "13TP",
        "13TQ",
        "13TR",
        "13TU",
        "13TV",
        "13TZ",
        "13UA",
        "13UB",
        "13UC",
        "13UG",
        "13UH",
        "13UJ",
        "13UM",
        "13UO",
        "13UP",
        "13US",
        "13UU",
        "13UW",
        "13UX",
        "13UY",
        "13UZ",
        "13VA",
        "21CV",
        "21HS",
        "22MJ",
        "8K0V",
        "8VOE",
        "8XQZ",
        "8XR0",
        "8XUE",
        "9C73",
        "9DYX",
        "9E8E",
        "9G1O",
        "9G1P",
        "9G4O",
        "9GV1",
        "9I8W",
        "9JS2",
        "9QMW",
        "9QMZ",
        "9RQ8",
        "9RQA",
        "9S4A",
        "9TAS",
        "9TAU",
        "9TAV",
        "9V89",
        "9VUO",
        "9WGC",
        "9WX1"
      ],
      "post_lit_clean_pdb_ids": [
        "13SF",
        "13TC",
        "13TF",
        "13TQ",
        "13TR",
        "13TU",
        "13UA",
        "13UB",
        "13UC",
        "13UG",
        "13UH",
        "13UJ",
        "13UM",
        "13UO",
        "13US",
        "13UU",
        "13UW",
        "13UX",
        "13UY",
        "13UZ",
        "13VA",
        "21HS",
        "22MJ",
        "8VOE",
        "8XQZ",
        "8XR0",
        "8XUE",
        "9C73",
        "9DYX",
        "9E8E",
        "9G1O",
        "9G1P",
        "9G4O",
        "9I8W",
        "9JS2",
        "9QMW",
        "9QMZ",
        "9RQ8",
        "9RQA",
        "9S4A",
        "9TAS",
        "9TAU",
        "9TAV",
        "9V89",
        "9VUO",
        "9WGC",
        "9WX1"
      ],
      "stage1_artifact_note": "Primary Stage-1 regression mode: reproduces the old Stage-1 default-fident clean IDs/count exactly using short-mode base rejections + default mm_full local full-chain rejection + LIT rejection."
    },
    "default_fident_strict_mm_site_literal": {
      "definition": "mm_full.tsv core.is_local_hit fident>=0.30 (any coverage) with strict default mm_site.tsv base PDB/exact/tanimoto/site rejections (crystal alnlen>=0.8*min(qlen,tlen), fallback alnlen>=0.8*qlen, fident>=0.40), then LIT rejection",
      "n_candidates": 772,
      "base_rejected_count": 275,
      "full_chain_rejected_count": 702,
      "pre_lit_clean_count": 55,
      "post_lit_clean_count": 46,
      "lit_rejected_from_pre_clean_count": 9,
      "pre_lit_clean_pdb_ids": [
        "13SF",
        "13TC",
        "13TD",
        "13TF",
        "13TM",
        "13TP",
        "13TQ",
        "13TR",
        "13TU",
        "13TV",
        "13TZ",
        "13UA",
        "13UB",
        "13UC",
        "13UG",
        "13UH",
        "13UJ",
        "13UM",
        "13UO",
        "13UP",
        "13US",
        "13UU",
        "13UW",
        "13UX",
        "13UY",
        "13UZ",
        "13VA",
        "21CV",
        "21HS",
        "22MJ",
        "8K0V",
        "8VOE",
        "8XQZ",
        "8XUE",
        "8Z3J",
        "9C73",
        "9DYX",
        "9E8E",
        "9G1O",
        "9G1P",
        "9G4O",
        "9GV1",
        "9I8W",
        "9JS2",
        "9QMW",
        "9RQ8",
        "9RQA",
        "9S4A",
        "9TAS",
        "9TAU",
        "9TAV",
        "9V89",
        "9VUO",
        "9WGC",
        "9WX1"
      ],
      "post_lit_clean_pdb_ids": [
        "13SF",
        "13TC",
        "13TF",
        "13TQ",
        "13TR",
        "13TU",
        "13UA",
        "13UB",
        "13UC",
        "13UG",
        "13UH",
        "13UJ",
        "13UM",
        "13UO",
        "13US",
        "13UU",
        "13UW",
        "13UX",
        "13UY",
        "13UZ",
        "13VA",
        "21HS",
        "22MJ",
        "8VOE",
        "8XQZ",
        "8XUE",
        "8Z3J",
        "9C73",
        "9DYX",
        "9E8E",
        "9G1O",
        "9G1P",
        "9G4O",
        "9I8W",
        "9JS2",
        "9QMW",
        "9RQ8",
        "9RQA",
        "9S4A",
        "9TAS",
        "9TAU",
        "9TAV",
        "9V89",
        "9VUO",
        "9WGC",
        "9WX1"
      ],
      "stage1_artifact_note": "Literal strict mm_site.tsv binding-site base variant: pre-LIT matches the old Stage-1 pre-LIT summary count; post-LIT differs from the old Stage-1 artifact because the old artifact used the short-mode base set. Reported transparently without altering either count."
    },
    "seq_id_mode_short": {
      "definition": "mm_full_short.tsv core.is_local_hit fident>=0.30 (any coverage) with short-mode mm_site_short.tsv site rejections (fident>=0.40 any coverage), then LIT rejection",
      "n_candidates": 772,
      "base_rejected_count": 312,
      "full_chain_rejected_count": 628,
      "pre_lit_clean_count": 107,
      "post_lit_clean_count": 89,
      "lit_rejected_from_pre_clean_count": 18,
      "pre_lit_clean_pdb_ids": [
        "13SF",
        "13TC",
        "13TD",
        "13TF",
        "13TM",
        "13TP",
        "13TQ",
        "13TR",
        "13TU",
        "13TV",
        "13TZ",
        "13UA",
        "13UB",
        "13UC",
        "13UG",
        "13UH",
        "13UJ",
        "13UM",
        "13UO",
        "13UP",
        "13US",
        "13UU",
        "13UW",
        "13UX",
        "13UY",
        "13UZ",
        "13VA",
        "21CV",
        "21HS",
        "22MJ",
        "27QY",
        "27RC",
        "27RD",
        "27RE",
        "27RF",
        "28UB",
        "8K0V",
        "8VOE",
        "8XQZ",
        "8XR0",
        "8XUE",
        "9BVI",
        "9C73",
        "9D5G",
        "9DN3",
        "9DYX",
        "9E8E",
        "9G1O",
        "9G1P",
        "9G4O",
        "9GIN",
        "9GV1",
        "9GVE",
        "9H04",
        "9H06",
        "9H0A",
        "9H5H",
        "9H7Q",
        "9H7S",
        "9H7T",
        "9HXV",
        "9I8W",
        "9IAF",
        "9JS2",
        "9KBE",
        "9KJG",
        "9KJH",
        "9KJI",
        "9KJK",
        "9KJL",
        "9KJM",
        "9KJO",
        "9KJP",
        "9KJQ",
        "9KJS",
        "9LIA",
        "9LZI",
        "9LZX",
        "9PFM",
        "9Q9X",
        "9QMW",
        "9QMZ",
        "9RCT",
        "9RDP",
        "9RQ8",
        "9RQA",
        "9S4A",
        "9SHR",
        "9T9E",
        "9T9F",
        "9T9G",
        "9T9H",
        "9TAS",
        "9TAU",
        "9TAV",
        "9TP9",
        "9TPD",
        "9V89",
        "9VUO",
        "9WGC",
        "9WX1",
        "9YBT",
        "9YBV",
        "9YBW",
        "9YBX",
        "9YV3",
        "9Z19"
      ],
      "post_lit_clean_pdb_ids": [
        "13SF",
        "13TC",
        "13TF",
        "13TQ",
        "13TR",
        "13TU",
        "13UA",
        "13UB",
        "13UC",
        "13UG",
        "13UH",
        "13UJ",
        "13UM",
        "13UO",
        "13US",
        "13UU",
        "13UW",
        "13UX",
        "13UY",
        "13UZ",
        "13VA",
        "21HS",
        "22MJ",
        "27QY",
        "27RD",
        "27RE",
        "27RF",
        "28UB",
        "8VOE",
        "8XQZ",
        "8XR0",
        "8XUE",
        "9C73",
        "9D5G",
        "9DYX",
        "9E8E",
        "9G1O",
        "9G1P",
        "9G4O",
        "9GIN",
        "9H04",
        "9H06",
        "9H0A",
        "9H5H",
        "9H7Q",
        "9H7S",
        "9H7T",
        "9I8W",
        "9IAF",
        "9JS2",
        "9KBE",
        "9KJK",
        "9KJL",
        "9KJM",
        "9KJO",
        "9KJP",
        "9KJQ",
        "9KJS",
        "9LIA",
        "9LZI",
        "9LZX",
        "9PFM",
        "9Q9X",
        "9QMW",
        "9QMZ",
        "9RCT",
        "9RQ8",
        "9RQA",
        "9S4A",
        "9SHR",
        "9T9E",
        "9T9F",
        "9T9G",
        "9T9H",
        "9TAS",
        "9TAU",
        "9TAV",
        "9TP9",
        "9TPD",
        "9V89",
        "9VUO",
        "9WGC",
        "9WX1",
        "9YBT",
        "9YBV",
        "9YBW",
        "9YBX",
        "9YV3",
        "9Z19"
      ]
    },
    "global_pairwise_verified": {
      "definition": "short-mode base clean candidates verified by Biopython global PairwiseAligner (match 2, mismatch -1, open -10, extend -0.5; identities/max(1,min(len_a,len_b))>=0.30) against union of mm_full.tsv+mm_full_short.tsv reference targets, then LIT rejection",
      "n_candidates": 772,
      "base_rejected_count": 312,
      "full_chain_rejected_count": 361,
      "pre_lit_clean_count": 99,
      "post_lit_clean_count": 82,
      "lit_rejected_from_pre_clean_count": 17,
      "pre_lit_clean_pdb_ids": [
        "13SF",
        "13TC",
        "13TD",
        "13TF",
        "13TM",
        "13TP",
        "13TQ",
        "13TR",
        "13TU",
        "13TV",
        "13TZ",
        "13UA",
        "13UB",
        "13UC",
        "13UG",
        "13UH",
        "13UJ",
        "13UM",
        "13UO",
        "13UP",
        "13US",
        "13UU",
        "13UW",
        "13UX",
        "13UY",
        "13UZ",
        "13VA",
        "21CV",
        "21HS",
        "22MJ",
        "27QY",
        "27RC",
        "27RD",
        "27RE",
        "27RF",
        "28UB",
        "29QS",
        "8K0V",
        "8VOE",
        "8XQZ",
        "8XR0",
        "8XUE",
        "9BVI",
        "9C73",
        "9DN3",
        "9DYX",
        "9E8E",
        "9G1O",
        "9G1P",
        "9G4O",
        "9GIN",
        "9GV1",
        "9GVE",
        "9H04",
        "9H06",
        "9H0A",
        "9H5H",
        "9H7Q",
        "9H7S",
        "9H7T",
        "9I8W",
        "9IAF",
        "9JS2",
        "9JSY",
        "9K7H",
        "9KBE",
        "9LIA",
        "9LT5",
        "9LT6",
        "9LT7",
        "9LT8",
        "9LWW",
        "9LZI",
        "9LZX",
        "9Q9X",
        "9QMW",
        "9QMZ",
        "9QZR",
        "9QZV",
        "9QZX",
        "9QZZ",
        "9RDP",
        "9RQ8",
        "9RQA",
        "9S4A",
        "9SHR",
        "9T9E",
        "9T9F",
        "9T9G",
        "9T9H",
        "9TAS",
        "9TAU",
        "9TAV",
        "9V89",
        "9VUO",
        "9WGC",
        "9WX1",
        "9YV3",
        "9Z19"
      ],
      "post_lit_clean_pdb_ids": [
        "13SF",
        "13TC",
        "13TF",
        "13TQ",
        "13TR",
        "13TU",
        "13UA",
        "13UB",
        "13UC",
        "13UG",
        "13UH",
        "13UJ",
        "13UM",
        "13UO",
        "13US",
        "13UU",
        "13UW",
        "13UX",
        "13UY",
        "13UZ",
        "13VA",
        "21HS",
        "22MJ",
        "27QY",
        "27RD",
        "27RE",
        "27RF",
        "28UB",
        "29QS",
        "8VOE",
        "8XQZ",
        "8XR0",
        "8XUE",
        "9C73",
        "9DYX",
        "9E8E",
        "9G1O",
        "9G1P",
        "9G4O",
        "9GIN",
        "9H04",
        "9H06",
        "9H0A",
        "9H5H",
        "9H7Q",
        "9H7S",
        "9H7T",
        "9I8W",
        "9IAF",
        "9JS2",
        "9JSY",
        "9K7H",
        "9KBE",
        "9LIA",
        "9LT6",
        "9LT7",
        "9LT8",
        "9LWW",
        "9LZI",
        "9LZX",
        "9Q9X",
        "9QMW",
        "9QMZ",
        "9QZR",
        "9QZV",
        "9RQ8",
        "9RQA",
        "9S4A",
        "9SHR",
        "9T9E",
        "9T9F",
        "9T9G",
        "9T9H",
        "9TAS",
        "9TAU",
        "9TAV",
        "9V89",
        "9VUO",
        "9WGC",
        "9WX1",
        "9YV3",
        "9Z19"
      ]
    }
  }
}
```

## Self-clustering sensitivity (P1-01)

| definition | source spans | clusters | largest | unique edges | qualifying rows |
|---|---|---:|---:|---:|---:|
| `A_local_fident_ge_0.30_unconstrained_coverage` | False | 58 | 603 | 7165 | 13664 |
| `B_unified_full_chain_span_coverage_ge_0.80_fident_ge_0.30` | True | 225 | 68 | 4240 | 8709 |
| `B_legacy_alnlen_ratio_diagnostic_only` | True | 223 | 68 | 4266 | 8767 |

- gap-inflation/short-domain chaining note: The local fident>=0.30 unconstrained-coverage clustering merges on local sequence identity without a full-chain span requirement. Short-domain hits and gap-inflated alignments can chain candidates together; the largest local component is therefore not evidence of a single series deposition or a single full-chain homolog. The unified definition requires fident>=0.30 AND query/target aligned-span coverage >=0.80 computed from alignment coordinates by the shared core; its exact cluster count/largest size are reported dynamically in the table.

## Unified span-coverage sequence sensitivity (contract-change only, NOT applied to Stage 1)

```json
{
  "label": "CONTRACT_CHANGE_SENSITIVITY_NOT_APPLIED_TO_STAGE1: unified span-coverage full-chain definition is a hypothetical protocol change, not the frozen Stage-1 evidence definition",
  "span_rejection_definition": "core.is_full_chain_hit(fident>=0.30, query_span_coverage>=0.80, target_span_coverage>=0.80) over span-bearing query_full.fasta vs ref_full.fasta MMseqs2 search",
  "unified_span_full_chain_rejected_queries": 581,
  "local_fident_full_chain_rejected_queries": 702,
  "legacy_alnlen_full_chain_rejected_queries": 586,
  "rows": [
    {
      "base_reason_set": "short_mode_site_base",
      "base_rejected_count": 312,
      "local_fident_full_chain_rejected_count": 702,
      "unified_span_full_chain_rejected_count": 581,
      "local_pre_lit_clean_count": 56,
      "local_post_lit_clean_count": 47,
      "unified_span_pre_lit_clean_count": 143,
      "unified_span_post_lit_clean_count": 120,
      "delta_post_lit_vs_local": 73,
      "local_clean_is_subset_of_span_clean": true
    },
    {
      "base_reason_set": "default_strict_mm_site_base",
      "base_rejected_count": 275,
      "local_fident_full_chain_rejected_count": 702,
      "unified_span_full_chain_rejected_count": 581,
      "local_pre_lit_clean_count": 55,
      "local_post_lit_clean_count": 46,
      "unified_span_pre_lit_clean_count": 141,
      "unified_span_post_lit_clean_count": 118,
      "delta_post_lit_vs_local": 72,
      "local_clean_is_subset_of_span_clean": true
    }
  ]
}
```

## Zero-run / zero-action provenance

- audited action records: **12**; runs_verified: **True**; gpu_jobs: **0**
- provenance: Counters are emitted by audit_zero_run_counters() from the runtime action log of build_g6_evidence; the pipeline never invokes docking, rescoring, model inference, RMSD evaluation or GPU jobs on Sealed-R5 in Stage 1.1.
- action kind counts:
```json
{
  "binding_site_reference_status": 1,
  "build_g6_evidence_start": 1,
  "compute_leakage_components": 1,
  "compute_leakage_modes": 1,
  "compute_self_cluster_analysis": 1,
  "compute_unified_span_sequence_sensitivity": 1,
  "old_evidence_regression_compare": 1,
  "raw_cache_hash_recheck": 1,
  "raw_cache_read": 1,
  "read_g4_pool_metadata": 1,
  "summarize_g6_counts_from_raw": 1,
  "vault_state_stat": 1
}
```

## Vault state

```json
{
  "path": "/home/betelgeuze/.betelgeuze/sealed_r5_vault",
  "candidates_dir": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/candidates",
  "locked_v1_path": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/locked_v1",
  "locked_v1_exists": false,
  "read_only_lock_created": false,
  "raw_data_in_git": false,
  "vault_size_bytes": 742821827,
  "candidate_files_cached": 2947
}
```

## Raw input SHA-256 and immutability

- raw inputs unchanged during build: **True**

| raw input | sha256 |
|---|---|
| `structural_filter_results.json` | `065653c88e7d48c06c141515db380c9f2470b24b1d1c62e80e9010b2441ebaa1` |
| `pb_results2.json` | `7db0681d592ad1c508bf5039b49323c669556246f4dd8692ecdd454cd0eb1233` |
| `query_candidates.json` | `8b4b1290dd558d3644c6097ee80e5b4c25cb21b4355e53df6f87ee5f76d9e1a8` |
| `ref_full_map.json` | `d8467871ccec46361bfea4c6b227e5e34678d21774f18b43d4a72b76a0669190` |
| `ref_site_map.json` | `32f713446b244902297077421831b0c66f4c75e754d4e477a4d219622913a4df` |
| `ref_ligands.json` | `74fad8cc5c1854b10e8de2e79963d4a7b17b7e1951d28fd215f1a24e91e414f2` |
| `prior_cohorts.json` | `bf23cca4f0ee23aeb238b0530066954ab653256f0b63e45ce7da1bd88d4b0cd5` |
| `prior_rcsb_metadata.json` | `6027eaee402163b4402e8e831635046a860cf870d603fd7113a27d1a310d69d9` |
| `lit_scan_results.json` | `b9ca1c74828cec6f45f988de8ba4a44907adf417196e37a41a4ddd17779d5dbc` |
| `prefilter_passing2.json` | `6390a0a23ea1fce7d60d2ef69537327c4eddd4661140814f3b4b3f63a437bc1a` |
| `candidates_selection_2800.json` | `b35791289d5b316a88a904fcd2a0d058c9c646b706ca864d2cc12fc8224feed4` |
| `download_results.json` | `bab3bbf6642d71699e580c5d72a285b36d843ab3ee111401dab1fc3636f53385` |
| `search_ids.json` | `18e6f39c85d8786882d9eb6ee25dfd7833222b728835f10436af38c80550b23b` |
| `graphql_raw.json` | `943621f7ade45654d6d97e75442be8f1d3803df7800697d8aaad6e3f8e6d5e4e` |
| `mm_full.tsv` | `cc5cca26bc9d04d7a6632526a7bb815c9e8f33632254e3bee067aa24c2f3d41c` |
| `mm_full_short.tsv` | `65e789400946a3450e24d44da3ede4fbbd59c71e2e7f5e383b78975380ff80fd` |
| `mm_site.tsv` | `272c2e6e00a9a59db3381761751bd350dc7d64f0fd9e309c1d4f490833ff49d3` |
| `mm_site_short.tsv` | `f611b629ad31d60f2fdfef050c15fd7990b08137ea96ecb1b39a3792f506232f` |
| `mm_self.tsv` | `83dc188ea86fb299255d320cdfadb4b5a824fbe978b3777b440393022698fdbf` |
| `query_full.fasta` | `8881ea416d4168a87526d8b5c63609176b99c2bc099314185dd21aa695ccf63c` |
| `query_site.fasta` | `59dc67623e67dde10e3a736a3eb8564c1f35fe3bf1a201427fa7a8c8aeb7f3b6` |
| `ref_full.fasta` | `c116310396247680d71b387358f4664b7485bb7854931dfa8536343dd078e9d6` |
| `ref_site.fasta` | `b3c7312e99961a86811b1de7ad2eb3f295bee640fae20ad116fed5ba5fb160ac` |

## Old Stage-1 evidence read-only comparison

- old evidence sha256: `90343416761db801cf725d28bfdb7e1b0824eaee0fcd6d846e7d4c13d587c82d`
- checked fields: 80; matches: 78; mismatches: 2

```json
{
  "mismatches": [
    {
      "field": "candidate_inventory_manifest.sha256",
      "old": "b6d35a19d7aa22ff80bc4563e9fe0bcfd5a8c70e6b698c2e15f4295d33ac6e85",
      "new": "b5d654706a3505e7ecfc3a4d57efc6b340557faafa4567a9259b5eb9be0831fa",
      "match": false
    },
    {
      "field": "environment.rdkit",
      "old": "2022.09.5",
      "new": "2022.9.5",
      "match": false
    }
  ],
  "mode1_pre_post_lit_reconciliation": {
    "old_evidence_clean_count_default": 47,
    "dynamically_recomputed_stage1_artifact_post_lit": 47,
    "dynamically_recomputed_stage1_artifact_pre_lit": 56,
    "dynamically_recomputed_literal_mm_site_pre_lit": 55,
    "dynamically_recomputed_literal_mm_site_post_lit": 46,
    "note": "Old evidence count matches the dynamically recomputed Stage-1 artifact mode. The literal strict mm_site.tsv base variant is reported separately (pre-LIT matches old Stage-1 summary; post-LIT differs by the documented binding-site base-set artifact)."
  },
  "unified_span_cluster_sensitivity_vs_old": {
    "old_local_clusters": 58,
    "old_local_largest": 603,
    "dynamically_recomputed_local_clusters": 58,
    "dynamically_recomputed_local_largest": 603,
    "dynamically_recomputed_unified_span_clusters": 225,
    "dynamically_recomputed_unified_span_largest": 68,
    "dynamically_recomputed_unified_legacy_alnlen_clusters": 223,
    "dynamically_recomputed_unified_legacy_alnlen_largest": 68,
    "dynamically_recomputed_unified_span_full_chain_rejected_queries": 581,
    "dynamically_recomputed_local_full_chain_rejected_queries": 702,
    "note": "Old evidence recorded only the local unconstrained fident>=0.30 self-clustering count/largest; unified span-coverage and legacy alnlen diagnostic values are computed dynamically as sensitivity analysis."
  }
}
```

## Environment / resources

```json
{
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
      "candidate_files_cached": 2947,
      "within_budget": true
    }
  },
  "span_alignment_artifacts": {
    "metadata_path": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/span_alignment_artifacts.json",
    "metadata_sha256": "1868769290925d61ce419b6c44e3e498b87ff1fbf10c723cb697152dfc9b90f6",
    "metadata": {
      "schema_id": "betelgeuze.step11_stage1_1_span_alignment_artifacts/1.0.0",
      "generated_at_utc": "2026-12-26T06:32:52Z",
      "output_dir": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1",
      "mmseqs_binary": "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs",
      "mmseqs_version": "6f45232ac8daca14e354ae320a4359056ec524c2",
      "mmseqs_release": "15-6f452",
      "mmseqs_binary_sha256": "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7",
      "threads": 4,
      "format_output": "query,target,fident,alnlen,qlen,tlen,qstart,qend,tstart,tend,evalue,bits",
      "columns": [
        "query",
        "target",
        "fident",
        "alnlen",
        "qlen",
        "tlen",
        "qstart",
        "qend",
        "tstart",
        "tend",
        "evalue",
        "bits"
      ],
      "search_flags": [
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
        "10"
      ],
      "input_fasta_sha256": {
        "query_full.fasta": "8881ea416d4168a87526d8b5c63609176b99c2bc099314185dd21aa695ccf63c",
        "ref_full.fasta": "c116310396247680d71b387358f4664b7485bb7854931dfa8536343dd078e9d6"
      },
      "raw_cache_sha256_before": {
        "mm_self.tsv": "83dc188ea86fb299255d320cdfadb4b5a824fbe978b3777b440393022698fdbf",
        "mm_full.tsv": "cc5cca26bc9d04d7a6632526a7bb815c9e8f33632254e3bee067aa24c2f3d41c"
      },
      "raw_cache_sha256_after": {
        "mm_self.tsv": "83dc188ea86fb299255d320cdfadb4b5a824fbe978b3777b440393022698fdbf",
        "mm_full.tsv": "cc5cca26bc9d04d7a6632526a7bb815c9e8f33632254e3bee067aa24c2f3d41c"
      },
      "raw_cache_unchanged": true,
      "self_search": {
        "output_path": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_self_span.tsv",
        "output_sha256": "95facfc3c9464e0d4029825fe3fbcddefbe4782a027ef85678078cdc8bcdcdc2",
        "hit_rows": 21366,
        "command": [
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
        "returncode": 0,
        "elapsed_sec": 3.654,
        "stderr_tail": "",
        "add_self_matches": true
      },
      "full_search": {
        "output_path": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work/step11_stage1_1/mm_full_span.tsv",
        "output_sha256": "8ed278dedaa3776cb249433cb1ebacc2643c59e3f7ef93fd86f19e74ebe2e3b5",
        "hit_rows": 48267,
        "command": [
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
        ],
        "returncode": 0,
        "elapsed_sec": 5.662,
        "stderr_tail": ""
      }
    }
  }
}
```

## Commands / provenance

```json
[
  {
    "provenance": "cached raw MMseqs2 7-column TSV caches parsed via shared core.parse_mmseqs_file",
    "files": [
      "mm_full.tsv",
      "mm_full_short.tsv",
      "mm_site.tsv",
      "mm_site_short.tsv",
      "mm_self.tsv"
    ]
  },
  {
    "provenance": "span-bearing alignment generation",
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
    "provenance": "build_g6_evidence invocation",
    "cache_root": "/home/betelgeuze/.betelgeuze/sealed_r5_vault/work",
    "vault_root": "/home/betelgeuze/.betelgeuze/sealed_r5_vault",
    "worker_commit_sha": "4cd04bf8b66a0afb26530d90a6a6c50b6974634f",
    "generated_at_utc": "2026-12-26T06:34:37Z"
  }
]
```

## Honest limitations

- BLOCKED under frozen protocol: best clean count 89 < hard minimum 100 (target N 150); no thresholds weakened; Lock-1 not sealed; locked_v1 absent; sealed manifest null.
- Binding-site references split into true crystal 3D sites (308) and unverified full-chain fallback references (4775); status PARTIAL_3D_SITE_UNVERIFIED; no certified 3D-binding-site zero-leakage claim for fallback.
- Default-mode provenance discrepancy is documented transparently: old Stage-1 artifact mode uses short-mode base rejections with default mm_full full-chain rejection; the literal strict mm_site.tsv variant gives the shown distinct pre/post-LIT counts.
- No docking/rescoring/model inference/RMSD or vault sealing was executed in Stage 1.1; only cached raw input parsing, CPU MMseqs2 on cached FASTA, RDKit descriptors, Biopython global pairwise verification and crystal-coordinate checks were used.
