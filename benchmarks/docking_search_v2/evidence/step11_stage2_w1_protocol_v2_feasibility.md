# Step 11 Stage 2.0 W1 — Multi-Year Protocol v2 Feasibility Audit

- **schema:** `betelgeuze.step11_stage2_w1_protocol_v2_feasibility/1.0.0`
- **base_commit:** `c4e2d263c9d88db1d0509fb85e7424ba37f46f72`; **branch:** `feat/step11-s2-w1-multiyear-feasibility`
- **label:** `PROPOSED_V2_MULTIYEAR_FEASIBILITY_ONLY`; **applied_to_stage1=false**; **locked_v1_exists=false**; **vault_sealed=false**; **stage2_training_authorized=false**
- **G4_STATUS=BLOCKED**; **G6_STATUS=BLOCKED**; **claim_flags all false**; **zero-torch=true**; **mmcif_downloads=0**; **docking/training/inference/RMSD=0**
- **verdict:** `PROTOCOL_V2_NO_WINDOW_THROUGH_2021_HAS_RHO0_EXPECTED_EK_GE_150_SPAN_B_STRICT; 150_IS_NOT_MATHEMATICALLY_RULED_OUT; 2021_SNAPSHOT_WINDOW_CLEARS_120_EXPECTED_YIELD_MARGIN_MEDIAN_ONLY`
- **selected cutoff:** `2021-01-01T00:00:00Z`
- **selected window:** `2021_2026_snapshot`

## 1. Data snapshot metadata & true 2021–2026 release-year split
| true release year | raw RCSB entries | prefilter-passing entries |
|---|---:|---:|
| 2021 | 6284 | 1303 |
| 2022 | 6938 | 1628 |
| 2023 | 6817 | 1513 |
| 2024 | 6426 | 1513 |
| 2025 | 7151 | 1465 |
| 2026 | 6995 | 1701 |
- post-2025 frozen cache (`>=2025-01-01`): 2025 = `7151` raw / `1465` prefilter, 2026 = `6995` raw / `1701` prefilter; total `14146` raw / `3166` prefilter; `pct_2026_of_post2025_prefilter` = `53.7271%`
- `snapshot_max_initial_release_date`: `2026-12-23T00:00:00Z`
- freeze note: 2026 is a partial-year snapshot frozen at snapshot_max_initial_release_date=2026-12-23T00:00:00Z; snapshot-inclusive windows include every 2026 entry present in the frozen >=2025-01-01 cache through this date and must not be interpreted as complete calendar-year 2026 coverage. Calendar-bounded *_calendar windows strictly exclude all 2026 entries.
- strict calendar-year contamination checks (fail-closed): 2021=raw:6284/prefilter:1303, 2022=raw:6938/prefilter:1628, 2023=raw:6817/prefilter:1513, 2024=raw:6426/prefilter:1513, 2025=raw:7151/prefilter:1465, 2026=raw:6995/prefilter:1701
- calendar-window 2026 exclusion validation: `{'calendar_windows_checked': 20, 'calendar_window_components_checked': 6966, 'calendar_window_members_checked': 20001, 'no_2026_entries_in_calendar_windows': True}`

## 2. Frozen cache + fetched metadata provenance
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
- frozen >=2025-01-01 prefilter recomputation matches cache: `True` (3166 entries, 3333 passing ligands across true 2025+2026)
- 2024 prefilter cache checks: `{'entries_count_matches': True, 'prefilter_passing_entries_count_matches': True, 'prefilter_passing_ids_match_entries': True, 'prefilter_ligand_total_matches': True, 'all_prefilter_passing_have_sequences': True}` (6426 entries, 1513 passing, 1540 ligands)
- 2023 cached metadata: search_total `6817`, GraphQL `6817` entries (69 pages, 13159296 B), prefilter passing `1513` / `1548` ligands, binding_query_sha256 `d916d1725ae782a83a7c8f83bf26a18ad76a89ac895fea42482449450e21cda4`
- 2022 cached metadata: search_total `6938`, GraphQL `6938` entries (70 pages, 13325555 B), prefilter passing `1628` / `1702` ligands, binding_query_sha256 `830a603023edc01b1cfaa359eba57464b71ac8b9ce02857cec4404c734c15032`
- 2021 cached metadata: search_total `6284`, GraphQL `6284` entries (63 pages, 12197643 B), prefilter passing `1303` / `1336` ligands, binding_query_sha256 `6d91bba42f45664728b1fe2b02e5ee4c18f09a64e29dfa61b2a63fedb6dae905`
- MMseqs2 `15-6f452` binary sha `190a6f34ae23465d8f894b05088364e889ee91f185ba26040922af7efdfa7ff7`; query sha `f8744ea5d9ddedbd776126f9bc0a10eb36a6e3bbb6afe59f7f8efb233add5204` (3182 seqs); target sha `139cdf3b1a2ac1f4136535183ef84b65af2a8052e1b1c559a61210cb2b812e75` (5982 seqs); params `['--min-seq-id', '0.25', '-c', '0.0', '--cov-mode', '0', '-s', '7.5', '--max-seqs', '5000', '-e', '10']`; threads `2`; rows `195554`

## 3. Cumulative multi-year window results (calendar vs snapshot)
Calendar-bounded `*_calendar` windows strictly exclude 2026; snapshot-inclusive `*_snapshot` windows include the frozen partial 2026 cache through `snapshot_max_initial_release_date`. Projected values below are expected realized clusters `E[K]` at `rho=0` (within-cluster independence); `E[K] < 150` is an expectation-only statement and does NOT mathematically rule out `K >= 150`. Exact tails and rho sensitivity follow in section 4.

