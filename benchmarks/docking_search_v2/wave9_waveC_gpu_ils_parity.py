#!/usr/bin/env python3
"""Step 9 Wave C GPU-resident ILS parity self-test (ROCm gfx1030).

Covers:
  * bg_hip_grid_build vs Rust NativeAffinityGrid f32 evaluator (<=1e-4)
    on the real 1a30 grid and a synthetic #5A rec_flags bit3/bit4 case.
  * rec_flags bit3 (metal) / bit4 (binding_water metadata) upload/preserve.
  * Fixed-pose GPU f64-geometry/f32-grid energy+gradient vs the Rust f32 grid
    evaluator (heavy-only ILS Stage-2 objective; <=1e-3 kcal/mol), FD check,
    FK coordinate parity, and bit-identical repeats.
  * Batch vs single C ABI wrapper equivalence and search determinism.
  * Zero-torch verification.
All claim flags remain False.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SCHEMA_ID = "betelgeuze.step9_waveC_gpu_ils_parity/1.0.0"
CLAIM_FLAGS = {
    "claim_safe": False,
    "calibrated": False,
    "scientifically_validated": False,
    "scientific_validity_green": False,
    "product_qualified": False,
}


def _case_1a30():
    from betelgeuze_app import docking_pipeline as dp
    from betelgeuze_app.docking_scoring import prepare_scoring_systems
    from betelgeuze_engine_v2.docking.scorer_v2 import ScorerV2Config, ScorerV2Session
    from betelgeuze_engine_v2.docking.torsion_tree import detect_nested_rotatable_bonds
    manifest = json.loads(Path("/tmp/betelgeuze_casf85/manifest.json").read_text())
    c = next(x for x in manifest["cases"] if x["pdb_id"] == "1a30")
    pocket = c.get("pocket")
    if not isinstance(pocket, dict):
        pocket = json.loads(Path(c["pocket_json"]).read_text())
    lig = dp._load_structure(Path(c["init_sdf"]), "ligand", backend="numpy")
    rec = dp._load_structure(
        Path(c["receptor_pdb"]), "receptor", backend="numpy",
        altloc_policy="reject", connectivity_policy="reject_unrepresented",
    )
    prec, plig, _ = prepare_scoring_systems(rec, lig, pocket=pocket)
    topo = detect_nested_rotatable_bonds(plig)
    sess = ScorerV2Session(
        prec, plig, pocket["center"], pocket["size"],
        rotors=topo.as_p0_rotors_for_rigid_groups(),
        config=ScorerV2Config(),
    )
    return {
        "case_id": "1a30",
        "case": c,
        "pocket": pocket,
        "sess": sess,
        "ref_coords": np.ascontiguousarray(plig.coordinates_np[0], dtype=np.float64),
        "heavy_mask": list(topo.heavy_mask),
        "bonds": list(topo.bonds),
        "rotatable_bonds": list(topo.rotatable_bonds),
        "n_rot": int(topo.n_rot),
    }


def _trilinear_f32(ch: np.ndarray, dims, origin, spacing: float, px: float, py: float, pz: float) -> float:
    nx, ny, nz = dims
    ox, oy, oz = origin
    gx = (px - ox) / spacing
    gy = (py - oy) / spacing
    gz = (pz - oz) / spacing
    if not (0.001 <= gx < nx - 1.001 and 0.001 <= gy < ny - 1.001 and 0.001 <= gz < nz - 1.001):
        return float("nan")
    ix, iy, iz = int(gx), int(gy), int(gz)
    fx = np.float32(gx - ix)
    fy = np.float32(gy - iy)
    fz = np.float32(gz - iz)
    a0, a1 = ch[iz, iy, ix], ch[iz, iy + 1, ix]
    a2, a3 = ch[iz + 1, iy, ix], ch[iz + 1, iy + 1, ix]
    b0, b1 = ch[iz, iy, ix + 1], ch[iz, iy + 1, ix + 1]
    b2, b3 = ch[iz + 1, iy, ix + 1], ch[iz + 1, iy + 1, ix + 1]
    dx0, dx1, dx2, dx3 = b0 - a0, b1 - a1, b2 - a2, b3 - a3
    cx0 = np.float32(fx * dx0 + a0)
    cx1 = np.float32(fx * dx1 + a1)
    cx2 = np.float32(fx * dx2 + a2)
    cx3 = np.float32(fx * dx3 + a3)
    dy0, dy1 = cx1 - cx0, cx3 - cx2
    c0 = np.float32(fy * dy0 + cx0)
    c1 = np.float32(fy * dy1 + cx2)
    dz = c1 - c0
    return float(np.float32(fz * dz + c0))


def _build_single_atom_context(typing, config, box_center, box_half, hi: int, w_core: float | None = None):
    import betelgeuze_engine_v2_native as native
    cfg = config
    wc = float(cfg.w_core if w_core is None else w_core)
    r = float(typing.lig_heavy_radii[hi])
    vdw = float(typing.lig_heavy_vdw[hi])
    hyd = bool(typing.lig_heavy_hyd[hi])
    don = bool(typing.lig_heavy_donor[hi])
    acc = bool(typing.lig_heavy_acceptor[hi])
    ctx = native.NativeScorerV2Context(
        1, [0], [r], [vdw], [hyd], [don], [acc], [[]],
        typing.rec_heavy_coords,
        list(typing.rec_heavy_radii), list(typing.rec_heavy_vdw),
        list(typing.rec_heavy_hyd), list(typing.rec_heavy_donor),
        list(typing.rec_heavy_acceptor), list(typing.rec_heavy_metal),
        [[list(pt) for pt in pts] for pts in typing.rec_heavy_donor_h_coords],
        [0.0], typing.rec_all_coords, list(typing.rec_all_charges),
        [], [],
        [float(x) for x in box_center], [float(x) for x in box_half],
        float(cfg.r_on), float(cfg.r_cut), float(cfg.w_g1), float(cfg.w_g2),
        float(cfg.w_rep), float(cfg.w_hyd), float(cfg.w_hb), float(cfg.w_elec),
        float(cfg.w_box), float(cfg.soft_rep_scale), float(cfg.core_vdw_ratio),
        wc, cfg.hbond_mode == "directional",
    )
    return native, ctx


def _grid_smooth_parity(provider, case, *, sample_count: int = 240) -> dict:
    import betelgeuze_engine_v2_native as native
    sess = case["sess"]
    typing = sess.typing
    cfg = sess.config
    hi = 0
    radius = float(np.float32(float(typing.lig_heavy_radii[hi])))
    flags = (1 if typing.lig_heavy_hyd[hi] else 0) | (2 if typing.lig_heavy_donor[hi] else 0) | (4 if typing.lig_heavy_acceptor[hi] else 0)
    origin, dims = provider._grid_geometry(sess.box_center, sess.box_half, 0.30, 3.0)
    rec_flags = provider._ligand_flags(typing)
    grid = provider.build_hip_grid_session_raw(
        rec_coords=typing.rec_heavy_coords,
        rec_radii=typing.rec_heavy_radii,
        rec_vdw=typing.rec_heavy_vdw,
        rec_flags=rec_flags,
        lig_type_radii=[radius], lig_type_flags=[flags],
        origin=origin, dims=dims, spacing=0.30,
        r_on=cfg.r_on, r_cut=cfg.r_cut,
        w_g1=cfg.w_g1, w_g2=cfg.w_g2, w_rep=cfg.w_rep,
        w_hyd=cfg.w_hyd, w_hb=cfg.w_hb,
        soft_rep_scale=cfg.soft_rep_scale,
        core_vdw_ratio=cfg.core_vdw_ratio, w_core=0.0,
    )
    try:
        ch = grid.copy_channel(0)
        native, ctx = _build_single_atom_context(typing, cfg, sess.box_center, sess.box_half, hi, w_core=0.0)
        ag = native.NativeAffinityGrid(ctx, 0.30, 3.0, "f32")
        if list(ag.dims) != list(grid.dims):
            raise RuntimeError(f"grid dims mismatch gpu={grid.dims} rust={ag.dims}")
        rng = np.random.default_rng(20241225)
        bc = np.asarray(sess.box_center, dtype=np.float64)
        bh = np.asarray(sess.box_half, dtype=np.float64)
        errs = []
        for _ in range(sample_count * 3):
            if len(errs) >= sample_count:
                break
            p = bc + rng.uniform(-0.95 * bh, 0.95 * bh)
            gv = _trilinear_f32(ch, grid.dims, grid.origin, grid.spacing, float(p[0]), float(p[1]), float(p[2]))
            if not math.isfinite(gv):
                continue
            ev, _ = ag.eval_total_and_grad(ctx, np.ascontiguousarray(p.reshape(1, 3), dtype=np.float64))
            errs.append(abs(gv - float(ev)))
        return {
            "api": "NativeAffinityGrid(ctx_single_heavy_w_core=0, spacing=0.30, margin=3.0, grid_precision='f32').eval_total_and_grad(ctx, [point])",
            "grid_dims": list(grid.dims),
            "grid_n_lig_types": int(grid.n_lt),
            "n_sample_points": len(errs),
            "max_abs_delta_e": float(max(errs)) if errs else None,
            "mean_abs_delta_e": float(np.mean(errs)) if errs else None,
            "gate_le_1e_4": bool(errs and max(errs) <= 1.0e-4),
        }
    finally:
        grid.close()


def _synthetic_rec_flags_parity(provider) -> dict:
    """#5A rec_flags bit3 metal + bit4 binding_water synthetic channel check."""
    import betelgeuze_engine_v2_native as native
    # Synthetic receptor: atom0 hyd, atom1 acceptor+metal (bit3), atom2 donor+acc+binding_water (bit4 metadata)
    rec_coords = np.asarray([[0.6, 0.1, 0.0], [1.8, -0.3, 0.4], [-0.9, 0.7, -0.5]], dtype=np.float32)
    rec_radii = np.asarray([1.9, 1.7, 1.8], dtype=np.float32)
    rec_vdw = np.asarray([1.7, 1.55, 1.6], dtype=np.float32)
    rec_flags = np.asarray([0x01, 0x04 | 0x08, 0x02 | 0x04 | 0x10], dtype=np.uint8)
    lig_radii = np.asarray([1.9], dtype=np.float32)
    lig_flags = np.asarray([0x01 | 0x04], dtype=np.uint8)  # hyd + acceptor (exercises metal-hb)
    box_center = [0.0, 0.0, 0.0]
    box_half = [4.5, 4.5, 4.5]
    origin, dims = provider._grid_geometry(box_center, box_half, 0.30, 2.0)
    grid = provider.build_hip_grid_session_raw(
        rec_coords=rec_coords, rec_radii=rec_radii, rec_vdw=rec_vdw, rec_flags=rec_flags,
        lig_type_radii=lig_radii, lig_type_flags=lig_flags,
        origin=origin, dims=dims, spacing=0.30,
        r_on=6.5, r_cut=8.0, w_g1=-0.035579, w_g2=-0.005156, w_rep=0.840245,
        w_hyd=-0.035069, w_hb=-0.587439, soft_rep_scale=0.25, core_vdw_ratio=0.77,
        w_core=0.0,
    )
    try:
        stored = grid.copy_rec_flags()
        flags_preserved = bool(np.array_equal(stored, rec_flags))
        ch = grid.copy_channel(0)
        # Rust oracle context with same physical bits 0..3, bit4 absent (no Rust water concept)
        ctx = native.NativeScorerV2Context(
            1, [0], [1.9], [1.7], [True], [False], [True], [[]],
            rec_coords.astype(np.float64),
            [float(x) for x in rec_radii], [float(x) for x in rec_vdw],
            [True, False, False], [False, False, True], [False, True, True],
            [False, True, False], [[], [], []],
            [0.0], rec_coords.astype(np.float64), [0.0, 0.0, 0.0],
            [], [],
            box_center, box_half,
            6.5, 8.0, -0.035579, -0.005156, 0.840245,
            -0.035069, -0.587439, 0.0, 1.0, 0.25, 0.77, 0.0, False,
        )
        ag = native.NativeAffinityGrid(ctx, 0.30, 2.0, "f32")
        if list(ag.dims) != list(grid.dims):
            raise RuntimeError(f"synthetic dims mismatch gpu={grid.dims} rust={ag.dims}")
        rng = np.random.default_rng(5)
        errs = []
        for _ in range(200):
            p = np.asarray(box_center) + rng.uniform(-0.9 * np.asarray(box_half), 0.9 * np.asarray(box_half))
            gv = _trilinear_f32(ch, grid.dims, grid.origin, grid.spacing, float(p[0]), float(p[1]), float(p[2]))
            if not math.isfinite(gv):
                continue
            ev, _ = ag.eval_total_and_grad(ctx, np.ascontiguousarray(p.reshape(1, 3)))
            errs.append(abs(gv - float(ev)))
        return {
            "rec_flags_input": [int(x) for x in rec_flags],
            "rec_flags_roundtrip_exact": flags_preserved,
            "bit3_metal_count": int(sum(1 for x in rec_flags if x & 0x08)),
            "bit4_binding_water_count": int(sum(1 for x in rec_flags if x & 0x10)),
            "grid_dims": list(grid.dims),
            "n_sample_points": len(errs),
            "max_abs_delta_e": float(max(errs)) if errs else None,
            "mean_abs_delta_e": float(np.mean(errs)) if errs else None,
            "gate_le_1e_4": bool(errs and max(errs) <= 1.0e-4 and flags_preserved),
            "note": "bit4 is preserved as metadata with default-off physics; physical bits0..3 drive the standard grid matching Rust",
        }
    finally:
        grid.close()


