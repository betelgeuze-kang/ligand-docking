"""Wave 4: opt-in feature probes, API/CLI options, fail-closed gates, docs."""

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import types

import pytest
from fastapi.testclient import TestClient

import api.commercial_app as commercial_app
from api.commercial_app import create_app

ROOT = Path(__file__).resolve().parents[2]
RECEPTOR_PDB = (
    "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\n"
    "END\n"
)
LIGAND_SDF = (
    "ligand\n"
    "  test\n"
    "\n"
    "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
    "M  END\n"
)


@pytest.fixture(autouse=True)
def _deterministic_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.delenv("PRODUCT_API_TOKEN", raising=False)
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    monkeypatch.setenv("PRODUCT_API_METRICS_ENABLED", "1")
    monkeypatch.delenv("PRODUCT_API_MAX_PAYLOAD_BYTES", raising=False)


def _executor(seen: list[dict] | None = None):
    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        if seen is not None:
            seen.append(dict(kwargs))
        summary = {"status": "succeeded", "claim_safe": False, "ranking": []}
        (out_dir / "summary.json").write_text(
            json.dumps(summary),
            encoding="utf-8",
        )
        (out_dir / "top_poses.sdf").write_text("sdf\n$$$$\n", encoding="utf-8")
        return summary

    return executor


def _payload(**overrides) -> dict[str, object]:
    body: dict[str, object] = {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
        "ligand": {"filename": "ligand.sdf", "content": LIGAND_SDF},
    }
    body.update(overrides)
    return body


def _batch_payload(**overrides) -> dict[str, object]:
    body: dict[str, object] = {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
        "ligands": [
            {"filename": "ligand_a.sdf", "content": LIGAND_SDF},
            {"filename": "ligand_b.sdf", "content": LIGAND_SDF},
        ],
    }
    body.update(overrides)
    return body


def _wait_terminal(client: TestClient, job_id: str, timeout: float = 10.0):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/docking/jobs/{job_id}")
        assert response.status_code == 200
        payload = response.json()
        if payload["progress"]["terminal"]:
            return payload
        time.sleep(0.02)
    raise AssertionError("job did not reach a terminal state")


def _assert_claim_flags_false(feature: dict) -> None:
    for key in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    ):
        assert feature[key] is False, (key, feature)


def _fake_features(
    *,
    guided: bool = True,
    post_relax: bool = False,
    hip: bool = False,
    hip_fail_closed: bool | None = None,
) -> dict[str, dict]:
    claim_flags = {
        "claim_safe": False,
        "calibrated": False,
        "scientifically_validated": False,
        "scientific_validity_green": False,
        "product_qualified": False,
    }

    def _feature(name: str, available: bool, **extra) -> dict:
        payload = {
            "available": bool(available),
            "status": "available" if available else ("fail_closed" if name == "hip_batch" else "unavailable"),
            "module": {
                "guided_seeds": "betelgeuze_engine_v2.docking.guided_anchors",
                "post_relax": "betelgeuze_engine_v2.physics.gb_numpy",
                "hip_batch": "betelgeuze_engine_v2.docking.hip_affinity_provider",
            }[name],
            "opt_in": True,
            "default_enabled": False,
            "detail": "" if available else "unavailable",
            **claim_flags,
        }
        payload.update(extra)
        return payload

    hip_fail = (not hip) if hip_fail_closed is None else hip_fail_closed
    return {
        "guided_seeds": _feature(
            "guided_seeds",
            guided,
            pipeline_keyword=guided,
            pipeline_parameter=guided,
            module_importable=guided,
        ),
        "post_relax": _feature(
            "post_relax",
            post_relax,
            pipeline_keyword=post_relax,
            pipeline_parameter=post_relax,
            module_importable=post_relax,
            proxy="gbsa_proxy_uncalibrated",
            uncalibrated=True,
            binding_free_energy_claim=False,
        ),
        "hip_batch": _feature(
            "hip_batch",
            hip,
            fail_closed=hip_fail,
            backend_status="available" if hip and not hip_fail else "fail_closed_stub",
            hip_batch_available=hip,
            scope="grid_scoring_only",
            accelerates_docking_search=False,
            accelerates_ils_search=False,
            accelerates_conformer_generation=False,
            provider_status={},
        ),
    }


