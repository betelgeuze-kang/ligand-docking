"""Verify Wave 11 SF-1A approval correction, real run, and companion evidence."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _validate(manifest: str) -> dict:
    proc = subprocess.run(
        ["python3", "tools/r7/validate_r7_evidence.py", "--manifest", manifest],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    return json.loads(proc.stdout)


def main() -> int:
    failures: list[str] = []
    checks: dict[str, object] = {}

    correction = json.loads(
        (ROOT / "r7-evidence/r7-sf1a-1gpk-001/approval-correction-check.json").read_text()
    )
    checks["approval_correction"] = {
        "all_pins_match": correction.get("all_pins_match"),
        "stale_runner_sha_present": correction.get("stale_runner_sha_present"),
        "correct_runner_sha_present": correction.get("correct_runner_sha_present"),
    }
    if not correction.get("all_pins_match"):
        failures.append("approval correction pin mismatch")
    if correction.get("stale_runner_sha_present"):
        failures.append("stale runner SHA still in approval draft")
    if not correction.get("correct_runner_sha_present"):
        failures.append("correct runner SHA missing from approval draft")

    pins = json.loads(
        (ROOT / "r7-evidence/r7-parallel-integration-w10/approval-pins.json").read_text()
    )
    checks["w10_pins_complete"] = bool(pins.get("complete")) and not pins.get("missing_files")
    if not checks["w10_pins_complete"]:
        failures.append("w10 approval pins incomplete")

    run_dir = ROOT / "r7-evidence/r7-sf1a-1gpk-001/sf1a-run"
    result = json.loads((run_dir / "result.json").read_text())
    res = result["result"]
    manifest = json.loads((run_dir / "artifact_manifest.json").read_text())
    checks["sf1a_run"] = {
        "status": res.get("status"),
        "completed": res.get("completed_count"),
        "failed": res.get("failed_count"),
        "not_run": res.get("not_run_count"),
        "evaluator_before": res.get("evaluator_calls_before"),
        "evaluator_after": res.get("evaluator_calls_after"),
        "scorer_called": res.get("scorer_called"),
        "manifest_complete": manifest.get("complete"),
        "manifest_counts": manifest.get("counts"),
        "preparation_binding_sha256": res.get("preparation_binding_sha256"),
        "result_sha256": result.get("result_sha256"),
    }
    if res.get("status") != "COMPLETED" or res.get("completed_count") != 4:
        failures.append("SF-1A run not completed 4/4")
    if res.get("failed_count") != 0 or res.get("not_run_count") != 0:
        failures.append("SF-1A run has failures/not_run")
    if (res.get("evaluator_calls_before"), res.get("evaluator_calls_after")) != (104, 104):
        failures.append("evaluator calls changed")
    if res.get("scorer_called") not in (False, None):
        failures.append("scorer called during SF-1A")
    if manifest.get("complete") is not True:
        failures.append("artifact manifest incomplete")
    # verify every file digest in artifact_manifest.json
    bad = []
    for rel, meta in (manifest.get("file_digests") or {}).items():
        p = run_dir / rel
        if not p.is_file() or _sha(p) != meta.get("sha256"):
            bad.append(rel)
    checks["sf1a_artifact_digest_mismatches"] = bad
    if bad:
        failures.append("artifact digest mismatches: " + ", ".join(bad[:5]))

    for manifest_path in (
        "r7-evidence/r7-sf1a-1gpk-001/FILE-SHA.tsv",
        "r7-evidence/r7-sf1b-wave11/FILE-SHA.tsv",
    ):
        out = _validate(manifest_path)
        status = out["manifest"]["status"]
        checks[manifest_path] = {
            "status": status,
            "checked": out["manifest"]["checked"],
            "failures": out["manifest"]["failures"],
        }
        if status != "PASS":
            failures.append(f"{manifest_path}: {status}")

    b_ready = json.loads((ROOT / "r7-evidence/r7-sf1b-wave11/readiness.json").read_text())
    checks["sf1b_readiness"] = {
        "ready": b_ready.get("ready"),
        "blocked": (b_ready.get("native_worker") or {}).get("blocked")
        if isinstance(b_ready.get("native_worker"), dict)
        else None,
    }
    if b_ready.get("ready") is not True:
        failures.append("SF-1B readiness not ready")

    c_audit = ROOT / "r7-evidence/independent-review/wave11-sf1a/audit.json"
    open_findings: list[dict] = []
    if c_audit.is_file():
        c_payload = json.loads(c_audit.read_text())
        checks["independent_audit"] = {
            "exit_code": c_payload.get("exit_code"),
            "status": c_payload.get("status"),
            "failure_codes": [
                f.get("code") for f in c_payload.get("failures", [])
            ],
            "warning_codes": [
                w.get("code") for w in c_payload.get("warnings", [])
            ],
        }
        for item in c_payload.get("failures", []):
            open_findings.append({"source": "independent_audit", **item})
        for item in c_payload.get("warnings", []):
            open_findings.append({"source": "independent_audit_warning", **item})
    else:
        checks["independent_audit"] = "PENDING"

    out = {
        "contract": "r7-wave11-integration/1.0.0",
        "ok": not failures,
        "failures": failures,
        "open_findings": open_findings,
        "checks": checks,
    }
    target = ROOT / "r7-evidence/r7-parallel-integration-w11/integration.json"
    target.write_text(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
