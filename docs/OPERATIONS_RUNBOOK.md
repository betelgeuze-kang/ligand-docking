# Betelgeuze Operations Runbook (Public Beta)

> **Boundary:** every deployment, report, and artifact carries
> `claim_safe=False`, `calibrated=False`, `scientifically_validated=False`,
> `scientific_validity_green=False`, and `product_qualified=False`. Do not
> represent scores as experimental affinities, free energies, or production
> qualified results. No feature is promoted by this runbook.

## 1. Deployment surface

- **API:** `uvicorn api.commercial_app:app --host 0.0.0.0 --port 8000`
  (slim commercial API; product endpoints under `/api/v1/`).
- **Work directory:** `BETELGEUZE_WORK_DIR` (default
  `./results/commercial_work`). Contains `jobs.sqlite3`, `jobs/`, `batches/`,
  `batch_artifacts/`, and `batch_checkpoints/`. Treat it as durable state.
- **Worker concurrency:** `BETELGEUZE_MAX_CONCURRENT_JOBS` (default 2; keep
  within the host CPU budget, e.g. <=4 threads on a 4-core worker).
  `BETELGEUZE_WORKER_LEASE_SECONDS` (default 300) and
  `BETELGEUZE_WORKER_HEARTBEAT_INTERVAL_SECONDS` (default 30) control lease
  recovery.
- **Auth/quota:** enable `PRODUCT_API_AUTH_REQUIRED=1` with the configured
  product credentials; tune `PRODUCT_API_RATE_LIMIT_PER_MINUTE` and
  `PRODUCT_API_TENANT_DAILY_QUOTA`. Do not expose the API unauthenticated.
- **Zero-torch:** the CPU and ROCm product paths must not import `torch` in
  the runtime (`Dockerfile.product` / `Dockerfile.rocm` smoke assertions).

## 2. Frozen contract limits and defaults (Phase A)

- **Default rescorer:** `r35` (`rescorer_model="r35"`).
- **Opt-in R4-PoseVS:** `rescorer_model="r4"` or CLI `--rescorer r4` /
  `--rescorer-model r4`. Requires the R4 module and sibling JSON weights.
  Unavailable model/weights fail closed with HTTP 400
  `rescorer_unavailable` (API) or a failed job with the same error code
  (pipeline); never silently fall back to `r35`.
- **R4 outputs (exact five):** `pose_score`, `predicted_pKd`,
  `vs_rank_score`, `confidence_tier` (`high|medium|low`),
  `applicability_warning` (`str|null`). Emitted to pose/ranking/summary/
  receipt/API job metadata, `rescorer_r4_summary.csv`, isomer summary best
  columns, and SDF tags:
  `BETELGEUZE_POSE_SCORE`, `BETELGEUZE_PREDICTED_PKD`,
  `BETELGEUZE_VS_RANK_SCORE`, `BETELGEUZE_CONFIDENCE_TIER`,
  `BETELGEUZE_APPLICABILITY_WARNING` (empty value when warning is null).
- **VS streaming maximum batch size:** `VS_STREAM_MAX_LIGANDS = 5000`
  (unchanged; 5,001 submissions are rejected with HTTP 422 and no jobs
  created). Default non-streaming batch maximum remains 100.
- **VS streaming opt-in:** `vs_streaming=true` on batch submissions;
  default false preserves existing behavior. `top_percent` in `(0,100]`,
  `vs_batch_size` in `[1,256]`, `vs_resume` default true, optional safe
  `vs_checkpoint_key`, optional `store_top_pose_coords` default false.
- **Frozen experimental features (default off, do not promote):**
  `metal_coordination`, `keep_binding_waters`, `guided_seeds`, `post_relax`,
  and `flex_residues` (Flex-in-ILS). Unsupported combinations fail closed;
  no silent ignore and no CPU fallback for HIP ILS paths.
- **Phase A prohibitions:** no model training/R4.1, no sealed-cohort
  evaluation, no long 5k/10k GPU stress runs (R4 long real-GPU streaming
  interrupt + 5,000/5,000x2 scale stress are `NOT_RUN` deferred to Phase B
  pending approval), no frozen physics changes, no claim promotion.

