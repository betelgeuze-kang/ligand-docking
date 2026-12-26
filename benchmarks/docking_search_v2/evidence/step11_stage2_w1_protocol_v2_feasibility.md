# Step 11 Stage 2.0 W1 — Multi-Year Protocol v2 Feasibility Audit

- **schema:** `betelgeuze.step11_stage2_w1_protocol_v2_feasibility/1.0.0`
- **base_commit:** `c4e2d263c9d88db1d0509fb85e7424ba37f46f72`; **branch:** `feat/step11-s2-w1-multiyear-feasibility`
- **label:** `PROPOSED_V2_MULTIYEAR_FEASIBILITY_ONLY`; **applied_to_stage1=false**; **locked_v1_exists=false**; **vault_sealed=false**; **stage2_training_authorized=false**
- **G4_STATUS=BLOCKED**; **G6_STATUS=BLOCKED**; **claim_flags all false**; **zero-torch=true**; **mmcif_downloads=0**; **docking/training/inference/RMSD=0**
- **verdict:** `PROTOCOL_V2_NO_CUTOFF_THROUGH_2021_REACHES_150_SPAN_B_STRICT; 2021_CLEARS_100_HARD_MIN_WITH_20PCT_MARGIN_MEDIAN_ONLY`
- **selected cutoff:** `2021-01-01T00:00:00Z`

## 1. Frozen cache + fetched metadata provenance
- `sequence_universe_2025`: sha256 `9c98b9bb38191e6d03d0739db9dd5ae5ab0a1fbf671b543596c7f8d0eb764551` (16123290 B), unchanged=`True`
- `cluster_2025_analysis`: sha256 `60e6530ec2ff44c0a0537818112168082a95ea7a31147ab24b6eb0f0adc597d8` (2213191 B), unchanged=`True`
- `metadata_2024_sensitivity`: sha256 `d26559f40a3eef64bf593880bc64e783f0980c08b592aa06e8e2ef23d6358f59` (7062461 B), unchanged=`True`
- `cluster_2024_sensitivity`: sha256 `cda1ee35642ee8e2d8ae353ebfa3b107f9b5e30ac69c2b7c448d06a6806a0a49` (589225 B), unchanged=`True`
- `protected_reference_sequences`: sha256 `dc7c5590f38d83a29b99465729b6dce3d8ecbd238f0f21a4e92ee89fcfb1e8c2` (2228527 B), unchanged=`True`
- `part_b_g4_scope_sets`: sha256 `56518e823b975c0fbad6cb5de73f7aa4a436829f5295c7da8c57aac29658dd3a` (1851640 B), unchanged=`True`
- `part_b_unified_analysis`: sha256 `3751d9f71f1b141e0d1dec845fb1dae694e71aa7f762ac68075c931db1cfc7d8` (692230 B), unchanged=`True`
- `prefilter_passing2`: sha256 `6390a0a23ea1fce7d60d2ef69537327c4eddd4661140814f3b4b3f63a437bc1a` (3134323 B), unchanged=`True`
- `graphql_raw_2025`: sha256 `943621f7ade45654d6d97e75442be8f1d3803df7800697d8aaad6e3f8e6d5e4e` (21095406 B), unchanged=`True`
- `vault_ref_full_fasta`: sha256 `c116310396247680d71b387358f4664b7485bb7854931dfa8536343dd078e9d6` (1766923 B), unchanged=`True`
- `vault_ref_full_map`: sha256 `d8467871ccec46361bfea4c6b227e5e34678d21774f18b43d4a72b76a0669190` (1139435 B), unchanged=`True`
- `vault_ref_ligands`: sha256 `74fad8cc5c1854b10e8de2e79963d4a7b17b7e1951d28fd215f1a24e91e414f2` (642715 B), unchanged=`True`
- `vault_prior_cohorts`: sha256 `bf23cca4f0ee23aeb238b0530066954ab653256f0b63e45ce7da1bd88d4b0cd5` (1124920 B), unchanged=`True`
- `stage15_unified_pool`: sha256 `4d49ee93d6028eb0481413a318201d7b89ff1938e4a2cfff555aeb61c5b18bca` (744831 B), unchanged=`True`
- `stage15_unified_full_local_tsv`: sha256 `3ea3a277177ded7da584bb08bd24935315433502a114988739cc690b9712309d` (4110716 B), unchanged=`True`
- `representative_selection`: sha256 `9bd238358fa3a2572156883715cf18d27c596d46f8001eeeb5ddcbdd6de431b2` (75850 B), unchanged=`True`
- `protected_full_targets_fasta`: sha256 `9f6c929fd56ac2968b96f5ba7339c799a07ce6549266872a38b0de46658f88d0` (2133911 B), unchanged=`True`
- `stage1_1_repro_audit`: sha256 `957bb798c0614bf30d94644983e3ec19484a57d76568133bf9016c5f0b48bfc4` (82875 B), unchanged=`True`
- `stage1_3_g6_313_feasibility`: sha256 `614465e005908362776eb5ea8f08119d9d611f3206735a90f4348965760a1817` (204772 B), unchanged=`True`
- `stage1_4_g6_diversity_audit`: sha256 `ac19b830974d33e403624d8f5927fbf8876c2ec05aa2fe2f4e33de2f3162c64a` (723221 B), unchanged=`True`
- `stage1_5_train_purge_g6_union`: sha256 `7c85fa00d0de7c0f49745b11e0655cdf97095958d2d617199786d4cbc28e6c46` (370281 B), unchanged=`True`
- 2025 prefilter recomputation matches frozen cache: `True` (3166 entries, 3333 passing ligands)
- 2024 prefilter cache checks: `{'entries_count_matches': True, 'prefilter_passing_entries_count_matches': True, 'prefilter_passing_ids_match_entries': True, 'prefilter_ligand_total_matches': True, 'all_prefilter_passing_have_sequences': True}` (6426 entries, 1513 passing, 1540 ligands)
- 2023 fetched: search_total `6817`, GraphQL `6817` entries (69 pages, 13159296 B), prefilter passing `1513` / `1548` ligands, binding_query_sha256 `d916d1725ae782a83a7c8f83bf26a18ad76a89ac895fea42482449450e21cda4`
- 2022 fetched: search_total `6938`, GraphQL `6938` entries (70 pages, 13325555 B), prefilter passing `1628` / `1702` ligands, binding_query_sha256 `830a603023edc01b1cfaa359eba57464b71ac8b9ce02857cec4404c734c15032`
- 2021 fetched: search_total `6284`, GraphQL `6284` entries (63 pages, 12197643 B), prefilter passing `1303` / `1336` ligands, binding_query_sha256 `6d91bba42f45664728b1fe2b02e5ee4c18f09a64e29dfa61b2a63fedb6dae905`
- MMseqs2 `15-6f452` binary sha `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`; query sha `f8744ea5d9ddedbd776126f9bc0a10eb36a6e3bbb6afe59f7f8efb233add5204` (3182 seqs); target sha `139cdf3b1a2ac1f4136535183ef84b65af2a8052e1b1c559a61210cb2b812e75` (5982 seqs); params `['--min-seq-id', '0.25', '-c', '0.0', '--cov-mode', '0', '-s', '7.5', '--max-seqs', '5000', '-e', '10']`; threads `2`; rows `195554`

