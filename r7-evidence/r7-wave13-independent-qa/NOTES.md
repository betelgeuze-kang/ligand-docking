# Wave 13 Independent QA (Agent C)

**Verdict: PASS** (no blockers; no open warnings after final B-doc refresh)

Scope: independent, read-only static QA of the Wave 13 approval/readiness/source contract set,
baseline SHA split, change scope, and evidence preservation. No molecular input loading, scoring,
docking, minimization, worker execution, network, or native extension loading was performed.
All mutations were in-memory only; the only files written are this directory's two report files.

**Final refresh:** Agent B updated `docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md` (new SHA
`490580b2947fd593430feed8c1f7364a7bd13ce7ce51cfa68b8d75af6ee5b778`) to state that the bridge reads
only already-loaded SF-1A artifacts plus static scorer-pin files. The earlier documentation WARN is
resolved; bridge code/tests are unchanged and 3 bridge tests pass. Re-audit after the doc change
still shows PASS, with the same scope counts (49 added, 5 changed, 0 unexpected).

## Inputs and exact hashes

- Approval request: `r7-evidence/r7-sf1b-wave13-approval/approval-request.json`
  `aa56106b153ed847e419118cc6a91008173de5573f462775ba1efec68dad8a67`
- Readiness: `r7-evidence/r7-sf1b-wave13-approval/readiness.json`
  `5a49fdf9e03e091c3db6a18adc14f2e3e22ae854221a29c2dd411639c473ad3f`
- Source pins: `r7-evidence/r7-sf1b-wave13-approval/source-pins.json`
  `5fe105e23d33279dc980e6c09e1b1a7cd9b8b35048dc0b7fb343ab56d5bdec28`
- Baseline JSON: `r7-evidence/r7-sf1b-wave13-baseline/baseline.json`
  `87fc82c27a23b58eba6c484376ee5242592b05f8d9d8bbf826e35a515afb953d`
- Baseline FILE-SHA: `r7-evidence/r7-sf1b-wave13-baseline/FILE-SHA.tsv`
  `2582ac7a047c99afaf85463c5d2d8fc0e2607dfdc0b271cbaadea854ebd92bd3`
- Approval FILE-SHA: `6dd5e99e72c9cb6b4288276c18cfa601ef0a45b5181e1976449254a6167aa393`
- Worker-fix FILE-SHA: `ba89c831faf3baf509727def3db0e5a7f0969728ac4d15965567e1cbbebf8760`
- B amendment doc: `docs/r7/R7-SF-1C-PRODUCT-BRIDGE-AMENDMENT.md`
  `490580b2947fd593430feed8c1f7364a7bd13ce7ce51cfa68b8d75af6ee5b778`
