#!/usr/bin/env bash
# Step 10 Wave 10C Phase A W2: separated supply-chain audit (local env vs Docker image).
# Produces 5 explicitly separated artifacts plus SUMMARY.json/SUMMARY.md outside the repo.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: scripts/audit_supply_chain.sh [OPTIONS]

Options:
  --out-dir DIR     Output directory (default: /tmp/step10_wave10C/supply_chain_audit)
  --root DIR        Repository root (default: parent of this script)
  --image IMAGE     Optional local Docker image tag/id to audit; never pulls images
  --wheel PATH      Optional local wheel file for provenance SHA-256
  -h, --help        Show this help

Artifacts (each contains explicit local_source_env and docker_image sections):
  01_sbom.json
  02_license_report.json
  03_vulnerability_scan.json
  04_secrets_scan.json
  05_build_provenance.json
  SUMMARY.json / SUMMARY.md

The audit is bounded and offline: it does not install scanners, pull images, or
modify the repository. Unavailable tools/offline databases are reported as
NOT_RUN with exact reasons, never as pass claims.
EOF
}

OUT_DIR="/tmp/step10_wave10C/supply_chain_audit"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
IMAGE=""
WHEEL=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out-dir)
      [[ $# -ge 2 ]] || { echo "error: --out-dir requires a value" >&2; exit 2; }
      OUT_DIR="$2"; shift 2 ;;
    --out-dir=*)
      OUT_DIR="${1#*=}"; shift ;;
    --root)
      [[ $# -ge 2 ]] || { echo "error: --root requires a value" >&2; exit 2; }
      ROOT="$2"; shift 2 ;;
    --root=*)
      ROOT="${1#*=}"; shift ;;
    --image)
      [[ $# -ge 2 ]] || { echo "error: --image requires a value" >&2; exit 2; }
      IMAGE="$2"; shift 2 ;;
    --image=*)
      IMAGE="${1#*=}"; shift ;;
    --wheel)
      [[ $# -ge 2 ]] || { echo "error: --wheel requires a value" >&2; exit 2; }
      WHEEL="$2"; shift 2 ;;
    --wheel=*)
      WHEEL="${1#*=}"; shift ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      echo "error: unknown argument: $1" >&2
      usage >&2
      exit 2 ;;
  esac
done

ROOT="$(cd "${ROOT}" && pwd)"
mkdir -p "${OUT_DIR}"

python3 - "${OUT_DIR}" "${ROOT}" "${IMAGE}" "${WHEEL}" <<'PY'
from __future__ import annotations

import csv
import datetime
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

out_dir = Path(sys.argv[1]).resolve()
root = Path(sys.argv[2]).resolve()
image = sys.argv[3].strip()
wheel_arg = sys.argv[4].strip()

SCHEMA = "betelgeuze.step10_wave10C_supply_chain_audit/1.0.0"
now = datetime.datetime.now(datetime.timezone.utc).isoformat()
claim_flags = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}


def write_json(name: str, payload: dict) -> None:
    path = out_dir / name
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, path)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_cmd(args: list[str], *, cwd: Path | None = None, timeout: float = 45.0) -> dict:
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return {
            "command": args,
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr[-4000:],
        }
    except subprocess.TimeoutExpired:
        return {"command": args, "returncode": None, "stdout": "", "stderr": "timeout"}
    except FileNotFoundError as exc:
        return {"command": args, "returncode": None, "stdout": "", "stderr": str(exc)}


# Local distribution metadata (SBOM + license source).
local_distributions: list[dict] = []
seen_local: set[tuple[str, str]] = set()
for dist in importlib.metadata.distributions():
    meta = dist.metadata
    name = str(meta.get("Name") or "").strip()
    version = str(dist.version or "").strip()
    if not name:
        continue
    key = (name.lower(), version)
    if key in seen_local:
        continue
    seen_local.add(key)
    license_text = str(meta.get("License") or "").strip()
    if len(license_text) > 240:
        license_text = license_text[:240] + "..."
    classifiers = [
        str(item)
        for item in (meta.get_all("Classifier") or [])
        if str(item).startswith("License ::")
    ]
    local_distributions.append(
        {
            "name": name,
            "version": version,
            "license": license_text,
            "license_classifiers": classifiers,
            "requires_python": str(meta.get("Requires-Python") or ""),
        }
    )
local_distributions.sort(key=lambda item: (item["name"].lower(), item["version"]))

