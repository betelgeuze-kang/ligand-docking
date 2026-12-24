"""Step7 Track B: API SMILES + pH-aware preparation and 100-ligand batch stress."""

from __future__ import annotations

import json
import importlib
import importlib.util
from pathlib import Path
import sys
import threading
import time
import types

import pytest
from fastapi.testclient import TestClient

import api.commercial_app as commercial_app
from api.commercial_app import create_app
from api.job_store import SQLiteJobStore

RECEPTOR_PDB = (
    "ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C\n"
    "END\n"
)
TOP_POSES_SDF = "top pose\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n$$$$\n"
TOP_POSES_PDB = "MODEL        1\n" + RECEPTOR_PDB + "ENDMDL\n"


@pytest.fixture(autouse=True)
def _deterministic_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.delenv("PRODUCT_API_TOKEN", raising=False)
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    monkeypatch.setenv("PRODUCT_API_METRICS_ENABLED", "1")
    monkeypatch.delenv("PRODUCT_API_MAX_PAYLOAD_BYTES", raising=False)


def _fake_sdf(smiles: str, policy: str, charge: int) -> str:
    return (
        f"{smiles}\n"
        "  betelgeuze-smiles-prep\n"
        "\n"
        "  1  0  0  0  0  0  0  0  0  0999 V2000\n"
        "    0.0000    0.0000    0.0000 C   0  0  0  0  0  0  0  0  0  0  0  0\n"
        "M  END\n"
        ">  <INPUT_SMILES>\n"
        f"{smiles}\n"
        "\n"
        ">  <PROTONATION_POLICY>\n"
        f"{policy}\n"
        "\n"
        ">  <FORMAL_CHARGE>\n"
        f"{charge}\n"
        "\n"
        "$$$$\n"
    )


def _install_fake_smiles_prep(
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, object]:
    module = types.ModuleType("betelgeuze_engine_v2.io.smiles_prep")
    calls: list[dict[str, object]] = []
    lock = threading.Lock()

    def prepare_ligand_from_smiles(
        smiles: str,
        *,
        ph: float = 7.4,
        protonation_policy: str = "off",
        seed: int = 2026,
    ) -> dict[str, object]:
        with lock:
            calls.append(
                {
                    "smiles": smiles,
                    "ph": float(ph),
                    "protonation_policy": protonation_policy,
                }
            )
        if smiles == "NOTIMPL":
            raise NotImplementedError("fake prep not implemented")
        if smiles == "RAISE":
            raise RuntimeError("fake prep exploded")
        if smiles.startswith("FAIL:"):
            error_code = smiles.split(":", 1)[1]
            return {
                "status": "failed",
                "error_code": error_code,
                "error": f"molecular preparation failure: {error_code}",
                "claim_safe": False,
                "calibrated": False,
                "scientifically_validated": False,
            }
        if smiles in {"C1CC", "INVALID"} or "INVALID" in smiles:
            return {
                "status": "failed",
                "error_code": "invalid_smiles",
                "error": f"invalid SMILES: {smiles}",
                "claim_safe": False,
                "calibrated": False,
                "scientifically_validated": False,
            }
        applied = protonation_policy == "ph74_heuristic"
        rules = ["carboxylate_deprotonation"] if applied else []
        charge = -1 if applied else 0
        sdf_text = _fake_sdf(smiles, protonation_policy, charge)
        return {
            "status": "ok",
            "error_code": "",
            "error": "",
            "input_smiles": smiles,
            "canonical_smiles": smiles,
            "prepared_smiles": f"{smiles}.[H+]" if applied else smiles,
            "protonation_policy": protonation_policy,
            "ph": float(ph),
            "protonation_applied": applied,
            "protonation_rules_applied": rules,
            "formal_charge": charge,
            "stereochemistry_status": "not_applicable",
            "stereo_warnings": [],
            "salt_stripped": False,
            "tautomer_normalized": False,
            "conformer_method": "ils_direct_input_single_conformer",
            "sdf_text": sdf_text,
            "sdf_filename": "prepared_ligand.sdf",
            "heavy_atoms": max(1, len(smiles)),
            "rotatable_bonds": 0,
            "seed": seed,
            "claim_safe": False,
            "calibrated": False,
            "scientifically_validated": False,
        }

    module.prepare_ligand_from_smiles = prepare_ligand_from_smiles  # type: ignore[attr-defined]
    monkeypatch.setitem(
        sys.modules,
        "betelgeuze_engine_v2.io.smiles_prep",
        module,
    )
    return {"calls": calls, "module": module}


