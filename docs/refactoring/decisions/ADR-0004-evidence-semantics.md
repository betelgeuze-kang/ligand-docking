# ADR-0004: Keep accounting, scientific, and execution states separate

- Status: accepted (Phase 0/1)
- Date: 2026-12-20

## Context

Capability rows can be green for accounting or reference contracts while
scientific validation is absent. Engine rows can permit internal reference
execution while customer execution is forbidden. Flattening these into one
"enabled" flag would create false claims.

## Decision

Preserve four distinct concepts:

1. accounting/reference-contract green;
2. scientific validation green;
3. internal reference execution (Engine only);
4. public/customer execution and claim safety.

## Consequences

- A capability can be green for accounting and still blocked scientifically.
- The facade's public execution flags are always false.
- Historical evidence is not rewritten by a facade view.
