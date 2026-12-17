# Wave 17 Agent C — Independent QA (P0-1, P0-2, P0-3)

## Purpose and ownership

Independent, read-only QA for the Wave 17 P0 review findings in the SF-1B ->
SF-1C bridge.  Agent C owns only:

- `tests/unit/test_r7_wave17_independent_qa.py` (new synthetic test file)
- `r7-evidence/r7-wave17-agent-c-independent-qa/**` (this evidence package)

Agent C did **not** edit product source, shared fixtures, Wave 14/15/16
evidence, the baseline manifest, or any Agent B/A artifact.  Product code was
read only.  All execution is synthetic: no scorer, native evaluator, CASF
data, docking, molecular computation, network, or GPU was used.  See
`no-execution-statement.md`.

Baseline read before work:
`r7-evidence/r7-wave17-baseline/FILE-SHA.tsv`
sha256 `2f7dfb6f5c0b56cc036c5cfd2c6d96bb73f82c81c2f5a79950e33900f87f56ad`
(495 entries).  Its product source hashes are the Wave 17 pre-wave snapshot,
not the final frozen source.

## Final frozen source snapshot

Lead confirmed the source frozen after Agent B's final implementation and
MAIN's stale-pin update:

| path | sha256 |
|---|---|
| `betelgeuze_engine_v2/docking/external_real_scorer_entry.py` | `1fdc461372cbbd707082e517c231e8b0866cf714504127a2641634fafabfc34c` |
| `betelgeuze_engine_v2/docking/external_scoring_runner.py` | `ed3e6bfa0a8fbb1471e5d50b619231f2bcbe218a1150a50be8ccecca27435e1f` |
| `tests/unit/test_r7_wave17_independent_qa.py` | `4358e092d8e46fbb8112ce04f6a52f3fcd498473242d2a2493f85e26c70a7a78` |
| `tests/unit/test_r7_wave17_ledger_binding.py` (Agent B) | `4c7cbdd097b45a2388db323082977c2cf9fb76f2daa657337d3a315d59895c53` |

Worktree HEAD at the final run: `b1ed53c56fc07d6239695eb5b3e4c942a3f07d07`.

## Independent test suite

File: `tests/unit/test_r7_wave17_independent_qa.py` — **21 tests**, all
synthetic, no skip/xfail.

Command and final result:

    python3 -m pytest -q tests/unit/test_r7_wave17_independent_qa.py
    21 passed in 2.09s

Coverage by group:

- **P0-1 (14 tests)** — approval/ledger/root/store/kind bindings:
  - approval binds `ledger_root_sha256`, `approval_binding_store_sha256`,
    and `approval_binding_store_kind`; production store is initialized and
    bound;
  - direct store/binding helpers enforce expected kind/production
    requirement without creating a binding on rejection
    (`initialize_approval_binding_store`,
    `verify_approval_binding_store_identity`,
    `check_approval_ledger_binding`);
  - `create(..., require_production_binding=True)` rejects a synthetic
    store before writing store metadata or an approval artifact;
  - `verify_execution_approval` rejects a synthetic approval under
    `require_production_binding`, while the identity gate still runs first
    for existing Wave 15 identity-refusal tests;
  - default real run (`scorer_factory=None`) rejects a synthetic store
    **before** ledger, monitor, factory, or counter side effects;
  - production-classified store + real approval run succeeds and publishes
    a verified result;
  - changing the binding-registry environment override, removing the store,
    changing store identity/metadata, or shifting the temp/production path
    boundary after approval fails closed before side effects;
  - bound approval reuse across ledger roots is rejected;
  - synthetic and production store namespaces are separated;
  - legacy mock approval keeps four mock calls; strict real default rejects
    the synthetic approval;
  - direct `claim_approval(..., require_production_binding_store=True)`
    rejects a synthetic ledger before claim/ledger writes and accepts a
    production claim.

  Per lead's Wave 17 compatibility decision, `is_production_seam=True`
  factories remain the explicit compatibility path for existing Wave 15/16
  positive tests; strict production means `scorer_factory=None` (real path).
  Synthetic store enforcement applies to both; the identity gate remains
  ahead of the store-kind gate.

- **P0-2 (3 tests)** — verify before publish:
  - spy confirms `verify_sf1_result_payload` runs before `publish_result`
    on the normal success path;
  - a raised final verification failure prevents publication and preserves
    separate review evidence with `CONTRACT_VIOLATION` /
    `REVIEW_REQUIRED` (review artifact under the ledger's review directory,
    including the unverified payload digest/evidence);
  - the same is verified for the partial-publish path:
    `publish_partial_if_any` cannot publish an unverified result, and
    failure evidence is preserved.