git_head = run_cmd(["git", "rev-parse", "HEAD"], cwd=root)
git_branch = run_cmd(["git", "branch", "--show-current"], cwd=root)
git_status = run_cmd(["git", "status", "--porcelain"], cwd=root)
git_head_sha = git_head["stdout"].strip() if git_head["returncode"] == 0 else None
git_branch_name = git_branch["stdout"].strip() if git_branch["returncode"] == 0 else None
git_dirty = bool(git_status["stdout"].strip()) if git_status["returncode"] == 0 else None
requirements_files: list[dict] = []
for req in sorted(root.glob("requirements*.txt")):
    requirements_files.append(
        {
            "path": req.name,
            "sha256": sha256_file(req),
            "bytes": req.stat().st_size,
        }
    )

# Docker image metadata (never pull; only inspect/run already-local images).
docker_available = shutil.which("docker") is not None
image_inspect: dict | None = None
docker_status = "NOT_RUN"
docker_reason = ""
docker_dists: list[dict] = []
docker_license_error: str | None = None
if not image:
    docker_reason = "no --image supplied; Docker image target NOT_RUN"
elif not docker_available:
    docker_reason = "docker CLI unavailable; Docker image target NOT_RUN"
else:
    inspect = run_cmd(["docker", "image", "inspect", image], timeout=20.0)
    if inspect["returncode"] != 0:
        docker_reason = (
            "image not present locally or inspect failed; no pull attempted: "
            + str(inspect["stderr"]).strip()[:300]
        )
    else:
        try:
            parsed = json.loads(inspect["stdout"])
            image_inspect = parsed[0] if parsed else None
        except (TypeError, ValueError) as exc:
            docker_reason = f"docker image inspect JSON unreadable: {exc}"
        if image_inspect is not None:
            docker_status = "OBSERVED"
            container_probe = r"""
import importlib.metadata, json
rows = []
seen = set()
for dist in importlib.metadata.distributions():
    meta = dist.metadata
    name = str(meta.get("Name") or "").strip()
    version = str(dist.version or "").strip()
    if not name:
        continue
    key = (name.lower(), version)
    if key in seen:
        continue
    seen.add(key)
    lic = str(meta.get("License") or "").strip()
    if len(lic) > 240:
        lic = lic[:240] + "..."
    classifiers = [str(c) for c in (meta.get_all("Classifier") or []) if str(c).startswith("License ::")]
    rows.append({"name": name, "version": version, "license": lic,
                 "license_classifiers": classifiers,
                 "requires_python": str(meta.get("Requires-Python") or "")})
rows.sort(key=lambda x: (x["name"].lower(), x["version"]))
print(json.dumps(rows))
"""
            probe = run_cmd(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--network",
                    "none",
                    "--entrypoint",
                    "python",
                    image,
                    "-c",
                    container_probe,
                ],
                timeout=30.0,
            )
            if probe["returncode"] == 0:
                try:
                    loaded = json.loads(probe["stdout"])
                    if isinstance(loaded, list):
                        docker_dists = loaded
                except (TypeError, ValueError) as exc:
                    docker_license_error = f"container SBOM JSON unreadable: {exc}"
            else:
                docker_license_error = (
                    "container SBOM probe failed: "
                    + str(probe["stderr"]).strip()[:300]
                )

# 01 SBOM
sbom = {
    "schema": SCHEMA + "/sbom",
    "generated_at_utc": now,
    **claim_flags,
    "artifacts": {
        "local_source_env": {
            "status": "OBSERVED",
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "executable": sys.executable,
            "git_head": git_head_sha,
            "git_branch": git_branch_name,
            "git_dirty": git_dirty,
            "requirements_files": requirements_files,
            "distribution_count": len(local_distributions),
            "distributions": local_distributions,
            "scope_note": "Local host source environment (PYTHONPATH/repo checkout); not the container image.",
        },
        "docker_image": {
            "status": docker_status,
            "reason": docker_reason or docker_license_error or "",
            "image": image or None,
            "image_id": image_inspect.get("Id") if image_inspect else None,
            "created": image_inspect.get("Created") if image_inspect else None,
            "architecture": image_inspect.get("Architecture") if image_inspect else None,
            "os": image_inspect.get("Os") if image_inspect else None,
            "distribution_count": len(docker_dists),
            "distributions": docker_dists,
            "scope_note": "Already-local Docker image filesystem runtime environment; no image pull performed.",
        },
    },
}
write_json("01_sbom.json", sbom)

