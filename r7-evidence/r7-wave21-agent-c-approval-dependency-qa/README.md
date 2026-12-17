# Wave 21 Agent C — approval-dependency independent QA (Phase 1 + Phase 2 final)

Date: 2026-12-16 (Asia/Seoul)

**Status:** Phase 2 complete on frozen source. All 10 independent tests pass.
The initial Phase 2 run found two genuine source defects (8 passed / 2 failed);
both were fixed by their owners and the final rerun is 10 passed. No shared
product source, shared tests, fixtures, baseline, or Wave 14–20 evidence was
edited by Agent C.

## Ownership and scope

Agent C created/modified only:

- `tests/unit/test_r7_wave21_independent_qa.py` (new independent test file)
- `r7-evidence/r7-wave21-agent-c-approval-dependency-qa/**`

All tests are synthetic and use `tmp_path` isolation; Wave 21 contracts have
no binding-registry environment override to monkeypatch. No real scorer,
evaluator, worker, native engine, CASF loader, docking/search, molecular
calculation, prepared re-entry, or execution-authorization path was invoked.
Cumulative evaluator calls remain **104**.

## Final frozen source/test pins

| path | bytes | sha256 |
| --- | ---: | --- |
| `tools/r7/sf1c_wave21_request_lifecycle.py` (MAIN, fixed) | 94026 | `ac21777a7c1c148a903f17384d44ec22c2b89db06ab352e1e95dc9c26edfb580` |
| `tools/r7/sf1c_wave21_runtime_stage_contract.py` (Agent B, fixed) | 59156 | `654c234a3da1c474a12e86bb0f7f0e2d98b1569e553039627f2e2a6711eb1822` |
| `tools/r7/sf1c_wave21_evidence_stage_contract.py` (Agent A, unchanged) | 77380 | `92706653c263de7d0a49d2e63e832b2eb54f95298fc39b29855d886f8ff8a499` |
| `tests/unit/test_r7_wave21_request_lifecycle.py` (MAIN) | 21826 | `3e8506bdc686a2f6e2a0aa860ee3c8e735e095d8feacfa3a389fecf5f98dd21e` |
| `tests/unit/test_r7_wave21_runtime_stage_contract.py` (Agent B) | 37295 | `0c90166d95b290e2b62aa1bd20564e827b74d3d14f963025fb3391ac1b7e7da4` |
| `tests/unit/test_r7_wave21_evidence_stage_contract.py` (Agent A) | 32539 | `3a6a2fde13dc7a8d852b858163c953243ffe2a7f4f00003df743c942495a7358` |
| `tests/unit/test_r7_wave21_independent_qa.py` (Agent C) | 47103 | `2cc02f79997c41742ee807fb9c9188328114d77e4c4506595e882db7997f893f` |
| `r7-evidence/r7-wave21-baseline/FILE-SHA.tsv` | 60578 | `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd` |

Agent B manifest: `r7-evidence/r7-wave21-agent-b-runtime-stages/FILE-SHA.tsv`
(933 bytes, sha256 `87872822549f0990ff7e3215fc294fed75dde4b90cf8b9fb8fbb3c708624e452`).
Agent A manifest: `r7-evidence/r7-wave21-agent-a-evidence-stages/FILE-SHA.tsv`
(1224 bytes, sha256 `960a51b88fc0061a60160fb4327630354cb2fa66663087ae47c8374b15e90972`).
Agent A tool/test hashes match the pre-fix pins; A did not need changes.

The complete frozen-source snapshot rows are in `source-snapshot.tsv`.

## Defects found by independent tests and counterexamples

Full mapping: `defect-to-test-mapping.tsv`. Initial failing run: `initial-test-run.log`.
Final run: `test-run.log`.

### W21C-DEF-001 — runtime `wave` field was optional and string-coerced

- Independent test: `test_runtime_wave_field_is_required_and_strictly_integer_21`.
- Pre-fix location: `tools/r7/sf1c_wave21_runtime_stage_contract.py:713`
  (`if "wave" in obj and obj.get("wave") not in (21, "21")`).
