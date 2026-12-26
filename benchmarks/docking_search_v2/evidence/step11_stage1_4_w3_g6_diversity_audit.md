# Step 11 Stage 1.4 — G6 Independent-Cluster Diversity ≥150 Feasibility Audit

- **label:** `PROPOSED_V2_FEASIBILITY_ONLY`
- **applied_to_stage1=false**; **applied_to_stage1_evidence=false**; **locked_v1_exists=false**; **vault_sealed=false**
- **docking_runs_executed=0**; **model_inferences_executed=0**; **rmsd_evaluations_executed=0**
- **schema:** `betelgeuze.step11_stage1_4_w3_g6_diversity_audit/1.0.0`; **stage:** `STEP11_STAGE1_4_RESEARCH_DISCOVERY`
- **base_commit:** `98ab9c4bdcb9276d7cfda22d7efcdfd9fb977c20`; **branch:** `w3/step11-stage1-4-g6-diversity-150`; **worker_code_commit_sha:** `5b26b4ce1c808ffd6cbf87f7d26b16bd04f7ecfc`
- **claim flags:** `{"calibrated": false, "claim_safe": false, "product_qualified": false, "scientific_validity_green": false, "scientifically_validated": false}`
- **overall post-2025 realized verdict:** `POST_2025_CLUSTER_FIRST_REALIZED_DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS`

## 1. Exact 11,346 undownloaded post-2025 breakdown

- cached total entries: 14146; prefilter passing: 3166; downloaded/selected: 2800
- **undownloaded total: 11346** = **prefilter-passing 366: 366** + **non-prefilter 10,980: 10980**
- Stage-1 prefilter rule reproduction on cached 14,146: `{"cached_funnel_rfree_and_res_pass": 13326, "cached_funnel_total_entries": 14146, "cached_ligand_pass_total": 3333, "cached_passing_entries": 3166, "computed_ligand_pass_total": 3333, "computed_passing_entries": 3166, "ids_match_cached_prefilter": true, "ligand_pass_matches_cached": true, "n_graphql_entries": 14146, "rules_match_cached_stage1_prefilter": true}`
- non-prefilter entries with eligible passing ligand on metadata re-evaluation: **0**
- GraphQL polymer metadata fetch: 11,346 IDs, 114 pages, missing metadata 0, response bytes 6230692
- sequence counts: `{"all_11346": {"entries": 11346, "entries_with_polymer_sequences": 11346, "entries_without_polymer_sequences": 0, "raw_sequence_occurrences": 14415, "unique_sequences": 7263}, "nonprefilter_undownloaded_10980": {"entries": 10980, "entries_with_polymer_sequences": 10980, "entries_without_polymer_sequences": 0, "raw_sequence_occurrences": 13988, "unique_sequences": 7098}, "prefilter_passing_366": {"entries": 366, "entries_with_polymer_sequences": 366, "entries_without_polymer_sequences": 0, "raw_sequence_occurrences": 427, "unique_sequences": 268}}`

## 2. MMseqs2 15-6f452 cluster-first results (all 11,346 vs refs/existing772/priority313)

- sequence universe: `{"candidate_unique_sequences_queries": 7836, "prefilter366_unique_sequences": 268, "prior_g4_reference_unique_sequences": 4775, "reference_only_sequences": 4405, "selected_only_unique_sequences": 1031, "total_unique_sequences_in_universe": 12241, "undownloaded_unique_sequences": 7263}`
- MMseqs2 hits: rows 712353, qualifying span rows 189095, unique sequence edges 100533
- undownloaded-query raw/qualifying rows: 655584/172003; unique edges 97904
- target-tag qualifying rows: `{"existing772": 4993, "prior_g4": 18950, "priority313": 2312, "selected2800": 12391, "undownloaded10980": 150663, "undownloaded366": 2400}`
- **novel independent entry clusters (all undownloaded): 1629**; total candidate entry clusters 2241; reference-linked 612
- novel entries 3898 (prefilter-366 entries 41; nonprefilter entries 3857)
- **novel clusters with prefilter-366: 32**; only nonprefilter: 1597; both: 16
- prefilter-366 entries in novel clusters: 41; in reference-linked clusters: 325
- reference-linked clusters by source: `{"existing772": 151, "prior_g4": 540, "priority313": 80}`
- selected-2800 comparison: `{"note": "Selected-2800 comparison uses the full graph over all 14,146 entries; a primary undownloaded novel cluster is counted as represented in selected-2800 if its combined component contains any selected-2800 entry node.", "primary_novel_366_clusters_absent_from_selected_2800": 24, "primary_novel_366_clusters_also_represented_in_selected_2800": 8, "primary_novel_clusters_absent_from_selected_2800": 1574, "primary_novel_clusters_also_represented_in_selected_2800": 55, "primary_undownloaded_novel_clusters_total": 1629, "selected_2800_clusters_not_prior_g4_linked": 183, "selected_2800_entry_cluster_count": 392}`

