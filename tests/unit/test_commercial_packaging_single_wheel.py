"""Regression tests for the single-commercial-wheel packaging contract."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import types

import pytest

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    import tomli as tomllib

from betelgeuze_app import cli as app_cli
from betelgeuze_app.cli import main as cli_main
from betelgeuze_app.packaging_manifest import packaging_manifest

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN_PACKAGES = (
    "core*",
    "betelgeuze_engine",
    "betelgeuze_cameo*",
    "betelgeuze_cleanup*",
    "betelgeuze_ai_md*",
    "benchmarks*",
    "casp17*",
    "tools*",
)


def _pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pyproject_ships_only_product_packages_and_viewer_assets() -> None:
    meta = _pyproject()
    tool = meta["tool"]["setuptools"]
    include = list(tool["packages"]["find"]["include"])
    exclude = list(tool["packages"]["find"].get("exclude", []))
    assert "betelgeuze_engine_v2*" in include
    assert "betelgeuze_app*" in include
    assert "betelgeuze_product*" in include
    assert "api*" in include
    assert "config*" in include
    assert "viewer*" in include
    for legacy in FORBIDDEN_PACKAGES:
        assert legacy not in include
    for legacy in FORBIDDEN_PACKAGES:
        assert any(item == legacy or item.rstrip("*") == legacy for item in exclude)
    data = tool["package-data"]
    assert data["config"] == ["product_capability_matrix.yaml"]
    assert "index.html" in data["viewer"]
    assert "commercial_bridge.js" in data["viewer"]
    assert "vendor/**/*" in data["viewer"]


def test_pyproject_console_scripts_are_single_entry_plus_dock_compat() -> None:
    scripts = _pyproject()["project"]["scripts"]
    assert scripts == {
        "betelgeuze": "betelgeuze_app.cli:main",
        "betelgeuze-dock": "betelgeuze_product.docking_cli:main",
    }


def test_packaging_manifest_is_complete_in_checkout() -> None:
    manifest = packaging_manifest()
    assert manifest["complete"] is True
    assert manifest["packages"]["viewer"] is True
    assert manifest["assets"]["viewer/vendor/manifest.json"] is True
    assert "viewer/commercial_bridge.js" in manifest["assets"]


def test_cli_help_version_and_doctor_json(capsys) -> None:
    with pytest.raises(SystemExit) as help_exit:
        cli_main(["--help"])
    assert help_exit.value.code == 0
    output = capsys.readouterr().out
    assert "usage: betelgeuze" in output
    for command in ("doctor", "dock", "prepare", "report", "serve"):
        assert command in output

    with pytest.raises(SystemExit) as version_exit:
        cli_main(["--version"])
    assert version_exit.value.code == 0
    assert capsys.readouterr().out.strip()

    assert cli_main(["doctor", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["healthy"] is True
    assert payload["packaging"]["complete"] is True


def test_dock_is_lazy_and_reports_missing_pipeline(monkeypatch, capsys) -> None:
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", None)
    assert cli_main(["dock", "--receptor", "r.pdb", "--ligand", "l.sdf", "--out-dir", "out"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["code"] == "docking_pipeline_unavailable"


def _install_dock_pipeline(monkeypatch, result) -> list[dict]:
    module = types.ModuleType("betelgeuze_app.docking_pipeline")
    calls: list[dict] = []

    def _run_docking_pipeline(receptor_path, ligand_path, out_dir, pocket=None, top_k=5, refine=True):
        calls.append(
            {
                "receptor_path": receptor_path,
                "ligand_path": ligand_path,
                "out_dir": out_dir,
                "pocket": pocket,
                "top_k": top_k,
                "refine": refine,
            }
        )
        return result

    module.run_docking_pipeline = _run_docking_pipeline
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", module)
    return calls


_DOCK_BASE = ["dock", "--receptor", "r.pdb", "--ligand", "l.sdf", "--out-dir", "out"]


def test_dock_calls_w2_contract_and_prints_json(monkeypatch, capsys, tmp_path) -> None:
    calls = _install_dock_pipeline(monkeypatch, {"status": "ok", "top_k": 3})
    pocket = {"center": [1.0, 2.0, 3.0], "size": [10.0, 10.0, 10.0]}
    pocket_path = tmp_path / "pocket.json"
    pocket_path.write_text(json.dumps(pocket), encoding="utf-8")
    assert cli_main(
        [*_DOCK_BASE, "--pocket", str(pocket_path), "--top-k", "3", "--no-refine"]
    ) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "ok", "top_k": 3}
    assert str(calls[0]["receptor_path"]) == "r.pdb"
    assert str(calls[0]["ligand_path"]) == "l.sdf"
    assert str(calls[0]["out_dir"]) == "out"
    assert calls[0]["pocket"] == pocket
    assert calls[0]["top_k"] == 3
    assert calls[0]["refine"] is False
    with pytest.raises(SystemExit) as help_exit:
        cli_main(["dock", "--help"])
    assert help_exit.value.code == 0


def test_dock_parses_inline_pocket_json(monkeypatch, capsys) -> None:
    calls = _install_dock_pipeline(monkeypatch, {"status": "ok"})
    pocket = {"center": [0, 0, 0], "size": [8, 8, 8]}
    assert cli_main([*_DOCK_BASE, "--pocket", json.dumps(pocket)]) == 0
    assert calls[0]["pocket"] == pocket
    assert json.loads(capsys.readouterr().out) == {"status": "ok"}


def test_dock_rejects_bad_pocket_without_running_pipeline(
    monkeypatch, capsys, tmp_path
) -> None:
    calls = _install_dock_pipeline(monkeypatch, {"status": "ok"})
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{not-json", encoding="utf-8")
    non_object = tmp_path / "list.json"
    non_object.write_text("[1, 2, 3]", encoding="utf-8")
    for value in (
        str(tmp_path / "missing.json"),
        str(invalid),
        str(non_object),
        "[1, 2]",
    ):
        assert cli_main([*_DOCK_BASE, "--pocket", value]) == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        error = json.loads(captured.err)
        assert error["code"] and error["message"]
        assert error["category"] == "invalid_request"
    assert calls == []


def test_dock_failed_status_returns_nonzero(monkeypatch, capsys) -> None:
    calls = _install_dock_pipeline(monkeypatch, {"status": "failed", "error": "boom"})
    assert cli_main(_DOCK_BASE) == 1
    assert calls[0]["pocket"] is None
    assert json.loads(capsys.readouterr().out) == {"status": "failed", "error": "boom"}


def test_requirements_package_declares_runtime_dependencies() -> None:
    lines = [
        line.strip()
        for line in (ROOT / "requirements-package.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    for dep in (
        "fastapi==0.136.3",
        "uvicorn==0.48.0",
        "cryptography==46.0.5",
        "rdkit==2022.9.5",
    ):
        assert dep in lines
    assert not any(line.startswith("torch") for line in lines)
    torch_lines = [
        line.strip()
        for line in (ROOT / "requirements-torch.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert "torch==2.6.0" in torch_lines
    meta = _pyproject()
    dynamic = meta["tool"]["setuptools"]["dynamic"]["dependencies"]
    assert dynamic["file"] == ["requirements-package.txt"]
    research = meta["project"]["optional-dependencies"]["research"]
    assert not any(dep.startswith("torch") for dep in research)
    assert "rdkit==2022.9.5" in research


def test_rdkit_pin_is_unified_across_package_requirements_and_optional_extras() -> None:
    package_lines = [
        line.strip()
        for line in (ROOT / "requirements-package.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    package_rdkit = [line for line in package_lines if line.startswith("rdkit")]
    assert package_rdkit == ["rdkit==2022.9.5"]

    meta = _pyproject()
    extras = meta["project"]["optional-dependencies"]
    expected_extras = {"research", "assay-development", "train"}
    assert expected_extras <= set(extras)
    rdkit_pins: list[str] = []
    for extra, deps in extras.items():
        pins = [dep for dep in deps if dep.startswith("rdkit")]
        if pins:
            assert len(pins) == 1, (extra, pins)
            rdkit_pins.extend(pins)
    assert set(rdkit_pins) == {"rdkit==2022.9.5"}
    assert len(rdkit_pins) == 3
    assert package_rdkit[0] in rdkit_pins
    raw = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert raw.count("rdkit==") == len(rdkit_pins)
    assert "rdkit==2022.9.5" in raw
    assert "2026.3.6" not in raw
    assert not any("2026.3.6" in dep for deps in extras.values() for dep in deps)
    assert "torch==2.6.0" in extras["train"]
    assert "torch==2.6.0" in extras["gpu"]
    assert not any(dep.startswith("torch") for dep in extras["research"])
    assert not any(dep.startswith("torch") for dep in extras["assay-development"])
    assert not any(line.startswith("torch") for line in package_lines)


def test_serve_is_lazy_and_reports_missing_api(monkeypatch, capsys) -> None:
    monkeypatch.setitem(sys.modules, "api.commercial_app", None)
    assert cli_main(["serve", "--host", "127.0.0.1", "--port", "9000"]) == 2
    error = json.loads(capsys.readouterr().err)
    assert error["code"] == "commercial_api_unavailable"


def test_serve_forwards_host_and_port(monkeypatch) -> None:
    module = types.ModuleType("api.commercial_app")
    calls: list[tuple[str, int]] = []

    def _serve(*, host: str, port: int) -> int:
        calls.append((host, port))
        return 0

    module.serve = _serve
    monkeypatch.setitem(sys.modules, "api.commercial_app", module)
    assert cli_main(["serve", "--host", "0.0.0.0", "--port", "9001"]) == 0
    assert calls == [("0.0.0.0", 9001)]
    with pytest.raises(SystemExit) as help_exit:
        cli_main(["serve", "--help"])
    assert help_exit.value.code == 0


class _RecordingFacade:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], str, bool]] = []

    def engine_main(self, argv, *, mode="dispatch", allow_execution=False):
        self.calls.append((list(argv), mode, allow_execution))
        return 5


def test_prepare_and_report_delegate_to_engine_standalone(monkeypatch) -> None:
    fake = _RecordingFacade()
    monkeypatch.setattr(app_cli, "UnifiedFacade", lambda: fake)
    assert cli_main(["prepare", "receptor", "--input", "r.pdb", "--output", "r.json"]) == 5
    assert cli_main(["prepare", "ligands", "--input", "l.sdf"]) == 5
    assert cli_main(["report", "--result", "x.json", "--output", "r.json"]) == 5
    assert fake.calls == [
        (["prepare-receptor", "--input", "r.pdb", "--output", "r.json"], "standalone", True),
        (["prepare-ligands", "--input", "l.sdf"], "standalone", True),
        (["report", "--result", "x.json", "--output", "r.json"], "standalone", True),
    ]
    assert cli_main(["prepare", "unknown"]) == 2


def test_dockerfile_excludes_legacy_trees() -> None:
    text = (ROOT / "Dockerfile.product").read_text(encoding="utf-8")
    lines = {line.strip() for line in text.splitlines()}
    for line in ("COPY core", "COPY betelgeuze_engine ", "COPY betelgeuze_cameo",
                 "COPY betelgeuze_cleanup", "COPY betelgeuze_ai_md", "COPY tools",
                 "COPY rust_engine ", "COPY benchmarks", "COPY third_party"):
        assert not any(candidate.startswith(line) for candidate in lines), line
    for line in ("COPY betelgeuze_app ./betelgeuze_app",
                 "COPY betelgeuze_engine_v2 ./betelgeuze_engine_v2",
                 "COPY betelgeuze_product ./betelgeuze_product",
                 "COPY api ./api",
                 "COPY config ./config",
                 "COPY viewer ./viewer",
                 "COPY rust ./rust",
                 "COPY rust_engine_v2 ./rust_engine_v2"):
        assert line in lines, line
    assert "tools/check_external_oracle_architecture.py" not in text
    assert "tools/build_rust_hip_engine.py" not in text


def test_dockerfile_removes_rust_and_fixture_leftovers_and_defaults_auth_off() -> None:
    text = (ROOT / "Dockerfile.product").read_text(encoding="utf-8")
    assert "FROM python:3.10-slim-bookworm AS rust-builder" in text
    assert "FROM python:3.10-slim-bookworm AS runtime" in text
    assert "FROM rust:1.93" in text
    assert "COPY --from=rust-toolchain /usr/local/rustup /usr/local/rustup" in text
    assert "COPY --from=rust-toolchain /usr/local/cargo /usr/local/cargo" in text
    assert "maturin build" in text
    assert "rust_engine_v2" in text
    runtime_stage = text.split("FROM python:3.10-slim-bookworm AS runtime", 1)[1]
    for token in (
        "rustup", "cargo", "rustc", "RUSTUP_HOME", "CARGO_HOME",
        "FORCE_RUST_HIP", "RUST_HIP_USE_GPU_NBLIST_BUILDER",
        "rocm/pytorch", "torch.version.hip", "torch==",
        "requirements-rocm.txt", "requirements-product-rocm.txt",
        "requirements-torch.txt",
        "product_image_build_time_fixture",
        "independent_engine_roadmap_status_current.json",
    ):
        assert token not in runtime_stage, token
    assert "PRODUCT_API_AUTH_REQUIRED=0" in text
    assert "PRODUCT_API_TOKEN=" not in text
    assert "PRODUCT_API_METRICS_ENABLED=1" in text
    assert "api.commercial_app:app" in text
    assert "api.main:app" not in text
    assert "test ! -e /app/benchmarks" in text
    assert "assert 'torch' not in sys.modules" in text


def test_quarantine_document_lists_excluded_trees() -> None:
    text = (ROOT / "docs/commercial_trash_quarantine_list.md").read_text(encoding="utf-8")
    for name in ("casp17", "core", "betelgeuze_engine", "betelgeuze_cameo",
                 "betelgeuze_cleanup", "betelgeuze_ai_md", "benchmarks", "tools"):
        assert name in text