def _make_executor(
    calls: list[dict[str, object]] | None = None,
    *,
    fail_smiles: str | None = None,
):
    def executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        ligand_text = ligand_path.read_text(encoding="utf-8")
        if calls is not None:
            calls.append(
                {
                    "receptor": receptor_path,
                    "ligand_path": ligand_path,
                    "ligand_name": ligand_path.name,
                    "ligand_suffix": ligand_path.suffix,
                    "ligand_text": ligand_text,
                    "kwargs": dict(kwargs),
                }
            )
        if fail_smiles is not None and (
            f">  <INPUT_SMILES>\n{fail_smiles}\n" in ligand_text
        ):
            raise RuntimeError(f"injected executor failure for {fail_smiles}")
        summary = {
            "status": "succeeded",
            "claim_safe": False,
            "ranking": [{"rank": 1, "score": -7.5}],
        }
        (out_dir / "summary.json").write_text(
            json.dumps(summary),
            encoding="utf-8",
        )
        (out_dir / "top_poses.sdf").write_text(TOP_POSES_SDF, encoding="utf-8")
        (out_dir / "top_poses.pdb").write_text(TOP_POSES_PDB, encoding="utf-8")
        return summary

    return executor


def _job_payload(*, smiles: str | None = "CCO", **extra) -> dict[str, object]:
    body: dict[str, object] = {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
    }
    if smiles is not None:
        body["ligand_smiles"] = smiles
    body.update(extra)
    return body


def _upload_payload(**extra) -> dict[str, object]:
    body: dict[str, object] = {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
        "ligand": {
            "filename": "ligand.sdf",
            "content": "ligand\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n",
        },
    }
    body.update(extra)
    return body


def _batch_payload(*, smiles=None, ligands=None, **extra) -> dict[str, object]:
    body: dict[str, object] = {
        "receptor": {"filename": "receptor.pdb", "content": RECEPTOR_PDB},
    }
    if smiles is not None:
        body["ligand_smiles"] = smiles
    if ligands is not None:
        body["ligands"] = ligands
    body.update(extra)
    return body