Top novel clusters:
```json
[
  {
    "cluster_id": "pc_b4d6cd7b4bd81f96",
    "n_candidate_entries": 60,
    "n_prefilter_366_entries": 0,
    "n_nonprefilter_10980_entries": 60,
    "sequence_count": 2,
    "candidate_entries": [
      "8S3F",
      "9TCV",
      "9TCX",
      "9TCY",
      "9TCZ",
      "9TD0",
      "9TD1",
      "9TD6",
      "9TD8",
      "9TD9",
      "9TDB",
      "9TDC",
      "9TDD",
      "9TDE",
      "9TDF",
      "9TDH",
      "9TDI",
      "9TDJ",
      "9TDK",
      "9Z8O"
    ]
  },
  {
    "cluster_id": "pc_ec8818fae05ad504",
    "n_candidate_entries": 36,
    "n_prefilter_366_entries": 0,
    "n_nonprefilter_10980_entries": 36,
    "sequence_count": 18,
    "candidate_entries": [
      "29EI",
      "8RTG",
      "8RTI",
      "8RU6",
      "8RYH",
      "9GBU",
      "9GNK",
      "9GZ0",
      "9GZ4",
      "9GZL",
      "9HPX",
      "9QD6",
      "9QDC",
      "9QDD",
      "9QDG",
      "9QIS",
      "9R9Q",
      "9R9R",
      "9R9S",
      "9R9T"
    ]
  },
  {
    "cluster_id": "pc_5da467b84081b441",
    "n_candidate_entries": 29,
    "n_prefilter_366_entries": 0,
    "n_nonprefilter_10980_entries": 29,
    "sequence_count": 6,
    "candidate_entries": [
      "9OJD",
      "9OJP",
      "9OJQ",
      "9OJW",
      "9OJX",
      "9OK1",
      "9OK2",
      "9OLN",
      "9OLY",
      "9OLZ",
      "9OM9",
      "9OMC",
      "9OMU",
      "9OMW",
      "9OMX",
      "9ON0",
      "9ON7",
      "9OND",
      "9ONG",
      "9OON"
    ]
  },
  {
    "cluster_id": "pc_ed923284a0b0c3d8",
    "n_candidate_entries": 27,
    "n_prefilter_366_entries": 0,
    "n_nonprefilter_10980_entries": 27,
    "sequence_count": 6,
    "candidate_entries": [
      "13XK",
      "13XP",
      "13XT",
      "13XZ",
      "13YB",
      "13YC",
      "13YD",
      "13YF",
      "13YI",
      "13YJ",
      "13YK",
      "13YL",
      "13YM",
      "13YT",
      "13ZA",
      "13ZH",
      "13ZI",
      "13ZJ",
      "13ZL",
      "13ZN"
    ]
  },
  {
    "cluster_id": "pc_d157d0cfceece07b",
    "n_candidate_entries": 27,
    "n_prefilter_366_entries": 0,
    "n_nonprefilter_10980_entries": 27,
    "sequence_count": 2,
    "candidate_entries": [
      "9G5N",
      "9G5S",
      "9G5W",
      "9G5X",
      "9G61",
      "9G6L",
      "9G6M",
      "9G6N",
      "9G6O",
      "9G6P",
      "9I79",
      "9I7L",
      "9R45",
      "9R46",
      "9R47",
      "9SNW",
      "9SNX",
      "9SNY",
      "9SNZ",
      "9SO0"
    ]
  },
  {
    "cluster_id": "pc_c31244e9c46e774f",
    "n_candidate_entries": 26,
    "n_prefilter_366_entries": 0,
    "n_nonprefilter_10980_entries": 26,
    "sequence_count": 10,
    "candidate_entries": [
      "8PWG",
      "8PWI",
      "8PWJ",
      "8PWP",
      "8PWQ",
      "8RSO",
      "8RSP",
      "8RSS",
      "9F9B",
      "9F9C",
      "9F9D",
      "9F9E",
      "9F9F",
      "9F9G",
      "9F9H",
      "9F9I",
      "9F9J",
      "9G15",
      "9G16",
      "9H1W"
    ]
  },
  {
    "cluster_id": "pc_2929a235c7c13470",
    "n_candidate_entries": 26,
    "n_prefilter_366_entries": 0,
    "n_nonprefilter_10980_entries": 26,
    "sequence_count": 1,
    "candidate_entries": [
      "9I2T",
      "9I2U",
      "9I2V",
      "9I2W",
      "9I2X",
      "9I2Z",
      "9I30",
      "9I31",
      "9I32",
      "9I33",
      "9I34",
      "9I35",
      "9I36",
      "9RYY",
      "9RYZ",
      "9RZ0",
      "9RZ1",
      "9RZ2",
      "9RZ3",
      "9RZ4"
    ]
  },
  {
    "cluster_id": "pc_9c8fd0fbe9733a88",
    "n_candidate_entries": 25,
    "n_prefilter_366_entries": 0,
    "n_nonprefilter_10980_entries": 25,
    "sequence_count": 7,
    "candidate_entries": [
      "30OH",
      "30OR",
      "9TA4",
      "9TA6",
      "9W1V",
      "9XZU",
      "9Y00",
      "9Y0Y",
      "9Y0Z",
      "9Y11",
      "9Y1U",
      "9Y28",
      "9Y29",
      "9Y2E",
      "9Y2G",
      "9Y2Y",
      "9Y30",
      "9Y32",
      "9Y33",
      "9Y37"
    ]
  },
  {
    "cluster_id": "pc_d2d121c7357cd657",
    "n_candidate_entries": 25,
    "n_prefilter_366_entries": 0,
    "n_nonprefilter_10980_entries": 25,
    "sequence_count": 3,
    "candidate_entries": [
      "7GQV",
      "7GQW",
      "7GQX",
      "7GQY",
      "7GQZ",
      "7GR0",
      "7GR1",
      "7GR2",
      "7GR3",
      "7GR4",
      "7GR5",
      "7GR6",
      "7GR7",
      "7GR8",
      "7GR9",
      "7GRA",
      "7GRB",
      "7GRC",
      "7GRD",
      "8R44"
    ]
  },
  {
    "cluster_id": "pc_43e3765879b8d4c8",
    "n_candidate_entries": 23,
    "n_prefilter_366_entries": 0,
    "n_nonprefilter_10980_entries": 23,
    "sequence_count": 9,
    "candidate_entries": [
      "9EWI",
      "9EWJ",
      "9F1O",
      "9F1Q",
      "9FB7",
      "9FB9",
      "9FBA",
      "9FBJ",
      "9FBN",
      "9FBZ",
      "9FC0",
      "9FC1",
      "9HL1",
      "9HO7",
      "9HXX",
      "9HYV",
      "9I4S",
      "9I4U",
      "9I6G",
      "9IA9"
    ]
  }
]
```

