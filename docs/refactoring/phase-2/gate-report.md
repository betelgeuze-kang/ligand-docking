# Gate 2 report

## Verdict

**PASS (local)** - the read-only facade, contracts, CLI, and golden test are
implemented and validated in the isolated worktree.

## Delivered

- `betelgeuze_app` package:
  - canonical JSON/hash helpers;
  - `CapabilityDescriptor`, `RunRequest`, `RunReceipt`;
  - product/Engine snapshot normalization;
  - status and doctor methods;
  - verbatim product/Engine CLI pass-through;
  - `betelgeuze-app` CLI.
- Root packaging: `betelgeuze-app` script and `betelgeuze_app*` package
  inclusion.
- Tests and golden projection.
- Phase 0/1/2 documents and ADRs.

## Validation

```text
python3 -m pytest -q tests/golden/test_betelgeuze_app_facade.py
12 passed in 1.58s

python3 -m pytest -q \
  tests/unit/test_product_capability_matrix.py \
  tests/unit/test_betelgeuze_product_cli.py \
  tests/unit/test_betelgeuze_product_capability_surface.py \
  tests/golden/test_betelgeuze_app_facade.py
38 passed in 2.32s

python3 -m betelgeuze_app.cli doctor --json
healthy=true
```

## Not performed

- No full test suite.
- No CI workflow run or re-run.
- No docking, scoring, MD, model, benchmark, or product execution.
- No API route change.
- No remote commit, push, PR, branch, or release action.
- No workflow or branch cleanup.

## Open decisions

1. Resolve the dual `betelgeuze-dock` script and product-wheel Engine source
   inclusion in a packaging phase.
2. Make Engine capability discovery independent of the heavy package
   initializer.
3. Decide whether the facade should be mounted in the API in a later phase.
4. Owner disposition for the 570 branches and 30 open PRs from Phase 0.

## Exit criteria

Phase 0-2 can be reviewed as an additive, read-only facade slice. It is not
an integration approval and does not change any scientific claim.
