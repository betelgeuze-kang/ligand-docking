# R7-1B REV8 — Enumeration Accounting Contract

- status: REV8, static + synthetic only (no CASF input loading, no molecule
  preparation, no docking, no minimisation, no scorer call, no git operation)
- historical REV7 evidence (`r7-evidence/r7-1a3b-rev7/`) is read-only and was
  not rewritten
- R7 is not auto-enabled anywhere in production paths

## 1. Defect fixed (P0 enumeration accounting)

Before REV8, `correspondence.evaluate_correspondence` incremented a single
`visited` counter for **every** candidate assignment visited by the colour-class
recursion, including assignments rejected by the bond graph. The accepted rows,
however, stored `visited` from `candidates_examined = len(views)`, i.e. only the
**graph-valid** correspondences, while `summarize_samples(..., visited=visited,
...)` derived `exhaustive` from the enumeration visits. A row could therefore
show `visited < total` together with `exhaustive = true`.

In the stored REV7 evidence (`r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv`,
370 rows) this appears in 231 rows, all with `exhaustive = true`:

| target | rows | stored `visited/total` | eligibility as stored |
| --- | --- | --- | --- |
| 3uo4 | 78 numbered | 8/32 | `SENSITIVITY_MAPPING_AMBIGUOUS` |
| 4ivc | 71 numbered | 2/4 | `COPY_EQUIVALENCE_UNVERIFIED` |
| 2xb8 | 48 numbered | 4/8 | `SENSITIVITY_MAPPING_AMBIGUOUS` |
| 2xb8 | 21 numbered | 4/8 | `UNIQUENESS_UNVERIFIED` |
| 3uo4 | 7 numbered | 8/32 | `UNIQUENESS_UNVERIFIED` |
| 2xb8 / 3uo4 / 4ivc | 2 + 2 + 2 aliases | 4/8, 8/32, 2/4 | `EXCLUDED_REFERENCE_ALIAS` |

28 numbered candidates (2xb8: 21, 3uo4: 7) were downgraded to
`UNIQUENESS_UNVERIFIED` solely because the stored `visited` (graph-valid count)
was read as the number of enumeration visits.

## 2. Separate counters

The correspondence contract (`betelgeuze_engine_v2/docking/r7_correspondence_contract.py`,
`COUNTER_CONTRACT = "r7-1b8-enumeration-counters/1.0.0"`, `COUNTER_COLUMNS`)
records six fields explicitly in the result, the row (`CorrespondenceResult.row_status`)
and in the TSV row (the five counter columns are appended after the REV7 35
columns; `exhaustive` was already a column and is now re-validated):

| field | meaning |
| --- | --- |
| `enumeration_total` | candidate assignments admitted by the colour classes (`∏ factorial(class size)`) |
| `enumeration_visited` | assignments actually visited by the recursion **before** the graph gate (graph-valid + graph-rejected; capped by `max_candidates`) |
| `graph_valid_count` | visited assignments that passed `_graph_automorphism` (graph-valid correspondences) |
| `graph_rejected_count` | visited assignments rejected by the bond graph |
| `rmsd_evaluated_count` | aligned-RMSD evaluations actually performed (always `len(samples)`) |
| `exhaustive` | `enumeration_visited == enumeration_total` for a recorded enumeration (`enumeration_total > 0`) |

### Invariants (enforced, not silently computed)

`EnumerationCounters.__post_init__` enforces, raising the typed
`CounterInvariantError` (a `ValueError` subclass):

1. all five counts are bare non-negative integers (`bool` rejected), `exhaustive` is a `bool`;
2. `enumeration_visited == graph_valid_count + graph_rejected_count`;
3. `enumeration_total >= enumeration_visited` (message keeps the REV7
   `visited exceeds total candidate assignments: visited=... total=...` text);
4. `rmsd_evaluated_count <= graph_valid_count`;
5. an empty enumeration (`enumeration_total == 0`, e.g. a rejected request that
   never enumerated) has `enumeration_visited == 0` and `exhaustive == false`;
6. `exhaustive == (enumeration_visited == enumeration_total)`.

