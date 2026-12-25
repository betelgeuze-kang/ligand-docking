//! Native opt-in flexible sidechain joint evaluator (Wave C, task #5B).
//!
//! This module is declared as a child module of ``scorer_v2`` and registered
//! from ``scorer_v2::register`` so no change to ``lib.rs`` is required.  It
//! provides:
//!   * an exact f64 analytic evaluator for ligand-flexible-sidechain pair
//!     interactions, flexible-sidechain/static-background steric pair terms,
//!     and inter-residue flexible sidechain steric pair terms;
//!   * a reusable ligand-flex pair kernel consumed by ``affinity_grid.rs`` so
//!     the static 3D grid excludes flexible sidechain atoms while the grid
//!     path dynamically evaluates ligand-flex terms on every call.
//!
//! The pair kernel uses the same C^1 radial Vina-like terms and Pauli core
//! wall as ``scorer_v2`` (nondirectional Hbond, exact f64).  Flexible sidechain
//! atoms are standard protein atoms (never metal/water); background-grid
//! features (metals/waters/directional hbonds) remain in the background scorer.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use numpy::PyReadonlyArray2;

use super::{pair_base_terms, switch_and_deriv, R_SAFE_EPS};

#[derive(Clone, Copy, Debug)]
pub(crate) struct FlexParams {
    pub(crate) r_on: f64,
    pub(crate) r_cut: f64,
    pub(crate) w_g1: f64,
    pub(crate) w_g2: f64,
    pub(crate) w_rep: f64,
    pub(crate) w_hyd: f64,
    pub(crate) w_hb: f64,
    pub(crate) soft_rep_scale: f64,
    pub(crate) core_vdw_ratio: f64,
    pub(crate) w_core: f64,
}

impl FlexParams {
    pub(crate) fn from_ctx(ctx: &super::NativeScorerV2Context) -> Self {
        Self {
            r_on: ctx.r_on,
            r_cut: ctx.r_cut,
            w_g1: ctx.w_g1,
            w_g2: ctx.w_g2,
            w_rep: ctx.w_rep,
            w_hyd: ctx.w_hyd,
            w_hb: ctx.w_hb,
            soft_rep_scale: ctx.soft_rep_scale,
            core_vdw_ratio: ctx.core_vdw_ratio,
            w_core: ctx.w_core,
        }
    }
}

#[inline]
fn core_pair_terms(r: f64, vdw_sum: f64, params: &FlexParams) -> (f64, f64) {
    let r_core = params.core_vdw_ratio * vdw_sum;
    if r >= r_core || params.w_core <= 0.0 {
        return (0.0, 0.0);
    }
    let pen = r_core - r;
    let energy = params.w_core * pen * pen;
    let derivative = -2.0 * params.w_core * pen;
    (energy, derivative)
}

/// Pair kernel for one ligand heavy atom vs one flexible sidechain heavy atom.
#[inline]
#[allow(clippy::too_many_arguments)]
fn ligand_flex_pair(
    r: f64,
    lig_radius: f64,
    flex_radius: f64,
    lig_vdw: f64,
    flex_vdw: f64,
    lig_hyd: bool,
    lig_don: bool,
    lig_acc: bool,
    flex_hyd: bool,
    flex_don: bool,
    flex_acc: bool,
    params: &FlexParams,
) -> (f64, f64, f64, f64, f64, f64, f64) {
    let d = r - (lig_radius + flex_radius);
    let (s, ds) = switch_and_deriv(r, params.r_on, params.r_cut);
    let is_hyd = lig_hyd && flex_hyd;
    let is_hb = (lig_don && flex_acc) || (lig_acc && flex_don);
    let (mut f_tot, mut df_dd, eg1, eg2, erep, ehyd, ehb) = pair_base_terms(
        d,
        is_hyd,
        is_hb,
        params.w_g1,
        params.w_g2,
        params.w_rep,
        params.w_hyd,
        params.w_hb,
        false,
        params.soft_rep_scale,
    );
    let (core_e, core_d) = core_pair_terms(r, lig_vdw + flex_vdw, params);
    f_tot += core_e;
    df_dd += core_d;
    let energy = s * f_tot;
    let force_over_r = (ds * f_tot + s * df_dd) / r;
    (energy, force_over_r, eg1, eg2, erep, ehyd, ehb)
}

