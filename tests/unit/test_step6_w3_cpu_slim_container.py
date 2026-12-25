"""Wave 3: CPU-Slim + Rust multi-stage product image and deployment contract."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

from tools.check_external_oracle_architecture import (
    LEGACY_BENCHMARK_DOCKER_EXCLUSIONS,
)
from tools.verify_product_docker_context import is_excluded, read_dockerignore

ROOT = Path(__file__).resolve().parents[2]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _requirement_lines(relative: str) -> list[str]:
    return [
        line.strip()
        for line in _read(relative).splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def _dockerfile_stages(text: str) -> list[dict[str, object]]:
    stages: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith("FROM "):
            tokens = stripped.split()
            name = tokens[3] if len(tokens) >= 4 and tokens[2].upper() == "AS" else ""
            current = {
                "base": tokens[1],
                "name": name,
                "lines": [],
            }
            stages.append(current)
        elif current is not None:
            current["lines"].append(line)  # type: ignore[union-attr]
    return stages


def test_dockerfile_is_cpu_slim_multistage_rust_builder_and_zero_torch_runtime() -> None:
    text = _read("Dockerfile.product")
    stages = _dockerfile_stages(text)
    by_name = {str(stage["name"]): stage for stage in stages if stage["name"]}

    assert {"rust-toolchain", "rust-builder", "runtime"} <= set(by_name)
    assert str(by_name["rust-builder"]["base"]).startswith("python:3.10-slim-bookworm")
    assert str(by_name["runtime"]["base"]) == "python:3.10-slim-bookworm"
    assert str(by_name["rust-toolchain"]["base"]).startswith("rust:1.93")
    assert stages[-1]["name"] == "runtime"

    builder = "\n".join(by_name["rust-builder"]["lines"])  # type: ignore[arg-type]
    runtime = "\n".join(by_name["runtime"]["lines"])  # type: ignore[arg-type]
    assert "COPY --from=rust-toolchain /usr/local/rustup /usr/local/rustup" in builder
    assert "COPY --from=rust-toolchain /usr/local/cargo /usr/local/cargo" in builder
    assert "RUSTUP_HOME=/usr/local/rustup" in builder
    assert "CARGO_HOME=/usr/local/cargo" in builder
    assert "maturin==1.11.5" in builder
    assert "maturin build" in builder
    assert "COPY rust ./rust" in builder
    assert "COPY rust_engine_v2 ./rust_engine_v2" in builder
    assert "COPY include ./include" in builder
    assert "COPY native/src ./native/src" in builder
    assert "--manifest-path rust_engine_v2/Cargo.toml" in builder
    assert "--locked" in builder
    assert "--features extension-module" in builder
    assert "--out /wheels" in builder
    assert "BETELGEUZE_V7_NON_AUTHORITATIVE_PACKAGE_BUILD=1" in builder
    assert "BETELGEUZE_V7_SOURCE_ROOT=/build" in builder

    assert "COPY --from=rust-builder /wheels /wheels" in runtime
    assert "python -m pip install --no-cache-dir --no-deps ." in runtime
    assert "python -m pip install --no-cache-dir --no-deps /wheels/*.whl" in runtime
    for requirement in (
        "requirements-base.txt",
        "requirements-api.txt",
        "requirements-package.txt",
    ):
        assert requirement in runtime
    for forbidden in (
        "requirements-rocm.txt",
        "requirements-product-rocm.txt",
        "requirements-torch.txt",
        "torch==",
        "import torch",
        "torch.version.hip",
        "rocm/pytorch",
        "FORCE_RUST_HIP",
        "RUST_HIP_USE_GPU_NBLIST_BUILDER",
        "TORCH_BLAS_PREFER_HIPBLASLT",
        "ROCM_PATH",
        "HIP_PATH",
        "rustup",
        "cargo",
        "rustc",
        "RUSTUP_HOME",
        "CARGO_HOME",
        "api.main:app",
    ):
        assert forbidden not in runtime, forbidden

    assert "PRODUCT_API_AUTH_REQUIRED=0" in runtime
    assert "PRODUCT_API_METRICS_ENABLED=1" in runtime
    assert "api.commercial_app:app" in runtime
    assert "test ! -e /app/benchmarks" in runtime
    assert "test ! -e /app/tools" in runtime
    assert "test ! -e /app/core" in runtime
    assert "test ! -e /app/betelgeuze_ai_md" in runtime
    assert "betelgeuze --help" in runtime
    assert "betelgeuze-dock --help" in runtime
    assert "betelgeuze doctor --json" in runtime
    assert "d['healthy'] is True" in runtime
    assert "d['claim_safe'] is False" in runtime
    assert "d['release_label'] == '${RELEASE_LABEL}'" in runtime
    assert "ARG RELEASE_LABEL=v0.12.0-beta" in runtime
    assert "d['runtime_capabilities']['rust_native_cpu']['available'] is True" in runtime
    assert "import sys, api.commercial_app, betelgeuze_engine_v2_native" in runtime
    assert "assert 'torch' not in sys.modules" in runtime
    assert 'CMD ["uvicorn", "api.commercial_app:app", "--host", "0.0.0.0", "--port", "8000"]' in runtime

    allowed_runtime_sources = {
        "LICENSE",
        "pyproject.toml",
        "requirements-base.txt",
        "requirements-api.txt",
        "requirements-package.txt",
        "api",
        "betelgeuze_app",
        "betelgeuze_engine_v2",
        "betelgeuze_product",
        "config",
        "viewer",
    }
    for line in runtime.splitlines():
        stripped = line.strip()
        if not stripped.startswith("COPY "):
            continue
        fields = stripped.split()[1:]
        if any(field.startswith("--from=") for field in fields):
            continue
        sources = fields[:-1]
        for source in sources:
            assert source in allowed_runtime_sources, source


def test_dockerignore_strict_allowlist_excludes_legacy_artifacts_and_secrets() -> None:
    dockerignore = ROOT / ".dockerignore"
    rules = read_dockerignore(dockerignore)
    positive_patterns = {rule.pattern for rule in rules if not rule.negated}

    for required_included in (
        "Dockerfile.product",
        "pyproject.toml",
        "LICENSE",
        "requirements-base.txt",
        "requirements-api.txt",
        "requirements-package.txt",
        "rust/Cargo.toml",
        "rust/betelgeuze-runtime/src/lib.rs",
        "rust_engine_v2/Cargo.toml",
        "rust_engine_v2/Cargo.lock",
        "rust_engine_v2/build.rs",
        "rust_engine_v2/src/lib.rs",
        "include/betelgeuze/engine.h",
        "native/src/context.cpp",
        "api/commercial_app.py",
        "betelgeuze_app/cli.py",
        "betelgeuze_engine_v2/__init__.py",
        "betelgeuze_product/docking_cli.py",
        "config/product_capability_matrix.yaml",
        "config/engine_v2_native_fixed64_cpu_profile_v7_sources.json",
        "viewer/index.html",
        "viewer/commercial_bridge.js",
    ):
        assert not is_excluded(rules, required_included), required_included

    for excluded in (
        "tests/unit/test_step6_w3_cpu_slim_container.py",
        "tests/integration/test_commercial_api_and_viewer.py",
        "benchmarks/oracles/architecture-probe.py",
        "tools/run_ligand_backmapping_scoring.py",
        "tools/verify_product_docker_context.py",
        "core/rust_hip_backend.py",
        "betelgeuze_ai_md/contracts/__init__.py",
        "betelgeuze_engine/module.py",
        "betelgeuze_cameo/module.py",
        "betelgeuze_cleanup/module.py",
        "third_party/vendor.c",
        "rust/target/release/rustc",
        "rust_engine_v2/target/release/lib.so",
        "api/__pycache__/commercial_app.cpython-310.pyc",
        "viewer/__pycache__/x.pyc",
        "requirements-torch.txt",
        "requirements-rocm.txt",
        "requirements-product-rocm.txt",
        "requirements-train.txt",
        "requirements-optional.txt",
        "requirements-mobile.txt",
        "requirements-deploy.txt",
        "deploy/docker-compose.product.env",
        ".env",
        ".git/config",
        "docs/product_security_deployment_policy.md",
        "runs/product_image_smoke_receipt_current.json",
        "README.md",
    ):
        assert is_excluded(rules, excluded), excluded

    assert {"benchmarks", "benchmarks/**"} <= positive_patterns
    assert set(LEGACY_BENCHMARK_DOCKER_EXCLUSIONS) <= positive_patterns
    for legacy in LEGACY_BENCHMARK_DOCKER_EXCLUSIONS:
        assert is_excluded(rules, legacy), legacy
    assert is_excluded(rules, "benchmarks/oracles/architecture-probe.py")


def test_requirements_split_keeps_cpu_slim_zero_torch() -> None:
    for relative in (
        "requirements-base.txt",
        "requirements-package.txt",
        "requirements-api.txt",
        "requirements-cpu.txt",
        "requirements.txt",
    ):
        lines = _requirement_lines(relative)
        assert not any("torch" in line.lower() for line in lines), relative

    assert "torch==2.6.0" in _requirement_lines("requirements-torch.txt")
    assert "torch==2.6.0+rocm6.1" in _requirement_lines("requirements-rocm.txt")
    assert not any(
        line.startswith("torch") for line in _requirement_lines("requirements-product-rocm.txt")
    )
    assert any("torch" in line for line in _requirement_lines("requirements-train.txt"))

    pyproject_text = _read("pyproject.toml")
    assert 'dependencies = {file = ["requirements-package.txt"]}' in pyproject_text
    assert "torch is isolated in requirements-torch.txt" in pyproject_text
    for line in pyproject_text.splitlines():
        if line.strip().startswith(("research =", "train =", "gpu =")):
            if line.strip().startswith("research ="):
                assert "torch" not in line


def test_compose_is_single_cpu_slim_commercial_app_stack() -> None:
    compose = yaml.safe_load(_read("deploy/docker-compose.product.yml"))
    services = compose["services"]
    assert set(services) == {"api-server"}
    service = services["api-server"]
    assert service["build"]["dockerfile"] == "Dockerfile.product"
    assert service["build"]["context"] == ".."
    assert "api.main" not in _read("deploy/docker-compose.product.yml")
    command = service["command"]
    assert command[:2] == ["uvicorn", "api.commercial_app:app"]
    assert command[command.index("--host") + 1] == "0.0.0.0"
    assert command[command.index("--port") + 1] == "8000"
    env = service["environment"]
    for key in (
        "PRODUCT_API_AUTH_REQUIRED",
        "PRODUCT_API_TOKEN",
        "PRODUCT_API_METRICS_ENABLED",
        "PRODUCT_API_RATE_LIMIT_PER_MINUTE",
        "PRODUCT_API_TENANT_DAILY_QUOTA",
        "PRODUCT_API_MAX_PAYLOAD_BYTES",
        "BETELGEUZE_WORK_DIR",
    ):
        assert key in env, key
    assert env["API_VALIDATED_RUNNER_ENABLED"] == "0"
    assert env["BETELGEUZE_WORK_DIR"] == "/data/results/commercial_work"
    assert "micf-product-results:/data" in service["volumes"]

    compose_text = _read("deploy/docker-compose.product.yml")
    env_example = _read("deploy/docker-compose.product.env.example")
    for forbidden in (
        "api-worker",
        "api-docking-dispatch",
        "run_api_simulation_worker",
        "run_api_docking_dispatch",
        "FORCE_RUST_HIP",
        "RUST_HIP_USE_GPU_NBLIST_BUILDER",
        "TORCH_BLAS_PREFER_HIPBLASLT",
        "/dev/kfd",
        "/dev/dri",
        "rocm/pytorch",
        "requirements-rocm",
        "requirements-torch",
        "api.main",
    ):
        assert forbidden not in compose_text, forbidden
    assert "namespace-capable" in env_example
    assert "API_VALIDATED_RUNNER_ENABLED=0" in env_example
    assert "PRODUCT_API_METRICS_ENABLED=1" in env_example
    for forbidden in (
        "FORCE_RUST_HIP",
        "RUST_HIP_USE_GPU_NBLIST_BUILDER",
        "TORCH_BLAS_PREFER_HIPBLASLT",
        "API_DOCKING_DISPATCH",
        "API_WORKER_LEASE",
    ):
        assert forbidden not in env_example, forbidden


def test_k8s_api_deployment_uses_commercial_app_health_probes_and_no_legacy_worker_wiring() -> None:
    kustomization = yaml.safe_load(_read("deploy/k8s/kustomization.yaml"))
    resources = set(kustomization["resources"])
    assert {
        "namespace.yaml",
        "pvc.yaml",
        "configmap.yaml",
        "api-deployment.yaml",
        "service.yaml",
    } <= resources
    assert "worker-deployment.yaml" not in resources
    assert "dispatch-deployment.yaml" not in resources
    assert "secret.example.yaml" not in resources
    kustomization_text = _read("deploy/k8s/kustomization.yaml")
    assert "worker-deployment.yaml" not in kustomization_text.split("resources:", 1)[1]
    assert "dispatch-deployment.yaml" not in kustomization_text.split("resources:", 1)[1]

    deployment = yaml.safe_load(_read("deploy/k8s/api-deployment.yaml"))
    pod_spec = deployment["spec"]["template"]["spec"]
    container = pod_spec["containers"][0]
    assert container["command"] == [
        "uvicorn",
        "api.commercial_app:app",
        "--host",
        "0.0.0.0",
        "--port",
        "8000",
    ]
    deployment_text = _read("deploy/k8s/api-deployment.yaml")
    assert "api.main" not in deployment_text
    for probe_name in ("readinessProbe", "livenessProbe"):
        probe = container[probe_name]
        assert probe["httpGet"]["path"] == "/api/v1/health"
        assert probe["httpGet"]["path"] != "/metrics"
    assert "path: /metrics" not in deployment_text
    assert deployment_text.count("path: /api/v1/health") == 2
    env_names = {entry["name"] for entry in container.get("env", [])}
    assert "API_VALIDATED_RUNNER_ENABLED" in env_names
    assert "PRODUCT_API_AUTH_REQUIRED" in env_names
    assert "PRODUCT_API_METRICS_ENABLED" in env_names
    assert "mountPath: /data" in deployment_text
    assert "claimName: micf-product-results" in deployment_text
    assert "allowPrivilegeEscalation: false" in deployment_text
    assert "RuntimeDefault" in deployment_text


def test_cpu_slim_runtime_and_deploy_surfaces_have_no_rocm_torch_wiring() -> None:
    dockerfile = _read("Dockerfile.product")
    runtime = dockerfile.split("FROM python:3.10-slim-bookworm AS runtime", 1)[1]
    for surface in (
        runtime,
        _read("deploy/docker-compose.product.yml"),
        _read("deploy/docker-compose.product.env.example"),
        _read("deploy/k8s/api-deployment.yaml"),
    ):
        for forbidden in (
            "torch.version.hip",
            "rocm/pytorch",
            "FORCE_RUST_HIP",
            "RUST_HIP_USE_GPU_NBLIST_BUILDER",
            "TORCH_BLAS_PREFER_HIPBLASLT",
            "api.main:app",
        ):
            assert forbidden not in surface, forbidden
    assert "torch==2.6.0" not in runtime
    assert "import torch" not in runtime
    assert "assert 'torch' not in sys.modules" in runtime


def test_conditional_clean_docker_build_and_container_smoke() -> None:
    if os.environ.get("STEP6_W3_DOCKER_BUILD") != "1":
        pytest.skip("set STEP6_W3_DOCKER_BUILD=1 to run the clean Docker build smoke")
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

    image = "betelgeuze-cpu-slim:w3-test"
    build = subprocess.run(
        [docker, "build", "--no-cache", "-f", "Dockerfile.product", "-t", image, "."],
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
    assert payload["release_label"] == "v0.12.0-beta"
    assert payload["runtime_capabilities"]["rust_native_cpu"]["available"] is True

    probe = (
        "import sys, api.commercial_app, betelgeuze_engine_v2_native; "
        "assert 'torch' not in sys.modules; "
        "from fastapi.testclient import TestClient; "
        "client = TestClient(api.commercial_app.create_app(work_dir='/tmp/w3-smoke')); "
        "response = client.get('/api/v1/health'); "
        "assert response.status_code == 200, response.text; "
        "assert response.json()['claim_safe'] is False; "
        "print('zero-torch-health-ok')"
    )
    smoke = subprocess.run(
        [docker, "run", "--rm", image, "python", "-c", probe],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert smoke.returncode == 0, smoke.stderr
    assert "zero-torch-health-ok" in smoke.stdout
