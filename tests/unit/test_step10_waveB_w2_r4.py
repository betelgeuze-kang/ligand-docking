"""Step 10 Wave 10B W2: R4-PoseVS dual-output rescorer contract wiring."""

from __future__ import annotations

import csv
import json
import sys
import types
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

import api.commercial_app as commercial_app
from api.commercial_app import create_app
from betelgeuze_app import cli as app_cli
from betelgeuze_app import docking_pipeline as dp
from betelgeuze_product import docking_cli

ROOT = Path(__file__).resolve().parents[2]
R4_MODULE = "betelgeuze_engine_v2.docking.rescorer_r4_pose_vs"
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
R4_FIELDS = (
    "pose_score",
    "predicted_pKd",
    "vs_rank_score",
    "confidence_tier",
    "applicability_warning",
)


def _set_api_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")


def _install_fake_r4_module(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    create_weights: bool = True,
    score_payload: dict | None = None,
    load_raises: bool = False,
) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    module_file = tmp_path / "rescorer_r4_pose_vs.py"
    module_file.write_text("# fake R4 module for contract tests\n", encoding="utf-8")
    weights = tmp_path / "rescorer_r4_pose_vs.json"
    if create_weights:
        weights.write_text('{"schema": "fake"}\n', encoding="utf-8")
    module = types.ModuleType(R4_MODULE)
    module.__file__ = str(module_file)
    payload = dict(
        score_payload
        or {
            "pose_score": -1.25,
            "predicted_pKd": 6.5,
            "vs_rank_score": 0.75,
            "confidence_tier": "high",
            "applicability_warning": "scope-limited test warning",
        }
    )
    calls: list[dict] = []

    class _Model:
        def score_pose(self, r2_ctx, coords, score_terms, *, base_score=None):
            calls.append(
                {
                    "base_score": base_score,
                    "score_terms": dict(score_terms),
                    "coords_shape": tuple(getattr(coords, "shape", ())),
                }
            )
            return dict(payload)

        def predict_from_feature_vectors(self, rows):
            return rows

    def _loader(path=None):
        if load_raises:
            raise RuntimeError("loader failed")
        return _Model()

    module.load_r4_rescorer = _loader
    module.score_pose = None
    module._test_calls = calls
    monkeypatch.setitem(sys.modules, R4_MODULE, module)
    return module_file


def _job_payload(**extra):
    return {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
        "ligand": {"filename": "ligand.sdf", "content": LIGAND_SDF},
        **extra,
    }


def _batch_payload(**extra):
    return {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
        "ligands": [
            {"filename": "ligand.sdf", "content": LIGAND_SDF},
        ],
        **extra,
    }


def test_r4_availability_defensive_loader_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delitem(sys.modules, R4_MODULE, raising=False)
    probe = dp.r4_rescorer_availability()
    assert probe["available"] is False
    assert probe["error_code"] == "rescorer_unavailable"
    _install_fake_r4_module(monkeypatch, tmp_path / "missing", create_weights=False)
    # Parent directory does not need to exist when only checking the path.
    missing_weights = dp.r4_rescorer_availability()
    assert missing_weights["available"] is False
    assert "weights JSON missing" in missing_weights["reason"]
    _install_fake_r4_module(monkeypatch, tmp_path / "raiser", load_raises=True)
    failed_loader = dp.r4_rescorer_availability()
    assert failed_loader["available"] is False
    assert "load_r4_rescorer failed" in failed_loader["reason"]


def test_r4_score_pose_result_validation_exact_fields() -> None:
    validated = dp._validate_r4_pose_result(
        {
            "pose_score": -1.0,
            "predicted_pKd": 5.0,
            "vs_rank_score": 0.5,
            "confidence_tier": "medium",
            "applicability_warning": None,
        }
    )
    assert tuple(validated) == R4_FIELDS
    for bad in (
        {"pose_score": float("nan"), "predicted_pKd": 5.0, "vs_rank_score": 0.5,
         "confidence_tier": "low", "applicability_warning": None},
        {"pose_score": -1.0, "predicted_pKd": 5.0, "vs_rank_score": 0.5,
         "confidence_tier": "unknown", "applicability_warning": None},
        {"pose_score": -1.0, "predicted_pKd": 5.0},
    ):
        with pytest.raises(dp.DockingPipelineError) as exc_info:
            dp._validate_r4_pose_result(bad)
        assert exc_info.value.error_code == "rescorer_unavailable"


