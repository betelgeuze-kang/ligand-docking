"""Step 9 Wave B (W2) integration tests: grid cache, options, HIP fail-closed,
and 500-ligand same-receptor batch stress/WAL/memory validation."""

from __future__ import annotations

import copy
import csv
import dataclasses
import gc
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
import types
from typing import Any

from fastapi.testclient import TestClient
import pytest

import api.commercial_app as commercial_app
from api.commercial_app import create_app
from betelgeuze_app import docking_pipeline as dp
from betelgeuze_engine_v2.io.smiles_prep import prepare_ligand_from_smiles

ROOT = Path(__file__).resolve().parents[2]
ASG_RECEPTOR = ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb"
CHARGED_RECEPTOR = (
    ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "charged_heavy.pdb"
)
ETHANOL_SDF = (
    ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "ethanol_explicit.sdf"
)
WAVE_B_FIXTURES = ROOT / "tests" / "fixtures" / "step9_waveB_w2"
IBUPROFEN_RACEMIC = "CC(C)Cc1ccc(C(C)C(=O)O)cc1"
RECEPTOR_PDB_MIN = (
    "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\n"
    "END\n"
)
LIGAND_SDF_MIN = (
    "ligand\n"
    "  test\n"
    "\n"
    "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
    "M  END\n"
)
MAX_RSS_INCREASE_BYTES = 512 * 1024 * 1024


def _fast_pipeline_kwargs(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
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
        "rescorer_r3_model": None,
    }
    base.update(overrides)
    return base


def _write_ligand_sdf(tmp_path: Path, name: str, smiles: str = "CCO") -> Path:
    prepared = prepare_ligand_from_smiles(
        smiles, ph=7.4, protonation_policy="off"
    )
    assert prepared["status"] == "ok"
    path = tmp_path / f"{name}.sdf"
    path.write_text(prepared["sdf_text"], encoding="utf-8")
    return path


def _rss_bytes() -> int:
    try:
        status = Path("/proc/self/status").read_text(encoding="utf-8")
    except OSError:
        return 0
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) >= 2:
                return int(parts[1]) * 1024
    return 0


def _set_api_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.delenv("PRODUCT_API_TOKEN", raising=False)
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    monkeypatch.setenv("PRODUCT_API_METRICS_ENABLED", "1")


def _wait_job_terminal(
    client: TestClient, job_id: str, timeout: float = 30.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    payload: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/docking/jobs/{job_id}")
        assert response.status_code == 200, response.text
        payload = response.json()
        if payload["progress"]["terminal"]:
            return payload
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not terminate: {payload!r}")


def _wait_batch_terminal(
    client: TestClient, batch_id: str, timeout: float = 30.0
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


def test_shared_grid_cache_registry_actual_reuse_precision_and_key_fields(
    tmp_path: Path,
) -> None:
    ligand = _write_ligand_sdf(tmp_path, "cco")
    pocket = {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]}
    registry = dp.ReceptorGridCacheRegistry(label="test-shared")
    first = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "run-a",
        pocket=pocket,
        receptor_grid_cache=registry,
        grid_precision="f32",
        **_fast_pipeline_kwargs(),
    )
    second = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "run-b",
        pocket=pocket,
        receptor_grid_cache=registry,
        grid_precision="f32",
        **_fast_pipeline_kwargs(),
    )
    for result in (first, second):
        assert result["status"] == "ok", result.get("error")
        assert result["claim_safe"] is False
        assert result["grid_precision"] == "f32"
        assert result["grid_cache_hits"] == 1
        assert result["grid_cache_misses"] == 0
        assert result["grid_cache_hit_rate"] == pytest.approx(1.0)
        assert result["search_backend"] == "rust_ils"
        assert result["metal_coordination"] is False
        assert result["keep_binding_waters"] is False
    summary = json.loads((tmp_path / "run-b" / "summary.json").read_text())
    assert summary["grid_cache_hits"] == 1
    assert summary["grid_precision"] == "f32"
    assert summary["search"]["grid_precision"] == "f32"
    assert registry.snapshot()["entries"] == 1
    assert registry.snapshot()["creations"] == 1
    # Different precision must use a distinct cache key and create a new cache.
    f64_result = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "run-f64",
        pocket=pocket,
        receptor_grid_cache=registry,
        grid_precision="f64",
        **_fast_pipeline_kwargs(),
    )
    assert f64_result["status"] == "ok", f64_result.get("error")
    assert f64_result["grid_precision"] == "f64"
    assert registry.snapshot()["entries"] == 2
    assert registry.snapshot()["creations"] == 2
    # No cache passed: native grid_cache_hit is false and counted as miss.
    uncached = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "run-uncached",
        pocket=pocket,
        **_fast_pipeline_kwargs(),
    )
    assert uncached["status"] == "ok", uncached.get("error")
    assert uncached["grid_precision"] == "f64"
    assert uncached["grid_cache_hits"] == 0
    assert uncached["grid_cache_misses"] == 1
    assert uncached["grid_cache_hit_rate"] == 0.0
    # Cache key includes receptor, pocket, scorer flags, precision/spacing/margin/thread.
    base_key = dp._grid_cache_key(
        receptor_sha256="a" * 64,
        pocket_center=[0.0, 0.0, 0.0],
        pocket_size=[12.0, 12.0, 12.0],
        scorer_config=dp.ScorerV2Config(),
        grid_precision="f64",
        grid_spacing=0.30,
        grid_margin=3.0,
        thread_count=4,
        metal_coordination=False,
        keep_binding_waters=False,
    )
    variants = [
        dict(receptor_sha256="b" * 64),
        dict(pocket_center=[1.0, 0.0, 0.0]),
        dict(grid_precision="f32"),
        dict(grid_spacing=0.25),
        dict(grid_margin=4.0),
        dict(thread_count=2),
        dict(metal_coordination=True),
        dict(keep_binding_waters=True),
    ]
    for variant in variants:
        kwargs = {
            "receptor_sha256": "a" * 64,
            "pocket_center": [0.0, 0.0, 0.0],
            "pocket_size": [12.0, 12.0, 12.0],
            "scorer_config": dp.ScorerV2Config(),
            "grid_precision": "f64",
            "grid_spacing": 0.30,
            "grid_margin": 3.0,
            "thread_count": 4,
            "metal_coordination": False,
            "keep_binding_waters": False,
        }
        kwargs.update(variant)
        assert dp._grid_cache_key(**kwargs) != base_key, variant


