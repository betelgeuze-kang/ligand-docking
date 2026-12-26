#!/usr/bin/env bash
# Step8-P1 product Docker E2E verifier (Zero-Torch CPU-Slim image).
# Default: clean --no-cache build of Dockerfile.product, then live health +
# real SMILES -> pH-aware preparation -> docking API job + artifact validation.
# Host requirements: docker and python3 (stdlib only; no external JSON tool).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

PRODUCT_IMAGE="${PRODUCT_IMAGE:-micf-api:v0.13.0-beta}"
EXPECTED_RELEASE_LABEL="${BETELGEUZE_EXPECTED_RELEASE_LABEL:-v0.13.0-beta}"
RELEASE_LABEL="${BETELGEUZE_RELEASE_LABEL:-v0.13.0-beta}"
EVIDENCE_OUT="${PRODUCT_DOCKER_E2E_EVIDENCE:-/tmp/step8_p1_docker_e2e_evidence.json}"
NO_BUILD="${PRODUCT_DOCKER_E2E_NO_BUILD:-0}"
CLEANUP_IMAGE="${PRODUCT_DOCKER_E2E_CLEANUP_IMAGE:-0}"
KEEP_CONTAINER="${PRODUCT_DOCKER_E2E_KEEP_CONTAINER:-0}"
HOST_PORT="${HOST_PORT:-}"
PROD_HOST_PORT="${PROD_HOST_PORT:-}"
CONTAINER_NAME=""
PROD_CONTAINER_NAME=""
DID_BUILD=0

usage() {
  cat <<'USAGE'
Usage: scripts/verify_product_docker_e2e.sh [options]

Options:
  --no-build                       Reuse PRODUCT_IMAGE instead of a clean build.
  --image TAG                      Image tag (default: micf-api:v0.13.0-beta).
  --release-label LABEL            Build-arg RELEASE_LABEL passed to Dockerfile.product
                                   (default: v0.13.0-beta; use v0.13.0-beta locally
                                   until shared code version is synced).
  --expected-release-label LABEL   Expected /api/v1/health release_label
                                   (default: v0.13.0-beta).
  --evidence-out PATH              Evidence JSON output path
                                   (default: /tmp/step8_p1_docker_e2e_evidence.json).
  --host-port PORT                 Host port mapped to container port 8000
                                   (default: choose a free localhost port).
  --cleanup-image                  Remove a freshly built image on exit.
  --keep-container                 Keep the container on exit for debugging.
  -h, --help                       Show this help.

Environment:
  PRODUCT_IMAGE, BETELGEUZE_RELEASE_LABEL, BETELGEUZE_EXPECTED_RELEASE_LABEL,
  PRODUCT_DOCKER_E2E_EVIDENCE, PRODUCT_DOCKER_E2E_NO_BUILD,
  PRODUCT_DOCKER_E2E_CLEANUP_IMAGE, PRODUCT_DOCKER_E2E_KEEP_CONTAINER,
  HOST_PORT.
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-build) NO_BUILD=1 ;;
    --build) NO_BUILD=0 ;;
    --image)
      [[ $# -ge 2 ]] || { echo "error: --image requires a value" >&2; exit 2; }
      PRODUCT_IMAGE="$2"
      shift
      ;;
    --image=*) PRODUCT_IMAGE="${1#*=}" ;;
    --release-label)
      [[ $# -ge 2 ]] || { echo "error: --release-label requires a value" >&2; exit 2; }
      RELEASE_LABEL="$2"
      shift
      ;;
    --release-label=*) RELEASE_LABEL="${1#*=}" ;;
    --expected-release-label)
      [[ $# -ge 2 ]] || { echo "error: --expected-release-label requires a value" >&2; exit 2; }
      EXPECTED_RELEASE_LABEL="$2"
      shift
      ;;
    --expected-release-label=*) EXPECTED_RELEASE_LABEL="${1#*=}" ;;
    --evidence-out)
      [[ $# -ge 2 ]] || { echo "error: --evidence-out requires a value" >&2; exit 2; }
      EVIDENCE_OUT="$2"
      shift
      ;;
    --evidence-out=*) EVIDENCE_OUT="${1#*=}" ;;
    --host-port)
      [[ $# -ge 2 ]] || { echo "error: --host-port requires a value" >&2; exit 2; }
      HOST_PORT="$2"
      shift
      ;;
    --host-port=*) HOST_PORT="${1#*=}" ;;
    --cleanup-image) CLEANUP_IMAGE=1 ;;
    --keep-container) KEEP_CONTAINER=1 ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "error: unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

for tool in docker python3; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "error: required tool not found: $tool" >&2
    exit 1
  fi
done

cleanup() {
  local status=$?
  trap - EXIT
  if [[ -n "${CONTAINER_NAME:-}" && "${KEEP_CONTAINER}" != "1" ]]; then
    if [[ "$status" -ne 0 ]]; then
      echo "--- container logs (tail) ---" >&2
      docker logs --tail 80 "$CONTAINER_NAME" >&2 2>&1 || true
    fi
    docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
  fi
  if [[ -n "${PROD_CONTAINER_NAME:-}" && "${KEEP_CONTAINER}" != "1" ]]; then
    if [[ "$status" -ne 0 ]]; then
      echo "--- prod container logs (tail) ---" >&2
      docker logs --tail 80 "$PROD_CONTAINER_NAME" >&2 2>&1 || true
    fi
    docker rm -f "$PROD_CONTAINER_NAME" >/dev/null 2>&1 || true
  fi
  if [[ "${CLEANUP_IMAGE}" == "1" && "${DID_BUILD}" == "1" && -n "${PRODUCT_IMAGE:-}" ]]; then
    docker image rm -f "$PRODUCT_IMAGE" >/dev/null 2>&1 || true
  fi
  exit "$status"
}
trap cleanup EXIT

if [[ "$NO_BUILD" != "1" ]]; then
  echo "[step8-p1] clean build: docker build --no-cache --build-arg RELEASE_LABEL=${RELEASE_LABEL} -f Dockerfile.product -t ${PRODUCT_IMAGE} ."
  (cd "$REPO_ROOT" && docker build --no-cache --build-arg RELEASE_LABEL="${RELEASE_LABEL}" -f Dockerfile.product -t "${PRODUCT_IMAGE:-micf-api:v0.13.0-beta}" .)
  DID_BUILD=1
else
  echo "[step8-p1] reusing image (--no-build): ${PRODUCT_IMAGE}"
  if ! docker image inspect "$PRODUCT_IMAGE" >/dev/null 2>&1; then
    echo "error: image not found for --no-build: ${PRODUCT_IMAGE}" >&2
    exit 1
  fi
fi

IMAGE_ID="$(docker image inspect --format '{{.Id}}' "$PRODUCT_IMAGE")"
IMAGE_SIZE_BYTES="$(docker image inspect --format '{{.Size}}' "$PRODUCT_IMAGE")"

if [[ -z "$HOST_PORT" ]]; then
  HOST_PORT="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
fi
if ! [[ "$HOST_PORT" =~ ^[0-9]+$ ]] || (( HOST_PORT < 1 || HOST_PORT > 65535 )); then
  echo "error: invalid host port: ${HOST_PORT}" >&2
  exit 1
fi

CONTAINER_NAME="micf-step8-p1-e2e-$$-${RANDOM}"
docker run -d --name "$CONTAINER_NAME" \
  -e PRODUCT_API_AUTH_REQUIRED=0 \
  -e PRODUCT_API_RATE_LIMIT_PER_MINUTE=0 \
  -e PRODUCT_API_TENANT_DAILY_QUOTA=0 \
  -e PRODUCT_API_METRICS_ENABLED=1 \
  -p "127.0.0.1:${HOST_PORT}:8000" \
  "$PRODUCT_IMAGE" >/dev/null

