#!/usr/bin/env python3
"""R7-SF static audit: can the existing scorer consume frozen external candidates?

Reads source only (no imports of the audited modules, no molecule I/O, no scoring,
no docking). Every fact below is a regex/line lookup recorded with the file SHA and
the matching line numbers so the review can re-derive it.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FILES = {
    "scorer": "betelgeuze_engine_v2/docking/scorer_v1.py",
    "authority": "betelgeuze_engine_v2/docking/authority.py",
    "proposals": "betelgeuze_engine_v2/docking/proposals.py",
    "pipeline": "betelgeuze_engine_v2/docking/pipeline.py",
    "benchmark": "betelgeuze_engine_v2/benchmark/public_redocking_benchmark.py",
}


def _lines(path: str) -> list[str]:
    return (ROOT / path).read_text(encoding="utf-8").splitlines()


def _find(lines: list[str], pattern: str) -> list[dict]:
    regex = re.compile(pattern)
    return [
        {"line": number, "text": text.strip()}
        for number, text in enumerate(lines, start=1)
        if regex.search(text)
    ]


def _sha(path: str) -> str:
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def build_report() -> dict:
    out: dict[str, object] = {"contract": "r7-sf-audit/1.0.0", "files": {}}
    src = {name: _lines(path) for name, path in FILES.items()}
    out["files"] = {
        name: {"path": path, "sha256": _sha(path), "lines": len(src[name])}
        for name, path in FILES.items()
    }
    checks = {
        "scorer_score_proposal_api": (
            "scorer",
            r"def score\(self, proposal: DockingProposal\) -> float:",
        ),
        "scorer_constructor": (
            "scorer",
            r"def __init__\($|receptor_system: AllAtomSystem,$",
        ),
        "scorer_system_identity_check": ("scorer", r"systems are cross-wired"),
        "authority_builder": (
            "authority",
            r"def build_authenticated_known_pocket_docking_problem\(",
        ),
        "authority_receptor_subset": ("authority", r"receptor_atom_indices=receptor_indices"),
        "proposal_dataclass": ("proposals", r"class DockingProposal:"),
        "proposal_coordinate_fingerprint": (
            "proposals",
            r"coordinate_fingerprint_sha256: str",
        ),
        "candidate_score_field": ("pipeline", r"score_binary64_hex: str \| None"),
        "candidate_status_vocabulary": ("pipeline", r'\{"success", "failure"\}'),
        "candidate_error_code": ("pipeline", r"error_code: str"),
        "batch_bound": ("scorer", r"MAX_SCORER_V1_BATCH_SIZE = 64"),
        "receptor_bond_bound": (
            "scorer",
            r"MAX_SCORER_V1_RECEPTOR_BONDS_SCANNED = 1_000_000",
        ),
        "benchmark_ranked_successful": ("benchmark", r"def score_ranked_candidates"),
    }
    out["checks"] = {}
    for key, (source, pattern) in checks.items():
        matches = _find(src[source], pattern)
        out["checks"][key] = {"source": FILES[source], "matches": matches[:5]}
    out["present"] = {key: bool(value["matches"]) for key, value in out["checks"].items()}
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="r7-evidence/r7-sf/audit.json")
    args = parser.parse_args(argv)
    report = build_report()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report["present"], indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
