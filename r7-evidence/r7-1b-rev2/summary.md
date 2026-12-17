# R7-1B REV2 eligibility summary

- contract: `r7-1b2-selection-rules/1.1.0`
- source rows: `run-r7-1a3b-frame-001.rows.tsv` SHA `b977018eb78bf0cb3e954e122b07acd028f380c72406120c6be41d5a071510d5`
- total rows: 370
- PRIMARY: 0
- sensitivity (mapping ambiguous): 0
- LEGACY_DIAGNOSTIC: 289

## Exclusions

| reason | rows |
| --- | ---: |
| `EXCLUDED_LIGAND_IDENTITY_AMBIGUOUS` | 71 |
| `EXCLUDED_REFERENCE_ALIAS` | 10 |

## Flags

| flag | rows |
| --- | ---: |

## Legacy audit

| item | value |
| --- | --- |
| `4ivc_alias_exact_zero` | 2 |
| `4ivc_alias_rows` | 2 |
| `4ivc_numbered_exact_zero` | 0 |
| `4ivc_numbered_frame_rmsd_max` | 1.7057 |
| `4ivc_numbered_frame_rmsd_min` | 0.0442 |
| `4ivc_numbered_rows` | 71 |
| `alias_exact_zero` | 10 |
| `alias_rows` | 10 |
| `contract` | r7-1b2-legacy-audit/1.0.0 |
| `known_duplicate_pair_in_legacy_primary` | ['3uo4_822', '3uo4_950'] |
| `legacy_primary_duplicate_rows` | 11 |
| `legacy_primary_partial_subset` | 59 |
| `legacy_primary_rows` | 243 |
| `legacy_primary_subset_verified` | 184 |
| `legacy_primary_unique_mapping_sha` | 232 |
| `source_rows_sha256` | b977018eb78bf0cb3e954e122b07acd028f380c72406120c6be41d5a071510d5 |
