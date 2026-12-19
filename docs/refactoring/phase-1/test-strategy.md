# Phase 1 - test strategy

## Test layers

1. **Contract unit tests:** descriptor invariants, canonical JSON, hashing,
   RunRequest/RunReceipt serialization.
2. **Producer tests:** product matrix verification, Engine snapshot reading.
3. **Facade tests:** snapshot counts, producer metadata, execution-lock,
   claim boundary, degraded/missing producer.
4. **CLI tests:** `capabilities`, `status`, `doctor`, human/JSON output.
5. **Golden tests:** compact projection of all 58 capability rows.
6. **Compatibility smoke tests:** existing product capability/CLI tests remain
   green.

## Commands

```bash
python3 -m pytest -q tests/golden/test_betelgeuze_app_facade.py -p no:cacheprovider
python3 -m pytest -q \
  tests/unit/test_product_capability_matrix.py \
  tests/unit/test_betelgeuze_product_cli.py \
  tests/unit/test_betelgeuze_product_capability_surface.py \
  tests/golden/test_betelgeuze_app_facade.py \
  -p no:cacheprovider
python3 -m betelgeuze_app.cli capabilities
python3 -m betelgeuze_app.cli doctor --json
```

## Golden policy

The golden file is
[`tests/golden/facade_capability_golden.json`](../../../tests/golden/facade_capability_golden.json).
It contains the normalized fields that affect downstream decisions:
`registry_key`, producer, status, claim state, accounting/scientific flags,
execution flags, claim-safe, owner, risk, and blockers.

Update it only when one of these changes intentionally:

- a capability row is added/removed;
- a producer status or claim state changes;
- a blocker or ownership field changes;
- a contract mapping changes.

Do not update the golden merely to make a failing test pass.

## Non-execution rule

Tests must not call docking, MD, scoring, model training, network data fetch,
CI workflows, or product execution. The pass-through tests monkeypatch the
receiving CLI and assert argument preservation.

## Future CI

The existing repository declares Python 3.10-3.12 support and has many
workflows. This slice adds no workflow and does not re-run CI. A later CI
change should add the facade tests to an existing narrow unit-test job rather
than create another broad workflow.
