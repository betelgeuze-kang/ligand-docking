# R7-1B REV6 contract verification

- verification contract: `r7-1b6-verification/1.0.0`
- correspondence contract: `r7-1b6-correspondence/1.0.0`
- frame-evidence contract: `r7-1b6-frame-evidence/1.0.0`
- selection contract: `r7-1b6-selection-rules/1.0.0`
- runner contract: `r7-1b6-run/3.0.0`
- frozen manifest SHA256: `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c`
- inputs: synthetic in-memory fixtures only; no CASF input loaded, no scorer called

**Verdict: VERIFIED** - 43/43 synthetic cases pass.

| case | expected | observed | primary | passed |
| --- | --- | --- | --- | --- |
| `synthetic-carboxylate-16-symmetric` | SENSITIVITY_MAPPING_AMBIGUOUS | SENSITIVITY_MAPPING_AMBIGUOUS | False | True |
| `synthetic-carboxylate-16-asymmetric` | PRIMARY | PRIMARY | True | True |
| `synthetic-carboxylate-29-symmetric` | SENSITIVITY_MAPPING_AMBIGUOUS | SENSITIVITY_MAPPING_AMBIGUOUS | False | True |
| `synthetic-carboxylate-29-asymmetric` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `atom_order_permutation` | PRIMARY | PRIMARY | - | True |
| `rigid_translation_rotation` | PRIMARY | PRIMARY | - | True |
| `budget_exhaustion` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | - | True |
| `element_only_perfection` | SENSITIVITY_ELEMENT_ONLY | SENSITIVITY_ELEMENT_ONLY | - | True |
| `frame_evidence_valid` | PRIMARY | PRIMARY | True | True |
| `frame_evidence_missing` | EXCLUDED_REFERENCE_FRAME_EVIDENCE | EXCLUDED_REFERENCE_FRAME_EVIDENCE | False | True |
| `frame_evidence_blank` | EXCLUDED_REFERENCE_FRAME_EVIDENCE | EXCLUDED_REFERENCE_FRAME_EVIDENCE | False | True |
| `frame_evidence_contradictory_kind_source` | EXCLUDED_REFERENCE_FRAME_EVIDENCE | EXCLUDED_REFERENCE_FRAME_EVIDENCE | False | True |
| `frame_evidence_tampered_digest` | EXCLUDED_REFERENCE_FRAME_EVIDENCE | EXCLUDED_REFERENCE_FRAME_EVIDENCE | False | True |
| `frame_evidence_assumed_status` | EXCLUDED_REFERENCE_FRAME_EVIDENCE | EXCLUDED_REFERENCE_FRAME_EVIDENCE | False | True |
| `frame_evidence_frozen_without_provenance` | EXCLUDED_REFERENCE_FRAME_EVIDENCE | EXCLUDED_REFERENCE_FRAME_EVIDENCE | False | True |
| `exhaustive_empty` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `exhaustive_false` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `exhaustive_uppercase_true` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `exhaustive_yes` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `exhaustive_trailing_space` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `exhaustive_missing` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `visited_not_numeric` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `total_not_numeric` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `visited_negative` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `visited_decimal` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `visited_zero` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `visited_below_total_small` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `visited_above_total` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `best_not_numeric` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `gap_negative` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `enumeration_control_unique` | PRIMARY | PRIMARY | True | True |
| `visited_below_total_2_of_12` | UNIQUENESS_UNVERIFIED | UNIQUENESS_UNVERIFIED | False | True |
| `pocket_status_verified` | PRIMARY | PRIMARY | True | True |
| `pocket_status_partial_subset` | EXCLUDED_POCKET_EVIDENCE | EXCLUDED_POCKET_EVIDENCE | False | True |
| `pocket_status_not_subset` | EXCLUDED_POCKET_EVIDENCE | EXCLUDED_POCKET_EVIDENCE | False | True |
| `pocket_status_blank` | EXCLUDED_POCKET_EVIDENCE | EXCLUDED_POCKET_EVIDENCE | False | True |
| `pocket_status_unknown` | EXCLUDED_POCKET_EVIDENCE | EXCLUDED_POCKET_EVIDENCE | False | True |
| `pocket_status_corrupt_case` | EXCLUDED_POCKET_EVIDENCE | EXCLUDED_POCKET_EVIDENCE | False | True |
| `pocket_status_missing` | EXCLUDED_POCKET_EVIDENCE | EXCLUDED_POCKET_EVIDENCE | False | True |

## Frame provenance mismatch checks

| case | expected | observed | passed |
| --- | --- | --- | --- |
| `frozen_provenance_matches` | SHARED_COMPLEX_FRAME | SHARED_COMPLEX_FRAME | True |
| `frozen_provenance_complex_mismatch` | FRAME_EVIDENCE_MISMATCH | FRAME_EVIDENCE_MISMATCH | True |
| `frozen_provenance_freeze_mismatch` | FRAME_EVIDENCE_MISMATCH | FRAME_EVIDENCE_MISMATCH | True |

## Runner TSV round-trip

- row columns: 34 (frame columns present: True)
- writer header carries frame columns: True
- without evidence: `FRAME_EVIDENCE_MISSING` -> EXCLUDED_REFERENCE_FRAME_EVIDENCE (primary=False)
- with evidence: `SHARED_COMPLEX_FRAME` -> PRIMARY (primary=True)

## Reproduction

```bash
python3 tools/r7/verify_rev6_contract.py --out-dir r7-evidence/r7-1b6
```
