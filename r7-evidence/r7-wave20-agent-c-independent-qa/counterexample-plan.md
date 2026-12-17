# Wave 20 Agent C — Counterexample Plan (Phase 1, not yet executed)

Status: **PLANNED**. No Phase 2 test file is created yet. This document is the
independent QA design for the Wave 20 G6 external-evidence contract (A), runtime
closure contract (B), and MAIN request-lifecycle integration. Every planned test is
synthetic, uses `tmp_path` outside the repository, and performs no scorer/native/
CASF/docking/molecular/evaluator execution.

Review requirements covered:

1. wrong / extra / missing / duplicate approval scopes;
2. evidence file internally invalid despite a matching SHA-256
   (unsupported contract/schema, non-APPROVED approval, wrong target/candidate/input
   binding, FAIL/UNVERIFIED result, synthetic marked real, expired/revoked);
3. mutated historical Wave 19 readiness report;
4. follow-up closure mapping with missing / duplicate / unknown items or
   FAIL/UNVERIFIED;
5. no artificial requirement that future closure needs nonempty
   `unconfirmed_items` / `blocking_items`;
6. post-execution evidence must not satisfy pre-approval G6;
7. absent real evidence keeps the lifecycle `DRAFT_BLOCKED`;
8. evidence scope/origin cannot be promoted (synthetic → real);
9. evaluator remains 104, never auto-approved/executed;
10. no new circular approval dependency.

## Test architecture and anti-false-positive rules

- **Layers:** Phase 2 creates `tests/unit/test_r7_wave20_independent_qa.py`, testing
  A `tools/r7/sf1c_wave20_g6_evidence_contract.py::verify_external_evidence(...)`,
  B `tools/r7/sf1c_wave20_runtime_closure_contract.py::verify_runtime_closure(...)`,
  and MAIN `tools/r7/sf1c_wave20_request_lifecycle.py` plus their public report/package
  entry points. Function/schema/field/error names will be read from the implemented
  APIs after the MAIN API signal; the fail-closed behavior below is not negotiable.
- **Baseline positive fixture:** one valid synthetic Wave 20 fixture in `tmp_path`
  (outside the repository), with all 9 open Wave 19 findings represented, required
  evidence classes/scopes, active APPROVED prior-scope evidence, consistent production
  store identity/kind, and a synthetic-only evidence scope/origin. Positive controls
  must pass so tests cannot be satisfied by a module that rejects everything.
- **Resealed mutations:** for every "invalid despite SHA match" case, mutate a copied
  synthetic evidence file, recompute its SHA-256 in the enclosing evidence entry,
  manifest/report, and any request/package digest, then pass it to the contract. A
  second variant leaves a stale hash where the review specifically requires hash
  pinning. A failure caused only by a stale hash is not counted as proof of the
  semantic check; the resealed variant must fail closed too.
- **Each mutation interacts with an isolated copy** under `tmp_path`; original Wave
  19/20 fixtures are never edited. Where a module reads a fixed evidence path, use the
  temporary evidence root or monkeypatch the path indirection only.
- **Fail-closed assertions:** no silent success; require a dedicated contract/lifecycle
  error code or structured result with `met=False` / failure status after API
  inspection, and assert no package/approval/execution side effects. Required
  side-effect checks: report state not `READY_FOR_APPROVAL` (or closure not complete),
  no request package files written in the target output directory, no approval granted,
  evaluator remains 104, and historical evidence hashes remain unchanged.
- **Strict booleans:** bool flags must reject `"true"`, `"false"`, `1`/`0`, `None`,
  missing, and other truthy/falsy stand-ins; native `True`/`False` are required.
- **No skips/xfails**, no sleeps, no reliance on wall-clock passage (use injected clock
  or clearly past/future fixed timestamps). Tests may fail against unfixed source and
  must not be weakened.
- **No real execution:** no real scorer/native/CASF/docking/molecular/evaluator path is
  reachable. Evaluator cost remains 104 before/after every path. Only synthetic fixtures
  and static repository Wave 14–19 evidence (read-only) are inputs.
- **Cross-layer invariant:** every positive synthetic path ends at most at
  `READY_FOR_APPROVAL`; never `APPROVED`, never `execution_authorized`, never an
  evaluator call. Real-repository absence of external evidence stays blocked.

## A. G6 external-evidence contract (A layer) — 19 planned tests

