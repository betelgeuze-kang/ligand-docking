use numpy::{PyArray1, PyArray2, PyReadonlyArray2, PyReadonlyArray3};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use rayon::prelude::*;
use sha2::{Digest, Sha256};

#[path = "flex_sidechains.rs"]
pub(crate) mod flex_sidechains;

const COULOMB_CONST_DIV_4: f64 = 332.0637 / 4.0;
const R_SAFE_EPS: f64 = 1.0e-12;
const REC_FLAG_HYD: u8 = 1 << 0;
const REC_FLAG_DONOR: u8 = 1 << 1;
const REC_FLAG_ACCEPTOR: u8 = 1 << 2;
const REC_FLAG_METAL: u8 = 1 << 3;
const REC_FLAG_BINDING_WATER: u8 = 1 << 4;
const MAX_CSR_GRID_CELLS: usize = 4_000_000;

// Wave 10B / Step 12 Phase 5 metal_coordination v3 (opt-in, uncalibrated
// geometric diagnostic): smooth C1 coordination window optimum 1.95-2.45 A,
// decay to 0 at 2.80 A, steep repulsive inner wall below 1.75 A, directional
// acute-angle penalty, per-metal attractive cap -2.5 kcal/mol and total
// complex floor -3.0 kcal/mol (depth 1.5 kcal/mol reduces double-tanh
// saturation on multi-metal sites while preserving single-donor bounds).
const METAL_V2_DEPTH: f64 = 1.5;
const METAL_V2_OPT_LO: f64 = 1.95;
const METAL_V2_OPT_HI: f64 = 2.45;
const METAL_V2_CUTOFF: f64 = 2.80;
const METAL_V2_INNER: f64 = 1.75;
const METAL_V2_WALL_FLOOR: f64 = 1.20;
const METAL_V2_WALL_DEPTH: f64 = 12.0;
const METAL_V2_CAP_PER_METAL: f64 = 2.5;
const METAL_V2_CAP_TOTAL: f64 = 3.0;
const METAL_V2_DIR_COS_START: f64 = 0.0;
const METAL_V2_DIR_COS_END: f64 = 0.8;
const METAL_V2_RUNTIME_NEIGHBOR_CUTOFF: f64 = 2.05;

// Uncalibrated opt-in binding-water v2 two-scale constants (bridge <=0.5
// kcal/mol per water; finite displacement <=3.0 kcal/mol per water).
const WATER_BRIDGE_R0: f64 = 2.85;
const WATER_BRIDGE_SIGMA: f64 = 0.45;
const WATER_BRIDGE_CONTACT_DEPTH: f64 = 1.0;
const WATER_BRIDGE_CAP: f64 = 0.5;
const WATER_BRIDGE_CUTOFF_ON: f64 = 3.0;
const WATER_BRIDGE_CUTOFF_OFF: f64 = 3.2;
const WATER_DISPLACE_CAP: f64 = 3.0;
const WATER_DISPLACE_HI_FRACTION: f64 = 0.85;
const WATER_DISPLACE_FLOOR_FRACTION: f64 = 0.45;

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
pub(crate) fn metal_v2_window_and_wall(r: f64) -> (f64, f64, f64, f64) {
    // Returns (window, d_window/dr, inner_wall_repulsion, d_wall/dr).
    // C1 continuous at r=1.75 (window 0/wall 0), 1.95 (window 1), 2.45, 2.80, 1.20.
    let (up, dup) = if r <= METAL_V2_INNER {
        (0.0, 0.0)
    } else if r >= METAL_V2_OPT_LO {
        (1.0, 0.0)
    } else {
        smoothstep_up(r, METAL_V2_INNER, METAL_V2_OPT_LO)
    };
    let (down, ddown) = if r <= METAL_V2_OPT_HI {
        (1.0, 0.0)
    } else if r >= METAL_V2_CUTOFF {
        (0.0, 0.0)
    } else {
        smoothstep_down(r, METAL_V2_OPT_HI, METAL_V2_CUTOFF)
    };
    let window = up * down;
    let dwindow = dup * down + up * ddown;
    let (wall, dwall_dr) = if r >= METAL_V2_INNER {
        (0.0, 0.0)
    } else {
        let x = METAL_V2_INNER - r;
        let span = METAL_V2_INNER - METAL_V2_WALL_FLOOR;
        let (val, dval) = if x >= span {
            (1.0, 0.0)
        } else if x <= 0.0 {
            (0.0, 0.0)
        } else {
            smoothstep_up(x, 0.0, span)
        };
        (
            METAL_V2_WALL_DEPTH * val,
            -METAL_V2_WALL_DEPTH * dval,
        )
    };
    (window, dwindow, wall, dwall_dr)
}

#[inline]
pub(crate) fn metal_coordination_pair_energy_and_deriv(r: f64) -> (f64, f64) {
    // Radial single-contact v2 potential used by the approximate affinity grid
    // (caps/directional geometry are enforced exactly in the direct scorer).
    if r >= METAL_V2_CUTOFF {
        return (0.0, 0.0);
    }
    let (window, dwindow, wall, dwall) = metal_v2_window_and_wall(r);
    let energy = -METAL_V2_DEPTH * window + wall;
    let deriv = -METAL_V2_DEPTH * dwindow + dwall;
    (energy, deriv)
}
#[inline]
pub(crate) fn water_bridge_contact_weight_and_deriv(r: f64) -> (f64, f64) {
    if r >= WATER_BRIDGE_CUTOFF_OFF {
        return (0.0, 0.0);
    }
    let z = (r - WATER_BRIDGE_R0) / WATER_BRIDGE_SIGMA;
    let gaussian = (-0.5 * z * z).exp();
    let d_gaussian = -gaussian * z / WATER_BRIDGE_SIGMA;
    let (cutoff, d_cutoff) =
        smoothstep_down(r, WATER_BRIDGE_CUTOFF_ON, WATER_BRIDGE_CUTOFF_OFF);
    (
        gaussian * cutoff,
        d_gaussian * cutoff + gaussian * d_cutoff,
    )
}

#[inline]
pub(crate) fn water_bridge_saturation_energy_and_deriv(
    total_strength: f64,
) -> (f64, f64) {
    if WATER_BRIDGE_CAP <= 0.0 {
        return (0.0, 0.0);
    }
    let x = total_strength / WATER_BRIDGE_CAP;
    let t = x.tanh();
    let sech_sq = 1.0 - t * t;
    (-WATER_BRIDGE_CAP * t, -sech_sq)
}

#[inline]
pub(crate) fn water_displacement_contact_weight_and_deriv(
    r: f64,
    vdw_sum: f64,
) -> (f64, f64) {
    let r_hi = WATER_DISPLACE_HI_FRACTION * vdw_sum;
    if r >= r_hi {
        return (0.0, 0.0);
    }
    let r_floor = WATER_DISPLACE_FLOOR_FRACTION * vdw_sum;
    let span = r_hi - r_floor;
    if span <= 1.0e-12 {
        return (0.0, 0.0);
    }
    let mut t = (r_hi - r) / span;
    if t > 1.0 {
        t = 1.0;
    } else if t < 0.0 {
        t = 0.0;
    }
    let val = t * t * (3.0 - 2.0 * t);
    let dval = 6.0 * t * (1.0 - t);
    let deriv = if t > 0.0 && t < 1.0 {
        dval * (-1.0 / span)
    } else {
        0.0
    };
    (val, deriv)
}

#[inline]
pub(crate) fn water_displacement_saturation_energy_and_deriv(
    total_overlap: f64,
) -> (f64, f64) {
    if WATER_DISPLACE_CAP <= 0.0 {
        return (0.0, 0.0);
    }
    let t = total_overlap.tanh();
    let sech_sq = 1.0 - t * t;
    (WATER_DISPLACE_CAP * t, WATER_DISPLACE_CAP * sech_sq)
}

