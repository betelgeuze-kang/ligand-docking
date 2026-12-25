"""Step 9 Wave A (W2) integration tests: stereoisomer enumeration, CLI, API, and Dockerfile."""

from __future__ import annotations

import csv
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import textwrap
import time

from fastapi.testclient import TestClient
import pytest
from rdkit import Chem

from api.commercial_app import create_app
from betelgeuze_engine_v2.io import parse_sdf_v2000
from betelgeuze_engine_v2.io.smiles_prep import (
    enumerate_smiles_stereoisomers,
    prepare_ligand_from_smiles,
    validate_smiles_prep_payload,
)

ROOT = Path(__file__).resolve().parents[2]
CHARGED_RECEPTOR = ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "charged_heavy.pdb"
ASG_RECEPTOR = ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb"
IBUPROFEN_RACEMIC = "CC(C)Cc1ccc(C(C)C(=O)O)cc1"
IBUPROFEN_S = "CC(C)Cc1ccc([C@@H](C)C(=O)O)cc1"
ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"


def test_smiles_prep_racemic_ibuprofen_assigned_ez_and_limit_exceeded() -> None:
    # 1. Racemic ibuprofen at pH 7.4 -> 2 deterministic canonical isomeric SMILES (R & S, carboxylate)
    res_a = prepare_ligand_from_smiles(
        IBUPROFEN_RACEMIC,
        ph=7.4,
        protonation_policy="ph74_heuristic",
        seed=2026,
        enumerate_stereoisomers=True,
        max_stereoisomers=8,
    )
    res_b = enumerate_smiles_stereoisomers(
        IBUPROFEN_RACEMIC,
        ph=7.4,
        protonation_policy="ph74_heuristic",
        seed=2026,
        max_stereoisomers=8,
    )
    assert res_a["status"] == "ok", res_a
    validate_smiles_prep_payload(res_a)
    assert res_a["claim_safe"] is False
    assert res_a["calibrated"] is False
    assert res_a["scientifically_validated"] is False
    assert res_a["enumerate_stereoisomers"] is True
    assert res_a["stereoisomer_count"] == 2
    assert len(res_a["isomers"]) == 2
    assert res_a["isomer_smiles"] == sorted(res_a["isomer_smiles"])
    assert res_a["isomer_smiles"] == res_b["isomer_smiles"]
    assert any("[C@H]" in s for s in res_a["isomer_smiles"])
    assert any("[C@@H]" in s for s in res_a["isomer_smiles"])
    for idx, iso in enumerate(res_a["isomers"]):
        assert iso["isomer_index"] == idx
        assert iso["formal_charge"] == -1
        assert iso["stereochemistry_status"] == "specified"
        assert iso["claim_safe"] is False
        assert "[O-]" in iso["isomer_smiles"]
        assert iso["sdf_text"] == res_b["isomers"][idx]["sdf_text"]
        parse_sdf_v2000(iso["sdf_text"], backend="numpy")

    # 2. Assigned stereocenter preserved (S-ibuprofen -> 1 isomer only)
    assigned = prepare_ligand_from_smiles(
        IBUPROFEN_S,
        ph=7.4,
        protonation_policy="ph74_heuristic",
        enumerate_stereoisomers=True,
        max_stereoisomers=8,
    )
    assert assigned["status"] == "ok"
    assert assigned["stereoisomer_count"] == 1
    assert len(assigned["isomers"]) == 1
    assert "[C@@H]" in assigned["isomer_smiles"][0]

    # 3. Unassigned vs assigned E/Z alkene enumeration
    ez_unspec = prepare_ligand_from_smiles(
        "CC=CC",
        ph=7.4,
        protonation_policy="off",
        enumerate_stereoisomers=True,
        max_stereoisomers=8,
    )
    assert ez_unspec["status"] == "ok"
    assert ez_unspec["stereoisomer_count"] == 2
    assert ez_unspec["isomer_smiles"] == ["C/C=C/C", "C/C=C\\C"]

    ez_assigned = prepare_ligand_from_smiles(
        "C/C=C/C",
        ph=7.4,
        protonation_policy="off",
        enumerate_stereoisomers=True,
        max_stereoisomers=8,
    )
    assert ez_assigned["status"] == "ok"
    assert ez_assigned["stereoisomer_count"] == 1
    assert ez_assigned["isomer_smiles"] == ["C/C=C/C"]

    # 4. Mixed assigned + unassigned centers: assigned preserved, unassigned enumerated
    mixed = prepare_ligand_from_smiles(
        "C[C@H](F)C(Cl)C",
        ph=7.4,
        protonation_policy="off",
        enumerate_stereoisomers=True,
        max_stereoisomers=8,
    )
    assert mixed["status"] == "ok"
    assert mixed["stereoisomer_count"] == 2

    # 5. Fail-closed stereoisomer_limit_exceeded (4 centers = 16 > 8)
    exceeded_16 = prepare_ligand_from_smiles(
        "CC(F)C(Cl)C(Br)C(I)C",
        ph=7.4,
        protonation_policy="off",
        enumerate_stereoisomers=True,
        max_stereoisomers=8,
    )
    assert exceeded_16["status"] == "failed"
    assert exceeded_16["error_code"] == "stereoisomer_limit_exceeded"
    assert exceeded_16["claim_safe"] is False
    assert exceeded_16["isomers"] == []

    # 5b. Boundary check: limit=2 succeeds, limit=1 fails closed for racemic ibuprofen
    limit_two = prepare_ligand_from_smiles(
        IBUPROFEN_RACEMIC,
        ph=7.4,
        protonation_policy="ph74_heuristic",
        enumerate_stereoisomers=True,
        max_stereoisomers=2,
    )
    assert limit_two["status"] == "ok"
    assert limit_two["stereoisomer_count"] == 2
    assert len(limit_two["isomer_smiles"]) == 2
    limit_one = prepare_ligand_from_smiles(
        IBUPROFEN_RACEMIC,
        ph=7.4,
        protonation_policy="ph74_heuristic",
        enumerate_stereoisomers=True,
        max_stereoisomers=1,
    )
    assert limit_one["status"] == "failed"
    assert limit_one["error_code"] == "stereoisomer_limit_exceeded"
    assert limit_one["isomers"] == []
    with pytest.raises(ValueError, match="max_stereoisomers"):
        prepare_ligand_from_smiles(
            IBUPROFEN_RACEMIC,
            enumerate_stereoisomers=True,
            max_stereoisomers=65,
        )

    # 6. Massive molecule (25 centers = 2^25) must fail fast without hanging/OOM
    t0 = time.monotonic()
    massive_smiles = "C" + "C(F)" * 25 + "C"
    exceeded_massive = prepare_ligand_from_smiles(
        massive_smiles,
        ph=7.4,
        protonation_policy="off",
        enumerate_stereoisomers=True,
        max_stereoisomers=8,
    )
    elapsed = time.monotonic() - t0
    assert exceeded_massive["status"] == "failed"
    assert exceeded_massive["error_code"] == "stereoisomer_limit_exceeded"
    assert exceeded_massive["claim_safe"] is False
    assert elapsed < 5.0, f"massive stereoisomer limit check took too long: {elapsed:.2f}s"

    # 7. Default enumerate_stereoisomers=False preserves single-record backward compatibility
    default_single = prepare_ligand_from_smiles(
        IBUPROFEN_RACEMIC,
        ph=7.4,
        protonation_policy="ph74_heuristic",
    )
    assert default_single["status"] == "ok"
    assert "isomers" not in default_single
    assert default_single["formal_charge"] == -1
    assert default_single["stereochemistry_status"] == "unspecified_warning"