def _wait_terminal(client: TestClient, job_id: str, timeout: float = 15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/docking/jobs/{job_id}")
        assert response.status_code == 200, response.text
        payload = response.json()
        if payload["progress"]["terminal"]:
            return payload
        time.sleep(0.01)
    raise AssertionError("job did not reach a terminal state")


def _wait_batch_terminal(
    client: TestClient,
    batch_id: str,
    timeout: float = 60.0,
):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get("/api/v1/docking/batches")
        assert response.status_code == 200, response.text
        batches = response.json()["batches"]
        batch = next(
            (item for item in batches if item["batch_id"] == batch_id),
            None,
        )
        assert batch is not None
        if batch["jobs"] and all(
            job["progress"]["terminal"] for job in batch["jobs"]
        ):
            return batch
        time.sleep(0.02)
    raise AssertionError("batch did not reach a terminal state")


def _metric_value(text: str, metric: str, *, labels: dict[str, str] | None = None) -> float:
    total = 0.0
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        if not (line.startswith(f"{metric}{{") or line.startswith(f"{metric} ")):
            continue
        if labels and not all(
            f'{key}="{value}"' in line for key, value in labels.items()
        ):
            continue
        total += float(line.rsplit(" ", 1)[1])
    return total


def _assert_claim_flags_false(payload: dict) -> None:
    for key in (
        "claim_safe",
        "calibrated",
        "scientifically_validated",
    ):
        assert payload[key] is False, (key, payload)


def test_single_smiles_job_preparation_artifacts_and_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _install_fake_smiles_prep(monkeypatch)
    calls: list[dict[str, object]] = []
    app = create_app(work_dir=tmp_path, executor=_make_executor(calls))
    with TestClient(app) as client:
        health = client.get("/api/v1/health").json()
        assert health["smiles_prep"] is True
        policy = health["smiles_prep_policy"]
        assert policy["enabled"] is True
        assert policy["protonation_policies"] == ["off", "ph74_heuristic"]
        assert policy["default_protonation_policy"] == "off"
        assert policy["legacy_policy_id"] == "ph74_heuristic"
        assert policy["prepare_ph_min"] == 0.0
        assert policy["prepare_ph_max"] == 14.0
        assert policy["default_prepare_ph"] == 7.4
        assert "pH-aware approximate-pKa heuristic" in policy["heuristic"]
        assert "requested prepare_ph" in policy["heuristic"]
        assert "not fixed pH 7.4" in policy["legacy_policy_meaning"]
        assert policy["uncalibrated"] is True
        assert policy["claim_safe"] is False
        assert policy["calibrated"] is False
        assert policy["scientifically_validated"] is False
        response = client.post(
            "/api/v1/docking/jobs",
            json=_job_payload(
                smiles="CCO",
                prepare_ph=7.4,
                protonation_policy="ph74_heuristic",
            ),
        )
        assert response.status_code == 202, response.text
        submitted = response.json()
        assert submitted["options"]["prepare_ph"] == 7.4
        assert submitted["options"]["protonation_policy"] == "ph74_heuristic"
        job_id = submitted["job_id"]
        job = _wait_terminal(client, job_id)
        assert job["status"] == "succeeded"
        assert job["claim_safe"] is False
        _assert_claim_flags_false(job)
        assert job["ligand_filename"] == "prepared_ligand.sdf"
        preparation = job["preparation"]
        assert isinstance(preparation, dict)
        assert preparation["input_smiles"] == "CCO"
        assert preparation["canonical_smiles"] == "CCO"
        assert preparation["prepared_smiles"] == "CCO.[H+]"
        assert preparation["ph"] == 7.4
        assert preparation["protonation_policy"] == "ph74_heuristic"
        assert preparation["protonation_applied"] is True
        assert preparation["protonation_rules_applied"] == ["carboxylate_deprotonation"]
        assert preparation["formal_charge"] == -1
        assert preparation["sdf_filename"] == "prepared_ligand.sdf"
        assert preparation["artifact_ready"] is True
        assert preparation["prepared_ligand_sdf_available"] is True
        assert preparation["preparation_metadata_available"] is True
        assert "sdf_text" not in preparation
        _assert_claim_flags_false(preparation)
        assert {
            "prepared_ligand.sdf",
            "preparation.json",
            "summary.json",
            "top_poses.sdf",
            "top_poses.pdb",
        } <= set(job["artifacts"])

        assert calls
        assert calls[-1]["ligand_suffix"] == ".sdf"
        assert calls[-1]["ligand_name"] == "ligand.sdf"
        assert ">  <INPUT_SMILES>\nCCO\n" in str(calls[-1]["ligand_text"])
        assert state["calls"][-1] == {
            "smiles": "CCO",
            "ph": 7.4,
            "protonation_policy": "ph74_heuristic",
        }

        sdf_artifact = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/prepared_ligand.sdf"
        )
        assert sdf_artifact.status_code == 200
        assert sdf_artifact.headers["content-type"].startswith(
            "chemical/x-mdl-sdfile"
        )
        assert "attachment" in sdf_artifact.headers["content-disposition"]
        assert sdf_artifact.text == _fake_sdf("CCO", "ph74_heuristic", -1)

        prep_artifact = client.get(
            f"/api/v1/docking/jobs/{job_id}/artifacts/preparation.json"
        )
        assert prep_artifact.status_code == 200
        assert prep_artifact.headers["content-type"].startswith("application/json")
        persisted = prep_artifact.json()
        assert persisted["input_smiles"] == "CCO"
        assert persisted["protonation_policy"] == "ph74_heuristic"
        assert persisted["protonation_applied"] is True
        assert persisted["protonation_rules_applied"] == ["carboxylate_deprotonation"]
        assert persisted["formal_charge"] == -1
        assert persisted["sdf_filename"] == "prepared_ligand.sdf"
        assert "sdf_text" not in persisted
        _assert_claim_flags_false(persisted)

        runtime = app.state.commercial_runtime
        record = runtime.store.get_job(job_id)
        assert record is not None
        request = record["request"]
        assert request["ligand_source"] == "smiles"
        assert request["preparation"]["ph"] == 7.4
        assert request["preparation"]["protonation_policy"] == "ph74_heuristic"
        assert request["preparation"]["formal_charge"] == -1
        assert "sdf_text" not in request["preparation"]

        # Default policy off and default pH preserve the input preparation.
        response = client.post(
            "/api/v1/docking/jobs",
            json=_job_payload(smiles="CCN"),
        )
        assert response.status_code == 202, response.text
        default_job = _wait_terminal(client, response.json()["job_id"])
        assert default_job["status"] == "succeeded"
        default_prep = default_job["preparation"]
        assert default_prep["ph"] == 7.4
        assert default_prep["protonation_policy"] == "off"
        assert default_prep["protonation_applied"] is False
        assert default_prep["protonation_rules_applied"] == []
        assert default_prep["formal_charge"] == 0
        assert default_prep["prepared_smiles"] == "CCN"
        assert state["calls"][-1] == {
            "smiles": "CCN",
            "ph": 7.4,
            "protonation_policy": "off",
        }

        # Upload jobs keep the existing SDF path and expose preparation=None.
        uploaded = client.post("/api/v1/docking/jobs", json=_upload_payload())
        assert uploaded.status_code == 202, uploaded.text
        uploaded_job = _wait_terminal(client, uploaded.json()["job_id"])
        assert uploaded_job["status"] == "succeeded"
        assert uploaded_job["preparation"] is None
        assert uploaded_job["ligand_filename"] == "ligand.sdf"
        assert "prepared_ligand.sdf" not in uploaded_job["artifacts"]


