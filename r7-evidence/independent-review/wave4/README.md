# R7 Wave 4 independent verification (Agent C)

Scope: read-only independent QA for Wave 4. No product code, Agent A/B
production scripts, or `r7-evidence/archive-status.json` was edited. No real
CASF input was loaded or deserialized, no coordinates were read, and no real
scorer was instantiated or called. Persistent-ledger and approval-bypass tests
use only the synthetic methanol fixtures in
`tests/unit/r7_sf_wave3_fixtures.py` and temporary directories. The audit of
the real REV7 run is strictly static over already-stored TSV/JSON files.

## Commands run

```bash
python3 -m pytest -q tests/unit/test_r7_independent_*.py \
  tests/integration/test_r7_independent_*.py
python3 -m pytest -q \
  tests/unit/test_r7_independent_wave4_ledger.py \
  tests/unit/test_r7_independent_wave4_approval_bypass.py \
  tests/unit/test_r7_independent_wave4_population_audit.py
python3 tools/r7/audit_r7_rev7_population.py \
  --rows r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv \
  --run-json r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.json \
  --json-out r7-evidence/independent-review/wave4/audit-actual-rev7.json
python3 -m ruff check \
  tools/r7/audit_r7_rev7_population.py \
  tests/unit/test_r7_independent_wave4_ledger.py \
  tests/unit/test_r7_independent_wave4_approval_bypass.py \
  tests/unit/test_r7_independent_wave4_population_audit.py
python3 tools/r7/validate_r7_evidence.py \
  --manifest r7-evidence/independent-review/wave4/FILE-SHA.tsv
```

Logs are in this directory: `pytest-independent-wave4.log`,
`pytest-wave4-new-tests.log`, `audit-actual-rev7.stdout.log`,
`audit-actual-rev7.stderr.log`, `ruff-wave4.log`.

## Results

### Independent tests

- Full independent suite (unit + integration): **539 passed in 12.79s**
  (`pytest-independent-wave4.log`).
- New Wave 4 files: **87 passed in 2.22s**
  (`pytest-wave4-new-tests.log`):
  - `tests/unit/test_r7_independent_wave4_ledger.py`: 17 passed —
    persistent-ledger replay after simulated restart, single-use approval claim
    across restarts, concurrent claim race (6 threads, one winner), concurrent
    reservation race against `max_calls` (8 threads, 3 wins, `CALL_CAP_EXCEEDED`
    for the rest), claim/result durability via fsync and atomic replace,
    partial claim write left durable (no approval replay), unwritable root /
    unusable claims path rejection before any scorer call, reservation ordering
    observed at score time, states `started`/`completed`/`failed`/`not_run`,
    `FAILED_PRE_CALL`/`FAILED_CALL`/`FAILED_PERSISTENCE` accounting, partial
    result preservation and reload verification, corrupted-record fail-closed
    behavior.
  - `tests/unit/test_r7_independent_wave4_approval_bypass.py`: 29 passed —
    missing/malformed approval rejected at `run_sf0`, `prepare_sf1`,
    `verify_scoring_run_approval`, and `attempt_real_scorer_call` (all raise,
    mock scorer call count 0); tampering of every approval field rejected
    (digest/contract); expired/not-yet-valid/scope-mismatch/batch/backend
    rebound/cross-run reuse rejected without consuming the approval; SF-1
    without reviewer facts rejected before approval claim; real-scorer boundary
    unconditionally raises `RealScorerCallBlockedError`.
  - `tests/unit/test_r7_independent_wave4_population_audit.py`: 41 passed —
    synthetic population TSV/JSON audits, independent denominator and
    per-target funnel recomputation, distribution checks, tamper negative
    controls (coordinate/status/eligibility/contract/row removal/duplicate
    file/header/run-record), CLI exit codes, and a static check that the audit
    tool imports no CASF loader or scorer.
- Ruff: `All checks passed!` (`ruff-wave4.log`).

### Actual REV7 run audit (read-only, no CASF reload)

Inputs:
- `r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv`
  SHA-256 `0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a`
- `r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.json`
  SHA-256 `9a8429a84916ca5de6dc762441881ed956e0047377fcca6bf290f86f5a8c2c19`

