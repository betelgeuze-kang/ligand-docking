# Wave 20 Agent C independent QA — final evidence (Phase 2 + supplementary)

Date: 2026-12-16 (Asia/Seoul)

## Verdict

**COMPLETE — 145/145 independent QA cases pass against the current Wave 20
source, with no real execution and no edits to shared source, shared tests, or
Wave 14–19 evidence.**

Source/test state used for the final run (current at 2026-12-16T06:16Z; source
freeze signal pending if MAIN changes anything further):

| path | bytes | sha256 |
| --- | ---: | --- |
| `tools/r7/sf1c_wave20_g6_evidence_contract.py` | 72810 | `654aff32957fe088999f917e7d5fb2dd8476652e3378c2b8ad0ad1df6b06c29c` |
| `tools/r7/sf1c_wave20_runtime_closure_contract.py` | 52654 | `e16d1f860aaf37136255dd9022112070d1c9857598e6a50dc93e3ddf88e6c16d` |
| `tools/r7/sf1c_wave20_request_lifecycle.py` | 87647 | `938dea4ba8e866d0dbe2139dbee03fd095a949d8f59add9a75a1598774048d7a` |
| `tests/unit/test_r7_wave20_g6_evidence_contract.py` | 39904 | `51574aaa3ecb652fde7d3a24a2f7e0cfc2e8c474b64cfb36c5a255d5c91e10b2` |
| `tests/unit/test_r7_wave20_runtime_closure_contract.py` | 23586 | `4f9ce53b825a098b065c98e0582146ead6a7ce49cd4b3be7dc49a61c2480a94d` |
| `tests/unit/test_r7_wave20_request_lifecycle.py` | 21889 | `0097f87730629c66efd933e4cd979ca22d4ad697221c760ecc667682f0e66c7e` |
| `tests/unit/test_r7_wave20_independent_qa.py` | 60839 | `9a798f679108cba960ca1ef978f566bc665b6f97e7b9561cf9c509e2d10c01cd` |

- Owned test file: `tests/unit/test_r7_wave20_independent_qa.py`
  - 31 test functions, 145 parametrized cases, no skips/xfails
  - final command: `python3 -m pytest -q tests/unit/test_r7_wave20_independent_qa.py`
  - final result: `145 passed in 5.51s` (`test-run.log`)
- Targeted regression (all Wave 19 and Wave 20 unit suites, 8 files):
  `339 passed in 9.60s` (`targeted-regression.log`)
- Evaluator cumulative count remains **104**; no scorer, evaluator, native
  worker, CASF, docking, or molecular execution was performed.
- Integrity: Wave 20 baseline 511/511 rows; Wave 14–19 snapshot 36 dirs /
  220 files / 5,667,780 bytes, `ok=true`; 10 evidence manifests /
  1,083 rows verified with 0 mismatches
  (`historical-snapshot-check.txt`, `wave19-manifest-check-output.txt`).

## Supplementary Wave 20 QA coverage (lead m03151/m03185)

The earlier circular pre-approval G6 dependency for `PRODUCT-INTEGRATION-001`
is now explicitly deferred to post-execution verification. Independent QA
confirms the corrected split and guards:

1. **Synthetic fixture (8 pre-approval findings / 14 evidence records):**
   `_write_external_fixture` omits `PRODUCT-INTEGRATION-001` by default; the
   runtime closure fixture still closes all 9 historical items.
   `test_external_positive_synthetic_fixture` asserts 8 items / 14 evidence
   records, required IDs equal the 8 pre-approval IDs, and deferred
   `PRODUCT-INTEGRATION-001`. `test_lifecycle_generation_reaches_only_ready_for_approval`
   asserts G6 `met=true`, `DRAFT_BLOCKED` before generation, only
   `READY_FOR_APPROVAL` after generation, and Wave 14 unchanged.
   The default A contract (no deferral) remains 9 findings / 16 records
   (`test_external_default_contract_requires_all_nine_findings`).
2. **Deferred/POST_EXECUTION/partition regressions:**
   - pre-approval manifest containing `PRODUCT-INTEGRATION-001` evidence fails
     (`deferred_finding_not_preapproval_evidence:PRODUCT-INTEGRATION-001`);
   - a `POST_EXECUTION` record still fails;
   - unknown, duplicate, non-string, or bare-string deferred IDs fail closed
     without shrinking the required set;
   - `test_lifecycle_g6_requires_both_valid_external_and_runtime_evidence`
     covers deferred evidence and POST_EXECUTION record failures;
   - a monkeypatched A result with a wrong required/deferred partition yields
     `EXTERNAL_EVIDENCE_PRE_APPROVAL_PARTITION_MISMATCH`, G6 false, generation
     blocked, and no output directory.
