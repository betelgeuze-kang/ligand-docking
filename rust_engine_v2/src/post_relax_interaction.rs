// 13-12-W2 DSH-W2: CPU post_relax and interaction_refinement native kernels.
// PyO3 + numpy + rayon only; no external physics dependencies.

use numpy::{PyArray1, PyArray2, PyArray3, PyReadonlyArray1, PyReadonlyArray2, PyReadonlyArray3};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use rayon::prelude::*;
use std::collections::BTreeSet;

const MAX_POST_RELAX_CONTACT_PAIRS: usize = 200_000;
const COULOMB_KCAL_ANGSTROM_PER_MOL_E2: f64 = 332.063713299;
const RECEPTOR_CHUNK: usize = 4096;

pub const POST_RELAX_INTERACTION_KERNEL_ID: &str =
    "betelgeuze.engine_v2_post_relax_interaction/1.0.0";

fn copy_rows2(array: PyReadonlyArray2<'_, f64>, name: &str) -> PyResult<Vec<[f64; 3]>> {
    let view = array.as_array();
    if view.ncols() != 3 {
        return Err(PyValueError::new_err(format!("{name} must have shape [N,3]")));
    }
    Ok(view
        .outer_iter()
        .map(|row| [row[0], row[1], row[2]])
        .collect())
}

fn copy_f64(array: PyReadonlyArray1<'_, f64>, name: &str) -> PyResult<Vec<f64>> {
    Ok(array.as_slice()?.to_vec())
}

fn copy_usize(array: PyReadonlyArray1<'_, i64>, name: &str, bound: usize) -> PyResult<Vec<usize>> {
    array
        .as_slice()?
        .iter()
        .map(|value| {
            if *value < 0 || *value as usize >= bound {
                Err(PyValueError::new_err(format!("{name} index out of range")))
            } else {
                Ok(*value as usize)
            }
        })
        .collect()
}

fn copy_plain_usize(array: PyReadonlyArray1<'_, i64>, name: &str) -> PyResult<Vec<usize>> {
    array
        .as_slice()?
        .iter()
        .map(|value| {
            if *value < 0 {
                Err(PyValueError::new_err(format!("{name} index out of range")))
            } else {
                Ok(*value as usize)
            }
        })
        .collect()
}

fn require_finite(values: &[f64], name: &str) -> PyResult<()> {
    if values.iter().any(|value| !value.is_finite()) {
        return Err(PyValueError::new_err(format!("{name} must be finite")));
    }
    Ok(())
}

fn require_finite_rows(rows: &[[f64; 3]], name: &str) -> PyResult<()> {
    if rows
        .iter()
        .flat_map(|row| row.iter().copied())
        .any(|value| !value.is_finite())
    {
        return Err(PyValueError::new_err(format!("{name} must be finite")));
    }
    Ok(())
}

fn det3(a: [f64; 3], b: [f64; 3], c: [f64; 3]) -> f64 {
    a[0] * (b[1] * c[2] - b[2] * c[1])
        - a[1] * (b[0] * c[2] - b[2] * c[0])
        + a[2] * (b[0] * c[1] - b[1] * c[0])
}

fn sub3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

fn norm3(a: [f64; 3]) -> f64 {
    (a[0] * a[0] + a[1] * a[1] + a[2] * a[2]).sqrt()
}

fn dot3(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

fn cross3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

fn rotation_matrix_axis_angle(axis: [f64; 3], angle: f64) -> [[f64; 3]; 3] {
    if angle.abs() <= 1.0e-15 {
        return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]];
    }
    let cosine = angle.cos();
    let sine = angle.sin();
    let one_minus = 1.0 - cosine;
    let x = axis[0];
    let y = axis[1];
    let z = axis[2];
    [
        [
            cosine + one_minus * x * x,
            one_minus * x * y - sine * z,
            one_minus * x * z + sine * y,
        ],
        [
            one_minus * x * y + sine * z,
            cosine + one_minus * y * y,
            one_minus * y * z - sine * x,
        ],
        [
            one_minus * x * z - sine * y,
            one_minus * y * z + sine * x,
            cosine + one_minus * z * z,
        ],
    ]
}

fn rotation_matrix_from_vector(vector: [f64; 3]) -> [[f64; 3]; 3] {
    let angle = norm3(vector);
    if angle <= 1.0e-15 {
        return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]];
    }
    let axis = [vector[0] / angle, vector[1] / angle, vector[2] / angle];
    rotation_matrix_axis_angle(axis, angle)
}

#[pyfunction]
fn post_relax_nonbonded_pair_template<'py>(
    py: Python<'py>,
    atom_count: usize,
    blocked_i: PyReadonlyArray1<'py, i64>,
    blocked_j: PyReadonlyArray1<'py, i64>,
    radii: PyReadonlyArray1<'py, f64>,
) -> PyResult<(
    &'py PyArray1<i64>,
    &'py PyArray1<i64>,
    &'py PyArray1<f64>,
)> {
    let radii = copy_f64(radii, "radii")?;
    require_finite(&radii, "radii")?;
    if radii.len() != atom_count {
        return Err(PyValueError::new_err("radii length mismatch"));
    }
    let bi = blocked_i.as_slice()?;
    let bj = blocked_j.as_slice()?;
    if bi.len() != bj.len() {
        return Err(PyValueError::new_err("blocked pair length mismatch"));
    }
    let mut blocked: BTreeSet<(usize, usize)> = BTreeSet::new();
    for (left, right) in bi.iter().zip(bj.iter()) {
        if *left < 0 || *right < 0 || *left as usize >= atom_count || *right as usize >= atom_count {
            return Err(PyValueError::new_err("blocked pair index out of range"));
        }
        let a = *left as usize;
        let b = *right as usize;
        blocked.insert(if a <= b { (a, b) } else { (b, a) });
    }
    let rows: Vec<(Vec<i64>, Vec<i64>, Vec<f64>)> = (0..atom_count)
        .into_par_iter()
        .map(|i| {
            let mut pi = Vec::new();
            let mut pj = Vec::new();
            let mut sum = Vec::new();
            for j in (i + 1)..atom_count {
                if blocked.contains(&(i, j)) {
                    continue;
                }
                pi.push(i as i64);
                pj.push(j as i64);
                sum.push(radii[i] + radii[j]);
            }
            (pi, pj, sum)
        })
        .collect();
    let mut pair_i = Vec::new();
    let mut pair_j = Vec::new();
    let mut vdw_sum = Vec::new();
    for (mut pi, mut pj, mut ps) in rows {
        pair_i.append(&mut pi);
        pair_j.append(&mut pj);
        vdw_sum.append(&mut ps);
    }
    Ok((
        PyArray1::from_vec(py, pair_i),
        PyArray1::from_vec(py, pair_j),
        PyArray1::from_vec(py, vdw_sum),
    ))
}