| window | kind | scope (reference) | rule | novel entries | clusters | E[K] conservative | E[K] empirical-median | E[K] optimistic |
|---|---|---|---|---:|---:|---:|---:|---:|
| `2025_calendar_only` | `calendar_bounded` | `strict_current_g4_scope` | `span_b` | 291 | 87 | 29.8381 | 33.1317 | 35.718 |
| `2025_calendar_only` | `calendar_bounded` | `strict_current_g4_scope` | `span_a` | 207 | 66 | 20.846 | 23.1793 | 24.8338 |
| `2025_calendar_only` | `calendar_bounded` | `strict_current_g4_scope` | `local_strict` | 135 | 22 | 9.1621 | 9.8531 | 10.3911 |
| `2025_calendar_only` | `calendar_bounded` | `verified_g4_scope` | `span_b` | 309 | 93 | 32.9266 | 36.587 | 38.6586 |
| `2025_calendar_only` | `calendar_bounded` | `verified_g4_scope` | `span_a` | 273 | 77 | 26.7325 | 29.5905 | 31.212 |
| `2025_calendar_only` | `calendar_bounded` | `verified_g4_scope` | `local_strict` | 155 | 31 | 12.0014 | 13.0484 | 13.6401 |
| `2025_calendar_only` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 91 | 37 | 11.2307 | 12.6059 | 13.694 |
| `2025_calendar_only` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 66 | 29 | 8.1017 | 9.1466 | 9.8956 |
| `2025_calendar_only` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 32 | 8 | 2.4766 | 2.7195 | 2.9165 |
| `2025_calendar_only` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 98 | 41 | 12.7135 | 14.2938 | 15.1958 |
| `2025_calendar_only` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 84 | 35 | 10.5212 | 11.8282 | 12.5772 |
| `2025_calendar_only` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 34 | 10 | 2.9132 | 3.2273 | 3.4112 |
| `2024_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `span_b` | 483 | 144 | 49.5123 | 55.1328 | 59.5531 |
| `2024_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `span_a` | 341 | 112 | 37.0781 | 41.3565 | 44.3751 |
| `2024_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `local_strict` | 184 | 43 | 14.6067 | 16.0347 | 17.1754 |
| `2024_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `span_b` | 521 | 155 | 55.2516 | 61.5035 | 65.0425 |
| `2024_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `span_a` | 456 | 132 | 45.7342 | 50.8861 | 53.8138 |
| `2024_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `local_strict` | 216 | 60 | 19.6829 | 21.8317 | 23.0691 |
| `2024_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 209 | 90 | 27.4828 | 31.0176 | 33.8212 |
| `2024_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 151 | 73 | 21.8274 | 24.7525 | 26.8288 |
| `2024_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 56 | 26 | 6.8174 | 7.7383 | 8.4857 |
| `2024_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 231 | 97 | 30.9644 | 34.8918 | 37.1319 |
| `2024_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 194 | 85 | 26.2159 | 29.6406 | 31.6017 |
| `2024_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 67 | 34 | 9.0262 | 10.2873 | 11.0229 |
| `2023_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `span_b` | 623 | 188 | 64.9583 | 72.3816 | 78.199 |
| `2023_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `span_a` | 445 | 151 | 49.4087 | 55.2803 | 59.4195 |
| `2023_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `local_strict` | 221 | 50 | 16.9544 | 18.6702 | 20.0359 |
| `2023_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `span_b` | 684 | 206 | 74.1514 | 82.5783 | 87.3311 |
| `2023_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `span_a` | 589 | 178 | 61.5006 | 68.5638 | 72.5667 |
| `2023_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `local_strict` | 263 | 72 | 23.7872 | 26.4671 | 28.0047 |
| `2023_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 313 | 135 | 42.2496 | 47.6173 | 51.8525 |
| `2023_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 227 | 111 | 33.371 | 37.8213 | 40.9745 |
| `2023_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 71 | 33 | 9.0354 | 10.2377 | 11.2052 |
| `2023_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 352 | 146 | 48.2218 | 54.2266 | 57.6319 |
| `2023_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 293 | 128 | 40.5572 | 45.7497 | 48.7074 |
| `2023_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 92 | 46 | 13.0011 | 14.7859 | 15.8179 |
| `2022_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `span_b` | 726 | 229 | 77.0574 | 86.0345 | 93.0774 |
| `2022_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `span_a` | 526 | 184 | 58.9404 | 66.0973 | 71.1484 |
| `2022_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `local_strict` | 255 | 61 | 19.8256 | 21.9571 | 23.6549 |
| `2022_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `span_b` | 812 | 262 | 90.7842 | 101.3962 | 107.395 |
| `2022_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `span_a` | 693 | 223 | 74.8357 | 83.6807 | 88.6993 |
| `2022_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `local_strict` | 311 | 86 | 28.329 | 31.5748 | 33.4323 |
| `2022_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 393 | 173 | 53.6782 | 60.5015 | 65.8835 |
| `2022_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 286 | 141 | 42.3296 | 47.9702 | 51.9654 |
| `2022_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 86 | 42 | 11.5267 | 13.0818 | 14.3295 |
| `2022_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 455 | 198 | 63.8435 | 71.8912 | 76.4608 |
| `2022_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 373 | 170 | 53.0804 | 59.9454 | 63.8566 |
| `2022_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 121 | 59 | 17.3197 | 19.6433 | 20.979 |
| `2021_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `span_b` | 829 | 262 | 89.6128 | 99.9557 | 108.0476 |
| `2021_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `span_a` | 603 | 209 | 68.7883 | 76.9956 | 82.7612 |
| `2021_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | `local_strict` | 263 | 65 | 20.8119 | 23.0556 | 24.8427 |
| `2021_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `span_b` | 939 | 299 | 106.5633 | 118.8529 | 125.777 |
| `2021_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `span_a` | 799 | 253 | 88.6038 | 98.8766 | 104.6714 |
| `2021_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | `local_strict` | 357 | 96 | 33.7856 | 37.5021 | 39.6057 |
| `2021_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 481 | 206 | 65.6398 | 73.8628 | 80.3257 |
| `2021_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 359 | 167 | 52.0032 | 58.7315 | 63.4741 |
| `2021_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 94 | 46 | 12.513 | 14.1803 | 15.5173 |
| `2021_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 560 | 235 | 78.211 | 87.892 | 93.3691 |
| `2021_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 468 | 201 | 65.8389 | 74.1024 | 78.7833 |
| `2021_2025_calendar` | `calendar_bounded` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 155 | 68 | 21.5065 | 24.22 | 25.7635 |
| `2026_snapshot_only` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_b` | 250 | 74 | 27.5722 | 30.5293 | 32.8082 |
| `2026_snapshot_only` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_a` | 199 | 60 | 21.1121 | 23.3992 | 24.9921 |
| `2026_snapshot_only` | `snapshot_inclusive` | `strict_current_g4_scope` | `local_strict` | 70 | 19 | 7.1166 | 7.8767 | 8.4657 |
| `2026_snapshot_only` | `snapshot_inclusive` | `verified_g4_scope` | `span_b` | 310 | 86 | 34.2577 | 37.7778 | 39.7295 |
| `2026_snapshot_only` | `snapshot_inclusive` | `verified_g4_scope` | `span_a` | 257 | 73 | 27.8701 | 30.7825 | 32.4065 |
| `2026_snapshot_only` | `snapshot_inclusive` | `verified_g4_scope` | `local_strict` | 100 | 27 | 10.435 | 11.4914 | 12.0791 |
| `2026_snapshot_only` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 78 | 28 | 8.5476 | 9.5627 | 10.3656 |
| `2026_snapshot_only` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 59 | 24 | 6.3173 | 7.1341 | 7.725 |
| `2026_snapshot_only` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 9 | 5 | 1.4106 | 1.5993 | 1.7478 |
| `2026_snapshot_only` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 88 | 33 | 10.3868 | 11.6443 | 12.3604 |
| `2026_snapshot_only` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 74 | 29 | 8.3307 | 9.3618 | 9.9557 |
| `2026_snapshot_only` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 10 | 6 | 1.6418 | 1.8667 | 1.9952 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_b` | 541 | 141 | 52.794 | 58.2806 | 62.5499 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_a` | 406 | 110 | 38.5597 | 42.6611 | 45.5498 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `local_strict` | 205 | 36 | 14.5354 | 15.7144 | 16.6353 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `span_b` | 619 | 156 | 61.5679 | 67.7947 | 71.278 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `span_a` | 530 | 129 | 49.714 | 54.6727 | 57.4579 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `local_strict` | 255 | 51 | 20.0682 | 21.838 | 22.8358 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 169 | 61 | 19.2618 | 21.5301 | 23.3204 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 125 | 50 | 14.3096 | 16.1319 | 17.439 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 41 | 13 | 3.8872 | 4.3187 | 4.6643 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 186 | 69 | 22.4922 | 25.1811 | 26.7098 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 158 | 60 | 18.6698 | 20.9441 | 22.2451 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 44 | 16 | 4.555 | 5.094 | 5.4064 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_b` | 733 | 197 | 71.5668 | 79.3221 | 85.3813 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_a` | 540 | 156 | 54.3744 | 60.4264 | 64.6806 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `local_strict` | 254 | 57 | 19.7083 | 21.6565 | 23.2066 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `span_b` | 831 | 215 | 82.7526 | 91.4634 | 96.3524 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `span_a` | 713 | 183 | 68.2595 | 75.5043 | 79.5877 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `local_strict` | 316 | 78 | 27.4882 | 30.3616 | 32.0019 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 287 | 114 | 35.38 | 39.8031 | 43.308 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 210 | 94 | 28.0057 | 31.6992 | 34.3266 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 65 | 31 | 8.228 | 9.3375 | 10.2335 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 319 | 125 | 40.6079 | 45.6399 | 48.5062 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 268 | 110 | 34.3341 | 38.7168 | 41.224 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 77 | 39 | 10.6297 | 12.102 | 12.9569 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_b` | 873 | 240 | 86.8146 | 96.3411 | 103.77 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_a` | 644 | 194 | 66.5824 | 74.1924 | 79.5383 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `local_strict` | 291 | 64 | 22.0517 | 24.2903 | 26.0664 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `span_b` | 994 | 264 | 101.3349 | 112.1542 | 118.216 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `span_a` | 846 | 227 | 83.7869 | 92.8733 | 97.9874 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `local_strict` | 363 | 90 | 31.5901 | 34.9961 | 36.9371 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 391 | 158 | 50.018 | 56.2387 | 61.144 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 286 | 131 | 39.4299 | 44.6114 | 48.2861 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 80 | 38 | 10.4459 | 11.8369 | 12.9531 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 440 | 173 | 57.7303 | 64.8028 | 68.8109 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 367 | 152 | 48.5518 | 54.664 | 58.1435 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 102 | 51 | 14.6047 | 16.6005 | 17.7519 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_b` | 976 | 279 | 98.7454 | 109.7874 | 118.4079 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_a` | 725 | 225 | 76.0116 | 84.8717 | 91.1006 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `local_strict` | 325 | 73 | 24.8215 | 27.441 | 29.5169 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `span_b` | 1122 | 316 | 117.716 | 130.6529 | 137.9169 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `span_a` | 950 | 269 | 96.9293 | 107.7395 | 113.8326 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `local_strict` | 411 | 102 | 35.8893 | 39.8006 | 42.0246 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 471 | 196 | 61.4308 | 69.1106 | 75.1652 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 345 | 161 | 48.3885 | 54.7603 | 59.277 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 95 | 47 | 12.9373 | 14.6811 | 16.0773 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 543 | 224 | 73.2986 | 82.4036 | 87.5689 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 447 | 193 | 61.0372 | 68.8082 | 73.2322 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 131 | 64 | 18.9232 | 21.4579 | 22.913 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_b` | 1079 | 311 | 110.9389 | 123.2852 | 132.907 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `span_a` | 802 | 249 | 85.5924 | 95.4421 | 102.3416 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | `local_strict` | 333 | 77 | 25.8078 | 28.5395 | 30.7047 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `span_b` | 1249 | 353 | 132.7498 | 147.2718 | 155.4146 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `span_a` | 1056 | 299 | 110.2553 | 122.4266 | 129.2619 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | `local_strict` | 457 | 111 | 40.9589 | 45.267 | 47.6955 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_b` | 559 | 228 | 73.1275 | 82.1465 | 89.2332 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `span_a` | 418 | 186 | 57.795 | 65.1937 | 70.4139 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope_plus_existing772_priority313` | `local_strict` | 103 | 51 | 13.9236 | 15.7796 | 17.2651 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_b` | 648 | 261 | 87.444 | 98.1434 | 104.1955 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `span_a` | 542 | 224 | 73.5749 | 82.7055 | 87.8786 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope_plus_existing772_priority313` | `local_strict` | 165 | 73 | 22.9953 | 25.8958 | 27.5452 |

