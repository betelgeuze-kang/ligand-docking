# Wave 22 Agent A — Evidence/Runtime Stage Crosswalk

## Purpose

Crosswalk between the frozen Wave 21 Agent A external-evidence lifecycle stages
(9 findings / 16 evidence requirements) and the Wave 22 Agent B runtime
component contract (9 historical items / 22 components). The purpose is to
verify whether the corrected runtime component stages agree with the external
evidence stages and to identify where no direct counterpart exists.

The finding relationship is evaluated at the **evidence-requirement /
runtime-component** level. A direct match requires the same evidence object or
role (or an explicitly required child/conditional child) **and** the same
lifecycle stage.

## Source inputs (pinned)

| Source | SHA-256 | Bytes |
| --- | --- | --- |
| `tools/r7/sf1c_wave21_evidence_stage_contract.py` | `92706653c263de7d0a49d2e63e832b2eb54f95298fc39b29855d886f8ff8a499` | 77380 |
| `tools/r7/sf1c_wave22_runtime_stage_contract.py` | `032935d2c21e2c090ecd084f57243edc399d9f37c0b831a45ca474b7b4484f8f` | 59687 |
| `r7-evidence/r7-wave21-agent-a-evidence-stages/evidence-stage-report.json` | `67a16ae5f59809c37de0850ed507e3fb11ccad7bd9ddc802f08f2e23c793c397` | 65046 |
| `r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json` | `ee7868e25408c5bf39eb3288dac8ff58b3cc27930910b290b4591a989a5793db` | 75666 |
| `r7-evidence/r7-wave22-baseline/FILE-SHA.tsv` | `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd` | 60578 |

All five source hashes match their pinned values. The Wave 22 baseline verifies
**511 / 511** entries with zero mismatches and was not modified.

## Scope counts

| Category | PRE_APPROVAL | REQUEST_GENERATION | POST_REQUEST_APPROVAL | POST_EXECUTION | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Wave 21 A evidence requirements | 12 | 1 | 2 | 1 | 16 |
| Wave 22 B runtime components | 12 | 2 | 2 | 6 | 22 |

- A findings: 9 total (8 blockers + 1 gap `PRODUCT-INTEGRATION-001`); all open.
- A pre-approval G6 scope: 7 findings / 12 evidence requirements; deferred
  findings: `WORKER-REQUEST-001`, `PRODUCT-INTEGRATION-001`.
- B historical items: 9; B pre-approval required components: 12; B deferred
  components: 10. B contract version `1.0.0`; historical baseline entries 511.
- Production state remains HOLD; historical evaluator cumulative calls remain
  104. All 8 blockers and the 1 gap remain open; no closure was claimed.

## Crosswalk result

- **Direct mapping pairs: 6**; **stage conflicts: 0**.
- **Direct evidence requirements: 3**; **no-direct evidence requirements: 13**.
- **Direct runtime components: 6**; **no-direct runtime components: 16**.
- **Direct pre-approval claims: 0** — every direct pair is a non-pre-approval
  stage pair. The 12 A PRE_APPROVAL evidence requirements have **no direct**
  B runtime component. Their same-subject overlaps are recorded only as
  `related_non_direct`; B's pre-approval components are reviews/scopes, not
  the authority records, scientific decisions, or persisted runtime artifacts
  required by A.
- **Related non-direct pairs: 30**, with **10** stage differences. These are
  disclosed observations only, not direct mappings and not mapping conflicts.
  Examples: A upstream context evidence vs B post-execution context outputs;
  A authority records vs B pre-approval authority reviews; A worker-request
  evidence vs B worker identity/scope reviews.

### Direct pairs

