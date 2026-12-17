"""R7-1A-3B inspector: heavy-atom coordinates for a frozen 2-Mol payload.

Runs inside the isolated child (same guards, allowlist, bwrap and runtime pin as the
R7-1A-2 compatibility inspector). It returns the deserialized pair's element list and
conformer coordinates; it never prepares, minimises or scores anything.
"""

from __future__ import annotations


def inspect_object(obj):
    if not isinstance(obj, tuple) or len(obj) != 2:
        raise TypeError("expected a 2-tuple of Mol objects")
    elements = []
    for mol in obj:
        if not hasattr(mol, "GetAtoms"):
            raise TypeError("expected RDKit Mol objects")
        atoms = [atom.GetSymbol() for atom in mol.GetAtoms()]
        conf = mol.GetConformer(0) if mol.GetNumConformers() else None
        coords = []
        if conf is not None:
            for index in range(mol.GetNumAtoms()):
                point = conf.GetAtomPosition(index)
                coords.append([round(float(point.x), 3), round(float(point.y), 3), round(float(point.z), 3)])
        bonds = [
            [int(bond.GetBeginAtomIdx()), int(bond.GetEndAtomIdx())]
            for bond in mol.GetBonds()
        ]
        elements.append(
            {
                "atoms": len(atoms),
                "heavy_atoms": sum(1 for symbol in atoms if symbol != "H"),
                "elements": atoms,
                "coords": coords,
                "bonds": bonds,
                "has_hydrogens": "H" in atoms,
            }
        )
    return {"shape": "mol_pair", "elements": elements}