/// Exact ligand heavy vs flexible sidechain heavy pair interactions.
/// Returns total energy and writes/adds analytic gradients into ``lig_grad``
/// and ``flex_grad`` (both zeroed/owned by caller) when provided.
#[allow(clippy::too_many_arguments)]
pub(crate) fn eval_flex_ligand_interactions(
    lig_coords: &[[f64; 3]],
    lig_heavy_indices: &[usize],
    lig_heavy_radii: &[f64],
    lig_heavy_vdw: &[f64],
    lig_heavy_hyd: &[bool],
    lig_heavy_donor: &[bool],
    lig_heavy_acceptor: &[bool],
    flex_coords: &[[f64; 3]],
    flex_radii: &[f64],
    flex_vdw: &[f64],
    flex_hyd: &[bool],
    flex_donor: &[bool],
    flex_acceptor: &[bool],
    params: &FlexParams,
    mut lig_grad: Option<&mut [[f64; 3]]>,
    mut flex_grad: Option<&mut [[f64; 3]]>,
) -> f64 {
    let n_lh = lig_heavy_indices.len();
    let n_flex = flex_coords.len();
    if n_lh == 0 || n_flex == 0 {
        return 0.0;
    }
    let r_cut_sq = params.r_cut * params.r_cut;
    let mut total = 0.0;
    for hi in 0..n_lh {
        let li = lig_heavy_indices[hi];
        let lp = lig_coords[li];
        for fj in 0..n_flex {
            let fp = flex_coords[fj];
            let ux = lp[0] - fp[0];
            let uy = lp[1] - fp[1];
            let uz = lp[2] - fp[2];
            let r2 = ux * ux + uy * uy + uz * uz;
            if r2 >= r_cut_sq {
                continue;
            }
            let r = r2.sqrt();
            let (energy, mut force_over_r, _eg1, _eg2, _erep, _ehyd, _ehb) =
                ligand_flex_pair(
                    r,
                    lig_heavy_radii[hi],
                    flex_radii[fj],
                    lig_heavy_vdw[hi],
                    flex_vdw[fj],
                    lig_heavy_hyd[hi],
                    lig_heavy_donor[hi],
                    lig_heavy_acceptor[hi],
                    flex_hyd[fj],
                    flex_donor[fj],
                    flex_acceptor[fj],
                    params,
                );
            total += energy;
            if r <= R_SAFE_EPS {
                force_over_r = 0.0;
            }
            if let Some(g) = lig_grad.as_deref_mut() {
                g[li][0] += force_over_r * ux;
                g[li][1] += force_over_r * uy;
                g[li][2] += force_over_r * uz;
            }
            if let Some(g) = flex_grad.as_deref_mut() {
                g[fj][0] -= force_over_r * ux;
                g[fj][1] -= force_over_r * uy;
                g[fj][2] -= force_over_r * uz;
            }
        }
    }
    total
}

/// Repulsive-only pair term (C^1) used for flexible-sidechain vs static
/// background and inter-residue sidechain clashes.
#[inline]
fn rep_core_pair_terms(
    r: f64,
    radius_a: f64,
    radius_b: f64,
    vdw_a: f64,
    vdw_b: f64,
    params: &FlexParams,
) -> (f64, f64) {
    let d = r - (radius_a + radius_b);
    let (rep_e, rep_d) = if d < 0.0 && params.w_rep > 0.0 {
        (params.w_rep * d * d, 2.0 * params.w_rep * d)
    } else {
        (0.0, 0.0)
    };
    let (core_e, core_d) = core_pair_terms(r, vdw_a + vdw_b, params);
    (rep_e + core_e, rep_d + core_d)
}

