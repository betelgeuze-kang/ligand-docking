# R7 Wave 3 independent verification (Agent C)

Scope: read-only independent QA for Wave 3. No product code, existing tests, or
Agent A/Agent B evidence was edited. No real CASF data was loaded, no real
scorer was instantiated or called, and no docking/scoring/minimisation was
performed. All runner reports in this bundle come from synthetic fixtures
(`tests/unit/r7_sf_wave3_fixtures.py`).

## Commands run

```bash
python3 -m pytest tests/unit/test_r7_independent_*.py \
  tests/integration/test_r7_independent_*.py -q
python3 r7-evidence/independent-review/wave3/inputs/generate_synthetic_reports.py
for f in runner-sf0-pass runner-sf0-cap runner-sf0-cancel \
         runner-sf1-plan runner-sf0-tampered; do
  python3 tools/r7/audit_r7_wave3_runner.py \
    --report "r7-evidence/independent-review/wave3/inputs/$f.json" \
    --json-out "r7-evidence/independent-review/wave3/audit-$f.json"
done
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/r7-1b7/FILE-SHA.tsv
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/r7-1b7-exec/FILE-SHA.tsv
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/r7-sf-wave3/FILE-SHA.tsv
python3 tools/r7/audit_r7_evidence_policy.py \
  --status-json r7-evidence/independent-review/wave3/policy-input-archive-status.json \
  --current-wave-dir r7-evidence/r7-1b7-exec \
  --current-wave-dir r7-evidence/r7-sf-wave3 \
  --current-wave-dir r7-evidence/independent-review/wave3
```

Additional commands and results are recorded in the JSON/log files in this
directory. The synthetic runner generator and reports were regenerated and
audited after the final runner change; passing reports audit exit 0 and the
tampered negative control exits 1 with `NON_SCORED_ROW_WITH_SCORE`.

## Results

### Independent tests

At final run: **452 passed in 11.72s** (unit + integration independent tests).
New Wave 3 files and focused counts:

- `tests/unit/test_r7_independent_wave3_scoring_runner.py`: 18 passed — approval
  validation (scope, window, digest, candidate set, binding, max-call cap),
  single-use claim, SF-0 happy path/cap/duplicate/cancellation, SF-1 plan-only
  preparation, blocked real-call boundary, binding/context/target mismatch
  failures, topology tampering, and denominator preservation.
- `tests/unit/test_r7_independent_wave3_runner_audit.py`: 12 passed — runner
  audit tool positive reports and tampered-report negative controls, including
  recomputed-digest summary mismatches, row removal, ledger tampering, SF-0
  planned requests, SF-1 real-call flags, malformed input, and CLI exit codes.
- `tests/unit/test_r7_independent_wave3_target_context.py`: 4 passed —
  per-target context creation yields distinct receptor/fingerprint identities;
  a loader returning another target's inputs is rejected; registering two
  contexts for one target is rejected; changing ligand/charge identity
  invalidates the inputs and is rejected by `assert_context_matches_inputs`.
- `tests/unit/test_r7_independent_evidence_policy.py`: 12 passed (added CLI
  override coverage for current-wave bundle lists).

### Synthetic runner reports and audit tool

`tools/r7/audit_r7_wave3_runner.py` (contract
`r7-independent-wave3-runner/1.0.0`) verifies report digest, approval binding
and scope, row/ledger consistency, summary counts and denominator arithmetic,
SF-0/SF-1 boundaries, and SF-1 call-plan consistency.

- `runner-sf0-pass.json`: 4 rows, 4 attempted, 4 scored, 0 real scorer calls,
  audit_ok true.
- `runner-sf0-cap.json`: max_calls=2, cap rows present, audit_ok true.
- `runner-sf0-cancel.json`: cancelled call accounted as FAILED/SCORE_FAILED,
  audit_ok true.
- `runner-sf1-plan.json`: 4 planned requests, no ledger entries, all real-call
  flags false, audit_ok true.
- `runner-sf0-tampered.json`: negative control with a score added to a
  cancelled row; audit_ok false (`NON_SCORED_ROW_WITH_SCORE`), exit 1.

### Manifest validation

- `r7-evidence/r7-1b7-exec/FILE-SHA.tsv`: 15/15 checked, 0 failures,
  audit_ok true.
- `r7-evidence/r7-sf-wave3/FILE-SHA.tsv`: 11/11 checked, 0 failures,
  audit_ok true.
- `r7-evidence/r7-1b7/FILE-SHA.tsv`: 16 checked, 10 OK, **6 HASH_MISMATCH**
  (`r7_selection_rules.py`, `run_coordinate_correspondence.py`,
  `test_r7_1b7_contract.py`, `test_r7_1b6_contract.py`,
  `docs/r7/R7-1B-REV7-CONTRACT.md`,
  `docs/r7/R7-1A3B-REV7-EXECUTION-REQUEST.md`). These are source files changed
  by the Wave 3 (REV7) implementation after the Wave 2 bundle was pinned; the
  new execution bundle `r7-1b7-exec` validates cleanly. See Finding 1.

### Evidence policy

`policy-audit-wave3.json` uses the provisional input
`policy-input-archive-status.json` in this directory. It reclassifies the
Wave 2 bundles `r7-1b7` and `r7-parallel-integration-w2` as
`HISTORICAL_SOURCE_DRIFT` (their pinned source changed during Wave 3) and
classifies `r7-1b7-exec`, `r7-sf-wave3`, and this independent bundle as
`CURRENT_VERIFIED`. Against the Wave 3 current-wave directories it reports
`audit_ok: true`, no violations, and no pending current-wave bundles.

For contrast, `policy-audit-wave3-shared-status.json` runs the same audit
against the shared `r7-evidence/archive-status.json` unchanged: it reports two
`CURRENT_MANIFEST_DRIFT` violations (`r7-1b7` and
`r7-parallel-integration-w2` are still marked `CURRENT_VERIFIED` although
their manifests no longer verify) plus the two current-wave manifest
failures. Updating the shared status file is outside Agent C's ownership.

## Findings

1. **Historical bundle source drift (process, expected after Wave 3 edits):**
   `r7-evidence/r7-1b7/FILE-SHA.tsv` has 6 hash mismatches against current
   source, and `r7-evidence/r7-parallel-integration-w2/FILE-SHA.tsv` has 12.
   `r7-1b7-exec` is the clean Wave 3 execution bundle (15/15). The shared
   archive status needs the Wave 3 status update by its owner; this is not a
   defect in the runner or selection logic.
2. **No product defect found in tested Wave 3 scoring-runner or target-context
   behavior:** all 18 independent runner tests and 4 target-context tests pass;
   SF-1 records zero call attempts and blocks every real-call request; SF-0
   reports zero real scorer calls; per-target contexts reject mixing and
   foreign inputs.
3. **Audit tool negative control works:** the tampered report is rejected,
   while the four untampered synthetic reports pass.
4. **Approval single-use behavior confirmed:** a successful SF-1 preparation
   consumes the approval before any calls; replay fails with `APPROVAL_REUSED`.

## Manifest note

`FILE-SHA.tsv` pins this README, the generator and input JSON files, the
per-report audit JSONs, the pytest log, and the current-wave status/policy
inputs recorded in this directory. Files generated after pinning
(`FILE-SHA.tsv` itself, `validate-wave3.json`, and any policy audit output
produced from the manifest) are excluded so the manifest remains self-
consistent.
