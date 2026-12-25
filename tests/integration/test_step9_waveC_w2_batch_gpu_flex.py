"""Step 9 Wave C (W2): GPU HIP ILS direct batch launch and flex_residues contract."""

from __future__ import annotations

import contextlib
import copy
import dataclasses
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
        (["A:1"], "flex_residues_unsupported"),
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

    # Simulate a w1 flex-capable ScorerV2Config field: validation and
    # forwarding become available without changing the default path.
    original_config = dp._ORIGINAL_SCORER_V2_CONFIG
    field_defs = []
    for field in dataclasses.fields(original_config):
        default = (
            field.default
            if field.default is not dataclasses.MISSING
            else field.default_factory
        )
        field_defs.append((field.name, field.type, default))
    field_defs.append(("flex_residues", tuple[str, ...], ()))
    fake_config_cls = dataclasses.make_dataclass(
        "WaveCFakeFlexScorerV2Config",
        field_defs,
        frozen=True,
    )
    monkeypatch.setattr(dp, "ScorerV2Config", fake_config_cls)
    support = dp.flex_residues_option_support()
    assert support["supported"] is True
    assert support["config_field"] == "flex_residues"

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
                "flex_residues": [" A:1 ", "A:2"],
            },
        )
        assert response.status_code == 202, response.text
        submitted = response.json()
        assert submitted["flex_residues"] == ["A:1", "A:2"]
        assert submitted["options"]["flex_residues"] == ["A:1", "A:2"]
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            job = client.get(
                f"/api/v1/docking/jobs/{submitted['job_id']}"
            ).json()
            if job["progress"]["terminal"]:
                break
            time.sleep(0.02)
        assert job["status"] == "succeeded"
        assert seen and seen[-1]["flex_residues"] == ["A:1", "A:2"]
        assert job["summary"]["flex_residues"] == ["A:1", "A:2"]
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
            assert metadata["options"]["flex_residues"] == ["A:1", "A:2"]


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
        ("valid-pre-w1", ["A:1"], "flex_residues_unsupported"),
        ("nonexistent", ["A:999"], "flex_residues_invalid"),
        ("malformed", ["A:one"], "flex_residues_invalid"),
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
        flex_residues=["A:1"],
        search_backend="hip_ils",
        **fast_kwargs,
    )
    assert hip_flex["status"] == "failed"
    assert hip_flex["error_code"] == "hip_ils_unsupported_physics"

    original_config = dp._ORIGINAL_SCORER_V2_CONFIG
    field_defs = []
    for field in dataclasses.fields(original_config):
        default = (
            field.default
            if field.default is not dataclasses.MISSING
            else field.default_factory
        )
        field_defs.append((field.name, field.type, default))
    field_defs.append(("flex_residues", tuple[str, ...], ()))
    fake_config_cls = dataclasses.make_dataclass(
        "WaveCPipelineFakeFlexScorerV2Config",
        field_defs,
        frozen=True,
    )
    monkeypatch.setattr(dp, "ScorerV2Config", fake_config_cls)
    supported = dp.run_docking_pipeline(
        CHARGED_RECEPTOR,
        ETHANOL_SDF,
        tmp_path / "supported",
        pocket=POCKET,
        flex_residues=["A:1", "A:2"],
        **fast_kwargs,
    )
    assert supported["status"] == "ok", supported.get("error")
    assert supported["flex_residues"] == ["A:1", "A:2"]
    assert supported["claim_safe"] is False
    summary = json.loads(
        (tmp_path / "supported" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["flex_residues"] == ["A:1", "A:2"]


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
    for bad in ("", "A:", "A:abc", "A:1,,A:2", "A:1,A:2,A:3,A:4,A:5"):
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
                "A:1",
            ]
        )
    valid_payload = json.loads(out_valid.getvalue())
    assert rc_valid == 1
    assert valid_payload["status"] == "failed"
    assert valid_payload["error_code"] == "flex_residues_unsupported"
    assert "fail-closed" in valid_payload["error"].lower()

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
