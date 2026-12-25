"""Step 10 Wave 10B W2: R4-PoseVS dual-output rescorer contract wiring."""

from __future__ import annotations

import csv
import importlib
import json
import math
import sys
import types
from pathlib import Path
import subprocess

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
    # Module unavailable path (simulated module name; real module is valid on
    # merged main and must not be deleted from sys.modules).
    with monkeypatch.context() as context:
        context.setattr(
            dp,
            "R4_RESCORER_MODULE",
            "betelgeuze_engine_v2.docking._missing_r4_for_test",
        )
        probe = dp.r4_rescorer_availability()
        assert probe["available"] is False
        assert probe["error_code"] == "rescorer_unavailable"
        assert "module unavailable" in probe["reason"]
    # Sibling weights JSON missing path (real module present, wrong filename).
    with monkeypatch.context() as context:
        context.setattr(
            dp,
            "R4_RESCORER_WEIGHTS_FILENAME",
            "missing_rescorer_r4_weights_for_test.json",
        )
        missing_weights = dp.r4_rescorer_availability()
        assert missing_weights["available"] is False
        assert "weights JSON missing" in missing_weights["reason"]
    # Loader failure path (real module import + weights valid, loader raises).
    real_module = importlib.import_module(R4_MODULE)

    def _raising_loader(path=None):
        raise RuntimeError("forced loader failure")

    with monkeypatch.context() as context:
        context.setattr(real_module, "load_r4_rescorer", _raising_loader)
        failed_loader = dp.r4_rescorer_availability()
        assert failed_loader["available"] is False
        assert "load_r4_rescorer failed" in failed_loader["reason"]

    # Real merged-main module/weights/loader is available after restores.
    assert dp.r4_rescorer_availability()["available"] is True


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
    # Force genuine fail-closed path without assuming the real module is
    # broken: keep real module importable but point sibling JSON check at a
    # missing file.
    monkeypatch.setattr(
        dp,
        "R4_RESCORER_WEIGHTS_FILENAME",
        "missing_rescorer_r4_weights_for_api_test.json",
    )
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