def test_single_and_batch_schema_validation_rejects_bad_sources_and_ph(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_smiles_prep(monkeypatch)
    app = create_app(work_dir=tmp_path, executor=_make_executor())
    with TestClient(app) as client:
        upload = {
            "filename": "ligand.sdf",
            "content": "ligand\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n",
        }
        invalid_jobs = [
            _job_payload(smiles=None),
            _job_payload(smiles="CCO", ligand=upload),
            _job_payload(smiles="   "),
            _job_payload(smiles=""),
            _job_payload(smiles="CCO", prepare_ph=True),
            _job_payload(smiles="CCO", prepare_ph="7.4"),
            _job_payload(smiles="CCO", prepare_ph=-0.1),
            _job_payload(smiles="CCO", prepare_ph=14.1),
            _job_payload(smiles="CCO", prepare_ph="nan"),
            _job_payload(smiles="CCO", protonation_policy="unknown"),
            _job_payload(smiles="CCO", protonation_policy=1),
            {"receptor": {"filename": "r.pdb", "content": RECEPTOR_PDB}},
        ]
        for body in invalid_jobs:
            response = client.post("/api/v1/docking/jobs", json=body)
            assert response.status_code == 422, (body, response.text)

        invalid_batches = [
            _batch_payload(smiles=None, ligands=None),
            _batch_payload(
                smiles=["CCO"],
                ligands=[{"filename": "ligand.sdf", "content": upload["content"]}],
            ),
            _batch_payload(smiles=[]),
            _batch_payload(smiles=""),
            _batch_payload(smiles="   \n  "),
            _batch_payload(smiles=["CCO", ""]),
            _batch_payload(smiles=["CCO", 123]),
            _batch_payload(smiles=["CCO"] * 101),
            _batch_payload(smiles="\n".join(["CCO"] * 101)),
            _batch_payload(ligands=[]),
            _batch_payload(ligands=[upload] * 101),
            _batch_payload(smiles="CCO", prepare_ph=True),
            _batch_payload(smiles="CCO", prepare_ph=15.0),
            _batch_payload(smiles="CCO", prepare_ph="7.4"),
            _batch_payload(smiles="CCO", protonation_policy="invalid"),
        ]
        for body in invalid_batches:
            response = client.post("/api/v1/docking/batches", json=body)
            assert response.status_code == 422, (body, response.text)

        assert client.get("/api/v1/docking/jobs").json() == {"jobs": []}
        assert client.get("/api/v1/docking/batches").json() == {"batches": []}
        assert not list(tmp_path.glob("batches/*.json"))


def test_requested_prepare_ph_any_finite_value_and_validation_messages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _install_fake_smiles_prep(monkeypatch)
    with TestClient(
        create_app(work_dir=tmp_path, executor=_make_executor())
    ) as client:
        for requested_ph in (0.0, 3.25, 5.5, 14.0):
            response = client.post(
                "/api/v1/docking/jobs",
                json=_job_payload(
                    smiles="CCO",
                    prepare_ph=requested_ph,
                    protonation_policy="ph74_heuristic",
                ),
            )
            assert response.status_code == 202, (requested_ph, response.text)
            submitted = response.json()
            assert submitted["options"]["prepare_ph"] == requested_ph
            assert (
                submitted["options"]["protonation_policy"]
                == "ph74_heuristic"
            )
            job = _wait_terminal(client, submitted["job_id"])
            assert job["status"] == "succeeded"
            assert job["preparation"]["ph"] == requested_ph
            assert job["preparation"]["protonation_policy"] == "ph74_heuristic"
            assert state["calls"][-1]["ph"] == requested_ph
            assert state["calls"][-1]["protonation_policy"] == "ph74_heuristic"

        jobs_before_invalid = len(client.get("/api/v1/docking/jobs").json()["jobs"])
        for bad_ph in (True, "7.4", -0.01, 14.01, "nan", None, [7.4]):
            response = client.post(
                "/api/v1/docking/jobs",
                json=_job_payload(smiles="CCO", prepare_ph=bad_ph),
            )
            assert response.status_code == 422, (bad_ph, response.text)
            assert (
                "prepare_ph must be a finite number between 0 and 14"
                in response.text
            )
            batch_response = client.post(
                "/api/v1/docking/batches",
                json=_batch_payload(smiles=["CCO"], prepare_ph=bad_ph),
            )
            assert batch_response.status_code == 422, (bad_ph, batch_response.text)
            assert (
                "prepare_ph must be a finite number between 0 and 14"
                in batch_response.text
            )
        bad_policy = client.post(
            "/api/v1/docking/jobs",
            json=_job_payload(smiles="CCO", protonation_policy="fixed_ph"),
        )
        assert bad_policy.status_code == 422
        assert "ph74_heuristic" in bad_policy.text
        assert (
            len(client.get("/api/v1/docking/jobs").json()["jobs"])
            == jobs_before_invalid
        )
        assert client.get("/api/v1/docking/batches").json() == {"batches": []}


def test_openapi_descriptions_pH_aware_heuristic_and_hip_grid_scoring_scope(
    tmp_path: Path,
) -> None:
    with TestClient(
        create_app(work_dir=tmp_path, executor=_make_executor())
    ) as client:
        openapi = client.get("/openapi.json").json()
    info_description = openapi["info"]["description"].lower()
    assert "ph-aware approximate-pka heuristic" in info_description
    assert "not fixed ph 7.4" in info_description
    assert "uncalibrated" in info_description
    assert "not validated" in info_description
    assert "grid-scoring-only" in info_description
    assert "does not accelerate docking search" in info_description
    assert "no cpu fallback" in info_description

    schemas = openapi["components"]["schemas"]
    for schema_name, batch in (
        ("DockingJobSubmission", False),
        ("DockingBatchSubmission", True),
    ):
        properties = schemas[schema_name]["properties"]
        ph_description = properties["prepare_ph"]["description"].lower()
        assert "[0, 14]" in ph_description
        assert "finite" in ph_description
        assert "default 7.4" in ph_description
        assert "no |ph-7.4| restriction" in ph_description
        assert "not fixed ph 7.4" in ph_description
        assert "ph-aware approximate-pka heuristic" in ph_description
        assert "requested prepare_ph" in ph_description
        assert "uncalibrated" in ph_description
        assert "not scientifically validated" in ph_description
        assert "claim flags remain false" in ph_description

        policy_property = properties["protonation_policy"]
        assert policy_property["enum"] == ["off", "ph74_heuristic"]
        policy_description = policy_property["description"].lower()
        assert "'off'" in policy_description
        assert "ph74_heuristic" in policy_description
        assert "legacy" in policy_description
        assert "ph-aware approximate-pka heuristic" in policy_description
        assert "requested prepare_ph" in policy_description
        assert "not fixed ph 7.4" in policy_description
        assert "uncalibrated" in policy_description
        assert "not scientifically validated" in policy_description
        assert "claim flags remain false" in policy_description

        hip_description = properties["hip_batch"]["description"].lower()
        assert "scorerv2" in hip_description
        assert "3d affinity-grid" in hip_description
        assert "affinity-grid batch provider" in hip_description
        assert "grid-scoring-only" in hip_description
        assert "does not accelerate docking search" in hip_description
        assert "ils" in hip_description
        assert "conformer" in hip_description
        assert "fail-closed" in hip_description
        assert "no cpu fallback" in hip_description
        assert "claim flags" in hip_description

        smiles_description = properties["ligand_smiles"]["description"].lower()
        assert "smiles" in smiles_description
        assert "prepare_ph" in smiles_description
        assert "protonation_policy" in smiles_description
        assert "ph-aware approximate-pka heuristic" in smiles_description
        assert "uncalibrated" in smiles_description
        assert "prepared_ligand.sdf" in smiles_description
        assert "preparation.json" in smiles_description
        assert "error_code" in smiles_description
        assert "400" in smiles_description
        assert "claim flags remain false" in smiles_description
        if batch:
            assert "up to 100" in smiles_description
            assert ".smi" in smiles_description
        else:
            assert "single ligand smiles" in smiles_description

    job_operation = openapi["paths"]["/api/v1/docking/jobs"]["post"]
    batch_operation = openapi["paths"]["/api/v1/docking/batches"]["post"]
    for operation in (job_operation, batch_operation):
        description = operation["description"].lower()
        assert "ph-aware approximate-pka heuristic" in description
        assert "not fixed ph 7.4" in description
        assert "grid-scoring-only" in description
        assert "does not accelerate docking search" in description


def test_smiles_prep_failures_and_unavailable_module_fail_closed_400(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_smiles_prep(monkeypatch)
    app = create_app(work_dir=tmp_path / "failed", executor=_make_executor())
    with TestClient(app) as client:
        failed = client.post("/api/v1/docking/jobs", json=_job_payload(smiles="C1CC"))
        assert failed.status_code == 400
        body = failed.json()
        assert body["error_code"] == "invalid_smiles"
        assert "invalid SMILES" in body["detail"]

        batch_failed = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(smiles=["CCO", "C1CC", "CCN"]),
        )
        assert batch_failed.status_code == 400
        assert batch_failed.json()["error_code"] == "invalid_smiles"
        assert "ligand 2" in batch_failed.json()["detail"]

        not_impl_job = client.post(
            "/api/v1/docking/jobs",
            json=_job_payload(smiles="NOTIMPL"),
        )
        assert not_impl_job.status_code == 400
        assert not_impl_job.json()["error_code"] == "smiles_prep_unavailable"

        not_impl_batch = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(smiles=["CCO", "NOTIMPL"]),
        )
        assert not_impl_batch.status_code == 400
        assert not_impl_batch.json()["error_code"] == "smiles_prep_unavailable"

        raised = client.post(
            "/api/v1/docking/jobs",
            json=_job_payload(smiles="RAISE"),
        )
        assert raised.status_code == 400
        assert raised.json()["error_code"] == "smiles_prep_failed"
        assert "RuntimeError" in raised.json()["detail"]

        assert client.get("/api/v1/docking/jobs").json() == {"jobs": []}
        assert client.get("/api/v1/docking/batches").json() == {"batches": []}


