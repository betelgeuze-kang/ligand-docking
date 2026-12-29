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

## Opt-in `pose_score`-only selection path (Stage 2.6.2, default OFF)

The `pose_score`-only path is a fully separated opt-in extension. It never
changes the existing seven methods (`baseline_top5`; `r4_vs_rank_score` pool
10/20/all; `combined` pool 10/20/all), and it is never combined with
`baseline_rank`, `base_score`, or `vs_rank_score`. In particular, no
`pose_score + baseline` combined score, average, or tie-break path exists.

### Flags and schema separation

- `reevaluate_candidate_pools(..., pose_score_only: bool = False)` adds the
  pose-only fields only when `pose_score_only=True`.
- `run_docking_pipeline(..., candidate_reevaluation_pose_score_only: bool = False)`
  is the matching pipeline opt-in. It requires `candidate_reevaluation_pool`
  to be set and fails closed (`candidate_reevaluation_unsupported`) otherwise.
- With the flag absent or `False`, the existing payload schema, selected IDs,
  trace metadata, CSV artifact, and deterministic output hashes are
  bit-for-bit unchanged. When the flag is `True`, the payload adds
  `pose_score_only*`, `pose_score_selected_ids`, `pose_score_coverage`,
  `pose_score_selection_delta_vs_baseline`, `pose_score_selection_shortfall`,
  `pose_score_ranking_complete`, `pose_score_substitution_required`,
  `pose_score_incomplete_reasons`, `pose_score_reason_counts`, `shortfall`,
  `reason_counts`, and `incomplete_reasons` fields while preserving all
  existing fields and selections.
- Schema identifier for the opt-in extension:
  `betelgeuze.candidate_reevaluation.pose_score_only/1.0.0`; policy:
  `r4_pose_score_only_v1`.

### Direction and pre-fixed tie policy

- Key: finite `r4_pose_score`, `lower_is_better`.
- Sort order: `(r4_pose_score, baseline_rank, candidate_id)` ascending.
  The tie policy is fixed in advance as
  `r4_pose_score_then_baseline_rank_then_candidate_id_v1`; baseline order is
  never rewritten.
- `r4_pose_score` is read from the R4 response (`rescorer_r4["pose_score"]`,
  or the existing top-level compatibility field via the ledger row). It is
  never combined with `base_score`, `baseline_rank`, or `vs_rank_score`.

### Exclusion, preservation, and independent tracking

- A candidate is ineligible for the pose-only selection if any of the
  following holds:
  - `valid` is not exactly `True` (invalid candidate);
  - `r4_pose_score` is missing, non-numeric (`None`/`bool`/string), or
    non-finite (`NaN`/`±Inf`);
  - an explicit `r4_error` marker is truthy (string, including non-empty
    strings, or a non-string such as `123`/`0`/`False` that is stringified for
    recording). A finite `r4_pose_score` never overrides a truthy `r4_error`;
  - `candidate_id` is duplicated, empty, has leading/trailing whitespace, or
    contains control characters (fail-closed error before selection).
- Excluded candidates remain in the ledger and in the pool denominator
  (`pool_size` and `r4_pool_denominator`). They are never dropped, counted as
  scored, or used to fill a shortfall.
- `r4_pose_score` missing/non-finite status and `r4_vs_rank_score`
  missing/non-finite status are tracked independently:
  - ledger fields `r4_pose_score_error` and `r4_vs_rank_score_error` carry
    separate reason codes;
  - `pose_score_coverage` lists `missing_pose_score_valid_ids`,
    `nonfinite_pose_score_valid_ids`, `missing_vs_rank_score_valid_ids`,
    `nonfinite_vs_rank_score_valid_ids`, and `error_r4_valid_ids`;
  - the existing compatibility `r4_error` field is preserved unchanged. Its
    derived vs-rank shortage marker (`r4_score_missing_or_non_numeric` /
    `r4_score_non_finite`) is distinguished from an explicit error marker by
    `r4_error_marker`; explicit truthy `r4_error` excludes both paths, while a
    finite `pose_score` with a missing/non-finite `vs_rank_score` remains
    eligible for the independent pose-only path (and vice versa).
- `reason_counts` (also copied to `pose_score_reason_counts`) records
  candidate-level exclusion counts by primary reason: `invalid_candidate`,
  `r4_error`, `r4_pose_score_missing_or_non_numeric`, and
  `r4_pose_score_non_finite` (all keys are always present, including zeros).

### Shortfall, partial coverage, and substitution

- `shortfall` (also `pose_score_selection_shortfall`) is
  `max(0, top_k - len(selected_ids))`; invalid/unscored candidates are never
  padding.
- `pose_score_ranking_complete` is `False` when any of the following occurs,
  and the corresponding reason is recorded in `pose_score_incomplete_reasons`
  (and merged into the pool `incomplete_reasons`):
  - coverage status is not `complete`
    (`pose_score_coverage_no_valid_candidates`,
    `pose_score_coverage_unavailable`, `pose_score_coverage_partial`);
  - fewer than `top_k` eligible candidates exist
    (`pose_score_eligible_shortfall`);
  - the selected pool is smaller than `top_k`
    (`selected_pool_smaller_than_top_k`).
- `pose_score_substitution_required` is `True` whenever ranking is
  incomplete. In the pipeline, an incomplete pose-only evaluation fails
  closed: `status="failed"`, `selection_applied=False`,
  `original_selection_preserved=True`, `substitution_applied=True`, the
  original baseline top-k selection is kept unchanged, and the failure reason,
  `reason_counts`, `shortfall`, and `incomplete_reasons` are recorded in both
  the payload and the `candidate_reselection` trace metadata.
