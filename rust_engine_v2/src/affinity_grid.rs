use crate::ils_search::get_or_create_thread_pool;
use crate::scorer_v2::flex_sidechains::{
    eval_flex_ligand_interactions, FlexParams,
};
use crate::scorer_v2::{
    eval_water_site_potential, metal_coordination_pair_energy_and_deriv,
    pair_base_terms, switch_and_deriv, NativeScorerV2Context,
};
use numpy::{PyArray2, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;
use rayon::ThreadPool;
use std::collections::HashMap;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, RwLock};
use std::time::Instant;

const CAP_START_KCAL: f64 = 400.0;
const CAP_SPAN_KCAL: f64 = 100.0; // Smoothly caps extreme overlap at 500.0 kcal/mol
const OUT_OF_GRID_WALL_K: f64 = 50.0;
const RADIAL_TABLE_DR: f64 = 0.005;
const PAULI_CELL_SIZE: f64 = 3.2;
const R_SAFE_EPS: f64 = 1.0e-12;

/// Fused multiply-add when the compilation target enables hardware FMA;
/// plain multiply/add otherwise (portable x86-64 baseline has no FMA and
/// `f32::mul_add` would lower to a costly out-of-line libm `fmaf` call).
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

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GridPrecision {
    F64,
    F32,
}