- Counterexamples at pre-fix source hash `d1a9b753...`:
  1. A resealed synthetic positive pair with `wave` removed from both runtime
     verification and runtime closure mapping returned `met=True` and
     `status="PRE_APPROVAL_RUNTIME_VERIFIED"` (fail-open on missing wave).
  2. A resealed synthetic positive pair with `"wave": "21"` (string) also
     returned `met=True`.
- Requirement: both Wave 21 runtime documents must carry `wave=21` as a
  strictly-integer field; missing, string, bool, or wrong values must fail
  closed before any approval/execution transition.
- Final frozen status: **PASS**. Agent B fix pin
  `654c234a3da1c474a12e86bb0f7f0e2d98b1569e553039627f2e2a6711eb1822`.

### W21C-DEF-002 — relocated request package inside historical evidence accepted

- Independent test: `test_package_relocated_inside_historical_evidence_is_rejected`.
- Pre-fix location: `tools/r7/sf1c_wave21_request_lifecycle.py:942-1000`.
  `_validate_request_package` rejected only the Wave 14 package directory and
  the Wave 19/Wave 20 request directories; it did not apply
  `HISTORICAL_EVIDENCE_DIR_RE` (the generator applied that regex only at
  lines 1227-1231 when creating output).
- Counterexample at pre-fix source hash `21c5cbf8...`: generate a valid
  `READY_FOR_APPROVAL` request package in a temporary evidence root, relocate
  it to `r7-evidence/r7-wave19-agent-a-closure-criteria/relocated-request`,
  rewrite its `FILE-SHA.tsv` paths to the new location, and call
  `_validate_request_package` (and `build_lifecycle_report` with
  `request_package_dir=...`). Pre-fix, validation accepted the package instead
  of raising `RequestIndependenceError`/`LifecycleInputError`.
- Requirement: a request package relocated into any Wave 14–20 historical
  evidence directory must fail closed; generated output isolation must match
  validation isolation.
- Final frozen status: **PASS**. MAIN fix pin
  `ac21777a7c1c148a903f17384d44ec22c2b89db06ab352e1e95dc9c26edfb580`.

## Final verification results

| command | result |
| --- | --- |
| `python3 -m pytest -q tests/unit/test_r7_wave21_independent_qa.py` | **10 passed** in 3.43s |
| `python3 -m pytest -q tests/unit/test_r7_wave21_evidence_stage_contract.py tests/unit/test_r7_wave21_runtime_stage_contract.py tests/unit/test_r7_wave21_request_lifecycle.py` | **72 passed** in 2.97s |
| `python3 -m pytest -q tests/unit/test_r7_wave19*.py tests/unit/test_r7_wave20*.py` | **339 passed** in 9.52s |
| `python3 -m pytest -q tests/unit/test_r7_wave19*.py tests/unit/test_r7_wave20*.py tests/unit/test_r7_wave21*.py` | **421 passed** in 12.83s |

The 421-test combined run is the sum of the three disjoint sets above
(10 independent + 72 targeted Wave 21 A/B/MAIN + 339 historical Wave 19/20).
No `xfail`/skip markers were used. The initial pre-fix independent run was
`2 failed, 8 passed in 3.54s`; the two failed tests were the two defects above
and are retained as historical evidence in `initial-test-run.log`.

## Independent test coverage (all in `tests/unit/test_r7_wave21_independent_qa.py`)

1. `test_real_repo_is_g6_blocked_without_approval_execution_or_budget` —
   actual default paths in the real repository remain blocked at G6; no
   `READY_FOR_APPROVAL` package, no approval artifact, no execution
   authorization, and evaluator budget remains 104; selected historical
   evidence hashes remain pinned.
2. `test_phase_boundaries_and_statically_separated_modules_show_no_cycle` —
   source-level phase boundary checks, no request generation/approval/store
   requirement in pre-approval closure, AST import/call separation showing no
   circular authority path, and no transition/approval/execution API in the
   Wave 21 modules.