def test_metal_and_water_options_fail_closed_until_supported_and_flow_when_present(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ligand = _write_ligand_sdf(tmp_path, "metal-lig")
    pocket = {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]}
    support = dp.scorer_v2_option_support()
    # Post-w1 merged main: real ScorerV2Config owns both fields.
    assert support["all_supported"] is True
    assert support["metal_coordination_supported"] is True
    assert support["keep_binding_waters_supported"] is True
    real_config = dp.ScorerV2Config(
        metal_coordination=True,
        keep_binding_waters=True,
    )
    assert real_config.metal_coordination is True
    assert real_config.keep_binding_waters is True
    applied_real = dp._apply_scorer_v2_option_flags(
        dp.ScorerV2Config(),
        metal_coordination=True,
        keep_binding_waters=True,
    )
    assert applied_real.metal_coordination is True
    assert applied_real.keep_binding_waters is True
    disabled_real = dp._apply_scorer_v2_option_flags(
        dp.ScorerV2Config(),
        metal_coordination=False,
        keep_binding_waters=False,
    )
    assert disabled_real.metal_coordination is False
    assert disabled_real.keep_binding_waters is False
    # Default-off compatibility: omitted flags keep both features disabled.
    default_result = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "default-off",
        pocket=pocket,
        **_fast_pipeline_kwargs(),
    )
    assert default_result["status"] == "ok", default_result.get("error")
    assert default_result["metal_coordination"] is False
    assert default_result["keep_binding_waters"] is False
    # Legacy v1 scorer cannot consume ScorerV2Config metal/water options.
    legacy = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "legacy-metal",
        pocket=pocket,
        scorer_version="v1",
        top_k=1,
        refine=False,
        metal_coordination=True,
    )
    assert legacy["status"] == "failed"
    assert legacy["error_code"] == "metal_water_option_unsupported"

    # Fail-closed contract remains covered by simulating a config class that
    # lacks the two fields (e.g. pre-w1 or a newer native/config mismatch).
    real_cls = dp.ScorerV2Config
    fake_fields: list[tuple[str, Any, Any]] = []
    for field in dataclasses.fields(real_cls):
        if field.name in {"metal_coordination", "keep_binding_waters"}:
            continue
        if field.default is dataclasses.MISSING:
            fake_fields.append((field.name, Any, dataclasses.field()))
        else:
            fake_fields.append(
                (field.name, Any, dataclasses.field(default=field.default))
            )
    FakeConfig = dataclasses.make_dataclass(
        "FakeUnsupportedScorerV2Config", fake_fields, frozen=True
    )
    monkeypatch.setattr(dp, "ScorerV2Config", FakeConfig)
    assert dp.scorer_v2_option_support()["all_supported"] is False
    for option_name in ("metal_coordination", "keep_binding_waters"):
        failed = dp.run_docking_pipeline(
            ASG_RECEPTOR,
            ligand,
            tmp_path / f"unsupported-{option_name}",
            pocket=pocket,
            **{option_name: True},
            **_fast_pipeline_kwargs(),
        )
        assert failed["status"] == "failed"
        assert failed["error_code"] == "metal_water_option_unsupported"
        assert "fail-closed" in str(failed["error"])
        assert option_name in str(failed["error"])


