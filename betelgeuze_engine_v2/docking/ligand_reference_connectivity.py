"""Reference-ligand bond graphs from PDB CONECT records (static, element-level).

This module is the reference side of the R7-1B correspondence bond contract: the
pose side comes from the deserialized RDKit molecule (the inspector emits bond
index pairs), and the crystal residue side comes from ``CONECT`` records of the
frozen complex PDB.

Scope: **element + connectivity only**. Bond orders, aromaticity and stereo are
not interpreted here, so the resulting graph supports an
``ELEMENT_CONNECTIVITY_PRESERVING`` correspondence claim, never a chemical
equivalence claim.

Atom indices are aligned with ``ligand_residue_correspondence.parse_residue_coords``
(file order of HETATM records within the residue); hydrogens are dropped and the
remaining atoms are renumbered in the same order.
"""

from __future__ import annotations

from typing import Mapping

from betelgeuze_engine_v2.docking.ligand_residue_correspondence import WATER_RESIDUES

CONTRACT = "r7-1b4-pdb-connectivity/1.0.0"


def _residue_key(line: str) -> str:
    return f"{line[17:20].strip()}:{line[21]}:{line[22:26].strip()}{line[26]}"


def parse_conect_bonds(
    pdb_text: str, *, exclude: frozenset[str] = WATER_RESIDUES
) -> dict[str, tuple[tuple[int, int], ...]]:
    """Map HETATM residue key -> heavy-atom bond pairs in FILE order.

    Residues without any ``CONECT`` records are absent from the result, which the
    caller must treat as "no reference bond graph" (element-only correspondence).
    """
    atoms: dict[int, tuple[str, int, str]] = {}
    per_residue: dict[str, list[int]] = {}
    for line in pdb_text.splitlines():
        if not line.startswith(("ATOM", "HETATM")):
            continue
        try:
            serial = int(line[6:11])
        except ValueError:
            continue
        if line.startswith("ATOM"):
            continue
        name = line[17:20].strip()
        if name in exclude:
            continue
        element = line[76:78].strip() or line[12:16].strip()[:1]
        key = _residue_key(line)
        order = per_residue.setdefault(key, [])
        order.append(serial)
        atoms[serial] = (key, len(order) - 1, element)

    heavy_position: dict[str, dict[int, int]] = {}
    for key, serial_order in per_residue.items():
        mapping: dict[int, int] = {}
        for index, serial in enumerate(serial_order):
            element = atoms[serial][2]
            if element == "H":
                continue
            mapping[serial] = len(mapping)
        heavy_position[key] = mapping

    edges: dict[str, set[tuple[int, int]]] = {}
    for line in pdb_text.splitlines():
        if not line.startswith("CONECT"):
            continue
        try:
            source = int(line[6:11])
        except ValueError:
            continue
        source_entry = atoms.get(source)
        if source_entry is None:
            continue
        key, _position, element = source_entry
        positions = heavy_position.get(key, {})
        if source not in positions:
            continue
        for offset in range(11, len(line), 5):
            chunk = line[offset : offset + 5].strip()
            if not chunk:
                continue
            try:
                target = int(chunk)
            except ValueError:
                continue
            target_entry = atoms.get(target)
            if target_entry is None:
                continue
            target_key, _tpos, target_element = target_entry
            if target_key != key or element == "H" or target_element == "H":
                continue
            if target not in positions:
                continue
            i, j = positions[source], positions[target]
            edges.setdefault(key, set()).add((min(i, j), max(i, j)))

    return {key: tuple(sorted(values)) for key, values in edges.items()}


def validate_bond_graph(
    bonds: Mapping | None, atom_count: int
) -> tuple[tuple[int, int], ...] | None:
    """Normalise a bond graph; unknown formats return ``None`` (element-only)."""
    if bonds is None:
        return None
    pairs = []
    for pair in bonds:
        try:
            i, j = (int(value) for value in pair)
        except (TypeError, ValueError):
            return None
        if not (0 <= i < atom_count and 0 <= j < atom_count) or i == j:
            return None
        pairs.append((min(i, j), max(i, j)))
    return tuple(sorted(set(pairs)))