3. `test_synthetic_generation_reaches_ready_without_approval_or_budget` —
   synthetic fixture generation reaches `READY_FOR_APPROVAL` with
   `approval_issued=false`, `execution_authorized=false`, no approval artifact
   files, and evaluator cumulative count 104; Wave 14 package remains
   unchanged; generated files are synthetic only.
4. `test_strict_booleans_and_review_intake_tamper_fail_closed` — boolean
   type strictness (no truthy strings/ints) and tampered review-intake
   evidence are rejected.
5. `test_external_stage_rejects_missing_deferred_and_tampered_evidence` —
   Agent A stage verification: missing required evidence, deferred findings
   offered as pre-approval evidence, deferred/pass contradiction, and tampered
   historical payloads fail closed; main G6 remains unmet without Agent B.
6. `test_runtime_stage_preserves_historical_items_and_rejects_mutations` —
   Agent B runtime closure preserves all 9 historical open items and 13
   required pre-approval components; rejects missing, wrong, duplicated,
   unknown, or tampered historical readiness/verification/mapping inputs,
   target binding mismatches, and mutable input mutation.
7. `test_runtime_wave_field_is_required_and_strictly_integer_21` — missing and
   string-coerced `wave` fields fail closed (W21C-DEF-001 regression).
8. `test_request_package_condition_and_binding_tamper_fails_closed` — request
   package G6 conditions/IDs, phase boundaries, binding identity, source pins,
   approval claims, and all tamper mutations fail closed.
9. `test_generation_rejects_historical_overlap_nonempty_and_outside_paths` —
   generation rejects output overlap with historical evidence, non-empty
   output directories, paths outside the evidence root, symlinked historical
   directories, and unsafe target paths.
10. `test_package_relocated_inside_historical_evidence_is_rejected` — request
    package relocated into a Wave 19 historical evidence directory with
    rewritten manifest fails closed (W21C-DEF-002 regression).

## Integrity snapshot and historical evidence check

Re-run after the final frozen source fixes:

```bash
python3 r7-evidence/r7-wave21-agent-c-approval-dependency-qa/snapshot_wave14_20_evidence.py --check
```

Output (identical to the frozen Phase 1 snapshot, now confirmed post-fix):
43 evidence directories, 275 files, 6,091,662 bytes, overall manifest sha256
`d9209c0c120a2ed0558beb565b2ea393339e3c06a17ded5bbaa1594f225b28e1`,
`ok=true`, `wave14_19_matches_wave20_snapshot=true`,
`wave21_baseline_matches=true` (511 baseline rows). Wave 21 baseline manifest
sha256 remains
`14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`.
See `historical-snapshot-check.txt` and the immutable Phase 1
`evidence-integrity-snapshot.json`.

## Files in this directory

- `README.md` — this final report.
- `defect-to-test-mapping.tsv` — defect/counterexample-to-test mapping and final status.
- `test-run.log` — final frozen rerun commands, pins, counts, and snapshot check.
- `initial-test-run.log` — pre-fix 8-pass/2-fail discovery run and exact counterexamples.
- `source-snapshot.tsv` — Phase 1 observed Wave 20 pins and final frozen Wave 21 pins.
- `no-execution-statement.md` — final no-execution/accounting statement.
- `counterexample-plan.md` — Phase 1 static dependency plan.
- `snapshot_wave14_20_evidence.py` — Wave 14–20 + baseline integrity snapshot tool.
- `evidence-integrity-snapshot.json` — Phase 1 frozen evidence snapshot (unchanged).
- `historical-snapshot-write.txt`, `historical-snapshot-check.txt` — snapshot outputs.
- `wave20-manifest-check.txt` — read-only Wave 20 manifest verification output.
- `observed-baseline.tsv` — Phase 1 baseline metrics.
- `FILE-SHA.tsv` — manifest of this directory's files plus the independent test file; excludes itself.

All Agent C work is limited to the two owned paths above. The final manifest
was generated last, after all reports and logs were written.
