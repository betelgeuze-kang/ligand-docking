# Phase 1 - compatibility matrix

| Surface | Phase 2 change | Compatibility |
| --- | --- | --- |
| `betelgeuze-product` CLI | none | compatible; existing 25-artifact read-only status commands preserved |
| Product `betelgeuze-dock` | none | compatible; prepared-jobs / prepared-refine / Engine fallback unchanged |
| `betelgeuze-engine-v2` CLI | none | compatible; dispatch and verification subcommands unchanged |
| Engine wheel `betelgeuze-dock` | none | packaging conflict remains; see below |
| API `/simulate`, `/status/{job_id}` | none | compatible; routes not changed |
| Product matrix (13 rows) | read-only consumer added | compatible; matrix remains source of truth |
| Engine capability snapshot (45 rows) | read-only consumer added | compatible; snapshot remains source of truth |
| New `betelgeuze-app` | additive | new command; no existing command renamed |
| New snapshot/status/doctor JSON | additive | versioned schemas; consumers should ignore unknown fields |
| RunRequest/RunReceipt | additive contract only | no execution path added |

## Known compatibility issues

1. **`betelgeuze-dock` console-script collision.** The product project maps
   the name to `betelgeuze_product.docking_cli:main`; the Engine v2 project
   maps it to `betelgeuze_engine_v2.standalone_cli:main`. Installing both
   wheels can leave one target. Phase 2 does not rename either script.
2. **Product wheel includes Engine v2 sources.** The root package finder uses
   `betelgeuze_engine*`, which matches `betelgeuze_engine_v2`. This is not a
   runtime failure, but it weakens wheel separation.
3. **Engine package import cost.** Importing the capability snapshot triggers
   the Engine v2 package initializer. A future change should make the
   capability module independently importable.
4. **Missing optional producer.** The facade reports `loaded: false` and an
   error; it does not fabricate rows. `doctor` warns rather than crashes.
5. **Product claim mapping.** `claim_safe` reflects only bounded
   `restricted_local_allowed` product rows and the Engine row's own
   `claim_safe`. It is not a broad scientific claim.

## Semantic compatibility rules

- Existing CLI output and exit codes are not changed by the facade.
- Pass-through argument lists are forwarded verbatim.
- Product status JSON and Engine capability JSON keep their original owners.
- The unified snapshot uses namespaced keys; it does not mutate producer
  identifiers.
- No product/Engine capability is promoted by adding a facade view.