def test_cli_enumerate_stereoisomers_zero_torch_e2e_and_limit_error(
    tmp_path: Path,
) -> None:
    out_dir = tmp_path / "cli_ibuprofen"
    script = textwrap.dedent(
        """
        import io, json, sys
        sys.modules["torch"] = None
        from betelgeuze_app.cli import main
        buf_out = io.StringIO()
        buf_err = io.StringIO()
        old_out, old_err = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = buf_out, buf_err
        rc = main(sys.argv[1:])
        sys.stdout, sys.stderr = old_out, old_err
        print(json.dumps({
            "rc": rc,
            "stdout": buf_out.getvalue(),
            "stderr": buf_err.getvalue(),
            "torch_entry": repr(sys.modules.get("torch")),
        }))
        """
    )
    completed = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            script,
            "dock",
            "--receptor",
            str(CHARGED_RECEPTOR),
            "--smiles",
            IBUPROFEN_RACEMIC,
            "--prepare-ph",
            "7.4",
            "--protonation-policy",
            "ph74_heuristic",
            "--enumerate-stereoisomers",
            "--max-stereoisomers",
            "8",
            "--out-dir",
            str(out_dir),
            "--top-k",
            "4",
            "--refine",
            "--conformers",
            "1",
            "--ils-exhaustiveness",
            "2",
            "--ils-n-polish",
            "4",
            "--ils-thread-count",
            "1",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    probe = json.loads(completed.stdout.strip().splitlines()[-1])
    assert probe["rc"] == 0, probe["stderr"]
    assert probe["torch_entry"] == "None"
    payload = json.loads(probe["stdout"])
    assert payload["status"] == "ok", payload
    assert payload["claim_safe"] is False
    assert payload["enumerate_stereoisomers"] is True
    assert payload["stereoisomers"]["count"] == 2
    assert payload["outputs"]["top_poses_sdf"] == "top_poses.sdf"
    assert payload["outputs"]["isomer_summary_csv"] == "isomer_summary.csv"

    # Verify summary.json
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["stereoisomers"]["count"] == 2
    assert summary["outputs"]["isomer_summary_csv"] == "isomer_summary.csv"
    assert summary["claim_safe"] is False

    # Verify isomer_summary.csv
    csv_path = out_dir / "isomer_summary.csv"
    assert csv_path.is_file()
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    assert len(rows) == 2
    assert [row["isomer_index"] for row in rows] == ["0", "1"]
    assert all(row["status"] == "ok" for row in rows)
    assert all(row["formal_charge"] == "-1" for row in rows)
    assert all(row["claim_safe"] == "false" for row in rows)
    assert all(math.isfinite(float(row["best_score"])) for row in rows)

    # Verify unified top_poses.sdf tags AND true 3D chirality via RDKit re-parse
    sdf_path = out_dir / "top_poses.sdf"
    assert sdf_path.is_file()
    mols = list(Chem.SDMolSupplier(str(sdf_path), removeHs=False))
    assert len(mols) >= 2
    assert all(m is not None for m in mols)
    seen_indices: set[str] = set()
    seen_smiles: set[str] = set()
    for rank_idx, mol in enumerate(mols, start=1):
        assert mol.GetProp("BETELGEUZE_RANK") == str(rank_idx)
        assert mol.GetProp("BETELGEUZE_CLAIM_SAFE") == "false"
        iso_idx = mol.GetProp("BETELGEUZE_ISOMER_INDEX")
        iso_smi = mol.GetProp("BETELGEUZE_ISOMER_SMILES")
        seen_indices.add(iso_idx)
        seen_smiles.add(iso_smi)
        # Re-perceive 3D chirality from exported SDF coordinates
        mol_copy = Chem.Mol(mol)
        Chem.AssignStereochemistryFrom3D(mol_copy)
        perceived = Chem.MolToSmiles(
            Chem.RemoveHs(mol_copy), isomericSmiles=True, canonical=True
        )
        assert perceived == iso_smi, (
            f"3D chirality mismatch for rank {rank_idx}: perceived={perceived!r} != tag={iso_smi!r}"
        )
    assert seen_indices == {"0", "1"}
    assert any("[C@H]" in s for s in seen_smiles)
    assert any("[C@@H]" in s for s in seen_smiles)

    # Verify CLI fails closed with non-zero exit code on stereoisomer_limit_exceeded
    fail_out = tmp_path / "cli_limit_fail"
    failed = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            script,
            "dock",
            "--receptor",
            str(CHARGED_RECEPTOR),
            "--smiles",
            "CC(F)C(Cl)C(Br)C(I)C",
            "--prepare-ph",
            "7.4",
            "--protonation-policy",
            "ph74_heuristic",
            "--enumerate-stereoisomers",
            "--max-stereoisomers",
            "8",
            "--out-dir",
            str(fail_out),
            "--top-k",
            "2",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert failed.returncode == 0
    fail_probe = json.loads(failed.stdout.strip().splitlines()[-1])
    assert fail_probe["rc"] != 0
    err_payload = json.loads(fail_probe["stderr"])
    assert err_payload["code"] == "stereoisomer_limit_exceeded"