def test_cli_new_option_defaults_forwarding_and_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from betelgeuze_app import cli as app_cli

    parser = app_cli._dock_parser()
    help_text = parser.format_help()
    for flag in (
        "--grid-precision",
        "--metal-coordination",
        "--keep-binding-waters",
        "--search-backend",
    ):
        assert flag in help_text
    defaults = vars(
        parser.parse_args(
            ["--receptor", "r.pdb", "--ligand", "l.sdf", "--out-dir", "out"]
        )
    )
    assert defaults["grid_precision"] == "f64"
    assert defaults["metal_coordination"] is False
    assert defaults["keep_binding_waters"] is False
    assert defaults["search_backend"] == "rust_ils"
    parsed = vars(
        parser.parse_args(
            [
                "--receptor",
                "r.pdb",
                "--ligand",
                "l.sdf",
                "--out-dir",
                "out",
                "--grid-precision",
                "f32",
                "--metal-coordination",
                "--keep-binding-waters",
                "--search-backend",
                "hip_ils",
            ]
        )
    )
    assert parsed["grid_precision"] == "f32"
    assert parsed["metal_coordination"] is True
    assert parsed["keep_binding_waters"] is True
    assert parsed["search_backend"] == "hip_ils"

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
        *,
        grid_precision="f64",
        metal_coordination=False,
        keep_binding_waters=False,
        search_backend="rust_ils",
        **kwargs,
    ):
        seen.append(
            {
                "grid_precision": grid_precision,
                "metal_coordination": metal_coordination,
                "keep_binding_waters": keep_binding_waters,
                "search_backend": search_backend,
            }
        )
        return {"status": "ok"}

    fake_module.run_docking_pipeline = fake_pipeline
    old_module = sys.modules.get("betelgeuze_app.docking_pipeline")
    sys.modules["betelgeuze_app.docking_pipeline"] = fake_module
    try:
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
        assert seen[-1] == {
            "grid_precision": "f64",
            "metal_coordination": False,
            "keep_binding_waters": False,
            "search_backend": "rust_ils",
        }
        assert app_cli._run_dock(
            [
                "--receptor",
                "r.pdb",
                "--ligand",
                "l.sdf",
                "--out-dir",
                "out-custom",
                "--grid-precision",
                "f32",
                "--metal-coordination",
                "--keep-binding-waters",
                "--search-backend",
                "rust_ils",
            ]
        ) == 0
        assert seen[-1] == {
            "grid_precision": "f32",
            "metal_coordination": True,
            "keep_binding_waters": True,
            "search_backend": "rust_ils",
        }
        assert app_cli._run_dock(
            [
                "--receptor",
                "r.pdb",
                "--ligand",
                "l.sdf",
                "--out-dir",
                "out-hip",
                "--grid-precision",
                "f32",
                "--search-backend",
                "hip_ils",
            ]
        ) == 0
        assert seen[-1] == {
            "grid_precision": "f32",
            "metal_coordination": False,
            "keep_binding_waters": False,
            "search_backend": "hip_ils",
        }
    finally:
        if old_module is None:
            sys.modules.pop("betelgeuze_app.docking_pipeline", None)
        else:
            sys.modules["betelgeuze_app.docking_pipeline"] = old_module

    # Real pipeline: hip_ils unavailable fails closed with explicit error code
    # (force the optional provider unavailable so this is deterministic whether
    # or not a GPU provider library is present in the host environment).
    import contextlib
    import io

    _install_fake_hip_provider(monkeypatch, available=False)
    hip_out = io.StringIO()
    with contextlib.redirect_stdout(hip_out):
        rc = app_cli._run_dock(
            [
                "--receptor",
                str(ASG_RECEPTOR),
                "--ligand",
                str(ETHANOL_SDF),
                "--out-dir",
                str(Path("/tmp") / f"waveB_cli_hip_{os.getpid()}"),
                "--grid-precision",
                "f64",
                "--search-backend",
                "hip_ils",
                "--ils-exhaustiveness",
                "1",
                "--ils-n-polish",
                "1",
                "--no-refine",
                "--conformers",
                "1",
            ]
        )
    payload = json.loads(hip_out.getvalue())
    assert rc == 1
    assert payload["status"] == "failed"
    assert payload["error_code"] == "hip_ils_unavailable"
    assert "no CPU fallback" in payload["error"]

    # HIP ILS + metal/water/flex physics always fails closed before provider
    # availability is consulted.
    metal_out = io.StringIO()
    with contextlib.redirect_stdout(metal_out):
        rc_metal = app_cli._run_dock(
            [
                "--receptor",
                str(ASG_RECEPTOR),
                "--ligand",
                str(ETHANOL_SDF),
                "--out-dir",
                str(Path("/tmp") / f"waveB_cli_hip_metal_{os.getpid()}"),
                "--grid-precision",
                "f64",
                "--search-backend",
                "hip_ils",
                "--metal-coordination",
                "--ils-exhaustiveness",
                "1",
                "--ils-n-polish",
                "1",
                "--no-refine",
                "--conformers",
                "1",
            ]
        )
    metal_payload = json.loads(metal_out.getvalue())
    assert rc_metal == 1
    assert metal_payload["status"] == "failed"
    assert metal_payload["error_code"] == "hip_ils_unsupported_physics"