#[pyfunction]
fn post_relax_geometry_arrays<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    bond_i: PyReadonlyArray1<'py, i64>,
    bond_j: PyReadonlyArray1<'py, i64>,
    angle_i: PyReadonlyArray1<'py, i64>,
    angle_center: PyReadonlyArray1<'py, i64>,
    angle_k: PyReadonlyArray1<'py, i64>,
    chiral_center: PyReadonlyArray1<'py, i64>,
    chiral_n0: PyReadonlyArray1<'py, i64>,
    chiral_n1: PyReadonlyArray1<'py, i64>,
    chiral_n2: PyReadonlyArray1<'py, i64>,
    planar_center: PyReadonlyArray1<'py, i64>,
    planar_n0: PyReadonlyArray1<'py, i64>,
    planar_n1: PyReadonlyArray1<'py, i64>,
    planar_n2: PyReadonlyArray1<'py, i64>,
    nb_i: PyReadonlyArray1<'py, i64>,
    nb_j: PyReadonlyArray1<'py, i64>,
) -> PyResult<(
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
    &'py PyArray1<f64>,
)> {
    let coords = copy_rows2(coordinates, "coordinates")?;
    let n = coords.len();
    let bi = copy_usize(bond_i, "bond_i", n)?;
    let bj = copy_usize(bond_j, "bond_j", n)?;
    if bi.len() != bj.len() {
        return Err(PyValueError::new_err("bond array length mismatch"));
    }
    let ai = copy_usize(angle_i, "angle_i", n)?;
    let ac = copy_usize(angle_center, "angle_center", n)?;
    let ak = copy_usize(angle_k, "angle_k", n)?;
    if !(ai.len() == ac.len() && ac.len() == ak.len()) {
        return Err(PyValueError::new_err("angle array length mismatch"));
    }
    let cc = copy_usize(chiral_center, "chiral_center", n)?;
    let cn0 = copy_usize(chiral_n0, "chiral_n0", n)?;
    let cn1 = copy_usize(chiral_n1, "chiral_n1", n)?;
    let cn2 = copy_usize(chiral_n2, "chiral_n2", n)?;
    if !(cc.len() == cn0.len() && cn0.len() == cn1.len() && cn1.len() == cn2.len()) {
        return Err(PyValueError::new_err("chiral array length mismatch"));
    }
    let pc = copy_usize(planar_center, "planar_center", n)?;
    let pn0 = copy_usize(planar_n0, "planar_n0", n)?;
    let pn1 = copy_usize(planar_n1, "planar_n1", n)?;
    let pn2 = copy_usize(planar_n2, "planar_n2", n)?;
    if !(pc.len() == pn0.len() && pn0.len() == pn1.len() && pn1.len() == pn2.len()) {
        return Err(PyValueError::new_err("planar array length mismatch"));
    }
    let ni = copy_usize(nb_i, "nb_i", n)?;
    let nj = copy_usize(nb_j, "nb_j", n)?;
    if ni.len() != nj.len() {
        return Err(PyValueError::new_err("nonbonded array length mismatch"));
    }
    let bond_lengths: Vec<f64> = (0..bi.len())
        .into_par_iter()
        .map(|idx| norm3(sub3(coords[bi[idx]], coords[bj[idx]])))
        .collect();
    let angle_thetas: Vec<f64> = (0..ai.len())
        .into_par_iter()
        .map(|idx| {
            let va = sub3(coords[ai[idx]], coords[ac[idx]]);
            let vb = sub3(coords[ak[idx]], coords[ac[idx]]);
            let na = norm3(va);
            let nb = norm3(vb);
            if na <= 1.0e-12 || nb <= 1.0e-12 {
                f64::NAN
            } else {
                let mut cosine = dot3(va, vb) / (na * nb);
                if cosine > 1.0 {
                    cosine = 1.0;
                } else if cosine < -1.0 {
                    cosine = -1.0;
                }
                cosine.acos()
            }
        })
        .collect();
    let chiral_volumes: Vec<f64> = (0..cc.len())
        .into_par_iter()
        .map(|idx| {
            let c = coords[cc[idx]];
            det3(
                sub3(coords[cn0[idx]], c),
                sub3(coords[cn1[idx]], c),
                sub3(coords[cn2[idx]], c),
            )
        })
        .collect();
    let planar_volumes: Vec<f64> = (0..pc.len())
        .into_par_iter()
        .map(|idx| {
            let c = coords[pc[idx]];
            det3(
                sub3(coords[pn0[idx]], c),
                sub3(coords[pn1[idx]], c),
                sub3(coords[pn2[idx]], c),
            )
        })
        .collect();
    let nb_distances: Vec<f64> = (0..ni.len())
        .into_par_iter()
        .map(|idx| norm3(sub3(coords[ni[idx]], coords[nj[idx]])))
        .collect();
    Ok((
        PyArray1::from_vec(py, bond_lengths),
        PyArray1::from_vec(py, angle_thetas),
        PyArray1::from_vec(py, chiral_volumes),
        PyArray1::from_vec(py, planar_volumes),
        PyArray1::from_vec(py, nb_distances),
    ))
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn post_relax_strict_gate(
    candidate: PyReadonlyArray2<'_, f64>,
    bond_i: PyReadonlyArray1<'_, i64>,
    bond_j: PyReadonlyArray1<'_, i64>,
    bond_length: PyReadonlyArray1<'_, f64>,
    angle_i: PyReadonlyArray1<'_, i64>,
    angle_center: PyReadonlyArray1<'_, i64>,
    angle_k: PyReadonlyArray1<'_, i64>,
    angle_theta: PyReadonlyArray1<'_, f64>,
    chiral_center: PyReadonlyArray1<'_, i64>,
    chiral_n0: PyReadonlyArray1<'_, i64>,
    chiral_n1: PyReadonlyArray1<'_, i64>,
    chiral_n2: PyReadonlyArray1<'_, i64>,
    chiral_sign: PyReadonlyArray1<'_, i64>,
    chiral_abs_volume: PyReadonlyArray1<'_, f64>,
    planar_center: PyReadonlyArray1<'_, i64>,
    planar_n0: PyReadonlyArray1<'_, i64>,
    planar_n1: PyReadonlyArray1<'_, i64>,
    planar_n2: PyReadonlyArray1<'_, i64>,
    planar_abs_volume: PyReadonlyArray1<'_, f64>,
    nb_i: PyReadonlyArray1<'_, i64>,
    nb_j: PyReadonlyArray1<'_, i64>,
    nb_original_distance: PyReadonlyArray1<'_, f64>,
    nb_vdw_sum: PyReadonlyArray1<'_, f64>,
    bond_tolerance: f64,
    angle_tolerance_degrees: f64,
    steric_scale: f64,
) -> PyResult<(String, f64, f64)> {
    let coords = copy_rows2(candidate, "candidate_coordinates")?;
    let n = coords.len();
    let bi = copy_usize(bond_i, "bond_i", n)?;
    let bj = copy_usize(bond_j, "bond_j", n)?;
    let bl = copy_f64(bond_length, "bond_length")?;
    if !(bi.len() == bj.len() && bi.len() == bl.len()) {
        return Err(PyValueError::new_err("bond array length mismatch"));
    }
    let ai = copy_usize(angle_i, "angle_i", n)?;
    let ac = copy_usize(angle_center, "angle_center", n)?;
    let ak = copy_usize(angle_k, "angle_k", n)?;
    let at = copy_f64(angle_theta, "angle_theta")?;
    if !(ai.len() == ac.len() && ac.len() == ak.len() && ak.len() == at.len()) {
        return Err(PyValueError::new_err("angle array length mismatch"));
    }
    let cc = copy_usize(chiral_center, "chiral_center", n)?;
    let cn0 = copy_usize(chiral_n0, "chiral_n0", n)?;
    let cn1 = copy_usize(chiral_n1, "chiral_n1", n)?;
    let cn2 = copy_usize(chiral_n2, "chiral_n2", n)?;
    let cs = copy_plain_usize(chiral_sign, "chiral_sign")?;
    let cav = copy_f64(chiral_abs_volume, "chiral_abs_volume")?;
    if !(cc.len() == cn0.len()
        && cn0.len() == cn1.len()
        && cn1.len() == cn2.len()
        && cn2.len() == cs.len()
        && cs.len() == cav.len())
    {
        return Err(PyValueError::new_err("chiral array length mismatch"));
    }
    let pc = copy_usize(planar_center, "planar_center", n)?;
    let pn0 = copy_usize(planar_n0, "planar_n0", n)?;
    let pn1 = copy_usize(planar_n1, "planar_n1", n)?;
    let pn2 = copy_usize(planar_n2, "planar_n2", n)?;
    let pav = copy_f64(planar_abs_volume, "planar_abs_volume")?;
    if !(pc.len() == pn0.len()
        && pn0.len() == pn1.len()
        && pn1.len() == pn2.len()
        && pn2.len() == pav.len())
    {
        return Err(PyValueError::new_err("planar array length mismatch"));
    }
    let ni = copy_usize(nb_i, "nb_i", n)?;
    let nj = copy_usize(nb_j, "nb_j", n)?;
    let nod = copy_f64(nb_original_distance, "nb_original_distance")?;
    let nvdw = copy_f64(nb_vdw_sum, "nb_vdw_sum")?;
    if !(ni.len() == nj.len() && ni.len() == nod.len() && ni.len() == nvdw.len()) {
        return Err(PyValueError::new_err("nonbonded array length mismatch"));
    }
    let mut max_bond_deviation = 0.0f64;
    for idx in 0..bi.len() {
        let distance = norm3(sub3(coords[bi[idx]], coords[bj[idx]]));
        let deviation = (distance - bl[idx]).abs();
        if deviation > max_bond_deviation {
            max_bond_deviation = deviation;
        }
        let allowed = bond_tolerance.max(0.01 * bl[idx]);
        if deviation > allowed {
            return Ok(("bond_length_violation".to_string(), max_bond_deviation, f64::NAN));
        }
    }
    let angle_tolerance_rad = angle_tolerance_degrees.to_radians();
    let mut max_angle_deviation_degrees = 0.0f64;
    for idx in 0..ai.len() {
        let va = sub3(coords[ai[idx]], coords[ac[idx]]);
        let vb = sub3(coords[ak[idx]], coords[ac[idx]]);
        let na = norm3(va);
        let nb = norm3(vb);
        if na <= 1.0e-12 || nb <= 1.0e-12 {
            return Ok(("degenerate_bond_angle".to_string(), max_bond_deviation, f64::NAN));
        }
        let mut cosine = dot3(va, vb) / (na * nb);
        if cosine > 1.0 {
            cosine = 1.0;
        } else if cosine < -1.0 {
            cosine = -1.0;
        }
        let theta = cosine.acos();
        let deviation = (theta - at[idx]).abs();
        let dev_deg = deviation.to_degrees();
        if dev_deg > max_angle_deviation_degrees {
            max_angle_deviation_degrees = dev_deg;
        }
        let allowed = angle_tolerance_rad.max(0.01 * at[idx]);
        if deviation > allowed {
            return Ok(("bond_angle_violation".to_string(), max_bond_deviation, max_angle_deviation_degrees));
        }
    }
    for idx in 0..cc.len() {
        let c = coords[cc[idx]];
        let volume = det3(
            sub3(coords[cn0[idx]], c),
            sub3(coords[cn1[idx]], c),
            sub3(coords[cn2[idx]], c),
        );
        let sign = if volume > 0.0 {
            0usize
        } else if volume < 0.0 {
            1usize
        } else {
            2usize
        };
        let observed_sign = match sign {
            0 => 1i64,
            1 => -1i64,
            _ => 0i64,
        };
        if observed_sign != cs[idx] as i64 || volume.abs() < 0.25 * cav[idx] {
            return Ok(("chirality_violation".to_string(), max_bond_deviation, max_angle_deviation_degrees));
        }
    }
    for idx in 0..pc.len() {
        let c = coords[pc[idx]];
        let volume = det3(
            sub3(coords[pn0[idx]], c),
            sub3(coords[pn1[idx]], c),
            sub3(coords[pn2[idx]], c),
        )
        .abs();
        let allowed = 0.20f64.max(2.0 * pav[idx] + 0.05);
        if volume > allowed {
            return Ok(("planarity_violation".to_string(), max_bond_deviation, max_angle_deviation_degrees));
        }
    }
    for idx in 0..ni.len() {
        let distance = norm3(sub3(coords[ni[idx]], coords[nj[idx]]));
        let threshold = steric_scale * nvdw[idx];
        let floor = if nod[idx] >= threshold {
            threshold
        } else {
            threshold.min(nod[idx] - 0.05 * nvdw[idx])
        };
        if distance < floor {
            return Ok(("steric_clash_violation".to_string(), max_bond_deviation, max_angle_deviation_degrees));
        }
    }
    Ok(("ok".to_string(), max_bond_deviation, max_angle_deviation_degrees))
}

#[pyfunction]
fn post_relax_contact_vdw_proxy<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
) -> PyResult<(f64, &'py PyArray2<f64>)> {
    let coords = copy_rows2(coordinates, "coordinates")?;
    let mut receptor = copy_rows2(receptor_coordinates, "receptor_coordinates")?;
    require_finite_rows(&coords, "coordinates")?;
    require_finite_rows(&receptor, "receptor_coordinates")?;
    let lr = copy_f64(ligand_radii, "ligand_radii")?;
    let mut rr = copy_f64(receptor_radii, "receptor_radii")?;
    require_finite(&lr, "ligand_radii")?;
    require_finite(&rr, "receptor_radii")?;
    let nl = coords.len();
    let nr = receptor.len();
    if lr.len() != nl || rr.len() != nr {
        return Err(PyValueError::new_err("radius array length mismatch"));
    }
    let mut gradient = vec![[0.0f64; 3]; nl];
    if nl == 0 || nr == 0 {
        let flat: Vec<f64> = gradient.iter().flat_map(|row| row.iter().copied()).collect();
        let arr2 = PyArray1::from_vec(py, flat).reshape([nl, 3])?;
        return Ok((0.0, arr2));
    }
    if nl.saturating_mul(nr) > MAX_POST_RELAX_CONTACT_PAIRS {
        let cap = (MAX_POST_RELAX_CONTACT_PAIRS / nl.max(1)).max(1);
        let mut centroid = [0.0f64; 3];
        for row in &coords {
            centroid[0] += row[0];
            centroid[1] += row[1];
            centroid[2] += row[2];
        }
        centroid[0] /= nl as f64;
        centroid[1] /= nl as f64;
        centroid[2] /= nl as f64;
        let mut order: Vec<(f64, usize)> = receptor
            .iter()
            .enumerate()
            .map(|(idx, row)| {
                let dx = row[0] - centroid[0];
                let dy = row[1] - centroid[1];
                let dz = row[2] - centroid[2];
                (dx * dx + dy * dy + dz * dz, idx)
            })
            .collect();
        order.sort_by(|a, b| {
            a.0.partial_cmp(&b.0)
                .unwrap_or(std::cmp::Ordering::Equal)
                .then_with(|| a.1.cmp(&b.1))
        });
        let selected: Vec<usize> = order.into_iter().take(cap).map(|(_, idx)| idx).collect();
        receptor = selected.iter().map(|idx| receptor[*idx]).collect();
        rr = selected.iter().map(|idx| rr[*idx]).collect();
    }
    let nr2 = receptor.len();
    let mut repulsion_energy = 0.0f64;
    let mut attraction_energy = 0.0f64;
    for i in 0..nl {
        let mut coeff_rep = vec![0.0f64; nr2];
        for j in 0..nr2 {
            let dx = coords[i][0] - receptor[j][0];
            let dy = coords[i][1] - receptor[j][1];
            let dz = coords[i][2] - receptor[j][2];
            let dist_sq = dx * dx + dy * dy + dz * dz;
            let sigma = lr[i] + rr[j];
            let soft_r2 = dist_sq + 0.25 * 0.25;
            let soft_r = soft_r2.sqrt();
            let overlap = (sigma - soft_r).max(0.0);
            repulsion_energy += 0.5 * (overlap * overlap);
            if overlap > 0.0 {
                let coeff = -overlap / soft_r.max(1.0e-12);
                coeff_rep[j] = coeff;
                gradient[i][0] += coeff * dx;
                gradient[i][1] += coeff * dy;
                gradient[i][2] += coeff * dz;
            }
        }
        let _ = coeff_rep;
        for j in 0..nr2 {
            let dx = coords[i][0] - receptor[j][0];
            let dy = coords[i][1] - receptor[j][1];
            let dz = coords[i][2] - receptor[j][2];
            let dist_sq = dx * dx + dy * dy + dz * dz;
            let sigma = lr[i] + rr[j];
            let attraction_scale = 0.85 * sigma;
            let attention_scale_squared = attraction_scale * attraction_scale;
            let denom = attention_scale_squared.max(1.0e-6);
            let exponent = (-dist_sq / (2.0 * denom)).exp();
            attraction_energy += -0.01 * exponent;
            let coeff = 0.01 * exponent / denom;
            gradient[i][0] += coeff * dx;
            gradient[i][1] += coeff * dy;
            gradient[i][2] += coeff * dz;
        }
    }
    let energy = repulsion_energy + attraction_energy;
    if !energy.is_finite()
        || gradient
            .iter()
            .flat_map(|row| row.iter().copied())
            .any(|value| !value.is_finite())
    {
        return Err(PyValueError::new_err("non-finite contact/vdw proxy energy or gradient"));
    }
    let flat: Vec<f64> = gradient.iter().flat_map(|row| row.iter().copied()).collect();
    let arr2 = PyArray1::from_vec(py, flat).reshape([nl, 3])?;
    Ok((energy, arr2))
}

