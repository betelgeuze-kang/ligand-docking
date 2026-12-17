import hashlib
from pathlib import Path

root = Path(__file__).resolve().parents[2]
base = Path("r7-evidence/r7-sf1a-1gpk-001")
files = [
    base / "approval.json",
    base / "approval-meta.json",
    base / "approval-correction-check.json",
    base / "cli-run.log",
]
run = root / base / "sf1a-run"
for p in sorted(run.rglob("*")):
    if p.is_file():
        files.append(p.relative_to(root))
lines = ["sha256\tfiles"]
for rel in files:
    p = root / rel
    if not p.is_file():
        print("MISSING", rel)
        continue
    lines.append(hashlib.sha256(p.read_bytes()).hexdigest() + "\t" + rel.as_posix())
(base / "FILE-SHA.tsv").write_text("\n".join(lines) + "\n")
print("entries", len(lines) - 1)
