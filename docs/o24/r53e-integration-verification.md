# O24-R53E integration verification

Date: 2026-12-08. Branch: `integration/o24-r53e-docking-search`, base `8eef71017c453c67ebd50994551bbe19dde18dd7`.
Scope: local integration branch only. Merge and push remain HOLD.

## Source provenance

Imported from the research candidate `docking-o24/identity-build/r52-abi-wt/rust/betelgeuze-docking-search`
(byte-identical to the R6 passing tree, 23/23 files).

| file | sha256 |
|---|---|
| Cargo.toml | 7ffee1b46540555c77716563a73d05b897837363150414dd6899a464e63d0952 |
| src/search.rs | f8d3b11fdd8288274c538767dc724414e59c7ddce99ff3f7300a35863b2f0a99 |
| src/error.rs | 79a41c09f8a7554f5bfb755f56cd2504bbcdfd8f0adde8caf461aa8592474bab |
| tests/r2_selection_api.rs | 5cc663e74c910ac4493ec5c7c3248c06cac9bb59a20bbda293dae88bf9878abc |
| src/allocation.rs | 5633556cef00609f1f9849b4e6ff45987cfc09b6be5abac63011490ff149e816 |
| src/refine.rs | 52ce0cdb7ae96c5f8e3365d1c468011d63165d968777d1a1b082f51e3db7d68d |

14 files imported (12 modified, 2 added: `src/targets.rs`, `tests/r2_selection_api.rs`), +15,648/-170.
Git reports these totals directly (`git diff --shortstat 8eef71017`); they supersede the earlier
python recount of +15,650/-172, which differed by two lines of trailing-newline accounting.
`examples/search_observations.rs` keeps the base implementation; the candidate stub was not used.
Preserved unchanged and byte-identical to base: README.md, examples/{search_observations,c0_queries,c1_geometry_export,search_probe}.rs,
tests/{gate_a,instrumentation,search_contract,short_range,trajectory_abi_mock}.rs. No API change was needed by them.

## Cargo.lock

Regenerated in the repository workspace (`cargo metadata --offline`): 7 packages added, 0 version moves, 0 removals,
exactly the predicted set (rustix 1.1.6, bitflags 2.13.1, linux-raw-sys 0.12.1, errno 0.3.15, libc 0.2.189,
windows-sys 0.61.2, windows-link 0.2.1); 57 insertions, no other changes.

## Commands and results

| # | command | result |
|---|---|---|
| 1 | `cargo run -p betelgeuze-docking-search --example search_probe` | exit 0; 8 rows, 2 poses with bit-exact energy/coords |
| 2 | `cargo run -p ... --features research-instrumentation --example search_probe` | exit 0; row/pose lines identical to 1 |
| 3 | `cargo run -p ... --features research-instrumentation --example search_observations` | exit 0; `observations=2`, `obs slot=5 calls=3 moved=3f7506036d860659`, `calls_ok=true`, `refinement_selected=2` |
| 4 | `cargo test -p ... --test search_contract --test short_range` | 20 passed / 6 passed, 0 failed |
| 5 | `cargo test -p ... --features research-instrumentation --no-fail-fast` | lib 200 passed / 0 failed / 5 ignored; gate_a 1; instrumentation 7; r2_selection_api 51; search_contract 21; short_range 6; trajectory_abi_mock 6; doc 0 |

P0 evidence set (16 tests including `t19_token_is_one_shot_and_consumed_on_failure`) all `ok`.
Feature-off/feature-on probe comparison is identical at bit level; `search_probe` carries `coords`, `moved` is the max displacement.

Logs: `docking-o24/integration/logs/*.out|log|rc` (sha256 recorded outside the repository).

## Not covered

- Merge and push (HOLD).
- Follow-up contract 1 (admitted-incomplete SnapshotAssembly after a successful admission) and 2 (legacy re-entry /
  cross-generation terminal dedupe).
