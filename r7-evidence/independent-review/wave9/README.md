# R7 Wave 9 independent QA evidence

Agent C (Independent QA), 2026-12-15, worktree
`/home/betelgeuze/분자동역학/.worktrees/r6`.

Synthetic/static-only verification. No real CASF data was read, no
`NativeScorerV1` was called, no minimization/docking was run, no product code
was modified by Agent C, and no commit/merge/push was performed. Evaluator
calls stayed at 104.

## Contents

| file | description |
| --- | --- |
| `FILE-SHA.tsv` | SHA-256 of QA-created/changed files, product files/docs/tests under review, and stored evidence (not itself) |
| `audit-wave9.json` | Static/contract audit output from `tools/r7/audit_wave9_independent_qa.py` |
| `audit-wave9.stdout.txt` | Audit stdout capture (19/19 PASS, exit 0) |
| `pytest-wave9.txt` | Wave 9 independent suite: loader, mapping, non-QA boundaries, CLI e2e, preservation |
| `pytest-wave8-regression.txt` | Migrated Wave 8 independent CLI suite |
| `pytest-combined.txt` | Wave 9 independent + migrated Wave 8 independent |
| `ruff.txt` | `ruff check` and `ruff format --check` on the QA files |
| `NOTES.md` | Commands, observations and residual risks |

## Exact results

- Wave 9 independent suite: **47 passed** (`pytest-wave9.txt`).
- Migrated Wave 8 independent CLI suite: **28 passed**
  (`pytest-wave8-regression.txt`).
- Combined independent suite: **75 passed** (`pytest-combined.txt`).
- Static audit: **19/19 PASS**, exit 0.
- Ruff: `All checks passed!` and `8 files already formatted`.
- Manifest validation:
  `python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/independent-review/wave9/FILE-SHA.tsv`
  (result recorded in `NOTES.md`).

## Coverage summary

The tests cover the review counterexamples: extensionless frozen filenames and
`.pickle`-only rejection; distinct REV7 digest vs reference-mapping artifact
byte SHA (both swap directions and equality rejected); RDKit runtime identity
mismatch; unavailable bwrap before input read; RLIMIT_AS application failure
before input load; reduced `--wall-seconds` process-group kill with preserved
partial ledger, `NOT_RUN` candidates and no retry; claim reuse and non-empty
output refusal; 37-atom explicit-H preservation; zero SF-1B/SF-1C/proposal/
scorer calls; and non-QA pre-execution refusals without `--synthetic-qa`.

See `docs/r7/R7-INDEPENDENT-QA-WAVE9.md` for the full mapping and findings.
