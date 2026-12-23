use numpy::{PyArray1, PyArray2, PyReadonlyArray2, PyReadonlyArray3};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use rayon::prelude::*;
use std::collections::HashMap;

const COULOMB_CONST_DIV_4: f64 = 332.0637 / 4.0;
const R_SAFE_EPS: f64 = 1.0e-12;

#[inline]
pub(crate) fn switch_and_deriv(r: f64, r_on: f64, r_cut: f64) -> (f64, f64) {
    if r <= r_on {
        (1.0, 0.0)
    } else if r >= r_cut {
        (0.0, 0.0)
    } else {
        let inv_span = 1.0 / (r_cut - r_on);
        let t = (r - r_on) * inv_span;
        let s = 1.0 - t * t * (3.0 - 2.0 * t);
        let ds = -6.0 * t * (1.0 - t) * inv_span;
        (s, ds)
    }
}

#[inline]
fn smoothstep_down(d: f64, lo: f64, hi: f64) -> (f64, f64) {
    if d <= lo {
        (1.0, 0.0)
    } else if d >= hi {
        (0.0, 0.0)
    } else {
        let inv_span = 1.0 / (hi - lo);
        let u = (d - lo) * inv_span;
        let val = 1.0 - u * u * (3.0 - 2.0 * u);
        let dval = -6.0 * u * (1.0 - u) * inv_span;
        (val, dval)
    }
}

#[inline]
fn smoothstep_up(x: f64, lo: f64, hi: f64) -> (f64, f64) {
    if x <= lo {
        (0.0, 0.0)
    } else if x >= hi {
        (1.0, 0.0)
    } else {
        let inv_span = 1.0 / (hi - lo);
        let u = (x - lo) * inv_span;
        let val = u * u * (3.0 - 2.0 * u);
        let dval = 6.0 * u * (1.0 - u) * inv_span;
        (val, dval)
    }
}

#[inline]
pub(crate) fn pair_base_terms(
    d: f64,
    is_hyd: bool,
    is_hb_nd: bool,
    w_g1: f64,
    w_g2: f64,
    w_rep: f64,
    w_hyd: f64,
    w_hb: f64,
    soft_core: bool,
    soft_rep_scale: f64,
) -> (f64, f64, f64, f64, f64, f64, f64) {
    // Returns (f_total, df_dd, e_g1, e_g2, e_rep, e_hyd, e_hb_nd)
    let g1 = (-4.0 * d * d).exp();
    let dg1 = -8.0 * d * g1;
    let z2 = (d - 3.0) * 0.5;
    let g2 = (-z2 * z2).exp();
    let dg2 = -z2 * g2;

    let (rep, drep) = if d < 0.0 {
        if soft_core {
            let denom = 1.0 - d; // > 1.0 since d < 0
            let val = soft_rep_scale * (d * d) / denom;
            let dval = soft_rep_scale * (2.0 * d - d * d) / (denom * denom);
            (val, dval)
        } else {
            (d * d, 2.0 * d)
        }
    } else {
        (0.0, 0.0)
    };

    let (hyd, dhyd) = if is_hyd {
        smoothstep_down(d, 0.5, 1.5)
    } else {
        (0.0, 0.0)
    };

    let (hb, dhb) = if is_hb_nd {
        smoothstep_down(d, -0.7, 0.0)
    } else {
        (0.0, 0.0)
    };

    let e_g1 = w_g1 * g1;
    let e_g2 = w_g2 * g2;
    let e_rep = w_rep * rep;
    let e_hyd = w_hyd * hyd;
    let e_hb = w_hb * hb;
    let f_tot = e_g1 + e_g2 + e_rep + e_hyd + e_hb;
    let df_dd = w_g1 * dg1 + w_g2 * dg2 + w_rep * drep + w_hyd * dhyd + w_hb * dhb;
    (f_tot, df_dd, e_g1, e_g2, e_rep, e_hyd, e_hb)
}

struct SpatialGrid {
    inv_cell: f64,
    cells: HashMap<(i32, i32, i32), Vec<usize>>,
}

impl SpatialGrid {
    fn build(coords: &[[f64; 3]], cell_size: f64) -> Self {
        let inv_cell = 1.0 / cell_size;
        let mut cells: HashMap<(i32, i32, i32), Vec<usize>> = HashMap::new();
        for (idx, p) in coords.iter().enumerate() {
            let key = (
                (p[0] * inv_cell).floor() as i32,
                (p[1] * inv_cell).floor() as i32,
                (p[2] * inv_cell).floor() as i32,
            );
            cells.entry(key).or_default().push(idx);
        }
        Self { inv_cell, cells }
    }

    #[inline]
    fn cell_key(&self, p: [f64; 3]) -> (i32, i32, i32) {
        (
            (p[0] * self.inv_cell).floor() as i32,
            (p[1] * self.inv_cell).floor() as i32,
            (p[2] * self.inv_cell).floor() as i32,
        )
    }
}

#[derive(Clone, Copy, Debug, Default)]
pub(crate) struct ScoreBreakdown {
    pub(crate) gauss1: f64,
    pub(crate) gauss2: f64,
    pub(crate) repulsion: f64,
    pub(crate) hydrophobic: f64,
    pub(crate) hbond: f64,
    pub(crate) elec: f64,
    pub(crate) internal: f64,
    pub(crate) box_wall: f64,
    pub(crate) total_score: f64,
    pub(crate) hbond_count: usize,
    pub(crate) hydrophobic_count: usize,
    pub(crate) clash_count: usize,
}