def test_api_auth_single_job_batch_and_limit_exceeded_e2e(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = "step9-w2-secret-test-token"
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "1")
    monkeypatch.setenv("PRODUCT_API_TOKEN", token)
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    monkeypatch.setenv("PRODUCT_API_METRICS_ENABLED", "1")

    auth_headers = {"Authorization": f"Bearer {token}"}
    receptor_text = CHARGED_RECEPTOR.read_text(encoding="utf-8")
    base_payload = {
        "receptor": {"filename": "charged_heavy.pdb", "content": receptor_text},
        "ligand_smiles": IBUPROFEN_RACEMIC,
        "prepare_ph": 7.4,
        "protonation_policy": "ph74_heuristic",
        "enumerate_stereoisomers": True,
        "max_stereoisomers": 8,
        "top_k": 4,
        "refine": True,
        "max_conformers": 1,
    }

    app = create_app(work_dir=tmp_path)
    with TestClient(app) as client:
        # Health probe remains open
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["claim_safe"] is False
        assert health.json()["smiles_prep_policy"]["enumerate_stereoisomers_supported"] is True

        # Unauthenticated requests rejected with 401
        assert client.post("/api/v1/docking/jobs", json=base_payload).status_code == 401
        assert client.get("/api/v1/docking/jobs").status_code == 401
        assert (
            client.get(
                "/api/v1/docking/jobs",
                headers={"Authorization": "Bearer wrong-token"},
            ).status_code
            == 401
        )

        # Authenticated request succeeds
        assert client.get("/api/v1/docking/jobs", headers=auth_headers).status_code == 200

        # Fail-closed stereoisomer_limit_exceeded -> HTTP 400 with zero partial jobs
        bad_single = client.post(
            "/api/v1/docking/jobs",
            headers=auth_headers,
            json={**base_payload, "ligand_smiles": "CC(F)C(Cl)C(Br)C(I)C"},
        )
        assert bad_single.status_code == 400, bad_single.text
        assert bad_single.json()["error_code"] == "stereoisomer_limit_exceeded"
        assert client.get("/api/v1/docking/jobs", headers=auth_headers).json()["jobs"] == []

        # Fail-closed batch stereoisomer_limit_exceeded -> HTTP 400 with zero partial jobs/batches
        bad_batch = client.post(
            "/api/v1/docking/batches",
            headers=auth_headers,
            json={
                "receptor": {"filename": "charged_heavy.pdb", "content": receptor_text},
                "ligand_smiles": [IBUPROFEN_RACEMIC, "CC(F)C(Cl)C(Br)C(I)C"],
                "prepare_ph": 7.4,
                "protonation_policy": "ph74_heuristic",
                "enumerate_stereoisomers": True,
                "max_stereoisomers": 8,
                "top_k": 2,
                "refine": False,
                "max_conformers": 1,
            },
        )
        assert bad_batch.status_code == 400, bad_batch.text
        assert bad_batch.json()["error_code"] == "stereoisomer_limit_exceeded"
        assert client.get("/api/v1/docking/jobs", headers=auth_headers).json()["jobs"] == []
        assert client.get("/api/v1/docking/batches", headers=auth_headers).json()["batches"] == []

        # Real single job E2E with refine=True and racemic ibuprofen
        submitted = client.post(
            "/api/v1/docking/jobs",
            headers=auth_headers,
            json=base_payload,
        )
        assert submitted.status_code == 202, submitted.text
        sub_json = submitted.json()
        job_id = sub_json["job_id"]
        assert sub_json["enumerate_stereoisomers"] is True
        assert sub_json["stereoisomer_count"] == 2
        assert sub_json["claim_safe"] is False

        deadline = time.monotonic() + 180.0
        job = sub_json
        while time.monotonic() < deadline:
            resp = client.get(f"/api/v1/docking/jobs/{job_id}", headers=auth_headers)
            assert resp.status_code == 200
            job = resp.json()
            if job.get("progress", {}).get("terminal"):
                break
            time.sleep(0.05)
        assert job["status"] == "succeeded", job.get("error")
        assert job["claim_safe"] is False
        assert job["stereoisomer_count"] == 2
        assert job["stereoisomers"]["count"] == 2
        assert {"top_poses.sdf", "summary.json", "isomer_summary.csv"} <= set(job["artifacts"])

        # Download unified top_poses.sdf & isomer_summary.csv
        sdf_resp = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.sdf",
            headers=auth_headers,
        )
        assert sdf_resp.status_code == 200
        assert "chemical/x-mdl-sdfile" in sdf_resp.headers.get("content-type", "")
        sdf_file = tmp_path / "downloaded_top_poses.sdf"
        sdf_file.write_bytes(sdf_resp.content)
        mols = list(Chem.SDMolSupplier(str(sdf_file), removeHs=False))
        assert len(mols) >= 2
        iso_indices = {m.GetProp("BETELGEUZE_ISOMER_INDEX") for m in mols}
        iso_smiles = {m.GetProp("BETELGEUZE_ISOMER_SMILES") for m in mols}
        assert iso_indices == {"0", "1"}
        assert any("[C@H]" in s for s in iso_smiles)
        assert any("[C@@H]" in s for s in iso_smiles)

        csv_resp = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/isomer_summary.csv",
            headers=auth_headers,
        )
        assert csv_resp.status_code == 200
        assert "text/csv" in csv_resp.headers.get("content-type", "")
        csv_rows = list(csv.DictReader(io.StringIO(csv_resp.text)))
        assert len(csv_rows) == 2
        assert [row["isomer_index"] for row in csv_rows] == ["0", "1"]
        assert {row["isomer_smiles"] for row in csv_rows} == iso_smiles

        # Batch API E2E with enumerate_stereoisomers=True (racemic ibuprofen + achiral aspirin)
        batch_resp = client.post(
            "/api/v1/docking/batches",
            headers=auth_headers,
            json={
                "receptor": {
                    "filename": "asg_heavy.pdb",
                    "content": ASG_RECEPTOR.read_text(encoding="utf-8"),
                },
                "ligand_smiles": [IBUPROFEN_RACEMIC, ASPIRIN],
                "prepare_ph": 7.4,
                "protonation_policy": "ph74_heuristic",
                "enumerate_stereoisomers": True,
                "max_stereoisomers": 8,
                "top_k": 2,
                "refine": False,
                "max_conformers": 1,
            },
        )
        assert batch_resp.status_code == 202, batch_resp.text
        batch_data = batch_resp.json()
        assert batch_data["count"] == 2
        assert batch_data["jobs"][0]["stereoisomer_count"] == 2
        assert batch_data["jobs"][1]["stereoisomer_count"] == 1
        batch_id = batch_data["batch_id"]
        deadline = time.monotonic() + 180.0
        final_batch = batch_data
        while time.monotonic() < deadline:
            batches = client.get("/api/v1/docking/batches", headers=auth_headers).json()["batches"]
            final_batch = next(b for b in batches if b["batch_id"] == batch_id)
            if final_batch["status"] in {"succeeded", "failed", "partial_failed", "cancelled"}:
                break
            time.sleep(0.05)
        assert final_batch["status"] == "succeeded", final_batch
        assert final_batch["jobs"][0]["stereoisomers"]["count"] == 2
        assert final_batch["jobs"][1]["stereoisomers"]["count"] == 1
        assert "isomer_summary.csv" in final_batch["jobs"][0]["artifacts"]


