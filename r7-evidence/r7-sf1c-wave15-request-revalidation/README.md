# Wave 15 SF-1C request revalidation

Status: **WAVE14_REQUEST_STALE_REVALIDATED**

This is a read-only revalidation of the frozen Wave 14 request package.
No Wave 14 evidence was modified and no execution was authorized.

## Frozen Wave 14 package

- Manifest: 6/6 files match.
- request-draft.json SHA-256: `c2abe5e0f6a3bbe0447b84d79f07e0fc8241e2a21c60244cd0a368ab40b87dbc`
- Source pins: 2/29 drifted from the frozen pins.
- Verification-tool pins: 1 drifted.
- Revalidation verifier expected exit: `1`.

  - betelgeuze_engine_v2/docking/external_real_scorer_entry.py: frozen `a804edbef9e4d8505173183f8a2be2d6856b0851fa22b49ddbf9b46805a8bb03` -> current `dfa8661956ddde6b59a278e484216f6cdbbfe744fc3d54946efe0f5f1000ad3a`
  - betelgeuze_engine_v2/docking/external_scoring_runner.py: frozen `a80b5863720e7736c0d115dfab4cc4c6fe8e9c02b09050f8a72a83f1f2d75fbb` -> current `49f48bfea6ef176a868290aa546a0820fba9d7b20f36d5f21aabadc5016517a0`

The frozen package is therefore retained unchanged but marked stale and
non-executable. Its embedded source pins cannot validate the current
Wave 15 worktree.

## Resolved Wave 15 controls

- Resolved Wave 14 execution-control defects: 8/8.
- Independent QA status: `complete`.
- P0-7 runtime-identity policy: `FIXED_SYNTHETIC_VERIFIED_PENDING_FINAL_REVIEW`.
- MAIN cross-parent ledger binding test file SHA-256: `6f1f69e65c6dd7c17ef62029ebc332f66e229fea2d86f47c41684464172edb78`.

The resolved control defects are synthetic-verified. They do not close
the remaining product data-contract blockers or authorize real scoring.

## Remaining blockers

- Wave 14 request blocker rows remaining: 16.
- Data-contract audit: 9 blockers and 1 integration gap remain unresolved.
- Product-value rows materialized: 0; scientifically validated rows: 0.

## Gates

| Gate | Value |
| --- | --- |
| sf1c_execution_controls | SYNTHETIC_VERIFIED_PENDING_FINAL_REVIEW |
| sf1c_execution_request | WAVE14_DRAFT_STALE_REVALIDATED |
| sf1c_real_scoring | NOT_AUTHORIZED |
| production | HOLD |
| cumulative_evaluator_calls | 104 |

## Evidence

- Revalidation report: `revalidation-report.json` (`329958497ddb86f75e52f8c7e11c7b69f50fe5a98b38a75b9030b68649b605d5`)
- Frozen package manifest: `../r7-sf1c-wave14-request/FILE-SHA.tsv`
- Independent QA report: `../r7-wave15-agent-c-independent-qa/verification-report.json`
- Data-contract report: `../r7-wave15-agent-a-data-contract/audit-report.json`

No real scoring was run. Cumulative evaluator count remains 104.
