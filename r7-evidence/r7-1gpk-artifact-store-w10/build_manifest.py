#!/usr/bin/env python3
"""Rebuild FILE-SHA.tsv for the Wave 10 SF-1A artifact-store evidence bundle."""

from __future__ import annotations

import hashlib
from pathlib import Path

here = Path(__file__).resolve().parent
root = here.parents[1]
files = [
    "betelgeuze_engine_v2/docking/r7_1gpk_preparation_runner.py",
    "betelgeuze_engine_v2/docking/r7_sf1a_artifact_store.py",
    "docs/r7/R7-SF-1A-ARTIFACT-STORE.md",
    "docs/r7/R7-SF-1A-PREPARATION-RUNNER.md",
    "r7-evidence/r7-1gpk-artifact-store-w10/artifact-store-verification.json",
    "r7-evidence/r7-1gpk-artifact-store-w10/build_manifest.py",
    "r7-evidence/r7-1gpk-artifact-store-w10/pytest.log",
    "r7-evidence/r7-1gpk-artifact-store-w10/ruff.log",
    "r7-evidence/r7-1gpk-artifact-store-w10/verify_artifact_store_w10.py",
    "tests/unit/test_r7_sf1a_artifact_store.py",
]
lines = ["sha256\tfiles"]
for relative in sorted(files):
    path = root / relative
    if not path.is_file():
        raise SystemExit(f"MISSING {relative}")
    lines.append(hashlib.sha256(path.read_bytes()).hexdigest() + "\t" + relative)
(here / "FILE-SHA.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