## 3. VS streaming artifacts and checkpoint v2

Frozen Day-0 contract:
`benchmarks/docking_search_v2/evidence/step10_waveC_checkpoint_v2_contract.json`
(schema `betelgeuze.vs_streaming_checkpoint/2.0.0`).

Required header fields:
`type="header"`, `schema_id`, `checkpoint_format_version`,
`receptor_sha256`, `ligand_manifest_sha256`, `pocket_sha256`,
`engine_build_sha256`, `rescorer_weights_sha256` (`str|null`),
`feature_schema_version` (`str|null`), `store_top_pose_coords` (`bool`),
`signature`, `signature_sha256`. The header binds batch `job_ids`/case IDs,
receptor hash, ligand manifest hash (ordered `[[case_id, ligand_sha256], ...]`),
pocket hash, engine build hash, and R4 weights/feature schema when R4 is
enabled.

Error codes (fail closed; legacy v1 checkpoints are rejected with
`checkpoint_version_mismatch`, never migrated or mixed):

- `checkpoint_version_mismatch`
- `checkpoint_signature_mismatch`
- `checkpoint_corrupted`
- `checkpoint_duplicate_batch`

API preflight rejects an existing checkpoint key/path or a version/signature/
corrupt/duplicate checkpoint with HTTP 400 and the matching `error_code`
before creating any jobs. Background execution also records the same clean
`error_code` on failed jobs/batch metadata.

### Durable artifacts

- `vs_hits.csv` — deterministic top_percent filter (lower total score is
  better; `ceil(n * top_percent / 100)` hits, at least one when n>0).
  Descriptive only; no statistical enrichment claim.
- `enrichment_ready.json` — schema/counts/hits/checkpoint hashes and
  `claim_safe=false`, `enrichment_claim=false`, `enrichment_ready=true` once
  complete.
- Serving endpoint:
  `GET /api/v1/docking/batches/{batch_id}/artifacts/{filename}`; each child
  job also receives copies in its own artifact directory.

### `.raw` sidecar integrity

When raw provider pose results are captured for full geometry outputs, they
are stored in `<checkpoint_path>.raw/` with a per-case sidecar manifest
(`manifest.json` schema
`betelgeuze.vs_streaming_raw_sidecar_manifest/2.0.0`) that binds every
sidecar's `result_sha256` and `case_id` to the checkpoint header
`signature_sha256`. On resume, missing manifests, modified sidecars,
modified manifest hashes, checkpoint signature mismatches, missing/unlisted
files, or invalid sidecar JSON fail closed with `checkpoint_corrupted`
before provider execution. Compact checkpoint-only results may be used only
when no raw sidecar directory exists; the pipeline marks compact fallback
truthfully and never fabricates coordinates.

## 4. Recovery matrix (Phase A Gate G2)

| Case | Scenario | Phase A status |
| --- | --- | --- |
| R1 | Same-process clean interrupt and checkpoint v2 resume | Implemented + tested (`test_r1_...`) |
| R2 | Worker subprocess `SIGKILL` recovery | Implemented + tested (`test_r2_...`) |
| R3 | Full API server process restart recovery (real SQLite + durable `vs_hits.csv`/`enrichment_ready.json`) | Implemented + tested (`test_r3_...`) |
| R5 | Injected checkpoint vs `.raw` sidecar mismatch fail-closed | Implemented + tested (`test_r5_...`) |
| R6 | Injected SQLite job status vs disk artifact mismatch fail-closed | Implemented + tested (`test_r6_...`) |
| R4 | Long real-GPU streaming interrupt + 5,000/5,000x2 scale stress | **NOT_RUN (deferred to Phase B pending approval)** |

Recovery behavior on API startup:

1. `recover_stale_running_jobs()` requeues/fails persisted `running` rows.
2. `_resume_incomplete_direct_vs_streaming_batches()` and
   `_resume_incomplete_cpu_vs_streaming_batches()` resume incomplete
   streaming batches from their v2 checkpoints (CPU/direct), skipping already
   checkpointed cases and executing only missing ones.