- When ranking is complete, the pipeline applies the pose-only top-k exactly
  as selected, writes `selection_policy="r4_pose_score_only_v1"` and
  `substitution_applied=False`, and records the same policy/shortfall/reason
  counts in `candidate_reselection` trace events. The trace stage schema
  remains `betelgeuze.docking_stage_trace/1.0.0`; when the opt-in is off, no
  pose-specific trace fields are emitted.

## Partial-coverage and failure-state contract (Wave 3A confirmation)

The `pose_score_only=True` path treats every non-complete coverage state as
fail-closed and never applies a partial pose-only selection. The state table
is fixed as follows:

| Condition | `pose_score_coverage.status` | `pose_score_ranking_complete` | `pose_score_substitution_required` | Pipeline result |
|---|---|---|---|---|
| all valid candidates finite/eligible and pool/eligible >= top_k | `complete` | `true` | `false` | `status="applied"`, `selection_applied=true`, `original_selection_preserved=false`, `substitution_applied=false` |
| at least one valid candidate ineligible (missing/non-finite pose, explicit `r4_error`, invalid) but at least one eligible | `partial` | `false` | `true` | `status="failed"`, `selection_applied=false`, `original_selection_preserved=true`, `substitution_applied=true`, baseline selection preserved |
| no valid candidate is pose-eligible (all valid rows have missing/non-finite pose or `r4_error`) | `unavailable` | `false` | `true` | same substitution as `partial` |
| no candidate has `valid == True` | `no_valid_candidates` | `false` | `true` | same substitution as `partial` |
| `eligible < top_k` | derived from coverage (`complete`/`partial`/`unavailable`) | `false` | `true` | same substitution; `shortfall = top_k - len(selected_ids)`; no invalid/unscored padding |
| `pool_size < top_k` | derived from coverage | `false` | `true` | same substitution; `selected_pool_smaller_than_top_k` recorded |
| any truthy explicit `r4_error` on a row, even with finite `r4_pose_score` | candidate excluded; if valid rows remain eligible then `partial`, else `unavailable` | `false` when coverage not complete | `true` when coverage not complete | same substitution; raw `r4_error` preserved; no score/selection substitution |

- `pose_score_incomplete_reasons` records `pose_score_coverage_partial`,
  `pose_score_coverage_unavailable`,
  `pose_score_coverage_no_valid_candidates`,
  `pose_score_eligible_shortfall`, and/or
  `selected_pool_smaller_than_top_k`. Pipeline failure payloads additionally
  preserve `r4_runtime_unavailable` and `pose_score_selection_empty` when
  applicable.
- In every `partial`, `unavailable`, or `no_valid_candidates` case,
  `reason_counts` retains count-by-reason, `shortfall` is computed without
  padding, the original baseline top-k is preserved in `selected_candidate_ids`
  and `ranking`, and trace `candidate_reselection` events carry
  `selection_policy="r4_pose_score_only_v1"`, `selection_applied=false`,
  `shortfall`, and `reason_counts`.
- `POSE_SCORE_ONLY_DIRECTION` is fixed to `"lower_is_better"`.
  `validate_pose_score_only_direction` rejects every other value, explicitly
  including `"higher_is_better"`; `reevaluate_candidate_pools` exposes the
  keyword `pose_score_direction` only to fail closed on any attempted change.
  The pipeline exposes no direction override parameter.
- Raw `r4_error`, missing/non-finite source values, and `UNKNOWN` outcomes are
  preserved as raw facts. They are never rewritten to `0`, replaced, or used
  as a fabricated success. The Task-1 ↔ Task-4 linkage contract
  (`work1_work4_contract_linkage.json`, Wave 3A) maps these codes and the
  `partial_with_failures` verdict while preserving denominators.

## Stage 2.6.3 R-02: Three-layer validity, coverage, and `r4_error` precedence

The Task-1 validity gate has strict precedence over R4 score/error
classification (`POSE_SCORE_COVERAGE_PRECEDENCE =
"validity_gate_before_r4_error"`). The three layers are fixed as follows:

1. **Layer 1 — Task-1 valid-candidate ranking completeness
   (`pose_score_ranking_complete`)**:
   - `pose_score_coverage` is computed over the valid candidates (`valid ==
     True`) in the selected pool. `valid_candidate_count`,
     `valid_scored_count`, `eligible_candidate_count`,
     `valid_shortage_count`, and `invalid_candidate_count` are reported
     separately; `invalid_candidate_count` is not part of the valid-row
     shortage denominator.
   - If the pool contains invalid candidates (`valid != True`), including the
     4PCI valid-30 plus invalid-2 shape, but every valid candidate has a
     finite `r4_pose_score` and no truthy `r4_error`, and `eligible >= top_k`
     and `pool_size >= top_k`, then `pose_score_coverage.status == "complete"`
     and `pose_score_ranking_complete == True`. Invalid candidates are never
     selected, but remain in the ledger and the full pool denominator
     (`pool_size`, `r4_pool_denominator`).
   - Conversely, if at least one valid candidate has `r4_error != None` or
     missing/non-finite `r4_pose_score`, then `pose_score_coverage.status`
     is `partial` or `unavailable` (never `complete`),
     `pose_score_ranking_complete == False`,
     `pose_score_substitution_required == True`, and the pipeline records
     `status="failed"`, `selection_applied=False`,
     `original_selection_preserved=True`, `substitution_applied=True`.
