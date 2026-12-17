import hashlib
from pathlib import Path

root = Path(__file__).resolve().parents[2]
files = [
    "r7-evidence/r7-parallel-integration-w11/verify_wave11_integration.py",
    "r7-evidence/r7-parallel-integration-w11/build_manifest.py",
    "r7-evidence/r7-parallel-integration-w11/integration.json",
    "r7-evidence/r7-parallel-integration-w11/evidence-policy-audit.json",
    "r7-evidence/archive-status.json",
    "docs/r7/R7-SF-1A-WAVE11-EXECUTION-REPORT.md",
    "docs/r7/R7-SF-1B-EXECUTION-REQUEST.md",
    "r7-evidence/r7-sf1a-1gpk-001/approval.json",
    "r7-evidence/r7-sf1a-1gpk-001/approval-correction-check.json",
    "r7-evidence/r7-sf1a-1gpk-001/approval-meta.json",
    "r7-evidence/r7-sf1a-1gpk-001/cli-run.log",
    "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/result.json",
    "r7-evidence/r7-sf1a-1gpk-001/sf1a-run/artifact_manifest.json",
    "r7-evidence/r7-sf1a-1gpk-001/FILE-SHA.tsv",
    "r7-evidence/r7-sf1b-wave11/FILE-SHA.tsv",
    "r7-evidence/r7-sf1b-wave11/readiness.json",
    "r7-evidence/independent-review/wave11-sf1a/audit.json",
    "r7-evidence/independent-review/wave11-sf1a/FILE-SHA.tsv",
    "tools/r7/check_sf1b_readiness.py",
    "tools/r7/audit_sf1a_run_artifacts.py",
    "tests/unit/test_r7_sf1b_wave11_readiness.py",
    "tests/unit/test_r7_independent_wave11_audit.py",
    "r7-evidence/r7-parallel-integration-w10/approval-pins.json",
    "docs/r7/R7-SF-1A-EXECUTION-APPROVAL-DRAFT.md",
]
lines = ["sha256\tfiles"]
for rel in sorted(files):
    p = root / rel
    if not p.is_file():
        print("MISSING", rel)
        continue
    lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "\t" + rel)
(root / "r7-evidence/r7-parallel-integration-w11/FILE-SHA.tsv").write_text(
    "\n".join(lines) + "\n"
)
print("entries", len(lines) - 1)