#[pyfunction]
fn post_relax_gb_energy_gradient<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    charges: PyReadonlyArray1<'py, f64>,
    radii: PyReadonlyArray1<'py, f64>,
    solute_dielectric: f64,
    solvent_dielectric: f64,
    minimum_pair_distance_angstrom: f64,
) -> PyResult<(f64, &'py PyArray2<f64>)> {
    let coords = copy_rows2(coordinates, "coordinates")?;
    require_finite_rows(&coords, "coordinates")?;
    let n = coords.len();
    let q = copy_f64(charges, "charges")?;
    let r = copy_f64(radii, "radii")?;
    require_finite(&q, "charges")?;
    require_finite(&r, "radii")?;
    if q.len() != n || r.len() != n {
        return Err(PyValueError::new_err("charge/radius length mismatch"));
    }
    if !solute_dielectric.is_finite()
        || solute_dielectric <= 0.0
        || !solvent_dielectric.is_finite()
        || solvent_dielectric <= 0.0
        || !minimum_pair_distance_angstrom.is_finite()
        || minimum_pair_distance_angstrom <= 0.0
    {
        return Err(PyValueError::new_err("invalid dielectric or minimum distance"));
    }
    if r.iter().any(|value| *value <= 0.0) {
        return Err(PyValueError::new_err("radii must be strictly positive"));
    }
    let dielectric_factor = (1.0 / solute_dielectric) - (1.0 / solvent_dielectric);
    let coefficient = -0.5 * COULOMB_KCAL_ANGSTROM_PER_MOL_E2 * dielectric_factor;
    let mut self_sum = 0.0f64;
    for i in 0..n {
        self_sum += (q[i] * q[i]) / r[i];
    }
    let self_energy = coefficient * self_sum;
    let mut forces = vec![[0.0f64; 3]; n];
    let mut pair_values_sum = 0.0f64;
    let min_sq = minimum_pair_distance_angstrom * minimum_pair_distance_angstrom;
    for i in 0..n {
        for j in (i + 1)..n {
            let dx = coords[i][0] - coords[j][0];
            let dy = coords[i][1] - coords[j][1];
            let dz = coords[i][2] - coords[j][2];
            let dist_sq = dx * dx + dy * dy + dz * dz;
            if dist_sq < min_sq {
                return Err(PyValueError::new_err(
                    "pair distance is below minimum_pair_distance_angstrom",
                ));
            }
            let rp = r[i] * r[j];
            let exp_term = (-dist_sq / (4.0 * rp)).exp();
            let pair_function_squared = dist_sq + rp * exp_term;
            if pair_function_squared <= 0.0 {
                return Err(PyValueError::new_err("degenerate GB pair function"));
            }
            let pair_function = pair_function_squared.sqrt();
            let qp = q[i] * q[j];
            pair_values_sum += 2.0 * qp / pair_function;
            let factor =
                coefficient * 2.0 * qp * (1.0 - 0.25 * exp_term)
                    / (pair_function_squared * pair_function);
            let force = [factor * dx, factor * dy, factor * dz];
            forces[i][0] += force[0];
            forces[i][1] += force[1];
            forces[i][2] += force[2];
            forces[j][0] -= force[0];
            forces[j][1] -= force[1];
            forces[j][2] -= force[2];
        }
    }
    let pair_energy = coefficient * pair_values_sum;
    let energy = self_energy + pair_energy;
    if !energy.is_finite() || forces.iter().flat_map(|row| row.iter().copied()).any(|v| !v.is_finite()) {
        return Err(PyValueError::new_err("non-finite GB energy or forces"));
    }
    // Python _gb_term returns gradient = -forces.
    let mut gradient = vec![0.0f64; n * 3];
    for i in 0..n {
        gradient[i * 3] = -forces[i][0];
        gradient[i * 3 + 1] = -forces[i][1];
        gradient[i * 3 + 2] = -forces[i][2];
    }
    let arr2 = PyArray1::from_vec(py, gradient).reshape([n, 3])?;
    Ok((energy, arr2))
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn post_relax_apply_internal_step<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    direction: PyReadonlyArray1<'py, f64>,
    step_scale: f64,
    pivot: PyReadonlyArray1<'py, f64>,
    rotation_lever: f64,
    torsion_levers: PyReadonlyArray1<'py, f64>,
    moving_indices: PyReadonlyArray2<'py, i64>,
    moving_mask: PyReadonlyArray2<'py, f64>,
    atom_i: PyReadonlyArray1<'py, i64>,
    atom_j: PyReadonlyArray1<'py, i64>,
) -> PyResult<&'py PyArray2<f64>> {
    let coords = copy_rows2(coordinates, "coordinates")?;
    let n = coords.len();
    let dir = copy_f64(direction, "direction")?;
    let piv = copy_f64(pivot, "pivot")?;
    if piv.len() != 3 {
        return Err(PyValueError::new_err("pivot must have length 3"));
    }
    let levers = copy_f64(torsion_levers, "torsion_levers")?;
    let n_torsions = levers.len();
    if dir.len() != 6 + n_torsions {
        return Err(PyValueError::new_err("direction length mismatch"));
    }
    let ai = copy_usize(atom_i, "atom_i", n)?;
    let aj = copy_usize(atom_j, "atom_j", n)?;
    if ai.len() != n_torsions || aj.len() != n_torsions {
        return Err(PyValueError::new_err("atom_i/atom_j length mismatch"));
    }
    let mi_view = moving_indices.as_array();
    let mm_view = moving_mask.as_array();
    if mi_view.nrows() != n_torsions || mm_view.nrows() != n_torsions || mi_view.ncols() != mm_view.ncols() {
        return Err(PyValueError::new_err("moving batch shape mismatch"));
    }
    let q_step: Vec<f64> = dir.iter().map(|v| *v * step_scale).collect();
    let translation = [q_step[0], q_step[1], q_step[2]];
    let rotation_vector = [
        q_step[3] / rotation_lever.max(1.0e-12),
        q_step[4] / rotation_lever.max(1.0e-12),
        q_step[5] / rotation_lever.max(1.0e-12),
    ];
    let mut updated = if norm3(rotation_vector) > 1.0e-15 {
        let r = rotation_matrix_from_vector(rotation_vector);
        coords
            .iter()
            .map(|p| {
                let rel = [p[0] - piv[0], p[1] - piv[1], p[2] - piv[2]];
                [
                    r[0][0] * rel[0] + r[0][1] * rel[1] + r[0][2] * rel[2] + piv[0],
                    r[1][0] * rel[0] + r[1][1] * rel[1] + r[1][2] * rel[2] + piv[1],
                    r[2][0] * rel[0] + r[2][1] * rel[1] + r[2][2] * rel[2] + piv[2],
                ]
            })
            .collect()
    } else {
        coords.clone()
    };
    if translation[0] != 0.0 || translation[1] != 0.0 || translation[2] != 0.0 {
        for point in updated.iter_mut() {
            point[0] += translation[0];
            point[1] += translation[1];
            point[2] += translation[2];
        }
    }
    for t in 0..n_torsions {
        let angle = q_step[6 + t] / levers[t].max(1.0e-12);
        if angle.abs() <= 1.0e-15 {
            continue;
        }
        let origin = updated[ai[t]];
        let axis_vec = sub3(updated[aj[t]], origin);
        let axis_norm = norm3(axis_vec);
        if axis_norm <= 1.0e-12 {
            continue;
        }
        let axis = [axis_vec[0] / axis_norm, axis_vec[1] / axis_norm, axis_vec[2] / axis_norm];
        let rot = rotation_matrix_axis_angle(axis, angle);
        let mut targets: Vec<usize> = Vec::new();
        for col in 0..mi_view.ncols() {
            if mm_view[[t, col]] <= 0.5 {
                continue;
            }
            let raw = mi_view[[t, col]];
            if raw >= 0 && (raw as usize) < n {
                targets.push(raw as usize);
            }
        }
        if targets.is_empty() {
            continue;
        }
        let mut new_points: Vec<(usize, [f64; 3])> = Vec::with_capacity(targets.len());
        for idx in targets {
            let rel = sub3(updated[idx], origin);
            let rotated = [
                rot[0][0] * rel[0] + rot[0][1] * rel[1] + rot[0][2] * rel[2] + origin[0],
                rot[1][0] * rel[0] + rot[1][1] * rel[1] + rot[1][2] * rel[2] + origin[1],
                rot[2][0] * rel[0] + rot[2][1] * rel[1] + rot[2][2] * rel[2] + origin[2],
            ];
            new_points.push((idx, rotated));
        }
        for (idx, point) in new_points {
            updated[idx] = point;
        }
    }
    let flat: Vec<f64> = updated.iter().flat_map(|row| row.iter().copied()).collect();
    let arr2 = PyArray1::from_vec(py, flat).reshape([n, 3])?;
    Ok(arr2)
}

