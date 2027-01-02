// 13-15-W2 DSH-W2: search/proposal batch kernels (PyO3 + numpy + rayon).

use numpy::{PyArray1, PyReadonlyArray1, PyReadonlyArray2, PyReadonlyArray3};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyList;
use rayon::prelude::*;
use std::cmp::Ordering;

pub const SEARCH_PROPOSAL_KERNEL_ID: &str =
    "betelgeuze.engine_v2_search_proposal_batch_kernels/1.0.0";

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
        .any(|value| !value.is_finite())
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
        .any(|value| !value.is_finite())
    {
        return Err(PyValueError::new_err(format!("{name} must be finite")));
    }
    Ok(rows)
}

fn copy_i64(array: PyReadonlyArray1<'_, i64>) -> Vec<i64> {
    array.as_slice().map(|s| s.to_vec()).unwrap_or_default()
}

fn rmsd_heavy(a: &[[f64; 3]], b: &[[f64; 3]], heavy: &[usize]) -> f64 {
    if heavy.is_empty() {
        return f64::NAN;
    }
    let mut total = 0.0f64;
    for &h in heavy {
        let dx = a[h][0] - b[h][0];
        let dy = a[h][1] - b[h][1];
        let dz = a[h][2] - b[h][2];
        total += dx * dx + dy * dy + dz * dz;
    }
    (total / (heavy.len() as f64)).sqrt()
}

#[pyfunction]
fn search_proposal_rigid_transform_batch<'py>(
    py: Python<'py>,
    centered: PyReadonlyArray3<'py, f64>,
    rotations: PyReadonlyArray3<'py, f64>,
    translations: PyReadonlyArray2<'py, f64>,
) -> PyResult<PyObject> {
    let centered_view = centered.as_array();
    let centered_shape = centered_view.shape();
    if centered_shape.len() != 3 || centered_shape[2] != 3 {
        return Err(PyValueError::new_err("centered must have shape [B,N,3]"));
    }
    for value in centered_view.iter() {
        if !value.is_finite() {
            return Err(PyValueError::new_err("centered must be finite"));
        }
    }
    let rot_view = rotations.as_array();
    let trans_view = translations.as_array();
    if trans_view.ncols() != 3 {
        return Err(PyValueError::new_err("translations must have shape [N,3]"));
    }
    for row in trans_view.outer_iter() {
        if [row[0], row[1], row[2]].iter().any(|value| !value.is_finite()) {
            return Err(PyValueError::new_err("translations must be finite"));
        }
    }
    let rshape = rot_view.shape();
    if rshape.len() != 3 || rshape[1] != 3 || rshape[2] != 3 {
        return Err(PyValueError::new_err("rotations must have shape [B,3,3]"));
    }
    for value in rot_view.iter() {
        if !value.is_finite() {
            return Err(PyValueError::new_err("rotations must be finite"));
        }
    }
    let batch = centered_shape[0];
    if rshape[0] != batch || trans_view.nrows() != batch {
        return Err(PyValueError::new_err("rigid transform batch size mismatch"));
    }
    let atoms = centered_shape[1];
    let mut flat = vec![0.0f64; batch * atoms * 3];
    flat.par_chunks_mut(atoms * 3)
        .enumerate()
        .for_each(|(b, chunk)| {
            let r = [
                [rot_view[[b, 0, 0]], rot_view[[b, 0, 1]], rot_view[[b, 0, 2]]],
                [rot_view[[b, 1, 0]], rot_view[[b, 1, 1]], rot_view[[b, 1, 2]]],
                [rot_view[[b, 2, 0]], rot_view[[b, 2, 1]], rot_view[[b, 2, 2]]],
            ];
            let t0 = trans_view[[b, 0]];
            let t1 = trans_view[[b, 1]];
            let t2 = trans_view[[b, 2]];
            for atom in 0..atoms {
                let x = centered_view[[b, atom, 0]];
                let y = centered_view[[b, atom, 1]];
                let z = centered_view[[b, atom, 2]];
                let offset = atom * 3;
                chunk[offset] = r[0][0] * x + r[0][1] * y + r[0][2] * z + t0;
                chunk[offset + 1] = r[1][0] * x + r[1][1] * y + r[1][2] * z + t1;
                chunk[offset + 2] = r[2][0] * x + r[2][1] * y + r[2][2] * z + t2;
            }
        });
    let array = PyArray1::from_vec(py, flat).reshape([batch, atoms, 3])?;
    Ok(array.into_py(py))
}

