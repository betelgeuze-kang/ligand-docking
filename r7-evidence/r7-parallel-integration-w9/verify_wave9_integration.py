"""Verify the Wave 9 parallel-integration evidence bundle (static only)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

MANIFESTS = (
    "r7-evidence/r7-1gpk-loader-w9/FILE-SHA.tsv",
    "r7-evidence/r7-1gpk-runner-w9/FILE-SHA.tsv",
    "r7-evidence/independent-review/wave9/FILE-SHA.tsv",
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
        ROOT / "r7-evidence/r7-parallel-integration-w9/pytest-union-wave9.log"
    ).read_text(encoding="utf-8")
    last = log.strip().splitlines()[-1]
    checks["union_pytest"] = {
        "last_line": last,
        "passed": "1728 passed" in last
        and "1 skipped" in last
        and "failed" not in last,
    }
    if "1728 passed" not in last or "1 skipped" not in last or "failed" in last:
        failures.append("union pytest did not report 1728 passed, 1 skipped")

    from betelgeuze_engine_v2.docking import (
        r7_1gpk_casf_loader as loader,
        r7_1gpk_complex_provider as provider,
        r7_1gpk_preparation as prep,
        r7_1gpk_preparation_runner as runner,
    )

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
        "reference_mapping_artifact": provider.REFERENCE_MAPPING_ARTIFACT_CONTRACT,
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
        "reference_mapping": "r7-sf1a-reference-mapping-artifact/1.0.0",
        "reference_mapping_artifact": "r7-sf1a-reference-mapping-artifact/1.0.0",
    }
    for name, expected in expected_contracts.items():
        if checks["contracts"][name] != expected:
            failures.append(f"unexpected {name} contract: {checks['contracts'][name]}")

    pins = json.loads(
        (ROOT / "r7-evidence/r7-parallel-integration-w9/approval-pins.json").read_text(
            encoding="utf-8"
        )
    )
    checks["approval_pins"] = {
        "complete": pins.get("complete"),
        "missing_files": pins.get("missing_files"),
        "artifact_matches_pin": pins.get(
            "reference_mapping_artifact_sha256_matches_pin"
        ),
    }
    if pins.get("complete") is not True or pins.get("missing_files"):
        failures.append("approval pins incomplete")
    if pins.get("reference_mapping_artifact_sha256_matches_pin") is not True:
        failures.append("reference mapping artifact SHA mismatch")

    checks["frozen_candidate_filenames"] = dict(loader.FROZEN_CANDIDATE_FILENAMES)
    if loader.FROZEN_CANDIDATE_FILENAMES != {
        "1gpk_159": "1gpk_159",
        "1gpk_182": "1gpk_182",
        "1gpk_194": "1gpk_194",
        "1gpk_231": "1gpk_231",
    }:
        failures.append("frozen candidate filenames are not extensionless")

    audit = json.loads(
        (ROOT / "r7-evidence/independent-review/wave9/audit-wave9.json").read_text(
            encoding="utf-8"
        )
    )
    checks["independent_qa_audit"] = {
        "all_checks_pass": all(item.get("ok") for item in audit.get("checks", [])),
        "passed": sum(1 for item in audit.get("checks", []) if item.get("ok")),
        "total": len(audit.get("checks", [])),
        "evaluator_calls": audit.get("evaluator_global_calls"),
    }
    if not checks["independent_qa_audit"]["all_checks_pass"]:
        failures.append("independent QA audit has failing checks")

    field_audit = (ROOT / "docs/r7/R7-SF1A-SF1B-FIELD-AUDIT.md").read_text(
        encoding="utf-8"
    )
    checks["sf1b_field_audit_documented"] = (
        "sf1b_consumable_without_casf = false" in field_audit
    )
    if not checks["sf1b_field_audit_documented"]:
        failures.append("SF-1A -> SF-1B field audit missing")

    payload = {
        "contract": "r7-wave9-integration/1.0.0",
        "ok": not failures,
        "failures": failures,
        "checks": checks,
    }
    out = ROOT / "r7-evidence/r7-parallel-integration-w9/integration.json"
    out.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if not failures else 2


if __name__ == "__main__":
    sys.exit(main())
