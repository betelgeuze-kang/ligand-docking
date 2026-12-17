# R7 SF-1C Request Lifecycle — Wave 19

## Scope

Wave 19 closes the Wave 18 request-lifecycle review items without authorizing any
SF-1C execution. The implementation is static and fail-closed. It separates:

1. **Request generation conditions (G1–G6)** — evidence and classification needed
   before a request package may exist.
2. **Approval conditions (A1–A5)** — conditions for an explicit user approval;
   these are never evaluated or granted by the generator.
3. **Execution and consumption** — left to the existing single-use approval
   layers, outside this tool.

No approval is issued, no execution is authorized, and no stored molecular
artifact is consumed. Cumulative evaluator calls remain 104.

## Review corrections applied

- **P1-1 strict booleans**: lifecycle evidence uses `_strict_bool`; strings such
  as `"false"`, integers, lists, and objects are rejected. Top-level
  `synthetic_fixture` flags are also strictly `bool`. JSON duplicate object keys
  are rejected on load, and missing or non-boolean `met` fields fail closed.
- **P1-2 latest evidence, not Wave 17 state**: the Wave 19 report reads the
  frozen Wave 18 final-review intake and the latest Wave 18 data-contract audit,
  Agent A closure criteria, and Agent B runtime-readiness audit. It records
  `wave17_dependency_report_used: false` and never uses the old fixed
  `request_package_exists=False` Wave 17 state as current truth.
- **G5/G6 separation**: G5 verifies that every currently open item (9 = 8
  blockers + 1 gap) has item-specific non-software closure criteria, evidence
  classes, approval scope and validation-owner roles. G6 separately verifies
  that the required *actual* runtime, authority and scientific evidence and
  approvals are present and hash-bound. Passing G5 never implies G6.

## State model

```
DRAFT_BLOCKED --G1..G6--> READY_FOR_APPROVAL --A1..A5--> APPROVED --single use--> CONSUMED
                                                                \---> COMPLETED / REVIEW_REQUIRED
```

`READY_FOR_APPROVAL` is emitted only by `generate_request_package`; the tool has
no code path that emits `APPROVED`, grants approval, or executes. In the real
worktree at Wave 19, G1–G5 are met and **G6 is unmet**
(`MISSING_REAL_EXTERNAL_EVIDENCE`), request parameters are missing, and the
current state is `DRAFT_BLOCKED` with no request package.

`request_package_exists` is now derived from an actual validated package path,
not a hardcoded design flag. If a package exists, it must validate; an invalid
package fails closed instead of being silently accepted.

## Bound inputs

| Input | Path |
|---|---|
| Frozen Wave 14 package / manifest | `r7-evidence/r7-sf1c-wave14-request/` |
| Wave 16 stale revalidation | `r7-evidence/r7-sf1c-wave16-request-revalidation/revalidation-report.json` |
| Wave 18 final-review intake | `r7-evidence/r7-sf1c-wave19-request-lifecycle/wave18-final-review-intake.json` |
| Wave 18 data-contract audit (116 rows) | `r7-evidence/r7-wave18-agent-a-data-contract/audit-report.json` |
| Wave 19 closure criteria (9 open items) | `r7-evidence/r7-wave19-agent-a-closure-criteria/closure-criteria.json` |
| Wave 19 runtime-readiness audit (21 rows) | `r7-evidence/r7-wave19-agent-b-runtime-readiness/runtime-readiness.json` |
| Real external evidence manifest (absent) | `r7-evidence/r7-wave19-external-evidence/manifest.json` |
| Request parameters (absent) | `r7-evidence/r7-sf1c-wave19-request-inputs/request-parameters.json` |

The Wave 19 external-evidence contract requires one item per open finding, with
hashes for each required evidence class (`RUNTIME_REQUIRED`,
`AUTHORITY_REQUIRED`, `SCIENTIFIC_REQUIRED`) and a non-empty approval scope.
There is no manifest with real evidence at Wave 19, so no request can be
generated.

## Generator behaviour

`tools/r7/sf1c_wave19_request_lifecycle.py`:

- emits only `r7-sf1c-wave19-execution-request/1.0.0` with status
  `READY_FOR_APPROVAL`, `single_use: true`, `execution_authorized: false`,
  `approval_issued: false`;
- requires all G1–G6 to be met and request parameters to exist and validate;
- binds input paths and SHA-256 digests, bound request values, live contract IDs,
  control source pins, and explicit-user approval bindings;
