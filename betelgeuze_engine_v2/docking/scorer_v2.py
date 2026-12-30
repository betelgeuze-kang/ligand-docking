"""Step 2 (P1a) C^1 Surface-Distance Scorer v2 (Rust native + Python reference).

Implements a single C^1 continuous surface-distance energy potential E_v2(X)
with exact analytic atomic gradients, calibrated heavy-atom radii, smoothstep
cutoff switching [6.5, 8.0] A, strictly upper-triangular internal ligand energy
(without arbitrary reference subtraction or double counting), zero-inside soft
pocket box wall, and explicit A/B ablation modes:

* ``hbond_mode="nondirectional"`` (V2-Base-ND)
* ``hbond_mode="directional"`` (V2-Base-Dir)
* ``w_elec`` (0.0 for V2-Base, >0.0 for V2-Elec)

Claim flags remain strictly False until full scientific validation is passed.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
from typing import Any, Callable, Literal, Mapping, Sequence

import numpy as np

from betelgeuze_engine_v2._array_backend import is_torch_tensor, to_numpy
from betelgeuze_engine_v2.docking.p0_refinement.types import (
    P0ObjectiveSample,
    P0TorsionRotor,
)
from betelgeuze_engine_v2._numpy_molecular import AllAtomSystem

SCORER_V2_BACKEND_ID = "betelgeuze_engine_v2.docking.scorer_v2"
SCORER_V2_SCHEMA_ID = "betelgeuze.engine_v2_scorer_v2/1.0.0"

# Calibrated heavy-atom radii (Angstrom; Vina/X-Score scale, resolving Bondi 1.70 A over-compression)
SCORER_V2_METAL_ELEMENTS: frozenset[str] = frozenset(
    {"ZN", "MG", "FE", "MN", "CA", "CU", "CO", "NI", "NA", "K", "CD", "HG"}
)
SCORER_V2_RADII_ANGSTROM: dict[str, float] = {
    "C": 1.90,
    "N": 1.80,
    "O": 1.70,
    "S": 2.00,
    "P": 2.10,
    "F": 1.50,
    "CL": 1.80,
    "BR": 2.00,
    "I": 2.20,
    "B": 1.92,
    "SI": 2.10,
    "SE": 2.00,
    **{metal: 1.20 for metal in SCORER_V2_METAL_ELEMENTS},
}

# Standard RDKit van der Waals radii (A) used strictly for the C^1 Pauli core
# exclusion boundary r_core = core_vdw_ratio * (r_vdw_i + r_vdw_j) on non-metal pairs.
SCORER_V2_VDW_RADII_ANGSTROM: dict[str, float] = {
    "H": 1.20,
    "D": 1.20,
    "C": 1.70,
    "N": 1.60,
    "O": 1.55,
    "S": 1.80,
    "P": 1.95,
    "F": 1.50,
    "CL": 1.80,
    "BR": 1.90,
    "I": 2.10,
    "B": 1.92,
    "SI": 2.10,
    "SE": 1.90,
    **{metal: 1.20 for metal in SCORER_V2_METAL_ELEMENTS},
}
_HYDROGEN_ELEMENTS = frozenset({"H", "D"})
_HETEROATOM_ELEMENTS = frozenset({"N", "O", "S", "P", "F", "CL", "BR", "I", "SE", "B", "SI"})
_HYDROPHOBIC_HALOGENS = frozenset({"CL", "BR", "I"})
_COULOMB_CONST_DIV_4 = 332.0637 / 4.0
_R_SAFE_EPS = 1.0e-12

# Receptor flag bitmap layout (shared with Rust REC_FLAG_* bits).
RECEPTOR_FLAG_HYDROPHOBIC = 0x01
RECEPTOR_FLAG_DONOR = 0x02
RECEPTOR_FLAG_ACCEPTOR = 0x04
RECEPTOR_FLAG_METAL = 0x08
RECEPTOR_FLAG_BINDING_WATER = 0x10

BINDING_WATER_RESIDUE_NAMES: frozenset[str] = frozenset(
    {"HOH", "WAT", "DOD", "H2O"}
)

# Uncalibrated opt-in metal-coordination chelation well constants (Angstrom /
# kcal/mol).  Chosen for a smooth finite C1 well centered at 2.15 A with a
# short-range bounded repulsive wall and finite cutoff; not a calibrated force
# field or affinity claim.
METAL_COORDINATION_R0_ANGSTROM = 2.15
METAL_COORDINATION_SIGMA_ANGSTROM = 0.55
METAL_COORDINATION_WELL_DEPTH_KCAL = 2.5
METAL_COORDINATION_REP_START_ANGSTROM = 1.95
METAL_COORDINATION_REP_FLOOR_ANGSTROM = 1.20
METAL_COORDINATION_REP_DEPTH_KCAL = 12.0
METAL_COORDINATION_CUTOFF_ON_ANGSTROM = 4.0
METAL_COORDINATION_CUTOFF_OFF_ANGSTROM = 5.0

# Wave 10B / Step 12 Phase 5 metal_coordination v3 exact-scorer constants
# (mirrors rust_engine_v2/src/scorer_v2.rs METAL_V2_*).  The legacy radial
# helper above remains unchanged for backward compatibility with Wave 9/10A
# direct helper tests; exact scoring uses the capped + directional path below
# and the Rust affinity grid uses the radial scalar (depth/window/wall) only.
# Depth 1.50 / per-metal cap 2.50 / total cap 3.00 preserves single-donor
# energetics while reducing double-tanh saturation on multi-metal complexes.
METAL_COORDINATION_V2_DEPTH_KCAL = 1.5
METAL_COORDINATION_V2_OPT_LO_ANGSTROM = 1.95
METAL_COORDINATION_V2_OPT_HI_ANGSTROM = 2.45
METAL_COORDINATION_V2_CUTOFF_ANGSTROM = 2.80
METAL_COORDINATION_V2_INNER_ANGSTROM = 1.75
METAL_COORDINATION_V2_WALL_FLOOR_ANGSTROM = 1.20
METAL_COORDINATION_V2_WALL_DEPTH_KCAL = 12.0
METAL_COORDINATION_V2_CAP_PER_METAL_KCAL = 2.5
METAL_COORDINATION_V2_CAP_TOTAL_KCAL = 3.0
METAL_COORDINATION_V2_DIR_COS_START = 0.0
METAL_COORDINATION_V2_DIR_COS_END = 0.8
METAL_COORDINATION_V2_RUNTIME_NEIGHBOR_CUTOFF_ANGSTROM = 2.05

# Uncalibrated opt-in binding-water v2 constants: stricter structural filter
# (max 3 waters, hard cap 4; <=3.2 A H-bonds to >=2 distinct protein residues;
# >=8 protein heavy atoms within a 6.0 A burial shell) and two-scale bounded
# energies (bridge <=0.5 kcal/mol per water; finite displacement <=3.0 kcal/mol
# per water).
BINDING_WATER_MAX_WATERS = 3
BINDING_WATER_HARD_MAX_WATERS = 4
WATER_HBOND_DISTANCE_CUTOFF_ANGSTROM = 3.2
WATER_MIN_DISTINCT_PROTEIN_RESIDUES = 2
WATER_BURIAL_SHELL_ANGSTROM = 6.0
WATER_MIN_PROTEIN_HEAVY_ATOMS = 8
WATER_BRIDGE_R0_ANGSTROM = 2.85
WATER_BRIDGE_SIGMA_ANGSTROM = 0.45
WATER_BRIDGE_CONTACT_DEPTH_KCAL = 1.0
WATER_BRIDGE_CAP_KCAL = 0.5
WATER_BRIDGE_CUTOFF_ON_ANGSTROM = 3.0
WATER_BRIDGE_CUTOFF_OFF_ANGSTROM = 3.2
WATER_DISPLACE_CAP_KCAL = 3.0
WATER_DISPLACE_HI_FRACTION = 0.85
WATER_DISPLACE_FLOOR_FRACTION = 0.45


def scorer_v2_heavy_radius(element: str) -> float:
    """Return calibrated heavy-atom radius in Angstrom; fail-closed on unknown elements."""
    sym = str(element or "").strip().upper()
    if sym in _HYDROGEN_ELEMENTS:
        raise ValueError("scorer_v2_heavy_radius must not be called on hydrogen")
    radius = SCORER_V2_RADII_ANGSTROM.get(sym)
    if radius is None:
        raise ValueError(f"scorer_v2: unsupported heavy element {element!r}")
    return float(radius)


@dataclass(frozen=True)
class ScorerV2Config:
    """Parameters for C^1 surface-distance scorer_v2 (Phase 2A Zero-Fit defaults)."""

    r_on: float = 6.5
    r_cut: float = 8.0
    w_g1: float = -0.035579
    w_g2: float = -0.005156
    w_rep: float = 0.840245
    w_hyd: float = -0.035069
    w_hb: float = -0.587439
    w_elec: float = 0.0
    w_box: float = 1.0
    soft_rep_scale: float = 0.25
    core_vdw_ratio: float = 0.77
    w_core: float = 80.0
    hbond_mode: Literal["nondirectional", "directional"] = "nondirectional"
    metal_coordination: bool = False
    keep_binding_waters: bool = False
    flex_residues: Sequence[str] | None = None

    def __post_init__(self) -> None:
        if self.hbond_mode not in {"nondirectional", "directional"}:
            raise ValueError(f"unsupported hbond_mode: {self.hbond_mode!r}")
        if not (0.0 < self.r_on < self.r_cut):
            raise ValueError("require 0 < r_on < r_cut")
        if not (0.0 < self.soft_rep_scale <= 1.0):
            raise ValueError("soft_rep_scale must be in (0, 1]")
        if not isinstance(self.metal_coordination, bool):
            raise ValueError("metal_coordination must be a bool")
        if not isinstance(self.keep_binding_waters, bool):
            raise ValueError("keep_binding_waters must be a bool")
        from betelgeuze_engine_v2.docking import flex_sidechains

        normalized_flex = flex_sidechains.normalize_flex_residue_tokens(
            self.flex_residues
        )
        object.__setattr__(self, "flex_residues", normalized_flex)


@dataclass(frozen=True)
class ScorerV2Typing:
    """Deterministic atom typing and internal pair topology for one complex."""

    n_lig_total: int
    lig_heavy_indices: tuple[int, ...]
    lig_heavy_radii: tuple[float, ...]
    lig_heavy_vdw: tuple[float, ...]
    lig_heavy_hyd: tuple[bool, ...]
    lig_heavy_donor: tuple[bool, ...]
    lig_heavy_acceptor: tuple[bool, ...]
    lig_heavy_donor_hs: tuple[tuple[int, ...], ...]

    rec_heavy_indices: tuple[int, ...]
    rec_heavy_coords: np.ndarray  # [M_h, 3] float64
    rec_heavy_radii: tuple[float, ...]
    rec_heavy_vdw: tuple[float, ...]
    rec_heavy_hyd: tuple[bool, ...]
    rec_heavy_donor: tuple[bool, ...]
    rec_heavy_acceptor: tuple[bool, ...]
    rec_heavy_metal: tuple[bool, ...]
    rec_heavy_donor_h_coords: tuple[tuple[tuple[float, float, float], ...], ...]

    lig_charges: tuple[float, ...]
    rec_all_coords: np.ndarray  # [M_all, 3] float64
    rec_all_charges: tuple[float, ...]

    internal_pairs: tuple[tuple[int, int], ...]  # strictly upper-triangular heavy indices hi < hk
    internal_rep_only_pairs: tuple[tuple[int, int, float], ...]  # (li, lk, r_core) pure repulsive guard
    # Opt-in feature typing (appended for backwards compatibility).
    lig_heavy_metal_coordinating: tuple[bool, ...] = ()
    rec_heavy_binding_water: tuple[bool, ...] = ()
    rec_heavy_flexible_sidechain: tuple[bool, ...] = ()
    # Optional exact ligand heavy-atom covalent neighbor topology for
    # metal_coordination v2 directional geometry.  Each entry is indexed by
    # ligand heavy index and stores full ligand atom indices of bonded heavy
    # neighbors.  Empty tuple means callers did not supply topology; the
    # exact reference and Rust context then use Rust's deterministic <=2.05 A
    # heavy-atom distance fallback.
    lig_heavy_neighbor_indices: tuple[tuple[int, ...], ...] = ()


def _build_bond_adjacency(system: AllAtomSystem) -> tuple[list[list[int]], dict[tuple[int, int], float]]:
    adj: list[list[int]] = [[] for _ in range(system.atom_count)]
    orders: dict[tuple[int, int], float] = {}
    for bond in system.bonds:
        i, j = int(bond.atom_i), int(bond.atom_j)
        adj[i].append(j)
        adj[j].append(i)
        orders[(min(i, j), max(i, j))] = float(bond.order)
    return adj, orders


def _infer_receptor_heavy_adjacency(
    receptor: AllAtomSystem,
    rec_coords: np.ndarray,
) -> list[list[int]]:
    """Infer covalent heavy-atom bonds for receptor atoms (intra-residue + peptide bonds).

    PDB receptors lack CONECT records for standard amino acids, so distance-based
    intra-residue + adjacent-residue peptide connectivity provides a general,
    residue-agnostic bond graph covering standard AAs, modified AAs, and cofactors.
    """
    n = receptor.atom_count
    adj: list[set[int]] = [set() for _ in range(n)]
    for bond in receptor.bonds:
        i, j = int(bond.atom_i), int(bond.atom_j)
        adj[i].add(j)
        adj[j].add(i)

    # Intra-residue heavy-atom covalent bonds
    for res in receptor.residues:
        heavy = [
            idx
            for idx in res.atom_indices
            if str(receptor.atoms[idx].element).upper() not in _HYDROGEN_ELEMENTS
        ]
        m = len(heavy)
        for a in range(m):
            ia = heavy[a]
            ea = str(receptor.atoms[ia].element).upper()
            if ea in SCORER_V2_METAL_ELEMENTS:
                continue
            pa = rec_coords[ia]
            for b in range(a + 1, m):
                ib = heavy[b]
                eb = str(receptor.atoms[ib].element).upper()
                if eb in SCORER_V2_METAL_ELEMENTS:
                    continue
                pb = rec_coords[ib]
                dx = pa[0] - pb[0]
                dy = pa[1] - pb[1]
                dz = pa[2] - pb[2]
                d2 = dx * dx + dy * dy + dz * dz
                # S/Se/P bonds up to ~2.15 A; C/N/O/F bonds up to ~1.92 A
                cutoff = 2.15 if (ea in {"S", "SE", "P", "CL", "BR", "I"} or eb in {"S", "SE", "P", "CL", "BR", "I"}) else 1.92
                if 0.4 * 0.4 <= d2 <= cutoff * cutoff:
                    adj[ia].add(ib)
                    adj[ib].add(ia)

    # Peptide C(i)-N(i+1) bonds within each chain
    for chain in receptor.chains:
        r_indices = chain.residue_indices
        for pos in range(len(r_indices) - 1):
            r_curr = receptor.residues[r_indices[pos]]
            r_next = receptor.residues[r_indices[pos + 1]]
            c_idx = next((idx for idx in r_curr.atom_indices if receptor.atoms[idx].name == "C"), None)
            n_idx = next((idx for idx in r_next.atom_indices if receptor.atoms[idx].name == "N"), None)
            if c_idx is not None and n_idx is not None:
                diff = rec_coords[c_idx] - rec_coords[n_idx]
                if float(np.dot(diff, diff)) <= 1.75 * 1.75:
                    adj[c_idx].add(n_idx)
                    adj[n_idx].add(c_idx)

    return [sorted(s) for s in adj]


def _is_restricted_nitrogen(
    idx: int,
    system: AllAtomSystem,
    adj: Sequence[Sequence[int]],
    orders: Mapping[tuple[int, int], float],
) -> bool:
    """Exclude amide, sulfonamide, guanidinium, and pyrrolic NH nitrogens from H-bond acceptors."""
    atom = system.atoms[idx]
    elem = str(atom.element).upper()
    if elem != "N":
        return False
    attached_h = [nb for nb in adj[idx] if str(system.atoms[nb].element).upper() in _HYDROGEN_ELEMENTS]
    # Pyrrolic aromatic NH (e.g., TRP NE1, pyrrole, indole)
    if atom.aromatic and attached_h:
        return True
    # Check neighbors for carbonyl C=O, sulfonyl S(=O)2, or guanidinium C(N)3
    for center in adj[idx]:
        c_elem = str(system.atoms[center].element).upper()
        if c_elem == "C":
            n_count = 0
            has_carbonyl_o = False
            for other in adj[center]:
                if other == idx:
                    continue
                o_elem = str(system.atoms[other].element).upper()
                if o_elem == "O":
                    bond_order = orders.get((min(center, other), max(center, other)), 0.0)
                    # Explicit double bond or PDB receptor carbonyl O (degree 1 heavy O on C)
                    heavy_deg_o = sum(
                        1
                        for nb in adj[other]
                        if str(system.atoms[nb].element).upper() not in _HYDROGEN_ELEMENTS
                    )
                    if bond_order >= 1.5 or (bond_order == 0.0 and heavy_deg_o == 1):
                        has_carbonyl_o = True
                elif o_elem == "N":
                    n_count += 1
            if has_carbonyl_o:
                return True
            # Guanidinium carbon bonded to 3 nitrogens (ARG CZ)
            if n_count >= 2:
                return True
        elif c_elem == "S":
            o_cnt = sum(
                1
                for other in adj[center]
                if other != idx and str(system.atoms[other].element).upper() == "O"
            )
            if o_cnt >= 2:
                return True
    return False


def _classify_atom(
    idx: int,
    system: AllAtomSystem,
    adj: Sequence[Sequence[int]],
    orders: Mapping[tuple[int, int], float],
    *,
    is_receptor: bool,
) -> tuple[bool, bool, bool, bool, tuple[int, ...]]:
    """Return (is_hydrophobic, is_donor, is_acceptor, is_metal, attached_h_indices)."""
    atom = system.atoms[idx]
    elem = str(atom.element).upper()
    if elem in SCORER_V2_METAL_ELEMENTS:
        # Metals coordinate ligand O/N/S acceptors (Lewis acid donor-like, nondirectional)
        return False, True, False, True, ()

    attached_h = tuple(
        nb for nb in adj[idx] if str(system.atoms[nb].element).upper() in _HYDROGEN_ELEMENTS
    )
    heavy_nbs = [
        nb for nb in adj[idx] if str(system.atoms[nb].element).upper() not in _HYDROGEN_ELEMENTS
    ]
    heavy_nb_elems = [str(system.atoms[nb].element).upper() for nb in heavy_nbs]

    # Hydrophobic rule (Vina/X-Score scale):
    # - Nonpolar carbon: C bonded ONLY to C or H (zero bonded heteroatoms)
    # - Halogens: Cl, Br, I
    # - Nonpolar S: S not bonded to H, O, or N (thioether/disulfide/thiophene)
    is_hyd = False
    if elem == "C":
        if not any(ne in _HETEROATOM_ELEMENTS for ne in heavy_nb_elems):
            is_hyd = True
    elif elem in _HYDROPHOBIC_HALOGENS:
        is_hyd = True
    elif elem == "S":
        if not attached_h and not any(ne in {"O", "N"} for ne in heavy_nb_elems):
            is_hyd = True

    # Donor rule: N/O (or S-H) carrying at least one bonded polar H
    is_donor = False
    if elem in {"N", "O", "S"} and attached_h:
        is_donor = True
    elif is_receptor and elem in {"N", "O"} and not attached_h:
        # Fallback for receptor residues outside pocket H-addition radius (if any)
        res_name = system.residues[atom.residue_index].name if 0 <= atom.residue_index < len(system.residues) else ""
        aname = atom.name.upper()
        if (aname == "N" and res_name != "PRO") or (res_name, aname) in {
            ("ARG", "NE"), ("ARG", "NH1"), ("ARG", "NH2"),
            ("ASN", "ND2"), ("GLN", "NE2"), ("HIS", "ND1"), ("HIS", "NE2"),
            ("LYS", "NZ"), ("SER", "OG"), ("THR", "OG1"), ("TRP", "NE1"), ("TYR", "OH"),
        }:
            is_donor = True

    # Acceptor rule: O (formal_charge <= 0) or non-restricted N (formal_charge <= 0) or anionic/thiocarbonyl S
    is_acceptor = False
    if elem == "O" and int(atom.formal_charge) <= 0:
        is_acceptor = True
    elif elem == "N" and int(atom.formal_charge) <= 0:
        # Exclude protonated ammonium / quaternary N (4 bonds total)
        total_deg = len(heavy_nbs) + len(attached_h)
        if total_deg < 4 and not _is_restricted_nitrogen(idx, system, adj, orders):
            # In receptor PDB, TRP NE1 is aromatic pyrrolic NH even if aromatic flag wasn't set
            if is_receptor:
                res_name = system.residues[atom.residue_index].name if 0 <= atom.residue_index < len(system.residues) else ""
                aname = atom.name.upper()
                if (res_name, aname) in {
                    ("TRP", "NE1"), ("LYS", "NZ"),
                    ("ARG", "NE"), ("ARG", "NH1"), ("ARG", "NH2"),
                    ("ASN", "ND2"), ("GLN", "NE2"),
                } or aname == "N":
                    is_acceptor = False
                else:
                    is_acceptor = True
            else:
                is_acceptor = True
    elif elem == "S" and not is_receptor:
        # Thiolate or thiocarbonyl S can accept H-bonds / coordinate metals
        if int(atom.formal_charge) < 0:
            is_acceptor = True
        else:
            for nb in heavy_nbs:
                if orders.get((min(idx, nb), max(idx, nb)), 0.0) >= 1.8:
                    is_acceptor = True
                    break

    return is_hyd, is_donor, is_acceptor, False, attached_h


def _build_internal_pairs(
    ligand: AllAtomSystem,
    lig_heavy_indices: Sequence[int],
    rotors: Sequence[P0TorsionRotor],
    *,
    heavy_14_ratio: float = 0.77,
    hydrogen_core_ratio: float = 0.62,
) -> tuple[tuple[tuple[int, int], ...], tuple[tuple[int, int, float], ...]]:
    """Build strictly upper-triangular internal pairs:
    1. ``internal_pairs``: heavy pairs {(hi, hk) : hi < hk, graph_dist >= 4, not in same rigid group}.
    2. ``internal_rep_only_pairs``: pure-repulsive Pauli Core guard pairs (li, lk, r_core) covering
       heavy 1-4 pairs (graph_dist == 3, not in same rigid group) and H-involving pairs
       (graph_dist >= 4, not in same rigid group) to prevent atomic fusion (e.g., 1eby 0.78 A H-H).
    """
    n_all = ligand.atom_count
    adj: list[list[int]] = [[] for _ in range(n_all)]
    for bond in ligand.bonds:
        i, j = int(bond.atom_i), int(bond.atom_j)
        adj[i].append(j)
        adj[j].append(i)

    rot_edges: set[tuple[int, int]] = set()
    for rotor in rotors:
        a, b = int(rotor.axis_atom_a), int(rotor.axis_atom_b)
        rot_edges.add((min(a, b), max(a, b)))

    rigid_group = [-1] * n_all
    gid = 0
    for start in range(n_all):
        if rigid_group[start] != -1:
            continue
        q = deque([start])
        rigid_group[start] = gid
        while q:
            u = q.popleft()
            for v in adj[u]:
                if rigid_group[v] != -1:
                    continue
                if (min(u, v), max(u, v)) in rot_edges:
                    continue
                rigid_group[v] = gid
                q.append(v)
        gid += 1

    heavy_pos = {li: hi for hi, li in enumerate(lig_heavy_indices)}
    vdw_all = [
        float(SCORER_V2_VDW_RADII_ANGSTROM.get(str(a.element).upper(), 1.70))
        for a in ligand.atoms
    ]
    is_h_all = [str(a.element).upper() in _HYDROGEN_ELEMENTS for a in ligand.atoms]

    heavy_pairs: list[tuple[int, int]] = []
    rep_only_pairs: list[tuple[int, int, float]] = []
    for i in range(n_all):
        dist = [-1] * n_all
        dist[i] = 0
        q = deque([i])
        while q:
            u = q.popleft()
            du = dist[u]
            if du >= 4:
                continue
            for v in adj[u]:
                if dist[v] == -1:
                    dist[v] = du + 1
                    q.append(v)
        gi = rigid_group[i]
        for k in range(i + 1, n_all):
            if rigid_group[k] == gi:
                continue
            dg = dist[k]
            if dg in (1, 2):
                continue
            if not is_h_all[i] and not is_h_all[k]:
                if dg == -1 or dg >= 4:
                    heavy_pairs.append((heavy_pos[i], heavy_pos[k]))
                elif dg == 3:
                    rep_only_pairs.append((i, k, heavy_14_ratio * (vdw_all[i] + vdw_all[k])))
            else:
                if dg == -1 or dg >= 4:
                    rep_only_pairs.append((i, k, hydrogen_core_ratio * (vdw_all[i] + vdw_all[k])))
    heavy_pairs.sort()
    return tuple(heavy_pairs), tuple(rep_only_pairs)


def identify_binding_waters(
    receptor: AllAtomSystem,
    *,
    pocket_center: Sequence[float] | None = None,
    pocket_radius_angstrom: float | None = None,
    pocket_size: Sequence[float] | None = None,
    max_waters: int = BINDING_WATER_MAX_WATERS,
    hbond_distance_cutoff_angstrom: float = WATER_HBOND_DISTANCE_CUTOFF_ANGSTROM,
    min_distinct_protein_residues: int = WATER_MIN_DISTINCT_PROTEIN_RESIDUES,
    burial_shell_angstrom: float = WATER_BURIAL_SHELL_ANGSTROM,
    min_protein_heavy_atoms: int = WATER_MIN_PROTEIN_HEAVY_ATOMS,
) -> dict[str, Any]:
    """Deterministically identify up to ``max_waters`` structural pocket waters.

    v2 structural filter (all criteria deterministic):

    * candidate water is an oxygen atom in a ``HOH/WAT/DOD/H2O`` residue inside
      the pocket radius (explicit radius or half-diagonal of the pocket box);
    * it forms H-bonds (distance <= ``hbond_distance_cutoff_angstrom``, default
      3.2 A) with polar N/O/S/F atoms belonging to at least
      ``min_distinct_protein_residues`` (default 2) distinct polymer protein
      residues;
    * it is buried: at least ``min_protein_heavy_atoms`` (default 8) polymer
      protein heavy atoms lie within ``burial_shell_angstrom`` (default 6.0 A).

    Qualifying waters are ranked deterministically by
    ``(pocket_distance, -hbond_residue_count, -burial_heavy_atom_count,
    atom_index)`` (pocket-center proximity first, then stronger H-bond/burial
    network) and capped at ``max_waters`` (default 3, hard cap 4).  This
    is an uncalibrated geometric selection rule, not a validated water
    thermodynamics claim.
    """

    if not isinstance(receptor, AllAtomSystem):
        raise TypeError("receptor must be an AllAtomSystem")
    if (
        not isinstance(max_waters, int)
        or isinstance(max_waters, bool)
        or max_waters < 1
        or max_waters > BINDING_WATER_HARD_MAX_WATERS
    ):
        raise ValueError(
            f"max_waters must be an integer in [1, {BINDING_WATER_HARD_MAX_WATERS}]"
        )
    if not (
        isinstance(hbond_distance_cutoff_angstrom, (int, float))
        and not isinstance(hbond_distance_cutoff_angstrom, bool)
        and math.isfinite(float(hbond_distance_cutoff_angstrom))
        and float(hbond_distance_cutoff_angstrom) > 0.0
    ):
        raise ValueError("hbond_distance_cutoff_angstrom must be finite and positive")
    if (
        not isinstance(min_distinct_protein_residues, int)
        or isinstance(min_distinct_protein_residues, bool)
        or min_distinct_protein_residues < 1
    ):
        raise ValueError("min_distinct_protein_residues must be a positive integer")
    if (
        not isinstance(burial_shell_angstrom, (int, float))
        or isinstance(burial_shell_angstrom, bool)
        or not math.isfinite(float(burial_shell_angstrom))
        or float(burial_shell_angstrom) <= 0.0
    ):
        raise ValueError("burial_shell_angstrom must be finite and positive")
    if (
        not isinstance(min_protein_heavy_atoms, int)
        or isinstance(min_protein_heavy_atoms, bool)
        or min_protein_heavy_atoms < 0
    ):
        raise ValueError("min_protein_heavy_atoms must be a non-negative integer")
    if pocket_radius_angstrom is None and pocket_size is not None:
        size_values = [float(value) for value in pocket_size]
        if len(size_values) != 3 or any(
            not math.isfinite(value) or value <= 0.0 for value in size_values
        ):
            raise ValueError("pocket_size must contain three finite positive numbers")
        resolved_radius: float | None = 0.5 * math.sqrt(
            sum(value * value for value in size_values)
        )
    elif pocket_radius_angstrom is not None:
        resolved_radius = float(pocket_radius_angstrom)
        if not math.isfinite(resolved_radius) or resolved_radius <= 0.0:
            raise ValueError("pocket_radius_angstrom must be finite and positive")
    else:
        resolved_radius = None
    center_array: np.ndarray | None = None
    if pocket_center is not None:
        center_values = [float(value) for value in pocket_center]
        if len(center_values) != 3 or not all(
            math.isfinite(value) for value in center_values
        ):
            raise ValueError("pocket_center must contain three finite numbers")
        center_array = np.asarray(center_values, dtype=np.float64)

    coords = np.asarray(receptor.coordinates_np[0], dtype=np.float64)
    polar_coords: list[tuple[float, float, float]] = []
    polar_indices: list[int] = []
    polar_residues: list[int] = []
    protein_heavy_coords: list[tuple[float, float, float]] = []
    protein_heavy_residues: list[int] = []
    for atom in receptor.atoms:
        elem = str(atom.element).upper()
        if elem in _HYDROGEN_ELEMENTS:
            continue
        residue = (
            receptor.residues[int(atom.residue_index)]
            if 0 <= int(atom.residue_index) < len(receptor.residues)
            else None
        )
        res_name = (
            str(residue.name).strip().upper() if residue is not None else ""
        )
        if res_name in BINDING_WATER_RESIDUE_NAMES:
            continue
        is_protein = bool(
            residue is not None
            and str(residue.entity_type).strip().lower() == "polymer"
        )
        if not is_protein:
            continue
        row = coords[int(atom.index)]
        xyz = (float(row[0]), float(row[1]), float(row[2]))
        if elem in SCORER_V2_METAL_ELEMENTS:
            continue
        protein_heavy_coords.append(xyz)
        protein_heavy_residues.append(int(atom.residue_index))
        if elem in {"N", "O", "S", "F"}:
            polar_indices.append(int(atom.index))
            polar_coords.append(xyz)
            polar_residues.append(int(atom.residue_index))
    polar_arr = (
        np.asarray(polar_coords, dtype=np.float64).reshape(-1, 3)
        if polar_coords
        else np.zeros((0, 3), dtype=np.float64)
    )
    protein_arr = (
        np.asarray(protein_heavy_coords, dtype=np.float64).reshape(-1, 3)
        if protein_heavy_coords
        else np.zeros((0, 3), dtype=np.float64)
    )
    polar_residue_arr = np.asarray(polar_residues, dtype=np.int64)
    cutoff_sq = float(hbond_distance_cutoff_angstrom) ** 2
    burial_sq = float(burial_shell_angstrom) ** 2

    residue_atom_lists = {
        int(residue.index): tuple(int(v) for v in residue.atom_indices)
        for residue in receptor.residues
    }
    candidates: list[dict[str, Any]] = []
    for residue in sorted(receptor.residues, key=lambda item: int(item.index)):
        res_name = str(residue.name).strip().upper()
        if res_name not in BINDING_WATER_RESIDUE_NAMES:
            continue
        for atom_index in residue_atom_lists[int(residue.index)]:
            atom = receptor.atoms[atom_index]
            if str(atom.element).upper() != "O":
                continue
            position = coords[atom_index]
            pocket_distance: float | None = None
            if center_array is not None:
                diff = position - center_array
                pocket_distance = float(math.sqrt(float(np.dot(diff, diff))))
            in_pocket = True
            if pocket_distance is not None and resolved_radius is not None:
                in_pocket = bool(
                    pocket_distance <= float(resolved_radius) + 1.0e-9
                )
            partner_indices: list[int] = []
            distinct_partner_residues: list[int] = []
            if polar_arr.shape[0] > 0:
                delta = polar_arr - position[None, :]
                distance_squared = np.sum(delta * delta, axis=1)
                hits = np.flatnonzero(distance_squared <= cutoff_sq)
                partner_indices = [int(polar_indices[int(k)]) for k in hits]
                distinct_partner_residues = sorted(
                    {int(polar_residue_arr[int(k)]) for k in hits}
                )
            burial_heavy_atom_count = 0
            if protein_arr.shape[0] > 0:
                delta_b = protein_arr - position[None, :]
                burial_heavy_atom_count = int(
                    np.count_nonzero(np.sum(delta_b * delta_b, axis=1) <= burial_sq)
                )
            qualifies = bool(
                in_pocket
                and len(distinct_partner_residues)
                >= int(min_distinct_protein_residues)
                and burial_heavy_atom_count >= int(min_protein_heavy_atoms)
            )
            entry = {
                "residue_index": int(residue.index),
                "residue_name": res_name,
                "atom_index": int(atom_index),
                "coordinates": [
                    float(position[0]),
                    float(position[1]),
                    float(position[2]),
                ],
                "pocket_distance_angstrom": pocket_distance,
                "in_pocket": bool(in_pocket),
                "receptor_hbond_partner_indices": partner_indices,
                "receptor_hbond_count": int(len(partner_indices)),
                "receptor_hbond_residue_indices": distinct_partner_residues,
                "receptor_hbond_residue_count": int(
                    len(distinct_partner_residues)
                ),
                "burial_heavy_atom_count": int(burial_heavy_atom_count),
                "qualifies": qualifies,
            }
            candidates.append(entry)
    candidates.sort(key=lambda item: item["atom_index"])
    qualifying = [entry for entry in candidates if entry["qualifies"]]
    qualifying.sort(
        key=lambda item: (
            (
                float("inf")
                if item["pocket_distance_angstrom"] is None
                else float(item["pocket_distance_angstrom"])
            ),
            -int(item["receptor_hbond_residue_count"]),
            -int(item["burial_heavy_atom_count"]),
            int(item["atom_index"]),
        )
    )
    selected = qualifying[: int(max_waters)]
    return {
        "schema_id": "betelgeuze.engine_v2_binding_water_identification/2.0.0",
        "pocket_center": (
            None
            if center_array is None
            else [float(value) for value in center_array.tolist()]
        ),
        "pocket_radius_angstrom": resolved_radius,
        "hbond_distance_cutoff_angstrom": float(
            hbond_distance_cutoff_angstrom
        ),
        "min_distinct_protein_residues": int(min_distinct_protein_residues),
        # Backward-compatible key for Wave B report runners/tools; v2 uses
        # distinct protein residues (not raw H-bond contact count).
        "min_receptor_hbonds": int(min_distinct_protein_residues),
        "burial_shell_angstrom": float(burial_shell_angstrom),
        "min_protein_heavy_atoms": int(min_protein_heavy_atoms),
        "max_waters": int(max_waters),
        "hard_max_waters": int(BINDING_WATER_HARD_MAX_WATERS),
        "water_residue_names": sorted(BINDING_WATER_RESIDUE_NAMES),
        "candidate_water_count": int(len(candidates)),
        "qualifying_water_count": int(len(qualifying)),
        "selected_water_count": int(len(selected)),
        "selected_atom_indices": [int(item["atom_index"]) for item in selected],
        "candidates": candidates,
        "selected": selected,
    }

def _ligand_is_metal_coordinating(
    ligand: AllAtomSystem,
    atom_index: int,
    *,
    element: str,
    is_acceptor: bool,
    attached_h: Sequence[int],
    adjacency: Sequence[Sequence[int]],
) -> bool:
    atom = ligand.atoms[atom_index]
    formal_charge = int(atom.formal_charge)
    elem = str(element).upper()
    if elem == "O":
        return bool(formal_charge <= 0)
    if elem == "S":
        if formal_charge > 0:
            return False
        heavy_neighbors = [
            nb
            for nb in adjacency[atom_index]
            if str(ligand.atoms[int(nb)].element).upper()
            not in _HYDROGEN_ELEMENTS
        ]
        # Exclude oxidized/hypervalent sulfur (sulfoxide/sulfone/sulfonamide,
        # >=3 heavy neighbors) even if double-bonded S=O triggered is_acceptor.
        if len(heavy_neighbors) >= 3:
            return False
        if formal_charge < 0 or is_acceptor:
            return True
        # Treat explicit neutral thiols (R-SH / H2S) as potential
        # metal-coordinating sulfur donors without changing their assigned
        # protonation state; excludes thioethers/disulfides (2 heavy, 0 H).
        return bool(len(heavy_neighbors) <= 1 and len(attached_h) >= 1)
    if elem == "N":
        if formal_charge > 0:
            return False
        heavy_neighbors = [
            nb
            for nb in adjacency[atom_index]
            if str(ligand.atoms[int(nb)].element).upper() not in _HYDROGEN_ELEMENTS
        ]
        if len(heavy_neighbors) + len(attached_h) >= 4:
            return False
        if is_acceptor:
            return True
        # Hydroxamate-like unprotonated/neutral N bonded to O.
        return any(
            str(ligand.atoms[int(nb)].element).upper() == "O"
            for nb in heavy_neighbors
        )
    return False


def derive_scorer_v2_typing(
    receptor: AllAtomSystem,
    ligand: AllAtomSystem,
    rotors: Sequence[P0TorsionRotor] = (),
    *,
    metal_coordination: bool = False,
    keep_binding_waters: bool = False,
    pocket_center: Sequence[float] | None = None,
    pocket_size: Sequence[float] | None = None,
    pocket_radius_angstrom: float | None = None,
    flex_residues: Sequence[str] | None = None,
    exclude_receptor_atom_indices: Sequence[int] | None = None,
) -> ScorerV2Typing:
    """Derive deterministic heavy-atom typing, radii, donor-H maps, and internal pairs."""
    if not isinstance(metal_coordination, bool):
        raise ValueError("metal_coordination must be a bool")
    if not isinstance(keep_binding_waters, bool):
        raise ValueError("keep_binding_waters must be a bool")
    exclude_receptor_atoms: set[int] = set()
    if exclude_receptor_atom_indices is not None:
        for raw_index in exclude_receptor_atom_indices:
            if (
                not isinstance(raw_index, (int, np.integer))
                or isinstance(raw_index, bool)
                or int(raw_index) < 0
                or int(raw_index) >= receptor.atom_count
            ):
                raise ValueError("exclude_receptor_atom_indices out of range")
            exclude_receptor_atoms.add(int(raw_index))
    flex_sidechain_heavy_atoms: set[int] = set()
    if flex_residues is not None:
        from betelgeuze_engine_v2.docking import flex_sidechains

        flex_summary = flex_sidechains.validate_flex_residues(
            receptor, flex_residues
        )
        for residue_entry in flex_summary["residues"]:
            flex_sidechain_heavy_atoms.update(
                int(index)
                for index in residue_entry["sidechain_heavy_atom_indices"]
            )
    lig_adj, lig_orders = _build_bond_adjacency(ligand)
    lig_heavy_indices: list[int] = []
    lig_heavy_radii: list[float] = []
    lig_heavy_vdw: list[float] = []
    lig_heavy_hyd: list[bool] = []
    lig_heavy_donor: list[bool] = []
    lig_heavy_acceptor: list[bool] = []
    lig_heavy_donor_hs: list[tuple[int, ...]] = []
    lig_heavy_metal_coordinating: list[bool] = []
    for i, atom in enumerate(ligand.atoms):
        elem = str(atom.element).upper()
        if elem in _HYDROGEN_ELEMENTS:
            continue
        r = scorer_v2_heavy_radius(elem)
        is_hyd, is_don, is_acc, _is_met, hs = _classify_atom(
            i, ligand, lig_adj, lig_orders, is_receptor=False
        )
        lig_heavy_indices.append(i)
        lig_heavy_radii.append(r)
        lig_heavy_vdw.append(float(SCORER_V2_VDW_RADII_ANGSTROM[elem]))
        lig_heavy_hyd.append(is_hyd)
        lig_heavy_donor.append(is_don)
        lig_heavy_acceptor.append(is_acc)
        lig_heavy_donor_hs.append(hs)
        lig_heavy_metal_coordinating.append(
            _ligand_is_metal_coordinating(
                ligand,
                i,
                element=elem,
                is_acceptor=bool(is_acc),
                attached_h=hs,
                adjacency=lig_adj,
            )
        )

    rec_all_coords_full = np.ascontiguousarray(
        receptor.coordinates_np[0], dtype=np.float64
    )
    if exclude_receptor_atoms:
        rec_all_keep = [
            index
            for index in range(receptor.atom_count)
            if index not in exclude_receptor_atoms
        ]
        rec_all_coords = np.ascontiguousarray(
            rec_all_coords_full[rec_all_keep], dtype=np.float64
        )
    else:
        rec_all_coords = rec_all_coords_full
    rec_adj = _infer_receptor_heavy_adjacency(receptor, rec_all_coords_full)
    _, rec_orders = _build_bond_adjacency(receptor)

    selected_water_atom_indices: set[int] = set()
    if keep_binding_waters:
        water_identification = identify_binding_waters(
            receptor,
            pocket_center=pocket_center,
            pocket_size=pocket_size,
            pocket_radius_angstrom=pocket_radius_angstrom,
        )
        selected_water_atom_indices = {
            int(index) for index in water_identification["selected_atom_indices"]
        }

    rec_heavy_indices: list[int] = []
    rec_heavy_radii: list[float] = []
    rec_heavy_vdw: list[float] = []
    rec_heavy_hyd: list[bool] = []
    rec_heavy_donor: list[bool] = []
    rec_heavy_acceptor: list[bool] = []
    rec_heavy_metal: list[bool] = []
    rec_heavy_binding_water: list[bool] = []
    rec_heavy_flexible_sidechain: list[bool] = []
    rec_heavy_donor_h_coords: list[tuple[tuple[float, float, float], ...]] = []

    for j, atom in enumerate(receptor.atoms):
        elem = str(atom.element).upper()
        if elem in _HYDROGEN_ELEMENTS:
            continue
        if j in exclude_receptor_atoms:
            continue
        res_name = (
            receptor.residues[atom.residue_index].name
            if 0 <= atom.residue_index < len(receptor.residues)
            else ""
        )
        res_name_upper = str(res_name).strip().upper()
        if res_name_upper in BINDING_WATER_RESIDUE_NAMES:
            if not keep_binding_waters or j not in selected_water_atom_indices:
                continue
            # Retained structural binding water: explicit bit4 flag handles
            # bridge/substitution physics; generic Hbond flags stay false to
            # avoid double counting while generic short-range terms remain.
            rec_heavy_indices.append(j)
            rec_heavy_radii.append(scorer_v2_heavy_radius(elem))
            rec_heavy_vdw.append(
                float(SCORER_V2_VDW_RADII_ANGSTROM[elem])
            )
            rec_heavy_hyd.append(False)
            rec_heavy_donor.append(False)
            rec_heavy_acceptor.append(False)
            rec_heavy_metal.append(False)
            rec_heavy_binding_water.append(True)
            rec_heavy_flexible_sidechain.append(False)
            rec_heavy_donor_h_coords.append(())
            continue
        r = scorer_v2_heavy_radius(elem)
        is_hyd, is_don, is_acc, is_met, hs = _classify_atom(
            j, receptor, rec_adj, rec_orders, is_receptor=True
        )
        rec_heavy_indices.append(j)
        rec_heavy_radii.append(r)
        rec_heavy_vdw.append(float(SCORER_V2_VDW_RADII_ANGSTROM[elem]))
        rec_heavy_hyd.append(is_hyd)
        rec_heavy_donor.append(is_don)
        rec_heavy_acceptor.append(is_acc)
        rec_heavy_metal.append(is_met)
        rec_heavy_binding_water.append(False)
        rec_heavy_flexible_sidechain.append(j in flex_sidechain_heavy_atoms)
        h_pts = tuple(
            (float(rec_all_coords_full[h, 0]), float(rec_all_coords_full[h, 1]), float(rec_all_coords_full[h, 2]))
            for h in hs
        )
        rec_heavy_donor_h_coords.append(h_pts)

    rec_heavy_coords = np.ascontiguousarray(
        rec_all_coords_full[rec_heavy_indices], dtype=np.float64
    )
    lig_charges = tuple(float(a.partial_charge_e or 0.0) for a in ligand.atoms)
    if exclude_receptor_atoms:
        rec_all_charges = tuple(
            float(atom.partial_charge_e or 0.0)
            for atom in receptor.atoms
            if int(atom.index) not in exclude_receptor_atoms
        )
    else:
        rec_all_charges = tuple(
            float(atom.partial_charge_e or 0.0) for atom in receptor.atoms
        )
    lig_heavy_neighbor_indices: list[tuple[int, ...]] = []
    for li in lig_heavy_indices:
        lig_heavy_neighbor_indices.append(
            tuple(
                sorted(
                    {
                        int(nb)
                        for nb in lig_adj[li]
                        if str(ligand.atoms[int(nb)].element).upper()
                        not in _HYDROGEN_ELEMENTS
                    }
                )
            )
        )
    internal_pairs, internal_rep_only_pairs = _build_internal_pairs(
        ligand, lig_heavy_indices, rotors
    )

    return ScorerV2Typing(
        n_lig_total=ligand.atom_count,
        lig_heavy_indices=tuple(lig_heavy_indices),
        lig_heavy_radii=tuple(lig_heavy_radii),
        lig_heavy_vdw=tuple(lig_heavy_vdw),
        lig_heavy_hyd=tuple(lig_heavy_hyd),
        lig_heavy_donor=tuple(lig_heavy_donor),
        lig_heavy_acceptor=tuple(lig_heavy_acceptor),
        lig_heavy_donor_hs=tuple(lig_heavy_donor_hs),
        rec_heavy_indices=tuple(rec_heavy_indices),
        rec_heavy_coords=rec_heavy_coords,
        rec_heavy_radii=tuple(rec_heavy_radii),
        rec_heavy_vdw=tuple(rec_heavy_vdw),
        rec_heavy_hyd=tuple(rec_heavy_hyd),
        rec_heavy_donor=tuple(rec_heavy_donor),
        rec_heavy_acceptor=tuple(rec_heavy_acceptor),
        rec_heavy_metal=tuple(rec_heavy_metal),
        rec_heavy_donor_h_coords=tuple(rec_heavy_donor_h_coords),
        lig_charges=lig_charges,
        rec_all_coords=rec_all_coords,
        rec_all_charges=rec_all_charges,
        internal_pairs=internal_pairs,
        internal_rep_only_pairs=internal_rep_only_pairs,
        lig_heavy_metal_coordinating=tuple(lig_heavy_metal_coordinating),
        rec_heavy_binding_water=tuple(rec_heavy_binding_water),
        rec_heavy_flexible_sidechain=tuple(rec_heavy_flexible_sidechain),
        lig_heavy_neighbor_indices=tuple(lig_heavy_neighbor_indices),
    )


def _py_switch(r: float, r_on: float, r_cut: float) -> tuple[float, float]:
    if r <= r_on:
        return 1.0, 0.0
    if r >= r_cut:
        return 0.0, 0.0
    inv = 1.0 / (r_cut - r_on)
    t = (r - r_on) * inv
    return 1.0 - t * t * (3.0 - 2.0 * t), -6.0 * t * (1.0 - t) * inv


def _py_smoothstep_down(d: float, lo: float, hi: float) -> tuple[float, float]:
    if d <= lo:
        return 1.0, 0.0
    if d >= hi:
        return 0.0, 0.0
    inv = 1.0 / (hi - lo)
    u = (d - lo) * inv
    return 1.0 - u * u * (3.0 - 2.0 * u), -6.0 * u * (1.0 - u) * inv


def _py_smoothstep_up(x: float, lo: float, hi: float) -> tuple[float, float]:
    if x <= lo:
        return 0.0, 0.0
    if x >= hi:
        return 1.0, 0.0
    inv = 1.0 / (hi - lo)
    u = (x - lo) * inv
    return u * u * (3.0 - 2.0 * u), 6.0 * u * (1.0 - u) * inv


def _py_smooth_cutoff(r: float, on: float, off: float) -> tuple[float, float]:
    if r <= on:
        return 1.0, 0.0
    if r >= off:
        return 0.0, 0.0
    inv = 1.0 / (off - on)
    u = (r - on) * inv
    return 1.0 - u * u * (3.0 - 2.0 * u), -6.0 * u * (1.0 - u) * inv


def metal_coordination_pair_energy_and_deriv(r: float) -> tuple[float, float]:
    """Legacy Wave-10A radial chelation well (retained for backward compatibility).

    Exact scoring now uses the Wave-10B capped/directional v2 path
    (``metal_v2_window_and_wall`` / ``_metal_v2_pair`` /
    ``_accumulate_metal_coordination_v2_python``); the Rust radial grid scalar
    v2 is mirrored by ``metal_coordination_v2_pair_energy_and_deriv``.
    """

    if r >= METAL_COORDINATION_CUTOFF_OFF_ANGSTROM:
        return 0.0, 0.0
    z = (r - METAL_COORDINATION_R0_ANGSTROM) / METAL_COORDINATION_SIGMA_ANGSTROM
    gaussian = math.exp(-0.5 * z * z)
    attraction = -METAL_COORDINATION_WELL_DEPTH_KCAL * gaussian
    d_attraction = (
        METAL_COORDINATION_WELL_DEPTH_KCAL
        * gaussian
        * z
        / METAL_COORDINATION_SIGMA_ANGSTROM
    )
    repulsion = 0.0
    d_repulsion = 0.0
    if r < METAL_COORDINATION_REP_START_ANGSTROM:
        span = (
            METAL_COORDINATION_REP_START_ANGSTROM
            - METAL_COORDINATION_REP_FLOOR_ANGSTROM
        )
        t = (
            METAL_COORDINATION_REP_START_ANGSTROM - r
        ) / span
        if t > 1.0:
            t = 1.0
        elif t < 0.0:
            t = 0.0
        val = t * t * (3.0 - 2.0 * t)
        dval = 6.0 * t * (1.0 - t)
        repulsion = METAL_COORDINATION_REP_DEPTH_KCAL * val
        d_repulsion = (
            METAL_COORDINATION_REP_DEPTH_KCAL * dval * (-1.0 / span)
        )
    energy_raw = attraction + repulsion
    derivative_raw = d_attraction + d_repulsion
    cutoff, d_cutoff = _py_smooth_cutoff(
        r,
        METAL_COORDINATION_CUTOFF_ON_ANGSTROM,
        METAL_COORDINATION_CUTOFF_OFF_ANGSTROM,
    )
    return (
        cutoff * energy_raw,
        d_cutoff * energy_raw + cutoff * derivative_raw,
    )



def metal_v2_window_and_wall(r: float) -> tuple[float, float, float, float]:
    """Exact mirror of Rust ``metal_v2_window_and_wall``.

    Returns ``(window, d_window/dr, inner_wall, d_wall/dr)`` with
    C1-continuous window 0 at <=1.75 A, flat 1 in [1.95, 2.45] A, decay to 0
    at 2.80 A and inner wall ramp below 1.75 A (constant 12 kcal/mol below
    1.20 A).
    """
    if r <= METAL_COORDINATION_V2_INNER_ANGSTROM:
        up, dup = 0.0, 0.0
    elif r >= METAL_COORDINATION_V2_OPT_LO_ANGSTROM:
        up, dup = 1.0, 0.0
    else:
        up, dup = _py_smoothstep_up(
            r,
            METAL_COORDINATION_V2_INNER_ANGSTROM,
            METAL_COORDINATION_V2_OPT_LO_ANGSTROM,
        )
    if r <= METAL_COORDINATION_V2_OPT_HI_ANGSTROM:
        down, ddown = 1.0, 0.0
    elif r >= METAL_COORDINATION_V2_CUTOFF_ANGSTROM:
        down, ddown = 0.0, 0.0
    else:
        down, ddown = _py_smoothstep_down(
            r,
            METAL_COORDINATION_V2_OPT_HI_ANGSTROM,
            METAL_COORDINATION_V2_CUTOFF_ANGSTROM,
        )
    window = up * down
    dwindow = dup * down + up * ddown
    if r >= METAL_COORDINATION_V2_INNER_ANGSTROM:
        wall, dwall_dr = 0.0, 0.0
    else:
        x = METAL_COORDINATION_V2_INNER_ANGSTROM - r
        span = (
            METAL_COORDINATION_V2_INNER_ANGSTROM
            - METAL_COORDINATION_V2_WALL_FLOOR_ANGSTROM
        )
        if x >= span:
            val, dval = 1.0, 0.0
        elif x <= 0.0:
            val, dval = 0.0, 0.0
        else:
            val, dval = _py_smoothstep_up(x, 0.0, span)
        wall = METAL_COORDINATION_V2_WALL_DEPTH_KCAL * val
        dwall_dr = -METAL_COORDINATION_V2_WALL_DEPTH_KCAL * dval
    return window, dwindow, wall, dwall_dr


def metal_coordination_v2_pair_energy_and_deriv(r: float) -> tuple[float, float]:
    """Rust-parity radial v2 scalar (affinity-grid path; no caps/directional)."""
    if r >= METAL_COORDINATION_V2_CUTOFF_ANGSTROM:
        return 0.0, 0.0
    window, dwindow, wall, dwall_dr = metal_v2_window_and_wall(r)
    energy = -METAL_COORDINATION_V2_DEPTH_KCAL * window + wall
    deriv = -METAL_COORDINATION_V2_DEPTH_KCAL * dwindow + dwall_dr
    return energy, deriv


def _metal_v2_pair(
    lig_coords: np.ndarray,
    donor_idx: int,
    metal_pos: np.ndarray,
    neighbors: Sequence[int],
    need_grad: bool,
) -> tuple[float, float, list[tuple[int, np.ndarray]], list[tuple[int, np.ndarray]]]:
    """Exact mirror of Rust ``metal_v2_pair`` for one donor-metal contact."""
    dpos = lig_coords[donor_idx]
    rx = float(dpos[0] - metal_pos[0])
    ry = float(dpos[1] - metal_pos[1])
    rz = float(dpos[2] - metal_pos[2])
    r2 = rx * rx + ry * ry + rz * rz
    r = math.sqrt(r2)
    if r >= METAL_COORDINATION_V2_CUTOFF_ANGSTROM:
        return 0.0, 0.0, [], []
    window, dwindow, wall, dwall_dr = metal_v2_window_and_wall(r)
    inv_r = 1.0 / r if r > _R_SAFE_EPS else 0.0
    dvec_unit = [rx * inv_r, ry * inv_r, rz * inv_r]
    # u = metal - donor; v_j = neighbor - donor; cos = unit(u) dot unit(v_j)
    u = [-rx, -ry, -rz]
    factors: list[float] = []
    cos_data: list[tuple[int, float, float, list[float], list[float]]] = []
    if len(neighbors) == 0:
        factors.append(1.0)
    else:
        for nb in neighbors:
            nb_int = int(nb)
            if nb_int == donor_idx or nb_int >= len(lig_coords):
                continue
            npos = lig_coords[nb_int]
            vx = float(npos[0] - dpos[0])
            vy = float(npos[1] - dpos[1])
            vz = float(npos[2] - dpos[2])
            rv = math.sqrt(vx * vx + vy * vy + vz * vz)
            if rv <= _R_SAFE_EPS or r <= _R_SAFE_EPS:
                continue
            du = [u[0] * inv_r, u[1] * inv_r, u[2] * inv_r]
            dv = [vx / rv, vy / rv, vz / rv]
            cos_raw = du[0] * dv[0] + du[1] * dv[1] + du[2] * dv[2]
            cos_t = max(-1.0, min(1.0, cos_raw))
            s_pen, ds_pen_dc = _py_smoothstep_up(
                cos_t,
                METAL_COORDINATION_V2_DIR_COS_START,
                METAL_COORDINATION_V2_DIR_COS_END,
            )
            f_j = max(0.0, 1.0 - s_pen)
            factors.append(f_j)
            if need_grad:
                dcos_du = [
                    (dv[0] - cos_t * du[0]) * inv_r,
                    (dv[1] - cos_t * du[1]) * inv_r,
                    (dv[2] - cos_t * du[2]) * inv_r,
                ]
                dcos_dv = [
                    (du[0] - cos_t * dv[0]) / rv,
                    (du[1] - cos_t * dv[1]) / rv,
                    (du[2] - cos_t * dv[2]) / rv,
                ]
                cos_data.append((nb_int, cos_t, ds_pen_dc, dcos_du, dcos_dv))
        if len(factors) == 0:
            factors.append(1.0)
    f_dir = 1.0
    for value in factors:
        f_dir *= value
    attr = -METAL_COORDINATION_V2_DEPTH_KCAL * window * f_dir
    rep = wall
    attr_grad: list[tuple[int, np.ndarray]] = []
    rep_grad: list[tuple[int, np.ndarray]] = []
    if need_grad and r > _R_SAFE_EPS:
        dattr_dr = -METAL_COORDINATION_V2_DEPTH_KCAL * dwindow * f_dir
        attr_grad.append(
            (
                donor_idx,
                np.asarray(
                    [
                        dattr_dr * dvec_unit[0],
                        dattr_dr * dvec_unit[1],
                        dattr_dr * dvec_unit[2],
                    ],
                    dtype=np.float64,
                ),
            )
        )
        if len(cos_data) > 0:
            for j in range(len(cos_data)):
                nb_int, _cos_t, ds_pen_dc, dcos_du, dcos_dv = cos_data[j]
                if ds_pen_dc == 0.0:
                    continue
                prod_others = 1.0
                for k in range(len(factors)):
                    if k != j:
                        prod_others *= factors[k]
                d_attr_dc = (
                    -METAL_COORDINATION_V2_DEPTH_KCAL
                    * window
                    * (-ds_pen_dc * prod_others)
                )
                gd = np.asarray(
                    [
                        d_attr_dc * (-(dcos_du[0] + dcos_dv[0])),
                        d_attr_dc * (-(dcos_du[1] + dcos_dv[1])),
                        d_attr_dc * (-(dcos_du[2] + dcos_dv[2])),
                    ],
                    dtype=np.float64,
                )
                gn = np.asarray(
                    [
                        d_attr_dc * dcos_dv[0],
                        d_attr_dc * dcos_dv[1],
                        d_attr_dc * dcos_dv[2],
                    ],
                    dtype=np.float64,
                )
                attr_grad.append((donor_idx, gd))
                attr_grad.append((nb_int, gn))
        rep_grad.append(
            (
                donor_idx,
                np.asarray(
                    [
                        dwall_dr * dvec_unit[0],
                        dwall_dr * dvec_unit[1],
                        dwall_dr * dvec_unit[2],
                    ],
                    dtype=np.float64,
                ),
            )
        )
    return attr, rep, attr_grad, rep_grad


def _accumulate_metal_coordination_v2_python(
    typing: ScorerV2Typing,
    lig_coords: np.ndarray,
    grad: np.ndarray,
    bd: dict[str, Any],
) -> None:
    """Exact mirror of Rust ``eval_metal_coordination_v2`` (value + gradient)."""
    metal_rjs = [
        rj
        for rj in range(len(typing.rec_heavy_indices))
        if bool(typing.rec_heavy_metal[rj])
    ]
    if len(metal_rjs) == 0:
        return
    n_lh = len(typing.lig_heavy_indices)
    if len(typing.lig_heavy_metal_coordinating) < n_lh:
        return
    donor_his = [
        hi
        for hi in range(n_lh)
        if bool(typing.lig_heavy_metal_coordinating[hi])
    ]
    if len(donor_his) == 0:
        return
    stored_neighbors: Sequence[Sequence[int]] | None = None
    if len(typing.lig_heavy_neighbor_indices) == n_lh:
        stored_neighbors = typing.lig_heavy_neighbor_indices
    neighbor_cutoff_sq = (
        METAL_COORDINATION_V2_RUNTIME_NEIGHBOR_CUTOFF_ANGSTROM
        * METAL_COORDINATION_V2_RUNTIME_NEIGHBOR_CUTOFF_ANGSTROM
    )
    neighbors_by_hi: list[list[int]] = []
    for hi in donor_his:
        if stored_neighbors is not None:
            neighbors_by_hi.append(
                [int(x) for x in stored_neighbors[hi]]
                if hi < len(stored_neighbors)
                else []
            )
        else:
            li = typing.lig_heavy_indices[hi]
            lp = lig_coords[li]
            found: list[int] = []
            for hk in range(n_lh):
                if hk == hi:
                    continue
                lk = typing.lig_heavy_indices[hk]
                q = lig_coords[lk]
                dx = float(q[0] - lp[0])
                dy = float(q[1] - lp[1])
                dz = float(q[2] - lp[2])
                if dx * dx + dy * dy + dz * dz <= neighbor_cutoff_sq:
                    found.append(int(lk))
            neighbors_by_hi.append(found)
    n_metals = len(metal_rjs)
    attr_per_metal = [0.0] * n_metals
    rep_per_metal = [0.0] * n_metals
    for mi, mj in enumerate(metal_rjs):
        mp = typing.rec_heavy_coords[mj]
        for di, hi in enumerate(donor_his):
            li = typing.lig_heavy_indices[hi]
            attr, rep, _ag, _rg = _metal_v2_pair(
                lig_coords, int(li), mp, neighbors_by_hi[di], False
            )
            attr_per_metal[mi] += attr
            rep_per_metal[mi] += rep
    cap_m = METAL_COORDINATION_V2_CAP_PER_METAL_KCAL
    metal_scales = [1.0] * n_metals
    total_attr_raw = 0.0
    for mi in range(n_metals):
        a = attr_per_metal[mi]
        z = -a / cap_m
        th = math.tanh(z)
        total_attr_raw += -cap_m * th
        metal_scales[mi] = max(0.0, 1.0 - th * th)
    cap_t = METAL_COORDINATION_V2_CAP_TOTAL_KCAL
    zt = -total_attr_raw / cap_t
    tht = math.tanh(zt)
    total_sat = -cap_t * tht
    total_scale = max(0.0, 1.0 - tht * tht)
    rep_total = sum(rep_per_metal)
    bd["metal_coordination"] += total_sat + rep_total
    for mi, mj in enumerate(metal_rjs):
        mp = typing.rec_heavy_coords[mj]
        pair_scale = total_scale * metal_scales[mi]
        for di, hi in enumerate(donor_his):
            li = int(typing.lig_heavy_indices[hi])
            _attr, _rep, attr_grad, rep_grad = _metal_v2_pair(
                lig_coords, li, mp, neighbors_by_hi[di], True
            )
            for idx, vec in attr_grad:
                grad[idx] += vec * pair_scale
            for idx, vec in rep_grad:
                grad[idx] += vec

def water_bridge_contact_weight_and_deriv(r: float) -> tuple[float, float]:
    """Smooth per-contact bridge weight (0 outside 3.2 A, peak at 2.85 A)."""

    if r >= WATER_BRIDGE_CUTOFF_OFF_ANGSTROM:
        return 0.0, 0.0
    z = (r - WATER_BRIDGE_R0_ANGSTROM) / WATER_BRIDGE_SIGMA_ANGSTROM
    gaussian = math.exp(-0.5 * z * z)
    d_gaussian = -gaussian * z / WATER_BRIDGE_SIGMA_ANGSTROM
    cutoff, d_cutoff = _py_smoothstep_down(
        r,
        WATER_BRIDGE_CUTOFF_ON_ANGSTROM,
        WATER_BRIDGE_CUTOFF_OFF_ANGSTROM,
    )
    return (
        gaussian * cutoff,
        d_gaussian * cutoff + gaussian * d_cutoff,
    )


def water_bridge_saturation_energy_and_deriv(
    total_strength: float,
) -> tuple[float, float]:
    """Saturating per-water bridge energy: ``-CAP * tanh(strength / CAP)``."""

    cap = float(WATER_BRIDGE_CAP_KCAL)
    if cap <= 0.0:
        return 0.0, 0.0
    x = float(total_strength) / cap
    t = math.tanh(x)
    # d/dx tanh(x) = 1 - tanh(x)^2
    sech_sq = 1.0 - t * t
    return -cap * t, -sech_sq


def water_displacement_contact_weight_and_deriv(
    r: float, vdw_sum: float
) -> tuple[float, float]:
    """Smooth overlap displacement contact weight for one ligand-water pair."""

    r_hi = WATER_DISPLACE_HI_FRACTION * float(vdw_sum)
    if r >= r_hi:
        return 0.0, 0.0
    r_floor = WATER_DISPLACE_FLOOR_FRACTION * float(vdw_sum)
    span = r_hi - r_floor
    if span <= 1.0e-12:
        return 0.0, 0.0
    t = (r_hi - r) / span
    if t > 1.0:
        t = 1.0
    elif t < 0.0:
        t = 0.0
    val = t * t * (3.0 - 2.0 * t)
    dval = 6.0 * t * (1.0 - t)
    deriv = dval * (-1.0 / span) if 0.0 < t < 1.0 else 0.0
    return val, deriv


def water_displacement_saturation_energy_and_deriv(
    total_overlap: float,
) -> tuple[float, float]:
    """Saturating per-water displacement energy: ``CAP * tanh(overlap)``."""

    cap = float(WATER_DISPLACE_CAP_KCAL)
    if cap <= 0.0:
        return 0.0, 0.0
    raw = float(total_overlap)
    t = math.tanh(raw)
    sech_sq = 1.0 - t * t
    return cap * t, cap * sech_sq


def evaluate_water_site_potential_python(
    water_coord: np.ndarray,
    water_vdw: float,
    ligand_coords: np.ndarray,
    ligand_heavy_indices: Sequence[int],
    ligand_vdw: Sequence[float],
    ligand_hbond_capable: Sequence[bool],
) -> tuple[float, float, np.ndarray]:
    """Exact Python reference per-water bounded bridge + displacement energy.

    Returns ``(bridge_energy, displacement_energy, ligand_gradient_full)`` where
    ``bridge_energy`` is bounded in ``[-0.5, 0]`` kcal/mol and
    ``displacement_energy`` is bounded in ``[0, 3.0]`` kcal/mol per water.
    """

    pts = np.asarray(ligand_coords, dtype=np.float64)
    gradient = np.zeros_like(pts, dtype=np.float64)
    heavy_indices = [int(index) for index in ligand_heavy_indices]
    if not heavy_indices:
        return 0.0, 0.0, gradient
    water = np.asarray(water_coord, dtype=np.float64)
    delta = pts[heavy_indices] - water[None, :]
    distances = np.sqrt(np.sum(delta * delta, axis=1))
    units = np.zeros_like(delta)
    nonzero = distances > _R_SAFE_EPS
    units[nonzero] = delta[nonzero] / distances[nonzero, None]

    bridge_strength = 0.0
    bridge_contact_weights = np.zeros(len(heavy_indices), dtype=np.float64)
    bridge_contact_derivs = np.zeros(len(heavy_indices), dtype=np.float64)
    for local, hi in enumerate(heavy_indices):
        if not bool(ligand_hbond_capable[local]):
            continue
        weight, d_weight = water_bridge_contact_weight_and_deriv(
            float(distances[local])
        )
        bridge_contact_weights[local] = weight
        bridge_contact_derivs[local] = d_weight
        bridge_strength += (
            float(WATER_BRIDGE_CONTACT_DEPTH_KCAL) * weight
        )
    bridge_energy, d_bridge_d_strength = (
        water_bridge_saturation_energy_and_deriv(bridge_strength)
    )
    if d_bridge_d_strength != 0.0:
        for local, hi in enumerate(heavy_indices):
            d_weight = float(bridge_contact_derivs[local])
            if d_weight == 0.0:
                continue
            factor = (
                d_bridge_d_strength
                * float(WATER_BRIDGE_CONTACT_DEPTH_KCAL)
                * d_weight
            )
            gradient[hi] += factor * units[local]

    overlap_total = 0.0
    overlap_weights = np.zeros(len(heavy_indices), dtype=np.float64)
    overlap_derivs = np.zeros(len(heavy_indices), dtype=np.float64)
    for local in range(len(heavy_indices)):
        vdw_sum = float(ligand_vdw[local]) + float(water_vdw)
        weight, d_weight = water_displacement_contact_weight_and_deriv(
            float(distances[local]), vdw_sum
        )
        overlap_weights[local] = weight
        overlap_derivs[local] = d_weight
        overlap_total += weight
    displacement_energy, d_disp_d_overlap = (
        water_displacement_saturation_energy_and_deriv(overlap_total)
    )
    if d_disp_d_overlap != 0.0:
        for local, hi in enumerate(heavy_indices):
            d_weight = float(overlap_derivs[local])
            if d_weight == 0.0:
                continue
            factor = d_disp_d_overlap * d_weight
            gradient[hi] += factor * units[local]
    return (
        float(bridge_energy),
        float(displacement_energy),
        gradient,
    )

def python_reference_score_and_grad(
    typing: ScorerV2Typing,
    lig_coords: np.ndarray,
    box_center: Sequence[float],
    box_half: Sequence[float],
    config: ScorerV2Config,
    *,
    soft_core: bool = False,
) -> tuple[dict[str, Any], np.ndarray]:
    """Exact all-pairs Python reference implementation for < 1e-12 Rust parity verification."""
    pts = np.asarray(lig_coords, dtype=np.float64)
    grad = np.zeros_like(pts, dtype=np.float64)
    bd = {
        "gauss1": 0.0,
        "gauss2": 0.0,
        "repulsion": 0.0,
        "hydrophobic": 0.0,
        "hbond": 0.0,
        "elec": 0.0,
        "internal": 0.0,
        "box_wall": 0.0,
        "hbond_count": 0,
        "hydrophobic_count": 0,
        "clash_count": 0,
    }
    feature_terms_enabled = bool(
        config.metal_coordination or config.keep_binding_waters
    )
    if feature_terms_enabled:
        bd["metal_coordination"] = 0.0
        bd["water_bridge"] = 0.0
        bd["water_displacement"] = 0.0
    dir_hb = config.hbond_mode == "directional"
    r_cut = config.r_cut
    r_on = config.r_on

    def _base(d: float, is_hyd: bool, is_hb_nd: bool):
        g1 = math.exp(-4.0 * d * d)
        dg1 = -8.0 * d * g1
        z2 = (d - 3.0) * 0.5
        g2 = math.exp(-z2 * z2)
        dg2 = -z2 * g2
        if d < 0.0:
            if soft_core:
                denom = 1.0 - d
                rep = config.soft_rep_scale * (d * d) / denom
                drep = config.soft_rep_scale * (2.0 * d - d * d) / (denom * denom)
            else:
                rep = d * d
                drep = 2.0 * d
        else:
            rep = 0.0
            drep = 0.0
        hyd, dhyd = _py_smoothstep_down(d, 0.5, 1.5) if is_hyd else (0.0, 0.0)
        hb, dhb = _py_smoothstep_down(d, -0.7, 0.0) if is_hb_nd else (0.0, 0.0)
        eg1 = config.w_g1 * g1
        eg2 = config.w_g2 * g2
        erep = config.w_rep * rep
        ehyd = config.w_hyd * hyd
        ehb = config.w_hb * hb
        f_tot = eg1 + eg2 + erep + ehyd + ehb
        df = config.w_g1 * dg1 + config.w_g2 * dg2 + config.w_rep * drep + config.w_hyd * dhyd + config.w_hb * dhb
        return f_tot, df, eg1, eg2, erep, ehyd, ehb

    n_lh = len(typing.lig_heavy_indices)
    n_rh = len(typing.rec_heavy_indices)
    for hi in range(n_lh):
        li = typing.lig_heavy_indices[hi]
        lp = pts[li]
        lr = typing.lig_heavy_radii[hi]
        for rj in range(n_rh):
            rp = typing.rec_heavy_coords[rj]
            u = lp - rp
            r2 = float(np.dot(u, u))
            if r2 >= r_cut * r_cut:
                continue
            r = math.sqrt(r2)
            inv_r = 1.0 / r if r > _R_SAFE_EPS else 0.0
            d = r - (lr + typing.rec_heavy_radii[rj])
            s, ds = _py_switch(r, r_on, r_cut)
            is_hyd = typing.lig_heavy_hyd[hi] and typing.rec_heavy_hyd[rj]
            rec_metal = bool(typing.rec_heavy_metal[rj])
            rec_water = bool(
                config.keep_binding_waters
                and rj < len(typing.rec_heavy_binding_water)
                and typing.rec_heavy_binding_water[rj]
            )
            is_metal_hb = (
                typing.lig_heavy_acceptor[hi]
                and rec_metal
                and not config.metal_coordination
            )
            is_l_don_r_acc = (
                typing.lig_heavy_donor[hi]
                and typing.rec_heavy_acceptor[rj]
                and not rec_water
            )
            is_r_don_l_acc = (
                typing.lig_heavy_acceptor[hi]
                and typing.rec_heavy_donor[rj]
                and not rec_metal
                and not rec_water
            )
            is_hb_nd = is_metal_hb if dir_hb else (is_metal_hb or is_l_don_r_acc or is_r_don_l_acc)
            f_tot, df, eg1, eg2, erep, ehyd, ehb_nd = _base(d, is_hyd, is_hb_nd)
            w_core_eff = 0.25 * config.w_core if soft_core else config.w_core
            if w_core_eff > 0.0 and not rec_metal and not rec_water:
                r_core = config.core_vdw_ratio * (typing.lig_heavy_vdw[hi] + typing.rec_heavy_vdw[rj])
                if r < r_core:
                    pen = r_core - r
                    e_core = w_core_eff * pen * pen
                    erep += e_core
                    f_tot += e_core
                    df += -2.0 * w_core_eff * pen
            bd["gauss1"] += s * eg1
            bd["gauss2"] += s * eg2
            bd["repulsion"] += s * erep
            bd["hydrophobic"] += s * ehyd
            bd["hbond"] += s * ehb_nd
            if is_hyd and d < 1.5:
                bd["hydrophobic_count"] += 1
            if is_hb_nd and d < 0.0:
                bd["hbond_count"] += 1
            if d < -0.6 and not rec_metal and not rec_water:
                bd["clash_count"] += 1
            if inv_r > 0.0:
                deriv_total = ds * f_tot + s * df
                grad[li] += ((deriv_total) * inv_r) * u

            if dir_hb and not is_metal_hb and (is_l_don_r_acc or is_r_don_l_acc) and d < 0.0:
                br, dbr = _py_smoothstep_down(d, -0.7, 0.0)
                if br > 0.0:
                    if is_l_don_r_acc:
                        for h_idx in typing.lig_heavy_donor_hs[hi]:
                            hp = pts[h_idx]
                            d1 = lp - hp
                            d2 = rp - hp
                            l1 = float(np.linalg.norm(d1))
                            l2 = float(np.linalg.norm(d2))
                            if l1 <= _R_SAFE_EPS or l2 <= _R_SAFE_EPS:
                                continue
                            v1 = d1 / l1
                            v2 = d2 / l2
                            cos_th = max(-1.0, min(1.0, float(np.dot(v1, v2))))
                            ang, dang_dn = _py_smoothstep_up(-cos_th, 0.5, 1.0)
                            if ang <= 0.0 and dang_dn == 0.0:
                                continue
                            bd["hbond"] += s * config.w_hb * br * ang
                            if ang > 0.0:
                                bd["hbond_count"] += 1
                            if inv_r > 0.0:
                                grad[li] += ((ds * br + s * dbr) * config.w_hb * ang * inv_r) * u
                            if dang_dn != 0.0:
                                alpha = s * config.w_hb * br * (-dang_dn)
                                g_d = (v2 - cos_th * v1) / l1
                                g_a = (v1 - cos_th * v2) / l2
                                grad[li] += alpha * g_d
                                grad[h_idx] -= alpha * (g_d + g_a)
                    if is_r_don_l_acc:
                        for hp_t in typing.rec_heavy_donor_h_coords[rj]:
                            hp = np.asarray(hp_t, dtype=np.float64)
                            d1 = rp - hp
                            d2 = lp - hp
                            l1 = float(np.linalg.norm(d1))
                            l2 = float(np.linalg.norm(d2))
                            if l1 <= _R_SAFE_EPS or l2 <= _R_SAFE_EPS:
                                continue
                            v1 = d1 / l1
                            v2 = d2 / l2
                            cos_th = max(-1.0, min(1.0, float(np.dot(v1, v2))))
                            ang, dang_dn = _py_smoothstep_up(-cos_th, 0.5, 1.0)
                            if ang <= 0.0 and dang_dn == 0.0:
                                continue
                            bd["hbond"] += s * config.w_hb * br * ang
                            if ang > 0.0:
                                bd["hbond_count"] += 1
                            if inv_r > 0.0:
                                grad[li] += ((ds * br + s * dbr) * config.w_hb * ang * inv_r) * u
                            if dang_dn != 0.0:
                                alpha = s * config.w_hb * br * (-dang_dn)
                                g_a = (v1 - cos_th * v2) / l2
                                grad[li] += alpha * g_a

    if config.keep_binding_waters:
        water_indices = [
            rj
            for rj in range(n_rh)
            if rj < len(typing.rec_heavy_binding_water)
            and typing.rec_heavy_binding_water[rj]
        ]
        if water_indices:
            ligand_hbond_capable = [
                bool(
                    typing.lig_heavy_donor[hi]
                    or typing.lig_heavy_acceptor[hi]
                )
                for hi in range(n_lh)
            ]
            for rj in water_indices:
                e_bridge, e_displace, site_grad = (
                    evaluate_water_site_potential_python(
                        np.asarray(typing.rec_heavy_coords[rj], dtype=np.float64),
                        float(typing.rec_heavy_vdw[rj]),
                        pts,
                        typing.lig_heavy_indices,
                        typing.lig_heavy_vdw,
                        ligand_hbond_capable,
                    )
                )
                bd["water_bridge"] += e_bridge
                bd["water_displacement"] += e_displace
                grad += site_grad

    if config.w_elec != 0.0:
        for li in range(typing.n_lig_total):
            ql = typing.lig_charges[li]
            if ql == 0.0:
                continue
            lp = pts[li]
            for rj in range(len(typing.rec_all_charges)):
                qr = typing.rec_all_charges[rj]
                if qr == 0.0:
                    continue
                u = lp - typing.rec_all_coords[rj]
                r2 = float(np.dot(u, u))
                if r2 >= r_cut * r_cut:
                    continue
                r = math.sqrt(r2)
                s, ds = _py_switch(r, r_on, r_cut)
                qprod = config.w_elec * _COULOMB_CONST_DIV_4 * ql * qr
                denom = r2 + 1.0
                e_val = qprod / denom
                bd["elec"] += s * e_val
                if r > _R_SAFE_EPS:
                    de_dr = -2.0 * r * qprod / (denom * denom)
                    grad[li] += ((ds * e_val + s * de_dr) / r) * u

    for hi, hk in typing.internal_pairs:
        li = typing.lig_heavy_indices[hi]
        lk = typing.lig_heavy_indices[hk]
        u = pts[li] - pts[lk]
        r2 = float(np.dot(u, u))
        if r2 >= r_cut * r_cut:
            continue
        r = math.sqrt(r2)
        inv_r = 1.0 / r if r > _R_SAFE_EPS else 0.0
        d = r - (typing.lig_heavy_radii[hi] + typing.lig_heavy_radii[hk])
        s, ds = _py_switch(r, r_on, r_cut)
        is_hyd = typing.lig_heavy_hyd[hi] and typing.lig_heavy_hyd[hk]
        is_hb = (
            (typing.lig_heavy_donor[hi] and typing.lig_heavy_acceptor[hk])
            or (typing.lig_heavy_acceptor[hi] and typing.lig_heavy_donor[hk])
        )
        f_tot, df, _, _, _, _, _ = _base(d, is_hyd, is_hb)
        w_core_eff = 0.25 * config.w_core if soft_core else config.w_core
        if w_core_eff > 0.0:
            r_core = config.core_vdw_ratio * (typing.lig_heavy_vdw[hi] + typing.lig_heavy_vdw[hk])
            if r < r_core:
                pen = r_core - r
                e_core = w_core_eff * pen * pen
                f_tot += e_core
                df += -2.0 * w_core_eff * pen
        bd["internal"] += s * f_tot
        if inv_r > 0.0:
            g_vec = ((ds * f_tot + s * df) * inv_r) * u
            grad[li] += g_vec
            grad[lk] -= g_vec

    w_core_eff = 0.25 * config.w_core if soft_core else config.w_core
    if w_core_eff > 0.0:
        for li, lk, r_core in typing.internal_rep_only_pairs:
            u = pts[li] - pts[lk]
            r2 = float(np.dot(u, u))
            if r2 >= r_core * r_core:
                continue
            r = math.sqrt(r2)
            pen = r_core - r
            bd["internal"] += w_core_eff * pen * pen
            if r > _R_SAFE_EPS:
                g_vec = ((-2.0 * w_core_eff * pen) / r) * u
                grad[li] += g_vec
                grad[lk] -= g_vec

    if config.metal_coordination:
        _accumulate_metal_coordination_v2_python(typing, pts, grad, bd)

    if config.w_box != 0.0:
        for li in typing.lig_heavy_indices:
            p = pts[li]
            for axis in range(3):
                delta = float(p[axis]) - float(box_center[axis])
                excess = abs(delta) - float(box_half[axis])
                if excess > 0.0:
                    bd["box_wall"] += config.w_box * excess * excess
                    sign = 1.0 if delta >= 0.0 else -1.0
                    grad[li, axis] += 2.0 * config.w_box * excess * sign

    bd["total_score"] = (
        bd["gauss1"]
        + bd["gauss2"]
        + bd["repulsion"]
        + bd["hydrophobic"]
        + bd["hbond"]
        + bd["elec"]
        + bd["internal"]
        + bd["box_wall"]
    )
    if feature_terms_enabled:
        bd["total_score"] = (
            bd["total_score"]
            + bd["metal_coordination"]
            + bd["water_bridge"]
            + bd["water_displacement"]
        )
    return bd, grad


def build_native_scorer_context(
    typing: ScorerV2Typing,
    config: ScorerV2Config,
    box_center: Sequence[float],
    box_half: Sequence[float],
    *,
    include_flex: bool = True,
    native_module: Any | None = None,
) -> Any:
    """Build a NativeScorerV2Context from typing/config.

    ``include_flex=False`` builds a background context (used by the flex
    joint optimizer) where flexible sidechain atoms have already been excluded
    from ``typing`` and the flex option metadata is intentionally not passed.
    """
    if native_module is None:
        import betelgeuze_engine_v2_native as native_module
    positional_args = (
        typing.n_lig_total,
        list(typing.lig_heavy_indices),
        list(typing.lig_heavy_radii),
        list(typing.lig_heavy_vdw),
        list(typing.lig_heavy_hyd),
        list(typing.lig_heavy_donor),
        list(typing.lig_heavy_acceptor),
        [list(hs) for hs in typing.lig_heavy_donor_hs],
        typing.rec_heavy_coords,
        list(typing.rec_heavy_radii),
        list(typing.rec_heavy_vdw),
        list(typing.rec_heavy_hyd),
        list(typing.rec_heavy_donor),
        list(typing.rec_heavy_acceptor),
        list(typing.rec_heavy_metal),
        [[list(pt) for pt in pts] for pts in typing.rec_heavy_donor_h_coords],
        list(typing.lig_charges),
        typing.rec_all_coords,
        list(typing.rec_all_charges),
        list(typing.internal_pairs),
        list(typing.internal_rep_only_pairs),
        list(box_center),
        list(box_half),
        float(config.r_on),
        float(config.r_cut),
        float(config.w_g1),
        float(config.w_g2),
        float(config.w_rep),
        float(config.w_hyd),
        float(config.w_hb),
        float(config.w_elec),
        float(config.w_box),
        float(config.soft_rep_scale),
        float(config.core_vdw_ratio),
        float(config.w_core),
        config.hbond_mode == "directional",
    )
    feature_kwargs: dict[str, Any] = {
        "metal_coordination": bool(config.metal_coordination),
        "keep_binding_waters": bool(config.keep_binding_waters),
        "lig_heavy_metal_coordinating": list(
            typing.lig_heavy_metal_coordinating
        ),
        "rec_heavy_binding_water": list(typing.rec_heavy_binding_water),
    }
    if (
        bool(config.metal_coordination)
        and len(typing.lig_heavy_neighbor_indices)
        == len(typing.lig_heavy_indices)
        and len(typing.lig_heavy_indices) > 0
    ):
        feature_kwargs["lig_heavy_neighbor_indices"] = [
            [int(x) for x in neighbors]
            for neighbors in typing.lig_heavy_neighbor_indices
        ]
    flex_active = bool(include_flex and config.flex_residues)
    if flex_active:
        feature_kwargs["flex_residues"] = list(config.flex_residues or ())
        feature_kwargs["rec_heavy_flexible_sidechain"] = list(
            typing.rec_heavy_flexible_sidechain
        )
    try:
        return native_module.NativeScorerV2Context(
            *positional_args, **feature_kwargs
        )
    except TypeError as exc:
        if (
            config.metal_coordination
            or config.keep_binding_waters
            or flex_active
        ):
            raise RuntimeError(
                "installed betelgeuze_engine_v2_native does not support the "
                "requested opt-in scorer_v2 feature "
                "(metal_coordination/keep_binding_waters/flex_residues); "
                "rebuild the Wave C native wheel"
            ) from exc
        # Backward-compatible fallback for an older native wheel when all
        # opt-in features are disabled (default waveform).
        return native_module.NativeScorerV2Context(*positional_args)


class ScorerV2Session:
    """Rust-native C^1 surface-distance scorer + 1:1 refinement objective builder."""

    def __init__(
        self,
        receptor: AllAtomSystem,
        ligand: AllAtomSystem,
        pocket_center: Sequence[float],
        pocket_size: Sequence[float],
        *,
        rotors: Sequence[P0TorsionRotor] = (),
        config: ScorerV2Config | None = None,
    ) -> None:
        import betelgeuze_engine_v2_native as native

        self.config = config or ScorerV2Config()
        self.box_center = tuple(float(x) for x in pocket_center)
        self.box_half = tuple(0.5 * float(x) for x in pocket_size)
        self._pocket_size = tuple(float(x) for x in pocket_size)
        self.receptor = receptor
        self.ligand = ligand
        self.rotors = tuple(rotors)
        self.flex_summary: dict[str, Any] | None = None
        if self.config.flex_residues:
            from betelgeuze_engine_v2.docking import flex_sidechains

            self.flex_summary = flex_sidechains.validate_flex_residues(
                receptor, self.config.flex_residues
            )
        self.typing = derive_scorer_v2_typing(
            receptor,
            ligand,
            rotors=rotors,
            metal_coordination=bool(self.config.metal_coordination),
            keep_binding_waters=bool(self.config.keep_binding_waters),
            pocket_center=self.box_center,
            pocket_size=self._pocket_size,
            flex_residues=self.config.flex_residues,
        )
        self._native = build_native_scorer_context(
            self.typing,
            self.config,
            self.box_center,
            self.box_half,
            include_flex=True,
            native_module=native,
        )

    def _to_np2(self, coords: Any) -> np.ndarray:
        return to_numpy(coords, dtype=np.float64)

    def flex_residue_summary(self) -> dict[str, Any] | None:
        """Return the validated flexible sidechain summary (None if disabled)."""
        return None if self.flex_summary is None else dict(self.flex_summary)

    def joint_refine_poses(
        self,
        poses: Sequence[Mapping[str, Any]],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Jointly refine ligand 6-DOF/torsions and flexible sidechain chis.

        Requires ``ScorerV2Config.flex_residues`` to be set.  Delegates to
        :func:`betelgeuze_engine_v2.docking.flex_sidechains.joint_refine_poses`
        using this session's prepared receptor/ligand/rotors/config/pocket.
        """
        if not self.config.flex_residues:
            raise ValueError(
                "flex_residues_invalid: joint_refine_poses requires "
                "ScorerV2Config.flex_residues"
            )
        from betelgeuze_engine_v2.docking import flex_sidechains

        return flex_sidechains.joint_refine_poses(
            self.receptor,
            self.ligand,
            poses,
            self.config.flex_residues,
            self.box_center,
            self._pocket_size,
            config=self.config,
            rotors=self.rotors,
            **kwargs,
        )

    def score_terms(
        self,
        coords: Any,
        *,
        soft_core: bool = False,
    ) -> dict[str, Any]:
        return dict(self._native.score_terms(self._to_np2(coords), bool(soft_core)))

    def score_and_grad(
        self,
        coords: Any,
        *,
        soft_core: bool = False,
    ) -> tuple[float, np.ndarray]:
        val, grad = self._native.score_and_grad(self._to_np2(coords), bool(soft_core))
        return float(val), np.asarray(grad, dtype=np.float64)

    def score_batch(
        self,
        coords_batch: Any,
        *,
        soft_core: bool = False,
    ) -> np.ndarray:
        arr = to_numpy(coords_batch, dtype=np.float64)
        return np.asarray(self._native.score_batch(arr, bool(soft_core)), dtype=np.float64)

    def build_objective(
        self,
        *,
        soft_core: bool = False,
    ) -> Callable[[Any], P0ObjectiveSample]:
        """Return a 1:1 P0ObjectiveSample callable backed by Rust analytic gradients."""
        native_ctx = self._native
        is_soft = bool(soft_core)

        def objective(coordinates: Any) -> P0ObjectiveSample:
            arr = to_numpy(coordinates, dtype=np.float64)
            value, grad_np = native_ctx.score_and_grad(arr, is_soft)
            grad_arr = np.ascontiguousarray(grad_np, dtype=np.float64)
            if is_torch_tensor(coordinates):
                gradient = coordinates.detach().new_tensor(grad_arr)
            else:
                gradient = grad_arr
            return P0ObjectiveSample(
                value=float(value),
                gradient=gradient,
            )

        return objective
