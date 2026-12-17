# R7 Wave 5 independent QA evidence (Agent C)

Date: 2026-12-15 (revised after Agent B's F6/F7/F8 fixes). Worktree: `.worktrees/r6`.

- `pytest-wave5.log`: `python3 -m pytest -q tests/unit/test_r7_independent_wave5_*.py`
  → 105 passed, 1 skipped (legacy 35-column stored REV7 rows, finding F10).
  The former strict xfails for F6×4, F7, F8 were promoted to explicit
  regression assertions and now pass after Agent B's fixes; no xfail remains.
- `audit-wave5.json`: static scoring-readiness audit of Agent B's
  `external_real_scorer_entry.py` (sha256 `fdf79bdfd4111ed9e1bf39d2224e1ce8b88ce76569aa665bd77198989b0b72a9`),
  verdict PASS, 10/10 checks.
- `audit_wave5_scoring_readiness.py`: copy of `tools/r7/audit_wave5_scoring_readiness.py`
  as executed.
- Integration regression (10:41): Agent A expanded the TSV writer contract
  `ROW_COLUMNS` 35 -> 40 (five `r7-correspondence` counter columns). Two owned
  Wave 3 tests were updated from hard-coded 35 to `len(runner.ROW_COLUMNS)`
  (header length and every row length equal), legacy 35-column read
  compatibility unchanged; `test_r7_independent_wave3_execution.py` -> 8 passed.
  The pytest log includes this rerun.
- `FILE-SHA.tsv`: sha256 manifest over this evidence, the Wave 5 doc, tests
  (including the updated Wave 3 execution test), and audit tool.

Findings and statistical limitations: `docs/r7/R7-INDEPENDENT-QA-WAVE5.md`.