2. **Layer 2 — Task-4 full-denominator confirmatory-claim admissibility
   (`partial_with_failures`)**:
   - Invalid candidates that are normally excluded by the validity gate do
     not by themselves set `partial_with_failures=True` when valid-row
     coverage is `complete` and `eligible >= top_k`. They remain in the pool
     ledger and denominator.
   - `partial_with_failures=True` (primary confirmatory claim blocked) is
     limited to: (a) zero valid candidates (`no_valid_candidates`); (b)
     fewer than `top_k` valid/scored eligible candidates
     (`candidate_pool_shortfall`); (c) any valid candidate with
     `r4_error`/missing/non-finite `r4_pose_score` causing
     `pose_score_coverage.status != "complete"`
     (`coverage_partial`/`coverage_unavailable`); (d) an invalid candidate
     entering the selection set as a gate breach
     (`invalid_pose_score`, immediate fail-closed stop).
3. **Layer 3 — Invalid candidate with `r4_error` precedence
   (`valid != True AND r4_error != None`)**:
   - The validity gate precedes R4 score/error handling. An invalid
     candidate's `r4_error` is preserved in its ledger row
     (`ledger[*].r4_error`), in `r4_error_marker`, in
     `invalid_with_r4_error_ids`/`invalid_with_r4_error_count`, and in
     `reason_counts["invalid_candidate"]`, but it does **not** change the
     valid-row `pose_score_coverage.status` to `partial` and does not add to
     `error_r4_valid_ids`.
   - A valid candidate's `r4_error` always forces
     `pose_score_coverage.status != "complete"` and
     `pose_score_ranking_complete=False`.
   - Correction of the earlier overbroad wording: **“a valid candidate's
     `r4_error` always makes `pose_score_ranking_complete=False`; an invalid
     candidate's `r4_error` is handled by validity-gate-first exclusion and
     preserved only in ledger/diagnostic fields, separate from valid-pool
     coverage.”**

## Stage 2.6.3 R-03: `UNKNOWN -> 0` allowed only in the Task-4 diagnostic
conservative sensitivity table

- Raw outcome records (`raw_outcome_state`) preserve `UNKNOWN` and never
  overwrite it with `0`.
- The primary confirmatory numerator also forbids `UNKNOWN -> 0`: if even
  one `UNKNOWN` occurs, `partial_with_failures=true` and the primary official
  claim is blocked (`unknown_imputed_as_zero_in_primary=false`).
- `UNKNOWN -> 0` (as non-success) is allowed **only** in the separately
  reported Task-4 diagnostic conservative sensitivity table
  (`conservative_sensitivity_unknown_as_nonsuccess`), which never replaces
  or rescues the primary confirmatory analysis.

## Stage 2.6.3 R-04 (historical record only) and Stage 2.6.6 correction scope

### Three logging states are distinct and must not be conflated

1. **Historical Stage 2.6.3 state (history record only)**: at that time the
   patch did not implement runtime collection of R4 internal two-layer fields;
   the historical flag value at Stage 2.6.3 was
   `w2_internal_logging_implemented_in_patch=false`. That statement is
   preserved only as historical context and does **not** describe the current
   Stage 2.6.6 patch.
2. **Current Stage 2.6.6 patch state**: `w2_internal_logging_implemented_in_patch=true`
   for the default-OFF opt-in **Python-only** implementation. The Python
   rescorer opt-in internal-component exposure, Layer A/B schema, collection,
   fail-closed validation and synthetic sample v2 are implemented in
   `betelgeuze_app/candidate_reevaluation.py` and
   `betelgeuze_engine_v2/docking/rescorer_r4_pose_vs.py`; F1, F2, F3, A-01,
   A-02 and D5 corrections are applied. Supported backend is
   `python_opt_in` only; Rust backend requests fail closed with
   `logging_backend_unsupported_rust_fail_closed` and partial/silent fallback
   is prohibited; `rust_engine_v2/src/rescorer_r4.rs` is unmodified.
   `rust_parity_status="PYTHON_OPT_IN_ONLY_APPROVED_RUST_FAIL_CLOSED_BLOCKED"`.
3. **Merge and real-runtime state**: `main_merged=false`,
   `real_runtime_verified=false`, `c3_satisfied=false`,
   `owner_v2_3_1_digest_signed=false`, `owner_v2_3_2_digest_signed=false`,
   `G4=BLOCKED`, `G6=BLOCKED`, `R4.1=BLOCKED`, `G_POSE_DIAG=false`,
   `lock1_sealing_allowed=false`, `locked_v1_exists=false`,
   `vault_sealed=false`, `real_execution_authorized=false`, all
   `claim_flags=false`, authorized independent evaluation units 0.
   No real model/weight loading, docking, rescoring, RMSD computation,
   reference-ligand access, network, GPU or sealing was executed.

### R-04 cost-counting units (preserved)

- `r4_candidate_evaluations`: per-candidate R4 evaluations; upper bound
  `150 clusters × 5 seeds × 32 candidates = 24,000`.
- `r4_shared_batch_calls`: shared batch calls, one per `(cluster, seed)`;
  upper bound `150 × 5 = 750`.
- `baseline_top5` makes `0` R4 calls and `r4_retries=0`.

## Stage 2.6.6 Track A: v1.1.0 extension schema, F1~F3 and A-01/A-02/D5

### Explicit versioned Layer B extension schema (F2)

- `SCHEMA_ID = "betelgeuze.stage2_6_6.two_layer_logging_contract/1.1.0"`
  with `extends_schema_version = "betelgeuze.stage2_6_2.w2_logging_contract/1.0.0"`
  and `extends_sha256 = "1d8956c5caf25acb15e80685f1532a088166340d52f9b3be91df6a3ba65606d2"`.
  The frozen W2 v1.0.0 contract is not modified or implicitly extended.
