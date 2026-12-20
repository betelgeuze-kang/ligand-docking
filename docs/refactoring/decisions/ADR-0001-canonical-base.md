# ADR-0001: Use current `origin/main` as the refactoring base

- Status: accepted (Phase 0)
- Date: 2026-12-20

## Context

The original checkout was on `agent/docking-search-v2`, which is 27 commits
ahead of and 314 commits behind the fetched `origin/main`. It contains
promising local work, including native compute and O24 R53E acceptance
commits, but it is not an ancestor of the current main.

## Decision

Use `0f8c05c1f0a651be3a148f6a398cbc6f6c44378c` (`origin/main`) as the only
base for Phase 0-2. Work in an isolated worktree on
`agent/refactor-phase0-2`.

## Consequences

- The refactoring is measured against the current main, not a diverged local
  branch.
- Local-only commits are ports/candidates, not automatic merges.
- No force-push or history rewrite is needed.
- If the base moves, re-evaluate only affected records against the new base.
