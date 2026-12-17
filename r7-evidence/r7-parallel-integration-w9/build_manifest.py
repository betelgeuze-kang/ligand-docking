import hashlib
from pathlib import Path
root=Path(__file__).resolve().parents[2]
files=[
 'r7-evidence/r7-parallel-integration-w9/approval-pins.json',
 'r7-evidence/r7-parallel-integration-w9/build_manifest.py',
 'r7-evidence/r7-parallel-integration-w9/evidence-policy-audit.json',
 'r7-evidence/r7-parallel-integration-w9/integration.json',
 'r7-evidence/r7-parallel-integration-w9/pytest-union-wave9.log',
 'r7-evidence/r7-parallel-integration-w9/verify_wave9_integration.py',
 'r7-evidence/archive-status.json',
 'docs/r7/R7-1GPK-SF1A-FINAL-INTEGRATION-REPORT.md',
 'docs/r7/R7-SF-1A-EXECUTION-APPROVAL-DRAFT.md',
 'docs/r7/R7-SF1A-SF1B-FIELD-AUDIT.md',
 'docs/r7/R7-SF-1A-PREPARATION-RUNNER.md',
 'tools/r7/freeze_sf1a_wave9_pins.py',
 'tools/r7/audit_sf1a_sf1b_field_coverage.py',
 'tests/unit/test_r7_sf1a_wave9_pins.py',
 'tests/unit/test_r7_sf1a_sf1b_field_audit.py',
 'tests/unit/test_r7_independent_wave8_boundaries.py',
]
lines=['sha256\tfiles']
for rel in sorted(files):
    p=root/rel
    if not p.is_file(): print('MISSING',rel); continue
    lines.append(hashlib.sha256(p.read_bytes()).hexdigest()+'\t'+rel)
(root/'r7-evidence/r7-parallel-integration-w9/FILE-SHA.tsv').write_text('\n'.join(lines)+'\n')
