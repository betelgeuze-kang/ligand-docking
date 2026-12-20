# ADR-0002: Read-only facade over existing packages

- Status: accepted (Phase 1)
- Date: 2026-12-20

## Context

The repository has many entrypoints and two capability registries. Moving
packages or adding a second source of truth would create large regression and
evidence-loss risk.

## Decision

Add a small `betelgeuze_app` facade that:


- normalizes existing capability rows;
- reports producer health and status;
- forwards CLI calls verbatim to the owning package;
- never executes a capability or grants execution.

Existing product and Engine v2 packages remain the owners of policy,
validation, and execution.

## Consequences

- Additive and reversible.
- No existing CLI or API route is renamed.
- The facade can be adopted gradually.
- A future execution adapter must be a separate, explicitly approved change.
