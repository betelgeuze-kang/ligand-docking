use crate::affinity_grid::ReceptorAffinityGrid;
use crate::scorer_v2::{pair_base_terms, switch_and_deriv, NativeScorerV2Context, ScoreBreakdown};
use crate::torsion_tree::{
    dot3, quat_exp, quat_mul, quat_normalize, sub3, TorsionScratch, TorsionState, TorsionTree,
};
use numpy::{PyArray1, PyArray2, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyAny, PyDict, PyList};
use rayon::prelude::*;
use rayon::ThreadPoolBuilder;
use std::collections::HashMap;
use std::f64::consts::PI;
use std::time::Instant;

const KB_T_KCAL: f64 = 1.2;
const INT_TABLE_DR: f64 = 0.005;
const MAX_GUIDED_SEEDS: usize = 64;
const MAX_GUIDED_SEED_TRANSLATION_ANGSTROM: f64 = 100_000.0;
const MIN_GUIDED_SEED_QUATERNION_NORM: f64 = 1.0e-12;

#[derive(Clone, Debug, PartialEq)]
struct GuidedSeed {
    translation: [f64; 3],
    quaternion: [f64; 4],
}

fn validate_guided_seed(values: &[f64; 7], index: usize) -> Result<GuidedSeed, String> {
    if values.iter().any(|value| !value.is_finite()) {
        return Err(format!("guided_seeds[{index}] values must be finite"));
    }
    let translation = [values[0], values[1], values[2]];
    if translation
        .iter()
        .any(|value| value.abs() > MAX_GUIDED_SEED_TRANSLATION_ANGSTROM)
    {
        return Err(format!(
            "guided_seeds[{index}] translation must satisfy |t| <= {MAX_GUIDED_SEED_TRANSLATION_ANGSTROM}"
        ));
    }
    let raw_q = [values[3], values[4], values[5], values[6]];
    let norm_sq = raw_q[0] * raw_q[0]
        + raw_q[1] * raw_q[1]
        + raw_q[2] * raw_q[2]
        + raw_q[3] * raw_q[3];
    let norm = norm_sq.sqrt();
    if !norm.is_finite() || norm <= MIN_GUIDED_SEED_QUATERNION_NORM {
        return Err(format!(
            "guided_seeds[{index}] quaternion must have finite non-zero norm"
        ));
    }
    let inv = 1.0 / norm;
    let quaternion = [
        raw_q[0] * inv,
        raw_q[1] * inv,
        raw_q[2] * inv,
        raw_q[3] * inv,
    ];
    if quaternion.iter().any(|value| !value.is_finite()) {
        return Err(format!(
            "guided_seeds[{index}] quaternion normalization failed"
        ));
    }
    Ok(GuidedSeed {
        translation,
        quaternion,
    })
}

fn parse_guided_seeds(guided_seeds: Option<&PyAny>) -> PyResult<Vec<GuidedSeed>> {
    let Some(seeds_obj) = guided_seeds else {
        return Ok(Vec::new());
    };
    if seeds_obj.is_none() {
        return Ok(Vec::new());
    }
    let py = seeds_obj.py();
    let raw_seeds = seeds_obj
        .extract::<Vec<PyObject>>()
        .map_err(|_| PyValueError::new_err("guided_seeds must be a sequence of 7-number seeds"))?;
    if raw_seeds.len() > MAX_GUIDED_SEEDS {
        return Err(PyValueError::new_err(format!(
            "guided_seeds length must be <= {MAX_GUIDED_SEEDS}"
        )));
    }
    let mut seeds = Vec::with_capacity(raw_seeds.len());
    for (index, raw) in raw_seeds.iter().enumerate() {
        let item = raw.as_ref(py);
        let components = item.extract::<Vec<f64>>().map_err(|_| {
            PyValueError::new_err(format!(
                "guided_seeds[{index}] must be a sequence of 7 numbers"
            ))
        })?;
        if components.len() != 7 {
            return Err(PyValueError::new_err(format!(
                "guided_seeds[{index}] must contain exactly 7 numbers (tx, ty, tz, qw, qx, qy, qz)"
            )));
        }
        let values = [
            components[0], components[1], components[2], components[3], components[4],
            components[5], components[6],
        ];
        let seed = validate_guided_seed(&values, index).map_err(PyValueError::new_err)?;
        seeds.push(seed);
    }
    Ok(seeds)
}

