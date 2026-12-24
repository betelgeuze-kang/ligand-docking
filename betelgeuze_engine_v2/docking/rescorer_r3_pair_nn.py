"""Round 3 low-parameter SE(3)-invariant 3D pairwise residual potential (DeltaE_pair_NN).

E_final(X,R) = E_v0.4.0(X,R) + alpha_max * tanh(DeltaE_pair_NN(X,R)/alpha_max),
alpha_max = 5.0 kcal/mol.

- Per-pair features over all receptor-ligand heavy-atom pairs with r_ij <= 6.0 A:
  discrete ligand/receptor atom-type embeddings, 16 Gaussian RBF distance bases
  multiplied by a smooth cosine cutoff envelope fc(r), surface-distance offset
  s_ij = r_ij - (vdw_i + vdw_j), electrostatic proxy q_i q_j/(r^2+1), and five
  SE(3)-invariant directional features (2 H-bond D-H...A cosines + 3 aromatic
  plane/centroid normal cosines).
- Shared-weight pair MLP (Linear(d_in->64) -> SiLU -> Linear(64->32) -> SiLU ->
  Linear(32->1)), multiplied by fc(r) and summed over pairs.
- Pure NumPy inference (no torch runtime dependency); weights serialized as JSON.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from betelgeuze_engine_v2.docking.rescorer_r2 import (
    FLAG_ACCEPTOR,
    FLAG_AROMATIC,
    FLAG_DONOR,
    FLAG_HALOGEN,
    FLAG_HYDROPHOBIC,
    FLAG_METAL,
    FLAG_NEGATIVE,
    FLAG_POSITIVE,
    FLAG_SULFUR,
    R2ComplexContext,
    _ligand_donor_dirs,
    _ring_geom,
)

DEFAULT_RESCORER_R3_MODEL_PATH: Path = Path(__file__).with_name(
    "rescorer_r3_pair_nn_ensemble.json"
)

PAIR_K_RBF = 16
PAIR_RBF_CENTER_MIN = 1.5
PAIR_RBF_CENTER_MAX = 6.0
PAIR_RBF_SIGMA = 0.3
PAIR_CUTOFF = 6.0
PAIR_N_DIR = 5
PAIR_N_GEOM_FEATURES = PAIR_K_RBF + 2 + PAIR_N_DIR  # 23
ALPHA_MAX_DEFAULT = 5.0

LIG_TYPE_NAMES: tuple[str, ...] = (
    "C_hyd", "C_polar", "C_arom",
    "N_don", "N_acc", "N_pos", "N_arom",
    "O_don", "O_acc", "O_neg",
    "S", "P", "Halogen", "Other",
)
REC_TYPE_NAMES: tuple[str, ...] = LIG_TYPE_NAMES + ("Metal",)
N_LIG_TYPES = len(LIG_TYPE_NAMES)
N_REC_TYPES = len(REC_TYPE_NAMES)
LIG_TYPE_INDEX = {name: i for i, name in enumerate(LIG_TYPE_NAMES)}
REC_TYPE_INDEX = {name: i for i, name in enumerate(REC_TYPE_NAMES)}

RBF_CENTERS = np.linspace(PAIR_RBF_CENTER_MIN, PAIR_RBF_CENTER_MAX, PAIR_K_RBF, dtype=np.float64)
RBF_SIGMA = PAIR_RBF_SIGMA

_HALOGENS = frozenset({"F", "CL", "BR", "I"})
_METALS = frozenset({"ZN", "MG", "FE", "MN", "CA", "CU", "NA", "K", "CO", "NI", "CD", "HG"})
_POLAR_NEIGHBORS = frozenset({"N", "O", "S", "P", "F", "CL", "BR", "I"})


def _has(flags: int, bit: int) -> bool:
    return (int(flags) & int(bit)) != 0


def classify_ligand_atom(element: str, flags: int, formal: int, polar_neighbor: bool) -> int:
    el = str(element).upper()
    if el in _HALOGENS:
        return LIG_TYPE_INDEX["Halogen"]
    if el == "S":
        return LIG_TYPE_INDEX["S"]
    if el == "P":
        return LIG_TYPE_INDEX["P"]
    if el == "C":
        if _has(flags, FLAG_AROMATIC):
            return LIG_TYPE_INDEX["C_arom"]
        if polar_neighbor:
            return LIG_TYPE_INDEX["C_polar"]
        return LIG_TYPE_INDEX["C_hyd"]
    if el == "N":
        if formal > 0:
            return LIG_TYPE_INDEX["N_pos"]
        if _has(flags, FLAG_AROMATIC):
            return LIG_TYPE_INDEX["N_arom"]
        if _has(flags, FLAG_DONOR):
            return LIG_TYPE_INDEX["N_don"]
        if _has(flags, FLAG_ACCEPTOR):
            return LIG_TYPE_INDEX["N_acc"]
        return LIG_TYPE_INDEX["Other"]
    if el == "O":
        if formal < 0:
            return LIG_TYPE_INDEX["O_neg"]
        if _has(flags, FLAG_DONOR):
            return LIG_TYPE_INDEX["O_don"]
        if _has(flags, FLAG_ACCEPTOR):
            return LIG_TYPE_INDEX["O_acc"]
        return LIG_TYPE_INDEX["Other"]
    return LIG_TYPE_INDEX["Other"]


def classify_receptor_atom(element: str, flags: int, formal: int, polar_neighbor: bool) -> int:
    el = str(element).upper()
    if _has(flags, FLAG_METAL) or el in _METALS:
        return REC_TYPE_INDEX["Metal"]
    idx = classify_ligand_atom(el, flags, formal, polar_neighbor)
    return idx


@dataclass
class PairNNComplexContext:
    n_lig_heavy: int
    lig_types: np.ndarray
    lig_vdw: np.ndarray
    lig_formal: np.ndarray
    lig_donor: np.ndarray
    lig_acceptor: np.ndarray
    lig_aromatic: np.ndarray
    lig_full_indices: np.ndarray
    lig_ring_defs: tuple[tuple[int, ...], ...]
    lig_ring_local: tuple[tuple[int, ...], ...]
    rec_coords: np.ndarray
    rec_types: np.ndarray
    rec_vdw: np.ndarray
    rec_formal: np.ndarray
    rec_donor: np.ndarray
    rec_acceptor: np.ndarray
    rec_aromatic: np.ndarray
    rec_ring_normals: np.ndarray
    rec_ring_centers: np.ndarray
    rec_donor_dirs: np.ndarray


def build_pair_context(ctx: R2ComplexContext) -> PairNNComplexContext:
    """Derive static ligand/receptor typing + geometry arrays from R2ComplexContext."""
    n_l = int(ctx.n_lig_heavy)
    lig_full = np.asarray(ctx.lig_heavy_indices, dtype=np.int64)
    lig_atoms = ctx.ligand.atoms
    lig_bonds = ctx.ligand.bonds
    # adjacency on full ligand atom indices
    adj: dict[int, list[int]] = {}
    for b in lig_bonds:
        i, j = int(b.atom_i), int(b.atom_j)
        adj.setdefault(i, []).append(j)
        adj.setdefault(j, []).append(i)
    lig_elems = ctx.ligand_elements
    lig_types = np.zeros(n_l, dtype=np.int64)
    for hi, full in enumerate(lig_full.tolist()):
        el = str(lig_elems[full]).upper()
        flags = int(ctx.lig_heavy_flags[hi])
        formal = int(ctx.lig_heavy_formal[hi])
        polar_nb = any(
            str(lig_elems[int(nb)]).upper() in _POLAR_NEIGHBORS
            for nb in adj.get(full, ())
            if str(lig_elems[int(nb)]).upper() not in {"H", "D"}
        )
        lig_types[hi] = classify_ligand_atom(el, flags, formal, polar_nb)
    lig_vdw = np.ascontiguousarray(ctx.lig_shell_radii, dtype=np.float64)
    lig_formal = np.ascontiguousarray(ctx.lig_heavy_formal, dtype=np.float64)
    lig_donor = np.asarray([
        1 if _has(int(ctx.lig_heavy_flags[i]), FLAG_DONOR) else 0 for i in range(n_l)
    ], dtype=np.int64)
    lig_acceptor = np.asarray([
        1 if _has(int(ctx.lig_heavy_flags[i]), FLAG_ACCEPTOR) else 0 for i in range(n_l)
    ], dtype=np.int64)
    lig_aromatic = np.asarray([
        1 if _has(int(ctx.lig_heavy_flags[i]), FLAG_AROMATIC) else 0 for i in range(n_l)
    ], dtype=np.int64)
    local_of_full = {int(f): hi for hi, f in enumerate(lig_full.tolist())}
    lig_ring_defs = []
    lig_ring_local = []
    for ring in ctx.lig_aromatic_rings:
        idxs = tuple(int(x) for x in ring)
        loc = tuple(local_of_full[x] for x in idxs if x in local_of_full)
        if len(loc) >= 3:
            lig_ring_defs.append(idxs)
            lig_ring_local.append(loc)
    # receptor static arrays
    n_r = int(ctx.rec_heavy_coords.shape[0])
    rec_full = [int(x) for x in ctx.typing.rec_heavy_indices]
    rec_elems = ctx.receptor_elements
    rec_types = np.zeros(n_r, dtype=np.int64)
    rec_formal = np.zeros(n_r, dtype=np.float64)
    rec_donor = np.zeros(n_r, dtype=np.int64)
    rec_acceptor = np.zeros(n_r, dtype=np.int64)
    rec_aromatic = np.zeros(n_r, dtype=np.int64)
    local_of_rec_full = {f: r for r, f in enumerate(rec_full)}
    # receptor adjacency from receptor.bonds (full receptor atom indices)
    rec_adj: dict[int, list[int]] = {}
    for b in ctx.receptor.bonds:
        i, j = int(b.atom_i), int(b.atom_j)
        rec_adj.setdefault(i, []).append(j)
        rec_adj.setdefault(j, []).append(i)
    for r in range(n_r):
        full = rec_full[r]
        el = str(rec_elems[full]).upper()
        flags = int(ctx.rec_heavy_flags[r])
        formal = 1 if _has(flags, FLAG_POSITIVE) else (-1 if _has(flags, FLAG_NEGATIVE) else 0)
        polar_nb = any(
            str(rec_elems[int(nb)]).upper() in _POLAR_NEIGHBORS
            for nb in rec_adj.get(full, ())
            if str(rec_elems[int(nb)]).upper() not in {"H", "D"}
        )
        rec_types[r] = classify_receptor_atom(el, flags, formal, polar_nb)
        rec_formal[r] = float(formal)
        rec_donor[r] = 1 if _has(flags, FLAG_DONOR) else 0
        rec_acceptor[r] = 1 if _has(flags, FLAG_ACCEPTOR) else 0
        rec_aromatic[r] = 1 if _has(flags, FLAG_AROMATIC) else 0
    rec_ring_normals = np.zeros((n_r, 3), dtype=np.float64)
    rec_ring_centers = np.zeros((n_r, 3), dtype=np.float64)
    for ring in ctx.rec_aromatic_rings:
        normal = np.asarray(ring["normal"], dtype=np.float64)
        center = np.asarray(ring["centroid"], dtype=np.float64)
        for full in ring["atom_indices"]:
            r = local_of_rec_full.get(int(full))
            if r is not None:
                rec_ring_normals[r] = normal
                rec_ring_centers[r] = center
    return PairNNComplexContext(
        n_lig_heavy=n_l,
        lig_types=np.ascontiguousarray(lig_types),
        lig_vdw=np.ascontiguousarray(lig_vdw),
        lig_formal=np.ascontiguousarray(lig_formal),
        lig_donor=np.ascontiguousarray(lig_donor),
        lig_acceptor=np.ascontiguousarray(lig_acceptor),
        lig_aromatic=np.ascontiguousarray(lig_aromatic),
        lig_full_indices=np.ascontiguousarray(lig_full),
        lig_ring_defs=tuple(lig_ring_defs),
        lig_ring_local=tuple(lig_ring_local),
        rec_coords=np.ascontiguousarray(ctx.rec_heavy_coords, dtype=np.float64),
        rec_types=np.ascontiguousarray(rec_types),
        rec_vdw=np.ascontiguousarray(ctx.rec_shell_radii, dtype=np.float64),
        rec_formal=np.ascontiguousarray(rec_formal),
        rec_donor=np.ascontiguousarray(rec_donor),
        rec_acceptor=np.ascontiguousarray(rec_acceptor),
        rec_aromatic=np.ascontiguousarray(rec_aromatic),
        rec_ring_normals=np.ascontiguousarray(rec_ring_normals),
        rec_ring_centers=np.ascontiguousarray(rec_ring_centers),
        rec_donor_dirs=np.ascontiguousarray(ctx.rec_donor_dirs, dtype=np.float64),
    )


def ligand_ring_geometry(
    pctx: PairNNComplexContext, coords: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    n = pctx.n_lig_heavy
    normals = np.zeros((n, 3), dtype=np.float64)
    centers = np.zeros((n, 3), dtype=np.float64)
    for defs, locals_ in zip(pctx.lig_ring_defs, pctx.lig_ring_local):
        pts = coords[np.asarray(defs, dtype=np.int64)]
        c, nrm = _ring_geom(pts)
        for loc in locals_:
            normals[loc] = nrm
            centers[loc] = c
    return normals, centers


def extract_pair_geometry(
    ctx: R2ComplexContext,
    pctx: PairNNComplexContext,
    coords: np.ndarray,
) -> dict[str, np.ndarray]:
    """Compute compact pair geometry for one ligand pose (full ligand atom coords)."""
    import betelgeuze_engine_v2_native as native

    coords = np.ascontiguousarray(coords, dtype=np.float64)
    lig_coords = np.ascontiguousarray(coords[pctx.lig_full_indices], dtype=np.float64)
    lig_ring_normals, lig_ring_centers = ligand_ring_geometry(pctx, coords)
    lig_donor_dirs = np.ascontiguousarray(_ligand_donor_dirs(ctx, coords), dtype=np.float64)
    l_types, r_types, scalars, dirs = native.compute_rescorer_r3_pair_geometry(
        lig_coords,
        pctx.lig_types,
        pctx.lig_vdw,
        pctx.lig_formal,
        pctx.lig_donor,
        pctx.lig_acceptor,
        pctx.lig_aromatic,
        lig_ring_normals,
        lig_ring_centers,
        lig_donor_dirs,
        pctx.rec_coords,
        pctx.rec_types,
        pctx.rec_vdw,
        pctx.rec_formal,
        pctx.rec_donor,
        pctx.rec_acceptor,
        pctx.rec_aromatic,
        pctx.rec_ring_normals,
        pctx.rec_ring_centers,
        pctx.rec_donor_dirs,
    )
    m = int(l_types.shape[0])
    scalars = np.asarray(scalars, dtype=np.float64).reshape(m, 4)
    dirs = np.asarray(dirs, dtype=np.float64).reshape(m, 5)
    return {
        "lig_type": np.asarray(l_types, dtype=np.int64),
        "rec_type": np.asarray(r_types, dtype=np.int64),
        "r": np.ascontiguousarray(scalars[:, 0]),
        "s": np.ascontiguousarray(scalars[:, 1]),
        "elec": np.ascontiguousarray(scalars[:, 2]),
        "fc": np.ascontiguousarray(scalars[:, 3]),
        "dirs": np.ascontiguousarray(dirs),
        "n_heavy": int(pctx.n_lig_heavy),
    }


def extract_pair_geometry_for_poses(
    ctx: R2ComplexContext,
    pctx: PairNNComplexContext,
    coords_list: Sequence[np.ndarray],
) -> list[dict[str, np.ndarray]]:
    return [extract_pair_geometry(ctx, pctx, c) for c in coords_list]


def rbf_features_from_r(r: np.ndarray, fc: np.ndarray) -> np.ndarray:
    r = np.asarray(r, dtype=np.float64)
    fc = np.asarray(fc, dtype=np.float64)
    d = (r[:, None] - RBF_CENTERS[None, :]) / RBF_SIGMA
    return np.exp(-0.5 * d * d) * fc[:, None]


def geometry_to_features(geom: Mapping[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (feat[M,23], fc[M], lig_type[M], rec_type[M])."""
    r = np.asarray(geom["r"], dtype=np.float64)
    fc = np.asarray(geom["fc"], dtype=np.float64)
    rbf = rbf_features_from_r(r, fc)
    s = np.asarray(geom["s"], dtype=np.float64)[:, None]
    elec = np.asarray(geom["elec"], dtype=np.float64)[:, None]
    dirs = np.asarray(geom["dirs"], dtype=np.float64)
    feat = np.concatenate([rbf, s, elec, dirs], axis=1)
    return feat, fc, np.asarray(geom["lig_type"], dtype=np.int64), np.asarray(geom["rec_type"], dtype=np.int64)