## 3. Cluster-first representative selection + bounded downloads

- eligible novel clusters (with prefilter-366 entries): **32**; covered **32**; uncovered 0
- selected representatives: **39** (primary 32, secondary 7); ineligible novel clusters 1597
- selection rule: Eligible novel clusters = clusters with >=1 prefilter-passing 366 entry with chosen-ligand metadata; deterministic order per cluster = (has_chosen_ligand_metadata desc, resolution asc, r_free asc, pdb_id asc); primary = first entry of every eligible cluster in sorted order, secondary (up to 2 total per cluster) round-robin while download budget remains; non-prefilter entries have no eligible passing Stage-1 ligand (metadata re-evaluation = 0) and are labeled UNSAMPLED_NONPREFILTER_10980.
- downloads: selected 39, attempted new 39, **ok 39**, failed 0, bytes 13795173 (0.012848 GiB), within budget True
- downloaded PDB IDs: `11LJ, 26XC, 32DW, 32PO, 45MA, 9DSN, 9DZ7, 9HF7, 9HJG, 9HS1, 9IWG, 9LKW, 9MFP, 9NLO, 9NMD, 9NTN, 9O26, 9OUY, 9P3A, 9PSQ, 9PXR, 9R08, 9R1P, 9RA3, 9SR5, 9UYZ, 9VIT, 9VPQ, 9W5Z, 9WEA, 9XDG, 9ZZ9, 32RC, 9DQI, 9HLR, 9V6D, 9MFR, 9NMH, 9MYF`

