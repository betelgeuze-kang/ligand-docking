"""Wave C (W2) container contract tests: ROCm gfx1030 worker + CPU product."""

from __future__ import annotations

from pathlib import Path
import re
import shlex

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE_ROCM = ROOT / "Dockerfile.rocm"
DOCKERFILE_PRODUCT = ROOT / "Dockerfile.product"
E2E_SCRIPT = ROOT / "scripts" / "verify_product_docker_e2e.sh"


def _logical_instructions(text: str) -> list[tuple[str, str]]:
    logical: list[str] = []
    current = ""
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not current and (not stripped or stripped.startswith("#")):
            continue
        if stripped.endswith("\\"):
            current += stripped[:-1].rstrip() + " "
            continue
        current += stripped
        if current.strip():
            logical.append(current.strip())
        current = ""
    if current.strip():
        logical.append(current.strip())
    instructions: list[tuple[str, str]] = []
    for line in logical:
        parts = line.split(None, 1)
        assert len(parts) == 2, f"malformed Dockerfile instruction: {line!r}"
        instructions.append((parts[0].upper(), parts[1]))
    return instructions


def test_rocm_dockerfile_static_contract() -> None:
    text = DOCKERFILE_ROCM.read_text(encoding="utf-8")
    assert "rocm/dev-ubuntu-22.04:6.0.2" in text
    assert "rust:1.93.0-slim-bookworm AS rust-toolchain" in text
    assert "python:3.10-slim-bookworm AS rust-builder" in text
    assert 'ARG RUST_TARGET_CPU=""' in text
    assert "maturin==1.11.5" in text
    assert "COPY --from=rust-builder /wheels /wheels" in text
    assert "/wheels/*.whl" in text
    assert "ARG HIP_GPU_ARCH=gfx1030" in text
    assert "-DBG_ENABLE_HIP=OFF" in text
    assert "-DBG_ENABLE_HIP_SAFE=ON" in text
    assert "-DCMAKE_HIP_COMPILER=/opt/rocm/bin/hipcc" not in text
    assert "gfx1030" in text
    assert "cmake" in text.lower()
    assert "3.21" in text
    assert "betelgeuze_hip_ils_provider_build" in text
    assert "HIP" in text and "hipcc" in text.lower()
    assert "/build/native-build/native/libbetelgeuze_hip_ils_provider.so" in text
    assert "/build/native-build/libbetelgeuze_hip_ils_provider.so" not in text
    assert (
        "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY="
        "/opt/betelgeuze/lib/libbetelgeuze_hip_ils_provider.so"
    ) in text
    assert "betelgeuze_engine_v2_native" in text
    assert "polish_basins_batch_parallel" in text
    assert "rdkit==2022.9.5" in text
    assert "requirements-base.txt" in text
    assert "requirements-package.txt" in text
    assert "requirements-api.txt" in text
    assert "python3.10-venv" in text
    assert "pip check" in text
    assert "USER betelgeuze" in text
    assert "--uid 10001" in text
    assert "ARG RELEASE_LABEL=" in text
    assert "com.betelgeuze.claim_safe=false" in text
    assert "com.betelgeuze.calibrated=false" in text
    assert "com.betelgeuze.scientifically_validated=false" in text
    assert "com.betelgeuze.product_qualified=false" in text
    assert 'com.betelgeuze.zero_torch="true"' in text
    # Never install Torch or a Torch/ROCm-PyTorch requirements profile.
    lowered = text.lower()
    assert "requirements-torch.txt" not in lowered
    assert "requirements-rocm.txt" not in lowered
    assert "download.pytorch.org" not in lowered
    for line in text.splitlines():
        if "pip install" in line:
            assert "torch" not in line.lower()
    assert "find_spec('torch') is None" in text
    assert "'torch' not in sys.modules" in text
    assert "p.probe().get('fallback_to_cpu') is False" in text
    # Runtime stage must not copy tests, benchmarks, or tools into the image.
    for forbidden in ("COPY tests", "COPY benchmarks", "COPY tools"):
        assert forbidden not in text


