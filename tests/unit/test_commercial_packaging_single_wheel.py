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


def test_dock_calls_w2_contract_and_prints_json(monkeypatch, capsys) -> None:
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
        return {"status": "ok", "top_k": top_k}

    module.run_docking_pipeline = _run_docking_pipeline
    monkeypatch.setitem(sys.modules, "betelgeuze_app.docking_pipeline", module)
    assert cli_main(
        [
            "dock",
            "--receptor", "r.pdb",
            "--ligand", "l.sdf",
            "--out-dir", "out",
            "--pocket", "p.json",
            "--top-k", "3",
            "--no-refine",
        ]
    ) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "ok", "top_k": 3}
    assert calls and str(calls[0]["receptor_path"]) == "r.pdb"
    assert str(calls[0]["ligand_path"]) == "l.sdf"
    assert str(calls[0]["out_dir"]) == "out"
    assert str(calls[0]["pocket"]) == "p.json"
    assert calls[0]["top_k"] == 3
    assert calls[0]["refine"] is False
    with pytest.raises(SystemExit) as help_exit:
        cli_main(["dock", "--help"])
    assert help_exit.value.code == 0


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
    for line in ("COPY core", "COPY betelgeuze_engine ", "COPY betelgeuze_cameo",
                 "COPY betelgeuze_cleanup", "COPY betelgeuze_ai_md", "COPY tools",
                 "COPY rust_engine"):
        assert line not in text
    for line in ("COPY betelgeuze_app", "COPY betelgeuze_engine_v2",
                 "COPY betelgeuze_product", "COPY api", "COPY config", "COPY viewer"):
        assert line in text
    assert "tools/check_external_oracle_architecture.py" not in text
    assert "tools/build_rust_hip_engine.py" not in text


def test_quarantine_document_lists_excluded_trees() -> None:
    text = (ROOT / "docs/commercial_trash_quarantine_list.md").read_text(encoding="utf-8")
    for name in ("casp17", "core", "betelgeuze_engine", "betelgeuze_cameo",
                 "betelgeuze_cleanup", "betelgeuze_ai_md", "benchmarks", "tools"):
        assert name in text
