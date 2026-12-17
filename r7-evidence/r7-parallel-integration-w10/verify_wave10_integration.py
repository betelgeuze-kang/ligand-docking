"""Verify the Wave 10 parallel-integration evidence bundle (static only)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

MANIFESTS = (
    "r7-evidence/r7-1gpk-molecule-serialization-w10/FILE-SHA.tsv",
    "r7-evidence/r7-1gpk-artifact-store-w10/FILE-SHA.tsv",
    "r7-evidence/independent-review/wave10/FILE-SHA.tsv",
)


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=ROOT, text=True, capture_output=True)


def main() -> int:
    checks: dict[str, object] = {}
    failures: list[str] = []

    for manifest in MANIFESTS:
        proc = _run(
            ["python3", "tools/r7/validate_r7_evidence.py", "--manifest", manifest]
        )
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
        ROOT / "r7-evidence/r7-parallel-integration-w10/pytest-union-wave10.log"
    ).read_text(encoding="utf-8")
    last = log.strip().splitlines()[-1]
    if last.startswith("EXIT:"):
        last = log.strip().splitlines()[-2]
    checks["union_pytest"] = {
        "last_line": last,
        "passed": "1782 passed" in last
        and "1 skipped" in last
        and "failed" not in last,
    }
    if "1782 passed" not in last or "1 skipped" not in last or "failed" in last:
        failures.append("union pytest did not report 1782 passed, 1 skipped")

    from betelgeuze_engine_v2.docking import (
        r7_1gpk_preparation as prep,
        r7_1gpk_preparation_runner as runner,
        r7_sf1a_artifact_store as store,
        r7_sf1a_molecule_artifact as molecule_artifact,
        r7_sf1b_prepared_context as sf1b,
        r7_sf1b_prepared_run as sf1b_run,
    )

    checks["contracts"] = {
        "r7_1gpk_prep": prep.PREPARATION_CONTRACT,
        "r7_1gpk_runner": runner.RUNNER_CONTRACT,
        "artifact_store": store.SF1A_ARTIFACT_STORE_CONTRACT,
        "artifact_manifest": store.SF1A_ARTIFACT_MANIFEST_CONTRACT,
        "molecule_artifact": molecule_artifact.MOLECULE_ARTIFACT_CONTRACT,
        "sf1b_context": sf1b.CONTEXT_CONTRACT,
        "sf1b_run": sf1b_run.PREPARED_RUN_CONTEXT_CONTRACT,
    }
    expected = {
        "r7_1gpk_prep": "r7-sf1a-input-preparation/2.0.0",
        "artifact_store": "r7-sf1a-artifact-store/1.0.0",
        "molecule_artifact": "r7-sf1a-molecule-artifact/1.0.0",
        "sf1b_context": "r7-sf1b-prepared-context/1.1.0",
        "sf1b_run": "r7-sf1b-prepared-run-context/1.0.0",
    }
    for name, value in expected.items():
        if checks["contracts"].get(name) != value:
            failures.append(f"contract {name} = {checks['contracts'].get(name)!r}")

    cli_text = (ROOT / "tools/r7/run_sf1b_prepared_reentry.py").read_text(
        encoding="utf-8"
    )
    checks["reentry_cli"] = {
        "contract_in_source": 'REENTRY_CONTRACT = "r7-sf1b-reentry/1.0.0"' in cli_text,
        "no_casf_reference": "C:/" not in cli_text and "r7_1gpk_casf_loader" not in cli_text,
        "no_scorer_call": "scorer(" not in cli_text,
        "uses_artifact_store_load": "store.load_sf1a_run(run_dir)" in cli_text,
        "scorer_called_false": '"scorer_called": False' in cli_text,
        "evaluator_calls_zero": '"evaluator_calls": 0' in cli_text,
    }
    for key, value in checks["reentry_cli"].items():
        if not value:
            failures.append(f"reentry_cli check failed: {key}")

    pins_path = ROOT / "r7-evidence/r7-parallel-integration-w10/approval-pins.json"
    pins = json.loads(pins_path.read_text(encoding="utf-8"))
    checks["approval_pins"] = {
        "complete": pins.get("complete") is True,
        "missing_files": pins.get("missing_files"),
        "artifact_store_source_sha256": pins.get("artifact_store_source_sha256"),
        "molecule_artifact_source_sha256": pins.get(
            "molecule_artifact_source_sha256"
        ),
        "sf1b_reentry_cli_source_sha256": pins.get(
            "sf1b_reentry_cli_source_sha256"
        ),
    }
    if pins.get("complete") is not True or pins.get("missing_files"):
        failures.append("approval pins incomplete")

    result = {
        "contract": "r7-parallel-integration-w10/1.0.0",
        "ok": not failures,
        "checks": checks,
        "failures": failures,
        "scorer_called": False,
        "evaluator_calls": 0,
        "synthetic_only": True,
    }
    out = (
        ROOT / "r7-evidence/r7-parallel-integration-w10/integration.json"
    )
    out.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