def test_real_r4_pipeline_e2e_fields_artifacts_and_warning_contract(
    tmp_path: Path,
) -> None:
    """Real merged-main R4 module/weights through full CPU pipeline."""

    availability = dp.r4_rescorer_availability()
    assert availability["available"] is True, availability
    out_dir = tmp_path / "real_r4_out"
    result = dp.run_docking_pipeline(
        ROOT / "tests/fixtures/step9_w2/1crn_protein.pdb",
        ROOT / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf",
        out_dir,
        pocket={"center": [9.269, 9.787, 6.967], "size": [24.0, 24.0, 24.0]},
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
    for flag in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
        "scientific_validity_green",
        "product_qualified",
    ):
        assert result["rescorer_r4"][flag] is False
    assert result["rescorer_model"] == "r4"
    for field in ("pose_score", "predicted_pKd", "vs_rank_score"):
        assert isinstance(result[field], (int, float))
        assert not isinstance(result[field], bool)
        assert math.isfinite(float(result[field]))
    assert result["confidence_tier"] in {"high", "medium", "low"}
    warning = result["applicability_warning"]
    assert warning is None or isinstance(warning, str)
    assert len(result["ranking"]) >= 1
    for pose in result["ranking"]:
        for field in R4_FIELDS:
            assert field in pose
        for field in ("pose_score", "predicted_pKd", "vs_rank_score"):
            assert math.isfinite(float(pose[field]))
        assert pose["confidence_tier"] in {"high", "medium", "low"}
        assert pose["applicability_warning"] is None or isinstance(
            pose["applicability_warning"], str
        )
        assert "rescorer_r3_score" not in pose
    # Explicit warning=None contract: tag exists with empty value and SDF
    # serialization remains valid.
    props = dp._sdf_pose_properties(
        {
            "score": -1.0,
            "candidate_id": "pose_none_warning",
            "pose_score": -1.0,
            "predicted_pKd": 4.0,
            "vs_rank_score": -4.0,
            "confidence_tier": "medium",
            "applicability_warning": None,
            "validity": {"valid": True},
        },
        rank=1,
    )
    assert props["BETELGEUZE_APPLICABILITY_WARNING"] == ""
    assert props["BETELGEUZE_CONFIDENCE_TIER"] == "medium"
    # JSON summary/receipt contract.
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    receipt = json.loads((out_dir / "receipt.json").read_text(encoding="utf-8"))
    for document in (summary, receipt):
        for field in R4_FIELDS:
            assert field in document
        assert document["rescorer_r4"]["enabled"] is True
        if "claim_safe" in document:
            assert document["claim_safe"] is False
        assert document["rescorer_r4"]["claim_safe"] is False
        assert document["rescorer_r4"]["calibrated"] is False
        assert document["rescorer_r4"]["scientifically_validated"] is False
        assert "rescorer_r3" not in document
    # CSV contract.
    csv_path = out_dir / "rescorer_r4_summary.csv"
    assert result["outputs"]["rescorer_r4_summary_csv"] == csv_path.name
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
        assert math.isfinite(float(row["rescorer_r4_pose_score"]))
        assert math.isfinite(float(row["rescorer_r4_predicted_pKd"]))
        assert math.isfinite(float(row["rescorer_r4_vs_rank_score"]))
        assert row["rescorer_r4_confidence_tier"] in {
            "high",
            "medium",
            "low",
        }
    # SDF contract with real warning value (or empty if None).
    sdf_text = (out_dir / "top_poses.sdf").read_text(encoding="utf-8")
    for tag in (
        "BETELGEUZE_POSE_SCORE",
        "BETELGEUZE_PREDICTED_PKD",
        "BETELGEUZE_VS_RANK_SCORE",
        "BETELGEUZE_CONFIDENCE_TIER",
        "BETELGEUZE_APPLICABILITY_WARNING",
    ):
        assert tag in sdf_text
    if warning is not None:
        assert warning in sdf_text
    assert "BETELGEUZE_CLAIM_SAFE" in sdf_text
    assert "false" in sdf_text