def test_w1_molecular_failure_error_codes_propagate_without_partial_jobs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_smiles_prep(monkeypatch)
    with TestClient(
        create_app(work_dir=tmp_path, executor=_make_executor())
    ) as client:
        for error_code in (
            "empty_smiles",
            "rdkit_parse_failed",
            "embed_failed",
            "mmff_failed",
        ):
            response = client.post(
                "/api/v1/docking/jobs",
                json=_job_payload(smiles=f"FAIL:{error_code}"),
            )
            assert response.status_code == 400, response.text
            payload = response.json()
            assert payload["error_code"] == error_code
            assert error_code in payload["detail"]
            batch_response = client.post(
                "/api/v1/docking/batches",
                json=_batch_payload(smiles=["CCO", f"FAIL:{error_code}"]),
            )
            assert batch_response.status_code == 400, batch_response.text
            batch_payload = batch_response.json()
            assert batch_payload["error_code"] == error_code
            assert batch_payload["detail"].startswith("ligand 2:")
            assert error_code in batch_payload["detail"]
        assert client.get("/api/v1/docking/jobs").json() == {"jobs": []}
        assert client.get("/api/v1/docking/batches").json() == {"batches": []}
        assert not list(tmp_path.glob("jobs/*"))
        assert not list(tmp_path.glob("batches/*.json"))
        assert not list((tmp_path / "failed").glob("jobs/*"))

    # Module missing: health reports false and submissions fail closed with 400.
    monkeypatch.setitem(
        sys.modules,
        "betelgeuze_engine_v2.io.smiles_prep",
        None,
    )
    missing_app = create_app(
        work_dir=tmp_path / "missing",
        executor=_make_executor(),
    )
    with TestClient(missing_app) as client:
        health = client.get("/api/v1/health").json()
        assert health["smiles_prep"] is False
        missing = client.post("/api/v1/docking/jobs", json=_job_payload(smiles="CCO"))
        assert missing.status_code == 400
        assert missing.json()["error_code"] == "smiles_prep_unavailable"
        missing_batch = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(smiles=["CCO", "CCN"]),
        )
        assert missing_batch.status_code == 400
        assert missing_batch.json()["error_code"] == "smiles_prep_unavailable"
        assert client.get("/api/v1/docking/jobs").json() == {"jobs": []}
        assert client.get("/api/v1/docking/batches").json() == {"batches": []}