#[allow(clippy::too_many_arguments)]
fn eval_flex_background_and_flex_flex(
    flex_coords: &[[f64; 3]],
    flex_radii: &[f64],
    flex_vdw: &[f64],
    flex_residue_ids: &[i64],
    bg_coords: &[[f64; 3]],
    bg_radii: &[f64],
    bg_vdw: &[f64],
    bg_residue_ids: &[i64],
    params: &FlexParams,
    mut flex_grad: Option<&mut [[f64; 3]]>,
) -> f64 {
    let n_flex = flex_coords.len();
    let r_cut_sq = params.r_cut * params.r_cut;
    let mut total = 0.0;
    for fj in 0..n_flex {
        let fp = flex_coords[fj];
        for bk in 0..bg_coords.len() {
            if flex_residue_ids[fj] == bg_residue_ids[bk] {
                continue;
            }
            let bp = bg_coords[bk];
            let ux = fp[0] - bp[0];
            let uy = fp[1] - bp[1];
            let uz = fp[2] - bp[2];
            let r2 = ux * ux + uy * uy + uz * uz;
            if r2 >= r_cut_sq {
                continue;
            }
            let r = r2.sqrt();
            let (energy, d_edr) = rep_core_pair_terms(
                r,
                flex_radii[fj],
                bg_radii[bk],
                flex_vdw[fj],
                bg_vdw[bk],
                params,
            );
            if energy == 0.0 {
                continue;
            }
            total += energy;
            if let Some(g) = flex_grad.as_deref_mut() {
                if r > R_SAFE_EPS {
                    let coeff = d_edr / r;
                    g[fj][0] += coeff * ux;
                    g[fj][1] += coeff * uy;
                    g[fj][2] += coeff * uz;
                }
            }
        }
        for fk in (fj + 1)..n_flex {
            if flex_residue_ids[fj] == flex_residue_ids[fk] {
                continue;
            }
            let fp2 = flex_coords[fk];
            let ux = fp[0] - fp2[0];
            let uy = fp[1] - fp2[1];
            let uz = fp[2] - fp2[2];
            let r2 = ux * ux + uy * uy + uz * uz;
            if r2 >= r_cut_sq {
                continue;
            }
            let r = r2.sqrt();
            let (energy, d_edr) = rep_core_pair_terms(
                r,
                flex_radii[fj],
                flex_radii[fk],
                flex_vdw[fj],
                flex_vdw[fk],
                params,
            );
            if energy == 0.0 {
                continue;
            }
            total += energy;
            if let Some(g) = flex_grad.as_deref_mut() {
                if r > R_SAFE_EPS {
                    let coeff = d_edr / r;
                    let gx = coeff * ux;
                    let gy = coeff * uy;
                    let gz = coeff * uz;
                    g[fj][0] += gx;
                    g[fj][1] += gy;
                    g[fj][2] += gz;
                    g[fk][0] -= gx;
                    g[fk][1] -= gy;
                    g[fk][2] -= gz;
                }
            }
        }
    }
    total
}

#[pyclass]
pub struct NativeFlexSidechainEvaluator {
    n_lig_total: usize,
    lig_heavy_indices: Vec<usize>,
    lig_heavy_radii: Vec<f64>,
    lig_heavy_vdw: Vec<f64>,
    lig_heavy_hyd: Vec<bool>,
    lig_heavy_donor: Vec<bool>,
    lig_heavy_acceptor: Vec<bool>,
    flex_radii: Vec<f64>,
    flex_vdw: Vec<f64>,
    flex_hyd: Vec<bool>,
    flex_donor: Vec<bool>,
    flex_acceptor: Vec<bool>,
    flex_residue_ids: Vec<i64>,
    flex_atom_indices_in_receptor: Vec<usize>,
    bg_coords: Vec<[f64; 3]>,
    bg_radii: Vec<f64>,
    bg_vdw: Vec<f64>,
    bg_residue_ids: Vec<i64>,
    params: FlexParams,
}

