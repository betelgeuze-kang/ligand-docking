"""RDKit object inspection for the isolated loader (child-side helper).

Supported input shapes observed in CCASF pose-affinity pickles: a single ``Mol`` or a
two-element ``(Mol, Mol)`` tuple.  The tuple's two elements are recorded independently;
their roles are explicitly ``UNVERIFIED`` and nothing is discarded.  Any other shape is
rejected so that a future format change fails loudly instead of silently dropping data.

All conformers are inspected (not just the first): coordinate shape (N, 3), finiteness,
3D flag, bounding box, element histogram and hydrogen presence are reported.
"""

from __future__ import annotations

import math
from typing import Any

UNVERIFIED = "UNVERIFIED"


def _conformer_meta(conformer: Any, n_atoms: int) -> dict[str, object]:
    positions = conformer.GetPositions()
    shape = tuple(int(size) for size in positions.shape)
    finite = bool(
        positions.size
        and all(math.isfinite(float(value)) for row in positions for value in row)
    )
    meta: dict[str, object] = {
        "is_3d": bool(conformer.Is3D()),
        "shape": list(shape),
        "shape_ok": shape == (n_atoms, 3),
        "finite": finite,
    }
    if finite and positions.size:
        xs = [float(row[0]) for row in positions]
        ys = [float(row[1]) for row in positions]
        zs = [float(row[2]) for row in positions]
        meta["bbox"] = {
            "min": [min(xs), min(ys), min(zs)],
            "max": [max(xs), max(ys), max(zs)],
        }
    return meta


def _mol_meta(mol: Any) -> dict[str, object]:
    symbols: dict[str, int] = {}
    for atom in mol.GetAtoms():
        symbol = atom.GetSymbol()
        symbols[symbol] = symbols.get(symbol, 0) + 1
    n_atoms = int(mol.GetNumAtoms())
    conformers = [_conformer_meta(conf, n_atoms) for conf in mol.GetConformers()]
    return {
        "atoms": n_atoms,
        "heavy_atoms": int(mol.GetNumHeavyAtoms()),
        "bonds": int(mol.GetNumBonds()),
        "conformers": int(mol.GetNumConformers()),
        "elements": dict(sorted(symbols.items())),
        "has_hydrogens": symbols.get("H", 0) > 0,
        "all_conformers_3d": all(bool(conf["is_3d"]) for conf in conformers) if conformers else False,
        "coords_finite": all(bool(conf["finite"]) for conf in conformers) if conformers else False,
        "coords_shape_ok": all(bool(conf["shape_ok"]) for conf in conformers)
        if conformers
        else False,
        "conformer_meta": conformers,
    }


def inspect_object(obj: Any) -> dict[str, object]:
    """Return structural metadata for a single Mol or a two-Mol tuple."""

    from rdkit import Chem

    if isinstance(obj, Chem.Mol):
        return {
            "shape": "single_mol",
            "elements": [_mol_meta(obj)],
            "roles": [UNVERIFIED],
        }
    if isinstance(obj, tuple):
        if len(obj) != 2:
            raise TypeError(f"expected a 2-element tuple of Mol, got tuple[{len(obj)}]")
        if not all(isinstance(item, Chem.Mol) for item in obj):
            raise TypeError(
                "expected a 2-element tuple of Mol, got "
                + ", ".join(type(item).__name__ for item in obj)
            )
        return {
            "shape": "mol_pair",
            "elements": [_mol_meta(item) for item in obj],
            "roles": [UNVERIFIED, UNVERIFIED],
        }
    raise TypeError(f"expected rdkit Mol or 2-element Mol tuple, got {type(obj).__name__}")


__all__ = ["UNVERIFIED", "inspect_object"]