## 4. Structural filter + PoseBusters 0.3.1 + LIT/leakage realized net clusters

- structural checked 39: pass **10**, reject 29 `{"ligand_instance_not_one": 22, "occupancy_not_one": 7}`
- PoseBusters `0.3.1` checked 10: pass **10**, statuses `{"pass": 10}`; per-check failures `{}`
- PB-pass reps: `9LKW, 9MFP, 9MFR, 9NMD, 9O26, 9PSQ, 9R08, 9R1P, 9UYZ, 9W5Z`; distinct novel clusters among PB pass **9**
- leakage: PDB overlap 0; exact ligand 4; Tanimoto>=0.85 4; site default 1/short 1; full local 7/short 6/span 0/global 2
- LIT-PCBA full scan: `{"declared_total_rows": 1565523, "output_sha256": "a1a2c34080730ed38af1032b63b7fd9b2ac0ce65b01b56bae1ab7bf9233ca6a2", "row_count_matches_declared_total": true, "summary": {"elapsed_sec": 107.41, "invalid_smiles": 0, "max_tanimoto": 1.0, "n_exact_overlap": 1, "n_lit_rows_scanned": 1565523, "n_queries": 10, "n_tanimoto_ge_0.85": 1}}`
- binding-site status: `PARTIAL_3D_SITE_UNVERIFIED` (true crystal 308 vs fallback 4775 `UNKNOWN`)

Realized net independent clusters vs five protected baselines:
| baseline | base clean | base clusters | rescued clean | new clusters | delivered clean | delivered clusters | deficit to 150 | verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `Default 47` | 47 | 15 | 1 | 1 | 48 | 16 | 134 | `DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS` |
| `Seq-id-mode 89` | 89 | 35 | 2 | 2 | 91 | 37 | 113 | `DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS` |
| `Global-pairwise 82` | 82 | 33 | 3 | 3 | 85 | 36 | 114 | `DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS` |
| `Span-sensitivity-A 120` | 120 | 46 | 5 | 4 | 125 | 50 | 100 | `DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS` |
| `Span-sensitivity-B 118` | 118 | 47 | 5 | 4 | 123 | 51 | 99 | `DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS` |

- overall verdict: **`POST_2025_CLUSTER_FIRST_REALIZED_DOES_NOT_REACH_150_INDEPENDENT_CLUSTERS`**; exact deficits `{"default_47": 134, "global_pairwise_82": 114, "seq_id_mode_89": 113, "span_sensitivity_A_120": 100, "span_sensitivity_B_118": 99}`

## 5. Separate 2024+ temporal cutoff sensitivity (metadata+sequence ONLY)

