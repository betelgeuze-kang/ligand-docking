import hashlib
from pathlib import Path

root = Path(__file__).resolve().parents[2]
files = [
    "r7-evidence/r7-parallel-integration-w10/approval-pins.json",
    "r7-evidence/r7-parallel-integration-w10/build_manifest.py",
    "r7-evidence/r7-parallel-integration-w10/evidence-policy-audit.json",
    "r7-evidence/r7-parallel-integration-w10/integration.json",
    "r7-evidence/r7-parallel-integration-w10/pytest-union-wave10.log",
    "r7-evidence/r7-parallel-integration-w10/verify_wave10_integration.py",
    "r7-evidence/archive-status.json",
    "docs/r7/R7-SF-1A-WAVE10-PREPARED-HANDOFF-REPORT.md",
    "docs/r7/R7-SF-1A-EXECUTION-APPROVAL-DRAFT.md",
    "docs/r7/R7-SF1A-SF1B-FIELD-AUDIT.md",
    "docs/r7/R7-SF-1B-PREPARED-CONTEXT-CONTRACT.md",
    "tools/r7/run_sf1b_prepared_reentry.py",
    "tools/r7/freeze_sf1a_wave10_pins.py",
    "tests/unit/test_r7_sf1b_prepared_reentry.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_context.py",
    "betelgeuze_engine_v2/docking/r7_sf1b_prepared_run.py",
    "betelgeuze_engine_v2/docking/r7_sf1a_molecule_artifact.py",
    "betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py",
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
]
lines = ["sha256\tfiles"]
for rel in sorted(files):
    p = root / rel
    if not p.is_file():
        print("MISSING", rel)
        continue
    lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "\t" + rel)
(root / "r7-evidence/r7-parallel-integration-w10/FILE-SHA.tsv").write_text(
    "\n".join(lines) + "\n"
)
