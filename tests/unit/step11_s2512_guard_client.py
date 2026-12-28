"""Launch guard-only suites in a dedicated child from ordinary pytest tests.

This module intentionally imports neither the guard nor the pipeline.  A normal
pytest process may import it without changing its own global execution
surfaces.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
RUNNER = HERE / "run_step11_s2512_guarded_pytest.py"
CHILD_ENV = "STEP11_S2512_GUARDED_CHILD"
GUARD_MODULE = "step11_s2512_guard"


def _assert_parent_not_guarded() -> None:
    if os.environ.get(CHILD_ENV) == "1":
        raise AssertionError("guarded compatibility test must run in the parent")
    module = sys.modules.get(GUARD_MODULE)
    state = getattr(module, "STATE", None) if module is not None else None
    if bool(getattr(state, "installed", False)):
        raise AssertionError("synthetic guard is installed in the parent process")


def _snapshot_from_stdout(stdout: str) -> dict[str, Any]:
    marker = "\nGUARD_SNAPSHOT "
    index = stdout.rfind(marker)
    if index < 0:
        raise AssertionError("guarded runner did not print GUARD_SNAPSHOT")
    try:
        snapshot = json.loads(stdout[index + len(marker) :])
    except json.JSONDecodeError as exc:
        raise AssertionError("guarded runner snapshot is not JSON") from exc
    if not isinstance(snapshot, dict):
        raise AssertionError("guarded runner snapshot is not an object")
    return snapshot


def run_guarded_suite(target: str, *, timeout: float = 600.0) -> dict[str, Any]:
    """Run one internal guarded test file in an isolated child process."""

    _assert_parent_not_guarded()
    child_env = os.environ.copy()
    child_env.pop(CHILD_ENV, None)
    completed = subprocess.run(
        [sys.executable, str(RUNNER), target],
        cwd=REPO,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(
            "guarded child failed\n"
            f"returncode={completed.returncode}\n"
            f"stdout:\n{completed.stdout}\n"
            f"stderr:\n{completed.stderr}"
        )
    snapshot = _snapshot_from_stdout(completed.stdout)
    if snapshot.get("installed") is not True:
        raise AssertionError("guarded child did not record installed=True")
    if snapshot.get("native_module_is_fake") is not True:
        raise AssertionError("guarded child did not use the fake native module")
    if snapshot.get("blocked_count") != 0:
        raise AssertionError("guarded child attempted a blocked execution surface")
    if snapshot.get("pytest_exit_code") != 0:
        raise AssertionError("guarded child pytest did not exit successfully")
    _assert_parent_not_guarded()
    return snapshot
