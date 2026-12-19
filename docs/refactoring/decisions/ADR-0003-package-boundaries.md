# ADR-0003: Keep package moves out of Phase 2

- Status: accepted (Phase 1)
- Date: 2026-12-20

## Context

There are clear boundary smells: the product wheel includes Engine v2 sources,
both wheels declare `betelgeuze-dock`, and large CLI modules contain multiple
responsibilities. Moving these now would mix boundary definition with a
high-risk code move.

## Decision

Keep existing package locations in Phase 2. Add only `betelgeuze_app` and its
tests/docs. Record split candidates as follow-up work.

## Consequences

- Phase 2 remains reviewable and reversible.
- The `betelgeuze-dock` collision remains an explicit open defect.
- The future split has a stable contract and golden snapshot to protect
  behavior.