export STEP8_P1_BASE_URL="http://127.0.0.1:${HOST_PORT}"
export STEP8_P1_EXPECTED_RELEASE_LABEL="$EXPECTED_RELEASE_LABEL"
export STEP8_P1_PRODUCT_IMAGE="$PRODUCT_IMAGE"
export STEP8_P1_IMAGE_ID="$IMAGE_ID"
export STEP8_P1_IMAGE_SIZE_BYTES="$IMAGE_SIZE_BYTES"
export STEP8_P1_BUILD="$DID_BUILD"
export STEP8_P1_NO_BUILD="$NO_BUILD"
export STEP8_P1_EVIDENCE_OUT="$EVIDENCE_OUT"
export STEP8_P1_RECEPTOR_FIXTURE="${REPO_ROOT}/tests/fixtures/prepared_peptide_v1/asg_heavy.pdb"
export STEP8_P1_CONTAINER_NAME="$CONTAINER_NAME"
export STEP8_P1_HOST_PORT="$HOST_PORT"

python3 - <<'PY'
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.request

ASPIRIN_SMILES = "CC(=O)Oc1ccccc1C(=O)O"
BASE_URL = os.environ["STEP8_P1_BASE_URL"].rstrip("/")
EXPECTED_RELEASE_LABEL = os.environ["STEP8_P1_EXPECTED_RELEASE_LABEL"]
PRODUCT_IMAGE = os.environ["STEP8_P1_PRODUCT_IMAGE"]
IMAGE_ID = os.environ["STEP8_P1_IMAGE_ID"]
IMAGE_SIZE_BYTES = int(os.environ["STEP8_P1_IMAGE_SIZE_BYTES"])
DID_BUILD = os.environ["STEP8_P1_BUILD"] == "1"
NO_BUILD = os.environ["STEP8_P1_NO_BUILD"] == "1"
EVIDENCE_OUT = Path(os.environ["STEP8_P1_EVIDENCE_OUT"]).expanduser()
RECEPTOR_FIXTURE = Path(os.environ["STEP8_P1_RECEPTOR_FIXTURE"])
CONTAINER_NAME = os.environ["STEP8_P1_CONTAINER_NAME"]
HOST_PORT = int(os.environ["STEP8_P1_HOST_PORT"])


def fail(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(1)


def http_request(
    method: str,
    path: str,
    payload: dict | None = None,
    *,
    timeout: float = 30.0,
) -> tuple[int, dict[str, str], bytes]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        BASE_URL + path,
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()), exc.read()


def http_json(
    method: str,
    path: str,
    payload: dict | None = None,
    *,
    timeout: float = 30.0,
) -> tuple[int, dict[str, str], dict]:
    status, headers, body = http_request(
        method,
        path,
        payload,
        timeout=timeout,
    )
    try:
        decoded = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        decoded = {"raw": body[:500].decode("utf-8", errors="replace")}
    if not isinstance(decoded, dict):
        decoded = {"value": decoded}
    return status, {k.lower(): v for k, v in headers.items()}, decoded


# 1. Wait for /api/v1/health and assert honest release/claim flags.
deadline = time.monotonic() + 60.0
health: dict | None = None
health_http_status: int | None = None
last_health_error = ""
while time.monotonic() < deadline:
    try:
        status, _headers, payload = http_json("GET", "/api/v1/health", timeout=5.0)
        health_http_status = status
        if status == 200:
            health = payload
            break
        last_health_error = f"HTTP {status}: {payload!r}"
    except Exception as exc:  # noqa: BLE001 - retried until timeout
        last_health_error = f"{type(exc).__name__}: {exc}"
    time.sleep(0.5)
if health is None or health_http_status != 200:
    fail(
        "health endpoint did not return HTTP 200 within 60s: "
        f"{last_health_error or health_http_status}"
    )
if health.get("status") != "ok":
    fail(f"health status is not ok: {health.get('status')!r}")
if health.get("release_label") != EXPECTED_RELEASE_LABEL:
    fail(
        "release_label mismatch: "
        f"{health.get('release_label')!r} != {EXPECTED_RELEASE_LABEL!r}"
    )
if health.get("claim_safe") is not False:
    fail(f"health claim_safe must be false: {health.get('claim_safe')!r}")
for flag in (
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
):
    if health.get(flag) is not False:
        fail(f"health {flag} must be false: {health.get(flag)!r}")
if health.get("rdkit_available") is not True:
    fail("health rdkit_available must be true in the product image")
if health.get("smiles_prep") is not True:
    fail("health smiles_prep must be true in the product image")

# 2. Submit a real SMILES + pH-aware preparation docking job.
if not RECEPTOR_FIXTURE.is_file():
    fail(f"receptor fixture missing: {RECEPTOR_FIXTURE}")
receptor_text = RECEPTOR_FIXTURE.read_text(encoding="utf-8")
submit_payload = {
    "receptor": {"filename": "asg_heavy.pdb", "content": receptor_text},
    "ligand_smiles": ASPIRIN_SMILES,
    "prepare_ph": 7.4,
    "protonation_policy": "ph74_heuristic",
    "top_k": 1,
    "refine": False,
    "max_conformers": 1,
}
submit_status, _submit_headers, submitted = http_json(
    "POST",
    "/api/v1/docking/jobs",
    submit_payload,
    timeout=60.0,
)
if submit_status != 202:
    fail(f"job submit expected HTTP 202, got {submit_status}: {submitted!r}")
job_id = submitted.get("job_id")
if not isinstance(job_id, str) or not job_id:
    fail(f"job submit response missing job_id: {submitted!r}")
if submitted.get("claim_safe") is not False:
    fail(f"submitted job claim_safe must be false: {submitted.get('claim_safe')!r}")

# 3. Poll the job to a terminal state; require succeeded.
deadline = time.monotonic() + 180.0
job: dict | None = None
while time.monotonic() < deadline:
    job_status, _job_headers, job_payload = http_json(
        "GET",
        f"/api/v1/docking/jobs/{job_id}",
        timeout=30.0,
    )
    if job_status != 200:
        fail(f"job status endpoint returned HTTP {job_status}: {job_payload!r}")
    job = job_payload
    if isinstance(job.get("progress"), dict) and job["progress"].get("terminal"):
        break
    time.sleep(0.5)
else:
    fail(f"job {job_id} did not reach a terminal state within 180s")
assert job is not None
if job.get("status") != "succeeded":
    fail(
        f"job {job_id} ended with status={job.get('status')!r} "
        f"error={job.get('error')!r}"
    )
if job.get("claim_safe") is not False:
    fail(f"job claim_safe must be false: {job.get('claim_safe')!r}")
for flag in (
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
):
    if job.get(flag) is not False:
        fail(f"job {flag} must be false: {job.get(flag)!r}")
options = job.get("options")
if not isinstance(options, dict):
    fail(f"job missing options: {job!r}")
if options.get("prepare_ph") != 7.4:
    fail(f"job options prepare_ph mismatch: {options.get('prepare_ph')!r}")
if options.get("protonation_policy") != "ph74_heuristic":
    fail(
        "job options protonation_policy mismatch: "
        f"{options.get('protonation_policy')!r}"
    )

# 4. Validate response preparation metadata (aspirin carboxylate, -1).
preparation = job.get("preparation")
if not isinstance(preparation, dict):
    fail(f"job missing preparation metadata: {job!r}")


def rule_blob(rules: object) -> str:
    if isinstance(rules, list):
        parts: list[str] = []
        for entry in rules:
            if isinstance(entry, str):
                parts.append(entry)
            elif isinstance(entry, dict):
                parts.append(
                    " ".join(
                        str(entry.get(key, ""))
                        for key in (
                            "rule_id",
                            "id",
                            "name",
                            "description",
                            "label",
                        )
                    )
                )
            else:
                parts.append(str(entry))
        return " ".join(parts).lower()
    return str(rules).lower()


