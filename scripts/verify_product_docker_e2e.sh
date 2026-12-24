#!/usr/bin/env bash
# Step8-P1 product Docker E2E verifier (Zero-Torch CPU-Slim image).
# Default: clean --no-cache build of Dockerfile.product, then live health +
# real SMILES -> pH-aware preparation -> docking API job + artifact validation.
# Host requirements: docker and python3 (stdlib only; no external JSON tool).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

PRODUCT_IMAGE="${PRODUCT_IMAGE:-micf-api:v0.8.1-beta}"
EXPECTED_RELEASE_LABEL="${BETELGEUZE_EXPECTED_RELEASE_LABEL:-v0.8.1-beta}"
EVIDENCE_OUT="${PRODUCT_DOCKER_E2E_EVIDENCE:-/tmp/step8_p1_docker_e2e_evidence.json}"
NO_BUILD="${PRODUCT_DOCKER_E2E_NO_BUILD:-0}"
CLEANUP_IMAGE="${PRODUCT_DOCKER_E2E_CLEANUP_IMAGE:-0}"
KEEP_CONTAINER="${PRODUCT_DOCKER_E2E_KEEP_CONTAINER:-0}"
HOST_PORT="${HOST_PORT:-}"
CONTAINER_NAME=""
DID_BUILD=0

usage() {
  cat <<'USAGE'
Usage: scripts/verify_product_docker_e2e.sh [options]

Options:
  --no-build                       Reuse PRODUCT_IMAGE instead of a clean build.
  --image TAG                      Image tag (default: micf-api:v0.8.1-beta).
  --expected-release-label LABEL   Expected /api/v1/health release_label.
  --evidence-out PATH              Evidence JSON output path
                                   (default: /tmp/step8_p1_docker_e2e_evidence.json).
  --host-port PORT                 Host port mapped to container port 8000
                                   (default: choose a free localhost port).
  --cleanup-image                  Remove a freshly built image on exit.
  --keep-container                 Keep the container on exit for debugging.
  -h, --help                       Show this help.

Environment:
  PRODUCT_IMAGE, BETELGEUZE_EXPECTED_RELEASE_LABEL,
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
  if [[ "${CLEANUP_IMAGE}" == "1" && "${DID_BUILD}" == "1" && -n "${PRODUCT_IMAGE:-}" ]]; then
    docker image rm -f "$PRODUCT_IMAGE" >/dev/null 2>&1 || true
  fi
  exit "$status"
}
trap cleanup EXIT

if [[ "$NO_BUILD" != "1" ]]; then
  echo "[step8-p1] clean build: docker build --no-cache -f Dockerfile.product -t ${PRODUCT_IMAGE} ."
  (cd "$REPO_ROOT" && docker build --no-cache -f Dockerfile.product -t "${PRODUCT_IMAGE:-micf-api:v0.8.1-beta}" .)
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

echo "[step8-p1] E2E passed; evidence: ${EVIDENCE_OUT}"
