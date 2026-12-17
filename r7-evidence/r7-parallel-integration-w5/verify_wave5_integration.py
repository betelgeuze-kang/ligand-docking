"""Verify the Wave 5 parallel-integration evidence bundle (static only)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

MANIFESTS = (
    "r7-evidence/r7-1b8/FILE-SHA.tsv",
    "r7-evidence/r7-sf-wave5/FILE-SHA.tsv",
    "r7-evidence/independent-review/wave5/FILE-SHA.tsv",
    "r7-evidence/r7-1c/FILE-SHA.tsv",
    "r7-evidence/r7-1a3b-rev7/FILE-SHA.tsv",
)


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=ROOT, text=True, capture_output=True)


def main() -> int:
    checks: dict[str, object] = {}
    failures: list[str] = []

    for manifest in MANIFESTS:
        proc = _run(["python3", "tools/r7/validate_r7_evidence.py", "--manifest", manifest])
        key = manifest.replace("/", "_")
        try:
            payload = json.loads(proc.stdout)
            m = payload["manifest"]
            ok = bool(m.get("ok"))
            checks[key] = {"ok": ok, "checked": m.get("checked"), "failures": len(m.get("failures", []))}
            if not ok:
                failures.append(f"{manifest}: {m.get('failures')}")
        except Exception as exc:  # pragma: no cover
            checks[key] = {"ok": False, "error": str(exc)}
            failures.append(f"{manifest}: unreadable validator output")

    log = (ROOT / "r7-evidence/r7-parallel-integration-w5/pytest-union-wave5.log").read_text(
        encoding="utf-8"
    )
    last = log.strip().splitlines()[-1]
    checks["union_pytest"] = {"last_line": last, "passed": "1214 passed" in last and "failed" not in last}
    if "1214 passed" not in last or "failed" in last:
        failures.append("union pytest did not report 1214 passed")

    # Source contracts asserted by import (no engine/scorer is constructed or called).
    from betelgeuze_engine_v2.docking import r7_docking_search_stage as stage
    from betelgeuze_engine_v2.docking import r7_correspondence_contract as corr
    from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry

    checks["contracts"] = {
        "r7_1c_stage": stage.CONTRACT,
        "r7_1c_comparison": stage.COMPARISON_CONTRACT,
        "r7_correspondence_counters": getattr(corr, "COUNTER_CONTRACT", None),
        "sf1_entry": entry.SF1_ENTRY_CONTRACT,
        "sf1_approval": entry.SF1_EXECUTION_APPROVAL_CONTRACT,
        "sf1_max_calls": entry.SF1_MAX_CALLS,
    }
    if stage.CONTRACT != "r7-1c-docking-search-stage/1.0.0":
        failures.append("unexpected R7-1C stage contract")
    if entry.SF1_MAX_CALLS != 4:
        failures.append("SF-1 max calls is not 4")

    payload = {
        "contract": "r7-wave5-integration/1.0.0",
        "ok": not failures,
        "failures": failures,
        "checks": checks,
    }
    out = ROOT / "r7-evidence/r7-parallel-integration-w5/integration.json"
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if not failures else 2


if __name__ == "__main__":
    sys.exit(main())
