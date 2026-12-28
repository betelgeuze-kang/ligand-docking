"""Standalone proof that the Stage 2.5.12 synthetic guard blocks real calls
and retains lifetime blocked evidence across call-list resets.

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
    baseline = guard.guard_snapshot()
    baseline_blocked = baseline["blocked_count"]
    baseline_native_calls = baseline["native_call_count"]
    checks: list[dict[str, object]] = []

    checks.append(
        {
            "check": "guard_install_clean_baseline",
            "passed": (
                baseline["blocked_count"] == 0
                and baseline["blocked_lifetime_count"] == 0
                and baseline["blocked"] == []
            ),
        }
    )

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

    expected_new_kinds = ["import", "import", "subprocess", "os_system", "network"]
    pre_reset = guard.guard_snapshot()
    recorded_kinds = [
        entry["kind"] for entry in pre_reset["blocked"][baseline_blocked:]
    ]
    checks.append(
        {
            "check": "forbidden_surfaces_recorded_as_lifetime_blocks",
            "passed": (
                pre_reset["blocked_lifetime_count"] == baseline_blocked + 5
                and pre_reset["blocked_count"] == baseline_blocked + 5
                and len(pre_reset["blocked"]) == baseline_blocked + 5
                and recorded_kinds == expected_new_kinds
            ),
        }
    )

    # Counterexample: a blocked call followed by reset_call_log() must not
    # erase the lifetime count or evidence, while the per-run call list clears.
    guard.reset_call_log()
    snapshot = guard.guard_snapshot()
    checks.append(
        {
            "check": "reset_call_log_preserves_blocked_lifetime_evidence",
            "passed": (
                pre_reset["native_call_count"] == baseline_native_calls + 1
                and snapshot["native_calls"] == []
                and snapshot["native_call_count"] == 0
                and snapshot["total_native_calls"]
                == pre_reset["total_native_calls"]
                and snapshot["blocked_lifetime_count"]
                == pre_reset["blocked_lifetime_count"]
                == baseline_blocked + 5
                and snapshot["blocked_count"] == snapshot["blocked_lifetime_count"]
                and snapshot["blocked"] == pre_reset["blocked"]
            ),
        }
    )

    intentional_kinds = [
        entry["kind"] for entry in snapshot["blocked"][baseline_blocked:]
    ]
    result = {
        "status": "VERIFIED_OK" if all(c["passed"] for c in checks) else "FAILED",
        "checks": checks,
        "guard": snapshot,
        "intentional_selftest_blocks": {
            "count": snapshot["blocked_lifetime_count"],
            "baseline_blocked_count": baseline_blocked,
            "delta_from_baseline": snapshot["blocked_lifetime_count"]
            - baseline_blocked,
            "kinds": intentional_kinds,
            "note": (
                "deliberate selftest violations are separate from the guarded "
                "pytest run, whose runner requires lifetime blocked count 0"
            ),
        },
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "VERIFIED_OK" else 1


if __name__ == "__main__":
    raise SystemExit(main())
