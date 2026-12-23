use crate::scorer_v2::{pair_base_terms, switch_and_deriv, NativeScorerV2Context};
use numpy::{PyArray2, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;
use rayon::ThreadPool;
use std::collections::HashMap;

const CAP_START_KCAL: f64 = 400.0;
const CAP_SPAN_KCAL: f64 = 100.0; // Smoothly caps extreme overlap at 500.0 kcal/mol
const OUT_OF_GRID_WALL_K: f64 = 50.0;
const RADIAL_TABLE_DR: f64 = 0.005;
const PAULI_CELL_SIZE: f64 = 3.2;
const R_SAFE_EPS: f64 = 1.0e-12;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
struct LigAtomTypeKey {
    radius_bits: u64,
    is_hyd: bool,
    is_donor: bool,
    is_acceptor: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
struct RecAtomTypeKey {
    radius_bits: u64,
    is_hyd: bool,
    is_donor: bool,
    is_acceptor: bool,
    is_metal: bool,
}

#[derive(Clone, Copy, Debug)]
struct RecAtomCompact {
    pos: [f64; 3],
    rtype: usize,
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
struct FlatPauliCellGrid {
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
            if ctx.rec_heavy_metal[rj] {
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

/// 3D precomputed receptor affinity grid for `scorer_v2` (V2-Base-ND) paired with
/// an exact O(1) flat-cell C^1 Pauli Core evaluator (eliminating trilinear cliff error).
pub struct ReceptorAffinityGrid {
    pub origin: [f64; 3],
    pub spacing: f64,
    pub inv_spacing: f64,
    pub dims: [usize; 3], // [nx, ny, nz]
    pub n_lig_types: usize,
    pub lig_type_of_heavy: Vec<usize>,
    pub values: Vec<f64>,
    pauli_grid: FlatPauliCellGrid,
}

impl ReceptorAffinityGrid {
    pub fn build(
        ctx: &NativeScorerV2Context,
        spacing: f64,
        margin: f64,
        pool: Option<&ThreadPool>,
    ) -> Result<Self, String> {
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

        // 1. Deduplicate ligand heavy-atom smooth-grid types
        let n_lh = ctx.lig_heavy_indices.len();
        let mut lig_type_map: HashMap<LigAtomTypeKey, usize> = HashMap::new();
        let mut lig_types: Vec<LigAtomTypeKey> = Vec::new();
        let mut lig_type_of_heavy = Vec::with_capacity(n_lh);
        for hi in 0..n_lh {
            let key = LigAtomTypeKey {
                radius_bits: ctx.lig_heavy_radii[hi].to_bits(),
                is_hyd: ctx.lig_heavy_hyd[hi],
                is_donor: ctx.lig_heavy_donor[hi],
                is_acceptor: ctx.lig_heavy_acceptor[hi],
            };
            let tid = *lig_type_map.entry(key).or_insert_with(|| {
                let id = lig_types.len();
                lig_types.push(key);
                id
            });
            lig_type_of_heavy.push(tid);
        }
        let n_lig_types = lig_types.len();

        // 2. Grid geometry covering [box_center - box_half - margin, box_center + box_half + margin]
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
        let [nx, ny, nz] = dims;

        // 3. Filter receptor heavy atoms within r_cut of the grid bounding box & deduplicate receptor types
        let r_cut = ctx.r_cut;
        let r_cut_sq = r_cut * r_cut;
        let mut rec_type_map: HashMap<RecAtomTypeKey, usize> = HashMap::new();
        let mut rec_types: Vec<RecAtomTypeKey> = Vec::new();
        let mut active_rec: Vec<RecAtomCompact> = Vec::new();
        for rj in 0..ctx.rec_heavy_coords.len() {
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
                is_hyd: ctx.rec_heavy_hyd[rj],
                is_donor: ctx.rec_heavy_donor[rj],
                is_acceptor: ctx.rec_heavy_acceptor[rj],
                is_metal: ctx.rec_heavy_metal[rj],
            };
            let rt = *rec_type_map.entry(rkey).or_insert_with(|| {
                let id = rec_types.len();
                rec_types.push(rkey);
                id
            });
            active_rec.push(RecAtomCompact { pos: p, rtype: rt });
        }
        let n_rec_types = rec_types.len();

        // 4. Precompute exact 1D radial lookup table of the smooth V2 base terms (gauss1..hbond)
        let n_bins = (r_cut / RADIAL_TABLE_DR).ceil() as usize + 2;
        let inv_dr = 1.0 / RADIAL_TABLE_DR;
        let mut radial_table = vec![0.0f64; n_rec_types * n_bins * n_lig_types];
        for (rt, rk) in rec_types.iter().enumerate() {
            let r_rec = f64::from_bits(rk.radius_bits);
            for bin in 0..n_bins {
                let r = (bin as f64) * RADIAL_TABLE_DR;
                if r >= r_cut {
                    continue;
                }
                let (s, _) = switch_and_deriv(r, ctx.r_on, r_cut);
                let base_idx = (rt * n_bins + bin) * n_lig_types;
                for (lt, lk) in lig_types.iter().enumerate() {
                    let r_lig = f64::from_bits(lk.radius_bits);
                    let d = r - (r_lig + r_rec);
                    let is_hyd = lk.is_hyd && rk.is_hyd;
                    let is_metal_hb = lk.is_acceptor && rk.is_metal;
                    let is_l_don_r_acc = lk.is_donor && rk.is_acceptor;
                    let is_r_don_l_acc = lk.is_acceptor && rk.is_donor && !rk.is_metal;
                    let is_hb = is_metal_hb || is_l_don_r_acc || is_r_don_l_acc;
                    let (f_tot, _, _, _, _, _, _) = pair_base_terms(
                        d,
                        is_hyd,
                        is_hb,
                        ctx.w_g1,
                        ctx.w_g2,
                        ctx.w_rep,
                        ctx.w_hyd,
                        ctx.w_hb,
                        false,
                        ctx.soft_rep_scale,
                    );
                    radial_table[base_idx + lt] = s * f_tot;
                }
            }
        }

        // 5. Build 3D smooth affinity grid in parallel over z-slices
        let slice_len = ny * nx * n_lig_types;
        let mut values = vec![0.0f64; nz * slice_len];
        let inv_h = 1.0 / spacing;
        let max_bin = n_bins - 2;

        let mut fill_fn = || {
            values
                .par_chunks_mut(slice_len)
                .enumerate()
                .for_each(|(iz, z_slice)| {
                    let zg = origin[2] + (iz as f64) * spacing;
                    for atom in &active_rec {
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
                        let rt_offset = atom.rtype * n_bins * n_lig_types;

                        for iy in iy_min..=iy_max {
                            let yg = origin[1] + (iy as f64) * spacing;
                            let dy = yg - atom.pos[1];
                            let dzy2 = dz2 + dy * dy;
                            if dzy2 >= r_cut_sq {
                                continue;
                            }
                            let rem_x = (r_cut_sq - dzy2).sqrt();
                            let ix_min =
                                (((atom.pos[0] - rem_x - origin[0]) * inv_h).ceil() as isize)
                                    .clamp(0, (nx as isize) - 1)
                                    as usize;
                            let ix_max =
                                (((atom.pos[0] + rem_x - origin[0]) * inv_h).floor() as isize)
                                    .clamp(-1, (nx as isize) - 1);
                            if ix_max < ix_min as isize {
                                continue;
                            }
                            let ix_max = ix_max as usize;
                            let row_base = iy * nx * n_lig_types;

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
                                let one_m = 1.0 - frac;

                                let t0 = rt_offset + bin * n_lig_types;
                                let t1 = t0 + n_lig_types;
                                let cell_base = row_base + ix * n_lig_types;
                                for lt in 0..n_lig_types {
                                    let v = one_m * radial_table[t0 + lt]
                                        + frac * radial_table[t1 + lt];
                                    z_slice[cell_base + lt] += v;
                                }
                            }
                        }
                    }

                    // Smooth saturation cap at 500 kcal/mol (identity for all E <= 400 kcal/mol)
                    for v in z_slice.iter_mut() {
                        if *v > CAP_START_KCAL {
                            let excess = (*v - CAP_START_KCAL) / CAP_SPAN_KCAL;
                            *v = CAP_START_KCAL + CAP_SPAN_KCAL * excess.tanh();
                        }
                    }
                });
        };

        if let Some(p) = pool {
            p.install(fill_fn);
        } else {
            fill_fn();
        }

        let pauli_grid = FlatPauliCellGrid::build(ctx, origin, hi_bound);

        Ok(Self {
            origin,
            spacing,
            inv_spacing: inv_h,
            dims,
            n_lig_types,
            lig_type_of_heavy,
            values,
            pauli_grid,
        })
    }

    /// Evaluate smooth trilinear grid + EXACT flat-cell C^1 Pauli Core intermolecular energy & grad.
    /// Zeroes heavy-atom entries in `grad` and writes exact intermolecular gradients into `grad[li]`.
    #[inline]
    pub fn eval_inter_and_grad(
        &self,
        lig_coords: &[[f64; 3]],
        lig_heavy_indices: &[usize],
        lig_heavy_vdw: &[f64],
        compute_grad: bool,
        grad: &mut [[f64; 3]],
    ) -> f64 {
        let [nx, ny, nz] = self.dims;
        let n_lt = self.n_lig_types;
        let stride_x = n_lt;
        let stride_y = nx * n_lt;
        let stride_z = ny * nx * n_lt;
        let max_x = (nx - 1) as f64;
        let max_y = (ny - 1) as f64;
        let max_z = (nz - 1) as f64;
        let inv_h = self.inv_spacing;
        let vals = &self.values;

        let mut total = 0.0;
        for (hi, &li) in lig_heavy_indices.iter().enumerate() {
            let p = lig_coords[li];
            let lt = self.lig_type_of_heavy[hi];

            let gx_raw = (p[0] - self.origin[0]) * inv_h;
            let gy_raw = (p[1] - self.origin[1]) * inv_h;
            let gz_raw = (p[2] - self.origin[2]) * inv_h;

            let mut out_e = 0.0;
            let mut out_g = [0.0; 3];
            let mut clamped_axis = [false; 3];
            let gx = if gx_raw < 0.0 {
                let d = p[0] - self.origin[0];
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[0] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[0] = true;
                0.0
            } else if gx_raw >= max_x {
                let d = p[0] - (self.origin[0] + max_x * self.spacing);
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[0] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[0] = true;
                max_x - 1.0e-9
            } else {
                gx_raw
            };
            let gy = if gy_raw < 0.0 {
                let d = p[1] - self.origin[1];
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[1] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[1] = true;
                0.0
            } else if gy_raw >= max_y {
                let d = p[1] - (self.origin[1] + max_y * self.spacing);
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[1] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[1] = true;
                max_y - 1.0e-9
            } else {
                gy_raw
            };
            let gz = if gz_raw < 0.0 {
                let d = p[2] - self.origin[2];
                out_e += OUT_OF_GRID_WALL_K * d * d;
                out_g[2] = 2.0 * OUT_OF_GRID_WALL_K * d;
                clamped_axis[2] = true;
                0.0
            } else if gz_raw >= max_z {
                let d = p[2] - (self.origin[2] + max_z * self.spacing);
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

            let i000 = iz * stride_z + iy * stride_y + ix * stride_x + lt;
            let i100 = i000 + stride_x;
            let i010 = i000 + stride_y;
            let i110 = i010 + stride_x;
            let i001 = i000 + stride_z;
            let i101 = i001 + stride_x;
            let i011 = i001 + stride_y;
            let i111 = i011 + stride_x;

            let c000 = vals[i000];
            let c100 = vals[i100];
            let c010 = vals[i010];
            let c110 = vals[i110];
            let c001 = vals[i001];
            let c101 = vals[i101];
            let c011 = vals[i011];
            let c111 = vals[i111];

            let c00 = c000 * mx + c100 * fx;
            let c10 = c010 * mx + c110 * fx;
            let c01 = c001 * mx + c101 * fx;
            let c11 = c011 * mx + c111 * fx;

            let c0 = c00 * my + c10 * fy;
            let c1 = c01 * my + c11 * fy;

            let v = c0 * mz + c1 * fz;
            total += v + out_e;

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

        total += self.pauli_grid.eval_add(
            lig_coords,
            lig_heavy_indices,
            lig_heavy_vdw,
            compute_grad,
            grad,
        );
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
    #[pyo3(signature = (scorer_ctx, spacing=0.30, margin=3.0))]
    fn new(scorer_ctx: &NativeScorerV2Context, spacing: f64, margin: f64) -> PyResult<Self> {
        let inner = ReceptorAffinityGrid::build(scorer_ctx, spacing, margin, None)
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

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_class::<NativeAffinityGrid>()?;
    Ok(())
}