def test_batch_100_smiles_jobs_failure_isolation_artifacts_metrics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BETELGEUZE_MAX_CONCURRENT_JOBS", "8")
    state = _install_fake_smiles_prep(monkeypatch)
    smiles_list = [f"{'C' * (index + 1)}O" for index in range(100)]
    failing_smiles = smiles_list[37]
    calls: list[dict[str, object]] = []
    app = create_app(
        work_dir=tmp_path,
        executor=_make_executor(calls, fail_smiles=failing_smiles),
    )
    with TestClient(app) as client:
        baseline_metrics = client.get("/metrics").text
        base_succeeded = _metric_value(
            baseline_metrics,
            "betelgeuze_commercial_docking_jobs_total",
            labels={"status": "succeeded"},
        )
        base_failed = _metric_value(
            baseline_metrics,
            "betelgeuze_commercial_docking_jobs_total",
            labels={"status": "failed"},
        )
        # Use newline-separated .smi lines (string input path).
        response = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(
                smiles="\n".join(smiles_list),
                prepare_ph=7.4,
                protonation_policy="ph74_heuristic",
            ),
        )
        assert response.status_code == 202, response.text[:500]
        submitted = response.json()
        assert submitted["count"] == 100
        assert len(submitted["job_ids"]) == 100
        assert len(submitted["jobs"]) == 100
        assert submitted["jobs"][0]["preparation"]["artifact_ready"] is True
        assert submitted["jobs"][-1]["preparation"]["artifact_ready"] is True
        assert submitted["options"]["prepare_ph"] == 7.4
        assert submitted["options"]["protonation_policy"] == "ph74_heuristic"
        assert len(state["calls"]) == 100
        assert {call["smiles"] for call in state["calls"]} == set(smiles_list)
        assert all(call["ph"] == 7.4 for call in state["calls"])
        assert all(
            call["protonation_policy"] == "ph74_heuristic"
            for call in state["calls"]
        )

        batch = _wait_batch_terminal(client, submitted["batch_id"])
        assert batch["status"] == "partial_failed"
        assert batch["count"] == 100
        statuses = [job["status"] for job in batch["jobs"]]
        assert statuses.count("succeeded") == 99
        assert statuses.count("failed") == 1
        failed_jobs = [job for job in batch["jobs"] if job["status"] == "failed"]
        assert len(failed_jobs) == 1
        failed_job = failed_jobs[0]
        assert failed_job["ligand_filename"] == "prepared_ligand.sdf"
        assert "injected executor failure" in str(failed_job["error"])
        _assert_claim_flags_false(failed_job)
        assert failed_job["preparation"]["input_smiles"] == failing_smiles
        assert failed_job["preparation"]["artifact_ready"] is True
        assert {
            "prepared_ligand.sdf",
            "preparation.json",
        } <= set(failed_job["artifacts"])
        succeeded_jobs = [job for job in batch["jobs"] if job["status"] == "succeeded"]
        assert len(succeeded_jobs) == 99
        for job in succeeded_jobs:
            assert {
                "prepared_ligand.sdf",
                "preparation.json",
                "top_poses.sdf",
            } <= set(job["artifacts"])
            assert job["preparation"]["artifact_ready"] is True
            assert job["preparation"]["protonation_policy"] == "ph74_heuristic"
            assert job["preparation"]["formal_charge"] == -1
            _assert_claim_flags_false(job["preparation"])

        # One isolated failing ligand is retried deterministically and isolated.
        failed_attempts = sum(
            1
            for call in calls
            if f">  <INPUT_SMILES>\n{failing_smiles}\n" in str(call["ligand_text"])
        )
        assert failed_attempts == 3
        assert all(call["ligand_suffix"] == ".sdf" for call in calls)

        # Metrics reflect 99 succeeded and 1 exhausted failed job.
        deadline = time.monotonic() + 5
        metrics_text = ""
        while time.monotonic() < deadline:
            metrics_text = client.get("/metrics").text
            if (
                _metric_value(
                    metrics_text,
                    "betelgeuze_commercial_docking_jobs_total",
                    labels={"status": "succeeded"},
                )
                >= base_succeeded + 99
                and _metric_value(
                    metrics_text,
                    "betelgeuze_commercial_docking_jobs_total",
                    labels={"status": "failed"},
                )
                >= base_failed + 1
            ):
                break
            time.sleep(0.02)
        assert (
            _metric_value(
                metrics_text,
                "betelgeuze_commercial_docking_jobs_total",
                labels={"status": "succeeded"},
            )
            >= base_succeeded + 99
        )
        assert (
            _metric_value(
                metrics_text,
                "betelgeuze_commercial_docking_jobs_total",
                labels={"status": "failed"},
            )
            >= base_failed + 1
        )

        # Artifact endpoint serves prepared files securely for a succeeded child.
        sample = succeeded_jobs[0]
        prepared_artifact = client.get(
            f"/api/v1/docking/jobs/{sample['job_id']}/artifacts/prepared_ligand.sdf"
        )
        assert prepared_artifact.status_code == 200
        assert prepared_artifact.headers["content-type"].startswith(
            "chemical/x-mdl-sdfile"
        )
        assert "$$$$" in prepared_artifact.text
        prep_artifact = client.get(
            f"/api/v1/docking/jobs/{sample['job_id']}/artifacts/preparation.json"
        )
        assert prep_artifact.status_code == 200
        assert prep_artifact.json()["protonation_policy"] == "ph74_heuristic"
        assert prep_artifact.json()["formal_charge"] == -1


