# R7 Wave 4 independent QA (Agent C)

Date: 2026-12-15. Worktree: `.worktrees/r6`.

## Constraints respected

- No product code (`betelgeuze_engine_v2/`), Agent A/B production scripts, or
  `r7-evidence/archive-status.json` was modified. No commit, merge, or push.
- No real CASF input was loaded or deserialized, no coordinates were read, and
  no real scorer was instantiated or called. All ledger and approval tests use
  synthetic methanol fixtures and temporary directories.
- The real REV7 audit is read-only over stored
  `run-r7-1a3b-rev7-001.rows.tsv` and `run-r7-1a3b-rev7-001.json`.

## Deliverables

| Path | Purpose |
| --- | --- |
| `tests/unit/test_r7_independent_wave4_ledger.py` | 17 adversarial persistent-ledger tests |
| `tests/unit/test_r7_independent_wave4_approval_bypass.py` | 29 approval-bypass blocking tests |
| `tests/unit/test_r7_independent_wave4_population_audit.py` | 41 synthetic + tamper tests for the population auditor |
| `tools/r7/audit_r7_rev7_population.py` | Independent read-only REV7 population/contract auditor |
| `r7-evidence/independent-review/wave4/` | README, logs, actual-run audit JSON, `FILE-SHA.tsv` |

## Test results

- Full independent suite (`tests/unit/test_r7_independent_*.py` and
  `tests/integration/test_r7_independent_*.py`): **539 passed in 12.79s**.
  Log: `r7-evidence/independent-review/wave4/pytest-independent-wave4.log`.
- New Wave 4 files: **87 passed in 2.22s** (17 + 29 + 41).
  Log: `r7-evidence/independent-review/wave4/pytest-wave4-new-tests.log`.
- Ruff on the audit tool and three new test files: **All checks passed!**
  Log: `r7-evidence/independent-review/wave4/ruff-wave4.log`.

### Ledger coverage (`test_r7_independent_wave4_ledger.py`)

Replay after simulated process restart (new ledger object over the same root),
single-use approval claim, concurrent claim race (one winner among 6 threads),
concurrent reservation race against `max_calls`, fsync/atomic-replace
durability of claims and results, partial claim write left durable without
allowing replay, unwritable root via chmod 0500, unusable `claims` path,
reservation ordering verified inside the mock scorer, explicit states
`started`/`completed`/`failed`/`not_run`, failure classes
`FAILED_PRE_CALL`/`FAILED_CALL`/`FAILED_PERSISTENCE`, atomic publish with old
result preserved on replace failure, partial result rows preserved and
reload-verified, corrupted ledger/result records failing closed.

### Approval bypass coverage (`test_r7_independent_wave4_approval_bypass.py`)

Missing or malformed approval artifacts raise at `run_sf0`, `prepare_sf1`,
`verify_scoring_run_approval`, and `attempt_real_scorer_call`; every tamper
field (contract, ids, digests, scope, binding, run/entry, timestamps, batch) is
rejected; expiry/future timestamps, batch/backend rebinding, scope mismatch,
and cross-entry/cross-run reuse are rejected; SF-1 without reviewer facts is
rejected before approval consumption; the real-scorer attempt path
unconditionally raises `RealScorerCallBlockedError` (or `TypeError` for
malformed requests). In every rejection case the mock scorer call count
remains 0 and the unused approval is not consumed.

### Population auditor (`tools/r7/audit_r7_rev7_population.py`)

Static checks over the stored TSV + run JSON: independent row count,
eligibility denominator, per-target funnel, PRIMARY invariants (pinned complex
and freeze SHAs, contract IDs, literal `exhaustive="true"`, `visited == total`,
role PASS, `SUBSET_VERIFIED`, no `LEGACY_DIAGNOSTIC`, 4ivc = 71
`COPY_EQUIVALENCE_UNVERIFIED`), distribution summaries (graph scope, mapping
gap, docking/aligned RMSD, pocket subset), and tamper rejection
(coordinate/status/eligibility/contract/row-removal/duplicate/header/run-record
edits). The tool imports no CASF loader and no scorer; a test enforces this.