## 4. Exact yield distribution, tail probabilities & within-cluster correlation sensitivity
Method: exact deterministic Poisson-Binomial DP convolution over Beta-Binomial cluster survival probabilities with `rho` in `[0.0, 0.25, 0.5, 0.75, 1.0]`; zero Monte Carlo noise. `rho=0.0` is independent-entry optimistic (`1-(1-p)^k`); `rho=1.0` is perfect within-cluster correlation (`P(cluster survives)=p` regardless of k). 95% PIs are exact discrete quantiles.
Even the `>=100` hard minimum is NOT guaranteed under moderate-to-high intra-cluster correlation (`rho >= 0.50`) for `2021_2025_calendar` or `2021_2026_snapshot`; exact probabilities are reported below and in JSON for conservative, empirical-median, and optimistic p_entry.

### 4a. Key windows — Span B strict & verified, all scenarios, `rho` 0.0 / 0.5 / 1.0
| window | scope | scenario | rho | entries | clusters | E[K] | 95% PI | P(K>=100) | P(K>=120) | P(K>=150) |
|---|---|---|---:|---:|---:|---:|---|---:|---:|---:|
| `2021_2025_calendar` | `strict_current_g4_scope` | `conservative` | 0.0 | 829 | 262 | 89.6128 | `[77, 103]` | 0.0728632 | 8.54706e-06 | 1.58447e-17 |
| `2021_2025_calendar` | `strict_current_g4_scope` | `conservative` | 0.5 | 829 | 262 | 66.6180 | `[53, 80]` | 2.30015e-06 | 2.43161e-13 | 5.75349e-29 |
| `2021_2025_calendar` | `strict_current_g4_scope` | `conservative` | 1.0 | 829 | 262 | 49.7488 | `[38, 62]` | 3.92461e-13 | 5.40303e-23 | 9.50937e-43 |
| `2021_2025_calendar` | `strict_current_g4_scope` | `empirical_median` | 0.0 | 829 | 262 | 99.9557 | `[87, 114]` | 0.52353 | 0.00272898 | 2.3489e-12 |
| `2021_2025_calendar` | `strict_current_g4_scope` | `empirical_median` | 0.5 | 829 | 262 | 76.5840 | `[63, 91]` | 0.000899659 | 4.56831e-09 | 3.91258e-22 |
| `2021_2025_calendar` | `strict_current_g4_scope` | `empirical_median` | 1.0 | 829 | 262 | 57.9982 | `[45, 71]` | 3.3529e-09 | 2.0876e-17 | 1.15984e-34 |
| `2021_2025_calendar` | `strict_current_g4_scope` | `optimistic` | 0.0 | 829 | 262 | 108.0476 | `[94, 122]` | 0.888165 | 0.052822 | 4.35391e-09 |
| `2021_2025_calendar` | `strict_current_g4_scope` | `optimistic` | 0.5 | 829 | 262 | 84.6051 | `[70, 99]` | 0.0227529 | 2.0133e-06 | 1.42347e-17 |
| `2021_2025_calendar` | `strict_current_g4_scope` | `optimistic` | 1.0 | 829 | 262 | 64.8041 | `[51, 79]` | 1.03409e-06 | 1.10694e-13 | 4.57593e-29 |
| `2021_2025_calendar` | `verified_g4_scope` | `conservative` | 0.0 | 939 | 299 | 106.5633 | `[92, 121]` | 0.832685 | 0.0396722 | 6.32343e-09 |
| `2021_2025_calendar` | `verified_g4_scope` | `conservative` | 0.5 | 939 | 299 | 79.0269 | `[65, 94]` | 0.00357444 | 9.39529e-08 | 3.30701e-19 |
| `2021_2025_calendar` | `verified_g4_scope` | `conservative` | 1.0 | 939 | 299 | 58.5101 | `[45, 72]` | 1.13995e-08 | 2.43157e-16 | 2.70415e-32 |
| `2021_2025_calendar` | `verified_g4_scope` | `empirical_median` | 0.0 | 939 | 299 | 118.8529 | `[104, 134]` | 0.995617 | 0.463391 | 2.86606e-05 |
| `2021_2025_calendar` | `verified_g4_scope` | `empirical_median` | 0.5 | 939 | 299 | 90.7924 | `[76, 106]` | 0.131266 | 0.000149026 | 1.92794e-13 |
| `2021_2025_calendar` | `verified_g4_scope` | `empirical_median` | 1.0 | 939 | 299 | 68.2124 | `[54, 83]` | 1.78178e-05 | 1.71701e-11 | 6.19771e-25 |
| `2021_2025_calendar` | `verified_g4_scope` | `optimistic` | 0.0 | 939 | 299 | 125.7770 | `[111, 141]` | 0.9998 | 0.796397 | 0.000957926 |
| `2021_2025_calendar` | `verified_g4_scope` | `optimistic` | 0.5 | 939 | 299 | 97.6001 | `[82, 113]` | 0.402541 | 0.00315314 | 9.92595e-11 |
| `2021_2025_calendar` | `verified_g4_scope` | `optimistic` | 1.0 | 939 | 299 | 73.9559 | `[60, 89]` | 0.000446955 | 3.36279e-09 | 2.80553e-21 |
| `2021_2026_snapshot` | `strict_current_g4_scope` | `conservative` | 0.0 | 1079 | 311 | 110.9389 | `[97, 125]` | 0.941306 | 0.122748 | 1.78478e-07 |
| `2021_2026_snapshot` | `strict_current_g4_scope` | `conservative` | 0.5 | 1079 | 311 | 80.9640 | `[66, 96]` | 0.00795876 | 4.5994e-07 | 6.93952e-18 |
| `2021_2026_snapshot` | `strict_current_g4_scope` | `conservative` | 1.0 | 1079 | 311 | 59.0530 | `[46, 73]` | 2.23005e-08 | 7.68215e-16 | 2.313e-31 |
| `2021_2026_snapshot` | `strict_current_g4_scope` | `empirical_median` | 0.0 | 1079 | 311 | 123.2852 | `[109, 138]` | 0.999355 | 0.690745 | 0.000307513 |
| `2021_2026_snapshot` | `strict_current_g4_scope` | `empirical_median` | 0.5 | 1079 | 311 | 92.9681 | `[78, 109]` | 0.202316 | 0.000474063 | 2.50111e-12 |
| `2021_2026_snapshot` | `strict_current_g4_scope` | `empirical_median` | 1.0 | 1079 | 311 | 68.8451 | `[55, 83]` | 2.96248e-05 | 4.45958e-11 | 4.15571e-24 |
| `2021_2026_snapshot` | `strict_current_g4_scope` | `optimistic` | 0.0 | 1079 | 311 | 132.9070 | `[118, 148]` | 0.999996 | 0.961296 | 0.0155478 |
| `2021_2026_snapshot` | `strict_current_g4_scope` | `optimistic` | 0.5 | 1079 | 311 | 102.6088 | `[87, 119]` | 0.64801 | 0.0189702 | 7.67279e-09 |
| `2021_2026_snapshot` | `strict_current_g4_scope` | `optimistic` | 1.0 | 1079 | 311 | 76.9240 | `[62, 92]` | 0.00190998 | 4.71668e-08 | 3.19403e-19 |
| `2021_2026_snapshot` | `verified_g4_scope` | `conservative` | 0.0 | 1249 | 353 | 132.7498 | `[117, 148]` | 0.999992 | 0.953991 | 0.0180176 |
| `2021_2026_snapshot` | `verified_g4_scope` | `conservative` | 0.5 | 1249 | 353 | 96.1233 | `[80, 112]` | 0.336904 | 0.00247158 | 1.80795e-10 |
| `2021_2026_snapshot` | `verified_g4_scope` | `conservative` | 1.0 | 1249 | 353 | 69.0772 | `[55, 84]` | 4.69974e-05 | 1.38621e-10 | 7.37947e-23 |
| `2021_2026_snapshot` | `verified_g4_scope` | `empirical_median` | 0.0 | 1249 | 353 | 147.2718 | `[132, 163]` | 1 | 0.999766 | 0.389697 |
| `2021_2026_snapshot` | `verified_g4_scope` | `empirical_median` | 0.5 | 1249 | 353 | 110.2594 | `[94, 127]` | 0.898679 | 0.138039 | 3.12873e-06 |
| `2021_2026_snapshot` | `verified_g4_scope` | `empirical_median` | 1.0 | 1249 | 353 | 80.5317 | `[65, 96]` | 0.00920976 | 1.14083e-06 | 1.90237e-16 |
| `2021_2026_snapshot` | `verified_g4_scope` | `optimistic` | 0.0 | 1249 | 353 | 155.4146 | `[140, 171]` | 1 | 0.999997 | 0.765454 |
| `2021_2026_snapshot` | `verified_g4_scope` | `optimistic` | 0.5 | 1249 | 353 | 118.4179 | `[102, 135]` | 0.986754 | 0.447781 | 0.000196388 |
| `2021_2026_snapshot` | `verified_g4_scope` | `optimistic` | 1.0 | 1249 | 353 | 87.3124 | `[72, 103]` | 0.0679214 | 6.08448e-05 | 2.27142e-13 |