fn read_chunked_pair_data(
    ligand_coords: PyReadonlyArray2<'_, f64>,
    ligand_radii: PyReadonlyArray1<'_, f64>,
    receptor_coords: PyReadonlyArray2<'_, f64>,
    receptor_radii: PyReadonlyArray1<'_, f64>,
) -> PyResult<(Vec<[f64; 3]>, Vec<f64>, Vec<[f64; 3]>, Vec<f64>)> {
    let lc = copy_rows2(ligand_coords, "ligand_coordinates")?;
    let rc = copy_rows2(receptor_coords, "receptor_coordinates")?;
    let lr = copy_f64(ligand_radii, "ligand_radii")?;
    let rr = copy_f64(receptor_radii, "receptor_radii")?;
    require_finite_rows(&lc, "ligand_coordinates")?;
    require_finite_rows(&rc, "receptor_coordinates")?;
    require_finite(&lr, "ligand_radii")?;
    require_finite(&rr, "receptor_radii")?;
    if lc.len() != lr.len() || rc.len() != rr.len() {
        return Err(PyValueError::new_err("radius array length mismatch"));
    }
    Ok((lc, lr, rc, rr))
}

#[pyfunction]
fn interaction_penalty_direction<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    overlap_scale: f64,
    epsilon_angstrom: f64,
) -> PyResult<(f64, &'py PyArray1<f64>)> {
    let (lc, lr, rc, rr) =
        read_chunked_pair_data(ligand_coordinates, ligand_radii, receptor_coordinates, receptor_radii)?;
    if !overlap_scale.is_finite() || overlap_scale <= 0.0 || !epsilon_angstrom.is_finite() || epsilon_angstrom <= 0.0 {
        return Err(PyValueError::new_err("overlap_scale/epsilon must be positive"));
    }
    let mut penalty = 0.0f64;
    let mut direction = [0.0f64; 3];
    let mut start = 0usize;
    while start < rc.len() {
        let stop = (start + RECEPTOR_CHUNK).min(rc.len());
        let mut chunk_penalty = 0.0f64;
        let mut chunk_dir = [0.0f64; 3];
        for i in 0..lc.len() {
            for j in start..stop {
                let dx = lc[i][0] - rc[j][0];
                let dy = lc[i][1] - rc[j][1];
                let dz = lc[i][2] - rc[j][2];
                let mut distance = (dx * dx + dy * dy + dz * dz).sqrt();
                if distance < epsilon_angstrom {
                    distance = epsilon_angstrom;
                }
                let cutoff = overlap_scale * (lr[i] + rr[j]);
                let penetration = (cutoff - distance).max(0.0);
                chunk_penalty += penetration.powi(4);
                if penetration > 0.0 {
                    let force = penetration.powi(3) / distance;
                    chunk_dir[0] += force * dx;
                    chunk_dir[1] += force * dy;
                    chunk_dir[2] += force * dz;
                }
            }
        }
        penalty += chunk_penalty;
        direction[0] += chunk_dir[0];
        direction[1] += chunk_dir[1];
        direction[2] += chunk_dir[2];
        start = stop;
    }
    Ok((
        penalty,
        PyArray1::from_vec(py, direction.to_vec()),
    ))
}

#[pyfunction]
fn interaction_max_penetration_direction<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    overlap_scale: f64,
    epsilon_angstrom: f64,
) -> PyResult<&'py PyArray1<f64>> {
    let (lc, lr, rc, rr) =
        read_chunked_pair_data(ligand_coordinates, ligand_radii, receptor_coordinates, receptor_radii)?;
    if !overlap_scale.is_finite() || overlap_scale <= 0.0 || !epsilon_angstrom.is_finite() || epsilon_angstrom <= 0.0 {
        return Err(PyValueError::new_err("overlap_scale/epsilon must be positive"));
    }
    let mut best_penetration = -1.0f64;
    let mut best_ligand_index = 0usize;
    let mut best_receptor_index = 0usize;
    let mut best_delta = [0.0f64; 3];
    let mut best_distance = epsilon_angstrom;
    let mut start = 0usize;
    while start < rc.len() {
        let stop = (start + RECEPTOR_CHUNK).min(rc.len());
        let receptor_count = stop - start;
        let mut chunk_best = -1.0f64;
        let mut chunk_lig = 0usize;
        let mut chunk_rec = 0usize;
        let mut chunk_delta = [0.0f64; 3];
        let mut chunk_distance = epsilon_angstrom;
        for i in 0..lc.len() {
            for j in start..stop {
                let dx = lc[i][0] - rc[j][0];
                let dy = lc[i][1] - rc[j][1];
                let dz = lc[i][2] - rc[j][2];
                let mut distance = (dx * dx + dy * dy + dz * dz).sqrt();
                if distance < epsilon_angstrom {
                    distance = epsilon_angstrom;
                }
                let cutoff = overlap_scale * (lr[i] + rr[j]);
                let penetration = (cutoff - distance).max(0.0);
                let receptor_local = j - start;
                let flat_index = i * receptor_count + receptor_local;
                let best_flat = chunk_lig * receptor_count + chunk_rec;
                if chunk_best < 0.0 || penetration > chunk_best || (penetration == chunk_best && flat_index < best_flat) {
                    chunk_best = penetration;
                    chunk_lig = i;
                    chunk_rec = receptor_local;
                    chunk_delta = [dx, dy, dz];
                    chunk_distance = distance;
                }
            }
        }
        let observed = chunk_best;
        let receptor_index = start + chunk_rec;
        if observed > best_penetration
            || (observed == best_penetration
                && (chunk_lig, receptor_index) < (best_ligand_index, best_receptor_index))
        {
            best_penetration = observed;
            best_ligand_index = chunk_lig;
            best_receptor_index = receptor_index;
            best_delta = chunk_delta;
            best_distance = chunk_distance;
        }
        start = stop;
    }
    if best_penetration <= 0.0 {
        return Ok(PyArray1::from_vec(py, vec![0.0, 0.0, 0.0]));
    }
    let norm = norm3(best_delta);
    let mut direction = [0.0f64; 3];
    if norm > epsilon_angstrom {
        direction = [
            best_delta[0] / best_distance,
            best_delta[1] / best_distance,
            best_delta[2] / best_distance,
        ];
    } else {
        let signed_axis = (best_ligand_index * 131 + best_receptor_index) % 6;
        let axis = signed_axis / 2;
        direction[axis] = if signed_axis % 2 == 0 { 1.0 } else { -1.0 };
    }
    Ok(PyArray1::from_vec(py, direction.to_vec()))
}

