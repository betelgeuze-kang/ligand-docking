# R7 Wave 19 Agent B — runtime identity readiness static audit

Scope: static read-only audit of SF-1B -> SF-1C product-connection readiness:
runtime identity, scorer identity, worker identity, observed pins, user
approval scope, actual runtime verification, and unconfirmed/conflicting items.
No existing source, test, or evidence file was modified. Only this evidence
directory, the new audit tool, and the new Wave 19 test were added.

## Result

- Schema: `r7-wave19-runtime-identity-readiness/1.0.0`.
- Wave 19 baseline verified: 511 entries,
  511 matched, all_match
  `true`.
- Identity rows: 21 in `identity-matrix.tsv`; blocking rows:
  SF1C_APPROVAL_ABSENCE, PRODUCT_BRIDGE_AUTHORITY, PRODUCT_CONTEXT_INPUTS, RUNTIME_IDENTITY_CURRENT, NATIVE_EXTENSION_CURRENT, CARGO_LOCK_CURRENT, SCORER_SOURCE_CURRENT, SCORER_IDENTITY_PIN, SCORER_BACKEND_RECEIPT, WORKER_REQUEST, WORKER_RUNTIME_IDENTITY, SF1C_EXECUTION_REQUEST, REQUEST_SOURCE_PIN_STALENESS, POCKET_AUTHORITY, EVALUATOR_BUDGET, PRODUCTION_BINDING_STORE_IDENTITY.
- Runtime verification counts: {"RUNTIME_REQUIRED": 11, "SYNTHETIC_VERIFIED": 3, "UNVERIFIED": 7}.
- Cumulative evaluator calls preserved: **104**.
- SF-1C execution approval present: **false**. No SF-1C request package,
  `ScoringRunApproval`, `Sf1ExecutionApproval`, or claim artifact exists.
- Wave 18 final review intake persists `ACCEPTED_FOR_SYNTHETIC_SCOPE` and production factory P0 `CLOSED` under `r7-evidence/r7-sf1c-wave19-request-lifecycle/wave18-final-review-intake.json` (synthetic software scope only; not SF-1C execution authorization).

## Identity matrix columns

`identity-matrix.tsv` has one row per item with:
`row_id`, `domain`, `subject`, `observed_value` (JSON), `observed_path`,
`observed_sha256`, `additional_sources` (JSON list of path/SHA-256/bytes),
`approval_scope` (JSON: status, approval_id, consumed, detail),
`runtime_verification`, `discrepancy`, `next_required_evidence`, `owner_role`,
and `blocking`. `runtime-readiness.json` contains the same rows with structured
objects plus source snapshots, unconfirmed items, and blockers.

`runtime_verification` taxonomy:
- `SYNTHETIC_VERIFIED`: synthetic/mock fixtures or static contract checks only.
- `RUNTIME_REQUIRED`: approved real runtime identity/authority/receipt missing.
- `UNVERIFIED`: historical/static observation or approval scope with no real
  SF-1C runtime verification.

## Main findings

1. **Approval scope is historical only.** SF-1A `r7-sf1a-1gpk-001` is an
   APPROVED, consumed preparation approval with `evaluator_calls_allowed=0`.
   SF-1B `r7-sf1b-1gpk-001` was a single explicit-user-approved prepared
   context reentry (one run, `scorer_called=false`, `evaluator_calls=0`).
   Neither is an SF-1C execution approval. Wave18 lifecycle is `DRAFT_BLOCKED`
   with A1-A5 all `NOT_EVALUATED_NO_REQUEST`.
2. **Runtime identity is observed, not approved.** `runtime-pins.json` is
   `OBSERVED_NOT_APPROVED`; observed build metadata and matching native
   extension/Cargo.lock/scorer source hashes are static Wave14 observations,
   not an approved runtime identity pin or real-session receipt.
3. **Scorer and worker authority artifacts are absent.** Contracts for
   `ScorerIdentityPin`, `ScorerBackendReceiptBinding`, worker request/response,
   and forbidden worker names exist, but no real caller-supplied scorer pin,
   config/context fingerprint, backend receipt, complete product worker
   request, or worker runtime identity is stored. Only an SF-1B worker dry-run
   serialization exists.
4. **Product bridge is source-only and synthetic-verified.** Wave14 B has 6
   passed synthetic bridge tests and verdict
   `runtime_readiness_for_real_sf1c=BLOCKED_MISSING_RUNTIME_IDENTITY_AND_AUTHORITY`.
   Product context, approved pocket, ProductBridgeAuthority, LoadedSF1ARun,
   and stored product outputs are absent; `PRODUCT-INTEGRATION-001` remains
   open.
5. **Source pins are stale.** Wave14 request pins entry/runner older hashes;
   Wave16 revalidation marks the frozen request stale and non-executable, with
   16 request blockers. A new versioned request is required after prerequisites.
6. **Wave18 production-factory policy is implemented and the final independent review intake records acceptance for the synthetic software scope only (P0 CLOSED); no production binding-store identity is bound to an SF-1C approval.** Wave18 synthetic tests verify default/injected production-seam factories require a production store and only explicit test-double harnesses may use synthetic stores.

## Reproduction

```bash
python3 tools/r7/audit_sf1c_wave19_runtime_readiness.py --check
python3 tools/r7/audit_sf1c_wave19_runtime_readiness.py --write
python3 -m pytest -q tests/unit/test_r7_wave19_runtime_readiness.py
```

`--write` regenerates `runtime-readiness.json`, `identity-matrix.tsv`,
`README.md`, and `no-execution-statement.md`. The tool never imports the
application, native extension, scorer, bridge, worker, or molecular modules.