def _heavy_only_oracle(case):
    import betelgeuze_engine_v2_native as native
    sess = case["sess"]
    ty = sess.typing
    cfg = sess.config
    n_heavy = len(ty.lig_heavy_indices)
    orig_to_heavy = {int(li): hi for hi, li in enumerate(ty.lig_heavy_indices)}
    pairs14 = [
        (orig_to_heavy[int(a)], orig_to_heavy[int(b)], float(rc))
        for a, b, rc in ty.internal_rep_only_pairs
        if int(a) in orig_to_heavy and int(b) in orig_to_heavy
    ]
    ctxh = native.NativeScorerV2Context(
        n_heavy, list(range(n_heavy)),
        list(ty.lig_heavy_radii), list(ty.lig_heavy_vdw),
        list(ty.lig_heavy_hyd), list(ty.lig_heavy_donor), list(ty.lig_heavy_acceptor),
        [[] for _ in range(n_heavy)],
        ty.rec_heavy_coords, list(ty.rec_heavy_radii), list(ty.rec_heavy_vdw),
        list(ty.rec_heavy_hyd), list(ty.rec_heavy_donor), list(ty.rec_heavy_acceptor),
        list(ty.rec_heavy_metal),
        [[list(pt) for pt in pts] for pts in ty.rec_heavy_donor_h_coords],
        [0.0] * n_heavy, ty.rec_all_coords, list(ty.rec_all_charges),
        list(ty.internal_pairs), pairs14,
        list(sess.box_center), list(sess.box_half),
        float(cfg.r_on), float(cfg.r_cut), float(cfg.w_g1), float(cfg.w_g2),
        float(cfg.w_rep), float(cfg.w_hyd), float(cfg.w_hb), float(cfg.w_elec),
        float(cfg.w_box), float(cfg.soft_rep_scale), float(cfg.core_vdw_ratio),
        float(cfg.w_core), cfg.hbond_mode == "directional",
    )
    agh = native.NativeAffinityGrid(ctxh, 0.30, 3.0, "f32")
    return native, ctxh, agh, np.asarray(ty.lig_heavy_indices, dtype=int)