def test_api_r4_fail_closed_http_400_and_default_r35_unchanged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    monkeypatch.delitem(sys.modules, R4_MODULE, raising=False)
    seen: list[dict] = []

    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        seen.append(kwargs)
        summary = {"status": "ok", "claim_safe": False, "ranking": []}
        (out_dir / "summary.json").write_text(json.dumps(summary))
        return summary

    with TestClient(
        create_app(work_dir=tmp_path / "api", executor=executor)
    ) as client:
        for payload in (
            _job_payload(rescorer_model="r4"),
            _job_payload(rescorer="r4"),
            _batch_payload(rescorer_model="r4"),
        ):
            response = client.post(
                "/api/v1/docking/jobs"
                if "ligand" in payload
                else "/api/v1/docking/batches",
                json=payload,
            )
            assert response.status_code == 400, response.text
            assert response.json()["error_code"] == "rescorer_unavailable"
            assert "no silent r35 fallback" in response.json()["detail"]
        # Default r35 request remains accepted and does not add rescorer_model.
        default = client.post("/api/v1/docking/jobs", json=_job_payload())
        assert default.status_code == 202, default.text
        accepted = default.json()
        assert accepted["rescorer"] == "r35"
        assert "rescorer_model" not in accepted
        assert "rescorer_model" not in accepted["options"]


def test_api_r4_mocked_module_forwarding_and_openapi_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    _install_fake_r4_module(monkeypatch, tmp_path)
    seen: list[dict] = []

    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        seen.append(dict(kwargs))
        summary = {
            "status": "ok",
            "claim_safe": False,
            "rescorer_model": "r4",
            "ranking": [
                {
                    "rank": 1,
                    "score": -2.0,
                    "pose_score": -1.25,
                    "predicted_pKd": 6.5,
                    "vs_rank_score": 0.75,
                    "confidence_tier": "high",
                    "applicability_warning": "scope-limited test warning",
                }
            ],
        }
        (out_dir / "summary.json").write_text(json.dumps(summary))
        return summary

    with TestClient(
        create_app(work_dir=tmp_path / "api", executor=executor)
    ) as client:
        job_response = client.post(
            "/api/v1/docking/jobs", json=_job_payload(rescorer_model="r4")
        )
        assert job_response.status_code == 202, job_response.text
        submitted = job_response.json()
        assert submitted["options"]["rescorer"] == "r4"
        assert submitted["options"]["rescorer_model"] == "r4"
        job_id = submitted["job_id"]
        import time

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            job = client.get(f"/api/v1/docking/jobs/{job_id}").json()
            if job["progress"]["terminal"]:
                break
            time.sleep(0.02)
        assert job["status"] == "succeeded"
        assert seen[-1]["rescorer_model"] == "r4"
        assert seen[-1]["rescorer"] == "r4"
        assert job["rescorer_model"] == "r4"
        for field in R4_FIELDS:
            assert field in job
        assert job["confidence_tier"] == "high"
        schema = client.get("/openapi.json").json()
        for name in ("DockingJobSubmission", "DockingBatchSubmission"):
            props = schema["components"]["schemas"][name]["properties"]
            assert "rescorer_model" in props
            assert set(props["rescorer_model"]["enum"]) == {"r35", "r4"}
            assert props["rescorer_model"]["x-betelgeuze-maturity"] == {
                "r35": "beta_default",
                "r4": "beta",
            }
            for field in R4_FIELDS:
                assert field in props["rescorer_model"]["description"]
        assert "rescorer_model='r4'" in schema["info"]["description"]