def test_real_r4_pipeline_zero_torch_subprocess(tmp_path: Path) -> None:
    out_dir = tmp_path / "zero_torch"
    code = (
        "import json, sys\n"
        "sys.modules['torch'] = None\n"
        "from pathlib import Path\n"
        "from betelgeuze_app.docking_pipeline import run_docking_pipeline\n"
        f"root = Path({str(ROOT)!r})\n"
        f"out = Path({str(out_dir)!r})\n"
        "res = run_docking_pipeline(root/'tests/fixtures/prepared_peptide_v1/asg_heavy.pdb', "
        "root/'tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf', out, "
        "pocket={'center': [0.0, 0.0, 0.0], 'size': [12.0, 12.0, 12.0]}, "
        "top_k=1, refine=False, max_conformers=1, scorer_version='v2', "
        "search_engine='ils', ils_exhaustiveness=1, ils_mc_steps=0, "
        "ils_n_polish=1, ils_thread_count=1, rescorer_r2_enabled=True, "
        "rescorer_r2_model=None, rescorer_r3_model=None, rescorer_model='r4')\n"
        "assert res['status'] == 'ok', res.get('error')\n"
        "assert sys.modules.get('torch') is None\n"
        "print(json.dumps({k: res[k] for k in "
        "('pose_score','predicted_pKd','vs_rank_score','confidence_tier',"
        "'applicability_warning')}, sort_keys=True))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
        env={
            **__import__("os").environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(ROOT),
            "LD_LIBRARY_PATH": "",
            "ULIMIT_NOFILE": "4096",
        },
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert math.isfinite(float(payload["pose_score"]))
    assert math.isfinite(float(payload["predicted_pKd"]))
    assert math.isfinite(float(payload["vs_rank_score"]))
    assert payload["confidence_tier"] in {"high", "medium", "low"}


def test_real_r4_cli_real_job_outputs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out_dir = tmp_path / "cli_real_r4"
    rc = app_cli.main(
        [
            "dock",
            "--receptor",
            str(ROOT / "tests/fixtures/step9_w2/1crn_protein.pdb"),
            "--ligand",
            str(
                ROOT
                / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf"
            ),
            "--out-dir",
            str(out_dir),
            "--pocket",
            json.dumps(
                {"center": [9.269, 9.787, 6.967], "size": [24.0, 24.0, 24.0]}
            ),
            "--rescorer",
            "r4",
            "--top-k",
            "2",
            "--conformers",
            "1",
            "--no-refine",
            "--ils-exhaustiveness",
            "1",
            "--ils-n-polish",
            "1",
            "--ils-thread-count",
            "1",
        ]
    )
    assert rc == 0
    printed = json.loads(capsys.readouterr().out)
    for field in R4_FIELDS:
        assert field in printed
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["status"] == "ok"
    assert summary["rescorer_model"] == "r4"
    assert summary["claim_safe"] is False
    for field in ("pose_score", "predicted_pKd", "vs_rank_score"):
        assert math.isfinite(float(summary[field]))
    assert summary["confidence_tier"] in {"high", "medium", "low"}
    assert (out_dir / "rescorer_r4_summary.csv").is_file()
    sdf_text = (out_dir / "top_poses.sdf").read_text(encoding="utf-8")
    for tag in (
        "BETELGEUZE_POSE_SCORE",
        "BETELGEUZE_PREDICTED_PKD",
        "BETELGEUZE_VS_RANK_SCORE",
        "BETELGEUZE_CONFIDENCE_TIER",
        "BETELGEUZE_APPLICABILITY_WARNING",
    ):
        assert tag in sdf_text
    receipt = json.loads((out_dir / "receipt.json").read_text(encoding="utf-8"))
    for field in R4_FIELDS:
        assert field in receipt
    assert receipt["rescorer_r4"]["enabled"] is True


def test_real_r4_api_single_and_batch_real_executor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_api_env(monkeypatch)
    receptor = (
        ROOT / "tests/fixtures/prepared_peptide_v1/asg_heavy.pdb"
    ).read_text(encoding="utf-8")
    ligand = (
        ROOT / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf"
    ).read_text(encoding="utf-8")
    common = {
        "pocket": {"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]},
        "top_k": 1,
        "refine": False,
        "max_conformers": 1,
    }
    with TestClient(create_app(work_dir=tmp_path / "api")) as client:
        single = client.post(
            "/api/v1/docking/jobs",
            json={
                "receptor": {"filename": "asg.pdb", "content": receptor},
                "ligand": {"filename": "ligand.sdf", "content": ligand},
                "rescorer_model": "r4",
                **common,
            },
        )
        assert single.status_code == 202, single.text
        assert single.json()["options"]["rescorer_model"] == "r4"
        batch = client.post(
            "/api/v1/docking/batches",
            json={
                "receptor": {"filename": "asg.pdb", "content": receptor},
                "ligands": [
                    {"filename": "ligand_1.sdf", "content": ligand},
                    {"filename": "ligand_2.sdf", "content": ligand},
                ],
                "rescorer_model": "r4",
                **common,
            },
        )
        assert batch.status_code == 202, batch.text
        assert batch.json()["options"]["rescorer_model"] == "r4"
        # Default r35 job path remains accepted/unchanged.
        default = client.post(
            "/api/v1/docking/jobs",
            json={
                "receptor": {"filename": "asg.pdb", "content": receptor},
                "ligand": {"filename": "ligand.sdf", "content": ligand},
                **common,
            },
        )
        assert default.status_code == 202, default.text
        assert default.json()["rescorer"] == "r35"
        assert "rescorer_model" not in default.json()
        assert "rescorer_model" not in default.json()["options"]
        import time

        def _wait_job(job_id: str) -> dict:
            deadline = time.monotonic() + 60.0
            while time.monotonic() < deadline:
                payload = client.get(
                    f"/api/v1/docking/jobs/{job_id}"
                ).json()
                if payload["progress"]["terminal"]:
                    return payload
                time.sleep(0.02)
            raise AssertionError(f"job {job_id} did not finish")

        single_job = _wait_job(single.json()["job_id"])
        assert single_job["status"] == "succeeded", single_job.get("error")
        assert single_job["rescorer_model"] == "r4"
        for field in R4_FIELDS:
            assert field in single_job
        for field in ("pose_score", "predicted_pKd", "vs_rank_score"):
            assert math.isfinite(float(single_job[field]))
        assert single_job["confidence_tier"] in {"high", "medium", "low"}
        for artifact in (
            "summary.json",
            "receipt.json",
            "top_poses.sdf",
            "rescorer_r4_summary.csv",
        ):
            assert artifact in single_job["artifacts"]
        sdf_response = client.get(
            f"/api/v1/docking/jobs/{single_job['job_id']}/artifacts/top_poses.sdf"
        )
        assert sdf_response.status_code == 200
        for tag in (
            "BETELGEUZE_POSE_SCORE",
            "BETELGEUZE_PREDICTED_PKD",
            "BETELGEUZE_VS_RANK_SCORE",
            "BETELGEUZE_CONFIDENCE_TIER",
            "BETELGEUZE_APPLICABILITY_WARNING",
        ):
            assert tag in sdf_response.text
        csv_response = client.get(
            f"/api/v1/docking/jobs/{single_job['job_id']}/artifacts/rescorer_r4_summary.csv"
        )
        assert csv_response.status_code == 200
        assert "rescorer_r4_pose_score" in csv_response.text
        batch_id = batch.json()["batch_id"]
        deadline = time.monotonic() + 90.0
        batch_payload: dict = {}
        while time.monotonic() < deadline:
            batch_payload = next(
                item
                for item in client.get("/api/v1/docking/batches").json()[
                    "batches"
                ]
                if item["batch_id"] == batch_id
            )
            if batch_payload["jobs"] and all(
                job["progress"]["terminal"]
                for job in batch_payload["jobs"]
            ):
                break
            time.sleep(0.02)
        assert batch_payload["status"] == "succeeded"
        assert len(batch_payload["jobs"]) == 2
        for job in batch_payload["jobs"]:
            assert job["status"] == "succeeded", job.get("error")
            assert job["rescorer_model"] == "r4"
            for field in R4_FIELDS:
                assert field in job
            for field in ("pose_score", "predicted_pKd", "vs_rank_score"):
                assert math.isfinite(float(job[field]))
            assert "rescorer_r4_summary.csv" in job["artifacts"]
            assert "top_poses.sdf" in job["artifacts"]
        default_job = _wait_job(default.json()["job_id"])
        assert default_job["status"] == "succeeded", default_job.get("error")
        assert default_job["rescorer"] == "r35"
        assert "rescorer_model" not in default_job
        for field in R4_FIELDS:
            assert field not in default_job
        assert "rescorer_r4" not in (default_job.get("summary") or {})


def test_real_r4_pipeline_fail_closed_when_weights_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        dp,
        "R4_RESCORER_WEIGHTS_FILENAME",
        "missing_rescorer_r4_weights_pipeline_test.json",
    )
    out_dir = tmp_path / "fail_closed"
    result = dp.run_docking_pipeline(
        ROOT / "tests/fixtures/prepared_peptide_v1/asg_heavy.pdb",
        ROOT / "tests/fixtures/prepared_peptide_v1/ethanol_explicit.sdf",
        out_dir,
        pocket={"center": [0.0, 0.0, 0.0], "size": [12.0, 12.0, 12.0]},
        top_k=1,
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
    assert result["status"] == "failed"
    assert result["error_code"] == "rescorer_unavailable"
    assert result["claim_safe"] is False
    assert result["ranking"] == []
    assert "rescorer_r4" not in result
