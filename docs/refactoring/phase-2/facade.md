# Phase 2 - read-only unified facade

## What was added

```text
betelgeuze_app/
  __init__.py
  contracts.py
  capabilities.py
  facade.py
  cli.py
tests/golden/test_betelgeuze_app_facade.py
tests/golden/facade_capability_golden.json
```

The package is included by the root project and exposes a new
`betelgeuze-app` console script.

## Public API

```python
from betelgeuze_app.facade import UnifiedFacade

facade = UnifiedFacade()
capabilities = facade.capabilities()  # normalized read-only snapshot
status = facade.status()              # compact status summary
doctor = facade.doctor()              # read-only health checks
```

Pass-through methods:

```python
facade.product_main(["capabilities"])
facade.engine_main(
    ["verify-result", "--input", "result.json"],
    mode="dispatch",
)
facade.engine_main(
    ["prepare-receptor", "--input", "receptor.pdb", "--output", "prepared.json"],
    mode="standalone",
)
```

They forward arguments verbatim to the owning CLI. They do not add
convenience flags or change the receiver's validation. The argument list,
including option order, is not rewritten. An option or `--help` after a
pass-through command is handled by the owning CLI rather than by the facade.

## CLI

```bash
python3 -m betelgeuze_app.cli capabilities
python3 -m betelgeuze_app.cli status
python3 -m betelgeuze_app.cli doctor
python3 -m betelgeuze_app.cli doctor --json
python3 -m betelgeuze_app.cli product capabilities
python3 -m betelgeuze_app.cli engine-v2 verify-result --input result.json
python3 -m betelgeuze_app.cli engine-v2-standalone prepare-receptor \
  --input receptor.pdb --output prepared.json
python3 -m betelgeuze_app.cli engine-v2 --help
python3 -m betelgeuze_app.cli engine-v2-standalone --help
```

## Current snapshot

At this checkpoint:

| Field | Value |
| --- | ---: |
| Product rows | 13 |
| Engine v2 rows | 45 |
| Total capabilities | 58 |
| Public execution grants | 0 |
| Customer execution grants | 0 |
| Accounting/reference green | 50 |
| Scientific validation green | 0 |
| Engine internal reference execution | 41 |
| Bounded `claim_safe` rows | 5 |
| Sum of blocker list entries | 366 |

The five bounded product rows are the `restricted_local_allowed` rows:
`contracts_core`, `topology_provenance`, `nxn_guard`, `ci_truthfulness`, and
`docking_vertical_slice`.

## Fail-closed guarantees

1. `CapabilityDescriptor` rejects a public or customer execution grant.
2. `execution_enabled` and `customer_execution_enabled` are false for every
   normalized row.
3. Engine `internal_reference_execution_enabled` is preserved separately and
   never copied to `execution_enabled`.
4. Missing product matrix or Engine producer is reported as degraded; rows
   are not fabricated.
5. `doctor` fails on an execution-lock violation or invalid product matrix.

## Known limits

- The facade is read-only. It does not execute a run, create a job, call an
  API, or mutate GitHub.
- Engine package initialization is imported for its capability snapshot; this
  import cost should be reduced in a later package-boundary change.
- The `betelgeuze-dock` script collision is documented but not fixed.
- `RunRequest`/`RunReceipt` are contracts, not an execution implementation.
- The API does not mount the facade in this phase.