- Explicit v1.1.0 Layer B extension fields and constraints:
  - `r4_candidate_evaluations`: non-bool `int >= 0`; actual new R4 candidate
    scorings; on the first valid issuance equals `r4_call_count` and
    `r4_candidate_scored_count` and equals `r4_pool_valid_candidates` (`v`);
    baseline/reuse records have `0`.
  - `r4_shared_batch_calls`: non-bool `int` in `{0, 1}`; first valid issuance
    with `r4_call_count > 0` is `1`, otherwise `0`.
  - `r4_pool_total_candidates`: non-bool `int >= 0`, observed total `m <= 32`.
  - `r4_pool_valid_candidates`: non-bool `int >= 0`, observed valid `v` with
    `0 <= v <= m`.
  - `r4_scoring_scope`: fixed `"valid_candidates_only"`.
  - `logging_backend`: fixed `"python_opt_in"` (D5 policy).
- `r4_call_count` is unified as valid-candidate scoring count: on the first
  valid issuance `r4_call_count == r4_candidate_evaluations ==
  r4_candidate_scored_count == v` (not `m` unless `v == m`); baseline and
  reuse records have `r4_call_count=0`. If `v == 0`, first issuance has
  `r4_call_count=0`, `r4_shared_batch_calls=0`,
  `r4_scoring_wall_seconds=0.0`.

### Layer A — per-candidate R4 internal components

- Required identity: `target_id`, `cluster_id`, `seed`, `candidate_id`.
- Required finite float fields: `raw_pose`, `bounded`
  (`alpha_max * tanh(raw_pose / alpha_max)`), `wall >= 0.0`,
  `clash_min_distance_ratio` (`x[16]`, `>= 0.0`).
- Optional fields validated when present: `anchor_base_score`,
  `baseline_r35_delta`, `r4_feature_vector_sha256` (64 lowercase hex;
  SHA-256 of 35 little-endian float64 values), `pose_member_std >= 0`,
  `vs_member_std >= 0`, `r4_error` (string or null), `confidence_tier`
  (`high|medium|low`), `applicability_warning` (string or null).
- Layer B fields in Layer A reject with `cross_layer_field_contamination`.
- F1: `build_synthetic_logging_sample()` generates Layer A components and
  `candidate_ledger.r4_pose_score` from the same synthetic R4 output object
  for the normal 8/8 batch and all six variable-denominator cases
  `(32,30),(20,20),(12,10),(8,8),(10,4),(8,0)` (72/72 valid candidates).
  All 80 valid candidates satisfy `abs((anchor_base_score + bounded + wall)
  - candidate_ledger.r4_pose_score) <= 1e-12` with mismatch 0 and reproduce
  the selected top-k on the same synthetic response.

### Layer B — per-variant/run fields and default-OFF recorder

- Required identity: `run_id`, `target_id`, `cluster_id`, `seed`,
  `variant_id`; required fields: `selection_wall_seconds` (non-null finite
  `>=0.0`, monotonic `time.perf_counter`, excludes RMSD), `runtime_complete`
  (exactly boolean `True`), `r4_scoring_wall_seconds` (`0.0` only when
  `r4_call_count == 0`), `r4_call_count` (exact non-bool `int >= 0`).
- Optional/recommended: `r4_response_reused`, `r4_shared_response_key`
  (non-empty; required for reuse), `r4_candidate_scored_count`,
  `r4_error_count`, plus the v1.1.0 extension fields above.
- `DEFAULT_LOGGING_ENABLED=false`; `TwoLayerLoggingRecorder(enabled=False)`
  is a no-op and default Python/Rust behavior is unchanged. When enabled,
  only `logging_backend="python_opt_in"` is accepted; `"rust"`,
  `"rust_native"`, `"rust_engine_v2"` immediately fail closed with
  `logging_backend_unsupported_rust_fail_closed`; other unsupported backends
  use `logging_backend_unsupported_fail_closed`. No partial writes or silent
  fallback; raw `UNKNOWN` state is preserved.
- Fail-closed codes include `selection_wall_seconds_missing`,
  `selection_wall_seconds_invalid`, `runtime_incomplete`,
  `r4_scoring_wall_seconds_invalid`, `r4_call_count_invalid`,
  `r4_shared_response_contract_violation`, `cross_layer_field_contamination`,
  and v1.1 denominator/count codes. Exceptions record
  `runtime_complete=False` and `selection_wall_seconds=None` (never `0.0`);
  rejected records are preserved as `UNKNOWN` without substitution,
  imputation, interpolation or clipping.

### A-01 — Shared response issuance vs first-record approval state

- `SharedR4ResponseCoordinator` separates physical issuance
  (`_response_issued`) from first-record approval state
  (`_initial_record_accepted`, `_batch_incomplete`, `_initial_failure_codes`).
  `_response_issued` is never pre-set before the first non-baseline record is
  built and validated with `validate_layer_b_record()`.
- If the first record is rejected (missing timing, `runtime_complete=False`,
  etc.), the batch locks incomplete (`_batch_incomplete=True`,
  `_initial_record_accepted=False`) and later `make_variant_record()` calls
  are rejected with `shared_response_initial_record_rejected_batch_incomplete`
  instead of masquerading as valid `r4_response_reused=True`/zero-call reuse.
  Any reissue/retry request returns `shared_response_reissue_prohibited` with
  `r4_retries == 0`; no R4 retry/reissue is permitted.