def test_batch_100_uploads_are_accepted_and_101_rejected(
    tmp_path: Path,
) -> None:
    upload = {
        "filename": "ligand.sdf",
        "content": "ligand\n  test\n\n  1  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n",
    }
    with TestClient(create_app(work_dir=tmp_path, executor=_make_executor())) as client:
        accepted = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(ligands=[upload] * 100),
        )
        assert accepted.status_code == 202, accepted.text
        assert accepted.json()["count"] == 100
        rejected = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(ligands=[upload] * 101),
        )
        assert rejected.status_code == 422


def test_batch_smiles_auth_rate_quota_middleware(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_smiles_prep(monkeypatch)
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "1")
    monkeypatch.setenv("PRODUCT_API_TOKEN", "smiles-secret-token")
    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "1")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "0")
    bearer = {"Authorization": "Bearer smiles-secret-token"}
    with TestClient(
        create_app(work_dir=tmp_path / "rate", executor=_make_executor())
    ) as client:
        assert client.post("/api/v1/docking/batches", json=_batch_payload(smiles=["CCO"])).status_code == 401
        first = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(smiles=["CCO"]),
            headers=bearer,
        )
        assert first.status_code == 202, first.text
        limited = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(smiles=["CCN"]),
            headers=bearer,
        )
        assert limited.status_code == 429
        assert limited.json()["blocked_code"] == "rate_limited"
        metrics = client.get("/metrics", headers=bearer)
        assert metrics.status_code == 200
        assert "smiles-secret-token" not in metrics.text

    monkeypatch.setenv("PRODUCT_API_RATE_LIMIT_PER_MINUTE", "0")
    monkeypatch.setenv("PRODUCT_API_TENANT_DAILY_QUOTA", "1")
    with TestClient(
        create_app(work_dir=tmp_path / "quota", executor=_make_executor())
    ) as client:
        first = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(smiles="CCO,CCN"),
            headers=bearer,
        )
        assert first.status_code == 202, first.text
        assert first.json()["count"] == 2
        limited = client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(smiles=["CCO"]),
            headers=bearer,
        )
        assert limited.status_code == 429
        assert limited.json()["blocked_code"] == "tenant_quota_exceeded"


