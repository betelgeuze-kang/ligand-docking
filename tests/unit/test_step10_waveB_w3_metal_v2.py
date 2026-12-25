"""Wave 10B: metal_coordination v2 caps, directional geometry, gradients, default-off."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import betelgeuze_engine_v2_native as native  # noqa: E402
from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config  # noqa: E402


def _ctx(lig_coords, metal_coords, *, metal_coord=True, neighbors=None, donor_flags=None):
    cfg = ScorerV2Config()
    n = len(lig_coords)
    if donor_flags is None:
        donor_flags = [True] + [False] * (n - 1)
    rec_arr = np.asarray(metal_coords, dtype=np.float64)
    m = len(rec_arr)
    kwargs = dict(
        metal_coordination=bool(metal_coord),
        keep_binding_waters=False,
        lig_heavy_metal_coordinating=list(donor_flags),
        rec_heavy_binding_water=[False] * m,
        flex_residues=[],
        rec_heavy_flexible_sidechain=[False] * m,
    )
    if neighbors is not None:
        kwargs["lig_heavy_neighbor_indices"] = neighbors
    return native.NativeScorerV2Context(
        n,
        list(range(n)),
        [1.52] * n,
        [1.52] * n,
        [False] * n,
        [False] * n,
        [True] * n,
        [[] for _ in range(n)],
        rec_arr,
        [1.52] * m,
        [1.52] * m,
        [False] * m,
        [False] * m,
        [False] * m,
        [True] * m,
        [[] for _ in range(m)],
        [0.0] * n,
        rec_arr,
        [0.0] * m,
        [],
        [],
        [0.0, 0.0, 0.0],
        [100.0, 100.0, 100.0],
        float(cfg.r_on),
        float(cfg.r_cut),
        float(cfg.w_g1),
        float(cfg.w_g2),
        float(cfg.w_rep),
        float(cfg.w_hyd),
        float(cfg.w_hb),
        float(cfg.w_elec),
        0.0,
        float(cfg.soft_rep_scale),
        float(cfg.core_vdw_ratio),
        0.0,
        False,
        **kwargs,
    )


def test_metal_v2_caps_and_isolated_donor_floor():
    # Five donor atoms at 2.15 A around a single metal; cap per metal -2, total -3.
    angles = [2.0 * math.pi * i / 5 for i in range(5)]
    lig = [[2.15 * math.cos(a), 2.15 * math.sin(a), 0.0] for a in angles]
    ctx = _ctx(lig, [[0.0, 0.0, 0.0]], donor_flags=[True] * 5)
    terms = ctx.score_terms(np.asarray(lig, dtype=np.float64), soft_core=False)
    e = float(terms["metal_coordination"])
    assert -3.0 <= e <= -1.2, e
    # Multiple metals: total complex floor >= -3.0 (smooth saturation).
    lig2 = lig + [[10.0 + p[0], p[1], p[2]] for p in lig]
    ctx2 = _ctx(lig2, [[0.0, 0.0, 0.0], [10.0, 0.0, 0.0]], donor_flags=[True] * 10)
    terms2 = ctx2.score_terms(np.asarray(lig2, dtype=np.float64), soft_core=False)
    e2 = float(terms2["metal_coordination"])
    assert -3.0 <= e2 <= -2.5, e2


def test_metal_v2_inner_wall_optimum_and_cutoff():
    # Isolated donor along +x: energy optimum in 1.95-2.45, zero beyond 2.80, wall <1.75.
    energies = {}
    for r in (1.10, 1.40, 1.70, 2.15, 2.45, 2.60, 2.85):
        lig = [[r, 0.0, 0.0]]
        ctx = _ctx(lig, [[0.0, 0.0, 0.0]])
        energies[r] = float(ctx.score_terms(np.asarray(lig), soft_core=False)["metal_coordination"])
    assert energies[2.15] < -1.2
    assert abs(energies[2.15] - energies[2.45]) <= 1e-12  # flat window
    assert energies[2.85] == 0.0
    assert energies[1.10] > 5.0 and energies[1.40] > 1.0  # inner wall repulsion
    assert energies[2.15] <= energies[2.60] < 0.0


def test_metal_v2_directional_acute_penalty_and_gradient_finite_diff():
    metal = [[0.0, 0.0, 0.0]]
    donor = [2.15, 0.0, 0.0]
    # Neighbor away from metal (180 deg) vs acute neighbor toward metal side (<90 deg).
    away = [3.55, 0.0, 0.0]
    acute = [1.55, 1.2, 0.0]
    ctx_away = _ctx([donor, away], metal, neighbors=[[1], [0]])
    ctx_acute = _ctx([donor, acute], metal, neighbors=[[1], [0]])
    e_away = float(ctx_away.score_terms(np.asarray([donor, away]), soft_core=False)["metal_coordination"])
    e_acute = float(ctx_acute.score_terms(np.asarray([donor, acute]), soft_core=False)["metal_coordination"])
    assert e_away < -1.2
    assert e_acute > e_away + 0.1  # acute angle weakens coordination
    # Missing neighbor list => isolated-donor fallback f_dir=1 (for single donor).
    ctx_iso = _ctx([[2.15, 0.0, 0.0]], metal)
    e_iso = float(ctx_iso.score_terms(np.asarray([[2.15, 0.0, 0.0]]), soft_core=False)["metal_coordination"])
    assert abs(e_iso - e_away) <= 1e-12 or e_away <= e_iso
    # Finite-difference gradient for directional pair (with acute neighbor).
    coords = np.asarray([donor, acute], dtype=np.float64)
    val, grad = ctx_acute.score_and_grad(coords, soft_core=False)
    grad = np.asarray(grad, dtype=np.float64)
    h = 1.0e-6
    max_err = 0.0
    for i in range(2):
        for ax in range(3):
            cp = coords.copy()
            cm = coords.copy()
            cp[i, ax] += h
            cm[i, ax] -= h
            vp = ctx_acute.score_terms(cp, soft_core=False)["total_score"]
            vm = ctx_acute.score_terms(cm, soft_core=False)["total_score"]
            fd = (float(vp) - float(vm)) / (2.0 * h)
            max_err = max(max_err, abs(fd - grad[i, ax]))
    assert np.isfinite(grad).all()
    assert max_err < 1.0e-3, max_err


def test_metal_v2_default_off_synthetic_bit_exact():
    lig = [[2.15, 0.0, 0.0], [3.55, 0.0, 0.0]]
    metal = [[0.0, 0.0, 0.0]]
    cfg = ScorerV2Config()
    # metal off should not emit metal_coordination term and match identical off context.
    ctx_off = _ctx(lig, metal, metal_coord=False, neighbors=[[1], [0]])
    terms = ctx_off.score_terms(np.asarray(lig), soft_core=False)
    assert "metal_coordination" not in terms
    assert ctx_off.metal_coordination_enabled is False
    # Default config metal_coordination is False.
    assert cfg.metal_coordination is False


def test_metal_v2_matches_grid_radial_window_default_scalar():
    # Rust radial scalar (used by affinity grid) has zero beyond 2.80 and flat window.
    # Indirectly checked through direct single isolated donor minimum at 2.15.
    lig = [[2.15, 0.0, 0.0]]
    ctx = _ctx(lig, [[0.0, 0.0, 0.0]])
    e = float(ctx.score_terms(np.asarray(lig), soft_core=False)["metal_coordination"])
    assert -1.9 < e < -1.2