# 02 license report
def license_summary(rows: list[dict]) -> dict:
    unknown: list[dict] = []
    declared: list[dict] = []
    for row in rows:
        license_text = str(row.get("license") or "").strip()
        classifiers = list(row.get("license_classifiers") or [])
        if not license_text and not classifiers:
            unknown.append({"name": row["name"], "version": row["version"]})
        else:
            declared.append(
                {
                    "name": row["name"],
                    "version": row["version"],
                    "license": license_text,
                    "license_classifiers": classifiers,
                }
            )
    repo_license = None
    for candidate in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"):
        path = root / candidate
        if path.is_file():
            repo_license = {
                "path": candidate,
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }
            break
    return {
        "distribution_count": len(rows),
        "declared_count": len(declared),
        "unknown_count": len(unknown),
        "unknown_licenses": unknown[:100],
        "declared": declared,
        "repository_license_file": repo_license,
        "note": "Metadata-declared licenses/classifiers only; not legal advice; no dependency license compatibility audit performed.",
    }


license_report = {
    "schema": SCHEMA + "/licenses",
    "generated_at_utc": now,
    **claim_flags,
    "artifacts": {
        "local_source_env": {
            "status": "OBSERVED",
            **license_summary(local_distributions),
        },
        "docker_image": {
            "status": docker_status,
            "reason": docker_reason or docker_license_error or "",
            **(
                license_summary(docker_dists)
                if docker_status == "OBSERVED" and docker_dists
                else {
                    "distribution_count": 0,
                    "declared_count": 0,
                    "unknown_count": 0,
                    "unknown_licenses": [],
                    "declared": [],
                    "repository_license_file": None,
                }
            ),
        },
    },
}
write_json("02_license_report.json", license_report)

# 03 vulnerability scan
scanner_names = ["pip-audit", "safety", "trivy", "grype", "osv-scanner"]
local_scanners = {
    name: shutil.which(name) for name in scanner_names if shutil.which(name)
}
local_vuln_attempt: dict | None = None
local_vuln_status = "NOT_RUN"
local_vuln_reason = (
    "no supported vulnerability scanner installed (pip-audit/safety/trivy/grype/osv-scanner); "
    "network/database-dependent scan not attempted in bounded offline Phase A audit"
)
if "pip-audit" in local_scanners:
    attempted = run_cmd(
        [local_scanners["pip-audit"], "--format", "json"], cwd=root, timeout=60.0
    )
    local_vuln_attempt = {
        "scanner": "pip-audit",
        "command": attempted["command"],
        "returncode": attempted["returncode"],
        "stderr": attempted["stderr"][-1000:],
    }
    if attempted["returncode"] in (0, 1):
        local_vuln_status = "OBSERVED"
        local_vuln_reason = "pip-audit executed; see attempt metadata"
    else:
        local_vuln_reason = (
            "pip-audit attempted but failed (likely offline/no database); not a pass claim"
        )
vuln_scan = {
    "schema": SCHEMA + "/vulnerabilities",
    "generated_at_utc": now,
    **claim_flags,
    "artifacts": {
        "local_source_env": {
            "status": local_vuln_status,
            "reason": local_vuln_reason,
            "detected_scanners": local_scanners,
            "attempt": local_vuln_attempt,
            "finding_claim": "NOT_RUN" if local_vuln_status == "NOT_RUN" else "see attempt",
        },
        "docker_image": {
            "status": "NOT_RUN",
            "reason": (
                "no local vulnerability scanner installed (pip-audit/safety/trivy/grype/osv-scanner) "
                "and bounded Phase A audit does not update databases or scan image layers online"
                if not local_scanners
                else "bounded Phase A audit did not run a container layer/database vulnerability scan; "
                "use an approved scanner with a current offline/online database in Phase B"
            ),
            "image": image or None,
            "finding_claim": "NOT_RUN",
        },
    },
}
write_json("03_vulnerability_scan.json", vuln_scan)

# 04 secrets scan
secret_patterns = {
    "private_key_block": re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
    ),
    "aws_access_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "github_classic_pat": re.compile(r"ghp_[A-Za-z0-9]{36}"),
    "github_fine_grained_pat": re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    "slack_token": re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
}


def redact(value: str) -> str:
    return value[:6] + "***" if len(value) > 6 else "***"


