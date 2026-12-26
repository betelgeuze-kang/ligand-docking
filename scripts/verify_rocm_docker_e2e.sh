#!/usr/bin/env bash
# Step 10 Wave 10B ROCm/gfx1030 GPU-resident HIP ILS container E2E verifier.
#
# Launches the built ROCm image with /dev/kfd + /dev/dri passthrough and
# PRODUCT_API_AUTH_REQUIRED=1, then verifies:
#   - authenticated /api/v1/health reports HIP ILS available (gfx1030) with
#     all claim flags false;
#   - unauthenticated/bad-token requests return 401 and valid Bearer works;
#   - a 3-ligand 1CRN hip_ils batch launches the provider batch entrypoint
#     exactly once, succeeds 3/3 jobs and serves valid V2000 top_poses.sdf;
#   - hip_ils + metal_coordination/flex_residues fail closed HTTP 400
#     hip_ils_unsupported_physics;
#   - pip check is clean and torch is absent/not imported.
#
# GPU slot 3 serialization: by default the script refuses to launch a GPU
# container until /tmp/step10_wave10B/gpu_slot1_done and
# /tmp/step10_wave10B/gpu_slot2_done exist (override only for standalone use).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

IMAGE="${ROCM_E2E_IMAGE:-betelgeuze-hip-ils:v0.13.0-beta}"
EVIDENCE_OUT="${ROCM_E2E_EVIDENCE_OUT:-/tmp/step10_wave10B/w2_rocm_docker_e2e.json}"
HOST_PORT="${ROCM_E2E_HOST_PORT:-}"
EXPECTED_IMAGE_RELEASE_LABEL="${ROCM_E2E_EXPECTED_IMAGE_RELEASE_LABEL:-v0.13.0-beta}"
EXPECTED_HEALTH_RELEASE_LABEL="${ROCM_E2E_EXPECTED_HEALTH_RELEASE_LABEL:-v0.13.0-beta}"
SLOT_GATE_DIR="${WAVE10B_GPU_SLOT_GATE_DIR:-/tmp/step10_wave10B}"
SKIP_SLOT_GATE="${ROCM_E2E_SKIP_GPU_SLOT_GATE:-0}"
KEEP_CONTAINER="${ROCM_E2E_KEEP_CONTAINER:-0}"

usage() {
  cat <<'USAGE'
Usage: scripts/verify_rocm_docker_e2e.sh [options]

Options:
  --image TAG                        ROCm worker image tag
                                     (default: betelgeuze-hip-ils:v0.13.0-beta)
  --evidence-out PATH                Evidence JSON output path
                                     (default: /tmp/step10_wave10B/w2_rocm_docker_e2e.json)
  --host-port PORT                   Host localhost port mapped to container 8000
  --expected-image-release-label L   Expected image label release (default: v0.13.0-beta)
  --expected-health-release-label L  Expected /api/v1/health release_label
                                     (default: v0.13.0-beta; pass v0.13.0-beta locally
                                     until coordinator syncs shared code version)
  --skip-gpu-slot-gate               Do not require slot1_done/slot2_done markers
  --keep-container                   Keep the container on exit for debugging
  -h, --help                         Show this help
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --image)
      [[ $# -ge 2 ]] || { echo "error: --image requires a value" >&2; exit 2; }
      IMAGE="$2"; shift ;;
    --image=*) IMAGE="${1#*=}" ;;
    --evidence-out)
      [[ $# -ge 2 ]] || { echo "error: --evidence-out requires a value" >&2; exit 2; }
      EVIDENCE_OUT="$2"; shift ;;
    --evidence-out=*) EVIDENCE_OUT="${1#*=}" ;;
    --host-port)
      [[ $# -ge 2 ]] || { echo "error: --host-port requires a value" >&2; exit 2; }
      HOST_PORT="$2"; shift ;;
    --host-port=*) HOST_PORT="${1#*=}" ;;
    --expected-image-release-label)
      [[ $# -ge 2 ]] || { echo "error: --expected-image-release-label requires a value" >&2; exit 2; }
      EXPECTED_IMAGE_RELEASE_LABEL="$2"; shift ;;
    --expected-image-release-label=*) EXPECTED_IMAGE_RELEASE_LABEL="${1#*=}" ;;
    --expected-health-release-label)
      [[ $# -ge 2 ]] || { echo "error: --expected-health-release-label requires a value" >&2; exit 2; }
      EXPECTED_HEALTH_RELEASE_LABEL="$2"; shift ;;
    --expected-health-release-label=*) EXPECTED_HEALTH_RELEASE_LABEL="${1#*=}" ;;
    --skip-gpu-slot-gate) SKIP_SLOT_GATE=1 ;;
    --keep-container) KEEP_CONTAINER=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "error: unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

