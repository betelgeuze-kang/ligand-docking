# Betelgeuze Quickstart (Public Beta)

> **Claim boundary:** `claim_safe=False`, `calibrated=False`,
> `scientifically_validated=False`, `scientific_validity_green=False`,
> `product_qualified=False`. Scores are uncalibrated research-prototype
> ordering signals, not experimental binding affinities, free energies, or
> production-qualified predictions. No claim is promoted by this quickstart.

## 1. What this surface is

Betelgeuze provides a unified CPU/ROCm docking CLI (`betelgeuze` /
`betelgeuze-dock`), a slim commercial REST API (`api.commercial_app`), and a
zero-torch runtime path. The default flagship profile is `v2+ils+r35`
(`scorer_version=v2`, `search_engine=ils`, `rescorer=r35`). All optional
features below are opt-in and fail closed when unavailable.

- CPU quickstart works on a normal Python 3.10 environment.
- ROCm/HIP paths require a qualified gfx1030 runtime (`ROCm 6.0.2` for the
  shipped ROCm image); GPU is never required for the CPU API/CLI.
- `torch` is not a runtime dependency of the CPU/ROCm product paths.

## 2. Install and smoke check

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-base.txt -r requirements-package.txt -r requirements-api.txt
python -m pip install --no-deps .
python -m pip check
betelgeuze doctor --json
```

`betelgeuze doctor --json` reports `claim_safe=false` and component
readiness. A healthy process does not imply scientific validity or product
qualification.

## 3. CLI examples

Fast CPU docking (r35 default, no R4 model):

```bash
betelgeuze dock \
  --receptor tests/fixtures/prepared_peptide_v1/asg_heavy.pdb \
  --ligand tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf \
  --out-dir /tmp/betelgeuze_quickstart \
  --pocket '{"center":[0,0,0],"size":[12,12,12]}' \
  --top-k 2 --conformers 1 --no-refine \
  --ils-exhaustiveness 1 --ils-mc-steps 0 --ils-n-polish 1 \
  --ils-thread-count 1
```

Opt-in R4-PoseVS dual-output rescorer (requires merged R4 module + weights;
the default remains `r35`; unavailable R4 fails closed with
`rescorer_unavailable` and never silently falls back to r35):

```bash
betelgeuze dock \
  --receptor tests/fixtures/step9_w2/1crn_protein.pdb \
  --ligand tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf \
  --out-dir /tmp/betelgeuze_quickstart_r4 \
  --pocket '{"center":[9.269,9.787,6.967],"size":[24,24,24]}' \
  --rescorer r4 \
  --top-k 2 --conformers 1 --no-refine \
  --ils-exhaustiveness 1 --ils-mc-steps 0 --ils-n-polish 1 \
  --ils-thread-count 1
```

`--rescorer-model r35|r4` is accepted as an explicit alias. R4 adds exactly
five pose output fields: `pose_score`, `predicted_pKd`, `vs_rank_score`,
`confidence_tier` (`high|medium|low`), and `applicability_warning` (`str` or
`null`). They are also written to `rescorer_r4_summary.csv`, summary/receipt
JSON, and `top_poses.sdf` SD tags (`BETELGEUZE_POSE_SCORE`,
`BETELGEUZE_PREDICTED_PKD`, `BETELGEUZE_VS_RANK_SCORE`,
`BETELGEUZE_CONFIDENCE_TIER`, `BETELGEUZE_APPLICABILITY_WARNING`).

## 4. REST API examples

Start the CPU API (auth should be enabled outside local tests):

```bash
export BETELGEUZE_WORK_DIR=/tmp/betelgeuze_api_work
export PRODUCT_API_AUTH_REQUIRED=1
# Configure product API credentials/tokens per your deployment policy.
uvicorn api.commercial_app:app --host 127.0.0.1 --port 8000
```

Submit a small single job:

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/docking/jobs \
  -H 'Content-Type: application/json' \
  -d '{
    "receptor": {"filename":"r.pdb","content":"ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\nEND\n"},
    "ligand": {"filename":"l.sdf","content":"lig\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n"},
    "pocket": {"center":[0,0,0],"size":[12,12,12]},
    "rescorer_model": "r4"
  }'
```

- Default rescorer is `r35`; `rescorer_model="r4"` is opt-in.
- `POST /api/v1/docking/batches` accepts at most **100** ligands by default.
- Opt-in VS streaming raises the batch contract limit to **_VS_STREAM_MAX_LIGANDS = 5000_** (`vs_streaming=true`); 5,001 is rejected with HTTP 422 and no jobs are created. The limit is frozen in Phase A and must not be raised.
- VS streaming options: `top_percent` in `(0,100]`, `vs_batch_size` in
  `[1,256]`, `vs_resume` (default true), optional safe `vs_checkpoint_key`,
  and optional `store_top_pose_coords` (default false).
- Streaming artifacts: `vs_hits.csv` and `enrichment_ready.json`, downloadable
  from `/api/v1/docking/batches/{batch_id}/artifacts/{filename}` and copied
  into each child job directory. They are descriptive filters only:
  `enrichment_claim=false`, `claim_safe=false`.

## 5. Frozen / experimental feature controls

The following features are frozen experimental opt-ins and are **default
off**: `metal_coordination`, `keep_binding_waters`, `guided_seeds`,
`post_relax`, and `flex_residues` (Flex-in-ILS). They must not be promoted to
defaults in Phase A. Unsupported combinations fail closed (for example HIP
ILS direct batches reject `metal_coordination`, `keep_binding_waters`,
`flex_residues`, `guided_seeds`, and `post_relax` with
`hip_ils_unsupported_physics` or `hip_ils_unavailable`; no silent ignore and
no CPU fallback).

## 6. Where to go next

- Deployment, recovery, SQLite/WAL, checkpoint v2, and ROCm troubleshooting:
  `docs/OPERATIONS_RUNBOOK.md`.
- Supply-chain separation (local env vs Docker image):
  `scripts/audit_supply_chain.sh --out-dir /tmp/step10_wave10C/supply_chain_audit --image <image-tag>`.
- Frozen checkpoint v2 contract (reference from main):
  `benchmarks/docking_search_v2/evidence/step10_waveC_checkpoint_v2_contract.json`.

### Quick troubleshooting pointers

- **SQLite/WAL:** stop API writers before inspecting `jobs.sqlite3`; check
  `PRAGMA integrity_check` (`ok`), `PRAGMA journal_mode` (`wal`), and
  `PRAGMA wal_checkpoint(TRUNCATE)` (`(0, 0, 0)` when clean); a restart
  resumes incomplete streaming batches from checkpoint v2 and fails closed
  (`vs_streaming_artifact_mismatch`) when SQLite status disagrees with disk
  artifacts.
- **ROCm:** verify a local `gfx1030` device with ROCm 6.0.2, provider
  `probe()` reporting `available=true`/`fail_closed=false`/`fallback_to_cpu=false`,
  and zero-torch inside the image; without a GPU, use the CPU API/CLI and
  expect HIP ILS calls to fail closed with `hip_ils_unavailable` rather than
  fall back to CPU. See `docs/OPERATIONS_RUNBOOK.md` for device/group and
  Docker E2E commands.
