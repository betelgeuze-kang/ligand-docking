"""Step 10 Wave 10B W2: committed evidence integrity and honesty checks."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_JSON = (
    ROOT
    / "benchmarks"
    / "docking_search_v2"
    / "evidence"
    / "step10_waveB_api_ci_docker.json"
)
EVIDENCE_MD = EVIDENCE_JSON.with_suffix(".md")


def test_wave10b_evidence_json_and_markdown_are_honest_and_complete() -> None:
    assert EVIDENCE_JSON.is_file()
    assert EVIDENCE_MD.is_file()
    evidence = json.loads(EVIDENCE_JSON.read_text(encoding="utf-8"))
    assert evidence["schema"] == "betelgeuze.step10_wave10B_api_ci_docker/1.0.0"
    for flag in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    ):
        assert evidence.get(flag) is False, flag
    r4 = evidence["r4_pose_vs_wiring"]
    assert r4["default_rescorer"].startswith("r35")
    assert tuple(r4["module_contract"]["exact_fields"]) == (
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
    )
    assert "rescorer_unavailable" in r4["api"]["fail_closed"]
    assert "rescorer_r4_summary.csv" in r4["pipeline"]["emitted_fields"]["csv"]
    real = r4["real_e2e_on_merged_main"]
    assert real["main_commit"] == "0c3c514261ac49bf7339a92dd7723eaaf87c00ca"
    assert real["pipeline"]["status"] == "ok"
    assert set(real["pipeline"]["observed_fields"]) == {
        "pose_score",
        "predicted_pKd",
        "vs_rank_score",
        "confidence_tier",
        "applicability_warning",
    }
    assert real["pipeline"]["zero_torch"]
    assert real["cli"]["exit_code"] == 0
    assert "rescorer_unavailable" in real["api"]["fail_closed"]
    assert "145 passed" in real["targeted_runs"]["provider_env_unset"]
    assert "146 passed" in real["targeted_runs"]["provider_env_set"]
    vs = evidence["vs_batch_streaming"]
    assert vs["artifacts"] == ["vs_hits.csv", "enrichment_ready.json"]
    assert vs["stress_test"]["ligand_scale"] == 1000
    assert "512 MiB" in vs["stress_test"]["rss_cap"]
    ci = evidence["ci_audit"]
    assert ci["failed_jobs_count"] == 15
    assert len(ci["jobs"]) == 15
    assert {j["category"] for j in ci["jobs"]} == {"A", "B"}
    assert ci["required_context_count"] == 20
    assert ci["required_workflow_count"] == 9
    zero = ci["required_workflows_zero_diff"]
    assert zero["zero_diff_verified"] is True
    assert zero["diff_lines"] == 0
    assert zero["diff_files"] == []
    assert len(ci["modified_workflows"]) == 9
    docker = evidence["docker"]
    assert docker["rocm_build"]["exit_code"] == 0
    assert docker["rocm_build"]["labels"]["com.betelgeuze.release_label"] == "v0.12.0-beta"
    assert docker["rocm_build"]["labels"]["com.betelgeuze.claim_safe"] == "false"
    assert docker["rocm_build"]["r4_rescorer_present_on_branch"] is False
    assert docker["rocm_gpu_e2e"]["checks"]
    assert all(docker["rocm_gpu_e2e"]["checks"].values())
    assert docker["rocm_gpu_e2e"]["health"]["features_hip_ils"]["available"] is True
    assert docker["rocm_gpu_e2e"]["health"]["release_label"] == "v0.11.0-beta"
    assert docker["rocm_gpu_e2e"]["health"]["image_release_label"] == "v0.12.0-beta"
    assert docker["rocm_gpu_e2e"]["r4_rescorer"]["module_present"] is False
    assert docker["rocm_gpu_e2e"]["r4_api_fail_closed"]["error_code"] == "rescorer_unavailable"
    assert docker["rocm_gpu_e2e"]["batch"]["status"] == "succeeded"
    assert docker["rocm_gpu_e2e"]["batch"]["count"] == 3
    assert docker["rocm_gpu_e2e"]["batch"]["provider_batch"]["launch_count"] == 1
    assert "historical" in docker["historical_premerge_image_note"].lower()
    cpu = docker["cpu_docker_e2e"]
    assert cpu["exit_code"] == 0
    assert cpu["checks_true"] == 34
    assert cpu["checks_total"] == 34
    assert cpu["all_checks_true"] is True
    assert cpu["release_label"] == "v0.11.0-beta"
    limitations = "\n".join(evidence["limitations"]).lower()
    for token in (
        "v0.11.0-beta",
        "r4_rescorer_present=false",
        "honestly",
        "merged main",
        "external-oracle",
    ):
        assert token.lower() in limitations, token
    markdown = EVIDENCE_MD.read_text(encoding="utf-8")
    for token in (
        "R4-PoseVS",
        "VS batch streaming",
        "CI audit",
        "Required workflow zero-diff proof",
        "Docker / ROCm / CPU E2E",
        "Merged-main follow-up",
        "Honest limitations",
    ):
        assert token.lower() in markdown.lower(), token