def _silu(x: np.ndarray) -> np.ndarray:
    z = np.clip(x, -40.0, 40.0)
    with np.errstate(over="ignore", invalid="ignore"):
        return x / (1.0 + np.exp(-z))


def _softplus(x: np.ndarray) -> np.ndarray:
    return np.log1p(np.exp(-np.abs(x))) + np.maximum(x, 0.0)


def bounded_residual(delta: np.ndarray, alpha_max: float = ALPHA_MAX_DEFAULT) -> np.ndarray:
    delta = np.asarray(delta, dtype=np.float64)
    a = float(alpha_max)
    return a * np.tanh(delta / a)


@dataclass
class PairNNMember:
    seed: int
    lig_emb: np.ndarray  # (N_LIG_TYPES, d_emb)
    rec_emb: np.ndarray  # (N_REC_TYPES, d_emb)
    w1: np.ndarray
    b1: np.ndarray
    w2: np.ndarray
    b2: np.ndarray
    w3: np.ndarray
    b3: np.ndarray
    d_emb: int
    hidden: tuple[int, int]

    @property
    def n_params(self) -> int:
        return int(
            self.lig_emb.size + self.rec_emb.size + self.w1.size + self.b1.size
            + self.w2.size + self.b2.size + self.w3.size + self.b3.size
        )

    def prepare_folded(self) -> None:
        d = self.d_emb
        self.lig_proj = np.ascontiguousarray(
            self.lig_emb @ self.w1[:, :d].T, dtype=np.float32
        )
        self.rec_proj = np.ascontiguousarray(
            self.rec_emb @ self.w1[:, d:2 * d].T, dtype=np.float32
        )
        self.w1_feat = np.ascontiguousarray(self.w1[:, 2 * d:], dtype=np.float32)
        self.w1_feat_t = np.ascontiguousarray(self.w1_feat.T, dtype=np.float32)
        self.w2_t = np.ascontiguousarray(self.w2.T, dtype=np.float32)
        self.w3_t = np.ascontiguousarray(self.w3.T, dtype=np.float32)

    def forward_pairs(
        self,
        feat_norm: np.ndarray,
        fc: np.ndarray,
        lig_type: np.ndarray,
        rec_type: np.ndarray,
    ) -> np.ndarray:
        """Return per-pair scalar contribution (already multiplied by fc)."""
        m = feat_norm.shape[0]
        if m == 0:
            return np.zeros((0,), dtype=np.float32)
        if not hasattr(self, "lig_proj"):
            self.prepare_folded()
        z = self.lig_proj[lig_type] + self.rec_proj[rec_type]
        z += feat_norm @ self.w1_feat_t
        z += self.b1
        h1 = _silu(z)
        h2 = _silu(h1 @ self.w2_t + self.b2)
        out = h2 @ self.w3_t + self.b3
        return out[:, 0] * fc