## Actual REV7 run audit

Inputs:

- `r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.rows.tsv`
  SHA-256 `0a8d7bc279d3129264aaaf34804af134f5e0c1a11195411e0ef1bacaedea891a`
- `r7-evidence/r7-1a3b-rev7/run-r7-1a3b-rev7-001.json`
  SHA-256 `9a8429a84916ca5de6dc762441881ed956e0047377fcca6bf290f86f5a8c2c19`

Outcome: `audit_ok: true`, all 14 check groups true, findings empty, exit 0.
Full JSON: `r7-evidence/independent-review/wave4/audit-actual-rev7.json`.

- 370 rows: 360 `numbered_candidate`, 10 `ligand_alias`.
- Eligibility counts sum to 370: `PRIMARY` 135,
  `SENSITIVITY_MAPPING_AMBIGUOUS` 126, `UNIQUENESS_UNVERIFIED` 28,
  `COPY_EQUIVALENCE_UNVERIFIED` 71, `EXCLUDED_REFERENCE_ALIAS` 10,
  `LEGACY_DIAGNOSTIC` 0. Denominator accounted 370/370.
- All 135 PRIMARY rows satisfy the independent contract and pin checks; 4ivc
  has 71 numbered `COPY_EQUIVALENCE_UNVERIFIED` rows; run record status is
  `COMPLETED_WITH_FAILURES`.

Per-target recomputation (Original = all rows, Unique = numbered candidates;
Unverified = `UNIQUENESS_UNVERIFIED` + `COPY_EQUIVALENCE_UNVERIFIED`):

| target | Original | Unique | Primary | Sensitivity | Unverified | Excluded | Failed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1gpk | 66 | 64 | 64 | 0 | 0 | 0 | 0 |
| 2xb8 | 71 | 69 | 0 | 48 | 21 | 0 | 70 |
| 3b27 | 73 | 71 | 71 | 0 | 0 | 0 | 0 |
| 3uo4 | 87 | 85 | 0 | 78 | 7 | 0 | 0 |
| 4ivc | 73 | 71 | 0 | 0 | 71 | 0 | 0 |
| **total** | **370** | **360** | **135** | **126** | **99** | **0** | **70** |

## Findings

- **F1 (product defect, low severity, fail-closed):** when
  `<ledger-root>/claims` is a regular file, `claim_approval` raises
  `APPROVAL_REUSED` instead of `FAILED_PERSISTENCE`.
  `_write_exclusive_json` re-raises `FileExistsError` from
  `path.parent.mkdir(...)`, and `claim_approval` maps every
  `FileExistsError` to `APPROVAL_REUSED`. No scorer is called and the approval
  remains unconsumed, but operators would misread a storage fault as approval
  replay. Repro: `tests/unit/test_r7_independent_wave4_ledger.py:282`
  (`test_unusable_claims_directory_rejects_before_any_scorer_call`). Product
  code was not modified; the test asserts the observed code and documents the
  mismatch.
- **O1 (confirmed, already documented):** 231 of 370 rows record
  `exhaustive="true"` with `visited != total` (86 numbered PASS, 71 4ivc
  `AMBIGUOUS`, 68 numbered `FAILED`, 6 aliases). All 135 PRIMARY rows satisfy
  `visited == total > 0`. This matches
  `docs/r7/R7-1A3B-REV7-RESULT.md:171`; the selection rules downgrade 28 rows
  to `UNIQUENESS_UNVERIFIED`. Not a new defect and no population was changed.

No other defects, approval bypasses, or audit mismatches were found.

## Open items

- None for Wave 4 independent QA. Agent B's persistent-ledger API was present
  at final test time and all tests target the module's actual API. The
  evidence manifest is validated via
  `python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/independent-review/wave4/FILE-SHA.tsv`.
