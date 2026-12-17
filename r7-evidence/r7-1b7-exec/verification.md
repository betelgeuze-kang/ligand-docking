# R7-1B REV7 execution-control static verification

- verification contract: `r7-1b7-execution-control-verification/1.0.0`
- verdict: **VERIFIED** (26/26)
- runner contract: `r7-1b7-run/3.1.0`
- correspondence contract: `r7-1b7-correspondence/1.0.0`
- selection contract: `r7-1b7-selection-rules/1.0.0`
- frame evidence contract: `r7-1b6-frame-evidence/1.0.0`
- complex freeze contract: `r7-1a3b-correspondence/1.0.0`
- complex freeze sha256: `a86603af4a4e69eaa3c09e0089de72f2395a15efe4f289af54d7bb4e3ebc1c30`
- approved targets: `1gpk, 2xb8, 3b27, 3uo4, 4ivc`
- default budget: `900.0` s; per-file cap: `30.0` s
- frozen manifest sha256: `182f37cc7359e879ecc38d25d63dd397ba0086ee0fbbe445f999416f959bb47c` (370 rows)

Every case is built from in-memory synthetic fixtures. No CASF input is
loaded or deserialised and no scorer/docking/minimisation runs.

## Cases

### PASS `preflight-failure-only-sidecar`

a failed preflight writes only a preflight-failure sidecar; no claim/result/rows and no loader call

- expected: 
- observed: `{"calls": [], "files": ["run-bad-preflight.preflight-failure.json"], "status": "ABORTED_PREFLIGHT"}`

### PASS `run-id-reuse-blocks-all-artifacts`

any existing claim/result/rows/preflight artifact refuses the run id before validation, with no writes

- expected: 
- observed: `{".claim": {"calls": [], "files": ["run-guard-0.claim"], "raised": true, "unchanged": true}, ".json": {"calls": [], "files": ["run-guard-1.json"], "raised": true, "unchanged": true}, ".preflight-failure.json": {"calls": [], "files": ["run-guard-4.preflight-failure.json"], "raised": true, "unchanged": true}, ".preflight.json": {"calls": [], "files": ["run-guard-3.preflight.json"], "raised": true, "unchanged": true}, ".rows.tsv": {"calls": [], "files": ["run-guard-2.rows.tsv"], "raised": true, "unchanged": true}}`

### PASS `completed-run-reuse-untouched`

a completed run id cannot be reused; all existing artifacts stay byte-identical and no loader runs

- expected: 
- observed: `{"first_status": "COMPLETED", "raised": true, "second_calls": [], "unchanged": true}`

### PASS `failed-preflight-run-id-not-reusable`

an aborted preflight run id stays refused/unchanged even after the input is fixed

- expected: 
- observed: `{"files": ["run-fail-once.preflight-failure.json"], "raised": true, "status": "ABORTED_PREFLIGHT", "unchanged": true}`

### PASS `preflight-result-before-claim`

the PREFLIGHT_OK sidecar exists before claim_run is invoked

- expected: 
- observed: `{"observed": {"claim_exists": false, "preflight_exists": true}, "preflight_contract": "r7-1b7-run/3.1.0"}`

### PASS `preflight-sidecars-never-overwritten`

preflight result/failure sidecars use exclusive creation and preserve existing bytes

- expected: 
- observed: `{"failure": "old-failure\n", "result": "old-result\n", "result_raised": true}`

### PASS `tsv-escape-roundtrip`

tabs/newlines/CR/backslashes are escaped and strictly inverted; malformed escapes reject

- expected: 
- observed: `{"escaped": "a\\tb\\nc\\rd\\\\e; trailing\\\\", "malformed_rejected": ["bad\\x", "trailing\\"], "recovered_matches": true}`

### PASS `tsv-reader-rejects-malformed`

the TSV reader rejects wrong header, wrong field count, bad escapes and empty files

- expected: 
- observed: `{"bad-escape": "rejected", "empty": "rejected", "wrong-fields": "rejected", "wrong-header": "rejected"}`

### PASS `tsv-writer-escapes-row-cells`

the writer emits exactly one physical line per row and round-trips tabs/newlines/backslashes

- expected: 
- observed: `{"detail": "bad\tformat\nline\\end", "physical_lines": 2}`

### PASS `failure-row-helper-full-contract`

every failure row carries 35 columns, metric_contract and the rule-derived eligibility

- expected: 
- observed: `{"alias_eligibility": "EXCLUDED_REFERENCE_ALIAS", "numbered": {"FAILED": {"eligibility": "EXCLUDED_MISSING_CORRESPONDENCE_STATUS", "keys_ok": true, "metric_contract": "r7-1b7-correspondence/1.0.0"}, "FORMAT_MISMATCH": {"eligibility": "EXCLUDED_FORMAT_MISMATCH", "keys_ok": true, "metric_contract": "r7-1b7-correspondence/1.0.0"}, "NOT_RUN": {"eligibility": "EXCLUDED_NOT_RUN", "keys_ok": true, "metric_contract": "r7-1b7-correspondence/1.0.0"}}}`

