"""Verify the Wave 12 parallel-integration evidence bundle (static only)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

BUNDLES = (
    "r7-evidence/r7-sf1a-hgeometry-w12/FILE-SHA.tsv",
    "r7-evidence/r7-sf1b-sf1c-compat-w12/FILE-SHA.tsv",
    "r7-evidence/independent-review/wave12/FILE-SHA.tsv",
    "r7-evidence/r7-sf1b-wave12-approval/FILE-SHA.tsv",
    "r7-evidence/r7-sf1b-wave12-baseline/FILE-SHA.tsv",
)

EXPECTED_UNION = "1855 passed"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=ROOT, text=True, capture_output=True)


def main() -> int:
    checks: dict[str, object] = {}
    failures: list[str] = []

    for manifest in BUNDLES:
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
        ROOT
        / "r7-evidence/r7-parallel-integration-w12/pytest-union-wave12.log"
    ).read_text(encoding="utf-8")
    lines = [line for line in log.strip().splitlines() if line.strip()]
    last = lines[-1]
    if last.startswith("EXIT:"):
        last = lines[-2]
    union_ok = (
        EXPECTED_UNION in last
        and "1 skipped" in last
        and "failed" not in last
        and "error" not in last.lower()
    )
    checks["union_pytest"] = {"last_line": last, "ok": union_ok}
    if not union_ok:
        failures.append(f"union pytest line mismatch: {last!r}")

    approval = json.loads(
        (ROOT / "r7-evidence/r7-sf1b-wave12-approval/approval-request.json").read_text(
            encoding="utf-8"
        )
    )
    checks["approval_request"] = {
        "status": approval.get("status"),
        "approval_id": approval.get("approval_id"),
        "max_reentries": approval.get("max_reentries"),
        "cumulative_evaluator_calls": approval.get("cumulative_evaluator_calls"),
        "ok": (
            approval.get("status") == "PENDING_APPROVAL"
            and approval.get("approval_id") == "r7-sf1b-1gpk-001"
            and approval.get("max_reentries") == 1
            and approval.get("cumulative_evaluator_calls") == 104
        ),
    }
    if not checks["approval_request"]["ok"]:
        failures.append("approval request identity/status mismatch")

    reentry_exists = (ROOT / "r7-evidence/r7-sf1b-1gpk-001").exists()
    checks["no_sf1b_reentry_executed"] = {"exists": reentry_exists, "ok": not reentry_exists}
    if reentry_exists:
        failures.append("SF-1B reentry output exists; it must not run without approval")

    readiness = json.loads(
        (ROOT / "r7-evidence/r7-sf1b-wave12-approval/readiness.json").read_text(
            encoding="utf-8"
        )
    )
    ready_ok = (
        readiness.get("status") == "READY"
        and readiness.get("ready") is True
        and readiness.get("cumulative_evaluator_calls") == 104
    )
    checks["sf1b_readiness"] = {
        "status": readiness.get("status"),
        "ready": readiness.get("ready"),
        "cumulative_evaluator_calls": readiness.get("cumulative_evaluator_calls"),
        "ok": ready_ok,
    }
    if not ready_ok:
        failures.append("SF-1B readiness not READY or evaluator accounting changed")

    sf1a_manifest = ROOT / "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/artifact_manifest.json"
    sf1a_sha = _sha(sf1a_manifest)
    checks["sf1a_manifest_unchanged"] = {
        "sha256": sf1a_sha,
        "ok": sf1a_sha
        == "2156edc7d43b801fba4cbfe3107687801a20bb6223ba38931825fbbce199dbd3",
    }
    if not checks["sf1a_manifest_unchanged"]["ok"]:
        failures.append("SF-1A artifact manifest changed")

    w11_sha = _sha(ROOT / "r7-evidence/r7-parallel-integration-w11/FILE-SHA.tsv")
    checks["w11_tuple_restored"] = {
        "sha256": w11_sha,
        "ok": w11_sha
        == "6bbd78ff11bba29b8a50cf15f96f95b8328595c50a3de0c5a981b2fdf8e9caf3",
    }
    if not checks["w11_tuple_restored"]["ok"]:
        failures.append("Wave 11 evidence tuple not restored")

    compat = json.loads(
        (
            ROOT / "r7-evidence/r7-sf1b-sf1c-compat-w12/audit-report.json"
        ).read_text(encoding="utf-8")
    )
    verdict = compat.get("verdict") or compat.get("summary", {}).get("verdict")
    checks["sf1b_sf1c_compat"] = {
        "verdict": verdict,
        "scorer_calls": compat.get("scorer_calls", 0),
        "ok": str(verdict or "").startswith("BLOCKED")
        and compat.get("scorer_calls", 0) == 0,
    }
    if not checks["sf1b_sf1c_compat"]["ok"]:
        failures.append("compatibility audit verdict/call accounting unexpected")

    checks["incident_report_present"] = {
        "ok": (
            ROOT / "docs/r7/R7-WAVE11-EVIDENCE-RECOVERY-INCIDENT.md"
        ).exists()
    }
    if not checks["incident_report_present"]["ok"]:
        failures.append("incident report missing")

    result = {
        "contract": "r7-wave12-integration/1.0.0",
        "checks": checks,
        "failures": failures,
        "audit_ok": not failures,
    }
    (ROOT / "r7-evidence/r7-parallel-integration-w12/integration.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if not failures else 2


if __name__ == "__main__":
    raise SystemExit(main())
