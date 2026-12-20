# Evidence asset catalog

This catalog identifies assets that encode claims, validation, or historical
conditions. They are not disposable refactoring debris.

| Asset | Role | Preservation rule |
| --- | --- | --- |
| `config/product_capability_matrix.yaml` | product claim/status registry (13 rows) | preserve row semantics and high-risk blocks |
| `betelgeuze_product/capability_matrix.py` | matrix loader and verifier | preserve seven checks and fail-closed flags |
| `betelgeuze_engine_v2/capabilities.py` | Engine v2 capability snapshot (45 rows) | preserve schema, blockers, and scientific flags |
| `betelgeuze_product/cli.py` | read-only artifact/status command surface | preserve command names and status semantics |
| `betelgeuze_product/engine_dispatch.py` | read-only engine dispatch manifest | preserve false execution flags |
| `betelgeuze_product/docking_cli.py` | `betelgeuze-dock` product dispatcher | preserve prepared-command routing and fallback |
| `betelgeuze_engine_v2/cli_dispatch.py` | Engine v2 command dispatcher | preserve verification commands and canonical dispatch |
| `betelgeuze_engine_v2/standalone_cli.py` | canonical prepared pipeline CLI | preserve subcommands and fail-closed behavior |
| `api/main.py` | API router composition | do not change routes in this slice |
| `tests/unit/test_product_capability_matrix.py` | matrix behavior tests | keep passing |
| `tests/unit/test_betelgeuze_product_cli.py` | product CLI tests | keep passing |
| `tests/golden/facade_capability_golden.json` | Phase 2 golden projection | update only with an explicit contract change |

## Evidence handling rules

1. A status row, verification receipt, or historical execution log is not
   upgraded to a scientific claim.
2. A green accounting/verification field does not make a capability
   scientifically valid.
3. Engine `internal_reference_execution_enabled` is not a public execution
   grant and must not be copied into `execution_enabled`.
4. A missing historical log or manifest remains unknown; do not reconstruct
   it from a later state.
5. No asset in this catalog is deleted, rewritten, or moved in Phase 0-2.
