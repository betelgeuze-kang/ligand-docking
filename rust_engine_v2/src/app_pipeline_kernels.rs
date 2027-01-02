// 13-13-W2 DSH-W2: betelgeuze_app docking pipeline/scoring CPU kernels.
// PyO3 + numpy + rayon; no external crates.

use numpy::{PyArray1, PyArray2, PyReadonlyArray1, PyReadonlyArray2, PyReadonlyArray3};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use std::cmp::Ordering;
use std::collections::BTreeSet;

pub const APP_PIPELINE_KERNEL_ID: &str = "betelgeuze.engine_v2_app_pipeline_kernels/1.0.0";

fn copy_f64(array: PyReadonlyArray1<'_, f64>, name: &str) -> PyResult<Vec<f64>> {
    let values = array.as_slice()?.to_vec();
    if values.iter().any(|value| !value.is_finite()) {
        return Err(PyValueError::new_err(format!("{name} must be finite")));
    }
    Ok(values)
}

fn copy_rows2(array: PyReadonlyArray2<'_, f64>, name: &str) -> PyResult<Vec<[f64; 3]>> {
    let view = array.as_array();
    if view.ncols() != 3 {
        return Err(PyValueError::new_err(format!("{name} must have shape [N,3]")));
    }
    let rows: Vec<[f64; 3]> = view
        .outer_iter()
        .map(|row| [row[0], row[1], row[2]])
        .collect();
    if rows
        .iter()
        .flat_map(|row| row.iter().copied())
        .any(|value| !value.is_finite())
    {
        return Err(PyValueError::new_err(format!("{name} must be finite")));
    }
    Ok(rows)
}

fn copy_3d(array: PyReadonlyArray3<'_, f64>, name: &str) -> PyResult<Vec<Vec<[f64; 3]>>> {
    let view = array.as_array();
    let shape = view.shape();
    if shape.len() != 3 || shape[2] != 3 {
        return Err(PyValueError::new_err(format!("{name} must have shape [P,H,3]")));
    }
    let poses: Vec<Vec<[f64; 3]>> = view
        .outer_iter()
        .map(|pose| {
            pose.outer_iter()
                .map(|row| [row[0], row[1], row[2]])
                .collect()
        })
        .collect();
    if poses
        .iter()
        .flat_map(|pose| pose.iter())
        .flat_map(|row| row.iter().copied())
        .any(|value| !value.is_finite())
    {
        return Err(PyValueError::new_err(format!("{name} must be finite")));
    }
    Ok(poses)
}

fn centroid(pose: &[[f64; 3]]) -> [f64; 3] {
    if pose.is_empty() {
        return [0.0, 0.0, 0.0];
    }
    let mut c = [0.0f64; 3];
    for row in pose {
        c[0] += row[0];
        c[1] += row[1];
        c[2] += row[2];
    }
    let n = pose.len() as f64;
    [c[0] / n, c[1] / n, c[2] / n]
}

fn centroid_distance(a: [f64; 3], b: [f64; 3]) -> f64 {
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let dz = a[2] - b[2];
    (dx * dx + dy * dy + dz * dz).sqrt()
}

fn rmsd(a: &[[f64; 3]], b: &[[f64; 3]]) -> f64 {
    if a.is_empty() || b.is_empty() || a.len() != b.len() {
        return f64::NAN;
    }
    let mut total = 0.0f64;
    for (ra, rb) in a.iter().zip(b.iter()) {
        let dx = ra[0] - rb[0];
        let dy = ra[1] - rb[1];
        let dz = ra[2] - rb[2];
        total += dx * dx + dy * dy + dz * dz;
    }
    let mean = total / (a.len() as f64);
    mean.sqrt()
}

#[pyfunction]
fn app_pairwise_rmsd_centroid_filter<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray3<'py, f64>,
    rmsd_threshold: f64,
    centroid_threshold: f64,
    max_count: usize,
) -> PyResult<&'py PyArray1<i64>> {
    if !rmsd_threshold.is_finite() || rmsd_threshold < 0.0 {
        return Err(PyValueError::new_err("rmsd_threshold must be finite and non-negative"));
    }
    if centroid_threshold.is_nan() || centroid_threshold < 0.0 {
        return Err(PyValueError::new_err("centroid_threshold must be non-negative"));
    }
    let poses = copy_3d(coordinates, "coordinates")?;
    let centroids: Vec<[f64; 3]> = poses.iter().map(|p| centroid(p)).collect();
    let mut selected: Vec<usize> = Vec::new();
    for p in 0..poses.len() {
        if selected.len() >= max_count {
            break;
        }
        let mut accepted = true;
        for d in &selected {
            let value = rmsd(&poses[p], &poses[*d]);
            if !value.is_finite() || value < rmsd_threshold {
                accepted = false;
                break;
            }
            let cd = centroid_distance(centroids[p], centroids[*d]);
            if centroid_threshold.is_finite() && cd < centroid_threshold {
                accepted = false;
                break;
            }
        }
        if accepted {
            selected.push(p);
        }
    }
    Ok(PyArray1::from_vec(
        py,
        selected.into_iter().map(|i| i as i64).collect(),
    ))
}

