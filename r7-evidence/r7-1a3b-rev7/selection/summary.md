# R7-1B REV7 eligibility summary (mode: real)

- contract: `r7-1b7-selection-rules/1.0.0`
- mode: `real`
- approved pins: `APPROVED_FRAME_PINS` (applied: True)
- source rows: `run-r7-1a3b-rev7-001.rows.tsv` SHA `0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a`
- total rows: 370
- primary: 135
- sensitivity (mapping ambiguous): 126
- legacy diagnostic: 0
- denominator ok: True (accounted 370 / 370)

## Exclusions

| reason | rows |
| --- | ---: |
| `EXCLUDED_REFERENCE_ALIAS` | 10 |

## Flags

| flag | rows |
| --- | ---: |
| `FRAME_OFFSET_DIAGNOSTIC` | 249 |
| `MARGINAL_MAPPING_GAP` | 126 |
| `UNIQUENESS_EVIDENCE_INVALID` | 28 |

## Denominator / runner result check

| item | value |
| --- | --- |
| denominator ok | True |
| unaccounted rows | 0 |
| runner record provided | True |
| runner record ok | True |

## Legacy audit

| item | value |
| --- | --- |
| `4ivc_alias_exact_zero` | 0 |
| `4ivc_alias_rows` | 2 |
| `4ivc_numbered_exact_zero` | 0 |
| `4ivc_numbered_frame_rmsd_max` | None |
| `4ivc_numbered_frame_rmsd_min` | None |
| `4ivc_numbered_rows` | 71 |
| `alias_exact_zero` | 0 |
| `alias_rows` | 10 |
| `contract` | r7-1b3-legacy-audit/1.0.0 |
| `known_duplicate_pair_in_legacy_primary` | ['3uo4_822', '3uo4_950'] |
| `legacy_primary_duplicate_rows` | 2 |
| `legacy_primary_partial_subset` | 0 |
| `legacy_primary_rows` | 221 |
| `legacy_primary_subset_verified` | 221 |
| `legacy_primary_unique_mapping_sha` | 219 |
| `source_rows_sha256` | 0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a |
