// 13-14-W2 DSH-W2: prep/protonation geometry hot-path kernels (PyO3 + numpy + rayon).

use numpy::{PyArray1, PyArray2, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;
use std::collections::VecDeque;

pub const PREP_PROTONATION_KERNEL_ID: &str =
    "betelgeuze.engine_v2_prep_protonation_kernels/1.0.0";

fn coords_rows(array: PyReadonlyArray2<'_, f64>, name: &str) -> PyResult<Vec<[f64; 3]>> {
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

fn distance(a: [f64; 3], b: [f64; 3]) -> f64 {
    let dx = a[0] - b[0];
    let dy = a[1] - b[1];
    let dz = a[2] - b[2];
    ((dx * dx + dy * dy) + dz * dz).sqrt()
}

#[pyfunction]
fn prep_pairwise_distance_matrix<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
) -> PyResult<&'py PyArray2<f64>> {
    let rows = coords_rows(coordinates, "coordinates")?;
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
    Ok(array)
}

#[pyfunction]
fn prep_bond_distances<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray2<'py, f64>,
    bond_i: PyReadonlyArray1<'py, i64>,
    bond_j: PyReadonlyArray1<'py, i64>,
) -> PyResult<&'py PyArray1<f64>> {
    let rows = coords_rows(coordinates, "coordinates")?;
    let first = bond_i.as_slice()?;
    let second = bond_j.as_slice()?;
    if first.len() != second.len() {
        return Err(PyValueError::new_err("bond index length mismatch"));
    }
    let values: Vec<f64> = (0..first.len())
        .into_par_iter()
        .map(|k| {
            let i = first[k];
            let j = second[k];
            if i < 0 || j < 0 || i as usize >= rows.len() || j as usize >= rows.len() {
                f64::NAN
            } else {
                distance(rows[i as usize], rows[j as usize])
            }
        })
        .collect();
    if values.iter().any(|value| !value.is_finite()) {
        return Err(PyValueError::new_err("bond index out of range"));
    }
    Ok(PyArray1::from_vec(py, values))
}

#[pyfunction]
fn prep_graph_within_bonds_batch<'py>(
    py: Python<'py>,
    adjacency: PyReadonlyArray2<'py, u8>,
    sources: PyReadonlyArray1<'py, i64>,
    targets: PyReadonlyArray1<'py, i64>,
    max_bonds: i64,
) -> PyResult<&'py PyArray1<u8>> {
    let view = adjacency.as_array();
    let shape = view.shape();
    if shape.len() != 2 || shape[0] != shape[1] {
        return Err(PyValueError::new_err("adjacency must be square"));
    }
    let n = shape[0];
    let src = sources.as_slice()?;
    let dst = targets.as_slice()?;
    if src.len() != dst.len() {
        return Err(PyValueError::new_err("source/target length mismatch"));
    }
    let mut neighbors: Vec<Vec<usize>> = vec![Vec::new(); n];
    for i in 0..n {
        for j in 0..n {
            if view[[i, j]] != 0 {
                neighbors[i].push(j);
            }
        }
    }
    let limit = max_bonds.max(0) as usize;
    let results: Vec<u8> = (0..src.len())
        .into_par_iter()
        .map(|k| {
            let s = src[k];
            let t = dst[k];
            if s < 0 || t < 0 || s as usize >= n || t as usize >= n {
                return 0u8;
            }
            let source = s as usize;
            let target = t as usize;
            if source == target {
                return 1u8;
            }
            let mut visited = vec![false; n];
            visited[source] = true;
            let mut frontier: VecDeque<usize> = VecDeque::new();
            frontier.push_back(source);
            for _ in 0..limit {
                let count = frontier.len();
                for _ in 0..count {
                    let current = frontier.pop_front().unwrap_or(source);
                    for &next in &neighbors[current] {
                        if next == target {
                            return 1u8;
                        }
                        if !visited[next] {
                            visited[next] = true;
                            frontier.push_back(next);
                        }
                    }
                }
                if frontier.is_empty() {
                    break;
                }
            }
            0u8
        })
        .collect();
    Ok(PyArray1::from_vec(py, results))
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(prep_pairwise_distance_matrix, module)?)?;
    module.add_function(wrap_pyfunction!(prep_bond_distances, module)?)?;
    module.add_function(wrap_pyfunction!(prep_graph_within_bonds_batch, module)?)?;
    module.add("PREP_PROTONATION_KERNEL_ID", PREP_PROTONATION_KERNEL_ID)?;
    Ok(())
}