### 4b. All windows — Span B empirical-median scenario, `rho` 0.0 / 0.5 / 1.0
| window | kind | scope | rho | E[K] | 95% PI | P(K>=100) | P(K>=120) | P(K>=150) |
|---|---|---|---:|---:|---|---:|---:|---:|
| `2025_calendar_only` | `calendar_bounded` | `strict_current_g4_scope` | 0.0 | 33.1317 | `[26, 41]` | 0 | 0 | 0 |
| `2025_calendar_only` | `calendar_bounded` | `strict_current_g4_scope` | 0.5 | 25.4421 | `[18, 34]` | 0 | 0 | 0 |
| `2025_calendar_only` | `calendar_bounded` | `strict_current_g4_scope` | 1.0 | 19.2589 | `[12, 27]` | 0 | 0 | 0 |
| `2025_calendar_only` | `calendar_bounded` | `verified_g4_scope` | 0.0 | 36.5870 | `[29, 45]` | 0 | 0 | 0 |
| `2025_calendar_only` | `calendar_bounded` | `verified_g4_scope` | 0.5 | 28.1446 | `[20, 37]` | 0 | 0 | 0 |
| `2025_calendar_only` | `calendar_bounded` | `verified_g4_scope` | 1.0 | 21.2166 | `[14, 29]` | 0 | 0 | 0 |
| `2024_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 0.0 | 55.1328 | `[45, 65]` | 6.56397e-17 | 8.15437e-34 | 0 |
| `2024_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 0.5 | 42.3903 | `[32, 53]` | 3.70484e-24 | 7.98242e-43 | 0 |
| `2024_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 1.0 | 31.8768 | `[22, 42]` | 1.37022e-33 | 9.05484e-55 | 0 |
| `2024_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 0.0 | 61.5035 | `[51, 72]` | 4.14373e-12 | 9.25053e-26 | 1.5622e-61 |
| `2024_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 0.5 | 47.2496 | `[36, 58]` | 3.82426e-19 | 7.7469e-35 | 5.2092e-73 |
| `2024_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 1.0 | 35.3609 | `[25, 46]` | 2.07164e-28 | 8.43888e-47 | 1.035e-88 |
| `2023_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 0.0 | 72.3816 | `[61, 84]` | 3.54592e-06 | 6.00913e-15 | 7.55599e-37 |
| `2023_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 0.5 | 55.3846 | `[44, 67]` | 2.76086e-12 | 1.81752e-23 | 2.86577e-48 |
| `2023_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 1.0 | 41.6170 | `[31, 53]` | 1.8348e-20 | 2.04291e-34 | 4.21692e-63 |
| `2023_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 0.0 | 82.5783 | `[71, 95]` | 0.00356952 | 3.45287e-09 | 8.21304e-26 |
| `2023_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 0.5 | 62.9969 | `[51, 76]` | 2.44053e-08 | 3.5738e-17 | 2.82807e-37 |
| `2023_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 1.0 | 46.9958 | `[35, 59]` | 5.98566e-16 | 8.95139e-28 | 4.17625e-52 |
| `2022_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 0.0 | 86.0345 | `[73, 99]` | 0.0199396 | 2.60703e-07 | 3.07079e-21 |
| `2022_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 0.5 | 66.4402 | `[54, 80]` | 9.64766e-07 | 2.62983e-14 | 1.39438e-31 |
| `2022_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 1.0 | 50.6930 | `[39, 63]` | 3.53263e-13 | 1.7361e-23 | 1.17878e-44 |
| `2022_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 0.0 | 101.3962 | `[88, 115]` | 0.604529 | 0.00528886 | 1.24162e-11 |
| `2022_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 0.5 | 78.4228 | `[64, 93]` | 0.00213046 | 2.16535e-08 | 5.48124e-21 |
| `2022_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 1.0 | 59.7714 | `[47, 73]` | 1.71039e-08 | 2.28691e-16 | 4.03816e-33 |
| `2021_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 0.0 | 99.9557 | `[87, 114]` | 0.52353 | 0.00272898 | 2.3489e-12 |
| `2021_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 0.5 | 76.5840 | `[63, 91]` | 0.000899659 | 4.56831e-09 | 3.91258e-22 |
| `2021_2025_calendar` | `calendar_bounded` | `strict_current_g4_scope` | 1.0 | 57.9982 | `[45, 71]` | 3.3529e-09 | 2.0876e-17 | 1.15984e-34 |
| `2021_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 0.0 | 118.8529 | `[104, 134]` | 0.995617 | 0.463391 | 2.86606e-05 |
| `2021_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 0.5 | 90.7924 | `[76, 106]` | 0.131266 | 0.000149026 | 1.92794e-13 |
| `2021_2025_calendar` | `calendar_bounded` | `verified_g4_scope` | 1.0 | 68.2124 | `[54, 83]` | 1.78178e-05 | 1.71701e-11 | 6.19771e-25 |
| `2026_snapshot_only` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.0 | 30.5293 | `[24, 38]` | 0 | 0 | 0 |
| `2026_snapshot_only` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.5 | 22.4903 | `[15, 30]` | 0 | 0 | 0 |
| `2026_snapshot_only` | `snapshot_inclusive` | `strict_current_g4_scope` | 1.0 | 16.3812 | `[10, 24]` | 0 | 0 | 0 |
| `2026_snapshot_only` | `snapshot_inclusive` | `verified_g4_scope` | 0.0 | 37.7778 | `[30, 46]` | 0 | 0 | 0 |
| `2026_snapshot_only` | `snapshot_inclusive` | `verified_g4_scope` | 0.5 | 27.5085 | `[19, 36]` | 0 | 0 | 0 |
| `2026_snapshot_only` | `snapshot_inclusive` | `verified_g4_scope` | 1.0 | 19.6196 | `[12, 27]` | 0 | 0 | 0 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.0 | 58.2806 | `[49, 68]` | 1.16379e-15 | 9.95352e-33 | 0 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.5 | 43.2810 | `[33, 54]` | 6.32377e-24 | 5.02875e-43 | 0 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 1.0 | 31.2127 | `[22, 41]` | 7.81339e-35 | 7.90746e-57 | 0 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 0.0 | 67.7947 | `[58, 78]` | 2.511e-09 | 8.64017e-22 | 1.32626e-55 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 0.5 | 49.9893 | `[39, 61]` | 2.7172e-17 | 2.78735e-32 | 5.54783e-69 |
| `2025_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 1.0 | 35.5891 | `[26, 46]` | 4.46988e-28 | 2.83011e-46 | 2.08119e-87 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.0 | 79.3221 | `[68, 91]` | 0.000472566 | 4.12141e-11 | 6.76548e-30 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.5 | 59.6753 | `[48, 72]` | 5.66327e-10 | 7.34376e-20 | 4.40675e-42 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 1.0 | 43.6093 | `[32, 55]` | 1.4291e-18 | 1.39777e-31 | 3.39219e-58 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 0.0 | 91.4634 | `[79, 104]` | 0.100572 | 5.82521e-06 | 1.21123e-19 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 0.5 | 68.1648 | `[55, 81]` | 2.18757e-06 | 5.31295e-14 | 6.82002e-32 |
| `2024_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 1.0 | 49.0490 | `[37, 61]` | 1.96307e-14 | 1.73917e-25 | 2.95859e-48 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.0 | 96.3411 | `[84, 109]` | 0.314858 | 0.000292806 | 3.84716e-15 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.5 | 72.4122 | `[59, 86]` | 6.84857e-05 | 3.31534e-11 | 2.58151e-26 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 1.0 | 53.1281 | `[41, 66]` | 1.05383e-11 | 2.98425e-21 | 5.59428e-41 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 0.0 | 112.1542 | `[99, 126]` | 0.96645 | 0.145851 | 7.38796e-08 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 0.5 | 83.4463 | `[69, 98]` | 0.0153525 | 9.02774e-07 | 3.39711e-18 |
| `2023_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 1.0 | 60.2276 | `[47, 74]` | 2.67518e-08 | 4.62794e-16 | 1.30319e-32 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.0 | 109.7874 | `[96, 124]` | 0.926191 | 0.0876634 | 2.9619e-08 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.5 | 83.1322 | `[69, 98]` | 0.0149354 | 1.07583e-06 | 9.77043e-18 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 1.0 | 61.7614 | `[48, 76]` | 1.31116e-07 | 6.59413e-15 | 1.55906e-30 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 0.0 | 130.6529 | `[116, 146]` | 0.999985 | 0.928624 | 0.00727968 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 0.5 | 98.2452 | `[83, 114]` | 0.434948 | 0.00445174 | 3.06883e-10 |
| `2022_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 1.0 | 72.0907 | `[58, 87]` | 0.000194448 | 1.00317e-09 | 6.78987e-22 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.0 | 123.2852 | `[109, 138]` | 0.999355 | 0.690745 | 0.000307513 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 0.5 | 92.9681 | `[78, 109]` | 0.202316 | 0.000474063 | 2.50111e-12 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `strict_current_g4_scope` | 1.0 | 68.8451 | `[55, 83]` | 2.96248e-05 | 4.45958e-11 | 4.15571e-24 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 0.0 | 147.2718 | `[132, 163]` | 1 | 0.999766 | 0.389697 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 0.5 | 110.2594 | `[94, 127]` | 0.898679 | 0.138039 | 3.12873e-06 |
| `2021_2026_snapshot` | `snapshot_inclusive` | `verified_g4_scope` | 1.0 | 80.5317 | `[65, 96]` | 0.00920976 | 1.14083e-06 | 1.90237e-16 |