def scan_local_secrets() -> dict:
    listed = run_cmd(["git", "ls-files", "-z"], cwd=root, timeout=30.0)
    files = [
        item
        for item in listed["stdout"].split("\0")
        if item
    ] if listed["returncode"] == 0 else []
    findings: list[dict] = []
    scanned = 0
    skipped_binary = 0
    skipped_large = 0
    for relative in files:
        path = root / relative
        if not path.is_file() or path.is_symlink():
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size > 2 * 1024 * 1024:
            skipped_large += 1
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:4096]:
            skipped_binary += 1
            continue
        scanned += 1
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("utf-8", errors="ignore")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for rule, pattern in secret_patterns.items():
                match = pattern.search(line)
                if match:
                    findings.append(
                        {
                            "file": relative,
                            "line": line_no,
                            "rule": rule,
                            "redacted": redact(match.group(0)),
                        }
                    )
                    if len(findings) >= 50:
                        break
            if len(findings) >= 50:
                break
        if len(findings) >= 50:
            break
    return {
        "status": "findings_found" if findings else "no_high_confidence_findings",
        "scanned_tracked_text_files": scanned,
        "skipped_binary_files": skipped_binary,
        "skipped_large_files": skipped_large,
        "finding_count": len(findings),
        "findings": findings,
        "patterns": sorted(secret_patterns),
        "scope_note": (
            "Bounded high-confidence regex scan over tracked local text files; not an entropy/context secret scanner."
        ),
    }


def scan_docker_config_secrets() -> dict:
    if not image_inspect:
        return {
            "status": "NOT_RUN",
            "reason": docker_reason or "image not inspected",
            "findings": [],
        }
    config = image_inspect.get("Config") or {}
    values: list[tuple[str, str]] = []
    for item in config.get("Env") or []:
        values.append(("Config.Env", str(item)))
    for key in ("Cmd", "Entrypoint"):
        raw = config.get(key)
        if isinstance(raw, list):
            values.append((f"Config.{key}", " ".join(str(x) for x in raw)))
    labels = config.get("Labels") or {}
    for key, value in labels.items():
        values.append((f"Config.Labels.{key}", str(value)))
    for item in image_inspect.get("History") or []:
        if isinstance(item, dict) and item.get("created_by"):
            values.append(("History.created_by", str(item["created_by"])))
    findings = []
    for source, text in values:
        for rule, pattern in secret_patterns.items():
            match = pattern.search(text)
            if match:
                findings.append(
                    {
                        "source": source,
                        "rule": rule,
                        "redacted": redact(match.group(0)),
                    }
                )
    return {
        "status": "findings_found" if findings else "no_high_confidence_findings",
        "checked_metadata_fields": len(values),
        "finding_count": len(findings),
        "findings": findings,
        "scope_note": (
            "Bounded scan of Docker image config metadata/history strings only; "
            "image filesystem layers are not scanned by this local tool."
        ),
    }


secrets_scan = {
    "schema": SCHEMA + "/secrets",
    "generated_at_utc": now,
    **claim_flags,
    "artifacts": {
        "local_source_env": scan_local_secrets(),
        "docker_image": scan_docker_config_secrets(),
    },
}
write_json("04_secrets_scan.json", secrets_scan)

# 05 build provenance
wheel_info: dict = {
    "status": "NOT_RUN",
    "reason": "no --wheel supplied",
    "path": wheel_arg or None,
    "sha256": None,
}
if wheel_arg:
    wheel_path = Path(wheel_arg)
    if not wheel_path.is_absolute():
        wheel_path = root / wheel_path
    if wheel_path.is_file():
        wheel_info = {
            "status": "OBSERVED",
            "path": str(wheel_path),
            "sha256": sha256_file(wheel_path),
            "bytes": wheel_path.stat().st_size,
        }
    else:
        wheel_info = {
            "status": "NOT_RUN",
            "reason": "wheel path not found",
            "path": str(wheel_arg),
            "sha256": None,
        }


def docker_provenance() -> dict:
    if not image_inspect:
        return {
            "status": "NOT_RUN",
            "reason": docker_reason or "image not inspected",
            "image": image or None,
        }
    repo_digests = [
        str(item)
        for item in (image_inspect.get("RepoDigests") or [])
    ]
    labels = (image_inspect.get("Config") or {}).get("Labels") or {}
    return {
        "status": "OBSERVED",
        "image": image,
        "image_id": image_inspect.get("Id"),
        "repo_digests": repo_digests,
        "digest_note": (
            "repo_digests empty for locally built tag; image_id is the local content-addressed ID"
            if not repo_digests
            else "registry repo digest present"
        ),
        "config_digest": image_inspect.get("Id"),
        "created": image_inspect.get("Created"),
        "size_bytes": image_inspect.get("Size"),
        "architecture": image_inspect.get("Architecture"),
        "os": image_inspect.get("Os"),
        "labels": labels,
    }


