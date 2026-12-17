#!/usr/bin/env python3
"""R7-1A-3A frozen-metadata role/composition audit (no deserialization).

Consumes only the frozen manifest TSV and the R7-1A-2 execution rows TSV.
Never opens a pickle, never reads coordinates, never scores.

Outputs (JSON):
- role-audit-summary.json: per-target composition, invariance, connectivity
- role-audit-rows.json: per-row object metadata plus derived bounds
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable

CONTRACT = "r7-1a3a-metadata-audit/1.0.0"
ROLES = ("ligand_alias", "numbered_candidate")


def _read_tsv(path: Path) -> Iterable[dict[str, str]]:
    raw = [line for line in path.read_text(encoding="utf-8").splitlines() if line]
    if raw[0].startswith("#"):
        header = raw[0][1:].strip().split("\t")
        lines = raw[1:]
    else:
        header = raw[0].split("\t")
        lines = raw[1:]
    for line in lines:
        yield dict(zip(header, line.split("\t")))


def _signature(element: dict) -> tuple:
    return (
        int(element["atoms"]),
        int(element["heavy_atoms"]),
        int(element["bonds"]),
        tuple(sorted(element["elements"].items())),
    )


def _sig_dict(signature: tuple) -> dict:
    return {
        "atoms": signature[0],
        "heavy_atoms": signature[1],
        "bonds": signature[2],
        "elements": dict(signature[3]),
    }


def _element_block(element: dict) -> dict:
    atoms = int(element["atoms"])
    bonds = int(element["bonds"])
    return {
        "atoms": atoms,
        "heavy_atoms": int(element["heavy_atoms"]),
        "bonds": bonds,
        "has_hydrogens": bool(element["has_hydrogens"]),
        "elements": dict(element["elements"]),
        "conformers": int(element["conformers"]),
        "all_conformers_3d": bool(element["all_conformers_3d"]),
        "coords_finite": bool(element["coords_finite"]),
        "coords_shape_ok": bool(element["coords_shape_ok"]),
        # A connected graph on N atoms needs at least N-1 bonds.
        "below_spanning_bound": bonds < atoms - 1,
        # Weak lower bound on connected components: bonds >= atoms - components.
        "fragment_lower_bound": max(1, atoms - bonds),
    }


def audit(manifest_path: Path, rows_path: Path) -> tuple[dict, list[dict]]:
    manifest = list(_read_tsv(manifest_path))
    rows = {
        (row["target"], row["file"]): row
        for row in _read_tsv(rows_path)
        if row.get("status") == "PASS"
    }

    missing = [(row["target"], row["file"]) for row in manifest if (row["target"], row["file"]) not in rows]
    if missing:
        raise ValueError(f"manifest rows without execution metadata: {missing[:5]}")

    out: list[dict] = []
    per_target: dict[str, dict[str, Counter]] = defaultdict(lambda: {"mol0": Counter(), "mol1": Counter()})
    for row in manifest:
        meta = json.loads(rows[(row["target"], row["file"])]["metadata_json"])
        if meta.get("shape") != "mol_pair" or len(meta.get("elements", [])) != 2:
            raise ValueError(f"unexpected metadata shape for {row['target']}/{row['file']}")
        mol0, mol1 = meta["elements"]
        per_target[row["target"]]["mol0"][_signature(mol0)] += 1
        per_target[row["target"]]["mol1"][_signature(mol1)] += 1
        out.append(
            {
                "target": row["target"],
                "file": row["file"],
                "role": row["role"],
                "duplicate_of": row["duplicate_of"],
                "mol0": _element_block(mol0),
                "mol1": _element_block(mol1),
            }
        )

    summary: dict = {"contract": CONTRACT, "rows": len(out), "targets": {}}
    for target, data in sorted(per_target.items()):
        numbered = [o for o in out if o["target"] == target and o["role"] == "numbered_candidate"]
        alias = [o for o in out if o["target"] == target and o["role"] == "ligand_alias"]
        m0, m1 = data["mol0"], data["mol1"]
        summary["targets"][target] = {
            "rows": len(numbered) + len(alias),
            "numbered_rows": len(numbered),
            "alias_rows": len(alias),
            "mol0_unique_signatures": len(m0),
            "mol0_signatures": [_sig_dict(s) for s, _ in m0.most_common()],
            "mol0_invariant": len(m0) == 1,
            "mol1_unique_signatures": len(m1),
            "mol1_atoms_range": [min(s[0] for s in m1), max(s[0] for s in m1)],
            "mol1_bonds_range": [min(s[2] for s in m1), max(s[2] for s in m1)],
            "mol1_top_signatures": [dict(_sig_dict(s), count=c) for s, c in m1.most_common(3)],
            "mol0_below_spanning_numbered": sum(1 for o in numbered if o["mol0"]["below_spanning_bound"]),
            "mol1_below_spanning_numbered": sum(1 for o in numbered if o["mol1"]["below_spanning_bound"]),
            "mol1_fragment_lower_bound_median_numbered": sorted(o["mol1"]["fragment_lower_bound"] for o in numbered)[
                len(numbered) // 2
            ],
            "mol1_fragment_lower_bound_max_numbered": max(o["mol1"]["fragment_lower_bound"] for o in numbered),
        }

    numbered = [o for o in out if o["role"] == "numbered_candidate"]
    below = sum(1 for o in numbered if o["mol1"]["below_spanning_bound"])
    summary["aggregate"] = {
        "rows": len(out),
        "numbered": len(numbered),
        "alias": len(out) - len(numbered),
        "mol0_below_spanning_all": sum(1 for o in out if o["mol0"]["below_spanning_bound"]),
        "mol1_below_spanning_all": sum(1 for o in out if o["mol1"]["below_spanning_bound"]),
        "numbered_mol1_below": below,
        "numbered_mol1_below_pct": round(100.0 * below / len(numbered), 2),
        "alias_mol1_below": sum(1 for o in out if o["role"] == "ligand_alias" and o["mol1"]["below_spanning_bound"]),
        "all_elements": sorted({el for o in out for e in (o["mol0"], o["mol1"]) for el in e["elements"]}),
        "mol0_has_h": sum(1 for o in out if o["mol0"]["has_hydrogens"]),
        "mol1_has_h": sum(1 for o in out if o["mol1"]["has_hydrogens"]),
        "mol1_fragment_lower_bound_min": min(o["mol1"]["fragment_lower_bound"] for o in out),
        "mol1_fragment_lower_bound_max": max(o["mol1"]["fragment_lower_bound"] for o in out),
    }
    return summary, out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--rows", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    summary, rows = audit(args.manifest, args.rows)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "role-audit-summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    (args.out_dir / "role-audit-rows.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"contract": summary["contract"], "rows": summary["rows"], "targets": len(summary["targets"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