def test_api_option_defaults_validation_forwarding_and_hip_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    seen: list[dict[str, Any]] = []

    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        seen.append(dict(kwargs))
        summary = {"status": "succeeded", "claim_safe": False, "ranking": []}
        (out_dir / "summary.json").write_text(json.dumps(summary))
        (out_dir / "top_poses.sdf").write_text("pose\n$$$$\n")
        return summary

    upload_payload = {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB_MIN},
        "ligand": {"filename": "ligand.sdf", "content": LIGAND_SDF_MIN},
    }
    explicit_payload = {
        **upload_payload,
        "grid_precision": "f32",
        "metal_coordination": True,
        "keep_binding_waters": True,
        "search_backend": "rust_ils",
        "clean_rcsb_receptor": True,
    }
    fake_hip_available = {
        "guided_seeds": {"available": True},
        "post_relax": {"available": True},
        "hip_batch": {"available": False, "fail_closed": True},
        "hip_ils": {
            "available": True,
            "fail_closed": False,
            "backend_status": "available",
            "guided_seeds_supported": True,
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
            "scientific_validity_green": False,
            "product_qualified": False,
        },
    }
    app = create_app(work_dir=tmp_path / "api", executor=executor)
    with TestClient(app) as client:
        # Legacy default options dict remains unchanged (additive-only contract).
        accepted = client.post("/api/v1/docking/jobs", json=upload_payload)
        assert accepted.status_code == 202, accepted.text
        submitted = accepted.json()
        assert submitted["options"] == {
            "top_k": 5,
            "refine": True,
            "max_conformers": 8,
            "guided_seeds": False,
            "post_relax": False,
            "hip_batch": False,
            "prepare_ph": 7.4,
            "protonation_policy": "off",
        }
        assert submitted["grid_precision"] == "f64"
        assert submitted["search_backend"] == "rust_ils"
        assert submitted["metal_coordination"] is False
        assert submitted["keep_binding_waters"] is False
        assert submitted["grid_cache_hits"] == 0
        job = _wait_job_terminal(client, submitted["job_id"])
        assert job["status"] == "succeeded"
        assert job["grid_precision"] == "f64"
        assert "grid_precision" not in seen[-1]

        # Explicit non-default options are validated, persisted and forwarded.
        monkeypatch.setattr(
            commercial_app,
            "_runtime_feature_capabilities",
            lambda: copy.deepcopy(fake_hip_available),
        )
        explicit = client.post("/api/v1/docking/jobs", json=explicit_payload)
        assert explicit.status_code == 202, explicit.text
        explicit_json = explicit.json()
        assert explicit_json["options"]["grid_precision"] == "f32"
        assert explicit_json["options"]["metal_coordination"] is True
        assert explicit_json["options"]["keep_binding_waters"] is True
        assert explicit_json["options"]["search_backend"] == "rust_ils"
        assert explicit_json["options"]["clean_rcsb_receptor"] is True
        assert explicit_json["options"]["receptor_cleaning"] == "rcsb_opt_in"
        assert explicit_json["grid_precision"] == "f32"
        assert explicit_json["metal_coordination"] is True
        assert explicit_json["keep_binding_waters"] is True
        assert explicit_json["search_backend"] == "rust_ils"
        assert explicit_json["clean_rcsb_receptor"] is True
        assert explicit_json["receptor_cleaning"] == "rcsb_opt_in"
        explicit_job = _wait_job_terminal(client, explicit_json["job_id"])
        assert explicit_job["status"] == "succeeded"
        assert seen[-1]["grid_precision"] == "f32"
        assert seen[-1]["metal_coordination"] is True
        assert seen[-1]["keep_binding_waters"] is True
        assert seen[-1]["search_backend"] == "rust_ils"
        assert seen[-1]["clean_rcsb_receptor"] is True
        assert seen[-1]["receptor_cleaning"] == "rcsb_opt_in"

        # Batch options/metadata/responses expose the same fields.
        batch_payload = {
            **explicit_payload,
            "ligand": None,
            "ligands": [
                {"filename": "ligand_a.sdf", "content": LIGAND_SDF_MIN},
                {"filename": "ligand_b.sdf", "content": LIGAND_SDF_MIN},
            ],
        }
        batch_payload.pop("ligand")
        batch = client.post("/api/v1/docking/batches", json=batch_payload)
        assert batch.status_code == 202, batch.text
        batch_json = batch.json()
        batch_id = batch_json["batch_id"]
        assert batch_json["grid_precision"] == "f32"
        assert batch_json["search_backend"] == "rust_ils"
        assert batch_json["metal_coordination"] is True
        assert batch_json["keep_binding_waters"] is True
        assert batch_json["options"]["grid_precision"] == "f32"
        final_batch = _wait_batch_terminal(client, batch_id)
        assert final_batch["status"] == "succeeded"
        assert final_batch["count"] == 2
        assert all(job["status"] == "succeeded" for job in final_batch["jobs"])
        assert final_batch["grid_precision"] == "f32"
        assert final_batch["search_backend"] == "rust_ils"
        assert final_batch["metal_coordination"] is True
        assert final_batch["keep_binding_waters"] is True
        assert final_batch["grid_cache_hits"] == 0
        assert final_batch["grid_cache_misses"] == 0
        assert final_batch["grid_cache_hit_rate"] == 0.0
        assert final_batch["ligands_per_second"] > 0.0
        metadata = json.loads(
            (tmp_path / "api" / "batches" / f"{batch_id}.json").read_text()
        )
        assert metadata["grid_precision"] == "f32"
        assert metadata["search_backend"] == "rust_ils"
        assert metadata["metal_coordination"] is True
        assert metadata["keep_binding_waters"] is True
        assert metadata["grid_cache_enabled"] is True
        for job in final_batch["jobs"]:
            assert job["options"]["grid_precision"] == "f32"
            assert job["grid_precision"] == "f32"
            assert job["search_backend"] == "rust_ils"

        # HIP ILS alone forwards normally on the fake provider/executor; HIP ILS
        # combined with unsupported metal/water/flex physics fails closed HTTP
        # 400 hip_ils_unsupported_physics regardless of provider availability.
        hip_only_payload = {
            **upload_payload,
            "grid_precision": "f32",
            "search_backend": "hip_ils",
            "clean_rcsb_receptor": True,
        }
        hip_only = client.post("/api/v1/docking/jobs", json=hip_only_payload)
        assert hip_only.status_code == 202, hip_only.text
        hip_only_json = hip_only.json()
        assert hip_only_json["search_backend"] == "hip_ils"
        assert hip_only_json["options"]["search_backend"] == "hip_ils"
        hip_only_job = _wait_job_terminal(client, hip_only_json["job_id"])
        assert hip_only_job["status"] == "succeeded"
        assert seen[-1]["search_backend"] == "hip_ils"
        for field_name in (
            "metal_coordination",
            "keep_binding_waters",
            "flex_residues",
        ):
            field_value: Any = ["A:2"] if field_name == "flex_residues" else True
            hip_physics_payload = {
                **hip_only_payload,
                field_name: field_value,
            }
            rejected_single = client.post(
                "/api/v1/docking/jobs", json=hip_physics_payload
            )
            assert rejected_single.status_code == 400, rejected_single.text
            assert (
                rejected_single.json()["error_code"]
                == "hip_ils_unsupported_physics"
            )
            rejected_batch = client.post(
                "/api/v1/docking/batches",
                json={
                    **hip_physics_payload,
                    "ligand": None,
                    "ligands": [
                        {
                            "filename": "ligand_a.sdf",
                            "content": LIGAND_SDF_MIN,
                        }
                    ],
                },
            )
            assert rejected_batch.status_code == 400, rejected_batch.text
            assert (
                rejected_batch.json()["error_code"]
                == "hip_ils_unsupported_physics"
            )

        # Invalid new option values are HTTP 400 (single and batch).
        for field_name, bad_value in (
            ("grid_precision", "fp16"),
            ("metal_coordination", "yes"),
            ("keep_binding_waters", 1),
            ("search_backend", "cuda"),
            ("clean_rcsb_receptor", "yes"),
            ("receptor_cleaning", "unknown"),
        ):
            bad_payload = {**upload_payload, field_name: bad_value}
            single_bad = client.post("/api/v1/docking/jobs", json=bad_payload)
            assert single_bad.status_code == 400, (
                field_name,
                bad_value,
                single_bad.text,
            )
            batch_bad = client.post(
                "/api/v1/docking/batches",
                json={
                    **bad_payload,
                    "ligands": [
                        {
                            "filename": "ligand_a.sdf",
                            "content": LIGAND_SDF_MIN,
                        }
                    ],
                },
            )
            assert batch_bad.status_code == 400, (
                field_name,
                bad_value,
                batch_bad.text,
            )
        # Existing option validation contract remains HTTP 422.
        old_bad = client.post(
            "/api/v1/docking/jobs", json={**upload_payload, "top_k": 0}
        )
        assert old_bad.status_code == 422

        # Hip ILS unavailable -> HTTP 400 fail-closed with no CPU fallback.
        monkeypatch.setattr(
            commercial_app,
            "_runtime_feature_capabilities",
            lambda: {
                "guided_seeds": {"available": True},
                "post_relax": {"available": True},
                "hip_batch": {"available": False, "fail_closed": True},
                "hip_ils": {
                    "available": False,
                    "fail_closed": True,
                    "backend_status": "fail_closed_unavailable",
                    "error_code": "hip_ils_provider_missing",
                    "claim_safe": False,
                    "calibrated": False,
                    "scientifically_validated": False,
                    "scientific_validity_green": False,
                    "product_qualified": False,
                },
            },
        )
        hip_job = client.post(
            "/api/v1/docking/jobs",
            json={**upload_payload, "search_backend": "hip_ils"},
        )
        assert hip_job.status_code == 400, hip_job.text
        assert hip_job.json()["error_code"] == "hip_ils_unavailable"
        assert "no cpu fallback" in hip_job.json()["detail"].lower()
        hip_batch = client.post(
            "/api/v1/docking/batches",
            json={
                **upload_payload,
                "ligand": None,
                "ligands": [
                    {"filename": "ligand_a.sdf", "content": LIGAND_SDF_MIN}
                ],
                "search_backend": "hip_ils",
            },
        )
        assert hip_batch.status_code == 400, hip_batch.text
        assert hip_batch.json()["error_code"] == "hip_ils_unavailable"

    # Default production executor fail-closed path remains covered via a
    # simulated unsupported capability probe (e.g. config/native mismatch).
    monkeypatch.setattr(
        commercial_app,
        "_metal_water_option_support",
        lambda: {
            "supported": {
                "metal_coordination": False,
                "keep_binding_waters": False,
            },
            "all_supported": False,
            "detail": "simulated unsupported ScorerV2Config",
        },
    )
    default_app = create_app(work_dir=tmp_path / "default-api")
    with TestClient(default_app) as client:
        response = client.post(
            "/api/v1/docking/jobs",
            json={**upload_payload, "metal_coordination": True},
        )
        assert response.status_code == 400, response.text
        assert response.json()["error_code"] == "metal_coordination_unsupported"
        assert "fail-closed" in response.json()["detail"]
        assert client.get("/api/v1/docking/jobs").json()["jobs"] == []
        keep_response = client.post(
            "/api/v1/docking/jobs",
            json={**upload_payload, "keep_binding_waters": True},
        )
        assert keep_response.status_code == 400, keep_response.text
        assert (
            keep_response.json()["error_code"]
            == "keep_binding_waters_unsupported"
        )
        assert client.get("/api/v1/docking/jobs").json()["jobs"] == []


