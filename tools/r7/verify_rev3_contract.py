#!/usr/bin/env python3
"""R7-1B REV3 static verification over synthetic 16-29 heavy-atom ligands.

Runs the correspondence contract and the fail-closed eligibility rules on
synthetic inputs of the real evaluation size. No molecule I/O, deserialisation,
scoring, docking or minimisation happens here.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from betelgeuze_engine_v2.docking import r7_correspondence_contract as contract
from betelgeuze_engine_v2.docking import r7_selection_rules as rules


def _chain(carbons):
    return (
        ["C"] * carbons,
        [(i, i + 1) for i in range(carbons - 1)],
        [(float(i), 0.0, 0.0) for i in range(carbons)],
    )


def _carboxylate(carbons, symmetric=True):
    elements, bonds, coords = _chain(carbons)
    second = (
        (float(carbons - 1), -1.0, 0.0)
        if symmetric
        else (float(carbons - 3), -1.2, 0.4)
    )
    return (
        elements + ["O", "O"],
        bonds + [(carbons - 1, carbons), (carbons - 1, carbons + 1)],
        coords + [(float(carbons - 1), 1.0, 0.0), second],
    )


def _case(name, elements, bonds, coords, max_candidates=20_000):
    result = contract.evaluate_correspondence(
        elements,
        coords,
        elements,
        coords,
        pose_bonds=bonds,
        ref_bonds=bonds,
        max_candidates=max_candidates,
    )
    row = {
        "target": "synthetic",
        "file": name,
        "role": "numbered_candidate",
        "status": "PASS",
        "copy_status": "NOT_APPLICABLE",
        **result.row_status(),
    }
    outcome = rules.decide(row)
    return {
        "case": name,
        "atoms": len(elements),
        "status": result.status,
        "exhaustive": result.exhaustive,
        "candidates_examined": result.candidates_examined,
        "best_aligned_rmsd": None
        if result.best_aligned_rmsd == float("inf")
        else round(result.best_aligned_rmsd, 6),
        "gap_angstrom": None
        if result.gap_angstrom == float("inf")
        else round(result.gap_angstrom, 6),
        "eligibility": outcome.eligibility,
        "primary": outcome.primary,
    }


def main(argv=None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    cases = []
    for atoms, symmetric in ((16, True), (16, False), (29, True), (29, False)):
        name = f"carboxylate_{atoms}_{'sym' if symmetric else 'asym'}"
        cases.append(_case(name, *_carboxylate(atoms - 2, symmetric)))
    for atoms in (18, 24):
        cases.append(_case(f"chain_{atoms}", *_chain(atoms)))
    elements, bonds, coords = _chain(18)
    cases.append(
        _case("chain_18_budget_1", elements, bonds, coords, max_candidates=1)
    )
    pose = ["C"] * 22 + ["O", "O"]
    ref = ["C"] * 22 + ["N", "N"]
    coords24 = [(float(i), 0.0, 0.0) for i in range(24)]
    invalid = contract.evaluate_correspondence(
        pose,
        coords24,
        ref,
        coords24,
        pose_bonds=[(i, i + 1) for i in range(23)],
        ref_bonds=[(i, i + 1) for i in range(23)],
    )
    cases.append(
        {
            "case": "composition_mismatch_24",
            "atoms": 24,
            "status": invalid.status,
            "exhaustive": invalid.exhaustive,
            "candidates_examined": invalid.candidates_examined,
            "best_aligned_rmsd": None,
            "gap_angstrom": None,
            "eligibility": rules.decide(
                {
                    "target": "synthetic",
                    "file": "composition_mismatch_24",
                    "role": "numbered_candidate",
                    "status": "PASS",
                    "copy_status": "NOT_APPLICABLE",
                    **invalid.row_status(),
                }
            ).eligibility,
            "primary": False,
        }
    )

    payload = {
        "contract": contract.CONTRACT_ID,
        "rules_contract": rules.CONTRACT_ID,
        "cases": cases,
    }
    (args.out_dir / "verification.json").write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n"
    )
    lines = [
        f"# R7-1B REV3 synthetic verification ({contract.CONTRACT_ID})",
        "",
        "| case | atoms | correspondence | exhaustive | examined | gap (A) | eligibility |",
        "| --- | ---: | --- | --- | ---: | ---: | --- |",
    ]
    for case in cases:
        gap = "-" if case["gap_angstrom"] is None else f"{case['gap_angstrom']:.4f}"
        lines.append(
            f"| {case['case']} | {case['atoms']} | {case['status']} | "
            f"{case['exhaustive']} | {case['candidates_examined']} | {gap} | "
            f"{case['eligibility']} |"
        )
    (args.out_dir / "verification.md").write_text("\n".join(lines) + "\n")
    for case in cases:
        print(
            f"{case['case']:<28} {case['atoms']:>3} atoms  {case['status']:<22} "
            f"{case['eligibility']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
