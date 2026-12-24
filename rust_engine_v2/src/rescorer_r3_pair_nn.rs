//! SE(3)-invariant Round 3 3D pairwise contact geometry kernel (DeltaE_pair_NN).
//!
//! For every receptor-ligand heavy-atom pair (i in ligand, j in receptor) with
//! r_ij <= 6.0 A, emits:
//!   - discrete ligand/receptor atom types (classified by Python caller)
//!   - r (distance), s = r - (vdw_i + vdw_j), elec = q_i q_j / (r^2 + 1),
//!     and the smooth cosine cutoff envelope fc(r) = 0.5*(1+cos(pi*r/6))
//!   - five SE(3)-invariant directional scalars:
//!       0: cos(theta_D-H...A) for ligand donor -> receptor acceptor (else 0)
//!       1: cos(theta_D-H...A) for receptor donor -> ligand acceptor (else 0)
//!       2: |n_i . n_j| for aromatic ring atoms (else 0)
//!       3: |n_i . unit(c_j - c_i)| for aromatic ring atoms (else 0)
//!       4: |n_j . unit(c_j - c_i)| for aromatic ring atoms (else 0)
//!
//! All outputs depend only on pairwise geometry and per-atom chemical types, so
//! any global proper rigid rotation/translation leaves them invariant to ~1e-12.

