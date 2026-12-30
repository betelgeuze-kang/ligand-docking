use crate::affinity_grid::{GridPrecision, NativeReceptorGridCache, ReceptorAffinityGrid};
use crate::scorer_v2::{pair_base_terms, switch_and_deriv, NativeScorerV2Context, ScoreBreakdown};
use crate::torsion_tree::{
    dot3, quat_exp, quat_mul, quat_normalize, sub3, NativeTorsionTree, TorsionScratch,
    TorsionState, TorsionTree,
};
use numpy::{PyArray1, PyArray2, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyAny, PyDict, PyList};
use rayon::prelude::*;
use rayon::{ThreadPool, ThreadPoolBuilder};
use std::collections::HashMap;
use std::f64::consts::PI;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Instant;

static THREAD_POOL_CACHE: OnceLock<Mutex<HashMap<usize, Arc<ThreadPool>>>> = OnceLock::new();

/// Retrieve or lazily initialize a globally cached Rayon thread pool for `thread_count`.
/// Eliminates per-call OS thread creation/teardown overhead across repeated docking calls.
pub(crate) fn get_or_create_thread_pool(thread_count: usize) -> Result<Arc<ThreadPool>, String> {
    if thread_count == 0 || thread_count > 64 {
        return Err("thread_count must be in [1, 64]".to_owned());
    }
    let cache = THREAD_POOL_CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    let mut guard = cache
        .lock()
        .map_err(|_| "thread pool cache mutex poisoned".to_owned())?;
    if let Some(pool) = guard.get(&thread_count) {
        return Ok(Arc::clone(pool));
    }
    let pool = Arc::new(
        ThreadPoolBuilder::new()
            .num_threads(thread_count)
            .build()
            .map_err(|e| e.to_string())?,
    );
    guard.insert(thread_count, Arc::clone(&pool));
    Ok(pool)
}

#[pyfunction]
fn cached_thread_pool_sizes() -> PyResult<Vec<usize>> {
    let Some(cache) = THREAD_POOL_CACHE.get() else {
        return Ok(Vec::new());
    };
    let guard = cache
        .lock()
        .map_err(|_| PyValueError::new_err("thread pool cache mutex poisoned"))?;
    let mut sizes: Vec<usize> = guard.keys().copied().collect();
    sizes.sort_unstable();
    Ok(sizes)
}

const KB_T_KCAL: f64 = 1.2;
const INT_TABLE_DR: f64 = 0.005;
const MAX_GUIDED_SEEDS: usize = 64;
const MAX_GUIDED_SEED_TRANSLATION_ANGSTROM: f64 = 100_000.0;
const MIN_GUIDED_SEED_QUATERNION_NORM: f64 = 1.0e-12;

/// Fused multiply-add on hardware-FMA targets, plain multiply/add otherwise
/// (avoids out-of-line libm `fmaf` calls in portable x86-64 builds).
#[inline(always)]
fn fma32(a: f32, b: f32, c: f32) -> f32 {
    #[cfg(target_feature = "fma")]
    {
        a.mul_add(b, c)
    }
    #[cfg(not(target_feature = "fma"))]
    {
        a * b + c
    }
}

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

#[derive(Clone, Copy, Debug)]
struct FastIntPair {
    li: u32,
    lk: u32,
    table_base: u32,
}

enum FastInternalTableValues {
    F64(Vec<(f64, f64)>),
    F32(Vec<(f32, f32)>),
}

/// Precomputed 1D radial lookup table for ligand heavy internal pairs during MC-grid search.
/// Eliminates all f64::exp() calls from the inner BFGS loop (~6x faster on 10-15 rotor ligands)
/// while matching exact analytical scorer_v2 internal energy/grad to ~1e-5 kcal/mol.
struct FastInternalTable {
    pairs: Vec<FastIntPair>,
    max_bin: usize,
    inv_dr: f64,
    r_cut_sq: f64,
    table: FastInternalTableValues,
}

impl FastInternalTable {
    fn build(ctx: &NativeScorerV2Context, precision: GridPrecision) -> Self {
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
            pairs.push(FastIntPair {
                li: li as u32,
                lk: lk as u32,
                table_base: (tid * n_bins) as u32,
            });
        }