def _install_fake_hip_provider(
    monkeypatch: pytest.MonkeyPatch,
    *,
    available: bool,
    guided_seeds_supported: bool = True,
    fail_closed: bool | None = None,
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    module = types.ModuleType(
        "betelgeuze_engine_v2.docking.hip_ils_provider"
    )
    import betelgeuze_engine_v2_native as native

    def probe():
        return {
            "available": bool(available),
            "fail_closed": (not available) if fail_closed is None else fail_closed,
            "backend_status": "available" if available else "fail_closed_stub",
            "error_code": "" if available else "hip_backend_unavailable",
            "error": "" if available else "no HIP device",
            "library_path": "/opt/hip/libhip_ils.so" if available else "",
            "device": "rocm:0" if available else "",
            "gpu_arch": "gfx1030" if available else "",
            "max_batch_workgroups": 256 if available else 0,
            "max_walkers_per_ligand": 16 if available else 0,
            "guided_seeds_supported": bool(guided_seeds_supported),
            "claim_safe": True,
        }

    def is_available() -> bool:
        return bool(available)

    def run_hip_ils_docking(
        scorer_ctx,
        ref_coords,
        heavy_mask,
        bonds,
        rotatable_bonds,
        *,
        scorer_v2_session=None,
        master_seed=7,
        exhaustiveness=16,
        mc_steps=0,
        grid_spacing=0.30,
        grid_margin=3.0,
        n_polish=32,
        cluster_rmsd=1.0,
        thread_count=4,
        mc_bfgs_iters=30,
        polish_bfgs_iters=120,
        guided_seeds=None,
        grid_precision="f32",
        receptor_grid_cache=None,
        metal_coordination=False,
        keep_binding_waters=False,
    ):
        calls.append(
            {
                "scorer_ctx_is_native": scorer_ctx is not None,
                "scorer_v2_session": scorer_v2_session is not None,
                "grid_precision": grid_precision,
                "receptor_grid_cache": receptor_grid_cache is not None,
                "metal_coordination": metal_coordination,
                "keep_binding_waters": keep_binding_waters,
                "guided_seeds": guided_seeds,
                "thread_count": thread_count,
            }
        )
        result = native.run_rust_ils_docking(
            scorer_ctx,
            ref_coords,
            heavy_mask,
            bonds,
            rotatable_bonds,
            master_seed=master_seed,
            exhaustiveness=exhaustiveness,
            mc_steps=mc_steps,
            grid_spacing=grid_spacing,
            grid_margin=grid_margin,
            n_polish=n_polish,
            cluster_rmsd=cluster_rmsd,
            thread_count=thread_count,
            mc_bfgs_iters=mc_bfgs_iters,
            polish_bfgs_iters=polish_bfgs_iters,
            guided_seeds=guided_seeds,
            grid_precision=grid_precision,
            receptor_grid_cache=receptor_grid_cache,
        )
        return dict(result)

    module.probe = probe  # type: ignore[attr-defined]
    module.is_available = is_available  # type: ignore[attr-defined]
    module.run_hip_ils_docking = run_hip_ils_docking  # type: ignore[attr-defined]
    monkeypatch.setitem(
        sys.modules,
        "betelgeuze_engine_v2.docking.hip_ils_provider",
        module,
    )
    return calls


def test_hip_ils_provider_fail_closed_and_available_wiring(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ligand = _write_ligand_sdf(tmp_path, "hip-lig")
    pocket = {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]}
    # Missing provider module fails closed explicitly.
    monkeypatch.setitem(
        sys.modules,
        "betelgeuze_engine_v2.docking.hip_ils_provider",
        None,
    )
    missing = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "hip-missing",
        pocket=pocket,
        search_backend="hip_ils",
        **_fast_pipeline_kwargs(),
    )
    assert missing["status"] == "failed"
    assert missing["error_code"] == "hip_ils_unavailable"
    assert "no CPU fallback" in missing["error"]

    # Unavailable probe fails closed and never falls back to rust_ils.
    _install_fake_hip_provider(monkeypatch, available=False)
    unavailable = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "hip-unavailable",
        pocket=pocket,
        search_backend="hip_ils",
        **_fast_pipeline_kwargs(),
    )
    assert unavailable["status"] == "failed"
    assert unavailable["error_code"] == "hip_ils_unavailable"
    assert "fail-closed" in unavailable["error"]
    assert "no CPU fallback" in unavailable["error"]

    # Default rust_ils remains unchanged.
    rust = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "rust",
        pocket=pocket,
        **_fast_pipeline_kwargs(),
    )
    assert rust["status"] == "ok", rust.get("error")
    assert rust["search_backend"] == "rust_ils"
    assert rust["grid_precision"] == "f64"

    # Available provider receives native context, precision, cache, options.
    calls = _install_fake_hip_provider(monkeypatch, available=True)
    registry = dp.ReceptorGridCacheRegistry(label="hip-cache")
    hip = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "hip-ok",
        pocket=pocket,
        search_backend="hip_ils",
        grid_precision="f32",
        receptor_grid_cache=registry,
        **_fast_pipeline_kwargs(),
    )
    assert hip["status"] == "ok", hip.get("error")
    assert hip["search_backend"] == "hip_ils"
    assert hip["grid_precision"] == "f32"
    assert hip["grid_cache_hits"] == 1
    assert hip["grid_cache_misses"] == 0
    assert hip["backend"]["search"] == "hip_ils"
    assert calls and calls[-1]["scorer_v2_session"] is True
    assert calls[-1]["grid_precision"] == "f32"
    assert calls[-1]["receptor_grid_cache"] is True
    assert calls[-1]["metal_coordination"] is False
    assert calls[-1]["keep_binding_waters"] is False
    assert calls[-1]["guided_seeds"] is None
    # Guided seeds requested with provider declaration False -> fail closed.
    _install_fake_hip_provider(
        monkeypatch, available=True, guided_seeds_supported=False
    )
    guided_fail = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "hip-guided-fail",
        pocket=pocket,
        search_backend="hip_ils",
        guided_seeds=True,
        **_fast_pipeline_kwargs(),
    )
    assert guided_fail["status"] == "failed"
    assert guided_fail["error_code"] == "hip_ils_guided_seeds_unsupported"
    assert "guided_seeds" in guided_fail["error"]
    # Guided seeds requested with provider support -> forwarded explicitly.
    guided_calls = _install_fake_hip_provider(
        monkeypatch, available=True, guided_seeds_supported=True
    )
    guided = dp.run_docking_pipeline(
        ASG_RECEPTOR,
        ligand,
        tmp_path / "hip-guided",
        pocket=pocket,
        search_backend="hip_ils",
        guided_seeds=True,
        **_fast_pipeline_kwargs(),
    )
    assert guided["status"] == "ok", guided.get("error")
    assert guided_calls[-1]["guided_seeds"]
    assert guided["guided_seeds"]["enabled"] is True

    # Health/doctor feature probe with available provider propagates metadata
    # while forcing all claim flags false.
    features = commercial_app._runtime_feature_capabilities()
    hip_feature = features["hip_ils"]
    assert hip_feature["available"] is True
    assert hip_feature["fail_closed"] is False
    assert hip_feature["backend_status"] == "available"
    assert hip_feature["library_path"] == "/opt/hip/libhip_ils.so"
    assert hip_feature["device"] == "rocm:0"
    assert hip_feature["gpu_arch"] == "gfx1030"
    assert hip_feature["max_batch_workgroups"] == 256
    assert hip_feature["max_walkers_per_ligand"] == 16
    for flag in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    ):
        assert hip_feature[flag] is False
    assert features["hip_ils"]["provider_probe"]["claim_safe"] is False

    _install_fake_hip_provider(monkeypatch, available=False)
    features_down = commercial_app._runtime_feature_capabilities()
    assert features_down["hip_ils"]["available"] is False
    assert features_down["hip_ils"]["fail_closed"] is True
    assert features_down["hip_ils"]["backend_status"] == "fail_closed_stub"
    assert features_down["hip_ils"]["error_code"] == "hip_backend_unavailable"
    assert "no cpu fallback" in features_down["hip_ils"]["detail"].lower()