use numpy::{PyArray1, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

pub const K_RBF: usize = 16;
pub const RBF_CENTER_MIN: f64 = 1.5;
pub const RBF_CENTER_MAX: f64 = 6.0;
pub const RBF_SIGMA: f64 = 0.3;
pub const PAIR_CUTOFF: f64 = 6.0;
pub const KERNEL_ID: &str = "betelgeuze.rescorer_r3.pair_geometry/1.0.0";

#[inline]
fn cos_cutoff(r: f64) -> f64 {
    if r >= PAIR_CUTOFF {
        0.0
    } else {
        0.5 * (1.0 + (std::f64::consts::PI * r / PAIR_CUTOFF).cos())
    }
}

#[inline]
fn safe_cos(v: f64) -> f64 {
    if !v.is_finite() {
        0.0
    } else {
        v.max(-1.0).min(1.0)
    }
}

pub struct PairGeometryOutput {
    pub lig_types: Vec<i64>,
    pub rec_types: Vec<i64>,
    pub scalars: Vec<f64>,
    pub dirs: Vec<f64>,
}

#[allow(clippy::too_many_arguments)]
pub fn compute_pair_geometry_impl(
    lig_coords: &[[f64; 3]],
    lig_types: &[i64],
    lig_vdw: &[f64],
    lig_formal: &[f64],
    lig_donor: &[i64],
    lig_acceptor: &[i64],
    lig_aromatic: &[i64],
    lig_ring_normals: &[[f64; 3]],
    lig_ring_centers: &[[f64; 3]],
    lig_donor_dirs: &[[f64; 3]],
    rec_coords: &[[f64; 3]],
    rec_types: &[i64],
    rec_vdw: &[f64],
    rec_formal: &[f64],
    rec_donor: &[i64],
    rec_acceptor: &[i64],
    rec_aromatic: &[i64],
    rec_ring_normals: &[[f64; 3]],
    rec_ring_centers: &[[f64; 3]],
    rec_donor_dirs: &[[f64; 3]],
    cutoff: f64,
) -> PairGeometryOutput {
    let n_l = lig_coords.len();
    let n_r = rec_coords.len();
    let cutoff2 = cutoff * cutoff;
    let mut lig_types_o = Vec::new();
    let mut rec_types_o = Vec::new();
    let mut scalars = Vec::new();
    let mut dirs = Vec::new();
    for i in 0..n_l {
        let lc = lig_coords[i];
        let lv = lig_vdw[i];
        let lq = lig_formal[i];
        let l_don = lig_donor[i] != 0;
        let l_acc = lig_acceptor[i] != 0;
        let l_aro = lig_aromatic[i] != 0;
        let l_ldir = lig_donor_dirs[i];
        let l_n = lig_ring_normals[i];
        let l_c = lig_ring_centers[i];
        for j in 0..n_r {
            let rc = rec_coords[j];
            let dx = rc[0] - lc[0];
            let dy = rc[1] - lc[1];
            let dz = rc[2] - lc[2];
            let r2 = dx * dx + dy * dy + dz * dz;
            if r2 > cutoff2 {
                continue;
            }
            let r = r2.sqrt();
            let fc = if r < cutoff { cos_cutoff(r) } else { 0.0 };
            let s = r - (lv + rec_vdw[j]);
            let e = lq * rec_formal[j] / (r2 + 1.0);
            // directional H-bond features
            let mut hb_l2r = 0.0f64;
            let mut hb_r2l = 0.0f64;
            if l_don && rec_acceptor[j] != 0 {
                let dnorm = (l_ldir[0] * l_ldir[0]
                    + l_ldir[1] * l_ldir[1]
                    + l_ldir[2] * l_ldir[2])
                    .sqrt();
                if dnorm > 1e-8 {
                    let u = [
                        l_ldir[0] / dnorm,
                        l_ldir[1] / dnorm,
                        l_ldir[2] / dnorm,
                    ];
                    let h = [
                        lc[0] + 1.01 * u[0],
                        lc[1] + 1.01 * u[1],
                        lc[2] + 1.01 * u[2],
                    ];
                    let vh_a = [rc[0] - h[0], rc[1] - h[1], rc[2] - h[2]];
                    let n2 = (vh_a[0] * vh_a[0]
                        + vh_a[1] * vh_a[1]
                        + vh_a[2] * vh_a[2])
                        .sqrt();
                    if n2 > 1e-8 {
                        // (D-H) = -u ; cos(theta D-H...A) = dot(-u, A-H)/|A-H|
                        hb_l2r = safe_cos(
                            (-u[0] * vh_a[0] - u[1] * vh_a[1] - u[2] * vh_a[2]) / n2,
                        );
                    }
                }
            }
            if rec_donor[j] != 0 && l_acc {
                let rdir = rec_donor_dirs[j];
                let dnorm = (rdir[0] * rdir[0] + rdir[1] * rdir[1] + rdir[2] * rdir[2]).sqrt();
                if dnorm > 1e-8 {
                    let u = [rdir[0] / dnorm, rdir[1] / dnorm, rdir[2] / dnorm];
                    let h = [
                        rc[0] + 1.01 * u[0],
                        rc[1] + 1.01 * u[1],
                        rc[2] + 1.01 * u[2],
                    ];
                    let vh_a = [lc[0] - h[0], lc[1] - h[1], lc[2] - h[2]];
                    let n2 = (vh_a[0] * vh_a[0]
                        + vh_a[1] * vh_a[1]
                        + vh_a[2] * vh_a[2])
                        .sqrt();
                    if n2 > 1e-8 {
                        hb_r2l = safe_cos(
                            (-u[0] * vh_a[0] - u[1] * vh_a[1] - u[2] * vh_a[2]) / n2,
                        );
                    }
                }
            }
            // aromatic directional features
            let mut ar_nn = 0.0f64;
            let mut ar_cn_l = 0.0f64;
            let mut ar_cn_r = 0.0f64;
            if l_aro && rec_aromatic[j] != 0 {
                let r_n = rec_ring_normals[j];
                let r_c = rec_ring_centers[j];
                ar_nn = (l_n[0] * r_n[0] + l_n[1] * r_n[1] + l_n[2] * r_n[2]).abs();
                let vc = [r_c[0] - l_c[0], r_c[1] - l_c[1], r_c[2] - l_c[2]];
                let vn = (vc[0] * vc[0] + vc[1] * vc[1] + vc[2] * vc[2]).sqrt();
                if vn > 1e-8 {
                    let u = [vc[0] / vn, vc[1] / vn, vc[2] / vn];
                    ar_cn_l = (l_n[0] * u[0] + l_n[1] * u[1] + l_n[2] * u[2]).abs();
                    ar_cn_r = (r_n[0] * u[0] + r_n[1] * u[1] + r_n[2] * u[2]).abs();
                }
            }
            lig_types_o.push(lig_types[i]);
            rec_types_o.push(rec_types[j]);
            scalars.extend_from_slice(&[r, s, e, fc]);
            dirs.extend_from_slice(&[hb_l2r, hb_r2l, ar_nn, ar_cn_l, ar_cn_r]);
        }
    }
    PairGeometryOutput {
        lig_types: lig_types_o,
        rec_types: rec_types_o,
        scalars,
        dirs,
    }
}

fn copy_2d(arr: &PyReadonlyArray2<f64>, name: &str) -> PyResult<Vec<[f64; 3]>> {
    let a = arr.as_array();
    if a.ndim() != 2 || a.shape()[1] != 3 {
        return Err(PyValueError::new_err(format!("{name} must be (N,3)")));
    }
    let n = a.shape()[0];
    let mut out = Vec::with_capacity(n);
    for i in 0..n {
        out.push([a[[i, 0]], a[[i, 1]], a[[i, 2]]]);
    }
    Ok(out)
}

#[allow(clippy::too_many_arguments)]
#[pyfunction]
pub fn compute_rescorer_r3_pair_geometry<'py>(
    py: Python<'py>,
    lig_coords: PyReadonlyArray2<'py, f64>,
    lig_types: PyReadonlyArray1<'py, i64>,
    lig_vdw: PyReadonlyArray1<'py, f64>,
    lig_formal: PyReadonlyArray1<'py, f64>,
    lig_donor_mask: PyReadonlyArray1<'py, i64>,
    lig_acceptor_mask: PyReadonlyArray1<'py, i64>,
    lig_aromatic_mask: PyReadonlyArray1<'py, i64>,
    lig_ring_normals: PyReadonlyArray2<'py, f64>,
    lig_ring_centers: PyReadonlyArray2<'py, f64>,
    lig_donor_dirs: PyReadonlyArray2<'py, f64>,
    rec_coords: PyReadonlyArray2<'py, f64>,
    rec_types: PyReadonlyArray1<'py, i64>,
    rec_vdw: PyReadonlyArray1<'py, f64>,
    rec_formal: PyReadonlyArray1<'py, f64>,
    rec_donor_mask: PyReadonlyArray1<'py, i64>,
    rec_acceptor_mask: PyReadonlyArray1<'py, i64>,
    rec_aromatic_mask: PyReadonlyArray1<'py, i64>,
    rec_ring_normals: PyReadonlyArray2<'py, f64>,
    rec_ring_centers: PyReadonlyArray2<'py, f64>,
    rec_donor_dirs: PyReadonlyArray2<'py, f64>,
) -> PyResult<(
    &'py PyArray1<i64>,
    &'py PyArray1<i64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
)> {
    let lc = copy_2d(&lig_coords, "lig_coords")?;
    let rc = copy_2d(&rec_coords, "rec_coords")?;
    let n_l = lc.len();
    let n_r = rc.len();
    let l_types = lig_types.as_slice()?;
    let l_vdw = lig_vdw.as_slice()?;
    let l_formal = lig_formal.as_slice()?;
    let l_don = lig_donor_mask.as_slice()?;
    let l_acc = lig_acceptor_mask.as_slice()?;
    let l_aro = lig_aromatic_mask.as_slice()?;
    let r_types = rec_types.as_slice()?;
    let r_vdw = rec_vdw.as_slice()?;
    let r_formal = rec_formal.as_slice()?;
    let r_don = rec_donor_mask.as_slice()?;
    let r_acc = rec_acceptor_mask.as_slice()?;
    let r_aro = rec_aromatic_mask.as_slice()?;
    if l_types.len() != n_l
        || l_vdw.len() != n_l
        || l_formal.len() != n_l
        || l_don.len() != n_l
        || l_acc.len() != n_l
        || l_aro.len() != n_l
        || r_types.len() != n_r
        || r_vdw.len() != n_r
        || r_formal.len() != n_r
        || r_don.len() != n_r
        || r_acc.len() != n_r
        || r_aro.len() != n_r
    {
        return Err(PyValueError::new_err("ligand/receptor array length mismatch"));
    }
    let l_normals = copy_2d(&lig_ring_normals, "lig_ring_normals")?;
    let l_centers = copy_2d(&lig_ring_centers, "lig_ring_centers")?;
    let l_ddirs = copy_2d(&lig_donor_dirs, "lig_donor_dirs")?;
    let r_normals = copy_2d(&rec_ring_normals, "rec_ring_normals")?;
    let r_centers = copy_2d(&rec_ring_centers, "rec_ring_centers")?;
    let r_ddirs = copy_2d(&rec_donor_dirs, "rec_donor_dirs")?;
    for (name, len) in [
        ("lig_ring_normals", l_normals.len()),
        ("lig_ring_centers", l_centers.len()),
        ("lig_donor_dirs", l_ddirs.len()),
    ] {
        if len != n_l {
            return Err(PyValueError::new_err(format!("{name} length mismatch")));
        }
    }
    for (name, len) in [
        ("rec_ring_normals", r_normals.len()),
        ("rec_ring_centers", r_centers.len()),
        ("rec_donor_dirs", r_ddirs.len()),
    ] {
        if len != n_r {
            return Err(PyValueError::new_err(format!("{name} length mismatch")));
        }
    }
    let out = compute_pair_geometry_impl(
        &lc,
        l_types,
        l_vdw,
        l_formal,
        l_don,
        l_acc,
        l_aro,
        &l_normals,
        &l_centers,
        &l_ddirs,
        &rc,
        r_types,
        r_vdw,
        r_formal,
        r_don,
        r_acc,
        r_aro,
        &r_normals,
        &r_centers,
        &r_ddirs,
        PAIR_CUTOFF,
    );
    Ok((
        PyArray1::from_vec(py, out.lig_types),
        PyArray1::from_vec(py, out.rec_types),
        PyArray1::from_vec(py, out.scalars),
        PyArray1::from_vec(py, out.dirs),
    ))
}