3. `_validate_vs_streaming_batch_disk_state()` compares terminal SQLite job
   status against disk `summary.json`, batch artifacts, and checkpoint v2;
   any mismatch marks affected jobs failed with
   `vs_streaming_artifact_mismatch` (overwriting false-ok summaries) and
   fails the batch metadata so no false-succeeded job is reported.

### Manual recovery / verification commands

```bash
# Inspect checkpoint header (first line) and result batches
python3 - <<'PY'
import json
from pathlib import Path
p = Path("/path/to/checkpoint.vs_checkpoint.jsonl")
with p.open() as h:
    header = json.loads(h.readline())
print("schema", header["schema_id"], "version", header["checkpoint_format_version"])
print("signature", header["signature_sha256"])
PY

# SQLite WAL / integrity troubleshooting (stop API writers first)
python3 - <<'PY'
import sqlite3
from pathlib import Path
db = Path("/path/to/work/jobs.sqlite3")
with sqlite3.connect(db) as conn:
    print("integrity", conn.execute("PRAGMA integrity_check").fetchone()[0])
    print("journal", conn.execute("PRAGMA journal_mode").fetchone()[0])
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    print("checkpoint", conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())
    print("running", conn.execute(
        "SELECT COUNT(*) FROM simulation_jobs WHERE status='running'"
    ).fetchone()[0])
PY
```

Expected clean state: `integrity_check == ok`, `journal_mode == wal`,
`wal_checkpoint` returns `(0, 0, 0)`, and zero stale `running` rows after
recovery completes. Recovery tests assert these conditions in
`tests/unit/test_step10_waveC_w2_recovery.py`.

## 5. SQLite WAL troubleshooting

Symptom: batch/job appears stuck, API reports SQLite lock/busy errors, or
`jobs.sqlite3-wal` remains large after a crash.

1. Stop all API/worker processes writing to the work directory; never copy
   only `jobs.sqlite3` without its `-wal`/`-shm` files while writers are live.
2. Check disk space and permissions on the work directory; SQLite needs
   writable directory for `-wal`/`-shm`.
3. Run the integrity/WAL commands above. If `integrity_check` is not `ok`,
   preserve the full database + WAL/SHM bundle before attempting recovery
   (do not delete `-wal` while data may be uncheckpointed).
4. Restart the API: startup recovery requeues stale running rows and resumes
   incomplete streaming batches from v2 checkpoints. Confirm batch list shows
   terminal status and `vs_streaming.completed=true` only with artifacts on
   disk.
5. If a checkpoint/disk mismatch is detected, jobs fail closed with
   `error_code=vs_streaming_artifact_mismatch`; inspect `summary.json`,
   `batch_artifacts/<batch_id>/vs_hits.csv`,
   `batch_artifacts/<batch_id>/enrichment_ready.json`, and the checkpoint
   header/signature before retrying. Never mark a job succeeded manually
   while its summary/artifacts are missing.

## 6. ROCm troubleshooting

- Required rendezvous: `ROCm 6.0.2`, `gfx1030`; the ROCm product image is
  built from `Dockerfile.rocm` with `--build-arg RELEASE_LABEL=...`.
- Host device passthrough: ensure `/dev/kfd` and render nodes are visible
  and the container user has video/render group access. The E2E verifier
  uses explicit device/group flags and supports a numeric host GID.
- `hip_ils_provider.probe()` must report `available=true`, `fail_closed=false`,
  `fallback_to_cpu=false`. When the provider library is unset/missing or
  unsupported physics (`metal_coordination`, `keep_binding_waters`,
  `flex_residues`, `guided_seeds`, `post_relax`) is requested, the provider
  fails closed with `hip_ils_unavailable` / `hip_ils_unsupported_physics`
  and never silently falls back to CPU.
- Verify runtime contains no torch and the R4 status probe is recorded:
  ```bash
  docker run --rm --entrypoint python betelgeuze-hip-ils:v0.12.0-beta -c \
    "import sys, importlib.util; print('zero_torch', importlib.util.find_spec('torch') is None); import betelgeuze_engine_v2_native as n; print('native_loaded', hasattr(n, 'polish_basins_batch_parallel'))"
  ```