provenance = {
    "schema": SCHEMA + "/provenance",
    "generated_at_utc": now,
    **claim_flags,
    "artifacts": {
        "local_source_env": {
            "status": "OBSERVED",
            "git_commit": git_head_sha,
            "git_branch": git_branch_name,
            "git_dirty": git_dirty,
            "git_status_porcelain": git_status["stdout"].splitlines()[:50]
            if git_status["returncode"] == 0
            else [],
            "python_version": platform.python_version(),
            "python_implementation": platform.python_implementation(),
            "platform": platform.platform(),
            "wheel": wheel_info,
            "requirements_files": requirements_files,
            "scope_note": "Local source checkout environment; not the Docker image.",
        },
        "docker_image": docker_provenance(),
    },
}
write_json("05_build_provenance.json", provenance)

# Summary
artifact_names = [
    "01_sbom.json",
    "02_license_report.json",
    "03_vulnerability_scan.json",
    "04_secrets_scan.json",
    "05_build_provenance.json",
]
summary = {
    "schema": SCHEMA + "/summary",
    "generated_at_utc": now,
    **claim_flags,
    "targets": {
        "local_source_env": {
            "git_commit": git_head_sha,
            "git_dirty": git_dirty,
            "sbom_distributions": len(local_distributions),
            "secrets_status": secrets_scan["artifacts"]["local_source_env"]["status"],
            "vulnerability_status": local_vuln_status,
            "license_unknown_count": license_report["artifacts"]["local_source_env"]["unknown_count"],
        },
        "docker_image": {
            "image": image or None,
            "status": docker_status,
            "reason": docker_reason,
            "image_id": image_inspect.get("Id") if image_inspect else None,
            "sbom_distributions": len(docker_dists),
            "secrets_status": secrets_scan["artifacts"]["docker_image"]["status"],
            "vulnerability_status": vuln_scan["artifacts"]["docker_image"]["status"],
        },
    },
    "artifacts": [
        {"file": name, "sha256": sha256_file(out_dir / name)}
        for name in artifact_names
    ],
    "known_limitations": [
        "Vulnerability scanning is NOT_RUN unless a supported scanner is installed; no network/database update or image-layer scan is performed in this bounded Phase A tool.",
        "SBOM is reconstructed from installed Python distribution metadata (local env and local image runtime), not from container filesystem layer inventories.",
        "License report is metadata-declared only and is not a legal compatibility review.",
        "Secrets scan covers tracked local text files and Docker config metadata with bounded high-confidence patterns; it is not an entropy/full-filesystem secret scanner.",
        "Docker image target is inspected only when a local image is supplied; no image pull occurs and image filesystem layers are not scanned.",
        "Local source environment and Docker image are reported in separate sections in every artifact; do not conflate them.",
    ],
}
write_json("SUMMARY.json", summary)
md_lines = [
    "# Supply-chain audit summary",
    "",
    f"- Generated: `{now}`",
    f"- Schema: `{SCHEMA}`",
    "- All claim flags: false",
    f"- Local source git commit: `{git_head_sha}` (dirty={git_dirty})",
    f"- Docker image: `{image or 'NOT_RUN (no --image supplied)'}` status={docker_status}",
    "",
    "## Artifacts",
    "",
]
for item in summary["artifacts"]:
    md_lines.append(f"- `{item['file']}` sha256 `{item['sha256']}`")
md_lines += ["", "## Target status", ""]
md_lines.append(
    f"- Local SBOM distributions: {len(local_distributions)}; license unknown: "
    f"{license_report['artifacts']['local_source_env']['unknown_count']}; "
    f"secrets: {secrets_scan['artifacts']['local_source_env']['status']}; "
    f"vulnerability: {local_vuln_status}"
)
md_lines.append(
    f"- Docker image SBOM distributions: {len(docker_dists)}; "
    f"secrets: {secrets_scan['artifacts']['docker_image']['status']}; "
    f"vulnerability: {vuln_scan['artifacts']['docker_image']['status']}"
)
md_lines += ["", "## Known limitations", ""]
md_lines.extend(f"- {line}" for line in summary["known_limitations"])
(out_dir / "SUMMARY.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
print(json.dumps({"out_dir": str(out_dir), "summary": str(out_dir / "SUMMARY.json")}))
PY
