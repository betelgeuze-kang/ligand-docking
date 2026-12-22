#!/usr/bin/env python3
"""Verify Engine/product console-script ownership and CI command consistency.

The checks are intentionally metadata-only for wheels and installed environments.
They never run the product CLI, the Engine docking commands, or any science
code. The smoke tool itself is checked as source text: its installed CLI lookup
must use the Engine-owned ``betelgeuze-engine-v2-standalone`` entry point.
"""

from __future__ import annotations

import argparse
import configparser
import json
from pathlib import Path, PurePosixPath
import re
import sys
import zipfile

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    import tomli as tomllib


ROOT = Path(__file__).resolve().parents[1]
ENGINE_CANONICAL = "betelgeuze-engine-v2"
ENGINE_STANDALONE = "betelgeuze-engine-v2-standalone"
ENGINE_CANONICAL_TARGET = "betelgeuze_engine_v2.cli_dispatch:main"
ENGINE_STANDALONE_TARGET = "betelgeuze_engine_v2.standalone_cli:main"
PRODUCT_DOCK = "betelgeuze-dock"
PRODUCT_DOCK_TARGET = "betelgeuze_product.docking_cli:main"
ENGINE_DISTRIBUTION_PREFIX = "betelgeuze_engine_v2-"
PRODUCT_DISTRIBUTION_PREFIX = "betelgeuze_md_product-"
SMOKE_TOOL = Path("tools/run_engine_v2_standalone_cli_wheel_smoke.py")
PACKAGE_WORKFLOW = Path(".github/workflows/ci-engine-v2-package.yml")
MAIN_WORKFLOW = Path(".github/workflows/ci-engine-v2-main.yml")
ENGINE_SCRIPTS = {
    ENGINE_CANONICAL: ENGINE_CANONICAL_TARGET,
    ENGINE_STANDALONE: ENGINE_STANDALONE_TARGET,
}


