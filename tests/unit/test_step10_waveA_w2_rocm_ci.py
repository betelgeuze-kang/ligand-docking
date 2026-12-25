"""Step 10 Wave 10A: ROCm Docker E2E script and non-required CI audit contracts."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
ROCM_SCRIPT = ROOT / "scripts" / "verify_rocm_docker_e2e.sh"
DOCKERFILE_ROCM = ROOT / "Dockerfile.rocm"
EVIDENCE_JSON = (
    ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step10_waveA_ops_rocm_ci.json"
)
EVIDENCE_MD = (
    ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step10_waveA_ops_rocm_ci.md"
)

REQUIRED_WORKFLOWS = {
    "ci-engine-v2-main.yml": ("post-merge-contracts",),
    "ci-engine-v2-release-candidate.yml": ("release-matrix", "static-analysis"),
    "ci-engine-v2-package.yml": ("independent-wheel",),
    "ci-engine-v2-runtime.yml": ("runtime-checkpoint-contracts",),
    "ci-engine-v2-sparse.yml": ("sparse-reference",),
    "ci-engine-v2-orchestrator.yml": ("orchestrator-reference",),
    "ci-engine-v2-docking-semantics.yml": ("conformer-ensemble",),
    "ci-engine-v2-ai.yml": ("ai-reference",),
    "ci-repository-hygiene.yml": ("repository-hygiene",),
}


def _on_block(text: str) -> str:
    match = re.search(
        r"(?ms)^on:\n(.*?)(?=^[A-Za-z][A-Za-z0-9_-]*:\n|\Z)", text
    )
    assert match is not None, "workflow lacks an on: block"
    return match.group(1)


def _triggers(text: str) -> set[str]:
    return set(
        re.findall(r"(?m)^  ([A-Za-z_][A-Za-z0-9_]*):", _on_block(text))
    )


def test_rocm_dockerfile_real_build_fixes() -> None:
    text = DOCKERFILE_ROCM.read_text(encoding="utf-8")
    assert "md.version('rdkit') == '2022.9.5'" in text
    assert "rdkit.__version__ in {'2022.9.5', '2022.09.5'}" in text
    assert "p.probe().get('fallback_to_cpu') is False" in text
    assert "p.probe().get('no_cpu_fallback')" not in text
    assert "betelgeuze_hip_ils_provider_build" in text
    assert "libbetelgeuze_hip_ils_provider.so" in text
    assert "BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY=" in text
    assert "USER betelgeuze" in text
    assert "pip check" in text
    assert "find_spec('torch') is None" in text


def test_rocm_e2e_script_contract_and_syntax() -> None:
    assert ROCM_SCRIPT.is_file()
    assert os.access(ROCM_SCRIPT, os.X_OK)
    syntax = subprocess.run(
        ["bash", "-n", str(ROCM_SCRIPT)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert syntax.returncode == 0, syntax.stderr
    text = ROCM_SCRIPT.read_text(encoding="utf-8")
    for required in (
        "--device=/dev/kfd",
        "--device=/dev/dri",
        "--group-add video",
        "--group-add render",
        "PRODUCT_API_AUTH_REQUIRED=1",
        "PRODUCT_API_TOKEN",
        "gpu_slot1_done",
        "gpu_slot2_done",
        "features.hip_ils.available",
        "hip_ils_unsupported_physics",
        "hip_ils_batch_launch_count",
        "provider_batch",
        "V2000",
        "pip check",
        "zero_torch_ok",
        "find_spec('torch') is None",
        "claim_safe",
        "1crn_protein.pdb",
        "w2_rocm_docker_e2e.json",
    ):
        assert required in text, required
    for flag_name in ("metal_coordination", "flex_residues"):
        assert flag_name in text
    assert "torch" not in "\n".join(
        line
        for line in text.splitlines()
        if "pip install" in line
    ).lower()


def test_required_workflows_preserved_with_required_jobs() -> None:
    for workflow_name, required_jobs in REQUIRED_WORKFLOWS.items():
        path = WORKFLOWS / workflow_name
        assert path.is_file(), workflow_name
        text = path.read_text(encoding="utf-8")
        assert _triggers(text), workflow_name
        for job in required_jobs:
            assert re.search(
                rf"(?m)^  {re.escape(job)}:\s*$", text
            ), (workflow_name, job)


def test_macos_export_boundary_and_local_research_legacy_workflows_retired() -> None:
    macos_workflows = sorted(
        path
        for path in WORKFLOWS.glob("*.yml")
        if re.search(
            r"(?m)^  macos-export-boundary:\s*$",
            path.read_text(encoding="utf-8"),
        )
    )
    assert len(macos_workflows) == 49
    for path in macos_workflows:
        assert path.name not in REQUIRED_WORKFLOWS
        assert _triggers(path.read_text(encoding="utf-8")) == {
            "workflow_dispatch"
        }, path.name
    local = WORKFLOWS / "ci-local-research.yml"
    assert _triggers(local.read_text(encoding="utf-8")) == {
        "workflow_dispatch"
    }


def test_workflow_config_pin_remediations() -> None:
    cpu = (WORKFLOWS / "ci-cpu-refinement-v1-2.yml").read_text(
        encoding="utf-8"
    )
    assert "python-version: ['3.10', '3.11']" in cpu
    assert "'3.12'" not in cpu
    assert "rdkit==2022.9.5" in cpu
    assert "rdkit==2026.3.6" not in cpu
    comparison = (
        WORKFLOWS / "ci-prepared-candidate-comparison.yml"
    ).read_text(encoding="utf-8")
    assert "rdkit==2026.3.6" not in comparison
    assert comparison.count("rdkit==2022.9.5") == 2
    # Active PR trust-boundary workflows remain PR-triggered.
    for name in ("ci-api-h4-hosted.yml", "product-api-worker.yml"):
        assert "pull_request" in _triggers(
            (WORKFLOWS / name).read_text(encoding="utf-8")
        )


def test_evidence_artifacts_record_honest_results() -> None:
    assert EVIDENCE_JSON.is_file()
    assert EVIDENCE_MD.is_file()
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    assert evidence["schema"] == "betelgeuze.step10_wave10A_ops_rocm_ci/1.0.0"
    for flag in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "product_qualified",
    ):
        assert evidence.get(flag) is False, flag
    assert evidence["rocm_docker_build"]["exit_code"] == 0
    assert evidence["rocm_gpu_e2e"]["checks"]
    assert all(evidence["rocm_gpu_e2e"]["checks"].values())
    assert evidence["rocm_gpu_e2e"]["batch"]["hip_ils_batch_launch_count"] == 1
    assert evidence["rocm_gpu_e2e"]["batch"]["provider_batch"]["launch_count"] == 1
    assert len(evidence["rocm_gpu_e2e"]["batch"]["jobs"]) == 3
    assert evidence["cpu_docker_e2e"]["checks_true"] == 34
    assert evidence["cpu_docker_e2e"]["checks_total"] == 34
    assert evidence["cpu_docker_e2e"]["exit_code"] == 0
    assert evidence["ci_audit"]["failed_jobs"]
    assert len(evidence["ci_audit"]["failed_jobs"]) == 14
    assert evidence["required_workflows_zero_diff"]["required_workflow_files"]
    assert evidence["required_workflows_zero_diff"]["diff_lines"] == 0
    assert evidence["modified_workflows"]
    assert "Dockerfile.rocm" in evidence["files_changed"]
    assert "scripts/verify_rocm_docker_e2e.sh" in evidence["files_changed"]
    markdown = EVIDENCE_MD.read_text(encoding="utf-8")
    for token in (
        "ROCM",
        "GPU",
        "CPU",
        "CI audit",
        "Maturity",
        "Required workflow zero-diff",
    ):
        assert token.lower() in markdown.lower(), token
