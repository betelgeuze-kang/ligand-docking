#!/usr/bin/env python3
"""Build FILE-SHA.tsv for the Wave 12 integration evidence bundle."""

from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = Path(__file__).resolve().parent

FILES = (
    "docs/r7/R7-SF-1A-HGEOMETRY-PERSISTENCE-W12.md",
    "docs/r7/R7-SF-1B-SF1C-COMPATIBILITY-REVIEW.md",
    "docs/r7/R7-W11-HGEOMETRY-EVIDENCE-AMENDMENT.md",
    "docs/r7/R7-SF-1B-WAVE12-EXECUTION-CONTROL.md",
    "docs/r7/R7-WAVE11-EVIDENCE-RECOVERY-INCIDENT.md",
    "docs/r7/R7-WAVE12-PARALLEL-REPORT.md",
    "r7-evidence/archive-status.json",
    "r7-evidence/r7-parallel-integration-w12/build_manifest.py",
    "r7-evidence/r7-parallel-integration-w12/evidence-policy-audit.json",
    "r7-evidence/r7-parallel-integration-w12/integration.json",
    "r7-evidence/r7-parallel-integration-w12/pytest-union-wave12.log",
    "r7-evidence/r7-parallel-integration-w12/verify_wave12_integration.py",
    "tools/r7/build_sf1b_wave12_package.py",
)


def main() -> int:
    lines = ["sha256\tfiles"]
    for relative in FILES:
        path = ROOT / relative
        if not path.exists():
            raise SystemExit(f"missing file: {relative}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}\t{relative}")
    (BUNDLE / "FILE-SHA.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {BUNDLE / 'FILE-SHA.tsv'} ({len(FILES)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