### PASS `batch-failure-rows-tsv-contract`

FORMAT_MISMATCH/NOT_RUN/FAILED rows have full contract columns, escaped detail and exact counts

- expected: 
- observed: `{"detail_ok": true, "eligibility": {"EXCLUDED_FORMAT_MISMATCH": 1, "EXCLUDED_MISSING_CORRESPONDENCE_STATUS": 2, "EXCLUDED_NOT_RUN": 1, "PRIMARY": 2}, "info": {"columns": 35, "header_fields": 35, "raw_lines": 7, "rows": 6}, "record_status": "COMPLETED_WITH_FAILURES", "rows_ok": true, "statuses": ["PASS", "FORMAT_MISMATCH", "NOT_RUN", "FAILED", "PASS", "FAILED"]}`

### PASS `batch-missing-input-integrity`

a missing input row FAILED and all remaining rows NOT_RUN keep full contract columns and accounting

- expected: 
- observed: `{"denominator": {"accounted_rows": 3, "negative_counts": [], "ok": true, "total_rows": 3, "unaccounted_rows": 0, "unexpected_eligibilities": []}, "rows": ["PASS", "FAILED", "NOT_RUN"], "status": "ABORTED_INTEGRITY"}`

### PASS `batch-budget-exhausted-not-run-contract`

budget exhaustion writes every remaining row as NOT_RUN with metric_contract and eligibility

- expected: 
- observed: `{"denominator": {"accounted_rows": 3, "negative_counts": [], "ok": true, "total_rows": 3, "unaccounted_rows": 0, "unexpected_eligibilities": []}, "rows": ["NOT_RUN", "NOT_RUN", "NOT_RUN"], "status": "ABORTED_BUDGET"}`

### PASS `batch-remaining-time-timeout-budget`

a remaining-time child timeout aborts as budget exhaustion with NOT_RUN full-contract rows

- expected: 
- observed: `{"reason": "budget exhausted (remaining-time timeout)", "rows": ["NOT_RUN", "NOT_RUN"], "status": "ABORTED_BUDGET"}`

### PASS `batch-interruption-preserves-partial-and-refuses-retry`

KeyboardInterrupt leaves the claim + flushed partial rows; a retry with the same run id is refused unchanged

- expected: 
- observed: `{"files": ["run-interrupted.claim", "run-interrupted.json", "run-interrupted.preflight.json", "run-interrupted.rows.tsv"], "raised": true, "record_status": "RUNNING", "retry_refused": true, "rows": 1, "unchanged": true}`

### PASS `batch-370-row-roundtrip`

a synthetic 370-row batch reloads 370 validated rows with PRIMARY eligibility and exact denominator

- expected: 
- observed: `{"denominator": {"accounted_rows": 370, "negative_counts": [], "ok": true, "total_rows": 370, "unaccounted_rows": 0, "unexpected_eligibilities": []}, "info": {"columns": 35, "header_fields": 35, "raw_lines": 371, "rows": 370}, "pass": 370, "rows_ok": true, "status": "COMPLETED", "total_rows": 370}`

### PASS `batch-defaults-and-preflight-sidecar-contracts`

default budget is 900 s (30 s per-file cap) and the preflight sidecar reports all contracts

- expected: 
- observed: `{"budget_default": 900.0, "per_file": 30.0, "preflight_contract": "r7-1b7-run/3.1.0", "selection_contract": "r7-1b7-selection-rules/1.0.0"}`

### PASS `derive-real-mode-matches-runner`

mode real recomputes with explicit approved pins, checks the runner result JSON and writes only on success

- expected: 
- observed: `{"approved_pins": {"applied": true, "path": "/tmp/.rev7-control-verify-g_mjl81d/derive-real-good/pins.json", "sha256": "2f9f9932606699eadf3609e248440289d26d4a761f7587e249c4b2af3b9c9680", "source": "file"}, "code": 0, "eligibility_counts": {"PRIMARY": 3}, "files": ["eligibility.rows.tsv", "legacy-audit.json", "summary.json", "summary.md"], "mode": "real", "runner_record": {"contract": "r7-1b7-run/3.1.0", "ok": true, "path": "/tmp/.rev7-control-verify-g_mjl81d/derive-real-good/run/run-derive-good.json", "provided": true, "sha256": "e376ce10ef867a723fb70a2f3165cbfb86b2fe2b7a71d02f98c566b05d84fdec", "status": "COMPLETED", "total_rows": 3}}`

### PASS `derive-real-default-pins-reject-synthetic-runner`

mode real without --approved-pins uses the approved frozen pins and refuses synthetic recorded eligibility

- expected: 
- observed: `{"code": 4, "files": ["mismatch.json"], "kinds": ["eligibility_mismatch", "result_json_eligibility_mismatch"]}`

### PASS `derive-real-detects-tampered-eligibility`

a tampered row eligibility is refused with an eligibility_mismatch and no population outputs are written

- expected: 
- observed: `{"code": 4, "files": ["mismatch.json"], "kinds": ["eligibility_mismatch"]}`