use rayon::prelude::*;

#[inline(always)]
fn fast_expf(x: f32) -> f32 {
    // Caller guarantees x in [-40, 40], so the exponent scale stays normal.
    const INV_LN2: f32 = 1.4426950408889634;
    const LN2_HI: f32 = 0.693145751953125;
    const LN2_LO: f32 = 1.428606765330187e-6;
    let n = (x * INV_LN2).round();
    let r = x - n * LN2_HI - n * LN2_LO;
    let p = 1.0 + r * (1.0 + r * (0.5 + r * (1.0 / 6.0 + r * (1.0 / 24.0 + r * (1.0 / 120.0 + r * (1.0 / 720.0))))));
    let ni = n as i32;
    let scale = f32::from_bits(((ni + 127) as u32) << 23);
    p * scale
}

#[inline(always)]
fn silu_f32(x: f32) -> f32 {
    let xc = x.clamp(-40.0, 40.0);
    x / (1.0 + fast_expf(-xc))
}

#[allow(clippy::too_many_arguments)]
fn infer_impl(
    feat: &[f32],
    fc: &[f32],
    lig_type: &[i64],
    rec_type: &[i64],
    pose_ptr: &[i64],
    lig_proj: &[f32],
    rec_proj: &[f32],
    w1_feat: &[f32],
    b1: &[f32],
    w2: &[f32],
    b2: &[f32],
    w3: &[f32],
    b3: &[f32],
    n_members: usize,
    h1: usize,
    h2: usize,
    n_lig_types: usize,
    n_rec_types: usize,
    n_heavy: i64,
    normalize_sqrt: bool,
) -> Result<Vec<f64>, String> {
    if h1 > 256 || h2 > 256 {
        return Err("hidden dimension exceeds Rust kernel limit 256".to_string());
    }
    let n_poses = pose_ptr.len().saturating_sub(1);
    let m_pairs = lig_type.len();
    if feat.len() != m_pairs * 23 || fc.len() != m_pairs || rec_type.len() != m_pairs {
        return Err("pair array length mismatch".to_string());
    }
    if n_members == 0 || n_members > 8 {
        return Err("ensemble member count must be in 1..=8".to_string());
    }
    let norm_div = if normalize_sqrt && n_heavy > 0 {
        (n_heavy as f64).sqrt()
    } else {
        1.0
    };
    let lp_stride = n_lig_types * h1;
    let rp_stride = n_rec_types * h1;
    let w1_stride = h1 * 23;
    let w2_stride = h2 * h1;
    let out: Vec<f64> = (0..n_poses)
        .into_par_iter()
        .map(|p| {
            let start = pose_ptr[p].max(0) as usize;
            let end = (pose_ptr[p + 1].max(0) as usize).min(m_pairs);
            let ms = end.saturating_sub(start);
            if ms == 0 {
                return 0.0f64;
            }
            // transpose pose features to [23][ms] for contiguous vectorized FMA
            let mut ft = vec![0.0f32; 23 * ms];
            for j in 0..ms {
                let fbase = (start + j) * 23;
                for c in 0..23 {
                    ft[c * ms + j] = feat[fbase + c];
                }
            }
            let mut lt_v = vec![0i64; ms];
            let mut rt_v = vec![0i64; ms];
            for j in 0..ms {
                let lt = lig_type[start + j].max(0) as usize;
                let rt = rec_type[start + j].max(0) as usize;
                lt_v[j] = if lt < n_lig_types { lt } else { n_lig_types - 1 } as i64;
                rt_v[j] = if rt < n_rec_types { rt } else { n_rec_types - 1 } as i64;
            }
            let mut h1v = vec![0.0f32; h1 * ms];
            let mut h2v = vec![0.0f32; h2 * ms];
            let mut raw = 0.0f64;
            for mi in 0..n_members {
                let lp_m = &lig_proj[mi * lp_stride..(mi + 1) * lp_stride];
                let rp_m = &rec_proj[mi * rp_stride..(mi + 1) * rp_stride];
                let w1m = &w1_feat[mi * w1_stride..(mi + 1) * w1_stride];
                let b1m = &b1[mi * h1..(mi + 1) * h1];
                let w2m = &w2[mi * w2_stride..(mi + 1) * w2_stride];
                let b2m = &b2[mi * h2..(mi + 1) * h2];
                let w3m = &w3[mi * h2..(mi + 1) * h2];
                let b3m = b3[mi];
                // layer 1: h1v[h*ms + j]
                for h in 0..h1 {
                    let base = h * ms;
                    let bh = b1m[h];
                    for j in 0..ms {
                        let lt = lt_v[j] as usize;
                        let rt = rt_v[j] as usize;
                        h1v[base + j] = bh + lp_m[lt * h1 + h] + rp_m[rt * h1 + h];
                    }
                    for c in 0..23 {
                        let w = w1m[h * 23 + c];
                        let frow = &ft[c * ms..(c + 1) * ms];
                        if w != 0.0 {
                            for j in 0..ms {
                                h1v[base + j] += w * frow[j];
                            }
                        }
                    }
                    for j in 0..ms {
                        h1v[base + j] = silu_f32(h1v[base + j]);
                    }
                }
                // layer 2: h2v[k*ms + j]
                for k in 0..h2 {
                    let base = k * ms;
                    let bk = b2m[k];
                    for j in 0..ms {
                        h2v[base + j] = bk;
                    }
                    for h in 0..h1 {
                        let w = w2m[k * h1 + h];
                        let hrow = &h1v[h * ms..(h + 1) * ms];
                        if w != 0.0 {
                            for j in 0..ms {
                                h2v[base + j] += w * hrow[j];
                            }
                        }
                    }
                    for j in 0..ms {
                        h2v[base + j] = silu_f32(h2v[base + j]);
                    }
                }
                // layer 3 scalar + fc weighting + segment sum
                for j in 0..ms {
                    let mut z = b3m;
                    for k in 0..h2 {
                        z += w3m[k] * h2v[k * ms + j];
                    }
                    raw += (z as f64) * (fc[start + j] as f64);
                }
            }
            (raw / (n_members as f64)) / norm_div
        })
        .collect();
    Ok(out)
}