def test_rocm_dockerfile_syntax_and_stage_structure() -> None:
    instructions = _logical_instructions(
        DOCKERFILE_ROCM.read_text(encoding="utf-8")
    )
    allowed = {
        "FROM",
        "ARG",
        "ENV",
        "RUN",
        "WORKDIR",
        "COPY",
        "LABEL",
        "USER",
        "EXPOSE",
        "CMD",
        "ENTRYPOINT",
        "HEALTHCHECK",
        "SHELL",
        "STOPSIGNAL",
    }
    assert instructions
    assert instructions[0][0] == "FROM"
    for opcode, args in instructions:
        assert opcode in allowed, f"unexpected Dockerfile instruction: {opcode}"
        assert args.strip()
    from_ops = [args for opcode, args in instructions if opcode == "FROM"]
    assert len(from_ops) == 4
    assert "rust:1.93.0-slim-bookworm" in from_ops[0]
    assert "python:3.10-slim-bookworm" in from_ops[1]
    assert "rocm/dev-ubuntu-22.04:6.0.2" in from_ops[2]
    assert "rocm/dev-ubuntu-22.04:6.0.2" in from_ops[3]
    # Every stage that uses COPY --from must reference an earlier builder stage.
    stage_names = set()
    for opcode, args in instructions:
        if opcode == "FROM":
            parts = args.split()
            if len(parts) >= 3 and parts[1].upper() == "AS":
                stage_names.add(parts[2])
        elif opcode == "COPY":
            for token in shlex.split(args):
                if token.startswith("--from="):
                    assert token.split("=", 1)[1] in stage_names
    # Final instruction must launch the API server as a non-root user.
    assert instructions[-1][0] == "CMD"
    assert "api.commercial_app:app" in instructions[-1][1]
    last_user = [args for opcode, args in instructions if opcode == "USER"][-1]
    assert last_user.strip() != "root"
    assert last_user.strip() == "betelgeuze"


def test_requirements_and_pip_check_contract() -> None:
    base = (ROOT / "requirements-base.txt").read_text(encoding="utf-8")
    api = (ROOT / "requirements-api.txt").read_text(encoding="utf-8")
    package = (ROOT / "requirements-package.txt").read_text(encoding="utf-8")
    for text in (base, api, package):
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            assert "torch" not in stripped.lower()
            assert "pytorch" not in stripped.lower()
    assert "rdkit==2022.9.5" in package
    assert "fastapi" in package
    assert "uvicorn" in package
    rocm_text = DOCKERFILE_ROCM.read_text(encoding="utf-8")
    assert (
        "-r requirements-base.txt" in rocm_text
        and "-r requirements-package.txt" in rocm_text
        and "-r requirements-api.txt" in rocm_text
    )
    assert "/opt/venv/bin/python -m pip check" in rocm_text
    assert "md.version('rdkit') == '2022.9.5'" in rocm_text
    assert "rdkit.__version__ in {'2022.9.5', '2022.09.5'}" in rocm_text


def test_dockerignore_allows_rocm_build_inputs_but_keeps_cpu_allowlist() -> None:
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    lines = [line.strip() for line in ignore.splitlines()]
    for required in (
        "!CMakeLists.txt",
        "!native/CMakeLists.txt",
        "!native/betelgeuze_engine.exports",
        "!native/betelgeuze_engine.map",
        "!native/src",
        "!native/src/**",
        "!requirements-base.txt",
        "!requirements-package.txt",
        "!requirements-api.txt",
    ):
        assert required in lines, required
    assert "requirements-torch.txt" in lines
    assert "tests" in lines and "tests/**" in lines


def test_product_dockerfile_and_cpu_e2e_preserved() -> None:
    product = DOCKERFILE_PRODUCT.read_text(encoding="utf-8")
    assert "python:3.10-slim-bookworm" in product
    assert "rdkit==2022.9.5" in (
        ROOT / "requirements-package.txt"
    ).read_text(encoding="utf-8")
    assert "-r requirements-base.txt" in product
    assert "-r requirements-package.txt" in product
    assert "-r requirements-api.txt" in product
    assert "pip check" in product
    # Existing product E2E verifier and Wave B fixtures remain intact.
    assert E2E_SCRIPT.is_file()
    e2e = E2E_SCRIPT.read_text(encoding="utf-8")
    assert "--expected-release-label" in e2e
    for fixture in (
        ROOT / "tests" / "fixtures" / "step9_w2" / "1crn_protein.pdb",
        ROOT / "tests" / "fixtures" / "step9_waveB_w2" / "1crn_protein.cif",
        ROOT / "tests" / "fixtures" / "step9_waveB_w2" / "1crn_ssbond.pdb",
    ):
        assert fixture.is_file()


def test_rocm_dockerfile_has_no_hardcoded_wrong_release_assertion() -> None:
    text = DOCKERFILE_ROCM.read_text(encoding="utf-8")
    assert re.search(r"ARG\s+RELEASE_LABEL=", text)
    # Release label is injected via ARG, not asserted to a stale beta string in
    # a RUN health check.
    assert "release_label'] ==" not in text
    assert "release_label\" ] ==" not in text