#[pyfunction]
fn search_proposal_heavy_rmsd_matrix<'py>(
    py: Python<'py>,
    coordinates: PyReadonlyArray3<'py, f64>,
    heavy_indices: PyReadonlyArray1<'py, i64>,
) -> PyResult<PyObject> {
    let poses = copy_3d(coordinates, "coordinates")?;
    let heavy_raw = copy_i64(heavy_indices);
    if heavy_raw.iter().any(|v| *v < 0) {
        return Err(PyValueError::new_err("heavy index out of range"));
    }
    let heavy: Vec<usize> = heavy_raw.iter().map(|v| *v as usize).collect();
    let count = poses.len();
    for pose in &poses {
        if heavy.iter().any(|h| *h >= pose.len()) {
            return Err(PyValueError::new_err("heavy index out of range"));
        }
    }
    let rows: Vec<Vec<f64>> = (0..count)
        .into_par_iter()
        .map(|i| {
            let mut row = vec![0.0f64; count];
            for j in 0..count {
                row[j] = rmsd_heavy(&poses[i], &poses[j], &heavy);
            }
            row
        })
        .collect();
    let mut flat = Vec::with_capacity(count * count);
    for row in rows {
        flat.extend(row);
    }
    let array = PyArray1::from_vec(py, flat).reshape([count, count])?;
    Ok(array.into_py(py))
}

#[pyfunction]
fn search_proposal_greedy_diverse_selection<'py>(
    py: Python<'py>,
    order: PyReadonlyArray1<'py, i64>,
    coordinates: PyReadonlyArray3<'py, f64>,
    heavy_indices: PyReadonlyArray1<'py, i64>,
    threshold: f64,
    count: usize,
) -> PyResult<PyObject> {
    let poses = copy_3d(coordinates, "coordinates")?;
    let heavy_raw = copy_i64(heavy_indices);
    if heavy_raw.iter().any(|v| *v < 0) {
        return Err(PyValueError::new_err("heavy index out of range"));
    }
    let heavy: Vec<usize> = heavy_raw.iter().map(|v| *v as usize).collect();
    for pose in &poses {
        if heavy.iter().any(|h| *h >= pose.len()) {
            return Err(PyValueError::new_err("heavy index out of range"));
        }
    }
    let mut selected: Vec<i64> = Vec::new();
    for &raw in order.as_slice()? {
        if selected.len() >= count {
            break;
        }
        if raw < 0 || raw as usize >= poses.len() {
            return Err(PyValueError::new_err("order index out of range"));
        }
        let index = raw as usize;
        let mut accepted = true;
        for &other in &selected {
            let value = rmsd_heavy(&poses[index], &poses[other as usize], &heavy);
            if value < threshold - 1.0e-12 {
                accepted = false;
                break;
            }
        }
        if accepted {
            selected.push(raw);
        }
    }
    Ok(PyArray1::from_vec(py, selected).into_py(py))
}

#[pyfunction]
fn search_proposal_rank_top_k<'py>(
    py: Python<'py>,
    scores: PyReadonlyArray1<'py, f64>,
    top_k: usize,
) -> PyResult<PyObject> {
    let values = scores.as_slice()?;
    if values.iter().any(|v| v.is_nan()) {
        return Err(PyValueError::new_err("scores must not contain NaN"));
    }
    let mut order: Vec<usize> = (0..values.len()).collect();
    order.sort_by(|left, right| {
        values[*left]
            .partial_cmp(&values[*right])
            .unwrap_or(Ordering::Equal)
            .then_with(|| left.cmp(right))
    });
    let out: Vec<i64> = order
        .into_iter()
        .take(top_k)
        .map(|v| v as i64)
        .collect();
    Ok(PyArray1::from_vec(py, out).into_py(py))
}