- refuses non-empty output directories, output overlapping Wave 14, and any
  mutation of Wave 14 during generation;
- validates its own output through `_validate_request_package` before returning;
- binds `request_contract`, producer/provenance fields, the no-execution statement,
  all six generation-condition records (ID/order/status/evidence path+digest/met/detail),
  and the post-generation Wave 14 verification claim;
- rejects tampered input paths/digests, bound-value changes, weakened approval
  bindings, changed contract IDs, duplicate/missing/unknown condition IDs,
  fabricated condition metadata, or stale source pins on revalidation.

The generator emits no approval and no execution authorization. Execution
layers must separately require explicit approval bound to the exact package
digest, command, ledger root and production binding-store identity.

## Synthetic end-to-end verification

Final verification (2026-12-16):

- `tests/unit/test_r7_wave19_request_lifecycle.py`: **21 passed**.
- `tests/unit/test_r7_wave19_lifecycle_independent_qa.py` (Agent C): **15 passed**
  after MAIN fixed four fail-open package-binding counterexamples; initial failure
  evidence is preserved in Agent C's `initial-independent-test-run.log`.
- Combined lifecycle + independent QA: **36 passed**.
- Full R7 union (`tests/unit/test_r7*.py tests/integration/test_r7*.py`):
  **2183 passed, 1 skipped, 2 warnings in 141.70s**, exit 0.
- Tool sha256 `646cf362de9d0dfecbd775354868896bce9840588ec1cbd4f000697457ad3934`;
  MAIN test sha256 `4fd259f0374bc131275eff579994635d7cfb752f1e74a5de841148c396601000`;
  Agent C test sha256 `91a4c10ae7ec63df1ff2437e0e7fab3572fe7bc48544ba50b051717870eb9706`.

`tests/unit/test_r7_wave19_request_lifecycle.py` uses a temporary evidence root
outside the repository (`synthetic_fixture=True`) and never writes to real
evidence. It verifies real-repo blocking, synthetic `READY_FOR_APPROVAL`
generation, strict boolean and duplicate-key rejection, missing/invalid evidence
blocking, external-evidence class/hash tampering, Wave 14 independence,
approval-binding tampering, input-binding tampering, source-pin staleness,
non-empty/overlapping output refusal, evidence manifest completeness, and that
no approval/execution occurs. An anticipated 4-call plan is bound only as a
parameter; it is never called. Evaluator accounting stays 104.

## Agent evidence

- Agent A closure criteria: `r7-evidence/r7-wave19-agent-a-closure-criteria/`
  (`closure-criteria.json` sha256
  `ee7868e25408c5bf39eb3288dac8ff58b3cc27930910b290b4591a989a5793db`).
- Agent B runtime readiness: `r7-evidence/r7-wave19-agent-b-runtime-readiness/`
  (`runtime-readiness.json` sha256
  `c64465bf47d6f5d641153ab4fdd065adbb7f8b961e99ba48575ea5d8c1ef9de4`).
- MAIN lifecycle evidence: `r7-evidence/r7-sf1c-wave19-request-lifecycle/`.
- Independent QA: `r7-evidence/r7-wave19-agent-c-lifecycle-qa/` (Agent C;
  final manifest sha256
  `722483315c1de235e5d5be1c039237a66b4536d0b13bddc794e39ba1cfec38df`;
  historical Wave14–18 snapshot `ok=true`, 30 dirs/178 files).

## Gates

| Gate | Status |
|---|---|
| Wave 18 production factory P0 | CLOSED (reflected) |
| Wave 19 G3 execution controls | ACCEPTED_SYNTHETIC_SCOPE_ONLY |
| Request lifecycle state | DRAFT_BLOCKED |
| Request generator | IMPLEMENTED_BLOCKED_BY_GENERATION_CONDITIONS |
| SF-1C execution approval | NOT_AUTHORIZED |
| SF-1C real scoring | NOT_AUTHORIZED |
| SF-1B additional reentry | PROHIBITED |
| R7-1C / R8 / Production | HOLD |
| Cumulative evaluator calls | 104 |

No file under Wave 14–18 evidence directories was modified. The Wave 19 baseline
manifest (`r7-evidence/r7-wave19-baseline/FILE-SHA.tsv`, 511 entries) remains
511/511 matched.
