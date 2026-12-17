# Wave 2 independent QA evidence (Agent C)

This directory contains read-only QA outputs for Wave 2. No product code,
existing tests, or Agent A/B evidence was modified. No real CASF data was
opened or deserialized; no real scorer was constructed or called; no docking,
scoring, activation, or minimisation ran. The bundle was re-finalized after
Wave 2 integration (Agent A REV7 fixes, Agent B Wave 2 modules, and MAIN's
lint-only changes).

The Wave 2 bundle is intentionally separate from the Wave 1 bundle in
`r7-evidence/independent-review/`. Historical bundles (`r7-evidence/r7-1a2`,
`r7-1a3b`, `r7-1b`, `r7-1b-rev2`, `r7-1b-rev3`, `r7-1b-rev4`, `r7-1b5`) were
audited read-only and not rewritten.

## Commands run

```bash
python3 -m pytest tests/unit/test_r7_independent_*.py \
  tests/integration/test_r7_independent_*.py -q
# 404 passed in 4.28s

python3 tools/r7/audit_r7_performance.py \
  --ranks r7-evidence/independent-review/wave2/inputs/performance-ranks.tsv \
  --targets r7-evidence/independent-review/wave2/inputs/performance-targets.txt \
  --denominators r7-evidence/independent-review/wave2/inputs/performance-denominators.tsv \
  --inversions-original r7-evidence/independent-review/wave2/inputs/performance-ranks.tsv \
  --inversions-successor r7-evidence/independent-review/wave2/inputs/performance-successor.tsv \
  --allow-missing-targets \
  --json-out r7-evidence/independent-review/wave2/performance-synthetic.json

python3 tools/r7/audit_r7_performance.py \
  --targets r7-evidence/independent-review/wave2/inputs/population-targets.txt \
  --population r7-evidence/independent-review/wave2/inputs/population-cost.tsv \
  --call-cap 64 \
  --json-out r7-evidence/independent-review/wave2/population-cost.json

python3 tools/r7/audit_r7_rows.py \
  --rows r7-evidence/r7-1b5/eligibility.rows.tsv \
  --json-out r7-evidence/independent-review/wave2/rows-r7-1b5_eligibility.json
python3 tools/r7/audit_r7_rows.py \
  --rows r7-evidence/r7-1b6/verification.rows.tsv \
  --json-out r7-evidence/independent-review/wave2/rows-r7-1b6_verification.json

python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/r7-1b5/FILE-SHA.tsv --root . \
  --reproduce-dir r7-evidence/r7-1b5 \
  --json-out r7-evidence/independent-review/wave2/validate-r7-1b5.json
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/r7-1b6/FILE-SHA.tsv --root . \
  --json-out r7-evidence/independent-review/wave2/validate-r7-1b6.json
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/r7-1b7/FILE-SHA.tsv --root . \
  --json-out r7-evidence/independent-review/wave2/validate-r7-1b7.json
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/independent-review/FILE-SHA.tsv --root . \
  --json-out r7-evidence/independent-review/wave2/validate-independent-review-wave1.json
```

## Results

### Independent test suite

`404 passed` in `logs/pytest-wave2.log`:

- correspondence contract: 32
- selection rules: 82
- context integrity: 17
- REV7 identity/pin: 11
- scoring input/batch seam: 43
- scoring ingestion seam (new): 23
- scoring connector seam (new): 23
- failure accounting integration: 7
- audit tools: metrics 45, performance 35, rows 38, evidence validator 37,
  evidence policy 11

The ingestion and connector tests use `pytest.importorskip` so they skip
cleanly if those Agent B modules are absent; both modules are present in this
checkout and the tests run.

### Performance metrics (synthetic table)

`performance-synthetic.json`: `audit_ok=true`, contract
`r7-independent-performance/1.0.0`.

- Top-1 macro accuracy 0.20 (1/5 declared targets); Top-5 macro 0.60 (3/5).
- Top-1 slot micro 0.25; Top-5 slot micro 0.454545... (macro and slot
  denominators kept separate).