def _all_claim_flags_false(features: dict) -> None:
    for feature in features.values():
        assert isinstance(feature, dict)
        assert isinstance(feature["available"], bool)
        for key in (
            "claim_safe",
            "calibrated",
            "scientifically_validated",
            "scientific_validity_green",
            "product_qualified",
        ):
            assert feature.get(key) is False, (key, feature)


def test_health_exposes_feature_schema_booleans_and_claim_safety(tmp_path: Path) -> None:
    with TestClient(create_app(work_dir=tmp_path, executor=_executor())) as client:
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        health = response.json()
        assert health["status"] == "ok"
        assert health["claim_safe"] is False
        _assert_claim_flags_false(health)
        assert set(health["features"]) == {
            "guided_seeds",
            "post_relax",
            "hip_batch",
            "hip_ils",
        }
        _all_claim_flags_false(health["features"])
        for name in ("guided_seeds", "post_relax", "hip_batch", "hip_ils"):
            assert isinstance(health[name], bool)
            assert health[name] is health["features"][name]["available"]
        # guided_seeds is already supported on this branch; post_relax is
        # allowed to be true or false depending on merged W1 modules.
        assert health["features"]["guided_seeds"]["available"] is True
        assert isinstance(health["post_relax"], bool)
        assert health["features"]["hip_batch"]["available"] is False
        assert health["features"]["hip_batch"]["fail_closed"] is True
        assert health["features"]["hip_batch"]["backend_status"]
        # HIP ILS is an opt-in GPU provider feature whose availability depends
        # on whether a real provider library is configured in the environment.
        # The schema contract must stay consistent and fail-closed when absent.
        hip_ils_available = health["features"]["hip_ils"]["available"]
        assert isinstance(hip_ils_available, bool)
        assert health["hip_ils"] is hip_ils_available
        assert health["features"]["hip_ils"]["fail_closed"] is (
            not hip_ils_available
        )
        assert health["features"]["hip_ils"]["no_cpu_fallback"] is True
        assert health["features"]["hip_ils"]["backend_status"]
        hip_feature = health["features"]["hip_batch"]
        assert hip_feature["scope"] == "grid_scoring_only"
        assert hip_feature["accelerates_docking_search"] is False
        assert hip_feature["accelerates_ils_search"] is False
        assert hip_feature["accelerates_conformer_generation"] is False
        assert "grid-scoring-only" in hip_feature["detail"].lower()
        assert "does not accelerate docking search" in hip_feature["detail"].lower()
        policy = health["smiles_prep_policy"]
        assert policy["legacy_policy_id"] == "ph74_heuristic"
        assert policy["prepare_ph_min"] == 0.0
        assert policy["prepare_ph_max"] == 14.0
        assert "pH-aware approximate-pKa heuristic" in policy["heuristic"]
        assert "not fixed pH 7.4" in policy["legacy_policy_meaning"]
        assert policy["claim_safe"] is False
        json.dumps(health)
        # Global zero-torch isolation is verified in a fresh subprocess below;
        # this in-process test may run alongside test modules that import torch.


