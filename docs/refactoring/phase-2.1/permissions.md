# Phase 2.1 W1 - Facade permission boundary and read-only contract

## Scope and method

This review covers the `betelgeuze-app` facade in `betelgeuze_app/` and the
product and Engine v2 CLI surfaces it can reach. It is a static review of
parsers, delegation code, and capability metadata, supplemented by isolated
tests that replace the owning CLI entrypoints with recording mocks. No
docking, molecular execution, product run, installation, or network operation
was performed.

Baseline for this worktree: `1851d8a7a1645dea9d20f2ae9340b2243774a2b5`.

## Entry surfaces and command inventory

| Surface | Commands | Kind | Facade path |
| --- | --- | --- | --- |
| `betelgeuze_app.cli` | `capabilities`, `status`, `doctor` | In-process reads | Always available |
| `betelgeuze_app.cli product` -> `betelgeuze_product.cli` | 25 status-artifact commands listed below plus `all` | Reads `runs/*.json` and prints JSON | `product_main`; read-only by construction |
| `betelgeuze_app.cli engine-v2` -> `betelgeuze_engine_v2.cli_dispatch` | `verify-result`, `verify-bundle` | Read and verify; optional `--output` turns the call into a write | Allowed by default only without `--output` |
| `betelgeuze_app.cli engine-v2` -> `betelgeuze_engine_v2.cli_dispatch` | `dock-canonical`, `pocket-from-reference` | Execution / artifact write | Blocked unless `allow_execution=True` |
| `betelgeuze_app.cli engine-v2-standalone` -> `betelgeuze_engine_v2.standalone_cli` | `prepare-receptor`, `prepare-ligands`, `define-pocket`, `dock`, `verify`, `report` | Every command writes an artifact or executes docking | Blocked unless `allow_execution=True` |
| Separate `betelgeuze-dock` console -> `betelgeuze_product.docking_cli` | `prepared-jobs ...`, `prepared-refine ...`, or the Engine standalone command set | Prepared-lifecycle/refinement execution and artifact writing | Not imported or delegated by the facade |

### Product status commands

`betelgeuze_product.cli` exposes only local status-artifact reads:

```text
capabilities, architecture, service-boundary, api-contract,
operational-quality, operations, public-benchmark, external-metrics,
ai-decision-graph, ai-report-ux, cameo-live-validation,
commercial-independence, license-decision, license-options,
license-file-work-order, release-readiness,
production-ai-checkpoint-readiness, production-ai-gpu-return-intake,
production-ai-promotion-workbench, scope-claim-guard,
scope-evidence-priority, scope-evidence-intake-readiness,
transporter-manual-review-intake, pxr-exact-review-intake,
goal-completion-audit, all
```

Those commands construct report payloads from `runs/*.json` and hard-code
`execution_enabled`, `docking_results_emitted`, `license_file_written`,
`bundle_assembled`, and `external_state_mutated` to false. The separate
`betelgeuze_product.docking_cli` composition is a different console entry
point and is not imported by `betelgeuze_app.facade`.

### Engine dispatch command details

| Command | Read-only form | Write/execution trigger |
| --- | --- | --- |
| `verify-result` | `--input PATH` without `--output` (receipt goes to stdout) | `--output PATH` / `--output=PATH` |
| `verify-bundle` | required result, receptor, ligand, and pocket inputs without `--output` | `--output PATH` / `--output=PATH` |
| `pocket-from-reference` | none; it derives and writes a pocket artifact | Always denied by the default facade |
| `dock-canonical` | none; it runs canonical docking and writes the result | Always denied by the default facade |

The dispatch CLI forwards unrecognized commands into the docking parser. The
facade does not rely on that behavior: an unrecognized dispatch command is
denied by the facade's allowlist before delegation.

Both verification parsers use argparse's default abbreviation handling, so the
facade treats unambiguous prefixes of `--output` (for example `--out` or
`--ou=receipt.json`) as output writes and denies them unless execution was
explicitly allowed. The write classification does not depend on spelling the
option out in full.

### Engine standalone command details

`prepare-receptor`, `prepare-ligands`, and `define-pocket` write preparation or
pocket artifacts. `dock` executes docking and writes an output. `report`
writes a report. `verify` requires `--output` and either `--result` or
`--repository-native-d0-cpu-parity`; the parity path executes the native CPU
parity gate, and the result path still writes a receipt. Therefore the
standalone surface has no command that the facade can delegate as read-only.

## Decision

1. The facade remains read-only by default and uses an explicit allowlist for
   Engine dispatch. Read-only verification commands are delegated without an
   opt-in; writes, docking execution, pocket derivation, all standalone
   commands, and unknown dispatch commands are denied before the owning CLI is
   imported or called.
2. Product pass-through remains a read-only status reader. Its current CLI has
   no execution command, so it needs no Engine-style execution flag. The
   separate product docking composition is intentionally not part of the
   facade.