impl GridPrecision {
    pub fn parse(value: &str) -> Result<Self, String> {
        match value.trim().to_ascii_lowercase().as_str() {
            "f64" | "fp64" | "float64" => Ok(Self::F64),
            "f32" | "fp32" | "float32" => Ok(Self::F32),
            other => Err(format!(
                "unsupported grid_precision '{other}'; expected 'f64' or 'f32'"
            )),
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::F64 => "f64",
            Self::F32 => "f32",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub(crate) struct LigAtomTypeKey {
    radius_bits: u64,
    vdw_bits: u64,
    is_hyd: bool,
    is_donor: bool,
    is_acceptor: bool,
    is_metal_coordinating: bool,
}

/// Standard ScorerV2/Vina organic ligand heavy-atom palette covering C/N/O/S/P/F/Cl/Br/I/B/Si/Se.
/// Exotic ligand types outside this palette are lazily built on first encounter and cached.
fn standard_ligand_palette() -> Vec<LigAtomTypeKey> {
    const SPECS: &[(f64, f64, bool, bool, bool)] = &[
        // Carbon: hydrophobic & polar
        (1.90, 1.70, true, false, false),
        (1.90, 1.70, false, false, false),
        // Nitrogen: DA, D, A, none
        (1.80, 1.60, false, true, true),
        (1.80, 1.60, false, true, false),
        (1.80, 1.60, false, false, true),
        (1.80, 1.60, false, false, false),
        // Oxygen: DA, A, D, none
        (1.70, 1.55, false, true, true),
        (1.70, 1.55, false, false, true),
        (1.70, 1.55, false, true, false),
        (1.70, 1.55, false, false, false),
        // Sulfur
        (2.00, 1.80, true, false, false),
        (2.00, 1.80, false, false, false),
        (2.00, 1.80, false, true, false),
        (2.00, 1.80, false, false, true),
        (2.00, 1.80, false, true, true),
        // Bromine hydride-style & Selenium (radius 2.00 / vdw 1.90)
        (2.00, 1.90, true, false, false),
        // Phosphorus / Silicon
        (2.10, 1.95, false, false, false),
        (2.10, 2.10, false, false, false),
        // Halogens & Boron: F, Cl, I, B
        (1.50, 1.50, false, false, false),
        (1.80, 1.80, true, false, false),
        (2.20, 2.10, true, false, false),
        (1.92, 1.92, false, false, false),
    ];
    SPECS
        .iter()
        .map(
            |&(radius, vdw, is_hyd, is_donor, is_acceptor)| LigAtomTypeKey {
            radius_bits: radius.to_bits(),
            vdw_bits: vdw.to_bits(),
            is_hyd,
            is_donor,
            is_acceptor,
            is_metal_coordinating: false,
        },
        )
        .collect()
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
struct RecAtomTypeKey {
    radius_bits: u64,
    vdw_bits: u64,
    is_hyd: bool,
    is_donor: bool,
    is_acceptor: bool,
    is_metal: bool,
    is_binding_water: bool,
}

#[derive(Clone, Copy, Debug)]
struct RecAtomCompact {
    pos: [f64; 3],
    rtype: usize,
}

#[derive(Clone, Copy, Debug)]
struct ScorerGridParams {
    r_on: f64,
    r_cut: f64,
    w_g1: f64,
    w_g2: f64,
    w_rep: f64,
    w_hyd: f64,
    w_hb: f64,
    soft_rep_scale: f64,
    metal_coordination: bool,
    keep_binding_waters: bool,
}

impl ScorerGridParams {
    fn from_ctx(ctx: &NativeScorerV2Context) -> Self {
        Self {
            r_on: ctx.r_on,
            r_cut: ctx.r_cut,
            w_g1: ctx.w_g1,
            w_g2: ctx.w_g2,
            w_rep: ctx.w_rep,
            w_hyd: ctx.w_hyd,
            w_hb: ctx.w_hb,
            soft_rep_scale: ctx.soft_rep_scale,
            metal_coordination: ctx.metal_coordination,
            keep_binding_waters: ctx.keep_binding_waters,
        }
    }
}

#[derive(Clone, Copy, Debug)]
struct PauliRecAtom {
    pos: [f64; 3],
    vdw: f64,
}

/// Flat O(1)-lookup 3D spatial cell grid for EXACT continuous C^1 Pauli Core exclusion wall.
///
/// Separating the stiff short-range Pauli Core (`w_core = 80.0`, `r < 0.77 * (vdw_i + vdw_j) <= 3.1 A`)
/// from the smooth trilinear grid eliminates trilinear cliff leakage near H-bond minima (`2.65-2.90 A`)
/// while adding < 5% cost (typically 0-1 receptor atoms within 3.1 A).
pub(crate) struct FlatPauliCellGrid {
    origin: [f64; 3],
    inv_cell: f64,
    dims: [usize; 3],
    offsets: Vec<u32>, // length = nx*ny*nz + 1
    atoms: Vec<PauliRecAtom>,
    core_vdw_ratio: f64,
    w_core: f64,
}

impl FlatPauliCellGrid {
    fn build(
        ctx: &NativeScorerV2Context,
        grid_origin: [f64; 3],
        grid_hi: [f64; 3],
    ) -> Self {
        let pad = PAULI_CELL_SIZE;
        let origin = [
            grid_origin[0] - pad,
            grid_origin[1] - pad,
            grid_origin[2] - pad,
        ];
        let inv_cell = 1.0 / PAULI_CELL_SIZE;
        let dims = [
            (((grid_hi[0] + pad - origin[0]) * inv_cell).ceil() as usize).max(1),
            (((grid_hi[1] + pad - origin[1]) * inv_cell).ceil() as usize).max(1),
            (((grid_hi[2] + pad - origin[2]) * inv_cell).ceil() as usize).max(1),
        ];
        let n_cells = dims[0] * dims[1] * dims[2];

        // Collect non-metal receptor heavy atoms inside padded grid box
        let mut raw: Vec<(usize, PauliRecAtom)> = Vec::new();
        for rj in 0..ctx.rec_heavy_coords.len() {
            if ctx.rec_heavy_metal[rj]
                || (ctx.keep_binding_waters && ctx.rec_heavy_binding_water[rj])
                || ctx.rec_heavy_flexible_sidechain[rj]
            {
                continue;
            }
            let p = ctx.rec_heavy_coords[rj];
            let cx = ((p[0] - origin[0]) * inv_cell).floor() as isize;
            let cy = ((p[1] - origin[1]) * inv_cell).floor() as isize;
            let cz = ((p[2] - origin[2]) * inv_cell).floor() as isize;
            if cx < 0
                || cy < 0
                || cz < 0
                || cx >= dims[0] as isize
                || cy >= dims[1] as isize
                || cz >= dims[2] as isize
            {
                continue;
            }
            let cid = (cz as usize) * (dims[1] * dims[0]) + (cy as usize) * dims[0] + (cx as usize);
            raw.push((
                cid,
                PauliRecAtom {
                    pos: p,
                    vdw: ctx.rec_heavy_vdw[rj],
                },
            ));
        }

        let mut counts = vec![0u32; n_cells];
        for &(cid, _) in &raw {
            counts[cid] += 1;
        }
        let mut offsets = vec![0u32; n_cells + 1];
        for i in 0..n_cells {
            offsets[i + 1] = offsets[i] + counts[i];
        }
        let mut cursor = offsets[..n_cells].to_vec();
        let mut atoms = vec![
            PauliRecAtom {
                pos: [0.0; 3],
                vdw: 0.0,
            };
            raw.len()
        ];
        for (cid, atom) in raw {
            let pos = cursor[cid] as usize;
            atoms[pos] = atom;
            cursor[cid] += 1;
        }

        Self {
            origin,
            inv_cell,
            dims,
            offsets,
            atoms,
            core_vdw_ratio: ctx.core_vdw_ratio,
            w_core: ctx.w_core,
        }
    }

    #[inline]
    fn eval_add(
        &self,
        lig_coords: &[[f64; 3]],
        lig_heavy_indices: &[usize],
        lig_heavy_vdw: &[f64],
        compute_grad: bool,
        grad: &mut [[f64; 3]],
    ) -> f64 {
        if self.w_core <= 0.0 || self.atoms.is_empty() {
            return 0.0;
        }
        let [nx, ny, nz] = self.dims;
        let nx_i = nx as isize;
        let ny_i = ny as isize;
        let nz_i = nz as isize;
        let stride_z = ny * nx;
        let core_ratio = self.core_vdw_ratio;
        let w_core = self.w_core;

        let mut e_core = 0.0;
        for (hi, &li) in lig_heavy_indices.iter().enumerate() {
            let lp = lig_coords[li];
            let l_vdw = lig_heavy_vdw[hi];
            let cx = ((lp[0] - self.origin[0]) * self.inv_cell).floor() as isize;
            let cy = ((lp[1] - self.origin[1]) * self.inv_cell).floor() as isize;
            let cz = ((lp[2] - self.origin[2]) * self.inv_cell).floor() as isize;

            let z0 = (cz - 1).max(0);
            let z1 = (cz + 1).min(nz_i - 1);
            let y0 = (cy - 1).max(0);
            let y1 = (cy + 1).min(ny_i - 1);
            let x0 = (cx - 1).max(0);
            let x1 = (cx + 1).min(nx_i - 1);
            if z0 > z1 || y0 > y1 || x0 > x1 {
                continue;
            }

            let mut gx = 0.0;
            let mut gy = 0.0;
            let mut gz = 0.0;
            for zz in z0..=z1 {
                let z_off = (zz as usize) * stride_z;
                for yy in y0..=y1 {
                    let zy_off = z_off + (yy as usize) * nx;
                    let start = self.offsets[zy_off + (x0 as usize)] as usize;
                    let end = self.offsets[zy_off + (x1 as usize) + 1] as usize;
                    for atom in &self.atoms[start..end] {
                        let ux = lp[0] - atom.pos[0];
                        let uy = lp[1] - atom.pos[1];
                        let uz = lp[2] - atom.pos[2];
                        let r_core = core_ratio * (l_vdw + atom.vdw);
                        let r2 = ux * ux + uy * uy + uz * uz;
                        if r2 >= r_core * r_core {
                            continue;
                        }
                        let r = r2.sqrt();
                        let pen = r_core - r;
                        e_core += w_core * pen * pen;
                        if compute_grad && r > R_SAFE_EPS {
                            let coeff = (-2.0 * w_core * pen) / r;
                            gx += coeff * ux;
                            gy += coeff * uy;
                            gz += coeff * uz;
                        }
                    }
                }
            }
            if compute_grad {
                grad[li][0] += gx;
                grad[li][1] += gy;
                grad[li][2] += gz;
            }
        }
        e_core
    }
}

/// Contiguous 3D grid values for a single ligand atom type, indexed as `iz * ny * nx + iy * nx + ix`.
/// Channel-major storage places `(ix, iy, iz)` and `(ix+1, iy, iz)` adjacent in memory (same cache line)
/// and enables lock-free lazy channel caching in `NativeReceptorGridCache`.
pub(crate) enum GridChannelData {
    F64(Vec<f64>),
    F32(Vec<f32>),
}

fn validate_grid_args(
    ctx: &NativeScorerV2Context,
    spacing: f64,
    margin: f64,
) -> Result<(), String> {
    if !spacing.is_finite() || spacing <= 0.05 || spacing > 2.0 {
        return Err(format!("invalid grid spacing: {spacing}"));
    }
    if !margin.is_finite() || margin < 0.0 {
        return Err(format!("invalid grid margin: {margin}"));
    }
    if ctx.directional_hbond || ctx.w_elec != 0.0 {
        return Err(
            "3D affinity grid currently supports V2-Base-ND (directional_hbond=false, w_elec=0)"
                .to_owned(),
        );
    }
    Ok(())
}

fn compute_grid_geometry(
    ctx: &NativeScorerV2Context,
    spacing: f64,
    margin: f64,
) -> ([f64; 3], [usize; 3], [f64; 3]) {
    let mut origin = [0.0; 3];
    let mut dims = [0usize; 3];
    let mut hi_bound = [0.0; 3];
    for axis in 0..3 {
        let lo = ctx.box_center[axis] - ctx.box_half[axis] - margin;
        let span = 2.0 * (ctx.box_half[axis] + margin);
        let n = (span / spacing).ceil() as usize + 1;
        origin[axis] = lo;
        dims[axis] = n.max(2);
        hi_bound[axis] = lo + ((dims[axis] - 1) as f64) * spacing;
    }
    (origin, dims, hi_bound)
}

fn extract_active_receptor(
    ctx: &NativeScorerV2Context,
    origin: [f64; 3],
    hi_bound: [f64; 3],
) -> (Vec<RecAtomCompact>, Vec<RecAtomTypeKey>) {
    let r_cut = ctx.r_cut;
    let mut rec_type_map: HashMap<RecAtomTypeKey, usize> = HashMap::new();
    let mut rec_types: Vec<RecAtomTypeKey> = Vec::new();
    let mut active_rec: Vec<RecAtomCompact> = Vec::new();
    for rj in 0..ctx.rec_heavy_coords.len() {
        if ctx.rec_heavy_flexible_sidechain[rj] {
            continue;
        }
        let p = ctx.rec_heavy_coords[rj];
        if p[0] < origin[0] - r_cut
            || p[0] > hi_bound[0] + r_cut
            || p[1] < origin[1] - r_cut
            || p[1] > hi_bound[1] + r_cut
            || p[2] < origin[2] - r_cut
            || p[2] > hi_bound[2] + r_cut
        {
            continue;
        }
        let rkey = RecAtomTypeKey {
            radius_bits: ctx.rec_heavy_radii[rj].to_bits(),
            vdw_bits: ctx.rec_heavy_vdw[rj].to_bits(),
            is_hyd: ctx.rec_heavy_hyd[rj],
            is_donor: ctx.rec_heavy_donor[rj],
            is_acceptor: ctx.rec_heavy_acceptor[rj],
            is_metal: ctx.rec_heavy_metal[rj],
            is_binding_water: ctx.keep_binding_waters
                && ctx.rec_heavy_binding_water[rj],
        };
        let rt = *rec_type_map.entry(rkey).or_insert_with(|| {
            let id = rec_types.len();
            rec_types.push(rkey);
            id
        });
        active_rec.push(RecAtomCompact { pos: p, rtype: rt });
    }
    (active_rec, rec_types)
}

fn deduplicate_ligand_types(ctx: &NativeScorerV2Context) -> (Vec<LigAtomTypeKey>, Vec<usize>) {
    let n_lh = ctx.lig_heavy_indices.len();
    let mut lig_type_map: HashMap<LigAtomTypeKey, usize> = HashMap::new();
    let mut lig_types: Vec<LigAtomTypeKey> = Vec::new();
    let mut lig_type_of_heavy = Vec::with_capacity(n_lh);
    for hi in 0..n_lh {
        let key = LigAtomTypeKey {
            radius_bits: ctx.lig_heavy_radii[hi].to_bits(),
            vdw_bits: ctx.lig_heavy_vdw[hi].to_bits(),
            is_hyd: ctx.lig_heavy_hyd[hi],
            is_donor: ctx.lig_heavy_donor[hi],
            is_acceptor: ctx.lig_heavy_acceptor[hi],
            is_metal_coordinating: ctx.metal_coordination
                && ctx.lig_heavy_metal_coordinating[hi],
        };
        let tid = *lig_type_map.entry(key).or_insert_with(|| {
            let id = lig_types.len();
            lig_types.push(key);
            id
        });
        lig_type_of_heavy.push(tid);
    }
    (lig_types, lig_type_of_heavy)
}

/// Build 3D smooth affinity grid channels for `lig_types` in parallel over z-slices.
/// Computes `(r, bin, frac)` once per active `(atom, iz, iy, ix)` and updates all requested
/// ligand-type channels with sequential `ix` writes.
fn build_channels(
    active_rec: &[RecAtomCompact],
    rec_types: &[RecAtomTypeKey],
    lig_types: &[LigAtomTypeKey],
    params: ScorerGridParams,
    origin: [f64; 3],
    spacing: f64,
    dims: [usize; 3],
    precision: GridPrecision,
    pool: Option<&ThreadPool>,
) -> Vec<Arc<GridChannelData>> {
    let n_lt = lig_types.len();
    let [nx, ny, nz] = dims;
    let slice_voxels = ny * nx;
    let total_voxels = nz * slice_voxels;
    if n_lt == 0 {
        return Vec::new();
    }

    let r_cut = params.r_cut;
    let r_cut_sq = r_cut * r_cut;
    let n_rec_types = rec_types.len();
    let n_bins = (r_cut / RADIAL_TABLE_DR).ceil() as usize + 2;
    let inv_dr = 1.0 / RADIAL_TABLE_DR;
    let inv_h = 1.0 / spacing;
    let max_bin = n_bins - 2;

    // Layout: [(rt * n_lt + lt) * n_bins + bin] -> contiguous in `bin` for each (rt, lt) pair.
    let mut radial_f64 = vec![0.0f64; n_rec_types * n_lt * n_bins];
    for (rt, rk) in rec_types.iter().enumerate() {
        let r_rec = f64::from_bits(rk.radius_bits);
        for (lt, lk) in lig_types.iter().enumerate() {
            let r_lig = f64::from_bits(lk.radius_bits);
            let is_hyd = lk.is_hyd && rk.is_hyd;
            let is_metal_hb =
                lk.is_acceptor && rk.is_metal && !params.metal_coordination;
            let is_l_don_r_acc = lk.is_donor && rk.is_acceptor;
            let is_r_don_l_acc = lk.is_acceptor && rk.is_donor && !rk.is_metal;
            let is_hb = is_metal_hb || is_l_don_r_acc || is_r_don_l_acc;
            let base = (rt * n_lt + lt) * n_bins;
            for bin in 0..n_bins {
                let r = (bin as f64) * RADIAL_TABLE_DR;
                if r >= r_cut {
                    continue;
                }
                let (s, _) = switch_and_deriv(r, params.r_on, r_cut);
                let d = r - (r_lig + r_rec);
                let (f_tot, _, _, _, _, _, _) = pair_base_terms(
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
                let mut radial_value = s * f_tot;
                if params.metal_coordination
                    && rk.is_metal
                    && lk.is_metal_coordinating
                {
                    let (e_metal, _) =
                        metal_coordination_pair_energy_and_deriv(r);
                    radial_value += e_metal;
                }
                radial_f64[base + bin] = radial_value;
            }
        }
    }

    match precision {
        GridPrecision::F64 => {
            let compute_slices = || -> Vec<Vec<f64>> {
                (0..nz)
                    .into_par_iter()
                    .map(|iz| {
                        let zg = origin[2] + (iz as f64) * spacing;
                        // Local buffer: [lt * slice_voxels + iy * nx + ix]
                        let mut z_buf = vec![0.0f64; n_lt * slice_voxels];
                        let mut row_entries: Vec<(usize, usize, f64)> = Vec::with_capacity(64);

                        for atom in active_rec {
                            let dz = zg - atom.pos[2];
                            let dz2 = dz * dz;
                            if dz2 >= r_cut_sq {
                                continue;
                            }
                            let rem_y = (r_cut_sq - dz2).sqrt();
                            let iy_min = (((atom.pos[1] - rem_y - origin[1]) * inv_h).ceil() as isize)
                                .clamp(0, (ny as isize) - 1)
                                as usize;
                            let iy_max = (((atom.pos[1] + rem_y - origin[1]) * inv_h).floor() as isize)
                                .clamp(-1, (ny as isize) - 1);
                            if iy_max < iy_min as isize {
                                continue;
                            }
                            let iy_max = iy_max as usize;
                            let rt_base = atom.rtype * n_lt * n_bins;

                            for iy in iy_min..=iy_max {
                                let yg = origin[1] + (iy as f64) * spacing;
                                let dy = yg - atom.pos[1];
                                let dzy2 = dz2 + dy * dy;
                                if dzy2 >= r_cut_sq {
                                    continue;
                                }
                                let rem_x = (r_cut_sq - dzy2).sqrt();
                                let ix_min = (((atom.pos[0] - rem_x - origin[0]) * inv_h).ceil() as isize)
                                    .clamp(0, (nx as isize) - 1)
                                    as usize;
                                let ix_max = (((atom.pos[0] + rem_x - origin[0]) * inv_h).floor() as isize)
                                    .clamp(-1, (nx as isize) - 1);
                                if ix_max < ix_min as isize {
                                    continue;
                                }
                                let ix_max = ix_max as usize;

                                row_entries.clear();
                                for ix in ix_min..=ix_max {
                                    let xg = origin[0] + (ix as f64) * spacing;
                                    let dx = xg - atom.pos[0];
                                    let r2 = dzy2 + dx * dx;
                                    if r2 >= r_cut_sq {
                                        continue;
                                    }
                                    let r = r2.sqrt();
                                    let pos_f = r * inv_dr;
                                    let bin = (pos_f as usize).min(max_bin);
                                    let frac = pos_f - (bin as f64);
                                    row_entries.push((ix, bin, frac));
                                }
                                if row_entries.is_empty() {
                                    continue;
                                }
                                let row_off = iy * nx;
                                for lt in 0..n_lt {
                                    let tbl = &radial_f64[rt_base + lt * n_bins..];
                                    let dst_row = &mut z_buf[lt * slice_voxels + row_off..];
                                    for &(ix, bin, frac) in &row_entries {
                                        let one_m = 1.0 - frac;
                                        dst_row[ix] += one_m * tbl[bin] + frac * tbl[bin + 1];
                                    }
                                }
                            }
                        }

                        // Smooth saturation cap at 500 kcal/mol (identity for all E <= 400 kcal/mol)
                        for v in &mut z_buf {
                            if *v > CAP_START_KCAL {
                                let excess = (*v - CAP_START_KCAL) / CAP_SPAN_KCAL;
                                *v = CAP_START_KCAL + CAP_SPAN_KCAL * excess.tanh();
                            }
                        }
                        z_buf
                    })
                    .collect()
            };

            let z_slices = if let Some(p) = pool {
                p.install(compute_slices)
            } else {
                compute_slices()
            };

            let mut channels: Vec<Vec<f64>> = (0..n_lt)
                .map(|_| vec![0.0f64; total_voxels])
                .collect();
            for (iz, z_buf) in z_slices.into_iter().enumerate() {
                let dst_start = iz * slice_voxels;
                let dst_end = dst_start + slice_voxels;
                for lt in 0..n_lt {
                    let src_start = lt * slice_voxels;
                    channels[lt][dst_start..dst_end]
                        .copy_from_slice(&z_buf[src_start..src_start + slice_voxels]);
                }
            }
            channels
                .into_iter()
                .map(|v| Arc::new(GridChannelData::F64(v)))
                .collect()
        }
        GridPrecision::F32 => {
            let radial_f32: Vec<f32> = radial_f64.iter().map(|&v| v as f32).collect();
            let r_cut_sq_f32 = r_cut_sq as f32;
            let inv_dr_f32 = inv_dr as f32;
            let spacing_f32 = spacing as f32;
            let ox_f32 = origin[0] as f32;

            let compute_slices = || -> Vec<Vec<f32>> {
                (0..nz)
                    .into_par_iter()
                    .map(|iz| {
                        let zg = origin[2] + (iz as f64) * spacing;
                        let mut z_buf = vec![0.0f32; n_lt * slice_voxels];
                        let mut row_entries: Vec<(u16, u16, f32)> = Vec::with_capacity(64);

                        for atom in active_rec {
                            let dz = zg - atom.pos[2];
                            let dz2 = dz * dz;
                            if dz2 >= r_cut_sq {
                                continue;
                            }
                            let rem_y = (r_cut_sq - dz2).sqrt();
                            let iy_min = (((atom.pos[1] - rem_y - origin[1]) * inv_h).ceil() as isize)
                                .clamp(0, (ny as isize) - 1)
                                as usize;
                            let iy_max = (((atom.pos[1] + rem_y - origin[1]) * inv_h).floor() as isize)
                                .clamp(-1, (ny as isize) - 1);
                            if iy_max < iy_min as isize {
                                continue;
                            }
                            let iy_max = iy_max as usize;
                            let rt_base = atom.rtype * n_lt * n_bins;
                            let ax_f32 = atom.pos[0] as f32;

                            for iy in iy_min..=iy_max {
                                let yg = origin[1] + (iy as f64) * spacing;
                                let dy = yg - atom.pos[1];
                                let dzy2 = dz2 + dy * dy;
                                if dzy2 >= r_cut_sq {
                                    continue;
                                }
                                let rem_x = (r_cut_sq - dzy2).sqrt();
                                let ix_min = (((atom.pos[0] - rem_x - origin[0]) * inv_h).ceil() as isize)
                                    .clamp(0, (nx as isize) - 1)
                                    as usize;
                                let ix_max = (((atom.pos[0] + rem_x - origin[0]) * inv_h).floor() as isize)
                                    .clamp(-1, (nx as isize) - 1);
                                if ix_max < ix_min as isize {
                                    continue;
                                }
                                let ix_max = ix_max as usize;
                                let dzy2_f32 = dzy2 as f32;

                                row_entries.clear();
                                for ix in ix_min..=ix_max {
                                    let dx = (ox_f32 + (ix as f32) * spacing_f32) - ax_f32;
                                    let r2 = fma32(dx, dx, dzy2_f32);
                                    if r2 >= r_cut_sq_f32 {
                                        continue;
                                    }
                                    let r = r2.sqrt();
                                    let pos_f = r * inv_dr_f32;
                                    let bin = (pos_f as usize).min(max_bin);
                                    let frac = pos_f - (bin as f32);
                                    row_entries.push((ix as u16, bin as u16, frac));
                                }
                                if row_entries.is_empty() {
                                    continue;
                                }
                                let row_off = iy * nx;
                                for lt in 0..n_lt {
                                    let tbl = &radial_f32[rt_base + lt * n_bins..];
                                    let dst_row = &mut z_buf[lt * slice_voxels + row_off..];
                                    for &(ix_u16, bin_u16, frac) in &row_entries {
                                        let bin = bin_u16 as usize;
                                        let v0 = tbl[bin];
                                        let v1 = tbl[bin + 1];
                                        dst_row[ix_u16 as usize] += fma32(frac, v1 - v0, v0);
                                    }
                                }
                            }
                        }

                        for v in &mut z_buf {
                            if (*v as f64) > CAP_START_KCAL {
                                let excess = ((*v as f64) - CAP_START_KCAL) / CAP_SPAN_KCAL;
                                *v = (CAP_START_KCAL + CAP_SPAN_KCAL * excess.tanh()) as f32;
                            }
                        }
                        z_buf
                    })
                    .collect()
            };

            let z_slices = if let Some(p) = pool {
                p.install(compute_slices)
            } else {
                compute_slices()
            };

            let mut channels: Vec<Vec<f32>> = (0..n_lt)
                .map(|_| vec![0.0f32; total_voxels])
                .collect();
            for (iz, z_buf) in z_slices.into_iter().enumerate() {
                let dst_start = iz * slice_voxels;
                let dst_end = dst_start + slice_voxels;
                for lt in 0..n_lt {
                    let src_start = lt * slice_voxels;
                    channels[lt][dst_start..dst_end]
                        .copy_from_slice(&z_buf[src_start..src_start + slice_voxels]);
                }
            }
            channels
                .into_iter()
                .map(|v| Arc::new(GridChannelData::F32(v)))
                .collect()
        }
    }
}

/// 3D precomputed receptor affinity grid for `scorer_v2` (V2-Base-ND) paired with
/// an exact O(1) flat-cell C^1 Pauli Core evaluator (eliminating trilinear cliff error).
pub struct ReceptorAffinityGrid {
    pub origin: [f64; 3],
    pub spacing: f64,
    pub inv_spacing: f64,
    pub dims: [usize; 3], // [nx, ny, nz]
    pub precision: GridPrecision,
    pub n_lig_types: usize,
    pub lig_type_of_heavy: Vec<usize>,
    channels: Vec<Arc<GridChannelData>>,
    pauli_grid: Arc<FlatPauliCellGrid>,
    binding_water_coords: Vec<[f64; 3]>,
    binding_water_vdw: Vec<f64>,
    grid_lig_heavy_vdw: Vec<f64>,
    grid_lig_heavy_hbond_capable: Vec<bool>,
    grid_lig_heavy_radii: Vec<f64>,
    grid_lig_heavy_hyd: Vec<bool>,
    grid_lig_heavy_donor: Vec<bool>,
    grid_lig_heavy_acceptor: Vec<bool>,
    flex_coords: Vec<[f64; 3]>,
    flex_radii: Vec<f64>,
    flex_vdw: Vec<f64>,
    flex_hyd: Vec<bool>,
    flex_donor: Vec<bool>,
    flex_acceptor: Vec<bool>,
    flex_params: FlexParams,
}

fn extract_grid_flex_metadata(
    ctx: &NativeScorerV2Context,
) -> (
    Vec<[f64; 3]>,
    Vec<f64>,
    Vec<f64>,
    Vec<bool>,
    Vec<bool>,
    Vec<bool>,
) {
    let mut coords = Vec::new();
    let mut radii = Vec::new();
    let mut vdw = Vec::new();
    let mut hyd = Vec::new();
    let mut donor = Vec::new();
    let mut acceptor = Vec::new();
    if ctx.flex_residues.is_empty() {
        return (coords, radii, vdw, hyd, donor, acceptor);
    }
    for rj in 0..ctx.rec_heavy_coords.len() {
        if !ctx.rec_heavy_flexible_sidechain[rj] {
            continue;
        }
        coords.push(ctx.rec_heavy_coords[rj]);
        radii.push(ctx.rec_heavy_radii[rj]);
        vdw.push(ctx.rec_heavy_vdw[rj]);
        hyd.push(ctx.rec_heavy_hyd[rj]);
        donor.push(ctx.rec_heavy_donor[rj]);
        acceptor.push(ctx.rec_heavy_acceptor[rj]);
    }
    (coords, radii, vdw, hyd, donor, acceptor)
}

fn extract_grid_water_metadata(
    ctx: &NativeScorerV2Context,
) -> (Vec<[f64; 3]>, Vec<f64>) {
    let mut coords = Vec::new();
    let mut vdw = Vec::new();
    if !ctx.keep_binding_waters {
        return (coords, vdw);
    }
    for rj in 0..ctx.rec_heavy_binding_water.len() {
        if ctx.rec_heavy_binding_water[rj] {
            coords.push(ctx.rec_heavy_coords[rj]);
            vdw.push(ctx.rec_heavy_vdw[rj]);
        }
    }
    (coords, vdw)
}

fn extract_grid_ligand_metadata(ctx: &NativeScorerV2Context) -> (Vec<f64>, Vec<bool>) {
    let vdw = ctx.lig_heavy_vdw.clone();
    let hbond_capable = (0..ctx.lig_heavy_indices.len())
        .map(|hi| ctx.lig_heavy_donor[hi] || ctx.lig_heavy_acceptor[hi])
        .collect();
    (vdw, hbond_capable)
}

impl ReceptorAffinityGrid {
    pub fn build(
        ctx: &NativeScorerV2Context,
        spacing: f64,
        margin: f64,
        precision: GridPrecision,
        pool: Option<&ThreadPool>,
    ) -> Result<Self, String> {
        validate_grid_args(ctx, spacing, margin)?;
        let (lig_types, lig_type_of_heavy) = deduplicate_ligand_types(ctx);
        let n_lig_types = lig_types.len();
        let (origin, dims, hi_bound) = compute_grid_geometry(ctx, spacing, margin);
        let (active_rec, rec_types) = extract_active_receptor(ctx, origin, hi_bound);
        let params = ScorerGridParams::from_ctx(ctx);
        let channels = build_channels(
            &active_rec,
            &rec_types,
            &lig_types,
            params,
            origin,
            spacing,
            dims,
            precision,
            pool,
        );
        let pauli_grid = Arc::new(FlatPauliCellGrid::build(ctx, origin, hi_bound));
        let (binding_water_coords, binding_water_vdw) = extract_grid_water_metadata(ctx);
        let (grid_lig_heavy_vdw, grid_lig_heavy_hbond_capable) =
            extract_grid_ligand_metadata(ctx);
        let (
            flex_coords,
            flex_radii,
            flex_vdw,
            flex_hyd,
            flex_donor,
            flex_acceptor,
        ) = extract_grid_flex_metadata(ctx);
        let flex_params = FlexParams::from_ctx(ctx);

        Ok(Self {
            origin,
            spacing,
            inv_spacing: 1.0 / spacing,
            dims,
            precision,
            n_lig_types,
            lig_type_of_heavy,
            channels,
            pauli_grid,
            binding_water_coords,
            binding_water_vdw,
            grid_lig_heavy_vdw,
            grid_lig_heavy_hbond_capable,
            grid_lig_heavy_radii: ctx.lig_heavy_radii.clone(),
            grid_lig_heavy_hyd: ctx.lig_heavy_hyd.clone(),
            grid_lig_heavy_donor: ctx.lig_heavy_donor.clone(),
            grid_lig_heavy_acceptor: ctx.lig_heavy_acceptor.clone(),
            flex_coords,
            flex_radii,
            flex_vdw,
            flex_hyd,
            flex_donor,
            flex_acceptor,
            flex_params,
        })
    }

    /// Evaluate smooth trilinear grid + EXACT flat-cell C^1 Pauli Core intermolecular energy & grad.
    /// Overwrites heavy-atom entries in `grad` and writes exact intermolecular gradients into `grad[li]`.
    #[inline]
    pub fn eval_inter_and_grad(
        &self,
        lig_coords: &[[f64; 3]],
        lig_heavy_indices: &[usize],
        lig_heavy_vdw: &[f64],
        compute_grad: bool,
        grad: &mut [[f64; 3]],
    ) -> f64 {
        let mut total = match self.precision {
            GridPrecision::F64 => {
                self.eval_smooth_f64(lig_coords, lig_heavy_indices, compute_grad, grad)
            }
            GridPrecision::F32 => {
                self.eval_smooth_f32(lig_coords, lig_heavy_indices, compute_grad, grad)
            }
        };

        total += self.pauli_grid.eval_add(
            lig_coords,
            lig_heavy_indices,
            lig_heavy_vdw,
            compute_grad,
            grad,
        );
        if !self.binding_water_coords.is_empty()
            && !lig_heavy_indices.is_empty()
            && self.grid_lig_heavy_vdw.len() == lig_heavy_indices.len()
            && self.grid_lig_heavy_hbond_capable.len() == lig_heavy_indices.len()
        {
            for index in 0..self.binding_water_coords.len() {
                let water_coord = self.binding_water_coords[index];
                let water_vdw = self.binding_water_vdw[index];
                let (bridge, displacement) = if compute_grad {
                    eval_water_site_potential(
                        lig_coords,
                        lig_heavy_indices,
                        &self.grid_lig_heavy_vdw,
                        &self.grid_lig_heavy_hbond_capable,
                        water_coord,
                        water_vdw,
                        Some(grad),
                    )
                } else {
                    eval_water_site_potential(
                        lig_coords,
                        lig_heavy_indices,
                        &self.grid_lig_heavy_vdw,
                        &self.grid_lig_heavy_hbond_capable,
                        water_coord,
                        water_vdw,
                        None,
                    )
                };
                total += bridge + displacement;
            }
        }
        if !self.flex_coords.is_empty()
            && !lig_heavy_indices.is_empty()
            && self.grid_lig_heavy_radii.len() == lig_heavy_indices.len()
            && self.grid_lig_heavy_hyd.len() == lig_heavy_indices.len()
            && self.grid_lig_heavy_donor.len() == lig_heavy_indices.len()
            && self.grid_lig_heavy_acceptor.len() == lig_heavy_indices.len()
        {
            total += eval_flex_ligand_interactions(
                lig_coords,
                lig_heavy_indices,
                &self.grid_lig_heavy_radii,
                lig_heavy_vdw,
                &self.grid_lig_heavy_hyd,
                &self.grid_lig_heavy_donor,
                &self.grid_lig_heavy_acceptor,
                &self.flex_coords,
                &self.flex_radii,
                &self.flex_vdw,
                &self.flex_hyd,
                &self.flex_donor,
                &self.flex_acceptor,
                &self.flex_params,
                if compute_grad { Some(grad) } else { None },
                None,
            );
        }
        total
    }

    #[inline]
    fn eval_smooth_f64(
        &self,
        lig_coords: &[[f64; 3]],
        lig_heavy_indices: &[usize],
        compute_grad: bool,
        grad: &mut [[f64; 3]],
    ) -> f64 {
        let [nx, ny, nz] = self.dims;
        let stride_y = nx;
        let stride_z = ny * nx;
        let max_x = (nx - 1) as f64;
        let max_y = (ny - 1) as f64;
        let max_z = (nz - 1) as f64;
        let inv_h = self.inv_spacing;
        let ox = self.origin[0];
        let oy = self.origin[1];
        let oz = self.origin[2];

        let mut total = 0.0;
        for (hi, &li) in lig_heavy_indices.iter().enumerate() {
            let p = lig_coords[li];
            let lt = self.lig_type_of_heavy[hi];
            let GridChannelData::F64(vals) = self.channels[lt].as_ref() else {
                unreachable!("F64 grid must hold F64 channels");
            };

            let gx_raw = (p[0] - ox) * inv_h;
            let gy_raw = (p[1] - oy) * inv_h;
            let gz_raw = (p[2] - oz) * inv_h;

            if gx_raw >= 0.0
                && gx_raw < max_x
                && gy_raw >= 0.0
                && gy_raw < max_y
                && gz_raw >= 0.0
                && gz_raw < max_z
            {
                // Fast interior path (~99.9% of evaluations): zero boundary branches
                let ix = (gx_raw as usize).min(nx - 2);
                let iy = (gy_raw as usize).min(ny - 2);
                let iz = (gz_raw as usize).min(nz - 2);
                let fx = gx_raw - (ix as f64);
                let fy = gy_raw - (iy as f64);
                let fz = gz_raw - (iz as f64);
                let mx = 1.0 - fx;
                let my = 1.0 - fy;
                let mz = 1.0 - fz;

                let i000 = iz * stride_z + iy * stride_y + ix;
                let i010 = i000 + stride_y;
                let i001 = i000 + stride_z;
                let i011 = i001 + stride_y;

                let c000 = vals[i000];
                let c100 = vals[i000 + 1];
                let c010 = vals[i010];
                let c110 = vals[i010 + 1];
                let c001 = vals[i001];
                let c101 = vals[i001 + 1];
                let c011 = vals[i011];
                let c111 = vals[i011 + 1];

                let c00 = c000 * mx + c100 * fx;
                let c10 = c010 * mx + c110 * fx;
                let c01 = c001 * mx + c101 * fx;
                let c11 = c011 * mx + c111 * fx;

                let c0 = c00 * my + c10 * fy;
                let c1 = c01 * my + c11 * fy;

                total += c0 * mz + c1 * fz;

                if compute_grad {
                    let dv_dx = (((c100 - c000) * my + (c110 - c010) * fy) * mz
                        + ((c101 - c001) * my + (c111 - c011) * fy) * fz)
                        * inv_h;
                    let dv_dy = ((c10 - c00) * mz + (c11 - c01) * fz) * inv_h;
                    let dv_dz = (c1 - c0) * inv_h;
                    grad[li] = [dv_dx, dv_dy, dv_dz];
                }
                continue;
            }

            let mut out_e = 0.0;
            let mut out_g = [0.0; 3];
            let mut clamped_axis = [false; 3];
            let gx = if gx_raw < 0.0 {
                let d = p[0] - ox;
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[0] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[0] = true;
                0.0
            } else if gx_raw >= max_x {
                let d = p[0] - (ox + max_x * self.spacing);
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[0] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[0] = true;
                max_x - 1.0e-9
            } else {
                gx_raw
            };
            let gy = if gy_raw < 0.0 {
                let d = p[1] - oy;
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[1] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[1] = true;
                0.0
            } else if gy_raw >= max_y {
                let d = p[1] - (oy + max_y * self.spacing);
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[1] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[1] = true;
                max_y - 1.0e-9
            } else {
                gy_raw
            };
            let gz = if gz_raw < 0.0 {
                let d = p[2] - oz;
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[2] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[2] = true;
                0.0
            } else if gz_raw >= max_z {
                let d = p[2] - (oz + max_z * self.spacing);
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[2] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[2] = true;
                max_z - 1.0e-9
            } else {
                gz_raw
            };

            let ix = (gx.floor() as usize).min(nx - 2);
            let iy = (gy.floor() as usize).min(ny - 2);
            let iz = (gz.floor() as usize).min(nz - 2);
            let fx = gx - (ix as f64);
            let fy = gy - (iy as f64);
            let fz = gz - (iz as f64);
            let mx = 1.0 - fx;
            let my = 1.0 - fy;
            let mz = 1.0 - fz;

            let i000 = iz * stride_z + iy * stride_y + ix;
            let i010 = i000 + stride_y;
            let i001 = i000 + stride_z;
            let i011 = i001 + stride_y;

            let c000 = vals[i000];
            let c100 = vals[i000 + 1];
            let c010 = vals[i010];
            let c110 = vals[i010 + 1];
            let c001 = vals[i001];
            let c101 = vals[i001 + 1];
            let c011 = vals[i011];
            let c111 = vals[i011 + 1];

            let c00 = c000 * mx + c100 * fx;
            let c10 = c010 * mx + c110 * fx;
            let c01 = c001 * mx + c101 * fx;
            let c11 = c011 * mx + c111 * fx;

            let c0 = c00 * my + c10 * fy;
            let c1 = c01 * my + c11 * fy;

            total += (c0 * mz + c1 * fz) + out_e;

            if compute_grad {
                let dv_dx = if clamped_axis[0] {
                    out_g[0]
                } else {
                    (((c100 - c000) * my + (c110 - c010) * fy) * mz
                        + ((c101 - c001) * my + (c111 - c011) * fy) * fz)
                        * inv_h
                };
                let dv_dy = if clamped_axis[1] {
                    out_g[1]
                } else {
                    ((c10 - c00) * mz + (c11 - c01) * fz) * inv_h
                };
                let dv_dz = if clamped_axis[2] {
                    out_g[2]
                } else {
                    (c1 - c0) * inv_h
                };
                grad[li] = [dv_dx, dv_dy, dv_dz];
            }
        }
        total
    }

    #[inline]
    fn eval_smooth_f32(
        &self,
        lig_coords: &[[f64; 3]],
        lig_heavy_indices: &[usize],
        compute_grad: bool,
        grad: &mut [[f64; 3]],
    ) -> f64 {
        let [nx, ny, nz] = self.dims;
        let stride_y = nx;
        let stride_z = ny * nx;
        let max_x = (nx - 1) as f64;
        let max_y = (ny - 1) as f64;
        let max_z = (nz - 1) as f64;
        let inv_h = self.inv_spacing;
        let inv_h_f32 = inv_h as f32;
        let ox = self.origin[0];
        let oy = self.origin[1];
        let oz = self.origin[2];

        let mut total = 0.0f64;
        for (hi, &li) in lig_heavy_indices.iter().enumerate() {
            let p = lig_coords[li];
            let lt = self.lig_type_of_heavy[hi];
            let GridChannelData::F32(vals) = self.channels[lt].as_ref() else {
                unreachable!("F32 grid must hold F32 channels");
            };

            let gx_raw = (p[0] - ox) * inv_h;
            let gy_raw = (p[1] - oy) * inv_h;
            let gz_raw = (p[2] - oz) * inv_h;

            if gx_raw >= 0.0
                && gx_raw < max_x
                && gy_raw >= 0.0
                && gy_raw < max_y
                && gz_raw >= 0.0
                && gz_raw < max_z
            {
                let ix = (gx_raw as usize).min(nx - 2);
                let iy = (gy_raw as usize).min(ny - 2);
                let iz = (gz_raw as usize).min(nz - 2);
                let fx = (gx_raw - (ix as f64)) as f32;
                let fy = (gy_raw - (iy as f64)) as f32;
                let fz = (gz_raw - (iz as f64)) as f32;

                let i000 = iz * stride_z + iy * stride_y + ix;
                let i010 = i000 + stride_y;
                let i001 = i000 + stride_z;
                let i011 = i001 + stride_y;

                // 4-lane SIMD-friendly corner extraction: a = [c000, c010, c001, c011], b = [c100, c110, c101, c111]
                let a = [vals[i000], vals[i010], vals[i001], vals[i011]];
                let b = [vals[i000 + 1], vals[i010 + 1], vals[i001 + 1], vals[i011 + 1]];
                let d_x = [b[0] - a[0], b[1] - a[1], b[2] - a[2], b[3] - a[3]];
                let c_x = [
                    fma32(fx, d_x[0], a[0]),
                    fma32(fx, d_x[1], a[1]),
                    fma32(fx, d_x[2], a[2]),
                    fma32(fx, d_x[3], a[3]),
                ];

                let d_y0 = c_x[1] - c_x[0];
                let d_y1 = c_x[3] - c_x[2];
                let c0 = fma32(fy, d_y0, c_x[0]);
                let c1 = fma32(fy, d_y1, c_x[2]);
                let d_z = c1 - c0;
                let v = fma32(fz, d_z, c0);
                total += v as f64;

                if compute_grad {
                    let gx0 = fma32(fy, d_x[1] - d_x[0], d_x[0]);
                    let gx1 = fma32(fy, d_x[3] - d_x[2], d_x[2]);
                    let dv_dx = fma32(fz, gx1 - gx0, gx0) * inv_h_f32;
                    let dv_dy = fma32(fz, d_y1 - d_y0, d_y0) * inv_h_f32;
                    let dv_dz = d_z * inv_h_f32;
                    grad[li] = [dv_dx as f64, dv_dy as f64, dv_dz as f64];
                }
                continue;
            }

            let mut out_e = 0.0;
            let mut out_g = [0.0; 3];
            let mut clamped_axis = [false; 3];
            let gx = if gx_raw < 0.0 {
                let d = p[0] - ox;
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[0] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[0] = true;
                0.0
            } else if gx_raw >= max_x {
                let d = p[0] - (ox + max_x * self.spacing);
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[0] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[0] = true;
                max_x - 1.0e-9
            } else {
                gx_raw
            };
            let gy = if gy_raw < 0.0 {
                let d = p[1] - oy;
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[1] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[1] = true;
                0.0
            } else if gy_raw >= max_y {
                let d = p[1] - (oy + max_y * self.spacing);
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[1] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[1] = true;
                max_y - 1.0e-9
            } else {
                gy_raw
            };
            let gz = if gz_raw < 0.0 {
                let d = p[2] - oz;
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[2] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[2] = true;
                0.0
            } else if gz_raw >= max_z {
                let d = p[2] - (oz + max_z * self.spacing);
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[2] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[2] = true;
                max_z - 1.0e-9
            } else {
                gz_raw
            };

            let ix = (gx.floor() as usize).min(nx - 2);
            let iy = (gy.floor() as usize).min(ny - 2);
            let iz = (gz.floor() as usize).min(nz - 2);
            let fx = (gx - (ix as f64)) as f32;
            let fy = (gy - (iy as f64)) as f32;
            let fz = (gz - (iz as f64)) as f32;

            let i000 = iz * stride_z + iy * stride_y + ix;
            let i010 = i000 + stride_y;
            let i001 = i000 + stride_z;
            let i011 = i001 + stride_y;

            let a = [vals[i000], vals[i010], vals[i001], vals[i011]];
            let b = [vals[i000 + 1], vals[i010 + 1], vals[i001 + 1], vals[i011 + 1]];
            let d_x = [b[0] - a[0], b[1] - a[1], b[2] - a[2], b[3] - a[3]];
            let c_x = [
                fma32(fx, d_x[0], a[0]),
                fma32(fx, d_x[1], a[1]),
                fma32(fx, d_x[2], a[2]),
                fma32(fx, d_x[3], a[3]),
            ];
            let d_y0 = c_x[1] - c_x[0];
            let d_y1 = c_x[3] - c_x[2];
            let c0 = fma32(fy, d_y0, c_x[0]);
            let c1 = fma32(fy, d_y1, c_x[2]);
            let d_z = c1 - c0;
            let v = fma32(fz, d_z, c0);
            total += (v as f64) + out_e;

            if compute_grad {
                let gx0 = fma32(fy, d_x[1] - d_x[0], d_x[0]);
                let gx1 = fma32(fy, d_x[3] - d_x[2], d_x[2]);
                let dv_dx = if clamped_axis[0] {
                    out_g[0]
                } else {
                    (fma32(fz, gx1 - gx0, gx0) * inv_h_f32) as f64
                };
                let dv_dy = if clamped_axis[1] {
                    out_g[1]
                } else {
                    (fma32(fz, d_y1 - d_y0, d_y0) * inv_h_f32) as f64
                };
                let dv_dz = if clamped_axis[2] {
                    out_g[2]
                } else {
                    (d_z * inv_h_f32) as f64
                };
                grad[li] = [dv_dx, dv_dy, dv_dz];
            }
        }
        total
    }
}

#[pyclass(frozen)]
pub struct NativeAffinityGrid {
    pub(crate) inner: ReceptorAffinityGrid,
}

#[pymethods]
impl NativeAffinityGrid {
    #[new]
    #[pyo3(signature = (scorer_ctx, spacing=0.30, margin=3.0, grid_precision="f64"))]
    fn new(
        scorer_ctx: &NativeScorerV2Context,
        spacing: f64,
        margin: f64,
        grid_precision: &str,
    ) -> PyResult<Self> {
        let precision = GridPrecision::parse(grid_precision).map_err(PyValueError::new_err)?;
        let inner = ReceptorAffinityGrid::build(scorer_ctx, spacing, margin, precision, None)
            .map_err(PyValueError::new_err)?;
        Ok(Self { inner })
    }

    #[getter]
    fn dims(&self) -> [usize; 3] {
        self.inner.dims
    }

    #[getter]
    fn n_lig_types(&self) -> usize {
        self.inner.n_lig_types
    }

    #[getter]
    fn spacing(&self) -> f64 {
        self.inner.spacing
    }

    #[getter]
    fn grid_precision(&self) -> &'static str {
        self.inner.precision.as_str()
    }

    fn eval_total_and_grad<'py>(
        &self,
        py: Python<'py>,
        scorer_ctx: &NativeScorerV2Context,
        coords: PyReadonlyArray2<f64>,
    ) -> PyResult<(f64, &'py PyArray2<f64>)> {
        let arr = coords.as_array();
        if arr.ndim() != 2 || arr.shape()[0] != scorer_ctx.n_lig_total || arr.shape()[1] != 3 {
            return Err(PyValueError::new_err("coords shape mismatch"));
        }
        let mut pts = Vec::with_capacity(scorer_ctx.n_lig_total);
        for i in 0..scorer_ctx.n_lig_total {
            pts.push([arr[[i, 0]], arr[[i, 1]], arr[[i, 2]]]);
        }
        let mut grad = vec![[0.0; 3]; scorer_ctx.n_lig_total];
        let e_inter = self.inner.eval_inter_and_grad(
            &pts,
            &scorer_ctx.lig_heavy_indices,
            &scorer_ctx.lig_heavy_vdw,
            true,
            &mut grad,
        );
        let (e_int, e_box) =
            scorer_ctx.eval_internal_and_box_add(&pts, false, true, false, &mut grad);
        let mut flat = Vec::with_capacity(scorer_ctx.n_lig_total * 3);
        for g in grad {
            flat.push(g[0]);
            flat.push(g[1]);
            flat.push(g[2]);
        }
        let arr2 = numpy::PyArray1::from_vec(py, flat).reshape([scorer_ctx.n_lig_total, 3])?;
        Ok((e_inter + e_int + e_box, arr2))
    }
}

/// Session-level receptor 3D affinity grid cache shared across multi-ligand docking batches
/// on the same receptor, pocket box, spacing, margin, and scorer configuration.
///
/// Prebuilds the standard Vina/ScorerV2 ligand atom-type palette once and lazily populates
/// any exotic ligand atom types on first encounter, enabling zero `grid_build` rebuilds
/// across multi-ligand virtual screening runs.
#[pyclass(frozen)]
pub struct NativeReceptorGridCache {
    receptor_grid_fingerprint: [u8; 32],
    origin: [f64; 3],
    spacing: f64,
    margin: f64,
    dims: [usize; 3],
    precision: GridPrecision,
    params: ScorerGridParams,
    active_rec: Vec<RecAtomCompact>,
    rec_types: Vec<RecAtomTypeKey>,
    pauli_grid: Arc<FlatPauliCellGrid>,
    channels: RwLock<HashMap<LigAtomTypeKey, Arc<GridChannelData>>>,
    initial_build_ms: f64,
    hit_count: AtomicUsize,
    miss_count: AtomicUsize,
}

impl NativeReceptorGridCache {
    pub(crate) fn precision(&self) -> GridPrecision {
        self.precision
    }

    pub(crate) fn grid_spacing(&self) -> f64 {
        self.spacing
    }

    pub(crate) fn grid_margin(&self) -> f64 {
        self.margin
    }

    /// Resolve a lock-free `ReceptorAffinityGrid` view for `ctx`, validating receptor/box/scorer
    /// identity fail-closed and lazily building only any uncached exotic ligand atom types.
    /// Returns `(grid, cache_hit)`.
    pub(crate) fn resolve_for_ligand(
        &self,
        ctx: &NativeScorerV2Context,
        pool: &ThreadPool,
    ) -> Result<(ReceptorAffinityGrid, bool), String> {
        if ctx.receptor_grid_fingerprint != self.receptor_grid_fingerprint {
            return Err(
                "receptor_grid_cache mismatch: receptor coordinates, pocket box, or scorer_v2 config differs from cached receptor".to_owned(),
            );
        }
        let (lig_types, lig_type_of_heavy) = deduplicate_ligand_types(ctx);

        // Fast read-lock path: all ligand types already cached
        {
            let guard = self
                .channels
                .read()
                .map_err(|_| "receptor_grid_cache read lock poisoned".to_owned())?;
            if lig_types.iter().all(|k| guard.contains_key(k)) {
                let channels: Vec<Arc<GridChannelData>> = lig_types
                    .iter()
                    .map(|k| Arc::clone(&guard[k]))
                    .collect();
                self.hit_count.fetch_add(1, Ordering::Relaxed);
                let (binding_water_coords, binding_water_vdw) =
                    extract_grid_water_metadata(ctx);
                let (grid_lig_heavy_vdw, grid_lig_heavy_hbond_capable) =
                    extract_grid_ligand_metadata(ctx);
                let (
                    flex_coords,
                    flex_radii,
                    flex_vdw,
                    flex_hyd,
                    flex_donor,
                    flex_acceptor,
                ) = extract_grid_flex_metadata(ctx);
                let flex_params = FlexParams::from_ctx(ctx);
                return Ok((
                    ReceptorAffinityGrid {
                        origin: self.origin,
                        spacing: self.spacing,
                        inv_spacing: 1.0 / self.spacing,
                        dims: self.dims,
                        precision: self.precision,
                        n_lig_types: lig_types.len(),
                        lig_type_of_heavy,
                        channels,
                        pauli_grid: Arc::clone(&self.pauli_grid),
                        binding_water_coords,
                        binding_water_vdw,
                        grid_lig_heavy_vdw,
                        grid_lig_heavy_hbond_capable,
                        grid_lig_heavy_radii: ctx.lig_heavy_radii.clone(),
                        grid_lig_heavy_hyd: ctx.lig_heavy_hyd.clone(),
                        grid_lig_heavy_donor: ctx.lig_heavy_donor.clone(),
                        grid_lig_heavy_acceptor: ctx.lig_heavy_acceptor.clone(),
                        flex_coords,
                        flex_radii,
                        flex_vdw,
                        flex_hyd,
                        flex_donor,
                        flex_acceptor,
                        flex_params,
                    },
                    true,
                ));
            }
        }

        // Lazy fallback for any exotic ligand atom types not yet in cache
        let missing: Vec<LigAtomTypeKey> = {
            let guard = self
                .channels
                .read()
                .map_err(|_| "receptor_grid_cache read lock poisoned".to_owned())?;
            lig_types
                .iter()
                .copied()
                .filter(|k| !guard.contains_key(k))
                .collect()
        };
        if !missing.is_empty() {
            let built = build_channels(
                &self.active_rec,
                &self.rec_types,
                &missing,
                self.params,
                self.origin,
                self.spacing,
                self.dims,
                self.precision,
                Some(pool),
            );
            let mut guard = self
                .channels
                .write()
                .map_err(|_| "receptor_grid_cache write lock poisoned".to_owned())?;
            for (key, ch) in missing.into_iter().zip(built) {
                guard.entry(key).or_insert(ch);
            }
        }

        let guard = self
            .channels
            .read()
            .map_err(|_| "receptor_grid_cache read lock poisoned".to_owned())?;
        let channels: Vec<Arc<GridChannelData>> = lig_types
            .iter()
            .map(|k| Arc::clone(&guard[k]))
            .collect();
        self.miss_count.fetch_add(1, Ordering::Relaxed);

        let (binding_water_coords, binding_water_vdw) =
            extract_grid_water_metadata(ctx);
        let (grid_lig_heavy_vdw, grid_lig_heavy_hbond_capable) =
            extract_grid_ligand_metadata(ctx);
        let (
            flex_coords,
            flex_radii,
            flex_vdw,
            flex_hyd,
            flex_donor,
            flex_acceptor,
        ) = extract_grid_flex_metadata(ctx);
        let flex_params = FlexParams::from_ctx(ctx);
        Ok((
            ReceptorAffinityGrid {
                origin: self.origin,
                spacing: self.spacing,
                inv_spacing: 1.0 / self.spacing,
                dims: self.dims,
                precision: self.precision,
                n_lig_types: lig_types.len(),
                lig_type_of_heavy,
                channels,
                pauli_grid: Arc::clone(&self.pauli_grid),
                binding_water_coords,
                binding_water_vdw,
                grid_lig_heavy_vdw,
                grid_lig_heavy_hbond_capable,
                grid_lig_heavy_radii: ctx.lig_heavy_radii.clone(),
                grid_lig_heavy_hyd: ctx.lig_heavy_hyd.clone(),
                grid_lig_heavy_donor: ctx.lig_heavy_donor.clone(),
                grid_lig_heavy_acceptor: ctx.lig_heavy_acceptor.clone(),
                flex_coords,
                flex_radii,
                flex_vdw,
                flex_hyd,
                flex_donor,
                flex_acceptor,
                flex_params,
            },
            false,
        ))
    }
}

#[pymethods]
impl NativeReceptorGridCache {
    #[new]
    #[pyo3(signature = (scorer_ctx, spacing=0.30, margin=3.0, grid_precision="f64", thread_count=4, prebuild_palette=true))]
    fn new(
        py: Python<'_>,
        scorer_ctx: &NativeScorerV2Context,
        spacing: f64,
        margin: f64,
        grid_precision: &str,
        thread_count: usize,
        prebuild_palette: bool,
    ) -> PyResult<Self> {
        validate_grid_args(scorer_ctx, spacing, margin).map_err(PyValueError::new_err)?;
        let precision = GridPrecision::parse(grid_precision).map_err(PyValueError::new_err)?;
        let pool = get_or_create_thread_pool(thread_count).map_err(PyValueError::new_err)?;

        let (
            origin,
            dims,
            params,
            active_rec,
            rec_types,
            pauli_grid,
            channel_map,
            initial_build_ms,
        ) = py.allow_threads(|| {
            let t0 = Instant::now();
            let (origin, dims, hi_bound) = compute_grid_geometry(scorer_ctx, spacing, margin);
            let (active_rec, rec_types) = extract_active_receptor(scorer_ctx, origin, hi_bound);
            let params = ScorerGridParams::from_ctx(scorer_ctx);

            let mut init_types: Vec<LigAtomTypeKey> = if prebuild_palette {
                standard_ligand_palette()
            } else {
                Vec::new()
            };
            let (ctx_types, _) = deduplicate_ligand_types(scorer_ctx);
            for k in ctx_types {
                if !init_types.contains(&k) {
                    init_types.push(k);
                }
            }

            let built = build_channels(
                &active_rec,
                &rec_types,
                &init_types,
                params,
                origin,
                spacing,
                dims,
                precision,
                Some(&pool),
            );
            let mut map = HashMap::with_capacity(init_types.len());
            for (k, ch) in init_types.into_iter().zip(built) {
                map.insert(k, ch);
            }
            let pauli_grid = Arc::new(FlatPauliCellGrid::build(scorer_ctx, origin, hi_bound));
            let initial_build_ms = t0.elapsed().as_secs_f64() * 1000.0;
            (
                origin,
                dims,
                params,
                active_rec,
                rec_types,
                pauli_grid,
                map,
                initial_build_ms,
            )
        });

        Ok(Self {
            receptor_grid_fingerprint: scorer_ctx.receptor_grid_fingerprint,
            origin,
            spacing,
            margin,
            dims,
            precision,
            params,
            active_rec,
            rec_types,
            pauli_grid,
            channels: RwLock::new(channel_map),
            initial_build_ms,
            hit_count: AtomicUsize::new(0),
            miss_count: AtomicUsize::new(0),
        })
    }

    #[getter]
    fn dims(&self) -> [usize; 3] {
        self.dims
    }

    #[getter]
    fn spacing(&self) -> f64 {
        self.spacing
    }

    #[getter]
    fn margin(&self) -> f64 {
        self.margin
    }

    #[getter]
    fn grid_precision(&self) -> &'static str {
        self.precision.as_str()
    }

    #[getter]
    fn cached_type_count(&self) -> PyResult<usize> {
        let guard = self
            .channels
            .read()
            .map_err(|_| PyValueError::new_err("receptor_grid_cache read lock poisoned"))?;
        Ok(guard.len())
    }

    #[getter]
    fn hit_count(&self) -> usize {
        self.hit_count.load(Ordering::Relaxed)
    }

    #[getter]
    fn miss_count(&self) -> usize {
        self.miss_count.load(Ordering::Relaxed)
    }

    #[getter]
    fn initial_build_ms(&self) -> f64 {
        self.initial_build_ms
    }
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_class::<NativeAffinityGrid>()?;
    module.add_class::<NativeReceptorGridCache>()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn grid_precision_parser_accepts_f64_and_f32_and_rejects_unknown() {
        assert_eq!(GridPrecision::parse("f64").unwrap(), GridPrecision::F64);
        assert_eq!(GridPrecision::parse("F32").unwrap(), GridPrecision::F32);
        assert_eq!(GridPrecision::parse("float32").unwrap(), GridPrecision::F32);
        assert!(GridPrecision::parse("f16").is_err());
    }

    #[test]
    fn standard_ligand_palette_is_deduplicated_and_nonempty() {
        let palette = standard_ligand_palette();
        assert!(palette.len() >= 18);
        let uniq: std::collections::HashSet<_> = palette.iter().copied().collect();
        assert_eq!(uniq.len(), palette.len());
    }
}
