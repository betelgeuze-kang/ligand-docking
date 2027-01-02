// 13-16-W2 DSH-W2: evidence/corpus batch kernels (PyO3 + numpy + rayon).

use numpy::{PyArray1, PyArray2, PyReadonlyArray1, PyReadonlyArray2, PyReadonlyArray3};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;
use std::cmp::Ordering;
use std::collections::BTreeMap;

pub const EVIDENCE_CORPUS_KERNEL_ID: &str =
    "betelgeuze.engine_v2_evidence_corpus_batch_kernels/1.0.0";

fn copy_3d(array: PyReadonlyArray3<'_, f64>, name: &str) -> PyResult<Vec<Vec<[f64; 3]>>> {
    let view = array.as_array();
    let shape = view.shape();
    if shape.len() != 3 || shape[2] != 3 {
        return Err(PyValueError::new_err(format!("{name} must have shape [P,N,3]")));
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
        .any(|v| !v.is_finite())
    {
        return Err(PyValueError::new_err(format!("{name} must be finite")));
    }
    Ok(poses)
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
        .any(|v| !v.is_finite())
    {
        return Err(PyValueError::new_err(format!("{name} must be finite")));
    }
    Ok(rows)
}

fn distance(a: [f64; 3], b: [f64; 3]) -> f64 {
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let dz = a[2] - b[2];
    ((dx * dx + dy * dy) + dz * dz).sqrt()
}

#[pyfunction]
fn evidence_rank_order<'py>(
    py: Python<'py>,
    scores: PyReadonlyArray1<'py, f64>,
    slot_indices: PyReadonlyArray1<'py, i64>,
    result_hashes: Vec<String>,
    eligible: PyReadonlyArray1<'py, u8>,
    valid: PyReadonlyArray1<'py, u8>,
) -> PyResult<(PyObject, PyObject)> {
    let score_values = scores.as_slice()?;
    let slot_values = slot_indices.as_slice()?;
    let eligible_values = eligible.as_slice()?;
    let valid_values = valid.as_slice()?;
    let n = score_values.len();
    if slot_values.len() != n
        || result_hashes.len() != n
        || eligible_values.len() != n
        || valid_values.len() != n
    {
        return Err(PyValueError::new_err("evidence rank length mismatch"));
    }
    if score_values.iter().any(|v| v.is_nan()) {
        return Err(PyValueError::new_err("scores must not contain NaN"));
    }
    let mut primary: Vec<usize> = (0..n)
        .filter(|i| eligible_values[*i] != 0)
        .collect();
    primary.sort_by(|left, right| {
        score_values[*left]
            .partial_cmp(&score_values[*right])
            .unwrap_or(Ordering::Equal)
            .then_with(|| slot_values[*left].cmp(&slot_values[*right]))
            .then_with(|| result_hashes[*left].cmp(&result_hashes[*right]))
    });
    let valid_order: Vec<usize> = primary
        .iter()
        .copied()
        .filter(|i| valid_values[*i] != 0)
        .collect();
    Ok((
        PyArray1::from_vec(py, primary.into_iter().map(|i| i as i64).collect()).into_py(py),
        PyArray1::from_vec(py, valid_order.into_iter().map(|i| i as i64).collect()).into_py(py),
    ))
}

#[pyfunction]
fn evidence_label_counts<'py>(
    py: Python<'py>,
    labels: Vec<String>,
) -> PyResult<PyObject> {
    let mut counts: BTreeMap<String, i64> = BTreeMap::new();
    for label in labels {
        *counts.entry(label).or_insert(0) += 1;
    }
    let rows: Vec<(String, i64)> = counts.into_iter().collect();
    Ok(rows.into_py(py))
}

#[pyfunction]
fn corpus_dedupe_strings_preserve_order(values: Vec<String>) -> Vec<String> {
    let mut seen = std::collections::HashSet::new();
    let mut out = Vec::with_capacity(values.len());
    for value in values {
        if seen.insert(value.clone()) {
            out.push(value);
        }
    }
    out
}

