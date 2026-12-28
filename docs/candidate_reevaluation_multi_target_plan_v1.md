# Candidate re-evaluation multi-target comparison plan v1.1

Status: planning document only. No new docking, retraining, or target
calibration is authorized by this plan.

## Purpose

Define how the opt-in candidate re-evaluation feature should be compared
across multiple targets without fitting the combination formula or tie
policy to any target. The combination policy is fixed in
`docs/candidate_reevaluation_policy_v1.md` and must not be target-specific.

## Preconditions

1. A target comparison starts only after the protocol gates applicable to
   that target are cleared by central validation.
2. The baseline run, candidate pool, R4 availability, and any failures are
   recorded with hashes and the complete candidate denominator.
3. Stored data are analyzed read-only. New docking requires separate
   authorization and is not part of this plan.
4. Missing R4 scores, invalid candidates, non-finite values, and errors are
   retained in the ledger; no target-specific replacement or imputation is
   allowed.

## Per-target comparison design

For each target, use the same predeclared variants:

1. `baseline-top5`: existing default behavior, no candidate re-evaluation.
2. `pool10-r4`: R4 on the first min(10, N) evaluated candidates, combined
   rank selection.
3. `pool20-r4`: R4 on the first min(20, N) evaluated candidates.
4. `all-r4`: R4 on all N evaluated candidates, without assuming N = 32.

### Same candidates and coordinate basis

- All variants of one target consume the same evaluated candidate list in
  the same existing evaluated order. They must not rerun search, reorder
  inputs, or use a different candidate set to construct a variant.
- Candidate identity is the existing stable `candidate_id` together with
  `proposal_index` (and conformer/worker/step metadata where present).
  Compare final selected IDs and before/after ranks by that identity, not
  by output order alone.
- R4 must score the coordinates produced by that same candidate evaluation
  and carried into the selected pose (the same coordinate array and
  preprocessing basis used by the baseline run). Record ligand/receptor
  hashes, pocket definition, coordinate basis/run ID, and a coordinate or
  pose hash if available. Do not mix poses from another run, re-minimized
  coordinates, symmetry-relabeled copies, or alternate pocket definitions
  into a variant.
- Pool size cuts the existing evaluated order only; it never changes the
  baseline reference order or coordinates. The baseline `top_k` reference
  and the original `top_k_cut` trace event stay unchanged.

### Quality criteria and reporting

- Record input/preparation validation, receptor/ligand/protocol hashes,
  pocket definition, candidate validity, finite base score, finite R4
  score, R4 confidence tier/applicability warning, and full R4 coverage
  status for every variant. `complete` requires every valid candidate in
  the selected pool to have a finite R4 score and a finite base score when
  used by the combined policy.
- Report per-target quality and data-availability limits before any pooled
  summary. R4 output is treated as an uncalibrated research score: do not
  present it as validated binding affinity, do not tune the formula, pool
  size, weights, or tie policy per target, and keep R4 runtime availability
  separate from stored-data availability.

### Pose-level metrics (predeclared)

- When a target has an independently held reference structure and a defined
  ligand atom mapping, report pose geometry without mixing it into the
  candidate selection:
  - **Top-1 / top-5 pose quality**: symmetry-corrected heavy-atom ligand
    RMSD to the reference for the output pose at rank 1 and the best of the
    output top-5; report median and minimum, plus success counts at 2.0 A
    and 3.0 A. If symmetry mapping is not uniquely defined, report the
    ambiguity rather than selecting a mapping after seeing the score.
  - **Pose preservation**: RMSD between the same candidate's coordinates
    before and after any re-evaluation (expected zero: R4 must not move
    coordinates), and the fraction of baseline top-5 poses retained in the
    combined top-5.
  - **Contact/pocket consistency**: per-pose contact-residue overlap with
    the reference/pocket definition (reported as counts, not used to tune
    weights), plus the existing interaction analyzer output and clash/
    validity flags. Do not replace an invalid pose with a lower-ranked pose
    to improve a metric.
  - **Ranking quality**: if a reference pose ranking is available, top-1/
    top-5 RMSD and, when N is large enough, Spearman/Kendall correlation
    between final rank and reference RMSD. Report N and the reference
    provenance; do not claim calibration from a small or retrospective set.
- Score and pose metrics are reported separately. The combined rank formula
  uses only baseline and R4 ranks; pose metrics are evaluation endpoints,
  never selection inputs. Every target/variant keeps failed, invalid,
  unselected, and UNKNOWN cases in its declared denominator.

### Failure handling

- Offline variants are evaluated on the stored candidate records only. If
  R4 was computed only for the baseline top-5 and candidate rows below that
  are not reconstructable from the stored fields, mark the larger-pool
  comparison `unavailable` (or report the exact partial coverage) rather
  than impute or infer scores.
- Missing R4 runtime, partial/missing R4 results, non-finite base or R4
  scores, duplicate candidate IDs, invalid ledgers, or a model absent state
  must fail closed: do not adopt an incomplete combined ranking, preserve
  the original baseline selection, record the failure and shortfall, and
  keep the affected candidates in the denominator. A failed component is
  reported as failed even when the original output is preserved.
- Failed targets, failed variants, invalid candidates, shortfalls, and
  UNKNOWN cases remain in the aggregate denominator. Never drop them, fill
  missing entries with a default, or rescue them by selecting invalid or
  unscored candidates. Offline unavailable is not a zero-score result.

Each variant must report N, the pool size actually used, R4 coverage
(complete/partial/unavailable/no_valid_candidates), selected and rejected
candidate IDs, before/after baseline rank, base/R4/combined scores,
shortfalls, and R4/selection timing. The final output remains at most
`top_k` candidates. The combination formula remains
`(baseline_rank + r4_rank) / 2.0`, with the documented tie policy.

## Aggregation and reporting

- Keep target-level results separate before pooling.
- Report denominators and failures alongside any pooled comparison; do not
  drop failed targets, invalid candidates, or UNKNOWN cases.
- Compare variants by predeclared metrics only: baseline-vs-combined
  selection changes, coverage/shortfalls, and end-to-end cost. Do not tune
  pool size, weights, or tie handling on the evaluation target.
- Report R4 availability and data shortage separately from the pipeline
  implementation result.
- If a target lacks R4 scores below top-5, report the pool comparison as
  unavailable for that target rather than extrapolating.

## Execution boundary

This document is a plan and does not authorize real molecular docking,
R4.1 training, independent evaluation, sealing, or deployment. The current
implementation is verified with synthetic tests only; the stored 4PCI
evidence is used only for an offline availability audit.