- **P0-3 (4 tests)** — live evaluator counter accounting:
  - normal success takes a fresh counter snapshot;
    `native_evaluator_calls_after - before` equals the simulated real calls;
  - a successful call followed by resource-limit partial publish records the
    fresh post-call counter (not stale/None) and the published partial
    carries explicit accounting;
  - normal completion with a failed counter query is explicit/unknown
    (`REAL_COUNTER_UNAVAILABLE` / lookup error) and cannot be treated as
    normal completion;
  - partial completion with a failed counter query is likewise
    explicit/unknown, not normal.

Test-side isolation: an autouse fixture points
`BETELGEUZE_SF1_APPROVAL_BINDING_REGISTRY` and the temp-file module proxy at
this test's `tmp_path`, and an autouse `scorer_factory` marker avoids any
ambient real scorer.  Tests that need a production-classified ledger use a
pytest `tmp_path` ledger while temporarily classifying the temp root as
production; they do not touch a real production ledger or scorer.

## Initial results vs final results

The first C run was deliberately recorded while Wave 17 implementation was
still in progress.  It produced **6 failed, 13 passed** in 2.69s (P0-1
production pin/verify/real-run/env/reuse/legacy tests).  A harness tempfile
proxy defect was then fixed by Agent C; a subsequent snapshot was 1 failed,
18 passed (legacy test reusing one approval across mock and real runs), fixed
by using separate artifacts.  Historical details, including the 8 failed/89
passed intermediate Wave 14/15 regression snapshot and its two causes
(identity-gate ordering and declared source pins), are in
`initial-run-history.log`.  These were historical snapshots, not final
defects: all are resolved in the frozen snapshot.  Agent C did not edit any
shared test or product file to obtain the final result; MAIN/lead updated the
declared Wave 15 drift pin and MAIN added the production-boundary fixture for
Wave 5-7.

## Final verification commands and results

All recorded verbatim with timestamps and hashes in `test-run.log`:

| scope | files | result |
|---|---:|---|
| Agent C independent QA | 1 | **21 passed** (2.10s) |
| Agent A closure + Wave 16 data-contract | 2 | **26 passed** (2.88s) |
| B targeted + Wave 15/16 controls + C | 6 | **85 passed** (5.84s) |
| Expanded Wave 14-17 controls | 14 | **159 passed** (8.51s) |
| Wave 5-7 production suites | 4 | **106 passed** (4.43s) |
| Combined all 18 files | 18 | **265 passed** (11.58s) |

`python3 -m py_compile` on the runner, entry, and new test file: exit 0.
No skips or xfails in the C suite.

Agent B's evidence package (`r7-evidence/r7-wave17-agent-b-ledger-binding/`)
was independently checked: its 7-entry manifest matches its files on disk,
its Agent B test file hash matches, its evidence statements agree with the
implemented strict/default rules, and its 7 targeted tests pass in the final
reruns.  Agent B's own historical test log predates MAIN's conftest fix and
records Wave 5-7 failures that are no longer present in the final C rerun.

## Wave 15 historical drift and reproducers

Kept read-only and classified with `wave15_historical_drift_analyzer.py`:
5 work-product manifests, 35 entries, **21/21 Wave 15 evidence entries
preserved**, 7 current-source matches, 7 historical source drifts over 4
unique paths, 0 missing.  The four paths and pins are in
`wave15-historical-drift-classification.md`; the Wave 15 evidence itself was
never re-pinned by Agent C.

Both Wave 15 read-only reproducers were rerun and compared semantically:
data-contract audit (116 rows, 13/13 synthetic checks, 9 blockers + 1 gap
unchanged, 0 product/scientific) and Wave 14 request revalidation (status
`WAVE14_REQUEST_STALE_REVALIDATED`, 6/6 manifest, 8/8 controls resolved,
10 remaining rows, executable=false/ready=false).  Both are semantically
equal to the historical reports with 6 expected hash-reflection differences
and 0 unexpected differences.  Outputs and comparison: see file inventory.

## Agent A closure verification

Agent A's Wave 17 closure artifact
(`r7-evidence/r7-wave17-agent-a-data-contract/`) was independently verified
in the final frozen snapshot (`verify_agent_a_closure.py` →
`agent-a-closure-verification.json`):

- Manifest: **10/10 entries match** on disk; Agent A's `audit-report.json`
  is **byte-identical** to Agent C's read-only regeneration
  (`1266af7b566e35930135b98f2e118133b46331fbf5e00dbc89884fc930835e4b`).
- Baseline drift: **exactly 4 paths** — `external_real_scorer_entry.py`,
  `external_scoring_runner.py`, `test_r7_wave15_data_contract.py`, and
  `test_r7_wave15_execution_controls.py`. The new `tests/unit/conftest.py`
  (and Wave 17 test/tool/doc files) are outside the Wave 17 baseline. The
  four legacy Wave 5-7 test files (`test_r7_sf_wave5_entry.py`,
  `test_r7_independent_wave6_contract.py`,
  `test_r7_independent_wave6_integration.py`, `test_r7_sf_wave7_worker.py`)
  were verified to match their **exact Wave 17 baseline hashes**.
