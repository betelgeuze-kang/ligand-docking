# Surface inventory

## Tracked file inventory

Total tracked files: **22,445**.

| Top-level area | Tracked files | Notes |
| --- | ---: | --- |
| `casp17` | 13,884 | largest data-adjacent area; handle separately from runtime |
| `tools` | 4,049 | validation, benchmark, and operational scripts |
| `tests` | 2,132 | 2,099 `test_*.py` files |
| `config` | 503 | policy and capability configuration |
| `docs` | 485 | documents and evidence notes |
| `rust` | 292 | Rust workspace |
| `betelgeuze_engine_v2` | 190 | independent Engine v2 package |
| `betelgeuze_product` | 158 | product command and policy surface |
| `.github` | 154 | includes 151 workflow YAML files |
| `native` | 121 | native bindings |
| `betelgeuze_engine` | 84 | legacy engine package |
| `api` | 54 | FastAPI process surface |
| `core` | 34 | legacy core package |

By extension: 6,801 Python, 4,519 Markdown, 154 Rust, 151 workflow YAML,
121 C++, 21 HIP, 14 shell, and 15 TOML files (other build/config files are
not all represented by these counts).

## Capability inventory

| Producer | Rows | Important facts |
| --- | ---: | --- |
| Product matrix | 13 | 7/7 matrix checks pass; 5 rows are `restricted_local_allowed`; 0 scientific validity green |
| Engine v2 snapshot | 45 | 0 scientifically validated; 41 rows allow internal reference execution; public/customer execution false |
| Unified facade snapshot | 58 | 0 public execution grants; 0 customer execution grants |

The unified snapshot is built by
[`betelgeuze_app/capabilities.py`](../../../betelgeuze_app/capabilities.py)
from the existing product matrix and Engine v2 `capability_snapshot()`. It
does not copy the registries into a new source of truth.

## High-risk and operational surfaces

- Product contract and capability artifacts:
  `config/product_capability_matrix.yaml`,
  `betelgeuze_product/capability_matrix.py`,
  `betelgeuze_product/cli.py`,
  `betelgeuze_product/engine_dispatch.py`.
- Engine capability contract:
  `betelgeuze_engine_v2/capabilities.py`.
- CLI and packaging:
  `betelgeuze_product/docking_cli.py`,
  `betelgeuze_engine_v2/cli_dispatch.py`,
  `betelgeuze_engine_v2/standalone_cli.py`,
  root `pyproject.toml`, `packaging/engine-v2/pyproject.toml`.
- API:
  `api/main.py` and `api/*` routers.

## Known risks

1. **Script-name collision:** both the product project and the Engine v2
   wheel declare a `betelgeuze-dock` console script with different targets.
2. **Dual `betelgeuze-dock` behavior:** the product script selects prepared
   commands or falls back to Engine v2 standalone; this must remain explicit.
3. **Workflow count discrepancy:** 151 local workflow files vs 266 API
   workflows. Do not delete or rename workflows until reconciled.
4. **Branch/PR ambiguity:** 570 remote branches and 30 open PRs include draft,
   stacked, conflicting, and experimental work. Disposition is advisory until
   an owner decides.
5. **Evidence size:** `casp17` contains the largest file count; evidence
   retention policy must be separated from runtime packaging.