#[allow(clippy::too_many_arguments)]
#[pyfunction]
pub fn rescorer_r3_pair_nn_infer<'py>(
    py: Python<'py>,
    feat: PyReadonlyArray2<'py, f32>,
    fc: PyReadonlyArray1<'py, f32>,
    lig_type: PyReadonlyArray1<'py, i64>,
    rec_type: PyReadonlyArray1<'py, i64>,
    pose_ptr: PyReadonlyArray1<'py, i64>,
    lig_proj: PyReadonlyArray1<'py, f32>,
    rec_proj: PyReadonlyArray1<'py, f32>,
    w1_feat: PyReadonlyArray1<'py, f32>,
    b1: PyReadonlyArray1<'py, f32>,
    w2: PyReadonlyArray1<'py, f32>,
    b2: PyReadonlyArray1<'py, f32>,
    w3: PyReadonlyArray1<'py, f32>,
    b3: PyReadonlyArray1<'py, f32>,
    n_members: usize,
    h1: usize,
    h2: usize,
    n_lig_types: usize,
    n_rec_types: usize,
    n_heavy: i64,
    normalize_sqrt: bool,
) -> PyResult<&'py PyArray1<f64>> {
    let feat_arr = feat.as_array();
    if feat_arr.ndim() != 2 || feat_arr.shape()[1] != 23 {
        return Err(PyValueError::new_err("feat must be (M,23)"));
    }
    let m = feat_arr.shape()[0];
    let mut feat_flat = Vec::with_capacity(m * 23);
    for i in 0..m {
        for c in 0..23 {
            feat_flat.push(feat_arr[[i, c]]);
        }
    }
    let fc_s = fc.as_slice()?;
    let lt_s = lig_type.as_slice()?;
    let rt_s = rec_type.as_slice()?;
    let ptr_s = pose_ptr.as_slice()?;
    let lp_s = lig_proj.as_slice()?;
    let rp_s = rec_proj.as_slice()?;
    let w1_s = w1_feat.as_slice()?;
    let b1_s = b1.as_slice()?;
    let w2_s = w2.as_slice()?;
    let b2_s = b2.as_slice()?;
    let w3_s = w3.as_slice()?;
    let b3_s = b3.as_slice()?;
    let out = infer_impl(
        &feat_flat, fc_s, lt_s, rt_s, ptr_s, lp_s, rp_s, w1_s, b1_s, w2_s, b2_s, w3_s, b3_s,
        n_members, h1, h2, n_lig_types, n_rec_types, n_heavy, normalize_sqrt,
    ).map_err(PyValueError::new_err)?;
    Ok(PyArray1::from_vec(py, out))
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(compute_rescorer_r3_pair_geometry, module)?)?;
    module.add_function(wrap_pyfunction!(rescorer_r3_pair_nn_infer, module)?)?;
    module.add("RESCORER_R3_PAIR_KERNEL_ID", KERNEL_ID)?;
    module.add("RESCORER_R3_PAIR_K_RBF", K_RBF)?;
    module.add("RESCORER_R3_PAIR_CUTOFF", PAIR_CUTOFF)?;
    module.add("RESCORER_R3_PAIR_RBF_CENTER_MIN", RBF_CENTER_MIN)?;
    module.add("RESCORER_R3_PAIR_RBF_CENTER_MAX", RBF_CENTER_MAX)?;
    module.add("RESCORER_R3_PAIR_RBF_SIGMA", RBF_SIGMA)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rot_translate_pts(pts: &mut [[f64; 3]], angle: f64, shift: [f64; 3]) {
        let c = angle.cos();
        let s = angle.sin();
        let a2 = 0.73 * angle;
        let c2 = a2.cos();
        let s2 = a2.sin();
        for p in pts.iter_mut() {
            let x = p[0];
            let y = p[1];
            let z = p[2];
            let y1 = c2 * y - s2 * z;
            let z1 = s2 * y + c2 * z;
            p[0] = c * x - s * y1 + shift[0];
            p[1] = s * x + c * y1 + shift[1];
            p[2] = z1 + shift[2];
        }
    }

    fn rot_vec(v: [f64; 3], angle: f64) -> [f64; 3] {
        let mut p = [v];
        rot_translate_pts(&mut p, angle, [0.0, 0.0, 0.0]);
        p[0]
    }

    #[test]
    fn pair_geometry_is_se3_invariant_and_bounded() {
        let lig = [
            [0.0, 0.0, 0.0],
            [1.4, 0.3, -0.1],
            [2.6, 1.0, 0.4],
            [0.5, -1.2, 1.1],
        ];
        let rec = [
            [3.1, 0.4, -0.3],
            [2.2, 2.1, 0.5],
            [4.0, -1.4, 0.8],
            [1.0, 3.2, -2.0],
            [5.8, 2.0, 1.5],
        ];
        let l_types = [0, 1, 2, 7];
        let l_vdw = [1.7, 1.7, 1.7, 1.55];
        let l_formal = [0.0, 0.0, 0.0, -1.0];
        let l_don = [1, 0, 0, 0];
        let l_acc = [0, 0, 1, 1];
        let l_aro = [0, 1, 0, 0];
        let l_norm = [[0.0, 0.0, 1.0], [0.0, 0.0, 1.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]];
        let l_ctr = [[0.0, 0.0, 0.0], [2.0, 0.7, 0.1], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]];
        let l_ddir = [[1.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]];
        let r_types = [1, 8, 2, 0, 14];
        let r_vdw = [1.7, 1.55, 1.7, 1.7, 1.4];
        let r_formal = [0.0, 0.0, 0.0, 0.0, 2.0];
        let r_don = [0, 0, 0, 0, 0];
        let r_acc = [1, 1, 0, 0, 0];
        let r_aro = [0, 0, 1, 0, 0];
        let r_norm = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]];
        let r_ctr = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [3.3, 0.7, 0.1], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]];
        let r_ddir = [[0.0; 3]; 5];
        let base = compute_pair_geometry_impl(
            &lig, &l_types, &l_vdw, &l_formal, &l_don, &l_acc, &l_aro,
            &l_norm, &l_ctr, &l_ddir, &rec, &r_types, &r_vdw, &r_formal,
            &r_don, &r_acc, &r_aro, &r_norm, &r_ctr, &r_ddir, PAIR_CUTOFF,
        );
        assert!(!base.lig_types.is_empty());
        for k in 0..base.lig_types.len() {
            let r = base.scalars[k * 4];
            assert!(r <= 6.0 + 1e-12);
            assert!(base.scalars[k * 4 + 3] >= 0.0 && base.scalars[k * 4 + 3] <= 1.0);
            if r >= 6.0 {
                assert_eq!(base.scalars[k * 4 + 3], 0.0);
            }
        }
        for k in 0..base.dirs.len() {
            let v = base.dirs[k];
            assert!(v.is_finite());
            if k % 5 < 2 {
                assert!(v >= -1.0000001 && v <= 1.0000001);
            } else {
                assert!(v >= 0.0 && v <= 1.0000001);
            }
        }
        let angles = [0.31, 1.17, 2.41, -0.73, 3.1];
        let shifts = [
            [3.1, -4.2, 7.7],
            [-10.0, 2.5, 0.3],
            [0.01, 0.02, -0.03],
            [5.5, 5.5, 5.5],
            [-1.0, 8.0, -6.0],
        ];
        for k in 0..angles.len() {
            let mut lig2 = lig;
            let mut rec2 = rec;
            rot_translate_pts(&mut lig2, angles[k], shifts[k]);
            rot_translate_pts(&mut rec2, angles[k], shifts[k]);
            let l_norm2: Vec<[f64; 3]> = l_norm.iter().map(|&v| rot_vec(v, angles[k])).collect();
            let r_norm2: Vec<[f64; 3]> = r_norm.iter().map(|&v| rot_vec(v, angles[k])).collect();
            let l_ddir2: Vec<[f64; 3]> = l_ddir.iter().map(|&v| rot_vec(v, angles[k])).collect();
            let r_ddir2: Vec<[f64; 3]> = r_ddir.iter().map(|&v| rot_vec(v, angles[k])).collect();
            let l_ctr2: Vec<[f64; 3]> = l_ctr
                .iter()
                .map(|&v| {
                    let mut q = [v];
                    if v != [0.0, 0.0, 0.0] {
                        rot_translate_pts(&mut q, angles[k], shifts[k]);
                    }
                    q[0]
                })
                .collect();
            let r_ctr2: Vec<[f64; 3]> = r_ctr
                .iter()
                .map(|&v| {
                    let mut q = [v];
                    if v != [0.0, 0.0, 0.0] {
                        rot_translate_pts(&mut q, angles[k], shifts[k]);
                    }
                    q[0]
                })
                .collect();
            let moved = compute_pair_geometry_impl(
                &lig2, &l_types, &l_vdw, &l_formal, &l_don, &l_acc, &l_aro,
                &l_norm2, &l_ctr2, &l_ddir2, &rec2, &r_types, &r_vdw, &r_formal,
                &r_don, &r_acc, &r_aro, &r_norm2, &r_ctr2, &r_ddir2, PAIR_CUTOFF,
            );
            assert_eq!(base.lig_types, moved.lig_types);
            assert_eq!(base.rec_types, moved.rec_types);
            for (a, b) in base.scalars.iter().zip(moved.scalars.iter()) {
                assert!((a - b).abs() < 1.0e-10, "scalar {} vs {}", a, b);
            }
            for (a, b) in base.dirs.iter().zip(moved.dirs.iter()) {
                assert!((a - b).abs() < 1.0e-10, "dir {} vs {}", a, b);
            }
        }
    }


    #[test]
    fn mlp_inference_zero_weights_and_finite() {
        let feat = vec![0.1f32; 2 * 23];
        let fc = vec![1.0f32, 1.0f32];
        let lt = vec![0i64, 1];
        let rt = vec![0i64, 2];
        let ptr = vec![0i64, 2];
        let h1 = 16usize;
        let h2 = 8usize;
        let n_l = 14usize;
        let n_r = 15usize;
        let lp = vec![0.0f32; n_l * h1];
        let rp = vec![0.0f32; n_r * h1];
        let w1 = vec![0.0f32; h1 * 23];
        let b1 = vec![0.0f32; h1];
        let w2 = vec![0.0f32; h2 * h1];
        let b2 = vec![0.0f32; h2];
        let w3 = vec![0.0f32; h2];
        let b3 = vec![0.0f32];
        let out = infer_impl(
            &feat, &fc, &lt, &rt, &ptr, &lp, &rp, &w1, &b1, &w2, &b2, &w3, &b3,
            1, h1, h2, n_l, n_r, 4, true,
        ).unwrap();
        assert_eq!(out.len(), 1);
        assert_eq!(out[0], 0.0);
    }

    #[test]
    fn cutoff_envelope_exact_zero_at_six_angstrom() {
        assert_eq!(cos_cutoff(6.0), 0.0);
        assert_eq!(cos_cutoff(6.5), 0.0);
        assert!((cos_cutoff(0.0) - 1.0).abs() < 1e-14);
        let lig = [[0.0, 0.0, 0.0]];
        let rec = [[6.0, 0.0, 0.0], [6.000001, 0.0, 0.0], [5.999, 0.0, 0.0]];
        let z = [0i64; 3];
        let one = [1i64; 3];
        let zf = [0.0f64; 3];
        let vdw = [1.7f64; 3];
        let dirs = [[0.0f64; 3]; 3];
        let out = compute_pair_geometry_impl(
            &lig, &one[..1], &vdw[..1], &zf[..1], &z[..1], &z[..1], &z[..1],
            &dirs, &dirs, &dirs,
            &rec, &one, &vdw, &zf, &z, &z, &z, &dirs, &dirs, &dirs, PAIR_CUTOFF,
        );
        assert_eq!(out.lig_types.len(), 2); // 6.0 and 5.999 included; 6.000001 excluded
        assert_eq!(out.scalars[3], 0.0);
        assert!(out.scalars[7] > 0.0);
    }
}