#[pyfunction]
fn interaction_rotation_torque<'py>(
    py: Python<'py>,
    ligand_coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    overlap_scale: f64,
    epsilon_angstrom: f64,
) -> PyResult<&'py PyArray1<f64>> {
    let (lc, lr, rc, rr) =
        read_chunked_pair_data(ligand_coordinates, ligand_radii, receptor_coordinates, receptor_radii)?;
    if !overlap_scale.is_finite() || overlap_scale <= 0.0 || !epsilon_angstrom.is_finite() || epsilon_angstrom <= 0.0 {
        return Err(PyValueError::new_err("overlap_scale/epsilon must be positive"));
    }
    let nl = lc.len();
    let mut centroid = [0.0f64; 3];
    for row in &lc {
        centroid[0] += row[0];
        centroid[1] += row[1];
        centroid[2] += row[2];
    }
    if nl > 0 {
        centroid[0] /= nl as f64;
        centroid[1] /= nl as f64;
        centroid[2] /= nl as f64;
    }
    let levers: Vec<[f64; 3]> = lc.iter().map(|p| sub3(*p, centroid)).collect();
    let mut torque = [0.0f64; 3];
    let mut start = 0usize;
    while start < rc.len() {
        let stop = (start + RECEPTOR_CHUNK).min(rc.len());
        for i in 0..nl {
            for j in start..stop {
                let delta = sub3(lc[i], rc[j]);
                let mut distance = norm3(delta);
                if distance < epsilon_angstrom {
                    distance = epsilon_angstrom;
                }
                let cutoff = overlap_scale * (lr[i] + rr[j]);
                let penetration = (cutoff - distance).max(0.0);
                let scale = penetration.powi(3) / distance;
                let force = [scale * delta[0], scale * delta[1], scale * delta[2]];
                let t = cross3(levers[i], force);
                torque[0] += t[0];
                torque[1] += t[1];
                torque[2] += t[2];
            }
        }
        start = stop;
    }
    Ok(PyArray1::from_vec(py, torque.to_vec()))
}

#[pyfunction]
fn interaction_rotate_about_centroid<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    rotation_vector: PyReadonlyArray1<'py, f64>,
    epsilon_angstrom: f64,
) -> PyResult<&'py PyArray2<f64>> {
    let coords = copy_rows2(coordinates, "coordinates")?;
    let rv = copy_f64(rotation_vector, "rotation_vector")?;
    if rv.len() != 3 {
        return Err(PyValueError::new_err("rotation_vector must have length 3"));
    }
    let n = coords.len();
    let mut centroid = [0.0f64; 3];
    for row in &coords {
        centroid[0] += row[0];
        centroid[1] += row[1];
        centroid[2] += row[2];
    }
    if n > 0 {
        centroid[0] /= n as f64;
        centroid[1] /= n as f64;
        centroid[2] /= n as f64;
    }
    let angle = norm3([rv[0], rv[1], rv[2]]);
    let updated: Vec<[f64; 3]> = if angle <= epsilon_angstrom {
        coords.clone()
    } else {
        let axis = [rv[0] / angle, rv[1] / angle, rv[2] / angle];
        let cosine = angle.cos();
        let sine = angle.sin();
        let one_minus = 1.0 - cosine;
        coords
            .iter()
            .map(|p| {
                let rel = sub3(*p, centroid);
                let cross = cross3(axis, rel);
                let dot = dot3(rel, axis);
                [
                    centroid[0] + rel[0] * cosine + cross[0] * sine + axis[0] * dot * one_minus,
                    centroid[1] + rel[1] * cosine + cross[1] * sine + axis[1] * dot * one_minus,
                    centroid[2] + rel[2] * cosine + cross[2] * sine + axis[2] * dot * one_minus,
                ]
            })
            .collect()
    };
    let flat: Vec<f64> = updated.iter().flat_map(|row| row.iter().copied()).collect();
    let arr2 = PyArray1::from_vec(py, flat).reshape([n, 3])?;
    Ok(arr2)
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(post_relax_nonbonded_pair_template, module)?)?;
    module.add_function(wrap_pyfunction!(post_relax_geometry_arrays, module)?)?;
    module.add_function(wrap_pyfunction!(post_relax_strict_gate, module)?)?;
    module.add_function(wrap_pyfunction!(post_relax_contact_vdw_proxy, module)?)?;
    module.add_function(wrap_pyfunction!(post_relax_gb_energy_gradient, module)?)?;
    module.add_function(wrap_pyfunction!(post_relax_apply_internal_step, module)?)?;
    module.add_function(wrap_pyfunction!(interaction_penalty_direction, module)?)?;
    module.add_function(wrap_pyfunction!(interaction_max_penetration_direction, module)?)?;
    module.add_function(wrap_pyfunction!(interaction_rotation_torque, module)?)?;
    module.add_function(wrap_pyfunction!(interaction_rotate_about_centroid, module)?)?;
    module.add_function(wrap_pyfunction!(post_relax_batch_optimize, module)?)?;
    module.add_function(wrap_pyfunction!(interaction_batch_refine, module)?)?;
    module.add("POST_RELAX_INTERACTION_KERNEL_ID", POST_RELAX_INTERACTION_KERNEL_ID)?;
    Ok(())
}

// ---------------------------------------------------------------------------
// Step 13-15: multi-pose post_relax outer optimization loop (batch, Rayon).
// ---------------------------------------------------------------------------

const POST_RELAX_MAX_ITER_BACKTRACK: usize = 28;

#[derive(Clone)]
struct InternalTopology {
    moving_indices: Vec<Vec<i64>>,
    moving_mask: Vec<Vec<f64>>,
    atom_i: Vec<i64>,
    atom_j: Vec<i64>,
}

fn mean_rows(coords: &[[f64; 3]]) -> [f64; 3] {
    let mut c = [0.0f64; 3];
    for p in coords {
        c[0] += p[0];
        c[1] += p[1];
        c[2] += p[2];
    }
    if !coords.is_empty() {
        let n = coords.len() as f64;
        c[0] /= n;
        c[1] /= n;
        c[2] /= n;
    }
    c
}

fn max_displacement_between(a: &[[f64; 3]], b: &[[f64; 3]]) -> f64 {
    if a.is_empty() {
        return 0.0;
    }
    let mut max_value = 0.0f64;
    for (p, q) in a.iter().zip(b.iter()) {
        let dx = p[0] - q[0];
        let dy = p[1] - q[1];
        let dz = p[2] - q[2];
        let value = (dx * dx + dy * dy + dz * dz).sqrt();
        if value > max_value {
            max_value = value;
        }
    }
    max_value
}

fn rms_displacement_between(a: &[[f64; 3]], b: &[[f64; 3]]) -> f64 {
    if a.is_empty() {
        return 0.0;
    }
    let mut sum = 0.0f64;
    for (p, q) in a.iter().zip(b.iter()) {
        let dx = p[0] - q[0];
        let dy = p[1] - q[1];
        let dz = p[2] - q[2];
        sum += dx * dx + dy * dy + dz * dz;
    }
    (sum / (a.len() as f64)).sqrt()
}

fn contact_vdw_proxy_pure(
    coords: &[[f64; 3]],
    ligand_radii: &[f64],
    receptor: &[[f64; 3]],
    receptor_radii: &[f64],
) -> Result<(f64, Vec<[f64; 3]>), String> {
    let nl = coords.len();
    let mut receptor = receptor.to_vec();
    let mut rr = receptor_radii.to_vec();
    let mut gradient = vec![[0.0f64; 3]; nl];
    if nl == 0 || receptor.is_empty() {
        return Ok((0.0, gradient));
    }
    if nl.saturating_mul(receptor.len()) > MAX_POST_RELAX_CONTACT_PAIRS {
        let cap = (MAX_POST_RELAX_CONTACT_PAIRS / nl.max(1)).max(1);
        let centroid = mean_rows(coords);
        let mut order: Vec<(f64, usize)> = receptor
            .iter()
            .enumerate()
            .map(|(idx, row)| {
                let dx = row[0] - centroid[0];
                let dy = row[1] - centroid[1];
                let dz = row[2] - centroid[2];
                (dx * dx + dy * dy + dz * dz, idx)
            })
            .collect();
        order.sort_by(|a, b| {
            a.0.partial_cmp(&b.0)
                .unwrap_or(std::cmp::Ordering::Equal)
                .then_with(|| a.1.cmp(&b.1))
        });
        let selected: Vec<usize> = order.into_iter().take(cap).map(|(_, idx)| idx).collect();
        receptor = selected.iter().map(|idx| receptor[*idx]).collect();
        rr = selected.iter().map(|idx| rr[*idx]).collect();
    }
    let nr = receptor.len();
    let mut repulsion_energy = 0.0f64;
    let mut attraction_energy = 0.0f64;
    for i in 0..nl {
        for j in 0..nr {
            let dx = coords[i][0] - receptor[j][0];
            let dy = coords[i][1] - receptor[j][1];
            let dz = coords[i][2] - receptor[j][2];
            let dist_sq = dx * dx + dy * dy + dz * dz;
            let sigma = ligand_radii[i] + rr[j];
            let soft_r = (dist_sq + 0.25 * 0.25).sqrt();
            let overlap = (sigma - soft_r).max(0.0);
            repulsion_energy += 0.5 * (overlap * overlap);
            if overlap > 0.0 {
                let coeff = -overlap / soft_r.max(1.0e-12);
                gradient[i][0] += coeff * dx;
                gradient[i][1] += coeff * dy;
                gradient[i][2] += coeff * dz;
            }
        }
        for j in 0..nr {
            let dx = coords[i][0] - receptor[j][0];
            let dy = coords[i][1] - receptor[j][1];
            let dz = coords[i][2] - receptor[j][2];
            let dist_sq = dx * dx + dy * dy + dz * dz;
            let sigma = ligand_radii[i] + rr[j];
            let attraction_scale = 0.85 * sigma;
            let denom = (attraction_scale * attraction_scale).max(1.0e-6);
            let exponent = (-dist_sq / (2.0 * denom)).exp();
            attraction_energy += -0.01 * exponent;
            let coeff = 0.01 * exponent / denom;
            gradient[i][0] += coeff * dx;
            gradient[i][1] += coeff * dy;
            gradient[i][2] += coeff * dz;
        }
    }
    let energy = repulsion_energy + attraction_energy;
    if !energy.is_finite()
        || gradient
            .iter()
            .flat_map(|row| row.iter().copied())
            .any(|value| !value.is_finite())
    {
        return Err("non-finite contact/vdw proxy energy or gradient".to_string());
    }
    Ok((energy, gradient))
}