#[pyclass(frozen)]
pub struct NativeScorerV2Context {
    // Full ligand atom count (includes H for directional H-bonds and optional elec)
    pub(crate) n_lig_total: usize,
    // Ligand heavy atom indices into full ligand coordinates
    pub(crate) lig_heavy_indices: Vec<usize>,
    pub(crate) lig_heavy_radii: Vec<f64>,
    pub(crate) lig_heavy_vdw: Vec<f64>,
    pub(crate) lig_heavy_hyd: Vec<bool>,
    pub(crate) lig_heavy_donor: Vec<bool>,
    pub(crate) lig_heavy_acceptor: Vec<bool>,
    // For each heavy atom index `hi` (0..n_lig_heavy), list of attached polar H indices in full ligand coords
    pub(crate) lig_heavy_donor_hs: Vec<Vec<usize>>,

    // Receptor heavy atom data
    pub(crate) rec_heavy_coords: Vec<[f64; 3]>,
    pub(crate) rec_heavy_radii: Vec<f64>,
    pub(crate) rec_heavy_vdw: Vec<f64>,
    pub(crate) rec_heavy_hyd: Vec<bool>,
    pub(crate) rec_heavy_donor: Vec<bool>,
    pub(crate) rec_heavy_acceptor: Vec<bool>,
    pub(crate) rec_heavy_metal: Vec<bool>,
    // For each receptor heavy atom index `rj`, list of attached polar H coordinates
    pub(crate) rec_heavy_donor_h_coords: Vec<Vec<[f64; 3]>>,
    rec_heavy_grid: SpatialGrid,

    // All-atom electrostatic data (only populated/used when w_elec != 0)
    pub(crate) lig_charges: Vec<f64>,
    pub(crate) rec_all_coords: Vec<[f64; 3]>,
    pub(crate) rec_all_charges: Vec<f64>,
    rec_elec_grid: SpatialGrid,

    // Strictly upper-triangular ligand heavy internal pairs: (hi, hk) with hi < hk
    pub(crate) internal_pairs: Vec<(usize, usize)>,
    // Pure-repulsive Pauli core guard pairs in full ligand indices: (li, lk, r_core)
    // Covers heavy 1-4 pairs (graph_dist==3) and H-involving internal pairs (graph_dist>=4).
    pub(crate) internal_rep_only_pairs: Vec<(usize, usize, f64)>,
    // Subset of internal_rep_only_pairs involving ONLY heavy atoms (for fast heavy-only MC loop).
    pub(crate) internal_rep_heavy_only_pairs: Vec<(usize, usize, f64)>,

    // Pocket box center & half extents
    pub(crate) box_center: [f64; 3],
    pub(crate) box_half: [f64; 3],

    // Parameters
    pub(crate) r_on: f64,
    pub(crate) r_cut: f64,
    pub(crate) w_g1: f64,
    pub(crate) w_g2: f64,
    pub(crate) w_rep: f64,
    pub(crate) w_hyd: f64,
    pub(crate) w_hb: f64,
    pub(crate) w_elec: f64,
    pub(crate) w_box: f64,
    pub(crate) soft_rep_scale: f64,
    pub(crate) core_vdw_ratio: f64,
    pub(crate) w_core: f64,
    pub(crate) directional_hbond: bool,
}