        let mut table_f64 = vec![(0.0f64, 0.0f64); type_keys.len() * n_bins];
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
                table_f64[base + bin] = (e, de_dr);
            }
        }

        let table = match precision {
            GridPrecision::F64 => FastInternalTableValues::F64(table_f64),
            GridPrecision::F32 => FastInternalTableValues::F32(
                table_f64
                    .into_iter()
                    .map(|(e, g)| (e as f32, g as f32))
                    .collect(),
            ),
        };

        Self {
            pairs,
            max_bin: n_bins - 2,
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
        let max_bin = self.max_bin;

        match &self.table {
            FastInternalTableValues::F64(table) => {
                let inv_dr = self.inv_dr;
                let r_cut_sq = self.r_cut_sq;
                for &pair in &self.pairs {
                    let li = pair.li as usize;
                    let lk = pair.lk as usize;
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
                    let idx = (pair.table_base as usize) + bin;
                    let (e0, g0) = table[idx];
                    let (e1, g1) = table[idx + 1];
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
            }
            FastInternalTableValues::F32(table) => {
                let inv_dr = self.inv_dr as f32;
                let r_cut_sq = self.r_cut_sq as f32;
                for &pair in &self.pairs {
                    let li = pair.li as usize;
                    let lk = pair.lk as usize;
                    let pi = lig_coords[li];
                    let pk = lig_coords[lk];
                    let ux = (pi[0] - pk[0]) as f32;
                    let uy = (pi[1] - pk[1]) as f32;
                    let uz = (pi[2] - pk[2]) as f32;
                    let r2 = fma32(ux, ux, fma32(uy, uy, uz * uz));
                    if r2 >= r_cut_sq {
                        continue;
                    }
                    let r = r2.sqrt();
                    let pos = r * inv_dr;
                    let bin = (pos as usize).min(max_bin);
                    let frac = pos - (bin as f32);
                    let idx = (pair.table_base as usize) + bin;
                    let (e0, g0) = table[idx];
                    let (e1, g1) = table[idx + 1];
                    let e = fma32(frac, e1 - e0, e0);
                    let de_dr = fma32(frac, g1 - g0, g0);
                    e_internal += e as f64;
                    if r > 1.0e-6 {
                        let coeff = (de_dr / r) as f64;
                        let gx = coeff * (ux as f64);
                        let gy = coeff * (uy as f64);
                        let gz = coeff * (uz as f64);
                        grad[li][0] += gx;
                        grad[li][1] += gy;
                        grad[li][2] += gz;
                        grad[lk][0] -= gx;
                        grad[lk][1] -= gy;
                        grad[lk][2] -= gz;
                    }
                }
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
    let mut cand = initial_state.clone();
    let mut next_state = initial_state.clone();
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

        // Armijo backtracking line search (zero heap allocation via apply_tangent_step_into)
        let mut accepted = false;
        let mut f_new = f;
        for _ls in 0..max_ls_steps {
            state.apply_tangent_step_into(&ws.p, alpha, &mut cand);
            let fc = eval_fn(&cand, scratch, &mut ws.cgrad, &mut ws.g_new);
            evals += 1;
            if fc.is_finite() && fc <= f + 1.0e-4 * alpha * dg {
                next_state.copy_from(&cand);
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
                state.apply_tangent_step_into(&ws.p, a_sd, &mut cand);
                let fc = eval_fn(&cand, scratch, &mut ws.cgrad, &mut ws.g_new);
                evals += 1;
                if fc.is_finite() && fc < f {
                    next_state.copy_from(&cand);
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
        state.copy_from(&next_state);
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

#[derive(Clone, Debug)]
struct TraceEvent {
    worker_id: usize,
    step_id: usize,
    parent_id: Option<String>,
    candidate_id: String,
    event_type: &'static str,
    stage: &'static str,
    rng_state: u64,
    grid_energy: Option<f64>,
    score: Option<f64>,
    rank: Option<usize>,
    accepted: Option<bool>,
    archive_action: Option<&'static str>,
    archive_size: Option<usize>,
    eviction: Option<Eviction>,
    rejection_reason: Option<String>,
    move_type: Option<&'static str>,
    coords: Vec<[f64; 3]>,
}

#[derive(Clone, Copy, Debug)]
struct Eviction {
    worker_id: usize,
    step_id: usize,
    reason: &'static str,
}

impl Eviction {
    fn from_entry(entry: &BasinEntry, reason: &'static str) -> Self {
        Self {
            worker_id: entry.worker_id,
            step_id: entry.step_id,
            reason,
        }
    }

    fn candidate_id(self) -> String {
        format!("w{}_s{}", self.worker_id, self.step_id)
    }
}

fn insert_archive(
    archive: &mut Vec<BasinEntry>,
    entry: BasinEntry,
    heavy_indices: &[usize],
    rmsd_cutoff: f64,
    max_entries: usize,
) -> (&'static str, Option<Eviction>) {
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
            let victim = Eviction::from_entry(&archive[idx], "lower_energy_in_same_cluster");
            archive[idx] = entry;
            return ("replace_cluster", Some(victim));
        }
        return ("rejected_rmsd", None);
    }
    if archive.len() < max_entries {
        archive.push(entry);
        return ("inserted", None);
    } else {
        // Replace worst entry if better
        let mut worst_idx = 0usize;
        for idx in 1..archive.len() {
            if archive[idx].grid_energy > archive[worst_idx].grid_energy {
                worst_idx = idx;
            }
        }
        if entry.grid_energy < archive[worst_idx].grid_energy {
            let victim = Eviction::from_entry(&archive[worst_idx], "worst_energy_at_capacity");
            archive[worst_idx] = entry;
            return ("replace_worst", Some(victim));
        }
        return ("rejected_capacity", None);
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

const LOW_ROTOR_CONCERTED_PROB: f64 = 0.25;
const LOW_ROTOR_FINE_LOCAL_PROB: f64 = 0.15;
const LOW_ROTOR_CONCERTED_TRANSLATION: f64 = 1.2;
const LOW_ROTOR_FINE_LOCAL_TRANSLATION: f64 = 0.5;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum MoveKind {
    Concerted,
    FineLocal,
    SingleGroup,
}

impl MoveKind {
    #[inline]
    fn as_str(self) -> &'static str {
        match self {
            Self::Concerted => "concerted",
            Self::FineLocal => "fine_local",
            Self::SingleGroup => "single_group",
        }
    }
}

/// Adaptive ILS budget helpers used by `run_rust_ils_docking` when `mc_steps == 0`.
/// Explicit positive `mc_steps` remain authoritative; small `exhaustiveness < 12`
/// does not auto-bump to 24 so unit-test fixtures stay fast.
fn effective_exhaustiveness_for(exhaustiveness: usize, mc_steps: usize) -> usize {
    if mc_steps == 0 && exhaustiveness >= 12 {
        exhaustiveness.max(24)
    } else {
        exhaustiveness
    }
}

fn effective_mc_steps_for(mc_steps: usize, n_rot: usize, n_heavy: usize) -> usize {
    if mc_steps > 0 {
        return mc_steps;
    }
    if n_rot <= 2 {
        (420 + 45 * n_rot + 4 * n_heavy).clamp(420, 680)
    } else if n_rot <= 5 {
        (500 + 65 * n_rot + 5 * n_heavy).clamp(580, 960)
    } else {
        (560 + 95 * n_rot + 5 * n_heavy).clamp(900, 1800)
    }
}

/// Vina-style mutation operator. Rigid/low-rotor ligands receive deterministic
/// concerted (~25%) and fine-local (~15%) translation+rotation moves so walkers
/// can navigate tight pockets without single-axis wall clashes. High-rotor
/// ligands retain the existing concerted trans+rot+torsion branch.
fn mutate_state_labeled(
    state: &TorsionState,
    rng: &mut SplitMix64,
    box_center: [f64; 3],
    box_half: [f64; 3],
    gyration_radius: f64,
) -> (TorsionState, MoveKind) {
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
        return (cand, MoveKind::Concerted);
    }

    if n_rot < 6 {
        let low_rotor_draw = rng.next_f64();
        if low_rotor_draw < LOW_ROTOR_CONCERTED_PROB {
            // Coordinated translation + rotation: crosses cleft bottlenecks
            // without a single large rotation slamming into pocket walls.
            for ax in 0..3 {
                let lo = box_center[ax] - box_half[ax];
                let hi = box_center[ax] + box_half[ax];
                cand.translation[ax] = (cand.translation[ax]
                    + rng.uniform(
                        -LOW_ROTOR_CONCERTED_TRANSLATION,
                        LOW_ROTOR_CONCERTED_TRANSLATION,
                    ))
                .clamp(lo, hi);
            }
            let max_ang =
                (LOW_ROTOR_CONCERTED_TRANSLATION / gyration_radius.max(1.0)).min(0.8);
            let axis = rng.random_unit_vec3();
            let angle = rng.uniform(-max_ang, max_ang);
            let domega = [axis[0] * angle, axis[1] * angle, axis[2] * angle];
            cand.quaternion = quat_normalize(quat_mul(quat_exp(domega), cand.quaternion));
            return (cand, MoveKind::Concerted);
        } else if low_rotor_draw < LOW_ROTOR_CONCERTED_PROB + LOW_ROTOR_FINE_LOCAL_PROB {
            // Fine local exploration around a tight-pocket basin.
            for ax in 0..3 {
                let lo = box_center[ax] - box_half[ax];
                let hi = box_center[ax] + box_half[ax];
                cand.translation[ax] = (cand.translation[ax]
                    + rng.uniform(
                        -LOW_ROTOR_FINE_LOCAL_TRANSLATION,
                        LOW_ROTOR_FINE_LOCAL_TRANSLATION,
                    ))
                .clamp(lo, hi);
            }
            let max_ang =
                (LOW_ROTOR_FINE_LOCAL_TRANSLATION / gyration_radius.max(1.0)).min(0.35);
            let axis = rng.random_unit_vec3();
            let angle = rng.uniform(-max_ang, max_ang);
            let domega = [axis[0] * angle, axis[1] * angle, axis[2] * angle];
            cand.quaternion = quat_normalize(quat_mul(quat_exp(domega), cand.quaternion));
            return (cand, MoveKind::FineLocal);
        }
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
    (cand, MoveKind::SingleGroup)
}

fn mutate_state(
    state: &TorsionState,
    rng: &mut SplitMix64,
    box_center: [f64; 3],
    box_half: [f64; 3],
    gyration_radius: f64,
) -> TorsionState {
    mutate_state_labeled(state, rng, box_center, box_half, gyration_radius).0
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

/// Internal input candidate for the Wave C parallel batch exact polish API.
#[derive(Clone, Debug)]
struct PolishCandidate {
    state: TorsionState,
    grid_energy: f64,
    worker_id: usize,
    step_id: usize,
}

/// Pointer wrapper for frozen pyclass data shared with Rayon workers after GIL release.
/// The Python objects are kept alive by the caller's argument sequence for the entire
/// duration of the GIL-released section; the underlying data is immutable (frozen).
#[derive(Clone, Copy)]
struct SharedPtr<T>(*const T);
unsafe impl<T> Send for SharedPtr<T> {}
unsafe impl<T> Sync for SharedPtr<T> {}
impl<T> SharedPtr<T> {
    #[inline]
    fn get(&self) -> &T {
        unsafe { &*self.0 }
    }
}

struct BatchPolishLigand {
    ctx: SharedPtr<NativeScorerV2Context>,
    tree: SharedPtr<TorsionTree>,
    candidates: Vec<PolishCandidate>,
}

struct BatchPolishTask {
    lig_idx: usize,
    candidate_idx: usize,
    state: TorsionState,
    grid_energy: f64,
    worker_id: usize,
    step_id: usize,
}

/// Deterministic candidate selection: sort by (exact single-point score, worker_id,
/// step_id, original candidate index), then keep at most `n_polish`.
fn select_polish_candidate_indices(
    candidates: &[PolishCandidate],
    scores: &[f64],
    n_polish: usize,
) -> Vec<usize> {
    let mut order: Vec<usize> = (0..candidates.len()).collect();
    order.sort_by(|&a, &b| {
        scores[a]
            .total_cmp(&scores[b])
            .then_with(|| candidates[a].worker_id.cmp(&candidates[b].worker_id))
            .then_with(|| candidates[a].step_id.cmp(&candidates[b].step_id))
            .then_with(|| a.cmp(&b))
    });
    order.truncate(n_polish.min(order.len()));
    order
}

/// Run exact BFGS polish for one state using a caller-provided exact evaluator closure.
/// The closure contract is identical to `run_rust_ils_docking` Stage 3: it evaluates
/// exact f64 ScorerV2 energy and projects Cartesian gradients into tangent qgrad.
#[allow(clippy::type_complexity)]
fn polish_state_with_eval<F>(
    initial_state: &TorsionState,
    tree: &TorsionTree,
    polish_bfgs_iters: usize,
    mut eval_exact: F,
) -> (TorsionState, Vec<[f64; 3]>, usize)
where
    F: FnMut(&TorsionState, &mut TorsionScratch, &mut [[f64; 3]], &mut [f64]) -> f64,
{
    let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
    let mut ws = BfgsWorkspace::new(6 + tree.n_rot, tree.n_atoms);
    let (opt_state, _opt_e, evs) = bfgs_minimize(
        initial_state,
        tree,
        &mut scratch,
        &mut ws,
        polish_bfgs_iters,
        1.0e-5,
        10,
        &mut eval_exact,
    );
    tree.forward_kinematics(&opt_state, &mut scratch);
    (opt_state, scratch.coords.clone(), evs)
}

fn polish_state_with_eval_ws<F>(
    initial_state: &TorsionState,
    tree: &TorsionTree,
    scratch: &mut TorsionScratch,
    ws: &mut BfgsWorkspace,
    polish_bfgs_iters: usize,
    mut eval_exact: F,
) -> (TorsionState, Vec<[f64; 3]>, usize)
where
    F: FnMut(&TorsionState, &mut TorsionScratch, &mut [[f64; 3]], &mut [f64]) -> f64,
{
    let (opt_state, _opt_e, evs) = bfgs_minimize(
        initial_state,
        tree,
        scratch,
        ws,
        polish_bfgs_iters,
        1.0e-5,
        10,
        &mut eval_exact,
    );
    tree.forward_kinematics(&opt_state, scratch);
    (opt_state, scratch.coords.clone(), evs)
}

struct BatchPolishedResult {
    lig_idx: usize,
    pose: PolishedPose,
}

/// Wave C parallel exact f64 ScorerV2 candidate pre-screen + BFGS polish for a batch.
///
/// Python input format (a sequence, one dict per ligand):
///     {
///       "scorer_ctx": NativeScorerV2Context,   # frozen native ScorerV2 context
///       "tree": NativeTorsionTree,             # matching native TorsionTree
///       "candidates": [
///           (translation[3], quaternion[4], torsions[n_rot],
///            grid_energy, worker_id, step_id), ...
///       ],
///     }
/// A single Python call releases the GIL and parallelizes both the exact single-point
/// pre-screen and the exact BFGS polish over the globally cached Rayon pool.  For each
/// ligand the top `n_polish` candidates by (prescreen_score, worker_id, step_id) are
/// polished, then poses are sorted by (total_score, worker_id, step_id) and returned as
/// a list of per-ligand lists of standard provider pose dicts.
#[pyfunction]
#[pyo3(signature = (contexts_and_basins, *, n_polish=32, polish_bfgs_iters=120, thread_count=4, profile=false))]
fn polish_basins_batch_parallel(
    py: Python<'_>,
    contexts_and_basins: &PyAny,
    n_polish: usize,
    polish_bfgs_iters: usize,
    thread_count: usize,
    profile: bool,
) -> PyResult<PyObject> {
    let parse_start = Instant::now();
    if n_polish == 0 || n_polish > 256 {
        return Err(PyValueError::new_err("n_polish must be in [1, 256]"));
    }
    if polish_bfgs_iters == 0 || polish_bfgs_iters > 10_000 {
        return Err(PyValueError::new_err("polish_bfgs_iters must be in [1, 10000]"));
    }
    if thread_count == 0 || thread_count > 64 {
        return Err(PyValueError::new_err("thread_count must be in [1, 64]"));
    }
    let pool = get_or_create_thread_pool(thread_count).map_err(PyValueError::new_err)?;
    let items: Vec<PyObject> = contexts_and_basins
        .extract::<Vec<PyObject>>()
        .map_err(|_| PyValueError::new_err("contexts_and_basins must be a sequence of ligand dicts"))?;
    let mut ligands: Vec<BatchPolishLigand> = Vec::with_capacity(items.len());
    for (lig_idx, item_obj) in items.iter().enumerate() {
        let item = item_obj.as_ref(py);
        let ctx_obj = item.get_item("scorer_ctx").map_err(|_| {
            PyValueError::new_err(format!("ligand {lig_idx}: missing scorer_ctx"))
        })?;
        let tree_obj = item.get_item("tree").map_err(|_| {
            PyValueError::new_err(format!("ligand {lig_idx}: missing tree"))
        })?;
        let ctx_ref: PyRef<NativeScorerV2Context> = ctx_obj.extract().map_err(|_| {
            PyValueError::new_err(format!("ligand {lig_idx}: scorer_ctx must be NativeScorerV2Context"))
        })?;
        let tree_ref: PyRef<NativeTorsionTree> = tree_obj.extract().map_err(|_| {
            PyValueError::new_err(format!("ligand {lig_idx}: tree must be NativeTorsionTree"))
        })?;
        if ctx_ref.n_lig_total != tree_ref.inner.n_atoms {
            return Err(PyValueError::new_err(format!(
                "ligand {lig_idx}: scorer_ctx.n_lig_total ({}) != tree.n_atoms ({})",
                ctx_ref.n_lig_total, tree_ref.inner.n_atoms
            )));
        }
        if ctx_ref.lig_heavy_indices.len() != tree_ref.inner.heavy_indices.len() {
            return Err(PyValueError::new_err(format!(
                "ligand {lig_idx}: scorer_ctx heavy count != tree heavy count"
            )));
        }
        let ctx_ptr = SharedPtr(&*ctx_ref as *const NativeScorerV2Context);
        let tree_ptr = SharedPtr(&tree_ref.inner as *const TorsionTree);
        let n_rot = tree_ref.inner.n_rot;
        let cands_obj = item.get_item("candidates").map_err(|_| {
            PyValueError::new_err(format!("ligand {lig_idx}: missing candidates"))
        })?;
        let raw_cands: Vec<PyObject> = cands_obj.extract().map_err(|_| {
            PyValueError::new_err(format!("ligand {lig_idx}: candidates must be a sequence"))
        })?;
        if raw_cands.is_empty() {
            ligands.push(BatchPolishLigand {
                ctx: ctx_ptr,
                tree: tree_ptr,
                candidates: Vec::new(),
            });
            continue;
        }
        let mut candidates = Vec::with_capacity(raw_cands.len());
        for (ci, cand_obj) in raw_cands.iter().enumerate() {
            let cand = cand_obj.as_ref(py);
            let (translation, quaternion, torsions, grid_energy, worker_id, step_id):
                (Vec<f64>, Vec<f64>, Vec<f64>, f64, usize, usize) = cand.extract().map_err(|_| {
                    PyValueError::new_err(format!(
                        "ligand {lig_idx} candidate {ci}: expected 6-tuple (translation[3], quaternion[4], torsions[n_rot], grid_energy, worker_id, step_id)"
                    ))
                })?;
            if translation.len() != 3 || quaternion.len() != 4 || torsions.len() != n_rot {
                return Err(PyValueError::new_err(format!(
                    "ligand {lig_idx} candidate {ci}: state shape mismatch (got {}/{}/{} expected 3/4/{n_rot})",
                    translation.len(), quaternion.len(), torsions.len()
                )));
            }
            if !translation.iter().all(|v| v.is_finite())
                || !quaternion.iter().all(|v| v.is_finite())
                || !torsions.iter().all(|v| v.is_finite())
                || !grid_energy.is_finite()
            {
                return Err(PyValueError::new_err(format!(
                    "ligand {lig_idx} candidate {ci}: non-finite state value"
                )));
            }
            let qnorm = (quaternion[0] * quaternion[0]
                + quaternion[1] * quaternion[1]
                + quaternion[2] * quaternion[2]
                + quaternion[3] * quaternion[3])
                .sqrt();
            if !(qnorm.is_finite() && qnorm > 1.0e-15) {
                return Err(PyValueError::new_err(format!(
                    "ligand {lig_idx} candidate {ci}: degenerate quaternion"
                )));
            }
            let state = TorsionState {
                translation: [translation[0], translation[1], translation[2]],
                quaternion: quat_normalize([
                    quaternion[0],
                    quaternion[1],
                    quaternion[2],
                    quaternion[3],
                ]),
                torsions,
            };
            candidates.push(PolishCandidate {
                state,
                grid_energy,
                worker_id,
                step_id,
            });
        }
        ligands.push(BatchPolishLigand {
            ctx: ctx_ptr,
            tree: tree_ptr,
            candidates,
        });
    }

    let parse_ms = parse_start.elapsed().as_secs_f64() * 1000.0;
    let (results_by_ligand, diag) = py.allow_threads(|| {
        // 1) Exact single-point pre-screen over all candidates, parallel over ligands
        // (one reusable scratch per ligand; exact per-candidate arithmetic order unchanged).
        let t_pres = Instant::now();
        let per_ligand_scores: Vec<Vec<f64>> = pool.install(|| {
            ligands
                .par_iter()
                .with_min_len(1)
                .map(|lig| {
                    let tree = lig.tree.get();
                    let ctx = lig.ctx.get();
                    let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
                    let mut scores = Vec::with_capacity(lig.candidates.len());
                    for cand in &lig.candidates {
                        tree.forward_kinematics(&cand.state, &mut scratch);
                        let bd = ctx.eval_core_into(&scratch.coords, false, None);
                        scores.push(bd.total_score);
                    }
                    scores
                })
                .collect()
        });
        let prescreen_ms = t_pres.elapsed().as_secs_f64() * 1000.0;
        let prescreen_evals: usize = ligands.iter().map(|l| l.candidates.len()).sum();

        // 2) Deterministic per-ligand top-n_polish selection.
        let t_sel = Instant::now();
        let mut selected_lists: Vec<Vec<usize>> = Vec::with_capacity(ligands.len());
        for (li, lig) in ligands.iter().enumerate() {
            selected_lists.push(select_polish_candidate_indices(
                &lig.candidates,
                &per_ligand_scores[li],
                n_polish,
            ));
        }
        let select_ms = t_sel.elapsed().as_secs_f64() * 1000.0;
        let bfgs_tasks: usize = selected_lists.iter().map(|v| v.len()).sum();

        // 3) Exact f64 BFGS polish, parallel over ligands; one scratch + workspace reused
        // across the basins of each ligand (all basins of a ligand share tree/context dims).
        let t_bfgs = Instant::now();
        let ligand_polished: Vec<(usize, Vec<PolishedPose>, usize)> = pool.install(|| {
            (0..ligands.len())
                .into_par_iter()
                .with_min_len(1)
                .map(|li| {
                    let lig = &ligands[li];
                    let tree = lig.tree.get();
                    let ctx = lig.ctx.get();
                    let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
                    let mut ws = BfgsWorkspace::new(6 + tree.n_rot, tree.n_atoms);
                    let mut poses = Vec::with_capacity(selected_lists[li].len());
                    let mut evals_sum = 0usize;
                    for &ci in &selected_lists[li] {
                        let cand = &lig.candidates[ci];
                        let eval_exact =
                            |st: &TorsionState,
                             sc: &mut TorsionScratch,
                             cgrad: &mut [[f64; 3]],
                             qgrad: &mut [f64]|
                             -> f64 {
                                tree.forward_kinematics(st, sc);
                                let bd = ctx.eval_core_into(&sc.coords, false, Some(cgrad));
                                tree.project_gradient(st, cgrad, sc, qgrad);
                                bd.total_score
                            };
                        let (opt_state, coords, evs) = polish_state_with_eval_ws(
                            &cand.state,
                            tree,
                            &mut scratch,
                            &mut ws,
                            polish_bfgs_iters,
                            eval_exact,
                        );
                        evals_sum += evs;
                        let breakdown = ctx.eval_core_into(&coords, false, None);
                        poses.push(PolishedPose {
                            coords,
                            state: opt_state,
                            breakdown,
                            grid_energy: cand.grid_energy,
                            worker_id: cand.worker_id,
                            step_id: cand.step_id,
                            polish_evals: evs,
                        });
                    }
                    (li, poses, evals_sum)
                })
                .collect()
        });
        let bfgs_ms = t_bfgs.elapsed().as_secs_f64() * 1000.0;
        let t_sort = Instant::now();
        let mut grouped: Vec<Vec<PolishedPose>> = (0..ligands.len()).map(|_| Vec::new()).collect();
        let mut bfgs_evals_sum = 0usize;
        for (li, mut poses, evals_sum) in ligand_polished {
            bfgs_evals_sum += evals_sum;
            poses.sort_by(|a, b| {
                a.breakdown
                    .total_score
                    .total_cmp(&b.breakdown.total_score)
                    .then_with(|| a.worker_id.cmp(&b.worker_id))
                    .then_with(|| a.step_id.cmp(&b.step_id))
            });
            grouped[li] = poses;
        }
        let sort_ms = t_sort.elapsed().as_secs_f64() * 1000.0;
        let results: Vec<(Vec<PolishedPose>, usize)> = grouped
            .into_iter()
            .enumerate()
            .map(|(li, poses)| (poses, ligands[li].candidates.len()))
            .collect();
        let diag = if profile {
            Some((
                parse_ms,
                prescreen_ms,
                select_ms,
                bfgs_ms,
                sort_ms,
                prescreen_evals,
                bfgs_tasks,
                bfgs_evals_sum,
                ligands.len(),
            ))
        } else {
            None
        };
        (results, diag)
    });

    let out_start = Instant::now();
    let out = PyList::empty(py);
    for (lig_poses, _n_candidates) in results_by_ligand {
        let py_poses = PyList::empty(py);
        for (idx, pose) in lig_poses.into_iter().enumerate() {
            let n_atoms = pose.coords.len();
            let mut flat = Vec::with_capacity(n_atoms * 3);
            for pt in &pose.coords {
                flat.push(pt[0]);
                flat.push(pt[1]);
                flat.push(pt[2]);
            }
            let coords_arr: &PyArray2<f64> =
                PyArray1::from_vec(py, flat).reshape([n_atoms, 3])?;
            let pdict = PyDict::new(py);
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
            // metal/water terms are present in exact breakdown; include if enabled on any ligand context
            if bd.metal_coordination != 0.0
                || bd.water_bridge != 0.0
                || bd.water_displacement != 0.0
                || ligands
                    .iter()
                    .any(|l| l.ctx.get().metal_coordination || l.ctx.get().keep_binding_waters)
            {
                terms.set_item("metal_coordination", bd.metal_coordination)?;
                terms.set_item("water_bridge", bd.water_bridge)?;
                terms.set_item("water_displacement", bd.water_displacement)?;
            }
            terms.set_item("total_score", bd.total_score)?;
            terms.set_item("hbond_count", bd.hbond_count)?;
            terms.set_item("hydrophobic_count", bd.hydrophobic_count)?;
            terms.set_item("clash_count", bd.clash_count)?;
            pdict.set_item("score_terms", terms)?;
            pdict.set_item("total_score", bd.total_score)?;
            py_poses.append(pdict)?;
        }
        out.append(py_poses)?;
    }
    if profile {
        let output_build_ms = out_start.elapsed().as_secs_f64() * 1000.0;
        let diag_dict = PyDict::new(py);
        let (parse_ms_v, prescreen_ms_v, select_ms_v, bfgs_ms_v, sort_ms_v,
             prescreen_evals_v, bfgs_tasks_v, bfgs_evals_sum_v, n_lig_v) =
            diag.unwrap_or((parse_ms, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, ligands.len()));
        diag_dict.set_item("parse_ms", parse_ms_v)?;
        diag_dict.set_item("prescreen_ms", prescreen_ms_v)?;
        diag_dict.set_item("select_ms", select_ms_v)?;
        diag_dict.set_item("bfgs_ms", bfgs_ms_v)?;
        diag_dict.set_item("sort_ms", sort_ms_v)?;
        diag_dict.set_item("output_build_ms", output_build_ms)?;
        diag_dict.set_item("total_native_ms", parse_ms_v + prescreen_ms_v + select_ms_v + bfgs_ms_v + sort_ms_v + output_build_ms)?;
        diag_dict.set_item("prescreen_evals", prescreen_evals_v)?;
        diag_dict.set_item("bfgs_tasks", bfgs_tasks_v)?;
        diag_dict.set_item("bfgs_evals_sum", bfgs_evals_sum_v)?;
        diag_dict.set_item("n_ligands", n_lig_v)?;
        diag_dict.set_item("thread_count", thread_count)?;
        // Keep Python input objects alive until output construction completes.
        drop(items);
        return Ok((out, diag_dict).into_py(py));
    }
    // Keep Python input objects (scorer_ctx/tree) alive until all output construction is done.
    drop(items);
    Ok(out.into_py(py))
}

fn trace_event_pydict<'py>(py: Python<'py>, event: &TraceEvent) -> PyResult<&'py PyDict> {
    let d = PyDict::new(py);
    d.set_item("worker_id", event.worker_id)?;
    d.set_item("step_id", event.step_id)?;
    d.set_item("parent_id", &event.parent_id)?;
    d.set_item("candidate_id", &event.candidate_id)?;
    d.set_item("event_type", event.event_type)?;
    d.set_item("stage", event.stage)?;
    d.set_item("rng_state", event.rng_state)?;
    d.set_item("grid_energy", event.grid_energy)?;
    d.set_item("score", event.score)?;
    d.set_item("rank", event.rank)?;
    d.set_item("accepted", event.accepted)?;
    d.set_item("archive_action", event.archive_action)?;
    d.set_item("archive_size", event.archive_size)?;
    d.set_item("evicted_candidate_id", event.eviction.map(Eviction::candidate_id))?;
    d.set_item("eviction_reason", event.eviction.map(|v| v.reason))?;
    d.set_item("rejection_reason", &event.rejection_reason)?;
    d.set_item("move_type", event.move_type)?;
    let mut flat = Vec::with_capacity(event.coords.len() * 3);
    for point in &event.coords {
        flat.extend_from_slice(point);
    }
    let coords: &PyArray2<f64> =
        PyArray1::from_vec(py, flat).reshape([event.coords.len(), 3])?;
    d.set_item("coordinates", coords)?;
    Ok(d)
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
    guided_seeds=None,
    grid_precision=None,
    receptor_grid_cache=None,
    trace=false,
    trace_max_events=10000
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
    grid_precision: Option<&str>,
    receptor_grid_cache: Option<&NativeReceptorGridCache>,
    trace: bool,
    trace_max_events: usize,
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

    let resolved_precision = match (receptor_grid_cache, grid_precision) {
        (Some(cache), Some(prec_str)) => {
            let parsed = GridPrecision::parse(prec_str).map_err(PyValueError::new_err)?;
            if parsed != cache.precision() {
                return Err(PyValueError::new_err(format!(
                    "grid_precision '{}' does not match receptor_grid_cache precision '{}'",
                    parsed.as_str(),
                    cache.precision().as_str()
                )));
            }
            parsed
        }
        (Some(cache), None) => cache.precision(),
        (None, Some(prec_str)) => GridPrecision::parse(prec_str).map_err(PyValueError::new_err)?,
        (None, None) => GridPrecision::F64,
    };

    if let Some(cache) = receptor_grid_cache {
        if (cache.grid_spacing() - grid_spacing).abs() > 1.0e-9
            || (cache.grid_margin() - grid_margin).abs() > 1.0e-9
        {
            return Err(PyValueError::new_err(format!(
                "grid_spacing/grid_margin ({grid_spacing}, {grid_margin}) do not match receptor_grid_cache ({}, {})",
                cache.grid_spacing(),
                cache.grid_margin()
            )));
        }
    }

    let guided_seed_specs = parse_guided_seeds(guided_seeds)?;

    let tree = TorsionTree::build(&ref_pts, &heavy_mask, &bonds, &rotatable_bonds)
        .map_err(PyValueError::new_err)?;
    let pool = get_or_create_thread_pool(thread_count).map_err(PyValueError::new_err)?;

    let n_rot = tree.n_rot;
    let n_heavy = tree.heavy_indices.len();
    let effective_exhaustiveness = effective_exhaustiveness_for(exhaustiveness, mc_steps);
    let effective_mc_steps = effective_mc_steps_for(mc_steps, n_rot, n_heavy);
    let effective_n_polish = n_polish.max(1);
    let local_archive_cap = 20usize;
    let trace_limit = trace_max_events.max(1);
    let per_worker_trace_cap = if trace {
        trace_limit.div_ceil(effective_exhaustiveness)
    } else {
        0
    };
    let fast_internal = FastInternalTable::build(scorer_ctx, resolved_precision);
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
        grid_cache_hit,
        ils_mc_bfgs_ms,
        exact_polish_ms,
        grid_dims,
        grid_n_types,
        total_mc_evals,
        polished_poses,
        trace_events,
        trace_truncated,
        merged_count,
        mc_after_worker,
    ) = py.allow_threads(|| -> Result<_, String> {
        // Stage 1: Resolve cached receptor 3D affinity grid or build on demand (Rayon parallel)
        let t_grid = Instant::now();
        let (grid, grid_cache_hit) = if let Some(cache) = receptor_grid_cache {
            cache.resolve_for_ligand(scorer_ctx, &pool)?
        } else {
            let g = ReceptorAffinityGrid::build(
                scorer_ctx,
                grid_spacing,
                grid_margin,
                resolved_precision,
                Some(&pool),
            )?;
            (g, false)
        };
        let grid_build_ms = t_grid.elapsed().as_secs_f64() * 1000.0;

        // Stage 2: Multithreaded deterministic ILS (MC + BFGS on 3D grid + fast 1D-table E_int + E_box)
        let t_ils = Instant::now();
        let worker_results: Vec<(Vec<BasinEntry>, usize, Vec<TraceEvent>, bool)> = pool.install(|| {
            (0..effective_exhaustiveness)
                .into_par_iter()
                .map(|wid| {
                    let mut rng = SplitMix64::new(worker_seed(master_seed, wid));
                    let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
                    let mut ws = BfgsWorkspace::new(6 + n_rot, tree.n_atoms);
                    let mut archive: Vec<BasinEntry> = Vec::with_capacity(local_archive_cap);
                    let mut eval_count = 0usize;
                    let mut worker_trace: Vec<TraceEvent> = Vec::new();
                    let mut worker_trace_truncated = false;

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

                    let initial_rng_state = rng.state;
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
                    let (initial_archive_action, eviction) = insert_archive(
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
                    if trace {
                        let initial_event = TraceEvent {
                            worker_id: wid,
                            step_id: 0,
                            parent_id: None,
                            candidate_id: format!("w{}_s0", wid),
                            event_type: "candidate",
                            stage: "search_initial",
                            rng_state: initial_rng_state,
                            grid_energy: Some(curr_e),
                            score: None,
                            rank: None,
                            accepted: Some(true),
                            archive_action: Some(initial_archive_action),
                            eviction,
                            archive_size: Some(archive.len()),
                            rejection_reason: match initial_archive_action {
                                "rejected_rmsd" => Some("archive_rmsd".to_string()),
                                "rejected_capacity" => Some("archive_capacity".to_string()),
                                _ => None,
                            },
                            move_type: None,
                            coords: scratch.coords.clone(),
                        };
                        if worker_trace.len() < per_worker_trace_cap {
                            worker_trace.push(initial_event);
                        } else {
                            worker_trace_truncated = true;
                        }
                    }
                    let mut current_step = 0usize;

                    for step in 1..=effective_mc_steps {
                        let step_rng_state = rng.state;
                        let parent_step = current_step;
                        let (trial, move_kind) = mutate_state_labeled(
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
                            current_step = step;
                        }

                        // Archive every promising local minimum found
                        let should_try_archive = archive.len() < local_archive_cap
                            || opt_e < archive.iter().map(|e| e.grid_energy).fold(f64::NEG_INFINITY, f64::max);
                        let retain_trial = trace && worker_trace.len() < per_worker_trace_cap;
                        let opt_coords = if retain_trial {
                            tree.forward_kinematics(&opt_state, &mut scratch);
                            Some(scratch.coords.clone())
                        } else {
                            None
                        };
                        let (archive_action, eviction) = if should_try_archive {
                            tree.forward_kinematics(&opt_state, &mut scratch);
                            let (action, victim) = insert_archive(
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
                            (Some(action), victim)
                        } else {
                            (Some("skipped_not_promising"), None)
                        };
                        if retain_trial {
                            let trial_event = TraceEvent {
                                worker_id: wid,
                                step_id: step,
                                parent_id: Some(format!("w{}_s{}", wid, parent_step)),
                                candidate_id: format!("w{}_s{}", wid, step),
                                event_type: "candidate",
                                stage: "search_mc",
                                rng_state: step_rng_state,
                                grid_energy: Some(opt_e),
                                score: None,
                                rank: None,
                                accepted: Some(accept),
                                archive_action,
                                eviction,
                                archive_size: Some(archive.len()),
                                rejection_reason: if !accept {
                                    Some("metropolis_reject".to_string())
                                } else {
                                    match archive_action {
                                        Some("rejected_rmsd") => Some("archive_rmsd".to_string()),
                                        Some("rejected_capacity") => Some("archive_capacity".to_string()),
                                        _ => None,
                                    }
                                },
                                move_type: Some(move_kind.as_str()),
                                coords: opt_coords.unwrap_or_default(),
                            };
                            worker_trace.push(trial_event);
                        } else if trace {
                            worker_trace_truncated = true;
                        }
                    }
                    (archive, eval_count, worker_trace, worker_trace_truncated)
                })
                .collect()
        });
        let ils_mc_bfgs_ms = t_ils.elapsed().as_secs_f64() * 1000.0;

        // Deterministic merge & 1.0 A heavy-atom RMSD clustering across all workers
        let mut merged: Vec<BasinEntry> = Vec::new();
        let mut total_mc_evals = 0usize;
        let mut trace_events_global: Vec<TraceEvent> = Vec::new();
        let mut trace_truncated_global = false;
        for (arch, evs, worker_trace, worker_truncated) in worker_results {
            total_mc_evals += evs;
            merged.extend(arch);
            if trace {
                trace_events_global.extend(worker_trace);
                trace_truncated_global |= worker_truncated;
            }
        }
        // Each worker emits exactly one initial event before its MC trials.
        let mc_after_worker = if trace {
            trace_events_global.len() - effective_exhaustiveness
        } else {
            0
        };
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
        if trace {
            let selected_keys: Vec<(usize, usize)> = selected_basins
                .iter()
                .map(|entry| (entry.worker_id, entry.step_id))
                .collect();
            for (rank0, entry) in merged.iter().enumerate() {
                let selected = selected_keys.contains(&(entry.worker_id, entry.step_id));
                let parent_id = format!("w{}_s{}", entry.worker_id, entry.step_id);
                trace_events_global.push(TraceEvent {
                    worker_id: entry.worker_id,
                    step_id: entry.step_id,
                    parent_id: Some(parent_id),
                    candidate_id: format!("w{}_s{}_cluster", entry.worker_id, entry.step_id),
                    event_type: "cluster",
                    stage: "search_cluster",
                    rng_state: 0,
                    grid_energy: Some(entry.grid_energy),
                    score: None,
                    rank: Some(rank0 + 1),
                    accepted: Some(selected),
                    archive_action: None,
                    eviction: None,
                    archive_size: None,
                    rejection_reason: if selected {
                        None
                    } else {
                        Some("not_selected_after_rmsd_clustering".to_string())
                    },
                    move_type: None,
                    coords: entry.coords.clone(),
                });
            }
        }

        // Stage 3: Exact continuous non-grid f64 scorer_v2 BFGS polishing (Rayon parallel, zero-alloc)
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
                            let bd = scorer_ctx.eval_core_into(&sc.coords, false, Some(cgrad));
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
                    let bd = scorer_ctx.eval_core_into(&scratch.coords, false, None);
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
        if trace {
            for (rank0, pose) in polished.iter().enumerate() {
                trace_events_global.push(TraceEvent {
                    worker_id: pose.worker_id,
                    step_id: pose.step_id,
                    parent_id: Some(format!("w{}_s{}_cluster", pose.worker_id, pose.step_id)),
                    candidate_id: format!("w{}_s{}_polish", pose.worker_id, pose.step_id),
                    event_type: "polish",
                    stage: "search_polish",
                    rng_state: 0,
                    grid_energy: Some(pose.grid_energy),
                    score: Some(pose.breakdown.total_score),
                    rank: Some(rank0 + 1),
                    accepted: Some(true),
                    archive_action: None,
                    eviction: None,
                    archive_size: None,
                    rejection_reason: None,
                    move_type: None,
                    coords: pose.coords.clone(),
                });
            }
            if trace_events_global.len() > trace_limit {
                trace_events_global.truncate(trace_limit);
                trace_truncated_global = true;
            }
        }

        Ok((
            grid_build_ms,
            grid_cache_hit,
            ils_mc_bfgs_ms,
            exact_polish_ms,
            grid.dims,
            grid.n_lig_types,
            total_mc_evals,
            polished,
            trace_events_global,
            trace_truncated_global,
            merged.len(),
            mc_after_worker,
        ))
    })
    .map_err(PyValueError::new_err)?;

    // Build Python result dict
    let out = PyDict::new(py);
    out.set_item("grid_build_ms", grid_build_ms)?;
    out.set_item("grid_cache_hit", grid_cache_hit)?;
    out.set_item("grid_precision", resolved_precision.as_str())?;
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
    if trace {
        let py_trace = PyList::empty(py);
        for event in &trace_events {
            py_trace.append(trace_event_pydict(py, event)?)?;
        }
        // (generated, after per-worker limit), before global native truncation.
        let counts = PyDict::new(py);
        counts.set_item("search_initial", (effective_exhaustiveness, effective_exhaustiveness))?;
        counts.set_item("search_mc", (effective_exhaustiveness * effective_mc_steps, mc_after_worker))?;
        counts.set_item("search_cluster", (merged_count, merged_count))?;
        counts.set_item("search_polish", (polished_poses.len(), polished_poses.len()))?;
        out.set_item("trace_stage_counts", counts)?;
        out.set_item("trace", py_trace)?;
        out.set_item("trace_truncated", trace_truncated)?;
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
        if scorer_ctx.metal_coordination || scorer_ctx.keep_binding_waters {
            terms.set_item("metal_coordination", bd.metal_coordination)?;
            terms.set_item("water_bridge", bd.water_bridge)?;
            terms.set_item("water_displacement", bd.water_displacement)?;
        }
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


// ===========================================================================
// Wave 10A: Flex-in-ILS (Rust CPU search with rotor-aware joint MC + BFGS)
// ===========================================================================
use crate::rotamer_library::top_k_rotamers;
use crate::scorer_v2::flex_sidechains::NativeFlexSidechainEvaluator;
use crate::torsion_tree::cross3 as cross3_t;

#[derive(Clone, Debug)]
struct FlexChiDef {
    moving: Vec<usize>,
    axis_b_local: i32,
    axis_b_fixed: [f64; 3],
    axis_c_local: i32,
    axis_c_fixed: [f64; 3],
}

#[derive(Clone, Debug)]
struct FlexResidueSpec {
    residue_name: String,
    phi_deg: f64,
    psi_deg: f64,
    chi_offset: usize,
    n_chi: usize,
}

#[inline]
fn wrap_angle_rad(a: f64) -> f64 {
    let v = (a + PI).rem_euclid(2.0 * PI) - PI;
    if v.is_finite() { v } else { 0.0 }
}

#[inline]
fn flex_axis_point(coords: &[[f64; 3]], local: i32, fixed: [f64; 3]) -> [f64; 3] {
    if local >= 0 { coords[local as usize] } else { fixed }
}

#[inline]
fn rotate_vec_about_axis(v: [f64; 3], axis_unit: [f64; 3], angle: f64) -> [f64; 3] {
    let c = angle.cos();
    let s = angle.sin();
    let d = dot3(axis_unit, v) * (1.0 - c);
    let cr = cross3_t(axis_unit, v);
    [
        v[0] * c + cr[0] * s + axis_unit[0] * d,
        v[1] * c + cr[1] * s + axis_unit[1] * d,
        v[2] * c + cr[2] * s + axis_unit[2] * d,
    ]
}

fn build_flex_coords(
    initial: &[[f64; 3]],
    defs: &[FlexChiDef],
    initial_chis_rad: &[f64],
    chis_rad: &[f64],
) -> Vec<[f64; 3]> {
    let mut coords = initial.to_vec();
    for k in 0..defs.len() {
        let def = &defs[k];
        if def.moving.is_empty() { continue; }
        let delta = wrap_angle_rad(chis_rad[k] - initial_chis_rad[k]);
        if delta.abs() <= 1.0e-15 { continue; }
        let b = flex_axis_point(&coords, def.axis_b_local, def.axis_b_fixed);
        let c = flex_axis_point(&coords, def.axis_c_local, def.axis_c_fixed);
        let axis = sub3(c, b);
        let norm = dot3(axis, axis).sqrt();
        if !(norm > 1.0e-12) || !norm.is_finite() { continue; }
        let inv = 1.0 / norm;
        let u = [axis[0] * inv, axis[1] * inv, axis[2] * inv];
        for &m in &def.moving {
            let rel = sub3(coords[m], b);
            let rot = rotate_vec_about_axis(rel, u, delta);
            coords[m] = [b[0] + rot[0], b[1] + rot[1], b[2] + rot[2]];
        }
    }
    coords
}

fn sidechain_projected_gradient(
    flex_coords: &[[f64; 3]],
    flex_grad: &[[f64; 3]],
    defs: &[FlexChiDef],
) -> Vec<f64> {
    let mut out = vec![0.0; defs.len()];
    for (k, def) in defs.iter().enumerate() {
        if def.moving.is_empty() { continue; }
        let b = flex_axis_point(flex_coords, def.axis_b_local, def.axis_b_fixed);
        let c = flex_axis_point(flex_coords, def.axis_c_local, def.axis_c_fixed);
        let axis = sub3(c, b);
        let norm = dot3(axis, axis).sqrt();
        if !(norm > 1.0e-12) || !norm.is_finite() { continue; }
        let inv = 1.0 / norm;
        let u = [axis[0] * inv, axis[1] * inv, axis[2] * inv];
        let mut g_torsion = 0.0;
        for &m in &def.moving {
            let rel = sub3(flex_coords[m], b);
            let vel = cross3_t(u, rel);
            g_torsion += dot3(flex_grad[m], vel);
        }
        out[k] = g_torsion;
    }
    out
}

struct JointBfgsBufs {
    scratch: TorsionScratch,
    cgrad: Vec<[f64; 3]>,
    flex_grad: Vec<[f64; 3]>,
    qgrad: Vec<f64>,
    vec6: BfgsWorkspace,
}

struct FlexChemGuard {
    pairs: Vec<(usize, usize, f64)>,
}

impl FlexChemGuard {
    fn build(
        ref_pts: &[[f64; 3]],
        heavy_mask: &[bool],
        bonds: &[(usize, usize)],
        ctx: &NativeScorerV2Context,
    ) -> Self {
        let n = ref_pts.len();
        let mut adj: Vec<Vec<usize>> = vec![Vec::new(); n];
        for &(a, b) in bonds {
            if a < n && b < n && a != b {
                adj[a].push(b);
                adj[b].push(a);
            }
        }
        let mut pairs = Vec::new();
        let n_lh = ctx.lig_heavy_indices.len();
        let mut dist = vec![usize::MAX; n];
        for i in 0..n {
            if i >= heavy_mask.len() || !heavy_mask[i] {
                continue;
            }
            dist.fill(usize::MAX);
            let mut q = std::collections::VecDeque::new();
            dist[i] = 0;
            q.push_back(i);
            while let Some(u) = q.pop_front() {
                for &v in &adj[u] {
                    if dist[v] == usize::MAX {
                        dist[v] = dist[u] + 1;
                        q.push_back(v);
                    }
                }
            }
            for j in (i + 1)..n {
                if j >= heavy_mask.len() || !heavy_mask[j] {
                    continue;
                }
                let gd = dist[j];
                if gd == usize::MAX || gd < 4 {
                    continue;
                }
                let hi = match ctx.lig_heavy_indices.iter().position(|&x| x == i) {
                    Some(v) => v,
                    None => continue,
                };
                let hj = match ctx.lig_heavy_indices.iter().position(|&x| x == j) {
                    Some(v) => v,
                    None => continue,
                };
                let _ = n_lh;
                let r_min = 0.85 * (ctx.lig_heavy_vdw[hi] + ctx.lig_heavy_vdw[hj]);
                pairs.push((i, j, r_min));
            }
        }
        Self { pairs }
    }

    #[inline]
    fn energy_and_grad(
        &self,
        coords: &[[f64; 3]],
        mut grad: Option<&mut [[f64; 3]]>,
    ) -> f64 {
        let k = 100.0f64;
        let mut energy = 0.0f64;
        for &(i, j, r_min) in &self.pairs {
            let pi = coords[i];
            let pj = coords[j];
            let dx = pi[0] - pj[0];
            let dy = pi[1] - pj[1];
            let dz = pi[2] - pj[2];
            let r2 = dx * dx + dy * dy + dz * dz;
            if r2 >= r_min * r_min {
                continue;
            }
            let r = r2.sqrt();
            let pen = r_min - r;
            energy += k * pen * pen;
            if let Some(g) = grad.as_deref_mut() {
                if r > 1.0e-12 {
                    let coeff = -2.0 * k * pen / r;
                    let gx = coeff * dx;
                    let gy = coeff * dy;
                    let gz = coeff * dz;
                    g[i][0] += gx;
                    g[i][1] += gy;
                    g[i][2] += gz;
                    g[j][0] -= gx;
                    g[j][1] -= gy;
                    g[j][2] -= gz;
                }
            }
        }
        energy
    }

    #[inline]
    fn energy(&self, coords: &[[f64; 3]]) -> f64 {
        self.energy_and_grad(coords, None)
    }
}

#[allow(clippy::too_many_arguments)]
fn eval_joint_energy(
    ctx: &NativeScorerV2Context,
    evaluator: &NativeFlexSidechainEvaluator,
    tree: &TorsionTree,
    initial_flex: &[[f64; 3]],
    defs: &[FlexChiDef],
    initial_chis_rad: &[f64],
    state: &TorsionState,
    chis: &[f64],
    scratch: &mut TorsionScratch,
    guard: &FlexChemGuard,
) -> f64 {
    tree.forward_kinematics(state, scratch);
    let flex_coords = build_flex_coords(initial_flex, defs, initial_chis_rad, chis);
    let bd = ctx.eval_core_into(&scratch.coords, false, None);
    let flex_e = evaluator.eval_core(&scratch.coords, &flex_coords, None, None);
    bd.total_score + flex_e + guard.energy(&scratch.coords)
}

#[allow(clippy::too_many_arguments)]
fn eval_joint_energy_grad(
    ctx: &NativeScorerV2Context,
    evaluator: &NativeFlexSidechainEvaluator,
    tree: &TorsionTree,
    initial_flex: &[[f64; 3]],
    defs: &[FlexChiDef],
    initial_chis_rad: &[f64],
    state: &TorsionState,
    chis: &[f64],
    scratch: &mut TorsionScratch,
    cgrad: &mut [[f64; 3]],
    flex_grad: &mut [[f64; 3]],
    qgrad: &mut [f64],
    guard: &FlexChemGuard,
) -> f64 {
    tree.forward_kinematics(state, scratch);
    let flex_coords = build_flex_coords(initial_flex, defs, initial_chis_rad, chis);
    let bd = ctx.eval_core_into(&scratch.coords, false, Some(cgrad));
    for g in flex_grad.iter_mut() { *g = [0.0; 3]; }
    let flex_e = evaluator.eval_core(&scratch.coords, &flex_coords, Some(cgrad), Some(flex_grad));
    let guard_e = guard.energy_and_grad(&scratch.coords, Some(cgrad));
    let n_lig_dim = 6 + tree.n_rot;
    tree.project_gradient(state, cgrad, scratch, &mut qgrad[..n_lig_dim]);
    let side_grad = sidechain_projected_gradient(&flex_coords, flex_grad, defs);
    qgrad[n_lig_dim..].copy_from_slice(&side_grad);
    bd.total_score + flex_e + guard_e
}

fn apply_joint_step(
    state: &TorsionState,
    chis: &[f64],
    delta: &[f64],
    alpha: f64,
    n_rot: usize,
    n_chi: usize,
) -> (TorsionState, Vec<f64>) {
    let d_lig = 6 + n_rot;
    let tmp = state.clone();
    let mut out = state.clone();
    tmp.apply_tangent_step_into(&delta[..d_lig], alpha, &mut out);
    let mut next_chis = chis.to_vec();
    for k in 0..n_chi {
        next_chis[k] = wrap_angle_rad(chis[k] + alpha * delta[d_lig + k]);
    }
    (out, next_chis)
}

#[allow(clippy::too_many_arguments)]
fn joint_bfgs_minimize(
    ctx: &NativeScorerV2Context,
    evaluator: &NativeFlexSidechainEvaluator,
    tree: &TorsionTree,
    initial_flex: &[[f64; 3]],
    defs: &[FlexChiDef],
    initial_chis_rad: &[f64],
    state0: &TorsionState,
    chis0: &[f64],
    max_iters: usize,
    grad_tol: f64,
    bufs: &mut JointBfgsBufs,
    guard: &FlexChemGuard,
) -> (TorsionState, Vec<f64>, f64, usize) {
    let d_lig = 6 + tree.n_rot;
    let n_chi = defs.len();
    let d = d_lig + n_chi;
    let h = &mut bufs.vec6.h_inv;
    h.fill(0.0);
    for i in 0..d { h[i * d + i] = 1.0; }
    let mut state = state0.clone();
    let mut chis = chis0.to_vec();
    let mut f = eval_joint_energy_grad(
        ctx, evaluator, tree, initial_flex, defs, initial_chis_rad,
        &state, &chis, &mut bufs.scratch, &mut bufs.cgrad, &mut bufs.flex_grad, &mut bufs.qgrad,
        guard,
    );
    let mut evals = 1usize;
    if !f.is_finite() { return (state, chis, f, evals); }
    bufs.vec6.g.copy_from_slice(&bufs.qgrad[..d]);
    let mut cand_state = state.clone();
    let mut cand_chis = chis.clone();
    for _iter in 0..max_iters {
        let mut g_inf = 0.0f64;
        for &gi in bufs.vec6.g.iter().take(d) {
            let a = gi.abs();
            if a > g_inf { g_inf = a; }
        }
        if g_inf < grad_tol { break; }
        let mut dg = 0.0;
        for i in 0..d {
            let row = i * d;
            let mut sum = 0.0;
            for j in 0..d { sum += h[row + j] * bufs.vec6.g[j]; }
            bufs.vec6.p[i] = -sum;
            dg += bufs.vec6.g[i] * bufs.vec6.p[i];
        }
        if !dg.is_finite() || dg >= 0.0 {
            h.fill(0.0);
            for i in 0..d { h[i * d + i] = 1.0; }
            dg = 0.0;
            for i in 0..d { bufs.vec6.p[i] = -bufs.vec6.g[i]; dg += bufs.vec6.g[i] * bufs.vec6.p[i]; }
            if dg >= 0.0 { break; }
        }
        let trans_norm = (bufs.vec6.p[0].powi(2) + bufs.vec6.p[1].powi(2) + bufs.vec6.p[2].powi(2)).sqrt();
        let rot_norm = (bufs.vec6.p[3].powi(2) + bufs.vec6.p[4].powi(2) + bufs.vec6.p[5].powi(2)).sqrt();
        let mut max_ratio = (trans_norm / 2.0).max(rot_norm);
        for k in 6..d {
            let a = bufs.vec6.p[k].abs();
            if a > max_ratio { max_ratio = a; }
        }
        let mut alpha = if max_ratio > 1.0 { 1.0 / max_ratio } else { 1.0 };
        let mut accepted = false;
        let mut f_new = f;
        for _ls in 0..10usize {
            let (cs, cc) = apply_joint_step(&state, &chis, &bufs.vec6.p[..d], alpha, tree.n_rot, n_chi);
            let fc = eval_joint_energy(
                ctx, evaluator, tree, initial_flex, defs, initial_chis_rad,
                &cs, &cc, &mut bufs.scratch, guard,
            );
            evals += 1;
            if fc.is_finite() && fc <= f + 1.0e-4 * alpha * dg {
                cand_state = cs;
                cand_chis = cc;
                f_new = fc;
                accepted = true;
                break;
            }
            alpha *= 0.5;
        }
        if !accepted {
            h.fill(0.0);
            for i in 0..d { h[i * d + i] = 1.0; }
            for i in 0..d { bufs.vec6.p[i] = -bufs.vec6.g[i]; }
            let tn = (bufs.vec6.p[0].powi(2) + bufs.vec6.p[1].powi(2) + bufs.vec6.p[2].powi(2)).sqrt();
            let rn = (bufs.vec6.p[3].powi(2) + bufs.vec6.p[4].powi(2) + bufs.vec6.p[5].powi(2)).sqrt();
            let mut mr = (tn).max(rn / 0.5);
            for k in 6..d { mr = mr.max(bufs.vec6.p[k].abs() / 1.0); }
            let mut a_sd = if mr > 1.0 { 1.0 / mr } else { 1.0 };
            for _ls in 0..5usize {
                let (cs, cc) = apply_joint_step(&state, &chis, &bufs.vec6.p[..d], a_sd, tree.n_rot, n_chi);
                let fc = eval_joint_energy(
                    ctx, evaluator, tree, initial_flex, defs, initial_chis_rad,
                    &cs, &cc, &mut bufs.scratch, guard,
                );
                evals += 1;
                if fc.is_finite() && fc < f {
                    cand_state = cs;
                    cand_chis = cc;
                    f_new = fc;
                    accepted = true;
                    alpha = a_sd;
                    break;
                }
                a_sd *= 0.5;
            }
            if !accepted { break; }
        }
        // gradient at accepted point
        let _fcheck = eval_joint_energy_grad(
            ctx, evaluator, tree, initial_flex, defs, initial_chis_rad,
            &cand_state, &cand_chis, &mut bufs.scratch, &mut bufs.cgrad,
            &mut bufs.flex_grad, &mut bufs.qgrad, guard,
        );
        evals += 1;
        bufs.vec6.g_new.copy_from_slice(&bufs.qgrad[..d]);
        let mut sy = 0.0;
        for i in 0..d {
            bufs.vec6.s[i] = alpha * bufs.vec6.p[i];
            bufs.vec6.y[i] = bufs.vec6.g_new[i] - bufs.vec6.g[i];
            sy += bufs.vec6.s[i] * bufs.vec6.y[i];
        }
        if sy > 1.0e-12 {
            let rho = 1.0 / sy;
            let mut y_h_y = 0.0;
            for i in 0..d {
                let row = i * d;
                let mut sum = 0.0;
                for j in 0..d { sum += h[row + j] * bufs.vec6.y[j]; }
                bufs.vec6.hy[i] = sum;
                y_h_y += bufs.vec6.y[i] * sum;
            }
            let c1 = (sy + y_h_y) * rho * rho;
            for i in 0..d {
                let row = i * d;
                let si = bufs.vec6.s[i];
                let hyi = bufs.vec6.hy[i];
                for j in 0..d {
                    h[row + j] += c1 * si * bufs.vec6.s[j]
                        - rho * (hyi * bufs.vec6.s[j] + si * bufs.vec6.hy[j]);
                }
            }
        }
        let df = (f - f_new).abs();
        state = cand_state.clone();
        chis = cand_chis.clone();
        f = f_new;
        bufs.vec6.g[..d].copy_from_slice(&bufs.vec6.g_new[..d]);
        if df < 1.0e-9 { break; }
    }
    for k in 0..n_chi { chis[k] = wrap_angle_rad(chis[k]); }
    (state, chis, f, evals)
}

#[pyfunction]
#[pyo3(signature = (
    scorer_ctx,
    ref_coords,
    heavy_mask,
    bonds,
    rotatable_bonds,
    evaluator,
    initial_flex_coords,
    chi_moving,
    chi_axis_b_local,
    chi_axis_b_fixed,
    chi_axis_c_local,
    chi_axis_c_fixed,
    chi_initial_deg,
    residue_specs,
    box_center,
    box_half,
    *,
    n_walkers=12,
    mc_steps=8,
    mc_bfgs_iters=10,
    n_polish=8,
    rotamer_top_k=3,
    master_seed=7,
    cluster_rmsd=1.0,
    thread_count=1,
    seed_states=None
))]
#[allow(clippy::too_many_arguments)]
fn run_flex_ils_docking<'py>(
    py: Python<'py>,
    scorer_ctx: &NativeScorerV2Context,
    ref_coords: PyReadonlyArray2<f64>,
    heavy_mask: Vec<bool>,
    bonds: Vec<(usize, usize)>,
    rotatable_bonds: Vec<(usize, usize)>,
    evaluator: &NativeFlexSidechainEvaluator,
    initial_flex_coords: PyReadonlyArray2<f64>,
    chi_moving: Vec<Vec<usize>>,
    chi_axis_b_local: Vec<i32>,
    chi_axis_b_fixed: Vec<Vec<f64>>,
    chi_axis_c_local: Vec<i32>,
    chi_axis_c_fixed: Vec<Vec<f64>>,
    chi_initial_deg: Vec<f64>,
    residue_specs: Vec<(String, f64, f64, usize, usize)>,
    box_center: Vec<f64>,
    box_half: Vec<f64>,
    n_walkers: usize,
    mc_steps: usize,
    mc_bfgs_iters: usize,
    n_polish: usize,
    rotamer_top_k: usize,
    master_seed: u64,
    cluster_rmsd: f64,
    thread_count: usize,
    seed_states: Option<&PyAny>,
) -> PyResult<&'py PyList> {
    if n_walkers == 0 || n_walkers > 256 {
        return Err(PyValueError::new_err("n_walkers must be in [1, 256]"));
    }
    if n_polish == 0 || n_polish > 64 {
        return Err(PyValueError::new_err("n_polish must be in [1, 64]"));
    }
    if thread_count == 0 || thread_count > 64 {
        return Err(PyValueError::new_err("thread_count must be in [1, 64]"));
    }
    if box_center.len() != 3 || box_half.len() != 3 {
        return Err(PyValueError::new_err("box_center/box_half must have length 3"));
    }
    let n_flex = evaluator.n_flex_atoms_get();
    let n_lig = scorer_ctx.n_lig_total;
    let arr = ref_coords.as_array();
    if arr.ndim() != 2 || arr.shape()[0] != n_lig || arr.shape()[1] != 3 {
        return Err(PyValueError::new_err("ref_coords shape mismatch"));
    }
    let mut ref_pts = Vec::with_capacity(n_lig);
    for i in 0..n_lig {
        ref_pts.push([arr[[i, 0]], arr[[i, 1]], arr[[i, 2]]]);
    }
    let flex_arr = initial_flex_coords.as_array();
    if flex_arr.ndim() != 2 || flex_arr.shape()[0] != n_flex || flex_arr.shape()[1] != 3 {
        return Err(PyValueError::new_err("initial_flex_coords shape mismatch"));
    }
    let mut initial_flex = Vec::with_capacity(n_flex);
    for i in 0..n_flex {
        initial_flex.push([flex_arr[[i, 0]], flex_arr[[i, 1]], flex_arr[[i, 2]]]);
    }
    let n_chi = chi_moving.len();
    if chi_axis_b_local.len() != n_chi || chi_axis_b_fixed.len() != n_chi
        || chi_axis_c_local.len() != n_chi || chi_axis_c_fixed.len() != n_chi
        || chi_initial_deg.len() != n_chi
    {
        return Err(PyValueError::new_err("chi layout length mismatch"));
    }
    let mut defs = Vec::with_capacity(n_chi);
    for k in 0..n_chi {
        let bf = chi_axis_b_fixed[k].as_slice();
        let cf = chi_axis_c_fixed[k].as_slice();
        if bf.len() != 3 || cf.len() != 3 {
            return Err(PyValueError::new_err("fixed axis point must be length 3"));
        }
        for &m in &chi_moving[k] {
            if m >= n_flex { return Err(PyValueError::new_err("chi moving index out of range")); }
        }
        defs.push(FlexChiDef {
            moving: chi_moving[k].clone(),
            axis_b_local: chi_axis_b_local[k],
            axis_b_fixed: [bf[0], bf[1], bf[2]],
            axis_c_local: chi_axis_c_local[k],
            axis_c_fixed: [cf[0], cf[1], cf[2]],
        });
    }
    let initial_chis_rad: Vec<f64> = chi_initial_deg.iter().map(|d| wrap_angle_rad(d.to_radians())).collect();
    let mut residues = Vec::with_capacity(residue_specs.len());
    for (name, phi, psi, offset, nres_chi) in residue_specs {
        if offset + nres_chi > n_chi {
            return Err(PyValueError::new_err("residue chi offset out of range"));
        }
        residues.push(FlexResidueSpec {
            residue_name: name.to_uppercase(),
            phi_deg: phi,
            psi_deg: psi,
            chi_offset: offset,
            n_chi: nres_chi,
        });
    }
    let tree = TorsionTree::build(&ref_pts, &heavy_mask, &bonds, &rotatable_bonds)
        .map_err(PyValueError::new_err)?;
    let chem_guard = FlexChemGuard::build(&ref_pts, &heavy_mask, &bonds, scorer_ctx);
    let center = [box_center[0], box_center[1], box_center[2]];
    let half = [box_half[0], box_half[1], box_half[2]];
    let mut parsed_seed_states: Vec<TorsionState> = Vec::new();
    if let Some(seeds_obj) = seed_states {
        if !seeds_obj.is_none() {
            let raw: Vec<(Vec<f64>, Vec<f64>, Vec<f64>)> = seeds_obj
                .extract()
                .map_err(|_| PyValueError::new_err("seed_states must be sequence of (translation, quaternion, torsions)"))?;
            for (t, q, tors) in raw {
                if t.len() != 3 || q.len() != 4 || tors.len() != tree.n_rot {
                    return Err(PyValueError::new_err("seed state shape mismatch"));
                }
                let qnorm = (q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]).sqrt();
                if !(qnorm.is_finite() && qnorm > 1.0e-15) {
                    return Err(PyValueError::new_err("seed quaternion degenerate"));
                }
                let qn = quat_normalize([q[0], q[1], q[2], q[3]]);
                parsed_seed_states.push(TorsionState {
                    translation: [t[0], t[1], t[2]],
                    quaternion: qn,
                    torsions: tors,
                });
            }
        }
    }
    // Precompute per-walker rotamer combinations deterministically.
    let mut rotamer_lists: Vec<Vec<Vec<f64>>> = Vec::with_capacity(residues.len());
    for res in &residues {
        let samples = top_k_rotamers(&res.residue_name, res.phi_deg, res.psi_deg, rotamer_top_k)
            .map_err(PyValueError::new_err)?;
        rotamer_lists.push(samples.iter().map(|s| s.chi_deg[..s.n_chi].to_vec()).collect());
    }
    let mut total_combos = 1usize;
    for l in &rotamer_lists { total_combos = total_combos.saturating_mul(l.len().max(1)); }
    let n_lig_dim = 6 + tree.n_rot;
    let dim = n_lig_dim + n_chi;
    let mut bufs = JointBfgsBufs {
        scratch: TorsionScratch::new(tree.n_atoms, tree.nodes.len()),
        cgrad: vec![[0.0; 3]; tree.n_atoms],
        flex_grad: vec![[0.0; 3]; n_flex],
        qgrad: vec![0.0; dim],
        vec6: BfgsWorkspace::new(dim, tree.n_atoms),
    };
    let mut archive: Vec<(TorsionState, Vec<f64>, f64)> = Vec::new();
    for w in 0..n_walkers {
        let mut rng = SplitMix64::new(worker_seed(master_seed, w));
        let mut state = if w < parsed_seed_states.len() {
            parsed_seed_states[w].clone()
        } else {
            random_initial_state(&mut rng, center, half, tree.n_rot)
        };
        let mut chis = initial_chis_rad.clone();
        if !residues.is_empty() {
            let mut combo = if w < parsed_seed_states.len() { w } else { rng.uniform_usize(total_combos) };
            combo %= total_combos.max(1);
            for (ridx, res) in residues.iter().enumerate() {
                let list = &rotamer_lists[ridx];
                if list.is_empty() { continue; }
                let chosen = &list[combo % list.len()];
                combo /= list.len().max(1);
                for k in 0..res.n_chi {
                    if k < chosen.len() {
                        chis[res.chi_offset + k] = wrap_angle_rad(chosen[k].to_radians());
                    }
                }
            }
        }
        // initial joint BFGS refine
        let (mut st, mut ch, mut f, _ev) = joint_bfgs_minimize(
            scorer_ctx, evaluator, &tree, &initial_flex, &defs, &initial_chis_rad,
            &state, &chis, mc_bfgs_iters.max(1), 1.0e-4, &mut bufs, &chem_guard,
        );
        state = st.clone();
        chis = ch.clone();
        archive.push((st.clone(), ch.clone(), f));
        for _step in 0..mc_steps {
            let mut cand_state = state.clone();
            let mut cand_chis = chis.clone();
            let move_sel = rng.next_f64();
            // Ligand pose/torsion mutation alongside chi changes (combined MC proposal).
            if move_sel < 0.75 {
                cand_state = mutate_state(&state, &mut rng, center, half, tree.gyration_radius);
            }
            // Discrete rotamer jump or continuous chi perturbation.
            if !residues.is_empty() && n_chi > 0 {
                if rng.next_f64() < 0.45 {
                    let ridx = rng.uniform_usize(residues.len());
                    let res = &residues[ridx];
                    let list = &rotamer_lists[ridx];
                    if !list.is_empty() {
                        let sel = rng.uniform_usize(list.len());
                        let chosen = &list[sel];
                        for k in 0..res.n_chi {
                            if k < chosen.len() {
                                cand_chis[res.chi_offset + k] = wrap_angle_rad(chosen[k].to_radians());
                            }
                        }
                    }
                } else {
                    let k = rng.uniform_usize(n_chi);
                    let delta = rng.uniform(-0.60, 0.60);
                    cand_chis[k] = wrap_angle_rad(cand_chis[k] + delta);
                }
            }
            let cand_e = eval_joint_energy(
                scorer_ctx, evaluator, &tree, &initial_flex, &defs, &initial_chis_rad,
                &cand_state, &cand_chis, &mut bufs.scratch, &chem_guard,
            );
            let accept = if !cand_e.is_finite() {
                false
            } else if cand_e <= f {
                true
            } else {
                rng.next_f64() < (-(cand_e - f) / 1.2).exp()
            };
            if accept {
                let (refined_st, refined_ch, refined_f, _) = joint_bfgs_minimize(
                    scorer_ctx, evaluator, &tree, &initial_flex, &defs, &initial_chis_rad,
                    &cand_state, &cand_chis, mc_bfgs_iters.max(1).min(8), 1.0e-4, &mut bufs, &chem_guard,
                );
                if refined_f.is_finite() && refined_f <= f + 1.0e-9 {
                    state = refined_st;
                    chis = refined_ch;
                    f = refined_f;
                    archive.push((state.clone(), chis.clone(), f));
                }
            }
        }
    }
    // Deterministic archive selection: sort by energy, cluster by ligand heavy RMSD.
    archive.sort_by(|a, b| {
        a.2.total_cmp(&b.2).then_with(|| a.1.iter().map(|v| v.to_bits()).cmp(b.1.iter().map(|v| v.to_bits())))
    });
    let mut selected: Vec<(TorsionState, Vec<f64>, f64, Vec<[f64; 3]>)> = Vec::new();
    let cutoff = cluster_rmsd.max(0.0);
    for (st, ch, f) in archive {
        let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
        tree.forward_kinematics(&st, &mut scratch);
        let coords = scratch.coords;
        if cutoff > 0.0 {
            let mut duplicate = false;
            for existing in &selected {
                if heavy_rmsd(&coords, &existing.3, &tree.heavy_indices) < cutoff {
                    duplicate = true;
                    break;
                }
            }
            if duplicate { continue; }
        }
        selected.push((st, ch, f, coords));
        if selected.len() >= n_polish { break; }
    }
    let out = PyList::empty(py);
    for (idx, (state, chis, total_e, coords)) in selected.into_iter().enumerate() {
        let flex_coords = build_flex_coords(&initial_flex, &defs, &initial_chis_rad, &chis);
        let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
        tree.forward_kinematics(&state, &mut scratch);
        let bd = scorer_ctx.eval_core_into(&scratch.coords, false, None);
        let flex_e = evaluator.eval_core(&scratch.coords, &flex_coords, None, None);
        let mut flat = Vec::with_capacity(tree.n_atoms * 3);
        for pt in &coords { flat.push(pt[0]); flat.push(pt[1]); flat.push(pt[2]); }
        let coords_arr: &PyArray2<f64> = PyArray1::from_vec(py, flat).reshape([tree.n_atoms, 3])?;
        let mut flat_flex = Vec::with_capacity(n_flex * 3);
        for pt in &flex_coords { flat_flex.push(pt[0]); flat_flex.push(pt[1]); flat_flex.push(pt[2]); }
        let flex_arr_out: &PyArray2<f64> = PyArray1::from_vec(py, flat_flex).reshape([n_flex, 3])?;
        let pdict = PyDict::new(py);
        pdict.set_item("index", idx)?;
        pdict.set_item("coordinates", coords_arr)?;
        pdict.set_item("flex_coordinates", flex_arr_out)?;
        pdict.set_item("translation", state.translation)?;
        pdict.set_item("quaternion", state.quaternion)?;
        pdict.set_item("torsions", state.torsions)?;
        pdict.set_item("chi_rad", chis.clone())?;
        pdict.set_item("chi_deg", chis.iter().map(|v| v.to_degrees()).collect::<Vec<_>>())?;
        pdict.set_item("total_score", total_e)?;
        pdict.set_item("background_score", bd.total_score)?;
        pdict.set_item("flex_energy", flex_e)?;
        let terms = PyDict::new(py);
        terms.set_item("gauss1", bd.gauss1)?;
        terms.set_item("gauss2", bd.gauss2)?;
        terms.set_item("repulsion", bd.repulsion)?;
        terms.set_item("hydrophobic", bd.hydrophobic)?;
        terms.set_item("hbond", bd.hbond)?;
        terms.set_item("elec", bd.elec)?;
        terms.set_item("internal", bd.internal)?;
        terms.set_item("box_wall", bd.box_wall)?;
        terms.set_item("flex", flex_e)?;
        terms.set_item("total_score", total_e)?;
        terms.set_item("hbond_count", bd.hbond_count)?;
        terms.set_item("hydrophobic_count", bd.hydrophobic_count)?;
        terms.set_item("clash_count", bd.clash_count)?;
        pdict.set_item("score_terms", terms)?;
        out.append(pdict)?;
    }
    Ok(out)
}


#[pyfunction]
#[pyo3(signature = (contexts_and_basins, *, samples=200))]
fn profile_exact_eval_phases<'py>(
    py: Python<'py>,
    contexts_and_basins: &'py PyAny,
    samples: usize,
) -> PyResult<&'py PyDict> {
    if samples == 0 || samples > 100_000 {
        return Err(PyValueError::new_err("samples must be in [1, 100000]"));
    }
    let items: Vec<PyObject> = contexts_and_basins
        .extract::<Vec<PyObject>>()
        .map_err(|_| PyValueError::new_err("contexts_and_basins must be a sequence of ligand dicts"))?;
    if items.is_empty() {
        return Err(PyValueError::new_err("contexts_and_basins must be non-empty"));
    }
    let item = items[0].as_ref(py);
    let ctx_obj = item.get_item("scorer_ctx")?;
    let tree_obj = item.get_item("tree")?;
    let ctx_ref: PyRef<NativeScorerV2Context> = ctx_obj.extract()?;
    let tree_ref: PyRef<NativeTorsionTree> = tree_obj.extract()?;
    let ctx_ptr = SharedPtr(&*ctx_ref as *const NativeScorerV2Context);
    let tree_ptr = SharedPtr(&tree_ref.inner as *const TorsionTree);
    let cands_obj = item.get_item("candidates")?;
    let raw_cands: Vec<PyObject> = cands_obj.extract()?;
    let n_rot = tree_ref.inner.n_rot;
    let mut states: Vec<TorsionState> = Vec::with_capacity(raw_cands.len());
    for cand_obj in &raw_cands {
        let cand = cand_obj.as_ref(py);
        let (translation, quaternion, torsions, _ge, _wid, _sid):
            (Vec<f64>, Vec<f64>, Vec<f64>, f64, usize, usize) = cand.extract()?;
        if translation.len() != 3 || quaternion.len() != 4 || torsions.len() != n_rot {
            return Err(PyValueError::new_err("candidate state shape mismatch"));
        }
        let qn = quat_normalize([quaternion[0], quaternion[1], quaternion[2], quaternion[3]]);
        states.push(TorsionState {
            translation: [translation[0], translation[1], translation[2]],
            quaternion: qn,
            torsions,
        });
    }
    if states.is_empty() {
        return Err(PyValueError::new_err("no candidates to profile"));
    }
    let stats = py.allow_threads(|| {
        let tree = tree_ptr.get();
        let ctx = ctx_ptr.get();
        let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
        let mut cgrad = vec![[0.0f64; 3]; tree.n_atoms];
        let mut qgrad = vec![0.0f64; 6 + tree.n_rot];
        let mut fk_ms = 0.0f64;
        let mut scorer_ms = 0.0f64;
        let mut project_ms = 0.0f64;
        let mut energy = 0.0f64;
        for i in 0..samples {
            let st = &states[i % states.len()];
            let t0 = Instant::now();
            tree.forward_kinematics(st, &mut scratch);
            let t1 = Instant::now();
            let bd = ctx.eval_core_into(&scratch.coords, false, Some(&mut cgrad));
            let t2 = Instant::now();
            tree.project_gradient(st, &cgrad, &mut scratch, &mut qgrad);
            let t3 = Instant::now();
            fk_ms += (t1 - t0).as_secs_f64() * 1000.0;
            scorer_ms += (t2 - t1).as_secs_f64() * 1000.0;
            project_ms += (t3 - t2).as_secs_f64() * 1000.0;
            energy = bd.total_score;
        }
        (fk_ms, scorer_ms, project_ms, energy)
    });
    let (fk_ms, scorer_ms, project_ms, energy) = stats;
    let d = PyDict::new(py);
    d.set_item("samples", samples)?;
    d.set_item("fk_total_ms", fk_ms)?;
    d.set_item("scorer_total_ms", scorer_ms)?;
    d.set_item("project_total_ms", project_ms)?;
    d.set_item("fk_ms_per_eval", fk_ms / (samples as f64))?;
    d.set_item("scorer_ms_per_eval", scorer_ms / (samples as f64))?;
    d.set_item("project_ms_per_eval", project_ms / (samples as f64))?;
    d.set_item("total_ms_per_eval", (fk_ms + scorer_ms + project_ms) / (samples as f64))?;
    d.set_item("sample_energy", energy)?;
    d.set_item("n_candidates", states.len())?;
    Ok(d)
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(run_rust_ils_docking, module)?)?;
    module.add_function(wrap_pyfunction!(cached_thread_pool_sizes, module)?)?;
    module.add_function(wrap_pyfunction!(polish_basins_batch_parallel, module)?)?;
    module.add_function(wrap_pyfunction!(profile_exact_eval_phases, module)?)?;
    module.add_function(wrap_pyfunction!(run_flex_ils_docking, module)?)?;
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

    #[test]
    fn thread_pool_cache_reuses_pool_per_thread_count() {
        let pool_a = get_or_create_thread_pool(2).unwrap();
        let pool_b = get_or_create_thread_pool(2).unwrap();
        assert!(Arc::ptr_eq(&pool_a, &pool_b));
        assert!(get_or_create_thread_pool(0).is_err());
        assert!(get_or_create_thread_pool(65).is_err());
    }

    #[test]
    fn polish_selection_is_deterministic_with_tie_break() {
        let make_cand = |worker: usize, step: usize, energy: f64| PolishCandidate {
            state: TorsionState {
                translation: [0.0, 0.0, 0.0],
                quaternion: [1.0, 0.0, 0.0, 0.0],
                torsions: vec![0.0],
            },
            grid_energy: energy,
            worker_id: worker,
            step_id: step,
        };
        let candidates = vec![
            make_cand(2, 1, 0.0),
            make_cand(1, 2, 0.0),
            make_cand(1, 1, -0.5),
            make_cand(3, 0, 1.0),
            make_cand(1, 0, 0.0),
        ];
        let scores = vec![0.0, 0.0, -1.0, 2.0, 0.0];
        let first = select_polish_candidate_indices(&candidates, &scores, 4);
        let second = select_polish_candidate_indices(&candidates, &scores, 4);
        assert_eq!(first, second);
        assert_eq!(first, vec![2, 4, 1, 0]);
        assert_eq!(select_polish_candidate_indices(&candidates, &scores, 2), vec![2, 4]);
    }

    #[test]
    fn parallel_polish_core_is_bit_deterministic() {
        let ref_coords = vec![
            [0.0, 0.0, 0.0],
            [1.5, 0.0, 0.0],
            [2.3, 1.2, 0.1],
            [3.7, 1.4, -0.3],
            [4.5, 2.6, 0.2],
            [5.8, 2.4, 0.8],
            [2.1, 2.5, 0.7],
            [3.0, 3.6, 1.1],
            [0.4, -1.3, 0.5],
            [-0.8, 0.7, -0.9],
        ];
        let heavy = vec![true; ref_coords.len()];
        let bonds = vec![
            (0, 1), (0, 8), (0, 9), (1, 2), (2, 3), (3, 4), (4, 5), (2, 6), (6, 7),
        ];
        let rot_bonds = vec![(1, 2), (2, 3), (3, 4), (2, 6)];
        let tree = TorsionTree::build(&ref_coords, &heavy, &bonds, &rot_bonds).unwrap();
        let init = TorsionState {
            translation: [0.3, -0.4, 0.2],
            quaternion: quat_normalize([0.9, 0.1, -0.2, 0.3]),
            torsions: vec![0.1, -0.2, 0.3, -0.1],
        };
        let target = {
            let mut scratch = TorsionScratch::new(tree.n_atoms, tree.nodes.len());
            tree.forward_kinematics(&init, &mut scratch);
            scratch.coords
        };
        let run_once = |pool: &Arc<ThreadPool>| -> Vec<(TorsionState, Vec<[f64; 3]>, usize)> {
            pool.install(|| {
                (0..16)
                    .into_par_iter()
                    .map(|_| {
                        let tree_ref = &tree;
                        let target_ref = &target;
                        let eval = |st: &TorsionState,
                                    sc: &mut TorsionScratch,
                                    cgrad: &mut [[f64; 3]],
                                    qgrad: &mut [f64]|
                         -> f64 {
                            tree_ref.forward_kinematics(st, sc);
                            let mut e = 0.0;
                            for (i, c) in sc.coords.iter().enumerate() {
                                let dx = [c[0] - target_ref[i][0], c[1] - target_ref[i][1], c[2] - target_ref[i][2]];
                                cgrad[i] = dx;
                                e += 0.5 * dot3(dx, dx);
                            }
                            tree_ref.project_gradient(st, cgrad, sc, qgrad);
                            e
                        };
                        polish_state_with_eval(&init, tree_ref, 40, eval)
                    })
                    .collect()
            })
        };
        let pool = get_or_create_thread_pool(4).unwrap();
        let first = run_once(&pool);
        let second = run_once(&pool);
        assert_eq!(first.len(), second.len());
        for (a, b) in first.iter().zip(second.iter()) {
            assert_eq!(a.0.translation.map(f64::to_bits), b.0.translation.map(f64::to_bits));
            assert_eq!(a.0.quaternion.map(f64::to_bits), b.0.quaternion.map(f64::to_bits));
            assert_eq!(a.0.torsions.iter().map(|v| v.to_bits()).collect::<Vec<_>>(),
                       b.0.torsions.iter().map(|v| v.to_bits()).collect::<Vec<_>>());
            assert_eq!(a.1.len(), b.1.len());
            for (ca, cb) in a.1.iter().zip(b.1.iter()) {
                for k in 0..3 {
                    assert_eq!(ca[k].to_bits(), cb[k].to_bits());
                }
            }
            assert_eq!(a.2, b.2);
        }
    }
}

