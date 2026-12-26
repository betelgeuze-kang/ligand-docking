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
        'PRODUCT_IMAGE="${PRODUCT_IMAGE:-micf-api:v0.13.0-beta}"',
        'EXPECTED_RELEASE_LABEL="${BETELGEUZE_EXPECTED_RELEASE_LABEL:-v0.13.0-beta}"',
        'RELEASE_LABEL="${BETELGEUZE_RELEASE_LABEL:-v0.13.0-beta}"',
        'EVIDENCE_OUT="${PRODUCT_DOCKER_E2E_EVIDENCE:-/tmp/step8_p1_docker_e2e_evidence.json}"',
        "--no-build",
        "--build",
        "--image",
        "--release-label",
        "--expected-release-label",
        "--evidence-out",
        "--host-port",
        "--cleanup-image",
        "--keep-container",
        "PRODUCT_DOCKER_E2E_NO_BUILD",
        "PRODUCT_DOCKER_E2E_EVIDENCE",
        "docker build --no-cache --build-arg RELEASE_LABEL=",
        'docker build --no-cache --build-arg RELEASE_LABEL="${RELEASE_LABEL}" -f Dockerfile.product -t "${PRODUCT_IMAGE:-micf-api:v0.13.0-beta}" .',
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
        "--release-label",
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


def test_script_production_scenario_adds_mmcif_and_ssbond_cleaning_and_hip_ils() -> None:
    text = _text()
    fixtures = ROOT / "tests/fixtures/step9_waveB_w2"
    cif_fixture = fixtures / "1crn_protein.cif"
    pdb_fixture = fixtures / "1crn_ssbond.pdb"
    provenance = fixtures / "PROVENANCE.md"
    for path in (cif_fixture, pdb_fixture, provenance):
        assert path.is_file(), path
    cif_text = cif_fixture.read_text(encoding="utf-8")
    pdb_text = pdb_fixture.read_text(encoding="utf-8")
    cif_atoms = [
        line for line in cif_text.splitlines() if line.startswith(("ATOM ", "HETATM "))
    ]
    pdb_atoms = [
        line for line in pdb_text.splitlines() if line.startswith("ATOM  ")
    ]
    assert len(cif_atoms) == 327
    assert len(pdb_atoms) == 327
    assert "_struct_conn.id" in cif_text
    assert sum(1 for line in pdb_text.splitlines() if line.startswith("SSBOND")) == 3
    assert sum(1 for line in pdb_text.splitlines() if line.startswith("CONECT")) == 6
    assert cif_fixture.stat().st_size == 67302
    assert pdb_fixture.stat().st_size == 26439
    provenance_text = provenance.read_text(encoding="utf-8")
    for token in (
        "CC0 1.0 Universal",
        "6615f5696b5e46c80e15e90646cac18ab8f229f8fb537a25e98d320761bba25e",
        "70d220e4a130cf78e31aca7007324fd5917e2a2b7136bf7b8b15f360e1c95fd3",
        "23787562c427d7c1abe5420e86d5f1d0a6c7007dec1e8ce85645a6d69c32e8ba",
        "42199a30a0701864a2a5cc76cd7f35cc544cd0e65fbcf63e03c166543249b811",
    ):
        assert token in provenance_text, token
    for token in (
        "tests/fixtures/step9_waveB_w2/1crn_protein.cif",
        "tests/fixtures/step9_waveB_w2/1crn_ssbond.pdb",
        "run_clean_receptor_scenario",
        "mmcif_clean_scenario",
        "ssbond_clean_scenario",
        "clean_rcsb_receptor",
        "rcsb_opt_in",
        "record_unrepresented",
        "receptor_connectivity_records",
        "top_poses_sdf_http_status",
        "prod_mmcif_clean_job_succeeded",
        "prod_mmcif_receptor_metadata_verified",
        "prod_mmcif_top_poses_sdf_downloaded",
        "prod_ssbond_clean_job_succeeded",
        "prod_ssbond_receptor_metadata_verified",
        "prod_ssbond_top_poses_sdf_downloaded",
        "prod_hip_ils_fail_closed_400",
        '"search_backend": "hip_ils"',
        "no cpu fallback",
    ):
        assert token in text, token