#[pymethods]
impl NativeFlexSidechainEvaluator {
    #[new]
    #[pyo3(signature = (
        n_lig_total,
        lig_heavy_indices,
        lig_heavy_radii,
        lig_heavy_vdw,
        lig_heavy_hyd,
        lig_heavy_donor,
        lig_heavy_acceptor,
        flex_radii,
        flex_vdw,
        flex_hyd,
        flex_donor,
        flex_acceptor,
        flex_residue_ids,
        flex_atom_indices_in_receptor,
        bg_coords,
        bg_radii,
        bg_vdw,
        bg_residue_ids,
        r_on,
        r_cut,
        w_g1,
        w_g2,
        w_rep,
        w_hyd,
        w_hb,
        soft_rep_scale,
        core_vdw_ratio,
        w_core,
    ))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        n_lig_total: usize,
        lig_heavy_indices: Vec<usize>,
        lig_heavy_radii: Vec<f64>,
        lig_heavy_vdw: Vec<f64>,
        lig_heavy_hyd: Vec<bool>,
        lig_heavy_donor: Vec<bool>,
        lig_heavy_acceptor: Vec<bool>,
        flex_radii: Vec<f64>,
        flex_vdw: Vec<f64>,
        flex_hyd: Vec<bool>,
        flex_donor: Vec<bool>,
        flex_acceptor: Vec<bool>,
        flex_residue_ids: Vec<i64>,
        flex_atom_indices_in_receptor: Vec<usize>,
        bg_coords: PyReadonlyArray2<f64>,
        bg_radii: Vec<f64>,
        bg_vdw: Vec<f64>,
        bg_residue_ids: Vec<i64>,
        r_on: f64,
        r_cut: f64,
        w_g1: f64,
        w_g2: f64,
        w_rep: f64,
        w_hyd: f64,
        w_hb: f64,
        soft_rep_scale: f64,
        core_vdw_ratio: f64,
        w_core: f64,
    ) -> PyResult<Self> {
        let n_lh = lig_heavy_indices.len();
        if lig_heavy_radii.len() != n_lh
            || lig_heavy_vdw.len() != n_lh
            || lig_heavy_hyd.len() != n_lh
            || lig_heavy_donor.len() != n_lh
            || lig_heavy_acceptor.len() != n_lh
        {
            return Err(PyValueError::new_err(
                "flex evaluator ligand heavy array length mismatch",
            ));
        }
        let n_flex = flex_radii.len();
        if flex_vdw.len() != n_flex
            || flex_hyd.len() != n_flex
            || flex_donor.len() != n_flex
            || flex_acceptor.len() != n_flex
            || flex_residue_ids.len() != n_flex
            || flex_atom_indices_in_receptor.len() != n_flex
        {
            return Err(PyValueError::new_err(
                "flex evaluator flexible-sidechain array length mismatch",
            ));
        }
        let bg_arr = bg_coords.as_array();
        if bg_arr.ndim() != 2 || bg_arr.shape()[1] != 3 {
            return Err(PyValueError::new_err(
                "bg_coords must have shape (M, 3)",
            ));
        }
        let n_bg = bg_arr.shape()[0];
        if bg_radii.len() != n_bg || bg_vdw.len() != n_bg || bg_residue_ids.len() != n_bg
        {
            return Err(PyValueError::new_err(
                "flex evaluator background array length mismatch",
            ));
        }
        if !(r_on > 0.0 && r_cut > r_on && r_cut.is_finite()) {
            return Err(PyValueError::new_err("invalid flex evaluator r_on/r_cut"));
        }
        let mut bg_vec = Vec::with_capacity(n_bg);
        for i in 0..n_bg {
            bg_vec.push([
                bg_arr[[i, 0]],
                bg_arr[[i, 1]],
                bg_arr[[i, 2]],
            ]);
        }
        Ok(Self {
            n_lig_total,
            lig_heavy_indices,
            lig_heavy_radii,
            lig_heavy_vdw,
            lig_heavy_hyd,
            lig_heavy_donor,
            lig_heavy_acceptor,
            flex_radii,
            flex_vdw,
            flex_hyd,
            flex_donor,
            flex_acceptor,
            flex_residue_ids,
            flex_atom_indices_in_receptor,
            bg_coords: bg_vec,
            bg_radii,
            bg_vdw,
            bg_residue_ids,
            params: FlexParams {
                r_on,
                r_cut,
                w_g1,
                w_g2,
                w_rep,
                w_hyd,
                w_hb,
                soft_rep_scale,
                core_vdw_ratio,
                w_core,
            },
        })
    }

    /// Evaluate exact flex energy and analytic gradients.
    /// Returns ``(energy, flat_lig_grad, flat_flex_grad)`` where gradients are
    /// row-major arrays of shape ``(n_lig_total, 3)`` and ``(n_flex, 3)``.
    fn eval(
        &self,
        lig_coords: PyReadonlyArray2<f64>,
        flex_coords: PyReadonlyArray2<f64>,
    ) -> PyResult<(f64, Vec<f64>, Vec<f64>)> {
        let lig_arr = lig_coords.as_array();
        if lig_arr.ndim() != 2
            || lig_arr.shape()[0] != self.n_lig_total
            || lig_arr.shape()[1] != 3
        {
            return Err(PyValueError::new_err("lig_coords shape mismatch"));
        }
        let flex_arr = flex_coords.as_array();
        if flex_arr.ndim() != 2 || flex_arr.shape()[1] != 3 || flex_arr.shape()[0] != self.flex_radii.len()
        {
            return Err(PyValueError::new_err("flex_coords shape mismatch"));
        }
        let n_flex = self.flex_radii.len();
        let mut lig_vec = Vec::with_capacity(self.n_lig_total);
        for i in 0..self.n_lig_total {
            lig_vec.push([
                lig_arr[[i, 0]],
                lig_arr[[i, 1]],
                lig_arr[[i, 2]],
            ]);
        }
        let mut flex_vec = Vec::with_capacity(n_flex);
        for j in 0..n_flex {
            flex_vec.push([
                flex_arr[[j, 0]],
                flex_arr[[j, 1]],
                flex_arr[[j, 2]],
            ]);
        }
        let mut lig_grad = vec![[0.0f64; 3]; self.n_lig_total];
        let mut flex_grad = vec![[0.0f64; 3]; n_flex];
        let energy = self.eval_core(
            &lig_vec,
            &flex_vec,
            Some(&mut lig_grad),
            Some(&mut flex_grad),
        );
        let mut flat_lig = Vec::with_capacity(self.n_lig_total * 3);
        for g in &lig_grad {
            flat_lig.push(g[0]);
            flat_lig.push(g[1]);
            flat_lig.push(g[2]);
        }
        let mut flat_flex = Vec::with_capacity(n_flex * 3);
        for g in &flex_grad {
            flat_flex.push(g[0]);
            flat_flex.push(g[1]);
            flat_flex.push(g[2]);
        }
        Ok((energy, flat_lig, flat_flex))
    }

    #[getter]
    fn n_flex_atoms(&self) -> usize {
        self.flex_radii.len()
    }

    #[getter]
    fn n_background_atoms(&self) -> usize {
        self.bg_coords.len()
    }

    #[getter]
    fn flex_atom_indices_in_receptor(&self) -> Vec<usize> {
        self.flex_atom_indices_in_receptor.clone()
    }

    #[getter]
    fn flex_residue_ids(&self) -> Vec<i64> {
        self.flex_residue_ids.clone()
    }
}

