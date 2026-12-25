"""Step 9 Wave C (W2): GPU HIP ILS direct batch launch and flex_residues contract."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import sys
import time
import types
from typing import Any

from fastapi.testclient import TestClient
import numpy as np
import pytest

import api.commercial_app as commercial_app
from api.commercial_app import create_app
from betelgeuze_app import docking_pipeline as dp

ROOT = Path(__file__).resolve().parents[2]
ASG_RECEPTOR = ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb"
CHARGED_RECEPTOR = (
    ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "charged_heavy.pdb"
)
ETHANOL_SDF = (
    ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "ethanol_explicit.sdf"
)
HIP_ILS_MODULE = "betelgeuze_engine_v2.docking.hip_ils_provider"
POCKET = {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]}

TWENTY_SMILES = [
    "CCO",
    "CCN",
    "CCC",
    "CCCC",
    "CCCCC",
    "CC(=O)O",
    "CC(=O)N",
    "CC(=O)C",
    "CCS",
    "CCCl",
    "CCBr",
    "CCOC",
    "CCNC",
    "CC#N",
    "C1CC1",
    "C1CCOC1",
    "c1ccccc1",
    "c1ccncc1",
    "CC(C)O",
    "CC(C)N",
]


def _set_api_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")


def _provider_probe(
    *,
    available: bool = True,
    fail_closed: bool = False,
    batch_entrypoint: bool = True,
    single_entrypoint: bool = True,
) -> dict[str, Any]:
    return {
        "available": available,
        "fail_closed": fail_closed,
        "backend_status": "available" if available else "fail_closed_stub",
        "error_code": None if available else "hip_ils_provider_library_unset",
        "error": None if available else "provider unavailable",
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "qualified_gpu_arch": "gfx1030",
        "qualified_rocm_release": "6.0.2",
        "metal_coordination_supported": False,
        "keep_binding_waters_supported": False,
        "flex_residues_supported": False,
        "max_batch_workgroups": 4096,
        "max_batch_ligands": 256,
        "max_walkers_per_ligand": 256,
        "max_n_polish": 256,
        "max_atoms": 256,
        "fallback_to_cpu": False,
        "no_cpu_fallback": True,
        "torch_imported": False,
        "library_path": "/opt/hip/libhip_ils_provider.so",
    }


def _install_mock_provider(
    monkeypatch: pytest.MonkeyPatch,
    *,
    available: bool = True,
    fail_closed: bool = False,
    batch_entrypoint: bool = True,
    single_entrypoint: bool = True,
) -> tuple[types.ModuleType, list[dict[str, Any]], list[dict[str, Any]]]:
    batch_calls: list[dict[str, Any]] = []
    single_calls: list[dict[str, Any]] = []
    module = types.ModuleType(HIP_ILS_MODULE)
    probe = _provider_probe(
        available=available,
        fail_closed=fail_closed,
        batch_entrypoint=batch_entrypoint,
        single_entrypoint=single_entrypoint,
    )

    def module_probe() -> dict[str, Any]:
        return dict(probe)

    def is_available() -> bool:
        return bool(probe["available"])

    module.probe = module_probe  # type: ignore[attr-defined]
    module.is_available = is_available  # type: ignore[attr-defined]

    if single_entrypoint:

        def run_hip_ils_docking(*args: Any, **kwargs: Any) -> Any:
            single_calls.append({"args": args, "kwargs": dict(kwargs)})
            raise AssertionError(
                "per-job single hip_ils entrypoint must not be called for "
                "GPU direct batch mode"
            )

        module.run_hip_ils_docking = run_hip_ils_docking  # type: ignore[attr-defined]

    if batch_entrypoint:

        def run_hip_ils_docking_batch(
            cases: list[dict[str, Any]], **kwargs: Any
        ) -> list[dict[str, Any]]:
            batch_calls.append(
                {
                    "case_ids": [str(case["case_id"]) for case in cases],
                    "case_count": len(cases),
                    "kwargs": dict(kwargs),
                }
            )
            results: list[dict[str, Any]] = []
            for case in cases:
                ref = np.asarray(case["ref_coords"], dtype=np.float64)
                coords = np.ascontiguousarray(
                    ref + np.array([0.1, 0.0, 0.0], dtype=np.float64)
                )
                terms = dict(
                    case["scorer_v2_session"].score_terms(
                        coords, soft_core=False
                    )
                )
                results.append(
                    {
                        "grid_build_ms": 1.0,
                        "grid_cache_hit": True,
                        "grid_precision": "f32",
                        "ils_mc_bfgs_ms": 1.0,
                        "exact_polish_ms": 1.0,
                        "grid_dims": [10, 10, 10],
                        "grid_n_lig_types": 3,
                        "n_rot": 0,
                        "exhaustiveness": int(
                            kwargs.get("exhaustiveness", 16)
                        ),
                        "mc_steps_per_worker": 0,
                        "total_mc_evals": None,
                        "thread_count": int(kwargs.get("thread_count", 4)),
                        "poses": [
                            {
                                "index": 0,
                                "coordinates": coords,
                                "translation": [0.1, 0.0, 0.0],
                                "quaternion": [1.0, 0.0, 0.0, 0.0],
                                "torsions": [],
                                "grid_energy": -2.0,
                                "worker_id": 0,
                                "step_id": 0,
                                "polish_evals": 1,
                                "score_terms": terms,
                                "total_score": float(
                                    terms.get(
                                        "total_score",
                                        terms.get("score", 0.0),
                                    )
                                ),
                            }
                        ],
                        "backend": "hip_ils",
                        "gpu_timings_ms": {"launch_count": 1},
                        "claim_safe": False,
                        "calibrated": False,
                        "scientifically_validated": False,
                    }
                )
            return results

        module.run_hip_ils_docking_batch = run_hip_ils_docking_batch  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, HIP_ILS_MODULE, module)
    return module, batch_calls, single_calls


def _wait_batch_terminal(
    client: TestClient, batch_id: str, timeout: float = 60.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    payload: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = client.get("/api/v1/docking/batches")
        assert response.status_code == 200, response.text
        batches = response.json()["batches"]
        payload = next(
            (item for item in batches if item["batch_id"] == batch_id), {}
        )
        assert payload, f"batch {batch_id} missing from list"
        if payload["jobs"] and all(
            job["progress"]["terminal"] for job in payload["jobs"]
        ):
            return payload
        time.sleep(0.02)
    raise AssertionError(f"batch {batch_id} did not terminate: {payload!r}")


def test_batch_api_hip_ils_direct_gpu_batch_single_launch_20_ligands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    _module, batch_calls, single_calls = _install_mock_provider(monkeypatch)
    receptor_text = ASG_RECEPTOR.read_text(encoding="utf-8")
    app = create_app(work_dir=tmp_path / "api")
    with TestClient(app) as client:
        payload = {
            "receptor": {"filename": "asg_heavy.pdb", "content": receptor_text},
            "ligand_smiles": list(TWENTY_SMILES),
            "search_backend": "hip_ils",
            "grid_precision": "f32",
            "pocket": POCKET,
            "top_k": 1,
            "refine": False,
            "max_conformers": 1,
            "rescorer": "off",
        }
        response = client.post("/api/v1/docking/batches", json=payload)
        assert response.status_code == 202, response.text
        submitted = response.json()
        batch_id = submitted["batch_id"]
        assert submitted["search_backend"] == "hip_ils"
        assert submitted["count"] == 20
        batch = _wait_batch_terminal(client, batch_id)
        assert batch["status"] == "succeeded", batch
        assert batch["count"] == 20
        assert len(batch["jobs"]) == 20
        assert all(job["status"] == "succeeded" for job in batch["jobs"])
        assert all(job["search_backend"] == "hip_ils" for job in batch["jobs"])
        assert all(job["claim_safe"] is False for job in batch["jobs"])
        # Provider batch entrypoint launched exactly once for 20 ligands x e16
        # (320 workgroups <= 4096) and the per-job single entrypoint was never
        # called.
        assert len(batch_calls) == 1, batch_calls
        assert batch_calls[0]["case_count"] == 20
        assert single_calls == []
        assert batch["hip_ils_batch_launch_count"] == 1
        assert batch["hip_ils_provider_batch"]["launch_count"] == 1
        assert batch["hip_ils_provider_batch"]["case_count"] == 20
        assert batch["hip_ils_provider_batch"]["max_batch_workgroups"] == 4096
        assert batch["grid_cache_hits"] == 20
        assert batch["grid_cache_misses"] == 0
        assert batch["grid_cache_hit_rate"] == pytest.approx(1.0)
        metadata = json.loads(
            (tmp_path / "api" / "batches" / f"{batch_id}.json").read_text(
                encoding="utf-8"
            )
        )
        assert metadata["hip_ils_batch_launch_count"] == 1
        assert metadata["hip_ils_provider_batch"]["case_count"] == 20
        assert metadata["search_backend"] == "hip_ils"
        for job in batch["jobs"]:
            job_id = job["job_id"]
            for artifact in (
                "top_poses.sdf",
                "summary.json",
                "top_poses.json",
                "top_poses.pdb",
                "receipt.json",
                "preparation.json",
                "prepared_ligand.sdf",
            ):
                assert artifact in job["artifacts"], (job_id, artifact)
            summary_response = client.get(
                f"/api/v1/docking/jobs/{job_id}/artifacts/summary.json"
            )
            assert summary_response.status_code == 200
            summary = summary_response.json()
            assert summary["status"] == "ok"
            assert summary["claim_safe"] is False
            assert summary["search_backend"] == "hip_ils"
            assert summary["outputs"]["top_poses_sdf"] == "top_poses.sdf"
            assert summary["search"]["provider_batch"]["launch_count"] == 1
            sdf_response = client.get(
                f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.sdf"
            )
            assert sdf_response.status_code == 200
            text = sdf_response.text
            assert "V2000" in text
            assert "M  END" in text
            assert text.rstrip().endswith("$$$$")
            for flag in (
                "claim_safe",
                "calibrated",
                "scientifically_validated",
                "scientific_validity_green",
                "product_qualified",
            ):
                assert job.get(flag) is False, (job_id, flag, job.get(flag))


@pytest.mark.parametrize("provider_mode", ["unavailable", "missing_batch_entrypoint"])
def test_batch_api_hip_ils_unavailable_fails_closed_zero_jobs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider_mode: str,
) -> None:
    _set_api_env(monkeypatch)
    if provider_mode == "unavailable":
        _install_mock_provider(
            monkeypatch,
            available=False,
            fail_closed=True,
            batch_entrypoint=False,
            single_entrypoint=False,
        )
    else:
        _install_mock_provider(
            monkeypatch,
            available=True,
            fail_closed=False,
            batch_entrypoint=False,
            single_entrypoint=True,
        )
    receptor_text = ASG_RECEPTOR.read_text(encoding="utf-8")
    work_dir = tmp_path / "api"
    app = create_app(work_dir=work_dir)
    with TestClient(app) as client:
        payload = {
            "receptor": {"filename": "asg_heavy.pdb", "content": receptor_text},
            "ligand_smiles": ["CCO", "CCN"],
            "search_backend": "hip_ils",
            "grid_precision": "f32",
            "pocket": POCKET,
            "top_k": 1,
            "refine": False,
            "max_conformers": 1,
            "rescorer": "off",
        }
        response = client.post("/api/v1/docking/batches", json=payload)
        assert response.status_code == 400, response.text
        body = response.json()
        assert body["error_code"] == "hip_ils_unavailable"
        assert "no cpu fallback" in body["detail"].lower()
        assert client.get("/api/v1/docking/jobs").json()["jobs"] == []
        assert client.get("/api/v1/docking/batches").json()["batches"] == []
        assert not (work_dir / "jobs").exists() or not any(
            (work_dir / "jobs").iterdir()
        )
        assert not (work_dir / "batches").exists() or not any(
            (work_dir / "batches").iterdir()
        )


def test_batch_api_hip_ils_direct_default_precision_uses_provider_f32(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    _module, batch_calls, single_calls = _install_mock_provider(monkeypatch)
    receptor_text = ASG_RECEPTOR.read_text(encoding="utf-8")
    app = create_app(work_dir=tmp_path / "api-default-precision")
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {
                    "filename": "asg_heavy.pdb",
                    "content": receptor_text,
                },
                "ligand_smiles": ["CCO", "CCN"],
                "search_backend": "hip_ils",
                "pocket": POCKET,
                "top_k": 1,
                "refine": False,
                "max_conformers": 1,
                "rescorer": "off",
            },
        )
        assert response.status_code == 202, response.text
        batch_id = response.json()["batch_id"]
        batch = _wait_batch_terminal(client, batch_id)
        assert batch["status"] == "succeeded", batch
        assert batch_calls and len(batch_calls) == 1
        assert batch_calls[0]["case_count"] == 2
        assert batch_calls[0]["kwargs"]["grid_precision"] == "f32"
        assert single_calls == []
        assert batch["grid_precision"] == "f32"
        assert all(job["grid_precision"] == "f32" for job in batch["jobs"])


@pytest.mark.parametrize(
    ("extra", "expected_error"),
    [
        ({"metal_coordination": True}, "hip_ils_unsupported_physics"),
        ({"keep_binding_waters": True}, "hip_ils_unsupported_physics"),
        ({"flex_residues": ["A:1"]}, "hip_ils_unsupported_physics"),
    ],
)
def test_batch_api_hip_ils_physics_combinations_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    extra: dict[str, Any],
    expected_error: str,
) -> None:
    _set_api_env(monkeypatch)
    molecule, batch_calls, single_calls = _install_mock_provider(monkeypatch)
    receptor_text = ASG_RECEPTOR.read_text(encoding="utf-8")
    app = create_app(work_dir=tmp_path / "api")
    with TestClient(app) as client:
        payload = {
            "receptor": {"filename": "asg_heavy.pdb", "content": receptor_text},
            "ligand_smiles": ["CCO", "CCN"],
            "search_backend": "hip_ils",
            "grid_precision": "f32",
            "pocket": POCKET,
            "top_k": 1,
            "refine": False,
            "max_conformers": 1,
            "rescorer": "off",
            **extra,
        }
        response = client.post("/api/v1/docking/batches", json=payload)
        assert response.status_code == 400, response.text
        body = response.json()
        assert body["error_code"] == expected_error
        assert "fail-closed" in body["detail"].lower()
        assert client.get("/api/v1/docking/jobs").json()["jobs"] == []
        assert batch_calls == []
        assert single_calls == []
        # The feature probe itself also exposes the false capability flags.
        probe = molecule.probe()
        assert probe["metal_coordination_supported"] is False
        assert probe["keep_binding_waters_supported"] is False
        assert probe["flex_residues_supported"] is False
        assert probe["no_cpu_fallback"] is True
        assert probe["fallback_to_cpu"] is False


@pytest.mark.parametrize(
    ("flex_residues", "expected_code"),
    [
        (["bad"], "flex_residues_invalid"),
        (["A:"], "flex_residues_invalid"),
        (["A:abc"], "flex_residues_invalid"),
        (["A:1:2"], "flex_residues_invalid"),
        ([""], "flex_residues_invalid"),
        (["A:1", "A:2", "A:3", "A:4", "A:5"], "flex_residues_invalid"),
        (["A:999"], "flex_residues_invalid"),
        (["A:1"], "flex_residues_invalid"),  # ALA is fail-closed
        (["A:6"], "flex_residues_invalid"),  # GLY is fail-closed
        (["A:2", "A:2"], "flex_residues_invalid"),  # duplicate
    ],
)
def test_flex_residues_api_validation_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    flex_residues: list[str],
    expected_code: str,
) -> None:
    _set_api_env(monkeypatch)
    seen: list[dict[str, Any]] = []

    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        seen.append(dict(kwargs))
        (out_dir / "summary.json").write_text(
            json.dumps({"status": "ok", "claim_safe": False, "ranking": []})
        )
        return {"status": "ok", "claim_safe": False, "ranking": []}

    receptor_bytes = CHARGED_RECEPTOR.read_bytes()
    ligand_sdf = ETHANOL_SDF.read_text(encoding="utf-8")
    app = create_app(work_dir=tmp_path / "api", executor=executor)
    with TestClient(app) as client:
        payload = {
            "receptor": {
                "filename": "charged_heavy.pdb",
                "content": receptor_bytes.decode("utf-8"),
            },
            "ligand": {"filename": "ethanol.sdf", "content": ligand_sdf},
            "pocket": POCKET,
            "top_k": 1,
            "refine": False,
            "max_conformers": 1,
            "flex_residues": flex_residues,
        }
        single = client.post("/api/v1/docking/jobs", json=payload)
        assert single.status_code == 400, single.text
        single_body = single.json()
        assert single_body["error_code"] == expected_code
        assert client.get("/api/v1/docking/jobs").json()["jobs"] == []

        batch_payload = {
            "receptor": payload["receptor"],
            "ligand_smiles": ["CCO", "CCN"],
            "pocket": POCKET,
            "top_k": 1,
            "refine": False,
            "max_conformers": 1,
            "rescorer": "off",
            "flex_residues": flex_residues,
        }
        batch = client.post("/api/v1/docking/batches", json=batch_payload)
        assert batch.status_code == 400, batch.text
        batch_body = batch.json()
        assert batch_body["error_code"] == expected_code
        assert client.get("/api/v1/docking/batches").json()["batches"] == []
        assert seen == []


def test_flex_residues_wrong_type_and_api_supported_hook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    receptor_text = CHARGED_RECEPTOR.read_text(encoding="utf-8")
    ligand_text = ETHANOL_SDF.read_text(encoding="utf-8")
    seen: list[dict[str, Any]] = []

    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        seen.append(dict(kwargs))
        summary = {
            "status": "ok",
            "claim_safe": False,
            "flex_residues": list(kwargs.get("flex_residues") or []),
            "ranking": [],
            "outputs": {"summary": "summary.json"},
        }
        (out_dir / "summary.json").write_text(json.dumps(summary))
        return summary

    app = create_app(work_dir=tmp_path / "api", executor=executor)
    with TestClient(app) as client:
        wrong_type = client.post(
            "/api/v1/docking/jobs",
            json={
                "receptor": {
                    "filename": "charged_heavy.pdb",
                    "content": receptor_text,
                },
                "ligand": {"filename": "ethanol.sdf", "content": ligand_text},
                "pocket": POCKET,
                "flex_residues": "A:1,A:2",
            },
        )
        assert wrong_type.status_code == 400, wrong_type.text
        assert wrong_type.json()["error_code"] == "flex_residues_invalid"
        assert seen == []

    # Real w1 flex capability probe: config field + flex_sidechains module API
    # + ScorerV2Session.joint_refine_poses are all available on merged main.
    support = dp.flex_residues_option_support()
    assert support["supported"] is True
    assert support["config_field"] == "flex_residues"
    assert support["module_supported"] is True
    assert support["session_joint_refine"] is True

    app_supported = create_app(work_dir=tmp_path / "api-supported", executor=executor)
    with TestClient(app_supported) as client:
        response = client.post(
            "/api/v1/docking/jobs",
            json={
                "receptor": {
                    "filename": "charged_heavy.pdb",
                    "content": receptor_text,
                },
                "ligand": {"filename": "ethanol.sdf", "content": ligand_text},
                "pocket": POCKET,
                "top_k": 1,
                "refine": False,
                "max_conformers": 1,
                "flex_residues": [" A:2 ", "A:3"],
            },
        )
        assert response.status_code == 202, response.text
        submitted = response.json()
        assert submitted["flex_residues"] == ["A:2", "A:3"]
        assert submitted["options"]["flex_residues"] == ["A:2", "A:3"]
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            job = client.get(
                f"/api/v1/docking/jobs/{submitted['job_id']}"
            ).json()
            if job["progress"]["terminal"]:
                break
            time.sleep(0.02)
        assert job["status"] == "succeeded"
        assert seen and seen[-1]["flex_residues"] == ["A:2", "A:3"]
        assert job["summary"]["flex_residues"] == ["A:2", "A:3"]
        metadata = json.loads(
            (
                tmp_path
                / "api-supported"
                / "jobs"
                / submitted["job_id"]
                / "request.json"
            ).read_text(encoding="utf-8")
        ) if (
            tmp_path
            / "api-supported"
            / "jobs"
            / submitted["job_id"]
            / "request.json"
        ).is_file() else {}
        if metadata:
            assert metadata["options"]["flex_residues"] == ["A:2", "A:3"]


def test_pipeline_flex_residues_contract_and_supported_hook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fast_kwargs: dict[str, Any] = {
        "top_k": 1,
        "refine": False,
        "max_conformers": 1,
        "scorer_version": "v2",
        "search_engine": "ils",
        "ils_exhaustiveness": 1,
        "ils_mc_steps": 1,
        "ils_n_polish": 1,
        "ils_thread_count": 1,
    }
    default_result = dp.run_docking_pipeline(
        CHARGED_RECEPTOR,
        ETHANOL_SDF,
        tmp_path / "default",
        pocket=POCKET,
        **fast_kwargs,
    )
    assert default_result["status"] == "ok", default_result.get("error")
    assert "flex_residues" not in default_result
    assert (
        "flex_residues"
        not in json.loads(
            (tmp_path / "default" / "summary.json").read_text(encoding="utf-8")
        )
    )

    for name, flex, expected_code in (
        ("nonexistent", ["A:999"], "flex_residues_invalid"),
        ("malformed", ["A:one"], "flex_residues_invalid"),
        ("ala-fail-closed", ["A:1"], "flex_residues_invalid"),
        ("gly-fail-closed", ["A:6"], "flex_residues_invalid"),
        ("duplicate", ["A:2", "A:2"], "flex_residues_invalid"),
        (
            "over-limit",
            ["A:1", "A:2", "A:3", "A:4", "A:5"],
            "flex_residues_invalid",
        ),
    ):
        result = dp.run_docking_pipeline(
            CHARGED_RECEPTOR,
            ETHANOL_SDF,
            tmp_path / name,
            pocket=POCKET,
            flex_residues=flex,
            **fast_kwargs,
        )
        assert result["status"] == "failed", (name, result)
        assert result["error_code"] == expected_code, (name, result)
        assert "fail-closed" in str(result["error"]).lower()

    hip_flex = dp.run_docking_pipeline(
        CHARGED_RECEPTOR,
        ETHANOL_SDF,
        tmp_path / "hip-flex",
        pocket=POCKET,
        flex_residues=["A:2"],
        search_backend="hip_ils",
        **fast_kwargs,
    )
    assert hip_flex["status"] == "failed"
    assert hip_flex["error_code"] == "hip_ils_unsupported_physics"

    supported = dp.run_docking_pipeline(
        CHARGED_RECEPTOR,
        ETHANOL_SDF,
        tmp_path / "supported",
        pocket=POCKET,
        flex_residues=["A:2"],
        **fast_kwargs,
    )
    assert supported["status"] == "ok", supported.get("error")
    assert supported["flex_residues"] == ["A:2"]
    assert supported["claim_safe"] is False
    assert supported["flex_sidechains"]["enabled"] is True
    assert supported["flex_sidechains"]["requested"] == ["A:2"]
    assert supported["flex_sidechains"]["residues"][0]["key"] == "A:2"
    assert supported["flex_sidechains"]["residues"][0]["chi_count"] == 4
    refinement = supported["flex_refinement"]
    assert refinement["enabled"] is True
    assert refinement["flex_residues"] == ["A:2"]
    assert refinement["flex_atom_indices"]
    assert refinement["poses_refined"] >= 1
    geometry = supported["geometry_validation"]
    assert geometry["max_bond_length_deviation_angstrom"] < 1.0e-6
    assert geometry["max_bond_angle_deviation_degrees"] < 1.0e-4
    assert (
        geometry["max_chirality_signed_volume_deviation_angstrom3"]
        < 1.0e-6
    )
    assert supported["flex_geometry_validation"] == geometry
    assert len(supported["chi_angles"]) == 4
    assert len(supported["chi_angles_by_residue"]["A:2"]) == 4
    top = supported["ranking"][0]
    assert top["flex_refined_score"] <= top["flex_initial_score"] + 1.0e-9
    assert top["score"] == top["flex_refined_score"]
    assert top["score_terms"]["total_score"] == top["score"]
    assert top["flex_chi_final_deg"]["A:2"]
    assert top["flex_chi_delta_deg"]["A:2"]
    assert len(top["flex_coordinates"]) == len(
        refinement["flex_atom_indices"]
    )
    assert top["geometry_validation"]["max_bond_length_deviation_angstrom"] < 1.0e-6
    assert isinstance(top["validity"], dict)
    pose_json = json.loads(
        Path(supported["top_poses_json_path"]).read_text(encoding="utf-8")
    )
    assert pose_json["poses"][0]["refined_score"] == top["flex_refined_score"]
    assert pose_json["poses"][0]["flex_chi_final_deg"]["A:2"]
    assert pose_json["poses"][0]["geometry_validation"]
    assert Path(supported["top_poses_sdf_path"]).is_file()
    summary = json.loads(
        (tmp_path / "supported" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["flex_residues"] == ["A:2"]
    assert summary["flex_sidechains"]["requested"] == ["A:2"]
    assert summary["flex_refinement"]["enabled"] is True
    assert summary["geometry_validation"] == geometry
    assert len(summary["chi_angles"]) == 4
    assert summary["claim_safe"] is False
    for key in (
        "flex_residues",
        "flex_sidechains",
        "flex_refinement",
        "geometry_validation",
        "chi_angles",
    ):
        assert key not in default_result

    # Config-driven flex (w1 benchmark style) is detected and refined too.
    config_cls = dp._scorer_v2_config_class()
    config_driven = dp.run_docking_pipeline(
        CHARGED_RECEPTOR,
        ETHANOL_SDF,
        tmp_path / "supported-config",
        pocket=POCKET,
        scorer_v2_config=config_cls(flex_residues=["A:2"]),
        **fast_kwargs,
    )
    assert config_driven["status"] == "ok", config_driven.get("error")
    assert config_driven["flex_residues"] == ["A:2"]
    assert config_driven["flex_refinement"]["enabled"] is True


def test_cli_flex_residues_parser_forwarding_and_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from betelgeuze_app import cli as app_cli

    parser = app_cli._dock_parser()
    assert "--flex-residues" in parser.format_help()
    defaults = vars(
        parser.parse_args(
            ["--receptor", "r.pdb", "--ligand", "l.sdf", "--out-dir", "out"]
        )
    )
    assert defaults["flex_residues"] is None
    parsed = vars(
        parser.parse_args(
            [
                "--receptor",
                "r.pdb",
                "--ligand",
                "l.sdf",
                "--out-dir",
                "out",
                "--flex-residues",
                " A:120 , A:145 ",
            ]
        )
    )
    assert parsed["flex_residues"] == ["A:120", "A:145"]
    for bad in (
        "",
        "A:",
        "A:abc",
        "A:1,,A:2",
        "A:1,A:2,A:3,A:4,A:5",
        "A:2,A:2",
    ):
        with pytest.raises(SystemExit) as excinfo:
            parser.parse_args(
                [
                    "--receptor",
                    "r.pdb",
                    "--ligand",
                    "l.sdf",
                    "--out-dir",
                    "out",
                    "--flex-residues",
                    bad,
                ]
            )
        assert excinfo.value.code == 2

    seen: list[dict[str, Any]] = []
    fake_module = types.ModuleType("betelgeuze_app.docking_pipeline")

    def fake_pipeline(
        receptor_path,
        ligand_path,
        out_dir,
        pocket=None,
        top_k=5,
        refine=True,
        max_conformers=8,
        **kwargs,
    ):
        seen.append(dict(kwargs))
        return {"status": "ok"}

    fake_module.run_docking_pipeline = fake_pipeline
    monkeypatch.setitem(
        sys.modules, "betelgeuze_app.docking_pipeline", fake_module
    )
    assert app_cli._run_dock(
        [
            "--receptor",
            "r.pdb",
            "--ligand",
            "l.sdf",
            "--out-dir",
            "out-default",
        ]
    ) == 0
    assert "flex_residues" not in seen[-1]
    assert app_cli._run_dock(
        [
            "--receptor",
            "r.pdb",
            "--ligand",
            "l.sdf",
            "--out-dir",
            "out-flex",
            "--flex-residues",
            "A:120,A:145",
        ]
    ) == 0
    assert seen[-1]["flex_residues"] == ["A:120", "A:145"]

    # Restore the real pipeline and verify fail-closed error codes.
    monkeypatch.undo()
    out_valid = io.StringIO()
    with contextlib.redirect_stdout(out_valid):
        rc_valid = app_cli._run_dock(
            [
                "--receptor",
                str(CHARGED_RECEPTOR),
                "--ligand",
                str(ETHANOL_SDF),
                "--out-dir",
                str(tmp_path / "cli-valid"),
                "--pocket",
                json.dumps(POCKET),
                "--ils-exhaustiveness",
                "1",
                "--ils-n-polish",
                "1",
                "--no-refine",
                "--conformers",
                "1",
                "--flex-residues",
                "A:2",
            ]
        )
    valid_payload = json.loads(out_valid.getvalue())
    assert rc_valid == 0
    assert valid_payload["status"] == "ok"
    assert valid_payload["claim_safe"] is False
    assert valid_payload["flex_residues"] == ["A:2"]
    assert valid_payload["flex_sidechains"]["enabled"] is True
    assert valid_payload["flex_refinement"]["enabled"] is True
    assert valid_payload["geometry_validation"]
    assert len(valid_payload["chi_angles"]) == 4
    assert (tmp_path / "cli-valid" / "top_poses.sdf").is_file()

    out_invalid = io.StringIO()
    with contextlib.redirect_stdout(out_invalid):
        rc_invalid = app_cli._run_dock(
            [
                "--receptor",
                str(CHARGED_RECEPTOR),
                "--ligand",
                str(ETHANOL_SDF),
                "--out-dir",
                str(tmp_path / "cli-invalid"),
                "--pocket",
                json.dumps(POCKET),
                "--ils-exhaustiveness",
                "1",
                "--ils-n-polish",
                "1",
                "--no-refine",
                "--conformers",
                "1",
                "--flex-residues",
                "A:999",
            ]
        )
    invalid_payload = json.loads(out_invalid.getvalue())
    assert rc_invalid == 1
    assert invalid_payload["error_code"] == "flex_residues_invalid"

    out_ala = io.StringIO()
    with contextlib.redirect_stdout(out_ala):
        rc_ala = app_cli._run_dock(
            [
                "--receptor",
                str(CHARGED_RECEPTOR),
                "--ligand",
                str(ETHANOL_SDF),
                "--out-dir",
                str(tmp_path / "cli-ala"),
                "--pocket",
                json.dumps(POCKET),
                "--ils-exhaustiveness",
                "1",
                "--ils-n-polish",
                "1",
                "--no-refine",
                "--conformers",
                "1",
                "--flex-residues",
                "A:1",
            ]
        )
    ala_payload = json.loads(out_ala.getvalue())
    assert rc_ala == 1
    assert ala_payload["error_code"] == "flex_residues_invalid"

    # HIP ILS + metal/water/flex physics fails closed independent of whether
    # the optional GPU provider library is available in the environment.
    out_hip_metal = io.StringIO()
    with contextlib.redirect_stdout(out_hip_metal):
        rc_hip_metal = app_cli._run_dock(
            [
                "--receptor",
                str(CHARGED_RECEPTOR),
                "--ligand",
                str(ETHANOL_SDF),
                "--out-dir",
                str(tmp_path / "cli-hip-metal"),
                "--pocket",
                json.dumps(POCKET),
                "--ils-exhaustiveness",
                "1",
                "--ils-n-polish",
                "1",
                "--no-refine",
                "--conformers",
                "1",
                "--search-backend",
                "hip_ils",
                "--metal-coordination",
            ]
        )
    hip_metal_payload = json.loads(out_hip_metal.getvalue())
    assert rc_hip_metal == 1
    assert hip_metal_payload["error_code"] == "hip_ils_unsupported_physics"


def test_api_real_flex_supported_job_and_batch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    receptor_text = CHARGED_RECEPTOR.read_text(encoding="utf-8")
    ligand_text = ETHANOL_SDF.read_text(encoding="utf-8")
    app = create_app(work_dir=tmp_path / "api-real-flex")
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/docking/jobs",
            json={
                "receptor": {
                    "filename": "charged_heavy.pdb",
                    "content": receptor_text,
                },
                "ligand": {"filename": "ethanol.sdf", "content": ligand_text},
                "pocket": POCKET,
                "top_k": 1,
                "refine": False,
                "max_conformers": 1,
                "rescorer": "off",
                "flex_residues": [" A:2 "],
            },
        )
        assert response.status_code == 202, response.text
        submitted = response.json()
        assert submitted["flex_residues"] == ["A:2"]
        assert submitted["options"]["flex_residues"] == ["A:2"]
        job_id = submitted["job_id"]
        deadline = time.monotonic() + 60.0
        job: dict[str, Any] = {}
        while time.monotonic() < deadline:
            job = client.get(f"/api/v1/docking/jobs/{job_id}").json()
            if job["progress"]["terminal"]:
                break
            time.sleep(0.02)
        assert job.get("status") == "succeeded", job
        assert job["claim_safe"] is False
        assert job["flex_residues"] == ["A:2"]
        assert job["flex_sidechains"]["enabled"] is True
        assert job["flex_sidechains"]["requested"] == ["A:2"]
        assert job["flex_refinement"]["enabled"] is True
        assert job["flex_refinement"]["flex_residues"] == ["A:2"]
        assert job["geometry_validation"]["max_bond_length_deviation_angstrom"] < 1.0e-6
        assert len(job["chi_angles"]) == 4
        summary = job["summary"]
        for key in (
            "flex_residues",
            "flex_sidechains",
            "flex_refinement",
            "geometry_validation",
            "chi_angles",
        ):
            assert key in summary, key
        assert summary["flex_residues"] == ["A:2"]
        assert summary["flex_sidechains"]["residues"][0]["key"] == "A:2"
        ranking_top = summary["ranking"][0]
        assert ranking_top["flex_refined_score"] <= (
            ranking_top["flex_initial_score"] + 1.0e-9
        )
        assert ranking_top["flex_chi_final_deg"]["A:2"]
        assert "top_poses.sdf" in job["artifacts"]
        sdf = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.sdf"
        )
        assert sdf.status_code == 200
        assert "V2000" in sdf.text
        poses_json = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/top_poses.json"
        ).json()
        assert poses_json["poses"][0]["flex_chi_final_deg"]["A:2"]
        assert poses_json["poses"][0]["geometry_validation"]

        batch = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {
                    "filename": "charged_heavy.pdb",
                    "content": receptor_text,
                },
                "ligand_smiles": ["CCO", "CCN"],
                "pocket": POCKET,
                "top_k": 1,
                "refine": False,
                "max_conformers": 1,
                "rescorer": "off",
                "flex_residues": ["A:2"],
            },
        )
        assert batch.status_code == 202, batch.text
        batch_id = batch.json()["batch_id"]
        final_batch = _wait_batch_terminal(client, batch_id)
        assert final_batch["status"] == "succeeded", final_batch
        assert final_batch["count"] == 2
        for batch_job in final_batch["jobs"]:
            assert batch_job["status"] == "succeeded"
            assert batch_job["flex_residues"] == ["A:2"]
            assert batch_job["flex_sidechains"]["requested"] == ["A:2"]
            assert batch_job["flex_refinement"]["enabled"] is True
            assert batch_job["summary"]["flex_residues"] == ["A:2"]
            assert "top_poses.sdf" in batch_job["artifacts"]
            assert "summary.json" in batch_job["artifacts"]


def test_pipeline_metal_water_metadata_propagation(tmp_path: Path) -> None:
    fast_kwargs: dict[str, Any] = {
        "top_k": 1,
        "refine": False,
        "max_conformers": 1,
        "scorer_version": "v2",
        "search_engine": "ils",
        "ils_exhaustiveness": 1,
        "ils_mc_steps": 1,
        "ils_n_polish": 1,
        "ils_thread_count": 1,
        "rescorer_r2_enabled": False,
    }
    result = dp.run_docking_pipeline(
        CHARGED_RECEPTOR,
        ETHANOL_SDF,
        tmp_path / "metal-water",
        pocket=POCKET,
        metal_coordination=True,
        keep_binding_waters=True,
        **fast_kwargs,
    )
    assert result["status"] == "ok", result.get("error")
    assert result["metal_coordination"] is True
    assert result["keep_binding_waters"] is True
    assert isinstance(result["metal_ions"], list)
    assert result["metal_ion_count"] == len(result["metal_ions"])
    assert isinstance(result["binding_waters"], list)
    assert result["binding_water_count"] == len(result["binding_waters"])
    assert result["binding_waters_present"] is (len(result["binding_waters"]) > 0)
    summary = json.loads(
        (tmp_path / "metal-water" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["metal_coordination"] is True
    assert summary["keep_binding_waters"] is True
    assert "metal_ions" in summary
    assert "binding_waters" in summary
    assert "binding_waters_present" in summary
    terms = result["ranking"][0]["score_terms"]
    assert "metal_coordination" in terms
    assert "water_bridge" in terms
    assert "water_displacement" in terms


def test_batch_api_hip_ils_real_gpu_batch_single_launch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    library_path = os.environ.get("BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY", "")
    if not library_path or not Path(library_path).is_file():
        pytest.skip("BETELGEUZE_HIP_ILS_PROVIDER_LIBRARY is not configured")
    from betelgeuze_engine_v2.docking import hip_ils_provider

    probe = hip_ils_provider.probe()
    if not probe.get("available"):
        pytest.skip(
            "HIP ILS provider library is not available on this host: "
            f"{probe.get('error_code')}: {probe.get('error')}"
        )
    batch_calls: list[int] = []
    single_calls: list[int] = []
    real_batch_runner = hip_ils_provider.run_hip_ils_docking_batch
    real_single_runner = hip_ils_provider.run_hip_ils_docking

    def counting_batch_runner(cases, **kwargs):
        batch_calls.append(len(cases))
        return real_batch_runner(cases, **kwargs)

    def counting_single_runner(*args, **kwargs):
        single_calls.append(1)
        return real_single_runner(*args, **kwargs)

    monkeypatch.setattr(
        hip_ils_provider,
        "run_hip_ils_docking_batch",
        counting_batch_runner,
    )
    monkeypatch.setattr(
        hip_ils_provider,
        "run_hip_ils_docking",
        counting_single_runner,
    )
    _set_api_env(monkeypatch)
    receptor_text = ASG_RECEPTOR.read_text(encoding="utf-8")
    work_dir = tmp_path / "api-real-gpu"
    app = create_app(work_dir=work_dir)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {
                    "filename": "asg_heavy.pdb",
                    "content": receptor_text,
                },
                "ligand_smiles": ["CCO", "CCN", "CCC"],
                "search_backend": "hip_ils",
                "grid_precision": "f32",
                "pocket": POCKET,
                "top_k": 1,
                "refine": False,
                "max_conformers": 1,
                "rescorer": "off",
            },
        )
        assert response.status_code == 202, response.text
        batch_id = response.json()["batch_id"]
        batch = _wait_batch_terminal(client, batch_id, timeout=120.0)
        assert batch["status"] == "succeeded", batch
        assert batch["count"] == 3
        assert batch["hip_ils_batch_launch_count"] == 1
        provider_batch = batch["hip_ils_provider_batch"]
        assert provider_batch["launch_count"] == 1
        assert provider_batch["batch_entrypoint_calls"] == 1
        assert provider_batch["case_count"] == 3
        assert batch_calls == [3]
        assert single_calls == []
        metadata = json.loads(
            (
                work_dir
                / "batches"
                / f"{batch_id}.json"
            ).read_text(encoding="utf-8")
        )
        assert metadata["hip_ils_batch_launch_count"] == 1
        assert metadata["hip_ils_provider_batch"]["launch_count"] == 1
        for job in batch["jobs"]:
            assert job["status"] == "succeeded", job
            assert job["claim_safe"] is False
            assert job["search_backend"] == "hip_ils"
            assert job["summary"]["status"] == "ok"
            assert job["summary"]["claim_safe"] is False
            assert job["summary"]["search"]["provider_batch"]["launch_count"] == 1
            assert "top_poses.sdf" in job["artifacts"]
            assert "summary.json" in job["artifacts"]
            sdf = client.get(
                f"/api/v1/docking/jobs/{job['job_id']}/artifacts/top_poses.sdf"
            )
            assert sdf.status_code == 200
            assert "V2000" in sdf.text
            assert "M  END" in sdf.text