def test_500_ligand_same_receptor_batch_grid_cache_wal_and_rss(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """500-ligand SMILES stress via five real 100-ligand API batches.

    Approach: the public API intentionally caps one batch at 100 SMILES
    (existing validation contract retained).  We submit 5 x 100-ligand API
    batches with identical receptor/pocket/options.  The runtime grid-cache
    pool is keyed by receptor+pocket+scorer options and therefore returns the
    same ReceptorGridCacheRegistry to all 5 batches, which shares one
    NativeReceptorGridCache across all 500 real pipeline executions and the
    real SQLiteJobStore/worker path.  A thin executor wrapper delegates each
    job to run_docking_pipeline with a fast verification budget
    (exhaustiveness=1, mc_steps=1, n_polish=1, refine=False,
    max_conformers=1) while forwarding the shared cache registry.
    """

    _set_api_env(monkeypatch)
    monkeypatch.setenv("BETELGEUZE_MAX_CONCURRENT_JOBS", "4")
    receptor_text = ASG_RECEPTOR.read_text(encoding="utf-8")
    receptor_smiles = ["CCO", "CCN", "CCC", "CC(=O)O", "c1ccccc1"]
    batch_smiles = [
        receptor_smiles[index % len(receptor_smiles)] for index in range(100)
    ]
    pocket = {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]}
    calls: list[dict[str, Any]] = []
    calls_lock = threading.Lock()

    def fast_executor(
        receptor_path,
        ligand_path,
        out_dir,
        pocket_arg,
        *,
        receptor_grid_cache=None,
        grid_precision="f64",
        **kwargs,
    ):
        result = dp.run_docking_pipeline(
            receptor_path,
            ligand_path,
            out_dir,
            pocket=pocket_arg,
            scorer_version="v2",
            search_engine="ils",
            ils_exhaustiveness=1,
            ils_mc_steps=1,
            ils_n_polish=1,
            ils_thread_count=1,
            rescorer_r2_enabled=False,
            rescorer_r3_model=None,
            receptor_cleaning="strict",
            top_k=1,
            refine=False,
            max_conformers=1,
            grid_precision=grid_precision,
            receptor_grid_cache=receptor_grid_cache,
        )
        with calls_lock:
            calls.append(
                {
                    "cache_forwarded": receptor_grid_cache is not None,
                    "grid_precision": grid_precision,
                    "hits": int(result.get("grid_cache_hits", 0) or 0),
                    "misses": int(result.get("grid_cache_misses", 0) or 0),
                    "status": result.get("status"),
                }
            )
        return result

    work_dir = tmp_path / "stress_api"
    app = create_app(work_dir=work_dir, executor=fast_executor)
    batch_ids: list[str] = []
    batch_payload = {
        "receptor": {"filename": "asg_heavy.pdb", "content": receptor_text},
        "ligand_smiles": batch_smiles,
        "grid_precision": "f32",
        "pocket": pocket,
        "top_k": 1,
        "refine": False,
        "max_conformers": 1,
    }
    started = time.monotonic()
    with TestClient(app) as client:
        runtime = app.state.commercial_runtime
        gc.collect()
        rss_before = _rss_bytes()
        for batch_index in range(5):
            response = client.post("/api/v1/docking/batches", json=batch_payload)
            assert response.status_code == 202, (
                batch_index,
                response.text,
            )
            payload = response.json()
            assert payload["count"] == 100
            batch_ids.append(payload["batch_id"])
        final_batches: list[dict[str, Any]] = []
        deadline = time.monotonic() + 180.0
        while time.monotonic() < deadline:
            response = client.get("/api/v1/docking/batches")
            assert response.status_code == 200
            listed = {
                item["batch_id"]: item
                for item in response.json()["batches"]
            }
            final_batches = [listed[bid] for bid in batch_ids if bid in listed]
            if len(final_batches) == 5 and all(
                batch["status"] in {"succeeded", "failed", "partial_failed", "cancelled"}
                and all(
                    job["progress"]["terminal"] for job in batch["jobs"]
                )
                for batch in final_batches
            ):
                break
            time.sleep(0.05)
        else:
            raise AssertionError("500-ligand batches did not terminate in 180s")
        elapsed = time.monotonic() - started
        assert all(batch["status"] == "succeeded" for batch in final_batches), [
            (batch["batch_id"], batch["status"]) for batch in final_batches
        ]
        total_jobs = sum(len(batch["jobs"]) for batch in final_batches)
        assert total_jobs == 500
        failed_jobs = [
            job
            for batch in final_batches
            for job in batch["jobs"]
            if job["status"] != "succeeded"
        ]
        assert failed_jobs == []
        total_hits = sum(
            int(batch["grid_cache_hits"]) for batch in final_batches
        )
        total_misses = sum(
            int(batch["grid_cache_misses"]) for batch in final_batches
        )
        assert total_hits + total_misses == 500
        hit_rate = total_hits / float(total_hits + total_misses)
        assert hit_rate >= 0.95
        assert total_hits == 500 and total_misses == 0
        for batch in final_batches:
            assert batch["grid_precision"] == "f32"
            assert batch["grid_cache_hits"] == 100
            assert batch["grid_cache_misses"] == 0
            assert batch["grid_cache_hit_rate"] == pytest.approx(1.0)
            assert batch["ligands_per_second"] > 0.0
        assert len(calls) == 500
        assert all(call["cache_forwarded"] for call in calls)
        assert all(call["status"] == "ok" for call in calls)
        assert all(call["grid_precision"] == "f32" for call in calls)
        assert sum(call["hits"] for call in calls) == 500
        assert sum(call["misses"] for call in calls) == 0
        # One cache entry / one creation across all five batches.
        assert len(runtime.grid_cache_pool) == 1
        snapshots = [
            registry.snapshot()
            for registry in runtime.grid_cache_pool.values()
        ]
        assert snapshots[0]["entries"] == 1
        assert snapshots[0]["creations"] == 1
        assert len(runtime.jobs) == 500
        # Metadata persisted final aggregate metrics.
        metadata = json.loads(
            (
                work_dir / "batches" / f"{batch_ids[-1]}.json"
            ).read_text(encoding="utf-8")
        )
        assert metadata["grid_precision"] == "f32"
        assert metadata["grid_cache_hits"] == 100
        assert metadata["grid_cache_misses"] == 0
        assert metadata["grid_cache_hit_rate"] == pytest.approx(1.0)
        assert metadata["ligands_per_second"] > 0.0
        gc.collect()
        rss_after = _rss_bytes()
        rss_delta = max(0, rss_after - rss_before)
        assert rss_delta <= MAX_RSS_INCREASE_BYTES, (
            f"RSS increase {rss_delta} bytes exceeds cap "
            f"{MAX_RSS_INCREASE_BYTES} bytes"
        )
        # SQLite WAL / integrity / stale-lock / stale-running validation.
        db_path = work_dir / "jobs.sqlite3"
        conn = sqlite3.connect(str(db_path), timeout=5.0)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            integrity = conn.execute("PRAGMA integrity_check").fetchall()
            assert [tuple(row) for row in integrity] == [("ok",)]
            status_rows = {
                str(row[0]): int(row[1])
                for row in conn.execute(
                    "SELECT status, COUNT(*) FROM simulation_jobs GROUP BY status"
                ).fetchall()
            }
            assert status_rows == {"completed": 500}
            running_rows = conn.execute(
                "SELECT COUNT(*) FROM simulation_jobs "
                "WHERE status='running' OR worker_id!='' OR attempt_token!=''"
            ).fetchone()[0]
            assert int(running_rows) == 0
            checkpoint = conn.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)"
            ).fetchone()
            assert tuple(checkpoint)[0] == 0
            assert tuple(checkpoint)[1] == 0
            # No residual write lock: immediate transaction succeeds.
            conn.execute("BEGIN IMMEDIATE")
            conn.rollback()
            assert conn.execute(
                "SELECT COUNT(*) FROM simulation_jobs"
            ).fetchone()[0] == 500
            assert conn.execute(
                "SELECT COUNT(*) FROM simulation_jobs WHERE status='completed'"
            ).fetchone()[0] == 500
        finally:
            conn.close()
        wal_path = Path(str(db_path) + "-wal")
        assert not wal_path.exists() or wal_path.stat().st_size == 0
        summary_files = list((work_dir / "jobs").glob("*/summary.json"))
        assert len(summary_files) == 500
    # Lifespan shutdown clears the runtime cache pool.
    assert len(runtime.grid_cache_pool) == 0
    metrics = {
        "approach": "5x100 API batches with shared pooled NativeReceptorGridCache",
        "jobs": total_jobs,
        "failed_jobs": len(failed_jobs),
        "grid_cache_hits": total_hits,
        "grid_cache_misses": total_misses,
        "grid_cache_hit_rate": hit_rate,
        "grid_precision": "f32",
        "wall_seconds": elapsed,
        "ligands_per_second": total_jobs / max(elapsed, 1.0e-6),
        "sqlite_status_counts": status_rows,
        "sqlite_integrity_check": "ok",
        "wal_checkpoint": list(tuple(checkpoint)),
        "rss_before_bytes": rss_before,
        "rss_after_bytes": rss_after,
        "rss_delta_bytes": rss_delta,
        "rss_delta_cap_bytes": MAX_RSS_INCREASE_BYTES,
        "grid_cache_registry_snapshot": snapshots[0],
    }
    print("STEP9_WAVEB_W2_STRESS_METRICS=" + json.dumps(metrics, sort_keys=True))


