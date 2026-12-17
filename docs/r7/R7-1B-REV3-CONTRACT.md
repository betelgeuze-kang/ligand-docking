> **SUPERSEDED by R7-1B-REV4-CONTRACT.md (order-invariant uniqueness + runner binding).**
>
# R7-1B REV3 — correspondence contract (fail-closed uniqueness)

Status: **implementation submitted, real evaluation re-run on HOLD**
Supersedes: `R7-1B-REV2-CONTRACT.md` (kept for history).

Contracts:

| artefact | id |
| --- | --- |
| correspondence | `r7-1b3-correspondence/1.0.0` |
| selection rules | `r7-1b3-selection-rules/1.2.0` |

## What REV3 fixes

### P0-1 — pose and reference element groups are separate

REV2 built both groups from one `elements` argument, so `ref_elements` only
participated in a length check. REV3 now:

- builds pose groups and reference groups independently;
- rejects per-element count mismatches (`INVALID_MAPPING`);
- applies the same rules to every enumeration path (no separate "exhaustive"
  shortcut that skips validation);
- validates every generated mapping (`validate_mapping`): bijective, in range,
  and element-identical atom pairs.

Tests: atom-order permutation is resolved through the contract
(`test_atom_order_permutation_is_resolved_through_the_contract`), the same atom
count with a different composition is `INVALID_MAPPING`
(`test_same_atom_count_different_elements_is_invalid`,
`test_element_composition_mismatch_is_invalid`), and malformed mappings are
rejected (`test_mapping_validation_rejects_wrong_pairs`).

### P0-2 — uniqueness is a status, not an assumption

REV2 returned `UNIQUE_MAPPING` from a bounded single-swap search. REV3:

- colours atoms with Weisfeiler-Lehman refinement (12 passes) over the element
  labels **and the bond graph**, so chemically allowed symmetric correspondences
  are represented;
- enumerates assignments only within colour classes;
- filters every candidate through a bond-graph automorphism check, so a mapping
  that breaks the connectivity is never considered chemically allowed;
- enumerates lazily with a budget (`DEFAULT_MAX_CANDIDATES = 20_000`), so a
  large symmetry class cannot allocate huge permutation lists;
- returns `UNIQUE_MAPPING` only when the enumeration is complete *and* the gap
  to the second-best aligned RMSD is at least 0.25 Å;
- returns `AMBIGUOUS_MAPPING` as soon as two candidates are within that gap;
- returns `UNIQUENESS_UNVERIFIED` whenever the budget stopped the enumeration
  before completeness (the old fallback path).

The 8-atom exhaustive shortcut is gone. Real ligands (16–29 heavy atoms) are
handled by the same contract; the exhaustive flag is only informational.

### P0-3 — one vocabulary, fail-closed eligibility

The compute module exports the only status strings
(`UNIQUE_MAPPING`, `AMBIGUOUS_MAPPING`, `UNIQUENESS_UNVERIFIED`,
`INVALID_MAPPING`). The rules module imports them and:

- `UNIQUE_MAPPING` → `PRIMARY` (only);
- `AMBIGUOUS_MAPPING` → `SENSITIVITY_MAPPING_AMBIGUOUS`;
- `UNIQUENESS_UNVERIFIED` → `UNIQUENESS_UNVERIFIED` (not primary);
- `INVALID_MAPPING` → `EXCLUDED_INVALID_MAPPING`;
- a REV3-contract row with a missing or unknown status →
  `EXCLUDED_MISSING_CORRESPONDENCE_STATUS`;
- older contracts (including `r7-1b2-correspondence/1.0.0`) → `LEGACY_DIAGNOSTIC`.

The compute→eligibility integration test feeds the actual return value of
`evaluate_correspondence` into `decide`, so the two modules cannot drift.

## Real-size verification (16–29 heavy atoms, synthetic)

`tools/r7/verify_rev3_contract.py` → `r7-evidence/r7-1b-rev3/verification.{json,md}`:

| case | atoms | correspondence | exhaustive | examined | gap (Å) | eligibility |
| --- | ---: | --- | --- | ---: | ---: | --- |
| carboxylate_16_sym | 16 | AMBIGUOUS_MAPPING | True | 2 | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| carboxylate_16_asym | 16 | UNIQUE_MAPPING | True | 2 | 0.7128 | PRIMARY |
| carboxylate_29_sym | 29 | AMBIGUOUS_MAPPING | True | 2 | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| carboxylate_29_asym | 29 | UNIQUE_MAPPING | True | 2 | 0.5344 | PRIMARY |
| chain_18 | 18 | AMBIGUOUS_MAPPING | True | 2 | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| chain_24 | 24 | AMBIGUOUS_MAPPING | True | 2 | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| chain_18_budget_1 | 18 | UNIQUENESS_UNVERIFIED | False | 1 | – | UNIQUENESS_UNVERIFIED |
| composition_mismatch_24 | 24 | INVALID_MAPPING | False | 0 | – | EXCLUDED_INVALID_MAPPING |

The symmetric chains are ambiguous under *aligned* RMSD because the reversed
chain superimposes (gap 0); that is exactly the class of ambiguity REV2 would
have silently accepted.

## 4ivc policy (unchanged until a separate contract)

- all 73 legacy rows are preserved;
- the 71 numbered candidates stay `COPY_EQUIVALENCE_UNVERIFIED`; they are never
  promoted automatically and no chain is chosen;
- `copy_status` values `COPY_EQUIVALENCE_UNVERIFIED` and the legacy `EQUIVALENT`
  both map to `COPY_EQUIVALENCE_UNVERIFIED` (a copy assumption cannot create a
  primary row);
- copy equivalence itself is deferred to a separate contract.

## Evidence

| path | content |
| --- | --- |
| `r7-evidence/r7-1b-rev3/verification.json` | synthetic contract results + eligibility |
| `r7-evidence/r7-1b-rev3/verification.md` | table above |
| `r7-evidence/r7-1b-rev3/eligibility.rows.tsv` | REV3 rules over the stored rows: 289 `LEGACY_DIAGNOSTIC`, 71 `COPY_EQUIVALENCE_UNVERIFIED`, 10 alias excluded |
| `r7-evidence/r7-1b-rev3/summary.json` | counts: 370 rows, primary 0, legacy 289, copy 71, alias 10 |
| `r7-evidence/r7-1b-rev3/legacy-audit.json` | unchanged legacy duplicate/pocket/4ivc facts |
| `r7-evidence/r7-1b-rev3/tests.log` | 32 passed |
| `r7-evidence/r7-1b-rev2/` | untouched previous evidence |

Test files:

- `tests/unit/test_r7_1b3_correspondence_contract.py` (16 tests: vocabulary,
  16/18/24/29-atom cases, budget, composition, renumbering, mapping validation,
  compute→eligibility integration);
- `tests/unit/test_r7_1b_selection_rules.py` (17 tests, updated to REV3:
  fail-closed statuses, copy policy, legacy diagnostics, legacy audit).

## Not run (HOLD)

- real CASF pickles are not re-deserialised or re-scored;
- no docking, scoring, minimisation or evaluator calls;
- production dispatch remains disabled;
- no commit, merge or push.

R7-1C (scoring feasibility) remains HOLD pending the real-input re-run decision.
