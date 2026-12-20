from __future__ import annotations

from pathlib import Path
import zipfile

import pytest

from tools import verify_engine_v2_command_ownership as verify
from tools import run_engine_v2_standalone_cli_wheel_smoke as smoke


ROOT = Path(__file__).resolve().parents[2]


def _write_wheel(path: Path, *, distribution: str, scripts: dict[str, str]) -> Path:
    body = "\n".join(f"{name} = {target}" for name, target in scripts.items())
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            f"{distribution}.dist-info/entry_points.txt",
            f"[console_scripts]\n{body}\n",
        )
    return path


def test_phase2_2_pyprojects_separate_engine_and_product_scripts() -> None:
    report = verify.validate_declared_scripts(ROOT)
    assert report["errors"] == []
    assert report["root_scripts"][verify.PRODUCT_DOCK] == verify.PRODUCT_DOCK_TARGET
    assert report["engine_scripts"] == verify.ENGINE_SCRIPTS
    assert report["duplicate_scripts"] == []


def test_engine_wheel_has_both_engine_commands_and_no_product_dock(
    tmp_path: Path,
) -> None:
    wheel = _write_wheel(
        tmp_path / "engine.whl",
        distribution="betelgeuze_engine_v2-0.2.0rc5",
        scripts={
            verify.ENGINE_CANONICAL: verify.ENGINE_CANONICAL_TARGET,
            verify.ENGINE_STANDALONE: verify.ENGINE_STANDALONE_TARGET,
        },
    )
    assert verify.validate_engine_wheel(wheel)["errors"] == []

    stale = _write_wheel(
        tmp_path / "stale.whl",
        distribution="betelgeuze_engine_v2-0.2.0rc5",
        scripts={
            verify.ENGINE_CANONICAL: verify.ENGINE_CANONICAL_TARGET,
            verify.ENGINE_STANDALONE: verify.ENGINE_STANDALONE_TARGET,
            verify.PRODUCT_DOCK: verify.PRODUCT_DOCK_TARGET,
        },
    )
    assert any(
        "must not expose product-owned betelgeuze-dock" in error
        for error in verify.validate_engine_wheel(stale)["errors"]
    )


def test_root_wheel_owns_dock_but_not_engine_commands(tmp_path: Path) -> None:
    root_wheel = _write_wheel(
        tmp_path / "root.whl",
        distribution="betelgeuze_md_product-0.1.0",
        scripts={verify.PRODUCT_DOCK: verify.PRODUCT_DOCK_TARGET},
    )
    assert verify.validate_root_wheel(root_wheel)["errors"] == []
    leaked = _write_wheel(
        tmp_path / "leaked.whl",
        distribution="betelgeuze_md_product-0.1.0",
        scripts={
            verify.PRODUCT_DOCK: verify.PRODUCT_DOCK_TARGET,
            verify.ENGINE_STANDALONE: verify.ENGINE_STANDALONE_TARGET,
        },
    )
    assert any(
        "must not expose engine-owned betelgeuze-engine-v2-standalone" in error
        for error in verify.validate_root_wheel(leaked)["errors"]
    )


def test_engine_only_install_has_standalone_and_no_product_dock(
    tmp_path: Path,
) -> None:
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / verify.ENGINE_CANONICAL).write_text("", encoding="utf-8")
    (venv / "bin" / verify.ENGINE_STANDALONE).write_text("", encoding="utf-8")
    metadata = (
        venv / "lib" / "python3.10" / "site-packages"
        / "betelgeuze_engine_v2-0.2.0rc5.dist-info"
    )
    metadata.mkdir(parents=True)
    (metadata / "entry_points.txt").write_text(
        "[console_scripts]\n"
        f"{verify.ENGINE_CANONICAL} = {verify.ENGINE_CANONICAL_TARGET}\n"
        f"{verify.ENGINE_STANDALONE} = {verify.ENGINE_STANDALONE_TARGET}\n",
        encoding="utf-8",
    )
    assert verify.validate_engine_install(venv)["errors"] == []

    (venv / "bin" / verify.PRODUCT_DOCK).write_text("", encoding="utf-8")
    assert any(
        "unexpectedly has product-owned betelgeuze-dock" in error
        for error in verify.validate_engine_install(venv)["errors"]
    )


def test_product_only_install_has_dock_and_no_engine_commands(
    tmp_path: Path,
) -> None:
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / verify.PRODUCT_DOCK).write_text("", encoding="utf-8")
    metadata = (
        venv / "lib" / "python3.10" / "site-packages"
        / "betelgeuze_md_product-0.1.0.dist-info"
    )
    metadata.mkdir(parents=True)
    (metadata / "entry_points.txt").write_text(
        "[console_scripts]\n"
        f"{verify.PRODUCT_DOCK} = {verify.PRODUCT_DOCK_TARGET}\n",
        encoding="utf-8",
    )
    assert verify.validate_product_install(venv)["errors"] == []

    (venv / "bin" / verify.ENGINE_CANONICAL).write_text("", encoding="utf-8")
    assert any(
        "unexpectedly has engine-owned betelgeuze-engine-v2" in error
        for error in verify.validate_product_install(venv)["errors"]
    )


def test_smoke_tool_resolves_engine_standalone_without_product_dock(
    tmp_path: Path,
) -> None:
    report = verify.validate_smoke_tool(ROOT)
    assert report["errors"] == []
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    standalone = bin_dir / smoke.ENGINE_STANDALONE_CLI
    standalone.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    standalone.chmod(0o755)
    assert not (bin_dir / verify.PRODUCT_DOCK).exists()
    assert smoke.installed_cli_path(bin_dir / "python") == standalone
    smoke._run(standalone, "--help")


def test_smoke_failure_message_names_the_engine_standalone_script(
    tmp_path: Path,
) -> None:
    cli = tmp_path / smoke.ENGINE_STANDALONE_CLI
    cli.write_text("#!/bin/sh\nexit 2\n", encoding="utf-8")
    cli.chmod(0o755)
    with pytest.raises(RuntimeError) as error:
        smoke._run(cli, "prepare-receptor")
    assert "betelgeuze-engine-v2-standalone prepare-receptor failed" in str(
        error.value
    )
    assert "betelgeuze-dock" not in str(error.value)


def test_package_workflow_checks_both_engine_scripts_and_no_dock() -> None:
    report = verify.validate_workflows(ROOT)
    assert report["errors"] == []
    assert str(ROOT / verify.PACKAGE_WORKFLOW) in report["checked_workflows"]
    assert str(ROOT / verify.MAIN_WORKFLOW) in report["checked_workflows"]


def test_package_workflow_checks_out_and_supports_ownership_verifier() -> None:
    workflow = (ROOT / verify.PACKAGE_WORKFLOW).read_text(encoding="utf-8")
    for required_path in (
        "tools/run_engine_v2_standalone_cli_wheel_smoke.py",
        "tools/verify_engine_v2_command_ownership.py",
        "pyproject.toml",
        ".github/workflows/ci-engine-v2-main.yml",
    ):
        assert f"            {required_path}\n" in workflow
    assert "            tomli==2.0.1\n" in workflow


def test_workflow_check_reports_missing_standalone_ownership(tmp_path: Path) -> None:
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    package = workflows / verify.PACKAGE_WORKFLOW.name
    package.write_text(
        'test -x "$venv/bin/betelgeuze-engine-v2"\n', encoding="utf-8"
    )
    report = verify.validate_workflows(
        tmp_path, [verify.PACKAGE_WORKFLOW]
    )
    assert any(
        "betelgeuze-engine-v2-standalone" in error
        for error in report["errors"]
    )