- Run the bounded E2E verifier only when the GPU slot gate files exist and
  never concurrently with another GPU job:
  ```bash
  bash scripts/verify_rocm_docker_e2e.sh \
    --image betelgeuze-hip-ils:v0.12.0-beta \
    --expected-image-release-label v0.12.0-beta \
    --expected-health-release-label v0.12.0-beta \
    --evidence-out /tmp/step10_wave10C/rocm_e2e.json
  ```
  For a branch whose shared version file still reports a different health
  release label, pass the matching `--expected-health-release-label` and
  record the mismatch honestly in evidence; never edit shared version files
  inside a worker task.
- ROCm failure diagnosis order: image labels/digest (`docker image inspect`),
  provider `.so` presence/load, `rocminfo`/device visibility, `probe()` result,
  GPU E2E evidence `checks`, then checkpoint/R4 status fields. Keep stderr
  logs; do not claim GPU pass without a real run.

## 7. Docker images, release labels, and E2E

- `Dockerfile.product`: CPU-slim zero-torch image (`micf-api:v<label>`),
  default `ARG RELEASE_LABEL=v0.12.0-beta`; doctor asserts the image's
  `release_label` equals the build arg and R4 presence check prints
  `r4_rescorer_present=<bool>` honestly.
- `Dockerfile.rocm`: ROCm/HIP image (`betelgeuze-hip-ils:v<label>`), default
  `ARG RELEASE_LABEL=v0.12.0-beta`; same graceful R4 smoke check.
- Scripts `scripts/verify_product_docker_e2e.sh` and
  `scripts/verify_rocm_docker_e2e.sh` default to `v0.12.0-beta` labels. Use
  `--release-label`, `--expected-release-label`, and
  `--expected-health-release-label` overrides only when a branch's shared
  version constant intentionally differs; record observed vs expected labels.
- Historical Wave 10B Docker evidence was built before the w1 R4 merge and
  reports `r4_rescorer_present=false`; rebuild final images after release
  sync and rerun E2E before making any release claim.

## 8. Supply-chain audit (local env vs Docker image)

Run the separated audit tool (outputs outside the repo; never commit
outputs into the repository):

```bash
scripts/audit_supply_chain.sh \
  --out-dir /tmp/step10_wave10C/supply_chain_audit \
  --image micf-api:v0.12.0-beta
```

Outputs are five explicitly separated artifacts per target (local source
environment and Docker image sections in each file):

1. `01_sbom.json` — reconstructed package SBOM (installed Python
   distributions and project requirements metadata).
2. `02_license_report.json` — per-package license declarations/classifiers
   and unknown-license list.
3. `03_vulnerability_scan.json` — vulnerability scanner run or honest
   `NOT_RUN` with reason (no network-dependent database scan is attempted
   when no scanner is installed/offline).
4. `04_secrets_scan.json` — bounded high-confidence secret-pattern scan over
   tracked local files and Docker image config metadata (redacted findings).
5. `05_build_provenance.json` — git commit/branch/dirtiness, Python/build
   environment, wheel SHA if supplied, Docker image ID/digest/labels.
6. `SUMMARY.json` and `SUMMARY.md` — status/limitations overview.

The tool never installs scanners, never pulls images, and never modifies the
repository. Absent scanners/offline registries are reported as `NOT_RUN` with
exact reasons; never turn `NOT_RUN` into a pass claim.

## 9. Incident response checklist

1. Stop submitting new work; preserve `WORK_DIR` (SQLite + WAL/SHM, job and
   batch directories, checkpoints, `.raw` sidecars) and container logs.
2. Capture process/version identities: git commit, wheel SHA, image
   ID/digest/labels, `pip check`, zero-torch probe, provider `probe()`.
3. Run SQLite integrity/WAL checks and list batch metadata/checkpoint headers;
   identify any `running` rows, `checkpoint_*` error codes, or
   `vs_streaming_artifact_mismatch`.
4. Restart API on the same work directory to invoke recovery; verify
   `vs_hits.csv`, `enrichment_ready.json`, job `summary.json`/`receipt.json`,
   and SQLite status agree. Fail closed on any disagreement; do not hand-edit
   SQLite statuses to succeeded.
5. Record incident notes with all claim flags false and document any
   unexecuted checks as `NOT_RUN`.
