"""Standalone proof that the Stage 2.5.12 synthetic guard blocks real calls.

Run this BEFORE pytest.  It installs the import guard, then deliberately
attempts each forbidden surface and records the blocked result.  The script
exits non-zero if any forbidden call slips through.
"""

from __future__ import annotations

import importlib
import json
import os
import socket
import subprocess
import sys
import types
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import step11_s2512_guard as guard  # noqa: E402


def main() -> int:
    native = guard.install_guard()
    checks: list[dict[str, object]] = []

    checks.append(
        {
            "check": "fake_native_pre_registered",
            "passed": bool(
                getattr(native, "__synthetic_guard__", None) == guard.GUARD_MARKER
                and "run_rust_ils_docking" in native.__dict__
            ),
        }
    )

    # The real R4 module must be refused by the import finder.  Remove any
    # pre-existing fake only for this check; no fake is installed by the guard.
    sys.modules.pop(guard.R4_MODULE, None)
    blocked_r4 = False
    try:
        importlib.import_module(guard.R4_MODULE)
    except ImportError:
        blocked_r4 = True
    checks.append({"check": "real_r4_import_blocked", "passed": blocked_r4})

    # Removing the fake must not allow a fallback to the filesystem native
    # extension; the import finder has to fail closed too.
    saved_native = sys.modules.pop(guard.NATIVE_MODULE)
    blocked_native = False
    try:
        importlib.import_module(guard.NATIVE_MODULE)
    except ImportError:
        blocked_native = True
    finally:
        sys.modules[guard.NATIVE_MODULE] = saved_native
    checks.append(
        {"check": "real_native_import_blocked_without_fake", "passed": blocked_native}
    )

    # Explicit fake injection remains possible for tests.
    fake = types.ModuleType(guard.R4_MODULE)
    sys.modules[guard.R4_MODULE] = fake
    injected = importlib.import_module(guard.R4_MODULE) is fake
    sys.modules.pop(guard.R4_MODULE, None)
    checks.append({"check": "explicit_fake_r4_allowed", "passed": injected})

    before = len(guard.STATE.native_calls)
    guard.set_synthetic_count(7)
    response = native.run_rust_ils_docking(
        object(), np.zeros((2, 3), dtype=np.float64)
    )
    calls = guard.STATE.native_calls[before:]
    checks.append(
        {
            "check": "fake_native_pure_synthetic_response",
            "passed": len(response["poses"]) == 7
            and len(calls) == 1
            and calls[0]["count"] == 7
            and response["trace"] == [],
        }
    )

    blocked_subprocess = False
    try:
        subprocess.Popen(["true"])
    except guard.GuardViolation:
        blocked_subprocess = True
    checks.append({"check": "subprocess_blocked", "passed": blocked_subprocess})

    blocked_system = False
    try:
        os.system("true")
    except guard.GuardViolation:
        blocked_system = True
    checks.append({"check": "os_system_blocked", "passed": blocked_system})

    blocked_network = False
    try:
        socket.create_connection(("127.0.0.1", 9), timeout=0.01)
    except guard.GuardViolation:
        blocked_network = True
    checks.append({"check": "network_blocked", "passed": blocked_network})

    snapshot = guard.guard_snapshot()
    result = {
        "status": "VERIFIED_OK" if all(c["passed"] for c in checks) else "FAILED",
        "checks": checks,
        "guard": snapshot,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "VERIFIED_OK" else 1


if __name__ == "__main__":
    raise SystemExit(main())