def _member_from_payload(m: Mapping[str, Any]) -> PairNNMember:
    mem = PairNNMember(
        seed=int(m.get("seed", 0)),
        lig_emb=np.asarray(m["lig_emb"], dtype=np.float32),
        rec_emb=np.asarray(m["rec_emb"], dtype=np.float32),
        w1=np.asarray(m["w1"], dtype=np.float32),
        b1=np.asarray(m["b1"], dtype=np.float32),
        w2=np.asarray(m["w2"], dtype=np.float32),
        b2=np.asarray(m["b2"], dtype=np.float32),
        w3=np.asarray(m["w3"], dtype=np.float32),
        b3=np.asarray(m["b3"], dtype=np.float32),
        d_emb=int(m["d_emb"]),
        hidden=tuple(int(x) for x in m["hidden"]),
    )
    mem.prepare_folded()
    return mem


class PairNNRescorerR3:
    """Pure NumPy 3-seed ensemble inference for the R3 pairwise residual potential."""

    def __init__(self, payload: Mapping[str, Any]):
        self.payload = dict(payload)
        arch = payload.get("architecture", {})
        self.d_emb = int(arch.get("d_emb", 8))
        self.hidden = tuple(int(x) for x in arch.get("hidden", (64, 32)))
        self.d_in = int(arch.get("d_in", 2 * self.d_emb + PAIR_N_GEOM_FEATURES))
        self.alpha_max = float(arch.get("alpha_max", ALPHA_MAX_DEFAULT))
        self.normalization = str(arch.get("normalization", "sqrt_n_heavy"))
        self.rbf_centers = np.asarray(
            arch.get("rbf_centers", RBF_CENTERS.tolist()), dtype=np.float32
        )
        self.rbf_sigma = np.float32(arch.get("rbf_sigma", RBF_SIGMA))
        self.cutoff = float(arch.get("cutoff", PAIR_CUTOFF))
        self.members = [_member_from_payload(m) for m in payload["members"]]
        self.n_members = len(self.members)
        # Packed contiguous float32 weight arrays for the native Rust fast path.
        self._packed_ok = bool(self.members) and all(
            m.w1.shape[0] == self.hidden[0] and m.w2.shape[0] == self.hidden[1]
            for m in self.members
        )
        if self._packed_ok:
            self._lig_emb_all = np.ascontiguousarray(
                np.concatenate([m.lig_emb for m in self.members], axis=0), dtype=np.float32
            ).ravel()
            self._rec_emb_all = np.ascontiguousarray(
                np.concatenate([m.rec_emb for m in self.members], axis=0), dtype=np.float32
            ).ravel()
            self._w1_all = np.ascontiguousarray(
                np.stack([m.w1 for m in self.members], axis=0), dtype=np.float32
            ).ravel()
            self._b1_all = np.ascontiguousarray(
                np.stack([m.b1 for m in self.members], axis=0), dtype=np.float32
            ).ravel()
            self._w2_all = np.ascontiguousarray(
                np.stack([m.w2 for m in self.members], axis=0), dtype=np.float32
            ).ravel()
            self._b2_all = np.ascontiguousarray(
                np.stack([m.b2 for m in self.members], axis=0), dtype=np.float32
            ).ravel()
            self._w3_all = np.ascontiguousarray(
                np.stack([m.w3 for m in self.members], axis=0), dtype=np.float32
            ).ravel()
            self._b3_all = np.ascontiguousarray(
                np.stack([m.b3.reshape(-1) for m in self.members], axis=0), dtype=np.float32
            ).ravel()
            self._n_lig_types = int(self.members[0].lig_emb.shape[0])
            self._n_rec_types = int(self.members[0].rec_emb.shape[0])
            self._hidden0 = int(self.hidden[0])
            self._hidden1 = int(self.hidden[1])
            # Fold embedding tables into the first linear layer for fast inference:
            # z = lig_proj[lt] + rec_proj[rt] + w1_feat @ feat + b1.
            lp_list, rp_list, wf_list = [], [], []
            for m in self.members:
                w = m.w1
                lp_list.append(np.ascontiguousarray(m.lig_emb @ w[:, :self.d_emb].T, dtype=np.float32))
                rp_list.append(np.ascontiguousarray(m.rec_emb @ w[:, self.d_emb:2 * self.d_emb].T, dtype=np.float32))
                wf_list.append(np.ascontiguousarray(w[:, 2 * self.d_emb:], dtype=np.float32))
            self._lig_proj_all = np.ascontiguousarray(np.stack(lp_list, axis=0), dtype=np.float32).ravel()
            self._rec_proj_all = np.ascontiguousarray(np.stack(rp_list, axis=0), dtype=np.float32).ravel()
            self._w1_feat_all = np.ascontiguousarray(np.stack(wf_list, axis=0), dtype=np.float32).ravel()

    @classmethod
    def from_json(cls, path: str | Path) -> "PairNNRescorerR3":
        return cls(json.loads(Path(path).read_text()))

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "PairNNRescorerR3":
        return cls(payload)

    @property
    def member_param_counts(self) -> list[int]:
        return [m.n_params for m in self.members]

    @property
    def total_params(self) -> int:
        return int(sum(self.member_param_counts))

    def _features_from_geom(self, geom: Mapping[str, np.ndarray]) -> np.ndarray:
        r = np.asarray(geom["r"], dtype=np.float32)
        fc = np.asarray(geom["fc"], dtype=np.float32)
        d = (r[:, None] - self.rbf_centers[None, :]) / self.rbf_sigma
        rbf = np.exp(-0.5 * d * d) * fc[:, None]
        s = np.asarray(geom["s"], dtype=np.float32)[:, None]
        elec = np.asarray(geom["elec"], dtype=np.float32)[:, None]
        dirs = np.asarray(geom["dirs"], dtype=np.float32)
        return np.concatenate([rbf, s, elec, dirs], axis=1)

    def predict_geometry_raw_sums(
        self, geoms: Sequence[Mapping[str, np.ndarray]]
    ) -> np.ndarray:
        """Return ensemble-mean normalized raw sums (before bounded tanh)."""
        n_poses = len(geoms)
        if n_poses == 0:
            return np.zeros((0,), dtype=np.float32)
        feats = []
        fcs = []
        ltypes = []
        rtypes = []
        ptr = [0]
        for g in geoms:
            m = int(np.asarray(g["r"]).shape[0])
            if m:
                feats.append(self._features_from_geom(g))
                fcs.append(np.asarray(g["fc"], dtype=np.float32))
                ltypes.append(np.asarray(g["lig_type"], dtype=np.int64))
                rtypes.append(np.asarray(g["rec_type"], dtype=np.int64))
            else:
                feats.append(np.zeros((0, PAIR_N_GEOM_FEATURES), dtype=np.float32))
                fcs.append(np.zeros((0,), dtype=np.float32))
                ltypes.append(np.zeros((0,), dtype=np.int64))
                rtypes.append(np.zeros((0,), dtype=np.int64))
            ptr.append(ptr[-1] + m)
        feat_all = np.ascontiguousarray(np.concatenate(feats, axis=0), dtype=np.float32)
        fc_all = np.ascontiguousarray(np.concatenate(fcs, axis=0), dtype=np.float32)
        lt_all = np.ascontiguousarray(np.concatenate(ltypes, axis=0), dtype=np.int64)
        rt_all = np.ascontiguousarray(np.concatenate(rtypes, axis=0), dtype=np.int64)
        ptr_arr = np.ascontiguousarray(np.asarray(ptr, dtype=np.int64))
        n_heavy = 0
        try:
            n_heavy = int(geoms[0].get("n_heavy", 0) or 0)
        except Exception:
            n_heavy = 0
        normalized_sqrt = self.normalization == "sqrt_n_heavy"
        try:
            import betelgeuze_engine_v2_native as _native
            fn = getattr(_native, "rescorer_r3_pair_nn_infer", None)
        except Exception:
            fn = None
        if fn is not None and self._packed_ok and self._hidden0 <= 128 and self._hidden1 <= 128:
            raw = fn(
                feat_all, fc_all, lt_all, rt_all, ptr_arr,
                self._lig_proj_all, self._rec_proj_all,
                self._w1_feat_all, self._b1_all, self._w2_all, self._b2_all,
                self._w3_all, self._b3_all,
                self.n_members,
                self._hidden0, self._hidden1,
                self._n_lig_types, self._n_rec_types,
                n_heavy, bool(normalized_sqrt),
            )
            return np.asarray(raw, dtype=np.float64)
        # slow pure-NumPy fallback
        member_sums = []
        for mem in self.members:
            pair_out = mem.forward_pairs(feat_all, fc_all, lt_all, rt_all)
            if pair_out.size == 0:
                sums = np.zeros((n_poses,), dtype=np.float32)
            else:
                sums = np.add.reduceat(pair_out, ptr_arr[:-1])
            member_sums.append(sums)
        raw = np.mean(np.stack(member_sums, axis=0), axis=0)
        if normalized_sqrt and n_heavy > 0:
            raw = raw / math.sqrt(float(n_heavy))
        return raw

    def predict_geometry(
        self,
        geoms: Sequence[Mapping[str, np.ndarray]],
        *,
        r2_features: np.ndarray | None = None,
    ) -> np.ndarray:
        """Return bounded ensemble DeltaE_pair_NN for each pose (kcal/mol)."""
        del r2_features
        raw = self.predict_geometry_raw_sums(geoms)
        return bounded_residual(raw, self.alpha_max)

    def predict_geometry_members(
        self, geoms: Sequence[Mapping[str, np.ndarray]]
    ) -> list[np.ndarray]:
        """Return bounded member residuals separately (diagnostics/tests)."""
        d = self.d_emb
        if not geoms:
            return []
        feats = []
        fcs = []
        ltypes = []
        rtypes = []
        ptr = [0]
        for g in geoms:
            m = int(np.asarray(g["r"]).shape[0])
            if m:
                feats.append(self._features_from_geom(g))
                fcs.append(np.asarray(g["fc"], dtype=np.float32))
                ltypes.append(np.asarray(g["lig_type"], dtype=np.int64))
                rtypes.append(np.asarray(g["rec_type"], dtype=np.int64))
            else:
                feats.append(np.zeros((0, PAIR_N_GEOM_FEATURES), dtype=np.float32))
                fcs.append(np.zeros((0,), dtype=np.float32))
                ltypes.append(np.zeros((0,), dtype=np.int64))
                rtypes.append(np.zeros((0,), dtype=np.int64))
            ptr.append(ptr[-1] + m)
        feat_all = np.concatenate(feats, axis=0)
        fc_all = np.concatenate(fcs, axis=0)
        lt_all = np.concatenate(ltypes, axis=0)
        rt_all = np.concatenate(rtypes, axis=0)
        ptr_arr = np.asarray(ptr, dtype=np.int64)
        n_heavy = int(geoms[0].get("n_heavy", 0) or 0)
        out = []
        for mem in self.members:
            pair_out = mem.forward_pairs(feat_all, fc_all, lt_all, rt_all)
            if pair_out.size == 0:
                sums = np.zeros((len(geoms),), dtype=np.float32)
            else:
                sums = np.add.reduceat(pair_out, ptr_arr[:-1])
            if self.normalization == "sqrt_n_heavy" and n_heavy > 0:
                sums = sums / math.sqrt(float(n_heavy))
            out.append(bounded_residual(sums, self.alpha_max))
        return out

    def predict_from_geometries(self, geoms: Sequence[Mapping[str, np.ndarray]]) -> np.ndarray:
        return self.predict_geometry(geoms)