/// Evaluate one retained structural water's bounded bridge + displacement
/// terms against all ligand heavy atoms.  Returns ``(bridge, displacement)``
/// and optionally adds the analytic ligand gradient into ``lig_grad``.
#[allow(clippy::too_many_arguments)]
pub(crate) fn eval_water_site_potential(
    lig_coords: &[[f64; 3]],
    lig_heavy_indices: &[usize],
    lig_heavy_vdw: &[f64],
    lig_heavy_hbond_capable: &[bool],
    water_coord: [f64; 3],
    water_vdw: f64,
    mut lig_grad: Option<&mut [[f64; 3]]>,
) -> (f64, f64) {
    let n_lh = lig_heavy_indices.len();
    if n_lh == 0 {
        return (0.0, 0.0);
    }
    let mut distances = vec![0.0f64; n_lh];
    let mut unit_x = vec![0.0f64; n_lh];
    let mut unit_y = vec![0.0f64; n_lh];
    let mut unit_z = vec![0.0f64; n_lh];
    for local in 0..n_lh {
        let li = lig_heavy_indices[local];
        let dx = lig_coords[li][0] - water_coord[0];
        let dy = lig_coords[li][1] - water_coord[1];
        let dz = lig_coords[li][2] - water_coord[2];
        let r = (dx * dx + dy * dy + dz * dz).sqrt();
        distances[local] = r;
        if r > R_SAFE_EPS {
            let inv = 1.0 / r;
            unit_x[local] = dx * inv;
            unit_y[local] = dy * inv;
            unit_z[local] = dz * inv;
        }
    }
    let mut bridge_weights = vec![0.0f64; n_lh];
    let mut bridge_derivs = vec![0.0f64; n_lh];
    let mut bridge_strength = 0.0f64;
    for local in 0..n_lh {
        if !lig_heavy_hbond_capable[local] {
            continue;
        }
        let (weight, d_weight) =
            water_bridge_contact_weight_and_deriv(distances[local]);
        bridge_weights[local] = weight;
        bridge_derivs[local] = d_weight;
        bridge_strength += WATER_BRIDGE_CONTACT_DEPTH * weight;
    }
    let (bridge_energy, d_bridge_d_strength) =
        water_bridge_saturation_energy_and_deriv(bridge_strength);
    if d_bridge_d_strength != 0.0 {
        if let Some(g) = lig_grad.as_deref_mut() {
            for local in 0..n_lh {
                let d_weight = bridge_derivs[local];
                if d_weight == 0.0 {
                    continue;
                }
                let factor = d_bridge_d_strength
                    * WATER_BRIDGE_CONTACT_DEPTH
                    * d_weight;
                let li = lig_heavy_indices[local];
                g[li][0] += factor * unit_x[local];
                g[li][1] += factor * unit_y[local];
                g[li][2] += factor * unit_z[local];
            }
        }
    }
    let mut overlap_weights = vec![0.0f64; n_lh];
    let mut overlap_derivs = vec![0.0f64; n_lh];
    let mut overlap_total = 0.0f64;
    for local in 0..n_lh {
        let vdw_sum = lig_heavy_vdw[local] + water_vdw;
        let (weight, d_weight) =
            water_displacement_contact_weight_and_deriv(distances[local], vdw_sum);
        overlap_weights[local] = weight;
        overlap_derivs[local] = d_weight;
        overlap_total += weight;
    }
    let (displacement_energy, d_disp_d_overlap) =
        water_displacement_saturation_energy_and_deriv(overlap_total);
    if d_disp_d_overlap != 0.0 {
        if let Some(g) = lig_grad.as_deref_mut() {
            for local in 0..n_lh {
                let d_weight = overlap_derivs[local];
                if d_weight == 0.0 {
                    continue;
                }
                let factor = d_disp_d_overlap * d_weight;
                let li = lig_heavy_indices[local];
                g[li][0] += factor * unit_x[local];
                g[li][1] += factor * unit_y[local];
                g[li][2] += factor * unit_z[local];
            }
        }
    }
    let _ = bridge_weights;
    let _ = overlap_weights;
    (bridge_energy, displacement_energy)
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

/// Flat CSR 3D spatial cell grid with SoA heavy-atom coordinates & parameters.
///
/// Cell layout is x-major (`cid = (ix * ny + iy) * nz + iz`), so for any query cell
/// `(cx, cy, cz)`, scanning `ix in cx-1..=cx+1`, `iy in cy-1..=cy+1`, and the contiguous
/// CSR range `[offsets[xy + z0] .. offsets[xy + z1 + 1]]` visits receptor atoms in the
/// exact canonical `(dx, dy, dz, ascending_rj)` order with zero hashing and zero pointer chasing.
struct HeavyFlatSpatialGrid {
    base_cell: [i32; 3],
    inv_cell_size: f64,
    dims: [usize; 3],
    cell_offsets: Vec<u32>,
    atom_indices: Vec<u32>,
    rx: Vec<f64>,
    ry: Vec<f64>,
    rz: Vec<f64>,
    radii: Vec<f64>,
    vdw: Vec<f64>,
    flags: Vec<u8>,
}

impl HeavyFlatSpatialGrid {
    #[allow(clippy::too_many_arguments)]
    fn build(
        coords: &[[f64; 3]],
        radii: &[f64],
        vdw: &[f64],
        hyd: &[bool],
        donor: &[bool],
        acceptor: &[bool],
        metal: &[bool],
        binding_water: &[bool],
        cell_size: f64,
    ) -> Result<Self, String> {
        let inv_cell_size = 1.0 / cell_size;
        let n = coords.len();
        if n == 0 {
            return Ok(Self {
                base_cell: [0; 3],
                inv_cell_size,
                dims: [0, 0, 0],
                cell_offsets: vec![0],
                atom_indices: Vec::new(),
                rx: Vec::new(),
                ry: Vec::new(),
                rz: Vec::new(),
                radii: Vec::new(),
                vdw: Vec::new(),
                flags: Vec::new(),
            });
        }
        if n > u32::MAX as usize {
            return Err("receptor atom count exceeds u32 CSR index capacity".to_owned());
        }

        let mut min_c = [i32::MAX; 3];
        let mut max_c = [i32::MIN; 3];
        let mut atom_cells = Vec::with_capacity(n);
        for p in coords {
            let cx = (p[0] * inv_cell_size).floor() as i32;
            let cy = (p[1] * inv_cell_size).floor() as i32;
            let cz = (p[2] * inv_cell_size).floor() as i32;
            min_c[0] = min_c[0].min(cx);
            min_c[1] = min_c[1].min(cy);
            min_c[2] = min_c[2].min(cz);
            max_c[0] = max_c[0].max(cx);
            max_c[1] = max_c[1].max(cy);
            max_c[2] = max_c[2].max(cz);
            atom_cells.push([cx, cy, cz]);
        }

        let nx = (max_c[0] as i64 - min_c[0] as i64 + 1) as usize;
        let ny = (max_c[1] as i64 - min_c[1] as i64 + 1) as usize;
        let nz = (max_c[2] as i64 - min_c[2] as i64 + 1) as usize;
        let n_cells = nx
            .checked_mul(ny)
            .and_then(|v| v.checked_mul(nz))
            .ok_or_else(|| "CSR spatial grid cell count overflowed".to_owned())?;
        if n_cells > MAX_CSR_GRID_CELLS {
            return Err(format!(
                "CSR spatial grid cell count ({n_cells}) exceeds safety cap ({MAX_CSR_GRID_CELLS})"
            ));
        }

        let mut counts = vec![0u32; n_cells];
        let mut atom_cids = Vec::with_capacity(n);
        for &[cx, cy, cz] in &atom_cells {
            let ix = (cx - min_c[0]) as usize;
            let iy = (cy - min_c[1]) as usize;
            let iz = (cz - min_c[2]) as usize;
            let cid = (ix * ny + iy) * nz + iz;
            counts[cid] += 1;
            atom_cids.push(cid);
        }

        let mut cell_offsets = vec![0u32; n_cells + 1];
        for i in 0..n_cells {
            cell_offsets[i + 1] = cell_offsets[i] + counts[i];
        }

        let mut cursor = cell_offsets[..n_cells].to_vec();
        let mut atom_indices = vec![0u32; n];
        let mut rx = vec![0.0f64; n];
        let mut ry = vec![0.0f64; n];
        let mut rz = vec![0.0f64; n];
        let mut out_radii = vec![0.0f64; n];
        let mut out_vdw = vec![0.0f64; n];
        let mut out_flags = vec![0u8; n];

        for rj in 0..n {
            let cid = atom_cids[rj];
            let pos = cursor[cid] as usize;
            cursor[cid] += 1;
            atom_indices[pos] = rj as u32;
            let p = coords[rj];
            rx[pos] = p[0];
            ry[pos] = p[1];
            rz[pos] = p[2];
            out_radii[pos] = radii[rj];
            out_vdw[pos] = vdw[rj];
            let mut f = 0u8;
            if hyd[rj] {
                f |= REC_FLAG_HYD;
            }
            if donor[rj] {
                f |= REC_FLAG_DONOR;
            }
            if acceptor[rj] {
                f |= REC_FLAG_ACCEPTOR;
            }
            if metal[rj] {
                f |= REC_FLAG_METAL;
            }
            if binding_water[rj] {
                f |= REC_FLAG_BINDING_WATER;
            }
            out_flags[pos] = f;
        }

        Ok(Self {
            base_cell: min_c,
            inv_cell_size,
            dims: [nx, ny, nz],
            cell_offsets,
            atom_indices,
            rx,
            ry,
            rz,
            radii: out_radii,
            vdw: out_vdw,
            flags: out_flags,
        })
    }

    #[inline]
    fn neighbor_bounds(&self, p: [f64; 3]) -> Option<(usize, usize, usize, usize, usize, usize)> {
        if self.atom_indices.is_empty() {
            return None;
        }
        let cx = (p[0] * self.inv_cell_size).floor() as i64 - (self.base_cell[0] as i64);
        let cy = (p[1] * self.inv_cell_size).floor() as i64 - (self.base_cell[1] as i64);
        let cz = (p[2] * self.inv_cell_size).floor() as i64 - (self.base_cell[2] as i64);
        let x0 = (cx - 1).max(0);
        let x1 = (cx + 1).min(self.dims[0] as i64 - 1);
        let y0 = (cy - 1).max(0);
        let y1 = (cy + 1).min(self.dims[1] as i64 - 1);
        let z0 = (cz - 1).max(0);
        let z1 = (cz + 1).min(self.dims[2] as i64 - 1);
        if x0 > x1 || y0 > y1 || z0 > z1 {
            return None;
        }
        Some((
            x0 as usize,
            x1 as usize,
            y0 as usize,
            y1 as usize,
            z0 as usize,
            z1 as usize,
        ))
    }
}

/// Flat CSR 3D spatial cell grid with SoA coordinates & charges for optional electrostatics.
struct ElecFlatSpatialGrid {
    #[allow(dead_code)]
    origin: [f64; 3],
    base_cell: [i32; 3],
    inv_cell_size: f64,
    dims: [usize; 3],
    cell_offsets: Vec<u32>,
    atom_indices: Vec<u32>,
    rx: Vec<f64>,
    ry: Vec<f64>,
    rz: Vec<f64>,
    charges: Vec<f64>,
}

impl ElecFlatSpatialGrid {
    fn build(coords: &[[f64; 3]], charges: &[f64], cell_size: f64) -> Result<Self, String> {
        let inv_cell_size = 1.0 / cell_size;
        let n = coords.len();
        if n == 0 {
            return Ok(Self {
                origin: [0.0; 3],
                base_cell: [0; 3],
                inv_cell_size,
                dims: [0, 0, 0],
                cell_offsets: vec![0],
                atom_indices: Vec::new(),
                rx: Vec::new(),
                ry: Vec::new(),
                rz: Vec::new(),
                charges: Vec::new(),
            });
        }
        if n > u32::MAX as usize {
            return Err("receptor elec atom count exceeds u32 CSR index capacity".to_owned());
        }

        let mut min_c = [i32::MAX; 3];
        let mut max_c = [i32::MIN; 3];
        let mut atom_cells = Vec::with_capacity(n);
        for p in coords {
            let cx = (p[0] * inv_cell_size).floor() as i32;
            let cy = (p[1] * inv_cell_size).floor() as i32;
            let cz = (p[2] * inv_cell_size).floor() as i32;
            min_c[0] = min_c[0].min(cx);
            min_c[1] = min_c[1].min(cy);
            min_c[2] = min_c[2].min(cz);
            max_c[0] = max_c[0].max(cx);
            max_c[1] = max_c[1].max(cy);
            max_c[2] = max_c[2].max(cz);
            atom_cells.push([cx, cy, cz]);
        }

        let nx = (max_c[0] as i64 - min_c[0] as i64 + 1) as usize;
        let ny = (max_c[1] as i64 - min_c[1] as i64 + 1) as usize;
        let nz = (max_c[2] as i64 - min_c[2] as i64 + 1) as usize;
        let n_cells = nx
            .checked_mul(ny)
            .and_then(|v| v.checked_mul(nz))
            .ok_or_else(|| "CSR elec spatial grid cell count overflowed".to_owned())?;
        if n_cells > MAX_CSR_GRID_CELLS {
            return Err(format!(
                "CSR elec spatial grid cell count ({n_cells}) exceeds safety cap ({MAX_CSR_GRID_CELLS})"
            ));
        }

        let mut counts = vec![0u32; n_cells];
        let mut atom_cids = Vec::with_capacity(n);
        for &[cx, cy, cz] in &atom_cells {
            let ix = (cx - min_c[0]) as usize;
            let iy = (cy - min_c[1]) as usize;
            let iz = (cz - min_c[2]) as usize;
            let cid = (ix * ny + iy) * nz + iz;
            counts[cid] += 1;
            atom_cids.push(cid);
        }

        let mut cell_offsets = vec![0u32; n_cells + 1];
        for i in 0..n_cells {
            cell_offsets[i + 1] = cell_offsets[i] + counts[i];
        }

        let mut cursor = cell_offsets[..n_cells].to_vec();
        let mut atom_indices = vec![0u32; n];
        let mut rx = vec![0.0f64; n];
        let mut ry = vec![0.0f64; n];
        let mut rz = vec![0.0f64; n];
        let mut out_charges = vec![0.0f64; n];

        for rj in 0..n {
            let cid = atom_cids[rj];
            let pos = cursor[cid] as usize;
            cursor[cid] += 1;
            atom_indices[pos] = rj as u32;
            let p = coords[rj];
            rx[pos] = p[0];
            ry[pos] = p[1];
            rz[pos] = p[2];
            out_charges[pos] = charges[rj];
        }

        Ok(Self {
            origin: [
                (min_c[0] as f64) * cell_size,
                (min_c[1] as f64) * cell_size,
                (min_c[2] as f64) * cell_size,
            ],
            base_cell: min_c,
            inv_cell_size,
            dims: [nx, ny, nz],
            cell_offsets,
            atom_indices,
            rx,
            ry,
            rz,
            charges: out_charges,
        })
    }

    #[inline]
    fn neighbor_bounds(&self, p: [f64; 3]) -> Option<(usize, usize, usize, usize, usize, usize)> {
        if self.atom_indices.is_empty() {
            return None;
        }
        let cx = (p[0] * self.inv_cell_size).floor() as i64 - (self.base_cell[0] as i64);
        let cy = (p[1] * self.inv_cell_size).floor() as i64 - (self.base_cell[1] as i64);
        let cz = (p[2] * self.inv_cell_size).floor() as i64 - (self.base_cell[2] as i64);
        let x0 = (cx - 1).max(0);
        let x1 = (cx + 1).min(self.dims[0] as i64 - 1);
        let y0 = (cy - 1).max(0);
        let y1 = (cy + 1).min(self.dims[1] as i64 - 1);
        let z0 = (cz - 1).max(0);
        let z1 = (cz + 1).min(self.dims[2] as i64 - 1);
        if x0 > x1 || y0 > y1 || z0 > z1 {
            return None;
        }
        Some((
            x0 as usize,
            x1 as usize,
            y0 as usize,
            y1 as usize,
            z0 as usize,
            z1 as usize,
        ))
    }
}

#[allow(clippy::too_many_arguments)]
fn compute_receptor_grid_fingerprint(
    rec_heavy_coords: &[[f64; 3]],
    rec_heavy_radii: &[f64],
    rec_heavy_vdw: &[f64],
    rec_heavy_hyd: &[bool],
    rec_heavy_donor: &[bool],
    rec_heavy_acceptor: &[bool],
    rec_heavy_metal: &[bool],
    rec_heavy_binding_water: &[bool],
    rec_heavy_flexible_sidechain: &[bool],
    flex_residues: &[String],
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
    metal_coordination: bool,
    keep_binding_waters: bool,
) -> [u8; 32] {
    let mut hasher = Sha256::new();
    hasher.update(b"betelgeuze.scorer_v2.receptor_grid_fingerprint/v1\0");
    hasher.update((rec_heavy_coords.len() as u64).to_le_bytes());
    for p in rec_heavy_coords {
        hasher.update(p[0].to_bits().to_le_bytes());
        hasher.update(p[1].to_bits().to_le_bytes());
        hasher.update(p[2].to_bits().to_le_bytes());
    }
    for &r in rec_heavy_radii {
        hasher.update(r.to_bits().to_le_bytes());
    }
    for &v in rec_heavy_vdw {
        hasher.update(v.to_bits().to_le_bytes());
    }
    for i in 0..rec_heavy_coords.len() {
        let b = (rec_heavy_hyd[i] as u8)
            | ((rec_heavy_donor[i] as u8) << 1)
            | ((rec_heavy_acceptor[i] as u8) << 2)
            | ((rec_heavy_metal[i] as u8) << 3)
            | ((rec_heavy_binding_water[i] as u8) << 4);
        hasher.update([b]);
    }
    for &v in &box_center {
        hasher.update(v.to_bits().to_le_bytes());
    }
    for &v in &box_half {
        hasher.update(v.to_bits().to_le_bytes());
    }
    for &v in &[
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
    ] {
        hasher.update(v.to_bits().to_le_bytes());
    }
    hasher.update([directional_hbond as u8]);
    if metal_coordination || keep_binding_waters {
        hasher.update([
            metal_coordination as u8,
            keep_binding_waters as u8,
        ]);
        if metal_coordination {
            hasher.update(METAL_V2_DEPTH.to_bits().to_le_bytes());
            hasher.update(METAL_V2_CAP_PER_METAL.to_bits().to_le_bytes());
            hasher.update(METAL_V2_CAP_TOTAL.to_bits().to_le_bytes());
        }
    }
    if !flex_residues.is_empty() {
        hasher.update(b"betelgeuze.scorer_v2.flex_sidechains/v1 ");
        hasher.update((flex_residues.len() as u64).to_le_bytes());
        for item in flex_residues {
            hasher.update((item.len() as u64).to_le_bytes());
            hasher.update(item.as_bytes());
        }
        for &flag in rec_heavy_flexible_sidechain {
            hasher.update([flag as u8]);
        }
        hasher.update([
            metal_coordination as u8,
            keep_binding_waters as u8,
        ]);
    }
    let digest = hasher.finalize();
    let mut out = [0u8; 32];
    out.copy_from_slice(&digest);
    out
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
    pub(crate) metal_coordination: f64,
    pub(crate) water_bridge: f64,
    pub(crate) water_displacement: f64,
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
    pub(crate) rec_heavy_flexible_sidechain: Vec<bool>,
    pub(crate) flex_residues: Vec<String>,
    // For each receptor heavy atom index `rj`, list of attached polar H coordinates
    pub(crate) rec_heavy_donor_h_coords: Vec<Vec<[f64; 3]>>,
    rec_heavy_grid: HeavyFlatSpatialGrid,

    // All-atom electrostatic data (only populated/used when w_elec != 0)
    pub(crate) lig_charges: Vec<f64>,
    #[allow(dead_code)]
    pub(crate) rec_all_coords: Vec<[f64; 3]>,
    #[allow(dead_code)]
    pub(crate) rec_all_charges: Vec<f64>,
    rec_elec_grid: ElecFlatSpatialGrid,
    pub(crate) receptor_grid_fingerprint: [u8; 32],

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
    pub(crate) metal_coordination: bool,
    pub(crate) keep_binding_waters: bool,
    pub(crate) lig_heavy_metal_coordinating: Vec<bool>,
    pub(crate) lig_heavy_neighbor_indices: Option<Vec<Vec<usize>>>,
    pub(crate) rec_heavy_metal_indices: Vec<usize>,
    pub(crate) rec_heavy_binding_water: Vec<bool>,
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
        if compute_grad {
            let mut grad = vec![[0.0f64; 3]; self.n_lig_total];
            let bd = self.eval_core_into(lig_coords, soft_core, Some(&mut grad));
            (bd, grad)
        } else {
            let bd = self.eval_core_into(lig_coords, soft_core, None);
            (bd, Vec::new())
        }
    }

    /// Zero-allocation exact continuous scorer_v2 evaluation into an optional caller gradient buffer.
    /// When `grad` is `Some`, it is zeroed before accumulation.
    fn metal_v2_runtime_neighbors(&self, lig_coords: &[[f64; 3]], hi: usize) -> Vec<usize> {
        let li = self.lig_heavy_indices[hi];
        let lp = lig_coords[li];
        let cutoff_sq = METAL_V2_RUNTIME_NEIGHBOR_CUTOFF * METAL_V2_RUNTIME_NEIGHBOR_CUTOFF;
        let mut out = Vec::new();
        for hk in 0..self.lig_heavy_indices.len() {
            if hk == hi {
                continue;
            }
            let lk = self.lig_heavy_indices[hk];
            let q = lig_coords[lk];
            let dx = q[0] - lp[0];
            let dy = q[1] - lp[1];
            let dz = q[2] - lp[2];
            if dx * dx + dy * dy + dz * dz <= cutoff_sq {
                out.push(lk);
            }
        }
        out
    }

    #[allow(clippy::type_complexity)]
    fn metal_v2_pair(
        &self,
        lig_coords: &[[f64; 3]],
        donor_idx: usize,
        metal_pos: [f64; 3],
        neighbors: &[usize],
        need_grad: bool,
    ) -> (f64, f64, Vec<(usize, [f64; 3])>, Vec<(usize, [f64; 3])>) {
        // Returns (raw attractive energy, repulsive inner wall, raw attractive gradient, wall gradient).
        let dpos = lig_coords[donor_idx];
        let ux = donor_idx; // placeholder to keep compiler happy about variable naming below
        let _ = ux;
        let rx = dpos[0] - metal_pos[0];
        let ry = dpos[1] - metal_pos[1];
        let rz = dpos[2] - metal_pos[2];
        let r2 = rx * rx + ry * ry + rz * rz;
        let r = r2.sqrt();
        if r >= METAL_V2_CUTOFF {
            return (0.0, 0.0, Vec::new(), Vec::new());
        }
        let (window, dwindow, wall, dwall_dr) = metal_v2_window_and_wall(r);
        let inv_r = if r > R_SAFE_EPS { 1.0 / r } else { 0.0 };
        let dvec = [rx, ry, rz];
        let dvec_unit = [rx * inv_r, ry * inv_r, rz * inv_r];

        // Directional geometry: donor bonded heavy-neighbor vector(s) vs donor->metal.
        // u = metal - donor; v_j = neighbor_j - donor; cos = normalized dot.
        let u = [-rx, -ry, -rz];
        let mut factors: Vec<f64> = Vec::with_capacity(neighbors.len());
        let mut cos_data: Vec<(usize, f64, f64, [f64; 3], [f64; 3], [f64; 3])> = Vec::new();
        if neighbors.is_empty() {
            factors.push(1.0);
        } else {
            for &nb in neighbors {
                if nb == donor_idx || nb >= lig_coords.len() {
                    continue;
                }
                let npos = lig_coords[nb];
                let vx = npos[0] - dpos[0];
                let vy = npos[1] - dpos[1];
                let vz = npos[2] - dpos[2];
                let rv = (vx * vx + vy * vy + vz * vz).sqrt();
                if rv <= R_SAFE_EPS || r <= R_SAFE_EPS {
                    continue;
                }
                let du = [u[0] * inv_r, u[1] * inv_r, u[2] * inv_r];
                let dv = [vx / rv, vy / rv, vz / rv];
                let cos_raw = du[0] * dv[0] + du[1] * dv[1] + du[2] * dv[2];
                let cos_t = cos_raw.clamp(-1.0, 1.0);
                let (s_pen, ds_pen_dc) =
                    smoothstep_up(cos_t, METAL_V2_DIR_COS_START, METAL_V2_DIR_COS_END);
                let f_j = (1.0 - s_pen).max(0.0);
                factors.push(f_j);
                if need_grad {
                    let dcos_du = [
                        (dv[0] - cos_t * du[0]) * inv_r,
                        (dv[1] - cos_t * du[1]) * inv_r,
                        (dv[2] - cos_t * du[2]) * inv_r,
                    ];
                    let dcos_dv = [
                        (du[0] - cos_t * dv[0]) / rv,
                        (du[1] - cos_t * dv[1]) / rv,
                        (du[2] - cos_t * dv[2]) / rv,
                    ];
                    cos_data.push((nb, cos_t, ds_pen_dc, dcos_du, dcos_dv, [0.0; 3]));
                }
            }
            if factors.is_empty() {
                factors.push(1.0);
            }
        }
        let mut f_dir = 1.0;
        for v in &factors {
            f_dir *= *v;
        }
        let attr = -METAL_V2_DEPTH * window * f_dir;
        let rep = wall;
        let mut attr_grad: Vec<(usize, [f64; 3])> = Vec::new();
        let mut rep_grad: Vec<(usize, [f64; 3])> = Vec::new();
        if need_grad && r > R_SAFE_EPS {
            // Radial attractive gradient wrt donor: d attr/dr * (donor-metal)/r
            let dattr_dr = -METAL_V2_DEPTH * dwindow * f_dir;
            attr_grad.push((
                donor_idx,
                [
                    dattr_dr * dvec_unit[0],
                    dattr_dr * dvec_unit[1],
                    dattr_dr * dvec_unit[2],
                ],
            ));
            // Directional derivative contributions to donor and heavy neighbors.
            if !cos_data.is_empty() {
                for j in 0..cos_data.len() {
                    let (nb, _c, ds_pen_dc, dcos_du, dcos_dv, _) = cos_data[j];
                    if ds_pen_dc == 0.0 {
                        continue;
                    }
                    let mut prod_others = 1.0;
                    for k in 0..factors.len() {
                        if k != j {
                            prod_others *= factors[k];
                        }
                    }
                    // df_j/dc = -ds_pen_dc; dF/dc_j = df_j/dc * prod_others
                    let d_attr_dc = -METAL_V2_DEPTH * window * (-ds_pen_dc * prod_others);
                    // donor derivative = -(dcos_du + dcos_dv)
                    let gd = [
                        d_attr_dc * (-(dcos_du[0] + dcos_dv[0])),
                        d_attr_dc * (-(dcos_du[1] + dcos_dv[1])),
                        d_attr_dc * (-(dcos_du[2] + dcos_dv[2])),
                    ];
                    let gn = [
                        d_attr_dc * dcos_dv[0],
                        d_attr_dc * dcos_dv[1],
                        d_attr_dc * dcos_dv[2],
                    ];
                    attr_grad.push((donor_idx, gd));
                    attr_grad.push((nb, gn));
                }
            }
            // Inner wall radial gradient (not saturated by attractive caps).
            let dvec_grad = [
                dwall_dr * dvec_unit[0],
                dwall_dr * dvec_unit[1],
                dwall_dr * dvec_unit[2],
            ];
            rep_grad.push((donor_idx, dvec_grad));
        }
        (attr, rep, attr_grad, rep_grad)
    }

    fn eval_metal_coordination_v2(
        &self,
        lig_coords: &[[f64; 3]],
        mut grad: Option<&mut [[f64; 3]]>,
        bd: &mut ScoreBreakdown,
    ) {
        let n_metals = self.rec_heavy_metal_indices.len();
        if n_metals == 0 {
            return;
        }
        let donor_his: Vec<usize> = (0..self.lig_heavy_indices.len())
            .filter(|&hi| self.lig_heavy_metal_coordinating[hi])
            .collect();
        if donor_his.is_empty() {
            return;
        }
        // Neighbor heavy atom lists per donor hi: stored exact topology when
        // provided, else deterministic coordinate-distance fallback (<=2.05 A).
        let neighbors_by_hi: Vec<Vec<usize>> = donor_his
            .iter()
            .map(|&hi| {
                if let Some(ref stored) = self.lig_heavy_neighbor_indices {
                    stored.get(hi).cloned().unwrap_or_default()
                } else {
                    self.metal_v2_runtime_neighbors(lig_coords, hi)
                }
            })
            .collect();
        let mut attr_per_metal = vec![0.0f64; n_metals];
        let mut rep_per_metal = vec![0.0f64; n_metals];
        for (mi, &mj) in self.rec_heavy_metal_indices.iter().enumerate() {
            let mp = self.rec_heavy_coords[mj];
            for (di, &hi) in donor_his.iter().enumerate() {
                let li = self.lig_heavy_indices[hi];
                let (attr, rep, _, _) = self.metal_v2_pair(
                    lig_coords,
                    li,
                    mp,
                    &neighbors_by_hi[di],
                    false,
                );
                attr_per_metal[mi] += attr;
                rep_per_metal[mi] += rep;
            }
        }
        let cap_m = METAL_V2_CAP_PER_METAL;
        let mut metal_scales = vec![1.0f64; n_metals];
        let mut total_attr_raw = 0.0f64;
        for mi in 0..n_metals {
            let a = attr_per_metal[mi];
            let z = -a / cap_m;
            let th = z.tanh();
            total_attr_raw += -cap_m * th;
            metal_scales[mi] = (1.0 - th * th).max(0.0);
        }
        let cap_t = METAL_V2_CAP_TOTAL;
        let zt = -total_attr_raw / cap_t;
        let tht = zt.tanh();
        let total_sat = -cap_t * tht;
        let total_scale = (1.0 - tht * tht).max(0.0);
        let rep_total: f64 = rep_per_metal.iter().sum();
        bd.metal_coordination += total_sat + rep_total;
        if let Some(g) = grad.as_deref_mut() {
            for (mi, &mj) in self.rec_heavy_metal_indices.iter().enumerate() {
                let mp = self.rec_heavy_coords[mj];
                let pair_scale = total_scale * metal_scales[mi];
                for (di, &hi) in donor_his.iter().enumerate() {
                    let li = self.lig_heavy_indices[hi];
                    let (_attr, _rep, attr_grad, rep_grad) = self.metal_v2_pair(
                        lig_coords,
                        li,
                        mp,
                        &neighbors_by_hi[di],
                        true,
                    );
                    for (idx, vec) in attr_grad {
                        g[idx][0] += vec[0] * pair_scale;
                        g[idx][1] += vec[1] * pair_scale;
                        g[idx][2] += vec[2] * pair_scale;
                    }
                    for (idx, vec) in rep_grad {
                        g[idx][0] += vec[0];
                        g[idx][1] += vec[1];
                        g[idx][2] += vec[2];
                    }
                }
            }
        }
    }

    pub(crate) fn eval_core_into(
        &self,
        lig_coords: &[[f64; 3]],
        soft_core: bool,
        mut grad: Option<&mut [[f64; 3]]>,
    ) -> ScoreBreakdown {
        let mut bd = ScoreBreakdown::default();
        if let Some(g) = grad.as_deref_mut() {
            for slot in g.iter_mut() {
                *slot = [0.0; 3];
            }
        }
        let compute_grad = grad.is_some();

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

        // 1. Intermolecular heavy-atom interactions (Flat CSR + SoA receptor arrays)
        let hgrid = &self.rec_heavy_grid;
        let [_, h_ny, h_nz] = hgrid.dims;
        let h_offsets = &hgrid.cell_offsets;
        let h_rx = &hgrid.rx;
        let h_ry = &hgrid.ry;
        let h_rz = &hgrid.rz;
        let h_radii = &hgrid.radii;
        let h_vdw = &hgrid.vdw;
        let h_flags = &hgrid.flags;
        let h_orig = &hgrid.atom_indices;

        for hi in 0..self.lig_heavy_indices.len() {
            let li = self.lig_heavy_indices[hi];
            let lp = lig_coords[li];
            let lpx = lp[0];
            let lpy = lp[1];
            let lpz = lp[2];
            let lr = self.lig_heavy_radii[hi];
            let l_vdw = self.lig_heavy_vdw[hi];
            let l_hyd = self.lig_heavy_hyd[hi];
            let l_don = self.lig_heavy_donor[hi];
            let l_acc = self.lig_heavy_acceptor[hi];

            let Some((x0, x1, y0, y1, z0, z1)) = hgrid.neighbor_bounds(lp) else {
                continue;
            };

            let mut gli_x = 0.0f64;
            let mut gli_y = 0.0f64;
            let mut gli_z = 0.0f64;

            for ix in x0..=x1 {
                let x_off = ix * h_ny;
                for iy in y0..=y1 {
                    let xy_off = (x_off + iy) * h_nz;
                    let start = h_offsets[xy_off + z0] as usize;
                    let end = h_offsets[xy_off + z1 + 1] as usize;
                    for idx in start..end {
                        let rpx = h_rx[idx];
                        let rpy = h_ry[idx];
                        let rpz = h_rz[idx];
                        let ux = lpx - rpx;
                        let uy = lpy - rpy;
                        let uz = lpz - rpz;
                        let r2 = ux * ux + uy * uy + uz * uz;
                        if r2 >= r_cut_sq {
                            continue;
                        }
                        let r = r2.sqrt();
                        let inv_r = if compute_grad && r > R_SAFE_EPS { 1.0 / r } else { 0.0 };
                        let d = r - (lr + h_radii[idx]);
                        let (s, ds) = switch_and_deriv(r, r_on, r_cut);
                        let flags = h_flags[idx];
                        let rec_hyd = (flags & REC_FLAG_HYD) != 0;
                        let rec_don = (flags & REC_FLAG_DONOR) != 0;
                        let rec_acc = (flags & REC_FLAG_ACCEPTOR) != 0;
                        let rec_metal = (flags & REC_FLAG_METAL) != 0;
                        let rec_water = self.keep_binding_waters
                            && (flags & REC_FLAG_BINDING_WATER) != 0;
                        let is_hyd = l_hyd && rec_hyd;
                        let is_metal_hb =
                            l_acc && rec_metal && !self.metal_coordination;
                        let is_l_don_r_acc = l_don && rec_acc && !rec_water;
                        let is_r_don_l_acc =
                            l_acc && rec_don && !rec_metal && !rec_water;
                        let is_hb_any = is_metal_hb || is_l_don_r_acc || is_r_don_l_acc;
                        let is_hb_nd = if dir_hb { is_metal_hb } else { is_hb_any };

                        let (mut f_tot, mut df_dd, eg1, eg2, mut erep, ehyd, ehb_nd) = pair_base_terms(
                            d, is_hyd, is_hb_nd, w_g1, w_g2, w_rep, w_hyd, w_hb, soft_core,
                            soft_scale,
                        );

                        // C^1 Pauli core exclusion wall for non-metal pairs below core_ratio * (vdw_i + vdw_j)
                        if w_core_eff > 0.0 && !rec_metal && !rec_water {
                            let r_core = core_ratio * (l_vdw + h_vdw[idx]);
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
                        if d < -0.6 && !rec_metal && !rec_water {
                            bd.clash_count += 1;
                        }

                        if compute_grad && inv_r > 0.0 {
                            let d_tot_dr = ds * f_tot + s * df_dd;
                            let coeff = d_tot_dr * inv_r;
                            gli_x += coeff * ux;
                            gli_y += coeff * uy;
                            gli_z += coeff * uz;
                        }

                        // Directional H-bond contributions (strictly C^1 analytic grad)
                        if dir_hb && !is_metal_hb && (is_l_don_r_acc || is_r_don_l_acc) && d < 0.0 {
                            let (br, dbr) = smoothstep_down(d, -0.7, 0.0);
                            if br > 0.0 {
                                // Case A: Ligand is donor (D = li, H = h_idx in ligand), Receptor is acceptor (A = rp)
                                if is_l_don_r_acc {
                                    for &h_idx in &self.lig_heavy_donor_hs[hi] {
                                        let hp = lig_coords[h_idx];
                                        let d1x = lpx - hp[0];
                                        let d1y = lpy - hp[1];
                                        let d1z = lpz - hp[2];
                                        let l1 = (d1x * d1x + d1y * d1y + d1z * d1z).sqrt();
                                        let d2x = rpx - hp[0];
                                        let d2y = rpy - hp[1];
                                        let d2z = rpz - hp[2];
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
                                        if let Some(g) = grad.as_deref_mut() {
                                            // Radial derivative wrt li
                                            if inv_r > 0.0 {
                                                let dr_coeff = (ds * br + s * dbr) * w_hb * ang * inv_r;
                                                gli_x += dr_coeff * ux;
                                                gli_y += dr_coeff * uy;
                                                gli_z += dr_coeff * uz;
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
                                                gli_x += alpha * g_dx;
                                                gli_y += alpha * g_dy;
                                                gli_z += alpha * g_dz;
                                                g[h_idx][0] -= alpha * (g_dx + g_ax);
                                                g[h_idx][1] -= alpha * (g_dy + g_ay);
                                                g[h_idx][2] -= alpha * (g_dz + g_az);
                                            }
                                        }
                                    }
                                }
                                // Case B: Receptor is donor (D = rp, H = hp fixed), Ligand is acceptor (A = li)
                                if is_r_don_l_acc {
                                    let rj = h_orig[idx] as usize;
                                    for &hp in &self.rec_heavy_donor_h_coords[rj] {
                                        let d1x = rpx - hp[0];
                                        let d1y = rpy - hp[1];
                                        let d1z = rpz - hp[2];
                                        let l1 = (d1x * d1x + d1y * d1y + d1z * d1z).sqrt();
                                        let d2x = lpx - hp[0];
                                        let d2y = lpy - hp[1];
                                        let d2z = lpz - hp[2];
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
                                                gli_x += dr_coeff * ux;
                                                gli_y += dr_coeff * uy;
                                                gli_z += dr_coeff * uz;
                                            }
                                            if dang_dnegcos != 0.0 {
                                                let alpha = s * w_hb * br * (-dang_dnegcos);
                                                let g_ax = (v1x - cos_th * v2x) / l2;
                                                let g_ay = (v1y - cos_th * v2y) / l2;
                                                let g_az = (v1z - cos_th * v2z) / l2;
                                                gli_x += alpha * g_ax;
                                                gli_y += alpha * g_ay;
                                                gli_z += alpha * g_az;
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
            if let Some(g) = grad.as_deref_mut() {
                g[li][0] += gli_x;
                g[li][1] += gli_y;
                g[li][2] += gli_z;
            }
        }

        // 1b. Retained structural-water bounded site potentials (v2)
        if self.keep_binding_waters {
            let n_lh_water = self.lig_heavy_indices.len();
            let mut any_water = false;
            for flag in &self.rec_heavy_binding_water {
                if *flag {
                    any_water = true;
                    break;
                }
            }
            if any_water && n_lh_water > 0 {
                let lig_hbond_capable: Vec<bool> = (0..n_lh_water)
                    .map(|hi| self.lig_heavy_donor[hi] || self.lig_heavy_acceptor[hi])
                    .collect();
                let use_grad = compute_grad;
                for rj in 0..self.rec_heavy_binding_water.len() {
                    if !self.rec_heavy_binding_water[rj] {
                        continue;
                    }
                    let water_coord = self.rec_heavy_coords[rj];
                    let water_vdw = self.rec_heavy_vdw[rj];
                    let (bridge, displacement) = if use_grad {
                        eval_water_site_potential(
                            lig_coords,
                            &self.lig_heavy_indices,
                            &self.lig_heavy_vdw,
                            &lig_hbond_capable,
                            water_coord,
                            water_vdw,
                            grad.as_deref_mut(),
                        )
                    } else {
                        eval_water_site_potential(
                            lig_coords,
                            &self.lig_heavy_indices,
                            &self.lig_heavy_vdw,
                            &lig_hbond_capable,
                            water_coord,
                            water_vdw,
                            None,
                        )
                    };
                    bd.water_bridge += bridge;
                    bd.water_displacement += displacement;
                }
            }
        }

        // 2. Optional distance-dependent electrostatics (w_elec != 0)
        if self.w_elec != 0.0 {
            let w_elec = self.w_elec;
            let egrid = &self.rec_elec_grid;
            let [_, e_ny, e_nz] = egrid.dims;
            let e_offsets = &egrid.cell_offsets;
            let e_rx = &egrid.rx;
            let e_ry = &egrid.ry;
            let e_rz = &egrid.rz;
            let e_charges = &egrid.charges;

            for li in 0..self.n_lig_total {
                let ql = self.lig_charges[li];
                if ql == 0.0 {
                    continue;
                }
                let lp = lig_coords[li];
                let Some((x0, x1, y0, y1, z0, z1)) = egrid.neighbor_bounds(lp) else {
                    continue;
                };
                for ix in x0..=x1 {
                    let x_off = ix * e_ny;
                    for iy in y0..=y1 {
                        let xy_off = (x_off + iy) * e_nz;
                        let start = e_offsets[xy_off + z0] as usize;
                        let end = e_offsets[xy_off + z1 + 1] as usize;
                        for idx in start..end {
                            let qr = e_charges[idx];
                            if qr == 0.0 {
                                continue;
                            }
                            let ux = lp[0] - e_rx[idx];
                            let uy = lp[1] - e_ry[idx];
                            let uz = lp[2] - e_rz[idx];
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
                                if let Some(g) = grad.as_deref_mut() {
                                    g[li][0] += coeff * ux;
                                    g[li][1] += coeff * uy;
                                    g[li][2] += coeff * uz;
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
            if let Some(g) = grad.as_deref_mut() {
                if inv_r > 0.0 {
                    let coeff = (ds * f_tot + s * df_dd) * inv_r;
                    let gx = coeff * ux;
                    let gy = coeff * uy;
                    let gz = coeff * uz;
                    g[li][0] += gx;
                    g[li][1] += gy;
                    g[li][2] += gz;
                    g[lk][0] -= gx;
                    g[lk][1] -= gy;
                    g[lk][2] -= gz;
                }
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
                if let Some(g) = grad.as_deref_mut() {
                    if r > R_SAFE_EPS {
                        let coeff = (-2.0 * w_core_eff * pen) / r;
                        let gx = coeff * ux;
                        let gy = coeff * uy;
                        let gz = coeff * uz;
                        g[li][0] += gx;
                        g[li][1] += gy;
                        g[li][2] += gz;
                        g[lk][0] -= gx;
                        g[lk][1] -= gy;
                        g[lk][2] -= gz;
                    }
                }
            }
        }

        // 3c. Wave 10B metal_coordination v2 exact capped + directional direct evaluation
        if self.metal_coordination && !self.rec_heavy_metal_indices.is_empty() {
            self.eval_metal_coordination_v2(lig_coords, grad.as_deref_mut(), &mut bd);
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
                        if let Some(g) = grad.as_deref_mut() {
                            let sign = if delta >= 0.0 { 1.0 } else { -1.0 };
                            g[li][axis] += 2.0 * wb * excess * sign;
                        }
                    }
                }
            }
        }

        bd.total_score =
            bd.gauss1 + bd.gauss2 + bd.repulsion + bd.hydrophobic + bd.hbond + bd.elec + bd.internal + bd.box_wall;
        if self.metal_coordination || self.keep_binding_waters {
            bd.total_score = bd.total_score
                + bd.metal_coordination
                + bd.water_bridge
                + bd.water_displacement;
        }
        bd
    }
}

#[pymethods]
impl NativeScorerV2Context {
    #[new]
    #[pyo3(signature = (
        n_lig_total,
        lig_heavy_indices,
        lig_heavy_radii,
        lig_heavy_vdw,
        lig_heavy_hyd,
        lig_heavy_donor,
        lig_heavy_acceptor,
        lig_heavy_donor_hs,
        rec_heavy_coords,
        rec_heavy_radii,
        rec_heavy_vdw,
        rec_heavy_hyd,
        rec_heavy_donor,
        rec_heavy_acceptor,
        rec_heavy_metal,
        rec_heavy_donor_h_coords,
        lig_charges,
        rec_all_coords,
        rec_all_charges,
        internal_pairs,
        internal_rep_only_pairs,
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
        *,
        metal_coordination = false,
        keep_binding_waters = false,
        lig_heavy_metal_coordinating = None,
        rec_heavy_binding_water = None,
        flex_residues = None,
        rec_heavy_flexible_sidechain = None,
        lig_heavy_neighbor_indices = None,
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
        metal_coordination: bool,
        keep_binding_waters: bool,
        lig_heavy_metal_coordinating: Option<Vec<bool>>,
        rec_heavy_binding_water: Option<Vec<bool>>,
        flex_residues: Option<Vec<String>>,
        rec_heavy_flexible_sidechain: Option<Vec<bool>>,
        lig_heavy_neighbor_indices: Option<Vec<Vec<usize>>>,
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
        let mut lig_coord_vec = lig_heavy_metal_coordinating
            .unwrap_or_else(|| vec![false; n_lh]);
        if lig_coord_vec.len() != n_lh {
            return Err(PyValueError::new_err(
                "lig_heavy_metal_coordinating length mismatch",
            ));
        }
        if !metal_coordination {
            for value in &mut lig_coord_vec {
                *value = false;
            }
        }
        let mut rec_water_vec = rec_heavy_binding_water
            .unwrap_or_else(|| vec![false; n_rh]);
        if rec_water_vec.len() != n_rh {
            return Err(PyValueError::new_err(
                "rec_heavy_binding_water length mismatch",
            ));
        }
        if !keep_binding_waters {
            for value in &mut rec_water_vec {
                *value = false;
            }
        }
        let flex_residues_vec = flex_residues.unwrap_or_default();
        let mut rec_flex_vec = rec_heavy_flexible_sidechain
            .unwrap_or_else(|| vec![false; n_rh]);
        if rec_flex_vec.len() != n_rh {
            return Err(PyValueError::new_err(
                "rec_heavy_flexible_sidechain length mismatch",
            ));
        }
        if flex_residues_vec.is_empty() {
            for value in &mut rec_flex_vec {
                *value = false;
            }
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

        let rec_heavy_grid = HeavyFlatSpatialGrid::build(
            &rh_vec,
            &rec_heavy_radii,
            &rec_heavy_vdw,
            &rec_heavy_hyd,
            &rec_heavy_donor,
            &rec_heavy_acceptor,
            &rec_heavy_metal,
            &rec_water_vec,
            r_cut,
        )
        .map_err(PyValueError::new_err)?;
        let rec_elec_grid = ElecFlatSpatialGrid::build(&ra_vec, &rec_all_charges, r_cut)
            .map_err(PyValueError::new_err)?;
        let receptor_grid_fingerprint = compute_receptor_grid_fingerprint(
            &rh_vec,
            &rec_heavy_radii,
            &rec_heavy_vdw,
            &rec_heavy_hyd,
            &rec_heavy_donor,
            &rec_heavy_acceptor,
            &rec_heavy_metal,
            &rec_water_vec,
            &rec_flex_vec,
            &flex_residues_vec,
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
            metal_coordination,
            keep_binding_waters,
        );

        if let Some(ref neighbors) = lig_heavy_neighbor_indices {
            if neighbors.len() != n_lh {
                return Err(PyValueError::new_err(
                    "lig_heavy_neighbor_indices length mismatch",
                ));
            }
            for list in neighbors {
                for &idx in list {
                    if idx >= n_lig_total {
                        return Err(PyValueError::new_err(
                            "lig_heavy_neighbor_indices index out of bounds",
                        ));
                    }
                }
            }
        }
        let rec_heavy_metal_indices: Vec<usize> = rec_heavy_metal
            .iter()
            .enumerate()
            .filter_map(|(idx, &is_metal)| if is_metal { Some(idx) } else { None })
            .collect();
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
            receptor_grid_fingerprint,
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
            metal_coordination,
            keep_binding_waters,
            lig_heavy_metal_coordinating: lig_coord_vec,
            lig_heavy_neighbor_indices,
            rec_heavy_metal_indices,
            rec_heavy_binding_water: rec_water_vec,
            rec_heavy_flexible_sidechain: rec_flex_vec,
            flex_residues: flex_residues_vec,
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
        if self.metal_coordination || self.keep_binding_waters {
            d.set_item("metal_coordination", bd.metal_coordination)?;
            d.set_item("water_bridge", bd.water_bridge)?;
            d.set_item("water_displacement", bd.water_displacement)?;
        }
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

    #[getter]
    fn receptor_flags(&self) -> Vec<u8> {
        (0..self.rec_heavy_radii.len())
            .map(|i| {
                (self.rec_heavy_hyd[i] as u8)
                    | ((self.rec_heavy_donor[i] as u8) << 1)
                    | ((self.rec_heavy_acceptor[i] as u8) << 2)
                    | ((self.rec_heavy_metal[i] as u8) << 3)
                    | ((self.rec_heavy_binding_water[i] as u8) << 4)
            })
            .collect()
    }

    #[getter]
    fn metal_coordination_enabled(&self) -> bool {
        self.metal_coordination
    }

    #[getter]
    fn keep_binding_waters_enabled(&self) -> bool {
        self.keep_binding_waters
    }

    #[getter]
    fn lig_heavy_metal_coordinating_flags(&self) -> Vec<bool> {
        self.lig_heavy_metal_coordinating.clone()
    }

    #[getter]
    fn rec_heavy_binding_water_flags(&self) -> Vec<bool> {
        self.rec_heavy_binding_water.clone()
    }

    #[getter]
    fn flex_residues(&self) -> Vec<String> {
        self.flex_residues.clone()
    }

    #[getter]
    fn flex_enabled(&self) -> bool {
        !self.flex_residues.is_empty()
    }

    #[getter]
    fn rec_heavy_flexible_sidechain_flags(&self) -> Vec<bool> {
        self.rec_heavy_flexible_sidechain.clone()
    }

    #[getter]
    fn receptor_grid_fingerprint_hex(&self) -> String {
        self.receptor_grid_fingerprint
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect::<Vec<String>>()
            .join("")
    }
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_class::<NativeScorerV2Context>()?;
    flex_sidechains::register(module)?;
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

    #[test]
    fn flat_csr_spatial_grid_matches_hashmap_neighbor_order_exactly() {
        use std::collections::HashMap;

        let coords = vec![
            [-12.3, 4.1, -0.5],
            [0.0, 0.0, 0.0],
            [7.99, 8.01, -7.99],
            [-4.2, 11.4, 3.8],
            [1.1, -2.2, 0.4],
            [15.6, -9.8, 12.2],
            [-12.1, 4.0, -0.2],
        ];
        let n = coords.len();
        let radii = vec![1.7; n];
        let vdw = vec![1.6; n];
        let hyd = vec![true, false, true, false, true, false, true];
        let donor = vec![false, true, false, true, false, false, false];
        let acceptor = vec![false, true, false, false, false, true, false];
        let metal = vec![false, false, false, false, false, true, false];
        let cell_size = 8.0;
        let inv = 1.0 / cell_size;

        let flat = HeavyFlatSpatialGrid::build(
            &coords,
            &radii,
            &vdw,
            &hyd,
            &donor,
            &acceptor,
            &metal,
            &vec![false; n],
            cell_size,
        )
        .expect("flat CSR grid build must succeed");

        let mut hm: HashMap<(i32, i32, i32), Vec<usize>> = HashMap::new();
        for (i, p) in coords.iter().enumerate() {
            hm.entry((
                (p[0] * inv).floor() as i32,
                (p[1] * inv).floor() as i32,
                (p[2] * inv).floor() as i32,
            ))
            .or_default()
            .push(i);
        }

        let queries = [
            [0.5, -0.5, 0.2],
            [-11.0, 3.5, 0.0],
            [8.0, 8.0, -8.0],
            [100.0, 100.0, 100.0],
            [-100.0, -100.0, -100.0],
        ];
        let [_, ny, nz] = flat.dims;
        for q in queries {
            let cx = (q[0] * inv).floor() as i32;
            let cy = (q[1] * inv).floor() as i32;
            let cz = (q[2] * inv).floor() as i32;
            let mut expected = Vec::new();
            for dx in -1..=1 {
                for dy in -1..=1 {
                    for dz in -1..=1 {
                        if let Some(bucket) = hm.get(&(cx + dx, cy + dy, cz + dz)) {
                            expected.extend(bucket.iter().map(|&i| i as u32));
                        }
                    }
                }
            }
            let mut observed = Vec::new();
            if let Some((x0, x1, y0, y1, z0, z1)) = flat.neighbor_bounds(q) {
                for ix in x0..=x1 {
                    let x_off = ix * ny;
                    for iy in y0..=y1 {
                        let xy_off = (x_off + iy) * nz;
                        let start = flat.cell_offsets[xy_off + z0] as usize;
                        let end = flat.cell_offsets[xy_off + z1 + 1] as usize;
                        for idx in start..end {
                            let orig = flat.atom_indices[idx];
                            assert_eq!(flat.rx[idx], coords[orig as usize][0]);
                            assert_eq!(flat.ry[idx], coords[orig as usize][1]);
                            assert_eq!(flat.rz[idx], coords[orig as usize][2]);
                            observed.push(orig);
                        }
                    }
                }
            }
            assert_eq!(observed, expected, "mismatch for query {q:?}");
        }
    }
}