#[cfg(test)]
mod stage_trace_tests {
    use super::*;

    fn entry(step_id: usize, x: f64, grid_energy: f64) -> BasinEntry {
        BasinEntry {
            state: TorsionState {
                translation: [0.0; 3],
                quaternion: [1.0, 0.0, 0.0, 0.0],
                torsions: vec![],
            },
            coords: vec![[x, 0.0, 0.0]],
            grid_energy,
            worker_id: 4,
            step_id,
        }
    }

    #[test]
    fn stage_trace_eviction_identifies_previous_archive_member() {
        let mut archive = vec![entry(0, 0.0, 1.0), entry(1, 5.0, 3.0)];
        let (action, victim) = insert_archive(&mut archive, entry(7, 0.1, 0.5), &[0], 1.0, 2);
        assert_eq!(action, "replace_cluster");
        let victim = victim.unwrap();
        assert_eq!(victim.candidate_id(), "w4_s0");
        assert_eq!(victim.reason, "lower_energy_in_same_cluster");
        let (action, victim) = insert_archive(&mut archive, entry(9, 9.0, 0.1), &[0], 1.0, 2);
        assert_eq!(action, "replace_worst");
        let victim = victim.unwrap();
        assert_eq!(victim.candidate_id(), "w4_s1");
        assert_eq!(victim.reason, "worst_energy_at_capacity");
        assert_eq!((archive[0].step_id, archive[1].step_id), (7, 9));
        for (x, expected) in [(0.1, "rejected_rmsd"), (15.0, "rejected_capacity")] {
            let (action, victim) = insert_archive(&mut archive, entry(10, x, 5.0), &[0], 1.0, 2);
            assert_eq!(action, expected);
            assert!(victim.is_none());
        }
    }
}

