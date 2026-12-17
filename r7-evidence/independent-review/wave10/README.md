# R7 Wave 10 independent QA evidence

Agent C (Independent QA), 2026-12-15, worktree
`/home/betelgeuze/분자동역학/.worktrees/r6`.

Synthetic/static-only verification. No real CASF data was opened, no native
scorer was called, no docking/minimization/production run was performed, no
product source was modified by Agent C, and no commit/merge/push was performed.
Evaluator calls stayed at 104.

## Contents

| file | description |
| --- | --- |
| `FILE-SHA.tsv` | SHA-256 of QA-created/changed files, audited product/docs/tests, and stored evidence (not itself) |
| `audit-wave10.json` | Static/contract audit verification JSON from `tools/r7/audit_wave10_independent_qa.py --json-out ...` |
| `audit-wave10.stdout.txt` | Audit stdout capture (16/16 PASS, exit 0) |
| `pytest-wave10.txt` | Combined Wave-10 independent suite run log (identity + final-CLI matrix) |
| `ruff.txt` | `ruff check` and `ruff format --check` output for the QA files |
| `README.md` | Bundle contents and exact results |
| `NOTES.md` | Commands, findings, manifest validation result, residual risks |

## Exact results

- Identity suite: **12 passed** (2 benign torch tensor-copy warnings).
- Final-CLI suite: **11 passed**.
- Combined Wave-10 independent suite: **23 passed** (`pytest-wave10.txt`).
- Static audit: **16/16 PASS**, verdict PASS, exit 0
  (`audit-wave10.stdout.txt`, `audit-wave10.json`).
- Ruff: `All checks passed!` and `4 files already formatted` (`ruff.txt`).
- Manifest validation:
  `python3 tools/r7/validate_r7_evidence.py --manifest r7-evidence/independent-review/wave10/FILE-SHA.tsv`
  (result recorded in `NOTES.md`).

## Coverage summary

The final-CLI matrix covers artifact-only new-process SF-1B reentry after the
source CASF/stage directory is deleted; coordinate one-bit tamper; bond-order
tamper; formal-charge tamper; H-parent mapping tamper; same-atom-count ligand
candidate swap; same-atom-count receptor swap; reference-coordinate change;
genuine PARTIAL run and missing-artifact manifest rejection; and zero native
scorer calls in static and runtime checks. Identity-binding tests additionally
cover prepared-record vs `AllAtomSystem` coordinate/topology/charge/atom-order
equality, same-atom-count replacements, and common-reference coordinate
binding.

See `docs/r7/R7-INDEPENDENT-QA-WAVE10.md` for the full mapping and findings.