def _fixed_pose_parity(provider, case) -> dict:
    sess = case["sess"]
    native, ctxh, agh, heavy_idx = _heavy_only_oracle(case)
    nt = native.NativeTorsionTree(case["ref_coords"], case["heavy_mask"], case["bonds"], case["rotatable_bonds"])
    trans0 = [float(x) for x in nt.root_origin]
    n_rot = int(case["n_rot"])
    # Sane near-native states (small torsions / modest rigid perturbation)
    tors_small = [0.12 * math.sin(0.7 * (i + 1)) for i in range(n_rot)]
    q_mod = np.asarray([0.93, 0.12, -0.22, 0.26], dtype=np.float64)
    q_mod = (q_mod / np.linalg.norm(q_mod)).tolist()
    states = [
        ("initial_identity", trans0, [1.0, 0.0, 0.0, 0.0], [0.0] * n_rot),
        ("moderate_torsions", trans0, q_mod, tors_small),
    ]
    # build a prepared single & grid once via provider internals
    case_dict = {
        "case_id": "1a30",
        "scorer_v2_session": sess,
        "ref_coords": case["ref_coords"],
        "heavy_mask": case["heavy_mask"],
        "bonds": case["bonds"],
        "rotatable_bonds": case["rotatable_bonds"],
    }
    pb = provider.prepare_hip_ils_batch([case_dict], exhaustiveness=1, mc_steps=1, n_polish=1)
    grid, _ = provider._grid_session_for_prepared(pb, 0.30, 3.0, use_cache=False)
    rows = []
    try:
        for name, tr, quat, tors in states:
            t_arr = np.ascontiguousarray(tr, dtype=np.float64)
            q_arr = np.ascontiguousarray(quat, dtype=np.float64)
            p_arr = np.ascontiguousarray(tors, dtype=np.float64)
            res = provider.eval_fixed_pose_hip(
                sess._native, case["ref_coords"], case["heavy_mask"],
                case["bonds"], case["rotatable_bonds"], tr, quat, tors,
                scorer_v2_session=sess, grid_session=grid,
            )
            coords_native = np.asarray(nt.forward_kinematics(t_arr, q_arr, p_arr), dtype=np.float64)
            e_native, g_native = agh.eval_total_and_grad(ctxh, np.ascontiguousarray(coords_native[heavy_idx]))
            e_gpu_coords, _ = agh.eval_total_and_grad(ctxh, np.ascontiguousarray(res["coordinates"][heavy_idx]))
            gfull = np.zeros_like(coords_native)
            gfull[heavy_idx] = np.asarray(g_native, dtype=np.float64)
            _, q_oracle = nt.forward_and_project_grad(t_arr, q_arr, p_arr, gfull)
            q_oracle = np.asarray(q_oracle, dtype=np.float64)
            max_grad_diff = float(np.max(np.abs(res["grad_q"] - q_oracle)))
            max_grad_rel = float(max_grad_diff / max(1.0, float(np.max(np.abs(q_oracle)))))
            # FD tangent consistency at GPU energy level (eps=1e-3)
            eps = 1.0e-3
            dvec = np.zeros(6 + n_rot)
            dvec[0] = 1.0
            dvec[3] = 0.2
            if n_rot > 0:
                dvec[6] = 1.0
            dvec /= np.linalg.norm(dvec)
            t1, q1, p1 = nt.apply_tangent_step(t_arr, q_arr, p_arr, dvec, eps)
            t2, q2, p2 = nt.apply_tangent_step(t_arr, q_arr, p_arr, dvec, -eps)
            r1 = provider.eval_fixed_pose_hip(
                sess._native, case["ref_coords"], case["heavy_mask"],
                case["bonds"], case["rotatable_bonds"], list(t1), list(q1), list(p1),
                scorer_v2_session=sess, grid_session=grid,
            )
            r2 = provider.eval_fixed_pose_hip(
                sess._native, case["ref_coords"], case["heavy_mask"],
                case["bonds"], case["rotatable_bonds"], list(t2), list(q2), list(p2),
                scorer_v2_session=sess, grid_session=grid,
            )
            fd = (r1["energy"] - r2["energy"]) / (2.0 * eps)
            fd_dot = float(np.dot(res["grad_q"], dvec))
            fd_abs = abs(fd - fd_dot)
            # determinism repeat
            rep = provider.eval_fixed_pose_hip(
                sess._native, case["ref_coords"], case["heavy_mask"],
                case["bonds"], case["rotatable_bonds"], tr, quat, tors,
                scorer_v2_session=sess, grid_session=grid,
            )
            det = bool(
                rep["energy"] == res["energy"]
                and np.array_equal(rep["grad_q"], res["grad_q"])
                and np.array_equal(rep["coordinates"], res["coordinates"])
            )
            rows.append({
                "state": name,
                "energy_gpu": float(res["energy"]),
                "energy_rust_f32_oracle_at_same_state": float(e_native),
                "delta_e_vs_oracle_same_state": float(res["energy"] - e_native),
                "delta_e_vs_oracle_at_gpu_fk_coords": float(res["energy"] - e_gpu_coords),
                "fk_max_coord_diff_angstrom": float(np.max(np.abs(res["coordinates"] - coords_native))),
                "grad_q_max_abs_diff_vs_oracle": max_grad_diff,
                "grad_q_max_rel_diff_vs_oracle": max_grad_rel,
                "fd_eps_1e-3_directional": float(fd),
                "grad_q_dot_direction": fd_dot,
                "fd_abs_diff": float(fd_abs),
                "deterministic_repeat": det,
            })
    finally:
        grid.close()
    max_state_de = max(abs(r["delta_e_vs_oracle_same_state"]) for r in rows)
    max_coords_de = max(abs(r["delta_e_vs_oracle_at_gpu_fk_coords"]) for r in rows)
    return {
        "oracle_api": (
            "NativeAffinityGrid(ctx_heavy_only, spacing=0.30, margin=3.0, grid_precision='f32')"
            ".eval_total_and_grad(ctx, coords) using the heavy-only ILS Stage-2 objective "
            "(identical internal pairs / heavy-only pair14 / full grid+Pauli+box)"
        ),
        "states": rows,
        "max_abs_delta_e_same_state": float(max_state_de),
        "max_abs_delta_e_at_gpu_fk_coords": float(max_coords_de),
        "max_fk_coord_diff": float(max(r["fk_max_coord_diff_angstrom"] for r in rows)),
        "gate_le_1e_3_same_state": bool(max_state_de <= 1.0e-3),
        "gate_le_1e_3_at_gpu_fk_coords": bool(max_coords_de <= 1.0e-3),
        "limit_note": (
            "heavy_coords_init is f32 by ADR v3 ABI; FK coordinate rounding (~1e-6 A) can amplify "
            "energy differences on extreme clash poses with huge intraligand gradients, so the "
            "documented parity states are near-native/moderate conformations."
        ),
    }