#[cfg(test)]
mod step12_t1_tests {
    use super::*;

    fn state_bits(state: &TorsionState) -> Vec<u64> {
        let mut out = Vec::with_capacity(6 + state.torsions.len());
        out.extend(state.translation.iter().map(|v| v.to_bits()));
        out.extend(state.quaternion.iter().map(|v| v.to_bits()));
        out.extend(state.torsions.iter().map(|v| v.to_bits()));
        out
    }

    #[test]
    fn adaptive_exhaustiveness_and_mc_schedule_rules() {
        assert_eq!(effective_exhaustiveness_for(4, 0), 4);
        assert_eq!(effective_exhaustiveness_for(11, 0), 11);
        assert_eq!(effective_exhaustiveness_for(12, 0), 24);
        assert_eq!(effective_exhaustiveness_for(16, 0), 24);
        assert_eq!(effective_exhaustiveness_for(16, 40), 16);
        assert_eq!(effective_exhaustiveness_for(32, 0), 32);

        assert_eq!(effective_mc_steps_for(40, 0, 9), 40);
        assert_eq!(effective_mc_steps_for(0, 0, 9), 456);
        assert_eq!(effective_mc_steps_for(0, 2, 9), 546);
        assert_eq!(effective_mc_steps_for(0, 3, 9), 740);
        assert_eq!(effective_mc_steps_for(0, 5, 9), 870);
        assert_eq!(effective_mc_steps_for(0, 6, 9), 1175);
        assert_eq!(effective_mc_steps_for(0, 10, 20), 1610);
        assert_eq!(effective_mc_steps_for(0, 0, 0), 420);
        assert_eq!(effective_mc_steps_for(0, 5, 100), 960);
        assert_eq!(effective_mc_steps_for(0, 10, 200), 1800);
    }

