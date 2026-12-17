# R7-1B REV4 — order-invariant uniqueness, real runner binding, graph scope

Status: **static implementation submitted; real re-deserialisation on HOLD**
Supersedes: `R7-1B-REV3-CONTRACT.md` (kept for history).

| artefact | id |
| --- | --- |
| correspondence | `r7-1b4-correspondence/1.0.0` |
| selection rules | `r7-1b4-selection-rules/1.3.0` |
| reference connectivity | `r7-1b4-pdb-connectivity/1.0.0` |
| runner | `r7-1b4-run/2.0.0` |

## REV4 corrections

### P0-1 — no early ambiguity exit

REV3 stopped the enumeration at the first near-tie. With visit order
`1.00, 1.05, 0.10` that returned AMBIGUOUS although the complete enumeration has
best 0.10 and gap 0.90. REV4 enumerates every candidate within the budget and
decides on the multiset of aligned RMSDs via `summarize_samples()`:

- `exhaustive = visited == total`;
- `UNIQUENESS_UNVERIFIED` when the budget stopped the enumeration;
- `INVALID_MAPPING` when nothing valid was produced by a complete enumeration;
- otherwise best/second, gap ≥ 0.25 Å → `UNIQUE_MAPPING`, else `AMBIGUOUS_MAPPING`.

Tests: four visit orders of `[1.00, 1.05, 0.10]` all yield
`UNIQUE_MAPPING` with gap 0.90; permutations of `[0.50, 0.60]` all yield
`AMBIGUOUS_MAPPING`; `visited < total` yields `UNVERIFIED` even with samples; a C6
ring vs two C3 rings (same WL colours, no graph isomorphism) yields
`INVALID_MAPPING` after a complete enumeration.

### P0-2 — the real runner now uses the REV4 contract

`tools/r7/run_coordinate_correspondence.py` no longer calls the legacy
`assign_and_score()`:

- pose bonds come from the inspector (`mol.GetBonds()` index pairs, heavy-only,
  renumbered into the heavy-atom space);
- reference bonds come from `CONECT` records via
  `ligand_reference_connectivity.parse_conect_bonds()` (file order, hydrogens
  dropped, duplicates removed);
- both bond graphs are handed to `evaluate_correspondence()`, and the row now
  carries `correspondence_status` and `graph_scope`;
- if either graph is absent the element-only path is used, which can never
  become PRIMARY.

`tests/unit/test_r7_1b4_runner_contract.py` binds the synthetic inspector payload
through `evaluate_row()`: graph-mode row → `UNIQUE_MAPPING` /
`ELEMENT_CONNECTIVITY_PRESERVING`; no reference bonds → `ELEMENT_ONLY_MAPPING` /
`ELEMENTS_ONLY`; non-isomorphic ligand → `FAILED` with no valid mapping.

### P1 — chemical scope is named honestly

`graph_scope` is `ELEMENT_CONNECTIVITY_PRESERVING` only when both graphs exist.
Bond orders, aromaticity and stereo are **not** verified; element-only inputs
return `ELEMENT_ONLY_MAPPING` and map to `SENSITIVITY_ELEMENT_ONLY`
(never PRIMARY).

## Verification (synthetic, 16–29 heavy atoms)

`tools/r7/verify_rev4_contract.py` → `r7-evidence/r7-1b-rev4/verification.{json,md}`:

| case | atoms | status | scope | exhaustive | gap (Å) | eligibility |
| --- | ---: | --- | --- | --- | ---: | --- |
| carboxylate_16_sym | 16 | AMBIGUOUS | connectivity | True | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| carboxylate_16_asym | 16 | UNIQUE | connectivity | True | 0.7128 | PRIMARY |
| carboxylate_29_sym | 29 | AMBIGUOUS | connectivity | True | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| carboxylate_29_asym | 29 | UNIQUE | connectivity | True | 0.5344 | PRIMARY |
| chain_18 / chain_24 | 18/24 | AMBIGUOUS | connectivity | True | 0.0000 | SENSITIVITY_MAPPING_AMBIGUOUS |
| chain_18_budget_1 | 18 | UNVERIFIED | connectivity | False | – | UNIQUENESS_UNVERIFIED |
| chain_18_element_only | 18 | ELEMENT_ONLY | elements | False | – | SENSITIVITY_ELEMENT_ONLY |
| composition_mismatch_24 | 24 | INVALID | elements | False | – | EXCLUDED_INVALID_MAPPING |

Visit-order invariance: four orders → one status, one gap, one best.
Reference permutation: direct and permuted 29-atom ligand give the same status
and gap.

## Legacy evidence

The stored 370 rows are re-scored by the REV4 rules without re-deserialisation:
`r7-evidence/r7-1b-rev4/{eligibility.rows.tsv,summary.json,summary.md,legacy-audit.json}`
→ primary 0, legacy 289, copy 71, alias 10. `r7-evidence/r7-1b-rev2/` and
`r7-evidence/r7-1b-rev3/` stay untouched.

## Regression

R7 union: 70 passed (a3a audit, a3b correspondence/summary, 1b2 metrics, 1b3
contract, 1b4 runner, selection rules) — `r7-evidence/r7-1b-rev4/tests.log`.

## Not run (HOLD)

No real CASF re-deserialisation, no coordinate recomputation, no scoring,
docking, minimisation or evaluator calls; production dispatch stays disabled;
no commit/merge/push.
