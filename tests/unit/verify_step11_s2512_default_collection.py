"""Check that ordinary pytest collection leaves the parent process unbounded.

Run from the repository root:
    python3 tests/unit/verify_step11_s2512_default_collection.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CHILD_ENV = "STEP11_S2512_GUARDED_CHILD"
TARGETS = (
    "tests/unit/test_step11_s2510_candidate_reevaluation.py",
    "tests/unit/test_docking_trace_synthetic.py",
)


def main() -> int:
    if os.environ.get(CHILD_ENV) == "1":
        print("refusing to run default-collection check in a guarded child", file=sys.stderr)
        return 2
    os.chdir(REPO)
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    if "step11_s2512_guard" in sys.modules:
        print("guard module was already imported before collection", file=sys.stderr)
        return 2
    if "betelgeuze_engine_v2_native" in sys.modules:
        print("native module was already imported before collection", file=sys.stderr)
        return 2
    import pytest

    exit_code = int(pytest.main(["-q", *TARGETS]))
    guard_module = sys.modules.get("step11_s2512_guard")
    guard_state = getattr(guard_module, "STATE", None) if guard_module is not None else None
    payload = {
        "pytest_exit_code": exit_code,
        "guard_module_loaded_after": guard_module is not None,
        "guard_installed_after": bool(getattr(guard_state, "installed", False)),
        "native_module_loaded_after": "betelgeuze_engine_v2_native" in sys.modules,
        "pipeline_loaded_after": "betelgeuze_app.docking_pipeline" in sys.modules,
        "guarded_child_env_after": os.environ.get(CHILD_ENV),
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    if exit_code != 0:
        return 2
    if (
        payload["guard_module_loaded_after"]
        or payload["guard_installed_after"]
        or payload["native_module_loaded_after"]
        or payload["pipeline_loaded_after"]
        or payload["guarded_child_env_after"] is not None
    ):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