`summarize_samples` accepts the five counts as explicit keyword arguments,
validates one `EnumerationCounters` unit and derives `exhaustive` only from
`enumeration_visited == enumeration_total`. `evaluate_correspondence` counts
`visited += 1` before the graph gate, `graph_valid_count = len(views)`,
`graph_rejected_count = visited - graph_valid_count`,
`rmsd_evaluated_count = len(samples)`, then copies the validated counters into
the result.

On the consumer side `r7_selection_rules.decide` parses the row with
`EnumerationCounters.from_row`. A row either carries the whole REV8 counter set
or none of it (partial/blank/non-integer values raise). A counter violation is
never promoted: it yields `UNIQUENESS_UNVERIFIED` with
`FLAG_UNIQUENESS_EVIDENCE_INVALID`. For the `UNIQUE_MAPPING` branch, completeness
is read from `enumeration_visited`/`enumeration_total`; the legacy `visited`
column must equal `graph_valid_count` and the legacy `total` column must equal
`enumeration_total`.

## 3. `candidates_examined` / `candidates_total`

The old names were ambiguous. In REV8:

* `CorrespondenceResult.candidates_examined` and `.candidates_total` are
  read-only **properties** (never stored fields), documented as aliases of
  `graph_valid_count` and `enumeration_total` respectively. Their meaning is
  preserved — nothing silently changes semantics.
* `CorrespondenceResult.row_status()` writes `visited = graph_valid_count`
  (REV7 column meaning preserved), `total = enumeration_total`, and adds the five
  counter columns plus `exhaustive`.
* `summarize_samples` returns `enumeration_total`, `enumeration_visited`,
  `graph_valid_count`, `graph_rejected_count`, `rmsd_evaluated_count` and
  `exhaustive` in its dict.

## 4. Version policy (minimal bump)

| contract | value | decision |
| --- | --- | --- |
| correspondence decision contract | `r7-1b7-correspondence/1.0.0` | unchanged: status vocabulary and decision table unchanged |
| enumeration counter contract | `r7-1b8-enumeration-counters/1.0.0` | new: additive evidence payload; named in the run record and preflight payload as `counter_contract` |
| selection rules contract | `r7-1b7-selection-rules/1.0.0` | unchanged: eligibility table unchanged; only the input validation of `UNIQUE_MAPPING` rows was tightened |
| runner run contract | `r7-1b7-run/3.1.0` | unchanged: row schema grows additively (35 → 40 columns) and `load_rows_tsv` still accepts the REV7 35-column header |
| row `metric_contract` | `r7-1b7-correspondence/1.0.0` | unchanged, so stored REV7 rows are not demoted to `LEGACY_DIAGNOSTIC` |

Changing the correspondence contract id would have turned every stored REV7 row
into `LEGACY_DIAGNOSTIC` and broken the reproducibility pin of
`validate_r7_evidence --reproduce-dir`. The defect was in the accounting payload,
not in the uniqueness statuses; the separate counter contract id makes the
payload change explicit without invalidating the decision contract.

## 5. Migration for stored REV7 rows

* **No rewrite.** The stored REV7 TSV keeps its 35 columns and its recorded
  eligibility. `r7-evidence/r7-1a3b-rev7/` is preserved byte-for-byte.
* **Read path.** `load_rows_tsv` detects the REV7 header (`LEGACY_ROW_COLUMNS`)
  and returns rows without counter columns. `EnumerationCounters.from_row`
  returns `None` for such rows, and `r7_selection_rules.decide` keeps the exact
  REV7 legacy check (`exhaustive == "true"`, `visited == total > 0`). Therefore
  every stored REV7 eligibility outcome is unchanged, including the 231 rows
  listed above and the 28 numbered candidates left at `UNIQUENESS_UNVERIFIED`.
* **Do not infer counters from legacy columns.** The stored columns do not
  identify how many visited assignments were graph-rejected, so
  `enumeration_visited`/`graph_rejected_count` cannot be reconstructed; any
  migration that fills them would guess. A row without counters is treated as
  legacy and is not promotable.