## 2. Cumulative multi-year window results
Primary reference variants use scope prior+G4 references only; `*_plus_existing772_priority313` variants additionally treat the already-audited 2025 pools as protected references. Projections are cluster-level `sum(1-(1-p_entry)^k)` under strict/verified scope scenarios.

| window | scope (reference) | rule | novel entries | clusters | conservative | empirical-median | optimistic |
|---|---|---|---:|---:|---:|---:|---:|
| `2025_only` | `strict_current_g4_scope` | `span_b` | 541 | 141 | 52.794 | 58.2806 | 62.5499 |
| `2025_only` | `strict_current_g4_scope` | `span_a` | 406 | 110 | 38.5597 | 42.6611 | 45.5498 |
| `2025_only` | `strict_current_g4_scope` | `local_strict` | 205 | 36 | 14.5354 | 15.7144 | 16.6353 |
| `2025_only` | `verified_g4_scope` | `span_b` | 619 | 156 | 61.5679 | 67.7947 | 71.278 |
| `2025_only` | `verified_g4_scope` | `span_a` | 530 | 129 | 49.714 | 54.6727 | 57.4579 |
| `2025_only` | `verified_g4_scope` | `local_strict` | 255 | 51 | 20.0682 | 21.838 | 22.8358 |
| `2025_only` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 169 | 61 | 19.2618 | 21.5301 | 23.3204 |
| `2025_only` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 125 | 50 | 14.3096 | 16.1319 | 17.439 |
| `2025_only` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 41 | 13 | 3.8872 | 4.3187 | 4.6643 |
| `2025_only` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 186 | 69 | 22.4922 | 25.1811 | 26.7098 |
| `2025_only` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 158 | 60 | 18.6698 | 20.9441 | 22.2451 |
| `2025_only` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 44 | 16 | 4.555 | 5.094 | 5.4064 |
| `2024_2025` | `strict_current_g4_scope` | `span_b` | 733 | 197 | 71.5668 | 79.3221 | 85.3813 |
| `2024_2025` | `strict_current_g4_scope` | `span_a` | 540 | 156 | 54.3744 | 60.4264 | 64.6806 |
| `2024_2025` | `strict_current_g4_scope` | `local_strict` | 254 | 57 | 19.7083 | 21.6565 | 23.2066 |
| `2024_2025` | `verified_g4_scope` | `span_b` | 831 | 215 | 82.7526 | 91.4634 | 96.3524 |
| `2024_2025` | `verified_g4_scope` | `span_a` | 713 | 183 | 68.2595 | 75.5043 | 79.5877 |
| `2024_2025` | `verified_g4_scope` | `local_strict` | 316 | 78 | 27.4882 | 30.3616 | 32.0019 |
| `2024_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 287 | 114 | 35.38 | 39.8031 | 43.308 |
| `2024_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 210 | 94 | 28.0057 | 31.6992 | 34.3266 |
| `2024_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 65 | 31 | 8.228 | 9.3375 | 10.2335 |
| `2024_2025` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 319 | 125 | 40.6079 | 45.6399 | 48.5062 |
| `2024_2025` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 268 | 110 | 34.3341 | 38.7168 | 41.224 |
| `2024_2025` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 77 | 39 | 10.6297 | 12.102 | 12.9569 |
| `2023_2025` | `strict_current_g4_scope` | `span_b` | 873 | 240 | 86.8146 | 96.3411 | 103.77 |
| `2023_2025` | `strict_current_g4_scope` | `span_a` | 644 | 194 | 66.5824 | 74.1924 | 79.5383 |
| `2023_2025` | `strict_current_g4_scope` | `local_strict` | 291 | 64 | 22.0517 | 24.2903 | 26.0664 |
| `2023_2025` | `verified_g4_scope` | `span_b` | 994 | 264 | 101.3349 | 112.1542 | 118.216 |
| `2023_2025` | `verified_g4_scope` | `span_a` | 846 | 227 | 83.7869 | 92.8733 | 97.9874 |
| `2023_2025` | `verified_g4_scope` | `local_strict` | 363 | 90 | 31.5901 | 34.9961 | 36.9371 |
| `2023_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 391 | 158 | 50.018 | 56.2387 | 61.144 |
| `2023_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 286 | 131 | 39.4299 | 44.6114 | 48.2861 |
| `2023_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 80 | 38 | 10.4459 | 11.8369 | 12.9531 |
| `2023_2025` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 440 | 173 | 57.7303 | 64.8028 | 68.8109 |
| `2023_2025` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 367 | 152 | 48.5518 | 54.664 | 58.1435 |
| `2023_2025` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 102 | 51 | 14.6047 | 16.6005 | 17.7519 |
| `2022_2025` | `strict_current_g4_scope` | `span_b` | 976 | 279 | 98.7454 | 109.7874 | 118.4079 |
| `2022_2025` | `strict_current_g4_scope` | `span_a` | 725 | 225 | 76.0116 | 84.8717 | 91.1006 |
| `2022_2025` | `strict_current_g4_scope` | `local_strict` | 325 | 73 | 24.8215 | 27.441 | 29.5169 |
| `2022_2025` | `verified_g4_scope` | `span_b` | 1122 | 316 | 117.716 | 130.6529 | 137.9169 |
| `2022_2025` | `verified_g4_scope` | `span_a` | 950 | 269 | 96.9293 | 107.7395 | 113.8326 |
| `2022_2025` | `verified_g4_scope` | `local_strict` | 411 | 102 | 35.8893 | 39.8006 | 42.0246 |
| `2022_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 471 | 196 | 61.4308 | 69.1106 | 75.1652 |
| `2022_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 345 | 161 | 48.3885 | 54.7603 | 59.277 |
| `2022_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 95 | 47 | 12.9373 | 14.6811 | 16.0773 |
| `2022_2025` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 543 | 224 | 73.2986 | 82.4036 | 87.5689 |
| `2022_2025` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 447 | 193 | 61.0372 | 68.8082 | 73.2322 |
| `2022_2025` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 131 | 64 | 18.9232 | 21.4579 | 22.913 |
| `2021_2025` | `strict_current_g4_scope` | `span_b` | 1079 | 311 | 110.9389 | 123.2852 | 132.907 |
| `2021_2025` | `strict_current_g4_scope` | `span_a` | 802 | 249 | 85.5924 | 95.4421 | 102.3416 |
| `2021_2025` | `strict_current_g4_scope` | `local_strict` | 333 | 77 | 25.8078 | 28.5395 | 30.7047 |
| `2021_2025` | `verified_g4_scope` | `span_b` | 1249 | 353 | 132.7498 | 147.2718 | 155.4146 |
| `2021_2025` | `verified_g4_scope` | `span_a` | 1056 | 299 | 110.2553 | 122.4266 | 129.2619 |
| `2021_2025` | `verified_g4_scope` | `local_strict` | 457 | 111 | 40.9589 | 45.267 | 47.6955 |
| `2021_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 559 | 228 | 73.1275 | 82.1465 | 89.2332 |
| `2021_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 418 | 186 | 57.795 | 65.1937 | 70.4139 |
| `2021_2025` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 103 | 51 | 13.9236 | 15.7796 | 17.2651 |
| `2021_2025` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 648 | 261 | 87.444 | 98.1434 | 104.1955 |
| `2021_2025` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 542 | 224 | 73.5749 | 82.7055 | 87.8786 |
| `2021_2025` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 165 | 73 | 22.9953 | 25.8958 | 27.5452 |

## 3. Per-year leakage funnel (novel entries)
| year | scope (reference) | prefilter | pre-ligand | post-ligand | Span B novel | Span A novel | Local novel |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025 | `strict_current_g4_scope` | 3166 | 2993 | 2516 | 541 | 406 | 205 |
| 2025 | `verified_g4_scope` | 3166 | 3099 | 2583 | 619 | 530 | 255 |
| 2025 | `strict_current_g4_scope_plus_existing772_priority313` | 3166 | 1976 | 1490 | 169 | 125 | 41 |
| 2025 | `verified_g4_scope_plus_existing772_priority313` | 3166 | 2035 | 1521 | 186 | 158 | 44 |
| 2024 | `strict_current_g4_scope` | 1513 | 1380 | 1110 | 192 | 134 | 49 |
| 2024 | `verified_g4_scope` | 1513 | 1458 | 1165 | 212 | 183 | 61 |
| 2024 | `strict_current_g4_scope_plus_existing772_priority313` | 1513 | 1380 | 1069 | 118 | 85 | 24 |
| 2024 | `verified_g4_scope_plus_existing772_priority313` | 1513 | 1458 | 1112 | 133 | 110 | 33 |
| 2023 | `strict_current_g4_scope` | 1513 | 1258 | 1042 | 140 | 104 | 37 |
| 2023 | `verified_g4_scope` | 1513 | 1478 | 1233 | 163 | 133 | 47 |
| 2023 | `strict_current_g4_scope_plus_existing772_priority313` | 1513 | 1258 | 1020 | 104 | 76 | 15 |
| 2023 | `verified_g4_scope_plus_existing772_priority313` | 1513 | 1478 | 1205 | 121 | 99 | 25 |
| 2022 | `strict_current_g4_scope` | 1628 | 1406 | 1152 | 103 | 81 | 34 |
| 2022 | `verified_g4_scope` | 1628 | 1542 | 1238 | 128 | 104 | 48 |
| 2022 | `strict_current_g4_scope_plus_existing772_priority313` | 1628 | 1406 | 1140 | 80 | 59 | 15 |
| 2022 | `verified_g4_scope_plus_existing772_priority313` | 1628 | 1542 | 1224 | 103 | 80 | 29 |
| 2021 | `strict_current_g4_scope` | 1303 | 1097 | 899 | 103 | 77 | 8 |
| 2021 | `verified_g4_scope` | 1303 | 1200 | 971 | 127 | 106 | 46 |
| 2021 | `strict_current_g4_scope_plus_existing772_priority313` | 1303 | 1097 | 886 | 88 | 73 | 8 |
| 2021 | `verified_g4_scope_plus_existing772_priority313` | 1303 | 1200 | 953 | 105 | 95 | 34 |

## 4. Unaudited 327 / 366 2025 quantification
- audited baseline union `772 ∪ 313 ∪ 39 reps` = `1124` PDBs; unaudited 2025 prefilter entries = `327`
- `span_b` / `strict_current_g4_scope`: components touching 327 = `114`, with baseline = `82`, without baseline = `32`, novel beyond baseline + prior reference = `0`, surviving 327 entries = `34`
- `span_b` / `verified_g4_scope`: components touching 327 = `114`, with baseline = `82`, without baseline = `32`, novel beyond baseline + prior reference = `1`, surviving 327 entries = `54`
- `span_a` / `strict_current_g4_scope`: components touching 327 = `103`, with baseline = `74`, without baseline = `29`, novel beyond baseline + prior reference = `0`, surviving 327 entries = `23`
- `span_a` / `verified_g4_scope`: components touching 327 = `103`, with baseline = `74`, without baseline = `29`, novel beyond baseline + prior reference = `0`, surviving 327 entries = `36`
- `local_strict` / `strict_current_g4_scope`: components touching 327 = `17`, with baseline = `13`, without baseline = `4`, novel beyond baseline + prior reference = `0`, surviving 327 entries = `6`
- `local_strict` / `verified_g4_scope`: components touching 327 = `17`, with baseline = `13`, without baseline = `4`, novel beyond baseline + prior reference = `0`, surviving 327 entries = `16`

## 5. Audited Protocol v1 baseline + attrition model
- strict_current_g4_scope audited baseline: Span-B max `66` clusters (union `68`), local union `52`
- verified_g4_scope sensitivity baseline: Span-B max `72` clusters (union `74`), local union `55`
- strict_current_g4_scope Span-B conservative: p_struct=0.25641, p_pb|struct=0.922342, p_residual_clean|metadata=0.802885 -> p_entry=0.189881
- strict_current_g4_scope Span-B empirical_median: p_struct=0.298929, p_pb|struct=0.922342, p_residual_clean|metadata=0.802885 -> p_entry=0.221367
- strict_current_g4_scope Span-B optimistic: p_struct=0.298929, p_pb|struct=1.0, p_residual_clean|metadata=0.827434 -> p_entry=0.247344
- verified_g4_scope Span-B conservative: p_struct=0.25641, p_pb|struct=0.922342, p_residual_clean|metadata=0.827434 -> p_entry=0.195686
- verified_g4_scope Span-B empirical_median: p_struct=0.298929, p_pb|struct=0.922342, p_residual_clean|metadata=0.827434 -> p_entry=0.228135
- verified_g4_scope Span-B optimistic: p_struct=0.298929, p_pb|struct=1.0, p_residual_clean|metadata=0.827434 -> p_entry=0.247344

## 6. Recommendation
- verdict: `PROTOCOL_V2_NO_CUTOFF_THROUGH_2021_REACHES_150_SPAN_B_STRICT; 2021_CLEARS_100_HARD_MIN_WITH_20PCT_MARGIN_MEDIAN_ONLY`
- selected cutoff: `2021-01-01T00:00:00Z`
- selected cutoff for >=150: `None`
- minimum cutoff for >=100 with >20% margin (>=120): empirical-median `2021-01-01T00:00:00Z`, conservative `None`, optimistic `2021-01-01T00:00:00Z`
- criterion: `no evaluated window through 2021 reaches >=150 projected realized clusters under strict_current_g4_scope Span-B; earliest >=100-with->20%-margin cutoff reported separately`
- reliability note: No evaluated cutoff through 2021 reaches >=150 projected realized clusters under strict_current_g4_scope Span-B in any scenario. 2021-01-01 is the earliest cutoff that clears the >=100 hard minimum with >20% margin (>=120) in the empirical-median scenario, but it misses >=150 and misses >=120 in the conservative scenario; a still-earlier cutoff or a different source/protocol (without threshold weakening) is required for >=150.

## 7. Limitations / unknowns
- PROPOSED_V2_FEASIBILITY_ONLY: metadata + sequence + ligand-prefilter audit only; zero mmCIF downloads, zero PoseBusters/structural re-audit of new entries, zero docking/training/inference/RMSD, locked_v1 absent, vault unsealed, all five claim flags false, G4/G6 BLOCKED, stage2_training_authorized false.
- Projected realized cluster yields use the cluster-level formula 1-(1-p_entry)^k with empirical Stage-1.1/1.3/1.4 structural, PoseBusters 0.3.1, and residual site/LIT attrition; real-world within-cluster correlation is not modeled and can make independent-entry projections optimistic.
- Binding-site 3D verification remains PARTIAL_3D_SITE_UNVERIFIED for the frozen prior/G4 reference fallback; only sequence-level site default survival is calibrated empirically and used in projections; no certified 3D-binding-site zero-leakage claim is made.
- 2025/2024 frozen caches are consumed read-only and hash-verified; 2023/2022 (and the 2021-01-01 requirement-4 fallback extension) RCSB Search+GraphQL metadata are fetched with provenance-bound cache keys (binding query SHA-256, field spec SHA-256, schema v2_provenance_bound) and exact frozen prefilter.