def build_payload_from_torch_members(
    members: Sequence[Mapping[str, Any]],
    *,
    d_emb: int = 8,
    hidden: tuple[int, int] = (64, 32),
    normalization: str = "sqrt_n_heavy",
    alpha_max: float = ALPHA_MAX_DEFAULT,
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialize torch-trained member state dicts to pure JSON payload."""
    out_members = []
    for m in members:
        sd = m["state_dict"]
        out_members.append({
            "seed": int(m["seed"]),
            "d_emb": int(d_emb),
            "hidden": [int(hidden[0]), int(hidden[1])],
            "lig_emb": sd["lig_emb"].tolist(),
            "rec_emb": sd["rec_emb"].tolist(),
            "w1": sd["w1"].tolist(),
            "b1": sd["b1"].tolist(),
            "w2": sd["w2"].tolist(),
            "b2": sd["b2"].tolist(),
            "w3": sd["w3"].tolist(),
            "b3": sd["b3"].tolist(),
        })
    payload = {
        "format": "rescorer_r3_pair_nn_v1",
        "architecture": {
            "d_emb": int(d_emb),
            "d_in": int(2 * d_emb + PAIR_N_GEOM_FEATURES),
            "hidden": [int(hidden[0]), int(hidden[1])],
            "n_rbf": PAIR_K_RBF,
            "rbf_centers": RBF_CENTERS.tolist(),
            "rbf_sigma": RBF_SIGMA,
            "cutoff": PAIR_CUTOFF,
            "n_dir": PAIR_N_DIR,
            "alpha_max": float(alpha_max),
            "normalization": normalization,
        },
        "lig_type_names": list(LIG_TYPE_NAMES),
        "rec_type_names": list(REC_TYPE_NAMES),
        "members": out_members,
    }
    if metadata:
        payload["metadata"] = dict(metadata)
    return payload


class MultiChannelPairPoseRescorerR35:
    """Pure NumPy 3-seed ensemble inference for Round 3.5 B0-anchored
    16-channel Multi-Pooling 3D Pair + Pose Readout Residual NN."""

    def __init__(self, payload: Mapping[str, Any]):
        self.payload = dict(payload)
        arch = payload.get("architecture", {})
        self.anchor = str(payload.get("anchor", "b0"))
        self.alpha_max = float(payload.get("alpha_max", 6.0))
        self.normalization = "sum_mean_max_multichannel"
        self.d_emb = int(arch.get("d_emb", 12))
        self.n_channels = int(arch.get("n_channels", 16))
        self.rbf_centers = np.asarray(
            arch.get("rbf_centers", RBF_CENTERS.tolist()), dtype=np.float32
        )
        self.rbf_sigma = np.float32(arch.get("rbf_sigma", RBF_SIGMA))
        self.cutoff = float(arch.get("cutoff", PAIR_CUTOFF))
        self.members: list[dict[str, Any]] = []
        for m in payload["members"]:
            st = m["state"]
            lig_emb = np.asarray(st["lig_emb.weight"], dtype=np.float32)
            rec_emb = np.asarray(st["rec_emb.weight"], dtype=np.float32)
            p1_w = np.asarray(st["p1.weight"], dtype=np.float32)
            p1_b = np.asarray(st["p1.bias"], dtype=np.float32)
            d = self.d_emb
            self.members.append({
                "seed": int(m.get("seed", 0)),
                "n_params": int(m.get("n_params", 0)),
                "lig_proj": np.ascontiguousarray(lig_emb @ p1_w[:, :d].T, dtype=np.float32),
                "rec_proj": np.ascontiguousarray(rec_emb @ p1_w[:, d : 2 * d].T, dtype=np.float32),
                "p1_feat_t": np.ascontiguousarray(p1_w[:, 2 * d :].T, dtype=np.float32),
                "p1_b": p1_b,
                "p2_wt": np.ascontiguousarray(np.asarray(st["p2.weight"], dtype=np.float32).T),
                "p2_b": np.asarray(st["p2.bias"], dtype=np.float32),
                "p3_wt": np.ascontiguousarray(np.asarray(st["p3.weight"], dtype=np.float32).T),
                "p3_b": np.asarray(st["p3.bias"], dtype=np.float32),
                "ln_w": np.asarray(st["pose_ln.weight"], dtype=np.float32),
                "ln_b": np.asarray(st["pose_ln.bias"], dtype=np.float32),
                "r1_wt": np.ascontiguousarray(np.asarray(st["r1.weight"], dtype=np.float32).T),
                "r1_b": np.asarray(st["r1.bias"], dtype=np.float32),
                "r2_wt": np.ascontiguousarray(np.asarray(st["r2.weight"], dtype=np.float32).T),
                "r2_b": np.asarray(st["r2.bias"], dtype=np.float32),
                "r3_wt": np.ascontiguousarray(np.asarray(st["r3.weight"], dtype=np.float32).T),
                "r3_b": np.asarray(st["r3.bias"], dtype=np.float32),
                "r2_skip_w": np.asarray(st["r2_skip.weight"], dtype=np.float32).reshape(-1),
            })
        self.n_members = len(self.members)

    @property
    def member_param_counts(self) -> list[int]:
        return [int(m["n_params"]) for m in self.members]

    @property
    def total_params(self) -> int:
        return int(sum(self.member_param_counts))

    @classmethod
    def from_json(cls, path: str | Path) -> "MultiChannelPairPoseRescorerR35":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "MultiChannelPairPoseRescorerR35":
        return cls(payload)

    def _features_from_geom(self, geom: Mapping[str, np.ndarray]) -> np.ndarray:
        r = np.asarray(geom["r"], dtype=np.float32)
        fc = np.asarray(geom["fc"], dtype=np.float32)
        d = (r[:, None] - self.rbf_centers[None, :]) / self.rbf_sigma
        rbf = np.exp(-0.5 * d * d) * fc[:, None]
        s = np.asarray(geom["s"], dtype=np.float32)[:, None]
        elec = np.asarray(geom["elec"], dtype=np.float32)[:, None]
        dirs = np.asarray(geom["dirs"], dtype=np.float32)
        return np.concatenate([rbf, s, elec, dirs], axis=1)

    def predict_geometry(
        self,
        geoms: Sequence[Mapping[str, np.ndarray]],
        *,
        r2_features: np.ndarray | None = None,
    ) -> np.ndarray:
        n_poses = len(geoms)
        if n_poses == 0:
            return np.zeros((0,), dtype=np.float64)
        if r2_features is None:
            r2_mat = np.zeros((n_poses, 23), dtype=np.float32)
        else:
            r2_mat = np.clip(np.asarray(r2_features, dtype=np.float32), -20.0, 20.0)
        feats, fcs, ltypes, rtypes = [], [], [], []
        ptr = [0]
        for g in geoms:
            m = int(np.asarray(g["r"]).shape[0])
            if m:
                feats.append(self._features_from_geom(g))
                fcs.append(np.asarray(g["fc"], dtype=np.float32))
                ltypes.append(np.asarray(g["lig_type"], dtype=np.int64))
                rtypes.append(np.asarray(g["rec_type"], dtype=np.int64))
            else:
                feats.append(np.zeros((0, PAIR_N_GEOM_FEATURES), dtype=np.float32))
                fcs.append(np.zeros((0,), dtype=np.float32))
                ltypes.append(np.zeros((0,), dtype=np.int64))
                rtypes.append(np.zeros((0,), dtype=np.int64))
            ptr.append(ptr[-1] + m)
        feat_all = np.ascontiguousarray(np.concatenate(feats, axis=0), dtype=np.float32)
        fc_all = np.ascontiguousarray(np.concatenate(fcs, axis=0), dtype=np.float32)
        lt_all = np.ascontiguousarray(np.concatenate(ltypes, axis=0), dtype=np.int64)
        rt_all = np.ascontiguousarray(np.concatenate(rtypes, axis=0), dtype=np.int64)
        n_heavy = max(1, int(geoms[0].get("n_heavy", 1) or 1))
        inv_sqrt_nh = np.float32(1.0 / math.sqrt(float(n_heavy)))
        C = self.n_channels

        fc_sum = np.zeros((n_poses, 1), dtype=np.float32)
        for p in range(n_poses):
            a, b = ptr[p], ptr[p + 1]
            if b > a:
                fc_sum[p, 0] = float(np.sum(fc_all[a:b]))

        member_deltas = []
        for mem in self.members:
            if feat_all.shape[0] > 0:
                x = mem["lig_proj"][lt_all] + mem["rec_proj"][rt_all]
                x += feat_all @ mem["p1_feat_t"]
                x += mem["p1_b"]
                h1 = _silu(x)
                h2 = _silu(h1 @ mem["p2_wt"] + mem["p2_b"])
                z = (h2 @ mem["p3_wt"] + mem["p3_b"]) * fc_all[:, None]
                pool_sum = np.zeros((n_poses, C), dtype=np.float32)
                pool_max = np.zeros((n_poses, C), dtype=np.float32)
                for p in range(n_poses):
                    a, b = ptr[p], ptr[p + 1]
                    if b > a:
                        zp = z[a:b]
                        pool_sum[p] = zp.sum(axis=0)
                        pool_max[p] = zp.max(axis=0)
                pool_mean = pool_sum / (fc_sum + np.float32(1.0))
                pool_sum_norm = pool_sum * inv_sqrt_nh
            else:
                pool_sum_norm = np.zeros((n_poses, C), dtype=np.float32)
                pool_mean = np.zeros((n_poses, C), dtype=np.float32)
                pool_max = np.zeros((n_poses, C), dtype=np.float32)

            pose_in = np.concatenate([pool_sum_norm, pool_mean, pool_max, r2_mat], axis=1)
            mean = pose_in.mean(axis=1, keepdims=True)
            var = ((pose_in - mean) ** 2).mean(axis=1, keepdims=True)
            ph = (pose_in - mean) / np.sqrt(var + np.float32(1.0e-5))
            ph = ph * mem["ln_w"] + mem["ln_b"]
            ph = _silu(ph @ mem["r1_wt"] + mem["r1_b"])
            ph = _silu(ph @ mem["r2_wt"] + mem["r2_b"])
            raw = (ph @ mem["r3_wt"] + mem["r3_b"])[:, 0] + (r2_mat @ mem["r2_skip_w"])
            member_deltas.append(bounded_residual(raw, self.alpha_max))
        return np.mean(np.stack(member_deltas, axis=0), axis=0).astype(np.float64)


DEFAULT_RESCORER_R35_MODEL_PATH: Path = Path(__file__).with_name(
    "rescorer_r35_mc_b0.json"
)


def load_default_rescorer_r3_model() -> PairNNRescorerR3:
    return PairNNRescorerR3.from_json(DEFAULT_RESCORER_R3_MODEL_PATH)


def load_default_rescorer_r35_model() -> MultiChannelPairPoseRescorerR35:
    return MultiChannelPairPoseRescorerR35.from_json(DEFAULT_RESCORER_R35_MODEL_PATH)


def load_rescorer_r3_model(model: Any) -> PairNNRescorerR3 | MultiChannelPairPoseRescorerR35 | None:
    if model is None or (isinstance(model, str) and model in {"default", "bundled"}):
        return load_default_rescorer_r3_model()
    if isinstance(model, str) and model in {"r35", "r35_mc_b0", "default_r35"}:
        return load_default_rescorer_r35_model()
    if isinstance(model, (PairNNRescorerR3, MultiChannelPairPoseRescorerR35)):
        return model
    if isinstance(model, (str, Path)):
        payload = json.loads(Path(model).read_text(encoding="utf-8"))
    elif isinstance(model, Mapping):
        payload = model
    else:
        raise TypeError(f"unsupported rescorer_r3_model type: {type(model)!r}")
    if str(payload.get("model_type", "")) == "r35_multichannel_pair_pose_nn":
        return MultiChannelPairPoseRescorerR35.from_payload(payload)
    return PairNNRescorerR3.from_payload(payload)
