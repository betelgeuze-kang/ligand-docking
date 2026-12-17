"""Wave 13 static audit checks for the resolved worker context bug.

The Wave 12 historical report is pinned separately in
``test_r7_sf1b_sf1c_compat_w12.py``.  This test runs the compatibility audit
against current source without importing or executing product code.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL_PATH = REPO_ROOT / "tools" / "r7" / "audit_sf1b_sf1c_compatibility.py"
SF1A_RUN = REPO_ROOT / "r7-evidence" / "r7-sf1a-1gpk-001" / "sf1a-run"
W12_REPORT = REPO_ROOT / "r7-evidence" / "r7-sf1b-sf1c-compat-w12" / "audit-report.json"
EXPECTED_W12_REPORT_SHA256 = "4b9b3b25b5687f48879b061a5a78182b534fbd7141e3d4708b52b1ec5b46af8a"


def _load_tool() -> Any:
    spec = importlib.util.spec_from_file_location(
        "audit_sf1b_sf1c_compat_wave13", TOOL_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = _load_tool()


def test_current_source_marks_worker_bug_resolved() -> None:
    report = tool.build_compatibility_report(REPO_ROOT, SF1A_RUN)
    by_id = {item["id"]: item for item in report["findings"]}
    finding = by_id["PRODUCT-WORKER-BUG-001"]
    assert finding["status"] == "PASS"
    assert finding["details"]["worker_fix_detected"] is True
    assert finding["details"]["worker_bug_line"] is None
    assert finding["details"]["worker_attribute_reference"] == (
        "context.ligand_topology.system_sha256"
    )
    assert any(
        item.endswith("external_real_scorer_worker.py:350")
        for item in finding["evidence"]
    )
    assert report["summary"] == {
        "BLOCKER": 10,
        "GAP": 4,
        "PASS": 3,
        "sf1c_direct_use_ready": False,
        "verdict": "BLOCKED",
    }
    assert report["scorer_calls"] == 0


def test_historical_wave12_report_is_not_regenerated() -> None:
    raw = W12_REPORT.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == EXPECTED_W12_REPORT_SHA256
    report = json.loads(raw)
    by_id = {item["id"]: item for item in report["findings"]}
    finding = by_id["PRODUCT-WORKER-BUG-001"]
    assert report["summary"]["BLOCKER"] == 11
    assert finding["status"] == "BLOCKER"
    assert finding["details"]["worker_bug_line"] == 1304
    assert finding["details"]["worker_authority_line"] == 661
    assert any(
        item.endswith("external_real_scorer_worker.py:1304")
        for item in finding["evidence"]
    )