### A-02 — Group-level shared-response accounting validator

`validate_layer_b_shared_response_group(records)` checks all six invariants:
1. at most one valid initial issuance per
   `(target_id, cluster_id, seed, r4_shared_response_key)` group
   (`shared_response_duplicate_initial_issuance`);
2. every reused record links to a preceding approved valid initial issuance
   (`shared_response_reused_without_valid_initial`);
3. `r4_pool_total_candidates=m`, `r4_pool_valid_candidates=v`,
   `r4_scoring_scope="valid_candidates_only"`, and initial issuance
   `r4_call_count == r4_candidate_evaluations == r4_candidate_scored_count == v`
   (and `v == 0` zero calls/batch/scoring wall);
4. initial batch call count equals `(1 if r4_call_count > 0 else 0)`
   (`shared_response_batch_call_count_mismatch`);
5. no shared-response key reuse across different
   `(target_id, cluster_id, seed)` contexts
   (`shared_response_cross_context_key_reuse`);
6. any individually rejected record makes the whole group fail closed
   (`shared_response_group_contains_rejected_record`).

### Variable candidate denominator and invalid preservation

Logging and candidate evaluation support arbitrary `m <= 32`, valid
`v (0 <= v <= m)`, invalid `m - v`; `32/30/2` and `496/435` are frozen
historical examples only and must not be hardcoded. Invalid candidates remain
in the ledger and full `pool_size` denominator; Stage 2.6.3 R-02 precedence
`validity_gate_before_r4_error` and R-03 (`UNKNOWN -> 0` prohibited in raw
records/primary numerator) remain intact; `pose_score + baseline` combination
is prohibited and `direction == "lower_is_better"`.

### R4 Python opt-in exposure and Rust limitation

The Python R4 rescorer accepts `include_internal_components: bool = False` on
`predict_from_feature_vectors`, `score_pose`, and `score_poses_batch`; default
`False` returns the unchanged legacy dictionary. Opt-in exposes `raw_pose`,
`bounded`, `wall`, `clash_min_distance_ratio`, `anchor_base_score`,
`baseline_r35_delta`, `r4_feature_vector_sha256`, `pose_member_std`,
`vs_member_std`. `rust_engine_v2/src/rescorer_r4.rs` is read-only inspected and
not modified/built; Rust parity is not implemented and Rust logging backends
fail closed when two-layer logging is enabled.

## Stage 2.6.7 Track A precision corrections (S266-ASTRA-01, S266-ASTRA-02, S266-W2-F01)

### Schema completion `v1.1.0+A-02_COMPLETE`

- Effective Layer B schema remains based on
  `betelgeuze.stage2_6_6.two_layer_logging_contract/1.1.0` (extending W2
  v1.0.0 `1d8956c5…`) with the explicit completion overlay
  `v1.1.0+A-02_COMPLETE` (`SCHEMA_COMPLETION_OVERLAY`), completing
  `S266-ASTRA-01`, `S266-ASTRA-02` and `S266-W2-F01`. Contract v2.2 records
  the same overlay and W2 v1.1.0 addendum `ccfccf96…`.
- Layer B `layer_b_optional_fields` is the full 10-field list:
  `r4_response_reused`, `r4_shared_response_key`,
  `r4_candidate_scored_count`, `r4_error_count`,
  `r4_candidate_evaluations`, `r4_shared_batch_calls`,
  `r4_pool_total_candidates`, `r4_pool_valid_candidates`,
  `r4_scoring_scope`, `logging_backend`.
- `layer_b_v1_1_field_semantics` uses exactly the same 9 keys and values as
  contract v2.2 (`r4_candidate_evaluations`, `r4_shared_batch_calls`,
  `r4_pool_total_candidates`, `r4_pool_valid_candidates`,
  `r4_scoring_scope`, `logging_backend`, `r4_call_count_definition`,
  `v_zero_policy`, `shared_response_key_policy`).

### S266-ASTRA-01 — four Layer B boundary conditions (Central == W2)

1. Non-baseline (`variant_id != "baseline_top5"`) requires explicit boolean
   `r4_response_reused`; missing/`None`/non-bool fails closed with
   `r4_response_reused_missing_for_non_baseline` (and
   `r4_response_reused_invalid` when present non-bool).
2. For non-baseline initial issuance (`r4_response_reused is False`) with
   `v > 0` or `r4_call_count > 0`, `r4_shared_response_key` is required;
   missing/`None`/empty fails closed with
   `r4_shared_response_key_missing_for_initial_issuance`.
3. `baseline_top5` with `r4_response_reused is True` is always rejected with
   `baseline_cannot_reuse_shared_response` even when a valid key and zero
   calls are supplied. Baseline must also have `r4_call_count == 0`,
   `r4_candidate_evaluations == 0`, `r4_shared_batch_calls == 0`,
   `r4_candidate_scored_count == 0` and `r4_scoring_wall_seconds == 0.0`
   (nonzero scoring wall adds `baseline_scoring_wall_seconds_nonzero`).
4. Reused records (`r4_response_reused is True`) must have
   `r4_candidate_scored_count == v` and equal to the linked preceding initial
   issuance record's `r4_candidate_scored_count`; violations fail closed
   individually and at group level with
   `shared_response_reused_scored_count_mismatch`.

### S266-ASTRA-02 — two additional group invariants (8 total)

