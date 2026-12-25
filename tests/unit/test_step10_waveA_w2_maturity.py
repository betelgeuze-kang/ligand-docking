"""Step 10 Wave 10A: explicit feature maturity metadata surface."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from api.commercial_app import create_app

EXPECTED_MATURITY = {
    "post_relax": "experimental_deprecated",
    "guided_seeds": "experimental",
    "metal_coordination": "experimental",
    "keep_binding_waters": "experimental",
    "flex_residues": "experimental",
    "rust_ils": "beta_default",
    "r35": "beta_default",
    "smiles_prep": "beta",
    "stereoisomers": "beta",
    "hip_ils": "beta",
}
ALLOWED_LEVELS = {
    "beta_default",
    "beta",
    "experimental",
    "experimental_deprecated",
}
CLAIM_FIELDS = (
    "claim_safe",
    "calibrated",
    "scientifically_validated",
    "scientific_validity_green",
    "product_qualified",
)


def _executor(receptor_path, ligand_path, out_dir, pocket, **kwargs):
    (out_dir / "summary.json").write_text(
        json.dumps({"status": "ok", "claim_safe": False, "ranking": []})
    )
    return {"status": "ok", "claim_safe": False, "ranking": []}


def test_health_exposes_exact_maturity_mapping_and_backward_compat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    with TestClient(
        create_app(work_dir=tmp_path / "api", executor=_executor)
    ) as client:
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        health = response.json()
    assert health["maturity"] == EXPECTED_MATURITY
    assert set(health["maturity"]) == set(EXPECTED_MATURITY)
    assert set(health["maturity"].values()) <= ALLOWED_LEVELS
    assert health["claim_safe"] is False
    for flag in CLAIM_FIELDS:
        assert health.get(flag) is False, flag
    assert set(health["features"]) == {
        "guided_seeds",
        "post_relax",
        "hip_batch",
        "hip_ils",
    }
    features = health["features"]
    assert features["guided_seeds"]["maturity"] == "experimental"
    assert features["post_relax"]["maturity"] == "experimental_deprecated"
    assert features["hip_batch"]["maturity"] == "experimental"
    assert features["hip_ils"]["maturity"] == "beta"
    for name, feature in features.items():
        assert feature["maturity"] in ALLOWED_LEVELS
        assert isinstance(feature["available"], bool)
        assert health[name] is feature["available"]
        for flag in CLAIM_FIELDS:
            assert feature.get(flag) is False, (name, flag)


def test_openapi_exposes_maturity_descriptions_and_extensions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    with TestClient(
        create_app(work_dir=tmp_path / "api", executor=_executor)
    ) as client:
        response = client.get("/openapi.json")
        assert response.status_code == 200
        schema = response.json()
    joined = json.dumps(schema, sort_keys=True)
    description = schema["info"]["description"]
    for name, level in EXPECTED_MATURITY.items():
        assert f"{name}={level}" in description
        assert level in joined
    assert schema["x-betelgeuze-maturity"] == EXPECTED_MATURITY
    assert schema["info"]["x-betelgeuze-maturity"] == EXPECTED_MATURITY
    components = schema["components"]["schemas"]
    for submission_name in ("DockingJobSubmission", "DockingBatchSubmission"):
        props = components[submission_name]["properties"]
        for field_name, level in (
            ("post_relax", "experimental_deprecated"),
            ("guided_seeds", "experimental"),
            ("metal_coordination", "experimental"),
            ("keep_binding_waters", "experimental"),
            ("flex_residues", "experimental"),
            ("enumerate_stereoisomers", "beta"),
        ):
            assert level in props[field_name]["description"]
            assert props[field_name]["x-betelgeuze-maturity"] == level
        assert "beta_default" in props["search_backend"]["description"]
        assert "beta" in props["search_backend"]["description"]
        assert "beta_default" in props["rescorer"]["description"]
        assert (
            props["search_backend"]["x-betelgeuze-maturity"]["rust_ils"]
            == "beta_default"
        )
        assert (
            props["search_backend"]["x-betelgeuze-maturity"]["hip_ils"]
            == "beta"
        )


def test_doctor_json_and_capabilities_expose_maturity(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("PRODUCT_API_AUTH_REQUIRED", "0")
    monkeypatch.setenv("BETELGEUZE_PRODUCT_TEST_ARTIFACT_BOOTSTRAP", "disabled")
    from betelgeuze_app import cli as app_cli

    assert app_cli.main(["doctor", "--json"]) == 0
    doctor = json.loads(capsys.readouterr().out)
    assert doctor["maturity"] == EXPECTED_MATURITY
    assert doctor["runtime_capabilities"]["maturity"] == EXPECTED_MATURITY
    assert doctor["claim_safe"] is False
    for flag in CLAIM_FIELDS:
        assert doctor.get(flag) is False, flag
    assert set(doctor["features"]) == {
        "guided_seeds",
        "post_relax",
        "hip_batch",
        "hip_ils",
    }
    assert doctor["features"]["guided_seeds"]["maturity"] == "experimental"
    assert (
        doctor["features"]["post_relax"]["maturity"]
        == "experimental_deprecated"
    )
    assert doctor["features"]["hip_batch"]["maturity"] == "experimental"
    assert doctor["features"]["hip_ils"]["maturity"] == "beta"
    for feature in doctor["features"].values():
        for flag in CLAIM_FIELDS:
            assert feature.get(flag) is False

    assert app_cli.main(["capabilities"]) == 0
    capabilities = json.loads(capsys.readouterr().out)
    assert capabilities["maturity"] == EXPECTED_MATURITY
    assert set(capabilities["features"]) == {
        "guided_seeds",
        "post_relax",
        "hip_batch",
        "hip_ils",
    }
    for feature in capabilities["features"].values():
        assert feature["maturity"] in ALLOWED_LEVELS
        for flag in CLAIM_FIELDS:
            assert feature.get(flag) is False
