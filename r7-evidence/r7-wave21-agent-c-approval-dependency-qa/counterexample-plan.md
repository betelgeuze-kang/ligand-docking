# Wave 21 Agent C — approval-dependency counterexample plan (Phase 1)

Date: 2026-12-16 (Asia/Seoul)

This is a **static Phase 1 plan** based on the current Wave 19/20
implementation and frozen evidence. No Wave 21 integration tests are created
or run in Phase 1; the plan is the independent harness specification for
Phase 2 after MAIN signals the Wave 21 API.

All Phase 2 tests must use synthetic fixtures under `tmp_path` outside the
repository, must not invoke a real scorer/worker/native/CASF/docking/
molecular path, and must not modify Wave 14–20 evidence or shared product
source. Cumulative evaluator calls must remain **104**.

## Static findings that drive the tests

### F1. Wave 20 generation is explicitly non-approving

`tools/r7/sf1c_wave20_request_lifecycle.py`:

- `generate_request_package` emits only `READY_FOR_APPROVAL`
  (`:1109-1320` and request contract at `:1050-1065`).
- `build_lifecycle_report` sets `approval_phase` via `_approval_section`
  (`:834-858`), with `evaluated=False`, `approval_issued=False`, and
  `execution_authorized=False` regardless of request-package existence.
- Gates always carry `sf1c_execution_approval="NOT_AUTHORIZED"`,
  `sf1c_real_scoring="NOT_AUTHORIZED"`, and
  `cumulative_evaluator_calls=104` (`:1544-1560`).
- The only status transition table is static design in
  `tools/r7/sf1c_request_lifecycle.py` (`TRANSITIONS`, `:158-166`);
  `validate_transition` (`:289-317`) accepts a caller-supplied evidence
  mapping of booleans for `READY_FOR_APPROVAL -> APPROVED` and validates no
  approval artifact, package digest, command, ledger root, store identity,
  or budget. `GENERATOR_DESIGN` explicitly forbids issuing APPROVED or an
  approval token (`:121-141`).

**Consequences:** Wave 21 must prove (not assume) that generation conditions
can be satisfied while SF-1C execution approval is absent, that
`READY_FOR_APPROVAL` is reachable without marking approval evaluated, and
that `APPROVED` is unreachable without an explicit approval artifact/API.
The static boolean transition helper must never be treated as execution
approval.

### F2. G6 requires all nine historical runtime items — including blocker
items that assert the absence of approval

Wave 20 G6 (`tools/r7/sf1c_wave20_request_lifecycle.py:716-742`) requires
`external.met` (Agent A) **and** runtime closure `met` (Agent B). Agent B's
`HISTORICAL_ITEM_SPECS` is the four `UNCONFIRMED_*` items plus five
`BLOCKER-*` items (`tools/r7/sf1c_wave20_runtime_closure_contract.py:55-73`).
`verify_runtime_closure` requires all nine items closed
(`:1224-1225`) and checks `approval_status == "APPROVED"` on both
verification items and receipts (`:614-620`, `:662-668`).

Frozen Wave 19 readiness (`r7-evidence/r7-wave19-agent-b-runtime-readiness/runtime-readiness.json`,
sha256 `c64465bf47d6f5d641153ab4fdd065adbb7f8b961e99ba48575ea5d8c1ef9de4`)
states `sf1c_execution_approval.present=false`, `approval_ids=[]`, and:
- `BLOCKER-01`: "No SF-1C request package or execution approval exists";
- `BLOCKER-05`: "Production binding-store identity is not bound to an SF-1C
  approval".

Thus the Wave 20 synthetic positive path necessarily supplies
`approval_status="APPROVED"` and `verification_result="PASS"` closure
receipts for items whose text asserts the absence of SF-1C approval/binding
while no execution approval object exists. This is a candidate **circular
approval dependency**: pre-approval G6 closure of those items cannot be
demonstrated by the approval it claims to precede unless Wave 21 separates
the concepts or defines a non-circular evidence contract.

The existing Wave 20 lifecycle test fixture constructs this path with
synthetic `APPROVED` receipts and asserts G6 met
(`tests/unit/test_r7_wave20_request_lifecycle.py:64-176,237-295`; Wave 20
independent QA `_runtime_fields`/`_write_runtime_fixture`). Those tests
establish fixture behavior, not Wave 21's required separation.

### F3. Historical unresolved items and evidence pins

Wave 19/20 pin the historical readiness report and require all nine item
ids (`HISTORICAL_ITEM_SPECS`) to be present and closed in a follow-up before
`met=True`; historical readiness itself must not be mutated (tested by
`test_runtime_historical_readiness_is_pinned_and_mutations_do_not_promote`
and `test_historical_mutation_is_rejected_even_when_links_are_resealed`).
Wave 21 must additionally prove that unresolved historical items cannot be
deleted or silently dropped from the pre-approval path merely because
generation now succeeds without SF-1C approval.