for tool in docker python3; do
  command -v "$tool" >/dev/null 2>&1 || { echo "error: required tool not found: $tool" >&2; exit 1; }
done

if [[ "$SKIP_SLOT_GATE" != "1" ]]; then
  for marker in "${SLOT_GATE_DIR}/gpu_slot1_done" "${SLOT_GATE_DIR}/gpu_slot2_done"; do
    if [[ ! -f "$marker" ]]; then
      echo "error: GPU slot 3 gate closed: missing $marker (early GPU job forbidden; use --skip-gpu-slot-gate only outside shared slot coordination)" >&2
      exit 1
    fi
  done
fi

docker image inspect "$IMAGE" >/dev/null 2>&1 || {
  echo "error: image not found locally: $IMAGE (build Dockerfile.rocm first)" >&2
  exit 1
}

if [[ -z "$HOST_PORT" ]]; then
  HOST_PORT="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
fi
if ! [[ "$HOST_PORT" =~ ^[0-9]+$ ]] || (( HOST_PORT < 1 || HOST_PORT > 65535 )); then
  echo "error: invalid host port: $HOST_PORT" >&2
  exit 1
fi

mkdir -p "$(dirname "$EVIDENCE_OUT")"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/betelgeuze-rocm-e2e.XXXXXX")"
CONTAINER_NAME="betelgeuze-rocm-e2e-$$-${RANDOM}"
API_TOKEN="betelgeuze-rocm-e2e-token-$$-${RANDOM}"
IMAGE_META_JSON="${TMP_DIR}/image_meta.json"
docker image inspect "$IMAGE" > "$IMAGE_META_JSON"

cleanup() {
  local status=$?
  trap - EXIT
  if [[ -n "${CONTAINER_NAME:-}" ]]; then
    if [[ "$status" -ne 0 ]]; then
      echo "--- container logs (tail) ---" >&2
      docker logs --tail 100 "$CONTAINER_NAME" >&2 2>&1 || true
    fi
    if [[ "$KEEP_CONTAINER" != "1" ]]; then
      docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
    else
      echo "kept container: $CONTAINER_NAME" >&2
    fi
  fi
  rm -rf "$TMP_DIR" || true
  exit "$status"
}
trap cleanup EXIT

echo "[rocm-e2e] launching ${IMAGE} as ${CONTAINER_NAME} on 127.0.0.1:${HOST_PORT}"
KFD_GID="$(stat -c '%g' /dev/kfd)"
DRI_RENDER_GID="$(stat -c '%g' /dev/dri/renderD128)"
docker run -d --name "$CONTAINER_NAME" \
  --device=/dev/kfd \
  --device=/dev/dri \
  --group-add video \
  --group-add render \
  --group-add "$KFD_GID" \
  --group-add "$DRI_RENDER_GID" \
  -e PRODUCT_API_AUTH_REQUIRED=1 \
  -e PRODUCT_API_TOKEN="$API_TOKEN" \
  -e PRODUCT_API_RATE_LIMIT_PER_MINUTE=120 \
  -e PRODUCT_API_TENANT_DAILY_QUOTA=5000 \
  -e PRODUCT_API_METRICS_ENABLED=1 \
  -p "127.0.0.1:${HOST_PORT}:8000" \
  "$IMAGE" >/dev/null

# Give the API process a moment to start; the Python verifier polls /health.
sleep 1

echo "[rocm-e2e] verifying pip check, zero-torch, and runtime user"
PIP_CHECK_OUTPUT="$(docker exec "$CONTAINER_NAME" /opt/venv/bin/python -m pip check 2>&1)"
PIP_CHECK_RC=$?
if [[ "$PIP_CHECK_RC" -ne 0 ]]; then
  echo "error: pip check failed (rc=$PIP_CHECK_RC): $PIP_CHECK_OUTPUT" >&2
  exit 1
