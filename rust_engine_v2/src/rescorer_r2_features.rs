//! SE(3)-invariant Round 2 multi-shell contact-density kernel.
//!
//! Computes eight raw contact counts for one ligand/receptor pose:
//!   0..3: hydrophobic-hydrophobic contacts in surface-distance shells
//!         [-0.5, 0.0), [0.0, 0.6), [0.6, 1.5), [1.5, 3.0] Angstrom
//!   4..7: polar donor-acceptor contacts in the same four shells
//!
//! Surface distance is s = r_ij - (R_i + R_j) using the scorer_v2 calibrated
//! heavy-atom radii supplied by the caller.  Python divides the raw counts by
//! the ligand heavy-atom count to obtain contact densities.
//!
//! Every feature depends only on pairwise distances, so any global proper
//! rigid rotation/translation leaves the output invariant up to floating-point
//! rounding.

use numpy::{PyArray1, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

pub const N_SHELLS: usize = 4;
pub const FEATURE_DIM: usize = 2 * N_SHELLS;
pub const KERNEL_ID: &str = "betelgeuze.rescorer_r2.shell_density/1.0.0";

/// Shell edges (lower inclusive, upper exclusive except the last is inclusive).
pub const SHELL_EDGES: [(f64, f64); N_SHELLS] = [
    (-0.5, 0.0),
    (0.0, 0.6),
    (0.6, 1.5),
    (1.5, 3.0),
];

pub const FLAG_HYDROPHOBIC: i64 = 1 << 0;
pub const FLAG_DONOR: i64 = 1 << 1;
pub const FLAG_ACCEPTOR: i64 = 1 << 2;

#[inline]
fn shell_index(surface: f64) -> Option<usize> {
    if surface < SHELL_EDGES[0].0 || surface > SHELL_EDGES[N_SHELLS - 1].1 {
        return None;
    }
    if surface < SHELL_EDGES[1].0 {
        Some(0)
    } else if surface < SHELL_EDGES[2].0 {
        Some(1)
    } else if surface < SHELL_EDGES[3].0 {
        Some(2)
    } else {
        Some(3)
    }
}

#[inline]
fn has(flags: i64, bit: i64) -> bool {
    (flags & bit) != 0
}

pub fn compute_shell_density_impl(
    lig_coords: &[[f64; 3]],
    lig_radii: &[f64],
    lig_flags: &[i64],
    rec_coords: &[[f64; 3]],
    rec_radii: &[f64],
    rec_flags: &[i64],
) -> Vec<f64> {
    let mut out = [0.0f64; FEATURE_DIM];
    let n_lig = lig_coords.len();
    let n_rec = rec_coords.len();
    for i in 0..n_lig {
        let lc = lig_coords[i];
        let lr = lig_radii[i];
        let lf = lig_flags[i];
        let l_hyd = has(lf, FLAG_HYDROPHOBIC);
        let l_don = has(lf, FLAG_DONOR);
        let l_acc = has(lf, FLAG_ACCEPTOR);
        if !(l_hyd || l_don || l_acc) {
            continue;
        }
        for j in 0..n_rec {
            let rc = rec_coords[j];
            let rr = rec_radii[j];
            let dx = rc[0] - lc[0];
            let dy = rc[1] - lc[1];
            let dz = rc[2] - lc[2];
            let cutoff = lr + rr + SHELL_EDGES[N_SHELLS - 1].1;
            let d2 = dx * dx + dy * dy + dz * dz;
            if d2 > cutoff * cutoff {
                continue;
            }
            let dist = d2.sqrt();
            let surface = dist - (lr + rr);
            let Some(band) = shell_index(surface) else {
                continue;
            };
            let rf = rec_flags[j];
            if l_hyd && has(rf, FLAG_HYDROPHOBIC) {
                out[band] += 1.0;
            }
            let r_don = has(rf, FLAG_DONOR);
            let r_acc = has(rf, FLAG_ACCEPTOR);
            if (l_don && r_acc) || (l_acc && r_don) {
                out[N_SHELLS + band] += 1.0;
            }
        }
    }
    out.to_vec()
}

#[pyfunction]
fn compute_rescorer_r2_shell_features<'py>(
    py: Python<'py>,
    lig_coords: PyReadonlyArray2<'py, f64>,
    lig_radii: PyReadonlyArray1<'py, f64>,
    lig_flags: PyReadonlyArray1<'py, i64>,
    rec_coords: PyReadonlyArray2<'py, f64>,
    rec_radii: PyReadonlyArray1<'py, f64>,
    rec_flags: PyReadonlyArray1<'py, i64>,
) -> PyResult<&'py PyArray1<f64>> {
    let lc_arr = lig_coords.as_array();
    let rc_arr = rec_coords.as_array();
    if lc_arr.ndim() != 2
        || lc_arr.shape()[1] != 3
        || rc_arr.ndim() != 2
        || rc_arr.shape()[1] != 3
    {
        return Err(PyValueError::new_err("coordinates must be (N,3)"));
    }
    let n_lig = lc_arr.shape()[0];
    let n_rec = rc_arr.shape()[0];
    if lig_radii.len() != n_lig
        || lig_flags.len() != n_lig
        || rec_radii.len() != n_rec
        || rec_flags.len() != n_rec
    {
        return Err(PyValueError::new_err("ligand/receptor array length mismatch"));
    }
    let lr_slice = lig_radii.as_slice()?;
    let lf_slice = lig_flags.as_slice()?;
    let rr_slice = rec_radii.as_slice()?;
    let rf_slice = rec_flags.as_slice()?;
    let mut lig_c = Vec::with_capacity(n_lig);
    for i in 0..n_lig {
        lig_c.push([lc_arr[[i, 0]], lc_arr[[i, 1]], lc_arr[[i, 2]]]);
    }
    let mut rec_c = Vec::with_capacity(n_rec);
    for j in 0..n_rec {
        rec_c.push([rc_arr[[j, 0]], rc_arr[[j, 1]], rc_arr[[j, 2]]]);
    }
    let out = compute_shell_density_impl(
        &lig_c, lr_slice, lf_slice, &rec_c, rr_slice, rf_slice,
    );
    Ok(PyArray1::from_vec(py, out))
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(
        compute_rescorer_r2_shell_features,
        module
    )?)?;
    module.add("RESCORER_R2_SHELL_KERNEL_ID", KERNEL_ID)?;
    module.add("RESCORER_R2_SHELL_FEATURE_DIM", FEATURE_DIM)?;
    module.add("RESCORER_R2_SHELL_N_SHELLS", N_SHELLS)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rot_translate(points: &mut [[f64; 3]], angle: f64, shift: [f64; 3]) {
        let c = angle.cos();
        let s = angle.sin();
        let a2 = 0.73 * angle;
        let c2 = a2.cos();
        let s2 = a2.sin();
        for p in points.iter_mut() {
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

    #[test]
    fn shell_features_are_se3_invariant_to_1e10() {
        let base_lig = [
            [0.0, 0.0, 0.0],
            [1.5, 0.2, -0.1],
            [2.7, 1.0, 0.4],
            [0.4, -1.3, 1.2],
        ];
        let base_rec = [
            [3.2, 0.4, -0.3],
            [-2.1, 2.2, 0.5],
            [4.0, -1.5, 0.8],
            [1.0, 3.5, -2.0],
            [5.5, 2.0, 1.5],
        ];
        let lig_radii = [1.70, 1.55, 1.80, 1.47];
        let rec_radii = [1.70, 1.55, 1.90, 1.70, 1.60];
        let lig_flags = [
            FLAG_HYDROPHOBIC,
            FLAG_DONOR,
            FLAG_ACCEPTOR,
            FLAG_HYDROPHOBIC | FLAG_ACCEPTOR,
        ];
        let rec_flags = [
            FLAG_HYDROPHOBIC,
            FLAG_ACCEPTOR,
            FLAG_DONOR,
            FLAG_HYDROPHOBIC,
            FLAG_ACCEPTOR,
        ];
        let base = compute_shell_density_impl(
            &base_lig, &lig_radii, &lig_flags, &base_rec, &rec_radii, &rec_flags,
        );
        let angles = [0.31, 1.17, 2.41, -0.73];
        let shifts = [
            [3.1, -4.2, 7.7],
            [-10.0, 2.5, 0.3],
            [0.01, 0.02, -0.03],
            [5.5, 5.5, 5.5],
        ];
        for k in 0..angles.len() {
            let mut lig = base_lig;
            let mut rec = base_rec;
            rot_translate(&mut lig, angles[k], shifts[k]);
            rot_translate(&mut rec, angles[k], shifts[k]);
            let moved = compute_shell_density_impl(
                &lig, &lig_radii, &lig_flags, &rec, &rec_radii, &rec_flags,
            );
            for (a, b) in base.iter().zip(moved.iter()) {
                assert!((a - b).abs() < 1.0e-10, "{} vs {}", a, b);
            }
        }
    }

    #[test]
    fn shell_boundaries_and_classification_are_exact() {
        let lig = [[0.0, 0.0, 0.0]];
        let rec = [
            [-0.6, 0.0, 0.0], // s = -0.6 -> outside (below -0.5)
            [-0.4 + 2.0, 0.0, 0.0], // s = -0.4 shell0 if radii sum 2.0
            [0.0, 0.0, 0.0], // s = -2.0 outside
            [2.0, 0.0, 0.0], // s = 0.0 shell1
            [2.5, 0.0, 0.0], // s = 0.5 shell1
            [2.7, 0.0, 0.0], // s = 0.7 shell2
            [3.5, 0.0, 0.0], // s = 1.5 shell3
            [5.0, 0.0, 0.0], // s = 3.0 shell3
            [5.1, 0.0, 0.0], // s = 3.1 outside
        ];
        let lig_radii = [1.0];
        let rec_radii = [1.0; 9];
        let lig_flags = [FLAG_HYDROPHOBIC | FLAG_DONOR];
        let rec_flags = [
            FLAG_HYDROPHOBIC,
            FLAG_HYDROPHOBIC,
            FLAG_ACCEPTOR,
            FLAG_ACCEPTOR,
            FLAG_HYDROPHOBIC | FLAG_ACCEPTOR,
            FLAG_HYDROPHOBIC,
            FLAG_ACCEPTOR,
            FLAG_HYDROPHOBIC | FLAG_ACCEPTOR,
            FLAG_HYDROPHOBIC,
        ];
        let out = compute_shell_density_impl(
            &lig, &lig_radii, &lig_flags, &rec, &rec_radii, &rec_flags,
        );
        // hyd: j1 shell0, j4 shell1, j5 shell2, j7 shell3
        assert_eq!(out[0], 1.0);
        assert_eq!(out[1], 1.0);
        assert_eq!(out[2], 1.0);
        assert_eq!(out[3], 1.0);
        // polar: j3 shell1, j4 shell1, j6 shell3, j7 shell3
        assert_eq!(out[4], 0.0);
        assert_eq!(out[5], 2.0);
        assert_eq!(out[6], 0.0);
        assert_eq!(out[7], 2.0);
    }
}