fn gb_energy_gradient_pure(
    coords: &[[f64; 3]],
    charges: &[f64],
    radii: &[f64],
    solute_dielectric: f64,
    solvent_dielectric: f64,
    minimum_pair_distance: f64,
) -> Result<(f64, Vec<[f64; 3]>), String> {
    let n = coords.len();
    if n == 0 {
        return Ok((0.0, Vec::new()));
    }
    let dielectric_factor = (1.0 / solute_dielectric) - (1.0 / solvent_dielectric);
    let coefficient = -0.5 * COULOMB_KCAL_ANGSTROM_PER_MOL_E2 * dielectric_factor;
    let mut self_sum = 0.0f64;
    for i in 0..n {
        self_sum += (charges[i] * charges[i]) / radii[i];
    }
    let self_energy = coefficient * self_sum;
    let mut forces = vec![[0.0f64; 3]; n];
    let mut pair_values_sum = 0.0f64;
    let min_sq = minimum_pair_distance * minimum_pair_distance;
    for i in 0..n {
        for j in (i + 1)..n {
            let dx = coords[i][0] - coords[j][0];
            let dy = coords[i][1] - coords[j][1];
            let dz = coords[i][2] - coords[j][2];
            let dist_sq = dx * dx + dy * dy + dz * dz;
            if dist_sq < min_sq {
                return Err("pair distance is below minimum_pair_distance_angstrom".to_string());
            }
            let rp = radii[i] * radii[j];
            let exp_term = (-dist_sq / (4.0 * rp)).exp();
            let pair_function_squared = dist_sq + rp * exp_term;
            if pair_function_squared <= 0.0 {
                return Err("degenerate GB pair function".to_string());
            }
            let pair_function = pair_function_squared.sqrt();
            let qp = charges[i] * charges[j];
            pair_values_sum += 2.0 * qp / pair_function;
            let factor = coefficient * 2.0 * qp * (1.0 - 0.25 * exp_term)
                / (pair_function_squared * pair_function);
            let force = [factor * dx, factor * dy, factor * dz];
            forces[i][0] += force[0];
            forces[i][1] += force[1];
            forces[i][2] += force[2];
            forces[j][0] -= force[0];
            forces[j][1] -= force[1];
            forces[j][2] -= force[2];
        }
    }
    let pair_energy = coefficient * pair_values_sum;
    let energy = self_energy + pair_energy;
    if !energy.is_finite()
        || forces
            .iter()
            .flat_map(|row| row.iter().copied())
            .any(|v| !v.is_finite())
    {
        return Err("non-finite GB energy or forces".to_string());
    }
    let gradient: Vec<[f64; 3]> = forces
        .iter()
        .map(|f| [-f[0], -f[1], -f[2]])
        .collect();
    Ok((energy, gradient))
}

fn project_gradient_internal(
    coordinates: &[[f64; 3]],
    gradient: &[[f64; 3]],
    topology: &InternalTopology,
) -> (Vec<f64>, [f64; 3], f64, Vec<f64>) {
    let atom_count = coordinates.len();
    let n_torsions = topology.atom_i.len();
    if atom_count == 0 {
        return (
            vec![0.0; 6 + n_torsions],
            [0.0; 3],
            1.0,
            vec![1.0; n_torsions],
        );
    }
    let pivot = mean_rows(coordinates);
    let relative: Vec<[f64; 3]> = coordinates
        .iter()
        .map(|p| sub3(*p, pivot))
        .collect();
    let mut g_translation = [0.0f64; 3];
    for g in gradient {
        g_translation[0] += g[0];
        g_translation[1] += g[1];
        g_translation[2] += g[2];
    }
    let mut g_rotation = [0.0f64; 3];
    for (r, g) in relative.iter().zip(gradient.iter()) {
        let c = cross3(*r, *g);
        g_rotation[0] += c[0];
        g_rotation[1] += c[1];
        g_rotation[2] += c[2];
    }
    let mut rot_sq_sum = 0.0f64;
    for r in &relative {
        rot_sq_sum += r[0] * r[0] + r[1] * r[1] + r[2] * r[2];
    }
    let rot_rms = (rot_sq_sum / (atom_count as f64)).sqrt();
    let rotation_lever = rot_rms.max(0.5);
    let mut projected = Vec::with_capacity(6 + n_torsions);
    projected.extend_from_slice(&g_translation);
    projected.push(g_rotation[0] / rotation_lever);
    projected.push(g_rotation[1] / rotation_lever);
    projected.push(g_rotation[2] / rotation_lever);
    let mut torsion_levers = Vec::with_capacity(n_torsions);
    for t in 0..n_torsions {
        let ai = topology.atom_i[t];
        let aj = topology.atom_j[t];
        if ai < 0 || aj < 0 || ai as usize >= atom_count || aj as usize >= atom_count {
            torsion_levers.push(1.0);
            projected.push(0.0);
            continue;
        }
        let ai_u = ai as usize;
        let aj_u = aj as usize;
        let axis_vector = sub3(coordinates[aj_u], coordinates[ai_u]);
        let axis_norm = norm3(axis_vector);
        let mask_row = &topology.moving_mask[t];
        let idx_row = &topology.moving_indices[t];
        let count: f64 = mask_row.iter().sum();
        if axis_norm <= 1.0e-12 || count <= 0.0 {
            torsion_levers.push(1.0);
            projected.push(0.0);
            continue;
        }
        let axis = [
            axis_vector[0] / axis_norm,
            axis_vector[1] / axis_norm,
            axis_vector[2] / axis_norm,
        ];
        let origin = coordinates[ai_u];
        let mut squared_perp_sum = 0.0f64;
        let mut g_torsion = 0.0f64;
        for (col, &mask) in mask_row.iter().enumerate() {
            if mask <= 0.5 {
                continue;
            }
            let raw = idx_row[col];
            if raw < 0 || raw as usize >= atom_count {
                continue;
            }
            let idx = raw as usize;
            let rel = sub3(coordinates[idx], origin);
            let along = dot3(rel, axis);
            let perp = [
                rel[0] - along * axis[0],
                rel[1] - along * axis[1],
                rel[2] - along * axis[2],
            ];
            squared_perp_sum += perp[0] * perp[0] + perp[1] * perp[1] + perp[2] * perp[2];
            let velocity = cross3(axis, rel);
            g_torsion += dot3(gradient[idx], velocity);
        }
        let mut lever = (squared_perp_sum / count.max(1.0)).sqrt();
        if lever < 0.5 {
            lever = 0.5;
        }
        torsion_levers.push(lever);
        projected.push(g_torsion / lever);
    }
    (projected, pivot, rotation_lever, torsion_levers)
}

fn lbfgs_direction(
    gradient: &[f64],
    s_history: &[Vec<f64>],
    y_history: &[Vec<f64>],
) -> Vec<f64> {
    let mut q = gradient.to_vec();
    if s_history.is_empty() || y_history.is_empty() {
        return q.iter().map(|v| -*v).collect();
    }
    let mut valid: Vec<(Vec<f64>, Vec<f64>, f64, f64)> = Vec::new();
    for (s_vec, y_vec) in s_history.iter().rev().zip(y_history.iter().rev()) {
        let sy: f64 = y_vec.iter().zip(s_vec.iter()).map(|(a, b)| a * b).sum();
        if sy <= 1.0e-12 {
            continue;
        }
        let rho = 1.0 / sy;
        let alpha = rho * s_vec.iter().zip(q.iter()).map(|(a, b)| a * b).sum::<f64>();
        for (q_i, y_i) in q.iter_mut().zip(y_vec.iter()) {
            *q_i -= alpha * y_i;
        }
        valid.push((s_vec.clone(), y_vec.clone(), rho, alpha));
    }
    if valid.is_empty() {
        return q.iter().map(|v| -*v).collect();
    }
    let (s_last, y_last, _, _) = &valid[0];
    let sy_last: f64 = y_last.iter().zip(s_last.iter()).map(|(a, b)| a * b).sum();
    let yy_last: f64 = y_last.iter().map(|v| v * v).sum();
    let gamma = if sy_last > 1.0e-12 && yy_last > 1.0e-12 {
        sy_last / yy_last
    } else {
        1.0
    };
    let mut r: Vec<f64> = q.iter().map(|v| v * gamma).collect();
    for (s_vec, y_vec, rho, alpha) in valid.iter().rev() {
        let beta = rho * y_vec.iter().zip(r.iter()).map(|(a, b)| a * b).sum::<f64>();
        for (r_i, s_i) in r.iter_mut().zip(s_vec.iter()) {
            *r_i += s_i * (alpha - beta);
        }
    }
    r.iter().map(|v| -*v).collect()
}