fi
ZERO_TORCH_OUTPUT="$(docker exec "$CONTAINER_NAME" /opt/venv/bin/python -c \
  "import os, sys, importlib.util; import betelgeuze_engine_v2_native, api.commercial_app, betelgeuze_engine_v2.docking.hip_ils_provider as p; assert importlib.util.find_spec('torch') is None; assert 'torch' not in sys.modules; assert hasattr(betelgeuze_engine_v2_native, 'polish_basins_batch_parallel'); print('zero_torch_ok'); print('provider_env=' + os.environ.get('BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY', ''))" 2>&1)"
ZERO_TORCH_RC=$?
if [[ "$ZERO_TORCH_RC" -ne 0 ]] || ! grep -q "zero_torch_ok" <<<"$ZERO_TORCH_OUTPUT"; then
  echo "error: zero-torch verification failed (rc=$ZERO_TORCH_RC): $ZERO_TORCH_OUTPUT" >&2
  exit 1
fi
CONTAINER_USER="$(docker exec "$CONTAINER_NAME" id -un)"
CONTAINER_UID="$(docker exec "$CONTAINER_NAME" id -u)"
CONTAINER_GROUPS="$(docker exec "$CONTAINER_NAME" id -G 2>/dev/null || true)"
R4_STATUS_JSON="$(docker exec -i "$CONTAINER_NAME" /opt/venv/bin/python - <<'PY'
import importlib
import json
import pathlib
import sys
import betelgeuze_engine_v2

root = pathlib.Path(betelgeuze_engine_v2.__file__).resolve().parent / "docking"
mod_file = root / "rescorer_r4_pose_vs.py"
weights = root / "rescorer_r4_pose_vs.json"
present = mod_file.is_file()
weights_present = weights.is_file()
assert present == weights_present, "R4-PoseVS module/weights must be present together"
status = {
    "module_present": present,
    "weights_present": weights_present,
    "import_ok": False,
    "available": False,
    "reason": "absent_on_branch",
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
}
if present:
    module = importlib.import_module("betelgeuze_engine_v2.docking.rescorer_r4_pose_vs")
    loader = getattr(module, "load_r4_rescorer", None)
    assert callable(loader), "load_r4_rescorer missing"
    model = loader()
    assert model is not None, "load_r4_rescorer returned None"
    assert callable(getattr(model, "score_pose", None)) or callable(getattr(module, "score_pose", None)), "score_pose missing"
    status.update({"import_ok": True, "available": True, "reason": None})
print(json.dumps(status, sort_keys=True))
PY
)"
R4_STATUS_RC=$?
if [[ "$R4_STATUS_RC" -ne 0 ]]; then
  echo "error: R4-PoseVS image contract check failed (rc=$R4_STATUS_RC)" >&2
  exit 1
fi

export ROCM_E2E_BASE_URL="http://127.0.0.1:${HOST_PORT}"
export ROCM_E2E_API_TOKEN="$API_TOKEN"
export ROCM_E2E_CONTAINER_NAME="$CONTAINER_NAME"
export ROCM_E2E_HOST_PORT="$HOST_PORT"
export ROCM_E2E_EVIDENCE_OUT="$EVIDENCE_OUT"
export ROCM_E2E_IMAGE="$IMAGE"
export ROCM_E2E_IMAGE_META_JSON="$IMAGE_META_JSON"
export ROCM_E2E_REPO_ROOT="$REPO_ROOT"
export ROCM_E2E_RECEPTOR_FIXTURE="${REPO_ROOT}/tests/fixtures/step9_w2/1crn_protein.pdb"
export ROCM_E2E_EXPECTED_IMAGE_RELEASE_LABEL="$EXPECTED_IMAGE_RELEASE_LABEL"
export ROCM_E2E_EXPECTED_HEALTH_RELEASE_LABEL="$EXPECTED_HEALTH_RELEASE_LABEL"
export ROCM_E2E_PIP_CHECK_OUTPUT="$PIP_CHECK_OUTPUT"
export ROCM_E2E_PIP_CHECK_RC="$PIP_CHECK_RC"
export ROCM_E2E_ZERO_TORCH_OUTPUT="$ZERO_TORCH_OUTPUT"
export ROCM_E2E_ZERO_TORCH_RC="$ZERO_TORCH_RC"
export ROCM_E2E_CONTAINER_USER="$CONTAINER_USER"
export ROCM_E2E_CONTAINER_UID="$CONTAINER_UID"
export ROCM_E2E_CONTAINER_GROUPS="$CONTAINER_GROUPS"
export ROCM_E2E_KFD_GID="$KFD_GID"
export ROCM_E2E_DRI_RENDER_GID="$DRI_RENDER_GID"
export ROCM_E2E_R4_STATUS_JSON="$R4_STATUS_JSON"

