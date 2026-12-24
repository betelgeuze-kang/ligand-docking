#!/usr/bin/env python3
"""Build the single commercial wheel and verify contents, entry points, and Zero-PyTorch doctor."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_PREFIXES = (
    "betelgeuze_app/",
    "betelgeuze_engine_v2/",
    "betelgeuze_product/",
    "api/",
    "config/product_capability_matrix.yaml",
    "viewer/index.html",
    "viewer/app.js",
    "viewer/style.css",
    "viewer/vendor/manifest.json",
)
FORBIDDEN_PREFIXES = (
    "casp17/",
    "core/",
    "betelgeuze_engine/",
    "betelgeuze_cameo/",
    "betelgeuze_cleanup/",
    "betelgeuze_ai_md/",
    "benchmarks/",
    "tools/",
)
EXPECTED_SCRIPTS = {
    "betelgeuze": "betelgeuze_app.cli:main",
    "betelgeuze-dock": "betelgeuze_product.docking_cli:main",
}


def build_wheel(output_dir: Path) -> Path:
    subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--no-isolation",
            "--outdir",
            str(output_dir),
            str(ROOT),
        ],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    wheels = sorted(output_dir.glob("betelgeuze_md_product-*.whl"))
    if len(wheels) != 1:
        raise RuntimeError(f"expected one wheel, found {wheels}")
    return wheels[0]


def inspect_wheel(wheel: Path) -> dict:
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        entry_name = next(
            (name for name in names if name.endswith(".dist-info/entry_points.txt")),
            None,
        )
        scripts: dict[str, str] = {}
        if entry_name:
            section = None
            for raw in archive.read(entry_name).decode("utf-8").splitlines():
                line = raw.strip()
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1]
                    continue
                if section == "console_scripts" and "=" in line:
                    name, target = line.split("=", 1)
                    scripts[name.strip()] = target.strip()
    required = {
        prefix: sum(1 for name in names if name == prefix or name.startswith(prefix))
        for prefix in REQUIRED_PREFIXES
    }
    if (ROOT / "viewer/commercial_bridge.js").is_file():
        required["viewer/commercial_bridge.js"] = sum(
            1 for name in names if name == "viewer/commercial_bridge.js"
        )
    forbidden = {
        prefix: sum(1 for name in names if name.startswith(prefix))
        for prefix in FORBIDDEN_PREFIXES
    }
    errors: list[str] = []
    for prefix, count in required.items():
        if count == 0:
            errors.append(f"required wheel member missing: {prefix}")
    for prefix, count in forbidden.items():
        if count:
            errors.append(f"forbidden wheel member present: {prefix} ({count})")
    if scripts != EXPECTED_SCRIPTS:
        errors.append(f"unexpected console scripts: {scripts}")
    engine_profiles_present = any(
        name == "betelgeuze_app/engine_profiles.py" for name in names
    )
    if not engine_profiles_present:
        errors.append("required wheel member missing: betelgeuze_app/engine_profiles.py")
    return {
        "wheel": wheel.name,
        "member_count": len(names),
        "required": required,
        "forbidden": forbidden,
        "scripts": scripts,
        "engine_profiles_present": engine_profiles_present,
        "errors": errors,
    }


def install_and_probe(wheel: Path, target: Path) -> dict:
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
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(target)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [sys.executable, "-m", "betelgeuze_app.cli", "doctor", "--json"],
        cwd=str(target.parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    errors: list[str] = []
    payload: dict = {}
    if proc.returncode != 0:
        errors.append(f"installed doctor exited {proc.returncode}: {proc.stderr.strip()}")
    else:
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            errors.append(f"installed doctor output is not JSON: {exc}")
        if payload and payload.get("healthy") is not True:
            errors.append("installed doctor reported unhealthy")
        if payload and payload.get("packaging", {}).get("complete") is not True:
            errors.append("installed doctor reported incomplete packaging manifest")
    probe_code = (
        "import io, json, sys, contextlib\n"
        "import betelgeuze_app.cli as cli\n"
        "assert 'torch' not in sys.modules, 'torch imported by CLI module import'\n"
        "buf = io.StringIO()\n"
        "with contextlib.redirect_stdout(buf):\n"
        "    rc = cli.main(['doctor', '--json'])\n"
        "assert rc == 0, rc\n"
        "assert 'torch' not in sys.modules, 'torch imported by doctor'\n"
        "payload = json.loads(buf.getvalue())\n"
        "assert payload.get('healthy') is True, payload\n"
        "print(json.dumps({'torch_in_sys_modules': 'torch' in sys.modules, 'healthy': payload.get('healthy')}))\n"
    )
    probe = subprocess.run(
        [sys.executable, "-c", probe_code],
        cwd=str(target.parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    torch_absent = False
    probe_payload = {}
    if probe.returncode != 0:
        errors.append(f"zero-torch probe failed: {probe.stderr.strip()[:400]}")
    else:
        try:
            probe_payload = json.loads(probe.stdout.strip().splitlines()[-1])
            torch_absent = probe_payload.get("torch_in_sys_modules") is False
        except Exception as exc:  # noqa: BLE001
            errors.append(f"zero-torch probe output unreadable: {exc}")
    if not torch_absent:
        errors.append("installed wheel CLI/doctor imported torch (Zero-PyTorch violated)")
    return {
        "returncode": proc.returncode,
        "healthy": payload.get("healthy"),
        "error": (payload.get("error") if payload else None) or proc.stderr.strip(),
        "torch_not_imported": torch_absent,
        "probe": probe_payload,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="commercial-wheel-smoke-") as tmp:
        base = args.keep_dir or Path(tmp)
        base.mkdir(parents=True, exist_ok=True)
        wheel = build_wheel(base)
        report = {"wheel": wheel.name, **inspect_wheel(wheel)}
        errors.extend(report["errors"])
        install = install_and_probe(wheel, base / "install-target")
        report["installed_doctor"] = install
        errors.extend(install["errors"])
    report["errors"] = list(dict.fromkeys(errors))
    report["ok"] = not report["errors"]
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