def assert_preparation_fields(payload: dict, label: str) -> None:
    if payload.get("input_smiles") != ASPIRIN_SMILES:
        fail(
            f"{label} input_smiles mismatch: "
            f"{payload.get('input_smiles')!r}"
        )
    if payload.get("formal_charge") != -1:
        fail(
            f"{label} formal_charge must be -1 for aspirin carboxylate: "
            f"{payload.get('formal_charge')!r}"
        )
    if payload.get("protonation_policy") != "ph74_heuristic":
        fail(
            f"{label} protonation_policy mismatch: "
            f"{payload.get('protonation_policy')!r}"
        )
    if payload.get("ph") != 7.4:
        fail(f"{label} ph mismatch: {payload.get('ph')!r}")
    if payload.get("protonation_applied") is not True:
        fail(f"{label} protonation_applied must be true")
    if "carboxy" not in rule_blob(payload.get("protonation_rules_applied")):
        fail(
            f"{label} missing carboxylic protonation rule: "
            f"{payload.get('protonation_rules_applied')!r}"
        )
    for flag in ("claim_safe", "calibrated", "scientifically_validated"):
        if payload.get(flag) is not False:
            fail(f"{label} {flag} must be false: {payload.get(flag)!r}")
    if "sdf_text" in payload:
        fail(f"{label} must not embed sdf_text")


assert_preparation_fields(preparation, "response preparation")
if preparation.get("artifact_ready") is not True:
    fail(f"response preparation artifact_ready must be true: {preparation!r}")
if preparation.get("sdf_filename") != "prepared_ligand.sdf":
    fail(
        "response preparation sdf_filename mismatch: "
        f"{preparation.get('sdf_filename')!r}"
    )

# 5. Download and validate artifacts through the API endpoint.
def fetch_artifact(name: str) -> tuple[int, dict[str, str], bytes]:
    status, headers, body = http_request(
        "GET",
        f"/api/v1/docking/jobs/{job_id}/artifacts/{name}",
        timeout=30.0,
    )
    if status != 200:
        fail(f"artifact {name} expected HTTP 200, got {status}: {body[:300]!r}")
    return status, {k.lower(): v for k, v in headers.items()}, body


prepared_status, prepared_headers, prepared_bytes = fetch_artifact(
    "prepared_ligand.sdf"
)
prep_json_status, prep_json_headers, prep_json_bytes = fetch_artifact(
    "preparation.json"
)
top_poses_status, top_poses_headers, top_poses_bytes = fetch_artifact(
    "top_poses.sdf"
)
if not prepared_headers.get("content-type", "").startswith(
    "chemical/x-mdl-sdfile"
):
    fail(
        "prepared_ligand.sdf content-type mismatch: "
        f"{prepared_headers.get('content-type')!r}"
    )
if not prep_json_headers.get("content-type", "").startswith("application/json"):
    fail(
        "preparation.json content-type mismatch: "
        f"{prep_json_headers.get('content-type')!r}"
    )
if not top_poses_headers.get("content-type", "").startswith(
    "chemical/x-mdl-sdfile"
):
    fail(
        "top_poses.sdf content-type mismatch: "
        f"{top_poses_headers.get('content-type')!r}"
    )

try:
    prepared_text = prepared_bytes.decode("utf-8")
except UnicodeDecodeError as exc:
    fail(f"prepared_ligand.sdf is not UTF-8: {exc}")
if "V2000" not in prepared_text:
    fail("prepared_ligand.sdf is missing V2000")
if "V3000" in prepared_text:
    fail("prepared_ligand.sdf must be pure V2000 (V3000 found)")
if "M  END" not in prepared_text:
    fail("prepared_ligand.sdf is missing M  END")
if not prepared_text.rstrip().endswith("$$$$"):
    fail("prepared_ligand.sdf is missing $$$$ record delimiter")
if ">  <" in prepared_text or re.search(r"(?m)^>\s+<", prepared_text):
    fail("prepared_ligand.sdf must be pure V2000 without SD data fields")

try:
    prep_json = json.loads(prep_json_bytes.decode("utf-8"))
except (UnicodeDecodeError, json.JSONDecodeError) as exc:
    fail(f"preparation.json is not valid JSON: {exc}")
if not isinstance(prep_json, dict):
    fail("preparation.json must be a JSON object")
assert_preparation_fields(prep_json, "preparation.json")

try:
    top_poses_text = top_poses_bytes.decode("utf-8")
except UnicodeDecodeError as exc:
    fail(f"top_poses.sdf is not UTF-8: {exc}")
if "V2000" not in top_poses_text:
    fail("top_poses.sdf is missing V2000")
if "M  END" not in top_poses_text:
    fail("top_poses.sdf is missing M  END")
if not top_poses_text.rstrip().endswith("$$$$"):
    fail("top_poses.sdf is missing $$$$ record delimiter")

artifact_bytes = {
    "prepared_ligand.sdf": prepared_bytes,
    "preparation.json": prep_json_bytes,
    "top_poses.sdf": top_poses_bytes,
}
artifact_headers = {
    "prepared_ligand.sdf": prepared_headers,
    "preparation.json": prep_json_headers,
    "top_poses.sdf": top_poses_headers,
}
artifact_statuses = {
    "prepared_ligand.sdf": prepared_status,
    "preparation.json": prep_json_status,
    "top_poses.sdf": top_poses_status,
}
artifact_evidence = {}
for name in artifact_bytes:
    body = artifact_bytes[name]
    artifact_evidence[name] = {
        "http_status": artifact_statuses[name],
        "content_type": artifact_headers[name].get("content-type", ""),
        "bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
    }
artifact_evidence["prepared_ligand.sdf"].update(
    {
        "v2000": True,
        "v3000_present": False,
        "m_end": True,
        "dollar_delimiter": True,
        "sd_fields_present": False,
    }
)
artifact_evidence["preparation.json"].update(
    {
        "formal_charge": prep_json.get("formal_charge"),
        "protonation_policy": prep_json.get("protonation_policy"),
        "ph": prep_json.get("ph"),
        "protonation_applied": prep_json.get("protonation_applied"),
        "carboxylic_rule_present": True,
        "claim_safe": prep_json.get("claim_safe"),
        "calibrated": prep_json.get("calibrated"),
        "scientifically_validated": prep_json.get("scientifically_validated"),
    }
)
artifact_evidence["top_poses.sdf"].update(
    {
        "v2000": True,
        "m_end": True,
        "dollar_delimiter": True,
    }
)

evidence = {
    "schema": "step8_p1_product_docker_e2e_evidence_v1",
    "generated_at_utc": datetime.datetime.now(datetime.timezone.utc)
    .replace(microsecond=0)
    .isoformat(),
    "image": PRODUCT_IMAGE,
    "image_id": IMAGE_ID,
    "image_size_bytes": IMAGE_SIZE_BYTES,
    "build": DID_BUILD,
    "no_build": NO_BUILD,
    "container_name": CONTAINER_NAME,
    "host_port": HOST_PORT,
    "base_url": BASE_URL,
    "expected_release_label": EXPECTED_RELEASE_LABEL,
    "release_label": health.get("release_label"),
    "health_http_status": health_http_status,
    "health_status": health.get("status"),
    "health_claim_safe": health.get("claim_safe"),
    "submit_http_status": submit_status,
    "job_id": job_id,
    "job_status": job.get("status"),
    "job_error": job.get("error"),
    "options": options,
    "preparation": preparation,
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "artifacts": artifact_evidence,
    "artifact_sizes": {
        name: artifact_evidence[name]["bytes"] for name in artifact_bytes
    },
    "artifact_sha256": {
        name: artifact_evidence[name]["sha256"] for name in artifact_bytes
    },
    "checks": {
        "health_200": True,
        "release_label_matches": True,
        "claim_flags_false": True,
        "submit_202": True,
        "job_succeeded": True,
        "prepared_ligand_v2000_no_sd_fields": True,
        "preparation_formal_charge_minus_1": True,
        "preparation_carboxylic_rule": True,
        "preparation_json_valid": True,
        "top_poses_v2000": True,
        "rdkit_available": True,
        "smiles_prep_available": True,
    },
    "health": health,
}