## 5. Per-year leakage funnel (novel entries)
| year | scope (reference) | prefilter | pre-ligand | post-ligand | Span B novel | Span A novel | Local novel |
|---|---|---:|---:|---:|---:|---:|---:|
| 2026 | `strict_current_g4_scope` | 1701 | 1622 | 1377 | 250 | 199 | 70 |
| 2026 | `verified_g4_scope` | 1701 | 1660 | 1409 | 310 | 257 | 100 |
| 2026 | `strict_current_g4_scope_plus_existing772_priority313` | 1701 | 1103 | 856 | 78 | 59 | 9 |
| 2026 | `verified_g4_scope_plus_existing772_priority313` | 1701 | 1125 | 872 | 88 | 74 | 10 |
| 2025 | `strict_current_g4_scope` | 1465 | 1371 | 1139 | 291 | 207 | 135 |
| 2025 | `verified_g4_scope` | 1465 | 1439 | 1174 | 309 | 273 | 155 |
| 2025 | `strict_current_g4_scope_plus_existing772_priority313` | 1465 | 873 | 634 | 91 | 66 | 32 |
| 2025 | `verified_g4_scope_plus_existing772_priority313` | 1465 | 910 | 649 | 98 | 84 | 34 |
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

## 6. Per-year standalone & marginal novel cluster contribution
Standalone = clustering only that true release year's novel entries. Snapshot marginal = cluster-count delta when adding that year to all later years in the snapshot-inclusive line (2026 alone -> +2025 -> ... -> +2021); calendar marginal = same delta along the calendar-bounded 2025-only -> 2021-2025 line (2026 has no calendar value).