def _load_toml(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def parse_entry_points(text: str) -> dict[str, dict[str, str]]:
    """Parse an entry_points.txt payload into section -> name -> target."""

    parser = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    parser.optionxform = str
    parser.read_string(text)
    return {
        section: {name: value.strip() for name, value in parser.items(section)}
        for section in parser.sections()
    }


def _scripts_from_entry_points(text: str) -> tuple[dict[str, str], list[str]]:
    try:
        sections = parse_entry_points(text)
    except configparser.Error as error:
        return {}, [f"invalid entry_points.txt: {error}"]
    return dict(sections.get("console_scripts", {})), []


def validate_declared_scripts(root: Path = ROOT) -> dict:
    root_project = _load_toml(root / "pyproject.toml").get("project", {})
    engine_project = _load_toml(
        root / "packaging/engine-v2/pyproject.toml"
    ).get("project", {})
    root_scripts = dict(root_project.get("scripts", {}))
    engine_scripts = dict(engine_project.get("scripts", {}))
    errors: list[str] = []
    if root_scripts.get(PRODUCT_DOCK) != PRODUCT_DOCK_TARGET:
        errors.append("root product wheel must own betelgeuze-dock")
    for name in (ENGINE_CANONICAL, ENGINE_STANDALONE):
        if name in root_scripts:
            errors.append(f"root product wheel must not declare {name}")
    if engine_scripts.get(ENGINE_CANONICAL) != ENGINE_CANONICAL_TARGET:
        errors.append("engine wheel must own betelgeuze-engine-v2")
    if engine_scripts.get(ENGINE_STANDALONE) != ENGINE_STANDALONE_TARGET:
        errors.append("engine wheel must own betelgeuze-engine-v2-standalone")
    if PRODUCT_DOCK in engine_scripts:
        errors.append("engine wheel must not declare the product-owned betelgeuze-dock")
    unexpected_engine = sorted(set(engine_scripts) - set(ENGINE_SCRIPTS))
    if unexpected_engine:
        errors.append(
            "engine wheel declares unexpected console scripts: "
            + ", ".join(unexpected_engine)
        )
    duplicate_scripts = sorted(set(root_scripts) & set(engine_scripts))
    if duplicate_scripts:
        errors.append(
            "product and engine wheels share console scripts: "
            + ", ".join(duplicate_scripts)
        )
    return {
        "errors": errors,
        "root_scripts": root_scripts,
        "engine_scripts": engine_scripts,
        "duplicate_scripts": duplicate_scripts,
    }


def _read_wheel_metadata(wheel: Path) -> dict:
    errors: list[str] = []
    distributions: list[str] = []
    scripts: dict[str, str] = {}
    entry_point_members: list[str] = []
    try:
        with zipfile.ZipFile(wheel) as archive:
            entry_point_members = sorted(
                name
                for name in archive.namelist()
                if name.endswith(".dist-info/entry_points.txt")
            )
            for member in entry_point_members:
                distribution = PurePosixPath(member).parent.name.removesuffix(
                    ".dist-info"
                )
                distributions.append(distribution)
                parsed, parse_errors = _scripts_from_entry_points(
                    archive.read(member).decode("utf-8")
                )
                errors.extend(parse_errors)
                for name, target in parsed.items():
                    if name in scripts:
                        errors.append(
                            f"console script {name} is declared by multiple distributions"
                        )
                    scripts[name] = target
    except (OSError, zipfile.BadZipFile) as error:
        errors.append(f"cannot read wheel {wheel}: {error}")
    if not distributions and not errors:
        errors.append("wheel has no .dist-info/entry_points.txt")
    return {
        "errors": errors,
        "distributions": sorted(distributions),
        "scripts": scripts,
        "entry_point_members": entry_point_members,
    }


def validate_engine_wheel(wheel: Path) -> dict:
    metadata = _read_wheel_metadata(wheel)
    errors = list(metadata["errors"])
    scripts = metadata["scripts"]
    for name, target in ENGINE_SCRIPTS.items():
        if scripts.get(name) != target:
            errors.append(f"engine wheel must expose {name} -> {target}")
    if PRODUCT_DOCK in scripts:
        errors.append("engine wheel must not expose product-owned betelgeuze-dock")
    if not any(
        distribution.startswith(ENGINE_DISTRIBUTION_PREFIX)
        for distribution in metadata["distributions"]
    ):
        errors.append("engine wheel metadata does not identify betelgeuze-engine-v2")
    return {
        "errors": errors,
        "scripts": scripts,
        "distributions": metadata["distributions"],
    }


def validate_root_wheel(wheel: Path) -> dict:
    metadata = _read_wheel_metadata(wheel)
    errors = list(metadata["errors"])
    scripts = metadata["scripts"]
    if scripts.get(PRODUCT_DOCK) != PRODUCT_DOCK_TARGET:
        errors.append("root wheel must expose betelgeuze-dock -> product dispatcher")
    for name in (ENGINE_CANONICAL, ENGINE_STANDALONE):
        if name in scripts:
            errors.append(f"root wheel must not expose engine-owned {name}")
    if not any(
        distribution.startswith(PRODUCT_DISTRIBUTION_PREFIX)
        for distribution in metadata["distributions"]
    ):
        errors.append("root wheel metadata does not identify betelgeuze-md-product")
    return {
        "errors": errors,
        "scripts": scripts,
        "distributions": metadata["distributions"],
    }


def _installed_engine_distributions(venv: Path) -> tuple[list[dict], list[str]]:
    site_packages = sorted({
        path.resolve()
        for lib in venv.glob("lib*/python*/site-packages")
        if lib.is_dir()
        for path in [lib]
    })
    if not site_packages:
        return [], ["installed venv has no site-packages directory"]
    errors: list[str] = []
    records: list[dict] = []
    for site_packages_dir in site_packages:
        for metadata_dir in sorted(
            site_packages_dir.glob("*.dist-info")
        ):
            entry_points = metadata_dir / "entry_points.txt"
            distribution = metadata_dir.name.removesuffix(".dist-info")
            scripts: dict[str, str] = {}
            if entry_points.is_file():
                scripts, parse_errors = _scripts_from_entry_points(
                    entry_points.read_text(encoding="utf-8")
                )
                errors.extend(parse_errors)
            records.append({"distribution": distribution, "scripts": scripts})
    return records, errors


def validate_engine_install(venv: Path) -> dict:
    """Check an Engine-only venv/bin and installed metadata without running it."""

    errors: list[str] = []
    bin_dir = venv / "bin"
    for name in (ENGINE_CANONICAL, ENGINE_STANDALONE):
        if not (bin_dir / name).is_file():
            errors.append(f"installed Engine venv is missing bin/{name}")
    if (bin_dir / PRODUCT_DOCK).exists():
        errors.append("Engine-only venv unexpectedly has product-owned betelgeuze-dock")
    records, metadata_errors = _installed_engine_distributions(venv)
    errors.extend(metadata_errors)
    engine_records = [
        record
        for record in records
        if record["distribution"].startswith(ENGINE_DISTRIBUTION_PREFIX)
    ]
    if not engine_records:
        errors.append("installed venv does not contain betelgeuze-engine-v2 metadata")
    for record in records:
        scripts = record["scripts"]
        if PRODUCT_DOCK in scripts:
            errors.append(
                f"installed distribution {record['distribution']} exposes betelgeuze-dock"
            )
    for record in engine_records:
        scripts = record["scripts"]
        for name, target in ENGINE_SCRIPTS.items():
            if scripts.get(name) != target:
                errors.append(
                    f"installed Engine metadata must expose {name} -> {target}"
                )
    return {
        "errors": errors,
        "installed_scripts": [
            {
                "distribution": record["distribution"],
                "scripts": record["scripts"],
            }
            for record in records
        ],
    }


def validate_product_install(venv: Path) -> dict:
    """Check a product-only venv has dock but no Engine-owned scripts."""

    errors: list[str] = []
    bin_dir = venv / "bin"
    if not (bin_dir / PRODUCT_DOCK).is_file():
        errors.append(f"product-only venv is missing bin/{PRODUCT_DOCK}")
    for name in (ENGINE_CANONICAL, ENGINE_STANDALONE):
        if (bin_dir / name).exists():
            errors.append(
                f"product-only venv unexpectedly has engine-owned {name}"
            )
    records, metadata_errors = _installed_engine_distributions(venv)
    errors.extend(metadata_errors)
    engine_records = [
        record
        for record in records
        if record["distribution"].startswith(ENGINE_DISTRIBUTION_PREFIX)
    ]
    if engine_records:
        errors.append(
            "product-only venv unexpectedly contains betelgeuze-engine-v2 metadata"
        )
    product_records = [
        record
        for record in records
        if record["distribution"].startswith(PRODUCT_DISTRIBUTION_PREFIX)
    ]
    if not product_records:
        errors.append(
            "product-only venv does not contain product distribution metadata"
        )
    for record in product_records:
        scripts = record["scripts"]
        if scripts.get(PRODUCT_DOCK) != PRODUCT_DOCK_TARGET:
            errors.append(
                f"product metadata must expose {PRODUCT_DOCK} -> {PRODUCT_DOCK_TARGET}"
            )
        for name in ENGINE_SCRIPTS:
            if name in scripts:
                errors.append(
                    f"product metadata must not expose engine-owned {name}"
                )
    return {
        "errors": errors,
        "installed_scripts": records,
    }


def validate_smoke_tool(root: Path = ROOT) -> dict:
    path = root / SMOKE_TOOL
    if not path.is_file():
        return {"errors": [f"smoke tool is missing: {SMOKE_TOOL}"], "path": str(path)}
    text = path.read_text(encoding="utf-8")
    errors: list[str] = []
    if PRODUCT_DOCK in text:
        errors.append("smoke tool still references product-owned betelgeuze-dock")
    if ENGINE_STANDALONE not in text:
        errors.append("smoke tool does not reference betelgeuze-engine-v2-standalone")
    if "installed_cli_path(" not in text:
        errors.append("smoke tool does not use the installed_cli_path lookup")
    return {"errors": errors, "path": str(path)}


def validate_workflows(
    root: Path = ROOT, workflows: list[Path] | None = None
) -> dict:
    """Check Engine workflows for stale product CLI call targets."""

    if workflows is None:
        candidates = [root / PACKAGE_WORKFLOW, root / MAIN_WORKFLOW]
        workflows = [path for path in candidates if path.is_file()]
    errors: list[str] = []
    checked: list[str] = []
    for workflow in workflows:
        path = workflow if workflow.is_absolute() else root / workflow
        if not path.is_file():
            errors.append(f"workflow is missing: {workflow}")
            continue
        checked.append(str(path))
        text = path.read_text(encoding="utf-8")
        if path.name == PACKAGE_WORKFLOW.name:
            required = [
                f'test -x "$venv/bin/{ENGINE_CANONICAL}"',
                f'test -x "$venv/bin/{ENGINE_STANDALONE}"',
                f'test ! -e "$venv/bin/{PRODUCT_DOCK}"',
            ]
            for line in required:
                if line not in text:
                    errors.append(
                        f"{path.name} is missing install ownership check: {line}"
                    )
            if f'"$venv/bin/{ENGINE_STANDALONE}" --help' not in text:
                errors.append(
                    f"{path.name} does not invoke installed {ENGINE_STANDALONE} --help"
                )
        if path.name == MAIN_WORKFLOW.name:
            if str(SMOKE_TOOL) not in text:
                errors.append(f"{path.name} does not invoke the Engine smoke tool")
            if re.search(r"\bbetelgeuze-dock\b", text):
                errors.append(
                    f"{path.name} still references product-owned betelgeuze-dock"
                )
    return {"errors": errors, "checked_workflows": checked}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    parser.add_argument("--engine-wheel", action="append", type=Path, default=[])
    parser.add_argument("--root-wheel", action="append", type=Path, default=[])
    parser.add_argument("--engine-venv", type=Path)
    parser.add_argument("--product-venv", type=Path)
    parser.add_argument("--workflow", action="append", type=Path, default=[])
    args = parser.parse_args()
    root = Path(args.root).resolve()
    report: dict[str, object] = {
        "declared": validate_declared_scripts(root),
        "smoke_tool": validate_smoke_tool(root),
        "workflows": validate_workflows(
            root, args.workflow if args.workflow else None
        ),
        "engine_wheels": [
            {"path": str(path), **validate_engine_wheel(path)}
            for path in args.engine_wheel
        ],
        "root_wheels": [
            {"path": str(path), **validate_root_wheel(path)}
            for path in args.root_wheel
        ],
    }
    if args.engine_venv is not None:
        report["engine_install"] = validate_engine_install(args.engine_venv)
    if args.product_venv is not None:
        report["product_install"] = validate_product_install(args.product_venv)
    errors = [
        error
        for section in (
            report["declared"],
            report["smoke_tool"],
            report["workflows"],
            *report["engine_wheels"],
            *report["root_wheels"],
        )
        for error in section["errors"]
    ]
    if "engine_install" in report:
        errors.extend(report["engine_install"]["errors"])
    if "product_install" in report:
        errors.extend(report["product_install"]["errors"])
    report["ok"] = not errors
    report["errors"] = errors
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