def test_doctor_and_capabilities_expose_features_and_zero_torch(capsys) -> None:
    from betelgeuze_app import cli as app_cli

    assert app_cli.main(["doctor", "--json"]) == 0
    doctor = json.loads(capsys.readouterr().out)
    assert doctor["healthy"] is True
    assert doctor["claim_safe"] is False
    _assert_claim_flags_false(doctor)
    assert set(doctor["features"]) == {
        "guided_seeds",
        "post_relax",
        "hip_batch",
        "hip_ils",
    }
    _all_claim_flags_false(doctor["features"])
    for name in ("guided_seeds", "post_relax", "hip_batch", "hip_ils"):
        assert isinstance(doctor[name], bool)
        assert doctor[name] is doctor["features"][name]["available"]
        assert doctor["runtime_capabilities"][name] is doctor[name]
    assert doctor["features"]["guided_seeds"]["available"] is True
    assert doctor["features"]["hip_batch"]["available"] is False
    assert doctor["features"]["hip_batch"]["fail_closed"] is True
    assert doctor["features"]["hip_batch"]["scope"] == "grid_scoring_only"
    assert doctor["features"]["hip_batch"]["accelerates_docking_search"] is False

    assert app_cli.main(["capabilities"]) == 0
    capabilities = json.loads(capsys.readouterr().out)
    assert set(capabilities["features"]) == {
        "guided_seeds",
        "post_relax",
        "hip_batch",
        "hip_ils",
    }
    _all_claim_flags_false(capabilities["features"])
    for name in ("guided_seeds", "post_relax", "hip_batch", "hip_ils"):
        assert isinstance(capabilities[name], bool)
        assert capabilities[name] is capabilities["features"][name]["available"]

    probe = (
        "import contextlib, io, json, sys\n"
        "from betelgeuze_app.cli import main\n"
        "from api.commercial_app import _runtime_feature_capabilities\n"
        "buf = io.StringIO()\n"
        "with contextlib.redirect_stdout(buf):\n"
        "    rc = main(['doctor', '--json'])\n"
        "assert rc == 0, rc\n"
        "payload = json.loads(buf.getvalue())\n"
        "assert set(payload['features']) == {'guided_seeds', 'post_relax', 'hip_batch', 'hip_ils'}\n"
        "_runtime_feature_capabilities()\n"
        "assert 'torch' not in sys.modules, sorted(m for m in sys.modules if m.startswith('torch'))\n"
        "print(json.dumps({'torch_imported': 'torch' in sys.modules, 'ok': True}))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-B", "-c", probe],
        cwd=str(ROOT),
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == {
        "torch_imported": False,
        "ok": True,
    }


def test_feature_probe_defensively_detects_fake_modules_and_never_imports_torch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Missing/broken HIP provider is fail-closed and records a reason.
    broken_hip = types.ModuleType("betelgeuze_engine_v2.docking.hip_affinity_provider")
    broken_hip.hip_provider_status = lambda **kwargs: (_ for _ in ()).throw(
        RuntimeError("provider exploded")
    )
    broken_hip.hip_batch_available = lambda **kwargs: True
    monkeypatch.setitem(
        sys.modules,
        "betelgeuze_engine_v2.docking.hip_affinity_provider",
        broken_hip,
    )
    features = commercial_app._runtime_feature_capabilities()
    assert features["hip_batch"]["available"] is False
    assert features["hip_batch"]["fail_closed"] is True
    assert features["hip_batch"]["backend_status"] == "fail_closed_stub"
    assert "provider exploded" in features["hip_batch"]["detail"]

    # Fake provider available with claim flags set true: probe forces false.
    available_hip = types.ModuleType("betelgeuze_engine_v2.docking.hip_affinity_provider")
    available_hip.hip_provider_status = lambda **kwargs: {
        "available": True,
        "backend_status": "available",
        "fail_closed": False,
        "claim_safe": True,
        "calibrated": True,
        "scientifically_validated": True,
        "device_ordinal": 0,
    }
    available_hip.hip_batch_available = lambda **kwargs: True
    monkeypatch.setitem(
        sys.modules,
        "betelgeuze_engine_v2.docking.hip_affinity_provider",
        available_hip,
    )
    features = commercial_app._runtime_feature_capabilities()
    hip = features["hip_batch"]
    assert hip["available"] is True
    assert hip["fail_closed"] is False
    assert hip["backend_status"] == "available"
    assert hip["scope"] == "grid_scoring_only"
    assert hip["accelerates_docking_search"] is False
    assert hip["accelerates_ils_search"] is False
    assert hip["accelerates_conformer_generation"] is False
    assert "grid-scoring-only" in hip["detail"].lower()
    assert "does not accelerate docking search" in hip["detail"].lower()
    _assert_claim_flags_false(hip)
    _assert_claim_flags_false(hip["provider_status"])

    # Fake gb_numpy + pipeline post_relax keyword makes post_relax available.
    fake_pipeline = types.ModuleType("betelgeuze_app.docking_pipeline")

    def fake_pipeline_fn(
        receptor_path,
        ligand_path,
        out_dir,
        pocket=None,
        top_k=5,
        refine=True,
        max_conformers=8,
        *,
        guided_seeds=False,
        post_relax=False,
    ):
        return {"status": "ok"}

    fake_pipeline.run_docking_pipeline = fake_pipeline_fn
    monkeypatch.setitem(
        sys.modules,
        "betelgeuze_app.docking_pipeline",
        fake_pipeline,
    )
    monkeypatch.setitem(
        sys.modules,
        "betelgeuze_engine_v2.physics.gb_numpy",
        types.ModuleType("betelgeuze_engine_v2.physics.gb_numpy"),
    )
    features = commercial_app._runtime_feature_capabilities()
    assert features["post_relax"]["available"] is True
    assert features["post_relax"]["module_importable"] is True
    assert features["post_relax"]["pipeline_keyword"] is True
    assert features["post_relax"]["proxy"] == "gbsa_proxy_uncalibrated"
    assert features["post_relax"]["uncalibrated"] is True
    assert features["post_relax"]["binding_free_energy_claim"] is False
    _assert_claim_flags_false(features["post_relax"])