| Evidence requirement | Stage | Runtime component | Phase | Relation |
| --- | --- | --- | --- | --- |
| `WORKER-REQUEST-001::RUNTIME_REQUIRED` | REQUEST_GENERATION | `WORKER_REQUEST_MATERIALIZATION` | REQUEST_GENERATION | same_worker_request_body_materialization |
| `PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED` | POST_EXECUTION | `PRODUCT_CONTEXT_OUTPUTS` | POST_EXECUTION | post_execution_child_artifact |
| `PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED` | POST_EXECUTION | `PRODUCT_CONTEXT_MATERIALIZATION_RESULT` | POST_EXECUTION | post_execution_child_artifact |
| `PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED` | POST_EXECUTION | `SCORER_EXECUTION_RECEIPT` | POST_EXECUTION | conditional_post_execution_child_artifact |
| `PRODUCT-INTEGRATION-001::RUNTIME_REQUIRED` | POST_EXECUTION | `WORKER_EXECUTION_RECEIPT` | POST_EXECUTION | conditional_post_execution_child_artifact |
| `PRODUCT-INTEGRATION-001::AUTHORITY_REQUIRED` | POST_REQUEST_APPROVAL | `POST_REQUEST_APPROVAL` | POST_REQUEST_APPROVAL | same_execution_approval_role |

The final two runtime children are conditional: execution and receipts are
required only if the approved integration scope permits worker/scorer
execution. No execution or receipt is claimed here.

### Worker-request boundary (lead-specified contract)

- `WORKER-REQUEST-001::RUNTIME_REQUIRED` (A: REQUEST_GENERATION) maps directly
  to `WORKER_REQUEST_MATERIALIZATION` (B: REQUEST_GENERATION,
  `required_for_pre_approval=false`). The worker-request body is generated at
  request-generation time and is not pre-approval evidence.
- `WORKER_REQUEST_SCOPE_PRE_APPROVAL` remains PRE_APPROVAL with
  `required_for_pre_approval=true`, but only for **schema and input-scope
  review**. Its source text states the request body is not required and is
  generated later; it is **not** direct to the worker-request-body requirement.
- `POST_REQUEST_APPROVAL` is a POST_REQUEST_APPROVAL component for an existing
  SF1C request (`required_for_pre_approval=false`) and is deferred. It is
  direct only to the Product integration authority requirement. It is **not**
  authority to construct/store the worker-request body and is never a
  pre-approval PASS. A's `WORKER-REQUEST-001::AUTHORITY_REQUIRED` therefore has
  no direct B component.
- `PRODUCT_CONTEXT_OUTPUTS` / `PRODUCT_CONTEXT_MATERIALIZATION_RESULT` are
  post-execution product outputs and are not the upstream pre-request context
  input required by `CTX-SCHEMA-001::RUNTIME_REQUIRED`; that subject overlap is
  intentionally marked related-non-direct, not direct.

## Mapping status and validation

`stage-mapping.tsv` contains 38 data rows (16 evidence requirements + 22
runtime components). Every row has one of:

- `direct_match` — same-object/role direct pair; all 6 pairs have stage match.
- `no_direct_component` — no same-object/role counterpart. Related overlaps,
  if any, are listed separately and labeled `related_non_direct`.

`validation-report.json` records:

- `all_checks_passed: true`; **16 / 16** checks passed.
- `mapping_conflict_count: 0`, `stage_conflict_count: 0`.
- `related_stage_difference_count: 10` (non-direct observations).
- Baseline 511/511 verified; all pinned source hashes verified.
- Worker boundary checks, POST_REQUEST_APPROVAL non-pre-approval checks,
  coverage/uniqueness checks, and no-default-real-evidence-directory checks.

The strict direct rule is deliberate: the mapping does **not** claim that the
12 B pre-approval reviews/scopes satisfy the 12 A pre-approval evidence
requirements. That absence of direct equivalence is an explicit finding for
MAIN review, not a blocker or closure claim.

## Files

- `stage-mapping.tsv` — human-readable 38-row crosswalk.
- `stage-mapping.json` — full machine-readable rows, citations, direct pair
  list, related pair list, counts, and special checks.
- `validation-report.json` — validation/source/baseline/check report.
- `no-execution-statement.md` — no-execution boundary.
- `FILE-SHA.tsv` — SHA-256, bytes, and repository-relative path for every
  evidence file except itself.
- `mapping-run.log` — captured validation run summary.

Reproduce read-only validation:

```bash
python3 tools/r7/sf1c_wave22_evidence_runtime_mapping.py
```

Regenerate machine-readable mapping artifacts (only under the evidence dir):

```bash
python3 tools/r7/sf1c_wave22_evidence_runtime_mapping.py --write-evidence
```

This contract-only work did not run real scoring, docking, CASF, native,
molecular, product-bridge, or evaluator execution and did not modify any
Wave 14–21 source, test, or evidence file.
