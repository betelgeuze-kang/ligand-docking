"""Verify the Wave 6 parallel-integration evidence bundle (static only)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

MANIFESTS = (
    "r7-evidence/r7-1gpk-prep/FILE-SHA.tsv",
    "r7-evidence/r7-sf-wave6/FILE-SHA.tsv",
    "r7-evidence/independent-review/wave6/FILE-SHA.tsv",
    "r7-evidence/r7-1c-wave6/FILE-SHA.tsv",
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
            checks[key] = {
                "ok": ok,
                "checked": m.get("checked"),
                "failures": len(m.get("failures", [])),
            }
            if not ok:
                failures.append(f"{manifest}: {m.get('failures')}")
        except Exception as exc:  # pragma: no cover
            checks[key] = {"ok": False, "error": str(exc)}
            failures.append(f"{manifest}: unreadable validator output")

    log = (
        ROOT / "r7-evidence/r7-parallel-integration-w6/pytest-union-wave6.log"
    ).read_text(encoding="utf-8")
    last = log.strip().splitlines()[-1]
    checks["union_pytest"] = {
        "last_line": last,
        "passed": "1366 passed" in last and "failed" not in last,
    }
    if "1366 passed" not in last or "failed" in last:
        failures.append("union pytest did not report 1366 passed")

    from betelgeuze_engine_v2.docking import r7_docking_search_stage as stage
    from betelgeuze_engine_v2.docking import r7_docking_search_connection as conn
    from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
    from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
    from betelgeuze_engine_v2.docking import scorer_resource_supervisor as sup

    checks["contracts"] = {
        "r7_1c_stage": stage.CONTRACT,
        "r7_1c_connection": conn.CONNECTION_CONTRACT,
        "r7_1c_dry_run": conn.DRY_RUN_CONTRACT,
        "r7_1gpk_prep": prep.PREPARATION_CONTRACT,
        "sf1_entry": entry.SF1_ENTRY_CONTRACT,
        "sf1_result": entry.SF1_RESULT_CONTRACT,
        "sf1_score_result": entry.SF1_SCORE_RESULT_CONTRACT,
        "sf1_call_accounting": entry.SF1_CALL_ACCOUNTING_CONTRACT,
        "sf1_max_calls": entry.SF1_MAX_CALLS,
        "sf1_max_call_wall_seconds": entry.SF1_MAX_CALL_WALL_SECONDS,
        "sf1_call_accounting_keys": list(entry.SF1_CALL_ACCOUNTING_KEYS),
        "supervisor": sup.SUPERVISOR_CONTRACT,
    }
    if stage.CONTRACT != "r7-1c-docking-search-stage/1.1.0":
        failures.append("unexpected R7-1C stage contract")
    if conn.CONNECTION_CONTRACT != "r7-1c-product-search-connection/1.0.0":
        failures.append("unexpected R7-1C connection contract")
    if prep.PREPARATION_CONTRACT != "r7-sf1a-input-preparation/1.0.0":
        failures.append("unexpected 1gpk preparation contract")
    if entry.SF1_MAX_CALLS != 4:
        failures.append("SF-1 max calls is not 4")
    if entry.SF1_MAX_CALL_WALL_SECONDS != 60.0:
        failures.append("per-call hard cap is not 60s")
    if len(entry.SF1_CALL_ACCOUNTING_KEYS) != 11:
        failures.append("call accounting key set is not 11 keys")
    if sup.SUPERVISOR_CONTRACT != "r7-wave6-scorer-resource-supervisor/1.0.0":
        failures.append("unexpected supervisor contract")

    payload = {
        "contract": "r7-wave6-integration/1.0.0",
        "ok": not failures,
        "failures": failures,
        "checks": checks,
    }
    out = (
        ROOT / "r7-evidence/r7-parallel-integration-w6/integration.json"
    )
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if not failures else 2


if __name__ == "__main__":
    sys.exit(main())