impl NativeScorerV2Context {
    /// Evaluate ligand internal energy + pocket soft box wall into an existing gradient buffer
    /// (adds to `grad`, does NOT zero it) for zero-allocation grid-accelerated ILS steps.
    pub(crate) fn eval_internal_and_box_add(
        &self,
        lig_coords: &[[f64; 3]],
        soft_core: bool,
        compute_grad: bool,
        heavy_only: bool,
        grad: &mut [[f64; 3]],
    ) -> (f64, f64) {
        let r_cut_sq = self.r_cut * self.r_cut;
        let w_g1 = self.w_g1;
        let w_g2 = self.w_g2;
        let w_rep = self.w_rep;
        let w_hyd = self.w_hyd;
        let w_hb = self.w_hb;
        let r_on = self.r_on;
        let r_cut = self.r_cut;
        let soft_scale = self.soft_rep_scale;
        let core_ratio = self.core_vdw_ratio;
        let w_core_eff = if soft_core { 0.25 * self.w_core } else { self.w_core };

        let mut e_internal = 0.0;
        for &(hi, hk) in &self.internal_pairs {
            let li = self.lig_heavy_indices[hi];
            let lk = self.lig_heavy_indices[hk];
            let pi = lig_coords[li];
            let pk = lig_coords[lk];
            let ux = pi[0] - pk[0];
            let uy = pi[1] - pk[1];
            let uz = pi[2] - pk[2];
            let r2 = ux * ux + uy * uy + uz * uz;
            if r2 >= r_cut_sq {
                continue;
            }
            let r = r2.sqrt();
            let inv_r = if r > R_SAFE_EPS { 1.0 / r } else { 0.0 };
            let d = r - (self.lig_heavy_radii[hi] + self.lig_heavy_radii[hk]);
            let (s, ds) = switch_and_deriv(r, r_on, r_cut);
            let is_hyd = self.lig_heavy_hyd[hi] && self.lig_heavy_hyd[hk];
            let is_hb = (self.lig_heavy_donor[hi] && self.lig_heavy_acceptor[hk])
                || (self.lig_heavy_acceptor[hi] && self.lig_heavy_donor[hk]);
            let (mut f_tot, mut df_dd, _, _, _, _, _) = pair_base_terms(
                d, is_hyd, is_hb, w_g1, w_g2, w_rep, w_hyd, w_hb, soft_core, soft_scale,
            );
            if w_core_eff > 0.0 {
                let r_core = core_ratio * (self.lig_heavy_vdw[hi] + self.lig_heavy_vdw[hk]);
                if r < r_core {
                    let pen = r_core - r;
                    let e_core = w_core_eff * pen * pen;
                    f_tot += e_core;
                    df_dd += -2.0 * w_core_eff * pen;
                }
            }
            e_internal += s * f_tot;
            if compute_grad && inv_r > 0.0 {
                let coeff = (ds * f_tot + s * df_dd) * inv_r;
                let gx = coeff * ux;
                let gy = coeff * uy;
                let gz = coeff * uz;
                grad[li][0] += gx;
                grad[li][1] += gy;
                grad[li][2] += gz;
                grad[lk][0] -= gx;
                grad[lk][1] -= gy;
                grad[lk][2] -= gz;
            }
        }

        if w_core_eff > 0.0 {
            let rep_pairs = if heavy_only {
                &self.internal_rep_heavy_only_pairs
            } else {
                &self.internal_rep_only_pairs
            };
            for &(li, lk, r_core) in rep_pairs {
                let pi = lig_coords[li];
                let pk = lig_coords[lk];
                let ux = pi[0] - pk[0];
                let uy = pi[1] - pk[1];
                let uz = pi[2] - pk[2];
                let r2 = ux * ux + uy * uy + uz * uz;
                if r2 >= r_core * r_core {
                    continue;
                }
                let r = r2.sqrt();
                let pen = r_core - r;
                e_internal += w_core_eff * pen * pen;
                if compute_grad && r > R_SAFE_EPS {
                    let coeff = (-2.0 * w_core_eff * pen) / r;
                    let gx = coeff * ux;
                    let gy = coeff * uy;
                    let gz = coeff * uz;
                    grad[li][0] += gx;
                    grad[li][1] += gy;
                    grad[li][2] += gz;
                    grad[lk][0] -= gx;
                    grad[lk][1] -= gy;
                    grad[lk][2] -= gz;
                }
            }
        }

        let mut e_box = 0.0;
        if self.w_box != 0.0 {
            let wb = self.w_box;
            for &li in &self.lig_heavy_indices {
                let p = lig_coords[li];
                for axis in 0..3 {
                    let delta = p[axis] - self.box_center[axis];
                    let excess = delta.abs() - self.box_half[axis];
                    if excess > 0.0 {
                        e_box += wb * excess * excess;
                        if compute_grad {
                            let sign = if delta >= 0.0 { 1.0 } else { -1.0 };
                            grad[li][axis] += 2.0 * wb * excess * sign;
                        }
                    }
                }
            }
        }
        (e_internal, e_box)
    }