#[pyfunction]
fn search_proposal_contact_metrics<'py>(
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
    if poses.iter().any(|pose| pose.len() != lig_radii.len())
        || rec_radii.len() != receptor.len()
    {
        return Err(PyValueError::new_err("contact metrics length mismatch"));
    }
    let results: Vec<(f64, i64)> = poses
        .par_iter()
        .map(|pose| {
            let mut min_distance = f64::INFINITY;
            let mut clash_count: i64 = 0;
            for i in 0..pose.len() {
                for j in 0..receptor.len() {
                    let dx = pose[i][0] - receptor[j][0];
                    let dy = pose[i][1] - receptor[j][1];
                    let dz = pose[i][2] - receptor[j][2];
                    let distance = ((dx * dx + dy * dy) + dz * dz).sqrt();
                    if distance < min_distance {
                        min_distance = distance;
                    }
                    if distance < cutoff * (lig_radii[i] + rec_radii[j]) {
                        clash_count += 1;
                    }
                }
            }
            (min_distance, clash_count)
        })
        .collect();
    let min_distances: Vec<f64> = results.iter().map(|r| r.0).collect();
    let clashes: Vec<i64> = results.iter().map(|r| r.1).collect();
    Ok((
        PyArray1::from_vec(py, min_distances).into_py(py),
        PyArray1::from_vec(py, clashes).into_py(py),
    ))
}

fn distance3_f64(left: [f64; 3], right: [f64; 3]) -> f64 {
    let dx = left[0] - right[0];
    let dy = left[1] - right[1];
    let dz = left[2] - right[2];
    (dx * dx + dy * dy + dz * dz).sqrt()
}

#[pyfunction]
#[pyo3(signature = (
    ligand_positions,
    surface_targets,
    compatible_ligand_indices,
    compatible_surface_indices,
    tolerance,
    max_combinations
))]
fn search_proposal_dual_anchor_count(
    ligand_positions: PyReadonlyArray2<'_, f64>,
    surface_targets: PyReadonlyArray2<'_, f64>,
    compatible_ligand_indices: PyReadonlyArray1<'_, i64>,
    compatible_surface_indices: PyReadonlyArray1<'_, i64>,
    tolerance: f64,
    max_combinations: i64,
) -> PyResult<(i64, i64)> {
    if !tolerance.is_finite() || tolerance < 0.0 {
        return Err(PyValueError::new_err("tolerance must be finite and non-negative"));
    }
    if max_combinations < 0 {
        return Err(PyValueError::new_err("max_combinations must be non-negative"));
    }
    let ligand = copy_rows2(ligand_positions, "ligand_positions")?;
    let surface = copy_rows2(surface_targets, "surface_targets")?;
    let ligand_indices = compatible_ligand_indices.as_slice()?;
    let surface_indices = compatible_surface_indices.as_slice()?;
    let count = ligand_indices.len();
    if surface_indices.len() != count {
        return Err(PyValueError::new_err("compatible index array length mismatch"));
    }
    for index in 0..count {
        if ligand_indices[index] < 0
            || ligand_indices[index] as usize >= ligand.len()
            || surface_indices[index] < 0
            || surface_indices[index] as usize >= surface.len()
        {
            return Err(PyValueError::new_err("compatible anchor index out of range"));
        }
    }
    let pairs: Vec<i64> = (0..count)
        .into_par_iter()
        .map(|left_index| {
            let mut local = 0i64;
            let left_ligand = ligand_indices[left_index] as usize;
            let left_surface = surface_indices[left_index] as usize;
            for right_index in (left_index + 1)..count {
                let right_ligand = ligand_indices[right_index] as usize;
                let right_surface = surface_indices[right_index] as usize;
                if left_ligand == right_ligand || left_surface == right_surface {
                    continue;
                }
                let source_distance =
                    distance3_f64(ligand[left_ligand], ligand[right_ligand]);
                let target_distance =
                    distance3_f64(surface[left_surface], surface[right_surface]);
                if source_distance <= 1.0e-12
                    || target_distance <= 1.0e-12
                    || (source_distance - target_distance).abs() > tolerance
                {
                    continue;
                }
                local += 1;
            }
            local
        })
        .collect();
    let dual_count: i64 = pairs.into_iter().sum();
    if dual_count > max_combinations {
        return Err(PyValueError::new_err(
            "compatible dual-anchor combinations exceed the composite hard cap",
        ));
    }
    Ok((count as i64, dual_count))
}