`validate_layer_b_shared_response_group()` checks 8 invariants (previous 6
plus the following 2):
- `single_shared_key_and_single_initial_issuance_per_execution_context`:
  within each non-baseline execution context `(target_id, cluster_id, seed)`,
  multiple distinct `r4_shared_response_key` values fail closed with
  `shared_response_multiple_keys_for_same_context`, and multiple initial
  issuance records with distinct keys fail closed with
  `shared_response_duplicate_context_issuance_distinct_key`.
- `reused_record_pool_denominator_matches_initial_issuance`: every reused
  record must have identical `(r4_pool_total_candidates, r4_pool_valid_candidates)`
  = `(m, v)` to its linked initial issuance record; mismatch fails closed with
  `shared_response_reused_pool_denominator_mismatch`.

### S266-W2-F01 — sample metadata alignment

`synthetic_logging_sample_v3.json` (generated by
`build_synthetic_logging_sample()`) sets `schema.layer_b_optional_fields` to
all 10 fields and `schema.layer_b_v1_1_field_semantics` to the exact 9-key
contract v2.2 semantics object. It contains **48** fail-closed
counterexamples (existing 42 + S266-ASTRA-01 4 + S266-ASTRA-02 2), all
rejected with `UNKNOWN` preserved; F1 remains 80/80 with max error 0.0;
default-OFF seven-method payload hash remains `3ef4f739…`.

### Preserved states (F3)

Historical Stage 2.6.3 (`w2_internal_logging_implemented_in_patch` historical
false value, history only), current Stage 2.6.6/2.6.7 patch
(`w2_internal_logging_implemented_in_patch=true`, default-OFF opt-in
Python-only, Rust fail-closed), and merge/runtime state
(`main_merged=false`, `real_runtime_verified=false`, `c3_satisfied=false`,
`owner_v2_3_1_digest_signed=false`, `owner_v2_3_2_digest_signed=false`,
`owner_v2_3_3_digest_signed=false`) remain separated. Any legacy
call-count-versus-total-denominator confusion remains absent from active
documentation.

## Stage 2.6.8 Track A boundary unification (S267-ASTRA-01, S267-ASTRA-02)

### S267-ASTRA-01 — baseline_top5 explicit accounting fields

For `variant_id == "baseline_top5"`, individual `validate_layer_b_record()`
and group `validate_layer_b_shared_response_group()` both require all six
accounting fields to be explicitly present with fixed values (no omission or
null allowed):
- `r4_call_count == 0` (non-bool int; missing/null/nonzero rejected),
- `r4_candidate_evaluations == 0` (non-bool int; missing/null/nonzero rejected),
- `r4_shared_batch_calls == 0` (non-bool int; missing/null/nonzero rejected),
- `r4_candidate_scored_count == 0` (non-bool int; missing/null/nonzero
  rejected with `baseline_candidate_scored_count_missing_or_nonzero`),
- `r4_response_reused is False` (exact bool False; True is rejected with
  `baseline_cannot_reuse_shared_response`, missing/null/non-bool with
  `baseline_response_reused_missing_or_not_false`),
- `r4_scoring_wall_seconds == 0.0` (nonzero rejected with
  `baseline_scoring_wall_seconds_nonzero`).

The group validator no longer skips `baseline_top5` records: it checks the
same six conditions and marks the whole group fail-closed on any violation.
Normal baseline record generation paths (`make_layer_b_record`,
`SharedR4ResponseCoordinator.make_variant_record`, test fixtures) write all six
fields explicitly as `0`, `False`, `0.0`.

### S267-ASTRA-02 — v=0 no physical R4 response and multi-zero-call context group

When `r4_pool_valid_candidates == 0` (v=0) on a non-baseline variant, the
state is **`no_physical_r4_response_issued`**: no physical R4 response was
issued (`r4_call_count == 0`, `r4_candidate_evaluations == 0`,
`r4_candidate_scored_count == 0`, `r4_shared_batch_calls == 0`,
`r4_scoring_wall_seconds == 0.0`, `r4_response_reused is False`).
- A v=0 record with `r4_response_reused is True` has no physical response to
  reuse and is rejected individually and at group level with
  `shared_response_zero_valid_contract_violation` and/or
  `shared_response_reused_without_valid_initial`.
- Zero-call records with v=0 and `r4_shared_batch_calls == 0` are excluded
  from initial issuance counts (`initial_counts`, `context_initial_counts`) and
  `seen_valid_initial`. Thus multiple non-baseline zero-call variants in the
  same execution context `(target_id, cluster_id, seed)` are accepted together
  (e.g. positive `v_zero_multi_variant_zero_call_group` with m=8, v=0:
  baseline_top5 + pose_score_top5 + residual_only_zero_valid).
- All non-baseline records in one execution context, including zero-call v=0
  records, must agree on `(r4_pool_total_candidates, r4_pool_valid_candidates)`
  = `(m, v)`; a mismatch such as (8,0) vs (10,0) or (8,0) vs (8,4) is rejected
  with `shared_response_context_pool_denominator_mismatch`.
- `no_valid_candidates` evaluation failure and preservation of full total
  denominator m are unchanged.

### Sample v4 and retained invariants

`synthetic_logging_sample_v4.json` adds the positive
`v_zero_multi_variant_zero_call_group` case and 4 new counterexamples
(`S267-ASTRA-01`: 3, `S267-ASTRA-02`: 1), for **52/52** fail-closed
counterexamples total. Layer B 10 optional fields and 9 semantics keys remain
exactly matched to contract v2.3 (W2 v1.2 addendum referenced). F1 remains
80/80 with zero error, F3 historical/current/merge states remain separated,
default-OFF seven-method payload hash `3ef4f739…` is unchanged, D5 Python
opt-in/Rust fail-closed is preserved, and gates/claim flags/independent
evaluation units remain blocked/false/zero.