def test_dockerfile_portable_rust_target_cpu_arg_and_pip_check() -> None:
    dockerfile = (ROOT / "Dockerfile.product").read_text(encoding="utf-8")
    assert 'ARG RUST_TARGET_CPU=""' in dockerfile
    assert "-C target-cpu=${RUST_TARGET_CPU}" in dockerfile
    assert "-C target-cpu=x86-64" in dockerfile
    assert "-C target-cpu=native" not in dockerfile
    assert "python -m pip check" in dockerfile

    script = (ROOT / "scripts" / "verify_product_docker_e2e.sh").read_text(
        encoding="utf-8"
    )
    for token in (
        "PRODUCT_API_AUTH_REQUIRED=1",
        "Authorization",
        "Bearer ",
        "expected 401",
        "IBUPROFEN_RACEMIC_SMILES = \"CC(C)Cc1ccc(C(C)C(=O)O)cc1\"",
        '"enumerate_stereoisomers": True',
        '"prepare_ph": 7.4',
        '"refine": True',
        "charged_heavy.pdb",
        "BETELGEUZE_ISOMER_INDEX",
        "BETELGEUZE_ISOMER_SMILES",
        "isomer_summary.csv",
        "top_poses.sdf",
        "python -m pip check",
        "find_spec('torch') is None",
    ):
        assert token in script, token