### PASS `derive-real-detects-contract-column-tamper`

a tampered metric_contract column is refused with a metric_contract_mismatch and no population outputs

- expected: 
- observed: `{"code": 4, "files": ["mismatch.json"], "kinds": ["eligibility_mismatch", "metric_contract_mismatch"]}`

### PASS `derive-real-result-json-summary-mismatch`

a result JSON whose total_rows disagrees with recomputation is refused without population outputs

- expected: 
- observed: `{"code": 4, "files": ["mismatch.json"], "kinds": ["result_json_total_rows"]}`

### PASS `derive-real-malformed-pins-rejected`

a missing freeze_sha256 in the explicit pin table is refused before recomputation

- expected: 
- observed: `{"code": 4, "files": ["mismatch.json"], "kinds": ["approved_pins_invalid"]}`

### PASS `derive-modes-legacy-synthetic-separate`

legacy and synthetic modes are unpinned and separate; real mode with pins refuses unpinned synthetic PRIMARY rows

- expected: 
- observed: `{"legacy_code": 0, "legacy_counts": {"LEGACY_DIAGNOSTIC": 2}, "real_code": 4, "real_files": ["mismatch.json"], "synthetic_code": 0, "synthetic_counts": {"PRIMARY": 1}}`

### PASS `denominator-identity-rejects-gaps-unknown-negative`

the eligibility denominator helper accounts exactly once and rejects unknown, short and negative counts

- expected: 
- observed: `{"good": {"accounted_rows": 3, "negative_counts": [], "ok": true, "total_rows": 3, "unaccounted_rows": 0, "unexpected_eligibilities": []}, "negative": {"accounted_rows": 0, "negative_counts": ["PRIMARY"], "ok": false, "total_rows": 0, "unaccounted_rows": 0, "unexpected_eligibilities": []}, "short": {"accounted_rows": 1, "negative_counts": [], "ok": false, "total_rows": 2, "unaccounted_rows": 1, "unexpected_eligibilities": []}, "summary_denominator": {"accounted_rows": 2, "negative_counts": [], "ok": true, "total_rows": 2, "unaccounted_rows": 0, "unexpected_eligibilities": []}, "unknown": {"accounted_rows": 1, "negative_counts": [], "ok": false, "total_rows": 2, "unaccounted_rows": 1, "unexpected_eligibilities": ["MYSTERY"]}}`

### PASS `docs-state-control-contract`

REV7 contract/execution-request docs state the new runner contract, sidecars, 900 s budget, modes and denominator rules

- expected: 
- observed: `{"contract_missing": [], "request_missing": []}`

## Release manifest hashes

| file | sha256 |
| --- | --- |
| `betelgeuze_engine_v2/docking/r7_correspondence_contract.py` | `a0d220546108de0e2f3836e45c7c793d2fdb7927de649b4fa0a8e441b71b69dc` |
| `betelgeuze_engine_v2/docking/r7_selection_rules.py` | `ef2a48f3cd3163243a0df874ad762f9f146d512a2417efc2fffa33ea08b4e4fb` |
| `betelgeuze_engine_v2/docking/loader_identity.py` | `d7514e151f2b31a2df6e3acd1d2f32dbdad0611332d72fe5f904985842b8c4ee` |
| `betelgeuze_engine_v2/docking/isolated_pickle_loader.py` | `675177d6b2a440444417071954f0e7724a9910d8985be8a292943f4bc3fc4aa3` |
| `tools/r7/run_coordinate_correspondence.py` | `55484341b634704b42ddd535dea558af8e7a041dab5e332060d953fc8e35b852` |
| `tools/r7/derive_selection_rules.py` | `24d0564f9c3b73cccf7972124ccf85693ec62ad4ef3bf5be67cb3351a0c1cb8b` |
| `tools/r7/verify_rev7_contract.py` | `0d599303df28e3f46acb5c66624a6296350673945b7a672f5aa06da637b9da17` |
| `tools/r7/verify_rev7_control.py` | `1d9d03cb995b898080c73d34b3c21cecc02adccad5a72c72ddd33afa921dd7a4` |
| `tests/unit/test_r7_1b7_contract.py` | `0c6b159ce1d6fa2dc9ce8c9593c4ba2116c296908a1c07928309c30d82240630` |
| `tests/unit/test_r7_1b7_control.py` | `111f4fcec0ad0dfbedf69c68e806603e8219bf84b46803f034cd1c3c96cae7e8` |
| `docs/r7/R7-1B-REV7-CONTRACT.md` | `6d996ed7a66667e0cd35eba24d94549ec29fa34de9f8a475431fe43cc2954109` |
| `docs/r7/R7-1A3B-REV7-EXECUTION-REQUEST.md` | `eb790140d39df5fce0caeb319e1d87dceca01b4b527ae50032052560121bd2ad` |

## Truth boundary

- synthetic fixtures only
- no CASF input loaded or deserialised
- no NativeScorerV1 / scoring / docking / minimisation
- static provenance files hashed are listed in release_manifest