def test_cli_r4_flag_forwarding_and_aliases(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    receptor = tmp_path / "receptor.pdb"
    ligand = tmp_path / "ligand.sdf"
    receptor.write_text(RECEPTOR_PDB)
    ligand.write_text(LIGAND_SDF)
    recorded: list[dict] = []

    def fake_pipeline(*args, **kwargs):
        recorded.append(dict(kwargs))
        return {"status": "ok", "claim_safe": False}

    monkeypatch.setattr(dp, "run_docking_pipeline", fake_pipeline)
    base = [
        "--receptor",
        str(receptor),
        "--ligand",
        str(ligand),
        "--out-dir",
        str(tmp_path / "out"),
    ]
    assert app_cli._run_dock([*base, "--rescorer", "r4"]) == 0
    capsys.readouterr()
    assert recorded[-1]["rescorer_model"] == "r4"
    assert recorded[-1]["rescorer_r2_enabled"] is True
    assert recorded[-1]["rescorer_r3_model"] is None
    assert app_cli._run_dock([*base, "--rescorer-model", "r4"]) == 0
    capsys.readouterr()
    assert recorded[-1]["rescorer_model"] == "r4"
    # Default r35 path forwards no rescorer_model override.
    assert app_cli._run_dock(base) == 0
    capsys.readouterr()
    assert "rescorer_model" not in recorded[-1]
    # Legacy r35 flag keeps its prior r2/r3 forwarding shape.
    assert app_cli._run_dock([*base, "--rescorer", "r35"]) == 0
    capsys.readouterr()
    assert recorded[-1]["rescorer_r3_model"] == "r35"
    assert "rescorer_model" not in recorded[-1]
    # Conflict fails closed as invalid input.
    with pytest.raises(app_cli.FacadeError) as exc_info:
        app_cli._run_dock(
            [*base, "--rescorer", "r35", "--rescorer-model", "r4"]
        )
    assert exc_info.value.code == "invalid_rescorer_model"
    # Product docking CLI routes --rescorer-model to the app dock entrypoint.
    routed: list[list[str]] = []
    monkeypatch.setattr(
        app_cli,
        "_run_dock",
        lambda args: routed.append(list(args)) or 0,
    )
    assert docking_cli.main(["--receptor", "r.pdb", "--rescorer-model", "r4"]) == 0
    assert routed and "--rescorer-model" in routed[-1]


def test_real_pipeline_r4_json_csv_sdf_receipt_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_r4_module(monkeypatch, tmp_path / "r4")
    fixture_receptor = (
        ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "asg_heavy.pdb"
    )
    fixture_ligand = (
        ROOT / "tests" / "fixtures" / "prepared_peptide_v1" / "ethanol_explicit.sdf"
    )
    out_dir = tmp_path / "out"
    result = dp.run_docking_pipeline(
        fixture_receptor,
        fixture_ligand,
        out_dir,
        pocket={"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]},
        top_k=2,
        refine=False,
        max_conformers=1,
        scorer_version="v2",
        search_engine="ils",
        ils_exhaustiveness=1,
        ils_mc_steps=0,
        ils_n_polish=1,
        ils_thread_count=1,
        rescorer_r2_enabled=True,
        rescorer_r2_model=None,
        rescorer_r3_model=None,
        rescorer_model="r4",
    )
    assert result["status"] == "ok", result.get("error")
    assert result["claim_safe"] is False
    assert result["rescorer_model"] == "r4"
    for field in R4_FIELDS:
        assert field in result
    assert len(result["ranking"]) >= 1
    for pose in result["ranking"]:
        for field in R4_FIELDS:
            assert field in pose
        assert pose["confidence_tier"] in {"high", "medium", "low"}
        assert pose["applicability_warning"] == "scope-limited test warning"
    assert result["outputs"]["rescorer_r4_summary_csv"] == (
        "rescorer_r4_summary.csv"
    )
    csv_path = out_dir / "rescorer_r4_summary.csv"
    rows = list(csv.DictReader(csv_path.open(encoding="utf-8")))
    assert len(rows) == len(result["ranking"])
    for row in rows:
        for column in (
            "rescorer_r4_pose_score",
            "rescorer_r4_predicted_pKd",
            "rescorer_r4_vs_rank_score",
            "rescorer_r4_confidence_tier",
            "rescorer_r4_applicability_warning",
            "pose_score",
            "predicted_pKd",
            "vs_rank_score",
            "confidence_tier",
            "applicability_warning",
        ):
            assert column in row
        assert row["claim_safe"] == "false"
        assert row["rescorer_r4_confidence_tier"] == "high"
    sdf_text = (out_dir / "top_poses.sdf").read_text(encoding="utf-8")
    for tag in (
        "BETELGEUZE_POSE_SCORE",
        "BETELGEUZE_PREDICTED_PKD",
        "BETELGEUZE_VS_RANK_SCORE",
        "BETELGEUZE_CONFIDENCE_TIER",
        "BETELGEUZE_APPLICABILITY_WARNING",
    ):
        assert tag in sdf_text
    assert "scope-limited test warning" in sdf_text
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    receipt = json.loads((out_dir / "receipt.json").read_text(encoding="utf-8"))
    for document in (summary, receipt):
        for field in R4_FIELDS:
            assert field in document
        assert document["rescorer_r4"]["enabled"] is True
        if "claim_safe" in document:
            assert document["claim_safe"] is False


def test_rescorer_kwargs_default_r35_unchanged() -> None:
    assert commercial_app._rescorer_kwargs("r35") == {
        "rescorer_r2_enabled": True,
        "rescorer_r2_model": "default",
        "rescorer_r3_model": "r35",
    }
    assert commercial_app._rescorer_kwargs("r4") == {
        "rescorer_r2_enabled": True,
        "rescorer_r2_model": "default",
        "rescorer_r3_model": None,
        "rescorer_model": "r4",
    }