EVIDENCE_OUT.parent.mkdir(parents=True, exist_ok=True)
tmp_path = EVIDENCE_OUT.with_name(EVIDENCE_OUT.name + ".tmp")
tmp_path.write_text(
    json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
    + "\n",
    encoding="utf-8",
)
tmp_path.replace(EVIDENCE_OUT)
print("[step8-p1] evidence written: " + str(EVIDENCE_OUT))
print(
    json.dumps(
        {
            "image": PRODUCT_IMAGE,
            "image_size_bytes": IMAGE_SIZE_BYTES,
            "build": DID_BUILD,
            "no_build": NO_BUILD,
            "release_label": evidence["release_label"],
            "job_id": job_id,
            "job_status": evidence["job_status"],
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
            "artifact_sizes": evidence["artifact_sizes"],
            "evidence": str(EVIDENCE_OUT),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
)
PY

echo "[step9-prod] verifying pip check and zero-torch inside ${PRODUCT_IMAGE}"
docker run --rm "$PRODUCT_IMAGE" python -m pip check
docker run --rm "$PRODUCT_IMAGE" python -c "import importlib.util; assert importlib.util.find_spec('torch') is None, 'torch must not be installed'"
docker run --rm "$PRODUCT_IMAGE" python -c "import importlib, importlib.util, pathlib, sys, betelgeuze_engine_v2; root=pathlib.Path(betelgeuze_engine_v2.__file__).resolve().parent/'docking'; mod_file=root/'rescorer_r4_pose_vs.py'; weights=root/'rescorer_r4_pose_vs.json'; assert mod_file.is_file() == weights.is_file(), 'R4-PoseVS module/weights must be present together'; present=mod_file.is_file(); print('r4_rescorer_present=' + str(present).lower()); module=importlib.import_module('betelgeuze_engine_v2.docking.rescorer_r4_pose_vs') if present else None; ok=(not present) or (module is not None and callable(getattr(module,'load_r4_rescorer',None)) and (callable(getattr(module,'score_pose',None)) or callable(getattr(module.load_r4_rescorer(),'score_pose',None)))); sys.exit(0 if ok else 1)"

if [[ -z "$PROD_HOST_PORT" ]]; then
  PROD_HOST_PORT="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
fi
if ! [[ "$PROD_HOST_PORT" =~ ^[0-9]+$ ]] || (( PROD_HOST_PORT < 1 || PROD_HOST_PORT > 65535 )); then
  echo "error: invalid prod host port: ${PROD_HOST_PORT}" >&2
  exit 1
fi

PROD_API_TOKEN="betelgeuze-prod-e2e-token-$$-${RANDOM}"
PROD_CONTAINER_NAME="micf-step9-prod-e2e-$$-${RANDOM}"
docker run -d --name "$PROD_CONTAINER_NAME" \
  -e PRODUCT_API_AUTH_REQUIRED=1 \
  -e PRODUCT_API_TOKEN="$PROD_API_TOKEN" \
  -e PRODUCT_API_RATE_LIMIT_PER_MINUTE=120 \
  -e PRODUCT_API_TENANT_DAILY_QUOTA=5000 \
  -e PRODUCT_API_METRICS_ENABLED=1 \
  -p "127.0.0.1:${PROD_HOST_PORT}:8000" \
  "$PRODUCT_IMAGE" >/dev/null

export STEP9_PROD_BASE_URL="http://127.0.0.1:${PROD_HOST_PORT}"
export STEP9_PROD_API_TOKEN="$PROD_API_TOKEN"
export STEP9_PROD_CONTAINER_NAME="$PROD_CONTAINER_NAME"
export STEP9_PROD_HOST_PORT="$PROD_HOST_PORT"
export STEP9_PROD_REPO_ROOT="${REPO_ROOT}"
export STEP9_PROD_RECEPTOR_FIXTURE="${REPO_ROOT}/tests/fixtures/step9_w2/1crn_protein.pdb"
export STEP9_PROD_MMCIF_FIXTURE="${REPO_ROOT}/tests/fixtures/step9_waveB_w2/1crn_protein.cif"
export STEP9_PROD_SSBOND_FIXTURE="${REPO_ROOT}/tests/fixtures/step9_waveB_w2/1crn_ssbond.pdb"
export STEP8_P1_EVIDENCE_OUT="$EVIDENCE_OUT"
export STEP8_P1_EXPECTED_RELEASE_LABEL="$EXPECTED_RELEASE_LABEL"

python3 - <<'PY'
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.request

IBUPROFEN_RACEMIC_SMILES = "CC(C)Cc1ccc(C(C)C(=O)O)cc1"
EXCESS_STEREO_SMILES = "CC(F)C(Cl)C(Br)C(I)C"
BASE_URL = os.environ["STEP9_PROD_BASE_URL"].rstrip("/")
API_TOKEN = os.environ["STEP9_PROD_API_TOKEN"]
CONTAINER_NAME = os.environ["STEP9_PROD_CONTAINER_NAME"]
HOST_PORT = int(os.environ["STEP9_PROD_HOST_PORT"])
RECEPTOR_FIXTURE = Path(os.environ["STEP9_PROD_RECEPTOR_FIXTURE"])
MMCIF_FIXTURE = Path(os.environ["STEP9_PROD_MMCIF_FIXTURE"])
SSBOND_FIXTURE = Path(os.environ["STEP9_PROD_SSBOND_FIXTURE"])
REPO_ROOT = Path(os.environ["STEP9_PROD_REPO_ROOT"]).resolve()
RECEPTOR_RELATIVE_PATH = RECEPTOR_FIXTURE.resolve().relative_to(REPO_ROOT).as_posix()
MMCIF_RELATIVE_PATH = MMCIF_FIXTURE.resolve().relative_to(REPO_ROOT).as_posix()
SSBOND_RELATIVE_PATH = SSBOND_FIXTURE.resolve().relative_to(REPO_ROOT).as_posix()
EVIDENCE_OUT = Path(os.environ["STEP8_P1_EVIDENCE_OUT"]).expanduser()
EXPECTED_RELEASE_LABEL = os.environ["STEP8_P1_EXPECTED_RELEASE_LABEL"]


def fail(message: str) -> None:
    print(f"error: [step9-prod] {message}", file=sys.stderr)
    raise SystemExit(1)


def http_request(
    method: str,
    path: str,
    payload: dict | None = None,
    *,
    bearer_token: str | None = None,
    timeout: float = 60.0,
) -> tuple[int, dict[str, str], bytes]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if bearer_token is not None:
        headers["Authorization"] = f"Bearer {bearer_token}"
    request = urllib.request.Request(
        BASE_URL + path,
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def http_json(
    method: str,
    path: str,
    payload: dict | None = None,
    *,
    bearer_token: str | None = None,
    timeout: float = 60.0,
) -> tuple[int, dict[str, str], dict]:
    status, headers, body = http_request(
        method,
        path,
        payload,
        bearer_token=bearer_token,
        timeout=timeout,
    )
    try:
        decoded = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        decoded = {"raw": body[:500].decode("utf-8", errors="replace")}
    if not isinstance(decoded, dict):
        decoded = {"value": decoded}
    return status, headers, decoded


def parse_sdf_records(sdf_text: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    for raw_block in sdf_text.split("$$$$"):
        block = raw_block.strip()
        if not block:
            continue
        if "V2000" not in block or "M  END" not in block:
            fail("unified top_poses.sdf contains malformed non-V2000 record")
        props: dict[str, str] = {}
        for match in re.finditer(r"(?m)^>\s+<([^>]+)>\s*\n([^\n]*)", block):
            props[match.group(1).strip()] = match.group(2).strip()
        records.append(props)
    return records


def parse_pdb_receptor_summary(pdb_text: str) -> dict:
    atom_lines = [
        line for line in pdb_text.splitlines() if line.startswith("ATOM  ")
    ]
    if not atom_lines:
        fail("production receptor fixture contains no PDB ATOM records")
    residues: set[tuple[str, str, str, str]] = set()
    residue_names: set[str] = set()
    chain_ids: set[str] = set()
    coordinates: list[tuple[float, float, float]] = []
    for line in atom_lines:
        try:
            x = float(line[30:38])
            y = float(line[38:46])
            z = float(line[46:54])
        except (ValueError, IndexError):
            fail(f"production receptor fixture has malformed ATOM line: {line!r}")
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            fail(f"production receptor fixture has non-finite coordinates: {line!r}")
        residue_name = line[17:20].strip()
        chain_id = line[21].strip() or "A"
        residue_seq = line[22:26].strip()
        insertion_code = line[26].strip()
        residues.add((chain_id, residue_seq, insertion_code, residue_name))
        residue_names.add(residue_name)
        chain_ids.add(chain_id)
        coordinates.append((x, y, z))
    count = len(coordinates)
    center = [
        round(sum(coord[axis] for coord in coordinates) / count, 3)
        for axis in range(3)
    ]
    return {
        "format": "pdb",
        "atom_count": len(atom_lines),
        "residue_count": len(residues),
        "residue_name_count": len(residue_names),
        "chain_ids": sorted(chain_ids),
        "center": center,
    }


def parse_cif_receptor_summary(cif_text: str) -> dict:
    atom_rows = [
        line.split()
        for line in cif_text.splitlines()
        if line.startswith(("ATOM ", "HETATM "))
    ]
    if not atom_rows:
        fail("mmCIF receptor fixture contains no ATOM/HETATM rows")
    residues: set[tuple[str, str, str, str]] = set()
    residue_names: set[str] = set()
    chain_ids: set[str] = set()
    coordinates: list[tuple[float, float, float]] = []
    for row in atom_rows:
        if len(row) < 13:
            fail(f"mmCIF fixture has malformed atom_site row: {row!r}")
        try:
            x = float(row[10])
            y = float(row[11])
            z = float(row[12])
        except ValueError:
            fail(f"mmCIF fixture has non-numeric coordinates: {row!r}")
        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            fail(f"mmCIF fixture has non-finite coordinates: {row!r}")
        comp = row[5]
        chain = row[6]
        seq = row[8]
        insertion = row[9]
        residues.add((chain, seq, insertion, comp))
        residue_names.add(comp)
        chain_ids.add(chain)
        coordinates.append((x, y, z))
    count = len(coordinates)
    center = [
        round(sum(coord[axis] for coord in coordinates) / count, 3)
        for axis in range(3)
    ]
    connectivity_records = 0
    in_struct_conn = False
    for raw_line in cif_text.splitlines():
        stripped = raw_line.strip()
        if stripped == "_struct_conn.id":
            in_struct_conn = True
            continue
        if in_struct_conn:
            if stripped == "#":
                break
            if not stripped or stripped.startswith("_"):
                continue
            connectivity_records += 1
    return {
        "format": "cif",
        "atom_count": len(atom_rows),
        "residue_count": len(residues),
        "residue_name_count": len(residue_names),
        "chain_ids": sorted(chain_ids),
        "center": center,
        "connectivity_records": connectivity_records,
    }


def pdb_connectivity_counts(pdb_text: str) -> dict[str, int]:
    lines = pdb_text.splitlines()
    ssbond = sum(1 for line in lines if line.startswith("SSBOND"))
    link = sum(1 for line in lines if line.startswith("LINK"))
    conect = sum(1 for line in lines if line.startswith("CONECT"))
    return {
        "ssbond": ssbond,
        "link": link,
        "conect": conect,
        "total": ssbond + link + conect,
    }


def run_clean_receptor_scenario(
    *,
    scenario_name: str,
    fixture_path: Path,
    relative_path: str,
    connectivity_records: int,
) -> dict:
    if not fixture_path.is_file():
        fail(f"{scenario_name} receptor fixture missing: {fixture_path}")
    receptor_text = fixture_path.read_text(encoding="utf-8")
    if fixture_path.suffix.lower() in {".cif", ".mmcif"}:
        receptor_summary = parse_cif_receptor_summary(receptor_text)
        format_name = "cif"
        connectivity_records = int(
            receptor_summary.get("connectivity_records", connectivity_records)
        )
        connectivity_counts = {}
    else:
        receptor_summary = parse_pdb_receptor_summary(receptor_text)
        format_name = "pdb"
        connectivity_counts = pdb_connectivity_counts(receptor_text)
        connectivity_records = int(
            connectivity_counts["ssbond"] + connectivity_counts["link"]
        )
    residue_count = int(receptor_summary["residue_count"])
    atom_count = int(receptor_summary["atom_count"])
    if residue_count <= 30 or atom_count < 300:
        fail(
            f"{scenario_name} receptor is not a real multi-residue protein: "
            f"{residue_count} residues/{atom_count} atoms ({relative_path})"
        )
    if connectivity_records < 1:
        fail(
            f"{scenario_name} receptor fixture lacks connectivity records "
            f"(expected LINK/SSBOND/_struct_conn): {relative_path}"
        )
    scenario_pocket = {
        "center": list(receptor_summary["center"]),
        "size": [24.0, 24.0, 24.0],
    }
    scenario_payload = {
        "receptor": {"filename": fixture_path.name, "content": receptor_text},
        "ligand_smiles": IBUPROFEN_RACEMIC_SMILES,
        "prepare_ph": 7.4,
        "protonation_policy": "ph74_heuristic",
        "enumerate_stereoisomers": True,
        "max_stereoisomers": 8,
        "top_k": 2,
        "refine": True,
        "max_conformers": 1,
        "pocket": scenario_pocket,
        "clean_rcsb_receptor": True,
    }
    submit_status, _headers, submitted = http_json(
        "POST",
        "/api/v1/docking/jobs",
        scenario_payload,
        bearer_token=API_TOKEN,
        timeout=60.0,
    )
    if submit_status != 202:
        fail(
            f"{scenario_name} submit expected HTTP 202, got "
            f"{submit_status}: {submitted!r}"
        )
    job_id = str(submitted.get("job_id") or "")
    if not job_id:
        fail(f"{scenario_name} submit response missing job_id: {submitted!r}")
    if submitted.get("claim_safe") is not False:
        fail(f"{scenario_name} submit claim_safe must be false")
    if submitted.get("clean_rcsb_receptor") is not True:
        fail(
            f"{scenario_name} submit clean_rcsb_receptor must be true: "
            f"{submitted.get('clean_rcsb_receptor')!r}"
        )
    deadline = time.monotonic() + 240.0
    job: dict | None = None
    while time.monotonic() < deadline:
        status_code, _headers, payload = http_json(
            "GET",
            f"/api/v1/docking/jobs/{job_id}",
            bearer_token=API_TOKEN,
            timeout=30.0,
        )
        if status_code != 200:
            fail(
                f"{scenario_name} poll job {job_id} returned HTTP "
                f"{status_code}: {payload!r}"
            )
        job = payload
        if isinstance(job.get("progress"), dict) and job["progress"].get("terminal"):
            break
        time.sleep(0.5)
    else:
        fail(f"{scenario_name} job {job_id} did not reach terminal state within 240s")
    assert job is not None
    if job.get("status") != "succeeded":
        fail(
            f"{scenario_name} job {job_id} failed: status={job.get('status')!r} "
            f"error={job.get('error')!r}"
        )
    if job.get("error") is not None:
        fail(f"{scenario_name} job {job_id} reported error={job.get('error')!r}")
    if job.get("claim_safe") is not False:
        fail(f"{scenario_name} job claim_safe must be false")
    summary = job.get("summary")
    if not isinstance(summary, dict):
        fail(f"{scenario_name} job missing summary payload")
    if summary.get("status") != "ok":
        fail(f"{scenario_name} summary status must be ok: {summary.get('status')!r}")
    if summary.get("receptor_cleaning") != "rcsb_opt_in":
        fail(
            f"{scenario_name} expected receptor_cleaning='rcsb_opt_in', got "
            f"{summary.get('receptor_cleaning')!r}"
        )
    if summary.get("receptor_connectivity_policy") != "record_unrepresented":
        fail(
            f"{scenario_name} expected connectivity policy "
            f"'record_unrepresented', got "
            f"{summary.get('receptor_connectivity_policy')!r}"
        )
    summary_counts = summary.get("counts")
    if not isinstance(summary_counts, dict) or summary_counts.get("receptor_atoms") != atom_count:
        fail(
            f"{scenario_name} receptor atom count mismatch: "
            f"{summary_counts!r} != {atom_count}"
        )
    sdf_status, sdf_headers, sdf_bytes = http_request(
        "GET",
        f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.sdf",
        bearer_token=API_TOKEN,
    )
    if sdf_status != 200:
        fail(f"{scenario_name} top_poses.sdf download expected 200, got {sdf_status}")
    sdf_content_type = sdf_headers.get("content-type", "")
    if "chemical/x-mdl-sdfile" not in sdf_content_type:
        fail(
            f"{scenario_name} top_poses.sdf unexpected content-type: "
            f"{sdf_content_type!r}"
        )
    records = parse_sdf_records(sdf_bytes.decode("utf-8"))
    if len(records) < 2:
        fail(
            f"{scenario_name} expected at least 2 poses in top_poses.sdf, got "
            f"{len(records)}"
        )
    seen_indices: set[str] = set()
    seen_smiles: set[str] = set()
    for idx, props in enumerate(records, start=1):
        for required_tag in (
            "BETELGEUZE_RANK",
            "BETELGEUZE_ISOMER_INDEX",
            "BETELGEUZE_ISOMER_SMILES",
            "BETELGEUZE_CLAIM_SAFE",
        ):
            if required_tag not in props or not props[required_tag]:
                fail(
                    f"{scenario_name} top_poses.sdf record {idx} missing tag "
                    f"{required_tag}: {props!r}"
                )
        if props["BETELGEUZE_CLAIM_SAFE"] != "false":
            fail(
                f"{scenario_name} top_poses.sdf record {idx} "
                "BETELGEUZE_CLAIM_SAFE must be false"
            )
        seen_indices.add(props["BETELGEUZE_ISOMER_INDEX"])
        seen_smiles.add(props["BETELGEUZE_ISOMER_SMILES"])
    if seen_indices != {"0", "1"}:
        fail(
            f"{scenario_name} top_poses.sdf expected both isomer indices "
            f"{{'0', '1'}}, got {seen_indices!r}"
        )
    if len(seen_smiles) != 2 or not (
        any("[C@H]" in s for s in seen_smiles)
        and any("[C@@H]" in s for s in seen_smiles)
    ):
        fail(
            f"{scenario_name} top_poses.sdf must contain both R and S "
            f"ibuprofen isomers, got {seen_smiles!r}"
        )
    evidence = {
        "scenario": scenario_name,
        "auth_required": True,
        "health_release_label": EXPECTED_RELEASE_LABEL,
        "receptor_fixture": relative_path,
        "receptor_filename": fixture_path.name,
        "receptor_format": format_name,
        "receptor_residue_count": residue_count,
        "receptor_atom_count": atom_count,
        "receptor_residue_type_count": int(receptor_summary["residue_name_count"]),
        "receptor_connectivity_records": connectivity_records,
        "receptor_connectivity_counts": connectivity_counts,
        "receptor_cleaning": "rcsb_opt_in",
        "receptor_connectivity_policy": "record_unrepresented",
        "clean_rcsb_receptor": True,
        "pocket": scenario_pocket,
        "ligand_smiles": IBUPROFEN_RACEMIC_SMILES,
        "prepare_ph": 7.4,
        "refine": True,
        "enumerate_stereoisomers": True,
        "stereoisomer_count": 2,
        "isomer_smiles": sorted(seen_smiles),
        "submit_http_status": submit_status,
        "job_id": job_id,
        "job_status": job.get("status"),
        "top_poses_sdf_http_status": sdf_status,
        "top_poses_sdf_content_type": sdf_content_type,
        "top_poses_sdf_pose_count": len(records),
        "top_poses_sdf_bytes": len(sdf_bytes),
        "top_poses_sdf_sha256": hashlib.sha256(sdf_bytes).hexdigest(),
        "claim_safe": False,
    }
    return evidence


# 1. Wait for /api/v1/health on authenticated production container.
deadline = time.monotonic() + 60.0
health: dict | None = None
while time.monotonic() < deadline:
    try:
        status, _headers, payload = http_json("GET", "/api/v1/health", timeout=5.0)
        if status == 200:
            health = payload
            break
    except Exception:
        pass
    time.sleep(0.5)
if health is None:
    fail("authenticated prod container health endpoint did not return HTTP 200 within 60s")
if health.get("release_label") != EXPECTED_RELEASE_LABEL:
    fail(f"prod container release_label mismatch: {health.get('release_label')!r}")
if health.get("claim_safe") is not False:
    fail("prod container health claim_safe must be false")

# 2. Enforce PRODUCT_API_AUTH_REQUIRED=1: reject unauthenticated & bad-token requests with 401.
if not RECEPTOR_FIXTURE.is_file():
    fail(f"multi-residue receptor fixture missing: {RECEPTOR_FIXTURE}")
receptor_text = RECEPTOR_FIXTURE.read_text(encoding="utf-8")
receptor_summary = parse_pdb_receptor_summary(receptor_text)
receptor_residue_count = int(receptor_summary["residue_count"])
receptor_atom_count = int(receptor_summary["atom_count"])
if receptor_residue_count <= 30 or receptor_atom_count < 300:
    fail(
        "production receptor fixture must be a real multi-residue protein "
        f"(>30 residues, >=300 atoms); got {receptor_residue_count} residues/"
        f"{receptor_atom_count} atoms: {RECEPTOR_RELATIVE_PATH}"
    )
pocket_payload = {
    "center": list(receptor_summary["center"]),
    "size": [24.0, 24.0, 24.0],
}
prod_job_payload = {
    "receptor": {"filename": RECEPTOR_FIXTURE.name, "content": receptor_text},
    "ligand_smiles": IBUPROFEN_RACEMIC_SMILES,
    "prepare_ph": 7.4,
    "protonation_policy": "ph74_heuristic",
    "enumerate_stereoisomers": True,
    "max_stereoisomers": 8,
    "top_k": 4,
    "refine": True,
    "max_conformers": 1,
    "pocket": pocket_payload,
}

unauth_post_status, _h, unauth_post_body = http_json(
    "POST", "/api/v1/docking/jobs", prod_job_payload, bearer_token=None
)
if unauth_post_status != 401:
    fail(f"unauthenticated POST /api/v1/docking/jobs expected 401, got {unauth_post_status}: {unauth_post_body!r}")

unauth_get_status, _h, unauth_get_body = http_json(
    "GET", "/api/v1/docking/jobs", bearer_token=None
)
if unauth_get_status != 401:
    fail(f"unauthenticated GET /api/v1/docking/jobs expected 401, got {unauth_get_status}: {unauth_get_body!r}")

bad_token_status, _h, bad_token_body = http_json(
    "GET", "/api/v1/docking/jobs", bearer_token="definitely-wrong-token"
)
if bad_token_status != 401:
    fail(f"bad Bearer token expected 401, got {bad_token_status}: {bad_token_body!r}")

auth_list_status, _h, _auth_list_body = http_json(
    "GET", "/api/v1/docking/jobs", bearer_token=API_TOKEN
)
if auth_list_status != 200:
    fail(f"authenticated GET /api/v1/docking/jobs expected 200, got {auth_list_status}")

# 3. Verify fail-closed stereoisomer_limit_exceeded returns HTTP 400.
limit_payload = {
    **prod_job_payload,
    "ligand_smiles": EXCESS_STEREO_SMILES,
    "max_stereoisomers": 8,
}
limit_status, _h, limit_body = http_json(
    "POST", "/api/v1/docking/jobs", limit_payload, bearer_token=API_TOKEN
)
if limit_status != 400 or limit_body.get("error_code") != "stereoisomer_limit_exceeded":
    fail(
        f"stereoisomer_limit_exceeded check expected HTTP 400 + error_code='stereoisomer_limit_exceeded', "
        f"got {limit_status}: {limit_body!r}"
    )

# 4. Submit authenticated real docking job: refine=True + real 1CRN protein receptor + racemic ibuprofen + pH 7.4.
submit_status, _h, submitted = http_json(
    "POST", "/api/v1/docking/jobs", prod_job_payload, bearer_token=API_TOKEN
)
if submit_status != 202:
    fail(f"authenticated racemic ibuprofen submit expected 202, got {submit_status}: {submitted!r}")
job_id = str(submitted.get("job_id") or "")
if not job_id:
    fail(f"prod submit response missing job_id: {submitted!r}")
if submitted.get("stereoisomer_count") != 2:
    fail(f"expected stereoisomer_count=2 on submit, got {submitted.get('stereoisomer_count')!r}")

# 5. Poll until terminal succeeded.
deadline = time.monotonic() + 240.0
job: dict | None = None
while time.monotonic() < deadline:
    st, _h, payload = http_json(
        "GET", f"/api/v1/docking/jobs/{job_id}", bearer_token=API_TOKEN
    )
    if st != 200:
        fail(f"poll job {job_id} returned HTTP {st}: {payload!r}")
    job = payload
    if isinstance(job.get("progress"), dict) and job["progress"].get("terminal"):
        break
    time.sleep(0.5)
else:
    fail(f"prod job {job_id} did not reach terminal state within 240s")
assert job is not None
if job.get("status") != "succeeded":
    fail(f"prod job {job_id} ended with status={job.get('status')!r} error={job.get('error')!r}")
if job.get("error") is not None:
    fail(f"prod job {job_id} reported error={job.get('error')!r}")
if job.get("claim_safe") is not False:
    fail("prod job claim_safe must be false")
if job.get("stereoisomer_count") != 2:
    fail(f"prod job stereoisomer_count expected 2, got {job.get('stereoisomer_count')!r}")
stereoisomers = job.get("stereoisomers")
if not isinstance(stereoisomers, dict) or stereoisomers.get("count") != 2:
    fail(f"prod job stereoisomers metadata invalid: {stereoisomers!r}")
if "isomer_summary.csv" not in (job.get("artifacts") or []):
    fail(f"isomer_summary.csv missing from job artifacts: {job.get('artifacts')!r}")
job_summary = job.get("summary")
if not isinstance(job_summary, dict):
    fail(f"prod job missing summary payload: {job!r}")
if job_summary.get("status") != "ok":
    fail(f"prod job summary status must be ok: {job_summary.get('status')!r}")
job_counts = job_summary.get("counts")
if not isinstance(job_counts, dict) or job_counts.get("receptor_atoms") != receptor_atom_count:
    fail(
        "prod job receptor atom count mismatch: "
        f"job={job_counts.get('receptor_atoms') if isinstance(job_counts, dict) else None!r} "
        f"fixture={receptor_atom_count}"
    )
if job_summary.get("pocket", {}).get("source") != "explicit":
    fail(f"prod job pocket source must be explicit: {job_summary.get('pocket')!r}")

# 6. Download and validate unified top_poses.sdf (R & S both present with tags) and isomer_summary.csv.
sdf_status, sdf_headers, sdf_bytes = http_request(
    "GET", f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.sdf", bearer_token=API_TOKEN
)
if sdf_status != 200:
    fail(f"download top_poses.sdf expected 200, got {sdf_status}")
sdf_text = sdf_bytes.decode("utf-8")
records = parse_sdf_records(sdf_text)
if len(records) < 2:
    fail(f"expected at least 2 poses in unified top_poses.sdf, got {len(records)}")
seen_indices: set[str] = set()
seen_smiles: set[str] = set()
for idx, props in enumerate(records, start=1):
    for required_tag in (
        "BETELGEUZE_RANK",
        "BETELGEUZE_ISOMER_INDEX",
        "BETELGEUZE_ISOMER_SMILES",
        "BETELGEUZE_CLAIM_SAFE",
    ):
        if required_tag not in props or not props[required_tag]:
            fail(f"top_poses.sdf record {idx} missing tag {required_tag}: {props!r}")
    if props["BETELGEUZE_CLAIM_SAFE"] != "false":
        fail(f"top_poses.sdf record {idx} BETELGEUZE_CLAIM_SAFE must be false")
    seen_indices.add(props["BETELGEUZE_ISOMER_INDEX"])
    seen_smiles.add(props["BETELGEUZE_ISOMER_SMILES"])
if seen_indices != {"0", "1"}:
    fail(f"top_poses.sdf expected both isomer indices {{'0', '1'}}, got {seen_indices!r}")
if len(seen_smiles) != 2 or not (
    any("[C@H]" in s for s in seen_smiles) and any("[C@@H]" in s for s in seen_smiles)
):
    fail(f"top_poses.sdf must contain both R and S ibuprofen isomers, got {seen_smiles!r}")
if not all("[O-]" in s for s in seen_smiles):
    fail(f"top_poses.sdf isomers must be deprotonated carboxylate at pH 7.4, got {seen_smiles!r}")

csv_status, csv_headers, csv_bytes = http_request(
    "GET", f"/api/v1/docking/jobs/{job_id}/artifacts/isomer_summary.csv", bearer_token=API_TOKEN
)
if csv_status != 200:
    fail(f"download isomer_summary.csv expected 200, got {csv_status}")
if "text/csv" not in csv_headers.get("content-type", ""):
    fail(f"isomer_summary.csv unexpected content-type: {csv_headers.get('content-type')!r}")
csv_rows = list(csv.DictReader(io.StringIO(csv_bytes.decode("utf-8"))))
if len(csv_rows) != 2:
    fail(f"isomer_summary.csv expected 2 rows, got {len(csv_rows)}: {csv_rows!r}")
csv_indices = [row["isomer_index"] for row in csv_rows]
csv_smiles = [row["isomer_smiles"] for row in csv_rows]
if csv_indices != ["0", "1"]:
    fail(f"isomer_summary.csv expected isomer_index ['0', '1'], got {csv_indices!r}")
if set(csv_smiles) != seen_smiles:
    fail(f"isomer_summary.csv smiles {csv_smiles!r} != SDF smiles {sorted(seen_smiles)!r}")
for row in csv_rows:
    if row["status"] != "ok":
        fail(f"isomer_summary.csv row failed: {row!r}")
    if row["formal_charge"] != "-1":
        fail(f"isomer_summary.csv expected formal_charge -1 at pH 7.4: {row!r}")
    if row["claim_safe"] != "false":
        fail(f"isomer_summary.csv claim_safe must be false: {row!r}")
    if not math.isfinite(float(row["best_score"])):
        fail(f"isomer_summary.csv non-finite best_score: {row!r}")

# 7. Additional production scenario: real mmCIF receptor with _struct_conn
#    disulfides + deterministic RCSB cleaning (AUTH=1, Bearer token).
mmcif_scenario = run_clean_receptor_scenario(
    scenario_name="mmcif_clean",
    fixture_path=MMCIF_FIXTURE,
    relative_path=MMCIF_RELATIVE_PATH,
    connectivity_records=3,
)

# 8. Additional production scenario: real PDB receptor with SSBOND/CONECT
#    connectivity records + deterministic RCSB cleaning (AUTH=1, Bearer token).
ssbond_scenario = run_clean_receptor_scenario(
    scenario_name="ssbond_clean",
    fixture_path=SSBOND_FIXTURE,
    relative_path=SSBOND_RELATIVE_PATH,
    connectivity_records=3,
)

# 9. CPU container must fail closed (HTTP 400, no CPU fallback) for hip_ils.
hip_ils_payload = {**prod_job_payload, "search_backend": "hip_ils"}
hip_ils_status, _hip_headers, hip_ils_body = http_json(
    "POST",
    "/api/v1/docking/jobs",
    hip_ils_payload,
    bearer_token=API_TOKEN,
)
hip_ils_body_text = json.dumps(hip_ils_body, sort_keys=True).lower()
if (
    hip_ils_status != 400
    or "hip_ils" not in hip_ils_body_text
    or "no cpu fallback" not in hip_ils_body_text
    or not (hip_ils_body.get("error_code") == "hip_ils_unavailable"
            or "fail-closed" in hip_ils_body_text)
):
    fail(
        "search_backend='hip_ils' in CPU container expected HTTP 400 "
        "fail-closed hip_ils_unavailable with no CPU fallback, got "
        f"{hip_ils_status}: {hip_ils_body!r}"
    )

# Merge production scenario evidence into EVIDENCE_OUT atomically.
existing = json.loads(EVIDENCE_OUT.read_text(encoding="utf-8"))
existing["mmcif_clean_scenario"] = mmcif_scenario
existing["ssbond_clean_scenario"] = ssbond_scenario
existing["production_scenario"] = {
    "auth_required": True,
    "container_name": CONTAINER_NAME,
    "host_port": HOST_PORT,
    "unauth_401": unauth_post_status,
    "unauth_post_status": unauth_post_status,
    "unauth_get_status": unauth_get_status,
    "unauth_get_401": unauth_get_status,
    "bad_token_status": bad_token_status,
    "bad_token_401": bad_token_status,
    "auth_list_status": auth_list_status,
    "bearer_auth_status": auth_list_status,
    "limit_exceeded_status": limit_status,
    "limit_exceeded_error_code": limit_body.get("error_code"),
    "submit_http_status": submit_status,
    "job_id": job_id,
    "job_status": job.get("status"),
    "receptor_fixture": RECEPTOR_RELATIVE_PATH,
    "receptor_filename": RECEPTOR_FIXTURE.name,
    "receptor_format": receptor_summary["format"],
    "receptor_residue_count": receptor_residue_count,
    "receptor_atom_count": receptor_atom_count,
    "receptor_residue_type_count": int(receptor_summary["residue_name_count"]),
    "receptor_chain_ids": list(receptor_summary["chain_ids"]),
    "pocket": pocket_payload,
    "ligand_smiles": IBUPROFEN_RACEMIC_SMILES,
    "refine": True,
    "prepare_ph": 7.4,
    "enumerate_stereoisomers": True,
    "stereoisomer_count": 2,
    "r_s_isomer_count": len(seen_smiles),
    "isomer_indices": sorted(seen_indices),
    "isomer_smiles": sorted(seen_smiles),
    "top_poses_sdf_pose_count": len(records),
    "top_poses_sdf_bytes": len(sdf_bytes),
    "top_poses_sdf_sha256": hashlib.sha256(sdf_bytes).hexdigest(),
    "isomer_summary_csv_rows": len(csv_rows),
    "isomer_summary_csv_bytes": len(csv_bytes),
    "isomer_summary_csv_sha256": hashlib.sha256(csv_bytes).hexdigest(),
    "pip_check_ok": True,
    "zero_torch_ok": True,
    "hip_ils_fail_closed_status": hip_ils_status,
    "hip_ils_fail_closed_error_code": hip_ils_body.get("error_code"),
    "hip_ils_fail_closed_detail": hip_ils_body.get("detail"),
    "claim_safe": False,
}
existing["checks"].update(
    {
        "prod_auth_401_rejected": True,
        "prod_auth_bearer_accepted": True,
        "prod_unauth_post_401": True,
        "prod_unauth_get_401": True,
        "prod_bad_token_401": True,
        "prod_bearer_auth_200": True,
        "prod_real_multi_residue_receptor": True,
        "prod_receptor_metadata_matches_job": True,
        "prod_stereoisomer_limit_exceeded_400": True,
        "prod_refine_true_succeeded": True,
        "prod_racemic_ibuprofen_2_isomers": True,
        "prod_top_poses_sdf_both_r_and_s": True,
        "prod_isomer_summary_csv_valid": True,
        "prod_hip_ils_fail_closed_400": True,
        "prod_mmcif_clean_job_succeeded": True,
        "prod_mmcif_receptor_metadata_verified": True,
        "prod_mmcif_top_poses_sdf_downloaded": True,
        "prod_ssbond_clean_job_succeeded": True,
        "prod_ssbond_receptor_metadata_verified": True,
        "prod_ssbond_top_poses_sdf_downloaded": True,
        "pip_check_zero_conflicts": True,
        "zero_torch_installed": True,
    }
)
tmp_path = EVIDENCE_OUT.with_name(EVIDENCE_OUT.name + ".tmp")
tmp_path.write_text(
    json.dumps(existing, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n",
    encoding="utf-8",
)
tmp_path.replace(EVIDENCE_OUT)
print(
    "[step9-prod] production scenario passed: "
    + json.dumps(
        {
            "job_id": job_id,
            "unauth_401": unauth_post_status,
            "receptor_fixture": RECEPTOR_RELATIVE_PATH,
            "receptor_residues": receptor_residue_count,
            "receptor_atoms": receptor_atom_count,
            "mmcif_job_id": mmcif_scenario["job_id"],
            "mmcif_receptor_residues": mmcif_scenario["receptor_residue_count"],
            "mmcif_receptor_atoms": mmcif_scenario["receptor_atom_count"],
            "ssbond_job_id": ssbond_scenario["job_id"],
            "ssbond_receptor_residues": ssbond_scenario["receptor_residue_count"],
            "ssbond_receptor_atoms": ssbond_scenario["receptor_atom_count"],
            "hip_ils_400": hip_ils_status,
            "limit_400": limit_body.get("error_code"),
            "isomers": sorted(seen_smiles),
            "sdf_poses": len(records),
            "csv_rows": len(csv_rows),
            "claim_safe": False,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
)
PY

echo "[step8-p1] E2E passed; evidence: ${EVIDENCE_OUT}"
