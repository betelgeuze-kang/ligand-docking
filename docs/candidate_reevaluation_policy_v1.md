# Candidate re-evaluation policy v1.2 (default-OFF experimental feature)

Status: implementation policy for the opt-in `candidate_reevaluation_pool`
parameter. No existing default output, ranking, or cost is changed when the
parameter is `None`.

## Parameters

- `candidate_reevaluation_pool: int | str | None = None`
  - `None`: disabled (default).
  - positive integer: evaluate the first `min(value, len(evaluated))`
    candidates in the existing evaluated order.
- `"all"`: evaluate every evaluated candidate.
- `top_k` remains the existing final-output size (usually 5); the final
  selected set after the selected policy still contains at most `top_k`
  candidates.
- The selected pool is the single denominator for the R4 input IDs,
  `r4_call_target_ids`/`r4_call_target_count` (non-reused candidates that
  passed coordinate/score validation and were targeted for an actual R4
  call), actual `r4_call_candidate_ids`/`r4_call_count`, per-pool ledger rows,
  coverage, and pool timing. `r4_attempted_candidate_ids` are recorded by the
  call wrapper immediately before the scorer is invoked; validation failures
  and duplicate IDs are never recorded as attempted calls. Requested and
  actual pool sizes are reported separately; a request larger than the
  evaluated set records `requested_input_shortfall`.
- Candidate IDs must be non-empty strings without leading/trailing
  whitespace or control characters; such IDs are rejected before R4 scoring.

## Baseline, R4, and combined sets

- Baseline set: the first `top_k` entries of the existing evaluated order,
  exactly as before. This is the comparison reference, including any
  invalid entries that the existing pipeline already placed there.
- Every pool summary reports the same full baseline reference in
  `baseline_selected_ids`; a selected pool smaller than that reference does
  not truncate the comparison baseline. Such a pool records
  `selected_pool_smaller_than_baseline_top_k` in `incomplete_reasons` and
  `combined_ranking_complete=false`, and the pipeline preserves the original
  baseline selection. The R4 and combined candidate sets remain restricted
  to the selected pool; out-of-pool candidates are never scored or selected.
- R4 score: finite `rescorer_r4["vs_rank_score"]`
  (`= -predicted_pKd`, lower is better). Missing, non-finite, or error
  results are not usable and are recorded in the ledger.
- R4 set: valid, R4-scored candidates in the selected pool sorted by
  `(r4_rank, baseline_rank, candidate_id)`, taking at most `top_k`.
  `r4_rank` is dense (1..M) over valid, finite-R4-scored pool members.
- Combined set: valid candidates with both finite `base_score` and finite
  R4 score, sorted by
  `(combined_rank_average, baseline_rank, r4_rank, candidate_id)`, taking
  at most `top_k`, where
  `combined_rank_average = (baseline_rank + r4_rank) / 2` (equal-weight rank
  average, lower is better). `baseline_rank` is the 1-based position in the
  full existing evaluated order; `r4_rank` is the 1-based dense rank in the
  selected pool.
- `combined_rank_average` is the arithmetic rank average used by the sort.
  `combined_sort_ordinal` is a separate dense 1..M position assigned after
  applying the tie policy. For schema `betelgeuze.candidate_reevaluation/1.2.0`,
  `combined_rank` is a backwards-compatible field carrying that dense ordinal;
  it is not the averaged value. All three fields are recorded in every pool
  ledger row.

## Tie policy

`combined_rank_average` ties are broken, in order, by:
1. lower `baseline_rank`
2. lower `r4_rank`
3. lexicographically smaller `candidate_id`

R4-ranking ties are broken by lower `baseline_rank`, then lexicographically
smaller `candidate_id`. Baseline order is never rewritten.

## Invalid, missing, and error handling

- Invalid candidates remain in the ledger and pool denominator but cannot
  be selected by the R4 or combined policy.
- A candidate missing a finite R4 score, or whose R4 score raised an error,
  remains in the ledger with `r4_error`; it is not selected by R4/combined.
  A finite account score never overrides a truthy error marker. Non-string
  error markers are stringified and preserved rather than silently dropped.
- A non-finite/missing `base_score` remains recorded, is excluded from the
  combined policy, and is never converted to `NaN`/infinite JSON.
- Coverage records every valid candidate with a missing or non-finite
  `base_score` in `base_score_missing_valid_ids`; the compatibility field
  `base_score_error_valid_ids` mirrors that set, while each ledger row retains
  whether the base score was absent or non-finite.
- If fewer than `top_k` candidates are eligible, the selected set is
  shorter and `*_shortfall` records the deficit; no invalid/unscored
  candidate is promoted to fill the gap.

## What is recorded

Full ledger (when enabled): candidate ID, baseline rank, base score and
status, validity, R4 score/pose score/predicted pKd/confidence/warning,
R4 rank, combined rank average, combined sort ordinal, R4 error, and
selection flags for baseline/R4/combined. Pool summaries record the
selected pool denominator, requested/available/selected sizes, R4 call
targets/attempts/reuse/failures, coverage status (`complete`, `partial`,
`unavailable`, or `no_valid_candidates`), selected IDs, entered/dropped IDs
versus the baseline set, rescued-from-below-top-k IDs, shortfalls, and
timing when available. Trace records preserve the original `top_k_cut`
events and emit candidate re-selection as a separate stage; failed
re-evaluation leaves the original selection in force and records the
failure reason. When R4 is traced, each `r4_application` event carries the
matched call record; a failed or incomplete candidate re-evaluation is left
without accepted R4 events and its R4 coverage is `UNKNOWN`, never "captured".
`record_r4` marks the stage as recorded only after validating at least one
actual R4 result; invalid, failed, or missing results remain `UNKNOWN`.

The policy is defined before any new candidate-re-evaluation tests are
written. Default-OFF behavior is verified independently.
