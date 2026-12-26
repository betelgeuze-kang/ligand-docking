# Step 10 Wave 10C Phase A W2 — Ops / Recovery / CI / Supply-Chain Evidence

- Generated: `2026-12-26T01:51:12.471504+00:00`
- Base SHA: `cb5696f42f94fa0f7bfac2c88fac033a999ac710`; worker commit SHA: `527ca9606ad1fc65d700218350e333eefd6e313e`; branch `w2/step10-wave10C-phaseA`
- All claim flags false: `claim_safe=false`, `calibrated=false`, `scientifically_validated=false`, `scientific_validity_green=false`, `product_qualified=false`
- Phase A only; GPU commands executed: 0; R4 GPU stress NOT_RUN deferred Phase B.

## API 5,000 limit contract

- `VS_STREAM_MAX_LIGANDS = 5000` unchanged. 5,001 upload and SMILES batches rejected HTTP 422 with 0 jobs/batches. Boundary 5,000 validated through model/normalizer tests (no long 5k GPU run). Default non-streaming limit 100 unchanged.

## Checkpoint v2 / `.raw` integration

- Frozen schema `betelgeuze.vs_streaming_checkpoint/2.0.0`; header fields: type, schema_id, checkpoint_format_version, receptor_sha256, ligand_manifest_sha256, pocket_sha256, engine_build_sha256, rescorer_weights_sha256, feature_schema_version, store_top_pose_coords, signature, signature_sha256.
- API CPU checkpoint migrated to v2; binds job/case IDs, receptor/ligand-manifest/pocket/engine-build hashes, R4 weights/feature schema when r4, store_top_pose_coords, settings, signature. Legacy v1 rejected `checkpoint_version_mismatch`.
- API preflight maps version/signature/corrupt/duplicate errors to HTTP 400 matching `error_code`, no jobs created. Background tasks map clean error codes.
- Direct pipeline passes explicit hash args when streamer signature accepts them (forward-compatible with w3 v2 streamer; base v1 streamer unchanged); maps `CheckpointError` codes to `DockingPipelineError.error_code`.
- `.raw` sidecar directory + manifest bind result_sha256/case_id/checkpoint signature; tampered sidecar or missing manifest fails closed `checkpoint_corrupted` (R5).

## Recovery matrix

| Case | Status | Test |
| --- | --- | --- |
| R1 same-process clean interrupt/resume | PASS | `test_r1_same_process_clean_interrupt_and_resume_cpu_streaming` |
| R2 worker subprocess SIGKILL recovery | PASS | `test_r2_worker_subprocess_sigkill_recovery` |
| R3 full API server process restart (real SQLite + durable artifacts) | PASS | `test_r3_full_api_server_process_restart_recovery_durable_artifacts` |
| R5 checkpoint vs `.raw` sidecar mismatch | PASS | `test_r5_injected_raw_sidecar_mismatch_fail_closed` |
| R6 SQLite status vs disk artifact mismatch | PASS (2 cases) | `test_r6_sqlite_vs_disk_artifact_mismatch_fail_closed_no_false_succeeded` |
| R4 long real-GPU streaming interrupt + 5,000/5,000x2 stress | **NOT_RUN (deferred to Phase B pending approval)** | no GPU command executed |

- SQLite checks asserted in R1/R2/R3/R6: `PRAGMA integrity_check == ok`, `journal_mode == wal`, `wal_checkpoint(TRUNCATE) == [0,0,0]`, stale running rows == 0.
- Tests: `tests/unit/test_step10_waveC_w2_recovery.py` 11 passed; targeted regression suite 176 passed, 2 skipped (43.92s / 44.86s wall, max RSS 1,060,480 KiB, CPU 105%).
- Ruff all checks passed; `git diff --check` clean; audit script bash syntax ok.

## Docs and supply-chain audit

- Docs: `docs/QUICKSTART.md`, `docs/OPERATIONS_RUNBOOK.md` (claim boundary, 5000 limit, r35 default vs r4 opt-in, frozen experimental features, SQLite WAL and ROCm troubleshooting).
- Script `scripts/audit_supply_chain.sh` executable; run exit 0 in 2.48s; outputs outside repo `/tmp/step10_wave10C/supply_chain_audit/`:
- `01_sbom.json` sha256 `247d7d70360dcdce55833c8fc9af7e3b73a2ebc175dcdeddecba03a7fec77b10`
- `02_license_report.json` sha256 `d467b4f4edce16de17da725ba343e0dab1837d362bdd0fe9998e7eacc6906580`
- `03_vulnerability_scan.json` sha256 `b67e7609a0edc3f65dfdff389d4a1261cdda237a77738c6f1bd8e88cd44804f2`
- `04_secrets_scan.json` sha256 `1fdcba9ae7ee1c58e2adb8fcad783dbe8196629ed3e234585496d1af8cf6e49d`
- `05_build_provenance.json` sha256 `2617c60fbb424bd6ba9922bff79789c580ff3dc44a3109b927a1ef7cc8e49bdb`
- `SUMMARY.json` sha256 `0cdbe5e2c1360ceaff3f6b01bc26c188b24cc45d5bb58b6169a1196c2fb10950`

- Vulnerability scan: **NOT_RUN** (no scanner installed; bounded offline audit, no network/DB update). SBOM local 359 distributions / Docker image 62; license unknown local 79; secrets scan no high-confidence findings (local 8,752 tracked text files; Docker config metadata). Provenance local commit `527ca9606ad1fc65d700218350e333eefd6e313e` dirty=false; Docker image `micf-api:v0.12.0-beta` id `sha256:82bb0c06f8872f8c98fe186e8ea0fcb945328453259b3af6f2bc0322cda02a2c`.

## Honest limitations

- Phase A only: no training/R4.1, no sealed cohort eval, no long 5k/10k GPU runs, no frozen physics changes, no claim promotion. R4 long real-GPU streaming interrupt + 5,000/5,000x2 stress = NOT_RUN deferred Phase B pending approval.
- w3 checkpoint v2 streamer not present on base cb5696f42; w2 integration forward-compatible and tested via contract/fake streamer + own CPU v2/.raw validation. Coordinator must merge w3 then rerun integration/recovery tests. No w3/w1/workflow edits.
- Two PR #651 residual failures outside w2 ownership (engine verifier/workflow; engine __init__/readiness); baseline audit records root causes/runtime impact/required owner actions; not fixed here.
- Supply-chain vulnerability scan NOT_RUN (no supported scanner installed; bounded offline audit avoided network/database updates); SBOM reconstructed from metadata; secrets scan bounded regex/config; Docker image audited is pre-existing local micf-api:v0.12.0-beta, not a Wave10C build.
- GPU slot3 receipt status skipped_no_gpu_in_phaseA; no GPU command executed; no fake GPU claim.

- Evidence initial commit SHA: `9276bf174967434aa9a73256dc85aee0be205662` (worker commit `527ca9606ad1fc65d700218350e333eefd6e313e`; final evidence record commit recorded in `/tmp/step10_wave10C/gpu_slot3_receipt.json`).
