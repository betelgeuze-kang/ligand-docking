# Entrypoint and dependency map

## Commands that exist today

| Command | Owner | Entrypoint | Current role |
| --- | --- | --- | --- |
| `betelgeuze-product` | Product | `betelgeuze_product.cli:main` | read-only artifact/status commands; 25 known artifacts |
| `betelgeuze-cameo` | Product family | `betelgeuze_cameo.cli:main` | CAMEO surface |
| `betelgeuze-cleanup` | Product family | `betelgeuze_cleanup.cli:main` | cleanup surface |
| `betelgeuze-dock` | Product | `betelgeuze_product.docking_cli:main` | prepared-jobs / prepared-refine, else Engine v2 standalone |
| `betelgeuze-engine-v2` | Engine v2 | `betelgeuze_engine_v2.cli_dispatch:main` | result/bundle verification, pocket extraction, canonical dispatch |
| `betelgeuze-dock` | Engine v2 wheel | `betelgeuze_engine_v2.standalone_cli:main` | canonical prepared docking pipeline |
| `betelgeuze-comparison-receipt` | Product | `betelgeuze_product.comparison_receipts:main` | comparison receipt |
| `betelgeuze-comparison` | Product | `betelgeuze_product.installed_synthetic_comparison:main` | installed synthetic comparison |
| `betelgeuze-prepared-fourier` | Product | `betelgeuze_product.cpu_refinement_fourier_v1.workflow:main` | prepared Fourier workflow |
| `betelgeuze-app` | Facade (new) | `betelgeuze_app.cli:main` | capabilities, status, doctor, explicit pass-through |

## Dependency direction

```text
api/main.py
  -> product, cameo, casp17, cleanup, benchmark/license/goal routers

betelgeuze-app (read-only facade)
  -> betelgeuze_product.capability_matrix
  -> betelgeuze_product.cli (pass-through)
  -> betelgeuze_engine_v2.capabilities
  -> betelgeuze_engine_v2.cli_dispatch / standalone_cli (pass-through)

betelgeuze-product CLI
  -> local run receipts and status files
  -> practice: no docking execution

betelgeuze-dock (product)
  -> prepared-jobs / prepared-refine, or
  -> Engine v2 standalone CLI
```

The facade does not import product science modules to build a capability
descriptor. It imports the existing public registry functions and CLI
entrypoints. Engine v2's package initializer imports its public surface; this
is a known import-cost risk and a candidate for a later lazy-import change.

## Packaging observations

- Root package discovery includes `betelgeuze_engine*`, which matches
  `betelgeuze_engine_v2`. The product wheel therefore carries Engine v2
  sources even though a separate Engine v2 wheel also exists.
- The product project and Engine v2 project both declare `betelgeuze-dock`.
  Installing both wheels must resolve which console script is intended; this
  is a packaging defect to address in a later packaging phase.
- `betelgeuze-app` is added to the product project and has no collision.

## API surface

`api/main.py` mounts the product API and additional routers. `/simulate` and
`/status/{job_id}` are present in the API source. The facade is intentionally
not wired into API routes in Phase 2; API changes require a separate review.
