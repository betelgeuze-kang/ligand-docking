"""Verify the Wave 8 parallel-integration evidence bundle (static only)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

MANIFESTS = (
    "r7-evidence/r7-1gpk-loader-w8/FILE-SHA.tsv",
    "r7-evidence/r7-1gpk-runner-w8/FILE-SHA.tsv",
    "r7-evidence/independent-review/wave8/FILE-SHA.tsv",
    "r7-evidence/r7-sf1b-context-w8/FILE-SHA.tsv",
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
        ROOT / "r7-evidence/r7-parallel-integration-w8/pytest-union-wave8.log"
    ).read_text(encoding="utf-8")
    last = log.strip().splitlines()[-1]
    checks["union_pytest"] = {
        "last_line": last,
        "passed": "1651 passed" in last and "1 skipped" in last and "failed" not in last,
    }
    if "1651 passed" not in last or "1 skipped" not in last or "failed" in last:
        failures.append("union pytest did not report 1651 passed, 1 skipped")

    from betelgeuze_engine_v2.docking import r7_1gpk_casf_loader as loader
    from betelgeuze_engine_v2.docking import r7_1gpk_complex_provider as provider
    from betelgeuze_engine_v2.docking import r7_1gpk_preparation as prep
    from betelgeuze_engine_v2.docking import r7_1gpk_preparation_runner as runner
    from betelgeuze_engine_v2.docking import r7_sf1b_prepared_context as sf1b

    checks["contracts"] = {
        "r7_1gpk_prep": prep.PREPARATION_CONTRACT,
        "r7_1gpk_runner": runner.RUNNER_CONTRACT,
        "r7_1gpk_approval": runner.SF1A_APPROVAL_CONTRACT,
        "preparation_binding": runner.PREPARATION_BINDING_CONTRACT,
        "runner_scorer_status": runner.RUNNER_SCORER_STATUS,
        "address_space_limit_kind": runner.ADDRESS_SPACE_LIMIT_KIND,
        "observed_memory_kind": runner.OBSERVED_MEMORY_KIND,
        "frame_freeze": provider.FRAME_FREEZE_CONTRACT,
        "reference_mapping": provider.REFERENCE_MAPPING_CONTRACT,
        "pocket_definition": provider.POCKET_DEFINITION,
        "sf1b_context": sf1b.CONTEXT_CONTRACT,
        "sf1b_conversion": sf1b.CONVERSION_CONTRACT,
        "sf1b_proposal_binding": sf1b.PROPOSAL_BINDING_CONTRACT,
        "sf1b_dry_run": sf1b.DRY_RUN_CONTRACT,
        "sf1b_approval_status": sf1b.SF1B_APPROVAL_STATUS,
    }
    expected_contracts = {
        "r7_1gpk_prep": "r7-sf1a-input-preparation/2.0.0",
        "r7_1gpk_runner": "r7-sf1a-preparation-runner/1.0.0",
        "r7_1gpk_approval": "r7-sf1a-execution-approval/1.0.0",
        "preparation_binding": "r7-sf1a-preparation-binding/1.0.0",
        "runner_scorer_status": "BLOCKED",
        "address_space_limit_kind": "RLIMIT_AS",
        "observed_memory_kind": "peak_rss",
        "frame_freeze": "r7-1a3b-correspondence/1.0.0",
        "reference_mapping": "r7-sf1a-reference-mapping/1.0.0",
        "pocket_definition": "all_receptor_atoms",
        "sf1b_context": "r7-sf1b-prepared-context/1.0.0",
        "sf1b_conversion": "r7-sf1b-prepared-all-atom-conversion/1.0.0",
        "sf1b_proposal_binding": "r7-sf1b-candidate-proposal-binding/1.0.0",
        "sf1b_dry_run": "r7-sf1b-worker-serialization-dry-run/1.0.0",
        "sf1b_approval_status": "HOLD",
    }
    for name, expected in expected_contracts.items():
        if checks["contracts"][name] != expected:
            failures.append(f"unexpected {name} contract: {checks['contracts'][name]}")
    checks["loader_provider_classes_exist"] = {
        "loader": hasattr(loader, "RealCASFLoader"),
        "provider": hasattr(provider, "FrozenPDBComplexProvider"),
    }
    if not (hasattr(loader, "RealCASFLoader") and hasattr(provider, "FrozenPDBComplexProvider")):
        failures.append("wave8 concrete loader/provider classes are missing")

    payload = {
        "contract": "r7-wave8-integration/1.0.0",
        "ok": not failures,
        "failures": failures,
        "checks": checks,
    }
    out = ROOT / "r7-evidence/r7-parallel-integration-w8/integration.json"
    out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if not failures else 2


if __name__ == "__main__":
    sys.exit(main())
