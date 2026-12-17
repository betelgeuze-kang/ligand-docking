# R7 Wave 8 independent QA evidence

Agent C (Independent QA), 2026-12-15, worktree
`/home/betelgeuze/분자동역학/.worktrees/r6`.

All work is synthetic/static-only: no real CASF file was read, no scorer was
called, no minimization/docking was run, no production default was changed, and
no commit/merge/push was performed. Evaluator calls stayed at 104.

## Contents

| file | description |
| --- | --- |
| `FILE-SHA.tsv` | SHA-256 of every QA-created/changed file, product files under review, and evidence files (not itself) |
| `audit-wave8.json` | Static/contract audit output from `tools/r7/audit_wave8_sf1a_execution.py` |
| `audit-wave8.stdout.txt` | Audit stdout capture |
| `pytest-wave8.txt` | `python3 -m pytest -q tests/unit/test_r7_independent_wave8_sf1a_cli.py tests/unit/test_r7_independent_wave8_boundaries.py` → 32 passed |
| `pytest-wave7-regression.txt` | Wave 7 independent + 1gpk regression files → 222 passed |
| `pytest-combined.txt` | All Wave 8 + Wave 7 independent + 1gpk relevant files → 254 passed |
| `ruff.txt` | `ruff check` and `ruff format --check` on the four QA files |

## Verification

- Wave 8 independent suite: 32 passed (28 subprocess CLI tests, 4 boundary tests).
- Wave 7 / 1gpk regression: 222 passed, including the migrated
  `tests/unit/test_r7_independent_wave7_candidates.py` (33).
- Combined Wave 8 + Wave 7/1gpk relevant suite: 254 passed.
- Audit: PASS 30/30, exit 0.
- Ruff: all checks passed; 4 files already formatted.
- Manifest: validated with
  `python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/independent-review/wave8/FILE-SHA.tsv`.

## Key findings

1. Runner bug found and fixed by Agent B: synthetic approval preflight failed
   `REV7_MAPPING_SHA_MISMATCH` because candidate-set revalidation ran outside
   `_synthetic_anchor_scope`; now wrapped at
   `r7_1gpk_preparation_runner.py:1118`.
2. CLI normalizes candidate list/order/duplicate/not-approved errors to
   `APPROVAL_INVALID`; runner keeps specific `CANDIDATE_*` codes.
3. Wave 7 independent candidate tests were migrated to the Wave 8 approval
   schema (PENDING default, nonce/message/claim/timestamps/source pins) and
   Wave 8 stop-policy/result contract. This was a test-side migration only; no
   product file was modified.
4. `--synthetic-qa` is an explicit QA-only seam; default path retains all frozen
   SHA anchors. See `docs/r7/R7-INDEPENDENT-QA-WAVE8.md` for residual limits
   (static-only coverage, no OS process abort/true timeout test).
