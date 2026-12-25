"""Step8-P1 static contract tests for scripts/verify_product_docker_e2e.sh."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "verify_product_docker_e2e.sh"


def _text() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def test_script_exists_is_executable_and_bash_syntax_valid() -> None:
    assert SCRIPT.is_file()
    mode = SCRIPT.stat().st_mode
    assert mode & 0o111
    text = _text()
    assert text.startswith("#!/usr/bin/env bash\n")
    assert "set -euo pipefail" in text
    assert "set +e" not in text
    completed = subprocess.run(
        ["bash", "-n", str(SCRIPT)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_script_supports_build_no_build_image_label_and_evidence_options() -> None:
    text = _text()
    for token in (
        'PRODUCT_IMAGE="${PRODUCT_IMAGE:-micf-api:v0.9.0-beta}"',
        'EXPECTED_RELEASE_LABEL="${BETELGEUZE_EXPECTED_RELEASE_LABEL:-v0.9.0-beta}"',
        'EVIDENCE_OUT="${PRODUCT_DOCKER_E2E_EVIDENCE:-/tmp/step8_p1_docker_e2e_evidence.json}"',
        "--no-build",
        "--build",
        "--image",
        "--expected-release-label",
        "--evidence-out",
        "--host-port",
        "--cleanup-image",
        "--keep-container",
        "PRODUCT_DOCKER_E2E_NO_BUILD",
        "PRODUCT_DOCKER_E2E_EVIDENCE",
        "docker build --no-cache -f Dockerfile.product -t",
        'docker build --no-cache -f Dockerfile.product -t "${PRODUCT_IMAGE:-micf-api:v0.9.0-beta}" .',
        "docker image inspect",
    ):
        assert token in text, token
    help_run = subprocess.run(
        [str(SCRIPT), "--help"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert help_run.returncode == 0, help_run.stderr
    for option in (
        "--no-build",
        "--image",
        "--expected-release-label",
        "--evidence-out",
        "--cleanup-image",
    ):
        assert option in help_run.stdout
    bad_run = subprocess.run(
        [str(SCRIPT), "--definitely-unknown-option"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert bad_run.returncode != 0


def test_script_waits_runs_real_smiles_job_and_validates_artifacts_and_pH() -> None:
    text = _text()
    for token in (
        "PRODUCT_API_AUTH_REQUIRED=0",
        "PRODUCT_API_RATE_LIMIT_PER_MINUTE=0",
        "PRODUCT_API_TENANT_DAILY_QUOTA=0",
        "/api/v1/health",
        "/api/v1/docking/jobs",
        "/artifacts/",
        'fetch_artifact(\n    "prepared_ligand.sdf"\n)',
        'fetch_artifact(\n    "preparation.json"\n)',
        'fetch_artifact(\n    "top_poses.sdf"\n)',
        "CC(=O)Oc1ccccc1C(=O)O",
        "tests/fixtures/prepared_peptide_v1/asg_heavy.pdb",
        '"prepare_ph": 7.4',
        '"protonation_policy": "ph74_heuristic"',
        '"top_k": 1',
        '"refine": False',
        '"max_conformers": 1',
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "V2000",
        "V3000",
        "M  END",
        "$$$$",
        ">  <",
        're.search(r"(?m)^>\\s+<", prepared_text)',
        "formal_charge",
        "protonation_rules_applied",
        "carboxy",
        "artifact_ready",
    ):
        assert token in text, token
    # Evidence includes release/job statuses, sizes, hashes, and claim flags.
    for token in (
        '"schema"',
        '"image"',
        '"image_id"',
        '"image_size_bytes"',
        '"build"',
        '"no_build"',
        '"release_label"',
        '"job_id"',
        '"job_status"',
        '"submit_http_status"',
        '"artifacts"',
        '"artifact_sizes"',
        '"artifact_sha256"',
        '"bytes"',
        '"sha256"',
        '"claim_safe": False',
        '"calibrated": False',
        '"scientifically_validated": False',
        "json.dumps",
        "urllib.request",
        "hashlib.sha256",
    ):
        assert token in text, token
    # No external JSON CLI dependency is invoked or required.
    assert not re.search(r"\bjq\b", text)


def test_script_cleans_up_with_trap_and_fails_closed_on_errors() -> None:
    text = _text()
    for token in (
        "trap cleanup EXIT",
        "cleanup() {",
        "local status=$?",
        "trap - EXIT",
        "docker rm -f",
        "docker image rm -f",
        'exit "$status"',
        "set -euo pipefail",
        "command -v",
        'if health.get("release_label") != EXPECTED_RELEASE_LABEL:',
        'if health.get("claim_safe") is not False:',
        'if submit_status != 202:',
        'if job.get("status") != "succeeded":',
        'if not prepared_text.rstrip().endswith("$$$$"):',
        "fail(",
        "raise SystemExit(1)",
        "did not return HTTP 200",
        "did not reach a terminal state",
    ):
        assert token in text, token


def test_script_production_scenario_uses_real_multi_residue_protein_fixture() -> None:
    text = _text()
    fixture = ROOT / "tests/fixtures/step9_w2/1crn_protein.pdb"
    provenance = fixture.parent / "PROVENANCE.md"
    assert fixture.is_file()
    assert provenance.is_file()
    pdb_text = fixture.read_text(encoding="utf-8")
    atom_lines = [
        line for line in pdb_text.splitlines() if line.startswith("ATOM  ")
    ]
    residue_ids = {
        (line[21], line[22:26].strip(), line[26].strip(), line[17:20].strip())
        for line in atom_lines
    }
    assert len(atom_lines) == 327
    assert len(residue_ids) == 46
    assert len(residue_ids) > 30 and len(atom_lines) >= 300
    assert fixture.stat().st_size == 25864
    assert "CC0 1.0 Universal" in provenance.read_text(encoding="utf-8")
    for token in (
        "tests/fixtures/step9_w2/1crn_protein.pdb",
        "PRODUCT_API_AUTH_REQUIRED=1",
        "unauth_401",
        "receptor_format",
        "receptor_residue_count",
        "receptor_atom_count",
        "receptor_residue_type_count",
        "r_s_isomer_count",
        "prod_real_multi_residue_receptor",
        "prod_receptor_metadata_matches_job",
        "prod_unauth_post_401",
        "prod_unauth_get_401",
        "prod_bad_token_401",
        "prod_bearer_auth_200",
        "BETELGEUZE_ISOMER_INDEX",
        "BETELGEUZE_ISOMER_SMILES",
        "isomer_summary.csv",
        "top_poses.sdf",
        "pip_check_zero_conflicts",
        "zero_torch_installed",
        '"receptor": {"filename": RECEPTOR_FIXTURE.name, "content": receptor_text}',
    ):
        assert token in text, token
    assert "charged_heavy.pdb" not in text
    assert "tests/fixtures/prepared_peptide_v1/asg_heavy.pdb" in text