    pub(crate) fn eval_core(
        &self,
        lig_coords: &[[f64; 3]],
        soft_core: bool,
        compute_grad: bool,
    ) -> (ScoreBreakdown, Vec<[f64; 3]>) {
        let mut bd = ScoreBreakdown::default();
        let mut grad = if compute_grad {
            vec![[0.0f64; 3]; self.n_lig_total]
        } else {
            Vec::new()
        };

        let r_cut_sq = self.r_cut * self.r_cut;
        let w_g1 = self.w_g1;
        let w_g2 = self.w_g2;
        let w_rep = self.w_rep;
        let w_hyd = self.w_hyd;
        let w_hb = self.w_hb;
        let r_on = self.r_on;
        let r_cut = self.r_cut;
        let soft_scale = self.soft_rep_scale;
        let core_ratio = self.core_vdw_ratio;
        let w_core_eff = if soft_core { 0.25 * self.w_core } else { self.w_core };
        let dir_hb = self.directional_hbond;

        // 1. Intermolecular heavy-atom interactions
        for hi in 0..self.lig_heavy_indices.len() {
            let li = self.lig_heavy_indices[hi];
            let lp = lig_coords[li];
            let lr = self.lig_heavy_radii[hi];
            let l_vdw = self.lig_heavy_vdw[hi];
            let l_hyd = self.lig_heavy_hyd[hi];
            let l_don = self.lig_heavy_donor[hi];
            let l_acc = self.lig_heavy_acceptor[hi];
            let (cx, cy, cz) = self.rec_heavy_grid.cell_key(lp);

            for dx in -1..=1 {
                for dy in -1..=1 {
                    for dz in -1..=1 {
                        let Some(bucket) = self.rec_heavy_grid.cells.get(&(cx + dx, cy + dy, cz + dz)) else {
                            continue;
                        };
                        for &rj in bucket {
                            let rp = self.rec_heavy_coords[rj];
                            let ux = lp[0] - rp[0];
                            let uy = lp[1] - rp[1];
                            let uz = lp[2] - rp[2];
                            let r2 = ux * ux + uy * uy + uz * uz;
                            if r2 >= r_cut_sq {
                                continue;
                            }
                            let r = r2.sqrt();
                            let inv_r = if r > R_SAFE_EPS { 1.0 / r } else { 0.0 };
                            let d = r - (lr + self.rec_heavy_radii[rj]);
                            let (s, ds) = switch_and_deriv(r, r_on, r_cut);
                            let is_hyd = l_hyd && self.rec_heavy_hyd[rj];
                            let is_metal_hb = l_acc && self.rec_heavy_metal[rj];
                            let is_l_don_r_acc = l_don && self.rec_heavy_acceptor[rj];
                            let is_r_don_l_acc = l_acc && self.rec_heavy_donor[rj] && !self.rec_heavy_metal[rj];
                            let is_hb_any = is_metal_hb || is_l_don_r_acc || is_r_don_l_acc;
                            let is_hb_nd = if dir_hb { is_metal_hb } else { is_hb_any };

                            let (mut f_tot, mut df_dd, eg1, eg2, mut erep, ehyd, ehb_nd) = pair_base_terms(
                                d, is_hyd, is_hb_nd, w_g1, w_g2, w_rep, w_hyd, w_hb, soft_core,
                                soft_scale,
                            );

                            // C^1 Pauli core exclusion wall for non-metal pairs below core_ratio * (vdw_i + vdw_j)
                            if w_core_eff > 0.0 && !self.rec_heavy_metal[rj] {
                                let r_core = core_ratio * (l_vdw + self.rec_heavy_vdw[rj]);
                                if r < r_core {
                                    let pen = r_core - r; // > 0
                                    let e_core = w_core_eff * pen * pen;
                                    let de_core_dr = -2.0 * w_core_eff * pen;
                                    erep += e_core;
                                    f_tot += e_core;
                                    df_dd += de_core_dr;
                                }
                            }

                            bd.gauss1 += s * eg1;
                            bd.gauss2 += s * eg2;
                            bd.repulsion += s * erep;
                            bd.hydrophobic += s * ehyd;
                            bd.hbond += s * ehb_nd;
                            if is_hyd && d < 1.5 {
                                bd.hydrophobic_count += 1;
                            }
                            if is_hb_nd && d < 0.0 {
                                bd.hbond_count += 1;
                            }
                            if d < -0.6 && !self.rec_heavy_metal[rj] {
                                bd.clash_count += 1;
                            }

                            if compute_grad && inv_r > 0.0 {
                                let d_tot_dr = ds * f_tot + s * df_dd;
                                let coeff = d_tot_dr * inv_r;
                                grad[li][0] += coeff * ux;
                                grad[li][1] += coeff * uy;
                                grad[li][2] += coeff * uz;
                            }

                            // Directional H-bond contributions (strictly C^1 analytic grad)
                            if dir_hb && !is_metal_hb && (is_l_don_r_acc || is_r_don_l_acc) && d < 0.0 {
                                let (br, dbr) = smoothstep_down(d, -0.7, 0.0);
                                if br > 0.0 {
                                    // Case A: Ligand is donor (D = li, H = h_idx in ligand), Receptor is acceptor (A = rp)
                                    if is_l_don_r_acc {
                                        for &h_idx in &self.lig_heavy_donor_hs[hi] {
                                            let hp = lig_coords[h_idx];
                                            let d1x = lp[0] - hp[0];
                                            let d1y = lp[1] - hp[1];
                                            let d1z = lp[2] - hp[2];
                                            let l1 = (d1x * d1x + d1y * d1y + d1z * d1z).sqrt();
                                            let d2x = rp[0] - hp[0];
                                            let d2y = rp[1] - hp[1];
                                            let d2z = rp[2] - hp[2];
                                            let l2 = (d2x * d2x + d2y * d2y + d2z * d2z).sqrt();
                                            if l1 <= R_SAFE_EPS || l2 <= R_SAFE_EPS {
                                                continue;
                                            }
                                            let v1x = d1x / l1;
                                            let v1y = d1y / l1;
                                            let v1z = d1z / l1;
                                            let v2x = d2x / l2;
                                            let v2y = d2y / l2;
                                            let v2z = d2z / l2;
                                            let cos_th = (v1x * v2x + v1y * v2y + v1z * v2z).clamp(-1.0, 1.0);
                                            let (ang, dang_dnegcos) = smoothstep_up(-cos_th, 0.5, 1.0);
                                            if ang <= 0.0 && dang_dnegcos == 0.0 {
                                                continue;
                                            }
                                            let e_term = s * w_hb * br * ang;
                                            bd.hbond += e_term;
                                            if ang > 0.0 {
                                                bd.hbond_count += 1;
                                            }
                                            if compute_grad {
                                                // Radial derivative wrt li
                                                if inv_r > 0.0 {
                                                    let dr_coeff = (ds * br + s * dbr) * w_hb * ang * inv_r;
                                                    grad[li][0] += dr_coeff * ux;
                                                    grad[li][1] += dr_coeff * uy;
                                                    grad[li][2] += dr_coeff * uz;
                                                }
                                                // Angular derivative wrt D=li and H=h_idx
                                                if dang_dnegcos != 0.0 {
                                                    let alpha = s * w_hb * br * (-dang_dnegcos); // dE/d(cos_th)
                                                    let g_dx = (v2x - cos_th * v1x) / l1;
                                                    let g_dy = (v2y - cos_th * v1y) / l1;
                                                    let g_dz = (v2z - cos_th * v1z) / l1;
                                                    let g_ax = (v1x - cos_th * v2x) / l2;
                                                    let g_ay = (v1y - cos_th * v2y) / l2;
                                                    let g_az = (v1z - cos_th * v2z) / l2;
                                                    grad[li][0] += alpha * g_dx;
                                                    grad[li][1] += alpha * g_dy;
                                                    grad[li][2] += alpha * g_dz;
                                                    grad[h_idx][0] -= alpha * (g_dx + g_ax);
                                                    grad[h_idx][1] -= alpha * (g_dy + g_ay);
                                                    grad[h_idx][2] -= alpha * (g_dz + g_az);
                                                }
                                            }
                                        }
                                    }
                                    // Case B: Receptor is donor (D = rp, H = hp fixed), Ligand is acceptor (A = li)
                                    if is_r_don_l_acc {
                                        for &hp in &self.rec_heavy_donor_h_coords[rj] {
                                            let d1x = rp[0] - hp[0];
                                            let d1y = rp[1] - hp[1];
                                            let d1z = rp[2] - hp[2];
                                            let l1 = (d1x * d1x + d1y * d1y + d1z * d1z).sqrt();
                                            let d2x = lp[0] - hp[0];
                                            let d2y = lp[1] - hp[1];
                                            let d2z = lp[2] - hp[2];
                                            let l2 = (d2x * d2x + d2y * d2y + d2z * d2z).sqrt();
                                            if l1 <= R_SAFE_EPS || l2 <= R_SAFE_EPS {
                                                continue;
                                            }
                                            let v1x = d1x / l1;
                                            let v1y = d1y / l1;
                                            let v1z = d1z / l1;
                                            let v2x = d2x / l2;
                                            let v2y = d2y / l2;
                                            let v2z = d2z / l2;
                                            let cos_th = (v1x * v2x + v1y * v2y + v1z * v2z).clamp(-1.0, 1.0);
                                            let (ang, dang_dnegcos) = smoothstep_up(-cos_th, 0.5, 1.0);
                                            if ang <= 0.0 && dang_dnegcos == 0.0 {
                                                continue;
                                            }
                                            let e_term = s * w_hb * br * ang;
                                            bd.hbond += e_term;
                                            if ang > 0.0 {
                                                bd.hbond_count += 1;
                                            }
                                            if compute_grad {
                                                if inv_r > 0.0 {
                                                    let dr_coeff = (ds * br + s * dbr) * w_hb * ang * inv_r;
                                                    grad[li][0] += dr_coeff * ux;
                                                    grad[li][1] += dr_coeff * uy;
                                                    grad[li][2] += dr_coeff * uz;
                                                }
                                                if dang_dnegcos != 0.0 {
                                                    let alpha = s * w_hb * br * (-dang_dnegcos);
                                                    let g_ax = (v1x - cos_th * v2x) / l2;
                                                    let g_ay = (v1y - cos_th * v2y) / l2;
                                                    let g_az = (v1z - cos_th * v2z) / l2;
                                                    grad[li][0] += alpha * g_ax;
                                                    grad[li][1] += alpha * g_ay;
                                                    grad[li][2] += alpha * g_az;
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // 2. Optional distance-dependent electrostatics (w_elec != 0)
        if self.w_elec != 0.0 {
            let w_elec = self.w_elec;
            for li in 0..self.n_lig_total {
                let ql = self.lig_charges[li];
                if ql == 0.0 {
                    continue;
                }
                let lp = lig_coords[li];
                let (cx, cy, cz) = self.rec_elec_grid.cell_key(lp);
                for dx in -1..=1 {
                    for dy in -1..=1 {
                        for dz in -1..=1 {
                            let Some(bucket) = self.rec_elec_grid.cells.get(&(cx + dx, cy + dy, cz + dz)) else {
                                continue;
                            };
                            for &rj in bucket {
                                let qr = self.rec_all_charges[rj];
                                if qr == 0.0 {
                                    continue;
                                }
                                let rp = self.rec_all_coords[rj];
                                let ux = lp[0] - rp[0];
                                let uy = lp[1] - rp[1];
                                let uz = lp[2] - rp[2];
                                let r2 = ux * ux + uy * uy + uz * uz;
                                if r2 >= r_cut_sq {
                                    continue;
                                }
                                let r = r2.sqrt();
                                let (s, ds) = switch_and_deriv(r, r_on, r_cut);
                                let qprod = w_elec * COULOMB_CONST_DIV_4 * ql * qr;
                                let denom = r2 + 1.0;
                                let e_val = qprod / denom;
                                bd.elec += s * e_val;
                                if compute_grad && r > R_SAFE_EPS {
                                    let de_dr = -2.0 * r * qprod / (denom * denom);
                                    let coeff = (ds * e_val + s * de_dr) / r;
                                    grad[li][0] += coeff * ux;
                                    grad[li][1] += coeff * uy;
                                    grad[li][2] += coeff * uz;
                                }
                            }
                        }
                    }
                }
            }
        }

        // 3. Ligand internal energy (strictly upper-triangular heavy pairs: hi < hk, graph_dist >= 4, not same rigid group)
        for &(hi, hk) in &self.internal_pairs {
            let li = self.lig_heavy_indices[hi];
            let lk = self.lig_heavy_indices[hk];
            let pi = lig_coords[li];
            let pk = lig_coords[lk];
            let ux = pi[0] - pk[0];
            let uy = pi[1] - pk[1];
            let uz = pi[2] - pk[2];
            let r2 = ux * ux + uy * uy + uz * uz;
            if r2 >= r_cut_sq {
                continue;
            }
            let r = r2.sqrt();
            let inv_r = if r > R_SAFE_EPS { 1.0 / r } else { 0.0 };
            let d = r - (self.lig_heavy_radii[hi] + self.lig_heavy_radii[hk]);
            let (s, ds) = switch_and_deriv(r, r_on, r_cut);
            let is_hyd = self.lig_heavy_hyd[hi] && self.lig_heavy_hyd[hk];
            let is_hb = (self.lig_heavy_donor[hi] && self.lig_heavy_acceptor[hk])
                || (self.lig_heavy_acceptor[hi] && self.lig_heavy_donor[hk]);
            let (mut f_tot, mut df_dd, _, _, _, _, _) = pair_base_terms(
                d, is_hyd, is_hb, w_g1, w_g2, w_rep, w_hyd, w_hb, soft_core, soft_scale,
            );
            // Hotfix 3.0b: Apply identical C^1 Pauli Core exclusion wall to internal heavy pairs
            if w_core_eff > 0.0 {
                let r_core = core_ratio * (self.lig_heavy_vdw[hi] + self.lig_heavy_vdw[hk]);
                if r < r_core {
                    let pen = r_core - r;
                    let e_core = w_core_eff * pen * pen;
                    f_tot += e_core;
                    df_dd += -2.0 * w_core_eff * pen;
                }
            }
            bd.internal += s * f_tot;
            if compute_grad && inv_r > 0.0 {
                let coeff = (ds * f_tot + s * df_dd) * inv_r;
                let gx = coeff * ux;
                let gy = coeff * uy;
                let gz = coeff * uz;
                grad[li][0] += gx;
                grad[li][1] += gy;
                grad[li][2] += gz;
                grad[lk][0] -= gx;
                grad[lk][1] -= gy;
                grad[lk][2] -= gz;
            }
        }

        // 3b. Pure-repulsive Pauli Core guard for heavy 1-4 and H-involving internal pairs
        if w_core_eff > 0.0 {
            for &(li, lk, r_core) in &self.internal_rep_only_pairs {
                let pi = lig_coords[li];
                let pk = lig_coords[lk];
                let ux = pi[0] - pk[0];
                let uy = pi[1] - pk[1];
                let uz = pi[2] - pk[2];
                let r2 = ux * ux + uy * uy + uz * uz;
                if r2 >= r_core * r_core {
                    continue;
                }
                let r = r2.sqrt();
                let pen = r_core - r;
                let e_core = w_core_eff * pen * pen;
                bd.internal += e_core;
                if compute_grad && r > R_SAFE_EPS {
                    let coeff = (-2.0 * w_core_eff * pen) / r;
                    let gx = coeff * ux;
                    let gy = coeff * uy;
                    let gz = coeff * uz;
                    grad[li][0] += gx;
                    grad[li][1] += gy;
                    grad[li][2] += gz;
                    grad[lk][0] -= gx;
                    grad[lk][1] -= gy;
                    grad[lk][2] -= gz;
                }
            }
        }

        // 4. Zero-inside soft pocket box wall
        if self.w_box != 0.0 {
            let wb = self.w_box;
            for &li in &self.lig_heavy_indices {
                let p = lig_coords[li];
                for axis in 0..3 {
                    let delta = p[axis] - self.box_center[axis];
                    let excess = delta.abs() - self.box_half[axis];
                    if excess > 0.0 {
                        bd.box_wall += wb * excess * excess;
                        if compute_grad {
                            let sign = if delta >= 0.0 { 1.0 } else { -1.0 };
                            grad[li][axis] += 2.0 * wb * excess * sign;
                        }
                    }
                }
            }
        }

        bd.total_score =
            bd.gauss1 + bd.gauss2 + bd.repulsion + bd.hydrophobic + bd.hbond + bd.elec + bd.internal + bd.box_wall;
        (bd, grad)
    }
}

#[pymethods]
impl NativeScorerV2Context {
    #[new]
    #[allow(clippy::too_many_arguments)]
    fn new(
        n_lig_total: usize,
        lig_heavy_indices: Vec<usize>,
        lig_heavy_radii: Vec<f64>,
        lig_heavy_vdw: Vec<f64>,
        lig_heavy_hyd: Vec<bool>,
        lig_heavy_donor: Vec<bool>,
        lig_heavy_acceptor: Vec<bool>,
        lig_heavy_donor_hs: Vec<Vec<usize>>,
        rec_heavy_coords: PyReadonlyArray2<f64>,
        rec_heavy_radii: Vec<f64>,
        rec_heavy_vdw: Vec<f64>,
        rec_heavy_hyd: Vec<bool>,
        rec_heavy_donor: Vec<bool>,
        rec_heavy_acceptor: Vec<bool>,
        rec_heavy_metal: Vec<bool>,
        rec_heavy_donor_h_coords: Vec<Vec<[f64; 3]>>,
        lig_charges: Vec<f64>,
        rec_all_coords: PyReadonlyArray2<f64>,
        rec_all_charges: Vec<f64>,
        internal_pairs: Vec<(usize, usize)>,
        internal_rep_only_pairs: Vec<(usize, usize, f64)>,
        box_center: [f64; 3],
        box_half: [f64; 3],
        r_on: f64,
        r_cut: f64,
        w_g1: f64,
        w_g2: f64,
        w_rep: f64,
        w_hyd: f64,
        w_hb: f64,
        w_elec: f64,
        w_box: f64,
        soft_rep_scale: f64,
        core_vdw_ratio: f64,
        w_core: f64,
        directional_hbond: bool,
    ) -> PyResult<Self> {
        let n_lh = lig_heavy_indices.len();
        if lig_heavy_radii.len() != n_lh
            || lig_heavy_vdw.len() != n_lh
            || lig_heavy_hyd.len() != n_lh
            || lig_heavy_donor.len() != n_lh
            || lig_heavy_acceptor.len() != n_lh
            || lig_heavy_donor_hs.len() != n_lh
        {
            return Err(PyValueError::new_err("ligand heavy array length mismatch"));
        }
        let mut is_lig_heavy = vec![false; n_lig_total];
        for &idx in &lig_heavy_indices {
            if idx >= n_lig_total {
                return Err(PyValueError::new_err("ligand heavy index out of bounds"));
            }
            is_lig_heavy[idx] = true;
        }
        let internal_rep_heavy_only_pairs: Vec<(usize, usize, f64)> = internal_rep_only_pairs
            .iter()
            .copied()
            .filter(|&(a, b, _)| is_lig_heavy[a] && is_lig_heavy[b])
            .collect();
        for hs in &lig_heavy_donor_hs {
            for &h in hs {
                if h >= n_lig_total {
                    return Err(PyValueError::new_err("ligand donor H index out of bounds"));
                }
            }
        }
        for &(a, b) in &internal_pairs {
            if a >= b || b >= n_lh {
                return Err(PyValueError::new_err(
                    "internal_pairs must be strictly upper-triangular (i < k < n_lig_heavy)",
                ));
            }
        }
        for &(a, b, rc) in &internal_rep_only_pairs {
            if a >= b || b >= n_lig_total || !rc.is_finite() || rc <= 0.0 {
                return Err(PyValueError::new_err(
                    "internal_rep_only_pairs must have a < b < n_lig_total and positive finite r_core",
                ));
            }
        }
        let rh_arr = rec_heavy_coords.as_array();
        if rh_arr.ndim() != 2 || rh_arr.shape()[1] != 3 {
            return Err(PyValueError::new_err("rec_heavy_coords must have shape (M, 3)"));
        }
        let n_rh = rh_arr.shape()[0];
        if rec_heavy_radii.len() != n_rh
            || rec_heavy_vdw.len() != n_rh
            || rec_heavy_hyd.len() != n_rh
            || rec_heavy_donor.len() != n_rh
            || rec_heavy_acceptor.len() != n_rh
            || rec_heavy_metal.len() != n_rh
            || rec_heavy_donor_h_coords.len() != n_rh
        {
            return Err(PyValueError::new_err("receptor heavy array length mismatch"));
        }
        let mut rh_vec = Vec::with_capacity(n_rh);
        for i in 0..n_rh {
            rh_vec.push([rh_arr[[i, 0]], rh_arr[[i, 1]], rh_arr[[i, 2]]]);
        }

        let ra_arr = rec_all_coords.as_array();
        if ra_arr.ndim() != 2 || ra_arr.shape()[1] != 3 {
            return Err(PyValueError::new_err("rec_all_coords must have shape (M_all, 3)"));
        }
        let n_ra = ra_arr.shape()[0];
        if rec_all_charges.len() != n_ra || lig_charges.len() != n_lig_total {
            return Err(PyValueError::new_err("charge array length mismatch"));
        }
        let mut ra_vec = Vec::with_capacity(n_ra);
        if w_elec != 0.0 {
            for i in 0..n_ra {
                ra_vec.push([ra_arr[[i, 0]], ra_arr[[i, 1]], ra_arr[[i, 2]]]);
            }
        }

        if r_on <= 0.0 || r_cut <= r_on || !r_cut.is_finite() {
            return Err(PyValueError::new_err("invalid r_on / r_cut"));
        }

        let rec_heavy_grid = SpatialGrid::build(&rh_vec, r_cut);
        let rec_elec_grid = SpatialGrid::build(&ra_vec, r_cut);

        Ok(Self {
            n_lig_total,
            lig_heavy_indices,
            lig_heavy_radii,
            lig_heavy_vdw,
            lig_heavy_hyd,
            lig_heavy_donor,
            lig_heavy_acceptor,
            lig_heavy_donor_hs,
            rec_heavy_coords: rh_vec,
            rec_heavy_radii,
            rec_heavy_vdw,
            rec_heavy_hyd,
            rec_heavy_donor,
            rec_heavy_acceptor,
            rec_heavy_metal,
            rec_heavy_donor_h_coords,
            rec_heavy_grid,
            lig_charges,
            rec_all_coords: ra_vec,
            rec_all_charges,
            rec_elec_grid,
            internal_pairs,
            internal_rep_only_pairs,
            internal_rep_heavy_only_pairs,
            box_center,
            box_half,
            r_on,
            r_cut,
            w_g1,
            w_g2,
            w_rep,
            w_hyd,
            w_hb,
            w_elec,
            w_box,
            soft_rep_scale,
            core_vdw_ratio,
            w_core,
            directional_hbond,
        })
    }

    #[pyo3(signature = (coords, soft_core=false))]
    fn score_terms<'py>(
        &self,
        py: Python<'py>,
        coords: PyReadonlyArray2<f64>,
        soft_core: bool,
    ) -> PyResult<&'py PyDict> {
        let arr = coords.as_array();
        if arr.ndim() != 2 || arr.shape()[0] != self.n_lig_total || arr.shape()[1] != 3 {
            return Err(PyValueError::new_err("coords shape mismatch"));
        }
        let mut pts = Vec::with_capacity(self.n_lig_total);
        for i in 0..self.n_lig_total {
            pts.push([arr[[i, 0]], arr[[i, 1]], arr[[i, 2]]]);
        }
        let (bd, _) = self.eval_core(&pts, soft_core, false);
        let d = PyDict::new(py);
        d.set_item("gauss1", bd.gauss1)?;
        d.set_item("gauss2", bd.gauss2)?;
        d.set_item("repulsion", bd.repulsion)?;
        d.set_item("hydrophobic", bd.hydrophobic)?;
        d.set_item("hbond", bd.hbond)?;
        d.set_item("elec", bd.elec)?;
        d.set_item("internal", bd.internal)?;
        d.set_item("box_wall", bd.box_wall)?;
        d.set_item("total_score", bd.total_score)?;
        d.set_item("hbond_count", bd.hbond_count)?;
        d.set_item("hydrophobic_count", bd.hydrophobic_count)?;
        d.set_item("clash_count", bd.clash_count)?;
        Ok(d)
    }

    #[pyo3(signature = (coords, soft_core=false))]
    fn score_and_grad<'py>(
        &self,
        py: Python<'py>,
        coords: PyReadonlyArray2<f64>,
        soft_core: bool,
    ) -> PyResult<(f64, &'py PyArray2<f64>)> {
        let arr = coords.as_array();
        if arr.ndim() != 2 || arr.shape()[0] != self.n_lig_total || arr.shape()[1] != 3 {
            return Err(PyValueError::new_err("coords shape mismatch"));
        }
        let mut pts = Vec::with_capacity(self.n_lig_total);
        for i in 0..self.n_lig_total {
            pts.push([arr[[i, 0]], arr[[i, 1]], arr[[i, 2]]]);
        }
        let (bd, grad) = self.eval_core(&pts, soft_core, true);
        let mut flat = Vec::with_capacity(self.n_lig_total * 3);
        for g in grad {
            flat.push(g[0]);
            flat.push(g[1]);
            flat.push(g[2]);
        }
        let arr2 = PyArray1::from_vec(py, flat).reshape([self.n_lig_total, 3])?;
        Ok((bd.total_score, arr2))
    }

    #[pyo3(signature = (coords_batch, soft_core=false))]
    fn score_batch<'py>(
        &self,
        py: Python<'py>,
        coords_batch: PyReadonlyArray3<f64>,
        soft_core: bool,
    ) -> PyResult<&'py PyArray1<f64>> {
        let arr = coords_batch.as_array();
        if arr.ndim() != 3 || arr.shape()[1] != self.n_lig_total || arr.shape()[2] != 3 {
            return Err(PyValueError::new_err("coords_batch shape mismatch"));
        }
        let batch_n = arr.shape()[0];
        let mut poses: Vec<Vec<[f64; 3]>> = Vec::with_capacity(batch_n);
        for b in 0..batch_n {
            let mut pts = Vec::with_capacity(self.n_lig_total);
            for i in 0..self.n_lig_total {
                pts.push([arr[[b, i, 0]], arr[[b, i, 1]], arr[[b, i, 2]]]);
            }
            poses.push(pts);
        }
        let scores: Vec<f64> = py.allow_threads(|| {
            poses
                .par_iter()
                .map(|pts| self.eval_core(pts, soft_core, false).0.total_score)
                .collect()
        });
        Ok(PyArray1::from_vec(py, scores))
    }
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_class::<NativeScorerV2Context>()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn smoothstep_and_switch_c1_continuity() {
        let eps = 1.0e-7;
        for &r in &[6.5, 7.25, 8.0] {
            let (s_m, _) = switch_and_deriv(r - eps, 6.5, 8.0);
            let (s_p, _) = switch_and_deriv(r + eps, 6.5, 8.0);
            let (_, ds) = switch_and_deriv(r, 6.5, 8.0);
            let fd = (s_p - s_m) / (2.0 * eps);
            assert!((ds - fd).abs() < 1.0e-6, "r={r} ds={ds} fd={fd}");
        }
        for &d in &[-0.7, -0.35, 0.0, 0.5, 1.0, 1.5] {
            let (f_m, _, _, _, _, _, _) = pair_base_terms(
                d - eps, true, true, -0.035579, -0.005156, 0.840245, -0.035069, -0.587439, false, 0.25,
            );
            let (f_p, _, _, _, _, _, _) = pair_base_terms(
                d + eps, true, true, -0.035579, -0.005156, 0.840245, -0.035069, -0.587439, false, 0.25,
            );
            let (_, df, _, _, _, _, _) = pair_base_terms(
                d, true, true, -0.035579, -0.005156, 0.840245, -0.035069, -0.587439, false, 0.25,
            );
            let fd = (f_p - f_m) / (2.0 * eps);
            assert!((df - fd).abs() < 1.0e-6, "d={d} df={df} fd={fd}");
        }
    }
}