def test_pipeline_direct_ligand_smiles_stereoisomer_enumeration(tmp_path: Path) -> None:
    from betelgeuze_app.docking_pipeline import run_docking_pipeline

    out_dir = tmp_path / "direct_pipeline"
    result = run_docking_pipeline(
        receptor_path=CHARGED_RECEPTOR,
        ligand_path=None,
        out_dir=out_dir,
        top_k=2,
        refine=False,
        max_conformers=1,
        ils_exhaustiveness=1,
        ils_n_polish=1,
        ils_thread_count=1,
        enumerate_stereoisomers=True,
        max_stereoisomers=8,
        ligand_smiles=IBUPROFEN_RACEMIC,
        prepare_ph=7.4,
        protonation_policy="ph74_heuristic",
    )
    assert result["status"] == "ok", result.get("error")
    assert result["claim_safe"] is False
    assert result["enumerate_stereoisomers"] is True
    assert result["stereoisomer_count"] == 2
    assert result["stereoisomers"]["count"] == 2
    assert result["outputs"]["top_poses_sdf"] == "top_poses.sdf"
    assert result["outputs"]["isomer_summary_csv"] == "isomer_summary.csv"
    assert result["outputs"]["top_poses_pdb"] == "top_poses.pdb"
    assert (out_dir / "top_poses.sdf").is_file()
    assert (out_dir / "isomer_summary.csv").is_file()
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["stereoisomer_count"] == 2
    assert summary["stereoisomers"]["isomer_smiles"] == sorted(
        summary["stereoisomers"]["isomer_smiles"]
    )
    sdf_text = (out_dir / "top_poses.sdf").read_text(encoding="utf-8")
    assert sdf_text.count("BETELGEUZE_ISOMER_INDEX") == 2
    assert sdf_text.count("BETELGEUZE_ISOMER_SMILES") == 2
    pdb_text = (out_dir / "top_poses.pdb").read_text(encoding="utf-8")
    remark_ranks = [
        line.split("RANK", 1)[1].split("SCORE", 1)[0].strip()
        for line in pdb_text.splitlines()
        if "REMARK    RANK" in line
    ]
    assert remark_ranks == ["1", "2"]

    failed = run_docking_pipeline(
        receptor_path=CHARGED_RECEPTOR,
        ligand_path=None,
        out_dir=tmp_path / "direct_limit",
        top_k=2,
        refine=False,
        max_conformers=1,
        enumerate_stereoisomers=True,
        max_stereoisomers=4,
        ligand_smiles="CC(F)C(Cl)C(Br)C(I)C",
        prepare_ph=7.4,
        protonation_policy="ph74_heuristic",
    )
    assert failed["status"] == "failed"
    assert failed["error_code"] == "stereoisomer_limit_exceeded"