#[pyfunction]
fn evidence_corpus_pairwise_distance_matrix<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
) -> PyResult<PyObject> {
    let rows = copy_rows2(coordinates, "coordinates")?;
    let n = rows.len();
    let mut flat = vec![0.0f64; n * n];
    let row_values: Vec<Vec<f64>> = (0..n)
        .into_par_iter()
        .map(|i| {
            let mut out = vec![0.0f64; n];
            for j in 0..n {
                out[j] = distance(rows[i], rows[j]);
            }
            out
        })
        .collect();
    for (i, values) in row_values.into_iter().enumerate() {
        flat[i * n..(i + 1) * n].copy_from_slice(&values);
    }
    let array = PyArray1::from_vec(py, flat).reshape([n, n])?;
    Ok(array.into_py(py))
}

#[pyfunction]
fn evidence_corpus_contact_clash_filter<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray3<'py, f64>,
    receptor_coordinates: PyReadonlyArray2<'py, f64>,
    ligand_radii: PyReadonlyArray1<'py, f64>,
    receptor_radii: PyReadonlyArray1<'py, f64>,
    cutoff: f64,
) -> PyResult<(PyObject, PyObject)> {
    let poses = copy_3d(coordinates, "coordinates")?;
    let receptor = copy_rows2(receptor_coordinates, "receptor_coordinates")?;
    let lig_radii = ligand_radii.as_slice()?.to_vec();
    let rec_radii = receptor_radii.as_slice()?.to_vec();
    if poses.iter().any(|p| p.len() != lig_radii.len()) || rec_radii.len() != receptor.len() {
        return Err(PyValueError::new_err("contact filter length mismatch"));
    }
    let results: Vec<(f64, i64, i64)> = poses
        .par_iter()
        .map(|pose| {
            let mut min_distance = f64::INFINITY;
            let mut clash_count = 0i64;
            let mut within_cutoff_count = 0i64;
            for i in 0..pose.len() {
                for j in 0..receptor.len() {
                    let d = distance(pose[i], receptor[j]);
                    if d < min_distance {
                        min_distance = d;
                    }
                    if d < cutoff * (lig_radii[i] + rec_radii[j]) {
                        clash_count += 1;
                    }
                    if d <= cutoff {
                        within_cutoff_count += 1;
                    }
                }
            }
            (min_distance, clash_count, within_cutoff_count)
        })
        .collect();
    let mins: Vec<f64> = results.iter().map(|r| r.0).collect();
    let clashes: Vec<i64> = results.iter().map(|r| r.1).collect();
    Ok((
        PyArray1::from_vec(py, mins).into_py(py),
        PyArray1::from_vec(py, clashes).into_py(py),
    ))
}

#[pyfunction]
fn evidence_corpus_component_cluster_select<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    threshold: f64,
    max_count: usize,
) -> PyResult<PyObject> {
    let rows = copy_rows2(coordinates, "coordinates")?;
    if !threshold.is_finite() || threshold < 0.0 {
        return Err(PyValueError::new_err("threshold must be finite and non-negative"));
    }
    let mut selected: Vec<usize> = Vec::new();
    for index in 0..rows.len() {
        if selected.len() >= max_count {
            break;
        }
        if selected
            .iter()
            .all(|other| distance(rows[index], rows[*other]) >= threshold)
        {
            selected.push(index);
        }
    }
    Ok(PyArray1::from_vec(py, selected.into_iter().map(|i| i as i64).collect()).into_py(py))
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(evidence_rank_order, module)?)?;
    module.add_function(wrap_pyfunction!(evidence_label_counts, module)?)?;
    module.add_function(wrap_pyfunction!(corpus_dedupe_strings_preserve_order, module)?)?;
    module.add_function(wrap_pyfunction!(evidence_corpus_pairwise_distance_matrix, module)?)?;
    module.add_function(wrap_pyfunction!(evidence_corpus_contact_clash_filter, module)?)?;
    module.add_function(wrap_pyfunction!(evidence_corpus_component_cluster_select, module)?)?;
    module.add("EVIDENCE_CORPUS_KERNEL_ID", EVIDENCE_CORPUS_KERNEL_ID)?;
    Ok(())
}
