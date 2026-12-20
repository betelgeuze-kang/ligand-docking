# Phase 1 - public contracts

## Versioned schemas

| Schema | Version | Owner |
| --- | --- | --- |
| `betelgeuze.unified_capability_snapshot` | 1.0.0 | facade |
| `betelgeuze.facade_status` | 1.0.0 | facade |
| `betelgeuze.facade_doctor` | 1.0.0 | facade |
| `betelgeuze.run_request` | 1.0.0 | facade contract (no execution) |
| `betelgeuze.run_receipt` | 1.0.0 | facade contract (no execution) |

Implementations live in
[`betelgeuze_app/contracts.py`](../../../betelgeuze_app/contracts.py).
JSON Schemas are in [`docs/refactoring/contracts/`](../contracts/).

## Capability descriptor

| Field | Meaning |
| --- | --- |
| `registry_key` | stable namespaced key, e.g. `product:contracts_core` |
| `capability_id` | producer's own identifier |
| `producer` | `product` or `engine_v2` |
| `domain` | producer's domain label |
| `status` | producer's current lifecycle state |
| `claim_state` | producer's claim state / scientific state |
| `accounting_green` | accounting or reference-contract readiness |
| `scientific_validity_green` | explicit scientific validation |
| `execution_enabled` | always false on this facade |
| `internal_execution_enabled` | Engine v2 internal reference execution only |
| `customer_execution_enabled` | always false on this facade |
| `claim_safe` | bounded claim mapping; see below |
| `owner`, `risk` | accountability metadata |
| `blockers` | explicit blockers from the owning registry |
| `dependencies`, `definition_of_done` | planning metadata when present |
| `evidence_refs` | source registry or API reference |

### Invariants

- `execution_enabled` and `customer_execution_enabled` are always false.
  Constructing a descriptor with either set to true raises `ValueError`.
- `internal_execution_enabled` is not exposed as a public execution flag.
- `accounting_green`, `scientific_validity_green`, and `claim_safe` are not
  interchangeable.
- For product rows, `claim_safe` is true only for the bounded
  `restricted_local_allowed` claim state. `blocked`, `baseline_only`, and
  `blocked_until_*` states are false.
- For Engine v2 rows, `claim_safe` is the row's own `claim_safe` value; all
  current rows are false.
- Missing producer data does not invent capabilities or blockers.

## Snapshot

```json
{
  "schema_version": "betelgeuze.unified_capability_snapshot/1.0.0",
  "facade_version": "0.1.0",
  "producers": {
    "product": {"loaded": true, "verification_status": "..."},
    "engine_v2": {"loaded": true, "engine_id": "..."}
  },
  "capabilities": [],
  "summary": {},
  "policy": {
    "read_only": true,
    "execution_enabled": false,
    "customer_execution_enabled": false
  },
  "snapshot_sha256": "..."
}
```

`snapshot_sha256` is SHA-256 of canonical UTF-8 JSON of the snapshot *without*
the hash field. `canonical_json_bytes` sorts keys, uses compact separators, and
rejects NaN/Infinity.

`summary` is derived, not authoritative: capability count, producer counts,
accounting/scientific/internal/claim-safe counts, public execution counts, and
sum of blocker list lengths.

## Status and doctor

- `status` is a compact projection: producer metadata, capability summary,
  snapshot hash, and policy. It does not run a science command.
- `doctor` returns check rows with `pass`, `warn`, or `fail` and a `healthy`
  boolean. `fail` makes the CLI exit 1; `warn` does not.
- Producer degradation is explicit (`loaded: false`, `error`); it is never
  reported as a capability success.

## Run request and receipt

`RunRequest` and `RunReceipt` are Phase 1 contracts for future execution
adapters. They are not executed by the Phase 2 facade.

Required receipt metadata for any future adapter:

1. `run_id` and `request_id`.
2. capability key and lane.
3. status and error object.
4. start/finish timestamps.
5. exact code revision.
6. artifact path, size, and SHA-256.
7. whether the run was internal reference, historical, or newly approved.

Historical records must not be retroactively bound to a new commit. A log
hash proves file integrity, not execution identity.

## Change policy

- Additive fields are allowed within a major schema version.
- Removing/renaming fields requires a new major schema version.
- Golden projection changes require a deliberate contract change and review.
- Existing product/Engine capability row meaning is owned by those packages;
  the facade only normalizes.