| year | scope (reference) | rule | standalone entries | standalone clusters | snapshot marginal clusters | calendar marginal clusters |
|---|---|---|---:|---:|---:|---:|
| 2026 | `strict_current_g4_scope` | `span_b` | 250 | 74 | 74 | None |
| 2026 | `strict_current_g4_scope` | `span_a` | 199 | 60 | 60 | None |
| 2026 | `strict_current_g4_scope` | `local_strict` | 70 | 19 | 19 | None |
| 2026 | `verified_g4_scope` | `span_b` | 310 | 86 | 86 | None |
| 2026 | `verified_g4_scope` | `span_a` | 257 | 73 | 73 | None |
| 2026 | `verified_g4_scope` | `local_strict` | 100 | 27 | 27 | None |
| 2025 | `strict_current_g4_scope` | `span_b` | 291 | 87 | 67 | 87 |
| 2025 | `strict_current_g4_scope` | `span_a` | 207 | 66 | 50 | 66 |
| 2025 | `strict_current_g4_scope` | `local_strict` | 135 | 22 | 17 | 22 |
| 2025 | `verified_g4_scope` | `span_b` | 309 | 93 | 70 | 93 |
| 2025 | `verified_g4_scope` | `span_a` | 273 | 77 | 56 | 77 |
| 2025 | `verified_g4_scope` | `local_strict` | 155 | 31 | 24 | 31 |
| 2024 | `strict_current_g4_scope` | `span_b` | 192 | 71 | 56 | 57 |
| 2024 | `strict_current_g4_scope` | `span_a` | 134 | 56 | 46 | 46 |
| 2024 | `strict_current_g4_scope` | `local_strict` | 49 | 25 | 21 | 21 |
| 2024 | `verified_g4_scope` | `span_b` | 212 | 77 | 59 | 62 |
| 2024 | `verified_g4_scope` | `span_a` | 183 | 68 | 54 | 55 |
| 2024 | `verified_g4_scope` | `local_strict` | 61 | 33 | 27 | 29 |
| 2023 | `strict_current_g4_scope` | `span_b` | 140 | 63 | 43 | 44 |
| 2023 | `strict_current_g4_scope` | `span_a` | 104 | 50 | 38 | 39 |
| 2023 | `strict_current_g4_scope` | `local_strict` | 37 | 9 | 7 | 7 |
| 2023 | `verified_g4_scope` | `span_b` | 163 | 71 | 49 | 51 |
| 2023 | `verified_g4_scope` | `span_a` | 133 | 58 | 44 | 46 |
| 2023 | `verified_g4_scope` | `local_strict` | 47 | 15 | 12 | 12 |
| 2022 | `strict_current_g4_scope` | `span_b` | 103 | 55 | 39 | 41 |
| 2022 | `strict_current_g4_scope` | `span_a` | 81 | 42 | 31 | 33 |
| 2022 | `strict_current_g4_scope` | `local_strict` | 34 | 13 | 9 | 11 |
| 2022 | `verified_g4_scope` | `span_b` | 128 | 73 | 52 | 56 |
| 2022 | `verified_g4_scope` | `span_a` | 104 | 58 | 42 | 45 |
| 2022 | `verified_g4_scope` | `local_strict` | 48 | 17 | 12 | 14 |
| 2021 | `strict_current_g4_scope` | `span_b` | 103 | 48 | 32 | 33 |
| 2021 | `strict_current_g4_scope` | `span_a` | 77 | 36 | 24 | 25 |
| 2021 | `strict_current_g4_scope` | `local_strict` | 8 | 6 | 4 | 4 |
| 2021 | `verified_g4_scope` | `span_b` | 127 | 64 | 37 | 37 |
| 2021 | `verified_g4_scope` | `span_a` | 106 | 54 | 30 | 30 |
| 2021 | `verified_g4_scope` | `local_strict` | 46 | 15 | 9 | 10 |