- W12 compatibility report:
  `r7-evidence/r7-sf1b-sf1c-compat-w12/audit-report.json`
  `4b9b3b25b5687f48879b061a5a78182b534fbd7141e3d4708b52b1ec5b46af8a` (matches lead's pin)

## Contract check (approval == readiness == observed source)

All six labels match 3-way; observed source constants were read statically (AST/source text, no
module execution):

| Label | Value |
| --- | --- |
| sf1b_context | `r7-sf1b-prepared-context/1.1.0` |
| context_conversion | `r7-sf1b-prepared-all-atom-conversion/1.0.0` |
| proposal_binding | `r7-sf1b-candidate-proposal-binding/1.0.0` |
| worker_serialization_dry_run | `r7-sf1b-worker-serialization-dry-run/1.0.0` |
| prepared_run_context | `r7-sf1b-prepared-run-context/1.0.0` |
| reentry_cli | `r7-sf1b-reentry/1.0.0` |

Readiness source hashes: 10 entries checked, 0 failures.

## Tamper detection (in-memory, no execution)

Each of the six approval labels was tampered individually to `<value>-TAMPERED`. Every case returned
`status=FAIL`, `ok=false`, `failure_count=1`, code `CONTRACT_MISMATCH`, `field=<label>` with exact
`before`/`after` values; CLI tamper cases exit nonzero (1), never 0. The three original Wave 12
mismatch IDs (`sf1b_context`, `context_conversion`, `proposal_binding`) were each rejected
separately; the other three were also rejected. A readiness-side contract tamper
(`source.contracts.sf1b_prepared_context_contract`) returned `READINESS_SOURCE_CONTRACT_MISMATCH`.

## Baseline SHA split

- `baseline_json_sha256` present and equals `baseline.json` actual (full 64 hex): PASS.
- `baseline_file_manifest_sha256` present and equals `FILE-SHA.tsv` actual (full 64 hex): PASS.
- Old ambiguous key `baseline_manifest_sha256` is rejected (`AMBIGUOUS_BASELINE_SHA_KEY`), verified
  by unit test.
- Baseline FILE-SHA entries: 25/25 verified against the baseline evidence tree; baseline source
  snapshot 24/24 files match `baseline.json`.

## Change-scope audit (ownership-aware)

Compared against the 24-file Wave 13 baseline manifest under repo root `.`, with explicit scopes
for new-file detection and role allowlists (MAIN/A/B/C). Final re-audit after the B doc refresh:
PASS, 0 unexpected.

- baseline files: 24; unchanged: 19; changed: 5; added: 49; deleted: 0
- allowed changes: 54 (14 MAIN, 35 A, 3 B, 2 C); unexpected: 0
- changed-vs-baseline files (all MAIN-owned/authorized):
  - `betelgeuze_engine_v2/docking/external_real_scorer_worker.py`
  - `tests/unit/test_r7_sf1b_sf1c_compat_w12.py`
  - `tools/r7/build_sf1b_wave12_package.py`
  - `tools/r7/check_sf1b_readiness.py`
  - `tools/r7/run_sf1b_prepared_reentry.py`
- 49 added files include 37 new Wave 13 evidence files (approval 7, baseline 26, worker-fix 4) and
  12 new source/test/tool/doc files; full list is in `qa-report.json` under
  `scope.changes.added`. Note `tools/r7/audit_sf1b_sf1c_compatibility.py` and
  `tests/unit/test_r7_independent_wave7_worker.py` are not in the 24-file baseline manifest and
  therefore appear as added/unbaselined (MAIN-owned), not changed.
- `r7-wave13-independent-qa/` (this directory) is a new C-owned output and is outside the audit
  snapshot that produced the 49 count.

## Evidence preservation / overwrite guard

- Approval, baseline, and worker-fix `FILE-SHA.tsv` manifests verify fully (6/6, 25/25, 3/3).
- W12 `FILE-SHA.tsv` (`8d1a11d1...88536`): all 5 W12 evidence files match, including the report SHA
  above. Two source/test pins are stale because MAIN made authorized Wave 13 updates:
  - `tools/r7/audit_sf1b_sf1c_compatibility.py` expected `937d2da9...` actual `97d4905d...`
  - `tests/unit/test_r7_sf1b_sf1c_compat_w12.py` expected `b3078464...` actual `c7b32674...`
  No W12 evidence file bytes changed; W12 report was read immutably.
- Write guard on existing `approval-request.json`: identical bytes -> `ALLOW/allow_identical`;
  differing bytes -> `REFUSE/OVERWRITE_DIFFERENT_BYTES`, `wrote=false`, `write_attempted=false`.
  Unit tests cover idempotent rewrite, differing rejection, manifest mismatch, and new-target
  policy. No real evidence file was modified by this QA.

## B bridge source check (final)

- Execution safety: PASS. Bridge imports only `WORKER_REQUEST_CONTRACT` and `build_worker_payload`
  from the worker; it does not start a worker, import/load/execute a native scorer, or call
  scoring/docking. B test monkeypatches `_run_worker`/`score_pose` and asserts
  `worker_calls==0`, `scorer_calls==0`, `worker_invoked=False`, `scorer_called=False`;
  all 3 bridge tests passed after the doc refresh.
- Claim safety: PASS (resolved). The amended doc lines 56-60 now say: the bridge never starts a
  worker, imports/loads/executes a scorer or native extension, or calls scoring/docking; it reads
  only already-loaded SF-1A artifacts plus static scorer-pin files required by
  `verify_scorer_identity_pin` (scorer source, native-extension bytes, and `Cargo.lock`); it does
  not import, load, or execute the native extension. This matches the observed static pin-file
  reads (`external_real_scorer_inputs.py:633`, `:611-619`, `:314-334`).
  The earlier WARN is resolved; no open B-bridge claim issue remains.

## Tests run (all exit 0, no network, no real execution)

Pattern: `PYTHONDONTWRITEBYTECODE=1 python3 -m pytest <file> -q -p no:cacheprovider`

- `tests/unit/test_r7_wave13_independent_qa.py`: 30 passed in 0.88s
- `tests/unit/test_r7_wave13_approval_correction.py`: 16 passed in 1.75s
- `tests/unit/test_r7_independent_wave7_worker.py`: 45 passed in 1.75s
- `tests/unit/test_r7_sf1b_sf1c_compat_w12.py`: 17 passed in 0.39s
- `tests/unit/test_r7_sf1b_sf1c_product_bridge.py`: 3 passed (re-run after doc refresh)
- `tests/unit/test_r7_wave13_worker_fix_audit.py`: 2 passed in 0.51s

Total: 113 passed.

## Limitations

- Static/synthetic QA only; no real molecular input, scoring, docking, minimization, worker, or
  native execution was authorized or performed.
- Scope audit is limited to the 24-file Wave 13 baseline manifest plus explicit new/evidence scopes;
  it is not a full-repository snapshot.
- W12 source/test pin drift noted above is a manifest pin mismatch, not evidence corruption.
- This QA tool/report was produced without modifying any existing production, test, or evidence
  file; only this new directory was created.