- Closure: row classes **A=1, B=58, C=33, D=24** (116 rows);
  `LIGAND-REFERENCE-001` is `RESOLVED_IN_WAVE17_SOURCE_CONVERTER_SCOPE`;
  remaining **8 blockers + 1 gap**; zero product-value materialized rows and
  zero scientifically validated rows; no full product/authority objects
  stored.
- The four Wave 17 data-contract tests plus the frozen Wave 16 data-contract
  suite pass **26 passed**; the independent Wave 16 stored-object scan
  reports `product_object_hits=[]`, `authority_object_hits=[]`, and no parse
  errors. The Wave 17 JSON report and evidence keep only schema-less facts,
  hashes, fingerprints, counts, booleans, and validation lists.
- Per lead's confirmation, Agent A intentionally removed
  `materialized-reference-binding.jsonl` to preserve the Wave 16 frozen
  scanner / no-stored-product-object guarantee. Full product object shapes
  are **not** persisted. Agent C independently rebuilt the reference and
  receptor systems from pinned SF1A JSON (without importing Agent A's tool)
  and found every computed value — reference/receptor system hashes,
  coordinate digest, frame id, ligand/residue/mapping digests, and binding
  fingerprint — equal to Agent A's report facts. See
  `agent-a-closure-reproduction/verify_reference_binding.py` and
  `agent-a-closure-reproduction/reference-binding-independent-check.json`.
- No `PINNED` claim or authorized-run claim was found; "authorized run"
  occurrences are explicit absence/gate statements. Wave 15 evidence was
  preserved and not re-pinned by Agent C or Agent A.

## Evidence inventory and reproducibility

- `test-run.log` — final authoritative commands/results and source/test hashes.
- `initial-run-history.log` — historical initial/intermediate failures and
  resolutions (not final verdict).
- `defect-to-test.tsv` — P0-1/P0-2/P0-3/regression requirement-to-test map,
  initial and final status.
- `no-execution-statement.md` — synthetic-only / no-execution declaration.
- `wave15-historical-drift-classification.md` — evidence-preservation and
  drift classification, plus reproduction reconciliation.
- `wave15_historical_drift_analyzer.py`, `wave15-historical-drift.json`,
  `wave15-historical-drift.tsv`, `wave15-evidence-preservation.tsv`.
- `wave15_reproduction_compare.py`, `wave15-reproduction-comparison.json`,
  `wave15-reproduction-comparison.tsv`.
- `wave15-data-contract-reproduction/audit-report.json`.
- `wave15-request-revalidation-reproduction/` (revalidation outputs).
- `verify_agent_a_closure.py`, `agent-a-closure-verification.json` —
  independent Agent A manifest/closure/drift/legacy-restore verification.
- `agent-a-closure-reproduction/audit-report.json` — read-only regeneration
  of Agent A's report (byte-identical).
- `agent-a-closure-reproduction/verify_reference_binding.py`,
  `agent-a-closure-reproduction/reference-binding-independent-check.json` —
  independent pinned-SF1A reference/receptor reconstruction.
- `verification-report.json` — machine-readable final verification summary.
- `FILE-SHA.tsv` — this package's final file manifest (covers the Agent C
  test file and all package files except this manifest itself).

Reproduction commands (run from the worktree root; they only read product
source and write inside this evidence directory):

    python3 r7-evidence/r7-wave17-agent-c-independent-qa/wave15_historical_drift_analyzer.py \
      --root . --out-dir r7-evidence/r7-wave17-agent-c-independent-qa

    python3 tools/r7/audit_sf1b_sf1c_data_contract_wave15.py \
      --out r7-evidence/r7-wave17-agent-c-independent-qa/wave15-data-contract-reproduction/audit-report.json \
      --no-matrix

    python3 tools/r7/revalidate_sf1c_wave14_request.py \
      --out-dir r7-evidence/r7-wave17-agent-c-independent-qa/wave15-request-revalidation-reproduction

    python3 r7-evidence/r7-wave17-agent-c-independent-qa/wave15_reproduction_compare.py

    python3 tools/r7/audit_sf1b_sf1c_data_contract_wave17.py \
      --out r7-evidence/r7-wave17-agent-c-independent-qa/agent-a-closure-reproduction/audit-report.json

    python3 r7-evidence/r7-wave17-agent-c-independent-qa/agent-a-closure-reproduction/verify_reference_binding.py

    python3 r7-evidence/r7-wave17-agent-c-independent-qa/verify_agent_a_closure.py

    python3 -m pytest -q tests/unit/test_r7_wave17_independent_qa.py
    python3 -m pytest -q tests/unit/test_r7_wave17_data_contract.py tests/unit/test_r7_wave16_data_contract.py