3. **Report fields bound to the partition:** the report exposes
   `data_contract.pre_approval_evidence_finding_count == 8`,
   `data_contract.post_execution_deferred_finding_ids == ["PRODUCT-INTEGRATION-001"]`,
   `external_evidence_manifest.required_finding_ids` (8) and
   `deferred_finding_ids` (1); `external_dependencies` has 9 rows — 8 marked
   `PRE_APPROVAL` with `required_external_evidence_present=true`, and
   `PRODUCT-INTEGRATION-001` marked `POST_EXECUTION_DEFERRED` with
   `required_external_evidence_present=false`. G6 is met only when A's 8-finding
   semantics and B's runtime closure are both valid.
4. **Historical evidence isolation:** `generate_request_package` rejects a fresh
   child path under Wave 14–19 evidence top-level directories with
   `HISTORICAL_EVIDENCE_ISOLATION` (tested with
   `r7-evidence/r7-wave19-agent-a-closure-criteria/new-output`); allowed Wave 20
   output under `r7-evidence/r7-wave20-...` still generates and validates.
   The earlier advisory observation `WF20-C-OBS-001` is resolved.
5. **Evidence refresh:** snapshot, source hashes, README, validation report,
   test logs, defect map and `FILE-SHA.tsv` were regenerated; Wave 14–19
   evidence was not modified (`snapshot_wave14_19_evidence.py --check` ok;
   manifests 10 / 1,083 rows OK).
6. **Final counts/hashes:** recorded above and in `validation-report.json`;
   targeted regression 339 passed.

## Deferred-partition clarification

The supplementary signal initially described “8 findings / 16 evidence records
when deferred”; the lead corrected this to **8 findings / 14 evidence records**.
Independent reading of `closure-criteria.json` confirms 9 findings / 16 class
entries total; `PRODUCT-INTEGRATION-001` contributes 2 classes
(`RUNTIME_REQUIRED`, `AUTHORITY_REQUIRED`) and is deferred, leaving 8 findings /
14 pre-approval evidence records. Tests assert 8/14 for the deferred fixture and
9/16 for the default contract.

## Original coverage (Phase 2)

The suite constructs only synthetic fixtures under `tmp_path`; it never invokes
a scorer or the repository's default `write_evidence` output.

- **Agent A external-evidence contract:** positive synthetic manifest,
  structured missing result, malformed inputs, resealed semantic tampering
  (status/phase/scope/origin/binding/validity/schema/class/finding/approval
  ID), hash-vs-semantic independence, exact finding/evidence set, path safety,
  and synthetic-not-real scope rejection. Default 9 findings / 16 records and
  deferred 8 / 14 partition behavior are covered.
- **Agent B runtime-closure contract:** positive 9-item closure, missing /
  duplicate / unknown verification or mapping items, item kind, approval
  status/id, scope/origin, target binding, validity/revocation, schema/contract,
  receipt path/hash, verification↔mapping links, pinned historical readiness
  (tampering does not promote or rewrite), and optional historical arrays.
- **MAIN request/lifecycle:** real repository stays `DRAFT_BLOCKED`; synthetic
  in-repo root rejected; G6 requires both A and B; valid synthetic generation
  reaches only `READY_FOR_APPROVAL` with no approval/execution flags; Wave 14
  manifest unchanged; missing/invalid parameters fail closed; tampered
  pre-approval inputs and package claims rejected; output safety protects
  outside-root, Wave 14, Wave 19 request, non-empty targets, and all Wave 14–19
  evidence top-level dirs.

## Initial runs and test-side corrections

Recorded for transparency; all are retained in this directory:

- `initial-test-run.log`: 1 failed, 78 passed — test expected a structured MAIN
  report for `historical_readiness_tamper`, but MAIN raises explicit
  `LifecycleInputError`; test corrected to assert explicit rejection/no output.
- `expanded-test-run2.log`: 1 failed, 134 passed — fixture mutation for
  `verification_kind_wrong` preserved the expected kind; corrected to flip it.
- `expanded-test-run3.log`: 135 passed — intermediate Phase 2 run.
- `supplementary-initial-test-run.log`: 1 failed, 144 passed — the new output
  isolation test asserted a pre-existing Wave 14 path did not exist; corrected
  to assert absence only for newly created targets while still verifying
  historical trees are unchanged.
- `test-run.log`: final 145 passed (5.51s, exit 0).
- `targeted-regression.log`: final Wave 19 + Wave 20 regression, 339 passed
  (9.60s, exit 0).

## Observations and limits (not counted as passing tests)

- **WF20-C-CLAR-001 (task-text correction):** the “8 findings / 16 evidence
  records” phrasing was corrected to 8 / 14; independent mapping confirms
  9 findings / 16 total class entries. See clarification above.
- **WF20-C-LIM-001 (not expressible):** A/B record schemas expose no self-hash,
  cryptographic signature, or approval-artifact bytes; no invented fields were
  assumed.
- **WF20-C-LIM-002 (explicit failure surface):** MAIN surfaces malformed or
  missing pre-approval inputs and pin mismatches as explicit
  `LifecycleInputError` / `RequestGenerationBlocked`; A/B return structured
  `met=false`. Both are fail-closed and asserted as such.