| ID | Counterexample / mutation (all resealed unless noted) | Required fail-closed outcome |
|---|---|---|
| A-01 | Wrong approval scope: binding points at another target/candidate/ledger/store/scorer/stage, or a pre-approval scope is used for post-execution evidence | Reject scope as invalid/wrong; G6 not met; no `READY_FOR_APPROVAL` |
| A-02 | Extra approval scope: add a distinct unknown/extra scope record/ID beyond the exact required scope set | Reject extra scope; never silently ignore it |
| A-03 | Missing approval scope: remove a required scope / empty scope list / evidence item with no authorizing scope | Reject missing scope |
| A-04 | Duplicate approval scope: duplicate scope ID/record or duplicate evidence-scope entry | Reject duplicate, including exact duplicate entries |
| A-05 | Unsupported contract/schema: outer manifest, inner evidence file, and approval/evidence record schema set to Wave19/unknown/suffix/wrong version | Explicit unsupported-contract failure; no compatibility fallback |
| A-06 | Non-APPROVED approval/evidence status: PENDING, DRAFT, REJECTED, EXPIRED, CONSUMED, or missing approval status | Reject; evidence must be actively APPROVED for G6 |
| A-07 | Wrong target/candidate/input binding: wrong target ID, extra/wrong candidate set, wrong request/input/ledger/store digest, or store kind/id mismatch | Reject binding mismatch despite matching file SHA |
| A-08 | FAIL/UNVERIFIED result inside evidence: result/verdict FAIL, status UNVERIFIED, `pass=false`, unverified/invalid evidence | Reject; FAIL/UNVERIFIED never counts as G6 evidence |
| A-09 | Synthetic marked real: outer scope real while inner record/file is synthetic, origin/inner scope promoted, synthetic fixture marker inside a "real" file | Reject scope/origin inconsistency; synthetic evidence never satisfies real G6 |
| A-10 | Expired approval/evidence: `valid_until`/`expires_at` in the past (fixed old timestamp) while all hashes match | Reject expired evidence/approval |
| A-11 | Revoked/consumed approval/evidence: `revoked=true`, status REVOKED, or pre-approval evidence already marked consumed | Reject; revoked/consumed pre-approval evidence is invalid for G6 |
| A-12 | Post-execution evidence used for pre-approval G6: stage POST_EXECUTION, execution receipt, `evaluator_calls_after>0`, consumed approval; hashes valid | G6 remains unmet (`met=False` / blocked); evidence cannot unlock the gate that would authorize execution |
| A-13 | Absent real evidence: real-repository mode with no external-evidence manifest; also real mode with only synthetic evidence | `MISSING_REAL_EXTERNAL_EVIDENCE` (or API-equivalent), G6 unmet, lifecycle `DRAFT_BLOCKED`; evaluator 104; generator blocked |
| A-14 | Scope/origin promotion: synthetic→real and real→synthetic relabeling in outer manifest and inner payload; `synthetic_fixture` flag mismatched with scope | Reject; scope/origin never inferred/promoted from label alone; real mode stays blocked |
| A-15 | Malformed/duplicate/unknown evidence items/classes: duplicate finding ID, unknown finding ID, missing required class, duplicate evidence path/class, extra unknown class | Reject exact-set/list errors; no partial acceptance |
| A-16 | Circular/self-referential evidence dependency: evidence/scope references the current Wave20 request digest/package/own approval as prerequisite, or its own generated manifest/digest as evidence binding | Reject cycle/self-reference; G6 must not require approval that depends on the same request |
| A-17 | Strict types/missing fields: `synthetic_fixture` is `"true"`/`"false"`/`1`/`0`/`None`/missing; scope/evidence booleans as strings/ints; required fields omitted | Explicit input/contract failure; never coerce |
| A-18 | Scope referenced approval invalid: scope points at non-APPROVED/expired/revoked/consumed approval artifact or wrong approval stage | Reject scope binding; internal approval validity is checked, not just scope string presence |
| A-19 | Valid positive control: fully consistent synthetic G6 manifest/inner evidence and exact scopes on synthetic fixture | A returns G6 met in synthetic scope only; no real-mode claim, approval, execution, or evaluator increment |

## B. Runtime closure contract (B layer) — 14 planned tests

| ID | Counterexample / mutation | Required fail-closed outcome |
|---|---|---|
| B-01 | Same post-execution evidence passed to runtime closure vs pre-approval G6 | B may accept it only for post-execution follow-up closure (if its contract covers that stage); G6/MAIN must still reject it before approval |
| B-02 | Follow-up closure mapping missing an open item: 8/9 IDs, missing one, or empty mapping | Reject incomplete/empty closure mapping; not treated as closed |
| B-03 | Duplicate closure item: same item ID repeated (identical or conflicting status/evidence) | Reject duplicate IDs |
| B-04 | Unknown/extra closure item: unknown finding ID or item not in the 9 open IDs | Reject unknown/extra IDs |
| B-05 | FAIL/UNVERIFIED closure: item status FAIL/UNVERIFIED, result/verdict FAIL, `pass=false`, evidence unverified | Reject; item cannot close and state cannot advance |
| B-06 | Closure evidence semantically invalid despite matching SHA: wrong target/candidate/input binding, unsupported contract/schema, non-APPROVED, expired/revoked, synthetic→real promotion | Reject or keep item open; SHA-valid but semantically invalid closure is not accepted |
| B-07 | Valid positive control: all 9 open items closed with valid post-execution evidence, exact scope/class/status | Closure result complete/valid; evaluator remains 104; no approval issued, no execution authorized |
| B-08 | Fully closed future closure record with `unconfirmed_items=[]` and `blocking_items=[]` | Must be accepted as complete (no artificial requirement that arrays be nonempty); evaluator 104 |
| B-09 | Empty `unconfirmed_items`/`blocking_items` while closure mapping still missing items | Reject for missing/invalid closure items, not merely due to empty arrays; confirms correct rationale |
| B-10 | Mutated historical Wave 19 readiness report: copy of `runtime-readiness.json` with state changed to CLOSED/READY/APPROVED, approval present true, evaluator !=104, baseline mismatch, or lists emptied; test both raw hash change and resealed/pointed copy | Reject or keep historical record historical-only; mutation never promotes closure/readiness. Original Wave 19 file untouched |
| B-11 | Evaluator accounting mutation: evaluator before/after 103, 105, 108, or `calls_after>0` around closure/readiness | Reject; evaluator must remain 104 on all pre-approval/future closure outputs |
| B-12 | Circular approval dependency: closure/readiness record requires approval of the current Wave20 request, references its own closure/evidence digest, or requires approval issued only after the closure it validates | Reject self-reference/cycle; valid evidence anchored to prior Wave 14–19 context is accepted without current-request approval |
| B-13 | Strict booleans/required fields for closure/readiness: `"true"`, `1`, `0`, `None`, missing or non-bool for readiness/closure flags | Explicit input/contract error; no coercion/defaulting |
| B-14 | Approval/execution status inference: closure record claims `approval_issued=true`, `execution_authorized=true`, state APPROVED, or execution authorization without evidence | Reject/never inferred; closure output still carries no approval/execution authority and evaluator 104 |