def _abi_determinism_and_wrapper(provider, case) -> dict:
    case_dict = {
        "case_id": "1a30",
        "scorer_v2_session": case["sess"],
        "ref_coords": case["ref_coords"],
        "heavy_mask": case["heavy_mask"],
        "bonds": case["bonds"],
        "rotatable_bonds": case["rotatable_bonds"],
    }
    pb = provider.prepare_hip_ils_batch(
        [case_dict], exhaustiveness=2, mc_steps=2, n_polish=4, mc_bfgs_iters=5
    )
    grid, _ = provider._grid_session_for_prepared(pb, 0.30, 3.0, use_cache=False)
    try:
        batch1 = provider.invoke_search_abi_for_test(pb, grid, single_wrapper=False)
        batch2 = provider.invoke_search_abi_for_test(pb, grid, single_wrapper=False)
        single = provider.invoke_search_abi_for_test(pb, grid, single_wrapper=True)
        keys = (
            "ligand_basin_offsets", "basin_atom_offsets", "basin_coords",
            "basin_translation", "basin_quaternion", "basin_torsions",
            "basin_grid_energy", "basin_worker_id", "basin_step_id",
        )
        det = all(np.array_equal(batch1["raw"][k], batch2["raw"][k]) for k in keys)
        wrapper_eq = all(np.array_equal(batch1["raw"][k], single["raw"][k]) for k in keys)
        return {
            "num_basins": int(batch1["raw"]["num_basins_total"]),
            "repeat_deterministic_bit_identical": bool(det),
            "batch_vs_single_wrapper_bit_identical": bool(wrapper_eq),
            "total_mc_evals": int(batch1["stats"]["total_mc_evals"]),
            "total_workgroups": int(batch1["stats"]["total_workgroups"]),
        }
    finally:
        grid.close()