- Candidate micro 5/11 = 0.454545...
- T5 has zero valid candidates; T2 is all-fail; both remain declared in the
  denominators. The zero-candidate inversion target reports rate `null`.
- Inversions: 11 candidate pairs, 3 inversions, rate 3/11 = 0.272727...;
  Top-1 selection changes 3/5; ties are resolved by `(rank, proposal_index,
  candidate_id)`, never `native_rmsd`.
- Readers report `complete=false` because declared T5 has no input rows; the
  explicit `--allow-missing-targets` flag makes the fixture's audit exit 0
  while still exposing `missing_targets=["T5"]`.
- Denominator aggregate: attempted 12, scored 11, failed 1, ineligible 0,
  not_attempted 0, total 12; consistent.

`population-cost.json`: `audit_ok=true`; 360 numbered candidates across the
five targets, 320 scorer calls under the 64-call cap, 40 overflow calls;
targets over cap: `2xb8`, `3b27`, `3uo4`, `4ivc` (1gpk stays at 64).

### Rows audits

- `rows-r7-1b5_eligibility.json`: `audit_ok=true`, 0 violations, 370 rows
  (360 numbered candidates + 10 ligand aliases; legacy blank contracts).
- `rows-r7-1b6_verification.json`: `audit_ok=true`, 0 violations, 1 synthetic
  row under `r7-1b6-correspondence/1.0.0`.

### Manifest verification and reproduction

- `validate-r7-1b7.json`: manifest 16/16 OK, `audit_ok=true`.
- `validate-independent-review-wave1.json`: 44/44 OK (Wave 1 bundle unchanged).
- `validate-r7-1b5.json`: 21 checked, 15 OK, 6 `HASH_MISMATCH` (expected
  historical drift: correspondence contract, selection rules, runner,
  test_r7_1b3, test_r7_1b_selection_rules, test_r7_1b4_runner_contract).
  Reproduction: `eligibility.rows.tsv` MATCH (0 mismatches); `summary.json`
  MISMATCH in 3 fields (`contract`: stored 1b5 selection / recomputed 1b7;
  `correspondence_contract`: stored 1b5 / recomputed 1b7;
  `frame_evidence_contract`: absent / recomputed r7-1b6-frame-evidence).
- `validate-r7-1b6.json`: 14 checked, 7 OK, 7 `HASH_MISMATCH` (historical
  drift). There is no `summary.json` or `eligibility.rows.tsv` in that bundle,
  so no reproduction check is run (`reproduction: []`).
- `validate-r7-1b5.json` and `validate-r7-1b6.json` are therefore
  `audit_ok=false` only for historical drift / missing reproduction artifacts;
  no current Wave 2 manifest is affected.

### Evidence policy

`evidence-policy.json` audits `r7-evidence/archive-status.json` against the
root and locates the current Wave bundles. `r7-1b7` (16/16), Agent B's
`r7-sf-wave2` (4/4), and this independent Wave 2 bundle (24/24) verify
cleanly; the historical drift entries are allowed by the policy and not
re-pinned. At this run `r7-evidence/r7-parallel-integration-w2` existed with
only `tests.log` and no `FILE-SHA.tsv`, so the policy audit reports exactly
one violation, `MISSING_CURRENT_WAVE_MANIFEST` for that MAIN bundle. This
bundle cannot repair another owner's manifest; re-run the policy audit once
MAIN pins its bundle and writes `r7-evidence/r7-parallel-integration-w2/FILE-SHA.tsv`.

## Manifest note

`FILE-SHA.tsv` lists the inputs, logs, JSON outputs, and this README that
existed when the bundle was pinned. The following files are generated after
pinning, so they are intentionally not listed in the manifest:
`FILE-SHA.tsv` itself, `evidence-policy.json`, and `validate-wave2.json`.
`validate-wave2.json` is the validator's report over the final manifest.