def test_job_and_batch_feature_options_forward_to_executor_and_defaults(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict] = []
    with TestClient(create_app(work_dir=tmp_path, executor=_executor(seen))) as client:
        accepted = client.post("/api/v1/docking/jobs", json=_payload())
        assert accepted.status_code == 202, accepted.text
        job = _wait_terminal(client, accepted.json()["job_id"])
        assert job["status"] == "succeeded"
        for name in ("guided_seeds", "post_relax", "hip_batch"):
            assert job["options"][name] is False
            assert seen[-1][name] is False

        seeded = client.post(
            "/api/v1/docking/jobs",
            json=_payload(guided_seeds=True),
        )
        assert seeded.status_code == 202, seeded.text
        seeded_job = _wait_terminal(client, seeded.json()["job_id"])
        assert seeded_job["options"]["guided_seeds"] is True
        assert seeded_job["options"]["post_relax"] is False
        assert seen[-1]["guided_seeds"] is True

        batch = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(guided_seeds=True, top_k=3, refine=False, max_conformers=4),
        )
        assert batch.status_code == 202, batch.text
        batch_payload = batch.json()
        assert batch_payload["options"] == {
            "top_k": 3,
            "refine": False,
            "max_conformers": 4,
            "guided_seeds": True,
            "post_relax": False,
            "hip_batch": False,
            "prepare_ph": 7.4,
            "protonation_policy": "off",
        }
        for job_id in batch_payload["job_ids"]:
            assert _wait_terminal(client, job_id)["status"] == "succeeded"
        assert all(call["guided_seeds"] is True for call in seen[-2:])

    # With the feature probe reporting post_relax/hip_batch available,
    # requests flow to injected executors with real bools (normal + batch).
    monkeypatch.setattr(
        commercial_app,
        "_runtime_feature_capabilities",
        lambda: _fake_features(guided=True, post_relax=True, hip=True),
    )
    seen.clear()
    with TestClient(create_app(work_dir=tmp_path / "available", executor=_executor(seen))) as client:
        accepted = client.post(
            "/api/v1/docking/jobs",
            json=_payload(guided_seeds=True, post_relax=True, hip_batch=True),
        )
        assert accepted.status_code == 202, accepted.text
        job = _wait_terminal(client, accepted.json()["job_id"])
        assert job["options"]["post_relax"] is True
        assert job["options"]["hip_batch"] is True
        assert job["guided_seeds"] is True
        assert job["post_relax"] is True
        assert job["hip_batch"] is True
        assert seen[-1]["guided_seeds"] is True
        assert seen[-1]["post_relax"] is True
        assert seen[-1]["hip_batch"] is True

        batch = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(post_relax=True, hip_batch=True),
        )
        assert batch.status_code == 202, batch.text
        for job_id in batch.json()["job_ids"]:
            _wait_terminal(client, job_id)
        assert all(call["post_relax"] is True for call in seen[-2:])
        assert all(call["hip_batch"] is True for call in seen[-2:])