fn apply_internal_step_pure(
    coords: &[[f64; 3]],
    direction: &[f64],
    step_scale: f64,
    pivot: [f64; 3],
    rotation_lever: f64,
    torsion_levers: &[f64],
    topology: &InternalTopology,
) -> Result<Vec<[f64; 3]>, String> {
    let n = coords.len();
    let n_torsions = torsion_levers.len();
    if direction.len() != 6 + n_torsions {
        return Err("direction length mismatch".to_string());
    }
    let q_step: Vec<f64> = direction.iter().map(|v| *v * step_scale).collect();
    let translation = [q_step[0], q_step[1], q_step[2]];
    let rotation_vector = [
        q_step[3] / rotation_lever.max(1.0e-12),
        q_step[4] / rotation_lever.max(1.0e-12),
        q_step[5] / rotation_lever.max(1.0e-12),
    ];
    let mut updated = if norm3(rotation_vector) > 1.0e-15 {
        let r = rotation_matrix_from_vector(rotation_vector);
        coords
            .iter()
            .map(|p| {
                let rel = sub3(*p, pivot);
                [
                    r[0][0] * rel[0] + r[0][1] * rel[1] + r[0][2] * rel[2] + pivot[0],
                    r[1][0] * rel[0] + r[1][1] * rel[1] + r[1][2] * rel[2] + pivot[1],
                    r[2][0] * rel[0] + r[2][1] * rel[1] + r[2][2] * rel[2] + pivot[2],
                ]
            })
            .collect()
    } else {
        coords.to_vec()
    };
    if translation[0] != 0.0 || translation[1] != 0.0 || translation[2] != 0.0 {
        for point in updated.iter_mut() {
            point[0] += translation[0];
            point[1] += translation[1];
            point[2] += translation[2];
        }
    }
    for t in 0..n_torsions {
        let angle = q_step[6 + t] / torsion_levers[t].max(1.0e-12);
        if angle.abs() <= 1.0e-15 {
            continue;
        }
        let ai = topology.atom_i[t];
        let aj = topology.atom_j[t];
        if ai < 0 || aj < 0 || ai as usize >= n || aj as usize >= n {
            continue;
        }
        let origin = updated[ai as usize];
        let axis_vec = sub3(updated[aj as usize], origin);
        let axis_norm = norm3(axis_vec);
        if axis_norm <= 1.0e-12 {
            continue;
        }
        let axis = [
            axis_vec[0] / axis_norm,
            axis_vec[1] / axis_norm,
            axis_vec[2] / axis_norm,
        ];
        let rot = rotation_matrix_axis_angle(axis, angle);
        let mask_row = &topology.moving_mask[t];
        let idx_row = &topology.moving_indices[t];
        let mut new_points: Vec<(usize, [f64; 3])> = Vec::new();
        for (col, &mask) in mask_row.iter().enumerate() {
            if mask <= 0.5 {
                continue;
            }
            let raw = idx_row[col];
            if raw < 0 || raw as usize >= n {
                continue;
            }
            let idx = raw as usize;
            let rel = sub3(updated[idx], origin);
            let rotated = [
                rot[0][0] * rel[0] + rot[0][1] * rel[1] + rot[0][2] * rel[2] + origin[0],
                rot[1][0] * rel[0] + rot[1][1] * rel[1] + rot[1][2] * rel[2] + origin[1],
                rot[2][0] * rel[0] + rot[2][1] * rel[1] + rot[2][2] * rel[2] + origin[2],
            ];
            new_points.push((idx, rotated));
        }
        for (idx, point) in new_points {
            updated[idx] = point;
        }
    }
    Ok(updated)
}

struct ProxyEval {
    energy: f64,
    gb_energy: f64,
    gradient: Vec<[f64; 3]>,
}

fn evaluate_proxy(
    coords: &[[f64; 3]],
    charges: &[f64],
    ligand_radii: &[f64],
    receptor_coords: &[[f64; 3]],
    receptor_radii: &[f64],
    gb_weight: f64,
) -> Result<ProxyEval, String> {
    let (proxy_energy, proxy_gradient) = if receptor_coords.is_empty() {
        (0.0, vec![[0.0f64; 3]; coords.len()])
    } else {
        contact_vdw_proxy_pure(coords, ligand_radii, receptor_coords, receptor_radii)?
    };
    let (gb_energy, gb_gradient) = if gb_weight > 0.0 {
        gb_energy_gradient_pure(coords, charges, ligand_radii, 1.0, 78.5, 0.35)?
    } else {
        (0.0, vec![[0.0f64; 3]; coords.len()])
    };
    let total_energy = proxy_energy + gb_weight * gb_energy;
    let mut gradient = Vec::with_capacity(coords.len());
    for (p, g) in proxy_gradient.iter().zip(gb_gradient.iter()) {
        gradient.push([
            p[0] + gb_weight * g[0],
            p[1] + gb_weight * g[1],
            p[2] + gb_weight * g[2],
        ]);
    }
    if !total_energy.is_finite()
        || gradient
            .iter()
            .flat_map(|row| row.iter().copied())
            .any(|v| !v.is_finite())
    {
        return Err("non-finite total proxy energy or gradient".to_string());
    }
    Ok(ProxyEval {
        energy: total_energy,
        gb_energy,
        gradient,
    })
}

struct PostRelaxPoseResult {
    coordinates: Vec<[f64; 3]>,
    accepted_numeric: bool,
    accepted_steps: usize,
    iterations: usize,
    energy_before: f64,
    energy_after: f64,
    gb_before: f64,
    gb_after: f64,
    max_displacement: f64,
    rms_displacement: f64,
    reject_reason: Option<&'static str>,
}