impl NativeFlexSidechainEvaluator {
    /// Rust-internal exact flex energy/gradient core shared by Python eval and
    /// the Rust Flex-in-ILS search kernel. When gradients are requested, adds
    /// the flex ligand gradient into `lig_grad` and writes flex gradient into
    /// `flex_grad` (both assumed sized for n_lig_total and n_flex).
    pub(crate) fn eval_core(
        &self,
        lig_coords: &[[f64; 3]],
        flex_coords: &[[f64; 3]],
        mut lig_grad: Option<&mut [[f64; 3]]>,
        mut flex_grad: Option<&mut [[f64; 3]]>,
    ) -> f64 {
        let n_flex = self.flex_radii.len();
        if lig_coords.len() != self.n_lig_total || flex_coords.len() != n_flex {
            return f64::INFINITY;
        }
        let mut energy = eval_flex_ligand_interactions(
            lig_coords,
            &self.lig_heavy_indices,
            &self.lig_heavy_radii,
            &self.lig_heavy_vdw,
            &self.lig_heavy_hyd,
            &self.lig_heavy_donor,
            &self.lig_heavy_acceptor,
            flex_coords,
            &self.flex_radii,
            &self.flex_vdw,
            &self.flex_hyd,
            &self.flex_donor,
            &self.flex_acceptor,
            &self.params,
            lig_grad.as_deref_mut(),
            flex_grad.as_deref_mut(),
        );
        energy += eval_flex_background_and_flex_flex(
            flex_coords,
            &self.flex_radii,
            &self.flex_vdw,
            &self.flex_residue_ids,
            &self.bg_coords,
            &self.bg_radii,
            &self.bg_vdw,
            &self.bg_residue_ids,
            &self.params,
            flex_grad,
        );
        energy
    }

    pub(crate) fn n_lig_total_get(&self) -> usize {
        self.n_lig_total
    }

    pub(crate) fn n_flex_atoms_get(&self) -> usize {
        self.flex_radii.len()
    }

}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_class::<NativeFlexSidechainEvaluator>()?;
    Ok(())
}