- **label:** `PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY`; applied_to_stage1=false; frozen cutoff 2025-01-01 unchanged; mmCIF downloads=0; PB/leakage NOT RUN.
- search query SHA-256: `d74f9a2d95621235c224d5be373a406760fafce364eb46685d580af265e7baa7`; total_count **6426**; unique IDs 6426; metadata missing 0; required-field missing 11
- counts: `{"entries_fetched": 6426, "entries_with_polymer_sequences": 6426, "entries_without_polymer_sequences": 0, "missing_entries_metadata_count": 0, "missing_required_metadata_field_entries": 11, "prefilter_passing_entries_with_polymer_sequences": 1513, "prefilter_raw_sequence_occurrences": 1796, "prefilter_unique_sequences": 587, "raw_sequence_occurrences": 8482, "release_date_max": "2024-12-25T00:00:00Z", "release_date_min": "2024-01-03T00:00:00Z", "search_total_count": 6426, "stage1_prefilter_passing_entries": 1513, "stage1_prefilter_passing_ligand_total": 1540, "unique_sequences": 3958}`
- clustering: `{"cluster_definition": "Connected components via shared core over 2024 entries and 2024+2025+prior/G4 unique sequences; sequence edges require core.is_full_chain_hit(fident>=0.30, span coverage>=0.80 both sides); novel = no prior_g4 or 2025 candidate pool sequence in component (2025 pool includes selected 2,800 + all 11,346 undownloaded sequences).", "novel_2024_entry_count": 2990, "novel_2024_prefilter_passing_entry_count": 445, "novel_clusters_with_2024_prefilter_passing_entries": 197, "novel_entry_cluster_size_stats": {"max": 198.0, "mean": 1.6144708423326133, "median": 1.0, "min": 1.0, "n": 1852}, "novel_independent_2024_entry_clusters": 1852, "reference_linked_2024_entry_clusters": 273, "reference_linked_2024_entry_count": 3436, "reference_linked_2024_prefilter_passing_entry_count": 1068, "reference_linked_clusters_by_source": {"pool_2025_selected2800": 117, "pool_2025_undownloaded": 236, "prior_g4": 195}, "reference_linked_entries_by_source": {"pool_2025_selected2800": 2692, "pool_2025_undownloaded": 3282, "prior_g4": 3051}, "reference_linked_entry_cluster_size_stats": {"max": 431.0, "mean": 12.586080586080586, "median": 4.0, "min": 1.0, "n": 273}, "total_2024_entry_clusters": 2125}`
- 2024 MMseqs2: `{"elapsed_sec": 4.722, "output_sha256": "aa3a5cf36ad96bb730c72dea426f3637f5f7f8d2205e54dccd44b7b7993398fa", "parsed_rows": 49285, "qualifying_full_chain_span_rows": 13911, "query_fasta_sha256": "81aa9e7f96f3c8ca0f3946d838485425caea34918e597eafd92d21257ec8ed38", "raw_hit_rows": 49285, "rows": 49285, "target_fasta_sha256": "4fa561a2ecef707136de9c36f9958c2cf2fa63b3cde4964ec3047fb57c193a51", "unique_qualifying_sequence_edges": 12826}`

## 6. Day-0 vs strict proposed-v2 target and go/no-go roadmap