python3 - <<'PY'
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request

BASE_URL = os.environ["ROCM_E2E_BASE_URL"].rstrip("/")
API_TOKEN = os.environ["ROCM_E2E_API_TOKEN"]
CONTAINER_NAME = os.environ["ROCM_E2E_CONTAINER_NAME"]
HOST_PORT = int(os.environ["ROCM_E2E_HOST_PORT"])
EVIDENCE_OUT = Path(os.environ["ROCM_E2E_EVIDENCE_OUT"]).expanduser()
IMAGE = os.environ["ROCM_E2E_IMAGE"]
IMAGE_META_JSON = Path(os.environ["ROCM_E2E_IMAGE_META_JSON"])
RECEPTOR_FIXTURE = Path(os.environ["ROCM_E2E_RECEPTOR_FIXTURE"])
EXPECTED_IMAGE_RELEASE_LABEL = os.environ["ROCM_E2E_EXPECTED_IMAGE_RELEASE_LABEL"]
EXPECTED_HEALTH_RELEASE_LABEL = os.environ["ROCM_E2E_EXPECTED_HEALTH_RELEASE_LABEL"]
R4_STATUS = json.loads(os.environ.get("ROCM_E2E_R4_STATUS_JSON", "{}") or "{}")
CLAIM_FIELDS = (
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
)


def fail(message: str) -> None:
    raise SystemExit(f"error: [rocm-e2e] {message}")


