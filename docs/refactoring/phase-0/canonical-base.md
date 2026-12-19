# Canonical base

## Selected base

```text
repository   betelgeuze-kang/ligand-docking
base commit  0f8c05c1f0a651be3a148f6a398cbc6f6c44378c
base ref     origin/main
worktree     /home/betelgeuze/Documents/ligand-docking-phase0-2
branch       agent/refactor-phase0-2
```

`origin/main` is the only integration base for this refactoring slice.
Feature branches, W-series integration candidates, and historical evidence
trees are inputs to later decisions, not replacement bases.

## Why the local branch is not the base

At the start of Phase 0, the original checkout was on
`agent/docking-search-v2` at
`b1ed53c56fc07d6239695eb5b3e4c942a3f07d07`. Compared with the fetched
`origin/main`:

```text
ahead   27
behind  314
state   diverged
merge-base afd5793...
```

The 27 local-only commits include native Rust/C++/HIP work and the O24 R53E
acceptance integration. Some are candidates to port, but none is part of the
canonical base by ancestry.

## Evidence

- `git rev-parse origin/main` returns
  `0f8c05c1f0a651be3a148f6a398cbc6f6c44378c`.
- `git merge-base --is-ancestor origin/main HEAD` is true in the Phase 0-2
  worktree.
- The worktree branch has no local modifications after the Phase 0-2 commits.
- The original checkout was never reset, cleaned, or rewritten.

## Migration rule

1. New Phase 0-2 work is committed on `agent/refactor-phase0-2`.
2. Candidate work from `agent/docking-search-v2` is ported only by explicit
   packet and review; it is not merged wholesale into this branch.
3. No force-push, branch deletion, or history rewrite is authorized here.
4. If the base changes, only affected records are re-evaluated against the new
   base; the evidence record is not silently rewritten.