def test_post_w1_real_metal_water_pipeline_api_and_cache_on_1crn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify the installed Wave B native wheel accepts metal/water flags."""

    _set_api_env(monkeypatch)
    receptor = ROOT / "tests" / "fixtures" / "step9_w2" / "1crn_protein.pdb"
    receptor_text = receptor.read_text(encoding="utf-8")
    pocket = {"center": [9.269, 9.787, 6.967], "size": [24.0, 24.0, 24.0]}
    ligand = _write_ligand_sdf(tmp_path, "post_w1_cco", "CCO")
    assert dp.scorer_v2_option_support()["all_supported"] is True

    # Direct fast-budget pipeline runs with shared NativeReceptorGridCache.
    registry = dp.ReceptorGridCacheRegistry(label="post-w1-1crn")
    for option_name, other_name in (
        ("metal_coordination", "keep_binding_waters"),
        ("keep_binding_waters", "metal_coordination"),
    ):
        result = dp.run_docking_pipeline(
            receptor,
            ligand,
            tmp_path / f"pipeline-{option_name}",
            pocket=pocket,
            receptor_grid_cache=registry,
            grid_precision="f32",
            **{option_name: True},
            **_fast_pipeline_kwargs(),
        )
        assert result["status"] == "ok", result.get("error")
        assert result["claim_safe"] is False
        assert result[option_name] is True
        assert result[other_name] is False
        assert result["grid_precision"] == "f32"
        assert result["grid_cache_hits"] == 1
        assert result["grid_cache_misses"] == 0
        assert result["grid_cache_hit_rate"] == pytest.approx(1.0)
        summary = json.loads(
            (
                tmp_path / f"pipeline-{option_name}" / "summary.json"
            ).read_text(encoding="utf-8")
        )
        assert summary[option_name] is True
        assert summary[other_name] is False
        assert summary["grid_precision"] == "f32"
        assert summary["grid_cache_hits"] == 1
        assert summary["outputs"]["top_poses_sdf"] == "top_poses.sdf"
    snapshot = registry.snapshot()
    assert snapshot["entries"] == 2
    assert snapshot["creations"] == 2

    # Real API default-executor jobs (fast flags: refine=False, max_conf=1).
    app = create_app(work_dir=tmp_path / "api-post-w1-metal-water")
    with TestClient(app) as client:
        for option_name, other_name in (
            ("metal_coordination", "keep_binding_waters"),
            ("keep_binding_waters", "metal_coordination"),
        ):
            payload = {
                "receptor": {
                    "filename": "1crn_protein.pdb",
                    "content": receptor_text,
                },
                "ligand_smiles": "CCO",
                "prepare_ph": 7.4,
                "protonation_policy": "off",
                "pocket": pocket,
                "top_k": 1,
                "refine": False,
                "max_conformers": 1,
                option_name: True,
            }
            response = client.post("/api/v1/docking/jobs", json=payload)
            assert response.status_code == 202, response.text
            submitted = response.json()
            assert submitted["options"][option_name] is True
            assert submitted[option_name] is True
            assert submitted[other_name] is False
            job = _wait_job_terminal(client, submitted["job_id"], timeout=60.0)
            assert job["status"] == "succeeded", job.get("error")
            assert job["claim_safe"] is False
            assert job["options"][option_name] is True
            assert job[option_name] is True
            assert job[other_name] is False
            summary = job["summary"]
            assert isinstance(summary, dict)
            assert summary[option_name] is True
            assert summary[other_name] is False
            assert summary["grid_precision"] == "f64"
            assert "grid_cache_hits" in summary
            assert "grid_cache_misses" in summary
            assert "grid_cache_hit_rate" in summary
            assert summary["grid_cache_hits"] + summary["grid_cache_misses"] >= 1
            assert {"summary.json", "top_poses.sdf"} <= set(job["artifacts"])