#[pyfunction]
fn app_pairwise_centroid_filter<'py>(
    py: Python<'py>,
    centroids: PyReadonlyArray2<'py, f64>,
    threshold: f64,
    max_count: usize,
) -> PyResult<&'py PyArray1<i64>> {
    if !threshold.is_finite() || threshold < 0.0 {
        return Err(PyValueError::new_err("threshold must be finite and non-negative"));
    }
    let rows = copy_rows2(centroids, "centroids")?;
    let mut selected: Vec<usize> = Vec::new();
    for p in 0..rows.len() {
        if selected.len() >= max_count {
            break;
        }
        let mut accepted = true;
        for d in &selected {
            if centroid_distance(rows[p], rows[*d]) < threshold {
                accepted = false;
                break;
            }
        }
        if accepted {
            selected.push(p);
        }
    }
    Ok(PyArray1::from_vec(
        py,
        selected.into_iter().map(|i| i as i64).collect(),
    ))
}

#[pyfunction]
fn app_rank_evaluated<'py>(
    py: Python<'py>,
    valid_flags: PyReadonlyArray1<'py, u8>,
    scores: PyReadonlyArray1<'py, f64>,
    candidate_ids: Vec<String>,
) -> PyResult<&'py PyArray1<i64>> {
    let flags = valid_flags.as_slice()?;
    let score_values = scores.as_slice()?;
    let n = flags.len();
    if score_values.len() != n || candidate_ids.len() != n {
        return Err(PyValueError::new_err("rank array length mismatch"));
    }
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|left, right| {
        let lv = if flags[*left] != 0 { 0 } else { 1 };
        let rv = if flags[*right] != 0 { 0 } else { 1 };
        if lv != rv {
            return lv.cmp(&rv);
        }
        let sc = score_values[*left]
            .partial_cmp(&score_values[*right])
            .unwrap_or(Ordering::Equal);
        if sc != Ordering::Equal {
            return sc;
        }
        candidate_ids[*left].cmp(&candidate_ids[*right])
    });
    Ok(PyArray1::from_vec(
        py,
        order.into_iter().map(|i| i as i64).collect(),
    ))
}

#[pyfunction]
fn app_rank_stereoisomer<'py>(
    py: Python<'py>,
    valid_flags: PyReadonlyArray1<'py, u8>,
    ranking_scores: PyReadonlyArray1<'py, f64>,
    isomer_indices: PyReadonlyArray1<'py, i64>,
    candidate_ids: Vec<String>,
) -> PyResult<&'py PyArray1<i64>> {
    let flags = valid_flags.as_slice()?;
    let scores = ranking_scores.as_slice()?;
    let isomers = isomer_indices.as_slice()?;
    let n = flags.len();
    if scores.len() != n || isomers.len() != n || candidate_ids.len() != n {
        return Err(PyValueError::new_err("rank array length mismatch"));
    }
    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|left, right| {
        let lv = if flags[*left] != 0 { 0 } else { 1 };
        let rv = if flags[*right] != 0 { 0 } else { 1 };
        if lv != rv {
            return lv.cmp(&rv);
        }
        let sc = scores[*left]
            .partial_cmp(&scores[*right])
            .unwrap_or(Ordering::Equal);
        if sc != Ordering::Equal {
            return sc;
        }
        let is = isomers[*left].cmp(&isomers[*right]);
        if is != Ordering::Equal {
            return is;
        }
        candidate_ids[*left].cmp(&candidate_ids[*right])
    });
    Ok(PyArray1::from_vec(
        py,
        order.into_iter().map(|i| i as i64).collect(),
    ))
}

#[pyfunction]
fn app_combine_scores<'py>(
    py: Python<'py>,
    base_scores: PyReadonlyArray1<'py, f64>,
    delta_scores: PyReadonlyArray1<'py, f64>,
) -> PyResult<&'py PyArray1<f64>> {
    let base = base_scores.as_slice()?;
    let delta = delta_scores.as_slice()?;
    if base.len() != delta.len() {
        return Err(PyValueError::new_err("score array length mismatch"));
    }
    let combined: Vec<f64> = base.iter().zip(delta.iter()).map(|(a, b)| a + b).collect();
    Ok(PyArray1::from_vec(py, combined))
}