## 7. Unaudited 327 / 366 2025-labeled baseline quantification
- audited baseline union `772 ∪ 313 ∪ 39 reps` = `1124` PDBs; frozen '2025'-labeled unaudited 327 entries = `327` (true release-year split: `{'2025': 128, '2026': 199}`)
- frozen '2025' prefilter-366 true release-year split: `{'2025': 145, '2026': 221}`; all prefilter entries: `{'2025': 1465, '2026': 1701}`
- `span_b` / `strict_current_g4_scope`: components touching 327 = `114`, with baseline = `82`, without baseline = `32`, novel beyond baseline + prior reference = `0`, surviving 327 entries = `34`
- `span_b` / `verified_g4_scope`: components touching 327 = `114`, with baseline = `82`, without baseline = `32`, novel beyond baseline + prior reference = `1`, surviving 327 entries = `54`
- `span_a` / `strict_current_g4_scope`: components touching 327 = `103`, with baseline = `74`, without baseline = `29`, novel beyond baseline + prior reference = `0`, surviving 327 entries = `23`
- `span_a` / `verified_g4_scope`: components touching 327 = `103`, with baseline = `74`, without baseline = `29`, novel beyond baseline + prior reference = `0`, surviving 327 entries = `36`
- `local_strict` / `strict_current_g4_scope`: components touching 327 = `17`, with baseline = `13`, without baseline = `4`, novel beyond baseline + prior reference = `0`, surviving 327 entries = `6`
- `local_strict` / `verified_g4_scope`: components touching 327 = `17`, with baseline = `13`, without baseline = `4`, novel beyond baseline + prior reference = `0`, surviving 327 entries = `16`