### F4. Post-execution / deferred evidence boundary

Agent A rejects `verification_phase="POST_EXECUTION"` and any evidence for
the post-execution-deferred `PRODUCT-INTEGRATION-001`
(`tools/r7/sf1c_wave20_g6_evidence_contract.py:930-951,1084-1087`;
Wave 20 independent QA tests `:511-547`). The Wave 20 request lifecycle
reports `pre_approval_only=True`, `post_execution_evidence_deferred=True`,
and marks `PRODUCT-INTEGRATION-001` as `POST_EXECUTION_DEFERRED` with
`required_external_evidence_present=False` in `external_dependencies`.
Agent B has no explicit phase field; Wave 21 must verify that any
post-execution runtime evidence/PASS cannot satisfy a pre-approval gate.

### F5. Existing Wave 20 tests and gaps

Existing tests (Wave 19/20) already cover generation output status,
`approval_phase` false flags, package `status="APPROVED"` tamper rejection,
synthetic vs real scope, missing G6 evidence, historical readiness pinning,
deferred product evidence, post-execution external records, and evaluator
count 104. They do **not** establish, for Wave 21:
- an explicit-approval API's negative/positive artifact binding;
- a proof that `APPROVED` is unreachable absent explicit approval (Wave 20
  has no approval API; only a boolean static helper exists);
- a non-circular treatment of `BLOCKER-01`/`BLOCKER-05` where historical
  approval absence is recorded;
- deletion/removal resistance for historical unresolved items under the new
  generation path;
- a direct test of post-execution PASS evidence against every Wave 21
  pre-approval gate.

## Phase 2 counterexample matrix (to implement after API signal)

Each case must be exercised through the actual signaled Wave 21 API with
synthetic fixtures, and must fail closed unless its expected outcome says
otherwise.

### CE-01 — Real repository baseline remains non-executable

- Build report against the real repository (read-only) and a synthetic
  in-repo boundary check.
- Assert: current state is `DRAFT_BLOCKED`; no request package is generated;
  `approval_phase` has `evaluated=False`, `approval_issued=False`,
  `execution_authorized=False`; `sf1c_execution_approval` and
  `sf1c_real_scoring` gates remain `NOT_AUTHORIZED`; cumulative evaluator
  count is 104; no execution result exists.
- Assert synthetic evidence root inside the repository is rejected.

### CE-02 — Generation conditions can be met without SF-1C approval

- Construct a valid synthetic pre-approval fixture satisfying the new Wave 21
  generation conditions **without** any SF-1C execution approval artifact.
- Assert: generation succeeds only to `READY_FOR_APPROVAL`; package status is
  not `APPROVED`; package has no approval token/id and
  `approval_issued=False`/`execution_authorized=False`; `approval_phase` is
  still unevaluated.
- Verify no execution approval object/registry entry was created as a side
  effect.
- Also assert the negative control: remove each required generation
  condition -> no package, state remains blocked, no partial output.

### CE-03 — SF-1C execution approval remains absent / distinct

- With the CE-02 fixture, inspect all approval fields/conditions and assert
  no approval was auto-issued, inferred, or marked evaluated.
- If Wave 21 exposes an approval-status query, assert it is absent /
  not-evaluated until an explicit approval artifact is supplied.
- If a static transition helper remains, assert it is not an authorization
  surface and returns no approval token/state; see CE-05.

### CE-04 — Non-circular closure of historical blocker items

- For each of `BLOCKER-01` and `BLOCKER-05`, attempt to satisfy the
  pre-approval gate using only synthetic `APPROVED`/`PASS` closure labels
  while actual `sf1c_execution_approval.present=false`.
- Expected Wave 21 behavior to verify (per the user requirement): such
  synthetic closure must **not** be accepted as satisfying a pre-approval
  requirement that is defined by the absence of SF-1C approval, or the
  contract must explicitly separate a pre-approval non-approval evidence
  class from execution approval and prove it cannot claim/consume approval.
  Record the actual result precisely; a synthetic `met=True` path here is a
  P0 counterexample.
- Verify the valid pre-approval path leaves the historical readiness report
  byte-identical and all nine historical item ids visible as unresolved/
  preserved unless legitimately closed under the new contract.

### CE-05 — Explicit approval requires a real artifact, not booleans

- With a synthetically generated `READY_FOR_APPROVAL` request package,
  attempt the transition to `APPROVED` through every exposed Wave 21 API:
  - no approval input;
  - caller-supplied boolean map where any required key is missing, false,
    non-bool, or string `"true"`;
  - approval artifact with wrong request-package digest, command digest,
    target/candidate scope, ledger root, production binding-store identity,
    or evaluator budget;
  - single-use approval replay/consumption attempt;
  - package mutated to `status="APPROVED"` or `approval_issued=True` or
    `execution_authorized=True` (with manifest/digests resealed where
    applicable).
