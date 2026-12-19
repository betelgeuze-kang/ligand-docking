# Gate 0 report

## Verdict

**PASS** - discovery and base selection are complete. The gate does not
authorize branch/PR deletion, workflow cleanup, package publication, or
scientific execution.

## Checklist

- [x] Canonical base fixed at `origin/main`
      (`0f8c05c1f0a651be3a148f6a398cbc6f6c44378c`).
- [x] Isolated worktree created on `agent/refactor-phase0-2`.
- [x] Tracked-file, test, workflow, branch, PR, and capability inventory
      captured.
- [x] Entrypoint and dependency map captured.
- [x] Claim/evidence-bearing assets catalogued.
- [x] Baseline scorecard captured.
- [x] Branch and open-PR disposition CSV generated with owner decision
      required.
- [x] No remote mutation, CI execution, or molecular execution.

## Open owner decisions

1. **Branch cleanup:** 570 branches are inventoried; 462 are experimental
   prefixes, 32 feature/fix, 37 unclassified, 6 archive candidates, 2 bot
   branches, 22 draft-PR branches, 8 non-draft PR branches. No branch was
   deleted.
2. **Open PRs:** 30 open PRs (22 draft, 8 non-draft); non-draft PRs include
   conflicting and stacked work. No PR was closed, merged, approved, or
   pushed.
3. **Workflow discrepancy:** 151 local workflow files vs 266 API workflows.
4. **Dual `betelgeuze-dock` script:** product and Engine v2 wheels declare the
   same console script with different targets.
5. **Local commit porting:** 27 local-only commits on
   `agent/docking-search-v2` are candidates, not merged.

## Exit criteria for Phase 1

Phase 1 may proceed on the read-only facade and public contracts without
waiting for branch/PR cleanup. Branch and PR disposition remains an owner
decision outside this slice.