Result: `audit_ok: true`, all 14 check groups true, no findings, exit code 0
(`audit-actual-rev7.json`). Independent recomputation:

- Rows: 370; role counts: 360 `numbered_candidate`, 10 `ligand_alias`.
- Eligibility counts sum to 370: `PRIMARY` 135,
  `SENSITIVITY_MAPPING_AMBIGUOUS` 126, `UNIQUENESS_UNVERIFIED` 28,
  `COPY_EQUIVALENCE_UNVERIFIED` 71, `EXCLUDED_REFERENCE_ALIAS` 10;
  `LEGACY_DIAGNOSTIC` 0. Denominator ok (accounted 370/370, unaccounted 0).
- All 135 PRIMARY rows pass independent checks: role `numbered_candidate`,
  status `PASS`, literal `exhaustive="true"`, `visited == total > 0`,
  `pocket_status == SUBSET_VERIFIED`, approved target complex SHA, approved
  freeze SHA `a86603af...`, contract IDs
  `r7-1b7-correspondence/1.0.0`, `r7-1b6-frame-evidence/1.0.0`,
  `r7-1b7-selection-rules/1.0.0`, `r7-1b7-run/3.1.0`.
- 4ivc: 71 numbered rows, all `COPY_EQUIVALENCE_UNVERIFIED` (plus 2 reference
  aliases); no LEGACY_DIAGNOSTIC anywhere.
- Run-record cross-check (`r7-1b7-run/3.1.0`) ok; status
  `COMPLETED_WITH_FAILURES`.

Per-target recomputation (Original = all target rows, Unique = numbered
candidates; Unverified combines `UNIQUENESS_UNVERIFIED` and
`COPY_EQUIVALENCE_UNVERIFIED`; Excluded = non-alias exclusion buckets):

| target | Original | Unique | Primary | Sensitivity | Unverified | Excluded | Failed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1gpk | 66 | 64 | 64 | 0 | 0 | 0 | 0 |
| 2xb8 | 71 | 69 | 0 | 48 | 21 | 0 | 70 |
| 3b27 | 73 | 71 | 71 | 0 | 0 | 0 | 0 |
| 3uo4 | 87 | 85 | 0 | 78 | 7 | 0 | 0 |
| 4ivc | 73 | 71 | 0 | 0 | 71 | 0 | 0 |
| **total** | **370** | **360** | **135** | **126** | **99** | **0** | **70** |

All five targets satisfy the funnel identity
`unique = primary + sensitivity + unverified + excluded + legacy`.

### Findings / observations

- **F1 (product defect, low severity, fail-closed):** if
  `<ledger-root>/claims` exists as a regular file, `claim_approval` raises
  `APPROVAL_REUSED` instead of `FAILED_PERSISTENCE`. `_write_exclusive_json`
  re-raises `FileExistsError` from `path.parent.mkdir(...)`, and
  `claim_approval` maps every `FileExistsError` to `APPROVAL_REUSED`. No scorer
  call occurs and the approval remains unconsumed, so security is not bypassed,
  but the error code misreports a storage fault as replay. Reproduced by
  `tests/unit/test_r7_independent_wave4_ledger.py:282`
  (`test_unusable_claims_directory_rejects_before_any_scorer_call`); the test
  asserts the observed rejection code and records the mismatch. Product code
  was not modified.
- **O1 (confirmed, already documented):** 231 of 370 rows have
  `exhaustive="true"` while `visited != total`; all 231 are non-PRIMARY
  (86 numbered PASS rows with ambiguity/unverified evidence, 71 4ivc
  `AMBIGUOUS` rows, 68 numbered `FAILED` rows, 6 aliases). All 135 PRIMARY rows
  satisfy `visited == total > 0`. This matches the known note in
  `docs/r7/R7-1A3B-REV7-RESULT.md:171`; the selection rules downgrade 28 rows
  to `UNIQUENESS_UNVERIFIED`. No code or population was changed.
- No other defects, bypasses, or audit mismatches were found. The concurrent
  Agent B persistent-ledger API was present at test time; all tests target the
  API actually present in
  `betelgeuze_engine_v2/docking/external_scoring_runner.py`.