def _wave_c_packed_and_polish_determinism(provider, case) -> dict:
    """Packed 4x16 sub-warp batch repeat determinism + parallel native polish determinism."""
    import numpy as np
    case_dict = {
        "case_id": "1a30",
        "scorer_v2_session": case["sess"],
        "ref_coords": case["ref_coords"],
        "heavy_mask": case["heavy_mask"],
        "bonds": case["bonds"],
        "rotatable_bonds": case["rotatable_bonds"],
    }
    pb = provider.prepare_hip_ils_batch(
        [case_dict], exhaustiveness=4, mc_steps=2, n_polish=4, mc_bfgs_iters=5
    )
    grid, _ = provider._grid_session_for_prepared(pb, 0.30, 3.0, use_cache=False)
    try:
        r1 = provider.invoke_search_abi_for_test(pb, grid, single_wrapper=False)
        r2 = provider.invoke_search_abi_for_test(pb, grid, single_wrapper=False)
        keys = (
            "ligand_basin_offsets", "basin_atom_offsets", "basin_coords",
            "basin_translation", "basin_quaternion", "basin_torsions",
            "basin_grid_energy", "basin_worker_id", "basin_step_id",
        )
        packed_det = all(np.array_equal(r1["raw"][k], r2["raw"][k]) for k in keys)
        out1 = provider.execute_prepared_hip_ils(pb, grid=grid, polish=True)
        out2 = provider.execute_prepared_hip_ils(pb, grid=grid, polish=True)
        p1 = out1["results"][0]["poses"]
        p2 = out2["results"][0]["poses"]
        polish_det = len(p1) == len(p2) and all(
            a["total_score"] == b["total_score"]
            and np.array_equal(a["coordinates"], b["coordinates"])
            and a["score_terms"] == b["score_terms"]
            for a, b in zip(p1, p2)
        )
        return {
            "total_workgroups": int(r1["stats"]["total_workgroups"]),
            "pack_factor": int(r1["stats"].get("pack_factor", 1)),
            "packed_blocks": int(r1["stats"].get("packed_blocks", 0)),
            "single_blocks": int(r1["stats"].get("single_blocks", 0)),
            "launch_blocks": int(r1["stats"].get("launch_blocks", 0)),
            "packed_search_repeat_bit_identical": bool(packed_det),
            "parallel_polish_repeat_bit_identical": bool(polish_det),
            "polish_pose_count": len(p1),
        }
    finally:
        grid.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/step9_waveC_parity.json")
    args = ap.parse_args()
    from betelgeuze_engine_v2.docking import hip_ils_provider as provider
    torch_before = "torch" in sys.modules
    probe = provider.probe()
    torch_after_import = "torch" in sys.modules
    if not probe.get("available", False):
        report = {
            "schema_id": SCHEMA_ID,
            "verdict": "fail_closed_unavailable",
            "probe": probe,
            "torch_before": torch_before,
            "torch_after_import": torch_after_import,
            "failures": ["provider_unavailable"],
            **CLAIM_FLAGS,
        }
        Path(args.out).write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
        return 2
    report = {
        "schema_id": SCHEMA_ID,
        "generated_at_unix": time.time(),
        "probe": probe,
        "zero_torch": not torch_before and not torch_after_import,
    }
    try:
        t0 = time.perf_counter()
        case = _case_1a30()
        report["grid_smooth_parity_real_1a30"] = _grid_smooth_parity(provider, case)
        report["grid_synthetic_rec_flags_5A"] = _synthetic_rec_flags_parity(provider)
        report["fixed_pose_parity_1a30"] = _fixed_pose_parity(provider, case)
        report["abi_determinism_and_wrapper"] = _abi_determinism_and_wrapper(provider, case)
        report["wave_c_packed_and_polish_determinism"] = _wave_c_packed_and_polish_determinism(provider, case)
        report["elapsed_sec"] = time.perf_counter() - t0
        gates = {
            "grid_smooth_le_1e_4": bool(report["grid_smooth_parity_real_1a30"]["gate_le_1e_4"]),
            "synthetic_rec_flags_le_1e_4": bool(report["grid_synthetic_rec_flags_5A"]["gate_le_1e_4"]),
            "fixed_pose_energy_le_1e_3": bool(report["fixed_pose_parity_1a30"]["gate_le_1e_3_same_state"]),
            "fixed_pose_deterministic": bool(all(r["deterministic_repeat"] for r in report["fixed_pose_parity_1a30"]["states"])),
            "wrapper_bit_identical": bool(report["abi_determinism_and_wrapper"]["batch_vs_single_wrapper_bit_identical"]),
            "search_deterministic": bool(report["abi_determinism_and_wrapper"]["repeat_deterministic_bit_identical"]),
            "zero_torch": bool(report["zero_torch"]),
            "packed_search_deterministic": bool(report["wave_c_packed_and_polish_determinism"]["packed_search_repeat_bit_identical"]),
            "parallel_polish_deterministic": bool(report["wave_c_packed_and_polish_determinism"]["parallel_polish_repeat_bit_identical"]),
        }
        report["gates"] = gates
        report["verdict"] = "pass" if all(gates.values()) else "gate_failure"
    except Exception as exc:
        import traceback
        report["verdict"] = "error"
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
        report["gates"] = {}
    report.update(CLAIM_FLAGS)
    Path(args.out).write_text(json.dumps(report, indent=2, allow_nan=False))
    print(json.dumps({k: report.get(k) for k in ("verdict", "gates", "elapsed_sec", "error") if k in report}, indent=2))
    return 0 if report.get("verdict") == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
