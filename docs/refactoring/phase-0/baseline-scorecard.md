# Baseline scorecard

Captured on 2026-12-20 against
`0f8c05c1f0a651be3a148f6a398cbc6f6c44378c` in the Phase 0-2 worktree.

| Check | Result |
| --- | --- |
| Repository tracked files | 22,445 |
| Python files | 6,801 |
| Test files (`test_*.py`) | 2,099 |
| Pytest collection | **16,726 tests collected**, exit 0, 58.88 s |
| Product capability matrix | 13 rows; 7/7 checks pass; 0 blockers |
| Engine v2 capability snapshot | 45 rows; 0 scientific validation; 41 internal reference execution rows |
| Unified facade snapshot | 58 rows; 50 accounting green; 0 scientific green; 0 execution grants; 5 bounded product claims |
| Open pull requests | 30 (22 draft, 8 non-draft) |
| Remote branches | 570 |
| Local workflow files | 151 |
| GitHub Actions workflow API | 266 |
| Targeted tests after Phase 2 edits | 38 passed (matrix, product CLI, capability surface, facade/golden) |

## What this scorecard does prove

- The repository is large but import/collection is healthy in the current
  environment.
- The capability registries can be read and normalized without running
  molecular or scoring code.
- The new facade preserves existing status and product CLI tests.

## What this scorecard does not prove

- No full test suite was run.
- No CI workflow was executed or re-run.
- No docking, MD, scoring, benchmark, model, or product execution was run.
- No scientific claim is promoted.
- The 151 vs 266 workflow discrepancy is not resolved.

## Reproduction

```bash
python3 -m pytest --collect-only -q -p no:cacheprovider
python3 -m pytest -q \
  tests/unit/test_product_capability_matrix.py \
  tests/unit/test_betelgeuze_product_cli.py \
  tests/unit/test_betelgeuze_product_capability_surface.py \
  tests/golden/test_betelgeuze_app_facade.py \
  -p no:cacheprovider
python3 -m betelgeuze_app.cli capabilities
```