def test_batch_smiles_child_stale_running_recovery_preserves_preparation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BETELGEUZE_MAX_CONCURRENT_JOBS", "1")
    monkeypatch.setenv("BETELGEUZE_WORKER_HEARTBEAT_INTERVAL_SECONDS", "0.02")
    _install_fake_smiles_prep(monkeypatch)
    started, release = threading.Event(), threading.Event()

    def blocking_executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
        started.set()
        release.wait(timeout=10)
        return {"status": "succeeded", "claim_safe": False, "ranking": []}

    first_app = create_app(
        work_dir=tmp_path,
        executor=blocking_executor,
    )
    with TestClient(first_app) as first_client:
        submitted = first_client.post(
            "/api/v1/docking/batches",
            json=_batch_payload(smiles=["CCO"]),
        )
        assert submitted.status_code == 202, submitted.text
        batch = submitted.json()
        job_id = batch["job_ids"][0]
        assert started.wait(timeout=5)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if (
                first_client.get(f"/api/v1/docking/jobs/{job_id}").json()["status"]
                == "running"
            ):
                break
            time.sleep(0.01)
    first_runtime = first_app.state.commercial_runtime
    assert first_runtime.stop_event.is_set()
    store = SQLiteJobStore(tmp_path / "jobs.sqlite3")
    shutdown_row = store.get_job(job_id)
    assert shutdown_row is not None
    assert shutdown_row["status"] == "retry_ready"
    assert shutdown_row["attempt_count"] == 1
    release.set()
    deadline = time.monotonic() + 5
    while first_runtime.active_workers > 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert first_runtime.active_workers == 0

    stale = store.acquire_next_job("dead-worker", lease_seconds=3600)
    assert stale is not None
    assert stale["job_id"] == job_id
    assert stale["status"] == "running"
    assert stale["attempt_count"] == 2
    assert (tmp_path / "jobs" / job_id / "prepared_ligand.sdf").is_file()
    assert (tmp_path / "jobs" / job_id / "preparation.json").is_file()

    calls: list[dict[str, object]] = []
    with TestClient(
        create_app(work_dir=tmp_path, executor=_make_executor(calls))
    ) as second_client:
        recovered = _wait_terminal(second_client, job_id)
        assert recovered["status"] == "succeeded"
        assert recovered["preparation"]["input_smiles"] == "CCO"
        assert recovered["preparation"]["artifact_ready"] is True
        assert {
            "prepared_ligand.sdf",
            "preparation.json",
            "top_poses.sdf",
        } <= set(recovered["artifacts"])
        batches = second_client.get("/api/v1/docking/batches").json()["batches"]
        assert batches[0]["batch_id"] == batch["batch_id"]
        assert batches[0]["status"] == "succeeded"
        assert batches[0]["jobs"][0]["preparation"]["artifact_ready"] is True
    final_row = SQLiteJobStore(tmp_path / "jobs.sqlite3").get_job(job_id)
    assert final_row is not None
    assert final_row["status"] == "completed"
    assert final_row["attempt_count"] == 3
    assert final_row["worker_id"] == ""
    assert len(calls) == 1
    assert calls[0]["ligand_suffix"] == ".sdf"


def test_real_smiles_prep_module_when_available(tmp_path: Path) -> None:
    if importlib.util.find_spec("betelgeuze_engine_v2.io.smiles_prep") is None:
        pytest.skip("W1 betelgeuze_engine_v2.io.smiles_prep not merged yet")
    module = importlib.import_module("betelgeuze_engine_v2.io.smiles_prep")
    assert callable(getattr(module, "prepare_ligand_from_smiles", None))
    app = create_app(work_dir=tmp_path, executor=_make_executor())
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/docking/jobs",
            json=_job_payload(smiles="CCO", protonation_policy="off"),
        )
        assert response.status_code == 202, response.text
        job = _wait_terminal(client, response.json()["job_id"])
        assert job["status"] == "succeeded"
        assert job["preparation"]["input_smiles"] == "CCO"
        assert job["preparation"]["sdf_filename"] == "prepared_ligand.sdf"
        assert job["preparation"]["artifact_ready"] is True
        assert {
            "prepared_ligand.sdf",
            "preparation.json",
            "top_poses.sdf",
        } <= set(job["artifacts"])