## 8. Audited Protocol v1 baseline + attrition model
- strict_current_g4_scope audited baseline: Span-B max `66` clusters (union `68`), local union `52`
- verified_g4_scope sensitivity baseline: Span-B max `72` clusters (union `74`), local union `55`
- strict_current_g4_scope Span-B conservative: p_struct=0.25641, p_pb|struct=0.922342, p_residual_clean|metadata=0.802885 -> p_entry=0.189881
- strict_current_g4_scope Span-B empirical_median: p_struct=0.298929, p_pb|struct=0.922342, p_residual_clean|metadata=0.802885 -> p_entry=0.221367
- strict_current_g4_scope Span-B optimistic: p_struct=0.298929, p_pb|struct=1.0, p_residual_clean|metadata=0.827434 -> p_entry=0.247344
- verified_g4_scope Span-B conservative: p_struct=0.25641, p_pb|struct=0.922342, p_residual_clean|metadata=0.827434 -> p_entry=0.195686
- verified_g4_scope Span-B empirical_median: p_struct=0.298929, p_pb|struct=0.922342, p_residual_clean|metadata=0.827434 -> p_entry=0.228135
- verified_g4_scope Span-B optimistic: p_struct=0.298929, p_pb|struct=1.0, p_residual_clean|metadata=0.827434 -> p_entry=0.247344

## 9. Recommendation
- verdict: `PROTOCOL_V2_NO_WINDOW_THROUGH_2021_HAS_RHO0_EXPECTED_EK_GE_150_SPAN_B_STRICT; 150_IS_NOT_MATHEMATICALLY_RULED_OUT; 2021_SNAPSHOT_WINDOW_CLEARS_120_EXPECTED_YIELD_MARGIN_MEDIAN_ONLY`
- selected cutoff: `2021-01-01T00:00:00Z`
- selected window: `2021_2026_snapshot`
- selected cutoff for >=150 (rho=0 expectation): `None`
- minimum cutoff for >=100 with >20% margin (>=120, rho=0 expectation): empirical-median `2021-01-01T00:00:00Z`, conservative `None`, optimistic `2021-01-01T00:00:00Z`
- criterion: `no evaluated window through 2021 reaches rho=0 expected realized clusters >=150 under strict_current_g4_scope Span-B; earliest >=120 expected-yield margin window reported separately; exact tails and rho sensitivity reported for all windows`
- reliability note: No evaluated window through 2021 has rho=0 expected realized clusters >=150 under strict_current_g4_scope Span-B in any scenario, but that expectation-only shortfall does not mathematically rule out K >= 150 because the count distribution has nonzero right tail. Earliest cutoff/window clearing the >=100 hard minimum with >20% margin (E[K]>=120) in the empirical-median scenario is 2021-01-01T00:00:00Z (2021_2026_snapshot); it still misses E[K]>=150 and misses E[K]>=120 in the conservative scenario. E[K] < 150 is an expectation-only shortfall and does NOT mathematically rule out K >= 150; exact tail probabilities and 95% prediction intervals are reported instead. Even the >=100 hard minimum is NOT guaranteed under moderate-to-high intra-cluster correlation (rho >= 0.50) for 2021-2025 calendar or 2021-2026 snapshot: 2021_2025_calendar strict Span-B empirical-median E[K]=99.956, PI95=[87, 114], P>=100/120/150=0.52353/0.002729/2.3489e-12 at rho=0.0; E[K]=76.584, P>=100/120/150=0.00089966/4.5683e-09/3.9126e-22 at rho=0.50; E[K]=57.998, P>=100/120/150=3.3529e-09/2.0876e-17/1.1598e-34 at rho=1.0; 2021_2026_snapshot strict Span-B empirical-median E[K]=123.285, PI95=[109, 138], P>=100/120/150=0.99936/0.69075/0.00030751 at rho=0.0; E[K]=92.968, P>=100/120/150=0.20232/0.00047406/2.5011e-12 at rho=0.50; E[K]=68.845, P>=100/120/150=2.9625e-05/4.4596e-11/4.1557e-24 at rho=1.0.

## 10. Limitations / unknowns
- PROPOSED_V2_FEASIBILITY_ONLY: metadata + sequence + ligand-prefilter audit only; zero mmCIF downloads, zero PoseBusters/structural re-audit of new entries, zero docking/training/inference/RMSD, locked_v1 absent, vault unsealed, all five claim flags false, G4/G6 BLOCKED, stage2_training_authorized false.
- Projected realized cluster expectations use cluster-level 1-(1-p_entry)^k at rho=0 (within-cluster independence) with empirical Stage-1.1/1.3/1.4 structural, PoseBusters 0.3.1, and residual site/LIT attrition. Exact Poisson-Binomial tails and a Beta-Binomial intra-cluster correlation sensitivity grid rho in {0.0,0.25,0.50,0.75,1.0} are reported for every cumulative window and scenario; under moderate-to-high correlation (rho>=0.50) even the >=100 hard minimum is not guaranteed for 2021-2025 calendar or 2021-2026 snapshot. E[K]<150 does not mathematically rule out K>=150; exact tail probabilities are reported instead.
- 2026 is a partial-year snapshot frozen at the observed maximum initial_release_date across the local 2021-2026 caches; snapshot-inclusive *_snapshot windows cover the frozen cache through that date and are not complete calendar-year 2026 coverage. The frozen >=2025-01-01 cache actually spans true 2025 (7151 raw / 1465 prefilter) and 2026 (6995 raw / 1701 prefilter); all calendar-bounded windows exclude 2026.
- Binding-site 3D verification remains PARTIAL_3D_SITE_UNVERIFIED for the frozen prior/G4 reference fallback; only sequence-level site default survival is calibrated empirically and used in projections; no certified 3D-binding-site zero-leakage claim is made.
- 2025/2024 frozen caches are consumed read-only and hash-verified; 2023/2022 (and the 2021-01-01 requirement-4 fallback extension) RCSB Search+GraphQL metadata are reused from provenance-bound local caches (binding query SHA-256, field spec SHA-256, schema v2_provenance_bound) with zero new network calls and exact frozen prefilter.