```json
{
  "day0": {
    "contract": "Day-0 frozen contract (Stage 1)",
    "target_n_structures": 150,
    "hard_min_structures": 100,
    "one_per_cluster_preference": true,
    "frozen_stage1_baseline_clean_counts": {
      "default_47": 47,
      "seq_id_mode_89": 89,
      "global_pairwise_82": 82,
      "span_sensitivity_A_120": 120,
      "span_sensitivity_B_118": 118
    },
    "frozen_stage1_status": "BLOCKED",
    "frozen_stage1_reason": "Stage-1 primary clean counts 47/89/82 are below hard minimum 100 and target 150; span sensitivity 120/118 not applied",
    "post2025_realized_best_clean_candidates": 125,
    "day0_hard_min_100_met": true,
    "day0_target_150_met": false,
    "day0_clean_candidate_deficit_to_150": 25
  },
  "proposed_v2": {
    "proposed_target": ">=150 independent protein clusters",
    "label": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
    "applied_to_stage1": false,
    "frozen_temporal_cutoff_unchanged": "2025-01-01T00:00:00Z",
    "realized_total_independent_clusters_by_baseline": {
      "default_47": 16,
      "seq_id_mode_89": 37,
      "global_pairwise_82": 36,
      "span_sensitivity_A_120": 50,
      "span_sensitivity_B_118": 51
    },
    "realized_deficits_to_150_independent_clusters": {
      "default_47": 134,
      "seq_id_mode_89": 113,
      "global_pairwise_82": 114,
      "span_sensitivity_A_120": 100,
      "span_sensitivity_B_118": 99
    },
    "best_realized_total_independent_clusters": 51,
    "best_realized_deficit_to_150": 99,
    "any_baseline_reaches_150": false,
    "verdict": "NO_GO_CURRENT_2025_CLUSTER_FIRST_POOL_BELOW_150_CLUSTERS",
    "post2025_cluster_first_denominator": {
      "undownloaded_entries_total": 11346,
      "prefilter_passing_366": 366,
      "nonprefilter_10980": 10980,
      "novel_independent_entry_clusters_all_undownloaded": 1629,
      "novel_clusters_with_prefilter_366": 32,
      "novel_clusters_only_nonprefilter_10980": 1597,
      "cluster_first_representatives_selected": 39,
      "cluster_first_representatives_downloaded_ok": 39,
      "representatives_structural_pass": 10,
      "representatives_pb_pass": 10,
      "representatives_pb_pass_distinct_novel_clusters": 9,
      "novel_366_clusters_upper_bound_if_all_clean": 32,
      "best_realized_total_if_all_32_clean": 79
    },
    "cluster_first_design_gain_vs_stage1_top_resolution": {
      "stage1_top_resolution_downloaded_entries": 2800,
      "stage1_top_resolution_baseline_clean_counts": {
        "default_47": 47,
        "seq_id_mode_89": 89,
        "global_pairwise_82": 82,
        "span_sensitivity_A_120": 120,
        "span_sensitivity_B_118": 118
      },
      "stage1_top_resolution_baseline_clusters": {
        "default_47": 15,
        "seq_id_mode_89": 35,
        "global_pairwise_82": 33,
        "span_sensitivity_A_120": 46,
        "span_sensitivity_B_118": 47
      },
      "stage1_selected_2800_entry_clusters": 392,
      "stage1_selected_2800_clusters_not_prior_g4_linked": 183,
      "undownloaded_prefilter_366_novel_clusters": 32,
      "undownloaded_prefilter_366_novel_clusters_absent_from_selected_2800": 24,
      "undownloaded_prefilter_366_novel_clusters_present_in_selected_2800": 8,
      "cluster_first_representatives_selected": 39,
      "downloads_saved_vs_all_366_prefilter_tail_entries": 327,
      "realized_new_clean_reps_by_baseline": {
        "default_47": 1,
        "seq_id_mode_89": 2,
        "global_pairwise_82": 3,
        "span_sensitivity_A_120": 5,
        "span_sensitivity_B_118": 5
      },
      "realized_new_independent_clusters_by_baseline": {
        "default_47": 1,
        "seq_id_mode_89": 2,
        "global_pairwise_82": 3,
        "span_sensitivity_A_120": 4,
        "span_sensitivity_B_118": 4
      }
    },
    "sensitivity_2024_cutoff": {
      "label": "PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY",
      "metadata_and_sequence_only": true,
      "mmcif_downloads": 0,
      "posebusters_or_leakage_asserted": false,
      "entries_2024": 6426,
      "prefilter_passing_entries_2024": 1513,
      "novel_2024_entry_clusters": 1852,
      "novel_2024_clusters_with_prefilter_passing_entries": 197,
      "frozen_cutoff_unchanged": true
    },
    "nonprefilter_10980_scope_status": "UNSAMPLED_NONPREFILTER_10980: 0 entries have eligible Stage-1 passing ligand under metadata re-evaluation; their 1597 novel clusters remain UNKNOWN_SEPARATE_SCOPE (not downloaded/audited).",
    "binding_site_3d_status": "PARTIAL_3D_SITE_UNVERIFIED: true crystal 308 vs full-chain fallback 4,775 UNKNOWN; no certified 3D-binding-site zero-leakage claim for fallback portion.",
    "roadmap_steps": [
      "Step A \u2014 current post-2025 cluster-first pool: realized best 51 independent clusters across five baselines; exact deficits {'default_47': 134, 'seq_id_mode_89': 113, 'global_pairwise_82': 114, 'span_sensitivity_A_120': 100, 'span_sensitivity_B_118': 99}. NO-GO for >=150 independent clusters from this pool under frozen thresholds.",
      "Step B \u2014 prefilter-passing 366 novel tail: 32 novel clusters max; all 32 covered by 39 deterministic representatives; upper bound if all 32 were clean is still below 150 for all baselines; realized subset limited by structural/PB/leakage attrition.",
      "Step C \u2014 non-prefilter 10,980 entries: 1597 novel clusters exist in sequence space, but 0/10,980 pass Stage-1 ligand prefilter; accessing them requires an owner-approved protocol/prefilter change and is NOT applied.",
      "Step D \u2014 2024 temporal cutoff sensitivity (metadata+sequence only): 1852 novel 2024 clusters overall, 197 with prefilter-passing 2024 entries; requires protocol v2 temporal-cutoff approval plus full mmCIF/PB/leakage audit; currently PROPOSED_PROTOCOL_V2_SENSITIVITY_ONLY and not applied to Stage 1.",
      "Step E \u2014 binding-site 3D verification: prior/G4 reference status is PARTIAL_3D_SITE_UNVERIFIED (true crystal 308 vs fallback 4,775 UNKNOWN); any path to Sealed-R5 Lock-1 must resolve or explicitly govern fallback 3D-site uncertainty and re-run a fresh owner-approved preregistration. No threshold weakening or Lock-1 sealing was performed."
    ]
  }
}
```