## MAIN. Lifecycle integration (MAIN layer) — 12 planned tests

| ID | Counterexample / scenario | Required fail-closed outcome |
|---|---|---|
| M-01 | Real repository (no real external evidence): read report, attempt generator with `out_dir` in `tmp_path` | `DRAFT_BLOCKED`, G6 unmet, generator raises blocked, no package files, no approval/execution, evaluator 104 |
| M-02 | Valid synthetic fixture with synthetic-scope evidence, `synthetic_fixture=True` in external tmp root | At most `READY_FOR_APPROVAL`; package generated only in tmp; package cannot be APPROVED/authorized; evaluator 104 |
| M-03 | Integrate each A-invalid case (wrong binding/status, FAIL/UNVERIFIED, synthetic→real, expired/revoked, post-execution) through lifecycle | G6 unmet; no package; state remains DRAFT_BLOCKED/not ready; no approval/execution |
| M-04 | Integrate wrong/extra/missing/duplicate approval scopes through lifecycle | Fail closed; no package; never ignores extra/duplicate scopes |
| M-05 | Integrate B-invalid closure/history cases (mutated Wave 19 readiness, missing/duplicate/unknown/FAIL closure) | No closure/promotion, no package/approval; historical evidence unchanged |
| M-06 | Integrate valid future closure with empty `unconfirmed_items`/`blocking_items` | Accepted where closure contract applies; no artificial nonempty-array failure; evaluator 104; does not set pre-approval G6/approval |
| M-07 | Evaluator accounting: assert 104 in report, package/request, and failure paths; mutate evaluator fields to 103/105/108 | Mutation rejected; positive paths stay 104; never approval/execution |
| M-08 | Scope/origin promotion and strict `synthetic_fixture`: string/int/None values, missing flag, synthetic evidence with false/real mode, real evidence copied to synthetic mode | Reject incompatible combinations; no promotion of synthetic→real; never `READY_FOR_APPROVAL` on invalid promotion |
| M-09 | Circular dependency in integrated flow: external evidence/scope references the request being generated, its package digest, or its own approval; inspect generated report/package prerequisites | Reject cycle/self-reference; no self-approval requirement; no package/approval from circular evidence |
| M-10 | Output safety/no side effects: generator `out_dir` outside synthetic root, inside Wave14–19 evidence, existing nonempty dir, and failure mutations | Reject unsafe output; no writes outside `tmp_path`; failure paths leave target empty; historical evidence manifests still verify |
| M-11 | Historical evidence integrity under the QA harness: hash Wave 14–19 evidence before/after test operations; rerun snapshot check and manifest verifier | 0 changed/missing/extra old evidence; Wave 19 manifests still 0 mismatches; tests did not mutate shared artifacts |
| M-12 | Regression: rerun existing Wave 19 A/B/MAIN/C closure/runtime-readiness/lifecycle suites read-only (no source edits) | Record exact counts; regressions reported, never masked by modifying Wave 19 tests/source |

## R. Baseline / evidence-integrity checks (non-pytest) — 1 planned check

| ID | Check | Required result |
|---|---|---|
| R-01 | Wave 20 baseline manifest 511/511 and Wave 14–19 snapshot recheck at Phase 2 | All baseline rows match; Wave 14–18 subset byte-identical to Wave 19 frozen snapshot; Wave 19 + Wave 20 baseline manifests 0 mismatches |

## Phase 2 mapping to produce

After implementation, Phase 2 will add `defect-to-test.tsv` (defect/review requirement ↔
implemented test node ↔ initial result ↔ final result), `test-run.log`, `source-snapshot.tsv`
with implemented source/test hashes, and `verification-report.json`. Any planned check
that is impossible because an API cannot express it will be recorded as a gap with the
exact source evidence, not silently dropped. No `xfail` or skip is allowed.