def request(
    method: str,
    path: str,
    payload: dict | None = None,
    *,
    bearer: str | None = None,
    timeout: float = 120.0,
) -> tuple[int, dict[str, str], bytes]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if bearer is not None:
        headers["Authorization"] = f"Bearer {bearer}"
    req = urllib.request.Request(BASE_URL + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def json_request(method: str, path: str, payload: dict | None = None, *, bearer=None, timeout=120.0):
    status, headers, body = request(method, path, payload, bearer=bearer, timeout=timeout)
    try:
        decoded = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        decoded = {"raw": body[:500].decode("utf-8", errors="replace")}
    if not isinstance(decoded, dict):
        decoded = {"value": decoded}
    return status, headers, decoded


def wait_health(timeout: float = 120.0) -> dict:
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            status, _h, payload = json_request("GET", "/api/v1/health", timeout=5.0)
            if status == 200:
                return payload
            last = f"HTTP {status}: {payload!r}"
        except Exception as exc:
            last = f"{type(exc).__name__}: {exc}"
        time.sleep(0.5)
    fail(f"health did not return HTTP 200 within {timeout}s: {last}")


image_meta_list = json.loads(IMAGE_META_JSON.read_text(encoding="utf-8"))
image_meta = image_meta_list[0] if isinstance(image_meta_list, list) and image_meta_list else {}
labels = (image_meta.get("Config") or {}).get("Labels") or {}
image_id = str(image_meta.get("Id") or "")
image_size_bytes = int(image_meta.get("Size") or 0)
image_release_label = str(labels.get("com.betelgeuze.release_label") or "")
if labels.get("com.betelgeuze.claim_safe") != "false":
    fail(f"image claim_safe label must be false: {labels!r}")
if labels.get("com.betelgeuze.calibrated") != "false":
    fail(f"image calibrated label must be false: {labels.get('com.betelgeuze.calibrated')!r}")
if labels.get("com.betelgeuze.scientifically_validated") != "false":
    fail("image scientifically_validated label must be false")
if labels.get("com.betelgeuze.product_qualified") != "false":
    fail("image product_qualified label must be false")
if labels.get("com.betelgeuze.zero_torch") != "true":
    fail(f"image zero_torch label must be true: {labels.get('com.betelgeuze.zero_torch')!r}")
if labels.get("com.betelgeuze.rocm_release") != "6.0.2":
    fail(f"image rocm_release label mismatch: {labels.get('com.betelgeuze.rocm_release')!r}")
if labels.get("com.betelgeuze.gpu_target") != "gfx1030":
    fail(f"image gpu_target label mismatch: {labels.get('com.betelgeuze.gpu_target')!r}")
if EXPECTED_IMAGE_RELEASE_LABEL and image_release_label != EXPECTED_IMAGE_RELEASE_LABEL:
    fail(
        f"image release label mismatch: {image_release_label!r} != "
        f"{EXPECTED_IMAGE_RELEASE_LABEL!r}"
    )

# 1. Health/feature checks.
health = wait_health()
health_observed_release_label = health.get("release_label")
if not isinstance(health_observed_release_label, str) or not health_observed_release_label:
    fail("health release_label missing")
if EXPECTED_HEALTH_RELEASE_LABEL and health_observed_release_label != EXPECTED_HEALTH_RELEASE_LABEL:
    fail(
        f"health release_label mismatch: {health_observed_release_label!r} != "
        f"{EXPECTED_HEALTH_RELEASE_LABEL!r}"
    )
if health.get("status") != "ok":
    fail(f"health status not ok: {health.get('status')!r}")
for flag in CLAIM_FIELDS:
    if health.get(flag) is not False:
        fail(f"health {flag} must be false: {health.get(flag)!r}")
features = health.get("features") or {}
hip_feature = features.get("hip_ils") if isinstance(features, dict) else None
if not isinstance(hip_feature, dict):
    fail(f"health features.hip_ils missing: {features!r}")
if hip_feature.get("available") is not True:
    fail(f"health features.hip_ils.available must be true: {hip_feature!r}")
if hip_feature.get("fail_closed") is not False:
    fail(f"health features.hip_ils.fail_closed must be false: {hip_feature!r}")
if hip_feature.get("no_cpu_fallback") is not True:
    fail(f"health features.hip_ils.no_cpu_fallback must be true: {hip_feature!r}")
provider_probe = hip_feature.get("provider_probe") or {}
if provider_probe.get("available") is not True:
    fail(f"provider probe not available: {provider_probe!r}")
if provider_probe.get("fallback_to_cpu") is not False:
    fail(f"provider probe fallback_to_cpu must be false: {provider_probe!r}")
if provider_probe.get("torch_imported") is not False:
    fail(f"provider probe torch_imported must be false: {provider_probe!r}")
gpu_arch = str(provider_probe.get("gpu_arch") or provider_probe.get("qualified_gpu_arch") or "")
if gpu_arch != "gfx1030":
    fail(f"provider probe GPU arch must be gfx1030, got {gpu_arch!r}")
if health.get("hip_ils") is not True:
    fail(f"health top-level hip_ils must be true: {health.get('hip_ils')!r}")
if health.get("claim_safe") is not False:
    fail("health claim_safe must be false")

# 2. Auth checks (PRODUCT_API_AUTH_REQUIRED=1).
receptor_text = RECEPTOR_FIXTURE.read_text(encoding="utf-8")
coords: list[list[float]] = []
for line in receptor_text.splitlines():
    if line.startswith(("ATOM  ", "HETATM")):
        try:
            coords.append([float(line[30:38]), float(line[38:46]), float(line[46:54])])
        except ValueError:
            pass
if not coords:
    fail("1crn fixture has no coordinates")
center = [sum(c[i] for c in coords) / len(coords) for i in range(3)]
pocket = {"center": [round(v, 3) for v in center], "size": [24.0, 24.0, 24.0]}
single_payload = {
    "receptor": {"filename": RECEPTOR_FIXTURE.name, "content": receptor_text},
    "ligand_smiles": "CCO",
    "pocket": pocket,
    "top_k": 1,
    "refine": False,
    "max_conformers": 1,
    "grid_precision": "f32",
    "search_backend": "hip_ils",
}
unauth_post_status, _h, unauth_post_body = json_request(
    "POST", "/api/v1/docking/jobs", single_payload, bearer=None
)
if unauth_post_status != 401:
    fail(f"unauthenticated POST expected 401, got {unauth_post_status}: {unauth_post_body!r}")
unauth_get_status, _h, unauth_get_body = json_request(
    "GET", "/api/v1/docking/jobs", bearer=None
)
if unauth_get_status != 401:
    fail(f"unauthenticated GET expected 401, got {unauth_get_status}: {unauth_get_body!r}")
bad_token_status, _h, bad_token_body = json_request(
    "GET", "/api/v1/docking/jobs", bearer="definitely-wrong-token"
)
if bad_token_status != 401:
    fail(f"bad Bearer token expected 401, got {bad_token_status}: {bad_token_body!r}")
auth_get_status, _h, auth_get_body = json_request(
    "GET", "/api/v1/docking/jobs", bearer=API_TOKEN
)
if auth_get_status != 200:
    fail(f"authenticated GET expected 200, got {auth_get_status}: {auth_get_body!r}")

# 2b. R4-PoseVS fail-closed API contract when w1 module/weights are absent.
r4_api_evidence: dict = {"available": bool(R4_STATUS.get("available"))}
if not R4_STATUS.get("available"):
    r4_status, _h, r4_body = json_request(
        "POST",
        "/api/v1/docking/jobs",
        {**single_payload, "rescorer_model": "r4"},
        bearer=API_TOKEN,
    )
    if r4_status != 400 or r4_body.get("error_code") != "rescorer_unavailable":
        fail(
            "R4-PoseVS unavailable should fail closed HTTP 400 "
            f"rescorer_unavailable, got {r4_status}: {r4_body!r}"
        )
    r4_api_evidence.update(
        {
            "fail_closed_status": r4_status,
            "error_code": r4_body.get("error_code"),
        }
    )
else:
    r4_api_evidence["module_present_mode"] = "skipped_fail_closed_assertion"

# 3. Real GPU direct batch: 1CRN receptor + 3 ligands, hip_ils f32.
batch_payload = {
    "receptor": {"filename": RECEPTOR_FIXTURE.name, "content": receptor_text},
    "ligand_smiles": ["CCO", "CCN", "CCC"],
    "pocket": pocket,
    "top_k": 1,
    "refine": False,
    "max_conformers": 1,
    "rescorer": "off",
    "grid_precision": "f32",
    "search_backend": "hip_ils",
}
submit_status, _h, submitted = json_request(
    "POST", "/api/v1/docking/batches", batch_payload, bearer=API_TOKEN, timeout=120.0
)
if submit_status != 202:
    fail(f"batch submit expected 202, got {submit_status}: {submitted!r}")
batch_id = str(submitted.get("batch_id") or "")
if not batch_id:
    fail(f"batch submit response missing batch_id: {submitted!r}")

deadline = time.monotonic() + 240.0
batch: dict | None = None
while time.monotonic() < deadline:
    list_status, _h, listed = json_request(
        "GET", "/api/v1/docking/batches", bearer=API_TOKEN
    )
    if list_status != 200:
        fail(f"GET /api/v1/docking/batches returned HTTP {list_status}: {listed!r}")
    batch = next(
        (
            item
            for item in listed.get("batches", [])
            if isinstance(item, dict) and item.get("batch_id") == batch_id
        ),
        None,
    )
    if batch is not None and batch.get("jobs") and all(
        isinstance(job.get("progress"), dict) and job["progress"].get("terminal")
        for job in batch["jobs"]
    ):
        break
    time.sleep(0.5)
else:
    fail(f"batch {batch_id} did not reach terminal state within 240s: {batch!r}")
assert batch is not None
if batch.get("status") != "succeeded":
    fail(f"batch {batch_id} status={batch.get('status')!r}: {batch!r}")
if batch.get("count") != 3:
    fail(f"batch expected count=3, got {batch.get('count')!r}")
if batch.get("claim_safe") is not False:
    fail("batch claim_safe must be false")
if batch.get("hip_ils_batch_launch_count") != 1:
    fail(f"batch hip_ils_batch_launch_count expected 1: {batch.get('hip_ils_batch_launch_count')!r}")
provider_batch = batch.get("hip_ils_provider_batch") or {}
if provider_batch.get("launch_count") != 1:
    fail(f"provider batch launch_count expected 1: {provider_batch!r}")
if provider_batch.get("batch_entrypoint_calls") != 1:
    fail(f"provider batch_entrypoint_calls expected 1: {provider_batch!r}")
if provider_batch.get("case_count") != 3:
    fail(f"provider batch case_count expected 3: {provider_batch!r}")

job_evidence: list[dict] = []
for job in batch.get("jobs", []):
    if job.get("status") != "succeeded":
        fail(f"job failed: {job.get('job_id')} status={job.get('status')!r} error={job.get('error')!r}")
    if job.get("claim_safe") is not False:
        fail(f"job {job.get('job_id')} claim_safe must be false")
    if job.get("search_backend") != "hip_ils":
        fail(f"job {job.get('job_id')} search_backend mismatch: {job.get('search_backend')!r}")
    artifacts = job.get("artifacts") or []
    for required_artifact in ("top_poses.sdf", "summary.json", "receipt.json"):
        if required_artifact not in artifacts:
            fail(f"job {job.get('job_id')} missing artifact {required_artifact}: {artifacts!r}")
    summary = job.get("summary") or {}
    if summary.get("status") != "ok" or summary.get("claim_safe") is not False:
        fail(f"job {job.get('job_id')} invalid summary status/claim flags")
    if summary.get("search_backend") != "hip_ils":
        fail(f"job {job.get('job_id')} summary search_backend mismatch")
    summary_provider_batch = (summary.get("search") or {}).get("provider_batch") or {}
    if summary_provider_batch.get("launch_count") != 1:
        fail(f"job {job.get('job_id')} summary provider launch_count mismatch: {summary_provider_batch!r}")
    sdf_status, sdf_headers, sdf_bytes = request(
        "GET",
        f"/api/v1/docking/jobs/{job['job_id']}/artifacts/top_poses.sdf",
        bearer=API_TOKEN,
    )
    if sdf_status != 200:
        fail(f"download top_poses.sdf expected 200, got {sdf_status}")
    sdf_text = sdf_bytes.decode("utf-8")
    if "V2000" not in sdf_text or "M  END" not in sdf_text or not sdf_text.rstrip().endswith("$$$$"):
        fail(f"job {job.get('job_id')} top_poses.sdf is not a valid V2000 SDF")
    if "BETELGEUZE_CLAIM_SAFE" in sdf_text and "false" not in sdf_text.lower():
        fail("SDF claim tag not false")
    job_evidence.append(
        {
            "job_id": job.get("job_id"),
            "status": job.get("status"),
            "artifacts": artifacts,
            "sdf_status": sdf_status,
            "sdf_bytes": len(sdf_bytes),
            "sdf_sha256": hashlib.sha256(sdf_bytes).hexdigest(),
            "sdf_pose_records": sdf_text.count("$$$$"),
            "summary_provider_launch_count": summary_provider_batch.get("launch_count"),
            "claim_safe": False,
        }
    )
if len(job_evidence) != 3:
    fail(f"expected 3 job evidence records, got {len(job_evidence)}")

# 4. Fail-closed HIP ILS physics combinations.
unsupported_evidence = {}
for name, extra in (
    ("metal_coordination", {"metal_coordination": True}),
    ("flex_residues", {"flex_residues": ["A:10"]}),
):
    status, _h, body = json_request(
        "POST",
        "/api/v1/docking/jobs",
        {**single_payload, **extra},
        bearer=API_TOKEN,
    )
    if status != 400 or body.get("error_code") != "hip_ils_unsupported_physics":
        fail(
            f"hip_ils + {name} expected HTTP 400 hip_ils_unsupported_physics, "
            f"got {status}: {body!r}"
        )
    unsupported_evidence[name] = {
        "status": status,
        "error_code": body.get("error_code"),
        "detail": body.get("detail"),
    }

pitfalls = []
if health_observed_release_label != image_release_label:
    pitfalls.append(
        "health release_label reflects code constant "
        f"{health_observed_release_label!r} while image metadata label is "
        f"{image_release_label!r} (release files intentionally unchanged until coordinator sync)"
    )

evidence = {
    "schema": "betelgeuze.step10_wave10A_rocm_docker_e2e/1.0.0",
    "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "product_qualified": False,
    "image": {
        "tag": IMAGE,
        "id": image_id,
        "size_bytes": image_size_bytes,
        "labels": labels,
        "release_label": image_release_label,
    },
    "container": {
        "name": CONTAINER_NAME,
        "host_port": HOST_PORT,
        "user": os.environ.get("ROCM_E2E_CONTAINER_USER"),
        "uid": os.environ.get("ROCM_E2E_CONTAINER_UID"),
        "groups": os.environ.get("ROCM_E2E_CONTAINER_GROUPS"),
        "device_passthrough": ["/dev/kfd", "/dev/dri"],
        "group_add": ["video", "render"],
        "host_device_group_ids": {
            "/dev/kfd": os.environ.get("ROCM_E2E_KFD_GID"),
            "/dev/dri/renderD128": os.environ.get("ROCM_E2E_DRI_RENDER_GID"),
        },
    },
    "health": {
        "status": health.get("status"),
        "release_label": health_observed_release_label,
        "image_release_label": image_release_label,
        "claim_safe": health.get("claim_safe"),
        "features_hip_ils": hip_feature,
        "provider_probe": provider_probe,
        "maturity": health.get("maturity"),
    },
    "r4_rescorer": R4_STATUS,
    "r4_api_fail_closed": r4_api_evidence,
    "auth": {
        "unauth_post_status": unauth_post_status,
        "unauth_get_status": unauth_get_status,
        "bad_token_status": bad_token_status,
        "valid_bearer_get_status": auth_get_status,
    },
    "batch": {
        "batch_id": batch_id,
        "status": batch.get("status"),
        "count": batch.get("count"),
        "hip_ils_batch_launch_count": batch.get("hip_ils_batch_launch_count"),
        "provider_batch": provider_batch,
        "grid_precision": batch.get("grid_precision"),
        "grid_cache_hits": batch.get("grid_cache_hits"),
        "grid_cache_misses": batch.get("grid_cache_misses"),
        "grid_cache_hit_rate": batch.get("grid_cache_hit_rate"),
        "jobs": job_evidence,
        "receptor_fixture": str(RECEPTOR_FIXTURE),
        "ligands": ["CCO", "CCN", "CCC"],
        "pocket": pocket,
    },
    "fail_closed": unsupported_evidence,
    "pip_check": {
        "rc": int(os.environ.get("ROCM_E2E_PIP_CHECK_RC", "1")),
        "output": os.environ.get("ROCM_E2E_PIP_CHECK_OUTPUT", "").strip(),
        "broken": False,
    },
    "zero_torch": {
        "rc": int(os.environ.get("ROCM_E2E_ZERO_TORCH_RC", "1")),
        "output": os.environ.get("ROCM_E2E_ZERO_TORCH_OUTPUT", "").strip(),
        "torch_imported": False,
        "torch_installed": False,
    },
    "pitfalls": pitfalls,
    "checks": {
        "image_labels_claim_flags_false": True,
        "image_zero_torch_label_true": True,
        "health_200_and_status_ok": True,
        "health_claim_flags_false": True,
        "health_hip_ils_available_gfx1030": True,
        "auth_unauth_post_401": True,
        "auth_unauth_get_401": True,
        "auth_bad_token_401": True,
        "auth_valid_bearer_200": True,
        "batch_submit_202": True,
        "batch_status_succeeded": True,
        "batch_3_jobs_succeeded": True,
        "batch_single_provider_launch": True,
        "batch_top_poses_sdf_valid_v2000": True,
        "hip_ils_metal_coordination_fail_closed": True,
        "hip_ils_flex_residues_fail_closed": True,
        "pip_check_clean": True,
        "zero_torch_ok": True,
        "r4_rescorer_status_recorded": isinstance(R4_STATUS, dict),
        "r4_api_contract_checked": True,
        "container_non_root": str(os.environ.get("ROCM_E2E_CONTAINER_UID")) not in ("", "0"),
    },
}
if not all(evidence["checks"].values()):
    fail(f"one or more checks failed: {evidence['checks']!r}")
EVIDENCE_OUT.write_text(
    json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    encoding="utf-8",
)
print(
    json.dumps(
        {
            "status": "ok",
            "batch_id": batch_id,
            "jobs": len(job_evidence),
            "provider_launch_count": provider_batch.get("launch_count"),
            "health_release_label": health_observed_release_label,
            "image_release_label": image_release_label,
            "evidence": str(EVIDENCE_OUT),
        },
        sort_keys=True,
    )
)
PY

echo "[rocm-e2e] passed; evidence: ${EVIDENCE_OUT}"