    #[test]
    fn low_rotor_concerted_and_fine_local_moves_are_deterministic_and_present() {
        let center = [0.0; 3];
        let half = [50.0; 3];
        let gyration_radius = 2.0;
        let init = TorsionState {
            translation: [0.0; 3],
            quaternion: [1.0, 0.0, 0.0, 0.0],
            torsions: vec![0.0, 0.0, 0.0],
        };
        let seed = 0x0123_4567_89ab_cdefu64;
        let mut rng = SplitMix64::new(seed);
        let mut concerted = 0usize;
        let mut fine_local = 0usize;
        let mut single_group = 0usize;
        let mut sequence: Vec<Vec<u64>> = Vec::new();
        for index in 0..4000 {
            let (cand, kind) = mutate_state_labeled(&init, &mut rng, center, half, gyration_radius);
            match kind {
                MoveKind::Concerted => {
                    concerted += 1;
                    assert_ne!(cand.translation, init.translation);
                    assert_ne!(cand.quaternion, init.quaternion);
                    assert!(cand.quaternion.iter().map(|v| v * v).sum::<f64>() > 0.999999);
                    assert_eq!(cand.torsions, init.torsions);
                }
                MoveKind::FineLocal => {
                    fine_local += 1;
                    assert_ne!(cand.translation, init.translation);
                    assert_ne!(cand.quaternion, init.quaternion);
                    for ax in 0..3 {
                        assert!((cand.translation[ax] - init.translation[ax]).abs() <= 0.5 + 1.0e-12);
                    }
                    assert_eq!(cand.torsions, init.torsions);
                }
                MoveKind::SingleGroup => {
                    single_group += 1;
                }
            }
            if index < 64 {
                sequence.push(state_bits(&cand));
            }
        }
        assert_eq!(concerted + fine_local + single_group, 4000);
        assert!(concerted >= 850 && concerted <= 1150, "concerted={concerted}");
        assert!(fine_local >= 450 && fine_local <= 750, "fine_local={fine_local}");
        assert!(single_group >= 2200 && single_group <= 2700, "single={single_group}");

        let mut replay_rng = SplitMix64::new(seed);
        for expected in sequence.iter() {
            let (cand, _) = mutate_state_labeled(&init, &mut replay_rng, center, half, gyration_radius);
            assert_eq!(&state_bits(&cand), expected);
        }
    }
}
