"""Round 2 low-dimensional physics-constrained delta rescorer (23 features).

E_final(X) = E_base(X) + delta_E_theta(f_phys(X, R))

- E_base is the frozen v0.3.1-alpha scorer_v2 total score (B0).
- 23 SE(3)-invariant features, with permanent forbidden features excluded.
- Within-complex normalization: p0_valid-pool median subtraction for every
  feature except ``mmff_sp_rel_log1p`` / ``mmff_sp_rel_cap15`` which are
  already valid-pool-min relative.  No variance division is used anywhere.
- Pure NumPy/Python inference (no lightgbm/torch runtime dependency for the
  serialized linear or shallow-tree GBDT models).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
from betelgeuze_engine_v2._array_backend import to_numpy

try:
    from scipy.spatial import cKDTree as _cKDTree
except Exception:  # pragma: no cover
    _cKDTree = None

DEFAULT_RESCORER_R2_MODEL_PATH: Path = Path(__file__).with_name(
    "rescorer_r2_linear_v040.json"
)

# ---------------------------------------------------------------------------
# Feature contract
# ---------------------------------------------------------------------------
FEATURE_NAMES: tuple[str, ...] = (
    "scorer_v2_gauss1",
    "scorer_v2_gauss2",
    "scorer_v2_repulsion",
    "scorer_v2_hydrophobic",
    "scorer_v2_hbond",
    "directional_hbond_strength",
    "elec_4r_clipped",
    "salt_bridge_count",
    "buried_lig_heavy_fraction",
    "mmff_sp_rel_log1p",
    "mmff_sp_rel_cap15",
    "E_int_repulsive_only",
    "buried_unsatisfied_polar_frac",
    "pi_pi_tshape_count",
    "halogen_bond_count",
    "hyd_hyd_shell_0",
    "hyd_hyd_shell_1",
    "hyd_hyd_shell_2",
    "hyd_hyd_shell_3",
    "polar_attr_shell_0",
    "polar_attr_shell_1",
    "polar_attr_shell_2",
    "polar_attr_shell_3",
)
N_FEATURES = len(FEATURE_NAMES)
FEATURE_INDEX: Mapping[str, int] = {name: i for i, name in enumerate(FEATURE_NAMES)}

# +1 = penalty-only (weight >= 0 / monotone_constraints = +1)
# -1 = benefit-only (weight <= 0 / monotone_constraints = -1)
#  0 = free refinement
SIGN_CONSTRAINTS: tuple[int, ...] = (
    0,   # scorer_v2_gauss1
    0,   # scorer_v2_gauss2
    1,   # scorer_v2_repulsion
    0,   # scorer_v2_hydrophobic
    0,   # scorer_v2_hbond
    -1,  # directional_hbond_strength
    1,   # elec_4r_clipped
    -1,  # salt_bridge_count
    -1,  # buried_lig_heavy_fraction
    1,   # mmff_sp_rel_log1p
    1,   # mmff_sp_rel_cap15
    1,   # E_int_repulsive_only
    1,   # buried_unsatisfied_polar_frac
    -1,  # pi_pi_tshape_count
    -1,  # halogen_bond_count
    0, 0, 0, 0,  # hyd_hyd_shell_{0..3}
    0, 0, 0, 0,  # polar_attr_shell_{0..3}
)
SIGN_BY_NAME: Mapping[str, int] = dict(zip(FEATURE_NAMES, SIGN_CONSTRAINTS))
MEDIAN_CENTERED_FEATURES: tuple[str, ...] = tuple(
    name for name in FEATURE_NAMES if not name.startswith("mmff_sp_rel_")
)
MMFF_REL_FEATURES: tuple[str, ...] = (
    "mmff_sp_rel_log1p",
    "mmff_sp_rel_cap15",
)

FORBIDDEN_FEATURE_NAMES: tuple[str, ...] = (
    "box_wall",
    "scorer_v2_total",
    "mmff_sp_rel_raw",
    "polar_nonpolar_shell_short",
    "pi_pi_parallel_count",
    "cation_pi_count",
    "E_int_attractive_only",
)

SCORER_V2_TERM_KEYS: tuple[str, ...] = (
    "gauss1",
    "gauss2",
    "repulsion",
    "hydrophobic",
    "hbond",
)

SHELL_EDGES: tuple[tuple[float, float], ...] = (
    (-0.5, 0.0),
    (0.0, 0.6),
    (0.6, 1.5),
    (1.5, 3.0),
)

N_SHELLS = 4
SHELL_FEATURE_DIM = 8
FLAG_HYDROPHOBIC = 1 << 0
FLAG_DONOR = 1 << 1
FLAG_ACCEPTOR = 1 << 2
FLAG_AROMATIC = 1 << 3
FLAG_HALOGEN = 1 << 4
FLAG_SULFUR = 1 << 5
FLAG_METAL = 1 << 6
FLAG_POSITIVE = 1 << 7
FLAG_NEGATIVE = 1 << 8
FLAG_POLAR = 1 << 9

_VDW_RADII: dict[str, float] = {
    "H": 1.20, "C": 1.70, "N": 1.60, "O": 1.55, "F": 1.50, "P": 1.95,
    "S": 1.80, "CL": 1.80, "BR": 1.90, "I": 2.10, "B": 1.92,
    "NA": 2.40, "MG": 2.20, "CA": 2.40, "CO": 2.00, "ZN": 2.10, "FE": 2.05,
    "MN": 2.05, "CU": 2.00, "K": 2.75, "CD": 2.20, "HG": 2.10,
}
_METAL_ELEMENTS = frozenset({"ZN", "MG", "FE", "MN", "CA", "CU", "NA", "CO", "NI", "CD", "HG", "K"})
_HALOGENS = frozenset({"F", "CL", "BR", "I"})
_AROMATIC_RING_ATOMS = {
    "PHE": ("CG", "CD1", "CD2", "CE1", "CE2", "CZ"),
    "TYR": ("CG", "CD1", "CD2", "CE1", "CE2", "CZ"),
    "TRP": ("CG", "CD1", "CD2", "NE1", "CE2", "CE3", "CZ2", "CZ3", "CH2"),
    "HIS": ("CG", "ND1", "CD2", "CE1", "NE2"),
    "HID": ("CG", "ND1", "CD2", "CE1", "NE2"),
    "HIE": ("CG", "ND1", "CD2", "CE1", "NE2"),
    "HIP": ("CG", "ND1", "CD2", "CE1", "NE2"),
    "HSD": ("CG", "ND1", "CD2", "CE1", "NE2"),
    "HSE": ("CG", "ND1", "CD2", "CE1", "NE2"),
    "HSP": ("CG", "ND1", "CD2", "CE1", "NE2"),
}
_FOUR_PI_OVER_4 = 332.0637 / 4.0


def _typing_flags(
    hyd: bool,
    donor: bool,
    acceptor: bool,
    aromatic: bool,
    element: str,
    formal_charge: int,
    is_metal: bool,
) -> int:
    flags = 0
    if hyd:
        flags |= FLAG_HYDROPHOBIC
    if donor:
        flags |= FLAG_DONOR
    if acceptor:
        flags |= FLAG_ACCEPTOR
    if aromatic:
        flags |= FLAG_AROMATIC
    if element in _HALOGENS:
        flags |= FLAG_HALOGEN
    if element == "S":
        flags |= FLAG_SULFUR
    if is_metal:
        flags |= FLAG_METAL
    if formal_charge > 0:
        flags |= FLAG_POSITIVE
    elif formal_charge < 0:
        flags |= FLAG_NEGATIVE
    if element in {"N", "O", "S"}:
        flags |= FLAG_POLAR
    return flags


def _ring_geom(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    pts = np.asarray(points, dtype=np.float64)
    c = pts.mean(axis=0)
    _, _, vh = np.linalg.svd(pts - c, full_matrices=False)
    n = vh[-1]
    n = n / (np.linalg.norm(n) + 1e-12)
    return c, n


@dataclass
class R2ComplexContext:
    """Precomputed complex-level typing/geometry for 23-feature extraction."""

    receptor: Any
    ligand: Any
    session: Any
    config: Any
    typing: Any
    n_lig_total: int
    n_lig_heavy: int
    lig_heavy_indices: np.ndarray
    lig_heavy_radii: np.ndarray
    lig_heavy_vdw: np.ndarray
    lig_shell_radii: np.ndarray
    lig_heavy_flags: np.ndarray
    lig_heavy_formal: np.ndarray
    rec_heavy_coords: np.ndarray
    rec_heavy_radii: np.ndarray
    rec_shell_radii: np.ndarray
    rec_heavy_flags: np.ndarray
    rec_donor_dirs: np.ndarray
    lig_donor_hs: tuple[tuple[int, ...], ...]
    lig_donor_proxy_neighbors: tuple[tuple[int, ...], ...]
    lig_donor_local: np.ndarray
    lig_acceptor_local: np.ndarray
    rec_donor_mask: np.ndarray
    rec_acceptor_mask: np.ndarray
    rec_all_coords: np.ndarray
    rec_all_charges: np.ndarray
    lig_charges: np.ndarray
    lig_formal_charges: np.ndarray
    rdkit_template: Any
    mmff_available: bool
    mmff_props: Any
    lig_aromatic_rings: tuple[tuple[int, ...], ...]
    rec_aromatic_rings: tuple[dict[str, Any], ...]
    rec_charged_atoms: tuple[dict[str, Any], ...]
    lig_halogen_carbon: tuple[tuple[int, int], ...]
    ligand_elements: tuple[str, ...]
    receptor_elements: tuple[str, ...]
    rec_heavy_polar_mask: np.ndarray
    rec_charged_xyz: np.ndarray
    rec_charged_sign: np.ndarray
    n_lig_polar_sites: int
    # internal repulsive-only precomputation
    ip_li: np.ndarray
    ip_lk: np.ndarray
    ip_rsum: np.ndarray
    ip_core: np.ndarray
    rop_li: np.ndarray
    rop_lk: np.ndarray
    rop_rc: np.ndarray
    r_on: float
    r_cut: float
    w_rep: float
    w_core: float
    # Precomputed SE(3)-invariant index/force-field helpers for fast exact scoring
    rdkit_ff: Any = None
    lig_elec_idx: np.ndarray = field(
        default_factory=lambda: np.zeros((0,), dtype=np.int64)
    )
    lig_elec_q: np.ndarray = field(
        default_factory=lambda: np.zeros((0,), dtype=np.float64)
    )
    rec_elec_idx: np.ndarray = field(
        default_factory=lambda: np.zeros((0,), dtype=np.int64)
    )
    rec_elec_q: np.ndarray = field(
        default_factory=lambda: np.zeros((0,), dtype=np.float64)
    )
    rec_acc_idx: np.ndarray = field(
        default_factory=lambda: np.zeros((0,), dtype=np.int64)
    )
    rec_don_idx: np.ndarray = field(
        default_factory=lambda: np.zeros((0,), dtype=np.int64)
    )
    rec_polar_idx: np.ndarray = field(
        default_factory=lambda: np.zeros((0,), dtype=np.int64)
    )
    lig_formal_nonzero_local: np.ndarray = field(
        default_factory=lambda: np.zeros((0,), dtype=np.int64)
    )
    lig_polar_local: np.ndarray = field(
        default_factory=lambda: np.zeros((0,), dtype=np.int64)
    )
    _cached_rec_all_ref: Any = field(default=None, repr=False, compare=False)
    _cached_rec_elec_xyz: np.ndarray | None = field(
        default=None, repr=False, compare=False
    )
    _cached_rec_elec_r2: np.ndarray | None = field(
        default=None, repr=False, compare=False
    )
    _cached_rec_heavy_ref: Any = field(default=None, repr=False, compare=False)
    _cached_rec_heavy_r2: np.ndarray | None = field(
        default=None, repr=False, compare=False
    )
    _cached_rec_polar_xyz: np.ndarray | None = field(
        default=None, repr=False, compare=False
    )

    def _get_rec_elec_arrays(self) -> tuple[np.ndarray, np.ndarray]:
        if (
            self._cached_rec_all_ref is not self.rec_all_coords
            or self._cached_rec_elec_xyz is None
            or self._cached_rec_elec_r2 is None
        ):
            rpts = np.ascontiguousarray(
                self.rec_all_coords[self.rec_elec_idx], dtype=np.float64
            )
            self._cached_rec_elec_xyz = rpts
            self._cached_rec_elec_r2 = np.einsum("ij,ij->i", rpts, rpts)
            self._cached_rec_all_ref = self.rec_all_coords
        return self._cached_rec_elec_xyz, self._cached_rec_elec_r2

    def _get_rec_heavy_arrays(self) -> tuple[np.ndarray, np.ndarray]:
        if (
            self._cached_rec_heavy_ref is not self.rec_heavy_coords
            or self._cached_rec_heavy_r2 is None
            or self._cached_rec_polar_xyz is None
        ):
            self._cached_rec_heavy_r2 = np.einsum(
                "ij,ij->i", self.rec_heavy_coords, self.rec_heavy_coords
            )
            self._cached_rec_polar_xyz = (
                np.ascontiguousarray(
                    self.rec_heavy_coords[self.rec_polar_idx], dtype=np.float64
                )
                if self.rec_polar_idx.size
                else np.zeros((0, 3), dtype=np.float64)
            )
            self._cached_rec_heavy_ref = self.rec_heavy_coords
        return self._cached_rec_heavy_r2, self._cached_rec_polar_xyz

    @classmethod
    def from_prepared(
        cls,
        receptor: Any,
        ligand: Any,
        session: Any,
        *,
        ligand_reference_coordinates: Any | None = None,
    ) -> "R2ComplexContext":
        from betelgeuze_app.docking_conformers import (
            _build_rdkit_molecule,
            _rdkit_molecule_is_forcefield_safe,
            _sanitize_rdkit_molecule,
        )
        from rdkit import Chem
        from rdkit.Chem import AllChem

        typing = session.typing
        config = getattr(session, "config", None)
        if config is None:
            from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config
            config = ScorerV2Config()
        lig_heavy_indices = np.asarray(typing.lig_heavy_indices, dtype=np.int64)
        n_lig_heavy = int(lig_heavy_indices.size)
        if ligand_reference_coordinates is None:
            ref_coords = to_numpy(ligand.coordinates[0], dtype=np.float64)
        else:
            ref_coords = to_numpy(ligand_reference_coordinates, dtype=np.float64)
        ref_coords = np.ascontiguousarray(ref_coords, dtype=np.float64)
        rdkit_template = None
        mmff_available = False
        mmff_props = None
        rdkit_ff = None
        try:
            raw = _build_rdkit_molecule(
                Chem, ligand, ref_coords
            )
            rdkit_template = _sanitize_rdkit_molecule(Chem, raw)
            if _rdkit_molecule_is_forcefield_safe(Chem, rdkit_template):
                mmff_available = bool(AllChem.MMFFHasAllMoleculeParams(rdkit_template))
                if mmff_available:
                    mmff_props = AllChem.MMFFGetMoleculeProperties(rdkit_template)
                    if mmff_props is not None:
                        rdkit_ff = AllChem.MMFFGetMoleculeForceField(
                            rdkit_template, mmff_props
                        )
                else:
                    rdkit_ff = AllChem.UFFGetMoleculeForceField(rdkit_template)
            else:
                mmff_available = False
                mmff_props = None
                rdkit_ff = None
        except Exception:
            rdkit_template = None
            mmff_available = False
            mmff_props = None
            rdkit_ff = None
        lig_rings: list[tuple[int, ...]] = []
        if rdkit_template is not None:
            try:
                ri = rdkit_template.GetRingInfo()
                for ring in ri.AtomRings():
                    if all(
                        rdkit_template.GetAtomWithIdx(int(i)).GetIsAromatic()
                        for i in ring
                    ):
                        lig_rings.append(tuple(int(i) for i in ring))
            except Exception:
                lig_rings = []
        lig_aromatic_atom = np.zeros(ligand.atom_count, dtype=bool)
        if rdkit_template is not None:
            for atom in rdkit_template.GetAtoms():
                if atom.GetIsAromatic():
                    lig_aromatic_atom[int(atom.GetIdx())] = True
        else:
            for idx, atom in enumerate(ligand.atoms):
                if bool(getattr(atom, "aromatic", False)):
                    lig_aromatic_atom[idx] = True
        lig_heavy_flags = np.zeros(n_lig_heavy, dtype=np.int64)
        for hi, li in enumerate(lig_heavy_indices.tolist()):
            atom = ligand.atoms[li]
            element = str(atom.element).upper()
            lig_heavy_flags[hi] = _typing_flags(
                bool(typing.lig_heavy_hyd[hi]),
                bool(typing.lig_heavy_donor[hi]),
                bool(typing.lig_heavy_acceptor[hi]),
                bool(lig_aromatic_atom[li]),
                element,
                int(atom.formal_charge),
                element in _METAL_ELEMENTS,
            )
        lig_donor_hs = tuple(tuple(int(x) for x in hs) for hs in typing.lig_heavy_donor_hs)
        lig_adj: dict[int, list[int]] = {i: [] for i in range(ligand.atom_count)}
        for bond in ligand.bonds:
            i, j = int(bond.atom_i), int(bond.atom_j)
            lig_adj[i].append(j)
            lig_adj[j].append(i)
        lig_donor_proxy: list[tuple[int, ...]] = []
        for hi, li in enumerate(lig_heavy_indices.tolist()):
            if lig_donor_hs[hi]:
                lig_donor_proxy.append(())
            else:
                lig_donor_proxy.append(
                    tuple(
                        nb for nb in lig_adj[li]
                        if str(ligand.atoms[nb].element).upper() not in {"H", "D"}
                    )
                )
        lig_donor_local = np.asarray(
            [i for i, flag in enumerate(typing.lig_heavy_donor) if flag],
            dtype=np.int64,
        )
        lig_acceptor_local = np.asarray(
            [i for i, flag in enumerate(typing.lig_heavy_acceptor) if flag],
            dtype=np.int64,
        )
        n_lig_polar_sites = int(
            np.count_nonzero(
                np.asarray(typing.lig_heavy_donor, dtype=bool)
                | np.asarray(typing.lig_heavy_acceptor, dtype=bool)
            )
        )
        rec_heavy_coords = np.ascontiguousarray(typing.rec_heavy_coords, dtype=np.float64)
        n_rec_heavy = int(rec_heavy_coords.shape[0])
        rec_shell_radii = np.asarray(
            [float(typing.rec_heavy_vdw[i]) for i in range(n_rec_heavy)],
            dtype=np.float64,
        )
        rec_heavy_flags = np.zeros(n_rec_heavy, dtype=np.int64)
        rec_aromatic_rings: list[dict[str, Any]] = []
        rec_charged_atoms: list[dict[str, Any]] = []
        rec_all_coords = np.ascontiguousarray(typing.rec_all_coords, dtype=np.float64)
        rec_all_charges = np.asarray(typing.rec_all_charges, dtype=np.float64)
        rec_heavy_indices = [int(x) for x in typing.rec_heavy_indices]
        rec_heavy_set = set(rec_heavy_indices)
        res_lookup: dict[int, Any] = {}
        for res in receptor.residues:
            res_lookup[int(res.index)] = res
        ring_atom_names = set()
        for atom in receptor.atoms:
            if int(atom.index) not in rec_heavy_set:
                continue
            res = res_lookup.get(int(atom.residue_index))
            rname = str(getattr(res, "name", "")).strip().upper()
            aname = str(atom.name).strip().upper()
            if rname in _AROMATIC_RING_ATOMS and aname in _AROMATIC_RING_ATOMS[rname]:
                ring_atom_names.add(int(atom.index))
        for rj, atom_idx in enumerate(rec_heavy_indices):
            atom = receptor.atoms[atom_idx]
            element = str(atom.element).upper()
            res = res_lookup.get(int(atom.residue_index))
            rname = str(getattr(res, "name", "")).strip().upper()
            aname = str(atom.name).strip().upper()
            formal = int(atom.formal_charge)
            if rname in {"ASP", "GLU"} and aname in {"OD1", "OD2", "OE1", "OE2"}:
                formal = -1
            elif rname == "LYS" and aname == "NZ":
                formal = 1
            elif rname == "ARG" and aname in {"NH1", "NH2", "NE", "CZ"}:
                formal = 1
            elif rname in {"HIS", "HID", "HIE", "HIP", "HSD", "HSE", "HSP"} and aname in {"ND1", "NE2"}:
                formal = 1
            rec_heavy_flags[rj] = _typing_flags(
                bool(typing.rec_heavy_hyd[rj]),
                bool(typing.rec_heavy_donor[rj]),
                bool(typing.rec_heavy_acceptor[rj]),
                atom_idx in ring_atom_names,
                element,
                formal,
                bool(typing.rec_heavy_metal[rj]),
            )
        for res in receptor.residues:
            rname = str(res.name).strip().upper()
            amap = {
                str(receptor.atoms[i].name).strip().upper(): int(i)
                for i in res.atom_indices
            }
            if rname in _AROMATIC_RING_ATOMS:
                names = _AROMATIC_RING_ATOMS[rname]
                if all(nm in amap for nm in names):
                    idxs = [amap[nm] for nm in names]
                    coords = rec_all_coords[idxs]
                    c, n = _ring_geom(coords)
                    rec_aromatic_rings.append(
                        {"atom_indices": idxs, "centroid": c, "normal": n}
                    )
            if rname in {"ASP", "GLU", "LYS", "ARG", "HIS", "HID", "HIE", "HIP", "HSD", "HSE", "HSP"}:
                for i in res.atom_indices:
                    aname = str(receptor.atoms[i].name).strip().upper()
                    sign = 0
                    if rname in {"ASP", "GLU"} and aname in {"OD1", "OD2", "OE1", "OE2"}:
                        sign = -1
                    elif rname == "LYS" and aname == "NZ":
                        sign = 1
                    elif rname == "ARG" and aname in {"NH1", "NH2", "NE", "CZ"}:
                        sign = 1
                    elif rname in {"HIS", "HID", "HIE", "HIP", "HSD", "HSE", "HSP"} and aname in {"ND1", "NE2"}:
                        sign = 1
                    if sign != 0:
                        rec_charged_atoms.append(
                            {
                                "index": int(i),
                                "coord": rec_all_coords[int(i)],
                                "sign": int(sign),
                            }
                        )
        if rec_charged_atoms:
            rec_charged_xyz = np.asarray(
                [x["coord"] for x in rec_charged_atoms], dtype=np.float64
            )
            rec_charged_sign = np.asarray(
                [x["sign"] for x in rec_charged_atoms], dtype=np.int64
            )
        else:
            rec_charged_xyz = np.zeros((0, 3), dtype=np.float64)
            rec_charged_sign = np.zeros((0,), dtype=np.int64)
        rec_donor_dirs = np.zeros((n_rec_heavy, 3), dtype=np.float64)
        rec_donor_mask = np.asarray(typing.rec_heavy_donor, dtype=bool)
        rec_acceptor_mask = np.asarray(typing.rec_heavy_acceptor, dtype=bool)
        rec_don_idx = np.nonzero(rec_donor_mask)[0]
        rec_acc_idx = np.nonzero(rec_acceptor_mask)[0]
        try:
            if rec_don_idx.size and n_rec_heavy > 1:
                if _cKDTree is not None:
                    tree = _cKDTree(rec_heavy_coords)
                    nb_lists = tree.query_ball_point(
                        rec_heavy_coords[rec_don_idx], r=1.9 + 1.0e-12
                    )
                    for rj, nbs in zip(rec_don_idx.tolist(), nb_lists):
                        if len(nbs) <= 1:
                            continue
                        center = rec_heavy_coords[rj]
                        nb_arr = np.asarray(nbs, dtype=np.int64)
                        d = rec_heavy_coords[nb_arr] - center
                        dist = np.sqrt(np.einsum("ij,ij->i", d, d))
                        keep = (dist > 1.0e-9) & (dist <= 1.9)
                        if not np.any(keep):
                            continue
                        vec = -np.sum(d[keep] / dist[keep, None], axis=0)
                        norm = float(np.linalg.norm(vec))
                        if norm > 1e-6:
                            rec_donor_dirs[rj] = vec / norm
                else:
                    for rj in rec_don_idx.tolist():
                        center = rec_heavy_coords[rj]
                        d = rec_heavy_coords - center
                        dist = np.sqrt(np.einsum("ij,ij->i", d, d))
                        nbs = np.nonzero((dist > 1.0e-9) & (dist <= 1.9))[0]
                        if nbs.size == 0:
                            continue
                        vec = -np.sum(d[nbs] / dist[nbs, None], axis=0)
                        norm = float(np.linalg.norm(vec))
                        if norm > 1e-6:
                            rec_donor_dirs[rj] = vec / norm
        except Exception:
            rec_donor_dirs[:] = 0.0
        ligand_elements = tuple(str(a.element).upper() for a in ligand.atoms)
        lig_formal = [int(a.formal_charge) for a in ligand.atoms]
        lig_halogen_carbon: list[tuple[int, int]] = []
        for i, el in enumerate(ligand_elements):
            if el in _HALOGENS:
                for nb in lig_adj[i]:
                    if ligand_elements[nb] == "C":
                        lig_halogen_carbon.append((i, nb))
                        break
        ligand_heavy_formal = [
            int(lig_formal[int(i)]) for i in lig_heavy_indices.tolist()
        ]
        lig_heavy_radii = np.asarray(
            [float(typing.lig_heavy_radii[i]) for i in range(n_lig_heavy)],
            dtype=np.float64,
        )
        lig_heavy_vdw = np.asarray(
            [float(typing.lig_heavy_vdw[i]) for i in range(n_lig_heavy)],
            dtype=np.float64,
        )
        lig_shell_radii = np.asarray(
            [
                float(
                    _VDW_RADII.get(
                        str(ligand.atoms[int(i)].element).upper(), 1.70
                    )
                )
                for i in lig_heavy_indices.tolist()
            ],
            dtype=np.float64,
        )
        receptor_elements = tuple(str(a.element).upper() for a in receptor.atoms)
        rec_heavy_polar_mask = np.asarray(
            [
                receptor_elements[int(i)] in {"N", "O", "S"}
                for i in rec_heavy_indices
            ],
            dtype=bool,
        )
        # Internal repulsive-only arrays (exact scorer_v2 topology)
        ip = list(typing.internal_pairs)
        ip_li = np.asarray(
            [int(lig_heavy_indices[hi]) for hi, _ in ip], dtype=np.int64
        )
        ip_lk = np.asarray(
            [int(lig_heavy_indices[hk]) for _, hk in ip], dtype=np.int64
        )
        ip_rsum = np.asarray(
            [lig_heavy_radii[hi] + lig_heavy_radii[hk] for hi, hk in ip],
            dtype=np.float64,
        )
        ip_core = np.asarray(
            [
                float(config.core_vdw_ratio)
                * (lig_heavy_vdw[hi] + lig_heavy_vdw[hk])
                for hi, hk in ip
            ],
            dtype=np.float64,
        )
        rop = list(typing.internal_rep_only_pairs)
        rop_li = np.asarray([int(x[0]) for x in rop], dtype=np.int64)
        rop_lk = np.asarray([int(x[1]) for x in rop], dtype=np.int64)
        rop_rc = np.asarray([float(x[2]) for x in rop], dtype=np.float64)
        lig_charges_arr = np.asarray(typing.lig_charges, dtype=np.float64)
        lig_elec_idx = np.nonzero(lig_charges_arr != 0.0)[0]
        lig_elec_q = np.ascontiguousarray(
            lig_charges_arr[lig_elec_idx], dtype=np.float64
        )
        rec_elec_idx = np.nonzero(rec_all_charges != 0.0)[0]
        rec_elec_q = np.ascontiguousarray(
            rec_all_charges[rec_elec_idx], dtype=np.float64
        )
        rec_polar_idx = np.nonzero(rec_heavy_polar_mask)[0]
        lig_heavy_formal_arr = np.asarray(ligand_heavy_formal, dtype=np.int64)
        lig_formal_nonzero_local = np.nonzero(lig_heavy_formal_arr != 0)[0]
        lig_polar_local = np.nonzero(
            np.asarray(typing.lig_heavy_donor, dtype=bool)
            | np.asarray(typing.lig_heavy_acceptor, dtype=bool)
        )[0]
        return cls(
            receptor=receptor,
            ligand=ligand,
            session=session,
            config=config,
            typing=typing,
            n_lig_total=int(ligand.atom_count),
            n_lig_heavy=n_lig_heavy,
            lig_heavy_indices=lig_heavy_indices,
            lig_heavy_radii=lig_heavy_radii,
            lig_heavy_vdw=lig_heavy_vdw,
            lig_shell_radii=lig_shell_radii,
            lig_heavy_flags=lig_heavy_flags,
            lig_heavy_formal=lig_heavy_formal_arr,
            rec_heavy_coords=rec_heavy_coords,
            rec_heavy_radii=rec_shell_radii,
            rec_shell_radii=rec_shell_radii,
            rec_heavy_flags=rec_heavy_flags,
            rec_donor_dirs=rec_donor_dirs,
            lig_donor_hs=lig_donor_hs,
            lig_donor_proxy_neighbors=tuple(lig_donor_proxy),
            lig_donor_local=lig_donor_local,
            lig_acceptor_local=lig_acceptor_local,
            rec_donor_mask=rec_donor_mask,
            rec_acceptor_mask=rec_acceptor_mask,
            rec_all_coords=rec_all_coords,
            rec_all_charges=rec_all_charges,
            lig_charges=lig_charges_arr,
            lig_formal_charges=np.asarray(lig_formal, dtype=np.int64),
            rdkit_template=rdkit_template,
            mmff_available=mmff_available,
            mmff_props=mmff_props,
            lig_aromatic_rings=tuple(lig_rings),
            rec_aromatic_rings=tuple(rec_aromatic_rings),
            rec_charged_atoms=tuple(rec_charged_atoms),
            lig_halogen_carbon=tuple(lig_halogen_carbon),
            ligand_elements=ligand_elements,
            receptor_elements=receptor_elements,
            rec_heavy_polar_mask=rec_heavy_polar_mask,
            rec_charged_xyz=rec_charged_xyz,
            rec_charged_sign=rec_charged_sign,
            n_lig_polar_sites=n_lig_polar_sites,
            ip_li=ip_li,
            ip_lk=ip_lk,
            ip_rsum=ip_rsum,
            ip_core=ip_core,
            rop_li=rop_li,
            rop_lk=rop_lk,
            rop_rc=rop_rc,
            r_on=float(config.r_on),
            r_cut=float(config.r_cut),
            w_rep=float(config.w_rep),
            w_core=float(config.w_core),
            rdkit_ff=rdkit_ff,
            lig_elec_idx=lig_elec_idx,
            lig_elec_q=lig_elec_q,
            rec_elec_idx=rec_elec_idx,
            rec_elec_q=rec_elec_q,
            rec_acc_idx=rec_acc_idx,
            rec_don_idx=rec_don_idx,
            rec_polar_idx=rec_polar_idx,
            lig_formal_nonzero_local=lig_formal_nonzero_local,
            lig_polar_local=lig_polar_local,
        )

    @classmethod
    def from_case(cls, case: Mapping[str, Any]) -> "R2ComplexContext":
        from betelgeuze_app.docking_pipeline import _load_structure, _parse_pocket
        from betelgeuze_app.docking_scoring import (
            MAX_SCORER_PAIR_CUTOFF_ANGSTROM,
            crop_receptor_to_pocket,
            prepare_scoring_systems,
        )
        from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
        from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds
        receptor_original = _load_structure(
            Path(case["receptor_pdb"]), "receptor", backend="numpy"
        )
        ligand_original = _load_structure(
            Path(case["init_sdf"]), "ligand", backend="numpy"
        )
        orig_lig = ligand_original.coordinates_np[0]
        orig_elems = [a.element for a in ligand_original.atoms]
        pocket = _parse_pocket(case["pocket"], orig_lig, orig_elems)
        receptor, ligand, _meta = prepare_scoring_systems(
            receptor_original, ligand_original, pocket=pocket
        )
        receptor, _ = crop_receptor_to_pocket(
            receptor,
            pocket,
            pair_cutoff_angstrom=MAX_SCORER_PAIR_CUTOFF_ANGSTROM,
            margin_angstrom=4.0,
        )
        topo = detect_nested_rotatable_bonds(ligand)
        session = ScorerV2Session(
            receptor,
            ligand,
            pocket["center"],
            pocket["size"],
            rotors=topo.as_p0_rotors_for_rigid_groups(),
            config=ScorerV2Config(),
        )
        return cls.from_prepared(receptor, ligand, session)


# ---------------------------------------------------------------------------
# Raw feature computations
# ---------------------------------------------------------------------------
def _ligand_donor_dirs(ctx: R2ComplexContext, coords: np.ndarray) -> np.ndarray:
    dirs = np.zeros((ctx.n_lig_heavy, 3), dtype=np.float64)
    for local in ctx.lig_donor_local.tolist():
        li = int(ctx.lig_heavy_indices[local])
        hs = ctx.lig_donor_hs[local]
        center = coords[li]
        vec = np.zeros(3, dtype=np.float64)
        if hs:
            for h in hs:
                d = coords[h] - center
                n = float(np.linalg.norm(d))
                if n > 1e-9:
                    vec += d / n
        else:
            for nb in ctx.lig_donor_proxy_neighbors[local]:
                d = coords[nb] - center
                n = float(np.linalg.norm(d))
                if n > 1e-9:
                    vec -= d / n
        norm = float(np.linalg.norm(vec))
        if norm > 1e-6:
            dirs[local] = vec / norm
    return dirs


def _mmff_single_point(ctx: R2ComplexContext, coords: np.ndarray) -> float:
    if ctx.rdkit_ff is not None:
        try:
            return float(ctx.rdkit_ff.CalcEnergy(coords.ravel().tolist()))
        except Exception:
            pass
    if ctx.rdkit_template is None:
        return float("nan")
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem
        from betelgeuze_app.docking_conformers import (
            _rdkit_molecule_is_forcefield_safe,
        )

        mol = Chem.Mol(ctx.rdkit_template)
        if not _rdkit_molecule_is_forcefield_safe(Chem, mol):
            return float("nan")
        conf = mol.GetConformer()
        for i in range(mol.GetNumAtoms()):
            conf.SetAtomPosition(
                i,
                (
                    float(coords[i, 0]),
                    float(coords[i, 1]),
                    float(coords[i, 2]),
                ),
            )
        if ctx.mmff_available:
            props = ctx.mmff_props
            if props is None:
                props = AllChem.MMFFGetMoleculeProperties(mol)
            ff = AllChem.MMFFGetMoleculeForceField(mol, props)
            if ff is None:
                return float("nan")
            return float(ff.CalcEnergy())
        ff = AllChem.UFFGetMoleculeForceField(mol)
        if ff is None:
            return float("nan")
        return float(ff.CalcEnergy())
    except Exception:
        return float("nan")


def _electrostatics_4r(ctx: R2ComplexContext, coords: np.ndarray) -> float:
    if ctx.lig_elec_idx.size == 0 or ctx.rec_elec_idx.size == 0:
        return 0.0
    lpts_all = coords[ctx.lig_elec_idx]
    q_l_all = ctx.lig_elec_q
    rpts_all, r2_all = ctx._get_rec_elec_arrays()
    lo = lpts_all.min(axis=0) - 8.0
    hi = lpts_all.max(axis=0) + 8.0
    in_box = (
        (rpts_all[:, 0] >= lo[0])
        & (rpts_all[:, 0] <= hi[0])
        & (rpts_all[:, 1] >= lo[1])
        & (rpts_all[:, 1] <= hi[1])
        & (rpts_all[:, 2] >= lo[2])
        & (rpts_all[:, 2] <= hi[2])
    )
    if not np.any(in_box):
        return 0.0
    rpts = rpts_all[in_box]
    r2_self = r2_all[in_box]
    q_r = ctx.rec_elec_q[in_box]
    cut2 = 64.0
    total = 0.0
    n_l = int(lpts_all.shape[0])
    for start in range(0, n_l, 64):
        lpts = lpts_all[start : start + 64]
        q_l = q_l_all[start : start + 64]
        l2 = np.einsum("ij,ij->i", lpts, lpts)
        r2 = l2[:, None] + r2_self[None, :] - 2.0 * (lpts @ rpts.T)
        r2 = np.maximum(r2, 0.0)
        mask = r2 < cut2
        if not np.any(mask):
            continue
        ii, jj = np.nonzero(mask)
        qm = q_l[ii] * q_r[jj]
        total += float(np.sum(_FOUR_PI_OVER_4 * qm / (r2[ii, jj] + 1.0)))
    return total


def _internal_repulsive_only(ctx: R2ComplexContext, coords: np.ndarray) -> float:
    rep_total = 0.0
    if ctx.ip_li.size:
        u = coords[ctx.ip_li] - coords[ctx.ip_lk]
        r = np.sqrt(np.einsum("ij,ij->i", u, u))
        active = r < ctx.r_cut
        if np.any(active):
            ra = r[active]
            d = ra - ctx.ip_rsum[active]
            # switch S(r) with r_on/r_cut
            s = np.ones_like(ra)
            hi = ra >= ctx.r_cut
            mid = (ra > ctx.r_on) & (ra < ctx.r_cut)
            if np.any(mid):
                t = (ra[mid] - ctx.r_on) / (ctx.r_cut - ctx.r_on)
                s[mid] = 1.0 - t * t * (3.0 - 2.0 * t)
            s[hi] = 0.0
            rep = np.where(d < 0.0, ctx.w_rep * d * d, 0.0)
            core_rc = ctx.ip_core[active]
            pen = core_rc - ra
            core = np.where(ra < core_rc, ctx.w_core * pen * pen, 0.0)
            rep_total += float(np.sum(s * (rep + core)))
    if ctx.rop_li.size:
        u = coords[ctx.rop_li] - coords[ctx.rop_lk]
        r = np.sqrt(np.einsum("ij,ij->i", u, u))
        active = r < ctx.rop_rc
        if np.any(active):
            pen = ctx.rop_rc[active] - r[active]
            rep_total += float(np.sum(ctx.w_core * pen * pen))
    return float(rep_total)


def _directional_hbond_and_buried(
    ctx: R2ComplexContext,
    coords: np.ndarray,
    lig_heavy_coords: np.ndarray,
    contact5_counts: np.ndarray,
    *,
    crop_rec_idx: np.ndarray | None = None,
    crop_r2_lr: np.ndarray | None = None,
) -> tuple[float, int]:
    rec_heavy = ctx.rec_heavy_coords
    lig_don_local = ctx.lig_donor_local
    lig_acc_local = ctx.lig_acceptor_local
    satisfied: set[int] = set()
    directed_cos2: dict[tuple[int, int], float] = {}
    hb_cut2 = 3.5 * 3.5
    # ligand donor -> receptor acceptor
    if lig_don_local.size and ctx.rec_acc_idx.size:
        if crop_rec_idx is not None and crop_r2_lr is not None:
            acc_local_pos = np.nonzero(ctx.rec_acceptor_mask[crop_rec_idx])[0]
            if acc_local_pos.size:
                sub_r2 = crop_r2_lr[np.ix_(lig_don_local, acc_local_pos)]
                di, ai = np.nonzero(sub_r2 <= hb_cut2)
                pair_iter = (
                    (int(lig_don_local[a]), int(crop_rec_idx[acc_local_pos[b]]))
                    for a, b in zip(di.tolist(), ai.tolist())
                )
            else:
                pair_iter = ()
        else:
            lig_d_xyz = lig_heavy_coords[lig_don_local]
            rec_acc_xyz = rec_heavy[ctx.rec_acc_idx]
            diff = lig_d_xyz[:, None, :] - rec_acc_xyz[None, :, :]
            dmat = np.sqrt(np.einsum("ijk,ijk->ij", diff, diff))
            di, ai = np.nonzero(dmat <= 3.5)
            pair_iter = (
                (int(lig_don_local[a]), int(ctx.rec_acc_idx[b]))
                for a, b in zip(di.tolist(), ai.tolist())
            )
        for local, rj in pair_iter:
            li = int(ctx.lig_heavy_indices[local])
            dpos = coords[li]
            apos = rec_heavy[rj]
            best_lin = 0.0
            best_cos2 = 0.0
            any_geom = False
            for hidx in ctx.lig_donor_hs[local]:
                hpos = coords[hidx]
                ha = float(np.linalg.norm(apos - hpos))
                if ha > 2.6:
                    continue
                v1 = dpos - hpos
                v2 = apos - hpos
                n1 = float(np.linalg.norm(v1))
                n2 = float(np.linalg.norm(v2))
                if n1 < 1e-9 or n2 < 1e-9:
                    continue
                cos_ang = max(-1.0, min(1.0, float(np.dot(v1, v2) / (n1 * n2))))
                w_lin = max(0.0, min(1.0, (-cos_ang - 0.5) / 0.5))
                w_cos2 = cos_ang * cos_ang
                if w_lin > best_lin:
                    best_lin = w_lin
                if w_cos2 > best_cos2:
                    best_cos2 = w_cos2
                any_geom = True
            if any_geom:
                key = (local, rj)
                if best_lin > 0.0:
                    satisfied.add(local)
                directed_cos2[key] = max(directed_cos2.get(key, 0.0), best_cos2)
    # receptor donor -> ligand acceptor (virtual D-H proxy)
    if lig_acc_local.size and ctx.rec_don_idx.size:
        if crop_rec_idx is not None and crop_r2_lr is not None:
            don_local_pos = np.nonzero(ctx.rec_donor_mask[crop_rec_idx])[0]
            if don_local_pos.size:
                sub_r2 = crop_r2_lr[np.ix_(lig_acc_local, don_local_pos)]
                ai, ri = np.nonzero(sub_r2 <= hb_cut2)
                pair_iter_r = (
                    (int(crop_rec_idx[don_local_pos[a]]), int(lig_acc_local[b]))
                    for b, a in zip(ai.tolist(), ri.tolist())
                )
            else:
                pair_iter_r = ()
        else:
            lig_a_xyz = lig_heavy_coords[lig_acc_local]
            rec_don_xyz = rec_heavy[ctx.rec_don_idx]
            diff = rec_don_xyz[:, None, :] - lig_a_xyz[None, :, :]
            dmat = np.sqrt(np.einsum("ijk,ijk->ij", diff, diff))
            ri, ai = np.nonzero(dmat <= 3.5)
            pair_iter_r = (
                (int(ctx.rec_don_idx[a]), int(lig_acc_local[b]))
                for a, b in zip(ri.tolist(), ai.tolist())
            )
        for rj, local in pair_iter_r:
            li = int(ctx.lig_heavy_indices[local])
            apos = coords[li]
            dpos = rec_heavy[rj]
            direction = ctx.rec_donor_dirs[rj]
            if float(np.linalg.norm(direction)) < 1e-6:
                continue
            hpos = dpos + direction
            ha = float(np.linalg.norm(apos - hpos))
            if ha > 2.6:
                continue
            v = apos - dpos
            n = float(np.linalg.norm(v))
            if n < 1e-9:
                continue
            dot = max(-1.0, min(1.0, float(np.dot(direction, v / n))))
            w_lin = max(0.0, min(1.0, (dot - 0.5) / 0.5))
            w_cos2 = dot * dot
            key = (local, rj)
            if w_lin > 0.0:
                satisfied.add(local)
            directed_cos2[key] = max(directed_cos2.get(key, 0.0), w_cos2)
    directional_strength = float(sum(max(0.0, v) for v in directed_cos2.values()))
    buried_unsat = 0
    for local in ctx.lig_polar_local.tolist():
        if int(contact5_counts[local]) >= 8 and local not in satisfied:
            buried_unsat += 1
    return directional_strength, buried_unsat


def compute_pose_raw_features(
    ctx: R2ComplexContext,
    coordinates: Any,
    score_terms: Mapping[str, Any],
) -> dict[str, float]:
    """Compute the 22 raw physical features plus raw MMFF single-point energy."""
    import betelgeuze_engine_v2_native as native

    coords = np.ascontiguousarray(coordinates, dtype=np.float64)
    if coords.shape != (ctx.n_lig_total, 3):
        raise ValueError(
            f"pose coordinates shape {coords.shape} does not match ligand atoms {(ctx.n_lig_total, 3)}"
        )
    lig_heavy_coords = np.ascontiguousarray(
        coords[ctx.lig_heavy_indices], dtype=np.float64
    )
    n_heavy = float(max(1, ctx.n_lig_heavy))
    feats: dict[str, float] = {}
    for key in SCORER_V2_TERM_KEYS:
        value = float(score_terms.get(key, 0.0) or 0.0)
        feats[f"scorer_v2_{key}"] = value
    # 16..23: Rust native shell contact counts / N_heavy
    shell_counts = np.asarray(
        native.compute_rescorer_r2_shell_features(
            lig_heavy_coords,
            ctx.lig_shell_radii,
            ctx.lig_heavy_flags,
            ctx.rec_heavy_coords,
            ctx.rec_shell_radii,
            ctx.rec_heavy_flags,
        ),
        dtype=np.float64,
    )
    if shell_counts.shape != (SHELL_FEATURE_DIM,):
        raise ValueError("unexpected rescorer_r2 shell kernel output dimension")
    for band in range(N_SHELLS):
        feats[f"hyd_hyd_shell_{band}"] = float(shell_counts[band]) / n_heavy
    for band in range(N_SHELLS):
        feats[f"polar_attr_shell_{band}"] = float(
            shell_counts[N_SHELLS + band]
        ) / n_heavy
    # MMFF/UFF single point
    feats["mmff_sp_energy"] = _mmff_single_point(ctx, coords)
    # electrostatics epsilon(r)=4r clipped
    elec_total = _electrostatics_4r(ctx, coords)
    feats["elec_4r_clipped"] = float(max(-15.0, min(15.0, elec_total)))
    # salt bridges
    salt_count = 0
    if ctx.rec_charged_xyz.shape[0] and ctx.lig_formal_nonzero_local.size:
        lig_charged_local = ctx.lig_formal_nonzero_local
        lig_xyz = lig_heavy_coords[lig_charged_local]
        diff = lig_xyz[:, None, :] - ctx.rec_charged_xyz[None, :, :]
        dmat = np.sqrt(np.einsum("ijk,ijk->ij", diff, diff))
        close = dmat <= 4.0
        sign_product = (
            ctx.lig_heavy_formal[lig_charged_local][:, None]
            * ctx.rec_charged_sign[None, :]
        )
        salt_count = int(np.count_nonzero(close & (sign_product < 0)))
    feats["salt_bridge_count"] = float(salt_count)
    # pairwise ligand heavy x receptor heavy distances (exact +/-5.0 A bbox crop)
    r2_rec_all, _rec_polar_all = ctx._get_rec_heavy_arrays()
    lo5 = lig_heavy_coords.min(axis=0) - 5.0
    hi5 = lig_heavy_coords.max(axis=0) + 5.0
    rec_box_mask = (
        (ctx.rec_heavy_coords[:, 0] >= lo5[0])
        & (ctx.rec_heavy_coords[:, 0] <= hi5[0])
        & (ctx.rec_heavy_coords[:, 1] >= lo5[1])
        & (ctx.rec_heavy_coords[:, 1] <= hi5[1])
        & (ctx.rec_heavy_coords[:, 2] >= lo5[2])
        & (ctx.rec_heavy_coords[:, 2] <= hi5[2])
    )
    crop_rec_idx = np.nonzero(rec_box_mask)[0]
    if crop_rec_idx.size:
        rec_crop_xyz = ctx.rec_heavy_coords[crop_rec_idx]
        l2 = np.einsum("ij,ij->i", lig_heavy_coords, lig_heavy_coords)
        r2_crop = r2_rec_all[crop_rec_idx]
        r2_lr = l2[:, None] + r2_crop[None, :] - 2.0 * (lig_heavy_coords @ rec_crop_xyz.T)
        r2_lr = np.maximum(r2_lr, 0.0)
        contact45_per_atom = np.sum(r2_lr <= 4.5 * 4.5, axis=1)
        contact5_counts = np.sum(r2_lr <= 5.0 * 5.0, axis=1)
    else:
        r2_lr = np.zeros((ctx.n_lig_heavy, 0), dtype=np.float64)
        contact45_per_atom = np.zeros((ctx.n_lig_heavy,), dtype=np.int64)
        contact5_counts = np.zeros((ctx.n_lig_heavy,), dtype=np.int64)
    feats["buried_lig_heavy_fraction"] = float(
        np.count_nonzero(contact45_per_atom >= 1)
    ) / n_heavy
    # directional H-bond strength + buried unsatisfied polar fraction
    hb_strength, buried_unsat = _directional_hbond_and_buried(
        ctx,
        coords,
        lig_heavy_coords,
        contact5_counts,
        crop_rec_idx=crop_rec_idx,
        crop_r2_lr=r2_lr,
    )
    feats["directional_hbond_strength"] = hb_strength
    feats["buried_unsatisfied_polar_frac"] = float(buried_unsat) / float(
        max(1, ctx.n_lig_polar_sites)
    )
    # aromatic ring interactions (T-shaped only)
    lig_ring_geoms = []
    for ring in ctx.lig_aromatic_rings:
        coords_r = coords[np.asarray(ring, dtype=np.int64)]
        c, n = _ring_geom(coords_r)
        lig_ring_geoms.append((c, n))
    pi_tshape = 0
    for c_l, n_l in lig_ring_geoms:
        for rr in ctx.rec_aromatic_rings:
            cd = float(np.linalg.norm(c_l - rr["centroid"]))
            if cd > 5.0:
                continue
            dot = abs(float(np.dot(n_l, rr["normal"])))
            dot = max(0.0, min(1.0, dot))
            ang = math.degrees(math.acos(dot))
            if ang >= 60.0:
                pi_tshape += 1
    feats["pi_pi_tshape_count"] = float(pi_tshape)
    # halogen bonds (exact subset of +/-5.0 A bbox crop since halogen cutoff is 3.5 A)
    halogen_count = 0
    if ctx.lig_halogen_carbon and crop_rec_idx.size:
        crop_polar_idx = crop_rec_idx[ctx.rec_heavy_polar_mask[crop_rec_idx]]
        if crop_polar_idx.size:
            rec_polar_xyz = ctx.rec_heavy_coords[crop_polar_idx]
            for hal_idx, c_idx in ctx.lig_halogen_carbon:
                xpos = coords[hal_idx]
                cpos = coords[c_idx]
                v_xa = rec_polar_xyz - xpos
                dist2 = np.einsum("ij,ij->i", v_xa, v_xa)
                sel = np.nonzero(dist2 <= 3.5 * 3.5)[0]
                if not sel.size:
                    continue
                v1 = cpos - xpos
                n1 = float(np.linalg.norm(v1))
                if n1 < 1e-9:
                    continue
                for k in sel.tolist():
                    v2 = v_xa[k]
                    n2 = math.sqrt(float(dist2[k]))
                    if n2 < 1e-9:
                        continue
                    cos_ang = max(
                        -1.0, min(1.0, float(np.dot(v1, v2) / (n1 * n2)))
                    )
                    ang = math.degrees(math.acos(cos_ang))
                    if ang >= 140.0:
                        halogen_count += 1
    feats["halogen_bond_count"] = float(halogen_count)
    # internal repulsive-only energy
    feats["E_int_repulsive_only"] = _internal_repulsive_only(ctx, coords)
    return feats


# ---------------------------------------------------------------------------
# Within-complex normalization (pool median / pool min only)
# ---------------------------------------------------------------------------
def normalize_complex_features(
    raw_feature_dicts: Sequence[Mapping[str, float]],
    valid_flags: Sequence[bool] | None = None,
) -> np.ndarray:
    """Build the normalized 23-feature matrix for one complex.

    - mmff_sp_rel_log1p / mmff_sp_rel_cap15: valid-pool minimum relative strain
      (already relative; NOT median-subtracted again).
    - every other feature: valid-pool median subtraction only.
    - no variance / standard-deviation division anywhere.
    """
    n = len(raw_feature_dicts)
    if n == 0:
        return np.zeros((0, N_FEATURES), dtype=np.float64)
    if valid_flags is None:
        pool = list(range(n))
    else:
        pool = [i for i in range(n) if bool(valid_flags[i])]
        if not pool:
            pool = list(range(n))
    mat = np.full((n, N_FEATURES), np.nan, dtype=np.float64)
    # scorer_v2 terms, directional, etc.
    for j, name in enumerate(FEATURE_NAMES):
        if name.startswith("mmff_sp_rel_"):
            continue
        if name in ("hyd_hyd_shell_0", "hyd_hyd_shell_1", "hyd_hyd_shell_2", "hyd_hyd_shell_3",
                    "polar_attr_shell_0", "polar_attr_shell_1", "polar_attr_shell_2", "polar_attr_shell_3"):
            key = name
        else:
            key = name
        for i, row in enumerate(raw_feature_dicts):
            if key in row:
                value = row.get(key)
            elif key == "mmff_sp_rel_log1p":
                value = None
            else:
                value = row.get(key, 0.0)
            if value is None or not math.isfinite(float(value)):
                mat[i, j] = 0.0
            else:
                mat[i, j] = float(value)
    # pool-median subtract every non-mmff feature
    for j, name in enumerate(FEATURE_NAMES):
        if name in MMFF_REL_FEATURES:
            continue
        med = float(np.median(mat[pool, j]))
        mat[:, j] = mat[:, j] - med
    # pool-min relative MMFF strain transform
    mmff_vals = np.array(
        [float(d.get("mmff_sp_energy", float("nan"))) for d in raw_feature_dicts],
        dtype=np.float64,
    )
    finite_all = np.isfinite(mmff_vals)
    pool_finite = [i for i in pool if finite_all[i]]
    if pool_finite:
        fill = float(np.mean(mmff_vals[pool_finite]))
    elif np.any(finite_all):
        fill = float(np.mean(mmff_vals[finite_all]))
    else:
        fill = 0.0
    filled = np.where(finite_all, mmff_vals, fill)
    pool_vals = filled[pool]
    vmin = float(np.min(pool_vals)) if pool_vals.size else 0.0
    rel = np.maximum(0.0, filled - vmin)
    log1p_col = FEATURE_INDEX["mmff_sp_rel_log1p"]
    cap15_col = FEATURE_INDEX["mmff_sp_rel_cap15"]
    mat[:, log1p_col] = np.log1p(rel)
    mat[:, cap15_col] = np.minimum(rel, 15.0)
    if not np.all(np.isfinite(mat)):
        mat = np.nan_to_num(mat, nan=0.0, posinf=0.0, neginf=0.0)
    return mat


# ---------------------------------------------------------------------------
# Pure NumPy / Python inference models
# ---------------------------------------------------------------------------
class LinearRescorerR2:
    """Sign-constrained L2 listwise-softmax linear residual model."""

    def __init__(
        self,
        feature_names: Sequence[str],
        weights: Sequence[float],
        intercept: float = 0.0,
        sign_constraints: Sequence[int] | None = None,
    ) -> None:
        self.feature_names = tuple(feature_names)
        if self.feature_names != FEATURE_NAMES:
            raise ValueError("feature_names do not match the frozen 23-feature contract")
        self.weights = np.asarray(weights, dtype=np.float64)
        self.intercept = float(intercept)
        self.sign_constraints = tuple(
            SIGN_CONSTRAINTS if sign_constraints is None else sign_constraints
        )
        validate_sign_constraints(self.weights, self.sign_constraints)

    def predict(self, features: np.ndarray) -> np.ndarray:
        x = np.asarray(features, dtype=np.float64)
        if x.ndim == 1:
            x = x[None, :]
        if x.shape[1] != N_FEATURES:
            raise ValueError(f"expected {N_FEATURES} features, got {x.shape[1]}")
        return self.intercept + x @ self.weights

    @classmethod
    def from_json(cls, path: str | Path) -> "LinearRescorerR2":
        return cls.from_payload(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "LinearRescorerR2":
        return cls(
            payload["feature_names"],
            payload["weights"],
            float(payload.get("intercept", 0.0)),
            payload.get("sign_constraints"),
        )


def validate_sign_constraints(
    weights: Sequence[float], sign_constraints: Sequence[int], tol: float = 1.0e-12
) -> None:
    if len(weights) != len(sign_constraints):
        raise ValueError("weights and sign_constraints length mismatch")
    for name, weight, sign in zip(FEATURE_NAMES, weights, sign_constraints):
        w = float(weight)
        if not math.isfinite(w):
            raise ValueError(f"non-finite weight for {name}")
        if sign == 1 and w < -tol:
            raise ValueError(f"sign constraint violation (+1): {name}={w}")
        if sign == -1 and w > tol:
            raise ValueError(f"sign constraint violation (-1): {name}={w}")


class GBDTRescorerR2:
    """Dependency-free shallow-tree ensemble evaluator (LightGBM JSON serialized)."""

    def __init__(self, payload: Mapping[str, Any]) -> None:
        self.feature_names = tuple(payload["feature_names"])
        if self.feature_names != FEATURE_NAMES:
            raise ValueError("GBDT feature_names do not match the 23-feature contract")
        self.monotone_constraints = tuple(
            int(v) for v in payload.get("monotone_constraints", SIGN_CONSTRAINTS)
        )
        if self.monotone_constraints != SIGN_CONSTRAINTS:
            raise ValueError("GBDT monotone constraints do not match the frozen contract")
        self.members: list[dict[str, Any]] = []
        max_depth = 0
        for member in payload["members"]:
            trees = []
            for tree in member["trees"]:
                depth = int(
                    tree.get(
                        "depth",
                        len([v for v in tree["feature"] if int(v) < 0]),
                    )
                )
                max_depth = max(max_depth, depth)
                trees.append(
                    {
                        "feature": np.asarray(tree["feature"], dtype=np.int64),
                        "threshold": np.asarray(tree["threshold"], dtype=np.float64),
                        "left": np.asarray(tree["left"], dtype=np.int64),
                        "right": np.asarray(tree["right"], dtype=np.int64),
                        "value": np.asarray(tree["value"], dtype=np.float64),
                        "root": int(tree.get("root", 0)),
                    }
                )
            self.members.append(
                {
                    "seed": member.get("seed"),
                    "trees": trees,
                    "weight": float(member.get("weight", 1.0)),
                }
            )
        if not self.members:
            raise ValueError("GBDT ensemble has no members")
        # Flatten all trees into global arrays (weighted by ensemble member
        # weights) so inference is a vectorized NumPy traversal over all poses.
        roots: list[int] = []
        feature: list[int] = []
        threshold: list[float] = []
        left: list[int] = []
        right: list[int] = []
        value: list[float] = []
        total_w = sum(m["weight"] for m in self.members)
        if total_w <= 0:
            raise ValueError("GBDT ensemble member weights must sum > 0")
        for member in self.members:
            w = member["weight"] / total_w
            for tree in member["trees"]:
                offset = len(feature)
                roots.append(offset + int(tree["root"]))
                f = tree["feature"].tolist()
                l = tree["left"].tolist()
                r = tree["right"].tolist()
                v = tree["value"].tolist()
                feature.extend(int(x) for x in f)
                threshold.extend(tree["threshold"].tolist())
                left.extend(int(x) + offset if int(x) >= 0 else -1 for x in l)
                right.extend(int(x) + offset if int(x) >= 0 else -1 for x in r)
                value.extend(float(x) * w for x in v)
        self._roots = np.asarray(roots, dtype=np.int64)
        self._feature = np.asarray(feature, dtype=np.int64)
        self._threshold = np.asarray(threshold, dtype=np.float64)
        self._left = np.asarray(left, dtype=np.int64)
        self._right = np.asarray(right, dtype=np.int64)
        self._value = np.asarray(value, dtype=np.float64)
        self._max_depth = max_depth

    @staticmethod
    def _eval_tree(tree: Mapping[str, Any], x: np.ndarray) -> float:
        feature = tree["feature"]
        threshold = tree["threshold"]
        left = tree["left"]
        right = tree["right"]
        value = tree["value"]
        node = int(tree["root"])
        while feature[node] >= 0:
            if x[int(feature[node])] <= threshold[node]:
                node = int(left[node])
            else:
                node = int(right[node])
        return float(value[node])

    def predict(self, features: np.ndarray) -> np.ndarray:
        x = np.asarray(features, dtype=np.float64)
        if x.ndim == 1:
            x = x[None, :]
        if x.shape[1] != N_FEATURES:
            raise ValueError(f"expected {N_FEATURES} features, got {x.shape[1]}")
        n = x.shape[0]
        if n == 0:
            return np.zeros(0, dtype=np.float64)
        nodes = np.broadcast_to(
            self._roots, (n, self._roots.size)
        ).astype(np.int64, copy=True)
        row_idx = np.arange(n, dtype=np.int64)[:, None]
        for _ in range(self._max_depth + 1):
            feat = self._feature[nodes]
            active = feat >= 0
            if not np.any(active):
                break
            feat_safe = np.where(active, feat, 0)
            xv = x[row_idx, feat_safe]
            go_left = xv <= self._threshold[nodes]
            child = np.where(go_left, self._left[nodes], self._right[nodes])
            nodes = np.where(active, child, nodes)
        return self._value[nodes].sum(axis=1)

    @classmethod
    def from_json(cls, path: str | Path) -> "GBDTRescorerR2":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "GBDTRescorerR2":
        return cls(payload)


def load_default_rescorer_r2_model() -> LinearRescorerR2:
    """Load the officially bundled v0.4.0-alpha 23-parameter 4R-Linear model."""
    return LinearRescorerR2.from_json(DEFAULT_RESCORER_R2_MODEL_PATH)


def load_rescorer_r2_model(model: Any) -> Any | None:
    """Load a frozen linear or GBDT R2 model from path/payload/object or 'default'."""
    if model is None:
        return None
    if isinstance(model, str) and model in {"default", "bundled", "4R-Linear", "v0.4.0-alpha"}:
        return load_default_rescorer_r2_model()
    if isinstance(model, (str, Path)):
        payload = json.loads(Path(model).read_text(encoding="utf-8"))
    elif isinstance(model, Mapping):
        payload = model
    else:
        if not hasattr(model, "predict"):
            raise ValueError("rescorer_r2_model must be path, payload, or predictor")
        return model
    kind = str(payload.get("model_type", "linear_r2"))
    if kind in ("linear", "linear_r2", "4R-Linear"):
        return LinearRescorerR2.from_payload(payload)
    if kind in ("gbdt", "gbdt_r2", "4R-GBDT"):
        return GBDTRescorerR2.from_payload(payload)
    raise ValueError(f"unsupported rescorer_r2 model_type: {kind!r}")


__all__ = [
    "DEFAULT_RESCORER_R2_MODEL_PATH",
    "FEATURE_NAMES",
    "FEATURE_INDEX",
    "N_FEATURES",
    "SIGN_CONSTRAINTS",
    "SIGN_BY_NAME",
    "FORBIDDEN_FEATURE_NAMES",
    "MEDIAN_CENTERED_FEATURES",
    "MMFF_REL_FEATURES",
    "SHELL_EDGES",
    "R2ComplexContext",
    "compute_pose_raw_features",
    "normalize_complex_features",
    "LinearRescorerR2",
    "GBDTRescorerR2",
    "validate_sign_constraints",
    "load_default_rescorer_r2_model",
    "load_rescorer_r2_model",
]