- **WF20-C-OBS-001:** resolved in the supplementary update by the
  `HISTORICAL_EVIDENCE_ISOLATION` guard; regression test included.

## Final recertification after MAIN finalization (2026-12-16)

MAIN regenerated `r7-evidence/r7-sf1c-wave20-request-lifecycle/FILE-SHA.tsv`
after the source/document freeze and created the MAIN integration evidence.
C re-certified the final state as requested:

- Certified Wave 20 manifests (row-by-row, current files):
  - `r7-evidence/r7-wave20-baseline/FILE-SHA.tsv` — 511 rows, sha256
    `14b09892c44fe5f379dd0a84223344c1198f15030ac61a5a4bdcde03f4eb46fd`
  - `r7-evidence/r7-wave20-agent-a-evidence-contract/FILE-SHA.tsv` — 7 rows,
    sha256 `e7e1cfd4a9982f6157cc23af14fd1b7d14e74199cca9ee17ce16433cfd4fc757`
  - `r7-evidence/r7-wave20-agent-b-runtime-closure/FILE-SHA.tsv` — 7 rows,
    sha256 `57079508f09b6ff073ca487016f33a34b89dd07f0bd3fb1fbb22d5a2e591a635`
  - `r7-evidence/r7-sf1c-wave20-request-lifecycle/FILE-SHA.tsv` — 9 rows,
    sha256 `f23a4d74ecf363545be1f084ca03aa0656911149aa8007be5a25ff837620cceb`
    (supersedes historical `e9770f6829932b46b2b4eb51024c02cf2d90062dee56bb400d808b7efcc3dbfe`;
    lifecycle-report rank hash is `d60c0ee78714f5cc9eb6d543bc95fa264dcb3f97011ce098f221ac3090c3b98a`)
  - this directory's `FILE-SHA.tsv` — 23 entries (self-referential; final C
    manifest sha256 is reported in the handoff and is not embedded here)
- New receipts: `final-wave20-manifest-checks.tsv` (certified rows) and
  `final-manifest-check.txt` (summary, including the informational MAIN
  integration observation). The final C manifest is regenerated after those
  receipts are written and then verified read-only against every row.
- **Historical counts preserved:** the earlier 10-manifest / 1,083-row result in
  `wave19-manifest-checks.tsv`, `wave19-manifest-check-output.txt`, and the
  `manifests` field of `validation-report.json` is the pre-finalization check.
  It contained the old lifecycle manifest `e9770...` and did not include the
  MAIN integration manifest; it is retained as history and superseded by the
  final recertification above.
- **MAIN integration is informational only:** its manifest was observed
  mid-finalization (sha256 `d3218068bac70882eb188e2faa77667108904bb5b9ca175388839ed7e1610198`
  at 2026-12-16T15:29+09:00; verification-report `839115...` at that time). It
  is not a C-certified immutable input; reviewer/MAIN verifies the final
  manifest after this C evidence is cited.
- Source/test hashes are unchanged from the 145-test run, so no test rerun was
  needed: independent QA remains 145/145; targeted regression remains 339/339.
  Wave 14–19 snapshot remains `ok=true`; Wave 20 baseline remains 511/511.
- `source-snapshot.tsv` / `validation-report.json` retain the phase-2 run
  records; the final recertification adds the current lifecycle manifest row
  and a `final_recertification` section without altering earlier test counts.

## Reproduce

```bash
python3 -m pytest -q tests/unit/test_r7_wave20_independent_qa.py
python3 -m pytest -q tests/unit/test_r7_wave19_*.py tests/unit/test_r7_wave20_*.py
python3 r7-evidence/r7-wave20-agent-c-independent-qa/snapshot_wave14_19_evidence.py --check
python3 r7-evidence/r7-wave20-agent-c-independent-qa/verify_wave19_manifests.py
python3 r7-evidence/r7-wave20-agent-c-independent-qa/verify_final_wave20_manifests.py --check
```

Key evidence files: `test-run.log`, `targeted-regression.log`,
`supplementary-initial-test-run.log`, `source-snapshot.tsv`,
`validation-report.json`, `defect-to-test.tsv`,
`historical-snapshot-check.txt`, `wave19-manifest-check-output.txt`,
`wave19-manifest-checks.tsv`, `final-wave20-manifest-checks.tsv`,
`final-manifest-check.txt`, `no-execution-statement.md`,
`evidence-integrity-snapshot.json`, and `FILE-SHA.tsv` (manifest of this
directory, excluding itself).

Historical snapshot writes its own `evidence-integrity-snapshot.json` (outside
the Wave 14–19 scope) and compares the Wave 14–18 subset with the frozen Wave 19
snapshot; the latest write/check outputs are in
`historical-snapshot-write.txt` / `historical-snapshot-check.txt`.

Ownership: only `tests/unit/test_r7_wave20_independent_qa.py` and
`r7-evidence/r7-wave20-agent-c-independent-qa/**` were created/modified. No
shared product source, shared test, baseline, or Wave 14–19 evidence file was
modified.
