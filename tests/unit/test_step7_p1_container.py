"""Step 6 hotfix v0.11.0-beta: CPU-Slim runtime dependency and dock smoke contract."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _requirement_lines(relative: str) -> list[str]:
    return [
        line.strip()
        for line in _read(relative).splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def _runtime_stage() -> str:
    text = _read("Dockerfile.product")
    assert "FROM python:3.10-slim-bookworm AS runtime" in text
    return text.split("FROM python:3.10-slim-bookworm AS runtime", 1)[1]


def test_requirements_api_pins_real_httpx_and_removes_httpx2_typo() -> None:
    lines = _requirement_lines("requirements-api.txt")
    assert "httpx==0.28.1" in lines
    assert not any(line.startswith("httpx2") for line in lines)
    assert not any(line.startswith("httpx ") for line in lines)
    assert any(re.fullmatch(r"fastapi(?:[=<>!~].*)?", line) for line in lines)
    assert "uvicorn[standard]" in lines
    assert "pydantic-settings" in lines
    assert "prometheus-client" in lines
    assert "pytest" in lines


def test_requirements_package_pins_rdkit_runtime_without_torch() -> None:
    lines = _requirement_lines("requirements-package.txt")
    assert "rdkit==2022.9.5" in lines
    assert not any(line.startswith(("torch", "rdkit-pypi")) for line in lines)
    assert "torch==2.6.0" not in lines
    text = _read("requirements-package.txt")
    assert "CPU-Slim / Zero-PyTorch" in text
    assert "requirements-torch.txt" in text
    # Optional ROCm/training profiles remain explicit and separate.
    assert any(
        "torch==2.6.0" in line
        for line in _requirement_lines("requirements-torch.txt")
    )


def test_dockerfile_smoke_runs_real_flagship_dock_and_validates_sdf_zero_torch() -> None:
    runtime = _runtime_stage()
    assert "betelgeuze dock --receptor /tmp/smoke/receptor.pdb" in runtime
    assert "--ligand /tmp/smoke/ligand.sdf" in runtime
    assert "--out-dir /tmp/smoke/out" in runtime
    assert "/tmp/smoke/out-py" in runtime
    assert "from betelgeuze_app.cli import _run_dock" in runtime
    assert "base64.b64decode" in runtime
    assert "pathlib.Path('/tmp/smoke/receptor.pdb')" in runtime
    assert "pathlib.Path('/tmp/smoke/ligand.sdf')" in runtime
    assert "d['status'] == 'ok'" in runtime
    assert "d['claim_safe'] is False" in runtime
    assert "d['outputs']['top_poses_sdf'] == 'top_poses.sdf'" in runtime
    assert "top_poses.sdf" in runtime
    assert "V2000" in runtime
    assert "M  END" in runtime
    assert "chr(36)*4" in runtime
    assert "assert 'torch' not in sys.modules" in runtime
    assert "rm -rf /tmp/smoke" in runtime
    # No Torch runtime installation or forbidden legacy directories in context.
    assert "requirements-torch.txt" not in runtime
    assert "torch==" not in runtime
    assert "COPY tests" not in runtime
    assert "COPY config ./config" in runtime
    assert "test ! -e /app/benchmarks" in runtime
    assert "test ! -e /app/tools" in runtime
    assert "PRODUCT_API_AUTH_REQUIRED=0" in runtime
    assert "PRODUCT_API_METRICS_ENABLED=1" in runtime


def test_dockerfile_requirements_install_includes_rdkit_pin_via_package_file() -> None:
    runtime = _runtime_stage()
    assert "-r requirements-package.txt" in runtime
    assert "-r requirements-base.txt" in runtime
    assert "-r requirements-api.txt" in runtime
    assert "pip install --no-cache-dir --no-deps ." in runtime
    # Build context remains slim; fixture is embedded in the Dockerfile.
    dockerfile = _read("Dockerfile.product")
    assert "COPY tests" not in dockerfile
    assert "tests/fixtures" not in dockerfile
    assert not (ROOT / ".dockerignore").read_text(encoding="utf-8").count(
        "!tests"
    )


@pytest.mark.skipif(
    os.environ.get("STEP7_DOCKER_E2E") != "1",
    reason="set STEP7_DOCKER_E2E=1 to run clean Docker build + container E2E",
)
def test_step7_clean_docker_build_and_container_api_e2e() -> None:
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("docker CLI is unavailable")
    info = subprocess.run(
        [docker, "info"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if info.returncode != 0:
        pytest.skip("docker daemon is unavailable")
    image = "micf-api:v0.11.0-beta"
    build = subprocess.run(
        [
            docker,
            "build",
            "--no-cache",
            "-f",
            "Dockerfile.product",
            "-t",
            image,
            ".",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=1800,
        check=False,
    )
    assert build.returncode == 0, build.stderr[-4000:]
    doctor = subprocess.run(
        [docker, "run", "--rm", image, "betelgeuze", "doctor", "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert doctor.returncode == 0, doctor.stderr
    payload = json.loads(doctor.stdout)
    assert payload["healthy"] is True
    assert payload["claim_safe"] is False
    assert payload["runtime_capabilities"]["rdkit_conformer_engine"]["available"] is True
    assert payload["runtime_capabilities"]["rust_native_cpu"]["available"] is True
    assert payload["runtime_capabilities"]["slim_api"]["available"] is True
