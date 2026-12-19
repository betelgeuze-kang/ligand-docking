# Phase 1 - target architecture

## Principle

This is a strangler refactor, not a repository rewrite. Existing packages keep
owning their code and execution. The new `betelgeuze_app` facade owns only
stable, read-only discovery and explicit pass-through.

```text
                 API process                         CLI process
                     |                                   |
          product/cameo/casp17 routers          betelgeuze-app (new)
                     |                                   |
             existing package APIs          +-----------+-----------+
                     |                       |                       |
                     |              capability snapshot       pass-through
                     |                       |                       |
             betelgeuze_product      product matrix +       product / engine
             betelgeuze_engine_v2    engine capability       existing CLIs
             legacy core/engine             |
                                             +-> read-only JSON
```

## Boundaries

| Layer | Owns | Must not own |
| --- | --- | --- |
| API routers | request/response composition and existing routes | capability policy, scientific claims |
| Product packages | product commands, policy matrix, run receipts, prepared workflows | a second capability registry |
| Engine v2 | Engine contracts, capability rows, canonical/standalone commands | product policy or public execution grants |
| Facade | normalized read-only capability/status view and pass-through | scientific computation, execution, new claims |

## Dependency rules

1. The facade depends on public capability functions and CLI entrypoints only:
   - `betelgeuze_product.capability_matrix`
   - `betelgeuze_product.cli`
   - `betelgeuze_engine_v2.capabilities`
   - existing product/Engine v2 CLI dispatch functions.
2. The facade does not duplicate the product matrix or Engine capability rows.
3. API routes do not depend on the facade in Phase 2; this keeps API behavior
   unchanged.
4. Product does not import Engine internals to discover capability metadata.
5. No new global registry or database is introduced.
6. No capability row grants execution. Execution remains with the package
   that owns the validated command.

## Read paths

### `betelgeuze-app capabilities`

1. Load `config/product_capability_matrix.yaml` and run the existing product
   verifier.
2. Call `betelgeuze_engine_v2.capabilities.capability_snapshot()`.
3. Normalize both producers into `CapabilityDescriptor` rows.
4. Sort by `registry_key`, compute summary, and hash the canonical body.
5. Print JSON; exit 0 even when a producer is degraded, with explicit
   `producers.*.loaded/error` fields.

### `betelgeuze-app doctor`

Read-only checks for matrix presence, matrix verification, engine producer
availability, CLI imports, and execution-lock invariants. Missing optional
engine producer is a warning, not a silent success.

### Pass-through

`product` forwards the argument list to `betelgeuze_product.cli:main`.
`engine-v2` forwards to `betelgeuze_engine_v2.cli_dispatch:main`.
`engine-v2-standalone` forwards to
`betelgeuze_engine_v2.standalone_cli:main`. Arguments are not rewritten.

## Deferred architecture work

- Split `betelgeuze_product` into harness, registry, and adapter packages.
- Separate Engine v2 into a wheel with a non-colliding console script.
- Move prepared-job and refinement dispatch into an explicit adapter layer.
- Add a lazy Engine v2 import so capability discovery does not initialize the
  whole package.
- Decide the API boundary for a future unified status endpoint.

These are deliberately outside Phase 2.