#[allow(clippy::too_many_arguments)]
fn run_post_relax_pose(
    original: &[[f64; 3]],
    charges: &[f64],
    ligand_radii: &[f64],
    receptor_coords: &[[f64; 3]],
    receptor_radii: &[f64],
    gb_weight: f64,
    iterations_budget: usize,
    max_displacement_limit: f64,
    max_coordinate_bound: f64,
    topology: &InternalTopology,
) -> PostRelaxPoseResult {
    let mut reject_reason: Option<&'static str> = None;
    let initial_eval = match evaluate_proxy(
        original,
        charges,
        ligand_radii,
        receptor_coords,
        receptor_radii,
        gb_weight,
    ) {
        Ok(value) => value,
        Err(_) => {
            return PostRelaxPoseResult {
                coordinates: original.to_vec(),
                accepted_numeric: false,
                accepted_steps: 0,
                iterations: 0,
                energy_before: 0.0,
                energy_after: 0.0,
                gb_before: 0.0,
                gb_after: 0.0,
                max_displacement: 0.0,
                rms_displacement: 0.0,
                reject_reason: Some("postprocessing_exception"),
            };
        }
    };
    let energy_before = initial_eval.energy;
    let gb_before = initial_eval.gb_energy;
    if !energy_before.is_finite() || !gb_before.is_finite() {
        return PostRelaxPoseResult {
            coordinates: original.to_vec(),
            accepted_numeric: false,
            accepted_steps: 0,
            iterations: 0,
            energy_before,
            energy_after: energy_before,
            gb_before,
            gb_after: gb_before,
            max_displacement: 0.0,
            rms_displacement: 0.0,
            reject_reason: Some("postprocessing_exception"),
        };
    }
    if original
        .iter()
        .flat_map(|row| row.iter().copied())
        .any(|v| v.abs() > max_coordinate_bound)
    {
        return PostRelaxPoseResult {
            coordinates: original.to_vec(),
            accepted_numeric: false,
            accepted_steps: 0,
            iterations: 0,
            energy_before,
            energy_after: energy_before,
            gb_before,
            gb_after: gb_before,
            max_displacement: 0.0,
            rms_displacement: 0.0,
            reject_reason: Some("postprocessing_exception"),
        };
    }
    let mut current_coordinates = original.to_vec();
    let mut current_eval = initial_eval;
    let mut current_energy = energy_before;
    let mut current_gb = gb_before;
    let mut accepted_steps = 0usize;
    let mut iterations = 0usize;
    let mut pose_max_displacement = 0.0f64;
    let mut s_history: Vec<Vec<f64>> = Vec::new();
    let mut y_history: Vec<Vec<f64>> = Vec::new();
    let mut pending_s: Option<Vec<f64>> = None;
    let mut previous_projected: Option<Vec<f64>> = None;
    for _ in 0..iterations_budget {
        let gradient = &current_eval.gradient;
        if gradient.len() != current_coordinates.len()
            || gradient
                .iter()
                .flat_map(|row| row.iter().copied())
                .any(|v| !v.is_finite())
        {
            reject_reason = Some("postprocessing_exception");
            break;
        }
        let (projected_gradient, pivot, rotation_lever, torsion_levers) =
            project_gradient_internal(&current_coordinates, gradient, topology);
        if let (Some(pending), Some(previous)) = (&pending_s, &previous_projected) {
            let y_vec: Vec<f64> = projected_gradient
                .iter()
                .zip(previous.iter())
                .map(|(a, b)| a - b)
                .collect();
            let sy: f64 = pending.iter().zip(y_vec.iter()).map(|(a, b)| a * b).sum();
            if sy > 1.0e-12 {
                s_history.push(pending.clone());
                y_history.push(y_vec);
                if s_history.len() > 8 {
                    s_history.remove(0);
                    y_history.remove(0);
                }
            }
        }
        pending_s = None;
        previous_projected = Some(projected_gradient.clone());
        let gradient_norm = projected_gradient
            .iter()
            .map(|v| v * v)
            .sum::<f64>()
            .sqrt();
        if !gradient_norm.is_finite() {
            reject_reason = Some("postprocessing_exception");
            break;
        }
        if gradient_norm <= 1.0e-12 {
            break;
        }
        let mut direction = lbfgs_direction(&projected_gradient, &s_history, &y_history);
        let mut direction_norm = direction.iter().map(|v| v * v).sum::<f64>().sqrt();
        if !direction_norm.is_finite() || direction_norm <= 1.0e-12 {
            s_history.clear();
            y_history.clear();
            direction = projected_gradient.iter().map(|v| -*v).collect();
            direction_norm = gradient_norm;
        }
        let mut slope: f64 = projected_gradient
            .iter()
            .zip(direction.iter())
            .map(|(a, b)| a * b)
            .sum();
        if !slope.is_finite() || slope >= 0.0 {
            s_history.clear();
            y_history.clear();
            direction = projected_gradient.iter().map(|v| -*v).collect();
            slope = -gradient_norm * gradient_norm;
        }
        if direction_norm > 4.0 {
            let scale = 4.0 / direction_norm;
            for value in direction.iter_mut() {
                *value *= scale;
            }
            direction_norm = 4.0;
            slope = projected_gradient
                .iter()
                .zip(direction.iter())
                .map(|(a, b)| a * b)
                .sum();
        }
        let _ = direction_norm;
        let current_displacement =
            max_displacement_between(&current_coordinates, original);
        let remaining = max_displacement_limit - current_displacement;
        if remaining <= 1.0e-9 {
            break;
        }
        let mut trial_scale = 1.0f64;
        let mut step_accepted = false;
        for _backtrack in 0..POST_RELAX_MAX_ITER_BACKTRACK {
            if trial_scale <= 1.0e-10 {
                break;
            }
            let candidate = match apply_internal_step_pure(
                &current_coordinates,
                &direction,
                trial_scale,
                pivot,
                rotation_lever,
                &torsion_levers,
                topology,
            ) {
                Ok(value) => value,
                Err(_) => {
                    trial_scale *= 0.5;
                    continue;
                }
            };
            if candidate.len() != original.len()
                || candidate
                    .iter()
                    .flat_map(|row| row.iter().copied())
                    .any(|v| !v.is_finite() || v.abs() > max_coordinate_bound)
            {
                trial_scale *= 0.5;
                continue;
            }
            let candidate_displacement =
                max_displacement_between(&candidate, original);
            if !candidate_displacement.is_finite()
                || candidate_displacement > max_displacement_limit + 1.0e-9
            {
                if candidate_displacement.is_finite() && candidate_displacement > 0.0 {
                    let ratio = max_displacement_limit / candidate_displacement;
                    trial_scale = (trial_scale * 0.5).min(trial_scale * ratio * 0.98);
                } else {
                    trial_scale *= 0.5;
                }
                continue;
            }
            let candidate_eval = match evaluate_proxy(
                &candidate,
                charges,
                ligand_radii,
                receptor_coords,
                receptor_radii,
                gb_weight,
            ) {
                Ok(value) => value,
                Err(_) => {
                    trial_scale *= 0.5;
                    continue;
                }
            };
            let candidate_energy = candidate_eval.energy;
            if !candidate_energy.is_finite() {
                trial_scale *= 0.5;
                continue;
            }
            let armijo_bound = current_energy + 1.0e-4 * trial_scale * slope;
            if candidate_energy > armijo_bound
                || candidate_energy >= current_energy - 1.0e-12
            {
                trial_scale *= 0.5;
                continue;
            }
            pending_s = Some(direction.iter().map(|v| *v * trial_scale).collect());
            current_coordinates = candidate;
            current_eval = candidate_eval;
            current_energy = candidate_energy;
            current_gb = current_eval.gb_energy;
            if !current_gb.is_finite() {
                reject_reason = Some("postprocessing_exception");
                break;
            }
            accepted_steps += 1;
            iterations += 1;
            pose_max_displacement = candidate_displacement;
            step_accepted = true;
            break;
        }
        if reject_reason.is_some() {
            break;
        }
        if !step_accepted {
            break;
        }
    }
    if reject_reason.is_some() {
        return PostRelaxPoseResult {
            coordinates: original.to_vec(),
            accepted_numeric: false,
            accepted_steps: 0,
            iterations: 0,
            energy_before,
            energy_after: energy_before,
            gb_before,
            gb_after: gb_before,
            max_displacement: 0.0,
            rms_displacement: 0.0,
            reject_reason: Some("postprocessing_exception"),
        };
    }
    if accepted_steps > 0 {
        let final_coordinates = current_coordinates.clone();
        let final_energy = current_energy;
        let final_gb = current_gb;
        let final_displacement = max_displacement_between(&final_coordinates, original);
        let final_rms = rms_displacement_between(&final_coordinates, original);
        let valid_numeric = final_energy.is_finite()
            && final_energy <= energy_before
            && final_displacement <= max_displacement_limit + 1.0e-9
            && final_coordinates
                .iter()
                .flat_map(|row| row.iter().copied())
                .all(|v| v.is_finite());
        if valid_numeric {
            return PostRelaxPoseResult {
                coordinates: final_coordinates,
                accepted_numeric: true,
                accepted_steps,
                iterations,
                energy_before,
                energy_after: final_energy,
                gb_before,
                gb_after: final_gb,
                max_displacement: final_displacement,
                rms_displacement: final_rms,
                reject_reason: None,
            };
        }
        return PostRelaxPoseResult {
            coordinates: original.to_vec(),
            accepted_numeric: false,
            accepted_steps: 0,
            iterations: 0,
            energy_before,
            energy_after: energy_before,
            gb_before,
            gb_after: gb_before,
            max_displacement: 0.0,
            rms_displacement: 0.0,
            reject_reason: Some("energy_or_coordinate_gate_rejected"),
        };
    }
    PostRelaxPoseResult {
        coordinates: original.to_vec(),
        accepted_numeric: false,
        accepted_steps: 0,
        iterations: 0,
        energy_before,
        energy_after: energy_before,
        gb_before,
        gb_after: gb_before,
        max_displacement: 0.0,
        rms_displacement: 0.0,
        reject_reason: Some("no_accepted_step"),
    }
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn post_relax_batch_optimize<'py>(
    py: Python<'py>,
    pose_coordinates: PyReadonlyArray3<'py, f64>,
    ligand_charges: PyReadonlyArray1<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    gb_weight: f64,
    iterations_budget: i64,
    max_displacement_angstrom: f64,
    max_coordinate_bound_angstrom: f64,
    moving_indices: PyReadonlyArray2<'py, i64>,
    moving_mask: PyReadonlyArray2<'py, f64>,
    atom_i: PyReadonlyArray1<'py, i64>,
    atom_j: PyReadonlyArray1<'py, i64>,
) -> PyResult<&'py PyDict> {
    let view = pose_coordinates.as_array();
    if view.ndim() != 3 || view.shape()[2] != 3 {
        return Err(PyValueError::new_err("pose_coordinates must have shape [P,L,3]"));
    }
    let pose_count = view.shape()[0];
    let ligand_count = view.shape()[1];
    let charges = copy_f64(ligand_charges, "ligand_charges")?;
    let radii = copy_f64(ligand_radii, "ligand_radii")?;
    if charges.len() != ligand_count || radii.len() != ligand_count {
        return Err(PyValueError::new_err("ligand charge/radius length mismatch"));
    }
    let receptor = copy_rows2(receptor_coordinates, "receptor_coordinates")?;
    let receptor_radii_vec = copy_f64(receptor_radii, "receptor_radii")?;
    if receptor.len() != receptor_radii_vec.len() {
        return Err(PyValueError::new_err("receptor radius length mismatch"));
    }
    let mi_view = moving_indices.as_array();
    let mm_view = moving_mask.as_array();
    if mi_view.ndim() != 2 || mm_view.ndim() != 2 || mi_view.shape() != mm_view.shape() {
        return Err(PyValueError::new_err("moving batch shape mismatch"));
    }
    let n_torsions = mi_view.shape()[0];
    if n_torsions != atom_i.len() || n_torsions != atom_j.len() {
        return Err(PyValueError::new_err("torsion atom index length mismatch"));
    }
    let mut moving_indices_vec: Vec<Vec<i64>> = Vec::with_capacity(n_torsions);
    let mut moving_mask_vec: Vec<Vec<f64>> = Vec::with_capacity(n_torsions);
    for t in 0..n_torsions {
        moving_indices_vec.push((0..mi_view.shape()[1]).map(|c| mi_view[[t, c]]).collect());
        moving_mask_vec.push((0..mm_view.shape()[1]).map(|c| mm_view[[t, c]]).collect());
    }
    let topology = InternalTopology {
        moving_indices: moving_indices_vec,
        moving_mask: moving_mask_vec,
        atom_i: copy_plain_usize(atom_i, "atom_i")?.iter().map(|v| *v as i64).collect(),
        atom_j: copy_plain_usize(atom_j, "atom_j")?.iter().map(|v| *v as i64).collect(),
    };
    let mut poses: Vec<Vec<[f64; 3]>> = Vec::with_capacity(pose_count);
    for p in 0..pose_count {
        let mut coords = Vec::with_capacity(ligand_count);
        for l in 0..ligand_count {
            coords.push([
                view[[p, l, 0]],
                view[[p, l, 1]],
                view[[p, l, 2]],
            ]);
        }
        poses.push(coords);
    }
    let iterations = iterations_budget.max(0) as usize;
    let results: Vec<PostRelaxPoseResult> = poses
        .par_iter()
        .map(|pose| {
            run_post_relax_pose(
                pose,
                &charges,
                &radii,
                &receptor,
                &receptor_radii_vec,
                gb_weight,
                iterations,
                max_displacement_angstrom,
                max_coordinate_bound_angstrom,
                &topology,
            )
        })
        .collect();
    let mut flat = Vec::new();
    for result in &results {
        for row in &result.coordinates {
            flat.extend_from_slice(row);
        }
    }
    let coords_arr: &PyArray3<f64> =
        PyArray1::from_vec(py, flat).reshape([pose_count, ligand_count, 3])?;
    let stats = pyo3::types::PyList::empty(py);
    for result in &results {
        let d = PyDict::new(py);
        d.set_item("accepted_numeric", result.accepted_numeric)?;
        d.set_item("accepted_steps", result.accepted_steps)?;
        d.set_item("iterations", result.iterations)?;
        d.set_item("energy_before", result.energy_before)?;
        d.set_item("energy_after", result.energy_after)?;
        d.set_item("gb_before", result.gb_before)?;
        d.set_item("gb_after", result.gb_after)?;
        d.set_item("max_displacement", result.max_displacement)?;
        d.set_item("rms_displacement", result.rms_displacement)?;
        d.set_item("reject_reason", result.reject_reason)?;
        stats.append(d)?;
    }
    let out = PyDict::new(py);
    out.set_item("coordinates", coords_arr)?;
    out.set_item("stats", stats)?;
    Ok(out)
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn interaction_batch_refine<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray3<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    v2_params: PyReadonlyArray1<'py, f64>,
    v3_params: PyReadonlyArray1<'py, f64>,
    clearance_params: PyReadonlyArray1<'py, f64>,
    max_steps: i64,
    pocket_center: PyReadonlyArray1<'py, f64>,
    pocket_radius: f64,
    v3_mask: PyReadonlyArray1<'py, u8>,
) -> PyResult<&'py PyDict> {
    crate::torsion_contact_refinement::interaction_batch_refine_py(
        py,
        coordinates,
        ligand_radii,
        receptor_coordinates,
        receptor_radii,
        v2_params,
        v3_params,
        clearance_params,
        max_steps,
        pocket_center,
        pocket_radius,
        v3_mask,
    )
}
