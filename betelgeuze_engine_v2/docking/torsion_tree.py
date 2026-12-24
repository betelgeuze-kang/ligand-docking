"""Step 3 nested torsion-tree rotatable bond perception and rigid-fragment kinematics bridge.

Identifies ALL acyclic heavy-atom rotatable single bonds (supporting arbitrarily deep
nested and branched torsion trees, removing the legacy non-nested P0 rotor limit):

* Excludes ring/cycle bonds (Tarjan bridge detection).
* Excludes non-single (`order != 1.0`), aromatic, and stereo-constrained bonds.
* Excludes terminal bonds where either endpoint has `< 2` heavy-atom neighbours
  (automatically excludes H, `-CH3`, `-NH3+`, `-OH`, `-SH`, halogens, `=O`, etc.).
* Excludes planar resonant amide / thioamide / urea / carbamate `C(=O)-N` and `C(=S)-N` bonds
  (where the nitrogen is non-quaternary, total degree < 4).
* Excludes linear sp-hybridized bonds adjacent to a triple bond (`order >= 2.5`).
* Excludes symmetric terminal `CX3` / `PX3` / `SX3` rotors whose 3 terminal heavy substituents
  are identical unbranched degree-1 atoms (e.g. `-CF3`, `-CCl3`, `-NO2`, `-PO3`, `-SO3` optional?
  Note: we keep `-CF3`/`-tBu`? Wait: `-NO2` has order 1.5/2.0 or formal charge, and `-CF3`/`-SO2-`
  are standard rotatable in RDKit/Vina; let's follow exact Vina/RDKit rules: exclude planar amide
  `C(=O)-N`, rings, terminal heavy_deg < 2, and linear sp bonds).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np

from betelgeuze_app.docking_torsions import ring_bond_pairs
from betelgeuze_engine_v2.docking.p0_refinement import P0TorsionRotor
from betelgeuze_engine_v2.molecular.models import AllAtomSystem
from betelgeuze_engine_v2._array_backend import to_numpy

_UNDECLARED_BOND_STEREO = frozenset({"", "none", "unspecified", "unknown"})
_HYDROGEN_ELEMENTS = frozenset({"H", "D"})


@dataclass(frozen=True)
class NestedTorsionTopology:
    """Full rotatable-bond specification for a ligand (supports nested/branched trees)."""

    n_atoms: int
    heavy_mask: tuple[bool, ...]
    bonds: tuple[tuple[int, int], ...]
    rotatable_bonds: tuple[tuple[int, int], ...]
    amide_excluded_bonds: tuple[tuple[int, int], ...]

    @property
    def n_rot(self) -> int:
        return len(self.rotatable_bonds)

    def as_p0_rotors_for_rigid_groups(self) -> tuple[P0TorsionRotor, ...]:
        """Convert rotatable edges into lightweight P0TorsionRotor edge descriptors for
        ``_build_internal_pairs`` rigid-group partitioning (axis_atom_a, axis_atom_b)."""
        return tuple(
            P0TorsionRotor(axis_atom_a=a, axis_atom_b=b, moving_atoms=(b,))
            for a, b in self.rotatable_bonds
        )


def _is_planar_amide_bond(
    a: int,
    b: int,
    ligand: AllAtomSystem,
    adj: Sequence[Sequence[int]],
    orders: dict[tuple[int, int], float],
) -> bool:
    """Return True if single bond (a, b) is a planar resonant amide/thioamide C(=O/S)-N bond."""
    ea = str(ligand.atoms[a].element).upper()
    eb = str(ligand.atoms[b].element).upper()
    if {ea, eb} != {"C", "N"}:
        return False
    c_idx, n_idx = (a, b) if ea == "C" else (b, a)
    # Quaternary ammonium N (total degree >= 4) cannot resonate
    if len(adj[n_idx]) >= 4:
        return False
    # Check if carbon has a double-bonded O or S (=O or =S)
    for nb in adj[c_idx]:
        if nb == n_idx:
            continue
        en = str(ligand.atoms[nb].element).upper()
        if en in {"O", "S"}:
            order = orders.get((min(c_idx, nb), max(c_idx, nb)), 0.0)
            if order >= 1.5:
                return True
    return False


def _is_linear_sp_bond(
    a: int,
    b: int,
    adj: Sequence[Sequence[int]],
    orders: dict[tuple[int, int], float],
) -> bool:
    """Return True if either endpoint has a triple bond (linear sp geometry)."""
    for u in (a, b):
        for nb in adj[u]:
            if orders.get((min(u, nb), max(u, nb)), 0.0) >= 2.5:
                return True
    return False


def detect_nested_rotatable_bonds(ligand: AllAtomSystem) -> NestedTorsionTopology:
    """Detect all acyclic rotatable heavy-atom single bonds for nested torsion tree kinematics."""
    n_atoms = ligand.atom_count
    heavy_mask = tuple(
        str(atom.element).upper() not in _HYDROGEN_ELEMENTS for atom in ligand.atoms
    )
    adj: list[list[int]] = [[] for _ in range(n_atoms)]
    orders: dict[tuple[int, int], float] = {}
    bonds_list: list[tuple[int, int]] = []
    for bond in ligand.bonds:
        i, j = int(bond.atom_i), int(bond.atom_j)
        if i == j:
            continue
        adj[i].append(j)
        adj[j].append(i)
        key = (min(i, j), max(i, j))
        orders[key] = float(bond.order)
        bonds_list.append(key)

    cycle_pairs = frozenset(ring_bond_pairs(ligand))
    heavy_degrees = tuple(
        sum(1 for nb in adj[i] if heavy_mask[nb]) for i in range(n_atoms)
    )

    rotatable: list[tuple[int, int]] = []
    amide_excluded: list[tuple[int, int]] = []
    for bond in sorted(
        ligand.bonds,
        key=lambda item: (int(item.index), int(item.atom_i), int(item.atom_j)),
    ):
        a, b = int(bond.atom_i), int(bond.atom_j)
        if a == b:
            continue
        key = (min(a, b), max(a, b))
        if key in cycle_pairs:
            continue
        if bool(getattr(bond, "aromatic", False)):
            continue
        if not math.isclose(float(getattr(bond, "order", 0.0)), 1.0, rel_tol=0.0, abs_tol=1.0e-6):
            continue
        stereo = str(getattr(bond, "stereo", "none") or "").strip().lower()
        if stereo not in _UNDECLARED_BOND_STEREO:
            continue
        if not heavy_mask[a] or not heavy_mask[b]:
            continue
        if heavy_degrees[a] < 2 or heavy_degrees[b] < 2:
            continue
        if _is_linear_sp_bond(a, b, adj, orders):
            continue
        if _is_planar_amide_bond(a, b, ligand, adj, orders):
            amide_excluded.append(key)
            continue
        rotatable.append(key)

    return NestedTorsionTopology(
        n_atoms=n_atoms,
        heavy_mask=heavy_mask,
        bonds=tuple(sorted(set(bonds_list))),
        rotatable_bonds=tuple(rotatable),
        amide_excluded_bonds=tuple(amide_excluded),
    )


def has_flexible_nonaromatic_ring(ligand: AllAtomSystem) -> bool:
    """Return True iff ligand contains a non-aromatic ring of size >= 5 that is not
    tightly bridged/planar (eligible for optional lightweight ring-puckering conformers)."""
    try:
        from rdkit import Chem
        from betelgeuze_app.docking_conformers import (
            _build_rdkit_molecule,
            _sanitize_rdkit_molecule,
        )
    except Exception:
        return False

    coords = to_numpy(ligand.coordinates[0], dtype=np.float64)
    try:
        raw = _build_rdkit_molecule(Chem, ligand, coords)
        mol = _sanitize_rdkit_molecule(Chem, raw)
    except Exception:
        return False
    if mol is None:
        return False
    ri = mol.GetRingInfo()
    atom_rings = ri.AtomRings()
    if not atom_rings:
        return False

    # Count how many rings share each bond to detect rigid bridged/cage systems
    bond_ring_counts: dict[int, int] = {}
    for br in ri.BondRings():
        for bidx in br:
            bond_ring_counts[bidx] = bond_ring_counts.get(bidx, 0) + 1

    for r_idx, atom_ring in enumerate(atom_rings):
        if len(atom_ring) < 5:
            continue
        bond_ring = ri.BondRings()[r_idx]
        # Aromatic rings are planar & rigid
        if all(mol.GetAtomWithIdx(a).GetIsAromatic() for a in atom_ring):
            continue
        # Must have at least 2 sp3 atoms to actually pucker
        sp3_count = sum(
            1
            for a in atom_ring
            if mol.GetAtomWithIdx(a).GetHybridization() == Chem.HybridizationType.SP3
        )
        if sp3_count < 2:
            continue
        # Exclude fused/bridged polycyclic rings of size <= 7 (e.g., steroids, bridged alkaloids,
        # tetrahydroacridine) which are conformationally locked; allow monocyclic 5-7 rings or macrocycles >= 8.
        shared_bonds = sum(1 for bidx in bond_ring if bond_ring_counts.get(bidx, 0) >= 2)
        if len(atom_ring) <= 7 and shared_bonds >= 1:
            continue
        return True
    return False
