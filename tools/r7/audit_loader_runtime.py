"""R7-1A-2 preparation: static audit of the isolated loader runtime identity.

Reads nothing from the CASF inputs; only reports interpreter/rdkit identity, whether
the isolated invocation modes can import rdkit, and which kernel isolation options exist.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


def _run(code: str, flags: list[str]) -> dict[str, object]:
    completed = subprocess.run(
        [sys.executable, *flags, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    return {
        "flags": " ".join(flags),
        "returncode": completed.returncode,
        "stdout": completed.stdout.strip()[:400],
        "stderr": completed.stderr.strip().splitlines()[-1] if completed.stderr.strip() else "",
    }


def _sha256(path: str) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def main() -> int:
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "r7-evidence/r7-1a2")
    out_dir.mkdir(parents=True, exist_ok=True)
    user_site = Path.home() / ".local/lib/python3.10/site-packages"
    rdkit_probe = (
        "import sys; sys.path.insert(0, %r); "
        "import rdkit; print(rdkit.__version__); print(rdkit.__file__)" % str(user_site)
    )
    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "python": {
            "executable": sys.executable,
            "version": sys.version.split()[0],
            "isolated_flags_used_by_loader": "-I -s",
        },
        "rdkit_import": {
            "isolated_with_explicit_path": _run(rdkit_probe, ["-I", "-s"]),
            "isolated_without_path": _run(
                "import rdkit; print(rdkit.__version__)", ["-I", "-s"]
            ),
        },
        "extra_paths": [str(Path.home() / ".local/lib/python3.10/site-packages")],
        "kernel_isolation": {
            "unshare_binary": shutil.which("unshare"),
            "note": "mount/network namespaces require a supervisor; loader guards are in-process policy",
        },
    }
    for key in ("isolated_with_explicit_path", "isolated_without_path"):
        stdout = report["rdkit_import"][key]["stdout"].splitlines()
        if stdout:
            report["rdkit_import"][key]["version"] = stdout[0]
            report["rdkit_import"][key]["library_sha256"] = _sha256(stdout[1]) if len(stdout) > 1 else None
    (out_dir / "runtime-audit.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