## Stage 2.6.9 pipeline two-layer logging wiring and direct R4 synthetic tests

- **Pipeline wiring state**: `pipeline_two_layer_logging_wired_in_patch=true`
  in `betelgeuze_app/docking_pipeline.py`. The opt-in parameters
  `candidate_reevaluation_two_layer_logging: bool = False`,
  `candidate_reevaluation_logging_backend: str = "python_opt_in"` and
  `candidate_reevaluation_logging_context: Mapping[str, Any] | None = None`
  are default-OFF. When disabled (default), existing payloads, return keys,
  candidate-selection behavior and the default-OFF seven-method payload hash
  `3ef4f739…` remain unchanged; `two_layer_logging` is absent and
  `include_internal_components` is not forwarded to the scorer.
- **Opt-in end-to-end collection**: with logging enabled and a Python opt-in
  R4 scorer returning internal components, the pipeline wires
  `_call_r4_score_pose(..., include_internal_components=True)` and
  `_validate_r4_pose_result(..., include_internal_components=True)`, keeps the
  existing 5-field `item["rescorer_r4"]` structure, stores internal components
  separately in `item["rescorer_r4_internal"]`, collects Layer A via
  `TwoLayerLoggingRecorder`, Layer B via `SharedR4ResponseCoordinator`
  (explicit baseline 0/False/0.0, initial issuance, optional reused arm; v=0
  uses `no_physical_r4_response_issued`), validates the group with
  `validate_layer_b_shared_response_group`, and attaches a
  `two_layer_logging` section only on opt-in.
- **D5 pipeline routing guard**: unsupported Rust backends (`rust`,
  `rust_native`, `rust_engine_v2`) and unknown backends are rejected before
  candidate R4 scoring with `logging_backend_unsupported_rust_fail_closed` or
  `logging_backend_unsupported_fail_closed`; no partial logs are emitted.
  Internal-component missing/null/non-finite/negative-wall/negative-clash
  outputs fail closed with `UNKNOWN` preserved and no zero-fill substitution;
  partial/exception paths use `build_fail_closed_incomplete_layer_b_record`
  (`selection_wall_seconds=None`, `runtime_complete=False`).
- **Direct R4 synthetic test**: `R4PoseVSRescorer` is exercised directly with
  an in-memory synthetic 35-D payload (small linear/MLP members, no real
  weights JSON file): default returns exactly the existing 5 keys;
  `include_internal_components=True` returns exactly 5 + 9 = 14 keys with
  `anchor_base_score + bounded + wall == pose_score`, bounded tanh identity,
  canonical 35-D feature hash, non-negative wall/std and non-bool rejection.
- **C3 operational conditions remain incomplete**: `main_merged=false`,
  `real_runtime_verified=false`, `c3_satisfied=false`; C3 still requires
  main merge and installed-version identity confirmation plus separate
  approved Python real-path validation of internal components, actual timing,
  shared-response accounting and unsupported Rust backend routing.
  Gates/claim flags/independent evaluation units remain blocked/false/zero.

## Stage 2.6.10 S269-ASTRA-01/02/03 correctness corrections

- **S269-ASTRA-01 (actual-call accounting)**: `_build_pipeline_two_layer_logging_section()`
  now receives `r4_pool_meta` and separates four quantities:
  `valid_candidate_count` (original valid candidates, used for
  `r4_pool_valid_candidates` and coordinator `pool_valid_candidates`),
  `attempted_call_count` (`r4_call_candidate_ids`), `scored_response_count`
  (`r4_scored_candidate_ids`), and `layer_a_accepted_count`.
  `no_physical_r4_response_issued` is true only when all of
  `valid_candidate_count`, `attempted_call_count` and `scored_response_count`
  are zero; any actual call or valid candidate forces it false and state
  `None`. `r4_incomplete` includes mismatch among these counts, `error_list`,
  payload failure with valid candidates, pool contract failure and time
  incompleteness. Incomplete Layer B records preserve `r4_call_count =
  attempted_call_count`, raw `r4_scoring_wall_seconds`, and actual
  `r4_error_count = max(len(r4_pool_errors), valid_candidate_count -
  layer_a_accepted_count, len(r4_failed_candidate_ids))`. The section exposes
  `r4_attempted_call_count`, `r4_scored_response_count`,
  `layer_a_accepted_count`, `r4_call_candidate_ids`,
  `r4_failed_candidate_ids`, `r4_error_count`, `fail_closed_reasons`.
  `r4_shared_response_key` is emitted only for complete successful runs.
- **S269-ASTRA-02 (raw scoring time)**: artificial positive clamping
  (`1.0e-12` substitution) is removed. `r4_scoring_wall_seconds` preserves the
  raw finite measurement (or `None` if non-finite). If actual call activity
  exists (`attempted_call_count > 0` or `valid_candidate_count > 0`) and raw
  wall is non-positive/non-finite, logging fails closed with
  `r4_scoring_wall_seconds_non_positive_after_call`, `UNKNOWN`, and an
  incomplete Layer B record carrying raw wall, `runtime_complete=False` and
  `selection_wall_seconds=None`.
- **S269-ASTRA-03 (pre-scoring pool cap)**: under logging opt-in,
  `len(selected_pool) > 32` is rejected before any R4 scorer call with
  `pre_scoring_failure="pool_total_candidates_exceeds_32_contract"`,
  empty call/attempted/scored ids, failed ids = all pool ids, raw wall 0.0,
  original total candidate count 33 preserved (no truncation), baseline
  fallback, and `UNKNOWN` fail-closed logging. Default-OFF path and
  `3ef4f739…` invariant are unchanged.