## 7. Input hashes / zero-run provenance / resources

- raw inputs unchanged during run: **True**; Stage-1.1 recorded hash matches: **True** (13 files)
- zero-run guard verified: **True**; audited actions 17; forbidden records 0; gpu_jobs 0
- environment: `{"biopython": "1.81", "gemmi": "0.7.5", "gpu_jobs": 0, "mmseqs_binary": "/home/betelgeuze/.betelgeuze/tools/mmseqs2-15-6f452/mmseqs/bin/mmseqs", "mmseqs_binary_sha256": "190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7", "mmseqs_release": "15-6f452", "posebusters": "0.3.1", "python": "3.10", "python_full": "3.10.12", "rdkit": "2022.9.5", "torch_imported": false, "zero_torch_runtime": true}`
- resources: `{"actual": {"disk_free_gib": 125.5, "download_within_budget": true, "downloaded_mmcif_count": 39, "downloaded_mmcif_total_bytes": 13795173, "persistent_stage14_dir_bytes": 136185336, "vault_size_bytes": 750269602, "vault_size_mib": 715.5, "within_budget": true}, "budget": {"cpu_threads_cap": 5, "disk_free_min_gib": 50.0, "gpu_jobs_allowed": 0, "http_workers_cap": 2, "max_download_bytes": 16106127360, "max_downloads": 500, "mmseqs_threads_cap": 4, "ram_cap_gib": 6.0}}`

## Limitations / unknowns

- PROPOSED_V2_FEASIBILITY_ONLY: Stage-1.4 research discovery audit only; nothing is applied to frozen Stage 1; locked_v1 absent; vault_sealed=false; zero GPU/Torch/training/docking/scoring/inference/RMSD/sealing; all claim flags False.
- 11,346 undownloaded post-2025 entries fully partitioned into 366 prefilter-passing + 10,980 non-prefilter; 0/10,980 have an eligible passing ligand under exact Stage-1 metadata prefilter re-evaluation; 1,597 novel clusters confined to non-prefilter entries remain UNSAMPLED/UNKNOWN_SEPARATE_SCOPE.
- Cluster-first representative selection covers all 32 novel clusters containing prefilter-passing 366 entries with 39 deterministic reps (32 primary + 7 secondary; budget <=500); structural filter rejected 29/39 (22 ligand_instance_not_one, 7 occupancy_not_one); PoseBusters 0.3.1 passed 10/10 for structurally passing reps; no PB failures among PB-checked.
- Only 10 PB-pass reps from 9 distinct novel clusters were audited for leakage/LIT; realized net independent clusters range 16-51 across five baselines; deficits remain large. This is the measured realized result from the selected representatives, not an estimate for all 32/1,629 novel clusters.
- Full-chain leakage references include prior cohorts/G4 (4,775 sequences; G4 17,075 PDB IDs / 1,810 ligands via prior_cohorts + ref_full/ref_ligands + g4 fasta 1,263 sequences all present in ref_full), existing772 (854 full sequence occurrences), priority313 (353 full sequences), and combined ligand/site references; prior/G4 binding-site status remains PARTIAL_3D_SITE_UNVERIFIED (true crystal 308 vs fallback 4,775 UNKNOWN); no certified 3D-binding-site zero-leakage claim is made for fallback.
- 2024 temporal-cutoff sensitivity is metadata+sequence only: RCSB CC0 1.0 search returned 6,426 entries (missing metadata 0; 11 missing required metadata fields), Stage-1 prefilter passed 1,513 entries/1,540 ligands, 1,852 novel 2024 clusters overall and 197 with prefilter-passing 2024 entries; NO 2024 mmCIF downloads, PoseBusters, or leakage assertions were performed; frozen temporal cutoff remains 2025-01-01.
- G4 /tmp/step11_stage1/g4_exclusion_pool.json was absent at audit time; G4 exclusion was enforced via cached prior_cohorts G4-BindingDB-pool cohort (17075 PDB IDs, 1810 ligand InChIKeys, 1810 canonical SMILES) and ref_full_map/ref_ligands plus local g4_target_sequences.fasta (1263 G4 fasta sequences, 1263 verified present in ref_full).