* **Legacy verification limit.** Read-only verification of the stored rows
  (recorded under `legacy_rows` in `r7-evidence/r7-1b8/verification.json`)
  confirms the legacy schema (35 columns, no counter columns) and what the
  legacy fields support: 370 rows, 231 rows with `visited < total` and
  `exhaustive = true`, 28 numbered `UNIQUENESS_UNVERIFIED` rows (2xb8 21,
  3uo4 7), and the 2xb8 `FAILED` decomposition 47 ambiguous + 21 unverified +
  2 alias = 70. The REV8 row-level invariants
  (`enumeration_visited == graph_valid_count + graph_rejected_count`,
  `rmsd_evaluated_count <= graph_valid_count`) can only be checked on rows
  written by a REV8 run; for legacy rows `legacy visited` is
  `graph_valid_count`, `legacy total` is `enumeration_total`, and
  `enumeration_visited`/`graph_rejected_count`/`rmsd_evaluated_count` are
  unknown. Therefore the REV8 contract applies to new runs only; it is not a
  retroactive reinterpretation of the stored REV7 rows.
* **Re-derivation (future, not done here).** Running the REV8 runner on the same
  inputs would write the counters for all rows. On the stored REV7 rows the
  corrected accounting would change only: 3uo4's 7 numbered rows
  (`UNIQUE_MAPPING`, 8/32, complete enumeration → `PRIMARY` if the other
  conditions hold) and 2xb8's 21 numbered `FAILED` rows (complete enumeration but
  `pocket_status = PARTIAL_SUBSET` → `EXCLUDED_POCKET_EVIDENCE`, not `PRIMARY`).
  2xb8's 48 ambiguous rows and 3uo4's 78 ambiguous rows keep their
  `SENSITIVITY_MAPPING_AMBIGUOUS`, 4ivc's 71 numbered rows keep
  `COPY_EQUIVALENCE_UNVERIFIED` (copy policy unchanged), and the 1gpk/3b27
  `PRIMARY` populations are untouched. This is a forecast only; it requires a
  new approved evidence run and must not be applied by editing stored REV7
  results. The stored REV7 PRIMARY population is not expanded.

## 6. Changed files (REV8)

| path | change |
| --- | --- |
| `betelgeuze_engine_v2/docking/r7_correspondence_contract.py` | `CounterInvariantError`, `EnumerationCounters`, `COUNTER_CONTRACT`/`COUNTER_COLUMNS`; separated counters in `evaluate_correspondence`/`CorrespondenceResult`; alias properties; `summarize_samples` keywords; `row_status` counters |
| `betelgeuze_engine_v2/docking/r7_selection_rules.py` | `EnumerationCounters.from_row` consumption; `UNIQUE_MAPPING` completeness from corrected counters; typed failure → `UNIQUENESS_UNVERIFIED` + flag; legacy counter-free path unchanged |
| `tools/r7/run_coordinate_correspondence.py` | `ROW_COLUMNS` = REV7 35 + `COUNTER_COLUMNS` (40), legacy header reader, counters written per row, `counter_contract` in run record/preflight/abort payload |
| `tools/r7/verify_rev6_contract.py` | REV6 verification expectations updated for corrected accounting (the 29-atom asymmetric synthetic fixture now reaches `PRIMARY`; the 2-of-12 partial case fills consistent counters) |
| `tests/unit/test_r7_correspondence_rev8.py` | new synthetic regression tests (patterns 4/8, 8/32, 2/4, invariant failures, six-carbon ring enumeration, rules consumption) |
| `tests/unit/test_r7_1b7_contract.py` | row-column pin updated from 35 to 40 columns and asserts `COUNTER_COLUMNS` |
| `tests/unit/test_r7_1b7_control.py` | 35 → 40 column assertions and counter fields in synthetic batch rows |
| `docs/r7/R7-1B-REV8-ENUMERATION-CONTRACT.md` | this document |
| `docs/r7/R7-1B-REV8-STATIC-ANALYSES.md` | 2xb8 pocket deficit, 3uo4 symmetry sensitivity design, 4ivc copy-equivalence design |
| `r7-evidence/r7-1b8/` | `verify_rev8.py`, `pytest-rev8.log`, `ruff-rev8.log`, `FILE-SHA.tsv`, `verification.json` |

No production path enables R7 automatically; the changed code is static
contract/accounting and tooling only.
