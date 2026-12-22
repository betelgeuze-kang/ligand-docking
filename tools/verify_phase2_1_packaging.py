#!/usr/bin/env python3
"""Static and wheel-level checks for the Phase 2.1 packaging ownership contract.

The script has three independently useful stages:

1. Read both pyproject files and check the declared asset/script ownership.
2. Build a wheel from a staging copy of the product tree and inspect the wheel
   archive (no source-tree build artifacts are created).
3. Install that wheel into a temporary ``--target`` directory and import only
   the small capability module outside the checkout to prove that the bundled
   product matrix is resolvable relative to the installed package.

It does not run the product facade, CLI, docking code, scorer, or any science
execution. Full dependency-stripped clean-install validation is intentionally
left as a CI/design item because the scientific/optional wheels are not part of
the local artifact set.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    import tomli as tomllib


ROOT = Path(__file__).resolve().parents[1]
CONFIG_ASSET = Path("config/product_capability_matrix.yaml")
PRODUCT_PACKAGES = (
    "api",
    "core",
    "betelgeuze_engine",
    "betelgeuze_engine_v2",
    "betelgeuze_ai_md",
    "betelgeuze_product",
    "betelgeuze_cameo",
    "betelgeuze_cleanup",
    "betelgeuze_app",
)
PRODUCT_DOCK = "betelgeuze_product.docking_cli:main"
ENGINE_DOCK = "betelgeuze_engine_v2.cli_dispatch:main"
ENGINE_STANDALONE = "betelgeuze_engine_v2.standalone_cli:main"


def _load_toml(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def read_pyproject_contract(root: Path = ROOT) -> dict:
    """Return the declared packaging ownership contract and validation errors."""

    root_meta = _load_toml(root / "pyproject.toml")
    engine_meta = _load_toml(root / "packaging/engine-v2/pyproject.toml")
    root_project = root_meta.get("project", {})
    engine_project = engine_meta.get("project", {})
    root_scripts = dict(root_project.get("scripts", {}))
    engine_scripts = dict(engine_project.get("scripts", {}))
    find = root_meta.get("tool", {}).get("setuptools", {}).get("packages", {}).get("find", {})
    find_include = list(find.get("include", []))
    package_data = root_meta.get("tool", {}).get("setuptools", {}).get("package-data", {})

    errors: list[str] = []
    if "config*" not in find_include:
        errors.append("root package discovery must include config*")
    if package_data.get("config") != ["product_capability_matrix.yaml"]:
        errors.append(
            "root package-data must own config/product_capability_matrix.yaml"
        )
    if root_scripts.get("betelgeuze-dock") != PRODUCT_DOCK:
        errors.append("product wheel must own betelgeuze-dock")
    if "betelgeuze-dock" in engine_scripts:
        errors.append("engine-v2 wheel must not declare the product-owned betelgeuze-dock")
    if engine_scripts.get("betelgeuze-engine-v2") != ENGINE_DOCK:
        errors.append("engine-v2 wheel must own betelgeuze-engine-v2")
    if engine_scripts.get("betelgeuze-engine-v2-standalone") != ENGINE_STANDALONE:
        errors.append(
            "engine-v2 wheel must own betelgeuze-engine-v2-standalone"
        )
    if "betelgeuze-engine-v2" in root_scripts:
        errors.append("product wheel must not declare the engine-v2 canonical command")
    duplicate_scripts = sorted(set(root_scripts) & set(engine_scripts))
    if duplicate_scripts:
        errors.append(
            "product and engine-v2 wheels still share console scripts: "
            + ", ".join(duplicate_scripts)
        )

    engine_v2_in_product = [
        name for name in find_include if name in {"betelgeuze_engine_v2*", "betelgeuze_engine*"}
    ]

    return {
        "root_distribution": root_project.get("name"),
        "root_version": root_project.get("version"),
        "engine_distribution": engine_project.get("name"),
        "engine_version": engine_project.get("version"),
        "root_scripts": root_scripts,
        "engine_scripts": engine_scripts,
        "root_script_names": sorted(root_scripts),
        "engine_script_names": sorted(engine_scripts),
        "duplicate_scripts": duplicate_scripts,
        "config_package_declared": "config*" in find_include,
        "config_package_data": package_data.get("config", []),
        "engine_v2_in_product_package_find": engine_v2_in_product,
        "errors": errors,
    }


def _build_staging_tree(root: Path, staging: Path) -> None:
    staging.mkdir(parents=True, exist_ok=True)
    shutil.copy2(root / "pyproject.toml", staging / "pyproject.toml")
    shutil.copy2(root / "requirements-package.txt", staging / "requirements-package.txt")
    for package in PRODUCT_PACKAGES:
        source = root / package
        if not source.is_dir():
            raise FileNotFoundError(f"product package directory is missing: {source}")
        shutil.copytree(
            source,
            staging / package,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
        )
    config_dir = staging / "config"
    config_dir.mkdir()
    shutil.copy2(root / CONFIG_ASSET, staging / CONFIG_ASSET)


def build_root_wheel(root: Path, output_dir: Path) -> Path:
    """Build the root wheel from a staging copy; return the wheel path."""

    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=output_dir) as tmp:
        staging = Path(tmp) / "src"
        dist = Path(tmp) / "dist"
        dist.mkdir()
        _build_staging_tree(root, staging)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "build",
                "--wheel",
                "--no-isolation",
                "--outdir",
                str(dist),
                str(staging),
            ],
            cwd=str(staging),
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        wheels = sorted(dist.glob("betelgeuze_md_product-*.whl"))
        if len(wheels) != 1:
            raise RuntimeError(f"expected one product wheel, found {wheels}")
        destination = output_dir / wheels[0].name
        shutil.copy2(wheels[0], destination)
        return destination


def _wheel_entry_points(wheel: Path) -> dict[str, str]:
    with zipfile.ZipFile(wheel) as archive:
        metadata = [
            name
            for name in archive.namelist()
            if name.endswith(".dist-info/entry_points.txt")
        ]
        if len(metadata) != 1:
            return {}
        text = archive.read(metadata[0]).decode("utf-8")
    entries: dict[str, str] = {}
    section = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        if section == "console_scripts" and "=" in line:
            name, target = line.split("=", 1)
            entries[name.strip()] = target.strip()
    return entries


def validate_root_wheel(wheel: Path, matrix_bytes: bytes) -> dict:
    """Validate product wheel asset and console-script ownership."""

    errors: list[str] = []
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        config_present = CONFIG_ASSET.as_posix() in names
        config_matches = (
            config_present and archive.read(CONFIG_ASSET.as_posix()) == matrix_bytes
        )
        engine_v2_files = sum(
            1 for name in names if name.startswith("betelgeuze_engine_v2/")
        )
        engine_v1_files = sum(
            1 for name in names if name.startswith("betelgeuze_engine/")
        )
    entry_points = _wheel_entry_points(wheel)
    if not config_present:
        errors.append("product wheel is missing config/product_capability_matrix.yaml")
    elif not config_matches:
        errors.append("product wheel copy of the product matrix differs from the source")
    if entry_points.get("betelgeuze-dock") != PRODUCT_DOCK:
        errors.append("product wheel entry point betelgeuze-dock is not product-owned")
    if "betelgeuze-engine-v2" in entry_points:
        errors.append("product wheel unexpectedly declares betelgeuze-engine-v2")
    return {
        "wheel": str(wheel),
        "wheel_sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
        "config_asset_present": config_present,
        "config_asset_matches_source": config_matches,
        "entry_points": entry_points,
        "engine_v2_member_count": engine_v2_files,
        "engine_v1_member_count": engine_v1_files,
        "errors": errors,
    }


def smoke_install_root_wheel(wheel: Path, target: Path) -> dict:
    """Install with --no-deps into a target dir and import capabilities outside the checkout."""

    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--no-compile",
            "--disable-pip-version-check",
            "--target",
            str(target),
            str(wheel),
        ],
        cwd=str(target.parent),
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(target)
    probe = (
        "import json; "
        "from pathlib import Path; "
        "import betelgeuze_app.capabilities as caps; "
        "p = Path(caps.DEFAULT_ROOT) / caps.PRODUCT_MATRIX_RELATIVE_PATH; "
        "print(json.dumps({'capabilities_file': caps.__file__, "
        "'default_root': str(caps.DEFAULT_ROOT), 'matrix_path': str(p), "
        "'matrix_exists': p.is_file()}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=str(target.parent),
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    errors: list[str] = []
    if not str(payload["capabilities_file"]).startswith(str(target)):
        errors.append("capabilities import did not come from the installed target")
    if not payload["matrix_exists"]:
        errors.append("installed capabilities module cannot resolve the product matrix")
    return {
        **payload,
        "target": str(target),
        "errors": errors,
    }


def _write_summary(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--skip-install-smoke", action="store_true")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    contract = read_pyproject_contract(root)
    errors = list(contract["errors"])
    result: dict = {"contract": contract, "errors": errors}
    matrix_bytes = (root / CONFIG_ASSET).read_bytes()

    with tempfile.TemporaryDirectory(prefix="phase2-1-packaging-") as tmp:
        output_dir = args.output_dir or Path(tmp)
        output_dir.mkdir(parents=True, exist_ok=True)
        try:
            wheel = build_root_wheel(root, output_dir)
            wheel_report = validate_root_wheel(wheel, matrix_bytes)
            errors.extend(wheel_report["errors"])
            result["wheel"] = wheel_report
            if not args.skip_install_smoke:
                target = output_dir / "install-target"
                install_report = smoke_install_root_wheel(wheel, target)
                errors.extend(install_report["errors"])
                result["install_smoke"] = install_report
        except Exception as exc:  # pragma: no cover - operational reporting
            errors.append(f"{type(exc).__name__}: {exc}")
            result["build_error"] = str(exc)

    errors.extend(contract["errors"])
    result["errors"] = sorted(dict.fromkeys(errors))
    result["ok"] = not result["errors"]
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.output_dir is not None:
        _write_summary(args.output_dir / "verification.json", result)
    if not result["ok"]:
        return 1
    if contract["engine_v2_in_product_package_find"]:
        print(
            "WARNING: product wheel still bundles betelgeuze_engine_v2 source; "
            "the ownership split is tracked as a Phase 2.1 follow-up.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
