# Phase 0 - baseline and boundary inventory

Gate 0 is a discovery gate. It establishes a single base, inventories what
exists, and records what must be preserved before any facade or package move.

| Deliverable | File | Result |
| --- | --- | --- |
| Canonical base | [`canonical-base.md`](canonical-base.md) | fixed at `0f8c05c1...` |
| Surface inventory | [`surface-inventory.md`](surface-inventory.md) | 22,445 tracked files; 58 capabilities |
| Entrypoint map | [`entrypoint-dependency-map.md`](entrypoint-dependency-map.md) | product, Engine v2, API, and facade paths mapped |
| Evidence catalog | [`evidence-asset-catalog.md`](evidence-asset-catalog.md) | contract-bearing assets catalogued |
| Baseline scorecard | [`baseline-scorecard.md`](baseline-scorecard.md) | 16,726 tests collected; targeted tests pass |
| Branch/PR disposition | [`branch-pr-disposition.csv`](branch-pr-disposition.csv) | 570 branch rows |
| Open PR disposition | [`open-pr-disposition.csv`](open-pr-disposition.csv) | 30 open PR rows |
| Gate report | [`gate-report.md`](gate-report.md) | PASS with owner decisions open |

## Fixed observations

- 22,445 tracked files; 6,801 Python files; 2,099 test files.
- 16,726 tests were collected in 58.88 seconds with pytest.
- 151 workflow files exist locally; the GitHub Actions API reports 266
  workflows. This is an inventory discrepancy to reconcile, not a cleanup
  action.
- 570 remote branches and 30 open pull requests (22 draft, 8 non-draft).
- Product capability matrix: 13 rows, 7/7 local checks pass, 0 blockers.
- Engine v2 capability snapshot: 45 rows, 0 scientifically validated rows.
- New facade snapshot: 58 rows, 0 public execution grants, 5 bounded
  `restricted_local_allowed` product claims.

## Gate 0 decision

`PASS` for discovery and a stable base. No branch, PR, workflow, or production
claim was changed.