- **Legitimate v=0**: `valid_candidate_count=0`, `attempted_call_count=0`,
  `scored_response_count=0` with pool ≤ 32 keeps
  `no_physical_r4_response_issued=true` and the existing
  `v_zero_multi_variant_zero_call_group` contract.
- **Tests**: 153 guarded pytest + 1 direct synthetic R4PoseVSRescorer test
  (154 total); sample v6 includes the four S269-ASTRA correction cases.
  C3 operational conditions remain incomplete: `main_merged=false`,
  `real_runtime_verified=false`, `c3_satisfied=false`.

## Stage 2.6.11 PR #662 Codex P2 corrections (PR662-CODEX-01~04)

- **PR662-CODEX-01 (single-pipeline Layer B records)**: the unexecuted
  `residual_only_input_reused` record is no longer fabricated by
  `_build_pipeline_two_layer_logging_section()`. A normal opt-in single pipeline
  execution emits exactly two Layer B records: `baseline_top5` and
  `initial_variant_id` (`pose_score_top5` or `candidate_reevaluation_initial`).
  Multi-arm coordinator reuse examples remain only in the
  `SharedR4ResponseCoordinator` synthetic unit tests and
  `normal_shared_response_batch` sample.
- **PR662-CODEX-02 (unhashable identity fail-closed)**: `_is_valid_hashable_context(record)`
  validates non-empty string `target_id`/`cluster_id` and non-bool int or
  non-empty string `seed` before any context tuple or group id is inserted into
  `set`/`dict` structures in `validate_layer_b_shared_response_group()`. All
  four-tuple group ids also require `_is_nonempty_str(r4_shared_response_key)`.
  Unhashable values (`seed=[]`, `target_id={}`, `cluster_id={"k":1}`,
  `r4_shared_response_key=["x"]`) return structured fail-closed `UNKNOWN` with
  the per-record rejection codes preserved and no `TypeError`.
- **PR662-CODEX-03 (rejected raw output preservation)**: `_validate_r4_pose_result()`
  attaches a copy of a rejected internal-component raw mapping to the raised
  error; `_score_r4_candidate_pool()` stores it only in
  `r4_pool_meta["r4_rejected_raw_outputs"][candidate_id]` (never in candidate
  selection fields), and the logging section uses it first when building a
  rejected Layer A raw record. A returned `wall=-0.1` is preserved in the
  rejected `raw_record` with its valid sibling components and
  `layer_a_wall_negative`, while selection falls back to the baseline.
- **PR662-CODEX-04 (context-inclusive shared key)**: `_two_layer_response_canonical_sha256(entries, *, target_id, cluster_id, seed)`
  now canonicalizes `{"target_id", "cluster_id", "seed", "entries"}` before
  SHA-256. Same candidate IDs/R4 outputs in different clusters produce
  different `r4_shared_response_key` values, and combined Layer B records from
  both contexts pass `validate_layer_b_shared_response_group()` with
  `accepted=true`.
- **Tests/sample**: 159 guarded pytest + 1 direct synthetic R4PoseVSRescorer
  test (160 total); sample v7 adds `pr662_codex_corrections_sample` with four
  cases. Default-OFF 7-method payload hash
  `3ef4f739f507df094c68e14ca22072ee6948172eee4046832b678aed7d23c44a`,
  F1 80/80, 52/52 counterexamples, positive `v_zero_multi_variant_zero_call_group`,
  `S269-ASTRA-01/02/03`, and gates/C3 residuals are preserved.
  `main_merged=false`, `real_runtime_verified=false`, `c3_satisfied=false`.

## Stage 2.6.12 PR #662 Codex P2 correction (PR662-CODEX-05)

- **PR662-CODEX-05 (independent baseline selection timing)**: the original
  baseline top-k selection region before R4 reevaluation and `post_relax` is
  wrapped with its own `time.perf_counter()` and captured as
  `baseline_selection_wall_seconds = max(0.0, float(time.perf_counter() -
  baseline_selection_started))`. Default-OFF output keys are unchanged, so the
  7-method payload hash remains
  `3ef4f739f507df094c68e14ca22072ee6948172eee4046832b678aed7d23c44a`.
- The reevaluation arm `selection_wall_seconds` now excludes the already
  separately recorded R4 scoring time (`max(0.0, raw_reevaluation_elapsed -
  max(0.0, r4_pool_seconds))`), preventing duplicate accounting of R4 scorer
  delay.
- `_build_pipeline_two_layer_logging_section()` receives
  `baseline_selection_wall_seconds` separately, passes it only to the
  `baseline_top5` record (`r4_scoring_wall_seconds=0.0`, `r4_call_count=0`),
  keeps the reevaluation arm's `selection_wall_seconds` and
  `r4_scoring_wall_seconds`, and exposes both
  `baseline_selection_wall_seconds` and `selection_wall_seconds` in the
  `two_layer_logging` section.
- A guarded synthetic delayed-R4 test injects `time.sleep(0.05)` in the fake R4
  scorer and verifies `baseline_top5.selection_wall_seconds < 0.02`,
  `baseline_top5.selection_wall_seconds < initial.r4_scoring_wall_seconds`,
  `initial.r4_scoring_wall_seconds >= 0.05`, and
  `initial.selection_wall_seconds < initial.r4_scoring_wall_seconds`.
  Sample v8 includes `pr662_codex_05_independent_baseline_timing_sample`.
  `main_merged=false`, `real_runtime_verified=false`, `c3_satisfied=false`.