#[pyfunction]
#[pyo3(signature = (cluster_ids, top_cluster_ids))]
fn search_proposal_cluster_size_aggregate<'py>(
    py: Python<'py>,
    cluster_ids: PyReadonlyArray1<'py, i64>,
    top_cluster_ids: PyReadonlyArray1<'py, i64>,
) -> PyResult<&'py PyArray1<i64>> {
    let ids = cluster_ids.as_slice()?;
    let top_ids = top_cluster_ids.as_slice()?;
    if top_ids.iter().any(|value| *value < -1) {
        return Err(PyValueError::new_err("top cluster id must be >= -1"));
    }
    let mut counts: std::collections::HashMap<i64, i64> = std::collections::HashMap::new();
    for value in ids {
        if *value >= 0 {
            *counts.entry(*value).or_insert(0) += 1;
        }
    }
    let sizes: Vec<i64> = top_ids
        .iter()
        .map(|value| {
            if *value < 0 {
                0
            } else {
                *counts.get(value).unwrap_or(&0)
            }
        })
        .collect();
    Ok(PyArray1::from_vec(py, sizes))
}

#[pyfunction]
#[pyo3(signature = (status_codes, reason_codes, status_count, reason_count))]
fn search_proposal_ledger_category_counts<'py>(
    py: Python<'py>,
    status_codes: PyReadonlyArray1<'py, u8>,
    reason_codes: PyReadonlyArray1<'py, u8>,
    status_count: usize,
    reason_count: usize,
) -> PyResult<(&'py PyArray1<i64>, &'py PyArray1<i64>)> {
    let statuses = status_codes.as_slice()?;
    let reasons = reason_codes.as_slice()?;
    if statuses.len() != reasons.len() {
        return Err(PyValueError::new_err("ledger code array lengths mismatch"));
    }
    let mut status_out = vec![0i64; status_count];
    let mut reason_out = vec![0i64; reason_count];
    for index in 0..statuses.len() {
        let status = statuses[index] as usize;
        let reason = reasons[index] as usize;
        if status >= status_count {
            return Err(PyValueError::new_err("status code out of range"));
        }
        if reason >= reason_count {
            return Err(PyValueError::new_err("reason code out of range"));
        }
        status_out[status] += 1;
        reason_out[reason] += 1;
    }
    Ok((
        PyArray1::from_vec(py, status_out),
        PyArray1::from_vec(py, reason_out),
    ))
}

pub fn register(module: &PyModule) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(search_proposal_rigid_transform_batch, module)?)?;
    module.add_function(wrap_pyfunction!(search_proposal_heavy_rmsd_matrix, module)?)?;
    module.add_function(wrap_pyfunction!(search_proposal_greedy_diverse_selection, module)?)?;
    module.add_function(wrap_pyfunction!(search_proposal_rank_top_k, module)?)?;
    module.add_function(wrap_pyfunction!(search_proposal_contact_metrics, module)?)?;
    module.add_function(wrap_pyfunction!(search_proposal_dual_anchor_count, module)?)?;
    module.add_function(wrap_pyfunction!(search_proposal_cluster_size_aggregate, module)?)?;
    module.add_function(wrap_pyfunction!(search_proposal_ledger_category_counts, module)?)?;
    module.add("SEARCH_PROPOSAL_KERNEL_ID", SEARCH_PROPOSAL_KERNEL_ID)?;
    Ok(())
}