def test_feature_requests_fail_closed_400_when_unavailable_or_executor_unsupported(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        commercial_app,
        "_runtime_feature_capabilities",
        lambda: _fake_features(guided=False, post_relax=False, hip=False),
    )
    with TestClient(create_app(work_dir=tmp_path, executor=_executor())) as client:
        for name, options in (
            ("guided_seeds", {"guided_seeds": True}),
            ("post_relax", {"post_relax": True}),
            ("hip_batch", {"hip_batch": True}),
        ):
            response = client.post("/api/v1/docking/jobs", json=_payload(**options))
            assert response.status_code == 400, (name, response.text)
            detail = response.json()["detail"]
            assert name in detail
            if name == "hip_batch":
                lowered = detail.lower()
                assert "fail-closed" in lowered
                assert "cpu fallback" in lowered or "no cpu" in lowered
                assert "grid-scoring-only" in lowered
                assert "affinity-grid batch provider" in lowered
                assert "does not accelerate docking search" in lowered
                assert "ils" in lowered
                assert "conformer" in lowered
            batch_response = client.post(
                "/api/v1/docking/batches",
                json=_batch_payload(**options),
            )
            assert batch_response.status_code == 400, (name, batch_response.text)
            assert name in batch_response.json()["detail"]
        assert client.get("/api/v1/docking/jobs").json() == {"jobs": []}
        assert client.get("/api/v1/docking/batches").json() == {"batches": []}

    # Feature available but executor does not accept the keyword: fail closed.
    monkeypatch.setattr(
        commercial_app,
        "_runtime_feature_capabilities",
        lambda: _fake_features(guided=True, post_relax=True, hip=True),
    )

    def plain_executor(receptor_path, ligand_path, out_dir, pocket):
        return {"status": "succeeded", "ranking": []}

    with TestClient(
        create_app(work_dir=tmp_path / "unsupported", executor=plain_executor)
    ) as client:
        for name, options in (
            ("guided_seeds", {"guided_seeds": True}),
            ("post_relax", {"post_relax": True}),
            ("hip_batch", {"hip_batch": True}),
        ):
            response = client.post("/api/v1/docking/jobs", json=_payload(**options))
            assert response.status_code == 400, (name, response.text)
            assert name in response.json()["detail"]
            if name == "hip_batch":
                lowered = response.json()["detail"].lower()
                assert "grid-scoring-only" in lowered
                assert "affinity-grid batch provider" in lowered
                assert "does not accelerate docking search" in lowered


