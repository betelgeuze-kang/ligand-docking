"""Verify the Wave 7 parallel-integration evidence bundle (static only)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

MANIFESTS = (
    "r7-evidence/r7-1gpk-prep-w7/FILE-SHA.tsv",
    "r7-evidence/r7-sf-wave7/FILE-SHA.tsv",
    "r7-evidence/independent-review/wave7/FILE-SHA.tsv",
    "r7-evidence/r7-1c-search-handoff/FILE-SHA.tsv",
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
        ROOT / "r7-evidence/r7-parallel-integration-w7/pytest-union-wave7.log"
    ).read_text(encoding="utf-8")
    last = log.strip().splitlines()[-1]
    checks["union_pytest"] = {
        "last_line": last,
        "passed": "1552 passed" in last and "failed" not in last,
    }
    if "1552 passed" not in last or "failed" in last:
        failures.append("union pytest did not report 1552 passed")

    from betelgeuze_engine_v2.docking import external_real_scorer_entry as entry
    from betelgeuze_engine_v2.docking import external_real_scorer_worker as worker
    from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
    from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
    from betelgeuze_engine_v2.docking import r7_search_scoring_handoff as handoff
    from betelgeuze_engine_v2.docking import scorer_resource_supervisor as sup

    checks["contracts"] = {
        "r7_1gpk_prep": prep.PREPARATION_CONTRACT,
        "r7_1gpk_runner": runner.RUNNER_CONTRACT,
        "r7_1gpk_approval": runner.SF1A_APPROVAL_CONTRACT,
        "worker_request": worker.WORKER_REQUEST_CONTRACT,
        "worker_response": worker.WORKER_RESPONSE_CONTRACT,
        "handoff": handoff.HANDOFF_CONTRACT,
        "supervisor": sup.SUPERVISOR_CONTRACT,
        "address_space_accounting": sup.ADDRESS_SPACE_ACCOUNTING_CONTRACT,
        "sf1_entry": entry.SF1_ENTRY_CONTRACT,
        "sf1_result": entry.SF1_RESULT_CONTRACT,
        "sf1_score_result": entry.SF1_SCORE_RESULT_CONTRACT,
        "sf1_call_accounting": entry.SF1_CALL_ACCOUNTING_CONTRACT,
        "sf1_max_calls": entry.SF1_MAX_CALLS,
        "sf1_max_call_wall_seconds": entry.SF1_MAX_CALL_WALL_SECONDS,
        "sf1_max_address_space_bytes": entry.SF1_MAX_ADDRESS_SPACE_BYTES,
        "sf1_max_observed_rss_bytes": entry.SF1_MAX_OBSERVED_RSS_BYTES,
        "approved_worker_seam": str(sorted(worker_identity_pin())),
    }
    expected_contracts = {
        "r7_1gpk_prep": "r7-sf1a-input-preparation/2.0.0",
        "r7_1gpk_runner": "r7-sf1a-preparation-runner/1.0.0",
        "worker_request": "r7-sf1-native-scorer-worker-request/1.0.0",
        "worker_response": "r7-sf1-native-scorer-worker-response/1.0.0",
        "handoff": "r7-1c-search-scoring-handoff/1.0.0",
        "address_space_accounting": "r7-wave7-rlimit-as-accounting/1.0.0",
        "supervisor": "r7-wave6-scorer-resource-supervisor/1.0.0",
    }
    for name, expected in expected_contracts.items():
        if checks["contracts"][name] != expected:
            failures.append(f"unexpected {name} contract: {checks['contracts'][name]}")
    if entry.SF1_MAX_CALLS != 4:
        failures.append("SF-1 max calls is not 4")
    if entry.SF1_MAX_CALL_WALL_SECONDS != 60.0:
        failures.append("per-call hard cap is not 60s")
    if entry.SF1_MAX_ADDRESS_SPACE_BYTES != 4 * 1024**3:
        failures.append("address-space cap is not 4 GiB")
    if entry.SF1_MAX_OBSERVED_RSS_BYTES != 4 * 1024**3:
        failures.append("observed-RSS cap is not 4 GiB")
    if len(entry.SF1_CALL_ACCOUNTING_KEYS) != 11:
        failures.append("call accounting key set is not 11 keys")

    payload = {
        "contract": "r7-wave7-integration/1.0.0",
        "ok": not failures,
        "failures": failures,
        "checks": checks,
    }
    out = (
        ROOT / "r7-evidence/r7-parallel-integration-w7/integration.json"
    )
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if not failures else 2


def worker_identity_pin() -> tuple[tuple[str, str], ...]:
    from betelgeuze_engine_v2.docking import external_real_scorer_adapter as adapter

    return tuple(sorted(adapter.APPROVED_WORKER_SEAMS))


if __name__ == "__main__":
    sys.exit(main())