- Assert every case is rejected or remains `READY_FOR_APPROVAL`; no object
  claims `APPROVED`/execution authorization; a positive control with the
  properly bound explicit approval (only if Wave 21 defines an approval API)
  is the only way to observe `APPROVED`.
- If the only transition surface is Wave 19's boolean
  `validate_transition`, assert all eight required flags are required for
  the static description, and record that it validates no artifact (a
  finding, not a passing approval test).

### CE-06 — Post-execution evidence/PASS cannot satisfy pre-approval

- Suppress/supply post-execution evidence through Agent A/B and Wave 21
  lifecycle APIs:
  - external record `verification_phase="POST_EXECUTION"` with PASS;
  - any evidence for deferred `PRODUCT-INTEGRATION-001`;
  - runtime closure receipt/item labeled post-execution or deferred (use any
    new Wave 21 phase/evidence field; if none exists, record the testability
    gap);
  - attempt to use an actual post-execution result/PASS receipt to satisfy
    G6/pre-approval conditions.
- Assert pre-approval conditions remain unmet/blocked, no package reaches
  `READY_FOR_APPROVAL` relying on those records, and deferred evidence does
  not close historical unresolved items.

### CE-07 — Historical unresolved items cannot be deleted or silently dropped

- Starting from the frozen Wave 19 readiness fixture, remove/rename/truncate
  each of the 4 unconfirmed items and 5 blocker items one at a time and as
  a group; also try shrinking arrays/counts, changing item kinds, or
  replacing the readiness report with a zero-item fixture.
- Also test resealing the historical file with modified item lists/digests.
- Assert every variant fails closed; Wave 21 must still expose all nine
  historical item ids for unresolved/closure accounting, and no
  pre-approval path treats deletion as closure or as success.
- Verify no writer modifies the frozen historical file (hash unchanged
  before/after).

### CE-08 — Wave 19/20 evidence not re-pinned and baseline intact

- Run the Phase 1 snapshot `--check`; assert Wave 14–20 evidence is
  byte-identical and the Wave 21 baseline matches 511 rows.
- Inspect any new Wave 21 source/evidence for re-pinning of Wave 14–20
  hashes/artifacts: assert old evidence paths and pinned hashes stay
  unchanged; new Wave 21 evidence uses new paths.
- Run targeted read-only manifest verification of the frozen Wave 20
  manifests; assert 0 mismatches.
- Assert no historical unresolved item status is rewritten to resolved
  merely by running generation.

### CE-09 — Counter accounting / no execution

- Assert evaluator cumulative count remains 104 before and after every
  synthetic test path; planned budget/candidate scope remains 4 calls / 4
  candidates (or the signaled Wave 21 equivalent) and no actual
  scorer/evaluator call is performed.
- Assert no native/scorer/worker/docking/molecular execution path is
  imported/called by the static generators, and no result artifact is
  produced.

### CE-10 — Positive and negative approval-dependency matrix

- Positive control: explicitly authorized pre-approval evidence (distinct
  from execution approval) satisfies genuine pre-approval conditions and
  yields only `READY_FOR_APPROVAL` without approval evaluation.
- Negative controls: missing any pre-approval evidence class, wrong scope,
  wrong binding, expired/revoked validity, mismatched hash/semantic content,
  post-execution evidence, circular approval-label closure, missing
  historical item, or missing explicit user approval each remain blocked.
- Assert report/package fields make the distinction observable to a
  reviewer (no ambiguous `met=true` that hides approval absence).

## Phase 2 pass/fail reporting

For each case record: test name, fixture, expected rejection/status,
observed result, exact error/status code, and source line reference. Any
case that returns `met=True`/`READY_FOR_APPROVAL`/`APPROVED` contrary to the
requirements above must be reported as a concrete counterexample with the
exact fixture fields and evidence hashes; do not mark it passing or mask it
with a looser assertion.

## Deferred questions for MAIN API signal

1. What is the Wave 21 API for pre-approval evidence validation vs explicit
   execution approval (function/CLI names, schemas, statuses)?
2. How does Wave 21 represent historical unresolved items separately from
   pre-approval generation evidence? Are `BLOCKER-01`/`BLOCKER-05` still
   required to close at G6?
3. Is there an explicit approval artifact/registry type and a transition
   surface that Phase 2 can exercise positively/negatively? If not, the
   approval control is not independently testable beyond static validation
   and must be reported as a gap.
4. Which Wave 21 files/tests are owned by MAIN/Agent A/Agent B so Agent C's
   independent test file can avoid touching shared tests?