def test_feature_option_validation_and_auth_rate_quota_still_apply(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with TestClient(create_app(work_dir=tmp_path, executor=_executor())) as client:
        for name in ("guided_seeds", "post_relax", "hip_batch"):
            for bad in ("true", "false", 1, 0, "yes", None, []):
                response = client.post(
                    "/api/v1/docking/jobs",
                    json=_payload(**{name: bad}),
                )
                assert response.status_code == 422, (name, bad, response.text)
                batch = client.post(
                    "/api/v1/docking/batches",
                    json=_batch_payload(**{name: bad}),
                )
                assert batch.status_code == 422, (name, bad, batch.text)

    # Auth, rate limit, quota, and metrics remain applied to feature options.
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "1")
    monkeypatch.setenv("PRODUCT_API_TOKEN", "w4-secret")
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "1")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    bearer = {"Authorization": "Bearer w4-secret"}
    with TestClient(create_app(work_dir=tmp_path / "rate", executor=_executor())) as client:
        assert client.get("/api/v1/health").status_code == 200
        denied = client.post("/api/v1/docking/jobs", json=_payload(guided_seeds=True))
        assert denied.status_code == 401
        accepted = client.post(
            "/api/v1/docking/jobs",
            json=_payload(guided_seeds=True),
            headers=bearer,
        )
        assert accepted.status_code == 202, accepted.text
        limited = client.post(
            "/api/v1/docking/jobs",
            json=_payload(guided_seeds=True),
            headers=bearer,
        )
        assert limited.status_code == 429
        assert limited.json()["blocked_code"] == "rate_limited"
        metrics = client.get("/metrics", headers=bearer)
        assert metrics.status_code == 200
        assert "w4-secret" not in metrics.text
        assert "betelgeuze_product_blocked_requests_total" in metrics.text

    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "1")
    with TestClient(create_app(work_dir=tmp_path / "quota", executor=_executor())) as client:
        accepted = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(guided_seeds=True),
            headers=bearer,
        )
        assert accepted.status_code == 202, accepted.text
        limited = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(guided_seeds=True),
            headers=bearer,
        )
        assert limited.status_code == 429
        assert limited.json()["blocked_code"] == "tenant_quota_exceeded"