#[pyfunction]
fn app_residue_distance_filter<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    center: PyReadonlyArray1<'py, f64>,
    atom_indices: PyReadonlyArray1<'py, i64>,
    offsets: PyReadonlyArray1<'py, i64>,
    residue_ids: PyReadonlyArray1<'py, i64>,
    crop_radius: f64,
) -> PyResult<(&'py PyArray1<i64>, &'py PyArray1<f64>)> {
    if !crop_radius.is_finite() || crop_radius <= 0.0 {
        return Err(PyValueError::new_err("crop_radius must be finite and positive"));
    }
    let coords = copy_rows2(coordinates, "coordinates")?;
    let center_values = copy_f64(center, "center")?;
    if center_values.len() != 3 {
        return Err(PyValueError::new_err("center must have length 3"));
    }
    let atom_idx = atom_indices.as_slice()?;
    let offs = offsets.as_slice()?;
    let ids = residue_ids.as_slice()?;
    if offs.len() != ids.len() + 1 || offs[0] != 0 || offs[offs.len() - 1] as usize != atom_idx.len() {
        return Err(PyValueError::new_err("residue offsets invalid"));
    }
    let mut distances = vec![0.0f64; coords.len()];
    for (i, row) in coords.iter().enumerate() {
        let dx = row[0] - center_values[0];
        let dy = row[1] - center_values[1];
        let dz = row[2] - center_values[2];
        distances[i] = (dx * dx + dy * dy + dz * dz).sqrt();
    }
    let mut selected_ids: Vec<i64> = Vec::new();
    let mut min_distances: Vec<f64> = Vec::new();
    let mut best: Option<(f64, i64)> = None;
    for r in 0..ids.len() {
        let start = offs[r] as usize;
        let stop = offs[r + 1] as usize;
        if stop <= start {
            min_distances.push(f64::INFINITY);
            continue;
        }
        let mut minimum = f64::INFINITY;
        for pos in start..stop {
            let idx = atom_idx[pos];
            if idx < 0 || idx as usize >= distances.len() {
                return Err(PyValueError::new_err("atom index out of range"));
            }
            let value = distances[idx as usize];
            if value < minimum {
                minimum = value;
            }
        }
        min_distances.push(minimum);
        let rid = ids[r];
        if minimum <= crop_radius + 1.0e-12 {
            selected_ids.push(rid);
        }
        if best.is_none() || minimum < best.unwrap().0 || (minimum == best.unwrap().0 && rid < best.unwrap().1) {
            best = Some((minimum, rid));
        }
    }
    if selected_ids.is_empty() {
        match best {
            Some((_, rid)) => selected_ids.push(rid),
            None => return Err(PyValueError::new_err("receptor has no non-empty residues to crop")),
        }
    }
    Ok((
        PyArray1::from_vec(py, selected_ids),
        PyArray1::from_vec(py, min_distances),
    ))
}

#[pyfunction]
fn app_nonbonded_mask<'py>(
    py: Python<'py>,
    atom_count: usize,
    excluded_i: PyReadonlyArray1<'py, i64>,
    excluded_j: PyReadonlyArray1<'py, i64>,
) -> PyResult<&'py PyArray2<f64>> {
    let ex_i = excluded_i.as_slice()?;
    let ex_j = excluded_j.as_slice()?;
    if ex_i.len() != ex_j.len() {
        return Err(PyValueError::new_err("excluded pair length mismatch"));
    }
    let mut excluded: BTreeSet<(usize, usize)> = BTreeSet::new();
    for (left, right) in ex_i.iter().zip(ex_j.iter()) {
        if *left < 0 || *right < 0 || *left as usize >= atom_count || *right as usize >= atom_count {
            return Err(PyValueError::new_err("excluded pair index out of range"));
        }
        let a = *left as usize;
        let b = *right as usize;
        excluded.insert(if a <= b { (a, b) } else { (b, a) });
    }
    let mut flat = vec![0.0f64; atom_count * atom_count];
    for first in 0..atom_count {
        for second in (first + 1)..atom_count {
            if !excluded.contains(&(first, second)) {
                flat[first * atom_count + second] = 1.0;
            }
        }
    }
    let array = PyArray1::from_vec(py, flat).reshape([atom_count, atom_count])?;
    Ok(array)
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(app_pairwise_rmsd_centroid_filter, module)?)?;
    module.add_function(wrap_pyfunction!(app_pairwise_centroid_filter, module)?)?;
    module.add_function(wrap_pyfunction!(app_rank_evaluated, module)?)?;
    module.add_function(wrap_pyfunction!(app_rank_stereoisomer, module)?)?;
    module.add_function(wrap_pyfunction!(app_combine_scores, module)?)?;
    module.add_function(wrap_pyfunction!(app_residue_distance_filter, module)?)?;
    module.add_function(wrap_pyfunction!(app_nonbonded_mask, module)?)?;
    module.add("APP_PIPELINE_KERNEL_ID", APP_PIPELINE_KERNEL_ID)?;
    Ok(())
}
