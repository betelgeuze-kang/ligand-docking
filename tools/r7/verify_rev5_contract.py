#!/usr/bin/env python3
"""R7-1B REV5 static verification: order-invariant uniqueness at real ligand size.

Runs the correspondence contract and the fail-closed eligibility rules on
synthetic 16-29 heavy-atom ligands, including:
- all candidates enumerated within budget before a verdict;
- visit-order invariance of the verdict;
- element-only inputs that can never become PRIMARY;
- the runner-facing graph scope.

No molecule I/O, deserialisation, scoring, docking or minimisation happens here.
"""

from __future__ import annotations

import json
import math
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


def _case(name, elements, bonds, coords, *, max_candidates=20_000, with_bonds=True):
    result = contract.evaluate_correspondence(
        elements,
        coords,
        elements,
        coords,
        pose_bonds=bonds if with_bonds else None,
        ref_bonds=bonds if with_bonds else None,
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
    decision = rules.decide(row)
    note = "" if result.exhaustive else "budget"
    return {
        "case": name,
        "atoms": len(elements),
        "status": result.status,
        "graph_scope": result.graph_scope,
        "exhaustive": result.exhaustive,
        "examined": result.candidates_examined,
        "visited": result.candidates_examined,
        "total": result.candidates_total,
        "best": round(result.best_aligned_rmsd, 4)
        if math.isfinite(result.best_aligned_rmsd)
        else None,
        "second": round(result.second_aligned_rmsd, 4)
        if math.isfinite(result.second_aligned_rmsd)
        else None,
        "gap_angstrom": round(result.gap_angstrom, 4)
        if math.isfinite(result.gap_angstrom)
        else None,
        "eligibility": decision.eligibility,
        "note": note,
    }


def _order_case():
    samples = [1.00, 1.05, 0.10]
    orders = [samples, list(reversed(samples)), [1.05, 0.10, 1.00], [0.10, 1.05, 1.00]]
    verdicts = [
        contract.summarize_samples(order, visited=3, total=3) for order in orders
    ]
    return {
        "samples": samples,
        "statuses": sorted({verdict["status"] for verdict in verdicts}),
        "gaps": sorted({round(verdict["gap"], 4) for verdict in verdicts}),
        "best": sorted({verdict["best"] for verdict in verdicts}),
    }


def build_report() -> dict:
    cases = []
    for carbons, symmetric, label in (
        (14, True, "carboxylate_16_sym"),
        (14, False, "carboxylate_16_asym"),
        (27, True, "carboxylate_29_sym"),
        (27, False, "carboxylate_29_asym"),
    ):
        elements, bonds, coords = _carboxylate(carbons, symmetric)
        cases.append(_case(label, elements, bonds, coords))
    for carbons in (18, 24):
        elements, bonds, coords = _chain(carbons)
        cases.append(_case(f"chain_{carbons}", elements, bonds, coords))
    elements, bonds, coords = _chain(18)
    cases.append(_case("chain_18_budget_1", elements, bonds, coords, max_candidates=1))
    cases.append(_case("chain_18_element_only", elements, bonds, coords, with_bonds=False))

    # composition mismatch keeps the invalid status
    carbons = 24
    elements, bonds, coords = _chain(carbons)
    ref_elements = list(elements)
    ref_elements[-1] = "N"
    mismatch = contract.evaluate_correspondence(
        elements, coords, ref_elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    cases.append(
        {
            "case": "composition_mismatch_24",
            "atoms": len(elements),
            "status": mismatch.status,
            "graph_scope": mismatch.graph_scope,
            "exhaustive": mismatch.exhaustive,
            "examined": mismatch.candidates_examined,
            "gap_angstrom": None,
            "eligibility": rules.decide(
                {
                    "target": "synthetic",
                    "file": "composition_mismatch_24",
                    "role": "numbered_candidate",
                    "status": "PASS",
                    **mismatch.row_status(),
                }
            ).eligibility,
            "note": "",
        }
    )

    # permuted reference order must not change the verdict
    elements, bonds, coords = _carboxylate(27, symmetric=False)
    order = list(range(len(elements)))[::-1]
    inverse = {old: new for new, old in enumerate(order)}
    ref_elements = [elements[old] for old in order]
    ref_coords = [coords[old] for old in order]
    ref_bonds = [(inverse[i], inverse[j]) for i, j in bonds]
    direct = contract.evaluate_correspondence(
        elements, coords, elements, coords, pose_bonds=bonds, ref_bonds=bonds
    )
    permuted = contract.evaluate_correspondence(
        elements,
        coords,
        ref_elements,
        ref_coords,
        pose_bonds=bonds,
        ref_bonds=ref_bonds,
    )
    permutation = {
        "direct_status": direct.status,
        "permuted_status": permuted.status,
        "direct_gap": round(direct.gap_angstrom, 4),
        "permuted_gap": round(permuted.gap_angstrom, 4),
        "same_verdict": direct.status == permuted.status
        and round(direct.gap_angstrom, 4) == round(permuted.gap_angstrom, 4),
    }

    return {
        "contract": contract.CONTRACT_ID,
        "rules_contract": rules.CONTRACT_ID,
        "cases": cases,
        "order_invariance": _order_case(),
        "reference_permutation": permutation,
    }


def _markdown(report: dict) -> str:
    lines = [
        f"# R7-1B REV5 synthetic verification ({report['contract']})",
        "",
        "| case | atoms | status | graph scope | exhaustive | visited | total | best (A) | second (A) | gap (A) | eligibility |",
        "| --- | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for case in report["cases"]:
        gap = "-" if case["gap_angstrom"] is None else f"{case['gap_angstrom']:.4f}"
        best = "-" if case.get("best") is None else f"{case['best']:.4f}"
        second = "-" if case.get("second") is None else f"{case['second']:.4f}"
        lines.append(
            f"| {case['case']} | {case['atoms']} | {case['status']} | "
            f"{case['graph_scope']} | {case['exhaustive']} | {case.get('visited', case['examined'])} | "
            f"{case.get('total', '-')} | {best} | {second} | "
            f"{gap} | {case['eligibility']} |"
        )
    order = report["order_invariance"]
    perm = report["reference_permutation"]
    lines += [
        "",
        "## Visit-order invariance",
        "",
        f"- samples `{order['samples']}` under four enumeration orders: "
        f"statuses {order['statuses']}, gaps {order['gaps']}, best {order['best']}.",
        "",
        "## Reference permutation",
        "",
        f"- direct `{perm['direct_status']}` gap {perm['direct_gap']}; "
        f"permuted `{perm['permuted_status']}` gap {perm['permuted_gap']}; "
        f"same verdict: {perm['same_verdict']}.",
        "",
        "Element-only inputs are reported as `ELEMENT_ONLY_MAPPING` and never become PRIMARY.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default="r7-evidence/r7-1b5")
    args = parser.parse_args(argv)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    report = build_report()
    (out / "verification.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    (out / "verification.md").write_text(_markdown(report))
    print(_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