fn applied_guided_seed_count(seed_count: usize, exhaustiveness: usize) -> usize {
    seed_count.min(exhaustiveness)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
struct IntPairTypeKey {
    r_sum_bits: u64,
    r_core_bits: u64,
    is_hyd: bool,
    is_hb: bool,
}

/// Precomputed 1D radial lookup table for ligand heavy internal pairs during MC-grid search.
/// Eliminates all f64::exp() calls from the inner BFGS loop (~6x faster on 10-15 rotor ligands)
/// while matching exact analytical scorer_v2 internal energy/grad to ~1e-5 kcal/mol.
struct FastInternalTable {
    pairs: Vec<(usize, usize, usize)>, // (li, lk, pair_type_id)
    n_bins: usize,
    inv_dr: f64,
    r_cut_sq: f64,
    // Layout: (pair_type_id * n_bins + bin) -> (energy, dE_dr)
    table: Vec<(f64, f64)>,
}

impl FastInternalTable {
    fn build(ctx: &NativeScorerV2Context) -> Self {
        let r_cut = ctx.r_cut;
        let r_on = ctx.r_on;
        let n_bins = (r_cut / INT_TABLE_DR).ceil() as usize + 2;
        let inv_dr = 1.0 / INT_TABLE_DR;

        let mut type_map: HashMap<IntPairTypeKey, usize> = HashMap::new();
        let mut type_keys: Vec<IntPairTypeKey> = Vec::new();
        let mut pairs = Vec::with_capacity(ctx.internal_pairs.len());

        for &(hi, hk) in &ctx.internal_pairs {
            let li = ctx.lig_heavy_indices[hi];
            let lk = ctx.lig_heavy_indices[hk];
            let r_sum = ctx.lig_heavy_radii[hi] + ctx.lig_heavy_radii[hk];
            let r_core = ctx.core_vdw_ratio * (ctx.lig_heavy_vdw[hi] + ctx.lig_heavy_vdw[hk]);
            let is_hyd = ctx.lig_heavy_hyd[hi] && ctx.lig_heavy_hyd[hk];
            let is_hb = (ctx.lig_heavy_donor[hi] && ctx.lig_heavy_acceptor[hk])
                || (ctx.lig_heavy_acceptor[hi] && ctx.lig_heavy_donor[hk]);
            let key = IntPairTypeKey {
                r_sum_bits: r_sum.to_bits(),
                r_core_bits: r_core.to_bits(),
                is_hyd,
                is_hb,
            };
            let tid = *type_map.entry(key).or_insert_with(|| {
                let id = type_keys.len();
                type_keys.push(key);
                id
            });
            pairs.push((li, lk, tid));
        }

        let mut table = vec![(0.0f64, 0.0f64); type_keys.len() * n_bins];
        for (tid, key) in type_keys.iter().enumerate() {
            let r_sum = f64::from_bits(key.r_sum_bits);
            let r_core = f64::from_bits(key.r_core_bits);
            let base = tid * n_bins;
            for bin in 0..n_bins {
                let r = (bin as f64) * INT_TABLE_DR;
                if r >= r_cut {
                    continue;
                }
                let d = r - r_sum;
                let (s, ds) = switch_and_deriv(r, r_on, r_cut);
                let (mut f_tot, mut df_dd, _, _, _, _, _) = pair_base_terms(
                    d,
                    key.is_hyd,
                    key.is_hb,
                    ctx.w_g1,
                    ctx.w_g2,
                    ctx.w_rep,
                    ctx.w_hyd,
                    ctx.w_hb,
                    false,
                    ctx.soft_rep_scale,
                );
                if ctx.w_core > 0.0 && r < r_core {
                    let pen = r_core - r;
                    f_tot += ctx.w_core * pen * pen;
                    df_dd += -2.0 * ctx.w_core * pen;
                }
                let e = s * f_tot;
                let de_dr = ds * f_tot + s * df_dd;
                table[base + bin] = (e, de_dr);
            }
        }

        Self {
            pairs,
            n_bins,
            inv_dr,
            r_cut_sq: r_cut * r_cut,
            table,
        }
    }

    #[inline]
    fn eval_internal_and_box_add(
        &self,
        ctx: &NativeScorerV2Context,
        lig_coords: &[[f64; 3]],
        grad: &mut [[f64; 3]],
    ) -> (f64, f64) {
        let mut e_internal = 0.0;
        let max_bin = self.n_bins - 2;
        let n_bins = self.n_bins;
        let inv_dr = self.inv_dr;
        let r_cut_sq = self.r_cut_sq;

        for &(li, lk, tid) in &self.pairs {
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
            let pos = r * inv_dr;
            let bin = (pos as usize).min(max_bin);
            let frac = pos - (bin as f64);
            let idx = tid * n_bins + bin;
            let (e0, g0) = self.table[idx];
            let (e1, g1) = self.table[idx + 1];
            let e = e0 + frac * (e1 - e0);
            let de_dr = g0 + frac * (g1 - g0);
            e_internal += e;
            if r > 1.0e-12 {
                let coeff = de_dr / r;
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

        // Exact heavy 1-4 pure-repulsive Pauli core guard
        let w_core = ctx.w_core;
        if w_core > 0.0 {
            for &(li, lk, r_core) in &ctx.internal_rep_heavy_only_pairs {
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
                e_internal += w_core * pen * pen;
                if r > 1.0e-12 {
                    let coeff = (-2.0 * w_core * pen) / r;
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

        // Zero-inside soft pocket box wall
        let mut e_box = 0.0;
        if ctx.w_box != 0.0 {
            let wb = ctx.w_box;
            for &li in &ctx.lig_heavy_indices {
                let p = lig_coords[li];
                for axis in 0..3 {
                    let delta = p[axis] - ctx.box_center[axis];
                    let excess = delta.abs() - ctx.box_half[axis];
                    if excess > 0.0 {
                        e_box += wb * excess * excess;
                        let sign = if delta >= 0.0 { 1.0 } else { -1.0 };
                        grad[li][axis] += 2.0 * wb * excess * sign;
                    }
                }
            }
        }
        (e_internal, e_box)
    }
}

/// Deterministic 64-bit SplitMix64 PRNG (independent per worker -> thread-count invariant).
#[derive(Clone, Debug)]
struct SplitMix64 {
    state: u64,
}

impl SplitMix64 {
    fn new(seed: u64) -> Self {
        Self { state: seed }
    }

    #[inline]
    fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_add(0x9e3779b97f4a7c15);
        let mut z = self.state;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
        z ^ (z >> 31)
    }

    #[inline]
    fn next_f64(&mut self) -> f64 {
        ((self.next_u64() >> 11) as f64) * (1.0 / ((1u64 << 53) as f64))
    }

    #[inline]
    fn uniform(&mut self, lo: f64, hi: f64) -> f64 {
        lo + (hi - lo) * self.next_f64()
    }

    #[inline]
    fn uniform_usize(&mut self, bound: usize) -> usize {
        if bound <= 1 {
            0
        } else {
            (self.next_u64() as usize) % bound
        }
    }

    /// Shoemake uniform unit quaternion on SO(3).
    fn random_quaternion(&mut self) -> [f64; 4] {
        let u1 = self.next_f64();
        let u2 = self.next_f64() * 2.0 * PI;
        let u3 = self.next_f64() * 2.0 * PI;
        let r1 = (1.0 - u1).sqrt();
        let r2 = u1.sqrt();
        quat_normalize([r2 * u3.cos(), r1 * u2.sin(), r1 * u2.cos(), r2 * u3.sin()])
    }

    /// Uniform random unit vector on S^2.
    fn random_unit_vec3(&mut self) -> [f64; 3] {
        let z = self.uniform(-1.0, 1.0);
        let phi = self.uniform(0.0, 2.0 * PI);
        let r = (1.0 - z * z).max(0.0).sqrt();
        [r * phi.cos(), r * phi.sin(), z]
    }
}

fn worker_seed(master_seed: u64, worker_id: usize) -> u64 {
    let mut mix = SplitMix64::new(master_seed ^ ((worker_id as u64).wrapping_mul(0x9e3779b97f4a7c15)));
    mix.next_u64()
}

/// Heavy-atom RMSD between two full coordinate arrays.
#[inline]
fn heavy_rmsd(a: &[[f64; 3]], b: &[[f64; 3]], heavy_indices: &[usize]) -> f64 {
    let mut sum2 = 0.0;
    for &i in heavy_indices {
        let d = sub3(a[i], b[i]);
        sum2 += dot3(d, d);
    }
    (sum2 / (heavy_indices.len().max(1) as f64)).sqrt()
}

/// Native Rust BFGS (dense inverse Hessian + Armijo backtracking line search) on (6 + n_rot)
/// torsion-tree tangent coordinates. Zero PyTorch calls, zero allocations in inner loop.
struct BfgsWorkspace {
    dim: usize,
    h_inv: Vec<f64>,
    g: Vec<f64>,
    g_new: Vec<f64>,
    p: Vec<f64>,
    s: Vec<f64>,
    y: Vec<f64>,
    hy: Vec<f64>,
    cgrad: Vec<[f64; 3]>,
}

impl BfgsWorkspace {
    fn new(dim: usize, n_atoms: usize) -> Self {
        Self {
            dim,
            h_inv: vec![0.0; dim * dim],
            g: vec![0.0; dim],
            g_new: vec![0.0; dim],
            p: vec![0.0; dim],
            s: vec![0.0; dim],
            y: vec![0.0; dim],
            hy: vec![0.0; dim],
            cgrad: vec![[0.0; 3]; n_atoms],
        }
    }

    #[inline]
    fn reset_identity(&mut self) {
        self.h_inv.fill(0.0);
        let d = self.dim;
        for i in 0..d {
            self.h_inv[i * d + i] = 1.0;
        }
    }
}

fn bfgs_minimize<F>(
    initial_state: &TorsionState,
    tree: &TorsionTree,
    scratch: &mut TorsionScratch,
    ws: &mut BfgsWorkspace,
    max_iters: usize,
    grad_tol: f64,
    max_ls_steps: usize,
    mut eval_fn: F,
) -> (TorsionState, f64, usize)
where
    F: FnMut(&TorsionState, &mut TorsionScratch, &mut [[f64; 3]], &mut [f64]) -> f64,
{
    let d = ws.dim;
    ws.reset_identity();

    let mut state = initial_state.clone();
    let mut f = eval_fn(&state, scratch, &mut ws.cgrad, &mut ws.g);
    let mut evals = 1usize;

    if !f.is_finite() {
        return (state, f, evals);
    }

    for _iter in 0..max_iters {
        let mut g_inf = 0.0f64;
        for &gi in &ws.g {
            let a = gi.abs();
            if a > g_inf {
                g_inf = a;
            }
        }
        if g_inf < grad_tol {
            break;
        }

        // Compute search direction p = -H * g
        let mut dg = 0.0;
        for i in 0..d {
            let row = i * d;
            let mut sum = 0.0;
            for j in 0..d {
                sum += ws.h_inv[row + j] * ws.g[j];
            }
            ws.p[i] = -sum;
            dg += ws.g[i] * ws.p[i];
        }

        // Reset Hessian to identity if not a descent direction
        if !dg.is_finite() || dg >= 0.0 {
            ws.reset_identity();
            dg = 0.0;
            for i in 0..d {
                ws.p[i] = -ws.g[i];
                dg += ws.g[i] * ws.p[i];
            }
            if dg >= 0.0 {
                break;
            }
        }

        // Cap initial step length so large Pauli-core gradients never explode across the box
        let trans_norm = (ws.p[0] * ws.p[0] + ws.p[1] * ws.p[1] + ws.p[2] * ws.p[2]).sqrt();
        let rot_norm = (ws.p[3] * ws.p[3] + ws.p[4] * ws.p[4] + ws.p[5] * ws.p[5]).sqrt();
        let mut tors_max = 0.0f64;
        for k in 6..d {
            let a = ws.p[k].abs();
            if a > tors_max {
                tors_max = a;
            }
        }
        let max_ratio = (trans_norm / 2.0).max(rot_norm / 1.0).max(tors_max / 1.0);
        let mut alpha = if max_ratio > 1.0 { 1.0 / max_ratio } else { 1.0 };

        // Armijo backtracking line search
        let mut accepted = false;
        let mut next_state = state.clone();
        let mut f_new = f;
        for _ls in 0..max_ls_steps {
            let cand = state.apply_tangent_step(&ws.p, alpha);
            let fc = eval_fn(&cand, scratch, &mut ws.cgrad, &mut ws.g_new);
            evals += 1;
            if fc.is_finite() && fc <= f + 1.0e-4 * alpha * dg {
                next_state = cand;
                f_new = fc;
                accepted = true;
                break;
            }
            alpha *= 0.5;
        }

        if !accepted {
            // One retry with steepest descent if Hessian was stale
            ws.reset_identity();
            for i in 0..d {
                ws.p[i] = -ws.g[i];
            }
            let tn = (ws.p[0] * ws.p[0] + ws.p[1] * ws.p[1] + ws.p[2] * ws.p[2]).sqrt();
            let rn = (ws.p[3] * ws.p[3] + ws.p[4] * ws.p[4] + ws.p[5] * ws.p[5]).sqrt();
            let mut tm = 0.0f64;
            for k in 6..d {
                tm = tm.max(ws.p[k].abs());
            }
            let mr = (tn / 1.0).max(rn / 0.5).max(tm / 0.5);
            let mut a_sd = if mr > 1.0 { 1.0 / mr } else { 1.0 };
            for _ls in 0..5 {
                let cand = state.apply_tangent_step(&ws.p, a_sd);
                let fc = eval_fn(&cand, scratch, &mut ws.cgrad, &mut ws.g_new);
                evals += 1;
                if fc.is_finite() && fc < f {
                    next_state = cand;
                    f_new = fc;
                    accepted = true;
                    alpha = a_sd;
                    break;
                }
                a_sd *= 0.5;
            }
            if !accepted {
                break;
            }
        }

        // BFGS inverse Hessian update
        let mut sy = 0.0;
        for i in 0..d {
            ws.s[i] = alpha * ws.p[i];
            ws.y[i] = ws.g_new[i] - ws.g[i];
            sy += ws.s[i] * ws.y[i];
        }
        if sy > 1.0e-12 {
            let rho = 1.0 / sy;
            let mut y_h_y = 0.0;
            for i in 0..d {
                let row = i * d;
                let mut sum = 0.0;
                for j in 0..d {
                    sum += ws.h_inv[row + j] * ws.y[j];
                }
                ws.hy[i] = sum;
                y_h_y += ws.y[i] * sum;
            }
            let c1 = (sy + y_h_y) * rho * rho;
            for i in 0..d {
                let row = i * d;
                let si = ws.s[i];
                let hyi = ws.hy[i];
                for j in 0..d {
                    ws.h_inv[row + j] += c1 * si * ws.s[j] - rho * (hyi * ws.s[j] + si * ws.hy[j]);
                }
            }
        }

        let df = (f - f_new).abs();
        state = next_state;
        f = f_new;
        ws.g.copy_from_slice(&ws.g_new);
        if df < 1.0e-9 {
            break;
        }
    }

    // Wrap torsions into [-pi, pi)
    for phi in &mut state.torsions {
        *phi = (*phi + PI).rem_euclid(2.0 * PI) - PI;
    }
    let _ = tree;
    (state, f, evals)
}

#[derive(Clone, Debug)]
struct BasinEntry {
    state: TorsionState,
    coords: Vec<[f64; 3]>,
    grid_energy: f64,
    worker_id: usize,
    step_id: usize,
}

fn insert_archive(
    archive: &mut Vec<BasinEntry>,
    entry: BasinEntry,
    heavy_indices: &[usize],
    rmsd_cutoff: f64,
    max_entries: usize,
) {
    // Check if within rmsd_cutoff of an existing basin
    let mut nearest_idx: Option<usize> = None;
    let mut nearest_rmsd = f64::INFINITY;
    for (idx, existing) in archive.iter().enumerate() {
        let r = heavy_rmsd(&entry.coords, &existing.coords, heavy_indices);
        if r < rmsd_cutoff && r < nearest_rmsd {
            nearest_rmsd = r;
            nearest_idx = Some(idx);
        }
    }
    if let Some(idx) = nearest_idx {
        if entry.grid_energy < archive[idx].grid_energy {
            archive[idx] = entry;
        }
        return;
    }
    if archive.len() < max_entries {
        archive.push(entry);
    } else {
        // Replace worst entry if better
        let mut worst_idx = 0usize;
        for idx in 1..archive.len() {
            if archive[idx].grid_energy > archive[worst_idx].grid_energy {
                worst_idx = idx;
            }
        }
        if entry.grid_energy < archive[worst_idx].grid_energy {
            archive[worst_idx] = entry;
        }
    }
}

fn random_initial_state(
    rng: &mut SplitMix64,
    box_center: [f64; 3],
    box_half: [f64; 3],
    n_rot: usize,
) -> TorsionState {
    let translation = [
        rng.uniform(box_center[0] - box_half[0], box_center[0] + box_half[0]),
        rng.uniform(box_center[1] - box_half[1], box_center[1] + box_half[1]),
        rng.uniform(box_center[2] - box_half[2], box_center[2] + box_half[2]),
    ];
    let quaternion = rng.random_quaternion();
    let mut torsions = Vec::with_capacity(n_rot);
    for _ in 0..n_rot {
        torsions.push(rng.uniform(-PI, PI));
    }
    TorsionState {
        translation,
        quaternion,
        torsions,
    }
}

/// Vina-style single-group mutation operator with optional concerted move for high-rotor ligands.
fn mutate_state(
    state: &TorsionState,
    rng: &mut SplitMix64,
    box_center: [f64; 3],
    box_half: [f64; 3],
    gyration_radius: f64,
) -> TorsionState {
    let mut cand = state.clone();
    let n_rot = state.torsions.len();

    // For highly flexible ligands (n_rot >= 6), 15% concerted (trans + rot + 1 torsion) move
    // helps escape narrow pocket traps where rotating one backbone bond alone clashes.
    if n_rot >= 6 && rng.next_f64() < 0.15 {
        for ax in 0..3 {
            let lo = box_center[ax] - box_half[ax];
            let hi = box_center[ax] + box_half[ax];
            cand.translation[ax] = (cand.translation[ax] + rng.uniform(-1.5, 1.5)).clamp(lo, hi);
        }
        let max_ang = (1.5 / gyration_radius.max(1.0)).min(0.8);
        let axis = rng.random_unit_vec3();
        let angle = rng.uniform(-max_ang, max_ang);
        let domega = [axis[0] * angle, axis[1] * angle, axis[2] * angle];
        cand.quaternion = quat_normalize(quat_mul(quat_exp(domega), cand.quaternion));
        let k = rng.uniform_usize(n_rot);
        cand.torsions[k] = rng.uniform(-PI, PI);
        return cand;
    }

    let n_groups = 2 + n_rot;
    let choice = rng.uniform_usize(n_groups);

    if choice == 0 {
        // Translation perturbation in [-2.0, 2.0]^3 A, clamped to pocket box
        for ax in 0..3 {
            let lo = box_center[ax] - box_half[ax];
            let hi = box_center[ax] + box_half[ax];
            cand.translation[ax] = (cand.translation[ax] + rng.uniform(-2.0, 2.0)).clamp(lo, hi);
        }
    } else if choice == 1 {
        // Random SO(3) axis-angle rotation scaled by gyration radius (capped at pi)
        let max_ang = (2.0 / gyration_radius.max(1.0)).min(PI);
        let axis = rng.random_unit_vec3();
        let angle = rng.uniform(-max_ang, max_ang);
        let domega = [axis[0] * angle, axis[1] * angle, axis[2] * angle];
        cand.quaternion = quat_normalize(quat_mul(quat_exp(domega), cand.quaternion));
    } else {
        // Single torsion full random reset in [-pi, pi)
        let k = choice - 2;
        cand.torsions[k] = rng.uniform(-PI, PI);
    }
    cand
}

struct PolishedPose {
    coords: Vec<[f64; 3]>,
    state: TorsionState,
    breakdown: ScoreBreakdown,
    grid_energy: f64,
    worker_id: usize,
    step_id: usize,
    polish_evals: usize,
}

#[pyfunction]
#[pyo3(signature = (
    scorer_ctx,
    ref_coords,
    heavy_mask,
    bonds,
    rotatable_bonds,
    *,
    master_seed=7,
    exhaustiveness=16,
    mc_steps=0,
    grid_spacing=0.30,
    grid_margin=3.0,
    n_polish=24,
    cluster_rmsd=1.0,
    thread_count=4,
    mc_bfgs_iters=30,
    polish_bfgs_iters=120,
    guided_seeds=None
))]
#[allow(clippy::too_many_arguments)]
fn run_rust_ils_docking<'py>(
    py: Python<'py>,
    scorer_ctx: &NativeScorerV2Context,
    ref_coords: PyReadonlyArray2<f64>,
    heavy_mask: Vec<bool>,
    bonds: Vec<(usize, usize)>,
    rotatable_bonds: Vec<(usize, usize)>,
    master_seed: u64,
    exhaustiveness: usize,
    mc_steps: usize,
    grid_spacing: f64,
    grid_margin: f64,
    n_polish: usize,
    cluster_rmsd: f64,
    thread_count: usize,
    mc_bfgs_iters: usize,
    polish_bfgs_iters: usize,
    guided_seeds: Option<&PyAny>,
) -> PyResult<&'py PyDict> {
    let arr = ref_coords.as_array();
    if arr.ndim() != 2 || arr.shape()[0] != scorer_ctx.n_lig_total || arr.shape()[1] != 3 {
        return Err(PyValueError::new_err("ref_coords shape mismatch"));
    }
    let mut ref_pts = Vec::with_capacity(scorer_ctx.n_lig_total);
    for i in 0..scorer_ctx.n_lig_total {
        ref_pts.push([arr[[i, 0]], arr[[i, 1]], arr[[i, 2]]]);
    }
    if exhaustiveness == 0 || thread_count == 0 || thread_count > 64 {
        return Err(PyValueError::new_err(
            "exhaustiveness must be >= 1 and thread_count in [1, 64]",
        ));
    }
    let guided_seed_specs = parse_guided_seeds(guided_seeds)?;

    let tree = TorsionTree::build(&ref_pts, &heavy_mask, &bonds, &rotatable_bonds)
        .map_err(PyValueError::new_err)?;
    let pool = ThreadPoolBuilder::new()
        .num_threads(thread_count)
        .build()
        .map_err(|e| PyValueError::new_err(e.to_string()))?;

    let n_rot = tree.n_rot;
    let n_heavy = tree.heavy_indices.len();
    let effective_exhaustiveness = if mc_steps == 0 && exhaustiveness >= 12 {
        if n_rot >= 6 {
            exhaustiveness.max(24)
        } else {
            exhaustiveness
        }
    } else {
        exhaustiveness
    };
    let effective_mc_steps = if mc_steps > 0 {
        mc_steps
    } else if n_rot <= 2 {
        (160 + 25 * n_rot + 2 * n_heavy).clamp(160, 320)
    } else if n_rot <= 5 {
        (220 + 50 * n_rot + 3 * n_heavy).clamp(320, 700)
    } else {
        (300 + 85 * n_rot + 4 * n_heavy).clamp(800, 1500)
    };
    let effective_n_polish = n_polish.max(1);
    let local_archive_cap = 20usize;
    let fast_internal = FastInternalTable::build(scorer_ctx);
    let guided_seed_states: Vec<TorsionState> = guided_seed_specs
        .iter()
        .map(|seed| TorsionState {
            translation: seed.translation,
            quaternion: seed.quaternion,
            torsions: vec![0.0; n_rot],
        })
        .collect();
    let guided_seed_count =
        applied_guided_seed_count(guided_seed_states.len(), effective_exhaustiveness);
    let guided_seed_worker_ids: Vec<usize> = (0..guided_seed_count).collect();

    let (
        grid_build_ms,
        ils_mc_bfgs_ms,
        exact_polish_ms,
        grid_dims,
        grid_n_types,
        total_mc_evals,
        polished_poses,
    ) = py.allow_threads(|| -> Result<_, String> {
        // Stage 1: Build 3D receptor affinity grid (Rayon parallel)
        let t_grid = Instant::now();
        let grid = ReceptorAffinityGrid::build(scorer_ctx, grid_spacing, grid_margin, Some(&pool))?;
        let grid_build_ms = t_grid.elapsed().as_secs_f64() * 1000.0;

        // Stage 2: Multithreaded deterministic ILS (MC + BFGS on 3D grid + fast 1D-table E_int + E_box)
        let t_ils = Instant::now();
        let worker_results: Vec<(Vec<BasinEntry>, usize)> = pool.install(|| {
            (0..effective_exhaustiveness)
                .into_par_iter()
                .map(|wid| {
                    let mut rng = SplitMix64::new(worker_seed(master_seed, wid));
                    let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
                    let mut ws = BfgsWorkspace::new(6 + n_rot, tree.n_atoms);
                    let mut archive: Vec<BasinEntry> = Vec::with_capacity(local_archive_cap);
                    let mut eval_count = 0usize;

                    let eval_grid =
                        |st: &TorsionState,
                         sc: &mut TorsionScratch,
                         cgrad: &mut [[f64; 3]],
                         qgrad: &mut [f64]|
                         -> f64 {
                            tree.forward_kinematics_heavy(st, sc);
                            let e_inter = grid.eval_inter_and_grad(
                                &sc.coords,
                                &scorer_ctx.lig_heavy_indices,
                                &scorer_ctx.lig_heavy_vdw,
                                true,
                                cgrad,
                            );
                            let (e_int, e_box) = fast_internal.eval_internal_and_box_add(
                                scorer_ctx,
                                &sc.coords,
                                cgrad,
                            );
                            tree.project_gradient_heavy(st, cgrad, sc, qgrad);
                            e_inter + e_int + e_box
                        };

                    let init_state = if wid < guided_seed_count {
                        guided_seed_states[wid].clone()
                    } else {
                        random_initial_state(
                            &mut rng,
                            scorer_ctx.box_center,
                            scorer_ctx.box_half,
                            n_rot,
                        )
                    };
                    let (mut curr_state, mut curr_e, ev0) = bfgs_minimize(
                        &init_state,
                        &tree,
                        &mut scratch,
                        &mut ws,
                        mc_bfgs_iters,
                        1.0e-4,
                        8,
                        eval_grid,
                    );
                    eval_count += ev0;
                    tree.forward_kinematics(&curr_state, &mut scratch);
                    insert_archive(
                        &mut archive,
                        BasinEntry {
                            state: curr_state.clone(),
                            coords: scratch.coords.clone(),
                            grid_energy: curr_e,
                            worker_id: wid,
                            step_id: 0,
                        },
                        &tree.heavy_indices,
                        cluster_rmsd,
                        local_archive_cap,
                    );

                    for step in 1..=effective_mc_steps {
                        let trial = mutate_state(
                            &curr_state,
                            &mut rng,
                            scorer_ctx.box_center,
                            scorer_ctx.box_half,
                            tree.gyration_radius,
                        );
                        let (opt_state, opt_e, ev) = bfgs_minimize(
                            &trial,
                            &tree,
                            &mut scratch,
                            &mut ws,
                            mc_bfgs_iters,
                            1.0e-4,
                            8,
                            eval_grid,
                        );
                        eval_count += ev;

                        let accept = if opt_e <= curr_e {
                            true
                        } else {
                            let prob = (-(opt_e - curr_e) / KB_T_KCAL).exp();
                            rng.next_f64() < prob
                        };
                        if accept {
                            curr_state = opt_state.clone();
                            curr_e = opt_e;
                        }

                        // Archive every promising local minimum found
                        let should_try_archive = archive.len() < local_archive_cap
                            || opt_e < archive.iter().map(|e| e.grid_energy).fold(f64::NEG_INFINITY, f64::max);
                        if should_try_archive {
                            tree.forward_kinematics(&opt_state, &mut scratch);
                            insert_archive(
                                &mut archive,
                                BasinEntry {
                                    state: opt_state,
                                    coords: scratch.coords.clone(),
                                    grid_energy: opt_e,
                                    worker_id: wid,
                                    step_id: step,
                                },
                                &tree.heavy_indices,
                                cluster_rmsd,
                                local_archive_cap,
                            );
                        }
                    }
                    (archive, eval_count)
                })
                .collect()
        });
        let ils_mc_bfgs_ms = t_ils.elapsed().as_secs_f64() * 1000.0;

        // Deterministic merge & 1.0 A heavy-atom RMSD clustering across all workers
        let mut merged: Vec<BasinEntry> = Vec::new();
        let mut total_mc_evals = 0usize;
        for (arch, evs) in worker_results {
            total_mc_evals += evs;
            merged.extend(arch);
        }
        merged.sort_by(|a, b| {
            a.grid_energy
                .total_cmp(&b.grid_energy)
                .then_with(|| a.worker_id.cmp(&b.worker_id))
                .then_with(|| a.step_id.cmp(&b.step_id))
        });

        let mut selected_basins: Vec<BasinEntry> = Vec::with_capacity(effective_n_polish);
        for entry in &merged {
            if selected_basins.len() >= effective_n_polish {
                break;
            }
            let distinct = selected_basins
                .iter()
                .all(|s| heavy_rmsd(&entry.coords, &s.coords, &tree.heavy_indices) >= cluster_rmsd);
            if distinct {
                selected_basins.push(entry.clone());
            }
        }
        // If clustering yielded fewer than min(6, merged.len()), backfill top remaining
        if selected_basins.len() < effective_n_polish.min(6).min(merged.len()) {
            for entry in &merged {
                if selected_basins.len() >= effective_n_polish.min(6) {
                    break;
                }
                let already = selected_basins.iter().any(|s| {
                    s.worker_id == entry.worker_id && s.step_id == entry.step_id
                });
                if !already {
                    selected_basins.push(entry.clone());
                }
            }
        }

        // Stage 3: Exact continuous non-grid scorer_v2 BFGS polishing (Rayon parallel, deterministic order)
        let t_pol = Instant::now();
        let mut polished: Vec<PolishedPose> = pool.install(|| {
            selected_basins
                .par_iter()
                .map(|basin| {
                    let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
                    let mut ws = BfgsWorkspace::new(6 + n_rot, tree.n_atoms);
                    let eval_exact =
                        |st: &TorsionState,
                         sc: &mut TorsionScratch,
                         cgrad: &mut [[f64; 3]],
                         qgrad: &mut [f64]|
                         -> f64 {
                            tree.forward_kinematics(st, sc);
                            let (bd, g_vec) = scorer_ctx.eval_core(&sc.coords, false, true);
                            cgrad.copy_from_slice(&g_vec);
                            tree.project_gradient(st, cgrad, sc, qgrad);
                            bd.total_score
                        };
                    let (opt_state, _opt_e, evs) = bfgs_minimize(
                        &basin.state,
                        &tree,
                        &mut scratch,
                        &mut ws,
                        polish_bfgs_iters,
                        1.0e-5,
                        10,
                        eval_exact,
                    );
                    tree.forward_kinematics(&opt_state, &mut scratch);
                    let (bd, _) = scorer_ctx.eval_core(&scratch.coords, false, false);
                    PolishedPose {
                        coords: scratch.coords.clone(),
                        state: opt_state,
                        breakdown: bd,
                        grid_energy: basin.grid_energy,
                        worker_id: basin.worker_id,
                        step_id: basin.step_id,
                        polish_evals: evs,
                    }
                })
                .collect()
        });
        let exact_polish_ms = t_pol.elapsed().as_secs_f64() * 1000.0;

        // Sort polished poses deterministically by exact scorer_v2 total_score
        polished.sort_by(|a, b| {
            a.breakdown
                .total_score
                .total_cmp(&b.breakdown.total_score)
                .then_with(|| a.worker_id.cmp(&b.worker_id))
                .then_with(|| a.step_id.cmp(&b.step_id))
        });

        Ok((
            grid_build_ms,
            ils_mc_bfgs_ms,
            exact_polish_ms,
            grid.dims,
            grid.n_lig_types,
            total_mc_evals,
            polished,
        ))
    })
    .map_err(PyValueError::new_err)?;

    // Build Python result dict
    let out = PyDict::new(py);
    out.set_item("grid_build_ms", grid_build_ms)?;
    out.set_item("ils_mc_bfgs_ms", ils_mc_bfgs_ms)?;
    out.set_item("exact_polish_ms", exact_polish_ms)?;
    out.set_item("grid_dims", grid_dims)?;
    out.set_item("grid_n_lig_types", grid_n_types)?;
    out.set_item("n_rot", n_rot)?;
    out.set_item("exhaustiveness", effective_exhaustiveness)?;
    out.set_item("mc_steps_per_worker", effective_mc_steps)?;
    out.set_item("total_mc_evals", total_mc_evals)?;
    out.set_item("thread_count", thread_count)?;
    if guided_seed_count > 0 {
        out.set_item("guided_seed_count", guided_seed_count)?;
        out.set_item("guided_seed_worker_ids", guided_seed_worker_ids)?;
    }

    let py_poses = PyList::empty(py);
    for (idx, pose) in polished_poses.into_iter().enumerate() {
        let pdict = PyDict::new(py);
        let mut flat = Vec::with_capacity(scorer_ctx.n_lig_total * 3);
        for pt in &pose.coords {
            flat.push(pt[0]);
            flat.push(pt[1]);
            flat.push(pt[2]);
        }
        let coords_arr: &PyArray2<f64> =
            PyArray1::from_vec(py, flat).reshape([scorer_ctx.n_lig_total, 3])?;
        pdict.set_item("index", idx)?;
        pdict.set_item("coordinates", coords_arr)?;
        pdict.set_item("translation", pose.state.translation)?;
        pdict.set_item("quaternion", pose.state.quaternion)?;
        pdict.set_item("torsions", pose.state.torsions)?;
        pdict.set_item("grid_energy", pose.grid_energy)?;
        pdict.set_item("worker_id", pose.worker_id)?;
        pdict.set_item("step_id", pose.step_id)?;
        pdict.set_item("polish_evals", pose.polish_evals)?;

        let terms = PyDict::new(py);
        let bd = pose.breakdown;
        terms.set_item("gauss1", bd.gauss1)?;
        terms.set_item("gauss2", bd.gauss2)?;
        terms.set_item("repulsion", bd.repulsion)?;
        terms.set_item("hydrophobic", bd.hydrophobic)?;
        terms.set_item("hbond", bd.hbond)?;
        terms.set_item("elec", bd.elec)?;
        terms.set_item("internal", bd.internal)?;
        terms.set_item("box_wall", bd.box_wall)?;
        terms.set_item("total_score", bd.total_score)?;
        terms.set_item("hbond_count", bd.hbond_count)?;
        terms.set_item("hydrophobic_count", bd.hydrophobic_count)?;
        terms.set_item("clash_count", bd.clash_count)?;
        pdict.set_item("score_terms", terms)?;
        pdict.set_item("total_score", bd.total_score)?;
        py_poses.append(pdict)?;
    }
    out.set_item("poses", py_poses)?;
    Ok(out)
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(run_rust_ils_docking, module)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn guided_seed_validation_normalizes_quaternion() {
        let seed = validate_guided_seed(&[1.0, -2.0, 3.5, 2.0, 0.0, 0.0, 0.0], 0).unwrap();
        assert_eq!(seed.translation, [1.0, -2.0, 3.5]);
        assert_eq!(seed.quaternion, [1.0, 0.0, 0.0, 0.0]);
        let seed = validate_guided_seed(&[0.0, 0.0, 0.0, 1.0, 1.0, 0.0, 0.0], 2).unwrap();
        let norm = (seed.quaternion.iter().map(|v| v * v).sum::<f64>()).sqrt();
        assert!((norm - 1.0).abs() < 1.0e-15);
        assert!((seed.quaternion[0] - std::f64::consts::FRAC_1_SQRT_2).abs() < 1.0e-15);
    }

    #[test]
    fn guided_seed_validation_rejects_invalid_values() {
        assert!(validate_guided_seed(&[f64::NAN, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0], 0).is_err());
        assert!(validate_guided_seed(&[0.0, f64::INFINITY, 0.0, 1.0, 0.0, 0.0, 0.0], 0).is_err());
        assert!(validate_guided_seed(&[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], 1).is_err());
        assert!(validate_guided_seed(
            &[MAX_GUIDED_SEED_TRANSLATION_ANGSTROM + 1.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0],
            0
        )
        .is_err());
        assert!(validate_guided_seed(&[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0], 0).is_ok());
    }

    #[test]
    fn guided_seed_worker_count_is_bounded_by_exhaustiveness() {
        assert_eq!(applied_guided_seed_count(0, 8), 0);
        assert_eq!(applied_guided_seed_count(1, 8), 1);
        assert_eq!(applied_guided_seed_count(3, 2), 2);
        assert_eq!(applied_guided_seed_count(8, 8), 8);
    }
}