3. An operator can retain delegation for writes or execution only by explicitly
   opting in:
   - API: `facade.engine_main(argv, mode=..., allow_execution=True)`
   - CLI: `betelgeuze-app --allow-execution <engine-v2|engine-v2-standalone> ...`

   The flag is a facade-level opt-in and must appear before the subcommand.
   The arguments after the subcommand are still forwarded verbatim; the owning
   CLI keeps its own validation.
4. The opt-in does not create an execution capability. Every capability row
   still reports `execution_enabled=false` and
   `customer_execution_enabled=false`; only the existing separate
   `internal_execution_enabled` metadata remains unchanged.
5. Denied calls raise `FacadeError` with code `read_only_violation`, category
   `permission_denied`, and details containing `mode`, `command`,
   `requires_opt_in="allow_execution"`, and the blocking option when applicable.
   The CLI prints the error JSON to stderr and exits with code 2.

The allowlist in `betelgeuze_app/facade.py` is deliberately narrow. A new
read-only Engine dispatch command must be classified and covered by a test
before it becomes delegable by default.

## Capability and health-check consistency

| Layer | Evidence | Public/customer execution |
| --- | --- | --- |
| Product capability rows | 13 rows from `betelgeuze_product.capability_matrix` | All false |
| Engine capability rows | 45 rows from Engine v2 producer; 41 internal reference flags preserved separately | All false |
| Facade snapshot policy | `read_only=true`, `execution_enabled=false`, `customer_execution_enabled=false` | Remains locked |
| Runtime default | `UnifiedFacade.engine_main` default `allow_execution=False` | Write/execution denied |
| Doctor checks | `capability_execution_locked`, `facade_read_only_policy`, `engine_delegation_requires_opt_in` | Pass at this checkpoint |

The snapshot schema already constrains capability and policy execution flags to
false; no packaging or schema file was changed in this task.

## Test evidence

New tests in `tests/unit/test_betelgeuze_app_facade_permissions.py`:

- `test_dispatch_write_and_execution_are_blocked_by_default`
- `test_dispatch_read_only_verification_is_delegated_without_rewriting`
- `test_standalone_commands_require_opt_in`
- `test_allow_execution_delegates_write_and_execution_without_rewriting`
- `test_cli_requires_allow_execution_flag_for_engine_delegation`
- `test_capability_flags_and_runtime_boundary_agree`

The existing 12 golden tests in `tests/golden/test_betelgeuze_app_facade.py`
were left unchanged. In particular,
`test_pass_through_delegates_without_rewriting_arguments` continues to cover the
read-only product and dispatch pass-through cases. The related command suite
was run locally with:

```text
python3 -m pytest -q \
  tests/golden/test_betelgeuze_app_facade.py \
  tests/unit/test_betelgeuze_app_facade_permissions.py \
  tests/unit/test_product_capability_matrix.py \
  tests/unit/test_betelgeuze_product_cli.py \
  tests/unit/test_betelgeuze_product_capability_surface.py \
  tests/unit/test_build_product_capability_surface_contract.py
```

All 48 tests passed. These tests use mocks for the owning CLI entrypoints and
do not establish that a real docking or product run succeeds.

## Remaining architecture decisions

1. **Opt-in granularity.** The current flag is a blanket Engine delegation
   switch. A future architecture decision should decide whether approvals
   should be scoped to a command, a capability key, or an operator-approved run
   request instead of a single boolean.
2. **Product docking composition exposure.** `betelgeuze-dock`,
   `prepared-jobs`, and `prepared-refine` remain direct owning-package surfaces.
   Whether the facade should ever expose them through a separately gated
   surface is unresolved; it is out of scope for this boundary fix.
3. **Write versus execution semantics.** `verify-result` and `verify-bundle`
   can optionally write a receipt. The current capability schema has
   execution/customer-execution flags but no separate write flag. The facade
   treats `--output` as a write that requires opt-in; a future contract should
   decide whether artifact-writing verification needs its own declared
   classification.
4. **Process-level isolation.** This is an in-process facade guard. It does not
   sandbox direct use of the owning package entrypoints or operating-system
   permissions. Packaging and console-script ownership are outside this W1
   task (W2).
5. **CLI flag placement.** The opt-in is currently a top-level flag before the
   subcommand. Supporting a subcommand-local spelling would require a
   deliberate CLI compatibility decision and should not be added implicitly.
6. **Historical documentation examples.** The Phase 2 facade document contains
   illustrative examples that predate the actual parser shapes (for example
   `product --status` and a positional `verify-result` argument). Those reports
   are preserved as historical artifacts; this document records the current
   command inventory and defaults.

## Files changed in this task

- `betelgeuze_app/facade.py`
- `betelgeuze_app/cli.py`
- `betelgeuze_app/capabilities.py` (policy description only; flags unchanged)
- `tests/unit/test_betelgeuze_app_facade_permissions.py`
- `docs/refactoring/phase-2.1/permissions.md`