def test_cli_post_relax_flag_help_default_and_forwarding(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    from betelgeuze_app import cli as app_cli
    from betelgeuze_product import docking_cli

    parser = app_cli._dock_parser()
    help_text = parser.format_help()
    assert "--post-relax" in help_text
    assert "--guided-seeds" in help_text
    defaults = vars(parser.parse_args([
        "--receptor", "r.pdb",
        "--ligand", "l.sdf",
        "--out-dir", "out",
    ]))
    assert defaults["post_relax"] is False
    assert defaults["guided_seeds"] is False
    assert vars(parser.parse_args([
        "--receptor", "r.pdb",
        "--ligand", "l.sdf",
        "--out-dir", "out",
        "--post-relax",
    ]))["post_relax"] is True

    seen: list[dict] = []
    module = types.ModuleType("betelgeuze_app.docking_pipeline")

    def fake_pipeline(
        receptor_path,
        ligand_path,
        out_dir,
        pocket=None,
        top_k=5,
        refine=True,
        max_conformers=8,
        guided_seeds=False,
        post_relax=False,
        **kwargs,
    ):
        seen.append(
            {
                "guided_seeds": guided_seeds,
                "post_relax": post_relax,
                "kwargs": dict(kwargs),
            }
        )
        return {"status": "ok"}

    module.run_docking_pipeline = fake_pipeline
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", module)
    base = ["dock", "--receptor", "r.pdb", "--ligand", "l.sdf", "--out-dir", "out"]
    assert app_cli.main(base) == 0
    assert seen[-1]["post_relax"] is False
    assert "post_relax" not in seen[-1]["kwargs"]
    capsys.readouterr()
    assert app_cli.main([*base, "--post-relax"]) == 0
    assert seen[-1]["post_relax"] is True
    capsys.readouterr()
    assert app_cli.main([*base, "--guided-seeds", "--post-relax"]) == 0
    assert seen[-1]["guided_seeds"] is True
    assert seen[-1]["post_relax"] is True
    capsys.readouterr()

    # Product CLI inherits the same dock option forwarding.
    assert docking_cli.main(
        ["dock", "--receptor", "r.pdb", "--ligand", "l.sdf", "--out-dir", "out", "--post-relax"]
    ) == 0
    assert seen[-1]["post_relax"] is True
    capsys.readouterr()

    # Unsupported pipeline + --post-relax fails closed; default still works.
    unsupported = types.ModuleType("betelgeuze_app.docking_pipeline")

    def legacy_pipeline(receptor_path, ligand_path, out_dir, pocket=None, top_k=5, refine=True):
        return {"status": "ok"}

    unsupported.run_docking_pipeline = legacy_pipeline
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", unsupported)
    assert app_cli.main(base) == 0
    capsys.readouterr()
    assert app_cli.main([*base, "--post-relax"]) == 2
    captured = capsys.readouterr()
    error = json.loads(captured.err.strip().splitlines()[-1])
    assert error["code"] == "post_relax_unavailable"
    assert "post_relax" in error["message"]


def test_default_docking_executor_forwards_feature_kwargs_when_true(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    module = types.ModuleType("betelgeuze_app.docking_pipeline")

    def fake_pipeline(
        receptor_path,
        ligand_path,
        out_dir,
        pocket=None,
        top_k=5,
        refine=True,
        max_conformers=8,
        *,
        scorer_version="v1",
        search_engine=None,
        rescorer_r2_enabled=False,
        rescorer_r2_model=None,
        rescorer_r3_model=None,
        guided_seeds=False,
        post_relax=False,
        hip_batch=False,
    ):
        calls.append(
            {
                "guided_seeds": guided_seeds,
                "post_relax": post_relax,
                "hip_batch": hip_batch,
                "scorer_version": scorer_version,
            }
        )
        return {"status": "ok"}

    module.run_docking_pipeline = fake_pipeline
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", module)
    commercial_app.default_docking_executor(
        tmp_path / "r.pdb",
        tmp_path / "l.sdf",
        tmp_path / "out-a",
        None,
    )
    assert calls[-1]["guided_seeds"] is False
    assert calls[-1]["post_relax"] is False
    assert calls[-1]["hip_batch"] is False
    commercial_app.default_docking_executor(
        tmp_path / "r.pdb",
        tmp_path / "l.sdf",
        tmp_path / "out-b",
        None,
        guided_seeds=True,
        post_relax=True,
        hip_batch=True,
    )
    assert calls[-1]["guided_seeds"] is True
    assert calls[-1]["post_relax"] is True
    assert calls[-1]["hip_batch"] is True


def test_wave4_docs_preserve_benchmark_numbers_and_document_opt_in_caveats() -> None:
    card = (ROOT / "BENCHMARK_CARD.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")

    for text, numbers in (
        (
            card,
            (
                "253 (63.6%)",
                "273 (56.3%)",
                "45 (52.9%)",
                "47 (55.3%)",
                "-2.4%p",
                "N=398",
                "N=485",
                "Source C",
            ),
        ),
        (
            readme,
            (
                "253/398 (63.6%)",
                "273/485 (56.3%)",
                "45/85 (52.9%)",
                "47/85 (55.3%)",
                "−2.4%p",
                "N=398",
                "N=485",
                "Source C",
            ),
        ),
    ):
        for number in numbers:
            assert number in text, (number, text[:200])
        assert "claim_safe=False" in text
        assert "calibrated=False" in text
        assert "scientifically_validated=False" in text
        assert "requirements-torch.txt" in text
        assert "requirements-package.txt" in text
        assert "torch==2.6.0 remains pinned in requirements-package.txt" not in text
        for token in (
            "guided_seeds",
            "post_relax",
            "GBSA",
            "uncalibrated",
            "hip_batch",
            "hip_safe",
            "hip_fast",
            "BG_ENABLE_HIP=ON",
            "v0.7.0-beta",
        ):
            assert token in text, (token, text[:200])
        lowered = text.lower()
        assert "fail-closed" in lowered
        assert "no cpu fallback" in lowered
        assert "hip_affinity_provider" in text

    assert "v0.5.0-beta" not in card
    assert "v0.7.0-beta" in changelog
    for token in (
        "guided_seeds",
        "post_relax",
        "hip_batch",
        "hip_safe",
        "hip_fast",
        "BG_ENABLE_HIP=ON",
        "requirements-torch.txt",
        "CPU-Slim",
        "no CPU fallback",
    ):
        assert token in changelog, token
