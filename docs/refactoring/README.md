# Betelgeuze refactoring program

This directory is the Phase 0-2 refactoring record for the canonical
`betelgeuze-kang/ligand-docking` repository.

## Status

| Phase | Gate | Status | Scope |
| --- | --- | --- | --- |
| Phase 0 | Gate 0 | PASS | canonical base, surface inventory, entrypoint map, evidence assets, baseline scorecard, branch/PR disposition |
| Phase 1 | Gate 1 | PASS | target architecture, public contracts, compatibility matrix, test strategy, ADRs |
| Phase 2 | Gate 2 | PASS (local) | read-only unified facade, product/Engine v2 pass-through, tests and golden snapshot |

The worktree is intentionally isolated. No branch, PR, release, registry,
server, or external state was changed.

## Canonical base

- Repository: `betelgeuze-kang/ligand-docking`
- Base commit: `0f8c05c1f0a651be3a148f6a398cbc6f6c44378c` (`origin/main`)
- Worktree branch: `agent/refactor-phase0-2`
- Worktree: `/home/betelgeuze/Documents/ligand-docking-phase0-2`

The local `agent/docking-search-v2` branch is not the base. It contains 27
local-only commits and is 314 commits behind the current `origin/main`.

## Guardrails

- The facade is discovery/status only. It never converts a capability row into
  an execution grant.
- Existing product and Engine v2 commands keep their own argument validation,
  fail-closed checks, and receipts.
- Product accounting green, scientific validity, internal reference execution,
  and customer execution remain separate fields.
- No molecular calculation, scoring, docking, MD, benchmark, CI run, or remote
  write is part of this refactoring slice.
- Public-facing execution flags remain false. Historical evidence is not
  rewritten or silently promoted.

## Verification

```bash
cd /home/betelgeuze/Documents/ligand-docking-phase0-2
python3 -m pytest -q tests/golden/test_betelgeuze_app_facade.py -p no:cacheprovider
python3 -m pytest -q \
  tests/unit/test_product_capability_matrix.py \
  tests/unit/test_betelgeuze_product_cli.py \
  tests/unit/test_betelgeuze_product_capability_surface.py \
  tests/golden/test_betelgeuze_app_facade.py \
  -p no:cacheprovider
python3 -m betelgeuze_app.cli doctor --json
```

The captured local results are in
[`phase-0/baseline-scorecard.md`](phase-0/baseline-scorecard.md) and
[`phase-2/gate-report.md`](phase-2/gate-report.md).

## Documents

- [`phase-0/README.md`](phase-0/README.md)
- [`phase-1/architecture.md`](phase-1/architecture.md)
- [`phase-2/facade.md`](phase-2/facade.md)
- [`decisions/ADR-0001-canonical-base.md`](decisions/ADR-0001-canonical-base.md)
- [`decisions/ADR-0002-target-architecture.md`](decisions/ADR-0002-target-architecture.md)
- [`decisions/ADR-0003-package-boundaries.md`](decisions/ADR-0003-package-boundaries.md)
